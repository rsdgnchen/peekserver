# preview_files.py — 预览/服务文件与资源服务（/f、/dl、/raw、/pv）
# _PreviewFilesMixin；HTTP 流式发送在 preview_http.py。
# 依赖方向：core/hosting/preview_state/template 在前。

try:
    from .core import _CONTENT_TYPES, _cached_target_ok, _raw_parts
    from .hosting import _HOSTING_ACTIVE_CSP, _hosting_reserve, _hosting_settle
    from .preview_state import (
        _PV_CSP,
        _PV_CSP_ONLINE,
        _download_ascii_name,
        _force_download_html,
        _pv_request_allowed,
        _pv_verify,
        _raw_key,
        _raw_lookup,
    )
    from .template import _TOOL_CSS
except ImportError:
    pass  # 合并模式：core/hosting/preview_state/template 先拼接，名字已在全局空间

import os
from urllib.parse import quote as _quote


class _PreviewFilesMixin:
    """单文件/资源/附件与 Range 服务。"""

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
