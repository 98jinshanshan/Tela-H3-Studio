# -*- coding: utf-8 -*-
"""V01 剪辑轨编辑算子 + 写回协议（纯计算，不碰生成链 / 不碰 GPU）。

设计来源：Editroom 的编辑语义（按行号重写，非翻译）——
``Project.split/remove/rippleRemove/resolveOverlaps/trimLimits/fits/pullLeft``
（Editroom/Model/Project.swift:778-796 / 865-910 / 912-965 / 1256-1286）。

本模块只做三件事：

1. 在内存里改 ``timeline/*.json`` 的**可编辑字段**（白名单见 ``EDITABLE``）；
2. 按 ``docs/EDIT_PROTOCOL.md`` 迁移 KFN/TRN/FX/FLT/A01/A02/A04 的锚点与绝对时间；
3. revision 校验 + ``.bak`` + 原子写 + 编辑日志。

硬边界：``state.json`` / ``ledger.json`` / ``features/*`` / ``project.json`` 永不写。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import schema, store

V01 = "timeline/V01_cuts.json"
B4 = "timeline/B4_events.json"
A01 = "timeline/A01_narration.json"
A02 = "timeline/A02_bgm.json"
A04 = "timeline/A04_beat_sfx.json"

#: 只有这 5 个文件参与读写；顺序即 revision 计算顺序。
EDITABLE: Tuple[str, ...] = (V01, B4, A01, A02, A04)

#: 永不写入（即便调用方传进来也直接拒绝）。
FORBIDDEN = ("state.json", "ledger.json", "project.json", "features/bgm_features.json")

B4_ARRAYS = ("kfn", "fx", "trn", "flt")
DEFAULT_FPS = 24.0


class EditError(Exception):
    """可预期的编辑失败：``code`` 给前端，``status`` 给 HTTP。"""

    def __init__(self, code: str, message: str, status: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra

    def payload(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"ok": False, "code": self.code, "error": self.message}
        out.update(self.extra)
        return out


# --------------------------------------------------------------------------- #
# 时间基
# --------------------------------------------------------------------------- #
def fps_of(meta: Dict[str, Any]) -> float:
    try:
        fps = float(meta.get("fps") or DEFAULT_FPS)
    except (TypeError, ValueError):
        return DEFAULT_FPS
    return fps if fps > 0 else DEFAULT_FPS


def quantize(t: float, fps: float) -> float:
    """帧量化：floor(t*fps+0.5)/fps。与前端 ``quantize`` 同一实现（不用银行家舍入）。"""
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        raise EditError("E_BAD_NUMBER", f"时间不是数字：{t!r}")
    value = float(t)
    if not math.isfinite(value):
        raise EditError("E_BAD_NUMBER", f"时间不是有限数：{t!r}")
    f = fps if fps and fps > 0 else DEFAULT_FPS
    return round(math.floor(value * f + 0.5) / f, 6)


def min_dur(fps: float) -> float:
    return 1.0 / (fps if fps > 0 else DEFAULT_FPS)


def eps_of(fps: float) -> float:
    return 0.5 / (fps if fps > 0 else DEFAULT_FPS)


# --------------------------------------------------------------------------- #
# 读取 / revision
# --------------------------------------------------------------------------- #
def load_docs(base: Path) -> Dict[str, Any]:
    """读 5 个白名单文档；缺失的给空壳（写回时可补齐）。"""
    docs: Dict[str, Any] = {}
    for rel in EDITABLE:
        data = store.read_json(base / rel)
        if data is None:
            data = {"units": []} if rel == V01 else {"events": []}
        docs[rel] = data
    return docs


def revision_of(base: Path) -> str:
    """5 个文件按路径排序后的内容摘要；不存在按空算。"""
    digest = hashlib.sha256()
    for rel in EDITABLE:
        digest.update(rel.encode("utf-8"))
        digest.update(b"\n")
        path = base / rel
        digest.update(path.read_bytes() if path.is_file() else b"")
        digest.update(b"\n")
    return digest.hexdigest()[:16]


# --------------------------------------------------------------------------- #
# 单元模型小工具
# --------------------------------------------------------------------------- #
def _r(value: float) -> float:
    return round(float(value), 6)


def _num(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EditError("E_BAD_NUMBER", f"{field} 必须是数字")
    if not math.isfinite(float(value)):
        raise EditError("E_BAD_NUMBER", f"{field} 不是有限数")
    return float(value)


def _units(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    units = doc.get("units")
    if not isinstance(units, list):
        raise EditError("E_BAD_DOC", "V01_cuts.json 缺 units 数组")
    return units


def _find(units: Sequence[Dict[str, Any]], unit_id: str) -> Dict[str, Any]:
    for unit in units:
        if unit.get("unit_id") == unit_id:
            return unit
    raise EditError("E_NO_UNIT", f"剪段不存在：{unit_id}", status=404)


def _end(unit: Dict[str, Any]) -> float:
    return _r(_num(unit.get("t0", 0), "t0") + _num(unit.get("dur", 0), "dur"))


def _prev_end(units: Sequence[Dict[str, Any]], unit: Dict[str, Any], fps: float) -> float:
    t0 = _num(unit["t0"], "t0")
    edges = [_end(o) for o in units if o is not unit and _end(o) <= t0 + eps_of(fps)]
    return max(edges) if edges else 0.0


def _next_start(units: Sequence[Dict[str, Any]], unit: Dict[str, Any], fps: float) -> float:
    end = _end(unit)
    starts = [_num(o["t0"], "t0") for o in units if o is not unit and _num(o["t0"], "t0") >= end - eps_of(fps)]
    return min(starts) if starts else math.inf


def next_unit_id(units: Sequence[Dict[str, Any]]) -> str:
    """沿用现有 id 的编号风格（U001）自增；没有数字后缀就退化成 U<n>。"""
    used = {str(u.get("unit_id", "")) for u in units}
    best_prefix, best_width, best_value = "U", 1, 0
    for uid in used:
        head = uid.rstrip("0123456789")
        tail = uid[len(head):]
        if tail and head:
            best_prefix, best_width = head, max(best_width, len(tail))
            best_value = max(best_value, int(tail))
    candidate = best_value + 1
    while True:
        uid = f"{best_prefix}{str(candidate).zfill(best_width)}"
        if uid not in used:
            return uid
        candidate += 1


def _seg(unit_id: str, origin_t0: float, old_lo: float, old_hi: float, t0: float, dur: float) -> Dict[str, Any]:
    """锚点迁移用的一段：旧时间区间 [old_lo, old_hi] 现在落在 unit_id 的 [t0, t0+dur]。"""
    return {
        "unit_id": unit_id,
        "origin_t0": _r(origin_t0),
        "old_lo": _r(old_lo),
        "old_hi": _r(old_hi),
        "t0": _r(t0),
        "dur": _r(dur),
    }


def _set_unit(unit: Dict[str, Any], *, t0: float, dur: float, src_in: float) -> None:
    unit["t0"] = _r(t0)
    unit["dur"] = _r(dur)
    unit["src_in_s"] = _r(src_in)
    unit["src_out_s"] = _r(src_in + dur)


# --------------------------------------------------------------------------- #
# 编辑算子（每个都返回 remap / removals）
# --------------------------------------------------------------------------- #
def _trim(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float, remap: Dict[str, list]) -> None:
    unit = _find(units, str(cmd.get("unit_id")))
    edge = cmd.get("edge")
    if edge not in ("head", "tail"):
        raise EditError("E_BAD_EDGE", "edge 只能是 head 或 tail")
    to = quantize(cmd.get("to"), fps)
    t0 = _num(unit["t0"], "t0")
    dur = _num(unit["dur"], "dur")
    src_in = _num(unit.get("src_in_s", 0), "src_in_s")
    end = _r(t0 + dur)
    md = min_dur(fps)

    if edge == "head":
        lo = max(_prev_end(units, unit, fps), _r(t0 - src_in))
        hi = _r(end - md)
        new_t0 = min(max(to, lo), hi)
        delta = _r(new_t0 - t0)
        _set_unit(unit, t0=new_t0, dur=_r(dur - delta), src_in=_r(src_in + delta))
        remap.setdefault(str(unit["unit_id"]), []).append(
            _seg(str(unit["unit_id"]), t0, new_t0, end, new_t0, _r(end - new_t0))
        )
    else:
        hi = _next_start(units, unit, fps)
        src_dur = unit.get("src_dur_s")
        if isinstance(src_dur, (int, float)) and not isinstance(src_dur, bool):
            hi = min(hi, _r(t0 + max(0.0, float(src_dur) - src_in)))
        new_end = max(min(to, hi), _r(t0 + md))
        _set_unit(unit, t0=t0, dur=_r(new_end - t0), src_in=src_in)
        remap.setdefault(str(unit["unit_id"]), []).append(
            _seg(str(unit["unit_id"]), t0, t0, new_end, t0, _r(new_end - t0))
        )


def _split_unit(units: List[Dict[str, Any]], unit: Dict[str, Any], at: float, fps: float,
                remap: Dict[str, list], strict: bool = True) -> str:
    """内部切分：左段保 id，右段拿新 id，素材点位连续。返回右段 id。"""
    t0 = _num(unit["t0"], "t0")
    dur = _num(unit["dur"], "dur")
    src_in = _num(unit.get("src_in_s", 0), "src_in_s")
    end = _r(t0 + dur)
    md = min_dur(fps) if strict else 1e-6
    if at <= t0 + md - 1e-9 or at >= end - md + 1e-9:
        raise EditError("E_SPLIT_TOO_CLOSE", "切点离剪段边缘不足一帧")

    right_id = next_unit_id(units)
    right = copy.deepcopy(unit)
    right["unit_id"] = right_id
    _set_unit(right, t0=at, dur=_r(end - at), src_in=_r(src_in + (at - t0)))
    _set_unit(unit, t0=t0, dur=_r(at - t0), src_in=src_in)
    units.append(right)
    remap.setdefault(str(unit["unit_id"]), []).extend(
        [
            _seg(str(unit["unit_id"]), t0, t0, at, t0, _r(at - t0)),
            _seg(right_id, t0, at, end, at, _r(end - at)),
        ]
    )
    return right_id


def _split(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float, remap: Dict[str, list]) -> None:
    unit = _find(units, str(cmd.get("unit_id")))
    _split_unit(units, unit, quantize(cmd.get("at"), fps), fps, remap)


def _overlap(units: List[Dict[str, Any]], keep: Dict[str, Any], fps: float, remap: Dict[str, list]) -> None:
    """覆盖写：保留段压过谁，谁就被裁头/裁尾/一分为二/整段删除（Editroom resolveOverlaps）。"""
    eps = eps_of(fps)
    start = _num(keep["t0"], "t0")
    end = _end(keep)
    result: List[Dict[str, Any]] = []
    for other in units:
        if other is keep:
            result.append(other)
            continue
        o_start, o_end = _num(other["t0"], "t0"), _end(other)
        if o_end <= start + eps or o_start >= end - eps:
            result.append(other)
            continue
        head = o_start < start - eps
        tail = o_end > end + eps
        if head and tail:
            right_id = next_unit_id(units)
            right = copy.deepcopy(other)
            right["unit_id"] = right_id
            _set_unit(right, t0=end, dur=_r(o_end - end), src_in=_r(_num(other.get("src_in_s", 0), "src_in_s") + (end - o_start)))
            _set_unit(other, t0=o_start, dur=_r(start - o_start), src_in=_num(other.get("src_in_s", 0), "src_in_s"))
            result.extend([other, right])
            remap.setdefault(str(other["unit_id"]), []).extend(
                [
                    _seg(str(other["unit_id"]), o_start, o_start, start, o_start, _r(start - o_start)),
                    _seg(right_id, o_start, end, o_end, end, _r(o_end - end)),
                ]
            )
        elif head:
            _set_unit(other, t0=o_start, dur=_r(start - o_start), src_in=_num(other.get("src_in_s", 0), "src_in_s"))
            result.append(other)
            remap.setdefault(str(other["unit_id"]), []).append(
                _seg(str(other["unit_id"]), o_start, o_start, start, o_start, _r(start - o_start))
            )
        elif tail:
            old_src = _num(other.get("src_in_s", 0), "src_in_s")
            _set_unit(other, t0=end, dur=_r(o_end - end), src_in=_r(old_src + (end - o_start)))
            result.append(other)
            remap.setdefault(str(other["unit_id"]), []).append(
                _seg(str(other["unit_id"]), o_start, end, o_end, end, _r(o_end - end))
            )
        else:
            # 整段被覆盖：段没了，锚在它上面的事件后续会被标 anchor_lost
            remap.setdefault(str(other["unit_id"]), [])
    units[:] = result


def _move(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float, remap: Dict[str, list]) -> None:
    unit = _find(units, str(cmd.get("unit_id")))
    to = quantize(cmd.get("to"), fps)
    if to < -1e-9:
        raise EditError("E_NEGATIVE_TIME", "起点不能为负")
    t0 = _num(unit["t0"], "t0")
    dur = _num(unit["dur"], "dur")
    _set_unit(unit, t0=to, dur=dur, src_in=_num(unit.get("src_in_s", 0), "src_in_s"))
    remap.setdefault(str(unit["unit_id"]), []).append(_seg(str(unit["unit_id"]), t0, t0, _r(t0 + dur), to, dur))
    _overlap(units, unit, fps, remap)


def _shift_after(units: Iterable[Dict[str, Any]], pivot: float, delta: float, fps: float,
                 remap: Dict[str, list]) -> None:
    eps = eps_of(fps)
    for unit in units:
        t0 = _num(unit["t0"], "t0")
        if t0 >= pivot - eps:
            dur = _num(unit["dur"], "dur")
            _set_unit(unit, t0=_r(t0 + delta), dur=dur, src_in=_num(unit.get("src_in_s", 0), "src_in_s"))
            remap.setdefault(str(unit["unit_id"]), []).append(
                _seg(str(unit["unit_id"]), t0, t0, _r(t0 + dur), _r(t0 + delta), dur)
            )


def _ripple_delete(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
                   remap: Dict[str, list], removals: List[Tuple[float, float]]) -> None:
    unit = _find(units, str(cmd.get("unit_id")))
    start, end = _num(unit["t0"], "t0"), _end(unit)
    gap = _r(end - start)
    if len(units) <= 1:
        raise EditError("E_EMPTY_TIMELINE", "删掉这一段后 V01 就空了")
    units.remove(unit)
    remap.setdefault(str(unit["unit_id"]), [])
    removals.append((start, end))
    _shift_after(units, end, -gap, fps, remap)


def _remove_range(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
                  remap: Dict[str, list], removals: List[Tuple[float, float]]) -> None:
    a = quantize(cmd.get("start"), fps)
    b = quantize(cmd.get("end"), fps)
    if b - a < min_dur(fps) - 1e-9:
        raise EditError("E_BAD_RANGE", "要抽掉的时间区间太短")
    # 先切 a，再切 b：切完 a 之后右半段才可能跨过 b，所以两轮都基于当前列表。
    for unit in list(units):
        t0, end = _num(unit["t0"], "t0"), _end(unit)
        if t0 < a - 1e-9 and end > a + 1e-9:
            _split_unit(units, unit, a, fps, remap, strict=False)
    for unit in list(units):
        t0, end = _num(unit["t0"], "t0"), _end(unit)
        if t0 < b - 1e-9 and end > b + 1e-9:
            _split_unit(units, unit, b, fps, remap, strict=False)
    gap = _r(b - a)
    survivors: List[Dict[str, Any]] = []
    for unit in units:
        t0, end = _num(unit["t0"], "t0"), _end(unit)
        if t0 >= a - 1e-9 and end <= b + 1e-9:
            remap.setdefault(str(unit["unit_id"]), [])
            continue
        survivors.append(unit)
    if not survivors:
        raise EditError("E_EMPTY_TIMELINE", "抽掉这段后 V01 就空了")
    units[:] = survivors
    removals.append((a, b))
    _shift_after(units, b, -gap, fps, remap)


# --------------------------------------------------------------------------- #
# 锚点迁移
# --------------------------------------------------------------------------- #
def map_time(t: float, removals: Sequence[Tuple[float, float]]) -> Optional[float]:
    """绝对时间经删区间映射；落在被删区间返回 None。"""
    shift = 0.0
    for a, b in sorted(removals):
        if t >= b - 1e-9:
            shift -= b - a
        elif t > a + 1e-9:
            return None
    return _r(t + shift)


def _nearest_seg(segs: Sequence[Dict[str, Any]], old_t: float) -> Dict[str, Any]:
    def distance(seg: Dict[str, Any]) -> float:
        if old_t < seg["old_lo"]:
            return seg["old_lo"] - old_t
        if old_t > seg["old_hi"]:
            return old_t - seg["old_hi"]
        return 0.0

    return min(segs, key=distance)


def _migrate_anchored(event: Dict[str, Any], remap: Dict[str, list], eps: float) -> Optional[Dict[str, str]]:
    ref = event.get("at") if isinstance(event.get("at"), str) else None
    key = "at"
    if ref is None and isinstance(event.get("target"), str):
        ref, key = event["target"], "target"
    if ref is None or ref not in remap:
        return None

    segs = remap[ref]
    origin = segs[0]["origin_t0"] if segs else 0.0
    try:
        offset = float(event.get("offset_s") or 0.0)
    except (TypeError, ValueError):
        offset = 0.0
    old_t = _r(origin + offset)

    if not segs:
        event["needs_review"] = True
        event["anchor_lost"] = True
        event["offset_s"] = 0.0
        return {"code": "ANCHOR_LOST", "ref": str(event.get("event_id") or ref), "detail": f"{ref} 已被删除，事件失去落点"}

    inside = [s for s in segs if s["old_lo"] - eps <= old_t <= s["old_hi"] + eps]
    seg = inside[0] if inside else _nearest_seg(segs, old_t)
    if event.get(key) != seg["unit_id"]:
        event[key] = seg["unit_id"]
    if isinstance(event.get("target"), str) and event["target"] == ref:
        event["target"] = seg["unit_id"]

    # 编辑前就已经越界的锚点（数据里故意让旁白/音效拖到镜头之外）：
    # 只改绑段 id，offset 原样保留 —— 它本来就跟着这段走，不是这次裁掉的。
    original_lo = min(item["old_lo"] for item in segs)
    original_hi = max(item["old_hi"] for item in segs)
    if old_t < original_lo - eps or old_t > original_hi + eps:
        event.pop("anchor_lost", None)
        return None

    new_offset = _r(max(0.0, min(old_t - seg["t0"], seg["dur"])))
    # 没挪动、原本也没写 offset_s 的锚点事件保持原样，避免每次编辑都改写全表。
    if event.get("offset_s") is not None or abs(new_offset - offset) > 1e-9:
        if event.get("offset_s") != new_offset:
            event["offset_s"] = new_offset
    if inside:
        event.pop("anchor_lost", None)
        return None
    event["needs_review"] = True
    return {
        "code": "ANCHOR_CLAMPED",
        "ref": str(event.get("event_id") or ref),
        "detail": f"{ref} 在 t={old_t}s 处被裁掉，事件夹到 {seg['unit_id']} 的边缘并标 needs_review",
    }


def _migrate_absolute(event: Dict[str, Any], removals: Sequence[Tuple[float, float]],
                      fields: Sequence[str]) -> List[Dict[str, str]]:
    warnings: List[Dict[str, str]] = []
    for field in fields:
        value = event.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        mapped = map_time(float(value), removals)
        if mapped is None:
            event["needs_review"] = True
            warnings.append(
                {
                    "code": "TIME_IN_REMOVED_RANGE",
                    "ref": str(event.get("event_id") or field),
                    "detail": f"{field}={value}s 落在被抽掉的区间里，已标 needs_review",
                }
            )
            continue
        event[field] = mapped
    return warnings


def _shrink_a02(event: Dict[str, Any], removals: Sequence[Tuple[float, float]]) -> List[Dict[str, str]]:
    warnings: List[Dict[str, str]] = []
    t0 = event.get("t0")
    dur = event.get("dur")
    if isinstance(t0, bool) or not isinstance(t0, (int, float)):
        return warnings
    if isinstance(dur, bool) or not isinstance(dur, (int, float)):
        dur = 0.0
    end = float(t0) + float(dur)
    removed = 0.0
    inside = False
    for a, b in removals:
        overlap = max(0.0, min(end, b) - max(float(t0), a))
        removed += overlap
        if float(t0) < b - 1e-9 and end > a + 1e-9:
            inside = inside or overlap > 0
    mapped = map_time(float(t0), removals)
    if mapped is None:
        mapped = min(max(float(t0), a) for a, b in removals)
        event["needs_review"] = True
        warnings.append(
            {"code": "A02_IN_REMOVED_RANGE", "ref": str(event.get("event_id")), "detail": "BGM 起点落在被抽掉的区间，已夹到区间起点"}
        )
    new_dur = _r(max(0.0, float(dur) - removed))
    event["t0"] = _r(mapped)
    event["dur"] = new_dur
    if isinstance(event.get("in_s"), (int, float)) and not isinstance(event.get("in_s"), bool):
        event["in_s"] = _r(float(event["in_s"]) + removed)
        if isinstance(event.get("out_s"), (int, float)) and not isinstance(event.get("out_s"), bool):
            event["out_s"] = _r(float(event["in_s"]) + new_dur)
    if new_dur < 0.5:
        event["needs_review"] = True
        warnings.append(
            {"code": "A02_TOO_SHORT", "ref": str(event.get("event_id")), "detail": f"BGM 段被压到 {new_dur}s，需人工重铺"}
        )
    return warnings


def reconcile(docs: Dict[str, Any], remap: Dict[str, list], removals: Sequence[Tuple[float, float]],
              fps: float) -> List[Dict[str, str]]:
    """按协议 §4 迁移所有事件文档。只改锚点/时间字段，不动 kind/text/gain。"""
    warnings: List[Dict[str, str]] = []
    eps = eps_of(fps)

    b4 = docs.get(B4) or {}
    for key in B4_ARRAYS:
        for event in b4.get(key) or []:
            if not isinstance(event, dict):
                continue
            if isinstance(event.get("t"), (int, float)) and not isinstance(event.get("t"), bool):
                warnings.extend(_migrate_absolute(event, removals, ("t",)))
            else:
                found = _migrate_anchored(event, remap, eps)
                if found:
                    warnings.append(found)

    for event in (docs.get(A01) or {}).get("events") or []:
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("t"), (int, float)) and not isinstance(event.get("t"), bool):
            warnings.extend(_migrate_absolute(event, removals, ("t",)))
        else:
            found = _migrate_anchored(event, remap, eps)
            if found:
                warnings.append(found)

    for event in (docs.get(A02) or {}).get("events") or []:
        if isinstance(event, dict):
            warnings.extend(_shrink_a02(event, removals))

    a04 = docs.get(A04) or {}
    grid = a04.get("beat_grid")
    if isinstance(grid, dict):
        warnings.extend(_migrate_absolute(grid, removals, ("first_beat",)))
    for event in a04.get("events") or []:
        if isinstance(event, dict):
            warnings.extend(_migrate_absolute(event, removals, ("visual_t", "onset_t")))
    return warnings


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #
def validate_v01(doc: Dict[str, Any], fps: float) -> None:
    units = _units(doc)
    seen: set = set()
    spans: List[Tuple[float, float, str]] = []
    for index, unit in enumerate(units):
        if not isinstance(unit, dict):
            raise EditError("E_BAD_DOC", f"units[{index}] 不是对象")
        uid = unit.get("unit_id")
        if not isinstance(uid, str) or not uid:
            raise EditError("E_BAD_DOC", f"units[{index}] 缺 unit_id")
        if uid in seen:
            raise EditError("E_BAD_DOC", f"unit_id 重复：{uid}")
        seen.add(uid)
        t0 = _num(unit.get("t0"), f"{uid}.t0")
        dur = _num(unit.get("dur"), f"{uid}.dur")
        src_in = _num(unit.get("src_in_s"), f"{uid}.src_in_s")
        src_out = _num(unit.get("src_out_s"), f"{uid}.src_out_s")
        if t0 < -1e-9:
            raise EditError("E_BAD_DOC", f"{uid} 起点为负")
        if dur < min_dur(fps) - 1e-9:
            raise EditError("E_BAD_DOC", f"{uid} 时长不足一帧")
        if src_in < -1e-9:
            raise EditError("E_BAD_DOC", f"{uid} 源入点为负")
        if abs((src_out - src_in) - dur) > 0.05:
            raise EditError("E_BAD_DOC", f"{uid} 的 dur 与 src_out-src_in 不一致")
        spans.append((t0, _r(t0 + dur), uid))
    spans.sort()
    for (a_start, a_end, a_id), (b_start, _b_end, b_id) in zip(spans, spans[1:]):
        if a_end > b_start + eps_of(fps):
            raise EditError("E_BAD_DOC", f"{a_id} 与 {b_id} 在时间轴上重叠")


def validate_docs(docs: Dict[str, Any], fps: float) -> None:
    unknown = [rel for rel in docs if rel not in EDITABLE]
    if unknown:
        raise EditError("E_FORBIDDEN_FILE", f"不允许写这些文件：{unknown}")
    for rel in FORBIDDEN:
        if rel in docs:
            raise EditError("E_FORBIDDEN_FILE", f"{rel} 是生成链真源，控制台不写")
    validate_v01(docs.get(V01) or {}, fps)
    for rel in (B4, A01, A02, A04):
        doc = docs.get(rel)
        if doc is None:
            continue
        if not isinstance(doc, dict):
            raise EditError("E_BAD_DOC", f"{rel} 必须是 JSON 对象")
        arrays = B4_ARRAYS if rel == B4 else ("events",)
        for key in arrays:
            arr = doc.get(key, [])
            if not isinstance(arr, list) or any(not isinstance(item, dict) for item in arr):
                raise EditError("E_BAD_DOC", f"{rel} 的 {key} 必须是对象数组")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def apply_command(docs: Dict[str, Any], command: Dict[str, Any], fps: float) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, str]]]:
    """在内存里应用一条命令，返回 (新文档, 摘要, 警告)。docs 会被深拷贝。"""
    if not isinstance(command, dict):
        raise EditError("E_BAD_COMMAND", "command 必须是对象")
    op = command.get("op")
    work = copy.deepcopy(docs)
    for rel in EDITABLE:
        work.setdefault(rel, {"units": []} if rel == V01 else {"events": []})

    if op == "restore":
        restored = command.get("documents")
        if not isinstance(restored, dict):
            raise EditError("E_BAD_COMMAND", "restore 需要 documents 对象")
        candidate: Dict[str, Any] = {}
        for rel, doc in restored.items():
            if rel not in EDITABLE:
                raise EditError("E_FORBIDDEN_FILE", f"不允许写这些文件：{rel}")
            candidate[rel] = doc
        for rel in EDITABLE:
            if rel in candidate:
                work[rel] = copy.deepcopy(candidate[rel])
        validate_docs(work, fps)
        return work, {"op": "restore", "changed": sorted(candidate)}, []

    units = _units(work[V01])
    remap: Dict[str, list] = {}
    removals: List[Tuple[float, float]] = []
    summary: Dict[str, Any] = {"op": op}

    if op == "trim":
        _trim(units, command, fps, remap)
        summary["unit_id"] = str(command.get("unit_id"))
    elif op == "split":
        unit = _find(units, str(command.get("unit_id")))
        remap.setdefault(str(unit["unit_id"]), [])
        right = _split_unit(units, unit, quantize(command.get("at"), fps), fps, remap)
        summary["right"] = right
    elif op == "move":
        _move(units, command, fps, remap)
        summary["unit_id"] = str(command.get("unit_id"))
    elif op == "ripple_delete":
        _ripple_delete(units, command, fps, remap, removals)
        summary["removed"] = [list(removals[-1])] if removals else []
    elif op == "remove_range":
        _remove_range(units, command, fps, remap, removals)
        summary["removed"] = [list(removals[-1])] if removals else []
    else:
        raise EditError("E_BAD_OP", f"未知操作：{op!r}")

    units.sort(key=lambda u: (float(u.get("t0", 0)), str(u.get("unit_id", ""))))
    validate_v01(work[V01], fps)
    warnings = reconcile(work, remap, removals, fps)
    summary["units"] = len(units)
    return work, summary, warnings


# --------------------------------------------------------------------------- #
# 写回
# --------------------------------------------------------------------------- #
def _append_log(base: Path, entry: Dict[str, Any]) -> None:
    path = base / "timeline" / ".edit_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")


def _match_number_types(old: Any, new: Any) -> Any:
    """让新值沿用旧文件的数字书写（11.0 不变成 11，1 也不变成 1.0）。

    这样"改完再撤销"能回到逐字节相同的文件，不会留下无意义的格式 diff。
    只做 int/float 同值互转，不做任何数值改动。
    """
    if isinstance(old, bool) or isinstance(new, bool):
        return new
    if isinstance(old, float) and isinstance(new, int):
        return float(new)
    if isinstance(old, int) and isinstance(new, float) and float(new).is_integer():
        return int(new)
    if isinstance(old, dict) and isinstance(new, dict):
        return {key: _match_number_types(old[key], value) if key in old else value for key, value in new.items()}
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [_match_number_types(item, value) for item, value in zip(old, new)]
    return new


def write_docs(base: Path, docs: Dict[str, Any], *, expected_revision: Optional[str] = None,
               op: str = "edit", summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """按协议 §5 写回：revision 闸门 → .bak → 原子写 → 编辑日志。只写白名单文件。"""
    current = revision_of(base)
    if expected_revision and expected_revision != current:
        raise EditError("E_REVISION", "数据已被别处修改（revision 不匹配），请刷新后重试", status=409, revision=current)

    changed: List[str] = []
    for rel in EDITABLE:
        if rel not in docs:
            continue
        path = base / rel
        old = store.read_json(path)
        new = _match_number_types(old, docs[rel]) if old is not None else docs[rel]
        if old == new:
            continue
        if path.is_file():
            backup = path.with_name(path.name + ".bak")
            backup.write_bytes(path.read_bytes())
        store.write_json_atomic(path, new)
        docs[rel] = new
        changed.append(rel)

    revision = revision_of(base)
    if changed:
        _append_log(
            base,
            {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "project": base.name,
                "op": op,
                "base_revision": current,
                "revision": revision,
                "changed": changed,
                "summary": summary or {},
            },
        )
    return {"revision": revision, "changed": changed}


def a02_warnings(docs: Dict[str, Any]) -> List[Dict[str, str]]:
    """A02 写入门校验：只作为警告返回，不阻断（真正的门在 s9_bgm）。"""
    result = schema.validate_a02_events((docs.get(A02) or {}).get("events") or [])
    return [
        {"code": issue.get("code", "A02"), "ref": issue.get("event_id", ""), "detail": issue.get("message", "")}
        for issue in result.get("issues", [])
        if issue.get("level") == schema.ERROR
    ]
