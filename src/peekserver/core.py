# core.py — 跨域共享的低层助手
# 只放**不依赖任何业务域**的东西：常量/类型集、根与路径判定、临时文件、磁盘余量、
# 错误基类、预览状态文件、网络/主机探测。业务域（auth/fs/shares/...）应依赖本模块，
# 反方向禁止；合并顺序见 build.sh 的 ORDER（config → core → ... → server）。

import http.server
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

try:
    from .config import _ds_config_dir, _pid_alive
except ImportError:
    pass  # 合并模式：config.py 先拼接，名字已在全局空间


# ---- 内容/类型常量 ----

# 内容类型表（按扩展名；HTML/SVG/图片由浏览器原生渲染；归档等仅供下载）
_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".markdown": "text/plain; charset=utf-8",
    ".json": "application/json",
    ".pdf": "application/pdf",
    #  归档/压缩（网格画廊不渲染、列表显示并可下载；下载走 Content-Disposition）
    ".gz": "application/gzip",
    ".tgz": "application/gzip",
    ".tar": "application/x-tar",
    ".zip": "application/zip",
    ".7z": "application/x-7z-compressed",
    ".xz": "application/x-xz",
    ".bz2": "application/x-bzip2",
    ".zst": "application/zstd",
    ".rar": "application/vnd.rar",
    #  媒体（宽集）：登记 MIME 让浏览器有机会内联播放；**不做转码**，能否解码取决于
    # 客户端（实测本机 Chrome：H.264/VP9/mp3/aac/wav/ogg/flac/opus 可播，H.265 与 .mov 不可）。
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".3gp": "video/3gpp",
    ".ts": "video/mp2t",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".wma": "audio/x-ms-wma",
    ".aiff": "audio/aiff",
}
# 画廊模式里用 <img> 缩略图直显的扩展名
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
#  媒体分桶：灯箱对这两种桶分别用 <video>/<audio>（都不是"能播"的承诺，见 _CONTENT_TYPES 注释）
_VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".ogv", ".mov", ".mkv", ".avi", ".3gp", ".ts"}
_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac", ".wma", ".aiff"}
#  磁盘镜像：下载专用、不预览；`.img` 是磁盘镜像，不并进图片桶。
_DISK_EXTS = {".iso", ".img", ".dmg", ".vhd", ".vhdx", ".qcow2", ".vmdk"}
# 行内文本预览（灯箱 <pre> textContent，零 XSS 面）的扩展名白名单（扩容）；
# html/svg/img 另有分桶，不在本集合
_TEXT_EXTS = frozenset({
    ".md", ".markdown", ".txt", ".json", ".css", ".js", ".log", ".csv", ".yaml", ".yml",
    # 代码/脚本
    ".py", ".pyw", ".sh", ".bash", ".zsh", ".fish", ".sql", ".go", ".rs",
    ".c", ".h", ".cpp", ".hpp", ".java", ".kt", ".rb", ".php", ".pl", ".lua",
    ".ts", ".tsx", ".jsx", ".vue", ".swift", ".r",
    # 配置/数据/文档
    ".toml", ".ini", ".cfg", ".conf", ".properties", ".env", ".xml",
    ".diff", ".patch", ".rst", ".tex", ".srt", ".list",
})
#  批量下载的压缩口径：**只有文本类值得 deflate**，已压缩/二进制一律 store。
# 用 `_TEXT_EXTS` 再加 html/htm/svg——它们在预览里另立分桶（走 raw/ 渲染），但同样是文本、
# 压缩收益大。无扩展名文件在 `_zip_compress_type` 里按内容嗅探兜底（同  口径）。
_ZIP_TEXT_EXTS = _TEXT_EXTS | {".html", ".htm", ".svg"}
# 可编辑面 = 文本预览白名单 + 服务模式的 HTML/SVG **源码**（编辑 ≠ 渲染：
# 它们仍走 dl/ 强制下载，绝不 iframe）。上限与灯箱行内预览阈值一致，避免两套阈值漂移。
_EDIT_EXTS = _TEXT_EXTS | {".html", ".htm", ".svg"}
_EDIT_MAX_BYTES = 2 * 1024 * 1024
# JSON 请求体：content 本身可达 2 MiB，另留 64 KiB 给字段/转义包壳。
_WRITE_BODY_MAX = _EDIT_MAX_BYTES + 64 * 1024


