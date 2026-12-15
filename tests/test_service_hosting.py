"""公开托管发布、管理与保护路径测试。"""

import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _real_png_bytes,
)


class TestServiceHosting(ServiceRunTestCase):
    """公开托管用例。"""

    def test_hosting_publish_files_and_folder(self):
        """发布文件/文件夹；公开读取；active attachment；列表/下载/隐藏跳过。"""
        txt = os.path.join(self.root1, "host.txt")
        png = os.path.join(self.root1, "host.png")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello hosting")
        with open(png, "wb") as fh:
            fh.write(_real_png_bytes())
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, "sub"))
        with open(os.path.join(bundle, "a.iso"), "wb") as fh:
            fh.write(b"ISO" * 100)
        with open(os.path.join(bundle, "sub", "b.bin"), "wb") as fh:
            fh.write(b"B" * 1000)
        with open(os.path.join(bundle, ".hidden"), "w", encoding="utf-8") as fh:
            fh.write("secret")
        os.makedirs(os.path.join(bundle, ".trash"))
        with open(os.path.join(bundle, ".trash", "old"), "w", encoding="utf-8") as fh:
            fh.write("old")
        symlink_ok = True
        try:
            os.symlink(txt, os.path.join(bundle, "link.txt"))
        except OSError:
            symlink_ok = False
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        dirs = self._js_array(page, "DS_DIRS")
        csrf = self._csrf(opener, base)
        self.assertLess(page.index('id="zipDl"'), page.index('id="hostingBtn"'))
        self.assertLess(page.index('id="hostingBtn"'), page.index('id="shareBtn"'))
        self.assertLess(page.index('id="lbHosting"'), page.index('id="lbShare"'))
        self.assertIn("window.DS_HOST_VIEW=0", page)
        self.assertIn("peekserver link hosting", page)
        self.assertIn('id="hostingCmdPaths"', page)
        self.assertIn("function hostingTrafficArg", page)
        res = self._hosting_publish(opener, base, csrf,
                                    files=[files["host.txt"], files["host.png"]])
        self.assertTrue(res["success"], res)
        urls = {item["name"]: item["url"] for item in res["items"]}
        self.assertEqual(len(urls), 2)
        res2 = self._hosting_publish(opener, base, csrf, files=[files["host.txt"]])
        self.assertTrue(res2["items"][0]["reused"])
        self.assertEqual(res2["items"][0]["url"], urls["host.txt"])
        path = urllib.parse.urlsplit(urls["host.txt"]).path
        status, headers, body = self._anon_get(base + path)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello hosting")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertEqual(headers.get("X-Robots-Tag"), "noindex, nofollow")
        self.assertEqual(headers.get("Content-Security-Policy"),
                         "default-src 'none'; sandbox")
        path = urllib.parse.urlsplit(urls["host.png"]).path
        status, headers, body = self._anon_get(base + path)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Disposition"), "inline")
        self.assertEqual(headers.get("Cache-Control"), "public, max-age=3600")
        self.assertTrue(body.startswith(b"\x89PNG"))
        status, headers, body = self._anon_get(base + path,
                                               {"Range": "bytes=0-7"})
        self.assertEqual(status, 206)
        self.assertEqual(len(body), 8)
        self.assertTrue(headers.get("Content-Range", "").startswith("bytes 0-7/"))
        req = urllib.request.Request(base + path, method="HEAD")
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read(), b"")
        folder = next(d for d in dirs if d["path"].endswith("/bundle"))
        res3 = self._hosting_publish(opener, base, csrf, dirs=[folder["id"]])
        self.assertTrue(res3["success"], res3)
        folder_url = res3["items"][0]["url"]
        folder_path = urllib.parse.urlsplit(folder_url).path
        status, headers, body = self._anon_get(base + folder_path)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("a.iso", html)
        self.assertIn("sub/b.bin", html)
        self.assertNotIn("/f/.hidden", html)
        self.assertNotIn("/f/.trash", html)
        if symlink_ok:
            self.assertNotIn("link.txt", html)
        self.assertIn("window.DS_HOST_VIEW=1", html)
        status, headers, body = self._anon_get(
            base + folder_path + "/f/a.iso")
        self.assertEqual(status, 200)
        self.assertEqual(len(body), 300)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        status, _headers, _body = self._anon_get(
            base + folder_path + "/f/%2e%2e/host.txt")
        self.assertEqual(status, 404)
        status, _headers, _body = self._anon_get(
            base + folder_path + "/f/.hidden")
        self.assertEqual(status, 404)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            traffic = {row[0]: row[1] for row in
                       conn.execute("SELECT name,traffic FROM hosting")}
            folder_traffic = conn.execute(
                "SELECT traffic FROM hosting WHERE kind='dir'").fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(traffic.get("host.txt", 0), 0)
        self.assertGreater(folder_traffic, 0)


    def test_hosting_management_cap_rotate(self):
        """管理列表/cap 挡位/超限 403/rotate/reset/unpublish。"""
        txt = os.path.join(self.root1, "mgmt.txt")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello management")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf, files=[files["mgmt.txt"]], traffic=16)
        self.assertTrue(res["success"], res)
        self.assertEqual(res.get("traffic"), 16)
        self.assertEqual(res.get("count"), 1)
        url = res["items"][0]["url"]
        path = urllib.parse.urlsplit(url).path

        def host_post(name, payload):
            req = urllib.request.Request(
                base + name, data=json.dumps(payload).encode("utf-8"),
                method="POST", headers={"Content-Type": "application/json",
                                        "X-CSRF-Token": csrf, "Origin": base})
            with opener.open(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with opener.open(base + "/hosting", timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["items"][0]["status"], "active")
        self.assertEqual(listing["cap"], 16)
        self.assertEqual(listing["items"][0]["cap"], 16 * 1024 ** 3)
        cap = host_post("/hosting/cap", {"cap": 8})
        self.assertEqual(cap["cap"], 8)
        with opener.open(base + "/hosting", timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(listing["items"][0]["cap"], 8 * 1024 ** 3)
        # 强制 cap 命中，公开请求 403 + no-store
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            conn.execute("UPDATE hosting SET cap=1,traffic=1")
            conn.commit()
        finally:
            conn.close()
        status, headers, _body = self._anon_get(base + path)
        self.assertEqual(status, 403)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        reset = host_post("/hosting/reset", {"ids": [listing["items"][0]["id"]]})
        self.assertEqual(reset["done"], 1)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            traffic = conn.execute("SELECT traffic FROM hosting").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(traffic, 0)
        # 重新按 8G 挡位刷新 cap，rotate 后旧 404 / 新 200
        host_post("/hosting/cap", {"cap": 8})
        rot = host_post("/hosting/rotate", {"id": listing["items"][0]["id"]})
        self.assertTrue(rot["success"])
        self.assertEqual(self._anon_get(base + path)[0], 404)
        self.assertEqual(self._anon_get(rot["url"])[0], 200)
        # unpublish 后新 URL 404，源文件仍在
        unpub = host_post("/hosting/unpublish", {"ids": [listing["items"][0]["id"]]})
        self.assertEqual(unpub["done"], 1)
        self.assertEqual(self._anon_get(rot["url"])[0], 404)
        self.assertTrue(os.path.isfile(txt))


    def test_hosting_cap_reserves_and_counts_partial(self):
        """cap 必须原子预留；客户端半读断开也要按实发字节计费。"""
        big = os.path.join(self.root1, "big.bin")
        size = 2 * 1024 * 1024
        with open(big, "wb") as fh:
            fh.write(b"x" * size)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf,
                                    files=[files["big.bin"]], traffic=16)
        path = urllib.parse.urlsplit(res["items"][0]["url"]).path
        db = os.path.join(self.data, "peekserver.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE hosting SET cap=?, traffic=0", (3 * 1024 * 1024,))
            conn.commit()
        finally:
            conn.close()

        def slow_get():
            sock = socket.create_connection(("127.0.0.1", port), timeout=10)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            except OSError:
                pass
            sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n"
                          % (path, port)).encode("ascii"))
            stream = sock.makefile("rb")
            line = stream.readline().decode("latin-1")
            stream.read(2048)
            time.sleep(0.6)
            sock.close()
            return line

        with ThreadPoolExecutor(max_workers=2) as pool:
            lines = list(pool.map(lambda _i: slow_get(), range(2)))
        codes = sorted(int(line.split()[1]) for line in lines)
        self.assertEqual(codes, [200, 403], lines)
        time.sleep(0.4)
        conn = sqlite3.connect(db)
        try:
            traffic = conn.execute("SELECT traffic FROM hosting").fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(traffic, 0)
        self.assertLessEqual(traffic, 3 * 1024 * 1024)


    def test_hosting_cap_for_unit(self):
        """挡位 8 时 >8G 条目自动 16G；off 为 0；16 全 16G。"""
        g = 1024 ** 3
        self.assertEqual(ds._hosting_cap_for(1 * g, 0), 0)
        self.assertEqual(ds._hosting_cap_for(1 * g, 8), 8 * g)
        self.assertEqual(ds._hosting_cap_for(9 * g, 8), 16 * g)
        self.assertEqual(ds._hosting_cap_for(9 * g, 16), 16 * g)


    def test_hosting_public_base_config(self):
        """hosting.public_base 生成绝对 URL；子路径被拒绝。"""
        txt = os.path.join(self.root1, "host.txt")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello")
        cfg = os.path.join(self._tmp.name, "hosting.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "hosting": {"public_base": "https://peek.example.com/"}}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf, files=[files["host.txt"]])
        self.assertTrue(res["success"], res)
        self.assertTrue(res["items"][0]["url"].startswith(
            "https://peek.example.com/h/"))
        self.assertFalse(res["local"])
        bad = os.path.join(self._tmp.name, "bad-hosting.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "hosting": {"public_base": "https://peek.example.com/peek"}}, fh)
        proc = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--config", bad,
             "--port", "0", "--data-dir", self.data],
            cwd=os.getcwd(), capture_output=True, text=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("只支持 origin", proc.stderr)


    def test_hosting_folder_file_rejects_middle_symlink(self):
        """发布文件夹内 `alias -> .git` 时不得穿透读取隐藏目录。

        缺陷态（旧代码）：只校验 realpath 仍在该发布文件夹内；`.git` 恰在文件夹内，
        软链会穿透成功。判据应是拼接路径本身已是规范形式（`real == path`）。
        """
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, ".git"))
        with open(os.path.join(bundle, ".git", "config"), "w",
                  encoding="utf-8") as fh:
            fh.write("[remote]\nurl = https://secret.example\n")
        with open(os.path.join(bundle, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.symlink(".git", os.path.join(bundle, "alias"))
        root = os.path.realpath(self.root1)
        ds._auth_init(self.data)
        st = ds._service_state([{"path": root, "name": "files"}])
        st["data_dir"] = self.data
        token = ds._hosting_publish_paths(st, [("dir", bundle)])[0]["token"]
        entry = ds._hosting_lookup(self.data, token)
        self.assertIsNotNone(entry)
        self.assertIsNone(ds._hosting_folder_file(st, entry, "alias/config"))
        self.assertIsNone(ds._hosting_folder_file(st, entry, "alias"))
        self.assertEqual(ds._hosting_folder_file(st, entry, "ok.txt"),
                         os.path.join(bundle, "ok.txt"))


    def test_hosting_and_zip_skip_protected_data_dir(self):
        """数据目录位于允许根内时，hosting / /zip 读取面不得泄露保留命名空间。

        缺陷态（旧代码）：`_hosting_scan` 不接收 protected_paths、`_zip_collect` 不判断
        `_is_protected`；发布祖先根或整根打 zip 会列出并下载 `svcdata/peekserver.sqlite3`、
        `svcdata/audit.log`，`/h/<t>/f/svcdata/...` 也可直接取到。
        """
        inside = os.path.join(self.root1, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(self.root1, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, ".git"))
        with open(os.path.join(bundle, ".git", "config"), "w",
                  encoding="utf-8") as fh:
            fh.write("[remote]\nurl = https://secret.example\n")
        os.symlink(".git", os.path.join(bundle, "alias"))
        _proc, port = self._start(data=inside)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = self._csrf(opener, base)
        root_id = self._root_ids(page)[os.path.realpath(self.root1)]
        # 先确认真实数据文件已落在受保护目录里：旧代码会把它们列进公开页/zip，
        # 否则下面的 assertNotIn 可能是空断言。
        self.assertTrue(os.path.isfile(os.path.join(inside, "peekserver.sqlite3")))
        self.assertTrue(os.path.isfile(os.path.join(inside, "audit.log")))

        # A1) 发布祖先根：匿名列表过滤数据目录，受保护文件直取 404。
        res = self._hosting_publish(opener, base, csrf, dirs=[root_id])
        self.assertTrue(res["success"], res)
        token = res["items"][0]["token"]
        status, _headers, body = self._anon_get(base + "/h/" + token)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("ok.txt", html)
        self.assertNotIn("svcdata", html)
        self.assertNotIn("peekserver.sqlite3", html)
        self.assertNotIn("audit.log", html)
        for rel in ("svcdata/peekserver.sqlite3", "svcdata/audit.log"):
            status, _headers, _body = self._anon_get(
                base + "/h/%s/f/%s" % (token, rel))
            self.assertEqual(status, 404, rel)

        # G) 发布含 `alias -> .git` 中间软链的文件夹：不得穿透。
        bundle_id = next(record["id"] for record in self._js_array(page, "DS_DIRS")
                         if record["path"].endswith("/bundle"))
        res = self._hosting_publish(opener, base, csrf, dirs=[bundle_id])
        self.assertTrue(res["success"], res)
        btoken = res["items"][0]["token"]
        status, _headers, _body = self._anon_get(
            base + "/h/%s/f/alias/config" % btoken)
        self.assertEqual(status, 404)

        # A2) 整根 /zip：归档不得包含受保护命名空间。
        resp = self._zip_form(opener, base, csrf, dirs=[root_id])
        self.assertEqual(resp.status, 200)
        with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
            names = zf.namelist()
        self.assertTrue(any(name.endswith("ok.txt") for name in names), names)
        self.assertFalse([name for name in names if "svcdata" in name], names)


    def test_hosting_resolve_rechecks_protected_path(self):
        """已有 file token 在配置变更后也不能读取后来受保护的文件。"""
        root = os.path.realpath(self.root1)
        inside = os.path.join(root, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(inside, "secret.txt"), "w", encoding="utf-8") as fh:
            fh.write("secret")
        st = {"roots_real": [root], "protected_paths": [inside]}
        self.assertIsNone(ds._hosting_resolve(
            st, {"kind": "file", "root_hash": ds._share_root_hash(root),
                 "rel": "svcdata/secret.txt"}))
