# upload.py — 流式 multipart 上传 / 原子落盘 / 同名 409 / 文件夹预检
# 只负责请求体解析与目标目录/落盘；HTTP 路由、同名冲突交互和页面在 routes_files.py /
# templates/shell.html。
# 依赖 core（临时文件/根判定/磁盘余量）、trash（覆盖前旧文件进回收站）与 auth（审计）。

try:
    from .auth import _auth_audit
    from .core import (
        _PV_DATA_DIRNAME,
        _TRASH_DIR,
        _UPLOAD_FREE_MARGIN,
        _is_protected,
        _temp_file,
        _temp_unmark,
        _upload_free_bytes,
        _upload_root_of,
        _within_roots,
    )
    from .trash import _trash_count_adjust, _trash_manifest_write
except ImportError:
    pass  # 合并模式：auth/core/trash 先拼接，名字已在全局空间

import os
import re
import secrets
import shutil
import threading
import time
from urllib.parse import unquote as _unquote


def _upload_rel_parts(raw):
    """目录上传的相对路径段；绝对/`..`/隐藏/控制符一律 400。"""
    raw = str(raw or "").strip()
    if not raw:
        return None
    raw = raw.replace("\\", "/").strip()
    if raw.startswith("/") or "\x00" in raw:
        raise _UploadError(400, "路径不合法")
    raw = raw.rstrip("/")
    if not raw:
        raise _UploadError(400, "路径不合法")
    if len(raw.encode("utf-8")) > _SERVE_UPLOAD_MAX_PATH:
        raise _UploadError(400, "路径过长")
    parts = raw.split("/")
    if len(parts) > _SERVE_UPLOAD_MAX_DEPTH:
        raise _UploadError(400, "目录层级过深")
    for part in parts:
        if part in ("", ".", ".."):
            raise _UploadError(400, "路径不合法")
        if part.startswith("."):
            raise _UploadError(400, "不接收隐藏文件/目录")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in part):
            raise _UploadError(400, "路径不合法")
        if len(part.encode("utf-8")) > _UPLOAD_NAME_MAX:
            raise _UploadError(400, "文件名过长")
    return parts


_UPLOAD_DEFAULT_MAX = 10 * 1024 ** 3  # 10 GiB；JSON 配置 upload.max_bytes 可调
_UPLOAD_CHUNK = 64 * 1024
# 冲突策略（默认 reject，保持“同名不覆盖”的安全默认）
_UPLOAD_STRATEGIES = frozenset({"reject", "rename", "overwrite", "skip"})
_UPLOAD_HEADER_MAX = 16 * 1024
_UPLOAD_NAME_MAX = 255
# 临时收发箱（serve --upload）
_SERVE_UPLOAD_MAX_FILES = 1000
_SERVE_UPLOAD_MAX_DEPTH = 32
_SERVE_UPLOAD_MAX_PATH = 1024
_SERVE_UPLOAD_RESERVE = 16 * 1024 * 1024
# run 文件夹拖放（保留结构 + 空目录）的批量上限
_FOLDER_UPLOAD_MAX_FILES = 5000
_FOLDER_UPLOAD_MAX_DIRS = 2000
_FOLDER_UPLOAD_JSON_MAX = 4 * 1024 * 1024
_UPLOAD_LOCK = threading.Lock()


class _UploadError(Exception):
    """上传失败：带 HTTP 状态码与可直接展示给用户的中文消息。

    `code` 供前端区分冲突类型：`exists` = 同名可让用户选择
    rename/overwrite/skip；`not_file` = 同名但不是普通文件，不能覆盖。
    """

    def __init__(self, status, message, code=None):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
        self.code = code


def _upload_boundary(content_type):
    """从 Content-Type 取 multipart boundary；非 multipart / 缺失返回 None。"""
    raw = (content_type or "").strip()
    if not raw.lower().startswith("multipart/form-data"):
        return None
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', raw, re.I)
    if not m:
        return None
    value = (m.group(1) or m.group(2) or "").strip()
    if not value or len(value) > 200:
        return None
    try:
        return value.encode("ascii")
    except UnicodeEncodeError:
        return None


