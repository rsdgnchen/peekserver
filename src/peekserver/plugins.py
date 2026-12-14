# plugins.py — app 插件：清单加载/path token/CSP/401 页/服务端存储/blob
# static 插件无进程/端口；OS 托管 /apps/<id>/<launch-token>/。HTTP 路由在
# routes_plugins.py，iframe 握手在 templates/shell.html。依赖 auth（nonce）、settings
# （accent）与 core（目录/配额）。

try:
    from .auth import _auth_const_eq, _csp_nonce
    from .config import (
        _PEEK_VERSION,
    )
    from .settings import _ACCENT_DEFAULT
    from .template import _LOGIN_TEMPLATE
except ImportError:
    pass  # 合并模式：auth/settings 先拼接，名字已在全局空间

import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
from urllib.parse import urlsplit as _urlsplit

# 每个插件一个 SQLite；值以 UTF-8 JSON BLOB 存储；bridge 只经由主壳同源 API 访问。
_PLUGIN_STORAGE_ENTRY_MAX = 16 * 1024 * 1024
_PLUGIN_STORAGE_REQUEST_MAX = 24 * 1024 * 1024
_PLUGIN_STORAGE_BATCH_MAX = 1000
# getAll 无分页，整店数据一次 JSON 化会把服务端内存顶爆；先设单次响应硬顶。
# 完整分页（limit/cursor + bridge + chat-demo 补丁）归后续批次。
_PLUGIN_GETALL_MAX = 32 * 1024 * 1024
_PLUGIN_GETALL_PAGE_MAX = 8 * 1024 * 1024
_PLUGIN_GETALL_PAGE_ROWS = 200
_PLUGIN_INLINE_MAX = 4 * 1024 * 1024
_PLUGIN_STORE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PLUGIN_KEY_MAX = 512
_PLUGIN_BLOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_PLUGIN_BLOB_DIRNAME = "blobs"
_PLUGIN_BLOB_GC_AGE = 600
#  / GC 节流。0 blob / 全部仍在宽限期的快速路径每次都走（只读 COUNT/探针，
# 不解析 kv）；只有"确实要全表扫引用"的昂贵路径才占 60s 窗口，且仅当库文件已大到
# 解析代价显著时才生效——小库全表解析是亚毫秒级，节流只会无谓推迟回收时序。
_PLUGIN_BLOB_GC_MIN_INTERVAL = 60.0
_PLUGIN_BLOB_GC_THROTTLE_DB_BYTES = 2 * 1024 * 1024
_PLUGIN_BLOB_GC_LAST = {}
_PLUGIN_BLOB_GC_LOCK = threading.Lock()
_PLUGIN_BLOB_TYPE_RE = re.compile(
    r"^[A-Za-z0-9!#$&^_.+-]{1,64}/[A-Za-z0-9!#$&^_.+-]{1,64}$")
# A2.1b 分片/续传。会话元数据落 storage.sqlite3，块落 data/uploads/；未完成的
# 会话按 size 预留配额，避免多个大上传在 complete 时才发现超限。
_PLUGIN_UPLOAD_DIRNAME = "uploads"
_PLUGIN_UPLOAD_CHUNK = 8 * 1024 * 1024
_PLUGIN_UPLOAD_CHUNK_MAX = 64 * 1024 * 1024
_PLUGIN_UPLOAD_MAX_AGE = 24 * 3600
_PLUGIN_UPLOAD_ACTIVE_MAX = 2
_PLUGIN_UPLOAD_LOCK = threading.Lock()
_PLUGIN_UPLOAD_RANGE_RE = re.compile(r"^bytes (\d+)-(\d+)/(\d+)$")


class _PluginStorageError(Exception):
    """插件存储的可预期错误（4xx/5xx + 稳定 code）。"""

    def __init__(self, status, message, code=None):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
        self.code = code


def _plugin_storage_text(value, name, maxlen, pattern=None):
    if (not isinstance(value, str) or not value or len(value) > maxlen
            or "\x00" in value):
        raise _PluginStorageError(400, "%s 无效" % name, "bad_request")
    if pattern is not None and not pattern.match(value):
        raise _PluginStorageError(400, "%s 无效" % name, "bad_request")
    return value


