# -*- coding: utf-8 -*-
"""已打开项目登记簿：源目录只读，状态只写本机 ``var/state/projects.json``。

真实项目是十轨目录（``V01_视频轨.json`` / ``A01_旁白轨.json`` … + ``_master.json``），
不在本仓库 ``data/`` 下。本模块只做三件事：

1. 校验目录：绝对路径 / 存在 / 是目录 / 可读 / 至少含 V01 十轨文件；
2. 给目录一个稳定 id（路径哈希，不随打开次数变化），登记进 ``var/state/projects.json``；
3. 给 timeline / API 提供 ``project_id → 目录`` 的解析。

边界：**不写源目录**（唯一写入是本机登记簿），不读任意文件——``open`` 只返回
目录清单、侧车位置与计数，不返回任何源文件内容。
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import derive, store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = ROOT / "var" / "state"
REGISTRY_NAME = "projects.json"
REGISTRY_VERSION = 1

ERROR_PATH_REQUIRED = "E_PROJECT_PATH_REQUIRED"
ERROR_PATH_RELATIVE = "E_PROJECT_PATH_RELATIVE"
ERROR_NOT_FOUND = "E_PROJECT_NOT_FOUND"
ERROR_NOT_DIR = "E_PROJECT_NOT_DIR"
ERROR_NOT_READABLE = "E_PROJECT_NOT_READABLE"
ERROR_NO_TRACKS = "E_PROJECT_NO_TRACKS"
ERROR_REGISTRY = "E_PROJECT_REGISTRY"
ERROR_MISSING = "E_PROJECT_MISSING"

#: 打开项目时点名检查的轨（SUB 可选，TXT/CARD 是别名轨，不要求）。
REQUIRED_TRACKS = ("V01", "A01", "A02", "A03", "A04", "KFN", "TRN", "FX")


class ProjectError(Exception):
    """打开/关闭项目失败的统一错误（默认 400：调用方参数问题）。"""

    def __init__(self, code: str, message: str, status: int = 400, detail: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail

    def payload(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {"ok": False, "code": self.code, "error": self.message}
        if self.detail is not None:
            body["detail"] = self.detail
        return body


def state_dir() -> Path:
    env = os.environ.get("RECUT_STATE_DIR")
    return Path(env).expanduser() if env else DEFAULT_STATE_DIR


def registry_path() -> Path:
    return state_dir() / REGISTRY_NAME


def _empty_registry() -> Dict[str, Any]:
    return {"version": REGISTRY_VERSION, "current": None, "projects": {}}


def read_registry(strict: bool = False) -> Dict[str, Any]:
    """读登记簿；缺失返回空表。损坏时 strict 抛 500，否则按空表处理并留痕。"""
    path = registry_path()
    if not path.is_file():
        return _empty_registry()
    try:
        data = store.read_json(path, {}) or {}
    except (OSError, ValueError) as exc:
        if strict:
            raise ProjectError(ERROR_REGISTRY, f"登记簿损坏：{path}（{exc}）", status=500) from exc
        return _empty_registry()
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        if strict:
            raise ProjectError(ERROR_REGISTRY, f"登记簿结构不合法：{path}", status=500)
        return _empty_registry()
    data.setdefault("version", REGISTRY_VERSION)
    data.setdefault("current", None)
    return data


def _write_registry(data: Dict[str, Any]) -> None:
    try:
        store.write_json_atomic(registry_path(), data)
    except OSError as exc:
        raise ProjectError(ERROR_REGISTRY, f"登记簿写入失败：{exc}", status=500) from exc


def project_id_for(path: Path) -> str:
    """目录路径的稳定哈希 id：同一路径永远同一 id，改名/移动会得到新 id（诚实）。"""
    raw = os.path.normcase(str(Path(path).resolve()))
    return "p" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _first(base: Path, names: Any) -> Optional[Path]:
    for name in names:
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def _rel(base: Path, path: Optional[Path]) -> Optional[str]:
    if path is None:
        return None
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return str(path)


def inspect_dir(path: Path) -> Dict[str, Any]:
    """只读盘点目录：命中的轨文件、``_master.json``、state/ledger 侧车。不校验也不写盘。"""
    base = Path(path)
    tracks: Dict[str, str] = {}
    for track in derive.TRACKS:
        found = _first(base, derive.CANDIDATES[track])
        if found is not None:
            tracks[track] = _rel(base, found) or ""
    for track in ("CARD", "TXT"):
        found = _first(base, derive.CANDIDATES[track])
        if found is not None:
            tracks[track] = _rel(base, found) or ""

    master_path = _first(base, ("_master.json", "timeline/_master.json", "timeline/EP01/_master.json"))
    warnings: List[Dict[str, str]] = []
    master: Dict[str, Any] = {}
    if master_path is not None:
        try:
            loaded = store.read_json(master_path, {})
            master = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError) as exc:
            warnings.append({"code": "MASTER_CORRUPT", "ref": _rel(base, master_path) or "", "detail": str(exc)})

    state_file = _first(
        base,
        ("state.json", "_pipeline_state.json"),
    )
    if state_file is None:
        hits = sorted(base.glob("state/*/_pipeline_state.json"))
        state_file = hits[0] if hits else None

    ledger_file = _first(base, ("ledger.json",))
    if ledger_file is None:
        hits = sorted(base.glob("ids/*/ledger.json"))
        ledger_file = hits[0] if hits else None

    missing = [track for track in REQUIRED_TRACKS if track not in tracks]
    name = str(master.get("project") or master.get("name") or base.name)

    return {
        "path": str(base),
        "name": name,
        "tracks": tracks,
        "track_count": len([key for key in tracks if key not in ("CARD", "TXT")]),
        "missing": missing,
        "master": _rel(base, master_path),
        "sidecars": {
            "state": _rel(base, state_file),
            "ledger": _rel(base, ledger_file),
        },
        "fps": master.get("fps"),
        "duration_s": master.get("total_dur"),
        "event_counts": master.get("event_counts") or {},
        "warnings": warnings,
    }


def _validate_path(raw: Any) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ProjectError(ERROR_PATH_REQUIRED, "缺少项目目录 path（必须是绝对路径）")
    text = raw.strip().strip('"')
    if not os.path.isabs(text):
        raise ProjectError(ERROR_PATH_RELATIVE, f"项目目录必须是绝对路径：{text}", detail={"path": text})
    path = Path(text).expanduser()
    if not path.exists():
        raise ProjectError(ERROR_NOT_FOUND, f"目录不存在：{path}", detail={"path": str(path)})
    if not path.is_dir():
        raise ProjectError(ERROR_NOT_DIR, f"不是目录：{path}", detail={"path": str(path)})
    if not os.access(path, os.R_OK | os.X_OK):
        raise ProjectError(ERROR_NOT_READABLE, f"目录不可读：{path}", detail={"path": str(path)})
    return path.resolve()


def open_project_dir(raw_path: Any) -> Dict[str, Any]:
    """校验并登记一个真实项目目录，同时设为当前项目。源目录零写入。"""
    base = _validate_path(raw_path)
    info = inspect_dir(base)
    if "V01" not in info["tracks"]:
        raise ProjectError(
            ERROR_NO_TRACKS,
            "不是十轨项目目录：缺少 V01 剪段文件（V01_视频轨.json / timeline/V01_cuts.json）",
            detail={"path": str(base), "found": sorted(info["tracks"])},
        )

    project_id = project_id_for(base)
    entry = {
        "project_id": project_id,
        "title": info["name"] or base.name,
        "name": info["name"] or base.name,
        "path": str(base),
        "kind": "opened",
        "mode": "ten",
        "opened_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tracks": info["tracks"],
        "track_count": info["track_count"],
        "missing": info["missing"],
        "sidecars": info["sidecars"],
        "fps": info["fps"],
        "duration_s": info["duration_s"],
    }

    registry = read_registry(strict=True)
    registry["projects"][project_id] = entry
    registry["current"] = project_id
    registry["version"] = REGISTRY_VERSION
    _write_registry(registry)

    return {
        "ok": True,
        "read_only": True,
        "project": entry,
        "inspect": {
            "name": info["name"],
            "tracks": info["tracks"],
            "missing": info["missing"],
            "master": info["master"],
            "sidecars": info["sidecars"],
            "event_counts": info["event_counts"],
            "warnings": info["warnings"],
        },
        "registry": str(registry_path()),
    }


def _path_still_ok(entry: Dict[str, Any]) -> bool:
    base = Path(str(entry.get("path") or ""))
    if not base.is_dir():
        return False
    return _first(base, derive.CANDIDATES["V01"]) is not None


def opened_projects() -> List[Dict[str, Any]]:
    registry = read_registry()
    out: List[Dict[str, Any]] = []
    current = registry.get("current")
    for entry in registry["projects"].values():
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        item["valid"] = _path_still_ok(entry)
        item["current"] = item.get("project_id") == current
        out.append(item)
    out.sort(key=lambda item: str(item.get("opened_at") or ""), reverse=True)
    return out


def demo_projects() -> List[Dict[str, Any]]:
    root = store.data_root()
    out: List[Dict[str, Any]] = []
    for item in store.list_projects():
        row = dict(item)
        row["kind"] = "demo"
        row["path"] = str(root / str(item.get("project_id")))
        row["title"] = row.get("title") or row.get("project_id")
        out.append(row)
    return out


def list_projects() -> Dict[str, Any]:
    """demo（data/ 下）+ 已打开项目；current 指当前项目 id，可为空。"""
    registry = read_registry()
    current = registry.get("current")
    opened = opened_projects()
    demo = demo_projects()
    if current is None:
        current = None
    return {
        "ok": True,
        "projects": opened + demo,
        "opened": opened,
        "demo": demo,
        "current": current,
        "data_root": str(store.data_root()),
        "registry": str(registry_path()),
        "state_dir": str(state_dir()),
    }


def current_project() -> Dict[str, Any]:
    registry = read_registry(strict=True)
    current = registry.get("current")
    entry = (registry.get("projects") or {}).get(current) if current else None
    if not isinstance(entry, dict):
        return {"ok": True, "project": None, "current": None, "registry": str(registry_path())}
    item = dict(entry)
    item["valid"] = _path_still_ok(entry)
    item["current"] = True
    return {
        "ok": True,
        "project": item,
        "current": current,
        "registry": str(registry_path()),
        "warnings": []
        if item["valid"]
        else [{"code": "PROJECT_PATH_MISSING", "ref": item.get("path", ""), "detail": "登记的项目目录已不可用"}],
    }


def close_project() -> Dict[str, Any]:
    registry = read_registry(strict=True)
    closed = registry.get("current")
    if closed and closed in registry["projects"]:
        registry["projects"].pop(closed, None)
    registry["current"] = None
    _write_registry(registry)
    return {"ok": True, "closed": closed, "current": None}


def resolve_base(project_id: str) -> Path:
    """project_id → 目录：先查登记簿，再回落到 data/ 下的 demo。"""
    registry = read_registry()
    entry = (registry.get("projects") or {}).get(project_id)
    if isinstance(entry, dict):
        base = Path(str(entry.get("path") or ""))
        if not base.is_dir():
            raise ProjectError(
                ERROR_MISSING,
                f"项目目录已不存在：{base}（请重新打开）",
                status=404,
                detail={"project_id": project_id, "path": str(base)},
            )
        return base
    return store.project_dir(project_id)
