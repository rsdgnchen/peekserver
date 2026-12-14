# preview.py — 预览渲染 + 常驻服务的索引状态
# 预览模式（serve/无参）与服务模式（run）共用同一套页面渲染器；服务模式额外用
# _service_state/_refresh/_scan 维护根/目录索引，故这两块放同一模块避免 preview→server 环。
# HTTP 路由分派与 _ServiceHandler 在 routes_base.py。

try:
    from .auth import _auth_connect, _auth_const_eq, _csp_nonce, _page_csp
    from .config import PEEK_HOST, PEEK_PORT, PEEK_TTL
    from .core import (
        _AUDIO_EXTS,
        _CONTENT_TYPES,
        _DISK_EXTS,
        _EDIT_EXTS,
        _PV_DATA_DIRNAME,
        _STATE_LOCK,
        _TRASH_DIR,
        _USB_MARKER,
        _VIDEO_EXTS,
        _ZIP_TEXT_EXTS,
        _BoundedThreadingHTTPServer,
        _bump_index_rev,
        _cached_target_ok,
        _detect_lan_ip,
        _display_path,
        _expand_paths,
        _index_type,
        _is_protected,
        _raw_parts,
        _read_state_at,
        _root_alias,
        _sniff_text,
        _temp_unmark,
        _within_roots,
        _write_state_at,
    )
    from .hosting import (
        _HOSTING_ACTIVE_CSP,
        _hosting_cap_mode,
        _hosting_reserve,
        _hosting_settle,
    )
    from .plugins import _resolve_plugins
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .shares import (
        _SHARE_HISTORY_MAX_BYTES,
        _SHARE_RECV_NAME_RETRY,
        _share_recv_name,
    )
    from .template import _INDEX_TEMPLATE, _SINGLE_MEDIA_BODY, _SINGLE_OVERLAY, _TOOL_CSS
    from .trash import _trash_count
    from .upload import (
        _SERVE_UPLOAD_MAX_FILES,
        _SERVE_UPLOAD_RESERVE,
        _ContentLengthReader,
        _upload_boundary,
        _upload_publish,
        _upload_receive,
        _upload_rel_parts,
        _upload_sanitize_name,
        _UploadError,
    )
except ImportError:
    pass  # 合并模式：auth/config/core/... 先拼接，名字已在全局空间

import base64
import errno
import getpass
import hashlib
import hmac
import http.cookies
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import stat
import sys
import threading
import time
import zipfile
from html import escape as _html_escape
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import quote as _quote
from urllib.parse import unquote as _unquote
from urllib.parse import urlsplit as _urlsplit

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


def _is_ssh_session():
    """SSH 会话判定：SSH_CONNECTION（sshd/dropbear 均设置）或 SSH_TTY。"""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def _usable_tunnel_addr(ip):
    """该地址能否作为 ssh 转发目标：排除回环/链路本地/未指定/组播/保留。

    与 `_usable_lan_ip` 的差别：这里**不排除公网地址**——正相反，公网/VPS 地址才是
    `ssh -L` 的主场景；而被排除的是"转发过去也没有意义"的回环（含 `::1`）与
    "客户端不可能路由到"的链路本地/未指定。
    """
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)


def _ssh_connection_addr():
    """从 `SSH_CONNECTION` 取**服务端地址**（第 3 字段）——ssh 转发目标的首选。

    格式 `<客户端IP> <客户端端口> <服务端IP> <服务端端口>`（未知字段为 `UNKNOWN`）。
    取第 3 字段的理由：它是**客户端当初连通的那个地址**，必然可达；而本机网卡探测
    在"公网进、NIC 只有私网"（云主机 / 1:1 NAT / 容器，见  边界）时会给出一个
    客户端根本够不到的地址。第 1 字段是客户端地址，对"连回来"没有意义，故不用。

    **`SSH_CONNECTION` 是不可信输入**（由环境注入，可被设成任意串），故这里只接受
    严格合法的 IP；任何异常/非法/回环/`UNKNOWN` 一律返回 None——调用方回退网卡探测。
    永不抛异常。
    """
    raw = os.environ.get("SSH_CONNECTION", "")
    if not raw.strip():
        return None
    parts = raw.split()
    cand = parts[2] if len(parts) >= 3 else ""
    if cand and _usable_tunnel_addr(cand):
        return cand
    return None


