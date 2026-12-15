# preview_service.py — run 模式的根/目录索引与刷新
# _service_state/_refresh/_scan 等索引状态；_PreviewHandler 仍在 preview.py。
# 依赖方向：preview_state 在前；preview.py 从本模块导入。

try:
    from .auth import _auth_connect
    from .core import (
        _PV_DATA_DIRNAME,
        _STATE_LOCK,
        _USB_MARKER,
        _bump_index_rev,
        _is_protected,
        _root_alias,
        _within_roots,
    )
    from .preview_state import _register_files, _subdirs_of
except ImportError:
    pass  # 合并模式：auth/core/preview_state 先拼接，名字已在全局空间

import hashlib
import os
import secrets
import sqlite3
import time


def _service_publish_dirs(st, root):
    """发布某个根的直接子目录（服务模式：跳软链；隐藏项目默认跳过， 可开）。"""
    try:
        real = os.path.realpath(root)
    except OSError:
        return []
    if (os.path.islink(root) or real != root
            or not _within_roots(real, st.get("roots_real") or [])):
        return []
    with _STATE_LOCK:

        recs = [rec for rec in _subdirs_of(
            root, st["roots_real"], no_symlink=True,
            show_hidden=bool(st.get("show_hidden")))
            if not _is_protected(st, rec["path"])]
        out = []
        for rec in recs:
            did = st["dir_ids"].get(rec["path"])
            if did is None:
                did = "d%d" % st["next_dir"]
                st["next_dir"] += 1
                st["dir_ids"][rec["path"]] = did
            st["dir_paths"][did] = rec["path"]
            out.append(dict(rec, id=did))
        st["dirs"][root] = out
        return out


def _service_scan_dir(st, path):
    """扫描一个目录的直属普通文件（跳过隐藏项与软链），登记进状态。

    返回 `(entries, 新增数)`；失败分支也返回 `([], 0)`（调用方 `_handle_ls` 会直接
    解包，旧版 `return 0` 在目录消失时抛 TypeError 断连）。

    `os.scandir` 的 DirEntry 缓存 `is_file/stat`，并把 stat 直接交给
    `_register_files`，避免 listdir + 逐项 islink/isfile/stat 的重复系统调用。
    入口复查 realpath/归属，缓存目录被换成根外软链时不再扫描。
    """
    roots = st.get("roots_real") or []
    try:
        real = os.path.realpath(path)
    except OSError:
        return [], 0
    if (os.path.islink(path) or real != path or not _within_roots(real, roots)
            or _is_protected(st, real)):
        return [], 0
    paths = []
    try:
        with os.scandir(path) as it:
            for entry in sorted(it, key=lambda e: e.name):
                if entry.name == _PV_DATA_DIRNAME or _is_protected(st, entry.path):
                    continue
                # USB 寻盘标记是保留名，不进 files/raw_map（隐藏开关也不发布）。
                if st.get("usb") and entry.name == _USB_MARKER:
                    continue
                if entry.name.startswith(".") and not st.get("show_hidden"):
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    stat_result = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                paths.append((entry.path, stat_result))
    except OSError:
        return [], 0
    entries, count = _register_files(st, paths, no_symlink=True, trusted=True)
    return entries, count


def _service_scan_top_files(st):
    """扫描每个允许根的直属普通文件（启动时用）。"""
    total = 0
    for root in st["roots_real"]:
        result = _service_scan_dir(st, root)
        if isinstance(result, tuple):
            total += result[1]
    return total


