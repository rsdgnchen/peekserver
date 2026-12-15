"""预览按需服务生命周期测试。"""

import contextlib
import io
import os
import socket
import subprocess
import sys
import time
import unittest
from unittest import mock

import peekserver as ds
from tests.helpers import (
    PreviewServerTestCase,
    _png_bytes,
)


class TestPreviewSweep(PreviewServerTestCase):
    """启动清扫： 追记——清死进程/过期/未完成 spawn 残留；活跃预览不动。"""

    def test_sweep_clears_dead_pid(self):
        ds._write_state({"stage": "ready", "token": "x", "pid": 999999999,
                         "port": 1, "files": [], "expires": None})
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_kills_expired_alive(self):
        # 真实 daemon + 把过期时间改到过去 → sweep 击杀 + 清状态
        p = self._write("a.png", _png_bytes())
        ds.serve_preview_files([p], ttl_minutes=0)
        st = ds._read_state()
        st["expires"] = time.time() - 10
        ds._write_state(st)
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_keeps_active(self):
        p = self._write("a.png", _png_bytes())
        ds.serve_preview_files([p], ttl_minutes=0)
        ds.preview_sweep()
        self.assertTrue(ds.preview_active())

    def test_sweep_reaps_orphan_without_state_file(self):
        """：状态文件丢失后，孤儿 daemon 由 `sweep` 的进程扫描收掉
        （旧实现只看状态文件那一个 pid，这类进程只能等 TTL）。"""
        script = ds._script_path()
        if not script or not os.path.isdir("/proc"):
            self.skipTest("需要 /proc 与 peek 单文件入口")
        # 会收掉**本机所有** peek daemon（被测语义如此），已有别人的预览在跑就不冒险
        foreign = ds._find_preview_daemons()
        if foreign:
            self.skipTest("本机已有 %d 个 peek daemon 在跑，跳过以免误杀" % len(foreign))
        cfg = os.path.join(self._tmp.name, "orphan.json")
        ds._write_state_at(cfg, {"stage": "starting", "token": "orphan",
                                 "files": [self._write("orphan-src.png", _png_bytes())]})
        proc = subprocess.Popen([sys.executable, script, "daemon", cfg],
                                start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(self._wait_state(cfg, "ready", 20),
                            "孤儿 daemon 未就绪：%s" % (ds._read_state_at(cfg),))
            self.assertIsNone(ds._read_state(), "前置：本测试的会话状态文件不存在")
            res = ds.preview_sweep()
            self.assertIn(proc.pid, res["killed"])
            self.assertEqual(res["remaining"], [])
            self.assertEqual(ds._find_preview_daemons(), [])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)

    def test_sweep_clears_starting_stale(self):
        """陈旧（mtime 超出握手窗口）的 starting 残留才清扫（B65 收窄口径）。"""
        ds._write_state({"stage": "starting", "token": "x"})
        old_ts = time.time() - 3600
        os.utime(ds._state_path(), (old_ts, old_ts))
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_keeps_fresh_starting(self):
        """B65（评审）：刚写入的 starting（并发 serve 正在启动）不得被清掉，
        否则启动方轮询不到 ready、握手超时后杀掉自己刚起的 daemon。"""
        ds._write_state({"stage": "starting", "token": "x"})
        ds.preview_sweep()
        # 未被清扫（preview_active 只认 ready，故直接看状态文件是否还在）
        st = ds._read_state()
        self.assertIsNotNone(st)
        self.assertEqual(st.get("stage"), "starting")

    def test_sweep_fresh_starting_skips_orphan_kill(self):
        """新鲜 starting 期间 sweep 不得把刚 spawn 的 daemon 当孤儿杀掉。

        缺陷态（旧代码）：orphans 在判断状态的 mtime 之前就按“进程表减去 state.pid”
        算出；starting 状态还没有 pid，刚起的 daemon 会被误杀。
        """
        ds._write_state({"stage": "starting", "token": "x"})
        with mock.patch.object(ds, "_find_preview_daemons",
                               return_value=[424242]) as find:
            with mock.patch.object(ds, "_kill_daemons") as kill:
                res = ds.preview_sweep()
        self.assertEqual(res.get("orphans"), 0)
        self.assertEqual(res.get("killed"), [])
        kill.assert_not_called()
        self.assertFalse(find.called, "新鲜 starting 不应扫描孤儿 daemon")

    def test_preview_server_uses_bounded_http_server(self):
        """serve 预览也必须使用有界连接槽 server。"""
        p = self._write("a.png", _png_bytes())
        srv = ds._PreviewServer()
        try:
            srv.start([p], ttl_minutes=0)
            self.assertIsInstance(srv._httpd, ds._BoundedThreadingHTTPServer)
        finally:
            srv.close()


