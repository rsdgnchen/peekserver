"""USB 匿名面硬化回归测试。

覆盖红队确认的 P1–P5 修复面：

- P1 容量配额：`_usb_quota_reserve/_usb_quota_release` 的原子预留（单元），以及
  异步复制在 job 终态结算用量后，第二次复制必须 413（旧代码 200）。
- P2 保留命名空间：`.peekserver-usb` 不发布、猜 key 删除被拒；只读模式拒绝 `/hidden`。
- P3 USB `/zip`：无 session/CSRF 也能打包下载（旧代码恒 403）。
- P4 删除目录：`/fs/delete` 后索引子树清理，`/refresh?full=1` 后 `DS_DIRS` 不再有残留。
- P5 硬化：`/hidden` 的 Origin 必须是 http/https 绝对形式（`//host` 403）；
  Host 缺失/空/多冒号/重复一律拒绝；`/pv` CSP 带 `frame-ancestors 'self'` 与
  `sandbox allow-scripts`。

启动/请求模式复用 `tests/test_usb_mode.py::TestUsbMode`：真起
`peekserver.py usb ... --allow-plain-dir` 子进程 + 真 HTTP。每个用例独立临时目录与
端口、结束清理子进程。旧代码（0.71.3）上这些用例应 FAIL，修复后 PASS。
"""

import errno
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile

import peekserver as ds

_POSIX_ONLY = unittest.skipUnless(os.name == "posix",
                                  "USB 服务端依赖 POSIX（fcntl 文件锁）")


def _header(headers, name):
    """大小写不敏感地取响应头（`dict(resp.headers)` 保留服务端写法）。"""
    want = name.lower()
    for key, value in (headers or {}).items():
        if key.lower() == want:
            return value
    return ""


@_POSIX_ONLY
class UsbQuotaUnitTest(unittest.TestCase):
    """P1 单元：容量预留在锁内原子记账，释放后可复用（不真起服务）。"""

    @staticmethod
    def _usb_state(capacity=1000):
        return {
            "usb": True,
            "usb_capacity": capacity,
            "usb_used": 0,
            "usb_reserved": 0,
            "usb_quota_lock": threading.Lock(),
            "upload": {"max_bytes": capacity},
        }

    def test_reserve_is_atomic_and_release_reuses_capacity(self):
        for name in ("_usb_quota_reserve", "_usb_quota_release"):
            self.assertTrue(hasattr(ds, name),
                            "peekserver 缺少  API %s" % name)
        st = self._usb_state()
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait(timeout=5)
            ok = bool(ds._usb_quota_reserve(st, 700))
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(sorted(results), [False, True],
                         "两个 700 的并发预留只能有一个成功：%r" % (results,))
        self.assertEqual(int(st["usb_reserved"]), 700)

        ds._usb_quota_release(st, 700)
        self.assertEqual(int(st["usb_reserved"]), 0)
        self.assertTrue(ds._usb_quota_reserve(st, 700), "释放后应能再次预留")
        self.assertEqual(int(st["usb_reserved"]), 700)
        ds._usb_quota_release(st, 700)

    def test_reserve_rejects_over_capacity_sequentially(self):
        st = self._usb_state()
        self.assertTrue(ds._usb_quota_reserve(st, 700))
        self.assertFalse(ds._usb_quota_reserve(st, 400),
                         "已预留 700 时再预留 400 必须失败")
        self.assertEqual(int(st["usb_reserved"]), 700)

    def test_oserror_status_maps_invalid_to_400(self):
        self.assertEqual(ds._fs_oserror_status(OSError(errno.EINVAL, "x")), 400)
        self.assertEqual(ds._fs_oserror_status(OSError(errno.ENAMETOOLONG, "x")), 400)
        self.assertEqual(ds._fs_oserror_status(OSError(errno.ENOSPC, "x")), 507)



