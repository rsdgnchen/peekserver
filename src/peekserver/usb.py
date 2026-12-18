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
import socket
import stat
import subprocess
import sys
import threading
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import urlsplit

try:
    from .auth import _auth_audit, _csp_nonce, _login_csp
    from .config import _PEEK_VERSION, _peekserver_data_dir
    from .core import (
        _STATE_LOCK,
        _USB_MARKER,
        _BoundedThreadingHTTPServer,
        _detect_lan_ip,
        _redact_access_log,
    )
    from .fs import _FS_JOBS, _FS_JOBS_LOCK, _fs_sources, _fs_write_guard, _FsError
    from .preview import (
        _PreviewHandler,
    )
    from .preview_serve import _bind_error_detail
    from .preview_service import _service_refresh_files, _service_state
    from .preview_state import _client_files_snapshot
    from .routes_base import _ServiceBase
    from .routes_files import _FileRoutes
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .template import _SHARE_UNLOCK_TEMPLATE, _render_placeholders
except ImportError:
    pass  # 合并模式：名字由先前拼接的模块提供


_USB_DEFAULT_PORT = 8090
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
    "/fs/move", "/fs/delete", "/upload", "/upload/dirs", "/hidden",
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
                "dev": fields[2], "subroot": fields[3],
                "opts": fields[5] if len(fields) > 5 else "",
                "fstype": tail[0] if tail else "",
                "source": _usb_unescape(tail[1]) if len(tail) > 1 else "",
            })
    return out


def _usb_mount_point(path):
    """返回该路径的挂载信息；不是挂载点返回 None。

    systemd/udisks 的 automount（如 `/run/media/<卷标>`）会先在挂载点挂一个
    autofs 占位、再把真文件系统**叠在上面**，于是 mountinfo 里同一路径有两条
    （autofs 在前、真 FS 在后，后者 parent 是前者）。旧实现返回**第一条**匹配，
    拿到 autofs → 被 `_usb_present()` 判成“缺席”，真机上自动寻盘 / `--label` /
    显式路径三条路会一起失效（loop 测试盘没有 automount，故  真机验收未暴露）。
    现在优先返回**最上层（最后出现）的非伪文件系统**；只有伪条目时原样返回，
    让“automount 占位视为缺席”的门控语义保持不变。
    """
    try:
        real = os.path.realpath(path)
    except OSError:
        return None
    matches = [entry for entry in _usb_mounts() if entry["path"] == real]
    for entry in reversed(matches):
        if not _usb_is_pseudo(entry):
            return entry
    if matches:
        return matches[-1]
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
                        protected_paths=[cfg.get("data_dir") or ""], usb=True)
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
        # 配额预留与 job 完成后的用量回调（异步复制用）。
        "usb_reserved": 0,
        "usb_quota_lock": threading.Lock(),
    })
    if cfg.get("allow_eject") and cfg.get("require_mount"):
        target = _usb_target(root)
        if target:
            st["usb_target"] = target
            st["usb_eject_token"] = secrets.token_urlsafe(24) if shutil.which("udisksctl") else "disabled"
    st["usb_usage"] = lambda: _usb_usage(st.get("usb_root") or "")
    st["usb_after_write"] = lambda: _usb_after_write(st)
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
        st["upload"]["max_bytes"] = max(
            0, int(st.get("usb_capacity") or 0) - used
            - int(st.get("usb_reserved") or 0))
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
    """从 Host 头取主机名（支持 [IPv6]:port），严格拒绝多余冒号/非法端口。

    旧实现只取首冒号前段，`<ip>:<port>:evil` 会被当成合法 IP；无/空 Host
    也直接放行。浏览器正常请求构造不出这些形态，但匿名面不应把校验建立在
    “客户端会按规范发送”的假设上。
    """
    value = str(host_header or "").strip()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        if end <= 0:
            return ""
        name = value[1:end]
        rest = value[end + 1:]
        if rest:
            if not rest.startswith(":"):
                return ""
            port = rest[1:]
            if not port.isdigit() or not 1 <= int(port) <= 65535:
                return ""
        return name
    if value.count(":") > 1:
        return ""
    name, sep, port = value.partition(":")
    if not name:
        return ""
    if sep and (not port.isdigit() or not 1 <= int(port) <= 65535):
        return ""
    return name


