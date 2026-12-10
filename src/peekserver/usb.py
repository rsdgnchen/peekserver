# usb.py — 网络 U 盘：挂载点门控的匿名 LAN 文件服务
# 独立 handler/server/state，**不复用 run 的 session/CSRF 认证入口**；复用
# preview/fs/upload 的单根索引与文件路由。listener 常驻，U 盘缺席时只回 503。
# 这是无鉴权面：只允许 LAN/私网绑定，写请求做 Origin/Host 校验，HTML/SVG 仍走
# /pv 沙箱，路径仍走 key/dir_id + realpath/commonpath 白名单。

import errno
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import stat
import sys
import threading
from urllib.parse import urlsplit

try:
    from .auth import _auth_audit, _csp_nonce, _login_csp
    from .config import _PEEK_VERSION, _peekserver_data_dir
    from .core import _detect_lan_ip
    from .fs import _fs_sources, _fs_write_guard, _FsError
    from .preview import (
        _bind_error_detail,
        _PreviewHandler,
        _service_refresh_files,
        _service_state,
    )
    from .routes_base import _ServiceBase
    from .routes_files import _FileRoutes
    from .service_core import _BoundedThreadingHTTPServer
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .template import _SHARE_UNLOCK_TEMPLATE
except ImportError:
    pass  # 合并模式：名字由先前拼接的模块提供


_USB_DEFAULT_PORT = 8090
_USB_MARKER = ".peekserver-usb"
_USB_POLL_DEFAULT = 1.0
_USB_RESERVE_MIN = 512 * 1024 * 1024
_USB_PSEUDO_FS = frozenset((
    "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2",
    "overlay", "squashfs", "ramfs", "autofs", "mqueue", "debugfs", "tracefs",
    "securityfs", "pstore", "bpf", "configfs", "fusectl", "hugetlbfs",
    "binfmt_misc", "nsfs", "rpc_pipefs",
))
_USB_WRITE_POST = frozenset((
    "/fs/mkdir", "/fs/newfile", "/fs/rename", "/fs/write", "/fs/copy",
    "/fs/move", "/fs/delete", "/upload", "/upload/dirs",
))


def _usb_unescape(value):
    """mountinfo 的八进制转义（空格/制表/反斜杠）。"""
    out = []
    i = 0
    raw = str(value or "")
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 3 < len(raw) and raw[i + 1:i + 4].isdigit():
            try:
                out.append(chr(int(raw[i + 1:i + 4], 8)))
                i += 4
                continue
            except ValueError:
                pass
        out.append(ch)
        i += 1
    return "".join(out)


def _usb_mounts():
    """当前挂载表（Linux /proc/self/mountinfo；其它平台返回空，由 ismount 兜底）。"""
    out = []
    try:
        handle = open("/proc/self/mountinfo", encoding="utf-8")
    except OSError:
        return out
    with handle:
        for line in handle:
            pre, sep, post = line.partition(" - ")
            if not sep:
                continue
            fields = pre.split()
            if len(fields) < 5:
                continue
            tail = post.split()
            out.append({
                "path": _usb_unescape(fields[4]),
                "opts": fields[5] if len(fields) > 5 else "",
                "fstype": tail[0] if tail else "",
                "source": _usb_unescape(tail[1]) if len(tail) > 1 else "",
            })
    return out


def _usb_mount_point(path):
    """返回该路径的挂载信息；不是挂载点返回 None。"""
    try:
        real = os.path.realpath(path)
    except OSError:
        return None
    for entry in _usb_mounts():
        if entry["path"] == real:
            return entry
    if os.path.ismount(real):
        return {"path": real, "fstype": "", "source": "", "opts": ""}
    return None


def _usb_is_pseudo(entry):
    return (entry.get("fstype") or "").lower() in _USB_PSEUDO_FS


