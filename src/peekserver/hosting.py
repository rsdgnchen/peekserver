# hosting.py — 公开文件托管：发布/管理/公开读取/流量 cap
# reference 模型：只存 root_hash + rel + token，每次请求重新 realpath 校验；
# URL 即凭据、无 TTL。HTTP 路由与公开列表页在 routes_base.py。
# 依赖 core（根/展示/类型）、auth（存储与会话）、settings（cap）、shares（origin/hash）。

try:
    from .auth import _auth_connect, _is_loopback_ip
    from .core import (
        _AUDIO_EXTS,
        _IMAGE_EXTS,
        _STATE_LOCK,
        _VIDEO_EXTS,
        _display_path,
        _index_type,
        _is_protected,
        _raw_parts,
        _within_roots,
    )
    from .settings import _load_settings, _save_settings, _settings_write_lock
    from .shares import _share_qr_origin, _share_root_hash
except ImportError:
    pass  # 合并模式：auth/core/settings/shares 先拼接，名字已在全局空间

import os
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit as _urlsplit

# reference 模型：只存 root_hash + rel + token，每次请求重新校验后直接服务源文件。
# 0.53.0 补管理视图/cap/统计/rotate；**总开关仍不做**。
_HOSTING_MAX_ITEMS = 200
_HOSTING_MAX_FILES = 1000
_HOSTING_MAX_DEPTH = 16
_HOSTING_INLINE_EXTS = _IMAGE_EXTS | _AUDIO_EXTS | _VIDEO_EXTS
_HOSTING_ACTIVE_CSP = "default-src 'none'; sandbox"
_HOSTING_LOCK = threading.Lock()
_HOSTING_CAP_CHOICES = (0, 8, 16)
_HOSTING_CAP_G = 1024 ** 3


def _hosting_cap_for(size, mode):
    """off=0；挡位 8 时 >8G 条目自动用 16G；挡位 16 全 16G。"""
    if mode == 0:
        return 0
    if mode == 8 and int(size or 0) > 8 * _HOSTING_CAP_G:
        return 16 * _HOSTING_CAP_G
    return int(mode) * _HOSTING_CAP_G


def _hosting_cap_mode(data_dir):
    try:
        raw = int((_load_settings(data_dir) or {}).get("hosting_cap", 0))
    except (TypeError, ValueError):
        raw = 0
    return raw if raw in _HOSTING_CAP_CHOICES else 0


def _hosting_cap_update(data_dir, mode):
    """挡位变化后重算所有条目的 cap（traffic 不重置）。"""
    if mode not in _HOSTING_CAP_CHOICES:
        return False
    try:
        conn = _auth_connect(data_dir)
        try:
            conn.execute(
                "UPDATE hosting SET cap=CASE"
                " WHEN ?=0 THEN 0"
                " WHEN ?=8 AND size>? THEN ?"
                " ELSE ? END",
                (mode, mode, 8 * _HOSTING_CAP_G,
                 16 * _HOSTING_CAP_G, mode * _HOSTING_CAP_G))
            conn.commit()
            return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False


