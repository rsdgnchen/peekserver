#!/usr/bin/env python3
# peekserver.py — PeekServer 文件服务（由 build.sh 从 src/peekserver/*.py 合并生成，请勿手改）
# 手改会在下次 ./build.sh 被覆盖；改源码请编辑 src/peekserver/ 下对应模块。

# === peekserver module: config.py ===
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
_PEEK_VERSION = "0.69.6"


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


# 插件服务端存储配额默认/边界（config 解析与 plugins 共用， 从 plugins 上移）
_PLUGIN_STORAGE_QUOTA_DEFAULT = 1024 ** 3
_PLUGIN_STORAGE_QUOTA_MIN = 1024 ** 2
_PLUGIN_STORAGE_QUOTA_MAX = 100 * 1024 ** 3


# ---- 从 server.py 下沉的服务配置解析/根校验 ----

_SERVICE_DEFAULT_HOST = "127.0.0.1"
_SERVICE_DEFAULT_PORT = 8080

def _service_data_dir(explicit=None):
    """服务数据目录（--data-dir > PEEKSERVER_DATA_DIR > XDG_DATA_HOME/peekserver）。"""
    return _peekserver_data_dir(explicit)

def _service_host(explicit=None):
    host = (explicit if explicit is not None else _SERVICE_DEFAULT_HOST)
    host = str(host).strip()
    if not host:
        raise ValueError("无效监听地址: %r" % (explicit,))
    return host

def _service_port(explicit=None):
    raw = _SERVICE_DEFAULT_PORT if explicit is None else explicit
    try:
        port = int(raw)
    except (TypeError, ValueError):
        raise ValueError("无效端口: %r（应为 0-65535 的整数）" % (raw,))
    if port != 0 and not (1 <= port <= 65535):
        raise ValueError("无效端口: %s（应为 1-65535，或 0=自动分配）" % port)
    return port

def _validate_allow_roots(paths):
    """校验 --allow 允许根：至少一个、非 /、不重复、不嵌套、存在且可进入。"""
    if not paths:
        raise ValueError("至少需要一个 --allow 目录（可重复指定）")
    roots, seen = [], set()
    for raw in paths:
        if isinstance(raw, dict):
            name_hint = raw.get("name")
            read_only = bool(raw.get("read_only", False))
            raw = raw.get("path")
        else:
            name_hint = None
            read_only = False
        if raw is None or not str(raw).strip():
            raise ValueError("--allow 目录不能为空")
        path = os.path.realpath(os.path.abspath(os.path.expanduser(str(raw))))
        if os.path.dirname(path) == path:
            raise ValueError("不允许把文件系统根 %s 作为允许根" % path)
        if not os.path.exists(path):
            raise ValueError("允许根不存在: %s" % raw)
        if not os.path.isdir(path):
            raise ValueError("允许根不是目录: %s" % raw)
        if not os.access(path, os.R_OK | os.X_OK):
            raise ValueError("允许根不可读或不可进入: %s" % path)
        if path in seen:
            raise ValueError("重复的允许根: %s" % path)
        seen.add(path)
        roots.append({"path": path, "name": name_hint or os.path.basename(path) or path,
                      "read_only": read_only})
    for i, first in enumerate(roots):
        for second in roots[i + 1:]:
            try:
                common = os.path.commonpath([first["path"], second["path"]])
            except ValueError:
                continue
            if common in (first["path"], second["path"]):
                raise ValueError("允许根不能嵌套: %s 与 %s"
                                 % (first["path"], second["path"]))
    names = set()
    for root in roots:
        base = root["name"]
        name = base
        suffix = 2
        while name in names:
            name = "%s-%d" % (base, suffix)
            suffix += 1
        root["name"] = name
        names.add(name)
    return roots

# === peekserver module: _page.py ===
# peekserver/_page.py — 由 tools/build_tokens.py 从 src/peekserver/templates/ 生成，请勿手改。
# 改页面请编辑 templates/{shell.html,login.html,tokens.css,components.css,login.css} 后重跑 ./build.sh。

_INDEX_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN" data-theme="light" data-accent="__ACCENT__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__PAGE_TITLE__</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='10' fill='%230a0c0a'/%3E%3Cpath d='M16 22l11 10-11 10' fill='none' stroke='%237ee787' stroke-width='6' stroke-linecap='round' stroke-linejoin='round'/%3E%3Cpath d='M34 42h14' stroke='%237ee787' stroke-width='6' stroke-linecap='round'/%3E%3C/svg%3E">
<script nonce="__CSP_NONCE__">
(function(){try{
  var t=localStorage.getItem('peek-theme')||localStorage.getItem('ds-preview-theme');
  if(t!=='light'&&t!=='dark'){
    t=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'dark':'light';
  }
  document.documentElement.dataset.theme=t;
  /* PC 侧栏收纳状态先应用，避免首屏闪一下再收起*/
  if(localStorage.getItem('ds-preview-side')==='0') document.documentElement.classList.add('sd-off');
  /* PC 侧栏宽度先应用，避免先 210 再跳到记忆宽度*/
  var sw=parseInt(localStorage.getItem('peek-side-w')||"",10);
  if(sw>=210&&sw<=460&&window.matchMedia&&window.matchMedia('(min-width:821px)').matches)
    document.documentElement.style.setProperty('--sidebar-w',sw+'px');
  /* 预览/工具 pane 宽度先应用，避免先 38vw 再跳到记忆宽度*/
  var pw=parseInt(localStorage.getItem('peek-pv-w2')||"",10);
  if(pw>=360&&pw<=960&&window.matchMedia&&window.matchMedia('(min-width:1001px)').matches)
    document.documentElement.style.setProperty('--pv-w',pw+'px');
}catch(e){}})();
</script>
<style>
/* ===== tokens:begin =====*/
/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New", monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  --color-canvas:         #e7e3da;
  --color-surface:        #f7f4ed;
  --color-surface-muted:  #efe9dd;
  --color-border:         #c9c0b0;
  --color-border-subtle:  #ded6c8;
  --color-text:           #25231f;
  --color-text-secondary: #6f675a;
  --color-text-tertiary:  #9b9284;
  --color-overlay:        rgba(40,35,28,.30);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* ===== tokens:end =====*/
/* ===== components:begin =====*/
/* ============================================================
   peek · components（文档版 + 接入缺口补齐）
   ------------------------------------------------------------
   只允许引用 tokens.css 的变量（颜色/间距/字号/圆角/阴影/动效）。
   本文件是静态对照稿；生产接入时由 build_tokens 校验无 hex。
   ============================================================*/

*,*::before,*::after{ box-sizing:border-box; }
html,body{ height:100%; }
body{
  margin:0;
  background: var(--color-canvas);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: var(--text-md);
  line-height: var(--leading-base);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
body::before{
  content:"";
  position:fixed; inset:0; z-index:var(--z-texture); pointer-events:none;
  background: var(--texture-overlay);
  opacity: var(--texture-opacity);
}
button,input,select{ font:inherit; color:inherit; }
svg{ display:block; }
[hidden]{ display:none !important; }
:focus-visible{ outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset); }

/* ===== 舞台 =====*/
.app{
  min-height:100%;
  display:grid;
  place-items:center;
  padding: var(--win-pad);
}
.win{
  width:min(var(--win-w), 100%);
  height:var(--win-h);
  max-height:var(--win-h);
  display:flex;
  flex-direction:column;
  background: var(--color-surface);
  border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-window);
  overflow:hidden;
}

/* ===== 顶栏 =====*/
.tb{
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--topbar-h);
  padding: 0 var(--space-3);
  flex:none;
  background: var(--color-surface-muted);
  border-bottom: var(--border-w) solid var(--color-border);
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
}
.tb .path{ color: var(--color-text); margin-left: var(--space-1); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.tb .path b{ color: var(--color-accent); font-weight:400; }
.tb .sp{ margin-left:auto; display:flex; align-items:center; gap: var(--space-3); flex:none; }
.tb .ttl{ color: var(--color-warning); font-variant-numeric:tabular-nums; cursor:pointer; background:none; border:0; padding:0; font:inherit; }
.tb .ttl:hover{ text-decoration:underline; text-underline-offset:2px; }
.tb .icon{
  position:relative;
  width:var(--icon-btn); height:var(--icon-btn); display:grid; place-items:center;
  padding:0;
  border: var(--border-w) solid transparent;
  background: transparent;
  color: var(--color-text-secondary);
  cursor:pointer;
  border-radius: var(--radius-sm);
  transition: color var(--dur-fast);
  flex:none;
}
.tb .icon:hover{ color: var(--color-accent); }
/* 两个图标收紧到 4px（字形边缘间距 12px）；再小会让 32px 命中区（::before）重叠*/
.tb .icon + .icon{ margin-left: calc(var(--space-1) - var(--space-3)); }
.tb .icon::before{ content:""; position:absolute; inset:calc((var(--hit) - var(--icon-btn)) / -2); }

/* ===== 命令行（恢复顶栏下方；全屏圆角不再裁底部） =====*/
.cmd{
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--cmdbar-h);
  padding: 0 var(--space-3);
  flex:none;
  background: var(--color-surface);
  border-bottom: var(--border-w) solid var(--color-border);
}
.cmd .p{ color: var(--color-accent); user-select:none; }
.cmd .mode{ color: var(--color-warning); white-space:nowrap; }
#pager .retbox{ display:flex; align-items:center; gap: var(--space-1);
  color: var(--color-text-secondary); font-size: var(--text-sm); }
/* 保留期是四挡循环文本按钮，值比标签亮一档*/
#pager .ret-tok{ color: var(--color-text); font-variant-numeric:tabular-nums; }
/* 保留期来源（ui/config/default）用弱化小字；reset 复用 虚线文本按钮*/
#pager .ret-src{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
#pager .ret-reset{ color: var(--color-text-secondary); font-size: var(--text-sm); }
.cmd input{
  flex:1; min-width:0;
  background:transparent; border:0; outline:0;
  color: var(--color-text);
  font:inherit;
  caret-color: var(--color-accent);
}
.cmd input::placeholder{ color: var(--color-text-tertiary); }
.cmd .k{
  border: var(--border-w) solid var(--color-border);
  padding: 0 var(--space-1);
  color: var(--color-text-tertiary);
  font-size: var(--text-xs);
  white-space:nowrap;
}
.cmd .k b{ color: var(--color-text); font-weight:400; }

/* ===== 主体 =====*/
.bd{
  display:grid;
  grid-template-columns: var(--sidebar-w) minmax(0,1fr);
  min-height:0;
  flex:1;
  position:relative;
}

/* ===== 侧栏 =====*/
.sd{
  border-right: var(--border-w) solid var(--color-border);
  background: var(--color-surface-muted);
  padding: var(--space-3) 0;
  overflow:auto;
  min-height:0;
}
.sd .sdhead{ display:none; }
.sd h4{
  margin:0 0 var(--space-1);
  padding: 0 var(--space-3);
  font-size: var(--text-xs);
  font-weight:400;
  letter-spacing:.14em;
  text-transform:uppercase;
  color: var(--color-text-tertiary);
}
.sd a{
  display:flex; align-items:center; gap: var(--space-2);
  padding: 2px var(--space-3);
  color: var(--color-text);
  text-decoration:none;
  cursor:pointer;
  font-size: var(--text-sm);
}
.sd a:hover{ background: var(--color-accent-soft); color: var(--color-accent); }
.sd a.on{ color: var(--color-accent); font-weight:500; }
.sd a .n{ margin-left:auto; color: var(--color-text-tertiary); font-variant-numeric:tabular-nums; }
.sd a.on .n{ color: var(--color-accent); }
.sd .sep{ border:0; border-top: var(--border-w) dashed var(--color-border); margin: var(--space-3) var(--space-3); }

/* ===== 主区 =====*/
.mn{ display:flex; flex-direction:column; min-height:0; min-width:0; background: var(--color-surface); }

.stat{
  display:flex; align-items:center; gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  flex:none;
  border-bottom: var(--border-w) solid var(--color-border);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
  min-height:34px;
  min-width:0;
  background:var(--color-surface-muted);
}
.stat b{ color: var(--color-text); font-weight:400; }
.stat .r{ margin-left:auto; display:flex; gap: var(--space-2); align-items:center; flex:none; }
.stat .r span{ color: var(--color-accent); }
.stat .r .r2{ display:flex; gap: var(--space-1); }
.stat .cnt{ white-space:nowrap; }


/* 视图切换合并为单个无边框图标（图标=当前视图，点击翻转）*/
.stat .vbtn{
  flex:none;
  border: 0;
  background: none;
  color: var(--color-text-tertiary);
  cursor: pointer;
  padding: 0 var(--space-1);
  font-size: var(--text-sm);
  border-radius: var(--radius-sm);
  line-height: 20px;
}
.stat .vbtn:hover{ color: var(--color-accent); }

/* 已激活筛选 chips（文档骨架里缺）*/
.chips{ display:flex; gap: var(--space-1); flex-wrap:wrap; padding: var(--space-1) var(--space-3) 0; flex:none; }
.chip{
  display:inline-flex; align-items:center; gap: var(--space-1);
  border: var(--border-w) solid var(--color-border);
  background: var(--color-accent-soft); color: var(--color-accent);
  padding:0 var(--space-1); font-size: var(--text-xs); line-height:18px;
}
.chip button{ border:0; background:none; color:inherit; cursor:pointer; padding:0; font:inherit; }

/* ===== 列表 =====*/
.list{ overflow:auto; flex:1; min-height:0; }


.ic{ color: var(--color-text-tertiary); font-size: var(--text-sm); text-align:center; }

.nm{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; cursor:pointer; }
.nm:hover{ text-decoration:underline; text-underline-offset:2px; }

.mt{ color: var(--color-text-secondary); font-size: var(--text-sm); text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }


/* ===== 网格 =====*/
.grid{
  display:grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: var(--space-3);
  padding: var(--space-3);
  overflow:auto;
  flex:1;
  align-content:start;
}

/* ===== 分页 =====*/
.foot{
  display:flex; align-items:center; gap: var(--space-2);
  padding: 0 var(--space-3);
  min-height:var(--foot-h);
  flex:none;
  background: var(--color-surface);
  font-size: var(--text-sm);
  color: var(--color-text-secondary);
}
.foot .info{ font-variant-numeric:tabular-nums; white-space:nowrap; }
.foot .pgsize{ margin-left:auto; display:flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; }
.foot select{
  background: var(--color-surface); color: var(--color-text-secondary);
  border: var(--border-w) solid var(--color-border); border-radius: var(--radius-sm);
  font-size: var(--text-xs); padding:0 var(--space-1); height:var(--control-sm);
}

/* ===== 底部选中条（文档：内嵌、常驻；不再是浮动条） =====*/
.ft{
  position:relative;
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--foot-h); padding: 0 var(--space-3);
  flex:none;
  border-top: var(--border-w) solid var(--color-border);
  background: var(--color-surface-muted);
}
.ft .si{ color: var(--color-warning); font-size: var(--text-sm); white-space:nowrap; }
.ft .si b{ color: var(--color-accent); font-weight:400; }
.ft .sp{ margin-left:auto; display:flex; align-items:baseline; gap: var(--space-1); position:relative; }
/* 文本按钮之间的中点；只列显式容器，避免波及侧栏 hr.sep 与面包屑 .sep*/
.ft .sp .sep, .smft .sp .sep, .modal .mft .sep, .xacts .sep, .histrow .acts .sep, .pvh-facts .sep{
  color:var(--color-text-tertiary); font-size:var(--text-xs); line-height:1;
  margin:0 2px; user-select:none; pointer-events:none;
}
/* 上传态——左端 sel 区切成进度条 + 百分比 + 速度（多文件另给 i/n）*/
.ft .up{ display:flex; align-items:center; gap: var(--space-2); flex:1; min-width:0; }
.ft .up[hidden]{ display:none; }
.ft .upname{ color: var(--color-text-secondary); font-size: var(--text-sm);
  max-width:24ch; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ft .upbar{ position:relative; flex:1; min-width:var(--space-7); max-width:45%; height:var(--space-1);
  background: var(--color-border-subtle); border-radius: var(--radius-sm); overflow:hidden; }
.ft .upbar i{ display:block; width:0; height:100%; background: var(--color-accent);
  transition: width var(--dur-fast) linear; }
.ft .uppct,.ft .upspd,.ft .upcnt{ color: var(--color-text-secondary); font-size: var(--text-sm);
  white-space:nowrap; }
.ft .upcnt{ color: var(--color-text-tertiary); }
.ft .up.err .upname{ color: var(--color-danger); max-width:none; }
/* 文件夹打包的不确定动画（无百分比；真实进度见）。
   去掉 width 过渡：它和 transform 动画同时启动会在圆角裁剪处留下像素残影。*/
.ft .upbar.indet{ contain: paint; }
.ft .upbar.indet i{ width:35%; transition:none; will-change:transform;
  animation: zipSlide 1.1s linear infinite; }
@keyframes zipSlide{ 0%{transform:translateX(-120%)} 100%{transform:translateX(320%)} }
@media (prefers-reduced-motion: reduce){ .ft .upbar.indet i{ animation:none; width:100%; opacity:.35; } }

/* 英文文本按钮统一为 pvtog 文本样式——去框/去底/虚线底边；
   字号与文字色阶保持现状（dock 默认仍 --text-sm，手机 --text-xs）。*/
.b{
  border:0;
  border-bottom: var(--border-w) dotted currentColor;
  background:none;
  color:var(--color-text);
  padding:0;
  font-size: var(--text-sm);
  line-height:1.2;
  cursor:pointer;
  border-radius:0;
  transition: color var(--dur-fast);
  white-space:nowrap;
}
.b:hover:not(:disabled){ color: var(--color-accent); }
.b.p{ color: var(--color-accent); }
.b.q{ color:var(--color-text-secondary); }
.b.q:hover:not(:disabled){ color: var(--color-accent); }
.b:disabled{ opacity:.4; cursor:not-allowed; }

/* 拖拽上传覆盖层（pointer-events:none 让 drop 仍落到 document）*/
.dropzone{ position:fixed; inset:0; z-index:var(--z-mask); display:grid; place-items:center; background:var(--color-overlay); pointer-events:none; }
.dropzone[hidden]{ display:none; }
.dropzone .dz-box{ background:var(--color-surface); border:var(--border-w) solid var(--color-accent); border-radius:var(--radius-sm); padding:var(--space-5) var(--space-7); color:var(--color-text); font-size:var(--text-lg); box-shadow:var(--shadow-lightbox); }

/* ===== 遮罩 =====*/
.mask{ position:fixed; inset:0; z-index:var(--z-mask); background: var(--color-overlay); }

/* ===== 内容区内嵌预览 =====*/
.pv{ display:none; flex:1; min-height:0; min-width:0; background: var(--color-surface); }
/* 编辑态不再用整框 accent outline；模式由 preview 头的 editing 标签表达*/
.mn.pv-mode .pv{ display:flex; flex-direction:column; }
/* ===== app 插件视图 =====*/
.pluginview{ display:none; flex:1; min-height:0; min-width:0; background:var(--color-surface); }
.mn.plugin-mode .pluginview{ display:flex; }
.mn.plugin-mode .stat, .mn.plugin-mode .chips, .mn.plugin-mode #content,
.mn.plugin-mode #pager, .mn.plugin-mode .ft, .mn.plugin-mode .pv{ display:none; }
.pluginview iframe{ width:100%; height:100%; border:0; background:var(--color-surface); }
html.plugin-mode .cmd{ display:none; }
/* #actionbar 的 ID 规则在下方覆盖类选择器，需用更高的 ID+class 选择器隐藏。*/
html.plugin-mode #actionbar{ display:none; }
.pvhead{ flex:1; min-width:0; display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap: var(--space-3); }
.pvhead[hidden]{ display:none; }
.pvh-name{ display:flex; align-items:center; gap: var(--space-2); min-width:0; flex:1; color: var(--color-text); }
.pvh-name bdi{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; direction:rtl; text-align:left; }
/* 可改名时点文件名 → 顶部命令行 rename；全屏/编辑态/只读/分享不显示。*/
.pvh-name #lbCap.rn{ cursor:pointer; text-decoration: underline dotted var(--color-text-tertiary); text-underline-offset:2px; }
.pvh-name #lbCap.rn:hover{ text-decoration-color: var(--color-accent); }
html.pv-full .pvh-name #lbCap.rn{ text-decoration:none; cursor:default; }
.pvh-dirty{ color: var(--color-accent); }
/* 编辑态模式标签（不占按钮位；干净编辑也可见）*/
.pvh-mode{ color: var(--color-text-tertiary); font-size: var(--text-xs); line-height:1.2; white-space:nowrap; }
.pvh-idx{ color: var(--color-text-tertiary); font-size: var(--text-xs); font-variant-numeric: tabular-nums; white-space:nowrap; }
.pvh-facts{ justify-self:end; display:flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; }
/* meta 与首个按钮之间保持原来的 8px（gap 4 + margin 4）*/
.pvh-facts #lbMeta{ margin-right: var(--space-1); }
.pvh-facts .pvtog{ border:0; background:none; padding:0; color:var(--color-accent);
  font:inherit; font-size:var(--text-xs); line-height:1.2; cursor:pointer; white-space:nowrap;
  border-bottom: var(--border-w) dotted currentColor; }
.pvh-facts .pvtog[aria-pressed="false"]{ color:var(--color-text-tertiary); }
.pvh-facts .pvtog:hover{ color:var(--color-accent); }
.pvhead #lbRaw{ color: var(--color-text-secondary); display:inline-flex; }
.pvhead #lbRaw:hover{ color: var(--color-accent); }
#lbRaw[aria-disabled="true"]{ opacity:.35; pointer-events:none; }
.pvinfo{ color: var(--color-text-secondary); font-size: var(--text-sm); white-space:nowrap; }
.pvinfo.dirty{ color: var(--color-accent); }
.sp[hidden]{ display:none; }
.pvi{
  border:0; background:none; color: var(--color-text-secondary);
  width:var(--pv-ctl); height:var(--pv-ctl); display:inline-grid; place-items:center;
  padding:0; border-radius: var(--radius-sm); cursor:pointer;
  transition: color var(--dur-fast), background var(--dur-fast);
}
.pvi svg{ width:var(--icon-xs); height:var(--icon-xs); }
.pvi:hover:not(:disabled):not([aria-disabled="true"]){ color: var(--color-accent); background: var(--color-accent-soft); }
.pvi:disabled, .pvi[aria-disabled="true"]{ opacity:.35; cursor:default; }
.pvi[aria-disabled="true"]{ pointer-events:none; }

/* ===== 弹层（关闭 / 清空：文档骨架里缺） =====*/
.modal{
  position:fixed; inset:0; z-index:var(--z-modal);
  display:none; place-items:center;
  background: var(--color-overlay);
  padding: var(--space-6);
}
.modal.open{ display:grid; }
/* 丢弃确认从预览里弹出，压在预览与普通弹层之上。*/
.modal .mbox{
  width:min(420px, 92vw);
  background: var(--color-surface);
  border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-window);
  overflow:hidden;
}
.modal .mhd{
  /* 与主壳顶栏同一套 token（高度/内边距/底色/字号），不再各自一套*/
  display:flex; align-items:center; gap: var(--space-2);
  height: var(--topbar-h);
  padding: 0 var(--space-3);
  background: var(--color-surface-muted);
  border-bottom: var(--border-w) solid var(--color-border);
  font-size: var(--text-sm);
}
.modal .mhd{ position:relative; }
.modal .mhd-mark{ width:6px; height:6px; flex:none; background:var(--color-danger); }
.modal .mx{
  position:absolute; right:var(--space-2); top:50%; transform:translateY(-50%);
  width:22px; height:22px; display:grid; place-items:center;
  border:0; background:none; color:var(--color-text-secondary);
  font:inherit; font-size:var(--text-lg); line-height:1; cursor:pointer;
}
.modal .mx:hover{ color:var(--color-accent); }
.modal .mbd{ padding: var(--space-3); font-size: var(--text-sm); color: var(--color-text-secondary); line-height: var(--leading-base); }
.modal .mbd b{ color: var(--color-text); font-weight:400; }
.modal .conflict-all{ display:flex; align-items:center; gap: var(--space-1); padding:0 var(--space-3) var(--space-2); font-size: var(--text-xs); color: var(--color-text-secondary); cursor:pointer; }
/* 触屏没有 hover，overwrite 的后果用一行静态提示兜底；桌面走按钮 tooltip*/
.modal .conflict-hint{ display:none; padding:0 var(--space-3) var(--space-2); color: var(--color-text-tertiary); font-size: var(--text-xs); }
@media (hover:none){ .modal .conflict-hint{ display:block; } }
.modal .mft{ height: var(--foot-h); padding: 0 var(--space-3); border-top: var(--border-w) solid var(--color-border); display:flex; align-items:center; gap: var(--space-2); justify-content:flex-end; background: var(--color-surface-muted); color: var(--color-text-secondary); }

/* ===== 底部 sheet（手机筛选 / 详情，文档骨架里缺） =====*/
.sheet{
  position:fixed; left:0; right:0; bottom:0; z-index:var(--z-sheet);
  max-height:var(--sheet-max);
  display:flex; flex-direction:column;
  background: var(--color-surface);
  border-top: var(--border-w) solid var(--color-border);
  box-shadow: var(--shadow-drawer);
  transform: translateY(100%);
  transition: transform var(--dur-base) var(--ease-out);
}
.sheet.open{ transform:translateY(0); }

/* ===== 空态 =====*/
.empty{
  display:grid; place-items:center; gap: var(--space-2);
  padding: var(--space-7) var(--space-5);
  color: var(--color-text-tertiary);
  font-size: var(--text-sm);
  text-align:center;
  flex:1;
}
.empty .b{ margin-top: var(--space-2); }

/* ===== toast =====*/
.toast{
  position:fixed; left:50%; bottom: var(--space-6);
  transform: translateX(-50%);
  z-index:var(--z-toast);
  padding: var(--space-2) var(--space-4);
  background: var(--color-text);
  color: var(--color-canvas);
  font-size: var(--text-sm);
  border-radius: var(--radius-sm);
  pointer-events:none;
  white-space:nowrap;
}
@keyframes toastIn{
  from{ opacity:0; transform: translate(-50%, 6px); }
  to{ opacity:1; transform: translate(-50%, 0); }
}

/* ===== 响应式（文档 820px；补筛选/详情入口） =====*/
@media (max-width: 820px){
  .app{ padding:0; }
  .win{ max-height:none; height:100vh; height:100dvh; border-radius:0; border:0; width:100%; box-shadow:none; }
  .bd{ grid-template-columns:minmax(0,1fr); }
  .sd{ display:none; }
  .sd.sheet{
    display:block; position:fixed; left:0; right:0; bottom:0; top:auto;
    max-height:var(--sheet-max); z-index:var(--z-sheet); border:0; border-top: var(--border-w) solid var(--color-border);
    box-shadow: var(--shadow-drawer); padding: var(--space-3) 0;
    transform: translateY(100%); transition: transform var(--dur-base) var(--ease-out);
    background: var(--color-surface);
  }
  .sd.sheet.open{ transform:translateY(0); }
  .sd.sheet .sdhead{ display:flex; align-items:center; padding:0 var(--space-3) var(--space-2); color: var(--color-text-secondary); }
  .sd.sheet .sdhead .x{ margin-left:auto; width:var(--control-sm); height:var(--control-sm); border: var(--border-w) solid var(--color-border); background: var(--color-surface); color: var(--color-text-secondary); border-radius: var(--radius-sm); cursor:pointer; }
  .tb .path{ display:none; }
  .tb .sp{ gap: var(--space-2); }
  .tb .ttl{ font-size: var(--text-xs); }
  .cmd .k{ display:none; }
  .stat{ gap: var(--space-2); padding: var(--space-1) var(--space-2); flex-wrap:nowrap; }
  .stat .cnt{ display:none; }
  .nm{ font-size: var(--text-sm); }
  .grid{ grid-template-columns: repeat(auto-fill, minmax(var(--grid-min-mobile), 1fr)); gap: var(--space-2); padding: var(--space-2); }
  /* actionbar 抬到 --hit（32px），文本按钮的命中区才放得下*/
  .ft{ flex-wrap:nowrap; gap: var(--space-1); padding: 0 var(--space-2); min-height: var(--hit); }
  .ft .si{ font-size: var(--text-xs); }
  .ft .sp{ gap: var(--space-1); align-items:center; height: var(--hit); }
  .ft .b{ padding:0; font-size: var(--text-xs); }
  /* 文本按钮命中区 ≥32px（--hit）；上下各扩 9px、左右 2px（相邻不重叠），
     视觉仍是  pvtog 文本按钮，只多出约 3px 覆盖到内容区*/
  .ft .b{ position:relative; }
  .ft .b::before{ content:""; position:absolute; inset:-9px -2px; }
  /* 手机先只做基础适配——上传态隐藏文件名/速度，进度条吃满剩余宽度*/
  .ft .upname, .ft .upspd{ display:none; }
  .ft .upbar{ max-width:none; }
  .modal{ padding: var(--space-3); }
}
@media (prefers-reduced-motion: reduce){
  *{ transition:none !important; animation:none !important; }
}

/* ============================================================
   生产接入：保留现有 DOM/JS 的类名，映射到终端组件
   ============================================================*/

/* 图标按钮通用（当前 JS 的 #refresh/#theme/#filterBtn）*/
.icon{
  position:relative;
  width:var(--icon-btn); height:var(--icon-btn); display:grid; place-items:center;
  padding:0;
  border: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text-secondary);
  cursor:pointer;
  border-radius: var(--radius-sm);
  transition: color var(--dur-fast), border-color var(--dur-fast);
  flex:none;
}
.icon:hover{ color: var(--color-accent); border-color: var(--color-accent); }
.icon::before{ content:""; position:absolute; inset:calc((var(--hit) - var(--icon-btn)) / -2); }
/* 原生 button 默认 padding 1px 6px；图标按钮必须清零，否则 16px 图标会右移 3px。
   .x 还缺 display:grid 时（部分容器规则只写了宽高），block SVG 会贴左 2px。*/
.x{ display:grid; place-items:center; padding:0; }

/* 侧栏：当前 JS 生成 .frow；桌面显示 filters/clear，手机变 sheet*/
.sd .sdhead{
  display:flex; align-items:center; gap: var(--space-2);
  padding:0 var(--space-3) var(--space-1);
  color: var(--color-text-tertiary); font-size: var(--text-xs);
  letter-spacing:.14em; text-transform:uppercase;
}
.sd .sdhead .sdactions{ margin-left:auto; display:flex; align-items:center; gap:var(--space-2); }
.sd .sdhead .clr{
  border:0; background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-xs); line-height:1.2; cursor:pointer; padding:0;
  border-bottom: var(--border-w) dotted currentColor;
}
.sd .sdhead .clr:hover{ color: var(--color-accent); }
.sd .sdhead .eye{
  width:18px; height:18px; display:grid; place-items:center; padding:0;
  border:0; background:none; color:var(--color-text-secondary); cursor:pointer;
}
.sd .sdhead .eye:hover{ color:var(--color-accent); }
.sd .sdhead .eye svg{ width:16px; height:16px; }
.sd .sdhead .x{ display:none; }
.sd .frow{
  display:flex; align-items:center; gap: var(--space-2);
  position:relative;
  width:100%; padding:2px var(--space-3);
  background:none; border:0; border-radius:0;
  color: var(--color-text); font-size: var(--text-sm); text-align:left;
  cursor:pointer;
}
.sd .frow:hover{ background: var(--color-accent-soft); color: var(--color-accent); }
.sd .frow.on{ color: var(--color-accent); font-weight:500; }
.sd .frow .dot{ width:var(--dot-sm); height:var(--dot-sm); border-radius:50%; background:currentColor; opacity:.55; flex:none; }
/* SYSTEM 行用 16px 线性图标替代圆点；与树/文件类型同一套 24 grid / 1.7*/
.sd .frow.sys .dot{ display:none; }
.sd .frow .sico{
  width:16px; height:16px; flex:0 0 16px; display:inline-flex; align-items:center;
  justify-content:center; color:var(--color-text-tertiary);
}
.sd .frow .sico svg{ width:16px; height:16px; }
.sd .frow.on .sico{ color:var(--color-accent); }
/* 目录树的展开箭头（复用 chevron-right，展开时旋转 90°；空位保持对齐）*/
.sd .frow .car{
  width:14px; height:14px; flex:none; color: var(--color-text-tertiary);
  display:inline-flex; align-items:center; justify-content:center;
  margin-left:calc(var(--space-1) * -1); margin-right:calc(var(--space-2) * -1);
  transition: transform var(--dur-fast);
}
/* 类名不要用 .empty——全局空态 `.empty` 有 40px padding，会把无子目录的行撑高*/
/* caret 槽恒在；叶子用 3px 暗点，不显示可点箭头、不旋转*/
.sd .frow .car.leaf{ visibility:visible; }
.sd .frow .car.leaf::before{ content:""; width:3px; height:3px; border-radius:50%;
  background:currentColor; opacity:.35; }
.sd .frow .car.open{ transform: rotate(90deg); }
.sd .frow .lb2{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; direction:rtl; text-align:left; }
.sd .frow .lb2 bdi{ unicode-bidi:isolate; }
.sd .frow .n{ margin-left:auto; color: var(--color-text-tertiary); font-size: var(--text-xs); font-variant-numeric:tabular-nums; }
.sd .frow.on .n{ color: var(--color-accent); }

/* PC 侧栏 DIR 树的 1px 直角引导线；dirNode 按 depth 插入 .gv/.gh*/
.sd .frow .guides{
  position:absolute; left:0; right:0; top:0; bottom:0;
  pointer-events:none; z-index:0; opacity:.55;
}
.sd .frow .guides .gv{
  position:absolute; top:0; bottom:0; width:1px;
  background:var(--color-text-tertiary);
}
.sd .frow .guides .gh{
  position:absolute; top:50%; height:1px;
  background:var(--color-text-tertiary);
}
.sd .frow > .car, .sd .frow > .dot, .sd .frow > .lb2, .sd .frow > .n{
  position:relative; z-index:1;
}

/* PC 侧栏右缘拖拽条；宽度由 --sidebar-w 控制*/
.sd-resizer{
  position:absolute; top:0; left:calc(var(--sidebar-w) - 3px);
  width:6px; height:100%; cursor:col-resize; z-index:6;
  touch-action:none;
}
.sd-resizer::before{
  content:""; position:absolute; top:50%; left:50%;
  width:3px; height:34px; transform:translate(-50%,-50%);
  border-radius:2px; background:var(--color-text-tertiary); opacity:.28;
}
.sd-resizer:hover::before, .sd-resizer:active::before{
  opacity:.8; background:var(--color-accent);
}
html.sd-resizing, html.sd-resizing *{ cursor:col-resize !important; user-select:none !important; }
html.sd-off .sd-resizer, html.pv-full .sd-resizer, html.share-mode .sd-resizer{ display:none; }
@media (max-width:820px){
  .sd .frow .guides{ display:none; }
  .sd-resizer{ display:none; }
}

/* 面包屑（当前 renderCrumb 生成 .crumbrow/.cseg/.up）*/
.crumbrow{ display:flex; align-items:center; gap: var(--space-1); min-width:0; overflow:hidden;
  font-size: var(--text-sm); }
.crumbrow .up{
  width:var(--control-xs); height:var(--control-xs); display:grid; place-items:center; padding:0;
  position:relative; border:0; background:none;
  color: var(--color-text-secondary); cursor:pointer;
  font-size: var(--text-sm); flex:none;
}
.crumbrow .up::before{ content:""; position:absolute; inset:-7px; }
.crumbrow .up:hover:not(:disabled){ color: var(--color-accent); }
.crumbrow .up:disabled{ opacity:.35; cursor:default; }
.crumbrow .cseg{
  border:0; background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-sm); padding:0 var(--space-1); cursor:pointer;
  white-space:nowrap; max-width:28vw; min-width:0; flex:0 1 auto;
  overflow:hidden; text-overflow:ellipsis;
}
.crumbrow .cseg:hover{ color: var(--color-accent); }
.crumbrow .cseg.on{ color: var(--color-accent); cursor:default; }
.crumbrow .csep{ color: var(--color-text-tertiary); }

/* 返回 ↰ 的中心对齐表格图标列里的文件夹图标（实测 +7/+11 后 ±1px），
   面包屑文字随之后移 2–3px（不再强制与名字列逐像素相等）*/
.stat #crumb{ margin-left: 7px; }
@media (max-width:820px){ .stat #crumb{ margin-left: 11px; } }

/* stat 里的全选、计数、排序、视图*/
.stat .pickall{ display:flex; align-items:center; flex:none;
  /* 抵消 .stat 与表格首列 td 的 4px 内边距差；左右成对，外层宽度不变*/
  margin-left: calc(var(--space-2) - var(--space-3));
  margin-right: calc(var(--space-3) - var(--space-2)); }
.stat .cnt{ color: var(--color-text-secondary); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.stat .cnt b{ color: var(--color-text); font-weight:400; }
.sortwrap{ display:inline-flex; align-items:center; gap: var(--space-1); color: var(--color-text-tertiary); font-size: var(--text-xs); white-space:nowrap; }
.sortwrap select{
  background:transparent; color: var(--color-text-secondary);
  border:0; border-radius:0; outline:0;
  font:inherit; font-size: var(--text-xs); padding:0; height:auto;
  appearance:none; -webkit-appearance:none;
}
.sortdir{ border:0; background:none; color: var(--color-text-secondary); cursor:pointer; font:inherit; font-size: var(--text-xs); padding:0 var(--space-1); }
.sortdir:hover{ color: var(--color-accent); }
/* 桌面 .stat 右内距 12 比行动作列 8 多 4px；右移排序箭头，命中盒与行尾 → 重合*/
.stat .sortdir{ position:relative; left:var(--space-1); }
@media (max-width:820px){ .stat .sortdir{ left:0; } }
#seg{ display:inline-flex; gap: var(--space-1); }

/* 列表：保留 table（td.name/.c-icon/.acts 等被 JS 与手机详情复用）*/
#content{ flex:1; min-height:0; overflow-y:auto; overflow-x:hidden; }
#content table.filelist{ width:100%; border-collapse:collapse; table-layout:fixed; font-size: var(--text-sm); }
#content table.filelist thead th.c-type,
#content table.filelist thead th.c-size,
#content table.filelist thead th.c-time{ text-align:var(--align-num); }
#content table.filelist thead th{
  height: var(--hdr-h); padding:0 var(--space-2);
  font-size: var(--text-xs); font-weight:400; letter-spacing:.1em; text-transform:uppercase;
  color: var(--color-text-tertiary); text-align:var(--align-name); white-space:nowrap;
  border-bottom: var(--border-w) dashed var(--color-border);
  background: var(--color-surface);
  position:sticky; top:0; z-index:var(--z-sticky);
}
#content table.filelist tbody tr{
  height: var(--row-h);
  border-bottom: var(--border-w) solid transparent;
  transition: background var(--dur-fast), color var(--dur-fast);
}
#content table.filelist tbody tr:hover{ background: var(--color-accent-soft); }
#content table.filelist td{ padding:0 var(--space-2); height: var(--row-h); vertical-align:middle; }
#content table.filelist td.c-icon{ width:var(--col-icon); text-align:center; color: var(--color-text-tertiary); }
#content table.filelist td.c-icon svg{ display:inline-block; vertical-align:middle; }
#content table.filelist td.name{ overflow:hidden; }
#content table.filelist td.name a{ color:inherit; text-decoration:none; display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content table.filelist td.name a:hover{ text-decoration:underline; text-underline-offset:2px; }
#content table.filelist td.name .sub{ display:none; }
#content table.filelist td.c-type{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); }
#content table.filelist td.dim{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); font-variant-numeric:tabular-nums; white-space:nowrap; }
#content table.filelist td.acts{ text-align:var(--align-acts); white-space:nowrap; }
#content table.filelist td.acts a{ color: var(--color-text-secondary); text-decoration:none; font-size: var(--text-sm); padding:0 var(--space-1); opacity:.55; }
#content table.filelist tr:hover td.acts a, #content table.filelist tr.cur-row td.acts a{ opacity:1; }
#content table.filelist td.acts a:hover{ color: var(--color-accent); }

/* `.cbx` 是 inline-block，默认 baseline 会把它放在基线上（基线下方还有字体下沿
   空间），实测比同行的类型图标高约 2.8px——用户真机判为“勾选框没和文件图标/文件名居中”。
   表格行内统一按 middle 对齐，与 `td.c-icon svg` 的 vertical-align:middle 同一条中心线。
   只作用于 table.filelist；网格卡片 `.pick` 的勾选框位置（贴 8px 内边距）保持不变。*/
#content table.filelist .cbx{ vertical-align:middle; }

/* 行状态：当前行反色；多选柔和底 + 左条；已提交左条*/
#content table.filelist tr.sel{ background: var(--color-accent-soft); }
#content table.filelist tr.sel td:first-child{ box-shadow: inset 2px 0 var(--color-accent); }
#content table.filelist tr.cur-row{ background: var(--color-selection-bg); color: var(--color-selection-fg); }
#content table.filelist tr.cur-row td.name a,
#content table.filelist tr.cur-row td.c-type,
#content table.filelist tr.cur-row td.dim,
#content table.filelist tr.cur-row td.acts a,
#content table.filelist tr.cur-row td.c-icon{ color: var(--color-selection-fg); }
#content table.filelist tr.cur-row td.c-type,
#content table.filelist tr.cur-row td.dim,
#content table.filelist tr.cur-row td.acts a,
#content table.filelist tr.cur-row td.c-icon{ opacity:.78; }

/* 自绘复选框（原 .cbx 是 18px；终端版 14px，命中区仍 32px）*/
.cbx{
  appearance:none; -webkit-appearance:none;
  width:var(--cbx-size); height:var(--cbx-size); flex:none; margin:0; position:relative;
  border: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
  border-radius: var(--radius-sm);
  cursor:pointer;
}
.cbx::before{ content:""; position:absolute; inset:calc((var(--cbx-hit) - var(--cbx-size)) / -2); }
.cbx:hover{ border-color: var(--color-accent); }
.cbx:checked{ background: var(--color-accent); border-color: var(--color-accent); }
.cbx:checked::after{
  content:""; position:absolute; inset:0; background:var(--color-on-accent);
  -webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 14 14'%3E%3Cpath d='M3 7.5l2.5 2.5L11 4.5' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/var(--cbx-mark) var(--cbx-mark) no-repeat;
  mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 14 14'%3E%3Cpath d='M3 7.5l2.5 2.5L11 4.5' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/var(--cbx-mark) var(--cbx-mark) no-repeat;
}
.cbx:indeterminate{ background: var(--color-accent); border-color: var(--color-accent); }
.cbx:indeterminate::after{
  content:""; position:absolute; inset:0;
  background:linear-gradient(var(--color-on-accent),var(--color-on-accent)) center/var(--cbx-dash-w) var(--cbx-dash-h) no-repeat;
}

/* 网格卡片：当前 JS 用 .card；映射到终端卡片*/
#content .grid{ display:grid; grid-template-columns:repeat(auto-fill,minmax(var(--grid-min), 1fr)); gap: var(--space-3); padding: var(--space-3); align-content:start; }
#content .card{
  position:relative; display:flex; flex-direction:column; cursor:pointer;
  background: var(--color-surface); border: var(--border-w) solid var(--color-border);
  border-radius: var(--radius-sm); overflow:hidden;
  transition: border-color var(--dur-fast), background var(--dur-fast);
}
#content .card:hover{ border-color: var(--color-accent); }
#content .card.sel{ border-color: var(--color-accent); background: var(--color-accent-soft); box-shadow: inset 0 -2px var(--color-accent); }
#content .card.cur-row{ border-color: var(--color-accent); box-shadow: 0 0 0 1px var(--color-accent) inset; }
#content .card .thumb{ height:72px; display:grid; place-items:center; background: var(--color-surface-muted); border-bottom: var(--border-w) solid var(--color-border); overflow:hidden; color: var(--color-text-tertiary); font-size: var(--text-xl); }
#content .card .thumb img{ width:100%; height:100%; object-fit:cover; display:block; }
#content .card .info{ padding: var(--space-2); min-width:0; }
#content .card .nm{ font-size: var(--text-sm); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content .card .nm a{ color:inherit; text-decoration:none; display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#content .card .pt{ display:none; }
#content .card .mt{ font-size: var(--text-xs); color: var(--color-text-tertiary); margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
#content .card .pick{ position:absolute; top: var(--space-1); left: var(--space-1); z-index:var(--z-sticky); }

/* 分页 footer：当前 JS 生成按钮/选择器，补类名*/
#pager.foot{ display:flex; align-items:center; gap: var(--space-2); }
/* 分页文本化——页码是虚线文字按钮，不再是方块*/
#pager button{
  min-width:0; height:auto; padding:0 var(--space-1);
  border:0; border-bottom: var(--border-w) dotted currentColor;
  background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-sm); line-height:1.2; cursor:pointer; border-radius:0;
}
#pager button:hover:not(:disabled){ color: var(--color-accent); }
#pager button:disabled{ opacity:.4; cursor:not-allowed; }
#pager button.cur{ color: var(--color-accent); }
#pager .nav{ display:flex; align-items:center; gap: var(--space-1); }
#pager .pages{ font-variant-numeric:tabular-nums; white-space:nowrap; }
#pager .sep{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
#pager .pgsize{ gap:0; }
/* 每页条数 = 文本按钮（100/page），点击循环 100→300→500→1000*/
#pager .sz{
  border:0; border-bottom: var(--border-w) dotted currentColor; background:none;
  color: var(--color-text-tertiary); font-size: var(--text-xs); line-height:1.3;
  padding:0; cursor:pointer;
}
#pager .sz:hover{ color: var(--color-accent); }
#pager select{
  border:0; border-bottom: var(--border-w) dotted currentColor;
  background:none; color: var(--color-text-secondary);
  font:inherit; font-size: var(--text-xs); line-height:1.2; padding:0; height:auto;
  appearance:none; -webkit-appearance:none;
}

/* 选中条：当前 JS 仍用 #actionbar；改成内嵌常驻*/
#actionbar{ position:static; left:auto; right:auto; bottom:auto; transform:none; display:flex; align-items:center; gap: var(--space-2); padding: var(--space-2) var(--space-3); border-top: var(--border-w) solid var(--color-border); background: var(--color-surface-muted); flex:none; }
#actionbar button:disabled{ opacity:.4; cursor:not-allowed; }

#pvBody{ flex:1; min-height:0; min-width:0; overflow:auto; padding:0; display:flex; align-items:center; justify-content:center; background: var(--color-canvas); outline:none; }
#pvBody .view{ max-width:100%; max-height:100%; }
#pvBody .viewwrap{ width:100%; height:100%; display:grid; place-items:center; overflow:hidden; }
#pvBody iframe.view{ width:100%; height:100%; border:0; background:transparent; }
#pvBody pre.txt{ margin:0; width:100%; height:100%; overflow:auto; padding: var(--space-4); font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base); color: var(--color-text); background: var(--color-surface); white-space:pre-wrap; overflow-wrap:anywhere; }
/* 灯箱编辑态——textarea 原生 undo/IME，footer 只留“已修改”指示（出口由 eye/× 定义）。
   mobile 16px 是 iOS 聚焦不缩放的最低阈值，属平台约束而非设计尺寸。*/

/* 源码行号（只读文本预览；与 reflow 互斥，按源码行编号）*/
#pvBody pre.txt.ln{ padding-left: calc(var(--ln-w,5ch) + var(--space-3)); }
#pvBody pre.txt.ln .lnr{ display:block; position:relative; }
#pvBody pre.txt.ln .lnr::before{ content:attr(data-n); position:absolute;
  left: calc(var(--space-1) - (var(--ln-w,5ch) + var(--space-3)));
  width: var(--ln-w,5ch); text-align:right;
  color: var(--color-text-tertiary); line-height: var(--leading-base);
  user-select:none; pointer-events:none; }
#pvBody .lb-ed{ width:100%; height:100%; display:flex; flex-direction:column; gap: var(--space-1); }
#pvBody .lb-ta{ flex:1; min-height:0; width:100%; resize:none; box-sizing:border-box; border:0; border-radius:0; background: var(--color-surface); color: var(--color-text); font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base); padding: var(--space-4); outline:none; }
/* 编辑态源码行号 gutter；仅 PC + lines 开时由 JS 插入，wrap=off 保证逐源行对齐。
   gutter 盒子固定、由 JS 同步自身 scrollTop（不再 translateY 整块位移）。*/
#pvBody .lb-ed.has-ln{ flex-direction:row; gap:0; align-items:stretch; }
#pvBody .lb-ln{ flex:0 0 auto; box-sizing:border-box; height:100%; margin:0;
  width: calc(var(--ln-w,2ch) + var(--space-5));
  padding: var(--space-4) var(--space-2) var(--space-4) var(--space-3);
  color: var(--color-text-tertiary); background: var(--color-surface);
  font-family: var(--font-mono); font-size: var(--text-sm); line-height: var(--leading-base);
  font-variant-numeric: tabular-nums; text-align:right; white-space:pre;
  overflow:hidden; user-select:none; }
#pvBody .lb-ed.has-ln .lb-ta{ width:auto; flex:1 1 auto; padding-left: var(--space-3); }
/* Markdown 渲染（灯箱内）；所有颜色/间距来自 token*/
#pvBody .md{ width:100%; height:100%; overflow:auto; padding: var(--space-4); background: var(--color-surface); color: var(--color-text); font-family: var(--font-ui); font-size: var(--text-sm); line-height: var(--leading-base); text-align:left; align-self:stretch; overflow-wrap:anywhere; }
#pvBody .md > :first-child{ margin-top:0; }
#pvBody .md h1,#pvBody .md h2,#pvBody .md h3,#pvBody .md h4,#pvBody .md h5,#pvBody .md h6{ line-height: var(--leading-tight); margin: var(--space-4) 0 var(--space-2); font-weight:600; }
#pvBody .md h1{ font-size: var(--text-2xl); }
#pvBody .md h2{ font-size: var(--text-xl); }
#pvBody .md h3{ font-size: var(--text-lg); }
#pvBody .md h4,#pvBody .md h5,#pvBody .md h6{ font-size: var(--text-sm); }
#pvBody .md p{ margin: 0 0 var(--space-3); }
#pvBody .md ul,#pvBody .md ol{ margin: 0 0 var(--space-3); padding-left: var(--space-6); }
#pvBody .md li{ margin: var(--space-1) 0; }
#pvBody .md li > ul,#pvBody .md li > ol{ margin: var(--space-1) 0; }
#pvBody .md code{ font-family: var(--font-mono); font-size: var(--text-xs); background: var(--color-surface-muted); padding: 0 var(--space-1); border-radius: var(--radius-sm); }
#pvBody .md pre{ margin: 0 0 var(--space-3); padding: var(--space-3); overflow:auto; background: var(--color-surface-muted); border: var(--border-w) solid var(--color-border); border-radius: var(--radius-sm); }
#pvBody .md pre code{ background:none; padding:0; border:0; font-size: var(--text-xs); white-space:pre; }
#pvBody .md blockquote{ margin: 0 0 var(--space-3); padding-left: var(--space-3); border-left: 2px solid var(--color-accent); color: var(--color-text-secondary); }
#pvBody .md a{ color: var(--color-accent); }
#pvBody .md hr{ border:0; border-top: var(--border-w) solid var(--color-border); margin: var(--space-4) 0; }
#pvBody .md .md-table{ overflow:auto; margin: 0 0 var(--space-3); }
#pvBody .md table{ border-collapse:collapse; width:100%; }
#pvBody .md th,#pvBody .md td{ border: var(--border-w) solid var(--color-border); padding: var(--space-1) var(--space-2); vertical-align:top; }
#pvBody .md th{ background: var(--color-surface-muted); font-weight:600; }
#pvBody .md img{ max-width:100%; border-radius: var(--radius-sm); }
#pvBody .md .md-task{ vertical-align:middle; margin-right: var(--space-1); opacity:.7; }
/* 可写根的任务框可点击（只读/分享/超限仍是 disabled）。*/
#pvBody .md .md-task:not(:disabled){ opacity:1; cursor:pointer; accent-color: var(--color-accent); }

/* 围栏语言角标 + 轻量高亮（颜色全部取 token）*/
#pvBody .md pre.md-code[data-lang]{ position:relative; padding-top: calc(var(--space-2) + var(--text-xs) * 1.4); }
#pvBody .md pre.md-code[data-lang]::before{ content:attr(data-lang); position:absolute; top:var(--space-1); right:var(--space-2); color:var(--color-text-tertiary); font-size:var(--text-xs); line-height:1; user-select:none; }
#pvBody .md .tok-k{ color:var(--color-accent); }
#pvBody .md .tok-s{ color:var(--color-warning); }
#pvBody .md .tok-c{ color:var(--color-text-tertiary); }
#pvBody .md .tok-n{ color:var(--color-info); }
#pvBody .md .tok-f{ color:var(--color-violet); }
#pvBody .md .tok-t{ color:var(--color-warning); }
#pvBody .md .tok-p{ color:var(--color-info); }
#pvBody .md .fnref{ font-size:var(--text-xs); vertical-align:super; line-height:0; }
#pvBody .md .fnref a{ color:var(--color-accent); text-decoration:none; }
#pvBody .md .md-footnotes{ margin-top:var(--space-3); font-size:var(--text-xs); color:var(--color-text-secondary); }
#pvBody .md .md-footnotes ol{ padding-left:var(--space-6); }
#pvBody .md .md-footnotes li{ margin:var(--space-1) 0; }
#pvBody .md .fn-back{ color:var(--color-text-tertiary); text-decoration:none; }
@media (max-width:820px){ #pvBody .md{ padding: var(--space-2); } }
@media (max-width:820px){ .pvhead{ gap: var(--space-2); } .pvh-facts #lbMeta{ display:none; } }
@media (max-width:820px){ #pvBody .lb-ta{ font-size:16px; } }

/* 手机详情：当前 .xsheet 套 sheet 外观*/
.xsheet{ position:fixed; left:0; right:0; bottom:0; z-index:var(--z-sheet); max-height:var(--sheet-max); display:flex; flex-direction:column; background: var(--color-surface); border-top: var(--border-w) solid var(--color-border); box-shadow: var(--shadow-drawer); transform:translateY(100%); transition: transform var(--dur-base) var(--ease-out); }
.xsheet.open{ transform:translateY(0); }
.xsheet .xh{ display:flex; align-items:center; gap: var(--space-2); padding: var(--space-2) var(--space-3); border-bottom: var(--border-w) solid var(--color-border); background: var(--color-surface-muted); font-size: var(--text-sm); }
.xsheet .xh b{ color: var(--color-accent); font-weight:400; }
.xsheet .xh .x{ margin-left:auto; width:var(--control-sm); height:var(--control-sm); border: var(--border-w) solid var(--color-border); background: var(--color-surface); color: var(--color-text-secondary); border-radius: var(--radius-sm); cursor:pointer; }
.xsheet .xmeta, .xsheet .xpath{ margin:0; padding: var(--space-1) var(--space-3); font-size: var(--text-sm); color: var(--color-text-secondary); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.xsheet .xpath{ color: var(--color-text-tertiary); font-size: var(--text-xs); }
.xsheet .xacts{ padding: var(--space-2) var(--space-3); border-top: var(--border-w) solid var(--color-border); display:flex; align-items:baseline; gap: var(--space-2); justify-content:flex-end; }
.xsheet .xb{ border:0; border-bottom: var(--border-w) dotted currentColor; background:none; color: var(--color-text); padding:0; font-size: var(--text-sm); line-height:1.2; border-radius:0; text-decoration:none; cursor:pointer; }
.xsheet .xb:hover{ color:var(--color-accent); }
.xsheet .xb.p{ color: var(--color-accent); }

/* 遮罩 / toast：当前 JS 用 .show*/
.mask{ display:none; }
.mask.show{ display:block; }
.scrim{ display:none; }
.scrim.show{ display:block; }
.toast{ opacity:0; }
.toast.show{ opacity:1; animation: toastIn var(--dur-base) var(--ease-out); }

/* noscript 兜底*/
.ns{ padding: var(--space-6) var(--space-5); max-width:900px; margin:0 auto; font-size: var(--text-sm); }
.ns h2{ font-size: var(--text-lg); font-weight:400; color: var(--color-text); }
.ns ul{ padding-left: var(--space-4); line-height: var(--leading-base); }
.ns a{ color: var(--color-accent); }
.sr-only{ position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }

/* 手机：表格只留 复选框/图标/名称；卡片、侧栏 sheet、分页*/
@media (max-width:820px){
  #actionbar{ flex-wrap:nowrap; gap: var(--space-1);
    padding: var(--space-1); }
  /* dock 溢出时横滑（隐藏滚动条）；按钮/分隔符不压缩，sel 固定左侧*/
  #actionbar .sp{ flex-wrap:nowrap; overflow-x:auto; overflow-y:hidden;
    scrollbar-width:none; -webkit-overflow-scrolling:touch; min-width:0;
    padding-right: var(--space-2); }
  #actionbar .sp::-webkit-scrollbar{ display:none; }
  #actionbar .sp > *{ flex:none; }
  /* 列表右侧留 12px gutter，overlay 滚动条不再被 sticky 表头盖住*/
  #content table.filelist{ width:calc(100% - 12px); }
  /* 手机端面包屑横滑（隐藏滚动条），祖先段不再截断；JS 渲染后停最右*/
  .crumbrow{ overflow-x:auto; overflow-y:hidden; scrollbar-width:none;
    -webkit-overflow-scrolling:touch; }
  /* 面包屑横滑时返回 ↰ 固定左侧，祖先段从它下面滚过（背景与 .mn 同色）*/
  .crumbrow .up{ position:sticky; left:0; z-index:1; background: var(--color-surface); }
  .crumbrow::-webkit-scrollbar{ display:none; }
  .crumbrow .cseg{ max-width:none; flex:none; overflow:visible; text-overflow:clip; }
  .crumbrow .csep{ flex:none; }
  #content table.filelist thead th.c-type, #content table.filelist td.c-type,
  #content table.filelist thead th.c-time, #content table.filelist td.c-time,
  #content table.filelist thead th.c-acts, #content table.filelist td.acts{ display:none; }
  #content table.filelist thead th.dim, #content table.filelist td.dim{ display:none; }
  #content table.filelist tbody tr{ height:var(--row-h-mobile); }
  #content table.filelist td{ padding:0 var(--space-1); }
  #content table.filelist td.name a{ font-size: var(--text-sm); }
  #content .grid{ grid-template-columns:repeat(auto-fill,minmax(var(--grid-min-mobile),1fr)); gap: var(--space-2); padding: var(--space-2); }
}

/* 手机修正：筛选入口、隐藏残余列、sheet 关闭按钮*/
@media (max-width:820px){
  #content table.filelist thead th.c-size{ display:none; }
  .sd.sheet .sdhead .x{ display:grid; place-items:center; margin-left:var(--space-1); }
}

/* 类型图标配色*/
.ticon.t-img{ color: var(--color-info); }
.ticon.t-video{ color: var(--color-violet); }
.ticon.t-audio{ color: var(--color-orange); }
.ticon.t-html{ color: var(--color-text-secondary); }
.ticon.t-txt{ color: var(--color-text-secondary); }
.ticon.t-disk{ color: var(--color-warning); }
.ticon.t-other{ color: var(--color-text-tertiary); }
.ficon{ color: var(--color-warning); }

/* 滚动条自绘：细圆角、默认隐形、悬停显形；触屏常显。
   Markdown 主滚动区与其中的代码块/表格同样纳入；此前只有 txt/编辑框有规则。*/
#content,#sidebar,#pvBody pre.txt,#pvBody .lb-ta,#pvBody .md,#pvBody .md pre,#pvBody .md .md-table{ scrollbar-width:thin; scrollbar-color:transparent transparent; }
#content:hover,#sidebar:hover,#pvBody pre.txt:hover,#pvBody .lb-ta:hover,#pvBody .md:hover,#pvBody .md pre:hover,#pvBody .md .md-table:hover{
  scrollbar-color: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
#content::-webkit-scrollbar,#sidebar::-webkit-scrollbar,#pvBody pre.txt::-webkit-scrollbar,#pvBody .lb-ta::-webkit-scrollbar,#pvBody .md::-webkit-scrollbar,#pvBody .md pre::-webkit-scrollbar,#pvBody .md .md-table::-webkit-scrollbar{ width:12px; height:12px; }
#content::-webkit-scrollbar-track,#sidebar::-webkit-scrollbar-track,#pvBody pre.txt::-webkit-scrollbar-track,#pvBody .lb-ta::-webkit-scrollbar-track,#pvBody .md::-webkit-scrollbar-track,#pvBody .md pre::-webkit-scrollbar-track,#pvBody .md .md-table::-webkit-scrollbar-track{ background:transparent; }
#content::-webkit-scrollbar-thumb,#sidebar::-webkit-scrollbar-thumb,#pvBody pre.txt::-webkit-scrollbar-thumb,#pvBody .lb-ta::-webkit-scrollbar-thumb,#pvBody .md::-webkit-scrollbar-thumb,#pvBody .md pre::-webkit-scrollbar-thumb,#pvBody .md .md-table::-webkit-scrollbar-thumb{
  background:transparent; border:3px solid transparent; background-clip:padding-box; border-radius:var(--radius-full); }
#content:hover::-webkit-scrollbar-thumb,#sidebar:hover::-webkit-scrollbar-thumb,#pvBody pre.txt:hover::-webkit-scrollbar-thumb,#pvBody .lb-ta:hover::-webkit-scrollbar-thumb,#pvBody .md:hover::-webkit-scrollbar-thumb,#pvBody .md pre:hover::-webkit-scrollbar-thumb,#pvBody .md .md-table:hover::-webkit-scrollbar-thumb{
  background: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent); background-clip:padding-box; }
#content::-webkit-scrollbar-thumb:hover,#sidebar::-webkit-scrollbar-thumb:hover,#pvBody pre.txt::-webkit-scrollbar-thumb:hover,#pvBody .lb-ta::-webkit-scrollbar-thumb:hover,#pvBody .md::-webkit-scrollbar-thumb:hover,#pvBody .md pre::-webkit-scrollbar-thumb:hover,#pvBody .md .md-table::-webkit-scrollbar-thumb:hover{
  background: color-mix(in srgb, var(--color-text-tertiary) 75%, transparent); background-clip:padding-box; }
@media (hover:none){
  #content,#sidebar,#pvBody pre.txt,#pvBody .lb-ta,#pvBody .md,#pvBody .md pre,#pvBody .md .md-table{ scrollbar-color: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
  #content::-webkit-scrollbar-thumb,#sidebar::-webkit-scrollbar-thumb,#pvBody pre.txt::-webkit-scrollbar-thumb,#pvBody .lb-ta::-webkit-scrollbar-thumb,#pvBody .md::-webkit-scrollbar-thumb,#pvBody .md pre::-webkit-scrollbar-thumb,#pvBody .md .md-table::-webkit-scrollbar-thumb{
    background: color-mix(in srgb, var(--color-text-tertiary) 45%, transparent); background-clip:padding-box; }
}

/* 当前行/选中行被 hover 时不得让 hover 底色盖掉反色（否则白字落在浅底上不可见）*/
#content table.filelist tbody tr.cur-row:hover{ background: var(--color-selection-bg); }
#content table.filelist tbody tr.sel:hover{ background: var(--color-accent-soft); }

/* ≥1920px 满宽（保留 .app 的 20px 外框，窗口边框/圆角不拆）*/
@media (min-width:1920px){ .win{ width:100%; } }

html.zoom .app{ padding:0; }
html.zoom .win{ width:100%; height:100vh; height:100dvh; max-height:none; border:0; border-radius:0; box-shadow:none; }
/* 预览全屏——只保留预览头 + dock，隐藏顶栏/命令行/侧栏与列表框架。
   与绿灯 zoom 独立：退出预览即移除，不写 localStorage。*/
html.pv-full .app{ padding:0; }
html.pv-full .win{ width:100%; height:100vh; height:100dvh; max-height:none; border:0; border-radius:0; box-shadow:none; }
html.pv-full .tb, html.pv-full .cmd, html.pv-full .sd{ display:none; }
html.pv-full .bd{ grid-template-columns:minmax(0,1fr); }

/* =====  内联 SVG 图标尺寸 =====*/
.tb .icon svg, .icon svg{ width:var(--icon-sm); height:var(--icon-sm); }
.vbtn svg, .sortdir svg, .x svg, .acts a svg, #pager button svg, #pvActs svg{ width:var(--icon-xs); height:var(--icon-xs); }
.crumbrow .up svg, .chips button svg{ width:var(--icon-xxs); height:var(--icon-xxs); }
.tb .icon svg, .icon svg, .vbtn svg, .sortdir svg, .x svg, .acts a svg,
#pager button svg, #pvActs svg, .crumbrow .up svg, .chips button svg{
  display:block; pointer-events:none;
}

/* 图标容器：inline 链接/按钮里的 block SVG 不得把行撑开*/
td.acts a{ display:inline-flex; align-items:center; justify-content:center; }
.sortdir{ display:inline-grid; place-items:center; }
#pager button{ display:inline-flex; align-items:center; justify-content:center; }
.chips button{ display:inline-flex; align-items:center; justify-content:center; }

/* 行内最后一个动作（下载）右侧呼吸：8px td + 4px a + 4px margin = 16px*/
td.acts a:last-child{ margin-right: var(--space-1); }

/* 行内动作正中：→ / ↓ 共享动作列中心；⤢ 靠左；右侧留空*/
td.acts{ position:relative; display:flex; align-items:center; text-align:left; }
td.acts a:last-child{
  position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
  margin-right:0;
}

/* 动作组内图标间距 token：→/↓ 共享中心，⤢ 与 ↓ 之间 12px*/
td.acts a:last-child{ margin-right:0; }
td.acts a:first-child:not(:last-child){ margin-right:var(--gap-icon); }

/* =====  创建分享：auth 壳终端弹层（同窗创建/结果） =====*/
.modal .sharemb{ width:min(800px,92vw); max-height:88vh; display:flex; flex-direction:column; }
.smtb{
  /* 与列表表头同层（26px / surface-muted / dashed），不再用 38px 顶栏高*/
  display:flex; align-items:center; gap:var(--space-2); flex:none;
  height:26px;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) dashed var(--color-border);
  background:var(--color-surface-muted); color:var(--color-text-secondary); font-size:var(--text-sm);
}
.smpath{ color:var(--color-text); flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.smpath b{ color:var(--color-accent); font-weight:400; }
/* send/receive 是静态方向指示（选择/位置决定），不是可点 toggle。*/
.smpath .lmode{ display:inline-flex; align-items:baseline; gap:1px; }
.smpath .lmode span{ color:var(--color-text-tertiary); }
.smpath .lmode span.on{ color:var(--color-accent); }
/* 只显示当前方向，暗色反向词与 / 一起隐藏。*/
.smpath .lmode span:not(.on), .smpath .lsep{ display:none; }
.smpath .lsep{ color:var(--color-text-tertiary); }
.smcmd{
  /* 等于主壳命令行 `.cmd`（min-height 38 / 0 12 / surface / text-md），
     min-height 而不是 height：手机上标题+选项会换行，不能被裁掉*/
  flex:none; min-height:var(--cmdbar-h); padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface); color:var(--color-text-secondary);
  font-size:var(--text-md); line-height:1.2;
  display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px;
  white-space:normal; overflow:visible; text-overflow:clip;
}
.smcmd .p{ color:var(--color-accent); }
.smcmd .hosting-cmd-paths, .smcmd .share-cmd-paths{ flex:1 1 12ch; min-width:0; color:var(--color-text);
  white-space:normal; overflow-wrap:anywhere; word-break:break-word; }
/* 桌面 flags 直接参与命令行 flex；手机端才成为独立一行*/
.smflags{ display:contents; }
/* `$ share` 后的标题空位——与选项值同一套 dotted 下划线，按内容自动宽度*/
.smcmd .share-title{
  flex:0 0 auto; width:6ch; min-width:6ch; max-width:24ch;
  background:none; border:0; border-bottom:var(--border-w) dotted currentColor;
  color:var(--color-text); font:inherit; font-size:inherit; line-height:1.2;
  padding:0 2px; margin:0;
}
.smcmd .share-title::placeholder{ color:var(--color-text-tertiary); }
.smcmd .share-title:focus{ outline:none; border-bottom-color:var(--color-accent); }
.smcmd .grp{ display:inline-flex; align-items:baseline; gap:6px; }
.smcmd .flg{ color:var(--color-text-tertiary); line-height:1.2; }
.smcmd .tok{
  border:0; background:none; padding:0; font:inherit; color:inherit;
  line-height:1.2; cursor:pointer;
}
.smcmd .tok.val{ color:var(--color-accent); border-bottom:var(--border-w) dotted currentColor; }
.smcmd .tok.edit{ color:var(--color-text-tertiary); border-bottom:var(--border-w) dotted currentColor; }
.smcmd .tok.edit.on{ color:var(--color-accent); }
.smcmd .tok.edit.on b{ color:var(--color-accent); }
.smcmd .tok.val:hover,.smcmd .tok.edit:hover{ color:var(--color-accent); }
.smcmd .tok b{ color:inherit; font-weight:400; letter-spacing:.08em; }
.smbody{ display:flex; flex-direction:column; min-height:0; flex:1; }
/* send/receive 弹层等高；内容不足时留白，不靠内容撑高。*/
.sharemb .smbody{ min-height:180px; }
.smstat{
  display:flex; align-items:center; gap:var(--space-4); flex:none;
  padding:var(--space-2) var(--space-3); border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-secondary); font-size:var(--text-xs);
}
.smstat b{ color:var(--color-text); font-weight:400; }
.smstat .r{ margin-left:auto; color:var(--color-accent); }
.smstat[hidden], .smkv[hidden]{ display:none; }
.smlist{
  overflow-y:auto; overflow-x:hidden; min-height:120px; max-height:42vh;
  border-bottom:var(--border-w) solid var(--color-border);
}
.smlist[hidden]{ display:none; }
.smrow{
  display:grid; grid-template-columns:18px minmax(0,1fr) 60px 76px;
  gap:var(--space-2); align-items:center;
  height:30px; padding:0 var(--space-3); font-size:var(--text-sm);
}
.smrow:hover{ background:var(--color-accent-soft); }
.smrow .ic{ color:var(--color-text-tertiary); text-align:center; }
.smrow .nm{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--color-text); }
.smrow .mt{ color:var(--color-text-secondary); font-size:var(--text-xs); text-align:right; font-variant-numeric:tabular-nums; }
.smres{ display:grid; gap:var(--space-2); padding:var(--space-3); }
.smres[hidden]{ display:none; }
.smkv{
  display:grid; grid-template-columns:64px minmax(0,1fr); gap:var(--space-2);
  align-items:center; font-size:var(--text-sm); color:var(--color-text-secondary);
}
.smkv input{
  width:100%; box-sizing:border-box; background:var(--color-surface);
  border:var(--border-w) solid var(--color-border); color:var(--color-text);
  font:inherit; font-size:var(--text-sm); padding:2px var(--space-2);
}
.smkv b{ color:var(--color-accent); font-weight:400; letter-spacing:.15em; }
/* URL 纯文本（有 copy link），与 code 值同列左对齐*/.smurl{
  color:var(--color-text); word-break:break-all; overflow-wrap:anywhere;
}
/* 结果态两列——左列信息、右列二维码；≤820 仍单列，loopback 提示占整行*/
.smrgrid{ display:grid; gap:var(--space-3); align-items:start; }
.smrfields{ display:grid; gap:var(--space-2); min-width:0; }
@media (max-width:820px){
  /* 创建态——flags 独占一行，缩进对齐 send；结果态 A——紧凑单列、QR 居中*/
  .smflags{
    display:flex; flex-wrap:wrap; align-items:baseline;
    gap:2px 6px; flex-basis:100%; margin-left:2.2ch; font-size:var(--text-sm);
  }
  .smflags .grp{ display:flex; align-items:baseline; gap:3px; }
  .sharemb .smbody{ min-height:0; }
  .smres{ padding-bottom:var(--space-2); }
  .smqr{ justify-content:center; }
  .smqr img{ width:120px; height:120px; }
  /* 手机选中行整行实心（与分享页一致），勾选框融入高亮*/
  #content table.filelist tbody tr.sel,
  #content table.filelist tbody tr.sel:hover{
    background:var(--color-selection-bg); color:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel td.name a,
  #content table.filelist tbody tr.sel td.c-type,
  #content table.filelist tbody tr.sel td.dim,
  #content table.filelist tbody tr.sel td.acts a,
  #content table.filelist tbody tr.sel td.c-icon{ color:var(--color-selection-fg); }
  #content table.filelist tbody tr.sel td.c-type,
  #content table.filelist tbody tr.sel td.dim,
  #content table.filelist tbody tr.sel td.acts a,
  #content table.filelist tbody tr.sel td.c-icon{ opacity:.78; }
  #content table.filelist tbody tr.sel td:first-child{ box-shadow:none; }
  /* 保留：当前行（tr.cur-row）勾选框仍走普通 accent/on-accent，不做透明覆盖；
      只处理选中行，让实心底上的勾可见且不留白块。*/
  #content table.filelist tbody tr.sel .cbx{
    background:transparent; border-color:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel .cbx:checked,
  #content table.filelist tbody tr.sel .cbx:indeterminate{
    background:transparent; border-color:transparent;
  }
  #content table.filelist tbody tr.sel .cbx:checked::after{
    background:var(--color-selection-fg);
  }
  #content table.filelist tbody tr.sel .cbx:indeterminate::after{
    background:linear-gradient(var(--color-selection-fg),var(--color-selection-fg)) center/var(--cbx-dash-w) var(--cbx-dash-h) no-repeat;
  }
}
@media not all and (max-width:820px){
  /* 右列 = 132 白框 + 左右各 12 留白；框在列内居中，左右总留白相等*/
  .smrgrid{ grid-template-columns:minmax(0,1fr) calc(132px + var(--space-3) + var(--space-3)); }
  .smrgrid.loop{ grid-template-columns:minmax(0,1fr); }
  .smqr{ justify-content:center; }
  /* 负 margin 让黑色模块顶部与首行对齐，白留白落到 .smres 的 padding 内*/
  .smqr img{ margin-top:calc(-1 * var(--space-3)); }
}
.smqr{ display:flex; align-items:center; gap:var(--space-3); flex-wrap:wrap; }
.smqr[hidden]{ display:none; }
.smqr img{
  width:132px; height:132px; display:block;
  background:var(--color-qr-bg); padding:var(--space-3);
}
.smqr img[hidden]{ display:none; }
.smqrnote{ color:var(--color-text-tertiary); font-size:var(--text-xs); }
.smqrnote[hidden]{ display:none; }
.smft{
  display:flex; align-items:center; gap:var(--space-2); flex:none;
  height:var(--foot-h); padding:0 var(--space-3); border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted); color:var(--color-text-secondary); font-size:var(--text-sm);
}
.smft .sp{ margin-left:auto; display:flex; align-items:baseline; gap:var(--space-1); }
.smlist{ scrollbar-width:thin; scrollbar-color:transparent transparent; }
.smlist:hover{ scrollbar-color:color-mix(in srgb, var(--color-text-tertiary) 45%, transparent) transparent; }
.smlist::-webkit-scrollbar{ width:12px; height:12px; }
.smlist::-webkit-scrollbar-track{ background:transparent; }
.smlist::-webkit-scrollbar-thumb{
  background:transparent; border:3px solid transparent; background-clip:padding-box;
  border-radius:var(--radius-full);
}
.smlist:hover::-webkit-scrollbar-thumb{
  background:color-mix(in srgb, var(--color-text-tertiary) 45%, transparent);
  background-clip:padding-box;
}
.smlist::-webkit-scrollbar-thumb:hover{
  background:color-mix(in srgb, var(--color-text-tertiary) 75%, transparent);
  background-clip:padding-box;
}
/* 创建弹层不再使用旧 pickrow 表格*/
.share-status{ font-size:var(--text-xs); color:var(--color-warning); }
.share-status.ok{ color:var(--color-accent); }
.share-status.rev{ color:var(--color-text-tertiary); }
.share-status.danger{ color:var(--color-danger); }
#content table.sharelist td.name .sub{
  display:block; color:var(--color-text-tertiary); font-size:var(--text-xs);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  /* 两行都按 1.2 行高，标题与文件名之间只留约 2px（pvtog 下划线的密度）*/
  line-height:1.2; margin-top:1px;
}
#content table.sharelist td.name bdi{ display:block; line-height:1.2; }
/* receive 也显示分享页侧栏（FILTERS），沿用默认两列；sd-off/手机断点仍单列。*/
html.recv-mode .mn{ min-width:0; }
#recvCap{ margin-left:var(--space-3); color:var(--color-text-secondary); }
/* CONTENT 吃掉余量，其余列回到 token 宽度（固定布局下固定宽度不足 100% 会被
   浏览器按比例放大——实测 1.6×，--col-pick 38→61）*/
#content table.sharelist th:nth-child(2){ width:auto; }
#content table.sharelist td.acts{ justify-content:flex-end; }
/* shares 下的 edited 子行与编辑历史；子行缩进由 sysRow 按 depth 写入*/
#content table.filelist th.c-edit,
#content table.filelist td.c-edit{ width:calc(var(--col-time) + var(--space-4));
  text-align:center; white-space:nowrap; }
#content table.filelist td.c-edit .share-status{ margin-right:var(--space-2); }
/* EDIT 单元格：数字/·/close 用三栏网格，让 · 落在表头正中*/
#content table.filelist td.c-edit .edit-cell{
  display:grid; grid-template-columns:1fr auto 1fr; align-items:center;
  justify-items:center; width:100%;
}
#content table.filelist td.c-edit .edit-cell .edit-add{ justify-self:end; margin-right:var(--space-1); }
#content table.filelist td.c-edit .edit-cell .b{ justify-self:start; margin-left:var(--space-1); }
/* shares 的 EDIT：0-9 数字（0 灰、1-9 绿）· close/reopen；表头/内容居中*/
#content table.filelist td.c-edit .edit-add{
  border:0; border-bottom:var(--border-w) dotted currentColor; background:none;
  color:var(--color-text-tertiary); padding:0; min-width:var(--space-3);
  margin-right:var(--space-1); font:inherit; font-size:var(--text-sm);
  line-height:1.2; cursor:pointer; font-variant-numeric:tabular-nums;
}
#content table.filelist td.c-edit .edit-add.on{ color:var(--color-accent); }
#content table.filelist td.c-edit .edit-add:hover:not(:disabled){ color:var(--color-accent); }
#content table.filelist td.c-edit .edit-add:disabled{ opacity:.35; cursor:default; }
#content table.filelist td.c-edit .edit-sep{ color:var(--color-text-tertiary); margin:0 var(--space-1); }
/* edited 归档表 / trash 表复用 filelist 的勾选/列宽/对齐；
   文本列统一左对齐，数字列居中*/
#content table.editlist th.c-text,
#content table.editlist td.c-text,
#content table.trashlist th.c-text,
#content table.trashlist td.c-text{ text-align:var(--align-name); }
#content table.editlist td.c-text,
#content table.trashlist td.c-text{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
#content table.editlist th.c-vers,
#content table.editlist td.c-vers{ text-align:var(--align-num); }
#content table.editlist td.c-vers{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  font-variant-numeric:tabular-nums; white-space:nowrap;
}
#content table.editlist td.name,
#content table.trashlist td.name{ white-space:nowrap; text-overflow:ellipsis; }
#content table.editlist tbody tr{ cursor:pointer; }
/* 工具数据目录视图（复用 filelist 表格与底栏）*/
.histrow{
  display:grid; grid-template-columns:minmax(0,1fr) var(--col-time) var(--col-size) auto;
  gap:var(--space-2); align-items:center;
  padding:var(--space-2) var(--space-3); border-bottom:var(--border-w) solid var(--color-border);
  font-size:var(--text-sm);
}
.histrow .acts{ display:flex; gap:var(--space-1); justify-content:flex-end; }
.histrow .dim{ color:var(--color-text-secondary); font-size:var(--text-xs); }

/* shares 视图复用 filelist 列宽/对齐；c-exp 与 c-size/c-time 同一套数字对齐*/
#content table.filelist thead th.c-exp{ text-align:var(--align-num); }
#content table.filelist td.c-exp{
  color:var(--color-text-secondary); font-size:var(--text-xs);
  text-align:var(--align-num); font-variant-numeric:tabular-nums; white-space:nowrap;
}
@media (max-width:820px){
  /* 手机：保留勾选/content/expires，隐藏 size/created；覆盖全局 .dim 隐藏规则*/
  #content table.sharelist th.c-exp,#content table.sharelist td.c-exp{ display:table-cell; }
  #content table.sharelist th.c-size,#content table.sharelist td.c-size,
  #content table.sharelist th.c-time,#content table.sharelist td.c-time{ display:none; }
  #content table.sharelist th:nth-child(2){ width:auto; }
  /* edited 保留 pick/file/versions/last edit，隐藏 share/editor/size*/
  #content table.editlist th.c-share,#content table.editlist td.c-share,
  #content table.editlist th.c-editor,#content table.editlist td.c-editor,
  #content table.editlist th.c-size,#content table.editlist td.c-size{ display:none; }
  #content table.editlist thead th.c-vers,#content table.editlist td.c-vers,
  #content table.editlist thead th.c-time,#content table.editlist td.c-time{ display:table-cell; }
  #content table.trashlist th.c-text,#content table.trashlist td.c-text{ display:none; }
}

/* 接收方整页复用文件管理壳（只读分享模式）*/
html.share-mode #ttl,
html.share-mode #refresh,
html.share-mode #hiddenToggle,
html.share-mode #fDir,
html.share-mode #dirSep,
html.share-mode #dirHead,
html.share-mode #sysSep,
html.share-mode #sysHead,
html.share-mode #fSys,
html.share-mode #crumb,
html.share-mode #content .sub,
html.share-mode #content .pt,
html.share-mode #newFolderBtn,
html.share-mode #newFileBtn,
html.share-mode #uploadBtn,
html.share-mode #pathsBtn,
html.share-mode #copyBtn,
html.share-mode #cutBtn,
html.share-mode #pasteBtn,
html.share-mode #renameBtn,
html.share-mode #shareBtn,
html.share-mode #shareCopyBtn,
html.share-mode #shareRevokeBtn,
html.share-mode #shareCleanBtn,
html.share-mode #editDeleteBtn,
html.share-mode #trashBtn,
html.share-mode #restoreBtn,
html.share-mode #emptyBtn,
html.share-mode #upCancel,
html.share-mode #upFile{ display:none !important; }
html.share-mode .tb .dot{ cursor:default; }
html.share-mode .tb .dot.yellow{ pointer-events:none; }
html.share-mode #acctBtn,
html.share-mode #winZoom{ pointer-events:auto; cursor:pointer; }
html.share-mode #shareExp{
  display:inline-flex; align-items:center; gap:var(--space-1);
  margin-left:var(--space-2); color:var(--color-text-tertiary);
  font-size:var(--text-xs); white-space:nowrap;
}
html.share-mode #shareExp[hidden]{ display:none; }
html.share-mode #shareExp b{
  color:var(--color-accent); font-weight:400; font-variant-numeric:tabular-nums;
}
html.share-mode #shareExp.expired,
html.share-mode #shareExp.expired b{ color:var(--color-danger); }
html.share-mode .acts a.dead{ pointer-events:none; opacity:.35; }

/* =====  自定义筛选集 =====*/
.sd h4{ display:flex; align-items:center; gap:var(--space-1); }
.sd h4 .clr{
  border:0; background:none; color:var(--color-text-tertiary);
  font:inherit; font-size:var(--text-xs); line-height:1.2; cursor:pointer; padding:0;
  border-bottom: var(--border-w) dotted currentColor;
}
.sd h4 .clr:hover{ color:var(--color-accent); }
/* 手机端绿点没有缩放功能——按  淡色不可用，不再隐藏（分享页同口径）。*/
@media (max-width:820px){
  .tb .dots .dot.green{ cursor:default; pointer-events:none; }
  .tb .dots .dot.green::before{ opacity:.45; transition:none; }
  .tb .dots .dot.green.on::before{ box-shadow:none; }
  .tb .dots .dot.green:hover::before,
  .tb .dots .dot.green:focus-visible::before{ transform:none; box-shadow:none; }
  html.share-mode #winZoom{ pointer-events:none; cursor:default; }
}

/* PC 侧栏收纳（只在宽屏生效；手机仍用 .sd.sheet，不受影响）*/
@media (min-width:821px){
  html.sd-off .sd{ display:none; }
  html.sd-off .bd{ grid-template-columns: minmax(0,1fr); }
}

/* share-mode 默认隐藏 upCancel；receive 上传要显示取消（同一条上传引擎）。*/
html.share-mode.recv-mode #upCancel:not([hidden]){ display:inline-block !important; }
/* 手机断点会隐藏 `.stat .cnt`；receive 的可用容量是操作必要信息，强制保留。*/
html.recv-mode #recvCap{ display:inline-block !important; }

/* 触屏没有常驻 overlay 滚动条， 12px gutter 会让行高亮右侧留白；
   hover 设备（窄窗 + overlay 滚动条）保留 gutter。*/
@media (max-width:820px) and (hover:none){
  #content table.filelist{ width:100%; }
}

/* hosting 公开文件夹页复用分享壳；隐藏勾选列与批量动作，只留逐行下载。*/
html.host-view #pickAllWrap,
html.host-view #content tr > :first-child{ display:none; }
html.host-view #selBox{ display:none !important; }
html.host-view #content .cbx{ display:none !important; }

/* 手机 dock 多一个 hosting 后隐藏文本按钮间的中点分隔，保证单行不溢出。*/
@media (max-width:820px){
  #actionbar .sp .sep{ display:none; }
}

/* hosting 管理视图的流量上限 ∞——绿色下划线，点击切 8/16G。*/
.hostlist .host-cap{
  background:none;border:0;padding:0 var(--space-1);margin:0;font:inherit;line-height:inherit;
  color:var(--color-accent);text-decoration:underline;text-underline-offset:2px;
  cursor:pointer;
}
.hostlist .host-cap:hover{ text-decoration-thickness:2px; }

/* =====  平铺壳：树 | 列表 | 预览（桌面）；窄屏回退单列 =====*/
.app{ display:block; padding:0; background: var(--color-canvas); }
.win{
  width:100%; height:100vh; height:100dvh; max-height:none;
  border:0; border-radius:0; box-shadow:none; background: transparent;
}
.mn{
  display:grid;
  grid-template-columns:minmax(0,1fr);
  grid-template-rows:auto auto minmax(0,1fr) auto auto;
  min-height:0; min-width:0; background: var(--color-surface);
  position:relative;
}
.mn.pv-mode, .mn.util-mode{ grid-template-columns:minmax(0,1fr) var(--pv-w); }
.mn > .stat{ grid-column:1; grid-row:1; }
.mn > .chips{ grid-column:1; grid-row:2; }
.mn > #content{ grid-column:1; grid-row:3; min-height:0; }
.mn > .pluginview{ grid-column:1 / -1; grid-row:1 / -1; }
.mn > #pager{ grid-column:1; grid-row:4; }
.mn > #actionbar{ grid-column:1; grid-row:5; }
.pv-resizer{
  display:none;
  position:absolute; top:0; bottom:0;
  right:var(--pv-w); transform:translateX(50%);
  width:var(--pv-resizer-w); z-index:2;
  cursor:col-resize; touch-action:none; background:transparent;
}
.mn.pv-mode > .pv-resizer, .mn.util-mode > .pv-resizer{ display:block; }
.pv-resizer::before{
  content:""; position:absolute; top:50%; left:50%;
  width:3px; height:34px; transform:translate(-50%,-50%);
  background:var(--color-text-tertiary); opacity:.28;
}
.pv-resizer:hover::before, .pv-resizer:focus-visible::before,
.pv-resizer:active::before{ opacity:.8; background:var(--color-accent); }
html.pv-resizing, html.pv-resizing *{ cursor:col-resize !important; user-select:none !important; }
.pv-pane{
  grid-column:2; grid-row:1 / -1;
  display:none; flex-direction:column; min-width:0; min-height:0;
  border-left: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
}
.mn.pv-mode > .pv-pane:not([hidden]){ display:flex; }
.pv-pane .pvhead{
  flex:0 0 36px;
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-bottom:var(--border-w) solid var(--color-border);
}
.pv-pane .pvh-name{ flex:1 1 auto; min-width:0; }
.pv-pane .pvh-facts{ flex:0 1 auto; margin-left:auto; max-width:58%; }
.pv-pane .pv-sub{
  flex:0 0 26px; display:flex; align-items:center;
  padding:0 var(--space-2);
  background:var(--color-surface);
  border-bottom:var(--border-w) dashed var(--color-border);
}
.pv-pane .pv-sub .pvh-facts{
  display:flex; align-items:center; width:100%; max-width:none;
  margin-left:0; gap:var(--space-1); overflow:hidden;
}
.pv-pane .pv-sub #lbMeta{
  margin-right:auto; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.pv-pane .pv{ display:flex; flex-direction:column; flex:1; min-height:0; }
.pv-pane #pvBody{ flex:1; }
.pvfoot{
  flex:0 0 var(--foot-h);
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
}
.pvfoot .pvinfo{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.pvfoot .pvacts{ margin-left:auto; display:flex; align-items:center; gap:var(--space-1); }
.pvfoot .pvacts[hidden]{ display:none; }
.mn.plugin-mode > .pv-pane{ display:none; }
html.pv-full .mn.pv-mode{ grid-template-columns:minmax(0,1fr); }
html.pv-full .mn.pv-mode > .stat,
html.pv-full .mn.pv-mode > .chips,
html.pv-full .mn.pv-mode > #content,
html.pv-full .mn.pv-mode > #pager,
html.pv-full .mn.pv-mode > #actionbar{ display:none; }
html.pv-full .mn.pv-mode > .pv-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
html.pv-full .pv-resizer{ display:none; }
html.pv-full .mn.pv-mode > .pv-resizer,
html.pv-full .mn.util-mode > .pv-resizer{ display:none; }
@media (max-width:1000px){
  .mn.pv-mode{ grid-template-columns:minmax(0,1fr); }
  .mn.pv-mode > .stat, .mn.pv-mode > .chips, .mn.pv-mode > #content,
  .mn.pv-mode > #pager, .mn.pv-mode > #actionbar{ display:none; }
  .mn.pv-mode > .pv-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
  .pv-resizer{ display:none !important; }
}

/* 顶栏：品牌 + 作用域 + 状态图标；去掉红黄绿窗口点*/
.tb{ gap: var(--space-2); }
.tb .brand-wrap{ position:relative; display:flex; flex:none; }
.tb .brand{
  display:flex; align-items:center; gap: var(--space-2); flex:none;
  padding:0 var(--space-3) 0 0;
  border:0; border-right: var(--border-w) solid var(--color-border);
  background:none; color: var(--color-text); font:inherit;
  letter-spacing:.02em; cursor:pointer;
}
.tb .brand:hover b{ color: var(--color-accent); }
.tb .brand[disabled]{ cursor:default; }
.tb .brand[disabled]:hover b{ color: var(--color-text); }
.tb .brand .caret{
  display:inline-flex; align-items:center; justify-content:center;
  color: var(--color-text-tertiary); transform:rotate(90deg);
  transition: transform var(--dur-fast) var(--ease-out);
}
.tb .brand[aria-expanded="true"] .caret{ transform:rotate(-90deg); }
.tb .brand[disabled] .caret{ display:none; }
.tb .acct{
  position:absolute; left:0; top:calc(100% + var(--space-1)); z-index:var(--z-mask);
  min-width:168px; padding:var(--space-1);
  background:var(--color-surface); border:var(--border-w) solid var(--color-border);
}
.tb .acct[hidden]{ display:none; }
.tb .acct-item{
  display:block; width:100%; padding:var(--space-1) var(--space-2);
  border:0; background:none; color:var(--color-text); font:inherit;
  text-align:left; white-space:nowrap; cursor:pointer;
}
.tb .acct-item:hover,.tb .acct-item:focus-visible{
  background:var(--color-surface-muted); color:var(--color-accent);
}
.tb .acct-item.danger{ color:var(--color-danger); }
.tb .logo{ width:13px; height:13px; display:grid; grid-template-columns:1fr 1fr; gap:2px; flex:none; }
.tb .logo i{ display:block; background: var(--color-text-tertiary); }
.tb .logo i:nth-child(1){ background: var(--color-accent); }
.tb .logo i:nth-child(4){ background: var(--color-text-secondary); }
.tb .path{ margin-left:0; color: var(--color-text-secondary); min-width:0; }

/* 未保存编辑的 pane 内确认条（替代 discard 弹窗）*/
.pv-pane .dirty-bar{
  flex:0 0 30px;
  display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-top: var(--border-w) solid var(--color-accent);
  color:var(--color-accent);
  font-size:var(--text-xs);
}
.pv-pane .dirty-bar[hidden]{ display:none; }
.pv-pane .dirty-bar .r{ margin-left:auto; display:flex; gap:var(--space-3); }
.pv-pane .dirty-bar #pvSave{ color:var(--color-accent); }

/* ===== share / hosting 创建工具 pane（替代 800×88vh 弹层） =====*/
.mn.util-mode > .pv-pane{ display:none; }
.util-pane{
  grid-column:2; grid-row:1 / -1;
  display:none; flex-direction:column; min-width:0; min-height:0;
  border-left: var(--border-w) solid var(--color-border);
  background: var(--color-surface);
}
.mn.util-mode > .util-pane:not([hidden]){ display:flex; }
.util-head{
  flex:0 0 36px; display:flex; align-items:center; gap:var(--space-2);
  padding:0 var(--space-2);
  background:var(--color-surface-muted);
  border-bottom:var(--border-w) solid var(--color-border);
}
.util-head .t{ color:var(--color-text); font-size:var(--text-xs); letter-spacing:.1em; text-transform:uppercase; }
.util-tabs{ display:flex; gap:var(--space-3); }
.util-tabs .ut{
  border:0; background:none; padding:0 0 2px; color:var(--color-text-tertiary);
  font:inherit; font-size:var(--text-xs); letter-spacing:.06em; text-transform:lowercase;
  border-bottom:var(--border-w) dotted transparent; cursor:pointer;
}
.util-tabs .ut.on{ color:var(--color-accent); border-bottom-color:var(--color-accent); }
.util-head .x{
  margin-left:auto; width:22px; height:22px; display:grid; place-items:center;
  border:0; background:none; color:var(--color-text-secondary); font:inherit; cursor:pointer;
}
.util-head .x:hover{ color:var(--color-accent); }
.util-pane .modal{
  position:static; inset:auto; z-index:auto;
  display:none; padding:0; background:none;
  flex:1; min-height:0; overflow:hidden; place-items:stretch;
}
.util-pane .modal.open{ display:flex; }
.util-pane .modal .mbox.sharemb{
  width:100%; max-width:none; height:100%; max-height:none;
  border:0; box-shadow:none; border-radius:0;
}
.util-pane .smtb{ padding:0 var(--space-2); }
.util-pane .smbody{ flex:1; overflow:auto; }
.util-pane .smlist{ max-height:none; flex:1; }
.util-pane .smft{ flex:none; }
@media (max-width:1000px){
  .mn.util-mode{ grid-template-columns:minmax(0,1fr); }
  .mn.util-mode > .stat, .mn.util-mode > .chips, .mn.util-mode > #content,
  .mn.util-mode > #pager, .mn.util-mode > #actionbar, .mn.util-mode > .pv-pane{ display:none; }
  .mn.util-mode > .util-pane:not([hidden]){ grid-column:1; grid-row:1 / -1; border-left:0; }
  .pv-resizer{ display:none !important; }
}

/* ===== components:end =====*/
</style>
</head>
<body>
<div class="app">
  <div class="win">
    <header class="tb" id="appbar">
      <div class="brand-wrap">
        <button type="button" class="brand" id="acctBtn" aria-haspopup="menu" aria-expanded="false" title="账户">
          <span class="logo" aria-hidden="true"><i></i><i></i><i></i><i></i></span><b>peekserver</b>
          <span class="caret" data-icon="chevron-right" data-icon-size="12" aria-hidden="true"></span>
        </button>
        <div class="acct" id="acctMenu" role="menu" hidden>
          <button type="button" class="acct-item" id="acctAction" role="menuitem">logout</button>
        </div>
      </div>
      <div class="path" title="__SCOPE_ROOTS__"><b>__SCOPE_TITLE__</b></div>
      <div class="sp">
        <button type="button" class="ttl" id="ttl" data-ttl-left="__TTL_LEFT__" title="剩余时间 · 点击关闭服务">TTL <span id="ttlVal">__TTL__</span></button>
        <button type="button" class="icon" id="refresh" title="重新扫描磁盘" aria-label="重新扫描磁盘" data-icon="refresh" data-icon-size="16"></button>
        <button type="button" class="icon" id="theme" title="切换深浅色" aria-label="切换深浅色" data-icon="theme" data-icon-size="16"></button>
        <button type="button" class="icon" id="filterBtn" title="筛选" aria-label="筛选" data-icon="panel" data-icon-size="16" aria-pressed="false"></button>
        <form id="logoutForm" class="logoutForm" method="post" action="__BASE__/logout" hidden>
          <input type="hidden" name="csrf" value="__CSRF__">
        </form>
      </div>
    </header>

    <div class="cmd">
      <span class="p" aria-hidden="true">$</span>
      <span class="mode" id="cmdMode" hidden></span>
      <input id="q" placeholder="filter files…" autocomplete="off" aria-label="过滤文件名">
      <span class="k" id="cmdHint"><b>↵</b> filter</span>
    </div>

    <div class="bd">
      <aside class="sd" id="sidebar" aria-label="筛选">
        <div class="sdhead"><span>filters</span><span class="sdactions"><button type="button" class="clr" id="clearFilters" title="清空搜索词" hidden>clear</button><button type="button" class="eye" id="hiddenToggle" data-icon="eye-off" data-icon-size="16" aria-pressed="false" title="显示隐藏文件"></button></span><button type="button" class="x" id="filterClose" aria-label="收起筛选" data-icon="close" data-icon-size="14"></button></div>
        <h4>type</h4>
        <div id="fType"></div>
        <div id="fSets"></div>
        <hr class="sep" id="dirSep">
        <h4 id="dirHead">dir</h4>
        <div id="fDir"></div>
        <hr class="sep" id="sysSep" hidden>
        <h4 id="sysHead" hidden>system</h4>
        <div id="fSys"></div>
        <hr class="sep" id="pluginsSep" hidden>
        <h4 id="pluginsHead" hidden>plugins</h4>
        <div id="fPlugins"></div>
      </aside>
      <div class="sd-resizer" id="sdResizer" role="separator" aria-orientation="vertical" aria-label="调整侧栏宽度" title="拖动调整侧栏宽度；双击复位"></div>

      <main class="mn">
        <div class="stat" id="stat">
          <label class="pickall" id="pickAllWrap" title="全选当前筛选结果（列表与网格通用）">
            <input type="checkbox" class="cbx" id="pickAll"><span id="pickAllText" class="sr-only">全选</span>
          </label>
          <div class="crumbrow" id="crumb"></div>
          <span class="cnt" id="count"></span>
          <span class="cnt" id="recvCap" hidden></span>
          <div class="r" id="statList">
            <span class="sortwrap">sort
              <select id="sort" aria-label="排序方式">
                <option value="name">name</option>
                <option value="size">size</option>
                <option value="type">type</option>
                <option value="mtime">time</option>
              </select>
              <button type="button" class="sortdir" id="sortDir" title="切换排序方向" data-icon="arrow-up" data-icon-size="14"></button>
            </span>
            <span class="r2" id="seg">
              <button type="button" class="vbtn" id="viewToggle" title="切换为网格" aria-label="当前列表视图，切换到网格" data-icon="list" data-icon-size="14" data-view="list"></button>
            </span>
          </div>
        </div>
        <div class="chips" id="chips" hidden></div>
        <div class="list" id="content"></div>
        <div class="pluginview" id="pluginView" hidden>
          <iframe id="pluginFrame" title="plugin" referrerpolicy="no-referrer" sandbox="allow-scripts allow-forms allow-downloads allow-popups"></iframe>
        </div>
        <div class="foot" id="pager"></div>
        <div class="ft" id="actionbar" role="region" aria-label="文件操作">
          <span class="si" id="selBox">sel <b id="selN">[0]</b></span>
          <div class="up" id="upBox" hidden>
            <span class="upname" id="upName"></span>
            <span class="upbar"><i id="upFill"></i></span>
            <span class="uppct" id="upPct">0%</span>
            <span class="upspd" id="upSpd"></span>
            <span class="upcnt" id="upCnt"></span>
          </div>
          <div class="up" id="zipBox" hidden>
            <span class="upname" id="zipName">正在打包…</span>
            <span class="upbar indet"><i id="zipFill"></i></span>
            <span class="uppct" id="zipPct"></span>
          </div>
          <div class="up" id="movBox" hidden>
            <span class="upname" id="movName">moving…</span>
            <span class="upbar indet"><i id="movFill"></i></span>
            <span class="uppct" id="movPct"></span>
          </div>
          <input type="file" id="upFile" multiple hidden>
          <input type="file" id="recvFile" multiple hidden>
          <input type="file" id="serveUpFiles" multiple hidden>
          <span class="uppct" id="serveUpStat" hidden></span>
          <div class="sp">
            <button type="button" class="b" id="newFolderBtn" title="新建文件夹">new folder</button>
            <button type="button" class="b" id="newFileBtn" title="新建空文件">new file</button>
            <button type="button" class="b" id="uploadBtn" title="上传文件到当前目录">upload</button>
            <button type="button" class="b" id="serveUpBtn" title="上传文件（文件夹可直接拖入）" hidden>upload</button>
            <button type="button" class="b" id="pathsBtn" title="复制选中项的绝对路径（换行分隔）" hidden>paths</button>
            <button type="button" class="b" id="copyBtn" title="复制选中" hidden>copy</button>
            <button type="button" class="b" id="cutBtn" title="剪切选中" hidden>cut</button>
            <button type="button" class="b" id="pasteBtn" title="粘贴到当前目录" hidden>paste</button>
            <button type="button" class="b" id="renameBtn" title="重命名" hidden>rename</button>
            <button type="button" class="b" id="shareCurlBtn" title="复制 curl 命令" hidden>curl</button>
            <button type="button" class="b" id="zipDl" title="打包下载选中项（文件夹递归，跳过隐藏项）" hidden>download</button>
            <button type="button" class="b" id="hostingBtn" title="发布为公开链接（文件/文件夹）" hidden>hosting</button>
            <button type="button" class="b" id="shareBtn" title="创建链接（文件=发送，目录=接收）" hidden>link</button>
            <button type="button" class="b" id="recvUpload" title="上传文件" hidden>upload</button>
            <button type="button" class="b" id="shareCopyBtn" title="复制选中链接" hidden>copy</button>
            <button type="button" class="b" id="shareRegenBtn" title="重新生成选中链接（旧链接立即失效）" hidden>regenerate</button>
            <button type="button" class="b q" id="shareRevokeBtn" title="停用选中链接（立即失效）" hidden>revoke</button>
            <button type="button" class="b q" id="shareCleanBtn" title="清理选中已撤销/过期记录（不影响文件）" hidden>clean</button>
            <button type="button" class="b" id="hostCopyBtn" title="复制选中公开链接" hidden>copy url</button>
            <button type="button" class="b" id="hostRotateBtn" title="换新 token（旧链接立即失效）" hidden>rotate</button>
            <button type="button" class="b q" id="hostResetBtn" title="清零选中条目的流量计数" hidden>reset</button>
            <button type="button" class="b q danger" id="hostUnpublishBtn" title="删除选中托管记录（源文件不动）" hidden>unpublish</button>
            <button type="button" class="b q" id="trashBtn" title="移到回收站" hidden>trash</button>
            <button type="button" class="b q danger" id="editDeleteBtn" title="永久删除选中文件的全部编辑归档（不影响文件）" hidden>delete</button>
            <button type="button" class="b q" id="clearSel">clear</button>
            <button type="button" class="b q" id="upCancel" hidden>cancel</button>
            <button type="button" class="b" id="restoreBtn" title="恢复选中" hidden>restore</button>
            <button type="button" class="b q" id="emptyBtn" title="清空回收站" hidden>empty</button>
          </div>
          <span class="share-exp" id="shareExp" hidden>expires <b id="shareExpVal">--</b></span>
        </div>
      <div class="pv-resizer" id="pvResizer" role="separator" aria-orientation="vertical" aria-label="调整预览宽度" title="拖动调整预览宽度；双击复位" tabindex="0" aria-valuemin="360" aria-valuemax="960"></div>
      <aside class="pv-pane" id="pvPane" hidden>
        <div class="pvhead" id="pvHead" hidden>
          <span class="pvh-name"><bdi id="lbCap"></bdi><span class="pvh-mode" id="pvhMode" hidden>editing</span><span class="pvh-dirty" id="pvhDirty" hidden>*</span></span>
          <span class="pvh-idx" id="lbIdx"></span>
        </div>
        <div class="pv-sub" id="pvSub">
          <span class="pvh-facts"><span id="lbMeta"></span><button type="button" class="pvtog" id="lbLines" title="show line numbers" aria-label="show line numbers" aria-pressed="false" hidden>lines</button><button type="button" class="pvtog" id="lbReflow" title="reflow text" aria-label="reflow text" aria-pressed="false" hidden>reflow</button><a id="lbRaw" href="#" target="_blank" rel="noopener" style="display:none" title="open in new window" aria-label="open in new window" data-icon="external" data-icon-size="14"></a><button type="button" class="pvtog" id="lbNet" title="允许页面联网（默认关闭）" aria-label="允许页面联网" aria-pressed="false" hidden>online</button><button type="button" class="pvtog" id="lbHosting" title="复制公开链接（未发布则发布）" aria-label="复制公开链接" hidden>hosting</button><button type="button" class="pvtog" id="lbShare" title="为当前文件创建链接" aria-label="为当前文件创建链接" hidden>link</button></span>
        </div>
        <div class="pv" id="pv" hidden>
        <div id="pvBody" tabindex="-1"></div>
        </div>
        <div class="dirty-bar" id="pvDirty" hidden>
          <span>unsaved changes</span>
          <span class="r"><button type="button" class="b q" id="pvDiscard">discard</button><button type="button" class="b" id="pvSave">save</button></span>
        </div>
        <div class="pvfoot">
          <span class="pvinfo" id="pvInfo" hidden></span>
          <div class="sp pvacts" id="pvActs" role="group" aria-label="预览操作" hidden>
            <button type="button" class="pvi" id="lbEdit" title="edit" aria-label="edit" data-icon="edit" data-icon-size="16" hidden></button>
            <a class="pvi" id="lbDl" href="#" download title="download" aria-label="download" data-icon="download" data-icon-size="16"></a>
            <button type="button" class="pvi" id="lbPrev" title="previous" aria-label="previous" data-icon="chevron-left" data-icon-size="16"></button>
            <button type="button" class="pvi" id="lbNext" title="next" aria-label="next" data-icon="chevron-right" data-icon-size="16"></button>
            <button type="button" class="pvi" id="lbFull" title="fullscreen" aria-label="fullscreen" data-icon="expand" data-icon-size="16" aria-pressed="false"></button>
            <button type="button" class="pvi" id="lbClose" title="close" aria-label="close" data-icon="close" data-icon-size="16"></button>
          </div>
        </div>
      </aside>
      <aside class="util-pane" id="utilPane" hidden>
        <div class="util-head">
          <span class="t">utility</span>
          <div class="util-tabs">
            <button type="button" class="ut on" data-util="share">link</button>
            <button type="button" class="ut" data-util="hosting">hosting</button>
            <button type="button" class="ut" data-util="history" hidden>history</button>
          </div>
          <button type="button" class="x" id="utilClose" aria-label="close" title="close">×</button>
        </div>
<!-- 分享创建 = auth 壳终端弹层；同窗切换创建/结果态-->
<div class="modal" id="shareOv">
  <div class="mbox sharemb">
    <header class="smtb">
      
      <span class="smpath">peekserver@local:~/$ <span class="lmode"><span id="linkModeSend" class="on">send</span><span class="lsep">/</span><span id="linkModeRecv">receive</span></span></span>
    </header>
    <div class="smcmd" id="shareCmd"></div>
    <div class="smbody">
      <div class="smstat" id="shareSelStat"><span><span id="shareSelLabel">selected</span> <b id="shareSelN">0</b></span><span class="r" id="shareCreateStatus">__SHARE_STATUS__</span></div>
      <div class="smstat" id="shareTargetRow" hidden><span>receive into <b id="shareTargetName"></b></span><span class="r">upload only</span></div>
      <div class="smlist" id="shareSel"></div>
      <div class="smres" id="shareResult" hidden>
        <div class="smrgrid" id="shareRGrid">
          <div class="smrfields">
            <div class="smkv"><span>link</span><span class="smurl" id="shareLink"></span></div>
            <div class="smkv"><span>expires</span><b id="shareExpOut"></b></div>
            <div class="smkv" id="shareCapRow" hidden><span>capacity</span><b id="shareCapOut"></b></div>
          </div>
          <div class="smqr" id="shareQrRow" hidden><img id="shareQr" width="132" height="132" alt="link QR code"><span class="smqrnote" id="shareQrNote" hidden>// localhost link - open via LAN address to scan</span></div>
        </div>
      </div>
    </div>
    <footer class="smft">
      <span id="shareFoot">selected 0 files</span>
      <span class="sp">
        <button type="button" class="b q" data-close="shareOv">close</button>
        <button type="button" class="b" id="shareCopyCurl" title="复制 curl 命令（发给对方执行）" hidden>copy curl</button>
        <button type="button" class="b" id="shareCopy" title="复制链接" hidden>copy link</button>
        <button type="button" class="b p" id="shareCreate">create</button>
      </span>
    </footer>
  </div>
</div>
<!-- hosting 发布弹层；复用分享创建弹层的终端样式-->
<div class="modal" id="hostingOv">
  <div class="mbox sharemb">
    <header class="smtb">
      
      <span class="smpath">peekserver@local:~/$ <span class="lmode"><span class="on">hosting</span></span></span>
    </header>
    <div class="smcmd" id="hostingCmd"><span class="p">$</span> peekserver link hosting
      <span class="grp"><span class="flg">--traffic</span><button type="button" class="tok val" id="hostingTrafficTok" title="切换流量上限（全局，作用于所有托管条目）" aria-label="切换流量上限"><b id="hostingTrafficText">off</b></button></span>
      <span class="hosting-cmd-paths" id="hostingCmdPaths"></span>
    </div>
    <div class="smbody">
      <div class="smstat"><span>selected <b id="hostingSelN">0</b></span><span class="r">public · global cap</span></div>
      <div class="smlist" id="hostingSel"></div>
    </div>
    <footer class="smft">
      <span id="hostingFoot">selected 0</span>
      <span class="sp">
        <button type="button" class="b q" data-close="hostingOv">cancel</button>
        <button type="button" class="b p" id="hostingCreate">publish</button>
      </span>
    </footer>
  </div>
</div>
<div class="modal" id="shareHistoryOv">
  <div class="mbox sharemb">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span><span id="shareHistoryTitle">history</span><button type="button" class="mx" data-close="shareHistoryOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="smbody"><div class="smlist" id="shareHistoryList"></div></div>
    <div class="smft"><span id="shareHistoryFoot"></span><span class="sp"><button type="button" class="b q" id="shareHistoryClear">clear all</button><button type="button" class="b" data-close="shareHistoryOv">close</button></span></div>
  </div>
</div>
      </aside>
      </main>
    </div>
  </div>
</div>

<form id="zipForm" method="post" action="__BASE__/zip" target="zipSink" hidden></form>
<iframe id="zipSink" name="zipSink" title="批量下载" style="display:none"></iframe>

<div class="scrim mask" id="scrim"></div>

<aside class="xsheet" id="xsheet" role="dialog" aria-modal="true" aria-label="文件详情">
  <div class="xh"><b id="xname"></b><button type="button" class="x" id="xclose" data-close="xsheet" aria-label="收起" data-icon="close" data-icon-size="14"></button></div>
  <p class="xmeta" id="xmeta"></p>
  <p class="xpath" id="xpath"></p>
  <div class="xacts" id="xacts">
    <button type="button" class="xb p" id="xopen" data-close="xsheet">preview</button>
    <a class="xb" id="xdl" href="#" download>download</a>
    <button type="button" class="xb p" id="xenter" data-close="xsheet">enter</button>
  </div>
</aside>

<div class="modal" id="closeOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>关闭预览服务？<button type="button" class="mx" data-close="closeOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">关闭后本链接立即失效，预览服务停止；文件本身不受影响，需要时可重新预览。</div>
    <div class="mft"><button type="button" class="b q" data-close="closeOv">取消</button><button type="button" class="b danger" id="closeOk">确认关闭</button></div>
  </div>
</div>

<!-- 分享接收方的退出/撤销确认；文案与动作由 allow_revoke 决定-->
<div class="modal" id="shareCloseOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span><span id="shareCloseTitle">结束分享？</span><button type="button" class="mx" data-close="shareCloseOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd" id="shareCloseBody"></div>
    <div class="mft"><button type="button" class="b q" data-close="shareCloseOv">cancel</button><button type="button" class="b danger" id="shareCloseOk">end</button></div>
  </div>
</div>

<!-- 分享编辑历史（版本/恢复/删除）-->
<!-- A1 旧浏览器数据（peek-plugin-storage）一次性导入；旧库保留不删-->
<div class="modal" id="pluginImportOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>导入 v1 数据？<button type="button" class="mx" data-close="pluginImportOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">发现 <b id="pluginImportN">0</b> 条旧版浏览器数据，导入当前插件的服务端存储。</div>
    <div class="mft"><button type="button" class="b q" id="pluginImportLater">later</button><button type="button" class="b p" id="pluginImportOk">import</button></div>
  </div>
</div>

<!-- 确认按钮用 form 属性直接提交顶栏隐藏的 logout 表单（CSRF 随表单提交，不新增监听器）-->
<div class="modal" id="logoutOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>退出登录？<button type="button" class="mx" data-close="logoutOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将结束 <b id="logoutWho">当前账号</b> 的会话并返回登录页。</div>
    <div class="mft"><button type="button" class="b q" data-close="logoutOv">cancel</button><button type="submit" class="b p" id="logoutOk" form="logoutForm">logout</button></div>
  </div>
</div>

<div class="modal" id="delOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>移到回收站？<button type="button" class="mx" data-close="delOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将把选中的 <b id="delN">0</b> 项移到回收站。</div>
    <div class="mft"><button type="button" class="b q" data-close="delOv">cancel</button><button type="button" class="b danger" id="delOk">confirm</button></div>
  </div>
</div>

<div class="modal" id="emptyOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>empty trash?<button type="button" class="mx" data-close="emptyOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将永久删除 <b id="emptyN">0</b> 项<span id="emptyRoots"></span>，<b>不可恢复</b>。</div>
    <div class="mft"><button type="button" class="b q" data-close="emptyOv">cancel</button><button type="button" class="b danger" id="emptyOk">empty</button></div>
  </div>
</div>

<div class="modal" id="shareDelOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>revoke link?<button type="button" class="mx" data-close="shareDelOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将停用 <b id="shareDelName"></b> 的链接；已拿到链接的人也无法再访问。</div>
    <div class="mft"><button type="button" class="b q" data-close="shareDelOv">cancel</button><button type="button" class="b danger" id="shareDelOk">revoke</button></div>
  </div>
</div>

<div class="modal" id="shareRegenOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>regenerate link?<button type="button" class="mx" data-close="shareRegenOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将换一个新链接；<b>旧链接立即失效</b>，需要重新发送。到期时间不变。</div>
    <div class="mft"><button type="button" class="b q" data-close="shareRegenOv">cancel</button><button type="button" class="b p" id="shareRegenOk">regenerate</button></div>
  </div>
</div>

<div class="modal" id="shareCleanOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>clean links?<button type="button" class="mx" data-close="shareCleanOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将删除 <b id="shareCleanN">0</b> 条已停用/过期记录；链接变为 404，<b>文件不受影响</b>。</div>
    <div class="mft"><button type="button" class="b q" data-close="shareCleanOv">cancel</button><button type="button" class="b danger" id="shareCleanOk">clean</button></div>
  </div>
</div>

<!-- edited 归档的批量清理；删除 revision，不碰当前文件-->
<div class="modal" id="editDelOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>delete revisions?<button type="button" class="mx" data-close="editDelOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd">将永久删除 <b id="editDelN">0</b> 个文件的全部编辑归档；<b>文件本身不受影响</b>。</div>
    <div class="mft"><button type="button" class="b q" data-close="editDelOv">cancel</button><button type="button" class="b danger" id="editDelOk">delete</button></div>
  </div>
</div>

<!-- 上传同名冲突——默认 rename；overwrite 会把旧文件移到回收站-->
<div class="modal" id="conflictOv">
  <div class="mbox">
    <div class="mhd"><span class="mhd-mark" aria-hidden="true"></span>同名文件已存在<button type="button" class="mx" data-close="conflictOv" aria-label="关闭" title="关闭">×</button></div>
    <div class="mbd"><b id="conflictName"></b> 已存在。</div>
    <div class="conflict-hint">overwrite：旧文件移到回收站</div>
    <label class="conflict-all" title="本次上传余下的同名冲突都按这个选择处理"><input type="checkbox" class="cbx" id="conflictAll"> 应用到全部</label>
    <div class="mft">
      <button type="button" class="b q" data-close="conflictOv" title="取消本次上传" aria-label="取消本次上传">cancel</button>
      <button type="button" class="b" data-conflict="skip" title="跳过这个文件，不上传" aria-label="跳过这个文件，不上传">skip</button>
      <button type="button" class="b" data-conflict="rename" title="自动改名后上传" aria-label="自动改名后上传">rename</button>
      <button type="button" class="b danger" data-conflict="overwrite" title="覆盖旧文件；旧文件移到回收站，可在 trash 恢复" aria-label="覆盖旧文件；旧文件移到回收站，可在 trash 恢复">overwrite</button>
    </div>
  </div>
</div>

<div class="dropzone" id="dropZone" hidden><div class="dz-box">松开以上传文件或文件夹到当前目录</div></div>

<div class="toast" id="toast" role="status" aria-live="polite"></div>

<noscript>
  <div class="ns">
    <h2>全部文件（未启用 JavaScript 的兜底清单）</h2>
    <ul>__NOSCRIPT__</ul>
  </div>
</noscript>

<script nonce="__CSP_NONCE__">
window.DS_FILES=__FILES__;
window.DS_ROOTS=__ROOTS__;
window.DS_DIRS=__DIRS__;
window.DS_TOKEN='__TOKEN__';
window.DS_BASE='__BASE__';
window.DS_SERVICE=__SERVICE__;
window.DS_UPLOAD=__UPLOAD__;
window.DS_SHOW_HIDDEN=__SHOW_HIDDEN__;
window.DS_ROOT_NAMES=__ROOT_NAMES__;
window.DS_ROOT_IDS=__ROOT_IDS__;
window.DS_ROOT_READONLY=__ROOT_READONLY__;
window.DS_RECV_VIEW=__RECV_VIEW__;
window.DS_RECV_CAP=__RECV_CAP__;
window.DS_RECV_BYTES=__RECV_BYTES__;
window.DS_RECV_FILES=__RECV_FILES__;
window.DS_TRASH_COUNT=__TRASH_COUNT__;
window.DS_TRASH_RETENTION=__TRASH_RETENTION__;
window.DS_TRASH_RETENTION_SRC='__TRASH_RETENTION_SRC__';
window.DS_SHARE_COUNT=__SHARE_COUNT__;
window.DS_HOSTING_COUNT=__HOSTING_COUNT__;
window.DS_HOSTING_CAP=__HOSTING_CAP__;
window.DS_PLUGINS=__PLUGINS__;
window.DS_SHARE_VIEW=__SHARE_VIEW__;
window.DS_HOST_VIEW=__HOST_VIEW__;
window.DS_SHARE_ALLOW_EDIT=__SHARE_ALLOW_EDIT__;
window.DS_SHARE_EDIT_BYTES=__SHARE_EDIT_BYTES__;
window.DS_SHARE_EDIT_CAP=__SHARE_EDIT_CAP__;
window.DS_EDITED_COUNT=__EDITED_COUNT__;
window.DS_SHARE_TTL=__SHARE_TTL__;
window.DS_CSRF='__CSRF__';
window.DS_EPOCH='__EPOCH__';
window.DS_WATCH_SIG='__WATCH_SIG__';
window.DS_USER='__USERNAME__';
(function(){
"use strict";
var F=window.DS_FILES||[],ROOTS=window.DS_ROOTS||[];
var BASE=window.DS_BASE||"",SERVICE=!!window.DS_SERVICE,SERVE_UPLOAD=!!window.DS_UPLOAD,ROOT_NAMES=window.DS_ROOT_NAMES||{},ROOT_IDS=window.DS_ROOT_IDS||{};
var EPOCH=window.DS_EPOCH||"";   /* 0.41.1：索引代数；写请求带上，服务端重建后旧页面返回 409*/
var TRASH_COUNT=parseInt(window.DS_TRASH_COUNT||"0",10)||0,TRASH_TOTAL=TRASH_COUNT;
var TRASH_MATCHED=0;   /* 服务端分页/搜索*/
var TRASH_RETENTION=parseInt(window.DS_TRASH_RETENTION||"0",10)||0;
/* 来源三态 ui/config/default；CFG 是 config 回退值，reset 用*/
var TRASH_RETENTION_SRC=window.DS_TRASH_RETENTION_SRC||"default";
/* 保留期只看「一段时间」，UI 提供四挡点击循环；config 仍可写任意 0-365*/
var RET_STOPS=[0,30,180,365];
var TRASH_VIEW=false,TRASH_ITEMS=[],CLIP=null;
var SHARE_COUNT=parseInt(window.DS_SHARE_COUNT||"0",10)||0;
var HOSTING_COUNT=parseInt(window.DS_HOSTING_COUNT||"0",10)||0;
var HOSTING_CAP=parseInt(window.DS_HOSTING_CAP||"0",10)||0;
var HOSTING_VIEW=false,HOSTING_ITEMS=[],HOSTING_TOTAL=0;
/* app 插件是独立 origin 的静态服务；主站只登记入口并用 iframe 打开。*/
var PLUGINS=Array.isArray(window.DS_PLUGINS)?window.DS_PLUGINS:[];
var PLUGIN_VIEW="";
function pluginById(id){
  for(var i=0;i<PLUGINS.length;i++){if(PLUGINS[i]&&PLUGINS[i].id===id)return PLUGINS[i];}
  return null;
}
/* static path 插件的 storage bridge。只认当前 iframe 的 contentWindow；
   存储走主壳同源的 /api/plugins/<id>/storage（A2 服务端 SQLite），不再用浏览器 IndexedDB。
   插件仍只拿到 get/getAll/put/delete/clear/batch，不认识 HTTP/CSRF/session。*/
var PLUGIN_BRIDGE=(function(){
  var port=null,pid="",theme="light",launch="";
  function b64ToBlob(b64,type){
    var bin=atob(b64||""),len=bin.length,arr=new Uint8Array(len);
    for(var i=0;i<len;i++)arr[i]=bin.charCodeAt(i);
    return new Blob([arr],{type:type||"application/octet-stream"});
  }
  var BLOB_CHUNK=8*1024*1024;
  function apiUrl(target,suffix){
    return "/api/plugins/"+encodeURIComponent(target)+suffix;
  }
  function fetchJSON(url,opts){
    return fetch(url,opts).then(function(resp){
      return resp.json().catch(function(){return {};}).then(function(j){
        if(!resp.ok||!j||j.success===false){
          var err=new Error((j&&j.error)||("插件请求失败 HTTP "+resp.status));
          err.code=(j&&j.code)||"";err.status=resp.status;throw err;
        }
        return j;
      });
    });
  }
  function uploadHeaders(extra){
    var h={"X-CSRF-Token":window.DS_CSRF||""};
    Object.keys(extra||{}).forEach(function(k){h[k]=extra[k];});
    return h;
  }
  function postBlobOnce(target,blob,type){
    return fetchJSON(apiUrl(target,"/blob"),{
      method:"POST",credentials:"same-origin",
      headers:uploadHeaders({"Content-Type":type}),body:blob
    });
  }
  /* 超过 CHUNK 的 Blob 走分片会话；断线时用 queryOffset 续传。
     测试可用 window.PEEK_BLOB_CHUNK 调小块大小（内部调试钩子，不写文档契约）。*/
  function uploadBlobChunked(target,blob,type,chunk){
    var uid="",off=0,size=blob.size,retries=0;
    function sessionPath(suffix){
      return "/blob/session/"+encodeURIComponent(uid)+(suffix||"");
    }
    function queryOffset(){
      return fetchJSON(apiUrl(target,sessionPath("")),
        {credentials:"same-origin",cache:"no-store"}
      ).then(function(j){return j.offset;});
    }
    function cancel(){
      return fetch(apiUrl(target,sessionPath("/cancel")),{
        method:"POST",credentials:"same-origin",
        headers:uploadHeaders({"Content-Type":"application/json"}),body:"{}"
      }).catch(function(){});
    }
    function send(start){
      var end=Math.min(size,start+chunk)-1;
      return fetchJSON(apiUrl(target,sessionPath("")),{
        method:"POST",credentials:"same-origin",
        headers:uploadHeaders({
          "Content-Type":"application/octet-stream",
          "Content-Range":"bytes "+start+"-"+end+"/"+size
        }),
        body:blob.slice(start,end+1)
      }).then(function(j){return j.offset;});
    }
    function loop(){
      if(off>=size){
        return fetchJSON(apiUrl(target,sessionPath("/complete")),{
          method:"POST",credentials:"same-origin",
          headers:uploadHeaders({"Content-Type":"application/json"}),body:"{}"
        });
      }
      return send(off).then(function(next){
        off=next;retries=0;return loop();
      },function(err){
        var retryable=!err.status||err.status>=500;
        if(retryable&&retries++<2){
          return queryOffset().then(function(n){off=n;return loop();});
        }
        if(err.status===409&&err.code==="offset"){
          return queryOffset().then(function(n){off=n;return loop();});
        }
        return cancel().then(function(){throw err;},function(){throw err;});
      });
    }
    return fetchJSON(apiUrl(target,"/blob/session"),{
      method:"POST",credentials:"same-origin",
      headers:uploadHeaders({"Content-Type":"application/json"}),
      body:JSON.stringify({size:size,type:type})
    }).then(function(j){
      uid=j.upload_id;off=j.offset||0;return loop();
    });
  }
  function uploadBlobAs(target,blob){
    if(!target)return Promise.reject(new Error("bridge not ready"));
    var type=blob.type||"application/octet-stream";
    var chunk=parseInt(window.PEEK_BLOB_CHUNK||"0",10);
    if(!(chunk>0))chunk=BLOB_CHUNK;
    if(blob.size<=chunk)return postBlobOnce(target,blob,type);
    return uploadBlobChunked(target,blob,type,chunk);
  }
  function uploadBlob(blob){return uploadBlobAs(pid,blob);}
  function encodeFor(target,v){
    if(v instanceof Blob){
      /* 大附件不再 base64 内嵌；先上传 blob，值里只留引用。*/
      return uploadBlobAs(target,v).then(function(j){
        return {__peek_blob_ref__:{id:j.id,type:j.type||v.type||"application/octet-stream",
                                   size:j.size}};
      });
    }
    if(Array.isArray(v)){
      return Promise.all(v.map(function(x){return encodeFor(target,x);}));
    }
    if(v&&typeof v==="object"){
      var ks=Object.keys(v);
      return Promise.all(ks.map(function(k){
        return encodeFor(target,v[k]);
      })).then(function(vals){
        var out={};ks.forEach(function(k,i){out[k]=vals[i];});return out;
      });
    }
    return Promise.resolve(v);
  }
  function encode(v){return encodeFor(pid,v);}
  function decodeAsync(v){
    if(v&&typeof v==="object"){
      if(v.__peek_blob_ref__&&typeof v.__peek_blob_ref__==="object"){
        var ref=v.__peek_blob_ref__;
        if(!ref.id)return Promise.reject(new Error("blob 引用无效"));
        return fetch("/api/plugins/"+encodeURIComponent(pid)+"/blob/"
                     +encodeURIComponent(ref.id),
                     {credentials:"same-origin",cache:"no-store"}).then(function(resp){
          if(!resp.ok)throw new Error("blob 读取失败 HTTP "+resp.status);
          return resp.blob();
        }).then(function(b){
          return new Blob([b],{type:ref.type||b.type||"application/octet-stream"});
        });
      }
      if(v.__peek_blob__&&typeof v.__peek_blob__==="object"){
        return Promise.resolve(b64ToBlob(v.__peek_blob__.b64,v.__peek_blob__.type));
      }
      if(Array.isArray(v))return Promise.all(v.map(decodeAsync));
      var ks=Object.keys(v);
      return Promise.all(ks.map(function(k){return decodeAsync(v[k]);}))
        .then(function(vals){
          var out={};ks.forEach(function(k,i){out[k]=vals[i];});return out;
        });
    }
    return Promise.resolve(v);
  }
  function apiFor(target,op,args){
    if(!target)return Promise.reject(new Error("bridge not ready"));
    var body={op:op};
    Object.keys(args||{}).forEach(function(k){body[k]=args[k];});
    return fetchJSON(apiUrl(target,"/storage"),{
      method:"POST",credentials:"same-origin",
      headers:{"Content-Type":"application/json",
               "X-CSRF-Token":window.DS_CSRF||""},
      body:JSON.stringify(body)
    });
  }
  function api(op,args){return apiFor(pid,op,args);}
  function keyOf(a){
    return a.key!==undefined?a.key:(a.value&&a.value.id);
  }
  function prepBatch(op){
    if(!op||!op.op||!op.store)return Promise.reject(new Error("bad batch op"));
    if(op.op==="put"){
      var key=keyOf(op);
      if(key===undefined||key===null)return Promise.reject(new Error("missing key"));
      return encode(op.value===undefined?null:op.value).then(function(v){
        return {op:"put",store:op.store,key:key,value:v};
      });
    }
    if(op.op==="delete"){
      if(op.key===undefined||op.key===null)return Promise.reject(new Error("missing key"));
      return Promise.resolve({op:"delete",store:op.store,key:op.key});
    }
    if(op.op==="clear")return Promise.resolve({op:"clear",store:op.store});
    return Promise.reject(new Error("unknown op"));
  }
  function getAllPages(store){
    var out=[];
    function page(cursor){
      var args={store:store,limit:50};
      if(cursor)args.cursor=cursor;
      return api("getAll",args).then(function(j){
        var vs=j.values||[];
        for(var i=0;i<vs.length;i++)out.push(vs[i]);
        return j.next?page(j.next):Promise.all(out.map(decodeAsync));
      });
    }
    return page("");
  }
  function handle(m){
    var a=m.args||{};
    switch(m.op){
      case "get":
        return api("get",{store:a.store,key:a.key}).then(function(j){
          return j.found?decodeAsync(j.value):undefined;
        });
      case "getAll":
        /* 服务端按 key 游标分页；插件侧 getAll 接口不变。*/
        return getAllPages(a.store);
      case "put":{
        var key=keyOf(a);
        if(key===undefined||key===null)return Promise.reject(new Error("missing key"));
        return encode(a.value===undefined?null:a.value).then(function(v){
          return api("put",{store:a.store,key:key,value:v});
        }).then(function(){return undefined;});
      }
      case "delete":
        return api("delete",{store:a.store,key:a.key}).then(function(){return undefined;});
      case "clear":
        return api("clear",{store:a.store}).then(function(){return undefined;});
      case "batch":
        if(!Array.isArray(a.ops)||a.ops.length>1000){
          return Promise.reject(new Error("bad batch"));
        }
        return Promise.all(a.ops.map(prepBatch)).then(function(ops){
          return api("batch",{ops:ops});
        }).then(function(){return undefined;});
      default:return Promise.reject(new Error("unknown op"));
    }
  }
  function onMessage(ev){
    var m=ev.data;
    if(!m||m.t!=="req")return;
    var id=m.id;
    Promise.resolve().then(function(){return handle(m);}).then(function(value){
      if(port)port.postMessage({t:"res",id:id,ok:true,value:value});
    },function(err){
      if(port)port.postMessage({t:"res",id:id,ok:false,error:String(err&&err.message||err)});
    });
  }
  function setTheme(next){
    theme=next==="dark"?"dark":"light";
    if(port){try{port.postMessage({t:"theme",theme:theme});}catch(e){}}
    pushAccent();
  }
  /* 只推当前主题下已解析的 accent 值；插件自己用 color-mix 推导 surface。*/
  function accentPayload(){
    var cs=getComputedStyle(document.documentElement);
    return {name:document.documentElement.dataset.accent||"green",
            accent:(cs.getPropertyValue("--color-accent")||"").trim()};
  }
  function pushAccent(){
    if(!port)return;
    /* 强制一次样式重算，确保 dataset.accent 刚落时读到的是新值。*/
    void document.documentElement.offsetWidth;
    var a=accentPayload();
    if(!a.accent)return;
    try{port.postMessage({t:"accent",accent:a.accent,name:a.name});}catch(e){}
  }
  function accept(ev,pluginId){
    if(!ev.data||ev.data.peek!==1||ev.data.kind!=="hello")return false;
    /* hello 必须带回本次 iframe URL 的 launch nonce；第三方文档被导航进来
       后拿不到 nonce，不能接管 bridge。*/
    if(!launch||ev.data.launch!==launch)return false;
    /* 每个插件视图只接受一次 hello。*/
    if(port)return false;
    reset();
    pid=pluginId;
    var ch=new MessageChannel();
    port=ch.port1;port.onmessage=onMessage;
    ev.source.postMessage({peek:1,kind:"ready"},"*",[ch.port2]);
    setTheme(document.documentElement.dataset.theme);
    return true;
  }
  function reset(){
    if(port){try{port.close();}catch(e){}}
    port=null;pid="";launch="";
  }
  function setLaunch(nonce){
    launch=nonce||"";
  }
  return {accept:accept,reset:reset,setTheme:setTheme,setAccent:pushAccent,
          setLaunch:setLaunch,apiFor:apiFor,uploadBlobAs:uploadBlobAs,
          encodeFor:encodeFor};
})();
window.addEventListener("message",function(e){
  var p=pluginById(PLUGIN_VIEW),fr=$("pluginFrame");
  if(!p||p.origin_kind!=="path"||!fr||e.source!==fr.contentWindow)return;
  PLUGIN_BRIDGE.accept(e,p.id);
});
/* 任何入口改 data-accent 都推给已打开的插件；不依赖命令层实现。*/
(function(){
  if(typeof MutationObserver==="undefined")return;
  var last=document.documentElement.dataset.accent||"";
  new MutationObserver(function(){
    var cur=document.documentElement.dataset.accent||"";
    if(cur===last)return;
    last=cur;
    /* 下一拍再读 computed accent，避免拿到切换前的值（rAF 在后台页会被节流）。*/
    setTimeout(function(){
      if(typeof PLUGIN_BRIDGE!=="undefined"&&PLUGIN_BRIDGE.setAccent)
        PLUGIN_BRIDGE.setAccent();
    },0);
  }).observe(document.documentElement,{attributes:true,attributeFilter:["data-accent"]});
})();
var SHARES_VIEW=false,SHARE_ITEMS=[],SHARE_PICK=[],SHARE_MADE=null,SHARE_BUSY=false;
var SHARE_VIEW=!!window.DS_SHARE_VIEW,SHARE_TTL=parseInt(window.DS_SHARE_TTL||"0",10)||0;
var HOST_VIEW=!!window.DS_HOST_VIEW;
var ROOT_RO=window.DS_ROOT_READONLY||{};
var RECV_VIEW=!!window.DS_RECV_VIEW,RECV_CAP=parseInt(window.DS_RECV_CAP||"0",10)||0;
var RECV_BYTES=parseInt(window.DS_RECV_BYTES||"0",10)||0,RECV_FILES=parseInt(window.DS_RECV_FILES||"0",10)||0;
var RECV_SEQ=0;
var SHARE_ALLOW_EDIT=!!window.DS_SHARE_ALLOW_EDIT;
var SHARE_EDIT_BYTES=parseInt(window.DS_SHARE_EDIT_BYTES||"0",10)||0;
var SHARE_EDIT_CAP=parseInt(window.DS_SHARE_EDIT_CAP||"0",10)||0;
var EDITED_VIEW=false,EDITED_COUNT=parseInt(window.DS_EDITED_COUNT||"0",10)||0,EDITED_ITEMS=[];
/* SYSTEM 与 DIR 共用树形交互；shares 下的 edited 默认展开（保留旧入口可见性）。*/
var SYS_OPEN={shares:1};
/* 创建分享的命令行状态（与接收页的 SHARE_TTL/ALLOW_REVOKE 分开命名）*/
var SHARE_TTLS=[3600,21600,86400,604800];
/* CLI 与 Web 统一短单位 1h/6h/24h/7d（不再用 hours/days 全称）*/
var SHARE_TTL_SHORT={3600:"1h",21600:"6h",86400:"24h",604800:"7d"};
function shareTtlLabel(ttl){return SHARE_TTL_SHORT[ttl]||"24h";}
var MAKE_TTL=86400,MAKE_EDIT_LIMIT=0;
var MAKE_MODE="send",MAKE_TARGET=null,MAKE_SIZE_GB=8,MAKE_SPEED_MB=0;
var CSRF=window.DS_CSRF||"",USER=window.DS_USER||"",SHOW_HIDDEN=!!window.DS_SHOW_HIDDEN;
/* 目录导航：DIRS 是服务端**已发布**的目录条目（含 id 与直接子项数），
   LOADED 记录哪些目录的子项已拉取过；更深层用 `/<token>/ls/<id>` 按需拉。*/
var DIRS=window.DS_DIRS||[],LOADED={};
var $=function(id){return document.getElementById(id);};
function rootLabel(r){return ROOT_NAMES[r]||("~/"+((r||"").split("/").pop()||r||""));}
function disp(p){for(var i=0;i<ROOTS.length;i++){var r=ROOTS[i];
  if(p===r)return ROOT_NAMES[r]||r;
  if(p&&p.indexOf(r+"/")===0)return (ROOT_NAMES[r]||r)+p.slice(r.length);}return p||"";}
/* Web 命令里的路径只显示“根名/相对路径”，不暴露根的上级目录；空格等走 shell 引号*/
function shellArg(s){s=String(s==null?"":s);
  if(/^[A-Za-z0-9_@%+=:,./-]+$/.test(s))return s;
  return "'"+s.replace(/'/g,"'\\''")+"'";}
if(SERVICE){var _ttl=$("ttl");if(_ttl)_ttl.style.display="none";}
if(!SERVICE){var _ub=$("uploadBtn");if(_ub)_ub.style.display="none";}
var LS={view:"ds-preview-mode",sort:"ds-preview-sort",theme:"peek-theme",size:"ds-preview-size",side:"ds-preview-side"};
var TYPES=[["","all"],["img","image"],["txt","text"],["html","html"],["video","video"],
  ["audio","audio"],["disk","disk"],["other","other"]];
var SORT_DEFAULT={name:"asc",type:"asc",size:"desc",mtime:"desc"};
var UP={busy:false,queue:[],idx:0,xhr:null,loaded:0,total:0,speed:0,lastT:0,lastB:0,timer:null,dir:"",strategy:null,oneStrategy:null,waiting:false,ok:0,skip:0,recv:false,folder:false,batch:false};
var BATCH=null;   /* 文件夹整批预检后的冲突策略等待态*/
var ZIP={busy:false};   /* 文件夹打包的 busy 状态（不确定动画，无百分比）*/
/* 移动/复制的轻量操作态。busy 立即设置，visible 延迟 150ms 才显示，避免同盘快路径闪烁。*/
var MOV={busy:false,visible:false,ctrl:null,timer:null,label:"moving",n:0,
         job:null,poll:null,kind:null,total:0,done:0,resumed:false};
/* 左侧 DIR 树的展开状态（path -> 0/1）。未显式设置时，当前目录的祖先默认展开。*/
var EXPANDED={};
var SETS=[],FILTER_SETS_MAX=8;   /* 自定义筛选集*/
var state={view:"list",sort:{key:"name",dir:"asc"},filters:{q:"",type:"",dir:"",set:""},
           page:1,pageSize:100,selected:{},selectedDirs:{},qv:0};   /* qv：排序缓存失效*/
var PAGE_SIZES=[100,300,500,1000];   /* 每页条数循环；50 退役*/
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&;"}[c];});}
function typeName(t){return t==="img"?"image":(t==="txt"?"text":(t==="html"?"html":
  (t==="video"?"video":(t==="audio"?"audio":(t==="disk"?"disk":"other")))));}
function fmt(b){b=b||0;if(b<1024)return b+"B";var u=["K","M","G","T"],i=-1;
  do{b/=1024;i++;}while(b>=1024&&i<u.length-1);return (b<10?b.toFixed(1):Math.round(b))+u[i];}
function fmtRel(mt){if(!mt)return "—";var d=Date.now()/1000-mt;if(d<60)return "now";
  if(d<3600)return Math.floor(d/60)+"m";if(d<86400)return Math.floor(d/3600)+"h";
  if(d<86400*30)return Math.floor(d/86400)+"d";return Math.floor(d/86400/30)+"mo";}
function pad(x){return (x<10?"0":"")+x;}
function fmtTime(mt){if(!mt)return "";var d=new Date(mt*1000);
  return d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+" "+pad(d.getHours())+":"+pad(d.getMinutes());}
function fileIdx(k){for(var i=0;i<F.length;i++){if(F[i].k===k)return i;}return -1;}
function byKey(k){var i=fileIdx(k);return i<0?null:F[i];}
function nKeys(o){return Object.keys(o).length;}
function lsGet(k){try{return localStorage.getItem(k);}catch(e){return null;}}
function lsSet(k,v){try{localStorage.setItem(k,v);}catch(e){}}
function toast(m){var t=$("toast");t.textContent=m;t.classList.add("show");clearTimeout(toast._t);
  toast._t=setTimeout(function(){t.classList.remove("show");},2400);}
function el(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e;}
/* 预览形态（灯箱 iframe 内是**用户自己的文档**）的根滚动条：同源时注入同款样式*/
var SB_CSS="__SB_CSS__";
__SB_JS__

/* ---------- 过滤 / 排序（单一管线，//） ----------*/
function match(x,q,t,d){
  if(q&&x.n.toLowerCase().indexOf(q)<0)return false;
  if(t&&x.t!==t)return false;
  if(d&&x.dir!==d)return false;
  return true;
}
function inCwd(x){
  /* 当前"位置"：f.dir 为空 = 各服务根的**直属**文件（不是"所有已加载文件"，
     否则进入子目录再返回会看到一堆没有目录上下文的平铺文件）。*/
  if(state.filters.dir)return x.dir===state.filters.dir;
  return ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
}
function filtered(){var f=state.filters;return F.filter(function(x){
  return inCwd(x)&&match(x,f.q,f.type,f.dir)&&matchesSet(x,f.set);});}
/* 自定义筛选集——后缀（大小写不敏感，支持 .tar.gz）；未知/空 set 视为不过滤。*/
function setById(id){for(var i=0;i<SETS.length;i++){if(SETS[i].id===id)return SETS[i];}return null;}
function _matchSetName(name,s){
  var n=String(name||"").toLowerCase();
  for(var i=0;i<s.exts.length;i++){var e=s.exts[i];
    if(n.length>=e.length&&n.slice(n.length-e.length)===e)return true;}
  return false;}
function matchesSet(x,id){if(!id)return true;var s=setById(id);if(!s)return true;
  return _matchSetName(x.n,s);}
function loadFilterSets(){
  if(!SERVICE||SHARE_VIEW)return;
  fetch(BASE+"/settings/filter-sets",{cache:"no-store"}).then(function(r){return r.json();})
    .then(function(j){
      if(!j||!j.success)return;
      SETS=j.sets||[];FILTER_SETS_MAX=parseInt(j.max,10)||8;
      if(state.filters.set&&!setById(state.filters.set))state.filters.set="";
      render();}).catch(function(){});
}
/* 排序/比较：复用**同一个 `Intl.Collator`** 实例。逐次 `String.localeCompare(name,"zh",{numeric:true})`
   在 5000 文件规模下每次重排要构造/查表上千次，实测把筛选/排序拖到 ~135ms（量算）；
   复用 collator 后同一操作降到个位数毫秒级。*/
var COLL=(typeof Intl!=="undefined"&&Intl.Collator)?new Intl.Collator("zh",{numeric:true}):null;
function cmpStr(a,b){return COLL?COLL.compare(a,b):(a<b?-1:(a>b?1:0));}
function byName(x,y){return cmpStr(String(x.n),String(y.n));}
/* 排序结果按"筛选+排序"指纹缓存：翻页/选中/抽屉等操作不会重排 5000 条*/
var _sortKey=null,_sortRows=null;
function sorted(){
  var f=state.filters;
  var key=[f.q,f.type,f.set,f.dir,state.sort.key,state.sort.dir,state.qv].join("");
  if(key===_sortKey&&_sortRows)return _sortRows;
  var k=state.sort.key,d=state.sort.dir==="asc"?1:-1;
  _sortRows=filtered().sort(function(x,y){var p;
    if(k==="size")p=((x.s||0)-(y.s||0))*d;
    else if(k==="mtime")p=((x.mt||0)-(y.mt||0))*d;
    else if(k==="type")p=cmpStr(typeName(x.t),typeName(y.t))*d;
    else p=byName(x,y)*d;
    return p||byName(x,y);});
  _sortKey=key;return _sortRows;}
/* ---------- 目录导航（按需展开；客户端只传服务端发布过的目录 id） ----------*/
function rootOf(p){for(var i=0;i<ROOTS.length;i++){if(p===ROOTS[i]||p.indexOf(ROOTS[i]+"/")===0)return ROOTS[i];}return null;}
function dirById(id){for(var i=0;i<DIRS.length;i++){if(DIRS[i].id===id)return DIRS[i];}return null;}
/* rescan 的 /refresh 快照与进入目录的 /ls 可能互相覆盖；刷新后若当前在子目录，
   重新拉一次该目录，保证以 /ls 为准（根目录不需要）。*/
function _reloadCurrentDir(){
  var cur=state.filters.dir;
  if(!cur||rootOf(cur)===cur)return;
  var rec=dirById(dirIdByPath(cur));
  if(rec)loadDir(rec,function(){render();});
}
/* 多根时把根也做成 DIR 树节点；记录放进 DIRS 以复用 dirById/enterDir，
   dir 设为父目录，保证 visibleDirs() 不会把根混进内容区列表。*/
function syncRootRec(r){
  var id=ROOT_IDS[r];if(!id)return null;
  var rec=dirById(id),nf=0,nd=0,i;
  for(i=0;i<F.length;i++){if(F[i].dir===r)nf++;}
  for(i=0;i<DIRS.length;i++){if(DIRS[i].dir===r&&DIRS[i].id!==id)nd++;}
  if(!rec){rec={id:id,path:r,dir:parentOf(r),name:rootLabel(r)};DIRS.push(rec);}
  rec.name=rootLabel(r);rec.n=nf+nd;rec.sub=nd>0?1:0;
  return rec;
}
function visibleDirs(){
  var f=state.filters;
  /* 搜索/类型/筛选集都是"找文件"的维度，此时不混入目录条目。*/
  if(f.q||f.type||f.set)return [];
  return DIRS.filter(function(d){
    if(f.dir)return d.dir===f.dir;
    return ROOTS.length?ROOTS.indexOf(d.dir)>=0:false;
  }).sort(function(a,b){return cmpStr(a.name,b.name);});
}
function loadDir(d,cb){
  if(LOADED[d.id]){cb&&cb();return;}
  LOADED[d.id]=1;   /* 先置位：并发点击只发一次请求*/
  fetch(BASE+"/ls/"+encodeURIComponent(d.id)).then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){delete LOADED[d.id];toast("目录读取失败");return;}
    (j.files||[]).forEach(function(x){if(fileIdx(x.k)<0){x._lazy=1;F.push(x);}});
    (j.dirs||[]).forEach(function(nd){if(!dirById(nd.id))DIRS.push(nd);});
    state.qv++;                 /* 同上：集合变了，排序缓存必须失效*/
    render();cb&&cb();
  }).catch(function(){delete LOADED[d.id];toast("目录读取失败：无法连接预览服务");});
}
function parentOf(p){var i=String(p||"").lastIndexOf("/");return i>0?p.slice(0,i):"";}
function isExpanded(rec){
  if(Object.prototype.hasOwnProperty.call(EXPANDED,rec.path))return !!EXPANDED[rec.path];
  var cur=state.filters.dir;
  return !!(cur&&cur.indexOf(rec.path+"/")===0);   /* 当前目录的祖先默认展开*/
}
function expandAncestors(path){
  var parts=String(path||"").split("/");
  for(var i=parts.length-1;i>0;i--){var p=parts.slice(0,i).join("/");if(p)EXPANDED[p]=1;}
}
function toggleDir(rec,navigate){
  if(!rec)return;
  if(isExpanded(rec)){EXPANDED[rec.path]=0;render();return;}   /* 再点一次 = 收起*/
  EXPANDED[rec.path]=1;
  if(navigate){enterDir(rec.id);return;}
  if(LOADED[rec.id]){render();return;}
  loadDir(rec,function(){render();});
}
function enterDir(d){var rec=d&&d.id?d:dirById(d);if(!rec)return;
  endCmd();                                  /* 导航即取消未提交的命令*/
  clearSelection();                          /* 旧选择不可见，不随导航带入批量操作*/
  loadDir(rec,function(){state.filters.dir=rec.path;state.page=1;expandAncestors(rec.path);render();});}
function goUp(){
  var cur=state.filters.dir;if(!cur)return;
  endCmd();                                  /* 导航即取消未提交的命令*/
  clearSelection();                          /* 返回上级同样清空隐藏选择*/
  var r=rootOf(cur);
  var parts=cur.split("/");parts.pop();          /* 用 split 而非正则：避免 Python 转义告警*/
  state.filters.dir=(r&&cur!==r)?(parts.join("/")||r):"";
  state.page=1;render();
}

/* ---------- 渲染 ----------*/
/* 只记 plugin id（不记 launch token），刷新后由页面数据重新生成 iframe URL。*/
var PLUGIN_VIEW_LS="peek-plugin-view";
function _pluginViewSaved(){
  try{return sessionStorage.getItem(PLUGIN_VIEW_LS);}catch(e){return null;}
}
function _pluginViewRemember(id){
  try{
    if(id)sessionStorage.setItem(PLUGIN_VIEW_LS,id);
    else sessionStorage.removeItem(PLUGIN_VIEW_LS);
  }catch(e){}
}
/* app 插件视图。插件是独立 origin 的静态服务；这里只切 chrome + iframe。*/
function _pluginChrome(on){
  var mn=document.querySelector(".mn");
  if(mn)mn.classList.toggle("plugin-mode",!!on);
  document.documentElement.classList.toggle("plugin-mode",!!on);
}
function renderPluginView(){
  var p=pluginById(PLUGIN_VIEW);
  if(!p){closePlugin(false);return;}
  _pluginChrome(true);
  var host=$("pluginView"),fr=$("pluginFrame");
  if(host)host.hidden=false;
  if(fr){
    var sb="allow-scripts allow-forms allow-downloads allow-popups";
    if(fr.getAttribute("sandbox")!==sb)fr.setAttribute("sandbox",sb);
    if(fr.getAttribute("data-src")!==p.url){
      PLUGIN_BRIDGE.reset();
      var th=document.documentElement.dataset.theme==="dark"?"dark":"light";
      var nonce="";
      try{
        var buf=new Uint8Array(16);
        if(window.crypto&&crypto.getRandomValues)crypto.getRandomValues(buf);
        else for(var i=0;i<buf.length;i++)buf[i]=Math.floor(Math.random()*256);
        nonce=Array.prototype.map.call(buf,function(b){
          return ("0"+b.toString(16)).slice(-2);}).join("");
      }catch(e){nonce=String(Date.now())+Math.random().toString(16).slice(2);}
      PLUGIN_BRIDGE.setLaunch(nonce);
      var src=p.url+(p.url.indexOf("?")>=0?"&":"?")+"peek-theme="+encodeURIComponent(th)
        +"&peek-launch="+encodeURIComponent(nonce);
      fr.setAttribute("data-src",p.url);fr.src=src;
    }
  }
}
function openPlugin(id){
  var p=pluginById(id);if(!p)return;
  endCmd();
  if(PV_VIEW){if(!_pvCanLeave())return;closeLb(true);}
  TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;
  PLUGIN_VIEW=id;_pluginViewRemember(id);clearSelection();
  /* launch token 1h，长开页面/重开插件前先换新鲜 URL；失败则用旧 URL。*/
  var stale=!p.expires||(Date.now()/1000>(p.expires-120));
  if(stale){
    refreshPluginLaunch(p).then(function(){
      if(PLUGIN_VIEW===id)render();
    },function(){
      if(PLUGIN_VIEW===id)render();
    });
  }else{render();}
  maybeOfferLegacyImport(id);
}
function refreshPluginLaunch(p){
  if(!p||!p.id)return Promise.resolve(p);
  return fetch("/api/plugins/"+encodeURIComponent(p.id)+"/launch",
               {credentials:"same-origin",cache:"no-store"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(j&&j.success&&j.url){p.url=j.url;p.expires=j.expires||0;}
      return p;
    })
    .catch(function(){return p;});
}
function closePlugin(doRender){
  if(!PLUGIN_VIEW)return;
  _leavePluginDom();
  if(doRender!==false)render();
}
function _leavePluginDom(){
  PLUGIN_VIEW="";
  _pluginViewRemember("");
  PLUGIN_BRIDGE.reset();
  var fr=$("pluginFrame");if(fr){fr.removeAttribute("data-src");fr.src="about:blank";}
  var host=$("pluginView");if(host)host.hidden=true;
  _pluginChrome(false);
}
/* A1 数据在 v2 之前由父页存进同源 IndexedDB（peek-plugin-storage/kv），
   行形状 {k:"<pid>\\0<store>\\0<key>", v:value}。这里做一次性、通用导入：
   只读旧库、默认不删除，写入走 A2 存储 API；Blob 先走 blob 端点。*/
var LEGACY_DB="peek-plugin-storage",LEGACY_STORE="kv";
var IMPORT_PID="",IMPORT_ROWS=[],IMPORT_BUSY=false,IMPORT_PHASE="";
function _legacyDbList(){
  return new Promise(function(resolve){
    try{
      if(!window.indexedDB)return resolve(null);
      if(!indexedDB.databases)return resolve(null);
      indexedDB.databases().then(function(list){
        resolve((list||[]).map(function(d){return d&&d.name;}).filter(Boolean));
      },function(){resolve(null);});
    }catch(e){resolve(null);}
  });
}
function _legacyOpen(){
  return new Promise(function(resolve,reject){
    var created=false,req;
    try{req=indexedDB.open(LEGACY_DB);}catch(e){reject(e);return;}
    req.onupgradeneeded=function(){created=true;};
    req.onsuccess=function(){
      var db=req.result;
      if(!db.objectStoreNames.contains(LEGACY_STORE)){
        db.close();
        /* 仅探测时新建出来的空库删掉；原有库不动。*/
        if(created){try{indexedDB.deleteDatabase(LEGACY_DB);}catch(e){}}
        resolve(null);return;
      }
      resolve(db);
    };
    req.onerror=function(){reject(req.error||new Error("indexedDB open failed"));};
    req.onblocked=function(){reject(new Error("indexedDB blocked"));};
  });
}
function _legacyRows(pid){
  return _legacyDbList().then(function(names){
    if(names&&names.indexOf(LEGACY_DB)<0)return [];
    return _legacyOpen();
  }).then(function(db){
    if(!db)return [];
    return new Promise(function(resolve,reject){
      var rows=[],prefix=pid+"\u0000";
      var tx=db.transaction(LEGACY_STORE,"readonly");
      var req=tx.objectStore(LEGACY_STORE).openCursor(
        IDBKeyRange.bound(prefix,prefix+"\uffff"));
      req.onsuccess=function(){
        var cur=req.result;
        if(!cur)return;
        var row=cur.value;
        if(row&&typeof row.k==="string"&&row.k.indexOf(prefix)===0){
          var rest=row.k.slice(prefix.length),i=rest.indexOf("\u0000");
          if(i>0&&i<rest.length-1){
            rows.push({store:rest.slice(0,i),key:rest.slice(i+1),value:row.v});
          }
        }
        cur.continue();
      };
      tx.oncomplete=function(){db.close();resolve(rows);};
      tx.onerror=function(){db.close();reject(tx.error);};
      tx.onabort=function(){db.close();reject(tx.error||new Error("transaction aborted"));};
    });
  });
}
function _legacySeenKey(pid){return "peek-legacy-import:"+pid;}
function _legacyLaterKey(pid){return "peek-legacy-import-later:"+pid;}
function maybeOfferLegacyImport(pid){
  try{
    if(localStorage.getItem(_legacySeenKey(pid)))return;
    if(sessionStorage.getItem(_legacyLaterKey(pid)))return;
  }catch(e){}
  _legacyRows(pid).then(function(rows){
    if(!rows.length||PLUGIN_VIEW!==pid)return;
    IMPORT_PID=pid;IMPORT_ROWS=rows;
    $("pluginImportN").textContent=String(rows.length);
    $("pluginImportOk").textContent="import";
    $("pluginImportOk").hidden=false;
    $("pluginImportOk").disabled=false;
    $("pluginImportLater").hidden=false;
    $("pluginImportLater").disabled=false;
    IMPORT_PHASE="";
    openModal("pluginImportOv");
  },function(){});
}
function _importBody(text){
  var ov=$("pluginImportOv");
  var body=ov&&ov.querySelector(".mbd");
  if(body)body.textContent=text;
}
function pluginImportClick(){
  if(IMPORT_BUSY)return;
  if(IMPORT_PHASE==="done"||IMPORT_PHASE==="fail"){
    closeModal("pluginImportOv");return;
  }
  runLegacyImport();
}
function pluginImportLater(){
  if(IMPORT_PID){
    try{sessionStorage.setItem(_legacyLaterKey(IMPORT_PID),"1");}catch(e){}
  }
  closeModal("pluginImportOv");
}
function runLegacyImport(){
  if(IMPORT_BUSY||!IMPORT_PID)return;
  IMPORT_BUSY=true;IMPORT_PHASE="busy";
  var pid=IMPORT_PID,rows=IMPORT_ROWS,total=rows.length;
  var i=0,ops=[],bytes=0;
  $("pluginImportOk").disabled=true;
  $("pluginImportLater").disabled=true;
  function flush(batch){
    if(!batch||!batch.length)return Promise.resolve();
    return PLUGIN_BRIDGE.apiFor(pid,"batch",{ops:batch});
  }
  function step(){
    if(i>=rows.length)return flush(ops);
    var row=rows[i];
    return PLUGIN_BRIDGE.encodeFor(pid,row.value).then(function(value){
      ops.push({op:"put",store:row.store,key:row.key,value:value});
      try{bytes+=JSON.stringify(value).length+64;}catch(e){bytes+=1024;}
      i++;_importBody("正在导入 "+i+" / "+total);
      if(ops.length>=100||bytes>=4*1024*1024){
        var batch=ops;ops=[];bytes=0;
        return flush(batch).then(step);
      }
      return step();
    });
  }
  step().then(function(){
    try{localStorage.setItem(_legacySeenKey(pid),String(Date.now()));}catch(e){}
    IMPORT_BUSY=false;IMPORT_PHASE="done";
    _importBody("已导入 "+total+" 条；旧数据保留在浏览器中。");
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  },function(err){
    IMPORT_BUSY=false;IMPORT_PHASE="fail";
    _importBody("失败："+((err&&err.message)||"导入未完成"));
    $("pluginImportLater").hidden=true;
    $("pluginImportOk").textContent="close";
    $("pluginImportOk").disabled=false;
  });
}
function render(){
  /* filters 的 clear 只服务搜索词——类型用 TYPE 的 all 行重置。
     只在 q 非空时出现；放在眼睛左侧，出现/消失时眼睛固定在右端不横跳。*/
  var qEl=$("q");
  if(qEl&&!CMD)qEl.placeholder=TRASH_VIEW?"search trash…":"filter files…";   /**/
  $("clearFilters").hidden=!state.filters.q;
  _pvChrome();
  if(PLUGIN_VIEW){renderSidebar();renderPluginView();return;}
  if(TRASH_VIEW){renderSidebar();renderTrash();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(SHARES_VIEW){renderSidebar();renderShares();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(EDITED_VIEW){renderSidebar();renderEdited();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  if(HOSTING_VIEW){renderSidebar();renderHosting();renderChips();renderCrumb();renderActionBar();syncPickAll();return;}
  /* 目录条目恒在文件之前（文件管理器惯例），两者一起分页*/
  var entries=visibleDirs().map(function(d){return {dir:d};})
    .concat(sorted().map(function(x){return {file:x};}));
  var pages=Math.max(1,Math.ceil(entries.length/state.pageSize));
  if(state.page>pages)state.page=pages;
  var start=(state.page-1)*state.pageSize,pageEntries=entries.slice(start,start+state.pageSize);
  renderSidebar();renderChips();renderCrumb();
  /* 计数分两个口径：已载入文件数（懒展开下 ≠ 全树总数）+ 当前显示条目数
     （含目录）。无子目录时两项相等，与旧口径一致。*/
  $("count").innerHTML="total <b>"+(F.length+visibleDirs().length)+"</b> · dirs <b>"+visibleDirs().length+"</b> · shown <b>"+entries.length+"</b>";
  renderContent(pageEntries);renderPager(pages,entries.length);
  renderActionBar();syncPickAll();
}
/* 内联 SVG 图标（零外部资源）。列表有**独立的前导图标列**：
   目录/图片/文本/网页/其他各有字形，名称列只放名称 → 文件夹名与文件名左对齐。*/
var ICONS={
  refresh:'<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 5v5h-5"/>',
  theme:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16"/>',
  edit:'<path d="M4 20h4L19.5 8.5a2.8 2.8 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>',
  eye:'<path d="M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.6"/>',
  "eye-off":'<path d="M2.5 12S6 6 12 6c2 0 3.6.7 5 1.6M21.5 12S18 18 12 18c-2 0-3.6-.7-5-1.6"/><path d="M4 4l16 16"/>',
  /* 侧栏开关——PC 左分隔（侧栏）/ 手机底部分隔（底部 sheet）；返回上一层 ↰*/
  panel:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5v14"/>',
  /* 手机底部 sheet → 底部分隔（panel 逆时针 90°）*/
  "panel-bottom":'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 15h18"/>',
  "up-level":'<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H12"/>',
  "arrow-up":'<path d="M12 19V5M6 11l6-6 6 6"/>',
  "arrow-down":'<path d="M12 5v14M6 13l6 6 6-6"/>',
  list:'<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  grid:'<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  expand:'<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>',
  enter:'<path d="M5 12h14M13 6l6 6-6 6"/>',
  "chevron-left":'<path d="M15 5l-7 7 7 7"/>',
  "chevron-right":'<path d="M9 5l7 7-7 7"/>',
  close:'<path d="M6 6l12 12M18 6L6 18"/>',
  external:'<path d="M14 4h6v6M20 4l-8 8"/><path d="M20 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h4"/>',
  download:'<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  folder:'<path d="M3 7a2 2 0 0 1 2-2h3.7l1.8 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
  img:'<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4.5 17l4.5-4.5 3.5 3.5 3-3 4.5 4.5"/>',
  /* 图标视觉重量对齐：三种"文档"桶（txt/html/other）原来只占 x6..18（宽 12），
     而同为 16px 方框的 folder/img 占 x3..21（宽 18）——真机量算下文档类明显瘦小。
     现统一到宽 17（x3..20）、高 18（y3..21），**折角仍 45°**（(16,3)→(20,7)），
     内部横线/代码符号按同一比例放宽，故观感一致而非"硬撑大"。*/
  txt:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 10h8M8 13.5h8M8 17h5"/>',
  html:'<path d="M3 3h13l4 4v14H3z"/><path d="M11 12.5L9.5 14l1.5 1.5M14 12.5l1.5 1.5-1.5 1.5"/>',
  other:'<path d="M3 3h13l4 4v14H3z"/><path d="M8 14h8"/>',
  video:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9.5l5 2.5-5 2.5z"/>',
  audio:'<path d="M8 18V6l10-2v12"/><circle cx="5.5" cy="18" r="2.5"/><circle cx="15.5" cy="16" r="2.5"/>',
  disk:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.2"/>',
  wastebasket:'<path d="M5.5 7.5h13l-1 12.5H6.5zM4.5 7.5h15M9 10.5v7M12 10.5v7M15 10.5v7"/>',
  link:'<path d="M9.5 14.5l5-5"/><path d="M7.5 12.5l-2 2a3 3 0 004.2 4.2l2-2"/><path d="M16.5 11.5l2-2a3 3 0 00-4.2-4.2l-2 2"/>',
  hosting:'<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c3 3 3 13 0 16M12 4c-3 3-3 13 0 16"/>',
  edited:'<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h4"/>',
  plugins:'<rect x="4" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.2"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.2"/><path d="M7.25 5.8v3M5.75 7.3h3"/>'
};
function svgIcon(name,size){
  return '<svg viewBox="0 0 24 24" width="'+size+'" height="'+size+'" fill="none" stroke="currentColor" '
    +'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    +(ICONS[name]||ICONS.other)+'</svg>';
}
function paintIcons(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-icon]"),function(el){
    var n=el.getAttribute("data-icon"),sz=parseInt(el.getAttribute("data-icon-size")||"16",10);
    el.innerHTML=svgIcon(n,sz);
  });
}
function folderIcon(big){var s=el("span","ficon");s.innerHTML=svgIcon("folder",big?44:16);return s;}
function typeIcon(x,big){var s=el("span","ticon t-"+x.t);s.innerHTML=svgIcon(x.t,big?40:16);return s;}
function frow(label,on,count,attrs){
  var b=el("button","frow"+(on?" on":""));
  b.type="button";b.setAttribute("data-f",attrs.f);b.setAttribute("data-v",attrs.v);
  b.appendChild(el("span","dot"));
  var lb=el("span","lb2");lb.appendChild(el("bdi",null,label));
  if(attrs.title)lb.title=attrs.title;
  b.appendChild(lb);b.appendChild(el("span","n",String(count)));
  return b;
}
/* SYSTEM 行沿用 DIR 的 caret 槽与缩进；叶子显示暗点，shares 可展开 edited。*/
var SYS_ICON={trash:"wastebasket",shares:"link",edited:"edited",hosting:"hosting",plugin:"plugins"};
function sysRow(label,on,count,attrs,opts){
  var o=opts||{},kids=!!o.kids,open=!!o.open;
  var row=frow(label,on,count,attrs);
  var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
  if(kids){
    car.innerHTML=svgIcon("chevron-right",12);
    car.setAttribute("data-sys-tree",o.tree||"shares");
    car.title="展开/收起";
  }
  row.insertBefore(car,row.firstChild);
  row.classList.add("sys");
  var icn=SYS_ICON[attrs.f];
  if(icn){
    var si=el("span","sico");
    si.innerHTML=svgIcon(icn,16);
    row.insertBefore(si,row.querySelector(".lb2"));
  }
  row.style.paddingLeft=(9+(o.depth||0)*14)+"px";
  return row;
}
function renderSidebar(){
  var f=state.filters,i,x,atRoot;
  /* 每行计数按"其余维度已生效"算——几遍单循环而不是每选项一遍 filter。
     "位置"（f.dir）也参与：空 f.dir = 各服务根的**直属**（与 inCwd 同口径）。*/
  var setsAllowed=!!(SERVICE&&!SHARE_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&!EDITED_VIEW
                     &&!HOSTING_VIEW);
  var tc={},tAll=0,dc={},dcTop=0,sc={},setVisible={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    tc[x.t]=(tc[x.t]||0)+1;tAll++;
    if(setsAllowed&&SETS.length){for(var si=0;si<SETS.length;si++){
      if(_matchSetName(x.n,SETS[si]))sc[SETS[si].id]=(sc[SETS[si].id]||0)+1;}}}
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.q&&x.n.toLowerCase().indexOf(f.q)<0)continue;
    if(f.type&&x.t!==f.type)continue;
    dc[x.dir||""]=(dc[x.dir||""]||0)+1;
    if(atRoot)dcTop++;}
  var t=$("fType");t.innerHTML="";
  /* TYPE 可见性看"当前目录是否存在该格式"，忽略搜索与当前 type；
     行内数字仍按当前 q/dir 统计（不受当前 type 影响）。*/
  var baseTypes={};
  for(i=0;i<F.length;i++){x=F[i];atRoot=ROOTS.length?ROOTS.indexOf(x.dir)>=0:true;
    if(f.dir){if(x.dir!==f.dir)continue;}else if(!atRoot)continue;
    baseTypes[x.t]=1;
    if(setsAllowed&&SETS.length){for(var sj=0;sj<SETS.length;sj++){
      if(_matchSetName(x.n,SETS[sj]))setVisible[SETS[sj].id]=1;}}}
  TYPES.forEach(function(row){
    if(row[0]&&!baseTypes[row[0]]&&f.type!==row[0])return;
    var on=row[0]?(f.type===row[0]&&!f.set):(!f.type&&!f.set);
    t.appendChild(frow(row[1],on,
      row[0]?(tc[row[0]]||0):(tAll+visibleDirs().length),{f:"type",v:row[0]}));});
  /* 自定义集与内置 TYPE 同一个单选组；行可见性沿用 （当前目录存在才显示，
     当前集即使 0 也保留；数字按当前 q/dir，不受当前 type/set 影响）。*/
  var fs=$("fSets");if(fs){fs.innerHTML="";
    if(setsAllowed){SETS.forEach(function(s){
      if(!setVisible[s.id]&&f.set!==s.id)return;
      fs.appendChild(frow(s.name,f.set===s.id,sc[s.id]||0,
        {f:"set",v:s.id,title:s.exts.join(" ")}));});}}
  var d=$("fDir");d.innerHTML="";
  var multiRoot=!!(SERVICE&&ROOTS.length>1);
  var rootPath=(!multiRoot&&ROOTS.length===1)?ROOTS[0]:null;
  if(multiRoot){
    ROOTS.forEach(function(r){syncRootRec(r);});
  }else{
    var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"all roots";
    /* 顶层计数与子目录行同一口径（直接子项数，含目录），此前顶层只数文件。*/
    var rootDirs=0;
    for(i=0;i<DIRS.length;i++){if(ROOTS.indexOf(DIRS[i].dir)>=0)rootDirs++;}
    var rootRow=frow(topLabel,f.dir==="",dcTop+rootDirs,
                     {f:"dir",v:"",title:ROOTS.map(rootLabel).join("、")});
    /* 单根也把顶层做成可折叠节点；默认收起，当前在子目录时由 isExpanded 展开祖先。
       serve 的多根仍是旧的“all roots”平铺，不加根 caret，避免改变预览行为。*/
    if(rootPath){
      rootRow.style.paddingLeft="9px";
      var rootOpen=!!isExpanded({path:rootPath});
      var rootCar=el("span","car"+(rootDirs?(rootOpen?" open":" live"):" leaf"));
      if(rootDirs){rootCar.innerHTML=svgIcon("chevron-right",12);
        rootCar.setAttribute("data-root-tree",rootPath);rootCar.title="展开/收起";}
      rootRow.insertBefore(rootCar,rootRow.firstChild);
      if(rootOpen){
        var rootGuide=el("span","guides");rootGuide.setAttribute("aria-hidden","true");
        var rootGv=el("span","gv");rootGv.style.left="12px";rootGv.style.top="calc(50% + 7px)";rootGv.style.bottom="0";rootGuide.appendChild(rootGv);
        rootRow.insertBefore(rootGuide,rootRow.firstChild);
      }
    }
    d.appendChild(rootRow);
  }
  /* 真正的树——只画当前展开节点的子级；折叠只影响侧栏，不改变当前位置。*/
  var byParent={};
  DIRS.forEach(function(rec){var pp=parentOf(rec.path);(byParent[pp]=byParent[pp]||[]).push(rec);});
  Object.keys(byParent).forEach(function(k){byParent[k].sort(function(a,b){return cmpStr(a.name,b.name);});});
  function dirNode(rec,depth,isRoot){
    var kids=(byParent[rec.path]||[]).length>0||(rec.sub||0)>0;
    var open=kids&&isExpanded(rec);
    var row=frow((isRoot?rootLabel(rec.path):"./"+rec.name),f.dir===rec.path,rec.n,
                 {f:"dir",v:rec.path,title:disp(rec.path)});
    row.setAttribute("data-nav",rec.id);           /* 点击先按需拉这一层*/
    row.style.paddingLeft=(9+depth*14)+"px";
    row.setAttribute("data-depth",String(depth));
    var guide=el("span","guides");guide.setAttribute("aria-hidden","true");
    for(var gd=0;gd<depth;gd++){
      var gv=el("span","gv");gv.style.left=(12+gd*14)+"px";guide.appendChild(gv);
    }
    if(depth>0){
      var gh=el("span","gh");gh.style.left=(12+(depth-1)*14)+"px";gh.style.width="7px";guide.appendChild(gh);
    }
    if(open){
      var go=el("span","gv");go.style.left=(12+depth*14)+"px";go.style.top="calc(50% + 7px)";go.style.bottom="0";guide.appendChild(go);
    }
    row.insertBefore(guide,row.firstChild);
    var car=el("span","car"+(kids?(open?" open":" live"):" leaf"));
    if(kids){car.innerHTML=svgIcon("chevron-right",12);car.setAttribute("data-tree",rec.id);car.title="展开/收起";}
    row.insertBefore(car,row.firstChild);
    d.appendChild(row);
    if(open)walk(rec.path,depth+1);
  }
  function walk(parent,depth){
    (byParent[parent]||[]).forEach(function(rec){dirNode(rec,depth,false);});
  }
  if(multiRoot){
    ROOTS.forEach(function(r){
      var rec=dirById(ROOT_IDS[r]);if(!rec)return;
      dirNode(rec,0,true);
    });
  }else if(rootPath){
    if(isExpanded({path:rootPath}))walk(rootPath,1);
  }else{
    ROOTS.forEach(function(r){walk(r,1);});      /* serve 多根：保持旧的全平铺*/
  }
  /* 回收站/分享仍是独立栏目，但行构造与 DIR 一致（caret 槽 + 单击语义）；
     shares 仅在存在编辑归档时显示 caret，并把 edited 作为 depth=1 子行。*/
  var sys=$("fSys");sys.innerHTML="";
  $("sysSep").hidden=!SERVICE;$("sysHead").hidden=!SERVICE;sys.hidden=!SERVICE;
  if(SERVICE){
    var trRow=sysRow("trash",TRASH_VIEW,TRASH_COUNT,{f:"trash",v:""});
    trRow.setAttribute("data-trash","1");
    sys.appendChild(trRow);
    var hasEdited=EDITED_COUNT>0;
    var shRow=sysRow("links",SHARES_VIEW,SHARE_COUNT,{f:"shares",v:""},
                     {kids:hasEdited,open:!!SYS_OPEN.shares,tree:"shares"});
    shRow.setAttribute("data-shares","1");
    sys.appendChild(shRow);
    if(hasEdited&&SYS_OPEN.shares){
      var edRow=sysRow("edited",EDITED_VIEW,EDITED_COUNT,{f:"edited",v:""},{depth:1});
      edRow.setAttribute("data-edited","1");
      sys.appendChild(edRow);
    }
    /* 公开托管管理；常驻行（发布后需要入口）*/
    var hostRow=sysRow("hosting",HOSTING_VIEW,HOSTING_COUNT,{f:"hosting",v:""});
    hostRow.setAttribute("data-hosting","1");
    sys.appendChild(hostRow);
    PLUGINS.filter(function(p){return p&&p.group==="system";}).forEach(function(p){
      var srow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      srow.setAttribute("data-plugin",p.id);srow.title=p.title;
      sys.appendChild(srow);
    });
  }
  var pluginRows=PLUGINS.filter(function(p){return p&&p.group!=="system";});
  var pf=$("fPlugins");
  if(pf){pf.innerHTML="";
    if(SERVICE){pluginRows.forEach(function(p){
      var prow=sysRow(p.title,PLUGIN_VIEW===p.id,"",{f:"plugin",v:p.id});
      prow.setAttribute("data-plugin",p.id);prow.title=p.title;
      pf.appendChild(prow);
    });}}
  var ph=$("pluginsHead"),ps=$("pluginsSep");
  var showPlugins=!!(SERVICE&&pluginRows.length);
  if(ph)ph.hidden=!showPlugins;
  if(ps)ps.hidden=!showPlugins;
}
function renderCrumb(){
  var c=$("crumb"),f=state.filters;
  c.innerHTML="";
  if(TRASH_VIEW){
    var top=el("button","cseg","roots");top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","trash"));
    return;
  }
  if(SHARES_VIEW){
    var top2=el("button","cseg","roots");top2.type="button";top2.setAttribute("data-crumb","");c.appendChild(top2);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","links"));
    return;
  }
  if(EDITED_VIEW){
    var top3=el("button","cseg","roots");top3.type="button";top3.setAttribute("data-crumb","");c.appendChild(top3);
    c.appendChild(el("span","csep","›"));
    var shCrumb=el("button","cseg","links");shCrumb.type="button";shCrumb.setAttribute("data-crumb-view","shares");c.appendChild(shCrumb);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","edited"));
    return;
  }
  if(HOSTING_VIEW){
    var topH=el("button","cseg","roots");topH.type="button";topH.setAttribute("data-crumb","");c.appendChild(topH);
    c.appendChild(el("span","csep","›"));
    c.appendChild(el("button","cseg on","hosting"));
    return;
  }
  var up=el("button","up");up.type="button";up.innerHTML=svgIcon("up-level",16);up.id="crumbUp";up.title="上一级";up.disabled=!f.dir;
  c.appendChild(up);
  var topLabel=ROOTS.length===1?rootLabel(ROOTS[0]):"roots";
  var top=el("button","cseg"+(f.dir?"":" on"),topLabel);
  top.type="button";top.setAttribute("data-crumb","");c.appendChild(top);
  if(f.dir){
    var r=rootOf(f.dir)||"";
    var rel=(r&&f.dir!==r)?f.dir.slice(r.length+1):"";
    if(ROOTS.length>1&&r){
      c.appendChild(el("span","csep","›"));
      var rb=el("button","cseg"+(f.dir===r?" on":""),rootLabel(r));
      rb.type="button";rb.setAttribute("data-crumb",r);c.appendChild(rb);
    }
    if(rel){var acc=r;
      rel.split("/").forEach(function(p){acc+="/"+p;
        c.appendChild(el("span","csep","›"));
        var b=el("button","cseg"+(acc===f.dir?" on":""),p);
        b.type="button";b.setAttribute("data-crumb",acc);c.appendChild(b);});}
  }
  /* 手机面包屑是横滑容器——每次重建后停到最右，保证当前目录可见（桌面不滚动时为 0）*/
  c.scrollLeft=c.scrollWidth;
}
function renderChips(){
  var f=state.filters,c=$("chips");c.innerHTML="";var out=[];
  if(f.q)out.push(["q",'search: "'+f.q+'"']);
  if(f.type)out.push(["type","type: "+typeName(f.type)]);
  if(f.set){var ss=setById(f.set);out.push(["set","set: "+(ss?ss.name:f.set)]);}
  if(f.dir)out.push(["dir","dir: "+(f.dir.split("/").pop()||f.dir)]);
  out.forEach(function(it){
    var s=el("span","chip");s.appendChild(document.createTextNode(it[1]));
    var b=el("button");b.type="button";b.innerHTML=svgIcon("close",12);b.title="移除该筛选";
    b.setAttribute("data-chip",it[0]);s.appendChild(b);c.appendChild(s);});
}
function renderContent(entries){
  var c=$("content");c.innerHTML="";
  if(!entries.length){
    if(RECV_VIEW){c.appendChild(el("div","empty","no files uploaded yet — press upload or drop files here"));return;}
    var f=state.filters;
    var e=el("div","empty");
    e.appendChild(document.createTextNode((f.q||f.type)?"no matching files":"nothing to show here"));
    var b=el("button","b q","clear");b.type="button";b.id="efClear";
    e.appendChild(document.createElement("br"));e.appendChild(b);c.appendChild(e);return;}
  if(RECV_VIEW){c.appendChild(listView(entries));return;}
  if(state.view==="grid")c.appendChild(gridView(entries));else c.appendChild(listView(entries));
}
function dirRow(d){
  var r=document.createElement("tr");r.className="drow";
  r.setAttribute("data-dir-key",d.id);
  if(state.selectedDirs[d.id])r.className+=" sel";
  var td0=el("td");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);td0.appendChild(cb);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(folderIcon(false));r.appendChild(tdi);
  var tdn=el("td","name");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);tdn.appendChild(a);
  var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(d.path)));tdn.appendChild(sub);r.appendChild(tdn);
  r.appendChild(el("td","c-type","dir"));
  r.appendChild(el("td","dim",d.n+(d.n===1?" item":" items")));
  r.appendChild(el("td","dim c-time","—"));
  var tda=el("td","acts");var go=el("a");go.innerHTML=svgIcon("enter",14);go.href="#";go.title="进入";go.setAttribute("data-enter",d.id);
  tda.appendChild(go);r.appendChild(tda);
  return r;
}
function fileRow(x){
  var r=document.createElement("tr");
  r.setAttribute("data-key",x.k);
  if(state.selected[x.k])r.className+=" sel";
  if(state.cursor===x.k)r.className+=" cur-row";
  var td0=document.createElement("td");
  var c2=document.createElement("input");c2.type="checkbox";c2.className="cbx";c2.checked=!!state.selected[x.k];
  if(RECV_VIEW){c2.disabled=true;c2.setAttribute("aria-disabled","true");}
  c2.setAttribute("data-pick",x.k);c2.setAttribute("aria-label","选中 "+x.n);td0.appendChild(c2);r.appendChild(td0);
  var tdi=el("td","c-icon");tdi.appendChild(typeIcon(x));r.appendChild(tdi);
  var tdn=el("td","name");
  if(RECV_VIEW){tdn.appendChild(document.createTextNode(x.n));}
  else{
    var a=el("a",null,x.n);
    if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
    else{a.href=x.u;a.setAttribute("data-open",x.k);}
    tdn.appendChild(a);
  }
  if(!SHARE_VIEW){var sub=el("span","sub");sub.appendChild(el("bdi",null,disp(x.p||"")));tdn.appendChild(sub);}
  r.appendChild(tdn);
  r.appendChild(el("td","c-type",typeName(x.t)));
  r.appendChild(el("td","dim",fmt(x.s)));
  r.appendChild(el("td","dim c-time",fmtRel(x.mt)));
  var tda=el("td","acts");
  if(!RECV_VIEW){
    var da=el("a");da.innerHTML=svgIcon("download",14);da.href=x.d;da.title="download";da.setAttribute("download",x.n);
    if(SHARE_VIEW){
      if(!x.dl){var pva=el("a");pva.innerHTML=svgIcon("expand",14);pva.href=x.u;
        pva.title="preview";pva.setAttribute("data-open",x.k);
        tda.appendChild(pva);tda.appendChild(document.createTextNode(" "));}
      tda.appendChild(da);
    }
    else if(x.dl&&!x.tx){tda.appendChild(da);}                /* disk 下载专用；html/svg 源码可预览*/
    else{
      var pa=el("a");pa.innerHTML=svgIcon("expand",14);pa.href=x.u;pa.title="preview";pa.setAttribute("data-open",x.k);
      tda.appendChild(pa);tda.appendChild(document.createTextNode(" "));tda.appendChild(da);
    }
  }
  r.appendChild(tda);
  return r;
}
function listView(entries){
  var wrap=el("div"),tb=el("table","filelist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");tr.appendChild(h0);
  var hi=el("th","c-icon");hi.style.width="var(--col-icon)";hi.setAttribute("aria-label","类型");tr.appendChild(hi);
  [["name","name","",""],["type","type","c-type","var(--col-type)"],["size","size","c-size","var(--col-size)"],["mtime","modified","c-time","var(--col-time)"]]
    .forEach(function(col){
      var th=el("th","sortable "+(col[2]||""),"");
      th.setAttribute("data-k",col[0]);if(col[3])th.style.width=col[3];
      if(state.sort.key===col[0])th.setAttribute("data-dir",state.sort.dir);
      th.appendChild(document.createTextNode(col[1]));tr.appendChild(th);});
  var ha=el("th","c-acts");ha.style.width="var(--col-acts)";ha.textContent="";tr.appendChild(ha);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  entries.forEach(function(e){body.appendChild(e.dir?dirRow(e.dir):fileRow(e.file));});
  tb.appendChild(body);wrap.appendChild(tb);return wrap;
}
function dirCard(d){
  var card=el("div","card folder"+(state.selectedDirs[d.id]?" sel":""));
  card.setAttribute("data-enter",d.id);
  card.setAttribute("data-dir-key",d.id);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selectedDirs[d.id];cb.setAttribute("data-dir-pick",d.id);
  cb.setAttribute("aria-label","选中目录 "+d.name);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb fthumb");th.appendChild(folderIcon(true));card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");
  var a=el("a",null,d.name);a.href="#";a.setAttribute("data-enter",d.id);nm.appendChild(a);info.appendChild(nm);
  var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(d.path)));info.appendChild(pt);
  info.appendChild(el("div","mt","dir · "+d.n+" items"));
  card.appendChild(info);return card;
}
function fileCard(x){
  var card=el("div","card"+(state.selected[x.k]?" sel":"")+(state.cursor===x.k?" cur-row":""));
  card.setAttribute("data-key",x.k);
  var pick=el("label","pick");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";cb.checked=!!state.selected[x.k];
  cb.setAttribute("data-pick",x.k);cb.setAttribute("aria-label","选中 "+x.n);pick.appendChild(cb);card.appendChild(pick);
  var th=el("div","thumb");
  if(x.t==="img"&&!x.dl){var im=document.createElement("img");im.src=x.u;im.alt=x.n;im.loading="lazy";im.decoding="async";th.appendChild(im);}
  else if(x.t==="video"||x.t==="audio")th.appendChild(typeIcon(x,true));   /* 只给字形，不预载*/
  else th.textContent=typeName(x.t);
  card.appendChild(th);
  var info=el("div","info");var nm=el("div","nm");var a=el("a",null,x.n);
  if(SHARE_VIEW&&x.dl){a.href=x.d;a.setAttribute("download",x.n);}
  else{a.href=x.u;a.setAttribute("data-open",x.k);}
  nm.appendChild(a);info.appendChild(nm);
  if(!SHARE_VIEW){var pt=el("div","pt");pt.appendChild(el("bdi",null,disp(x.p||"")));info.appendChild(pt);}
  var mt=el("div","mt",typeName(x.t)+" · "+fmt(x.s));info.appendChild(mt);
  card.appendChild(info);return card;
}
function gridView(entries){
  var g=el("div","grid");
  entries.forEach(function(e){g.appendChild(e.dir?dirCard(e.dir):fileCard(e.file));});
  return g;
}
function sizeBtn(){
  /* 每页条数 = 文本按钮，点击循环 100 → 300 → 500 → 1000 → 100（取消 50）*/
  var i=PAGE_SIZES.indexOf(state.pageSize),next=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  var b=el("button","sz",state.pageSize+"/page");b.type="button";
  b.setAttribute("data-size","1");
  b.title="每页条数："+state.pageSize+"（点击切换 "+next+"）";
  b.setAttribute("aria-label",b.title);
  return b;
}
function renderPager(pages,total){
  /* `N items · < 1/2 >` + 右侧 `100/page`；点 1/2 在命令栏输入页码*/
  var p=$("pager");p.innerHTML="";
  p.appendChild(el("span","info",(total||0)+" items"));
  if(pages>1){
    p.appendChild(el("span","sep","·"));
    var nav=el("span","nav");
    var prev=el("button","pg prev","<");prev.type="button";prev.title="上一页";prev.setAttribute("aria-label","上一页");
    prev.disabled=state.page<=1;prev.setAttribute("data-go",String(state.page-1));nav.appendChild(prev);
    var pg=el("button","pages",state.page+"/"+pages);pg.type="button";
    pg.setAttribute("data-jump",String(pages));pg.title="跳转到页码";
    pg.setAttribute("aria-label","跳转到页码");
    nav.appendChild(pg);
    var next=el("button","pg next",">");next.type="button";next.title="下一页";next.setAttribute("aria-label","下一页");
    next.disabled=state.page>=pages;next.setAttribute("data-go",String(state.page+1));nav.appendChild(next);
    p.appendChild(nav);
  }
  var box=el("span","pgsize");box.appendChild(sizeBtn());p.appendChild(box);
}
function selCount(){return nKeys(state.selected)+nKeys(state.selectedDirs);}
function clearSelection(){state.selected={};state.selectedDirs={};}
/* marks 退役后的交接方式——把选中项的绝对路径复制到剪贴板，外部 AI 直接接收。*/
function selectedPaths(){
  var out=[];
  Object.keys(state.selected).forEach(function(k){var x=byKey(k);if(x&&x.p)out.push(x.p);});
  Object.keys(state.selectedDirs).forEach(function(id){var d=dirById(id);if(d&&d.path)out.push(d.path);});
  return out;
}
function copyPaths(){
  var paths=selectedPaths();
  if(!paths.length){toast("没有选中项");return;}
  var text=paths.join("\n");
  function done(){toast("已复制 "+paths.length+" 条路径");}
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else toast("复制失败：请手动选择路径");
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else{fallback();}
}
/* ---------- 公开文件托管（发布 + 复制 URL；管理视图 v1 延后） ----------*/
function _copyText(text,done,fail){
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else fail();
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else{fallback();}
}
var HOSTING_PICK=[],HOSTING_TRAFFIC=0,HOSTING_BUSY=false;
/* 命令行里的 --traffic 参数用 off/8/16，避免出现 `--traffic 8 G` 这种不可执行串*/
function hostingTrafficArg(v){return v===0?"off":String(v);}
function openHostingPublish(picks,trigger){
  if(!picks||!picks.length){toast("没有选中项");return;}
  HOSTING_PICK=picks.slice();HOSTING_TRAFFIC=HOSTING_CAP;HOSTING_BUSY=false;
  renderHostingPublish();
  $("hostingCreate").disabled=false;
  openModal("hostingOv",trigger||$("hostingBtn"));
}
function renderHostingPublish(){
  var n=HOSTING_PICK.length;
  $("hostingSelN").textContent=String(n);
  $("hostingFoot").textContent="selected "+n+(n===1?" item":" items");
  $("hostingTrafficText").textContent=hostingTrafficArg(HOSTING_TRAFFIC);
  var cp=$("hostingCmdPaths");
  if(cp)cp.textContent=HOSTING_PICK.map(function(it){return shellArg(disp(it.path||""));}).join(" ");
  $("hostingSel").innerHTML="";
  HOSTING_PICK.forEach(function(it){
    var row=el("div","smrow");
    row.appendChild(el("span","ic",it.kind==="dir"?"D":"F"));
    row.appendChild(el("span","nm",it.name));
    row.appendChild(el("span","mt",it.kind==="dir"?"folder":hostFormat(it)));
    row.appendChild(el("span","mt",it.kind==="dir"?"—":fmt(it.size||0)));
    $("hostingSel").appendChild(row);
  });
}
function cycleHostingTraffic(){
  HOSTING_TRAFFIC=HOSTING_TRAFFIC===0?8:(HOSTING_TRAFFIC===8?16:0);
  $("hostingTrafficText").textContent=hostingTrafficArg(HOSTING_TRAFFIC);
}
function submitHostingPublish(){
  if(HOSTING_BUSY||!HOSTING_PICK.length)return;
  var files=[],dirs=[];
  HOSTING_PICK.forEach(function(it){
    if(it.kind==="dir")dirs.push(it.id);else files.push(it.key);
  });
  HOSTING_BUSY=true;$("hostingCreate").disabled=true;
  hostingPublish({files:files,dirs:dirs},HOSTING_TRAFFIC);
}
function hostingPublish(payload,traffic){
  if(traffic!==undefined)payload.traffic=traffic;
  post("/hosting/publish",payload).then(function(j){
    HOSTING_BUSY=false;
    if($("hostingCreate"))$("hostingCreate").disabled=false;
    if(!j||!j.success){toast("失败："+(j&&j.error||"发布失败"));return;}
    var items=j.items||[];
    var urls=items.map(function(it){return it.url;});
    if(!urls.length){toast("失败：没有可发布的项");return;}
    if(typeof traffic==="number")HOSTING_CAP=traffic;
    if(typeof j.count==="number"){HOSTING_COUNT=j.count;renderSidebar();}
    if($("hostingOv").classList.contains("open"))closeModal("hostingOv");
    var reused=items.filter(function(it){return it.reused;}).length;
    var msg=(reused===items.length?"已复制 ":"已发布 ")+items.length+" 条公开链接";
    if(j.local)msg+=" · 仅本机可用";
    _copyText(urls.join("\n"),function(){toast(msg+"，链接已复制");},
              function(){toast(msg+"；复制失败，请手动复制");});
  }).catch(function(){
    HOSTING_BUSY=false;
    if($("hostingCreate"))$("hostingCreate").disabled=false;
    toast("失败：无法连接服务");
  });
}
function hostingFromSelection(){
  var picks=[];
  Object.keys(state.selected).forEach(function(k){
    var x=byKey(k);if(x)picks.push({kind:"file",key:k,name:x.n,size:x.s||0,path:x.p||""});
  });
  Object.keys(state.selectedDirs).forEach(function(id){
    var d=dirById(id);if(d)picks.push({kind:"dir",id:id,name:d.name,size:0,path:d.path||""});
  });
  openHostingPublish(picks,$("hostingBtn"));
}
function hostingFromPreview(){
  var x=_lbX();
  if(!x||!x.k){toast("当前没有可发布的文件");return;}
  openHostingPublish([{kind:"file",key:x.k,name:x.n,size:x.s||0,path:x.p||""}],$("lbHosting"));
}
function _topWriteGuard(top){
  var titles={newFolderBtn:"新建文件夹",newFileBtn:"新建空文件",uploadBtn:"上传文件到当前目录"};
  Object.keys(titles).forEach(function(id){var b=$(id);if(!b)return;
    b.disabled=!!top;b.title=top?"select a root in DIR":titles[id];});
}
function renderActionBar(){
  var nf=nKeys(state.selected),nd=nKeys(state.selectedDirs),n=nf+nd;
  var topMulti=!!(SERVICE&&!state.filters.dir&&ROOTS.length>1);
  $("selN").textContent="["+n+"]";
  ["newFolderBtn","newFileBtn","uploadBtn","copyBtn","cutBtn","pasteBtn",
   "renameBtn","zipDl","trashBtn","clearSel","restoreBtn","emptyBtn",
   "pathsBtn","upCancel","shareBtn","shareCopyBtn","shareCurlBtn","shareCopyCurl","shareRegenBtn","shareRevokeBtn",
   "shareCleanBtn","editDeleteBtn","recvUpload","hostingBtn",
   "hostCopyBtn","hostRotateBtn","hostResetBtn","hostUnpublishBtn"].forEach(function(id){var b=$(id);if(b)b.hidden=true;});
  $("pvActs").hidden=true;$("pvInfo").hidden=true;
  if(PV_VIEW){
    $("selBox").hidden=true;$("pvActs").hidden=false;$("pvInfo").hidden=false;
    var pvx=_lbX();
    _pvInfo(LBED.on?(LBED.dirty?"modified":"editing"):("preview · "+(pvx?fmt(pvx.s):"")),
            !!(LBED.on&&LBED.dirty));
    $("lbClose").disabled=!!LBED.saving;
    return;
  }
  if(RECV_VIEW){
    $("shareExp").hidden=false;
    $("clearSel").hidden=false;$("clearSel").disabled=true;
    $("pickAll").disabled=true;
    var vt=$("viewToggle");if(vt)vt.disabled=true;
    if(UP.busy){
      $("selBox").hidden=true;
      $("upBox").hidden=false;$("upCancel").hidden=false;
      $("recvUpload").hidden=true;
      return;
    }
    $("upBox").hidden=true;$("upCancel").hidden=true;
    $("selBox").hidden=false;$("selN").textContent="[0]";
    $("recvUpload").hidden=false;$("recvUpload").disabled=RECV_BYTES>=RECV_CAP;
    return;
  }
  $("q").disabled=SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW;   /**/
  if(SHARE_VIEW){
    if(HOST_VIEW){
      document.documentElement.classList.add("host-view");
      $("ttl").hidden=true;syncAcctAction();
      $("shareExp").hidden=true;$("shareCurlBtn").hidden=true;
      $("zipDl").hidden=true;
      $("selBox").hidden=true;$("clearSel").hidden=true;
      return;
    }
    $("zipDl").hidden=!nf;$("zipDl").disabled=!nf;
    $("zipDl").title="download selected files";
    $("shareCurlBtn").hidden=false;
    $("clearSel").hidden=false;$("clearSel").disabled=!n;
    return;
  }
  if(EDITED_VIEW){
    var editedSel=selectedEdited().length;
    $("clearSel").hidden=false;$("clearSel").disabled=!editedSel;
    $("editDeleteBtn").hidden=!editedSel;$("editDeleteBtn").disabled=!editedSel;
    return;
  }
  if(MOV.busy){
    if(MOV.visible){
      $("selBox").hidden=true;
      $("movBox").hidden=false;
      $("upCancel").hidden=false;
    }
    return;
  }
  $("movBox").hidden=true;
  if(ZIP.busy){$("zipBox").hidden=false;return;}
  $("zipBox").hidden=true;
  if(SHARES_VIEW){
    var sel=selectedShares();
    var anyActive=sel.some(function(it){return it.active;});
    var allActive=sel.length>0&&sel.every(function(it){return it.active;});
    var allClosed=sel.length>0&&sel.every(function(it){return !it.active;});
    $("shareCopyBtn").hidden=false;$("shareRevokeBtn").hidden=false;
    $("shareCleanBtn").hidden=false;$("clearSel").hidden=false;
    $("shareCopyBtn").disabled=!anyActive;
    $("shareRegenBtn").hidden=!(sel.length===1&&sel[0].active);
    $("shareRevokeBtn").disabled=!allActive;
    $("shareCleanBtn").disabled=!allClosed;
    $("clearSel").disabled=!sel.length;
    return;
  }
  if(TRASH_VIEW){
    $("restoreBtn").hidden=false;$("emptyBtn").hidden=false;
    $("restoreBtn").disabled=!n;$("emptyBtn").disabled=!TRASH_COUNT;
    return;
  }
  if(HOSTING_VIEW){
    var hsel=selectedHosting();
    $("hostCopyBtn").hidden=false;$("hostCopyBtn").disabled=!hsel.length;
    $("hostRotateBtn").hidden=false;$("hostRotateBtn").disabled=hsel.length!==1;
    $("hostResetBtn").hidden=false;$("hostResetBtn").disabled=!hsel.length;
    $("hostUnpublishBtn").hidden=false;$("hostUnpublishBtn").disabled=!hsel.length;
    $("clearSel").hidden=false;$("clearSel").disabled=!hsel.length;
    return;
  }
  $("pathsBtn").hidden=!n;$("pathsBtn").disabled=!n;
  if(!SERVICE){
    $("zipDl").hidden=!nf;$("zipDl").disabled=!nf;
    $("serveUpBtn").hidden=!SERVE_UPLOAD;
    $("clearSel").hidden=false;$("clearSel").disabled=!n;
    $("upCancel").hidden=!UP.busy;
    return;
  }
  if(UP.busy){$("upCancel").hidden=false;return;}
  $("clearSel").hidden=false;$("clearSel").disabled=!n;
  if(CLIP){
    $("pasteBtn").hidden=false;
    $("pasteBtn").disabled=topMulti||!fsTarget();
    $("pasteBtn").title=topMulti?"select a root in DIR":"粘贴到当前目录";
  }
  if(n===0){
    $("newFolderBtn").hidden=false;$("newFileBtn").hidden=false;$("uploadBtn").hidden=false;
    _topWriteGuard(topMulti);
    if(linkContext()){$("shareBtn").hidden=false;$("shareBtn").title="接收文件到此目录";}
    return;
  }
  $("copyBtn").hidden=false;$("cutBtn").hidden=false;$("trashBtn").hidden=false;
  $("hostingBtn").hidden=false;$("hostingBtn").title=n===1?"发布为公开链接":"发布选中的 "+n+" 项为公开链接";
  var lc=linkContext();
  if(lc){
    $("shareBtn").hidden=false;
    $("shareBtn").title=lc.mode==="receive"?"接收文件到此目录":"创建发送链接";
  }
  if(n===1)$("renameBtn").hidden=false;
  if(nf>=2||nd>0)$("zipDl").hidden=false;
}
/* 在可见文本按钮之间插入独立中点（仿预览头 `type · size · time`）。
   点不写进按钮标签：不污染读屏、不继承 pvtog 虚线；显隐变化由 MutationObserver 同步。
   判据覆盖链接（手机详情抽屉的 download 是 <a class="xb">），可见性同时看 `hidden`
   与 `style.display`；纯图标控件（如预览头的 #lbRaw）不参与，避免点落在图标两侧。*/
function syncButtonSeps(root){
  if(!root)return;
  Array.prototype.slice.call(root.querySelectorAll(".sep")).forEach(function(s){s.remove();});
  var btns=Array.prototype.filter.call(root.children,function(n){
    return (n.tagName==="BUTTON"||n.tagName==="A")&&!n.hidden&&n.style.display!=="none"
      &&(n.textContent||"").trim()!=="";
  });
  for(var i=1;i<btns.length;i++){
    var sep=document.createElement("span");sep.className="sep";
    sep.textContent="·";sep.setAttribute("aria-hidden","true");
    root.insertBefore(sep,btns[i]);
  }
}
function watchButtonSeps(root){
  if(!root)return;
  syncButtonSeps(root);
  if(typeof MutationObserver==="undefined")return;
  new MutationObserver(function(){syncButtonSeps(root);}).observe(root,{
    subtree:true,attributes:true,attributeFilter:["hidden","style"]
  });
}
/* ---------- 与服务端交互 ----------*/
function post(path,payload,signal){
  var h={"Content-Type":"application/json","X-State-Epoch":EPOCH};
  if(CSRF)h["X-CSRF-Token"]=CSRF;
  return fetch(BASE+path,{method:"POST",headers:h,
    body:JSON.stringify(payload||{}),signal:signal})
    .then(function(r){return r.json();});
}
/* ---------- M4 上传：多文件顺序、progress/speed、失败即停 ----------*/
function dirIdByPath(p){for(var i=0;i<DIRS.length;i++){if(DIRS[i].path===p)return DIRS[i].id;}return ROOT_IDS[p]||null;}
function uploadTarget(){
  if(state.filters.dir)return dirIdByPath(state.filters.dir);
  if(ROOTS.length===1)return ROOT_IDS[ROOTS[0]]||null;
  return null;
}
function upPaint(){
  if(!UP.busy)return;
  var now=Date.now(),done=UP.loaded,total=UP.total||0;
  if(now>UP.lastT&&done>=UP.lastB){
    var inst=(done-UP.lastB)*1000/Math.max(1,now-UP.lastT);
    UP.speed=UP.speed?UP.speed*0.7+inst*0.3:inst;
    UP.lastT=now;UP.lastB=done;
  }
  var pct=total?Math.min(100,Math.floor(done*100/total)):0;
  $("upFill").style.width=pct+"%";
  $("upPct").textContent=pct+"%";
  $("upSpd").textContent=UP.speed>0?fmt(UP.speed)+"B/s":"";
  var it=UP.queue[UP.idx];$("upName").textContent=it?(it.rel||it.file.name):"";
  $("upCnt").textContent=(UP.idx+1)+"/"+UP.queue.length;
}
function upShow(){
  $("selBox").hidden=true;$("upBox").hidden=false;$("upBox").classList.remove("err");
  $("upCancel").hidden=false;upPaint();
  clearInterval(UP.timer);UP.timer=setInterval(upPaint,200);renderActionBar();
}
function upReset(){
  clearInterval(UP.timer);UP.timer=null;UP.recv=false;UP.folder=false;UP.batch=false;
  $("selBox").hidden=false;$("upBox").hidden=true;$("upCancel").hidden=true;
  $("upFill").style.width="0%";$("upPct").textContent="0%";$("upSpd").textContent="";
  $("upName").textContent="";$("upCnt").textContent="";
}
function upFail(msg){
  UP.busy=false;UP.xhr=null;UP.folder=false;UP.batch=false;clearInterval(UP.timer);UP.timer=null;
  $("upBox").classList.add("err");$("upName").textContent=msg;
  $("upPct").textContent="";$("upSpd").textContent="";$("upCnt").textContent="";
  $("upCancel").hidden=true;toast(msg);renderActionBar();
  setTimeout(function(){if(!UP.busy)upReset();},5000);
}
function addFile(e){
  if(!e||!e.k)return;
  if(fileIdx(e.k)<0)F.push(e);
  state.qv++;render();
}
function currentDirPath(){
  if(state.filters.dir)return state.filters.dir;
  return ROOTS.length===1?ROOTS[0]:null;
}
function _nameExists(name){
  var dir=currentDirPath();if(!dir)return false;
  for(var i=0;i<F.length;i++){if(F[i].dir===dir&&F[i].n===name)return true;}
  return false;
}
function _renameHint(name){
  var i=name.lastIndexOf(".");
  var stem=(i>0)?name.slice(0,i):name, ext=(i>0)?name.slice(i):"";
  return "自动改名（如 "+stem+" (1)"+ext+"）后上传";
}
function _askConflict(name){
  if(!UP.busy)return;
  UP.waiting=true;
  $("conflictName").textContent=name;
  $("conflictAll").checked=false;
  $("conflictAll").parentNode.hidden=false;
  var box=$("conflictOv");
  var hints={
    "skip":"跳过这个文件，不上传",
    "rename":_renameHint(name),
    "overwrite":"覆盖旧文件；旧文件移到回收站，可在 trash 恢复"
  };
  Object.keys(hints).forEach(function(k){
    var b=box.querySelector('[data-conflict="'+k+'"]');
    if(b){b.title=hints[k];b.setAttribute("aria-label",hints[k]);}
  });
  openModal("conflictOv",$("upCancel"));
  var rb=box.querySelector('[data-conflict="rename"]');
  if(rb)rb.focus();
}
function _askBatchConflict(conflicts){
  if(!UP.busy)return;
  UP.waiting=true;
  $("conflictName").textContent=conflicts.length+" 项";
  $("conflictAll").checked=true;
  $("conflictAll").parentNode.hidden=true;
  var box=$("conflictOv");
  var hints={
    "skip":"跳过这些已存在的文件",
    "rename":"冲突文件自动改名后上传",
    "overwrite":"覆盖冲突文件；旧文件移到回收站"
  };
  Object.keys(hints).forEach(function(k){
    var b=box.querySelector('[data-conflict="'+k+'"]');
    if(b){b.title=hints[k];b.setAttribute("aria-label",hints[k]);}
  });
  openModal("conflictOv",$("upCancel"));
  var rb=box.querySelector('[data-conflict="rename"]');
  if(rb)rb.focus();
}
function _chooseConflict(strategy){
  var all=$("conflictAll").checked;
  closeModal("conflictOv");
  UP.waiting=false;
  if(BATCH){
    var b=BATCH;BATCH=null;
    _startFolderUpload(b.files,b.dirs,strategy,b.skipped||0);
    return;
  }
  if(all)UP.strategy=strategy;else UP.oneStrategy=strategy;
  upNext();
}
function _cancelConflict(){
  closeModal("conflictOv");
  BATCH=null;
  if(!UP.busy)return;
  if(UP.xhr)UP.xhr.abort();
  UP.busy=false;UP.waiting=false;UP.xhr=null;UP.folder=false;UP.batch=false;
  upReset();renderActionBar();toast("已取消上传");
}
function upStart(files,opts){
  opts=opts||{};
  if(UP.busy)return;
  var recv=!!opts.recv;
  if(!SERVICE&&!recv)return;
  var target=recv?null:uploadTarget();
  if(!recv&&!target){toast(ROOTS.length>1?"请先进入某个根目录再上传":"无法确定上传目录");return;}
  var list=Array.prototype.slice.call(files||[]).map(function(x){
    return (x&&x.file)?x:{file:x,rel:""};
  });
  if(!list.length)return;
  UP.busy=true;UP.recv=recv;UP.queue=list;UP.idx=0;UP.dir=target||"";UP.loaded=0;UP.total=0;UP.speed=0;
  UP.lastT=Date.now();UP.lastB=0;UP.strategy=null;UP.oneStrategy=null;
  UP.waiting=false;UP.ok=0;UP.skip=0;UP.folder=false;UP.batch=false;upShow();upNext();
}
function upNext(){
  if(UP.idx>=UP.queue.length){
    var folder=UP.folder,okN=UP.ok,skipN=UP.skip;
    UP.busy=false;UP.xhr=null;upReset();renderActionBar();
    var msg="已上传 "+okN+" 个文件"+(skipN?"，跳过 "+skipN+" 个":"");
    toast(msg);
    if(folder)rescan(true,true);       /* 嵌套文件不在当前层，整目录重拉*/
    return;
  }
  var item=UP.queue[UP.idx],f=item.file,rel=item.rel||"";
  var label=rel||f.name;
  var strat=UP.recv?null:(UP.oneStrategy||UP.strategy);
  /* 普通上传按当前目录预检；文件夹批量已由 /upload/plan 预检，不再逐文件弹层。*/
  if(!UP.recv&&!UP.batch){
    if(!strat&&_nameExists(f.name)){_askConflict(f.name);return;}
    if(strat==="skip"){
      UP.oneStrategy=null;UP.idx++;UP.skip++;toast("已跳过 "+label);upNext();return;
    }
  }
  UP.loaded=0;UP.total=f.size||0;UP.speed=0;UP.lastT=Date.now();UP.lastB=0;upPaint();
  var xhr=new XMLHttpRequest();UP.xhr=xhr;
  var url=UP.recv?BASE+"/u":(BASE+"/upload?dir="+encodeURIComponent(UP.dir)
    +(rel?"&path="+encodeURIComponent(rel):"")
    +(strat?"&on_conflict="+encodeURIComponent(strat):""));
  xhr.open("POST",url);
  if(CSRF)xhr.setRequestHeader("X-CSRF-Token",CSRF);
  xhr.setRequestHeader("X-State-Epoch",EPOCH);
  xhr.upload.onprogress=function(e){if(e.lengthComputable){UP.loaded=e.loaded;UP.total=e.total;}};
  xhr.onload=function(){
    if(UP.xhr!==xhr)return;
    var j=null;try{j=JSON.parse(xhr.responseText||"{}");}catch(e){j=null;}
    if(xhr.status>=200&&xhr.status<300&&j&&j.success){
      if(UP.recv){
        var t=recvType(j.name);
        F.push({k:"r"+(++RECV_SEQ),n:j.name,s:j.size,t:t,mt:Date.now()/1000,dl:1});
        state.qv++;
        RECV_BYTES=parseInt(j.recv_bytes||RECV_BYTES,10)||0;
        RECV_CAP=parseInt(j.recv_cap||RECV_CAP,10)||RECV_CAP;
        RECV_FILES=parseInt(j.recv_files||RECV_FILES,10)||0;
        recvSync();render();UP.ok++;UP.idx++;upNext();return;
      }
      UP.oneStrategy=null;
      if(j.skipped){UP.skip++;UP.idx++;toast("已跳过 "+label);upNext();return;}
      if(!rel||rel.indexOf("/")<0)addFile(j.entry);
      UP.ok++;
      if(j.renamed)toast("已重命名为 "+j.name);
      UP.idx++;upNext();
    }else if(!UP.recv&&xhr.status===409&&j&&j.code==="exists"){
      UP.xhr=null;
      if(UP.batch)upFail("同名冲突："+label+"（预检后被占用）");
      else _askConflict(f.name);
    }else{
      upFail((j&&j.error)||("上传失败（HTTP "+xhr.status+"）"));
    }
  };
  xhr.onerror=function(){if(UP.xhr===xhr)upFail("网络错误：无法连接服务");};
  xhr.onabort=function(){if(UP.xhr===xhr)upFail("已取消上传");};
  var fd=new FormData();fd.append("file",f,f.name);
  xhr.send(fd);
}
function upCancel(){
  if(MOV.job){movCancelJob();return;}
  if(MOV.busy){if(MOV.ctrl)MOV.ctrl.abort();return;}
  if(UP.waiting){_cancelConflict();return;}
  if(UP.xhr)UP.xhr.abort();else if(UP.busy)upFail("已取消上传");
}

/* 拖拽上传——整页接管拖放，复用 upStart 的多文件队列/进度/取消语义。
   文件夹上传仍不做；回收站/预览模式/灯箱打开时不接收。*/
var _dragDepth=0;
function _hasFiles(e){
  try{var t=e.dataTransfer&&e.dataTransfer.types;
    return !!(t&&Array.prototype.indexOf.call(t,"Files")>=0);}catch(err){return false;}
}
function _dropOK(){if(RECV_VIEW||SERVE_UPLOAD)return true;
  return !!(SERVICE&&!TRASH_VIEW&&!SHARES_VIEW&&!PV_VIEW
  &&!HOSTING_VIEW&&!EDITED_VIEW&&!PLUGIN_VIEW
  &&!(ROOTS.length>1&&!state.filters.dir));}
function _serveDrop(dt,cb){
  var items=dt&&dt.items;
  if(!items||!items.length){
    var fs=dt&&dt.files?Array.prototype.slice.call(dt.files):[];
    cb(fs.map(function(f){return {file:f,rel:""};}));return;
  }
  var out=[],dirs=[],pending=0,started=false;
  function finish(){if(started&&pending===0)cb(out,dirs);}
  function walk(entry,base){
    pending++;
    if(!entry){pending--;finish();return;}
    if(entry.isFile){
      entry.file(function(f){out.push({file:f,rel:base+f.name});pending--;finish();},
                 function(){pending--;finish();});
    }else if(entry.isDirectory){
      var rel=base+entry.name;
      dirs.push(rel);                       /* 空目录也保留*/
      var reader=entry.createReader();
      var read=function(){
        reader.readEntries(function(entries){
          if(!entries.length){pending--;finish();return;}
          for(var i=0;i<entries.length;i++)walk(entries[i],rel+"/");
          read();
        },function(){pending--;finish();});
      };
      read();
    }else{pending--;finish();}
  }
  for(var i=0;i<items.length;i++){
    var it=items[i];if(!it||it.kind!=="file")continue;
    var en=it.webkitGetAsEntry?it.webkitGetAsEntry():null;
    if(en)walk(en,"");
    else{var f=it.getAsFile?it.getAsFile():null;if(f)out.push({file:f,rel:""});}
  }
  started=true;finish();
}
function _relHidden(rel){
  var a=String(rel||"").split("/");
  for(var i=0;i<a.length;i++)if(a[i].charAt(0)===".")return true;
  return false;
}
/* 文件夹拖放——先 /upload/plan 整批预检，再建目录、逐文件上传。*/
function folderStart(items,dirs){
  var target=uploadTarget();
  if(!target){toast(ROOTS.length>1?"请先进入某个根目录再上传":"无法确定上传目录");return;}
  var files=[],cleanDirs=[],skipped=0;
  (items||[]).forEach(function(x){
    if(!x||!x.file)return;
    if(!x.rel)x.rel=x.file.name;              /* 无 webkitGetAsEntry 的平铺文件*/
    if(_relHidden(x.rel)){skipped++;return;}
    files.push(x);
  });
  (dirs||[]).forEach(function(rel){
    if(_relHidden(rel)){skipped++;return;}
    cleanDirs.push(rel);
  });
  if(!files.length&&!cleanDirs.length){
    toast("没有可上传的文件"+(skipped?"（跳过 "+skipped+" 个隐藏项）":""));return;
  }
  UP.busy=true;UP.folder=true;UP.batch=false;UP.dir=target;UP.waiting=false;
  UP.loaded=0;UP.total=0;UP.idx=0;UP.ok=0;UP.skip=skipped;
  post("/upload/plan",{dir:target,files:files.map(function(x){
    return {rel:x.rel,size:x.file.size};
  }),dirs:cleanDirs}).then(function(j){
    if(!j||!j.success){
      UP.busy=false;UP.folder=false;
      toast((j&&j.error)||"预检失败");return;
    }
    if(j.blocked&&j.blocked.length){
      UP.busy=false;UP.folder=false;
      toast("失败："+j.blocked[0].reason);return;
    }
    if(j.conflicts&&j.conflicts.length){
      BATCH={files:files,dirs:cleanDirs,skipped:skipped};
      _askBatchConflict(j.conflicts);return;
    }
    _startFolderUpload(files,cleanDirs,null,skipped);
  }).catch(function(){
    UP.busy=false;UP.folder=false;toast("失败：无法连接服务");
  });
}
function _startFolderUpload(files,dirs,strategy,skipped){
  function startFiles(){
    if(!files.length){
      UP.busy=false;UP.folder=false;upReset();rescan(true,true);
      toast("已创建 "+dirs.length+" 个文件夹"+
        (skipped?"，跳过 "+skipped+" 个隐藏项":""));return;
    }
    UP.queue=files.map(function(x){return {file:x.file,rel:x.rel};});
    UP.idx=0;UP.ok=0;UP.skip=skipped||0;UP.batch=true;UP.folder=true;
    UP.strategy=strategy||null;UP.oneStrategy=null;UP.waiting=false;
    UP.loaded=0;UP.total=0;upShow();upNext();
  }
  if(!dirs.length){startFiles();return;}
  post("/upload/dirs",{dir:UP.dir,dirs:dirs}).then(function(j){
    if(!j||!j.success){upFail((j&&j.error)||"创建目录失败");return;}
    startFiles();
  }).catch(function(){upFail("失败：无法连接服务");});
}

document.addEventListener("dragenter",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  e.preventDefault();_dragDepth++;$("dropZone").hidden=false;});
document.addEventListener("dragover",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect="copy";
  $("dropZone").hidden=false;});
document.addEventListener("dragleave",function(e){
  if(!_hasFiles(e)||!_dropOK())return;
  _dragDepth=Math.max(0,_dragDepth-1);
  if(!_dragDepth)$("dropZone").hidden=true;});
document.addEventListener("drop",function(e){
  if(!_hasFiles(e))return;
  e.preventDefault();_dragDepth=0;$("dropZone").hidden=true;
  if(SERVE_UPLOAD){
    _serveDrop(e.dataTransfer,function(items){
      if(!items.length){toast("没有可上传的文件");return;}
      serveUpload(items,true);
    });
    return;
  }
  if(RECV_VIEW){recvDropFiles(e.dataTransfer);return;}
  if(!SERVICE)return;
  if(TRASH_VIEW){toast("回收站视图不能上传");return;}
  if(SHARES_VIEW){toast("分享视图不能上传");return;}
  if(HOSTING_VIEW||EDITED_VIEW||PLUGIN_VIEW){toast("该视图不能上传");return;}
  if(PV_VIEW){toast("请先关闭预览再拖入");return;}
  if(ROOTS.length>1&&!state.filters.dir){toast("请先在 DIR 选择根目录");return;}
  if(UP.busy){toast("正在上传，请稍候");return;}
  _serveDrop(e.dataTransfer,function(items,dirs){
    if(!items.length&&!dirs.length){toast("没有可上传的文件");return;}
    folderStart(items,dirs);
  });
});

/* 批量/文件夹下载：服务端流式打包，隐藏表单 + iframe 让浏览器直接落盘
   （不用 fetch→blob，GB 级会吃浏览器内存）。服务端不给 Content-Length，故没有百分比；
   文件夹先 `?plan=1` 统计，超软阈值确认，打包期间显示不确定动画。*/
function zipShow(msg){
  ZIP.busy=true;
  $("selBox").hidden=true;
  $("zipBox").hidden=false;
  $("zipName").textContent=msg||"正在打包…";
  $("actionbar").setAttribute("aria-busy","true");
  renderActionBar();
}
function zipHide(){
  ZIP.busy=false;
  $("zipBox").hidden=true;
  $("selBox").hidden=false;
  $("actionbar").removeAttribute("aria-busy");
  renderActionBar();
}
function zipSubmit(ks,ds,pid){
  var f=$("zipForm");
  if(!f){toast("批量下载不可用（页面被改动）");return false;}
  f.innerHTML="";                       /* 清掉上一次的项，避免重复提交累积*/
  var c=document.createElement("input");c.type="hidden";c.name="csrf";c.value=CSRF;f.appendChild(c);
  var e=document.createElement("input");e.type="hidden";e.name="e";e.value=EPOCH;f.appendChild(e);
  if(pid){
    var p=document.createElement("input");
    p.type="hidden";p.name="pid";p.value=pid;f.appendChild(p);
  }else{
    ks.forEach(function(k){var i=document.createElement("input");
      i.type="hidden";i.name="k";i.value=k;f.appendChild(i);});
    (ds||[]).forEach(function(d){var i=document.createElement("input");
      i.type="hidden";i.name="d";i.value=d;f.appendChild(i);});
  }
  f.submit();
  return true;
}
function zipDownload(){
  var ks=Object.keys(state.selected);
  var ds=SERVICE?Object.keys(state.selectedDirs):[];   /* serve 不递归目录*/
  if(SHARE_VIEW){
    if(!ks.length){toast("没有勾选任何文件");return;}
    location.href=BASE+"/zip?ords="+encodeURIComponent(ks.join(","));
    return;
  }
  if(!ks.length&&!ds.length){toast("没有勾选任何文件");return;}
  if(ZIP.busy){toast("正在打包，请稍候");return;}
  if(!ds.length){
    if(zipSubmit(ks,[]))toast("正在打包 "+ks.length+" 个文件…");
    return;
  }
  zipShow("正在统计目录…");
  post("/zip?plan=1",{files:ks,dirs:ds}).then(function(j){
    if(!j||!j.success){
      zipHide();toast("失败："+(j&&j.error||"无法统计目录"));return;
    }
    if(!j.files&&!j.dirs){zipHide();toast("没有可下载的文件");return;}
    var msg=j.files+" 个文件"+(j.bytes?"，约 "+fmt(j.bytes):"");
    if(j.warn&&!confirm("将打包 "+msg+"，可能需要较长时间。继续？")){zipHide();return;}
    zipShow("正在打包 "+j.files+" 个文件…");
    if(!zipSubmit(ks,ds,j.plan)){zipHide();return;}
    setTimeout(zipHide,600);   /* 服务端已缓存路径，响应头立即到；浏览器下载界面接管*/
  }).catch(function(){zipHide();toast("失败：无法统计目录");});
}

/* ---------- Markdown：CommonMark 子集，程序化 DOM，无原始 HTML ----------
   覆盖：标题/段落/强调/删除线/行内代码/围栏代码/引用/有序无序嵌套列表/任务列表/
   GFM 表格/hr/链接/图片/自动链接；不做公式/高亮/脚注/原始 HTML。
   安全：所有节点 createElement/textContent；URL 只允许 http(s)/mailto/相对路径，
   javascript:/data:/协议相对一律丢弃；相对图片按 `rb`（raw 基址）解析。*/
var MD_MAX=1024*1024;
function _mdDecode(s){
  return String(s==null?"":s)
    .replace(/&(amp|lt|gt|quot||nbsp);/g,function(m,k){
      return {"amp":"&","lt":"<","gt":">","quot":"\"","":"'","nbsp":"\u00a0"}[k]||m;})
    .replace(/&#x([0-9a-f]+);/gi,function(m,n){
      try{return String.fromCodePoint(parseInt(n,16));}catch(e){return m;}})
    .replace(/&#(\d+);/g,function(m,n){
      try{return String.fromCodePoint(parseInt(n,10));}catch(e){return m;}});
}
function _mdUrl(raw,base){
  var u=String(raw==null?"":raw).trim();
  /* 浏览器 URL 解析会剥掉 tab/换行；先剔控制字符，防止 java\tscript: 绕过白名单。*/
  u=u.replace(/[\u0000-\u001F\u007F]/g,"");
  if(!u)return null;
  if(u.slice(0,2)==="//")return null;
  if(/^[a-z][a-z0-9+.-]*:/i.test(u))return /^(https?|mailto):/i.test(u)?u:null;
  if(u.charAt(0)==="#")return u;
  if(u.charAt(0)==="/")return u;
  if(!base)return u;
  try{var a=document.createElement("a");a.href=base+u;return a.getAttribute("href");}
  catch(e){return null;}
}
function _mdLinkAt(text,i){
  if(text.charAt(i)!=="[")return null;
  var depth=0,j=i;
  for(;j<text.length;j++){
    var c=text.charAt(j);
    if(c==="\\"){j++;continue;}
    if(c==="[")depth++;
    else if(c==="]"){depth--;if(depth===0)break;}
  }
  if(j>=text.length||text.charAt(j+1)!=="(")return null;
  var k=j+2,depth2=0,end=-1,quote="";
  for(;k<text.length;k++){
    var ch=text.charAt(k);
    if(ch==="\\"){k++;continue;}
    if(quote){if(ch===quote)quote="";continue;}
    if(ch==="\""||ch==="'"){quote=ch;continue;}
    if(ch==="(")depth2++;
    else if(ch===")"){if(depth2===0){end=k;break;}depth2--;}
  }
  if(end<0)return null;
  var inner=text.slice(j+2,end).trim(),url=inner,title=null;
  var m=inner.match(/^(\S+)(?:\s+["'](.*)["'])?$/);
  if(m){url=m[1];title=m[2]||null;}
  return {label:text.slice(i+1,j),url:url,title:title,end:end+1};
}

/* Markdown P1/P2——脚注、引用式链接、语言角标、轻量高亮。全部 DOM/textContent。*/
var _MD_REFS={},_MD_FOOT={},_MD_FOOT_ORDER=[];
function _mdKey(s){return String(s==null?"":s).trim().toLowerCase().replace(/\s+/g," ");}
function _mdFootNum(key){
  var f=_MD_FOOT[key];if(!f)return 0;
  if(!f.num){f.num=_MD_FOOT_ORDER.length+1;_MD_FOOT_ORDER.push(key);}
  return f.num;
}
function _mdRefAt(text,i){
  if(text.charAt(i)!=="[")return null;
  var j=i,depth=0;
  for(;j<text.length;j++){
    var c=text.charAt(j);
    if(c==="\\"){j++;continue;}
    if(c==="[")depth++;
    else if(c==="]"){depth--;if(depth===0)break;}
  }
  if(j>=text.length)return null;
  var label=text.slice(i+1,j),key=_mdKey(label),end=j+1,ref=null;
  if(text.charAt(end)==="["){
    var close=text.indexOf("]",end+1);
    if(close<0)return null;
    var id=_mdKey(text.slice(end+1,close))||key;
    ref=_MD_REFS[id];end=close+1;
  }else{ref=_MD_REFS[key];}
  if(!ref)return null;
  return {label:label,url:ref.url,title:ref.title,end:end};
}
function _mdPrepare(lines){
  var out=[];
  for(var i=0;i<lines.length;i++){
    var line=lines[i];
    var fm=line.match(/^ {0,3}\[\^([^\]]+)\]:\s?(.*)$/);
    if(fm){
      var key=_mdKey(fm[1]),body=[fm[2]||""];
      i++;
      while(i<lines.length&&/^(?: {4,}|\t)/.test(lines[i])){
        body.push(lines[i].replace(/^(?: {4,}|\t)/,""));i++;
      }
      i--;
      if(key&&!_MD_FOOT[key])
        _MD_FOOT[key]={text:body.join("\n").replace(/\s+$/,""),num:0,refs:0};
      out.push("");continue;
    }
    var rm=line.match(/^ {0,3}\[([^\]^][^\]]*)\]:\s*(\S+)(?:\s+["'(](.*)["')])?\s*$/);
    if(rm){
      var rk=_mdKey(rm[1]);
      if(rk&&!_MD_REFS[rk])_MD_REFS[rk]={url:rm[2],title:rm[3]||null};
      out.push("");continue;
    }
    out.push(line);
  }
  return out;
}
var _MD_LANG={
  js:{kw:"var let const function return if else for while do switch case break continue new class extends super this try catch finally throw typeof instanceof in of delete void yield async await import export from default static get set true false null undefined",lc:"//",bc:"/*"},
  py:{kw:"def class return if elif else for while in not and or is None True False import from as try except finally raise with lambda pass break continue global nonlocal yield assert del async await",lc:"#"},
  sh:{kw:"if then else elif fi for while until do done case esac function in export local return break continue echo cd set unset source",lc:"#"},
  json:{kw:"true false null"},
  css:{kw:"",bc:"/*"},
  html:{kw:""}
};
function _mdLangOf(raw){
  var l=String(raw||"").toLowerCase().replace(/^language-/,"").split(/[\s,]/)[0];
  if(/^(js|javascript|mjs|cjs|jsx|ts|typescript|tsx)$/.test(l))return "js";
  if(/^(py|python)$/.test(l))return "py";
  if(/^(sh|bash|shell|zsh)$/.test(l))return "sh";
  if(/^json$/.test(l))return "json";
  if(/^(css|scss|less)$/.test(l))return "css";
  if(/^(html|htm|xml|svg)$/.test(l))return "html";
  return "";
}
function _mdTok(cls,text){var s=document.createElement("span");s.className="tok-"+cls;s.textContent=text;return s;}
function _mdHighlight(text,rawLang){
  var lang=_mdLangOf(rawLang);if(!lang)return null;
  if(text.length>200000||text.split("\n").length>3000)return null;
  var cfg=_MD_LANG[lang],kw=cfg.kw?(" "+cfg.kw+" "):"";
  var frag=document.createDocumentFragment(),i=0,buf="";
  function flush(){if(buf){frag.appendChild(document.createTextNode(buf));buf="";}}
  function push(cls,str){flush();frag.appendChild(_mdTok(cls,str));}
  while(i<text.length){
    var c=text.charAt(i);
    if(lang==="html"&&text.slice(i,i+4)==="<!--"){
      var hc=text.indexOf("-->",i+4);hc=hc<0?text.length:hc+3;push("c",text.slice(i,hc));i=hc;continue;
    }
    if(cfg.lc&&text.slice(i,i+cfg.lc.length)===cfg.lc){
      var le=text.indexOf("\n",i);le=le<0?text.length:le;push("c",text.slice(i,le));i=le;continue;
    }
    if(cfg.bc&&text.slice(i,i+2)===cfg.bc){
      var be=text.indexOf("*/",i+2);be=be<0?text.length:be+2;push("c",text.slice(i,be));i=be;continue;
    }
    if(c==='"'||c==="'"||(lang==="js"&&c==="`")){
      var q=c,j=i+1;
      while(j<text.length){var ch=text.charAt(j);
        if(ch==="\\"){j+=2;continue;}
        if(ch===q){j++;break;}
        j++;
      }
      push("s",text.slice(i,j));i=j;continue;
    }
    if(lang==="html"&&c==="<"){
      var gt=text.indexOf(">",i+1);
      if(gt>i){push("t",text.slice(i,gt+1));i=gt+1;continue;}
    }
    if(/[0-9]/.test(c)){
      var nm=text.slice(i).match(/^(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/);
      if(nm){push("n",nm[0]);i+=nm[0].length;continue;}
    }
    if(/[A-Za-z_$]/.test(c)){
      var id=text.slice(i).match(/^[A-Za-z_$][\w$]*/)[0];
      var after=text.slice(i+id.length);
      if(kw&&kw.indexOf(" "+id+" ")>=0)push("k",id);
      else if((lang==="css"||lang==="html")&&/^\s*:/.test(after))push("p",id);
      else if(lang==="js"&&/^\s*\(/.test(after))push("f",id);
      else buf+=id;
      i+=id.length;continue;
    }
    if(lang==="css"&&c==="@"){
      var at=text.slice(i).match(/^@[A-Za-z-]+/);
      if(at){push("k",at[0]);i+=at[0].length;continue;}
    }
    buf+=c;i++;
  }
  flush();return frag;
}
function _mdAppendFootnotes(root,base){
  var keys=_MD_FOOT_ORDER.slice();
  Object.keys(_MD_FOOT).forEach(function(k){if(keys.indexOf(k)<0)keys.push(k);});
  if(!keys.length)return;
  var sec=document.createElement("section");sec.className="md-footnotes";
  sec.appendChild(document.createElement("hr"));
  var ol=document.createElement("ol");
  keys.forEach(function(k){
    var num=_mdFootNum(k),li=document.createElement("li");
    li.id="fn-"+num;
    li.appendChild(_mdInline(_MD_FOOT[k].text,base));
    var back=document.createElement("a");back.className="fn-back";
    back.href="#fnref-"+num;back.textContent="↩";
    li.appendChild(document.createTextNode(" "));li.appendChild(back);
    ol.appendChild(li);
  });
  sec.appendChild(ol);root.appendChild(sec);
}

function _mdInline(text,base){
  var frag=document.createDocumentFragment(),buf="",i=0;
  function flush(){if(buf){frag.appendChild(document.createTextNode(_mdDecode(buf)));buf="";}}
  while(i<text.length){
    var c=text.charAt(i);
    if(c==="\\"&&i+1<text.length&&/[\\`*_{}\[\]()#+\-.!>~|]/.test(text.charAt(i+1))){
      buf+=text.charAt(i+1);i+=2;continue;
    }
    if(c==="["&&text.charAt(i+1)==="^"){
      var fend=text.indexOf("]",i+2);
      if(fend>i+2){
        var fkey=_mdKey(text.slice(i+2,fend));
        if(_MD_FOOT[fkey]){
          var fnum=_mdFootNum(fkey),first=(_MD_FOOT[fkey].refs||0)===0;
          _MD_FOOT[fkey].refs=(_MD_FOOT[fkey].refs||0)+1;
          flush();var sup=document.createElement("sup");sup.className="fnref";
          var fa=document.createElement("a");fa.href="#fn-"+fnum;fa.textContent="["+fnum+"]";
          if(first)fa.id="fnref-"+fnum;
          sup.appendChild(fa);frag.appendChild(sup);i=fend+1;continue;
        }
      }
    }
    if(c==="`"){
      var n=1;while(text.charAt(i+n)==="`")n++;
      var close=text.indexOf(new Array(n+1).join("`"),i+n);
      if(close>=0){
        flush();var code=document.createElement("code");
        code.textContent=_mdDecode(text.slice(i+n,close).replace(/\n/g," "));
        frag.appendChild(code);i=close+n;continue;
      }
    }
    if(c==="!"&&text.charAt(i+1)==="["){
      var pic=_mdLinkAt(text,i+1);if(!pic)pic=_mdRefAt(text,i+1);
      if(pic){
        flush();var pu=_mdUrl(pic.url,base);
        if(pu){
          var im=document.createElement("img");im.src=pu;
          im.alt=_mdDecode(pic.label.replace(/[*_~`]/g,""));
          im.loading="lazy";im.setAttribute("referrerpolicy","no-referrer");
          if(pic.title)im.title=_mdDecode(pic.title);
          frag.appendChild(im);
        }else{frag.appendChild(document.createTextNode(_mdDecode(pic.label)));}
        i=pic.end;continue;
      }
    }
    if(c==="["){
      var lk=_mdLinkAt(text,i);if(!lk)lk=_mdRefAt(text,i);
      if(lk){
        flush();var href=_mdUrl(lk.url,base);
        if(href){
          var a=document.createElement("a");a.href=href;a.target="_blank";
          a.rel="noopener noreferrer";if(lk.title)a.title=_mdDecode(lk.title);
          a.appendChild(_mdInline(lk.label,base));frag.appendChild(a);
        }else{frag.appendChild(_mdInline(lk.label,base));}
        i=lk.end;continue;
      }
    }
    if(c==="<"){
      var gt=text.indexOf(">",i+1);
      if(gt>i){
        var inner=text.slice(i+1,gt);
        if(/^(https?:\/\/|mailto:)/i.test(inner)){
          flush();var a2=document.createElement("a");a2.href=inner;a2.textContent=inner;
          a2.target="_blank";a2.rel="noopener noreferrer";frag.appendChild(a2);
          i=gt+1;continue;
        }
      }
    }
    if(c==="*"||c==="_"||c==="~"){
      var mark=c;
      if(c==="~"){
        if(text.charAt(i+1)!=="~"){buf+=c;i++;continue;}mark="~~";
      }else if(text.charAt(i+1)===c){mark=c+c;}
      var close2=text.indexOf(mark,i+mark.length);
      while(close2>=0&&text.charAt(close2-1)==="\\")close2=text.indexOf(mark,close2+mark.length);
      if(close2>i+mark.length){
        flush();var e=document.createElement(mark==="~~"?"del":(mark.length===2?"strong":"em"));
        e.appendChild(_mdInline(text.slice(i+mark.length,close2),base));frag.appendChild(e);
        i=close2+mark.length;continue;
      }
    }
    if(c==="\n"){
      var hard=/  $/.test(buf)||/\\$/.test(buf);
      if(hard){
        buf=buf.replace(/ {2}$/,"").replace(/\\$/,"");
        flush();frag.appendChild(document.createElement("br"));
      }else{buf+=" ";}
      i++;continue;
    }
    buf+=c;i++;
  }
  flush();return frag;
}
function _mdSplitRow(line){
  var s=String(line==null?"":line).trim();
  if(s.charAt(0)==="|")s=s.slice(1);
  if(s.charAt(s.length-1)==="|")s=s.slice(0,-1);
  var out=[],cur="",esc=false;
  for(var i=0;i<s.length;i++){
    var c=s.charAt(i);
    if(esc){cur+=c;esc=false;continue;}
    if(c==="\\"){esc=true;continue;}
    if(c==="|"){out.push(cur.trim());cur="";continue;}
    cur+=c;
  }
  out.push(cur.trim());return out;
}
function _mdTableStart(lines,i){
  if(i+1>=lines.length)return false;
  var head=_mdSplitRow(lines[i]),sep=_mdSplitRow(lines[i+1]);
  if(!head.length||head.length!==sep.length)return false;
  return sep.every(function(c){return /^:?-{2,}:?$/.test(c);});
}
function _mdTable(lines,i,parent,base){
  var head=_mdSplitRow(lines[i]),sep=_mdSplitRow(lines[i+1]);
  var aligns=sep.map(function(c){
    var l=c.charAt(0)===":",r=c.charAt(c.length-1)===":";
    return l&&r?"center":(r?"right":(l?"left":""));
  });
  var wrap=document.createElement("div");wrap.className="md-table";
  var table=document.createElement("table");
  var thead=document.createElement("thead"),tr=document.createElement("tr");
  head.forEach(function(cell,idx){
    var th=document.createElement("th");th.appendChild(_mdInline(cell,base));
    if(aligns[idx])th.style.textAlign=aligns[idx];
    tr.appendChild(th);
  });
  thead.appendChild(tr);table.appendChild(thead);
  var tbody=document.createElement("tbody"),j=i+2;
  while(j<lines.length&&lines[j].trim()!==""&&lines[j].indexOf("|")>=0){
    var cells=_mdSplitRow(lines[j]),tr2=document.createElement("tr");
    head.forEach(function(_c,idx){
      var td=document.createElement("td");td.appendChild(_mdInline(cells[idx]||"",base));
      if(aligns[idx])td.style.textAlign=aligns[idx];tr2.appendChild(td);
    });
    tbody.appendChild(tr2);j++;
  }
  table.appendChild(tbody);wrap.appendChild(table);parent.appendChild(wrap);
  return j;
}
function _mdListMarker(line){
  var m=String(line).match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
  if(!m)return null;
  var indent=m[1].replace(/\t/g,"    ").length;
  return {indent:indent,ordered:/\d/.test(m[2]),
          num:/\d/.test(m[2])?parseInt(m[2],10):null,text:m[3]};
}
function _mdList(lines,i,parent,base){
  var first=_mdListMarker(lines[i]),ordered=first.ordered;
  var list=document.createElement(ordered?"ol":"ul");
  if(ordered&&first.num&&first.num!==1)list.setAttribute("start",String(first.num));
  var baseIndent=first.indent;
  while(i<lines.length){
    var m=_mdListMarker(lines[i]);
    if(!m||m.indent!==baseIndent||m.ordered!==ordered)break;
    var li=document.createElement("li"),text=m.text,checked=null;
    var task=text.match(/^\[([ xX])\]\s+(.*)$/);
    if(task){checked=task[1].toLowerCase()==="x";text=task[2];}
    var cont=[],nested=-1;
    i++;
    while(i<lines.length){
      if(lines[i].trim()==="")break;
      var mm=_mdListMarker(lines[i]);
      if(mm&&mm.indent===baseIndent)break;
      var indent=lines[i].match(/^\s*/)[0].replace(/\t/g,"    ").length;
      if(mm&&mm.indent>baseIndent){nested=i;break;}
      if(indent>baseIndent){cont.push(lines[i].slice(Math.min(lines[i].length,baseIndent+2)));i++;continue;}
      break;
    }
    if(checked!==null){
      var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx md-task";
      cb.disabled=true;cb.checked=checked;
      cb.setAttribute("aria-label",checked?"已完成":"未完成");li.appendChild(cb);
    }
    var body=[text].concat(cont).join("\n");
    if(body)li.appendChild(_mdInline(body,base));
    if(nested>=0)i=_mdList(lines,nested,li,base);
    list.appendChild(li);
    if(i<lines.length&&lines[i].trim()==="")break;
  }
  parent.appendChild(list);return i;
}
function _mdBlockStart(lines,i){
  var line=lines[i];
  if(/^\s*$/.test(line))return true;
  if(/^ {0,3}(`{3,}|~{3,})/.test(line))return true;
  if(/^ {0,3}#{1,6}\s+/.test(line))return true;
  if(/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line))return true;
  if(/^ {0,3}>/.test(line))return true;
  if(_mdTableStart(lines,i))return true;
  if(_mdListMarker(line))return true;
  return false;
}
function _mdBlocks(lines,start,end,parent,base){
  var i=start;
  while(i<end){
    var line=lines[i];
    if(/^\s*$/.test(line)){i++;continue;}
    var fence=line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if(fence){
      var mark=fence[1].charAt(0),n=fence[1].length,code=[];
      i++;
      while(i<end){
        var cm=lines[i].match(/^ {0,3}(`{3,}|~{3,})\s*$/);
        if(cm&&cm[1].charAt(0)===mark&&cm[1].length>=n){i++;break;}
        code.push(lines[i]);i++;
      }
      var pre=document.createElement("pre");pre.className="md-code";
      if(fence[2].trim())pre.setAttribute("data-lang",fence[2].trim());
      var ce=document.createElement("code");
      var hl=_mdHighlight(code.join("\n"),fence[2].trim());
      if(hl)ce.appendChild(hl);else ce.textContent=code.join("\n");
      pre.appendChild(ce);parent.appendChild(pre);continue;
    }
    var h=line.match(/^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/);
    if(h){
      var hel=document.createElement("h"+h[1].length);
      hel.appendChild(_mdInline(h[2],base));parent.appendChild(hel);i++;continue;
    }
    if(i+1<end&&!/^\s*$/.test(line)&&line.indexOf("|")<0
       &&!/^ {0,3}(`{3,}|~{3,})/.test(line)&&!/^ {0,3}#{1,6}\s+/.test(line)
       &&!/^ {0,3}>/.test(line)&&!_mdListMarker(line)
       &&!/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)){
      var se=lines[i+1].match(/^ {0,3}(=+|-+)\s*$/);
      if(se){
        var sh=document.createElement("h"+(se[1].charAt(0)==="="?1:2));
        sh.appendChild(_mdInline(line.replace(/^\s+|\s+$/g,""),base));
        parent.appendChild(sh);i+=2;continue;
      }
    }
    if(/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)){
      parent.appendChild(document.createElement("hr"));i++;continue;
    }
    if(/^ {0,3}>/.test(line)){
      var inner=[];
      while(i<end&&(/^ {0,3}>/.test(lines[i])||/^\s*$/.test(lines[i]))){
        inner.push(lines[i].replace(/^ {0,3}>\s?/,""));i++;
      }
      var bq=document.createElement("blockquote");
      _mdBlocks(inner,0,inner.length,bq,base);parent.appendChild(bq);continue;
    }
    if(_mdTableStart(lines,i)){i=_mdTable(lines,i,parent,base);continue;}
    if(_mdListMarker(line)){i=_mdList(lines,i,parent,base);continue;}
    var para=[];
    while(i<end&&!/^\s*$/.test(lines[i])&&!_mdBlockStart(lines,i)){
      para.push(lines[i]);i++;
    }
    if(para.length){
      var p=document.createElement("p");p.appendChild(_mdInline(para.join("\n"),base));
      parent.appendChild(p);
    }else{i++;}
  }
}
function mdRender(src,base){
  var lines=String(src==null?"":src).replace(/\r\n?/g,"\n").split("\n");
  _MD_REFS={};_MD_FOOT={};_MD_FOOT_ORDER=[];
  lines=_mdPrepare(lines);
  var root=document.createElement("div");root.className="md";
  _mdBlocks(lines,0,lines.length,root,base||"");
  _mdAppendFootnotes(root,base||"");
  return root;
}

/* ---------- 灯箱（..； 文本源码/编辑） ----------*/
var lbIdx=-1,lbSet=[],_lbGen=0;
var LBED={on:false,dirty:false,orig:"",buf:"",saving:false,key:null};
var PV_NET=false;   /* 本次预览是否允许联网；每次打开/切换文件复位*/
/* 预览从 #lb 浮层改为 .mn 内嵌视图。PV_VIEW 只切换壳的显隐，
   渲染/编辑仍复用原灯箱函数；dock 用无边框图标。*/
var PV_VIEW=false;
/* .txt reading reflow。REFLOW 是全局偏好；>1 MiB 默认 raw，按文件手动开启。*/
var REFLOW=lsGet("peek-reflow")!=="0";
var REFLOW_LIMIT=1048576;
var REFLOW_LARGE={};
/* 源码行号（仅只读文本预览；与 reflow 互斥；默认关）*/
var LINES=lsGet("peek-lines")==="1";
var LINES_MAX=10000;
var MD_TASKS=[];
function _pvChrome(){
  var mn=document.querySelector(".mn");if(mn)mn.classList.toggle("pv-mode",PV_VIEW);
  var pane=$("pvPane");if(pane)pane.hidden=!PV_VIEW;
  var pv=$("pv");if(pv)pv.hidden=!PV_VIEW;
  var ph=$("pvHead");if(ph)ph.hidden=!PV_VIEW;
  var pa=$("pvActs");if(pa)pa.hidden=!PV_VIEW;
  var pi=$("pvInfo");if(pi)pi.hidden=!PV_VIEW;
}
/* 预览全屏（只在本会话内；退出预览即还原，不写 localStorage）。*/
function _pvFullOn(){return document.documentElement.classList.contains("pv-full");}
function _pvFullSet(on){
  on=!!on&&PV_VIEW;
  document.documentElement.classList.toggle("pv-full",on);
  _syncLbRename();                          /* 全屏不显示点名改名入口*/
  var b=$("lbFull");if(!b)return;
  b.setAttribute("aria-pressed",on?"true":"false");
  var t=on?"exit fullscreen":"fullscreen";
  b.title=t;b.setAttribute("aria-label",t);
}
function _pvFullToggle(){
  if(!PV_VIEW)return;
  _pvFullSet(!_pvFullOn());
  var b=$("pvBody");if(b)b.focus();
}
/* 预览的实际滚动容器是 .md / pre.txt / .lb-ta（#pvBody 只是 flex 容器）。*/
function _pvScroller(){
  var b=$("pvBody");if(!b)return null;
  return b.querySelector(".md")||b.querySelector("pre.txt")||b.querySelector(".lb-ta")||b;
}
function _pvScrollTop(){var s=_pvScroller();return s?s.scrollTop:0;}
function _pvScrollRestore(top){var s=_pvScroller();if(s)s.scrollTop=top;}

function _pvInfo(text,dirty){
  var pi=$("pvInfo");if(!pi)return;
  pi.textContent=text;pi.classList.toggle("dirty",!!dirty);
}
function _pvFreeze(on){
  /* 编辑态冻结 download/新窗口/翻页；锚点没有 disabled，用 aria-disabled + 移出 Tab 序。*/
  ["lbDl","lbRaw"].forEach(function(id){
    var a=$(id);if(!a)return;
    a.setAttribute("aria-disabled",on?"true":"false");
    if(on)a.setAttribute("tabindex","-1");else a.removeAttribute("tabindex");
  });
  ["lbPrev","lbNext"].forEach(function(id){var b=$(id);if(b)b.disabled=!!on;});
}
function _pvCanLeave(){
  /* 编辑中不允许从侧栏/搜索/刷新等列表级入口悄悄退出，避免丢掉 textarea 缓冲。*/
  if(PV_VIEW&&LBED.on){toast("先保存或退出编辑");return false;}
  return true;
}
/* 桌面平铺保留预览；列表级操作只更新 lbSet，当前文件被筛掉才关闭。
   手机仍是“预览替换列表”，列表级操作继续关闭预览。*/
function _pvKeepOnListChange(){
  if(!PV_VIEW)return true;
  if(!_pvCanLeave())return false;
  if(window.innerWidth<=820){closeLb(true);return true;}
  var cur=_lbX();if(!cur)return true;
  var list=filtered(),idx=-1;
  for(var i=0;i<list.length;i++){if(list[i].k===cur.k){idx=i;break;}}
  if(idx<0){closeLb(true);return true;}
  lbSet=list;lbIdx=idx;
  return true;
}
function _pvFocusRow(k){
  if(!k)return false;
  var rows=document.querySelectorAll("#content [data-key]");
  for(var i=0;i<rows.length;i++){
    if(rows[i].getAttribute("data-key")===k){
      var a=rows[i].querySelector("td.name a");if(a){a.focus();return true;}
    }
  }
  return false;
}
function _lbX(){return (lbIdx>=0&&lbSet[lbIdx])||null;}
function _lbTextual(x){return !!(x&&(x.t==="txt"||x.tx));}
function _lbEditable(x){
  if(!x||!x.w||(x.s||0)>2097152)return false;
  if(SERVICE)return true;
  if(!SHARE_VIEW||!SHARE_ALLOW_EDIT)return false;
  return !(SHARE_EDIT_CAP>0&&SHARE_EDIT_BYTES+(x.s||0)>SHARE_EDIT_CAP);
}
function _lbRenameOK(x){
  /* 只有 run + 可写根 + 普通预览且非全屏/分享/编辑态才允许点名改名。*/
  if(!x||!x.rn||!SERVICE||SHARE_VIEW)return false;
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW)return false;
  if(LBED.on||_pvFullOn())return false;
  return true;
}
function _syncLbRename(){
  if(!PV_VIEW)return;
  var b=$("lbCap");if(!b)return;
  var can=_lbRenameOK(_lbX());
  b.classList.toggle("rn",can);
  b.title=can?"点击重命名（在顶部命令行输入）":"";
}
function _lbPvUrl(x){
  var u=x&&(PV_NET&&x.pvn?x.pvn:x.pv);   /* 联网版是另一个签名 token*/
  if(!u)return "";
  return u+(u.indexOf("?")>=0?"&":"?")+"v="+encodeURIComponent(x.mt||0);
}
function _lbEditBtn(on,label){
  var b=$("lbEdit");if(!b)return;
  b.innerHTML=svgIcon(on?"eye":"edit",16);   /* 编辑态：eye=save；预览态：铅笔=edit*/
  b.setAttribute("data-icon",on?"eye":"edit");b.setAttribute("data-icon-size","16");
  b.setAttribute("aria-label",label);b.title=label;
  b.setAttribute("aria-pressed",on?"true":"false");
}
function _lbResetEdit(){LBED={on:false,dirty:false,orig:"",buf:"",saving:false,key:null};}
function openLb(k,trigger){
  endCmd();                                  /* 进入预览即取消未提交的命令*/
  var _dlx=byKey(k);
  /* 服务模式 html/svg 点击进灯箱默认沙箱渲染；disk/其它下载专用仍直接下载。*/
  if(_dlx&&_dlx.dl&&!_dlx.tx){location.href=_dlx.d||_dlx.u;return;}
  lbSet=filtered();
  if(SHARE_VIEW)lbSet=lbSet.filter(function(x){return !x.dl;});  /* 只翻可预览项*/
  lbIdx=-1;
  for(var i=0;i<lbSet.length;i++){if(lbSet[i].k===k){lbIdx=i;break;}}
  if(lbIdx<0){
    if(SHARE_VIEW)return;                 /* 分享兜底也不得把非预览项塞进灯箱*/
    var j=fileIdx(k);if(j<0)return;lbSet=F;lbIdx=j;
  }
  PV_NET=false;                            /* 每次打开预览复位为离线*/
  _lbResetEdit();
  _rememberFocus(trigger);showLb();setTimeout(function(){var b=$("pvBody");if(b&&PV_VIEW)b.focus();},0);
}
function _lbIsMd(x){return !!(x&&/\.(md|markdown)$/i.test(x.n||""));}
/* 把硬折行合并为自然段（只用于 .txt 的显示；不写盘）。
   块级启发式刻意保守：代码/日志/CSV/诗行通常因短行、缩进、多空格或代码字符被保留原样。*/
var _REF_CJK=/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\u3040-\u30ff\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6]/g;
var _REF_CJK_CHAR=/[\u3040-\u30ff\u3400-\u9fff\u3000-\u303f\uff00-\uffef\u2018\u2019\u201c\u201d\u2026\u2014]/;
var _REF_SENT=".!?:;”’\"'";
var _REF_CODE_CHARS="{}<>;=()[]";
var _REF_CODE_START=/^\s*(?:def |class |import |from |#|\/\/|\/\*|\* |\{|\}|<[a-zA-Z\/!]|@[A-Za-z]|[\w.]+\([^)]*\)\s*;?\s*$)/;
function _dispWidth(s){
  var n=String(s).length,m=String(s).match(_REF_CJK);
  return n+(m?m.length:0);
}
function _reflowTableish(line){
  var body=line.replace(/^[ \u3000]+/,"");
  if(line.indexOf("\t")>=0)return true;
  if(/ {3,}/.test(body))return true;
  var re=/ {2,}/g,m;
  while((m=re.exec(body))){
    if(m.index===0||_REF_SENT.indexOf(body.charAt(m.index-1))<0)return true;
  }
  return false;
}
function _reflowProse(block){
  if(block.length<2)return false;
  var n=block.length,long=0,max=0,i;
  for(i=0;i<n;i++){
    var w=_dispWidth(block[i]);
    if(w>max)max=w;
    if(w>=45)long++;
  }
  if(max>110||long<n*0.8)return false;
  for(i=0;i<n;i++){
    var line=block[i],body=line.replace(/^[ \u3000]+/,"");
    var indent=line.slice(0,line.length-body.length);
    if(_dispWidth(indent)>4)return false;
    if(_reflowTableish(line))return false;
    if(/^\s*([-*+>#|]|\d+[.)])\s/.test(line))return false;
    if(line.replace(/[ \t]+$/,"").slice(-1)==="-")return false;
    if(_REF_CODE_START.test(line))return false;
    var cc=0;
    for(var k=0;k<line.length;k++){
      if(_REF_CODE_CHARS.indexOf(line.charAt(k))>=0)cc++;
    }
    if(cc>=3)return false;
    if("{}[]<>".indexOf(body.charAt(0))>=0)return false;
  }
  return true;
}
function _reflowText(src){
  var text=String(src==null?"":src).replace(/\r\n?/g,"\n");
  var lines=text.split("\n"),out=[],i=0;
  while(i<lines.length){
    if(!lines[i].trim()){out.push(lines[i]);i++;continue;}
    var j=i;
    while(j<lines.length&&lines[j].trim())j++;
    var block=lines.slice(i,j);
    if(_reflowProse(block)){
      var indent=(block[0].match(/^[ \u3000]{0,4}/)||[""])[0];
      var para=block[0].replace(/^[ \u3000]+/,"").replace(/[ \t]+$/,"");
      for(var k=1;k<block.length;k++){
        var piece=block[k].replace(/^[ \u3000]+/,"").replace(/[ \t]+$/,"");
        if(!piece)continue;
        var a=para.charAt(para.length-1),b=piece.charAt(0);
        var sep=(_REF_CJK_CHAR.test(a)&&_REF_CJK_CHAR.test(b))?"":" ";
        if(para.slice(-1)===" ")sep="";
        para+=sep+piece;
      }
      out.push(indent+para);
    }else{
      for(var z=0;z<block.length;z++)out.push(block[z]);
    }
    i=j;
  }
  return out.join("\n");
}
function _lbReflowable(x){return !!(x&&x.t==="txt"&&/\.txt$/i.test(x.n||""));}
function _lbReflowOn(x){
  if(!x)return false;
  if((x.s||0)>REFLOW_LIMIT)return !!REFLOW_LARGE[x.k];
  return REFLOW;
}
function _lbLineable(x){return !!(x&&x.t==="txt"&&!_lbIsMd(x));}
function _syncLinesBtn(x){
  var b=$("lbLines");if(!b)return;
  var show=!!(PV_VIEW&&x&&_lbLineable(x)&&(!LBED.on||!_lbEditNarrow()));
  b.hidden=!show;
  if(!show)return;
  b.setAttribute("aria-pressed",LINES?"true":"false");
  b.title=LINES?"line numbers on; click to hide"
               :"show source line numbers (turns reflow off)";
  b.setAttribute("aria-label",b.title);
}
function _linesPre(text){
  var pre=document.createElement("pre");pre.className="txt ln";
  var lines=text.split("\n");
  pre.style.setProperty("--ln-w", Math.max(2, String(lines.length).length) + "ch");
  for(var i=0;i<lines.length;i++){
    var row=document.createElement("span");row.className="lnr";
    row.setAttribute("data-n",String(i+1));
    row.textContent=lines[i]===""?" ":lines[i];
    pre.appendChild(row);
  }
  return pre;
}
function _lbToggleLines(){
  var x=_lbX();
  if(!PV_VIEW||!x||!LBED.key||LBED.key!==x.k||!_lbLineable(x))return;
  LINES=!LINES;lsSet("peek-lines",LINES?"1":"0");
  if(LINES){REFLOW=false;lsSet("peek-reflow","0");REFLOW_LARGE[x.k]=false;}
  if(LBED.on){
    _lbEditApplyLines(x);
    var ta=document.querySelector("#pvBody .lb-ta");
    if(LINES&&ta&&ta.value.split("\n").length>LINES_MAX)
      toast("行号仅支持 ≤"+LINES_MAX+" 行，编辑态未显示行号");
    _syncLinesBtn(x);
    return;
  }
  var top=_pvScrollTop();
  _lbRender(x,LBED.buf||"");
  _pvScrollRestore(top);
}
/* 编辑态行号 gutter——只在 PC + lines 开 + 行数上限内插入；wrap=off 保证源行对齐*/
function _lbEditNarrow(){
  return !!(window.matchMedia&&window.matchMedia("(max-width:820px)").matches);
}
function _lbLnRefresh(ta,pre){
  var n=ta.value.split("\n").length;
  pre.style.setProperty("--ln-w", Math.max(2, String(n).length) + "ch");
  if(pre.getAttribute("data-n")!==String(n)){
    var out=[];for(var i=1;i<=n;i++)out.push(String(i));
    pre.textContent=out.join("\n");
    pre.setAttribute("data-n",String(n));
  }
  /* gutter 自身保持不动、滚内容——对元素做 translateY 会把整个 gutter 移出视口，
     滚动后只剩顶部一段数字（用户实测）。textarea 与 gutter 的 scrollHeight 一致，
     直接同步 scrollTop 即可逐行对齐。*/
  pre.scrollTop=ta.scrollTop;
}
function _lbEditApplyLines(x){
  var ed=document.querySelector("#pvBody .lb-ed"),ta=ed&&ed.querySelector(".lb-ta");
  if(!ed||!ta)return;
  var pre=ed.querySelector(".lb-ln");
  var n=ta.value.split("\n").length;
  var want=!!(LBED.on&&LINES&&_lbLineable(x)&&!_lbEditNarrow()&&n<=LINES_MAX);
  if(want&&!pre){
    pre=document.createElement("pre");
    pre.className="lb-ln";pre.setAttribute("aria-hidden","true");
    var top=ta.scrollTop,left=ta.scrollLeft,s=ta.selectionStart,e=ta.selectionEnd;
    ed.insertBefore(pre,ta);
    ed.classList.add("has-ln");ta.classList.add("has-ln");ta.setAttribute("wrap","off");
    _lbLnRefresh(ta,pre);
    ta.scrollTop=top;ta.scrollLeft=left;
    try{ta.setSelectionRange(s,e);}catch(err){}
    pre.scrollTop=ta.scrollTop;
  }else if(want&&pre){
    _lbLnRefresh(ta,pre);
  }else if(!want&&pre){
    var top2=ta.scrollTop,left2=ta.scrollLeft,s2=ta.selectionStart,e2=ta.selectionEnd;
    pre.parentNode.removeChild(pre);
    ed.classList.remove("has-ln");ta.classList.remove("has-ln");ta.removeAttribute("wrap");
    ta.scrollTop=top2;ta.scrollLeft=left2;
    try{ta.setSelectionRange(s2,e2);}catch(err){}
  }
}
/* 进入编辑先显示 editing；只有真正改过内容才亮 * / modified*/
function _lbEditDirty(){
  var b=$("pvhDirty");if(b)b.hidden=!LBED.dirty;
  var db=$("pvDirty");if(db)db.hidden=!(LBED.on&&LBED.dirty);
  _pvInfo(LBED.dirty?"modified":"editing",LBED.dirty);
}
function _syncReflowBtn(x,used){
  var b=$("lbReflow");if(!b)return;
  var show=!!(PV_VIEW&&x&&_lbReflowable(x)&&!LBED.on);
  b.hidden=!show;
  if(!show)return;
  var on=_lbReflowOn(x);
  b.textContent=on?"reflow":"original";
  b.setAttribute("aria-pressed",on?"true":"false");
  b.title=on?((used===false)?"reflow is on, but no paragraph looked hard-wrapped; showing original"
                              :"reflowed for reading; click to show original line breaks")
             :"original line breaks; click to reflow for reading";
  b.setAttribute("aria-label",b.title);
}
/* 预览头尾部的 share；编辑态/分享接收页/预览模式关闭时不显示。*/
function _syncShareBtn(x){
  var b=$("lbShare");if(!b)return;
  b.hidden=!(SERVICE&&!SHARE_VIEW&&PV_VIEW&&x&&!LBED.on);
}
/* 预览头 hosting；与 link 同条件，但覆盖所有预览类型。*/
function _syncHostingBtn(x){
  var b=$("lbHosting");if(!b)return;
  b.hidden=!(SERVICE&&!SHARE_VIEW&&PV_VIEW&&x&&!LBED.on);
}
/* online 开关——只在服务模式、非接收页、HTML、非编辑态显示；默认关。*/
function _syncNetBtn(x){
  var b=$("lbNet");if(!b)return;
  b.hidden=!(SERVICE&&!SHARE_VIEW&&PV_VIEW&&x&&x.pvn&&x.t==="html"&&!LBED.on);
  b.setAttribute("aria-pressed",PV_NET?"true":"false");
  b.title=PV_NET?"页面可联网（点击关闭）":"允许页面联网（默认关闭）";
  b.setAttribute("aria-label",PV_NET?"页面可联网":"允许页面联网");
}
function _lbToggleNet(){
  var x=_lbX();
  if(!PV_VIEW||!x||!x.pvn||LBED.on)return;
  PV_NET=!PV_NET;
  showLb();                                /* 重建 iframe：换用 pv / pvn*/
}
function _lbToggleReflow(){
  var x=_lbX();
  if(!PV_VIEW||!x||LBED.on||!LBED.key||LBED.key!==x.k||!_lbReflowable(x))return;
  if((x.s||0)>REFLOW_LIMIT)REFLOW_LARGE[x.k]=!_lbReflowOn(x);
  else{REFLOW=!REFLOW;lsSet("peek-reflow",REFLOW?"1":"0");}
  if(_lbReflowOn(x)&&LINES){LINES=false;lsSet("peek-lines","0");}
  var top=_pvScrollTop();
  _lbRender(x,LBED.buf||"");
  _pvScrollRestore(top);
}
/* 任务框按渲染顺序映射到源码任务标记；数量不一致就保持只读（fail-safe）。*/
function _mdTaskOffsets(src){
  var out=[],lines=String(src==null?"":src).split("\n"),pos=0,fence=false,mark="",flen=0;
  for(var i=0;i<lines.length;i++){
    var line=lines[i],mf=line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if(!fence&&mf){fence=true;mark=mf[1].charAt(0);flen=mf[1].length;pos+=line.length+1;continue;}
    if(fence){
      var cf=line.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
      if(cf&&cf[1].charAt(0)===mark&&cf[1].length>=flen)fence=false;
      pos+=line.length+1;continue;
    }
    var logical=line.replace(/^(?: {0,3}> ?)+/,"");
    var m=logical.match(/^(\s*)([-*+]|\d+[.)])\s+\[([ xX])\]\s+/);
    if(m){
      var at=line.indexOf(m[2]);
      var br=line.indexOf("[",at+m[2].length);
      if(br>=0)out.push({offset:pos+br+1,checked:m[3].toLowerCase()==="x"});
    }
    pos+=line.length+1;
  }
  return out;
}
function _mdWireTasks(x,root,text){
  var boxes=root.querySelectorAll("input.md-task");
  if(!boxes.length)return;
  /* 分享页用 tk（编辑开放即可，不看剩余轮数）；主人页仍用 w*/
  var can=!!(x&&((SERVICE&&x.w)||(SHARE_VIEW&&x.tk))&&(x.s||0)<=MD_MAX);
  var tasks=can?_mdTaskOffsets(text):[];
  if(!can||tasks.length!==boxes.length){
    for(var i=0;i<boxes.length;i++)boxes[i].disabled=true;
    return;
  }
  MD_TASKS=tasks;
  for(var i=0;i<boxes.length;i++){
    (function(i){
      var cb=boxes[i];
      cb.disabled=false;
      cb.setAttribute("data-task",String(i));
      cb.title="click to toggle and save";
      cb.setAttribute("aria-label",(cb.checked?"已完成":"未完成")+"（点击切换并保存）");
    })(i);
  }
}
function _mdTaskToggle(cb){
  var i=parseInt(cb.getAttribute("data-task"),10);
  var t=MD_TASKS[i],x=_lbX();
  if(!x||!t)return;
  var src=LBED.buf||"",ch=src.charAt(t.offset);
  if(t.offset>=src.length||(ch!==" "&&ch.toLowerCase()!=="x"))return;
  var next=src.substring(0,t.offset)+(cb.checked?"x":" ")+src.substring(t.offset+1);
  _lbTaskSave(x,next);
}
function _lbTaskSave(x,content){
  LBED.saving=true;
  var top=_pvScrollTop();
  var boxes=document.querySelectorAll("#pvBody input.md-task");
  for(var i=0;i<boxes.length;i++)boxes[i].disabled=true;
  /* 分享页走受限任务路由（不耗轮、不留 revision）；主人页仍走 /fs/write。*/
  var path=SHARE_VIEW?("/t/"+encodeURIComponent(x.k)):"/fs/write";
  var payload=SHARE_VIEW?{content:content,mt:x.mt}:{key:x.k,content:content,mt:x.mt};
  post(path,payload).then(function(r){
    LBED.saving=false;
    if(!r||!r.success){
      var msg=(r&&r.error)||"保存失败";
      toast("失败："+msg);
      if(msg.indexOf("已被修改")>=0){_lbText(x);return;}
      _lbRender(x,LBED.buf||content);
      _pvScrollRestore(top);
      return;
    }
    x.s=r.s;x.mt=r.mt;LBED.buf=content;LBED.orig=content;LBED.dirty=false;
    _lbRender(x,content);                     /* 成功静默；重渲染后勾选状态来自源码*/
    _pvScrollRestore(top);
  }).catch(function(){
    LBED.saving=false;
    toast("失败：无法连接");
    _lbRender(x,LBED.buf||content);
    _pvScrollRestore(top);
  });
}
function _lbRender(x,text){
  var body=$("pvBody");body.innerHTML="";MD_TASKS=[];
  if(_lbIsMd(x)){
    if(text.length>MD_MAX){
      toast("文件较大，未渲染 Markdown");body.appendChild(el("pre","txt",text));_syncReflowBtn(x);return;
    }
    try{
      var root=mdRender(text,x.rb||"");
      body.appendChild(root);
      _mdWireTasks(x,root,text);
      _syncReflowBtn(x);_syncLinesBtn(x);
      return;
    }catch(e){}
  }
  var shown=(!LINES&&_lbReflowable(x)&&_lbReflowOn(x))?_reflowText(text):text;
  if(LINES&&_lbLineable(x)&&shown.split("\n").length>LINES_MAX){
    toast("行号仅支持 ≤"+LINES_MAX+" 行，已显示纯文本");
    body.appendChild(el("pre","txt",shown));
  }else if(LINES&&_lbLineable(x)){
    body.appendChild(_linesPre(shown));
  }else{
    body.appendChild(el("pre","txt",shown));
  }
  _syncReflowBtn(x,shown!==text);_syncLinesBtn(x);
}
function _lbText(x){
  var body=$("pvBody"),ed=$("lbEdit"),gen=++_lbGen;
  if((x.s||0)>2097152){
    body.appendChild(el("pre","txt","文件较大（"+fmt(x.s)+"），行内不加载，请下载查看。"));
    ed.hidden=true;return;
  }
  var pre=el("pre","txt","加载中…");body.appendChild(pre);
  fetch(x.u).then(function(r){return r.arrayBuffer();}).then(function(buf){
    if(gen!==_lbGen)return;                 /* 已切到别的文件：丢弃过期响应*/
    var t;
    try{t=new TextDecoder("utf-8",{fatal:true}).decode(buf);}
    catch(e){pre.textContent="该文件不是 UTF-8，无法行内预览/编辑，请下载查看。";ed.hidden=true;return;}
    LBED.key=x.k;LBED.orig=t;LBED.buf=t;LBED.dirty=false;
    _lbRender(x,t);
    if(_lbEditable(x)){ed.hidden=false;ed.disabled=false;}
  }).catch(function(){
    if(gen!==_lbGen)return;
    pre.textContent="读取失败，请下载查看。";ed.hidden=true;
  });
}
function _lbEditor(x){
  var body=$("pvBody");body.innerHTML="";
  var wrap=el("div","lb-ed");
  var ta=el("textarea","lb-ta");ta.value=LBED.buf;ta.spellcheck=false;
  ta.setAttribute("aria-label","编辑 "+x.n);
  ta.addEventListener("input",function(){
    LBED.buf=ta.value;
    var dirty=LBED.buf!==LBED.orig;
    if(dirty!==LBED.dirty){LBED.dirty=dirty;_lbEditDirty();}
    var pre=wrap.querySelector(".lb-ln");
    if(pre){
      if(LBED.buf.split("\n").length>LINES_MAX){
        _lbEditApplyLines(x);
        toast("行号仅支持 ≤"+LINES_MAX+" 行，编辑态未显示行号");
      }else{
        _lbLnRefresh(ta,pre);
      }
    }
  });
  ta.addEventListener("scroll",function(){
    var pre=wrap.querySelector(".lb-ln");
    if(pre)pre.scrollTop=ta.scrollTop;
  });
  wrap.appendChild(ta);body.appendChild(wrap);
  LBED.on=true;
  $("pv").classList.add("editing");         /* 状态类保留，整框 outline 已移除*/
  $("pvhMode").hidden=false;                /* 模式由 editing 标签表达*/
  $("pvhDirty").hidden=true;                /* 干净编辑不显示 **/
  _syncLbRename();                          /* 编辑态不显示点名改名入口*/
  $("lbReflow").hidden=true;                /* 编辑态始终显示原文，不提供 reflow*/
  $("lbShare").hidden=true;                 /* 编辑态不分享未保存内容*/
  $("lbHosting").hidden=true;               /* 编辑态不发布未保存内容*/
  $("lbNet").hidden=true;                   /* 编辑态不联网预览*/
  _lbEditApplyLines(x);                     /* lines 开时加源码行号 gutter*/
  _syncLinesBtn(x);                         /* 编辑态保留 lines 开关（PC）*/
  _pvFreeze(true);                          /* 冻结 download/新窗口/翻页；不隐藏不跳位*/
  _lbEditBtn(true,"save");
  renderActionBar();
  _lbEditDirty();                           /* 干净态 editing 而非 modified*/
  ta.focus();
}
function _lbPreview(){
  LBED.on=false;LBED.saving=false;
  $("pv").classList.remove("editing");
  $("pvhMode").hidden=true;                 /* 退出编辑隐藏模式标签*/
  _syncLbRename();                          /* 退出编辑后恢复点名改名入口*/
  _pvFreeze(false);
  _lbEditBtn(false,"edit");
  $("pvhDirty").hidden=true;
  var db=$("pvDirty");if(db)db.hidden=true;
  var x=_lbX();
  _syncLinesBtn(x);
  _pvInfo("preview · "+(x?fmt(x.s):""),false);
  _syncShareBtn(x);
  _syncHostingBtn(x);
  renderActionBar();
  if(x&&x.pv){showLb();return;}             /* 保存后回沙箱渲染*/
  _lbRender(x,LBED.buf||"");
}
function _lbFetchSourceForEdit(x){
  var eb=$("lbEdit"),gen=_lbGen;
  if(eb)eb.disabled=true;
  fetch(x.d||x.u).then(function(r){return r.arrayBuffer();}).then(function(buf){
    if(gen!==_lbGen)return;
    var t;
    try{t=new TextDecoder("utf-8",{fatal:true}).decode(buf);}
    catch(e){
      if(eb){eb.disabled=true;eb.title="非 UTF-8，无法查看源码";
        eb.setAttribute("aria-label",eb.title);}
      toast("该文件不是 UTF-8，无法查看源码");return;
    }
    LBED.key=x.k;LBED.orig=t;LBED.buf=t;LBED.dirty=false;
    if(eb)eb.disabled=false;
    _lbEditor(x);
  }).catch(function(){if(eb)eb.disabled=false;toast("失败：无法读取源码");});
}
function _lbEnterEdit(){
  var x=_lbX();if(!x||LBED.on||!(_lbEditable(x)))return;
  if(!SERVICE&&!SHARE_VIEW)return;
  if(LBED.key===x.k){_lbEditor(x);return;}
  _lbFetchSourceForEdit(x);                 /* 渲染态：按需拉源码*/
}
function _lbSave(exitAfter,closeAfter){
  var x=_lbX();if(!x||!LBED.on||LBED.saving)return;
  if(!LBED.dirty){if(exitAfter)_lbPreview();return;}
  LBED.saving=true;
  var eb=$("lbEdit"),cb=$("lbClose");
  if(eb)eb.disabled=true;if(cb)cb.disabled=true;
  var req;
  if(SHARE_VIEW){
    req=fetch(BASE+"/w/"+x.k,{method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({content:LBED.buf,mt:x.mt})})
      .then(function(r){return r.json();});
  }else{
    req=post("/fs/write",{key:x.k,content:LBED.buf,mt:x.mt});
  }
  req.then(function(r){
    LBED.saving=false;if(eb)eb.disabled=false;if(cb)cb.disabled=false;
    if(!r||!r.success){
      if(r&&r.code==="backup_full")SHARE_EDIT_BYTES=SHARE_EDIT_CAP;
      toast("失败："+((r&&r.error)||"保存失败"));return;
    }
    x.s=r.s;x.mt=r.mt;LBED.orig=LBED.buf;LBED.dirty=false;
    if(SHARE_VIEW){x.w=0;if(r.history_bytes!==undefined)SHARE_EDIT_BYTES=r.history_bytes;}
    toast("已保存");render();_lbEditDirty();
    if(exitAfter)_lbPreview();
    if(closeAfter)closeLb();
  }).catch(function(){
    LBED.saving=false;if(eb)eb.disabled=false;if(cb)cb.disabled=false;
    toast("失败：无法连接");
  });
}
function _lbDiscard(){LBED.dirty=false;LBED.on=false;LBED.saving=false;closeLb();}
function _pvShowDirty(){
  var db=$("pvDirty");if(db)db.hidden=false;
  var b=$("pvDiscard");if(b)b.focus();
}
function requestCloseLb(){
  if(LBED.saving)return;                    /* 保存中不关，避免“点了关闭但实际已写盘”的歧义*/
  if(LBED.on&&LBED.dirty){_pvShowDirty();return;}
  closeLb();
}
function lbEsc(){
  if(LBED.saving)return;
  if(_pvFullOn()){_pvFullSet(false);return;}  /* 先退全屏，再按才退编辑/关预览*/
  if(LBED.on){
    var db=$("pvDirty");
    if(db&&!db.hidden){db.hidden=true;return;}
    if(LBED.dirty){_pvShowDirty();return;}
    _lbPreview();return;                    /* 先退出编辑；再按一次才关灯箱*/
  }
  closeLb();
}
function showLb(){
  if(lbIdx<0||!lbSet.length)return;
  var x0=lbSet[lbIdx];
  if(SHARE_VIEW&&x0&&x0.dl){location.href=x0.d;return;}  /* HTML/SVG 翻页兜底下载*/
  PV_VIEW=true;_pvChrome();
  $("pv").classList.remove("editing");
  var x=lbSet[lbIdx],body=$("pvBody");body.innerHTML="";
  _lbGen++;                                  /* 作废上一文件的异步文本读取*/
  _lbResetEdit();
  $("lbCap").textContent=x.n;$("lbIdx").textContent=(lbIdx+1)+" / "+lbSet.length;
  _syncLbRename();                          /* 可写根显示点击改名入口*/
  $("lbDl").href=x.d;$("lbDl").setAttribute("download",x.n);
  var raw=$("lbRaw");
  if((x.t==="html"||x.t==="video"||x.t==="audio")&&!x.tx){raw.style.display="";raw.href=x.u;}
  else{raw.style.display="none";}
  var ed=$("lbEdit"),pv=!!(SERVICE&&x.pv);
  ed.hidden=true;ed.disabled=false;
  if(pv){
    ed.hidden=false;
    ed.disabled=!_lbEditable(x);          /* 只读/超大：保留按钮但冻结*/
  }else if(_lbEditable(x)){
    ed.hidden=false;ed.disabled=true;     /* 文本载入后才可点*/
  }
  _lbEditBtn(false,"edit");
  if(pv&&!ed.disabled){ed.title="edit source";ed.setAttribute("aria-label","edit source");}
  else if(pv&&ed.disabled){
    ed.title="read-only or over 2 MiB";
    ed.setAttribute("aria-label",ed.title);
  }
  _pvFreeze(false);
  $("pvhDirty").hidden=true;
  $("pvhMode").hidden=true;                 /* 打开/切换预览时隐藏编辑标签*/
  _pvInfo("preview · "+fmt(x.s),false);
  _syncReflowBtn(x);
  _syncLinesBtn(x);
  _syncShareBtn(x);
  _syncHostingBtn(x);
  _syncNetBtn(x);
  if(pv&&x.t==="html"){
    /* 服务模式 HTML 默认沙箱渲染；脚本在 opaque origin 里执行，
       读不到父页/cookie，表单/弹窗/顶层跳转/下载均被 sandbox 阻断。*/
    var fr=document.createElement("iframe");
    fr.className="view";fr.src=_lbPvUrl(x);fr.setAttribute("title",x.n);
    fr.setAttribute("sandbox","allow-scripts");
    fr.setAttribute("referrerpolicy","no-referrer");
    fr.onerror=function(){body.innerHTML="";
      body.appendChild(el("pre","txt","页面加载失败：请下载查看。"));};
    var wrap=el("div","view viewwrap");wrap.appendChild(fr);body.appendChild(wrap);
  }
  else if(pv&&x.t==="img"){
    /* SVG 走 <img>，不执行脚本；比 iframe 更保守。*/
    var im=document.createElement("img");im.className="view";im.src=_lbPvUrl(x);im.alt=x.n;
    body.appendChild(im);
  }
  else if(_lbTextual(x)){_lbText(x);}
  else if(x.t==="img"){var im=document.createElement("img");im.className="view";im.src=x.u;im.alt=x.n;body.appendChild(im);}
  else if(x.t==="html"){
    /* HTML 用 iframe **直接渲染**，与单文件模式的"裸 serve"等价。旧版点预览只给
       "该类型不支持行内预览"，用户只能自己找「新窗口打开」。
       src 走 raw/ 命名空间，页内相对引用（css/图片/兄弟页）才能解析。
       圆角与**兜底白底**移到外层 `.viewwrap`——iframe 自带 `background:#fff` 又带圆角时，
       Chrome 会在圆角抗锯齿处把白底混出一圈极淡的亮边（实测最亮 78/255）；改由外层承载后
       角部只混页面自己的颜色（实测 25），而页面没写背景时白底仍从下层透出。*/
    var fr=document.createElement("iframe");
    fr.className="view";fr.src=x.u;fr.setAttribute("title",x.n);
    fr.setAttribute("referrerpolicy","no-referrer");
    fr.onerror=function(){body.innerHTML="";
      body.appendChild(el("pre","txt","页面加载失败：请用「新窗口打开」或下载查看。"));};
    /* iframe 里是用户自己的 HTML 文档，模板 CSS 够不到它的根滚动条——同源时注入同款*/
    fr.onload=function(){try{_sbInject(fr.contentDocument);_sbBackdrop(fr.contentDocument);}catch(e){}};
    var wrap=el("div","view viewwrap");wrap.appendChild(fr);body.appendChild(wrap);
  }
  else if(x.t==="video"||x.t==="audio"){
    /* 媒体：交给**浏览器原生控件**解码播放（peek 不转码、零依赖）。
       不设 autoplay；preload=metadata 只取时长/尺寸，避免一打开就整片下载。
       解码失败（多为编码不被支持，如 H.265/HEVC、.mov）时给可操作提示而不是装能播。*/
    var m=document.createElement(x.t);
    m.controls=true;m.preload="metadata";m.src=x.u;
    if(x.t==="video"){m.className="view";m.setAttribute("playsinline","");}
    m.onerror=function(){body.innerHTML="";
      var pe=el("pre","txt","这个文件浏览器解不了（通常是编码不被支持，例如 H.265/HEVC 或 .mov 容器），"
        +"不是服务端的问题——peek 只负责把字节流出去，解码在浏览器。请点右上「下载」用本地播放器打开，"
        +"或点「新窗口打开」交给系统默认播放器。");
      body.appendChild(pe);};
    body.appendChild(m);
  }
  else{
    var pre=el("pre","txt");
    if(x.t==="txt"&&(x.s||0)<=2097152){
      pre.textContent="加载中…";body.appendChild(pre);
      fetch(x.u).then(function(r){return r.text();}).then(function(t){pre.textContent=t;})
        .catch(function(){pre.textContent="读取失败，请下载查看。";});
    }else{
      pre.textContent=(x.t==="txt")?"文件较大（"+fmt(x.s)+"），行内不加载，请下载查看。"
        :"该类型不支持行内预览，请下载或直接打开。";
      body.appendChild(pre);
    }
  }
  var meta=$("lbMeta");
  meta.textContent=typeName(x.t)+((x.tx&&!x.pv)?" · 源码":"")+" · "+fmt(x.s)+" · "+fmtTime(x.mt);
  meta.title=x.p?disp(x.p):"";
  renderActionBar();
}
function closeLb(skipFocus){
  if(!PV_VIEW)return;
  var k=_lbX()?_lbX().k:null;
  PV_VIEW=false;
  _pvFullSet(false);                        /* 退出预览自动退全屏*/
  $("pv").classList.remove("editing");
  $("pvBody").innerHTML="";$("lbEdit").hidden=true;
  $("lbReflow").hidden=true;$("lbLines").hidden=true;
  $("lbNet").hidden=true;
  $("lbHosting").hidden=true;
  $("lbPrev").hidden=false;$("lbNext").hidden=false;
  PV_NET=false;
  _lbGen++;_lbResetEdit();_pvChrome();
  $("selBox").hidden=false;
  render();
  if(!skipFocus&&!_pvFocusRow(k))_restoreFocus();
}
function stepLb(d){if(LBED.on||!lbSet.length)return;lbIdx=(lbIdx+d+lbSet.length)%lbSet.length;PV_NET=false;showLb();}

/* ---------- 浮层开关（含焦点管理） ----------*/
/* 打开时把焦点移入浮层、关闭时**归还给触发元素**——键盘用户不会"丢失焦点"到 body。
   不做完整 focus trap（浮层内 Tab 仍可走到页面其余控件）：本页是临时查看工具，
   焦点移动 + Esc 关闭 + 归还已满足  的验收判据，且实现面小、不易出 bug。*/
var _lastFocus=null;
function _rememberFocus(el){_lastFocus=el||document.activeElement;}
function _restoreFocus(){var e=_lastFocus;_lastFocus=null;if(e&&e.focus){try{e.focus();}catch(err){}}}
function _utilShow(id){
  var up=$("utilPane"),mn=document.querySelector(".mn");if(!up||!mn)return;
  up.hidden=false;mn.classList.add("util-mode");
  ["shareOv","hostingOv","shareHistoryOv"].forEach(function(x){
    if(x!==id && $(x) && $(x).classList.contains("open"))$(x).classList.remove("open");
  });
  var tab=id==="hostingOv"?"hosting":(id==="shareHistoryOv"?"history":"share");
  var hb=document.querySelector('.util-tabs .ut[data-util="history"]');
  if(hb)hb.hidden=(tab!=="history");
  Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
    b.classList.toggle("on",b.getAttribute("data-util")===tab);
  });
}
function _utilHideIfClosed(){
  var up=$("utilPane");if(!up)return;
  if($("shareOv").classList.contains("open")||$("hostingOv").classList.contains("open")||$("shareHistoryOv").classList.contains("open"))return;
  up.hidden=true;
  var mn=document.querySelector(".mn");if(mn)mn.classList.remove("util-mode");
}
function openModal(id,trigger){
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilShow(id);
  _rememberFocus(trigger);$(id).classList.add("open");
  var f=$(id).querySelector(".danger,.x,button");if(f&&f.focus)f.focus();
}
function closeModal(id){var el=$(id);if(!el.classList.contains("open"))return;el.classList.remove("open");_restoreFocus();
  if(id==="shareOv"||id==="hostingOv"||id==="shareHistoryOv")_utilHideIfClosed();
  /* 详情抽屉与筛选 sheet / 清单抽屉共用一层 scrim——只在没有别的浮层时才收起它*/
  if(id==="xsheet"&&!$("sidebar").classList.contains("sheet"))
    $("scrim").classList.remove("show");}

/* 手机详情抽屉（D2）：点列表行的**空白区**滑出——类型/大小/修改时间 + 路径 + 操作。
   只在 ≤760px 生效（桌面该浮层 display:none，且这里也按同断点守卫）。
   操作按钮**静态写在模板里**（预览/下载/进入各自显隐），关闭与「进入」都走既有的
   `[data-close]` 委托，故**没有任何新增事件绑定**（的 31 不变）。*/
var _xsheetRow=null;
function xsheetOpen(tr){
  var key=tr.getAttribute("data-key"),x=key?byKey(key):null;
  var nm=tr.querySelector?tr.querySelector("td.name a"):null;
  $("xname").textContent=nm?nm.textContent:"";
  if(x)$("xmeta").textContent=typeName(x.t)+" · "+fmt(x.s)+" · "+fmtTime(x.mt);
  else{var d=tr.querySelector("td.dim");$("xmeta").textContent="文件夹 · "+(d?d.textContent.trim():"");}
  var sub=tr.querySelector("td.name .sub");
  $("xpath").textContent=x?disp(x.p):(sub?sub.textContent:"");
  var op=$("xopen"),dl=$("xdl"),en=$("xenter");
  if(x){dl.href=x.d;dl.setAttribute("download",x.n);
    op.style.display="";dl.style.display="";en.style.display="none";}
  else{op.style.display="none";dl.style.display="none";en.style.display="";}
  _xsheetRow=tr;
  _rememberFocus(nm||tr);
  $("xsheet").classList.add("open");$("scrim").classList.add("show");
  var c=$("xclose");if(c&&c.focus)c.focus();
}

/* ---------- 事件（委托，绑定量保持在  的上限内） ----------*/
var qT=null;
document.addEventListener("input",function(e){
  var t=e.target;
  if(t&&t.id==="shareTitleIn"){shareTitleFit(t);return;}   /* 标题空位按内容变宽*/
  if(!t||t.id!=="q")return;
  if(CMD){
    if(CMD.kind==="page"){
      var d=String(t.value||"").replace(/\D/g,"");
      if(d!==t.value)t.value=d;
    }
    return;
  }
  var raw=t.value;
  if(webCmdAllowed()&&webCmdEligible(raw)){
    if(!WCMD)beginWebCmd();
    clearTimeout(qT);
    return;
  }
  if(WCMD)endWebCmd(false);
  var v=t.value.trim().toLowerCase();
  clearTimeout(qT);qT=setTimeout(function(){
    state.filters.q=v;state.page=1;
    if(TRASH_VIEW)loadTrash();else render();      /* trash 搜索走服务端*/
  },120);});
$("viewToggle").addEventListener("click",function(){
  state.view=state.view==="grid"?"list":"grid";
  lsSet(LS.view,state.view);syncView();render();});
document.addEventListener("change",function(e){
  var t=e.target;
  if(!t||t.id!=="sort")return;
  state.sort.key=t.value;
  state.sort.dir=SORT_DEFAULT[t.value];lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("sortDir").addEventListener("click",function(){state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
  lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();});
$("refresh").addEventListener("click",function(){rescan();});
/* 「刷新」= **重新扫描磁盘**（POST /refresh），而不是 location.reload()：
   旧实现只重载页面，而索引来自启动快照——新增文件永远刷不出来（用户实机报的缺陷）。
   服务端把新增文件登记进白名单并回报"此刻仍在磁盘上"的完整索引，这里原地并入并重渲染，
   连筛选/排序/勾选都不用丢。*/
var RESCAN_PENDING=null;
var SERVICE_WATCH_SIG=null;
var SERVICE_WATCH_WARNED=false;
function _rescanDrain(){
  if(!RESCAN_PENDING)return;
  var p=RESCAN_PENDING;RESCAN_PENDING=null;
  rescan(p.silent,p.forceFiles,p.keepPath);
}
function rescan(silent,forceFiles,keepPath,onlyIfChanged){
  if(PV_VIEW&&!forceFiles&&!_pvCanLeave())return;
  var b=$("refresh");
  if(TRASH_VIEW&&!forceFiles){loadTrash();return;}
  if(HOSTING_VIEW){loadHosting();return;}
  if(SHARES_VIEW){loadShares();return;}
  if(b.disabled){RESCAN_PENDING={silent:silent,forceFiles:forceFiles,keepPath:keepPath};return;}
  b.disabled=true;
  var pvk=PV_VIEW&&_lbX()?_lbX().k:null;      /* 刷新后仍停在当前文件*/
  /* 服务模式的写接口要 CSRF；旧版漏了这个 header，POST /refresh 收到 403 HTML，
     r.json() 抛错 → 页面报"无法连接预览服务"，只能重启服务（真机反馈）。
     5s 轮询只请求签名；手动/写后强制 full，兜住内容-only 修改。*/
  var rurl=BASE+"/refresh"+(onlyIfChanged?"":"?full=1");
  fetch(rurl,{method:"POST",headers:{"X-CSRF-Token":CSRF,"X-State-Epoch":EPOCH}})
  .then(function(r){
    if(r.status===409)return r.json().then(function(j){
      throw new Error((j&&j.error)||"索引已过期，请刷新页面");});
    if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(function(j){
    b.disabled=false;
    SERVICE_WATCH_WARNED=false;
    if(!j||!j.success){
      if(!silent)toast((j&&j.error)||"重新扫描失败");
      _rescanDrain();return;
    }
    if(j.changed===false){
      if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
      _rescanDrain();return;
    }
    if(j.files||j.dirs){
      var _wsig=JSON.stringify({f:j.files||[],d:j.dirs||[]});
      if(onlyIfChanged&&SERVICE_WATCH_SIG===_wsig){_rescanDrain();return;}
      SERVICE_WATCH_SIG=_wsig;
    }
    var byKey={},out=[];
    (j.files||[]).forEach(function(x){byKey[x.k]=x;});
    F.forEach(function(x){
      if(byKey[x.k])out.push(byKey[x.k]);        /* 服务端条目为准（w/tx/s/mt 可能变）*/
      else if(x._lazy&&!j.dirs)out.push(x);      /* 懒加载条目不在本次索引里时保留旧值*/
    });
    (j.files||[]).forEach(function(x){if(fileIdx(x.k)<0)out.push(x);});
    F=out;
    if(j.dirs)DIRS=j.dirs;      /* 服务模式：连同新目录（含 id）一起更新*/
    if(j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
    LOADED={};                  /* 子目录层同样会变，下次进入时重新拉*/
    state.qv++;                 /* **必须**：sorted() 按 qv 指纹缓存，不改它就复用旧快照
                                    （实测症状——服务端/客户端集合都已是 3 条，页面仍只显示 2 条）*/
    if(PV_VIEW){
      render();
      var targetKey=null;
      if(keepPath){
        for(var k=0;k<F.length;k++){if(F[k].p===keepPath){targetKey=F[k].k;break;}}
      }
      if(!targetKey)targetKey=pvk;
      if(!targetKey||fileIdx(targetKey)<0){closeLb(true);toast("文件已不存在");}
      else{
        if(pvk&&pvk!==targetKey&&state.selected[pvk]){
          delete state.selected[pvk];state.selected[targetKey]=1;   /* 选中态跟随*/
        }
        lbSet=filtered();lbIdx=-1;
        for(var i=0;i<lbSet.length;i++){if(lbSet[i].k===targetKey){lbIdx=i;break;}}
        if(lbIdx<0){
          var ent=byKey(targetKey);
          if(ent){lbSet=[ent];lbIdx=0;}   /* 新名不在当前筛选时仍保留预览*/
        }
        if(lbIdx<0)closeLb(true);else showLb();
      }
    }else{
      render();
      _reloadCurrentDir();
    }
    if(!silent)toast(j.added?("已重新扫描：新增 "+j.added+" 个文件"):"已重新扫描：没有新文件");
    _rescanDrain();
  }).catch(function(err){b.disabled=false;
    var msg=(err&&err.message)||"无法连接预览服务";
    if(!silent){
      SERVICE_WATCH_WARNED=false;
      toast("重新扫描失败："+msg);
    }else if(!SERVICE_WATCH_WARNED&&/(401|索引已过期)/.test(msg)){
      /* 静默轮询遇到会话过期/索引代数变化只提示一次，避免每 5s 刷屏。*/
      SERVICE_WATCH_WARNED=true;
      toast("页面已过期，请刷新："+msg);
    }
    _rescanDrain();});
}
function syncSidebarBtn(){
  var b=$("filterBtn");if(!b)return;
  var mob=window.matchMedia&&window.matchMedia("(max-width:820px)").matches;
  var off=document.documentElement.classList.contains("sd-off");
  /* PC 左分隔（侧栏在左）/ 手机底部分隔（`.sd.sheet` 从底部弹出）；不做 A/B 翻转*/
  var icon=mob?"panel-bottom":"panel";
  if(b.getAttribute("data-icon")!==icon){
    b.setAttribute("data-icon",icon);
    b.innerHTML=svgIcon(icon,16);
  }
  if(mob){
    b.title="筛选";b.setAttribute("aria-label","筛选");
    b.setAttribute("aria-pressed",$("sidebar").classList.contains("open")?"true":"false");
    return;
  }
  /* 宽屏按钮 = 侧栏收纳开关；aria-pressed 反映侧栏是否展开*/
  b.title=off?"显示侧栏":"隐藏侧栏";
  b.setAttribute("aria-label",b.title);
  b.setAttribute("aria-pressed",off?"false":"true");
}
$("filterBtn").addEventListener("click",function(){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  if(window.matchMedia&&window.matchMedia("(max-width:820px)").matches){
    var sb=$("sidebar");
    var on=!sb.classList.contains("open");
    sb.classList.toggle("sheet",on);sb.classList.toggle("open",on);
    $("scrim").classList.toggle("show",on);
    syncSidebarBtn();
    return;
  }
  /* PC 收纳/展开侧栏（持久化；手机走 sheet，不写这个键）*/
  var off=!document.documentElement.classList.contains("sd-off");
  document.documentElement.classList.toggle("sd-off",off);
  try{localStorage.setItem("ds-preview-side",off?"0":"1");}catch(e){}
  syncSidebarBtn();
});
$("filterClose").addEventListener("click",function(){var sb=$("sidebar");
  sb.classList.remove("sheet","open");$("scrim").classList.remove("show");syncSidebarBtn();});
$("theme").addEventListener("click",function(){applyTheme(document.documentElement.dataset.theme!=="light",true);});
$("ttl").addEventListener("click",function(){openModal("closeOv",$("ttl"));});
var ACCT_OPEN=false;
function acctSet(open){
  var b=$("acctBtn"),m=$("acctMenu"),a=$("acctAction");
  if(!b||!m)return;
  ACCT_OPEN=!!open;
  m.hidden=!ACCT_OPEN;
  b.setAttribute("aria-expanded",ACCT_OPEN?"true":"false");
  if(ACCT_OPEN&&a&&a.focus)a.focus();
}
function acctClose(refocus){
  if(!ACCT_OPEN)return;
  acctSet(false);
  if(refocus!==false){var b=$("acctBtn");if(b&&b.focus)b.focus();}
}
function syncAcctAction(){
  var b=$("acctBtn"),a=$("acctAction");
  if(!b||!a)return;
  var label=HOST_VIEW?"":(SHARE_VIEW?(RECV_VIEW?"end receive":"end share")
    :(SERVICE?"logout":"close preview"));
  a.textContent=label;
  a.hidden=!!HOST_VIEW;
  a.classList.toggle("danger",!!SHARE_VIEW);
  b.disabled=!!HOST_VIEW;
  b.setAttribute("aria-disabled",HOST_VIEW?"true":"false");
  b.title=HOST_VIEW?"":("账户 · "+label);
  if(HOST_VIEW)acctClose(false);
}
$("acctBtn").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  if(!$("acctBtn").disabled)acctSet(!ACCT_OPEN);
});
$("acctAction").addEventListener("click",function(e){
  e.preventDefault();e.stopPropagation();
  acctClose(true);
  if(SHARE_VIEW){openShareClose();return;}
  if(PV_VIEW&&!_pvCanLeave())return;
  if(SERVICE){var w=$("logoutWho");if(w)w.textContent=USER||"当前账号";
    openModal("logoutOv",$("acctBtn"));return;}
  openModal("closeOv",$("acctBtn"));
});
/* 手机端全屏无缩放——绿点仍显示，但语义上不可用：
   aria-hidden + 不可聚焦 + disabled，读屏/Tab/点击都不会把它当可用控件。*/
var MQ_ZOOM=window.matchMedia?window.matchMedia("(max-width:820px)"):null;
function syncZoomAvail(){
  /* 窗口缩放已移除；保留函数给旧媒体查询回调调用。*/
}
function _onMqZoom(){syncZoomAvail();syncSidebarBtn();}
if(MQ_ZOOM){
  if(MQ_ZOOM.addEventListener)MQ_ZOOM.addEventListener("change",_onMqZoom);
  else if(MQ_ZOOM.addListener)MQ_ZOOM.addListener(_onMqZoom);
}

$("clearFilters").addEventListener("click",function(e){
  e.stopPropagation();   /* 别让侧栏委托把 trash 视图重置成文件视图*/
  state.filters.q="";$("q").value="";state.page=1;
  if(TRASH_VIEW)loadTrash();else render();   /* 只清搜索词*/
});
$("q").addEventListener("focus",function(){
  if(!PV_VIEW)return;
  if(CMD&&CMD.fromPreview)return;             /* 预览改名不退出预览*/
  if(!_pvKeepOnListChange()){this.blur();return;}
});
$("q").addEventListener("blur",function(){
  if(CMD)endCmd();                          /* 离开输入即放弃未提交的命令*/
  if(WCMD&&!WCMD.busy)endWebCmd(true);      /* 离开命令输入恢复原搜索*/
});
$("sidebar").addEventListener("click",function(e){
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  var pbtn=e.target.closest?e.target.closest("[data-plugin]"):null;
  if(pbtn){
    var pid=pbtn.getAttribute("data-plugin");
    if(PLUGIN_VIEW===pid)closePlugin();else openPlugin(pid);
    return;
  }
  /* 点击任意非插件侧栏项 = 退出插件；后续分支照常导航/渲染。*/
  if(PLUGIN_VIEW)_leavePluginDom();
  var sysTree=e.target.closest?e.target.closest("[data-sys-tree]"):null;
  if(sysTree){
    var sk=sysTree.getAttribute("data-sys-tree");
    SYS_OPEN[sk]=SYS_OPEN[sk]?0:1;render();return;
  }
  var sharesBtn=e.target.closest?e.target.closest("[data-shares]"):null;
  if(sharesBtn){
    /* 沿用 单击语义——当前 shares 行再点收起；其余一次进入并展开。*/
    if(SHARES_VIEW&&SYS_OPEN.shares){SYS_OPEN.shares=0;render();}
    else{SYS_OPEN.shares=1;enterShares();}
    return;
  }
  var editedBtn=e.target.closest?e.target.closest("[data-edited]"):null;
  if(editedBtn){enterEdited();return;}
  var trashBtn=e.target.closest?e.target.closest("[data-trash]"):null;
  if(trashBtn){enterTrash();return;}
  var hostBtn=e.target.closest?e.target.closest("[data-hosting]"):null;
  if(hostBtn){enterHosting();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var rootTree=e.target.closest?e.target.closest("[data-root-tree]"):null;
  if(rootTree){
    var rp=rootTree.getAttribute("data-root-tree");
    EXPANDED[rp]=isExpanded({path:rp})?0:1;render();return;
  }
  var tree=e.target.closest?e.target.closest("[data-tree]"):null;
  if(tree){toggleDir(dirById(tree.getAttribute("data-tree")),false);return;}
  var b=e.target.closest?e.target.closest("[data-f]"):null;if(!b)return;
  var nav=b.getAttribute("data-nav");          /* 非当前一次进入；当前行再点收起*/
  if(nav){var rec=dirById(nav);
    if(!rec)return;
    if(isExpanded(rec)&&state.filters.dir===rec.path){EXPANDED[rec.path]=0;render();}
    else{EXPANDED[rec.path]=1;enterDir(rec.id);}
    return;}
  var f=b.getAttribute("data-f"),v=b.getAttribute("data-v");
  if(f==="type"||f==="set"){
    state.filters.type=(f==="type"?v:"");
    state.filters.set=(f==="set"?v:"");
  }else state.filters[f]=v;
  state.page=1;render();});
$("crumb").addEventListener("click",function(e){
  var crumbView=e.target.closest?e.target.closest("[data-crumb-view]"):null;
  if(crumbView&&crumbView.getAttribute("data-crumb-view")==="shares"){enterShares();return;}
  if(TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW){
    TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();}
  var up=e.target.closest?e.target.closest("#crumbUp"):null;
  if(up){goUp();return;}
  var b=e.target.closest?e.target.closest("[data-crumb]"):null;
  if(!b)return;
  var target=b.getAttribute("data-crumb");
  if(target!==state.filters.dir)clearSelection();  /* 切目录清空，点当前 crumb 不清*/
  state.filters.dir=target;expandAncestors(state.filters.dir);
  state.page=1;render();});
$("chips").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("[data-chip]"):null;if(!b)return;
  var f=b.getAttribute("data-chip");
  if(f==="q"){state.filters.q="";$("q").value="";}
  else state.filters[f]="";
  state.page=1;
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("content").addEventListener("click",function(e){
  var cn=e.target.closest?e.target.closest("[data-key]"):null;
  if(cn)setCursor(cn.getAttribute("data-key"));
},true);
$("content").addEventListener("click",function(e){
  var t=e.target;
  var hcap=t.closest?t.closest("[data-host-cap]"):null;
  if(hcap){cycleHostCap();return;}
  if(t.tagName==="INPUT")return;
  /* links 行点击重开结果态；勾选框/EDIT 按钮与链接不参与。*/
  var shr=t.closest?t.closest("tr[data-share-id]"):null;
  if(shr&&!(t.closest&&t.closest("input,button,a,select,label"))){
    var sid=shr.getAttribute("data-share-id"),sit=null;
    SHARE_ITEMS.forEach(function(x){if(String(x.id)===sid)sit=x;});
    if(sit){openShareResult(sit,shr);return;}
  }
  var chip=t.closest?t.closest("#efClear"):null;
  if(chip){clearAllFilters();return;}
  var th=t.closest?t.closest("th.sortable"):null;
  if(th){var k=th.getAttribute("data-k");
    if(state.sort.key===k)state.sort.dir=state.sort.dir==="asc"?"desc":"asc";
    else{state.sort.key=k;state.sort.dir=SORT_DEFAULT[k];}
    lsSet(LS.sort,state.sort.key+":"+state.sort.dir);render();return;}
  var he=t.closest?t.closest("[data-hist-key]"):null;
  if(he){openShareHistory(he.getAttribute("data-hist-share"),he.getAttribute("data-hist-ord"),he.getAttribute("data-hist-name"));return;}
  var en=t.closest?t.closest("[data-enter]"):null;
  if(en){e.preventDefault();enterDir(en.getAttribute("data-enter"));return;}   /* 进入目录*/
  var o=t.closest?t.closest("[data-open]"):null;
  if(o){e.preventDefault();openLb(o.getAttribute("data-open"),o);return;}
  /* 手机：点行的空白区 → 详情抽屉。名称链接/复选框/操作按钮都在上方分流或在此排除，
     保证"看详情"不抢"预览/进入/勾选"的语义。*/
  if(window.matchMedia&&window.matchMedia("(max-width:820px)").matches){
    if(!(t.closest&&t.closest("a,input,button,select,label"))){
      var mtr=t.closest?t.closest("tr"):null;if(mtr)xsheetOpen(mtr);
    }
  }
});
$("pickAll").addEventListener("change",function(){
  if(HOSTING_VIEW){
    if(this.checked)HOSTING_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(EDITED_VIEW){
    if(this.checked)EDITED_ITEMS.forEach(function(it){state.selected[editedKey(it)]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(SHARES_VIEW){
    if(this.checked)SHARE_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  if(TRASH_VIEW){
    if(this.checked)TRASH_ITEMS.forEach(function(it){state.selected[it.id]=1;});
    else clearSelection();
    renderActionBar();syncPickState();syncPickAll();return;
  }
  selectAllFiltered(this.checked);});
$("content").addEventListener("change",function(e){
  var t=e.target;
  if(t&&t.getAttribute&&t.getAttribute("data-pick")){
    var k=t.getAttribute("data-pick");
    if(t.checked)state.selected[k]=1;else delete state.selected[k];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-dir-pick")){
    var id=t.getAttribute("data-dir-pick");
    if(t.checked)state.selectedDirs[id]=1;else delete state.selectedDirs[id];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-hosting-pick")){
    var hid=t.getAttribute("data-hosting-pick");
    if(t.checked)state.selected[hid]=1;else delete state.selected[hid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-trash-pick")){
    var tid=t.getAttribute("data-trash-pick");
    if(t.checked)state.selected[tid]=1;else delete state.selected[tid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-share-pick")){
    var sid=t.getAttribute("data-share-pick");
    if(t.checked)state.selected[sid]=1;else delete state.selected[sid];
    renderActionBar();syncPickState();syncPickAll();}
  else if(t&&t.getAttribute&&t.getAttribute("data-edited-pick")){
    var ek=t.getAttribute("data-edited-pick");
    if(t.checked)state.selected[ek]=1;else delete state.selected[ek];
    renderActionBar();syncPickState();syncPickAll();}
});
function cyclePageSize(){
  var i=PAGE_SIZES.indexOf(state.pageSize);
  state.pageSize=PAGE_SIZES[(i+1)%PAGE_SIZES.length];
  state.page=1;lsSet(LS.size,String(state.pageSize));
  if(TRASH_VIEW)loadTrash();else render();     /**/
}
$("pager").addEventListener("click",function(e){
  var capTok=e.target.closest?e.target.closest("#hostCapTok"):null;
  if(capTok){cycleHostCap();return;}
  var szb=e.target.closest?e.target.closest("[data-size]"):null;
  if(szb){cyclePageSize();return;}
  var jb=e.target.closest?e.target.closest("[data-jump]"):null;
  if(jb){startPageCmd(parseInt(jb.getAttribute("data-jump"),10)||1);return;}
  var b=e.target.closest?e.target.closest("[data-go]"):null;if(!b||b.disabled)return;
  state.page=parseInt(b.getAttribute("data-go"),10);
  if(TRASH_VIEW)loadTrash();else render();     /**/
});
$("actionbar").addEventListener("click",function(e){
  var b=e.target.closest?e.target.closest("button"):null;if(!b)return;
  if(b.id==="pathsBtn")copyPaths();
  else if(b.id==="zipDl")zipDownload();
  else if(b.id==="hostingBtn")hostingFromSelection();
  else if(b.id==="hostCopyBtn")copyHostingUrls();
  else if(b.id==="hostRotateBtn")rotateHosting();
  else if(b.id==="hostResetBtn")resetHosting();
  else if(b.id==="hostUnpublishBtn")unpublishHosting();
  else if(b.id==="uploadBtn"){if(!UP.busy)$("upFile").click();}
  else if(b.id==="recvUpload"){if(!UP.busy&&RECV_BYTES<RECV_CAP)$("recvFile").click();}
  else if(b.id==="upCancel")upCancel();
  else if(b.id==="newFolderBtn")startCmd("mkdir");
  else if(b.id==="newFileBtn")startCmd("newfile");
  else if(b.id==="copyBtn")clipSelection("copy");
  else if(b.id==="cutBtn")clipSelection("cut");
  else if(b.id==="pasteBtn")pasteClip();
  else if(b.id==="renameBtn")startCmd("rename");
  else if(b.id==="trashBtn")openDelete();
  else if(b.id==="shareBtn")openShare();
  else if(b.id==="shareCopyBtn")copySelectedShares();
  else if(b.id==="shareCurlBtn")copySharePageCurl();
  else if(b.id==="serveUpBtn")$("serveUpFiles").click();
  else if(b.id==="shareRegenBtn")openShareRegenerate();
  else if(b.id==="shareRevokeBtn")openShareRevoke();
  else if(b.id==="shareCleanBtn")openShareClean();
  else if(b.id==="editDeleteBtn")openEditDelete();
  else if(b.id==="restoreBtn")restoreSelection();
  else if(b.id==="emptyBtn")openEmpty();
  else if(b.id==="clearSel"){clearSelection();render();}});
$("actionbar").addEventListener("change",function(e){
  if(e.target&&e.target.id==="upFile"){upStart(e.target.files);e.target.value="";}});
document.addEventListener("click",function(e){
  var t=e.target;
  if(ACCT_OPEN&&(!t||!t.closest||!t.closest("#acctBtn,#acctMenu")))acctClose(false);
  var htb=t&&t.closest?t.closest("#hostingTrafficTok"):null;
  if(htb){cycleHostingTraffic();return;}
  var sb=t&&t.closest?t.closest("#shareTtlTok,#shareEditTok,#shareSizeTok,#shareSpeedTok"):null;
  if(sb){
    if(sb.id==="shareTtlTok")cycleShareTtl();
    else if(sb.id==="shareEditTok")cycleShareEditLimit();
    else if(sb.id==="shareSizeTok")cycleShareSize();
    else if(sb.id==="shareSpeedTok")cycleShareSpeed();
    return;
  }
  if(t.id==="delOk"){deleteSelected();return;}
  if(t.id==="emptyOk"){emptyTrash();return;}
  if(t.id==="retTok"){cycleRetention();return;}
  if(t.id==="retReset"){applyReset();return;}
  if(t.id==="pluginImportOk"){pluginImportClick();return;}
  if(t.id==="pluginImportLater"){pluginImportLater();return;}
  if(t.id==="shareDelOk"){revokeShare();return;}
  if(t.id==="shareCleanOk"){cleanShares();return;}
  if(t.id==="shareRegenOk"){regenerateShare();return;}
  if(t.id==="editDelOk"){deleteEditedRevisions();return;}
  if(t.id==="shareCreate"){createShare();return;}
  if(t.id==="hostingCreate"){submitHostingPublish();return;}
  if(t.id==="shareCopy"){copyShare();return;}
  if(t.id==="shareCopyCurl"){copyShareCurl();return;}
  var hb=t.closest?t.closest("[data-hist-act]"):null;
  if(hb){histAction(hb.getAttribute("data-hist-act"),hb.getAttribute("data-hist-id"));return;}
  var sa=t.closest?t.closest("[data-share-add]"):null;
  if(sa){shareEditAdmin(sa.getAttribute("data-share-add"),"add");return;}
  var se=t.closest?t.closest("[data-share-edit]"):null;
  if(se){shareEditAdmin(se.getAttribute("data-share-edit"),se.getAttribute("data-share-act"));return;}
  if(t.id==="shareHistoryClear"){clearShareHistory();return;}
  if(t.id==="shareCloseOk"){closeShare();return;}
  if(t.id==="shareEditorOk"){applyShareEditor();return;}
  if(t.id==="lbCap"){                        /* 点预览头文件名 → 顶部命令行改名*/
    var nx=_lbX();
    if(_lbRenameOK(nx)){
      if(e.preventDefault)e.preventDefault();  /* 阻止点击后浏览器把焦点移回 body*/
      startCmd("rename",{file:nx.k});
    }
    return;
  }
  /* 沿用这一条 document click 委托，零新增事件绑定*/
  if(t.id==="lbFull"){_pvFullToggle();return;}
  if(t.id==="lbReflow"){_lbToggleReflow();return;}
  if(t.id==="lbLines"){_lbToggleLines();return;}
  if(t.id==="lbHosting"){hostingFromPreview();return;}
  if(t.id==="lbShare"){openSharePreview();return;}
  if(t.id==="lbNet"){_lbToggleNet();return;}
  if(t.classList&&t.classList.contains("md-task")){
    if(t.disabled||LBED.saving)return;
    _mdTaskToggle(t);return;}
});
$("scrim").addEventListener("click",function(){$("sidebar").classList.remove("sheet","open");closeModal("xsheet");$("scrim").classList.remove("show");syncSidebarBtn();});
document.querySelectorAll("[data-close]").forEach(function(b){
  b.addEventListener("click",function(){closeModal(b.getAttribute("data-close"));
    /* 详情抽屉里的操作——「预览」与点名称同语义（走灯箱，不离开画廊）、
       「进入」按当前行找目录入口。复用这一个委托，故零新增事件绑定。*/
    if(!_xsheetRow)return;
    if(b.id==="xopen"){var k=_xsheetRow.getAttribute("data-key");
      if(k)openLb(k,_xsheetRow.querySelector("td.name a"));}
    else if(b.id==="xenter"){var en=_xsheetRow.querySelector("[data-enter]");if(en)en.click();}});});
$("hiddenToggle").addEventListener("click",function(){
  if(!SERVICE)return;
  if(PV_VIEW&&!_pvKeepOnListChange())return;
  post("/hidden",{show:!SHOW_HIDDEN}).then(function(j){
    if(j&&j.success){location.reload();return;}
    toast((j&&j.error)||"切换失败");}).catch(function(){toast("切换失败：无法连接服务");});
});
$("closeOk").addEventListener("click",function(){
  post("/close",{}).then(function(j){closeModal("closeOv");
    toast(j&&j.success?"预览服务已关闭，链接失效":"关闭失败，请重试");})
    .catch(function(){closeModal("closeOv");toast("已关闭或无法连接（服务已停止）");});});
$("lbClose").addEventListener("click",requestCloseLb);
$("utilClose").addEventListener("click",function(){closeModal("shareOv");closeModal("hostingOv");closeModal("shareHistoryOv");});
Array.prototype.forEach.call(document.querySelectorAll(".util-tabs .ut"),function(b){
  b.addEventListener("click",function(){
    var which=b.getAttribute("data-util");
    if(which==="history"){
      if($("shareHistoryOv").classList.contains("open"))return;
      if(typeof HIST_CTX!=="undefined"&&HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      return;
    }
    if(which==="hosting"){if($("hostingOv").classList.contains("open"))return;closeModal("shareOv");$("hostingBtn").click();}
    else{if($("shareOv").classList.contains("open"))return;closeModal("hostingOv");$("shareBtn").click();}
  });
});
$("pvDiscard").addEventListener("click",_lbDiscard);
$("pvSave").addEventListener("click",function(){_lbSave(true,true);});
$("lbEdit").addEventListener("click",function(e){
  e.stopPropagation();
  if(LBED.on)_lbSave(true);else _lbEnterEdit();
});
$("conflictOv").addEventListener("click",function(e){
  var t=e.target;
  if(!t||!t.closest)return;
  var c=t.closest("[data-conflict]");
  if(c){_chooseConflict(c.getAttribute("data-conflict"));return;}
  if(t.closest("[data-close]"))_cancelConflict();
});
$("lbPrev").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(-1);});
$("lbNext").addEventListener("click",function(e){e.stopPropagation();if(LBED.on)return;stepLb(1);});
/* 卡片式外壳：滚动容器是卡片内的 #content。固定框架（顶栏、左侧筛选栏、
   卡片头、分页条）上的滚轮统一转发给它——这些区域与 #content 不是父子链，浏览器不会
   自动滚。浮层（抽屉/灯箱/弹层）与"自身可滚的筛选栏"保持原生；文档仍可滚（≤1100px 的
   窄屏形态）时一律放行。*/
var _contentBox=$("content"),_sidebarBox=$("sidebar");
document.addEventListener("wheel",function(e){
  if(!_contentBox||document.scrollingElement.scrollHeight>window.innerHeight+1)return;
  var t=e.target;if(!t)return;
  if(t.closest&&t.closest("#pv,.modal,.xsheet"))return;   /* 预览在 #pv 内，自身可滚*/
  if(_contentBox.contains(t))return;
  if(_sidebarBox&&_sidebarBox.contains(t)&&_sidebarBox.scrollHeight>_sidebarBox.clientHeight+1)return;
  if(/^(SELECT|TEXTAREA)$/.test(t.tagName||""))return;
  e.preventDefault();_contentBox.scrollTop+=e.deltaY;},{passive:false});
document.addEventListener("keydown",function(e){
  if(e.isComposing)return;                    /* 输入法组合期间不抢 Enter/Esc*/
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"&&LBED.on){
    e.preventDefault();_lbSave(false);return;      /* 保存并留在编辑*/
  }
  /* 标题空位里回车直接创建（与顶部命令行“回车执行”一致）*/
  if(e.key==="Enter"&&e.target&&e.target.id==="shareTitleIn"){
    e.preventDefault();
    var sc=$("shareCreate");
    if(sc&&!sc.hidden&&!sc.disabled)createShare();
    return;
  }
  if(e.key==="Escape"){
    if(ACCT_OPEN){e.preventDefault();acctClose(true);return;}
    if(WCMD){e.preventDefault();endWebCmd(true);render();return;}   /* Esc 恢复搜索*/
    if(CMD&&CMD.fromPreview){e.preventDefault();endCmd();return;}  /* 只取消命令*/
    endCmd();
    if($("conflictOv").classList.contains("open")){_cancelConflict();return;}
    closeModal("closeOv");closeModal("xsheet");closeModal("delOv");
    closeModal("emptyOv");closeModal("logoutOv");
    closeModal("editDelOv");
    lbEsc();return;
  }
  if(WCMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();submitWebCmd();return;}
    if(e.key==="Escape"){e.preventDefault();endWebCmd(true);render();return;}
  }
  if(CMD&&e.target&&e.target.id==="q"){
    if(e.key==="Enter"){e.preventDefault();cmdSubmit();return;}
    if(e.key==="Escape"){e.preventDefault();endCmd();return;}
  }
  var tag=(e.target&&e.target.tagName||"").toLowerCase();
  var typing=tag==="input"||tag==="textarea"||tag==="select";
  if(!typing&&!document.querySelector(".modal.open")){
    var mod=e.ctrlKey||e.metaKey;
    if(mod&&e.key.toLowerCase()==="c"){e.preventDefault();clipSelection("copy");return;}
    if(mod&&e.key.toLowerCase()==="x"){e.preventDefault();clipSelection("cut");return;}
    if(mod&&e.key.toLowerCase()==="v"){e.preventDefault();pasteClip();return;}
    if(mod&&e.shiftKey&&e.key.toLowerCase()==="n"){e.preventDefault();startCmd("mkdir");return;}
    if(e.key==="F2"){e.preventDefault();startCmd("rename");return;}
    if(e.key==="Delete"){e.preventDefault();openDelete();return;}
  }
  if(CMD&&CMD.fromPreview)return;            /* 命令输入时左右键不翻预览*/
  if(!PV_VIEW)return;
  if(e.key==="ArrowLeft")stepLb(-1);
  if(e.key==="ArrowRight")stepLb(1);});

/* ---------- 主题 / 视图 / 初始化 ----------*/
function applyTheme(light,persist){
  document.documentElement.dataset.theme=light?"light":"dark";
  if(persist)lsSet(LS.theme,light?"light":"dark");
  if(typeof PLUGIN_BRIDGE!=="undefined"&&PLUGIN_BRIDGE.setTheme)
    PLUGIN_BRIDGE.setTheme(light?"light":"dark");}
function syncView(){
  var b=$("viewToggle");if(!b)return;
  var grid=state.view==="grid";
  b.setAttribute("data-view",state.view);
  b.setAttribute("data-icon",grid?"grid":"list");
  b.innerHTML=svgIcon(grid?"grid":"list",14);
  b.title=grid?"切换为列表":"切换为网格";
  b.setAttribute("aria-label",grid?"当前网格视图，切换到列表":"当前列表视图，切换到网格");}
function setCursor(k){state.cursor=k;
  Array.prototype.forEach.call(document.querySelectorAll("[data-key]"),function(n){
    n.classList.toggle("cur-row",n.getAttribute("data-key")===k);});}
function syncPickState(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-key]"),function(node){
    var k=node.getAttribute("data-key"),on=!!state.selected[k];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-dir-key]"),function(node){
    var id=node.getAttribute("data-dir-key"),on=!!state.selectedDirs[id];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-dir-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-trash-key]"),function(node){
    var tid=node.getAttribute("data-trash-key"),on=!!state.selected[tid];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-trash-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-share-id]"),function(node){
    var sid=node.getAttribute("data-share-id"),on=!!state.selected[sid];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-share-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-hist-key]"),function(node){
    var hk=node.getAttribute("data-hist-key"),on=!!state.selected[hk];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-edited-pick]");if(cb)cb.checked=on;});
  Array.prototype.forEach.call(document.querySelectorAll("[data-hosting-key]"),function(node){
    var hk=node.getAttribute("data-hosting-key"),on=!!state.selected[hk];
    node.classList.toggle("sel",on);
    var cb=node.querySelector("[data-hosting-pick]");if(cb)cb.checked=on;});}
function selectAllFiltered(on){
  var rows=filtered();
  rows.forEach(function(x){if(on)state.selected[x.k]=1;else delete state.selected[x.k];});
  visibleDirs().forEach(function(d){if(on)state.selectedDirs[d.id]=1;else delete state.selectedDirs[d.id];});
  render();}
/* 面板头全选控件：列表与网格通用，带半选态与数量文案。*/
function syncPickAll(){
  var el=$("pickAll");if(!el)return;
  if(RECV_VIEW){el.disabled=true;el.checked=false;el.indeterminate=false;
    var tx=$("pickAllText");if(tx)tx.textContent="全选";return;}
  el.disabled=false;
  if(HOSTING_VIEW){
    var hn=Object.keys(state.selected).length,totalHost=HOSTING_ITEMS.length;
    el.checked=totalHost>0&&hn===totalHost;el.indeterminate=hn>0&&hn<totalHost;
    var th=$("pickAllText");
    if(th)th.textContent=totalHost?(el.checked?"取消全选":"全选 "+totalHost+" 条"):"全选";
    return;
  }
  if(EDITED_VIEW){
    var en=selectedEdited().length,totalEdited=EDITED_ITEMS.length;
    el.checked=totalEdited>0&&en===totalEdited;
    el.indeterminate=en>0&&en<totalEdited;
    var te=$("pickAllText");
    if(te)te.textContent=totalEdited?(el.checked?"取消全选":"全选 "+totalEdited+" 条"):"全选";
    return;
  }
  if(SHARES_VIEW){
    var sn=Object.keys(state.selected).length,totalShare=SHARE_ITEMS.length;
    el.checked=totalShare>0&&sn===totalShare;el.indeterminate=sn>0&&sn<totalShare;
    var ts=$("pickAllText");
    if(ts)ts.textContent=totalShare?(el.checked?"取消全选":"全选 "+totalShare+" 条"):"全选";
    return;
  }
  if(TRASH_VIEW){
    var n=Object.keys(state.selected).length,total=TRASH_ITEMS.length;
    el.checked=total>0&&n===total;el.indeterminate=n>0&&n<total;
    var tx=$("pickAllText");if(tx)tx.textContent=total?(el.checked?"取消全选":"全选 "+total+" 条"):"全选";
    return;
  }
  var rows=filtered().concat(visibleDirs().map(function(d){return {k:"d:"+d.id,dir:d};})),sel=0;
  for(var i=0;i<rows.length;i++){
    var r=rows[i],isDir=r.dir&&typeof r.dir==="object";
    if(isDir?state.selectedDirs[r.dir.id]:state.selected[r.k])sel++;}
  el.checked=rows.length>0&&sel===rows.length;
  el.indeterminate=sel>0&&sel<rows.length;
  var t=$("pickAllText");
  if(t)t.textContent=rows.length?(el.checked?"取消全选":"全选 "+rows.length+" 个"):"全选";}
function clearAllFilters(){
  /* 只清"筛选"维度：位置（f.dir）是**导航**而非筛选，清筛选不该把人弹回顶层。*/
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";state.page=1;render();}
/* ---------- M5 文件管理 / 回收站 ----------*/
var CMD=null,WCMD=null;   /* WCMD=Web 命令态（peekserver ...）*/
function baseName(p){var a=String(p||"").split("/");return a[a.length-1]||p;}
function fsTarget(){return (TRASH_VIEW||SHARES_VIEW)?null:uploadTarget();}
function selPayload(){return {files:Object.keys(state.selected),dirs:Object.keys(state.selectedDirs)};}
function fsAfter(j,okMsg){
  if(j&&j.trash_count!==undefined){TRASH_COUNT=j.trash_count;TRASH_TOTAL=TRASH_COUNT;}
  if(!j||!j.success){toast((j&&j.error)||"失败");return false;}
  var errs=j.errors||[];
  if(errs.length)toast(okMsg+"；失败 "+errs.length+"："+errs[0].error);
  else toast(okMsg);
  LOADED={};                 /* 目录内容可能变了，下次进入重新拉，避免旧缓存*/
  rescan(true);return true;
}
function clipSelection(mode){
  if(MOV.busy){toast("正在移动…");return;}
  if(TRASH_VIEW||SHARES_VIEW)return;
  var p=selPayload(),n=p.files.length+p.dirs.length;
  if(!n){toast("没有选中项");return;}
  CLIP={mode:mode,files:p.files,dirs:p.dirs};
  toast((mode==="cut"?"cut ":"copied ")+n);
}
/* 移动/复制的轻量操作态。busy 立即置位防重复提交；150ms 后才显示 dock
   不确定条，避免同盘文件 13ms 快路径闪一下。cancel 走 AbortController 断开请求，
   服务端 断连中止会停复制并清理临时文件。*/
function movBegin(label,n){
  if(MOV.busy)return null;
  MOV.busy=true;MOV.visible=false;MOV.label=label;MOV.n=n;
  MOV.job=null;MOV.kind=null;MOV.resumed=false;MOV.total=0;MOV.done=0;
  MOV.ctrl=(typeof AbortController!=="undefined")?new AbortController():null;
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.add("indet");
  $("movFill").style.width="";$("movPct").textContent="";
  clearTimeout(MOV.timer);
  MOV.timer=setTimeout(function(){
    if(!MOV.busy)return;
    MOV.visible=true;
    $("movName").textContent=label+" "+n+"…";
    $("movPct").textContent="";
    renderActionBar();
  },150);
  return MOV.ctrl;
}
function movEnd(){
  clearTimeout(MOV.timer);MOV.timer=null;
  if(MOV.poll){clearTimeout(MOV.poll);MOV.poll=null;}
  MOV.busy=false;MOV.visible=false;MOV.ctrl=null;
  $("selBox").hidden=false;
  renderActionBar();
}
/* job 轮询/确定进度/取消。*/
function movStoreClear(){try{localStorage.removeItem("peek-mov-job");}catch(e){}}
function fmtEta(s){
  s=Math.ceil(Number(s)||0);
  if(s<0)return "";
  if(s<60)return "~"+s+"s";
  if(s<3600)return "~"+Math.ceil(s/60)+"m";
  return "~"+Math.floor(s/3600)+"h"+Math.ceil((s%3600)/60)+"m";
}
function movPaint(j){
  var pct=Math.max(0,Math.min(100,parseInt(j&&j.pct,10)||0));
  $("movFill").style.width=pct+"%";
  var txt=pct+"%";
  if(j&&j.eta!==null&&j.eta!==undefined&&j.state!=="done")txt+=" · "+fmtEta(j.eta);
  $("movPct").textContent=txt;
  var name=(MOV.kind==="cut"?"moving ":"copying ")+MOV.n+"…";
  if(j&&j.current)name+=" "+j.current;
  $("movName").textContent=name;
}
function movJobStart(jobId,mode,n,total){
  clearTimeout(MOV.timer);MOV.timer=null;
  if(MOV.poll){clearTimeout(MOV.poll);MOV.poll=null;}
  MOV.job=jobId;MOV.kind=mode;MOV.n=n;MOV.total=total||0;MOV.done=0;
  MOV.busy=true;MOV.visible=true;MOV.ctrl=null;MOV.resumed=false;
  try{localStorage.setItem("peek-mov-job",
      JSON.stringify({id:jobId,mode:mode,n:n}));}catch(e){}
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.remove("indet");
  $("movFill").style.width="0%";$("movPct").textContent="0%";
  $("movName").textContent=(mode==="cut"?"moving ":"copying ")+n+"…";
  $("selBox").hidden=true;$("movBox").hidden=false;$("upCancel").hidden=false;
  renderActionBar();
  movPoll();
}
function movJobFinish(j){
  var mode=MOV.kind||"cut";
  movStoreClear();
  MOV.job=null;MOV.kind=null;
  movEnd();
  if(j&&j.state==="canceled"){toast("已取消"+(mode==="cut"?"移动":"复制"));}
  else if(j&&j.state==="error"){toast("失败："+((j.error)||"操作失败"));}
  else {
    var res=(j&&j.result)||{},done=res.done||0,errs=res.errors||[];
    var msg=(mode==="cut"?"moved ":"copied ")+done;
    if(errs.length)toast(msg+"；失败 "+errs.length+"："+errs[0].error);else toast(msg);
    if(res.trash_count!==undefined){TRASH_COUNT=res.trash_count;TRASH_TOTAL=TRASH_COUNT;}
    if(mode==="cut"){CLIP=null;clearSelection();}
  }
  rescan(true);
}
function movPoll(){
  if(!MOV.job)return;
  var jid=MOV.job;
  fetch(BASE+"/fs/job/"+encodeURIComponent(jid),{cache:"no-store"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(jid!==MOV.job)return;
      if(!j||!j.success||!j.job){
        if(MOV.resumed){movStoreClear();MOV.job=null;MOV.kind=null;movEnd();}
        else movJobFinish({state:"error",error:"任务不存在"});
        return;
      }
      movPaint(j.job);
      if(j.job.state==="done"||j.job.state==="error"||j.job.state==="canceled"){
        movJobFinish(j.job);return;
      }
      MOV.poll=setTimeout(movPoll,500);
    }).catch(function(){
      if(jid!==MOV.job)return;
      MOV.poll=setTimeout(movPoll,1000);
    });
}
function movCancelJob(){
  if(!MOV.job)return;
  var jid=MOV.job;
  post("/fs/job/"+encodeURIComponent(jid)+"/cancel",{}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"取消失败");return;}
    if(j.job)movPaint(j.job);
  }).catch(function(){toast("失败：无法连接服务");});
}
function resumeMoveJob(){
  if(!SERVICE)return;
  var raw=null;
  try{raw=localStorage.getItem("peek-mov-job");}catch(e){}
  if(!raw)return;
  var info=null;try{info=JSON.parse(raw);}catch(e){}
  if(!info||!info.id){movStoreClear();return;}
  MOV.job=info.id;MOV.kind=info.mode||"cut";MOV.n=info.n||0;
  MOV.busy=true;MOV.visible=true;MOV.ctrl=null;MOV.resumed=true;
  var bar=$("movBox").querySelector(".upbar");
  if(bar)bar.classList.remove("indet");
  $("movFill").style.width="0%";$("movPct").textContent="0%";
  $("movName").textContent=(MOV.kind==="cut"?"moving ":"copying ")+MOV.n+"…";
  $("selBox").hidden=true;$("movBox").hidden=false;$("upCancel").hidden=false;
  renderActionBar();
  movPoll();
}
function pasteClip(){
  if(MOV.busy){toast("正在移动…");return;}
  if(!CLIP){toast("剪贴板为空");return;}
  var target=fsTarget();
  if(!target){toast("请先进入某个目录");return;}
  var clip=CLIP;
  var ctrl=movBegin(clip.mode==="cut"?"moving":"copying",
                    clip.files.length+clip.dirs.length);
  post(clip.mode==="cut"?"/fs/move":"/fs/copy",
       {files:clip.files,dirs:clip.dirs,to:target},ctrl?ctrl.signal:undefined)
    .then(function(j){
      if(j&&j.async&&j.job){
        movJobStart(j.job,clip.mode,clip.files.length+clip.dirs.length,j.total);
        return;
      }
      movEnd();
      if(fsAfter(j,(clip.mode==="cut"?"moved ":"copied ")+
          (clip.files.length+clip.dirs.length))){
        if(clip.mode==="cut"){CLIP=null;clearSelection();rescan(true);}
      }
    }).catch(function(err){
      movEnd();
      if(err&&err.name==="AbortError"){toast("已取消移动");rescan(true);}
      else toast("失败：无法连接服务");
    });
}
function startPageCmd(pages){
  /* 点 1/2 → 命令栏 `page:` 模式（沿用 startCmd 的 saved/恢复语义），只收 0-9*/
  if(WCMD)endWebCmd(true);
  if(CMD)endCmd();
  if(!(pages>1))return;
  CMD={kind:"page",pages:pages,saved:$("q").value,savedPlaceholder:$("q").placeholder,
       savedInputMode:$("q").inputMode||""};
  $("cmdMode").textContent="page:";$("cmdMode").hidden=false;
  $("q").value=String(state.page);$("q").placeholder="1–"+pages;
  $("q").inputMode="numeric";
  var h=$("cmdHint");if(h)h.innerHTML="<b>↵</b> go";
  $("q").focus();$("q").select();
}
function startCmd(kind,target){
  if(TRASH_VIEW||SHARES_VIEW||!SERVICE)return;
  if(WCMD)endWebCmd(true);
  if(CMD)endCmd();                           /* 先收掉上一条命令，避免 saved 被覆盖*/
  var label=kind==="mkdir"?"new folder:":(kind==="newfile"?"new file:":"rename:");
  var src=null,initial="";
  if(kind==="rename"){
    if(target&&target.file){                 /* 预览头点名改名，目标就是当前预览文件*/
      var tx=byKey(target.file);if(!tx)return;
      src={file:tx.k};initial=tx.n;
    }else{
      var p=selPayload(),n=p.files.length+p.dirs.length;
      if(n!==1){toast("rename 只能选中一项");return;}
      if(p.files.length){var x=byKey(p.files[0]);if(!x)return;src={file:x.k};initial=x.n;}
      else{var d=dirById(p.dirs[0]);if(!d)return;src={dir:d.id};initial=d.name;}
    }
  }else if(!fsTarget()){toast("请先进入某个目录");return;}
  CMD={kind:kind,src:src,fromPreview:!!(target&&target.file),
       saved:$("q").value,savedPlaceholder:$("q").placeholder,
       savedInputMode:$("q").inputMode||""};
  $("cmdMode").textContent=label;$("cmdMode").hidden=false;
  $("q").value=initial;$("q").placeholder="name";
  $("q").focus();$("q").select();
}
function endCmd(){
  if(!CMD)return;
  $("cmdMode").hidden=true;$("cmdMode").textContent="";
  $("q").value=CMD.saved;$("q").placeholder=CMD.savedPlaceholder;
  $("q").inputMode=CMD.savedInputMode||"";
  var h=$("cmdHint");if(h)h.innerHTML="<b>↵</b> filter";
  CMD=null;
}
/* Web 命令态——完整 `peekserver set/unset` 由服务端 /api/command 执行。
   输入以 peekserver 开头时不再当搜索词；Esc 恢复原搜索；提交失败保留文本。*/
function webCmdEligible(v){return /^peekserver(?:\s|$)/.test(String(v||""));}
function webCmdAllowed(){
  return !!(SERVICE&&!SHARE_VIEW&&!TRASH_VIEW&&!SHARES_VIEW&&!EDITED_VIEW&&!HOSTING_VIEW&&!RECV_VIEW);
}
function _webCmdHint(html){var h=$("cmdHint");if(h)h.innerHTML=html;}
function beginWebCmd(){
  if(WCMD||CMD)return;
  WCMD={saved:state.filters.q,busy:false};
  _webCmdHint("<b>↵</b> run");
}
function endWebCmd(restore){
  if(!WCMD)return;
  var saved=WCMD.saved;WCMD=null;
  _webCmdHint("<b>↵</b> filter");
  if(restore)$("q").value=saved||"";
}
function submitWebCmd(){
  if(!WCMD||WCMD.busy)return;
  if(!webCmdAllowed()){endWebCmd(true);render();return;}
  var cmd=String($("q").value||"").trim();
  if(!/^peekserver\s+/.test(cmd)){
    toast("用法：peekserver set <name> [=] <ext>...、unset <name> 或 accent <name>");
    return;
  }
  WCMD.busy=true;_webCmdHint("…");
  post("/api/command",{cmd:cmd}).then(function(j){
    if(!WCMD)return;
    WCMD.busy=false;
    if(!j||!j.success){
      _webCmdHint("<b>↵</b> run");
      toast((j&&j.error)||"命令失败");
      return;
    }
    if(j.accent){
      document.documentElement.dataset.accent=j.accent;
      endWebCmd(true);toast(j.message||("accent: "+j.accent));
      return;
    }
    SETS=j.sets||[];FILTER_SETS_MAX=parseInt(j.max,10)||FILTER_SETS_MAX;
    if(state.filters.set&&!setById(state.filters.set))state.filters.set="";
    var msg=j.message||"已保存";
    endWebCmd(true);toast(msg);render();
  }).catch(function(){
    if(!WCMD)return;
    WCMD.busy=false;_webCmdHint("<b>↵</b> run");
    toast("失败：无法连接服务");
  });
}
function cmdSubmit(){
  if(!CMD)return;
  if(CMD.kind==="page"){
    var n=parseInt($("q").value,10);
    if(!n){toast("输入页码 1–"+CMD.pages);return;}
    n=Math.max(1,Math.min(n,CMD.pages));
    state.page=n;endCmd();
    if(TRASH_VIEW)loadTrash();else render();
    return;
  }
  var name=$("q").value.trim();
  if(!name){toast("名称不能为空");return;}
  var kind=CMD.kind,src=CMD.src,p;
  var fromPreview=!!CMD.fromPreview;           /* 改名成功后保留预览到新 key*/
  if(kind==="rename"){
    p=post("/fs/rename",{file:src.file,dir:src.dir,name:name});
  }else{
    var target=fsTarget();if(!target){toast("请先进入某个目录");return;}
    p=post(kind==="mkdir"?"/fs/mkdir":"/fs/newfile",{dir:target,name:name});
  }
  p.then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    var newPath=j.path||null;
    endCmd();toast(kind==="rename"?"renamed":"created");
    rescan(true,false,fromPreview?newPath:null);
  }).catch(function(){toast("失败：无法连接服务");});
}
function openDelete(){
  if(MOV.busy){toast("正在移动…");return;}
  if(TRASH_VIEW||SHARES_VIEW)return;
  var n=selCount();if(!n){toast("没有选中项");return;}
  $("delN").textContent=n;
  openModal("delOv",$("trashBtn"));
}
function deleteSelected(){
  if(MOV.busy)return;
  post("/fs/delete",selPayload()).then(function(j){
    if(fsAfter(j,"moved "+((j&&j.done)||0)+" to trash")){
      closeModal("delOv");clearSelection();rescan(true);
    }
  }).catch(function(){toast("失败：无法连接服务");});
}
function openEmpty(){
  $("emptyN").textContent=TRASH_COUNT;
  var counts={};
  TRASH_ITEMS.forEach(function(it){var r=it.root_name||"root";counts[r]=(counts[r]||0)+1;});
  var names=Object.keys(counts);
  $("emptyRoots").textContent=names.length>1?
    "（"+names.map(function(n){return n+" "+counts[n];}).join("、")+"）":"";
  openModal("emptyOv",$("emptyBtn"));
}
function emptyTrash(){
  post("/trash/empty",{}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    var errs=j.errors||[];
    closeModal("emptyOv");
    TRASH_COUNT=(j.trash_count!==undefined)?j.trash_count:0;TRASH_TOTAL=TRASH_COUNT;
    loadTrash();
    toast(errs.length?("emptied；失败 "+errs.length):"emptied");
  }).catch(function(){toast("失败：无法连接服务");});
}
function restoreSelection(){
  var ids=Object.keys(state.selected);
  if(!ids.length){toast("没有选中项");return;}
  post("/trash/restore",{ids:ids}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    var errs=j.errors||[];
    toast(errs.length?("restored "+j.done+"；失败 "+errs.length+"："+errs[0].error):
                      ("restored "+j.done));
    clearSelection();loadTrash();rescan(true,true);
  }).catch(function(){toast("失败：无法连接服务");});
}
function enterTrash(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  TRASH_VIEW=true;SHARES_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";state.page=1;
  $("q").value="";
  loadTrash();
}
function loadTrash(){
  if(!SERVICE)return;
  var limit=state.pageSize||100;
  var offset=Math.max(0,(state.page-1)*limit);
  var q=state.filters.q||"";
  fetch(BASE+"/trash?offset="+offset+"&limit="+limit+"&q="+encodeURIComponent(q))
    .then(function(r){return r.json();}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"读取回收站失败");return;}
      TRASH_ITEMS=j.items||[];
      TRASH_TOTAL=(j.total!==undefined)?j.total:TRASH_ITEMS.length;
      TRASH_COUNT=TRASH_TOTAL;
      TRASH_MATCHED=(j.count!==undefined)?j.count:TRASH_ITEMS.length;
      var pages=Math.max(1,Math.ceil(TRASH_MATCHED/limit));
      if(!TRASH_ITEMS.length&&state.page>1&&TRASH_MATCHED>0){
        state.page=pages;loadTrash();return;      /* 空页回落到最后一页*/
      }
      render();
    }).catch(function(){toast("读取回收站失败");});
}
function renderTrash(){
  /* 服务端分页/搜索；标题显示匹配数/总数。*/
  var total=TRASH_TOTAL||0;
  $("count").innerHTML=state.filters.q
    ? ("<b>"+TRASH_MATCHED+"</b> matches / "+total+" items")
    : ("<b>"+total+"</b> items");
  var p=$("pager");p.innerHTML="";
  var box=el("span","retbox");
  box.appendChild(document.createTextNode("auto-clean "));
  /* 0/30/180/365 四挡点击循环；0 显示 off，去掉手填输入框*/
  var tok=el("button","ret-tok",retentionLabel(TRASH_RETENTION));
  tok.type="button";tok.id="retTok";
  tok.title="点击切换：off → 30 days → 180 days → 365 days";
  tok.setAttribute("aria-label",
    "自动清理保留期 "+retentionLabel(TRASH_RETENTION)+"，点击切换");
  box.appendChild(tok);
  /* 显示来源 ui/config/default；仅 ui（=settings 覆盖）时给 reset*/
  box.appendChild(el("span","sep","·"));
  var src=el("span","ret-src",TRASH_RETENTION_SRC);
  src.title="保留期来源："+TRASH_RETENTION_SRC;
  src.setAttribute("aria-label","保留期来源 "+TRASH_RETENTION_SRC);
  box.appendChild(src);
  if(TRASH_RETENTION_SRC==="ui"){
    var rb=el("button","ret-reset","reset");rb.type="button";rb.id="retReset";
    rb.title="删除 UI 覆盖，回到 config 的保留期";
    box.appendChild(rb);
  }
  p.appendChild(box);
  var pages=Math.max(1,Math.ceil(TRASH_MATCHED/state.pageSize));
  if(pages>1){
    /* trash 只保留 p/P 与 < >，不新增页码列表；文本化与文件视图同口径。*/
    var prev=el("button","pg prev","<");prev.type="button";prev.title="上一页";prev.setAttribute("aria-label","上一页");
    prev.disabled=state.page<=1;prev.setAttribute("data-go",String(state.page-1));
    var cur=el("button","pages",state.page+"/"+pages);cur.type="button";
    cur.setAttribute("data-jump",String(pages));cur.title="跳转到页码";cur.setAttribute("aria-label","跳转到页码");
    var next=el("button","pg next",">");next.type="button";next.title="下一页";next.setAttribute("aria-label","下一页");
    next.disabled=state.page>=pages;next.setAttribute("data-go",String(state.page+1));
    p.appendChild(prev);p.appendChild(cur);p.appendChild(next);
  }
  var box=el("span","pgsize");box.appendChild(sizeBtn());p.appendChild(box);
  var c=$("content");c.innerHTML="";
  if(!TRASH_ITEMS.length){
    c.appendChild(el("div","empty",state.filters.q?"no matching items in trash":"trash is empty"));
    return;}
  var tb=el("table","filelist trashlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";tr.appendChild(h0);
  tr.appendChild(el("th",null,"name"));
  tr.appendChild(el("th","c-text","original path"));
  tr.appendChild(el("th","c-time","deleted"));
  tr.appendChild(el("th","c-size","size"));
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  TRASH_ITEMS.forEach(function(it){
    var row=document.createElement("tr");row.setAttribute("data-trash-key",it.id);
    if(state.selected[it.id])row.className="sel";
    var td0=document.createElement("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[it.id];cb.setAttribute("data-trash-pick",it.id);
    cb.setAttribute("aria-label","选中 "+it.name);td0.appendChild(cb);row.appendChild(td0);
    var nm=el("td","name");nm.appendChild(el("bdi",null,it.name));row.appendChild(nm);
    var rel=el("td","c-text");rel.appendChild(el("bdi",null,(it.root_name||"")+"/"+it.rel));row.appendChild(rel);
    row.appendChild(el("td","dim c-time",fmtTime(it.ts)));
    row.appendChild(el("td","dim c-size",it.dir?"dir":fmt(it.size)));
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}

/* ---------- hosting 管理视图 ----------*/
function enterHosting(){
  if(!SERVICE)return;
  endCmd();
  HOSTING_VIEW=true;TRASH_VIEW=false;SHARES_VIEW=false;EDITED_VIEW=false;
  clearSelection();state.filters.q="";state.filters.type="";state.filters.set="";state.page=1;
  $("q").value="";loadHosting();
}
function loadHosting(){
  if(!SERVICE)return;
  fetch(BASE+"/hosting").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取 hosting 失败");return;}
    HOSTING_ITEMS=j.items||[];
    HOSTING_COUNT=parseInt(j.count,10)||HOSTING_ITEMS.length;
    HOSTING_CAP=parseInt(j.cap,10)||0;
    HOSTING_TOTAL=parseInt(j.total,10)||0;
    render();
  }).catch(function(){toast("读取 hosting 失败");});
}
function selectedHosting(){
  return HOSTING_ITEMS.filter(function(it){return !!state.selected[it.id];});
}
function hostCapLabel(cap){
  cap=(cap===undefined?HOSTING_CAP:cap);
  return cap?cap+" G":"off";
}
function hostCapValueLabel(bytes){
  if(!bytes)return "off";
  return Math.round(bytes/(1024*1024*1024))+" G";
}
function hostFormat(it){
  if(it.kind==="dir")return "folder";
  var n=it.name||"",i=n.lastIndexOf(".");
  if(i<=0||i===n.length-1)return "file";
  return n.slice(i+1).toLowerCase();
}
function renderHosting(){
  $("count").innerHTML="<b>"+HOSTING_COUNT+"</b> items";
  var p=$("pager");p.innerHTML="";
  var box=el("span","retbox");
  box.appendChild(document.createTextNode("cap "));
  var tok=el("button","ret-tok",hostCapLabel());
  tok.type="button";tok.id="hostCapTok";
  tok.title="点击切换：off → 8 G → 16 G → off（每条目各自上限；文件夹按整包汇总）";
  tok.setAttribute("aria-label","托管流量上限 "+hostCapLabel()+"" +"，点击切换");
  box.appendChild(tok);
  box.appendChild(el("span","sep","·"));
  box.appendChild(el("span","ret-src",fmt(HOSTING_TOTAL)+" served"));
  p.appendChild(box);
  var c=$("content");c.innerHTML="";
  if(!HOSTING_ITEMS.length){
    c.appendChild(el("div","empty","hosting is empty"));
    return;
  }
  var tb=el("table","filelist hostlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";tr.appendChild(h0);
  tr.appendChild(el("th",null,"file"));
  tr.appendChild(el("th","c-text","type"));
  tr.appendChild(el("th","c-size","size"));
  tr.appendChild(el("th","c-time","published"));
  tr.appendChild(el("th","c-size","traffic"));
  tr.appendChild(el("th","c-text","status"));
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  HOSTING_ITEMS.forEach(function(it){
    var row=document.createElement("tr");
    row.setAttribute("data-hosting-key",it.id);
    if(state.selected[it.id])row.className="sel";
    var td0=document.createElement("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[it.id];cb.setAttribute("data-hosting-pick",it.id);
    cb.setAttribute("aria-label","选中 "+it.name);td0.appendChild(cb);row.appendChild(td0);
    var nm=el("td","name");
    var a=el("a",null,it.name);a.href=it.url||"#";a.target="_blank";a.rel="noopener";
    if(it.status==="missing")a.title="源文件已不可用";
    else if(it.source)a.title=it.source;
    nm.appendChild(a);row.appendChild(nm);
    row.appendChild(el("td","c-text",hostFormat(it)));
    row.appendChild(el("td","dim c-size",it.kind==="dir"?(it.size?fmt(it.size):"—"):fmt(it.size)));
    row.appendChild(el("td","dim c-time",fmtTime(it.created_at)));
    var trTd=el("td","dim c-size");
    trTd.appendChild(document.createTextNode(fmt(it.traffic)+" / "));
    var capBtn=el("button","host-cap",it.cap?hostCapValueLabel(it.cap):"∞");
    capBtn.type="button";capBtn.setAttribute("data-host-cap","1");
    capBtn.title="点击切换 off → 8 G → 16 G（每条目各自上限）";
    capBtn.setAttribute("aria-label","流量上限 "+hostCapValueLabel(it.cap)+"，点击切换");
    trTd.appendChild(capBtn);
    row.appendChild(trTd);
    var st=el("td","c-text",it.status);
    if(it.status==="cap hit")st.className="c-text danger";
    if(it.status==="missing")st.className="c-text dim";
    row.appendChild(st);
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}
function cycleHostCap(){
  var next=HOSTING_CAP===0?8:(HOSTING_CAP===8?16:0);
  post("/hosting/cap",{cap:next}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败：cap 未保存");return;}
    HOSTING_CAP=parseInt(j.cap,10)||0;
    toast("cap: "+hostCapLabel());
    loadHosting();
  }).catch(function(){toast("失败：无法连接服务");});
}
function copyHostingUrls(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  _copyText(sel.map(function(it){return it.url;}).join("\n"),function(){
    toast("已复制 "+sel.length+" 条公开链接");
  },function(){toast("复制失败：请手动复制");});
}
function unpublishHosting(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  if(!confirm("停用 "+sel.length+" 条托管链接？源文件不受影响。"))return;
  post("/hosting/unpublish",{ids:sel.map(function(it){return it.id;})}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    toast("已停用 "+j.done+" 条");clearSelection();loadHosting();
  }).catch(function(){toast("失败：无法连接服务");});
}
function rotateHosting(){
  var sel=selectedHosting();
  if(sel.length!==1){toast("请只选一条");return;}
  if(!confirm("换新 token？旧链接立即失效，统计/cap 保留。"))return;
  post("/hosting/rotate",{id:sel[0].id}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    _copyText(j.url,function(){toast("已换链接，新 URL 已复制");},
              function(){toast("已换链接");});
    clearSelection();loadHosting();
  }).catch(function(){toast("失败：无法连接服务");});
}
function resetHosting(){
  var sel=selectedHosting();
  if(!sel.length){toast("没有选中项");return;}
  if(!confirm("清零 "+sel.length+" 条条目的流量计数？"))return;
  post("/hosting/reset",{ids:sel.map(function(it){return it.id;})}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    toast("已清零 "+j.done+" 条");clearSelection();loadHosting();
  }).catch(function(){toast("失败：无法连接服务");});
}

function _retToast(j){
  toast("auto-clean: "+(j.days?j.days+" days":"off")+(j.purged?(" · purged "+j.purged):""));
}
function postRetention(days){
  post("/trash/retention",{days:days}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败");return;}
    TRASH_RETENTION=days;TRASH_RETENTION_SRC=j.src||"ui";
    _retToast({days:days,purged:j.purged});
    loadTrash();
  }).catch(function(){toast("失败：无法连接服务");});
}
/* 删除 settings 覆盖、回落到 config（无键即默认 0）；保留 filter_sets。*/
function postRetentionReset(){
  post("/trash/retention",{reset:true}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"失败：设置未保存");return;}
    TRASH_RETENTION=parseInt(j.days,10)||0;
    TRASH_RETENTION_SRC=j.src||"default";
    _retToast(j);
    loadTrash();
  }).catch(function(){toast("失败：无法连接服务");});
}
/* 保留期四挡循环；点击即生效，不再二次确认*/
function retentionLabel(days){
  return days>0?(days+" days"):"off";
}
function _retNext(days){
  for(var i=0;i<RET_STOPS.length;i++){
    if(RET_STOPS[i]>days)return RET_STOPS[i];
  }
  return 0;
}
function cycleRetention(){
  postRetention(_retNext(TRASH_RETENTION));
}
/* reset 也直接生效（删 settings 覆盖 → 回落 config）*/
function applyReset(){
  postRetentionReset();
}

/* ---------- M9 分享：创建 / 管理 / 复制 / 撤销 ----------*/
var SHARE_PENDING=[],SHARE_CLEAN_PENDING=[];
function enterShares(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  SYS_OPEN.shares=1;
  SHARES_VIEW=true;TRASH_VIEW=false;EDITED_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";
  loadShares();
}
function loadShares(){
  fetch(BASE+"/shares").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取链接失败");return;}
    SHARE_ITEMS=j.items||[];
    SHARE_COUNT=(j.count!==undefined)?j.count:SHARE_ITEMS.length;
    /* 接收方编辑后 edited 计数会变；随 /shares 刷新，避免必须 F5 才出现子行*/
    if(j.edited_count!==undefined)EDITED_COUNT=parseInt(j.edited_count,10)||0;
    render();
  }).catch(function(){toast("读取链接失败");});
}
function fmtLeft(ts){
  var d=Math.max(0,Math.floor(ts-Date.now()/1000));
  var h=Math.floor(d/3600),m=Math.floor((d%3600)/60),s=d%60;
  return (h?pad(h)+":":"")+pad(m)+":"+pad(s);
}
function selectedShares(){
  return SHARE_ITEMS.filter(function(it){return !!state.selected[it.id];});
}
function paintShareExpiry(){
  Array.prototype.forEach.call(document.querySelectorAll("[data-share-exp]"),function(n){
    var ts=parseFloat(n.getAttribute("data-share-exp"));
    if(ts<=Date.now()/1000){n.textContent="expired";n.className="share-status";return;}
    var left=ts-Date.now()/1000;
    n.textContent=fmtLeft(ts);
    n.className="share-status"+(left<300?" danger":(left<1800?"":" ok"));
  });
}
function shareRow(it){
  var recv=it.mode==="receive";
  var row=el("tr");row.setAttribute("data-share-id",String(it.id));
  if(state.selected[it.id])row.className="sel";
  var td0=el("td");
  var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
  cb.checked=!!state.selected[it.id];cb.setAttribute("data-share-pick",String(it.id));
  cb.setAttribute("aria-label","选中链接 "+it.id);td0.appendChild(cb);row.appendChild(td0);
  var td=el("td","name");
  /* 主行 = 分享标题；空标题回退 `1 file`/`N files`。次行是文件名。*/
  var title=(it.title||"").trim();
  var label=title||(recv?"receive":(it.count===1?(it.names[0]||"1 file"):(it.count+" files")));
  td.appendChild(el("bdi",null,label));
  if(recv){
    var rsub=el("span","sub","receive · "+(it.target||""));
    td.appendChild(rsub);
  }else if(it.names&&it.names.length&&(it.count>1||title)){
    var sub=el("span","sub");
    sub.appendChild(document.createTextNode(it.names.join("、")+(it.count>3?" …":"")));
    td.appendChild(sub);
  }
  row.appendChild(td);
  /* EDIT 紧跟 CONTENT；N · close 或仅 0（点击加一轮并开放）*/
  var te=el("td","c-edit");
  if(it.allow_edit){
    var cnt=parseInt(it.remaining,10)||0;
    var add=el("button","edit-add"+(cnt>0?" on":""),String(cnt));add.type="button";
    add.setAttribute("data-share-add",String(it.id));
    add.disabled=!it.can_add;
    add.setAttribute("aria-label","剩余编辑轮数 "+cnt+"，点击加一轮");
    add.title=cnt>=9?"最多 9 轮":
      (it.can_add?"点击加一轮（上限 9）":"没有可增加的轮数");
    if(cnt>0){
      var eb=el("button","b q","close");eb.type="button";
      eb.setAttribute("data-share-edit",String(it.id));
      eb.setAttribute("data-share-act","close");
      eb.title="结束编辑，剩余轮数归零";
      var wrap=el("span","edit-cell");
      wrap.appendChild(add);wrap.appendChild(el("span","edit-sep","·"));wrap.appendChild(eb);
      te.appendChild(wrap);
    }else{
      te.appendChild(add);
    }
  } else {
    te.appendChild(document.createTextNode("—"));
  }
  row.appendChild(te);
  var tdS=el("td","dim c-size",recv?(fmt(it.recv_bytes)+" / "+fmt(it.recv_cap)):fmt(it.bytes));
  if(recv)tdS.title="received / capacity";
  row.appendChild(tdS);
  /* 创建时间用相对时间（与文件 MODIFIED / edited LAST EDIT 同口径），title 给完整时间*/
  var tdT=el("td","dim c-time",fmtRel(it.created_at));
  tdT.title=fmtTime(it.created_at);
  row.appendChild(tdT);
  var ex=el("td","dim c-exp");
  if(it.revoked){
    ex.appendChild(el("span","share-status rev","revoked"));
  }else{
    var st=el("span","share-status"+(it.expired?"":" ok"),it.expired?"expired":fmtLeft(it.expires_at));
    st.setAttribute("data-share-exp",String(it.expires_at));
    ex.appendChild(st);
  }
  row.appendChild(ex);
  return row;
}
function renderShares(){
  $("count").innerHTML="<b>"+SHARE_ITEMS.length+"</b> links";
  $("pager").innerHTML="";
  var c=$("content");c.innerHTML="";
  if(!SHARE_ITEMS.length){
    c.appendChild(el("div","empty","no links yet — select files or one folder and press link"));
    return;
  }
  var tb=el("table","filelist sharelist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");
  tr.appendChild(h0);
  tr.appendChild(el("th",null,"content"));
  var hc=el("th","c-edit","edit");hc.style.width="calc(var(--col-time) + var(--space-4))";tr.appendChild(hc);
  var hs=el("th","c-size","size");hs.style.width="var(--col-size)";tr.appendChild(hs);
  var ht=el("th","c-time","created");ht.style.width="var(--col-time)";tr.appendChild(ht);
  var he=el("th","c-exp","expires");he.style.width="var(--col-time)";tr.appendChild(he);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  SHARE_ITEMS.forEach(function(it){body.appendChild(shareRow(it));});
  tb.appendChild(body);c.appendChild(tb);
  paintShareExpiry();
}
var HIST_CTX=null;
function enterEdited(){
  if(!SERVICE)return;
  endCmd();                                  /* 切视图即取消未提交的命令*/
  SYS_OPEN.shares=1;
  EDITED_VIEW=true;SHARES_VIEW=false;TRASH_VIEW=false;HOSTING_VIEW=false;clearSelection();
  state.filters.q="";state.filters.type="";state.filters.set="";
  $("q").value="";
  loadEdited();
}
function loadEdited(){
  fetch(BASE+"/share/edited").then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取编辑归档失败");return;}
    EDITED_ITEMS=j.items||[];EDITED_COUNT=EDITED_ITEMS.length;
    render();
  }).catch(function(){toast("读取编辑归档失败");});
}
function editedKey(it){return "e:"+it.share_id+":"+it.ord;}
function selectedEdited(){
  return EDITED_ITEMS.filter(function(it){return !!state.selected[editedKey(it)];});
}
var EDIT_DEL_PENDING=[];
function openEditDelete(){
  var sel=selectedEdited();
  if(!sel.length){toast("没有选中编辑归档");return;}
  EDIT_DEL_PENDING=sel.slice();
  $("editDelN").textContent=String(sel.length);
  openModal("editDelOv",$("editDeleteBtn"));
}
function deleteEditedRevisions(){
  if(!EDIT_DEL_PENDING.length)return;
  var list=EDIT_DEL_PENDING.slice();EDIT_DEL_PENDING=[];
  var done=0,failed=0,i=0,okBtn=$("editDelOk");
  if(okBtn)okBtn.disabled=true;
  function finish(){
    if(okBtn)okBtn.disabled=false;
    closeModal("editDelOv");clearSelection();loadEdited();
    toast(failed?("已删除 "+done+"；失败 "+failed):("已删除 "+done+" 个归档"));
  }
  function next(){
    if(i>=list.length){finish();return;}
    var it=list[i++];
    post("/share/history/clear",{share_id:parseInt(it.share_id,10),
      ord:parseInt(it.ord,10)}).then(function(j){
      if(j&&j.success)done++;else failed++;
      next();
    }).catch(function(){failed++;next();});
  }
  next();
}
function renderEdited(){
  $("count").innerHTML="<b>"+EDITED_ITEMS.length+"</b> edited files";
  $("pager").innerHTML="";
  var c=$("content");c.innerHTML="";
  if(!EDITED_ITEMS.length){
    c.appendChild(el("div","empty","no edited files yet"));
    return;
  }
  var tb=el("table","filelist editlist"),thead=document.createElement("thead"),tr=document.createElement("tr");
  var h0=el("th");h0.style.width="var(--col-pick)";h0.setAttribute("aria-label","选择");
  tr.appendChild(h0);
  tr.appendChild(el("th",null,"file"));
  var hs=el("th","c-text c-share","share");
  hs.style.width="calc(var(--col-time) + var(--space-4))";tr.appendChild(hs);
  var hv=el("th","c-vers","versions");
  hv.style.width="var(--col-size)";tr.appendChild(hv);
  var hz=el("th","c-size","size");
  hz.style.width="var(--col-size)";tr.appendChild(hz);
  var ht=el("th","c-time","last edit");
  ht.style.width="var(--col-time)";tr.appendChild(ht);
  thead.appendChild(tr);tb.appendChild(thead);
  var body=document.createElement("tbody");
  EDITED_ITEMS.forEach(function(it){
    var row=el("tr"),k=editedKey(it);
    if(state.selected[k])row.className="sel";
    row.setAttribute("data-hist-key",k);
    row.setAttribute("data-hist-share",String(it.share_id));
    row.setAttribute("data-hist-ord",String(it.ord));
    row.setAttribute("data-hist-name",it.name);
    var td0=el("td");
    var cb=document.createElement("input");cb.type="checkbox";cb.className="cbx";
    cb.checked=!!state.selected[k];cb.setAttribute("data-edited-pick",k);
    cb.setAttribute("aria-label","选中归档 "+it.name);td0.appendChild(cb);
    row.appendChild(td0);
    row.appendChild(el("td","name",it.name));
    row.appendChild(el("td","c-text c-share",it.share_label||""));
    row.appendChild(el("td","dim c-vers",String(it.versions)));
    row.appendChild(el("td","dim c-size",fmt(it.bytes)));
    var tdTime=el("td","dim c-time",fmtRel(it.last_at));
    tdTime.title=fmtTime(it.last_at);
    row.appendChild(tdTime);
    body.appendChild(row);
  });
  tb.appendChild(body);c.appendChild(tb);
}
function openShareHistory(shareId,ord,name){
  HIST_CTX={share:shareId,ord:ord,name:name||""};
  $("shareHistoryTitle").textContent="history · "+(name||("share #"+shareId));
  $("shareHistoryList").innerHTML="";
  $("shareHistoryFoot").textContent="";
  openModal("shareHistoryOv",$("content"));
  fetch(BASE+"/share/history?id="+encodeURIComponent(shareId)+
        "&ord="+encodeURIComponent(ord)).then(function(r){return r.json();}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"读取历史失败");return;}
    renderShareHistory(j.items||[]);
  }).catch(function(){toast("读取历史失败");});
}
function renderShareHistory(items){
  var list=$("shareHistoryList");list.innerHTML="";
  $("shareHistoryFoot").textContent=items.length+(items.length===1?" revision":" revisions");
  if(!items.length){list.appendChild(el("div","empty","no revisions"));return;}
  items.forEach(function(it){
    var row=el("div","histrow");
    row.appendChild(el("span","dim",fmtTime(it.created_at)));
    row.appendChild(el("span","dim c-size",fmt(it.size)));
    var acts=el("span","acts");
    var dl=el("button","b q","download");dl.type="button";
    dl.setAttribute("data-hist-act","download");dl.setAttribute("data-hist-id",String(it.id));acts.appendChild(dl);
    var rs=el("button","b q","restore");rs.type="button";
    rs.setAttribute("data-hist-act","restore");rs.setAttribute("data-hist-id",String(it.id));acts.appendChild(rs);
    var del=el("button","b q danger","delete");del.type="button";
    del.setAttribute("data-hist-act","delete");del.setAttribute("data-hist-id",String(it.id));acts.appendChild(del);
    row.appendChild(acts);list.appendChild(row);
    syncButtonSeps(acts);   /* 历史行是重建式渲染，逐行同步中点*/
  });
}
function histAction(act,id){
  if(!id)return;
  if(act==="download"){location.href=BASE+"/share/revision/"+encodeURIComponent(id);return;}
  if(act==="restore"){
    post("/share/restore",{id:parseInt(id,10)}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"恢复失败");return;}
      toast("已恢复");if(HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      loadEdited();
    }).catch(function(){toast("失败：无法连接服务");});return;
  }
  if(act==="delete"){
    post("/share/revision/delete",{ids:[parseInt(id,10)]}).then(function(j){
      if(!j||!j.success){toast((j&&j.error)||"删除失败");return;}
      if(HIST_CTX)openShareHistory(HIST_CTX.share,HIST_CTX.ord,HIST_CTX.name);
      loadEdited();
    }).catch(function(){toast("失败：无法连接服务");});return;
  }
}
function clearShareHistory(){
  if(!HIST_CTX)return;
  post("/share/history/clear",{share_id:parseInt(HIST_CTX.share,10),
    ord:parseInt(HIST_CTX.ord,10)}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"清理失败");return;}
    closeModal("shareHistoryOv");loadEdited();
  }).catch(function(){toast("失败：无法连接服务");});
}
function shareEditAdmin(id,action){
  post("/share/edit",{id:parseInt(id,10),action:action}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"操作失败");return;}
    loadShares();if(EDITED_COUNT)loadEdited();
  }).catch(function(){toast("失败：无法连接服务");});
}
function shareText(it){
  return location.origin+it.path;
}
function copyShareText(text,okMsg){
  function done(){toast(okMsg||"已复制链接");}
  function fallback(){
    var ta=document.createElement("textarea");ta.value=text;
    ta.style.position="fixed";ta.style.left="-9999px";ta.setAttribute("readonly","");
    document.body.appendChild(ta);ta.select();
    var ok=false;try{ok=document.execCommand("copy");}catch(e){}
    document.body.removeChild(ta);
    if(ok)done();else toast("复制失败：请手动复制");
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done,fallback);
  }else fallback();
}
function copySelectedShares(){
  var sel=selectedShares(),active=sel.filter(function(it){return it.active;});
  if(!active.length){toast("没有可复制的有效链接");return;}
  var skipped=sel.length-active.length;
  var text=active.map(shareText).join("\n\n");
  copyShareText(text,"已复制 "+active.length+" 条链接"+
    (skipped?"（跳过 "+skipped+" 条已关闭）":""));
}
function copyShare(){
  if(!SHARE_MADE)return;
  copyShareText(location.origin+SHARE_MADE.path,"已复制链接");
}
function shareCurlCmd(path,mode){
  var url=location.origin+path;
  var q='"'+String(url).replace(/"/g,'\\"')+'"';
  if((mode||"send")==="receive")return "curl -fL -F \"file=@x.bin\" "+q+"/u";
  return "curl -fL -o share.zip "+q+"/zip";
}
function shareCurlMsg(forResult){
  var who=forResult?"（发给对方执行）":"";
  if(isLocalHost())return "已复制 curl 命令"+who+"（本机地址，仅本机可用）";
  return "已复制 curl 命令"+who;
}
function copyShareCurl(){
  if(!SHARE_MADE)return;
  copyShareText(shareCurlCmd(SHARE_MADE.path,SHARE_MADE.mode),shareCurlMsg(true));
}
function copySharePageCurl(){
  if(!SHARE_VIEW)return;
  copyShareText(shareCurlCmd(BASE,RECV_VIEW?"receive":"send"),shareCurlMsg());
}
function writableDir(p){
  if(!p)return false;
  var r=rootOf(p);
  return !!r&&ROOT_RO[r]!==true;
}
/* 方向由选择/位置决定；混合/多目录直接不给 link，避免语义冲突。*/
function linkContext(){
  if(!SERVICE||SHARE_VIEW||RECV_VIEW)return null;
  var nf=Object.keys(state.selected).length,nd=Object.keys(state.selectedDirs).length;
  if(nf>0&&nd>0)return null;
  if(nf>0){
    var items=Object.keys(state.selected).map(byKey).filter(Boolean);
    return items.length?{mode:"send",items:items}:null;
  }
  if(nd===1){
    var d=dirById(Object.keys(state.selectedDirs)[0]);
    if(d&&writableDir(d.path))return {mode:"receive",dir:d,label:disp(d.path)};
    return null;
  }
  if(nd===0){
    var p=state.filters.dir;
    if(!p&&ROOTS.length>1)return null;
    if(!p&&ROOTS.length===1){
      var rid=ROOT_IDS[ROOTS[0]];
      if(rid&&writableDir(ROOTS[0]))return {mode:"receive",
        dir:{id:rid,path:ROOTS[0],name:rootLabel(ROOTS[0])},label:disp(ROOTS[0])};
      return null;
    }
    if(p&&writableDir(p)){
      var id=dirIdByPath(p);
      if(id)return {mode:"receive",dir:dirById(id)||{id:id,path:p,name:baseName(p)},label:disp(p)};
    }
  }
  return null;
}
function shareCmdHtml(){
  var recv=MAKE_MODE==="receive";
  var flags = '<span class="grp"><span class="flg">--ttl</span>'
    + '<button type="button" class="tok val" id="shareTtlTok" title="切换有效期" aria-label="切换链接有效期">'
    + '<b id="shareTtlText">' + shareTtlLabel(MAKE_TTL) + '</b></button></span>'
    + (recv
      ? '<span class="grp"><span class="flg">--size</span>'
        + '<button type="button" class="tok val" id="shareSizeTok" title="整条链接的接收容量，点击切换 8/16 G" aria-label="接收容量">'
        + '<b id="shareSizeText">' + MAKE_SIZE_GB + '</b></button></span>'
        + '<span class="grp"><span class="flg">--speed</span>'
        + '<button type="button" class="tok val" id="shareSpeedTok" title="整条链接的上传限速，点击切换不限/30/50/100 MB/s" aria-label="上传限速">'
        + '<b id="shareSpeedText">' + (MAKE_SPEED_MB ? String(MAKE_SPEED_MB) : 'off') + '</b></button></span>'
      : '<span class="grp" id="shareEditGroup"><span class="flg">--edit</span>'
        + '<button type="button" class="tok edit' + (MAKE_EDIT_LIMIT > 0 ? " on" : "") + '" id="shareEditTok"'
        + ' title="可编辑轮数 0-9，点击 +1" aria-label="可编辑轮数">'
        + '<b id="shareEditText">' + MAKE_EDIT_LIMIT + '</b></button></span>');
  /* 标题改为 --title；命令与终端 `peekserver link send/receive` 同形。
     flags 包进 .smflags——桌面 display:contents 保持原布局，手机上独占一行。*/
  return '<span class="p">$</span> peekserver link '+(recv?"receive":"send")
    + ' <span class="grp"><span class="flg">--title</span>'
    + ' <input id="shareTitleIn" class="share-title" type="text" maxlength="40"'
    + ' placeholder="title" aria-label="链接标题" autocomplete="off" spellcheck="false"></span>'
    + '<span class="smflags">' + flags + '</span>'
    + '<span class="share-cmd-paths" id="shareCmdPaths"></span>';
}
/* 标题空位随内容变宽（6ch–24ch），空值按 placeholder 量宽，保持下划线可见*/
function shareTitleFit(el){
  if(!el)return;
  var ctx=shareTitleFit._ctx;
  if(!ctx){ctx=document.createElement("canvas").getContext("2d");shareTitleFit._ctx=ctx;}
  try{ctx.font=getComputedStyle(el).font;}catch(e){return;}
  var w=ctx.measureText(el.value||el.placeholder||"").width;
  el.style.width=Math.max(58,Math.min(300,Math.ceil(w)+12))+"px";
}
function shareCmdPathsText(){
  if(MAKE_MODE==="receive"){
    var p=MAKE_TARGET&&MAKE_TARGET.path;
    return p?shellArg(disp(p)):"";
  }
  return SHARE_PICK.map(function(x){return shellArg(disp(x.p||""));}).join(" ");
}
function syncShareCommand(){
  var t = $("shareTtlText"); if (t) t.textContent = shareTtlLabel(MAKE_TTL);
  var e = $("shareEditTok"), et = $("shareEditText");
  if (et) et.textContent = String(MAKE_EDIT_LIMIT);
  if (e) {
    e.classList.toggle("on", MAKE_EDIT_LIMIT > 0);
    e.setAttribute("aria-label", "可编辑轮数 " + MAKE_EDIT_LIMIT);
    e.title = MAKE_EDIT_LIMIT >= 9 ? "最多 9 轮" : "可编辑轮数 0-9，点击 +1";
  }
  var sz = $("shareSizeText"); if (sz) sz.textContent = String(MAKE_SIZE_GB);
  var sp = $("shareSpeedText"); if (sp) sp.textContent = MAKE_SPEED_MB ? String(MAKE_SPEED_MB) : "off";
  var cp = $("shareCmdPaths"); if (cp) cp.textContent = shareCmdPathsText();
  var sf = $("shareFoot");
  if (sf && MAKE_MODE === "receive" && $("shareResult").hidden)
    sf.textContent = "receive · " + MAKE_SIZE_GB + " G" + (MAKE_SPEED_MB ? " · " + MAKE_SPEED_MB + " M/s" : "");
  var cs = $("shareCreateStatus");
  if (cs && !SHARE_VIEW) cs.textContent = MAKE_MODE === "receive" ? "upload only"
    : (MAKE_EDIT_LIMIT > 0 ? "editable" : "read-only");
}
function resetShareCmd(){
  $("shareCmd").innerHTML = shareCmdHtml();
  syncShareCommand();
}
function cycleShareTtl(){
  var i = SHARE_TTLS.indexOf(MAKE_TTL);
  MAKE_TTL = SHARE_TTLS[(i + 1) % SHARE_TTLS.length];
  syncShareCommand();
}
function cycleShareEditLimit(){
  if(MAKE_EDIT_LIMIT < 9)MAKE_EDIT_LIMIT += 1;
  syncShareCommand();
}
function cycleShareSize(){
  MAKE_SIZE_GB = MAKE_SIZE_GB === 8 ? 16 : 8;
  syncShareCommand();
}
function cycleShareSpeed(){
  var speeds = [0, 30, 50, 100];
  MAKE_SPEED_MB = speeds[(speeds.indexOf(MAKE_SPEED_MB) + 1) % speeds.length];
  syncShareCommand();
}
function openShare(items,opts){
  opts=opts||{};
  if(!SERVICE)return;
  var ctx=null;
  if(!items){
    ctx=linkContext();
    if(!ctx){toast("请选择文件，或进入可写目录/选中一个目录");return;}
    items=ctx.mode==="send"?ctx.items:[];
  }else{
    items=items.filter(Boolean);
    if(!items.length){toast("没有可链接文件");return;}
  }
  SHARE_PICK=items;SHARE_MADE=null;SHARE_BUSY=false;
  MAKE_TTL=86400; MAKE_EDIT_LIMIT=0;
  MAKE_SIZE_GB=8; MAKE_SPEED_MB=0;
  MAKE_MODE=(ctx&&ctx.mode==="receive")?"receive":"send";
  MAKE_TARGET=(MAKE_MODE==="receive")?ctx.dir:null;
  $("shareSel").innerHTML="";
  if(MAKE_MODE==="receive"){
    $("shareSel").hidden=true;
    $("shareTargetRow").hidden=false;
    $("shareTargetName").textContent=ctx.label||disp(ctx.dir.path);
    $("shareSelStat").hidden=true;
    $("shareFoot").textContent="receive · "+MAKE_SIZE_GB+" G";
  }else{
    items.forEach(function(x){
      var row=el("div","smrow");
      row.appendChild(el("span","ic",typeName(x.t).charAt(0)));
      row.appendChild(el("span","nm",x.n));
      row.appendChild(el("span","mt",typeName(x.t)));
      row.appendChild(el("span","mt",fmt(x.s||0)));
      $("shareSel").appendChild(row);
    });
    $("shareSel").hidden=false;
    $("shareTargetRow").hidden=true;
    $("shareSelStat").hidden=false;$("shareSelN").hidden=false;
    $("shareSelN").textContent=String(items.length);
    $("shareFoot").textContent="selected "+items.length+" files";
  }
  var canEdit=items.some(function(x){
    return /\.(txt|md|markdown)$/i.test(x.n||"") && (x.s||0)<=2097152;
  });
  if(opts.defaultEdit&&canEdit)MAKE_EDIT_LIMIT=1;
  $("shareResult").hidden=true;
  $("shareCapRow").hidden=true;
  $("shareQrRow").hidden=true;
  $("shareQr").removeAttribute("src");
  $("shareQrNote").hidden=true;
  $("shareCopy").hidden=true;
  $("shareCopyCurl").hidden=true;
  $("shareCreate").hidden=false;
  $("shareCreate").disabled=false;
  resetShareCmd();
  var eg=$("shareEditGroup");
  if(eg)eg.hidden=!canEdit;
  var ms=$("linkModeSend"),mr=$("linkModeRecv");
  if(ms)ms.className=MAKE_MODE==="send"?"on":"";
  if(mr)mr.className=MAKE_MODE==="receive"?"on":"";
  openModal("shareOv",opts.trigger||$("shareBtn"));
  var ti=$("shareTitleIn");
  if(ti){ti.value="";shareTitleFit(ti);ti.focus();}
}
/* 预览头 share——当前文件直接进创建弹层；可编辑文本默认开 1 轮。*/
function openSharePreview(){
  var x=_lbX();
  if(!SERVICE||SHARE_VIEW||!x)return;
  openShare([x],{trigger:$("lbShare"),defaultEdit:true});
}
/* 结果态二维码。localhost/0.0.0.0 对手机不可达，只显示一行提示。*/
function isLocalHost(){
  var h=(location.hostname||"").toLowerCase();
  return h==="127.0.0.1"||h==="localhost"||h==="::1"||h==="[::1]"||h==="0.0.0.0";
}
function renderShareQr(it,active){
  var grid=$("shareRGrid"),row=$("shareQrRow"),img=$("shareQr"),note=$("shareQrNote");
  if(!row||!img||!note)return;
  if(grid)grid.classList.remove("loop");
  img.removeAttribute("src");img.hidden=false;note.hidden=true;row.hidden=true;
  if(!active)return;
  row.hidden=false;
  if(isLocalHost()){
    img.hidden=true;note.hidden=false;
    if(grid)grid.classList.add("loop");
    return;
  }
  img.src=BASE+"/share/qr/"+it.id;
}
function showShareResult(it,created){
  var mode=it.mode||MAKE_MODE,recv=(mode==="receive");
  var active=(it.active!==undefined)?!!it.active:true;
  SHARE_MADE={path:it.path,mode:mode};
  $("shareLink").textContent=location.origin+it.path;
  $("shareExpOut").textContent=fmtTime(it.expires_at);
  $("shareSel").hidden=true;
  $("shareSelStat").hidden=true;
  $("shareTargetRow").hidden=true;
  $("shareResult").hidden=false;
  $("shareCapRow").hidden=!recv;
  if(recv){
    var cap=it.recv_cap||(MAKE_SIZE_GB*1073741824);
    $("shareCapOut").textContent=Math.round(cap/1073741824)+" G";
  }
  $("shareCmd").innerHTML='<span class="p">$</span> '+mode+(created?" created":"");
  var foot;
  if(!active)foot=it.revoked?"revoked":"expired";
  else if(recv)foot="receive · "+Math.round((it.recv_cap||MAKE_SIZE_GB*1073741824)/1073741824)+" G"+
    ((created&&MAKE_SPEED_MB)?(" · "+MAKE_SPEED_MB+" M/s"):"");
  else foot=((created?SHARE_PICK.length:(it.count||0)))+" files · read-only";
  $("shareFoot").textContent=foot;
  $("shareCopy").hidden=!active;
  $("shareCopyCurl").hidden=!active;
  $("shareCreate").hidden=true;
  $("shareCreate").disabled=false;
  renderShareQr(it,active);
}
/* links 行点击 → 重开同一个 auth 壳结果态（含二维码），不新增弹层。*/
function openShareResult(it,trigger){
  if(!SERVICE||!it)return;
  var recv=(it.mode==="receive");
  SHARE_PICK=[];SHARE_MADE=null;SHARE_BUSY=false;
  MAKE_MODE=recv?"receive":"send";MAKE_TARGET=null;
  var ms=$("linkModeSend"),mr=$("linkModeRecv");
  if(ms)ms.className=recv?"":"on";
  if(mr)mr.className=recv?"on":"";
  $("shareSel").innerHTML="";
  var eg=$("shareEditGroup");if(eg)eg.hidden=true;
  showShareResult(it,false);
  openModal("shareOv",trigger||$("shareBtn"));
}
function createShare(){
  if(SHARE_BUSY)return;
  if(MAKE_MODE==="receive"){
    if(!MAKE_TARGET)return;
  }else if(!SHARE_PICK.length)return;
  var ttl=MAKE_TTL;
  SHARE_BUSY=true;$("shareCreate").disabled=true;
  var titleIn=$("shareTitleIn");
  var title=titleIn?titleIn.value:"";
  var payload={ttl:ttl,title:title};
  if(MAKE_MODE==="receive"){
    payload.mode="receive";payload.dir=MAKE_TARGET.id;payload.size=MAKE_SIZE_GB;payload.speed=MAKE_SPEED_MB;
  }else{
    payload.files=SHARE_PICK.map(function(x){return x.k;});
    payload.edit_limit=MAKE_EDIT_LIMIT;
  }
  post("/share",payload)
    .then(function(j){
      SHARE_BUSY=false;$("shareCreate").disabled=false;
      if(!j||!j.success){toast((j&&j.error)||"链接创建失败");return;}
      SHARE_MADE=j;
      SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT+1;
      showShareResult(j,true);
      renderSidebar();
      toast("link created");
    }).catch(function(){
      SHARE_BUSY=false;$("shareCreate").disabled=false;
      toast("失败：无法连接服务");
    });
}
function openShareRevoke(){
  var sel=selectedShares();
  if(!sel.length){toast("没有选中链接");return;}
  if(!sel.every(function(it){return it.active;})){toast("只能停用全部选中的有效链接");return;}
  SHARE_PENDING=sel.map(function(it){return it.id;});
  $("shareDelName").textContent=sel.length+" 个链接";
  openModal("shareDelOv",$("shareRevokeBtn"));
}
function revokeShare(){
  if(!SHARE_PENDING.length)return;
  post("/share/revoke",{ids:SHARE_PENDING}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"停用失败");return;}
    var errs=j.errors||[];
    SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT;
    SHARE_PENDING=[];clearSelection();closeModal("shareDelOv");
    toast(errs.length?("已停用 "+((j.done)||0)+"；失败 "+errs.length):
                      ("已停用 "+((j.done)||0)));
    loadShares();
  }).catch(function(){toast("失败：无法连接服务");});
}
var SHARE_REGEN_PENDING=null;
function openShareRegenerate(){
  var sel=selectedShares();
  if(sel.length!==1||!sel[0].active){toast("请选择一条有效链接");return;}
  SHARE_REGEN_PENDING=sel[0].id;
  openModal("shareRegenOv",$("shareRegenBtn"));
}
function regenerateShare(){
  if(!SHARE_REGEN_PENDING)return;
  var id=SHARE_REGEN_PENDING;SHARE_REGEN_PENDING=null;
  post("/share/regenerate",{id:id}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"重新生成失败");return;}
    closeModal("shareRegenOv");clearSelection();loadShares();
    toast("已重新生成链接");
  }).catch(function(){toast("失败：无法连接服务");});
}
function openShareClean(){
  var sel=selectedShares();
  if(!sel.length){toast("没有选中链接");return;}
  if(!sel.every(function(it){return !it.active;})){toast("只能清理已停用或过期的链接");return;}
  SHARE_CLEAN_PENDING=sel.map(function(it){return it.id;});
  $("shareCleanN").textContent=String(sel.length);
  openModal("shareCleanOv",$("shareCleanBtn"));
}
function cleanShares(){
  if(!SHARE_CLEAN_PENDING.length)return;
  post("/share/clean",{ids:SHARE_CLEAN_PENDING}).then(function(j){
    if(!j||!j.success){toast((j&&j.error)||"清理失败");return;}
    var errs=j.errors||[];
    SHARE_COUNT=(j.share_count!==undefined)?j.share_count:SHARE_COUNT;
    SHARE_CLEAN_PENDING=[];clearSelection();closeModal("shareCleanOv");
    toast(errs.length?("已清理 "+((j.done)||0)+"；失败 "+errs.length):
                      ("已清理 "+((j.done)||0)));
    loadShares();
  }).catch(function(){toast("失败：无法连接服务");});
}
setInterval(function(){if(SHARES_VIEW)paintShareExpiry();},1000);
function fmtShareTtl(s){
  s=Math.max(0,s);
  var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
  return (h?String(h).padStart(2,"0")+":":"")+
    String(m).padStart(2,"0")+":"+String(c).padStart(2,"0");
}
function shareExpTick(){
  if(!SHARE_VIEW)return;
  var b=$("shareExpVal");
  if(!b)return;
  if(SHARE_TTL<=0){
    b.textContent="expired";
    $("shareExp").classList.add("expired");
    var z=$("zipDl");if(z){z.disabled=true;z.hidden=true;}
    var ru=$("recvUpload");if(ru){ru.disabled=true;ru.hidden=false;}
    Array.prototype.forEach.call(document.querySelectorAll("#content a[download]"),function(a){
      a.removeAttribute("href");a.classList.add("dead");
    });
    return;
  }
  b.textContent=fmtShareTtl(SHARE_TTL);
  SHARE_TTL--;
}
function recvType(name){
  var m=/\.([a-z0-9]+)$/i.exec(name||""),e=m?("."+m[1].toLowerCase()):"";
  if(/\.(png|jpe?g|gif|webp|bmp|avif)$/.test(e))return "img";
  if(/\.(mp4|m4v|webm|ogv|mov|mkv|avi|3gp|ts)$/.test(e))return "video";
  if(/\.(mp3|m4a|aac|wav|ogg|oga|opus|flac|wma|aiff)$/.test(e))return "audio";
  if(/\.(iso|img|dmg|vhd|vhdx|qcow2|vmdk)$/.test(e))return "disk";
  if(/\.(html?|svg)$/.test(e))return "html";
  if(/\.(txt|md|markdown|log|csv|json|xml|ya?ml|toml|ini|conf|sh|py|js|ts|css|go|rs|c|h|cpp|java|rb|php)$/.test(e))return "txt";
  return "other";
}
function recvAvailable(){return Math.max(0,RECV_CAP-RECV_BYTES);}
function recvSync(){
  var cap=$("recvCap");
  if(cap){cap.hidden=false;cap.textContent="available "+fmt(recvAvailable())+" / "+fmt(RECV_CAP);}
  var full=RECV_BYTES>=RECV_CAP;
  var ru=$("recvUpload");if(ru){ru.disabled=full||UP.busy;ru.hidden=false;}
}
function recvDropFiles(dt){
  var items=dt&&dt.items;
  if(items&&items.length){
    for(var i=0;i<items.length;i++){
      var en=items[i].webkitGetAsEntry&&items[i].webkitGetAsEntry();
      if(en&&en.isDirectory){toast("暂不支持文件夹；请选择文件");return;}
    }
  }
  upStart(dt&&dt.files,{recv:true});
}
function openShareClose(){
  if(!SHARE_VIEW||HOST_VIEW)return;
  var recv=RECV_VIEW;
  $("shareCloseTitle").textContent="结束分享？";
  $("shareCloseBody").textContent=recv
    ?"结束后链接立即失效，所有接收方都无法再上传。"
    :"结束后链接立即失效，所有接收方都无法再访问。";
  var b=$("shareCloseOk");
  if(b){b.textContent="end";b.classList.add("danger");b.classList.remove("q");b.disabled=false;}
  openModal("shareCloseOv",$("acctBtn"));
}
function closeShare(){
  if(!SHARE_VIEW)return;
  var action="revoke";
  var b=$("shareCloseOk");
  if(b&&b.disabled)return;
  if(b)b.disabled=true;
  fetch(BASE+"/"+action,{method:"POST",
    headers:{"Content-Type":"application/json"},body:"{}"})
    .then(function(r){return r.json();})
    .then(function(j){
      if(!j||!j.success){if(b)b.disabled=false;toast((j&&j.error)||"失败");return;}
      location.href=BASE;
    }).catch(function(){if(b)b.disabled=false;toast("失败：无法连接服务");});
}
function applyShareMode(){
  if(!SHARE_VIEW)return;
  document.documentElement.classList.add("share-mode");
  if(RECV_VIEW){
    document.documentElement.classList.add("recv-mode");
    var dz=$("dropZone");
    if(dz){var db=dz.querySelector(".dz-box");if(db)db.textContent="松开以上传到接收目录";}
    recvSync();
  }
  syncAcctAction();
  var q=$("q");if(q)q.placeholder=RECV_VIEW?"upload only":"filter shared files…";
  var se=$("shareExp");if(se)se.hidden=false;
  shareExpTick();
  setInterval(shareExpTick,1000);
}
function initSidebarWidth(){
  var rz=$("sdResizer"),side=$("sidebar");
  if(!rz||!side)return;
  var MIN=210,MAX=460,KEY="peek-side-w";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:821px)").matches);}
  function maxW(){return Math.max(MIN,Math.min(MAX,window.innerWidth-360));}
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w||MIN)));
    document.documentElement.style.setProperty("--sidebar-w",w+"px");
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=MIN;
  if(pc()&&stored>=MIN)lastW=apply(stored);
  var dragging=false,startX=0,startW=0;
  function move(e){
    if(!dragging)return;
    lastW=apply(startW+(e.clientX-startX));
  }
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("sd-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    dragging=true;startX=e.clientX;startW=side.getBoundingClientRect().width;
    document.documentElement.classList.add("sd-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    lastW=apply(MIN);lsSet(KEY,String(lastW));
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:MIN);
  });
}


function initPreviewWidth(){
  var rz=$("pvResizer");if(!rz)return;
  var MIN=360,MAX=960,KEY="peek-pv-w2";
  function pc(){return !!(window.matchMedia&&window.matchMedia("(min-width:1001px)").matches);}
  function pane(){var u=$("utilPane");return (u&&!u.hidden)?u:$("pvPane");}
  function defaultW(){return Math.max(420,Math.min(920,Math.round(window.innerWidth*0.48)));}
  function maxW(){
    var side=$("sidebar");
    var sw=document.documentElement.classList.contains("sd-off")?0:(side?side.getBoundingClientRect().width:210);
    return Math.max(MIN,Math.min(MAX,window.innerWidth-sw-420));
  }
  function apply(w){
    w=Math.max(MIN,Math.min(maxW(),Math.round(w)));
    document.documentElement.style.setProperty("--pv-w",w+"px");
    rz.setAttribute("aria-valuenow",String(w));
    return w;
  }
  var stored=parseInt(lsGet(KEY)||"",10),lastW=0;
  var dragging=false,startX=0,startW=0;
  if(pc())lastW=apply(stored>=MIN?stored:defaultW());
  function move(e){if(!dragging)return;lastW=apply(startW-(e.clientX-startX));}
  function end(){
    if(!dragging)return;
    dragging=false;
    document.documentElement.classList.remove("pv-resizing");
    document.removeEventListener("pointermove",move);
    document.removeEventListener("pointerup",end);
    document.removeEventListener("pointercancel",end);
    lsSet(KEY,String(lastW));
  }
  rz.addEventListener("pointerdown",function(e){
    if(!pc()||(e.pointerType==="mouse"&&e.button!==0))return;
    e.preventDefault();
    var p=pane();if(!p)return;
    dragging=true;startX=e.clientX;startW=p.getBoundingClientRect().width;
    document.documentElement.classList.add("pv-resizing");
    document.addEventListener("pointermove",move);
    document.addEventListener("pointerup",end);
    document.addEventListener("pointercancel",end);
  });
  rz.addEventListener("dblclick",function(){
    if(!pc())return;
    try{localStorage.removeItem(KEY);}catch(e){}
    lastW=apply(defaultW());
  });
  rz.addEventListener("keydown",function(e){
    if(!pc())return;
    if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
      e.preventDefault();
      lastW=apply(lastW+(e.key==="ArrowLeft"?16:-16));
      lsSet(KEY,String(lastW));
    }else if(e.key==="Home"){
      e.preventDefault();
      try{localStorage.removeItem(KEY);}catch(err){}
      lastW=apply(defaultW());
    }
  });
  window.addEventListener("resize",function(){
    if(!pc()||dragging)return;
    var w=parseInt(lsGet(KEY)||"",10);
    lastW=apply(w>=MIN?w:defaultW());
  });
}

function initRecv(){
  if(!RECV_VIEW)return;
  var fi=$("recvFile");
  fi.onchange=function(){upStart(fi.files,{recv:true});fi.value="";};
  recvSync();
}
function init(){
  var sv=lsGet(LS.view);state.view=(sv==="grid")?"grid":"list";
  var ss=lsGet(LS.sort);
  if(ss&&ss.indexOf(":")>0){var p=ss.split(":");state.sort.key=p[0];state.sort.dir=p[1]==="asc"?"asc":"desc";}
  else{state.sort.key="name";state.sort.dir="asc";}
  var sz=parseInt(lsGet(LS.size)||"",10);
  state.pageSize=PAGE_SIZES.indexOf(sz)>=0?sz:100;   /* 旧 50/200 迁移到 100*/
  var st=lsGet(LS.theme)||lsGet("ds-preview-theme");
  if(st!=="light"&&st!=="dark")st=document.documentElement.dataset.theme||"light";
  applyTheme(st==="light",false);
  applyShareMode();
  syncAcctAction();
  paintIcons();
  initRecv();
  var _hb=$("hiddenToggle");
  if(_hb){
    if(!SERVICE){_hb.hidden=true;}
    else{
      _hb.innerHTML=svgIcon(SHOW_HIDDEN?"eye":"eye-off",16);
      _hb.setAttribute("aria-pressed",SHOW_HIDDEN?"true":"false");
      _hb.title=SHOW_HIDDEN?"隐藏隐藏文件":"显示隐藏文件";
    }
  }
  $("sort").value=state.sort.key;
  $("sortDir").innerHTML=svgIcon(state.sort.dir==="asc"?"arrow-up":"arrow-down",14);
  syncView();syncZoomAvail();initSidebarWidth();initPreviewWidth();render();syncSidebarBtn();
  /* 浏览器刷新后回到离开前的插件；插件已不可用时清掉记录。*/
  var _pvSaved=_pluginViewSaved();
  if(_pvSaved){
    if(pluginById(_pvSaved))openPlugin(_pvSaved);
    else _pluginViewRemember("");
  }
  if(!RECV_VIEW){
    loadFilterSets();                          /* 自定义筛选集（服务端持久化）*/
  }
  watchButtonSeps(document.querySelector("#actionbar > .sp:not(.pvacts)"));
  /* 所有 .smft footer（分享/历史/hosting）+ 预览头文本开关；未来同款 footer 自动覆盖*/
  Array.prototype.forEach.call(document.querySelectorAll(".smft .sp"),function(sp){
    watchButtonSeps(sp);
  });
  watchButtonSeps(document.querySelector(".pvh-facts"));
  /* 其余文本按钮组——各确认弹层、手机详情抽屉*/
  watchButtonSeps($("xacts"));
  Array.prototype.forEach.call(document.querySelectorAll(".modal .mft"),function(m){
    watchButtonSeps(m);
  });
  (function(){
    var mClose=$("ttl"),ttlVal=$("ttlVal"),left=parseInt(mClose.getAttribute("data-ttl-left")||"-1",10);
    if(left<0)return;
    function f(s){var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
      return (h?h+":"+(m<10?"0":"")+m:String(m))+":"+(c<10?"0":"")+c;}
    var timer=setInterval(function(){
      if(left<=0){ttlVal.textContent="--";mClose.classList.add("ending");clearInterval(timer);return;}
      ttlVal.textContent=f(left);
      mClose.classList.toggle("ending",left<=60);left--;
    },1000);
  })();
  document.documentElement.setAttribute("data-ready",String(Math.round(performance.now())));
}
function serveUpload(files, folder) {
  if (!files || !files.length) return;
  var list = [], skipped = 0;
  for (var i = 0; i < files.length; i++) {
    var item = files[i];
    var f = item.file || item;
    var rel = item.rel || f.__peekRel ||
      (folder ? (f.webkitRelativePath || f.name) : "");
    var segs = (rel || f.name).split("/");
    var hidden = false;
    for (var j = 0; j < segs.length; j++) {
      if (segs[j].charAt(0) === ".") { hidden = true; break; }
    }
    if (hidden) { skipped++; continue; }
    list.push({f: f, rel: rel});
  }
  var stat = $("serveUpStat");
  if (!list.length) {
    if (stat) { stat.hidden = false; stat.textContent = "没有可上传的文件" +
      (skipped ? "（跳过 " + skipped + " 个隐藏）" : ""); }
    return;
  }
  var done = 0, ok = 0, failed = 0;
  if (stat) { stat.hidden = false; stat.textContent = "0/" + list.length; }
  function next() {
    if (failed) return;
    if (done >= list.length) {
      if (stat) stat.textContent = "完成 " + ok + "/" + list.length +
        (skipped ? "（跳过 " + skipped + " 个隐藏）" : "");
      setTimeout(function () {
        fetch(BASE + "/refresh", {method: "POST"}).catch(function () {}).then(function () {
          location.reload();
        });
      }, 300);
      return;
    }
    var item = list[done];
    done++;
    var xhr = new XMLHttpRequest();
    var url = BASE + "/upload";
    if (item.rel) url += "?path=" + encodeURIComponent(item.rel);
    xhr.open("POST", url);
    xhr.upload.onprogress = function (e) {
      if (stat && e.lengthComputable && e.total > 0) {
        stat.textContent = done + "/" + list.length + "  " +
          Math.round(e.loaded * 100 / e.total) + "%";
      }
    };
    xhr.onload = function () {
      var j = null;
      try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) { j = null; }
      if (xhr.status === 200 && j && j.success) { ok++; next(); return; }
      failed++;
      if (stat) stat.textContent = "失败：" +
        ((j && j.error) || ("HTTP " + xhr.status));
    };
    xhr.onerror = function () {
      failed++;
      if (stat) stat.textContent = "失败：无法连接";
    };
    var fd = new FormData();
    fd.append("file", item.f, item.f.name);
    xhr.send(fd);
  }
  next();
}
var SERVE_WATCH_SIG = window.DS_WATCH_SIG || null;
function serveWatchPoll() {
  if (!SERVE_UPLOAD || document.hidden) return;
  fetch(BASE + "/watch", {cache: "no-store"}).then(function (r) {
    return r.json();
  }).then(function (j) {
    if (!j || !j.success) return;
    if (SERVE_WATCH_SIG === null) { SERVE_WATCH_SIG = j.sig; return; }
    if (j.sig !== SERVE_WATCH_SIG) { SERVE_WATCH_SIG = j.sig; rescan(true); }
  }).catch(function () {});
}
function serviceWatchPoll() {
  if (!SERVICE || SHARE_VIEW || RECV_VIEW || document.hidden) return;
  if (PV_VIEW || TRASH_VIEW || SHARES_VIEW || EDITED_VIEW || HOSTING_VIEW) return;
  if (UP.busy || MOV.busy || ZIP.busy || LBED.on) return;
  if (document.querySelector(".modal.open") || document.querySelector(".xsheet.show")) return;
  var a = document.activeElement;
  if (a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
  rescan(true, false, null, true);
}
if (SERVICE && !SHARE_VIEW && !RECV_VIEW) setInterval(serviceWatchPoll, 5000);
if (SERVE_UPLOAD) {
  setInterval(serveWatchPoll, 3000);
  var _dz = $("dropZone");
  if (_dz) {
    var _dzb = _dz.querySelector(".dz-box");
    if (_dzb) _dzb.textContent = "松开以上传文件或文件夹";
  }
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (!t) return;
    if (t.id === "serveUpFiles") { serveUpload(t.files, false); t.value = ""; }
  });
}
init();
resumeMoveJob();
})();
</script>
</body>
</html>
"""

_LOGIN_TEMPLATE = r"""<!doctype html>
<html lang="zh-cn" data-theme="light" data-accent="__ACCENT__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='10' fill='%230a0c0a'/%3E%3Cpath d='M16 22l11 10-11 10' fill='none' stroke='%237ee787' stroke-width='6' stroke-linecap='round' stroke-linejoin='round'/%3E%3Cpath d='M34 42h14' stroke='%237ee787' stroke-width='6' stroke-linecap='round'/%3E%3C/svg%3E">
<title>PeekServer · __MODE__</title>
<script nonce="__CSP_NONCE__">
(function(){
  "use strict";
  try{
    var t=localStorage.getItem("peek-theme");
    if(t!=="light"&&t!=="dark"){
      t=(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches)?"dark":"light";
    }
    document.documentElement.dataset.theme=t;
  }catch(e){}
})();
</script>
<style>
/* ===== tokens:begin =====*/
/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New", monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  --color-canvas:         #e7e3da;
  --color-surface:        #f7f4ed;
  --color-surface-muted:  #efe9dd;
  --color-border:         #c9c0b0;
  --color-border-subtle:  #ded6c8;
  --color-text:           #25231f;
  --color-text-secondary: #6f675a;
  --color-text-tertiary:  #9b9284;
  --color-overlay:        rgba(40,35,28,.30);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* ===== tokens:end =====*/
/* ===== login:begin =====*/
/* login.css — 登录页专用组件；只引用 tokens.css 的 token，不写死颜色。*/

/* 登录页不加载 components.css 的全局 reset：必须自己清 body 默认 margin。
   否则深色主题下 8px 边距露出浏览器默认白底，看起来像一圈莫名其妙的边框；
   100vh + margin 还会多出 16px 滚动高度。*/
html, body{
  margin:0;
  padding:0;
  height:100%;
  background:var(--color-canvas);
  color:var(--color-text);
}
body{
  font-family:var(--font-mono);
  font-size:var(--text-md);
  line-height:var(--leading-base);
}
.login-wrap{
  min-height:100vh;
  box-sizing:border-box;
  display:flex;
  align-items:center;
  justify-content:center;
  padding:var(--space-5);
  background:var(--color-canvas);
  color:var(--color-text);
  position:relative;
  overflow:hidden;
}
.login-wrap::before{
  content:"";
  position:fixed;
  inset:0;
  z-index:var(--z-texture);
  background:var(--texture-overlay);
  opacity:var(--texture-opacity);
  pointer-events:none;
}
.login-win{
  position:relative;
  z-index:var(--z-sticky);
  width:min(800px, 100%);
  max-height:88vh;
  display:flex;
  flex-direction:column;
  background:var(--color-surface);
  border:var(--border-w) solid var(--color-border);
  border-radius:var(--radius-sm);
  box-shadow:var(--shadow-window);
  overflow:hidden;
}
.login-tb{
  /* 与主壳顶栏同一套 token（高度/内边距/底色/字号）；窗口高度会随之 +13px*/
  display:flex;
  align-items:center;
  gap:var(--space-2);
  height:var(--topbar-h);
  box-sizing:border-box;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  flex:none;
}
.login-logo{width:13px; height:13px; display:grid; grid-template-columns:1fr 1fr; gap:2px; flex:none;}
.login-logo i{display:block; background:var(--color-text-tertiary);}
.login-logo i:nth-child(1){background:var(--color-accent);}
.login-logo i:nth-child(4){background:var(--color-text-secondary);}
.login-path{
  font-size:var(--text-sm);
  color:var(--color-text-secondary);
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.login-path b{color:var(--color-accent); font-weight:400;}
.login-theme{
  margin-left:auto;
  width:var(--control-sm);
  height:var(--control-sm);
  position:relative;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  padding:0;
  border:0;
  border-radius:var(--radius-sm);
  background:none;
  color:var(--color-text-secondary);
  cursor:pointer;
  flex:none;
}
.login-theme::before{content:""; position:absolute; inset:calc((var(--hit) - var(--control-sm)) / -2);}
.login-theme svg{display:block;}
.login-theme:hover{color:var(--color-accent);}
.login-theme:focus-visible{outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset);}

.login-form{
  display:flex;
  flex-direction:column;
  min-height:0;
  flex:1;
}
.login-cmd{
  /* 与主壳命令行 `.cmd` 同尺寸（38px / 0 12 / surface / text-md）*/
  display:flex;
  align-items:center;
  gap:var(--space-2);
  height:var(--cmdbar-h);
  box-sizing:border-box;
  padding:0 var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  background:var(--color-surface);
  flex:none;
}
.login-cmd:focus-within{border-bottom-color:var(--color-accent);}
.login-p{
  color:var(--color-accent);
  font-size:var(--text-md);
  white-space:nowrap;
  user-select:none;
}
.login-input{
  flex:1;
  min-width:0;
  padding:var(--space-1) 0;
  background:transparent;
  border:0;
  outline:0;
  color:var(--color-text);
  font:inherit;
  font-size:var(--text-md);
  letter-spacing:2px;
  caret-color:var(--color-accent);
}
.login-input:focus-visible{outline:none;}
.login-key{
  flex:none;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:2px;
  line-height:1;
  padding:var(--space-1) var(--space-2);
  border:var(--border-w) solid var(--color-border);
  border-radius:var(--radius-sm);
  background:transparent;
  color:var(--color-text-secondary);
  font:inherit;
  font-size:var(--text-xs);
  cursor:pointer;
}
.login-key b{color:var(--color-accent); font-weight:400;}
.login-key:hover{border-color:var(--color-accent); color:var(--color-accent);}
.login-key:focus-visible{outline:var(--focus-ring) solid var(--color-accent); outline-offset:var(--focus-offset);}

.login-bd{
  position:relative;
  display:grid;
  grid-template-columns:180px minmax(0, 1fr);
  min-height:180px;
  flex:1;
  overflow:hidden;
  background:var(--color-surface);
}
.login-sd{
  padding:var(--space-2) 0;
  border-right:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  overflow:hidden;
}
.login-sd h4{
  margin:0 0 var(--space-1);
  padding:0 var(--space-3);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  font-weight:400;
  letter-spacing:.14em;
  text-transform:uppercase;
}
.login-sdrow{
  display:flex;
  align-items:center;
  gap:var(--space-2);
  padding:0 var(--space-3);
  color:var(--color-text-secondary);
  font-size:var(--text-sm);
  line-height:var(--leading-tight);
}
.login-sdrow .n{margin-left:auto; color:var(--color-text-tertiary);}
.login-sdrow.on{color:var(--color-accent);}
.login-sep{
  margin:var(--space-2);
  border:0;
  border-top:var(--border-w) dashed var(--color-border);
}
.login-mn{
  display:flex;
  flex-direction:column;
  min-width:0;
  min-height:0;
}
.login-stat{
  display:flex;
  align-items:center;
  gap:var(--space-4);
  padding:var(--space-2) var(--space-3);
  border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-secondary);
  font-size:var(--text-xs);
  flex:none;
}
.login-stat b{color:var(--color-text); font-weight:400;}
.login-stat .r{margin-left:auto; color:var(--color-text-tertiary);}
.login-hdr,
.login-row{
  display:grid;
  grid-template-columns:14px 18px minmax(0, 1fr) 60px 70px;
  gap:var(--space-2);
  padding:3px var(--space-3);
}
.login-hdr{
  border-bottom:var(--border-w) solid var(--color-border);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  letter-spacing:.04em;
}
.login-row{
  color:var(--color-text-secondary);
  font-size:var(--text-sm);
  white-space:nowrap;
  cursor:default;
  transition:background var(--dur-fast) var(--ease-out);
}
.login-row .cur{display:inline-block; width:10px; color:transparent; font-size:var(--text-sm);}
.login-row span:nth-child(3){
  overflow:hidden;
  text-overflow:ellipsis;
  color:var(--color-text);
}
.login-row:hover,
.login-row.on{background:var(--color-accent-soft);}
.login-row:hover span:nth-child(3),
.login-row.on span:nth-child(3){color:var(--color-accent);}
.login-row:hover .cur::before,
.login-row.on .cur::before{content:"▸"; color:var(--color-accent);}
.login-list{overflow:hidden;}

.login-ovl{
  position:absolute;
  inset:0;
  z-index:var(--z-sheet);
  display:flex;
  align-items:center;
  justify-content:center;
  padding:var(--space-4);
  background:var(--color-overlay);
  backdrop-filter:blur(2px);
  pointer-events:none;
}
.login-hint{
  max-width:min(100%, 560px);
  margin:0;
  padding:var(--space-2) var(--space-3);
  border:var(--border-w) solid var(--color-border);
  border-left:calc(var(--border-w) * 3) solid var(--color-accent);
  border-radius:var(--radius-sm);
  background:var(--color-surface);
  background:color-mix(in srgb, var(--color-surface) 84%, transparent);
  color:var(--color-text);
  font-size:var(--text-sm);
  line-height:var(--leading-base);
  backdrop-filter:blur(4px);
}
.login-hint::before{content:"// "; color:var(--color-text-tertiary);}
.login-hint.error{border-left-color:var(--color-danger);}
.login-hint b{color:var(--color-accent);font-weight:400;font-variant-numeric:tabular-nums;}
.login-ended{
  display:none;
  color:var(--color-text-tertiary);
  font-size:var(--text-sm);
  white-space:nowrap;
}
.login-form.static .login-input,
.login-form.static .login-key{display:none;}
.login-form.static .login-ended{display:inline; margin-left:var(--space-1);}
.login-hint.error::before{color:var(--color-danger);}

.login-ft{
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:var(--space-2);
  padding:var(--space-1) var(--space-3);
  border-top:var(--border-w) solid var(--color-border);
  background:var(--color-surface-muted);
  color:var(--color-text-tertiary);
  font-size:var(--text-xs);
  flex:none;
}
.login-ft span:first-child{color:var(--color-accent);}

@media (max-width:820px){
  .login-wrap{padding:var(--space-2);}
  .login-win{width:100%; max-height:92vh;}
  .login-bd{grid-template-columns:1fr; min-height:0;}
  .login-sd{display:none;}
  .login-cmd{flex-wrap:wrap;}
  .login-input{flex:1 1 140px;}
  .login-key{margin-left:auto;}
  .login-hint{padding:var(--space-2) var(--space-3);}
}

/* ===== login:end =====*/
</style>
</head>
<body>
<div class="login-wrap">
  <main class="login-win" aria-label="登录">
    <header class="login-tb">
      <span class="login-logo" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
      <span class="login-path">peekserver@local:~/$ <b>__MODE__</b></span>
      <button type="button" class="login-theme" id="loginTheme" title="切换深浅色" aria-label="切换深浅色"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 4v16"/></svg></button>
    </header>
    <form class="login-form__FORM_CLASS__" id="loginForm" action="__FORM_ACTION__" method="post">
      <input type="hidden" name="csrf" value="__CSRF__">
      <input type="hidden" name="next" value="__NEXT__">
      <div class="login-cmd">
        <span class="login-p" aria-hidden="true">$ __FIELD__:</span>
        <input class="login-input" id="authInput" name="__INPUT_NAME__" __INPUT_ATTRS__ autofocus>
        <button class="login-key" type="submit"><b>↵</b> __SUBMIT__</button>
        <span class="login-ended" id="loginEnded">__ENDED__</span>
      </div>
      <div class="login-bd">
        <aside class="login-sd" aria-hidden="true">
          <h4>type</h4>
          <div class="login-sdrow on"><span>#</span> all <span class="n">7</span></div>
          <div class="login-sdrow"><span>+</span> folders <span class="n">2</span></div>
          <div class="login-sdrow"><span>·</span> text <span class="n">3</span></div>
          <div class="login-sdrow"><span>·</span> image <span class="n">1</span></div>
          <div class="login-sdrow"><span>·</span> other <span class="n">1</span></div>
          <hr class="login-sep">
          <h4>dir</h4>
          <div class="login-sdrow"><span>▸</span> icons <span class="n">3</span></div>
          <div class="login-sdrow"><span>▸</span> notes <span class="n">2</span></div>
        </aside>
        <div class="login-mn" aria-hidden="true">
          <div class="login-stat">
            <span>total <b>7</b></span>
            <span>type <b>all</b></span>
            <span class="r">ready</span>
          </div>
          <div class="login-hdr">
            <span>#</span><span>type</span><span>name</span><span>size</span><span>time</span>
          </div>
          <div class="login-list">
            <div class="login-row on"><span class="cur"></span><span>+</span><span>icons/</span><span>—</span><span>now</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>hero.png</span><span>184K</span><span>2m</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>index.html</span><span>8.2K</span><span>1h</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>notes.md</span><span>2.1K</span><span>1d</span></div>
            <div class="login-row"><span class="cur"></span><span>·</span><span>backup.zip</span><span>1.4M</span><span>3d</span></div>
          </div>
        </div>
        <div class="login-ovl">
          <p class="login-hint__HINT_CLASS__" id="loginHint" role="status" aria-live="polite" data-wait="__WAIT__">__HINT__</p>
        </div>
      </div>
    </form>
    <footer class="login-ft">
      <span>__FOOTER__</span>
      <span>v__VERSION__</span>
    </footer>
  </main>
</div>
<script nonce="__CSP_NONCE__">
(function(){
  "use strict";
  var theme=document.getElementById("loginTheme");
  function apply(t){
    document.documentElement.dataset.theme=t;
  }
  function current(){
    return document.documentElement.dataset.theme==="dark"?"dark":"light";
  }
  apply(current());
  if(theme){
    theme.addEventListener("click",function(){
      var next=current()==="dark"?"light":"dark";
      apply(next);
      try{localStorage.setItem("peek-theme",next);}catch(e){}
    });
  }
  var hint=document.getElementById("loginHint");
  var wait=hint?parseInt(hint.getAttribute("data-wait"),10):0;
  if(hint&&wait>0){
    var text=hint.textContent;
    var timer=setInterval(function(){
      wait-=1;
      if(wait<=0){hint.textContent="可以重试了";clearInterval(timer);return;}
      hint.textContent=text.replace(/\d+ 秒/,wait+" 秒");
    },1000);
  }

})();
</script>
</body>
</html>
"""

_TOOL_CSS = r"""/* ============================================================
   peek · design tokens（来自设计文档，逐字）
   ------------------------------------------------------------
   源头文件。light 为默认，dark 通过 [data-theme="dark"] 覆盖。
   规则：组件 CSS 只允许引用 --color-* / --text-* / --space-* /
         --radius-* / --border-* / --shadow-* / --dur-* / --ease-*
         禁止出现 #hex、rgb()、rgba()、裸 px 间距
   ============================================================*/

:root{
  /* ---------- color · light ----------*/
  /* Haze：底色按 accent 低彩度混色；前面的静态值为旧浏览器 fallback。*/
  --color-canvas:         #f6f6f4;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 5%, #f7f7f5);
  --color-surface:        #fdfdfb;
  --color-surface:        color-mix(in srgb, var(--color-accent) 2%, #fdfdfb);
  --color-surface-muted:  #efefec;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 10%, #eeeeec);
  --color-border:         #dedfda;
  --color-border:         color-mix(in srgb, var(--color-accent) 14%, #dcdcd8);
  --color-border-subtle:  #eaebe6;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 8%, #e9e9e5);

  --color-text:           #222321;
  --color-text-secondary: #6d6f6b;
  --color-text-tertiary:  #a3a5a1;

  --color-accent:         #2d7d4f;
  --color-accent-soft:    rgba(45,125,79,.07);
  --color-on-accent:      #ffffff;
  /* 二维码静区：深浅色都必须白底，扫描器需要高对比留白*/
  --color-qr-bg:          #ffffff;

  --color-warning:        #a8690a;
  --color-info:           #2f6fb0;
  --color-violet:         #7b4bb8;
  --color-orange:         #b5601f;
  --color-danger:         #c0392b;


  /* 选中态：light 用反色*/
  --color-selection-bg:   #2d7d4f;
  --color-selection-fg:   #ffffff;

  --color-overlay:        rgba(28,28,26,.38);

  /* ---------- texture ----------*/
  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(60,70,50,.022) 0 1px, transparent 1px 4px);
  --texture-opacity: .9;

  /* ---------- shadow ----------*/
  --shadow-window:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.10);
  --shadow-drawer:   0 0 0 1px rgba(0,0,0,.04), 0 20px 60px rgba(28,28,26,.14);
  --shadow-lightbox: 0 0 0 1px rgba(0,0,0,.06), 0 32px 80px rgba(28,28,26,.22);

  /* ---------- type ----------*/
  --font-mono: "SF Mono", Menlo, Consolas, "Cascadia Code", "Courier New", monospace;
  --font-ui:   -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Helvetica Neue", sans-serif;

  --text-xs:  10.5px;
  --text-sm:  12px;
  --text-md:  13px;
  --text-lg:  15px;
  --text-xl:  19px;
  --text-2xl: 28px;

  --leading-tight: 1.25;
  --leading-base:  1.55;

  /* ---------- space · 4 base ----------*/
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 28px;
  --space-7: 40px;

  /* ---------- radius ----------*/
  --radius-sm: 2px;
  --radius-md: 4px;
  --radius-lg: 8px;
  --radius-full: 999px;

  /* ---------- border ----------*/
  --border-w: 1px;

  /* ---------- motion ----------*/
  --dur-fast: 90ms;
  --dur-base: 140ms;
  --ease-out: cubic-bezier(.2,.9,.3,1);

  /* ---------- component contract ----------*/
  --row-h: 30px;
  --hdr-h: 26px;
  --sidebar-w: 210px;
  --pv-w: clamp(420px, 48vw, 920px);
  --pv-resizer-w: 6px;
  --topbar-h: 38px;
  --cmdbar-h: 38px;

  /* ---------- component sizes / layout  ----------*/
  --control-xs: 18px;
  --control-sm: 22px;
  --icon-btn: 24px;
  --pv-ctl: 30px;          /* 内嵌预览 dock 的无边框图标命中区*/
  --icon-xs: 16px;
  --icon-xxs: 16px;
  --icon-sm: 16px;
  --icon-lg: 44px;
  --icon-stroke: 1.7;
  --gap-icon: 12px;
  --hit: 32px;
  --row-h-mobile: 32px;
  /* 分页条即使没有内容也保留与其他页面一致的高度（编辑/分享等特殊视图）*/
  /* 所有底栏（dock / 列表分页 / 窗口 footer）统一 32px；按行盒推导退役*/
  --foot-h: 32px;
  /* 行号 gutter 宽度；页面按行数覆盖（组件局部变量，非设计令牌）*/
  --ln-w: 5ch;
  --dot-sm: 7px;
  --cbx-size: 14px;
  --cbx-hit: 32px;
  --cbx-mark: 10px;
  --cbx-dash-w: 8px;
  --cbx-dash-h: 1.5px;
  --col-pick: 38px;
  --col-icon: 22px;
  --col-type: 60px;
  --col-size: 76px;
  --col-time: 92px;
  --col-acts: 104px;
  --align-name: left;
  --align-num: center;
  --align-acts: right;
  --win-w: 1440px;
  --win-h: 88vh;
  --win-pad: 20px;
  --sheet-max: 72vh;
  --grid-min: 150px;
  --grid-min-mobile: 120px;
  --bp-mobile: 820px;
  --bp-wide: 1920px;
  --z-texture: 999;
  --z-mask: 70;
  --z-sheet: 76;
  --z-modal: 85;
  --z-toast: 1001;
  --z-sticky: 2;
  --focus-ring: 2px;
  --focus-offset: 2px;
}

/* ============ dark ============*/
[data-theme="dark"]{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}

/* ============ accent ============
   green 为默认（上面的 :root / dark）；blue/violet/teal/rose 只覆盖 5 个 accent
   token。底色由 base 的 color-mix 从 --color-accent 推导，不再逐色写 base。
   浅色用墨色（降饱和），深色提亮；对底与 on-accent 都要 ≥4.5。*/
[data-theme="light"][data-accent="blue"]{
  --color-accent:         #3a5bc7;
  --color-accent-soft:    rgba(58,91,199,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #3a5bc7;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="blue"]{
  --color-accent:         #8fa8ff;
  --color-accent-soft:    rgba(143,168,255,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(143,168,255,.10);
  --color-selection-fg:   #8fa8ff;
}

[data-theme="light"][data-accent="violet"]{
  --color-accent:         #7a4bc4;
  --color-accent-soft:    rgba(122,75,196,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #7a4bc4;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="violet"]{
  --color-accent:         #c9a6f0;
  --color-accent-soft:    rgba(201,166,240,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(201,166,240,.10);
  --color-selection-fg:   #c9a6f0;
}

[data-theme="light"][data-accent="teal"]{
  --color-accent:         #0e7490;
  --color-accent-soft:    rgba(14,116,144,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #0e7490;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="teal"]{
  --color-accent:         #5fd3c4;
  --color-accent-soft:    rgba(95,211,196,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(95,211,196,.10);
  --color-selection-fg:   #5fd3c4;
}

[data-theme="light"][data-accent="rose"]{
  --color-accent:         #a63d63;
  --color-accent-soft:    rgba(166,61,99,.07);
  --color-on-accent:      #ffffff;
  --color-selection-bg:   #a63d63;
  --color-selection-fg:   #ffffff;
}
[data-theme="dark"][data-accent="rose"]{
  --color-accent:         #f08fa8;
  --color-accent-soft:    rgba(240,143,168,.10);
  --color-on-accent:      #0a0c0a;
  --color-selection-bg:   rgba(240,143,168,.10);
  --color-selection-fg:   #f08fa8;
}

/* ============================================================
    平铺皮肤：Paper（light）/ Tokyo Night（dark）
   ------------------------------------------------------------
   只覆盖底色/边框/文字层；accent 仍由现有 5 套 accent 控制。
   半径归零、纹理关闭，配合无窗口壳的方形 pane。
   ============================================================*/
html[data-theme="light"]{
  --color-canvas:         #e7e3da;
  --color-surface:        #f7f4ed;
  --color-surface-muted:  #efe9dd;
  --color-border:         #c9c0b0;
  --color-border-subtle:  #ded6c8;
  --color-text:           #25231f;
  --color-text-secondary: #6f675a;
  --color-text-tertiary:  #9b9284;
  --color-overlay:        rgba(40,35,28,.30);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}
html[data-theme="dark"]{
  --color-canvas:         #14141b;
  --color-surface:        #1a1b26;
  --color-surface-muted:  #1f2335;
  --color-border:         #2f334d;
  --color-border-subtle:  #24283b;
  --color-text:           #c0caf5;
  --color-text-secondary: #9aa5ce;
  --color-text-tertiary:  #565f89;
  --color-overlay:        rgba(8,8,12,.58);
  --texture-opacity:      0;
  --radius-sm: 0;
  --radius-md: 0;
  --radius-lg: 0;
}

/* HTML 工具页基础，独立于主壳；只使用上面的 token*/
*,*::before,*::after{box-sizing:border-box}
html,body{margin:0}
body{font-family:var(--font-mono);font-size:var(--text-sm);line-height:var(--leading-base);background:var(--color-canvas);color:var(--color-text)}
a{color:var(--color-accent)}
button,input,select,textarea{font:inherit;color:inherit}
@media (prefers-color-scheme: dark){:root{
  /* Haze dark：同一条混色公式，比例更低；fallback 为中性黑。*/
  --color-canvas:         #0b0c0b;
  --color-canvas:         color-mix(in srgb, var(--color-accent) 6%, #0b0c0b);
  --color-surface:        #101210;
  --color-surface:        color-mix(in srgb, var(--color-accent) 5%, #111311);
  --color-surface-muted:  #0b0d0b;
  --color-surface-muted:  color-mix(in srgb, var(--color-accent) 8%, #0b0d0b);
  --color-border:         #202520;
  --color-border:         color-mix(in srgb, var(--color-accent) 12%, #1f241f);
  --color-border-subtle:  #171a17;
  --color-border-subtle:  color-mix(in srgb, var(--color-accent) 9%, #171a17);

  --color-text:           #d4d4d4;
  --color-text-secondary: #8f8f8f;
  --color-text-tertiary:  #626262;

  --color-accent:         #7ee787;
  --color-accent-soft:    rgba(126,231,135,.10);
  --color-on-accent:      #0a0c0a;
  --color-qr-bg:          #ffffff;

  --color-warning:        #ffb000;
  --color-info:           #79c0ff;
  --color-violet:         #d2a8ff;
  --color-orange:         #ffa657;
  --color-danger:         #ff7b72;


  /* 选中态：dark 用软底彩字*/
  --color-selection-bg:   rgba(126,231,135,.10);
  --color-selection-fg:   #7ee787;

  --color-overlay:        rgba(0,0,0,.62);

  --texture-overlay: repeating-linear-gradient(
    0deg, rgba(0,0,0,.16) 0 1px, transparent 1px 3px);
  --texture-opacity: .35;

  --shadow-window:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.6);
  --shadow-drawer:   0 0 0 1px #000, 0 24px 80px rgba(0,0,0,.65);
  --shadow-lightbox: 0 0 0 1px #000, 0 40px 100px rgba(0,0,0,.75);
}}
"""


_SHARE_UNLOCK_TEMPLATE = _LOGIN_TEMPLATE

# === peekserver module: template.py ===
# template.py — 固定页面模板（壳代码写死，调用方不参与页面结构）
#：本模块从 server.py 拆出（**纯搬移，无行为变更**）——UI 重写要频繁改动模板，
# 独立文件才有干净的 diff；build.sh 按 ORDER 拼接，保证合并产物里
# `_INDEX_TEMPLATE` / `_SINGLE_OVERLAY` 仍在全局空间。
# 模板内长行**有意为之**（HTML/CSS/JS 单行压缩内联，防外部依赖），故 pyproject 对本文件
# 豁免 E501；改模板后务必跑真机路由测试与真实浏览器几何回归（规格）。

# ===== 固定模板=====
# 壳代码写死、调用方不参与结构；零外部依赖（无 CDN / 无字体 / 无外部图片，图标内联）。
# 占位符用 __XXX__ token（.replace 注入）。规格与验收判据。
#  预览形态（灯箱 iframe 内的用户文档 / 单文件页）的**根滚动条**样式：与 同款
# （细圆角 + 悬停显形 + 触屏常显），但颜色必须**写死成中性灰**——那份文档里没有我们的
# 主题变量 `--muted`。**它会作为 JS 字符串字面量的值插入模板，故不得含引号或换行。**
_SB_INJECT_CSS = (
    ":root{scrollbar-width:thin;scrollbar-color:transparent transparent;}"
    ":root:hover{scrollbar-color:rgba(148,153,173,.45) transparent;}"
    ":root::-webkit-scrollbar{width:12px;height:12px;}"
    ":root::-webkit-scrollbar-track{background:transparent;}"
    ":root::-webkit-scrollbar-thumb{background:transparent;border:3px solid transparent;"
    "background-clip:padding-box;border-radius:999px;}"
    ":root:hover::-webkit-scrollbar-thumb{background:rgba(148,153,173,.42);background-clip:padding-box;}"
    ":root::-webkit-scrollbar-thumb:hover{background:rgba(148,153,173,.72);background-clip:padding-box;}"
    "@media (hover:none){:root{scrollbar-color:rgba(148,153,173,.45) transparent;}"
    ":root::-webkit-scrollbar-thumb{background:rgba(148,153,173,.42);background-clip:padding-box;}}"
)

# 注入器：画廊灯箱的 iframe 与单文件页共用同一份代码（两处各自作用域内定义，互不冲突）。
# **尊重用户产物**：注入前先扫该文档的样式表——已自带滚动条规则就让位；读不到（跨域）保守跳过。
_SB_INJECT_JS = """
function _sbFit(d){
  try{
    var sh=d.styleSheets;
    for(var i=0;i<sh.length;i++){
      var rs=null;try{rs=sh[i].cssRules;}catch(e){return false;}
      if(!rs)return false;
      for(var j=0;j<rs.length;j++){var t=rs[j].cssText||"";
        if(t.indexOf("-webkit-scrollbar")>=0||t.indexOf("scrollbar-width")>=0
           ||t.indexOf("scrollbar-color")>=0)return false;}
    }
  }catch(e){return false;}
  return true;
}
function _sbInject(d){
  try{
    if(!d||d.getElementById("peek-sb"))return;
    if(!_sbFit(d))return;
    var host=d.head||d.documentElement;if(!host)return;   /* SVG 文档没有 head*/
    var s=d.createElement("style");s.id="peek-sb";s.textContent=SB_CSS;
    host.insertBefore(s,host.firstChild);
  }catch(e){}
}
function _sbBackdrop(d){
  /* 白底兜底：iframe 里**页面自己没写背景**时画布是透明的（实测会落成暗底黑字），
     故补一层白色画布——但**必须注入到文档内部**，不能放在 iframe 元素上：元素白底+圆角
     会让 Chrome 在圆角抗锯齿处混出亮边（实测角部最亮 78/255 → 25）。只在灯箱 iframe 调用；
     单文件预览是顶层文档，画布本来就是白的，不需要。*/
  try{
    if(!d||d.getElementById("peek-bd"))return;
    var w=d.defaultView;if(!w)return;
    var has=function(e){if(!e)return false;
      var c=w.getComputedStyle(e).backgroundColor;
      return !!c&&c!=="rgba(0, 0, 0, 0)"&&c!=="transparent";};
    if(has(d.documentElement)||has(d.body))return;      /* 页面自带背景：不插手*/
    var host=d.head||d.documentElement;if(!host)return;
    var s=d.createElement("style");s.id="peek-bd";s.textContent=":root{background:#fff}";
    host.insertBefore(s,host.firstChild);
  }catch(e){}
}
"""

try:
    from ._page import (  # noqa: E402, F401
        _INDEX_TEMPLATE,
        _LOGIN_TEMPLATE,
        _SHARE_UNLOCK_TEMPLATE,
        _TOOL_CSS,
    )
except ImportError:
    pass  # 合并模式：_page.py 先拼接，名字已在全局空间

# 预览形态（灯箱 iframe / 单文件页）的滚动条/白底注入代码由这两份共享，
# 模板里的 __SB_CSS__/__SB_JS__ 在这里替换掉（生成物 _page.py 只含占位符）。
_INDEX_TEMPLATE = (_INDEX_TEMPLATE
                   .replace("__SB_CSS__", _SB_INJECT_CSS)
                   .replace("__SB_JS__", _SB_INJECT_JS))

#：单文件媒体（视频/音频）的**裸播放页**内容。与 HTML 的"裸 serve"同机理
# ——单个媒体的 URL 本身就是播放器，不必先进画廊再点灯箱。
# **复用** `_SINGLE_OVERLAY` 的胶囊/关闭确认/倒计时（经 `__PEEK_SINGLE_BODY__` 注入），
# 所以这里只管播放器本体与失败回退，不复制那份交互逻辑（复制必然两处漂移）。
# 继承 取舍：原生控件、`preload="metadata"`、**不设 autoplay**、只流字节不转码；
# 解码失败给**可操作**提示（下载 / 新窗口），不假装能播。
_SINGLE_MEDIA_BODY = """<style>
html,body{margin:0;min-height:100%;background:#0a0c0a;color:#c6d2c6;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;}
html,body{scrollbar-width:thin;scrollbar-color:#2a342a transparent;}
#peekPage{min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:26px 18px 74px;box-sizing:border-box;}
#peekPage video,#peekPage audio{width:min(92vw,1100px);max-width:100%;}
#peekPage video{max-height:76vh;background:#000;border-radius:2px;box-shadow:0 18px 44px -20px rgba(0,0,0,.8);}
#peekPage .nm{font-size:12px;color:#c6d2c6;word-break:break-all;text-align:center;max-width:min(92vw,1100px);}
#peekPage .row{display:flex;gap:8px;flex-wrap:wrap;justify-content:center;}
#peekPage a.b{font-size:12px;text-decoration:none;border-radius:2px;padding:5px 11px;border:1px solid #2a342a;background:#0f120f;color:#c6d2c6;}
#peekPage a.b:hover{border-color:#7ee787;color:#7ee787;}
#peekPage a.b.primary{border-color:#7ee787;color:#7ee787;background:#0f120f;}
#peekPage a.b.primary:hover{background:#7ee787;color:#0a0c0a;}
#peekPage .fb{display:none;max-width:min(92vw,760px);text-align:center;font-size:12px;line-height:1.8;color:#ff7b72;border:1px solid #ff7b72;background:rgba(255,123,114,.08);border-radius:2px;padding:10px 14px;}
#peekPage .fb.on{display:block;}
</style>
<div id="peekPage">
  __PEEK_MEDIA_TAG__
  <div class="nm"><bdi>__PEEK_MEDIA_NAME__</bdi></div>
  <div class="row">
    <a class="b primary" id="peekDl" href="__PEEK_MEDIA_DL__" download="__PEEK_MEDIA_NAME__">下载</a>
    <a class="b" id="peekOpen" href="__PEEK_MEDIA_SRC__" target="_blank" rel="noopener">新窗口打开</a>
  </div>
  <div class="fb" id="peekFb">浏览器解不了这个文件（多见于编码不被支持，如 H.265/HEVC、.mov）。<br>请下载后用本地播放器打开。</div>
</div>
<script>
(function(){
  var m=document.getElementById('peekMedia'),fb=document.getElementById('peekFb');
  if(m){m.addEventListener('error',function(){fb.classList.add('on');});}
})();
</script>
"""

# 单文件（HTML/SVG）模式的**悬浮覆盖层**：单文件走"裸 serve"分支，
# 页面里没有模板壳，也就没有工具条/TTL 胶囊/关闭入口——用户只能等 TTL 到点或回
# 终端敲 peekserver close。这里在不改变原文件渲染方式的前提下，只注入一条 fixed 胶囊：
# 倒计时 + 点击关闭（确认后 POST /<token>/close，与模板页同一条路由）。
# 刻意**不塞**列表/提交/主题等工具条按钮：单文件模式没有多选语义，塞进来只是噪音。
# 占位符风格沿用模板（__XXX__ + .replace），HTML 插在 `</body>` 之后 / SVG 追加末尾。
_SINGLE_OVERLAY = """<style>
#peekBar{position:fixed;right:16px;bottom:16px;z-index:2147483647;display:flex;align-items:center;gap:8px;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;font-size:11px;}
#peekBar .pk{display:inline-flex;align-items:center;background:rgba(15,18,15,.94);color:#c6d2c6;border:1px solid #2a342a;border-radius:2px;padding:4px 9px;box-shadow:0 10px 26px -12px rgba(0,0,0,.7);backdrop-filter:blur(6px);font-variant-numeric:tabular-nums;white-space:nowrap;}
#peekBar #peekTtl{cursor:pointer;}
#peekBar #peekTtl:hover{background:#7ee787;border-color:#7ee787;color:#0a0c0a;}
#peekBar #peekTtl.ending{color:#ff7b72;border-color:#ff7b72;background:rgba(255,123,114,.10);}
#peekOv{position:fixed;inset:0;background:rgba(0,0,0,.62);display:none;align-items:center;justify-content:center;z-index:2147483647;padding:30px;font-family:"SF Mono",Menlo,Consolas,"Cascadia Code","Courier New",monospace;}
#peekOv.open{display:flex;}
#peekOv .box{background:#0f120f;color:#c6d2c6;border:1px solid #2a342a;border-radius:2px;max-width:460px;width:100%;overflow:hidden;box-shadow:0 24px 80px rgba(0,0,0,.7);}
#peekOv .hd{padding:10px 14px;border-bottom:1px solid #2a342a;display:flex;justify-content:space-between;align-items:center;font-size:13px;background:#0b0e0b;}
#peekOv .bd{padding:14px;font-size:12px;line-height:1.7;color:#8a978a;}
#peekOv .ft{padding:10px 14px;border-top:1px solid #2a342a;display:flex;gap:6px;justify-content:flex-end;}
#peekOv .b{font-size:12px;border-radius:2px;padding:4px 10px;cursor:pointer;border:1px solid #2a342a;background:#0f120f;color:#c6d2c6;}
#peekOv .b:hover{border-color:#7ee787;color:#7ee787;}
#peekOv .b.danger{color:#ff7b72;border-color:#ff7b72;}
#peekOv .b.danger:hover{background:#ff7b72;color:#0a0c0a;}
#peekToast{position:fixed;left:50%;bottom:64px;transform:translateX(-50%);background:#0f120f;border:1px solid #2a342a;color:#c6d2c6;font-size:11px;padding:6px 12px;border-radius:2px;z-index:2147483647;opacity:0;transition:opacity .25s;pointer-events:none;font-family:"SF Mono",Menlo,Consolas,"Courier New",monospace;}
#peekToast.show{opacity:1;}
</style>
__PEEK_SINGLE_BODY__<div id="peekBar">
  <span class="pk" id="peekTtl" data-ttl-left="__TTL_LEFT__" title="剩余时间 · 点击关闭服务（确认后链接立即失效）">__TTL__</span>
</div>
<div id="peekOv">
  <div class="box">
    <div class="hd"><span>关闭预览服务？</span><span class="b" id="peekOvX">关闭 ×</span></div>
    <div class="bd">关闭后本链接立即失效，预览服务停止；文件本身不受影响，需要时可重新预览。</div>
    <div class="ft"><span class="b" id="peekOvNo">取消</span><span class="b danger" id="peekOvYes">确认关闭</span></div>
  </div>
</div>
<div id="peekToast"></div>
<script>
(function(){
  var TOKEN='__TOKEN__';
  var ttl=document.getElementById('peekTtl'),ov=document.getElementById('peekOv'),toast=document.getElementById('peekToast');
  /* 单文件预览（HTML/SVG/媒体）也是"预览形态"：页面根滚动条套用同一套样式，
     同样是同源注入、同样尊重页面自带的滚动条规则（见 _sbFit）。*/
  var SB_CSS="__SB_CSS__";
__SB_JS__
  _sbInject(document);
  var toastT=null;
  function flash(m){toast.textContent=m;toast.classList.add('show');clearTimeout(toastT);toastT=setTimeout(function(){toast.classList.remove('show');},2600);}
  function openOv(){ov.classList.add('open');}
  function closeOv(){ov.classList.remove('open');}
  ttl.onclick=openOv;
  document.getElementById('peekOvX').onclick=closeOv;
  document.getElementById('peekOvNo').onclick=closeOv;
  ov.addEventListener('click',function(e){if(e.target===ov)closeOv();});
  document.getElementById('peekOvYes').onclick=function(){
    fetch('/'+TOKEN+'/close',{method:'POST'})
      .then(function(r){return r.json();})
      .then(function(j){closeOv();flash(j&&j.success?'预览服务已关闭，链接失效':'关闭失败，请重试');})
      .catch(function(){closeOv();flash('已关闭或无法连接（服务已停止）');});
  };
  /* TTL 实时倒计时：初值由服务端按 expires 注入（免客户端时钟偏差，同模板页）；
     ttl=0 → -1，展示静态"不自动关闭"（胶囊仍可点击关闭）。*/
  var left=parseInt(ttl.getAttribute('data-ttl-left')||'-1',10);
  if(left<0)return;
  function fmt(s){var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),c=s%60;
    return (h?h+':'+(m<10?'0':'')+m:String(m))+':'+(c<10?'0':'')+c;}
  var timer=setInterval(function(){
    if(left<=0){ttl.textContent='已过期';ttl.classList.add('ending');clearInterval(timer);return;}
    ttl.textContent=fmt(left);
    ttl.classList.toggle('ending',left<=60);
    left--;
  },1000);
})();
</script>
""".replace("__SB_CSS__", _SB_INJECT_CSS).replace("__SB_JS__", _SB_INJECT_JS)

# === peekserver module: core.py ===
# core.py — 跨域共享的低层助手
# 只放**不依赖任何业务域**的东西：常量/类型集、根与路径判定、临时文件、磁盘余量、
# 错误基类、预览状态文件、网络/主机探测。业务域（auth/fs/shares/...）应依赖本模块，
# 反方向禁止；合并顺序见 build.sh 的 ORDER（config → core → ... → server）。

import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

try:
    from .config import _ds_config_dir, _pid_alive
except ImportError:
    pass  # 合并模式：config.py 先拼接，名字已在全局空间


# ---- 内容/类型常量 ----

# 内容类型表（按扩展名；HTML/SVG/图片由浏览器原生渲染；归档等仅供下载）
_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".markdown": "text/plain; charset=utf-8",
    ".json": "application/json",
    ".pdf": "application/pdf",
    #  归档/压缩（网格画廊不渲染、列表显示并可下载；下载走 Content-Disposition）
    ".gz": "application/gzip",
    ".tgz": "application/gzip",
    ".tar": "application/x-tar",
    ".zip": "application/zip",
    ".7z": "application/x-7z-compressed",
    ".xz": "application/x-xz",
    ".bz2": "application/x-bzip2",
    ".zst": "application/zstd",
    ".rar": "application/vnd.rar",
    #  媒体（宽集）：登记 MIME 让浏览器有机会内联播放；**不做转码**，能否解码取决于
    # 客户端（实测本机 Chrome：H.264/VP9/mp3/aac/wav/ogg/flac/opus 可播，H.265 与 .mov 不可）。
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".3gp": "video/3gpp",
    ".ts": "video/mp2t",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".wma": "audio/x-ms-wma",
    ".aiff": "audio/aiff",
}
# 画廊模式里用 <img> 缩略图直显的扩展名
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
#  媒体分桶：灯箱对这两种桶分别用 <video>/<audio>（都不是"能播"的承诺，见 _CONTENT_TYPES 注释）
_VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".ogv", ".mov", ".mkv", ".avi", ".3gp", ".ts"}
_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac", ".wma", ".aiff"}
#  磁盘镜像：下载专用、不预览；`.img` 是磁盘镜像，不并进图片桶。
_DISK_EXTS = {".iso", ".img", ".dmg", ".vhd", ".vhdx", ".qcow2", ".vmdk"}
# 行内文本预览（灯箱 <pre> textContent，零 XSS 面）的扩展名白名单（扩容）；
# html/svg/img 另有分桶，不在本集合
_TEXT_EXTS = frozenset({
    ".md", ".markdown", ".txt", ".json", ".css", ".js", ".log", ".csv", ".yaml", ".yml",
    # 代码/脚本
    ".py", ".pyw", ".sh", ".bash", ".zsh", ".fish", ".sql", ".go", ".rs",
    ".c", ".h", ".cpp", ".hpp", ".java", ".kt", ".rb", ".php", ".pl", ".lua",
    ".ts", ".tsx", ".jsx", ".vue", ".swift", ".r",
    # 配置/数据/文档
    ".toml", ".ini", ".cfg", ".conf", ".properties", ".env", ".xml",
    ".diff", ".patch", ".rst", ".tex", ".srt", ".list",
})
#  批量下载的压缩口径：**只有文本类值得 deflate**，已压缩/二进制一律 store。
# 用 `_TEXT_EXTS` 再加 html/htm/svg——它们在预览里另立分桶（走 raw/ 渲染），但同样是文本、
# 压缩收益大。无扩展名文件在 `_zip_compress_type` 里按内容嗅探兜底（同  口径）。
_ZIP_TEXT_EXTS = _TEXT_EXTS | {".html", ".htm", ".svg"}
# 可编辑面 = 文本预览白名单 + 服务模式的 HTML/SVG **源码**（编辑 ≠ 渲染：
# 它们仍走 dl/ 强制下载，绝不 iframe）。上限与灯箱行内预览阈值一致，避免两套阈值漂移。
_EDIT_EXTS = _TEXT_EXTS | {".html", ".htm", ".svg"}
_EDIT_MAX_BYTES = 2 * 1024 * 1024
# JSON 请求体：content 本身可达 2 MiB，另留 64 KiB 给字段/转义包壳。
_WRITE_BODY_MAX = _EDIT_MAX_BYTES + 64 * 1024


# ---- 保留目录/临时名常量 ----

# 服务端保留命名空间：文件管理器与分享/托管/zip 都不把它当普通数据暴露；
# htmldata/data 已退役，这里只保留 `.peek` 安全守卫。
_PV_DATA_DIRNAME = ".peek"
_TRASH_DIR = ".trash"
# 内部临时名（上传/复制/目录移动/编辑）；服务启动时只清理**带标记**的遗留。
_TEMP_PREFIXES = (".peek-upload-", ".peek-copy-", ".peek-move-", ".peek-write-")
_TEMP_MARK_SUFFIX = ".owner"
_TEMP_MAGIC = "peek-temp"
# 本次进程的 run id：临时名与标记都带它；启动时只清非当前 run 的标记条目。
_TEMP_RUN_ID = secrets.token_hex(8)


# ---- 共享锁与磁盘余量 ----

_UPLOAD_FREE_MARGIN = 16 * 1024 * 1024
# 索引取号/目录 id 的共享 state 写锁（并发 /ls、上传、刷新）
_STATE_LOCK = threading.RLock()


# ---- 根/路径判定 ----

def _within_roots(path, roots_real):
    """`path`（应为 realpath）是否落在某个服务根之内。"""
    for r in roots_real or []:
        if path == r or path.startswith(r + os.sep):
            return True
    return False
def _is_protected(st, path):
    """路径是否落在服务自身数据/配置/插件目录内。

    允许根可以包含这些目录（尊重操作者的显式 `--allow`），但文件管理器永远不发布、
    不提供写操作——避免把会话库/分享 token/配置当用户文件读取或覆盖。
    """
    if not path:
        return False
    protected_paths = (st or {}).get("protected_paths") or []
    if not protected_paths:
        return False
    try:
        real = os.path.realpath(path)
    except OSError:
        real = str(path)
    for protected in protected_paths:
        if real == protected or real.startswith(protected + os.sep):
            return True
    return False
def _cached_target_ok(st, target):
    """缓存路径（files/dir_paths）在服务前复查，拒绝被换成根外软链。"""
    try:
        if os.path.islink(target):
            return False
        real = os.path.realpath(target)
    except OSError:
        return False
    roots = st.get("roots_real") or []
    if roots and not _within_roots(real, roots):
        return False
    return os.path.isfile(real)
def _root_alias(roots_real, root):
    """服务根的 URL 别名（`r1`/`r2`…）；无归属根返回空串。"""
    if not root:
        return ""
    try:
        return "r%d" % (list(roots_real or []).index(root) + 1)
    except ValueError:
        return ""


# ---- 错误基类 ----

class _FsError(Exception):
    """文件操作失败：带 HTTP 状态码与可直接展示的中文消息。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
class _FsCanceled(_FsError):
    """复制被取消（客户端断开或 job cancel）。单独成类以便逐项循环不吞掉它。"""

    def __init__(self, message="已取消"):
        _FsError.__init__(self, 499, message)


# ---- 磁盘余量 ----

def _upload_free_bytes(path):
    """目标目录所在文件系统的可用字节数；拿不到返回 None（不阻塞上传）。"""
    try:
        st = os.statvfs(path)
    except (OSError, AttributeError):
        return None
    return st.f_bavail * st.f_frsize


# ---- 删树 ----

def _trash_remove_tree(path):
    for entry in os.scandir(path):
        if entry.is_symlink() or entry.is_file(follow_symlinks=False):
            os.unlink(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            _trash_remove_tree(entry.path)
        else:
            os.unlink(entry.path)
    os.rmdir(path)


# ---- 临时文件/启动清理 ----

def _temp_marker_path(path):
    return str(path) + _TEMP_MARK_SUFFIX
def _temp_mark(path, kind):
    """在临时体旁写旁车标记（magic + run id + pid + ts）；先标记后创建临时体。"""
    marker = _temp_marker_path(path)
    payload = json.dumps({"magic": _TEMP_MAGIC, "run": _TEMP_RUN_ID,
                          "pid": os.getpid(), "kind": kind, "ts": time.time()})
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
    except BaseException:
        try:
            os.unlink(marker)
        except OSError:
            pass
        raise
def _temp_unmark(path):
    try:
        os.unlink(_temp_marker_path(path))
    except OSError:
        pass
def _temp_file(dest_dir, kind):
    """创建同目录临时文件（不覆盖、0600），返回 `(fd, path)`。"""
    name = ".peek-%s-%s-%s" % (kind, _TEMP_RUN_ID, secrets.token_hex(4))
    path = os.path.join(dest_dir, name)
    _temp_mark(path, kind)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except BaseException:
        _temp_unmark(path)
        raise
    return fd, path
def _temp_dir(dest_dir, kind):
    """创建同目录临时目录（0700），返回 path。"""
    name = ".peek-%s-%s-%s" % (kind, _TEMP_RUN_ID, secrets.token_hex(4))
    path = os.path.join(dest_dir, name)
    _temp_mark(path, kind)
    try:
        os.mkdir(path, 0o700)
    except BaseException:
        _temp_unmark(path)
        raise
    return path
def _temp_marker_info(path):
    try:
        with open(_temp_marker_path(path), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("magic") != _TEMP_MAGIC:
        return None
    return data
def _temp_discard_old(path):
    """只删“标记有效 + run 非当前”的条目；无标记/当前 run 一律保留。"""
    info = _temp_marker_info(path)
    if not info or info.get("run") == _TEMP_RUN_ID:
        return False
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            _trash_remove_tree(path)
        else:
            os.unlink(path)
    except OSError:
        return False
    _temp_unmark(path)
    return True
def _cleanup_stale_temps(roots):
    """服务启动时清理各根**顶层**带标记的 `.peek-*` 遗留，返回清理数。

    只删有旁车标记且 run id 非当前的条目；用户自建同名文件（无标记）一律保留，
    对应 “启动清理可能误删用户同名文件”。
    """
    removed = 0
    for root in roots:
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for entry in entries:
            if entry.name.endswith(_TEMP_MARK_SUFFIX):
                base = entry.path[:-len(_TEMP_MARK_SUFFIX)]
                info = _temp_marker_info(base)
                if (info and info.get("run") != _TEMP_RUN_ID
                        and not os.path.lexists(base)):
                    try:
                        os.unlink(entry.path)
                        removed += 1
                    except OSError:
                        pass
                continue
            if not entry.name.startswith(_TEMP_PREFIXES):
                continue
            if _temp_discard_old(entry.path):
                removed += 1
    return removed
def _cleanup_stale_temps_deep(roots, max_entries=50000, max_seconds=10.0):
    """有界递归清理子目录里的带标记遗留；返回 `(removed, capped)`。

    只删带标记且 run id 非当前的条目，用户文件不受影响；达到条目/时间上限即停，
    避免在大根上长时间扫盘。
    """
    deadline = time.monotonic() + max_seconds
    seen = 0
    removed = 0
    for root in roots:
        try:
            walker = os.walk(root, topdown=True, followlinks=False)
            for dirpath, dirnames, filenames in walker:
                if time.monotonic() > deadline or seen > max_entries:
                    return removed, True
                seen += 1
                dirnames[:] = [
                    name for name in dirnames
                    if name not in (_TRASH_DIR, _PV_DATA_DIRNAME, ".git")
                    and not os.path.islink(os.path.join(dirpath, name))]
                for name in list(dirnames) + list(filenames):
                    if name.endswith(_TEMP_MARK_SUFFIX):
                        base = os.path.join(dirpath, name[:-len(_TEMP_MARK_SUFFIX)])
                        info = _temp_marker_info(base)
                        if (info and info.get("run") != _TEMP_RUN_ID
                                and not os.path.lexists(base)):
                            try:
                                os.unlink(os.path.join(dirpath, name))
                                removed += 1
                            except OSError:
                                pass
                        continue
                    if not name.startswith(_TEMP_PREFIXES):
                        continue
                    if _temp_discard_old(os.path.join(dirpath, name)):
                        removed += 1
        except OSError:
            continue
    return removed, False
def _cleanup_stale_temps_bg(roots):
    try:
        removed, capped = _cleanup_stale_temps_deep(roots)
    except Exception:
        return
    if removed:
        print("[run] 深度清理遗留临时文件 %d 个" % removed, file=sys.stderr, flush=True)
    if capped:
        print("[run] 临时文件深度清理达到上限，剩余留待下次启动",
              file=sys.stderr, flush=True)


# ---- 预览状态文件 ----

def _state_path():
    d = _ds_config_dir()
    try:
        os.makedirs(d, exist_ok=True)
        if os.path.basename(d) == ".ds":
            os.chmod(d, 0o700)
    except OSError:
        pass
    return os.path.join(d, ".preview.json")
def _read_state_at(path):
    try:
        with open(path) as f:
            data = json.loads(f.read())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
def _write_state_at(path, payload):
    dirname = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".ds-preview-", dir=dirname)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(payload, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
def _clear_state_at(path):
    try:
        os.unlink(path)
    except OSError:
        pass
def _read_state():
    return _read_state_at(_state_path())
def _write_state(payload):
    _write_state_at(_state_path(), payload)
def _clear_state():
    _clear_state_at(_state_path())
def _ensure_dir_700(d):
    """确保目录存在；**仅当它是本次新建的**才设 700（数据目录含会话/审计，不给他人读）。"""
    try:
        existed = os.path.isdir(d)
        os.makedirs(d, exist_ok=True)
        if not existed:
            os.chmod(d, 0o700)
    except OSError:
        pass


# ---- 网络/主机探测 ----

def _usable_lan_ip(ip):
    """该地址是否适合对局域网公布：排除回环/链路本地/未指定/组播/非法。"""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version != 4:
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)
def _run_quiet(cmd):
    """跑一个只读探测命令并返回 stdout：**任何失败都返回空串**、永不抛。

    局域网探测是"尽力而为"的辅助信息，绝不能因为探测工具缺失/超时而影响 `serve`
    本身（缺 ifconfig/ip 的机器多了去了）。
    """
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return proc.stdout or ""
def _iface_ips():
    """枚举本机 IPv4：`ip -j addr` → `ifconfig -a` → []。

    **为什么不是单一工具**：`ifconfig` 在新发行版常已不装（本机就没有），`ip` 在 macOS
    没有——两者各覆盖一半平台。零第三方依赖故不引 psutil。顺序：Linux 先 `ip`，
    老系统/macOS 靠 `ifconfig`。
    """
    out = _run_quiet(["ip", "-j", "addr", "show"])
    if out:
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if isinstance(data, list):
            ips = []
            for it in data:
                if not isinstance(it, dict):
                    continue
                for ai in it.get("addr_info") or []:
                    if isinstance(ai, dict) and ai.get("family") == "inet":
                        loc = ai.get("local")
                        if loc:
                            ips.append(loc)
            if ips:
                return ips
    # `ifconfig -a`：macOS/BSD 与老 Linux。顶格行起新接口段，取其中的 inet 地址。
    ips, cur = [], []
    for line in _run_quiet(["ifconfig", "-a"]).splitlines():
        if line[:1].strip():
            ips.extend(cur)
            cur = []
        m = re.search(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
        if m:
            cur.append(m.group(1))
    ips.extend(cur)
    return ips
def _container_net(ip):
    """该地址是否落在常见**容器/本机虚拟网段**。

    容器网桥与虚拟网络几乎总是用 RFC1918 里的固定网段，而它们**对宿主机外不可达**。
    枚举多网卡时必须把它们排在真实局域网地址之后，否则会用 `172.17.0.1`（docker0）
    当"局域网 IP"打印出去——实测踩过。清单刻意保守：只排除几乎不与真实 LAN 冲突的段。
    """
    try:
        ipi = ipaddress.ip_address(ip)
    except ValueError:
        return True                      # 不可解析：当作最差
    for cidr in ("172.17.0.0/16", "172.18.0.0/16", "172.19.0.0/16", "172.20.0.0/16",
                 "100.64.0.0/10"):       # 100.64/10 = CGNAT（overlay 网络常用）
        if ipi in ipaddress.ip_network(cidr):
            return True
    return False
def _detect_lan_ip():
    """探测本机局域网 IPv4（ 补兜底）：探不到返回 None。

    绑 0.0.0.0 时 URL 要展示一个**他机可达**的地址——127.0.0.1 只对本机浏览器/`ssh -L`
    有意义。两段兜底（**stdlib、零依赖、永不抛异常**）：
    ① **UDP connect 取源地址**（不发包）：有默认路由时最准，也是原有实现；
    ② **枚举网卡**（`_iface_ips()`）：①依赖"能连到 8.8.8.8"，**没有默认路由/外网被墙时必然
       失败**——而这正是  修的缺陷：修前返回 None → 打印的 URL 回退成 127.0.0.1 →
       **他机连不上却看着像可用**。纯内网/隔离网里 `--host 0.0.0.0` 的价值本就在这里。
    仍无 → None（调用方回退 127.0.0.1，并在 `serve` 返回里**明确警告**）。

    候选排序（`_container_net`）：**私有且非容器网段** > 其他私网/VPN > 公网。
    容器/VPN 常同时有 `172.17.x`(docker0) 与真实局域网地址，后者才是他机能打开的。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if _usable_lan_ip(ip):
            return ip
    except OSError:
        pass
    cands = [ip for ip in _iface_ips() if _usable_lan_ip(ip)]
    if not cands:
        return None
    # 偏好：真实局域网（私有且非容器网段）→ 其他私网/VPN → 公网
    cands.sort(key=lambda ip: (not (ipaddress.ip_address(ip).is_private
                                    and not _container_net(ip)),
                               _container_net(ip)))
    return cands[0]
def _display_host(bind_host):
    """URL 显示地址：绑 0.0.0.0/:: 时展示探测到的局域网 IPv4，
    探测失败回退 127.0.0.1；其余按绑定地址原样显示。"""
    if bind_host in ("0.0.0.0", "::", ""):
        return _detect_lan_ip() or "127.0.0.1"
    return bind_host
def _expand_paths(paths, recursive):
    """展开文件/目录入参：目录默认一层、recursive 递归。
    返回**全部**展开文件（不做类型过滤——requested 计数=用户请求面，类型过滤在
    serve_preview_files 决定 served）。"""
    out = []
    for p in paths or []:
        ap = os.path.abspath(os.path.expanduser(str(p)))
        if os.path.isfile(ap):
            out.append(ap)
        elif os.path.isdir(ap):
            if recursive:
                for root, dirs, files in os.walk(ap):
                    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                    for f in sorted(files):
                        if f.startswith("."):
                            continue
                        full = os.path.join(root, f)
                        # #preview: 只收真实常规文件——os.walk 会把损坏软链/FIFO/
                        # socket 等非常规项也算进 files，daemon 端 os.path.isfile 会
                        # 报"文件不存在"并取消整棵树预览（rootfs 内链接常指向 rootfs
                        # 绝对路径，宿主视角即 broken link）。此处与下方非递归分支的
                        # isfile 过滤保持一致，跳过不可服务项。
                        if os.path.isfile(full):
                            out.append(full)
            else:
                for f in sorted(os.listdir(ap)):
                    if f.startswith("."):
                        continue
                    full = os.path.join(ap, f)
                    if os.path.isfile(full):
                        out.append(full)
        else:
            raise ValueError(f"路径不存在: {p}")
    return out
def _wait_pid_dead(pid, timeout=2.0):
    """等 pid 退出（替换语义：旧 daemon 的 SIGTERM 清理必须先于新服务就绪，
    否则旧进程的清理会清掉共享状态文件——真机竞态）。

    旧 daemon 已被 reaper 线程回收时 `_pid_alive` 立即返回 False（kill(0) 对
    未回收的僵尸恒成功—— 后由 reaper 抢先 waitpid，此处不再白等）。"""
    if not pid:
        return
    deadline = time.monotonic() + timeout
    while _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)


# ---- 归属根 ----

def _upload_root_of(path, roots_real):
    """`path`（realpath）归属的允许根：取最长匹配（与 `_raw_parts` 同口径）。"""
    best = None
    for root in roots_real or []:
        if path == root or path.startswith(root + os.sep):
            if best is None or len(root) > len(best):
                best = root
    return best


# ---- 展示/类型分桶（preview/shares/hosting 共用） ----

def _sniff_text(path):
    """无扩展名文件的内容嗅探：头部 8KB 无 NUL 字节即按文本处理
    （git 同款启发式；Makefile/LICENSE 等无扩展名文本可预览，二进制归 other）。"""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError:
        return False
    return b"\x00" not in head


def _raw_parts(roots_real, abspath):
    """文件在 `raw/` 命名空间里的键部件 `(root, relpath, alias)`。

    取**最长匹配**的服务根（多根嵌套时以最具体者为归属），relpath 用 `/` 连接——
    它是 URL 片段，也是"页内相对引用可解析"的根据。profile 别名按根顺序取 `r1`/`r2`…
    （多根时同名文件因此不互相遮蔽）。找不到归属根时退回 `(None, basename, "")`：
    非目录入参（如 `serve page.html`）只能按名字服务。

    **为什么必须是层级而不是 basename**：扁平 basename 会让
    不同目录的同名文件互相遮蔽（点 B 的预览显示 A 的内容），且子目录页面的
    `src="pic.png"` 会解析到**根目录**的同名文件。层级化后 URL 与磁盘同构，相对引用
    自然闭环；根直属文件的 relpath 仍是单段（只是前面多一个根别名），故"相对引用"
    这条语义不变。
    """
    best = None
    for r in roots_real or []:
        if abspath == r or abspath.startswith(r + os.sep):
            if best is None or len(r) > len(best):
                best = r
    if best:
        rel = os.path.relpath(abspath, best)
        return best, "/".join(rel.split(os.sep)), _root_alias(roots_real, best)
    return None, os.path.basename(abspath), ""


def _display_path(st, path):
    """把宿主绝对路径换成“根名/相对路径”的展示形态。"""
    names = st.get("root_names") or {}
    for root, name in names.items():
        if path == root:
            return name
        if path.startswith(root + "/"):
            return name + path[len(root):]
    return path


def _index_type(ext, path=None):
    """文件在预览页中的类型分桶：img 走灯箱图 / txt 行内 <pre> / html 直接打开 / other 下载。

：txt 桶扩容（_TEXT_EXTS）；无扩展名文件按内容嗅探兜底——仅 `ext==""`
    时查 path（已知扩展名不嗅探，收敛全量刷新的重复 IO），判定失败/读不了
    一律归 other（下载可见，行为同旧版）。
    """
    if ext in _IMAGE_EXTS or ext == ".svg":
        return "img"
    if ext in (".html", ".htm"):
        return "html"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _DISK_EXTS:
        return "disk"
    if ext in _TEXT_EXTS:
        return "txt"
    if not ext and path is not None and _sniff_text(path):
        return "txt"
    return "other"


# ---- 服务 cookie 名（service 路由共用； 从 service_routes 上移） ----

_SERVICE_SESSION_COOKIE = "peekserver_session"


_SERVICE_LOGIN_CSRF_COOKIE = "peekserver_login_csrf"


# 登录失败提示走一次性 flash cookie（PRG）——POST 写、GET 读完立即清，
# 刷新（普通 GET）不会重发失败的 POST，也就不会残留错误提示。
_SERVICE_LOGIN_FLASH_COOKIE = "peekserver_login_flash"

# === peekserver module: auth.py ===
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
    """
    now = time.time()
    conn = _auth_connect(data_dir)
    try:
        row = conn.execute("SELECT failures, locked_until FROM auth_state WHERE username=?",
                           (username,)).fetchone()
        failures = int(row["failures"]) if row else 0
        until = float(row["locked_until"]) if row else 0.0
        failures += 1
        lock = 0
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
    value = value or "/"
    if not value.startswith("/") or value.startswith("//") or "\\" in value or "\n" in value:
        return "/"
    return value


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

# === peekserver module: trash.py ===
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

# === peekserver module: upload.py ===
# upload.py — 流式 multipart 上传 / 原子落盘 / 同名 409 / 文件夹预检
# 只负责请求体解析与目标目录/落盘；HTTP 路由、同名冲突交互和页面在 routes_files.py /
# templates/shell.html。
# 依赖 core（临时文件/根判定/磁盘余量）、trash（覆盖前旧文件进回收站）与 auth（审计）。

try:
    from .auth import _auth_audit
    from .core import (
        _PV_DATA_DIRNAME,
        _TRASH_DIR,
        _UPLOAD_FREE_MARGIN,
        _is_protected,
        _temp_file,
        _temp_unmark,
        _upload_free_bytes,
        _upload_root_of,
        _within_roots,
    )
    from .trash import _trash_count_adjust, _trash_manifest_write
except ImportError:
    pass  # 合并模式：auth/core/trash 先拼接，名字已在全局空间

import os
import re
import secrets
import shutil
import threading
import time
from urllib.parse import unquote as _unquote


def _upload_rel_parts(raw):
    """目录上传的相对路径段；绝对/`..`/隐藏/控制符一律 400。"""
    raw = str(raw or "").strip()
    if not raw:
        return None
    raw = raw.replace("\\", "/").strip()
    if raw.startswith("/") or "\x00" in raw:
        raise _UploadError(400, "路径不合法")
    raw = raw.rstrip("/")
    if not raw:
        raise _UploadError(400, "路径不合法")
    if len(raw.encode("utf-8")) > _SERVE_UPLOAD_MAX_PATH:
        raise _UploadError(400, "路径过长")
    parts = raw.split("/")
    if len(parts) > _SERVE_UPLOAD_MAX_DEPTH:
        raise _UploadError(400, "目录层级过深")
    for part in parts:
        if part in ("", ".", ".."):
            raise _UploadError(400, "路径不合法")
        if part.startswith("."):
            raise _UploadError(400, "不接收隐藏文件/目录")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in part):
            raise _UploadError(400, "路径不合法")
        if len(part.encode("utf-8")) > _UPLOAD_NAME_MAX:
            raise _UploadError(400, "文件名过长")
    return parts


_UPLOAD_DEFAULT_MAX = 10 * 1024 ** 3  # 10 GiB；JSON 配置 upload.max_bytes 可调
_UPLOAD_CHUNK = 64 * 1024
# 冲突策略（默认 reject，保持“同名不覆盖”的安全默认）
_UPLOAD_STRATEGIES = frozenset({"reject", "rename", "overwrite", "skip"})
_UPLOAD_HEADER_MAX = 16 * 1024
_UPLOAD_NAME_MAX = 255
# 临时收发箱（serve --upload）
_SERVE_UPLOAD_MAX_FILES = 1000
_SERVE_UPLOAD_MAX_DEPTH = 32
_SERVE_UPLOAD_MAX_PATH = 1024
_SERVE_UPLOAD_RESERVE = 16 * 1024 * 1024
# run 文件夹拖放（保留结构 + 空目录）的批量上限
_FOLDER_UPLOAD_MAX_FILES = 5000
_FOLDER_UPLOAD_MAX_DIRS = 2000
_FOLDER_UPLOAD_JSON_MAX = 4 * 1024 * 1024
_UPLOAD_LOCK = threading.Lock()


class _UploadError(Exception):
    """上传失败：带 HTTP 状态码与可直接展示给用户的中文消息。

    `code` 供前端区分冲突类型：`exists` = 同名可让用户选择
    rename/overwrite/skip；`not_file` = 同名但不是普通文件，不能覆盖。
    """

    def __init__(self, status, message, code=None):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
        self.code = code


def _upload_boundary(content_type):
    """从 Content-Type 取 multipart boundary；非 multipart / 缺失返回 None。"""
    raw = (content_type or "").strip()
    if not raw.lower().startswith("multipart/form-data"):
        return None
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', raw, re.I)
    if not m:
        return None
    value = (m.group(1) or m.group(2) or "").strip()
    if not value or len(value) > 200:
        return None
    try:
        return value.encode("ascii")
    except UnicodeEncodeError:
        return None


def _upload_read_headers(rfile):
    """读第一个部件的头部块（含首行 boundary）。

    用 `readline` 而不是 `read(4096)`：HTTP 的 rfile 是 BufferedReader，`read(n)` 会
    等满 n 字节或 EOF——小文件上传时会把整个请求卡死（实测 200 字节 body 等到超时）。
    """
    lines, total = [], 0
    while True:
        line = rfile.readline(_UPLOAD_HEADER_MAX)
        if not line:
            raise _UploadError(400, "上传数据不完整")
        total += len(line)
        if total > _UPLOAD_HEADER_MAX:
            raise _UploadError(400, "上传请求头过大")
        if line in (b"\r\n", b"\n"):
            break
        lines.append(line.rstrip(b"\r\n"))
    if not lines:
        raise _UploadError(400, "multipart 缺少起始边界")
    headers = {}
    for line in lines[1:]:
        if b":" not in line:
            continue
        key, _, value = line.partition(b":")
        headers[key.strip().lower().decode("latin-1")] = value.strip().decode("latin-1")
    return lines[0], headers


def _upload_text(value):
    """头部里的文件名：浏览器把 UTF-8 字节塞进 latin-1 字段，按 UTF-8 还原。"""
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def _upload_quoted(value):
    return re.sub(r"\\(.)", r"\1", value)


def _upload_sanitize_name(raw):
    """文件名只保留**单段**：去路径分隔与控制字符，拒绝隐藏名/空名/超长。"""
    name = str(raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127).strip()
    if name in ("", ".", ".."):
        raise _UploadError(400, "文件名不合法")
    if name.startswith("."):
        raise _UploadError(400, "不允许上传隐藏文件（以 . 开头）")
    if len(name.encode("utf-8")) > _UPLOAD_NAME_MAX:
        raise _UploadError(400, "文件名过长")
    return name


def _upload_part_name(headers):
    """从 Content-Disposition 取文件名（优先 RFC 5987 `filename*`）。"""
    cd = headers.get("content-disposition", "")
    if "form-data" not in cd.lower():
        raise _UploadError(400, "上传字段格式错误")
    m = re.search(r"filename\*\s*=\s*([^;]+)", cd, re.I)
    if m:
        parts = m.group(1).strip().strip('"').split("'", 2)
        if len(parts) != 3:
            raise _UploadError(400, "文件名编码不合法")
        charset = parts[0] or "utf-8"
        try:
            name = _unquote(parts[2], encoding=charset, errors="strict")
        except (LookupError, UnicodeDecodeError):
            raise _UploadError(400, "文件名编码不合法")
        return _upload_sanitize_name(name)
    m = re.search(r'filename\s*=\s*"((?:\\.|[^"])*)"', cd, re.I)
    if m:
        return _upload_sanitize_name(_upload_text(_upload_quoted(m.group(1))))
    m = re.search(r"filename\s*=\s*([^;]+)", cd, re.I)
    if m:
        return _upload_sanitize_name(_upload_text(m.group(1).strip()))
    raise _UploadError(400, "缺少文件名")


class _ContentLengthReader:
    """把请求体读取限制在声明的 Content-Length 内。

    `_upload_receive` 读到 multipart boundary 为止；若不套这层，客户端声明
    `Content-Length: 1` 却继续灌数 GiB，会绕过磁盘余量预检。超过声明长度后
    返回空，让解析器按“请求体不完整”拒绝；合法请求一个字节都不会少。
    """

    def __init__(self, raw, length):
        self.raw = raw
        self.remaining = max(0, int(length))

    def _limit(self, size):
        if size is None or size < 0:
            return self.remaining
        return min(int(size), self.remaining)

    def read(self, size=-1):
        n = self._limit(size)
        if n <= 0:
            return b""
        data = self.raw.read(n)
        self.remaining -= len(data)
        return data

    def read1(self, size=-1):
        n = self._limit(size)
        if n <= 0:
            return b""
        reader = getattr(self.raw, "read1", None)
        data = reader(n) if reader else self.raw.read(n)
        self.remaining -= len(data)
        return data

    def readline(self, limit=-1):
        n = self._limit(limit)
        if n <= 0:
            return b""
        data = self.raw.readline(n)
        self.remaining -= len(data)
        return data


def _upload_receive(rfile, boundary, dest_dir, max_bytes, deadline=None, limiter=None):
    """把 multipart 的**单个文件部件**流式写进 dest_dir 的临时文件。

    返回 `(tmp_path, filename, size)`；失败抛 `_UploadError` 且不残留临时文件。
    只接受一个文件部件：多文件由客户端拆成多次请求（顺序上传，`i/n`）。
    """
    tmp = None
    try:
        first, headers = _upload_read_headers(rfile)
        if first.strip() != b"--" + boundary:
            raise _UploadError(400, "multipart 边界不匹配")
        filename = _upload_part_name(headers)
        fd, tmp = _temp_file(dest_dir, "upload")
        os.fchmod(fd, 0o644)
        delim = b"\r\n--" + boundary
        written = 0
        # read1：只返回当前可用字节，不等待凑满缓冲区（同 head 的坑）。
        read_chunk = getattr(rfile, "read1", None) or rfile.read
        buf = b""
        with os.fdopen(fd, "wb") as out:
            while True:
                if deadline is not None and time.monotonic() > deadline:
                    raise _UploadError(408, "上传超时")
                idx = buf.find(delim)
                if idx >= 0:
                    if written + idx > max_bytes:
                        raise _UploadError(413, "文件超过上传上限")
                    out.write(buf[:idx])
                    written += idx
                    buf = buf[idx + len(delim):]
                    break
                safe = len(buf) - (len(delim) - 1)
                if safe > 0:
                    if written + safe > max_bytes:
                        raise _UploadError(413, "文件超过上传上限")
                    out.write(buf[:safe])
                    written += safe
                    buf = buf[safe:]
                chunk = read_chunk(_UPLOAD_CHUNK)
                if not chunk:
                    raise _UploadError(400, "上传中断（数据不完整）")
                if limiter is not None:
                    limiter.consume(len(chunk))
                buf += chunk
            while len(buf) < 2:
                more = read_chunk(2 - len(buf))
                if not more:
                    raise _UploadError(400, "上传中断（缺少结束边界）")
                buf += more
            if buf[:2] == b"--":
                pass
            elif buf[:2] == b"\r\n":
                raise _UploadError(400, "一次只能上传一个文件")
            else:
                raise _UploadError(400, "multipart 边界格式错误")
            out.flush()
            os.fsync(out.fileno())
        return tmp, filename, written
    except BaseException:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            _temp_unmark(tmp)
        raise


def _upload_publish(tmp, final):
    """把临时文件原子挂到最终名；已存在 → 409（不覆盖、不自动改名）。"""
    try:
        os.link(tmp, final)
    except FileExistsError:
        raise _UploadError(409, "同名文件已存在", code="exists")
    except OSError:
        # 网络盘/不支持硬链接：O_EXCL 占位 + rename（单人自托管，竞态窗口可接受）。
        try:
            fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise _UploadError(409, "同名文件已存在", code="exists")
        os.close(fd)
        try:
            os.replace(tmp, final)
        except OSError:
            try:
                os.unlink(final)   # 占位文件不留残余
            except OSError:
                pass
            raise
        return
    try:
        os.unlink(tmp)
    except OSError:
        pass


def _upload_rename_candidate(final, n):
    """`stem (n).ext` 候选；超过文件名上限时收敛 stem。"""
    stem, ext = os.path.splitext(final)
    suffix = " (%d)" % n
    room = _UPLOAD_NAME_MAX - len(ext) - len(suffix)
    if room < 1:
        raise _UploadError(409, "文件名过长，无法自动重命名")
    return os.path.join(os.path.dirname(final),
                        os.path.basename(stem)[:room] + suffix + ext)


def _upload_publish_rename(tmp, final):
    """服务端权威地找 `name (1).ext` 并挂名（不用客户端预检结果）。"""
    for n in range(1, 1000):
        cand = _upload_rename_candidate(final, n)
        try:
            _upload_publish(tmp, cand)
            return cand
        except _UploadError as exc:
            if exc.status != 409:
                raise
    raise _UploadError(409, "同名文件过多，无法自动重命名")


def _trash_existing_for_upload(st, src, data_dir=None):
    """覆盖上传前把旧文件移进该根 `.trash/<批次>/`（同盘 rename，可恢复）。"""
    root = _upload_root_of(src, st.get("roots_real") or [])
    if not root:
        raise _UploadError(404, "路径不在允许根内")
    trash = os.path.join(root, _TRASH_DIR)
    os.makedirs(trash, mode=0o700, exist_ok=True)
    batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                         + "-" + secrets.token_hex(3))
    os.mkdir(batch, 0o700)
    rel = os.path.relpath(src, root)
    dest = os.path.join(batch, rel)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise _UploadError(409, "回收站已有同名条目")
        os.rename(src, dest)                 # 不在不同文件系统间移动（.trash 在根内）
        _trash_manifest_write(batch, [{"rel": rel, "name": os.path.basename(rel),
                                       "dir": False}])
    except BaseException:
        shutil.rmtree(batch, ignore_errors=True)
        raise
    _auth_audit(data_dir, "upload_overwrite_trash", root=root, rel=rel)
    _trash_count_adjust(st, 1)     # 覆盖上传新增一个 trash 条目
    return dest


def _recv_upload_budget(remaining, free, margin=None):
    """匿名 receive 的实际写入上限。

    不能只用声明的 `Content-Length` 做磁盘预检——它可远小于实际 body。这里按
    `min(链接剩余容量, 磁盘可用-留白)` 收紧；`free is None` 时退回剩余容量。
    """
    remaining = max(0, int(remaining or 0))
    if free is None:
        return remaining, False
    margin = _UPLOAD_FREE_MARGIN if margin is None else int(margin)
    room = max(0, int(free) - margin)
    if room < remaining:
        return room, True
    return remaining, False


def _upload_target_dir(st, dir_id):
    """把服务端 dir_id 解析成可写目标目录；只读根/`.peek`/根外一律拒绝。"""
    dirpath = (st.get("dir_paths") or {}).get(dir_id)
    if not dirpath or not os.path.isdir(dirpath):
        raise _UploadError(400, "目标目录无效")
    dirpath = os.path.realpath(dirpath)
    roots_real = st.get("roots_real") or []
    if not _within_roots(dirpath, roots_real):
        raise _UploadError(404, "目标目录不可用")
    root = _upload_root_of(dirpath, roots_real)
    if not root:
        raise _UploadError(404, "目标目录不可用")
    if (st.get("root_read_only") or {}).get(root):
        raise _UploadError(403, "该目录是只读的")
    if _is_protected(st, dirpath):
        raise _UploadError(403, "服务自身目录是保留命名空间，只读")
    if _PV_DATA_DIRNAME in os.path.relpath(dirpath, root).split(os.sep):
        raise _UploadError(403, "工具数据目录是保留命名空间，只读")
    return dirpath, root


def _upload_parent(st, target, parts, create=False):
    """逐段校验/创建父目录；拒绝软链与非目录段，最后 realpath 归属校验。"""
    cur = target
    for seg in parts:
        cur = os.path.join(cur, seg)
        if os.path.islink(cur):
            raise _UploadError(400, "路径含软链")
        if os.path.exists(cur):
            if not os.path.isdir(cur):
                raise _UploadError(400, "路径含非目录")
            continue
        if not create:
            continue
        try:
            os.mkdir(cur, 0o755)
        except FileExistsError:
            if os.path.islink(cur) or not os.path.isdir(cur):
                raise _UploadError(400, "路径含非目录")
        except OSError as exc:
            raise _UploadError(500, "创建目录失败：%s" % exc)
    real = os.path.realpath(cur)
    try:
        inside = os.path.commonpath([target, real]) == target
    except ValueError:
        inside = False
    if not inside:
        raise _UploadError(400, "路径越界")
    if _is_protected(st, real):
        raise _UploadError(403, "服务自身目录是保留命名空间，只读")
    return cur


def _upload_plan(st, data):
    """文件夹拖放预检——不改盘，返回文件冲突/阻挡/总字节。"""
    target, _root = _upload_target_dir(st, data.get("dir"))
    raw_files = data.get("files")
    raw_dirs = data.get("dirs")
    if raw_files is None:
        raw_files = []
    if raw_dirs is None:
        raw_dirs = []
    if not isinstance(raw_files, list) or not isinstance(raw_dirs, list):
        raise _UploadError(400, "files/dirs 必须是数组")
    if len(raw_files) > _FOLDER_UPLOAD_MAX_FILES:
        raise _UploadError(413, "文件数超过上限（%d）" % _FOLDER_UPLOAD_MAX_FILES)
    if len(raw_dirs) > _FOLDER_UPLOAD_MAX_DIRS:
        raise _UploadError(413, "目录数超过上限（%d）" % _FOLDER_UPLOAD_MAX_DIRS)
    total = 0
    conflicts = []
    blocked = []
    seen_files = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise _UploadError(400, "文件项格式错误")
        parts = _upload_rel_parts(item.get("rel"))
        if not parts:
            raise _UploadError(400, "文件路径为空")
        rel = "/".join(parts)
        if rel in seen_files:
            raise _UploadError(400, "重复的文件路径：%s" % rel)
        seen_files.add(rel)
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            raise _UploadError(400, "文件大小无效")
        if size < 0:
            raise _UploadError(400, "文件大小无效")
        total += size
        try:
            parent = _upload_parent(st, target, parts[:-1], create=False)
        except _UploadError as exc:
            blocked.append({"rel": rel, "reason": exc.message})
            continue
        final = os.path.join(parent, parts[-1])
        if os.path.islink(final):
            blocked.append({"rel": rel, "reason": "路径含软链"})
        elif os.path.exists(final):
            if os.path.isdir(final):
                blocked.append({"rel": rel, "reason": "同名目录已存在"})
            elif os.path.isfile(final):
                conflicts.append({"rel": rel, "kind": "file"})
            else:
                blocked.append({"rel": rel, "reason": "同名特殊文件已存在"})
    seen_dirs = set()
    for raw in raw_dirs:
        parts = _upload_rel_parts(raw)
        if not parts:
            raise _UploadError(400, "目录路径为空")
        rel = "/".join(parts)
        if rel in seen_dirs:
            continue
        seen_dirs.add(rel)
        try:
            _upload_parent(st, target, parts, create=False)
        except _UploadError as exc:
            blocked.append({"rel": rel, "reason": exc.message})
    free = _upload_free_bytes(target)
    if free is not None and total > max(0, free - _UPLOAD_FREE_MARGIN):
        raise _UploadError(507, "磁盘剩余空间不足")
    return {"success": True, "files": len(seen_files), "dirs": len(seen_dirs),
            "bytes": total, "conflicts": conflicts, "blocked": blocked}


def _upload_make_dirs(st, data):
    """创建文件夹拖放中的目录（含空目录）；已存在目录合并，文件/软链同名拒绝。"""
    target, _root = _upload_target_dir(st, data.get("dir"))
    raw_dirs = data.get("dirs")
    if raw_dirs is None:
        raw_dirs = []
    if not isinstance(raw_dirs, list):
        raise _UploadError(400, "dirs 必须是数组")
    if len(raw_dirs) > _FOLDER_UPLOAD_MAX_DIRS:
        raise _UploadError(413, "目录数超过上限（%d）" % _FOLDER_UPLOAD_MAX_DIRS)
    parsed = []
    seen = set()
    for raw in raw_dirs:
        parts = _upload_rel_parts(raw)
        if not parts:
            raise _UploadError(400, "目录路径为空")
        rel = "/".join(parts)
        if rel in seen:
            continue
        seen.add(rel)
        # 先全量校验，避免建了一半才发现后面的路径非法
        _upload_parent(st, target, parts, create=False)
        parsed.append(parts)
    created = 0
    for parts in sorted(parsed, key=len):
        cur = target
        for seg in parts:
            cur = os.path.join(cur, seg)
            if os.path.islink(cur):
                raise _UploadError(400, "路径含软链")
            if os.path.exists(cur):
                if not os.path.isdir(cur):
                    raise _UploadError(400, "路径含非目录")
                continue
            try:
                os.mkdir(cur, 0o755)
                created += 1
            except FileExistsError:
                if os.path.islink(cur) or not os.path.isdir(cur):
                    raise _UploadError(400, "路径含非目录")
            except OSError as exc:
                raise _UploadError(500, "创建目录失败：%s" % exc)
    return {"success": True, "created": created, "dirs": len(parsed)}

# === peekserver module: fs.py ===
# fs.py — 文件管理：新建/重命名/复制/移动/跨根/编辑/回收站入口 + 异步 job
# 本模块负责所有“对已发布 key/dir_id 的落盘操作”；HTTP 路由在 routes_files.py。
# 依赖 core（临时文件/错误/根判定）、upload（原子挂名/名字清洗）、trash（删除/恢复/清单）
# 与 auth（审计）。

try:
    from .auth import _auth_audit
    from .core import (
        _EDIT_EXTS,
        _EDIT_MAX_BYTES,
        _PV_DATA_DIRNAME,
        _TRASH_DIR,
        _UPLOAD_FREE_MARGIN,
        _FsCanceled,
        _FsError,
        _is_protected,
        _temp_dir,
        _temp_file,
        _temp_unmark,
        _trash_remove_tree,
        _upload_free_bytes,
        _upload_root_of,
        _within_roots,
    )
    from .trash import (
        _trash_batches,
        _trash_cleanup_batch,
        _trash_count,
        _trash_count_invalidate,
        _trash_manifest,
        _trash_manifest_write,
        _trash_move_path,
        _trash_scan,
    )
    from .upload import _upload_publish, _upload_sanitize_name, _UploadError
except ImportError:
    pass  # 合并模式：auth/core/trash/upload 先拼接，名字已在全局空间

import errno
import os
import re
import secrets
import shutil
import threading
import time

_FS_JSON_MAX = 64 * 1024
# 跨盘复制超过这个体量时串行，避免多次重试把磁盘带宽打满。
_FS_BIG_COPY_BYTES = 64 * 1024 * 1024
_FS_BIG_COPY_LOCK = threading.Lock()
# 慢路径异步 job。阈值以下保持同步（同盘文件/小文件/小目录）。
_FS_JOB_ASYNC_BYTES = 8 * 1024 * 1024
_FS_JOB_ASYNC_FILES = 200
_FS_JOB_TTL = 600
_FS_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_FS_JOBS = {}
_FS_JOBS_LOCK = threading.RLock()


def _fs_dir_path(st, dir_id):
    """dir_id → 已发布目录的 realpath（必须是目录且在允许根内）。"""
    path = (st.get("dir_paths") or {}).get(str(dir_id or ""))
    if not path or not os.path.isdir(path):
        raise _FsError(400, "目标目录无效")
    path = os.path.realpath(path)
    if not _within_roots(path, st.get("roots_real") or []):
        raise _FsError(404, "目标目录不可用")
    if _is_protected(st, path):
        raise _FsError(404, "目标目录不可用")
    return path


def _fs_is_root(st, path):
    return os.path.realpath(path) in (st.get("roots_real") or [])


def _fs_write_guard(st, path):
    """写操作边界：归属根必须存在且不是只读根；根自身不可被操作。

    `.peek` 工具数据目录是应用保留命名空间，文件管理器里**只读**——可预览/下载/
    复制出去，但删除/改名/移动/编辑/新建等写操作一律 403。
    放在只读根之后判断，保证真正的只读根仍报「该目录是只读的」。
    """
    real = os.path.realpath(path)
    if not _within_roots(real, st.get("roots_real") or []):
        raise _FsError(404, "路径不在允许根内")
    root = _upload_root_of(real, st.get("roots_real") or [])
    if (st.get("root_read_only") or {}).get(root):
        raise _FsError(403, "该目录是只读的")
    if _is_protected(st, real):
        raise _FsError(403, "服务自身目录是保留命名空间，只读")
    if _PV_DATA_DIRNAME in os.path.relpath(real, root).split(os.sep):
        raise _FsError(403, "工具数据目录是保留命名空间，只读")
    return root


def _fs_sources(st, files, dirs):
    """把页面勾选的 key / dir_id 解析成 [(realpath, is_dir)]；同名去重、拒绝软链与根。"""
    if files is None:
        files = []
    if dirs is None:
        dirs = []
    if not isinstance(files, list) or not isinstance(dirs, list):
        raise _FsError(400, "files/dirs 必须是数组")
    out, seen = [], set()
    roots = st.get("roots_real") or []
    for key in files:
        path = (st.get("files") or {}).get(key)
        if not path:
            raise _FsError(400, "文件不存在或已失效")
        real = os.path.realpath(path)
        if (os.path.islink(path) or not os.path.isfile(real)
                or not _within_roots(real, roots)):
            raise _FsError(400, "文件不可操作")
        if real not in seen:
            seen.add(real)
            out.append((real, False))
    for did in dirs:
        path = (st.get("dir_paths") or {}).get(did)
        if not path or not os.path.isdir(path):
            raise _FsError(400, "目录不存在或已失效")
        real = os.path.realpath(path)
        if (os.path.islink(path) or not _within_roots(real, roots)
                or _fs_is_root(st, real)):
            raise _FsError(400, "目录不可操作")
        if real not in seen:
            seen.add(real)
            out.append((real, True))
    if not out:
        raise _FsError(400, "没有选中任何文件")
    return out


def _fs_name(name):
    try:
        return _upload_sanitize_name(name)
    except _UploadError as exc:
        raise _FsError(exc.status, exc.message)


def _fs_target(target_dir, name):
    """目标绝对路径 + 同名检查（不覆盖）。"""
    final = os.path.join(target_dir, _fs_name(name))
    if os.path.lexists(final):
        raise _FsError(409, "同名文件已存在")
    return final


def _fs_publish_noreplace(src, final, is_dir):
    """把 src 原子挂到 final；目标已存在则 409，绝不覆盖。

    文件用 `os.link` + unlink（同目录/同盘），不支持硬链接时回退 O_EXCL 占位 +
    `os.replace`；目录先用 `mkdir` 占位再 `rename`（覆盖的是我们刚建的空目录）。
    """
    if is_dir:
        try:
            os.mkdir(final, 0o700)
        except FileExistsError:
            raise _FsError(409, "同名文件已存在")
        try:
            os.rename(src, final)
        except BaseException:
            try:
                os.rmdir(final)
            except OSError:
                pass
            raise
        return
    try:
        os.link(src, final)
    except FileExistsError:
        raise _FsError(409, "同名文件已存在")
    except OSError:
        # 网络盘/不支持硬链接：O_EXCL 占位 + rename，竞态窗口与上传回退一致。
        try:
            fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise _FsError(409, "同名文件已存在")
        os.close(fd)
        try:
            os.replace(src, final)
        except BaseException:
            try:
                os.unlink(final)
            except OSError:
                pass
            raise
        return
    try:
        os.unlink(src)
    except OSError:
        try:
            os.unlink(final)
        except OSError:
            pass
        raise


class _FsJobTracker:
    """job 进度记录。只由工作线程写、HTTP 轮询读；整数/字符串赋值原子。"""

    def __init__(self, job):
        self.job = job

    def advance(self, n):
        if n:
            self.job["done"] = int(self.job.get("done") or 0) + int(n)

    def phase(self, name):
        self.job["phase"] = name

    def current(self, name):
        self.job["current"] = name or ""


def _fs_copy_file(src, dst, should_stop=None, progress=None):
    fd, tmp = _temp_file(os.path.dirname(dst), "copy")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            while True:
                # 大复制期间客户端断开或 job 取消；发现就停，别继续占磁盘。
                if should_stop is not None and should_stop():
                    raise _FsCanceled()
                chunk = inp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                if progress is not None:
                    progress.advance(len(chunk))
        shutil.copystat(src, tmp)
        _upload_publish(tmp, dst)
        _temp_unmark(tmp)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        _temp_unmark(tmp)
        raise


def _fs_copy_tree(src, dst, show_hidden=False, should_stop=None, progress=None):
    """递归复制目录：跳过软链；隐藏项默认跳过。"""
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        if entry.is_symlink():
            continue
        if entry.name == _TRASH_DIR:
            continue
        if entry.name.startswith(".") and not show_hidden:
            continue
        target = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _fs_copy_tree(entry.path, target, show_hidden, should_stop, progress)
        elif entry.is_file(follow_symlinks=False):
            _fs_copy_file(entry.path, target, should_stop, progress)


def _fs_tree_size(path, show_hidden=False):
    total = 0
    for entry in os.scandir(path):
        if entry.is_symlink() or entry.name == _TRASH_DIR:
            continue
        if entry.name.startswith(".") and not show_hidden:
            continue
        if entry.is_dir(follow_symlinks=False):
            total += _fs_tree_size(entry.path, show_hidden)
        elif entry.is_file(follow_symlinks=False):
            try:
                total += entry.stat().st_size
            except OSError:
                pass
    return total


def _fs_same_device(src, dst_dir):
    """src 与目标目录是否在同一文件系统（决定能否用 rename/硬链接快路径）。"""
    try:
        return os.stat(src).st_dev == os.stat(dst_dir).st_dev
    except OSError:
        return False


def _fs_move_tree_scan(path):
    """跨根移动目录前的预检：返回 (总字节数, 文件数, 是否含软链/特殊文件)。

    与 `_fs_tree_size` 的差别：移动是整棵目录搬迁，隐藏项也必须计入；
    软链/特殊文件不能像复制那样静默跳过（否则等于丢数据），由调用方整项拒绝。
    """
    total, count, blocked = 0, 0, False
    for entry in os.scandir(path):
        if entry.is_symlink():
            blocked = True
            continue
        if entry.is_dir(follow_symlinks=False):
            sub, sub_count, sub_blocked = _fs_move_tree_scan(entry.path)
            total += sub
            count += sub_count
            blocked = blocked or sub_blocked
        elif entry.is_file(follow_symlinks=False):
            count += 1
            try:
                total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                pass
        else:
            blocked = True
    return total, count, blocked


def _fs_tree_stats(path, show_hidden=False):
    """复制目录的进度总量：返回 (总字节数, 文件数)，跳过隐藏/软链/`.trash`。"""
    total, count = 0, 0
    for entry in os.scandir(path):
        if entry.is_symlink() or entry.name == _TRASH_DIR:
            continue
        if entry.name.startswith(".") and not show_hidden:
            continue
        if entry.is_dir(follow_symlinks=False):
            sub, sub_count = _fs_tree_stats(entry.path, show_hidden)
            total += sub
            count += sub_count
        elif entry.is_file(follow_symlinks=False):
            count += 1
            try:
                total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                pass
    return total, count


def _fs_move_tree_copy(src, dst, should_stop=None, progress=None):
    """跨根移动的目录复制：全部条目（含隐藏项）随迁；软链/特殊文件整项拒绝。"""
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        if entry.is_symlink():
            raise _FsError(400, "目录含软链，暂不支持跨根移动")
        target = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _fs_move_tree_copy(entry.path, target, should_stop, progress)
        elif entry.is_file(follow_symlinks=False):
            _fs_copy_file(entry.path, target, should_stop, progress)
        else:
            raise _FsError(400, "目录含特殊文件，暂不支持跨根移动")


def _fs_copy(st, files, dirs, to_dir_id, should_stop=None, tracker=None):
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    done, errors = 0, []
    for src, is_dir in sources:
        if should_stop is not None and should_stop():
            raise _FsCanceled()
        name = os.path.basename(src)
        if tracker is not None:
            tracker.current(name)
            tracker.phase("copying")
        try:
            final = _fs_target(target, name)
            if is_dir and (target == src or target.startswith(src + os.sep)):
                raise _FsError(400, "不能复制到自身或子目录")
            show_hidden = bool(st.get("show_hidden"))
            need = _fs_tree_size(src, show_hidden) if is_dir else os.path.getsize(src)
            free = _upload_free_bytes(target)
            if free is not None and free < need + _UPLOAD_FREE_MARGIN:
                raise _FsError(507, "磁盘剩余空间不足")
            if is_dir:
                tmp = _temp_dir(target, "copy")
                try:
                    _fs_copy_tree(src, tmp, show_hidden, should_stop, tracker)
                    shutil.copystat(src, tmp)
                    _fs_publish_noreplace(tmp, final, True)
                    _temp_unmark(tmp)
                except BaseException:
                    _trash_remove_tree(tmp)
                    _temp_unmark(tmp)
                    raise
            else:
                _fs_copy_file(src, final, should_stop, tracker)
            done += 1
        except _FsCanceled:
            raise
        except (_FsError, _UploadError) as exc:
            errors.append({"name": name, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": name, "status": 500, "error": str(exc)})
    return done, errors


def _fs_discard_published(path, is_dir):
    """回滚跨根移动已挂名的目标；失败抛 OSError，由调用方转成 500。"""
    if is_dir and os.path.isdir(path) and not os.path.islink(path):
        _trash_remove_tree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def _fs_move_file_same_device(st, src, final, data_dir=None, tracker=None):
    """同盘跨根文件：先在源根 trash 建硬链接，再 rename；数据零复制。

    硬链接保留“源进 trash / 可 restore”的语义，trash 与目标指向同一 inode。
    文件系统不支持硬链接（EXDEV/EPERM/EMLINK/EOPNOTSUPP）时返回 False，
    调用方回退到复制+trash。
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
    linked = False
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise _FsError(409, "回收站已有同名条目")
        try:
            os.link(src, dest)
            linked = True
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK,
                                 errno.EOPNOTSUPP,
                                 getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)):
                raise
            shutil.rmtree(batch, ignore_errors=True)
            return False
        _trash_manifest_write(batch, [{"rel": rel, "name": os.path.basename(rel),
                                       "dir": False}])
        try:
            _fs_publish_noreplace(src, final, False)
        except BaseException:
            try:
                os.unlink(dest)
            except OSError:
                pass
            shutil.rmtree(batch, ignore_errors=True)
            raise
    except BaseException:
        if not linked:
            shutil.rmtree(batch, ignore_errors=True)
        raise
    if tracker is not None:
        try:
            tracker.advance(os.path.getsize(final))
        except OSError:
            pass
    _auth_audit(data_dir, "fs_move_trash", root=root, rel=rel, dir=False, link=True)
    return True


def _fs_move_across_roots(st, src, is_dir, final, data_dir=None, should_stop=None, tracker=None):
    """跨根移动单项：复制到目标临时路径 → 原子挂名 → 源进源根 trash。

    跨文件系统无法 `os.rename`，只能先复制；源进 trash 失败时回滚目标，
    保证“要么双方都在，要么只剩源”，不把半程当成功。
    """
    target_dir = os.path.dirname(final)
    if tracker is not None:
        tracker.current(os.path.basename(src))
        tracker.phase("copying")
    if is_dir:
        need, _count, blocked = _fs_move_tree_scan(src)
        if blocked:
            raise _FsError(400, "目录含软链或特殊文件，暂不支持跨根移动")
    else:
        need = os.path.getsize(src)
    free = _upload_free_bytes(target_dir)
    if free is not None and free < need + _UPLOAD_FREE_MARGIN:
        raise _FsError(507, "磁盘剩余空间不足")
    locked = need > _FS_BIG_COPY_BYTES
    if locked and not _FS_BIG_COPY_LOCK.acquire(blocking=False):
        raise _FsError(429, "已有大文件移动在进行，请稍后再试")
    try:
        if is_dir:
            tmp = _temp_dir(target_dir, "move")
            try:
                _fs_move_tree_copy(src, tmp, should_stop, tracker)
                shutil.copystat(src, tmp)
                _fs_publish_noreplace(tmp, final, True)
                _temp_unmark(tmp)
            except BaseException:
                try:
                    _trash_remove_tree(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
                raise
        else:
            _fs_copy_file(src, final, should_stop, tracker)
        if tracker is not None:
            tracker.phase("finalizing")
        try:
            _trash_move_path(st, src, is_dir, data_dir)
        except BaseException:
            try:
                _fs_discard_published(final, is_dir)
            except OSError:
                raise _FsError(500, "源未移动，但目标副本回滚失败；请手工检查")
            raise
    finally:
        if locked:
            _FS_BIG_COPY_LOCK.release()


def _fs_move(st, files, dirs, to_dir_id, data_dir=None, should_stop=None, tracker=None):
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    done, errors = 0, []
    for src, is_dir in sources:
        if should_stop is not None and should_stop():
            raise _FsCanceled()
        name = os.path.basename(src)
        if tracker is not None:
            tracker.current(name)
        try:
            file_size = None if is_dir else os.path.getsize(src)
            _fs_write_guard(st, src)
            src_root = _upload_root_of(src, st.get("roots_real") or [])
            dst_root = _upload_root_of(target, st.get("roots_real") or [])
            final = _fs_target(target, name)
            if final == src:
                raise _FsError(409, "目标与源相同")
            if is_dir and (final == src or final.startswith(src + os.sep)):
                raise _FsError(400, "不能移动到自身或子目录")
            if src_root == dst_root:
                _fs_publish_noreplace(src, final, is_dir)
                if tracker is not None and file_size is not None:
                    tracker.advance(file_size)
            elif (not is_dir and _fs_same_device(src, target)
                  and _fs_move_file_same_device(st, src, final, data_dir, tracker)):
                pass                    # 同盘硬链接 + rename，零数据复制
            else:
                _fs_move_across_roots(st, src, is_dir, final, data_dir,
                                      should_stop, tracker)
            done += 1
        except _FsCanceled:
            raise
        except (_FsError, _UploadError) as exc:
            errors.append({"name": name, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": name, "status": 500, "error": str(exc)})
    return done, errors


def _fs_transfer_plan(st, files, dirs, to_dir_id, copy=False):
    """判断一次 move/copy 是否需要异步 job，并给出总字节/条目数。

    小文件/小目录保持同步（同盘文件 13ms 快路径不变）；大目录或大文件才起 job。
    校验在此完成，错误（404/403/409/400）在 POST 响应里立即返回，不推迟到 job。
    """
    sources = _fs_sources(st, files, dirs)
    target = _fs_dir_path(st, to_dir_id)
    _fs_write_guard(st, target)
    roots = st.get("roots_real") or []
    show_hidden = bool(st.get("show_hidden"))
    total, count, slow = 0, 0, False
    for src, is_dir in sources:
        # 不在计划阶段抛逐项错误（只读/软链/同名）：保持既有“逐项失败、200 + errors”
        # 语义；这些仍由 _fs_move/_fs_copy 在同步或 job 内逐项处理。
        if is_dir:
            if copy:
                need, files_n = _fs_tree_stats(src, show_hidden)
            else:
                scan = _fs_move_tree_scan(src)
                need, files_n = scan[0], scan[1]
            count += files_n
        else:
            need = os.path.getsize(src)
            count += 1
        total += need
        same = _fs_same_device(src, target)
        src_root = _upload_root_of(src, roots)
        dst_root = _upload_root_of(target, roots)
        if not copy and src_root == dst_root:
            continue                    # 同根 rename 是瞬时的，不必 job
        if is_dir:
            slow = slow or need > _FS_JOB_ASYNC_BYTES or count > _FS_JOB_ASYNC_FILES
        elif copy:
            slow = slow or need > _FS_JOB_ASYNC_BYTES
        else:
            slow = slow or (not same and need > _FS_JOB_ASYNC_BYTES)
    return {"n": len(sources), "total": total, "count": count, "slow": slow}


def _fs_job_purge_locked():
    """调用方持有 _FS_JOBS_LOCK；清掉超过 TTL 的终态 job。"""
    now = time.time()
    for jid, job in list(_FS_JOBS.items()):
        if job.get("state") in ("done", "error", "canceled"):
            if now - float(job.get("finished") or now) > _FS_JOB_TTL:
                _FS_JOBS.pop(jid, None)


def _fs_job_public(job):
    with _FS_JOBS_LOCK:
        state = job.get("state")
        phase = job.get("phase")
        total = int(job.get("total") or 0)
        done = int(job.get("done") or 0)
        n = int(job.get("n") or 0)
        current = job.get("current") or ""
        error = job.get("error")
        result = job.get("result")
        started = job.get("started")
        finished = job.get("finished")
        t0 = job.get("_t0") or time.monotonic()
    pct = 100 if state == "done" else (
        min(100, int(done * 100 / total)) if total > 0 else 0)
    eta = None
    if state in ("queued", "running") and total > done and done > 0:
        rate = done / max(0.001, time.monotonic() - t0)
        if rate > 0:
            eta = int((total - done) / rate)
    return {"id": job.get("id"), "kind": job.get("kind"), "state": state,
            "phase": phase, "n": n, "total": total, "done": done, "pct": pct,
            "eta": eta, "current": current, "error": error,
            "result": result, "started": started, "finished": finished}


def _fs_job_lookup(job_id):
    with _FS_JOBS_LOCK:
        _fs_job_purge_locked()
        return _FS_JOBS.get(str(job_id or ""))


def _fs_job_cancel(job):
    with _FS_JOBS_LOCK:
        job["cancel"].set()
        return _fs_job_public(job)


def _fs_job_run(job, st, kind, files, dirs, to_dir_id, data_dir):
    job["state"] = "running"
    job["phase"] = "copying"
    tracker = _FsJobTracker(job)
    try:
        if kind == "move":
            done, errors = _fs_move(st, files, dirs, to_dir_id, data_dir,
                                    job["cancel"].is_set, tracker)
        else:
            done, errors = _fs_copy(st, files, dirs, to_dir_id,
                                    job["cancel"].is_set, tracker)
        job["phase"] = "finalizing"
        job["done"] = max(int(job.get("done") or 0), int(job.get("total") or 0))
        if kind == "move" and done:
            _trash_count_invalidate(st)     # 跨根移动源进 trash
        job["result"] = {"done": done, "errors": errors,
                         "trash_count": _trash_count(st)}
        if job["cancel"].is_set():
            job["state"] = "canceled"
            job["error"] = "已取消"
        elif done == 0 and errors:
            job["state"] = "error"
            job["error"] = errors[0].get("error") or "操作失败"
        else:
            job["state"] = "done"
        _auth_audit(data_dir, "fs_job_done", job=job.get("id"), kind=kind,
                    done=done, failed=len(errors), state=job["state"])
    except _FsCanceled as exc:
        job["state"] = "canceled"
        job["error"] = exc.message
    except _FsError as exc:
        job["state"] = "error"
        job["error"] = exc.message
    except BaseException as exc:      # 兜底：线程异常不能静默留 running
        job["state"] = "error"
        job["error"] = str(exc) or exc.__class__.__name__
    finally:
        job["phase"] = "done"
        job["finished"] = time.time()


def _fs_job_start(st, kind, files, dirs, to_dir_id, plan, data_dir=None):
    """创建并启动一个后台 move/copy job；同一时间只允许一个。"""
    with _FS_JOBS_LOCK:
        _fs_job_purge_locked()
        for other in _FS_JOBS.values():
            if other.get("state") in ("queued", "running"):
                raise _FsError(429, "已有移动/复制任务在进行，请稍后再试")
        job_id = secrets.token_urlsafe(18)
        job = {"id": job_id, "kind": kind, "state": "queued", "phase": "queued",
               "n": int(plan.get("n") or 0), "total": int(plan.get("total") or 0),
               "done": 0, "current": "", "error": None, "result": None,
               "started": time.time(), "finished": None,
               "_t0": time.monotonic(), "cancel": threading.Event()}
        _FS_JOBS[job_id] = job
    threading.Thread(target=_fs_job_run,
                     args=(job, st, kind, files, dirs, to_dir_id, data_dir),
                     daemon=True).start()
    return job


def _fs_rename(st, key, dir_id, name):
    sources = _fs_sources(st, [key] if key else [], [dir_id] if dir_id else [])
    src, is_dir = sources[0]
    _fs_write_guard(st, src)
    final = _fs_target(os.path.dirname(src), name)
    if final == src:
        return src
    _fs_publish_noreplace(src, final, is_dir)
    return final


def _fs_mkdir(st, dir_id, name):
    target = _fs_dir_path(st, dir_id)
    _fs_write_guard(st, target)
    final = _fs_target(target, name)
    os.mkdir(final, 0o755)
    return final


def _fs_newfile(st, dir_id, name):
    target = _fs_dir_path(st, dir_id)
    _fs_write_guard(st, target)
    final = _fs_target(target, name)
    fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.close(fd)
    return final


def _fs_edit(st, key, content, mt):
    """把灯箱编辑内容原子写回一个已登记文件（覆盖语义，不走同名 409）。

    校验链：key → realpath 归属根 / 非软链 / 普通文件 → 只读根 → 可编辑扩展名 →
    原文件 UTF-8 严格解码 → mtime 冲突 → 大小上限 → 临时文件 + `os.replace`。
    保留原 mode；原文件带 BOM 时写回 BOM；原文件是 CRLF 时按 CRLF 写回（编辑器统一 \\n）。
    """
    if not isinstance(key, str) or not key:
        raise _FsError(400, "缺少文件 key")
    if not isinstance(content, str):
        raise _FsError(400, "content 必须是字符串")
    if "\x00" in content:
        raise _FsError(400, "内容不能包含 NUL")
    try:
        mt = float(mt)
    except (TypeError, ValueError):
        raise _FsError(400, "缺少文件 mtime")
    path = (st.get("files") or {}).get(key)
    if not path:
        raise _FsError(400, "文件不存在或已失效")
    real = os.path.realpath(path)
    if os.path.islink(path) or not os.path.isfile(real):
        raise _FsError(400, "文件不可编辑")
    if not _within_roots(real, st.get("roots_real") or []):
        raise _FsError(404, "路径不在允许根内")
    ext = os.path.splitext(real)[1].lower()
    if ext not in _EDIT_EXTS:
        raise _FsError(400, "该类型不支持编辑")
    _fs_write_guard(st, real)                 # 只读根 403；根外 404
    try:
        if os.path.getsize(real) > _EDIT_MAX_BYTES:
            raise _FsError(413, "文件超过编辑上限（2 MiB）")
        with open(real, "rb") as f:
            raw = f.read()
        if len(raw) > _EDIT_MAX_BYTES:
            raise _FsError(413, "文件超过编辑上限（2 MiB）")
        cur_mt = os.path.getmtime(real)
        mode = os.stat(real).st_mode & 0o7777
    except _FsError:
        raise
    except OSError:
        raise _FsError(404, "文件不存在")
    if abs(cur_mt - mt) > 0.001:
        raise _FsError(409, "文件已被修改，请刷新后重试")
    bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        original = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _FsError(400, "文件不是 UTF-8，不能编辑")
    text = content.replace("\r\n", "\n")
    if "\r\n" in original:                    # 保留原行尾风格，避免整文件 diff
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8-sig" if bom else "utf-8")
    if len(data) > _EDIT_MAX_BYTES:
        raise _FsError(413, "文件超过编辑上限（2 MiB）")
    fd, tmp = _temp_file(os.path.dirname(real), "write")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, real)                 # 覆盖同一文件；临时文件已在同目录
        _temp_unmark(tmp)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        _temp_unmark(tmp)
        raise
    return {"success": True, "s": len(data), "mt": os.path.getmtime(real), "_path": real}


def _fs_delete(st, files, dirs, data_dir=None):
    sources = _fs_sources(st, files, dirs)
    by_root = {}
    for src, is_dir in sources:
        _fs_write_guard(st, src)
        root = _upload_root_of(src, st.get("roots_real") or [])
        by_root.setdefault(root, []).append((src, is_dir))
    done, errors = 0, []
    for root, group in by_root.items():
        trash = os.path.join(root, _TRASH_DIR)
        try:
            os.makedirs(trash, mode=0o700, exist_ok=True)
            batch = os.path.join(trash, time.strftime("%Y%m%d-%H%M%S")
                                 + "-" + secrets.token_hex(3))
            os.mkdir(batch, 0o700)
        except OSError as exc:
            for src, _is_dir in group:
                errors.append({"name": os.path.basename(src), "status": 500,
                               "error": str(exc)})
            continue
        manifest = []
        for src, is_dir in group:
            rel = os.path.relpath(src, root)
            dest = os.path.join(batch, rel)
            try:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.lexists(dest):
                    raise _FsError(409, "回收站已有同名条目")
                os.rename(src, dest)
                manifest.append({"rel": rel, "name": os.path.basename(rel),
                                 "dir": bool(is_dir)})
                done += 1
                _auth_audit(data_dir, "fs_delete", root=root, rel=rel, dir=bool(is_dir))
            except _FsError as exc:
                errors.append({"name": rel, "status": exc.status, "error": exc.message})
            except OSError as exc:
                errors.append({"name": rel, "status": 500, "error": str(exc)})
        if manifest:
            _trash_manifest_write(batch, manifest)
        else:
            try:
                os.rmdir(batch)
            except OSError:
                pass
    return done, errors


def _fs_restore(st, ids, data_dir=None):
    if not isinstance(ids, list) or not ids:
        raise _FsError(400, "没有选中回收站条目")
    items, index = _trash_scan(st)
    by_id = {item["id"]: item for item in items}
    done, errors = 0, []
    for ident in ids:
        item = by_id.get(str(ident))
        if not item:
            errors.append({"name": str(ident), "status": 404, "error": "条目已不存在"})
            continue
        root, batch, rel = index[item["id"]]
        src = os.path.join(batch, rel)
        dst = os.path.join(root, rel)
        try:
            _fs_write_guard(st, dst)
            if os.path.lexists(dst):
                raise _FsError(409, "原位置已有同名文件")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            _fs_publish_noreplace(src, dst, bool(item.get("dir")))
            manifest = [rec for rec in _trash_manifest(batch) if rec.get("rel") != rel]
            _trash_manifest_write(batch, manifest)
            _trash_cleanup_batch(batch)
            done += 1
            _auth_audit(data_dir, "fs_restore", root=root, rel=rel)
        except _FsError as exc:
            errors.append({"name": rel, "status": exc.status, "error": exc.message})
        except OSError as exc:
            errors.append({"name": rel, "status": 500, "error": str(exc)})
    return done, errors


def _fs_empty_trash(st, data_dir=None):
    done, errors, by_root = 0, [], {}
    for root in st.get("roots_real") or []:
        name = (st.get("root_names") or {}).get(root, root)
        if (st.get("root_read_only") or {}).get(root):
            errors.append({"name": name, "status": 403, "error": "只读根"})
            continue
        for batch in _trash_batches(root):
            try:
                items = len(_trash_manifest(batch))
                _trash_remove_tree(batch)
                done += 1
                by_root[name] = by_root.get(name, 0) + items
            except OSError as exc:
                errors.append({"name": os.path.basename(batch), "status": 500,
                               "error": str(exc)})
    _auth_audit(data_dir, "trash_empty", batches=done)
    return done, errors, by_root

# === peekserver module: settings.py ===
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

# === peekserver module: service_config.py ===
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
    path = os.path.realpath(os.path.abspath(path))
    if path == os.path.sep:
        raise ValueError("plugins.dir 不能是 /")
    if os.path.lexists(path) and os.path.islink(path):
        raise ValueError("plugins.dir 不能是符号链接")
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

# === peekserver module: shares.py ===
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
        if not _within_roots(real, st.get("roots_real") or []):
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

# === peekserver module: hosting.py ===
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
        if os.path.commonpath([root, real]) != root:
            return None
    except (OSError, ValueError):
        return None
    if os.path.islink(path):
        return None
    if entry.get("kind") == "dir":
        return real if os.path.isdir(real) else None
    return real if os.path.isfile(real) else None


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
    if os.path.islink(path) or not os.path.isfile(real):
        return None
    return real


def _hosting_scan(dir_path):
    """文件夹公开列表：递归平铺、跳过隐藏/软链/`.trash`/`.peek`；有上限。"""
    items = []
    truncated = False
    for root, dirs, files in os.walk(dir_path, followlinks=False):
        rel_root = os.path.relpath(root, dir_path)
        depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".") and d not in (".trash", ".peek")
            and not os.path.islink(os.path.join(root, d)))
        if depth >= _HOSTING_MAX_DEPTH:
            dirs[:] = []
        for name in sorted(files):
            if name.startswith(".") or name in (".trash", ".peek"):
                continue
            path = os.path.join(root, name)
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
        items, _truncated = _hosting_scan(real)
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

# === peekserver module: plugins.py ===
# plugins.py — app 插件：清单加载/path token/CSP/401 页/服务端存储/blob
# static 插件无进程/端口；OS 托管 /apps/<id>/<launch-token>/。HTTP 路由在
# routes_plugins.py，iframe 握手在 templates/shell.html。依赖 auth（nonce）、settings
# （accent）与 core（目录/配额）。

try:
    from .auth import _csp_nonce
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
    refs = set()
    try:
        rows = conn.execute("SELECT value FROM kv").fetchall()
    except sqlite3.Error:
        return refs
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


def _plugin_blob_gc(conn, plugin):
    """删掉不再被 kv 引用且超过宽限期的 blob；失败静默（下次再清）。"""
    try:
        blob_dir = _plugin_blob_dir(plugin)
    except _PluginStorageError:
        return
    try:
        refs = _plugin_blob_refs(conn)
        now = time.time()
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute("SELECT id,created_at FROM blobs").fetchall()
            for row in rows:
                bid = str(row["id"])
                if bid in refs or now - float(row["created_at"]) < _PLUGIN_BLOB_GC_AGE:
                    continue
                conn.execute("DELETE FROM blobs WHERE id=?", (bid,))
                try:
                    os.unlink(os.path.join(blob_dir, bid))
                except OSError:
                    pass
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    except (sqlite3.Error, OSError, ValueError):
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
    return hmac.compare_digest(expected, sig_s)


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

# === peekserver module: preview.py ===
# preview.py — 预览渲染 + 常驻服务的索引状态
# 预览模式（serve/无参）与服务模式（run）共用同一套页面渲染器；服务模式额外用
# _service_state/_refresh/_scan 维护根/目录索引，故这两块放同一模块避免 preview→server 环。
# HTTP 路由分派与 _ServiceHandler 在 routes_base.py。

try:
    from .auth import _auth_connect, _csp_nonce, _page_csp
    from .config import PEEK_HOST, PEEK_PORT, PEEK_TTL
    from .core import (
        _AUDIO_EXTS,
        _CONTENT_TYPES,
        _DISK_EXTS,
        _EDIT_EXTS,
        _PV_DATA_DIRNAME,
        _STATE_LOCK,
        _TRASH_DIR,
        _VIDEO_EXTS,
        _ZIP_TEXT_EXTS,
        _cached_target_ok,
        _detect_lan_ip,
        _display_path,
        _expand_paths,
        _index_type,
        _is_protected,
        _raw_parts,
        _read_state_at,
        _root_alias,
        _sniff_text,
        _temp_unmark,
        _within_roots,
        _write_state_at,
    )
    from .hosting import (
        _HOSTING_ACTIVE_CSP,
        _hosting_cap_mode,
        _hosting_reserve,
        _hosting_settle,
    )
    from .plugins import _resolve_plugins
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .shares import (
        _SHARE_HISTORY_MAX_BYTES,
        _SHARE_RECV_NAME_RETRY,
        _share_recv_name,
    )
    from .template import _INDEX_TEMPLATE, _SINGLE_MEDIA_BODY, _SINGLE_OVERLAY, _TOOL_CSS
    from .trash import _trash_count
    from .upload import (
        _SERVE_UPLOAD_MAX_FILES,
        _SERVE_UPLOAD_RESERVE,
        _ContentLengthReader,
        _upload_boundary,
        _upload_publish,
        _upload_receive,
        _upload_rel_parts,
        _upload_sanitize_name,
        _UploadError,
    )
except ImportError:
    pass  # 合并模式：auth/config/core/... 先拼接，名字已在全局空间

import base64
import errno
import getpass
import hashlib
import hmac
import http.cookies
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import time
import zipfile
from html import escape as _html_escape
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import quote as _quote
from urllib.parse import unquote as _unquote
from urllib.parse import urlsplit as _urlsplit

_PER_PAGE = 100  # 客户端默认每页条数；serve 返回的 pages 按它估算，仅供参考
# 单次预览文件数硬保护（防病态输入；正常集合由分页承载，不再设小上限）
_HARD_MAX_FILES = 5000
# 无 JS 兜底清单上限；超出只给提示，避免 5000 条重复链接撑大页面。
_NOSCRIPT_MAX = 500


def _noscript_note(total):
    """无 JS 兜底清单被截断时的提示行。"""
    if total <= _NOSCRIPT_MAX:
        return ""
    return ('<li>仅显示前 %d 项（共 %d 项）；启用 JavaScript 查看全部</li>'
            % (_NOSCRIPT_MAX, total))


# 连接级读超时。必须设在 handler（`StreamRequestHandler.setup` 读 `self.timeout`），
# 设 `httpd.timeout` 无效——`serve_forever` 明确忽略它（标准库文档）。只连不发的客户端
# 最多占线程 60s；正常上传只要持续有数据就不受影响（`receive` 的 30s idle 另有覆盖）。
_HTTP_TIMEOUT = 60


# 版本号 `_PEEK_VERSION` 定义在 config.py（**单一来源**）：合并产物由先拼接的
# config 提供，包模式经上方 `.config` 导入。server 写状态文件的 `version`、
# `preview_version_mismatch()` 都比对它——不再依赖"cli.py 后拼接侥幸可见"。
# 无常规文件可服务时的提示（用户输入问题，非服务故障——精确点明病因）
NO_SERVABLE_FILES_MSG = "路径中没有可服务的文件"


# 注入上限：覆盖层要整文件进内存；超过则退回原样裸 serve（宁可没胶囊，不改坏字节）
_SINGLE_INJECT_MAX = 8 * 1024 * 1024


#  单文件模式自动登记的兄弟资产上限：单文件 HTML 的相对引用要能闭环，
# 但一个目录可能有上万文件——只登记前 N 个直属文件，超限时退回"只服务自身"
# （相对引用 404，**不静默给错文件**）。
_SINGLE_ASSET_MAX = 500


def _download_ascii_name(fname):
    """Content-Disposition 的 ASCII 回退名：中文/非 ASCII 用 download+扩展名。

    `filename*` 给浏览器中文名；curl -OJ 只认 ASCII `filename`，回退为空会只剩
    扩展名（实测 `我想了下.md` 落成 `.md`），故非 ASCII stem 一律用 download。
    """
    stem, ext = os.path.splitext(os.path.basename(str(fname or "")))

    def clean(value):
        return "".join(ch for ch in value
                       if ch.isprintable() and ch not in '\\/:*?"<>|').strip()

    ascii_stem = clean(stem.encode("ascii", "ignore").decode("ascii")) or "download"
    ascii_ext = clean(ext.encode("ascii", "ignore").decode("ascii"))
    if ascii_ext and not ascii_ext.startswith("."):
        ascii_ext = "." + ascii_ext
    return ascii_stem + ascii_ext


def _raw_key(root_alias, relpath):
    """`raw_map` 的键 = `<根别名>/<根内相对路径>`。

    **必须与 URL 同一命名空间**（初版踩过：键用绝对路径、URL 用相对路径，精确命中
    永远不成立，最后全落到 basename 兜底上）。根别名按根的顺序取 `r1`/`r2`…，故：
    - **多个服务根**下同 relpath 的文件各有一条互不遮蔽的键（初版用"取首个"会互相遮蔽）；
    - 单个根等价于现在的 `raw/<relpath>`，名字可读；
    - 别名带数字，不会与真实文件名（`a`/`b`）混淆。
    无归属根（非目录入参的单文件）没有别名，直接退回裸 relpath（=basename）。
    """
    if not root_alias:
        return relpath
    return root_alias + "/" + relpath


def _raw_key_of(roots_real, abspath):
    """`abspath → raw_map 键`。"""
    _root, rel, alias = _raw_parts(roots_real, abspath)
    return _raw_key(alias, rel)


def _raw_lookup(raw_map, rel, aliases=()):
    """`GET /<token>/raw/<rel>` 的查表：精确路径 → 唯一 basename 兼容。

    - **精确**：`rel` 就是 URL 里的根内相对路径（`r1/sub/page.html`、`r1/page.html`）
      ——层级命名空间下每个文件一条**互不遮蔽**的键，这是主路径；
    - **basename 兼容**：旧链接/未登记形态按 basename 兜底，但**仅当该 basename 在表内
      唯一命中**时放行；多命中一律 404（宁可 404，也不给错文件）。

    兜底只对**裸文件名**生效、且会去掉开头的根别名段：带路径段的请求若没精确命中，
    按 basename 找毫无意义（会命中任意目录的同名文件，把层级这一步整个架空）。
    """
    if not raw_map:
        return None
    if rel in raw_map:
        return raw_map[rel]
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    name = parts[-1]
    if len(parts) == 2 and parts[0] in set(aliases):
        parts = parts[1:]          # `r1/pic.png`：去掉根别名后仍是裸名字
    if len(parts) != 1:
        return None
    hits = [v for k, v in raw_map.items() if k.replace("\\", "/").split("/")[-1] == name]
    if len(hits) == 1:
        return hits[0]
    return None


def _child_stats(dirpath, show_hidden=False):
    """目录的直接子项数 + 是否有子目录（默认跳过隐藏项；不做递归统计）。

    侧栏树的展开箭头只能看"有没有子目录"，不能看子项数——只有文件的目录
    （如 `.archive` 里一个 md）此前也会长出箭头，点了没有下一级。这里一次 scandir
    同时数子项与判子目录（找到第一个子目录后不再 stat 其余项）。
    服务模式开启 `show_hidden` 时把 `.` 项计入（`.trash` 始终排除）。
    """
    entries, has_sub = 0, False
    try:
        with os.scandir(dirpath) as it:
            for entry in it:
                if entry.name == _PV_DATA_DIRNAME:
                    continue
                if entry.name.startswith("."):
                    if not show_hidden or entry.name == _TRASH_DIR:
                        continue
                entries += 1
                if not has_sub and entry.is_dir():
                    has_sub = True
    except OSError:
        return 0, False
    return entries, has_sub


def _subdirs_of(dirpath, roots_real, no_symlink=False, show_hidden=False):
    """目录的直接子目录（默认跳过隐藏项/软链外逃；`show_hidden` 只服务模式用）。

    只把 realpath 仍在服务根内的目录发布出去：软链指向根外时**不给 id、不可导航**，
    这样"按需展开"不会成为绕过服务根的通道。`no_symlink=True`（常驻服务）连根内软链也不发布。
    """
    out = []
    try:
        with os.scandir(dirpath) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        return out
    for entry in entries:
        name = entry.name
        if name == _PV_DATA_DIRNAME:
            continue
        if name.startswith(".") and (not show_hidden or name == _TRASH_DIR):
            continue
        try:
            if no_symlink and entry.is_symlink():
                continue
            if not entry.is_dir():
                continue
            full = entry.path
            # 服务模式的父目录已 realpath 且已排除软链，非软链子目录即真实路径。
            real = os.path.abspath(full) if no_symlink else os.path.realpath(full)
        except OSError:
            continue
        if not _within_roots(real, roots_real):
            continue
        entries_count, has_sub = _child_stats(full, show_hidden)
        out.append({"name": name, "path": full, "dir": dirpath,
                    "n": entries_count, "sub": 1 if has_sub else 0})
    return out


def _navigable_subdirs(roots_real):
    """所有服务根下**可发布/可导航**的直接子目录。

    与 `_PreviewServer.start` 发布目录**同源**（内部就是逐根的 `_subdirs_of`：跳过隐藏项、
    realpath 不在根内的软链不发布），故两处判定不会漂移。两个调用点：
    - **启动守卫**（`serve_preview_files` / `_PreviewServer.start`）：服务根下只有子目录、
      没有直属文件时，页面仍能列出这些目录并按需展开（目录是一等条目），故"无文件"不再是
      拒绝启动的理由；
    - **如实披露**：`serve` 返回可进入的目录数，否则终端只说"可服务 0 个文件"，看着像空的。

    只做"有没有 / 有多少"的计数，**不建立 id**（id 由 daemon 的 `start()` 分配，见）。
    """
    out = []
    for r in roots_real or []:
        out.extend(_subdirs_of(r, roots_real))
    return out


def _dedup_files(paths):
    """把展开出的路径**解析为真实路径**并按 realpath 去重。

    返回 `(real_files, names)`：`real_files` 是去重后的 realpath 列表（保持首次出现顺序），
    `names` 是 `realpath -> 展示用 basename`（**首次出现**的那个名字）。

    动机：`peekserver serve real/ linkdir/ alink.txt`——同一批文件经真实目录、软链
    目录、软链文件三种入口，旧实现按 `abspath` 存 → `served: 5` 且页面出现重复条目。
    现在同一文件只留一条；显示名取**用户先传进来的那个**，故页面看起来仍是自己给的名字，
    真实路径只用于 IO/身份/详情面板。

    顺带收益：`dev+ino+ctime_ns` 身份判据在软链别名间不再自相矛盾（同一 inode 只有一个路径形态）。
    """
    real_files, names = [], {}
    for p in paths or []:
        try:
            rp = os.path.realpath(p)
        except OSError:
            continue
        if rp in names:
            continue
        names[rp] = os.path.basename(rp) or os.path.basename(p)
        real_files.append(rp)
    return real_files, names


def _real_roots(paths):
    """服务根目录的 realpath 列表（去重、保序）。

    **必须与文件同一口径**：模板判"顶层/直属"用的是 `ROOTS.indexOf(x.dir)`——
    若 `x.dir` 是 realpath 而 `ROOTS` 还是软链原形态，顶层文件会被判成"不在当前位置"
    而从内容区整片消失。
    """
    out = []
    for p in paths or []:
        ap = os.path.abspath(os.path.expanduser(str(p)))
        if not os.path.isdir(ap):
            continue
        try:
            rp = os.path.realpath(ap)
        except OSError:
            continue
        if rp not in out:
            out.append(rp)
    return out


def _state_prefix(st):
    """当前服务的 URL 前缀：预览 `/<token>/`，常驻服务 `/`。"""
    if st and st.get("prefix"):
        return st["prefix"]
    return "/" + (st.get("token") or "") + "/"


def _state_base(st):
    """页面链接前缀（与 `_state_prefix` 同口径；服务根为 `/`）。"""
    return _state_prefix(st)


def _force_download_html(st, target):
    """常驻服务对 html/htm/svg 一律强制下载，预览模式保持原行为。"""
    return (bool(st.get("force_download_html"))
            and os.path.splitext(target)[1].lower() in (".html", ".htm", ".svg"))


def _file_entry(key, abspath, base, name=None, roots_real=None, force_download_html=False,
                st=None, stat_result=None, raw_parts=None):
    """预览页的单个文件条目（页面索引与按需展开共用——"单一数据源"）。

    `key` 是白名单键（`<序号>-<文件名>`），`base` 是 `/<token>/` 前缀。
    `name` 是**显式展示名**：去重后 `abspath` 是 realpath，键与 URL 里的名字
    可能是软链别名，故不再从键反推——缺省仍回退键内名字（懒展开的动态条目即这种情形）。
    `roots_real`：给出 html/htm 的 `raw/` URL 用**根内相对路径**（层级命名
    空间）；返回体里带 `r`/`k2` 两个内部字段（raw relpath 与 raw_map 键），供注入索引的
    `<noscript>` 与 `ls` 复用，避免每行重算。
    `force_download_html`：常驻服务里 html/htm/svg 一律走 `dl/`，但类型
    按真实扩展名给（html；svg 归 img），并加 `dl:1`；客户端见 `dl` 只下载、不进灯箱。
    `` 的 disk 桶（iso/img 等）同样 `dl:1`，下载专用。
    `stat_result`/`raw_parts` 由扫描或页面循环预先算好，避免重复 stat/realpath；
    缺省仍自行计算，预览/单文件路径行为不变。
    """
    raw_bn = name if name else (key.split("-", 1)[1] if "-" in key else key)
    ext = os.path.splitext(raw_bn)[1].lower()
    if stat_result is not None:
        size = int(stat_result.st_size)
        mt = float(stat_result.st_mtime)
    else:
        try:
            size = os.path.getsize(abspath)
        except OSError:
            size = 0
        try:
            mt = os.path.getmtime(abspath)
        except OSError:
            mt = 0
    force_download = bool(force_download_html) and ext in (".html", ".htm", ".svg")
    download_only = force_download or ext in _DISK_EXTS
    # HTML 走 **raw/<根别名>/<根内相对路径>** 命名空间（不是 f/<键>）——否则页内
    # 相对引用（src="图.png"、href="a.css"）会被解析成 f/图.png 而 404；层级化后子目录
    # 页面同理，且页面的所在层级与磁盘一致（相对引用自然闭环）。
    if raw_parts is not None:
        raw_root, raw_rel, raw_alias = raw_parts
    else:
        raw_root, raw_rel, raw_alias = _raw_parts(roots_real, abspath)
    raw_url_rel = _raw_key(raw_alias, raw_rel)
    if download_only:
        url = base + "dl/" + key
    else:
        url = (base + "raw/" + raw_url_rel) if ext in (".html", ".htm") else (base + "f/" + key)
    entry = {"n": raw_bn, "k": key, "u": _quote(url, safe="/-._~"),
             "r": raw_rel, "k2": raw_url_rel, "ra": raw_alias,
             "d": _quote(base + "dl/" + key, safe="/-._~"),
             "t": _index_type(ext, abspath), "s": size, "mt": mt,
             "p": abspath, "dir": os.path.dirname(abspath)}
    if download_only:
        entry["dl"] = 1
    # 源码视图的相对引用基址（文本/HTML/SVG 都用它解析 `![](pic.png)` / `[x](a.md)`）。
    # 与 raw/ 路由同一命名空间：<base>raw/<根别名>/<目录>/，根直属文件即 <base>raw/<别名>/。
    raw_dir = os.path.dirname(raw_rel)
    rb_rel = _raw_key(raw_alias, raw_dir).rstrip("/") if (raw_dir or raw_alias) else ""
    entry["rb"] = _quote(base + "raw/" + (rb_rel + "/" if rb_rel else ""), safe="/-._~")
    if force_download:
        # 服务模式 HTML/SVG 的源码视图标记。下载语义（dl）不变。
        entry["tx"] = 1
        # 沙箱渲染入口；与 raw/ 同一层级命名空间，页内相对引用可闭环。
        entry["pv"] = _quote(base + "pv/" + _pv_token(st, raw_alias, raw_rel) + "/" + raw_url_rel,
                             safe="/-._~")
        # HTML 额外签一个联网版 capability（`pvn`），由预览头 online 开关切换。
        if os.path.splitext(raw_url_rel)[1].lower() in (".html", ".htm"):
            entry["pvn"] = _quote(
                base + "pv/" + _pv_token(st, raw_alias, raw_rel, True) + "/" + raw_url_rel,
                safe="/-._~")
    return entry


def _register_files(st, paths, no_symlink=False, trusted=False):
    """把一批真实路径登记进白名单（预览 `ls`/刷新与常驻服务共用）。

    按 **realpath** 去重（软链别名不重复上页面）、新条目顺延取号（`next_key`）、
    并同步维护 `names` 与 `raw_map`；`no_symlink=True`跳过软链。
    返回 `(entries, added)`；调用方负责落盘与响应。
    """
    with _STATE_LOCK:

        base = _state_base(st)
        st.setdefault("names", {})
        st.setdefault("raw_map", {})
        st.setdefault("file_meta", {})
        seen = set()
        entries, added = [], 0
        for item in paths:
            stat_result = None
            p = item
            if isinstance(item, tuple):
                p, stat_result = item
            if no_symlink and not trusted and os.path.islink(p):
                continue
            try:
                # 只有 scandir 产出的 trusted 条目可跳过 realpath（父目录已 realpath
                # 且已排除软链）；上传/新建/改名等调用仍做 realpath，保持原有边界。
                full = (os.path.abspath(p) if (no_symlink and trusted)
                        else os.path.realpath(p))
            except OSError:
                continue
            if stat_result is None:
                try:
                    stat_result = os.stat(full)
                except OSError:
                    continue
            if not stat.S_ISREG(stat_result.st_mode) or full in seen:
                continue
            seen.add(full)
            name = os.path.basename(full)
            key = st["by_abspath"].get(full)
            if key is None:
                key = "%d-%s" % (st["next_key"], name)
                st["next_key"] += 1
                st["files"][key] = full
                st["by_abspath"][full] = key
                added += 1
            st["names"].setdefault(full, name)
            rp = _raw_parts(st.get("roots_real") or [], full)
            entry = _file_entry(key, full, base, st["names"].get(full) or name,
                                st.get("roots_real"),
                                force_download_html=bool(st.get("force_download_html")),
                                st=st, stat_result=stat_result, raw_parts=rp)
            st["raw_map"].setdefault(entry["k2"], key)
            st["file_meta"][full] = {
                "root": rp[0], "rel": rp[1], "alias": rp[2],
                "size": int(stat_result.st_size),
                "mt": float(stat_result.st_mtime),
                "mt_ns": int(stat_result.st_mtime_ns),
            }
            entries.append((key, full, entry))
        return entries, added


def _editable_file(st, path, root=None):
    """该文件在**当前模式**下是否可编辑（服务模式 + 可编辑扩展名 + 非只读根）。

    预览模式（serve）没有会话/CSRF、按设计只读，故一律 False；页面与 `/ls`、`/refresh`
    共用这一判据，避免两处各写一份而漂移。已知 root 时不再重算 `_raw_parts`。
    """
    if not st.get("service"):
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext not in _EDIT_EXTS:
        return False
    if root is None:
        root = _raw_parts(st.get("roots_real") or [], path)[0]
    return bool(root and not (st.get("root_read_only") or {}).get(root))


def _renamable_file(st, path, root=None):
    """该文件在当前模式下可否重命名（服务模式 + 非只读根；不限扩展名）。

    预览头点文件名改名只对可写根开放；分享/`serve`/只读根不显示入口。
    """
    if not st.get("service"):
        return False
    if root is None:
        root = _raw_parts(st.get("roots_real") or [], path)[0]
    return bool(root and not (st.get("root_read_only") or {}).get(root))


def _client_files(st):
    """当前仍在磁盘上的文件条目（只带页面需要的字段；预览与服务共用）。"""
    base = _state_base(st)
    names = st.get("names") or {}
    roots_real = st.get("roots_real") or []
    meta = st.get("file_meta") or {}
    out = []
    for key, path in st["files"].items():
        # 每文件只 stat 一次（删除即时收敛）；root/rel/alias 用扫描缓存。
        try:
            stat_result = os.stat(path)
        except OSError:
            continue
        if not stat.S_ISREG(stat_result.st_mode):
            continue
        m = meta.get(path)
        rp = (m["root"], m["rel"], m["alias"]) if m else None
        e = _file_entry(key, path, base, names.get(path), roots_real,
                        force_download_html=bool(st.get("force_download_html")),
                        st=st, stat_result=stat_result, raw_parts=rp)
        item = {k: e[k] for k in ("n", "k", "u", "d", "t", "s", "mt", "p", "dir")}
        # 文本条目带 raw 基址（Markdown 相对图片/链接）；HTML/SVG 带 tx（源码视图）。
        if e["t"] == "txt":
            item["rb"] = e["rb"]
        if e.get("tx"):
            item["tx"] = 1
        if e.get("pv"):
            item["pv"] = e["pv"]
        if e.get("pvn"):
            item["pvn"] = e["pvn"]
        root = m["root"] if m else _raw_parts(roots_real, path)[0]
        if _editable_file(st, path, root=root):
            item["w"] = 1
        if _renamable_file(st, path, root=root):
            item["rn"] = 1                 # 预览头点击改名的入口
        out.append(item)
    return out


def _zip_compress_type(path):
    """批量下载里单个条目的压缩方式。

    只对**文本类**用 `ZIP_DEFLATED`（含无扩展名但头部无 NUL 的嗅探文本，同），其余一律
    `ZIP_STORED`：ROM/视频/图片/归档本身已压缩或致密，deflate 收益≈0 却要白烧 CPU。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in _ZIP_TEXT_EXTS:
        return zipfile.ZIP_DEFLATED
    if not ext and _sniff_text(path):
        return zipfile.ZIP_DEFLATED
    return zipfile.ZIP_STORED


# 文件夹打包下载的安全边界。页面分页只是显示，不构成递归上限；缓存目录
# （node_modules/venv 等）可以远超一页，所以必须在服务端收集阶段设硬边界。
_ZIP_MAX_FILES = 10000
_ZIP_MAX_DIRS = 20000
_ZIP_MAX_BYTES = 10 * 1024 ** 3
_ZIP_WARN_FILES = 1000
_ZIP_WARN_BYTES = 2 * 1024 ** 3
_ZIP_MAX_DEPTH = 32
_ZIP_LOCK = threading.Lock()          # 同一时间只跑一个实际打包，防多标签/连点叠 IO
_ZIP_PLAN_TTL = 120                   # plan 结果缓存：提交时不再重走目录，下载能立刻开始
_ZIP_PLAN_MAX = 4
_ZIP_PLANS = {}
_ZIP_PLANS_LOCK = threading.Lock()


# 服务模式 HTML/SVG 的沙箱预览。CSP sandbox 与 iframe sandbox 双保险；
# connect/form/base/frame/object 全部关掉，脚本仍可执行但拿不到父页/cookie。
_PV_CSP = (
    "sandbox allow-scripts; default-src 'self' data: blob:; "
    "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; "
    "media-src 'self' data: blob:; connect-src 'none'; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'"
)
# 按需联网版 CSP。sandbox / frame / object / base / form 一律不动，只放开子资源
# 与 connect-src；脚本仍在 opaque origin，读不到父页/cookie。
_PV_CSP_ONLINE = (
    "sandbox allow-scripts; default-src 'self' https: http: data: blob:; "
    "script-src 'self' 'unsafe-inline' https: http:; "
    "style-src 'self' 'unsafe-inline' https: http:; "
    "img-src 'self' https: http: data: blob:; font-src 'self' https: http: data:; "
    "media-src 'self' https: http: data: blob:; "
    "connect-src 'self' https: http: ws: wss:; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'"
)
_PV_TTL = 3600                       # 预览 URL 的 capability 有效期；刷新页面换新 token
# 0.41.1：/pv 的类型白名单。文档本身只放行 html/htm/svg；
# 同目录的**静态资源**放行（承诺 `./app.js`、`./pic.png` 可用），
# 但 `.txt/.md/.json/.pdf` 等数据/文档类型不放行——它们不该经由预览 capability 外泄。
_PV_DOC_EXTS = {".html", ".htm", ".svg"}
_PV_ASSET_EXTS = {
    ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".ico", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".flac",
    ".mp4", ".m4v", ".webm", ".ogv",
}


def _pv_request_allowed(signed_rel, req_rel):
    """0.41.1：请求的 rel 是否被签发时的 rel 覆盖（文件本身或同目录静态资源）。"""
    if req_rel == signed_rel:
        return os.path.splitext(req_rel)[1].lower() in _PV_DOC_EXTS
    if os.path.dirname(req_rel) != os.path.dirname(signed_rel):
        return False
    return os.path.splitext(req_rel)[1].lower() in _PV_ASSET_EXTS


def _pv_token(st, alias, rel, net=False):
    """.41.1：给**单个文件**签发只读预览 token（沙箱 iframe 不带 cookie）。

     net 位进签名：`pv`（离线）与 `pvn`（联网）是两个独立 capability，URL 里
    改参数无法把离线 token 变成联网 token。0.41.1 起把根内相对路径也签进 HMAC：
    旧版只绑根别名，泄漏一个 `/pv` URL 即可读同根任意已发布文件；现在只能读该文件
    本身（同目录静态资源由调用方按白名单另行放行，见 `_serve_asset`）。
    """
    secret = st.get("pv_secret")
    if not secret or not alias or not rel:
        return ""
    exp = int(time.time()) + _PV_TTL
    flag = 1 if net else 0
    rel_b64 = base64.urlsafe_b64encode(rel.encode("utf-8")).decode("ascii").rstrip("=")
    msg = ("%s\0%s\0%d\0%d" % (alias, rel, flag, exp)).encode("utf-8")
    sig = hmac.new(secret, msg, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return "%d.%d.%s.%s" % (exp, flag, rel_b64, sig_b64)


def _pv_verify(st, token, sub):
    """校验 token；成功返回 `(根别名, 签发时的根内相对路径, net)`，失败返回 None。

    token 自带 rel（`exp.flag.<rel_b64>.<sig>`），调用方拿它和**请求**的 rel 比对：
    相等才算文件本身；同目录静态资源由 `_pv_request_allowed()` 另行放行。
    """
    secret = st.get("pv_secret")
    if not secret or not token or not sub:
        return None
    alias, _sep, _req_rel = sub.partition("/")
    if not alias:
        return None
    try:
        exp_s, flag_s, rel_s, sig_s = token.split(".", 3)
        exp = int(exp_s)
        flag = 1 if flag_s == "1" else 0
        rel = base64.urlsafe_b64decode(rel_s + "=" * (-len(rel_s) % 4)).decode("utf-8")
    except (TypeError, ValueError, UnicodeDecodeError):
        return None
    if not rel or exp < time.time():
        return None
    try:
        sig = base64.urlsafe_b64decode(sig_s + "=" * (-len(sig_s) % 4))
    except (TypeError, ValueError):
        return None
    expected = hmac.new(secret, ("%s\0%s\0%d\0%d" % (alias, rel, flag, exp)).encode("utf-8"),
                        hashlib.sha256).digest()
    return (alias, rel, bool(flag)) if hmac.compare_digest(sig, expected) else None


def _zip_arcnames(st, paths):
    """批量下载的归档内条目名：**默认根内相对路径**，重名才带根别名。

    - 全部不重名 → 直接用根内相对路径（`sub/a.png`，与磁盘同构、最可读）；
    - 出现重名（多个服务根下的同一相对路径）→ 加根别名前缀（`r1/sub/a.png`）——别名由
      `_raw_parts` 按根顺序给出，保证互不遮蔽；
    - 极端情况下仍撞名（无归属根的 basename 相撞）→ 追加 ` (N)`，**绝不静默覆盖**。

    条目名只由服务端的**服务根 + 白名单路径**算出，客户端注入不了 `..`。
    """
    roots_real = st.get("roots_real") or []
    rels = []
    for p in paths:
        _root, rel, alias = _raw_parts(roots_real, p)
        rels.append((rel.replace("\\", "/").lstrip("/"), alias))
    if len({r for r, _a in rels}) == len(rels):
        cand = [r for r, _a in rels]
    else:
        cand = [((a + "/" + r) if a else r) for r, a in rels]
    seen, out = {}, []
    for name in cand:
        if name in seen:
            seen[name] += 1
            out.append("%s (%d)" % (name, seen[name]))
        else:
            seen[name] = 1
            out.append(name)
    return out


def _zip_filename(st):
    """批量下载的归档名：`<预览根名|peek>-<时间戳>.zip`。

    根名可能是中文：只清掉控制字符与路径分隔符（防响应头注入/路径歧义），**保留非 ASCII**——
    响应头与 `/dl` 同款（ASCII 回退名 + RFC5987 `filename*`），浏览器拿到的是可读名字。
    """
    roots = st.get("roots") or []
    base = os.path.basename(roots[0].rstrip("/")) if len(roots) == 1 and roots[0] else ""
    base = re.sub(r"[\x00-\x1f\x7f/\\\"]", "", base or "").strip() or "peek"
    return "%s-%s.zip" % (base, time.strftime("%Y%m%d-%H%M"))


def _zip_dir_path(st, dir_id):
    """目录 id → 真实路径；只认已发布目录 + 归属根 + 非软链目录。"""
    if not isinstance(dir_id, str):
        return None
    path = (st.get("dir_paths") or {}).get(dir_id)
    if not path:
        return None
    try:
        real = os.path.realpath(path)
    except OSError:
        return None
    if os.path.islink(path) or not os.path.isdir(real):
        return None
    if not _within_roots(real, st.get("roots_real") or []):
        return None
    return real


def _zip_collect(st, keys, dir_ids):
    """把文件 key 与目录 id 展开成去重文件列表 + 空目录列表。

    返回 `files/count/bytes/empty_dirs/skipped/too_many/too_big`。递归只读、不跟随
    软链、跳过隐藏项与 `.trash`；到硬上限立即停止，由调用方决定 413。
    """
    roots_real = st.get("roots_real") or []
    known = st.get("files") or {}
    files, seen = [], set()
    empty_dirs, seen_dirs = [], set()
    total = 0
    skipped = 0
    dirs_seen = 0
    too_many = too_big = False

    def add_file(path):
        nonlocal total, skipped, too_many, too_big
        if too_many or too_big:
            return
        if os.path.islink(path):
            skipped += 1
            return
        try:
            real = os.path.realpath(path)
            if not os.path.isfile(real):
                return
            size = os.path.getsize(real)
        except OSError:
            skipped += 1
            return
        if not _within_roots(real, roots_real) or real in seen:
            return
        if len(files) >= _ZIP_MAX_FILES:
            too_many = True
            return
        if total + size > _ZIP_MAX_BYTES:
            too_big = True
            return
        seen.add(real)
        files.append(real)
        total += size

    for key in keys:
        if isinstance(key, str):
            path = known.get(key)
            if path:
                add_file(path)
    for dir_id in dir_ids:
        path = _zip_dir_path(st, dir_id)
        if not path or path in seen_dirs:
            continue
        seen_dirs.add(path)
        before = len(files)
        stack = [(path, 0)]
        while stack and not (too_many or too_big):
            cur, depth = stack.pop()
            dirs_seen += 1
            if dirs_seen > _ZIP_MAX_DIRS:
                too_many = True
                break
            if depth > _ZIP_MAX_DEPTH:
                skipped += 1
                continue
            try:
                with os.scandir(cur) as scan:
                    entries = sorted(scan, key=lambda item: item.name)
            except OSError:
                skipped += 1
                continue
            for entry in entries:
                if too_many or too_big:
                    break
                name = entry.name
                if name.startswith(".") or name == ".trash":
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append((entry.path, depth + 1))
                    elif entry.is_file(follow_symlinks=False):
                        add_file(entry.path)
                except OSError:
                    skipped += 1
        if len(files) == before and not (too_many or too_big):
            empty_dirs.append(path)
    return {"files": files, "count": len(files), "bytes": total,
            "empty_dirs": empty_dirs, "skipped": skipped,
            "too_many": too_many, "too_big": too_big}


def _zip_dir_arcnames(st, dir_paths, file_names):
    """空目录的归档条目名（尾随 `/`），与文件条目一起去重。"""
    roots_real = st.get("roots_real") or []
    seen = set(file_names)
    out = []
    for path in dir_paths:
        _root, rel, alias = _raw_parts(roots_real, path)
        rel = (rel or "").replace("\\", "/").strip("/")
        if not rel:
            rel = os.path.basename(path) or "root"
        name = rel + "/"
        if name in seen and alias:
            name = alias + "/" + rel + "/"
        n = 2
        while name in seen:
            name = "%s (%d)/" % (rel, n)
            n += 1
        seen.add(name)
        out.append(name)
    return out


def _zip_session_id(st):
    """把 plan 绑定到当前会话（CSRF 每 session 唯一，且不在 URL 里）。"""
    return hashlib.sha256((st.get("csrf") or "").encode("utf-8")).hexdigest()


def _zip_open_checked(st, path):
    """/打包前复查路径；软链/非普通文件/根外一律返回 None。

    plan 只存 realpath，plan 有效期内路径可被替换成软链/FIFO；这里在 open 前
    重新 lstat + realpath 归属校验，并用 O_NOFOLLOW|O_NONBLOCK 兜底，避免读根外
    文件或阻塞全局 _ZIP_LOCK。
    """
    try:
        if os.path.islink(path):
            return None
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            return None
        real = os.path.realpath(path)
        roots = st.get("roots_real") or []
        if roots:
            if not _within_roots(real, roots):
                return None
        elif path not in set((st.get("files") or {}).values()):
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                return None
            return os.fdopen(fd, "rb")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
    except OSError:
        return None


def _zip_plan_store(st, picked, dir_entries):
    """暂存 plan 结果（含服务端算好的路径），提交时直接流式发送，避免二次遍历。"""
    now = time.time()
    with _ZIP_PLANS_LOCK:
        for key in [k for k, v in _ZIP_PLANS.items() if v["expires"] <= now]:
            _ZIP_PLANS.pop(key, None)
        while len(_ZIP_PLANS) >= _ZIP_PLAN_MAX:
            oldest = min(_ZIP_PLANS, key=lambda key: _ZIP_PLANS[key]["created"])
            _ZIP_PLANS.pop(oldest, None)
        pid = secrets.token_urlsafe(18)
        _ZIP_PLANS[pid] = {"files": list(picked["files"]), "dirs": list(dir_entries),
                           "count": picked["count"], "bytes": picked["bytes"],
                           "skipped": picked["skipped"], "sid": _zip_session_id(st),
                           "created": now, "expires": now + _ZIP_PLAN_TTL}
    return pid


def _zip_plan_take(st, pid):
    """取出并作废 plan；过期/不属于当前会话/不存在都返回 None。"""
    if not isinstance(pid, str) or not pid:
        return None
    now = time.time()
    with _ZIP_PLANS_LOCK:
        entry = _ZIP_PLANS.pop(pid, None)
    if not entry or entry["expires"] <= now:
        return None
    if not hmac.compare_digest(entry["sid"], _zip_session_id(st)):
        return None
    return entry


def _zip_limit_error(picked):
    """把收集结果翻成用户可读的 413 文案；未超限返回 None。"""
    if picked["too_big"]:
        return "目录过大：超过 10 GiB，请缩小选择范围"
    if picked["too_many"] and picked["count"] >= _ZIP_MAX_FILES:
        return "目录过大：超过 10000 个文件，请缩小选择范围"
    if picked["too_many"]:
        return "目录过大：目录数量超过上限，请缩小选择范围"
    return None


def _is_ssh_session():
    """SSH 会话判定：SSH_CONNECTION（sshd/dropbear 均设置）或 SSH_TTY。"""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def _usable_tunnel_addr(ip):
    """该地址能否作为 ssh 转发目标：排除回环/链路本地/未指定/组播/保留。

    与 `_usable_lan_ip` 的差别：这里**不排除公网地址**——正相反，公网/VPS 地址才是
    `ssh -L` 的主场景；而被排除的是"转发过去也没有意义"的回环（含 `::1`）与
    "客户端不可能路由到"的链路本地/未指定。
    """
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)


def _ssh_connection_addr():
    """从 `SSH_CONNECTION` 取**服务端地址**（第 3 字段）——ssh 转发目标的首选。

    格式 `<客户端IP> <客户端端口> <服务端IP> <服务端端口>`（未知字段为 `UNKNOWN`）。
    取第 3 字段的理由：它是**客户端当初连通的那个地址**，必然可达；而本机网卡探测
    在"公网进、NIC 只有私网"（云主机 / 1:1 NAT / 容器，见  边界）时会给出一个
    客户端根本够不到的地址。第 1 字段是客户端地址，对"连回来"没有意义，故不用。

    **`SSH_CONNECTION` 是不可信输入**（由环境注入，可被设成任意串），故这里只接受
    严格合法的 IP；任何异常/非法/回环/`UNKNOWN` 一律返回 None——调用方回退网卡探测。
    永不抛异常。
    """
    raw = os.environ.get("SSH_CONNECTION", "")
    if not raw.strip():
        return None
    parts = raw.split()
    cand = parts[2] if len(parts) >= 3 else ""
    if cand and _usable_tunnel_addr(cand):
        return cand
    return None


def _ssh_connection_port():
    """从 `SSH_CONNECTION` 取**客户端源端口**（第 2 字段，非 sshd 监听端口）。

    只是给客户端 `-p` 补一条可选提示——sshd 的监听端口从环境里拿不到。
    非法/未知 → None。
    """
    parts = os.environ.get("SSH_CONNECTION", "").split()
    if len(parts) < 2:
        return None
    try:
        port = int(parts[1])
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _suggested_login_user():
    """隧道命令里建议的登录名：`SUDO_USER` → `getpass.getuser()` → `$USER`。

    **为什么不用 `whoami`**（实测否决）：`whoami` 回答"进程有效 UID 叫什么"，而这里是
    "你当初用哪个账号 SSH 登进来的"——`user` 登入后 `sudo peek` 时 `whoami` 给 **root**、
    `SUDO_USER` 给 **user**（`getpass` 也跟着 `USER=root` 走），两者在 `sudo`/服务账号下
    **必然分叉**；且外部命令还要吃"缺命令优雅降级"与 **PATH 劫持**（输出直接进一条给人
    复制执行的命令）两条纪律。故这里纯 stdlib、零子进程。

    返回值只放宽到 shell 安全字符集（`[A-Za-z0-9._-]`，不以 `-` 开头）：它会被拼进一条
    **用户会直接执行**的命令，域/反斜杠账号名宁可退回 None（命令仍打印，冒号前留空由用户补），
    也不冒险拼出可被 shell 解析成别的东西的串。定位是**建议值**，必要时用户改一个词。
    """
    name = ""
    if hasattr(os, "getuid") and os.getuid() != 0:
        name = os.environ.get("SUDO_USER", "").strip()
    if not name:
        try:
            name = (getpass.getuser() or "").strip()
        except (ImportError, KeyError, OSError):
            name = ""
    if not name:
        name = os.environ.get("USER", "").strip()
    if not re.match(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$", name):
        return None
    return name


def _tunnel_hint(bind_host, addr, user, port, token=""):
    """服务端侧能拼出的 `ssh -L` 转发命令；不适用时返回 None。

    只在"**绑定回环**、且能确定一个非回环地址"时给——那正是浏览器在本机、而服务在
    远端/回环的场景（SSH×非私网 / 探测失败 / NAT 主机）。局域网直连（`0.0.0.0` + 私网）
    与本机会话**不给**：前者的 URL 已经直接可达，后者浏览器就在同一台机器（避免噪音、
    不与既有提示抢注意力）。

    命令里的两个刻意选择：
    - 端口用**真实随机端口**（`<port>`），不是模板值；
    - `-o ExitOnForwardFailure=yes`：客户端那个监听口被占时 ssh **立刻失败**，而不是
      "登录成功却没转发"——那会又造出一条"看着像可用"的假链接（本项目已踩过同类）。
    `user` 为 None 时冒号前留空（`@addr` 仍合法、可执行，用户补一个词即可）。
    """
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if not (0 < port < 65536):
        return None
    if (bind_host or "") not in ("127.0.0.1", "::1", "localhost"):
        return None
    if not addr or not _usable_tunnel_addr(addr):
        return None
    cmd = ("ssh -N -o ExitOnForwardFailure=yes -L %d:localhost:%d %s@%s"
           % (port, port, user or "", addr))
    if token:
        cmd += "   # 然后浏览器打开 http://127.0.0.1:%d/%s/" % (port, token)
    port_hint = _ssh_connection_port()
    if port_hint and port_hint != 22:
        cmd += "（若 sshd 非 22 端口，自行加 -p：本次 SSH 客户端源端口 %d 仅供参考）" % port_hint
    return cmd


def _resolve_serve_port(explicit=None):
    """监听端口：`--port` > `PEEK_PORT` > 0（内核在系统临时端口范围内分配）。

    **越界/非数字一律报错，绝不静默退回随机口**：静默换口会让云安全组那类"按端口放行"
    的规则再次悄悄失效——那正是本能力要消灭的失败模式。故这里与 `_resolve_preview_host`
    的"尽力而为、永不抛"**刻意相反**：端口是用户显式意图，模糊不得。

    0 是合法值（= 交给内核，行为同旧版）；范围 1–65535。无效显式值（TypeError/非法
    字符串/空白）同样报错，不做猜测。
    """
    raw = explicit if explicit is not None else PEEK_PORT
    try:
        port = int(raw)
    except (TypeError, ValueError):
        raise ValueError("无效端口: %r（应为 1-65535 的整数，或 0=自动分配）" % (raw,))
    if port != 0 and not (1 <= port <= 65535):
        raise ValueError("无效端口: %s（应为 1-65535，或 0=自动分配）" % port)
    return port


def _bind_error_detail(host, port, exc):
    """监听失败的可操作文案：别让用户面对裸 `Address already in use` 去猜。

    三种最常见病因分开说：端口被占（固定口下**必须**点明"可能是另一个 peek 实例"）、
    地址不属于本机（云主机公网 IP 不在网卡上的典型报错，见）、其余原样回传。
    """
    detail = " %s" % (exc or "")
    if getattr(exc, "errno", None) == errno.EADDRINUSE:
        return ("端口 %s 已被占用（可能是另一个 peek 实例，或其他服务占用了该端口）——"
                "换一个 --port，或先 `peekserver close --all`" % port)
    if getattr(exc, "errno", None) == errno.EADDRNOTAVAIL:
        return ("地址 %s 不属于本机（云主机的公网 IP 常不在网卡上，见 README「云主机」）%s"
                % (host, detail))
    return detail.strip()


def _resolve_preview_host(explicit=None):
    """预览监听地址解析：显式参数 > PEEK_HOST env > SSH×私网 → 0.0.0.0 > 127.0.0.1。

    - explicit：调用方显式指定（AI 工具 host 参数 / ds -P --host）——永远最高优先；
    - env：PEEK_HOST 已设置（shell profile 钉死机器策略）→ 直接采用；
    - SSH 会话 × 默认路由私网 IP → 0.0.0.0：无头盒子的主场景（本机无浏览器、
      暴露面=局域网），返回的 URL 即局域网地址——**打印即披露**，不存在暗地暴露；
    - 其余（本机会话有浏览器不需要 / 公网 IP VPS 不安全 / 探测失败）→ 127.0.0.1（最小暴露）。

    已知误判（文档写明，env/旗标兜底）：云上 1:1 NAT（网卡私网实际半公开 VPC）
    会判"私网"；多宿主只按默认路由判。永不抛异常。
    """
    if explicit:
        if not isinstance(explicit, str) or not explicit.strip():
            return explicit  # 非字符串/空白显式值：原样交回调用方类型校验（保留无效监听地址报错）
        return explicit.strip()
    if os.environ.get("PEEK_HOST"):
        return os.environ["PEEK_HOST"].strip()
    if _is_ssh_session():
        ip = _detect_lan_ip()
        if ip:
            try:
                if not ipaddress.ip_address(ip).is_private:
                    return PEEK_HOST  # 公网 IP（VPS 类）：回环保守
                return "0.0.0.0"
            except ValueError:
                pass  # 非法 IP 形态：保守回环
    return PEEK_HOST


def _fmt_ttl_left(seconds):
    """剩余秒数 → mm:ss（≥1 小时为 h:mm:ss）；页面 TTL 倒计时初值。"""
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def _json_for_script(obj):
    """内联 <script> 用的 JSON（B46，评审）。

    `json.dumps` 不转义 `<`/`>`/`&`——目录里一个名为
    `a</script><script>…</script>` 的文件就能闭合模板里的 `<script>` 标签并注入
    JS（可读走 URL 里的 token 并外发预览文件），与"固定模板防 XSS"的承诺相反。
    这里把三个字符转成 \\u 形式（JSON 与 JS 字符串字面量都合法）。
    """
    return (json.dumps(obj, ensure_ascii=True)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))


class _BodyError(Exception):
    """请求体不可读/超限：带可直接回给客户端的 HTTP 状态码。"""

    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


class _PreviewHandler(http.server.BaseHTTPRequestHandler):
    """预览请求处理器：仅 GET；路径必须带随机 token 前缀；只放行白名单文件。

    路由：`/` 索引页、`/f/<键>` 文件本体、`/raw/<根内相对路径>`（HTML 相对引用）、
    `/dl/<键>` 下载、`/ls/<目录id>` 按需展开；
    **单文件模式**：HTML/SVG 任意子路径裸 serve 该文件（页内相对引用
    仍走 `raw/`），视频/音频走裸播放页。
    """

    server_version = "peekserver"
    # 连接级读超时；`_ServiceHandler` 继承。设 `httpd.timeout` 对
    # `serve_forever` 无效（标准库明确忽略），必须由 handler 自己设。
    timeout = _HTTP_TIMEOUT
    state = None  # 由 _PreviewServer.start 注入：(token, single, files, ttl_note)

    def version_string(self):
        # 不把 sys_version（Python/3.x）拼进 Server 头。
        return "peekserver"

    def _send_json(self, payload, status=200, extra=None):
        self._send_bytes(json.dumps(payload).encode("utf-8"), "application/json",
                         status=status, extra=extra)

    def _read_body(self, limit, allow_empty=False):
        """读原始请求体：拒绝负数/缺失/超限，避免 `read(-1)` 无上限累积。

        `BufferedReader.read(-1)` 会一直读到连接 EOF；客户端持续发数据即可把内存吃满。
        所有读原始 body 的入口都必须先走这里（登录/zip/logout）。
        """
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            raise _BodyError(400, "Content-Length 无效")
        if length < 0 or (length == 0 and not allow_empty):
            raise _BodyError(400, "请求为空")
        if length > limit:
            raise _BodyError(413, "请求过大")
        try:
            return self.rfile.read(length) if length else b""
        except OSError:
            raise _BodyError(400, "请求读取失败")

    def _state(self):
        """请求级状态优先（服务模式注入了 session/csrf），否则用进程级预览状态。"""
        return getattr(self, "_request_state", None) or type(self).state

    def do_GET(self):
        #：客户端会把非 ASCII 文件名 percent 编码（1-示例图片.png →
        # 1-%E7%A4%BA…png），未解码查白名单键必 404（中文路径真机暴露）。
        # 整路径解码后再路由；键仍白名单查表，解码拼出的 %2F 等注入串自然不命中。
        self.path = _unquote(self.path)
        st = self._state()
        prefix = _state_prefix(st) if st is not None else None
        if st is None or not prefix or not self.path.startswith(prefix):
            self.send_error(404)  # token/前缀错 / 服务已关闭 → 一律 404（不泄露存在性）
            return
        rel = self.path[len(prefix):].split("?", 1)[0]  # 剥前缀并去掉 query
        if st["single"] is not None and rel == "":
            # **单文件模式**：URL 本身就是那个产物，不包画廊壳。
            # - HTML/SVG：原样渲染 + 注入悬浮 TTL 胶囊（`_serve_single_page`）；
            # - 视频/音频：**裸播放页**（`_serve_media_page`，与"单个 HTML 就是那个
            #   页面"同机理；单文件媒体不必先进画廊再点灯箱）。
            # 只认**空 rel**：`f/`、`dl/`、`raw/` 等带前缀的请求仍走下方通用路由——
            # 否则播放器的 `/f/<键>` 与下载 `/dl/<键>` 会被这个分支吞掉（实测：
            # 单文件媒体页里 Range 拿到 200 全文、下载不带 Content-Disposition）。
            if st.get("single_media"):
                self._serve_media_page(st, st["single"])
            else:
                self._serve_single_page(st, st["single"])
            return
        if rel == "watch" and not st.get("service"):
            self._handle_watch(st)
            return
        if self._serve_asset(st, rel):
            return
        if st["single"] is not None:
            # 单 HTML/SVG 的非资产请求：浏览器按"等价本地打开该文件"渲染（该模式的主
            # 语义）。但**看起来像文件**的请求（末段带扩展名，或 f/dl/raw
            # 前缀）若没在上方命中，先按白名单 `raw` 表补查一次（页内相对引用
            # `src="a.png"` 被浏览器解析成 `/<token>/a.png`，此前恒 404——真机
            # `naturalWidth=0`）；仍未命中才如实 404——否则 `f/9-nope.png` 会回一页
            # HTML，相对引用打错字时看到的是页面而不是"文件不存在"。
            tail = rel.rstrip("/").rsplit("/", 1)[-1]
            if not ("." in tail or rel.startswith(("f/", "dl/", "raw/"))):
                self._serve_single_page(st, st["single"])
                return
            target = self._single_relative_file(st, rel)
            if target is not None:
                self._serve_file(target)
                return
            self.send_error(404)
            return
        if rel == "":
            self._serve_index(st)
            return
        if rel.startswith("ls/"):
            #  按需展开一层：客户端只传**服务端发布过的目录 id**，路径永不来自客户端
            self._handle_ls(st, rel[3:])
            return
        self.send_error(404)

    @staticmethod
    def _single_relative_file(st, rel):
        """单文件模式下把"页内相对引用"解析回白名单文件。

        文档在 `/<token>/` 提供，浏览器把 `src="a.png"` 解析成 `/<token>/a.png`，故以
        **锚点所在服务根**为基准：先按 `<根别名>/<相对路径>` 精确查 `raw_map`（子目录里的
        HTML 也能命中 `r1/sub/a.png`），再退回 `_raw_lookup` 的"裸文件名唯一命中"兼容
        口径。查表未命中返回 None（调用方 404）。

        **路径永不用于拼磁盘路径**——仍是白名单查表（与 `raw/` 路由同一张表），`..`
        既不在表键里、也被 `_raw_lookup` 显式拒绝，故无穿越面。
        """
        raw_map = st.get("raw_map") or {}
        if not raw_map:
            return None
        key = None
        _root, _rel, alias = _raw_parts(st.get("roots_real") or [], st.get("single"))
        if alias:
            key = raw_map.get(_raw_key(alias, rel))
        if key is None:
            key = _raw_lookup(raw_map, rel, st.get("raw_aliases") or ())
        return (st.get("files") or {}).get(key) if key else None

    def _serve_asset(self, st, rel):
        """文件类路由（`raw/`、`dl/`、`f/`）：命中即已响应并返回 True。

        **单文件与多文件模式共用**：单文件模式的主 URL 只是"页面本身"，播放器的
        `/f/<键>`、下载的 `/dl/<键>`、页内相对引用的 `/raw/…` 都必须走这里——
        旧版把这些一起吞进单文件分支，导致媒体页的 Range 请求拿到 200 全文。
        白名单语义不变：一律查表，未收录即落到 False → 调用方 404。
        """
        if rel.startswith("pv/"):
            # 沙箱预览命名空间。iframe 不带 cookie，故用短 TTL 的签名 token
            # 认证；0.41.1 起 token 绑定**单个文件**，只额外放行同目录静态资源。
            if st.get("service"):
                token, _sep, sub = rel[3:].partition("/")
                req_alias, _sep2, req_rel = sub.partition("/")
                verified = _pv_verify(st, token, sub)
                if verified:
                    alias, signed_rel, net = verified
                    base_name = req_rel.rsplit("/", 1)[-1]
                    same_dir = os.path.dirname(req_rel) == os.path.dirname(signed_rel)
                    if same_dir and base_name == "__peek.css":
                        # 工具页的 token/reset 样式（与 helper 一样是虚拟资源）。
                        self._send_bytes(_TOOL_CSS.encode("utf-8"),
                                         "text/css; charset=utf-8",
                                         extra={"Cache-Control": "no-store",
                                                "X-Content-Type-Options": "nosniff",
                                                "Cross-Origin-Resource-Policy": "cross-origin"})
                        return True
                    if req_alias == alias and _pv_request_allowed(signed_rel, req_rel):
                        # 只认精确键。`_raw_lookup` 的 basename 兜底会让根直属
                        # 页面的 token 命中子目录里的同名唯一资产，突破“单文件 +
                        # 同目录资源”的 capability 边界；合法请求本来就有精确键。
                        key = (st.get("raw_map") or {}).get(sub)
                        target = st["files"].get(key) if key else None
                        if target is not None and _cached_target_ok(st, target):
                            _root, _rel, target_alias = _raw_parts(
                                st.get("roots_real") or [], target)
                            if target_alias == alias:
                                self._serve_file(target, preview=True, net=net)
                                return True
        if rel.startswith("raw/"):
            # /根内相对路径命名空间——自引用 HTML（相对引用兄弟文件）在
            # token 空间解析命中；未收录文件仍 404（白名单语义不变、零遍历面）。
            key = _raw_lookup(st.get("raw_map"), rel[4:], st.get("raw_aliases") or ())
            target = st["files"].get(key) if key else None
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=_force_download_html(st, target))
                return True
        if rel.startswith("dl/"):
            #  文件管理器：下载路由 → Content-Disposition: attachment
            target = st["files"].get(rel[3:])
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=True)
                return True
        if rel.startswith("f/"):
            target = st["files"].get(rel[2:])
            if target is not None and _cached_target_ok(st, target):
                self._serve_file(target, download=_force_download_html(st, target))
                return True
        return False

    #  http.server 自带能力物尽其用：HEAD 与 GET 同头、无 body
    # （_send_bytes 已按 command != "HEAD" 跳 body）
    do_HEAD = do_GET

    def do_POST(self):
        """预览模式写路由：refresh / zip / close（marks 已退役）。"""
        # 不要预解码整条 path；query 由各 handler 的 _parse_qs 单次解码，
        # 否则 ?path= 会被解码两次（`+`/`&`/字面 %XX 造成文件名错位）。
        st = self._state()
        prefix = _state_prefix(st) if st is not None else None
        if st is None or not prefix or not self.path.startswith(prefix):
            self.send_error(404)
            return
        rel = self.path[len(prefix):].split("?", 1)[0]
        if rel == "refresh":
            # 重新扫描服务根，把新增文件登记进白名单并回报完整索引
            # （非破坏性：只动白名单与状态文件，不碰被预览的文件）
            self._handle_refresh(st)
            return
        if rel == "zip":
            #  批量下载：只读——把选中的白名单文件打包成 zip 流式发回（不改任何状态）
            self._handle_zip(st)
            return
        if rel == "close":
            self._handle_close(st)
            return
        if rel == "upload":
            self._handle_upload(st)
            return
        self.send_error(404)

    def _register_files(self, st, paths):
        """把一批真实路径登记进白名单（模块函数 `_register_files` 的 handler 包装）。"""
        return _register_files(st, paths, no_symlink=bool(st.get("no_symlink")))

    def _client_files(self, st):
        """当前仍在磁盘上的文件条目（模块函数 `_client_files` 的 handler 包装）。"""
        return _client_files(st)

    def _handle_upload(self, st):
        """临时收发箱的上传（token 即凭据，无登录/CSRF）。

        `?path=a/b.txt` 保留目录结构；不带 path 则平铺唯一命名。默认不覆盖，
        `--overwrite` 才用 os.replace 覆盖同名文件。不接收隐藏路径/软链外跳。
        """
        if not st.get("upload"):
            self.send_error(404)
            return
        target = st.get("upload_dir") or ""
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length"},
                            status=411)
            return
        boundary = _upload_boundary(self.headers.get("Content-Type", ""))
        if boundary is None:
            self._send_json({"success": False, "error": "需要 multipart/form-data"},
                            status=400)
            return
        tmp = None
        try:
            rel = _serve_upload_rel(self.path.partition("?")[2])
            count = int(st.get("upload_count") or 0)
            if count >= _SERVE_UPLOAD_MAX_FILES:
                raise _UploadError(413, "文件数已达上限（%d）"
                                   % _SERVE_UPLOAD_MAX_FILES)
            free = shutil.disk_usage(target).free
            if length > max(0, free - _SERVE_UPLOAD_RESERVE):
                raise _UploadError(507, "磁盘空间不足")
            tmp, original, size = _upload_receive(
                _ContentLengthReader(self.rfile, length), boundary, target,
                max_bytes=length)
            if rel is None:
                dest = _serve_upload_unique(tmp, target, original)
                tmp = None
                is_new = True
            else:
                final = _upload_sanitize_name(rel[-1])
                dest = os.path.join(target, *rel[:-1], final)
                parent = os.path.dirname(dest)
                # 先拒绝已有软链/非目录段，再建目录——避免 os.makedirs 顺着
                # 目标目录内的软链在根外建目录（建完再 realpath 检查已经太晚）。
                cur = target
                for seg in rel[:-1]:
                    cur = os.path.join(cur, seg)
                    if os.path.islink(cur):
                        raise _UploadError(400, "路径含软链")
                    if os.path.exists(cur) and not os.path.isdir(cur):
                        raise _UploadError(400, "路径含非目录")
                os.makedirs(parent, exist_ok=True)
                target_real = os.path.realpath(target)
                parent_real = os.path.realpath(parent)
                try:
                    inside = (os.path.commonpath([target_real, parent_real])
                              == target_real)
                except ValueError:
                    inside = False
                if not inside:
                    raise _UploadError(400, "路径越界")
                if os.path.isdir(dest):
                    raise _UploadError(409, "同名目录已存在")
                is_new = not os.path.exists(dest)
                if not is_new and not st.get("overwrite"):
                    raise _UploadError(409, "同名文件已存在", code="exists")
                if st.get("overwrite"):
                    _temp_unmark(tmp)
                    os.replace(tmp, dest)
                    tmp = None
                else:
                    _upload_publish(tmp, dest)
                    _temp_unmark(tmp)
                    tmp = None
            st["upload_count"] = count + (1 if is_new else 0)
            self._register_files(st, [dest])
            _serve_publish_dirs(st)
            self._send_json({"success": True, "name": os.path.basename(dest),
                             "path": os.path.relpath(dest, target),
                             "size": int(size)})
        except _UploadError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code} if exc.code else
                            {"success": False, "error": exc.message},
                            status=exc.status)
        except OSError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                _temp_unmark(tmp)
            self._send_json({"success": False, "error": "上传失败：%s" % exc},
                            status=500)

    def _handle_watch(self, st):
        if st.get("service") or not st.get("upload"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "sig": _serve_watch_sig(st)})
                         .encode("utf-8"), "application/json",
                         extra={"Cache-Control": "no-store"})

    def _handle_refresh(self, st):
        """重新扫描磁盘：把服务根内**新增**的文件登记进白名单，
        并回报当前仍在磁盘上的完整索引，供页面原地更新（不整页刷新）。

        动机：刷新按钮此前只是 `location.reload()`，而索引来自**启动快照**——
        `_serve_index` 只能对快照做减法（`isfile` 过滤已删文件），**新增文件永远看不见**；
        `f/<键>` 也 404（键由服务端分配，快照里没有）。用户实机报的就是这条。

        扫描深度与启动一致（`st["expand"]` 记住原始 `paths` 与 `--recursive`）：
        只重扫**用户本来要求预览的范围**，不会因为一次刷新把懒展开出来的子目录文件挤掉，
        也不会去遍历用户没要求过的层级。非破坏性（只登记白名单，不动任何文件）。
        """
        exp = st.get("expand") or {}
        paths = exp.get("paths") or []
        if st.get("service"):
            # 5s 轮询走目录签名快路径；手动刷新/写后 rescan 带 ?full=1 强制重扫。
            query = _parse_qs(_urlsplit(self.path).query)
            force = (query.get("full") or [""])[0].lower() in ("1", "true", "yes")
            added, changed = _service_refresh_files(st, force=force)
            if not changed:
                self._send_bytes(json.dumps({
                    "success": True, "changed": False, "added": 0,
                    "trash_count": _trash_count(st)}).encode("utf-8"),
                    "application/json")
                return
            dirs = []
            for recs in (st.get("dirs") or {}).values():
                dirs.extend(recs)
            self._send_bytes(json.dumps({"success": True, "changed": True,
                                         "added": added,
                                         "files": self._client_files(st),
                                         "dirs": dirs,
                                         "trash_count": _trash_count(st)})
                             .encode("utf-8"), "application/json")
            return
        if st.get("single") is not None or not paths:
            self._send_bytes(json.dumps({
                "success": False, "error": "单文件预览无需重新扫描"}).encode("utf-8"),
                "application/json")
            return
        try:
            found = _expand_paths(paths, bool(exp.get("recursive")))
        except ValueError:
            found = []
        _entries, added = self._register_files(st, found)
        _serve_publish_dirs(st)
        if added:
            self._persist_files(st)
        dirs = []
        for recs in (st.get("dirs") or {}).values():
            dirs.extend(recs)
        self._send_bytes(json.dumps({"success": True, "added": added,
                                     "files": self._client_files(st),
                                     "dirs": dirs}).encode("utf-8"),
                         "application/json")

    def _handle_ls(self, st, dir_id):
        """按需展开一个目录：只认**服务端发布过的 id**。

        客户端从不传路径，因此不存在 `../` 穿越面；id → 路径的映射只由服务端在
        "服务根之内的子目录"上建立（`_subdirs_of` 已做 realpath 归属校验）。
        新文件先登记进白名单（键继续递增）、再落盘状态文件——重启后 daemon 仍能
        从同一份 `files` 列表恢复白名单。
        """
        path = (st.get("dir_paths") or {}).get(dir_id)
        if not path or not os.path.isdir(path):
            self.send_error(404)   # 未发布/已消失的 id：一律 404（不泄露存在性）
            return
        roots_real = st.get("roots_real") or []
        try:
            real_dir = os.path.realpath(path)
        except OSError:
            self.send_error(404)
            return
        if (os.path.islink(path) or real_dir != path
                or not _within_roots(real_dir, roots_real)
                or _is_protected(st, real_dir)):
            self.send_error(404)
            return
        with _STATE_LOCK:
            try:
                dir_sig = os.stat(path).st_mtime_ns   # 扫描前取，期间新增下一轮能看见
            except OSError:
                dir_sig = None
            subdirs = []
            for rec in _subdirs_of(path, roots_real, no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                if _is_protected(st, rec["path"]):
                    continue
                did = st["dir_ids"].get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    st["dir_ids"][rec["path"]] = did
                st["dir_paths"][did] = rec["path"]
                subdirs.append(dict(rec, id=did))
            st["dirs"][path] = subdirs
            if st.get("service"):
                st.setdefault("loaded_dirs", {})[path] = 1   # 刷新只重扫打开过的目录
                # 服务模式复用 scandir + trusted 扫描（与 /refresh 同一口径）。
                entries, added = _service_scan_dir(st, path)
            else:
                # 登记口径统一在 `_register_files`（与「刷新」共用同一套去重/取号/建表）
                try:
                    names = sorted(os.listdir(path))
                except OSError:
                    self.send_error(404)
                    return
                entries, added = self._register_files(
                    st, [os.path.join(path, name) for name in names
                         if (st.get("show_hidden") or not name.startswith("."))
                         and not _is_protected(st, os.path.join(path, name))])
            if dir_sig is not None:
                st.setdefault("dir_sig", {})[path] = dir_sig
        if added:
            self._persist_files(st)
        for _k, _p, _e in entries:
            root = ((st.get("file_meta") or {}).get(_p) or {}).get("root")
            if _editable_file(st, _p, root=root):
                _e["w"] = 1
            if _renamable_file(st, _p, root=root):
                _e["rn"] = 1               # 
        self._send_bytes(json.dumps({"success": True, "dir": path, "dirs": subdirs,
                                     "files": [e for _k, _p, e in entries],
                                     "added": added})
                         .encode("utf-8"), "application/json")

    def _persist_files(self, st):
        """把动态登记的文件写回状态文件（只更新 `files`/`names`/`raw_map`；失败不致命）。

        `raw_map` 也必须落盘——它是 `raw/` 路由的查表，旧版只活在 daemon 内存里，
        `preview_run_daemon` 拿不到（重启即空表，页内相对引用全 404）。
        """
        path = st.get("state_path")
        if not path:
            return
        try:
            cur = _read_state_at(path) or {}
            cur["files"] = list(st["files"].values())
            cur["raw_map"] = st.get("raw_map") or {}
            cur["names"] = st.get("names") or {}
            _write_state_at(path, cur)
        except OSError:
            pass

    def _handle_zip(self, st):
        """批量/文件夹下载：把勾选的文件与目录打包成 zip 流式发回。

        输入是文件 **key** 与目录 **id**（页面隐藏表单：重复 `k`/`d`；也兼容
        `{"keys": [...]}` / `{"files": [...], "dirs": [...]}` JSON）。服务端查
        `st["files"]` / `st["dir_paths"]` 得路径——**路径永不来自客户端**，token / 登录 +
        CSRF 门控，无 `..` 面。

        `?plan=1` 只统计并返回 `files/bytes/warn` 与一次性 `plan` id；提交时带 `pid`
        直接用缓存的服务端路径开始流式发送，**不再重走目录**（下载能立刻开始）。
        实际打包仍走流式：`zipfile` 直接写 `self.wfile`，不落临时文件、不进内存，故
        **不给 Content-Length**。
        """
        try:
            # 8MiB：`_HARD_MAX_FILES`(5000) 个 key 在长中文名下 urlencode 后可达 ~1.5MB，
            # 1MiB 会把合法的"整棵树全选"挡成 413；空 body 仍保持原来的空表单语义。
            raw = self._read_body(8 << 20, allow_empty=True)
        except _BodyError as exc:
            self.send_error(exc.status)
            return
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        form = None
        pid = ""
        zip_epoch = ""
        try:
            if ctype == "application/x-www-form-urlencoded":
                form = _parse_qs(raw.decode("utf-8", "replace"))
                keys = form.get("k", [])
                dir_ids = form.get("d", [])
                pid = (form.get("pid") or [""])[0]
                zip_epoch = (form.get("e") or [""])[0]
            else:
                payload = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(payload, dict):
                    self.send_error(400)
                    return
                keys = payload.get("keys")
                if keys is None:
                    keys = payload.get("files")
                if keys is None:
                    keys = []
                dir_ids = payload.get("dirs")
                if dir_ids is None:
                    dir_ids = []
                pid = payload.get("pid") or ""
                zip_epoch = payload.get("e") or ""
        except (ValueError, UnicodeDecodeError):
            self.send_error(400)
            return
        if not isinstance(keys, list) or not isinstance(dir_ids, list):
            self.send_error(400)
            return
        pid = pid if isinstance(pid, str) else ""
        if st.get("service"):
            csrf = self.headers.get("X-CSRF-Token", "")
            if not csrf and form is not None:
                csrf = (form.get("csrf") or [""])[0]
            expected = st.get("csrf") or ""
            if not csrf or not expected or not hmac.compare_digest(csrf, expected):
                self.send_error(403)
                return
            # 0.41.1：批量下载同样吃索引代数（表单可带 `e`；旧脚本不带时保持兼容）。
            if zip_epoch and not hmac.compare_digest(
                    str(zip_epoch), str(st.get("epoch") or "")):
                self._send_bytes(json.dumps(
                    {"success": False, "error": "索引已过期，请刷新页面"}).encode("utf-8"),
                    "application/json", status=409)
                return
        else:
            dir_ids = []              # serve 预览保持只打包文件，不递归目录
        plan = _parse_qs(_urlsplit(self.path).query).get("plan") == ["1"]
        if plan and _ZIP_LOCK.locked():
            # 实际打包进行中：plan 也直接回忙，避免前端统计完再收到一个不可见的 429。
            self._send_bytes(json.dumps(
                {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                "application/json", status=429)
            return
        if not plan:
            if not _ZIP_LOCK.acquire(blocking=False):
                self._send_bytes(json.dumps(
                    {"success": False, "error": "正在打包，请稍候"}).encode("utf-8"),
                    "application/json", status=429)
                return
        try:
            if plan:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
                plan_id = _zip_plan_store(st, picked, dir_entries)
                warn = (picked["count"] >= _ZIP_WARN_FILES
                        or picked["bytes"] >= _ZIP_WARN_BYTES)
                self._send_bytes(json.dumps({
                    "success": True, "files": picked["count"], "bytes": picked["bytes"],
                    "dirs": len(dir_entries), "warn": warn,
                    "skipped": picked["skipped"], "plan": plan_id,
                    "limits": {"files": _ZIP_MAX_FILES, "bytes": _ZIP_MAX_BYTES},
                }, ensure_ascii=False).encode("utf-8"), "application/json")
                return
            cached = _zip_plan_take(st, pid) if pid else None
            if pid and cached is None:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "打包计划已过期，请重试"}).encode("utf-8"),
                    "application/json", status=410)
                return
            if cached:
                picked = {"files": cached["files"], "count": cached["count"],
                          "bytes": cached["bytes"], "empty_dirs": [],
                          "skipped": cached["skipped"],
                          "too_many": False, "too_big": False}
                dir_entries = cached["dirs"]
            else:
                picked = _zip_collect(st, keys, dir_ids)
                error = _zip_limit_error(picked)
                if error:
                    self._send_bytes(json.dumps(
                        {"success": False, "error": error, "files": picked["count"],
                         "bytes": picked["bytes"]}).encode("utf-8"),
                        "application/json", status=413)
                    return
                dir_entries = _zip_dir_arcnames(
                    st, picked["empty_dirs"], _zip_arcnames(st, picked["files"]))
            if not picked["files"] and not dir_entries:
                self._send_bytes(json.dumps(
                    {"success": False, "error": "没有可下载的文件（可能已被移除）"}).encode("utf-8"),
                    "application/json")
                return
            fname = _zip_filename(st)
            ascii_name = "".join(ch for ch in fname.encode("ascii", "ignore").decode("ascii")
                                 if ch.isprintable()).lstrip("-. ") or "peek.zip"
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                 % (ascii_name.replace("\\", "").replace('"', ""),
                                    _quote(fname, safe="-._~")))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                # 流式：没有 Content-Length，靠关闭连接定界（HTTP/1.0 语义）
                self.close_connection = True
                self.end_headers()
                self._write_zip(st, picked["files"], dir_entries)
            except OSError:
                # 客户端中途取消 / 连接被重置：连接已断，回不了错误，静默收场
                pass
        finally:
            if not plan:
                _ZIP_LOCK.release()

    def _write_zip(self, st, picked, dir_entries=()):
        """把文件与空目录写进 zip 并直接流到 `wfile`。"""
        names = _zip_arcnames(st, picked)
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for arc in dir_entries:
                zi = zipfile.ZipInfo(arc, date_time=time.localtime()[:6])
                zi.external_attr = (0o40755 << 16) | 0x10
                zi.compress_type = zipfile.ZIP_STORED
                z.writestr(zi, b"")
            for path, arc in zip(picked, names):
                try:
                    mtime = max(0, int(os.path.getmtime(path)))
                except OSError:
                    mtime = 0
                # ZIP 的 date_time 不接受 1980 年以前（也兜住 0/缺失的时间戳）
                stamp = time.localtime(max(mtime, 315532800))[:6]
                zi = zipfile.ZipInfo(arc, date_time=stamp)
                # 服务模式的 download 只打包不压缩（预览 zip 仍按类型压缩）
                zi.compress_type = (zipfile.ZIP_STORED if st.get("service")
                                    else _zip_compress_type(path))
                zi.external_attr = 0o600 << 16
                try:
                    src = _zip_open_checked(st, path)
                except OSError:
                    src = None
                if src is None:
                    continue          # 预扫描后被删/无权限/被换成软链：跳过，不让整包失败
                try:
                    with src, z.open(zi, "w") as dst:
                        shutil.copyfileobj(src, dst, 65536)
                except OSError:
                    continue

    def _handle_close(self, st):
        """ 页面「关闭服务」：先响应（关闭后 socket 即断）再触发 daemon close
        （server.close() → 主循环 `while server.active` 退出 → 清状态 → os._exit）。
        非破坏操作：只停服务，不碰任何文件；token 门控；幂等（已关则本路由 404）。
        常驻服务由 systemd/docker 控制，不提供页面关闭入口。"""
        if st.get("service"):
            self.send_error(404)
            return
        self._send_bytes(json.dumps({"success": True, "closed": True}).encode("utf-8"),
                         "application/json")
        cb = st.get("close_cb")
        if callable(cb):
            cb()

    def _serve_index(self, st):
        """渲染预览页（四区壳 + **单一客户端渲染路径**）。

        服务端只做三件事：注入**当前仍在磁盘上**的文件索引、给出**无 JS 兜底清单**、
        替换模板占位符。筛选/排序/分页/计数全部在客户端完成（/），故不再有
        `page`/`pages`/`__ITEMS__`/`__NAV__`——服务端分页与"网格服务端渲染 + 列表客户端
        渲染"的双路径一并移除（那是"三套计数/翻页空页"的老根因）。
        """
        if not st.get("service"):
            _serve_publish_dirs(st)
        files_map = st["files"]
        #  实时过滤：标记处理后文件可能被 AI 删除——磁盘上已不存在的从索引剔除
        # （刷新即见真实状态；下载/标记路由仍查表，已删文件自然 404，安全面不变）。
        # 每文件只 stat 一次；root/rel/alias 走扫描缓存，避免重复 getsize/getmtime/realpath。
        names = []
        files_all = []
        meta = st.get("file_meta") or {}
        #：链接一律 **token 绝对前缀**——相对路径在子路径下会解析错。
        base = _state_base(st)
        #  文件管理器：全集合索引（跨页灯箱导航 + 列表视图 + 过滤用）。
        # ensure_ascii=True：脚本内注入 ASCII 安全（拒绝任何 </script> 注入面）。
        for key, path in files_map.items():
            try:
                stat_result = os.stat(path)
            except OSError:
                continue
            if not stat.S_ISREG(stat_result.st_mode):
                continue
            names.append(key)
            # 展示名走 `st["names"]`（去重时保留的"首见 basename"），真实路径用于 IO
            # `roots_real` 用于生成层级 raw/ URL（根内相对路径）
            m = meta.get(path)
            rp = (m["root"], m["rel"], m["alias"]) if m else None
            entry = _file_entry(key, path, base,
                                (st.get("names") or {}).get(path),
                                st.get("roots_real"),
                                force_download_html=bool(st.get("force_download_html")),
                                st=st, stat_result=stat_result, raw_parts=rp)
            root = m["root"] if m else _raw_parts(st.get("roots_real") or [], path)[0]
            # 可编辑标记（服务模式 + 可编辑扩展名 + 非只读根）；页面与 /ls 共用判据
            if _editable_file(st, path, root=root):
                entry["w"] = 1
            if _renamable_file(st, path, root=root):
                entry["rn"] = 1           # 
            files_all.append(entry)
        index_json = _json_for_script(files_all)  # B46：防 </script> 闭合逃逸（XSS）
        #  目录条目：把已发布的目录（含 id 与直接子项数）一次性注入，客户端用它渲染
        # 文件夹行/卡片与左侧目录树；更深层由 `/<token>/ls/<id>` 按需拉取。
        dirs_all = []
        for parent, recs in (st.get("dirs") or {}).items():
            dirs_all.extend(recs)
        dirs_json = _json_for_script(dirs_all)  # B46：同上

        #  无 JS 兜底：服务端渲染全部文件的预览/下载链接——灯箱/列表/网格都依赖
        # JS，这是"关掉 JS 仍能打开文件"的唯一保证（HTML 走 raw/ 命名空间以保住相对引用）。
        # 段与注入索引**同源**（都取 x["u"]/x["d"]），避免两处各拼一份 URL 而漂移。
        ns = []
        for x in files_all[:_NOSCRIPT_MAX]:
            # HTML 的 `raw/` URL 与注入索引同源（x["u"]），避免两处各拼一份而漂移
            seg = x["u"] if x["t"] == "html" else _quote(base + "f/" + x["k"], safe="/-._~")
            ns.append('<li><a href="%s">%s</a> · <a href="%s">下载</a><br>%s</li>'
                      % (_html_escape(seg), _html_escape(x["n"]),
                         _html_escape(x["d"]), _html_escape(_display_path(st, x["p"]))))
        ns_note = _noscript_note(len(files_all))
        if ns_note:
            ns.append(ns_note)
        #  TTL 倒计时：剩余秒数按服务端 expires 计算（免客户端时钟偏差）；
        # 无 expires（ttl=0）→ -1，前端展示"不自动关闭"静态文案（仍可点击关闭）。
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        roots = st.get("roots") or []
        root_names = st.get("root_names") or {}
        roots_json = _json_for_script(roots)  # B46：同上
        root_names_json = _json_for_script(root_names)
        root_ids_json = _json_for_script(st.get("root_ids") or {})
        trash_count = _trash_count(st) if st.get("service") else 0
        if st.get("service"):
            _counts = _service_counts(st)       # shares/hosting/edited 一次连接
            share_count = _counts["shares"]
            hosting_count = _counts["hosting"]
            edited_count = _counts["edited"]
        else:
            share_count = hosting_count = edited_count = 0
        hosting_cap = _hosting_cap_mode(st.get("data_dir") or "") if st.get("service") else 0
        plugins = _resolve_plugins(st.get("plugins") or [], st.get("pv_secret"))
        plugins_json = _json_for_script(plugins)
        trash_retention = (int((st.get("trash") or {}).get("retention_days", 0))
                           if st.get("service") else 0)
        # 页面显示保留期来源（ui/config/default）与 config 回退值。
        trash_retention_src = ((st.get("trash_src") or "default")
                               if st.get("service") else "default")
        service_flag = "1" if st.get("service") else "0"
        url_base = base.rstrip("/")
        labels = [root_names.get(r, r) for r in roots]
        roots_label = "、".join(labels)
        service_name = (st.get("name") or "").strip()
        display_name = service_name or roots_label
        page_title = "PeekServer · " + service_name if service_name else "PeekServer"
        nonce = _csp_nonce()
        accent = (_accent_current(st.get("data_dir") or "")
                  if st.get("service") else _ACCENT_DEFAULT)
        body = (_INDEX_TEMPLATE
                .replace("__ACCENT__", accent)
                .replace("__SCOPE_TITLE__", _html_escape(display_name))
                .replace("__SCOPE_ROOTS__", _html_escape(roots_label))
                .replace("__PAGE_TITLE__", _html_escape(page_title))
                .replace("__TTL__", ttl_text)
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TOKEN__", st["token"])  #：标记提交 fetch 用（与 URL 路径同 token）
                .replace("__CSRF__", st.get("csrf") or "")
                .replace("__USERNAME__", _html_escape(st.get("username") or ""))
                .replace("__BASE__", url_base)
                .replace("__SERVICE__", service_flag)
                .replace("__UPLOAD__", "1" if (not st.get("service") and st.get("upload")) else "0")
                .replace("__WATCH_SIG__", (_serve_watch_sig(st)
                          if (not st.get("service") and st.get("upload")) else ""))
                .replace("__EPOCH__", str(st.get("epoch") or ""))
                .replace("__SHOW_HIDDEN__", "1" if st.get("show_hidden") else "0")
                .replace("__ROOT_NAMES__", root_names_json)
                .replace("__ROOT_IDS__", root_ids_json)
                .replace("__ROOT_READONLY__", _json_for_script(
                    st.get("root_read_only") or {}))
                .replace("__RECV_VIEW__", "0")
                .replace("__RECV_CAP__", "0")
                .replace("__RECV_BYTES__", "0")
                .replace("__RECV_FILES__", "0")
                .replace("__TRASH_COUNT__", str(trash_count))
                .replace("__SHARE_COUNT__", str(share_count))
                .replace("__HOSTING_COUNT__", str(hosting_count))
                .replace("__HOSTING_CAP__", str(hosting_cap))
                .replace("__PLUGINS__", plugins_json)
                .replace("__SHARE_VIEW__", "0")
                .replace("__HOST_VIEW__", "0")
                .replace("__SHARE_ALLOW_EDIT__", "0")
                .replace("__EDITED_COUNT__", str(edited_count))
                .replace("__SHARE_EDIT_BYTES__", "0")
                .replace("__SHARE_EDIT_CAP__", str(_SHARE_HISTORY_MAX_BYTES))
                .replace("__SHARE_STATUS__", "read-only")
                .replace("__SHARE_TTL__", "0")
                .replace("__TRASH_RETENTION__", str(trash_retention))
                .replace("__TRASH_RETENTION_SRC__", trash_retention_src)
                .replace("__NOSCRIPT__", "\n".join(ns))
                .replace("__ROOTS__", roots_json)
                .replace("__DIRS__", dirs_json)
                .replace("__FILES__", index_json)
                .replace("__CSP_NONCE__", nonce))
        self._send_bytes(body.encode("utf-8"), "text/html; charset=utf-8",
                         extra={"Cache-Control": "no-store",
                                "Content-Security-Policy": _page_csp(nonce),
                                "X-Frame-Options": "DENY"})

    def _serve_single_page(self, st, abspath):
        """单 HTML/SVG 页面：原样渲染文件 +
        注入一条悬浮 TTL 胶囊。

        三种情况**退回裸 serve**（`_serve_file`），宁可没有胶囊也不改坏用户字节：
        - 读失败/超 `_SINGLE_INJECT_MAX`（注入需整文件进内存）；
        - 非 UTF-8 可解码内容（解码失败即无法安全做字符串插入）；
        - 扩展名不是 html/htm/svg（防御性；single 本就只在两者间产生）。

        HTML：插在最后一个 `</body>` **之后**（找不到则追加到末尾）——只**新增**节点、
        不改动原有 DOM，且原文件字节保持连续。
        SVG：**不能**把覆盖层追加到 `</svg>` 之后——SVG 以 `image/svg+xml`
        提供，XML 解析器会把根元素之后的内容判为 `junk after document element`，整张
        图变成错误页（真机 headless Chrome 实测）。故改走 **HTML 壳**：剥掉前导 XML
        声明/DOCTYPE 后把 `<svg…>…</svg>` **逐字内联**进 HTML（内容类型随之变
        `text/html`），覆盖层追加在内联 SVG 之后；原 SVG 标记本身一字不改。
        """
        ext = os.path.splitext(abspath)[1].lower()
        try:
            if os.path.getsize(abspath) > _SINGLE_INJECT_MAX:
                raise OSError("too large for overlay injection")
            with open(abspath, "rb") as f:
                raw = f.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            self._serve_file(abspath)
            return
        if ext not in (".html", ".htm", ".svg"):
            self._serve_file(abspath)
            return
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        # `__PEEK_SINGLE_BODY__` 是媒体页（_serve_media_page）的注入口，单页没有
        # 正文可填，必须替换成空串——否则裸占位符会当文本节点渲染进用户文档（真机可见）。
        overlay = (_SINGLE_OVERLAY
                   .replace("__PEEK_SINGLE_BODY__", "")
                   .replace("__TTL_LEFT__", str(ttl_left))
                   .replace("__TTL__", ttl_text)
                   .replace("__TOKEN__", st["token"]))
        if ext == ".svg":
            # 前导 XML 声明/DOCTYPE 在内联位置是多余的（HTML 会当 bogus comment），剥掉；
            # 只动前导，`<svg` 起始之后的原标记逐字保留。`html,body{margin:0}` 抵消
            # HTML 壳引入的 8px 默认边距——独立 SVG 文档本来没有这层边距。
            svg = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
            svg = re.sub(r"^\s*<!DOCTYPE[^>]*>", "", svg, count=1, flags=re.IGNORECASE)
            page = ('<!doctype html>\n<html lang="zh-cn"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<style>html,body{margin:0}</style></head><body>\n'
                    + svg + overlay + "\n</body></html>")
            self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        end = "</body>"
        idx = text.rfind(end)
        if idx >= 0:
            cut = idx + len(end)     # 插在 </body> 之后：原文档整段保持连续
            text = text[:cut] + overlay + text[cut:]
        else:
            text = text + overlay
        self._send_bytes(text.encode("utf-8"),
                         _CONTENT_TYPES.get(ext, "text/html; charset=utf-8"))
        return

    def _serve_media_page(self, st, abspath):
        """单文件视频/音频的**裸播放页**，复用 `_SINGLE_OVERLAY` 的胶囊。

        与单 HTML 的"裸 serve"同机理：URL 本身就是播放器，不必先进画廊再点灯箱。
        继承 全部取舍——原生控件、`preload="metadata"`（只取时长，不整片下载）、
        **不自动播放**、只流字节不转码；解码能力在客户端，失败给可操作提示。
        """
        ext = os.path.splitext(abspath)[1].lower()
        tag = "audio" if ext in _AUDIO_EXTS else "video"
        name = os.path.basename(abspath)
        src = _quote("/" + st["token"] + "/f/" + self._key_of(st, abspath), safe="/-._~")
        # `video` 加 playsinline：移动端不强制全屏接管
        attrs = ' controls preload="metadata" playsinline' if tag == "video" else \
                ' controls preload="metadata"'
        body = (_SINGLE_MEDIA_BODY
                .replace("__PEEK_MEDIA_TAG__",
                         '<%s id="peekMedia" src="%s"%s></%s>' % (tag, src, attrs, tag))
                .replace("__PEEK_MEDIA_NAME__", _html_escape(name))
                .replace("__PEEK_MEDIA_DL__", _html_escape(_quote(
                    "/" + st["token"] + "/dl/" + self._key_of(st, abspath), safe="/-._~")))
                .replace("__PEEK_MEDIA_SRC__", _html_escape(src)))
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        page = (_SINGLE_OVERLAY
                .replace("__PEEK_SINGLE_BODY__", body)
                .replace("__TTL_LEFT__", str(ttl_left))
                .replace("__TTL__", ttl_text)
                .replace("__TOKEN__", st["token"]))
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")

    @staticmethod
    def _key_of(st, abspath):
        """abspath → 白名单键（单文件媒体的播放/下载链接用；查不到时退回 basename）。"""
        return (st.get("by_abspath") or {}).get(abspath) or os.path.basename(abspath)

    def _serve_file(self, abspath, download=False, preview=False, no_store=False,
                    net=False, hosted=False, hosted_inline=False, hosted_name=None,
                    hosted_token=None, hosted_data_dir=None):
        """服务单个文件：流式发送 + 单段 Range 支持。

        保持 HEAD/下载语义；大文件不再整读进内存。多段 Range 不做——按
        RFC 可忽略并回 200 全文（浏览器通常也只发单段）。
        `preview=True`：服务模式 HTML/SVG 的沙箱路由，inline + CSP sandbox。
        `no_store=True`：匿名分享的下载，禁止缓存/索引。
        `hosted=True`：公开托管；安全类型 inline + 1h 缓存，其余 attachment +
        no-store + CSP sandbox；返回实际写出的字节数（供 traffic 统计）。
        """
        ext = os.path.splitext(abspath)[1].lower()
        ctype = _CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            size = os.path.getsize(abspath)
            f = open(abspath, "rb")
        except OSError:
            self.send_error(404)
            return 0
        try:
            headers = {"Accept-Ranges": "bytes"}
            if no_store:
                headers["Cache-Control"] = "no-store"
                headers["X-Robots-Tag"] = "noindex, nofollow"
                headers["X-Content-Type-Options"] = "nosniff"
            if preview:
                headers["Content-Disposition"] = "inline"
                headers["Cache-Control"] = "no-store"
                if ext in (".html", ".htm", ".svg"):
                    headers["Content-Security-Policy"] = _PV_CSP_ONLINE if net else _PV_CSP
            if hosted:
                fname = hosted_name or os.path.basename(abspath)
                headers["X-Robots-Tag"] = "noindex, nofollow"
                if hosted_inline:
                    headers["Content-Disposition"] = "inline"
                    headers["Cache-Control"] = "public, max-age=3600"
                else:
                    headers["Content-Disposition"] = (
                        "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                        % (_download_ascii_name(fname), _quote(fname, safe="-._~")))
                    headers["Cache-Control"] = "no-store"
                    headers["Content-Security-Policy"] = _HOSTING_ACTIVE_CSP
            if download:
                #  下载语义：ASCII 回退名 + RFC5987 filename*（中文文件名兼容）
                fname = os.path.basename(abspath)
                # B64（评审）：回退名必须去掉控制字符（CR/LF 会造成响应头注入；
                # `_html_escape` 是 html.escape，不处理控制符）。filename* 侧由
                # `_quote` 百分号编码，天然安全。
                headers["Content-Disposition"] = (
                    "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                    % (_download_ascii_name(fname), _quote(fname, safe="-._~")))
            start, end = 0, size - 1
            status = 200
            content_range = None
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng[len("bytes="):].strip()
                # 多段 Range 直接忽略（回 200 全文），单段才处理
                if "," not in spec:
                    parsed = self._parse_byte_range(spec, size)
                    if parsed is None:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return 0
                    start, end = parsed
                    status = 206
                    content_range = "bytes %d-%d/%d" % (start, end, size)
            length = end - start + 1 if end >= start else 0
            sent = [0]
            reserved = False
            if hosted and self.command != "HEAD" and length > 0:
                # 先原子预留（traffic+length<=cap），发送后再按实发结算，
                # 断连/半读也不会漏计费，并发请求不能同时越过 cap。
                if not _hosting_reserve(hosted_data_dir, hosted_token, length):
                    # cap 命中只挡新响应；403 不缓存，避免恢复后仍看到错误。
                    self.send_response(403)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return 0
                reserved = True
            corpus = "cross-origin" if (preview or hosted) else "same-origin"
            try:
                return self._send_file_stream(f, ctype, start, end, status=status,
                                              extra=headers, content_range=content_range,
                                              corp=corpus, counter=sent)
            finally:
                if reserved:
                    _hosting_settle(hosted_data_dir, hosted_token, sent[0] - length)
        finally:
            f.close()

    def _parse_byte_range(self, spec, size):
        """解析单段 `bytes=` Range，返回 (start, end)；不满足/非法返回 None。"""
        if size <= 0:
            return None
        if "-" not in spec:
            return None
        start_s, _, end_s = spec.partition("-")
        if start_s == "":
            # 后缀形式：bytes=-N 表示最后 N 字节
            if end_s == "" or not end_s.isdigit():
                return None
            length = int(end_s)
            if length <= 0:
                return None
            return (max(0, size - length), size - 1)
        if not start_s.isdigit():
            return None
        start = int(start_s)
        if end_s == "":
            end = size - 1
        elif end_s.isdigit():
            end = int(end_s)
        else:
            return None
        if start >= size or start > end:
            return None
        return (start, min(end, size - 1))

    def _send_file_stream(self, f, ctype, start, end, status=200,
                          extra=None, content_range=None, corp="same-origin",
                          counter=None):
        """按 Range 段流式写文件；HEAD 只写头部不写 body；返回实际写出的字节数。

        `counter` 是可选的 1 元素列表；每写一块后更新，断连时调用方仍能
        知道已发字节（用于 hosting 流量结算）。
        """
        length = end - start + 1 if end >= start else 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", corp)
        if content_range:
            self.send_header("Content-Range", content_range)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD" or length <= 0:
            return 0
        f.seek(start)
        remaining = length
        written = 0
        while remaining:
            chunk = f.read(min(65536, remaining))
            if not chunk:
                break
            self.wfile.write(chunk)
            written += len(chunk)
            if counter is not None:
                counter[0] = written
            remaining -= len(chunk)
        return written

    def _send_bytes(self, data, ctype, extra=None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 登录态 JSON 默认不缓存；显式 Cache-Control 优先（分享 manifest 等）。
        if (ctype.split(";", 1)[0].strip().lower() == "application/json"
                and not (extra and "Cache-Control" in extra)):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if not (extra and "Cross-Origin-Resource-Policy" in extra):
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in (extra or {}).items():
            if isinstance(v, (list, tuple)):
                # 一条响应可以带多个 Set-Cookie（flash 清除 + 新 CSRF 等）。
                for item in v:
                    self.send_header(k, item)
            else:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def parse_request(self):
        """临时按 HTTP/1.1 解析，让 `Expect: 100-continue` 被接受；随后恢复 1.0 并单请求关闭。

        `BaseHTTPRequestHandler` 只在 HTTP/1.1 下调用 `handle_expect_100`，HTTP/1.0 会直接
        417——curl 等客户端的大文件上传会因此失败。本服务仍保持 HTTP/1.0 响应（zip 流式
        没有 Content-Length，靠连接关闭定界），故解析后恢复并强制 close。
        """
        self.protocol_version = "HTTP/1.1"
        try:
            return super().parse_request()
        finally:
            self.protocol_version = "HTTP/1.0"
            self.close_connection = True

    def handle_expect_100(self):
        """回 `100 Continue`（curl 大文件上传会先等它，再发 body）。"""
        self.send_response_only(100)
        self.end_headers()
        return True

    def log_message(self, *args):  # 静默：终端不刷访问日志（低配 tty 全 ASCII 约定）
        pass


def _serve_upload_rel(query):
    """从 ?path= 取目录上传的相对路径；非法/隐藏直接 400。"""
    return _upload_rel_parts((_parse_qs(query).get("path") or [""])[0])


def _serve_upload_unique(tmp, target, original):
    """平铺上传：时间戳唯一名，不覆盖；返回最终路径。"""
    for _ in range(_SHARE_RECV_NAME_RETRY):
        name = _share_recv_name(original)
        dest = os.path.join(target, name)
        try:
            _upload_publish(tmp, dest)
            return dest
        except _UploadError as exc:
            if exc.status == 409:
                continue
            raise
    raise _UploadError(500, "无法生成唯一文件名")


def _serve_publish_dirs(st):
    """重扫已发布目录，新增的发布、删除的摘掉（上传/F5/refresh 共用）。"""
    roots_real = st.get("roots_real") or []
    if not roots_real:
        return
    with _STATE_LOCK:
        dirs = st.setdefault("dirs", {})
        dir_ids = st.setdefault("dir_ids", {})
        dir_paths = st.setdefault("dir_paths", {})
        valid = set()
        parents = list(dirs.keys()) + [r for r in roots_real if r not in dirs]
        for parent in parents:
            if not os.path.isdir(parent):
                dirs.pop(parent, None)
                continue
            recs = []
            for rec in _subdirs_of(parent, roots_real,
                                   no_symlink=bool(st.get("no_symlink")),
                                   show_hidden=bool(st.get("show_hidden"))):
                did = dir_ids.get(rec["path"])
                if did is None:
                    did = "d%d" % st["next_dir"]
                    st["next_dir"] += 1
                    dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                valid.add(rec["path"])
                recs.append(dict(rec, id=did))
            dirs[parent] = recs
        # 已删除目录的 id 一并清掉，避免旧 id/URL 指向幽灵目录
        for path in list(dir_ids):
            if path not in valid:
                did = dir_ids.pop(path)
                dir_paths.pop(did, None)


def _serve_watch_sig(st):
    """serve 箱的轻量变更签名（根 + 已发布目录的逐项 stat）。"""
    parents = sorted(set(list((st.get("dirs") or {}).keys()) +
                         list(st.get("roots_real") or [])))
    rows = []
    for parent in parents:
        try:
            with os.scandir(parent) as it:
                for ent in it:
                    if ent.name.startswith("."):
                        continue
                    try:
                        stt = ent.stat(follow_symlinks=False)
                        rows.append([parent, ent.name,
                                     "d" if ent.is_dir(follow_symlinks=False) else "f",
                                     int(stt.st_size), int(stt.st_mtime_ns)])
                    except OSError:
                        pass
        except OSError:
            pass
    blob = json.dumps(sorted(rows), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _serve_upload_count(root):
    """临时收发箱已存在的文件数（跳过隐藏目录；1000 硬顶的近似计数）。"""
    total = 0
    try:
        for _base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            total += len(files)
            if total >= _SERVE_UPLOAD_MAX_FILES:
                return total
    except OSError:
        pass
    return total


class _PreviewServer:
    """预览 HTTP 服务（运行于分离 daemon 子进程内，见 serve_preview_files）。"""

    def __init__(self):
        self._httpd = None
        self._thread = None
        self._timer = None
        self.token = ""
        self.state = None

    @property
    def active(self):
        return self._httpd is not None

    def start(self, paths, ttl_minutes=None, token=None, host=None, roots=None, names=None,
              raw_map=None, single=None, expand=None, port=0,
              upload=False, upload_dir=None, overwrite=False):
        """启动预览。paths 为已展开的**真实路径**文件列表（父进程已 realpath 化
        并按 realpath 去重）；token 可显式指定（分离 daemon 携带父进程生成的 token，
        保证状态文件/URL 与服务一致——否则服务自生新 token 而父进程 URL 用旧 token，
        404 真机竞态）。
        `names`：`realpath -> 展示用 basename`（父进程写入状态文件、daemon 经
        `preview_run_daemon` 传回）——缺省回退 realpath 的 basename。
        `raw_map`：`raw/` 路由的查表（键 = root 前缀 + 根内相对路径）。父进程已按
        "截断后的 files"建好（含单文件模式自动补登记的兄弟资产），故**传进来即权威**；
        缺省（如直接调用/测试）才按本进程的 `files` 现建一份。
        host：监听地址（默认跟随 PEEK_HOST，默认 127.0.0.1；
        绑 0.0.0.0/:: 时 URL 显示层由 _display_host 展示局域网 IP）。
        upload：临时收发箱；upload_dir 必须是一个服务根目录（或其后代），
        overwrite=True 才允许目录上传覆盖同名文件。"""
        if paths is None or not isinstance(paths, list):
            raise ValueError("文件列表为空")
        abs_files = []
        for p in paths:
            ap = os.path.abspath(os.path.expanduser(str(p)))
            if not os.path.isfile(ap):
                raise ValueError(f"文件不存在: {p}")
            abs_files.append(ap)

        # 单 HTML/SVG：裸 serve（浏览器渲染）；单视频/音频：裸播放页；
        # 其余（含多文件）走固定模板分页画廊。
        # **锚点由调用方指定**（`single=`,）：单文件模式现在会顺带登记兄弟
        # 资产，集合长度不再等于 1，故不能再用 `len(abs_files)==1` 判断——否则
        # `serve page.html` 会退化成画廊页（真机踩到）。未指定时才按集合长度推断。
        single_media = False
        if single is not None:
            try:
                single = os.path.realpath(os.path.abspath(os.path.expanduser(str(single))))
            except (TypeError, ValueError):
                single = None
            if single is not None and not os.path.isfile(single):
                single = None
            if single is not None and single not in abs_files:
                single = None
        if single is None and len(abs_files) == 1:
            ext = os.path.splitext(abs_files[0])[1].lower()
            if ext in (".html", ".htm", ".svg", *_VIDEO_EXTS, *_AUDIO_EXTS):
                single = abs_files[0]
        if single is not None:
            single_media = os.path.splitext(single)[1].lower() in (_VIDEO_EXTS | _AUDIO_EXTS)

        #  目录导航：只发布"服务根之内的子目录"，每个发布过的目录拿一个 id；
        # 客户端靠 id 请求下一层（路径永不来自客户端 → 无穿越面）。
        #  单文件 HTML/SVG：把**该文件所在目录**补作服务根并自动登记其直属兄弟文件——
        # 否则单文件模式下的相对引用（src="pic.png"）无处可查（旧行为：404）。
        roots_real = []
        for r in (roots or []):
            try:
                rr = os.path.realpath(r)
            except OSError:
                continue
            if os.path.isdir(rr) and rr not in roots_real:
                roots_real.append(rr)
        if upload:
            if not upload_dir:
                raise ValueError("上传目录为空")
            upload_dir = os.path.realpath(upload_dir)
            if not os.path.isdir(upload_dir) or not os.access(upload_dir, os.W_OK):
                raise ValueError("上传目录不可写：%s" % upload_dir)
            if not any(upload_dir == r or upload_dir.startswith(r + os.sep)
                       for r in roots_real):
                raise ValueError("上传目录不在服务根内：%s" % upload_dir)
        # 放开"无直属文件即拒绝"——目录是一等条目，服务根下只有子目录时
        # 页面照样能列出它们并按需展开；只有"既无文件、又无可发布子目录"才是用户输入问题
        # （真正空目录 / 只有隐藏项）。判定与目录发布口径同源（`_navigable_subdirs`）。
        if not abs_files and not _navigable_subdirs(roots_real) and not upload:
            raise ValueError(NO_SERVABLE_FILES_MSG)
        siblings = []
        if single and not single_media:
            d = os.path.dirname(os.path.abspath(single))
            if d not in roots_real:
                roots_real.append(d)
            try:
                for nm in sorted(os.listdir(d))[:_SINGLE_ASSET_MAX]:
                    if nm.startswith("."):
                        continue
                    p = os.path.join(d, nm)
                    if os.path.isfile(p):
                        siblings.append(os.path.realpath(p))
            except OSError:
                pass

        token = token or secrets.token_hex(8)
        names = names or {}
        # 服务根与"最终集合"都已知，故 raw/ 的层级命名空间在这里一次建好；
        # 键带 root 前缀（`_raw_key`），不同目录的同名文件不再互相遮蔽。
        files = {}
        raw_built = {}
        ordered = list(abs_files) + [p for p in siblings if p not in set(abs_files)]
        for i, ap in enumerate(ordered, start=1):
            # 键/URL/展示名用**首见的原始 basename**（软链别名不被 realpath 改掉），
            # ap 才是真实路径（IO/身份/详情面板）；兄弟资产顺延取号
            bn = names.get(ap) or os.path.basename(ap)
            # 编号前缀防重名/防斜杠注入；name 在模板端已转义
            key = "%d-%s" % (i, bn)
            files[key] = ap
            raw_built[_raw_key_of(roots_real, ap)] = key
            names.setdefault(ap, bn)
        # 父进程传表即权威（键编号与它一致）；否则用本进程现建的
        raw_map = raw_map or raw_built

        ttl = ttl_minutes if ttl_minutes is not None else PEEK_TTL
        ttl_note = "不自动关闭" if not ttl or ttl <= 0 else "%s 分钟后自动关闭" % ttl
        dir_ids, dir_paths, dirs = {}, {}, {}
        next_dir = 1
        for r in roots_real:
            recs = []
            for rec in _subdirs_of(r, roots_real):
                did = "d%d" % next_dir
                next_dir += 1
                dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                recs.append(dict(rec, id=did))
            dirs[r] = recs
        self.token = token
        self.state = {"token": token, "single": single, "files": files,
                      "raw_map": raw_map,
                      "raw_aliases": [_root_alias(roots_real, r) for r in roots_real],
                      "roots_real": roots_real, "dir_ids": dir_ids, "dir_paths": dir_paths,
                      "dirs": dirs, "next_dir": next_dir, "next_key": len(ordered) + 1,
                      "by_abspath": {ap: k for k, ap in files.items()},
                      "single_media": single_media, "expand": expand or {},
                      "ttl_note": ttl_note, "roots": roots or [],
                      "upload": bool(upload),
                      "upload_dir": (os.path.realpath(upload_dir) if upload_dir else None),
                      "overwrite": bool(overwrite),
                      "upload_count": (_serve_upload_count(upload_dir)
                                       if upload and upload_dir else 0)}
        _PreviewHandler.state = self.state
        try:
            #：port=0 由内核在系统临时端口范围内分配（缺省，行为同旧版）；
            # 固定端口供云安全组/防火墙按端口放行。显式固定口被占时这里直接失败，
            # 文案由 `_bind_error_detail` 给出可操作指引（不让用户猜裸 errno）。
            httpd = http.server.ThreadingHTTPServer(
                (host or PEEK_HOST, port), _PreviewHandler)
        except OSError as e:
            _PreviewHandler.state = None
            self.state = None
            # 不带"启动预览服务失败"前缀：daemon 入口（preview_run_daemon）读回 error 时
            # 会补一次，前缀会重成两句（真机见过「启动预览服务失败: 启动预览服务失败: …」）。
            raise ValueError(_bind_error_detail(host or PEEK_HOST, port, e))
        httpd.daemon_threads = True
        # 连接级超时在 `_PreviewHandler.timeout`；`httpd.timeout` 被
        # `serve_forever` 忽略，旧行的 0.5 是死代码，已删除。
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        port = httpd.server_address[1]
        pages = 1 if single else max(1, (len(abs_files) + _PER_PAGE - 1) // _PER_PAGE)
        expires = None
        if ttl and ttl > 0:
            # 状态文件跨进程/跨 daemon 读取，只能使用墙钟；进程内驻留等处用 monotonic。
            expires = time.time() + ttl * 60.0
            self._timer = threading.Timer(ttl * 60.0, self.close)
            self._timer.daemon = True
            self._timer.start()
        #：expires 注入 handler 状态——_serve_index 据此渲染 TTL 实时倒计时
        # （URL 由父进程握手后才对外可知，先起服后注入无实际可见窗口）
        self.state["expires"] = expires
        return {"success": True, "token": token, "port": port, "single": bool(single),
                "single_media": bool(single_media),
                "served": len(abs_files), "pages": pages,
                "ttl_minutes": ttl, "ttl_note": ttl_note, "expires": expires}

    def close(self):
        """关闭服务（幂等、线程安全：TTL 线程 / SIGTERM 处理器可重复调用）。"""
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        httpd, self._httpd = self._httpd, None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except OSError:
                pass
        _PreviewHandler.state = None
        self.state = None
        self.token = ""


def _service_publish_dirs(st, root):
    """发布某个根的直接子目录（服务模式：跳软链；隐藏项目默认跳过， 可开）。"""
    try:
        real = os.path.realpath(root)
    except OSError:
        return []
    if (os.path.islink(root) or real != root
            or not _within_roots(real, st.get("roots_real") or [])):
        return []
    with _STATE_LOCK:

        recs = [rec for rec in _subdirs_of(
            root, st["roots_real"], no_symlink=True,
            show_hidden=bool(st.get("show_hidden")))
            if not _is_protected(st, rec["path"])]
        out = []
        for rec in recs:
            did = st["dir_ids"].get(rec["path"])
            if did is None:
                did = "d%d" % st["next_dir"]
                st["next_dir"] += 1
                st["dir_ids"][rec["path"]] = did
            st["dir_paths"][did] = rec["path"]
            out.append(dict(rec, id=did))
        st["dirs"][root] = out
        return out


def _service_scan_dir(st, path):
    """扫描一个目录的直属普通文件（跳过隐藏项与软链），登记进状态；返回新增数。

    `os.scandir` 的 DirEntry 缓存 `is_file/stat`，并把 stat 直接交给
    `_register_files`，避免 listdir + 逐项 islink/isfile/stat 的重复系统调用。
    入口复查 realpath/归属，缓存目录被换成根外软链时不再扫描。
    """
    roots = st.get("roots_real") or []
    try:
        real = os.path.realpath(path)
    except OSError:
        return 0
    if (os.path.islink(path) or real != path or not _within_roots(real, roots)
            or _is_protected(st, real)):
        return 0
    paths = []
    try:
        with os.scandir(path) as it:
            for entry in sorted(it, key=lambda e: e.name):
                if entry.name == _PV_DATA_DIRNAME or _is_protected(st, entry.path):
                    continue
                if entry.name.startswith(".") and not st.get("show_hidden"):
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    stat_result = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                paths.append((entry.path, stat_result))
    except OSError:
        return 0
    entries, count = _register_files(st, paths, no_symlink=True, trusted=True)
    return entries, count


def _service_scan_top_files(st):
    """扫描每个允许根的直属普通文件（启动时用）。"""
    total = 0
    for root in st["roots_real"]:
        result = _service_scan_dir(st, root)
        if isinstance(result, tuple):
            total += result[1]
    return total


def _service_state(roots, show_hidden=False, protected_paths=()):
    """构建常驻服务的可浏览状态：每个允许根的直属文件/目录，按需再展开。"""
    roots_real = [root["path"] for root in roots]
    protected = []
    for raw in protected_paths or ():
        if not raw:
            continue
        try:
            path = os.path.realpath(str(raw))
        except OSError:
            continue
        if not _within_roots(path, roots_real):
            continue
        if path not in protected:
            protected.append(path)
    st = {
        "service": True,
        "show_hidden": bool(show_hidden),
        # 服务自身数据/配置/插件目录；即使 show_hidden 也不发布/不写。
        "protected_paths": protected,
        # 0.41.1：索引代数。每次重建（隐藏开关）或重启都换新值；页面随写请求回传，
        # 不匹配即 409「索引已过期」——防止旧标签页的 key/dir_id 落到重建后的另一份索引。
        "epoch": secrets.token_hex(8),
        "prefix": "/",
        "token": "",
        "single": None,
        "single_media": False,
        "files": {},
        "names": {},
        "raw_map": {},
        "raw_aliases": [_root_alias(roots_real, root) for root in roots_real],
        "roots_real": roots_real,
        "roots": list(roots_real),
        "root_names": {root["path"]: root["name"] for root in roots},
        # 只读根与上传目标 id——浏览器只能传 id，不能传路径。
        "root_read_only": {root["path"]: bool(root.get("read_only")) for root in roots},
        "root_ids": {},
        "upload": {},
        # 真正"打开过"的目录（`/ls` 成功列过）；刷新只重扫这些 + 根，
        # 否则会把仅发布给树的目录也递归扫下去——用户连点刷新会一层层冒出新文件。
        "loaded_dirs": {},
        "dir_ids": {},
        "dir_paths": {},
        "dirs": {},
        "next_dir": 1,
        "next_key": 1,
        "by_abspath": {},
        "expand": {},
        "ttl_note": "",
        "expires": None,
        "no_symlink": True,
        "force_download_html": True,
        # trash 计数与完整 items 缓存。
        "trash_count_cache": None,
        "trash_items_cache": None,
        # 目录 mtime 签名；未变化时 /refresh 不再重扫/回全量。
        "dir_sig": {},
        "last_full_refresh": 0.0,
        # 扫描时缓存的 root/rel/alias/size/mt；页面每文件只 stat 一次。
        "file_meta": {},
    }
    root_sigs = {}
    for root in roots_real:
        try:
            root_sigs[root] = os.stat(root).st_mtime_ns
        except OSError:
            pass
    for root in roots_real:
        _service_publish_dirs(st, root)
        # 根自身也要有一个 dir_id：上传接口只收 id，顶层（未进入子目录）也要能定位。
        rid = "d%d" % st["next_dir"]
        st["next_dir"] += 1
        st["root_ids"][root] = rid
        st["dir_paths"][rid] = root
    _service_scan_top_files(st)
    st["dir_sig"] = root_sigs
    st["last_full_refresh"] = time.time()
    return st


def _index_sig(st):
    """当前索引的轻量签名（file_meta 的 path/size/mt_ns + 目录 id/path）。

    只在 full scan 前后比较；不 stat 文件，不参与页面输出。
    """
    h = hashlib.sha256()
    h.update(b"1" if st.get("show_hidden") else b"0")
    meta = st.get("file_meta") or {}
    for path in sorted(st.get("files", {}).values()):
        m = meta.get(path) or {}
        h.update(("%s\0%d\0%d\n" % (
            path, int(m.get("size") or 0), int(m.get("mt_ns") or 0))
        ).encode("utf-8", "replace"))
    for parent in sorted(st.get("dirs") or {}):
        for rec in st["dirs"][parent]:
            h.update(("%s\0%s\n" % (rec.get("id", ""), rec.get("path", ""))
                      ).encode("utf-8", "replace"))
    return h.hexdigest()


def _service_refresh_files(st, force=False):
    """常驻服务刷新：重扫**根 + 用户真正打开过的目录**，并补发新子目录。

     只重扫根直属文件太窄； 改成扫"所有已发布目录"又太宽——`dir_paths` 里有大量
    仅用于画树的目录，每刷新一次就往下多扫一层，用户连点刷新会不断冒出"新文件"（真机
    实测：35→55→19→5→0）。现在只扫 `loaded_dirs`（`/ls` 成功列过的目录）+ 根；新子目录
    照旧发布进树，但内容等真正打开再登记（保持懒加载，也避免一次刷新爬完整棵树）。

    每轮先 stat 目录 mtime；未变化且未到 60s full reconcile 时直接跳过重扫。
    返回 `(added, changed)`；`changed=False` 时调用方只回小响应，不传全量索引。
    """
    with _STATE_LOCK:
        now = time.time()
        full = bool(force) or (now - float(st.get("last_full_refresh") or 0) >= 60)
        sig_before = _index_sig(st) if full else None
        added = 0
        changed = False
        sigs = st.setdefault("dir_sig", {})
        paths = set(st.get("roots_real") or []) | set((st.get("loaded_dirs") or {}).keys())
        for path in sorted(paths):
            if not os.path.isdir(path):
                continue
            try:
                real = os.path.realpath(path)
            except OSError:
                continue
            if (os.path.islink(path) or real != path
                    or not _within_roots(real, st.get("roots_real") or [])):
                continue
            try:
                sig = os.stat(path).st_mtime_ns
            except OSError:
                continue
            dir_changed = sigs.get(path) != sig
            if not full and not dir_changed:
                continue
            # 先取 sig 再扫描：扫描期间的新增会让下一轮看到新 mtime，不会漏。
            _service_publish_dirs(st, path)     # 新子目录补发 id（已存在的不换号）
            added += _service_scan_dir(st, path)[1]
            sigs[path] = sig
            if dir_changed:
                changed = True
        if full:
            # full 只用来兜内容-only 修改；签名没变就不回 1.2MB 全量。
            if _index_sig(st) != sig_before:
                changed = True
            st["last_full_refresh"] = now
        if changed:
            return added, changed
        return added, changed


def _service_rebuild_index(st, show_hidden):
    """切换隐藏文件显示后**从根重建服务索引**（页面随后 reload）。

    只替换可浏览字段，保留 auth/data_dir/upload/trash 等运行时配置；`loaded_dirs`
    一并清空——隐藏项变化后重新进入目录即可，避免半新半旧的目录状态。
    """
    with _STATE_LOCK:
        roots = [{"path": p,
                  "name": (st.get("root_names") or {}).get(p, os.path.basename(p)),
                  "read_only": bool((st.get("root_read_only") or {}).get(p))}
                 for p in (st.get("roots_real") or [])]
        fresh = _service_state(roots, show_hidden=bool(show_hidden),
                               protected_paths=st.get("protected_paths") or [])
        for key in ("files", "names", "raw_map", "raw_aliases", "roots_real", "roots",
                    "root_names", "root_read_only", "root_ids", "dir_ids", "dir_paths",
                    "dirs", "next_dir", "next_key", "by_abspath", "loaded_dirs",
                    "show_hidden", "epoch", "protected_paths",
                    "trash_count_cache", "trash_items_cache", "dir_sig",
                    "last_full_refresh", "file_meta"):
            st[key] = fresh[key]
        return st


def _service_counts(st):
    """索引/管理页的三个角标一次连接取齐（shares / hosting / edited）。"""
    data_dir = st.get("data_dir")
    zero = {"shares": 0, "hosting": 0, "edited": 0}
    if not data_dir:
        return zero
    try:
        conn = _auth_connect(data_dir)
        try:
            now = time.time()
            shares = conn.execute(
                "SELECT COUNT(*) FROM shares WHERE revoked_at=0 AND expires_at>?",
                (now,)).fetchone()[0]
            hosting = conn.execute("SELECT COUNT(*) FROM hosting").fetchone()[0]
            edited = conn.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM share_revisions"
                " GROUP BY share_id, ord)").fetchone()[0]
            return {"shares": int(shares or 0), "hosting": int(hosting or 0),
                    "edited": int(edited or 0)}
        finally:
            conn.close()
    except sqlite3.Error:
        return zero

# === peekserver module: preview_daemon.py ===
# preview_daemon.py — serve 预览的 daemon 生命周期 / 状态文件 / TTL / 清扫
# 父进程只做启动握手与事后关闭；daemon 子进程承载 HTTP 服务。状态文件契约仍与 ds
# 兼容（~/.ds/.preview.json 的 token/pid/port/files/ttl/expires）。

try:
    from .config import _PEEK_VERSION, PEEK_HANDSHAKE, PEEK_HOST, PEEK_TTL, _pid_alive
    from .core import (
        _AUDIO_EXTS,
        _VIDEO_EXTS,
        _clear_state,
        _clear_state_at,
        _detect_lan_ip,
        _display_host,
        _expand_paths,
        _read_state,
        _read_state_at,
        _state_path,
        _wait_pid_dead,
        _write_state_at,
    )
    from .preview import (
        _HARD_MAX_FILES,
        _SINGLE_ASSET_MAX,
        NO_SERVABLE_FILES_MSG,
        _dedup_files,
        _navigable_subdirs,
        _PreviewServer,
        _raw_key_of,
        _real_roots,
        _resolve_preview_host,
        _resolve_serve_port,
        _ssh_connection_addr,
        _suggested_login_user,
        _tunnel_hint,
    )
except ImportError:
    pass  # 合并模式：config/core/preview 先拼接，名字已在全局空间

import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time

# peek 自身入口的可能文件名（daemon re-exec 身份判据，见 _script_path）。
# **刻意不含 `__main__.py`**：`python -m peekserver` 下 argv[0] 正是它，但把它当
# 脚本执行会因相对导入 `from .cli import main` 直接 ImportError——那种情形应返回 None，
# 由调用方改用 `[python, -m, peekserver]`。
_PEEK_ENTRY_NAMES = {"peekserver.py", "peekserver", "ds.py", "ds"}


def _script_path():
    """返回 PeekServer 可执行入口路径（daemon 子进程 re-exec 用）；定位不到返回 None。

    判据必须**只看入口名是否像 PeekServer 自己**（`_PEEK_ENTRY_NAMES`），两条纪律缺一不可：
    - **不盲信 `sys.argv[0]`**：当 PeekServer 被**别的程序 import** 后调用 `serve_preview_files`
      时，`sys.argv[0]` 是**宿主程序**的路径，照抄会把宿主当 daemon 再执行一遍
      （真机排查中实测：探针脚本因此自我递归出几十个进程）。
    - **也不接受"任意 `__file__`"**：包模式下 `__file__` 是包内模块文件（如
      `src/peekserver/preview_daemon.py`），当入口 re-exec 会**静默退出 0 且服务根本没起**
      （模块没有 `__main__` 块）；
      `-m peekserver` 模式下 `argv[0]` 是 `peekserver/__main__.py`，当脚本跑会
      `ImportError: attempted relative import with no known parent package`。
      故 `__main__.py` 也不在入口名集合里。

    返回 None 时调用方以 `[python, -m, peekserver]` 起 daemon（包模式的正确形态）——
    单文件产物（`peekserver.py`）与 PATH 上的 console script（`peekserver`）仍各自定位到自己。
    """
    for cand in (sys.argv[0], __file__):
        if cand and os.path.isfile(cand) and os.path.basename(cand) in _PEEK_ENTRY_NAMES:
            return os.path.abspath(cand)
    return None


def _start_daemon_reaper(proc):
    """成功路径独占收尸：daemon 退出（TTL 到 / SIGTERM / 异常）后由
    本线程 `proc.wait()`（= waitpid）回收——否则 Popen 对象随 serve_preview_files
    返回被 GC（Python 3.12+ 的 __del__ 只告警不 wait），daemon 在父进程存活期间
    变僵尸进程（用户可见"预览进程一直驻留"；替换语义还会被 `_pid_alive` 白等）。

    线程为 daemon：父进程（ds 会话）先退出则随进程消亡，daemon 转由 init 回收
    （分离 daemon 语义不变）。同一 proc 只允许这一个 waiter——失败路径的
    `finally` 里 `proc.wait()` 在未起 reaper 时执行，二者互斥不冲突。"""
    def _reap():
        try:
            proc.wait()
        except Exception:
            pass
    t = threading.Thread(target=_reap, name="ds-preview-reaper", daemon=True)
    t.start()


def serve_preview_files(paths, ttl_minutes=None, recursive=False, host=None, port=None,
                        upload=False, overwrite=False):
    """启动（或替换）临时预览服务（分离 daemon 承载， 第二轮； 加 host）。

    paths：文件或目录（目录展开其中可预览文件，默认一层；recursive=True 递归）。
    host（引擎自动解析）：None → `_resolve_preview_host` 按 显式 env
    （PEEK_HOST）> SSH 会话×私网 → 0.0.0.0 > 127.0.0.1 判定；显式传入
    （用户明确要求）永远最高优先。返回的 url 已按绑定地址显示（0.0.0.0 时为
    局域网 IPv4）——打印即披露。
    port：`--port` > `PEEK_PORT` > 0（内核在系统临时端口范围内分配）。
    固定值供云安全组/防火墙按端口放行；**越界/非法直接报错，不静默退回随机**
    （否则安全组规则会再次悄悄失效）。
    返回 {success, url, host, served, dirs, requested, pages, truncated, token,
    ttl_minutes, tunnel, sg_hint, hint}；失败 success=False。
    `dirs`是**可进入的目录数**：纯子目录目录也能起服务时，`served` 为 0 但 `dirs` > 0。
    """
    requested_n = 0
    upload_dir = None
    try:
        if overwrite and not upload:
            raise ValueError("--overwrite 需要 --upload")
        if upload:
            raw_paths = list(paths) if paths else [os.getcwd()]
            if len(raw_paths) != 1:
                raise ValueError("--upload 只支持一个目录（收到 %d 个路径）" % len(raw_paths))
            upload_dir = os.path.realpath(os.path.abspath(
                os.path.expanduser(str(raw_paths[0]))))
            if not os.path.isdir(upload_dir):
                raise ValueError("--upload 需要一个目录：%s" % upload_dir)
            if upload_dir == os.path.sep:
                raise ValueError("不能对根目录开启上传")
            if not os.access(upload_dir, os.W_OK):
                raise ValueError("目录不可写：%s" % upload_dir)
        bind_host = _resolve_preview_host(host)
        if not isinstance(bind_host, str) or not bind_host.strip():
            raise ValueError("无效监听地址: %r" % (host,))
        bind_host = bind_host.strip()
        bind_port = _resolve_serve_port(port)
        expanded = _expand_paths(paths, recursive)
        requested_n = len(expanded)
        # realpath 化 + 按 realpath 去重（软链别名不再重复上页面），展示名保留首见 basename
        files, names = _dedup_files(expanded)
        roots = _real_roots(paths)
        #  单文件锚点：**在补登记兄弟之前**判定（补完集合长度就不是 1 了），
        # 并随配置传给 daemon——否则 daemon 会因集合>1 退化成画廊页。
        anchor = None
        if len(files) == 1 and os.path.splitext(files[0])[1].lower() in (
                ".html", ".htm", ".svg", *_VIDEO_EXTS, *_AUDIO_EXTS):
            anchor = files[0]
        #  单文件 HTML/SVG：把所在目录补作服务根并**把直属兄弟文件一并登记**——
        # 单文件模式没有目录导航，不在这里补齐，页内 `src="pic.png"` 就查无可查。
        # 登记集合会随配置传给 daemon（daemon 端单文件模式的兄弟也由父进程决定）。
        siblings = []
        if anchor and os.path.splitext(anchor)[1].lower() not in (_VIDEO_EXTS | _AUDIO_EXTS):
            d = os.path.dirname(anchor)
            if d not in roots:
                roots = roots + [d]
            try:
                for nm in sorted(os.listdir(d)):
                    if nm.startswith("."):
                        continue
                    p = os.path.realpath(os.path.join(d, nm))
                    if os.path.isfile(p) and p != anchor:
                        siblings.append(p)
            except OSError:
                siblings = []
            siblings = siblings[:_SINGLE_ASSET_MAX]
            files = files + [p for p in siblings if p not in set(files)]
            for p in siblings:
                names.setdefault(p, os.path.basename(p))
        # raw/ 的层级命名空间按**服务根**建表（键带 root 前缀，同名不遮蔽）——
        # daemon 里 `_PreviewServer.start` 也要用同一张表，故经配置随 `files` 一起传过去
        # （旧版只活在 daemon 内存，`ls` 新登记的文件能算对，父进程却算不出 raw 键）。
        _roots_real = [os.path.realpath(r) for r in roots]
        #：不再按可渲染类型过滤——展开的**全部文件**进 files（下载/列表/标记全用；
        # 安全面不变：仍是展开集合内的白名单文件，路由仍查表、无穿越）。可预览性由
        # _serve_index 按 _index_type != "other" 判（网格画廊只放可预览卡片，列表视图全量）。
        truncated = 0
        if len(files) > _HARD_MAX_FILES:
            truncated = len(files) - _HARD_MAX_FILES
            files = files[:_HARD_MAX_FILES]
        # 目录是一等条目——服务根下只有子目录、没有直属文件时，页面仍能
        # 列出这些目录并按需展开，故"无文件"不再拒绝启动；只有"既无文件、又无可发布子目录"
        # （真正空目录 / 只有隐藏项）才是输入错误。`served` 仍只数文件，目录另以 `dirs` 披露
        # （否则终端只说"可服务 0 个文件"，把有内容的预览说成空的）。
        navigable_dirs = _navigable_subdirs(_roots_real)
        if not files and not navigable_dirs and not upload:
            raise ValueError(NO_SERVABLE_FILES_MSG)
        # 截断后收紧展示名表（daemon 侧按此渲染），避免残留已丢弃文件的表项
        names = {p: names[p] for p in files if p in names}
        # raw/ 层级命名空间按**服务根**建表（键带 root 前缀，同名不遮蔽）——键的
        # 编号必须与 daemon 端 `_PreviewServer.start` 的取号规则一致（`files` 顺序 + 1），
        # 故**截断之后**才建表；daemon 经 cfg 拿到同一张表，两端的 `raw/` URL 不会漂移。
        raw_map = {_raw_key_of(_roots_real, p):
                   "%d-%s" % (i, names.get(p) or os.path.basename(p))
                   for i, p in enumerate(files, start=1)}
        # 替换语义：先关旧预览并等它退净（旧 daemon 的清理会操作共享状态文件，
        # 不等会让旧进程的清状态动作清掉新服务的 ready——真机竞态）
        old = _read_state()
        shutdown_preview()
        if old and old.get("pid"):
            _wait_pid_dead(old["pid"])
        token = secrets.token_hex(8)
        ttl = ttl_minutes if ttl_minutes is not None else PEEK_TTL
        script = _script_path()
        # 包模式（pip install -e .）：定位不到单文件入口，用 `-m peekserver` 起 daemon
        # （绝不能用 sys.argv[0]——那可能是导入 peek 的宿主程序，见 _script_path）。
        cmd_prefix = [sys.executable, script] if script \
            else [sys.executable, "-m", "peekserver"]
        # 状态文件路径显式传给子进程（argv）——子进程与原进程读写同一文件
        # （生产 = ~/.ds/.preview.json；测试可 patch _state_path 隔离，两端一致）。
        state_path = _state_path()
        _write_state_at(state_path, {"stage": "starting", "token": token, "files": files,
                                     "names": names, "raw_map": raw_map, "single": anchor,
                                     "expand": {"paths": [str(x) for x in (paths or [])],
                                                "recursive": bool(recursive)},
                                     "ttl_minutes": ttl, "host": bind_host,
                                     "port": bind_port, "roots": roots,
                                     "upload": bool(upload), "upload_dir": upload_dir,
                                     "overwrite": bool(overwrite)})
        # daemon 崩溃诊断：stderr 不再 DEVNULL——捕获到匿名临时文件（delete-on-close，
        # 父进程关闭即无磁盘残留，daemon 持 dup fd 写匿名 inode）。失败时读回给用户。
        daemon_err = tempfile.NamedTemporaryFile()
        proc = subprocess.Popen(
            cmd_prefix + ["daemon", state_path],
            start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=daemon_err,
        )
        try:
            # 握手超时用 PEEK_HANDSHAKE（默认 30s，可配）：受限内存设备上
            # 双 Python 驻留 + swap 压力会把 daemon 就绪拖到十几秒，固定 5s 会过早放弃。
            # 语义「daemon 最终就绪则成功，否则报错」——存活进程不轻易被杀。
            deadline = time.monotonic() + PEEK_HANDSHAKE
            timed_out = False
            st = None
            while True:
                st = _read_state_at(state_path)
                if st and st.get("stage") in ("ready", "error"):
                    break
                if proc.poll() is not None:  # 进程已退出：救不回来了，尽快报错
                    break
                if time.monotonic() >= deadline:  # 安全兜底：进程仍活着但迟迟不就绪
                    timed_out = True
                    break
                time.sleep(0.05)
            # daemon 崩溃诊断：优先 state 已写入的 error；缺失时退回捕获的 stderr + 退出码，
            # 不再甩「未知错误」（daemon 的 stderr 此前被 DEVNULL 吞掉，真实异常丢失）。
            daemon_detail = None
            daemon_err.flush()
            daemon_err.seek(0)
            raw = daemon_err.read(4096).decode("utf-8", "replace").strip()
            if raw:
                daemon_detail = raw
            if daemon_detail is None and proc.poll() is not None:
                daemon_detail = "daemon 退出码 %s" % proc.returncode
            if st is None or st.get("stage") != "ready":
                if (st or {}).get("error"):
                    detail = st["error"]
                elif daemon_detail:
                    detail = daemon_detail
                elif timed_out:
                    detail = "daemon 未在 %s 秒内就绪" % PEEK_HANDSHAKE
                else:
                    detail = "未知错误"
                # daemon 侧的用户输入类失败（固定端口被占 / 地址不属于本机）也要
                # 带上 error_kind——此前只有**父进程**抛 ValueError 时才标 input，daemon
                # 报回来的同类错误被判成"非输入"，CLI 端就不点明病因了。
                payload = {"success": False, "error": "预览服务启动失败: %s" % detail}
                if (st or {}).get("error_kind"):
                    payload["error_kind"] = st["error_kind"]
                return payload
            port = int(st.get("port", 0))
            if not port:
                return {"success": False, "error": "预览服务启动失败: 端口未就绪"}
            #：成功路径独占收尸——daemon 退出（TTL/SIGTERM）即被本线程
            # waitpid 回收，父进程存活期间不残留僵尸进程（见 _start_daemon_reaper）。
            _start_daemon_reaper(proc)
        finally:
            # delete-on-close：成功后 daemon 仍持 dup fd 写匿名 inode（无磁盘残留），
            # 失败路径已在此前从 fd 读回诊断。
            daemon_err.close()
            #  孤儿防护：握手失败（异常/超时/未 ready）时 kill 已 spawn 的子进程，
            # 否则它可能成为无状态记录的僵尸 daemon（真机残留；成功路径不改）。
            if not st or st.get("stage") != "ready" or not st.get("port"):
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
                _clear_state_at(state_path)
        #：URL 显示地址——绑 0.0.0.0/:: 时展示探测到的局域网 IPv4
        # （手机/他机可点开；探测失败回退 127.0.0.1）；其余按绑定地址显示。
        display_host = _display_host(bind_host)
        url = "http://%s:%d/%s/" % (display_host, port, token)
        pages = int(st.get("pages", 1))
        served = int(st.get("served", len(files)))
        ttl_note = st.get("ttl_note", "")
        lan_note = ""
        if bind_host in ("0.0.0.0", "::"):
            lan_note = "（监听 0.0.0.0：局域网/公网可见，注意暴露面——token+TTL 兜底，用完关闭）"
            if display_host.startswith("127."):
                # 绑了全网卡却探测不到可用地址时，URL 只能是回环——**他机连不上**。
                # 这种"看着像可用"的链接必须明确喊出来，否则用户会把 127.0.0.1 发给别人。
                lan_note += ("；[WARN] 探测不到本机局域网 IP，上面的链接只对本机有效——"
                             "请显式指定本机地址：`--host <你的IP>`（或设 PEEK_HOST）")
        #：绑定回环时浏览器可能不在本机（SSH 远端），补一条**客户端侧**的
        # `ssh -L` 命令。地址优先 `SSH_CONNECTION` 的服务端字段（客户端刚连通的那个
        # 地址，必然可达），回退网卡探测；两者都无 → None（不做假按钮，同）。
        tunnel = _tunnel_hint(bind_host, _ssh_connection_addr() or _detect_lan_ip(),
                              _suggested_login_user(), port, token)
        #：绑非回环 = 已暴露给本机之外——云主机/NAT/VPS 上最常见的坑是
        # "链接发出去了但安全组没放行该端口"。这里只做**提醒**（不改绑定、不改安全面）；
        # 回环绑定不给（没有暴露面）。
        sg_hint = None
        if bind_host not in ("127.0.0.1", "::1", "localhost"):
            sg_hint = ("若从其他机器/公网访问，需在云安全组或防火墙放行端口 %d"
                       "（固定端口可加 `--port <端口>`，避免每次改规则）" % port)
        return {
            "success": True, "url": url, "host": bind_host, "token": token,
            "port": port, "sg_hint": sg_hint,
            "served": served, "requested": requested_n, "pages": pages,
            "dirs": len(navigable_dirs),
            "truncated": truncated, "ttl_minutes": ttl, "ttl_note": ttl_note,
            "upload": bool(upload), "upload_dir": upload_dir,
            "overwrite": bool(overwrite), "tunnel": tunnel,
            "hint": ("收尾弹询回车即关（提示词维持 [y/N] 继续/退出？）；无弹询时链接保留到 "
                     + ttl_note + "；也可主动 close_preview。" + lan_note),
        }
    except ValueError as e:
        # 输入类错误（路径不存在 / 无可服务文件 / 非法监听地址）：非服务故障，
        # 携带 error_kind 让 CLI 端直接点明病因，不再误框为「预览启动失败」。
        return {"success": False, "error": str(e), "error_kind": "input"}
    except Exception as e:
        _clear_state()
        return {"success": False, "error": "预览服务异常: %s" % e}


def close_preview_tool():
    """关闭当前预览服务（幂等；未开启返回 closed=False，不报错）。"""
    st = _read_state()
    shutdown_preview()
    return {"success": True, "closed": bool(st and st.get("pid"))}


def preview_active():
    """预览服务是否存活（function_tools 注入工具定义 / main·ui 钩子判定）。"""
    st = _read_state()
    if not st or st.get("stage") != "ready":
        return False
    if not _pid_alive(st.get("pid")):
        return False
    if st.get("expires") and time.time() > float(st["expires"]):
        return False
    return True


def preview_version_mismatch():
    """当前 daemon 与本次 CLI 是否**不是同一份代码**（返回 (daemon_ver, this_ver)）。

    动机：身份校验要求**标记写入方**记录 `dev`+`ino`——升级后若只换二进制、
    没重跑 `peekserver serve`，旧 daemon 仍在跑旧代码、写出的标记**没有身份字段**，于是
    退回 `isfile` 判据，"重建同名文件被旧标记误删"的旧 bug 会看起来"没修好"。
    这里让工具自己把这件事喊出来，而不是让用户去猜。
    """
    st = _read_state() or {}
    return st.get("version"), _PEEK_VERSION


def _read_cmdline(pid):
    """读 `/proc/<pid>/cmdline` 并按 NUL 切成 argv；不可读返回 None。

    `/proc` 不存在（非 Linux）或进程已退出 → None——调用方据此退回保守行为，
    绝不因"探测能力缺失"而误杀或漏杀。
    """
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            raw = f.read()
    except (OSError, ValueError, TypeError):
        return None
    if not raw:
        return None
    return [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]


def _is_preview_daemon_argv(argv):
    """argv 是否**确为**本项目预览 daemon 的调用。

    单文件/console script：`[<python>, <peek 入口>, "daemon", <config>]`；
    包模式：`[<python>, "-m", "peekserver", "daemon", <config>]`。三条要求：
    - 首参数含 `python`（排除"首参数恰好叫 daemon 的可执行文件"）；
    - `daemon` 恰在**子命令位**（script 形态 rest[1]、`-m` 形态 rest[2]
      ——**位置**判据；构建脚本里作为路径段出现的 `daemon` 不在这个位置，故不被误认）；
    - `daemon` 之后**恰有一个**参数（父进程交给 daemon 的配置/状态文件路径），
      且它看起来是路径（含 `/` 或以 `.json` 结尾）。

    判据**刻意不看配置文件名**：生产是 `~/.ds/.preview.json`，但 `PEEK_CONFIG_DIR`
    与测试都把它隔离成别的名字（真机教训——初版按 `.preview.json` 结尾判，结果
    `close` 连自己的 daemon 都不杀了）。

    **不覆盖 ds 侧的旧形态**（实测）：`ds.py --preview-daemon <config>` 的子命令段是
    `--preview-daemon` 而非 `daemon`，本判据判 False——抽取后 ds 的执行体已改为调用
    `peekserver serve`/`peekserver daemon`，故 ds 自己不起这种进程；真有残留时靠 TTL 兜底。
    """
    if len(argv) < 4 or "python" not in os.path.basename(argv[0]).lower():
        return False
    rest = argv[1:]
    if rest[0] == "-m":
        # 包模式：`-m peekserver daemon <config>`
        if len(rest) != 4 or rest[2] != "daemon":
            return False
        config = rest[3]
    else:
        # 单文件/console script：`<peek 入口> daemon <config>`
        if len(rest) != 3 or rest[1] != "daemon":
            return False
        config = rest[2]
    return ("/" in config) or config.endswith(".json")


def _pid_is_preview_daemon(pid):
    """pid 是否确为本项目的预览 daemon（B58，评审； 收窄判据）。

    状态文件可能残留已被 SIGKILL 的旧 pid，而 pid 会被系统复用——原先只
    `_pid_alive` 就 SIGTERM，可能误杀无关进程（ds 常以 root 运行）。判据见
    `_is_preview_daemon_argv`；`/proc` 不可读时返回 True，保持原回收行为
    （不因探测能力缺失而放弃清理）。
    """
    argv = _read_cmdline(pid)
    if argv is None:
        return True
    return _is_preview_daemon_argv(argv)


def _find_preview_daemons(exclude=()):
    """扫进程表，返回本机所有预览 daemon 的 pid（升序）。

    给 `close --all` 与 `sweep` 用：状态文件只记得**一个** pid，文件丢失/被覆盖后
    孤儿 daemon 谁都收不到，只能等 TTL。判据与 `_pid_is_preview_daemon` 同源；
    `exclude` 里的 pid（通常是状态文件记的当前会话）不参与扫描结果——
    活跃会话由既有路径按 `_wait_pid_dead` 纪律关闭，扫描不抢它的活。

    非 Linux（无 `/proc`）返回空列表：能力缺失时静默退回"只认状态文件那一个"。
    **僵尸不算**（与 `_kill_daemons` 同口径）：已停未被收尸的进程不再持有服务，
    但它仍出现在 `/proc` 且 argv 可读——不排除的话，测试进程里"已退出但父进程尚未
    wait 的 daemon"会被当成"还在跑"（实测因此误报）。
    """
    try:
        names = os.listdir("/proc")
    except OSError:
        return []
    skip = {int(p) for p in exclude if p}
    found = []
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid in skip:
            continue
        argv = _read_cmdline(pid)
        if argv and _is_preview_daemon_argv(argv) and not _pid_is_zombie(pid):
            found.append(pid)
    return sorted(found)


def _pid_is_zombie(pid):
    """pid 是否已停但未被收尸（Linux `/proc/<pid>/stat` 第 3 列 = `Z`）。"""
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            data = f.read().decode("utf-8", "replace")
    except (OSError, ValueError, TypeError):
        return False
    # comm 可能含空格/括号：取最后一个 ')' 之后的字段，state 紧跟其后
    rp = data.rfind(")")
    if rp < 0:
        return False
    fields = data[rp + 1:].split()
    return bool(fields) and fields[0] == "Z"


def _kill_daemons(pids):
    """SIGTERM 一批 daemon 并等其退净；返回**仍未退净**的 pid 列表。

    身份由调用方用 `_find_preview_daemons` 的判据保证（不在这里重复校验）。

    **僵尸也算退净**：`os.kill(pid, 0)` 对僵尸恒成功，但僵尸只是等父进程 `waitpid`
    的空壳、不再持有端口或服务（真机里 daemon 的父进程已不在，会被 init 回收）。
    被测/被调进程若正好是**本进程的子进程**，调用方应自行 `wait()`；这里只负责
    如实区分"还活着"与"已停但未收尸"。
    """
    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            pass
    for pid in pids:
        try:
            _wait_pid_dead(int(pid))
        except (OSError, ValueError, TypeError):
            pass
    return [pid for pid in pids if _pid_alive(pid) and not _pid_is_zombie(pid)]


def shutdown_preview(all_sessions=False):
    """关闭当前预览服务（幂等、无服务时 no-op、绝不抛异常）：
    kill daemon（SIGTERM，子进程自行清理）+ 等其退净 + 清状态文件。

    `all_sessions=True`（`peekserver close --all`）：先按状态文件关当前会话，
    再扫进程表收掉**其余** peekserver daemon（孤儿——状态文件丢失/被覆盖时谁都收不到，
    只能等 TTL）。返回 `{"success", "killed": [...], "remaining": [...]}`；上一版返回
    None，调用方无从知晓孤儿是否真被收掉。

    `success` 是 **CLI/调用方的契约字段**（`_emit` 缺省按失败处理）——真机踩过：
    只返回 `killed`/`remaining` 时 `peekserver close --all` 明明收干净了却打印
    `[ERROR] 关闭失败`。
    """
    st = _read_state()
    pid = st.get("pid") if st else None
    if pid and _pid_is_preview_daemon(pid):
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            pass
        # 等退净（测试暴露）：daemon 的 SIGTERM 处理器异步清状态文件，
        # 不等它退出就返回 → 迟到的清理会删掉下一次 serve 刚写入的 starting
        # 状态（serve 替换路径本就 _wait_pid_dead，此处对齐同一纪律）。
        try:
            _wait_pid_dead(int(pid))
        except (OSError, ValueError, TypeError):
            pass
    _clear_state()
    killed, remaining = [], []
    if all_sessions:
        # 当前会话已退净，扫描看不到它；剩下的 peekserver daemon 就是孤儿
        killed = _find_preview_daemons()
        remaining = _kill_daemons(killed)
    return {"success": True, "killed": killed, "remaining": remaining}


def preview_sweep():
    """启动清扫：清死进程/过期/未完成 spawn 的
    状态残留（用户重启后残留的孤儿服务由 TTL 自关，此处只做状态文件卫生——活跃服务不动）。

    返回 `{"success", "orphans", "killed", "remaining"}`：孤儿 = 进程表里的 peekserver daemon 减去状态文件记的当前会话
    ——状态文件丢失后，这是唯一能收掉那些 daemon 的路径。
    """
    st = _read_state()
    orphans = _find_preview_daemons(exclude=[(st or {}).get("pid")])
    if st:
        if st.get("stage") != "ready":
            # B65（评审）：starting/error 可能是**并发 serve 刚写入**的状态——
            # 无条件清掉会让启动方轮询不到 ready，30s 超时后杀掉自己刚起的 daemon。
            # 状态文件仍"新鲜"（mtime 在握手窗口内）就不动它，只清真正陈旧的残留。
            try:
                age = time.time() - os.path.getmtime(_state_path())
            except OSError:
                age = None
            if age is None or age > max(5.0, float(PEEK_HANDSHAKE)):
                _clear_state()
        else:
            pid = st.get("pid")
            expired = bool(st.get("expires")) and time.time() > float(st["expires"])
            if expired:
                try:
                    # B58（评审）：过期也只在身份确为预览 daemon 时才杀（pid 可能已被复用）
                    if _pid_alive(pid) and _pid_is_preview_daemon(pid):
                        os.kill(int(pid), signal.SIGTERM)
                        #  修：杀了要**等它退净**（对齐 shutdown_preview/serve 的同一纪律）。
                        # 不等会有真实后果：调用方（或下一次 serve）在旧进程仍存活时继续，
                        # 而它的 SIGTERM 处理器还会异步去清共享状态文件。实测暴露方式——
                        # 测试里"已 sweep 掉的 daemon"仍在跑，被随后的用例当成"本机已有预览"。
                        _wait_pid_dead(int(pid))
                except OSError:
                    pass
                _clear_state()
            elif not _pid_alive(pid):
                _clear_state()
    remaining = _kill_daemons(orphans)
    return {"success": True, "orphans": len(orphans), "killed": orphans,
            "remaining": remaining}


def preview_run_daemon(config_path):
    """分离 daemon 子进程入口（隐藏 `--preview-daemon` 分支，main.py 调用）。

    无交互、无 API：加载配置 → 启动服务 → 写回 ready（真实端口/pid/过期）→ 常驻；
    TTL 到或收到 SIGTERM 时关闭并清状态文件。任何异常写 stage=error 后退出。
    状态读写**始终使用 argv 传入的 config_path**（与父进程同一文件）。
    使用 os._exit 绕开父进程注册的 atexit（子进程独立接管清理）。
    """

    def _sigterm(sig, frame):
        server.close()
        _clear_state_at(config_path)
        os._exit(0)

    try:
        with open(config_path) as f:
            cfg = json.loads(f.read())
        server = _PreviewServer()
        signal.signal(signal.SIGTERM, _sigterm)
        info = server.start(cfg.get("files", []), ttl_minutes=cfg.get("ttl_minutes"),
                            token=cfg.get("token"), host=cfg.get("host"),
                            roots=cfg.get("roots") or [],
                            names=cfg.get("names") or {},
                            raw_map=cfg.get("raw_map") or {},
                            single=cfg.get("single"),
                            expand=cfg.get("expand"),
                            port=cfg.get("port") or 0,
                            upload=bool(cfg.get("upload")),
                            upload_dir=cfg.get("upload_dir"),
                            overwrite=bool(cfg.get("overwrite")))   # 
        #：mark 路由写队列用同一个状态文件（handler 经 st.state_path 定位）
        if server.state is not None:
            server.state["state_path"] = config_path
            #：页面「关闭服务」按钮 → daemon close（停服+清状态+退出）
            server.state["close_cb"] = server.close
        bind_host = cfg.get("host") or PEEK_HOST
        payload = {
            "stage": "ready", "version": _PEEK_VERSION,
            "token": cfg.get("token", info["token"]),
            "pid": os.getpid(), "port": info["port"], "files": cfg.get("files", []),
            "served": info["served"], "pages": info["pages"],
            "host": bind_host, "ttl_minutes": info["ttl_minutes"],
            "ttl_note": info["ttl_note"], "expires": info["expires"],
            "roots": cfg.get("roots") or [],
            # 展示名与 raw/ 查表也落盘——调试/重启都要读同一份，
            # 且 `_persist_files` 之后 merged 的 `files` 与它们必须同源
            "names": cfg.get("names") or {}, "raw_map": cfg.get("raw_map") or {},
            "single": cfg.get("single"), "single_media": info["single_media"],
            "expand": cfg.get("expand") or {},
        }
        _write_state_at(config_path, payload)
        while server.active:
            time.sleep(0.5)
        _clear_state_at(config_path)
        os._exit(0)
    except SystemExit:
        raise
    except Exception as e:
        try:
            _write_state_at(config_path, {"stage": "error", "error": str(e),
                                          "error_kind": "input"})
        except Exception:
            pass
        try:
            os._exit(1)
        except SystemExit:
            raise


def preview_capability_hint():
    """查询/对话模式预览建议（main._build_system_prompt 注入）。

     同类：AI 不自知能力就不会建议使用。查询/对话模式无工具注入，但用户
    "帮我预览/看看这个文件夹"类需求真实存在——告知 AI 可建议用户自行运行
    `ds -P 路径`（零 token、无 key 可用），exec 模式仍由 AI 直接调 serve_preview。
    恒定注入（preview 模块在即能力在），一行成本。
    """
    return (
        "\n\n【产物预览建议】终端无法展示图片/HTML 渲染效果/文件夹总览时，可建议用户"
        "自行运行 `ds -P 路径` 启动临时预览（打印浏览器链接、TTL 自动关闭、无需 API key；"
        "局域网设备直开加 --host 0.0.0.0）；执行模式（-x）下则由你直接调 serve_preview 工具。\n"
    )

# === peekserver module: routes_files.py ===
# routes_files.py — 文件管理/上传/回收站路由 mixin
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import errno
import os
from urllib.parse import parse_qs as _parse_qs
from urllib.parse import urlsplit as _urlsplit

try:
    from .auth import (
        _auth_audit,
    )
    from .core import (
        _UPLOAD_FREE_MARGIN,
        _WRITE_BODY_MAX,
        _display_path,
        _FsError,
        _temp_unmark,
        _upload_free_bytes,
    )
    from .fs import (
        _FS_JOB_ID_RE,
        _fs_copy,
        _fs_delete,
        _fs_edit,
        _fs_empty_trash,
        _fs_job_cancel,
        _fs_job_lookup,
        _fs_job_public,
        _fs_job_start,
        _fs_mkdir,
        _fs_move,
        _fs_newfile,
        _fs_rename,
        _fs_restore,
        _fs_transfer_plan,
    )
    from .preview import (
        _editable_file,
        _register_files,
        _renamable_file,
    )
    from .trash import (
        _TRASH_PAGE_DEFAULT,
        _TRASH_PAGE_MAX,
        _trash_count,
        _trash_count_adjust,
        _trash_count_invalidate,
        _trash_count_set,
        _trash_items,
        _trash_items_clear,
    )
    from .upload import (
        _FOLDER_UPLOAD_JSON_MAX,
        _UPLOAD_DEFAULT_MAX,
        _UPLOAD_HEADER_MAX,
        _UPLOAD_LOCK,
        _UPLOAD_STRATEGIES,
        _ContentLengthReader,
        _trash_existing_for_upload,
        _upload_boundary,
        _upload_make_dirs,
        _upload_parent,
        _upload_plan,
        _upload_publish,
        _upload_publish_rename,
        _upload_receive,
        _upload_rel_parts,
        _upload_target_dir,
        _UploadError,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


class _FileRoutes:
    """文件管理/上传/回收站路由。"""

    def _fs_run(self, st, fn):
        try:
            payload = fn(st)
        except _FsError as exc:
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=exc.status, error=exc.message)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except _UploadError as exc:
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=exc.status, error=exc.message)
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            _auth_audit(st.get("data_dir"), "fs_failed", username=st.get("username"),
                        status=500, error=str(exc))
            self._send_json({"success": False, "error": "操作失败：%s" % exc}, status=500)
            return
        payload = dict(payload or {})
        payload["success"] = True
        payload["trash_count"] = _trash_count(st)
        self._send_json(payload)

    def _handle_mkdir(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_mkdir(st, data.get("dir"), data.get("name"))
            _auth_audit(st.get("data_dir"), "fs_mkdir", username=st.get("username"),
                        rel=os.path.basename(path))
            return {"path": path}
        self._fs_run(st, run)

    def _handle_newfile(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_newfile(st, data.get("dir"), data.get("name"))
            entries, _added = _register_files(st, [path], no_symlink=True)
            entry = entries[0][2] if entries else None
            if entry is not None and _editable_file(st, path):
                entry["w"] = 1          # 新建空文件立刻可编辑，不用整页刷新
            return {"path": path, "entry": entry}
        self._fs_run(st, run)

    def _handle_write(self, st):
        """灯箱编辑保存（覆盖同一文件；原子替换 + mtime 冲突）。

        与上传的差别：上传必须“同名 409”，编辑的语义就是覆盖；因此这里用
        `os.replace` 是正确的，不会破坏上传的 `os.link` 契约。
        """
        try:
            data = self._read_json(limit=_WRITE_BODY_MAX)
            payload = _fs_edit(st, data.get("key"), data.get("content"), data.get("mt"))
        except _FsError as exc:
            _auth_audit(st.get("data_dir"), "write_failed", username=st.get("username"),
                        status=exc.status, error=exc.message,
                        ip=self._ip(st))
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            status = 507 if exc.errno == errno.ENOSPC else (
                403 if exc.errno in (errno.EACCES, errno.EPERM) else 500)
            message = ("磁盘剩余空间不足" if status == 507 else
                       ("没有写入权限" if status == 403 else "写入失败：%s" % exc))
            _auth_audit(st.get("data_dir"), "write_failed", username=st.get("username"),
                        status=status, error=message,
                        ip=self._ip(st))
            self._send_json({"success": False, "error": message}, status=status)
            return
        path = payload.pop("_path", None)
        _auth_audit(st.get("data_dir"), "write", username=st.get("username"),
                    path=_display_path(st, path) if path else None,
                    size=payload.get("s"),
                    ip=self._ip(st))
        self._send_json(payload)

    def _handle_rename(self, st):
        def run(st):
            data = self._read_json()
            path = _fs_rename(st, data.get("file"), data.get("dir"), data.get("name"))
            _auth_audit(st.get("data_dir"), "fs_rename", username=st.get("username"),
                        rel=os.path.basename(path))
            return {"path": path}
        self._fs_run(st, run)

    def _fs_transfer(self, st, kind):
        """move/copy 的同步/异步分流；慢路径起 job，小操作保持原路径。"""
        try:
            data = self._read_json()
            plan = _fs_transfer_plan(st, data.get("files"), data.get("dirs"),
                                     data.get("to"), copy=(kind == "copy"))
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        except OSError as exc:
            self._send_json({"success": False, "error": "操作失败：%s" % exc},
                            status=500)
            return
        files, dirs = data.get("files"), data.get("dirs")
        to_id = data.get("to")
        if plan["slow"]:
            try:
                job = _fs_job_start(st, kind, files, dirs, to_id, plan,
                                    st.get("data_dir"))
            except _FsError as exc:
                self._send_json({"success": False, "error": exc.message},
                                status=exc.status)
                return
            _auth_audit(st.get("data_dir"), "fs_%s_async" % kind,
                        username=st.get("username"), job=job["id"],
                        n=plan["n"], total=plan["total"])
            self._send_json({"success": True, "async": True, "job": job["id"],
                             "n": plan["n"], "total": plan["total"]})
            return

        def run(st):
            if kind == "copy":
                done, errors = _fs_copy(st, files, dirs, to_id, self._client_gone)
            else:
                done, errors = _fs_move(st, files, dirs, to_id,
                                        st.get("data_dir"), self._client_gone)
                if done:
                    _trash_count_invalidate(st)     # 跨根移动源进 trash，增量不唯一
            _auth_audit(st.get("data_dir"), "fs_%s" % kind,
                        username=st.get("username"), done=done,
                        failed=len(errors))
            return {"done": done, "errors": errors}
        self._fs_run(st, run)

    def _handle_copy(self, st):
        self._fs_transfer(st, "copy")

    def _handle_move(self, st):
        self._fs_transfer(st, "move")

    def _handle_job_get(self, job_id):
        if not _FS_JOB_ID_RE.match(str(job_id or "")):
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        job = _fs_job_lookup(job_id)
        if not job:
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        self._send_json({"success": True, "job": _fs_job_public(job)})

    def _handle_job_cancel(self, st, job_id):
        if not _FS_JOB_ID_RE.match(str(job_id or "")):
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        job = _fs_job_lookup(job_id)
        if not job:
            self._send_json({"success": False, "error": "任务不存在"}, status=404)
            return
        pub = _fs_job_cancel(job)
        _auth_audit(st.get("data_dir"), "fs_job_cancel",
                    username=st.get("username"), job=job_id)
        self._send_json({"success": True, "job": pub})

    def _handle_delete(self, st):
        def run(st):
            data = self._read_json()
            done, errors = _fs_delete(st, data.get("files"), data.get("dirs"),
                                      st.get("data_dir"))
            if done:
                _trash_count_adjust(st, done)   # 每个源条目 = 一个 trash 条目
            return {"done": done, "errors": errors}
        self._fs_run(st, run)

    def _handle_trash_list(self, st):
        # 完整 items 缓存 + 服务端分页/搜索；total/count 分开（匹配数/全量）。
        query = _parse_qs(_urlsplit(self.path).query)
        try:
            offset = int((query.get("offset") or ["0"])[0])
        except (TypeError, ValueError):
            offset = 0
        try:
            limit = int((query.get("limit") or [str(_TRASH_PAGE_DEFAULT)])[0])
        except (TypeError, ValueError):
            limit = _TRASH_PAGE_DEFAULT
        offset = max(0, offset)
        limit = max(1, min(_TRASH_PAGE_MAX, limit))
        q = ((query.get("q") or [""])[0] or "").strip()[:100]
        items = _trash_items(st)
        if q:
            needle = q.casefold()
            matched = [it for it in items
                       if needle in (it["name"] + "\n" + it["rel"] + "\n"
                                     + it["root_name"]).casefold()]
        else:
            matched = items
        total = len(items)
        _trash_count_set(st, total)      # 与 items 对齐（页面角标/empty 用）
        page = matched[offset:offset + limit]
        public = [{k: item[k] for k in ("id", "name", "rel", "root_name",
                                        "dir", "size", "ts")}
                  for item in page]
        self._send_json({"success": True, "items": public,
                         "count": len(matched), "total": total,
                         "loaded": len(public), "offset": offset,
                         "limit": limit, "q": q})

    def _handle_restore(self, st):
        def run(st):
            data = self._read_json()
            done, errors = _fs_restore(st, data.get("ids"), st.get("data_dir"))
            if done:
                _trash_count_adjust(st, -done)  # 恢复多少条就减多少
            return {"done": done, "errors": errors}
        self._fs_run(st, run)

    def _handle_empty_trash(self, st):
        def run(st):
            done, errors, roots = _fs_empty_trash(st, st.get("data_dir"))
            if errors:
                _trash_count_invalidate(st)     # 部分失败，下次重算
            else:
                _trash_count_set(st, 0)
                _trash_items_clear(st)          # 清空后 items 直接为空
            return {"done": done, "errors": errors, "roots": roots}
        self._fs_run(st, run)

    def _handle_upload_plan(self, st):
        """文件夹拖放预检；只读、不落盘。"""
        try:
            data = self._read_json(limit=_FOLDER_UPLOAD_JSON_MAX)
            payload = _upload_plan(st, data)
        except (_UploadError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        self._send_json(payload)

    def _handle_upload_dirs(self, st):
        """创建文件夹拖放中的目录（含空目录）。"""
        try:
            data = self._read_json(limit=_FOLDER_UPLOAD_JSON_MAX)
            payload = _upload_make_dirs(st, data)
        except (_UploadError, _FsError) as exc:
            self._send_json({"success": False, "error": exc.message}, status=exc.status)
            return
        _auth_audit(st.get("data_dir") or "", "upload_dirs",
                    username=st.get("username"), count=int(payload.get("created") or 0),
                    ip=self._ip(st))
        self._send_json(payload)

    def _handle_upload(self, st):
        """M4 上传：multipart 流式落盘到**当前目录**（dir_id 由页面给，路径永不来自客户端）。

        校验链：multipart/Content-Length → dir_id 必须在已发布目录里 → realpath 归属
        某个允许根（否则 404）→ 只读根 403 → 磁盘余量 507 → 流式解析（超限 413）→
        原子挂名（同名 409）→ 登记索引并返回页面条目。
        """
        try:
            payload = self._upload_one(st)
        except _UploadError as exc:
            _auth_audit(st.get("data_dir"), "upload_failed", username=st.get("username"),
                        status=exc.status, error=exc.message,
                        ip=self._ip(st))
            payload = {"success": False, "error": exc.message}
            if exc.code:
                payload["code"] = exc.code
            self._send_json(payload, status=exc.status)
            return
        except OSError as exc:
            _auth_audit(st.get("data_dir"), "upload_failed", username=st.get("username"),
                        status=500, error=str(exc),
                        ip=self._ip(st))
            self._send_json({"success": False, "error": "写入失败：%s" % exc}, status=500)
            return
        self._send_json(payload)

    def _upload_one(self, st):
        boundary = _upload_boundary(self.headers.get("Content-Type", ""))
        if boundary is None:
            raise _UploadError(400, "请求不是 multipart/form-data")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except (TypeError, ValueError):
            raise _UploadError(411, "缺少 Content-Length")
        if length <= 0:
            raise _UploadError(400, "上传内容为空")
        max_bytes = int((st.get("upload") or {}).get("max_bytes") or _UPLOAD_DEFAULT_MAX)
        if length > max_bytes + _UPLOAD_HEADER_MAX:
            raise _UploadError(413, "文件超过上传上限（%d 字节）" % max_bytes)
        query = _parse_qs(_urlsplit(self.path).query)
        dir_id = (query.get("dir") or [""])[0]
        strategy = (query.get("on_conflict") or ["reject"])[0] or "reject"
        if strategy not in _UPLOAD_STRATEGIES:
            raise _UploadError(400, "未知的冲突策略")
        dirpath, _root = _upload_target_dir(st, dir_id)
        # 文件夹拖放带 ?path=<根内相对路径>；普通上传仍只用 dir_id。
        rel_raw = (query.get("path") or [""])[0]
        parts = _upload_rel_parts(rel_raw) if rel_raw else None
        rel = "/".join(parts) if parts else ""
        parent = _upload_parent(st, dirpath, parts[:-1], create=True) if parts else dirpath
        free = _upload_free_bytes(parent)
        budget = max_bytes
        if free is not None:
            if free < length + _UPLOAD_FREE_MARGIN:
                raise _UploadError(507, "磁盘剩余空间不足")
            # 硬上限按实际余量收紧；声明长度再小，也只能写到这里。
            budget = min(max_bytes, max(0, free - _UPLOAD_FREE_MARGIN))
        tmp, filename, size = _upload_receive(
            _ContentLengthReader(self.rfile, length), boundary, parent, budget)
        original_name = filename
        if parts:
            filename = parts[-1]
        final = os.path.join(parent, filename)
        skipped = False
        try:
            if strategy == "skip":
                if os.path.lexists(final):
                    skipped = True
                else:
                    _upload_publish(tmp, final)
            elif strategy == "rename":
                try:
                    _upload_publish(tmp, final)
                except _UploadError as exc:
                    if exc.status != 409:
                        raise
                    final = _upload_publish_rename(tmp, final)
                filename = os.path.basename(final)
            elif strategy == "overwrite":
                if os.path.isdir(final) and not os.path.islink(final):
                    raise _UploadError(409, "同名目录已存在，不能覆盖", code="not_file")
                if os.path.islink(final) or (os.path.lexists(final)
                                             and not os.path.isfile(final)):
                    raise _UploadError(409, "同名链接或特殊文件已存在，不能覆盖",
                                       code="not_file")
                if os.path.lexists(final):
                    _trash_existing_for_upload(st, final, st.get("data_dir"))
                _upload_publish(tmp, final)
            else:                       # reject：保持“同名不覆盖”的安全默认
                _upload_publish(tmp, final)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            _temp_unmark(tmp)
        if skipped:
            _auth_audit(st.get("data_dir"), "upload_skip", username=st.get("username"),
                        name=original_name, size=size,
                        ip=self._ip(st))
            return {"success": True, "skipped": True, "name": original_name,
                    "rel": rel, "dir": dirpath, "size": 0, "max_bytes": max_bytes,
                    "strategy": strategy}
        with _UPLOAD_LOCK:
            entries, _added = _register_files(st, [final], no_symlink=True)
        if not entries:
            raise _UploadError(500, "上传成功但登记索引失败")
        _key, _path, entry = entries[0]
        if _editable_file(st, final):
            entry["w"] = 1              # 上传响应即带可编辑标记（否则要整页刷新）
        if _renamable_file(st, final):
            entry["rn"] = 1             # 上传响应即带可改名标记
        _auth_audit(st.get("data_dir"), "upload_ok", username=st.get("username"),
                    name=filename, size=size, strategy=strategy,
                    ip=self._ip(st))
        return {"success": True, "entry": entry, "name": filename, "rel": rel,
                "renamed": filename != original_name, "strategy": strategy,
                "dir": dirpath, "size": size, "max_bytes": max_bytes}

# === peekserver module: routes_shares.py ===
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
        fresh = _share_lookup(data_dir, share["token"])
        if not _share_active(fresh):
            self._send_json({"success": False, "error": "链接已过期或已撤销"},
                            status=410)
            return
        with _SHARE_EDIT_LOCK:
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
            pass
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
        fresh = _share_lookup(data_dir, share["token"])
        if not _share_active(fresh):
            self._send_json({"success": False, "error": "链接已过期或已撤销"},
                            status=410)
            return
        with _SHARE_EDIT_LOCK:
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
            pass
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
            pass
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

# === peekserver module: routes_plugins.py ===
# routes_plugins.py — app 插件路由 mixin
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import json
import mimetypes
import os
import secrets
import shutil
import sqlite3
import time
from urllib.parse import unquote as _unquote

try:
    from .auth import (
        _auth_audit,
        _csp_nonce,
    )
    from .config import (
        _PLUGIN_STORAGE_QUOTA_DEFAULT,
    )
    from .core import (
        _CONTENT_TYPES,
        _UPLOAD_FREE_MARGIN,
        _FsError,
        _temp_file,
        _temp_unmark,
        _upload_free_bytes,
    )
    from .plugins import (
        _PLUGIN_BLOB_ID_RE,
        _PLUGIN_GETALL_MAX,
        _PLUGIN_GETALL_PAGE_MAX,
        _PLUGIN_GETALL_PAGE_ROWS,
        _PLUGIN_ID_RE,
        _PLUGIN_INLINE_MAX,
        _PLUGIN_KEY_MAX,
        _PLUGIN_STORAGE_ENTRY_MAX,
        _PLUGIN_STORAGE_REQUEST_MAX,
        _PLUGIN_STORE_RE,
        _PLUGIN_UPLOAD_ACTIVE_MAX,
        _PLUGIN_UPLOAD_CHUNK,
        _PLUGIN_UPLOAD_CHUNK_MAX,
        _PLUGIN_UPLOAD_LOCK,
        _PLUGIN_UPLOAD_RANGE_RE,
        _plugin_401_csp,
        _plugin_401_page,
        _plugin_blob_dir,
        _plugin_blob_gc,
        _plugin_blob_type,
        _plugin_path_csp,
        _plugin_path_token,
        _plugin_path_verify,
        _plugin_storage_apply,
        _plugin_storage_open,
        _plugin_storage_text,
        _plugin_storage_used,
        _plugin_upload_dir,
        _plugin_upload_reserved,
        _PluginStorageError,
    )
    from .settings import (
        _accent_current,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


class _PluginRoutes:
    """app 插件路由。"""

    def _handle_plugin_launch(self, path, st):
        """登录态取插件的新鲜 launch URL（1h TTL，不延长会话）。"""
        prefix, suffix = "/api/plugins/", "/launch"
        pid = _unquote(path[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        token = _plugin_path_token(st.get("pv_secret"), pid)
        try:
            expires = int(token.split(".", 1)[0]) if token else 0
        except ValueError:
            expires = 0
        if not token or not expires:
            self._send_json({"success": False, "error": "启动凭据不可用"}, status=500)
            return
        self._send_json({"success": True, "url": "/apps/%s/%s/" % (pid, token),
                         "expires": expires})

    def _handle_plugin_blob_put(self, st):
        """插件大附件流式上传；写入 data/blobs/<id>，计入配额。"""
        path = self.path.split("?", 1)[0]
        prefix, suffix = "/api/plugins/", "/blob"
        pid = _unquote(path[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "Content-Length 无效"},
                            status=400)
            return
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length"},
                            status=411)
            return
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if length > quota:
            self._send_json({"success": False, "error": "插件存储配额已满",
                             "code": "quota"}, status=413)
            return
        tmp = final = marker = None
        try:
            blob_dir = _plugin_blob_dir(plugin)
            free = _upload_free_bytes(blob_dir)
            if free is not None and free < length + _UPLOAD_FREE_MARGIN:
                raise _PluginStorageError(507, "磁盘空间不足", "no_space")
            fd, tmp = _temp_file(blob_dir, "blob")
            marker = tmp
            remaining = length
            read_chunk = getattr(self.rfile, "read1", None) or self.rfile.read
            with os.fdopen(fd, "wb") as out:
                while remaining > 0:
                    chunk = read_chunk(min(64 * 1024, remaining))
                    if not chunk:
                        raise _PluginStorageError(400, "上传中断", "bad_request")
                    out.write(chunk)
                    remaining -= len(chunk)
                out.flush()
                os.fsync(out.fileno())
            type_ = _plugin_blob_type(self.headers.get("Content-Type"))
            conn = _plugin_storage_open(plugin)
            try:
                conn.execute("BEGIN IMMEDIATE")
                used = _plugin_storage_used(conn) + _plugin_upload_reserved(conn)
                if used + length > quota:
                    conn.rollback()
                    raise _PluginStorageError(413, "插件存储配额已满", "quota")
                blob_id = ""
                for _attempt in range(5):
                    candidate = secrets.token_urlsafe(18)
                    if not os.path.lexists(os.path.join(blob_dir, candidate)):
                        blob_id = candidate
                        break
                if not blob_id:
                    conn.rollback()
                    raise _PluginStorageError(500, "无法生成 blob id", "storage_error")
                final = os.path.join(blob_dir, blob_id)
                os.replace(tmp, final)
                tmp = None
                conn.execute(
                    "INSERT INTO blobs(id,size,type,created_at) VALUES(?,?,?,?)",
                    (blob_id, length, type_, time.time()))
                conn.commit()
            except BaseException:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()
            final = None
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob",
                        plugin=pid, size=length)
            self._send_json({"success": True, "id": blob_id, "size": length,
                             "type": type_})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            if final:
                try:
                    os.unlink(final)
                except OSError:
                    pass
            if marker:
                _temp_unmark(marker)

    def _handle_plugin_blob_get(self, st, path):
        """登录态读回插件 blob；只按 id 查表，不接受路径。"""
        rest = path[len("/api/plugins/"):]
        pid, sep, blob_id = rest.partition("/blob/")
        pid = _unquote(pid)
        blob_id = _unquote(blob_id)
        if not sep or not pid or not _PLUGIN_ID_RE.match(pid) \
                or not _PLUGIN_BLOB_ID_RE.match(blob_id):
            self.send_error(404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self.send_error(404)
            return
        try:
            conn = _plugin_storage_open(plugin)
            try:
                row = conn.execute(
                    "SELECT size,type FROM blobs WHERE id=?", (blob_id,)).fetchone()
            finally:
                conn.close()
        except _PluginStorageError:
            self.send_error(500)
            return
        if row is None:
            self.send_error(404)
            return
        try:
            blob_dir = _plugin_blob_dir(plugin)
            target = os.path.join(blob_dir, blob_id)
            if os.path.islink(target) or not os.path.isfile(target):
                self.send_error(404)
                return
            fh = open(target, "rb")
        except (OSError, _PluginStorageError):
            self.send_error(404)
            return
        size = int(row["size"])
        try:
            self.send_response(200)
            self.send_header("Content-Type", str(row["type"]))
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", "attachment; filename=\"blob\"")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(fh, self.wfile, 64 * 1024)
        finally:
            fh.close()

    def _plugin_request_plugin(self, st, pid):
        """API 里的插件必须存在、path 托管且可用。"""
        if not pid or "/" in pid or not _PLUGIN_ID_RE.match(pid):
            return None
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            return None
        return plugin

    def _plugin_upload_route(self, path):
        """拆 `/api/plugins/<id>/blob/session[/<uid>[/action]]`。"""
        rest = path[len("/api/plugins/"):]
        pid, sep, tail = rest.partition("/blob/session")
        if not sep:
            return None
        pid = _unquote(pid)
        if not tail:
            return pid, "", ""
        if not tail.startswith("/"):
            return None
        uid, _sep2, action = tail[1:].partition("/")
        if action not in ("", "complete", "cancel"):
            return None
        uid = _unquote(uid)
        if not _PLUGIN_BLOB_ID_RE.match(uid):
            return None
        return pid, uid, action

    def _handle_plugin_upload_create(self, st):
        """创建分片会话；按 size 预留配额，未完成前不落正式 blob。"""
        path = self.path.split("?", 1)[0]
        pid = _unquote(path[len("/api/plugins/"):-len("/blob/session")])
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            data = self._read_json(limit=1024)
        except _FsError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": "bad_request"}, status=exc.status)
            return
        size = data.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            self._send_json({"success": False, "error": "size 无效",
                             "code": "bad_request"}, status=400)
            return
        type_ = _plugin_blob_type(data.get("type"))
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if size > quota:
            self._send_json({"success": False, "error": "插件存储配额已满",
                             "code": "quota"}, status=413)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            free = _upload_free_bytes(upload_dir)
            if free is not None and free < size + _UPLOAD_FREE_MARGIN:
                raise _PluginStorageError(507, "磁盘空间不足", "no_space")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                conn.execute("BEGIN IMMEDIATE")
                used = _plugin_storage_used(conn) + _plugin_upload_reserved(conn)
                active = conn.execute(
                    "SELECT COUNT(*) AS n FROM blob_uploads").fetchone()
                if int(active["n"] if active else 0) >= _PLUGIN_UPLOAD_ACTIVE_MAX:
                    conn.rollback()
                    raise _PluginStorageError(429, "已有上传进行中", "busy")
                if used + size > quota:
                    conn.rollback()
                    raise _PluginStorageError(413, "插件存储配额已满", "quota")
                upload_id = secrets.token_urlsafe(18)
                conn.execute(
                    "INSERT INTO blob_uploads(id,size,type,received,created_at)"
                    " VALUES(?,?,?,?,?)",
                    (upload_id, size, type_, 0, time.time()))
                conn.commit()
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob_session",
                        plugin=pid, size=size)
            self._send_json({"success": True, "upload_id": upload_id,
                             "chunk": _PLUGIN_UPLOAD_CHUNK, "offset": 0,
                             "size": size})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_chunk(self, st):
        """追加一块；只接受与 received 严格衔接的 Content-Range。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "") or 0)
        except (TypeError, ValueError):
            self._send_json({"success": False, "error": "Content-Length 无效",
                             "code": "bad_request"}, status=400)
            return
        if length <= 0:
            self._send_json({"success": False, "error": "缺少 Content-Length",
                             "code": "bad_request"}, status=411)
            return
        if length > _PLUGIN_UPLOAD_CHUNK_MAX:
            self._send_json({"success": False, "error": "分片过大",
                             "code": "too_large"}, status=413)
            return
        match = _PLUGIN_UPLOAD_RANGE_RE.match(
            str(self.headers.get("Content-Range") or ""))
        if not match:
            self._send_json({"success": False, "error": "Content-Range 无效",
                             "code": "range"}, status=400)
            return
        start, end, total = (int(match.group(1)), int(match.group(2)),
                             int(match.group(3)))
        if end < start or end - start + 1 != length or end >= total:
            self._send_json({"success": False, "error": "Content-Range 与长度不符",
                             "code": "range"}, status=400)
            return
        conn = None
        part = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                row = conn.execute(
                    "SELECT size,received FROM blob_uploads WHERE id=?",
                    (uid,)).fetchone()
                if row is None:
                    raise _PluginStorageError(404, "上传不存在", "upload")
                if int(row["size"]) != total:
                    raise _PluginStorageError(400, "Content-Range 总大小不符",
                                              "range")
                received = int(row["received"])
                if start != received:
                    raise _PluginStorageError(409, "偏移不匹配", "offset")
                if os.path.islink(part):
                    raise _PluginStorageError(500, "上传目录不可用", "storage_error")
                if os.path.isfile(part):
                    have = os.path.getsize(part)
                    if have < start:
                        raise _PluginStorageError(409, "上传已丢失，请重新开始",
                                                  "offset")
                    if have > start:
                        # 上次写盘后未提交的半截块：截掉，按客户端 offset 重来。
                        with open(part, "r+b") as fh:
                            fh.truncate(start)
                free = _upload_free_bytes(upload_dir)
                if free is not None and free < length + _UPLOAD_FREE_MARGIN:
                    raise _PluginStorageError(507, "磁盘空间不足", "no_space")
                read_chunk = getattr(self.rfile, "read1", None) or self.rfile.read
                remaining = length
                fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    os.lseek(fd, start, os.SEEK_SET)
                    while remaining > 0:
                        chunk = read_chunk(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        view = memoryview(chunk)
                        while view:
                            written = os.write(fd, view)
                            if written <= 0:
                                break
                            view = view[written:]
                        remaining -= len(chunk)
                    if remaining:
                        os.ftruncate(fd, start)
                        raise _PluginStorageError(400, "上传中断", "bad_request")
                    os.fsync(fd)
                finally:
                    os.close(fd)
                conn.execute("UPDATE blob_uploads SET received=? WHERE id=?",
                             (start + length, uid))
                conn.commit()
            self._send_json({"success": True, "offset": start + length,
                             "size": total})
        except _PluginStorageError as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_complete(self, st):
        """块收齐后转正式 blob；失败时把文件挪回 uploads/ 供重试。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "complete":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            blob_dir = _plugin_blob_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            final = os.path.join(blob_dir, uid)
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                row = conn.execute(
                    "SELECT size,type,received FROM blob_uploads WHERE id=?",
                    (uid,)).fetchone()
                if row is None:
                    raise _PluginStorageError(404, "上传不存在", "upload")
                if int(row["received"]) != int(row["size"]):
                    raise _PluginStorageError(409, "上传尚未完成", "incomplete")
                if os.path.islink(part) or not os.path.isfile(part):
                    raise _PluginStorageError(409, "上传文件缺失，请重新开始",
                                              "upload")
                if os.path.getsize(part) != int(row["size"]):
                    raise _PluginStorageError(409, "上传文件不完整", "incomplete")
                if os.path.islink(final) or os.path.lexists(final):
                    raise _PluginStorageError(409, "blob 已存在", "exists")
                os.replace(part, final)
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "INSERT INTO blobs(id,size,type,created_at)"
                        " VALUES(?,?,?,?)",
                        (uid, int(row["size"]), str(row["type"]), time.time()))
                    conn.execute("DELETE FROM blob_uploads WHERE id=?", (uid,))
                    conn.commit()
                except BaseException:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                    try:
                        os.replace(final, part)
                    except OSError:
                        pass
                    raise
            _auth_audit(st.get("data_dir") or "", "plugin_storage_blob",
                        plugin=pid, size=int(row["size"]))
            self._send_json({"success": True, "id": uid,
                             "size": int(row["size"]), "type": str(row["type"])})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except OSError:
            self._send_json({"success": False, "error": "写入失败，请检查磁盘空间",
                             "code": "no_space"}, status=507)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_cancel(self, st):
        """取消会话并删块；幂等。"""
        path = self.path.split("?", 1)[0]
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "cancel":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            upload_dir = _plugin_upload_dir(plugin)
            part = os.path.join(upload_dir, uid + ".part")
            conn = _plugin_storage_open(plugin)
            with _PLUGIN_UPLOAD_LOCK:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM blob_uploads WHERE id=?", (uid,))
                conn.commit()
                try:
                    if not os.path.islink(part):
                        os.unlink(part)
                except OSError:
                    pass
            self._send_json({"success": True})
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        finally:
            if conn is not None:
                conn.close()

    def _handle_plugin_upload_get(self, st, path):
        """续传前查询 offset（登录态）。"""
        route = self._plugin_upload_route(path)
        if route is None or route[2] != "":
            self._send_json({"success": False, "error": "上传不存在"}, status=404)
            return
        pid, uid, _action = route
        plugin = self._plugin_request_plugin(st, pid)
        if not plugin:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        conn = None
        try:
            conn = _plugin_storage_open(plugin)
            row = conn.execute(
                "SELECT size,type,received FROM blob_uploads WHERE id=?",
                (uid,)).fetchone()
        except _PluginStorageError:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
            return
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
            return
        finally:
            if conn is not None:
                conn.close()
        if row is None:
            self._send_json({"success": False, "error": "上传不存在",
                             "code": "upload"}, status=404)
            return
        self._send_json({"success": True, "offset": int(row["received"]),
                         "size": int(row["size"]), "type": str(row["type"])})

    def _handle_plugin_storage(self, st):
        """A2 插件服务端存储；只由主壳 bridge 以登录态同源调用。"""
        raw = self.path.split("?", 1)[0]
        prefix, suffix = "/api/plugins/", "/storage"
        pid = _unquote(raw[len(prefix):-len(suffix)])
        if not pid or "/" in pid:
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        plugin = next((p for p in (st.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self._send_json({"success": False, "error": "插件不存在"}, status=404)
            return
        try:
            data = self._read_json(limit=_PLUGIN_STORAGE_REQUEST_MAX)
        except _FsError as exc:
            code = "batch_too_large" if exc.status == 413 else "bad_request"
            self._send_json({"success": False, "error": exc.message, "code": code},
                            status=exc.status)
            return
        if not isinstance(data, dict):
            self._send_json({"success": False, "error": "JSON 必须是对象",
                             "code": "bad_request"}, status=400)
            return
        op = data.get("op")
        quota = int(st.get("plugin_quota") or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        conn = None
        try:
            conn = _plugin_storage_open(plugin)
            if op == "get":
                store = _plugin_storage_text(data.get("store"), "store", 64,
                                             _PLUGIN_STORE_RE)
                key = _plugin_storage_text(data.get("key"), "key", _PLUGIN_KEY_MAX)
                row = conn.execute(
                    "SELECT value FROM kv WHERE store=? AND key=?",
                    (store, key)).fetchone()
                if row is None:
                    payload = {"success": True, "found": False}
                else:
                    payload = {"success": True, "found": True,
                               "value": json.loads(bytes(row["value"]).decode("utf-8"))}
            elif op == "getAll":
                store = _plugin_storage_text(data.get("store"), "store", 64,
                                             _PLUGIN_STORE_RE)
                limit_raw = data.get("limit")
                if limit_raw is not None:
                    try:
                        limit = int(limit_raw)
                    except (TypeError, ValueError):
                        raise _PluginStorageError(400, "limit 无效", "bad_request")
                    if limit < 1 or limit > _PLUGIN_GETALL_PAGE_ROWS:
                        raise _PluginStorageError(400, "limit 超出范围", "bad_request")
                    cursor = data.get("cursor") or ""
                    if not isinstance(cursor, str) or len(cursor) > _PLUGIN_KEY_MAX:
                        raise _PluginStorageError(400, "cursor 无效", "bad_request")
                    rows = conn.execute(
                        "SELECT key,value FROM kv WHERE store=? AND key>? "
                        "ORDER BY key LIMIT ?", (store, cursor, limit + 1)).fetchall()
                    values, used = [], 0
                    for row in rows:
                        raw = bytes(row["value"])
                        if values and used + len(raw) > _PLUGIN_GETALL_PAGE_MAX:
                            break
                        values.append(json.loads(raw.decode("utf-8")))
                        used += len(raw)
                        if len(values) >= limit:
                            break
                    has_more = len(rows) > len(values)
                    payload = {"success": True, "values": values,
                               "next": rows[len(values) - 1]["key"] if has_more else ""}
                else:
                    total = conn.execute(
                        "SELECT COALESCE(SUM(LENGTH(value)), 0) AS n FROM kv WHERE store=?",
                        (store,)).fetchone()
                    if int(total["n"] if total else 0) > _PLUGIN_GETALL_MAX:
                        raise _PluginStorageError(
                            413, "getAll 结果过大，请减少数据或改用分页接口", "too_large")
                    rows = conn.execute(
                        "SELECT value FROM kv WHERE store=? ORDER BY key",
                        (store,)).fetchall()
                    payload = {"success": True,
                               "values": [json.loads(bytes(r["value"]).decode("utf-8"))
                                          for r in rows]}
            elif op in ("put", "delete", "clear"):
                _plugin_storage_apply(conn, [dict(data)], quota,
                                      _PLUGIN_STORAGE_ENTRY_MAX)
                _plugin_blob_gc(conn, plugin)
                payload = {"success": True}
                _auth_audit(st.get("data_dir"), "plugin_storage",
                            plugin=pid, op=op)
            elif op == "batch":
                count = _plugin_storage_apply(conn, data.get("ops"), quota,
                                              _PLUGIN_STORAGE_ENTRY_MAX)
                _plugin_blob_gc(conn, plugin)
                payload = {"success": True, "count": count}
                _auth_audit(st.get("data_dir"), "plugin_storage",
                            plugin=pid, op="batch", count=count)
            else:
                raise _PluginStorageError(400, "未知 op", "bad_request")
            self._send_json(payload)
        except _PluginStorageError as exc:
            self._send_json({"success": False, "error": exc.message,
                             "code": exc.code}, status=exc.status)
        except sqlite3.Error:
            self._send_json({"success": False, "error": "插件存储不可用",
                             "code": "storage_error"}, status=500)
        except (OSError, ValueError):
            self._send_json({"success": False, "error": "插件存储数据不可用",
                             "code": "storage_error"}, status=500)
        finally:
            if conn is not None:
                conn.close()

    def _send_plugin_401(self):
        state = self._state() or {}
        body, nonce = _plugin_401_page(
            _accent_current(state.get("data_dir") or ""))
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _plugin_401_csp(nonce))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _serve_plugin_path(self, path, base):
        """static 插件由主站托管 `/apps/<id>/`；无 gateway/端口。"""
        raw = _unquote(path.split("?", 1)[0])
        if not raw.startswith("/apps/"):
            return False
        rest = raw[len("/apps/"):]
        pid, sep, rel = rest.partition("/")
        if not pid:
            self.send_error(404)
            return True
        if not sep:
            self._send_plugin_401()
            return True
        plugin = next((p for p in (base.get("plugins") or [])
                       if p.get("id") == pid), None)
        if (not plugin or plugin.get("origin_kind") != "path"
                or not plugin.get("available")):
            self.send_error(404)
            return True
        token, sep2, sub = rel.partition("/")
        if not sep2:
            self._send_plugin_401()
            return True
        if not _plugin_path_verify(base.get("pv_secret"), pid, _unquote(token)):
            self._send_plugin_401()
            return True
        rel = _unquote(sub)
        if "\x00" in rel:
            self.send_error(404)
            return True
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            self.send_error(404)
            return True
        root = os.path.realpath(plugin.get("assets_path") or "")
        entry = plugin.get("entry") or "index.html"
        target = os.path.join(root, *parts) if parts else root
        try:
            real = os.path.realpath(target)
            if os.path.commonpath([root, real]) != root:
                self.send_error(404)
                return True
        except (OSError, ValueError):
            self.send_error(404)
            return True
        if os.path.isdir(real):
            target = os.path.join(root, *entry.split("/"))
            try:
                real = os.path.realpath(target)
                if os.path.commonpath([root, real]) != root:
                    raise ValueError
            except (OSError, ValueError):
                self.send_error(404)
                return True
        elif not os.path.isfile(real):
            # SPA 路由回退；带扩展名的资源缺失不做回退，避免掩盖坏资产。
            if parts and "." in parts[-1]:
                self.send_error(404)
                return True
            target = os.path.join(root, *entry.split("/"))
            try:
                real = os.path.realpath(target)
                if os.path.commonpath([root, real]) != root:
                    raise ValueError
            except (OSError, ValueError):
                self.send_error(404)
                return True
        if os.path.islink(target) or not os.path.isfile(real):
            self.send_error(404)
            return True
        try:
            size = os.path.getsize(real)
            fh = open(real, "rb")
        except OSError:
            self.send_error(404)
            return True
        ctype = mimetypes.guess_type(real)[0] or _CONTENT_TYPES.get(
            os.path.splitext(real)[1].lower(), "application/octet-stream")
        is_html = ctype.startswith("text/html")
        # SVG/XHTML/XML 顶层打开也是可执行文档，必须与 HTML 一样加 sandbox。
        is_doc = is_html or ctype.split(";", 1)[0].strip().lower() in (
            "image/svg+xml", "application/xhtml+xml",
            "application/xml", "text/xml")
        # HTML 文档注入 launch 握手脚本（带 nonce，读 iframe URL 的
        # peek-launch）。第三方文档被导航进 iframe 后拿不到该 nonce，不能接管 bridge；
        # 插件磁盘资产不改，只改本次响应。超过 4 MiB 的 HTML 跳过注入。
        body = None
        inject_nonce = ""
        if is_html and size <= _PLUGIN_INLINE_MAX:
            try:
                body = fh.read()
            except OSError:
                body = None
            if body is not None:
                inject_nonce = _csp_nonce()
                script = (
                    '<script nonce="%s">(function(){try{'
                    'var m=location.search.match(/[?&]peek-launch=([^&]+)/);'
                    'if(!m)return;window.addEventListener("load",function(){'
                    'window.parent.postMessage({peek:1,kind:"hello",'
                    'launch:decodeURIComponent(m[1])},"*");});}catch(e){}})();'
                    '</script>' % inject_nonce)
                marker = b"</head>"
                idx = body.lower().find(marker)
                if idx >= 0:
                    body = body[:idx] + script.encode("utf-8") + body[idx:]
                else:
                    body = script.encode("utf-8") + body
                size = len(body)
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            # sandbox 文档是 opaque origin；脚本/CSS 子资源在部分浏览器会被 ORB
            # 当作跨源 no-cors 拦截。显式 CORS + CORP，鉴权仍由 session 前置完成。
            self.send_header("Access-Control-Allow-Origin", "null")
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
            self.send_header("Vary", "Origin")
            if is_doc:
                self.send_header("Content-Security-Policy",
                                 _plugin_path_csp(plugin, html=True,
                                                  nonce=inject_nonce or None))
            self.end_headers()
            if self.command != "HEAD":
                if body is not None:
                    self.wfile.write(body)
                else:
                    shutil.copyfileobj(fh, self.wfile, 64 * 1024)
        finally:
            fh.close()
        return True

# === peekserver module: routes_base.py ===
# routes_base.py — 服务路由基类 + 组装
# 方法体原样搬移，self 语义不变；组合见 routes_base._ServiceHandler。

import hmac
import json
import os
import re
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
        _auth_audit,
        _auth_audit_throttled,
        _auth_clear_failures,
        _auth_clear_ip_failures,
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
            self._render_hosting_folder(entry, folder, token,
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

    def _render_hosting_folder(self, entry, folder, token, accent=None):
        """文件夹公开列表：递归平铺相对路径；全部只下载，不做同源预览。"""
        items, _truncated = _hosting_scan(folder)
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
        if not csrf_form or not csrf_cookie or not hmac.compare_digest(csrf_form, csrf_cookie):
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
        ip_wait = _auth_ip_lock_left(base["data_dir"], username, ip_key)
        if ip_wait > 0:
            # 同一来源 IP 的锁定优先，且不再推进全局计数。
            _auth_audit_throttled(base["data_dir"], "login_locked", username=username,
                                  ip=ip, scope="ip", wait=int(ip_wait))
            self._login_redirect(base, "locked", next_path, wait=max(1, int(ip_wait)))
            return
        wait = _auth_lock_status(base["data_dir"], username)
        if wait > 0:
            _auth_audit_throttled(base["data_dir"], "login_locked", username=username,
                                  ip=ip, scope="global", wait=int(wait))
            self._login_redirect(base, "locked", next_path, wait=max(1, int(wait)))
            return
        user = _auth_verify_user(base["data_dir"], username, password)
        if user is None:
            # 只有该来源首次失败才推进全局计数；其余只累加来源自己的计数，
            # 因此单 IP（IPv6 按 /64 归并）无法把管理员锁到 1h/24h 档。
            ip_lock, first_for_ip = _auth_record_ip_failure(
                base["data_dir"], username, ip_key, max_failures, steps[0])
            lock = (_auth_record_failure(base["data_dir"], username, max_failures, steps)
                    if first_for_ip else 0)
            _auth_audit(base["data_dir"], "login_failed", username=username, ip=ip,
                        global_counted=bool(first_for_ip))
            time.sleep(0.08)
            wait = max(int(ip_lock), int(lock))
            if wait > 0:
                _auth_audit_throttled(base["data_dir"], "login_locked", username=username,
                                      ip=ip, scope="ip" if ip_lock else "global",
                                      seconds=wait)
                self._login_redirect(base, "locked", next_path, wait=wait)
            else:
                self._login_redirect(base, "bad", next_path)
            return
        _auth_clear_failures(base["data_dir"], username)
        _auth_clear_ip_failures(base["data_dir"], username)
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
        return bool(token and expected and hmac.compare_digest(token, expected))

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
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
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
        if not csrf or not expected or not hmac.compare_digest(csrf, expected):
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
        # **不复制** base。`next_key`/`next_dir` 是整数，浅拷贝后递增只写副本，
        # 下一请求又从旧值取号，导致不同目录的同名文件拿到同一个 key。session 字段直接
        # 挂在共享 state 上（单管理员；并发请求同属一个会话）。
        st = base
        st.update(session)
        st["csrf"] = session["csrf"]
        st["username"] = session["username"]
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
        # 同 GET，共享 state，保证 /ls、上传、刷新取号连续。
        st = base
        st.update(session)
        st["csrf"] = session["csrf"]
        st["username"] = session["username"]
        self._request_state = st
        if not _auth_origin_ok(self):
            self.send_error(403)
            return
        # 0.41.1：索引代数校验。页面把 window.DS_EPOCH 随写请求回传；重建/重启后
        # 旧页面仍是旧值 → 409，避免 key/dir_id 在另一份索引里指向别的文件/目录。
        # 不带该头的脚本调用保持兼容（/logout、只读 /zip 除外）。
        if path not in ("/logout", "/zip"):
            sent_epoch = self.headers.get("X-State-Epoch", "")
            if sent_epoch and not hmac.compare_digest(
                    sent_epoch, str(st.get("epoch") or "")):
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
        # 分享/托管 token 是 bearer 凭据，访问日志里必须脱敏。
        line = fmt % args
        line = re.sub(r"/s/[A-Za-z0-9_-]{12,}", "/s/<redacted>", line)
        line = re.sub(r"/h/[A-Za-z0-9_-]{12,}", "/h/<redacted>", line)
        # /pv 与 /apps 的 launch token 也是 bearer capability，不能明文落日志。
        line = re.sub(r"/pv/\d+\.[^/\s\"']+", "/pv/<redacted>", line)
        line = re.sub(r"/apps/([^/\s\"']+)/\d+\.[A-Za-z0-9_-]+",
                      r"/apps/\1/<redacted>", line)
        # blob id 也是插件私有数据的地址，日志里不落明文。
        # 分片会话 id 同样脱敏（complete/cancel 后缀保留）。
        line = re.sub(r"/api/plugins/([^/\s\"']+)/blob/session/[A-Za-z0-9_-]+",
                      r"/api/plugins/\1/blob/session/<redacted>", line)
        line = re.sub(r"/api/plugins/([^/\s\"']+)/blob/[A-Za-z0-9_-]+",
                      r"/api/plugins/\1/blob/<redacted>", line)
        print("[http] %s" % line, file=sys.stderr, flush=True)


class _ServiceHandler(_ShareRoutes, _PluginRoutes, _FileRoutes, _ServiceBase):
    """组装后的常驻服务路由。"""

    pass

# === peekserver module: service_core.py ===
# service_core.py — 常驻服务骨架：单实例锁/有界线程服务器/_ServiceServer/run_service
# 只做绑定、线程、关闭与启动编排；HTTP 路由在 routes_base.py 与 routes_*.py，
# 索引状态在 preview.py。

import http.server
import os
import secrets
import signal
import sys
import threading

try:
    from .auth import (
        _auth_has_user,
        _auth_init,
    )
    from .config import (
        _PLUGIN_STORAGE_QUOTA_DEFAULT,
        _service_data_dir,
        _service_host,
        _service_port,
        _validate_allow_roots,
    )
    from .core import (
        _cleanup_stale_temps,
        _cleanup_stale_temps_bg,
        _display_host,
        _ensure_dir_700,
        _within_roots,
    )
    from .plugins import (
        _ensure_plugins_dir,
        _load_plugins,
        _plugin_upload_sweep,
        _plugin_upload_sweeper,
    )
    from .preview import (
        _bind_error_detail,
        _PreviewHandler,
        _service_state,
    )
    from .routes_base import (
        _ServiceHandler,
    )
    from .service_config import (
        _config_auth,
        _config_hosting,
        _config_plugin_quota,
        _config_plugins_dir,
        _config_roots,
        _config_server_name,
        _config_trash,
        _config_unknown_keys,
        _config_upload,
        _load_service_config,
        _service_name,
    )
    from .settings import (
        _load_seen_roots,
        _load_settings,
        _removed_roots,
        _save_seen_roots,
    )
    from .shares import (
        _share_purge,
        _share_reset_on_start,
        _share_sweeper,
    )
    from .trash import (
        _trash_sweeper,
    )
    from .upload import (
        _UPLOAD_DEFAULT_MAX,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


# 每连接一线程，必须给并发连接设上限；满时直接 503，避免匿名慢连接
# 把线程/fd 打满（`timeout` 只限制单连接空闲时长，不限制连接条数）。
_SERVICE_MAX_CONNECTIONS = 128


_SERVICE_LOCK_NAME = "service.lock"


def _acquire_service_lock(data_dir):
    """数据目录单实例锁（flock，进程退出自动释放）。返回 fd。"""
    path = os.path.join(data_dir, _SERVICE_LOCK_NAME)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        raise ValueError("无法创建服务锁 %s: %s" % (path, e))
    try:
        import fcntl
    except ImportError:
        os.close(fd)
        raise ValueError("服务模式需要 POSIX 文件锁（fcntl）；Windows 请用 WSL 或 serve 预览")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ValueError("另一个 PeekServer 实例正在使用数据目录: %s" % data_dir)
    try:
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % os.getpid()).encode("ascii"))
        os.fsync(fd)
    except OSError:
        pass
    return fd


def _release_service_lock(fd):
    try:
        os.close(fd)
    except OSError:
        pass


class _BoundedThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """有界连接槽的 ThreadingHTTPServer。

    `ThreadingMixIn` 每 accept 一个连接就起一个线程；`timeout` 只能让单连接在
    60s 空闲后断开，挡不住“同时开 N 条连接保持慢发”的匿名耗尽。这里用
    `BoundedSemaphore` 限制同时处理的连接数，满时直接 503 + close，不进入排队。
    """

    def __init__(self, addr, handler, max_connections=_SERVICE_MAX_CONNECTIONS):
        self.max_connections = max(1, int(max_connections))
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\n"
                                b"Connection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class _ServiceServer:

    """常驻 HTTP 服务：绑定、线程、关闭；状态只活在内存，重启后重建。"""

    def __init__(self, roots, host, port, data_dir, auth, upload=None, trash=None,
                 name="", hosting=None, plugins_dir=None, plugin_quota=None,
                 protected_paths=None):
        self.roots = roots
        self.host = host
        self.port = port
        self.data_dir = data_dir
        self.auth = auth
        self.upload = upload or {"max_bytes": _UPLOAD_DEFAULT_MAX}
        # 保留期默认关闭（0）；这里与 `_config_trash` 保持同一默认，
        # 避免未显式传 config 的构造路径静默启用 30 天硬删。
        self.trash = trash or {"retention_days": 0}
        self.hosting = hosting or {"public_base": ""}
        self.plugins_dir = plugins_dir or os.path.join(data_dir, "plugins")
        # 服务自身数据/插件目录永远不发布、不写；config 目录由调用方补。
        protected = list(protected_paths or [])
        protected.extend([data_dir, self.plugins_dir])
        # 上次进程被杀/重启可能留下大临时文件；启动时先清顶层遗留。
        stale = _cleanup_stale_temps([root["path"] for root in roots])
        if stale:
            print("[run] 清理遗留临时文件 %d 个" % stale, file=sys.stderr, flush=True)
        # 子目录里的带标记遗留有界后台清理；不阻塞启动。
        threading.Thread(target=_cleanup_stale_temps_bg,
                         args=([root["path"] for root in roots],), daemon=True).start()
        self.state = _service_state(roots, protected_paths=protected)
        self.state["name"] = name
        self.state["pv_secret"] = secrets.token_bytes(32)
        # 分享解锁签名密钥持久化；启动时顺手清掉超过保留期的旧分享。
        _share_purge(data_dir)
        self.state["auth"] = auth
        self.state["data_dir"] = data_dir
        self.state["upload"] = self.upload
        self.state["trash"] = self.trash
        self.state["hosting_public_base"] = (self.hosting or {}).get("public_base", "")
        # app 插件清单只在启动时读取；新增/修改后重启生效。
        self.plugins = _load_plugins(self.plugins_dir)
        self.state["plugins"] = self.plugins
        self.state["plugin_quota"] = int(plugin_quota or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if self.plugins:
            print("[plugins] 已加载 %d 个 app 插件：%s"
                  % (len(self.plugins), ", ".join(p["title"] for p in self.plugins)),
                  file=sys.stderr, flush=True)
        self.port_actual = None
        self._httpd = None
        self._thread = None

    def _prepare_plugins(self):
        """static 插件只准备 data 目录并标记 available；没有 gateway/端口。"""
        for plugin in self.plugins:
            data_path = plugin.get("data_path")
            if data_path:
                try:
                    os.makedirs(data_path, mode=0o700, exist_ok=True)
                    os.chmod(data_path, 0o700)
                except OSError as exc:
                    print("[plugins] %s 数据目录不可用：%s" % (plugin["id"], exc),
                          file=sys.stderr, flush=True)
                    plugin["available"] = False
                    continue
            plugin["available"] = True

    def start(self):
        try:
            httpd = _BoundedThreadingHTTPServer(
                (self.host, self.port), _ServiceHandler,
                max_connections=_SERVICE_MAX_CONNECTIONS)
        except OSError as e:
            raise ValueError(_bind_error_detail(self.host, self.port, e))
        httpd.daemon_threads = True
        _PreviewHandler.state = self.state
        self._httpd = httpd
        self.port_actual = httpd.server_address[1]
        self._thread = threading.Thread(target=httpd.serve_forever,
                                        kwargs={"poll_interval": 0.2}, daemon=True)
        self._thread.start()
        self._prepare_plugins()
        # 启动先清超龄的未完成分片会话，避免断点续传数据长期占配额。
        try:
            _plugin_upload_sweep(self.plugins)
        except Exception:
            pass
        return self

    def close(self):
        httpd, self._httpd = self._httpd, None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except OSError:
                pass
        if _PreviewHandler.state is self.state:
            _PreviewHandler.state = None


def run_service(allow, host=None, port=None, data_dir=None, allow_root_user=False,
                config_path=None, name=None):
    """启动常驻服务（前台阻塞，直到 SIGTERM/SIGINT）。

    配置优先级：CLI > 环境变量 > JSON 配置文件 > 默认值；`--allow` 非空时覆盖配置 roots。
    返回退出信息；输入/绑定错误抛 ValueError（CLI 转成退出码 1）。
    """
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        if not allow_root_user:
            raise ValueError("服务模式默认拒绝以 root 运行；请用专用非 root 用户，"
                             "或显式加 --allow-root-user（仅容器/受控环境）")
        print("[WARN] 以 root 运行 PeekServer；请确认允许根与数据目录的权限边界",
              file=sys.stderr, flush=True)
    cfg, cfg_file = _load_service_config(config_path)
    unknown_cfg = _config_unknown_keys(cfg)
    if unknown_cfg:
        print("[WARN] 配置含未知键，已忽略：%s" % "、".join(unknown_cfg),
              file=sys.stderr, flush=True)
    cfg_server = cfg.get("server") or {}
    if not isinstance(cfg_server, dict):
        raise ValueError("配置 server 必须是对象")
    if name is None:
        env_name = os.environ.get("PEEKSERVER_NAME")
        name = env_name if env_name else _config_server_name(cfg)
    name = _service_name(name)
    cfg_roots = _config_roots(cfg, os.path.dirname(cfg_file))
    roots = _validate_allow_roots(allow if allow else cfg_roots)
    host = host if host is not None else (os.environ.get("PEEKSERVER_HOST")
                                          or cfg_server.get("host"))
    port = port if port is not None else (os.environ.get("PEEKSERVER_PORT")
                                          or cfg_server.get("port"))
    bind_host = _service_host(host)
    bind_port = _service_port(port)
    data_dir = _service_data_dir(data_dir)
    plugins_dir, plugins_src = _config_plugins_dir(cfg, data_dir,
                                                   os.path.dirname(cfg_file))
    plugin_quota = _config_plugin_quota(cfg)
    _ensure_plugins_dir(plugins_dir)
    auth = _config_auth(cfg)
    upload = _config_upload(cfg)
    trash = _config_trash(cfg)
    hosting = _config_hosting(cfg)
    # 保留期来源三态 ui > config > default；config 值单独留一份，
    # 供 UI「reset」删掉 settings 覆盖后回落。
    trash_cfg_days = trash["retention_days"]
    trash_cfg_src = "config" if "trash" in cfg else "default"
    trash_src = trash_cfg_src
    settings = _load_settings(data_dir)
    if "trash_retention_days" in settings:
        try:
            stored = int(settings["trash_retention_days"])
            if 0 <= stored <= 365:
                trash["retention_days"] = stored
                trash_src = "ui"
        except (TypeError, ValueError):
            pass
    _ensure_dir_700(data_dir)
    # 允许根可以包含服务自身目录（尊重显式 --allow），但这些目录永远不发布、
    # 不写；启动时把重叠与 home 根的风险说清楚，而不是替操作者硬性拒绝。
    protected_paths = [data_dir, cfg_file if cfg_file else "", plugins_dir]
    root_paths = [root["path"] for root in roots]
    overlap = []
    for raw in protected_paths:
        if not raw:
            continue
        try:
            real = os.path.realpath(raw)
        except OSError:
            continue
        if _within_roots(real, root_paths) and real not in overlap:
            overlap.append(real)
    if overlap:
        print("[WARN] 允许根包含服务自身数据/配置/插件目录（已隐藏且只读）：",
              file=sys.stderr, flush=True)
        for path in overlap:
            print("  %s" % path, file=sys.stderr, flush=True)
        print("  建议把 --allow 指向专用目录；服务只保护自身目录，不替用户判断其它文件。",
              file=sys.stderr, flush=True)
    home = os.path.realpath(os.path.expanduser("~"))
    if home in root_paths:
        print("[WARN] 允许根包含用户 home；开启 show_hidden 会列出 .ssh/.config 等"
              "隐藏目录，请自行确认风险", file=sys.stderr, flush=True)
    # 上次记录的根若已被移除，其 .trash 不再被扫描；提示一次后更新记录。
    removed = _removed_roots(_load_seen_roots(data_dir),
                             [root["path"] for root in roots])
    if removed:
        print("[WARN] 检测到 %d 个已移除的根，其 .trash 不再被扫描：" % len(removed),
              file=sys.stderr, flush=True)
        for rec in removed:
            print("  %s" % rec["path"], file=sys.stderr, flush=True)
        print("  查看：peekserver trash list --root-path '<目录>'",
              file=sys.stderr, flush=True)
        print("  清理：peekserver trash empty --root-path '<目录>' --yes",
              file=sys.stderr, flush=True)
    _auth_init(data_dir)
    if not _auth_has_user(data_dir, auth["username"]):
        raise ValueError("未初始化管理员：先运行 `peekserver user set-password "
                         "--data-dir %s`" % data_dir)
    lock_fd = _acquire_service_lock(data_dir)
    service = None
    stop = threading.Event()

    def _stop(signum, frame):
        stop.set()

    old_term = old_int = None
    try:
        # 清分享/覆盖 roots.json 必须在单实例锁之后，避免误启第二个实例
        # 或启动失败路径清掉运行中实例的链接。
        _save_seen_roots(data_dir, [{"path": root["path"], "name": root["name"]}
                                   for root in roots])
        released = _share_reset_on_start(data_dir)
        if released:
            print("[run] 已释放 %d 条链接（重启即失效）" % released,
                  file=sys.stderr, flush=True)
        service = _ServiceServer(roots, bind_host, bind_port, data_dir, auth,
                                 upload, trash, name=name, hosting=hosting,
                                 plugins_dir=plugins_dir, plugin_quota=plugin_quota,
                                 protected_paths=protected_paths)
        # 来源与 config 回退值随 state 下发；在 start() 前写入，避免首个请求读不到。
        service.state["trash_src"] = trash_src
        service.state["trash_cfg_days"] = trash_cfg_days
        service.state["trash_cfg_src"] = trash_cfg_src
        service.start()
        old_term = signal.signal(signal.SIGTERM, _stop)
        old_int = signal.signal(signal.SIGINT, _stop)
        url_host = _display_host(bind_host)
        url = "http://%s:%d/" % (url_host, service.port_actual)
        if bind_host not in ("127.0.0.1", "::1", "localhost"):
            print("[WARN] 绑定非回环地址：HTTP 明文，密码/session 可能被窃听；"
                  "仅限可信局域网/VPN，公网请用 Caddy/Nginx 终止 TLS", file=sys.stderr,
                  flush=True)
        print("PeekServer 服务已启动：%s" % url, flush=True)
        print("  允许根：%s" % "、".join(root["path"] for root in roots), flush=True)
        print("  配置文件：%s%s" % (cfg_file, "" if os.path.isfile(cfg_file)
                                     else "（不存在，使用默认值）"), flush=True)
        print("  数据目录：%s" % data_dir, flush=True)
        print("  插件目录：%s（来源 %s）" % (plugins_dir, plugins_src), flush=True)
        print("  管理员：%s（登录页 /login）" % auth["username"], flush=True)
        print("  回收站保留：%s（来源 %s）" % (
            "不自动清理" if not trash["retention_days"]
            else "%d 天" % trash["retention_days"], trash_src), flush=True)
        print("  按 Ctrl+C 或 SIGTERM 停止", flush=True)
        threading.Thread(target=_trash_sweeper,
                         args=(roots, trash, data_dir, stop),
                         daemon=True).start()
        threading.Thread(target=_share_sweeper,
                         args=(data_dir, stop),
                         daemon=True).start()
        threading.Thread(target=_plugin_upload_sweeper,
                         args=(service.plugins, stop),
                         daemon=True).start()
        stop.wait()
        print("PeekServer 服务已停止", flush=True)
        return {"success": True, "url": url, "host": bind_host,
                "port": service.port_actual, "roots": roots}
    finally:
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)
        if old_int is not None:
            signal.signal(signal.SIGINT, old_int)
        stop.set()
        if service is not None:
            service.close()
        _release_service_lock(lock_fd)

# === peekserver module: server.py ===
# server.py — 包模式 facade
# 实现已按域拆到 core/auth/trash/upload/fs/settings/service_config/shares/hosting/
# plugins/preview/preview_daemon/routes_*/service_core；build.sh 仍把它们拼成单文件
# peekserver.py。本模块只保留 cli.py 与包模式回归需要的兼容导出，避免外部代码
# `from peekserver import server` 时拿不到历史符号。
# 合并模式（单文件产物）下相对导入必然 ImportError，名字由先拼接的模块提供；
# 包模式经下面的 try-import 解析。不要在这里写业务逻辑。

try:
    from .config import _PEEK_VERSION  # noqa: E402, F401
    from .preview_daemon import (  # noqa: E402, F401
        _script_path,
        preview_version_mismatch,
    )
    from .routes_base import _ServiceHandler  # noqa: E402, F401
    from .service_core import run_service  # noqa: E402, F401
except ImportError:
    pass  # 合并模式：各模块已在全局空间

# === peekserver module: cli.py ===
# cli.py — peek 命令行入口（单文件产物的 main）
# 与 ds 的边界：ds 保留 serve_preview / close_preview 两个工具名，执行体调用本 CLI 的
# `serve`/`close` 子命令；预览会话状态文件仍是 `~/.ds/.preview.json`。
# **marks 队列已退役**：ds 改为接收用户在页面「paths」里复制的路径列表。
# 输出契约：人类模式打印可读信息；`--json` 打印**单行 JSON**（ds 用 json.loads 解析）。
# 退出码：0 成功；1 失败（错误信息走 stderr，ds 按失败处理）。

import argparse
import getpass
import http.client
import json as _json
import os
import shutil
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

# 包模式（`pip install -e .` / `python -m peekserver`）的符号解析：CLI 调用的服务
# 符号由各域模块提供、版本号由 config.py 提供。**缺了这段，包模式整体 NameError**——
# 而合并产物（build.sh 按 ORDER 拼接）里名字已在全局空间，相对导入必然 ImportError，
# 故与 server.py 对 `.config` 的同款写法吞掉。静态分析看不到这层，故 pyproject 对 cli.py
# 豁免 F821（跨模块引用）+ 这里的 E402/F401。
try:
    from .auth import _auth_init, auth_set_password, auth_unlock  # noqa: E402, F401
    from .config import (  # noqa: E402, F401
        _PEEK_VERSION,
        _peekserver_data_dir,
        _validate_allow_roots,
    )
    from .core import _read_state  # noqa: E402, F401
    from .fs import _fs_empty_trash, _fs_restore, _FsError  # noqa: E402, F401
    from .hosting import (  # noqa: E402, F401
        _hosting_cap_mode,
        _hosting_publish_paths,
        _hosting_set_cap,
        _HostingError,
    )
    from .preview_daemon import (  # noqa: E402, F401
        close_preview_tool,
        preview_active,
        preview_run_daemon,
        preview_sweep,
        serve_preview_files,
        shutdown_preview,
    )
    from .service_config import (  # noqa: E402, F401
        _config_hosting,
        _config_roots,
        _load_service_config,
        service_auth_username,
        service_config_init,
        service_config_path,
        service_config_show,
        service_config_validate,
    )
    from .service_core import run_service  # noqa: E402, F401
    from .settings import (  # noqa: E402, F401
        _ACCENT_NAMES,
        _FILTER_SETS_MAX,
        _accent_current,
        _accent_set,
        _filter_sets_list,
        _filter_sets_set,
        _filter_sets_unset,
        _load_seen_roots,
        _retired_root,
    )
    from .shares import _share_create, _ShareError  # noqa: E402, F401
    from .trash import _trash_scan  # noqa: E402, F401
except ImportError:
    pass  # 合并模式：名字由先拼接的模块提供（build.sh ORDER）


def _emit(payload, as_json, human_fn):
    """按模式输出：JSON 模式打单行 JSON；人类模式交给 human_fn。"""
    if payload is None:
        payload = {"success": True}
    ok = bool(payload.get("success", True))
    if as_json:
        print(_json.dumps(payload, ensure_ascii=False))
    else:
        human_fn(payload)
    return 0 if ok else 1


def _cmd_serve(args):
    res = serve_preview_files(args.paths or [os.getcwd()],
                              ttl_minutes=args.ttl, recursive=args.recursive,
                              host=args.host, port=args.port,
                              upload=args.upload, overwrite=args.overwrite)

    def human(r):
        if not r.get("success"):
            print("[ERROR] %s" % r.get("error", "预览服务启动失败"), file=sys.stderr)
            return
        print(r["url"])
        # 目录是一等条目——只有子目录、没有直属文件时 `served` 为 0，
        # 只说"可服务 0 个文件"会让人以为没东西可看；有可进入的目录就如实说一句
        # （`--json` 的 `dirs` 字段同源）。
        dirs = r.get("dirs") or 0
        print("  可服务 %s 个文件%s，%s 页；%s"
              % (r.get("served"), "、%s 个目录可进入" % dirs if dirs else "",
                 r.get("pages"), r.get("ttl_note") or "TTL 自动关闭"))
        if r.get("upload"):
            print("  可上传：%s%s" % (r.get("upload_dir") or "",
                  "（允许覆盖同名文件）" if r.get("overwrite") else "（同名 409）"))
        #：绑非回环（已暴露）时点明安全组要放行的端口——云主机/NAT 上最常见的坑
        # 是"链接发出去了但安全组没放行"。走 stderr：stdout 仍只有 URL（脚本契约）。
        if r.get("sg_hint"):
            print("  %s" % r["sg_hint"], file=sys.stderr)
        if r.get("truncated"):
            print("  [WARN] 超出上限被截断 %s 个文件" % r["truncated"])
        # 绑了 0.0.0.0 却探测不到局域网 IP 时，链接停在 127.0.0.1——**他机连不上**。
        # 这条警告只写在 `--json` 的 hint 里等于没写（终端才是主路径），必须打出来。
        if r.get("host") in ("0.0.0.0", "::") and str(r.get("url", "")).startswith("http://127."):
            print("  [WARN] 探测不到本机局域网 IP，上面的链接只对本机有效——"
                  "请显式指定：peekserver serve --host <你的IP>（或设 PEEK_HOST）", file=sys.stderr)
        #：绑回环时浏览器可能不在本机（SSH 远端 / VPS / NAT 主机）——把
        # **客户端侧**的 `ssh -L` 命令原样打出来供复制。走 stderr：stdout 仍只有 URL
        # （脚本契约），需要机器消费时用 `--json` 的 `tunnel` 字段。
        tunnel = r.get("tunnel")
        if tunnel:
            print("  %s" % tunnel, file=sys.stderr)
            print("    在**你自己的电脑**上执行上面这条命令，再打开上面的链接"
                  "（URL 里的 token 在隧道里原样保留）。", file=sys.stderr)
    return _emit(res, args.json, human)


def _cmd_close(args):
    #：--all 落实"全部"——除状态文件里的当前会话外，还扫进程表收孤儿 daemon
    res = shutdown_preview(all_sessions=True) if args.all else close_preview_tool()

    def human(r):
        if not r.get("success"):
            print("[ERROR] %s" % r.get("error", "关闭失败"))
            return
        if args.all:
            killed = r.get("killed") or []
            print("已关闭（含 %d 个孤儿 daemon）" % len(killed) if killed else "已关闭")
        else:
            print("已关闭")
    return _emit(res, args.json, human)


def _cmd_status(args):
    # preview_active() 只回答"在不在"；URL/TTL 等细节在状态文件里
    st = _read_state()
    alive = preview_active()
    res = {"success": True, "active": alive, "state": st if alive else None}

    def human(r):
        if not r["active"]:
            print("（无活动预览）")
            return
        d = r["state"] or {}
        host = d.get("display_host") or d.get("host") or "127.0.0.1"
        url = "http://%s:%s/%s/" % (host, d.get("port"), d.get("token"))
        print("%s  pid=%s  ttl=%s分钟" % (url, d.get("pid"), d.get("ttl_minutes")))
    return _emit(res, args.json, human)


def _cmd_sweep(args):
    res = preview_sweep()

    def human(r):
        print("清扫完成：%s" % _json.dumps(r, ensure_ascii=False))
    return _emit(res, args.json, human)


def _cmd_filter_set(args):
    """新增/同名覆盖筛选集；`=` 是可选分隔符。"""
    exts = [x for x in args.exts if x != "="]
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_set(data_dir, args.name, exts)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    key = args.name.strip().casefold()
    target = next((s for s in sets if s["name"].casefold() == key), None)

    def human(r):
        if target:
            print("[OK] set %s: %s" % (target["name"], " ".join(target["exts"])))
        else:
            print("[OK] set: %d sets" % len(r.get("sets") or []))
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, human)


def _cmd_filter_unset(args):
    """按名称删除筛选集；全部自定义集合都可删。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_unset(data_dir, args.name)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, lambda r: print("[OK] unset %s" % args.name))


def _cmd_filter_sets(args):
    """列出当前筛选集。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_list(data_dir)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1

    def human(r):
        rows = r.get("sets") or []
        if not rows:
            print("(no filter sets)")
            return
        width = max(6, max(len(s["name"]) for s in rows))
        print("%-*s  %s" % (width, "NAME", "EXTENSIONS"))
        for item in rows:
            print("%-*s  %s" % (width, item["name"], " ".join(item["exts"])))
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, human)


def _cmd_accent(args):
    """切换界面强调色；无参显示当前与可选值。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    if not args.name:
        current = _accent_current(data_dir)
        payload = {"success": True, "accent": current,
                   "choices": list(_ACCENT_NAMES)}

        def human(r):
            print("accent: %s" % r["accent"])
            print("available: %s" % " ".join(r["choices"]))
        return _emit(payload, args.json, human)
    name, error = _accent_set(data_dir, args.name)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    return _emit({"success": True, "accent": name}, args.json,
                 lambda r: print("[OK] accent: %s" % r["accent"]))


# 公开子命令名（未写子命令时据此判断"其实是 serve"）
_SUBCOMMANDS = frozenset({"serve", "run", "user", "close", "status", "sweep",
                          "set", "unset", "sets", "accent",
                          "config", "trash", "link", "daemon"})


def _cmd_config_path(args):
    """打印实际配置文件路径（不创建、不读取）。"""
    payload = {"success": True, "path": service_config_path(args.config)}
    return _emit(payload, args.json, lambda r: print(r["path"]))


def _cmd_config_init(args):
    """生成完整配置模板；默认不覆盖，`--allow` 可种子 roots。"""
    try:
        res = service_config_init(args.config, args.allow, args.force)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("[OK] 已写入 %s" % r["path"])
        if not r.get("roots"):
            print("  roots 为空：请编辑该文件，或重新执行 config init --allow DIR")
        print("  下一步：peekserver user set-password")
        print("          peekserver run --config %s" % r["path"])
    return _emit(res, args.json, human)


def _cmd_config_show(args):
    """显示生效配置与来源（config/env/default/settings）。"""
    res = service_config_show(args.config, args.data_dir)
    if not res.get("success"):
        print("[ERROR] %s" % res.get("error", "配置读取失败"), file=sys.stderr)
        return 1

    def human(r):
        print("配置文件：%s%s" % (r["path"], "" if r["exists"] else "（不存在，使用默认值）"))
        print("数据目录：%s" % r["data_dir"])
        print("设置文件：%s" % r["settings_path"])
        print("server.host = %s  (%s)" % (r["server"]["host"], r["sources"]["server.host"]))
        print("server.port = %s  (%s)" % (r["server"]["port"], r["sources"]["server.port"]))
        print("server.trusted_proxies = %s  (%s)" % (
            _json.dumps(r["server"]["trusted_proxies"], ensure_ascii=False),
            r["sources"]["server.trusted_proxies"]))
        if r["roots"]:
            for root in r["roots"]:
                print("roots: %s  name=%s%s  (%s)" % (
                    root["path"], root["name"], " read_only" if root["read_only"] else "",
                    r["sources"]["roots"]))
        else:
            print("roots = （空）  (%s)" % r["sources"]["roots"])
        print("auth = %s  (%s)" % (_json.dumps(r["auth"], ensure_ascii=False),
                                   r["sources"]["auth"]))
        print("upload = %s  (%s)" % (_json.dumps(r["upload"], ensure_ascii=False),
                                     r["sources"]["upload"]))
        print("trash = %s  (%s)" % (_json.dumps(r["trash"], ensure_ascii=False),
                                    r["sources"]["trash"]))
        print("hosting = %s  (%s)" % (_json.dumps(r["hosting"], ensure_ascii=False),
                                      r["sources"]["hosting"]))
        for warning in r.get("warnings") or []:
            print("[WARN] %s" % warning)
    return _emit(res, args.json, human)


def _cmd_config_validate(args):
    """校验配置文件；类型/范围/根错误退出 1，未知键只警告。"""
    res = service_config_validate(args.config)

    def human(r):
        for error in r["errors"]:
            print("[ERROR] %s" % error, file=sys.stderr)
        for warning in r["warnings"]:
            print("[WARN] %s" % warning, file=sys.stderr)
        if r["success"]:
            print("[OK] 配置有效：%s" % r["path"])
    return _emit(res, args.json, human)


def _trash_size(n):
    if n is None:
        return "dir"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n = n / 1024.0
    return str(n)


def _trash_cli_state(args):
    """构造回收站 CLI 的最小 state。

    `--root-path` 给出时**只**扫这些目录（已移除的孤儿根），不混入
    配置 roots；否则 roots 优先 `--allow`，再读配置文件。
    """
    explicit = list(getattr(args, "root_path", None) or [])
    if explicit:
        roots = [_retired_root(path) for path in explicit]
    else:
        cfg, path = _load_service_config(getattr(args, "config", None))
        raw = list(getattr(args, "allow", None) or [])
        if not raw:
            raw = _config_roots(cfg, os.path.dirname(path))
        roots = _validate_allow_roots(raw)
    names = [root["name"] for root in roots]
    wanted = getattr(args, "root", None)
    if wanted:
        roots = [root for root in roots if root["name"] == wanted]
        if not roots:
            raise ValueError("没有名为 %s 的根；可用根：%s"
                             % (wanted, "、".join(names) or "（空）"))
    data_dir = _peekserver_data_dir(getattr(args, "data_dir", None))
    if os.path.exists(os.path.join(data_dir, "service.lock")):
        print("[WARN] 服务正在运行；操作后请在页面刷新", file=sys.stderr)
    st = {
        "roots_real": [root["path"] for root in roots],
        "root_names": {root["path"]: root["name"] for root in roots},
        "root_read_only": {root["path"]: bool(root["read_only"]) for root in roots},
    }
    return st, data_dir


def _cmd_trash_list(args):
    try:
        st, _data_dir = _trash_cli_state(args)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    items, _index = _trash_scan(st)
    payload = {"success": True, "items": items, "count": len(items)}

    def human(r):
        if not r["items"]:
            print("（回收站为空）")
            return
        for item in r["items"]:
            print("%s  %-12s  %-9s  %s  %s" % (
                item["id"], item["root_name"],
                "dir" if item["dir"] else _trash_size(item["size"]),
                time.strftime("%Y-%m-%d %H:%M", time.localtime(item["ts"])),
                item["rel"]))
    return _emit(payload, args.json, human)


def _cmd_trash_restore(args):
    try:
        st, data_dir = _trash_cli_state(args)
        done, errors = _fs_restore(st, args.ids, data_dir)
    except (ValueError, _FsError) as exc:
        print("[ERROR] %s" % getattr(exc, "message", str(exc)), file=sys.stderr)
        return 1
    payload = {"success": not errors, "done": done, "errors": errors}

    def human(r):
        print("restored %d" % r["done"])
        for err in r["errors"]:
            print("[ERROR] %s: %s" % (err.get("name"), err.get("error")), file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_trash_empty(args):
    try:
        st, data_dir = _trash_cli_state(args)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if not args.yes:
        items, _index = _trash_scan(st)
        print("[ERROR] 将永久删除 %d 项；确认请加 --yes" % len(items), file=sys.stderr)
        return 1
    done, errors, by_root = _fs_empty_trash(st, data_dir)
    payload = {"success": not errors, "batches": done,
               "by_root": by_root, "errors": errors}

    def human(r):
        print("emptied %d batches" % r["batches"])
        for name, count in sorted((r.get("by_root") or {}).items()):
            print("  %s: %d items" % (name, count))
        for err in r["errors"]:
            print("[ERROR] %s: %s" % (err.get("name"), err.get("error")), file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_run(args):
    """常驻服务入口（前台阻塞；错误转成退出码 1）。"""
    try:
        run_service(args.allow, host=args.host, port=args.port,
                    data_dir=args.data_dir, allow_root_user=args.allow_root_user,
                    config_path=args.config, name=args.name)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    return 0


def _cmd_user_set_password(args):
    """交互设置/更新单管理员密码（不走命令行参数，避免 shell 历史泄露）。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    try:
        username = args.username or service_auth_username(args.config)
        password = getpass.getpass("新密码（至少 12 位）: ")
        confirm = getpass.getpass("再输一次: ")
        if password != confirm:
            print("[ERROR] 两次输入不一致", file=sys.stderr)
            return 1
        info = auth_set_password(data_dir, username, password)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if info.get("created"):
        print("[OK] 已创建管理员 %s；数据目录 %s" % (username, data_dir))
    else:
        print("[OK] 已设置管理员 %s；已注销 %d 个旧会话；数据目录 %s"
              % (username, int(info.get("revoked") or 0), data_dir))
    return 0


def _cmd_user_unlock(args):
    """清除连续失败计数与锁定（终端本地操作即权限）。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    try:
        username = args.username or service_auth_username(args.config)
        auth_unlock(data_dir, username)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    payload = {"success": True, "username": username, "data_dir": data_dir}

    def human(r):
        print("[OK] 已解锁 %s；数据目录 %s" % (r["username"], r["data_dir"]))
    return _emit(payload, args.json, human)


def _cmd_daemon(args):
    """隐藏入口：分离 daemon 承载服务（被 serve 经 subprocess re-exec 调用）。

    无交互、无 API：加载配置 → 起服务 → 写回 ready → 常驻到 TTL/SIGTERM。
    """
    preview_run_daemon(args.config)
    return 0


# ---- link CLI：纯客户端，不需要数据目录/登录 ----

def _link_size(num):
    num = max(0, int(num or 0))
    if num < 1024:
        return "%dB" % num
    for unit in ("K", "M", "G", "T"):
        num /= 1024.0
        if num < 1024 or unit == "T":
            return ("%.1f%s" % (num, unit)) if num < 10 else ("%d%s" % (round(num), unit))
    return "%dB" % int(num)


def _link_redact(url):
    """日志/错误里不出现 token。"""
    try:
        parts = urllib.parse.urlsplit(str(url))
        path = parts.path
        if "/s/" in path:
            path = path.split("/s/", 1)[0] + "/s/<redacted>"
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    except ValueError:
        return "<link>"


def _link_manifest(url):
    base = str(url).rstrip("/")
    sep = "&" if "?" in base else "?"
    req = urllib.request.Request(base + sep + "format=json",
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = _json.loads(exc.read().decode("utf-8")).get("error", "")
        except (ValueError, OSError):
            pass
        raise ValueError("链接不可用：HTTP %d%s" % (exc.code, (" " + detail) if detail else ""))
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("无法连接：%s" % getattr(exc, "reason", exc))
    try:
        data = _json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("链接返回的不是 JSON（服务端版本过旧？）")
    if not data.get("success") or int(data.get("api") or 0) != 1:
        raise ValueError(data.get("error") or "不支持的链接 API")
    return data


def _link_join(base, rel):
    if not rel:
        return base
    return urllib.parse.urljoin(str(base).rstrip("/") + "/", str(rel))


def _link_basename(name):
    name = os.path.basename(str(name or "").replace("\\", "/"))
    if name in ("", ".", ".."):
        raise ValueError("文件名不合法")
    return name


def _link_download(remote, dest, resume=False, expected=None, timeout=120):
    tmp = dest + ".part"
    offset = 0
    try:
        st = os.lstat(tmp)
    except OSError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise ValueError("下载临时文件是软链，拒绝写入：%s" % tmp)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("下载临时文件不是普通文件：%s" % tmp)
    if resume:
        offset = int(st.st_size) if st is not None else 0
        if st is not None and expected is not None and offset == int(expected):
            os.replace(tmp, dest)
            return dest
    elif st is not None:
        # 不跟随预置 .part 软链；旧的普通 .part 可以覆盖。
        try:
            os.unlink(tmp)
        except OSError as exc:
            raise ValueError("无法清理旧 .part：%s" % exc)
    req = urllib.request.Request(remote)
    if offset:
        req.add_header("Range", "bytes=%d-" % offset)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if offset and resp.getcode() == 200:
                offset = 0
            if offset:
                fd = os.open(tmp, os.O_WRONLY | os.O_APPEND
                             | getattr(os, "O_NOFOLLOW", 0))
                out = os.fdopen(fd, "ab")
            else:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                out = os.fdopen(fd, "wb")
            with out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
    except urllib.error.HTTPError as exc:
        if not (exc.code == 416 and offset):
            raise ValueError("下载失败：HTTP %d" % exc.code)
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("下载失败：%s" % getattr(exc, "reason", exc))
    if expected is not None and os.path.getsize(tmp) != int(expected):
        raise ValueError("大小不符（期望 %s，实际 %s）" % (expected, os.path.getsize(tmp)))
    os.replace(tmp, dest)
    return dest


def _link_zip_parent(into, parts):
    """逐段创建/校验 zip 目标父目录；拒绝软链、非目录与越界。"""
    cur = into
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise ValueError("zip 目标含符号链接：%s" % cur)
        if os.path.lexists(cur):
            if not os.path.isdir(cur):
                raise ValueError("zip 目标含非目录：%s" % cur)
        else:
            os.mkdir(cur, 0o755)
    real = os.path.realpath(cur)
    try:
        inside = os.path.commonpath([into, real]) == into
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("zip 路径越界：%s" % cur)
    return cur


def _link_zip_extract(zf, into, overwrite=False, skip_existing=False):
    out, total = [], 0
    into = os.path.realpath(into)
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts) or os.path.isabs(name):
            raise ValueError("zip 路径不安全：%s" % name)
        if name.endswith("/"):
            if parts:
                _link_zip_parent(into, parts)
            continue
        if not parts:
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("zip 含符号链接：%s" % name)
        total += int(info.file_size or 0)
        if total > 10 * 1024 ** 3:
            raise ValueError("zip 解压后超过 10 GiB")
        parent = _link_zip_parent(into, parts[:-1])
        target = os.path.join(parent, parts[-1])
        if os.path.islink(target):
            raise ValueError("zip 目标含符号链接：%s" % target)
        if os.path.lexists(target):
            if skip_existing:
                continue
            if not overwrite:
                raise ValueError("目标已存在：%s" % target)
            if os.path.isdir(target):
                raise ValueError("目标是目录：%s" % target)
            try:
                os.unlink(target)
            except OSError as exc:
                raise ValueError("无法覆盖目标：%s" % exc)
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as dst, zf.open(info) as src:
                shutil.copyfileobj(src, dst, 256 * 1024)
        except BaseException:
            try:
                os.unlink(target)
            except OSError:
                pass
            raise
        out.append(target)
    return out


def _link_target(into, name, size, used, overwrite, skip_existing):
    base, ext = os.path.splitext(name)
    cand, i = name, 1
    while True:
        path = os.path.join(into, cand)
        if os.path.islink(path):
            raise ValueError("目标含符号链接，拒绝写入：%s" % path)
        if os.path.isdir(path):
            raise ValueError("目标是目录，拒绝写入：%s" % path)
        if cand not in used and not os.path.lexists(path):
            used.add(cand)
            return path, False
        if (skip_existing and os.path.lexists(path)
                and os.path.isfile(path) and os.path.getsize(path) == int(size)):
            return path, True
        if overwrite and cand not in used:
            used.add(cand)
            return path, False
        if cand not in used and os.path.lexists(path):
            raise ValueError("目标已存在：%s（用 --skip-existing/--overwrite）" % path)
        cand = "%s (%d)%s" % (base, i, ext)
        i += 1


def _link_upload(base_url, path, timeout=180):
    size = os.path.getsize(path)
    name = os.path.basename(path)
    parts = urllib.parse.urlsplit(str(base_url).rstrip("/"))
    target = parts.path + "/u"
    boundary = "----PeekCLI" + os.urandom(12).hex()
    quoted = urllib.parse.quote(name, safe="")
    head = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
            "filename*=UTF-8''%s\r\nContent-Type: application/octet-stream\r\n\r\n"
            % (boundary, quoted)).encode("utf-8")
    tail = ("\r\n--%s--\r\n" % boundary).encode("ascii")
    total = len(head) + size + len(tail)
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=timeout)
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.putrequest("POST", target, skip_accept_encoding=True)
        conn.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
        conn.putheader("Content-Length", str(total))
        conn.endheaders()
        conn.send(head)
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                conn.send(chunk)
        conn.send(tail)
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
    finally:
        conn.close()
    try:
        data = _json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = {}
    if status != 200 or not data.get("success"):
        raise ValueError(data.get("error") or ("上传失败：HTTP %d" % status))
    return data


def _link_cli_resolve(st, raw):
    """CLI 路径：绝对/相对路径，或 `<根名>/<相对路径>`（Web 复制的命令用后者）。"""
    raw = str(raw or "")
    if not raw:
        raise ValueError("路径不能为空")
    if not os.path.isabs(raw):
        for root in st.get("roots_real") or []:
            name = (st.get("root_names") or {}).get(root) or os.path.basename(root)
            if raw == name:
                return root
            if raw.startswith(name + "/"):
                return os.path.join(root, raw[len(name) + 1:])
    return os.path.abspath(os.path.expanduser(raw))


def _link_cli_base(cfg):
    """公开 URL 的 origin：hosting.public_base 优先，否则回退配置的监听地址。"""
    base = str((_config_hosting(cfg) or {}).get("public_base") or "").rstrip("/")
    if base:
        return base
    server = cfg.get("server") or {}
    host = str(server.get("host") or "127.0.0.1").strip()
    try:
        port = int(server.get("port") or 8080)
    except (TypeError, ValueError):
        port = 8080
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = "[%s]" % host
    return "http://%s:%d" % (host, port)


def _link_cli_state(args):
    """本地 CLI 的 roots/data-dir/DB 状态；不经过 HTTP 登录。"""
    cfg, cfg_file = _load_service_config(args.config)
    data_dir = _peekserver_data_dir(args.data_dir)
    raw_roots = list(args.allow or [])
    if not raw_roots:
        raw_roots = _config_roots(cfg, os.path.dirname(cfg_file))
    if not raw_roots:
        raw_roots = _load_seen_roots(data_dir)
    roots = _validate_allow_roots(raw_roots)
    _auth_init(data_dir)
    st = {
        "roots_real": [root["path"] for root in roots],
        "root_names": {root["path"]: root["name"] for root in roots},
        "root_read_only": {root["path"]: bool(root["read_only"]) for root in roots},
        "data_dir": data_dir,
        "files": {},
        "dir_paths": {},
    }
    return cfg, st


def _cmd_link_hosting(args):
    """发布文件/目录为公开链接；直接读写 run 的 config/data-dir。"""
    try:
        cfg, st = _link_cli_state(args)
        data_dir = st["data_dir"]
        entries = []
        for raw in args.paths:
            path = _link_cli_resolve(st, raw)
            if os.path.islink(path):
                raise _HostingError(404, "不能发布软链：%s" % raw)
            if os.path.isdir(path):
                entries.append(("dir", path))
            elif os.path.isfile(path):
                entries.append(("file", path))
            else:
                raise _HostingError(404, "路径不存在：%s" % raw)
        if args.traffic is not None:
            _hosting_set_cap(data_dir, {"off": 0, "8": 8, "16": 16}[args.traffic])
        items = _hosting_publish_paths(st, entries)
        base = _link_cli_base(cfg)
        out = [dict(item, url=base + "/h/" + item["token"]) for item in items]
        payload = {"success": True, "items": out, "count": len(out),
                   "traffic": _hosting_cap_mode(data_dir)}
    except (ValueError, _HostingError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("public · global cap")
        for item in r["items"]:
            print("%s  %s%s" % (
                item["url"], item["name"],
                "  (reused)" if item.get("reused") else ""))

    return _emit(payload, args.json, human)


_LINK_TTL_SECONDS = {"1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800}
_LINK_SPEED_MB = {"off": 0, "30": 30, "50": 50, "100": 100}


def _cmd_link_send(args):
    """本地创建 send 链接；与 Web `peekserver link send ...` 同一参数。"""
    try:
        cfg, st = _link_cli_state(args)
        keys, names = [], {}
        for i, raw in enumerate(args.paths):
            path = _link_cli_resolve(st, raw)
            key = str(i)
            st["files"][key] = path
            names[path] = os.path.basename(path)
            keys.append(key)
        st["names"] = names
        ttl = _LINK_TTL_SECONDS[args.ttl]
        res = _share_create(st, keys, ttl, edit_limit=args.edit,
                            title=args.title, mode="send")
        path = "/s/" + res["token"]
        url = _link_cli_base(cfg) + path
        status = "editable" if res["allow_edit"] else "read-only"
        payload = {"success": True, "mode": "send", "path": path,
                   "token": res["token"], "url": url, "title": res["title"],
                   "expires_at": res["expires_at"], "count": res["count"],
                   "bytes": res["bytes"], "edit_limit": res["edit_limit"],
                   "status": status, "ttl": args.ttl}
    except (ValueError, _ShareError, _FsError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("send · %s · %s" % (r["ttl"], r["status"]))
        print("%s  %s" % (r["url"], r["title"] or ("%d files" % r["count"])))

    return _emit(payload, args.json, human)


def _cmd_link_receive(args):
    """本地创建 receive 链接；与 Web `peekserver link receive ...` 同一参数。"""
    try:
        cfg, st = _link_cli_state(args)
        path = _link_cli_resolve(st, args.path)
        if os.path.islink(path) or not os.path.isdir(path):
            raise _ShareError(404, "接收目录不存在或不是目录：%s" % args.path)
        st["dir_paths"] = {"0": path}
        ttl = _LINK_TTL_SECONDS[args.ttl]
        res = _share_create(st, [], ttl, mode="receive", target_id="0",
                            recv_cap=args.size * 1024 ** 3,
                            recv_speed=_LINK_SPEED_MB[args.speed],
                            title=args.title)
        share_path = "/s/" + res["token"]
        url = _link_cli_base(cfg) + share_path
        payload = {"success": True, "mode": "receive", "path": share_path,
                   "token": res["token"], "url": url, "title": res["title"],
                   "expires_at": res["expires_at"], "target": res["target"],
                   "recv_cap": res["recv_cap"], "recv_speed": res["recv_speed"],
                   "status": "upload only", "ttl": args.ttl}
    except (ValueError, _ShareError, _FsError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("receive · %s · upload only" % r["ttl"])
        print("%s  %s" % (r["url"], r["target"]))

    return _emit(payload, args.json, human)


def _cmd_link_info(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    payload = dict(data)
    payload["url"] = _link_redact(args.url)

    def human(r):
        print("mode    %s" % r.get("mode"))
        if r.get("title"):
            print("title   %s" % r["title"])
        print("expires %s" % time.strftime("%Y-%m-%d %H:%M:%S",
                                           time.localtime(float(r.get("expires_at") or 0))))
        if r.get("mode") == "receive":
            print("capacity %s / %s · %d files" % (
                _link_size(r.get("used_bytes")), _link_size(r.get("cap_bytes")),
                int(r.get("files") or 0)))
        else:
            print("files   %d · %s" % (int(r.get("count") or 0),
                                       _link_size(r.get("bytes"))))
            for f in r.get("files") or []:
                print("  %4d  %-40s %s" % (int(f["ord"]), f["name"],
                                           _link_size(f["size"])))
    return _emit(payload, args.json, human)


def _cmd_link_pull(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if data.get("mode") != "send":
        print("[ERROR] 这是 receive 链接；用 `peekserver link push` 上传", file=sys.stderr)
        return 1
    if args.zip and args.resume:
        print("[ERROR] --resume 只用于逐文件下载", file=sys.stderr)
        return 1
    into = os.path.abspath(args.into or ".")
    try:
        os.makedirs(into, exist_ok=True)
    except OSError as exc:
        print("[ERROR] 无法创建目标目录：%s" % exc, file=sys.stderr)
        return 1
    results, errors = [], []
    if args.zip:
        tmp = os.path.join(into, ".peek-link-%s.zip" % os.urandom(4).hex())
        try:
            _link_download(_link_join(args.url, data.get("download_all") or ""), tmp)
            with zipfile.ZipFile(tmp) as zf:
                paths = _link_zip_extract(zf, into, overwrite=args.overwrite,
                                          skip_existing=args.skip_existing)
            results = [{"path": p, "size": os.path.getsize(p)} for p in paths]
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            errors.append(str(exc))
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    else:
        used = set()
        for f in data.get("files") or []:
            try:
                name = _link_basename(f.get("name"))
            except ValueError as exc:
                errors.append(str(exc))
                continue
            try:
                dest, skipped = _link_target(into, name, f.get("size"), used,
                                             args.overwrite, args.skip_existing)
                if skipped:
                    results.append({"name": name, "path": dest, "skipped": True})
                    continue
                _link_download(_link_join(args.url, f["url"]), dest,
                               resume=args.resume, expected=f.get("size"))
                mtime = float(f.get("mtime") or 0)
                if mtime > 0:
                    try:
                        os.utime(dest, (mtime, mtime))
                    except OSError:
                        pass
                results.append({"name": name, "path": dest,
                                "size": os.path.getsize(dest)})
            except (ValueError, OSError) as exc:
                errors.append("%s: %s" % (name, exc))
    payload = {"success": not errors, "into": into, "files": results,
               "errors": errors}

    def human(r):
        for x in r["files"]:
            print(("skip  " if x.get("skipped") else "pull  ") + x["path"] +
                  ("" if x.get("skipped") else "  " + _link_size(x.get("size"))))
        for e in r["errors"]:
            print("[ERROR] %s" % e, file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_link_push(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if data.get("mode") != "receive":
        print("[ERROR] 这是 send 链接；用 `peekserver link pull` 下载", file=sys.stderr)
        return 1
    paths = []
    for path in args.files:
        if os.path.isdir(path):
            print("[ERROR] 目录上传暂不支持：%s" % path, file=sys.stderr)
            return 1
        if not os.path.isfile(path):
            print("[ERROR] 文件不存在：%s" % path, file=sys.stderr)
            return 1
        paths.append(path)
    remaining = int(data.get("cap_bytes") or 0) - int(data.get("used_bytes") or 0)
    uploaded, errors = [], []
    for path in paths:
        size = os.path.getsize(path)
        if size > remaining:
            errors.append("%s: 超出链接剩余容量（%s）" % (path, _link_size(remaining)))
            break
        try:
            res = _link_upload(args.url, path)
        except ValueError as exc:
            errors.append("%s: %s" % (path, exc))
            break
        uploaded.append({"local": path, "name": res.get("name"),
                         "size": int(res.get("size") or size)})
        remaining -= size
    payload = {"success": not errors, "uploaded": uploaded, "errors": errors}

    def human(r):
        for x in r["uploaded"]:
            print("push  %s -> %s  %s" % (x["local"], x["name"],
                                          _link_size(x["size"])))
        for e in r["errors"]:
            print("[ERROR] %s" % e, file=sys.stderr)
    return _emit(payload, args.json, human)


def build_parser():
    p = argparse.ArgumentParser(
        prog="peekserver",
        description="PeekServer：自托管轻量文件服务。`serve` 是临时预览；"
                    "`run` 是常驻服务（JSON 配置 / 登录 / 上传）。",
    )
    p.add_argument("--version", action="version", version="peekserver %s" % _PEEK_VERSION)
    # metavar 固定展示=只列公开子命令（daemon 是内部入口，不宣传）
    sub = p.add_subparsers(dest="command",
                           metavar="{serve,run,user,config,close,status,sweep,set,unset,sets,trash,link}")

    sp = sub.add_parser("serve", help="启动（或替换）预览服务，打印链接")
    sp.add_argument("paths", nargs="*", help="文件或目录（缺省=当前目录）")
    sp.add_argument("--ttl", type=int, default=None, metavar="MIN",
                    help="自动关闭分钟数（0=不自动关；缺省 PEEK_TTL/DS_PREVIEW_TTL）")
    sp.add_argument("--host", default=None, metavar="HOST",
                    help="监听地址（缺省 PEEK_HOST/DS_PREVIEW_HOST）。"
                         "0.0.0.0 = 绑所有网卡、局域网/公网可见（他人可直接打开，"
                         "省掉 ssh -L；靠 token+TTL 兜底，用完请 peekserver close）；"
                         "<具体IP> = 只绑该地址（本机须拥有它）")
    sp.add_argument("--recursive", action="store_true", help="目录递归展开子目录")
    sp.add_argument("--upload", action="store_true",
                    help="开启匿名上传（只允许一个目录；无参 `peekserver` 默认开启）")
    sp.add_argument("--overwrite", action="store_true",
                    help="目录上传允许覆盖同名文件（默认 409；需要 --upload）")
    sp.add_argument("--port", type=int, default=None, metavar="PORT",
                    help="监听端口（1-65535；缺省 PEEK_PORT，再缺省 0=内核自动分配）。"
                         "云安全组/防火墙按端口放行时用它钉死，避免每次改规则")
    sp.add_argument("--json", action="store_true", help="单行 JSON 输出（调用方解析用）")
    sp.set_defaults(func=_cmd_serve)

    rp = sub.add_parser("run", help="启动常驻服务（JSON 配置 / 多允许根 / 登录）")
    rp.add_argument("--allow", action="append", default=None, metavar="DIR",
                    help="允许访问的根目录，可重复；缺省读配置 roots（不是 Unix root 用户）")
    rp.add_argument("--host", default=None, metavar="HOST",
                    help="监听地址（缺省配置 server.host，再缺省 127.0.0.1；"
                         "0.0.0.0=局域网可访问，HTTP 明文，仅限可信网络）")
    rp.add_argument("--port", type=int, default=None, metavar="PORT",
                    help="监听端口（缺省配置 server.port，再缺省 8080；0=自动分配）")
    rp.add_argument("--name", default=None, metavar="NAME",
                    help="实例显示名（缺省配置 server.name；未设置回退根目录名；≤40 字符）")
    rp.add_argument("--data-dir", default=None, metavar="DIR",
                    help="数据目录（缺省 PEEKSERVER_DATA_DIR 或 ~/.local/share/peekserver）")
    rp.add_argument("--config", default=None, metavar="FILE",
                    help="JSON 配置（缺省 PEEKSERVER_CONFIG 或 ~/.config/peekserver/config.json）")
    rp.add_argument("--allow-root-user", action="store_true",
                    help="允许以 root 运行（默认拒绝；仅容器/受控环境）")
    rp.set_defaults(func=_cmd_run)

    up = sub.add_parser("user", help="管理员账号维护")
    usub = up.add_subparsers(dest="user_command", metavar="{set-password,unlock}")
    upp = usub.add_parser("set-password", help="设置/更新管理员密码（交互输入）")
    upp.add_argument("--username", default=None, metavar="NAME",
                     help="缺省读配置里的 auth.username")
    upp.add_argument("--data-dir", default=None, metavar="DIR")
    upp.add_argument("--config", default=None, metavar="FILE")
    upp.set_defaults(func=_cmd_user_set_password)

    unp = usub.add_parser("unlock", help="解除登录锁定并清零失败计数")
    unp.add_argument("--username", default=None, metavar="NAME",
                     help="缺省读配置里的 auth.username")
    unp.add_argument("--data-dir", default=None, metavar="DIR")
    unp.add_argument("--config", default=None, metavar="FILE")
    unp.add_argument("--json", action="store_true")
    unp.set_defaults(func=_cmd_user_unlock)

    cp = sub.add_parser("close", help="关闭预览服务")
    cp.add_argument("--all", action="store_true",
                    help="关闭当前预览，并清扫本机其余 peekserver daemon（含状态文件丢失的孤儿）")
    cp.add_argument("--json", action="store_true")
    cp.set_defaults(func=_cmd_close)

    tp = sub.add_parser("status", help="显示当前预览状态")
    tp.add_argument("--json", action="store_true")
    tp.set_defaults(func=_cmd_status)

    wp = sub.add_parser("sweep", help="清扫死进程/过期残留的状态文件")
    wp.add_argument("--json", action="store_true")
    wp.set_defaults(func=_cmd_sweep)

    # 筛选集 CLI；3 条命令与 Web 命令层共用同一 handler
    stp = sub.add_parser("set", help="新增/覆盖筛选集：name [=] ext...")
    stp.add_argument("name", help="筛选集名称（含空格用引号）")
    stp.add_argument("exts", nargs="+", metavar="EXT", help="扩展名；`=` 可省略")
    stp.add_argument("--data-dir", default=None, metavar="DIR")
    stp.add_argument("--json", action="store_true")
    stp.set_defaults(func=_cmd_filter_set)

    usp = sub.add_parser("unset", help="删除筛选集：unset <name>")
    usp.add_argument("name", help="筛选集名称（含空格用引号）")
    usp.add_argument("--data-dir", default=None, metavar="DIR")
    usp.add_argument("--json", action="store_true")
    usp.set_defaults(func=_cmd_filter_unset)

    ssp = sub.add_parser("sets", help="列出当前筛选集")
    ssp.add_argument("--data-dir", default=None, metavar="DIR")
    ssp.add_argument("--json", action="store_true")
    ssp.set_defaults(func=_cmd_filter_sets)

    # 强调色 CLI；与 Web 命令框共用 settings.json 的 accent
    acp = sub.add_parser(
        "accent", help="切换界面强调色：accent [green|blue|violet|teal|rose]")
    acp.add_argument("name", nargs="?",
                     help="green（默认）/ blue / violet / teal / rose；"
                          "旧名 deepseek/garuda/cyan 仍作别名")
    acp.add_argument("--data-dir", default=None, metavar="DIR")
    acp.add_argument("--json", action="store_true")
    acp.set_defaults(func=_cmd_accent)

    # 回收站 CLI（list / restore / empty）；复用服务端同一套扫描与恢复实现
    trp = sub.add_parser("trash", help="回收站维护：list / restore / empty")
    trsub = trp.add_subparsers(dest="trash_command", metavar="{list,restore,empty}")

    def _trash_common(sp):
        sp.add_argument("--root", default=None, metavar="NAME",
                        help="只操作某个允许根（按配置里的 name）")
        sp.add_argument("--root-path", action="append", default=None, metavar="DIR",
                        help="扫描指定目录下的 .trash（用于已从配置移除的根），可重复；"
                             "给出时只操作这些目录")
        sp.add_argument("--config", default=None, metavar="FILE")
        sp.add_argument("--data-dir", default=None, metavar="DIR")
        sp.add_argument("--allow", action="append", default=None, metavar="DIR",
                        help="覆盖配置 roots，可重复（与 run --allow 同义）")
        sp.add_argument("--json", action="store_true")

    trl = trsub.add_parser("list", help="列出回收站条目（opaque id）")
    _trash_common(trl)
    trl.set_defaults(func=_cmd_trash_list)

    trr = trsub.add_parser("restore", help="按 id 恢复条目到原位置")
    trr.add_argument("ids", nargs="+", metavar="ID")
    _trash_common(trr)
    trr.set_defaults(func=_cmd_trash_restore)

    tre = trsub.add_parser("empty", help="永久清空回收站（必须 --yes）")
    _trash_common(tre)
    tre.add_argument("--yes", action="store_true", help="确认永久删除，不可恢复")
    tre.set_defaults(func=_cmd_trash_empty)

    # 配置管理（XDG JSON；应用只读，settings.json 由 UI 写）
    cfgp = sub.add_parser("config", help="配置管理：路径 / 初始化 / 查看 / 校验")
    csub = cfgp.add_subparsers(dest="config_command", metavar="{path,init,show,validate}")

    cpath = csub.add_parser("path", help="打印配置文件路径")
    cpath.add_argument("--config", default=None, metavar="FILE")
    cpath.add_argument("--json", action="store_true")
    cpath.set_defaults(func=_cmd_config_path)

    cinit = csub.add_parser("init", help="生成配置文件（默认不覆盖）")
    cinit.add_argument("--config", default=None, metavar="FILE")
    cinit.add_argument("--allow", action="append", default=None, metavar="DIR",
                       help="写入 roots 的允许根，可重复")
    cinit.add_argument("--force", action="store_true", help="覆盖已存在的配置")
    cinit.add_argument("--json", action="store_true")
    cinit.set_defaults(func=_cmd_config_init)

    cshow = csub.add_parser("show", help="显示生效配置与来源")
    cshow.add_argument("--config", default=None, metavar="FILE")
    cshow.add_argument("--data-dir", default=None, metavar="DIR")
    cshow.add_argument("--json", action="store_true")
    cshow.set_defaults(func=_cmd_config_show)

    cval = csub.add_parser("validate", help="校验配置文件")
    cval.add_argument("--config", default=None, metavar="FILE")
    cval.add_argument("--json", action="store_true")
    cval.set_defaults(func=_cmd_config_validate)

    # 链接客户端（info / pull / push）；管理面仍在 UI
    # hosting 也收在 link 下，与 Web 弹层显示的命令一致
    lp = sub.add_parser(
        "link", help="链接与公开托管（info / pull / push / send / receive / hosting）")
    lsub = lp.add_subparsers(dest="link_command",
                             metavar="{info,pull,push,hosting,send,receive}")
    lh = lsub.add_parser("hosting", help="发布文件/目录为公开链接（本机 run 数据目录）")
    lh.add_argument("paths", nargs="+", metavar="PATH",
                    help="文件/目录；可用 <根名>/<相对路径>（Web 命令即此形式）")
    lh.add_argument("--traffic", choices=("off", "8", "16"), default=None,
                    help="设置全局流量挡位（缺省不改；off/8/16 G）")
    lh.add_argument("--config", default=None, metavar="FILE")
    lh.add_argument("--data-dir", default=None, metavar="DIR")
    lh.add_argument("--allow", action="append", default=None, metavar="DIR",
                    help="覆盖配置 roots，可重复（与 run --allow 同义）")
    lh.add_argument("--json", action="store_true")
    lh.set_defaults(func=_cmd_link_hosting)
    ls = lsub.add_parser("send", help="创建 send 链接（本机 run 数据目录）")
    ls.add_argument("paths", nargs="+", metavar="PATH",
                    help="文件；可用 <根名>/<相对路径>（Web 命令即此形式）")
    ls.add_argument("--title", nargs="?", const="", default="", metavar="TEXT",
                    help="链接标题（≤40 字，可空；省略值即空标题）")
    ls.add_argument("--ttl", choices=("1h", "6h", "24h", "7d"), default="24h",
                    help="有效期（默认 24h）")
    ls.add_argument("--edit", type=int, choices=range(0, 10), default=0,
                    help="可编辑轮数 0-9（默认 0）")
    ls.add_argument("--config", default=None, metavar="FILE")
    ls.add_argument("--data-dir", default=None, metavar="DIR")
    ls.add_argument("--allow", action="append", default=None, metavar="DIR")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=_cmd_link_send)
    lr = lsub.add_parser("receive", help="创建 receive 链接（本机 run 数据目录）")
    lr.add_argument("path", metavar="DIR",
                    help="接收目录；可用 <根名>/<相对路径>")
    lr.add_argument("--title", nargs="?", const="", default="", metavar="TEXT",
                    help="链接标题（≤40 字，可空；省略值即空标题）")
    lr.add_argument("--ttl", choices=("1h", "6h", "24h", "7d"), default="24h",
                    help="有效期（默认 24h）")
    lr.add_argument("--size", type=int, choices=(8, 16), default=8,
                    help="接收容量 8/16 G（默认 8）")
    lr.add_argument("--speed", choices=("off", "30", "50", "100"), default="off",
                    help="上传限速 MB/s（默认 off）")
    lr.add_argument("--config", default=None, metavar="FILE")
    lr.add_argument("--data-dir", default=None, metavar="DIR")
    lr.add_argument("--allow", action="append", default=None, metavar="DIR")
    lr.add_argument("--json", action="store_true")
    lr.set_defaults(func=_cmd_link_receive)
    li = lsub.add_parser("info", help="查看链接清单/容量")
    li.add_argument("url", metavar="URL")
    li.add_argument("--json", action="store_true")
    li.set_defaults(func=_cmd_link_info)

    lpul = lsub.add_parser("pull", help="把 send 链接的文件下载到本地")
    lpul.add_argument("url", metavar="URL")
    lpul.add_argument("--into", default=".", metavar="DIR",
                      help="目标目录（默认当前目录）")
    lpul.add_argument("--zip", action="store_true", help="下载整包 zip 再解压")
    lpul.add_argument("--resume", action="store_true",
                      help="逐文件断点续传（.part + Range）")
    lpe = lpul.add_mutually_exclusive_group()
    lpe.add_argument("--skip-existing", action="store_true",
                     help="已存在且大小相同则跳过")
    lpe.add_argument("--overwrite", action="store_true", help="覆盖已存在文件")
    lpul.add_argument("--json", action="store_true")
    lpul.set_defaults(func=_cmd_link_pull)

    lpu = lsub.add_parser("push", help="把文件上传到 receive 链接")
    lpu.add_argument("url", metavar="URL")
    lpu.add_argument("files", nargs="+", metavar="FILE")
    lpu.add_argument("--json", action="store_true")
    lpu.set_defaults(func=_cmd_link_push)

    # 隐藏入口（daemon）：不出现在 --help，但可被 serve 的 re-exec 调用
    dp = sub.add_parser("daemon")
    dp.add_argument("config")
    dp.set_defaults(func=_cmd_daemon)
    return p


def _argv_requests_serve(argv):
    """判断"未写子命令、其实想 serve"：`peek [路径/旗标...]` 的简写。

    规则：**无参数即 serve**（`peek` 直接预览当前目录）；有参数时剥掉被
    consume 的全局选项（`-h/--help/--version`）后，若剩参数且**首个非选项词不是
    子命令**，也按 `serve` 解析。于是：
      `peek`（无参）        → serve（路径缺省 = 当前目录）
      `peek ./out` / `peek --ttl 5 ./out` / `peek ./out --recursive` → serve
      `peek --help` / `peek --version` → 仍走 argparse 原义
      `peekserver close` / `peekserver status` → 走原子命令
    目录名与子命令重名时（如目录叫 status）用 `./status` 或 `--` 消歧（Unix 惯例）。
    """
    if not argv:
        return True                      # 无参 = 预览当前目录
    rest = list(argv)
    for i, tok in enumerate(rest):
        if tok == "--":
            return True                  # `peek -- <路径>`：显式当路径（消除子命令重名）
        if tok in ("-h", "--help", "--version"):
            del rest[i]
            break
        if not tok.startswith("-"):
            return tok not in _SUBCOMMANDS
    return any(t.startswith("--ttl") or t.startswith("--host") or t.startswith("--port")
               or t == "--recursive" or t in ("--upload", "--overwrite")
               or t.startswith("--json") for t in rest)


def _argv_has_path(argv):
    """是否给了路径参数（`--ttl/--host/--port` 的值不算）。"""
    takes = {"--ttl", "--host", "--port"}
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return i + 1 < len(argv)
        if tok in takes:
            i += 2
            continue
        if any(tok.startswith(opt + "=") for opt in takes):
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return True
    return False


def main(argv=None):
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        # 无参 = 当前目录的临时收发箱（可上传+下载，TTL 默认 15 分钟）
        argv = ["serve", "--upload"]
    elif _argv_requests_serve(argv):
        base = ["serve"]
        if not _argv_has_path(argv) and "--upload" not in argv:
            base.append("--upload")
        argv = base + list(argv)
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

