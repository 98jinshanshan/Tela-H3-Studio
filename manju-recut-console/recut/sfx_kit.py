# -*- coding: utf-8 -*-
"""sfx-kit 元数据索引的只读查询层（P1a）。

只读 `docs/sfx_kit/sounds.index.json`，提供筛选、落点计算与素材路径解析。
不扫描 WAV、不写任何文件；缺素材时返回明确状态，不猜路径、不伪造条目。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = ROOT / "docs/sfx_kit/sounds.index.json"
AUDIO_ROOT = ROOT / "assets/sfx_kit"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ENTRY_FIELDS = (
    "id",
    "category",
    "duration",
    "fits_seconds",
    "sync",
    "timing",
    "level",
    "under_voiceover_db",
    "tags",
    "use_for",
    "avoid_for",
    "sha256",
)


class SfxKitError(ValueError):
    """索引/参数错误；API 层按 status 转成 JSON 错误。"""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def payload(self) -> Dict[str, Any]:
        return {"ok": False, "code": self.code, "error": self.message}


def load_index(path: Optional[Path] = None) -> Dict[str, Any]:
    target = Path(path) if path else INDEX_PATH
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise SfxKitError("E_SFX_INDEX_MISSING", f"sfx-kit 索引不存在：{target}", 500) from exc
    except OSError as exc:
        raise SfxKitError("E_SFX_INDEX_READ", f"sfx-kit 索引读取失败：{exc}", 500) from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SfxKitError("E_SFX_INDEX_JSON", f"sfx-kit 索引不是合法 JSON：{exc}", 500) from exc
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        raise SfxKitError("E_SFX_INDEX_EMPTY", "sfx-kit 索引没有 entries", 500)
    return data


def entries_of(data: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    return list((data or load_index()).get("entries") or [])


def categories_of(data: Optional[Dict[str, Any]] = None) -> List[str]:
    payload = data or load_index()
    declared = payload.get("categories")
    if isinstance(declared, list) and declared:
        return [str(item) for item in declared]
    return sorted({str(entry.get("category")) for entry in payload.get("entries") or [] if entry.get("category")})


def index_meta(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    payload = data or load_index()
    return {
        "source": payload.get("source"),
        "version": payload.get("version"),
        "commit": payload.get("commit"),
        "license": payload.get("license"),
        "category_count": payload.get("category_count", len(payload.get("categories") or [])),
        "entry_count": payload.get("entry_count", len(payload.get("entries") or [])),
        "sounds_json_bytes": payload.get("sounds_json_bytes"),
        "sounds_json_sha256": payload.get("sounds_json_sha256"),
        "missing_fields": payload.get("missing_fields") or {},
    }


def get_entry(entry_id: str, data: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(entry_id, str) or not ID_RE.fullmatch(entry_id):
        raise SfxKitError("E_SFX_BAD_ID", f"音效 id 不合法：{entry_id!r}", 400)
    return next((entry for entry in entries_of(data) if entry.get("id") == entry_id), None)


def _text_blob(entry: Dict[str, Any]) -> str:
    parts: List[str] = [
        str(entry.get("id") or ""),
        str(entry.get("category") or ""),
    ]
    for key in ("tags", "use_for", "avoid_for"):
        value = entry.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
    sync = entry.get("sync")
    if isinstance(sync, dict):
        parts.append(str(sync.get("meets") or ""))
        parts.append(str(sync.get("how") or ""))
    return " ".join(parts).lower()


def _as_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def filter_entries(
    entries: Iterable[Dict[str, Any]],
    *,
    category: Optional[str] = None,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    use_for: Optional[str] = None,
    avoid_for: Optional[str] = None,
    min_duration: Optional[float] = None,
    max_duration: Optional[float] = None,
    fit: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """按索引字段过滤；多个条件为 AND，tag/文本为大小写不敏感包含。"""
    needle = (q or "").strip().lower()
    tag_needle = (tag or "").strip().lower()
    use_needle = (use_for or "").strip().lower()
    avoid_needle = (avoid_for or "").strip().lower()
    lo = _as_float(min_duration)
    hi = _as_float(max_duration)
    fit_value = _as_float(fit)

    out: List[Dict[str, Any]] = []
    for entry in entries:
        if category and entry.get("category") != category:
            continue
        duration = _as_float(entry.get("duration"))
        if lo is not None and (duration is None or duration < lo):
            continue
        if hi is not None and (duration is None or duration > hi):
            continue
        if needle and needle not in _text_blob(entry):
            continue
        tags = [str(t).lower() for t in (entry.get("tags") or [])]
        if tag_needle and not any(tag_needle in t for t in tags):
            continue
        use_text = " ".join(str(x).lower() for x in (entry.get("use_for") or []))
        if use_needle and use_needle not in use_text:
            continue
        avoid_text = " ".join(str(x).lower() for x in (entry.get("avoid_for") or []))
        if avoid_needle and avoid_needle not in avoid_text:
            continue
        if fit_value is not None:
            span = entry.get("fits_seconds")
            if not isinstance(span, list) or len(span) != 2:
                continue
            fmin, fmax = _as_float(span[0]), _as_float(span[1])
            if fmin is None or fmax is None or not (fmin <= fit_value <= fmax):
                continue
        out.append(entry)
    return out


def placement(entry: Dict[str, Any], moment: float, *, covered_by_voiceover: bool = False) -> Dict[str, Any]:
    """`at = 画面时刻 − sync.at`；缺 sync.at 时明确报错，不猜。"""
    sync = entry.get("sync")
    sync_at = _as_float((sync or {}).get("at")) if isinstance(sync, dict) else None
    if sync_at is None:
        raise SfxKitError("E_SFX_NO_SYNC", f"{entry.get('id')} 缺少 sync.at", 422)
    moment_value = _as_float(moment)
    if moment_value is None:
        raise SfxKitError("E_SFX_BAD_MOMENT", f"画面时刻不是有限数字：{moment!r}", 400)
    under = _as_float(entry.get("under_voiceover_db")) or 0.0
    return {
        "moment": moment_value,
        "sync_at": sync_at,
        "at": round(moment_value - sync_at, 6),
        "covered_by_voiceover": bool(covered_by_voiceover),
        "under_voiceover_db": under,
        "gain_db": under if covered_by_voiceover else 0.0,
    }


def audio_relpath(entry_id: str) -> str:
    return f"assets/sfx_kit/{entry_id}.wav"


def audio_path(entry_id: str) -> Path:
    """解析到 AUDIO_ROOT 下的固定文件名；非法 id 直接拒绝，防路径穿越。"""
    if not isinstance(entry_id, str) or not ID_RE.fullmatch(entry_id):
        raise SfxKitError("E_SFX_BAD_ID", f"音效 id 不合法：{entry_id!r}", 400)
    root = AUDIO_ROOT.resolve()
    path = (root / f"{entry_id}.wav").resolve()
    if path.parent != root:
        raise SfxKitError("E_SFX_BAD_PATH", "素材路径越界", 400)
    return path


def resolve_audio(entry_id: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """返回 ready / missing / unknown_id / bad_id，不创建目录、不猜文件。"""
    if not isinstance(entry_id, str) or not ID_RE.fullmatch(entry_id):
        return {"id": entry_id, "status": "bad_id", "exists": False, "path": None}
    if get_entry(entry_id, data) is None:
        return {"id": entry_id, "status": "unknown_id", "exists": False, "path": audio_relpath(entry_id)}
    path = audio_path(entry_id)
    if path.is_file():
        return {
            "id": entry_id,
            "status": "ready",
            "exists": True,
            "path": audio_relpath(entry_id),
            "bytes": path.stat().st_size,
        }
    return {
        "id": entry_id,
        "status": "missing",
        "exists": False,
        "path": audio_relpath(entry_id),
        "hint": "运行 python3 tools/fetch_sfx_kit.py 下载 CC0 WAV",
    }


def decorate(entry: Dict[str, Any], data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """列表/详情返回：12 个索引字段 + 只读素材状态。"""
    item = {field: entry.get(field) for field in ENTRY_FIELDS}
    item["audio"] = resolve_audio(str(entry.get("id") or ""), data)
    return item
