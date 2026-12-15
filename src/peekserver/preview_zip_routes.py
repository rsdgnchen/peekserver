# preview_zip_routes.py — 批量/文件夹下载的 HTTP 路由
# _PreviewZipMixin 的 _handle_zip/_write_zip；zip 收集/计划助手在 preview_zip.py。
# 依赖方向：preview_http → preview_zip 之后。

try:
    from .auth import _auth_const_eq
    from .preview_http import _BodyError
    from .preview_zip import (
        _ZIP_LOCK,
        _ZIP_MAX_BYTES,
        _ZIP_MAX_FILES,
        _ZIP_WARN_BYTES,
        _ZIP_WARN_FILES,
        _zip_arcnames,
        _zip_collect,
        _zip_compress_type,
        _zip_dir_arcnames,
        _zip_filename,
        _zip_limit_error,
        _zip_open_checked,
        _zip_plan_store,
        _zip_plan_take,
    )
except ImportError:
    pass  # 合并模式：auth/preview_http/preview_zip 先拼接，名字已在全局空间

import json
import os
import shutil
import time
import zipfile
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import quote as _quote
from urllib.parse import urlsplit as _urlsplit


class _PreviewZipMixin:
    """批量/文件夹下载的 HTTP handler。"""

    def _handle_zip(self, st):
        """批量/文件夹下载：把勾选的文件与目录打包成 zip 流式发回。

        输入是文件 **key** 与目录 **id**（页面隐藏表单：重复 `k`/`d`；也兼容
        `{"keys": [...]}` / `{"files": [...], "dirs": [...]}` JSON）。服务端查
        `st["files"]` / `st["dir_paths"]` 得路径——**路径永不来自客户端**，token / 登录 +
        CSRF 门控，无 `..` 面。

        `?plan=1` 只统计并返回 `files/bytes/warn` 与一次性 `plan` id；提交时带 `pid`
        直接用缓存的服务端路径开始流式发送，**不再重走目录**（下载能立刻开始）。
        实际打包仍走流式：`zipfile` 直接写 `self.wfile`，不落临时文件、不进内存，故
        **不给 Content-Length**。
        """
        try:
            # 8MiB：`_HARD_MAX_FILES`(5000) 个 key 在长中文名下 urlencode 后可达 ~1.5MB，
            # 1MiB 会把合法的"整棵树全选"挡成 413；空 body 仍保持原来的空表单语义。
            raw = self._read_body(8 << 20, allow_empty=True)
        except _BodyError as exc:
            self.send_error(exc.status)
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        form = None
        pid = ""
        zip_epoch = ""
        try:
            if ctype == "application/x-www-form-urlencoded":
                form = _parse_qs(raw.decode("utf-8", "replace"))
                keys = form.get("k", [])
                dir_ids = form.get("d", [])
                pid = (form.get("pid") or [""])[0]
                zip_epoch = (form.get("e") or [""])[0]
            else:
                payload = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(payload, dict):
                    self.send_error(400)
                    return
                keys = payload.get("keys")
                if keys is None:
                    keys = payload.get("files")
                if keys is None:
                    keys = []
                dir_ids = payload.get("dirs")
                if dir_ids is None:
                    dir_ids = []
                pid = payload.get("pid") or ""
                zip_epoch = payload.get("e") or ""
        except (ValueError, UnicodeDecodeError, RecursionError):
            self.send_error(400)
            return
        if not isinstance(keys, list) or not isinstance(dir_ids, list):
            self.send_error(400)
            return
        pid = pid if isinstance(pid, str) else ""
        if st.get("service"):
            # USB 面在 `_UsbHandler.do_POST` 已做 Origin/Host 校验，且没有
            # session/CSRF；CSRF/代数门控只约束已登录的 `run` 面（语义保持不变）。
            # USB 仍走 service 分支（`dir_ids` 照常保留，目录 zip 不受影响）。
            if not st.get("usb"):
                csrf = self.headers.get("X-CSRF-Token", "")
                if not csrf and form is not None:
                    csrf = (form.get("csrf") or [""])[0]
                expected = st.get("csrf") or ""
                # 客户端字符串比较用常量时间且不挑字符集的助手（非 ASCII 不抛
                # TypeError；纯 bytes 的 `_pv_verify` 签名比较仍用 hmac.compare_digest）。
                if not csrf or not expected or not _auth_const_eq(csrf, expected):
                    self.send_error(403)
                    return
                # 0.41.1：批量下载同样吃索引代数（表单可带 `e`；旧脚本不带时保持兼容）。
                if zip_epoch and not _auth_const_eq(
                        str(zip_epoch), str(st.get("epoch") or "")):
                    self._send_bytes(json.dumps(
                        {"success": False, "error": "索引已过期，请刷新页面"}).encode("utf-8"),
                        "application/json", status=409)
                    return
        else:
            dir_ids = []              # serve 预览保持只打包文件，不递归目录
        plan = _parse_qs(_urlsplit(self.path).query).get("plan") == ["1"]
        if plan and _ZIP_LOCK.locked():
            # 实际打包进行中：plan 也直接回忙，避免前端统计完再收到一个不可见的 429。
            self._send_bytes(json.dumps(
                {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                "application/json", status=429)
            return
        if not plan:
            if not _ZIP_LOCK.acquire(blocking=False):
                self._send_bytes(json.dumps(
                    {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                    "application/json", status=429)
                return
        try:
            if plan:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
                plan_id = _zip_plan_store(st, picked, dir_entries)
                warn = (picked["count"] >= _ZIP_WARN_FILES
                        or picked["bytes"] >= _ZIP_WARN_BYTES)
                self._send_bytes(json.dumps({
                    "success": True, "files": picked["count"], "bytes": picked["bytes"],
                    "dirs": len(dir_entries), "warn": warn,
                    "skipped": picked["skipped"], "plan": plan_id,
                    "limits": {"files": _ZIP_MAX_FILES, "bytes": _ZIP_MAX_BYTES},
                }, ensure_ascii=False).encode("utf-8"), "application/json")
                return
            cached = _zip_plan_take(st, pid) if pid else None
            if pid and cached is None:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "打包计划已过期，请重试"}).encode("utf-8"),
                    "application/json", status=410)
                return
            if cached:
                picked = {"files": cached["files"], "count": cached["count"],
                          "bytes": cached["bytes"], "empty_dirs": [],
                          "skipped": cached["skipped"],
                          "too_many": False, "too_big": False}
                dir_entries = cached["dirs"]
            else:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
            if not picked["files"] and not dir_entries:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "没有可下载的文件（可能已被移除）"}).encode("utf-8"),
                    "application/json")
                return
            fname = _zip_filename(st)
            ascii_name = "".join(ch for ch in fname.encode("ascii", "ignore").decode("ascii")
                                 if ch.isprintable()).lstrip("-. ") or "peek.zip"
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                 % (ascii_name.replace("\\", "").replace('"', ""),
                                    _quote(fname, safe="-._~")))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                # 流式：没有 Content-Length，靠关闭连接定界（HTTP/1.0 语义）
                self.close_connection = True
                self.end_headers()
                self._write_zip(st, picked["files"], dir_entries)
            except OSError:
                # 客户端中途取消 / 连接被重置：连接已断，回不了错误，静默收场
                pass
        finally:
            if not plan:
                _ZIP_LOCK.release()

    def _write_zip(self, st, picked, dir_entries=()):
        """把文件与空目录写进 zip 并直接流到 `wfile`。"""
        names = _zip_arcnames(st, picked)
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for arc in dir_entries:
                zi = zipfile.ZipInfo(arc, date_time=time.localtime()[:6])
                zi.external_attr = (0o40755 << 16) | 0x10
                zi.compress_type = zipfile.ZIP_STORED
                z.writestr(zi, b"")
            for path, arc in zip(picked, names):
                try:
                    mtime = max(0, int(os.path.getmtime(path)))
                except OSError:
                    mtime = 0
                # ZIP 的 date_time 不接受 1980 年以前（也兜住 0/缺失的时间戳）
                stamp = time.localtime(max(mtime, 315532800))[:6]
                zi = zipfile.ZipInfo(arc, date_time=stamp)
                # 服务模式的 download 只打包不压缩（预览 zip 仍按类型压缩）
                zi.compress_type = (zipfile.ZIP_STORED if st.get("service")
                                    else _zip_compress_type(path))
                zi.external_attr = 0o600 << 16
                try:
                    src = _zip_open_checked(st, path)
                except OSError:
                    src = None
                if src is None:
                    continue          # 预扫描后被删/无权限/被换成软链：跳过，不让整包失败
                try:
                    with src, z.open(zi, "w") as dst:
                        shutil.copyfileobj(src, dst, 65536)
                except OSError:
                    continue
