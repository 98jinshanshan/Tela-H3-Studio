# -*- coding: utf-8 -*-
"""十轨 ↔ 6 文件契约适配层。

原版十轨项目的 V01 剪段字段是 ``{id,lens,src,src_t0,src_dur,dur,t0,speed,jitter,trimmed}``，
本控制台的 6 文件契约是 ``{unit_id,lens_id,src,src_in_s,src_out_s,t0,dur}``。直接把真实项目
接到控制台会得到一条空 V01（字段名不匹配，``unit_id`` 不存在），而且不会报错。本模块把
"字段名不一样"从隐式失败改成显式契约：

* :func:`to_six_files`：十轨 → 6 文件（**只读派生**，不写源目录）；
* :func:`to_ten_tracks`：6 文件 → 十轨（纯投影，不落盘）；
* :func:`write_projection`：把 6 文件投影写回十轨源目录（白名单字段 + revision + ``.bak`` + 原子写）。

三条硬约束：

1. **单位统一秒**。所有时间字段进入 6 文件时都是秒；源项目若在 ``project.json`` 里显式声明
   ``time_unit: "ms"`` 或 ``"frame"``，按声明换算，不猜。没有声明一律按秒。
2. **不静默空轴**。V01 缺失或没有任何可映射剪段 → ``RECUT-3005``；缺可选文件只进
   ``warnings[]``，不生成假数据。
3. **``_unknown`` 保留原字段**。没进映射表的字段原样放进条目的 ``_unknown``，写回时再合入；
   映射不出来的整条事件放进文档级 ``_unmapped``，写回时原样保留，绝不按"看起来合理"猜。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence, Tuple

from . import store

CONTRACT = "recut.contract.v1"
ERROR_EMPTY_AXIS = "RECUT-3005"
RECUT_3005 = ERROR_EMPTY_AXIS
ERROR_BAD_SOURCE = "RECUT-3006"
ERROR_REVISION = "E_REVISION"

#: 6 文件契约里的相对路径（与 edit.py 的白名单保持一致）。
V01 = "timeline/V01_cuts.json"
B4 = "timeline/B4_events.json"
A01 = "timeline/A01_narration.json"
A02 = "timeline/A02_bgm.json"
A03 = "timeline/A03_sfx.json"
A04 = "timeline/A04_beat_sfx.json"
SUB = "timeline/SUB_subtitles.json"

SIX_FILES: Tuple[str, ...] = (V01, B4, A01, A02, A03, A04, SUB)
SIX_CORE: Tuple[str, ...] = (V01, B4, A01, A02, A03, A04)

#: 十轨逻辑名 → 6 文件路径。B4 是 4 条视觉轨的合订本。
TRACK_TO_FILE = {
    "V01": V01,
    "KFN": B4,
    "TRN": B4,
    "FX": B4,
    "FLT": B4,
    "A01": A01,
    "A02": A02,
    "A03": A03,
    "A04": A04,
    "SUB": SUB,
}
TRACKS: Tuple[str, ...] = tuple(TRACK_TO_FILE)
B4_ARRAYS: Tuple[str, ...] = ("kfn", "trn", "fx", "flt")

#: 真实项目可能使用的文件名；按顺序取第一个存在的。
CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "V01": (V01, "timeline/V01_视频轨.json", "V01_视频轨.json", "timeline/V01.json", "V01_cuts.json", "V01.json"),
    "B4": (B4, "B4_events.json"),
    "KFN": ("timeline/KFN_关键帧轨.json", "KFN_关键帧轨.json", "timeline/KFN.json", "timeline/KFN_keyframes.json", "KFN.json", "KFN_keyframes.json"),
    "TRN": ("timeline/TRN_转场轨.json", "TRN_转场轨.json", "timeline/TRN.json", "timeline/TRN_transitions.json", "TRN.json"),
    "FX": ("timeline/FX_特效轨.json", "FX_特效轨.json", "timeline/FX.json", "timeline/FX_cards.json", "FX.json"),
    "CARD": ("timeline/CARD_卡片轨.json", "CARD_卡片轨.json", "timeline/CARD.json", "CARD.json"),
    "FLT": ("timeline/FLT_滤镜轨.json", "FLT_滤镜轨.json", "timeline/FLT.json", "timeline/FLT_filters.json", "FLT.json"),
    "A01": (A01, "timeline/A01_旁白轨.json", "A01_旁白轨.json", "timeline/A01.json", "A01_narration.json", "A01.json"),
    "A02": (A02, "timeline/A02_BGM.json", "A02_BGM.json", "timeline/A02.json", "A02_bgm.json", "A02.json"),
    "A03": (A03, "timeline/A03_SFX.json", "A03_SFX.json", "timeline/A03.json", "A03_sfx.json", "A03.json"),
    "A04": (A04, "timeline/A04_BEAT.json", "A04_BEAT.json", "timeline/A04.json", "A04_beat_sfx.json", "A04.json"),
    "SUB": (SUB, "timeline/SUB_字幕轨.json", "SUB_字幕轨.json", "timeline/SUB.json", "timeline/subtitles.json", "SUB_subtitles.json", "SUB.json"),
    "TXT": ("timeline/TXT_花字标题.json", "TXT_花字标题.json", "timeline/TXT.json", "TXT.json"),
}

#: 字段映射表（也是文档 docs/CONTRACT_ADAPTER.md 的机器可读版本）。
#: 运算字段用文字标明：``src_out_s = src_t0 + src_dur``。
FIELD_MAP: Dict[str, Dict[str, Any]] = {
    "V01": {
        "description": "十轨 V01 剪段 ↔ 6 文件 V01.units",
        "ten_to_six": {
            "id": "unit_id",
            "lens": "lens_id",
            "src": "src",
            "src_t0": "src_in_s",
            "src_dur": "src_out_s = src_t0 + src_dur",
            "t0": "t0",
            "dur": "dur",
            "speed": "speed（可选；原版 speed = dur / src_dur，即 src_dur = dur / speed）",
            "crop": "crop（可选，原样保留）",
            "jitter": "_unknown.jitter",
            "trimmed": "_unknown.trimmed",
        },
        "six_to_ten": {
            "unit_id": "id",
            "lens_id": "lens",
            "src": "src",
            "src_in_s": "src_t0",
            "src_out_s": "src_dur = src_out_s - src_in_s",
            "t0": "t0",
            "dur": "dur",
            "speed": "speed（可选；src_dur = dur / speed）",
            "crop": "crop（可选）",
            "_unknown": "原样合入（jitter/trimmed/自定义字段）",
        },
    },
    "KFN": {
        "description": "属性关键帧 / 三种预设关键帧",
        "ten_to_six": {
            "id": "event_id",
            "lens": "lens_id",
            "kind|type|preset（push_in/shake/hold）": "kind",
            "attr=scale + to>from": "kind=push_in",
            "attr=scale + to==from": "kind=hold",
            "attr=rotation/shake/translate/x/y/position": "kind=shake",
            "attr=hold/freeze": "kind=hold",
            "prop=*.zoom/scale + keys 上升": "kind=push_in（真实样例 crop.zoom）",
            "prop=*.shake / overlay.x|y": "kind=shake（真实样例 screen.shake / overlay.x）",
            "prop=alpha（opacity 淡入淡出）": "_unmapped（三种预设没有淡入淡出，不猜）",
            "attr 无法判定": "_unmapped（保留原条目 + warning，不猜）",
            "t/at/target/offset_s/dur": "同名字段（秒）",
            "其余字段": "_unknown",
        },
        "six_to_ten": {
            "event_id": "id",
            "lens_id": "lens",
            "kind": "kind / preset（属性关键帧额外写 preset）",
            "t/at/target/offset_s/dur": "同名字段（秒）",
            "_unknown": "原样合入（attr/from/to/ease 等）",
        },
    },
    "TRN": {
        "description": "TRN 的 type ↔ kind",
        "ten_to_six": {
            "id": "event_id",
            "type": "kind（cut/dissolve/fade；hard_cut/fast_switch/crossfade 有同义映射）",
            "未知 type": "_unmapped（保留原条目 + warning，不猜）",
            "at/target/t/offset_s/dur": "同名字段（秒）",
            "其余字段": "_unknown",
        },
        "six_to_ten": {
            "event_id": "id",
            "kind": "type",
            "at/target/t/offset_s/dur": "同名字段（秒）",
            "_unknown": "原样合入",
        },
    },
    "FX": {
        "ten_to_six": {"id": "event_id", "type": "kind", "at/target/t/offset_s/dur": "同名字段（秒）", "card/text/name": "同名字段", "其余字段": "_unknown"},
        "six_to_ten": {"event_id": "id", "kind": "type", "at/target/t/offset_s/dur": "同名字段（秒）", "card/text/name": "同名字段", "_unknown": "原样合入"},
    },
    "FLT": {
        "ten_to_six": {"id": "event_id", "type": "kind", "at/target/t/offset_s/dur": "同名字段（秒）", "name": "name", "其余字段": "_unknown"},
        "six_to_ten": {"event_id": "id", "kind": "type", "at/target/t/offset_s/dur": "同名字段（秒）", "name": "name", "_unknown": "原样合入"},
    },
    "A01": {
        "ten_to_six": {
            "id": "event_id",
            "offset": "offset_s",
            "voice|voice_id": "voice_id（可选）",
            "rate": "rate（可选）",
            "words[]": "words[]（可选，时间统一秒）",
            "at/target/t/t0/dur/text": "同名字段（秒）",
            "其余字段": "_unknown",
        },
        "six_to_ten": {
            "event_id": "id",
            "offset_s": "offset",
            "voice_id/rate/words": "同名字段（可选）",
            "at/target/t/t0/dur/text": "同名字段（秒）",
            "_unknown": "原样合入",
        },
    },
    "A02": {
        "ten_to_six": {
            "id": "event_id",
            "src_in_s|src_t0": "in_s",
            "src_out_s": "out_s",
            "in_s+dur（缺 out_s 时）": "out_s（可唯一推出才补）",
            "volume": "gain（真实样例 A02 用 volume）",
            "t0/dur/gain/fade_*/hard_cut/track_key/continuity": "同名字段（秒）",
            "其余字段": "_unknown",
        },
        "six_to_ten": {"event_id": "id", "in_s": "in_s", "out_s": "out_s", "t0/dur/gain/fade_*/hard_cut/track_key/continuity": "同名字段（秒）", "_unknown": "原样合入"},
    },
    "A03": {
        "ten_to_six": {"id": "event_id", "type": "kind", "at/target/t/t0/offset_s/dur": "同名字段（秒）", "origin/src/sfx_id/class/gain": "同名字段", "其余字段": "_unknown"},
        "six_to_ten": {"event_id": "id", "kind": "type", "at/target/t/t0/offset_s/dur": "同名字段（秒）", "origin/src/sfx_id/class/gain": "同名字段", "_unknown": "原样合入"},
    },
    "A04": {
        "ten_to_six": {"id": "event_id", "type": "kind", "at/target/t/t0/offset_s/visual_t/onset_t/dur": "同名字段（秒）", "sfx": "sfx_id（真实样例 A04 用 sfx）", "其余字段": "_unknown"},
        "six_to_ten": {"event_id": "id", "kind": "type", "at/target/t/t0/offset_s/visual_t/onset_t/dur": "同名字段（秒）", "_unknown": "原样合入"},
    },
    "SUB": {
        "ten_to_six": {"id|sub_id": "event_id", "start|start_s|t": "t0（秒）", "end（配合 start）": "dur = end - start", "text|content": "text", "speaker": "speaker", "words[]": "words[]（可选，秒）", "其余字段": "_unknown"},
        "six_to_ten": {"event_id": "id", "t0": "start", "dur": "dur", "text": "text", "speaker": "speaker", "words": "words", "_unknown": "原样合入"},
    },
}

#: 兼容别名：有些调用方按这个名字取映射表。
MAPPING_TABLE = FIELD_MAP

#: 写回白名单（只允许这些字段被 6 文件投影改写；其余原字段一律原样保留）。
WRITE_WHITELIST: Dict[str, Tuple[str, ...]] = {
    "V01": ("id", "lens", "src", "src_t0", "src_dur", "dur", "t0", "speed", "crop"),
    "KFN": ("id", "lens", "t", "at", "target", "offset_s", "dur", "kind", "preset", "attr", "attribute", "property", "prop", "from", "to", "value", "ease"),
    "TRN": ("id", "at", "target", "t", "offset_s", "type", "kind", "dur"),
    "FX": ("id", "at", "target", "t", "t0", "offset_s", "type", "kind", "card", "text", "name", "dur"),
    "FLT": ("id", "at", "target", "t", "t0", "offset_s", "type", "kind", "name", "dur"),
    "A01": ("id", "at", "target", "t", "t0", "offset_s", "dur", "text", "lens", "lens_id", "voice_id", "rate", "words"),
    "A02": ("id", "at", "target", "t", "t0", "offset_s", "dur", "src", "in_s", "out_s", "gain", "volume", "fade_in_s", "fade_out_s", "hard_cut", "track_key", "continuity", "type", "kind"),
    "A03": ("id", "at", "target", "t", "t0", "offset_s", "dur", "type", "kind", "origin", "src", "sfx_id", "sfx", "class", "gain"),
    "A04": ("id", "at", "target", "t", "t0", "offset_s", "visual_t", "onset_t", "dur", "type", "kind", "sfx_id", "sfx", "class", "gain"),
    "SUB": ("id", "at", "target", "t", "start", "start_s", "t0", "dur", "text", "content", "speaker", "words"),
}

KFN_PRESETS: Tuple[str, ...] = ("push_in", "shake", "hold")
TRN_TYPES: Tuple[str, ...] = ("cut", "dissolve", "fade")
TRN_SYNONYMS = {
    "cut": "cut",
    "none": "cut",
    "hard_cut": "cut",
    "hardcut": "cut",
    "fast_switch": "cut",
    "fastswitch": "cut",
    "dissolve": "dissolve",
    "crossfade": "dissolve",
    "cross_fade": "dissolve",
    "cross-fade": "dissolve",
    "fade": "fade",
    "fade_in": "fade",
    "fade_out": "fade",
    "black": "fade",
    "dip_to_black": "fade",
}

#: 源项目 project.json 的 time_unit → 1 单位等于多少秒。
TIME_UNITS = {
    "s": 1.0,
    "sec": 1.0,
    "secs": 1.0,
    "second": 1.0,
    "seconds": 1.0,
    "ms": 0.001,
    "millisecond": 0.001,
    "milliseconds": 0.001,
    "frame": None,  # 需要 fps
    "frames": None,
    "fps": None,
}


class ContractError(Exception):
    """适配层的可预期失败：``code`` 给调用方，``status`` 建议 HTTP 状态。"""

    def __init__(self, code: str, message: str, status: int = 422, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra

    def payload(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"ok": False, "code": self.code, "error": self.message}
        out.update(self.extra)
        return out


def _warn(code: str, ref: str, detail: str) -> Dict[str, str]:
    return {"code": code, "ref": ref, "detail": detail}


def _r(value: float) -> float:
    return round(float(value), 6)


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _num(value: Any) -> Optional[float]:
    return float(value) if _is_num(value) else None


def _fps_of(project: Mapping[str, Any]) -> float:
    try:
        fps = float(project.get("fps") or 24.0)
    except (TypeError, ValueError):
        return 24.0
    return fps if fps > 0 else 24.0


def _unit_scale(time_unit: Any, fps: float) -> Tuple[float, Optional[str]]:
    """返回 (1 个源时间单位 = 多少秒, 错误说明)。未声明按秒。"""
    key = str(time_unit or "s").strip().lower()
    if key not in TIME_UNITS:
        return 1.0, f"未知 time_unit={time_unit!r}，按秒处理"
    scale = TIME_UNITS[key]
    if scale is None:
        return 1.0 / fps, None
    return scale, None


def _first_file(base: Path, names: Sequence[str]) -> Optional[Path]:
    for name in names:
        path = base / name
        if path.is_file():
            return path
    return None


def _doc_array(doc: Any, key: str) -> List[Any]:
    if isinstance(doc, list):
        return copy.deepcopy(doc)
    if isinstance(doc, dict):
        value = doc.get(key)
        if isinstance(value, list):
            return copy.deepcopy(value)
        events = doc.get("events")
        if isinstance(events, list):
            return copy.deepcopy(events)
    return []


def _v01_units(doc: Any) -> List[Any]:
    """V01 既有 6 文件的 ``units``，也有原版十轨的 ``events``。"""
    if not isinstance(doc, dict):
        return []
    for key in ("units", "events"):
        value = doc.get(key)
        if isinstance(value, list):
            return value
    return []


def _detect_mode(raw: Mapping[str, Any]) -> str:
    """判断源契约：``ten`` / ``six`` / ``empty``。"""
    v01 = raw.get("v01")
    units = _v01_units(v01)
    if not units:
        return "empty"
    six = sum(1 for u in units if isinstance(u, dict) and ("unit_id" in u or "src_in_s" in u))
    ten = sum(
        1
        for u in units
        if isinstance(u, dict) and "unit_id" not in u and any(k in u for k in ("id", "src_t0", "src_dur"))
    )
    if six:
        return "six"
    if ten:
        return "ten"
    # V01 没有可辨识字段时，退一步看 B4 的关键帧/转场形状。
    b4 = raw.get("b4") or {}
    for event in (b4.get("kfn") or []) if isinstance(b4, dict) else []:
        if isinstance(event, dict) and any(k in event for k in ("attr", "attribute", "property", "prop")):
            return "ten"
    for event in (b4.get("trn") or []) if isinstance(b4, dict) else []:
        if isinstance(event, dict) and "type" in event and "kind" not in event:
            return "ten"
    return "six"


def read_source(base: Path | str) -> Dict[str, Any]:
    """只读源目录，返回原始十轨/6 文件文档、布局、缺失项与 warnings。

    不做任何字段映射，也不写盘；``to_six_files`` / ``to_ten_tracks`` 都在此结果上工作。
    """
    base = Path(base)
    if not base.is_dir():
        raise ContractError(ERROR_BAD_SOURCE, f"源目录不存在：{base}", status=404)

    warnings: List[Dict[str, str]] = []
    missing: List[str] = []
    files: Dict[str, Path] = {}
    raw: Dict[str, Any] = {}

    project_path = base / "project.json"
    project = store.read_json(project_path) or {}
    # 原版项目没有 project.json，元信息在 timeline/EP01/_master.json。
    master_path = _first_file(base, ("_master.json", "timeline/_master.json", "timeline/EP01/_master.json"))
    master = store.read_json(master_path) if master_path is not None else None
    if isinstance(master, dict):
        if not isinstance(project, dict) or not project:
            project = {
                "project_id": base.name,
                "title": master.get("project") or base.name,
                "fps": master.get("fps"),
                "duration_s": master.get("total_dur"),
                "canvas": master.get("canvas"),
            }
        else:
            project = copy.deepcopy(project)
            project.setdefault("fps", master.get("fps"))
            project.setdefault("duration_s", master.get("total_dur"))
            project.setdefault("canvas", master.get("canvas"))
    if not project_path.is_file() and not isinstance(master, dict):
        warnings.append(_warn("PROJECT_META_MISSING", "project.json", "缺 project.json/_master.json，fps 按 24、时长按 V01 推导"))
    fps = _fps_of(project)
    time_unit = project.get("time_unit") or "s"
    scale, unit_warning = _unit_scale(time_unit, fps)
    if unit_warning:
        warnings.append(_warn("TIME_UNIT_UNKNOWN", "project.json", unit_warning))

    for track in ("V01", "A01", "A02", "A03", "A04", "SUB"):
        path = _first_file(base, CANDIDATES[track])
        if path is None:
            if track == "V01":
                missing.append(CANDIDATES[track][0])
                warnings.append(_warn("MISSING_FILE", "V01", "缺少 V01 剪段文件；适配层拒绝静默空轴"))
            elif track != "SUB":
                missing.append(CANDIDATES[track][0])
                warnings.append(
                    _warn("MISSING_FILE", track, f"缺少 {' / '.join(CANDIDATES[track][:3])}，该轨不派生（不伪造）")
                )
            continue
        files[track] = path
        raw[track.lower()] = store.read_json(path)

    b4_path = _first_file(base, CANDIDATES["B4"])
    if b4_path is not None:
        files["B4"] = b4_path
        b4 = store.read_json(b4_path)
        raw["b4"] = b4 if isinstance(b4, dict) else {"events": b4}
    else:
        raw["b4"] = {}

    for track in ("KFN", "TRN", "FX", "CARD", "FLT", "TXT"):
        path = _first_file(base, CANDIDATES[track])
        if path is None:
            continue
        files[track] = path
        raw[track.lower()] = _doc_array(store.read_json(path), track.lower())

    # 原版 CARD_卡片轨 与 FX_特效轨 是同一套 overlay 卡片；只在 FX 缺失时作为别名，
    # 两份都在且内容不同则明确告警，不静默二选一。
    if isinstance(raw.get("card"), list):
        if not isinstance(raw.get("fx"), list):
            raw["fx"] = copy.deepcopy(raw["card"])
            files["FX"] = files["CARD"]
            warnings.append(_warn("TRACK_ALIAS", "CARD", "CARD_卡片轨 作为 FX 轨别名接入（原版没有独立 FX 数据）"))
        elif raw["fx"] != raw["card"]:
            warnings.append(_warn("DUPLICATE_TRACK", "CARD", "CARD_卡片轨 与 FX_特效轨 内容不同；按 FX 接入，CARD 事件保留在源文件不写回"))

    if isinstance(raw.get("txt"), list) and raw["txt"]:
        warnings.append(
            _warn(
                "UNSUPPORTED_TRACK",
                "TXT",
                f"TXT_花字标题 有 {len(raw['txt'])} 条事件，但 6 文件契约没有 TXT 落点；不映射、不伪造，源文件保留",
            )
        )

    if b4_path is None and not any(track in files for track in ("KFN", "TRN", "FX", "CARD", "FLT")):
        missing.append(CANDIDATES["B4"][0])
        warnings.append(_warn("MISSING_FILE", "B4", "缺少 B4_events.json / 单轨 KFN/TRN/FX/FLT，视觉事件轨为空"))

    raw["v01"] = raw.get("v01") if isinstance(raw.get("v01"), dict) else ({"units": []} if raw.get("v01") is not None else None)
    mode = _detect_mode(raw)

    return {
        "base": base,
        "project": project,
        "fps": fps,
        "time_unit": str(time_unit),
        "time_scale": scale,
        "raw": raw,
        "files": files,
        "warnings": warnings,
        "missing": missing,
        "mode": mode,
    }


def _merge_visual_arrays(bundle: Mapping[str, Any]) -> Dict[str, Any]:
    """把 B4 合订本与单轨文件合并成一份 B4 文档。"""
    raw = bundle.get("raw") or {}
    b4_raw = raw.get("b4")
    b4 = copy.deepcopy(b4_raw) if isinstance(b4_raw, dict) else {}
    for key in B4_ARRAYS:
        single = raw.get(key)
        if isinstance(single, list):
            b4[key] = copy.deepcopy(single)
        elif not isinstance(b4.get(key), list):
            b4[key] = []
    return b4


def _six_docs(bundle: Mapping[str, Any]) -> Dict[str, Any]:
    """6 文件源：原样返回（只补结构，不改字段）。"""
    raw = bundle.get("raw") or {}
    docs: Dict[str, Any] = {}
    if isinstance(raw.get("v01"), dict):
        v01 = copy.deepcopy(raw["v01"])
        if not isinstance(v01.get("units"), list) and isinstance(v01.get("events"), list):
            v01["units"] = v01.pop("events")
        docs[V01] = v01
    b4 = _merge_visual_arrays(bundle)
    if any(b4.get(key) for key in B4_ARRAYS) or isinstance(raw.get("b4"), dict):
        docs[B4] = b4
    for track, rel in (("a01", A01), ("a02", A02), ("a03", A03), ("a04", A04), ("sub", SUB)):
        if isinstance(raw.get(track), dict):
            docs[rel] = copy.deepcopy(raw[track])
    return docs


def _unknown_fields(item: Mapping[str, Any], consumed: Iterable[str]) -> Dict[str, Any]:
    consumed_set = set(consumed)
    return {key: copy.deepcopy(value) for key, value in item.items() if key not in consumed_set}


def _time_value(value: Any, scale: float) -> Optional[float]:
    number = _num(value)
    return _r(number * scale) if number is not None else None


def _convert_words(words: Any, scale: float) -> Any:
    """词级时间统一秒；非时间字段原样保留。"""
    if not isinstance(words, list):
        return copy.deepcopy(words)
    out: List[Any] = []
    for word in words:
        if not isinstance(word, dict):
            out.append(copy.deepcopy(word))
            continue
        item = copy.deepcopy(word)
        for key in ("t0", "t1", "start", "end", "start_s", "end_s"):
            if _is_num(item.get(key)):
                item[key] = _r(float(item[key]) * scale)
        out.append(item)
    return out


def _map_v01_unit(unit: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    uid = unit.get("id", unit.get("unit_id"))
    if not isinstance(uid, str) or not uid:
        return None
    src_t0 = _time_value(unit.get("src_t0", unit.get("src_in_s")), scale)
    src_dur = _num(unit.get("src_dur"))
    src_out = _num(unit.get("src_out_s"))
    dur = _time_value(unit.get("dur"), scale)
    t0 = _time_value(unit.get("t0"), scale)
    if src_t0 is None or dur is None or t0 is None:
        return None
    if src_dur is not None:
        src_out = src_t0 + _r(src_dur * scale)
    elif src_out is not None:
        src_out = _r(src_out * scale)
    elif _is_num(unit.get("speed")) and float(unit["speed"]) > 0:
        src_out = _r(src_t0 + dur / float(unit["speed"]))
    else:
        return None

    out: Dict[str, Any] = {
        "unit_id": uid,
        "src_in_s": _r(src_t0),
        "src_out_s": _r(src_out),
        "t0": _r(t0),
        "dur": _r(dur),
    }
    if unit.get("src") is not None:
        out["src"] = unit["src"]
    lens = unit.get("lens", unit.get("lens_id"))
    if lens is not None:
        out["lens_id"] = lens
    if _is_num(unit.get("speed")):
        out["speed"] = _num(unit.get("speed"))
    if isinstance(unit.get("crop"), dict):
        out["crop"] = copy.deepcopy(unit["crop"])
    unknown = _unknown_fields(
        unit,
        {
            "id",
            "unit_id",
            "lens",
            "lens_id",
            "src",
            "src_t0",
            "src_in_s",
            "src_dur",
            "src_out_s",
            "dur",
            "t0",
            "speed",
            "crop",
        },
    )
    if unknown:
        out["_unknown"] = unknown
    return out


def _preset_from_attr(event: Mapping[str, Any]) -> Optional[str]:
    """属性关键帧 → 三种预设。只映射能明确判定的属性，其余返回 None。"""
    attr = event.get("attr", event.get("attribute", event.get("property", event.get("prop"))))
    if not attr:
        raw_type = event.get("type")
        if isinstance(raw_type, str) and raw_type.strip().lower() not in KFN_PRESETS:
            attr = raw_type
    if not isinstance(attr, str) or not attr:
        return None
    key = attr.strip().lower()
    start, end = _num(event.get("from")), _num(event.get("to"))
    if key in ("scale", "zoom", "push_in", "pushin", "scale_x", "scale_y"):
        if start is not None and end is not None:
            if end > start:
                return "push_in"
            if end == start:
                return "hold"
        return None
    if key in ("rotation", "rotate", "shake", "translate", "x", "y", "position", "offset"):
        return "shake"
    if key in ("hold", "freeze", "none"):
        return "hold"
    return None


def _preset_from_keys(prop: Any, keys: Any) -> Optional[str]:
    """原版 KFN 的 ``prop + keys[{t,v}]`` → 三种预设。"""
    if not isinstance(prop, str) or not isinstance(keys, list) or not keys:
        return None
    name = prop.strip().lower()
    values = []
    for key in keys:
        if isinstance(key, dict):
            value = _num(key.get("v", key.get("value")))
            if value is not None:
                values.append(value)
    if "shake" in name:
        return "shake"
    if "rotate" in name or "rotation" in name:
        return "shake"
    if name.endswith(".x") or name.endswith(".y") or "position" in name or "translate" in name:
        # overlay.x / overlay.y 是位置关键帧；三种预设里只有 shake 能表达运动。
        return "shake" if len(values) >= 2 and values[-1] != values[0] else "hold"
    if "zoom" in name or "scale" in name:
        if len(values) >= 2:
            if values[-1] > values[0]:
                return "push_in"
            if values[-1] == values[0]:
                return "hold"
        return None
    if "hold" in name or "freeze" in name:
        return "hold"
    return None


def _map_kfn(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("id", event.get("event_id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    kind = event.get("kind", event.get("preset", event.get("type")))
    if isinstance(kind, str):
        kind = kind.strip().lower()
    if kind not in KFN_PRESETS:
        kind = _preset_from_attr(event)
    if kind not in KFN_PRESETS:
        kind = _preset_from_keys(event.get("prop"), event.get("keys"))
    if kind not in KFN_PRESETS:
        return None

    out: Dict[str, Any] = {"event_id": event_id, "kind": kind}
    lens = event.get("lens", event.get("lens_id"))
    if lens is not None:
        out["lens_id"] = lens
    keys = event.get("keys") if isinstance(event.get("keys"), list) else []
    # 原版 KFN 没有顶层 t/dur，时间在 keys[0].t / keys[-1].t。
    if "t" not in event and keys and isinstance(keys[0], dict):
        first_t = _time_value(keys[0].get("t"), scale)
        if first_t is not None:
            out["t"] = first_t
        if len(keys) >= 2 and isinstance(keys[-1], dict):
            last_t = _time_value(keys[-1].get("t"), scale)
            if last_t is not None and last_t >= first_t:
                out["dur"] = _r(last_t - first_t)
    for key in ("t", "offset_s", "dur"):
        if key in event:
            value = _time_value(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target"):
        if key in event:
            out[key] = event[key]
    unknown = _unknown_fields(
        event,
        {"id", "event_id", "lens", "lens_id", "kind", "preset", "type", "t", "at", "target", "offset_s", "dur"},
    )
    if unknown:
        out["_unknown"] = unknown
    return out


def _normalize_trn(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return TRN_SYNONYMS.get(key, key if key in TRN_TYPES else None)


def _map_trn(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("id", event.get("event_id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    kind = _normalize_trn(event.get("type", event.get("kind")))
    if kind is None:
        return None
    out: Dict[str, Any] = {"event_id": event_id, "kind": kind}
    for key in ("t", "offset_s", "dur"):
        if key in event:
            value = _time_value(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target"):
        if key in event:
            out[key] = event[key]
    unknown = _unknown_fields(
        event, {"id", "event_id", "type", "kind", "t", "at", "target", "offset_s", "dur"}
    )
    # 6 文件契约要求 cut 的 dur=0；原版 hard_cut/fast_switch 常带 1 帧 dur。
    # 原始值放 _source_dur 供写回投影还原，不让 edit 校验因 cut 非零时长拒绝整份文档。
    if kind == "cut" and _is_num(out.get("dur")) and float(out["dur"]) > 0:
        unknown["_source_dur"] = out["dur"]
        out["dur"] = 0.0
    if unknown:
        out["_unknown"] = unknown
    return out


def _map_generic_event(event: Mapping[str, Any], track: str, scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("id", event.get("event_id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"event_id": event_id}
    if track == "A01":
        if "offset" in event and "offset_s" not in event:
            value = _time_value(event.get("offset"), scale)
            if value is not None:
                out["offset_s"] = value
        for key in ("t", "t0", "offset_s", "dur"):
            if key in event:
                value = _time_value(event.get(key), scale)
                if value is not None:
                    out[key] = value
        for key in ("at", "target", "text"):
            if key in event:
                out[key] = event[key]
        lens = event.get("lens", event.get("lens_id"))
        if lens is not None:
            out["lens_id"] = lens
        for key in ("voice_id", "rate"):
            if key in event:
                out[key] = event[key]
        if "voice" in event and "voice_id" not in out:
            out["voice_id"] = event["voice"]
        if "words" in event:
            out["words"] = _convert_words(event["words"], scale)
        consumed = {"id", "event_id", "offset", "t", "t0", "offset_s", "dur", "at", "target", "text", "lens", "lens_id", "voice", "voice_id", "rate", "words"}
    elif track == "A02":
        if "in_s" not in event:
            value = _time_value(event.get("src_in_s", event.get("src_t0")), scale)
            if value is not None:
                out["in_s"] = value
        if "out_s" not in event:
            value = _time_value(event.get("src_out_s"), scale)
            if value is not None:
                out["out_s"] = value
        for key in ("t0", "dur", "fade_in_s", "fade_out_s"):
            if key in event:
                value = _time_value(event.get(key), scale)
                if value is not None:
                    out[key] = value
        if "gain" in event:
            out["gain"] = event["gain"]
        elif "volume" in event:
            out["gain"] = event["volume"]
        for key in ("in_s", "out_s"):
            if key in event:
                value = _time_value(event.get(key), scale)
                if value is not None:
                    out[key] = value
        if "out_s" not in out and _is_num(out.get("in_s")) and _is_num(out.get("dur")):
            out["out_s"] = _r(float(out["in_s"]) + float(out["dur"]))
        for key in ("src", "track_key", "continuity", "hard_cut", "at", "target"):
            if key in event:
                out[key] = event[key]
        kind = event.get("type", event.get("kind"))
        if kind is not None:
            out["kind"] = kind
        consumed = {
            "id",
            "event_id",
            "src_t0",
            "src_in_s",
            "src_out_s",
            "in_s",
            "out_s",
            "t0",
            "dur",
            "gain",
            "volume",
            "fade_in_s",
            "fade_out_s",
            "src",
            "track_key",
            "continuity",
            "hard_cut",
            "at",
            "target",
            "type",
            "kind",
        }
    else:
        # A03 / A04
        for key in ("t", "t0", "offset_s", "dur", "visual_t", "onset_t"):
            if key in event:
                value = _time_value(event.get(key), scale)
                if value is not None:
                    out[key] = value
        for key in ("at", "target"):
            if key in event:
                out[key] = event[key]
        kind = event.get("type", event.get("kind"))
        if kind is not None:
            out["kind"] = kind
        for key in ("origin", "src", "sfx_id", "class", "gain"):
            if key in event:
                out[key] = event[key]
        if "sfx" in event and "sfx_id" not in out:
            out["sfx_id"] = event["sfx"]
        consumed = {
            "id",
            "event_id",
            "t",
            "t0",
            "offset_s",
            "dur",
            "visual_t",
            "onset_t",
            "at",
            "target",
            "type",
            "kind",
            "origin",
            "src",
            "sfx_id",
            "sfx",
            "class",
            "gain",
        }
    unknown = _unknown_fields(event, consumed)
    if unknown:
        out["_unknown"] = unknown
    return out


def _map_fx(event: Mapping[str, Any], scale: float, track: str) -> Optional[Dict[str, Any]]:
    event_id = event.get("id", event.get("event_id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"event_id": event_id}
    kind = event.get("type", event.get("kind"))
    if kind is None and track in ("fx", "card") and ("png" in event or "window" in event):
        kind = "card"
    if kind is not None:
        out["kind"] = kind
    for key in ("t", "t0", "offset_s", "dur"):
        if key in event:
            value = _time_value(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target", "card", "text", "name"):
        if key in event:
            out[key] = event[key]
    consumed = {"id", "event_id", "type", "kind", "t", "t0", "offset_s", "dur", "at", "target", "card", "text", "name"}
    unknown = _unknown_fields(event, consumed)
    if unknown:
        out["_unknown"] = unknown
    return out


def _map_sub(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("id", event.get("event_id", event.get("sub_id")))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"event_id": event_id}
    start = event.get("t0", event.get("start", event.get("start_s", event.get("t"))))
    start_s = _time_value(start, scale)
    if start_s is not None:
        out["t0"] = start_s
    if "dur" in event:
        value = _time_value(event.get("dur"), scale)
        if value is not None:
            out["dur"] = value
    elif start_s is not None and _is_num(event.get("end")):
        out["dur"] = _r(float(event["end"]) * scale - start_s)
    text = event.get("text", event.get("content"))
    if text is not None:
        out["text"] = text
    for key in ("speaker", "at", "target"):
        if key in event:
            out[key] = event[key]
    if "words" in event:
        out["words"] = _convert_words(event["words"], scale)
    consumed = {"id", "event_id", "sub_id", "t", "t0", "start", "start_s", "end", "dur", "text", "content", "speaker", "at", "target", "words"}
    unknown = _unknown_fields(event, consumed)
    if unknown:
        out["_unknown"] = unknown
    return out


def _ten_to_six(bundle: Mapping[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """十轨 → 6 文件。只做映射，不写盘。"""
    raw = bundle.get("raw") or {}
    scale = float(bundle.get("time_scale") or 1.0)
    warnings: List[Dict[str, str]] = []
    docs: Dict[str, Any] = {}

    v01_raw = raw.get("v01")
    if isinstance(v01_raw, dict):
        units: List[Dict[str, Any]] = []
        unmapped: List[Any] = []
        for index, unit in enumerate(_v01_units(v01_raw)):
            if not isinstance(unit, dict):
                unmapped.append(unit)
                warnings.append(_warn("UNMAPPED_UNIT", f"units[{index}]", "V01 剪段不是对象，原样保留在 _unmapped"))
                continue
            mapped = _map_v01_unit(unit, scale)
            if mapped is None:
                unmapped.append(copy.deepcopy(unit))
                warnings.append(
                    _warn(
                        "UNMAPPED_UNIT",
                        str(unit.get("id") or unit.get("unit_id") or f"units[{index}]"),
                        "缺 id/src_t0/src_dur/dur/t0，无法派生 6 文件剪段；原样保留在 _unmapped，不猜",
                    )
                )
                continue
            units.append(mapped)
        doc = {key: copy.deepcopy(value) for key, value in v01_raw.items() if key not in ("units", "events")}
        doc["units"] = units
        if unmapped:
            doc["_unmapped"] = unmapped
        docs[V01] = doc
    else:
        docs[V01] = {"units": []}

    b4_raw = raw.get("b4") if isinstance(raw.get("b4"), dict) else {}
    b4: Dict[str, Any] = {key: copy.deepcopy(value) for key, value in b4_raw.items() if key not in B4_ARRAYS}
    b4_unmapped: Dict[str, List[Any]] = {}
    for track in B4_ARRAYS:
        source_items = raw.get(track)
        if not isinstance(source_items, list):
            source_items = b4_raw.get(track) if isinstance(b4_raw.get(track), list) else []
        mapped_items: List[Any] = []
        for index, event in enumerate(source_items):
            if not isinstance(event, dict):
                b4_unmapped.setdefault(track, []).append(copy.deepcopy(event))
                warnings.append(_warn("UNMAPPED_EVENT", f"{track}[{index}]", "事件不是对象，原样保留在 _unmapped"))
                continue
            if track == "kfn":
                mapped = _map_kfn(event, scale)
                reason = "关键帧缺 kind/type/preset，属性也无法明确映射到 push_in/shake/hold"
            elif track == "trn":
                mapped = _map_trn(event, scale)
                reason = f"转场 type={event.get('type')!r} 不在 cut/dissolve/fade 映射表内"
            elif track == "fx":
                mapped = _map_fx(event, scale, track)
                reason = "FX 事件缺 id/event_id"
            else:
                mapped = _map_fx(event, scale, track)
                reason = "FLT 事件缺 id/event_id"
            if mapped is None:
                b4_unmapped.setdefault(track, []).append(copy.deepcopy(event))
                warnings.append(
                    _warn("UNMAPPED_EVENT", str(event.get("id") or event.get("event_id") or f"{track}[{index}]"), reason)
                )
                continue
            mapped_items.append(mapped)
        b4[track] = mapped_items
    if b4_unmapped:
        b4["_unmapped"] = b4_unmapped
    docs[B4] = b4

    for track, rel in (("a01", A01), ("a02", A02), ("a03", A03), ("a04", A04)):
        doc_raw = raw.get(track)
        if not isinstance(doc_raw, dict):
            continue
        source_events = doc_raw.get("events") if isinstance(doc_raw.get("events"), list) else []
        mapped_events: List[Any] = []
        unmapped: List[Any] = []
        for index, event in enumerate(source_events):
            if not isinstance(event, dict):
                unmapped.append(copy.deepcopy(event))
                warnings.append(_warn("UNMAPPED_EVENT", f"{track}[{index}]", "事件不是对象，原样保留在 _unmapped"))
                continue
            mapped = _map_generic_event(event, track.upper(), scale)
            if mapped is None:
                unmapped.append(copy.deepcopy(event))
                warnings.append(
                    _warn("UNMAPPED_EVENT", str(event.get("id") or event.get("event_id") or f"{track}[{index}]"), "缺 id/event_id，无法派生")
                )
                continue
            mapped_events.append(mapped)
        doc = {key: copy.deepcopy(value) for key, value in doc_raw.items() if key != "events"}
        doc["events"] = mapped_events
        if unmapped:
            doc["_unmapped"] = unmapped
        docs[rel] = doc

    sub_raw = raw.get("sub")
    if isinstance(sub_raw, dict):
        source_events = sub_raw.get("events") if isinstance(sub_raw.get("events"), list) else []
        mapped_events = []
        unmapped = []
        for index, event in enumerate(source_events):
            if not isinstance(event, dict):
                unmapped.append(copy.deepcopy(event))
                warnings.append(_warn("UNMAPPED_EVENT", f"sub[{index}]", "字幕不是对象，原样保留在 _unmapped"))
                continue
            mapped = _map_sub(event, scale)
            if mapped is None:
                unmapped.append(copy.deepcopy(event))
                warnings.append(_warn("UNMAPPED_EVENT", str(event.get("id") or f"sub[{index}]"), "字幕缺 id/sub_id，无法派生"))
                continue
            mapped_events.append(mapped)
        doc = {key: copy.deepcopy(value) for key, value in sub_raw.items() if key != "events"}
        doc["events"] = mapped_events
        if unmapped:
            doc["_unmapped"] = unmapped
        docs[SUB] = doc

    return docs, warnings


def _coerce_bundle(source: Any) -> Dict[str, Any]:
    """接受目录、``read_source`` 结果、6 文件 docs、或 ``to_ten_tracks`` 的 tracks。"""
    if isinstance(source, (str, os.PathLike)):
        return read_source(Path(source))
    if not isinstance(source, dict):
        raise ContractError(ERROR_BAD_SOURCE, "源必须是项目目录或文档字典")

    if "raw" in source and "files" in source and "mode" in source:
        return source  # read_source 结果

    project: Dict[str, Any] = {}
    if isinstance(source.get("project"), dict):
        project = source["project"]
    docs = source
    if isinstance(source.get("docs"), dict):
        docs = source["docs"]
    elif isinstance(source.get("tracks"), dict):
        docs = source["tracks"]

    def pick(*names: str) -> Any:
        for name in names:
            if name in docs:
                return docs[name]
        return None

    raw: Dict[str, Any] = {}
    raw["v01"] = pick(V01, "V01", "v01")
    b4 = pick(B4, "B4", "b4")
    raw["b4"] = copy.deepcopy(b4) if isinstance(b4, dict) else {}
    for track in ("KFN", "TRN", "FX", "FLT"):
        value = pick(track, track.lower())
        raw[track.lower()] = _doc_array(value, track.lower()) if value is not None else None
    for track, rel in (("A01", A01), ("A02", A02), ("A03", A03), ("A04", A04)):
        raw[track.lower()] = pick(rel, track, track.lower())
    raw["sub"] = pick(SUB, "SUB", "sub")
    fps = _fps_of(project)
    time_unit = project.get("time_unit") or source.get("time_unit") or "s"
    scale, _ = _unit_scale(time_unit, fps)
    missing = [] if isinstance(raw.get("v01"), dict) else [V01]
    return {
        "base": Path(source.get("base")) if source.get("base") else Path("."),
        "project": project,
        "fps": fps,
        "time_unit": str(time_unit),
        "time_scale": scale,
        "raw": raw,
        "files": {},
        "warnings": [],
        "missing": missing,
        "mode": _detect_mode(raw),
    }


def to_six_files(source: Any, *, strict: bool = True) -> Dict[str, Any]:
    """十轨 → 6 文件（只读派生）。

    ``source`` 可以是项目目录、``read_source`` 结果或文档字典。空 V01 / 无可映射剪段时
    ``strict=True`` 抛 :class:`ContractError`（``RECUT-3005``），不返回空轴。
    """
    bundle = _coerce_bundle(source)
    warnings = list(bundle.get("warnings") or [])
    missing = list(bundle.get("missing") or [])
    mode = bundle.get("mode") or "empty"

    v01 = (bundle.get("raw") or {}).get("v01")
    units = _v01_units(v01)
    if mode == "empty" or not units:
        error = ContractError(
            ERROR_EMPTY_AXIS,
            "V01 剪段为空或缺失，适配层拒绝静默空轴",
            warnings=warnings,
            missing=missing,
            mode=mode,
        )
        if strict:
            raise error
        payload = error.payload()
        payload.update({"contract": CONTRACT, "docs": {}})
        return payload

    if mode == "six":
        docs = _six_docs(bundle)
    else:
        docs, derive_warnings = _ten_to_six(bundle)
        warnings.extend(derive_warnings)

    if not docs.get(V01) or not docs[V01].get("units"):
        error = ContractError(
            ERROR_EMPTY_AXIS,
            "V01 没有一条可映射剪段，适配层拒绝静默空轴",
            warnings=warnings,
            missing=missing,
            mode=mode,
        )
        if strict:
            raise error
        payload = error.payload()
        payload.update({"contract": CONTRACT, "docs": docs})
        return payload

    return {
        "ok": True,
        "contract": CONTRACT,
        "mode": mode,
        "project": copy.deepcopy(bundle.get("project") or {}),
        "docs": docs,
        "warnings": warnings,
        "missing": missing,
        "time_unit": bundle.get("time_unit") or "s",
        "mapping": FIELD_MAP,
    }


def _project_words(words: Any, scale: float) -> Any:
    if not isinstance(words, list):
        return copy.deepcopy(words)
    out: List[Any] = []
    for word in words:
        if not isinstance(word, dict):
            out.append(copy.deepcopy(word))
            continue
        item = copy.deepcopy(word)
        for key in ("t0", "t1", "start", "end", "start_s", "end_s"):
            if _is_num(item.get(key)):
                item[key] = _r(float(item[key]) / scale) if scale else float(item[key])
        out.append(item)
    return out


def _time_out(value: Any, scale: float) -> Optional[float]:
    number = _num(value)
    if number is None or not scale:
        return None
    return _r(number / scale)


def _merge_unknown(item: MutableMapping[str, Any], source: Mapping[str, Any]) -> None:
    unknown = source.get("_unknown")
    if not isinstance(unknown, dict):
        return
    for key, value in unknown.items():
        if key.startswith("_"):
            continue
        if key not in item:
            item[key] = copy.deepcopy(value)


def _project_v01_unit(unit: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    uid = unit.get("unit_id", unit.get("id"))
    if not isinstance(uid, str) or not uid:
        return None
    src_in = _num(unit.get("src_in_s"))
    src_out = _num(unit.get("src_out_s"))
    t0 = _num(unit.get("t0"))
    dur = _num(unit.get("dur"))
    if src_in is None or src_out is None or t0 is None or dur is None:
        return None
    out: Dict[str, Any] = {
        "id": uid,
        "src_t0": _time_out(src_in, scale),
        "src_dur": _time_out(_r(src_out - src_in), scale),
        "dur": _time_out(dur, scale),
        "t0": _time_out(t0, scale),
    }
    if unit.get("src") is not None:
        out["src"] = unit["src"]
    if unit.get("lens_id") is not None:
        out["lens"] = unit["lens_id"]
    if _is_num(unit.get("speed")):
        out["speed"] = _num(unit["speed"])
    if isinstance(unit.get("crop"), dict):
        out["crop"] = copy.deepcopy(unit["crop"])
    _merge_unknown(out, unit)
    return out


def _project_kfn(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("event_id", event.get("id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"id": event_id, "kind": event.get("kind")}
    if event.get("lens_id") is not None:
        out["lens"] = event["lens_id"]
    for key in ("t", "offset_s", "dur"):
        if key in event:
            value = _time_out(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target"):
        if key in event:
            out[key] = event[key]
    _merge_unknown(out, event)
    if any(key in out for key in ("attr", "attribute", "property", "prop")) and "preset" not in out:
        out["preset"] = event.get("kind")
    return out


def _project_trn(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("event_id", event.get("id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"id": event_id, "type": event.get("kind")}
    for key in ("t", "offset_s", "dur"):
        if key in event:
            value = _time_out(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target"):
        if key in event:
            out[key] = event[key]
    unknown = event.get("_unknown") if isinstance(event.get("_unknown"), dict) else {}
    if event.get("kind") == "cut" and _is_num(unknown.get("_source_dur")):
        out["dur"] = _time_out(float(unknown["_source_dur"]), scale)
    _merge_unknown(out, event)
    return out


def _project_generic_event(event: Mapping[str, Any], track: str, scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("event_id", event.get("id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"id": event_id}
    if track == "A01":
        if "offset_s" in event:
            value = _time_out(event.get("offset_s"), scale)
            if value is not None:
                out["offset"] = value
        for key in ("t", "t0", "dur"):
            if key in event:
                value = _time_out(event.get(key), scale)
                if value is not None:
                    out[key] = value
        for key in ("at", "target", "text", "voice_id", "rate"):
            if key in event:
                out[key] = event[key]
        if event.get("lens_id") is not None:
            out["lens"] = event["lens_id"]
        if "words" in event:
            out["words"] = _project_words(event["words"], scale)
        _merge_unknown(out, event)
    elif track == "A02":
        for key in ("t0", "dur", "fade_in_s", "fade_out_s", "in_s", "out_s"):
            if key in event:
                value = _time_out(event.get(key), scale)
                if value is not None:
                    out[key] = value
        unknown = event.get("_unknown") if isinstance(event.get("_unknown"), dict) else {}
        if "gain" in event:
            # 原版 A02 用 volume；写回时保持原字段名，避免 source 里同时出现 volume/gain。
            out["volume" if "volume" in unknown else "gain"] = event["gain"]
        for key in ("src", "track_key", "continuity", "hard_cut", "at", "target"):
            if key in event:
                out[key] = event[key]
        if event.get("kind") is not None:
            out["type"] = event["kind"]
        _merge_unknown(out, event)
    else:
        for key in ("t", "t0", "offset_s", "dur", "visual_t", "onset_t"):
            if key in event:
                value = _time_out(event.get(key), scale)
                if value is not None:
                    out[key] = value
        for key in ("at", "target", "origin", "src", "class", "gain"):
            if key in event:
                out[key] = event[key]
        unknown = event.get("_unknown") if isinstance(event.get("_unknown"), dict) else {}
        if "sfx" in unknown and "sfx_id" in event:
            out["sfx"] = event["sfx_id"]
        elif "sfx_id" in event:
            out["sfx_id"] = event["sfx_id"]
        if event.get("kind") is not None:
            out["type"] = event["kind"]
        _merge_unknown(out, event)
    return out


def _project_fx(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("event_id", event.get("id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"id": event_id}
    if event.get("kind") is not None:
        out["type"] = event["kind"]
    for key in ("t", "t0", "offset_s", "dur"):
        if key in event:
            value = _time_out(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("at", "target", "card", "text", "name"):
        if key in event:
            out[key] = event[key]
    _merge_unknown(out, event)
    return out


def _project_sub(event: Mapping[str, Any], scale: float) -> Optional[Dict[str, Any]]:
    event_id = event.get("event_id", event.get("id"))
    if not isinstance(event_id, str) or not event_id:
        return None
    out: Dict[str, Any] = {"id": event_id}
    if "t0" in event:
        value = _time_out(event.get("t0"), scale)
        if value is not None:
            out["start"] = value
    for key in ("dur",):
        if key in event:
            value = _time_out(event.get(key), scale)
            if value is not None:
                out[key] = value
    for key in ("text", "speaker", "at", "target"):
        if key in event:
            out[key] = event[key]
    if "words" in event:
        out["words"] = _project_words(event["words"], scale)
    _merge_unknown(out, event)
    return out


def to_ten_tracks(source: Any, *, time_unit: Optional[str] = None, fps: Optional[float] = None,
                  strict: bool = True) -> Dict[str, Any]:
    """6 文件 → 十轨投影（纯计算，不写盘）。

    返回 ``{"ok": True, "tracks": {"V01": {...}, "B4": {...}, ...}, "warnings": [...]}``。
    空 V01 / 无可投影剪段时按 ``RECUT-3005`` 处理。
    """
    if isinstance(source, (str, os.PathLike)):
        bundle = read_source(Path(source))
        docs = to_six_files(bundle)["docs"] if bundle.get("mode") == "ten" else _six_docs(bundle)
        project = bundle.get("project") or {}
        fps_value = float(bundle.get("fps") or 24.0)
        unit = str(time_unit or bundle.get("time_unit") or "s")
    else:
        if not isinstance(source, dict):
            raise ContractError(ERROR_BAD_SOURCE, "源必须是 6 文件文档字典")
        docs = source.get("docs") if isinstance(source.get("docs"), dict) else source
        project = source.get("project") if isinstance(source.get("project"), dict) else {}
        fps_value = float(fps or _fps_of(project))
        unit = str(time_unit or project.get("time_unit") or "s")

    scale, unit_warning = _unit_scale(unit, fps_value)
    warnings: List[Dict[str, str]] = []
    if unit_warning:
        warnings.append(_warn("TIME_UNIT_UNKNOWN", "time_unit", unit_warning))

    v01_doc = docs.get(V01) if isinstance(docs, dict) else None
    if v01_doc is None and isinstance(docs, dict):
        v01_doc = docs.get("V01")
    units = _v01_units(v01_doc)
    if not units:
        error = ContractError(ERROR_EMPTY_AXIS, "V01 剪段为空，无法投影回十轨", warnings=warnings)
        if strict:
            raise error
        payload = error.payload()
        payload.update({"contract": CONTRACT, "tracks": {}})
        return payload

    tracks: Dict[str, Any] = {}

    projected_units: List[Any] = []
    unmapped_units: List[Any] = []
    for index, unit in enumerate(units):
        if not isinstance(unit, dict):
            unmapped_units.append(copy.deepcopy(unit))
            warnings.append(_warn("UNMAPPED_UNIT", f"units[{index}]", "剪段不是对象，原样保留"))
            continue
        projected = _project_v01_unit(unit, scale)
        if projected is None:
            unmapped_units.append(copy.deepcopy(unit))
            warnings.append(_warn("UNMAPPED_UNIT", str(unit.get("unit_id") or f"units[{index}]"), "缺 unit_id/src_in_s/src_out_s/t0/dur，无法投影"))
            continue
        projected_units.append(projected)
    if isinstance(v01_doc, dict):
        v01_out = {key: copy.deepcopy(value) for key, value in v01_doc.items() if key not in ("units", "events", "_unmapped")}
        v01_out["units"] = projected_units
        for item in v01_doc.get("_unmapped") or []:
            v01_out["units"].append(copy.deepcopy(item))
        tracks["V01"] = v01_out

    b4_doc = docs.get(B4) if isinstance(docs, dict) else None
    if b4_doc is None and isinstance(docs, dict):
        b4_doc = docs.get("B4")
    b4_doc = b4_doc if isinstance(b4_doc, dict) else {}
    b4_out: Dict[str, Any] = {key: copy.deepcopy(value) for key, value in b4_doc.items() if key not in B4_ARRAYS + ("_unmapped",)}
    b4_unmapped = b4_doc.get("_unmapped") if isinstance(b4_doc.get("_unmapped"), dict) else {}
    for track in B4_ARRAYS:
        if track not in b4_doc and track not in b4_unmapped:
            continue
        source_items = b4_doc.get(track) if isinstance(b4_doc.get(track), list) else []
        projected_items: List[Any] = []
        for index, event in enumerate(source_items):
            if not isinstance(event, dict):
                warnings.append(_warn("UNMAPPED_EVENT", f"{track}[{index}]", "事件不是对象，原样保留"))
                projected_items.append(copy.deepcopy(event))
                continue
            if track == "kfn":
                projected = _project_kfn(event, scale)
            elif track == "trn":
                projected = _project_trn(event, scale)
            else:
                projected = _project_fx(event, scale)
            if projected is None:
                warnings.append(_warn("UNMAPPED_EVENT", str(event.get("event_id") or f"{track}[{index}]"), "缺 event_id，无法投影"))
                projected_items.append(copy.deepcopy(event))
                continue
            projected_items.append(projected)
        for item in b4_unmapped.get(track) or []:
            projected_items.append(copy.deepcopy(item))
        b4_out[track] = projected_items
    tracks["B4"] = b4_out

    for track, rel in (("A01", A01), ("A02", A02), ("A03", A03), ("A04", A04)):
        doc = docs.get(rel) if isinstance(docs, dict) else None
        if doc is None and isinstance(docs, dict):
            doc = docs.get(track)
        if not isinstance(doc, dict):
            continue
        source_events = doc.get("events") if isinstance(doc.get("events"), list) else []
        projected_events: List[Any] = []
        for index, event in enumerate(source_events):
            if not isinstance(event, dict):
                warnings.append(_warn("UNMAPPED_EVENT", f"{track}[{index}]", "事件不是对象，原样保留"))
                projected_events.append(copy.deepcopy(event))
                continue
            projected = _project_generic_event(event, track, scale)
            if projected is None:
                warnings.append(_warn("UNMAPPED_EVENT", str(event.get("event_id") or f"{track}[{index}]"), "缺 event_id，无法投影"))
                projected_events.append(copy.deepcopy(event))
                continue
            projected_events.append(projected)
        for item in doc.get("_unmapped") or []:
            projected_events.append(copy.deepcopy(item))
        out = {key: copy.deepcopy(value) for key, value in doc.items() if key not in ("events", "_unmapped")}
        out["events"] = projected_events
        tracks[track] = out

    sub_doc = docs.get(SUB) if isinstance(docs, dict) else None
    if sub_doc is None and isinstance(docs, dict):
        sub_doc = docs.get("SUB")
    if isinstance(sub_doc, dict):
        source_events = sub_doc.get("events") if isinstance(sub_doc.get("events"), list) else []
        projected_events = []
        for index, event in enumerate(source_events):
            if not isinstance(event, dict):
                projected_events.append(copy.deepcopy(event))
                continue
            projected = _project_sub(event, scale)
            if projected is None:
                warnings.append(_warn("UNMAPPED_EVENT", str(event.get("event_id") or f"sub[{index}]"), "缺 event_id，无法投影"))
                projected_events.append(copy.deepcopy(event))
                continue
            projected_events.append(projected)
        for item in sub_doc.get("_unmapped") or []:
            projected_events.append(copy.deepcopy(item))
        out = {key: copy.deepcopy(value) for key, value in sub_doc.items() if key not in ("events", "_unmapped")}
        out["events"] = projected_events
        tracks["SUB"] = out

    return {"ok": True, "contract": CONTRACT, "tracks": tracks, "warnings": warnings, "time_unit": unit}


def load_six_docs(base: Path | str) -> Dict[str, Any]:
    """给 ``edit`` 用的 6 文件视图；十轨项目在这里派生，缺失的文档补空壳（不补假事件）。"""
    bundle = read_source(base)
    if bundle.get("mode") != "ten":
        docs = _six_docs(bundle)
    else:
        derived = to_six_files(bundle, strict=False)
        docs = derived.get("docs") or {}
    for rel in (V01, B4, A01, A02, A03, A04):
        docs.setdefault(rel, {"units": []} if rel == V01 else {"events": []})
    # B4 的默认壳需要四个数组，避免 edit 内核把它当坏文档。
    if not any(bundle.get("raw", {}).get(key) for key in B4_ARRAYS) and "B4" not in bundle.get("files", {}):
        docs.setdefault(B4, {key: [] for key in B4_ARRAYS})
    return {rel: docs.get(rel) for rel in (V01, B4, A01, A02, A03, A04)}


def load_view(base: Path | str) -> Dict[str, Any]:
    """时间轴聚合用的视图：docs + 适配层状态，不写盘。"""
    bundle = read_source(base)
    view = {
        "mode": bundle.get("mode"),
        "contract": CONTRACT,
        "project": bundle.get("project") or {},
        "docs": {},
        "warnings": list(bundle.get("warnings") or []),
        "missing": list(bundle.get("missing") or []),
        "time_unit": bundle.get("time_unit"),
        "files": {key: str(path) for key, path in (bundle.get("files") or {}).items()},
    }
    if bundle.get("mode") == "ten":
        derived = to_six_files(bundle, strict=False)
        view["docs"] = derived.get("docs") or {}
        view["warnings"].extend(derived.get("warnings") or [])
        if not derived.get("ok"):
            view["code"] = derived.get("code")
    else:
        view["docs"] = _six_docs(bundle)
    view["has_sub"] = SUB in view["docs"]
    return view


def is_ten_track_project(base: Path | str) -> bool:
    try:
        return read_source(base).get("mode") == "ten"
    except (ContractError, OSError, ValueError):
        return False


def find_sidecar(base: Path | str, kind: str) -> Optional[Path]:
    """真实项目把 state/ledger 放在 ``state/<id>/``、``ids/<id>/``，不是项目根。

    ``kind`` 取 ``"state"`` / ``"ledger"``；只读查找，不创建目录。
    """
    base = Path(base)
    pid = base.name
    if kind == "state":
        names = (
            "state.json",
            "_pipeline_state.json",
            f"state/{pid}/_pipeline_state.json",
            f"../state/{pid}/_pipeline_state.json",
            f"../../state/{pid}/_pipeline_state.json",
        )
    else:
        names = (
            "ledger.json",
            f"ids/{pid}/ledger.json",
            f"../ids/{pid}/ledger.json",
            f"../../ids/{pid}/ledger.json",
        )
    for name in names:
        path = base / name
        if path.is_file():
            return path
    # 目录名与 state/ids 下的集号不一定同名（项目目录常叫 <剧名>，集号是 EP01），
    # 精确名没命中时再按 ``state/*/_pipeline_state.json`` / ``ids/*/ledger.json`` 找，
    # 排序后取第一个，保证结果确定；仍然只读。
    pattern = "state/*/_pipeline_state.json" if kind == "state" else "ids/*/ledger.json"
    for path in sorted(base.glob(pattern)):
        if path.is_file():
            return path
    return None


def _revision_paths(bundle: Mapping[str, Any]) -> List[Path]:
    base = Path(bundle.get("base") or ".")
    paths: Dict[str, Path] = {}
    for track, path in (bundle.get("files") or {}).items():
        paths[str(Path(path).relative_to(base)) if Path(path).is_relative_to(base) else str(path)] = Path(path)
    for track in TRACKS:
        for rel in CANDIDATES[track]:
            path = base / rel
            if path.is_file():
                paths[rel] = path
    project_path = base / "project.json"
    if project_path.is_file():
        paths["project.json"] = project_path
    return [paths[key] for key in sorted(paths)]


def revision_of_source(base: Path | str) -> str:
    """十轨源目录内容摘要（含 project.json；不含 state/ledger/features）。"""
    bundle = read_source(base)
    digest = hashlib.sha256()
    root = Path(bundle.get("base") or base)
    for path in _revision_paths(bundle):
        try:
            rel = str(path.relative_to(root))
        except ValueError:
            rel = str(path)
        digest.update(rel.encode("utf-8"))
        digest.update(b"\n")
        digest.update(path.read_bytes() if path.is_file() else b"")
        digest.update(b"\n")
    return digest.hexdigest()[:16]


def _item_id(item: Mapping[str, Any]) -> Optional[str]:
    for key in ("unit_id", "id", "event_id", "sub_id"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _merge_items(original: Sequence[Any], projected: Sequence[Any], whitelist: Sequence[str]) -> List[Any]:
    """按 id 合并：以原条目为基底，只覆盖白名单字段；新条目只写白名单字段。"""
    originals: Dict[str, Mapping[str, Any]] = {}
    for item in original:
        if isinstance(item, dict):
            item_id = _item_id(item)
            if item_id:
                originals[item_id] = item
    out: List[Any] = []
    for item in projected:
        if not isinstance(item, dict):
            out.append(copy.deepcopy(item))
            continue
        item_id = _item_id(item)
        base = copy.deepcopy(originals.get(item_id)) if item_id and item_id in originals else {}
        for key in whitelist:
            if key in item:
                base[key] = copy.deepcopy(item[key])
        # 没有 id 的条目无法配对，只能原样保留；这类条目来自 _unmapped，
        # 已经是源文件里的原始对象，不应被白名单裁剪掉字段。
        if not item_id:
            out.append(copy.deepcopy(item))
            continue
        out.append(base)
    return out


def _write_if_changed(path: Path, payload: Any, changed: List[str], backups: List[str]) -> bool:
    old = store.read_json(path)
    if old == payload:
        return False
    rel = str(path)
    if path.is_file():
        backup = path.with_name(path.name + ".bak")
        backup.write_bytes(path.read_bytes())
        backups.append(str(backup))
    store.write_json_atomic(path, payload)
    changed.append(rel)
    return True


def write_projection(base: Path | str, docs: Mapping[str, Any], *, expected_revision: Optional[str] = None,
                     op: str = "contract.projection", summary: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """把 6 文件投影写回十轨源目录。

    * 只写白名单字段（``WRITE_WHITELIST``），原条目的未知字段原样保留；
    * ``expected_revision`` 不匹配 → ``E_REVISION``（409）；
    * 改写前写 ``<file>.bak``，落盘走 ``store.write_json_atomic``；
    * ``state.json`` / ``ledger.json`` / ``project.json`` / ``features/*`` 永不写。
    """
    base = Path(base)
    bundle = read_source(base)
    if bundle.get("mode") != "ten":
        raise ContractError(ERROR_BAD_SOURCE, "源目录不是十轨契约，拒绝反向投影", status=400)

    current = revision_of_source(base)
    if expected_revision and expected_revision != current:
        raise ContractError(
            ERROR_REVISION,
            "数据已被别处修改（revision 不匹配），请刷新后重试",
            status=409,
            revision=current,
        )

    projected = to_ten_tracks(
        docs if V01 in docs else {**docs, V01: load_six_docs(base).get(V01) or {"units": []}},
        time_unit=str(bundle.get("time_unit") or "s"),
        fps=float(bundle.get("fps") or 24.0),
    )
    tracks = projected.get("tracks") or {}
    warnings = list(projected.get("warnings") or [])
    changed: List[str] = []
    backups: List[str] = []
    files = bundle.get("files") or {}

    if V01 in docs:
        target = files.get("V01") or (base / V01)
        original_raw = store.read_json(target) or {}
        original = original_raw if isinstance(original_raw, dict) else {}
        new_doc = {key: copy.deepcopy(value) for key, value in original.items() if key not in ("units", "events")}
        # 原版 V01 用 events[]，6 文件用 units[]；按源文件实际形状写，不能新增一个平行数组。
        array_key = "units" if isinstance(original.get("units"), list) else "events"
        original_items = original.get(array_key) if isinstance(original.get(array_key), list) else []
        new_doc[array_key] = _merge_items(original_items, (tracks.get("V01") or {}).get("units") or [], WRITE_WHITELIST["V01"])
        _write_if_changed(target, new_doc, changed, backups)

    if B4 in docs:
        b4_proj = tracks.get("B4") or {}
        b4_path = files.get("B4")
        if b4_path is not None:
            original_raw = store.read_json(b4_path) or {}
            original = original_raw if isinstance(original_raw, dict) else {}
            new_doc = copy.deepcopy(original)
            for key in B4_ARRAYS:
                if key not in b4_proj:
                    continue
                original_items = original.get(key) if isinstance(original.get(key), list) else []
                new_doc[key] = _merge_items(original_items, b4_proj.get(key) or [], WRITE_WHITELIST[key.upper()])
            _write_if_changed(b4_path, new_doc, changed, backups)
        else:
            for key in B4_ARRAYS:
                if key not in b4_proj:
                    continue
                target = files.get(key.upper()) or (base / CANDIDATES[key.upper()][0])
                original_raw = store.read_json(target) or {}
                original = original_raw if isinstance(original_raw, dict) else {}
                new_doc = copy.deepcopy(original)
                # 原版单轨文件用 events[]，6 文件 B4 用 kfn/trn/fx/flt[]；按源文件实际形状写。
                if isinstance(new_doc.get(key), list):
                    array_key = key
                elif isinstance(new_doc.get("events"), list):
                    array_key = "events"
                else:
                    array_key = key
                original_items = new_doc.get(array_key) if isinstance(new_doc.get(array_key), list) else []
                new_doc[array_key] = _merge_items(original_items, b4_proj.get(key) or [], WRITE_WHITELIST[key.upper()])
                _write_if_changed(target, new_doc, changed, backups)

    for track in ("A01", "A02", "A03", "A04"):
        if track not in docs:
            continue
        target = files.get(track) or (base / TRACK_TO_FILE[track])
        original_raw = store.read_json(target) or {}
        original = original_raw if isinstance(original_raw, dict) else {}
        new_doc = copy.deepcopy(original)
        original_events = original.get("events") if isinstance(original.get("events"), list) else []
        events = (tracks.get(track) or {}).get("events") or []
        if target.is_file() or events:
            new_doc["events"] = _merge_items(original_events, events, WRITE_WHITELIST[track])
            _write_if_changed(target, new_doc, changed, backups)

    if SUB in docs:
        target = files.get("SUB") or (base / SUB)
        original_raw = store.read_json(target) or {}
        original = original_raw if isinstance(original_raw, dict) else {}
        new_doc = copy.deepcopy(original)
        original_events = original.get("events") if isinstance(original.get("events"), list) else []
        events = (tracks.get("SUB") or {}).get("events") or []
        if target.is_file() or events:
            new_doc["events"] = _merge_items(original_events, events, WRITE_WHITELIST["SUB"])
            _write_if_changed(target, new_doc, changed, backups)

    def _rel(path: str) -> str:
        try:
            return str(Path(path).relative_to(base))
        except ValueError:
            return path

    return {
        "ok": True,
        "contract": CONTRACT,
        "revision": revision_of_source(base),
        "changed": [_rel(path) for path in changed],
        "backups": backups,
        "warnings": warnings,
        "op": op,
        "summary": dict(summary or {}),
    }


def inspect(source: Any) -> Dict[str, Any]:
    """诊断用摘要：模式、文件、轨道计数、缺失与 warnings，不写盘。"""
    bundle = _coerce_bundle(source)
    derived = to_six_files(bundle, strict=False)
    docs = derived.get("docs") or {}
    counts = {}
    for track, rel in (("v01", V01), ("a01", A01), ("a02", A02), ("a03", A03), ("a04", A04), ("sub", SUB)):
        doc = docs.get(rel)
        if isinstance(doc, dict):
            counts[track] = len(doc.get("units") or doc.get("events") or [])
    b4 = docs.get(B4) or {}
    for key in B4_ARRAYS:
        counts[key] = len(b4.get(key) or [])
    return {
        "ok": bool(derived.get("ok")),
        "code": derived.get("code"),
        "mode": bundle.get("mode"),
        "files": {key: str(path) for key, path in (bundle.get("files") or {}).items()},
        "missing": bundle.get("missing") or [],
        "warnings": (bundle.get("warnings") or []) + (derived.get("warnings") or []),
        "counts": counts,
        "time_unit": bundle.get("time_unit"),
    }


#: 语义别名，方便调用方按方向命名。
TEN_TRACKS = TRACKS
SIX_TRACKS = SIX_FILES
ten_to_six = to_six_files
six_to_ten = to_ten_tracks
revision_of = revision_of_source
write_back = write_projection


def _dump(path: Path, payload: Any) -> None:
    store.write_json_atomic(path, payload)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="十轨 ↔ 6 文件契约适配器（默认只读）")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "derive", "project", "write"):
        cmd = sub.add_parser(name)
        cmd.add_argument("source", help="项目目录")
        cmd.add_argument("--out", help="输出目录/文件（derive/project/write 用）")
        cmd.add_argument("--revision", help="写回时的 base revision")
        cmd.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "inspect":
            result = inspect(Path(args.source))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("ok") else 3

        if args.command == "derive":
            result = to_six_files(Path(args.source))
            if args.out:
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                for rel, doc in result["docs"].items():
                    target = out / rel
                    _dump(target, doc)
                print(json.dumps({"ok": True, "out": str(out), "files": sorted(result["docs"])}, ensure_ascii=False))
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "project":
            docs = _six_docs(_coerce_bundle(Path(args.source)))
            result = to_ten_tracks(docs)
            if args.out:
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                for track, doc in result["tracks"].items():
                    _dump(out / f"{track}.json", doc)
                print(json.dumps({"ok": True, "out": str(out), "tracks": sorted(result["tracks"])}, ensure_ascii=False))
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.command == "write":
            if not args.out:
                parser.error("write 需要 --out 指向 6 文件 docs.json")
            docs = store.read_json(Path(args.out)) or {}
            result = write_projection(Path(args.source), docs, expected_revision=args.revision)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
    except ContractError as exc:
        print(json.dumps(exc.payload(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
