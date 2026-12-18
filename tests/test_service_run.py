"""服务启动/配置/健康/锁/端口/索引刷新/HTTP 边界测试。"""

import http.client
import http.cookiejar
import http.server
import io
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _png_bytes,
)


class TestServiceConfig(unittest.TestCase):
    """config path/init/show/validate 与“仅靠配置文件启动”。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "files")
        os.makedirs(self.root)
        self.config_home = os.path.join(self._tmp.name, "config")
        self.data_home = os.path.join(self._tmp.name, "share")
        self._env = mock.patch.dict(os.environ, {
            "XDG_CONFIG_HOME": self.config_home,
            "XDG_DATA_HOME": self.data_home,
            "PEEKSERVER_CONFIG": "",
            "PEEKSERVER_DATA_DIR": "",
            "PEEKSERVER_HOST": "",
            "PEEKSERVER_PORT": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)

    def _cli(self, *args, env=None):
        return subprocess.run([sys.executable, "peekserver.py"] + list(args),
                              capture_output=True, text=True,
                              env=env, cwd=os.getcwd())

    def _path(self):
        return os.path.join(self.config_home, "peekserver", "config.json")

    def _write(self, data):
        path = self._path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_config_path_default_and_override(self):
        r = self._cli("config", "path")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), os.path.realpath(self._path()))
        other = os.path.join(self._tmp.name, "other.json")
        r = self._cli("config", "path", "--config", other)
        self.assertEqual(r.stdout.strip(), os.path.realpath(other))

    @unittest.skipUnless(os.name == "posix", "0600/0700 权限断言需 POSIX")
    def test_config_init_writes_template_and_refuses_overwrite(self):
        r = self._cli("config", "init", "--allow", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = self._path()
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["server"], {"name": "", "host": "127.0.0.1",
                                          "port": 8080, "trusted_proxies": []})
        self.assertEqual(data["auth"]["lockout_steps"], [900, 3600, 86400])
        self.assertEqual(data["roots"], [{"path": os.path.realpath(self.root),
                                          "name": "files", "read_only": False}])
        self.assertEqual(data["auth"]["cookie_secure"], "auto")
        self.assertEqual(data["upload"]["max_bytes"], 10 * 1024 ** 3)
        self.assertEqual(data["trash"]["retention_days"], 0)
        r = self._cli("config", "init", "--allow", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("已存在", r.stderr)
        r = self._cli("config", "init", "--allow", self.root, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_config_init_without_roots_prints_hint(self):
        r = self._cli("config", "init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("roots 为空", r.stdout)
        with open(self._path(), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["roots"], [])

    def test_config_validate_warns_unknown_and_fails_invalid(self):
        self._cli("config", "init", "--allow", self.root)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[OK]", r.stdout)
        with open(self._path(), encoding="utf-8") as fh:
            data = json.load(fh)
        data["trash"]["retention_day"] = 7
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 0)
        self.assertIn("未知键", r.stderr)
        self.assertIn("trash.retention_day", r.stderr)
        data["upload"]["max_bytes"] = 0
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("max_bytes", r.stderr)
        missing = os.path.join(self._tmp.name, "missing.json")
        r = self._cli("config", "validate", "--config", missing)
        self.assertEqual(r.returncode, 1)
        self.assertIn("不存在", r.stderr)
        data["upload"]["max_bytes"] = 10 * 1024 ** 3
        data["server"]["name"] = "x" * 41
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("server.name", r.stderr)
        data["server"]["name"] = "ok"
        data["server"]["trusted_proxies"] = ["nope"]
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("trusted_proxies", r.stderr)

    def test_config_show_reports_sources_and_settings_override(self):
        self._write({
            "server": {"name": "home", "host": "127.0.0.1", "port": 9090},
            "roots": [{"path": self.root, "name": "files"}],
            "auth": {"username": "admin", "session_hours": 6},
            "upload": {"max_bytes": 1234},
            "trash": {"retention_days": 7},
        })
        settings_dir = os.path.join(self.data_home, "peekserver")
        os.makedirs(settings_dir)
        with open(os.path.join(settings_dir, "settings.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"trash_retention_days": 30}, fh)
        r = self._cli("config", "show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["server"], {"name": "home", "host": "127.0.0.1",
                                             "port": 9090, "trusted_proxies": []})
        self.assertEqual(payload["sources"]["server.name"], "config")
        self.assertEqual(payload["sources"]["server.port"], "config")
        self.assertEqual(payload["trash"], {"retention_days": 30})
        self.assertEqual(payload["sources"]["trash"], "ui")   # 原 settings
        self.assertEqual(payload["roots"][0]["path"], os.path.realpath(self.root))
        env = dict(os.environ, PEEKSERVER_PORT="9999")
        r = self._cli("config", "show", "--json", env=env)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["server"]["port"], 9999)
        self.assertEqual(payload["sources"]["server.port"], "env")
        os.unlink(self._path())
        r = self._cli("config", "show", "--json")
        payload = json.loads(r.stdout)
        self.assertEqual(payload["sources"]["server.host"], "default")
        self.assertEqual(payload["sources"]["roots"], "none")
        self.assertTrue(any("不存在" in w for w in payload["warnings"]))

class TestStateConcurrency(unittest.TestCase):
    """并发登记文件时 next_key 不能撞号。"""

    def test_register_files_keys_unique_under_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(120):
                path = os.path.join(tmp, "f%03d.txt" % i)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("x")
                paths.append(path)
            st = {
                "files": {}, "names": {}, "raw_map": {}, "next_key": 1,
                "by_abspath": {}, "roots_real": [os.path.realpath(tmp)],
                "force_download_html": False, "single": None,
                "prefix": "/", "token": "",
            }
            barrier = threading.Barrier(8)

            def register(chunk):
                barrier.wait()
                return ds._register_files(st, chunk)[0]

            chunks = [paths[i::8] for i in range(8)]
            with ThreadPoolExecutor(max_workers=8) as pool:
                keys = [item[0] for batch in pool.map(register, chunks) for item in batch]
        self.assertEqual(len(keys), 120)
        self.assertEqual(len(set(keys)), 120, "并发登记出现重复 key")

class TestPackageModeInstall(unittest.TestCase):
    """：**包模式**（`pip install -e .` / `python -m peekserver`）的回归。

    为什么单列一类：其余 131 例跑的都是仓库根的**单文件产物 `peekserver.py`**（自述见
    `TestMarksCliOutput` 文档串），包模式此前**零覆盖**，于是"cli.py 一个服务符号都没
    导入"与"`_script_path()` 把 server.py 当入口 re-exec"两个断裂一直没被发现（都是
    实测复现，不是推断）。这里用**子进程**（`PYTHONPATH=<repo>/src` + `-S`，cwd=临时
    目录）强制导入 `src/peekserver` 包：cwd 里没有 `peekserver.py`，`-S` 又跳过 site-packages/.pth，
    故即便开发机装了 editable peek 也不会被测到别处。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self._src = os.path.join(self._root, "src")
        self._cfg = os.path.join(self._tmp.name, "cfg")
        os.makedirs(self._cfg, exist_ok=True)
        self._env = dict(os.environ, PYTHONPATH=self._src,
                         PEEK_CONFIG_DIR=self._cfg,
                         PEEK_HOST="127.0.0.1")

    def _pkg(self, code):
        """在包模式下跑一段代码（cwd=临时目录，`-S` 屏蔽 site-packages）。"""
        return subprocess.run([sys.executable, "-S", "-c", code],
                              capture_output=True, text=True, timeout=30,
                              env=self._env, cwd=self._tmp.name)

    def test_package_imports_resolve_cli_and_server_symbols(self):
        """cli 调用的服务符号与 `_PEEK_VERSION` 在包模式下必须可解析。
        修复前实测：`cli.main(['status'])` → `NameError: _read_state`，
        `server.preview_version_mismatch()` → `NameError: _PEEK_VERSION`。"""
        proc = self._pkg(
            "import peekserver, peekserver.cli\n"
            "from peekserver import server\n"
            "print('FILE', peekserver.__file__)\n"
            "print('VER', server._PEEK_VERSION, peekserver.cli._PEEK_VERSION)\n"
            "print('MISMATCH', server.preview_version_mismatch())\n"
            "raise SystemExit(peekserver.cli.main(['status', '--json']))")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("FILE %s" % os.path.join(self._src, "peekserver", "__init__.py"),
                      proc.stdout)                                   # 确实测到 src/peekserver 包
        self.assertIn('"success": true', proc.stdout)
        self.assertNotIn("NameError", proc.stderr)

    def test_package_script_path_is_none_so_daemon_uses_module(self):
        """`_script_path()` 在包模式必须返回 None —— 否则 daemon 被当脚本 re-exec：
        修复前它返回 `src/peekserver/server.py`，`python server.py daemon …` **静默退出 0、
        服务根本没起**（server.py 无 `__main__` 块）。返回 None 才会走 `-m peek`。"""
        proc = self._pkg("from peekserver import server\nprint(server._script_path())")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "None")

    def test_package_module_mode_serves_end_to_end(self):
        """`python -m peekserver <path> --ttl 0 --json` 端到端：真起 daemon、链接可访问、
        `close` 能收回——正是修复前那条**不可达**的 `[python, -m, peek]` 分支。"""
        png = os.path.join(self._tmp.name, "a.png")
        with open(png, "wb") as f:
            f.write(_png_bytes())
        proc = subprocess.run([sys.executable, "-S", "-m", "peekserver", png,
                               "--ttl", "0", "--json"],
                              capture_output=True, text=True, timeout=60,
                              env=self._env, cwd=self._tmp.name)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(res["success"], res)
        with urllib.request.urlopen(res["url"], timeout=5) as r:
            self.assertIn("<title>PeekServer</title>", r.read().decode("utf-8"))
        if os.path.isdir("/proc"):                 # daemon 必须由 `-m peek` 承载
            with open(os.path.join(self._cfg, ".preview.json")) as f:
                pid = json.load(f)["pid"]
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                cmdline = f.read().decode("utf-8", "replace")
            self.assertIn("-m", cmdline)
            self.assertIn("peekserver", cmdline)
        closed = subprocess.run([sys.executable, "-S", "-m", "peekserver", "close", "--json"],
                                capture_output=True, text=True, timeout=30,
                                env=self._env, cwd=self._tmp.name)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertIn('"closed": true', closed.stdout)

    def test_version_single_source_matches_pyproject_init_and_readme(self):
        """版本号**单一来源**：定义处是 `config.py`，pyproject.toml /
        `__init__.py` / README 必须与之一致（§0 第 7 条"四处同步"的可执行形式）。"""
        ver = ds._PEEK_VERSION

        def read(*parts):
            with open(os.path.join(self._root, *parts), encoding="utf-8") as f:
                return f.read()

        self.assertIn('_PEEK_VERSION = "%s"' % ver, read("src", "peekserver", "config.py"))
        self.assertIn('version = "%s"' % ver, read("pyproject.toml"))
        self.assertIn('__version__ = "%s"' % ver, read("src", "peekserver", "__init__.py"))
        self.assertIn("**%s**" % ver, read("README.md"))

