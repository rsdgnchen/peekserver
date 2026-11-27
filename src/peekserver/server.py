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
