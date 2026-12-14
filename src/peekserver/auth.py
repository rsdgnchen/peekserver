# auth.py — 认证/会话/密码/锁定/审计/来源与 Cookie 判定
# 只放登录态与来源判定：SQLite 用户/会话、scrypt 密码、失败锁定、审计、CSRF/Origin/
# Cookie、登录/主壳 CSP 与 healthz。HTTP 路由与页面渲染在 routes_base.py / routes_*.py
# 与 preview.py。
# 依赖顺序：config → core → auth。

try:
    from .config import _PEEK_VERSION, _peekserver_audit_path, _peekserver_db_path
    from .core import _ensure_dir_700
except ImportError:
    pass  # 合并模式：config/core 先拼接，名字已在全局空间

import hashlib
import hmac
import http.cookies
import ipaddress
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from urllib.parse import urlsplit as _urlsplit

_LOGIN_FLASH_MAX_AGE = 30
_LOGIN_FLASH_HINTS = {
    "bad": "密码错误",
    "csrf": "登录页已过期或浏览器未保存 Cookie；请重试（需允许本站 Cookie）",
    "origin": "来源校验失败；请直接打开本站地址登录",
}
_AUTH_SCRYPT_N = 2 ** 14
_AUTH_SCRYPT_R = 8
_AUTH_SCRYPT_P = 1
_AUTH_SCRYPT_DKLEN = 32
_AUTH_MIN_PASSWORD = 12
# 公网前置的最小弱密码拒绝表（不是完整字典；只挡最常被自动化尝试的几类）。
_AUTH_WEAK_PASSWORDS = frozenset({
    "123456789012", "1234567890123", "password1234", "password12345",
    "qwertyuiop12", "qwerty123456", "admin1234567", "administrator",
    "letmein12345", "iloveyou1234", "welcome12345", "changeme1234",
})


