#!/usr/bin/env python3
"""生成 PeekServer 发布产物。

默认输出到 dist/：
  peekserver-<version>.py   版本化单文件，可直接 chmod +x 运行
  peekserver.py             同名稳定副本，便于固定下载地址
  SHA256SUMS                以上文件的 sha256

加 --wheel 额外构建 peekserver-<version>-py3-none-any.whl（需要 pip + setuptools）。
脚本不联网、不发布、不改版本号；版本单一来源是 src/peekserver/config.py。
"""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r'^_PEEK_VERSION\s*=\s*"([^"]+)"', re.MULTILINE)


def _read_version():
    text = (ROOT / "src" / "peekserver" / "config.py").read_text(encoding="utf-8")
    match = VERSION_RE.search(text)
    if not match:
        raise SystemExit("[ERROR] 无法从 src/peekserver/config.py 读取 _PEEK_VERSION")
    return match.group(1)


def _run(cmd):
    print("[RUN] " + " ".join(str(part) for part in cmd))
    try:
        subprocess.run(cmd, cwd=ROOT, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit("[ERROR] 命令失败（%d）：%s" % (exc.returncode, " ".join(str(p) for p in cmd)))


def _has_module(name):
    result = subprocess.run(
        [sys.executable, "-c", "import " + name],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _build_single(out_dir, version):
    _run(["./build.sh"])
    source = ROOT / "peekserver.py"
    if not source.is_file():
        raise SystemExit("[ERROR] build.sh 未生成 peekserver.py")

    named = out_dir / ("peekserver-%s.py" % version)
    stable = out_dir / "peekserver.py"
    shutil.copy2(source, named)
    shutil.copy2(source, stable)

    check = subprocess.run(
        [sys.executable, str(named), "--version"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if check.returncode != 0 or version not in check.stdout:
        raise SystemExit(
            "[ERROR] 单文件自检失败：%s" % (check.stderr.strip() or check.stdout.strip() or "无输出")
        )
    return [named, stable]


def _check_wheel_prereqs():
    if not _has_module("pip"):
        raise SystemExit(
            "[ERROR] 构建 wheel 需要 pip：先装 python3-pip，或在 venv 里运行本脚本"
        )
    if not _has_module("setuptools"):
        raise SystemExit(
            "[ERROR] 构建 wheel 需要 setuptools：python3 -m pip install setuptools wheel"
        )


def _build_wheel(out_dir, version):
    _run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            str(ROOT),
            "--no-deps",
            "--no-build-isolation",
            "-w",
            str(out_dir),
        ]
    )
    wheel = out_dir / ("peekserver-%s-py3-none-any.whl" % version)
    if not wheel.is_file():
        raise SystemExit("[ERROR] pip 未生成预期的 wheel：%s" % wheel.name)
    return [wheel]


def _write_checksums(out_dir, files):
    lines = ["%s  %s" % (_sha256(path), path.name) for path in sorted(files, key=lambda p: p.name)]
    target = out_dir / "SHA256SUMS"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[OK] 已写入 %s（%d 个文件）" % (target, len(lines)))


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成 PeekServer 发布产物（不发布、不联网）")
    parser.add_argument("--out", default="dist", help="输出目录（默认 dist/；相对路径按仓库根解析）")
    parser.add_argument("--wheel", action="store_true", help="额外构建 wheel（需要 pip + setuptools）")
    args = parser.parse_args(argv)

    version = _read_version()
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.wheel:
        _check_wheel_prereqs()

    files = _build_single(out_dir, version)
    if args.wheel:
        files.extend(_build_wheel(out_dir, version))
    _write_checksums(out_dir, files)

    print("[OK] PeekServer %s 发布产物：" % version)
    for path in files + [out_dir / "SHA256SUMS"]:
        try:
            shown = path.relative_to(ROOT)
        except ValueError:
            shown = path
        print("  " + str(shown))
    return 0


if __name__ == "__main__":
    sys.exit(main())
