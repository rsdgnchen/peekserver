"""上传、冲突策略与 multipart 边界测试。"""

import glob
import io
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServiceUpload(ServiceRunTestCase):
    """上传用例。"""

    def test_upload_cleans_own_temp_marker(self):
        """成功上传后不留临时文件/旁车标记。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "marker.txt", b"x")
        self.assertEqual(status, 200, body)
        leftovers = [n for n in os.listdir(self.root1) if n.startswith(".peek-")]
        self.assertEqual(leftovers, [])


    def test_upload_requires_session_and_csrf(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        status, _body = self._upload(self._opener(), base, "d1", "", "a.txt", b"x")
        self.assertEqual(status, 401)
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, _body = self._upload(opener, base, rid, "", "a.txt", b"x")
        self.assertEqual(status, 403)
        status, _body = self._upload(opener, base, rid, "wrong", "a.txt", b"x")
        self.assertEqual(status, 403)
        status, body = self._upload(opener, base, "nope", csrf, "a.txt", b"x")
        self.assertEqual(status, 400)
        self.assertFalse(body.get("success"))


    def test_upload_success_registers_and_downloads(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        data = b"hello upload\n"
        status, body = self._upload(opener, base, rid, csrf, "hello.txt", data)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["success"])
        entry = body["entry"]
        self.assertEqual(entry["n"], "hello.txt")
        self.assertEqual(entry["s"], len(data))
        # 上传响应必须立刻带 w，否则要整页刷新才出现编辑按钮
        self.assertEqual(entry.get("w"), 1)
        self.assertTrue(entry.get("rb", "").endswith("/raw/r1/"))
        path = os.path.join(self.root1, "hello.txt")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), data)
        # 页面索引包含新文件；下载路由返回原字节
        self.assertIn("hello.txt", self._page(opener, base))
        with opener.open(base + entry["d"], timeout=3) as resp:
            self.assertEqual(resp.read(), data)
            self.assertIn("attachment", resp.headers["Content-Disposition"])
        # 审计记录成功事件（不含密码/token）
        with open(os.path.join(self.data, "audit.log"), encoding="utf-8") as fh:
            self.assertIn("upload_ok", fh.read())


    def test_upload_same_name_is_409(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, _body = self._upload(opener, base, rid, csrf, "keep.txt", b"first")
        self.assertEqual(status, 200)
        status, body = self._upload(opener, base, rid, csrf, "keep.txt", b"second")
        self.assertEqual(status, 409)
        self.assertIn("同名", body.get("error", ""))
        with open(os.path.join(self.root1, "keep.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"first")
        names = [n for n in os.listdir(self.root1) if not n.startswith(".")]
        self.assertEqual(names, ["keep.txt"])


    def test_upload_into_subdir_and_sanitizes_traversal(self):
        os.makedirs(os.path.join(self.root1, "sub"))
        os.makedirs(os.path.join(self.root1, "mv"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        sub = os.path.realpath(os.path.join(self.root1, "sub"))
        sid = self._dir_ids(page)[sub]
        status, body = self._upload(opener, base, sid, csrf, "in-sub.txt", b"sub")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(sub, "in-sub.txt")))
        self.assertEqual(body["entry"]["dir"], sub)
        # 文件名里的路径段只保留最后一段；不会写到根外
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "../../evil.txt", b"x")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self._tmp.name, "evil.txt")))


    def test_service_folder_upload_plan_dirs_and_files(self):
        """文件夹拖放的 plan/dirs/path 上传：预检、空目录、冲突、软链。"""
        with open(os.path.join(self.root1, "exists.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        with open(os.path.join(self.root1, "blocked.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        try:
            os.symlink("/tmp", os.path.join(self.root1, "outlink"))
        except OSError:
            pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]

        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid,
            "files": [{"rel": "sub/a.txt", "size": 5},
                      {"rel": "exists.txt", "size": 5}],
            "dirs": ["empty", "empty/nested"],
        }, csrf)
        self.assertEqual(status, 200, j)
        self.assertTrue(j["success"])
        self.assertEqual([c["rel"] for c in j["conflicts"]], ["exists.txt"])
        self.assertEqual(j["blocked"], [])
        for bad in (".secret", "../x", "a/../b", "/abs"):
            status, j = self._api(opener, base, "/upload/plan", {
                "dir": rid, "files": [{"rel": bad, "size": 1}], "dirs": []}, csrf)
            self.assertEqual(status, 400, (bad, j))
        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid, "files": [{"rel": "outlink/x.txt", "size": 1}],
            "dirs": ["blocked.txt/sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertGreaterEqual(len(j["blocked"]), 2)

        status, j = self._api(opener, base, "/upload/dirs", {
            "dir": rid, "dirs": ["empty", "empty/nested", "sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["created"], 3)
        for rel in ("empty", "empty/nested", "sub"):
            self.assertTrue(os.path.isdir(os.path.join(self.root1, rel)), rel)
        status, j = self._api(opener, base, "/upload/dirs", {
            "dir": rid, "dirs": ["empty", "empty/nested", "sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["created"], 0)

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"alpha",
                                    path="sub/a.txt")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["rel"], "sub/a.txt")
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "sub", "a.txt")))

        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid, "files": [{"rel": "sub/a.txt", "size": 5}], "dirs": []}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(len(j["conflicts"]), 1)

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"skip",
                                    path="sub/a.txt", strategy="skip")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("skipped"))
        with open(os.path.join(self.root1, "sub", "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"alpha")

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"rename",
                                    path="sub/a.txt", strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("renamed"))
        self.assertNotEqual(body["name"], "a.txt")

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"overwrite",
                                    path="sub/a.txt", strategy="overwrite")
        self.assertEqual(status, 200, body)
        with open(os.path.join(self.root1, "sub", "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"overwrite")

        status, body = self._upload(opener, base, rid, csrf, "b.txt", b"deep",
                                    path="auto/deep/b.txt")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "auto", "deep")))

        # 5000 上限的预检不能受 64 KiB 普通 JSON 限制
        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid,
            "files": [{"rel": "bulk/f%04d.txt" % i, "size": 1}
                      for i in range(3000)],
            "dirs": [],
        }, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["files"], 3000)


    def test_upload_hidden_name_rejected(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        for name in (".secret", "..", "   "):
            status, _body = self._upload(opener, base, rid, csrf, name, b"x")
            self.assertEqual(status, 400, name)
        self.assertEqual([n for n in os.listdir(self.root1) if not n.startswith(".")], [])


    def test_upload_size_limit(self):
        cfg = os.path.join(self._tmp.name, "upload.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"upload": {"max_bytes": 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "big.bin", b"x" * 4096)
        self.assertEqual(status, 413, body)
        status, _body = self._upload(opener, base, rid, csrf, "huge.bin", b"x" * (20 * 1024))
        self.assertEqual(status, 413)
        status, body = self._upload(opener, base, rid, csrf, "ok.bin", b"y" * 512)
        self.assertEqual(status, 200, body)
        self.assertEqual([n for n in os.listdir(self.root1) if not n.startswith(".")],
                         ["ok.bin"])


    def test_upload_conflict_strategies(self):
        """默认 409；rename 服务端改名；skip 不写；overwrite 旧文件进 trash。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        path = os.path.join(self.root1, "a.txt")
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"one")
        self.assertEqual(status, 200, body)
        # 默认仍是硬拒，且带 code 供前端识别
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"two")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "exists")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # rename
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"two",
                                    strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], "a (1).txt")
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "a (1).txt")))
        # skip
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"three",
                                    strategy="skip")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("skipped"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # overwrite：旧文件进该根 .trash，新文件就位
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"four",
                                    strategy="overwrite")
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"four")
        batches = glob.glob(os.path.join(self.root1, ".trash", "*", "a.txt"))
        self.assertTrue(batches, "覆盖前旧文件必须进回收站")
        with open(batches[0], "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # 非法策略
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"x",
                                    strategy="bogus")
        self.assertEqual(status, 400, body)


    def test_upload_overwrite_rejects_non_file(self):
        """同名目录/软链不能被覆盖（rename 仍可另起名字）。"""
        os.makedirs(os.path.join(self.root1, "d"))
        target = os.path.join(self.root1, "real.txt")
        with open(target, "wb") as fh:
            fh.write(b"secret")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "d", b"x",
                                    strategy="overwrite")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "not_file")
        status, body = self._upload(opener, base, rid, csrf, "d", b"x",
                                    strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], "d (1)")
        status, body = self._upload(opener, base, rid, csrf, "link.txt", b"x",
                                    strategy="overwrite")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "not_file")
        self.assertTrue(os.path.islink(link))
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"secret")


    def test_upload_read_only_root(self):
        with open(os.path.join(self.root1, "ro.txt"), "w", encoding="utf-8") as fh:
            fh.write("ro")
        cfg = os.path.join(self._tmp.name, "ro.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        files = json.loads(re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=",
                                     page, re.S).group(1))
        ro_item = next(item for item in files if item["n"] == "ro.txt")
        self.assertNotIn("rn", ro_item)                 # 只读根不显示改名入口
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro_id = ids[os.path.realpath(self.root1)]
        rw_id = ids[os.path.realpath(self.root2)]
        status, body = self._upload(opener, base, ro_id, csrf, "no.txt", b"x")
        self.assertEqual(status, 403, body)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "no.txt")))
        status, body = self._upload(opener, base, rw_id, csrf, "yes.txt", b"x")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "yes.txt")))
        self.assertEqual(body["entry"].get("rn"), 1)   # 可写根上传响应即带


    def test_upload_html_forced_download(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        payload = b"<script>alert(1)</script>"
        status, body = self._upload(opener, base, rid, csrf, "x.html", payload)
        self.assertEqual(status, 200, body)
        entry = body["entry"]
        self.assertEqual(entry["t"], "html")
        self.assertEqual(entry.get("dl"), 1)
        self.assertTrue(entry["u"].startswith("/dl/"), entry["u"])
        with opener.open(base + entry["u"], timeout=3) as resp:
            self.assertEqual(resp.read(), payload)
            self.assertIn("attachment", resp.headers["Content-Disposition"])


    def test_upload_streams_large_file_and_keeps_unicode_name(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        data = os.urandom(2 * 1024 * 1024)   # 多块 read1，验证流式拼接
        name = "镜像 2026.iso"
        status, body = self._upload(opener, base, rid, csrf, name, data, timeout=30)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], name)
        self.assertEqual(body["entry"]["t"], "disk")
        self.assertEqual(body["entry"].get("dl"), 1)
        with open(os.path.join(self.root1, name), "rb") as fh:
            self.assertEqual(fh.read(), data)


    def test_upload_parser_boundaries_and_errors(self):
        tmpdir = os.path.join(self._tmp.name, "parser")
        os.makedirs(tmpdir)
        boundary = b"----ParseBoundary"
        body = self._mp_body("a.bin", b"x\r\n--not-the-end\r\ny", boundary)

        class _OneByteReader:
            def __init__(self, data):
                self.data, self.pos = data, 0

            def read(self, n=-1):
                if self.pos >= len(self.data):
                    return b""
                n = 1 if n is None or n < 0 else min(n, 1)
                out = self.data[self.pos:self.pos + n]
                self.pos += n
                return out

            def readline(self, limit=-1):
                out = b""
                while True:
                    ch = self.read(1)
                    if not ch:
                        return out
                    out += ch
                    if ch == b"\n":
                        return out

        path, name, size = ds._upload_receive(
            _OneByteReader(body), boundary, tmpdir, 1 << 20)
        self.addCleanup(lambda: (os.path.exists(path) and os.unlink(path),
                                 ds._temp_unmark(path)))
        self.assertEqual(name, "a.bin")
        self.assertEqual(size, len(b"x\r\n--not-the-end\r\ny"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"x\r\n--not-the-end\r\ny")
        os.unlink(path)   # 成功路径的临时文件由调用方 publish/清理
        ds._temp_unmark(path)
        # 截断（无结束边界）→ 400，且不残留临时文件
        broken = body.rsplit(b"\r\n--" + boundary + b"--", 1)[0]
        with self.assertRaises(ds._UploadError) as ctx:
            ds._upload_receive(io.BytesIO(broken), boundary, tmpdir, 1 << 20)
        self.assertEqual(ctx.exception.status, 400)
        # 超限 → 413
        with self.assertRaises(ds._UploadError) as ctx:
            ds._upload_receive(io.BytesIO(body), boundary, tmpdir, 4)
        self.assertEqual(ctx.exception.status, 413)
        self.assertEqual([n for n in os.listdir(tmpdir) if n.startswith(".peek-upload-")], [])
        # filename*（RFC 5987）解码
        star = (b"--" + boundary + b"\r\n"
                b"Content-Disposition: form-data; name=\"file\"; "
                b"filename*=UTF-8''%E4%B8%AD.txt\r\n\r\n"
                b"z\r\n--" + boundary + b"--\r\n")
        path, name, _size = ds._upload_receive(io.BytesIO(star), boundary, tmpdir, 1 << 20)
        self.addCleanup(lambda: (os.path.exists(path) and os.unlink(path),
                                 ds._temp_unmark(path)))
        self.assertEqual(name, "中.txt")


    def test_upload_interrupted_cleans_temp(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekTestBoundary"
        body = self._mp_body("big.bin", b"x" * 200000, boundary)
        head = ("POST /upload?dir=%s HTTP/1.0\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "Content-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %d\r\nX-CSRF-Token: %s\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   boundary.decode("ascii"), len(body), csrf))
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            sock.sendall(head.encode("latin-1") + body[:1000])
        finally:
            sock.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if not glob.glob(os.path.join(self.root1, ".peek-upload-*")):
                break
            time.sleep(0.05)
        self.assertEqual(glob.glob(os.path.join(self.root1, ".peek-upload-*")), [])
        self.assertFalse(os.path.exists(os.path.join(self.root1, "big.bin")))


    def test_upload_missing_content_length(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        req = ("POST /upload?dir=%s HTTP/1.0\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
               "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=b\r\n\r\n"
               % (urllib.parse.quote(rid), self._cookie_header(opener), csrf))
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            sock.sendall(req.encode("latin-1"))
            status_line = sock.recv(64)
        finally:
            sock.close()
        self.assertIn(b" 411 ", status_line)


    def test_upload_rejects_body_larger_than_content_length(self):
        """声明 Content-Length 小于实际 body 时，不得把整段 multipart 写盘。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekShort"
        body = self._mp_body("short.bin", b"x" * 1024, boundary)
        head = ("POST /upload?dir=%s HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: 1\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   csrf, boundary.decode("ascii")))
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(head.encode("latin-1") + body)
            status_line = sock.recv(128)
        finally:
            sock.close()
        self.assertIn(b" 400 ", status_line)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "short.bin")))
        self.assertEqual(glob.glob(os.path.join(self.root1, ".peek-upload-*")), [])


    def test_upload_expect_100_continue(self):
        """curl 等客户端大文件会先发 `Expect: 100-continue`；HTTP/1.0 默认回 417。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekExpect"
        body = self._mp_body("expect.txt", b"continue", boundary)
        head = ("POST /upload?dir=%s HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %d\r\nExpect: 100-continue\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   csrf, boundary.decode("ascii"), len(body)))
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(head.encode("latin-1"))
            first = sock.recv(128)
            self.assertIn(b" 100 ", first)
            sock.sendall(body)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        finally:
            sock.close()
        response = b"".join(chunks)
        self.assertIn(b" 200 ", response)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "expect.txt")))


    def test_upload_config_default_and_validation(self):
        self.assertEqual(ds._config_upload({})["max_bytes"], 10 * 1024 ** 3)
        self.assertEqual(ds._config_upload({"upload": {"max_bytes": 123}}),
                         {"max_bytes": 123})
        for bad in ({"max_bytes": 0}, {"max_bytes": "x"}):
            with self.assertRaises(ValueError):
                ds._config_upload({"upload": bad})
        with self.assertRaises(ValueError):
            ds._config_upload({"upload": []})
