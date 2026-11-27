# config.py — 常量与内置助手（peek 自带；抽出前由 ds 的 config.py / utils.py 提供）
# 环境变量**双名兼容**：优先读 PEEK_*，回退读原 DS_*（ds 仍按 DS_* 配置，
# 抽出后行为不变）。内测期结束后可只留 PEEK_*。

import os


def _env_int(*names, default):
    """按顺序取首个能解析为 int 的环境变量；都没有/非法则用 default。"""
    for name in names:
        raw = os.environ.get(name, "")
        if raw == "":
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return default


# 默认 TTL 分钟；0 = 不自动关闭
PEEK_TTL = _env_int("PEEK_TTL", "DS_PREVIEW_TTL", default=15)
# 默认绑定地址（显式 --host 最高优先）
PEEK_HOST = (os.environ.get("PEEK_HOST")
             or os.environ.get("DS_PREVIEW_HOST")
             or "127.0.0.1")
# daemon 启动握手等待秒数（受限内存设备上双 Python 驻留 + swap 会拖慢就绪）
PEEK_HANDSHAKE = _env_int("PEEK_HANDSHAKE", "DS_PREVIEW_HANDSHAKE", default=30)
# 监听端口：0 = 由内核在系统临时端口范围内分配（默认，行为同旧版）；
# 固定值供云安全组/防火墙**按端口放行**（用户习惯只开 1–2 个口放临时服务）。
# 这里**不做范围校验**——非法值（越界/负数）交给 `_resolve_serve_port` 在 serve 时判，
# 因为"环境变量写错了"必须**显式报错**，不能静默退回随机口（静默换口会让安全组规则
# 再次悄悄失效，正是要消灭的失败模式）。
PEEK_PORT = _env_int("PEEK_PORT", "DS_PREVIEW_PORT", default=0)

# 版本号**单一来源**：cli 的 `--version`、server 写进 daemon 状态文件的
# `version`（供 preview_version_mismatch 比对旧 daemon）都取这里——此前字面量只在
# cli.py，合并产物靠"后拼接模块已在全局空间"侥幸可用，包模式则直接 NameError。
# 放 config.py 是因为它是 build.sh **最先拼接**的模块，包模式与合并产物都能解析到。
# 同步清单（§0 第 7 条）：本文件 + pyproject.toml + src/peekserver/__init__.py + README。
_PEEK_VERSION = "0.67.0"


def _pid_alive(pid):
    """kill -0 探测进程存活：不存在/无权限/非法值 → False（原 ds.utils）。"""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _ds_config_dir():
    """预览**会话状态文件**的目录（`~/.ds/.preview.json`：token/pid/port/expires…）。

    **保持 `~/.ds`**：该状态文件是与 ds 之间的契约路径（ds 侧适配器按此读写），
    迁目录会打断互通；`PEEK_CONFIG_DIR` 可覆盖（测试与多实例用）。

    注意：**marks 队列已退役**，`~/.peek/marks.json` 不再读写；
    状态文件只承载预览会话本身（token/pid/port/files/ttl/expires）。
    """
    override = os.environ.get("PEEK_CONFIG_DIR")
    if override:
        return os.path.expanduser(override)
    return os.path.expanduser("~/.ds")


def _peekserver_config_path(explicit=None):
    """服务配置文件路径：显式 > PEEKSERVER_CONFIG > XDG_CONFIG_HOME/peekserver/config.json。"""
    raw = explicit or os.environ.get("PEEKSERVER_CONFIG")
    if raw:
        return os.path.realpath(os.path.abspath(os.path.expanduser(str(raw))))
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.realpath(os.path.abspath(os.path.join(base, "peekserver", "config.json")))


def _peekserver_data_dir(explicit=None):
    """服务数据目录：显式 > PEEKSERVER_DATA_DIR > XDG_DATA_HOME/peekserver。"""
    raw = explicit or os.environ.get("PEEKSERVER_DATA_DIR")
    if raw:
        return os.path.realpath(os.path.abspath(os.path.expanduser(str(raw))))
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.realpath(os.path.abspath(os.path.join(base, "peekserver")))


def _peekserver_db_path(data_dir):
    return os.path.join(data_dir, "peekserver.sqlite3")


def _peekserver_audit_path(data_dir):
    return os.path.join(data_dir, "audit.log")
