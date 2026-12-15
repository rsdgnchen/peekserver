# preview_state.py — 预览/服务共享的状态与文件条目助手
# raw key/map、目录遍历、条目/登记、/pv token/CSP 与小工具；_PreviewHandler 仍在 preview.py。
# 依赖方向：core 在前；preview.py 从本模块导入。

try:
    from .core import (
        _DISK_EXTS,
        _EDIT_EXTS,
        _PV_DATA_DIRNAME,
        _STATE_LOCK,
        _TRASH_DIR,
        _bump_index_rev,
        _index_type,
        _raw_parts,
        _within_roots,
    )
except ImportError:
    pass  # 合并模式：core 先拼接，名字已在全局空间

import base64
import hashlib
import hmac
import json
import os
import stat
import threading
import time
from urllib.parse import quote as _quote

_PER_PAGE = 100  # 客户端默认每页条数；serve 返回的 pages 按它估算，仅供参考
# 单次预览文件数硬保护（防病态输入；正常集合由分页承载，不再设小上限）
_HARD_MAX_FILES = 5000
# 无 JS 兜底清单上限；超出只给提示，避免 5000 条重复链接撑大页面。
_NOSCRIPT_MAX = 500


def _noscript_note(total):
    """无 JS 兜底清单被截断时的提示行。"""
    if total <= _NOSCRIPT_MAX:
        return ""
    return ('<li>仅显示前 %d 项（共 %d 项）；启用 JavaScript 查看全部</li>'
            % (_NOSCRIPT_MAX, total))


# 连接级读超时。必须设在 handler（`StreamRequestHandler.setup` 读 `self.timeout`），
# 设 `httpd.timeout` 无效——`serve_forever` 明确忽略它（标准库文档）。只连不发的客户端
# 最多占线程 60s；正常上传只要持续有数据就不受影响（`receive` 的 30s idle 另有覆盖）。
_HTTP_TIMEOUT = 60

# `handle_error` 的一行日志节流（同类异常 60s 内只打印一次）。刻意不复用
# `auth._auth_stderr_allowed`：preview 不以 auth 为依赖方向（避免包模式新增环）。
_PV_ERR_LAST = {}
_PV_ERR_LOCK = threading.Lock()


def _preview_stderr_allowed(key, window=60):
    """同类异常在 window 秒内是否允许再打印一行（模块级 dict + 锁，参考 auth 同名助手）。"""
    now = time.time()
    with _PV_ERR_LOCK:
        last = _PV_ERR_LAST.get(key)
        if last is not None and now - last < window:
            return False
        _PV_ERR_LAST[key] = now
        if len(_PV_ERR_LAST) > 256:
            for old_key, ts in list(_PV_ERR_LAST.items()):
                if now - ts > window * 4:
                    _PV_ERR_LAST.pop(old_key, None)
    return True


# 版本号 `_PEEK_VERSION` 定义在 config.py（**单一来源**）：合并产物由先拼接的
# config 提供，包模式经上方 `.config` 导入。server 写状态文件的 `version`、
# `preview_version_mismatch()` 都比对它——不再依赖"cli.py 后拼接侥幸可见"。
# 无常规文件可服务时的提示（用户输入问题，非服务故障——精确点明病因）
NO_SERVABLE_FILES_MSG = "路径中没有可服务的文件"


# 注入上限：覆盖层要整文件进内存；超过则退回原样裸 serve（宁可没胶囊，不改坏字节）
_SINGLE_INJECT_MAX = 8 * 1024 * 1024


#  单文件模式自动登记的兄弟资产上限：单文件 HTML 的相对引用要能闭环，
# 但一个目录可能有上万文件——只登记前 N 个直属文件，超限时退回"只服务自身"
# （相对引用 404，**不静默给错文件**）。
_SINGLE_ASSET_MAX = 500


