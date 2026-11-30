#!/usr/bin/env python3
"""重启本机正在运行的 PeekServer 验收实例（按端口定位，复用原 argv）。

用法：
    python3 tools/restart_service.py --port 8080
    python3 tools/restart_service.py --port 8080 --log /tmp/peekserver-8080.log
    python3 tools/restart_service.py --port 8080 --allow /srv/files   # 没找到实例时用它拉起

为什么要有这个工具：改完代码 build 后要拉新服务验收。用 `pkill -f 'peekserver.py run'`
会误杀别的实例/别的端口（实测踩过），所以按 **端口** 从 /proc 里精确找 PID，SIGTERM 后
用同一个 argv/cwd/env 重新拉起，日志写到 `--log`（默认 /tmp/peekserver-<port>.log）。

**systemd 托管时**（PID 属于某个 *.service cgroup）：不再杀进程后另起，而是委托
`systemctl restart <unit>`，避免 unit 与工具同时拉起两个实例、争同一个端口。系统级
unit 需要 root，工具会尝试 `sudo -n systemctl restart`；没有免密 sudo 时返回 1。

退出码：0 = 新实例已就绪；1 = 没找到实例且未给 --allow、systemd 重启失败，或重启后
健康检查失败。
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request

_ENTRY_BASENAMES = {"peekserver.py", "peekserver"}


def _argv_of(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
    return argv or None


def _looks_like_run(argv):
    """argv 是否是 `peekserver ... run ...`（单文件 / 包 / console script 三种形态）。"""
    if not argv or "run" not in argv:
        return False
    try:
        idx = argv.index("run")
    except ValueError:
        return False
    head = argv[:idx]
    if not head:
        return False
    if os.path.basename(head[0]).startswith("python"):
        for part in head[1:]:
            if os.path.basename(part) in _ENTRY_BASENAMES:
                return True
        return False
    return os.path.basename(head[0]) in _ENTRY_BASENAMES


def _argv_port(argv):
    """从 argv 里取 `--port N` / `--port=N`；没有返回 None。"""
    for i, part in enumerate(argv or []):
        if part == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                return None
        if part.startswith("--port="):
            try:
                return int(part.split("=", 1)[1])
            except ValueError:
                return None
    return None


def _find_pid(port):
    """在 /proc 里找监听目标端口的 peekserver run 进程；返回 (pid, argv) 或 (None, None)。"""
    for name in sorted(os.listdir("/proc")):
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == os.getpid():
            continue
        argv = _argv_of(pid)
        if not argv or not _looks_like_run(argv):
            continue
        if _argv_port(argv) == port:
            return pid, argv
    return None, None


def _wait_exit(pid, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.05)
    return False


def _healthy(port, timeout):
    deadline = time.monotonic() + timeout
    url = "http://127.0.0.1:%d/healthz" % port
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


_SYSTEMD_UNIT_RE = re.compile(r"^[A-Za-z0-9_.@:-]+\.service$")


def _systemd_unit(pid):
    """返回 PID 所属的 leaf systemd unit（如 peekserver.service）；不在 unit 里返回 None。"""
    try:
        with open("/proc/%d/cgroup" % pid, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return None
    unit = None
    for part in text.replace("\n", "/").split("/"):
        if part.endswith(".service") and _SYSTEMD_UNIT_RE.match(part):
            unit = part
    return unit


def _restart_systemd(unit, args):
    """委托 systemctl 重启；不杀进程、不另起进程，避免双实例。"""
    cmd = ["systemctl", "restart", unit]
    if os.geteuid() != 0:
        cmd = ["sudo", "-n"] + cmd
    print("[restart] %s 由 systemd 管理，执行：%s" % (unit, " ".join(cmd)))
    try:
        proc = subprocess.run(cmd, check=False)
    except FileNotFoundError:
        print("[restart] 找不到 systemctl/sudo；请手动执行：systemctl restart %s" % unit,
              file=sys.stderr)
        return 1
    if proc.returncode != 0:
        print("[restart] systemctl restart %s 失败（退出码 %d）；需要 root 或免密 sudo"
              % (unit, proc.returncode), file=sys.stderr)
        return 1
    if not _healthy(args.port, args.wait):
        print("[restart] 健康检查失败（%ss）：journalctl -u %s -n 50"
              % (args.wait, unit), file=sys.stderr)
        return 1
    print("[restart] OK：%s 已重启，http://127.0.0.1:%d/" % (unit, args.port))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="重启本机 PeekServer 验收实例")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--log", default=None, help="日志文件（默认 /tmp/peekserver-<port>.log）")
    parser.add_argument("--wait", type=float, default=8.0, help="等待健康检查的秒数")
    parser.add_argument("--allow", action="append", default=None,
                        help="没找到运行实例时，用这些允许根拉起（可重复）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="--allow 回退拉起时的监听地址（默认 127.0.0.1）")
    parser.add_argument("--data-dir", default=None,
                        help="--allow 回退拉起时的数据目录（默认沿用 XDG；多实例时务必指定）")
    args = parser.parse_args(argv)

    pid, old_argv = _find_pid(args.port)
    if pid is not None:
        unit = _systemd_unit(pid)
        if unit:
            return _restart_systemd(unit, args)
    cwd, env = None, None
    if pid is not None:
        try:
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            cwd = None
        try:
            with open("/proc/%d/environ" % pid, "rb") as fh:
                env = dict(part.split(b"=", 1) for part in fh.read().split(b"\0")
                           if b"=" in part)
                env = {k.decode("utf-8", "replace"): v.decode("utf-8", "replace")
                       for k, v in env.items()}
        except OSError:
            env = None
        print("[restart] 停止旧实例 pid=%d: %s" % (pid, " ".join(old_argv)))
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            print("[restart] 无法停止 pid=%d：%s（用同一用户运行？）" % (pid, exc),
                  file=sys.stderr)
            return 1
        if not _wait_exit(pid, 5):
            print("[restart] pid=%d 未在 5s 内退出，SIGKILL" % pid, file=sys.stderr)
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            _wait_exit(pid, 2)
        new_argv = old_argv
    else:
        if not args.allow:
            print("[restart] 端口 %d 上没找到运行中的 peekserver；"
                  "用 --allow DIR 指定允许根以拉起新实例" % args.port, file=sys.stderr)
            return 1
        new_argv = [sys.executable, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "peekserver.py"), "run"]
        for allow in args.allow:
            new_argv += ["--allow", allow]
        new_argv += ["--host", args.host, "--port", str(args.port)]
        if args.data_dir:
            new_argv += ["--data-dir", args.data_dir]

    log_path = args.log or "/tmp/peekserver-%d.log" % args.port
    os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
    log_fh = open(log_path, "ab")
    try:
        proc = subprocess.Popen(new_argv, cwd=cwd or None, env=env,
                                stdout=log_fh, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    finally:
        log_fh.close()
    print("[restart] 新实例 pid=%d，日志 %s" % (proc.pid, log_path))
    if not _healthy(args.port, args.wait):
        print("[restart] 健康检查失败（%ss）：%s" % (args.wait, log_path), file=sys.stderr)
        return 1
    print("[restart] OK：http://127.0.0.1:%d/" % args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
