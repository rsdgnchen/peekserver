#!/usr/bin/env python3
"""把 templates/{tokens,css/*}.css 与 templates/js/*.js 内联进 shell.html，
校验 token 纪律，并生成 src/peekserver/_page.py（构建产物；由 build.sh 在合并前调用）。

校验（失败即退出非 0）：
- components CSS 片段（templates/css/*.css）不得出现 #hex / rgb() / rgba()（颜色只能来自 token）；
- 组件里 var(--x) 引用的 token 必须在 tokens.css 的 :root 中定义；
- shell.html 必须带 tokens/components/js 三个注入标记；
- templates/css/*.css 必须与 CSS_ORDER 一一对应，按顺序无分隔拼回 components 注入位；
- templates/js/*.js 必须与 JS_ORDER 一一对应，按顺序拼回单一 <script>。
"""

import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "src" / "peekserver" / "templates"
OUT = ROOT / "build" / "shell.html"
LOGIN_OUT = ROOT / "build" / "login.html"
PAGE = ROOT / "src" / "peekserver" / "_page.py"

# 断点的单一来源；源码里用 __BP_MOBILE__ / __BP_WIDE__ 占位，
# CSS 的 @media 与 shell.html 的 matchMedia 都由此替换。
BP_MOBILE = 820
BP_WIDE = 1920

# 主壳脚本拆成按序的源文件；顺序即执行顺序，构建期无分隔拼接。
JS_DIR = TPL / "js"
JS_ORDER = (
    "01-core.js",
    "02-filter-nav.js",
    "03-render.js",
    "04-hosting-publish.js",
    "05-service-actions.js",
    "06-markdown.js",
    "07-preview-edit.js",
    "08-events.js",
    "09-theme-select.js",
    "10-commands-fs-trash.js",
    "11-hosting-retention.js",
    "12-share-history.js",
    "13-resize-init.js",
)

# 组件样式拆成按序源文件；顺序即层叠顺序，构建期无分隔拼接。
CSS_DIR = TPL / "css"
CSS_ORDER = (
    "01-base.css",
    "02-topbar.css",
    "03-layout.css",
    "04-overlays.css",
    "05-integration-shell.css",
    "06-integration-list.css",
    "07-integration-preview.css",
    "08-integration-misc.css",
    "09-icons.css",
    "10-share.css",
    "11-filter-sets.css",
    "12-flat-shell.css",
    "13-util-pane.css",
)

# 这些组件 token 必须真的被 components/shell 使用，防止迁移回退成裸 px。
REQUIRED_TOKENS = (
    "--win-w", "--win-h", "--win-pad",
    "--dot-sm",
    "--cbx-size", "--cbx-hit", "--cbx-mark", "--cbx-dash-w", "--cbx-dash-h",
    "--hit", "--icon-btn", "--control-sm", "--control-xs",
    "--col-pick", "--col-icon", "--col-type", "--col-size", "--col-time", "--col-acts",
    "--align-name", "--align-num", "--align-acts",
    "--focus-ring", "--focus-offset",
    "--row-h-mobile",
    "--pv-ctl", "--sheet-max",
    "--grid-min", "--grid-min-mobile", "--radius-full",
    "--z-texture", "--z-mask", "--z-sheet", "--z-modal",
    "--z-toast", "--z-sticky",
)


def fail(msg):
    print("[build_tokens] ERROR: %s" % msg, file=sys.stderr)
    sys.exit(1)


def strip_css(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"url\([^)]*\)", "", css)
    return css


def check_no_hardcoded_color(css, label="components CSS"):
    stripped = strip_css(css)
    hits = re.findall(r"#[0-9a-fA-F]{3,8}\b", stripped)
    hits += re.findall(r"\brgba?\s*\(", stripped)
    if hits:
        fail("%s 含硬编码色值: %s" % (label, ", ".join(sorted(set(hits))[:8])))


def defined_tokens(css):
    return set(re.findall(r"(--[a-z0-9-]+)\s*:", css))


def used_tokens(css):
    return set(re.findall(r"var\((--[a-z0-9-]+)", css))


def inject(shell, name, content, source="shell.html"):
    begin = "/* ===== %s:begin =====*/" % name
    end = "/* ===== %s:end =====*/" % name
    if begin not in shell or end not in shell:
        fail("%s 缺少 %s 注入标记" % (source, name))
    pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end), re.S)
    return pattern.sub(lambda _m: begin + "\n" + content + "\n" + end, shell)


