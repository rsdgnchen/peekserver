"""链接 CLI、send/receive、zip 与下载测试。"""

import http.client
import http.cookiejar
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServiceLink(ServiceRunTestCase):
    """链接发送/接收用例。"""

    def test_link_manifest(self):
        """JSON manifest（Accept 与 ?format=json）、send/receive、404/410。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        for url, headers in (
                (base + share["path"] + "?format=json", {}),
                (base + share["path"], {"Accept": "application/json"})):
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers.get_content_type(), "application/json")
                self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
                data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["api"], 1)
            self.assertEqual(data["mode"], "send")
            self.assertEqual(data["count"], 1)
            self.assertEqual(data["files"][0]["name"], "a.txt")
            self.assertEqual(data["files"][0]["url"], share["path"] + "/f/0")
            self.assertEqual(data["download_all"], share["path"] + "/zip")

        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        recv = self._create_receive(opener, base, csrf, dir_id, size=16)
        with urllib.request.urlopen(base + recv["path"] + "?format=json", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["mode"], "receive")
        self.assertEqual(int(data["cap_bytes"]), 16 * 1024 ** 3)
        self.assertEqual(int(data["used_bytes"]), 0)
        self.assertEqual(int(data["max_files"]), 1000)
        self.assertIn("naming", data)
        self.assertNotIn("target", data)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + "/s/nope?format=json", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(json.loads(ctx.exception.read().decode())["success"], False)

        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + share["path"] + "?format=json", timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        self.assertEqual(json.loads(ctx.exception.read().decode())["success"], False)


    def test_link_cli_info_pull_push(self):
        """link info/pull/push 端到端；方向错配报错。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("alpha")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        out = os.path.join(self._tmp.name, "out")
        cmd = [sys.executable, "peekserver.py", "link"]

        def run(*argv):
            return subprocess.run(cmd + list(argv), capture_output=True, text=True,
                                  timeout=60)

        r = run("info", base + share["path"], "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        info = json.loads(r.stdout)
        self.assertEqual(info["mode"], "send")
        self.assertEqual(info["files"][0]["name"], "a.txt")

        r = run("pull", base + share["path"], "--into", out, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(out)), ["a.txt"])
        with open(os.path.join(out, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "alpha")
        r = run("pull", base + share["path"], "--into", out, "--json")
        self.assertEqual(r.returncode, 1, "默认不覆盖已存在文件")
        r = run("pull", base + share["path"], "--into", out, "--skip-existing", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)

        roots = self._root_ids(self._page(opener, base))
        recv = self._create_receive(opener, base, csrf, list(roots.values())[0])
        local = os.path.join(self._tmp.name, "up.txt")
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("upload")
        r = run("push", base + recv["path"], local, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        pushed = json.loads(r.stdout)["uploaded"][0]
        self.assertTrue(pushed["name"].startswith("up-"))
        self.assertTrue(os.path.isfile(os.path.join(self.root1, pushed["name"])))
        r = run("push", base + share["path"], local)
        self.assertEqual(r.returncode, 1)
        r = run("pull", base + recv["path"], "--into", out)
        self.assertEqual(r.returncode, 1)


    def test_link_zip_extract_guards(self):
        """CLI 解包拒绝 zip-slip 与符号链接。"""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("../evil.txt", "x")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                info = zipfile.ZipInfo("link")
                info.external_attr = 0o120777 << 16
                zf.writestr(info, "target")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("ok.txt", "ok")
            with zipfile.ZipFile(buf) as zf:
                paths = ds._link_zip_extract(zf, tmp)
            self.assertEqual(len(paths), 1)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "ok.txt")))


    def test_link_zip_extract_rejects_symlink_targets(self):
        """/预置目标/父目录软链都不跟随，正常解压不回归。"""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            secret = os.path.join(out, "secret.txt")
            with open(secret, "w", encoding="utf-8") as fh:
                fh.write("SAFE")
            os.symlink(secret, os.path.join(tmp, "evil.txt"))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("evil.txt", "PWN")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp, overwrite=True)
            with open(secret, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "SAFE")
            os.symlink(out, os.path.join(tmp, "sub"))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("sub/x.txt", "PWN")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            self.assertFalse(os.path.exists(os.path.join(out, "x.txt")))


    def test_link_download_rejects_part_symlink(self):
        """/预置 .part 软链不被跟随；正常下载仍可用。"""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            secret = os.path.join(out, "secret.txt")
            with open(secret, "w", encoding="utf-8") as fh:
                fh.write("SAFE")
            dest = os.path.join(tmp, "file.txt")
            os.symlink(secret, dest + ".part")
            with self.assertRaises(ValueError):
                ds._link_download("data:text/plain,hello", dest)
            with open(secret, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "SAFE")
            self.assertFalse(os.path.exists(dest))
            os.unlink(dest + ".part")
            ds._link_download("data:text/plain,hello", dest, expected=5)
            with open(dest, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "hello")


    def test_link_receive_create_upload_and_capacity(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        dir_id = self._dir_ids(page)[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, size=8,
                                     code="A3F9", title="drop")
        self.assertIn("inbox", share.get("target", ""))
        anon = self._opener()
        recv_page, acsrf = self._share_unlock_view(anon, base, share)
        self.assertIn("window.DS_RECV_VIEW=1", recv_page)
        self.assertIn('id="recvCap"', recv_page)
        self.assertIn("available", recv_page)
        self.assertNotIn(self.root1, recv_page)
        self.assertNotIn("inbox", recv_page)
        status, res = self._share_upload(
            anon, base, share, acsrf, "photo.txt", b"hello")
        self.assertEqual(status, 200, res)
        self.assertEqual(int(res.get("recv_files")), 1)
        self.assertEqual(int(res.get("recv_bytes")), 5)
        self.assertEqual(int(res.get("recv_cap")), 8 * 1024 ** 3)
        name = res.get("name", "")
        self.assertRegex(name, r"^photo-\d{8}-\d{6}-[a-z0-9]{4}\.txt$")
        with open(os.path.join(inbox, name), "rb") as fh:
            self.assertEqual(fh.read(), b"hello")
        status, res2 = self._share_upload(
            anon, base, share, acsrf, "photo.txt", b"world")
        self.assertEqual(status, 200, res2)
        name2 = res2["name"]
        self.assertNotEqual(name, name2)
        self.assertTrue(os.path.isfile(os.path.join(inbox, name2)))
        with anon.open(base + share["path"], timeout=5) as resp:
            recv_page2 = resp.read().decode("utf-8")
        self.assertIn("window.DS_RECV_BYTES=10", recv_page2)
        self.assertIn("window.DS_RECV_FILES=2", recv_page2)
        for rest in ("/f/0", "/zip"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                anon.open(base + share["path"] + rest, timeout=5)
            self.assertEqual(ctx.exception.code, 404)


    def test_link_receive_oversize_closes_connection_and_stays_healthy(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        _page, acsrf = self._share_unlock_view(anon, base, share)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=10 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        raw = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            raw.putrequest("POST", share["path"] + "/u")
            raw.putheader("Cookie", self._cookie_header(anon))
            raw.putheader("X-CSRF-Token", acsrf)
            raw.putheader("Content-Type", "multipart/form-data; boundary=----x")
            raw.putheader("Content-Length", str(10 ** 9))
            raw.endheaders()
            resp = raw.getresponse()
            self.assertEqual(resp.status, 413)
            self.assertEqual((resp.getheader("Connection") or "").lower(), "close")
            resp.read()
        finally:
            raw.close()
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            self.assertEqual(resp.status, 200)


    def test_link_receive_speed_create_and_validation(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, speed=50)
        self.assertEqual(int(share.get("recv_speed")), 50)
        lim = ds._share_recv_limiter(share["id"], 50)
        self.assertIs(lim, ds._share_recv_limiter(share["id"], 50))
        self.assertIsNone(ds._share_recv_limiter(share["id"], 0))
        status, payload = self._json_call(
            opener, base, "/share",
            {"mode": "receive", "dir": dir_id, "ttl": 3600, "code": "A3F9",
             "size": 8, "speed": 31}, csrf)
        self.assertEqual(status, 400, payload)
        _page, _acsrf = self._share_unlock_view(self._opener(), base, share)


    def test_recv_upload_budget_capped_by_free_space(self):
        """receive 的实际写入上限 = min(剩余容量, 磁盘余量-留白)。"""
        margin = ds._UPLOAD_FREE_MARGIN
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, None),
                         (8 * 1024 ** 3, False))
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, 1024 ** 3),
                         (1024 ** 3 - margin, True))
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, 1024)[0], 0)


    def test_link_receive_without_csrf(self):
        """receive 上传不再要分享 CSRF；token 即凭据。"""
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        status, res = self._share_upload(anon, base, share, "", "a.txt", b"x")
        self.assertEqual(status, 200, res)
        status, res = self._json_call(opener, base, "/share/revoke",
                                      {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, res)
        status, res = self._share_upload(anon, base, share, "", "b.txt", b"y")
        self.assertEqual(status, 410, res)


    def test_link_receive_size_count_and_target_guards(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        _page, acsrf = self._share_unlock_view(anon, base, share)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=10 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        status, res = self._share_upload(anon, base, share, acsrf, "big.txt",
                                         b"0123456789ABCDEF")
        self.assertEqual(status, 413, res)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=?, recv_files=1000 WHERE id=?",
                         (8 * 1024 ** 3, share["id"]))
            conn.commit()
        finally:
            conn.close()
        status, res = self._share_upload(anon, base, share, acsrf, "many.txt", b"x")
        self.assertEqual(status, 413, res)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_files=0 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        os.rmdir(inbox)
        status, res = self._share_upload(anon, base, share, acsrf, "gone.txt", b"x")
        self.assertEqual(status, 410, res)
        for body in ({"mode": "receive", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 1},
                     {"mode": "receive", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 32},
                     {"mode": "send", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 8}):
            status, _res = self._json_call(opener, base, "/share", body, csrf)
            self.assertIn(status, (400, 403), body)


    def test_link_ui_contract(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        self.assertIn('id="shareBtn"', page)
        self.assertIn(">link</button>", page)
        self.assertIn('id="lbShare"', page)
        self.assertIn("send/receive", page)
        self.assertIn("receive into", page)
        self.assertIn("--size", page)
        self.assertIn('id="recvFile"', page)
        self.assertIn("available", page)
        self.assertIn('"links"', page)
        self.assertIn("no links yet", page)
        self.assertIn("window.DS_RECV_VIEW=0", page)
        self.assertIn('id="recvCap"', page)
        self.assertIn('id="shareSpeedTok"', page)
        self.assertIn("MAKE_SPEED_MB", page)
        self.assertIn("payload.speed=MAKE_SPEED_MB", page)
        self.assertIn("upStart(fi.files,{recv:true})", page)
        self.assertIn("html.share-mode.recv-mode #upCancel", page)
        self.assertIn("UP.recv", page)
        self.assertNotIn("recvUploadFiles", page)
        self.assertNotIn("RECV_UP", page)
        self.assertIn('id="shareSelStat"', page)
        self.assertIn("shareSelStat\").hidden=true", page)
        self.assertIn("receive · ", page)
        self.assertIn(".smpath .lmode span:not(.on)", page)
        self.assertIn("min-height:180px", page)
        with open(os.path.join(self.root1, "not-a-receive.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")


    def test_link_receive_management_row(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, size=16,
                                     title="drop")
        status, data = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(status, 200, data)
        item = next(it for it in data["items"] if it["id"] == share["id"])
        self.assertEqual(item["mode"], "receive")
        self.assertIn("inbox", item["target"])
        self.assertEqual(int(item["recv_cap"]), 16 * 1024 ** 3)
        self.assertEqual(int(item["recv_bytes"]), 0)
        self.assertEqual(int(item["count"]), 0)


    def test_link_hosting_cli_publishes_and_serves(self):
        """CLI 直接读 data dir 发布；根名路径；/h/<token> 可匿名取。"""
        with open(os.path.join(self.root1, "cli-host.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("hello cli")
        os.makedirs(self.data, exist_ok=True)
        with open(os.path.join(self.data, "roots.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}]}, fh)
        argv = [sys.executable, "peekserver.py", "link", "hosting",
                "--data-dir", self.data, "--json",
                "--traffic", "off", "files/cli-host.txt"]
        r = subprocess.run(argv, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["count"], 1)
        token = payload["items"][0]["token"]
        self.assertTrue(payload["items"][0]["url"].endswith("/h/" + token))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/h/" + token, timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello cli")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        bad = subprocess.run(
            [sys.executable, "peekserver.py", "link", "hosting",
             "--data-dir", self.data, "/etc/hostname"],
            capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("允许根", bad.stderr)


    def test_link_send_receive_cli_creates_manifests(self):
        """CLI 创建 send/receive；本机 run 的 JSON manifest 可读。"""
        with open(os.path.join(self.root1, "cli-send.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("hello send")
        os.makedirs(os.path.join(self.root1, "cli-inbox"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port

        def run(*extra):
            return subprocess.run(
                [sys.executable, "peekserver.py", "link"] + list(extra) +
                ["--data-dir", self.data, "--json"],
                capture_output=True, text=True)

        r = run("send", "--ttl", "24h", "--edit", "0", "--title", "cli title",
                "files/cli-send.txt")
        self.assertEqual(r.returncode, 0, r.stderr)
        sent = json.loads(r.stdout)
        self.assertEqual(sent["mode"], "send")
        self.assertEqual(sent["status"], "read-only")
        with urllib.request.urlopen(
                base + sent["path"] + "?format=json", timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["mode"], "send")
        self.assertEqual(manifest["count"], 1)
        self.assertEqual(manifest["title"], "cli title")

        r = run("receive", "--ttl", "24h", "--size", "8", "--speed", "off",
                "files/cli-inbox")
        self.assertEqual(r.returncode, 0, r.stderr)
        recv = json.loads(r.stdout)
        self.assertEqual(recv["mode"], "receive")
        self.assertEqual(recv["status"], "upload only")
        with urllib.request.urlopen(
                base + recv["path"] + "?format=json", timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["mode"], "receive")
        self.assertEqual(int(manifest["cap_bytes"]), 8 * 1024 ** 3)
