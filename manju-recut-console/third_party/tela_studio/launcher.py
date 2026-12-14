# -*- coding: utf-8 -*-
"""从 Tela-H3-Studio 借用的启动器片段（仅 UTF-8 stdio 与空闲端口两件事）。

来源：仓库根目录 ``run_tela.py``
* ``ensure_utf8_stdio``  ← run_tela.py L30–L40 `_ensure_utf8_stdio`
* ``pick_free_port``     ← run_tela.py L63–L73 `_pick_free_port`

改动：剥掉 Windows 专用的 ``._pth`` 隔离处理与更新 supervisor（退出码 42 重启），
只保留跨平台可用的两个纯函数；函数名改为公开形式。原文件不做任何修改。
"""

from __future__ import annotations

import os
import socket
import sys


def ensure_utf8_stdio() -> None:
    """强制 UTF-8 输出：Windows 中文环境默认 CP936，日志里的中文会炸。"""
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def pick_free_port(preferred: int = 17920, span: int = 30) -> int:
    """从 preferred 起找第一个可绑定端口，全占用时回退 preferred。"""
    for port in range(preferred, preferred + span):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred
