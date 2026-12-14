# fs.py — 文件管理：新建/重命名/复制/移动/跨根/编辑/回收站入口 + 异步 job
# 本模块负责所有“对已发布 key/dir_id 的落盘操作”；HTTP 路由在 routes_files.py。
# 依赖 core（临时文件/错误/根判定）、upload（原子挂名/名字清洗）、trash（删除/恢复/清单）
# 与 auth（审计）。

try:
    from .auth import _auth_audit
    from .core import (
        _EDIT_EXTS,
        _EDIT_MAX_BYTES,
        _PV_DATA_DIRNAME,
        _TRASH_DIR,
        _UPLOAD_FREE_MARGIN,
        _USB_MARKER,
        _bump_index_rev,
        _contains_protected_path,
        _FsCanceled,
        _FsError,
        _is_protected,
        _temp_dir,
        _temp_file,
        _temp_unmark,
        _trash_remove_tree,
        _upload_free_bytes,
        _upload_root_of,
        _within_roots,
    )
    from .trash import (
        _trash_batches,
        _trash_cleanup_batch,
        _trash_count,
        _trash_count_invalidate,
        _trash_dir_guard,
        _trash_manifest,
        _trash_manifest_write,
        _trash_move_into,
        _trash_move_path,
        _trash_scan,
    )
    from .upload import (
        _upload_publish,
        _upload_sanitize_name,
        _UploadError,
        _usb_quota_reserve,
        _usb_quota_settle,
    )
except ImportError:
    pass  # 合并模式：auth/core/trash/upload 先拼接，名字已在全局空间

import errno
import math
import os
import re
import secrets
import shutil
import threading
import time

_FS_JSON_MAX = 64 * 1024
# 跨盘复制超过这个体量时串行，避免多次重试把磁盘带宽打满。
_FS_BIG_COPY_BYTES = 64 * 1024 * 1024
_FS_BIG_COPY_LOCK = threading.Lock()
# 慢路径异步 job。阈值以下保持同步（同盘文件/小文件/小目录）。
_FS_JOB_ASYNC_BYTES = 8 * 1024 * 1024
_FS_JOB_ASYNC_FILES = 200
_FS_JOB_TTL = 600
_FS_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_FS_JOBS = {}
_FS_JOBS_LOCK = threading.RLock()


def _fs_dir_path(st, dir_id):
    """dir_id → 已发布目录的 realpath（必须是目录且在允许根内）。"""
    path = (st.get("dir_paths") or {}).get(str(dir_id or ""))
    if not path or not os.path.isdir(path):
        raise _FsError(400, "目标目录无效")
    real = os.path.realpath(path)
    if real != os.path.normpath(os.path.abspath(path)):
        raise _FsError(404, "目标目录不可用")
    path = real
    if not _within_roots(path, st.get("roots_real") or []):
        raise _FsError(404, "目标目录不可用")
    if _is_protected(st, path):
        raise _FsError(404, "目标目录不可用")
    return path


def _fs_is_root(st, path):
    return os.path.realpath(path) in (st.get("roots_real") or [])


def _fs_write_guard(st, path):
    """写操作边界：归属根必须存在且不是只读根；根自身不可被操作。

    `.peek` 工具数据目录是应用保留命名空间，文件管理器里**只读**——可预览/下载/
    复制出去，但删除/改名/移动/编辑/新建等写操作一律 403。
    放在只读根之后判断，保证真正的只读根仍报「该目录是只读的」。
    """
    real = os.path.realpath(path)
    # 祖先目录被换成软链时，后续写操作也不能跟着走到别的目录。
    if real != os.path.normpath(os.path.abspath(path)):
        raise _FsError(403, "路径含软链接，拒绝操作")
    if not _within_roots(real, st.get("roots_real") or []):
        raise _FsError(404, "路径不在允许根内")
    root = _upload_root_of(real, st.get("roots_real") or [])
    if (st.get("root_read_only") or {}).get(root):
        raise _FsError(403, "该目录是只读的")
    # USB 自动寻盘标记是保留只读名；匿名面不可删/改名/移动/编辑。
    if st.get("usb") and os.path.basename(real) == _USB_MARKER:
        raise _FsError(403, "U 盘标记文件是保留命名空间，只读")
    if _is_protected(st, real):
        raise _FsError(403, "服务自身目录是保留命名空间，只读")
    if _PV_DATA_DIRNAME in os.path.relpath(real, root).split(os.sep):
        raise _FsError(403, "工具数据目录是保留命名空间，只读")
    return root