def _usb_present(path, require_mount):
    """存在判据：目录 + （可选）真挂载点 + statvfs 可读；autofs 占位视为缺席。"""
    if not path:
        return False
    try:
        real = os.path.realpath(path)
    except OSError:
        return False
    if not os.path.isdir(real):
        return False
    if require_mount:
        entry = _usb_mount_point(real)
        if not entry or _usb_is_pseudo(entry):
            return False
    try:
        os.statvfs(real)
    except OSError:
        return False
    return True


def _usb_scan_allowed(mount_path):
    """自动寻盘只扫用户介质常驻的挂载点，跳过系统关键挂载。"""
    path = os.path.abspath(mount_path or "/")
    if path in ("/", "/boot", "/boot/firmware", "/home", "/var", "/usr",
                "/proc", "/sys", "/dev", "/run"):
        return False
    if path.startswith(("/proc/", "/sys/", "/dev/", "/boot/")):
        return False
    if path.startswith("/run/") and not path.startswith("/run/media/"):
        return False
    return True


def _usb_has_marker(mount_path):
    try:
        return os.path.isfile(os.path.join(mount_path, _USB_MARKER))
    except OSError:
        return False


def _usb_label_mounts(label):
    """按卷标找挂载点：Linux 走 /dev/disk/by-label，macOS 走 /Volumes。"""
    label = str(label or "")
    if not label:
        return []
    found = []
    if sys.platform == "darwin":
        candidate = os.path.join("/Volumes", label)
        if _usb_present(candidate, True):
            found.append(candidate)
        return found
    by_label = os.path.join("/dev/disk/by-label", label)
    try:
        device = os.path.realpath(by_label) if os.path.exists(by_label) else ""
    except OSError:
        device = ""
    for entry in _usb_mounts():
        if _usb_is_pseudo(entry):
            continue
        path = entry["path"]
        if not _usb_scan_allowed(path):
            continue
        source = entry.get("source") or ""
        same_device = False
        if device and source:
            try:
                same_device = os.path.realpath(source) == device
            except OSError:
                same_device = source == device
        if same_device or os.path.basename(path.rstrip("/")) == label:
            if _usb_present(path, True):
                found.append(path)
    return sorted(set(found))


def _usb_marker_mounts():
    """无参自动寻盘：只认挂载点根部的 `.peekserver-usb` 标记。"""
    found = []
    for entry in _usb_mounts():
        if _usb_is_pseudo(entry):
            continue
        path = entry["path"]
        if not _usb_scan_allowed(path):
            continue
        if _usb_has_marker(path) and _usb_present(path, True):
            found.append(path)
    if sys.platform == "darwin":
        for name in sorted(os.listdir("/Volumes")) if os.path.isdir("/Volumes") else ():
            path = os.path.join("/Volumes", name)
            if _usb_has_marker(path) and _usb_present(path, True):
                found.append(path)
    return sorted(set(found))


def _usb_parse_size(raw):
    if raw is None or str(raw).strip() == "":
        return None
    text = str(raw).strip().lower()
    units = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}
    mult = 1
    if text[-1:] in units:
        mult = units[text[-1:]]
        text = text[:-1]
    elif text[-2:] in ("kb", "mb", "gb", "tb"):
        mult = units[text[-2]]
        text = text[:-2]
    try:
        value = int(float(text) * mult)
    except (TypeError, ValueError):
        raise ValueError("--size 需要形如 32G / 512M 的容量")
    return max(0, value)


def _usb_space(root):
    sv = os.statvfs(root)
    return (int(sv.f_blocks) * int(sv.f_frsize),
            int(sv.f_bavail) * int(sv.f_frsize))


def _usb_usage(root):
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames
                       if not os.path.islink(os.path.join(dirpath, name))]
        for name in filenames:
            try:
                info = os.lstat(os.path.join(dirpath, name))
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _usb_capacity(size, total, free, require_mount):
    reserve = max(_USB_RESERVE_MIN, int(total * 0.05))
    base = total if require_mount else free
    cap = max(0, base - reserve)
    if size is not None:
        cap = min(cap, int(size))
    return cap