def _auth_connect(data_dir):
    path = _peekserver_db_path(data_dir)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _auth_init(data_dir):
    """建库/建表；数据目录 700、数据库 600。"""
    _ensure_dir_700(data_dir)
    path = _peekserver_db_path(data_dir)
    conn = _auth_connect(data_dir)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            "CREATE TABLE IF NOT EXISTS users("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " username TEXT UNIQUE NOT NULL,"
            " password_hash TEXT NOT NULL,"
            " created_at REAL NOT NULL,"
            " updated_at REAL NOT NULL);"
            "CREATE TABLE IF NOT EXISTS sessions("
            " token_hash TEXT PRIMARY KEY,"
            " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
            " csrf TEXT NOT NULL,"
            " created_at REAL NOT NULL,"
            " expires_at REAL NOT NULL,"
            " last_seen REAL NOT NULL);"
            "CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);"
            "CREATE TABLE IF NOT EXISTS auth_state("
            " username TEXT PRIMARY KEY,"
            " failures INTEGER NOT NULL DEFAULT 0,"
            " locked_until REAL NOT NULL DEFAULT 0,"
            " updated_at REAL NOT NULL);"
            # 来源 IP 独立失败计数；全局 auth_state.failures 只在某 ip_key
            # 首次失败时 +1，单 IP 无法把管理员锁到高档位。ip_key 由 _auth_ip_key
            # 归并（IPv4 原值 / IPv6 /64）。
            "CREATE TABLE IF NOT EXISTS auth_ip_state("
            " username TEXT NOT NULL,"
            " ip_key TEXT NOT NULL,"
            " failures INTEGER NOT NULL DEFAULT 0,"
            " locked_until REAL NOT NULL DEFAULT 0,"
            " updated_at REAL NOT NULL,"
            " PRIMARY KEY(username, ip_key));"
            "CREATE INDEX IF NOT EXISTS idx_auth_ip_updated ON auth_ip_state(updated_at);"
            #  M9 分享：token/code 都是本地单管理员数据，DB 600；items 存根别名 +
            # 根内相对路径（不存绝对路径），每次访问重新 realpath 校验归属根。
            "CREATE TABLE IF NOT EXISTS shares("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " token TEXT UNIQUE NOT NULL,"
            " code TEXT NOT NULL,"
            " title TEXT NOT NULL DEFAULT '',"
            " created_at REAL NOT NULL,"
            " expires_at REAL NOT NULL,"
            " revoked_at REAL NOT NULL DEFAULT 0,"
            " hits INTEGER NOT NULL DEFAULT 0,"
            " last_access REAL NOT NULL DEFAULT 0,"
            " allow_revoke INTEGER NOT NULL DEFAULT 0,"
            " allow_edit INTEGER NOT NULL DEFAULT 0,"
            " edit_limit INTEGER NOT NULL DEFAULT 0,"
            " edit_open INTEGER NOT NULL DEFAULT 0,"
            " edit_round INTEGER NOT NULL DEFAULT 0,"
            " mode TEXT NOT NULL DEFAULT 'send',"
            " target_alias TEXT NOT NULL DEFAULT '',"
            " target_rel TEXT NOT NULL DEFAULT '',"
            " target_label TEXT NOT NULL DEFAULT '',"
            " target_root_hash TEXT NOT NULL DEFAULT '',"
            " recv_cap INTEGER NOT NULL DEFAULT 0,"
            " recv_speed INTEGER NOT NULL DEFAULT 0,"
            " recv_files INTEGER NOT NULL DEFAULT 0,"
            " recv_bytes INTEGER NOT NULL DEFAULT 0);"
            "CREATE TABLE IF NOT EXISTS share_items("
            " share_id INTEGER NOT NULL REFERENCES shares(id) ON DELETE CASCADE,"
            " ord INTEGER NOT NULL,"
            " root_alias TEXT NOT NULL,"
            " root_hash TEXT NOT NULL DEFAULT '',"
            " rel TEXT NOT NULL,"
            " name TEXT NOT NULL,"
            " size INTEGER NOT NULL DEFAULT 0,"
            " used_round INTEGER NOT NULL DEFAULT 0,"
            " PRIMARY KEY(share_id, ord));"
            # 每次覆盖前的旧内容；不设外键，share clean 后归档仍可读。
            "CREATE TABLE IF NOT EXISTS share_revisions("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " share_id INTEGER NOT NULL,"
            " ord INTEGER NOT NULL,"
            " name TEXT NOT NULL,"
            " share_label TEXT NOT NULL,"
            " root_alias TEXT NOT NULL,"
            " root_hash TEXT NOT NULL DEFAULT '',"
            " rel TEXT NOT NULL,"
            " editor TEXT NOT NULL,"
            " size INTEGER NOT NULL DEFAULT 0,"
            " round INTEGER NOT NULL DEFAULT 0,"
            " kind TEXT NOT NULL DEFAULT '',"
            " file TEXT NOT NULL,"
            " created_at REAL NOT NULL);"
            "CREATE INDEX IF NOT EXISTS idx_share_revisions_group"
            " ON share_revisions(share_id, ord, created_at);"
            "CREATE INDEX IF NOT EXISTS idx_shares_expires ON shares(expires_at);"
            # 公开文件托管。reference 模型，只存根指纹 + 根内相对路径；
            # traffic/cap 先留给后续管理视图（v1 无 cap，traffic 照常累计）。
            "CREATE TABLE IF NOT EXISTS hosting("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " token TEXT UNIQUE NOT NULL,"
            " kind TEXT NOT NULL,"
            " root_hash TEXT NOT NULL,"
            " rel TEXT NOT NULL,"
            " name TEXT NOT NULL,"
            " size INTEGER NOT NULL DEFAULT 0,"
            " created_at REAL NOT NULL,"
            " traffic INTEGER NOT NULL DEFAULT 0,"
            " cap INTEGER NOT NULL DEFAULT 0,"
            " UNIQUE(root_hash, rel, kind));"
            "CREATE INDEX IF NOT EXISTS idx_hosting_token ON hosting(token);"
            "CREATE TABLE IF NOT EXISTS meta("
            " key TEXT PRIMARY KEY,"
            " value TEXT NOT NULL);"
        )
        conn.commit()
        # 旧库补列（CREATE IF NOT EXISTS 不会给已存在的表加列）。
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(shares)")}
        for col, ddl in (
                ("allow_revoke", "INTEGER NOT NULL DEFAULT 0"),
                ("allow_edit", "INTEGER NOT NULL DEFAULT 0"),
                ("edit_limit", "INTEGER NOT NULL DEFAULT 0"),
                ("edit_open", "INTEGER NOT NULL DEFAULT 0"),
                ("edit_round", "INTEGER NOT NULL DEFAULT 0"),
                ("title", "TEXT NOT NULL DEFAULT ''"),
                ("mode", "TEXT NOT NULL DEFAULT 'send'"),
                ("target_alias", "TEXT NOT NULL DEFAULT ''"),
                ("target_rel", "TEXT NOT NULL DEFAULT ''"),
                ("target_label", "TEXT NOT NULL DEFAULT ''"),
                ("target_root_hash", "TEXT NOT NULL DEFAULT ''"),
                ("recv_cap", "INTEGER NOT NULL DEFAULT 0"),
                ("recv_speed", "INTEGER NOT NULL DEFAULT 0"),
                ("recv_files", "INTEGER NOT NULL DEFAULT 0"),
                ("recv_bytes", "INTEGER NOT NULL DEFAULT 0")):
            if col not in cols:
                conn.execute("ALTER TABLE shares ADD COLUMN %s %s" % (col, ddl))
        rev_cols = {row["name"] for row in conn.execute("PRAGMA table_info(share_revisions)")}
        if "root_hash" not in rev_cols:
            conn.execute(
                "ALTER TABLE share_revisions ADD COLUMN root_hash TEXT NOT NULL DEFAULT ''")
        # 旧库把布尔 allow_edit 迁成 0-9 轮数；已有轮次不倒退。
        conn.execute(
            "UPDATE shares SET edit_limit=MAX(1,MIN(9,COALESCE(edit_round,0)))"
            " WHERE allow_edit<>0 AND edit_limit=0")
        item_cols = {row["name"] for row in conn.execute("PRAGMA table_info(share_items)")}
        if "used_round" not in item_cols:
            conn.execute("ALTER TABLE share_items ADD COLUMN used_round INTEGER NOT NULL DEFAULT 0")
        if "root_hash" not in item_cols:
            conn.execute("ALTER TABLE share_items ADD COLUMN root_hash TEXT NOT NULL DEFAULT ''")
        # 旧 close 语义是暂停；升级时把 closed 分享统一归零，避免仍显示剩余轮数。
        for row in conn.execute(
                "SELECT id,edit_round FROM shares"
                " WHERE allow_edit<>0 AND edit_open=0 AND edit_round>0").fetchall():
            conn.execute("UPDATE share_items SET used_round=? WHERE share_id=?",
                         (int(row["edit_round"]), int(row["id"])))
            conn.execute("UPDATE shares SET edit_limit=? WHERE id=?",
                         (int(row["edit_round"]), int(row["id"])))
        conn.commit()
    finally:
        conn.close()
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt,
                            n=_AUTH_SCRYPT_N, r=_AUTH_SCRYPT_R, p=_AUTH_SCRYPT_P,
                            dklen=_AUTH_SCRYPT_DKLEN)
    return "scrypt$%d$%d$%d$%s$%s" % (_AUTH_SCRYPT_N, _AUTH_SCRYPT_R, _AUTH_SCRYPT_P,
                                       salt.hex(), digest.hex())