def _fs_sources(st, files, dirs):
    """把页面勾选的 key / dir_id 解析成 [(realpath, is_dir)]；同名去重、拒绝软链与根。"""
    if files is None:
        files = []
    if dirs is None:
        dirs = []
    if not isinstance(files, list) or not isinstance(dirs, list):
        raise _FsError(400, "files/dirs 必须是数组")
    out, seen = [], set()
    roots = st.get("roots_real") or []
    for key in files:
        # 非字符串 key（list/dict 等）作为 dict key 会 TypeError unhashable；
        # 页面参数异常按 400 处理，别落成 500。
        if not isinstance(key, str):
            raise _FsError(400, "文件参数无效")
        path = (st.get("files") or {}).get(key)
        if not path:
            raise _FsError(400, "文件不存在或已失效")
        real = os.path.realpath(path)
        if (os.path.islink(path) or not os.path.isfile(real)
                or real != os.path.normpath(os.path.abspath(path))
                or not _within_roots(real, roots)
                or _is_protected(st, real)):
            raise _FsError(400, "文件不可操作")
        if st.get("usb") and os.path.basename(real) == _USB_MARKER:
            raise _FsError(403, "U 盘标记文件是保留命名空间，只读")
        if real not in seen:
            seen.add(real)
            out.append((real, False))
    for did in dirs:
        # 原因同上；目录 id 只能是字符串。
        if not isinstance(did, str):
            raise _FsError(400, "目录参数无效")
        path = (st.get("dir_paths") or {}).get(did)
        if not path or not os.path.isdir(path):
            raise _FsError(400, "目录不存在或已失效")
        real = os.path.realpath(path)
        if (os.path.islink(path) or real != os.path.normpath(os.path.abspath(path))
                or not _within_roots(real, roots)
                or _fs_is_root(st, real)):
            raise _FsError(400, "目录不可操作")
        if _contains_protected_path(st, real):
            raise _FsError(403, "目录包含服务保留目录，不能操作")
        if real not in seen:
            seen.add(real)
            out.append((real, True))
    if not out:
        raise _FsError(400, "没有选中任何文件")
    return out


def _fs_name(name):
    try:
        return _upload_sanitize_name(name)
    except _UploadError as exc:
        raise _FsError(exc.status, exc.message)


def _fs_target(target_dir, name):
    """目标绝对路径 + 同名检查（不覆盖）。"""
    final = os.path.join(target_dir, _fs_name(name))
    if os.path.lexists(final):
        raise _FsError(409, "同名文件已存在")
    return final


def _fs_publish_noreplace(src, final, is_dir):
    """把 src 原子挂到 final；目标已存在则 409，绝不覆盖。

    文件用 `os.link` + unlink（同目录/同盘），不支持硬链接时回退 O_EXCL 占位 +
    `os.replace`；目录先用 `mkdir` 占位再 `rename`（覆盖的是我们刚建的空目录）。
    link/rename 抛 EXDEV（跨设备，如 `.trash`/目标目录是另一个挂载点）时
    回退为“复制到 final → 成功后删源”，不再把 EXDEV 裸抛成 500。
    """
    if is_dir:
        try:
            os.mkdir(final, 0o700)
        except FileExistsError:
            raise _FsError(409, "同名文件已存在")
        try:
            os.rename(src, final)
        except BaseException as exc:
            try:
                os.rmdir(final)
            except OSError:
                pass
            if isinstance(exc, OSError) and exc.errno == errno.EXDEV:
                return _fs_publish_copy_fallback(src, final, True)
            raise
        return
    try:
        os.link(src, final)
    except FileExistsError:
        raise _FsError(409, "同名文件已存在")
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            return _fs_publish_copy_fallback(src, final, False)
        # 网络盘/不支持硬链接：O_EXCL 占位 + rename，竞态窗口与上传回退一致。
        try:
            fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise _FsError(409, "同名文件已存在")
        os.close(fd)
        try:
            os.replace(src, final)
        except BaseException as exc:
            try:
                os.unlink(final)
            except OSError:
                pass
            if isinstance(exc, OSError) and exc.errno == errno.EXDEV:
                return _fs_publish_copy_fallback(src, final, False)
            raise
        return
    try:
        os.unlink(src)
    except OSError:
        try:
            os.unlink(final)
        except OSError:
            pass
        raise


class _FsJobTracker:
    """job 进度记录。只由工作线程写、HTTP 轮询读；整数/字符串赋值原子。"""

    def __init__(self, job):
        self.job = job

    def advance(self, n):
        if n:
            self.job["done"] = int(self.job.get("done") or 0) + int(n)

    def phase(self, name):
        self.job["phase"] = name

    def current(self, name):
        self.job["current"] = name or ""


def _fs_copy_file(src, dst, should_stop=None, progress=None):
    fd, tmp = _temp_file(os.path.dirname(dst), "copy")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            while True:
                # 大复制期间客户端断开或 job 取消；发现就停，别继续占磁盘。
                if should_stop is not None and should_stop():
                    raise _FsCanceled()
                chunk = inp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                if progress is not None:
                    progress.advance(len(chunk))
        shutil.copystat(src, tmp)
        _upload_publish(tmp, dst)
        _temp_unmark(tmp)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        _temp_unmark(tmp)
        raise


