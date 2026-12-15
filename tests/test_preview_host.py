"""预览主机/端口/SSH 隧道解析测试。"""

import contextlib
import io
import os
import shutil
import socket
import tempfile
import unittest
from unittest import mock

import peekserver as ds


class TestDisplayHostAndHostParam(unittest.TestCase):
    """：URL 显示映射（0.0.0.0 → 局域网 IP / 回退 127.0.0.1）+ host 参数。"""

    def test_specific_host_unchanged(self):
        self.assertEqual(ds._display_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(ds._display_host("10.0.1.66"), "10.0.1.66")

    def test_zero_bind_shows_lan_ip(self):
        with mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"):
            self.assertEqual(ds._display_host("0.0.0.0"), "10.0.50.74")
            self.assertEqual(ds._display_host("::"), "10.0.50.74")

    def test_zero_bind_fallback_localhost(self):
        with mock.patch.object(ds, "_detect_lan_ip", return_value=None):
            self.assertEqual(ds._display_host("0.0.0.0"), "127.0.0.1")

    def test_lan_ip_falls_back_to_interface_enumeration(self):
        """：没有默认路由/外网被墙时，**必须**靠枚举网卡拿到地址。

        修前的实现只用「UDP connect 8.8.8.8 取源地址」，那种网络下返回 None →
        `--host 0.0.0.0` 打印的 URL 回退成 127.0.0.1 → 他机连不上却看着像可用。
        """
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips",
                               return_value=["127.0.0.1", "172.17.0.1", "10.0.50.74"]):
            self.assertEqual(ds._detect_lan_ip(), "10.0.50.74")   # 私有且非容器网段

    def test_lan_ip_prefers_private_and_rejects_unusable(self):
        """私有地址优先；回环/链路本地/组播/保留一律不算可用地址。"""
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds, "_usable_lan_ip", wraps=ds._usable_lan_ip) as _u:
            for ip, ok in (("127.0.0.1", False), ("127.0.1.1", False), ("169.254.1.1", False),
                           ("0.0.0.0", False), ("224.0.0.1", False), ("::1", False),
                           ("10.0.1.5", True), ("10.1.2.3", True), ("不是IP", False)):
                self.assertEqual(ds._usable_lan_ip(ip), ok, ip)
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips", return_value=["169.254.9.9", "10.0.0.8"]):
            self.assertEqual(ds._detect_lan_ip(), "10.0.0.8")

    def test_lan_ip_none_when_nothing_usable(self):
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips", return_value=["127.0.0.1"]):
            self.assertIsNone(ds._detect_lan_ip())

    def test_iface_ips_parses_ifconfig_and_never_raises(self):
        """`ifconfig -a` 解析（macOS/老 Linux 路径）；命令缺失/超时一律空串，不抛。"""
        out = ("lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
               "\tinet 127.0.0.1 netmask 0xff000000\n"
               "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
               "\tinet 10.0.64.7 netmask 0xffffff00 broadcast 10.0.64.255\n")
        with mock.patch.object(ds, "_run_quiet", side_effect=lambda cmd: out if cmd[0] == "ifconfig" else ""):
            self.assertEqual(ds._iface_ips(), ["127.0.0.1", "10.0.64.7"])
        with mock.patch.object(ds, "_run_quiet", return_value=""):
            self.assertEqual(ds._iface_ips(), [])

    def test_detect_lan_ip_returns_local(self):
        # 真实探测不打外部包：只保证不返回 127 开头的本机地址
        ip = ds._detect_lan_ip()
        if ip is not None:
            self.assertFalse(ip.startswith("127."))

    def test_invalid_host_returns_error(self):
        res = ds.serve_preview_files(["/tmp/x.png"], host=123)
        self.assertFalse(res["success"])
        self.assertIn("无效监听地址", res["error"])


