# service_config.py — config.json 读取/初始化/展示/校验
# 配置由运维编写、应用只读；优先级 CLI > env > config > 默认值。UI 的 retention/
# filter_sets/accent 仍写数据目录 settings.json（settings.py），两文件不合并。

try:
    from .config import (
        _PLUGIN_STORAGE_QUOTA_DEFAULT,
        _PLUGIN_STORAGE_QUOTA_MAX,
        _PLUGIN_STORAGE_QUOTA_MIN,
        _SERVICE_DEFAULT_HOST,
        _SERVICE_DEFAULT_PORT,
        _peekserver_config_path,
        _peekserver_data_dir,
        _service_data_dir,
        _service_host,
        _service_port,
        _validate_allow_roots,
    )
    from .settings import _load_settings, _settings_path
    from .upload import _UPLOAD_DEFAULT_MAX
except ImportError:
    pass  # 合并模式：config/settings/upload 先拼接，名字已在全局空间

import ipaddress
import json
import os
from urllib.parse import urlsplit as _urlsplit


def _load_service_config(explicit=None):
    """读取 JSON 配置；返回 (dict, path)。显式指定但不存在时报错，默认路径缺失视为空。"""
    path = _peekserver_config_path(explicit)
    explicit_set = bool(explicit or os.environ.get("PEEKSERVER_CONFIG"))
    if not os.path.isfile(path):
        if explicit_set:
            raise ValueError("配置文件不存在: %s" % path)
        return {}, path
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError("配置文件无法解析 %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ValueError("配置文件必须是 JSON 对象: %s" % path)
    return data, path


# 配置文件的完整键面。未知键只提示、不拒绝——配置文件可能来自更新的版本，
# 降级时不应因为多一个键就拒绝启动；但拼错键会在这里被看见，不再静默。
_SERVICE_CONFIG_KEYS = {
    "server": ("name", "host", "port", "trusted_proxies"),
    "roots": (),
    "auth": ("username", "session_hours", "max_failures", "lock_seconds",
             "lockout_steps", "cookie_secure"),
    "upload": ("max_bytes",),
    "trash": ("retention_days",),
    "hosting": ("public_base",),
    "plugins": ("dir", "quota_bytes"),
}


def _config_unknown_keys(cfg):
    """返回配置里未知键的点路径（如 `auth.session_hour`、`roots[0].pth`）。"""
    if not isinstance(cfg, dict):
        return []
    unknown = []
    for key, value in cfg.items():
        if key not in _SERVICE_CONFIG_KEYS:
            unknown.append(str(key))
            continue
        if key == "roots":
            if isinstance(value, list):
                for idx, item in enumerate(value):
                    if isinstance(item, dict):
                        for sub in item:
                            if sub not in ("path", "name", "read_only"):
                                unknown.append("roots[%d].%s" % (idx, sub))
            continue
        allowed = _SERVICE_CONFIG_KEYS[key]
        if isinstance(value, dict):
            for sub in value:
                if sub not in allowed:
                    unknown.append("%s.%s" % (key, sub))
    return unknown


def _config_roots(cfg, base_dir):
    raw = cfg.get("roots")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("配置 roots 必须是数组")
    roots = []
    for item in raw:
        if isinstance(item, str):
            path, name, read_only = item, None, False
        elif isinstance(item, dict):
            path = item.get("path")
            name = item.get("name")
            read_only = bool(item.get("read_only", False))
        else:
            raise ValueError("配置 roots 的每一项必须是路径字符串或对象")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("配置 roots 缺少 path")
        if not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        roots.append({"path": path, "name": name, "read_only": read_only})
    return roots


def _config_trusted_proxies(server):
    """可信代理 CIDR 列表；只有来自这些地址的转发头才被采纳。"""
    raw = server.get("trusted_proxies") if isinstance(server, dict) else []
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise ValueError("server.trusted_proxies 必须是数组")
    nets = []
    for item in raw:
        try:
            net = ipaddress.ip_network(str(item), strict=False)
        except ValueError:
            raise ValueError("server.trusted_proxies 含无效 CIDR: %s" % item)
        nets.append(str(net))
    return nets


def _config_auth(cfg):
    raw = cfg.get("auth") or {}
    if not isinstance(raw, dict):
        raise ValueError("配置 auth 必须是对象")
    server = cfg.get("server") or {}
    if not isinstance(server, dict):
        raise ValueError("配置 server 必须是对象")
    trusted_proxies = _config_trusted_proxies(server)
    username = str(raw.get("username") or "admin").strip() or "admin"
    if any(ch.isspace() for ch in username) or any(ord(ch) < 32 for ch in username):
        raise ValueError("auth.username 不能含空白或控制字符")
    try:
        hours = float(raw.get("session_hours", 12))
    except (TypeError, ValueError):
        raise ValueError("auth.session_hours 必须是数字")
    if hours <= 0 or hours > 24 * 365:
        raise ValueError("auth.session_hours 超出范围")
    try:
        max_failures = int(raw.get("max_failures", 5))
    except (TypeError, ValueError):
        raise ValueError("auth.max_failures 必须是整数")
    max_failures = max(1, min(max_failures, 100))
    steps_raw = raw.get("lockout_steps")
    if steps_raw is None:
        # 兼容 的旧键：lock_seconds 作为单步时长。
        steps_raw = [raw["lock_seconds"]] if raw.get("lock_seconds") is not None \
            else [900, 3600, 86400]
    if not isinstance(steps_raw, list) or not steps_raw:
        raise ValueError("auth.lockout_steps 必须是非空数组")
    steps = []
    for item in steps_raw:
        try:
            seconds = int(item)
        except (TypeError, ValueError):
            raise ValueError("auth.lockout_steps 必须是整数秒数组")
        if seconds < 1 or seconds > 30 * 86400:
            raise ValueError("auth.lockout_steps 超出范围（1 秒-30 天）")
        steps.append(seconds)
    secure_mode = str(raw.get("cookie_secure", "auto")).lower()
    if secure_mode not in ("auto", "always", "never"):
        raise ValueError("auth.cookie_secure 只能是 auto/always/never")
    return {"username": username, "session_hours": hours,
            "max_failures": max_failures, "lockout_steps": steps,
            "trusted_proxies": trusted_proxies, "cookie_secure": secure_mode}


def _config_upload(cfg):
    """上传配置：`upload.max_bytes` 默认 10 GiB，可调。"""
    raw = cfg.get("upload", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("配置 upload 必须是对象")
    try:
        max_bytes = int(raw.get("max_bytes", _UPLOAD_DEFAULT_MAX))
    except (TypeError, ValueError):
        raise ValueError("upload.max_bytes 必须是整数")
    if max_bytes <= 0:
        raise ValueError("upload.max_bytes 必须大于 0")
    return {"max_bytes": max_bytes}


def _config_trash(cfg):
    """回收站配置：`trash.retention_days` 默认 0=关闭，范围 0-365。"""
    raw = cfg.get("trash", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("配置 trash 必须是对象")
    try:
        days = int(raw.get("retention_days", 0))
    except (TypeError, ValueError):
        raise ValueError("trash.retention_days 必须是整数")
    if days < 0 or days > 365:
        raise ValueError("trash.retention_days 超出范围（0-365）")
    return {"retention_days": days}


def _config_hosting(cfg):
    """`hosting.public_base` 只允许 origin（子路径部署未支持）。"""
    raw = cfg.get("hosting", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("配置 hosting 必须是对象")
    base = raw.get("public_base", "")
    if base is None:
        base = ""
    if not isinstance(base, str):
        raise ValueError("hosting.public_base 必须是字符串")
    base = base.strip().rstrip("/")
    if base:
        parsed = _urlsplit(base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("hosting.public_base 必须是 http(s) origin")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("hosting.public_base 只支持 origin，不支持子路径")
        base = "%s://%s" % (parsed.scheme, parsed.netloc)
    return {"public_base": base}


def _config_plugins_dir(cfg, data_dir, base_dir):
    """插件根目录；env > config > 默认 `<data_dir>/plugins`。

    配置里可写 `~`/绝对路径；相对路径按配置文件目录解析。只校验，不创建。
    """
    env_raw = os.environ.get("PEEKSERVER_PLUGINS_DIR")
    if env_raw is not None:
        raw, source = env_raw, "env"
    else:
        raw_plugins = cfg.get("plugins")
        if raw_plugins is not None and not isinstance(raw_plugins, dict):
            raise ValueError("配置 plugins 必须是对象")
        plugins = raw_plugins or {}
        raw, source = plugins.get("dir"), "config"
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return os.path.join(data_dir, "plugins"), "default"
    if not isinstance(raw, str):
        raise ValueError("plugins.dir 必须是字符串")
    path = os.path.expanduser(raw.strip())
    if not os.path.isabs(path):
        path = os.path.join(base_dir, path)
    path = os.path.abspath(path)
    # 必须在 realpath 之前判断，否则 islink 永远为 False。
    if os.path.islink(path):
        raise ValueError("plugins.dir 不能是符号链接")
    path = os.path.realpath(path)
    if path == os.path.sep:
        raise ValueError("plugins.dir 不能是 /")
    if os.path.exists(path) and not os.path.isdir(path):
        raise ValueError("plugins.dir 必须是目录")
    return path, source


def _config_plugin_quota(cfg):
    """每插件存储配额；config `plugins.quota_bytes`，默认 1 GiB。"""
    raw_plugins = cfg.get("plugins")
    if raw_plugins is not None and not isinstance(raw_plugins, dict):
        raise ValueError("配置 plugins 必须是对象")
    raw = (raw_plugins or {}).get("quota_bytes")
    if raw is None:
        return _PLUGIN_STORAGE_QUOTA_DEFAULT
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("plugins.quota_bytes 必须是整数")
    if value < _PLUGIN_STORAGE_QUOTA_MIN or value > _PLUGIN_STORAGE_QUOTA_MAX:
        raise ValueError("plugins.quota_bytes 超出范围（1 MiB–100 GiB）")
    return value


_SERVICE_NAME_MAX = 40


def _service_name(raw):
    """实例显示名；只做展示，不参与权限/路径。"""
    text = str(raw or "").strip()
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("server.name 不能含控制字符")
    if len(text) > _SERVICE_NAME_MAX:
        raise ValueError("server.name 最多 %d 个字符" % _SERVICE_NAME_MAX)
    return text


def _config_server_name(cfg):
    server = cfg.get("server") or {}
    if not isinstance(server, dict):
        raise ValueError("配置 server 必须是对象")
    return _service_name(server.get("name"))


def _config_write_json(path, data):
    """原子写配置文件：同目录临时文件 + `os.replace`，目录 0700、文件 0600。"""
    parent = os.path.dirname(path) or "."
    created = not os.path.isdir(parent)
    tmp = path + ".tmp"
    try:
        os.makedirs(parent, mode=0o700, exist_ok=True)
        if created:
            os.chmod(parent, 0o700)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ValueError("配置文件写入失败 %s: %s" % (path, exc))


def service_config_path(explicit=None):
    """`config path`：显式 > PEEKSERVER_CONFIG > XDG_CONFIG_HOME/peekserver/config.json。"""
    return _peekserver_config_path(explicit)


def service_auth_username(config_path=None):
    """CLI 未显式给用户名时，以配置里的 auth.username 为准。"""
    cfg, _path = _load_service_config(config_path)
    return _config_auth(cfg)["username"]


def service_config_init(explicit=None, allow=None, force=False):
    """`config init`：生成完整模板；默认不覆盖，`--allow` 可种子 roots。"""
    path = _peekserver_config_path(explicit)
    if os.path.lexists(path) and not force:
        raise ValueError("配置文件已存在: %s（如需覆盖请加 --force）" % path)
    roots = _validate_allow_roots(allow) if allow else []
    data = {
        "server": {"name": "", "host": _SERVICE_DEFAULT_HOST,
                   "port": _SERVICE_DEFAULT_PORT, "trusted_proxies": []},
        "roots": [{"path": root["path"], "name": root["name"],
                   "read_only": root["read_only"]} for root in roots],
        "auth": {"username": "admin", "session_hours": 12, "max_failures": 5,
                 "lockout_steps": [900, 3600, 86400], "cookie_secure": "auto"},
        "upload": {"max_bytes": _UPLOAD_DEFAULT_MAX},
        "trash": {"retention_days": 0},
        "hosting": {"public_base": ""},
        "plugins": {"dir": "", "quota_bytes": _PLUGIN_STORAGE_QUOTA_DEFAULT},
    }
    _config_write_json(path, data)
    return {"success": True, "path": path, "roots": len(roots)}


def service_config_show(explicit=None, data_dir=None):
    """`config show`：返回生效值 + 来源（env/config/default/settings），不启动服务。"""
    path = _peekserver_config_path(explicit)
    exists = os.path.isfile(path)
    try:
        cfg, _path = _load_service_config(explicit)
        server = cfg.get("server") if isinstance(cfg.get("server"), dict) else {}
        env_host = os.environ.get("PEEKSERVER_HOST")
        env_port = os.environ.get("PEEKSERVER_PORT")
        if env_host:
            host, host_src = _service_host(env_host), "env"
        elif server.get("host") is not None:
            host, host_src = _service_host(server.get("host")), "config"
        else:
            host, host_src = _SERVICE_DEFAULT_HOST, "default"
        if env_port not in (None, ""):
            port, port_src = _service_port(env_port), "env"
        elif server.get("port") is not None:
            port, port_src = _service_port(server.get("port")), "config"
        else:
            port, port_src = _SERVICE_DEFAULT_PORT, "default"
        roots = _config_roots(cfg, os.path.dirname(path))
        name = _config_server_name(cfg)
        name_src = "config" if "name" in server else "default"
        auth = _config_auth(cfg)
        upload = _config_upload(cfg)
        trash = _config_trash(cfg)
        hosting = _config_hosting(cfg)
        plugins_dir, plugins_src = _config_plugins_dir(
            cfg, _service_data_dir(data_dir), os.path.dirname(path))
        plugins_quota = _config_plugin_quota(cfg)
    except ValueError as exc:
        return {"success": False, "error": str(exc), "path": path}
    data_dir = _service_data_dir(data_dir)
    settings = _load_settings(data_dir)
    trash_src = "config" if "trash" in cfg else "default"
    if "trash_retention_days" in settings:
        try:
            stored = int(settings["trash_retention_days"])
            if 0 <= stored <= 365:
                trash = {"retention_days": stored}
                trash_src = "ui"        # 与页面/启动日志统一口径（原 settings）
        except (TypeError, ValueError):
            pass
    warnings = []
    if not exists:
        warnings.append("配置文件不存在: %s（使用默认值；roots 需 --allow）" % path)
    unknown = _config_unknown_keys(cfg)
    if unknown:
        warnings.append("未知键（已忽略）：%s" % "、".join(unknown))
    if not roots:
        warnings.append("roots 为空：run 需配合 --allow，或在配置里补齐 roots")
    return {
        "success": True,
        "path": path,
        "exists": exists,
        "settings_path": _settings_path(data_dir),
        "data_dir": data_dir,
        "server": {"name": name, "host": host, "port": port,
                   "trusted_proxies": auth["trusted_proxies"]},
        "roots": [{"path": root["path"], "name": root["name"],
                   "read_only": root["read_only"]} for root in roots],
        "auth": auth,
        "upload": upload,
        "trash": trash,
        "hosting": hosting,
        "plugins": {"dir": plugins_dir, "quota_bytes": plugins_quota},
        "sources": {
            "server.name": name_src,
            "server.host": host_src,
            "server.port": port_src,
            "server.trusted_proxies": "config" if "trusted_proxies" in server else "default",
            "roots": "config" if "roots" in cfg else "none",
            "auth": "config" if "auth" in cfg else "default",
            "upload": "config" if "upload" in cfg else "default",
            "trash": trash_src,
            "hosting": "config" if "hosting" in cfg else "default",
            "plugins.dir": plugins_src,
            "plugins.quota_bytes": "config" if "quota_bytes" in (cfg.get("plugins") or {}) else "default",
        },
        "warnings": warnings,
    }


def service_config_validate(explicit=None):
    """`config validate`：类型/范围/根校验；未知键只警告，错误返回 success=False。"""
    path = _peekserver_config_path(explicit)
    payload = {"success": True, "path": path, "exists": os.path.isfile(path),
               "errors": [], "warnings": [], "config": None}
    try:
        cfg, _path = _load_service_config(explicit)
    except ValueError as exc:
        payload["success"] = False
        payload["errors"].append(str(exc))
        return payload
    payload["config"] = cfg
    if not payload["exists"]:
        payload["warnings"].append("配置文件不存在: %s（将使用默认值）" % path)
    unknown = _config_unknown_keys(cfg)
    if unknown:
        payload["warnings"].append("未知键（已忽略）：%s" % "、".join(unknown))
    try:
        server = cfg.get("server") or {}
        if not isinstance(server, dict):
            raise ValueError("配置 server 必须是对象")
        if server.get("host") is not None:
            _service_host(server.get("host"))
        if server.get("port") is not None:
            _service_port(server.get("port"))
        _config_server_name(cfg)
        roots = _config_roots(cfg, os.path.dirname(path))
        if roots:
            _validate_allow_roots(roots)
        else:
            payload["warnings"].append("roots 为空：run 需配合 --allow 或补齐 roots")
        _config_auth(cfg)
        _config_upload(cfg)
        _config_trash(cfg)
        _config_hosting(cfg)
        _config_plugins_dir(cfg, _peekserver_data_dir(), os.path.dirname(path))
        _config_plugin_quota(cfg)
    except ValueError as exc:
        payload["success"] = False
        payload["errors"].append(str(exc))
    return payload