class _UsbHarness(unittest.TestCase):
    """真起 USB 子进程的公共脚手架（独立 tempdir + 独立端口 + 清理）。"""

    @staticmethod
    def _free_port():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
        finally:
            sock.close()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "usb")
        os.makedirs(self.root)
        self.data = os.path.join(self._tmp.name, "data")
        self.script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..",
                                                   "peekserver.py"))

    def _cleanup_proc(self, proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stderr is not None:
            proc.stderr.close()

    def _origin(self, port):
        return "http://127.0.0.1:%d" % port

    def _start(self, extra=(), wait=200):
        port = self._free_port()
        cmd = [sys.executable, self.script, "usb", self.root,
               "--port", str(port), "--host", "127.0.0.1",
               "--data-dir", self.data, "--poll", "0.2", "--allow-plain-dir"]
        cmd.extend(extra)
        proc = subprocess.Popen(cmd, cwd=os.path.dirname(self.script),
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                text=True)
        self.addCleanup(self._cleanup_proc, proc)
        status = self._wait_status(port, wait)
        self.assertEqual(status, wait, "USB 启动未达到预期状态 %d" % wait)
        return port

    def _request(self, port, path, method="GET", data=None, headers=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                     data=data, headers=headers or {},
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def _wait_status(self, port, want, timeout=10.0):
        deadline = time.time() + timeout
        status = None
        while time.time() < deadline:
            try:
                status, _body, _headers = self._request(port, "/healthz")
                if status == want:
                    return status
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.1)
        return status

    def _json_post(self, port, path, payload, origin=None):
        headers = {"Content-Type": "application/json"}
        headers["Origin"] = self._origin(port) if origin is None else origin
        return self._request(port, path, "POST",
                             json.dumps(payload).encode("utf-8"), headers)

    def _page(self, port):
        status, body, _headers = self._request(port, "/")
        self.assertEqual(status, 200)
        return body.decode("utf-8", "replace")

    @staticmethod
    def _page_globals(page, name):
        marker = "window.%s=" % name
        index = page.find(marker)
        if index < 0:
            raise AssertionError("页面缺少 %s（USB 索引未渲染？）" % marker)
        value, _end = json.JSONDecoder().raw_decode(page, index + len(marker))
        return value

    def _root_id(self, page):
        root_ids = self._page_globals(page, "DS_ROOT_IDS")
        self.assertTrue(root_ids, "页面缺少根目录 id")
        return next(iter(root_ids.values()))

    def _file_key(self, port, name):
        page = self._page(port)
        entries = self._page_globals(page, "DS_FILES")
        for entry in entries:
            if entry.get("n") == name:
                return entry.get("k")
        self.fail("页面索引里没有 %s：%r" % (name, [e.get("n") for e in entries]))

    def _refresh_full(self, port):
        status, body, _headers = self._request(
            port, "/refresh?full=1", "POST", b"",
            {"Origin": self._origin(port)})
        self.assertEqual(status, 200, body[:300])
        return json.loads(body)

    def _mkdirs(self, port, rel_dirs):
        """建目录（含嵌套）；返回 (root_id, {目录名: dir_id})，id 取刷新后的索引。"""
        root_id = self._root_id(self._page(port))
        status, body, _headers = self._json_post(
            port, "/upload/dirs", {"dir": root_id, "dirs": list(rel_dirs)})
        self.assertEqual(status, 200, body[:300])
        payload = self._refresh_full(port)
        return root_id, {rec.get("name"): rec.get("id")
                         for rec in payload.get("dirs") or []}

    def _raw_get(self, port, headers):
        """用原始 Host 头发 GET（`skip_host=True` 才能构造缺 Host 的请求）。"""
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            conn.putrequest("GET", "/", skip_host=True, skip_accept_encoding=True)
            for name, value in headers:
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    def _wait_job(self, port, job_id, timeout=20.0):
        """轮询 `/fs/job/<id>` 到终态，并等 `finished` 落定（job 终态后才结算配额）。"""
        deadline = time.time() + timeout
        last = {}
        while time.time() < deadline:
            status, body, _headers = self._request(port, "/fs/job/%s" % job_id)
            if status == 200:
                try:
                    last = (json.loads(body) or {}).get("job") or {}
                except ValueError:
                    last = {}
                if (last.get("state") in ("done", "error", "canceled")
                        and last.get("finished")):
                    return last
            time.sleep(0.1)
        self.fail("job %s 未在 %.0fs 内到终态：%r" % (job_id, timeout, last))

    def _multipart(self, filename, content):
        boundary = "----peekusb-hardening"
        body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                 "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                 % (boundary, filename)).encode("utf-8") + content +
                ("\r\n--%s--\r\n" % boundary).encode("utf-8"))
        return body, {"Content-Type": "multipart/form-data; boundary=%s" % boundary}


