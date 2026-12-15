"""回收站 CLI、批次/保留期/分页与清理测试。"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestTrashCli(unittest.TestCase):
    """trash CLI 的 list / restore / empty、--root 与 --yes。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root1 = os.path.join(self._tmp.name, "root1")
        self.root2 = os.path.join(self._tmp.name, "root2")
        os.makedirs(self.root1)
        os.makedirs(self.root2)
        self.data = os.path.join(self._tmp.name, "data")
        os.makedirs(self.data)
        self.config = os.path.join(self._tmp.name, "config.json")
        with open(self.config, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "r1"},
                                 {"path": self.root2, "name": "r2",
                                  "read_only": True}]}, fh)
        self.env = dict(os.environ, PEEKSERVER_CONFIG=self.config,
                        PEEKSERVER_DATA_DIR=self.data)

    def _batch(self, root, name, rel, content="x"):
        batch = os.path.join(root, ".trash", name)
        target = os.path.join(batch, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        with open(os.path.join(batch, ".manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({"items": [{"rel": rel, "name": os.path.basename(rel),
                                  "dir": False}]}, fh)
        return batch

    def _cli(self, *args, env=None):
        return subprocess.run([sys.executable, "peekserver.py", "trash"] + list(args),
                              capture_output=True, text=True,
                              env=env or self.env, cwd=os.getcwd())

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_list_restore_and_empty(self):
        batch = self._batch(self.root1, "20260101-000000-aaa", "a.txt", "hello")
        payload = self._json(self._cli("list", "--json"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["root_name"], "r1")
        ident = payload["items"][0]["id"]
        restored = self._json(self._cli("restore", ident, "--json"))
        self.assertEqual(restored["done"], 1)
        self.assertFalse(os.path.exists(batch))
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        self._batch(self.root1, "20260102-000000-bbb", "b.txt")
        emptied = self._json(self._cli("empty", "--root", "r1", "--yes", "--json"))
        self.assertEqual(emptied["batches"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, ".trash",
                                                     "20260102-000000-bbb")))

    def test_empty_requires_yes_and_readonly_is_refused(self):
        batch = self._batch(self.root1, "20260103-000000-ccc", "c.txt")
        dry = self._cli("empty", "--root", "r1")
        self.assertEqual(dry.returncode, 1)
        self.assertIn("--yes", dry.stderr)
        self.assertTrue(os.path.exists(os.path.join(batch, "c.txt")))
        ro = self._batch(self.root2, "20260104-000000-ddd", "d.txt")
        refused = self._cli("empty", "--root", "r2", "--yes", "--json")
        self.assertEqual(refused.returncode, 1)
        self.assertTrue(os.path.exists(os.path.join(ro, "d.txt")))
        done = self._cli("empty", "--root", "r1", "--yes", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(batch))

    def test_root_filter_and_allow_override(self):
        self._batch(self.root1, "20260105-000000-eee", "e.txt")
        self._batch(self.root2, "20260106-000000-fff", "f.txt")
        only_r2 = self._json(self._cli("list", "--root", "r2", "--json"))
        self.assertEqual([it["root_name"] for it in only_r2["items"]], ["r2"])
        ident = self._json(self._cli("list", "--root", "r1", "--json"))["items"][0]["id"]
        wrong_root = self._cli("restore", ident, "--root", "r2", "--json")
        self.assertEqual(wrong_root.returncode, 1)
        only_r1 = self._json(self._cli("list", "--allow", self.root1, "--json"))
        self.assertEqual([it["root_name"] for it in only_r1["items"]],
                         [os.path.basename(self.root1)])

    def test_orphan_root_path_list_restore_empty(self):
        """--root-path 扫描已移除根的 .trash；list/restore/empty 全通且不混配置根。"""
        orphan = os.path.join(self._tmp.name, "orphan")
        os.makedirs(orphan)
        self._batch(orphan, "20260103-000000-ccc", "nested/c.txt", "orphan")
        payload = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["root_name"], "orphan")
        self.assertEqual(payload["items"][0]["rel"], "nested/c.txt")
        ident = payload["items"][0]["id"]
        restored = self._json(self._cli("restore", ident, "--root-path", orphan, "--json"))
        self.assertEqual(restored["done"], 1)
        with open(os.path.join(orphan, "nested", "c.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "orphan")
        # 只清 --root-path 的目录，配置根（root1）里的批次不受影响
        self._batch(self.root1, "20260104-000000-ddd", "keep.txt")
        self._batch(orphan, "20260105-000000-eee", "gone.txt")
        listed = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(listed["count"], 1)
        emptied = self._json(self._cli("empty", "--root-path", orphan, "--yes", "--json"))
        self.assertGreaterEqual(emptied["batches"], 1)
        self.assertFalse(os.path.exists(os.path.join(
            orphan, ".trash", "20260105-000000-eee")))
        self.assertTrue(os.path.isdir(os.path.join(
            self.root1, ".trash", "20260104-000000-ddd")))

    def test_orphan_root_path_validation(self):
        """--root-path 拒绝 /、缺 .trash、软链 .trash。"""
        r = self._cli("list", "--root-path", "/", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("不能把 /", r.stderr)
        empty = os.path.join(self._tmp.name, "empty")
        os.makedirs(empty)
        r = self._cli("list", "--root-path", empty, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".trash", r.stderr)
        os.makedirs(os.path.join(self.root1, ".trash"), exist_ok=True)
        link = os.path.join(self._tmp.name, "linked")
        os.makedirs(link)
        os.symlink(os.path.join(self.root1, ".trash"), os.path.join(link, ".trash"))
        r = self._cli("list", "--root-path", link, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".trash", r.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                     "root 无视目录权限，无法构造只读根")
    def test_orphan_root_path_read_only(self):
        """只读孤儿根 list 可用，empty 记 403 且批次保留。"""
        orphan = os.path.join(self._tmp.name, "ro")
        os.makedirs(orphan)
        self._batch(orphan, "20260106-000000-fff", "ro.txt")
        os.chmod(orphan, 0o500)
        self.addCleanup(os.chmod, orphan, 0o700)
        payload = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(payload["count"], 1)
        r = self._cli("empty", "--root-path", orphan, "--yes", "--json")
        self.assertEqual(r.returncode, 1)
        data = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(any(err.get("status") == 403 for err in data["errors"]), data)
        self.assertTrue(os.path.isdir(os.path.join(
            orphan, ".trash", "20260106-000000-fff")))

class TestServiceTrash(ServiceRunTestCase):
    """回收站用例。"""

    def test_trash_purge_accepts_root_dicts(self):
        """保留期 sweeper 传的是根 dict；_trash_purge_expired 不得因此崩溃。"""
        batch = os.path.join(self.root1, ".trash", "20200101-000000-abc123")
        os.makedirs(batch)
        with open(os.path.join(batch, "old.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        old = time.time() - 40 * 86400
        os.utime(batch, (old, old))
        removed = ds._trash_purge_expired([{"path": self.root1}], 30, None)
        self.assertEqual(removed, 1)
        self.assertFalse(os.path.exists(batch))


    def test_service_cleans_stale_temps_on_start(self):
        """/只清带标记的旧临时文件；用户同名文件/无标记目录保留。"""
        user_file = os.path.join(self.root1, ".peek-upload-notes.txt")
        user_dir = os.path.join(self.root1, ".peek-move-userdir")
        with open(user_file, "w", encoding="utf-8") as fh:
            fh.write("user")
        os.makedirs(user_dir)
        old_run = ds._TEMP_RUN_ID
        try:
            ds._TEMP_RUN_ID = "old-run-for-test"
            fd, stale_file = ds._temp_file(self.root1, "copy")
            os.close(fd)
            stale_dir = ds._temp_dir(self.root1, "move")
        finally:
            ds._TEMP_RUN_ID = old_run
        _proc, port = self._start()
        self.assertTrue(os.path.exists(user_file), "用户同名文件被误删")
        self.assertTrue(os.path.isdir(user_dir), "用户无标记目录被误删")
        self.assertFalse(os.path.exists(stale_file), "带标记的旧临时文件未清理")
        self.assertFalse(os.path.exists(stale_dir), "带标记的旧临时目录未清理")
        self.assertFalse(os.path.exists(stale_file + ".owner"), "标记未清理")


    def test_deep_cleanup_only_removes_marked_old_temps(self):
        """子目录里的带标记旧临时文件也能被有界递归清理。"""
        sub = os.path.join(self.root1, "sub", "deep")
        os.makedirs(sub)
        user = os.path.join(sub, ".peek-upload-notes.txt")
        with open(user, "w", encoding="utf-8") as fh:
            fh.write("user")
        old_run = ds._TEMP_RUN_ID
        try:
            ds._TEMP_RUN_ID = "old-run-for-test"
            fd, stale = ds._temp_file(sub, "upload")
            os.close(fd)
        finally:
            ds._TEMP_RUN_ID = old_run
        removed, _capped = ds._cleanup_stale_temps_deep([self.root1])
        self.assertGreaterEqual(removed, 1)
        self.assertFalse(os.path.exists(stale), "子目录旧临时文件未清理")
        self.assertTrue(os.path.exists(user), "子目录用户同名文件被误删")


    def test_fs_delete_restore_and_empty(self):
        with open(os.path.join(self.root1, "del.txt"), "w", encoding="utf-8") as fh:
            fh.write("D")
        os.makedirs(os.path.join(self.root1, "del-dir"))
        with open(os.path.join(self.root1, "del-dir", "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("X")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        key = self._file_keys(page)["del.txt"]
        status, body = self._api(opener, base, "/fs/delete",
                                 {"files": [key], "dirs": [dirs[os.path.join(self.root1, "del-dir")]]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 2)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "del.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root1, "del-dir")))
        self.assertTrue(os.path.isdir(os.path.join(self.root1, ".trash")))
        with opener.open(base + "/trash", timeout=5) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 2)
        ids = [item["id"] for item in trash["items"]]
        status, body = self._api(opener, base, "/trash/restore", {"ids": ids}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 2)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "del.txt")))
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "del-dir")))
        # 再删一次，empty 清空
        status, _body = self._api(opener, base, "/fs/delete",
                                  {"files": [self._file_keys(self._page(opener, base))["del.txt"]]},
                                  csrf)
        self.assertEqual(status, 200)
        status, body = self._api(opener, base, "/trash/empty", {}, csrf)
        self.assertEqual(status, 200, body)
        with opener.open(base + "/trash", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read().decode("utf-8"))["count"], 0)


    def test_trash_write_rejects_symlinked_trash(self):
        """`.trash` 是软链/非目录时写侧 403，绝不给根外 rename 目标。

        缺陷态：`os.makedirs(trash, exist_ok=True)` 跟随软链，删除/覆盖上传的源会被
        rename 到允许根之外（静默数据逃逸）。这里同时验 `_fs_delete` 的逐项错误与
        `_trash_move_path` 的直抛。
        """
        root = os.path.join(self._tmp.name, "guard-root")
        os.makedirs(root)
        outside = os.path.join(self._tmp.name, "guard-outside")
        os.makedirs(outside)
        victim = os.path.join(root, "victim.txt")
        with open(victim, "w", encoding="utf-8") as fh:
            fh.write("V")
        os.symlink(outside, os.path.join(root, ".trash"))
        st = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
              "show_hidden": False, "files": {"victim": victim}, "dir_paths": {}}
        done, errors = ds._fs_delete(st, ["victim"], [], None)
        self.assertEqual(done, 0)
        self.assertEqual([(item["status"], item["name"]) for item in errors],
                         [(403, "victim.txt")])
        self.assertTrue(os.path.isfile(victim), "拒绝写入时源必须原样保留")
        self.assertEqual(os.listdir(outside), [], "软链外不得出现任何文件")
        with self.assertRaises(ds._FsError) as ctx:
            ds._trash_move_path(st, victim, False)
        self.assertEqual(ctx.exception.status, 403)
        self.assertTrue(os.path.isfile(victim))
        # 非目录 `.trash` 同样拒绝（不能靠 makedirs 的异常落成 500 或跟随失败）
        os.unlink(os.path.join(root, ".trash"))
        with open(os.path.join(root, ".trash"), "w", encoding="utf-8") as fh:
            fh.write("not a dir")
        done, errors = ds._fs_delete(st, ["victim"], [], None)
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 403)
        self.assertTrue(os.path.isfile(victim))


    def test_trash_manifest_failure_is_reported_and_keeps_batch(self):
        """清单写失败不能静默成功，已进批次的条目保留可手工恢复。

        缺陷态：旧 `_trash_manifest_write` 吞掉 OSError 且无返回值，`_fs_delete` 照常
        报删除成功——回收站列表看不到条目，用户以为文件已可恢复。
        """
        root = os.path.join(self._tmp.name, "manifest-root")
        os.makedirs(root)
        path = os.path.join(root, "f.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("F")
        st = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
              "show_hidden": False, "files": {"f": path}, "dir_paths": {}}
        with mock.patch.object(ds, "_trash_manifest_write", return_value=False):
            done, errors = ds._fs_delete(st, ["f"], [], None)
        self.assertEqual(done, 1)
        self.assertEqual(len(errors), 1, errors)
        self.assertEqual(errors[0]["status"], 500)
        self.assertIn("清单写入失败", errors[0]["error"])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(
            len(glob.glob(os.path.join(root, ".trash", "*", "f.txt"))), 1,
            "文件应保留在回收站批次内（可手工恢复）")
        # `_trash_move_path`（跨根移动的源删除）同样保留批次并报 500。
        path2 = os.path.join(root, "g.txt")
        with open(path2, "w", encoding="utf-8") as fh:
            fh.write("G")
        st2 = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
               "show_hidden": False, "files": {"g": path2}, "dir_paths": {}}
        with mock.patch.object(ds, "_trash_manifest_write", return_value=False):
            with self.assertRaises(ds._FsError) as ctx:
                ds._trash_move_path(st2, path2, False)
        self.assertEqual(ctx.exception.status, 500)
        self.assertFalse(os.path.exists(path2))
        self.assertEqual(
            len(glob.glob(os.path.join(root, ".trash", "*", "g.txt"))), 1)


    def test_fs_empty_dir_delete_restore(self):
        empty = os.path.join(self.root1, "empty-dir")
        os.makedirs(empty)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        status, body = self._api(opener, base, "/fs/delete",
                                 {"dirs": [dirs[empty]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(empty))
        with opener.open(base + "/trash", timeout=5) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 1)
        self.assertTrue(trash["items"][0]["dir"])
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(empty))


    def test_fs_restore_conflict_and_parent_recreate(self):
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "r.txt"), "w", encoding="utf-8") as fh:
            fh.write("R")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        sub_id = dirs[sub]
        with opener.open(base + "/ls/" + urllib.parse.quote(sub_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        key = next(x["k"] for x in ls["files"] if x["n"] == "r.txt")
        status, _body = self._api(opener, base, "/fs/delete", {"files": [key]}, csrf)
        self.assertEqual(status, 200)
        os.rmdir(sub)   # 原父目录也消失
        with opener.open(base + "/trash", timeout=5) as resp:
            item = json.loads(resp.read().decode("utf-8"))["items"][0]
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [item["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(sub, "r.txt")))   # 父目录自动重建
        # 造同名冲突：再删一次并手动放回同名文件
        with opener.open(base + "/ls/" + urllib.parse.quote(sub_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        key = next(x["k"] for x in ls["files"] if x["n"] == "r.txt")
        self._api(opener, base, "/fs/delete", {"files": [key]}, csrf)
        with open(os.path.join(sub, "r.txt"), "w", encoding="utf-8") as fh:
            fh.write("conflict")
        with opener.open(base + "/trash", timeout=5) as resp:
            item = json.loads(resp.read().decode("utf-8"))["items"][0]
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [item["id"]]}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 409)


    def test_trash_retention_purge(self):
        root = os.path.join(self._tmp.name, "retention")
        os.makedirs(root)
        trash = os.path.join(root, ".trash")
        old = os.path.join(trash, "old-batch")
        new = os.path.join(trash, "new-batch")
        os.makedirs(old)
        os.makedirs(new)
        with open(os.path.join(old, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        os.utime(old, (time.time() - 40 * 86400,) * 2)
        self.assertEqual(ds._trash_purge_expired([root], 30), 1)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        self.assertEqual(ds._trash_purge_expired([root], 0), 0)


    def test_trash_retention_skips_read_only_root(self):
        """保留期清理不得删除只读根的 .trash。"""
        root = os.path.join(self._tmp.name, "retention-ro")
        batch = os.path.join(root, ".trash", "old-batch")
        os.makedirs(batch)
        with open(os.path.join(batch, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        os.utime(batch, (time.time() - 40 * 86400,) * 2)
        roots = [{"path": root, "read_only": True}]
        self.assertEqual(ds._trash_purge_expired(roots, 30, None), 0)
        self.assertTrue(os.path.isdir(batch))
        self.assertEqual(ds._trash_purge_expired(
            [{"path": root, "read_only": False}], 30, None), 1)
        self.assertFalse(os.path.exists(batch))


    def test_trash_config_default_and_validation(self):
        self.assertEqual(ds._config_trash({})["retention_days"], 0)
        # 服务对象的回退默认必须与配置默认一致。缺陷态是 30——未显式传 config
        # 的构造路径会静默启用 30 天硬删，与 “默认关闭”相反。
        roots = ds._validate_allow_roots([self.root1])
        service = ds._ServiceServer(roots, "127.0.0.1", 0, self.data, {})
        self.assertEqual(service.trash, {"retention_days": 0})
        self.assertEqual(service.trash, ds._config_trash({}))
        self.assertEqual(ds._config_trash({"trash": {"retention_days": 7}}),
                         {"retention_days": 7})
        self.assertEqual(ds._config_trash({"trash": {"retention_days": 365}}),
                         {"retention_days": 365})
        for bad in (-1, "x", 366, 4000):
            with self.assertRaises(ValueError):
                ds._config_trash({"trash": {"retention_days": bad}})


    def test_trash_retention_api(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 30)
        self.assertEqual(body["src"], "ui")                # UI 写入即 ui 来源
        with open(os.path.join(self.data, "settings.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["trash_retention_days"], 30)
        status, body = self._api(opener, base, "/trash/retention", {"days": 365}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 365)
        status, _body = self._api(opener, base, "/trash/retention", {"days": 366}, csrf)
        self.assertEqual(status, 400)
        status, body = self._api(opener, base, "/trash/retention", {"days": 0}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 0)
        # reset 删除 UI 覆盖，回落到默认 0（本实例无 config.trash）
        status, body = self._api(opener, base, "/trash/retention", {"reset": True}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (0, "default"))
        with open(os.path.join(self.data, "settings.json"), encoding="utf-8") as fh:
            self.assertNotIn("trash_retention_days", json.load(fh))


    def test_trash_retention_source_and_reset_to_config(self):
        """来源 ui/config/default；reset 只删 retention 键、回 config。"""
        cfg = os.path.join(self._tmp.name, "peekserver.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "trash": {"retention_days": 7}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=7", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='config'", page)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        # settings.json 里另存 filter_sets 哨兵：写/删 retention 都不得丢其它键
        settings_path = os.path.join(self.data, "settings.json")
        sentinel = [{"id": "s1", "name": "rom", "exts": [".gba"]}]
        with open(settings_path, "w", encoding="utf-8") as fh:
            json.dump({"filter_sets": sentinel, "filter_set_seq": 2}, fh)
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (30, "ui"))
        with open(settings_path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual(stored["trash_retention_days"], 30)
        self.assertEqual(stored["filter_sets"], sentinel)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=30", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='ui'", page)
        status, body = self._api(opener, base, "/trash/retention", {"reset": True}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (7, "config"))
        with open(settings_path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertNotIn("trash_retention_days", stored)
        self.assertEqual(stored["filter_sets"], sentinel)
        self.assertEqual(stored["filter_set_seq"], 2)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=7", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='config'", page)


    def test_trash_retention_save_failure_returns_500(self):
        """settings 落盘失败回 500（目录占位让 os.replace 失败），内存值不变。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        os.makedirs(os.path.join(self.data, "settings.json"))
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 500, body)
        self.assertIn("设置未保存", body.get("error", ""))
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=0", page)


    def test_trash_count_cache(self):
        """计数缓存命中/增量/失效/TTL；计数与完整扫描一致。"""
        root = os.path.realpath(tempfile.mkdtemp(prefix="bl7cnt-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        for b in range(2):
            batch = os.path.join(root, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(2):
                rel = "d%d/f%d.txt" % (b, j)
                os.makedirs(os.path.dirname(os.path.join(batch, rel)), exist_ok=True)
                open(os.path.join(batch, rel), "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        st = {"roots_real": [root], "root_names": {root: "r"}}
        self.assertEqual(ds._trash_count_uncached(st), 4)
        self.assertEqual(len(ds._trash_scan(st)[0]), 4)
        with mock.patch.object(ds, "_trash_count_uncached",
                               wraps=ds._trash_count_uncached) as count_fn:
            self.assertEqual(ds._trash_count(st), 4)
            self.assertEqual(ds._trash_count(st), 4)
            self.assertEqual(count_fn.call_count, 1)          # 缓存命中
            ds._trash_count_adjust(st, -1)
            self.assertEqual(ds._trash_count(st), 3)          # 增量
            self.assertEqual(count_fn.call_count, 1)
            ds._trash_count_invalidate(st)
            self.assertEqual(ds._trash_count(st), 4)          # 失效后重算
            self.assertEqual(count_fn.call_count, 2)
            st["trash_count_cache"]["at"] -= ds._TRASH_COUNT_TTL + 1
            self.assertEqual(ds._trash_count(st), 4)          # TTL 过期
            self.assertEqual(count_fn.call_count, 3)


    def test_trash_list_limit_and_loaded_total(self):
        """>500 条时只扫/回 500 条，count/total 仍准确；删除/恢复/清空增量正确。"""
        for b in range(2):
            batch = os.path.join(self.root1, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(300):
                rel = "d%02d/f%03d.txt" % (j % 10, j)
                path = os.path.join(batch, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        with open(os.path.join(self.root1, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write("note")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_COUNT=600", page)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(status, 200, trash)
        self.assertEqual(len(trash["items"]), 500)
        self.assertEqual(trash["loaded"], 500)
        self.assertEqual(trash["count"], 600)
        self.assertEqual(trash["total"], 600)

        key = self._files(page)["note.txt"]["k"]
        status, res = self._json_call(opener, base, "/fs/delete",
                                      {"files": [key]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["trash_count"], 601)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 601)

        status, res = self._json_call(opener, base, "/trash/restore",
                                      {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["done"], 1)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 600)

        status, res = self._json_call(opener, base, "/trash/empty", {}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["trash_count"], 0)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 0)
        self.assertEqual(trash["items"], [])


    def test_trash_pagination_and_search(self):
        """offset/limit/q 服务端分页与搜索；count=匹配数、total=全量。"""
        for b in range(2):
            batch = os.path.join(self.root1, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(300):
                rel = "d%02d/f%03d.txt" % (j % 10, j)
                path = os.path.join(batch, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)

        status, p1 = self._json_call(
            opener, base, "/trash?offset=0&limit=100", None, method="GET")
        self.assertEqual(status, 200, p1)
        self.assertEqual(len(p1["items"]), 100)
        self.assertEqual(p1["count"], 600)
        self.assertEqual(p1["total"], 600)
        self.assertEqual(p1["loaded"], 100)
        self.assertEqual(p1["offset"], 0)
        self.assertEqual(p1["limit"], 100)

        status, p2 = self._json_call(
            opener, base, "/trash?offset=100&limit=100", None, method="GET")
        self.assertEqual(status, 200, p2)
        self.assertEqual(len(p2["items"]), 100)
        self.assertNotEqual(p1["items"][0]["id"], p2["items"][0]["id"])

        status, found = self._json_call(
            opener, base, "/trash?offset=0&limit=100&q=f000", None, method="GET")
        self.assertEqual(status, 200, found)
        self.assertEqual(found["count"], 2)          # 两个批次各一个 f000
        self.assertEqual(found["total"], 600)
        self.assertTrue(all(it["name"] == "f000.txt" for it in found["items"]))

        status, upper = self._json_call(
            opener, base, "/trash?q=F000&limit=10", None, method="GET")
        self.assertEqual(upper["count"], 2)          # 大小写不敏感
        status, none = self._json_call(
            opener, base, "/trash?q=zzz-nope", None, method="GET")
        self.assertEqual(none["count"], 0)
        self.assertEqual(none["items"], [])

        status, capped = self._json_call(
            opener, base, "/trash?offset=0&limit=999", None, method="GET")
        self.assertEqual(status, 200, capped)
        self.assertEqual(capped["limit"], 500)       # 上限 500
        self.assertEqual(len(capped["items"]), 500)
        status, beyond = self._json_call(
            opener, base, "/trash?offset=9999&limit=100", None, method="GET")
        self.assertEqual(beyond["items"], [])


    def test_trash_page_contract(self):
        """页面包含搜索/分页/每页选择与空搜索结果文案。"""
        tpl = ds._INDEX_TEMPLATE
        for needle in ("/trash?offset=", "TRASH_MATCHED", "search trash…",
                       "function loadTrash", 'el("button","sz",state.pageSize+"/page")',
                       "startPageCmd(", "data-go",
                       "matches /", "no matching items in trash"):
            self.assertTrue(needle in tpl, needle)
        self.assertIn('state.filters.q=""', tpl)