def _usb_read_only(root, requested):
    if requested:
        return True
    try:
        if not os.access(root, os.W_OK):
            return True
    except OSError:
        return True
    entry = _usb_mount_point(root)
    if entry:
        opts = (entry.get("opts") or "").split(",")
        if "ro" in opts:
            return True
    return False


def _usb_udev_unescape(name):
    """udev 的 by-label 名里空格等会写成 \\x20；还原成可显示字符串。"""
    return re.sub(r"\\x([0-9a-fA-F]{2})",
                  lambda m: chr(int(m.group(1), 16)), str(name or ""))


def _usb_volume_label(root):
    """读挂载点的文件系统卷标；读不到返回空串（调用方回退 basename）。

    Linux 走 `/dev/disk/by-label` 反查 mountinfo 的 source；macOS 用 `/Volumes/<label>`
    的 basename；Windows/纯目录没有稳定 stdlib 卷标 → 空串。**不挂载、不调外部命令**。
    """
    if sys.platform == "darwin":
        return os.path.basename(str(root).rstrip("/\\")) or ""
    entry = _usb_mount_point(root)
    source = (entry or {}).get("source") or ""
    if not source:
        return ""
    try:
        source_real = os.path.realpath(source)
    except OSError:
        source_real = source
    try:
        names = os.listdir("/dev/disk/by-label")
    except OSError:
        return ""
    for name in names:
        try:
            target = os.path.realpath(os.path.join("/dev/disk/by-label", name))
        except OSError:
            continue
        if target == source_real:
            return _usb_udev_unescape(name)
    return ""


def _usb_build_state(root, cfg):
    """构建 USB 单根服务状态；复用 `_service_state` 的文件/目录索引。"""
    read_only = _usb_read_only(root, cfg.get("read_only"))
    label = _usb_volume_label(root)
    root_name = ((cfg.get("name") or "").strip() or label
                 or os.path.basename(root.rstrip("/\\")) or root)
    roots = [{"path": root, "name": root_name, "read_only": read_only}]
    st = _service_state(roots, show_hidden=False,
                        protected_paths=[cfg.get("data_dir") or ""])
    total, free = _usb_space(root)
    used = _usb_usage(root)
    cap = _usb_capacity(cfg.get("size"), total, free, bool(cfg.get("require_mount")))
    st.update({
        "usb": True,
        "present": True,
        "service": True,
        "usb_root": root,
        "usb_host": cfg.get("host") or "",
        "usb_admin_url": cfg.get("admin_url") or "",
        "usb_read_only": read_only,
        "usb_capacity": cap,
        "usb_used": used,
        "usb_free": free,
        "data_dir": cfg.get("data_dir") or "",
        "name": root_name,
        "upload": {"max_bytes": max(0, cap - used)},
        "trash": {"retention_days": 0},
        "plugins": [],
    })
    st["pv_secret"] = secrets.token_bytes(32)
    if read_only:
        print("[usb] %s 只读（手动 --read-only 或文件系统 ro）" % root,
              file=sys.stderr, flush=True)
    return st


def _usb_update_usage(st):
    """只重算容量/已用，不重扫文件索引。"""
    try:
        total, free = _usb_space(st.get("usb_root") or "")
        used = _usb_usage(st.get("usb_root") or "")
        st["usb_free"] = free
        st["usb_used"] = used
        st["upload"]["max_bytes"] = max(0, int(st.get("usb_capacity") or 0) - used)
    except OSError:
        pass


def _usb_after_write(st):
    """写后重扫索引与用量；U 盘可能已被拔掉，任何失败都只忽略。"""
    try:
        _service_refresh_files(st, force=True)
    except Exception:
        pass
    _usb_update_usage(st)


def _usb_host_name(host_header):
    """从 Host 头取主机名（支持 [IPv6]:port）。"""
    value = str(host_header or "").strip()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 0 else ""
    return value.split(":", 1)[0]


def _usb_host_ok(handler, st):
    """Host 校验：允许 IP 字面量/localhost；域名需显式配置，挡 DNS rebinding。"""
    host = handler.headers.get("Host", "")
    if not host:
        return True
    name = _usb_host_name(host)
    if name in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        allowed = st.get("usb_allowed_hosts") or ()
        return name in allowed


