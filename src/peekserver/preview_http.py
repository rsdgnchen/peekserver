# preview_http.py — 预览/服务共用的 HTTP 基础与响应助手
# _PreviewHTTPBase 提供请求体/响应/流式文件/Range 解析与错误日志；_PreviewHandler 在
# preview.py 组合各域 mixin。依赖方向：preview_state 在前。

try:
    from .preview_state import _preview_stderr_allowed
except ImportError:
    pass  # 合并模式：preview_state 先拼接，名字已在全局空间

import json
import socket
import sys


class _BodyError(Exception):
    """请求体不可读/超限：带可直接回给客户端的 HTTP 状态码。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


class _PreviewHTTPBase:
    """预览/服务 HTTP 基础：body、响应、整文件流、Range 与错误日志。"""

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
