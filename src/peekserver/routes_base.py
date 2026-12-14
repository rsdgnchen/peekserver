# routes_base.py — 服务路由基类 + 组装
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import json
import os
import secrets
import select
import socket
import sys
import time
from html import escape as _html_escape
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import quote as _quote
from urllib.parse import unquote as _unquote
from urllib.parse import urlsplit as _urlsplit

try:
    from .auth import (
        _LOGIN_FLASH_MAX_AGE,
        _auth_attempt_lock,
        _auth_audit,
        _auth_audit_throttled,
        _auth_clear_failures,
        _auth_clear_ip_failures,
        _auth_const_eq,
        _auth_cookie_header,
        _auth_cookie_secure,
        _auth_cookie_value,
        _auth_create_session,
        _auth_delete_session,
        _auth_get_session,
        _auth_ip_key,
        _auth_ip_lock_left,
        _auth_lock_status,
        _auth_origin_ok,
        _auth_record_failure,
        _auth_record_ip_failure,
        _auth_safe_next,
        _auth_stderr_allowed,
        _auth_verify_user,
        _client_ip,
        _csp_nonce,
        _healthz_payload,
        _login_csp,
        _login_flash_hint,
        _login_flash_value,
    )
    from .config import (
        _PEEK_VERSION,
    )
    from .core import (
        _SERVICE_LOGIN_CSRF_COOKIE,
        _SERVICE_LOGIN_FLASH_COOKIE,
        _SERVICE_SESSION_COOKIE,
        _STATE_LOCK,
        _FsError,
        _index_type,
        _redact_access_log,
    )
    from .fs import (
        _FS_JSON_MAX,
    )
    from .hosting import (
        _HOSTING_INLINE_EXTS,
        _hosting_cap_mode,
        _hosting_count,
        _hosting_delete,
        _hosting_folder_file,
        _hosting_is_local,
        _hosting_list,
        _hosting_lookup,
        _hosting_origin,
        _hosting_publish,
        _hosting_reset,
        _hosting_resolve,
        _hosting_rotate,
        _hosting_scan,
        _hosting_set_cap,
        _HostingError,
    )
    from .preview import (
        _NOSCRIPT_MAX,
        _BodyError,
        _json_for_script,
        _noscript_note,
        _PreviewHandler,
        _service_rebuild_index,
    )
    from .routes_files import _FileRoutes
    from .routes_plugins import _PluginRoutes
    from .routes_shares import _ShareRoutes
    from .settings import (
        _ACCENT_DEFAULT,
        _ACCENT_NAMES,
        _FILTER_SETS_MAX,
        _FILTER_SETS_USAGE,
        _accent_current,
        _accent_parse_command,
        _accent_set,
        _filter_sets_parse_web_command,
        _filter_sets_replace,
        _filter_sets_set,
        _filter_sets_stored,
        _filter_sets_unset,
        _load_settings,
        _save_settings,
        _settings_write_lock,
    )
    from .shares import (
        _SHARE_HISTORY_MAX_BYTES,
    )
    from .template import (
        _INDEX_TEMPLATE,
        _LOGIN_TEMPLATE,
    )
    from .trash import (
        _trash_count_invalidate,
        _trash_purge_expired,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


class _RequestState(dict):
    """请求级 overlay——session 字段留在本请求，共享索引字段委托 base。

    不能浅拷贝 base：`next_key`/`next_dir` 等整数一旦复制，递增只写副本。
    不能直接 `base.update(session)`：多个管理员会话并发会互相覆盖 `csrf`。
    这里只把 session 字段留在请求自己的 dict，其余读写全部落到共享 base。
    """

    _LOCAL_KEYS = frozenset(("csrf", "username", "user_id", "expires_at"))

    def __init__(self, base):
        dict.__init__(self)
        self._base = base

    def __bool__(self):
        # 内部控制字段都在共享 base；空 dict 默认是假，会导致 `_state()` 落回 base。
        return True

    def __getitem__(self, key):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        return self._base[key]

    def __setitem__(self, key, value):
        if key in self._LOCAL_KEYS:
            dict.__setitem__(self, key, value)
        else:
            self._base[key] = value

    def __delitem__(self, key):
        if dict.__contains__(self, key):
            dict.__delitem__(self, key)
        else:
            del self._base[key]

    def __contains__(self, key):
        return dict.__contains__(self, key) or key in self._base

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        return self._base.get(key, default)

    def setdefault(self, key, default=None):
        if key in self._LOCAL_KEYS:
            return dict.setdefault(self, key, default)
        return self._base.setdefault(key, default)

    def update(self, *args, **kwargs):
        for key, value in dict(*args, **kwargs).items():
            self[key] = value


class _ServiceBase(_PreviewHandler):
    """常驻服务路由基类：认证门禁 + /healthz + /login + 公共助手。"""

    server_version = "peekserver"

    def _session(self, base):
        token = _auth_cookie_value(self, _SERVICE_SESSION_COOKIE)
        return _auth_get_session(base.get("data_dir", ""), token)

    def _handle_hosting_get(self, base):
        """公开托管。文件直接服务；文件夹返回只读列表，文件走 /f/<rel>。"""
        raw = _unquote(self.path.split("?", 1)[0])
        if not raw.startswith("/h/"):
            self.send_error(404)
            return
        rest = raw[3:]
        token, _sep, sub = rest.partition("/")
        entry = _hosting_lookup((base or {}).get("data_dir") or "", token)
        if not entry:
            self.send_error(404)
            return
        if entry.get("kind") == "file":
            if sub:
                self.send_error(404)
                return
            src = _hosting_resolve(base, entry)
            if not src:
                self.send_error(404)
                return
            inline = os.path.splitext(src)[1].lower() in _HOSTING_INLINE_EXTS
            self._serve_file(
                src, hosted=True, hosted_inline=inline,
                hosted_name=entry.get("name"),
                hosted_token=entry["token"],
                hosted_data_dir=base.get("data_dir") or "")
            return
        # 文件夹
        if not sub:
            folder = _hosting_resolve(base, entry)
            if not folder:
                self.send_error(404)
                return
            self._render_hosting_folder(base, entry, folder, token,
                                        _accent_current(base.get("data_dir") or ""))
            return
        if not sub.startswith("f/"):
            self.send_error(404)
            return
        src = _hosting_folder_file(base, entry, sub[2:])
        if not src:
            self.send_error(404)
            return
        self._serve_file(
            src, hosted=True, hosted_inline=False,
            hosted_name=os.path.basename(src),
            hosted_token=entry["token"],
            hosted_data_dir=base.get("data_dir") or "")

    def _render_hosting_folder(self, base, entry, folder, token, accent=None):
        """文件夹公开列表：递归平铺相对路径；全部只下载，不做同源预览。

        把共享 state 里的保留命名空间实路径传给 `_hosting_scan`，与 读取侧保护口径一致（发布祖先目录后 data/plugins 等不进入公开列表）。
        """
        items, _truncated = _hosting_scan(
            folder, protected_paths=(base or {}).get("protected_paths") or ())
        files = []
        for rel, path, size, mtime in items:
            ext = os.path.splitext(path)[1].lower()
            url = "/h/%s/f/%s" % (token, _quote(rel, safe="/-._~"))
            files.append({
                "k": rel, "n": rel, "t": _index_type(ext, path),
                "s": int(size), "mt": float(mtime),
                "u": url, "d": url, "p": "", "dir": "",
                "dl": 1, "w": 0, "tk": 0,
            })
        name = entry.get("name") or os.path.basename(folder)
        nonce = _csp_nonce()
        noscript = "\n".join(
            '<li><a href="%s">%s</a></li>' % (
                _html_escape("/h/%s/f/%s" % (token, _quote(rel, safe="/-._~"))),
                _html_escape(rel))
            for rel, _p, _s, _m in items[:_NOSCRIPT_MAX])
        ns_note = _noscript_note(len(items))
        if ns_note:
            noscript += "\n" + ns_note
        page = (_INDEX_TEMPLATE
                .replace("__ACCENT__", accent or _ACCENT_DEFAULT)
                .replace("__SCOPE_TITLE__", _html_escape(name))
                .replace("__SCOPE_ROOTS__", "")
                .replace("__PAGE_TITLE__", _html_escape("PeekServer · " + name))
                .replace("__TTL__", "—")
                .replace("__TTL_LEFT__", "0")
                .replace("__TOKEN__", token)
                .replace("__CSRF__", "")
                .replace("__USERNAME__", "public")
                .replace("__BASE__", "/h/" + token)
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
                .replace("__HOST_VIEW__", "1")
                .replace("__SHARE_ALLOW_EDIT__", "0")
                .replace("__EDITED_COUNT__", "0")
                .replace("__SHARE_EDIT_BYTES__", "0")
                .replace("__SHARE_EDIT_CAP__", str(_SHARE_HISTORY_MAX_BYTES))
                .replace("__SHARE_STATUS__", "read-only")
                .replace("__SHARE_TTL__", "0")
                .replace("__TRASH_RETENTION__", "0")
                .replace("__TRASH_RETENTION_SRC__", "default")
                .replace("__NOSCRIPT__", noscript)
                .replace("__ROOTS__", "[]")
                .replace("__DIRS__", "[]")
                .replace("__FILES__", _json_for_script(files))
                .replace("__CSP_NONCE__", nonce))
        self._share_send_html(page, nonce=nonce)

    def _handle_hosting_publish(self, st):
        """发布选中文件/文件夹；返回绝对 URL（Host + 可选 public_base）。"""
        try:
            data = self._read_json(limit=256 * 1024)
            files = data.get("files")
            dirs = data.get("dirs")
            if files is None:
                files = []
            if dirs is None:
                dirs = []
            if not isinstance(files, list) or not isinstance(dirs, list):
                raise _HostingError(400, "files/dirs 必须是数组")
            traffic = data.get("traffic")
            traffic_mode = None
            if traffic is not None:
                try:
                    traffic_mode = int(traffic)
                except (TypeError, ValueError):
                    raise _HostingError(400, "traffic 只能是 off/8G/16G")
                _hosting_set_cap(st.get("data_dir") or "", traffic_mode)
            items = _hosting_publish(st, files, dirs)
        except (_HostingError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        base = _hosting_origin(self, st)
        local = _hosting_is_local(base) if base else True
        out = []
        for item in items:
            token = item["token"]
            url = (base + "/h/" + token) if base else ("/h/" + token)
            out.append({"token": token, "kind": item["kind"], "name": item["name"],
                        "url": url, "reused": bool(item.get("reused"))})
        _auth_audit(st.get("data_dir") or "", "hosting_publish",
                    username=st.get("username"), count=len(out),
                    kinds=",".join(sorted({it["kind"] for it in out})),
                    cap=traffic_mode, ip=self._ip(st))
        self._send_json({"success": True, "items": out, "local": bool(local),
                         "count": _hosting_count(st.get("data_dir") or ""),
                         "traffic": (traffic_mode if traffic_mode is not None
                                     else _hosting_cap_mode(st.get("data_dir") or ""))})

    def _handle_hosting_list(self, st):
        """管理视图列表；登录态，附绝对 URL。"""
        try:
            data = _hosting_list(st)
        except _HostingError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        base = _hosting_origin(self, st)
        local = _hosting_is_local(base) if base else True
        for item in data["items"]:
            item["url"] = ((base + "/h/" + item["token"]) if base
                           else ("/h/" + item["token"]))
        self._send_json({"success": True, "items": data["items"],
                         "count": data["count"], "cap": data["cap"],
                         "total": data["total"], "local": bool(local)})

    def _handle_hosting_unpublish(self, st):
        try:
            data = self._read_json(limit=64 * 1024)
            done = _hosting_delete(st.get("data_dir") or "", data.get("ids"))
        except (_HostingError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "hosting_unpublish",
                    username=st.get("username"), count=int(done), ip=self._ip(st))
        self._send_json({"success": True, "done": int(done)})

    def _handle_hosting_rotate(self, st):
        try:
            data = self._read_json(limit=64 * 1024)
            token = _hosting_rotate(st.get("data_dir") or "", data.get("id"))
        except (_HostingError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        base = _hosting_origin(self, st)
        url = (base + "/h/" + token) if base else ("/h/" + token)
        _auth_audit(st.get("data_dir") or "", "hosting_rotate",
                    username=st.get("username"), ip=self._ip(st))
        self._send_json({"success": True, "token": token, "url": url,
                         "local": _hosting_is_local(base) if base else True})

    def _handle_hosting_reset(self, st):
        try:
            data = self._read_json(limit=64 * 1024)
            done = _hosting_reset(st.get("data_dir") or "", data.get("ids"))
        except (_HostingError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "hosting_reset",
                    username=st.get("username"), count=int(done), ip=self._ip(st))
        self._send_json({"success": True, "done": int(done)})

    def _handle_hosting_cap(self, st):
        try:
            data = self._read_json(limit=4096)
            cap = data.get("cap")
            try:
                cap = int(cap)
            except (TypeError, ValueError):
                raise _HostingError(400, "cap 只能是 off/8G/16G")
            mode = _hosting_set_cap(st.get("data_dir") or "", cap)
        except (_HostingError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "hosting_cap",
                    username=st.get("username"), cap=int(mode), ip=self._ip(st))
        self._send_json({"success": True, "cap": int(mode)})

    def _redirect(self, location, cookies=(), extra=None):
        self.send_response(303)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _render_login(self, csrf, hint=None, next_path="/", cookies=(), wait=0,
                      error=False, accent=None):
        nonce = _csp_nonce()
        page = (_LOGIN_TEMPLATE
                .replace("__ACCENT__", accent or _ACCENT_DEFAULT)
                .replace("__MODE__", "login")
                .replace("__FORM_ACTION__", "/login")
                .replace("__FORM_CLASS__", "")
                .replace("__VERSION__", _PEEK_VERSION)
                .replace("__CSRF__", _html_escape(csrf))
                .replace("__NEXT__", _html_escape(next_path))
                .replace("__FIELD__", "password")
                .replace("__INPUT_NAME__", "password")
                .replace("__INPUT_ATTRS__",
                         'type="password" autocomplete="current-password" aria-label="密码"')
                .replace("__SUBMIT__", "login")
                .replace("__ENDED__", "")
                .replace("__FOOTER__", "ready")
                .replace("__HINT__", _html_escape(hint or "登录后访问允许根目录"))
                .replace("__WAIT__", str(max(0, int(wait))))
                .replace("__HINT_CLASS__", " error" if error else "")
                .replace("__CSP_NONCE__", nonce))
        extra = {"Cache-Control": "no-store",
                 "Content-Security-Policy": _login_csp(nonce),
                 "X-Frame-Options": "DENY"}
        if cookies:
            extra["Set-Cookie"] = list(cookies)
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8", extra=extra)

    def _handle_login_get(self, base):
        if self._session(base):
            self._redirect("/")
            return
        auth = base.get("auth") or {}
        secure = _auth_cookie_secure(self, auth)
        cookies = []
        csrf = _auth_cookie_value(self, _SERVICE_LOGIN_CSRF_COOKIE)
        if not csrf:
            csrf = secrets.token_urlsafe(24)
            cookies.append(_auth_cookie_header(_SERVICE_LOGIN_CSRF_COOKIE, csrf, 600, secure))
        # 失败提示是一次性 flash——POST 写、GET 读完立即清；刷新是普通 GET，
        # 不再重发失败的 POST，也就不会残留错误提示。
        flash = _auth_cookie_value(self, _SERVICE_LOGIN_FLASH_COOKIE)
        hint, wait = _login_flash_hint(flash)
        if flash:
            cookies.append(_auth_cookie_header(_SERVICE_LOGIN_FLASH_COOKIE, "", 0, secure,
                                               path="/login"))
        next_path = _auth_safe_next(
            (_parse_qs(_urlsplit(self.path).query).get("next") or ["/"])[0])
        self._render_login(csrf, hint=hint, next_path=next_path,
                           cookies=cookies, wait=wait, error=bool(hint),
                           accent=_accent_current(base.get("data_dir") or ""))

    def _login_redirect(self, base, flash, next_path="/", wait=0, cookies=()):
        """登录失败 → 一次性 flash + 303 回 GET /login（PRG，刷新不再重发 POST）。"""
        secure = _auth_cookie_secure(self, base.get("auth") or {})
        cookie = _auth_cookie_header(_SERVICE_LOGIN_FLASH_COOKIE,
                                     _login_flash_value(flash, wait),
                                     _LOGIN_FLASH_MAX_AGE, secure, path="/login")
        target = "/login"
        if next_path and next_path != "/":
            target += "?next=" + _quote(next_path, safe="/-._~")
        # 锁定时保留 Retry-After（脚本/代理可退避；浏览器忽略 303 上的它）。
        extra = {"Retry-After": str(max(1, int(wait)))} if wait else None
        self._redirect(target, cookies=(cookie,) + tuple(cookies), extra=extra)

    def _handle_login_post(self, base):
        try:
            raw = self._read_body(8192, allow_empty=True)
            form = _parse_qs(raw.decode("utf-8", "replace"))
        except _BodyError as exc:
            self.send_error(exc.status)
            return
        auth = base.get("auth") or {}
        ip = _client_ip(self, auth)
        username = auth.get("username", "admin")      # 密码-only，忽略表单 username
        password = (form.get("password") or [""])[0]
        next_path = _auth_safe_next((form.get("next") or ["/"])[0])
        csrf_form = (form.get("csrf") or [""])[0]
        csrf_cookie = _auth_cookie_value(self, _SERVICE_LOGIN_CSRF_COOKIE)
        if not csrf_form or not csrf_cookie or not _auth_const_eq(csrf_form, csrf_cookie):
            # 登录页/CSRF cookie 过期或浏览器未保存 cookie：换新 token 并把
            # 「页面已过期」提示带到 GET，而不是给一个没有上下文的裸 403 页面。
            if _auth_stderr_allowed(("login_csrf", ip)):
                print("[auth] login csrf rejected (cookie=%s)" % bool(csrf_cookie),
                      file=sys.stderr, flush=True)
            new_csrf = secrets.token_urlsafe(24)
            secure = _auth_cookie_secure(self, auth)
            csrf_cookie_header = _auth_cookie_header(_SERVICE_LOGIN_CSRF_COOKIE, new_csrf,
                                                     600, secure)
            self._login_redirect(base, "csrf", next_path, cookies=(csrf_cookie_header,))
            return
        if not _auth_origin_ok(self):
            if _auth_stderr_allowed(("login_origin", ip)):
                print("[auth] login origin rejected (origin=%r host=%r)"
                      % (self.headers.get("Origin") or self.headers.get("Referer"),
                         self.headers.get("Host")), file=sys.stderr, flush=True)
            self._login_redirect(base, "origin", next_path)
            return
        max_failures = int(auth.get("max_failures", 5))
        steps = list(auth.get("lockout_steps") or [900, 3600, 86400])
        ip_key = _auth_ip_key(ip)
        # 把“判锁 → 验密 → 记账”按来源 ip_key 串行。并发请求若都在
        # 首个失败落库前通过判锁，就会各自 scrypt 验密并记账，把 auth_ip_state.failures
        # 放大到并发数（旧行为 12 并发 → 12 次计数），削弱 的 5 次/15 分钟
        # 限制。锁内只做状态判断与计数（验密 ~50ms 是有意的串行代价），审计/sleep/
        # 重定向/session 创建都移到锁外，避免持锁做网络或磁盘 IO；锁内不重复验密。
        pre_lock = 0.0      # 进入时已锁定：剩余秒数（0=未锁）
        pre_scope = ""      # "ip" / "global"
        fail_wait = 0       # 本次失败新触发的锁定秒数（0=只返回 bad）
        fail_scope = ""     # "ip" / "global"
        first_for_ip = False
        user = None
        with _auth_attempt_lock(ip_key):
            ip_wait = _auth_ip_lock_left(base["data_dir"], username, ip_key)
            if ip_wait > 0:
                # 同一来源 IP 的锁定优先，且不再推进全局计数。
                pre_lock, pre_scope = ip_wait, "ip"
            else:
                wait = _auth_lock_status(base["data_dir"], username)
                if wait > 0:
                    pre_lock, pre_scope = wait, "global"
                else:
                    user = _auth_verify_user(base["data_dir"], username, password)
                    if user is None:
                        # 只有该来源首次失败才推进全局计数；其余只累加来源自己的
                        # 计数，因此单 IP（IPv6 按 /64 归并）无法把管理员锁到 1h/24h 档。
                        ip_lock, first_for_ip = _auth_record_ip_failure(
                            base["data_dir"], username, ip_key, max_failures, steps[0])
                        lock = (_auth_record_failure(base["data_dir"], username,
                                                     max_failures, steps)
                                if first_for_ip else 0)
                        fail_wait = max(int(ip_lock), int(lock))
                        fail_scope = "ip" if ip_lock else "global"
                    else:
                        _auth_clear_failures(base["data_dir"], username)
                        _auth_clear_ip_failures(base["data_dir"], username)
        if pre_lock > 0:
            _auth_audit_throttled(base["data_dir"], "login_locked", username=username,
                                  ip=ip, scope=pre_scope, wait=int(pre_lock))
            self._login_redirect(base, "locked", next_path, wait=max(1, int(pre_lock)))
            return
        if user is None:
            _auth_audit(base["data_dir"], "login_failed", username=username, ip=ip,
                        global_counted=bool(first_for_ip))
            time.sleep(0.08)
            if fail_wait > 0:
                _auth_audit_throttled(base["data_dir"], "login_locked", username=username,
                                      ip=ip, scope=fail_scope, seconds=fail_wait)
                self._login_redirect(base, "locked", next_path, wait=fail_wait)
            else:
                self._login_redirect(base, "bad", next_path)
            return
        token, _csrf, expires = _auth_create_session(
            base["data_dir"], user["id"], auth.get("session_hours", 12))
        secure = _auth_cookie_secure(self, auth)
        cookie = _auth_cookie_header(_SERVICE_SESSION_COOKIE, token,
                                     max(0, int(expires - time.time())), secure)
        clear = _auth_cookie_header(_SERVICE_LOGIN_CSRF_COOKIE, "", 0, secure)
        clear_flash = _auth_cookie_header(_SERVICE_LOGIN_FLASH_COOKIE, "", 0, secure,
                                          path="/login")
        _auth_audit(base["data_dir"], "login_ok", username=user["username"], ip=ip)
        self._redirect(next_path, cookies=(cookie, clear, clear_flash))

    def _ip(self, st):
        return _client_ip(self, st.get("auth") or {})

    def _csrf_ok(self, st):
        token = self.headers.get("X-CSRF-Token", "")
        expected = st.get("csrf") or ""
        return bool(token and expected and _auth_const_eq(token, expected))

    def _client_gone(self):
        """大复制期间探测客户端是否已断开（select + MSG_PEEK，不消费请求数据）。"""
        conn = getattr(self, "connection", None)
        if conn is None:
            return True
        try:
            ready, _w, _x = select.select([conn], [], [], 0)
            if not ready:
                return False
            return conn.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def _send_json(self, payload, status=200, extra=None):
        self._send_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                         "application/json", status=status, extra=extra)

    def _read_json(self, limit=_FS_JSON_MAX):
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            raise _FsError(400, "缺少 Content-Length")
        if length <= 0:
            raise _FsError(400, "请求为空")
        if length > limit:
            raise _FsError(413, "请求过大")
        # 客户端只发 Content-Length 不发送/慢发 body 时，`read` 会等到读超时。
        # socket.timeout 是 OSError 子类；转 408 而不是冒泡断连。长度/JSON 错误保持原样。
        try:
            raw = self.rfile.read(length)
        except OSError:
            raise _FsError(408, "请求读取超时")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise _FsError(400, "JSON 无效")
        if not isinstance(data, dict):
            raise _FsError(400, "JSON 必须是对象")
        return data

    def _handle_hidden(self, st):
        """服务模式切换隐藏文件显示（内存态，重启复位）。"""
        def run(st):
            data = self._read_json()
            show = bool(data.get("show"))
            base = type(self).state
            if base is not None:
                _service_rebuild_index(base, show)
            _auth_audit(st.get("data_dir"), "hidden_toggle",
                        username=st.get("username"), show=show)
            return {"show_hidden": show}
        self._fs_run(st, run)

    def _handle_retention(self, st):
        """设置保留期，或 reset 删除 UI 覆盖、回落到 config / 默认 0。

        settings.json 与 config.json 两层独立：UI 写 settings（0600 原子），reset 只删
        `trash_retention_days` 键、保留同文件的 `filter_sets`。**先落盘再改内存**；
        落盘失败回 500，避免「接口成功、重启后回旧值」。
        """
        def run(st):
            data = self._read_json()
            data_dir = st["data_dir"]
            reset = bool(data.get("reset"))
            days = 0
            # 与 accent/filter_sets/hosting_cap 共用 settings.lock，先落盘再改内存。
            with _STATE_LOCK, _settings_write_lock(data_dir):
                settings = _load_settings(data_dir)
                if reset:
                    settings.pop("trash_retention_days", None)
                    if not _save_settings(data_dir, settings):
                        raise _FsError(500, "失败：设置未保存")
                    days = int(st.get("trash_cfg_days") or 0)
                    st["trash_src"] = st.get("trash_cfg_src") or "default"
                else:
                    try:
                        days = int(data.get("days"))
                    except (TypeError, ValueError):
                        raise _FsError(400, "保留期必须是 0-365 的整数")
                    if days < 0 or days > 365:
                        raise _FsError(400, "保留期必须是 0-365 的整数")
                    settings["trash_retention_days"] = days
                    if not _save_settings(data_dir, settings):
                        raise _FsError(500, "失败：设置未保存")
                    st["trash_src"] = "ui"
                st.setdefault("trash", {})["retention_days"] = days
            purged = 0
            if days > 0:
                # 只读根跳过保留期清理，与 trash empty 的 403 口径一致。
                roots = [{"path": path,
                          "read_only": bool((st.get("root_read_only") or {}).get(path))}
                         for path in (st.get("roots_real") or [])]
                purged = _trash_purge_expired(roots, days, data_dir)
                if purged:
                    _trash_count_invalidate(st)     # purge 按批次删，直接失效
            _auth_audit(data_dir, "trash_retention", days=days, purged=purged,
                        reset=reset, src=st.get("trash_src"))
            return {"days": days, "src": st.get("trash_src") or "default",
                    "purged": purged}
        self._fs_run(st, run)

    def _handle_filter_sets_get(self, st):
        """读取自定义筛选集（settings.json；坏条目静默丢弃）。"""
        sets, _seq = _filter_sets_stored(st.get("data_dir") or "")
        self._send_json({"success": True, "sets": sets, "max": _FILTER_SETS_MAX})

    def _handle_filter_sets_post(self, st):
        """整表替换筛选集；session/CSRF/Origin/epoch 由 do_POST 统一校验。"""
        try:
            data = self._read_json(limit=64 * 1024)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        data_dir = st.get("data_dir") or ""
        final, error = _filter_sets_replace(data_dir, data.get("sets"))
        if error:
            status = 500 if error == "保存失败" else 400
            self._send_json({"success": False, "error": error}, status=status)
            return
        _auth_audit(data_dir, "settings_filter_sets",
                    username=st.get("username"), count=len(final), ip=self._ip(st))
        self._send_json({"success": True, "sets": final, "max": _FILTER_SETS_MAX})

    def _handle_command(self, st):
        """受限 Web 命令（set/unset/accent）；不执行 shell。"""
        try:
            data = self._read_json(limit=4 * 1024)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        cmd = data.get("cmd")
        if not isinstance(cmd, str) or not cmd.strip() or len(cmd) > 512:
            self._send_json({"success": False, "error": _FILTER_SETS_USAGE}, status=400)
            return
        data_dir = st.get("data_dir") or ""
        parsed_accent = _accent_parse_command(cmd)
        if parsed_accent is not None:
            action, name, error = parsed_accent
            if error:
                self._send_json({"success": False, "error": error}, status=400)
                return
            if action == "show":
                current = _accent_current(data_dir)
                self._send_json({
                    "success": True,
                    "message": "accent: %s · %s" % (current, " ".join(_ACCENT_NAMES)),
                    "accent": current,
                    "choices": list(_ACCENT_NAMES),
                })
                return
            final, error = _accent_set(data_dir, name)
            if error:
                status = 500 if error == "保存失败" else 400
                self._send_json({"success": False, "error": error}, status=status)
                return
            _auth_audit(data_dir, "settings_accent",
                        username=st.get("username"), accent=final,
                        ip=self._ip(st), via="web-command")
            self._send_json({"success": True, "message": "accent: %s" % final,
                             "accent": final})
            return
        parsed, error = _filter_sets_parse_web_command(cmd)
        if error:
            self._send_json({"success": False, "error": error}, status=400)
            return
        action, name, exts = parsed
        if action == "set":
            final, error = _filter_sets_set(data_dir, name, exts)
            message = "filter set saved"
        else:
            final, error = _filter_sets_unset(data_dir, name)
            message = "filter set removed"
        if error:
            status = 500 if error == "保存失败" else 400
            self._send_json({"success": False, "error": error}, status=status)
            return
        _auth_audit(data_dir, "settings_filter_sets",
                    username=st.get("username"), count=len(final), ip=self._ip(st),
                    via="web-command", op=action)
        self._send_json({"success": True, "message": message, "sets": final,
                         "max": _FILTER_SETS_MAX})

    def _handle_logout(self, st):
        csrf = self.headers.get("X-CSRF-Token", "")
        if not csrf:
            try:
                raw = self._read_body(4096, allow_empty=True)
                form = _parse_qs(raw.decode("utf-8", "replace"))
                csrf = (form.get("csrf") or [""])[0]
            except _BodyError as exc:
                self.send_error(exc.status)
                return
        expected = st.get("csrf") or ""
        if not csrf or not expected or not _auth_const_eq(csrf, expected):
            self.send_error(403)
            return
        token = _auth_cookie_value(self, _SERVICE_SESSION_COOKIE)
        _auth_delete_session(st["data_dir"], token)
        _auth_audit(st["data_dir"], "logout", username=st.get("username"), ip=self._ip(st))
        secure = _auth_cookie_secure(self, st.get("auth") or {})
        self._redirect("/login", cookies=(
            _auth_cookie_header(_SERVICE_SESSION_COOKIE, "", 0, secure),
            _auth_cookie_header(_SERVICE_LOGIN_CSRF_COOKIE, "", 0, secure),
        ))

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        base = type(self).state
        if path == "/healthz":
            auth = (base or {}).get("auth") or {}
            forwarded = bool(self.headers.get("X-Forwarded-For")
                             or self.headers.get("X-Forwarded-Proto"))
            payload = _healthz_payload(_client_ip(self, auth), forwarded=forwarded)
            self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json",
                             extra={"Cache-Control": "no-store"})
            return
        if path == "/login":
            self._handle_login_get(base)
            return
        if path.startswith("/s/"):
            # 分享页/下载是匿名面，必须在会话门禁之前处理。
            self._handle_share_get(base)
            return
        if path.startswith("/h/"):
            # 公开托管；匿名面、无 cookie，必须在会话门禁之前处理。
            self._handle_hosting_get(base)
            return
        if path.startswith("/pv/") and base.get("service"):
            # 沙箱 iframe 不带 cookie，预览资源靠 URL 里的签名 token 认证。
            self._request_state = base
            super().do_GET()
            return
        if path.startswith("/apps/"):
            self._serve_plugin_path(path, base)
            return
        session = self._session(base)
        if not session:
            self._redirect("/login?next=" + _quote(self.path, safe="/-._~"))
            return
        # 共享索引字段仍写 base（保证取号连续），session 字段留在请求 overlay。
        st = _RequestState(base)
        st.update(session)
        self._request_state = st
        # 插件 launch URL 短 TTL；长开标签页/重开插件前取新鲜 token。
        if path.startswith("/api/plugins/") and path.endswith("/launch"):
            self._handle_plugin_launch(path, st)
            return
        if path.startswith("/api/plugins/") and "/blob/session/" in path:
            self._handle_plugin_upload_get(st, path)
            return
        if path.startswith("/api/plugins/") and "/blob/" in path:
            self._handle_plugin_blob_get(st, path)
            return
        if path.startswith("/share/qr/"):
            # 链接二维码，按 share id 取；URL 里不带 token/码。
            try:
                qr_id = int(path[len("/share/qr/"):])
            except ValueError:
                self.send_error(404)
                return
            self._handle_share_qr(st, qr_id)
            return
        if path == "/settings/filter-sets":
            self._handle_filter_sets_get(st)
            return
        if path.startswith("/fs/job/"):
            self._handle_job_get(path[len("/fs/job/"):])
            return
        if path == "/hosting":
            self._handle_hosting_list(st)
            return
        if path == "/trash":
            self._handle_trash_list(st)
            return
        if path == "/shares":
            self._handle_shares_list(st)
            return
        if path == "/share/edited":
            self._handle_share_edited(st)
            return
        if path == "/share/history":
            self._handle_share_history(st)
            return
        if path.startswith("/share/revision/"):
            try:
                revision_id = int(path[len("/share/revision/"):])
            except ValueError:
                self.send_error(404)
                return
            self._handle_share_revision_get(st, revision_id)
            return
        super().do_GET()

    do_HEAD = do_GET

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        base = type(self).state
        if path == "/login":
            self._handle_login_post(base)
            return
        if path.startswith("/s/"):
            # 分享页匿名 POST 分派（revoke/edit/task/upload）。
            self._handle_share_post(base)
            return
        session = self._session(base)
        if not session:
            self._send_bytes(json.dumps({"success": False, "error": "未登录"}).encode("utf-8"),
                             "application/json", status=401)
            return
        # 同 GET，共享 state；session 字段不写共享 dict。
        st = _RequestState(base)
        st.update(session)
        self._request_state = st
        if not _auth_origin_ok(self):
            self.send_error(403)
            return
        # 0.41.1：索引代数校验。页面把 window.DS_EPOCH 随写请求回传；重建/重启后
        # 旧页面仍是旧值 → 409，避免 key/dir_id 在另一份索引里指向别的文件/目录。
        # 不带该头的脚本调用保持兼容（/logout、只读 /zip 除外）。
        if path not in ("/logout", "/zip"):
            sent_epoch = self.headers.get("X-State-Epoch", "")
            if sent_epoch and not _auth_const_eq(sent_epoch, str(st.get("epoch") or "")):
                self._send_json({"success": False, "error": "索引已过期，请刷新页面"},
                                status=409)
                return
        if path == "/logout":
            self._handle_logout(st)
            return
        if path != "/zip" and not self._csrf_ok(st):
            self.send_error(403)
            return
        if path.startswith("/api/plugins/") and "/blob/session/" in path:
            if path.endswith("/complete"):
                self._handle_plugin_upload_complete(st)
            elif path.endswith("/cancel"):
                self._handle_plugin_upload_cancel(st)
            else:
                self._handle_plugin_upload_chunk(st)
            return
        if path.startswith("/api/plugins/") and path.endswith("/blob/session"):
            self._handle_plugin_upload_create(st)
            return
        if path.startswith("/api/plugins/") and path.endswith("/blob"):
            self._handle_plugin_blob_put(st)
            return
        if path.startswith("/api/plugins/") and path.endswith("/storage"):
            self._handle_plugin_storage(st)
            return
        if path == "/hosting/publish":
            self._handle_hosting_publish(st)
            return
        if path == "/hosting/unpublish":
            self._handle_hosting_unpublish(st)
            return
        if path == "/hosting/rotate":
            self._handle_hosting_rotate(st)
            return
        if path == "/hosting/reset":
            self._handle_hosting_reset(st)
            return
        if path == "/hosting/cap":
            self._handle_hosting_cap(st)
            return
        if path.startswith("/fs/job/") and path.endswith("/cancel"):
            self._handle_job_cancel(st, path[len("/fs/job/"):-len("/cancel")])
            return
        if path == "/api/command":
            self._handle_command(st)
            return
        if path == "/settings/filter-sets":
            self._handle_filter_sets_post(st)
            return
        if path == "/hidden":
            self._handle_hidden(st)
            return
        if path == "/upload/plan":
            self._handle_upload_plan(st)
            return
        if path == "/upload/dirs":
            self._handle_upload_dirs(st)
            return
        if path == "/upload":
            self._handle_upload(st)
            return
        if path == "/share":
            self._handle_share_create(st)
            return
        if path == "/share/revoke":
            self._handle_share_revoke(st)
            return
        if path == "/share/regenerate":
            self._handle_share_regenerate(st)
            return
        if path == "/share/clean":
            self._handle_share_clean(st)
            return
        if path == "/share/edit":
            self._handle_share_edit_admin(st)
            return
        if path == "/share/revision/delete":
            self._handle_share_revision_delete(st)
            return
        if path == "/share/history/clear":
            self._handle_share_history_clear(st)
            return
        if path == "/share/restore":
            self._handle_share_restore(st)
            return
        fs_handlers = {
            "/fs/mkdir": self._handle_mkdir,
            "/fs/newfile": self._handle_newfile,
            "/fs/rename": self._handle_rename,
            "/fs/write": self._handle_write,
            "/fs/copy": self._handle_copy,
            "/fs/move": self._handle_move,
            "/fs/delete": self._handle_delete,
            "/trash/restore": self._handle_restore,
            "/trash/empty": self._handle_empty_trash,
            "/trash/retention": self._handle_retention,
        }
        handler = fs_handlers.get(path)
        if handler is not None:
            handler(st)
            return
        super().do_POST()

    def log_message(self, fmt, *args):
        # bearer token 与私有 id 不能明文落日志。
        line = fmt % args
        line = _redact_access_log(line)
        print("[http] %s" % line, file=sys.stderr, flush=True)


class _ServiceHandler(_ShareRoutes, _PluginRoutes, _FileRoutes, _ServiceBase):
    """组装后的常驻服务路由。"""

    pass
