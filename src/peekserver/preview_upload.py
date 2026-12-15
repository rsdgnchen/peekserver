# preview_upload.py — 预览/收件箱的上传、刷新、目录展开与关闭路由
# _PreviewUploadMixin 与 serve 上传助手；依赖 preview_state/preview_service/core/upload/shares。
# 依赖方向：preview_state → preview_http → preview_zip → preview_service 之后。

try:
    from .core import (
        _STATE_LOCK,
        _expand_paths,
        _is_protected,
        _read_state_at,
        _temp_unmark,
        _within_roots,
        _write_state_at,
    )
    from .preview_service import _service_refresh_files, _service_scan_dir
    from .preview_state import (
        _client_files,
        _client_files_snapshot,
        _editable_file,
        _register_files,
        _renamable_file,
        _subdirs_of,
    )
    from .shares import _SHARE_RECV_NAME_RETRY, _share_recv_name
    from .trash import _trash_count
    from .upload import (
        _SERVE_UPLOAD_MAX_FILES,
        _SERVE_UPLOAD_RESERVE,
        _ContentLengthReader,
        _upload_boundary,
        _upload_publish,
        _upload_receive,
        _upload_rel_parts,
        _upload_sanitize_name,
        _UploadError,
    )
except ImportError:
    pass  # 合并模式：core/preview_*/shares/trash/upload 先拼接，名字已在全局空间

import hashlib
import json
import os
import shutil
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import urlsplit as _urlsplit


def _serve_upload_rel(query):
    """从 ?path= 取目录上传的相对路径；非法/隐藏直接 400。"""
    return _upload_rel_parts((_parse_qs(query).get("path") or [""])[0])

def _serve_upload_unique(tmp, target, original):
    """平铺上传：时间戳唯一名，不覆盖；返回最终路径。"""
    for _ in range(_SHARE_RECV_NAME_RETRY):
        name = _share_recv_name(original)
        dest = os.path.join(target, name)
        try:
            _upload_publish(tmp, dest)
            return dest
        except _UploadError as exc:
            if exc.status == 409:
                continue
            raise
    raise _UploadError(500, "无法生成唯一文件名")