def _usb_host_ok(handler, st):
    """Host 校验：允许 IP 字面量/localhost；域名需显式配置，挡 DNS rebinding。"""
    values = handler.headers.get_all("Host") or []
    if len(values) != 1:
        return False
    host = values[0]
    name = _usb_host_name(host)
    if not name:
        return False
    if name in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        allowed = st.get("usb_allowed_hosts") or ()
        return name in allowed


def _usb_origin_ok(handler, st):
    """无鉴权写请求的 Origin 校验；缺 Origin（curl/CLI）允许，null 拒绝。

    额外要求 http/https 绝对 Origin，拒绝 `//host` 这种无 scheme 形式与
    userinfo；仍比较完整 netloc（含端口）与 Host。
    """
    origin = handler.headers.get("Origin") or handler.headers.get("Referer")
    if not origin:
        return True
    raw = str(origin).strip()
    if raw.lower() == "null":
        return False
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if not parsed.hostname:
        return False
    try:
        parsed.port  # 非法端口在 urlsplit 访问时抛 ValueError
    except ValueError:
        return False
    return parsed.netloc.lower() == str(handler.headers.get("Host", "")).lower()


def _usb_sys_value(path, key):
    with open(os.path.join(path, key), encoding="ascii") as f:
        return f.read().strip()


def _usb_target(root):
    """仅接受直接挂载的 Linux USB 可移除块设备。diskseq 区分复用同名节点的新盘。"""
    try:
        entry = _usb_mount_point(root)
        if not entry or entry.get("subroot") != "/" or not _usb_scan_allowed(root):
            return None
        part = os.path.realpath(entry["source"])
        info = os.stat(part)
        if not stat.S_ISBLK(info.st_mode) or info.st_rdev != os.stat(root).st_dev:
            return None
        node = os.path.realpath("/sys/dev/block/%d:%d" %
                                (os.major(info.st_rdev), os.minor(info.st_rdev)))
        disk = os.path.dirname(node) if os.path.exists(node + "/partition") else node
        if not re.search(r"/usb[0-9]+/", disk) or _usb_sys_value(disk, "removable") != "1":
            return None
        seq = _usb_sys_value(disk, "diskseq")
        if seq.isdigit() and part == "/dev/" + os.path.basename(node):
            return part, "/dev/" + os.path.basename(disk), disk, seq
    except OSError:
        pass
    return None


def _usb_disk_idle(target, root):
    """卸载前只允许本挂载，断电前不允许任何挂载。拒绝设备映射与交换分区。"""
    _, _, disk, seq = target
    try:
        nodes = [disk] + [item.path for item in os.scandir(disk)
                          if os.path.isfile(item.path + "/partition")]
        if any(os.listdir(node + "/holders") for node in nodes):
            return False
        devices = {_usb_sys_value(node, "dev") for node in nodes}
        mounts = _usb_mounts()
        if not mounts or [m["path"] for m in mounts if m["dev"] in devices] != (
                [root] if root else []):
            return False
        with open("/proc/swaps", encoding="utf-8") as swaps:
            next(swaps, None)
            for line in swaps:
                if os.path.realpath(_usb_unescape(line.split()[0])) in {
                        "/dev/" + os.path.basename(n) for n in nodes}:
                    return False
        return _usb_sys_value(disk, "diskseq") == seq
    except OSError:
        return False