def _plugin_storage_open(plugin):
    """打开（必要时创建）插件存储库；目录 0700、DB 0600。"""
    data_path = str(plugin.get("data_path") or "")
    if not data_path:
        raise _PluginStorageError(500, "插件数据目录未就绪")
    try:
        real = os.path.realpath(data_path)
    except OSError:
        raise _PluginStorageError(500, "插件数据目录不可用")
    if os.path.islink(data_path) or real != data_path:
        raise _PluginStorageError(500, "插件数据目录不可用")
    try:
        os.makedirs(data_path, mode=0o700, exist_ok=True)
        os.chmod(data_path, 0o700)
    except OSError:
        raise _PluginStorageError(500, "插件数据目录不可写")
    db = os.path.join(data_path, "storage.sqlite3")
    if os.path.lexists(db) and os.path.islink(db):
        raise _PluginStorageError(500, "插件存储文件不可用")
    try:
        conn = sqlite3.connect(db, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS kv("
            " store TEXT NOT NULL, key TEXT NOT NULL, value BLOB NOT NULL,"
            " updated_at REAL NOT NULL, PRIMARY KEY(store,key))")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS blobs("
            " id TEXT PRIMARY KEY, size INTEGER NOT NULL, type TEXT NOT NULL,"
            " created_at REAL NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS blob_uploads("
            " id TEXT PRIMARY KEY, size INTEGER NOT NULL, type TEXT NOT NULL,"
            " received INTEGER NOT NULL, created_at REAL NOT NULL)")
        conn.commit()
        try:
            os.chmod(db, 0o600)
        except OSError:
            pass
        return conn
    except sqlite3.Error:
        raise _PluginStorageError(500, "插件存储不可用")


def _plugin_storage_used(conn):
    row = conn.execute(
        "SELECT (SELECT COALESCE(SUM(LENGTH(CAST(key AS BLOB))+LENGTH(value)), 0)"
        " FROM kv) + (SELECT COALESCE(SUM(size), 0) FROM blobs) AS n").fetchone()
    return int(row["n"] if row else 0)


def _plugin_data_subdir(plugin, name, label):
    """插件 data/ 下的私有子目录：拒绝软链/根外，0700。"""
    data_path = str(plugin.get("data_path") or "")
    if not data_path:
        raise _PluginStorageError(500, "插件数据目录未就绪")
    path = os.path.join(data_path, name)
    real = os.path.realpath(path)
    if os.path.islink(path) or real != path:
        raise _PluginStorageError(500, "插件 %s 目录不可用" % label)
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
    except OSError:
        raise _PluginStorageError(500, "插件 %s 目录不可写" % label)
    return path


def _plugin_blob_dir(plugin):
    return _plugin_data_subdir(plugin, _PLUGIN_BLOB_DIRNAME, "blob")


def _plugin_upload_dir(plugin):
    return _plugin_data_subdir(plugin, _PLUGIN_UPLOAD_DIRNAME, "上传")


def _plugin_upload_reserved(conn):
    """未完成分片会话预留的字节数；与已提交数据一起占配额。"""
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(size), 0) AS n FROM blob_uploads").fetchone()
    except sqlite3.Error:
        return 0
    return int(row["n"] if row else 0)


def _plugin_blob_type(raw):
    text = str(raw or "").split(";", 1)[0].strip().lower()
    return text if _PLUGIN_BLOB_TYPE_RE.match(text) else "application/octet-stream"