class TestServiceRunCore(ServiceRunTestCase):
    """run 服务骨架与 HTTP/索引边界用例。"""

    def test_healthz_hides_version_for_forwarded_request(self):
        """走反代（带 X-Forwarded-*）时即使 peer 是回环也不回 version。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            direct = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(direct.get("version"), ds._PEEK_VERSION)
        req = urllib.request.Request(
            base + "/healthz", headers={"X-Forwarded-For": "203.0.113.9"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            proxied = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(proxied.get("ok"))
        self.assertNotIn("version", proxied)


    def test_run_warns_removed_roots(self):
        """根被移除后，下次启动提示其 .trash 不再被扫描。"""
        proc1, _port1 = self._start()
        proc1.terminate()
        proc1.wait(timeout=5)
        _out1, err1 = proc1.communicate()
        self.assertNotIn("已移除的根", err1)
        # 同一个 data dir，只给 root1：root2 应出现在提示里
        proc2, _port2 = self._start("--allow", self.root1, allow=False)
        proc2.terminate()
        proc2.wait(timeout=5)
        _out2, err2 = proc2.communicate()
        self.assertIn("已移除的根", err2)
        self.assertIn(os.path.realpath(self.root2), err2)
        self.assertIn("trash list --root-path", err2)


    def test_health_and_index(self):
        _proc, port = self._start()
        with urllib.request.urlopen("http://127.0.0.1:%d/healthz" % port, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Server"), "peekserver")   # 
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(payload, {"ok": True, "version": ds._PEEK_VERSION})
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("window.DS_SERVICE=1", page)
        self.assertIn("window.DS_BASE=''", page)
        self.assertIn("window.DS_ROOT_NAMES=", page)
        self.assertIn("window.DS_ROOT_IDS=", page)
        self.assertNotIn("__ROOT_IDS__", page)
        self.assertIn('id="uploadBtn"', page)          # M4：dock 栏上传入口
        self.assertIn('id="upBox"', page)              # 上传态进度条容器
        self.assertIn('id="upFile"', page)
        self.assertIn('id="acctBtn"', page)
        self.assertIn('id="hiddenToggle"', page)       # filters 眼睛
        self.assertNotIn('id="hidOv"', page)          # 不再有确认层
        self.assertIn("window.DS_SHOW_HIDDEN=0", page)
        # 品牌菜单承接退出登录，确认改为菜单内两步（不再有 logoutOv 弹层）
        self.assertIn('id="logoutForm"', page)
        self.assertIn('id="acctConfirm"', page)
        self.assertIn('id="acctCancel"', page)
        self.assertIn("confirm logout", page)
        self.assertNotIn('id="logoutOv"', page)
        self.assertNotIn('id="logout"', page)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/nope", timeout=3)
        self.assertEqual(ctx.exception.code, 404)


    def test_run_uses_config_file_roots(self):
        """只给 --config、不给 --allow，也能用配置里的 roots 启动。"""
        cfg = os.path.join(self._tmp.name, "config.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"name": "cfg-home"},
                       "roots": [{"path": self.root1, "name": "r1"},
                                 {"path": self.root2, "name": "r2"}]}, fh)
        with open(os.path.join(self.root1, "from-config.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("from-config.txt", page)
        self.assertIn("window.DS_ROOT_NAMES=", page)
        self.assertIn("<b>cfg-home</b>", page)
        self.assertIn("<title>PeekServer · cfg-home</title>", page)


    def test_healthz_public_hides_version(self):
        """公网来源只回 ok；回环保留 version；Server 不暴露 Python 版本。"""
        cfg = os.path.join(self._tmp.name, "healthz.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"trusted_proxies": ["127.0.0.1/32"]}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload, {"ok": True, "version": ds._PEEK_VERSION})
            self.assertEqual(resp.headers.get("Server"), "peekserver")
        req = urllib.request.Request(base + "/healthz",
                                     headers={"X-Forwarded-For": "198.51.100.7"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload, {"ok": True})
            self.assertEqual(resp.headers.get("Server"), "peekserver")


    def test_bounded_http_server_rejects_over_limit(self):
        """连接槽满时直接 503，不再无限起线程（匿名慢连接）。"""
        srv = ds._BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), http.server.BaseHTTPRequestHandler, max_connections=2)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                                  daemon=True)
        thread.start()
        port = srv.server_address[1]
        held = [socket.create_connection(("127.0.0.1", port), timeout=3) for _ in range(2)]
        self.addCleanup(lambda: [s.close() for s in held])
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and srv._slots._value != 0:
            time.sleep(0.01)
        self.assertEqual(srv._slots._value, 0, "两个连接未占满槽位")
        extra = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            extra.settimeout(3)
            data = extra.recv(1024)
        finally:
            extra.close()
        self.assertIn(b"503 Service Unavailable", data)


    def test_body_reader_rejects_nonpositive_and_oversize(self):
        """读原始 body 的入口拒绝负/零/超限，避免 read(-1) 无上限累积。"""
        for raw, status in (("-1", 400), ("0", 400), ("999999", 413)):
            handler = object.__new__(ds._PreviewHandler)
            handler.headers = {"Content-Length": raw}
            handler.rfile = io.BytesIO(b"x" * 8)
            with self.assertRaises(ds._BodyError) as ctx:
                handler._read_body(1024)
            self.assertEqual(ctx.exception.status, status, raw)
        handler = object.__new__(ds._PreviewHandler)
        handler.headers = {"Content-Length": "3"}
        handler.rfile = io.BytesIO(b"abc")
        self.assertEqual(handler._read_body(1024), b"abc")


    def test_config_paths_and_relative_roots(self):
        expected_data = os.path.join(self._tmp.name, "share", "peekserver")
        self.assertEqual(ds._peekserver_data_dir(None), expected_data)
        cfg_file = os.path.join(self._tmp.name, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"roots": [{"path": "files", "name": "cfg"}],
                       "auth": {"session_hours": 2}}, f)
        cfg, path = ds._load_service_config(cfg_file)
        roots = ds._config_roots(cfg, os.path.dirname(path))
        self.assertEqual(roots[0]["path"], self.root1)
        self.assertEqual(roots[0]["name"], "cfg")


    def test_config_missing_explicit_raises(self):
        with self.assertRaises(ValueError):
            ds._load_service_config(os.path.join(self._tmp.name, "nope.json"))


    def test_run_with_config_roots(self):
        cfg_file = os.path.join(self._tmp.name, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"server": {"host": "127.0.0.1"},
                       "roots": [{"path": "files", "name": "cfg"}],
                       "auth": {"session_hours": 1}}, f)
        ds.auth_set_password(self.data, "admin", "test-password")
        port = self._free_port()
        proc = subprocess.Popen(
            [sys.executable, "peekserver.py", "run", "--config", cfg_file,
             "--port", str(port), "--data-dir", self.data],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self._terminate, proc)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate()
                self.fail("config run 提前退出：stdout=%r stderr=%r" % (out, err))
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:%d/healthz" % port, timeout=1) as resp:
                    if resp.status == 200:
                        break
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.05)
        else:
            self.fail("config run 未就绪")
        opener = self._login(port)
        with opener.open("http://127.0.0.1:%d/" % port, timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn('"cfg"', page)


    def test_sigterm_exits_cleanly(self):
        proc, _port = self._start()
        proc.terminate()
        self.assertEqual(proc.wait(timeout=5), 0)
        self.assertIn("服务已停止", proc.stdout.read())


    def test_single_instance_lock(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        first, _port = self._start()
        base = "http://127.0.0.1:%d" % _port
        opener = self._login(_port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]])
        second_port = self._free_port()
        second = subprocess.run(
            [sys.executable, "peekserver.py", "run",
             "--allow", self.root1, "--allow", self.root2,
             "--host", "127.0.0.1", "--port", str(second_port),
             "--data-dir", self.data],
            capture_output=True, text=True, timeout=10)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("另一个 PeekServer 实例", second.stderr + second.stdout)
        # 第二个实例在拿锁失败前不得清空运行中实例的分享。
        with self._opener().open(base + share["path"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
        first.terminate()
        first.wait(timeout=5)


    def test_lock_released_after_stop(self):
        first, _port = self._start()
        first.terminate()
        first.wait(timeout=5)
        second, _port2 = self._start()
        second.terminate()
        second.wait(timeout=5)


    def test_run_without_allow_fails(self):
        result = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--data-dir", self.data],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("至少需要一个 --allow", result.stderr)


    def test_allow_root_validation(self):
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots(["/"])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([os.path.join(self._tmp.name, "missing")])
        file_path = os.path.join(self._tmp.name, "a.txt")
        with open(file_path, "w"):
            pass
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([file_path])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([self.root1, self.root1])
        nested = os.path.join(self.root1, "nested")
        os.makedirs(nested)
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([self.root1, nested])
        roots = ds._validate_allow_roots([self.root1, self.root2])
        self.assertEqual([r["name"] for r in roots], ["files", "media"])
        self.assertTrue(all(os.path.isabs(r["path"]) for r in roots))


    def test_port_validation(self):
        with self.assertRaises(ValueError):
            ds._service_port(70000)
        with self.assertRaises(ValueError):
            ds._service_port("abc")
        self.assertEqual(ds._service_port(0), 0)


    def test_service_refresh_picks_up_new_files_and_dirs(self):
        """服务模式 refresh 要重扫已发布目录，并补发新子目录（不必重启）。"""
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {rec["path"]: rec["id"] for rec in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        self.assertIn(sub, dirs)
        # 模拟用户打开过 sub（刷新只重扫打开过的目录）
        with opener.open(base + "/ls/" + urllib.parse.quote(dirs[sub]), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
        # 启动后新增：子目录里的文件、根下的新文件、根下的新目录
        with open(os.path.join(sub, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        with open(os.path.join(self.root1, "root-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("root late")
        newdir = os.path.join(self.root1, "newdir")
        os.makedirs(newdir)
        with open(os.path.join(newdir, "deep.txt"), "w", encoding="utf-8") as fh:
            fh.write("deep")
        # 无 CSRF → 403（页面漏 header 时正是这条把 r.json() 打崩）
        req = urllib.request.Request(base + "/refresh", data=b"", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        # 带 CSRF → 重扫已发布目录 + 补发新目录
        req = urllib.request.Request(base + "/refresh", data=b"", method="POST")
        req.add_header("X-CSRF-Token", csrf)
        with opener.open(req, timeout=5) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(j["success"])
        names = {x["n"] for x in j["files"]}
        self.assertIn("late.txt", names)
        # 再次刷新必须收敛为 0（旧版会把仅发布给树的目录逐层扫下去）
        with opener.open(req, timeout=5) as resp:
            again = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(again["added"], 0)
        self.assertIs(again.get("changed"), False, again)
        self.assertIn("root-late.txt", names)
        dir_names = {rec["name"] for rec in j["dirs"]}
        self.assertIn("newdir", dir_names)
        # 新目录进入后能拉到里面的文件
        new_id = next(rec["id"] for rec in j["dirs"] if rec["path"] == newdir)
        with opener.open(base + "/ls/" + urllib.parse.quote(new_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        self.assertIn("deep.txt", {x["n"] for x in ls["files"]})
        self.assertIn("late.txt", self._page(opener, base))


    def test_service_refresh_fast_path_and_full(self):
        """无变化轮询 changed:false；5000 文件首页基准；手动 full 兜内容修改。"""
        for i in range(5000):
            with open(os.path.join(self.root1, "f%05d.txt" % i), "w"):
                pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page_started = time.perf_counter()
        page = self._page(opener, base)
        page_ms = (time.perf_counter() - page_started) * 1000
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        self.assertLess(page_ms, 500, "5000 文件首页应在 500ms 内，实际 %.1fms" % page_ms)
        # 无 JS 兜底只列前 500 项 + 提示，避免 5000 条重复链接
        lists = [b for b in re.findall(r"<noscript>(.*?)</noscript>", page, re.S)
                 if "<ul>" in b]
        self.assertEqual(len(lists), 1)
        self.assertEqual(lists[0].count("<li>"), 501)
        self.assertIn("仅显示前 500", lists[0])
        self.assertNotIn("f04999.txt", lists[0])

        def call(force=False):
            url = base + "/refresh" + ("?full=1" if force else "")
            req = urllib.request.Request(url, data=b"{}", method="POST")
            req.add_header("X-CSRF-Token", csrf)
            started = time.perf_counter()
            with opener.open(req, timeout=10) as resp:
                raw = resp.read()
            return (time.perf_counter() - started) * 1000, raw, json.loads(raw)

        dt, raw, j = call()
        self.assertIs(j.get("changed"), False, j)
        self.assertEqual(j.get("added"), 0)
        self.assertNotIn("files", j, "无变化轮询不得回全量 files")
        self.assertLess(dt, 150, "无变化轮询应近似零成本，实际 %.1fms" % dt)
        self.assertLess(len(raw), 8192, "无变化轮询响应应很小，实际 %d bytes" % len(raw))
        # 手动 full 无变化也只回 changed:false，不再传 1.2MB
        _dt, raw, j = call(force=True)
        self.assertIs(j.get("changed"), False, "changed=%r" % (j.get("changed"),))
        self.assertNotIn("files", j)
        self.assertLess(len(raw), 8192, "无变化 full 响应应很小，实际 %d bytes" % len(raw))

        # 新增文件改变目录 mtime → 下一次轮询必须回全量索引
        with open(os.path.join(self.root1, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        _dt, _raw, j = call()
        self.assertIs(j.get("changed"), True, "changed=%r" % (j.get("changed"),))
        self.assertIn("late.txt", {x["n"] for x in j.get("files") or []})

        # 只改文件内容（目录 mtime 不变）→ 快路径不重扫；full 必须看到新大小
        target = os.path.join(self.root1, "f00000.txt")
        new_text = "content-only edit with a different size"
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        _dt, _raw, j = call()
        self.assertIs(j.get("changed"), False, "内容-only 修改不改变目录 mtime")
        _dt, _raw, j = call(force=True)
        self.assertIs(j.get("changed"), True, "changed=%r" % (j.get("changed"),))
        item = next(x for x in j["files"] if x["n"] == "f00000.txt")
        self.assertEqual(item["s"], len(new_text))


    def test_index_rev_matches_initial_file_list(self):
        """注入页面时，在文件表取出后模拟另一客户端完成写入。"""
        st = ds._service_state([{"path": self.root1, "name": "files"}], usb=True)
        st["data_dir"] = self.data
        before = st["index_rev"]
        original = ds._json_for_script
        late = os.path.join(self.root1, "late.txt")

        def inject_write(value):
            if not os.path.exists(late):
                with open(late, "w", encoding="utf-8") as fh:
                    fh.write("late")
                ds._register_files(st, [late])
            return original(value)

        handler = mock.Mock()
        with mock.patch.object(ds, "_json_for_script", side_effect=inject_write):
            ds._PreviewPagesMixin._serve_index(handler, st)
        page = handler._send_bytes.call_args.args[0].decode("utf-8")
        self.assertGreater(st["index_rev"], before)
        self.assertIn("window.DS_FILES=[];", page)
        self.assertEqual(int(re.search(r"window\.DS_REV=(\d+);", page).group(1)), before)


    def test_service_refresh_since_rev(self):
        """run 面 `/refresh?since=REV` 以修订号判变更，并保持无变化小响应。"""
        with open(os.path.join(self.root1, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        match = re.search(r"window\.DS_REV=(\d+)", page)
        self.assertIsNotNone(match, "服务索引页必须注入 window.DS_REV")
        rev0 = int(match.group(1))
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)

        def poll(query=""):
            req = urllib.request.Request(base + "/refresh" + query, data=b"{}",
                                         method="POST")
            req.add_header("X-CSRF-Token", csrf)
            with opener.open(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        j = poll("?since=%d" % rev0)
        self.assertIs(j.get("changed"), False, j)
        self.assertEqual(j.get("rev"), rev0)
        self.assertNotIn("files", j)

        with open(os.path.join(self.root1, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        j = poll("?since=%d" % rev0)
        self.assertIs(j.get("changed"), True, j)
        self.assertGreater(j.get("rev"), rev0)
        self.assertIn("late.txt", {x["n"] for x in j.get("files") or []})

        j = poll("?since=%d" % j["rev"])
        self.assertIs(j.get("changed"), False, j)
        self.assertNotIn("files", j)


    def test_service_refresh_full_reconcile_after_60s(self):
        """60s full reconcile 兜住只改内容、目录 mtime 不变的情况。"""
        root = os.path.join(self._tmp.name, "reconcile")
        os.makedirs(root)
        target = os.path.join(root, "a.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("x")
        st = ds._service_state([{"path": root, "name": "reconcile",
                                 "read_only": False}])
        st["last_full_refresh"] = time.time() - 61
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("longer")
        added, changed = ds._service_refresh_files(st)
        self.assertIs(changed, True)
        self.assertEqual(added, 0)
        items = ds._client_files(st)
        self.assertEqual(next(x["s"] for x in items if x["n"] == "a.txt"), 6)


    def test_dir_records_flag_subdirs(self):
        """目录记录带 `sub`（有没有子目录），侧栏箭头只看它，不看子项数。"""
        os.makedirs(os.path.join(self.root1, "with", "child"))
        os.makedirs(os.path.join(self.root1, "plain"))
        with open(os.path.join(self.root1, "plain", "only.txt"), "w") as fh:
            fh.write("x")
        recs = {rec["name"]: rec for rec in
                ds._subdirs_of(self.root1, [os.path.realpath(self.root1)])}
        self.assertEqual(recs["with"]["sub"], 1)
        self.assertEqual(recs["plain"]["sub"], 0)     # 只有文件 → 不出箭头
        self.assertEqual(recs["plain"]["n"], 1)       # 子项数仍是 1（计数口径不变）
        self.assertEqual(recs["with"]["n"], 1)


    def test_service_refresh_does_not_crawl_unopened_dirs(self):
        """refresh 只扫根 + 打开过的目录；未打开的子树不登记文件（否则每刷一层）。"""
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "hidden-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        # 造一个根直属新文件，让 full 有变化、能检查回报的 files 范围
        with open(os.path.join(self.root1, "root-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        req = urllib.request.Request(base + "/refresh?full=1", data=b"", method="POST")
        req.add_header("X-CSRF-Token", csrf)
        with opener.open(req, timeout=5) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        self.assertIs(j.get("changed"), True, j)
        self.assertEqual(j["added"], 1)
        names = {x["n"] for x in j["files"]}
        self.assertIn("root-late.txt", names)
        self.assertNotIn("hidden-late.txt", names)
        # 目录仍发布在树里；真正打开后才登记它的文件
        sid = next(rec["id"] for rec in j["dirs"] if rec["path"] == sub)
        with opener.open(base + "/ls/" + urllib.parse.quote(sid), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        self.assertIn("hidden-late.txt", {x["n"] for x in ls["files"]})


    def test_state_epoch_rejects_stale_write(self):
        """0.41.1：索引重建后旧标签页的写请求应 409，而不是落到另一份索引。

        缺陷态（修复前）：服务端不认 epoch，旧页面用旧 `dir_id`/key 写入会成功，
        可能落到重建后**含义已变**的目录——静默改错位置。
        """
        with open(os.path.join(self.root1, "keep.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        epoch = re.search(r"window\.DS_EPOCH='([^']*)'", page).group(1)
        self.assertTrue(epoch)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        root_id = self._root_ids(page)[self.root1]

        def post(path, payload, header_epoch):
            req = urllib.request.Request(
                base + path, data=json.dumps(payload).encode("utf-8"), method="POST")
            req.add_header("Content-Type", "application/json")
            req.add_header("X-CSRF-Token", csrf)
            req.add_header("X-State-Epoch", header_epoch)
            try:
                with opener.open(req, timeout=3) as resp:
                    return resp.status
            except urllib.error.HTTPError as exc:
                return exc.code

        # 隐藏开关会重建索引并换 epoch；同标签页 reload 后会拿到新值。
        self.assertEqual(post("/hidden", {"show": True}, epoch), 200)
        stale = os.path.join(self.root1, "stale-dir")
        self.assertEqual(post("/fs/mkdir", {"dir": root_id, "name": "stale-dir"}, epoch), 409)
        self.assertFalse(os.path.isdir(stale))
        # 新 epoch 的写正常；不带 epoch 的脚本调用保持兼容（旧 API 不受影响）。
        new_epoch = re.search(r"window\.DS_EPOCH='([^']*)'",
                              self._page(opener, base)).group(1)
        new_root_id = self._root_ids(self._page(opener, base))[self.root1]
        self.assertEqual(post("/fs/mkdir", {"dir": new_root_id, "name": "stale-dir"},
                              new_epoch), 200)
        self.assertTrue(os.path.isdir(stale))
        self.assertEqual(post("/fs/mkdir", {"dir": new_root_id, "name": "noepoch"},
                              ""), 200)


    def test_service_scan_dir_failure_returns_tuple(self):
        """目录扫描失败分支必须返回 `([], 0)`，不能回 int。

        缺陷态（旧代码）：目录消失/被换成软链时 `return 0`，`_handle_ls` 里
        `entries, count = ...` 抛 `TypeError: cannot unpack non-iterable int object`，
        请求断连而不是 404。
        """
        inner = os.path.join(self.root1, "sub")
        os.makedirs(inner)
        with open(os.path.join(inner, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        link = os.path.join(self.root1, "link")
        os.symlink(inner, link)
        root = os.path.realpath(self.root1)
        st = ds._service_state([{"path": root, "name": "files"}])
        entries, count = ds._service_scan_dir(st, inner)
        self.assertIsInstance(entries, list)
        self.assertIsInstance(count, int)
        self.assertEqual(count, 1, entries)
        for bad in (link, os.path.realpath(self._tmp.name),
                    os.path.join(inner, "a.txt")):
            got = ds._service_scan_dir(st, bad)
            self.assertIsInstance(got, tuple, bad)
            self.assertEqual(len(got), 2, bad)
            self.assertEqual(got, ([], 0), bad)


    def test_oversized_range_number_returns_416(self):
        """超长数字的 Range 解析失败必须回 416，不能 ValueError 断连。

        缺陷态（旧代码）：`int(start_s)` 对 5000 位数字在 Python 3.11+ 抛
        `ValueError`（4300 位上限），异常冒泡后连接被重置（RemoteDisconnected）。
        """
        with open(os.path.join(self.root1, "range.txt"), "w", encoding="utf-8") as fh:
            fh.write("0123456789")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        key = self._file_keys(self._page(opener, base))["range.txt"]
        req = urllib.request.Request(
            base + "/f/" + urllib.parse.quote(key, safe="-._~"),
            headers={"Range": "bytes=" + "9" * 5000 + "-"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 416)
        self.assertEqual(ctx.exception.headers.get("Content-Range"), "bytes */10")


    def test_drain_body_reads_declared_length(self):
        """`_drain_body` 按 Content-Length 有界读掉 body，非法/超限静默。"""
        class Stub:
            pass

        def drain(headers, payload, limit=1024 * 1024):
            stub = Stub()
            stub.headers = headers
            stub.rfile = io.BytesIO(payload)
            ds._PreviewHandler._drain_body(stub, limit=limit)
            return stub.rfile.tell()

        self.assertEqual(drain({"Content-Length": "5"}, b"hello"), 5)
        self.assertEqual(drain({"Content-Length": "10"}, b"0123456789"), 10)
        self.assertEqual(drain({"Content-Length": "10"}, b"0123456789", limit=4), 4)
        for raw in ("", "abc", "-1", "0"):
            self.assertEqual(drain({"Content-Length": raw}, b"xyz"), 0, raw)
        self.assertEqual(drain({}, b"xyz"), 0)


    def test_refresh_post_with_body_keeps_response_whole(self):
        """POST /refresh 带 body 时先 drain，HTTP/1.0 关闭不再 RST 丢大响应。

        缺陷态（旧代码）：handler 不消费请求体，连接关闭时内核发 RST，已写好的大响应
        可能被客户端读成 `ConnectionResetError`（全量测试 flaky 根因）。这里连续 6 轮
        追加文件使响应变大，并逐字节读满 Content-Length 后解析 JSON。
        """
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        csrf = self._csrf(opener, base)
        cookie = self._cookie_header(opener)
        for i in range(6):
            for j in range(100):
                with open(os.path.join(
                        self.root1, "drain-%d-%d.txt" % (i, j)), "w",
                        encoding="utf-8") as fh:
                    fh.write("x")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("POST", "/refresh?full=1", body=b"{}",
                             headers={"Cookie": cookie, "X-CSRF-Token": csrf,
                                      "Content-Type": "application/json"})
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                raw = resp.read()
            except (ConnectionResetError, http.client.RemoteDisconnected) as exc:
                self.fail("POST /refresh 带 body 时连接被 RST：%r" % (exc,))
            finally:
                conn.close()
            payload = json.loads(raw.decode("utf-8"))
            self.assertTrue(payload.get("success"), payload)
            self.assertTrue(payload.get("changed"), payload)
            self.assertGreaterEqual(len(payload.get("files") or []), 100 * (i + 1))


    def test_non_string_ids_return_400_json(self):
        """客户端传非字符串 key/dir_id 时回 400 JSON，不能 unhashable 500/断连。

        缺陷态（旧代码）：`st["files"].get(key)` / `st["dir_paths"].get(dir_id)` 对
        list/dict 抛 `TypeError: unhashable type`，异常冒泡后连接被重置。
        """
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for path, payload in (
                ("/fs/rename", {"file": [], "name": "x"}),
                ("/fs/rename", {"file": {"a": 1}, "name": "x"}),
                ("/upload/plan", {"dir": []}),
                ("/upload/plan", {"dir": {"a": 1}})):
            status, body = self._api(opener, base, path, payload, csrf)
            self.assertEqual(status, 400, (path, payload, body))
            self.assertFalse(body.get("success", False), (path, payload, body))
            self.assertTrue(body.get("error"), (path, payload, body))


    def test_request_state_session_fields_are_isolated(self):
        """session 字段不得写进共享 state；索引写仍委托共享 state。"""
        base = {"next_key": 1, "files": {}}
        first = ds._RequestState(base)
        second = ds._RequestState(base)
        self.assertTrue(bool(first))
        first.update({"csrf": "A", "username": "a", "user_id": 1,
                      "expires_at": 10})
        second.update({"csrf": "B", "username": "b", "user_id": 2,
                       "expires_at": 20})
        self.assertEqual(first["csrf"], "A")
        self.assertEqual(second["csrf"], "B")
        self.assertNotIn("csrf", base)
        first["next_key"] += 1
        self.assertEqual(base["next_key"], 2)
        ds._bump_index_rev(first)
        self.assertEqual(base.get("index_rev"), 1)


    def test_deep_json_returns_400(self):
        """深嵌套 JSON 的 RecursionError 不得变成连接异常。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        raw = ('{"show":' + '[' * 10000 + ']' * 10000 + '}').encode("utf-8")
        req = urllib.request.Request(
            base + "/hidden", data=raw, method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)
