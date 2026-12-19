# -*- coding: utf-8 -*-
"""TelaDock configuration helpers."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
TELA_ROOT_DEFAULT = DOCK_ROOT.parent
DATA_DIR = DOCK_ROOT / "data"
PLUGINS_DIR = DOCK_ROOT / "plugins"
CONFIG_PATH = DATA_DIR / "config.json"
BINDING_PATH = DATA_DIR / "binding.json"
LOG_DIR = DATA_DIR / "logs"


def registry_path() -> Path:
    """Plugin enablement registry. Tests point this at a temp file via
    TELA_DOCK_REGISTRY so contract suites never clobber the live registry."""
    override = os.environ.get("TELA_DOCK_REGISTRY")
    if override:
        return Path(override).expanduser().resolve()
    return DATA_DIR / "registry.json"


def plugins_dir() -> Path:
    """Plugin install root. Tests point this at a temp tree via
    TELA_DOCK_PLUGINS so bundle zip install/rollback never touches real plugins."""
    override = os.environ.get("TELA_DOCK_PLUGINS")
    if override:
        return Path(override).expanduser().resolve()
    return PLUGINS_DIR


# Default path kept for backward compatibility with existing imports.
REGISTRY_PATH = DATA_DIR / "registry.json"


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default: dict) -> dict:
    _ensure_dirs()
    if not path.is_file():
        return dict(default)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else dict(default)
    except Exception:
        return dict(default)


def write_json(path: Path, value: dict) -> None:
    _ensure_dirs()
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


@dataclass
class DockConfig:
    port: int = 17900
    host: str = "127.0.0.1"
    tela_root: Path = field(default_factory=lambda: TELA_ROOT_DEFAULT)
    tela_port_start: int = 17860
    tela_port_count: int = 30
    headless: bool = False
    probe_timeout: float = 2.5
    start_timeout: float = 180.0

    @classmethod
    def load(cls, overrides: dict | None = None) -> "DockConfig":
        raw = read_json(CONFIG_PATH, {})
        if overrides:
            raw.update({k: v for k, v in overrides.items() if v is not None})
        tela_root = raw.get("tela_root")
        return cls(
            port=int(raw.get("port", 17900)),
            host=str(raw.get("host", "127.0.0.1")),
            tela_root=Path(tela_root).expanduser().resolve() if tela_root else TELA_ROOT_DEFAULT,
            tela_port_start=int(raw.get("tela_port_start", 17860)),
            tela_port_count=int(raw.get("tela_port_count", 30)),
            headless=bool(raw.get("headless", False)),
            probe_timeout=float(raw.get("probe_timeout", 2.5)),
            start_timeout=float(raw.get("start_timeout", 180.0)),
        )

    def save(self) -> None:
        write_json(CONFIG_PATH, {
            "port": self.port,
            "host": self.host,
            "tela_root": str(self.tela_root),
            "tela_port_start": self.tela_port_start,
            "tela_port_count": self.tela_port_count,
            "headless": self.headless,
            "probe_timeout": self.probe_timeout,
            "start_timeout": self.start_timeout,
        })

    def ports(self) -> range:
        return range(self.tela_port_start, self.tela_port_start + self.tela_port_count)