def _plugin_blob_refs(conn):
    """当前 kv 里所有 blob 引用 id。

    读失败时向上抛 `sqlite3.Error`，由 GC 回滚——绝不把"读不到"当成空引用集，
    否则一次读错误会误删全部 blob。
    """
    refs = set()
    rows = conn.execute("SELECT value FROM kv").fetchall()
    for row in rows:
        try:
            value = json.loads(bytes(row["value"]).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                ref = item.get("__peek_blob_ref__")
                if isinstance(ref, dict):
                    bid = ref.get("id")
                    if isinstance(bid, str):
                        refs.add(bid)
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
    return refs


def _plugin_blob_gc_heavy(plugin):
    """库文件是否已大到值得节流（解析代价与 kv 体积成正比）。"""
    data_path = str(plugin.get("data_path") or "")
    if not data_path:
        return False
    try:
        return os.path.getsize(os.path.join(
            data_path, "storage.sqlite3")) >= _PLUGIN_BLOB_GC_THROTTLE_DB_BYTES
    except OSError:
        return False


def _plugin_blob_gc_due(plugin):
    """为一次昂贵 GC 占节流窗口；返回 False 表示本次跳过。

    key 用插件 `data_path`（跨请求稳定，`id` 兜底）；窗口按插件独立。
    `_PLUGIN_BLOB_GC_MIN_INTERVAL <= 0` 关闭节流（排障/测试用）。
    """
    if _PLUGIN_BLOB_GC_MIN_INTERVAL <= 0:
        return True
    key = str(plugin.get("data_path") or plugin.get("id") or "")
    if not key:
        return True
    heavy = _plugin_blob_gc_heavy(plugin)
    now = time.monotonic()
    with _PLUGIN_BLOB_GC_LOCK:
        last = _PLUGIN_BLOB_GC_LAST.get(key)
        if (heavy and last is not None
                and now - last < _PLUGIN_BLOB_GC_MIN_INTERVAL):
            return False
        _PLUGIN_BLOB_GC_LAST[key] = now
    return True


def _plugin_blob_gc(conn, plugin):
    """删掉不再被 kv 引用且超过宽限期的 blob；失败静默（下次再清）。

     /  的三层收口：
    1. 0 blob 快路径：只读 `COUNT(*) FROM blobs` 就返回，不读 kv；再探一行"已过宽限期"
       的 blob，没有就直接返回。避免每次 storage 写都全表 `SELECT value` + `json.loads`。
    2. 昂贵路径按插件节流（60s，仅大库生效），最坏多留 60s 再回收，远小于宽限期。
    3. 引用快照与删除同处 `BEGIN IMMEDIATE` 事务：`BEGIN` 先拿写锁，再读 refs——
       任何先提交的 kv 写都会被看见，"快照之后、删除之前"不会删掉活引用。事务内先
       unlink 再删行；unlink 失败（ENOENT 之外）保留该行下次再清，不留无行可追的孤儿文件。
    """
    try:
        blob_dir = _plugin_blob_dir(plugin)
    except _PluginStorageError:
        return
    try:
        row = conn.execute("SELECT COUNT(*) AS n FROM blobs").fetchone()
        if not row or int(row["n"]) <= 0:
            return
        row = conn.execute(
            "SELECT 1 FROM blobs WHERE created_at < ? LIMIT 1",
            (time.time() - _PLUGIN_BLOB_GC_AGE,)).fetchone()
        if row is None:
            return
    except (sqlite3.Error, TypeError, ValueError):
        return
    if not _plugin_blob_gc_due(plugin):
        return
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            refs = _plugin_blob_refs(conn)
            now = time.time()
            rows = conn.execute("SELECT id,created_at FROM blobs").fetchall()
            for row in rows:
                bid = str(row["id"])
                if (bid in refs
                        or now - float(row["created_at"]) < _PLUGIN_BLOB_GC_AGE):
                    continue
                path = os.path.join(blob_dir, bid)
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass  # 文件已不在：直接删行（与旧行为一致，且不阻塞回收）
                except OSError:
                    continue  # 文件删不掉：保留行，下次 GC 再试（不产生孤儿文件）
                conn.execute("DELETE FROM blobs WHERE id=?", (bid,))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    except (sqlite3.Error, OSError, TypeError, ValueError):
        pass


def _plugin_upload_sweep(plugins, max_age=None):
    """清理超龄的未完成会话与孤儿 .part；失败静默（下次再清）。"""
    age = _PLUGIN_UPLOAD_MAX_AGE if max_age is None else int(max_age)
    now = time.time()
    for plugin in plugins or []:
        if not plugin.get("available"):
            continue
        data_path = str(plugin.get("data_path") or "")
        # 没写过存储的插件不因启动清理而凭空建库。
        if not data_path or not os.path.isfile(
                os.path.join(data_path, "storage.sqlite3")):
            continue
        conn = None
        try:
            conn = _plugin_storage_open(plugin)
            rows = conn.execute(
                "SELECT id,created_at FROM blob_uploads").fetchall()
            stale = [str(row["id"]) for row in rows
                     if now - float(row["created_at"]) >= age]
            if stale:
                with _PLUGIN_UPLOAD_LOCK:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for uid in stale:
                            conn.execute(
                                "DELETE FROM blob_uploads WHERE id=?", (uid,))
                        conn.commit()
                    except BaseException:
                        conn.rollback()
                        raise
                for uid in stale:
                    try:
                        path = os.path.join(_plugin_upload_dir(plugin),
                                            uid + ".part")
                        if not os.path.islink(path):
                            os.unlink(path)
                    except (OSError, _PluginStorageError):
                        pass
            known = set(str(row["id"]) for row in conn.execute(
                "SELECT id FROM blob_uploads"))
            try:
                upload_dir = _plugin_upload_dir(plugin)
            except _PluginStorageError:
                continue
            for name in os.listdir(upload_dir):
                if not name.endswith(".part"):
                    continue
                uid = name[:-5]
                if uid in known or not _PLUGIN_BLOB_ID_RE.match(uid):
                    continue
                path = os.path.join(upload_dir, name)
                try:
                    if os.path.islink(path) or not os.path.isfile(path):
                        continue
                    if now - os.path.getmtime(path) < age:
                        continue
                    os.unlink(path)
                except OSError:
                    pass
        except (sqlite3.Error, OSError, ValueError):
            pass
        finally:
            if conn is not None:
                conn.close()


def _plugin_upload_sweeper(plugins, stop):
    while not stop.is_set():
        try:
            _plugin_upload_sweep(plugins)
        except Exception:
            pass
        if stop.wait(3600):
            break


def _plugin_storage_apply(conn, ops, quota, entry_max):
    """在单事务内执行 put/delete/clear；任何超限整体回滚。"""
    if not isinstance(ops, list) or not ops:
        raise _PluginStorageError(400, "ops 必须是非空数组", "bad_request")
    if len(ops) > _PLUGIN_STORAGE_BATCH_MAX:
        raise _PluginStorageError(413, "batch 条目过多", "batch_too_large")
    conn.execute("BEGIN IMMEDIATE")
    # 先取写锁再读 used，避免并发写用旧快照越过配额。
    # 未完成的分片会话按 size 预留，普通写入不能吃掉预留空间。
    used = _plugin_storage_used(conn) + _plugin_upload_reserved(conn)
    try:
        for op in ops:
            if not isinstance(op, dict):
                raise _PluginStorageError(400, "op 必须是对象", "bad_request")
            name = op.get("op")
            store = _plugin_storage_text(op.get("store"), "store", 64,
                                         _PLUGIN_STORE_RE)
            if name == "put":
                key = _plugin_storage_text(op.get("key"), "key", _PLUGIN_KEY_MAX)
                raw = json.dumps(op.get("value"), ensure_ascii=False,
                                 separators=(",", ":")).encode("utf-8")
                if len(raw) > entry_max:
                    raise _PluginStorageError(413, "单条数据过大", "too_large")
                row = conn.execute(
                    "SELECT LENGTH(CAST(key AS BLOB))+LENGTH(value) AS n FROM kv WHERE store=? AND key=?",
                    (store, key)).fetchone()
                old = int(row["n"]) if row else 0
                new_len = len(key.encode("utf-8")) + len(raw)
                delta = new_len - old
                if delta > 0 and used + delta > quota:
                    raise _PluginStorageError(413, "插件存储配额已满", "quota")
                conn.execute(
                    "INSERT OR REPLACE INTO kv(store,key,value,updated_at)"
                    " VALUES(?,?,?,?)", (store, key, raw, time.time()))
                used += delta
            elif name == "delete":
                key = _plugin_storage_text(op.get("key"), "key", _PLUGIN_KEY_MAX)
                row = conn.execute(
                    "SELECT LENGTH(CAST(key AS BLOB))+LENGTH(value) AS n FROM kv WHERE store=? AND key=?",
                    (store, key)).fetchone()
                if row:
                    conn.execute("DELETE FROM kv WHERE store=? AND key=?",
                                 (store, key))
                    used -= int(row["n"])
            elif name == "clear":
                row = conn.execute(
                    "SELECT COALESCE(SUM(LENGTH(CAST(key AS BLOB))+LENGTH(value)), 0) AS n "
                    "FROM kv WHERE store=?", (store,)).fetchone()
                conn.execute("DELETE FROM kv WHERE store=?", (store,))
                used -= int(row["n"] if row else 0)
            else:
                raise _PluginStorageError(400, "未知 op", "bad_request")
        conn.commit()
        return len(ops)
    except BaseException:
        conn.rollback()
        raise


_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_PLUGIN_GROUPS = ("plugins", "system")
_PLUGIN_API = 1
_PLUGIN_CAPS = {"storage", "net"}


def _plugin_text(value, limit=80):
    """插件清单里的纯文本字段：去空白、限长、拒绝控制字符。"""
    text = str(value or "").strip()
    if not text or len(text) > limit:
        return ""
    if any(ord(ch) < 32 for ch in text):
        return ""
    return text


def _plugin_origin(url):
    """绝对 http(s) URL → origin；网络白名单/CSP 用。"""
    raw = str(url or "").strip()
    if not raw or len(raw) > 2048:
        return ""
    try:
        parts = _urlsplit(raw)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    if parts.username or parts.password:
        return ""
    if any(ch in parts.netloc for ch in " \t\r\n;\"'<>"):
        return ""
    return "%s://%s" % (parts.scheme, parts.netloc)


def _plugin_rel(value, default):
    """清单里的相对路径：拒绝 .. / NUL；空值回退 default。"""
    raw = str(value or "").replace("\\", "/").strip()
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." or "\x00" in p for p in parts):
        return None
    return "/".join(parts) if parts else default


def _plugin_network(data):
    raw = data.get("network")
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        origin = _plugin_origin(item)
        if not origin:
            return None
        if origin not in out:
            out.append(origin)
    return out


def _ensure_plugins_dir(path):
    """创建/收紧插件根目录 0700；不可用则显式失败。"""
    try:
        os.makedirs(path, exist_ok=True)
        if not os.path.isdir(path):
            raise OSError("not a directory")
        os.chmod(path, 0o700)
    except OSError as exc:
        raise ValueError("插件目录不可用: %s（%s）" % (path, exc))


def _load_plugins(plugins_dir):
    """扫描插件根目录下的 `<id>/plugin.json`（Standard v1）。

    v1 只实现 `type=static` + `origin=port`；service/subdomain 明确告警跳过。
    非法清单只打印警告并跳过，不影响文件管理器；id 必须与目录名一致。
    """
    if not plugins_dir:
        return []
    base = os.path.realpath(str(plugins_dir))
    if not os.path.isdir(base):
        return []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for name in names:
        if not _PLUGIN_ID_RE.match(name):
            continue
        folder = os.path.join(base, name)
        manifest = os.path.join(folder, "plugin.json")
        if os.path.islink(folder) or not os.path.isdir(folder):
            continue
        if os.path.islink(manifest) or not os.path.isfile(manifest):
            continue
        try:
            with open(manifest, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            print("[plugins] 跳过 %s：清单不是合法 JSON" % name,
                  file=sys.stderr, flush=True)
            continue
        if not isinstance(data, dict):
            print("[plugins] 跳过 %s：清单必须是对象" % name,
                  file=sys.stderr, flush=True)
            continue
        if data.get("url"):
            print("[plugins] 跳过 %s：v0.1 url 清单已废弃，请迁移到 Standard v1"
                  % name, file=sys.stderr, flush=True)
            continue
        api = data.get("api")
        if isinstance(api, bool) or not isinstance(api, int) or api != _PLUGIN_API:
            print("[plugins] 跳过 %s：api != %d" % (name, _PLUGIN_API),
                  file=sys.stderr, flush=True)
            continue
        if str(data.get("id") or "") != name:
            print("[plugins] 跳过 %s：id 与目录名不一致" % name,
                  file=sys.stderr, flush=True)
            continue
        title = _plugin_text(data.get("title"), 40)
        if not title:
            print("[plugins] 跳过 %s：title 非法" % name,
                  file=sys.stderr, flush=True)
            continue
        ptype = str(data.get("type") or "static")
        if ptype not in ("static", "service"):
            print("[plugins] 跳过 %s：type=%r" % (name, ptype),
                  file=sys.stderr, flush=True)
            continue
        if ptype == "service":
            print("[plugins] 跳过 %s：service 插件 v1 尚未实现" % name,
                  file=sys.stderr, flush=True)
            continue
        origin_kind = str(data.get("origin") or "path")
        if origin_kind == "subdomain":
            print("[plugins] 跳过 %s：subdomain origin 尚未实现" % name,
                  file=sys.stderr, flush=True)
            continue
        if origin_kind != "path":
            print("[plugins] 跳过 %s：origin=%r（port 已退役，请用 path）"
                  % (name, origin_kind), file=sys.stderr, flush=True)
            continue
        entry = _plugin_rel(data.get("entry") or "index.html", "index.html")
        assets_rel = _plugin_rel(data.get("assets") or "assets", "assets")
        data_rel = _plugin_rel(data.get("data") or "data", "data")
        if not entry or not assets_rel or not data_rel:
            print("[plugins] 跳过 %s：entry/assets/data 路径非法" % name,
                  file=sys.stderr, flush=True)
            continue
        group = str(data.get("group") or "plugins")
        if group not in _PLUGIN_GROUPS:
            print("[plugins] 跳过 %s：group=%r" % (name, group),
                  file=sys.stderr, flush=True)
            continue
        try:
            order = int(data.get("order", 100))
        except (TypeError, ValueError):
            order = 100
        if isinstance(data.get("order"), bool):
            order = 100
        caps = data.get("capabilities") or []
        if not isinstance(caps, list):
            print("[plugins] 跳过 %s：capabilities 必须是数组" % name,
                  file=sys.stderr, flush=True)
            continue
        caps = [str(c) for c in caps]
        if any(c not in _PLUGIN_CAPS for c in caps):
            print("[plugins] 跳过 %s：未知 capability" % name,
                  file=sys.stderr, flush=True)
            continue
        network = _plugin_network(data)
        if network is None:
            print("[plugins] 跳过 %s：network 只能是 http(s) origin 数组" % name,
                  file=sys.stderr, flush=True)
            continue
        assets_path = os.path.realpath(os.path.join(folder, *assets_rel.split("/")))
        data_path = os.path.realpath(os.path.join(folder, *data_rel.split("/")))
        try:
            if os.path.commonpath([folder, assets_path]) != os.path.realpath(folder):
                raise ValueError("assets 逃出插件目录")
            if os.path.commonpath([folder, data_path]) != os.path.realpath(folder):
                raise ValueError("data 逃出插件目录")
        except ValueError:
            print("[plugins] 跳过 %s：assets/data 逃出插件目录" % name,
                  file=sys.stderr, flush=True)
            continue
        if os.path.islink(assets_path) or not os.path.isdir(assets_path):
            print("[plugins] 跳过 %s：assets 目录不存在" % name,
                  file=sys.stderr, flush=True)
            continue
        # data 与 assets 不能重叠，否则 storage.sqlite3 会经 /apps 变成可下载资产。
        if (data_path == assets_path
                or data_path.startswith(assets_path + os.sep)
                or assets_path.startswith(data_path + os.sep)):
            print("[plugins] 跳过 %s：data 与 assets 不能重叠" % name,
                  file=sys.stderr, flush=True)
            continue
        entry_path = os.path.join(assets_path, *entry.split("/"))
        if os.path.islink(entry_path) or not os.path.isfile(entry_path):
            print("[plugins] 跳过 %s：entry 文件不存在" % name,
                  file=sys.stderr, flush=True)
            continue
        out.append({
            "id": name,
            "title": title,
            "version": _plugin_text(data.get("version")),
            "type": ptype,
            "group": group,
            "order": order,
            "origin_kind": "path",
            "entry": entry,
            "data": data_rel,
            "assets_path": assets_path,
            "data_path": data_path,
            "capabilities": caps,
            "network": network,
            "min_peek": _plugin_text(data.get("min_peek")),
            "license": _plugin_text(data.get("license")),
            "available": False,
        })
    out.sort(key=lambda p: (0 if p["group"] == "plugins" else 1,
                            p["order"], p["title"].lower(), p["id"]))
    return out


def _resolve_plugins(plugins, secret=None):
    """static 插件由主站 `/apps/<id>/<launch-token>/` 托管。"""
    out = []
    for p in plugins or []:
        if not p.get("available"):
            continue
        token = _plugin_path_token(secret, p["id"])
        try:
            expires = int(token.split(".", 1)[0]) if token else 0
        except ValueError:
            expires = 0
        out.append({
            "id": p["id"],
            "title": p["title"],
            "version": p.get("version") or "",
            "type": p.get("type") or "static",
            "group": p.get("group") or "plugins",
            "order": p.get("order") or 100,
            "capabilities": list(p.get("capabilities") or []),
            "url": "/apps/%s/%s/" % (p["id"], token),
            "expires": expires,
            "origin": "",
            "origin_kind": "path",
        })
    return out


_PLUGIN_PATH_TTL = 3600


def _plugin_path_token(secret, plugin_id):
    """为同源 path 插件签发短 TTL launch token；assets 靠它而不靠 cookie。"""
    if not secret:
        return ""
    exp = int(time.time()) + _PLUGIN_PATH_TTL
    msg = ("plugin-path\0%s\0%d" % (plugin_id, exp)).encode("utf-8")
    sig = hmac.new(secret, msg, hashlib.sha256).hexdigest()
    return "%d.%s" % (exp, sig)


def _plugin_path_verify(secret, plugin_id, token):
    if not secret or not token:
        return False
    try:
        exp_s, sig_s = token.split(".", 1)
        exp = int(exp_s)
    except (TypeError, ValueError):
        return False
    if exp < int(time.time()):
        return False
    msg = ("plugin-path\0%s\0%d" % (plugin_id, exp)).encode("utf-8")
    expected = hmac.new(secret, msg, hashlib.sha256).hexdigest()
    # sig_s 来自 URL（可能非 ASCII），按字节比较，非 ASCII/非法输入只回 False。
    return _auth_const_eq(expected, sig_s)


def _plugin_401_page(accent=None):
    """401 复用登录终端壳（static），返回 (body, nonce)。"""
    nonce = _csp_nonce()
    page = (_LOGIN_TEMPLATE
            .replace("__ACCENT__", accent or _ACCENT_DEFAULT)
            .replace("__MODE__", "login")
            .replace("__FORM_ACTION__", "#")
            .replace("__FORM_CLASS__", " static")
            .replace("__VERSION__", _PEEK_VERSION)
            .replace("__CSRF__", "")
            .replace("__NEXT__", "")
            .replace("__FIELD__", "login")
            .replace("__INPUT_NAME__", "code")
            .replace("__INPUT_ATTRS__", 'type="text" disabled')
            .replace("__SUBMIT__", "login")
            .replace("__ENDED__", "401")
            .replace("__FOOTER__", "login required")
            .replace("__HINT__", "请登录后使用")
            .replace("__WAIT__", "0")
            .replace("__HINT_CLASS__", " error")
            .replace("__CSP_NONCE__", nonce))
    return page.encode("utf-8"), nonce


def _plugin_401_csp(nonce):
    return ("default-src 'none'; script-src 'nonce-%s'; "
            "style-src 'unsafe-inline'; img-src 'self' data:; "
            "form-action 'none'; base-uri 'none'" % nonce)


def _plugin_path_csp(plugin, html=False, nonce=None):
    """同源 path 插件响应 CSP；HTML 额外 sandbox，不能带 allow-same-origin。

    `img-src` 只放行 `'self' data: blob:` 与 manifest 的 `network` origins，
    **不能**写裸 `https:`——否则 `<img>`/CSS 背景可绕过 network 白名单做信标外带。
    `nonce` 只用于  注入的 launch 握手脚本。
    """
    origins = list(plugin.get("network") or [])
    network = " ".join(origins) or "'none'"
    img_src = "'self' data: blob:" + ((" " + " ".join(origins)) if origins else "")
    script_src = "script-src 'self'" + ((" 'nonce-%s'" % nonce) if nonce else "")
    csp = ("default-src 'none'; %s; "
           "style-src 'self' 'unsafe-inline'; "
           "img-src %s; font-src 'self' data:; "
           "media-src 'self' blob:; connect-src %s; "
           "worker-src 'self' blob:; frame-src 'none'; object-src 'none'; "
           "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
           % (script_src, img_src, network))
    if html:
        csp += "; sandbox allow-scripts allow-forms allow-downloads allow-popups"
    return csp