def _verify_password(password, stored):
    try:
        scheme, n, r, p, salt_hex, digest_hex = str(stored).split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                                n=int(n), r=int(r), p=int(p),
                                dklen=len(bytes.fromhex(digest_hex)))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (TypeError, ValueError, OSError):
        return False


def auth_set_password(data_dir, username, password):
    """创建/更新单管理员密码（CLI 与测试共用）。密码至少 12 字符。

    更新已有用户时**删除该用户的全部 session**——改密必须立刻收回旧 cookie，
    不能等 12 小时过期。没有 Web 改密入口，故不需要保留“当前会话”。
    返回 `{"created": bool, "revoked": int}` 供 CLI 提示。
    """
    username = (username or "admin").strip()
    if not username or any(ch.isspace() for ch in username):
        raise ValueError("用户名不能为空或含空白")
    if not isinstance(password, str) or len(password) < _AUTH_MIN_PASSWORD:
        raise ValueError("密码至少 %d 个字符" % _AUTH_MIN_PASSWORD)
    if (password.lower() in _AUTH_WEAK_PASSWORDS
            or password.lower() == username.lower()):
        raise ValueError("密码过于常见，请换一个更强的密码")
    _auth_init(data_dir)
    now = time.time()
    password_hash = _hash_password(password)
    created = False
    revoked = 0
    conn = _auth_connect(data_dir)
    try:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if row:
            conn.execute("UPDATE users SET password_hash=?, updated_at=? WHERE id=?",
                         (password_hash, now, row["id"]))
            cur = conn.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
            revoked = int(cur.rowcount or 0)
        else:
            conn.execute("INSERT INTO users(username, password_hash, created_at, updated_at)"
                         " VALUES(?,?,?,?)", (username, password_hash, now, now))
            created = True
        conn.commit()
    finally:
        conn.close()
    _auth_audit(data_dir, "password_changed", username=username,
                created=created, revoked=revoked)
    return {"created": created, "revoked": revoked}


