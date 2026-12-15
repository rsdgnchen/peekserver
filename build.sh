#!/usr/bin/env bash
# PeekServer 单文件构建：把 src/peekserver/*.py 合并为根目录 peekserver.py
# 源码分模块维护，交付物是一个自包含的 Python 文件：零第三方运行时依赖、
# 拷走即用、无包安装步骤。合并顺序见下方 ORDER，顺序即依赖顺序。
set -euo pipefail

cd "$(dirname "$0")"

OUT="peekserver.py"

# 预览页的设计源在 src/peekserver/templates/：先内联 tokens/components 并生成 _page.py，
# 再按依赖顺序合并（生成物也提交，便于直接运行）。
python3 tools/build_tokens.py

# 拆分守门——顶层重名 / 合并顺序 / 包模式导入方向；先检查再拼接。
python3 tools/check_modules.py

# 合并顺序：依赖在前、入口在后；完整列表见下方 ORDER（config → … → cli）。
ORDER=(config _page template core auth trash upload fs settings service_config shares hosting plugins preview_state preview_http preview_zip preview_service preview_upload preview_zip_routes preview_files preview_pages preview preview_serve preview_daemon routes_files routes_shares routes_plugins routes_base service_core usb server cli)

{
    echo '#!/usr/bin/env python3'
    echo '# peekserver.py — PeekServer 文件服务（由 build.sh 从 src/peekserver/*.py 合并生成，请勿手改）'
    echo '# 手改会在下次 ./build.sh 被覆盖；改源码请编辑 src/peekserver/ 下对应模块。'
    echo
    for mod in "${ORDER[@]}"; do
        echo "# === peekserver module: ${mod}.py ==="
        # 去掉模块自己的 shebang 与"构建输入"注释头（各模块首行说明保留）
        sed -e '/^#!\/usr\/bin\/env python3$/d' "src/peekserver/${mod}.py"
        echo
    done
} > "$OUT"

chmod +x "$OUT"
python3 -c "import ast,sys;ast.parse(open('$OUT',encoding='utf-8').read())" || {
    echo "[ERROR] 合并产物语法错误" >&2
    exit 1
}
echo "[OK] 生成 $OUT（$(wc -l < "$OUT") 行）"
