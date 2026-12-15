"""分享链接的创建、编辑归档、撤销与校验测试。"""

import hashlib
import io
import json
import os
import re
import socket
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _NoRedirect,
    _real_png_bytes,
    _wav_bytes,
)


class TestServiceShare(ServiceRunTestCase):
    """分享链接用例。"""

    def test_share_history_clear_rejects_invalid_ord(self):
        """ord 非法/负数必须 400，不能退化成“清空整条分享的 revision”。"""
        with open(os.path.join(self.root1, "hist.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        keys = self._file_keys(page)
        share = self._create_share(opener, base, csrf, [keys["hist.txt"]],
                                   allow_edit=True)
        db = os.path.join(self.data, "peekserver.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute(
                "INSERT INTO share_revisions(share_id,ord,name,share_label,root_alias,"
                "root_hash,rel,editor,size,round,kind,file,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (share["id"], 0, "hist.txt", "share #%d" % share["id"], "r1", "",
                 "hist.txt", "anonymous", 1, 1, "pre_save", "rev-x", time.time()))
            conn.commit()
        finally:
            conn.close()
        status, payload = self._json_call(
            opener, base, "/share/history/clear",
            {"share_id": share["id"], "ord": -1}, csrf)
        self.assertEqual(status, 400, payload)
        conn = sqlite3.connect(db)
        try:
            left = conn.execute("SELECT COUNT(*) FROM share_revisions").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(left, 1)


    def test_share_action_rejects_opaque_origin(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        opaque = urllib.request.Request(
            base + share["path"] + "/revoke", data=b"", method="POST",
            headers={"Origin": "null"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(opaque, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        no_origin = urllib.request.Request(
            base + share["path"] + "/revoke", data=b"", method="POST")
        with self._opener().open(no_origin, timeout=3) as resp:
            self.assertEqual(resp.status, 200)


    def test_share_closed_page_static_command_line(self):
        os.makedirs(os.path.join(self.root1, "inbox"))
        for name in ("a.txt", "b.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[
            os.path.join(self.root1, "inbox")]

        def read_closed(path):
            try:
                with self._opener().open(base + path, timeout=3) as resp:
                    return resp.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 410)
                return exc.read().decode("utf-8")

        send = self._create_share(opener, base, csrf, [keys["a.txt"]])
        status, _body = self._json_call(
            opener, base, "/share/revoke", {"ids": [send["id"]]}, csrf)
        self.assertEqual(status, 200)
        page = read_closed(send["path"])
        self.assertIn("login-form static", page)
        self.assertIn("$ send:", page)
        self.assertIn(">ended<", page)

        send = self._create_share(opener, base, csrf, [keys["b.txt"]])
        os.remove(os.path.join(self.root1, "b.txt"))
        page = read_closed(send["path"])
        self.assertIn("$ send:", page)
        self.assertIn(">unavailable<", page)

        recv = self._create_receive(opener, base, csrf, dir_id)
        status, _body = self._json_call(
            opener, base, "/share/revoke", {"ids": [recv["id"]]}, csrf)
        self.assertEqual(status, 200)
        page = read_closed(recv["path"])
        self.assertIn("$ receive:", page)
        self.assertIn(">ended<", page)


    def test_share_edit_round_reopen_and_close(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], edit_limit=2)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self.assertEqual(item["w"], 1)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello world", "mt": item["mt"], "editor": "alice"}, action)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["used_round"], 1)
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello world")
        status, used = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "again", "mt": res["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 403, used)
        status, admin = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 200, admin)
        self.assertEqual(admin["edit_round"], 2)
        self.assertEqual(admin["remaining"], 1)
        self.assertTrue(admin["can_add"])        # 仍可再加一轮（未到 9）
        status, res2 = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello again", "mt": res["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 200, res2)
        self._json_call(opener, base, "/share/edit",
                        {"id": share["id"], "action": "close"}, csrf)
        status, closed = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "nope", "mt": res2["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 403, closed)
        # close 归零；再点 0 加一轮并开放。
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["remaining"], 0)
        self.assertFalse(item["edit_open"])
        self.assertTrue(item["can_add"])
        status, re = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 200, re)
        self.assertEqual(re["remaining"], 1)
        self.assertTrue(re["edit_open"])


    def test_share_edit_limit_bounds(self):
        """--edit 0-9；9 轮时未用完也不能再 +，列表返回 remaining/can_add。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        status, bad = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "A3F9",
             "edit_limit": 10}, csrf)
        self.assertEqual(status, 400, bad)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], edit_limit=9)
        status, add = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 409, add)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["edit_limit"], 9)
        self.assertEqual(item["remaining"], 9)
        self.assertFalse(item["can_add"])


    def test_share_title_create_and_list(self):
        """分享标题 trim/折叠空白/去控制字符、40 字上限；/shares 返回；接收页顶栏可见。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]],
                                   title="  设计  稿\n")
        self.assertEqual(share.get("title"), "设计 稿")   # trim + 折叠空白 + 去换行
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["title"], "设计 稿")
        status, too_long = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "B3F9",
             "title": "x" * 41}, csrf)
        self.assertEqual(status, 400, too_long)
        status, bad_type = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "C3F9",
             "title": 123}, csrf)
        self.assertEqual(status, 400, bad_type)
        plain = self._create_share(opener, base, csrf, [keys["a.txt"]], code="D3F9")
        self.assertEqual(plain.get("title"), "")
        anon = self._opener()
        page, _action = self._share_unlock_view(anon, base, share)
        self.assertIn("<b>设计 稿</b>", page)
        page2, _a2 = self._share_unlock_view(anon, base, plain, code="D3F9")
        self.assertIn("<b>share</b>", page2)


    def test_share_task_toggle(self):
        """分享页 md 任务框——单标记翻转、不耗轮、无 revision；只读/close 拒绝。"""
        md = os.path.join(self.root1, "list.md")
        old = "- [ ] one\n- [x] two\n"
        new = "- [x] one\n- [x] two\n"
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(old)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["list.md"]], edit_limit=1)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self.assertEqual(item.get("tk"), 1)          # 编辑开放即可勾，不看剩余轮数
        status, res = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": new, "mt": item["mt"]}, action)
        self.assertEqual(status, 200, res)
        with open(md, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), new)
        _s, listing = self._json_call(opener, base, "/shares", method="GET")
        row = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(row["remaining"], 1)        # 不消耗编辑轮
        _s, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(edited["items"], [])        # 不留 revision
        status, bad = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": new + "extra\n",
                                       "mt": res["mt"]}, action)
        self.assertEqual(status, 400, bad)           # 夹带其他改动 = 全量改写，拒绝
        status, back = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": old, "mt": res["mt"]}, action)
        self.assertEqual(status, 200, back)          # 不限次数
        self._json_call(opener, base, "/share/edit",
                        {"id": share["id"], "action": "close"}, csrf)
        status, closed = self._json_call(anon, base, share["path"] + "/t/0",
                                         {"content": new, "mt": back["mt"]}, action)
        self.assertEqual(status, 403, closed)        # close 之后不可勾
        plain = self._create_share(opener, base, csrf, [keys["list.md"]], code="B3F8")
        anon2 = self._opener()
        page2, act2 = self._share_unlock_view(anon2, base, plain, code="B3F8")
        item2 = self._share_files(page2)[0]
        self.assertEqual(item2.get("tk"), 0)         # 只读分享不开放
        status, ro = self._json_call(anon2, base, plain["path"] + "/t/0",
                                     {"content": new, "mt": item2["mt"]}, act2)
        self.assertEqual(status, 403, ro)


    def test_share_edit_guards(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<b>x</b>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [keys["a.txt"], keys["x.html"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        files = self._share_files(page)
        by_name = {item["n"]: item for item in files.values()}
        self.assertEqual(by_name["a.txt"]["w"], 1)
        self.assertEqual(by_name["x.html"]["w"], 0)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/1",
            {"content": "<b>y</b>", "mt": by_name["x.html"]["mt"], "editor": "x"}, action)
        self.assertEqual(status, 400, res)
        status, conflict = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "conflict", "mt": by_name["a.txt"]["mt"] - 10, "editor": "x"},
            action)
        self.assertEqual(status, 409, conflict)
        status, ok = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "ok", "mt": by_name["a.txt"]["mt"], "editor": "x"}, action)
        self.assertEqual(status, 200, ok)
        # /shares 同时下发 edited_count，供前端免刷新更新子行
        _s, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertGreaterEqual(int(listing.get("edited_count", 0)), 1)
        plain = self._create_share(opener, base, csrf, [keys["a.txt"]])
        anon2 = self._opener()
        page2, action2 = self._share_unlock_view(anon2, base, plain)
        item2 = self._share_files(page2)[0]
        self.assertEqual(item2["w"], 0)
        status, denied = self._json_call(
            anon2, base, plain["path"] + "/w/0",
            {"content": "no", "mt": item2["mt"], "editor": "x"}, action2)
        self.assertEqual(status, 403, denied)


    def test_share_edit_history_restore_delete(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self._json_call(anon, base, share["path"] + "/w/0",
                        {"content": "hello world", "mt": item["mt"], "editor": "alice"},
                        action)
        status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(status, 200, history)
        self.assertEqual(len(history["items"]), 1)
        rev = history["items"][0]
        with opener.open(base + "/share/revision/%d" % rev["id"], timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello")
        status, _ = self._json_call(opener, base, "/share/restore",
                                    {"id": rev["id"]}, csrf)
        self.assertEqual(status, 200)
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello")
        _status, history2 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history2["items"]), 2)   # pre_save + pre_restore
        self._json_call(opener, base, "/share/revision/delete",
                        {"ids": [rev["id"]]}, csrf)
        _status, history3 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history3["items"]), 1)
        self._json_call(opener, base, "/share/history/clear",
                        {"share_id": share["id"], "ord": 0}, csrf)
        _status, history4 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history4["items"], [])
        _status, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(edited["items"], [])


    def test_share_edit_failure_keeps_history_clean(self):
        """/mtime 409 / NaN 400 都不新增 revision，文件不变。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        _page, action = self._share_unlock_view(anon, base, share)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "stale", "mt": 0}, action)
        self.assertEqual(status, 409, res)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "nan", "mt": float("nan")}, action)
        self.assertEqual(status, 400, res)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])


    def test_share_restore_decode_failure_keeps_history_clean(self):
        """/restore 非法 UTF-8 不产生 pre_restore。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        status, _res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "changed", "mt": item["mt"]}, action)
        self.assertEqual(status, 200)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            rev_id, file_name = conn.execute(
                "SELECT id,file FROM share_revisions WHERE share_id=?",
                (share["id"],)).fetchone()
        finally:
            conn.close()
        rev_path = ds._share_revision_file(self.data, share["id"], file_name)
        self.assertTrue(rev_path)
        with open(rev_path, "wb") as fh:
            fh.write(b"\xff\xfe")
        status, _res = self._json_call(opener, base, "/share/restore",
                                       {"id": rev_id}, csrf)
        self.assertEqual(status, 400)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "changed")


    def test_share_edit_rechecks_active_after_body(self):
        """/B2：慢 body 期间撤销链接，读完 body 必须 410 且不写盘。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, _action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        payload = json.dumps({"content": "revoked", "mt": item["mt"]}).encode("utf-8")
        token = share["path"].rsplit("/", 1)[-1]
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            head = ("POST /s/%s/w/0 HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                    "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                    % (token, len(payload))).encode("latin-1")
            sock.sendall(head + payload[:len(payload) // 2])
            time.sleep(0.3)
            status, _res = self._json_call(opener, base, "/share/revoke",
                                           {"ids": [share["id"]]}, csrf)
            self.assertEqual(status, 200)
            sock.sendall(payload[len(payload) // 2:])
            sock.settimeout(5)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        self.assertIn(b" 410 ", data.split(b"\r\n", 1)[0])
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])


    def test_share_edit_round_is_atomic(self):
        """/B3：并发编辑同一轮只允许一个成功，历史只留一份。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   edit_limit=1)
        page, _action = self._share_unlock_view(self._opener(), base, share)
        item = self._share_files(page)[0]
        barrier = threading.Barrier(2)

        def do_edit():
            client = self._opener()
            barrier.wait(timeout=5)
            return self._json_call(
                client, base, share["path"] + "/w/0",
                {"content": "racer", "mt": item["mt"]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _i: do_edit(), range(2)))
        statuses = sorted(status for status, _body in results)
        self.assertEqual(statuses, [200, 403], results)
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "racer")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)


    def test_share_edited_archive_survives_clean(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self._json_call(anon, base, share["path"] + "/w/0",
                        {"content": "edited", "mt": item["mt"], "editor": "alice"},
                        action)
        self._json_call(opener, base, "/share/revoke", {"ids": [share["id"]]}, csrf)
        self._json_call(opener, base, "/share/clean", {"ids": [share["id"]]}, csrf)
        _status, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(len(edited["items"]), 1)
        self.assertEqual(edited["items"][0]["name"], "a.txt")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)


    def test_share_recipient_can_revoke_by_default(self):
        """接收方结束分享默认可用（链接即凭据，不再问 allow_revoke）。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello share")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        self.assertNotIn("提取码", page)
        status, payload = self._json_call(
            anon, base, share["path"] + "/revoke", {}, action, method="POST")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)


    def test_share_get_download_and_revoke(self):
        """GET 直达列表（无解锁页/无提取码），下载/zip/撤销不变。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello share")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])

        status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(status, 200)
        self.assertNotIn("code", listing["items"][0])
        self.assertTrue(listing["items"][0]["active"])

        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            page = resp.read().decode("utf-8")
        self.assertEqual(resp.status, 200)
        self.assertIn("a.txt", page)
        self.assertIn("window.DS_SHARE_VIEW=1", page)
        self.assertIn("window.DS_SHARE_TTL=", page)
        self.assertIn("share-mode", page)
        self.assertIn("shareExp", page)
        self.assertIn("filter shared files", page)
        self.assertIn("download selected files", page)
        self.assertIn("filelist", page)
        self.assertIn("modified", page)
        self.assertNotIn("download all", page)
        self.assertNotIn("提取码", page)
        self.assertNotIn('name="code"', page)
        # 旧解锁路由直接 404，不再有第二因子。
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(urllib.request.Request(base + share["path"] + "/unlock",
                                             data=b"", method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(urllib.request.Request(base + share["path"] + "/exit",
                                             data=b"{}", method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)

        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello share")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        with anon.open(base + share["path"] + "/zip", timeout=8) as resp:
            payload = resp.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            self.assertEqual(zf.namelist(), ["a.txt"])
        with anon.open(base + share["path"] + "/zip?ords=0", timeout=8) as resp:
            payload = resp.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            self.assertEqual(zf.namelist(), ["a.txt"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"] + "/zip?ords=999", timeout=8)
        self.assertEqual(ctx.exception.code, 404)

        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"id": share["id"]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["share_count"], 0)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertTrue(listing["items"][0]["revoked"])


    def test_share_regenerate(self):
        """换 token（同清单/同到期），旧链接失效、新链接可用。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        old = share["path"]
        status, data = self._json_call(opener, base, "/share/regenerate",
                                       {"id": share["id"]}, csrf)
        self.assertEqual(status, 200, data)
        self.assertNotEqual(data["path"], old)
        self.assertEqual(float(data["expires_at"]), float(share["expires_at"]))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(base + old, timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self._opener().open(base + data["path"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("a.txt", resp.read().decode("utf-8"))
        status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["path"], data["path"])


    def test_share_restart_wipes_links_but_keeps_archive(self):
        """重启释放 shares/share_items；edited 归档仍可列表与恢复。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello edited", "mt": item["mt"]}, action)
        self.assertEqual(status, 200, res)

        proc.terminate()
        proc.wait(timeout=5)

        _proc2, port2 = self._start()
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(base2 + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        status, data = self._json_call(opener2, base2, "/shares", method="GET")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["items"], [])
        status, edited = self._json_call(opener2, base2, "/share/edited", method="GET")
        self.assertEqual(status, 200, edited)
        self.assertEqual(len(edited["items"]), 1)
        self.assertEqual(edited["items"][0]["name"], "a.txt")
        status, hist = self._json_call(
            opener2, base2, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(status, 200, hist)
        self.assertEqual(len(hist["items"]), 1)
        revision_id = hist["items"][0]["id"]
        csrf2 = self._csrf(opener2, base2)
        status, restored = self._json_call(
            opener2, base2, "/share/restore", {"id": revision_id}, csrf2)
        self.assertEqual(status, 200, restored)
        _proc2.terminate()
        _proc2.wait(timeout=5)
        err2 = _proc2.stderr.read() or ""
        self.assertIn("已释放 1 条链接", err2)


    def test_share_preview_safe_types(self):
        """分享页只读预览 txt/img/audio/video；HTML/SVG/PDF 仍下载。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello preview")
        with open(os.path.join(self.root1, "pic.png"), "wb") as fh:
            fh.write(_real_png_bytes())
        with open(os.path.join(self.root1, "tone.wav"), "wb") as fh:
            fh.write(_wav_bytes())
        for name, data in (
                ("x.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
                ("x.html", b"<html><script>alert(1)</script></html>"),
                ("doc.pdf", b"%PDF-1.4\n")):
            with open(os.path.join(self.root1, name), "wb") as fh:
                fh.write(data)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        names = ["a.txt", "pic.png", "tone.wav", "x.svg", "x.html", "doc.pdf"]
        share = self._create_share(opener, base, csrf, [keys[n] for n in names])
        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("img-src 'self' data:", csp)
        self.assertIn("script-src 'nonce-", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("frame-src 'self'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("media-src 'self'", csp)
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        page_nonce = re.search(r'<script nonce="([a-f0-9]+)"', page).group(1)
        self.assertIn("nonce-%s" % page_nonce, csp)
        match = re.search(r"window\.DS_FILES=(\[.*?\]);", page, re.S)
        self.assertIsNotNone(match)
        files = {item["n"]: item for item in json.loads(match.group(1))}
        for name in ("a.txt", "pic.png", "tone.wav"):
            self.assertEqual(files[name]["dl"], 0, files[name])
            self.assertIn("/p/", files[name]["u"])
        for name in ("x.svg", "x.html", "doc.pdf"):
            self.assertEqual(files[name]["dl"], 1, files[name])
            self.assertEqual(files[name]["u"], "#")
        self.assertIn("SHARE_VIEW&&x0&&x0.dl", page)   # 翻页兜底下载
        self.assertIn("lbSet=lbSet.filter", page)     # 只在可预览项里翻页
        self.assertIn("if(SHARE_VIEW)return;", page)  # 反查失败也不塞非预览项
        self.assertIn("location.href=_dlx.d||_dlx.u", page)  # 分享下载走 d

        with anon.open(base + share["path"] + "/p/" + files["a.txt"]["k"],
                       timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello preview")
            self.assertNotIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        with anon.open(base + share["path"] + "/p/" + files["pic.png"]["k"],
                       timeout=5) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            self.assertNotIn("attachment", resp.headers.get("Content-Disposition", ""))
        with anon.open(base + share["path"] + "/p/" + files["tone.wav"]["k"],
                       timeout=5) as resp:
            self.assertTrue(resp.headers.get("Content-Type", "").startswith("audio/"))
        for name in ("x.svg", "x.html", "doc.pdf"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                anon.open(base + share["path"] + "/p/" + files[name]["k"], timeout=5)
            self.assertEqual(ctx.exception.code, 404)
        with anon.open(base + share["path"] + "/f/" + files["a.txt"]["k"],
                       timeout=5) as resp:
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))


    def test_share_expiry(self):
        """到期 410；码锁定逻辑已随提取码删除。"""
        with open(os.path.join(self.root1, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["b.txt"]])

        anon = self._opener()
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET expires_at=? WHERE id=?",
                         (time.time() - 1, share["id"]))
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"] + "/f/0", timeout=5)
        self.assertEqual(ctx.exception.code, 410)


    def test_share_rejects_bad_input_and_anonymous_create(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for files, ttl, expected in (
                (["nope"], 3600, 404),
                ([], 3600, 400),
                ([], 0, 400)):
            status, payload = self._json_call(
                opener, base, "/share", {"files": files, "ttl": ttl}, csrf)
            self.assertEqual(status, expected, payload)

        anon = self._opener()
        status, _payload = self._json_call(
            anon, base, "/share", {"files": [], "ttl": 3600})
        self.assertEqual(status, 401)


    def test_share_receive_target_guards_unit(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        st = {"roots_real": [self.root1], "root_read_only": {}}
        root_hash = hashlib.sha256(self.root1.encode("utf-8")).hexdigest()
        share = {"mode": "receive", "target_alias": "r1", "target_rel": "inbox",
                 "target_root_hash": root_hash}
        self.assertEqual(ds._share_receive_target(st, share),
                         os.path.realpath(inbox))
        for rel in (".trash", ".trash/x", ".peek", ".peek/x", "../x", "/x"):
            bad = dict(share, target_rel=rel)
            self.assertIsNone(ds._share_receive_target(st, bad), rel)
        self.assertIsNone(ds._share_receive_target(
            st, dict(share, target_root_hash="bad")))
        self.assertIsNone(ds._share_receive_target(
            {"roots_real": [self.root1], "root_read_only": {self.root1: True}},
            share))
        self.assertIsNone(ds._share_receive_target(
            st, dict(share, target_rel="missing")))
        self.assertEqual(ds._share_receive_target(st, dict(share, target_rel="")),
                         os.path.realpath(self.root1))


    def test_share_bulk_revoke_and_clean(self):
        with open(os.path.join(self.root1, "keep.txt"), "w", encoding="utf-8") as fh:
            fh.write("keep")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        first = self._create_share(opener, base, csrf, [keys["keep.txt"]])
        second = self._create_share(opener, base, csrf, [keys["keep.txt"]])

        status, payload = self._json_call(
            opener, base, "/share/revoke",
            {"ids": [first["id"], second["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 2)
        self.assertEqual(payload["share_count"], 0)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertTrue(all(it["revoked"] for it in listing["items"]))

        status, payload = self._json_call(
            opener, base, "/share/clean",
            {"ids": [first["id"], second["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 2)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(listing["items"], [])

        active = self._create_share(opener, base, csrf, [keys["keep.txt"]])
        status, payload = self._json_call(
            opener, base, "/share/clean", {"ids": [active["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 0)
        self.assertEqual(len(payload["errors"]), 1)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(len(listing["items"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "keep.txt")))


    def test_share_ui_contract(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("window.DS_SHARE_COUNT=0", page)
        self.assertIn('id="shareBtn"', page)
        self.assertIn('id="shareOv"', page)
        # share 撤销/重生成/清理改命令栏 confirm，旧弹层不再存在
        self.assertNotIn('id="shareDelOv"', page)
        self.assertNotIn('id="shareCleanOv"', page)
        self.assertIn('id="cmdAsk"', page)
        self.assertIn('id="confirmCancel"', page)
        self.assertIn('id="confirmOk"', page)
        self.assertIn('startConfirm({mode:"revoke:"', page)
        self.assertIn('startConfirm({mode:"regenerate:"', page)
        self.assertIn('startConfirm({mode:"clean:"', page)
        self.assertIn('id="shareCopyBtn"', page)
        self.assertIn('id="shareCurlBtn"', page)
        self.assertIn('id="shareCopyCurl"', page)
        self.assertIn("function shareCurlCmd", page)
        self.assertIn("curl -fL", page)
        self.assertIn('id="shareRevokeBtn"', page)
        self.assertIn('id="shareCleanBtn"', page)
        self.assertIn("data-shares", page)
        self.assertIn("system", page)
        self.assertNotIn("data-share-copy", page)
        self.assertIn("shareTtlTok", page)
        self.assertIn("shareRegenBtn", page)
        self.assertNotIn("shareCodeTok", page)
        self.assertNotIn("shareAllowClose", page)
        # 结束分享改 #acctMenu 内两步（acctAsk("share")）
        self.assertNotIn("shareCloseOv", page)
        self.assertNotIn("shareCloseOk", page)
        self.assertIn('id="acctConfirm"', page)
        self.assertIn('id="acctCancel"', page)
        self.assertIn('acctAsk("share",$("acctBtn"))', page)
        # share-mode 不能把红/绿点的 pointer-events 一起关掉（黄点仍装饰）。
        self.assertIn("html.share-mode #acctBtn", page)
        self.assertIn("id=\"shareCreateStatus\"", page)
        self.assertIn("id=\"shareEditGroup\"", page)
        self.assertIn("id=\"shareEditTok\"", page)
        self.assertIn("--edit", page)
        self.assertIn('id="shareTtlText"', page)
        self.assertIn(".smcmd .tok", page)
        self.assertIn("sharemb", page)
        self.assertIn("smcmd", page)
        self.assertIn("smrow", page)
        self.assertIn("shareCmd", page)
        self.assertIn("shareTtlText", page)
        self.assertIn("peekserver link send", page)
        self.assertIn("peekserver link ", page)
        self.assertIn('recv?"receive":"send"', page)
        self.assertIn('id="shareCmdPaths"', page)
        self.assertIn("function shareCmdPathsText", page)
        self.assertIn("--title", page)
        self.assertIn('id="lbShare"', page)
        self.assertIn('class="pvtog" id="lbShare"', page)
        # 预览头 online 开关；pv/pvn 双 token
        self.assertIn('id="lbNet"', page)
        self.assertIn(">online</button>", page)
        self.assertIn("function _syncNetBtn", page)
        self.assertIn("function _lbToggleNet", page)
        self.assertIn("PV_NET&&x.pvn?x.pvn:x.pv", page)
        self.assertIn("function openSharePreview", page)
        self.assertIn("defaultEdit:true", page)
        # 标题空位、Enter 直建、按内容变宽；列宽回 token、两行 1.2 行距、相对时间
        self.assertIn('id="shareTitleIn"', page)
        self.assertIn('placeholder="title"', page)
        self.assertIn('maxlength="40"', page)
        self.assertIn("function shareTitleFit", page)
        self.assertIn('e.target.id==="shareTitleIn"', page)
        self.assertIn("title:title,", page)
        self.assertIn(".smcmd .share-title{", page)
        self.assertIn("#content table.sharelist th:nth-child(2){ width:auto; }", page)
        self.assertIn("#content table.sharelist td.name bdi{ display:block; line-height:1.2; }",
                      page)
        self.assertIn("line-height:1.2; margin-top:1px;", page)
        self.assertIn("fmtRel(it.created_at)", page)
        self.assertIn('var title=(it.title||"").trim();', page)
        # 所有弹窗用红点关闭；分享页任务勾选走受限路由
        # 确认类弹层全部收进命令栏/菜单，只剩 conflictOv + shareHistoryOv 两个
        self.assertEqual(page.count('<div class="mhd"><span class="dots"'), 0)
        self.assertEqual(page.count('<span class="mhd-mark"'), 2)
        self.assertEqual(page.count('class="mx" data-close='), 2)
        self.assertIn('class="mx" data-close="conflictOv"', page)
        self.assertIn('class="mx" data-close="shareHistoryOv"', page)
        self.assertIn('id="utilClose"', page)
        self.assertIn('id="utilPane"', page)
        self.assertNotIn('class="x" data-close="shareOv"', page)
        self.assertIn('SHARE_VIEW?("/t/"+', page)
        self.assertIn("SHARE_VIEW&&x.tk", page)
        # 工具 pane 第二层与列表表头同 26px
        self.assertIn(".smtb{\n  /* #421", page)
        self.assertIn("height:26px;", page)
        self.assertIn("min-height:var(--cmdbar-h); padding:0 var(--space-3);", page)
        self.assertIn(".modal .mhd{\n  /* #205", page)
        self.assertIn("font-size:var(--text-md); line-height:1.2;", page)


    def test_share_html_is_attachment_and_log_redacted(self):
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<script>alert(1)</script>")
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["x.html"]])
        token = share["path"].rsplit("/", 1)[-1]

        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            resp.read()
            self.assertIn("noindex", resp.headers.get("X-Robots-Tag", ""))
            self.assertIn("default-src 'none'", resp.headers.get("Content-Security-Policy", ""))
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"<script>alert(1)</script>")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertNotIn("inline", resp.headers.get("Content-Disposition", ""))

        proc.terminate()
        proc.wait(timeout=5)
        err = proc.stderr.read() or ""
        self.assertNotIn(token, err)
        self.assertIn("/s/<redacted>", err)


    def test_share_resolve_uses_root_hash_not_alias_order(self):
        """根顺序变化时，send 分享必须按根指纹解析，不能落到另一个根的同名文件。"""
        p1 = os.path.join(self.root1, "same.txt")
        p2 = os.path.join(self.root2, "same.txt")
        for path, body in ((p1, "one"), (p2, "two")):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        ds._auth_init(self.data)
        st_a = {"data_dir": self.data,
                "roots_real": [self.root1, self.root2],
                "files": {"k": p1}, "names": {}}
        created = ds._share_create(st_a, ["k"], 3600)
        items = ds._share_items(self.data, created["id"])
        self.assertEqual(len(items), 1)
        st_b = {"data_dir": self.data,
                "roots_real": [self.root2, self.root1]}
        resolved = ds._share_resolve(st_b, items[0])
        self.assertEqual(resolved, os.path.realpath(p1))


    def test_share_rejects_symlink_and_trash_paths(self):
        ds._auth_init(self.data)
        target = os.path.join(self.root1, "t.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("t")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        trash_dir = os.path.join(self.root1, ".trash", "batch")
        os.makedirs(trash_dir)
        trashed = os.path.join(trash_dir, "old.txt")
        with open(trashed, "w", encoding="utf-8") as fh:
            fh.write("old")
        st = {"data_dir": self.data, "roots_real": [self.root1],
              "files": {"a": link, "b": trashed}, "names": {}}
        for key in ("a", "b"):
            with self.assertRaises(ds._ShareError) as ctx:
                ds._share_create(st, [key], 3600, "A3F9")
            self.assertEqual(ctx.exception.status, 404)


    def test_share_resolve_rejects_tool_data_dir(self):
        """0.41.1：访问期也拒绝 `.peek`（创建期已拒，补防御纵深）。"""
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        os.makedirs(os.path.join(root, ".peek", "tool.html"))
        with open(os.path.join(root, ".peek", "tool.html", "kv.txt"), "w") as fh:
            fh.write("k")
        with open(os.path.join(root, "ok.txt"), "w") as fh:
            fh.write("ok")
        real = os.path.realpath(root)
        st = {"roots_real": [real]}
        self.assertIsNone(ds._share_resolve(
            st, {"root_alias": "r1", "rel": ".peek/tool.html/kv.txt"}))
        self.assertIsNotNone(ds._share_resolve(st, {"root_alias": "r1", "rel": "ok.txt"}))


    def test_share_qr_route_and_payload(self):
        """二维码按 share id 出 SVG；未登录 303、未知 404、撤销 410、URL 不带 token。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        with opener.open(base + "/share/qr/%d" % share["id"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get_content_type(), "image/svg+xml")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            body = resp.read().decode("utf-8")
        self.assertTrue(body.startswith("<svg"))
        self.assertIn('shape-rendering="crispEdges"', body)
        # 服务在子进程里，无法 mock；用同参数本地编码作确定性期望值。
        expected = ds._qr_svg(base + share["path"], box=0)
        self.assertEqual(body, expected, "载荷应为 origin+path（无 #c=）")
        self.assertNotIn(share["path"], "/share/qr/%d" % share["id"])
        anon = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + "/share/qr/%d" % share["id"], timeout=5)
        self.assertEqual(ctx.exception.code, 303, "未登录应回登录页")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/999999", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/abc", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/%d" % share["id"], timeout=5)
        self.assertEqual(ctx.exception.code, 410, "撤销后不再出码")


    def test_share_edit_ledger_failure_is_not_silent(self):
        """分享编辑轮次账本更新失败必须返回失败，不能假报成功。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(
            opener, base, csrf,
            [self._share_keys(opener, base)["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            conn.execute(
                "CREATE TRIGGER fail_share_items_update BEFORE UPDATE ON share_items "
                "BEGIN SELECT RAISE(ABORT, 'ledger down'); END")
            conn.commit()
        finally:
            conn.close()
        status, body = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "changed", "mt": item["mt"]}, action)
        self.assertEqual(status, 500, body)
        self.assertFalse(body.get("success", False), body)