def _download_ascii_name(fname):
    """Content-Disposition 的 ASCII 回退名：中文/非 ASCII 用 download+扩展名。

    `filename*` 给浏览器中文名；curl -OJ 只认 ASCII `filename`，回退为空会只剩
    扩展名（实测 `我想了下.md` 落成 `.md`），故非 ASCII stem 一律用 download。
    """
    stem, ext = os.path.splitext(os.path.basename(str(fname or "")))

    def clean(value):
        return "".join(ch for ch in value
                       if ch.isprintable() and ch not in '\\/:*?"<>|').strip()

    ascii_stem = clean(stem.encode("ascii", "ignore").decode("ascii")) or "download"
    ascii_ext = clean(ext.encode("ascii", "ignore").decode("ascii"))
    if ascii_ext and not ascii_ext.startswith("."):
        ascii_ext = "." + ascii_ext
    return ascii_stem + ascii_ext


def _raw_key(root_alias, relpath):
    """`raw_map` 的键 = `<根别名>/<根内相对路径>`。

    **必须与 URL 同一命名空间**（初版踩过：键用绝对路径、URL 用相对路径，精确命中
    永远不成立，最后全落到 basename 兜底上）。根别名按根的顺序取 `r1`/`r2`…，故：
    - **多个服务根**下同 relpath 的文件各有一条互不遮蔽的键（初版用"取首个"会互相遮蔽）；
    - 单个根等价于现在的 `raw/<relpath>`，名字可读；
    - 别名带数字，不会与真实文件名（`a`/`b`）混淆。
    无归属根（非目录入参的单文件）没有别名，直接退回裸 relpath（=basename）；
    多个这种文件同名时的键冲突由 `_raw_map_build` 按文件顺序唯一化。
    """
    if not root_alias:
        return relpath
    return root_alias + "/" + relpath


def _raw_key_of(roots_real, abspath):
    """`abspath → raw_map 键`。"""
    _root, rel, alias = _raw_parts(roots_real, abspath)
    return _raw_key(alias, rel)


def _raw_map_build(roots_real, files, names):
    """`serve` 的 `raw/` 查表：按文件顺序建 `raw_map`，键冲突时唯一化。

    签名与返回：
    - `roots_real`：服务根 realpath 列表（可空——显式文件参数不产生根）；
    - `files`：最终文件集合（已去重/截断，顺序即取号顺序）；
    - `names`：`realpath -> 展示名`；
    - 返回 `(raw_map, file_raw_key)`：
      `raw_map` 为 `raw/` 键 -> 文件键（`<序号>-<展示名>`），即父进程写进
      `raw_map` / 状态文件的表；`file_raw_key` 为文件键 -> 唯一化后的 `raw/` 键，
      供 `_file_entry` 生成 `u`/`k2`（保证同名文件两条 entry 的 URL 不同）。

    **唯一化规则**：`_raw_key_of` 对"无根归属"（非目录入参的单文件）退回裸 basename，
    不同目录的同名文件会得到同一键，旧实现里后者静默覆盖前者（点第一个预览/相对资源
    打到第二个文件）。这里按文件顺序处理：首个保持原键，后续依次 `原键~2`、`原键~3`…
    （循环到不与已占用键冲突为止，故也不会撞上真实名叫 `x.html~2` 的文件）。

    `~` 在 URL 里无需转义（`_quote(..., safe="/-._~")` 保留）；这些键**只用于查表**
    （`_raw_lookup` 精确命中 / `_serve_asset` 的精确 `.get`），绝不拼磁盘路径——
    路径始终来自白名单 `files` 表。basename 兜底仍只认完整末段，唯一化键不会误命中。
    """
    raw_map = {}
    file_raw_key = {}
    for i, p in enumerate(files, start=1):
        key = "%d-%s" % (i, names.get(p) or os.path.basename(p))
        base = _raw_key_of(roots_real, p)
        rk = base
        n = 2
        while rk in raw_map:
            rk = "%s~%d" % (base, n)
            n += 1
        raw_map[rk] = key
        file_raw_key[key] = rk
    return raw_map, file_raw_key