class TestPreviewPidIdentity(unittest.TestCase):
    """B58（评审）：杀预览 daemon 前核对身份，防 pid 复用误杀无关进程。"""

    def test_current_pid_is_not_preview_daemon(self):
        self.assertFalse(ds._pid_is_preview_daemon(os.getpid()))

    def test_unreadable_proc_falls_back_to_true(self):
        """非 Linux（无 /proc）或读取失败 → 保持原回收行为（返回 True）。"""
        with mock.patch("builtins.open", side_effect=OSError):
            self.assertTrue(ds._pid_is_preview_daemon(1234))

    def test_daemon_argv_predicate_matches_only_real_daemon(self):
        """ 收窄判据：只认「py + 入口 + daemon + 配置文件」的位置形态。

        初版按"末参数 basename 是 `.preview.json`"判，结果测试隔离出的状态文件叫
        `preview.json` 时**连自己的 daemon 都不杀**（真机教训）——故改用**位置**判据，
        并刻意不看配置文件名。
        """
        self.assertTrue(ds._is_preview_daemon_argv(
            ["/usr/bin/python3", "/home/x/peekserver.py", "daemon", "/tmp/iso/preview.json"]))
        self.assertTrue(ds._is_preview_daemon_argv(
            ["/usr/bin/python3", "-m", "peekserver", "daemon", "/tmp/x/.preview.json"]))
        # 否定集：无关程序、构建脚本里作为路径段出现的 daemon、缺参/多参、裸 daemon
        for argv in (
            ["/usr/bin/python3", "-m", "dsh", "web"],              # 无关
            ["/bin/bash", "./build.sh", "src/peekserver/daemon", "x"],   # 路径段，不在子命令位
            ["daemon"],                                            # 裸 daemon
            ["/usr/bin/python3", "peekserver.py", "daemon", "a.json", "extra"],   # 多参
            ["/usr/bin/python3", "peekserver.py", "daemon"],             # 缺配置
            ["/usr/bin/python3", "/opt/ds/ds.py", "--preview-daemon", "/tmp/c.json"],  # ds 旧形态
        ):
            self.assertFalse(ds._is_preview_daemon_argv(argv), argv)

    def test_shutdown_skips_kill_for_foreign_pid(self):
        with mock.patch.object(ds, "_read_state", return_value={"pid": 999999}), \
             mock.patch.object(ds, "_pid_is_preview_daemon", return_value=False), \
             mock.patch.object(ds.os, "kill") as kill, \
             mock.patch.object(ds, "_clear_state"):
            ds.shutdown_preview()
        kill.assert_not_called()


class TestPreviewStateUnit(PreviewServerTestCase):
    """状态文件读写/pid 存活等纯逻辑。"""

    def test_state_roundtrip(self):
        ds._write_state({"stage": "ready", "pid": 1, "token": "t"})
        self.assertEqual(ds._read_state()["token"], "t")
        ds._clear_state()
        self.assertIsNone(ds._read_state())

    def test_pid_alive_false(self):
        self.assertFalse(ds._pid_alive(None))
        self.assertFalse(ds._pid_alive(999999999))


