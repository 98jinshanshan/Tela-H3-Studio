# -*- coding: utf-8 -*-
r"""Tela Studio launcher (compatible with embedded Python `._pth` isolated mode).

ComfyUI portable packages ship `python_embeded\python.exe` alongside a `python3xx._pth`
file, which puts CPython in isolated mode where both the current working directory and
`PYTHONPATH` are ignored. Running `python -m studio.app` directly then fails with
`ModuleNotFoundError: No module named 'studio'`.

This launcher explicitly prepends the Tela Studio root directory to `sys.path`,
switches the working directory to the root, and invokes `studio.app` as `__main__`.
"""

from __future__ import annotations

import os
import runpy
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def _bootstrap() -> None:
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    try:
        os.chdir(ROOT)
    except OSError:
        pass
    parts = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    if ROOT not in parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([ROOT] + parts)
    runpy.run_module("studio.app", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    _bootstrap()