def _usb_origin_ok(handler, st):
    """无鉴权写请求的 Origin 校验；缺 Origin（curl/CLI）允许，null 拒绝。"""
    origin = handler.headers.get("Origin") or handler.headers.get("Referer")
    if not origin:
        return True
    if str(origin).strip().lower() == "null":
        return False
    try:
        parsed = urlsplit(str(origin))
    except ValueError:
        return False
    if not parsed.hostname:
        return False
    return parsed.netloc == handler.headers.get("Host", "")


def _usb_absent_page(st):
    """503 复用 share 的静态终端壳；不新增模板/CSS。"""
    nonce = _csp_nonce()
    data_dir = (st or {}).get("data_dir") or ""
    accent = _accent_current(data_dir) if data_dir else _ACCENT_DEFAULT
    hint = "USB 未插入，插入后自动刷新"
    page = (_SHARE_UNLOCK_TEMPLATE
            .replace("__ACCENT__", accent or _ACCENT_DEFAULT)
            .replace("__MODE__", "share")
            .replace("__FORM_ACTION__", "#")
            .replace("__FORM_CLASS__", " static")
            .replace("__VERSION__", _PEEK_VERSION)
            .replace("__CSRF__", "")
            .replace("__NEXT__", "")
            .replace("__FIELD__", "usb")
            .replace("__INPUT_NAME__", "code")
            .replace("__INPUT_ATTRS__", 'type="text" disabled')
            .replace("__SUBMIT__", "open")
            .replace("__ENDED__", "absent")
            .replace("__FOOTER__", "no device")
            .replace("__HINT__", hint)
            .replace("__WAIT__", "0")
            .replace("__HINT_CLASS__", " error")
            .replace("__CSP_NONCE__", nonce))
    return page.encode("utf-8"), nonce