class TestServePort(PreviewServerTestCase):
    """：`--port` / `PEEK_PORT` 固定监听端口 + 暴露时的安全组提醒。

    动机：云厂商安全组按端口放行，而旧版每 `serve` 一次就换一次内核临时口——规则每次失效。
    纪律：**越界/非法端口启动即报错，绝不静默退回随机**（静默换口会让安全组规则再次悄悄
    失效）；固定口被占时给可操作文案而不是裸 `Address already in use`。
    """

    def _dir_with_file(self):
        d = os.path.join(self._tmp.name, "d")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        return d

    @staticmethod
    def _free_port():
        """借内核拿一个当前空闲的端口号（绑 0 后立即释放）——测试不写死端口号。"""
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_fixed_port_binds_and_is_reported(self):
        d = self._dir_with_file()
        port = self._free_port()
        res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(res["success"], res)
        self.assertEqual(res["port"], port)
        self.assertTrue(res["url"].startswith("http://127.0.0.1:%d/" % port), res["url"])
        # 真能打开（不只是返回体自报）
        with self._urlopen(self._url(res)) as r:
            self.assertEqual(r.status, 200)

    def test_fixed_port_in_use_reports_actionable_error(self):
        """固定口被占：必须点明病因与下一步，不让用户面对裸 errno 去猜。

        用**非 peek 的**占用者（真 socket），避免被"替换语义"（serve 会先关掉自己的
        旧 daemon）掩盖——替换语义下的同口重启是允许的（见下一条）。
        """
        d = self._dir_with_file()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        try:
            res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
            self.assertFalse(res["success"], res)
            self.assertEqual(res.get("error_kind"), "input")
            self.assertIn("已被占用", res["error"])
            self.assertIn("--port", res["error"])
            self.assertEqual(res["error"].count("启动预览服务失败"), 0)  # CLI 层才加前缀
        finally:
            s.close()

    def test_restart_on_same_fixed_port_replaces_old_daemon(self):
        """同口重跑 = 替换语义（不是 bug）：serve 先关旧 daemon 并等它退净，再绑同口。"""
        d = self._dir_with_file()
        port = self._free_port()
        first = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(first["success"], first)
        second = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(second["success"], second)
        self.assertEqual(second["port"], port)

    def test_invalid_port_fails_fast_instead_of_falling_back(self):
        """越界端口**启动即报错**（不静默退回随机）——静默换口会让安全组规则悄悄失效。"""
        for bad in (70000, -1, 65536):
            with self.assertRaises(ValueError) as cm:
                ds._resolve_serve_port(bad)
            self.assertIn("无效端口", str(cm.exception))
        # 非 int（argparse 只把合法整数喂进来；这里防御直接调用方）
        self.assertRaises(ValueError, ds._resolve_serve_port, "abc")

    def test_port_precedence_and_env_fallback(self):
        # PEEK_PORT 是**导入期常量**（config.py 在 import 时读环境）——故用 patch.object
        # 钉住它，而不是 patch.dict（改 os.environ 不会回写到常量上，实测踩过）。
        self.assertEqual(ds._resolve_serve_port(12345), 12345)   # 显式最高
        self.assertEqual(ds._resolve_serve_port(0), 0)           # 0=内核分配，合法
        with mock.patch.object(ds, "PEEK_PORT", 12346):
            self.assertEqual(ds._resolve_serve_port(None), 12346)        # env 兜底
            self.assertEqual(ds._resolve_serve_port(12345), 12345)       # 显式压过 env
        with mock.patch.object(ds, "PEEK_PORT", "abc"):
            self.assertRaises(ValueError, ds._resolve_serve_port, None)  # env 写错也报错

    def test_peek_port_env_works_in_real_subprocess(self):
        """环境变量这条链路必须用**真子进程**验：`PEEK_PORT` 由 config.py 在 import 时读取。"""
        d = self._dir_with_file()
        port = self._free_port()
        env = dict(os.environ, PEEK_PORT=str(port))
        try:
            proc = subprocess.run(
                [sys.executable, ds._script_path(), "serve", d, "--ttl", "0",
                 "--host", "127.0.0.1"],
                capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(":%d/" % port, proc.stdout)
        finally:
            ds.shutdown_preview()   # 子进程起的 daemon：本进程按 patch 后的状态文件收掉

    def test_cli_port_contract_and_sg_hint(self):
        """CLI 契约：`--port` 透传 + 绑非回环时提示安全组要放行的端口（走 stderr）。"""
        d = self._dir_with_file()
        port = self._free_port()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ds.main(["serve", d, "--ttl", "0", "--host", "0.0.0.0",
                            "--port", str(port)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn(":%d/" % port, out.getvalue())
        self.assertIn("安全组", err.getvalue())
        self.assertIn(str(port), err.getvalue())
        # 语法错误（越界端口）走失败路径，且 stdout 不放 URL
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = ds.main(["serve", d, "--port", "70000"])
        self.assertEqual(code2, 1)
        self.assertIn("无效端口", err2.getvalue())
        self.assertEqual(out2.getvalue(), "")

    def test_no_sg_hint_for_loopback_binding(self):
        d = self._dir_with_file()
        port = self._free_port()
        res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(res["success"], res)
        self.assertIsNone(res["sg_hint"])       # 回环 = 无暴露面，不提示安全组
