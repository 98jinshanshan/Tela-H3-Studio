# -*- coding: utf-8 -*-
"""控制台配置：config.json + 环境变量覆盖。

优先级：环境变量 > config.json > 内置默认值。
配置文件缺失不算错误（便于拷贝分发后首次启动）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULTS: Dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 17920,
    "log_dir": "logs",
    "tela": {
        "base_url": "http://127.0.0.1:17860",
        "cwd": "..",
        "cmd": None,
        "launch_timeout_s": 3.0,
    },
}


def _merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load() -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULTS))
    if CONFIG_PATH.is_file():
        cfg = _merge(cfg, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))

    if os.environ.get("RECUT_HOST"):
        cfg["host"] = os.environ["RECUT_HOST"]
    if os.environ.get("RECUT_PORT"):
        cfg["port"] = int(os.environ["RECUT_PORT"])
    if os.environ.get("RECUT_LOG_DIR"):
        cfg["log_dir"] = os.environ["RECUT_LOG_DIR"]
    if os.environ.get("RECUT_TELA_BASE"):
        cfg["tela"]["base_url"] = os.environ["RECUT_TELA_BASE"]
    if os.environ.get("RECUT_TELA_CMD"):
        cfg["tela"]["cmd"] = os.environ["RECUT_TELA_CMD"]
    return cfg


def log_dir() -> Path:
    path = Path(load()["log_dir"])
    if not path.is_absolute():
        path = ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path