def _upload_read_headers(rfile):
    """读第一个部件的头部块（含首行 boundary）。

    用 `readline` 而不是 `read(4096)`：HTTP 的 rfile 是 BufferedReader，`read(n)` 会
    等满 n 字节或 EOF——小文件上传时会把整个请求卡死（实测 200 字节 body 等到超时）。
    """
    lines, total = [], 0
    while True:
        line = rfile.readline(_UPLOAD_HEADER_MAX)
        if not line:
            raise _UploadError(400, "上传数据不完整")
        total += len(line)
        if total > _UPLOAD_HEADER_MAX:
            raise _UploadError(400, "上传请求头过大")
        if line in (b"\r\n", b"\n"):
            break
        lines.append(line.rstrip(b"\r\n"))
    if not lines:
        raise _UploadError(400, "multipart 缺少起始边界")
    headers = {}
    for line in lines[1:]:
        if b":" not in line:
            continue
        key, _, value = line.partition(b":")
        headers[key.strip().lower().decode("latin-1")] = value.strip().decode("latin-1")
    return lines[0], headers


def _upload_text(value):
    """头部里的文件名：浏览器把 UTF-8 字节塞进 latin-1 字段，按 UTF-8 还原。"""
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def _upload_quoted(value):
    return re.sub(r"\\(.)", r"\1", value)


def _upload_sanitize_name(raw):
    """文件名只保留**单段**：去路径分隔与控制字符，拒绝隐藏名/空名/超长。"""
    name = str(raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127).strip()
    if name in ("", ".", ".."):
        raise _UploadError(400, "文件名不合法")
    if name.startswith("."):
        raise _UploadError(400, "不允许上传隐藏文件（以 . 开头）")
    if len(name.encode("utf-8")) > _UPLOAD_NAME_MAX:
        raise _UploadError(400, "文件名过长")
    return name


def _upload_part_name(headers):
    """从 Content-Disposition 取文件名（优先 RFC 5987 `filename*`）。"""
    cd = headers.get("content-disposition", "")
    if "form-data" not in cd.lower():
        raise _UploadError(400, "上传字段格式错误")
    m = re.search(r"filename\*\s*=\s*([^;]+)", cd, re.I)
    if m:
        parts = m.group(1).strip().strip('"').split("'", 2)
        if len(parts) != 3:
            raise _UploadError(400, "文件名编码不合法")
        charset = parts[0] or "utf-8"
        try:
            name = _unquote(parts[2], encoding=charset, errors="strict")
        except (LookupError, UnicodeDecodeError):
            raise _UploadError(400, "文件名编码不合法")
        return _upload_sanitize_name(name)
    m = re.search(r'filename\s*=\s*"((?:\\.|[^"])*)"', cd, re.I)
    if m:
        return _upload_sanitize_name(_upload_text(_upload_quoted(m.group(1))))
    m = re.search(r"filename\s*=\s*([^;]+)", cd, re.I)
    if m:
        return _upload_sanitize_name(_upload_text(m.group(1).strip()))
    raise _UploadError(400, "缺少文件名")


class _ContentLengthReader:
    """把请求体读取限制在声明的 Content-Length 内。

    `_upload_receive` 读到 multipart boundary 为止；若不套这层，客户端声明
    `Content-Length: 1` 却继续灌数 GiB，会绕过磁盘余量预检。超过声明长度后
    返回空，让解析器按“请求体不完整”拒绝；合法请求一个字节都不会少。
    """

    def __init__(self, raw, length):
        self.raw = raw
        self.remaining = max(0, int(length))

    def _limit(self, size):
        if size is None or size < 0:
            return self.remaining
        return min(int(size), self.remaining)

    def read(self, size=-1):
        n = self._limit(size)
        if n <= 0:
            return b""
        data = self.raw.read(n)
        self.remaining -= len(data)
        return data

    def read1(self, size=-1):
        n = self._limit(size)
        if n <= 0:
            return b""
        reader = getattr(self.raw, "read1", None)
        data = reader(n) if reader else self.raw.read(n)
        self.remaining -= len(data)
        return data

    def readline(self, limit=-1):
        n = self._limit(limit)
        if n <= 0:
            return b""
        data = self.raw.readline(n)
        self.remaining -= len(data)
        return data