# ---- 保留目录/临时名常量 ----

# 服务端保留命名空间：文件管理器与分享/托管/zip 都不把它当普通数据暴露；
# htmldata/data 已退役，这里只保留 `.peek` 安全守卫。
_PV_DATA_DIRNAME = ".peek"
_TRASH_DIR = ".trash"
# USB 自动寻盘标记；USB 面把它当保留只读名，不发布、不可删/改名。
_USB_MARKER = ".peekserver-usb"
# 内部临时名（上传/复制/目录移动/编辑）；服务启动时只清理**带标记**的遗留。
_TEMP_PREFIXES = (".peek-upload-", ".peek-copy-", ".peek-move-", ".peek-write-")
_TEMP_MARK_SUFFIX = ".owner"
_TEMP_MAGIC = "peek-temp"
# 本次进程的 run id：临时名与标记都带它；启动时只清非当前 run 的标记条目。
_TEMP_RUN_ID = secrets.token_hex(8)


# ---- 共享锁与磁盘余量 ----

_UPLOAD_FREE_MARGIN = 16 * 1024 * 1024
# 索引取号/目录 id 的共享 state 写锁（并发 /ls、上传、刷新）
_STATE_LOCK = threading.RLock()


def _bump_index_rev(st):
    """索引修订号单调递增；所有改索引的写路径都调用，客户端用 rev 判变更。

    只在 `_STATE_LOCK` 内自增，保证 `/refresh` 在锁内取到的 rev 与 files 快照一致；
    不持久化——进程重启后 rev 归零，页面重新加载会拿到新值。
    """
    if not isinstance(st, dict):
        return
    with _STATE_LOCK:
        try:
            st["index_rev"] = int(st.get("index_rev") or 0) + 1
        except (TypeError, ValueError):
            st["index_rev"] = 1


# ---- 根/路径判定 ----

def _within_roots(path, roots_real):
    """`path`（应为 realpath）是否落在某个服务根之内。"""
    for r in roots_real or []:
        if path == r or path.startswith(r + os.sep):
            return True
    return False
def _is_protected(st, path):
    """路径是否落在服务自身数据/配置/插件目录内。

    允许根可以包含这些目录（尊重操作者的显式 `--allow`），但文件管理器永远不发布、
    不提供写操作——避免把会话库/分享 token/配置当用户文件读取或覆盖。
    """
    if not path:
        return False
    protected_paths = (st or {}).get("protected_paths") or []
    if not protected_paths:
        return False
    try:
        real = os.path.realpath(path)
    except OSError:
        real = str(path)
    for protected in protected_paths:
        if real == protected or real.startswith(protected + os.sep):
            return True
    return False
def _contains_protected_path(st, path):
    """`path`（realpath）是否等于或包含某个服务保留路径。

    `_is_protected` 只回答“该路径自身是否在保留路径下”；这里回答的是
    “该路径的后代里是否有保留路径”，供复制/移动/重命名/删除目录时拒绝整棵子树。
    """
    if not path:
        return False
    try:
        real = os.path.realpath(path)
    except OSError:
        real = str(path)
    for protected in (st or {}).get("protected_paths") or []:
        if not protected:
            continue
        try:
            target = os.path.realpath(protected)
        except OSError:
            target = str(protected)
        if target == real or target.startswith(real + os.sep):
            return True
    return False
def _cached_target_ok(st, target):
    """缓存路径（files/dir_paths）在服务前复查，拒绝被换成根外软链。"""
    try:
        if os.path.islink(target):
            return False
        real = os.path.realpath(target)
    except OSError:
        return False
    # 祖先目录被换成软链时 realpath 会与缓存路径不同；拒绝一切祖先软链。
    if real != os.path.normpath(os.path.abspath(target)):
        return False
    if _is_protected(st, real):
        return False
    roots = st.get("roots_real") or []
    if roots and not _within_roots(real, roots):
        return False
    return os.path.isfile(real)
