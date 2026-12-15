# preview.py — 预览渲染入口与 _PreviewHandler 组合
# _PreviewHandler 只保留路由入口（do_GET/do_HEAD/do_POST）与类属性；HTTP 基础与各域
# handler 分别在 preview_http.py / preview_upload.py / preview_zip_routes.py /
# preview_files.py / preview_pages.py。HTTP 路由分派与 _ServiceHandler 在 routes_base.py。

try:
    from .core import _cached_target_ok
    from .preview_files import _PreviewFilesMixin
    from .preview_http import _PreviewHTTPBase
    from .preview_pages import _PreviewPagesMixin
    from .preview_state import _HTTP_TIMEOUT, _state_prefix
    from .preview_upload import _PreviewUploadMixin
    from .preview_zip_routes import _PreviewZipMixin
except ImportError:
    pass  # 合并模式：core/preview_* 先拼接，名字已在全局空间

import http.server
from urllib.parse import unquote as _unquote


class _PreviewHandler(_PreviewUploadMixin, _PreviewZipMixin, _PreviewFilesMixin,
                      _PreviewPagesMixin, _PreviewHTTPBase,
                      http.server.BaseHTTPRequestHandler):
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