def _fs_copy_tree(src, dst, show_hidden=False, should_stop=None, progress=None):
    """递归复制目录：跳过软链；隐藏项默认跳过。"""
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        if entry.is_symlink():
            continue
        if entry.name == _TRASH_DIR:
            continue
        if entry.name.startswith(".") and not show_hidden:
            continue
        target = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _fs_copy_tree(entry.path, target, show_hidden, should_stop, progress)
        elif entry.is_file(follow_symlinks=False):
            _fs_copy_file(entry.path, target, should_stop, progress)


def _fs_tree_size(path, show_hidden=False):
    total = 0
    for entry in os.scandir(path):
        if entry.is_symlink() or entry.name == _TRASH_DIR:
            continue
        if entry.name.startswith(".") and not show_hidden:
            continue
        if entry.is_dir(follow_symlinks=False):
            total += _fs_tree_size(entry.path, show_hidden)
        elif entry.is_file(follow_symlinks=False):
            try:
                total += entry.stat().st_size
            except OSError:
                pass
    return total


def _fs_same_device(src, dst_dir):
    """src 与目标目录是否在同一文件系统（决定能否用 rename/硬链接快路径）。"""
    try:
        return os.stat(src).st_dev == os.stat(dst_dir).st_dev
    except OSError:
        return False


def _fs_move_tree_scan(path):
    """跨根移动目录前的预检：返回 (总字节数, 文件数, 是否含软链/特殊文件)。

    与 `_fs_tree_size` 的差别：移动是整棵目录搬迁，隐藏项也必须计入；
    软链/特殊文件不能像复制那样静默跳过（否则等于丢数据），由调用方整项拒绝。
    扫描中的 OSError（无权限/目录刚被删）降级——把该子项当作不可读、
    blocked 保持 False 并继续；逐项失败留给真正的复制/挂名阶段报错，计划阶段
    不再整请求 500。
    """
    total, count, blocked = 0, 0, False
    try:
        entries = os.scandir(path)
    except OSError:
        return total, count, blocked
    try:
        for entry in entries:
            if entry.is_symlink():
                blocked = True
                continue
            if entry.is_dir(follow_symlinks=False):
                try:
                    sub, sub_count, sub_blocked = _fs_move_tree_scan(entry.path)
                except OSError:
                    continue
                total += sub
                count += sub_count
                blocked = blocked or sub_blocked
            elif entry.is_file(follow_symlinks=False):
                count += 1
                try:
                    total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
            else:
                blocked = True
    except OSError:
        pass    # 遍历中目录消失等，按“不计大小”降级
    finally:
        try:
            entries.close()
        except OSError:
            pass
    return total, count, blocked


def _fs_tree_stats(path, show_hidden=False):
    """复制目录的进度总量：返回 (总字节数, 文件数)，跳过隐藏/软链/`.trash`。

    扫描 OSError 降级为“不计大小”，避免 `_fs_transfer_plan` 因不可读子目录 500。
    """
    total, count = 0, 0
    try:
        entries = os.scandir(path)
    except OSError:
        return total, count
    try:
        for entry in entries:
            if entry.is_symlink() or entry.name == _TRASH_DIR:
                continue
            if entry.name.startswith(".") and not show_hidden:
                continue
            if entry.is_dir(follow_symlinks=False):
                try:
                    sub, sub_count = _fs_tree_stats(entry.path, show_hidden)
                except OSError:
                    continue
                total += sub
                count += sub_count
            elif entry.is_file(follow_symlinks=False):
                count += 1
                try:
                    total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    finally:
        try:
            entries.close()
        except OSError:
            pass
    return total, count


def _fs_move_tree_copy(src, dst, should_stop=None, progress=None):
    """跨根移动的目录复制：全部条目（含隐藏项）随迁；软链/特殊文件整项拒绝。"""
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        if entry.is_symlink():
            raise _FsError(400, "目录含软链，暂不支持跨根移动")
        target = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _fs_move_tree_copy(entry.path, target, should_stop, progress)
        elif entry.is_file(follow_symlinks=False):
            _fs_copy_file(entry.path, target, should_stop, progress)
        else:
            raise _FsError(400, "目录含特殊文件，暂不支持跨根移动")


def _fs_publish_copy_fallback(src, final, is_dir):
    """`_fs_publish_noreplace` 的 EXDEV 回退——复制到 final 成功后再删源。

    失败时保留源并清理半成品；复制成功但删源失败时源与副本都在，抛
    `_FsError(500, ...)` 明确提示手工清理（绝不静默丢数据）。
    """
    if is_dir:
        try:
            os.mkdir(final, 0o700)
        except FileExistsError:
            raise _FsError(409, "同名文件已存在")
        try:
            _fs_move_tree_copy(src, final)
            try:
                shutil.copystat(src, final)
            except OSError:
                pass
        except BaseException as exc:
            try:
                _trash_remove_tree(final)
            except OSError:
                pass
            if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                raise _FsError(507, "磁盘剩余空间不足")
            raise
        try:
            _trash_remove_tree(src)
        except OSError as exc:
            raise _FsError(500, "已复制到目标但删除源失败，请手工检查：%s" % exc)
        return
    try:
        fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise _FsError(409, "同名文件已存在")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        try:
            shutil.copystat(src, final)
        except OSError:
            pass
    except BaseException as exc:
        try:
            os.unlink(final)
        except OSError:
            pass
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            raise _FsError(507, "磁盘剩余空间不足")
        raise
    try:
        os.unlink(src)
    except OSError as exc:
        raise _FsError(500, "已复制到目标但删除源失败，请手工检查：%s" % exc)


