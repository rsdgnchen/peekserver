# trash.py — 回收站：每根 .trash/ 批次 + manifest / 恢复 / 清空 / 保留期
# 删除入口在 routes_files.py 的 handler；本模块只负责批次落盘、列表/计数缓存、恢复与
# 保留期清理。依赖 auth（审计）与 core（根判定/临时删树）。

try:
    from .auth import _auth_audit
    from .core import _TRASH_DIR, _FsError, _trash_remove_tree, _upload_root_of, _within_roots
except ImportError:
    pass  # 合并模式：auth/core 先拼接，名字已在全局空间

import hashlib
import json
import os
import secrets
import shutil
import time

_TRASH_MANIFEST = ".manifest.json"
_TRASH_COUNT_TTL = 30   # trash 计数缓存 TTL（外部改动兜底）
_TRASH_PAGE_DEFAULT = 500   # 不带 limit 时保持 Phase 1 的 500 条口径
_TRASH_PAGE_MAX = 500       # 回收站每页上限


def _trash_batches(root):
    trash = os.path.join(root, _TRASH_DIR)
    if not os.path.isdir(trash) or os.path.islink(trash):
        return []
    return [entry.path for entry in os.scandir(trash)
            if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(".")]


def _trash_manifest(batch):
    try:
        with open(os.path.join(batch, _TRASH_MANIFEST), encoding="utf-8") as fh:
            data = json.load(fh)
        items = data.get("items")
        if isinstance(items, list):
            return [it for it in items if isinstance(it, dict) and it.get("rel")]
    except (OSError, ValueError):
        pass
    # 没有清单（手工放进来的/旧批次）：按批次顶层条目兜底
    out = []
    try:
        for entry in os.scandir(batch):
            if entry.name.startswith("."):
                continue
            out.append({"rel": entry.name, "name": entry.name})
    except OSError:
        pass
    return out


def _trash_manifest_write(batch, items):
    tmp = os.path.join(batch, _TRASH_MANIFEST + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"items": items}, fh, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, os.path.join(batch, _TRASH_MANIFEST))
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _trash_move_path(st, src, is_dir, data_dir=None, event="fs_move_trash"):
    """把 src 原子移进它所属根的 `.trash/<批次>/`，写 manifest 并审计。

    跨根移动的“源删除”走这里：与 `_fs_delete` 同一套批次/manifest 语义，
    故 `trash restore` 能把源恢复到原位置。批次内保留原相对层级。
    """
    root = _upload_root_of(src, st.get("roots_real") or [])
    if not root:
        raise _FsError(404, "路径不在允许根内")
    trash = os.path.join(root, _TRASH_DIR)
    os.makedirs(trash, mode=0o700, exist_ok=True)
    batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                         + "-" + secrets.token_hex(3))
    os.mkdir(batch, 0o700)
    rel = os.path.relpath(src, root)
    dest = os.path.join(batch, rel)
    moved = False
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise _FsError(409, "回收站已有同名条目")
        os.rename(src, dest)
        moved = True
        _trash_manifest_write(batch, [{"rel": rel, "name": os.path.basename(rel),
                                       "dir": bool(is_dir)}])
    except BaseException:
        if not moved:
            shutil.rmtree(batch, ignore_errors=True)
        raise
    _auth_audit(data_dir, event, root=root, rel=rel, dir=bool(is_dir))
    return dest


def _trash_rel_ok(root, rel):
    """清单里的相对路径必须留在根内（防手工篡改 manifest 的 ../ 逃逸）。"""
    if not rel or os.path.isabs(rel) or "\0" in rel:
        return False
    if ".." in rel.replace("\\", "/").split("/"):
        return False
    real = os.path.realpath(os.path.join(root, rel))
    return real != os.path.realpath(root) and _within_roots(real, [os.path.realpath(root)])


def _trash_scan(st, limit=None):
    """返回 (items, index)：items 供页面，index 是 opaque id → (root, batch, rel)。

    `limit` 只给列表用——每根按批次 mtime 倒序最多收 `limit` 条，再合并排序取前
    `limit`；这样 >500 条时列表不必全扫。恢复/清空/CLI 不传 limit，行为不变。
    """
    items, index = [], {}
    for root in st.get("roots_real") or []:
        root_name = (st.get("root_names") or {}).get(root, root)
        batches = []
        for batch in _trash_batches(root):
            try:
                batches.append((os.path.getmtime(batch), batch))
            except OSError:
                continue
        if limit:
            batches.sort(key=lambda pair: pair[0], reverse=True)
        root_items = 0
        for ts, batch in batches:
            for rec in _trash_manifest(batch):
                rel = rec.get("rel") or ""
                if not _trash_rel_ok(root, rel):
                    continue
                src = os.path.join(batch, rel)
                if not os.path.lexists(src):
                    continue
                is_dir = os.path.isdir(src) and not os.path.islink(src)
                try:
                    size = None if is_dir else os.path.getsize(src)
                except OSError:
                    size = None
                ident = hashlib.sha256(("%s\0%s\0%s" % (root, batch, rel))
                                       .encode("utf-8")).hexdigest()[:20]
                index[ident] = (root, batch, rel)
                items.append({"id": ident, "name": os.path.basename(rel.rstrip("/")),
                              "rel": rel, "root": root, "root_name": root_name,
                              "batch": os.path.basename(batch), "dir": is_dir,
                              "size": size, "ts": ts})
                root_items += 1
                if limit and root_items >= limit:
                    break
            if limit and root_items >= limit:
                break
    items.sort(key=lambda item: item["ts"], reverse=True)
    if limit:
        items = items[:limit]
        keep = {it["id"] for it in items}
        index = {k: v for k, v in index.items() if k in keep}
    return items, index


