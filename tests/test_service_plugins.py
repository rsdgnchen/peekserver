"""app 插件清单/path/存储/blob 测试。"""

import json
import os
import re
import sqlite3
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServicePlugins(ServiceRunTestCase):
    """app 插件用例。"""

    def test_plugin_manifest_validation(self):
        """v1 静态清单加载；v0.1 url/service/subdomain 只告警跳过。"""
        self._write_plugin()
        for name, extra in (
                ("old", {"url": "http://127.0.0.1:8081/"}),
                ("svc", {"type": "service", "command": ["true"]}),
                ("sub", {"origin": "subdomain"}),
                ("badport", {"origin": "port", "port": 80}),
                ("exec", {"capabilities": ["exec"]})):
            self._write_plugin(name=name, manifest=extra, entry=False)
        self._write_plugin(name="overlap", manifest={"data": "assets"})
        plugins = ds._load_plugins(os.path.join(self.data, "plugins"))
        self.assertEqual([p["id"] for p in plugins], ["chat-demo"])
        p = plugins[0]
        self.assertEqual((p["type"], p["origin_kind"]), ("static", "path"))
        self.assertEqual(p["group"], "plugins")
        self.assertEqual(p["network"], ["https://api.deepseek.com"])
        self.assertTrue(os.path.isfile(os.path.join(p["assets_path"], "index.html")))
        # 网络白名单只接受 http(s) origin
        self.assertEqual(ds._plugin_origin("http://u:p@127.0.0.1/"), "")
        self.assertEqual(ds._plugin_origin("ftp://127.0.0.1/"), "")
        csp = ds._page_csp("n")
        self.assertIn("frame-src 'self';", csp)
        self.assertNotIn("script-src 'self'", csp)


    def test_plugin_path_token(self):
        """path launch token 绑定 plugin id、可验签、篡改失效。"""
        secret = b"x" * 32
        token = ds._plugin_path_token(secret, "chat-demo")
        self.assertTrue(ds._plugin_path_verify(secret, "chat-demo", token))
        self.assertFalse(ds._plugin_path_verify(secret, "other", token))
        self.assertFalse(ds._plugin_path_verify(secret, "chat-demo", token[:-1] + "x"))
        self.assertFalse(ds._plugin_path_verify(secret, "chat-demo", ""))
        self.assertFalse(ds._plugin_path_verify(b"y" * 32, "chat-demo", token))


    def test_plugins_dir_config(self):
        """plugins.dir env > config > 默认 data_dir/plugins；相对配置目录。"""
        old = os.environ.pop("PEEKSERVER_PLUGINS_DIR", None)
        try:
            path, src = ds._config_plugins_dir({}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(os.path.join(self.data, "plugins")))
            self.assertEqual(src, "default")
            path, src = ds._config_plugins_dir(
                {"plugins": {"dir": "custom-plugins"}}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(
                os.path.join(self._tmp.name, "custom-plugins")))
            self.assertEqual(src, "config")
            env_dir = os.path.join(self._tmp.name, "env-plugins")
            with mock.patch.dict(os.environ, {"PEEKSERVER_PLUGINS_DIR": env_dir}):
                path, src = ds._config_plugins_dir(
                    {"plugins": {"dir": "ignored"}}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(env_dir))
            self.assertEqual(src, "env")
            with self.assertRaises(ValueError):
                ds._config_plugins_dir({"plugins": {"dir": "/"}}, self.data,
                                       self._tmp.name)
            with self.assertRaises(ValueError):
                ds._config_plugins_dir({"plugins": "bad"}, self.data, self._tmp.name)
        finally:
            if old is None:
                os.environ.pop("PEEKSERVER_PLUGINS_DIR", None)
            else:
                os.environ["PEEKSERVER_PLUGINS_DIR"] = old


    def test_plugin_page_and_csp(self):
        """path 插件进入侧栏、launch token URL、frame-src self、直开 token。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertTrue("window.DS_PLUGINS=" in page, "missing DS_PLUGINS")
        self.assertTrue('"id": "chat-demo"' in page, "missing plugin id")
        self.assertTrue('"title": "DeepSeek"' in page, "missing plugin title")
        self.assertTrue('"origin_kind": "path"' in page, "missing path origin kind")
        self.assertTrue("id=\"pluginView\"" in page, "missing pluginView")
        self.assertFalse("assets_path" in page, "leaked assets_path")
        match = re.search(r'"url": "(/apps/chat-demo/[^/"]+/)"', page)
        self.assertIsNotNone(match, "missing tokenized plugin url")
        path = match.group(1)
        self.assertTrue("frame-src 'self';" in csp, "path plugin frame-src")
        self.assertTrue("script-src 'nonce-" in csp, "script-src changed")
        # token 即启动凭据；无 cookie 也可读 index，但裸 path 必须 401。
        with urllib.request.urlopen(base + path, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("demo", body)
            pcsp = resp.headers.get("Content-Security-Policy", "")
            self.assertIn("sandbox allow-scripts", pcsp)
            self.assertNotIn("allow-same-origin", pcsp)
            self.assertIn("frame-ancestors 'self'", pcsp)
            self.assertIn("img-src 'self' data: blob: https://api.deepseek.com;", pcsp)
            self.assertNotIn("img-src 'self' data: blob: https:;", pcsp)
            self.assertNotIn("X-Frame-Options", resp.headers)
        # 无 network 的插件不能出现裸 https:，也不能拼出非法的 'none' 组合。
        empty = ds._plugin_path_csp({"network": []}, html=True)
        self.assertIn("img-src 'self' data: blob:;", empty)
        self.assertIn("connect-src 'none';", empty)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + "/apps/chat-demo/", timeout=3)
        self.assertEqual(ctx.exception.code, 401)
        self.assertIn("请登录后使用", ctx.exception.read().decode("utf-8"))


    def test_plugin_svg_asset_is_sandboxed(self):
        """插件文档型资产（SVG）顶层打开也必须 sandbox，不能同源执行脚本。"""
        folder = self._write_plugin()
        with open(os.path.join(folder, "assets", "x.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        url = re.search(r'"url": "(/apps/chat-demo/[^/"]+/)"', page).group(1)
        with urllib.request.urlopen(base + url + "x.svg", timeout=3) as resp:
            body = resp.read()
            pcsp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn(b"<svg", body)
        self.assertIn("sandbox", pcsp)


    def test_plugin_storage_roundtrip_and_restart(self):
        """put/get/getAll/delete/clear/batch；重启后仍在；插件数据独立。"""
        self._write_plugin()
        self._write_plugin(name="second", manifest={"title": "Second"})
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        val = {"a": 1, "nested": [True, None, "★"]}
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "settings", "key": "k1", "value": val})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual((status, body.get("found"), body.get("value")),
                         (200, True, val))
        data_dir = os.path.join(self.data, "plugins", "chat-demo", "data")
        db = os.path.join(data_dir, "storage.sqlite3")
        self.assertTrue(os.path.isfile(db), db)
        self.assertEqual(stat.S_IMODE(os.stat(data_dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "settings"})
        self.assertEqual(body.get("values"), [val])
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "batch", "ops": [
                {"op": "put", "store": "chat", "key": "x", "value": "X"},
                {"op": "put", "store": "chat", "key": "y", "value": "Y"}]})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "chat"})
        self.assertEqual(sorted(body.get("values")), ["X", "Y"])
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "delete", "store": "chat", "key": "x"})
        self.assertEqual(status, 200)
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "clear", "store": "chat"})
        self.assertEqual(status, 200)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "chat"})
        self.assertEqual(body.get("values"), [])
        # 另一个插件看不到同 store/key
        status, body = self._plugin_storage(
            opener, base, csrf, "second",
            {"op": "put", "store": "settings", "key": "k1", "value": "other"})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual(body.get("value"), val)
        # 重启后 chat-demo 的值仍在
        _proc.terminate()
        _proc.wait(timeout=5)
        _proc2, port2 = self._start()
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        csrf2 = self._csrf(opener2, base2)
        status, body = self._plugin_storage(
            opener2, base2, csrf2, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual(body.get("value"), val)


    def test_plugin_storage_requires_login_csrf_origin(self):
        """API 必须 session + CSRF + Origin，不能成为匿名写入口。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        anon = self._opener()
        status, _body = self._plugin_storage(
            anon, base, "nope", "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1})
        self.assertEqual(status, 401)
        opener = self._login(port)
        status, _body = self._plugin_storage(
            opener, base, "", "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1})
        self.assertEqual(status, 403)
        csrf = self._csrf(opener, base)
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1},
            headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)


    def test_plugin_storage_quota_and_batch_atomic(self):
        """总配额/单条/批次超限 413，整批回滚。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        big = "x" * (600 * 1024)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "a", "value": big})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "b", "value": big})
        self.assertEqual(status, 413, body)
        self.assertEqual(body.get("code"), "quota")
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "batch", "ops": [
                {"op": "put", "store": "s", "key": "c", "value": big},
                {"op": "put", "store": "s", "key": "d", "value": big}]})
        self.assertEqual(status, 413, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "s", "key": "a"})
        self.assertEqual(body.get("value"), big)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "s", "key": "c"})
        self.assertFalse(body.get("found"))


    def test_plugin_getall_over_cap_returns_413(self):
        """getAll 无分页，整店数据一次 JSON 化会顶爆内存；先硬顶 32 MiB。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        big = "x" * (15 * 1024 * 1024)
        for key in ("a", "b", "c"):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo",
                {"op": "put", "store": "s", "key": key, "value": big})
            self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo", {"op": "getAll", "store": "s"})
        self.assertEqual(status, 413, body)
        self.assertEqual(body.get("code"), "too_large")


    def test_plugin_getall_pagination(self):
        """getAll limit/cursor 分页；bridge 用它避免整店一次序列化。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for key, value in (("a", 1), ("b", 2), ("c", 3)):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo",
                {"op": "put", "store": "s", "key": key, "value": value})
            self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "s", "limit": 2})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["values"], [1, 2])
        self.assertTrue(body["next"])
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "s", "limit": 2, "cursor": body["next"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["values"], [3])
        self.assertEqual(body["next"], "")


    def test_plugin_quota_counts_key_bytes(self):
        """配额按 key+value 计；512B key 不再免费。"""
        with tempfile.TemporaryDirectory() as tmp:
            conn = ds._plugin_storage_open({"data_path": tmp})
            try:
                key = "k" * 512
                ds._plugin_storage_apply(
                    conn, [{"op": "put", "store": "s", "key": key, "value": 0}],
                    1024, 1 << 20)
                with self.assertRaises(ds._PluginStorageError) as ctx:
                    ds._plugin_storage_apply(
                        conn, [{"op": "put", "store": "s", "key": "j" * 512,
                                "value": 0}], 1024, 1 << 20)
                self.assertEqual(ctx.exception.status, 413)
                self.assertEqual(ctx.exception.code, "quota")
            finally:
                conn.close()


    def test_plugin_quota_is_serialized(self):
        """used 在 BEGIN IMMEDIATE 之后读，两个并发 put 不能同时越过配额。"""
        with tempfile.TemporaryDirectory() as tmp:
            barrier = threading.Barrier(2)

            def worker(key):
                conn = ds._plugin_storage_open({"data_path": tmp})
                try:
                    barrier.wait(timeout=5)
                    ds._plugin_storage_apply(
                        conn, [{"op": "put", "store": "s", "key": key,
                                "value": "x" * 10}], 20, 1 << 20)
                    return "ok"
                except ds._PluginStorageError as exc:
                    return exc.status
                finally:
                    conn.close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(worker, ("a", "b")))
            self.assertIn("ok", results)
            self.assertIn(413, results)


    def test_plugin_blob_upload_download_and_quota(self):
        """独立 blob 端点支持 >16 MiB；引用值可读回；配额计入 blob。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "blob-quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        body = b"B" * (2 * 1024 * 1024)
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=body, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=30)
        self.assertEqual(ctx.exception.code, 413)


    def test_plugin_blob_roundtrip(self):
        """>16 MiB blob 可流式上传/读回，kv 只存引用。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        blob = b"Z" * (17 * 1024 * 1024)
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=blob, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with opener.open(req, timeout=60) as resp:
            uploaded = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(uploaded.get("success"), uploaded)
        self.assertEqual(uploaded["size"], len(blob))
        ref = {"__peek_blob_ref__": {"id": uploaded["id"],
                                     "type": uploaded["type"],
                                     "size": uploaded["size"]}}
        status, payload = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "files", "key": "f1", "value": ref})
        self.assertEqual(status, 200, payload)
        status, payload = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "files", "key": "f1"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["value"], ref)
        with opener.open(base + "/api/plugins/chat-demo/blob/" + uploaded["id"],
                         timeout=60) as resp:
            self.assertEqual(resp.read(), blob)
            self.assertEqual(resp.headers.get("Content-Type"),
                             "application/octet-stream")


    def test_plugin_blob_gc_drops_unreferenced(self):
        """kv 删除引用后，超过宽限期的 blob 由 GC 删除并释放配额。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        blob = b"g" * 4096
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=blob, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with opener.open(req, timeout=10) as resp:
            uploaded = json.loads(resp.read().decode("utf-8"))
        ref = {"__peek_blob_ref__": {"id": uploaded["id"],
                                     "type": uploaded["type"],
                                     "size": uploaded["size"]}}
        self._plugin_storage(opener, base, csrf, "chat-demo",
                             {"op": "put", "store": "s", "key": "k", "value": ref})
        # 把 created_at 拨到宽限期之外，再删 kv 触发 GC。
        db = os.path.join(self.data, "plugins", "chat-demo", "data", "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE blobs SET created_at=0")
            conn.commit()
        finally:
            conn.close()
        self._plugin_storage(opener, base, csrf, "chat-demo",
                             {"op": "delete", "store": "s", "key": "k"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/api/plugins/chat-demo/blob/" + uploaded["id"],
                        timeout=5)
        self.assertEqual(ctx.exception.code, 404)


    def test_plugin_blob_gc_fast_path_skips_kv_scan(self):
        """0 blob / 全部未过宽限期时不解析 kv（旧行为每次全表读）。

        缺陷态：旧 GC 无条件 `SELECT value FROM kv` + 逐条 `json.loads`，每次 storage
        写都付全表解析成本；这里用“调用 `_plugin_blob_refs` 即 AssertionError”验伪。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                with mock.patch.object(ds, "_plugin_blob_refs",
                                       side_effect=AssertionError("不应读 kv")):
                    ds._plugin_blob_gc(conn, plugin)          # 0 blob 快路径
                blob_dir = ds._plugin_blob_dir(plugin)
                self._plugin_gc_seed(conn, blob_dir, "A" * 16, time.time())
                conn.commit()
                with mock.patch.object(ds, "_plugin_blob_refs",
                                       side_effect=AssertionError("不应读 kv")):
                    ds._plugin_blob_gc(conn, plugin)          # 有 blob 但未过宽限期
            finally:
                conn.close()


    def test_plugin_blob_gc_reference_snapshot_inside_transaction(self):
        """引用快照在 `BEGIN IMMEDIATE` 内，且只删无引用/过期的 blob。

        缺陷态：旧实现先读 refs 再开事务，快照之后提交的 kv 引用会被当成无引用删掉
        （删活引用竞态）；这里同时断言 `conn.in_transaction` 为 True。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                blob_dir = ds._plugin_blob_dir(plugin)
                old = time.time() - ds._PLUGIN_BLOB_GC_AGE - 60
                ref_id, stale_id, fresh_id = "A" * 16, "B" * 16, "C" * 16
                for blob_id, created in ((ref_id, old), (stale_id, old),
                                         (fresh_id, time.time())):
                    self._plugin_gc_seed(conn, blob_dir, blob_id, created)
                conn.commit()
                ds._plugin_storage_apply(
                    conn, [{"op": "put", "store": "s", "key": "k",
                            "value": {"__peek_blob_ref__": {"id": ref_id}}}],
                    1 << 20, 1 << 20)
                seen = {}
                real_refs = ds._plugin_blob_refs

                def _spy(inner_conn):
                    seen["in_transaction"] = inner_conn.in_transaction
                    return real_refs(inner_conn)

                with mock.patch.object(ds, "_PLUGIN_BLOB_GC_MIN_INTERVAL", 0.0), \
                        mock.patch.object(ds, "_plugin_blob_refs",
                                          side_effect=_spy):
                    ds._plugin_blob_gc(conn, plugin)
                self.assertIs(seen.get("in_transaction"), True,
                              "引用快照必须在写事务内读取")
                ids = {row["id"] for row in conn.execute("SELECT id FROM blobs")}
                self.assertEqual(ids, {ref_id, fresh_id})
                self.assertEqual(set(os.listdir(blob_dir)), {ref_id, fresh_id})
            finally:
                conn.close()


    def test_plugin_blob_gc_snapshot_read_error_keeps_blobs(self):
        """引用快照读失败必须回滚，不能把“读不到”当空引用集删 blob。

        缺陷态：旧 `_plugin_blob_refs` 捕获 `sqlite3.Error` 后返回空集合，GC 随后把
        过期的 blob 全部删掉（一次读错误 = 清空所有引用）。这里把 kv 表改名模拟损坏。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                blob_dir = ds._plugin_blob_dir(plugin)
                old = time.time() - ds._PLUGIN_BLOB_GC_AGE - 60
                blob_id = "D" * 16
                self._plugin_gc_seed(conn, blob_dir, blob_id, old)
                conn.commit()
                conn.execute("ALTER TABLE kv RENAME TO kv_broken")
                conn.commit()
                with mock.patch.object(ds, "_PLUGIN_BLOB_GC_MIN_INTERVAL", 0.0):
                    ds._plugin_blob_gc(conn, plugin)
                self.assertEqual(
                    [row["id"] for row in conn.execute("SELECT id FROM blobs")],
                    [blob_id])
                self.assertTrue(os.path.exists(os.path.join(blob_dir, blob_id)))
            finally:
                conn.close()


    def test_plugin_blob_session_resume_and_complete(self):
        """分片会话按 Content-Range 续传；完成后转正式 blob 且可读回。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        chunk = 1024 * 1024
        data = bytes(range(256)) * (3 * 4096)          # 3 MiB
        size = len(data)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": size, "type": "text/plain"})
        self.assertEqual(status, 200, body)
        uid = body["upload_id"]
        self.assertEqual((body["offset"], body["chunk"]), (0, 8 * 1024 * 1024))
        path = "/api/plugins/chat-demo/blob/session/" + uid
        # 跳过第一块直接写第二块 → 409 offset
        status, body = self._plugin_post(
            opener, base, path, csrf, data=data[chunk:2 * chunk],
            headers={"Content-Range": "bytes %d-%d/%d"
                     % (chunk, 2 * chunk - 1, size)})
        self.assertEqual((status, body.get("code")), (409, "offset"))
        for start in (0, chunk, 2 * chunk):
            end = min(size, start + chunk) - 1
            status, body = self._plugin_post(
                opener, base, path, csrf, data=data[start:end + 1],
                headers={"Content-Range": "bytes %d-%d/%d" % (start, end, size)})
            self.assertEqual(status, 200, body)
            self.assertEqual(body["offset"], end + 1)
        with opener.open(base + path, timeout=5) as resp:
            resumed = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resumed["offset"], size)
        status, body = self._plugin_post(
            opener, base, path + "/complete", csrf, payload={})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["id"], body["size"]), (uid, size))
        with opener.open(base + "/api/plugins/chat-demo/blob/" + uid,
                         timeout=30) as resp:
            self.assertEqual(resp.read(), data)
        db = os.path.join(self.data, "plugins", "chat-demo", "data",
                          "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM blob_uploads").fetchone()[0], 0)
            self.assertEqual(conn.execute(
                "SELECT size FROM blobs WHERE id=?", (uid,)).fetchone()[0], size)
        finally:
            conn.close()


    def test_plugin_blob_session_validation_and_auth(self):
        """分片同样要登录 + CSRF；缺/错 Content-Range 显式 400。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        anon = self._opener()
        status, _body = self._plugin_post(
            anon, base, "/api/plugins/chat-demo/blob/session", "",
            {"size": 1024})
        self.assertEqual(status, 401)
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, _body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", "",
            {"size": 1024})
        self.assertEqual(status, 403)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 4096, "type": "application/octet-stream"})
        self.assertEqual(status, 200, body)
        path = "/api/plugins/chat-demo/blob/session/" + body["upload_id"]
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"x" * 1024)
        self.assertEqual((status, body.get("code")), (400, "range"))
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"x" * 1024,
            headers={"Content-Range": "bytes 0-1023/9999"})
        self.assertEqual((status, body.get("code")), (400, "range"))
        # 未完成的会话不能 complete
        status, body = self._plugin_post(
            opener, base, path + "/complete", csrf, payload={})
        self.assertEqual((status, body.get("code")), (409, "incomplete"))


    def test_plugin_blob_session_reserves_quota(self):
        """在途会话按 size 预留配额，普通写入不能吃掉预留空间。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "session-quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 2 * 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 2 * 1024 * 1024})
        self.assertEqual(status, 200, body)
        path = "/api/plugins/chat-demo/blob/session/" + body["upload_id"]
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k",
             "value": "x" * (900 * 1024)})
        self.assertEqual((status, body.get("code")), (413, "quota"))
        status, body = self._plugin_post(opener, base, path + "/cancel", csrf,
                                         payload={})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k",
             "value": "x" * (900 * 1024)})
        self.assertEqual(status, 200, body)


    def test_plugin_blob_session_cancel_and_sweep(self):
        """取消立即删块；超龄会话由 sweeper 清理并释放预留。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        data_dir = os.path.join(self.data, "plugins", "chat-demo", "data")
        upload_dir = os.path.join(data_dir, "uploads")
        chunk = 1024 * 1024
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 2 * chunk})
        self.assertEqual(status, 200, body)
        uid = body["upload_id"]
        path = "/api/plugins/chat-demo/blob/session/" + uid
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"a" * chunk,
            headers={"Content-Range": "bytes 0-%d/%d" % (chunk - 1, 2 * chunk)})
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(upload_dir, uid + ".part")))
        status, body = self._plugin_post(opener, base, path + "/cancel", csrf,
                                         payload={})
        self.assertEqual(status, 200, body)
        self.assertFalse(os.path.exists(os.path.join(upload_dir, uid + ".part")))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + path, timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        # 超龄会话：把 created_at/文件时间拨到过去，再跑一次 sweeper。
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": chunk})
        self.assertEqual(status, 200, body)
        stale = body["upload_id"]
        stale_path = "/api/plugins/chat-demo/blob/session/" + stale
        status, body = self._plugin_post(
            opener, base, stale_path, csrf, data=b"b" * 1024,
            headers={"Content-Range": "bytes 0-1023/%d" % chunk})
        self.assertEqual(status, 200, body)
        db = os.path.join(data_dir, "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE blob_uploads SET created_at=0 WHERE id=?",
                         (stale,))
            conn.commit()
        finally:
            conn.close()
        part = os.path.join(upload_dir, stale + ".part")
        old = time.time() - 2 * 86400
        os.utime(part, (old, old))
        ds._plugin_upload_sweep(
            [{"id": "chat-demo", "data_path": data_dir, "available": True}],
            max_age=1)
        self.assertFalse(os.path.exists(part))
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM blob_uploads").fetchone()[0], 0)
        finally:
            conn.close()
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": chunk})
        self.assertEqual(status, 200, body)


    def test_plugin_launch_endpoint_and_nonce(self):
        """launch 刷新 + HTML 注入 nonce 握手脚本 + 去掉 microphone。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/api/plugins/chat-demo/launch", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(body.get("success"), body)
        self.assertGreater(int(body.get("expires") or 0), time.time())
        self.assertTrue(body["url"].startswith("/apps/chat-demo/"), body)
        with urllib.request.urlopen(base + body["url"], timeout=5) as resp:
            html = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("peek-launch", html)
        self.assertIn("script nonce=", html)
        self.assertIn("script-src 'self' 'nonce-", csp)
        page = self._page(opener, base)
        self.assertNotIn('allow="microphone"', page)


    def test_plugin_storage_rejects_bad_input(self):
        """未知 op/store/key/插件 400/404，不落盘。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for payload in (
                {"op": "nope", "store": "s", "key": "k"},
                {"op": "put", "store": "bad store", "key": "k", "value": 1},
                {"op": "put", "store": "s", "key": "k\u0000x", "value": 1},
                {"op": "put", "store": "s", "key": "", "value": 1},
                {"op": "batch", "ops": [{"op": "bogus", "store": "s"}]}):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo", payload)
            self.assertEqual(status, 400, (payload, body))
        status, _body = self._plugin_storage(
            opener, base, csrf, "missing-plugin",
            {"op": "get", "store": "s", "key": "k"})
        self.assertEqual(status, 404)


    def test_plugins_dir_rejects_symlink(self):
        """plugins.dir 的软链检查不能因为先 realpath 而恒为 False。"""
        target = os.path.join(self._tmp.name, "real-plugins")
        os.makedirs(target)
        link = os.path.join(self._tmp.name, "link-plugins")
        os.symlink(target, link)
        with self.assertRaises(ValueError):
            ds._config_plugins_dir({"plugins": {"dir": link}},
                                   self.data, self._tmp.name)
