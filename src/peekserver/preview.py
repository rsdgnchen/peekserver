# preview.py — 预览渲染 + _PreviewHandler
# 状态/raw/pv、zip、run 索引与 serve 辅助分别在 preview_state.py / preview_zip.py /
# preview_service.py / preview_serve.py；本模块保留 _PreviewHandler 与 serve 上传助手。
# HTTP 路由分派与 _ServiceHandler 在 routes_base.py。

try:
    from .auth import _auth_const_eq, _csp_nonce, _page_csp
    from .core import (
        _AUDIO_EXTS,
        _CONTENT_TYPES,
        _STATE_LOCK,
        _cached_target_ok,
        _display_path,
        _expand_paths,
        _is_protected,
        _raw_parts,
        _read_state_at,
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
    from .preview_service import (
        _service_counts,
        _service_refresh_files,
        _service_scan_dir,
    )
    from .preview_state import (
        _HTTP_TIMEOUT,
        _NOSCRIPT_MAX,
        _PV_CSP,
        _PV_CSP_ONLINE,
        _SINGLE_INJECT_MAX,
        _client_files,
        _client_files_snapshot,
        _download_ascii_name,
        _editable_file,
        _file_entry,
        _fmt_ttl_left,
        _force_download_html,
        _json_for_script,
        _noscript_note,
        _preview_stderr_allowed,
        _pv_request_allowed,
        _pv_verify,
        _raw_key,
        _raw_lookup,
        _register_files,
        _renamable_file,
        _state_base,
        _state_prefix,
        _subdirs_of,
    )
    from .preview_zip import (
        _ZIP_LOCK,
        _ZIP_MAX_BYTES,
        _ZIP_MAX_FILES,
        _ZIP_WARN_BYTES,
        _ZIP_WARN_FILES,
        _zip_arcnames,
        _zip_collect,
        _zip_compress_type,
        _zip_dir_arcnames,
        _zip_filename,
        _zip_limit_error,
        _zip_open_checked,
        _zip_plan_store,
        _zip_plan_take,
    )
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .shares import (
        _SHARE_HISTORY_MAX_BYTES,
        _SHARE_RECV_NAME_RETRY,
        _share_recv_name,
    )
    from .template import _INDEX_TEMPLATE, _SINGLE_MEDIA_BODY, _SINGLE_OVERLAY, _TOOL_CSS, _render_placeholders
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

import hashlib
import http.cookies
import http.server
import json
import os
import re
import shutil
import socket
import stat
import sys
import time
import zipfile
from html import escape as _html_escape
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import quote as _quote
from urllib.parse import unquote as _unquote
from urllib.parse import urlsplit as _urlsplit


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
        body = _render_placeholders(_INDEX_TEMPLATE, {
            "__ACCENT__": accent,
            "__SCOPE_TITLE__": _html_escape(display_name),
            "__SCOPE_ROOTS__": _html_escape(roots_label),
            "__PAGE_TITLE__": _html_escape(page_title),
            "__TTL__": ttl_text,
            "__TTL_LEFT__": str(ttl_left),
            "__TOKEN__": st["token"],  #：标记提交 fetch 用（与 URL 路径同 token）
            "__CSRF__": st.get("csrf") or "",
            "__USERNAME__": _html_escape(st.get("username") or ""),
            "__BASE__": url_base,
            "__SERVICE__": service_flag,
            "__USB_VIEW__": "1" if st.get("usb") else "0",
            "__ADMIN_URL__": _json_for_script(st.get("usb_admin_url") or ""),
            "__UPLOAD__": "1" if (not st.get("service") and st.get("upload")) else "0",
            "__WATCH_SIG__": (_serve_watch_sig(st)
                              if (not st.get("service") and st.get("upload")) else ""),
            "__EPOCH__": str(st.get("epoch") or ""),
            "__REV__": (str(int(st.get("index_rev") or 0))
                        if st.get("service") else "null"),
            "__SHOW_HIDDEN__": "1" if st.get("show_hidden") else "0",
            "__ROOT_NAMES__": root_names_json,
            "__ROOT_IDS__": root_ids_json,
            "__ROOT_READONLY__": _json_for_script(
                st.get("root_read_only") or {}),
            "__RECV_VIEW__": "0",
            "__RECV_CAP__": "0",
            "__RECV_BYTES__": "0",
            "__RECV_FILES__": "0",
            "__TRASH_COUNT__": str(trash_count),
            "__SHARE_COUNT__": str(share_count),
            "__HOSTING_COUNT__": str(hosting_count),
            "__HOSTING_CAP__": str(hosting_cap),
            "__PLUGINS__": plugins_json,
            "__SHARE_VIEW__": "0",
            "__HOST_VIEW__": "0",
            "__SHARE_ALLOW_EDIT__": "0",
            "__EDITED_COUNT__": str(edited_count),
            "__SHARE_EDIT_BYTES__": "0",
            "__SHARE_EDIT_CAP__": str(_SHARE_HISTORY_MAX_BYTES),
            "__SHARE_STATUS__": "read-only",
            "__SHARE_TTL__": "0",
            "__TRASH_RETENTION__": str(trash_retention),
            "__TRASH_RETENTION_SRC__": trash_retention_src,
            "__NOSCRIPT__": "\n".join(ns),
            "__ROOTS__": roots_json,
            "__DIRS__": dirs_json,
            "__FILES__": index_json,
            "__CSP_NONCE__": nonce,
        })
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
        overlay = _render_placeholders(_SINGLE_OVERLAY, {
            "__PEEK_SINGLE_BODY__": "",
            "__TTL_LEFT__": str(ttl_left),
            "__TTL__": ttl_text,
            "__TOKEN__": st["token"],
        })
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
        body = _render_placeholders(_SINGLE_MEDIA_BODY, {
            "__PEEK_MEDIA_TAG__":
                '<%s id="peekMedia" src="%s"%s></%s>' % (tag, src, attrs, tag),
            "__PEEK_MEDIA_NAME__": _html_escape(name),
            "__PEEK_MEDIA_DL__": _html_escape(_quote(
                "/" + st["token"] + "/dl/" + self._key_of(st, abspath), safe="/-._~")),
            "__PEEK_MEDIA_SRC__": _html_escape(src),
        })
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        page = _render_placeholders(_SINGLE_OVERLAY, {
            "__PEEK_SINGLE_BODY__": body,
            "__TTL_LEFT__": str(ttl_left),
            "__TTL__": ttl_text,
            "__TOKEN__": st["token"],
        })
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