class _UsbHandler(_FileRoutes, _ServiceBase):
    """USB 匿名路由：GET 复用 preview 页面/资源；POST 复用 fs/upload 处理器。"""

    state = None

    def _usb_state(self):
        return type(self).state or {}

    def _usb_send_absent(self):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            body = json.dumps({"ok": False, "usb": "absent"}).encode("utf-8")
            self._send_bytes(body, "application/json", status=503,
                             extra={"Cache-Control": "no-store", "Retry-After": "5"})
            return
        body, nonce = _usb_absent_page(self._usb_state())
        self._send_bytes(body, "text/html; charset=utf-8", status=503, extra={
            "Cache-Control": "no-store",
            "Retry-After": "5",
            "Refresh": "5",
            "Content-Security-Policy": _login_csp(nonce),
            "X-Frame-Options": "DENY",
            "X-Robots-Tag": "noindex, nofollow",
        })

    def _usb_health(self, present):
        body = json.dumps({"ok": bool(present), "usb": "present" if present else "absent"}
                          ).encode("utf-8")
        self._send_bytes(body, "application/json", status=200 if present else 503,
                         extra={"Cache-Control": "no-store",
                                "Retry-After": "5" if not present else "0"})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        st = self._usb_state()
        if path == "/healthz":
            self._usb_health(bool(st.get("present")))
            return
        if not st.get("present"):
            self._usb_send_absent()
            return
        if not _usb_host_ok(self, st):
            self.send_error(403)
            return
        self._request_state = st
        if path.startswith("/fs/job/"):
            self._handle_job_get(path[len("/fs/job/"):])
            return
        try:
            _PreviewHandler.do_GET(self)
        except (BrokenPipeError, ConnectionResetError):
            return
        except OSError as exc:
            if exc.errno in (errno.ENODEV, errno.EIO, errno.ENOENT, errno.ENOTCONN):
                self._usb_send_absent()
                return
            raise

    do_HEAD = do_GET

    def _handle_usb_delete(self, st):
        data = self._read_json()
        files = data.get("files") or []
        dirs = data.get("dirs") or []
        try:
            sources = _fs_sources(st, files, dirs)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        root = os.path.realpath(st.get("usb_root") or "")
        done, errors = 0, []
        for src, is_dir in sources:
            name = os.path.basename(src)
            try:
                if os.path.realpath(src) == root:
                    raise _FsError(403, "不能删除 U 盘根目录")
                _fs_write_guard(st, src)
                if is_dir:
                    shutil.rmtree(src)
                else:
                    os.unlink(src)
                done += 1
                _auth_audit(st.get("data_dir"), "usb_delete", ip=self._ip(st),
                            rel=os.path.relpath(src, root), dir=bool(is_dir))
            except _FsError as exc:
                errors.append({"name": name, "status": exc.status, "error": exc.message})
            except OSError as exc:
                errors.append({"name": name, "status": 500, "error": str(exc)})
        _usb_after_write(st)
        self._send_json({"success": not errors, "done": done, "errors": errors,
                         "trash_count": 0})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        st = self._usb_state()
        if not st.get("present"):
            self._usb_send_absent()
            return
        if not _usb_host_ok(self, st) or not _usb_origin_ok(self, st):
            self.send_error(403)
            return
        self._request_state = st
        if st.get("usb_read_only") and path in _USB_WRITE_POST:
            self._send_json({"success": False, "error": "U 盘为只读模式"}, status=403)
            return
        if path == "/hidden":
            self._handle_hidden(st)
            return
        if path == "/upload/plan":
            self._handle_upload_plan(st)
            return
        if path == "/upload/dirs":
            self._handle_upload_dirs(st)
            _usb_after_write(st)
            return
        if path == "/upload":
            self._handle_upload(st)
            _usb_after_write(st)
            return
        if path == "/fs/delete":
            self._handle_usb_delete(st)
            return
        fs_handlers = {
            "/fs/mkdir": self._handle_mkdir,
            "/fs/newfile": self._handle_newfile,
            "/fs/rename": self._handle_rename,
            "/fs/write": self._handle_write,
            "/fs/copy": self._handle_copy,
            "/fs/move": self._handle_move,
        }
        handler = fs_handlers.get(path)
        if handler is not None:
            handler(st)
            _usb_after_write(st)
            return
        if path.startswith("/fs/job/") and path.endswith("/cancel"):
            self._handle_job_cancel(st, path[len("/fs/job/"):-len("/cancel")])
            return
        if path in ("/refresh", "/zip"):
            # 复用 preview 的 refresh/zip；USB 无 session/CSRF，由上面的 Origin 校验兜底。
            _PreviewHandler.do_POST(self)
            if path == "/refresh":
                _usb_update_usage(st)
            return
        self.send_error(404)

    def log_message(self, fmt, *args):
        line = fmt % args
        line = line.replace("\n", " ").replace("\r", " ")
        print("[usb-http] %s" % line, file=sys.stderr, flush=True)

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
            return
        if isinstance(exc, OSError) and exc.errno in (
                errno.ENODEV, errno.EIO, errno.ENOENT, errno.ENOTCONN,
                errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED,
                errno.ESHUTDOWN):
            return
        super().handle_error(request, client_address)


def _usb_is_public_bind(host):
    try:
        addr = ipaddress.ip_address(str(host).strip("[]"))
    except ValueError:
        return False
    return bool(addr.is_global)


def _usb_resolve(path, label, allow_plain):
    """返回 (root, reason) 或 (None, 说明)。显式路径优先。"""
    if path:
        if _usb_present(path, not allow_plain):
            return os.path.realpath(path), ""
        return None, "waiting for %s" % path
    if label:
        found = _usb_label_mounts(label)
        if len(found) == 1:
            return found[0], ""
        if len(found) > 1:
            return None, "multiple mounts labeled %s: %s" % (label, ", ".join(found))
        return None, "waiting for label %s" % label
    found = _usb_marker_mounts()
    if len(found) == 1:
        return found[0], ""
    if len(found) > 1:
        return None, "multiple marked mounts: %s" % ", ".join(found)
    return None, "waiting for a mount with %s" % _USB_MARKER


