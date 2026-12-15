"""登录、会话、CSRF、锁定与审计日志测试。"""

import contextlib
import hashlib
import http.client
import http.cookiejar
import http.server
import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _NoRedirect,
)


class TestAuthHardening(unittest.TestCase):
    """密码策略、可信代理/真实 IP、锁定与 CLI 解锁。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = os.path.join(self._tmp.name, "data")

    @staticmethod
    def _handler(peer, headers):
        class _H:
            client_address = (peer, 1234)

            def __init__(self, values):
                self.headers = values
        return _H(headers)

    def test_password_policy(self):
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "short")
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "admin1234567")
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "admin")
        ds.auth_set_password(self.data, "admin", "test-password")

    def test_password_change_revokes_sessions(self):
        info = ds.auth_set_password(self.data, "admin", "test-password")
        self.assertTrue(info["created"])
        conn = ds._auth_connect(self.data)
        try:
            uid = conn.execute("SELECT id FROM users WHERE username=?",
                               ("admin",)).fetchone()["id"]
        finally:
            conn.close()
        token, _csrf, _expires = ds._auth_create_session(self.data, uid, 12)
        self.assertIsNotNone(ds._auth_get_session(self.data, token))
        info = ds.auth_set_password(self.data, "admin", "new-test-password")
        self.assertFalse(info["created"])
        self.assertEqual(info["revoked"], 1)
        self.assertIsNone(ds._auth_get_session(self.data, token))

    def test_trusted_proxy_client_ip_and_cookie(self):
        auth = {"trusted_proxies": ["127.0.0.1/32"], "cookie_secure": "auto"}
        trusted = self._handler("127.0.0.1", {
            "X-Forwarded-For": "203.0.113.9, 127.0.0.1",
            "X-Forwarded-Proto": "https",
        })
        self.assertEqual(ds._client_ip(trusted, auth), "203.0.113.9")
        self.assertTrue(ds._auth_cookie_secure(trusted, auth))
        # 非可信 peer 的转发头无效
        direct = self._handler("198.51.100.7", {
            "X-Forwarded-For": "203.0.113.9",
            "X-Forwarded-Proto": "https",
        })
        ds._UNTRUSTED_FORWARD_WARNED = False
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ds._client_ip(direct, auth), "198.51.100.7")
        self.assertFalse(ds._auth_cookie_secure(direct, auth))
        ds._UNTRUSTED_FORWARD_WARNED = False
        with self.assertRaises(ValueError):
            ds._config_auth({"server": {"trusted_proxies": ["nope"]}})

    def test_untrusted_forwarded_header_warns_once(self):
        auth = {"trusted_proxies": ["127.0.0.1/32"], "cookie_secure": "auto"}
        trusted = self._handler("127.0.0.1", {"X-Forwarded-Proto": "https"})
        direct = self._handler("198.51.100.7", {
            "X-Forwarded-For": "203.0.113.9",
            "X-Forwarded-Proto": "https",
        })
        ds._UNTRUSTED_FORWARD_WARNED = False
        try:
            with contextlib.redirect_stderr(io.StringIO()) as trusted_err:
                ds._client_ip(trusted, auth)
            self.assertEqual(trusted_err.getvalue(), "")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                ds._client_ip(direct, auth)
                first = err.getvalue()
                ds._client_ip(direct, auth)
                second = err.getvalue()
            self.assertIn("trusted_proxies", first)
            self.assertIn("198.51.100.7", first)
            self.assertEqual(first, second)
        finally:
            ds._UNTRUSTED_FORWARD_WARNED = False

    def test_user_unlock_cli(self):
        config = os.path.join(self._tmp.name, "config.json")
        with open(config, "w", encoding="utf-8") as fh:
            json.dump({"auth": {"username": "ops"}}, fh)
        ds.auth_set_password(self.data, "ops", "test-password")
        for _ in range(5):
            ds._auth_record_failure(self.data, "ops", 5, [900, 3600, 86400])
        self.assertGreater(ds._auth_lock_status(self.data, "ops"), 0)
        r = subprocess.run([sys.executable, "peekserver.py", "user", "unlock",
                            "--config", config, "--data-dir", self.data, "--json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["success"])
        self.assertEqual(ds._auth_lock_status(self.data, "ops"), 0)

    def test_auth_ip_key_normalizes_v6_prefix(self):
        # IPv6 同 /64 归并，不同 /64 分开；IPv4-mapped 归一为 IPv4。
        self.assertEqual(ds._auth_ip_key("2001:db8::1"), ds._auth_ip_key("2001:db8::ffff"))
        self.assertNotEqual(ds._auth_ip_key("2001:db8::1"), ds._auth_ip_key("2001:db9::1"))
        self.assertEqual(ds._auth_ip_key("::ffff:127.0.0.1"), ds._auth_ip_key("127.0.0.1"))
        self.assertNotEqual(ds._auth_ip_key("203.0.113.1"), ds._auth_ip_key("203.0.113.2"))

    def test_auth_attempt_lock_reuses_per_source_lock(self):
        """登录尝试锁按来源 ip_key 复用；不同来源互不阻塞。

        缺陷态：没有 per-IP 尝试锁，登录 handler 的“判锁 → 验密 → 记账”不是原子的
        （并发计数放大到并发数，见同 IP 并发用例）。
        """
        key_a = ds._auth_ip_key("203.0.113.5")
        key_b = ds._auth_ip_key("203.0.113.6")
        first = ds._auth_attempt_lock(key_a)
        second = ds._auth_attempt_lock(key_a)
        other = ds._auth_attempt_lock(key_b)
        self.assertIs(first, second, "同 key 必须复用同一把锁")
        self.assertIsNot(first, other, "不同来源不得共用锁")
        self.assertFalse(first.locked())
        # 锁对象真的可用（拿住后同 key 的第二次获取会等待）
        self.assertTrue(first.acquire(timeout=0))
        try:
            self.assertFalse(second.acquire(timeout=0))
        finally:
            first.release()

    def test_user_unlock_clears_ip_lock(self):
        # user unlock 要同时清掉来源 IP 的失败/锁定记录。
        ds.auth_set_password(self.data, "admin", "test-password")
        key = ds._auth_ip_key("203.0.113.7")
        for _ in range(5):
            _left, first = ds._auth_record_ip_failure(self.data, "admin", key, 5, 900)
            if first:
                ds._auth_record_failure(self.data, "admin", 5, [900, 3600, 86400])
        self.assertGreater(ds._auth_ip_lock_left(self.data, "admin", key), 0)
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_ip_lock_left(self.data, "admin", key), 0)

    def test_audit_log_rotates_at_size_cap(self):
        # 超过上限后轮转出 .1，新文件继续写。
        ds._auth_init(self.data)
        path = ds._peekserver_audit_path(self.data)
        old = ds._AUTH_AUDIT_MAX_BYTES
        ds._AUTH_AUDIT_MAX_BYTES = 512
        try:
            for i in range(20):
                ds._auth_audit(self.data, "probe", i=i)
        finally:
            ds._AUTH_AUDIT_MAX_BYTES = old
        self.assertTrue(os.path.isfile(path + ".1"))
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(os.path.getsize(path + ".1"), 0)

    def test_auth_stderr_throttle(self):
        # 同一 key 60 秒内只放行一次，不同 key 互不影响。
        key = ("login_csrf", "203.0.113.77")
        self.assertTrue(ds._auth_stderr_allowed(key))
        self.assertFalse(ds._auth_stderr_allowed(key))
        self.assertTrue(ds._auth_stderr_allowed(("login_origin", "203.0.113.77")))

class TestServiceAuth(ServiceRunTestCase):
    """登录/会话/令牌/审计用例。"""

    def test_password_change_invalidates_existing_session(self):
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        info = ds.auth_set_password(self.data, "admin", "new-test-password")
        self.assertGreaterEqual(info["revoked"], 1)
        with opener.open(base + "/", timeout=3) as resp:
            self.assertIn("/login", resp.geturl())


    def test_login_page_and_session(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            page = resp.read().decode("utf-8")
        self.assertIn("peekserver@local:~/$ <b>login</b>", page)
        self.assertIn('name="password"', page)
        self.assertIn('name="csrf"', page)
        self.assertNotIn('name="username"', page)         # 密码-only，不暴露用户名
        self.assertIn("登录后访问允许根目录", page)
        self.assertIn("login-ovl", page)
        self.assertIn("login-key", page)
        self.assertRegex(page, r"\.login-key\{[^}]*display:inline-flex")
        self.assertIn('data-wait="0"', page)
        self.assertIn("可以重试了", page)                 # 429 倒计时脚本
        self.assertNotIn("shareCodeFrom", page)           # 提取码已删除
        self.assertIn("v%s" % ds._PEEK_VERSION, page)
        self.assertIn('rel="icon"', page)                # 登录页 favicon
        self.assertIn("html, body{", page)               # 登录页自带 reset
        self.assertIn("margin:0;", page)
        # 遮罩提示水平/垂直居中；窗口高度对齐设计稿
        self.assertRegex(page, r"\.login-ovl\{[^}]*align-items:center")
        self.assertIn("min-height:180px", page)
        # 登录顶栏与主壳同 token；三色点改为品牌方块
        self.assertIn("height:var(--topbar-h);", page)
        self.assertIn("padding:0 var(--space-3);", page)
        self.assertIn(".login-logo{", page)
        self.assertIn('class="login-logo"', page)          # 叶片品牌标记
        self.assertIn('data-brand="leaf"', page)
        self.assertIn('viewBox="249 40 500 920"', page)
        self.assertIn("fill:var(--color-accent)", page)
        self.assertNotIn(".login-dot", page)
        # 密码命令行与 `.cmd` 同尺寸（38px / surface / text-md）
        self.assertRegex(page, r"\.login-cmd\{[^}]*height:var\(--cmdbar-h\)")
        self.assertRegex(page, r"\.login-cmd\{[^}]*background:var\(--color-surface\)")
        self.assertRegex(page, r"\.login-p\{[^}]*font-size:var\(--text-md\)")
        self.assertNotIn("返回文件列表", page)            # 登录页不再提供返回链接
        # 主题按钮改为线稿 SVG（不再是字体字形）；红黄绿点距收到 13px
        self.assertNotIn("◐", page)
        self.assertIn("M12 4v16", page)
        self.assertNotIn("__VERSION__", page)
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("window.DS_CSRF='", page)
        self.assertIn("window.DS_USER='admin'", page)


    def test_login_ignores_username_and_locks_after_failures(self):
        """密码-only（忽略表单用户名）；5 次失败锁定，CLI 解锁后可再登录。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "not-admin", "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:
            self.assertIn("window.DS_SERVICE=1", resp.read().decode("utf-8"))

        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        last_page = ""
        for _ in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "username": "whatever",
                "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            with opener.open(req, timeout=3) as resp:
                self.assertEqual(resp.status, 200)      # 303 已跟随到 GET /login
                codes.append(resp.status)
                last_page = resp.read().decode("utf-8")
        self.assertEqual(codes, [200, 200, 200, 200, 200])
        self.assertIn('data-wait="900"', last_page)      # GET 页据此倒计时
        self.assertIn("尝试次数过多", last_page)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:        # 锁定期仍是 303 -> GET
            self.assertIn("尝试次数过多", resp.read().decode("utf-8"))
        ds.auth_unlock(self.data, "admin")
        self._login(port)


    def test_login_concurrent_failures_are_atomic(self):
        """同 IP 并发错误口令只允许 max_failures 次进入验密并锁定。

        缺陷态：判锁/验密/记账不在同一 per-IP 临界区，12 个并发都通过判锁后各自
        scrypt 验密并记账，`auth_ip_state.failures` 被放大到 12，5 次/15 分钟失效。
        这里用 12 个独立连接（显式 Cookie 头，不共享 opener 的 cookie jar——否则
        cookie 竞态会掩盖问题）并读 303 的 flash/Retry-After 分类，再直读 sqlite。
        """
        _proc, port = self._start()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/login")
            resp = conn.getresponse()
            page = resp.read().decode("utf-8")
            csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
            cookie = None
            for name, value in resp.getheaders():
                if (name.lower() == "set-cookie"
                        and value.startswith("peekserver_login_csrf=")):
                    cookie = value.split(";", 1)[0]
        finally:
            conn.close()
        self.assertIsNotNone(cookie, "GET /login 应种下 csrf cookie")
        self.assertIn(csrf, cookie)

        body = urllib.parse.urlencode({
            "csrf": csrf, "password": "wrong-password", "next": "/",
        }).encode("utf-8")

        def _attempt(_index):
            # 每线程独立连接：只带显式 Cookie 头，不共享 opener/cookie jar。
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                client.request("POST", "/login", body=body, headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": cookie,
                })
                response = client.getresponse()
                response.read()
                flash = ""
                for name, value in response.getheaders():
                    if (name.lower() == "set-cookie"
                            and value.startswith("peekserver_login_flash=")):
                        flash = value.split(";", 1)[0].split("=", 1)[1]
                return (response.status, flash,
                        response.getheader("Retry-After"))
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_attempt, range(12)))

        self.assertEqual([item[0] for item in results], [303] * 12, results)
        bad = [item for item in results if item[1] == "bad"]
        locked = [item for item in results if item[1].startswith("locked.")]
        self.assertEqual(len(bad) + len(locked), 12, results)
        self.assertGreaterEqual(len(locked), 1, results)   # 到达阈值后必须已锁定
        self.assertLessEqual(len(bad), 5, results)
        for _status, _flash, retry_after in locked:
            self.assertGreater(int(retry_after or 0), 0)
        # 缺陷态（旧行为）这里会读到 12：全部并发都进入验密并各自记账。
        db = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        db.row_factory = sqlite3.Row
        try:
            ip_row = db.execute(
                "SELECT failures FROM auth_ip_state WHERE username=? AND ip_key=?",
                ("admin", ds._auth_ip_key("127.0.0.1"))).fetchone()
            global_row = db.execute(
                "SELECT failures FROM auth_state WHERE username=?",
                ("admin",)).fetchone()
        finally:
            db.close()
        self.assertEqual(ip_row["failures"], 5, "同 IP 计数必须恰好到阈值")
        self.assertEqual(global_row["failures"], 1,
                         "全局计数只在来源首次失败时推进一次")
        # 锁定期间正确口令仍被拒绝（303 + locked flash / Retry-After）。
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            client.request("POST", "/login", body=urllib.parse.urlencode({
                "csrf": csrf, "password": "test-password", "next": "/",
            }).encode("utf-8"), headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
            })
            response = client.getresponse()
            response.read()
            flash = ""
            for name, value in response.getheaders():
                if (name.lower() == "set-cookie"
                        and value.startswith("peekserver_login_flash=")):
                    flash = value.split(";", 1)[0].split("=", 1)[1]
            self.assertEqual(response.status, 303)
            self.assertTrue(flash.startswith("locked."), flash)
            self.assertGreater(int(response.getheader("Retry-After")), 0)
        finally:
            client.close()
        # user unlock 后同 IP 可用正确口令登录（计数清理未破坏登录链路）。
        ds.auth_unlock(self.data, "admin")
        self._login(port)


    def test_login_single_ip_does_not_advance_global(self):
        """单 IP 连续失败只锁该 IP，不推进全局计数（堵匿名锁管理员）。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()      # 断言 303 + Retry-After
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        last = None
        for _ in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "username": "whatever",
                "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            try:
                opener.open(req, timeout=3)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
                last = exc
        self.assertEqual(codes, [303, 303, 303, 303, 303])
        self.assertEqual(last.headers.get("Retry-After"), "900")
        # 全局计数只被推进 1 次（来源首次失败），没有触发 15m 全局锁。
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)
        ip_key = ds._auth_ip_key("127.0.0.1")
        self.assertGreater(ds._auth_ip_lock_left(self.data, "admin", ip_key), 0)
        # user unlock 同时清掉来源 IP 状态，随后同一 IP 可正常登录。
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_ip_lock_left(self.data, "admin", ip_key), 0)
        self._login(port)


    def test_login_distinct_ips_trigger_global_lock(self):
        """全局计数按来源 IP 首次失败推进；5 个来源各 1 次触发 15m 全局锁。"""
        cfg = os.path.join(self._tmp.name, "trusted.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"trusted_proxies": ["127.0.0.1/32"]}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()      # 断言 303
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        for i in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(
                base + "/login", data=data, method="POST",
                headers={"X-Forwarded-For": "198.51.100.%d" % (i + 1)})
            try:
                opener.open(req, timeout=3)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
        self.assertEqual(codes, [303, 303, 303, 303, 303])
        self.assertGreater(ds._auth_lock_status(self.data, "admin"), 0)


    def test_login_lock_audit_is_throttled(self):
        """锁定期连续 POST 只写一条 login_locked 审计，避免被匿名刷日志。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        for _ in range(8):
            data = urllib.parse.urlencode({
                "csrf": csrf, "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            try:
                with opener.open(req, timeout=3):
                    pass
            except urllib.error.HTTPError:
                pass
        with open(ds._peekserver_audit_path(self.data), encoding="utf-8") as fh:
            events = [json.loads(line)["event"] for line in fh if line.strip()]
        self.assertEqual(events.count("login_locked"), 1)


    def test_page_csp_nonce_and_frame_guard(self):
        """登录页/主壳带 per-response nonce CSP + XFO DENY。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        nonces = []
        for _ in range(2):
            with urllib.request.urlopen(base + "/login", timeout=3) as resp:
                page = resp.read().decode("utf-8")
                csp = resp.headers.get("Content-Security-Policy", "")
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertIn("script-src 'nonce-", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertNotIn("script-src 'unsafe-inline'", csp)
            m = re.search(r'<script nonce="([a-f0-9]+)"', page)
            self.assertIsNotNone(m)
            self.assertIn("nonce-%s" % m.group(1), csp)
            self.assertNotIn("__CSP_NONCE__", page)
            nonces.append(m.group(1))
        self.assertNotEqual(nonces[0], nonces[1])       # nonce 必须每响应不同

        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-src 'self'", csp)          # /pv 预览 iframe 仍需可用
        self.assertIn("img-src 'self' data:", csp)
        self.assertNotIn("https:", csp)                 # 外链图片被 CSP 挡住
        m = re.search(r'<script nonce="([a-f0-9]+)"', page)
        self.assertIsNotNone(m)
        self.assertIn("nonce-%s" % m.group(1), csp)
        self.assertNotIn("__CSP_NONCE__", page)


    def test_unauthenticated_redirects_to_login(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        no_redirect = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            no_redirect.open(base + "/", timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login?next=/")


    def test_wrong_password_is_rejected(self):
        """失败走 303（PRG）+ 一次性 flash；GET 落实 ?next=。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin", "password": "wrong-password",
            "next": "/trash",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login?next=/trash")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_flash=bad") for c in cookies))
        with opener.open(base + "/login?next=/trash", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            page = resp.read().decode("utf-8")
        self.assertIn('name="next" value="/trash"', page)
        self.assertNotIn("window.DS_SERVICE=1", page)


    def test_login_error_hint_is_one_shot(self):
        """错误提示由一次性 cookie 送到 GET；刷新（再 GET）即恢复默认。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "password": "wrong-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:
            self.assertEqual(resp.status, 200)      # 303 已跟随到 GET
            page = resp.read().decode("utf-8")
        self.assertIn("密码错误", page)
        self.assertIn("login-hint error", page)
        with opener.open(base + "/login", timeout=3) as resp:   # 模拟刷新 / F5
            page = resp.read().decode("utf-8")
        self.assertNotIn("密码错误", page)
        self.assertIn("登录后访问允许根目录", page)


    def test_login_stale_csrf_is_retryable(self):
        """CSRF 过期 → 303 回登录页，重发 token 并把提示带到 GET。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        data = urllib.parse.urlencode({
            "csrf": "stale-token", "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        opener = self._opener_no_redirect()
        req = urllib.request.Request(base + "/login", data=data, method="POST",
                                     headers={"Origin": base})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_csrf=") for c in cookies))
        self.assertTrue(any(c.startswith("peekserver_login_flash=csrf") for c in cookies))
        # 正常浏览器（跟随 303）看到的是带提示的登录页
        browser = self._opener()
        with browser.open(urllib.request.Request(
                base + "/login", data=data, method="POST",
                headers={"Origin": base}), timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("登录页已过期或浏览器未保存 Cookie", page)


    def test_login_null_origin_is_accepted(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST",
                                     headers={"Origin": "null"})
        with opener.open(req, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("window.DS_SERVICE=1", resp.read().decode("utf-8"))


    def test_login_negative_content_length_is_rejected(self):
        """缺陷态会读满 64 字节并回 303；修复后必须在读 body 前回 400。"""
        _proc, port = self._start()
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(
                b"POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: -1\r\nConnection: close\r\n\r\n" + b"x" * 64)
            sock.shutdown(socket.SHUT_WR)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        status_line = data.split(b"\r\n", 1)[0]
        self.assertIn(b" 400 ", status_line, data[:120])


    def test_logout_requires_csrf_and_clears_session(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(urllib.request.Request(base + "/logout", data=b"", method="POST"),
                        timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        body = urllib.parse.urlencode({"csrf": csrf}).encode("utf-8")
        req = urllib.request.Request(base + "/logout", data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with opener.open(req, timeout=3) as resp:
            self.assertIn("peekserver@local:~/$ <b>login</b>", resp.read().decode("utf-8"))
        opener2 = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener2.open(base + "/", timeout=3)
        self.assertEqual(ctx.exception.code, 303)


    def test_password_hash_and_verify(self):
        ds.auth_set_password(self.data, "admin", "test-password")
        self.assertIsNotNone(ds._auth_verify_user(self.data, "admin", "test-password"))
        self.assertIsNone(ds._auth_verify_user(self.data, "admin", "wrong-password"))
        self.assertIsNone(ds._auth_verify_user(self.data, "nobody", "test-password"))
        conn = sqlite3.connect(ds._peekserver_db_path(self.data))
        try:
            stored = conn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0]
        finally:
            conn.close()
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertNotIn("test-password", stored)


    def test_session_expiry_and_lockout(self):
        ds.auth_set_password(self.data, "admin", "test-password")
        user = ds._auth_verify_user(self.data, "admin", "test-password")
        token, _csrf, _expires = ds._auth_create_session(self.data, user["id"], 0.000001)
        time.sleep(0.02)
        self.assertIsNone(ds._auth_get_session(self.data, token))
        # last_seen 无读取方，登录态请求不再写 session 行
        token2, _c2, _e2 = ds._auth_create_session(self.data, user["id"], 12)
        token_hash = hashlib.sha256(token2.encode("ascii")).hexdigest()

        def last_seen():
            conn = ds._auth_connect(self.data)
            try:
                row = conn.execute(
                    "SELECT last_seen FROM sessions WHERE token_hash=?",
                    (token_hash,)).fetchone()
                return float(row["last_seen"])
            finally:
                conn.close()

        before = last_seen()
        time.sleep(0.02)
        self.assertIsNotNone(ds._auth_get_session(self.data, token2))
        self.assertEqual(last_seen(), before)
        locks = []
        for _ in range(15):
            lock = ds._auth_record_failure(self.data, "admin", 5, [900, 3600, 86400])
            if lock:
                locks.append(lock)
        self.assertEqual(locks, [900, 3600, 86400])
        self.assertGreater(ds._auth_lock_status(self.data, "admin"), 0)
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)


    def test_run_requires_admin(self):
        result = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--allow", self.root1,
             "--data-dir", self.data, "--port", "0"],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未初始化管理员", result.stderr + result.stdout)


    def test_access_log_redacts_pv_and_apps_tokens(self):
        """/pv 与 /apps 的 bearer token 不得明文进 [http] 日志。"""
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            ds._ServiceHandler.log_message(
                object(),
                '"GET /pv/1795000000.1.cmVsZQ.c2ln/r1/x.html HTTP/1.1" %s', "200")
            ds._ServiceHandler.log_message(
                object(),
                '"GET /apps/chat-demo/1795000000.abc123/static/x.js HTTP/1.1" %s',
                "200")
        err = buf.getvalue()
        self.assertNotIn("1795000000.1.cmVsZQ.c2ln", err)
        self.assertNotIn("1795000000.abc123", err)
        self.assertIn("/pv/<redacted>", err)
        self.assertIn("/apps/chat-demo/<redacted>", err)


    def test_auth_safe_next_rejects_control_chars(self):
        """登录 `next` 只允许站内单斜杠路径，控制符/反斜杠/协议一律回 "/"。

        缺陷态（旧代码）：只挡 `\\n`；`/\\t/evil.example`、`/\\r/evil.example` 在浏览器/
        代理剥离控制符后会变成 `//evil.example`，形成跨站开放重定向，旧实现原样返回。
        """
        self.assertEqual(ds._auth_safe_next("/\t/evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\r/evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("//evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\\evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\x7fevil"), "/")
        self.assertEqual(ds._auth_safe_next("http://evil.example/"), "/")
        self.assertEqual(ds._auth_safe_next(None), "/")
        # 合法站内路径原样保留（含 query）
        self.assertEqual(ds._auth_safe_next("/ok"), "/ok")
        self.assertEqual(ds._auth_safe_next("/a/b?x=1"), "/a/b?x=1")


    def test_non_ascii_credentials_do_not_reset_connection(self):
        """非 ASCII 的 CSRF/token 比较不得抛 TypeError（断连/500）。

        缺陷态（旧代码）：`hmac.compare_digest(str, str)` 只接受 ASCII；客户端发
        `csrf=%C3%A9`、`X-CSRF-Token: é`、`X-State-Epoch: é` 或非 ASCII 的 app launch
        token 签名时会抛 TypeError，异常冒泡后连接被重置（客户端看到断连）。
        """
        self._write_plugin(name="demo")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port

        # 1) 登录 POST 的 csrf 是非 ASCII：应 303 回 /login（flash=csrf），不能断连。
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            resp.read()
        body = urllib.parse.urlencode({"csrf": "é", "password": "x",
                                       "next": "/"}).encode("utf-8")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(urllib.request.Request(base + "/login", data=body,
                                               method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_flash=csrf") for c in cookies),
                        cookies)

        authed = self._login(port)
        # 2) 已登录会话带非 ASCII CSRF 打 /zip → 403（旧代码 TypeError 断连）。
        req = urllib.request.Request(
            base + "/zip", data=self._zip_form_body("é"), method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "X-CSRF-Token": "é"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            authed.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)

        # 3) 非 ASCII X-State-Epoch → 409 JSON（旧代码 TypeError 断连）。
        req = urllib.request.Request(
            base + "/hidden", data=json.dumps({"show": False}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-State-Epoch": "é"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            authed.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 409)
        payload = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("索引已过期", payload.get("error", ""))

        # 4) /apps launch token 的签名段非 ASCII → 401 页面，不得断连。
        #    （demo 是 setup 里写入的真插件；exp 远未来，只有 sig 非法。）
        req = urllib.request.Request(base + "/apps/demo/9999999999.%C3%A9/x")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 401)


    def test_access_log_redacts_percent_encoded_tokens(self):
        """token 段 percent-encode 一次不得绕过访问日志脱敏。

        缺陷态（旧代码）：脱敏正则只匹配 `[A-Za-z0-9_-]`；`/s/%41%42…`、
        `/pv/%31.%31…`、`/apps/demo/%31%32.%33%34/` 会把编码串原样落进 `[http]` 日志。
        """
        share_q = "%41" * 16
        pv_q = ".".join(["%31"] * 4)
        apps_q = "%31%32.%33%34"
        pv_sep_q = "1700000000%2E1%2EcmVs%2Esig"
        blob_q = "%41%42%43%44"
        session_q = "%41%42%43"

        def log(request_line):
            ds._ServiceHandler.log_message(object(), '"%s" %s', request_line, "200")

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            log("GET /s/" + share_q + " HTTP/1.1")
            log("GET /pv/" + pv_q + "/r1/x.html HTTP/1.1")
            log("GET /apps/demo/" + apps_q + "/static/x.js HTTP/1.1")
            log("GET /pv/" + pv_sep_q + "/r1/x.html HTTP/1.1")
            log("GET /api/plugins/demo/blob/" + blob_q + " HTTP/1.1")
            log("GET /api/plugins/demo/blob/session/" + session_q +
                "/complete HTTP/1.1")
            ds._UsbHandler.log_message(object(), '"%s" %s',
                                       "GET /pv/" + pv_sep_q + "/r1/x.html HTTP/1.1",
                                       "200")
        err = buf.getvalue()
        self.assertNotIn(share_q, err)
        self.assertNotIn(pv_q, err)
        self.assertNotIn(apps_q, err)
        self.assertNotIn(pv_sep_q, err)
        self.assertNotIn(blob_q, err)
        self.assertNotIn(session_q, err)
        self.assertIn("/s/<redacted>", err)
        self.assertIn("/pv/<redacted>", err)
        self.assertIn("/apps/demo/<redacted>", err)
        self.assertIn("/api/plugins/demo/blob/<redacted>", err)
        self.assertIn("/api/plugins/demo/blob/session/<redacted>/complete", err)


    def test_session_cookie_attributes(self):
        """/真实登录响应的 session cookie 与安全属性。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin", "password": "test-password",
            "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        session = next((c for c in cookies
                        if c.startswith(ds._SERVICE_SESSION_COOKIE + "=")), "")
        self.assertTrue(session, cookies)
        self.assertIn("HttpOnly", session)
        self.assertIn("SameSite=Strict", session)
        # HTTP 本机登录不带 Secure；HTTPS 判定走 cookie header helper。
        secure = ds._auth_cookie_header(
            ds._SERVICE_SESSION_COOKIE, "tok", 3600, True)
        insecure = ds._auth_cookie_header(
            ds._SERVICE_SESSION_COOKIE, "tok", 3600, False)
        self.assertIn("Secure", secure)
        self.assertNotIn("Secure", insecure)
        self.assertIn("HttpOnly", secure)
        self.assertIn("SameSite=Strict", secure)


    def test_write_routes_reject_foreign_origin(self):
        """/主服务写面统一拒绝跨源 Origin，而非只覆盖两条路由。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for path in ("/hidden", "/refresh", "/fs/mkdir", "/upload", "/share",
                     "/hosting/publish", "/trash/retention",
                     "/api/plugins/demo/storage", "/logout"):
            status, body = self._api(
                opener, base, path, {}, csrf,
                headers={"Origin": "https://evil.example"})
            self.assertEqual(status, 403, (path, body))