def _raw_lookup(raw_map, rel, aliases=()):
    """`GET /<token>/raw/<rel>` 的查表：精确路径 → 唯一 basename 兼容。

    - **精确**：`rel` 就是 URL 里的根内相对路径（`r1/sub/page.html`、`r1/page.html`）
      ——层级命名空间下每个文件一条**互不遮蔽**的键，这是主路径；
    - **basename 兼容**：旧链接/未登记形态按 basename 兜底，但**仅当该 basename 在表内
      唯一命中**时放行；多命中一律 404（宁可 404，也不给错文件）。

    兜底只对**裸文件名**生效、且会去掉开头的根别名段：带路径段的请求若没精确命中，
    按 basename 找毫无意义（会命中任意目录的同名文件，把层级这一步整个架空）。

    无根归属的同名文件在表里是 `x.html` / `x.html~2` 这类唯一化键——精确请求
    各取各的；`x.html~2` 的末段与 `x.html` 不同，basename 兜底不会误命中。
    """
    if not raw_map:
        return None
    if rel in raw_map:
        return raw_map[rel]
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    name = parts[-1]
    if len(parts) == 2 and parts[0] in set(aliases):
        parts = parts[1:]          # `r1/pic.png`：去掉根别名后仍是裸名字
    if len(parts) != 1:
        return None
    hits = [v for k, v in raw_map.items() if k.replace("\\", "/").split("/")[-1] == name]
    if len(hits) == 1:
        return hits[0]
    return None


def _child_stats(dirpath, show_hidden=False):
    """目录的直接子项数 + 是否有子目录（默认跳过隐藏项；不做递归统计）。

    侧栏树的展开箭头只能看"有没有子目录"，不能看子项数——只有文件的目录
    （如 `.archive` 里一个 md）此前也会长出箭头，点了没有下一级。这里一次 scandir
    同时数子项与判子目录（找到第一个子目录后不再 stat 其余项）。
    服务模式开启 `show_hidden` 时把 `.` 项计入（`.trash` 始终排除）。
    """
    entries, has_sub = 0, False
    try:
        with os.scandir(dirpath) as it:
            for entry in it:
                if entry.name == _PV_DATA_DIRNAME:
                    continue
                if entry.name.startswith("."):
                    if not show_hidden or entry.name == _TRASH_DIR:
                        continue
                entries += 1
                if not has_sub and entry.is_dir():
                    has_sub = True
    except OSError:
        return 0, False
    return entries, has_sub


def _subdirs_of(dirpath, roots_real, no_symlink=False, show_hidden=False):
    """目录的直接子目录（默认跳过隐藏项/软链外逃；`show_hidden` 只服务模式用）。

    只把 realpath 仍在服务根内的目录发布出去：软链指向根外时**不给 id、不可导航**，
    这样"按需展开"不会成为绕过服务根的通道。`no_symlink=True`（常驻服务）连根内软链也不发布。
    """
    out = []
    try:
        with os.scandir(dirpath) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        return out
    for entry in entries:
        name = entry.name
        if name == _PV_DATA_DIRNAME:
            continue
        if name.startswith(".") and (not show_hidden or name == _TRASH_DIR):
            continue
        try:
            if no_symlink and entry.is_symlink():
                continue
            if not entry.is_dir():
                continue
            full = entry.path
            # 服务模式的父目录已 realpath 且已排除软链，非软链子目录即真实路径。
            real = os.path.abspath(full) if no_symlink else os.path.realpath(full)
        except OSError:
            continue
        if not _within_roots(real, roots_real):
            continue
        entries_count, has_sub = _child_stats(full, show_hidden)
        out.append({"name": name, "path": full, "dir": dirpath,
                    "n": entries_count, "sub": 1 if has_sub else 0})
    return out