class TestSshTunnelHint(unittest.TestCase):
    """：SSH 回环预览自动生成**客户端侧** `ssh -L` 转发命令。

    三块：① `SSH_CONNECTION` 解析（取服务端字段、**不可信输入**严格校验）；
    ② 命令拼装（只在"绑回环 + 有非回环地址"时给）；③ 登录名建议值（`SUDO_USER` 优先，
    **不调 whoami**——实测 `sudo` 下 whoami 给 root，而命令要的是 SSH 登录账号）。
    """

    _ADDR = "203.0.113.9"

    def _env(self, ssh=None, user=None):
        """当前环境副本 + 覆写 SSH 相关变量（非法值也能注入，用于注入面用例）。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("SSH_CONNECTION", "SSH_TTY", "SUDO_USER", "USER", "LOGNAME")}
        if ssh is not None:
            e["SSH_CONNECTION"] = ssh
        if user is not None:
            e["SUDO_USER"] = user
        return e

    # ---- ① SSH_CONNECTION 解析 ----

    def test_server_addr_comes_from_third_field(self):
        with mock.patch.dict(os.environ, self._env("198.51.100.7 51234 203.0.113.9 22"),
                             clear=True):
            self.assertEqual(ds._ssh_connection_addr(), self._ADDR)
            self.assertEqual(ds._ssh_connection_port(), 51234)

    def test_server_addr_accepts_ipv6(self):
        with mock.patch.dict(os.environ, self._env("UNKNOWN UNKNOWN 2001:db8::7 22"),
                             clear=True):
            self.assertEqual(ds._ssh_connection_addr(), "2001:db8::7")

    def test_non_usable_server_addr_falls_back(self):
        # UNKNOWN / 回环 / 字段不足 / 非法 IP 一律 None（调用方回退网卡探测）
        for raw in ("UNKNOWN UNKNOWN UNKNOWN 22", "1.2.3.4 5 127.0.0.1 22",
                    "1.2.3.4 5 ::1 22", "1.2.3.4 5", "", "garbage"):
            with mock.patch.dict(os.environ, self._env(raw), clear=True):
                self.assertIsNone(ds._ssh_connection_addr(), raw)
        with mock.patch.dict(os.environ, self._env(None), clear=True):
            self.assertIsNone(ds._ssh_connection_addr())

    def test_usable_tunnel_addr_rejects_loopback_keeps_public(self):
        self.assertTrue(ds._usable_tunnel_addr("203.0.113.9"))
        self.assertTrue(ds._usable_tunnel_addr("10.0.0.5"))
        for bad in ("127.0.0.1", "::1", "169.254.1.1", "0.0.0.0", "not-an-ip", ""):
            self.assertFalse(ds._usable_tunnel_addr(bad), bad)

    def test_malicious_ssh_connection_cannot_inject_shell(self):
        """`SSH_CONNECTION` 是**环境注入的不可信输入**——绝不能把未校验串拼进一条
        用户会直接复制执行的命令（否则 `ssh -L ...; rm -rf ~` 这类就是命令注入）。"""
        evil = "1.2.3.4 5 '; touch /tmp/pwned; echo ' 22"
        with mock.patch.dict(os.environ, self._env(evil), clear=True):
            self.assertIsNone(ds._ssh_connection_addr())
            cmd = ds._tunnel_hint("127.0.0.1", ds._ssh_connection_addr(),
                                  ds._suggested_login_user(), 46277, "tok")
            self.assertIsNone(cmd)                          # 地址不可信 → 整条不给
            good = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277, "tok")
            self.assertNotIn("touch", good)
            self.assertNotIn(";", good.split("   #")[0])    # 命令体里没有分号注入

    # ---- ② 命令拼装 ----

    def test_command_uses_real_port_and_exit_on_forward_failure(self):
        cmd = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277)
        self.assertTrue(cmd.startswith("ssh -N -o ExitOnForwardFailure=yes "
                                       "-L 46277:localhost:46277 user@203.0.113.9"), cmd)
        # `-N` 不得配 `-f`（否则复制过去看不到任何输出，失败也无从察觉）
        self.assertNotIn(" -f", cmd)

    def test_command_skipped_when_directly_reachable_or_addr_unknown(self):
        # 直连可达（0.0.0.0 / 具体绑址）不给隧道命令——不与既有提示抢注意力
        self.assertIsNone(ds._tunnel_hint("0.0.0.0", self._ADDR, "user", 46277))
        self.assertIsNone(ds._tunnel_hint("10.0.0.7", self._ADDR, "user", 46277))
        # 没有可用地址 / 端口非法：宁可没有，也不给一条连不上的命令
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", None, "user", 46277))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", "127.0.0.1", "user", 46277))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", self._ADDR, "user", None))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 0))

    def test_command_includes_url_and_port_hint_but_user_may_be_blank(self):
        cmd = ds._tunnel_hint("::1", self._ADDR, None, 46277, "tok123")
        # user 未探到（None）：冒号前留空，命令仍可执行，用户补一个词
        self.assertIn("@203.0.113.9", cmd)
        self.assertIn("46277", cmd)
        self.assertNotIn("user", cmd)
        # token 在隧道里原样保留 → 命令里带上完整 URL，避免用户只抄 localhost 丢 token
        self.assertIn("http://127.0.0.1:46277/tok123/", cmd)

    def test_command_adds_sshd_port_hint_from_client_source_port(self):
        """sshd 监听端口从环境拿不到，但客户端源端口可作**提示**：
        非 22 时提醒用户自行加 `-p`。"""
        with mock.patch.dict(os.environ, self._env("198.51.100.7 51234 203.0.113.9 22"),
                             clear=True):
            cmd = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277)
            self.assertIn("-p", cmd)
            self.assertIn("51234", cmd)
        with mock.patch.dict(os.environ, self._env(None), clear=True):
            self.assertNotIn("-p", ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277))

    # ---- ③ 登录名建议值 ----

    def test_sudo_user_wins_over_effective_root(self):
        """实测：`user` SSH 登入后 `sudo peek` —— whoami/getpass 都给 root，
        而命令里要的是 **SSH 登录账号** user。"""
        with mock.patch.dict(os.environ, self._env(None, user="user"), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="root"):
            self.assertEqual(ds._suggested_login_user(), "user")

    def test_sudo_user_ignored_under_real_root(self):
        with mock.patch.dict(os.environ, self._env(None, user="user"), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="root"), \
             mock.patch.object(ds.os, "getuid", return_value=0):
            self.assertEqual(ds._suggested_login_user(), "root")

    def test_login_user_falls_back_and_filters_unsafe_chars(self):
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="bob"):
            self.assertEqual(ds._suggested_login_user(), "bob")
        # shell 不安全的名字（域\账号）宁可退回 None：命令照打、冒号前留空
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="DOMAIN\\bob"):
            self.assertIsNone(ds._suggested_login_user())
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="-rf"):
            self.assertIsNone(ds._suggested_login_user())


class TestPreviewHostResolution(unittest.TestCase):
    """：host 引擎自动解析矩阵——显式 > PEEK_HOST env > SSH×私网 →
    0.0.0.0 > 127.0.0.1。需要（SSH=没有本地浏览器）× 安全（私网=暴露面仅局域网）
    两个信号同时成立才默认 0.0.0.0；探测失败/非法 IP 一律保守回环；永不抛异常。"""

    def _resolve(self, explicit=None, ssh=False, ip="10.0.1.5", env=None):
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        if env:
            e["PEEK_HOST"] = env
        if ssh:
            e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value=ip):
            return ds._resolve_preview_host(explicit)

    def test_explicit_wins_over_everything(self):
        self.assertEqual(self._resolve("0.0.0.0", ssh=True), "0.0.0.0")
        self.assertEqual(self._resolve("10.0.1.9", ssh=True, env="10.0.0.1"), "10.0.1.9")

    def test_env_pins_machine_policy(self):
        self.assertEqual(self._resolve(env="127.0.0.1", ssh=True), "127.0.0.1")
        self.assertEqual(self._resolve(env="0.0.0.0"), "0.0.0.0")

    def test_ssh_private_lan_auto_exposes(self):
        # 主场景：SSH 无头盒子 × 家庭局域网 → 0.0.0.0（手机直开，ssh -L 消失）
        self.assertEqual(self._resolve(ssh=True, ip="10.0.1.5"), "0.0.0.0")
        self.assertEqual(self._resolve(ssh=True, ip="10.1.2.3"), "0.0.0.0")

    def test_local_session_stays_loopback(self):
        # 本机有浏览器，不需要暴露——最小暴露原则（私网也不自动开）
        self.assertEqual(self._resolve(ssh=False, ip="10.0.1.5"), "127.0.0.1")

    def test_ssh_public_ip_conservative(self):
        # SSH + 公网 IP（VPS）：需要但不安全 → 回环 + ssh -L 指引由调用方输出
        # （IP 选真实公网地址——RFC 5737 文档段被 ipaddress 视为 is_private）
        self.assertEqual(self._resolve(ssh=True, ip="8.8.4.4"), "127.0.0.1")

    def test_detect_failure_conservative(self):
        self.assertEqual(self._resolve(ssh=True, ip=None), "127.0.0.1")
        self.assertEqual(self._resolve(ssh=True, ip="not-an-ip"), "127.0.0.1")

    def test_serve_uses_resolved_host_end_to_end(self):
        # 端到端：SSH×私网环境下 serve → 绑定 0.0.0.0、URL 显示局域网 IPv4
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "0.0.0.0")
                self.assertIn("10.0.50.74", res["url"])
            finally:
                ds.shutdown_preview()  # 杀 daemon + 清状态（读同一 patch 后 _state_path）

    def test_serve_warns_when_lan_ip_undetectable(self):
        """：绑 0.0.0.0 却探测不到局域网 IP 时，**终端必须明确警告**。

        否则用户拿到的是一个 `http://127.0.0.1:...` 链接（看着正常），发出去别人打不开。
        警告只能写在 `--json` 的 hint 里等于没写——终端才是主路径。
        """
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.object(ds, "_detect_lan_ip", return_value=None), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0, host="0.0.0.0")
                self.assertTrue(res["success"], res)
                self.assertTrue(res["url"].startswith("http://127."), res["url"])
                self.assertIn("[WARN]", res["hint"])
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    ds.main(["serve", os.path.join(d), "--host", "0.0.0.0"])
                self.assertIn("[WARN]", err.getvalue())
                self.assertIn("127.0.0.1", out.getvalue())
            finally:
                ds.shutdown_preview()

    def test_serve_prints_tunnel_when_public_ip_guards_loopback(self):
        """ 端到端（公网机 / VPS）：SSH×公网 → 绑回环 → 连接是 127.0.0.1
        （本机浏览器打不开），故必须给出**客户端侧** `ssh -L` 命令，且地址取
        `SSH_CONNECTION` 的服务端字段（客户端刚连通过的那个，必然可达）。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY", "SUDO_USER", "USER")}
        e["SSH_CONNECTION"] = "198.51.100.7 51234 203.0.113.9 22"
        e["SUDO_USER"] = "user"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="8.8.4.4"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "127.0.0.1")
                self.assertTrue(res["url"].startswith("http://127.0.0.1:"), res["url"])
                port = res["url"].split("/")[2].split(":")[1]
                self.assertIn("ssh -N -o ExitOnForwardFailure=yes -L %s:localhost:%s "
                              "user@203.0.113.9" % (port, port), res["tunnel"])
                # 地址必须取 SSH_CONNECTION 的服务端字段，而不是网卡探测值
                self.assertNotIn("8.8.4.4", res["tunnel"])
                # CLI 契约：命令走 stderr，stdout 仍只有 URL（脚本可继续解析）
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = ds.main(["serve", d, "--ttl", "0"])
                self.assertEqual(code, 0)
                # CLI 会**替换**服务（新 token/端口），故按它自己的输出断言
                cli_url = out.getvalue().strip().splitlines()[0]
                self.assertTrue(cli_url.startswith("http://127.0.0.1:"), cli_url)
                cli_port = cli_url.split("/")[2].split(":")[1]
                self.assertIn("ssh -N -o ExitOnForwardFailure=yes -L %s:localhost:%s "
                              "user@203.0.113.9" % (cli_port, cli_port), err.getvalue())
                self.assertNotIn("ssh -N", out.getvalue())
            finally:
                ds.shutdown_preview()

    def test_serve_skips_tunnel_when_directly_reachable(self):
        """局域网直连（绑 0.0.0.0 + 私网地址）不给隧道命令：URL 本身已可达，
        再给一条 ssh 命令只会分散对暴露面的注意力。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "0.0.0.0")
                self.assertIsNone(res["tunnel"])
            finally:
                ds.shutdown_preview()