def _upload_receive(rfile, boundary, dest_dir, max_bytes, deadline=None, limiter=None):
    """把 multipart 的**单个文件部件**流式写进 dest_dir 的临时文件。

    返回 `(tmp_path, filename, size)`；失败抛 `_UploadError` 且不残留临时文件。
    只接受一个文件部件：多文件由客户端拆成多次请求（顺序上传，`i/n`）。
    """
    tmp = None
    try:
        first, headers = _upload_read_headers(rfile)
        if first.strip() != b"--" + boundary:
            raise _UploadError(400, "multipart 边界不匹配")
        filename = _upload_part_name(headers)
        fd, tmp = _temp_file(dest_dir, "upload")
        os.fchmod(fd, 0o644)
        delim = b"\r\n--" + boundary
        written = 0
        # read1：只返回当前可用字节，不等待凑满缓冲区（同 head 的坑）。
        read_chunk = getattr(rfile, "read1", None) or rfile.read
        buf = b""
        with os.fdopen(fd, "wb") as out:
            while True:
                if deadline is not None and time.monotonic() > deadline:
                    raise _UploadError(408, "上传超时")
                idx = buf.find(delim)
                if idx >= 0:
                    if written + idx > max_bytes:
                        raise _UploadError(413, "文件超过上传上限")
                    out.write(buf[:idx])
                    written += idx
                    buf = buf[idx + len(delim):]
                    break
                safe = len(buf) - (len(delim) - 1)
                if safe > 0:
                    if written + safe > max_bytes:
                        raise _UploadError(413, "文件超过上传上限")
                    out.write(buf[:safe])
                    written += safe
                    buf = buf[safe:]
                chunk = read_chunk(_UPLOAD_CHUNK)
                if not chunk:
                    raise _UploadError(400, "上传中断（数据不完整）")
                if limiter is not None:
                    limiter.consume(len(chunk))
                buf += chunk
            while len(buf) < 2:
                more = read_chunk(2 - len(buf))
                if not more:
                    raise _UploadError(400, "上传中断（缺少结束边界）")
                buf += more
            if buf[:2] == b"--":
                pass
            elif buf[:2] == b"\r\n":
                raise _UploadError(400, "一次只能上传一个文件")
            else:
                raise _UploadError(400, "multipart 边界格式错误")
            out.flush()
            os.fsync(out.fileno())
        return tmp, filename, written
    except BaseException:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            _temp_unmark(tmp)
        raise


def _upload_publish(tmp, final):
    """把临时文件原子挂到最终名；已存在 → 409（不覆盖、不自动改名）。"""
    try:
        os.link(tmp, final)
    except FileExistsError:
        raise _UploadError(409, "同名文件已存在", code="exists")
    except OSError:
        # 网络盘/不支持硬链接：O_EXCL 占位 + rename（单人自托管，竞态窗口可接受）。
        try:
            fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise _UploadError(409, "同名文件已存在", code="exists")
        os.close(fd)
        try:
            os.replace(tmp, final)
        except OSError:
            try:
                os.unlink(final)   # 占位文件不留残余
            except OSError:
                pass
            raise
        return
    try:
        os.unlink(tmp)
    except OSError:
        pass


def _upload_rename_candidate(final, n):
    """`stem (n).ext` 候选；超过文件名上限时收敛 stem。"""
    stem, ext = os.path.splitext(final)
    suffix = " (%d)" % n
    room = _UPLOAD_NAME_MAX - len(ext) - len(suffix)
    if room < 1:
        raise _UploadError(409, "文件名过长，无法自动重命名")
    return os.path.join(os.path.dirname(final),
                        os.path.basename(stem)[:room] + suffix + ext)


def _upload_publish_rename(tmp, final):
    """服务端权威地找 `name (1).ext` 并挂名（不用客户端预检结果）。"""
    for n in range(1, 1000):
        cand = _upload_rename_candidate(final, n)
        try:
            _upload_publish(tmp, cand)
            return cand
        except _UploadError as exc:
            if exc.status != 409:
                raise
    raise _UploadError(409, "同名文件过多，无法自动重命名")