def _root_alias(roots_real, root):
    """服务根的 URL 别名（`r1`/`r2`…）；无归属根返回空串。"""
    if not root:
        return ""
    try:
        return "r%d" % (list(roots_real or []).index(root) + 1)
    except ValueError:
        return ""


# ---- 有界 HTTP server ----

_SERVICE_MAX_CONNECTIONS = 128


class _BoundedThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """有界连接槽的 ThreadingHTTPServer。

    `ThreadingMixIn` 每 accept 一个连接就起一个线程；`timeout` 只能让单连接在
    60s 空闲后断开，挡不住“同时开 N 条连接保持慢发”的匿名耗尽。这里用
    `BoundedSemaphore` 限制同时处理的连接数，满时直接 503 + close，不进入排队。
    """

    def __init__(self, addr, handler, max_connections=_SERVICE_MAX_CONNECTIONS):
        self.max_connections = max(1, int(max_connections))
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\n"
                                b"Connection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


# ---- 访问日志脱敏 ----

_ACCESS_PCT = r"(?:[A-Za-z0-9_-]|%[0-9A-Fa-f]{2})"
_ACCESS_DOT = r"(?:\.|%2[Ee])"


def _redact_access_log(line):
    """访问日志里的 bearer token / 私有 id 一律替换。

    路由侧会 `_unquote`，所以 `%2E` 编码的分隔符也必须识别；blob/session id
    同属 capability，不能只覆盖字面字符。
    """
    line = re.sub(r"/s/" + _ACCESS_PCT + r"{12,}", "/s/<redacted>", line)
    line = re.sub(r"/h/" + _ACCESS_PCT + r"{12,}", "/h/<redacted>", line)
    line = re.sub(
        r"/pv/" + _ACCESS_PCT + r"+" + _ACCESS_DOT + _ACCESS_PCT + r"+(?:"
        + _ACCESS_DOT + _ACCESS_PCT + r"+)*",
        "/pv/<redacted>", line)
    line = re.sub(
        r"/apps/([^/\s\"']+)/" + _ACCESS_PCT + r"+(?:" + _ACCESS_DOT
        + _ACCESS_PCT + r"+)+",
        r"/apps/\1/<redacted>", line)
    line = re.sub(
        r"/api/plugins/([^/\s\"']+)/blob/session/" + _ACCESS_PCT + r"+",
        r"/api/plugins/\1/blob/session/<redacted>", line)
    line = re.sub(
        r"/api/plugins/([^/\s\"']+)/blob/(?!session(?:/|$))" + _ACCESS_PCT + r"+",
        r"/api/plugins/\1/blob/<redacted>", line)
    return line


# ---- 错误基类 ----