def _auth_has_user(data_dir, username):
    if not os.path.isfile(_peekserver_db_path(data_dir)):
        return False
    try:
        conn = _auth_connect(data_dir)
        try:
            return conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() is not None
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _auth_lock_status(data_dir, username):
    """返回剩余锁定秒数（0=未锁）；持久化在 SQLite，重启不清。"""
    if not os.path.isfile(_peekserver_db_path(data_dir)):
        return 0.0
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT locked_until FROM auth_state WHERE username=?",
                               (username,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return 0.0
    if not row:
        return 0.0
    return max(0.0, float(row["locked_until"]) - time.time())


def _auth_record_failure(data_dir, username, max_failures, steps):
    """记一次失败；到阈值返回本次锁定秒数，否则 0。

    阶段按 `failures // max_failures` 取 `steps`，越界用最后一档；成功后清零。
    读改写并入 `_AUTH_FAIL_LOCK`——并发登录否则会读到同一个旧
    failures 再各自 +1，互相覆盖导致少计/多计。本函数只取这一把锁，不反向嵌套
    per-ip 尝试锁（调用方持 per-ip 锁再取本锁，顺序固定）。
    """
    now = time.time()
    lock = 0
    with _AUTH_FAIL_LOCK:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT failures, locked_until FROM auth_state WHERE username=?",
                               (username,)).fetchone()
            failures = int(row["failures"]) if row else 0
            until = float(row["locked_until"]) if row else 0.0
            failures += 1
            if max_failures > 0 and failures % max_failures == 0:
                stage = min(failures // max_failures - 1, len(steps) - 1)
                lock = int(steps[stage])
                until = now + lock
            conn.execute(
                "INSERT OR REPLACE INTO auth_state(username, failures, locked_until, updated_at)"
                " VALUES(?,?,?,?)", (username, failures, until, now))
            conn.commit()
        finally:
            conn.close()
    return lock


def _auth_clear_failures(data_dir, username):
    now = time.time()
    conn = _auth_connect(data_dir)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO auth_state(username, failures, locked_until, updated_at)"
            " VALUES(?,0,0,?)", (username, now))
        conn.commit()
    finally:
        conn.close()


# 同一来源 IP 的读改写要串行，避免并发登录双双判成“首次失败”而多推全局计数。
_AUTH_FAIL_LOCK = threading.Lock()