def _navigable_subdirs(roots_real):
    """所有服务根下**可发布/可导航**的直接子目录。

    与 `_PreviewServer.start` 发布目录**同源**（内部就是逐根的 `_subdirs_of`：跳过隐藏项、
    realpath 不在根内的软链不发布），故两处判定不会漂移。两个调用点：
    - **启动守卫**（`serve_preview_files` / `_PreviewServer.start`）：服务根下只有子目录、
      没有直属文件时，页面仍能列出这些目录并按需展开（目录是一等条目），故"无文件"不再是
      拒绝启动的理由；
    - **如实披露**：`serve` 返回可进入的目录数，否则终端只说"可服务 0 个文件"，看着像空的。

    只做"有没有 / 有多少"的计数，**不建立 id**（id 由 daemon 的 `start()` 分配，见）。
    """
    out = []
    for r in roots_real or []:
        out.extend(_subdirs_of(r, roots_real))
    return out


def _dedup_files(paths):
    """把展开出的路径**解析为真实路径**并按 realpath 去重。

    返回 `(real_files, names)`：`real_files` 是去重后的 realpath 列表（保持首次出现顺序），
    `names` 是 `realpath -> 展示用 basename`（**首次出现**的那个名字）。

    动机：`peekserver serve real/ linkdir/ alink.txt`——同一批文件经真实目录、软链
    目录、软链文件三种入口，旧实现按 `abspath` 存 → `served: 5` 且页面出现重复条目。
    现在同一文件只留一条；显示名取**用户先传进来的那个**，故页面看起来仍是自己给的名字，
    真实路径只用于 IO/身份/详情面板。

    顺带收益：`dev+ino+ctime_ns` 身份判据在软链别名间不再自相矛盾（同一 inode 只有一个路径形态）。
    """
    real_files, names = [], {}
    for p in paths or []:
        try:
            rp = os.path.realpath(p)
        except OSError:
            continue
        if rp in names:
            continue
        names[rp] = os.path.basename(rp) or os.path.basename(p)
        real_files.append(rp)
    return real_files, names


def _real_roots(paths):
    """服务根目录的 realpath 列表（去重、保序）。

    **必须与文件同一口径**：模板判"顶层/直属"用的是 `ROOTS.indexOf(x.dir)`——
    若 `x.dir` 是 realpath 而 `ROOTS` 还是软链原形态，顶层文件会被判成"不在当前位置"
    而从内容区整片消失。
    """
    out = []
    for p in paths or []:
        ap = os.path.abspath(os.path.expanduser(str(p)))
        if not os.path.isdir(ap):
            continue
        try:
            rp = os.path.realpath(ap)
        except OSError:
            continue
        if rp not in out:
            out.append(rp)
    return out


def _state_prefix(st):
    """当前服务的 URL 前缀：预览 `/<token>/`，常驻服务 `/`。"""
    if st and st.get("prefix"):
        return st["prefix"]
    return "/" + (st.get("token") or "") + "/"


def _state_base(st):
    """页面链接前缀（与 `_state_prefix` 同口径；服务根为 `/`）。"""
    return _state_prefix(st)


def _force_download_html(st, target):
    """常驻服务对 html/htm/svg 一律强制下载，预览模式保持原行为。"""
    return (bool(st.get("force_download_html"))
            and os.path.splitext(target)[1].lower() in (".html", ".htm", ".svg"))