def _trash_existing_for_upload(st, src, data_dir=None):
    """覆盖上传前把旧文件移进该根 `.trash/<批次>/`（同盘 rename，可恢复）。"""
    root = _upload_root_of(src, st.get("roots_real") or [])
    if not root:
        raise _UploadError(404, "路径不在允许根内")
    trash = os.path.join(root, _TRASH_DIR)
    os.makedirs(trash, mode=0o700, exist_ok=True)
    batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                         + "-" + secrets.token_hex(3))
    os.mkdir(batch, 0o700)
    rel = os.path.relpath(src, root)
    dest = os.path.join(batch, rel)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise _UploadError(409, "回收站已有同名条目")
        os.rename(src, dest)                 # 不在不同文件系统间移动（.trash 在根内）
        _trash_manifest_write(batch, [{"rel": rel, "name": os.path.basename(rel),
                                       "dir": False}])
    except BaseException:
        shutil.rmtree(batch, ignore_errors=True)
        raise
    _auth_audit(data_dir, "upload_overwrite_trash", root=root, rel=rel)
    _trash_count_adjust(st, 1)     # 覆盖上传新增一个 trash 条目
    return dest


def _recv_upload_budget(remaining, free, margin=None):
    """匿名 receive 的实际写入上限。

    不能只用声明的 `Content-Length` 做磁盘预检——它可远小于实际 body。这里按
    `min(链接剩余容量, 磁盘可用-留白)` 收紧；`free is None` 时退回剩余容量。
    """
    remaining = max(0, int(remaining or 0))
    if free is None:
        return remaining, False
    margin = _UPLOAD_FREE_MARGIN if margin is None else int(margin)
    room = max(0, int(free) - margin)
    if room < remaining:
        return room, True
    return remaining, False


def _upload_target_dir(st, dir_id):
    """把服务端 dir_id 解析成可写目标目录；只读根/`.peek`/根外一律拒绝。"""
    dirpath = (st.get("dir_paths") or {}).get(dir_id)
    if not dirpath or not os.path.isdir(dirpath):
        raise _UploadError(400, "目标目录无效")
    dirpath = os.path.realpath(dirpath)
    roots_real = st.get("roots_real") or []
    if not _within_roots(dirpath, roots_real):
        raise _UploadError(404, "目标目录不可用")
    root = _upload_root_of(dirpath, roots_real)
    if not root:
        raise _UploadError(404, "目标目录不可用")
    if (st.get("root_read_only") or {}).get(root):
        raise _UploadError(403, "该目录是只读的")
    if _is_protected(st, dirpath):
        raise _UploadError(403, "服务自身目录是保留命名空间，只读")
    if _PV_DATA_DIRNAME in os.path.relpath(dirpath, root).split(os.sep):
        raise _UploadError(403, "工具数据目录是保留命名空间，只读")
    return dirpath, root


def _upload_parent(st, target, parts, create=False):
    """逐段校验/创建父目录；拒绝软链与非目录段，最后 realpath 归属校验。"""
    cur = target
    for seg in parts:
        cur = os.path.join(cur, seg)
        if os.path.islink(cur):
            raise _UploadError(400, "路径含软链")
        if os.path.exists(cur):
            if not os.path.isdir(cur):
                raise _UploadError(400, "路径含非目录")
            continue
        if not create:
            continue
        try:
            os.mkdir(cur, 0o755)
        except FileExistsError:
            if os.path.islink(cur) or not os.path.isdir(cur):
                raise _UploadError(400, "路径含非目录")
        except OSError as exc:
            raise _UploadError(500, "创建目录失败：%s" % exc)
    real = os.path.realpath(cur)
    try:
        inside = os.path.commonpath([target, real]) == target
    except ValueError:
        inside = False
    if not inside:
        raise _UploadError(400, "路径越界")
    if _is_protected(st, real):
        raise _UploadError(403, "服务自身目录是保留命名空间，只读")
    return cur