def _service_state(roots, show_hidden=False, protected_paths=(), usb=False):
    """构建常驻服务的可浏览状态：每个允许根的直属文件/目录，按需再展开。

    `usb=True` 让扫描在首轮就把 `_USB_MARKER` 当保留名跳过（隐藏开关重建索引时
    USB 标志还没机会后置，必须在构建期带上）。
    """
    roots_real = [root["path"] for root in roots]
    protected = []
    for raw in protected_paths or ():
        if not raw:
            continue
        try:
            path = os.path.realpath(str(raw))
        except OSError:
            continue
        if not _within_roots(path, roots_real):
            continue
        if path not in protected:
            protected.append(path)
    st = {
        "service": True,
        # USB 面标记，构建期就要参与扫描过滤（见 docstring）。
        "usb": bool(usb),
        "show_hidden": bool(show_hidden),
        # 服务自身数据/配置/插件目录；即使 show_hidden 也不发布/不写。
        "protected_paths": protected,
        # 0.41.1：索引代数。每次重建（隐藏开关）或重启都换新值；页面随写请求回传，
        # 不匹配即 409「索引已过期」——防止旧标签页的 key/dir_id 落到重建后的另一份索引。
        "epoch": secrets.token_hex(8),
        # 索引修订号；写路径单调递增，`/refresh?since=` 用它判变更。
        "index_rev": 0,
        "prefix": "/",
        "token": "",
        "single": None,
        "single_media": False,
        "files": {},
        "names": {},
        "raw_map": {},
        "raw_aliases": [_root_alias(roots_real, root) for root in roots_real],
        "roots_real": roots_real,
        "roots": list(roots_real),
        "root_names": {root["path"]: root["name"] for root in roots},
        # 只读根与上传目标 id——浏览器只能传 id，不能传路径。
        "root_read_only": {root["path"]: bool(root.get("read_only")) for root in roots},
        "root_ids": {},
        "upload": {},
        # 真正"打开过"的目录（`/ls` 成功列过）；刷新只重扫这些 + 根，
        # 否则会把仅发布给树的目录也递归扫下去——用户连点刷新会一层层冒出新文件。
        "loaded_dirs": {},
        "dir_ids": {},
        "dir_paths": {},
        "dirs": {},
        "next_dir": 1,
        "next_key": 1,
        "by_abspath": {},
        "expand": {},
        "ttl_note": "",
        "expires": None,
        "no_symlink": True,
        "force_download_html": True,
        # trash 计数与完整 items 缓存。
        "trash_count_cache": None,
        "trash_items_cache": None,
        # 目录 mtime 签名；未变化时 /refresh 不再重扫/回全量。
        "dir_sig": {},
        "last_full_refresh": 0.0,
        # 扫描时缓存的 root/rel/alias/size/mt；页面每文件只 stat 一次。
        "file_meta": {},
    }
    root_sigs = {}
    for root in roots_real:
        try:
            root_sigs[root] = os.stat(root).st_mtime_ns
        except OSError:
            pass
    for root in roots_real:
        _service_publish_dirs(st, root)
        # 根自身也要有一个 dir_id：上传接口只收 id，顶层（未进入子目录）也要能定位。
        rid = "d%d" % st["next_dir"]
        st["next_dir"] += 1
        st["root_ids"][root] = rid
        st["dir_paths"][rid] = root
    _service_scan_top_files(st)
    st["dir_sig"] = root_sigs
    st["last_full_refresh"] = time.time()
    return st


def _index_sig(st):
    """当前索引的轻量签名（file_meta 的 path/size/mt_ns + 目录 id/path）。

    只在 full scan 前后比较；不 stat 文件，不参与页面输出。
    """
    h = hashlib.sha256()
    h.update(b"1" if st.get("show_hidden") else b"0")
    meta = st.get("file_meta") or {}
    # 读侧在 _STATE_LOCK 内快照，避免迭代 dict 视图时被写侧改大小（RLock 可重入）。
    with _STATE_LOCK:
        file_paths = list((st.get("files") or {}).values())
        dir_items = [(parent, list(recs)) for parent, recs in
                     list((st.get("dirs") or {}).items())]
    for path in sorted(file_paths):
        m = meta.get(path) or {}
        h.update(("%s\0%d\0%d\n" % (
            path, int(m.get("size") or 0), int(m.get("mt_ns") or 0))
        ).encode("utf-8", "replace"))
    for parent, recs in dir_items:
        for rec in recs:
            h.update(("%s\0%s\n" % (rec.get("id", ""), rec.get("path", ""))
                      ).encode("utf-8", "replace"))
    return h.hexdigest()


