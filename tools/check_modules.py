#!/usr/bin/env python3
"""模块拆分守门。

build.sh 按 ORDER 把 `src/peekserver/*.py` 拼成单文件；合并后所有顶层名字同处一个
全局命名空间，因此有两类**静默**故障：

1. 两个模块定义同名顶层符号——后拼接的覆盖先拼接的，构建仍然成功；
2. `from .X import ...` 的目标 X 在 ORDER 里排在当前模块之后——包模式能过，单文件
   运行时才 NameError。

本工具在 build 前做静态检查：

- ORDER 覆盖 `src/peekserver/` 下所有参与合并的 `.py`（`__init__`/`__main__` 除外）；
- 顶层 def/class/赋值不跨模块重名（登记过的派生除外，见 ALLOWED_DUPLICATES）；
- 本地导入方向只允许指向 ORDER 中更早的模块（等价于包模式导入图无环）。

用法：
    python3 tools/check_modules.py [--root .] [--verbose]
退出码：0 = 通过；1 = 有错误。
"""
import argparse
import ast
import re
import sys
from pathlib import Path

# 不参与 build.sh 合并的包文件。
SKIP_FILES = {"__init__.py", "__main__.py"}

# 登记过的跨模块同名：template.py 在 _page.py 之后把模板做派生替换。
ALLOWED_DUPLICATES = {
    "_INDEX_TEMPLATE": "template.py 在 _page.py 之后派生替换（滚动条/白底注入）",
}


def load_order(root):
    """从 build.sh 读 ORDER=(...)；它是合并顺序的唯一真源。"""
    text = (root / "build.sh").read_text(encoding="utf-8")
    match = re.search(r"ORDER=\(([^)]*)\)", text)
    if not match:
        raise SystemExit("[FAIL] build.sh 里找不到 ORDER=(...)")
    return match.group(1).split()


def _definitions(node):
    """顶层语句定义的名字；只认会进入模块全局空间的那些。"""
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def scan(path):
    """收集一个模块的行数、顶层定义与本地导入。"""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    defs = {}
    imports = set()
    for node in tree.body:
        for name in _definitions(node):
            defs.setdefault(name, node.lineno)
    # 导入必须 ast.walk：项目统一写在 `try: from .x import ... except ImportError`
    # 里，只看 tree.body 会漏掉（实测守门因此放过倒序导入）。
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            imports.add(node.module)
    return {"path": path, "lines": len(text.splitlines()),
            "defs": defs, "imports": imports}


def check(root, verbose=False):
    """返回 (errors, order, entries)；errors 为空即通过。"""
    root = Path(root).resolve()
    src = root / "src" / "peekserver"
    order = load_order(root)
    errors = []

    if len(set(order)) != len(order):
        errors.append("build.sh ORDER 有重复项：%s" % " ".join(order))

    entries = {}
    for name in order:
        path = src / (name + ".py")
        if not path.is_file():
            errors.append("ORDER 中的模块不存在：%s" % path)
            continue
        entries[name] = scan(path)

    listed = set(order)
    for path in sorted(src.glob("*.py")):
        if path.name in SKIP_FILES or path.stem in listed:
            continue
        errors.append("模块未加入 build.sh ORDER：%s" % path.name)

    # 顶层重名：跨模块（或同模块重复定义）都会静默覆盖。
    owners = {}
    for name, entry in entries.items():
        for sym, line in entry["defs"].items():
            owners.setdefault(sym, []).append((name, line))
    for sym, places in sorted(owners.items()):
        if len(places) > 1 and sym not in ALLOWED_DUPLICATES:
            where = ", ".join("%s.py:%d" % place for place in places)
            errors.append("顶层重名 %s：%s" % (sym, where))

    # 导入方向：只允许指向更早拼接的模块。
    index = {name: i for i, name in enumerate(order)}
    for name, entry in entries.items():
        for dep in sorted(entry["imports"]):
            if dep not in index:
                errors.append("%s.py 导入了 ORDER 外的模块：%s" % (name, dep))
            elif index[dep] >= index[name]:
                errors.append("%s.py 导入 %s.py，但它在 ORDER 中不靠前"
                              % (name, dep))

    if verbose:
        for name, entry in entries.items():
            print("[modules] %-16s %5d 行 %3d 个顶层符号"
                  % (name + ".py", entry["lines"], len(entry["defs"])))
        for sym, reason in ALLOWED_DUPLICATES.items():
            print("[modules] 允许重名 %s：%s" % (sym, reason))
    return errors, order, entries


def main(argv):
    parser = argparse.ArgumentParser(description="模块拆分守门")
    parser.add_argument("--root", default=".", help="项目根目录（默认当前目录）")
    parser.add_argument("--verbose", action="store_true", help="打印每模块行数/符号数")
    args = parser.parse_args(argv)

    errors, order, entries = check(args.root, verbose=args.verbose)
    symbols = sum(len(entry["defs"]) for entry in entries.values())
    print("[modules] ORDER: %s" % " ".join(order))
    print("[modules] %d 个模块，%d 个顶层符号" % (len(entries), symbols))
    if errors:
        for line in errors:
            print("[FAIL] %s" % line)
        return 1
    print("[OK] 模块检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
