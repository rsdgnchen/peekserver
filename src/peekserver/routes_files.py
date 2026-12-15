# routes_files.py — 文件管理/上传/回收站路由 mixin
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import errno
import os
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import urlsplit as _urlsplit

try:
    from .auth import (
        _auth_audit,
    )
    from .core import (
        _UPLOAD_FREE_MARGIN,
        _WRITE_BODY_MAX,
        _display_path,
        _FsError,
        _temp_unmark,
        _upload_free_bytes,
    )
    from .fs import (
        _FS_JOB_ID_RE,
        _fs_copy,
        _fs_delete,
        _fs_edit,
        _fs_empty_trash,
        _fs_job_cancel,
        _fs_job_lookup,
        _fs_job_public,
        _fs_job_start,
        _fs_mkdir,
        _fs_move,
        _fs_newfile,
        _fs_rename,
        _fs_restore,
        _fs_transfer_plan,
    )
    from .preview_state import (
        _editable_file,
        _register_files,
        _renamable_file,
    )
    from .trash import (
        _TRASH_PAGE_DEFAULT,
        _TRASH_PAGE_MAX,
        _trash_count,
        _trash_count_adjust,
        _trash_count_invalidate,
        _trash_count_set,
        _trash_items,
        _trash_items_clear,
    )
    from .upload import (
        _FOLDER_UPLOAD_JSON_MAX,
        _UPLOAD_DEFAULT_MAX,
        _UPLOAD_HEADER_MAX,
        _UPLOAD_LOCK,
        _UPLOAD_STRATEGIES,
        _ContentLengthReader,
        _trash_existing_for_upload,
        _upload_boundary,
        _upload_make_dirs,
        _upload_parent,
        _upload_plan,
        _upload_publish,
        _upload_publish_rename,
        _upload_receive,
        _upload_rel_parts,
        _upload_target_dir,
        _UploadError,
        _usb_quota_release,
        _usb_quota_reserve,
        _usb_quota_settle,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


def _fs_oserror_status(exc):
    """把文件系统 errno 映射成 HTTP 状态；非法/过长文件名按 400，不落 500。"""
    if exc.errno == errno.ENOSPC:
        return 507
    if exc.errno in (errno.EACCES, errno.EPERM):
        return 403
    if exc.errno in (errno.EINVAL, errno.ENAMETOOLONG, errno.EILSEQ):
        return 400
    return 500


def _fs_oserror_message(status):
    if status == 507:
        return "磁盘剩余空间不足"
    if status == 403:
        return "没有写入权限"
    if status == 400:
        return "文件名或文件系统不支持该操作"
    return "操作失败"


class _FileRoutes:
    """文件管理/上传/回收站路由。"""

    def _fs_run(self, st, fn):
        try:
            payload = fn(st)
        except _FsError as exc:
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=exc.status, error=exc.message)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except _UploadError as exc:
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=exc.status, error=exc.message)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            status = _fs_oserror_status(exc)
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=status, error=str(exc))
            self._send_json({"success": False, "error": _fs_oserror_message(status)},
                            status=status)
            return
        payload = dict(payload or {})
        payload["success"] = True
        payload["trash_count"] = _trash_count(st)
        self._send_json(payload)

    def _handle_mkdir(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_mkdir(st, data.get("dir"), data.get("name"))
            _auth_audit(st.get("data_dir"), "fs_mkdir", username=st.get("username"),
                        rel=os.path.basename(path))
            return {"path": path}
        self._fs_run(st, run)

    def _handle_newfile(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_newfile(st, data.get("dir"), data.get("name"))
            entries, _added = _register_files(st, [path], no_symlink=True)
            entry = entries[0][2] if entries else None
            if entry is not None and _editable_file(st, path):
                entry["w"] = 1          # 新建空文件立刻可编辑，不用整页刷新
            return {"path": path, "entry": entry}
        self._fs_run(st, run)

    def _handle_write(self, st):
        """灯箱编辑保存（覆盖同一文件；原子替换 + mtime 冲突）。

        与上传的差别：上传必须“同名 409”，编辑的语义就是覆盖；因此这里用
        `os.replace` 是正确的，不会破坏上传的 `os.link` 契约。
        """
        try:
            data = self._read_json(limit=_WRITE_BODY_MAX)
            payload = _fs_edit(st, data.get("key"), data.get("content"), data.get("mt"))
        except _FsError as exc:
            _auth_audit(st.get("data_dir"), "write_failed", username=st.get("username"),
                        status=exc.status, error=exc.message,
                        ip=self._ip(st))
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            status = _fs_oserror_status(exc)
            message = _fs_oserror_message(status)
            _auth_audit(st.get("data_dir"), "write_failed", username=st.get("username"),
                        status=status, error=str(exc),
                        ip=self._ip(st))
            self._send_json({"success": False, "error": message}, status=status)
            return
        path = payload.pop("_path", None)
        _auth_audit(st.get("data_dir"), "write", username=st.get("username"),
                    path=_display_path(st, path) if path else None,
                    size=payload.get("s"),
                    ip=self._ip(st))
        self._send_json(payload)

    def _handle_rename(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_rename(st, data.get("file"), data.get("dir"), data.get("name"))
            _auth_audit(st.get("data_dir"), "fs_rename", username=st.get("username"),
                        rel=os.path.basename(path))
            return {"path": path}
        self._fs_run(st, run)

    def _fs_transfer(self, st, kind):
        """move/copy 的同步/异步分流；慢路径起 job，小操作保持原路径。"""
        try:
            data = self._read_json()
            plan = _fs_transfer_plan(st, data.get("files"), data.get("dirs"),
                                     data.get("to"), copy=(kind == "copy"))
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            self._send_json({"success": False, "error": "操作失败：%s" % exc},
                            status=500)
            return
        files, dirs = data.get("files"), data.get("dirs")
        to_id = data.get("to")
        # USB 复制先原子预留总额；同步/异步都在终态释放。
        usb_reserved = 0
        if kind == "copy" and st.get("usb"):
            if not _usb_quota_reserve(st, plan["total"]):
                self._send_json({"success": False, "error": "U 盘容量不足"},
                                status=413)
                return
            usb_reserved = int(plan["total"] or 0)
        if plan["slow"]:
            try:
                job = _fs_job_start(st, kind, files, dirs, to_id, plan,
                                    st.get("data_dir"), usb_reserved=usb_reserved)
            except _FsError as exc:
                if usb_reserved:
                    _usb_quota_release(st, usb_reserved)
                self._send_json({"success": False, "error": exc.message},
                                status=exc.status)
                return
            usb_reserved = 0                    # job 接管预留
            _auth_audit(st.get("data_dir"), "fs_%s_async" % kind,
                        username=st.get("username"), job=job["id"],
                        n=plan["n"], total=plan["total"])
            self._send_json({"success": True, "async": True, "job": job["id"],
                             "n": plan["n"], "total": plan["total"]})
            return

        def run(st):
            if kind == "copy":
                done, errors = _fs_copy(st, files, dirs, to_id, self._client_gone)
            else:
                done, errors = _fs_move(st, files, dirs, to_id,
                                        st.get("data_dir"), self._client_gone)
                if done:
                    _trash_count_invalidate(st)     # 跨根移动源进 trash，增量不唯一
            _auth_audit(st.get("data_dir"), "fs_%s" % kind,
                        username=st.get("username"), done=done,
                        failed=len(errors))
            return {"done": done, "errors": errors}
        try:
            self._fs_run(st, run)
        finally:
            if usb_reserved:
                _usb_quota_settle(st, usb_reserved)

    def _handle_copy(self, st):
        self._fs_transfer(st, "copy")

    def _handle_move(self, st):
        self._fs_transfer(st, "move")

    def _handle_job_get(self, job_id):
        if not _FS_JOB_ID_RE.match(str(job_id or "")):
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        job = _fs_job_lookup(job_id)
        if not job:
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        self._send_json({"success": True, "job": _fs_job_public(job)})

    def _handle_job_cancel(self, st, job_id):
        if not _FS_JOB_ID_RE.match(str(job_id or "")):
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        job = _fs_job_lookup(job_id)
        if not job:
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        pub = _fs_job_cancel(job)
        _auth_audit(st.get("data_dir"), "fs_job_cancel",
                    username=st.get("username"), job=job_id)
        self._send_json({"success": True, "job": pub})

    def _handle_delete(self, st):
        def run(st):
            data = self._read_json()
            done, errors = _fs_delete(st, data.get("files"), data.get("dirs"),
                                      st.get("data_dir"))
            if done:
                _trash_count_adjust(st, done)   # 每个源条目 = 一个 trash 条目
            return {"done": done, "errors": errors}
        self._fs_run(st, run)

    def _handle_trash_list(self, st):
        # 完整 items 缓存 + 服务端分页/搜索；total/count 分开（匹配数/全量）。
        query = _parse_qs(_urlsplit(self.path).query)
        try:
            offset = int((query.get("offset") or ["0"])[0])
        except (TypeError, ValueError):
            offset = 0
        try:
            limit = int((query.get("limit") or [str(_TRASH_PAGE_DEFAULT)])[0])
        except (TypeError, ValueError):
            limit = _TRASH_PAGE_DEFAULT
        offset = max(0, offset)
        limit = max(1, min(_TRASH_PAGE_MAX, limit))
        q = ((query.get("q") or [""])[0] or "").strip()[:100]
        items = _trash_items(st)
        if q:
            needle = q.casefold()
            matched = [it for it in items
                       if needle in (it["name"] + "\n" + it["rel"] + "\n"
                                     + it["root_name"]).casefold()]
        else:
            matched = items
        total = len(items)
        _trash_count_set(st, total)      # 与 items 对齐（页面角标/empty 用）
        page = matched[offset:offset + limit]
        public = [{k: item[k] for k in ("id", "name", "rel", "root_name",
                                        "dir", "size", "ts")}
                  for item in page]
        self._send_json({"success": True, "items": public,
                         "count": len(matched), "total": total,
                         "loaded": len(public), "offset": offset,
                         "limit": limit, "q": q})

    def _handle_restore(self, st):
        def run(st):
            data = self._read_json()
            done, errors = _fs_restore(st, data.get("ids"), st.get("data_dir"))
            if done:
                _trash_count_adjust(st, -done)  # 恢复多少条就减多少
            return {"done": done, "errors": errors}
        self._fs_run(st, run)

    def _handle_empty_trash(self, st):
        def run(st):
            done, errors, roots = _fs_empty_trash(st, st.get("data_dir"))
            if errors:
                _trash_count_invalidate(st)     # 部分失败，下次重算
            else:
                _trash_count_set(st, 0)
                _trash_items_clear(st)          # 清空后 items 直接为空
            return {"done": done, "errors": errors, "roots": roots}
        self._fs_run(st, run)

    def _handle_upload_plan(self, st):
        """文件夹拖放预检；只读、不落盘。"""
        try:
            data = self._read_json(limit=_FOLDER_UPLOAD_JSON_MAX)
            payload = _upload_plan(st, data)
        except (_UploadError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        self._send_json(payload)

    def _handle_upload_dirs(self, st):
        """创建文件夹拖放中的目录（含空目录）。"""
        try:
            data = self._read_json(limit=_FOLDER_UPLOAD_JSON_MAX)
            payload = _upload_make_dirs(st, data)
        except (_UploadError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "upload_dirs",
                    username=st.get("username"), count=int(payload.get("created") or 0),
                    ip=self._ip(st))
        self._send_json(payload)

    def _handle_upload(self, st):
        """M4 上传：multipart 流式落盘到**当前目录**（dir_id 由页面给，路径永不来自客户端）。

        校验链：multipart/Content-Length → dir_id 必须在已发布目录里 → realpath 归属
        某个允许根（否则 404）→ 只读根 403 → 磁盘余量 507 → 流式解析（超限 413）→
        原子挂名（同名 409）→ 登记索引并返回页面条目。
        """
        try:
            payload = self._upload_one(st)
        except _UploadError as exc:
            _auth_audit(st.get("data_dir"), "upload_failed", username=st.get("username"),
                        status=exc.status, error=exc.message,
                        ip=self._ip(st))
            payload = {"success": False, "error": exc.message}
            if exc.code:
                payload["code"] = exc.code
            self._send_json(payload, status=exc.status)
            return
        except OSError as exc:
            status = _fs_oserror_status(exc)
            _auth_audit(st.get("data_dir"), "upload_failed", username=st.get("username"),
                        status=status, error=str(exc),
                        ip=self._ip(st))
            self._send_json({"success": False, "error": _fs_oserror_message(status)},
                            status=status)
            return
        self._send_json(payload)

    def _upload_one(self, st):
        boundary = _upload_boundary(self.headers.get("Content-Type", ""))
        if boundary is None:
            raise _UploadError(400, "请求不是 multipart/form-data")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except (TypeError, ValueError):
            raise _UploadError(411, "缺少 Content-Length")
        if length <= 0:
            raise _UploadError(400, "上传内容为空")
        max_bytes = int((st.get("upload") or {}).get("max_bytes") or _UPLOAD_DEFAULT_MAX)
        query = _parse_qs(_urlsplit(self.path).query)
        dir_id = (query.get("dir") or [""])[0]
        strategy = (query.get("on_conflict") or ["reject"])[0] or "reject"
        if strategy not in _UPLOAD_STRATEGIES:
            raise _UploadError(400, "未知的冲突策略")
        dirpath, _root = _upload_target_dir(st, dir_id)
        # 文件夹拖放带 ?path=<根内相对路径>；普通上传仍只用 dir_id。
        rel_raw = (query.get("path") or [""])[0]
        parts = _upload_rel_parts(rel_raw) if rel_raw else None
        rel = "/".join(parts) if parts else ""
        parent = _upload_parent(st, dirpath, parts[:-1], create=True) if parts else dirpath
        free = _upload_free_bytes(parent)
        if free is not None and free < length + _UPLOAD_FREE_MARGIN:
            raise _UploadError(507, "磁盘剩余空间不足")
        usb_reserved = 0
        if st.get("usb"):
            # 先原子预留声明长度；并发请求不会都拿旧的剩余容量。
            if not _usb_quota_reserve(st, length):
                raise _UploadError(413, "U 盘容量不足")
            usb_reserved = length
            max_bytes = int((st.get("upload") or {}).get("max_bytes") or max_bytes)
        elif length > max_bytes + _UPLOAD_HEADER_MAX:
            raise _UploadError(413, "文件超过上传上限（%d 字节）" % max_bytes)
        try:
            if free is not None:
                # 硬上限按实际余量收紧；USB 的声明长度已预留，预算不再占用
                # 其他请求的余量。
                budget = max(0, free - _UPLOAD_FREE_MARGIN)
                budget = min(budget, length if st.get("usb") else max_bytes)
            else:
                budget = length if st.get("usb") else max_bytes
            tmp, filename, size = _upload_receive(
                _ContentLengthReader(self.rfile, length), boundary, parent, budget)
            original_name = filename
            if parts:
                filename = parts[-1]
            final = os.path.join(parent, filename)
            skipped = False
            try:
                if strategy == "skip":
                    if os.path.lexists(final):
                        skipped = True
                    else:
                        _upload_publish(tmp, final)
                elif strategy == "rename":
                    try:
                        _upload_publish(tmp, final)
                    except _UploadError as exc:
                        if exc.status != 409:
                            raise
                        final = _upload_publish_rename(tmp, final)
                    filename = os.path.basename(final)
                elif strategy == "overwrite":
                    if os.path.isdir(final) and not os.path.islink(final):
                        raise _UploadError(409, "同名目录已存在，不能覆盖", code="not_file")
                    if os.path.islink(final) or (os.path.lexists(final)
                                                 and not os.path.isfile(final)):
                        raise _UploadError(409, "同名链接或特殊文件已存在，不能覆盖",
                                           code="not_file")
                    if st.get("usb"):
                        # USB 面是硬删语义、不建 `.trash`；tmp 与 final 同目录同盘，
                        # `os.replace` 原子覆盖（旧文件直接消失），登记/审计流程保持不变。
                        _temp_unmark(tmp)
                        os.replace(tmp, final)
                    else:
                        if os.path.lexists(final):
                            _trash_existing_for_upload(st, final, st.get("data_dir"))
                        _upload_publish(tmp, final)
                else:                       # reject：保持“同名不覆盖”的安全默认
                    _upload_publish(tmp, final)
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            if skipped:
                _auth_audit(st.get("data_dir"), "upload_skip", username=st.get("username"),
                            name=original_name, size=size,
                            ip=self._ip(st))
                return {"success": True, "skipped": True, "name": original_name,
                        "rel": rel, "dir": dirpath, "size": 0, "max_bytes": max_bytes,
                        "strategy": strategy, "rev": int(st.get("index_rev") or 0)}
            with _UPLOAD_LOCK:
                entries, _added = _register_files(st, [final], no_symlink=True)
            if not entries:
                raise _UploadError(500, "上传成功但登记索引失败")
            _key, _path, entry = entries[0]
            if _editable_file(st, final):
                entry["w"] = 1              # 上传响应即带可编辑标记（否则要整页刷新）
            if _renamable_file(st, final):
                entry["rn"] = 1             # 上传响应即带可改名标记
            _auth_audit(st.get("data_dir"), "upload_ok", username=st.get("username"),
                        name=filename, size=size, strategy=strategy,
                        ip=self._ip(st))
            return {"success": True, "entry": entry, "name": filename, "rel": rel,
                    "renamed": filename != original_name, "strategy": strategy,
                    "dir": dirpath, "size": size, "max_bytes": max_bytes,
                    "rev": int(st.get("index_rev") or 0)}
        finally:
            if usb_reserved:
                _usb_quota_settle(st, usb_reserved)