def _ssh_connection_port():
    """从 `SSH_CONNECTION` 取**客户端源端口**（第 2 字段，非 sshd 监听端口）。

    只是给客户端 `-p` 补一条可选提示——sshd 的监听端口从环境里拿不到。
    非法/未知 → None。
    """
    parts = os.environ.get("SSH_CONNECTION", "").split()
    if len(parts) < 2:
        return None
    try:
        port = int(parts[1])
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _suggested_login_user():
    """隧道命令里建议的登录名：`SUDO_USER` → `getpass.getuser()` → `$USER`。

    **为什么不用 `whoami`**（实测否决）：`whoami` 回答"进程有效 UID 叫什么"，而这里是
    "你当初用哪个账号 SSH 登进来的"——`user` 登入后 `sudo peek` 时 `whoami` 给 **root**、
    `SUDO_USER` 给 **user**（`getpass` 也跟着 `USER=root` 走），两者在 `sudo`/服务账号下
    **必然分叉**；且外部命令还要吃"缺命令优雅降级"与 **PATH 劫持**（输出直接进一条给人
    复制执行的命令）两条纪律。故这里纯 stdlib、零子进程。

    返回值只放宽到 shell 安全字符集（`[A-Za-z0-9._-]`，不以 `-` 开头）：它会被拼进一条
    **用户会直接执行**的命令，域/反斜杠账号名宁可退回 None（命令仍打印，冒号前留空由用户补），
    也不冒险拼出可被 shell 解析成别的东西的串。定位是**建议值**，必要时用户改一个词。
    """
    name = ""
    if hasattr(os, "getuid") and os.getuid() != 0:
        name = os.environ.get("SUDO_USER", "").strip()
    if not name:
        try:
            name = (getpass.getuser() or "").strip()
        except (ImportError, KeyError, OSError):
            name = ""
    if not name:
        name = os.environ.get("USER", "").strip()
    if not re.match(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$", name):
        return None
    return name


def _tunnel_hint(bind_host, addr, user, port, token=""):
    """服务端侧能拼出的 `ssh -L` 转发命令；不适用时返回 None。

    只在"**绑定回环**、且能确定一个非回环地址"时给——那正是浏览器在本机、而服务在
    远端/回环的场景（SSH×非私网 / 探测失败 / NAT 主机）。局域网直连（`0.0.0.0` + 私网）
    与本机会话**不给**：前者的 URL 已经直接可达，后者浏览器就在同一台机器（避免噪音、
    不与既有提示抢注意力）。

    命令里的两个刻意选择：
    - 端口用**真实随机端口**（`<port>`），不是模板值；
    - `-o ExitOnForwardFailure=yes`：客户端那个监听口被占时 ssh **立刻失败**，而不是
      "登录成功却没转发"——那会又造出一条"看着像可用"的假链接（本项目已踩过同类）。
    `user` 为 None 时冒号前留空（`@addr` 仍合法、可执行，用户补一个词即可）。
    """
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if not (0 < port < 65536):
        return None
    if (bind_host or "") not in ("127.0.0.1", "::1", "localhost"):
        return None
    if not addr or not _usable_tunnel_addr(addr):
        return None
    cmd = ("ssh -N -o ExitOnForwardFailure=yes -L %d:localhost:%d %s@%s"
           % (port, port, user or "", addr))
    if token:
        cmd += "   # 然后浏览器打开 http://127.0.0.1:%d/%s/" % (port, token)
    port_hint = _ssh_connection_port()
    if port_hint and port_hint != 22:
        cmd += "（若 sshd 非 22 端口，自行加 -p：本次 SSH 客户端源端口 %d 仅供参考）" % port_hint
    return cmd


def _resolve_serve_port(explicit=None):
    """监听端口：`--port` > `PEEK_PORT` > 0（内核在系统临时端口范围内分配）。

    **越界/非数字一律报错，绝不静默退回随机口**：静默换口会让云安全组那类"按端口放行"
    的规则再次悄悄失效——那正是本能力要消灭的失败模式。故这里与 `_resolve_preview_host`
    的"尽力而为、永不抛"**刻意相反**：端口是用户显式意图，模糊不得。

    0 是合法值（= 交给内核，行为同旧版）；范围 1–65535。无效显式值（TypeError/非法
    字符串/空白）同样报错，不做猜测。
    """
    raw = explicit if explicit is not None else PEEK_PORT
    try:
        port = int(raw)
    except (TypeError, ValueError):
        raise ValueError("无效端口: %r（应为 1-65535 的整数，或 0=自动分配）" % (raw,))
    if port != 0 and not (1 <= port <= 65535):
        raise ValueError("无效端口: %s（应为 1-65535，或 0=自动分配）" % port)
    return port


def _bind_error_detail(host, port, exc):
    """监听失败的可操作文案：别让用户面对裸 `Address already in use` 去猜。

    三种最常见病因分开说：端口被占（固定口下**必须**点明"可能是另一个 peek 实例"）、
    地址不属于本机（云主机公网 IP 不在网卡上的典型报错，见）、其余原样回传。
    """
    detail = " %s" % (exc or "")
    if getattr(exc, "errno", None) == errno.EADDRINUSE:
        return ("端口 %s 已被占用（可能是另一个 peek 实例，或其他服务占用了该端口）——"
                "换一个 --port，或先 `peekserver close --all`" % port)
    if getattr(exc, "errno", None) == errno.EADDRNOTAVAIL:
        return ("地址 %s 不属于本机（云主机的公网 IP 常不在网卡上，见 README「云主机」）%s"
                % (host, detail))
    return detail.strip()


def _resolve_preview_host(explicit=None):
    """预览监听地址解析：显式参数 > PEEK_HOST env > SSH×私网 → 0.0.0.0 > 127.0.0.1。

    - explicit：调用方显式指定（AI 工具 host 参数 / ds -P --host）——永远最高优先；
    - env：PEEK_HOST 已设置（shell profile 钉死机器策略）→ 直接采用；
    - SSH 会话 × 默认路由私网 IP → 0.0.0.0：无头盒子的主场景（本机无浏览器、
      暴露面=局域网），返回的 URL 即局域网地址——**打印即披露**，不存在暗地暴露；
    - 其余（本机会话有浏览器不需要 / 公网 IP VPS 不安全 / 探测失败）→ 127.0.0.1（最小暴露）。

    已知误判（文档写明，env/旗标兜底）：云上 1:1 NAT（网卡私网实际半公开 VPC）
    会判"私网"；多宿主只按默认路由判。永不抛异常。
    """
    if explicit:
        if not isinstance(explicit, str) or not explicit.strip():
            return explicit  # 非字符串/空白显式值：原样交回调用方类型校验（保留无效监听地址报错）
        return explicit.strip()
    if os.environ.get("PEEK_HOST"):
        return os.environ["PEEK_HOST"].strip()
    if _is_ssh_session():
        ip = _detect_lan_ip()
        if ip:
            try:
                if not ipaddress.ip_address(ip).is_private:
                    return PEEK_HOST  # 公网 IP（VPS 类）：回环保守
                return "0.0.0.0"
            except ValueError:
                pass  # 非法 IP 形态：保守回环
    return PEEK_HOST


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


class _BodyError(Exception):
    """请求体不可读/超限：带可直接回给客户端的 HTTP 状态码。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


class _PreviewHandler(http.server.BaseHTTPRequestHandler):
    """预览请求处理器：仅 GET；路径必须带随机 token 前缀；只放行白名单文件。

    路由：`/` 索引页、`/f/<键>` 文件本体、`/raw/<根内相对路径>`（HTML 相对引用）、
    `/dl/<键>` 下载、`/ls/<目录id>` 按需展开；
    **单文件模式**：HTML/SVG 任意子路径裸 serve 该文件（页内相对引用
    仍走 `raw/`），视频/音频走裸播放页。
    """

    server_version = "peekserver"
    # 连接级读超时；`_ServiceHandler` 继承。设 `httpd.timeout` 对
    # `serve_forever` 无效（标准库明确忽略），必须由 handler 自己设。
    timeout = _HTTP_TIMEOUT
    state = None  # 由 _PreviewServer.start 注入：(token, single, files, ttl_note)

    def version_string(self):
        # 不把 sys_version（Python/3.x）拼进 Server 头。
        return "peekserver"

    def _send_json(self, payload, status=200, extra=None):
        self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json",
                         status=status, extra=extra)

    def _read_body(self, limit, allow_empty=False):
        """读原始请求体：拒绝负数/缺失/超限，避免 `read(-1)` 无上限累积。

        `BufferedReader.read(-1)` 会一直读到连接 EOF；客户端持续发数据即可把内存吃满。
        所有读原始 body 的入口都必须先走这里（登录/zip/logout）。
        """
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            raise _BodyError(400, "Content-Length 无效")
        if length < 0 or (length == 0 and not allow_empty):
            raise _BodyError(400, "请求为空")
        if length > limit:
            raise _BodyError(413, "请求过大")
        try:
            return self.rfile.read(length) if length else b""
        except OSError:
            raise _BodyError(400, "请求读取失败")

    def _drain_body(self, limit=1024 * 1024):
        """有界读掉并丢弃请求体。

        `POST /refresh` 等只读路由不消费请求体；HTTP/1.0 下连接关闭时若内核发送队列里
        仍有未读数据，会回 TCP RST 丢掉已写好的响应（实测偶发 `ConnectionResetError`，
        全量测试 flaky 根因）。在路由入口先读掉 body，让 close 走正常 FIN。
        按 ≤64KiB 块读、总量封顶 `limit`；任何读失败/超限都静默返回（不影响响应）。
        """
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            return
        if length <= 0:
            return
        remaining = min(length, limit)
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except (OSError, ValueError):
            return

    def _state(self):
        """请求级状态优先（服务模式注入了 session/csrf），否则用进程级预览状态。"""
        return getattr(self, "_request_state", None) or type(self).state

    def do_GET(self):
        #：客户端会把非 ASCII 文件名 percent 编码（1-示例图片.png →
        # 1-%E7%A4%BA…png），未解码查白名单键必 404（中文路径真机暴露）。
        # 整路径解码后再路由；键仍白名单查表，解码拼出的 %2F 等注入串自然不命中。
        self.path = _unquote(self.path)
        st = self._state()
        prefix = _state_prefix(st) if st is not None else None
        if st is None or not prefix or not self.path.startswith(prefix):
            self.send_error(404)  # token/前缀错 / 服务已关闭 → 一律 404（不泄露存在性）
            return
        rel = self.path[len(prefix):].split("?", 1)[0]  # 剥前缀并去掉 query
        if st["single"] is not None and rel == "":
            # **单文件模式**：URL 本身就是那个产物，不包画廊壳。
            # - HTML/SVG：原样渲染 + 注入悬浮 TTL 胶囊（`_serve_single_page`）；
            # - 视频/音频：**裸播放页**（`_serve_media_page`，与"单个 HTML 就是那个
            #   页面"同机理；单文件媒体不必先进画廊再点灯箱）。
            # 只认**空 rel**：`f/`、`dl/`、`raw/` 等带前缀的请求仍走下方通用路由——
            # 否则播放器的 `/f/<键>` 与下载 `/dl/<键>` 会被这个分支吞掉（实测：
            # 单文件媒体页里 Range 拿到 200 全文、下载不带 Content-Disposition）。
            if st.get("single_media"):
                self._serve_media_page(st, st["single"])
            else:
                self._serve_single_page(st, st["single"])
            return
        if rel == "watch" and not st.get("service"):
            self._handle_watch(st)
            return
        if self._serve_asset(st, rel):
            return
        if st["single"] is not None:
            # 单 HTML/SVG 的非资产请求：浏览器按"等价本地打开该文件"渲染（该模式的主
            # 语义）。但**看起来像文件**的请求（末段带扩展名，或 f/dl/raw
            # 前缀）若没在上方命中，先按白名单 `raw` 表补查一次（页内相对引用
            # `src="a.png"` 被浏览器解析成 `/<token>/a.png`，此前恒 404——真机
            # `naturalWidth=0`）；仍未命中才如实 404——否则 `f/9-nope.png` 会回一页
            # HTML，相对引用打错字时看到的是页面而不是"文件不存在"。
            tail = rel.rstrip("/").rsplit("/", 1)[-1]
            if not ("." in tail or rel.startswith(("f/", "dl/", "raw/"))):
                self._serve_single_page(st, st["single"])
                return
            target = self._single_relative_file(st, rel)
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target)
                return
            self.send_error(404)
            return
        if rel == "":
            self._serve_index(st)
            return
        if rel.startswith("ls/"):
            #  按需展开一层：客户端只传**服务端发布过的目录 id**，路径永不来自客户端
            self._handle_ls(st, rel[3:])
            return
        self.send_error(404)

    @staticmethod
    def _single_relative_file(st, rel):
        """单文件模式下把"页内相对引用"解析回白名单文件。

        文档在 `/<token>/` 提供，浏览器把 `src="a.png"` 解析成 `/<token>/a.png`，故以
        **锚点所在服务根**为基准：先按 `<根别名>/<相对路径>` 精确查 `raw_map`（子目录里的
        HTML 也能命中 `r1/sub/a.png`），再退回 `_raw_lookup` 的"裸文件名唯一命中"兼容
        口径。查表未命中返回 None（调用方 404）。

        **路径永不用于拼磁盘路径**——仍是白名单查表（与 `raw/` 路由同一张表），`..`
        既不在表键里、也被 `_raw_lookup` 显式拒绝，故无穿越面。
        """
        raw_map = st.get("raw_map") or {}
        if not raw_map:
            return None
        key = None
        _root, _rel, alias = _raw_parts(st.get("roots_real") or [], st.get("single"))
        if alias:
            key = raw_map.get(_raw_key(alias, rel))
        if key is None:
            key = _raw_lookup(raw_map, rel, st.get("raw_aliases") or ())
        return (st.get("files") or {}).get(key) if key else None

    def _serve_asset(self, st, rel):
        """文件类路由（`raw/`、`dl/`、`f/`）：命中即已响应并返回 True。

        **单文件与多文件模式共用**：单文件模式的主 URL 只是"页面本身"，播放器的
        `/f/<键>`、下载的 `/dl/<键>`、页内相对引用的 `/raw/…` 都必须走这里——
        旧版把这些一起吞进单文件分支，导致媒体页的 Range 请求拿到 200 全文。
        白名单语义不变：一律查表，未收录即落到 False → 调用方 404。
        """
        if rel.startswith("pv/"):
            # 沙箱预览命名空间。iframe 不带 cookie，故用短 TTL 的签名 token
            # 认证；0.41.1 起 token 绑定**单个文件**，只额外放行同目录静态资源。
            if st.get("service"):
                token, _sep, sub = rel[3:].partition("/")
                req_alias, _sep2, req_rel = sub.partition("/")
                verified = _pv_verify(st, token, sub)
                if verified:
                    alias, signed_rel, net = verified
                    base_name = req_rel.rsplit("/", 1)[-1]
                    same_dir = os.path.dirname(req_rel) == os.path.dirname(signed_rel)
                    if same_dir and base_name == "__peek.css":
                        # 工具页的 token/reset 样式（与 helper 一样是虚拟资源）。
                        self._send_bytes(_TOOL_CSS.encode("utf-8"),
                                         "text/css; charset=utf-8",
                                         extra={"Cache-Control": "no-store",
                                                "X-Content-Type-Options": "nosniff",
                                                "Cross-Origin-Resource-Policy": "cross-origin"})
                        return True
                    if req_alias == alias and _pv_request_allowed(signed_rel, req_rel):
                        # 只认精确键。`_raw_lookup` 的 basename 兜底会让根直属
                        # 页面的 token 命中子目录里的同名唯一资产，突破“单文件 +
                        # 同目录资源”的 capability 边界；合法请求本来就有精确键。
                        key = (st.get("raw_map") or {}).get(sub)
                        target = st["files"].get(key) if key else None
                        if target is not None and _cached_target_ok(st, target):
                            _root, _rel, target_alias = _raw_parts(
                                st.get("roots_real") or [], target)
                            if target_alias == alias:
                                self._serve_file(target, preview=True, net=net)
                                return True
        if rel.startswith("raw/"):
            # /根内相对路径命名空间——自引用 HTML（相对引用兄弟文件）在
            # token 空间解析命中；未收录文件仍 404（白名单语义不变、零遍历面）。
            key = _raw_lookup(st.get("raw_map"), rel[4:], st.get("raw_aliases") or ())
            target = st["files"].get(key) if key else None
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=_force_download_html(st, target))
                return True
        if rel.startswith("dl/"):
            #  文件管理器：下载路由 → Content-Disposition: attachment
            target = st["files"].get(rel[3:])
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=True)
                return True
        if rel.startswith("f/"):
            target = st["files"].get(rel[2:])
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=_force_download_html(st, target))
                return True
        return False

    #  http.server 自带能力物尽其用：HEAD 与 GET 同头、无 body
    # （_send_bytes 已按 command != "HEAD" 跳 body）
    do_HEAD = do_GET

    def do_POST(self):
        """预览模式写路由：refresh / zip / close（marks 已退役）。"""
        # 不要预解码整条 path；query 由各 handler 的 _parse_qs 单次解码，
        # 否则 ?path= 会被解码两次（`+`/`&`/字面 %XX 造成文件名错位）。
        st = self._state()
        prefix = _state_prefix(st) if st is not None else None
        if st is None or not prefix or not self.path.startswith(prefix):
            self.send_error(404)
            return
        rel = self.path[len(prefix):].split("?", 1)[0]
        if rel == "refresh":
            # 重新扫描服务根，把新增文件登记进白名单并回报完整索引
            # （非破坏性：只动白名单与状态文件，不碰被预览的文件）
            self._handle_refresh(st)
            return
        if rel == "zip":
            #  批量下载：只读——把选中的白名单文件打包成 zip 流式发回（不改任何状态）
            self._handle_zip(st)
            return
        if rel == "close":
            self._handle_close(st)
            return
        if rel == "upload":
            self._handle_upload(st)
            return
        self.send_error(404)

    def _register_files(self, st, paths):
        """把一批真实路径登记进白名单（模块函数 `_register_files` 的 handler 包装）。"""
        return _register_files(st, paths, no_symlink=bool(st.get("no_symlink")))

    def _client_files(self, st):
        """当前仍在磁盘上的文件条目（模块函数 `_client_files` 的 handler 包装）。"""
        return _client_files(st)

    def _handle_upload(self, st):
        """临时收发箱的上传（token 即凭据，无登录/CSRF）。

        `?path=a/b.txt` 保留目录结构；不带 path 则平铺唯一命名。默认不覆盖，
        `--overwrite` 才用 os.replace 覆盖同名文件。不接收隐藏路径/软链外跳。
        """
        if not st.get("upload"):
            self.send_error(404)
            return
        target = st.get("upload_dir") or ""
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length"},
                            status=411)
            return
        boundary = _upload_boundary(self.headers.get("Content-Type", ""))
        if boundary is None:
            self._send_json({"success": False, "error": "需要 multipart/form-data"},
                            status=400)
            return
        tmp = None
        try:
            rel = _serve_upload_rel(self.path.partition("?")[2])
            count = int(st.get("upload_count") or 0)
            if count >= _SERVE_UPLOAD_MAX_FILES:
                raise _UploadError(413, "文件数已达上限（%d）"
                                   % _SERVE_UPLOAD_MAX_FILES)
            free = shutil.disk_usage(target).free
            if length > max(0, free - _SERVE_UPLOAD_RESERVE):
                raise _UploadError(507, "磁盘空间不足")
            tmp, original, size = _upload_receive(
                _ContentLengthReader(self.rfile, length), boundary, target,
                max_bytes=length)
            if rel is None:
                dest = _serve_upload_unique(tmp, target, original)
                # 摘掉临时文件标记——serve 模式没有启动清理，残留
                # `.peek-upload-*.owner` 会永远留在收发箱目录里。
                _temp_unmark(tmp)
                tmp = None
                is_new = True
            else:
                final = _upload_sanitize_name(rel[-1])
                dest = os.path.join(target, *rel[:-1], final)
                parent = os.path.dirname(dest)
                # 先拒绝已有软链/非目录段，再建目录——避免 os.makedirs 顺着
                # 目标目录内的软链在根外建目录（建完再 realpath 检查已经太晚）。
                cur = target
                for seg in rel[:-1]:
                    cur = os.path.join(cur, seg)
                    if os.path.islink(cur):
                        raise _UploadError(400, "路径含软链")
                    if os.path.exists(cur) and not os.path.isdir(cur):
                        raise _UploadError(400, "路径含非目录")
                os.makedirs(parent, exist_ok=True)
                target_real = os.path.realpath(target)
                parent_real = os.path.realpath(parent)
                try:
                    inside = (os.path.commonpath([target_real, parent_real])
                              == target_real)
                except ValueError:
                    inside = False
                if not inside:
                    raise _UploadError(400, "路径越界")
                if os.path.isdir(dest):
                    raise _UploadError(409, "同名目录已存在")
                is_new = not os.path.exists(dest)
                if not is_new and not st.get("overwrite"):
                    raise _UploadError(409, "同名文件已存在", code="exists")
                if st.get("overwrite"):
                    _temp_unmark(tmp)
                    os.replace(tmp, dest)
                    tmp = None
                else:
                    _upload_publish(tmp, dest)
                    _temp_unmark(tmp)
                    tmp = None
            st["upload_count"] = count + (1 if is_new else 0)
            self._register_files(st, [dest])
            _serve_publish_dirs(st)
            self._send_json({"success": True, "name": os.path.basename(dest),
                             "path": os.path.relpath(dest, target),
                             "size": int(size)})
        except _UploadError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code} if exc.code else
                            {"success": False, "error": exc.message},
                            status=exc.status)
        except OSError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": "上传失败：%s" % exc},
                            status=500)

    def _handle_watch(self, st):
        if st.get("service") or not st.get("upload"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "sig": _serve_watch_sig(st)})
                         .encode("utf-8"), "application/json",
                         extra={"Cache-Control": "no-store"})

    def _handle_refresh(self, st):
        """重新扫描磁盘：把服务根内**新增**的文件登记进白名单，
        并回报当前仍在磁盘上的完整索引，供页面原地更新（不整页刷新）。

        动机：刷新按钮此前只是 `location.reload()`，而索引来自**启动快照**——
        `_serve_index` 只能对快照做减法（`isfile` 过滤已删文件），**新增文件永远看不见**；
        `f/<键>` 也 404（键由服务端分配，快照里没有）。用户实机报的就是这条。

        扫描深度与启动一致（`st["expand"]` 记住原始 `paths` 与 `--recursive`）：
        只重扫**用户本来要求预览的范围**，不会因为一次刷新把懒展开出来的子目录文件挤掉，
        也不会去遍历用户没要求过的层级。非破坏性（只登记白名单，不动任何文件）。
        """
        # 先读掉并丢弃请求体——service 与 preview 两个分支都在这里汇合；不读会在
        # HTTP/1.0 关连接时触发 TCP RST，偶发把已写好的大响应丢掉（测试 flaky 根因）。
        self._drain_body()
        exp = st.get("expand") or {}
        paths = exp.get("paths") or []
        if st.get("service"):
            # 5s 轮询走目录签名快路径；手动刷新/写后 rescan 带 ?full=1 强制重扫。
            query = _parse_qs(_urlsplit(self.path).query)
            force = (query.get("full") or [""])[0].lower() in ("1", "true", "yes")
            # 客户端带 since=上次 rev；rev 不同就必须回全量（USB 的 eager refresh
            # 会提前更新 dir_sig，只靠签名快路径会让其他客户端永远看不到写）。
            since = None
            raw_since = (query.get("since") or [""])[0]
            if raw_since:
                try:
                    since = int(raw_since)
                except ValueError:
                    since = None
            added, scan_changed = _service_refresh_files(st, force=force)
            with _STATE_LOCK:
                rev = int(st.get("index_rev") or 0)
            changed = bool(scan_changed)
            if since is not None and since != rev:
                changed = True
            if not changed:
                self._send_bytes(json.dumps({
                    "success": True, "changed": False, "added": 0, "rev": rev,
                    "trash_count": _trash_count(st)}).encode("utf-8"),
                    "application/json")
                return
            # 读侧在 _STATE_LOCK 内快照（写侧增删会触发
            # RuntimeError: dictionary changed size during iteration）。
            files, rev = _client_files_snapshot(st)
            with _STATE_LOCK:
                dirs = [rec for recs in list((st.get("dirs") or {}).values())
                        for rec in list(recs)]
            self._send_bytes(json.dumps({"success": True, "changed": True,
                                         "added": added, "rev": rev,
                                         "files": files,
                                         "dirs": dirs,
                                         "trash_count": _trash_count(st)})
                             .encode("utf-8"), "application/json")
            return
        if st.get("single") is not None or not paths:
            self._send_bytes(json.dumps({
                "success": False, "error": "单文件预览无需重新扫描"}).encode("utf-8"),
                "application/json")
            return
        try:
            found = _expand_paths(paths, bool(exp.get("recursive")))
        except ValueError:
            found = []
        _entries, added = self._register_files(st, found)
        _serve_publish_dirs(st)
        if added:
            self._persist_files(st)
        with _STATE_LOCK:                       # 锁内快照目录索引
            dirs = [rec for recs in list((st.get("dirs") or {}).values())
                    for rec in list(recs)]
        self._send_bytes(json.dumps({"success": True, "added": added,
                                     "files": self._client_files(st),
                                     "dirs": dirs}).encode("utf-8"),
                         "application/json")

    def _handle_ls(self, st, dir_id):
        """按需展开一个目录：只认**服务端发布过的 id**。

        客户端从不传路径，因此不存在 `../` 穿越面；id → 路径的映射只由服务端在
        "服务根之内的子目录"上建立（`_subdirs_of` 已做 realpath 归属校验）。
        新文件先登记进白名单（键继续递增）、再落盘状态文件——重启后 daemon 仍能
        从同一份 `files` 列表恢复白名单。
        """
        path = (st.get("dir_paths") or {}).get(dir_id)
        if not path or not os.path.isdir(path):
            self.send_error(404)   # 未发布/已消失的 id：一律 404（不泄露存在性）
            return
        roots_real = st.get("roots_real") or []
        try:
            real_dir = os.path.realpath(path)
        except OSError:
            self.send_error(404)
            return
        if (os.path.islink(path) or real_dir != path
                or not _within_roots(real_dir, roots_real)
                or _is_protected(st, real_dir)):
            self.send_error(404)
            return
        with _STATE_LOCK:
            try:
                dir_sig = os.stat(path).st_mtime_ns   # 扫描前取，期间新增下一轮能看见
            except OSError:
                dir_sig = None
            subdirs = []
            for rec in _subdirs_of(path, roots_real, no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                if _is_protected(st, rec["path"]):
                    continue
                did = st["dir_ids"].get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    st["dir_ids"][rec["path"]] = did
                st["dir_paths"][did] = rec["path"]
                subdirs.append(dict(rec, id=did))
            st["dirs"][path] = subdirs
            if st.get("service"):
                st.setdefault("loaded_dirs", {})[path] = 1   # 刷新只重扫打开过的目录
                # 服务模式复用 scandir + trusted 扫描（与 /refresh 同一口径）。
                entries, added = _service_scan_dir(st, path)
            else:
                # 登记口径统一在 `_register_files`（与「刷新」共用同一套去重/取号/建表）
                try:
                    names = sorted(os.listdir(path))
                except OSError:
                    self.send_error(404)
                    return
                entries, added = self._register_files(
                    st, [os.path.join(path, name) for name in names
                         if (st.get("show_hidden") or not name.startswith("."))
                         and not _is_protected(st, os.path.join(path, name))])
            if dir_sig is not None:
                st.setdefault("dir_sig", {})[path] = dir_sig
        if added:
            self._persist_files(st)
        for _k, _p, _e in entries:
            root = ((st.get("file_meta") or {}).get(_p) or {}).get("root")
            if _editable_file(st, _p, root=root):
                _e["w"] = 1
            if _renamable_file(st, _p, root=root):
                _e["rn"] = 1               # 
        self._send_bytes(json.dumps({"success": True, "dir": path, "dirs": subdirs,
                                     "files": [e for _k, _p, e in entries],
                                     "added": added})
                         .encode("utf-8"), "application/json")

    def _persist_files(self, st):
        """把动态登记的文件写回状态文件（只更新 `files`/`names`/`raw_map`；失败不致命）。

        `raw_map` 也必须落盘——它是 `raw/` 路由的查表，旧版只活在 daemon 内存里，
        `preview_run_daemon` 拿不到（重启即空表，页内相对引用全 404）。
        """
        path = st.get("state_path")
        if not path:
            return
        try:
            cur = _read_state_at(path) or {}
            # 读侧在 _STATE_LOCK 内快照三张共享表，避免落盘时与注册写侧并发迭代。
            with _STATE_LOCK:
                files = list(st["files"].values())
                raw_map = dict(st.get("raw_map") or {})
                names = dict(st.get("names") or {})
            cur["files"] = files
            cur["raw_map"] = raw_map
            cur["names"] = names
            _write_state_at(path, cur)
        except OSError:
            pass

    def _handle_zip(self, st):
        """批量/文件夹下载：把勾选的文件与目录打包成 zip 流式发回。

        输入是文件 **key** 与目录 **id**（页面隐藏表单：重复 `k`/`d`；也兼容
        `{"keys": [...]}` / `{"files": [...], "dirs": [...]}` JSON）。服务端查
        `st["files"]` / `st["dir_paths"]` 得路径——**路径永不来自客户端**，token / 登录 +
        CSRF 门控，无 `..` 面。

        `?plan=1` 只统计并返回 `files/bytes/warn` 与一次性 `plan` id；提交时带 `pid`
        直接用缓存的服务端路径开始流式发送，**不再重走目录**（下载能立刻开始）。
        实际打包仍走流式：`zipfile` 直接写 `self.wfile`，不落临时文件、不进内存，故
        **不给 Content-Length**。
        """
        try:
            # 8MiB：`_HARD_MAX_FILES`(5000) 个 key 在长中文名下 urlencode 后可达 ~1.5MB，
            # 1MiB 会把合法的"整棵树全选"挡成 413；空 body 仍保持原来的空表单语义。
            raw = self._read_body(8 << 20, allow_empty=True)
        except _BodyError as exc:
            self.send_error(exc.status)
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        form = None
        pid = ""
        zip_epoch = ""
        try:
            if ctype == "application/x-www-form-urlencoded":
                form = _parse_qs(raw.decode("utf-8", "replace"))
                keys = form.get("k", [])
                dir_ids = form.get("d", [])
                pid = (form.get("pid") or [""])[0]
                zip_epoch = (form.get("e") or [""])[0]
            else:
                payload = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(payload, dict):
                    self.send_error(400)
                    return
                keys = payload.get("keys")
                if keys is None:
                    keys = payload.get("files")
                if keys is None:
                    keys = []
                dir_ids = payload.get("dirs")
                if dir_ids is None:
                    dir_ids = []
                pid = payload.get("pid") or ""
                zip_epoch = payload.get("e") or ""
        except (ValueError, UnicodeDecodeError, RecursionError):
            self.send_error(400)
            return
        if not isinstance(keys, list) or not isinstance(dir_ids, list):
            self.send_error(400)
            return
        pid = pid if isinstance(pid, str) else ""
        if st.get("service"):
            # USB 面在 `_UsbHandler.do_POST` 已做 Origin/Host 校验，且没有
            # session/CSRF；CSRF/代数门控只约束已登录的 `run` 面（语义保持不变）。
            # USB 仍走 service 分支（`dir_ids` 照常保留，目录 zip 不受影响）。
            if not st.get("usb"):
                csrf = self.headers.get("X-CSRF-Token", "")
                if not csrf and form is not None:
                    csrf = (form.get("csrf") or [""])[0]
                expected = st.get("csrf") or ""
                # 客户端字符串比较用常量时间且不挑字符集的助手（非 ASCII 不抛
                # TypeError；纯 bytes 的 `_pv_verify` 签名比较仍用 hmac.compare_digest）。
                if not csrf or not expected or not _auth_const_eq(csrf, expected):
                    self.send_error(403)
                    return
                # 0.41.1：批量下载同样吃索引代数（表单可带 `e`；旧脚本不带时保持兼容）。
                if zip_epoch and not _auth_const_eq(
                        str(zip_epoch), str(st.get("epoch") or "")):
                    self._send_bytes(json.dumps(
                        {"success": False, "error": "索引已过期，请刷新页面"}).encode("utf-8"),
                        "application/json", status=409)
                    return
        else:
            dir_ids = []              # serve 预览保持只打包文件，不递归目录
        plan = _parse_qs(_urlsplit(self.path).query).get("plan") == ["1"]
        if plan and _ZIP_LOCK.locked():
            # 实际打包进行中：plan 也直接回忙，避免前端统计完再收到一个不可见的 429。
            self._send_bytes(json.dumps(
                {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                "application/json", status=429)
            return
        if not plan:
            if not _ZIP_LOCK.acquire(blocking=False):
                self._send_bytes(json.dumps(
                    {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                    "application/json", status=429)
                return
        try:
            if plan:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
                plan_id = _zip_plan_store(st, picked, dir_entries)
                warn = (picked["count"] >= _ZIP_WARN_FILES
                        or picked["bytes"] >= _ZIP_WARN_BYTES)
                self._send_bytes(json.dumps({
                    "success": True, "files": picked["count"], "bytes": picked["bytes"],
                    "dirs": len(dir_entries), "warn": warn,
                    "skipped": picked["skipped"], "plan": plan_id,
                    "limits": {"files": _ZIP_MAX_FILES, "bytes": _ZIP_MAX_BYTES},
                }, ensure_ascii=False).encode("utf-8"), "application/json")
                return
            cached = _zip_plan_take(st, pid) if pid else None
            if pid and cached is None:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "打包计划已过期，请重试"}).encode("utf-8"),
                    "application/json", status=410)
                return
            if cached:
                picked = {"files": cached["files"], "count": cached["count"],
                          "bytes": cached["bytes"], "empty_dirs": [],
                          "skipped": cached["skipped"],
                          "too_many": False, "too_big": False}
                dir_entries = cached["dirs"]
            else:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
            if not picked["files"] and not dir_entries:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "没有可下载的文件（可能已被移除）"}).encode("utf-8"),
                    "application/json")
                return
            fname = _zip_filename(st)
            ascii_name = "".join(ch for ch in fname.encode("ascii", "ignore").decode("ascii")
                                 if ch.isprintable()).lstrip("-. ") or "peek.zip"
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                 % (ascii_name.replace("\\", "").replace('"', ""),
                                    _quote(fname, safe="-._~")))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                # 流式：没有 Content-Length，靠关闭连接定界（HTTP/1.0 语义）
                self.close_connection = True
                self.end_headers()
                self._write_zip(st, picked["files"], dir_entries)
            except OSError:
                # 客户端中途取消 / 连接被重置：连接已断，回不了错误，静默收场
                pass
        finally:
            if not plan:
                _ZIP_LOCK.release()

    def _write_zip(self, st, picked, dir_entries=()):
        """把文件与空目录写进 zip 并直接流到 `wfile`。"""
        names = _zip_arcnames(st, picked)
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for arc in dir_entries:
                zi = zipfile.ZipInfo(arc, date_time=time.localtime()[:6])
                zi.external_attr = (0o40755 << 16) | 0x10
                zi.compress_type = zipfile.ZIP_STORED
                z.writestr(zi, b"")
            for path, arc in zip(picked, names):
                try:
                    mtime = max(0, int(os.path.getmtime(path)))
                except OSError:
                    mtime = 0
                # ZIP 的 date_time 不接受 1980 年以前（也兜住 0/缺失的时间戳）
                stamp = time.localtime(max(mtime, 315532800))[:6]
                zi = zipfile.ZipInfo(arc, date_time=stamp)
                # 服务模式的 download 只打包不压缩（预览 zip 仍按类型压缩）
                zi.compress_type = (zipfile.ZIP_STORED if st.get("service")
                                    else _zip_compress_type(path))
                zi.external_attr = 0o600 << 16
                try:
                    src = _zip_open_checked(st, path)
                except OSError:
                    src = None
                if src is None:
                    continue          # 预扫描后被删/无权限/被换成软链：跳过，不让整包失败
                try:
                    with src, z.open(zi, "w") as dst:
                        shutil.copyfileobj(src, dst, 65536)
                except OSError:
                    continue

    def _handle_close(self, st):
        """ 页面「关闭服务」：先响应（关闭后 socket 即断）再触发 daemon close
        （server.close() → 主循环 `while server.active` 退出 → 清状态 → os._exit）。
        非破坏操作：只停服务，不碰任何文件；token 门控；幂等（已关则本路由 404）。
        常驻服务由 systemd/docker 控制，不提供页面关闭入口。"""
        if st.get("service"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "closed": True}).encode("utf-8"),
                         "application/json")
        cb = st.get("close_cb")
        if callable(cb):
            cb()

    def _serve_index(self, st):
        """渲染预览页（四区壳 + **单一客户端渲染路径**）。

        服务端只做三件事：注入**当前仍在磁盘上**的文件索引、给出**无 JS 兜底清单**、
        替换模板占位符。筛选/排序/分页/计数全部在客户端完成（/），故不再有
        `page`/`pages`/`__ITEMS__`/`__NAV__`——服务端分页与"网格服务端渲染 + 列表客户端
        渲染"的双路径一并移除（那是"三套计数/翻页空页"的老根因）。
        """
        if not st.get("service"):
            _serve_publish_dirs(st)
        files_map = st["files"]
        #  实时过滤：标记处理后文件可能被 AI 删除——磁盘上已不存在的从索引剔除
        # （刷新即见真实状态；下载/标记路由仍查表，已删文件自然 404，安全面不变）。
        # 每文件只 stat 一次；root/rel/alias 走扫描缓存，避免重复 getsize/getmtime/realpath。
        names = []
        files_all = []
        meta = st.get("file_meta") or {}
        #：链接一律 **token 绝对前缀**——相对路径在子路径下会解析错。
        base = _state_base(st)
        #  文件管理器：全集合索引（跨页灯箱导航 + 列表视图 + 过滤用）。
        # ensure_ascii=True：脚本内注入 ASCII 安全（拒绝任何 </script> 注入面）。
        # 快照在 _STATE_LOCK 内取（写侧注册新文件持同一把 RLock）。
        with _STATE_LOCK:
            file_items = list(files_map.items())
        for key, path in file_items:
            try:
                stat_result = os.stat(path)
            except OSError:
                continue
            if not stat.S_ISREG(stat_result.st_mode):
                continue
            names.append(key)
            # 展示名走 `st["names"]`（去重时保留的"首见 basename"），真实路径用于 IO
            # `roots_real` 用于生成层级 raw/ URL（根内相对路径）
            m = meta.get(path)
            rp = (m["root"], m["rel"], m["alias"]) if m else None
            entry = _file_entry(key, path, base,
                                (st.get("names") or {}).get(path),
                                st.get("roots_real"),
                                force_download_html=bool(st.get("force_download_html")),
                                st=st, stat_result=stat_result, raw_parts=rp)
            root = m["root"] if m else _raw_parts(st.get("roots_real") or [], path)[0]
            # 可编辑标记（服务模式 + 可编辑扩展名 + 非只读根）；页面与 /ls 共用判据
            if _editable_file(st, path, root=root):
                entry["w"] = 1
            if _renamable_file(st, path, root=root):
                entry["rn"] = 1           # 
            files_all.append(entry)
        index_json = _json_for_script(files_all)  # B46：防 </script> 闭合逃逸（XSS）
        #  目录条目：把已发布的目录（含 id 与直接子项数）一次性注入，客户端用它渲染
        # 文件夹行/卡片与左侧目录树；更深层由 `/<token>/ls/<id>` 按需拉取。
        # 读侧快照（锁内取），避免并发写侧改 st["dirs"] 时迭代报错。
        with _STATE_LOCK:
            dirs_all = [rec for recs in list((st.get("dirs") or {}).values())
                        for rec in list(recs)]
        dirs_json = _json_for_script(dirs_all)  # B46：同上

        #  无 JS 兜底：服务端渲染全部文件的预览/下载链接——灯箱/列表/网格都依赖
        # JS，这是"关掉 JS 仍能打开文件"的唯一保证（HTML 走 raw/ 命名空间以保住相对引用）。
        # 段与注入索引**同源**（都取 x["u"]/x["d"]），避免两处各拼一份 URL 而漂移。
        ns = []
        for x in files_all[:_NOSCRIPT_MAX]:
            # HTML 的 `raw/` URL 与注入索引同源（x["u"]），避免两处各拼一份而漂移
            seg = x["u"] if x["t"] == "html" else _quote(base + "f/" + x["k"], safe="/-._~")
            ns.append('<li><a href="%s">%s</a> · <a href="%s">下载</a><br>%s</li>'
                      % (_html_escape(seg), _html_escape(x["n"]),
                         _html_escape(x["d"]), _html_escape(_display_path(st, x["p"]))))
        ns_note = _noscript_note(len(files_all))
        if ns_note:
            ns.append(ns_note)
        #  TTL 倒计时：剩余秒数按服务端 expires 计算（免客户端时钟偏差）；
        # 无 expires（ttl=0）→ -1，前端展示"不自动关闭"静态文案（仍可点击关闭）。
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        roots = st.get("roots") or []
        root_names = st.get("root_names") or {}
        roots_json = _json_for_script(roots)  # B46：同上
        root_names_json = _json_for_script(root_names)
        root_ids_json = _json_for_script(st.get("root_ids") or {})
        # USB 是独立匿名面：不读 shares/hosting/edited，也不扫 .trash。
        usb_view = bool(st.get("usb"))
        trash_count = _trash_count(st) if st.get("service") and not usb_view else 0
        if st.get("service") and not usb_view:
            _counts = _service_counts(st)       # shares/hosting/edited 一次连接
            share_count = _counts["shares"]
            hosting_count = _counts["hosting"]
            edited_count = _counts["edited"]
        else:
            share_count = hosting_count = edited_count = 0
        hosting_cap = (_hosting_cap_mode(st.get("data_dir") or "")
                       if st.get("service") and not usb_view else 0)
        plugins = _resolve_plugins(st.get("plugins") or [], st.get("pv_secret"))
        plugins_json = _json_for_script(plugins)
        trash_retention = (int((st.get("trash") or {}).get("retention_days", 0))
                           if st.get("service") else 0)
        # 页面显示保留期来源（ui/config/default）与 config 回退值。
        trash_retention_src = ((st.get("trash_src") or "default")
                               if st.get("service") else "default")
        service_flag = "1" if st.get("service") else "0"
        url_base = base.rstrip("/")
        labels = [root_names.get(r, r) for r in roots]
        roots_label = "、".join(labels)
        service_name = (st.get("name") or "").strip()
        display_name = service_name or roots_label
        page_title = "PeekServer · " + service_name if service_name else "PeekServer"
        nonce = _csp_nonce()
        accent = (_accent_current(st.get("data_dir") or "")
                  if st.get("service") else _ACCENT_DEFAULT)
        body = (_INDEX_TEMPLATE
                .replace("__ACCENT__", accent)
                .replace("__SCOPE_TITLE__", _html_escape(display_name))
                .replace("__SCOPE_ROOTS__", _html_escape(roots_label))
                .replace("__PAGE_TITLE__", _html_escape(page_title))
                .replace("__TTL__", ttl_text)
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TOKEN__", st["token"])  #：标记提交 fetch 用（与 URL 路径同 token）
                .replace("__CSRF__", st.get("csrf") or "")
                .replace("__USERNAME__", _html_escape(st.get("username") or ""))
                .replace("__BASE__", url_base)
                .replace("__SERVICE__", service_flag)
                .replace("__USB_VIEW__", "1" if st.get("usb") else "0")
                .replace("__ADMIN_URL__", _json_for_script(st.get("usb_admin_url") or ""))
                .replace("__UPLOAD__", "1" if (not st.get("service") and st.get("upload")) else "0")
                .replace("__WATCH_SIG__", (_serve_watch_sig(st)
                          if (not st.get("service") and st.get("upload")) else ""))
                .replace("__EPOCH__", str(st.get("epoch") or ""))
                .replace("__REV__", (str(int(st.get("index_rev") or 0))
                                     if st.get("service") else "null"))
                .replace("__SHOW_HIDDEN__", "1" if st.get("show_hidden") else "0")
                .replace("__ROOT_NAMES__", root_names_json)
                .replace("__ROOT_IDS__", root_ids_json)
                .replace("__ROOT_READONLY__", _json_for_script(
                    st.get("root_read_only") or {}))
                .replace("__RECV_VIEW__", "0")
                .replace("__RECV_CAP__", "0")
                .replace("__RECV_BYTES__", "0")
                .replace("__RECV_FILES__", "0")
                .replace("__TRASH_COUNT__", str(trash_count))
                .replace("__SHARE_COUNT__", str(share_count))
                .replace("__HOSTING_COUNT__", str(hosting_count))
                .replace("__HOSTING_CAP__", str(hosting_cap))
                .replace("__PLUGINS__", plugins_json)
                .replace("__SHARE_VIEW__", "0")
                .replace("__HOST_VIEW__", "0")
                .replace("__SHARE_ALLOW_EDIT__", "0")
                .replace("__EDITED_COUNT__", str(edited_count))
                .replace("__SHARE_EDIT_BYTES__", "0")
                .replace("__SHARE_EDIT_CAP__", str(_SHARE_HISTORY_MAX_BYTES))
                .replace("__SHARE_STATUS__", "read-only")
                .replace("__SHARE_TTL__", "0")
                .replace("__TRASH_RETENTION__", str(trash_retention))
                .replace("__TRASH_RETENTION_SRC__", trash_retention_src)
                .replace("__NOSCRIPT__", "\n".join(ns))
                .replace("__ROOTS__", roots_json)
                .replace("__DIRS__", dirs_json)
                .replace("__FILES__", index_json)
                .replace("__CSP_NONCE__", nonce))
        self._send_bytes(body.encode("utf-8"), "text/html; charset=utf-8",
                         extra={"Cache-Control": "no-store",
                                "Content-Security-Policy": _page_csp(nonce),
                                "X-Frame-Options": "DENY"})

    def _serve_single_page(self, st, abspath):
        """单 HTML/SVG 页面：原样渲染文件 +
        注入一条悬浮 TTL 胶囊。

        三种情况**退回裸 serve**（`_serve_file`），宁可没有胶囊也不改坏用户字节：
        - 读失败/超 `_SINGLE_INJECT_MAX`（注入需整文件进内存）；
        - 非 UTF-8 可解码内容（解码失败即无法安全做字符串插入）；
        - 扩展名不是 html/htm/svg（防御性；single 本就只在两者间产生）。

        HTML：插在最后一个 `</body>` **之后**（找不到则追加到末尾）——只**新增**节点、
        不改动原有 DOM，且原文件字节保持连续。
        SVG：**不能**把覆盖层追加到 `</svg>` 之后——SVG 以 `image/svg+xml`
        提供，XML 解析器会把根元素之后的内容判为 `junk after document element`，整张
        图变成错误页（真机 headless Chrome 实测）。故改走 **HTML 壳**：剥掉前导 XML
        声明/DOCTYPE 后把 `<svg…>…</svg>` **逐字内联**进 HTML（内容类型随之变
        `text/html`），覆盖层追加在内联 SVG 之后；原 SVG 标记本身一字不改。
        """
        ext = os.path.splitext(abspath)[1].lower()
        try:
            if os.path.getsize(abspath) > _SINGLE_INJECT_MAX:
                raise OSError("too large for overlay injection")
            with open(abspath, "rb") as f:
                raw = f.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            self._serve_file(abspath)
            return
        if ext not in (".html", ".htm", ".svg"):
            self._serve_file(abspath)
            return
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        # `__PEEK_SINGLE_BODY__` 是媒体页（_serve_media_page）的注入口，单页没有
        # 正文可填，必须替换成空串——否则裸占位符会当文本节点渲染进用户文档（真机可见）。
        overlay = (_SINGLE_OVERLAY
                   .replace("__PEEK_SINGLE_BODY__", "")
                   .replace("__TTL_LEFT__", str(ttl_left))
                   .replace("__TTL__", ttl_text)
                   .replace("__TOKEN__", st["token"]))
        if ext == ".svg":
            # 前导 XML 声明/DOCTYPE 在内联位置是多余的（HTML 会当 bogus comment），剥掉；
            # 只动前导，`<svg` 起始之后的原标记逐字保留。`html,body{margin:0}` 抵消
            # HTML 壳引入的 8px 默认边距——独立 SVG 文档本来没有这层边距。
            svg = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
            svg = re.sub(r"^\s*<!DOCTYPE[^>]*>", "", svg, count=1, flags=re.IGNORECASE)
            page = ('<!doctype html>\n<html lang="zh-cn"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<style>html,body{margin:0}</style></head><body>\n'
                    + svg + overlay + "\n</body></html>")
            self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        end = "</body>"
        idx = text.rfind(end)
        if idx >= 0:
            cut = idx + len(end)     # 插在 </body> 之后：原文档整段保持连续
            text = text[:cut] + overlay + text[cut:]
        else:
            text = text + overlay
        self._send_bytes(text.encode("utf-8"),
                         _CONTENT_TYPES.get(ext, "text/html; charset=utf-8"))
        return

    def _serve_media_page(self, st, abspath):
        """单文件视频/音频的**裸播放页**，复用 `_SINGLE_OVERLAY` 的胶囊。

        与单 HTML 的"裸 serve"同机理：URL 本身就是播放器，不必先进画廊再点灯箱。
        继承 全部取舍——原生控件、`preload="metadata"`（只取时长，不整片下载）、
        **不自动播放**、只流字节不转码；解码能力在客户端，失败给可操作提示。
        """
        ext = os.path.splitext(abspath)[1].lower()
        tag = "audio" if ext in _AUDIO_EXTS else "video"
        name = os.path.basename(abspath)
        src = _quote("/" + st["token"] + "/f/" + self._key_of(st, abspath), safe="/-._~")
        # `video` 加 playsinline：移动端不强制全屏接管
        attrs = ' controls preload="metadata" playsinline' if tag == "video" else \
                ' controls preload="metadata"'
        body = (_SINGLE_MEDIA_BODY
                .replace("__PEEK_MEDIA_TAG__",
                         '<%s id="peekMedia" src="%s"%s></%s>' % (tag, src, attrs, tag))
                .replace("__PEEK_MEDIA_NAME__", _html_escape(name))
                .replace("__PEEK_MEDIA_DL__", _html_escape(_quote(
                    "/" + st["token"] + "/dl/" + self._key_of(st, abspath), safe="/-._~")))
                .replace("__PEEK_MEDIA_SRC__", _html_escape(src)))
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        page = (_SINGLE_OVERLAY
                .replace("__PEEK_SINGLE_BODY__", body)
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TTL__", ttl_text)
                .replace("__TOKEN__", st["token"]))
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")

    @staticmethod
    def _key_of(st, abspath):
        """abspath → 白名单键（单文件媒体的播放/下载链接用；查不到时退回 basename）。"""
        return (st.get("by_abspath") or {}).get(abspath) or os.path.basename(abspath)

    def _serve_file(self, abspath, download=False, preview=False, no_store=False,
                    net=False, hosted=False, hosted_inline=False, hosted_name=None,
                    hosted_token=None, hosted_data_dir=None):
        """服务单个文件：流式发送 + 单段 Range 支持。

        保持 HEAD/下载语义；大文件不再整读进内存。多段 Range 不做——按
        RFC 可忽略并回 200 全文（浏览器通常也只发单段）。
        `preview=True`：服务模式 HTML/SVG 的沙箱路由，inline + CSP sandbox。
        `no_store=True`：匿名分享的下载，禁止缓存/索引。
        `hosted=True`：公开托管；安全类型 inline + 1h 缓存，其余 attachment +
        no-store + CSP sandbox；返回实际写出的字节数（供 traffic 统计）。
        """
        ext = os.path.splitext(abspath)[1].lower()
        ctype = _CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            size = os.path.getsize(abspath)
            f = open(abspath, "rb")
        except OSError:
            self.send_error(404)
            return 0
        try:
            headers = {"Accept-Ranges": "bytes"}
            if no_store:
                headers["Cache-Control"] = "no-store"
                headers["X-Robots-Tag"] = "noindex, nofollow"
                headers["X-Content-Type-Options"] = "nosniff"
            if preview:
                headers["Content-Disposition"] = "inline"
                headers["Cache-Control"] = "no-store"
                if ext in (".html", ".htm", ".svg"):
                    headers["Content-Security-Policy"] = _PV_CSP_ONLINE if net else _PV_CSP
            if hosted:
                fname = hosted_name or os.path.basename(abspath)
                headers["X-Robots-Tag"] = "noindex, nofollow"
                if hosted_inline:
                    headers["Content-Disposition"] = "inline"
                    headers["Cache-Control"] = "public, max-age=3600"
                else:
                    headers["Content-Disposition"] = (
                        "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                        % (_download_ascii_name(fname), _quote(fname, safe="-._~")))
                    headers["Cache-Control"] = "no-store"
                    headers["Content-Security-Policy"] = _HOSTING_ACTIVE_CSP
            if download:
                #  下载语义：ASCII 回退名 + RFC5987 filename*（中文文件名兼容）
                fname = os.path.basename(abspath)
                # B64（评审）：回退名必须去掉控制字符（CR/LF 会造成响应头注入；
                # `_html_escape` 是 html.escape，不处理控制符）。filename* 侧由
                # `_quote` 百分号编码，天然安全。
                headers["Content-Disposition"] = (
                    "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                    % (_download_ascii_name(fname), _quote(fname, safe="-._~")))
            start, end = 0, size - 1
            status = 200
            content_range = None
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[len("bytes="):].strip()
                # 多段 Range 直接忽略（回 200 全文），单段才处理
                if "," not in spec:
                    parsed = self._parse_byte_range(spec, size)
                    if parsed is None:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return 0
                    start, end = parsed
                    status = 206
                    content_range = "bytes %d-%d/%d" % (start, end, size)
            length = end - start + 1 if end >= start else 0
            sent = [0]
            reserved = False
            if hosted and self.command != "HEAD" and length > 0:
                # 先原子预留（traffic+length<=cap），发送后再按实发结算，
                # 断连/半读也不会漏计费，并发请求不能同时越过 cap。
                if not _hosting_reserve(hosted_data_dir, hosted_token, length):
                    # cap 命中只挡新响应；403 不缓存，避免恢复后仍看到错误。
                    self.send_response(403)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return 0
                reserved = True
            corpus = "cross-origin" if (preview or hosted) else "same-origin"
            try:
                return self._send_file_stream(f, ctype, start, end, status=status,
                                              extra=headers, content_range=content_range,
                                              corp=corpus, counter=sent)
            finally:
                if reserved:
                    _hosting_settle(hosted_data_dir, hosted_token, sent[0] - length)
        finally:
            f.close()

    def _parse_byte_range(self, spec, size):
        """解析单段 `bytes=` Range，返回 (start, end)；不满足/非法返回 None。

        `int()` 对超长数字串（Python 3.11+ 的 4300 位上限）会抛 ValueError，
        必须收敛成 None 让调用方回 416，而不是让异常把连接打断。
        """
        if size <= 0:
            return None
        if "-" not in spec:
            return None
        start_s, _, end_s = spec.partition("-")
        if start_s == "":
            # 后缀形式：bytes=-N 表示最后 N 字节
            if end_s == "" or not end_s.isdigit():
                return None
            try:
                length = int(end_s)
            except ValueError:
                return None
            if length <= 0:
                return None
            return (max(0, size - length), size - 1)
        if not start_s.isdigit():
            return None
        try:
            start = int(start_s)
        except ValueError:
            return None
        if end_s == "":
            end = size - 1
        elif end_s.isdigit():
            try:
                end = int(end_s)
            except ValueError:
                return None
        else:
            return None
        if start >= size or start > end:
            return None
        return (start, min(end, size - 1))

    def _send_file_stream(self, f, ctype, start, end, status=200,
                          extra=None, content_range=None, corp="same-origin",
                          counter=None):
        """按 Range 段流式写文件；HEAD 只写头部不写 body；返回实际写出的字节数。

        `counter` 是可选的 1 元素列表；每写一块后更新，断连时调用方仍能
        知道已发字节（用于 hosting 流量结算）。
        """
        length = end - start + 1 if end >= start else 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", corp)
        if content_range:
            self.send_header("Content-Range", content_range)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD" or length <= 0:
            return 0
        f.seek(start)
        remaining = length
        written = 0
        while remaining:
            chunk = f.read(min(65536, remaining))
            if not chunk:
                break
            self.wfile.write(chunk)
            written += len(chunk)
            if counter is not None:
                counter[0] = written
            remaining -= len(chunk)
        return written

    def _send_bytes(self, data, ctype, extra=None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 登录态 JSON 默认不缓存；显式 Cache-Control 优先（分享 manifest 等）。
        if (ctype.split(";", 1)[0].strip().lower() == "application/json"
                and not (extra and "Cache-Control" in extra)):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if not (extra and "Cross-Origin-Resource-Policy" in extra):
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in (extra or {}).items():
            if isinstance(v, (list, tuple)):
                # 一条响应可以带多个 Set-Cookie（flash 清除 + 新 CSRF 等）。
                for item in v:
                    self.send_header(k, item)
            else:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def parse_request(self):
        """临时按 HTTP/1.1 解析，让 `Expect: 100-continue` 被接受；随后恢复 1.0 并单请求关闭。

        `BaseHTTPRequestHandler` 只在 HTTP/1.1 下调用 `handle_expect_100`，HTTP/1.0 会直接
        417——curl 等客户端的大文件上传会因此失败。本服务仍保持 HTTP/1.0 响应（zip 流式
        没有 Content-Length，靠连接关闭定界），故解析后恢复并强制 close。
        """
        self.protocol_version = "HTTP/1.1"
        try:
            return super().parse_request()
        finally:
            self.protocol_version = "HTTP/1.0"
            self.close_connection = True

    def handle_expect_100(self):
        """回 `100 Continue`（curl 大文件上传会先等它，再发 body）。"""
        self.send_response_only(100)
        self.end_headers()
        return True

    def log_message(self, *args):  # 静默：终端不刷访问日志（低配 tty 全 ASCII 约定）
        pass

    def handle_error(self, request, client_address):
        """吞断连类异常；其余异常按 (类型名) 60s 节流打印一行（不刷完整 traceback）。

        客户端提前关闭/超时是常态（浏览器取消、Range 探测、测试清理），默认
        `BaseHTTPRequestHandler.handle_error` 会打印整段 traceback，既湮没真问题，
        也会让测试输出被噪声淹没。
        """
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, TimeoutError,
                            socket.timeout)):
            return
        name = type(exc).__name__
        if _preview_stderr_allowed(name):
            detail = str(exc).replace("\r", " ").replace("\n", " ")
            print("[preview-http] 未处理异常 (%s): %s" % (name, detail),
                  file=sys.stderr, flush=True)


def _serve_upload_rel(query):
    """从 ?path= 取目录上传的相对路径；非法/隐藏直接 400。"""
    return _upload_rel_parts((_parse_qs(query).get("path") or [""])[0])


def _serve_upload_unique(tmp, target, original):
    """平铺上传：时间戳唯一名，不覆盖；返回最终路径。"""
    for _ in range(_SHARE_RECV_NAME_RETRY):
        name = _share_recv_name(original)
        dest = os.path.join(target, name)
        try:
            _upload_publish(tmp, dest)
            return dest
        except _UploadError as exc:
            if exc.status == 409:
                continue
            raise
    raise _UploadError(500, "无法生成唯一文件名")


def _serve_publish_dirs(st):
    """重扫已发布目录，新增的发布、删除的摘掉（上传/F5/refresh 共用）。"""
    roots_real = st.get("roots_real") or []
    if not roots_real:
        return
    with _STATE_LOCK:
        dirs = st.setdefault("dirs", {})
        dir_ids = st.setdefault("dir_ids", {})
        dir_paths = st.setdefault("dir_paths", {})
        valid = set()
        parents = list(dirs.keys()) + [r for r in roots_real if r not in dirs]
        for parent in parents:
            if not os.path.isdir(parent):
                dirs.pop(parent, None)
                continue
            recs = []
            for rec in _subdirs_of(parent, roots_real,
                                   no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                did = dir_ids.get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                valid.add(rec["path"])
                recs.append(dict(rec, id=did))
            dirs[parent] = recs
        # 已删除目录的 id 一并清掉，避免旧 id/URL 指向幽灵目录
        for path in list(dir_ids):
            if path not in valid:
                did = dir_ids.pop(path)
                dir_paths.pop(did, None)


def _serve_watch_sig(st):
    """serve 箱的轻量变更签名（根 + 已发布目录的逐项 stat）。"""
    # 读侧快照在 _STATE_LOCK 内取，避免与注册/发布目录的写侧并发迭代。
    with _STATE_LOCK:
        parents = sorted(set(list((st.get("dirs") or {}).keys()) +
                             list(st.get("roots_real") or [])))
    rows = []
    for parent in parents:
        try:
            with os.scandir(parent) as it:
                for ent in it:
                    if ent.name.startswith("."):
                        continue
                    try:
                        stt = ent.stat(follow_symlinks=False)
                        rows.append([parent, ent.name,
                                     "d" if ent.is_dir(follow_symlinks=False) else "f",
                                     int(stt.st_size), int(stt.st_mtime_ns)])
                    except OSError:
                        pass
        except OSError:
            pass
    blob = json.dumps(sorted(rows), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _serve_upload_count(root):
    """临时收发箱已存在的文件数（跳过隐藏目录；1000 硬顶的近似计数）。"""
    total = 0
    try:
        for _base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            total += len(files)
            if total >= _SERVE_UPLOAD_MAX_FILES:
                return total
    except OSError:
        pass
    return total


class _PreviewServer:
    """预览 HTTP 服务（运行于分离 daemon 子进程内，见 serve_preview_files）。"""

    def __init__(self):
        self._httpd = None
        self._thread = None
        self._timer = None
        self.token = ""
        self.state = None

    @property
    def active(self):
        return self._httpd is not None

    def start(self, paths, ttl_minutes=None, token=None, host=None, roots=None, names=None,
              raw_map=None, single=None, expand=None, port=0,
              upload=False, upload_dir=None, overwrite=False):
        """启动预览。paths 为已展开的**真实路径**文件列表（父进程已 realpath 化
        并按 realpath 去重）；token 可显式指定（分离 daemon 携带父进程生成的 token，
        保证状态文件/URL 与服务一致——否则服务自生新 token 而父进程 URL 用旧 token，
        404 真机竞态）。
        `names`：`realpath -> 展示用 basename`（父进程写入状态文件、daemon 经
        `preview_run_daemon` 传回）——缺省回退 realpath 的 basename。
        `raw_map`：`raw/` 路由的查表（键 = root 前缀 + 根内相对路径）。父进程已按
        "截断后的 files"建好（含单文件模式自动补登记的兄弟资产），故**传进来即权威**；
        缺省（如直接调用/测试）才按本进程的 `files` 现建一份。两边都经
        `_raw_map_build` 唯一化无根归属的同名文件键，故 URL 不会互相覆盖。
        host：监听地址（默认跟随 PEEK_HOST，默认 127.0.0.1；
        绑 0.0.0.0/:: 时 URL 显示层由 _display_host 展示局域网 IP）。
        upload：临时收发箱；upload_dir 必须是一个服务根目录（或其后代），
        overwrite=True 才允许目录上传覆盖同名文件。"""
        if paths is None or not isinstance(paths, list):
            raise ValueError("文件列表为空")
        abs_files = []
        for p in paths:
            ap = os.path.abspath(os.path.expanduser(str(p)))
            if not os.path.isfile(ap):
                raise ValueError(f"文件不存在: {p}")
            abs_files.append(ap)

        # 单 HTML/SVG：裸 serve（浏览器渲染）；单视频/音频：裸播放页；
        # 其余（含多文件）走固定模板分页画廊。
        # **锚点由调用方指定**（`single=`,）：单文件模式现在会顺带登记兄弟
        # 资产，集合长度不再等于 1，故不能再用 `len(abs_files)==1` 判断——否则
        # `serve page.html` 会退化成画廊页（真机踩到）。未指定时才按集合长度推断。
        single_media = False
        if single is not None:
            try:
                single = os.path.realpath(os.path.abspath(os.path.expanduser(str(single))))
            except (TypeError, ValueError):
                single = None
            if single is not None and not os.path.isfile(single):
                single = None
            if single is not None and single not in abs_files:
                single = None
        if single is None and len(abs_files) == 1:
            ext = os.path.splitext(abs_files[0])[1].lower()
            if ext in (".html", ".htm", ".svg", *_VIDEO_EXTS, *_AUDIO_EXTS):
                single = abs_files[0]
        if single is not None:
            single_media = os.path.splitext(single)[1].lower() in (_VIDEO_EXTS | _AUDIO_EXTS)

        #  目录导航：只发布"服务根之内的子目录"，每个发布过的目录拿一个 id；
        # 客户端靠 id 请求下一层（路径永不来自客户端 → 无穿越面）。
        #  单文件 HTML/SVG：把**该文件所在目录**补作服务根并自动登记其直属兄弟文件——
        # 否则单文件模式下的相对引用（src="pic.png"）无处可查（旧行为：404）。
        roots_real = []
        for r in (roots or []):
            try:
                rr = os.path.realpath(r)
            except OSError:
                continue
            if os.path.isdir(rr) and rr not in roots_real:
                roots_real.append(rr)
        if upload:
            if not upload_dir:
                raise ValueError("上传目录为空")
            upload_dir = os.path.realpath(upload_dir)
            if not os.path.isdir(upload_dir) or not os.access(upload_dir, os.W_OK):
                raise ValueError("上传目录不可写：%s" % upload_dir)
            if not any(upload_dir == r or upload_dir.startswith(r + os.sep)
                       for r in roots_real):
                raise ValueError("上传目录不在服务根内：%s" % upload_dir)
        # 放开"无直属文件即拒绝"——目录是一等条目，服务根下只有子目录时
        # 页面照样能列出它们并按需展开；只有"既无文件、又无可发布子目录"才是用户输入问题
        # （真正空目录 / 只有隐藏项）。判定与目录发布口径同源（`_navigable_subdirs`）。
        if not abs_files and not _navigable_subdirs(roots_real) and not upload:
            raise ValueError(NO_SERVABLE_FILES_MSG)
        siblings = []
        if single and not single_media:
            d = os.path.dirname(os.path.abspath(single))
            if d not in roots_real:
                roots_real.append(d)
            try:
                for nm in sorted(os.listdir(d))[:_SINGLE_ASSET_MAX]:
                    if nm.startswith("."):
                        continue
                    p = os.path.join(d, nm)
                    if os.path.isfile(p):
                        siblings.append(os.path.realpath(p))
            except OSError:
                pass

        token = token or secrets.token_hex(8)
        names = names or {}
        ordered = list(abs_files) + [p for p in siblings if p not in set(abs_files)]
        # 键/URL/展示名用**首见的原始 basename**（软链别名不被 realpath 改掉），
        # ap 才是真实路径（IO/身份/详情面板）；兄弟资产顺延取号。
        for ap in ordered:
            names.setdefault(ap, os.path.basename(ap))
        # raw/ 层级命名空间按服务根建表；无根归属（显式文件参数）的同名文件
        # 会撞键，故交给单一 helper 按文件顺序唯一化（`x.html`、`x.html~2`…）——
        # 父进程写进 cfg 的表与这里现建的回退表同一规则，两端 raw/ URL 不会漂移。
        raw_built, file_raw_built = _raw_map_build(roots_real, ordered, names)
        if raw_map and len(raw_map) == len(ordered):
            # 父进程传表即权威（文件键编号与它一致；值按 ordered 顺序一一对应）。
            files = dict(zip(raw_map.values(), ordered))
            raw_by_key = {fk: rk for rk, fk in raw_map.items()}
        else:
            # 缺省（直接调用/测试），或 daemon 起服前目录又变了导致表与集合数量不符：
            # 退回本进程现建的表（与父进程同一 helper，已存在文件的键完全一致）。
            raw_map = raw_built
            files = dict(zip(file_raw_built, ordered))
            raw_by_key = file_raw_built

        ttl = ttl_minutes if ttl_minutes is not None else PEEK_TTL
        ttl_note = "不自动关闭" if not ttl or ttl <= 0 else "%s 分钟后自动关闭" % ttl
        dir_ids, dir_paths, dirs = {}, {}, {}
        next_dir = 1
        for r in roots_real:
            recs = []
            for rec in _subdirs_of(r, roots_real):
                did = "d%d" % next_dir
                next_dir += 1
                dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                recs.append(dict(rec, id=did))
            dirs[r] = recs
        self.token = token
        self.state = {"token": token, "single": single, "files": files,
                      "raw_map": raw_map,
                      # 文件键 -> 唯一化后的 raw 键（`_file_entry` 生成 url/k2 用；
                      # 服务模式键天然唯一，不依赖此表）。
                      "raw_by_key": raw_by_key,
                      "raw_aliases": [_root_alias(roots_real, r) for r in roots_real],
                      "roots_real": roots_real, "dir_ids": dir_ids, "dir_paths": dir_paths,
                      "dirs": dirs, "next_dir": next_dir, "next_key": len(ordered) + 1,
                      "by_abspath": {ap: k for k, ap in files.items()},
                      "single_media": single_media, "expand": expand or {},
                      "ttl_note": ttl_note, "roots": roots or [],
                      "upload": bool(upload),
                      "upload_dir": (os.path.realpath(upload_dir) if upload_dir else None),
                      "overwrite": bool(overwrite),
                      "upload_count": (_serve_upload_count(upload_dir)
                                       if upload and upload_dir else 0)}
        _PreviewHandler.state = self.state
        try:
            #：port=0 由内核在系统临时端口范围内分配（缺省，行为同旧版）；
            # 固定端口供云安全组/防火墙按端口放行。显式固定口被占时这里直接失败，
            # 文案由 `_bind_error_detail` 给出可操作指引（不让用户猜裸 errno）。
            httpd = _BoundedThreadingHTTPServer(
                (host or PEEK_HOST, port), _PreviewHandler)
        except OSError as e:
            _PreviewHandler.state = None
            self.state = None
            # 不带"启动预览服务失败"前缀：daemon 入口（preview_run_daemon）读回 error 时
            # 会补一次，前缀会重成两句（真机见过「启动预览服务失败: 启动预览服务失败: …」）。
            raise ValueError(_bind_error_detail(host or PEEK_HOST, port, e))
        httpd.daemon_threads = True
        # 连接级超时在 `_PreviewHandler.timeout`；`httpd.timeout` 被
        # `serve_forever` 忽略，旧行的 0.5 是死代码，已删除。
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        port = httpd.server_address[1]
        pages = 1 if single else max(1, (len(abs_files) + _PER_PAGE - 1) // _PER_PAGE)
        expires = None
        if ttl and ttl > 0:
            # 状态文件跨进程/跨 daemon 读取，只能使用墙钟；进程内驻留等处用 monotonic。
            expires = time.time() + ttl * 60.0
            self._timer = threading.Timer(ttl * 60.0, self.close)
            self._timer.daemon = True
            self._timer.start()
        #：expires 注入 handler 状态——_serve_index 据此渲染 TTL 实时倒计时
        # （URL 由父进程握手后才对外可知，先起服后注入无实际可见窗口）
        self.state["expires"] = expires
        return {"success": True, "token": token, "port": port, "single": bool(single),
                "single_media": bool(single_media),
                "served": len(abs_files), "pages": pages,
                "ttl_minutes": ttl, "ttl_note": ttl_note, "expires": expires}

    def close(self):
        """关闭服务（幂等、线程安全：TTL 线程 / SIGTERM 处理器可重复调用）。"""
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        httpd, self._httpd = self._httpd, None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except OSError:
                pass
        _PreviewHandler.state = None
        self.state = None
        self.token = ""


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