class _FsError(Exception):
    """文件操作失败：带 HTTP 状态码与可直接展示的中文消息。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
class _FsCanceled(_FsError):
    """复制被取消（客户端断开或 job cancel）。单独成类以便逐项循环不吞掉它。"""

    def __init__(self, message="已取消"):
        _FsError.__init__(self, 499, message)


# ---- 磁盘余量 ----

def _upload_free_bytes(path):
    """目标目录所在文件系统的可用字节数；拿不到返回 None（不阻塞上传）。"""
    try:
        st = os.statvfs(path)
    except (OSError, AttributeError):
        return None
    return st.f_bavail * st.f_frsize


# ---- 删树 ----

def _trash_remove_tree(path):
    for entry in os.scandir(path):
        if entry.is_symlink() or entry.is_file(follow_symlinks=False):
            os.unlink(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            _trash_remove_tree(entry.path)
        else:
            os.unlink(entry.path)
    os.rmdir(path)


# ---- 临时文件/启动清理 ----

def _temp_marker_path(path):
    return str(path) + _TEMP_MARK_SUFFIX
def _temp_mark(path, kind):
    """在临时体旁写旁车标记（magic + run id + pid + ts）；先标记后创建临时体。"""
    marker = _temp_marker_path(path)
    payload = json.dumps({"magic": _TEMP_MAGIC, "run": _TEMP_RUN_ID,
                          "pid": os.getpid(), "kind": kind, "ts": time.time()})
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
    except BaseException:
        try:
            os.unlink(marker)
        except OSError:
            pass
        raise
def _temp_unmark(path):
    try:
        os.unlink(_temp_marker_path(path))
    except OSError:
        pass
def _temp_file(dest_dir, kind):
    """创建同目录临时文件（不覆盖、0600），返回 `(fd, path)`。"""
    name = ".peek-%s-%s-%s" % (kind, _TEMP_RUN_ID, secrets.token_hex(4))
    path = os.path.join(dest_dir, name)
    _temp_mark(path, kind)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except BaseException:
        _temp_unmark(path)
        raise
    return fd, path
def _temp_dir(dest_dir, kind):
    """创建同目录临时目录（0700），返回 path。"""
    name = ".peek-%s-%s-%s" % (kind, _TEMP_RUN_ID, secrets.token_hex(4))
    path = os.path.join(dest_dir, name)
    _temp_mark(path, kind)
    try:
        os.mkdir(path, 0o700)
    except BaseException:
        _temp_unmark(path)
        raise
    return path
def _temp_marker_info(path):
    try:
        with open(_temp_marker_path(path), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("magic") != _TEMP_MAGIC:
        return None
    return data
def _temp_discard_old(path):
    """只删“标记有效 + run 非当前”的条目；无标记/当前 run 一律保留。"""
    info = _temp_marker_info(path)
    if not info or info.get("run") == _TEMP_RUN_ID:
        return False
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            _trash_remove_tree(path)
        else:
            os.unlink(path)
    except OSError:
        return False
    _temp_unmark(path)
    return True
def _cleanup_stale_temps(roots):
    """服务启动时清理各根**顶层**带标记的 `.peek-*` 遗留，返回清理数。

    只删有旁车标记且 run id 非当前的条目；用户自建同名文件（无标记）一律保留，
    对应 “启动清理可能误删用户同名文件”。
    """
    removed = 0
    for root in roots:
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for entry in entries:
            if entry.name.endswith(_TEMP_MARK_SUFFIX):
                base = entry.path[:-len(_TEMP_MARK_SUFFIX)]
                info = _temp_marker_info(base)
                if (info and info.get("run") != _TEMP_RUN_ID
                        and not os.path.lexists(base)):
                    try:
                        os.unlink(entry.path)
                        removed += 1
                    except OSError:
                        pass
                continue
            if not entry.name.startswith(_TEMP_PREFIXES):
                continue
            if _temp_discard_old(entry.path):
                removed += 1
    return removed
def _cleanup_stale_temps_deep(roots, max_entries=50000, max_seconds=10.0):
    """有界递归清理子目录里的带标记遗留；返回 `(removed, capped)`。

    只删带标记且 run id 非当前的条目，用户文件不受影响；达到条目/时间上限即停，
    避免在大根上长时间扫盘。
    """
    deadline = time.monotonic() + max_seconds
    seen = 0
    removed = 0
    for root in roots:
        try:
            walker = os.walk(root, topdown=True, followlinks=False)
            for dirpath, dirnames, filenames in walker:
                if time.monotonic() > deadline or seen > max_entries:
                    return removed, True
                seen += 1
                dirnames[:] = [
                    name for name in dirnames
                    if name not in (_TRASH_DIR, _PV_DATA_DIRNAME, ".git")
                    and not os.path.islink(os.path.join(dirpath, name))]
                for name in list(dirnames) + list(filenames):
                    if name.endswith(_TEMP_MARK_SUFFIX):
                        base = os.path.join(dirpath, name[:-len(_TEMP_MARK_SUFFIX)])
                        info = _temp_marker_info(base)
                        if (info and info.get("run") != _TEMP_RUN_ID
                                and not os.path.lexists(base)):
                            try:
                                os.unlink(os.path.join(dirpath, name))
                                removed += 1
                            except OSError:
                                pass
                        continue
                    if not name.startswith(_TEMP_PREFIXES):
                        continue
                    if _temp_discard_old(os.path.join(dirpath, name)):
                        removed += 1
        except OSError:
            continue
    return removed, False
def _cleanup_stale_temps_bg(roots):
    try:
        removed, capped = _cleanup_stale_temps_deep(roots)
    except Exception:
        return
    if removed:
        print("[run] 深度清理遗留临时文件 %d 个" % removed, file=sys.stderr, flush=True)
    if capped:
        print("[run] 临时文件深度清理达到上限，剩余留待下次启动",
              file=sys.stderr, flush=True)


# ---- 预览状态文件 ----

def _state_path():
    d = _ds_config_dir()
    try:
        os.makedirs(d, exist_ok=True)
        if os.path.basename(d) == ".ds":
            os.chmod(d, 0o700)
    except OSError:
        pass
    return os.path.join(d, ".preview.json")
def _read_state_at(path):
    try:
        with open(path) as f:
            data = json.loads(f.read())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
def _write_state_at(path, payload):
    dirname = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".ds-preview-", dir=dirname)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(payload, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
def _clear_state_at(path):
    try:
        os.unlink(path)
    except OSError:
        pass
def _read_state():
    return _read_state_at(_state_path())
def _write_state(payload):
    _write_state_at(_state_path(), payload)
def _clear_state():
    _clear_state_at(_state_path())
def _ensure_dir_700(d):
    """确保目录存在；**仅当它是本次新建的**才设 700（数据目录含会话/审计，不给他人读）。"""
    try:
        existed = os.path.isdir(d)
        os.makedirs(d, exist_ok=True)
        if not existed:
            os.chmod(d, 0o700)
    except OSError:
        pass


# ---- 网络/主机探测 ----

def _usable_lan_ip(ip):
    """该地址是否适合对局域网公布：排除回环/链路本地/未指定/组播/非法。"""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version != 4:
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)
def _run_quiet(cmd):
    """跑一个只读探测命令并返回 stdout：**任何失败都返回空串**、永不抛。

    局域网探测是"尽力而为"的辅助信息，绝不能因为探测工具缺失/超时而影响 `serve`
    本身（缺 ifconfig/ip 的机器多了去了）。
    """
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return proc.stdout or ""
def _iface_ips():
    """枚举本机 IPv4：`ip -j addr` → `ifconfig -a` → []。

    **为什么不是单一工具**：`ifconfig` 在新发行版常已不装（本机就没有），`ip` 在 macOS
    没有——两者各覆盖一半平台。零第三方依赖故不引 psutil。顺序：Linux 先 `ip`，
    老系统/macOS 靠 `ifconfig`。
    """
    out = _run_quiet(["ip", "-j", "addr", "show"])
    if out:
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if isinstance(data, list):
            ips = []
            for it in data:
                if not isinstance(it, dict):
                    continue
                for ai in it.get("addr_info") or []:
                    if isinstance(ai, dict) and ai.get("family") == "inet":
                        loc = ai.get("local")
                        if loc:
                            ips.append(loc)
            if ips:
                return ips
    # `ifconfig -a`：macOS/BSD 与老 Linux。顶格行起新接口段，取其中的 inet 地址。
    ips, cur = [], []
    for line in _run_quiet(["ifconfig", "-a"]).splitlines():
        if line[:1].strip():
            ips.extend(cur)
            cur = []
        m = re.search(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
        if m:
            cur.append(m.group(1))
    ips.extend(cur)
    return ips
def _container_net(ip):
    """该地址是否落在常见**容器/本机虚拟网段**。

    容器网桥与虚拟网络几乎总是用 RFC1918 里的固定网段，而它们**对宿主机外不可达**。
    枚举多网卡时必须把它们排在真实局域网地址之后，否则会用 `172.17.0.1`（docker0）
    当"局域网 IP"打印出去——实测踩过。清单刻意保守：只排除几乎不与真实 LAN 冲突的段。
    """
    try:
        ipi = ipaddress.ip_address(ip)
    except ValueError:
        return True                      # 不可解析：当作最差
    for cidr in ("172.17.0.0/16", "172.18.0.0/16", "172.19.0.0/16", "172.20.0.0/16",
                 "100.64.0.0/10"):       # 100.64/10 = CGNAT（overlay 网络常用）
        if ipi in ipaddress.ip_network(cidr):
            return True
    return False
def _detect_lan_ip():
    """探测本机局域网 IPv4（ 补兜底）：探不到返回 None。

    绑 0.0.0.0 时 URL 要展示一个**他机可达**的地址——127.0.0.1 只对本机浏览器/`ssh -L`
    有意义。两段兜底（**stdlib、零依赖、永不抛异常**）：
    ① **UDP connect 取源地址**（不发包）：有默认路由时最准，也是原有实现；
    ② **枚举网卡**（`_iface_ips()`）：①依赖"能连到 8.8.8.8"，**没有默认路由/外网被墙时必然
       失败**——而这正是  修的缺陷：修前返回 None → 打印的 URL 回退成 127.0.0.1 →
       **他机连不上却看着像可用**。纯内网/隔离网里 `--host 0.0.0.0` 的价值本就在这里。
    仍无 → None（调用方回退 127.0.0.1，并在 `serve` 返回里**明确警告**）。

    候选排序（`_container_net`）：**私有且非容器网段** > 其他私网/VPN > 公网。
    容器/VPN 常同时有 `172.17.x`(docker0) 与真实局域网地址，后者才是他机能打开的。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if _usable_lan_ip(ip):
            return ip
    except OSError:
        pass
    cands = [ip for ip in _iface_ips() if _usable_lan_ip(ip)]
    if not cands:
        return None
    # 偏好：真实局域网（私有且非容器网段）→ 其他私网/VPN → 公网
    cands.sort(key=lambda ip: (not (ipaddress.ip_address(ip).is_private
                                    and not _container_net(ip)),
                               _container_net(ip)))
    return cands[0]
