# -*- coding: utf-8 -*-
"""Convenience wrapper: python TelaDock/run_dock.py --headless."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dock.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
