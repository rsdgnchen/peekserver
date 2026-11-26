"""`python -m peekserver` 入口（与 `peekserver` 命令、`peekserver.py` 单文件等价）。"""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