def _display_host(bind_host):
    """URL 显示地址：绑 0.0.0.0/:: 时展示探测到的局域网 IPv4，
    探测失败回退 127.0.0.1；其余按绑定地址原样显示。"""
    if bind_host in ("0.0.0.0", "::", ""):
        return _detect_lan_ip() or "127.0.0.1"
    return bind_host
def _expand_paths(paths, recursive):
    """展开文件/目录入参：目录默认一层、recursive 递归。
    返回**全部**展开文件（不做类型过滤——requested 计数=用户请求面，类型过滤在
    serve_preview_files 决定 served）。"""
    out = []
    for p in paths or []:
        ap = os.path.abspath(os.path.expanduser(str(p)))
        if os.path.isfile(ap):
            out.append(ap)
        elif os.path.isdir(ap):
            if recursive:
                for root, dirs, files in os.walk(ap):
                    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                    for f in sorted(files):
                        if f.startswith("."):
                            continue
                        full = os.path.join(root, f)
                        # #preview: 只收真实常规文件——os.walk 会把损坏软链/FIFO/
                        # socket 等非常规项也算进 files，daemon 端 os.path.isfile 会
                        # 报"文件不存在"并取消整棵树预览（rootfs 内链接常指向 rootfs
                        # 绝对路径，宿主视角即 broken link）。此处与下方非递归分支的
                        # isfile 过滤保持一致，跳过不可服务项。
                        if os.path.isfile(full):
                            out.append(full)
            else:
                for f in sorted(os.listdir(ap)):
                    if f.startswith("."):
                        continue
                    full = os.path.join(ap, f)
                    if os.path.isfile(full):
                        out.append(full)
        else:
            raise ValueError(f"路径不存在: {p}")
    return out
