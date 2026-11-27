# settings.py — settings.json / 筛选集 / 强调色 / 根记录 / Web 命令解析
# 全部是数据目录下的轻量 JSON 状态：0600 原子写 + settings.lock 跨进程串行。
# 依赖 core（_STATE_LOCK/_TRASH_DIR）；不反向依赖任何业务域。

try:
    from .core import _STATE_LOCK, _TRASH_DIR
except ImportError:
    pass  # 合并模式：core 先拼接，名字已在全局空间

import contextlib
import json
import os
import re
import tempfile


def _settings_path(data_dir):
    return os.path.join(data_dir, "settings.json")


def _load_settings(data_dir):
    try:
        with open(_settings_path(data_dir), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_settings(data_dir, data):
    """原子写 settings.json（0600）；成功返回 True，失败返回 False（调用方决定报错）。

    临时名必须唯一（mkstemp），否则两个并发写者共用 `settings.json.tmp`
    时可能把对方半写的 JSON 换上去。
    """
    path = _settings_path(data_dir)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".json",
                                   dir=os.path.dirname(path) or ".")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


_ROOTS_STATE_NAME = "roots.json"


def _roots_state_path(data_dir):
    return os.path.join(data_dir, _ROOTS_STATE_NAME)


def _load_seen_roots(data_dir):
    """上次 `run` 见过的根（path/name）；文件缺失/损坏一律当空。"""
    try:
        with open(_roots_state_path(data_dir), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    raw = data.get("roots") if isinstance(data, dict) else None
    out = []
    for rec in raw or []:
        if not isinstance(rec, dict):
            continue
        path = rec.get("path")
        if isinstance(path, str) and path:
            out.append({"path": path, "name": str(rec.get("name") or "")})
    return out


def _save_seen_roots(data_dir, roots):
    """原子写 roots.json（0600）；失败静默——检测是尽力而为，不影响启动。"""
    path = _roots_state_path(data_dir)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"roots": roots}, fh, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


def _removed_roots(previous, current):
    """previous 中已不在 current 的根；按路径去重、忽略空项（保序）。"""
    now = set(current)
    out, seen = [], set()
    for rec in previous or []:
        path = (rec or {}).get("path") or ""
        if not path or path in now or path in seen:
            continue
        seen.add(path)
        out.append({"path": path,
                    "name": rec.get("name") or os.path.basename(path) or path})
    return out


def _retired_root(path):
    """把显式目录当作「已移除的根」，扫描它的 `.trash`。

    只接受真实存在、且 `.trash` 是真实目录的路径（软链/`/` 拒绝）；`read_only`
    按当前用户是否可写估算：list 可用，restore/empty 由写保护返回 403。
    """
    raw = str(path or "").strip()
    if not raw:
        raise ValueError("--root-path 不能为空")
    real = os.path.realpath(os.path.abspath(os.path.expanduser(raw)))
    if real == os.sep:
        raise ValueError("不能把 / 当作根")
    if not os.path.isdir(real):
        raise ValueError("目录不存在：%s" % real)
    trash = os.path.join(real, _TRASH_DIR)
    if os.path.islink(trash) or not os.path.isdir(trash):
        raise ValueError("目录下没有可扫描的 .trash：%s" % real)
    return {"path": real,
            "name": os.path.basename(real) or real,
            "read_only": not os.access(real, os.W_OK)}


_FILTER_SETS_MAX = 8
_FILTER_SET_NAME_MAX = 20
_FILTER_SET_EXTS_MAX = 30
_FILTER_SETS_EXTS_TOTAL = 120
_FILTER_EXT_MAX = 16
_FILTER_EXT_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._-")
_FILTER_SET_ID_RE = re.compile(r"^s[0-9]{1,9}$")


def _filter_ext_normalize(raw):
    """后缀统一小写、补前导点、校验字符集；`tar.gz` 这类多段后缀保留。"""
    if not isinstance(raw, str):
        return ""
    ext = raw.strip().lower()
    if not ext:
        return ""
    if not ext.startswith("."):
        ext = "." + ext
    if len(ext) < 2 or len(ext) > _FILTER_EXT_MAX:
        return ""
    body = ext[1:]
    if not body or body.startswith(".") or body.endswith(".") or ".." in body:
        return ""
    if any(ch not in _FILTER_EXT_CHARS for ch in body):
        return ""
    return ext