def _usb_udisks(action, device):
    try:
        proc = subprocess.run(["udisksctl", action, "--no-user-interaction", "-b", device],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, timeout=45)
        if proc.returncode:
            print("[usb] %s: %s" % (action, proc.stderr.decode("utf-8", "replace").strip()),
                  file=sys.stderr, flush=True)
            if b"NotAuthorized" in proc.stderr:
                return None
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _usb_eject(st):
    root, target = st["usb_root"], st["usb_target"]
    if not target or _usb_target(root) != target or not _usb_disk_idle(target, root):
        return 409, "设备已变化或整盘仍被占用，请检查其他分区"
    # 正常卸载由内核完成写回；不使用 force/lazy，也不在卸载后访问挂载目录。
    result = _usb_udisks("unmount", target[0])
    if result is None:
        st["usb_eject_token"] = "denied"
        return 403, "UDisks 拒绝卸载，请检查服务账户权限，暂勿拔出"
    if not result:
        return 409, "卸载失败，请检查占用和 UDisks 权限，暂勿拔出"
    st["present"] = False
    if not _usb_disk_idle(target, None) or not _usb_udisks("power-off", target[1]):
        st["usb_power_failed"] = True
        return 503, "已卸载但未确认断电，暂勿拔出，请在主机检查"
    st["usb_safe"] = True
    return 200, ""


def _usb_absent_page(st):
    """503 复用 share 的静态终端壳；不新增模板/CSS。"""
    nonce = _csp_nonce()
    data_dir = (st or {}).get("data_dir") or ""
    accent = _accent_current(data_dir) if data_dir else _ACCENT_DEFAULT
    hint = "USB 未插入，插入后自动刷新"
    safe = (st or {}).get("usb_safe")
    if safe:
        hint = "可以安全拔出 U 盘，重新插入后自动刷新"
    elif (st or {}).get("usb_power_failed"):
        hint = "未确认断电，暂勿拔出，请在主机检查"
    page = _render_placeholders(_SHARE_UNLOCK_TEMPLATE, {
        "__ACCENT__": accent or _ACCENT_DEFAULT,
        "__MODE__": "share",
        "__FORM_ACTION__": "#",
        "__FORM_CLASS__": " static",
        "__VERSION__": _PEEK_VERSION,
        "__CSRF__": "",
        "__NEXT__": "",
        "__FIELD__": "usb",
        "__INPUT_NAME__": "code",
        "__INPUT_ATTRS__": 'type="text" disabled',
        "__SUBMIT__": "open",
        "__ENDED__": "safe to remove" if safe else "absent",
        "__FOOTER__": "ejected" if safe else "no device",
        "__HINT__": hint,
        "__WAIT__": "0",
        "__HINT_CLASS__": "" if safe else " error",
        "__CSP_NONCE__": nonce,
    })
    return page.encode("utf-8"), nonce