def _trash_count_uncached(st):
    """只读 manifest/rel 的计数（不取 size、不算 id），比 `_trash_scan` 轻。"""
    n = 0
    for root in st.get("roots_real") or []:
        for batch in _trash_batches(root):
            try:
                os.path.getmtime(batch)
            except OSError:
                continue
            for rec in _trash_manifest(batch):
                rel = rec.get("rel") or ""
                if not rel or not _trash_rel_ok(root, rel):
                    continue
                if os.path.lexists(os.path.join(batch, rel)):
                    n += 1
    return n


def _trash_count_cache_ok(cache):
    return (isinstance(cache, dict)
            and (time.time() - float(cache.get("at") or 0)) < _TRASH_COUNT_TTL)


def _trash_count(st, force=False):
    """trash 计数缓存（页面加载 / 每次 fs 操作都会取它）。"""
    cache = st.get("trash_count_cache")
    if not force and _trash_count_cache_ok(cache):
        return int(cache.get("value") or 0)
    n = _trash_count_uncached(st)
    st["trash_count_cache"] = {"value": n, "at": time.time()}
    return n


def _trash_count_adjust(st, delta):
    """已知增量的写路径（删除/恢复/覆盖上传）就地更新计数。"""
    _trash_items_clear(st)
    cache = st.get("trash_count_cache")
    if not _trash_count_cache_ok(cache):
        st["trash_count_cache"] = None
        return
    cache["value"] = max(0, int(cache.get("value") or 0) + int(delta))
    cache["at"] = time.time()


def _trash_count_set(st, value):
    st["trash_count_cache"] = {"value": max(0, int(value)), "at": time.time()}


def _trash_count_invalidate(st):
    st["trash_count_cache"] = None
    _trash_items_clear(st)


def _trash_items_clear(st):
    st["trash_items_cache"] = None


def _trash_items(st, force=False):
    """完整 trash items 缓存（分页/搜索用）；TTL 30s，trash 变更时失效。"""
    cache = st.get("trash_items_cache")
    if (not force and isinstance(cache, dict)
            and (time.time() - float(cache.get("at") or 0)) < _TRASH_COUNT_TTL):
        return cache.get("items") or []
    items, _index = _trash_scan(st)
    st["trash_items_cache"] = {"items": items, "at": time.time()}
    return items


def _trash_cleanup_batch(batch):
    """恢复后清掉空目录；批次只剩清单也一并删掉。"""
    for dirpath, _dirs, _files in os.walk(batch, topdown=False):
        if dirpath == batch:
            continue
        try:
            os.rmdir(dirpath)
        except OSError:
            pass
    try:
        rest = [n for n in os.listdir(batch) if n != _TRASH_MANIFEST]
    except OSError:
        return
    if not rest:
        try:
            os.unlink(os.path.join(batch, _TRASH_MANIFEST))
        except OSError:
            pass
        try:
            os.rmdir(batch)
        except OSError:
            pass


def _trash_purge_expired(roots, days, data_dir=None):
    """删除早于保留期的批次；返回清掉的批次数。days<=0 表示关闭自动清理。"""
    if not days or days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for entry in roots or []:
        # dict 形式可带 read_only；只读根不自动硬删（trash empty 也 403）。
        if isinstance(entry, dict):
            root = entry.get("path")
            if entry.get("read_only"):
                continue
        else:
            root = entry
        if not root:
            continue
        for batch in _trash_batches(root):
            try:
                if os.path.getmtime(batch) >= cutoff:
                    continue
                _trash_remove_tree(batch)
                removed += 1
                _auth_audit(data_dir, "trash_purge", root=root,
                            batch=os.path.basename(batch), days=days)
            except OSError:
                continue
    return removed


def _trash_sweeper(roots, trash_cfg, data_dir, stop):
    """每 24h 读当前保留期（UI 可改）；0=关闭。"""
    while not stop.is_set():
        try:
            days = int((trash_cfg or {}).get("retention_days", 0))
        except (TypeError, ValueError):
            days = 0
        if days > 0:
            _trash_purge_expired(roots, days, data_dir)
        if stop.wait(24 * 3600):
            break