def _filter_sets_normalize(raw, stored_ids):
    """校验 POST 的 sets；成功返回 (list, None)，失败返回 (None, 错误文案)。

    客户端可回传已有 id（重命名时保留），未知 id 由提交阶段重新分配。
    """
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        return None, "筛选集必须是数组"
    if len(raw) > _FILTER_SETS_MAX:
        return None, "最多 %d 个筛选集" % _FILTER_SETS_MAX
    out, names, total = [], set(), 0
    for item in raw:
        if not isinstance(item, dict):
            return None, "筛选集格式无效"
        name = item.get("name")
        if not isinstance(name, str):
            return None, "筛选集名称无效"
        name = name.strip()
        if not name or len(name) > _FILTER_SET_NAME_MAX:
            return None, "名称需为 1-%d 个字符" % _FILTER_SET_NAME_MAX
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
            return None, "名称不能包含控制字符"
        key = name.casefold()
        if key in names:
            return None, "筛选集名称重复：%s" % name
        names.add(key)
        exts = item.get("exts")
        if not isinstance(exts, list):
            return None, "扩展名必须是数组"
        if not exts:
            return None, "筛选集 %s 至少需要一个扩展名" % name
        if len(exts) > _FILTER_SET_EXTS_MAX:
            return None, "每组最多 %d 个扩展名" % _FILTER_SET_EXTS_MAX
        cleaned, seen = [], set()
        for raw_ext in exts:
            ext = _filter_ext_normalize(raw_ext)
            if not ext:
                return None, "扩展名无效：%s" % str(raw_ext)[:20]
            if ext not in seen:
                seen.add(ext)
                cleaned.append(ext)
        total += len(cleaned)
        if total > _FILTER_SETS_EXTS_TOTAL:
            return None, "扩展名总数超过 %d" % _FILTER_SETS_EXTS_TOTAL
        sid = item.get("id")
        sid = sid if isinstance(sid, str) and sid in stored_ids else ""
        out.append({"id": sid, "name": name, "exts": cleaned})
    return out, None


def _filter_sets_stored(data_dir):
    """读取 settings.json 里的筛选集；返回 (sets, seq)。坏条目静默丢弃。"""
    data = _load_settings(data_dir)
    raw = data.get("filter_sets")
    try:
        seq = int(data.get("filter_set_seq") or 0)
    except (TypeError, ValueError):
        seq = 0
    out, ids = [], set()
    for item in raw if isinstance(raw, list) else []:
        if len(out) >= _FILTER_SETS_MAX or not isinstance(item, dict):
            break
        sid, name, exts = item.get("id"), item.get("name"), item.get("exts")
        if (not isinstance(sid, str) or not _FILTER_SET_ID_RE.match(sid)
                or sid in ids or not isinstance(name, str) or not isinstance(exts, list)):
            continue
        cleaned, seen = [], set()
        for raw_ext in exts[:_FILTER_SET_EXTS_MAX]:
            ext = _filter_ext_normalize(raw_ext)
            if ext and ext not in seen:
                seen.add(ext)
                cleaned.append(ext)
        if not name.strip() or not cleaned:
            continue
        ids.add(sid)
        out.append({"id": sid, "name": name.strip(), "exts": cleaned})
        seq = max(seq, int(sid[1:]))
    return out, seq


@contextlib.contextmanager
def _settings_write_lock(data_dir):
    """settings.json 读改写的跨进程锁；fcntl/目录不可用时退化为无锁。"""
    if not data_dir:
        yield
        return
    try:
        os.makedirs(data_dir, mode=0o700, exist_ok=True)
    except OSError:
        yield
        return
    try:
        import fcntl
    except ImportError:
        yield
        return
    path = os.path.join(data_dir, "settings.lock")
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


_ACCENT_DEFAULT = "green"
_ACCENT_NAMES = ("green", "blue", "violet", "teal", "rose")
# 旧 settings/脚本里的品牌名仍然映射；UI/文档只展示 canonical 名。
_ACCENT_ALIASES = {"default": "green", "deepseek": "blue", "garuda": "violet",
                   "cyan": "teal", "purple": "violet", "pink": "rose"}
_ACCENT_USAGE = "用法：peekserver accent [green|blue|violet|teal|rose]"


def _accent_canonical(value):
    name = str(value or "").strip().lower()
    name = _ACCENT_ALIASES.get(name, name)
    return name if name in _ACCENT_NAMES else ""


def _accent_current(data_dir):
    """当前强调色；settings.json 缺失/坏值回 green。"""
    if not data_dir:
        return _ACCENT_DEFAULT
    return _accent_canonical(_load_settings(data_dir).get("accent")) or _ACCENT_DEFAULT


def _accent_set(data_dir, value):
    """锁内只改 accent，保留 filter_sets 等其它键；返回 (canonical, error)。"""
    if not data_dir:
        return None, "缺少数据目录"
    name = _accent_canonical(value)
    if not name:
        return None, _ACCENT_USAGE
    with _STATE_LOCK, _settings_write_lock(data_dir):
        data = _load_settings(data_dir)
        data["accent"] = name
        if not _save_settings(data_dir, data):
            return None, "保存失败"
    return name, None


def _accent_parse_command(cmd):
    """解析 `peekserver accent [name]`；不是 accent 命令返回 None。"""
    if not isinstance(cmd, str):
        return None
    text = cmd.strip()
    if not text.startswith("peekserver"):
        return None
    rest = text[len("peekserver"):].strip()
    if not rest:
        return None
    parts = rest.split(None, 1)
    if parts[0] != "accent":
        return None
    tail = _filter_sets_unquote(parts[1].strip()) if len(parts) > 1 else ""
    if not tail:
        return ("show", None, None)
    name = _accent_canonical(tail)
    if not name:
        return ("error", None, _ACCENT_USAGE)
    return ("set", name, None)