def _usb_drop_index_subtree(st, path):
    """删除目录后从内存索引移除整棵子树（含已加载的子孙）。

    `_service_refresh_files(force=True)` 只重扫根 + loaded_dirs，不会清理已删除
    父目录下残留的 dir_paths/dirs/file_meta；只重建 epoch 又会让旧页面 key 失效。
    这里只做定向清理，随后 `_usb_after_write` 再刷新根与用量。
    """
    try:
        target = os.path.realpath(path)
    except OSError:
        return

    def under(value):
        try:
            return os.path.commonpath([target, os.path.realpath(value)]) == target
        except (OSError, ValueError):
            return False

    with _STATE_LOCK:
        files_map = st.get("files") or {}
        gone = set()
        for key, value in list(files_map.items()):
            if under(value):
                gone.add(key)
                files_map.pop(key, None)
                for name in ("names", "file_meta", "by_abspath"):
                    (st.get(name) or {}).pop(value, None)
        if gone:
            raw = st.get("raw_map") or {}
            for raw_key, file_key in list(raw.items()):
                if file_key in gone:
                    raw.pop(raw_key, None)
        dir_paths = st.get("dir_paths") or {}
        dir_ids = st.get("dir_ids") or {}
        for did, value in list(dir_paths.items()):
            if under(value):
                dir_paths.pop(did, None)
                dir_ids.pop(value, None)
        for value in list(dir_ids.keys()):
            if under(value):
                dir_ids.pop(value, None)
        dirs = st.get("dirs") or {}
        for parent in list(dirs.keys()):
            if under(parent):
                dirs.pop(parent, None)
                continue
            recs = [rec for rec in dirs[parent]
                    if not under(rec.get("path") or "")]
            if len(recs) != len(dirs[parent]):
                dirs[parent] = recs
        for name in ("loaded_dirs", "dir_sig"):
            mapping = st.get(name) or {}
            for value in list(mapping.keys()):
                if under(value):
                    mapping.pop(value, None)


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

    _gate = threading.Lock()
    _active = 0
    _ejecting = False

    def _dispatch_usb(self, handler):
        cls = type(self)
        with cls._gate:
            blocked = cls._ejecting
            if not blocked:
                cls._active += 1
        if blocked:
            self._send_json({"success": False, "error": "正在弹出"}, status=503)
            return
        try:
            handler()
        finally:
            with cls._gate:
                cls._active -= 1

    def do_GET(self):
        self._dispatch_usb(self._usb_get)

    def do_POST(self):
        self._dispatch_usb(self._usb_post)

    def _handle_eject(self, st):
        token = st.get("usb_eject_token")
        if (not token or token in ("disabled", "denied") or not self.headers.get("Origin")
                or self.headers.get("X-USB-Eject") != token):
            self.send_error(403)
            return
        cls = type(self)
        with cls._gate, _FS_JOBS_LOCK:
            busy = (cls._active != 1 or cls.state is not st or not st.get("present")
                    or any(not j.get("finished") for j in _FS_JOBS.values()))
            if not busy:
                cls._ejecting = True
        if busy:
            self._send_json({"success": False, "error": "设备忙，请等待文件操作完成"}, status=409)
            return
        try:
            code, error = _usb_eject(st)
        finally:
            with cls._gate:
                cls._ejecting = False
        self._send_json({"success": code == 200, "error": error, "denied": code == 403},
                        status=code)

    def _usb_get(self):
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
        removed_dirs = []
        for src, is_dir in sources:
            name = os.path.basename(src)
            try:
                if os.path.realpath(src) == root:
                    raise _FsError(403, "不能删除 U 盘根目录")
                _fs_write_guard(st, src)
                if is_dir:
                    shutil.rmtree(src)
                    removed_dirs.append(src)
                else:
                    os.unlink(src)
                done += 1
                _auth_audit(st.get("data_dir"), "usb_delete", ip=self._ip(st),
                            rel=os.path.relpath(src, root), dir=bool(is_dir))
            except _FsError as exc:
                errors.append({"name": name, "status": exc.status, "error": exc.message})
            except OSError as exc:
                errors.append({"name": name, "status": 500, "error": str(exc)})
        for path in removed_dirs:
            _usb_drop_index_subtree(st, path)
        _usb_after_write(st)
        self._send_json({"success": not errors, "done": done, "errors": errors,
                         "trash_count": 0})

    def _handle_usb_refresh(self, st):
        """USB 的 `/refresh`：手动刷新（`?full=1`，客户端写后 rescan 也带）直接回全量索引。

        写处理器在回响应前已经 `_usb_after_write()` eager 刷过索引（`GET /`、
        `/ls`、`/zip` 依赖它最新），因此客户端随后的 `/refresh?full=1` 若沿用
        `_service_refresh_files()` 的前后签名比较，`_index_sig()` 恒等 → `changed:false`
        → 前端按  快路径忽略，删除/新建/上传后列表要整页刷新才更新（真机反馈
        「删除不会自动更新」）。这里把手动刷新的语义定为「给我当前索引」；5s 轮询
        （无 `full`）仍走签名快路径，未变化不传全量。
        """
        self._drain_body()  # service/preview 两个分支都在这里汇合，不读会 RST
        query = _parse_qs(urlsplit(self.path).query)
        full = (query.get("full") or [""])[0].lower() in ("1", "true", "yes")
        since = None
        raw_since = (query.get("since") or [""])[0]
        if raw_since:
            try:
                since = int(raw_since)
            except ValueError:
                since = None
        if full:
            _service_refresh_files(st, force=True)
            changed = True
        else:
            _added, scan_changed = _service_refresh_files(st, force=False)
            changed = bool(scan_changed)
        with _STATE_LOCK:
            rev = int(st.get("index_rev") or 0)
        if since is not None and since != rev:
            changed = True
        if not changed:
            self._send_json({"success": True, "changed": False,
                             "trash_count": 0, "rev": rev})
            return
        _usb_update_usage(st)
        files, rev = _client_files_snapshot(st)
        with _STATE_LOCK:
            dirs = [rec for recs in list((st.get("dirs") or {}).values())
                    for rec in list(recs)]
        self._send_json({"success": True, "changed": True, "rev": rev,
                         "files": files, "dirs": dirs,
                         "trash_count": 0})

    def _usb_post(self):
        path = self.path.split("?", 1)[0]
        st = self._usb_state()
        if not st.get("present"):
            self._usb_send_absent()
            return
        if not _usb_host_ok(self, st) or not _usb_origin_ok(self, st):
            self.send_error(403)
            return
        self._request_state = st
        if path == "/usb/eject":
            self._handle_eject(st)
            return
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
        if path == "/refresh":
            # 手动刷新必须回全量（写处理器 eager refresh 会让签名比较恒等）。
            self._handle_usb_refresh(st)
            return
        if path == "/zip":
            # 复用 preview 的 zip；USB 无 session/CSRF，由上面的 Origin 校验兜底。
            _PreviewHandler.do_POST(self)
            return
        self.send_error(404)

    def log_message(self, fmt, *args):
        line = fmt % args
        line = line.replace("\n", " ").replace("\r", " ")
        line = _redact_access_log(line)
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


