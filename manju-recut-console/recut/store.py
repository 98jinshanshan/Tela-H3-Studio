# -*- coding: utf-8 -*-
"""项目数据存取：路径解析、只读读取、原子写入、mtime 快照。

数据真源约定（与 2026-12-14 会话里的 S7/S8 口径一致）::

    data/<project_id>/
        project.json            项目元信息（acts 幕结构、fps、duration_s）
        timeline/V01_cuts.json  剪段表（成片时间轴唯一真源）
        timeline/B4_events.json B4 四表（KFN/FX/TRN/FLT）事件
        timeline/A01_narration.json  旁白事件
        timeline/A02_bgm.json   BGM 事件（v2 schema，in_s/out_s 必填）
        timeline/A03_sfx.json   SFX 事件
        timeline/A04_beat_sfx.json  卡点音效事件
        state.json              生成状态（state.GEN.by_lens）
        ledger.json             候选账本（CAT 事件）
        features/bgm_features.json  曲库离线特征（R-AUD-09 产物）
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator, List

PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_ROOT = ROOT / "data"


class ProjectNotFound(Exception):
    """项目目录不存在。"""


class BadProjectId(Exception):
    """项目 ID 不合法（路径穿越防线）。"""


def data_root() -> Path:
    env = os.environ.get("RECUT_DATA_ROOT")
    return Path(env).expanduser().resolve() if env else DEFAULT_DATA_ROOT


def project_dir(project_id: str) -> Path:
    if not PROJECT_ID_RE.match(project_id or ""):
        raise BadProjectId(project_id)
    path = data_root() / project_id
    if not path.is_dir():
        raise ProjectNotFound(project_id)
    return path


def list_projects() -> List[Dict[str, Any]]:
    """列出数据根下的全部项目；缺 project.json 的目录也列出并标 invalid。"""
    root = data_root()
    if not root.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or not PROJECT_ID_RE.match(entry.name):
            continue
        meta_path = entry / "project.json"
        item: Dict[str, Any] = {"project_id": entry.name, "valid": meta_path.is_file()}
        if item["valid"]:
            try:
                meta = read_json(meta_path)
                item["title"] = meta.get("title", entry.name)
                item["duration_s"] = meta.get("duration_s")
                item["episode"] = meta.get("episode")
            except (OSError, ValueError):
                item["valid"] = False
        out.append(item)
    return out


def read_json(path: Path, default: Any = None) -> Any:
    """读 JSON；文件缺失返回 default，损坏抛 ValueError（不静默吞掉）。"""
    if not path.is_file():
        return default
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json_atomic(path: Path, payload: Any) -> None:
    """同目录临时文件 + os.replace，避免半截 JSON 落盘。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def snapshot_mtimes(directory: Path) -> Dict[str, int]:
    """递归记录文件 mtime_ns，用于证明读接口零写入。"""
    snap: Dict[str, int] = {}
    if not directory.is_dir():
        return snap
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(directory))] = path.stat().st_mtime_ns
    return snap


def iter_project_files(project_id: str) -> Iterator[Path]:
    base = project_dir(project_id)
    for path in sorted(base.rglob("*")):
        if path.is_file():
            yield path