def _file_entry(key, abspath, base, name=None, roots_real=None, force_download_html=False,
                st=None, stat_result=None, raw_parts=None):
    """预览页的单个文件条目（页面索引与按需展开共用——"单一数据源"）。

    `key` 是白名单键（`<序号>-<文件名>`），`base` 是 `/<token>/` 前缀。
    `name` 是**显式展示名**：去重后 `abspath` 是 realpath，键与 URL 里的名字
    可能是软链别名，故不再从键反推——缺省仍回退键内名字（懒展开的动态条目即这种情形）。
    `roots_real`：给出 html/htm 的 `raw/` URL 用**根内相对路径**（层级命名
    空间）；返回体里带 `r`/`k2` 两个内部字段（raw relpath 与 raw_map 键），供注入索引的
    `<noscript>` 与 `ls` 复用，避免每行重算。
    `force_download_html`：常驻服务里 html/htm/svg 一律走 `dl/`，但类型
    按真实扩展名给（html；svg 归 img），并加 `dl:1`；客户端见 `dl` 只下载、不进灯箱。
    `` 的 disk 桶（iso/img 等）同样 `dl:1`，下载专用。
    `stat_result`/`raw_parts` 由扫描或页面循环预先算好，避免重复 stat/realpath；
    缺省仍自行计算，预览/单文件路径行为不变。
    """
    raw_bn = name if name else (key.split("-", 1)[1] if "-" in key else key)
    ext = os.path.splitext(raw_bn)[1].lower()
    if stat_result is not None:
        size = int(stat_result.st_size)
        mt = float(stat_result.st_mtime)
    else:
        try:
            size = os.path.getsize(abspath)
        except OSError:
            size = 0
        try:
            mt = os.path.getmtime(abspath)
        except OSError:
            mt = 0
    force_download = bool(force_download_html) and ext in (".html", ".htm", ".svg")
    download_only = force_download or ext in _DISK_EXTS
    # HTML 走 **raw/<根别名>/<根内相对路径>** 命名空间（不是 f/<键>）——否则页内
    # 相对引用（src="图.png"、href="a.css"）会被解析成 f/图.png 而 404；层级化后子目录
    # 页面同理，且页面的所在层级与磁盘一致（相对引用自然闭环）。
    if raw_parts is not None:
        raw_root, raw_rel, raw_alias = raw_parts
    else:
        raw_root, raw_rel, raw_alias = _raw_parts(roots_real, abspath)
    raw_url_rel = _raw_key(raw_alias, raw_rel)
    # 无根归属的同名文件 raw 键被唯一化成 `x.html~2`（`_raw_map_build`），URL/`k2`
    # 必须用唯一化后的键——否则两条 entry 的 `u` 相同，点第一个预览会打开第二个文件。
    # 反查表只由 serve 状态提供（服务模式键天然唯一、不设此表），缺失时行为同旧版。
    if st is not None:
        raw_url_rel = (st.get("raw_by_key") or {}).get(key) or raw_url_rel
    if download_only:
        url = base + "dl/" + key
    else:
        url = (base + "raw/" + raw_url_rel) if ext in (".html", ".htm") else (base + "f/" + key)
    entry = {"n": raw_bn, "k": key, "u": _quote(url, safe="/-._~"),
             "r": raw_rel, "k2": raw_url_rel, "ra": raw_alias,
             "d": _quote(base + "dl/" + key, safe="/-._~"),
             "t": _index_type(ext, abspath), "s": size, "mt": mt,
             "p": abspath, "dir": os.path.dirname(abspath)}
    if download_only:
        entry["dl"] = 1
    # 源码视图的相对引用基址（文本/HTML/SVG 都用它解析 `![](pic.png)` / `[x](a.md)`）。
    # 与 raw/ 路由同一命名空间：<base>raw/<根别名>/<目录>/，根直属文件即 <base>raw/<别名>/。
    raw_dir = os.path.dirname(raw_rel)
    rb_rel = _raw_key(raw_alias, raw_dir).rstrip("/") if (raw_dir or raw_alias) else ""
    entry["rb"] = _quote(base + "raw/" + (rb_rel + "/" if rb_rel else ""), safe="/-._~")
    if force_download:
        # 服务模式 HTML/SVG 的源码视图标记。下载语义（dl）不变。
        entry["tx"] = 1
        # 沙箱渲染入口；与 raw/ 同一层级命名空间，页内相对引用可闭环。
        entry["pv"] = _quote(base + "pv/" + _pv_token(st, raw_alias, raw_rel) + "/" + raw_url_rel,
                             safe="/-._~")
        # HTML 额外签一个联网版 capability（`pvn`），由预览头 online 开关切换。
        if os.path.splitext(raw_url_rel)[1].lower() in (".html", ".htm"):
            entry["pvn"] = _quote(
                base + "pv/" + _pv_token(st, raw_alias, raw_rel, True) + "/" + raw_url_rel,
                safe="/-._~")
    return entry