def run_usb(path=None, label=None, host=None, port=None, size=None,
            read_only=False, allow_plain_dir=False, allow_public=False,
            admin_url="", data_dir=None, name="", poll=_USB_POLL_DEFAULT):
    """前台监督进程：挂载点出现则服务，消失则 503；listener 常驻。"""
    data_dir = _peekserver_data_dir(data_dir)
    size_bytes = _usb_parse_size(size)
    bind_host = str(host or "").strip() or (_detect_lan_ip() or "127.0.0.1")
    if _usb_is_public_bind(bind_host) and not allow_public:
        raise ValueError("拒绝把无鉴权的 U 盘服务绑到公网地址 %s；确需如此加 --allow-public"
                         % bind_host)
    if bind_host in ("0.0.0.0", "::"):
        print("[usb] [WARN] 绑定所有接口：同网段任何人可读写，请用防火墙限制在 LAN",
              file=sys.stderr, flush=True)
    port = _USB_DEFAULT_PORT if port is None else int(port)
    if not 1 <= port <= 65535:
        raise ValueError("端口无效: %s" % port)
    poll = max(0.2, min(60.0, float(poll or _USB_POLL_DEFAULT)))
    cfg = {
        "size": size_bytes,
        "read_only": bool(read_only),
        "data_dir": data_dir,
        "admin_url": admin_url or "",
        "host": bind_host,
        "require_mount": not allow_plain_dir,
        "name": name or "",
    }
    state = {
        "present": False,
        "data_dir": data_dir,
        "name": name or "",
        "usb_host": bind_host,
        "usb_admin_url": admin_url or "",
        "usb_read_only": bool(read_only),
    }
    _UsbHandler.state = state
    try:
        httpd = _BoundedThreadingHTTPServer((bind_host, port), _UsbHandler)
    except OSError as exc:
        raise ValueError(_bind_error_detail(bind_host, port, exc))
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever,
                              kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    stop = threading.Event()

    def _on_signal(_signum, _frame):
        stop.set()

    old_term = signal.signal(signal.SIGTERM, _on_signal)
    old_int = signal.signal(signal.SIGINT, _on_signal)
    shown = ""
    serving = False
    try:
        print("[usb] listening on http://%s:%d/  (no auth; LAN only)" % (bind_host, port),
              file=sys.stderr, flush=True)
        if allow_plain_dir:
            print("[usb] --allow-plain-dir：普通目录也可服务", file=sys.stderr, flush=True)
        while not stop.is_set():
            root, note = _usb_resolve(path, label, allow_plain_dir)
            if root:
                if not serving or (state.get("usb_root") != root):
                    try:
                        state = _usb_build_state(root, cfg)
                        _UsbHandler.state = state
                    except Exception as exc:
                        if note != shown:
                            print("[usb] %s 不可用：%s" % (root, exc),
                                  file=sys.stderr, flush=True)
                            shown = note or str(exc)
                        stop.wait(poll)
                        continue
                    serving = True
                    total, free = _usb_space(root)
                    print("[usb] serving %s  (cap %.1f GiB, free %.1f GiB)"
                          % (root, state["usb_capacity"] / float(1024 ** 3),
                             free / float(1024 ** 3)), file=sys.stderr, flush=True)
                    if state.get("usb_read_only"):
                        print("[usb] read-only", file=sys.stderr, flush=True)
                else:
                    state["present"] = True
            else:
                if serving:
                    state["present"] = False
                    serving = False
                    print("[usb] absent：服务暂停（等待下次插入）", file=sys.stderr, flush=True)
                if note and note != shown:
                    print("[usb] %s" % note, file=sys.stderr, flush=True)
                    shown = note
            stop.wait(poll)
    finally:
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)
        try:
            httpd.shutdown()
            httpd.server_close()
        except OSError:
            pass
        print("[usb] stopped", file=sys.stderr, flush=True)
