# preview_zip.py — 批量打包下载/计划/压缩边界
# 只放 zip 相关的收集与 plan 辅助；HTTP 分发、_handle_zip/_write_zip 仍在 preview.py。
# 依赖方向：core/auth 在前；preview.py 从本模块导入。

try:
    from .auth import _auth_const_eq
    from .core import (
        _STATE_LOCK,
        _ZIP_TEXT_EXTS,
        _is_protected,
        _raw_parts,
        _sniff_text,
        _within_roots,
    )
except ImportError:
    pass  # 合并模式：auth/core 先拼接，名字已在全局空间

import hashlib
import os
import re
import secrets
import stat
import threading
import time
import zipfile


def _zip_compress_type(path):
    """批量下载里单个条目的压缩方式。

    只对**文本类**用 `ZIP_DEFLATED`（含无扩展名但头部无 NUL 的嗅探文本，同），其余一律
    `ZIP_STORED`：ROM/视频/图片/归档本身已压缩或致密，deflate 收益≈0 却要白烧 CPU。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in _ZIP_TEXT_EXTS:
        return zipfile.ZIP_DEFLATED
    if not ext and _sniff_text(path):
        return zipfile.ZIP_DEFLATED
    return zipfile.ZIP_STORED


# 文件夹打包下载的安全边界。页面分页只是显示，不构成递归上限；缓存目录
# （node_modules/venv 等）可以远超一页，所以必须在服务端收集阶段设硬边界。
_ZIP_MAX_FILES = 10000
_ZIP_MAX_DIRS = 20000
_ZIP_MAX_BYTES = 10 * 1024 ** 3
_ZIP_WARN_FILES = 1000
_ZIP_WARN_BYTES = 2 * 1024 ** 3
_ZIP_MAX_DEPTH = 32
_ZIP_LOCK = threading.Lock()          # 同一时间只跑一个实际打包，防多标签/连点叠 IO
_ZIP_PLAN_TTL = 120                   # plan 结果缓存：提交时不再重走目录，下载能立刻开始
_ZIP_PLAN_MAX = 4
_ZIP_PLANS = {}
_ZIP_PLANS_LOCK = threading.Lock()


def _zip_arcnames(st, paths):
    """批量下载的归档内条目名：**默认根内相对路径**，重名才带根别名。

    - 全部不重名 → 直接用根内相对路径（`sub/a.png`，与磁盘同构、最可读）；
    - 出现重名（多个服务根下的同一相对路径）→ 加根别名前缀（`r1/sub/a.png`）——别名由
      `_raw_parts` 按根顺序给出，保证互不遮蔽；
    - 极端情况下仍撞名（无归属根的 basename 相撞）→ 追加 ` (N)`，**绝不静默覆盖**。

    条目名只由服务端的**服务根 + 白名单路径**算出，客户端注入不了 `..`。
    """
    roots_real = st.get("roots_real") or []
    rels = []
    for p in paths:
        _root, rel, alias = _raw_parts(roots_real, p)
        rels.append((rel.replace("\\", "/").lstrip("/"), alias))
    if len({r for r, _a in rels}) == len(rels):
        cand = [r for r, _a in rels]
    else:
        cand = [((a + "/" + r) if a else r) for r, a in rels]
    seen, out = {}, []
    for name in cand:
        if name in seen:
            seen[name] += 1
            out.append("%s (%d)" % (name, seen[name]))
        else:
            seen[name] = 1
            out.append(name)
    return out


def _zip_filename(st):
    """批量下载的归档名：`<预览根名|peek>-<时间戳>.zip`。

    根名可能是中文：只清掉控制字符与路径分隔符（防响应头注入/路径歧义），**保留非 ASCII**——
    响应头与 `/dl` 同款（ASCII 回退名 + RFC5987 `filename*`），浏览器拿到的是可读名字。
    """
    roots = st.get("roots") or []
    base = os.path.basename(roots[0].rstrip("/")) if len(roots) == 1 and roots[0] else ""
    base = re.sub(r"[\x00-\x1f\x7f/\\\"]", "", base or "").strip() or "peek"
    return "%s-%s.zip" % (base, time.strftime("%Y%m%d-%H%M"))


def _zip_dir_path(st, dir_id):
    """目录 id → 真实路径；只认已发布目录 + 归属根 + 非软链目录。"""
    if not isinstance(dir_id, str):
        return None
    path = (st.get("dir_paths") or {}).get(dir_id)
    if not path:
        return None
    try:
        real = os.path.realpath(path)
    except OSError:
        return None
    if os.path.islink(path) or not os.path.isdir(real):
        return None
    if not _within_roots(real, st.get("roots_real") or []):
        return None
    return real


def _zip_collect(st, keys, dir_ids):
    """把文件 key 与目录 id 展开成去重文件列表 + 空目录列表。

    返回 `files/count/bytes/empty_dirs/skipped/too_many/too_big`。递归只读、不跟随
    软链、跳过隐藏项、`.trash` 与  保留命名空间（服务数据/配置/插件目录）；到硬上限
    立即停止，由调用方决定 413。
    """
    roots_real = st.get("roots_real") or []
    known = st.get("files") or {}
    files, seen = [], set()
    empty_dirs, seen_dirs = [], set()
    total = 0
    skipped = 0
    dirs_seen = 0
    too_many = too_big = False

    def add_file(path):
        nonlocal total, skipped, too_many, too_big
        if too_many or too_big:
            return
        if os.path.islink(path):
            skipped += 1
            return
        try:
            real = os.path.realpath(path)
            #  保留命名空间即使位于允许根内也不得进入 zip（读取面收口）。
            if _is_protected(st, real):
                return
            if not os.path.isfile(real):
                return
            size = os.path.getsize(real)
        except OSError:
            skipped += 1
            return
        if not _within_roots(real, roots_real) or real in seen:
            return
        if len(files) >= _ZIP_MAX_FILES:
            too_many = True
            return
        if total + size > _ZIP_MAX_BYTES:
            too_big = True
            return
        seen.add(real)
        files.append(real)
        total += size

    for key in keys:
        if isinstance(key, str):
            path = known.get(key)
            if path:
                add_file(path)
    for dir_id in dir_ids:
        path = _zip_dir_path(st, dir_id)
        # 选中的目录本身落在保留命名空间内时整棵跳过（不下降），也不登记为空目录。
        if not path or path in seen_dirs or _is_protected(st, path):
            continue
        seen_dirs.add(path)
        before = len(files)
        stack = [(path, 0)]
        while stack and not (too_many or too_big):
            cur, depth = stack.pop()
            dirs_seen += 1
            if dirs_seen > _ZIP_MAX_DIRS:
                too_many = True
                break
            if depth > _ZIP_MAX_DEPTH:
                skipped += 1
                continue
            try:
                with os.scandir(cur) as scan:
                    entries = sorted(scan, key=lambda item: item.name)
            except OSError:
                skipped += 1
                continue
            for entry in entries:
                if too_many or too_big:
                    break
                name = entry.name
                if name.startswith(".") or name == ".trash":
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    if _is_protected(st, entry.path):   # 保留命名空间不下降
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((entry.path, depth + 1))
                    elif entry.is_file(follow_symlinks=False):
                        add_file(entry.path)
                except OSError:
                    skipped += 1
        if len(files) == before and not (too_many or too_big):
            empty_dirs.append(path)
    return {"files": files, "count": len(files), "bytes": total,
            "empty_dirs": empty_dirs, "skipped": skipped,
            "too_many": too_many, "too_big": too_big}


def _zip_dir_arcnames(st, dir_paths, file_names):
    """空目录的归档条目名（尾随 `/`），与文件条目一起去重。"""
    roots_real = st.get("roots_real") or []
    seen = set(file_names)
    out = []
    for path in dir_paths:
        _root, rel, alias = _raw_parts(roots_real, path)
        rel = (rel or "").replace("\\", "/").strip("/")
        if not rel:
            rel = os.path.basename(path) or "root"
        name = rel + "/"
        if name in seen and alias:
            name = alias + "/" + rel + "/"
        n = 2
        while name in seen:
            name = "%s (%d)/" % (rel, n)
            n += 1
        seen.add(name)
        out.append(name)
    return out


def _zip_session_id(st):
    """把 plan 绑定到当前会话（CSRF 每 session 唯一，且不在 URL 里）。"""
    return hashlib.sha256((st.get("csrf") or "").encode("utf-8")).hexdigest()


def _zip_open_checked(st, path):
    """/打包前复查路径；软链/非普通文件/根外一律返回 None。

    plan 只存 realpath，plan 有效期内路径可被替换成软链/FIFO；这里在 open 前
    重新 lstat + realpath 归属校验，并用 O_NOFOLLOW|O_NONBLOCK 兜底，避免读根外
    文件或阻塞全局 _ZIP_LOCK。
    """
    try:
        if os.path.islink(path):
            return None
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            return None
        real = os.path.realpath(path)
        roots = st.get("roots_real") or []
        if roots:
            if not _within_roots(real, roots):
                return None
        else:
            # 无服务根时回查白名单，快照在锁内取（与注册写侧互斥）。
            with _STATE_LOCK:
                known = set((st.get("files") or {}).values())
            if path not in known:
                return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                return None
            return os.fdopen(fd, "rb")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
    except OSError:
        return None


def _zip_plan_store(st, picked, dir_entries):
    """暂存 plan 结果（含服务端算好的路径），提交时直接流式发送，避免二次遍历。"""
    now = time.time()
    with _ZIP_PLANS_LOCK:
        for key in [k for k, v in _ZIP_PLANS.items() if v["expires"] <= now]:
            _ZIP_PLANS.pop(key, None)
        while len(_ZIP_PLANS) >= _ZIP_PLAN_MAX:
            oldest = min(_ZIP_PLANS, key=lambda key: _ZIP_PLANS[key]["created"])
            _ZIP_PLANS.pop(oldest, None)
        pid = secrets.token_urlsafe(18)
        _ZIP_PLANS[pid] = {"files": list(picked["files"]), "dirs": list(dir_entries),
                           "count": picked["count"], "bytes": picked["bytes"],
                           "skipped": picked["skipped"], "sid": _zip_session_id(st),
                           "created": now, "expires": now + _ZIP_PLAN_TTL}
    return pid


def _zip_plan_take(st, pid):
    """取出并作废 plan；过期/不属于当前会话/不存在都返回 None。"""
    if not isinstance(pid, str) or not pid:
        return None
    now = time.time()
    with _ZIP_PLANS_LOCK:
        entry = _ZIP_PLANS.pop(pid, None)
    if not entry or entry["expires"] <= now:
        return None
    if not _auth_const_eq(entry["sid"], _zip_session_id(st)):
        return None
    return entry


def _zip_limit_error(picked):
    """把收集结果翻成用户可读的 413 文案；未超限返回 None。"""
    if picked["too_big"]:
        return "目录过大：超过 10 GiB，请缩小选择范围"
    if picked["too_many"] and picked["count"] >= _ZIP_MAX_FILES:
        return "目录过大：超过 10000 个文件，请缩小选择范围"
    if picked["too_many"]:
        return "目录过大：目录数量超过上限，请缩小选择范围"
    return None