def _fs_copy(st, files, dirs, to_dir_id, should_stop=None, tracker=None):
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    done, errors = 0, []
    for src, is_dir in sources:
        if should_stop is not None and should_stop():
            raise _FsCanceled()
        name = os.path.basename(src)
        if tracker is not None:
            tracker.current(name)
            tracker.phase("copying")
        try:
            final = _fs_target(target, name)
            if is_dir and (target == src or target.startswith(src + os.sep)):
                raise _FsError(400, "不能复制到自身或子目录")
            show_hidden = bool(st.get("show_hidden"))
            need = _fs_tree_size(src, show_hidden) if is_dir else os.path.getsize(src)
            free = _upload_free_bytes(target)
            if free is not None and free < need + _UPLOAD_FREE_MARGIN:
                raise _FsError(507, "磁盘剩余空间不足")
            if is_dir:
                tmp = _temp_dir(target, "copy")
                try:
                    _fs_copy_tree(src, tmp, show_hidden, should_stop, tracker)
                    shutil.copystat(src, tmp)
                    _fs_publish_noreplace(tmp, final, True)
                    _temp_unmark(tmp)
                except BaseException:
                    _trash_remove_tree(tmp)
                    _temp_unmark(tmp)
                    raise
            else:
                _fs_copy_file(src, final, should_stop, tracker)
            done += 1
        except _FsCanceled:
            raise
        except (_FsError, _UploadError) as exc:
            errors.append({"name": name, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": name, "status": 500, "error": str(exc)})
    if done:
        _bump_index_rev(st)          # 复制出的条目对其他客户端可见
    return done, errors


def _fs_discard_published(path, is_dir):
    """回滚跨根移动已挂名的目标；失败抛 OSError，由调用方转成 500。"""
    if is_dir and os.path.isdir(path) and not os.path.islink(path):
        _trash_remove_tree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def _fs_move_file_same_device(st, src, final, data_dir=None, tracker=None):
    """同盘跨根文件：先在源根 trash 建硬链接，再 rename；数据零复制。

    硬链接保留“源进 trash / 可 restore”的语义，trash 与目标指向同一 inode。
    文件系统不支持硬链接（EXDEV/EPERM/EMLINK/EOPNOTSUPP）时返回 False，
    调用方回退到复制+trash。
    建批次前先过 `_trash_dir_guard`；trash 目录跨设备则直接回退；
    manifest 写失败时源尚未移动，清理硬链接/批次并报 500（不静默当成功）。
    """
    root = _upload_root_of(src, st.get("roots_real") or [])
    if not root:
        raise _FsError(404, "路径不在允许根内")
    trash = _trash_dir_guard(root)
    os.makedirs(trash, mode=0o700, exist_ok=True)
    batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                         + "-" + secrets.token_hex(3))
    os.mkdir(batch, 0o700)
    rel = os.path.relpath(src, root)
    dest = os.path.join(batch, rel)
    linked = False
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise _FsError(409, "回收站已有同名条目")
        try:
            if os.stat(src).st_dev != os.stat(os.path.dirname(dest)).st_dev:
                raise OSError(errno.EXDEV, "跨设备")
            os.link(src, dest)
            linked = True
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK,
                                 errno.EOPNOTSUPP,
                                 getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)):
                raise
            shutil.rmtree(batch, ignore_errors=True)
            return False
        if not _trash_manifest_write(batch, [{"rel": rel,
                                              "name": os.path.basename(rel),
                                              "dir": False}]):
            # 源仍在原位（只有硬链接），清掉批次并如实报错，让调用方按失败处理。
            try:
                os.unlink(dest)
            except OSError:
                pass
            shutil.rmtree(batch, ignore_errors=True)
            raise _FsError(500, "回收站清单写入失败，源文件未移动")
        try:
            _fs_publish_noreplace(src, final, False)
        except BaseException:
            try:
                os.unlink(dest)
            except OSError:
                pass
            shutil.rmtree(batch, ignore_errors=True)
            raise
    except BaseException:
        if not linked:
            shutil.rmtree(batch, ignore_errors=True)
        raise
    if tracker is not None:
        try:
            tracker.advance(os.path.getsize(final))
        except OSError:
            pass
    _auth_audit(data_dir, "fs_move_trash", root=root, rel=rel, dir=False, link=True)
    return True