def load_css_sources():
    """按 CSS_ORDER 读取 templates/css/*.css；缺文件/未登记/重复/空/含 </style 都失败。"""
    if not CSS_DIR.is_dir():
        fail("缺少 CSS 源目录: %s" % CSS_DIR)
    if len(CSS_ORDER) != len(set(CSS_ORDER)):
        fail("CSS_ORDER 有重复文件名")
    present = {p.name for p in CSS_DIR.glob("*.css")}
    missing = sorted(set(CSS_ORDER) - present)
    extra = sorted(present - set(CSS_ORDER))
    if missing:
        fail("templates/css 缺少 CSS 源: %s" % ", ".join(missing))
    if extra:
        fail("templates/css 有未登记的 CSS 源: %s" % ", ".join(extra))
    parts = []
    for name in CSS_ORDER:
        text = (CSS_DIR / name).read_text(encoding="utf-8")
        if not text:
            fail("CSS 源为空: %s" % name)
        if not text.endswith("\n"):
            fail("CSS 源必须以换行结尾: %s" % name)
        if re.search(r"</style", text, re.I):
            fail("CSS 源含 </style，会提前闭合样式: %s" % name)
        parts.append(text)
    return "".join(parts)


def load_js_sources():
    """按 JS_ORDER 读取 templates/js/*.js；缺文件/未登记/含 </script 都失败。"""
    if not JS_DIR.is_dir():
        fail("缺少 JS 源目录: %s" % JS_DIR)
    if len(JS_ORDER) != len(set(JS_ORDER)):
        fail("JS_ORDER 有重复文件名")
    present = {p.name for p in JS_DIR.glob("*.js")}
    missing = sorted(set(JS_ORDER) - present)
    extra = sorted(present - set(JS_ORDER))
    if missing:
        fail("templates/js 缺少 JS 源: %s" % ", ".join(missing))
    if extra:
        fail("templates/js 有未登记的 JS 源: %s" % ", ".join(extra))
    parts = []
    for name in JS_ORDER:
        text = (JS_DIR / name).read_text(encoding="utf-8")
        if not text:
            fail("JS 源为空: %s" % name)
        if not text.endswith("\n"):
            fail("JS 源必须以换行结尾: %s" % name)
        if re.search(r"</script", text, re.I):
            fail("JS 源含 </script，会提前闭合脚本: %s" % name)
        parts.append(text)
    return "".join(parts)


def inject_js(shell, content, source="shell.html"):
    """把 JS_ORDER 的拼接结果注入主 <script>；标记本身不进入产物。"""
    begin = "/* ===== js:begin =====*/"
    end = "/* ===== js:end =====*/"
    if shell.count(begin) != 1 or shell.count(end) != 1:
        fail("%s 必须有且仅有一组 js 注入标记" % source)
    pattern = re.compile(
        re.escape(begin) + r"[ \t]*\n[ \t]*" + re.escape(end) + r"\n", re.S)
    shell, count = pattern.subn(lambda _m: content, shell)
    if count != 1:
        fail("%s 的 js 注入标记格式不对" % source)
    if begin in shell or end in shell:
        fail("js 注入后仍残留 js 标记")
    return shell


def brand_favicon(html, source):
    """把无 JS 的 favicon fallback 从页面内联叶片 path 派生。

    只生成默认绿/浅色 tile；JS 起来后由 `syncBrandFavicon()` 换成当前主题/accent。
    这样模板里不重复存一份编码后的大 blob，也不会新增 `/favicon` 路由。
    """
    if "__BRAND_FAVICON__" not in html:
        return html
    m = re.search(r'<path[^>]*\bdata-brand="leaf"[^>]*\sd="([^"]+)"', html)
    if not m:
        fail("%s 有 __BRAND_FAVICON__ 但缺少 data-brand=\"leaf\" path" % source)
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
        "<rect width='64' height='64' rx='12' fill='#fdfdfb'/>"
        "<svg x='6' y='6' width='52' height='52' viewBox='249 40 500 920'"
        " preserveAspectRatio='xMidYMid meet'>"
        "<path fill='#2d7d4f' d='" + m.group(1) + "'/></svg></svg>"
    )
    return html.replace("__BRAND_FAVICON__", "data:image/svg+xml," + urllib.parse.quote(svg, safe=""))


