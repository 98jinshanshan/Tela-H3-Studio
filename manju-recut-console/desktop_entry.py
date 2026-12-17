# -*- coding: utf-8 -*-
"""PyInstaller 打包入口（ManjuRecut.exe）。

双击 exe 等价于源码目录里的 ``python launcher.py``：先起本地 HTTP 服务，再用
pywebview 开原生窗口（Windows 走 edgechromium）。打包成 ``--windowed`` 后没有控制台，
所以这里补三件事：

1. ``sys.stdout`` / ``sys.stderr`` 在窗口模式下是 ``None``，换成 devnull，避免 logging
   的 StreamHandler 每个记录都抛一次错；真正的日志仍由 launcher 写文件。
2. 冻结后 ``recut`` / ``console_server`` 的 ROOT 落在 PyInstaller 的 ``_internal``
   （onedir 下是真实可写目录）。把 ``RECUT_LOG_DIR`` 指到 **exe 同目录的 logs/**，
   让 ``console.log`` / ``app.lock`` / ``window_state.json`` 落在用户看得见的地方。
3. ``ManjuRecut.exe --check``：先 ``AttachConsole`` 挂到父控制台，再把逐项结果
   同时写一份 ``logs/check.txt``——即使没有控制台（双击、计划任务）也能读到结果。
   退出码沿用 ``launcher.main`` 的返回值（0 通过 / 1 必需项失败 / 2 缺 pywebview）。

数据仍用打包进去的 ``_internal/data``（onedir 目录可写），因此便携包解压即用；
需要换数据根时用环境变量 ``RECUT_DATA_ROOT`` 覆盖，与源码运行一致。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Optional, TextIO

APP_NAME = "ManjuRecut"


class _Tee:
    """把 --check 的输出同时写到控制台与 logs/check.txt。"""

    def __init__(self, *streams: TextIO) -> None:
        self._streams = [s for s in streams if s is not None]

    def write(self, text: str) -> int:
        for stream in self._streams:
            try:
                stream.write(text)
            except (OSError, ValueError):
                pass
        return len(text)

    def flush(self) -> None:
        for stream in self._streams:
            try:
                stream.flush()
            except (OSError, ValueError):
                pass


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def exe_dir() -> Path:
    """冻结后是 exe 所在目录；源码运行时是本文件所在目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _ensure_std_streams() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def attach_parent_console() -> bool:
    """--windowed 的 exe 默认没有控制台；--check 时挂到父进程控制台以便读输出。"""
    if os.name != "nt":
        return False
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return False
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        return True
    except (OSError, AttributeError):
        return False


def prepare_environment() -> Path:
    """冻结后把工作目录与日志目录钉到 exe 同目录（只影响本进程）。"""
    base = exe_dir()
    if is_frozen():
        try:
            os.chdir(base)
        except OSError:
            pass
        log_dir = base / "logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            log_dir = None  # 只读安装目录：退回 _internal/logs，不阻塞启动
        if log_dir is not None:
            os.environ.setdefault("RECUT_LOG_DIR", str(log_dir))
    os.environ.setdefault("PYTHONUTF8", "1")
    return base


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    base = prepare_environment()
    _ensure_std_streams()

    report: Optional[TextIO] = None
    if "--check" in args:
        attach_parent_console()
        try:
            (base / "logs").mkdir(parents=True, exist_ok=True)
            report = (base / "logs" / "check.txt").open("w", encoding="utf-8")
        except OSError:
            report = None
        if report is not None:
            header = (
                f"{APP_NAME} --check\n"
                f"exe={sys.executable}\n"
                f"frozen={is_frozen()} python={sys.version.split()[0]}\n"
                "---\n"
            )
            report.write(header)
            report.flush()
        sys.stdout = _Tee(sys.stdout, report) if report is not None else sys.stdout
        sys.stderr = _Tee(sys.stderr, report) if report is not None else sys.stderr

    try:
        from launcher import main as launcher_main

        return launcher_main(args)
    finally:
        for stream in (sys.stdout, sys.stderr):
            flush = getattr(stream, "flush", None)
            if flush is not None:
                try:
                    flush()
                except (OSError, ValueError):
                    pass
        if report is not None:
            report.close()


if __name__ == "__main__":
    sys.exit(main())
