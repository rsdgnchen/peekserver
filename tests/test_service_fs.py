"""文件管理、跨根移动与异步任务测试。"""

import errno
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServiceFs(ServiceRunTestCase):
    """文件管理/跨根移动/异步任务用例。"""

    def test_transfer_plan_same_root_move_skips_tree_scan(self):
        """同根目录移动在计划阶段直接跳过全树扫描（rename 瞬时）。

        缺陷态：计划阶段仍 `_fs_move_tree_scan` 整棵树——大目录把一次瞬时 rename
        变成 O(n) 扫描，不可读子目录还会把请求变成 500。
        """
        src = os.path.join(self.root1, "plan-src")
        dst = os.path.join(self.root1, "plan-dst")
        os.makedirs(src)
        os.makedirs(dst)
        with open(os.path.join(src, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        st = {"roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "show_hidden": False,
              "dir_paths": {"src": src, "dst": dst}, "files": {}}
        with mock.patch.object(ds, "_fs_tree_stats",
                               side_effect=AssertionError("不应全树统计")), \
                mock.patch.object(ds, "_fs_move_tree_scan",
                                  side_effect=AssertionError("不应全树扫描")):
            plan = ds._fs_transfer_plan(st, [], ["src"], "dst", copy=False)
        self.assertFalse(plan["slow"])
        self.assertEqual((plan["count"], plan["total"]), (0, 0))


    def test_transfer_plan_tolerates_unreadable_subdir(self):
        """目录 copy/move 计划遇到不可读子目录降级为“不计大小”。

        缺陷态：`_fs_tree_stats`/`_fs_move_tree_scan` 的 OSError 直接冒泡，
        `_fs_transfer_plan` 把普通 copy/move 变成 500。
        """
        root_a = os.path.realpath(self.root1)
        root_b = os.path.realpath(self.root2)
        src = os.path.join(self.root1, "unreadable-src")
        locked = os.path.join(src, "locked")
        os.makedirs(locked)
        with open(os.path.join(src, "visible.txt"), "w", encoding="utf-8") as fh:
            fh.write("v")
        with open(os.path.join(locked, "hidden.txt"), "w", encoding="utf-8") as fh:
            fh.write("h")
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o755)
        dst = os.path.join(self.root2, "unreadable-dst")
        os.makedirs(dst)
        st = {"roots_real": [root_a, root_b], "root_read_only": {},
              "show_hidden": False,
              "dir_paths": {"src": src, "dst": dst}, "files": {}}
        for copy in (False, True):
            plan = ds._fs_transfer_plan(st, [], ["src"], "dst", copy=copy)
            self.assertFalse(plan["slow"], (copy, plan))
            self.assertGreaterEqual(plan["count"], 1, (copy, plan))


    def test_exdev_fallbacks_copy_then_remove_source(self):
        """跨设备（EXDEV）回退为复制+删源，不再裸抛成 500。

        覆盖 `_fs_publish_noreplace`（上传/改名落位的文件与目录两条分支）与
        `_trash_move_into`（删除/覆盖上传进回收站）：断言目标内容正确、源已删除。
        """
        src = os.path.join(self._tmp.name, "dev-src.txt")
        final = os.path.join(self._tmp.name, "dev-final.txt")
        with open(src, "wb") as fh:
            fh.write(b"EXDEV-PAYLOAD")
        with mock.patch.object(ds.os, "link",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._fs_publish_noreplace(src, final, False)
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"EXDEV-PAYLOAD")
        self.assertFalse(os.path.exists(src))
        # 目录分支：先 mkdir 占位，rename 抛 EXDEV 后复制整棵树
        src_dir = os.path.join(self._tmp.name, "dev-src-dir")
        os.makedirs(src_dir)
        with open(os.path.join(src_dir, "inner.txt"), "wb") as fh:
            fh.write(b"INNER")
        final_dir = os.path.join(self._tmp.name, "dev-final-dir")
        with mock.patch.object(ds.os, "rename",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._fs_publish_noreplace(src_dir, final_dir, True)
        self.assertFalse(os.path.exists(src_dir))
        with open(os.path.join(final_dir, "inner.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"INNER")
        # 回收站跨设备：rename 抛 EXDEV → 复制进批次后删源
        trash_src = os.path.join(self._tmp.name, "dev-trash-src.txt")
        with open(trash_src, "wb") as fh:
            fh.write(b"TRASH")
        dest = os.path.join(self._tmp.name, "dev-trash-batch", "dev-trash-src.txt")
        with mock.patch.object(ds.os, "rename",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._trash_move_into(trash_src, dest, False)
        with open(dest, "rb") as fh:
            self.assertEqual(fh.read(), b"TRASH")
        self.assertFalse(os.path.exists(trash_src))


    def test_fs_mkdir_newfile_rename_and_conflicts(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._api(opener, base, "/fs/mkdir",
                                 {"dir": rid, "name": "newdir"}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "newdir")))
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": rid, "name": "newdir"}, csrf)
        self.assertEqual(status, 409)
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": rid, "name": ".hidden"}, csrf)
        self.assertEqual(status, 400)
        status, body = self._api(opener, base, "/fs/newfile",
                                 {"dir": rid, "name": "note.txt"}, csrf)
        self.assertEqual(status, 200, body)
        key = body["entry"]["k"]
        # 新建空文件立刻可编辑
        self.assertEqual(body["entry"].get("w"), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "note.txt")))
        status, body = self._api(opener, base, "/fs/rename",
                                 {"file": key, "name": "renamed.txt"}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "renamed.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root1, "note.txt")))
        self._refresh(opener, base, csrf)
        key2 = self._file_keys(self._page(opener, base))["renamed.txt"]
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"file": key2, "name": "renamed.txt"}, csrf)
        self.assertEqual(status, 409)


    def test_fs_rename_directory(self):
        """目录 rename 走目录发布分支；成功迁移内容，同名目录仍 409。"""
        old = os.path.join(self.root1, "olddir")
        taken = os.path.join(self.root1, "taken")
        os.makedirs(old)
        os.makedirs(taken)
        with open(os.path.join(old, "inner.txt"), "w", encoding="utf-8") as fh:
            fh.write("inner")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = self._dir_ids(page)
        old_id = dirs[os.path.realpath(old)]
        status, body = self._api(opener, base, "/fs/rename",
                                 {"dir": old_id, "name": "newdir"}, csrf)
        self.assertEqual(status, 200, body)
        new = os.path.join(self.root1, "newdir")
        self.assertTrue(os.path.isdir(new))
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isfile(os.path.join(new, "inner.txt")))
        self._refresh(opener, base, csrf)
        dirs = self._dir_ids(self._page(opener, base))
        new_id = dirs[os.path.realpath(new)]
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"dir": new_id, "name": "taken"}, csrf)
        self.assertEqual(status, 409)
        self.assertTrue(os.path.isdir(new))
        self.assertTrue(os.path.isdir(taken))


    def test_fs_copy_move_and_cross_root(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("A")
        with open(os.path.join(self.root1, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("B")
        os.makedirs(os.path.join(self.root1, "d1"))
        with open(os.path.join(self.root1, "d1", "c.txt"), "w", encoding="utf-8") as fh:
            fh.write("C")
        os.makedirs(os.path.join(self.root1, "sub"))
        os.makedirs(os.path.join(self.root1, "mv"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        self._root_ids(page)[os.path.realpath(self.root1)]
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        keys = self._file_keys(page)
        key, keyb = keys["a.txt"], keys["b.txt"]
        # 同根复制到 sub；跨根复制到 root2 都允许
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": dirs[os.path.join(self.root1, "sub")]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "a.txt")))
        # 同名再复制 → 409（不覆盖）
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 409)
        # 跨根移动 = 复制 + 源进源根 trash；同根仍 os.rename
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [keyb], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "b.txt")))
        with open(os.path.join(self.root2, "b.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "B")
        self.assertEqual(body.get("trash_count"), 1)
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": dirs[os.path.join(self.root1, "mv")]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "a.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "mv", "a.txt")))
        # 目录递归复制到另一个根
        d1_id = dirs[os.path.join(self.root1, "d1")]
        status, body = self._api(opener, base, "/fs/copy",
                                 {"dirs": [d1_id], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "d1", "c.txt")))
        # 目录复制到自身（复制 d1 到 d1）被拒
        status, body = self._api(opener, base, "/fs/copy",
                                 {"dirs": [d1_id], "to": d1_id}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 400)


    def test_fs_cross_root_move_file_trash_and_restore(self):
        """跨根移动文件后源进源根 trash，且 restore 能恢复原位置。"""
        src = os.path.join(self.root1, "moved.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("M")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        key = self._file_keys(page)["moved.txt"]
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertEqual(body.get("trash_count"), 1)
        self.assertFalse(os.path.exists(src))
        target = os.path.join(self.root2, "moved.txt")
        self.assertTrue(os.path.isfile(target))
        items, _index = ds._trash_scan({
            "roots_real": [os.path.realpath(self.root1)],
            "root_names": {os.path.realpath(self.root1): "files"},
        })
        self.assertEqual([it["rel"] for it in items], ["moved.txt"])
        self.assertFalse(items[0]["dir"])
        # 恢复是独立动作：源回原位，目标副本仍在
        with opener.open(base + "/trash", timeout=3) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 1)
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(src))
        self.assertTrue(os.path.isfile(target))


    def test_fs_move_async_job_progress(self):
        """大目录移动走 job；轮询可拿到进度并最终完成。"""
        d = os.path.join(self.root1, "jobdir")
        os.makedirs(d)
        for i in range(201):
            with open(os.path.join(d, "f%03d.txt" % i), "w", encoding="utf-8") as fh:
                fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = self._dir_ids(page)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(d)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("async"), body)
        self.assertEqual(body.get("n"), 1)
        job = self._wait_job(opener, base, body["job"])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["pct"], 100)
        self.assertEqual(job["phase"], "done")
        self.assertEqual(job["result"]["done"], 1)
        self.assertEqual(job["result"]["errors"], [])
        self.assertEqual(job["result"]["trash_count"], 1)
        self.assertFalse(os.path.exists(d))
        target = os.path.join(self.root2, "jobdir")
        self.assertEqual(len(os.listdir(target)), 201)
        self.assertTrue(os.path.isfile(os.path.join(target, "f200.txt")))


    def test_fs_job_cancel_sets_event(self):
        """job cancel 置 Event 并暴露 running 状态供 UI 继续轮询。"""
        job = {"id": "j" * 18, "kind": "move", "state": "running",
               "phase": "copying", "n": 1, "total": 10, "done": 5,
               "current": "x.txt", "error": None, "result": None,
               "started": time.time(), "finished": None,
               "_t0": time.monotonic(), "cancel": threading.Event()}
        with ds._FS_JOBS_LOCK:
            ds._FS_JOBS[job["id"]] = job
        try:
            pub = ds._fs_job_cancel(job)
            self.assertTrue(job["cancel"].is_set())
            self.assertEqual(pub["state"], "running")
            self.assertEqual(pub["pct"], 50)
        finally:
            with ds._FS_JOBS_LOCK:
                ds._FS_JOBS.pop(job["id"], None)


    def test_fs_job_route_unknown_and_csrf(self):
        """未知 job 404；cancel 仍需 CSRF。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/fs/job/" + "a" * 20, timeout=3)
        self.assertEqual(ctx.exception.code, 404)
        status, _body = self._api(opener, base,
                                  "/fs/job/" + "a" * 20 + "/cancel", {}, "")
        self.assertEqual(status, 403)


    def test_fs_cross_root_move_dir_keeps_hidden_and_rejects_symlink(self):
        """目录移动全量随迁（含隐藏项）；含软链的目录整项拒绝。"""
        src = os.path.join(self.root1, "tree")
        os.makedirs(os.path.join(src, "sub"))
        for rel, data in (("visible.txt", "V"), (".hidden.txt", "H"),
                          ("sub/nested.txt", "N")):
            with open(os.path.join(src, rel), "w", encoding="utf-8") as fh:
                fh.write(data)
        linked = os.path.join(self.root1, "linked")
        os.makedirs(linked)
        with open(os.path.join(linked, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("X")
        os.symlink(os.path.join(linked, "x.txt"), os.path.join(linked, "ln.txt"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        dirs = self._dir_ids(page)
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(src)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(src))
        for rel, data in (("visible.txt", "V"), (".hidden.txt", "H"),
                          ("sub/nested.txt", "N")):
            with open(os.path.join(self.root2, "tree", rel), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), data)
        # 含软链的目录：整项拒绝，源不动、目标不出现
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(linked)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 400)
        self.assertIn("软链", body["errors"][0]["error"])
        self.assertTrue(os.path.isdir(linked))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "linked")))


    def test_fs_cross_root_move_read_only_roots(self):
        """源根只读 → 逐项 403；目标根只读 → 整个请求 403，源都不动。"""
        with open(os.path.join(self.root1, "ro-src.txt"), "w", encoding="utf-8") as fh:
            fh.write("R")
        with open(os.path.join(self.root2, "rw-src.txt"), "w", encoding="utf-8") as fh:
            fh.write("W")
        cfg = os.path.join(self._tmp.name, "ro-move.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro_id = ids[os.path.realpath(self.root1)]
        rw_id = ids[os.path.realpath(self.root2)]
        keys = self._file_keys(page)
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [keys["ro-src.txt"]], "to": rw_id}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 403)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "ro-src.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "ro-src.txt")))
        status, _body = self._api(opener, base, "/fs/move",
                                  {"files": [keys["rw-src.txt"]], "to": ro_id}, csrf)
        self.assertEqual(status, 403)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "rw-src.txt")))


    def test_fs_cross_root_move_rolls_back_target_when_trash_fails(self):
        """源进 trash 失败时删除目标副本，源保持不动。"""
        src = os.path.join(self.root1, "rollback.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("R")
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False), \
             mock.patch.object(ds, "_trash_move_path", side_effect=OSError("disk")):
            done, errors = ds._fs_move(st, ["k"], [], "d")
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 500)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "rollback.txt")))


    def test_fs_rename_race_does_not_overwrite(self):
        """lexists 与 rename 之间出现同名目标时，必须 409 而不是静默覆盖。"""
        src = os.path.join(self.root1, "race-src.txt")
        dst = os.path.join(self.root1, "race-dst.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("SRC")
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write("DST")
        st = {"files": {"k": src}, "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "dir_paths": {}}
        real_lexists = ds.os.path.lexists

        def fake_lexists(path):
            if os.path.realpath(path) == os.path.realpath(dst):
                return False
            return real_lexists(path)

        with mock.patch.object(ds.os.path, "lexists", side_effect=fake_lexists):
            with self.assertRaises(ds._FsError) as ctx:
                ds._fs_rename(st, "k", None, "race-dst.txt")
        self.assertEqual(ctx.exception.status, 409)
        with open(dst, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "DST")
        self.assertTrue(os.path.isfile(src))


    def test_fs_move_race_does_not_overwrite(self):
        """同根移动同样不得在目标被并发创建时覆盖它。"""
        sub = os.path.join(self.root1, "race-mv-sub")
        os.makedirs(sub)
        src = os.path.join(self.root1, "race-mv-src.txt")
        dst = os.path.join(sub, "race-mv-src.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("SRC")
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write("DST")
        st = {"files": {"k": src}, "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "dir_paths": {"d": os.path.realpath(sub)}}
        real_lexists = ds.os.path.lexists

        def fake_lexists(path):
            if os.path.realpath(path) == os.path.realpath(dst):
                return False
            return real_lexists(path)

        with mock.patch.object(ds.os.path, "lexists", side_effect=fake_lexists):
            done, errors = ds._fs_move(st, ["k"], [], "d")
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 409)
        with open(dst, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "DST")
        self.assertTrue(os.path.isfile(src))


    def test_fs_cross_root_move_same_device_uses_hardlink(self):
        """同盘跨根文件移动用硬链接进 trash + rename，不复制数据。"""
        src = os.path.join(self.root1, "same-dev.bin")
        with open(src, "wb") as fh:
            fh.write(b"S" * 4096)
        inode = os.stat(src).st_ino
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        key = self._file_keys(page)["same-dev.bin"]
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        target = os.path.join(self.root2, "same-dev.bin")
        self.assertEqual(os.stat(target).st_ino, inode)   # 没有复制，inode 不变
        items, index = ds._trash_scan({
            "roots_real": [os.path.realpath(self.root1)],
            "root_names": {os.path.realpath(self.root1): "files"},
        })
        self.assertEqual([it["rel"] for it in items], ["same-dev.bin"])
        _root, batch, rel = index[items[0]["id"]]
        self.assertEqual(os.stat(os.path.join(batch, rel)).st_ino, inode)
        self.assertEqual([n for n in os.listdir(self.root1)
                          if n.startswith(".peek-copy-")], [])
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [items[0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(src))
        self.assertTrue(os.path.isfile(target))
        self.assertEqual(os.stat(src).st_ino, inode)


    def test_fs_cross_root_move_copy_fallback_when_not_same_device(self):
        """硬链接不可用/跨盘时回退复制 + trash，目标 inode 必须不同。"""
        src = os.path.join(self.root1, "fallback.bin")
        with open(src, "wb") as fh:
            fh.write(b"F" * 4096)
        inode = os.stat(src).st_ino
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False):
            done, errors = ds._fs_move(st, ["k"], [], "d", self.data)
        self.assertEqual((done, errors), (1, []))
        target = os.path.join(self.root2, "fallback.bin")
        self.assertTrue(os.path.isfile(target))
        self.assertNotEqual(os.stat(target).st_ino, inode)
        self.assertFalse(os.path.exists(src))


    def test_fs_move_big_copy_is_mutually_exclusive(self):
        """大复制已有任务时返回 429，不叠并发复制。"""
        src = os.path.join(self.root1, "big.bin")
        with open(src, "wb") as fh:
            fh.write(b"B")
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False), \
             mock.patch.object(ds, "_FS_BIG_COPY_BYTES", 0):
            with ds._FS_BIG_COPY_LOCK:
                done, errors = ds._fs_move(st, ["k"], [], "d", self.data)
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 429)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "big.bin")))


    def test_fs_copy_file_stops_when_client_gone(self):
        """复制循环发现客户端断开就停，删临时文件、不发布目标。"""
        src = os.path.join(self.root1, "stop.bin")
        with open(src, "wb") as fh:
            fh.write(b"S" * 4096)
        dst = os.path.join(self.root2, "stop.bin")
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_copy_file(src, dst, should_stop=lambda: True)
        self.assertEqual(ctx.exception.status, 499)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(dst))
        self.assertEqual([n for n in os.listdir(self.root2)
                          if n.startswith(".peek-copy-")], [])


    def test_fs_copy_stops_when_client_gone(self):
        """copy 接口也接断连中止（取消对 copy 同样生效）。"""
        src = os.path.join(self.root1, "copy-stop.bin")
        with open(src, "wb") as fh:
            fh.write(b"C" * 4096)
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_copy(st, ["k"], [], "d", should_stop=lambda: True)
        self.assertEqual(ctx.exception.status, 499)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "copy-stop.bin")))
        self.assertEqual([n for n in os.listdir(self.root2)
                          if n.startswith(".peek-copy-")], [])


    def test_fs_read_only_root_and_root_protection(self):
        cfg = os.path.join(self._tmp.name, "ro2.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro = ids[os.path.realpath(self.root1)]
        rw = ids[os.path.realpath(self.root2)]
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": ro, "name": "nope"}, csrf)
        self.assertEqual(status, 403)
        status, _body = self._api(opener, base, "/fs/newfile",
                                  {"dir": rw, "name": "ok.txt"}, csrf)
        self.assertEqual(status, 200)
        # 根自身不可重命名（用根 id 当目录源）
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"dir": ro, "name": "x"}, csrf)
        self.assertEqual(status, 400)


    def test_fs_requires_auth_and_csrf(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        status, _body = self._api(self._opener(), base, "/fs/mkdir",
                                  {"dir": "d1", "name": "x"}, "")
        self.assertEqual(status, 401)
        opener = self._login(port)
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": "d1", "name": "x"}, "")
        self.assertEqual(status, 403)


    def test_fs_rejects_ancestor_of_service_protected_dir(self):
        """受保护的服务数据目录不可被祖先目录的复制/改名/删除带走。

        缺陷态（旧代码）：`_fs_write_guard` 只查被选中的路径本身；选中 `apps`
        （其下含 `apps/svcdata` 这个 protected 目录）复制/改名/删除会成功，
        复制品里的服务数据随后在文件管理器可见。
        """
        root = os.path.realpath(self.root1)
        apps = os.path.join(root, "apps")
        inside = os.path.join(apps, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(inside, "peekserver.sqlite3"), "w",
                  encoding="utf-8") as fh:
            fh.write("secret")
        with open(os.path.join(apps, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        st = {"roots_real": [root], "protected_paths": [inside], "files": {},
              "dir_paths": {"d0": root, "d1": apps},
              "dir_ids": {root: "d0", apps: "d1"},
              "root_read_only": {}, "show_hidden": False}
        for label, call in (
                ("copy", lambda: ds._fs_copy(st, [], ["d1"], "d0")),
                ("rename", lambda: ds._fs_rename(st, None, "d1", "apps2")),
                ("delete", lambda: ds._fs_delete(st, [], ["d1"]))):
            with self.assertRaises(ds._FsError, msg=label) as ctx:
                call()
            self.assertEqual(ctx.exception.status, 403, label)
        self.assertTrue(os.path.isfile(
            os.path.join(inside, "peekserver.sqlite3")))
        self.assertTrue(os.path.isdir(apps))


    def test_fs_copy_parent_of_peek_still_allowed(self):
        """保持 ——`.peek` 可读可复制，父目录复制不被新检查误伤。"""
        root = os.path.realpath(self.root1)
        src = os.path.join(root, "tools")
        os.makedirs(os.path.join(src, ".peek"))
        with open(os.path.join(src, ".peek", "data.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        dst = os.path.join(root, "out")
        os.makedirs(dst)
        st = {"roots_real": [root], "protected_paths": [], "files": {},
              "dir_paths": {"d0": root, "d1": src, "d2": dst},
              "dir_ids": {root: "d0", src: "d1", dst: "d2"},
              "root_read_only": {}, "show_hidden": True}
        done, errors = ds._fs_copy(st, [], ["d1"], "d2")
        self.assertEqual((done, errors), (1, []))
        self.assertTrue(os.path.isfile(
            os.path.join(dst, "tools", ".peek", "data.json")))