def _upload_plan(st, data):
    """文件夹拖放预检——不改盘，返回文件冲突/阻挡/总字节。"""
    target, _root = _upload_target_dir(st, data.get("dir"))
    raw_files = data.get("files")
    raw_dirs = data.get("dirs")
    if raw_files is None:
        raw_files = []
    if raw_dirs is None:
        raw_dirs = []
    if not isinstance(raw_files, list) or not isinstance(raw_dirs, list):
        raise _UploadError(400, "files/dirs 必须是数组")
    if len(raw_files) > _FOLDER_UPLOAD_MAX_FILES:
        raise _UploadError(413, "文件数超过上限（%d）" % _FOLDER_UPLOAD_MAX_FILES)
    if len(raw_dirs) > _FOLDER_UPLOAD_MAX_DIRS:
        raise _UploadError(413, "目录数超过上限（%d）" % _FOLDER_UPLOAD_MAX_DIRS)
    total = 0
    conflicts = []
    blocked = []
    seen_files = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise _UploadError(400, "文件项格式错误")
        parts = _upload_rel_parts(item.get("rel"))
        if not parts:
            raise _UploadError(400, "文件路径为空")
        rel = "/".join(parts)
        if rel in seen_files:
            raise _UploadError(400, "重复的文件路径：%s" % rel)
        seen_files.add(rel)
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            raise _UploadError(400, "文件大小无效")
        if size < 0:
            raise _UploadError(400, "文件大小无效")
        total += size
        try:
            parent = _upload_parent(st, target, parts[:-1], create=False)
        except _UploadError as exc:
            blocked.append({"rel": rel, "reason": exc.message})
            continue
        final = os.path.join(parent, parts[-1])
        if os.path.islink(final):
            blocked.append({"rel": rel, "reason": "路径含软链"})
        elif os.path.exists(final):
            if os.path.isdir(final):
                blocked.append({"rel": rel, "reason": "同名目录已存在"})
            elif os.path.isfile(final):
                conflicts.append({"rel": rel, "kind": "file"})
            else:
                blocked.append({"rel": rel, "reason": "同名特殊文件已存在"})
    seen_dirs = set()
    for raw in raw_dirs:
        parts = _upload_rel_parts(raw)
        if not parts:
            raise _UploadError(400, "目录路径为空")
        rel = "/".join(parts)
        if rel in seen_dirs:
            continue
        seen_dirs.add(rel)
        try:
            _upload_parent(st, target, parts, create=False)
        except _UploadError as exc:
            blocked.append({"rel": rel, "reason": exc.message})
    free = _upload_free_bytes(target)
    if free is not None and total > max(0, free - _UPLOAD_FREE_MARGIN):
        raise _UploadError(507, "磁盘剩余空间不足")
    return {"success": True, "files": len(seen_files), "dirs": len(seen_dirs),
            "bytes": total, "conflicts": conflicts, "blocked": blocked}


def _upload_make_dirs(st, data):
    """创建文件夹拖放中的目录（含空目录）；已存在目录合并，文件/软链同名拒绝。"""
    target, _root = _upload_target_dir(st, data.get("dir"))
    raw_dirs = data.get("dirs")
    if raw_dirs is None:
        raw_dirs = []
    if not isinstance(raw_dirs, list):
        raise _UploadError(400, "dirs 必须是数组")
    if len(raw_dirs) > _FOLDER_UPLOAD_MAX_DIRS:
        raise _UploadError(413, "目录数超过上限（%d）" % _FOLDER_UPLOAD_MAX_DIRS)
    parsed = []
    seen = set()
    for raw in raw_dirs:
        parts = _upload_rel_parts(raw)
        if not parts:
            raise _UploadError(400, "目录路径为空")
        rel = "/".join(parts)
        if rel in seen:
            continue
        seen.add(rel)
        # 先全量校验，避免建了一半才发现后面的路径非法
        _upload_parent(st, target, parts, create=False)
        parsed.append(parts)
    created = 0
    for parts in sorted(parsed, key=len):
        cur = target
        for seg in parts:
            cur = os.path.join(cur, seg)
            if os.path.islink(cur):
                raise _UploadError(400, "路径含软链")
            if os.path.exists(cur):
                if not os.path.isdir(cur):
                    raise _UploadError(400, "路径含非目录")
                continue
            try:
                os.mkdir(cur, 0o755)
                created += 1
            except FileExistsError:
                if os.path.islink(cur) or not os.path.isdir(cur):
                    raise _UploadError(400, "路径含非目录")
            except OSError as exc:
                raise _UploadError(500, "创建目录失败：%s" % exc)
    return {"success": True, "created": created, "dirs": len(parsed)}
