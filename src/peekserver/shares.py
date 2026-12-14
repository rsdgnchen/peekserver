# shares.py — 链接 send/receive：创建/管理/匿名访问/接收/编辑归档/二维码
# 链接即凭据；服务端 TTL/撤销/重启释放是权威。HTTP 路由在 routes_shares.py。
# 依赖 core（根/展示/类型）、auth（会话与审计）、fs（目录校验）、upload（接收落盘）。

try:
    from .auth import _auth_audit, _auth_connect, _forwarded_proto
    from .core import (
        _EDIT_MAX_BYTES,
        _PV_DATA_DIRNAME,
        _TRASH_DIR,
        _display_path,
        _ensure_dir_700,
        _FsError,
        _index_type,
        _is_protected,
        _raw_parts,
        _root_alias,
        _upload_root_of,
        _within_roots,
    )
    from .fs import _fs_dir_path
    from .upload import _UPLOAD_NAME_MAX, _upload_publish, _UploadError
except ImportError:
    pass  # 合并模式：auth/core/fs/upload 先拼接，名字已在全局空间

import hashlib
import hmac
import math
import os
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs as _parse_qs

_SHARE_TTL_CHOICES = (3600, 21600, 86400, 604800)
_SHARE_MAX_FILES = 1000
_SHARE_MAX_BYTES = 10 * 1024 ** 3
# 可编辑分享只收 txt/md；每次覆盖前旧内容永久留档，但每条分享硬顶 50 MiB。
_SHARE_EDIT_EXTS = {".txt", ".md", ".markdown"}
_SHARE_EDIT_LIMIT_MAX = 9      # 可编辑轮数 0-9
_SHARE_TASK_MAX = 1024 ** 2    # 分享页任务勾选只处理 ≤1 MiB 的 md（渲染上限）
_SHARE_HISTORY_MAX_BYTES = 50 * 1024 ** 2
# 分享标题（主人可选的展示名）；40 字上限，纯文本落库。
_SHARE_TITLE_MAX = 40
_SHARE_KEEP_EXPIRED = 30 * 86400
_SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
# link 双向。send = 文件出（原分享）；receive = 匿名上传进一个目标目录。
_SHARE_MODES = ("send", "receive")
_SHARE_RECV_CAPS = (8 * 1024 ** 3, 16 * 1024 ** 3)
_SHARE_RECV_DEFAULT_CAP = 8 * 1024 ** 3
_SHARE_RECV_MAX_FILES = 1000
# per-share 锁 + 全局并发 slots；不再用一把全局锁覆盖整个 body 读取。
_SHARE_RECV_LOCKS = {}
_SHARE_RECV_LOCKS_LOCK = threading.Lock()
_SHARE_RECV_SLOTS = threading.BoundedSemaphore(2)
_SHARE_RECV_MAX_SECONDS = 1800
_SHARE_RECV_IDLE_TIMEOUT = 30
_SHARE_RECV_RATE_LIMITERS = {}
_SHARE_RECV_RATE_LOCK = threading.Lock()
# 分享编辑/任务串行化（body 读完后才取锁）；避免轮次/历史预算并发竞争。
_SHARE_EDIT_LOCK = threading.Lock()


def _share_recv_lock(share_id):
    with _SHARE_RECV_LOCKS_LOCK:
        key = int(share_id)
        lock = _SHARE_RECV_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SHARE_RECV_LOCKS[key] = lock
        return lock


class _ShareRateLimiter:
    """单链接 receive 速率；按 chunk 预约节奏，sleep 不持任何业务锁。"""

    def __init__(self, bytes_per_second):
        self.rate = max(0, int(bytes_per_second or 0))
        self.lock = threading.Lock()
        self.next = time.monotonic()

    def consume(self, count):
        if self.rate <= 0 or count <= 0:
            return
        with self.lock:
            now = time.monotonic()
            if self.next < now:
                self.next = now
            self.next += count / self.rate
            wait = self.next - now
        if wait > 0:
            time.sleep(wait)


def _share_recv_limiter(share_id, speed_mb):
    """按链接缓存 limiter；同一链接并发上传共享同一条速率。"""
    try:
        speed = int(speed_mb or 0)
        key = (int(share_id), speed)
    except (TypeError, ValueError):
        return None
    if speed <= 0:
        return None
    with _SHARE_RECV_RATE_LOCK:
        limiter = _SHARE_RECV_RATE_LIMITERS.get(key)
        if limiter is None:
            limiter = _ShareRateLimiter(speed * 1000000)
            _SHARE_RECV_RATE_LIMITERS[key] = limiter
        return limiter
_SHARE_RECV_RAND = "abcdefghijklmnopqrstuvwxyz0123456789"
_SHARE_RECV_NAME_RETRY = 5


