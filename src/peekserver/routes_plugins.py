# routes_plugins.py — app 插件路由 mixin
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import json
import mimetypes
import os
import secrets
import shutil
import sqlite3
import time
from urllib.parse import unquote as _unquote

try:
    from .auth import (
        _auth_audit,
        _csp_nonce,
    )
    from .config import (
        _PLUGIN_STORAGE_QUOTA_DEFAULT,
    )
    from .core import (
        _CONTENT_TYPES,
        _UPLOAD_FREE_MARGIN,
        _FsError,
        _temp_file,
        _temp_unmark,
        _upload_free_bytes,
    )
    from .plugins import (
        _PLUGIN_BLOB_ID_RE,
        _PLUGIN_GETALL_MAX,
        _PLUGIN_GETALL_PAGE_MAX,
        _PLUGIN_GETALL_PAGE_ROWS,
        _PLUGIN_ID_RE,
        _PLUGIN_INLINE_MAX,
        _PLUGIN_KEY_MAX,
        _PLUGIN_STORAGE_ENTRY_MAX,
        _PLUGIN_STORAGE_REQUEST_MAX,
        _PLUGIN_STORE_RE,
        _PLUGIN_UPLOAD_ACTIVE_MAX,
        _PLUGIN_UPLOAD_CHUNK,
        _PLUGIN_UPLOAD_CHUNK_MAX,
        _PLUGIN_UPLOAD_LOCK,
        _PLUGIN_UPLOAD_RANGE_RE,
        _plugin_401_csp,
        _plugin_401_page,
        _plugin_blob_dir,
        _plugin_blob_gc,
        _plugin_blob_type,
        _plugin_path_csp,
        _plugin_path_token,
        _plugin_path_verify,
        _plugin_storage_apply,
        _plugin_storage_open,
        _plugin_storage_text,
        _plugin_storage_used,
        _plugin_upload_dir,
        _plugin_upload_reserved,
        _PluginStorageError,
    )
    from .settings import (
        _accent_current,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


class _PluginRoutes:
    """app 插件路由。"""

    def _handle_plugin_launch(self, path, st):
        """登录态取插件的新鲜 launch URL（1h TTL，不延长会话）。"""
        prefix, suffix = "/api/plugins/", "/launch"
        pid = _unquote(path[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        token = _plugin_path_token(st.get("pv_secret"), pid)
        try:
            expires = int(token.split(".", 1)[0]) if token else 0
        except ValueError:
            expires = 0
        if not token or not expires:
            self._send_json({"success": False, "error": "启动凭据不可用"}, status=500)
            return
        self._send_json({"success": True, "url": "/apps/%s/%s/" % (pid, token),
                         "expires": expires})

    def _handle_plugin_blob_put(self, st):
        """插件大附件流式上传；写入 data/blobs/<id>，计入配额。"""
        path = self.path.split("?", 1)[0]
        prefix, suffix = "/api/plugins/", "/blob"
        pid = _unquote(path[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "Content-Length 无效"},
                            status=400)
            return
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length"},
                            status=411)
            return
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if length > quota:
            self._send_json({"success": False, "error": "插件存储配额已满",
                             "code": "quota"}, status=413)
            return
        tmp = final = marker = None
        try:
            blob_dir = _plugin_blob_dir(plugin)
            free = _upload_free_bytes(blob_dir)
            if free is not None and free < length + _UPLOAD_FREE_MARGIN:
                raise _PluginStorageError(507, "磁盘空间不足", "no_space")
            fd, tmp = _temp_file(blob_dir, "blob")
            marker = tmp
            remaining = length
            read_chunk = getattr(self.rfile, "read1", None) or self.rfile.read
            with os.fdopen(fd, "wb") as out:
                while remaining > 0:
                    chunk = read_chunk(min(64 * 1024, remaining))
                    if not chunk:
                        raise _PluginStorageError(400, "上传中断", "bad_request")
                    out.write(chunk)
                    remaining -= len(chunk)
                out.flush()
                os.fsync(out.fileno())
            type_ = _plugin_blob_type(self.headers.get("Content-Type"))
            conn = _plugin_storage_open(plugin)
            try:
                conn.execute("BEGIN IMMEDIATE")
                used = _plugin_storage_used(conn) + _plugin_upload_reserved(conn)
                if used + length > quota:
                    conn.rollback()
                    raise _PluginStorageError(413, "插件存储配额已满", "quota")
                blob_id = ""
                for _attempt in range(5):
                    candidate = secrets.token_urlsafe(18)
                    if not os.path.lexists(os.path.join(blob_dir, candidate)):
                        blob_id = candidate
                        break
                if not blob_id:
                    conn.rollback()
                    raise _PluginStorageError(500, "无法生成 blob id", "storage_error")
                final = os.path.join(blob_dir, blob_id)
                os.replace(tmp, final)
                tmp = None
                conn.execute(
                    "INSERT INTO blobs(id,size,type,created_at) VALUES(?,?,?,?)",
                    (blob_id, length, type_, time.time()))
                conn.commit()
            except BaseException:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()
            final = None
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob",
                        plugin=pid, size=length)
            self._send_json({"success": True, "id": blob_id, "size": length,
                             "type": type_})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            if final:
                try:
                    os.unlink(final)
                except OSError:
                    pass
            if marker:
                _temp_unmark(marker)

    def _handle_plugin_blob_get(self, st, path):
        """登录态读回插件 blob；只按 id 查表，不接受路径。"""
        rest = path[len("/api/plugins/"):]
        pid, sep, blob_id = rest.partition("/blob/")
        pid = _unquote(pid)
        blob_id = _unquote(blob_id)
        if not sep or not pid or not _PLUGIN_ID_RE.match(pid) \
                or not _PLUGIN_BLOB_ID_RE.match(blob_id):
            self.send_error(404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self.send_error(404)
            return
        try:
            conn = _plugin_storage_open(plugin)
            try:
                row = conn.execute(
                    "SELECT size,type FROM blobs WHERE id=?", (blob_id,)).fetchone()
            finally:
                conn.close()
        except _PluginStorageError:
            self.send_error(500)
            return
        if row is None:
            self.send_error(404)
            return
        try:
            blob_dir = _plugin_blob_dir(plugin)
            target = os.path.join(blob_dir, blob_id)
            if os.path.islink(target) or not os.path.isfile(target):
                self.send_error(404)
                return
            fh = open(target, "rb")
        except (OSError, _PluginStorageError):
            self.send_error(404)
            return
        size = int(row["size"])
        try:
            self.send_response(200)
            self.send_header("Content-Type", str(row["type"]))
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", "attachment; filename=\"blob\"")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(fh, self.wfile, 64 * 1024)
        finally:
            fh.close()

    def _plugin_request_plugin(self, st, pid):
        """API 里的插件必须存在、path 托管且可用。"""
        if not pid or "/" in pid or not _PLUGIN_ID_RE.match(pid):
            return None
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            return None
        return plugin

    def _plugin_upload_route(self, path):
        """拆 `/api/plugins/<id>/blob/session[/<uid>[/action]]`。"""
        rest = path[len("/api/plugins/"):]
        pid, sep, tail = rest.partition("/blob/session")
        if not sep:
            return None
        pid = _unquote(pid)
        if not tail:
            return pid, "", ""
        if not tail.startswith("/"):
            return None
        uid, _sep2, action = tail[1:].partition("/")
        if action not in ("", "complete", "cancel"):
            return None
        uid = _unquote(uid)
        if not _PLUGIN_BLOB_ID_RE.match(uid):
            return None
        return pid, uid, action

    def _handle_plugin_upload_create(self, st):
        """创建分片会话；按 size 预留配额，未完成前不落正式 blob。"""
        path = self.path.split("?", 1)[0]
        pid = _unquote(path[len("/api/plugins/"):-len("/blob/session")])
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            data = self._read_json(limit=1024)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": "bad_request"}, status=exc.status)
            return
        size = data.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            self._send_json({"success": False, "error": "size 无效",
                             "code": "bad_request"}, status=400)
            return
        type_ = _plugin_blob_type(data.get("type"))
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if size > quota:
            self._send_json({"success": False, "error": "插件存储配额已满",
                             "code": "quota"}, status=413)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            free = _upload_free_bytes(upload_dir)
            if free is not None and free < size + _UPLOAD_FREE_MARGIN:
                raise _PluginStorageError(507, "磁盘空间不足", "no_space")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                conn.execute("BEGIN IMMEDIATE")
                used = _plugin_storage_used(conn) + _plugin_upload_reserved(conn)
                active = conn.execute(
                    "SELECT COUNT(*) AS n FROM blob_uploads").fetchone()
                if int(active["n"] if active else 0) >= _PLUGIN_UPLOAD_ACTIVE_MAX:
                    conn.rollback()
                    raise _PluginStorageError(429, "已有上传进行中", "busy")
                if used + size > quota:
                    conn.rollback()
                    raise _PluginStorageError(413, "插件存储配额已满", "quota")
                upload_id = secrets.token_urlsafe(18)
                conn.execute(
                    "INSERT INTO blob_uploads(id,size,type,received,created_at)"
                    " VALUES(?,?,?,?,?)",
                    (upload_id, size, type_, 0, time.time()))
                conn.commit()
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob_session",
                        plugin=pid, size=size)
            self._send_json({"success": True, "upload_id": upload_id,
                             "chunk": _PLUGIN_UPLOAD_CHUNK, "offset": 0,
                             "size": size})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_chunk(self, st):
        """追加一块；只接受与 received 严格衔接的 Content-Range。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "Content-Length 无效",
                             "code": "bad_request"}, status=400)
            return
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length",
                             "code": "bad_request"}, status=411)
            return
        if length > _PLUGIN_UPLOAD_CHUNK_MAX:
            self._send_json({"success": False, "error": "分片过大",
                             "code": "too_large"}, status=413)
            return
        match = _PLUGIN_UPLOAD_RANGE_RE.match(
            str(self.headers.get("Content-Range") or ""))
        if not match:
            self._send_json({"success": False, "error": "Content-Range 无效",
                             "code": "range"}, status=400)
            return
        start, end, total = (int(match.group(1)), int(match.group(2)),
                             int(match.group(3)))
        if end < start or end - start + 1 != length or end >= total:
            self._send_json({"success": False, "error": "Content-Range 与长度不符",
                             "code": "range"}, status=400)
            return
        conn = None
        part = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                row = conn.execute(
                    "SELECT size,received FROM blob_uploads WHERE id=?",
                    (uid,)).fetchone()
                if row is None:
                    raise _PluginStorageError(404, "上传不存在", "upload")
                if int(row["size"]) != total:
                    raise _PluginStorageError(400, "Content-Range 总大小不符",
                                              "range")
                received = int(row["received"])
                if start != received:
                    raise _PluginStorageError(409, "偏移不匹配", "offset")
                if os.path.islink(part):
                    raise _PluginStorageError(500, "上传目录不可用", "storage_error")
                if os.path.isfile(part):
                    have = os.path.getsize(part)
                    if have < start:
                        raise _PluginStorageError(409, "上传已丢失，请重新开始",
                                                  "offset")
                    if have > start:
                        # 上次写盘后未提交的半截块：截掉，按客户端 offset 重来。
                        with open(part, "r+b") as fh:
                            fh.truncate(start)
                free = _upload_free_bytes(upload_dir)
                if free is not None and free < length + _UPLOAD_FREE_MARGIN:
                    raise _PluginStorageError(507, "磁盘空间不足", "no_space")
                read_chunk = getattr(self.rfile, "read1", None) or self.rfile.read
                remaining = length
                fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    os.lseek(fd, start, os.SEEK_SET)
                    while remaining > 0:
                        chunk = read_chunk(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        view = memoryview(chunk)
                        while view:
                            written = os.write(fd, view)
                            if written <= 0:
                                break
                            view = view[written:]
                        remaining -= len(chunk)
                    if remaining:
                        os.ftruncate(fd, start)
                        raise _PluginStorageError(400, "上传中断", "bad_request")
                    os.fsync(fd)
                finally:
                    os.close(fd)
                conn.execute("UPDATE blob_uploads SET received=? WHERE id=?",
                             (start + length, uid))
                conn.commit()
            self._send_json({"success": True, "offset": start + length,
                             "size": total})
        except _PluginStorageError as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_complete(self, st):
        """块收齐后转正式 blob；失败时把文件挪回 uploads/ 供重试。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "complete":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            blob_dir = _plugin_blob_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            final = os.path.join(blob_dir, uid)
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                row = conn.execute(
                    "SELECT size,type,received FROM blob_uploads WHERE id=?",
                    (uid,)).fetchone()
                if row is None:
                    raise _PluginStorageError(404, "上传不存在", "upload")
                if int(row["received"]) != int(row["size"]):
                    raise _PluginStorageError(409, "上传尚未完成", "incomplete")
                if os.path.islink(part) or not os.path.isfile(part):
                    raise _PluginStorageError(409, "上传文件缺失，请重新开始",
                                              "upload")
                if os.path.getsize(part) != int(row["size"]):
                    raise _PluginStorageError(409, "上传文件不完整", "incomplete")
                if os.path.islink(final) or os.path.lexists(final):
                    raise _PluginStorageError(409, "blob 已存在", "exists")
                os.replace(part, final)
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "INSERT INTO blobs(id,size,type,created_at)"
                        " VALUES(?,?,?,?)",
                        (uid, int(row["size"]), str(row["type"]), time.time()))
                    conn.execute("DELETE FROM blob_uploads WHERE id=?", (uid,))
                    conn.commit()
                except BaseException:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                    try:
                        os.replace(final, part)
                    except OSError:
                        pass
                    raise
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob",
                        plugin=pid, size=int(row["size"]))
            self._send_json({"success": True, "id": uid,
                             "size": int(row["size"]), "type": str(row["type"])})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_cancel(self, st):
        """取消会话并删块；幂等。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "cancel":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM blob_uploads WHERE id=?", (uid,))
                conn.commit()
                try:
                    if not os.path.islink(part):
                        os.unlink(part)
                except OSError:
                    pass
            self._send_json({"success": True})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_get(self, st, path):
        """续传前查询 offset（登录态）。"""
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            conn = _plugin_storage_open(plugin)
            row = conn.execute(
                "SELECT size,type,received FROM blob_uploads WHERE id=?",
                (uid,)).fetchone()
        except _PluginStorageError:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
            return
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
            return
        finally:
            if conn is not None:
                conn.close()
        if row is None:
            self._send_json({"success": False, "error": "上传不存在",
                             "code": "upload"}, status=404)
            return
        self._send_json({"success": True, "offset": int(row["received"]),
                         "size": int(row["size"]), "type": str(row["type"])})

    def _handle_plugin_storage(self, st):
        """A2 插件服务端存储；只由主壳 bridge 以登录态同源调用。"""
        raw = self.path.split("?", 1)[0]
        prefix, suffix = "/api/plugins/", "/storage"
        pid = _unquote(raw[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            data = self._read_json(limit=_PLUGIN_STORAGE_REQUEST_MAX)
        except _FsError as exc:
            code = "batch_too_large" if exc.status == 413 else "bad_request"
            self._send_json({"success": False, "error": exc.message, "code": code},
                            status=exc.status)
            return
        if not isinstance(data, dict):
            self._send_json({"success": False, "error": "JSON 必须是对象",
                             "code": "bad_request"}, status=400)
            return
        op = data.get("op")
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        conn = None
        try:
            conn = _plugin_storage_open(plugin)
            if op == "get":
                store = _plugin_storage_text(data.get("store"), "store", 64,
                                             _PLUGIN_STORE_RE)
                key = _plugin_storage_text(data.get("key"), "key", _PLUGIN_KEY_MAX)
                row = conn.execute(
                    "SELECT value FROM kv WHERE store=? AND key=?",
                    (store, key)).fetchone()
                if row is None:
                    payload = {"success": True, "found": False}
                else:
                    payload = {"success": True, "found": True,
                               "value": json.loads(bytes(row["value"]).decode("utf-8"))}
            elif op == "getAll":
                store = _plugin_storage_text(data.get("store"), "store", 64,
                                             _PLUGIN_STORE_RE)
                limit_raw = data.get("limit")
                if limit_raw is not None:
                    try:
                        limit = int(limit_raw)
                    except (TypeError, ValueError):
                        raise _PluginStorageError(400, "limit 无效", "bad_request")
                    if limit < 1 or limit > _PLUGIN_GETALL_PAGE_ROWS:
                        raise _PluginStorageError(400, "limit 超出范围", "bad_request")
                    cursor = data.get("cursor") or ""
                    if not isinstance(cursor, str) or len(cursor) > _PLUGIN_KEY_MAX:
                        raise _PluginStorageError(400, "cursor 无效", "bad_request")
                    rows = conn.execute(
                        "SELECT key,value FROM kv WHERE store=? AND key>? "
                        "ORDER BY key LIMIT ?", (store, cursor, limit + 1)).fetchall()
                    values, used = [], 0
                    for row in rows:
                        raw = bytes(row["value"])
                        if values and used + len(raw) > _PLUGIN_GETALL_PAGE_MAX:
                            break
                        values.append(json.loads(raw.decode("utf-8")))
                        used += len(raw)
                        if len(values) >= limit:
                            break
                    has_more = len(rows) > len(values)
                    payload = {"success": True, "values": values,
                               "next": rows[len(values) - 1]["key"] if has_more else ""}
                else:
                    total = conn.execute(
                        "SELECT COALESCE(SUM(LENGTH(value)), 0) AS n FROM kv WHERE store=?",
                        (store,)).fetchone()
                    if int(total["n"] if total else 0) > _PLUGIN_GETALL_MAX:
                        raise _PluginStorageError(
                            413, "getAll 结果过大，请减少数据或改用分页接口", "too_large")
                    rows = conn.execute(
                        "SELECT value FROM kv WHERE store=? ORDER BY key",
                        (store,)).fetchall()
                    payload = {"success": True,
                               "values": [json.loads(bytes(r["value"]).decode("utf-8"))
                                          for r in rows]}
            elif op in ("put", "delete", "clear"):
                _plugin_storage_apply(conn, [dict(data)], quota,
                                      _PLUGIN_STORAGE_ENTRY_MAX)
                _plugin_blob_gc(conn, plugin)
                payload = {"success": True}
                _auth_audit(st.get("data_dir"), "plugin_storage",
                            plugin=pid, op=op)
            elif op == "batch":
                count = _plugin_storage_apply(conn, data.get("ops"), quota,
                                              _PLUGIN_STORAGE_ENTRY_MAX)
                _plugin_blob_gc(conn, plugin)
                payload = {"success": True, "count": count}
                _auth_audit(st.get("data_dir"), "plugin_storage",
                            plugin=pid, op="batch", count=count)
            else:
                raise _PluginStorageError(400, "未知 op", "bad_request")
            self._send_json(payload)
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except (OSError, ValueError):
            self._send_json({"success": False, "error": "插件存储数据不可用",
                             "code": "storage_error"}, status=500)
        finally:
            if conn is not None:
                conn.close()

    def _send_plugin_401(self):
        state = self._state() or {}
        body, nonce = _plugin_401_page(
            _accent_current(state.get("data_dir") or ""))
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _plugin_401_csp(nonce))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_plugin_path(self, path, base):
        """static 插件由主站托管 `/apps/<id>/`；无 gateway/端口。"""
        raw = _unquote(path.split("?", 1)[0])
        if not raw.startswith("/apps/"):
            return False
        rest = raw[len("/apps/"):]
        pid, sep, rel = rest.partition("/")
        if not pid:
            self.send_error(404)
            return True
        if not sep:
            self._send_plugin_401()
            return True
        plugin = next((p for p in (base.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self.send_error(404)
            return True
        token, sep2, sub = rel.partition("/")
        if not sep2:
            self._send_plugin_401()
            return True
        if not _plugin_path_verify(base.get("pv_secret"), pid, _unquote(token)):
            self._send_plugin_401()
            return True
        rel = _unquote(sub)
        if "\x00" in rel:
            self.send_error(404)
            return True
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            self.send_error(404)
            return True
        root = os.path.realpath(plugin.get("assets_path") or "")
        entry = plugin.get("entry") or "index.html"
        target = os.path.join(root, *parts) if parts else root
        try:
            real = os.path.realpath(target)
            if os.path.commonpath([root, real]) != root:
                self.send_error(404)
                return True
        except (OSError, ValueError):
            self.send_error(404)
            return True
        if os.path.isdir(real):
            target = os.path.join(root, *entry.split("/"))
            try:
                real = os.path.realpath(target)
                if os.path.commonpath([root, real]) != root:
                    raise ValueError
            except (OSError, ValueError):
                self.send_error(404)
                return True
        elif not os.path.isfile(real):
            # SPA 路由回退；带扩展名的资源缺失不做回退，避免掩盖坏资产。
            if parts and "." in parts[-1]:
                self.send_error(404)
                return True
            target = os.path.join(root, *entry.split("/"))
            try:
                real = os.path.realpath(target)
                if os.path.commonpath([root, real]) != root:
                    raise ValueError
            except (OSError, ValueError):
                self.send_error(404)
                return True
        if os.path.islink(target) or not os.path.isfile(real):
            self.send_error(404)
            return True
        try:
            size = os.path.getsize(real)
            fh = open(real, "rb")
        except OSError:
            self.send_error(404)
            return True
        ctype = mimetypes.guess_type(real)[0] or _CONTENT_TYPES.get(
            os.path.splitext(real)[1].lower(), "application/octet-stream")
        is_html = ctype.startswith("text/html")
        # SVG/XHTML/XML 顶层打开也是可执行文档，必须与 HTML 一样加 sandbox。
        is_doc = is_html or ctype.split(";", 1)[0].strip().lower() in (
            "image/svg+xml", "application/xhtml+xml",
            "application/xml", "text/xml")
        # HTML 文档注入 launch 握手脚本（带 nonce，读 iframe URL 的
        # peek-launch）。第三方文档被导航进 iframe 后拿不到该 nonce，不能接管 bridge；
        # 插件磁盘资产不改，只改本次响应。超过 4 MiB 的 HTML 跳过注入。
        body = None
        inject_nonce = ""
        if is_html and size <= _PLUGIN_INLINE_MAX:
            try:
                body = fh.read()
            except OSError:
                body = None
            if body is not None:
                inject_nonce = _csp_nonce()
                script = (
                    '<script nonce="%s">(function(){try{'
                    'var m=location.search.match(/[?&]peek-launch=([^&]+)/);'
                    'if(!m)return;window.addEventListener("load",function(){'
                    'window.parent.postMessage({peek:1,kind:"hello",'
                    'launch:decodeURIComponent(m[1])},"*");});}catch(e){}})();'
                    '</script>' % inject_nonce)
                marker = b"</head>"
                idx = body.lower().find(marker)
                if idx >= 0:
                    body = body[:idx] + script.encode("utf-8") + body[idx:]
                else:
                    body = script.encode("utf-8") + body
                size = len(body)
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            # sandbox 文档是 opaque origin；脚本/CSS 子资源在部分浏览器会被 ORB
            # 当作跨源 no-cors 拦截。显式 CORS + CORP，鉴权仍由 session 前置完成。
            self.send_header("Access-Control-Allow-Origin", "null")
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
            self.send_header("Vary", "Origin")
            if is_doc:
                self.send_header("Content-Security-Policy",
                                 _plugin_path_csp(plugin, html=True,
                                                  nonce=inject_nonce or None))
            self.end_headers()
            if self.command != "HEAD":
                if body is not None:
                    self.wfile.write(body)
                else:
                    shutil.copyfileobj(fh, self.wfile, 64 * 1024)
        finally:
            fh.close()
        return True