# 登录的“判锁 → 验密 → 记账”按来源 ip_key 串行。同 IP 并发请求若都
# 先通过判锁再各自 scrypt 验密，会同时记账，把 auth_ip_state.failures 放大到并发数
# （旧行为 12 并发 → 12 次计数，设计是 5 次/15 分钟）。锁表按键懒建、容量有界；
# `_auth_record_failure` 内部只取 `_AUTH_FAIL_LOCK`，与这里的顺序固定为
# per-ip 锁 → _AUTH_FAIL_LOCK，不反向嵌套，避免死锁。
_AUTH_ATTEMPT_LOCKS = {}
_AUTH_ATTEMPT_LOCKS_LOCK = threading.Lock()
_AUTH_ATTEMPT_LOCKS_MAX = 4096


def _auth_attempt_lock(ip_key):
    """取该来源 ip_key 的登录尝试锁（同 key 复用同一把，无则新建）。"""
    key = str(ip_key or "")
    with _AUTH_ATTEMPT_LOCKS_LOCK:
        lock = _AUTH_ATTEMPT_LOCKS.get(key)
        if lock is not None:
            return lock
        if len(_AUTH_ATTEMPT_LOCKS) >= _AUTH_ATTEMPT_LOCKS_MAX:
            # 容量上限：先清当前未被持有的旧项，避免换 IP 轮换把内存撑大；极端情况
            # （4096 个来源同时在尝试登录）整表重建——已发出的锁对象仍被原调用方
            # 引用，最坏只是该键新旧两把锁短暂并存，内存有界优先。
            for old_key, old_lock in list(_AUTH_ATTEMPT_LOCKS.items()):
                if not old_lock.locked():
                    _AUTH_ATTEMPT_LOCKS.pop(old_key, None)
            if len(_AUTH_ATTEMPT_LOCKS) >= _AUTH_ATTEMPT_LOCKS_MAX:
                _AUTH_ATTEMPT_LOCKS.clear()
        lock = threading.Lock()
        _AUTH_ATTEMPT_LOCKS[key] = lock
        return lock


def _auth_ip_key(ip):
    """把来源 IP 归一为计数键；IPv6 取 /64，防地址轮换绕过。"""
    raw = str(ip or "").strip()
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return "raw:" + (raw or "?")
    if addr.version == 6 and addr.ipv4_mapped is not None:
        return "v4:" + str(addr.ipv4_mapped)
    if addr.version == 4:
        return "v4:" + str(addr)
    try:
        return "v6:" + str(ipaddress.ip_network((addr, 64), strict=False))
    except ValueError:
        return "v6:" + str(addr)


def _auth_ip_lock_left(data_dir, username, ip_key):
    """返回该来源 IP 的剩余锁定秒数（0=未锁）。"""
    if not os.path.isfile(_peekserver_db_path(data_dir)):
        return 0.0
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT locked_until FROM auth_ip_state WHERE username=? AND ip_key=?",
                (username, ip_key)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return 0.0
    if not row:
        return 0.0
    return max(0.0, float(row["locked_until"]) - time.time())


def _auth_record_ip_failure(data_dir, username, ip_key, max_failures, lock_seconds):
    """记一次来源 IP 失败；返回 (剩余锁定秒数, 是否该来源首次失败)。

    首次失败用于决定是否推进全局计数：单个来源（IPv6 按 /64 归并）对全局最多贡献 1 次，
    因此单 IP 无法把管理员锁到高档位；分布式来源仍按全局 5/10/15 档触发。
    """
    now = time.time()
    with _AUTH_FAIL_LOCK:
        conn = _auth_connect(data_dir)
        try:
            # 顺手清理 30 天未更新的来源行，避免换 IP 轮换把表撑大。
            conn.execute("DELETE FROM auth_ip_state WHERE updated_at<?",
                         (now - 30 * 86400,))
            row = conn.execute(
                "SELECT failures, locked_until FROM auth_ip_state"
                " WHERE username=? AND ip_key=?", (username, ip_key)).fetchone()
            if row is None:
                failures, locked_until, first = 1, 0.0, True
            else:
                failures = int(row["failures"]) + 1
                locked_until = float(row["locked_until"])
                first = False
            if max_failures > 0 and failures >= max_failures and locked_until <= now:
                locked_until = now + int(lock_seconds)
            conn.execute(
                "INSERT OR REPLACE INTO auth_ip_state"
                "(username, ip_key, failures, locked_until, updated_at)"
                " VALUES(?,?,?,?,?)",
                (username, ip_key, failures, locked_until, now))
            conn.commit()
        finally:
            conn.close()
    return (int(locked_until - now) if locked_until > now else 0), first