class _HostingError(Exception):
    """hosting 发布/解析错误；handler 转成 JSON。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = int(status)
        self.message = message


def _hosting_clean_rel(rel, allow_empty=False):
    """hosting 的根内相对路径：拒绝 NUL/`..`/隐藏段；allow_empty 只给文件夹根。"""
    raw = str(rel or "").replace("\\", "/")
    if "\x00" in raw:
        return None
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    if any(p.startswith(".") for p in parts):
        return None
    if not parts:
        return "" if allow_empty else None
    return "/".join(parts)


def _hosting_root_by_hash(st, root_hash):
    for root in (st.get("roots_real") or []):
        if _share_root_hash(root) == root_hash:
            return root
    return None


def _hosting_resolve(st, entry):
    """token 条目 → 源路径；每次请求重新校验根/软链/隐藏/保留命名空间。"""
    root = _hosting_root_by_hash(st, entry.get("root_hash") or "")
    if not root:
        return None
    rel = _hosting_clean_rel(entry.get("rel") or "",
                             allow_empty=(entry.get("kind") == "dir"))
    if rel is None:
        return None
    path = os.path.join(root, rel) if rel else root
    try:
        real = os.path.realpath(path)
        if real != os.path.normpath(os.path.abspath(path)):
            return None
        if os.path.commonpath([root, real]) != root:
            return None
    except (OSError, ValueError):
        return None
    if os.path.islink(path):
        return None
    # 配置变更后旧 file token 也不能读到后来成为保留目录的文件。
    if _is_protected(st, real):
        return None
    if entry.get("kind") == "dir":
        return real if os.path.isdir(real) else None
    return real if os.path.isfile(real) else None


def _hosting_under_protected(path, protected_paths):
    """realpath 后判断路径是否落在某个保留命名空间目录之下。

    `protected_paths` 是 `_service_state` 产出的 realpath 列表；无法 realpath 的条目
    保守视为受保护（跳过比泄露安全）。
    """
    if not protected_paths:
        return False
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return True
    for protected in protected_paths:
        if protected and (real == protected or real.startswith(protected + os.sep)):
            return True
    return False


def _hosting_folder_file(st, entry, rel):
    """文件夹条目 + 文件相对路径 → 文件路径；路径不得逃出该文件夹。"""
    folder = _hosting_resolve(st, entry)
    if not folder or not os.path.isdir(folder):
        return None
    clean = _hosting_clean_rel(rel)
    if clean is None:
        return None
    path = os.path.join(folder, clean)
    try:
        real = os.path.realpath(path)
        if os.path.commonpath([folder, real]) != folder:
            return None
    except (OSError, ValueError):
        return None
    # folder 已是 realpath、clean 不含 `.`/`..`，因此拼接路径已是规范形式；
    # realpath 必须严格相等，否则说明中间某段是软链（会穿透到文件夹外的隐藏目录）。
    if real != path:
        return None
    if os.path.islink(path) or not os.path.isfile(real):
        return None
    # 保留命名空间（数据/配置/插件目录）即使发布祖先文件夹也不可读取。
    if _is_protected(st, real):
        return None
    return real


def _hosting_scan(dir_path, protected_paths=()):
    """文件夹公开列表：递归平铺、跳过隐藏/软链/`.trash`/`.peek`；有上限。

    `protected_paths`（realpath 列表）是服务自身数据/配置/插件目录；位于其下的
    文件不进列表，命中的目录也直接从 `dirs[:]` 剔除、不再下降。
    """
    protected = [p for p in (protected_paths or ()) if p]
    items = []
    truncated = False
    for root, dirs, files in os.walk(dir_path, followlinks=False):
        rel_root = os.path.relpath(root, dir_path)
        depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".") and d not in (".trash", ".peek")
            and not os.path.islink(os.path.join(root, d))
            and not _hosting_under_protected(os.path.join(root, d), protected))
        if depth >= _HOSTING_MAX_DEPTH:
            dirs[:] = []
        for name in sorted(files):
            if name.startswith(".") or name in (".trash", ".peek"):
                continue
            path = os.path.join(root, name)
            if _hosting_under_protected(path, protected):
                continue
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                size = os.path.getsize(path)
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            rel = os.path.relpath(path, dir_path).replace(os.sep, "/")
            items.append((rel, path, int(size), float(mtime)))
            if len(items) >= _HOSTING_MAX_FILES:
                truncated = True
                break
        if truncated:
            break
    return items, truncated


def _hosting_display_name(st, path, fallback=""):
    if fallback:
        return fallback
    name = (st.get("names") or {}).get(path)
    if name:
        return name
    return os.path.basename(path) or path


def _hosting_lookup(data_dir, token):
    if not data_dir or not token or len(token) > 128:
        return None
    if not re.match(r"^[A-Za-z0-9_-]{16,128}$", token):
        return None
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT id,token,kind,root_hash,rel,name,size,created_at,traffic,cap"
                " FROM hosting WHERE token=?", (token,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _hosting_ensure(data_dir, kind, root_hash, rel, name, size, cap):
    """按 (root_hash, rel, kind) 复用或新建 token；返回 (token, reused)。

    复用项同时刷新 size/name/cap（源内容/挡位变化后视图仍准确）；traffic 保留。
    """
    with _HOSTING_LOCK:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute(
                "SELECT token FROM hosting WHERE root_hash=? AND rel=? AND kind=?",
                (root_hash, rel, kind)).fetchone()
            if row:
                conn.execute(
                    "UPDATE hosting SET name=?,size=?,cap=? WHERE token=?",
                    (str(name)[:200], int(size), int(cap), row["token"]))
                conn.commit()
                return row["token"], True
            for _attempt in range(5):
                token = secrets.token_urlsafe(18)
                try:
                    conn.execute(
                        "INSERT INTO hosting(token,kind,root_hash,rel,name,size,"
                        " created_at,traffic,cap) VALUES(?,?,?,?,?,?,?,0,?)",
                        (token, kind, root_hash, rel, str(name)[:200], int(size),
                         time.time(), int(cap)))
                    conn.commit()
                    return token, False
                except sqlite3.IntegrityError:
                    conn.rollback()
                    row = conn.execute(
                        "SELECT token FROM hosting WHERE root_hash=? AND rel=? AND kind=?",
                        (root_hash, rel, kind)).fetchone()
                    if row:
                        return row["token"], True
            raise _HostingError(500, "无法生成 hosting token")
        finally:
            conn.close()


def _hosting_wanted(st, kind, path, cap_mode):
    """单个文件/目录 → hosting 记录参数；Web key 与 CLI 路径共用同一套校验。"""
    roots_real = st.get("roots_real") or []
    try:
        real = os.path.realpath(path)
    except OSError:
        raise _HostingError(404, "文件或目录不存在")
    # 服务自身数据/配置/插件目录是保留命名空间，不能发布；
    # 祖先目录可以发布，但其下的受保护项会在列表/扫描时被过滤。
    if _is_protected(st, real):
        raise _HostingError(403, "服务自身目录不能发布")
    if kind == "file":
        if os.path.islink(path) or not os.path.isfile(real):
            raise _HostingError(404, "文件不存在或已移出允许根")
        root, rel, _alias = _raw_parts(roots_real, real)
        if not root or not _within_roots(real, [root]):
            raise _HostingError(404, "文件不在允许根内")
        clean = _hosting_clean_rel(rel)
        if clean is None:
            raise _HostingError(403, "隐藏文件不能发布")
        size = os.path.getsize(real)
        return ("file", _share_root_hash(root), clean,
                _hosting_display_name(st, real), size,
                _hosting_cap_for(size, cap_mode))
    if kind == "dir":
        if os.path.islink(path) or not os.path.isdir(real):
            raise _HostingError(404, "目录不存在或已移出允许根")
        root, rel, _alias = _raw_parts(roots_real, real)
        if not root or not _within_roots(real, [root]):
            raise _HostingError(404, "目录不在允许根内")
        clean = _hosting_clean_rel(rel, allow_empty=True)
        if clean is None:
            raise _HostingError(403, "隐藏目录不能发布")
        name = _display_path(st, real) or os.path.basename(real) or "root"
        # 目录大小扫描同样过滤保留命名空间（祖先目录发布时不能把它算进列表）。
        items, _truncated = _hosting_scan(
            real, protected_paths=st.get("protected_paths") or ())
        size = sum(int(it[2]) for it in items)
        return ("dir", _share_root_hash(root), clean, name, size,
                _hosting_cap_for(size, cap_mode))
    raise _HostingError(400, "参数类型无效")


def _hosting_publish_paths(st, entries):
    """按 (kind, path) 发布；Web（key/dir_id）与 CLI（路径）共用这一层。"""
    data_dir = st.get("data_dir") or ""
    if not data_dir:
        raise _HostingError(500, "数据目录未就绪")
    cap_mode = _hosting_cap_mode(data_dir)
    wanted = [_hosting_wanted(st, kind, path, cap_mode) for kind, path in entries]
    if not wanted:
        raise _HostingError(400, "请选择要发布的文件或文件夹")
    if len(wanted) > _HOSTING_MAX_ITEMS:
        raise _HostingError(413, "一次最多发布 %d 项" % _HOSTING_MAX_ITEMS)
    out, seen = [], set()
    for kind, root_hash, rel, name, size, cap in wanted:
        ident = (kind, root_hash, rel)
        if ident in seen:
            continue
        seen.add(ident)
        token, reused = _hosting_ensure(data_dir, kind, root_hash, rel, name, size, cap)
        out.append({"token": token, "kind": kind, "name": name, "reused": reused})
    return out


def _hosting_publish(st, files, dirs):
    """把页面 key / dir_id 解析成路径，再交给 `_hosting_publish_paths`。"""
    entries = []
    for key in (files or []):
        if not isinstance(key, str):
            raise _HostingError(400, "文件参数无效")
        path = (st.get("files") or {}).get(key)
        if not path:
            raise _HostingError(404, "文件不存在或已移出允许根")
        entries.append(("file", path))
    for did in (dirs or []):
        if not isinstance(did, str):
            raise _HostingError(400, "目录参数无效")
        path = (st.get("dir_paths") or {}).get(did)
        if not path:
            raise _HostingError(404, "目录不存在或已移出允许根")
        entries.append(("dir", path))
    return _hosting_publish_paths(st, entries)


def _hosting_reserve(data_dir, token, nbytes):
    """原子预留流量额度；返回是否成功。

    UPDATE 的 WHERE 同时判断 cap，避免两个并发请求都用旧 traffic 快照越过 cap。
    """
    n = int(nbytes or 0)
    if not data_dir or not token or n <= 0:
        return True
    try:
        conn = _auth_connect(data_dir)
        try:
            cur = conn.execute(
                "UPDATE hosting SET traffic=traffic+? WHERE token=? "
                "AND (cap=0 OR traffic+?<=cap)", (n, token, n))
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _hosting_settle(data_dir, token, delta):
    """按实际发出字节修正预留（负数退款）；不把 traffic 减到 0 以下。"""
    d = int(delta or 0)
    if not data_dir or not token or d == 0:
        return
    try:
        conn = _auth_connect(data_dir)
        try:
            conn.execute("UPDATE hosting SET traffic=MAX(0, traffic+?) WHERE token=?",
                         (d, token))
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        pass


def _hosting_count(data_dir):
    try:
        conn = _auth_connect(data_dir)
        try:
            return int(conn.execute("SELECT COUNT(*) FROM hosting").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def _hosting_list(st):
    """管理视图条目：每项附 status（active/missing/cap hit）、cap 与 source。"""
    data_dir = st.get("data_dir") or ""
    try:
        conn = _auth_connect(data_dir)
        try:
            rows = [dict(row) for row in conn.execute(
                "SELECT id,token,kind,root_hash,rel,name,size,created_at,traffic,cap"
                " FROM hosting ORDER BY created_at DESC, id DESC")]
        finally:
            conn.close()
    except sqlite3.Error:
        raise _HostingError(500, "读取 hosting 失败")
    cap_mode = _hosting_cap_mode(data_dir)
    items, total = [], 0
    for row in rows:
        path = _hosting_resolve(st, row)
        if path is None:
            status = "missing"
        elif int(row.get("cap") or 0) > 0 and int(row.get("traffic") or 0) >= int(row["cap"]):
            status = "cap hit"
        else:
            status = "active"
        source = ""
        if path:
            source = _display_path(st, path) or os.path.basename(path)
        traffic = int(row.get("traffic") or 0)
        total += traffic
        ext = os.path.splitext(path or row["name"])[1].lower()
        items.append({
            "id": int(row["id"]), "token": row["token"], "kind": row["kind"],
            "name": row["name"], "size": int(row.get("size") or 0),
            "created_at": float(row.get("created_at") or 0),
            "traffic": traffic, "cap": int(row.get("cap") or 0),
            "status": status, "source": source,
            "type": "folder" if row["kind"] == "dir" else _index_type(ext, path),
        })
    return {"items": items, "count": len(items), "cap": cap_mode, "total": total}


def _hosting_ids(raw):
    out = []
    for item in (raw or []):
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in out:
            out.append(value)
    return out


def _hosting_delete(data_dir, ids):
    ids = _hosting_ids(ids)
    if not ids:
        return 0
    try:
        conn = _auth_connect(data_dir)
        try:
            marks = ",".join("?" for _ in ids)
            cur = conn.execute("DELETE FROM hosting WHERE id IN (%s)" % marks, ids)
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()
    except sqlite3.Error:
        raise _HostingError(500, "删除 hosting 记录失败")


def _hosting_rotate(data_dir, entry_id):
    try:
        ident = int(entry_id)
    except (TypeError, ValueError):
        raise _HostingError(400, "条目 id 无效")
    try:
        conn = _auth_connect(data_dir)
        try:
            row = conn.execute("SELECT token FROM hosting WHERE id=?", (ident,)).fetchone()
            if not row:
                raise _HostingError(404, "条目不存在")
            for _attempt in range(5):
                token = secrets.token_urlsafe(18)
                try:
                    conn.execute("UPDATE hosting SET token=? WHERE id=?", (token, ident))
                    conn.commit()
                    return token
                except sqlite3.IntegrityError:
                    conn.rollback()
            raise _HostingError(500, "生成新 token 失败")
        finally:
            conn.close()
    except sqlite3.Error:
        raise _HostingError(500, "轮换 token 失败")


def _hosting_reset(data_dir, ids):
    ids = _hosting_ids(ids)
    if not ids:
        return 0
    try:
        conn = _auth_connect(data_dir)
        try:
            marks = ",".join("?" for _ in ids)
            cur = conn.execute(
                "UPDATE hosting SET traffic=0 WHERE id IN (%s)" % marks, ids)
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()
    except sqlite3.Error:
        raise _HostingError(500, "重置流量失败")


def _hosting_set_cap(data_dir, mode):
    if mode not in _HOSTING_CAP_CHOICES:
        raise _HostingError(400, "cap 只能是 off/8G/16G")
    # 与 accent/filter_sets/retention 共用 settings.lock，避免读改写互相覆盖。
    with _STATE_LOCK, _settings_write_lock(data_dir):
        settings = _load_settings(data_dir)
        settings["hosting_cap"] = int(mode)
        if not _save_settings(data_dir, settings):
            raise _HostingError(500, "失败：设置未保存")
    if not _hosting_cap_update(data_dir, mode):
        raise _HostingError(500, "更新 cap 失败")
    return int(mode)


def _hosting_origin(handler, st):
    base = str((st or {}).get("hosting_public_base") or "").strip().rstrip("/")
    if base:
        return base
    return _share_qr_origin(handler, st).rstrip("/")


def _hosting_is_local(base):
    try:
        host = _urlsplit(base).hostname or ""
    except ValueError:
        return False
    if host in ("localhost", "::1"):
        return True
    try:
        return _is_loopback_ip(host)
    except ValueError:
        return False