def _register_files(st, paths, no_symlink=False, trusted=False):
    """把一批真实路径登记进白名单（预览 `ls`/刷新与常驻服务共用）。

    按 **realpath** 去重（软链别名不重复上页面）、新条目顺延取号（`next_key`）、
    并同步维护 `names` 与 `raw_map`；`no_symlink=True`跳过软链。
    返回 `(entries, added)`；调用方负责落盘与响应。
    """
    with _STATE_LOCK:

        base = _state_base(st)
        st.setdefault("names", {})
        st.setdefault("raw_map", {})
        st.setdefault("file_meta", {})
        seen = set()
        entries, added = [], 0
        for item in paths:
            stat_result = None
            p = item
            if isinstance(item, tuple):
                p, stat_result = item
            if no_symlink and not trusted and os.path.islink(p):
                continue
            try:
                # 只有 scandir 产出的 trusted 条目可跳过 realpath（父目录已 realpath
                # 且已排除软链）；上传/新建/改名等调用仍做 realpath，保持原有边界。
                full = (os.path.abspath(p) if (no_symlink and trusted)
                        else os.path.realpath(p))
            except OSError:
                continue
            if stat_result is None:
                try:
                    stat_result = os.stat(full)
                except OSError:
                    continue
            if not stat.S_ISREG(stat_result.st_mode) or full in seen:
                continue
            seen.add(full)
            name = os.path.basename(full)
            key = st["by_abspath"].get(full)
            if key is None:
                key = "%d-%s" % (st["next_key"], name)
                st["next_key"] += 1
                st["files"][key] = full
                st["by_abspath"][full] = key
                added += 1
            st["names"].setdefault(full, name)
            rp = _raw_parts(st.get("roots_real") or [], full)
            entry = _file_entry(key, full, base, st["names"].get(full) or name,
                                st.get("roots_real"),
                                force_download_html=bool(st.get("force_download_html")),
                                st=st, stat_result=stat_result, raw_parts=rp)
            st["raw_map"].setdefault(entry["k2"], key)
            st["file_meta"][full] = {
                "root": rp[0], "rel": rp[1], "alias": rp[2],
                "size": int(stat_result.st_size),
                "mt": float(stat_result.st_mtime),
                "mt_ns": int(stat_result.st_mtime_ns),
            }
            entries.append((key, full, entry))
        if added:
            _bump_index_rev(st)      # 新增文件即递增索引修订号
        return entries, added


def _editable_file(st, path, root=None):
    """该文件在**当前模式**下是否可编辑（服务模式 + 可编辑扩展名 + 非只读根）。

    预览模式（serve）没有会话/CSRF、按设计只读，故一律 False；页面与 `/ls`、`/refresh`
    共用这一判据，避免两处各写一份而漂移。已知 root 时不再重算 `_raw_parts`。
    """
    if not st.get("service"):
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext not in _EDIT_EXTS:
        return False
    if root is None:
        root = _raw_parts(st.get("roots_real") or [], path)[0]
    return bool(root and not (st.get("root_read_only") or {}).get(root))


def _renamable_file(st, path, root=None):
    """该文件在当前模式下可否重命名（服务模式 + 非只读根；不限扩展名）。

    预览头点文件名改名只对可写根开放；分享/`serve`/只读根不显示入口。
    """
    if not st.get("service"):
        return False
    if root is None:
        root = _raw_parts(st.get("roots_real") or [], path)[0]
    return bool(root and not (st.get("root_read_only") or {}).get(root))