def _usb_is_wildcard_bind(host):
    """0.0.0.0 / ::（含 [::]）等未指定地址=监听所有接口。"""
    try:
        addr = ipaddress.ip_address(str(host).strip().strip("[]"))
    except ValueError:
        return False
    return bool(addr.is_unspecified)


def _usb_is_public_bind(host):
    """公网单播地址或通配地址都按潜在公网暴露处理。

    旧实现只看 ``is_global``，``0.0.0.0``/``::`` 会被当成安全绑定，从而绕过
    ``--allow-public`` 拒绝——这是无鉴权面，通配=监听所有接口（含公网）。
    主机名按解析结果判断，避免 ``--host 解析到公网的域名`` 绕过守卫。
    """
    raw = str(host).strip().strip("[]")
    if not raw:
        return False
    try:
        addr = ipaddress.ip_address(raw)
        return bool(addr.is_global or addr.is_unspecified)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(raw, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except (IndexError, ValueError):
            continue
        if addr.is_global or addr.is_unspecified:
            return True
    return False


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
            admin_url="", data_dir=None, name="", poll=_USB_POLL_DEFAULT, allow_eject=False):
    """前台监督进程：挂载点出现则服务，消失则 503；listener 常驻。"""
    data_dir = _peekserver_data_dir(data_dir)
    size_bytes = _usb_parse_size(size)
    bind_host = str(host or "").strip() or (_detect_lan_ip() or "127.0.0.1")
    # [::] 是 IPv6 通配的常见写法；判断用 helper 去括号，绑定需裸 ::。
    if bind_host.startswith("[") and bind_host.endswith("]"):
        bind_host = bind_host[1:-1]
    if _usb_is_public_bind(bind_host) and not allow_public:
        if _usb_is_wildcard_bind(bind_host):
            raise ValueError(
                "拒绝把无鉴权的网络 USB 绑到通配地址 %s（会监听所有接口，含公网）；"
                "确需如此加 --allow-public" % bind_host)
        raise ValueError(
            "拒绝把无鉴权的网络 USB 绑到公网地址 %s；确需如此加 --allow-public"
            % bind_host)
    if _usb_is_wildcard_bind(bind_host):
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
        "allow_eject": allow_eject,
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
        first = True
        while first or not stop.wait(poll):
            first = False
            with _UsbHandler._gate:
                if _UsbHandler._ejecting:
                    continue
                if state.get("usb_safe") or state.get("usb_power_failed"):
                    serving = False
                    # 不触碰 autofs，直到这次插入的设备已离线。
                    _, _, disk, seq = state["usb_target"]
                    try:
                        if _usb_sys_value(disk, "diskseq") == seq:
                            continue
                    except FileNotFoundError:
                        pass
                    except OSError:
                        continue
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
    finally:
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)
        try:
            httpd.shutdown()
            httpd.server_close()
        except OSError:
            pass
        print("[usb] stopped", file=sys.stderr, flush=True)