def _wait_pid_dead(pid, timeout=2.0):
    """等 pid 退出（替换语义：旧 daemon 的 SIGTERM 清理必须先于新服务就绪，
    否则旧进程的清理会清掉共享状态文件——真机竞态）。

    旧 daemon 已被 reaper 线程回收时 `_pid_alive` 立即返回 False（kill(0) 对
    未回收的僵尸恒成功—— 后由 reaper 抢先 waitpid，此处不再白等）。"""
    if not pid:
        return
    deadline = time.monotonic() + timeout
    while _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)


# ---- 归属根 ----

def _upload_root_of(path, roots_real):
    """`path`（realpath）归属的允许根：取最长匹配（与 `_raw_parts` 同口径）。"""
    best = None
    for root in roots_real or []:
        if path == root or path.startswith(root + os.sep):
            if best is None or len(root) > len(best):
                best = root
    return best


# ---- 展示/类型分桶（preview/shares/hosting 共用） ----

def _sniff_text(path):
    """无扩展名文件的内容嗅探：头部 8KB 无 NUL 字节即按文本处理
    （git 同款启发式；Makefile/LICENSE 等无扩展名文本可预览，二进制归 other）。"""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError:
        return False
    return b"\x00" not in head


def _raw_parts(roots_real, abspath):
    """文件在 `raw/` 命名空间里的键部件 `(root, relpath, alias)`。

    取**最长匹配**的服务根（多根嵌套时以最具体者为归属），relpath 用 `/` 连接——
    它是 URL 片段，也是"页内相对引用可解析"的根据。profile 别名按根顺序取 `r1`/`r2`…
    （多根时同名文件因此不互相遮蔽）。找不到归属根时退回 `(None, basename, "")`：
    非目录入参（如 `serve page.html`）只能按名字服务。

    **为什么必须是层级而不是 basename**：扁平 basename 会让
    不同目录的同名文件互相遮蔽（点 B 的预览显示 A 的内容），且子目录页面的
    `src="pic.png"` 会解析到**根目录**的同名文件。层级化后 URL 与磁盘同构，相对引用
    自然闭环；根直属文件的 relpath 仍是单段（只是前面多一个根别名），故"相对引用"
    这条语义不变。
    """
    best = None
    for r in roots_real or []:
        if abspath == r or abspath.startswith(r + os.sep):
            if best is None or len(r) > len(best):
                best = r
    if best:
        rel = os.path.relpath(abspath, best)
        return best, "/".join(rel.split(os.sep)), _root_alias(roots_real, best)
    return None, os.path.basename(abspath), ""