def _filter_sets_commit_locked(data_dir, normalized):
    """锁内把规范化后的 sets 落盘（整表替换），新条目分配 `sN`。"""
    data = _load_settings(data_dir)
    try:
        seq = int(data.get("filter_set_seq") or 0)
    except (TypeError, ValueError):
        seq = 0
    final, used = [], set()
    for item in normalized:
        sid = item.get("id") or ""
        if not sid or sid in used:
            seq += 1
            sid = "s%d" % seq
        used.add(sid)
        final.append({"id": sid, "name": item["name"], "exts": list(item["exts"])})
        seq = max(seq, int(sid[1:]))
    data["filter_sets"] = final
    data["filter_set_seq"] = seq
    ok = _save_settings(data_dir, data)
    return (final if ok else None), ok


def _filter_sets_replace(data_dir, raw):
    """API 整表替换：锁内读-校验-写，避免与 CLI/其他写者丢更新。"""
    with _STATE_LOCK, _settings_write_lock(data_dir):
        stored, _seq = _filter_sets_stored(data_dir)
        normalized, error = _filter_sets_normalize(
            raw, {item["id"] for item in stored})
        if error:
            return None, error
        final, ok = _filter_sets_commit_locked(data_dir, normalized)
        return (final, None) if ok else (None, "保存失败")


def _filter_sets_set(data_dir, name, exts):
    """按名称新增/覆盖一个筛选集；同名不区分大小写，id 保留。"""
    name = str(name or "").strip()
    if not isinstance(exts, (list, tuple)):
        return None, "扩展名必须是数组"
    with _STATE_LOCK, _settings_write_lock(data_dir):
        stored, _seq = _filter_sets_stored(data_dir)
        key = name.casefold()
        raw, found = [], False
        for item in stored:
            if not found and item["name"].casefold() == key:
                raw.append({"id": item["id"], "name": name, "exts": list(exts)})
                found = True
            else:
                raw.append({"id": item["id"], "name": item["name"],
                            "exts": list(item["exts"])})
        if not found:
            raw.append({"name": name, "exts": list(exts)})
        normalized, error = _filter_sets_normalize(
            raw, {item["id"] for item in stored})
        if error:
            return None, error
        final, ok = _filter_sets_commit_locked(data_dir, normalized)
        return (final, None) if ok else (None, "保存失败")


def _filter_sets_unset(data_dir, name):
    """按名称删除一个筛选集（全部自定义集合都可删，删到 0 组合法）。"""
    name = str(name or "").strip()
    key = name.casefold()
    with _STATE_LOCK, _settings_write_lock(data_dir):
        stored, _seq = _filter_sets_stored(data_dir)
        raw = [{"id": item["id"], "name": item["name"], "exts": list(item["exts"])}
               for item in stored if item["name"].casefold() != key]
        if len(raw) == len(stored):
            return None, "未找到筛选集：%s" % name
        normalized, error = _filter_sets_normalize(
            raw, {item["id"] for item in stored})
        if error:
            return None, error
        final, ok = _filter_sets_commit_locked(data_dir, normalized)
        return (final, None) if ok else (None, "保存失败")


def _filter_sets_list(data_dir):
    sets, _seq = _filter_sets_stored(data_dir)
    return sets, None


_FILTER_SETS_USAGE = ("usage: peekserver set <name> [=] <ext>... "
                      "| peekserver unset <name>")


def _filter_sets_unquote(value):
    value = str(value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def _filter_sets_parse_web_command(cmd):
    """解析 Web 命令行的 peekserver set/unset；返回 (action,name,exts)|错误。"""
    if not isinstance(cmd, str):
        return None, _FILTER_SETS_USAGE
    text = cmd.strip()
    if not text.startswith("peekserver"):
        return None, _FILTER_SETS_USAGE
    rest = text[len("peekserver"):].strip()
    if not rest:
        return None, _FILTER_SETS_USAGE
    parts = rest.split(None, 1)
    verb = parts[0]
    tail = parts[1].strip() if len(parts) > 1 else ""
    if verb == "set":
        if "=" in tail:
            name, ext_text = tail.split("=", 1)
        else:
            tokens = tail.split()
            if not tokens:
                return None, _FILTER_SETS_USAGE
            name, ext_text = tokens[0], " ".join(tokens[1:])
        name = _filter_sets_unquote(name)
        exts = [x for x in re.split(r"[\s,]+", ext_text.strip()) if x]
        if not name or not exts:
            return None, _FILTER_SETS_USAGE
        return ("set", name, exts), None
    if verb == "unset":
        name = _filter_sets_unquote(tail)
        if not name:
            return None, _FILTER_SETS_USAGE
        return ("unset", name, None), None
    return None, _FILTER_SETS_USAGE