def _service_refresh_files(st, force=False):
    """常驻服务刷新：重扫**根 + 用户真正打开过的目录**，并补发新子目录。

     只重扫根直属文件太窄； 改成扫"所有已发布目录"又太宽——`dir_paths` 里有大量
    仅用于画树的目录，每刷新一次就往下多扫一层，用户连点刷新会不断冒出"新文件"（真机
    实测：35→55→19→5→0）。现在只扫 `loaded_dirs`（`/ls` 成功列过的目录）+ 根；新子目录
    照旧发布进树，但内容等真正打开再登记（保持懒加载，也避免一次刷新爬完整棵树）。

    每轮先 stat 目录 mtime；未变化且未到 60s full reconcile 时直接跳过重扫。
    返回 `(added, changed)`；`changed=False` 时调用方只回小响应，不传全量索引。
    """
    with _STATE_LOCK:
        now = time.time()
        full = bool(force) or (now - float(st.get("last_full_refresh") or 0) >= 60)
        sig_before = _index_sig(st) if full else None
        added = 0
        changed = False
        sigs = st.setdefault("dir_sig", {})
        paths = set(st.get("roots_real") or []) | set((st.get("loaded_dirs") or {}).keys())
        for path in sorted(paths):
            if not os.path.isdir(path):
                continue
            try:
                real = os.path.realpath(path)
            except OSError:
                continue
            if (os.path.islink(path) or real != path
                    or not _within_roots(real, st.get("roots_real") or [])):
                continue
            try:
                sig = os.stat(path).st_mtime_ns
            except OSError:
                continue
            dir_changed = sigs.get(path) != sig
            if not full and not dir_changed:
                continue
            # 先取 sig 再扫描：扫描期间的新增会让下一轮看到新 mtime，不会漏。
            _service_publish_dirs(st, path)     # 新子目录补发 id（已存在的不换号）
            added += _service_scan_dir(st, path)[1]
            sigs[path] = sig
            if dir_changed:
                changed = True
        if full:
            # full 只用来兜内容-only 修改；签名没变就不回 1.2MB 全量。
            if _index_sig(st) != sig_before:
                changed = True
            st["last_full_refresh"] = now
        if changed:
            _bump_index_rev(st)      # 外部改动也要让其他客户端看到
            return added, changed
        return added, changed


def _service_rebuild_index(st, show_hidden):
    """切换隐藏文件显示后**从根重建服务索引**（页面随后 reload）。

    只替换可浏览字段，保留 auth/data_dir/upload/trash 等运行时配置；`loaded_dirs`
    一并清空——隐藏项变化后重新进入目录即可，避免半新半旧的目录状态。
    """
    with _STATE_LOCK:
        roots = [{"path": p,
                  "name": (st.get("root_names") or {}).get(p, os.path.basename(p)),
                  "read_only": bool((st.get("root_read_only") or {}).get(p))}
                 for p in (st.get("roots_real") or [])]
        fresh = _service_state(roots, show_hidden=bool(show_hidden),
                               protected_paths=st.get("protected_paths") or [],
                               usb=bool(st.get("usb")))
        for key in ("files", "names", "raw_map", "raw_aliases", "roots_real", "roots",
                    "root_names", "root_read_only", "root_ids", "dir_ids", "dir_paths",
                    "dirs", "next_dir", "next_key", "by_abspath", "loaded_dirs",
                    "show_hidden", "epoch", "protected_paths",
                    "trash_count_cache", "trash_items_cache", "dir_sig",
                    "last_full_refresh", "file_meta"):
            st[key] = fresh[key]
        _bump_index_rev(st)          # 重建索引（隐藏开关）也必须让旧 rev 失效
        return st


def _service_counts(st):
    """索引/管理页的三个角标一次连接取齐（shares / hosting / edited）。"""
    data_dir = st.get("data_dir")
    zero = {"shares": 0, "hosting": 0, "edited": 0}
    if not data_dir:
        return zero
    try:
        conn = _auth_connect(data_dir)
        try:
            now = time.time()
            shares = conn.execute(
                "SELECT COUNT(*) FROM shares WHERE revoked_at=0 AND expires_at>?",
                (now,)).fetchone()[0]
            hosting = conn.execute("SELECT COUNT(*) FROM hosting").fetchone()[0]
            edited = conn.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM share_revisions"
                " GROUP BY share_id, ord)").fetchone()[0]
            return {"shares": int(shares or 0), "hosting": int(hosting or 0),
                    "edited": int(edited or 0)}
        finally:
            conn.close()
    except sqlite3.Error:
        return zero
