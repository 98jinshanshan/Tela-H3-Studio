# -*- coding: utf-8 -*-
"""窗口几何记忆：默认 1440×900，最小 1180×720，位置/大小落 ``logs/window_state.json``。

运行期产物一律放 ``logs/``（根 .gitignore 已排除），不碰 ``config.json`` 这类用户配置。
读出时做两件事：非法/缺失值回落默认；小于下限的值夹到下限（避免旧记忆把窗口缩成一条缝）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_WIDTH = 1440
DEFAULT_HEIGHT = 900
MIN_WIDTH = 1180
MIN_HEIGHT = 720
MAX_WIDTH = 16384
MAX_HEIGHT = 16384
MIN_SIZE = (MIN_WIDTH, MIN_HEIGHT)


def default_state() -> Dict[str, Any]:
    return {"width": DEFAULT_WIDTH, "height": DEFAULT_HEIGHT, "x": None, "y": None}


def _dimension(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    if number <= 0:
        return fallback
    return max(minimum, min(maximum, number))


def _coordinate(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize(raw: Any) -> Dict[str, Any]:
    """把任意来源的 dict 归一成合法几何；缺项用默认值。"""
    data = raw if isinstance(raw, dict) else {}
    return {
        "width": _dimension(data.get("width"), MIN_WIDTH, MAX_WIDTH, DEFAULT_WIDTH),
        "height": _dimension(data.get("height"), MIN_HEIGHT, MAX_HEIGHT, DEFAULT_HEIGHT),
        "x": _coordinate(data.get("x")),
        "y": _coordinate(data.get("y")),
    }


def load(path: Path) -> Dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_state()
    return normalize(raw)


def save(path: Path, state: Dict[str, Any]) -> Dict[str, Any]:
    """写回归一后的几何；写失败不影响退场（只是下次回到默认尺寸）。"""
    payload = normalize(state)
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return payload
