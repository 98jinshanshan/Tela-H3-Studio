# -*- coding: utf-8 -*-
"""把控制台组装成可分发的便携包（zip）。

产物：``dist/manju-recut-console-<version>.zip``，解压即用：
里面有启动脚本、配置、后端、前端、文档与 demo 数据（有合成床乐时一并带上）。

真正"装成 exe"的路线在 docs/REAL_ENGINE.md 里给了 PyInstaller 命令；本脚本只负责
不依赖平台的便携包，保证在没有 pip 的机器上也能跑（后端只用标准库）。
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from recut import __version__  # noqa: E402

INCLUDE_DIRS = ("recut", "web", "third_party", "tools", "docs", "data", "desktop")
INCLUDE_FILES = (
    "console_server.py",
    "launcher.py",
    "start.sh",
    "start.bat",
    "stop.sh",
    "config.json",
    "requirements-desktop.txt",
    "README.md",
)
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".tmp", ".zip", ".png")
EXCLUDE_PARTS = ("__pycache__", "logs", "dist", "screenshots")


def collect() -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.is_file():
            entries.append((path, f"manju-recut-console/{name}"))
    for dirname in INCLUDE_DIRS:
        base = ROOT / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            if any(part in EXCLUDE_PARTS for part in path.parts):
                continue
            if path.suffix in EXCLUDE_SUFFIX:
                continue
            entries.append((path, f"manju-recut-console/{path.relative_to(ROOT)}"))
    return entries


def build(out_path: Path | None = None) -> Path:
    out = out_path or ROOT / "dist" / f"manju-recut-console-{__version__}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    entries = collect()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, arcname in entries:
            zf.write(path, arcname)
    with zipfile.ZipFile(out) as zf:
        bad = zf.testzip()
        if bad:
            raise RuntimeError(f"包内文件损坏：{bad}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包便携版 zip")
    parser.add_argument("--out", help="输出路径（默认 dist/manju-recut-console-<ver>.zip）")
    args = parser.parse_args(argv)
    out = build(Path(args.out) if args.out else None)
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    print(f"[package] {out}  {out.stat().st_size / 1024:.1f} KB  {len(names)} files")
    for name in names:
        print("  " + name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
