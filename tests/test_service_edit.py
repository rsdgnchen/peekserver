"""文本编辑、只读根与编辑校验测试。"""

import json
import os
import re
import threading

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _png_bytes,
)


class TestServiceEdit(ServiceRunTestCase):
    """编辑用例。"""

    def test_edit_saves_text_and_contract_fields(self):
        """文本编辑落盘 + `w`/`rb` 字段 + mtime 冲突 409。"""
        path = os.path.join(self.root1, "note.txt")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("old\nline\n")
        os.chmod(path, 0o640)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["note.txt"]
        self.assertEqual(entry["w"], 1)
        self.assertTrue(entry["rb"].endswith("/raw/r1/"), entry["rb"])
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "new\ntext\n"), csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["success"])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"new\ntext\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)
        # 用页面里的旧 mtime 再写 → 409（外部修改/多标签保护）
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "again\n"), csrf)
        self.assertEqual(status, 409, body)


    def test_edit_html_source_view_keeps_download_only(self):
        """服务模式 html 有 tx/w，但 dl 与 raw 仍强制 attachment（编辑 ≠ 渲染）。"""
        path = os.path.join(self.root1, "page.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("<h1>hi</h1>\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["page.html"]
        self.assertEqual(entry.get("tx"), 1)
        self.assertEqual(entry.get("dl"), 1)
        self.assertEqual(entry.get("w"), 1)
        with opener.open(base + entry["u"], timeout=3) as resp:       # dl/
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.read(), b"<h1>hi</h1>\n")
        with opener.open(base + "/raw/r1/page.html", timeout=3) as resp:
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "<p>x</p>\n"), csrf)
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"<p>x</p>\n")


    def test_edit_rejects_binary_oversize_and_non_utf8(self):
        """非文本 400、超 2 MiB 413、非 UTF-8 400（不把替换字符写回去）。"""
        with open(os.path.join(self.root1, "a.png"), "wb") as fh:
            fh.write(_png_bytes())
        with open(os.path.join(self.root1, "bad.txt"), "wb") as fh:
            fh.write(b"\xff\xfe\x00")
        with open(os.path.join(self.root1, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        files = self._files(page)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["a.png"], "x"), csrf)
        self.assertEqual(status, 400, body)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["bad.txt"], "x"), csrf)
        self.assertEqual(status, 400, body)
        self.assertIn("UTF-8", body.get("error", ""))
        huge = "x" * (ds._EDIT_MAX_BYTES + 1)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["ok.txt"], huge), csrf)
        self.assertEqual(status, 413, body)
        with open(os.path.join(self.root1, "ok.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"ok\n")


    def test_edit_read_only_root_hidden_and_403(self):
        """只读根不给 `w`，伪造请求也 403。"""
        with open(os.path.join(self.root1, "ro.txt"), "w", encoding="utf-8") as fh:
            fh.write("ro\n")
        with open(os.path.join(self.root2, "rw.txt"), "w", encoding="utf-8") as fh:
            fh.write("rw\n")
        cfg = os.path.join(self._tmp.name, "ro-edit.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "ro", "read_only": True},
                                 {"path": self.root2, "name": "rw"}]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        files = self._files(page)
        self.assertNotIn("w", files["ro.txt"])
        self.assertEqual(files["rw.txt"].get("w"), 1)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["ro.txt"], "x"), csrf)
        self.assertEqual(status, 403, body)
        with open(os.path.join(self.root1, "ro.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"ro\n")


    def test_edit_requires_session_and_csrf(self):
        """无 session 401、无 CSRF 403（沿用写接口门禁）。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        entry = self._files(page)["a.txt"]
        status, _body = self._api(self._opener(), base, "/fs/write",
                                  self._edit_payload(entry, "x"), "")
        self.assertEqual(status, 401)
        status, _body = self._api(opener, base, "/fs/write",
                                  self._edit_payload(entry, "x"), "")
        self.assertEqual(status, 403)


    def test_edit_preserves_mode_crlf_and_bom(self):
        """写回保留原 mode / CRLF / BOM（避免一次保存整文件 diff）。"""
        path = os.path.join(self.root1, "crlf.txt")
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbfa\r\nb\r\n")
        os.chmod(path, 0o640)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["crlf.txt"]
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "x\ny\n"), csrf)
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"\xef\xbb\xbfx\r\ny\r\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)


    def test_edit_rejects_symlink(self):
        """软链不跟随（即使目标在根内）。"""
        target = os.path.join(self.root1, "real.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("real\n")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        st = {"files": {"k": link},
              "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_edit(st, "k", "x", os.path.getmtime(target))
        self.assertEqual(ctx.exception.status, 400)


    def test_edit_rejects_non_finite_mtime_and_unencodable_content(self):
        """`mt` 为 NaN/Infinity 与内容含孤立代理项都必须 400。

        缺陷态：NaN 能通过 `float()`，而 `abs(cur_mt - nan) > 0.001` 恒 False → 绕过
        mtime 冲突检测（静默覆盖并发修改）；孤立代理项让 `str.encode("utf-8")` 抛
        UnicodeEncodeError（500 / 断连）而不是可解释的 400。
        """
        path = os.path.join(self.root1, "guard.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("old\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["guard.txt"]
        for mt in (float("nan"), float("inf"), float("-inf")):
            status, body = self._api(
                opener, base, "/fs/write",
                {"key": entry["k"], "content": "changed\n", "mt": mt}, csrf)
            self.assertEqual(status, 400, (mt, body))
            self.assertIn("mtime", body.get("error", ""))
        status, body = self._api(
            opener, base, "/fs/write",
            {"key": entry["k"], "content": "\ud800", "mt": entry["mt"]}, csrf)
        self.assertEqual(status, 400, body)
        self.assertIn("UTF-8", body.get("error", ""))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old\n", "被拒绝的编辑不得落盘")


    def test_usb_edit_respects_capacity_quota(self):
        """USB 匿名面 /fs/write 增长也必须预留容量，不能绕过 --size。"""
        root = os.path.realpath(self.root1)
        path = os.path.join(root, "a.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        st = {"usb": True, "usb_capacity": 10, "usb_used": 10,
              "usb_reserved": 0, "usb_quota_lock": threading.Lock(),
              "usb_usage": lambda: 10, "upload": {"max_bytes": 0},
              "files": {"k": path}, "roots_real": [root],
              "root_read_only": {}, "protected_paths": [], "show_hidden": False,
              "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_edit(st, "k", "12345", os.path.getmtime(path))
        self.assertEqual(ctx.exception.status, 413)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "x")
        self.assertEqual(st.get("usb_reserved"), 0)
        st["usb_capacity"] = 100
        res = ds._fs_edit(st, "k", "12345", os.path.getmtime(path))
        self.assertTrue(res["success"])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "12345")
        self.assertEqual(st.get("usb_reserved"), 0)