def _client_files(st):
    """当前仍在磁盘上的文件条目（只带页面需要的字段；预览与服务共用）。"""
    base = _state_base(st)
    names = st.get("names") or {}
    roots_real = st.get("roots_real") or []
    meta = st.get("file_meta") or {}
    out = []
    # 读侧先快照——写侧持 _STATE_LOCK 时会增删 st["files"]，直接迭代视图可能
    # 抛 RuntimeError: dictionary changed size during iteration。快照本身也必须在锁内，
    # 否则 `list(dict.items())` 仍可能撞上写侧（RLock 可重入，嵌套调用安全）。
    with _STATE_LOCK:
        file_items = list(st["files"].items())
    for key, path in file_items:
        # 每文件只 stat 一次（删除即时收敛）；root/rel/alias 用扫描缓存。
        try:
            stat_result = os.stat(path)
        except OSError:
            continue
        if not stat.S_ISREG(stat_result.st_mode):
            continue
        m = meta.get(path)
        rp = (m["root"], m["rel"], m["alias"]) if m else None
        e = _file_entry(key, path, base, names.get(path), roots_real,
                        force_download_html=bool(st.get("force_download_html")),
                        st=st, stat_result=stat_result, raw_parts=rp)
        item = {k: e[k] for k in ("n", "k", "u", "d", "t", "s", "mt", "p", "dir")}
        # 文本条目带 raw 基址（Markdown 相对图片/链接）；HTML/SVG 带 tx（源码视图）。
        if e["t"] == "txt":
            item["rb"] = e["rb"]
        if e.get("tx"):
            item["tx"] = 1
        if e.get("pv"):
            item["pv"] = e["pv"]
        if e.get("pvn"):
            item["pvn"] = e["pvn"]
        root = m["root"] if m else _raw_parts(roots_real, path)[0]
        if _editable_file(st, path, root=root):
            item["w"] = 1
        if _renamable_file(st, path, root=root):
            item["rn"] = 1                 # 预览头点击改名的入口
        out.append(item)
    return out


def _client_files_snapshot(st):
    """返回与 `index_rev` 一致的 files 快照（seqlock 重试）。

    `_client_files` 逐文件 stat 时可能撞上并发写；先读 rev、构建快照、再读 rev，
    两次相同才认为快照对应当前 rev。3 次仍不稳时在锁内构建一次（单用户场景极罕见）。
    """
    for _ in range(3):
        with _STATE_LOCK:
            before = int(st.get("index_rev") or 0)
        files = _client_files(st)
        with _STATE_LOCK:
            after = int(st.get("index_rev") or 0)
        if before == after:
            return files, after
    with _STATE_LOCK:
        files = _client_files(st)
        return files, int(st.get("index_rev") or 0)