def _display_path(st, path):
    """把宿主绝对路径换成“根名/相对路径”的展示形态。"""
    names = st.get("root_names") or {}
    for root, name in names.items():
        if path == root:
            return name
        if path.startswith(root + "/"):
            return name + path[len(root):]
    return path


def _index_type(ext, path=None):
    """文件在预览页中的类型分桶：img 走灯箱图 / txt 行内 <pre> / html 直接打开 / other 下载。

：txt 桶扩容（_TEXT_EXTS）；无扩展名文件按内容嗅探兜底——仅 `ext==""`
    时查 path（已知扩展名不嗅探，收敛全量刷新的重复 IO），判定失败/读不了
    一律归 other（下载可见，行为同旧版）。
    """
    if ext in _IMAGE_EXTS or ext == ".svg":
        return "img"
    if ext in (".html", ".htm"):
        return "html"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _DISK_EXTS:
        return "disk"
    if ext in _TEXT_EXTS:
        return "txt"
    if not ext and path is not None and _sniff_text(path):
        return "txt"
    return "other"


# ---- 服务 cookie 名（service 路由共用； 从 service_routes 上移） ----

_SERVICE_SESSION_COOKIE = "peekserver_session"


_SERVICE_LOGIN_CSRF_COOKIE = "peekserver_login_csrf"


# 登录失败提示走一次性 flash cookie（PRG）——POST 写、GET 读完立即清，
# 刷新（普通 GET）不会重发失败的 POST，也就不会残留错误提示。
_SERVICE_LOGIN_FLASH_COOKIE = "peekserver_login_flash"
