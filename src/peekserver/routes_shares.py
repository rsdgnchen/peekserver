# routes_shares.py — 链接 send/receive 路由 mixin
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import os
import secrets
import shutil
import socket
import sqlite3
import time
import zipfile
from html import escape as _html_escape
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import unquote as _unquote
from urllib.parse import urlsplit as _urlsplit

try:
    from .auth import (
        _auth_audit,
        _auth_connect,
        _auth_origin_ok,
        _client_ip,
        _csp_nonce,
        _login_csp,
        _page_csp,
    )
    from .config import (
        _PEEK_VERSION,
    )
    from .core import (
        _EDIT_MAX_BYTES,
        _FsError,
        _temp_unmark,
        _upload_free_bytes,
    )
    from .fs import (
        _fs_edit,
    )
    from .preview import (
        _NOSCRIPT_MAX,
        _ZIP_LOCK,
        _fmt_ttl_left,
        _json_for_script,
        _noscript_note,
        _service_counts,
    )
    from .settings import (
        _ACCENT_DEFAULT,
        _accent_current,
    )
    from .shares import (
        _SHARE_EDIT_EXTS,
        _SHARE_EDIT_LIMIT_MAX,
        _SHARE_EDIT_LOCK,
        _SHARE_HISTORY_MAX_BYTES,
        _SHARE_MODES,
        _SHARE_RECV_IDLE_TIMEOUT,
        _SHARE_RECV_MAX_FILES,
        _SHARE_RECV_MAX_SECONDS,
        _SHARE_RECV_SLOTS,
        _SHARE_TASK_MAX,
        _qr_svg,
        _share_active,
        _share_by_id,
        _share_clean,
        _share_count,
        _share_create,
        _share_edit_remaining,
        _share_editable_item,
        _share_edited_list,
        _share_history_bytes,
        _share_ids,
        _share_items,
        _share_list,
        _share_lookup,
        _share_manifest,
        _share_mt,
        _share_previewable,
        _share_public_items,
        _share_qr_origin,
        _share_receive_target,
        _share_recv_add,
        _share_recv_limiter,
        _share_recv_lock,
        _share_recv_publish,
        _share_regenerate,
        _share_resolve,
        _share_revision_dir,
        _share_revision_drop,
        _share_revision_file,
        _share_revision_public,
        _share_revision_row,
        _share_revision_rows,
        _share_revoke,
        _share_task_flip,
        _share_task_item,
        _share_touch,
        _ShareError,
        _wants_json,
    )
    from .template import (
        _INDEX_TEMPLATE,
        _SHARE_UNLOCK_TEMPLATE,
    )
    from .upload import (
        _ContentLengthReader,
        _recv_upload_budget,
        _upload_boundary,
        _upload_receive,
        _UploadError,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


class _ShareRoutes:
    """链接 send/receive 路由。"""

    def _share_send_html(self, body, status=200, cookies=(), *, nonce, login=False):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         _login_csp(nonce) if login else _page_csp(nonce))
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _render_share_closed(self, share, hint, status=410, state="ended"):
        """链接到期/撤销/文件不可用时的说明页；无输入、无解锁。

        用静态命令行补回被 `noinput` 隐藏的 38px 行，显示
        `$ send: ended` / `$ receive: ended`；文件不可用时 state="unavailable"。
        """
        mode = (share.get("mode") or "send") if share else "share"
        direction = "receive" if mode == "receive" else "send"
        hint_html = _html_escape(hint or "链接已不可用")
        nonce = _csp_nonce()
        page = (_SHARE_UNLOCK_TEMPLATE
                .replace("__ACCENT__", _ACCENT_DEFAULT)
                .replace("__MODE__", "receive" if mode == "receive" else "share")
                .replace("__FORM_ACTION__", "#")
                .replace("__FORM_CLASS__", " static")
                .replace("__VERSION__", _PEEK_VERSION)
                .replace("__CSRF__", "")
                .replace("__NEXT__", "")
                .replace("__FIELD__", direction)
                .replace("__INPUT_NAME__", "code")
                .replace("__INPUT_ATTRS__", 'type="text" disabled')
                .replace("__SUBMIT__", "open")
                .replace("__ENDED__", _html_escape(state))
                .replace("__FOOTER__", "upload only" if mode == "receive" else "read-only")
                .replace("__HINT__", hint_html)
                .replace("__WAIT__", "0")
                .replace("__HINT_CLASS__", " error")
                .replace("__CSP_NONCE__", nonce))
        self._share_send_html(page, status=status, nonce=nonce, login=True)

    def _handle_share_manifest(self, base, share):
        """JSON 清单；send 无可下载项时与 HTML 一样回 410。"""
        payload = _share_manifest(base, share)
        extra = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
        if (share.get("mode") or "send") == "send" and not payload.get("files"):
            self._send_json({"api": 1, "success": False,
                             "error": "分享的文件已不可用"}, status=410, extra=extra)
            return
        self._send_json(payload, extra=extra)

    def _render_share_view(self, base, share):
        items = _share_public_items(base, share)
        if not items:
            self._render_share_closed(
                share, "分享的文件已不可用", state="unavailable")
            return
        now = time.time()
        ttl_left = max(0, int(float(share["expires_at"]) - now))
        # 主人可选的分享标题；接收方顶栏显示标题，空标题仍显示 share。
        share_title = (share.get("title") or "").strip()
        scope_name = share_title or "share"
        edit_limit = int(share.get("edit_limit") or 0)
        edit_round = int(share.get("edit_round") or 0)
        share_editable = bool(share.get("allow_edit") and share.get("edit_open")
                              and edit_limit > 0 and 0 < edit_round <= edit_limit)
        token = share["token"]
        files = []
        for item in items:
            ordv = int(item["ord"])
            pv_ok = _share_previewable(item["path"])
            files.append({
                "k": str(ordv), "n": item["name"], "t": item["kind"],
                "s": int(item["size"]), "mt": float(item.get("mtime") or 0),
                "d": "/s/%s/f/%d" % (token, ordv),
                "u": ("/s/%s/p/%d" % (token, ordv)) if pv_ok else "#",
                "p": "", "w": 1 if _share_editable_item(base, share, item) else 0,
                "tk": 1 if _share_task_item(base, share, item) else 0,
                "ur": int(item.get("used_round") or 0),
                "dl": 0 if pv_ok else 1, "tx": 0,
            })
        nonce = _csp_nonce()
        accent = _accent_current(base.get("data_dir") or "")
        share_ns = "\n".join(
            "<li>%s</li>" % _html_escape(it["name"]) for it in items[:_NOSCRIPT_MAX])
        ns_note = _noscript_note(len(items))
        if ns_note:
            share_ns += "\n" + ns_note
        page = (_INDEX_TEMPLATE
                .replace("__ACCENT__", accent)
                .replace("__SCOPE_TITLE__", _html_escape(scope_name))
                .replace("__SCOPE_ROOTS__", "")
                .replace("__PAGE_TITLE__", _html_escape("PeekServer · " + scope_name))
                .replace("__TTL__", _fmt_ttl_left(ttl_left))
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TOKEN__", token)
                .replace("__CSRF__", "")
                .replace("__USERNAME__", "share")
                .replace("__BASE__", "/s/" + token)
                .replace("__SERVICE__", "0")
                .replace("__UPLOAD__", "0")
                .replace("__WATCH_SIG__", "")
                .replace("__EPOCH__", "")
                .replace("__REV__", "null")
                .replace("__SHOW_HIDDEN__", "0")
                .replace("__ROOT_NAMES__", "{}")
                .replace("__ROOT_IDS__", "{}")
                .replace("__ROOT_READONLY__", "{}")
                .replace("__RECV_VIEW__", "0")
                .replace("__RECV_CAP__", "0")
                .replace("__RECV_BYTES__", "0")
                .replace("__RECV_FILES__", "0")
                .replace("__TRASH_COUNT__", "0")
                .replace("__SHARE_COUNT__", "0")
                .replace("__HOSTING_COUNT__", "0")
                .replace("__HOSTING_CAP__", "0")
                .replace("__PLUGINS__", "[]")
                .replace("__SHARE_VIEW__", "1")
                .replace("__USB_VIEW__", "0")
                .replace("__ADMIN_URL__", '""')
                .replace("__HOST_VIEW__", "0")
                .replace("__SHARE_ALLOW_EDIT__", "1" if share_editable else "0")
                .replace("__EDITED_COUNT__", "0")
                .replace("__SHARE_EDIT_BYTES__", str(_share_history_bytes(
                    base.get("data_dir") or "", int(share["id"]))))
                .replace("__SHARE_EDIT_CAP__", str(_SHARE_HISTORY_MAX_BYTES))
                .replace("__SHARE_STATUS__", "editable" if share_editable else "read-only")
                .replace("__SHARE_TTL__", str(ttl_left))
                .replace("__TRASH_RETENTION__", "0")
                .replace("__TRASH_RETENTION_SRC__", "default")
                .replace("__NOSCRIPT__", share_ns)
                .replace("__ROOTS__", "[]")
                .replace("__DIRS__", "[]")
                .replace("__DIRMAP__", "{}")
                .replace("__FILES__", _json_for_script(files))
                .replace("__CSP_NONCE__", nonce))
        self._share_send_html(page, nonce=nonce)
        _share_touch(base.get("data_dir") or "", share["id"])

    def _render_share_receive(self, base, share):
        """receive 链接的接收方页面——复用分享壳，只给 dropzone + 本次会话列表。"""
        now = time.time()
        ttl_left = max(0, int(float(share["expires_at"]) - now))
        title = (share.get("title") or "").strip() or "receive"
        nonce = _csp_nonce()
        recv_cap = int(share.get("recv_cap") or 0)
        recv_bytes = int(share.get("recv_bytes") or 0)
        recv_files = int(share.get("recv_files") or 0)
        accent = _accent_current(base.get("data_dir") or "")
        page = (_INDEX_TEMPLATE
                .replace("__ACCENT__", accent)
                .replace("__SCOPE_TITLE__", _html_escape(title))
                .replace("__SCOPE_ROOTS__", "")
                .replace("__PAGE_TITLE__", _html_escape("PeekServer · " + title))
                .replace("__TTL__", _fmt_ttl_left(ttl_left))
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TOKEN__", share["token"])
                .replace("__CSRF__", "")
                .replace("__USERNAME__", "receive")
                .replace("__BASE__", "/s/" + share["token"])
                .replace("__SERVICE__", "0")
                .replace("__UPLOAD__", "0")
                .replace("__WATCH_SIG__", "")
                .replace("__EPOCH__", "")
                .replace("__REV__", "null")
                .replace("__SHOW_HIDDEN__", "0")
                .replace("__ROOT_NAMES__", "{}")
                .replace("__ROOT_IDS__", "{}")
                .replace("__ROOT_READONLY__", "{}")
                .replace("__TRASH_COUNT__", "0")
                .replace("__SHARE_COUNT__", "0")
                .replace("__HOSTING_COUNT__", "0")
                .replace("__HOSTING_CAP__", "0")
                .replace("__PLUGINS__", "[]")
                .replace("__SHARE_VIEW__", "1")
                .replace("__USB_VIEW__", "0")
                .replace("__ADMIN_URL__", '""')
                .replace("__HOST_VIEW__", "0")
                .replace("__SHARE_ALLOW_EDIT__", "0")
                .replace("__EDITED_COUNT__", "0")
                .replace("__SHARE_EDIT_BYTES__", "0")
                .replace("__SHARE_EDIT_CAP__", str(_SHARE_HISTORY_MAX_BYTES))
                .replace("__SHARE_STATUS__", "upload only")
                .replace("__SHARE_TTL__", str(ttl_left))
                .replace("__TRASH_RETENTION__", "0")
                .replace("__TRASH_RETENTION_SRC__", "default")
                .replace("__NOSCRIPT__", "<li>receive only — enable JavaScript to upload</li>")
                .replace("__ROOTS__", "[]")
                .replace("__DIRS__", "[]")
                .replace("__DIRMAP__", "{}")
                .replace("__FILES__", "[]")
                .replace("__RECV_VIEW__", "1")
                .replace("__RECV_CAP__", str(recv_cap))
                .replace("__RECV_BYTES__", str(recv_bytes))
                .replace("__RECV_FILES__", str(recv_files))
                .replace("__CSP_NONCE__", nonce))
        self._share_send_html(page, nonce=nonce)
        _share_touch(base.get("data_dir") or "", share["id"])

    def _handle_share_get(self, base):
        raw, _sep, query = _unquote(self.path).partition("?")
        wants_json = _wants_json(self.headers.get("Accept", ""), query)
        if not raw.startswith("/s/"):
            if wants_json:
                self._send_json({"api": 1, "success": False, "error": "not found"},
                                status=404)
            else:
                self.send_error(404)
            return
        token, _sep, rest = raw[3:].partition("/")
        share = _share_lookup(base.get("data_dir") or "", token)
        if not share:
            if wants_json:
                self._send_json({"api": 1, "success": False, "error": "not found"},
                                status=404)
            else:
                self.send_error(404)
            return
        if not _share_active(share):
            if wants_json:
                self._send_json({"api": 1, "success": False,
                                 "error": "链接已过期或已撤销"}, status=410)
            else:
                self._render_share_closed(share, "链接已过期或已撤销")
            return
        if wants_json and rest == "":
            self._handle_share_manifest(base, share)
            return
        if (share.get("mode") or "send") == "receive":
            if rest != "":
                self.send_error(404)
                return
            self._render_share_receive(base, share)
            return
        if rest == "":
            self._render_share_view(base, share)
            return
        if rest == "zip":
            items = _share_public_items(base, share)
            if not items:
                self._render_share_closed(
                    share, "分享的文件已不可用", state="unavailable")
                return
            wanted = set()
            for chunk in _parse_qs(query).get("ords", []):
                for part in chunk.split(","):
                    if part.strip().isdigit():
                        wanted.add(int(part))
            if wanted:
                items = [it for it in items if int(it["ord"]) in wanted]
                if not items:
                    self.send_error(404)
                    return
            self._share_send_zip(share, items)
            return
        if rest.startswith("p/"):
            try:
                ordv = int(rest[2:])
            except (TypeError, ValueError):
                self.send_error(404)
                return
            item = next((it for it in _share_items(base.get("data_dir") or "",
                                                   share["id"])
                         if int(it["ord"]) == ordv), None)
            path = _share_resolve(base, item) if item else None
            if path is None or not _share_previewable(path):
                self.send_error(404)
                return
            _share_touch(base.get("data_dir") or "", share["id"])
            self._serve_file(path, no_store=True)     # inline；HTML/SVG/PDF 不会到这里
            return
        if rest.startswith("f/"):
            try:
                ordv = int(rest[2:])
            except (TypeError, ValueError):
                self.send_error(404)
                return
            item = next((it for it in _share_items(base.get("data_dir") or "",
                                                   share["id"])
                         if int(it["ord"]) == ordv), None)
            path = _share_resolve(base, item) if item else None
            if path is None:
                self.send_error(404)
                return
            _share_touch(base.get("data_dir") or "", share["id"])
            self._serve_file(path, download=True, no_store=True)
            return
        if rest == "unlock":
            self.send_error(404)
            return
        self.send_error(404)

    def _handle_share_post(self, base):
        """分享页匿名 POST 分派（revoke / edit / task）。"""
        raw = _unquote(self.path).split("?", 1)[0]
        token, _sep, rest = raw[3:].partition("/") if raw.startswith("/s/") else ("", "", "")
        share = _share_lookup(base.get("data_dir") or "", token)
        if not share:
            self.send_error(404)
            return
        if not _share_active(share):
            self._send_json({"success": False, "error": "链接已过期或已撤销"},
                            status=410)
            return
        mode = share.get("mode") or "send"
        if rest == "u":
            if mode != "receive":
                self.send_error(404)
                return
            self._handle_share_receive_upload(base, share)
            return
        if mode == "receive" and rest != "revoke":
            self.send_error(404)
            return
        if rest == "revoke":
            self._handle_share_revoke_recipient(base, share)
            return
        if rest.startswith("w/"):
            try:
                ordv = int(rest[2:])
            except ValueError:
                self.send_error(404)
                return
            self._handle_share_edit(base, share, ordv)
            return
        if rest.startswith("t/"):
            try:
                ordv = int(rest[2:])
            except ValueError:
                self.send_error(404)
                return
            self._handle_share_task(base, share, ordv)
            return
        self.send_error(404)

    def _handle_share_receive_upload(self, base, share):
        """匿名接收方上传。per-share 锁 + 全局 2 slots，读 body 不占全局锁。"""
        self.close_connection = True
        data_dir = base.get("data_dir") or ""
        tmp = None
        final = None
        share_lock = None
        slot = False

        def fail(message, status, code=None):
            self.close_connection = True
            payload = {"success": False, "error": message}
            if code:
                payload["code"] = code
            self._send_json(payload, status=status,
                            extra={"Connection": "close"})

        def precheck(fresh):
            if not _share_active(fresh):
                fail("链接已过期或已撤销", 410)
                return None
            target = _share_receive_target(base, fresh)
            if target is None:
                fail("接收目录已不可用", 410)
                return None
            cap = int(fresh.get("recv_cap") or 0)
            used = int(fresh.get("recv_bytes") or 0)
            files = int(fresh.get("recv_files") or 0)
            remaining = cap - used
            if cap <= 0 or remaining <= 0 or files >= _SHARE_RECV_MAX_FILES:
                fail("接收链接容量已满", 413, "full")
                return None
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                fail("缺少 Content-Length", 411)
                return None
            try:
                length = int(raw_len)
            except (TypeError, ValueError):
                fail("Content-Length 无效", 400)
                return None
            if length < 0:
                fail("Content-Length 无效", 400)
                return None
            boundary = _upload_boundary(self.headers.get("Content-Type", ""))
            if boundary is None:
                fail("请求不是 multipart/form-data", 400)
                return None
            free = _upload_free_bytes(target)
            budget, disk_limited = _recv_upload_budget(remaining, free)
            if budget <= 0:
                fail("磁盘空间不足", 507)
                return None
            if length > budget + 64 * 1024:
                if disk_limited:
                    fail("磁盘空间不足", 507)
                else:
                    fail("接收链接容量已满", 413, "full")
                return None
            return target, length, budget, boundary, disk_limited

        if not self._share_action_ok():
            return
        fresh = _share_lookup(data_dir, share["token"])
        ready = precheck(fresh)
        if ready is None:
            return
        share_lock = _share_recv_lock(fresh["id"])
        if not share_lock.acquire(blocking=False):
            fail("同一链接另一个上传正在进行", 429)
            return
        disk_limited = False
        try:
            if not _SHARE_RECV_SLOTS.acquire(blocking=False):
                fail("上传并发已满，请稍后重试", 429)
                return
            slot = True
            fresh = _share_lookup(data_dir, share["token"])
            ready = precheck(fresh)
            if ready is None:
                return
            target, _length, budget, boundary, disk_limited = ready
            old_timeout = None
            try:
                old_timeout = self.connection.gettimeout()
                self.connection.settimeout(_SHARE_RECV_IDLE_TIMEOUT)
            except OSError:
                old_timeout = None
            try:
                tmp, original, size = _upload_receive(
                    _ContentLengthReader(self.rfile, _length), boundary, target, budget,
                    deadline=time.monotonic() + _SHARE_RECV_MAX_SECONDS,
                    limiter=_share_recv_limiter(fresh["id"],
                                                fresh.get("recv_speed") or 0))
            finally:
                if old_timeout is not None:
                    try:
                        self.connection.settimeout(old_timeout)
                    except OSError:
                        pass
            fresh = _share_lookup(data_dir, share["token"])
            if not _share_active(fresh):
                fail("链接已过期或已撤销", 410)
                return
            name, final = _share_recv_publish(tmp, target, original)
            _temp_unmark(tmp)
            tmp = None
            try:
                recv_files, recv_bytes, recv_cap = _share_recv_add(
                    data_dir, fresh["id"], size)
            except _UploadError:
                try:
                    os.unlink(final)
                except OSError:
                    pass
                final = None
                raise
            final = None
            _auth_audit(data_dir, "share_receive", share_id=int(fresh["id"]),
                        name=name, bytes=int(size), ip=self._ip(base))
            self._send_json({
                "success": True, "name": name, "size": int(size),
                "recv_files": recv_files, "recv_bytes": recv_bytes,
                "recv_cap": recv_cap, "remaining": max(0, recv_cap - recv_bytes),
            })
        except socket.timeout:
            fail("上传超时", 408)
        except _UploadError as exc:
            if disk_limited and exc.status == 413:
                fail("磁盘空间不足", 507)
            else:
                fail(exc.message, exc.status, exc.code)
        except OSError:
            fail("写入失败，请检查磁盘空间", 507)
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            if final:
                try:
                    os.unlink(final)
                except OSError:
                    pass
            if slot:
                _SHARE_RECV_SLOTS.release()
            if share_lock is not None:
                share_lock.release()

    def _share_action_ok(self):
        """分享动作只校验 Origin（有则校验）；token 本身即凭据，不再要 CSRF。

        `Origin: null` 是 opaque origin（沙箱 iframe/隐私模式），不是同源证据；
        分享写操作直接拒绝。缺 Origin 的 curl/CLI 仍允许。
        """
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() == "null":
            self._send_json({"success": False, "error": "来源校验失败"}, status=403)
            return False
        if not _auth_origin_ok(self):
            self._send_json({"success": False, "error": "来源校验失败"}, status=403)
            return False
        return True

    def _handle_share_edit(self, base, share, ordv):
        """分享编辑；读完 body 复查 active，锁内做轮次/预算/备份/写盘。"""
        if not self._share_action_ok():
            return
        try:
            data = self._read_json(limit=_EDIT_MAX_BYTES * 2 + 8192)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        data_dir = base.get("data_dir") or ""
        with _SHARE_EDIT_LOCK:
            # 可能已在锁上排队；进入锁后重新读取并复查 active。
            fresh = _share_lookup(data_dir, share["token"])
            if not _share_active(fresh):
                self._send_json({"success": False, "error": "链接已过期或已撤销"},
                                status=410)
                return
            return self._share_edit_locked(base, fresh, ordv, data)

    def _share_edit_locked(self, base, share, ordv, data):
        """调用方持 _SHARE_EDIT_LOCK；share 必须是刚复查过的 fresh 行。"""
        data_dir = base.get("data_dir") or ""
        edit_limit = int(share.get("edit_limit") or 0)
        edit_round = int(share.get("edit_round") or 0)
        if not (share.get("allow_edit") and share.get("edit_open")
                and edit_limit > 0 and 0 < edit_round <= edit_limit):
            self._send_json({"success": False, "error": "该分享未开放编辑"}, status=403)
            return
        content = data.get("content")
        editor = "anonymous"
        mt, mt_error = _share_mt(data.get("mt"))
        if mt_error:
            self._send_json({"success": False, "error": mt_error}, status=400)
            return
        if not isinstance(content, str):
            self._send_json({"success": False, "error": "content 必须是字符串"}, status=400)
            return
        try:
            items = _share_items(data_dir, int(share["id"]))
        except (TypeError, ValueError):
            items = []
        item = next((it for it in items if int(it.get("ord") or 0) == ordv), None)
        if item is None:
            self.send_error(404)
            return
        path = _share_resolve(base, item)
        if path is None:
            self.send_error(404)
            return
        item["path"] = path
        try:
            item["size"] = os.path.getsize(path)
        except OSError:
            self.send_error(404)
            return
        if os.path.splitext(path)[1].lower() not in _SHARE_EDIT_EXTS:
            self._send_json({"success": False, "error": "该类型不支持编辑"}, status=400)
            return
        if int(item.get("used_round") or 0) >= edit_round:
            self._send_json({"success": False, "error": "本轮编辑已使用，等待分享者重新开放"},
                            status=403)
            return
        if not _share_editable_item(base, share, item):
            self._send_json({"success": False, "error": "文件不可编辑"}, status=403)
            return
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            self.send_error(404)
            return
        if len(raw) > _EDIT_MAX_BYTES:
            self._send_json({"success": False, "error": "文件超过编辑上限"}, status=413)
            return
        try:
            cur_mt = os.path.getmtime(path)
        except OSError:
            self.send_error(404)
            return
        if mt is not None and abs(cur_mt - mt) > 0.001:
            self._send_json({"success": False, "error": "文件已被修改，请刷新后重试"},
                            status=409)
            return
        # 内容未变：不备份、不消耗本轮。
        try:
            original = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            self._send_json({"success": False, "error": "文件不是 UTF-8，不能编辑"},
                            status=400)
            return
        text = content.replace("\r\n", "\n")
        if "\r\n" in original:
            text = text.replace("\n", "\r\n")
        try:
            new_bytes = text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf")
                                    else "utf-8")
        except UnicodeEncodeError:
            self._send_json({"success": False, "error": "内容编码失败"}, status=400)
            return
        if new_bytes == raw:
            self._send_json({"success": True, "s": len(raw), "mt": cur_mt,
                             "used_round": int(item.get("used_round") or 0),
                             "history_bytes": _share_history_bytes(data_dir, share["id"])})
            return
        if len(new_bytes) > _EDIT_MAX_BYTES:
            self._send_json({"success": False, "error": "文件超过编辑上限"}, status=413)
            return
        history_bytes = _share_history_bytes(data_dir, share["id"])
        if history_bytes + len(raw) > _SHARE_HISTORY_MAX_BYTES:
            self._send_json({"success": False, "error": "编辑历史预算已满",
                             "code": "backup_full"}, status=409)
            return
        rev_dir = _share_revision_dir(data_dir, int(share["id"]))
        fname = "%d-%s" % (int(time.time() * 1000), secrets.token_hex(6))
        rev_path = os.path.join(rev_dir, fname)
        revision_id = 0
        try:
            os.makedirs(rev_dir, mode=0o700, exist_ok=True)
            fd = os.open(rev_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, raw)
            finally:
                os.close(fd)
            conn = _auth_connect(data_dir)
            try:
                cur = conn.execute(
                    "INSERT INTO share_revisions(share_id,ord,name,share_label,"
                    "root_alias,root_hash,rel,editor,size,round,kind,file,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (int(share["id"]), ordv, item.get("name") or os.path.basename(path),
                     "share #%d" % int(share["id"]), item.get("root_alias") or "",
                     item.get("root_hash") or "", item.get("rel") or "", editor, len(raw),
                     edit_round, "pre_save", fname, time.time()))
                revision_id = int(cur.lastrowid or 0)
                conn.commit()
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            try:
                os.unlink(rev_path)
            except OSError:
                pass
            self._send_json({"success": False, "error": "备份失败，未写入"}, status=500)
            return
        edit_st = {"files": {str(ordv): path},
                   "roots_real": base.get("roots_real") or [],
                   "root_read_only": base.get("root_read_only") or {}}
        try:
            res = _fs_edit(edit_st, str(ordv), content,
                           mt if mt is not None else cur_mt)
        except _FsError as exc:
            _share_revision_drop(data_dir, revision_id, rev_path)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            conn = _auth_connect(data_dir)
            try:
                conn.execute(
                    "UPDATE share_items SET used_round=?, size=? WHERE share_id=? AND ord=?",
                    (edit_round, int(res["s"]), int(share["id"]), ordv))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error:
            _auth_audit(data_dir, "share_edit_ledger_failed",
                        share_id=int(share["id"]), ord=ordv,
                        ip=_client_ip(self, base.get("auth") or {}))
            self._send_json({"success": False, "error": "分享账本更新失败，请稍后重试"},
                            status=500)
            return
        _auth_audit(data_dir, "share_edit", share_id=int(share["id"]), ord=ordv,
                    editor=editor, bytes=int(res["s"]), round=edit_round,
                    ip=_client_ip(self, base.get("auth") or {}))
        self._send_json({"success": True, "s": res["s"], "mt": res["mt"],
                         "used_round": edit_round,
                         "history_bytes": _share_history_bytes(data_dir, share["id"])})

    def _handle_share_task(self, base, share, ordv):
        """分享页 md 任务勾选；body 后复查 active，锁内翻转。"""
        if not self._share_action_ok():
            return
        try:
            data = self._read_json(limit=_SHARE_TASK_MAX * 2 + 8192)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        data_dir = base.get("data_dir") or ""
        with _SHARE_EDIT_LOCK:
            # 排队期间撤销/关闭也必须在锁内复查。
            fresh = _share_lookup(data_dir, share["token"])
            if not _share_active(fresh):
                self._send_json({"success": False, "error": "链接已过期或已撤销"},
                                status=410)
                return
            return self._share_task_locked(base, fresh, ordv, data)

    def _share_task_locked(self, base, share, ordv, data):
        if not (share.get("allow_edit") and share.get("edit_open")
                and int(share.get("edit_limit") or 0) > 0):
            self._send_json({"success": False, "error": "该分享未开放编辑"}, status=403)
            return
        content = data.get("content")
        if not isinstance(content, str):
            self._send_json({"success": False, "error": "content 必须是字符串"},
                            status=400)
            return
        mt, mt_error = _share_mt(data.get("mt"))
        if mt_error:
            self._send_json({"success": False, "error": mt_error}, status=400)
            return
        data_dir = base.get("data_dir") or ""
        try:
            items = _share_items(data_dir, int(share["id"]))
        except (TypeError, ValueError):
            items = []
        item = next((it for it in items if int(it.get("ord") or 0) == ordv), None)
        if item is None:
            self.send_error(404)
            return
        path = _share_resolve(base, item)
        if path is None:
            self.send_error(404)
            return
        item["path"] = path
        try:
            item["size"] = os.path.getsize(path)
        except OSError:
            self.send_error(404)
            return
        if not _share_task_item(base, share, item):
            self._send_json({"success": False, "error": "该文件不可勾选"},
                            status=403)
            return
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            self.send_error(404)
            return
        if len(raw) > _SHARE_TASK_MAX:
            self._send_json({"success": False, "error": "文件超过勾选上限"},
                            status=413)
            return
        try:
            cur_mt = os.path.getmtime(path)
        except OSError:
            self.send_error(404)
            return
        if mt is not None and abs(cur_mt - mt) > 0.001:
            self._send_json({"success": False, "error": "文件已被修改，请刷新后重试"},
                            status=409)
            return
        try:
            old_text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeDecodeError:
            self._send_json({"success": False, "error": "文件不是 UTF-8，不能编辑"},
                            status=400)
            return
        if not _share_task_flip(old_text, content.replace("\r\n", "\n")):
            self._send_json({"success": False, "error": "只能勾选任务框，不能改其他内容"},
                            status=400)
            return
        edit_st = {"files": {str(ordv): path},
                   "roots_real": base.get("roots_real") or [],
                   "root_read_only": base.get("root_read_only") or {}}
        try:
            res = _fs_edit(edit_st, str(ordv), content,
                           mt if mt is not None else cur_mt)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            conn = _auth_connect(data_dir)
            try:
                conn.execute(
                    "UPDATE share_items SET size=? WHERE share_id=? AND ord=?",
                    (int(res["s"]), int(share["id"]), ordv))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error:
            _auth_audit(data_dir, "share_task_ledger_failed",
                        share_id=int(share["id"]), ord=ordv,
                        ip=_client_ip(self, base.get("auth") or {}))
            self._send_json({"success": False, "error": "分享账本更新失败，请稍后重试"},
                            status=500)
            return
        _auth_audit(data_dir, "share_task", share_id=int(share["id"]), ord=ordv,
                    bytes=int(res["s"]),
                    ip=_client_ip(self, base.get("auth") or {}))
        self._send_json({"success": True, "s": res["s"], "mt": res["mt"]})

    def _handle_share_revoke_recipient(self, base, share):
        """接收方结束分享默认可用（链接即凭据，不再问 allow_revoke）。"""
        if not self._share_action_ok():
            return
        done, errors = _share_revoke({"data_dir": base.get("data_dir") or ""},
                                     [share["id"]])
        _auth_audit(base.get("data_dir") or "", "share_revoke_recipient",
                    share_id=share["id"], ip=_client_ip(self, base.get("auth") or {}))
        self._send_json({"success": bool(done), "done": done, "errors": errors})

    def _share_send_zip(self, share, items):
        if not _ZIP_LOCK.acquire(blocking=False):
            self.send_error(429)
            return
        try:
            used, entries = {}, []
            for item in items:
                name = os.path.basename(item["name"]) or "file"
                if name in used:
                    used[name] += 1
                    stem, ext = os.path.splitext(name)
                    name = "%s (%d)%s" % (stem, used[name], ext)
                else:
                    used[name] = 0
                entries.append((name, item["path"]))
            fname = "share-%s.zip" % "".join(
                ch for ch in share["token"][:8] if ch.isalnum()) or "share.zip"
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"" % fname)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Robots-Tag", "noindex, nofollow")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.close_connection = True
                self.end_headers()
                with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED,
                                     allowZip64=True) as z:
                    for name, path in entries:
                        try:
                            mtime = max(0, int(os.path.getmtime(path)))
                        except OSError:
                            mtime = 0
                        stamp = time.localtime(max(mtime, 315532800))[:6]
                        zi = zipfile.ZipInfo(name, date_time=stamp)
                        zi.compress_type = zipfile.ZIP_STORED
                        zi.external_attr = 0o600 << 16
                        try:
                            src = open(path, "rb")
                        except OSError:
                            continue
                        try:
                            with src, z.open(zi, "w") as dst:
                                shutil.copyfileobj(src, dst, 65536)
                        except OSError:
                            continue
            except OSError:
                pass
        finally:
            _ZIP_LOCK.release()

    def _handle_share_create(self, st):
        try:
            data = self._read_json(limit=512 * 1024)
            mode = str(data.get("mode") or "send").strip().lower()
            if mode not in _SHARE_MODES:
                raise _ShareError(400, "链接方向无效")
            keys = data.get("files")
            if keys is None:
                keys = data.get("keys")
            ttl = data.get("ttl")
            if isinstance(ttl, str) and ttl.isdigit():
                ttl = int(ttl)
            allow_edit = data.get("allow_edit")
            if isinstance(allow_edit, str):
                allow_edit = allow_edit.strip().lower() in ("1", "true", "yes", "on")
            else:
                allow_edit = bool(allow_edit)
            raw_limit = data.get("edit_limit")
            if raw_limit is None or raw_limit == "":
                edit_limit = 1 if allow_edit else 0
            else:
                try:
                    edit_limit = int(raw_limit)
                except (TypeError, ValueError):
                    raise _ShareError(400, "编辑轮数必须是 0-%d" % _SHARE_EDIT_LIMIT_MAX)
                if edit_limit < 0 or edit_limit > _SHARE_EDIT_LIMIT_MAX:
                    raise _ShareError(400, "编辑轮数必须是 0-%d" % _SHARE_EDIT_LIMIT_MAX)
            target_id = data.get("dir")
            if target_id is None:
                target_id = data.get("dir_id")
            recv_cap = 0
            recv_speed = 0
            if mode == "receive":
                try:
                    size_gb = int(data.get("size") or 8)
                except (TypeError, ValueError):
                    raise _ShareError(400, "接收容量只能是 8 G 或 16 G")
                if size_gb not in (8, 16):
                    raise _ShareError(400, "接收容量只能是 8 G 或 16 G")
                recv_cap = size_gb * 1024 ** 3
                try:
                    recv_speed = int(data.get("speed") or 0)
                except (TypeError, ValueError):
                    raise _ShareError(400, "上传限速只能是 30/50/100 MB/s 或不限")
                if recv_speed not in (0, 30, 50, 100):
                    raise _ShareError(400, "上传限速只能是 30/50/100 MB/s 或不限")
            elif target_id or data.get("size") or data.get("speed"):
                raise _ShareError(400, "send 链接不接受目录/容量/限速")
            res = _share_create(st, keys, ttl, allow_edit, edit_limit,
                                data.get("title"), mode=mode, target_id=target_id,
                                recv_cap=recv_cap, recv_speed=recv_speed)
        except (_ShareError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message},
                            status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "share_create",
                    username=st.get("username"), share_id=res["id"],
                    count=res["count"], ttl=ttl, ip=self._ip(st),
                    mode=res.get("mode"), target=res.get("target") or "",
                    recv_cap=int(res.get("recv_cap") or 0),
                    allow_edit=bool(res.get("allow_edit")),
                    edit_limit=int(res.get("edit_limit") or 0))
        self._send_json({
            "success": True, "id": res["id"], "path": "/s/" + res["token"],
            "title": res.get("title") or "",
            "expires_at": res["expires_at"],
            "count": res["count"], "bytes": res["bytes"],
            "mode": res.get("mode") or "send",
            "target": res.get("target") or "",
            "recv_cap": int(res.get("recv_cap") or 0),
            "recv_speed": int(res.get("recv_speed") or 0),
            "recv_files": int(res.get("recv_files") or 0),
            "recv_bytes": int(res.get("recv_bytes") or 0),
            "allow_edit": bool(res.get("allow_edit")),
            "edit_limit": int(res.get("edit_limit") or 0),
            "share_count": _share_count(st),
        })

    def _handle_shares_list(self, st):
        # edited 计数随 shares 列表一起下发，接收方编辑后不用 F5 也能看到子行。
        _counts = _service_counts(st)           # count + edited 一次连接
        self._send_json({"success": True, "items": _share_list(st),
                         "count": _counts["shares"],
                         "edited_count": _counts["edited"]})

    def _handle_share_qr(self, st, share_id):
        """按 share id 出二维码 SVG；URL 不含 token/码，登录态才可取。"""
        share = _share_by_id(st.get("data_dir") or "", share_id)
        if not share:
            self.send_error(404)
            return
        if not _share_active(share):
            # 页面只在 active 时显示二维码；直接请求过期/撤销的也拒绝。
            self.send_error(410)
            return
        origin = _share_qr_origin(self, st)
        if not origin:
            self.send_error(400)
            return
        payload = "%s/s/%s" % (origin, share["token"])
        try:
            # 静区改由页面 CSS 提供，SVG 只画模块，黑区顶部才能与首行对齐。
            svg = _qr_svg(payload, box=0)
        except ValueError:
            self.send_error(500)
            return
        self._send_bytes(svg.encode("utf-8"), "image/svg+xml",
                         extra={"Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff"})

    def _handle_share_edited(self, st):
        self._send_json({"success": True, "items": _share_edited_list(
            st.get("data_dir") or "")})

    def _handle_share_history(self, st):
        query = _parse_qs(_urlsplit(self.path).query)
        try:
            share_id = int((query.get("id") or ["0"])[0])
        except (TypeError, ValueError):
            share_id = 0
        if share_id <= 0:
            self._send_json({"success": False, "error": "分享 id 无效"}, status=400)
            return
        raw_ord = (query.get("ord") or [""])[0]
        ordv = int(raw_ord) if raw_ord.isdigit() else None
        rows = _share_revision_rows(st.get("data_dir") or "", share_id, ordv)
        self._send_json({"success": True,
                         "items": [_share_revision_public(row) for row in rows]})

    def _handle_share_revision_get(self, st, revision_id):
        data_dir = st.get("data_dir") or ""
        row = _share_revision_row(data_dir, revision_id)
        if not row:
            self.send_error(404)
            return
        path = _share_revision_file(data_dir, row["share_id"], row["file"])
        if not path or not os.path.isfile(path):
            self.send_error(404)
            return
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            self.send_error(404)
            return
        self._send_bytes(
            data, "application/octet-stream",
            extra={"Content-Disposition": "attachment; filename=\"revision-%d.bin\""
                   % int(row["id"]), "Cache-Control": "no-store"})

    def _handle_share_edit_admin(self, st):
        try:
            data = self._read_json()
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            share_id = int(data.get("id"))
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "分享 id 无效"}, status=400)
            return
        action = str(data.get("action") or "")
        if action not in ("close", "reopen", "add"):
            self._send_json({"success": False, "error": "未知动作"}, status=400)
            return
        share = _share_by_id(st.get("data_dir") or "", share_id)
        if not share:
            self.send_error(404)
            return
        if not _share_active(share):
            self._send_json({"success": False, "error": "分享已结束"}, status=410)
            return
        limit = int(share.get("edit_limit") or 0)
        roundv = int(share.get("edit_round") or 0)
        if limit <= 0 or not share.get("allow_edit"):
            self._send_json({"success": False, "error": "该分享未开放编辑"}, status=400)
            return
        data_dir = st.get("data_dir") or ""
        conn = _auth_connect(data_dir)
        try:
            if action == "close":
                # close 结束编辑，剩余轮数归零；未用的当前轮/未来轮作废。
                conn.execute(
                    "UPDATE share_items SET used_round=? WHERE share_id=? AND used_round<?",
                    (roundv, share_id, roundv))
                conn.execute(
                    "UPDATE shares SET edit_open=0, edit_limit=? WHERE id=?",
                    (roundv, share_id))
            elif action == "reopen":
                self._send_json({"success": False, "error": "已结束；请点击 0 加一轮"},
                                status=400)
                return
            else:
                # + 加一轮；当前轮已用完则直接进入下一轮。
                unused = conn.execute(
                    "SELECT 1 FROM share_items WHERE share_id=? AND used_round<? LIMIT 1",
                    (share_id, roundv)).fetchone() is not None
                if unused:
                    if limit >= _SHARE_EDIT_LIMIT_MAX:
                        self._send_json({"success": False, "error": "最多 9 轮"}, status=409)
                        return
                    new_limit, new_round = limit + 1, roundv
                elif roundv < limit:
                    new_limit, new_round = limit, roundv + 1
                else:
                    if limit >= _SHARE_EDIT_LIMIT_MAX:
                        self._send_json({"success": False, "error": "最多 9 轮"}, status=409)
                        return
                    new_limit, new_round = limit + 1, roundv + 1
                conn.execute(
                    "UPDATE shares SET edit_limit=?,edit_round=?,edit_open=1,"
                    " allow_edit=1 WHERE id=?", (new_limit, new_round, share_id))
            conn.commit()
        finally:
            conn.close()
        new = _share_by_id(data_dir, share_id) or share
        items = _share_items(data_dir, share_id)
        remaining, can_add = _share_edit_remaining(new, items)
        _auth_audit(data_dir, "share_edit_%s" % action,
                    share_id=share_id, username=st.get("username"),
                    limit=int(new.get("edit_limit") or 0),
                    round=int(new.get("edit_round") or 0), ip=self._ip(st))
        self._send_json({"success": True, "edit_open": bool(new.get("edit_open")),
                         "edit_limit": int(new.get("edit_limit") or 0),
                         "edit_round": int(new.get("edit_round") or 0),
                         "remaining": remaining, "can_add": can_add})

    def _handle_share_revision_delete(self, st):
        try:
            data = self._read_json()
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        ids = _share_ids(data.get("ids"))
        if not ids:
            self._send_json({"success": False, "error": "版本 id 无效"}, status=400)
            return
        data_dir = st.get("data_dir") or ""
        done = 0
        for revision_id in ids:
            row = _share_revision_row(data_dir, revision_id)
            if not row:
                continue
            path = _share_revision_file(data_dir, row["share_id"], row["file"])
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            conn = _auth_connect(data_dir)
            try:
                conn.execute("DELETE FROM share_revisions WHERE id=?", (revision_id,))
                conn.commit()
            finally:
                conn.close()
            done += 1
        _auth_audit(data_dir, "share_revision_delete", username=st.get("username"),
                    count=done, ids=ids, ip=self._ip(st))
        self._send_json({"success": True, "done": done})

    def _handle_share_history_clear(self, st):
        try:
            data = self._read_json()
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            share_id = int(data.get("share_id"))
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "分享 id 无效"}, status=400)
            return
        raw_ord = data.get("ord")
        if raw_ord is None:
            if "ord" in data:
                self._send_json({"success": False, "error": "ord 无效"}, status=400)
                return
            ordv = None
        else:
            if not str(raw_ord).isdigit():
                self._send_json({"success": False, "error": "ord 无效"}, status=400)
                return
            ordv = int(raw_ord)
        data_dir = st.get("data_dir") or ""
        rows = _share_revision_rows(data_dir, share_id, ordv)
        for row in rows:
            path = _share_revision_file(data_dir, row["share_id"], row["file"])
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        conn = _auth_connect(data_dir)
        try:
            if ordv is None:
                conn.execute("DELETE FROM share_revisions WHERE share_id=?", (share_id,))
            else:
                conn.execute("DELETE FROM share_revisions WHERE share_id=? AND ord=?",
                             (share_id, ordv))
            conn.commit()
        finally:
            conn.close()
        _auth_audit(data_dir, "share_history_clear", username=st.get("username"),
                    share_id=share_id, ord=ordv, count=len(rows), ip=self._ip(st))
        self._send_json({"success": True, "done": len(rows)})

    def _handle_share_restore(self, st):
        try:
            data = self._read_json()
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            revision_id = int(data.get("id"))
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "版本 id 无效"}, status=400)
            return
        data_dir = st.get("data_dir") or ""
        row = _share_revision_row(data_dir, revision_id)
        if not row:
            self.send_error(404)
            return
        path = _share_resolve(st, {"root_alias": row.get("root_alias"),
                                   "root_hash": row.get("root_hash") or "",
                                   "rel": row.get("rel")})
        if path is None:
            self._send_json({"success": False, "error": "原文件不可用"}, status=404)
            return
        rev_path = _share_revision_file(data_dir, row["share_id"], row["file"])
        if not rev_path or not os.path.isfile(rev_path):
            self.send_error(404)
            return
        try:
            with open(rev_path, "rb") as fh:
                restore_raw = fh.read()
            with open(path, "rb") as fh:
                current_raw = fh.read()
            cur_mt = os.path.getmtime(path)
        except OSError:
            self.send_error(404)
            return
        history_bytes = _share_history_bytes(data_dir, row["share_id"])
        if history_bytes + len(current_raw) > _SHARE_HISTORY_MAX_BYTES:
            self._send_json({"success": False, "error": "编辑历史预算已满",
                             "code": "backup_full"}, status=409)
            return
        # /先解码再备份；非法版本不产生 pre_restore。
        try:
            text = restore_raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            self._send_json({"success": False, "error": "版本不是 UTF-8"}, status=400)
            return
        # 先备份当前内容，保证 restore 也可回滚。
        rev_dir = _share_revision_dir(data_dir, row["share_id"])
        fname = "%d-%s" % (int(time.time() * 1000), secrets.token_hex(6))
        backup_path = os.path.join(rev_dir, fname)
        backup_id = 0
        try:
            os.makedirs(rev_dir, mode=0o700, exist_ok=True)
            fd = os.open(backup_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, current_raw)
            finally:
                os.close(fd)
            conn = _auth_connect(data_dir)
            try:
                cur = conn.execute(
                    "INSERT INTO share_revisions(share_id,ord,name,share_label,"
                    "root_alias,root_hash,rel,editor,size,round,kind,file,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["share_id"], row["ord"], row["name"], row["share_label"],
                     row.get("root_alias") or "", row.get("root_hash") or "",
                     row.get("rel") or "", "owner",
                     len(current_raw), 0, "pre_restore", fname, time.time()))
                backup_id = int(cur.lastrowid or 0)
                conn.commit()
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            try:
                os.unlink(backup_path)
            except OSError:
                pass
            self._send_json({"success": False, "error": "备份失败，未恢复"}, status=500)
            return
        edit_st = {"files": {"restore": path},
                   "roots_real": st.get("roots_real") or [],
                   "root_read_only": st.get("root_read_only") or {}}
        try:
            res = _fs_edit(edit_st, "restore", text, cur_mt)
        except _FsError as exc:
            _share_revision_drop(data_dir, backup_id, backup_path)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            conn = _auth_connect(data_dir)
            try:
                conn.execute(
                    "UPDATE share_items SET size=? WHERE share_id=? AND ord=?",
                    (int(res["s"]), row["share_id"], row["ord"]))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error:
            _auth_audit(data_dir, "share_restore_ledger_failed",
                        share_id=row["share_id"], ord=row["ord"],
                        ip=self._ip(st))
            self._send_json({"success": False, "error": "分享账本更新失败，请稍后重试"},
                            status=500)
            return
        _auth_audit(data_dir, "share_restore", username=st.get("username"),
                    revision_id=revision_id, share_id=row["share_id"],
                    ord=row["ord"], bytes=int(res["s"]), ip=self._ip(st))
        self._send_json({"success": True, "s": res["s"], "mt": res["mt"]})

    def _handle_share_regenerate(self, st):
        """换 token（同清单、同到期），旧链接立即失效；不延长有效期。"""
        try:
            data = self._read_json()
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        try:
            share_id = int(data.get("id"))
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "链接 id 无效"}, status=400)
            return
        try:
            res = _share_regenerate(st, share_id)
        except _ShareError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "share_regenerate",
                    share_id=share_id, ip=self._ip(st))
        self._send_json({"success": True, "id": res["id"], "path": res["path"],
                         "expires_at": res["expires_at"]})

    def _handle_share_revoke(self, st):
        try:
            data = self._read_json()
            raw = data.get("ids")
            if raw is None:
                raw = data.get("id")
            ids = _share_ids(raw)
        except _FsError:
            self._send_json({"success": False, "error": "请求无效"}, status=400)
            return
        if not ids:
            self._send_json({"success": False, "error": "分享 id 无效"}, status=400)
            return
        done, errors = _share_revoke(st, ids)
        _auth_audit(st.get("data_dir") or "", "share_revoke",
                    username=st.get("username"), count=done, ids=ids, ip=self._ip(st))
        self._send_json({"success": True, "done": done, "errors": errors,
                         "share_count": _share_count(st)})

    def _handle_share_clean(self, st):
        try:
            data = self._read_json()
            ids = _share_ids(data.get("ids"))
        except _FsError:
            self._send_json({"success": False, "error": "请求无效"}, status=400)
            return
        if not ids:
            self._send_json({"success": False, "error": "分享 id 无效"}, status=400)
            return
        done, errors = _share_clean(st, ids)
        _auth_audit(st.get("data_dir") or "", "share_clean",
                    username=st.get("username"), count=done, ids=ids, ip=self._ip(st))
        self._send_json({"success": True, "done": done, "errors": errors,
                         "share_count": _share_count(st)})