# 服务模式 HTML/SVG 的沙箱预览。CSP sandbox 与 iframe sandbox 双保险；
# connect/form/base/frame/object 全部关掉，脚本仍可执行但拿不到父页/cookie。
_PV_CSP = (
    "sandbox allow-scripts; default-src 'self' data: blob:; "
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; "
    "media-src 'self' data: blob:; connect-src 'none'; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)
# 按需联网版 CSP。sandbox / frame / object / base / form 一律不动，只放开子资源
# 与 connect-src；脚本仍在 opaque origin，读不到父页/cookie。
_PV_CSP_ONLINE = (
    "sandbox allow-scripts; default-src 'self' https: http: data: blob:; "
    "script-src 'self' 'unsafe-inline' https: http:; "
    "style-src 'self' 'unsafe-inline' https: http:; "
    "img-src 'self' https: http: data: blob:; font-src 'self' https: http: data:; "
    "media-src 'self' https: http: data: blob:; "
    "connect-src 'self' https: http: ws: wss:; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)
_PV_TTL = 3600                       # 预览 URL 的 capability 有效期；刷新页面换新 token
# 0.41.1：/pv 的类型白名单。文档本身只放行 html/htm/svg；
# 同目录的**静态资源**放行（承诺 `./app.js`、`./pic.png` 可用），
# 但 `.txt/.md/.json/.pdf` 等数据/文档类型不放行——它们不该经由预览 capability 外泄。
_PV_DOC_EXTS = {".html", ".htm", ".svg"}
_PV_ASSET_EXTS = {
    ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".ico", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac",
    ".mp4", ".m4v", ".webm", ".ogv",
}


def _pv_request_allowed(signed_rel, req_rel):
    """0.41.1：请求的 rel 是否被签发时的 rel 覆盖（文件本身或同目录静态资源）。"""
    if req_rel == signed_rel:
        return os.path.splitext(req_rel)[1].lower() in _PV_DOC_EXTS
    if os.path.dirname(req_rel) != os.path.dirname(signed_rel):
        return False
    return os.path.splitext(req_rel)[1].lower() in _PV_ASSET_EXTS


def _pv_token(st, alias, rel, net=False):
    """.41.1：给**单个文件**签发只读预览 token（沙箱 iframe 不带 cookie）。

     net 位进签名：`pv`（离线）与 `pvn`（联网）是两个独立 capability，URL 里
    改参数无法把离线 token 变成联网 token。0.41.1 起把根内相对路径也签进 HMAC：
    旧版只绑根别名，泄漏一个 `/pv` URL 即可读同根任意已发布文件；现在只能读该文件
    本身（同目录静态资源由调用方按白名单另行放行，见 `_serve_asset`）。
    """
    secret = st.get("pv_secret")
    if not secret or not alias or not rel:
        return ""
    exp = int(time.time()) + _PV_TTL
    flag = 1 if net else 0
    rel_b64 = base64.urlsafe_b64encode(rel.encode("utf-8")).decode("ascii").rstrip("=")
    msg = ("%s\0%s\0%d\0%d" % (alias, rel, flag, exp)).encode("utf-8")
    sig = hmac.new(secret, msg, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return "%d.%d.%s.%s" % (exp, flag, rel_b64, sig_b64)


def _pv_verify(st, token, sub):
    """校验 token；成功返回 `(根别名, 签发时的根内相对路径, net)`，失败返回 None。

    token 自带 rel（`exp.flag.<rel_b64>.<sig>`），调用方拿它和**请求**的 rel 比对：
    相等才算文件本身；同目录静态资源由 `_pv_request_allowed()` 另行放行。
    """
    secret = st.get("pv_secret")
    if not secret or not token or not sub:
        return None
    alias, _sep, _req_rel = sub.partition("/")
    if not alias:
        return None
    try:
        exp_s, flag_s, rel_s, sig_s = token.split(".", 3)
        exp = int(exp_s)
        flag = 1 if flag_s == "1" else 0
        rel = base64.urlsafe_b64decode(rel_s + "=" * (-len(rel_s) % 4)).decode("utf-8")
    except (TypeError, ValueError, UnicodeDecodeError):
        return None
    if not rel or exp < time.time():
        return None
    try:
        sig = base64.urlsafe_b64decode(sig_s + "=" * (-len(sig_s) % 4))
    except (TypeError, ValueError):
        return None
    expected = hmac.new(secret, ("%s\0%s\0%d\0%d" % (alias, rel, flag, exp)).encode("utf-8"),
                        hashlib.sha256).digest()
    return (alias, rel, bool(flag)) if hmac.compare_digest(sig, expected) else None

def _fmt_ttl_left(seconds):
    """剩余秒数 → mm:ss（≥1 小时为 h:mm:ss）；页面 TTL 倒计时初值。"""
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def _json_for_script(obj):
    """内联 <script> 用的 JSON（B46，评审）。

    `json.dumps` 不转义 `<`/`>`/`&`——目录里一个名为
    `a</script><script>…</script>` 的文件就能闭合模板里的 `<script>` 标签并注入
    JS（可读走 URL 里的 token 并外发预览文件），与"固定模板防 XSS"的承诺相反。
    这里把三个字符转成 \\u 形式（JSON 与 JS 字符串字面量都合法）。
    """
    return (json.dumps(obj, ensure_ascii=True)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))