def main():
    tokens = (TPL / "tokens.css").read_text(encoding="utf-8")
    comps = load_css_sources()
    login_css = (TPL / "login.css").read_text(encoding="utf-8")
    shell = (TPL / "shell.html").read_text(encoding="utf-8")
    login = (TPL / "login.html").read_text(encoding="utf-8")

    check_no_hardcoded_color(comps)
    check_no_hardcoded_color(login_css, "login.css")
    missing = used_tokens(comps) - defined_tokens(tokens)
    if missing:
        fail("components CSS 引用了未定义的 token: %s" % ", ".join(sorted(missing)))
    missing_login = used_tokens(login_css) - defined_tokens(tokens)
    if missing_login:
        fail("login.css 引用了未定义的 token: %s" % ", ".join(sorted(missing_login)))

    # 断点常量必须与 tokens.css 的文档 token 一致
    for name, val in (("--bp-mobile", BP_MOBILE), ("--bp-wide", BP_WIDE)):
        m = re.search(r"%s:\s*(\d+)px" % re.escape(name), tokens)
        if not m or int(m.group(1)) != val:
            fail("%s 与 build_tokens 常量不一致（应为 %dpx）" % (name, val))

    shell = inject(shell, "tokens", tokens)
    shell = inject(shell, "components", comps)
    shell = inject_js(shell, load_js_sources())
    shell = shell.replace("__BP_MOBILE__", "%dpx" % BP_MOBILE).replace("__BP_WIDE__", "%dpx" % BP_WIDE)
    if "__BP_" in shell:
        fail("构建产物仍有 __BP_ 占位符")

    login = inject(login, "tokens", tokens, "login.html")
    login = inject(login, "login", login_css, "login.html")
    login = login.replace("__BP_MOBILE__", "%dpx" % BP_MOBILE).replace("__BP_WIDE__", "%dpx" % BP_WIDE)
    shell = brand_favicon(shell, "shell.html")
    login = brand_favicon(login, "login.html")

    used = used_tokens(comps) | used_tokens(shell)
    not_used = [t for t in REQUIRED_TOKENS if t not in used]
    if not_used:
        fail("迁移未完成，以下组件 token 未被使用: %s" % ", ".join(not_used))
    raw_px = re.findall(r"\b\d+px\b", strip_css(comps))
    if raw_px:
        print("[build_tokens] WARN: components CSS 仍有 %d 处裸 px（一次性几何/未迁移项）" % len(raw_px))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(shell, encoding="utf-8")
    LOGIN_OUT.write_text(login, encoding="utf-8")

    if '"""' in shell:
        fail('shell.html 含三引号，无法安全嵌入 Python 字符串')
    if '"""' in login:
        fail('login.html/login.css 含三引号，无法安全嵌入 Python 字符串')
    # 工具页的 `__peek.css` —— 只暴露 tokens + 极简 reset，默认跟随系统深浅色。
    # dark 变量从 tokens.css 的 [data-theme="dark"] 块复制进 prefers-color-scheme，
    # 这样独立文档无需 JS 也能用同一套颜色；工具显式设 data-theme 仍可覆盖。
    dark_block = ""
    m = re.search(r'\[data-theme="dark"\]\{', tokens)
    if m:
        end = tokens.find("}", m.end())
        if end > m.end():
            dark_block = tokens[m.end():end]
    tool_css = tokens + (
        "\n/* HTML 工具页基础，独立于主壳；只使用上面的 token*/\n"
        "*,*::before,*::after{box-sizing:border-box}\n"
        "html,body{margin:0}\n"
        "body{font-family:var(--font-mono);font-size:var(--text-sm);"
        "line-height:var(--leading-base);background:var(--color-canvas);"
        "color:var(--color-text)}\n"
        "a{color:var(--color-accent)}\n"
        "button,input,select,textarea{font:inherit;color:inherit}\n"
    )
    if dark_block:
        tool_css += ("@media (prefers-color-scheme: dark){:root{" + dark_block + "}}\n")
    if '"""' in tool_css:
        fail("__peek.css 含三引号，无法安全嵌入 Python 字符串")
    page = (
        '# peekserver/_page.py — 由 tools/build_tokens.py 从 src/peekserver/templates/ 生成，请勿手改。\n'
        '# 改页面请编辑 templates/{shell.html,js/*.js,css/*.css,login.html,'
        'tokens.css,login.css} 后重跑 ./build.sh。\n'
        '\n'
        '_INDEX_TEMPLATE = r"""' + shell + '"""\n'
        '\n'
        '_LOGIN_TEMPLATE = r"""' + login + '"""\n'
        '\n'
        '_TOOL_CSS = r"""' + tool_css + '"""\n'
        '\n'
        '\n'
        '_SHARE_UNLOCK_TEMPLATE = _LOGIN_TEMPLATE\n'
    )
    PAGE.write_text(page, encoding="utf-8")
    print("[build_tokens] OK -> %s (%d bytes), %s, %s"
          % (OUT, len(shell), LOGIN_OUT, PAGE))


if __name__ == "__main__":
    main()