@_POSIX_ONLY
class UsbHardeningTest(_UsbHarness):
    """P1–P5 的 USB 匿名面回归（每个用例独立 tempdir/端口/子进程）。"""

    # ---- P5：Origin ---------------------------------------------------------

    def test_hidden_origin_requires_http_scheme(self):
        """`//host` 这类无 scheme 的 Origin 必须 403；http(s) 绝对 Origin 仍可用。"""
        port = self._start()
        for origin in ("//127.0.0.1:%d" % port, "null", "http://evil.example"):
            status, body, _headers = self._json_post(
                port, "/hidden", {"show": False}, origin=origin)
            self.assertIn(status, (400, 403),
                          "Origin %r 应被拒绝（实际 %s：%s）"
                          % (origin, status, body[:160]))
        status, body, _headers = self._json_post(
            port, "/hidden", {"show": False}, origin=self._origin(port))
        self.assertEqual(status, 200, body[:200])

    # ---- P5：Host -----------------------------------------------------------

    def test_host_header_validation(self):
        """缺 Host/空 Host/多冒号 Host/重复 Host 拒绝；正常 Host 200。"""
        port = self._start()
        good = "127.0.0.1:%d" % port
        cases = [
            ("missing", []),
            ("empty", [("Host", "")]),
            ("extra-colon", [("Host", "127.0.0.1:%d:extra" % port)]),
            ("duplicate", [("Host", good), ("Host", good)]),
        ]
        for label, headers in cases:
            status = self._raw_get(port, headers)
            self.assertIn(status, (400, 403),
                          "%s Host 应被拒绝（实际 %s）" % (label, status))
        self.assertEqual(self._raw_get(port, [("Host", good)]), 200)

    # ---- P2：只读面 /hidden -------------------------------------------------

    def test_hidden_rejected_in_read_only_mode(self):
        port = self._start(["--read-only"])
        status, body, _headers = self._json_post(port, "/hidden", {"show": True})
        self.assertEqual(status, 403,
                         "只读 USB 不得切换隐藏文件（实际 %s：%s）"
                         % (status, body[:200]))

    # ---- P2：保留名 `.peekserver-usb` --------------------------------------

    def test_marker_not_published_and_undeletable(self):
        marker = os.path.join(self.root, ".peekserver-usb")
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("usb\n")
        port = self._start()
        status, body, _headers = self._json_post(port, "/hidden", {"show": True})
        self.assertEqual(status, 200, body[:200])
        files = self._page_globals(self._page(port), "DS_FILES")
        names = [entry.get("n") for entry in files]
        self.assertNotIn(".peekserver-usb", names,
                         "USB 寻盘标记不得发布（即使打开隐藏文件）：%r" % names)
        guessed = [entry.get("k") for entry in files
                   if entry.get("n") == ".peekserver-usb"]
        guessed.extend(["1-.peekserver-usb", "2-.peekserver-usb"])
        for key in guessed:
            status, body, _headers = self._json_post(
                port, "/fs/delete", {"files": [key], "dirs": []})
            self.assertIn(status, (400, 403),
                          "标记 key %r 必须被拒绝（实际 %s：%s）"
                          % (key, status, body[:160]))
        self.assertTrue(os.path.isfile(marker), "`.peekserver-usb` 不得被删除")

    # ---- P3：USB /zip -------------------------------------------------------

    def test_zip_bundles_uploaded_file_without_csrf(self):
        port = self._start()
        root_id = self._root_id(self._page(port))
        content = b"hello-usb-zip\n"
        body, headers = self._multipart("up.txt", content)
        headers["Origin"] = self._origin(port)
        status, response, _headers = self._request(
            port, "/upload?dir=%s" % root_id, "POST", body, headers)
        self.assertEqual(status, 200, response[:300])
        key = json.loads(response)["entry"]["k"]
        status, response, headers = self._request(
            port, "/zip", "POST", json.dumps({"keys": [key]}).encode("utf-8"),
            {"Content-Type": "application/json", "Origin": self._origin(port)})
        self.assertEqual(status, 200, response[:300])
        self.assertIn("application/zip", _header(headers, "Content-Type"))
        with zipfile.ZipFile(io.BytesIO(response)) as zf:
            names = zf.namelist()
        self.assertTrue(any(name.endswith("up.txt") for name in names),
                        "zip 里应含 up.txt：%r" % names)
        with zipfile.ZipFile(io.BytesIO(response)) as zf:
            self.assertEqual(zf.read(names[0]), content)

    # ---- P4：删除目录后的索引残留 ------------------------------------------

    def test_delete_dir_drops_subtree_from_index(self):
        port = self._start()
        _root_id, dirs = self._mkdirs(port, ["a/b"])
        self.assertIn("a", dirs)
        status, body, _headers = self._request(port, "/ls/%s" % dirs["a"])
        self.assertEqual(status, 200, body[:300])
        sub = json.loads(body)
        self.assertIn("b", [rec.get("name") for rec in sub.get("dirs") or []])
        status, body, _headers = self._json_post(
            port, "/fs/delete", {"files": [], "dirs": [dirs["a"]]})
        self.assertEqual(status, 200, body[:300])
        self.assertFalse(os.path.exists(os.path.join(self.root, "a")))
        self._refresh_full(port)
        names = [rec.get("name") for rec in
                 self._page_globals(self._page(port), "DS_DIRS")]
        self.assertNotIn("a", names, "已删目录 a 仍在 DS_DIRS：%r" % names)
        self.assertNotIn("b", names, "已删目录 a 的后代 b 仍在 DS_DIRS：%r" % names)

    # ---- P1：异步复制配额 --------------------------------------------------

    def test_async_copy_quota_blocks_second_copy(self):
        """复制 10MiB（>8MiB 触发 job）后用量须结算，第二次复制必须 413。"""
        big = os.path.join(self.root, "big.bin")
        with open(big, "wb") as fh:
            fh.write(b"\0" * (10 * 1024 * 1024))
        port = self._start(["--size", "28M"])
        _root_id, dirs = self._mkdirs(port, ["dst1", "dst2"])
        self.assertIn("dst1", dirs)
        self.assertIn("dst2", dirs)
        key = self._file_key(port, "big.bin")
        status, body, _headers = self._json_post(
            port, "/fs/copy", {"files": [key], "dirs": [], "to": dirs["dst1"]})
        self.assertEqual(status, 200, body[:300])
        payload = json.loads(body)
        self.assertTrue(payload.get("async"),
                        "10MiB 复制应走异步 job：%r" % payload)
        job = self._wait_job(port, payload.get("job"))
        self.assertEqual(job.get("state"), "done", job)
        copied = os.path.join(self.root, "dst1", "big.bin")
        self.assertTrue(os.path.isfile(copied), "第一次复制应成功")
        self.assertEqual(os.path.getsize(copied), 10 * 1024 * 1024)
        status, body, _headers = self._json_post(
            port, "/fs/copy", {"files": [key], "dirs": [], "to": dirs["dst2"]})
        self.assertEqual(status, 413,
                         "用量结算后第二次复制应 413（实际 %s：%s）"
                         % (status, body[:200]))

    # ---- P5：/pv CSP --------------------------------------------------------

    def test_pv_csp_has_frame_ancestors_and_sandbox(self):
        with open(os.path.join(self.root, "page.html"), "w",
                  encoding="utf-8") as fh:
            fh.write("<!doctype html><title>usb pv</title>")
        port = self._start()
        entries = self._page_globals(self._page(port), "DS_FILES")
        entry = next((item for item in entries if item.get("n") == "page.html"),
                     None)
        self.assertIsNotNone(entry, "页面索引缺少 page.html：%r"
                             % [item.get("n") for item in entries])
        pv_url = entry.get("pv")
        self.assertTrue(pv_url, "page.html 缺少 /pv 沙箱预览入口：%r" % entry)
        status, body, headers = self._request(port, pv_url)
        self.assertEqual(status, 200, body[:300])
        csp = _header(headers, "Content-Security-Policy")
        self.assertIn("sandbox allow-scripts", csp,
                      "/pv CSP 缺 sandbox allow-scripts：%r" % csp)
        self.assertNotIn("allow-same-origin", csp,
                         "/pv CSP 不得含 allow-same-origin：%r" % csp)
        self.assertIn("frame-ancestors 'self'", csp,
                      "/pv CSP 缺 frame-ancestors 'self'：%r" % csp)

    def test_concurrent_uploads_cannot_exceed_capacity(self):
        """两个并发上传各 700KB，1M 配额下只能成功一个；旧代码可双成功。"""
        port = self._start(["--size", "1M"])
        root_id = self._root_id(self._page(port))
        barrier = threading.Barrier(2)
        results = []

        def send(index):
            body, headers = self._multipart("race%d.bin" % index, b"z" * 700000)
            headers["Origin"] = self._origin(port)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                conn.putrequest("POST", "/upload?dir=%s" % root_id)
                for key, value in headers.items():
                    conn.putheader(key, value)
                conn.putheader("Content-Length", str(len(body)))
                conn.endheaders()
                barrier.wait()
                conn.send(body)
                response = conn.getresponse()
                results.append(response.status)
                response.read()
            finally:
                conn.close()

        threads = [threading.Thread(target=send, args=(i,)) for i in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertIn(200, results)
        self.assertIn(413, results)
        total = sum(os.path.getsize(os.path.join(self.root, name))
                    for name in os.listdir(self.root) if name.startswith("race"))
        self.assertLessEqual(total, 1024 * 1024)

    def test_zip_bundles_directory_without_csrf(self):
        """USB 目录 zip 也必须走 service 分支，不能因跳过 CSRF 把 dir_ids 清空。"""
        os.makedirs(os.path.join(self.root, "sub"))
        with open(os.path.join(self.root, "sub", "b.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("b\n")
        port = self._start()
        dirs = self._page_globals(self._page(port), "DS_DIRS")
        entry = next(item for item in dirs if item.get("name") == "sub")
        status, response, headers = self._request(
            port, "/zip", "POST", json.dumps({"dirs": [entry["id"]]}).encode(),
            {"Content-Type": "application/json", "Origin": self._origin(port)})
        self.assertEqual(status, 200, response[:300])
        self.assertIn("application/zip", _header(headers, "Content-Type"))
        with zipfile.ZipFile(io.BytesIO(response)) as zf:
            self.assertIn("sub/b.txt", zf.namelist())


if __name__ == "__main__":
    unittest.main()