def _fs_move_across_roots(st, src, is_dir, final, data_dir=None, should_stop=None, tracker=None):
    """跨根移动单项：复制到目标临时路径 → 原子挂名 → 源进源根 trash。

    跨文件系统无法 `os.rename`，只能先复制；源进 trash 失败时回滚目标，
    保证“要么双方都在，要么只剩源”，不把半程当成功。
    """
    target_dir = os.path.dirname(final)
    if tracker is not None:
        tracker.current(os.path.basename(src))
        tracker.phase("copying")
    if is_dir:
        need, _count, blocked = _fs_move_tree_scan(src)
        if blocked:
            raise _FsError(400, "目录含软链或特殊文件，暂不支持跨根移动")
    else:
        need = os.path.getsize(src)
    free = _upload_free_bytes(target_dir)
    if free is not None and free < need + _UPLOAD_FREE_MARGIN:
        raise _FsError(507, "磁盘剩余空间不足")
    locked = need > _FS_BIG_COPY_BYTES
    if locked and not _FS_BIG_COPY_LOCK.acquire(blocking=False):
        raise _FsError(429, "已有大文件移动在进行，请稍后再试")
    try:
        if is_dir:
            tmp = _temp_dir(target_dir, "move")
            try:
                _fs_move_tree_copy(src, tmp, should_stop, tracker)
                shutil.copystat(src, tmp)
                _fs_publish_noreplace(tmp, final, True)
                _temp_unmark(tmp)
            except BaseException:
                try:
                    _trash_remove_tree(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
                raise
        else:
            _fs_copy_file(src, final, should_stop, tracker)
        if tracker is not None:
            tracker.phase("finalizing")
        try:
            _trash_move_path(st, src, is_dir, data_dir)
        except BaseException:
            try:
                _fs_discard_published(final, is_dir)
            except OSError:
                raise _FsError(500, "源未移动，但目标副本回滚失败；请手工检查")
            raise
    finally:
        if locked:
            _FS_BIG_COPY_LOCK.release()


def _fs_move(st, files, dirs, to_dir_id, data_dir=None, should_stop=None, tracker=None):
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    done, errors = 0, []
    for src, is_dir in sources:
        if should_stop is not None and should_stop():
            raise _FsCanceled()
        name = os.path.basename(src)
        if tracker is not None:
            tracker.current(name)
        try:
            file_size = None if is_dir else os.path.getsize(src)
            _fs_write_guard(st, src)
            src_root = _upload_root_of(src, st.get("roots_real") or [])
            dst_root = _upload_root_of(target, st.get("roots_real") or [])
            final = _fs_target(target, name)
            if final == src:
                raise _FsError(409, "目标与源相同")
            if is_dir and (final == src or final.startswith(src + os.sep)):
                raise _FsError(400, "不能移动到自身或子目录")
            if src_root == dst_root:
                _fs_publish_noreplace(src, final, is_dir)
                if tracker is not None and file_size is not None:
                    tracker.advance(file_size)
            elif (not is_dir and _fs_same_device(src, target)
                  and _fs_move_file_same_device(st, src, final, data_dir, tracker)):
                pass                    # 同盘硬链接 + rename，零数据复制
            else:
                _fs_move_across_roots(st, src, is_dir, final, data_dir,
                                      should_stop, tracker)
            done += 1
        except _FsCanceled:
            raise
        except (_FsError, _UploadError) as exc:
            errors.append({"name": name, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": name, "status": 500, "error": str(exc)})
    if done:
        _bump_index_rev(st)          # 移动后源/目标都变了
    return done, errors


def _fs_transfer_plan(st, files, dirs, to_dir_id, copy=False):
    """判断一次 move/copy 是否需要异步 job，并给出总字节/条目数。

    小文件/小目录保持同步（同盘文件 13ms 快路径不变）；大目录或大文件才起 job。
    校验在此完成，错误（404/403/409/400）在 POST 响应里立即返回，不推迟到 job。
    """
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    roots = st.get("roots_real") or []
    show_hidden = bool(st.get("show_hidden"))
    total, count, slow = 0, 0, False
    for src, is_dir in sources:
        # 不在计划阶段抛逐项错误（只读/软链/同名）：保持既有“逐项失败、200 + errors”
        # 语义；这些仍由 _fs_move/_fs_copy 在同步或 job 内逐项处理。
        src_root = _upload_root_of(src, roots)
        dst_root = _upload_root_of(target, roots)
        # 同根目录移动就是一次 rename（瞬时），不必全树扫描；同时避免不可读
        # 子目录把计划阶段变成 500。
        if is_dir and not copy and src_root == dst_root:
            continue
        try:
            if is_dir:
                if copy:
                    need, files_n = _fs_tree_stats(src, show_hidden)
                else:
                    scan = _fs_move_tree_scan(src)
                    need, files_n = scan[0], scan[1]
            else:
                need = os.path.getsize(src)
                files_n = 1
        except OSError:
            # 扫描/stat 失败降级为“不计大小”，逐项错误留给落盘阶段。
            need, files_n = 0, 0
        total += need
        count += files_n
        same = _fs_same_device(src, target)
        if not copy and src_root == dst_root:
            continue                    # 同根 rename 是瞬时的，不必 job
        if is_dir:
            slow = slow or need > _FS_JOB_ASYNC_BYTES or count > _FS_JOB_ASYNC_FILES
        elif copy:
            slow = slow or need > _FS_JOB_ASYNC_BYTES
        else:
            slow = slow or (not same and need > _FS_JOB_ASYNC_BYTES)
    if copy and st.get("usb"):
        cap = int(st.get("usb_capacity") or 0)
        used = int(st.get("usb_used") or 0)
        if cap and total > max(0, cap - used):
            raise _FsError(413, "U 盘容量不足")
    return {"n": len(sources), "total": total, "count": count, "slow": slow}


def _fs_job_purge_locked():
    """调用方持有 _FS_JOBS_LOCK；清掉超过 TTL 的终态 job。"""
    now = time.time()
    for jid, job in list(_FS_JOBS.items()):
        if job.get("state") in ("done", "error", "canceled"):
            if now - float(job.get("finished") or now) > _FS_JOB_TTL:
                _FS_JOBS.pop(jid, None)


def _fs_job_public(job):
    with _FS_JOBS_LOCK:
        state = job.get("state")
        phase = job.get("phase")
        total = int(job.get("total") or 0)
        done = int(job.get("done") or 0)
        n = int(job.get("n") or 0)
        current = job.get("current") or ""
        error = job.get("error")
        result = job.get("result")
        started = job.get("started")
        finished = job.get("finished")
        t0 = job.get("_t0") or time.monotonic()
    # 终态与 phase 分两步赋值，轮询可能读到 state=done 而 phase 仍是
    # finalizing（全量用例偶发断言失败）；终态一律对外报 phase=done。
    if state in ("done", "error", "canceled"):
        phase = "done"
    pct = 100 if state == "done" else (
        min(100, int(done * 100 / total)) if total > 0 else 0)
    eta = None
    if state in ("queued", "running") and total > done and done > 0:
        rate = done / max(0.001, time.monotonic() - t0)
        if rate > 0:
            eta = int((total - done) / rate)
    return {"id": job.get("id"), "kind": job.get("kind"), "state": state,
            "phase": phase, "n": n, "total": total, "done": done, "pct": pct,
            "eta": eta, "current": current, "error": error,
            "result": result, "started": started, "finished": finished}


def _fs_job_lookup(job_id):
    with _FS_JOBS_LOCK:
        _fs_job_purge_locked()
        return _FS_JOBS.get(str(job_id or ""))


def _fs_job_cancel(job):
    with _FS_JOBS_LOCK:
        job["cancel"].set()
        return _fs_job_public(job)


def _fs_job_run(job, st, kind, files, dirs, to_dir_id, data_dir):
    job["state"] = "running"
    job["phase"] = "copying"
    tracker = _FsJobTracker(job)
    try:
        if kind == "move":
            done, errors = _fs_move(st, files, dirs, to_dir_id, data_dir,
                                    job["cancel"].is_set, tracker)
        else:
            done, errors = _fs_copy(st, files, dirs, to_dir_id,
                                    job["cancel"].is_set, tracker)
        job["phase"] = "finalizing"
        job["done"] = max(int(job.get("done") or 0), int(job.get("total") or 0))
        if kind == "move" and done:
            _trash_count_invalidate(st)     # 跨根移动源进 trash
        job["result"] = {"done": done, "errors": errors,
                         "trash_count": _trash_count(st)}
        if job["cancel"].is_set():
            job["state"] = "canceled"
            job["error"] = "已取消"
        elif done == 0 and errors:
            job["state"] = "error"
            job["error"] = errors[0].get("error") or "操作失败"
        else:
            job["state"] = "done"
        _auth_audit(data_dir, "fs_job_done", job=job.get("id"), kind=kind,
                    done=done, failed=len(errors), state=job["state"])
    except _FsCanceled as exc:
        job["state"] = "canceled"
        job["error"] = exc.message
    except _FsError as exc:
        job["state"] = "error"
        job["error"] = exc.message
    except BaseException as exc:      # 兜底：线程异常不能静默留 running
        job["state"] = "error"
        job["error"] = str(exc) or exc.__class__.__name__
    finally:
        # job 终态释放配额并刷新用量/索引；USB handler 在启动阶段的
        # `_usb_after_write` 看不到 job 完成后的实际占用，必须在这里补一次。
        reserved = int(job.get("usb_reserved") or 0)
        if reserved:
            _usb_quota_settle(st, reserved)
            job["usb_reserved"] = 0
        refresh = st.get("usb_after_write")
        if callable(refresh):
            try:
                refresh()
            except Exception:
                pass
        job["phase"] = "done"
        job["finished"] = time.time()


def _fs_job_start(st, kind, files, dirs, to_dir_id, plan, data_dir=None,
                  usb_reserved=0):
    """创建并启动一个后台 move/copy job；同一时间只允许一个。"""
    with _FS_JOBS_LOCK:
        _fs_job_purge_locked()
        for other in _FS_JOBS.values():
            if other.get("state") in ("queued", "running"):
                raise _FsError(429, "已有移动/复制任务在进行，请稍后再试")
        job_id = secrets.token_urlsafe(18)
        job = {"id": job_id, "kind": kind, "state": "queued", "phase": "queued",
               "n": int(plan.get("n") or 0), "total": int(plan.get("total") or 0),
               "done": 0, "current": "", "error": None, "result": None,
               "started": time.time(), "finished": None,
               "_t0": time.monotonic(), "cancel": threading.Event(),
               "usb_reserved": int(usb_reserved or 0)}
        _FS_JOBS[job_id] = job
    threading.Thread(target=_fs_job_run,
                     args=(job, st, kind, files, dirs, to_dir_id, data_dir),
                     daemon=True).start()
    return job


def _fs_rename(st, key, dir_id, name):
    sources = _fs_sources(st, [key] if key else [], [dir_id] if dir_id else [])
    src, is_dir = sources[0]
    _fs_write_guard(st, src)
    final = _fs_target(os.path.dirname(src), name)
    if final == src:
        return src
    _fs_publish_noreplace(src, final, is_dir)
    _bump_index_rev(st)              # 改名后旧快照失效
    return final


def _fs_mkdir(st, dir_id, name):
    target = _fs_dir_path(st, dir_id)
    _fs_write_guard(st, target)
    final = _fs_target(target, name)
    os.mkdir(final, 0o755)
    _bump_index_rev(st)              # 新目录进索引/树
    return final


def _fs_newfile(st, dir_id, name):
    target = _fs_dir_path(st, dir_id)
    _fs_write_guard(st, target)
    final = _fs_target(target, name)
    fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.close(fd)
    _bump_index_rev(st)              # 新空文件进索引
    return final


def _fs_edit(st, key, content, mt):
    """把灯箱编辑内容原子写回一个已登记文件（覆盖语义，不走同名 409）。

    校验链：key → realpath 归属根 / 非软链 / 普通文件 → 只读根 → 可编辑扩展名 →
    原文件 UTF-8 严格解码 → mtime 冲突 → 大小上限 → 临时文件 + `os.replace`。
    保留原 mode；原文件带 BOM 时写回 BOM；原文件是 CRLF 时按 CRLF 写回（编辑器统一 \\n）。
    """
    if not isinstance(key, str) or not key:
        raise _FsError(400, "缺少文件 key")
    if not isinstance(content, str):
        raise _FsError(400, "content 必须是字符串")
    if "\x00" in content:
        raise _FsError(400, "内容不能包含 NUL")
    try:
        mt = float(mt)
    except (TypeError, ValueError):
        raise _FsError(400, "缺少文件 mtime")
    # NaN/Infinity 能通过 float()，却会让下面的 `abs(cur_mt - mt) > 0.001`
    # 恒为 False，从而绕过冲突检测——与分享编辑  同口径直接 400。
    if not math.isfinite(mt):
        raise _FsError(400, "缺少文件 mtime")
    path = (st.get("files") or {}).get(key)
    if not path:
        raise _FsError(400, "文件不存在或已失效")
    real = os.path.realpath(path)
    if os.path.islink(path) or not os.path.isfile(real):
        raise _FsError(400, "文件不可编辑")
    if not _within_roots(real, st.get("roots_real") or []):
        raise _FsError(404, "路径不在允许根内")
    ext = os.path.splitext(real)[1].lower()
    if ext not in _EDIT_EXTS:
        raise _FsError(400, "该类型不支持编辑")
    _fs_write_guard(st, real)                 # 只读根 403；根外 404
    try:
        if os.path.getsize(real) > _EDIT_MAX_BYTES:
            raise _FsError(413, "文件超过编辑上限（2 MiB）")
        with open(real, "rb") as f:
            raw = f.read()
        if len(raw) > _EDIT_MAX_BYTES:
            raise _FsError(413, "文件超过编辑上限（2 MiB）")
        cur_mt = os.path.getmtime(real)
        mode = os.stat(real).st_mode & 0o7777
    except _FsError:
        raise
    except OSError:
        raise _FsError(404, "文件不存在")
    if abs(cur_mt - mt) > 0.001:
        raise _FsError(409, "文件已被修改，请刷新后重试")
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        original = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _FsError(400, "文件不是 UTF-8，不能编辑")
    text = content.replace("\r\n", "\n")
    if "\r\n" in original:                    # 保留原行尾风格，避免整文件 diff
        text = text.replace("\n", "\r\n")
    try:
        data = text.encode("utf-8-sig" if bom else "utf-8")
    except UnicodeEncodeError:
        # 孤立代理项（如 JSON 里的 "\ud800"）无法 UTF-8 编码，按 400 处理，
        # 不要让 UnicodeEncodeError 裸抛成 500。
        raise _FsError(400, "内容含无法按 UTF-8 编码的字符")
    if len(data) > _EDIT_MAX_BYTES:
        raise _FsError(413, "文件超过编辑上限（2 MiB）")
    usb_reserved = 0
    if st.get("usb"):
        growth = max(0, len(data) - len(raw))
        if growth and not _usb_quota_reserve(st, growth):
            raise _FsError(413, "U 盘容量不足")
        usb_reserved = growth
    try:
        fd, tmp = _temp_file(os.path.dirname(real), "write")
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            os.chmod(tmp, mode)
            os.replace(tmp, real)             # 覆盖同一文件；临时文件已在同目录
            _temp_unmark(tmp)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            _temp_unmark(tmp)
            raise
    except BaseException:
        if st.get("usb"):
            _usb_quota_settle(st, usb_reserved)
        raise
    if st.get("usb"):
        _usb_quota_settle(st, usb_reserved)
    _bump_index_rev(st)                  # 编辑改变 size/mtime，需其他客户端重取
    return {"success": True, "s": len(data), "mt": os.path.getmtime(real), "_path": real}


def _fs_delete(st, files, dirs, data_dir=None):
    sources = _fs_sources(st, files, dirs)
    by_root = {}
    for src, is_dir in sources:
        _fs_write_guard(st, src)
        root = _upload_root_of(src, st.get("roots_real") or [])
        by_root.setdefault(root, []).append((src, is_dir))
    done, errors = 0, []
    for root, group in by_root.items():
        try:
            # 先做写侧 `.trash` 守卫（软链/非目录 403），再建批次；跨设备
            # rename 由 `_trash_move_into` 回退为复制+删源。
            trash = _trash_dir_guard(root)
            os.makedirs(trash, mode=0o700, exist_ok=True)
            batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                                 + "-" + secrets.token_hex(3))
            os.mkdir(batch, 0o700)
        except _FsError as exc:
            for src, _is_dir in group:
                errors.append({"name": os.path.basename(src), "status": exc.status,
                               "error": exc.message})
            continue
        except OSError as exc:
            for src, _is_dir in group:
                errors.append({"name": os.path.basename(src), "status": 500,
                               "error": str(exc)})
            continue
        manifest = []
        for src, is_dir in group:
            rel = os.path.relpath(src, root)
            dest = os.path.join(batch, rel)
            try:
                _trash_move_into(src, dest, is_dir)
                manifest.append({"rel": rel, "name": os.path.basename(rel),
                                 "dir": bool(is_dir)})
                done += 1
                _auth_audit(data_dir, "fs_delete", root=root, rel=rel, dir=bool(is_dir))
            except _FsError as exc:
                errors.append({"name": rel, "status": exc.status, "error": exc.message})
            except OSError as exc:
                errors.append({"name": rel, "status": 500, "error": str(exc)})
        if manifest:
            if not _trash_manifest_write(batch, manifest):
                # 文件已在批次里（可手工恢复），不能回滚删数据，但必须把
                # 恢复性风险逐项透传给调用方，而不是“删除成功”静默收场。
                for rec in manifest:
                    errors.append({
                        "name": rec["rel"], "status": 500,
                        "error": "已移入回收站但清单写入失败，请用 trash list/手工恢复",
                    })
        else:
            try:
                os.rmdir(batch)
            except OSError:
                pass
    if done:
        _bump_index_rev(st)          # 删除后索引/回收站计数变化
    return done, errors


def _fs_restore(st, ids, data_dir=None):
    if not isinstance(ids, list) or not ids:
        raise _FsError(400, "没有选中回收站条目")
    items, index = _trash_scan(st)
    by_id = {item["id"]: item for item in items}
    done, errors = 0, []
    for ident in ids:
        item = by_id.get(str(ident))
        if not item:
            errors.append({"name": str(ident), "status": 404, "error": "条目已不存在"})
            continue
        root, batch, rel = index[item["id"]]
        src = os.path.join(batch, rel)
        dst = os.path.join(root, rel)
        try:
            _fs_write_guard(st, dst)
            if os.path.lexists(dst):
                raise _FsError(409, "原位置已有同名文件")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            _fs_publish_noreplace(src, dst, bool(item.get("dir")))
            manifest = [rec for rec in _trash_manifest(batch) if rec.get("rel") != rel]
            _trash_manifest_write(batch, manifest)
            _trash_cleanup_batch(batch)
            done += 1
            _auth_audit(data_dir, "fs_restore", root=root, rel=rel)
        except _FsError as exc:
            errors.append({"name": rel, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": rel, "status": 500, "error": str(exc)})
    if done:
        _bump_index_rev(st)          # 恢复后文件重新进索引
    return done, errors


def _fs_empty_trash(st, data_dir=None):
    done, errors, by_root = 0, [], {}
    for root in st.get("roots_real") or []:
        name = (st.get("root_names") or {}).get(root, root)
        if (st.get("root_read_only") or {}).get(root):
            errors.append({"name": name, "status": 403, "error": "只读根"})
            continue
        for batch in _trash_batches(root):
            try:
                items = len(_trash_manifest(batch))
                _trash_remove_tree(batch)
                done += 1
                by_root[name] = by_root.get(name, 0) + items
            except OSError as exc:
                errors.append({"name": os.path.basename(batch), "status": 500,
                               "error": str(exc)})
    _auth_audit(data_dir, "trash_empty", batches=done)
    return done, errors, by_root