class _ShareError(Exception):
    """分享创建/解析的可预期错误（CLI/路由转成 4xx）。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


def _share_count(st):
    """管理页角标：当前仍有效的分享数（过期/撤销不计）。"""
    data_dir = st.get("data_dir")
    if not data_dir:
        return 0
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM shares WHERE revoked_at=0 AND expires_at>?",
                (time.time(),)).fetchone()
            return int(row["n"]) if row else 0
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def _share_touch(data_dir, share_id):
    if not data_dir:
        return
    try:
        conn = _auth_connect(data_dir)
        try:
            conn.execute("UPDATE shares SET hits=hits+1,last_access=? WHERE id=?",
                         (time.time(), int(share_id)))
            conn.commit()
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        pass


def _share_list(st):
    """管理页数据：内容摘要/大小/到期/状态；只返回摘要，不返回每个文件的路径。"""
    data_dir = st.get("data_dir") or ""
    if not data_dir:
        return []
    try:
        conn = _auth_connect(data_dir)
        try:
            rows = conn.execute(
                "SELECT s.id,s.token,s.title,s.created_at,s.expires_at,s.revoked_at,"
                " s.allow_edit,s.edit_limit,s.edit_open,s.edit_round,"
                " s.mode,s.target_label,s.recv_cap,s.recv_speed,s.recv_bytes,s.recv_files,"
                " SUM(CASE WHEN s.edit_round>0 AND i.used_round<s.edit_round THEN 1 ELSE 0 END)"
                "  AS unused,"
                " COUNT(i.ord) AS n, COALESCE(SUM(i.size),0) AS bytes"
                " FROM shares s LEFT JOIN share_items i ON i.share_id=s.id"
                " GROUP BY s.id ORDER BY s.created_at DESC LIMIT 500").fetchall()
            now = time.time()
            out = []
            for row in rows:
                mode = row["mode"] or "send"
                recv = mode == "receive"
                names = [] if recv else [r["name"] for r in conn.execute(
                    "SELECT name FROM share_items WHERE share_id=? ORDER BY ord LIMIT 3",
                    (row["id"],)).fetchall()]
                limit = 0 if recv else max(0, min(9, int(row["edit_limit"] or 0)))
                roundv = 0 if recv else int(row["edit_round"] or 0)
                unused = (not recv) and int(row["unused"] or 0) > 0
                remaining = (max(0, limit - roundv + (1 if unused else 0))
                             if limit > 0 and roundv > 0 else 0)
                can_add = bool((not recv) and limit > 0 and (
                    (unused and limit < 9) or
                    ((not unused) and (roundv < limit or limit < 9))))
                out.append({
                    "id": int(row["id"]),
                    "path": "/s/" + row["token"],
                    "title": row["title"] or "",
                    "created_at": float(row["created_at"]),
                    "expires_at": float(row["expires_at"]),
                    "revoked_at": float(row["revoked_at"] or 0),
                    "allow_edit": bool(row["allow_edit"]) and not recv,
                    "edit_limit": limit,
                    "remaining": remaining,
                    "can_add": can_add,
                    "edit_open": bool(row["edit_open"]) and not recv,
                    "edit_round": roundv,
                    "mode": mode,
                    "target": row["target_label"] or "",
                    "recv_cap": int(row["recv_cap"] or 0),
                    "recv_speed": int(row["recv_speed"] or 0),
                    "recv_bytes": int(row["recv_bytes"] or 0),
                    "recv_files": int(row["recv_files"] or 0),
                    "count": (int(row["recv_files"] or 0) if recv
                              else int(row["n"] or 0)),
                    "bytes": (int(row["recv_bytes"] or 0) if recv
                              else int(row["bytes"] or 0)),
                    "history_bytes": (0 if recv else _share_history_bytes(
                        data_dir, int(row["id"]))),
                    "names": names,
                    "expired": float(row["expires_at"]) <= now,
                    "revoked": bool(row["revoked_at"]),
                    "active": (not row["revoked_at"]) and float(row["expires_at"]) > now,
                })
            return out
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _share_ids(raw):
    """批量接口的 id 列表（兼容单个 id；去重、跳过非法值）。"""
    if isinstance(raw, (int, str)):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = []
    for value in raw[:500]:
        try:
            share_id = int(value)
        except (TypeError, ValueError):
            continue
        if share_id > 0 and share_id not in out:
            out.append(share_id)
    return out


def _share_revoke(st, ids):
    """批量撤销；返回 (done, errors)。active 才可撤销，已撤销/不存在逐条回报。"""
    data_dir = st.get("data_dir") or ""
    ids = _share_ids(ids)
    if not data_dir or not ids:
        return 0, []
    try:
        conn = _auth_connect(data_dir)
        try:
            marks = ",".join("?" for _ in ids)
            rows = {row["id"]: row for row in conn.execute(
                "SELECT id,revoked_at FROM shares WHERE id IN (%s)" % marks, ids)}
            errors, active = [], []
            for share_id in ids:
                row = rows.get(share_id)
                if row is None:
                    errors.append({"id": share_id, "error": "分享不存在"})
                elif row["revoked_at"]:
                    errors.append({"id": share_id, "error": "已撤销"})
                else:
                    active.append(share_id)
            done = 0
            if active:
                marks = ",".join("?" for _ in active)
                cur = conn.execute(
                    "UPDATE shares SET revoked_at=? WHERE id IN (%s) AND revoked_at=0"
                    % marks, [time.time()] + active)
                done = int(cur.rowcount or 0)
                conn.commit()
            return done, errors
        finally:
            conn.close()
    except sqlite3.Error:
        return 0, [{"error": "数据库错误"}]


def _share_clean(st, ids):
    """删除已撤销/过期分享的**记录**（不动磁盘文件）；active 拒绝。"""
    data_dir = st.get("data_dir") or ""
    ids = _share_ids(ids)
    if not data_dir or not ids:
        return 0, []
    try:
        conn = _auth_connect(data_dir)
        try:
            marks = ",".join("?" for _ in ids)
            rows = {row["id"]: row for row in conn.execute(
                "SELECT id,revoked_at,expires_at FROM shares WHERE id IN (%s)" % marks,
                ids)}
            now = time.time()
            errors, deletable = [], []
            for share_id in ids:
                row = rows.get(share_id)
                if row is None:
                    errors.append({"id": share_id, "error": "分享不存在"})
                elif not row["revoked_at"] and float(row["expires_at"] or 0) > now:
                    errors.append({"id": share_id, "error": "有效分享需先撤销"})
                else:
                    deletable.append(share_id)
            if deletable:
                marks = ",".join("?" for _ in deletable)
                conn.execute("DELETE FROM share_items WHERE share_id IN (%s)" % marks,
                             deletable)
                conn.execute("DELETE FROM shares WHERE id IN (%s)" % marks, deletable)
                conn.commit()
            return len(deletable), errors
        finally:
            conn.close()
    except sqlite3.Error:
        return 0, [{"error": "数据库错误"}]


def _share_title(raw):
    """分享标题——trim、去控制字符、折叠空白，最多 40 字；空串合法。

    标题只做展示（`textContent`），不参与链接，也不写审计。
    """
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise _ShareError(400, "分享标题无效")
    text = "".join(ch for ch in raw if ch.isprintable())
    text = " ".join(text.split())
    if len(text) > _SHARE_TITLE_MAX:
        raise _ShareError(400, "分享标题最多 %d 个字符" % _SHARE_TITLE_MAX)
    return text


def _share_create(st, keys, ttl, allow_edit=False,
                  edit_limit=None, title="", mode="send", target_id=None,
                  recv_cap=0, recv_speed=0):
    """把页面 key 解析成 根别名 + 根内相对路径 并落库；路径永不来自客户端。

    `mode="send"` 是原分享；`mode="receive"` 只落目标目录（alias + rel），
    不建 share_items，接收方上传由 `_share_receive_target` 每次重新解析。
    """
    mode = str(mode or "send").strip().lower()
    if mode not in _SHARE_MODES:
        raise _ShareError(400, "链接方向无效")
    if not isinstance(ttl, int) or ttl not in _SHARE_TTL_CHOICES:
        raise _ShareError(400, "分享有效期无效")
    title = _share_title(title)
    data_dir = st.get("data_dir") or ""
    if not data_dir:
        raise _ShareError(500, "数据目录未就绪")
    roots_real = st.get("roots_real") or []
    target_alias = target_rel = target_label = target_root_hash = ""
    rows, seen = [], set()
    total = 0
    if mode == "receive":
        if keys:
            raise _ShareError(400, "receive 链接不需要选择文件")
        if target_id in (None, ""):
            raise _ShareError(400, "请选择接收目录")
        try:
            target_path = _fs_dir_path(st, target_id)
        except _FsError as exc:
            raise _ShareError(exc.status, exc.message)
        root = _upload_root_of(target_path, roots_real)
        if not root:
            raise _ShareError(404, "接收目录不在允许根内")
        if (st.get("root_read_only") or {}).get(root):
            raise _ShareError(403, "接收目录是只读的")
        rel = os.path.relpath(target_path, root)
        rel = "" if rel == "." else "/".join(rel.split(os.sep))
        parts = rel.split("/") if rel else []
        if parts and parts[0] == _TRASH_DIR:
            raise _ShareError(404, "回收站不能作为接收目录")
        if _PV_DATA_DIRNAME in parts:
            raise _ShareError(403, "工具数据目录不能作为接收目录")
        target_alias = _root_alias(roots_real, root)
        target_rel = rel
        label = _display_path(st, target_path)
        if not label or label == target_path:
            root_label = _display_path(st, root)
            if not root_label or root_label == root:
                root_label = os.path.basename(root)
            label = root_label + (("/" + rel) if rel else "")
        target_label = label[:200]
        target_root_hash = _share_root_hash(root)
        try:
            recv_cap = int(recv_cap or _SHARE_RECV_DEFAULT_CAP)
        except (TypeError, ValueError):
            raise _ShareError(400, "接收容量无效")
        if recv_cap not in _SHARE_RECV_CAPS:
            raise _ShareError(400, "接收容量只能是 8 G 或 16 G")
        try:
            recv_speed = int(recv_speed or 0)
        except (TypeError, ValueError):
            raise _ShareError(400, "上传限速只能是 30/50/100 MB/s 或不限")
        if recv_speed not in (0, 30, 50, 100):
            raise _ShareError(400, "上传限速只能是 30/50/100 MB/s 或不限")
        allow_edit = 0
        edit_limit = 0
        edit_open = 0
        edit_round = 0
    else:
        if not isinstance(keys, list) or not keys:
            raise _ShareError(400, "请选择要分享的文件")
        if edit_limit is None:
            edit_limit = 1 if allow_edit else 0
        try:
            edit_limit = int(edit_limit)
        except (TypeError, ValueError):
            raise _ShareError(400, "编辑轮数无效")
        if edit_limit < 0 or edit_limit > _SHARE_EDIT_LIMIT_MAX:
            raise _ShareError(400, "编辑轮数必须是 0-%d" % _SHARE_EDIT_LIMIT_MAX)
        allow_edit = 1 if edit_limit > 0 else 0
        edit_open = allow_edit
        edit_round = 1 if allow_edit else 0
        recv_cap = 0
        recv_speed = 0
        files = st.get("files") or {}
        names = st.get("names") or {}
        for key in keys:
            if not isinstance(key, str):
                raise _ShareError(400, "文件参数无效")
            path = files.get(key)
            if path is None:
                raise _ShareError(404, "文件不存在或已移出允许根")
            if os.path.islink(path):
                raise _ShareError(404, "不分享软链")
            try:
                real = os.path.realpath(path)
                size = os.path.getsize(real)
            except OSError:
                raise _ShareError(404, "文件不存在或已移出允许根")
            if not _within_roots(real, roots_real) or not os.path.isfile(real):
                raise _ShareError(404, "文件不存在或已移出允许根")
            root, rel, alias = _raw_parts(roots_real, real)
            if not root or not alias or not rel:
                raise _ShareError(404, "文件不在允许根内")
            if _PV_DATA_DIRNAME in rel.split("/"):
                raise _ShareError(400, "工具数据目录不能分享")
            if rel.split("/")[0] == ".trash":
                raise _ShareError(404, "回收站内容不能分享")
            if _is_protected(st, real):
                raise _ShareError(403, "服务自身目录不能分享")
            ident = (alias, rel)
            if ident in seen:
                continue
            seen.add(ident)
            rows.append({
                "root_alias": alias,
                "root_hash": _share_root_hash(root),
                "rel": rel,
                "name": names.get(real) or names.get(path) or os.path.basename(real),
                "size": int(size),
            })
            total += int(size)
            if len(rows) > _SHARE_MAX_FILES:
                raise _ShareError(413, "一次最多分享 %d 个文件" % _SHARE_MAX_FILES)
            if total > _SHARE_MAX_BYTES:
                raise _ShareError(413, "分享总大小超过 10 GiB")
        if not rows:
            raise _ShareError(400, "请选择要分享的文件")
    token = secrets.token_urlsafe(32)
    now = time.time()
    expires = now + ttl
    conn = _auth_connect(data_dir)
    try:
        cur = conn.execute(
            "INSERT INTO shares(token,code,title,created_at,expires_at,allow_revoke,"
            " allow_edit,edit_limit,edit_open,edit_round,mode,target_alias,target_rel,"
            " target_label,target_root_hash,recv_cap,recv_speed)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (token, "", title, now, expires, 1, allow_edit, edit_limit,
             edit_open, edit_round, mode, target_alias, target_rel, target_label,
             target_root_hash, recv_cap, recv_speed))
        share_id = int(cur.lastrowid)
        if rows:
            conn.executemany(
                "INSERT INTO share_items(share_id,ord,root_alias,root_hash,rel,"
                "name,size) VALUES(?,?,?,?,?,?,?)",
                [(share_id, i, row["root_alias"], row["root_hash"], row["rel"],
                  row["name"], row["size"]) for i, row in enumerate(rows)])
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise _ShareError(500, "分享创建失败")
    finally:
        conn.close()
    return {"id": share_id, "token": token, "title": title,
            "expires_at": expires, "count": len(rows), "bytes": total,
            "allow_edit": bool(allow_edit),
            "edit_limit": edit_limit, "mode": mode, "target": target_label,
            "recv_cap": recv_cap, "recv_speed": recv_speed,
            "recv_files": 0, "recv_bytes": 0}


def _share_regenerate(st, share_id):
    """换一个 token（同清单、同到期），旧链接立即失效；不延长有效期。"""
    data_dir = st.get("data_dir") or ""
    conn = _auth_connect(data_dir)
    token = ""
    expires = 0.0
    try:
        row = conn.execute(
            "SELECT id,token,expires_at,revoked_at FROM shares WHERE id=?",
            (int(share_id),)).fetchone()
        if not row:
            raise _ShareError(404, "链接不存在")
        if row["revoked_at"] or float(row["expires_at"]) <= time.time():
            raise _ShareError(410, "链接已结束")
        token = secrets.token_urlsafe(32)
        expires = float(row["expires_at"])
        conn.execute("UPDATE shares SET token=? WHERE id=?", (token, int(share_id)))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise _ShareError(500, "重新生成失败")
    finally:
        conn.close()
    return {"id": int(share_id), "token": token, "path": "/s/" + token,
            "expires_at": expires}


def _share_lookup(data_dir, token):
    if not data_dir or not token or not _SHARE_TOKEN_RE.match(token):
        return None
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT * FROM shares WHERE token=?", (token,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _share_by_id(data_dir, share_id):
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT * FROM shares WHERE id=?",
                               (int(share_id),)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        return None


_QR_BLOCKS = {
    1: (10, ((1, 16),)),
    2: (16, ((1, 28),)),
    3: (26, ((1, 44),)),
    4: (18, ((2, 32),)),
    5: (24, ((2, 43),)),
    6: (16, ((4, 27),)),
    7: (18, ((4, 31),)),
    8: (22, ((2, 38), (2, 39))),
    9: (22, ((3, 36), (2, 37))),
    10: (26, ((4, 43), (1, 44))),
}
_QR_ALIGN = {
    2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34),
    7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50),
}


def _qr_gf_mul(x, y):
    """GF(256) 乘法，本原多项式 0x11D。"""
    r = 0
    for _ in range(8):
        if y & 1:
            r ^= x
        y >>= 1
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    return r


def _qr_rs_divisor(degree):
    """Reed-Solomon 生成多项式（去掉首项 1，最高次在前）。"""
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _qr_gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _qr_gf_mul(root, 0x02)
    return result


def _qr_rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _qr_gf_mul(coef, factor)
    return result


def _qr_data_capacity(ver):
    return sum(n * d for n, d in _QR_BLOCKS[ver][1])


def _qr_codewords(payload, ver):
    """数据字节 → 交织后的数据码字 + ECC 码字。"""
    ecc_len, groups = _QR_BLOCKS[ver]
    total = _qr_data_capacity(ver)
    bits = []

    def push(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    push(0b0100, 4)                                  # byte 模式
    push(len(payload), 8 if ver <= 9 else 16)
    for b in payload:
        push(b, 8)
    push(0, min(4, total * 8 - len(bits)))           # 终止符
    while len(bits) % 8:
        bits.append(0)
    words = [int("".join(map(str, bits[i:i + 8])), 2)
             for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(words) < total:
        words.append(pad)
        pad ^= 0xEC ^ 0x11
    divisor = _qr_rs_divisor(ecc_len)
    blocks = []
    pos = 0
    for n, dlen in groups:
        for _ in range(n):
            dat = words[pos:pos + dlen]
            pos += dlen
            blocks.append((dat, _qr_rs_remainder(dat, divisor)))
    out = []
    for i in range(max(len(d) for d, _ in blocks)):
        for dat, _ in blocks:
            if i < len(dat):
                out.append(dat[i])
    for i in range(ecc_len):
        for _, ecc in blocks:
            out.append(ecc[i])
    return out


def _qr_format_bits(mask):
    data = mask                                        # ECC M = 0b00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _qr_version_bits(ver):
    rem = ver
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (ver << 12) | rem


def _qr_mask(mask, r, c):
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _qr_penalty(mod):
    n = len(mod)
    score = 0
    for line in list(mod) + [list(col) for col in zip(*mod)]:
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + run - 5
                run = 1
        if run >= 5:
            score += 3 + run - 5
        s = "".join("1" if v else "0" for v in line)
        score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for y in range(n - 1):
        for x in range(n - 1):
            v = mod[y][x]
            if v == mod[y][x + 1] == mod[y + 1][x] == mod[y + 1][x + 1]:
                score += 3
    dark = sum(1 for row in mod for v in row if v)
    total = n * n
    score += ((abs(dark * 20 - total * 10) + total - 1) // total - 1) * 10
    return score


def _qr_matrix(payload):
    """返回 (version, mask, matrix)；matrix 为 bool 行列表，未含静区。"""
    data = payload.encode("utf-8")
    ver = None
    for v in range(1, 11):
        need = 4 + (8 if v <= 9 else 16) + len(data) * 8
        if need <= _qr_data_capacity(v) * 8:
            ver = v
            break
    if ver is None:
        raise ValueError("QR payload too long")
    size = ver * 4 + 17
    mod = [[False] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def put(r, c, v):
        if 0 <= r < size and 0 <= c < size:
            mod[r][c] = bool(v)
            func[r][c] = True

    def finder(r0, c0):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                dark = ((0 <= dr <= 6 and dc in (0, 6)) or
                        (0 <= dc <= 6 and dr in (0, 6)) or
                        (2 <= dr <= 4 and 2 <= dc <= 4))
                put(r0 + dr, c0 + dc, dark)

    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)
    for i in range(8, size - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    if ver >= 2:
        for r in _QR_ALIGN[ver]:
            for c in _QR_ALIGN[ver]:
                if (r <= 7 and c <= 7) or (r <= 7 and c >= size - 8) or \
                        (r >= size - 8 and c <= 7):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        put(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)

    def draw_format(bits):
        # 第一份：左上角沿列 8 / 行 8；第二份：左下与右上；暗模块恒亮。
        for i in range(6):
            put(i, 8, (bits >> i) & 1)
        put(7, 8, (bits >> 6) & 1)
        put(8, 8, (bits >> 7) & 1)
        put(8, 7, (bits >> 8) & 1)
        for i in range(9, 15):
            put(8, 14 - i, (bits >> i) & 1)
        for i in range(8):
            put(8, size - 1 - i, (bits >> i) & 1)
        for i in range(8, 15):
            put(size - 15 + i, 8, (bits >> i) & 1)
        put(size - 8, 8, True)

    draw_format(_qr_format_bits(0))
    if ver >= 7:
        vb = _qr_version_bits(ver)
        for i in range(18):
            bit = (vb >> i) & 1
            a = size - 11 + i % 3
            b = i // 3
            put(b, a, bit)
            put(a, b, bit)

    bits = []
    for b in _qr_codewords(data, ver):
        for i in range(7, -1, -1):
            bits.append((b >> i) & 1)
    idx = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not func[y][x] and idx < len(bits):
                    mod[y][x] = bool(bits[idx])
                    idx += 1
        right -= 2

    best = None
    for mask in range(8):
        cand = [row[:] for row in mod]
        for y in range(size):
            for x in range(size):
                if not func[y][x] and _qr_mask(mask, y, x):
                    cand[y][x] = not cand[y][x]
        fmt = _qr_format_bits(mask)
        for i in range(6):
            cand[i][8] = bool((fmt >> i) & 1)
        cand[7][8] = bool((fmt >> 6) & 1)
        cand[8][8] = bool((fmt >> 7) & 1)
        cand[8][7] = bool((fmt >> 8) & 1)
        for i in range(9, 15):
            cand[8][14 - i] = bool((fmt >> i) & 1)
        for i in range(8):
            cand[8][size - 1 - i] = bool((fmt >> i) & 1)
        for i in range(8, 15):
            cand[size - 15 + i][8] = bool((fmt >> i) & 1)
        cand[size - 8][8] = True
        p = _qr_penalty(cand)
        if best is None or p < best[0]:
            best = (p, mask, cand)
    return ver, best[1], best[2]


def _qr_svg(payload, box=4):
    """二维码 SVG 字符串；静区 4 模块，白底黑模块，随容器缩放。"""
    _ver, _mask, mod = _qr_matrix(payload)
    n = len(mod)
    dim = n + box * 2
    parts = []
    for y in range(n):
        x = 0
        while x < n:
            if not mod[y][x]:
                x += 1
                continue
            start = x
            while x < n and mod[y][x]:
                x += 1
            parts.append("M%d,%dh%dv1h-%dz" % (
                start + box, y + box, x - start, x - start))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
            'width="%d" height="%d" shape-rendering="crispEdges" '
            'role="img" aria-label="link QR code">'
            '<rect width="100%%" height="100%%" fill="#fff"/>'
            '<path d="%s" fill="#000"/></svg>') % (
        dim, dim, dim, dim, " ".join(parts))


def _share_qr_origin(handler, st):
    """二维码载荷里的 origin：Host 头 + 可信代理声明的 scheme。"""
    host = (handler.headers.get("Host") or "").strip()
    if not host or len(host) > 255:
        return ""
    if any(ord(ch) < 33 or ch in "/?#@" for ch in host):
        return ""
    auth = (st or {}).get("auth") or {}
    scheme = "https" if _forwarded_proto(handler, auth) == "https" else "http"
    return scheme + "://" + host


def _share_items(data_dir, share_id):
    try:
        conn = _auth_connect(data_dir)
        try:
            rows = conn.execute(
                "SELECT ord,root_alias,root_hash,rel,name,size,used_round FROM share_items "
                "WHERE share_id=? ORDER BY ord", (share_id,)).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _share_resolve(st, item):
    """把库里保存的 根别名 + 相对路径 重新解析成当前磁盘路径（归属根/软链/穿越校验）。"""
    alias = item.get("root_alias") or ""
    rel = item.get("rel") or ""
    if not alias or not rel or rel.startswith("/") or "\x00" in rel:
        return None
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    if parts[0] == ".trash" or _PV_DATA_DIRNAME in parts:
        return None
    roots = st.get("roots_real") or []
    root = None
    want_hash = item.get("root_hash") or ""
    if want_hash:
        # 根顺序可能变化（CLI 与服务端 --allow 不同），按指纹找根。
        for candidate in roots:
            if hmac.compare_digest(want_hash, _share_root_hash(candidate)):
                root = candidate
                break
    else:
        # 旧行没有指纹（重启会清空 shares，正常不会走到）；回退别名。
        for candidate in roots:
            if _root_alias(roots, candidate) == alias:
                root = candidate
                break
    if root is None:
        return None
    path = os.path.join(root, *parts)
    try:
        if os.path.islink(path):
            return None
        real = os.path.realpath(path)
        # 祖先目录被换成软链时，真实路径会离开存储的 rel；拒绝。
        if real != os.path.normpath(os.path.abspath(path)):
            return None
        if not _within_roots(real, st.get("roots_real") or []):
            return None
        if _is_protected(st, real):
            return None
        if not os.path.isfile(real):
            return None
        return real
    except OSError:
        return None


def _share_root_hash(root):
    """目标根指纹。根顺序变化时别名可能指向另一个根，哈希不匹配即拒写。"""
    return hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest()


def _share_receive_target(st, share):
    """解析 receive 链接的目标目录；每次请求重新校验归属根/只读/保留命名空间。"""
    if not share or (share.get("mode") or "send") != "receive":
        return None
    alias = share.get("target_alias") or ""
    rel = share.get("target_rel") or ""
    root_hash = share.get("target_root_hash") or ""
    if not alias or not root_hash:
        return None
    roots = st.get("roots_real") or []
    root = None
    for candidate in roots:
        if _root_alias(roots, candidate) == alias:
            root = candidate
            break
    if root is None or not hmac.compare_digest(root_hash, _share_root_hash(root)):
        return None
    if rel:
        if rel.startswith("/") or "\x00" in rel:
            return None
        parts = rel.split("/")
        if any(part in ("", ".", "..") for part in parts):
            return None
        if parts[0] == _TRASH_DIR or _PV_DATA_DIRNAME in parts:
            return None
        path = os.path.join(root, *parts)
    else:
        path = root
    try:
        if os.path.islink(path):
            return None
        real = os.path.realpath(path)
        if real != os.path.normpath(os.path.abspath(path)):
            return None
        if not _within_roots(real, roots) or not os.path.isdir(real):
            return None
    except OSError:
        return None
    owner = _upload_root_of(real, roots)
    if not owner or (st.get("root_read_only") or {}).get(owner):
        return None
    if _is_protected(st, real):
        return None
    rel_real = os.path.relpath(real, owner).split(os.sep)
    if rel_real and rel_real[0] == _TRASH_DIR:
        return None
    if _PV_DATA_DIRNAME in rel_real:
        return None
    return real


def _truncate_utf8(text, max_bytes):
    raw = str(text or "").encode("utf-8")
    if len(raw) <= max_bytes:
        return str(text or "")
    return raw[:max(0, max_bytes)].decode("utf-8", "ignore")


def _share_recv_name(original):
    """receive 上传一律改名 `<stem>-YYYYMMDD-HHMMSS-<4 位小写字母数字>.<ext>`。"""
    stem, ext = os.path.splitext(str(original or ""))
    if not stem:
        stem = "file"
    if len(ext.encode("utf-8")) > 32:
        ext = _truncate_utf8(ext, 32)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    rand = "".join(secrets.choice(_SHARE_RECV_RAND) for _ in range(4))
    suffix = "-%s-%s" % (stamp, rand)
    room = _UPLOAD_NAME_MAX - len(ext.encode("utf-8")) - len(suffix.encode("utf-8"))
    stem = _truncate_utf8(stem, max(1, room)) or "file"
    return stem + suffix + ext


def _share_recv_publish(tmp, target_dir, original):
    """把临时文件挂成时间戳名；同名（极小概率）换随机串重试，不覆盖。"""
    for _ in range(_SHARE_RECV_NAME_RETRY):
        name = _share_recv_name(original)
        final = os.path.join(target_dir, name)
        try:
            _upload_publish(tmp, final)
            return name, final
        except _UploadError as exc:
            if exc.status == 409:
                continue
            raise
    raise _UploadError(500, "无法生成唯一文件名")


def _share_recv_add(data_dir, share_id, size):
    """原子累加 receive 计数；返回 (files, bytes, cap)。超限回滚并抛 413。"""
    conn = _auth_connect(data_dir)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT recv_files,recv_bytes,recv_cap FROM shares WHERE id=?",
            (int(share_id),)).fetchone()
        if not row:
            conn.rollback()
            raise _UploadError(410, "链接已过期或已撤销")
        files = int(row["recv_files"] or 0)
        used = int(row["recv_bytes"] or 0)
        cap = int(row["recv_cap"] or 0)
        if files >= _SHARE_RECV_MAX_FILES or (cap > 0 and used + size > cap):
            conn.rollback()
            raise _UploadError(413, "接收链接容量已满", code="full")
        conn.execute(
            "UPDATE shares SET recv_files=recv_files+1, recv_bytes=recv_bytes+? "
            "WHERE id=?", (int(size), int(share_id)))
        conn.commit()
        return files + 1, used + int(size), cap
    except _UploadError:
        raise
    except sqlite3.Error:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise _UploadError(500, "接收计数写入失败")
    finally:
        conn.close()


def _share_active(share):
    return bool(share) and not share.get("revoked_at") \
        and float(share.get("expires_at") or 0) > time.time()


def _share_public_items(st, share):
    """分享页可下载项：库里顺序 + 当前磁盘状态；缺失文件静默跳过。"""
    out = []
    for item in _share_items(st.get("data_dir") or "", int(share["id"])):
        path = _share_resolve(st, item)
        if path is None:
            continue
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        name = item.get("name") or os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0
        out.append({"ord": int(item["ord"]), "name": name, "size": int(size),
                    "mtime": mtime, "ext": ext, "kind": _index_type(ext, path),
                    "path": path, "used_round": int(item.get("used_round") or 0)})
    return out


def _share_manifest(st, share):
    """链接的机器可读清单（匿名、token 即凭据；不暴露接收目标）。"""
    token = share["token"]
    mode = share.get("mode") or "send"
    base = {"api": 1, "success": True, "mode": mode,
            "title": share.get("title") or "",
            "expires_at": float(share["expires_at"])}
    if mode == "receive":
        base.update({
            "cap_bytes": int(share.get("recv_cap") or 0),
            "used_bytes": int(share.get("recv_bytes") or 0),
            "files": int(share.get("recv_files") or 0),
            "max_files": _SHARE_RECV_MAX_FILES,
            "naming": "<stem>-YYYYMMDD-HHMMSS-xxxx.<ext>",
            "upload": "/s/%s/u" % token,
        })
        return base
    items = _share_public_items(st, share)
    files = [{"ord": int(it["ord"]), "name": it["name"],
              "size": int(it["size"]), "mtime": float(it.get("mtime") or 0),
              "url": "/s/%s/f/%d" % (token, int(it["ord"]))} for it in items]
    base.update({"count": len(files), "bytes": sum(f["size"] for f in files),
                 "download_all": "/s/%s/zip" % token, "files": files})
    return base


def _wants_json(accept, query):
    fmt = (_parse_qs(query).get("format") or [""])[0].lower()
    return fmt == "json" or "application/json" in (accept or "").lower()


def _share_history_bytes(data_dir, share_id):
    """该分享全部 revision 的字节数（50 MiB 硬顶）。"""
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT COALESCE(SUM(size),0) AS n FROM share_revisions WHERE share_id=?",
                (int(share_id),)).fetchone()
        finally:
            conn.close()
        return int(row["n"] or 0) if row else 0
    except (sqlite3.Error, TypeError, ValueError):
        return 0


def _share_revision_public(row):
    return {"id": int(row["id"]), "share_id": int(row["share_id"]),
            "ord": int(row["ord"]), "name": row["name"],
            "share_label": row["share_label"],
            "size": int(row["size"] or 0), "round": int(row["round"] or 0),
            "kind": row["kind"] or "", "created_at": float(row["created_at"])}


def _share_revision_rows(data_dir, share_id=None, ordv=None):
    try:
        conn = _auth_connect(data_dir)
        try:
            sql = ("SELECT id,share_id,ord,name,share_label,editor,size,round,kind,"
                   "created_at,file FROM share_revisions")
            args = []
            where = []
            if share_id is not None:
                where.append("share_id=?")
                args.append(int(share_id))
            if ordv is not None:
                where.append("ord=?")
                args.append(int(ordv))
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY created_at DESC, id DESC"
            return [dict(row) for row in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        return []


def _share_revision_row(data_dir, revision_id):
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT id,share_id,ord,name,share_label,editor,size,round,kind,"
                "created_at,root_alias,root_hash,rel,file FROM share_revisions WHERE id=?",
                (int(revision_id),)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        return None


def _share_edited_list(data_dir):
    """按文件聚合的归档（只含有 revision 的文件）。"""
    if not data_dir:
        return []
    try:
        conn = _auth_connect(data_dir)
        try:
            rows = conn.execute(
                "SELECT share_id,ord,name,share_label,COUNT(*) AS versions,"
                " SUM(size) AS bytes, MAX(created_at) AS last_at"
                " FROM share_revisions r GROUP BY share_id,ord"
                " ORDER BY last_at DESC, share_id DESC, ord ASC").fetchall()
            return [{"share_id": int(row["share_id"]), "ord": int(row["ord"]),
                     "name": row["name"], "share_label": row["share_label"],
                     "versions": int(row["versions"] or 0),
                     "bytes": int(row["bytes"] or 0),
                     "last_at": float(row["last_at"] or 0)} for row in rows]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _share_revision_dir(data_dir, share_id):
    return os.path.join(data_dir, "share_revisions", str(int(share_id)))


def _share_revision_file(data_dir, share_id, file_name):
    if not file_name or os.path.basename(file_name) != file_name:
        return None
    path = os.path.join(_share_revision_dir(data_dir, share_id), file_name)
    real = os.path.realpath(path)
    base = os.path.realpath(_share_revision_dir(data_dir, share_id))
    if not real.startswith(base + os.sep):
        return None
    return real


def _share_revision_drop(data_dir, revision_id, rev_path):
    """/失败路径补删 revision 行 + 文件（尽力而为，不掩盖原错误）。"""
    if revision_id:
        try:
            conn = _auth_connect(data_dir)
            try:
                conn.execute("DELETE FROM share_revisions WHERE id=?",
                             (int(revision_id),))
                conn.commit()
            finally:
                conn.close()
        except (sqlite3.Error, TypeError, ValueError):
            pass
    if rev_path:
        try:
            os.unlink(rev_path)
        except OSError:
            pass


def _share_mt(raw):
    """分享写请求的 mtime；缺省 None，非有限数值返回错误串。"""
    if raw is None:
        return None, None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None, "mt 无效"
    if not math.isfinite(value):
        return None, "mt 无效"
    return value, None


def _share_edit_remaining(share, items):
    """剩余可编辑轮数（含当前未用轮）与 + 是否还能加/进下一轮。"""
    limit = int(share.get("edit_limit") or 0)
    roundv = int(share.get("edit_round") or 0)
    if limit <= 0 or roundv <= 0:
        return 0, False
    unused = any(int(it.get("used_round") or 0) < roundv for it in items)
    remaining = max(0, limit - roundv + (1 if unused else 0))
    if unused:
        can_add = limit < _SHARE_EDIT_LIMIT_MAX
    else:
        can_add = roundv < limit or limit < _SHARE_EDIT_LIMIT_MAX
    return remaining, bool(can_add)


def _share_editable_item(st, share, item):
    """当前是否允许接收方编辑这个 share_item。"""
    limit = int(share.get("edit_limit") or 0)
    roundv = int(share.get("edit_round") or 0)
    if not (share.get("allow_edit") and share.get("edit_open")
            and limit > 0 and 0 < roundv <= limit):
        return False
    if int(item.get("used_round") or 0) >= roundv:
        return False
    path = item.get("path")
    if not path or os.path.splitext(path)[1].lower() not in _SHARE_EDIT_EXTS:
        return False
    if int(item.get("size") or 0) > _EDIT_MAX_BYTES:
        return False
    root, _rel, _alias = _raw_parts(st.get("roots_real") or [], os.path.realpath(path))
    if not root or (st.get("root_read_only") or {}).get(root):
        return False
    return True


def _share_task_item(st, share, item):
    """分享页 md 任务框是否可勾选——编辑已开放即可，**不看剩余轮数**。

    只读分享（`edit_limit=0`）与 `close` 之后（`edit_open=0`）一律不可勾；
    勾选不消耗 `used_round`、不留 revision，只写审计。
    """
    limit = int(share.get("edit_limit") or 0)
    if not (share.get("allow_edit") and share.get("edit_open") and limit > 0):
        return False
    path = item.get("path") or ""
    if os.path.splitext(path)[1].lower() not in (".md", ".markdown"):
        return False
    if int(item.get("size") or 0) > _SHARE_TASK_MAX:
        return False
    root, _rel, _alias = _raw_parts(st.get("roots_real") or [], os.path.realpath(path))
    if not root or (st.get("root_read_only") or {}).get(root):
        return False
    return True


def _share_task_flip(old, new):
    """只接受“恰好一处 `[ ]` ↔ `[x]` 翻转、其余逐字节相同”。"""
    if len(old) != len(new) or old == new:
        return False
    i, n = 0, len(old)
    while i < n and old[i] == new[i]:
        i += 1
    if i == 0 or i + 1 >= n:
        return False
    if old[i - 1] != "[" or old[i + 1] != "]" or new[i - 1] != "[" or new[i + 1] != "]":
        return False
    if old[i] not in " xX" or new[i] not in " xX" or old[i].lower() == new[i].lower():
        return False
    return old[i + 2:] == new[i + 2:]


def _share_previewable(path):
    """分享页可只读预览的类型；HTML/SVG/PDF/disk/other 仍只下载。"""
    ext = os.path.splitext(path)[1].lower()
    kind = _index_type(ext, path)
    if kind == "img" and ext != ".svg":
        return True
    return kind in ("txt", "audio", "video")


def _share_reset_on_start(data_dir):
    """链接是运行期凭据；进程启动即释放全部链接，保留 share_revisions 归档。"""
    if not data_dir:
        return 0
    _ensure_dir_700(data_dir)
    released = 0
    conn = _auth_connect(data_dir)
    try:
        row = conn.execute("SELECT COUNT(*) AS n FROM shares").fetchone()
        released = int(row["n"]) if row else 0
        if released:
            conn.execute("DELETE FROM share_items")
            conn.execute("DELETE FROM shares")
            conn.commit()
    except sqlite3.Error:
        conn.rollback()
        released = 0
    finally:
        conn.close()
    if released:
        _auth_audit(data_dir, "share_reset_on_start", count=released)
    return released


def _share_purge(data_dir):
    """清掉过期/撤销超过 30 天的行（到期后的链接在此之前仍回 410，便于解释）。"""
    if not data_dir:
        return
    _ensure_dir_700(data_dir)
    cutoff = time.time() - _SHARE_KEEP_EXPIRED
    conn = _auth_connect(data_dir)
    try:
        conn.execute(
            "DELETE FROM share_items WHERE share_id IN ("
            " SELECT id FROM shares WHERE expires_at<? OR (revoked_at>0 AND revoked_at<?))",
            (cutoff, cutoff))
        conn.execute(
            "DELETE FROM shares WHERE expires_at<? OR (revoked_at>0 AND revoked_at<?)",
            (cutoff, cutoff))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
    finally:
        conn.close()


def _share_sweeper(data_dir, stop):
    while not stop.is_set():
        try:
            _share_purge(data_dir)
        except Exception:
            pass
        if stop.wait(3600):
            break