def _serve_publish_dirs(st):
    """重扫已发布目录，新增的发布、删除的摘掉（上传/F5/refresh 共用）。"""
    roots_real = st.get("roots_real") or []
    if not roots_real:
        return
    with _STATE_LOCK:
        dirs = st.setdefault("dirs", {})
        dir_ids = st.setdefault("dir_ids", {})
        dir_paths = st.setdefault("dir_paths", {})
        valid = set()
        parents = list(dirs.keys()) + [r for r in roots_real if r not in dirs]
        for parent in parents:
            if not os.path.isdir(parent):
                dirs.pop(parent, None)
                continue
            recs = []
            for rec in _subdirs_of(parent, roots_real,
                                   no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                did = dir_ids.get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                valid.add(rec["path"])
                recs.append(dict(rec, id=did))
            dirs[parent] = recs
        # 已删除目录的 id 一并清掉，避免旧 id/URL 指向幽灵目录
        for path in list(dir_ids):
            if path not in valid:
                did = dir_ids.pop(path)
                dir_paths.pop(did, None)

def _serve_watch_sig(st):
    """serve 箱的轻量变更签名（根 + 已发布目录的逐项 stat）。"""
    # 读侧快照在 _STATE_LOCK 内取，避免与注册/发布目录的写侧并发迭代。
    with _STATE_LOCK:
        parents = sorted(set(list((st.get("dirs") or {}).keys()) +
                             list(st.get("roots_real") or [])))
    rows = []
    for parent in parents:
        try:
            with os.scandir(parent) as it:
                for ent in it:
                    if ent.name.startswith("."):
                        continue
                    try:
                        stt = ent.stat(follow_symlinks=False)
                        rows.append([parent, ent.name,
                                     "d" if ent.is_dir(follow_symlinks=False) else "f",
                                     int(stt.st_size), int(stt.st_mtime_ns)])
                    except OSError:
                        pass
        except OSError:
            pass
    blob = json.dumps(sorted(rows), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class _PreviewUploadMixin:
    """上传/watch、刷新、目录展开、持久化与关闭路由。"""

    def _register_files(self, st, paths):
        """把一批真实路径登记进白名单（模块函数 `_register_files` 的 handler 包装）。"""
        return _register_files(st, paths, no_symlink=bool(st.get("no_symlink")))

    def _client_files(self, st):
        """当前仍在磁盘上的文件条目（模块函数 `_client_files` 的 handler 包装）。"""
        return _client_files(st)

    def _handle_upload(self, st):
        """临时收发箱的上传（token 即凭据，无登录/CSRF）。

        `?path=a/b.txt` 保留目录结构；不带 path 则平铺唯一命名。默认不覆盖，
        `--overwrite` 才用 os.replace 覆盖同名文件。不接收隐藏路径/软链外跳。
        """
        if not st.get("upload"):
            self.send_error(404)
            return
        target = st.get("upload_dir") or ""
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length"},
                            status=411)
            return
        boundary = _upload_boundary(self.headers.get("Content-Type", ""))
        if boundary is None:
            self._send_json({"success": False, "error": "需要 multipart/form-data"},
                            status=400)
            return
        tmp = None
        try:
            rel = _serve_upload_rel(self.path.partition("?")[2])
            count = int(st.get("upload_count") or 0)
            if count >= _SERVE_UPLOAD_MAX_FILES:
                raise _UploadError(413, "文件数已达上限（%d）"
                                   % _SERVE_UPLOAD_MAX_FILES)
            free = shutil.disk_usage(target).free
            if length > max(0, free - _SERVE_UPLOAD_RESERVE):
                raise _UploadError(507, "磁盘空间不足")
            tmp, original, size = _upload_receive(
                _ContentLengthReader(self.rfile, length), boundary, target,
                max_bytes=length)
            if rel is None:
                dest = _serve_upload_unique(tmp, target, original)
                # 摘掉临时文件标记——serve 模式没有启动清理，残留
                # `.peek-upload-*.owner` 会永远留在收发箱目录里。
                _temp_unmark(tmp)
                tmp = None
                is_new = True
            else:
                final = _upload_sanitize_name(rel[-1])
                dest = os.path.join(target, *rel[:-1], final)
                parent = os.path.dirname(dest)
                # 先拒绝已有软链/非目录段，再建目录——避免 os.makedirs 顺着
                # 目标目录内的软链在根外建目录（建完再 realpath 检查已经太晚）。
                cur = target
                for seg in rel[:-1]:
                    cur = os.path.join(cur, seg)
                    if os.path.islink(cur):
                        raise _UploadError(400, "路径含软链")
                    if os.path.exists(cur) and not os.path.isdir(cur):
                        raise _UploadError(400, "路径含非目录")
                os.makedirs(parent, exist_ok=True)
                target_real = os.path.realpath(target)
                parent_real = os.path.realpath(parent)
                try:
                    inside = (os.path.commonpath([target_real, parent_real])
                              == target_real)
                except ValueError:
                    inside = False
                if not inside:
                    raise _UploadError(400, "路径越界")
                if os.path.isdir(dest):
                    raise _UploadError(409, "同名目录已存在")
                is_new = not os.path.exists(dest)
                if not is_new and not st.get("overwrite"):
                    raise _UploadError(409, "同名文件已存在", code="exists")
                if st.get("overwrite"):
                    _temp_unmark(tmp)
                    os.replace(tmp, dest)
                    tmp = None
                else:
                    _upload_publish(tmp, dest)
                    _temp_unmark(tmp)
                    tmp = None
            st["upload_count"] = count + (1 if is_new else 0)
            self._register_files(st, [dest])
            _serve_publish_dirs(st)
            self._send_json({"success": True, "name": os.path.basename(dest),
                             "path": os.path.relpath(dest, target),
                             "size": int(size)})
        except _UploadError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code} if exc.code else
                            {"success": False, "error": exc.message},
                            status=exc.status)
        except OSError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": "上传失败：%s" % exc},
                            status=500)

    def _handle_watch(self, st):
        if st.get("service") or not st.get("upload"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "sig": _serve_watch_sig(st)})
                         .encode("utf-8"), "application/json",
                         extra={"Cache-Control": "no-store"})

    def _handle_refresh(self, st):
        """重新扫描磁盘：把服务根内**新增**的文件登记进白名单，
        并回报当前仍在磁盘上的完整索引，供页面原地更新（不整页刷新）。

        动机：刷新按钮此前只是 `location.reload()`，而索引来自**启动快照**——
        `_serve_index` 只能对快照做减法（`isfile` 过滤已删文件），**新增文件永远看不见**；
        `f/<键>` 也 404（键由服务端分配，快照里没有）。用户实机报的就是这条。

        扫描深度与启动一致（`st["expand"]` 记住原始 `paths` 与 `--recursive`）：
        只重扫**用户本来要求预览的范围**，不会因为一次刷新把懒展开出来的子目录文件挤掉，
        也不会去遍历用户没要求过的层级。非破坏性（只登记白名单，不动任何文件）。
        """
        # 先读掉并丢弃请求体——service 与 preview 两个分支都在这里汇合；不读会在
        # HTTP/1.0 关连接时触发 TCP RST，偶发把已写好的大响应丢掉（测试 flaky 根因）。
        self._drain_body()
        exp = st.get("expand") or {}
        paths = exp.get("paths") or []
        if st.get("service"):
            # 5s 轮询走目录签名快路径；手动刷新/写后 rescan 带 ?full=1 强制重扫。
            query = _parse_qs(_urlsplit(self.path).query)
            force = (query.get("full") or [""])[0].lower() in ("1", "true", "yes")
            # 客户端带 since=上次 rev；rev 不同就必须回全量（USB 的 eager refresh
            # 会提前更新 dir_sig，只靠签名快路径会让其他客户端永远看不到写）。
            since = None
            raw_since = (query.get("since") or [""])[0]
            if raw_since:
                try:
                    since = int(raw_since)
                except ValueError:
                    since = None
            added, scan_changed = _service_refresh_files(st, force=force)
            with _STATE_LOCK:
                rev = int(st.get("index_rev") or 0)
            changed = bool(scan_changed)
            if since is not None and since != rev:
                changed = True
            if not changed:
                self._send_bytes(json.dumps({
                    "success": True, "changed": False, "added": 0, "rev": rev,
                    "trash_count": _trash_count(st)}).encode("utf-8"),
                    "application/json")
                return
            # 读侧在 _STATE_LOCK 内快照（写侧增删会触发
            # RuntimeError: dictionary changed size during iteration）。
            files, rev = _client_files_snapshot(st)
            with _STATE_LOCK:
                dirs = [rec for recs in list((st.get("dirs") or {}).values())
                        for rec in list(recs)]
            self._send_bytes(json.dumps({"success": True, "changed": True,
                                         "added": added, "rev": rev,
                                         "files": files,
                                         "dirs": dirs,
                                         "trash_count": _trash_count(st)})
                             .encode("utf-8"), "application/json")
            return
        if st.get("single") is not None or not paths:
            self._send_bytes(json.dumps({
                "success": False, "error": "单文件预览无需重新扫描"}).encode("utf-8"),
                "application/json")
            return
        try:
            found = _expand_paths(paths, bool(exp.get("recursive")))
        except ValueError:
            found = []
        _entries, added = self._register_files(st, found)
        _serve_publish_dirs(st)
        if added:
            self._persist_files(st)
        with _STATE_LOCK:                       # 锁内快照目录索引
            dirs = [rec for recs in list((st.get("dirs") or {}).values())
                    for rec in list(recs)]
        self._send_bytes(json.dumps({"success": True, "added": added,
                                     "files": self._client_files(st),
                                     "dirs": dirs}).encode("utf-8"),
                         "application/json")

    def _handle_ls(self, st, dir_id):
        """按需展开一个目录：只认**服务端发布过的 id**。

        客户端从不传路径，因此不存在 `../` 穿越面；id → 路径的映射只由服务端在
        "服务根之内的子目录"上建立（`_subdirs_of` 已做 realpath 归属校验）。
        新文件先登记进白名单（键继续递增）、再落盘状态文件——重启后 daemon 仍能
        从同一份 `files` 列表恢复白名单。
        """
        path = (st.get("dir_paths") or {}).get(dir_id)
        if not path or not os.path.isdir(path):
            self.send_error(404)   # 未发布/已消失的 id：一律 404（不泄露存在性）
            return
        roots_real = st.get("roots_real") or []
        try:
            real_dir = os.path.realpath(path)
        except OSError:
            self.send_error(404)
            return
        if (os.path.islink(path) or real_dir != path
                or not _within_roots(real_dir, roots_real)
                or _is_protected(st, real_dir)):
            self.send_error(404)
            return
        with _STATE_LOCK:
            try:
                dir_sig = os.stat(path).st_mtime_ns   # 扫描前取，期间新增下一轮能看见
            except OSError:
                dir_sig = None
            subdirs = []
            for rec in _subdirs_of(path, roots_real, no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                if _is_protected(st, rec["path"]):
                    continue
                did = st["dir_ids"].get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    st["dir_ids"][rec["path"]] = did
                st["dir_paths"][did] = rec["path"]
                subdirs.append(dict(rec, id=did))
            st["dirs"][path] = subdirs
            if st.get("service"):
                st.setdefault("loaded_dirs", {})[path] = 1   # 刷新只重扫打开过的目录
                # 服务模式复用 scandir + trusted 扫描（与 /refresh 同一口径）。
                entries, added = _service_scan_dir(st, path)
            else:
                # 登记口径统一在 `_register_files`（与「刷新」共用同一套去重/取号/建表）
                try:
                    names = sorted(os.listdir(path))
                except OSError:
                    self.send_error(404)
                    return
                entries, added = self._register_files(
                    st, [os.path.join(path, name) for name in names
                         if (st.get("show_hidden") or not name.startswith("."))
                         and not _is_protected(st, os.path.join(path, name))])
            if dir_sig is not None:
                st.setdefault("dir_sig", {})[path] = dir_sig
        if added:
            self._persist_files(st)
        for _k, _p, _e in entries:
            root = ((st.get("file_meta") or {}).get(_p) or {}).get("root")
            if _editable_file(st, _p, root=root):
                _e["w"] = 1
            if _renamable_file(st, _p, root=root):
                _e["rn"] = 1               # 
        self._send_bytes(json.dumps({"success": True, "dir": path, "dirs": subdirs,
                                     "files": [e for _k, _p, e in entries],
                                     "added": added})
                         .encode("utf-8"), "application/json")

    def _persist_files(self, st):
        """把动态登记的文件写回状态文件（只更新 `files`/`names`/`raw_map`；失败不致命）。

        `raw_map` 也必须落盘——它是 `raw/` 路由的查表，旧版只活在 daemon 内存里，
        `preview_run_daemon` 拿不到（重启即空表，页内相对引用全 404）。
        """
        path = st.get("state_path")
        if not path:
            return
        try:
            cur = _read_state_at(path) or {}
            # 读侧在 _STATE_LOCK 内快照三张共享表，避免落盘时与注册写侧并发迭代。
            with _STATE_LOCK:
                files = list(st["files"].values())
                raw_map = dict(st.get("raw_map") or {})
                names = dict(st.get("names") or {})
            cur["files"] = files
            cur["raw_map"] = raw_map
            cur["names"] = names
            _write_state_at(path, cur)
        except OSError:
            pass

    def _handle_close(self, st):
        """ 页面「关闭服务」：先响应（关闭后 socket 即断）再触发 daemon close
        （server.close() → 主循环 `while server.active` 退出 → 清状态 → os._exit）。
        非破坏操作：只停服务，不碰任何文件；token 门控；幂等（已关则本路由 404）。
        常驻服务由 systemd/docker 控制，不提供页面关闭入口。"""
        if st.get("service"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "closed": True}).encode("utf-8"),
                         "application/json")
        cb = st.get("close_cb")
        if callable(cb):
            cb()