def _auth_clear_ip_failures(data_dir, username):
    """清空该用户所有来源 IP 的失败/锁定记录。"""
    conn = _auth_connect(data_dir)
    try:
        conn.execute("DELETE FROM auth_ip_state WHERE username=?", (username,))
        conn.commit()
    finally:
        conn.close()


def auth_unlock(data_dir, username):
    """CLI 解锁；同时清零全局与各来源 IP 的失败计数。"""
    username = (username or "admin").strip()
    if not username:
        raise ValueError("用户名不能为空")
    _auth_init(data_dir)
    _auth_clear_failures(data_dir, username)
    _auth_clear_ip_failures(data_dir, username)
    _auth_audit(data_dir, "login_unlock", username=username)


def _auth_verify_user(data_dir, username, password):
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT id, username, password_hash FROM users WHERE username=?",
                               (username,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    if row is None or not _verify_password(password, row["password_hash"]):
        return None
    return {"id": row["id"], "username": row["username"]}


def _auth_create_session(data_dir, user_id, hours):
    now = time.time()
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    conn = _auth_connect(data_dir)
    try:
        conn.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
        conn.execute("INSERT INTO sessions(token_hash, user_id, csrf, created_at, expires_at,"
                     " last_seen) VALUES(?,?,?,?,?,?)",
                     (token_hash, user_id, csrf, now, now + hours * 3600.0, now))
        conn.commit()
    finally:
        conn.close()
    return token, csrf, now + hours * 3600.0


def _auth_get_session(data_dir, token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()
    now = time.time()
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT s.csrf, s.expires_at, u.id AS user_id, u.username"
                " FROM sessions s JOIN users u ON u.id=s.user_id"
                " WHERE s.token_hash=?", (token_hash,)).fetchone()
            if row is None:
                return None
            if row["expires_at"] <= now:
                conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
                conn.commit()
                return None
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return {"user_id": row["user_id"], "username": row["username"],
            "csrf": row["csrf"], "expires_at": row["expires_at"]}


def _auth_delete_session(data_dir, token):
    if not token:
        return
    token_hash = hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()
    try:
        conn = _auth_connect(data_dir)
        try:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        pass


# 审计日志单备份轮转（8 MiB），避免匿名刷 login_locked 把磁盘写满。
_AUTH_AUDIT_MAX_BYTES = 8 * 1024 * 1024


def _auth_audit(data_dir, event, **fields):
    """审计登录事件；不记录密码/token。失败静默（不阻塞登录）。"""
    if not data_dir:
        return
    try:
        _ensure_dir_700(data_dir)
        path = _peekserver_audit_path(data_dir)
        try:
            if os.path.getsize(path) >= _AUTH_AUDIT_MAX_BYTES:
                # 单备份：覆盖旧 audit.log.1；并发下 rename 失败只丢当前行。
                os.replace(path, path + ".1")
        except OSError:
            pass
        payload = {"ts": round(time.time(), 3), "event": event}
        payload.update({k: v for k, v in fields.items() if v is not None})
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        pass


# 锁定期每次 POST 都写审计会把日志打爆；按 (事件, 用户, IP, 范围) 节流。
_AUTH_AUDIT_LOCK = threading.Lock()
_AUTH_AUDIT_LAST = {}


def _auth_audit_throttled(data_dir, event, window=60, **fields):
    """同一 (事件, 用户, IP, scope) 在 window 秒内只写一条；返回是否写入。"""
    key = (event, fields.get("username"), fields.get("ip"), fields.get("scope"))
    now = time.time()
    with _AUTH_AUDIT_LOCK:
        last = _AUTH_AUDIT_LAST.get(key)
        if last is not None and now - last < window:
            return False
        _AUTH_AUDIT_LAST[key] = now
        if len(_AUTH_AUDIT_LAST) > 4096:
            for old_key, ts in list(_AUTH_AUDIT_LAST.items()):
                if now - ts > window * 4:
                    _AUTH_AUDIT_LAST.pop(old_key, None)
    _auth_audit(data_dir, event, **fields)
    return True


# 登录 403（CSRF/Origin 失败）每次请求都会 print；按来源 IP 节流 stderr。
_AUTH_STDERR_LOCK = threading.Lock()
_AUTH_STDERR_LAST = {}


def _auth_stderr_allowed(key, window=60):
    now = time.time()
    with _AUTH_STDERR_LOCK:
        last = _AUTH_STDERR_LAST.get(key)
        if last is not None and now - last < window:
            return False
        _AUTH_STDERR_LAST[key] = now
        if len(_AUTH_STDERR_LAST) > 4096:
            for old_key, ts in list(_AUTH_STDERR_LAST.items()):
                if now - ts > window * 4:
                    _AUTH_STDERR_LAST.pop(old_key, None)
    return True


def _peer_ip(handler):
    return handler.client_address[0] if handler.client_address else ""


def _ip_in_networks(ip, networks):
    try:
        addr = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    for net in networks or []:
        try:
            if addr in ipaddress.ip_network(str(net), strict=False):
                return True
        except ValueError:
            continue
    return False


_UNTRUSTED_FORWARD_WARNED = False


def _warn_untrusted_forward(handler, auth):
    """收到转发头但 peer 不可信时，首次提示一次修法。"""
    global _UNTRUSTED_FORWARD_WARNED
    if _UNTRUSTED_FORWARD_WARNED:
        return
    headers = getattr(handler, "headers", None) or {}
    if not (headers.get("X-Forwarded-For") or headers.get("X-Forwarded-Proto")):
        return
    peer = _peer_ip(handler)
    if _ip_in_networks(peer, (auth or {}).get("trusted_proxies") or []):
        return
    _UNTRUSTED_FORWARD_WARNED = True
    print("[WARN] 收到 X-Forwarded-*，但直连地址 %s 不在 server.trusted_proxies；"
          "客户端 IP、Secure cookie 与分享 URL 会按该地址计算。"
          "若前面是反代，请把它的源地址/网段加入 trusted_proxies。" % peer,
          file=sys.stderr, flush=True)


def _client_ip(handler, auth):
    """仅当直连 peer 是可信代理时才采信 X-Forwarded-For，否则用 peer。"""
    _warn_untrusted_forward(handler, auth)
    peer = _peer_ip(handler)
    trusted = (auth or {}).get("trusted_proxies") or []
    if not trusted or not _ip_in_networks(peer, trusted):
        return peer
    forwarded = handler.headers.get("X-Forwarded-For", "")
    for candidate in reversed([p.strip() for p in forwarded.split(",") if p.strip()]):
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            return peer
        if not _ip_in_networks(candidate, trusted):
            return candidate
    return peer


def _is_loopback_ip(ip):
    try:
        return ipaddress.ip_address(str(ip)).is_loopback
    except ValueError:
        return False


def _healthz_payload(ip, forwarded=False):
    """回环/本机保留版本，公网只回 ok（降低版本指纹）。

    反代未配 trusted_proxies 时 peer 仍是回环；带转发头即视为公网请求。
    """
    payload = {"ok": True}
    if _is_loopback_ip(ip) and not forwarded:
        payload["version"] = _PEEK_VERSION
    return payload


def _forwarded_proto(handler, auth):
    _warn_untrusted_forward(handler, auth)
    if not _ip_in_networks(_peer_ip(handler), (auth or {}).get("trusted_proxies") or []):
        return ""
    return handler.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()


def _auth_cookies(handler):
    cookie = http.cookies.SimpleCookie()
    try:
        cookie.load(handler.headers.get("Cookie", ""))
    except Exception:
        return cookie
    return cookie


def _auth_cookie_value(handler, name):
    morsel = _auth_cookies(handler).get(name)
    return morsel.value if morsel else ""


def _auth_cookie_secure(handler, auth):
    mode = (auth or {}).get("cookie_secure", "auto")
    if mode == "always":
        return True
    if mode == "never":
        return False
    return _forwarded_proto(handler, auth) == "https"


def _auth_cookie_header(name, value, max_age, secure, path="/"):
    parts = ["%s=%s" % (name, value), "Path=%s" % path, "HttpOnly", "SameSite=Strict",
             "Max-Age=%d" % int(max_age)]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def _auth_origin_ok(handler):
    origin = handler.headers.get("Origin") or handler.headers.get("Referer")
    if not origin or str(origin).strip().lower() == "null":
        # 沙箱 iframe / 隐私模式会发 Origin: null；它不是同源证据，但 CSRF token 仍是主校验。
        return True
    try:
        parsed = _urlsplit(origin)
    except ValueError:
        return False
    host = handler.headers.get("Host", "")
    return bool(parsed.hostname) and (not host or parsed.netloc == host)


def _auth_safe_next(value):
    """登录 next 只允许站内单斜杠路径；拒绝 C0/DEL 控制符与编码绕过。

    旧实现只挡 `\\n`，但 `/\\t/evil.example`、`/\\r/evil.example` 在浏览器/代理
    剥离控制符后可能变成 `//evil.example`（跨站开放重定向）。控制符一律拒绝，
    再用 `urlsplit` 复核 scheme/netloc 为空，异常回 "/"。
    """
    if not isinstance(value, str):
        return "/"
    value = value or "/"
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return "/"
    try:
        parsed = _urlsplit(value)
    except ValueError:
        return "/"
    if parsed.scheme or parsed.netloc:
        return "/"
    return value


def _auth_const_eq(a, b):
    """客户端凭据串的常数时间比较；非 str/编码失败一律不等。

    `hmac.compare_digest(str, str)` 只接受 ASCII：客户端把非 ASCII 的 CSRF token /
    launch token 送进来会抛 TypeError（表现为连接重置/500）。统一按 UTF-8 字节比较，
    代理字符用 surrogateescape 还原字节，任何输入错误都只返回 False。
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    try:
        return hmac.compare_digest(a.encode("utf-8", "surrogateescape"),
                                   b.encode("utf-8", "surrogateescape"))
    except (UnicodeEncodeError, TypeError):
        return False


def _login_flash_value(kind, wait=0):
    """失败提示 cookie 的值（只用枚举码，不回显用户输入）。"""
    if kind == "locked":
        return "locked.%d" % max(1, int(wait))
    return kind


def _login_flash_hint(raw):
    """把一次性提示 cookie 解成 (hint, wait)；未知/空值返回 (None, 0)。"""
    if not raw:
        return None, 0
    kind, _sep, arg = str(raw).partition(".")
    if kind == "locked":
        try:
            wait = int(arg)
        except (TypeError, ValueError):
            return None, 0
        wait = min(max(wait, 1), 86400)
        return "尝试次数过多，请 %d 秒后再试" % wait, wait
    return _LOGIN_FLASH_HINTS.get(kind), 0


def _csp_nonce():
    """每响应一个 128-bit nonce（hex，免 HTML/CSP 转义）。"""
    return secrets.token_hex(16)


def _login_csp(nonce):
    """登录页：无 fetch/媒体/iframe，只有表单与内联脚本。"""
    return ("default-src 'none'; script-src 'nonce-%s'; style-src 'unsafe-inline'; "
            "img-src 'self' data:; form-action 'self'; base-uri 'none'; "
            "frame-ancestors 'none'" % nonce)


def _page_csp(nonce):
    """主壳/分享列表：允许同源 fetch、媒体与 /pv 预览 iframe；插件走同源 path。"""
    return ("default-src 'none'; script-src 'nonce-%s'; style-src 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
            "frame-src 'self'; form-action 'self'; base-uri 'none'; "
            "frame-ancestors 'none'" % nonce)
