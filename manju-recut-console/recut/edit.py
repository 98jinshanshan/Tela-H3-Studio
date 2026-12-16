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

from . import derive, schema, store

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

#: 事件编辑白名单（docs/EDIT_PROTOCOL.md §2.1）：键之外一律 E_BAD_FIELD。
KFN_KINDS = ("push_in", "shake", "hold")
TRN_KINDS = ("cut", "dissolve", "fade")
KFN_PATCH_FIELDS = ("kind", "t", "at", "target", "offset_s", "dur")
TRN_PATCH_FIELDS = ("kind", "dur")
BGM_PATCH_FIELDS = ("in_s", "out_s", "gain", "fade_in_s", "fade_out_s", "hard_cut")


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


def subframe_of(fps: float) -> float:
    """亚帧判定阈值：时间轴时长或源窗口小于一帧即视为亚帧。"""
    return min_dur(fps)


# --------------------------------------------------------------------------- #
# 读取 / revision
# --------------------------------------------------------------------------- #
def load_docs(base: Path) -> Dict[str, Any]:
    """读 5 个白名单文档；缺失的给空壳（写回时可补齐）。

    十轨真实项目在这里走 ``derive`` 派生，控制台内核仍只看见 6 文件契约。
    """
    if derive.is_ten_track_project(base):
        derived = derive.load_six_docs(base)
        return {rel: derived.get(rel) for rel in EDITABLE}
    docs: Dict[str, Any] = {}
    for rel in EDITABLE:
        data = store.read_json(base / rel)
        if data is None:
            data = {"units": []} if rel == V01 else {"events": []}
        docs[rel] = data
    return docs


def revision_of(base: Path) -> str:
    """5 个文件按路径排序后的内容摘要；不存在按空算。

    十轨项目的 revision 覆盖真实源文件（含 B4 合订本与 project.json 的 time_unit），
    这样写回投影的乐观锁与派生视图是同一份摘要。
    """
    if derive.is_ten_track_project(base):
        return derive.revision_of_source(base)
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


def _speed(unit: Dict[str, Any]) -> float:
    """单位速度；缺省 1x。合成同构 EP01 样本全部 1.03–1.31。"""
    value = unit.get("speed", 1.0)
    if not _is_num(value) or float(value) <= 0:
        raise EditError("E_BAD_DOC", f"{unit.get('unit_id', '?')} 的 speed 必须是正数")
    return float(value)


def _source_span(unit: Dict[str, Any]) -> float:
    return _r(_num(unit.get("src_out_s", 0), "src_out_s") - _num(unit.get("src_in_s", 0), "src_in_s"))


def _is_subframe(unit: Dict[str, Any], fps: float) -> bool:
    threshold = subframe_of(fps)
    return _num(unit.get("dur", 0), "dur") < threshold - 1e-9 or _source_span(unit) < threshold - 1e-9


def _time_arg(unit: Optional[Dict[str, Any]], value: Any, fps: float) -> float:
    """编辑命令里的时间参数。

    普通剪段仍按帧量化；亚帧剪段直接用精确秒，避免把 0.027s 悄悄吸附到 0.033s。
    """
    number = _num(value, "time")
    if unit is not None and _is_subframe(unit, fps):
        return _r(number)
    return quantize(number, fps)


def _mark_review(unit: Dict[str, Any], fps: float) -> bool:
    """亚帧剪段只打标，不改 dur / 源窗口。返回是否新打标。"""
    if not _is_subframe(unit, fps):
        return False
    if unit.get("needs_review") is True:
        return False
    unit["needs_review"] = True
    return True


def _review_warnings(units: Sequence[Dict[str, Any]], fps: float) -> List[Dict[str, str]]:
    """标记所有亚帧剪段，并给出可回传给前端的检查项。"""
    warnings: List[Dict[str, str]] = []
    for unit in units:
        if _mark_review(unit, fps):
            warnings.append(
                {
                    "code": "SUBFRAME_NEEDS_REVIEW",
                    "ref": str(unit.get("unit_id", "")),
                    "detail": (
                        f"{unit.get('unit_id')} 的 dur={unit.get('dur')}s / "
                        f"源窗口={_source_span(unit)}s 小于一帧，已保留精确秒并标 needs_review"
                    ),
                }
            )
    return warnings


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
    """按时间轴设值，源出点按当前 speed 反算：src_out = src_in + dur / speed。"""
    speed = _speed(unit)
    unit["t0"] = _r(t0)
    unit["dur"] = _r(dur)
    unit["src_in_s"] = _r(src_in)
    unit["src_out_s"] = _r(src_in + dur / speed)


# --------------------------------------------------------------------------- #
# 编辑算子（每个都返回 remap / removals）
# --------------------------------------------------------------------------- #
def _trim(units: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float, remap: Dict[str, list]) -> None:
    unit = _find(units, str(cmd.get("unit_id")))
    edge = cmd.get("edge")
    if edge not in ("head", "tail"):
        raise EditError("E_BAD_EDGE", "edge 只能是 head 或 tail")
    to = _time_arg(unit, cmd.get("to"), fps)
    t0 = _num(unit["t0"], "t0")
    dur = _num(unit["dur"], "dur")
    src_in = _num(unit.get("src_in_s", 0), "src_in_s")
    speed = _speed(unit)
    end = _r(t0 + dur)
    # 亚帧剪段允许精确秒；普通剪段仍守一帧下限，避免误拖出细屑。
    md = 1e-6 if _is_subframe(unit, fps) else min_dur(fps)

    if edge == "head":
        # src_in 对应的源时间只能往前退 src_in/speed 秒。
        lo = max(_prev_end(units, unit, fps), _r(t0 - src_in / speed))
        hi = _r(end - md)
        new_t0 = min(max(to, lo), hi)
        delta = _r(new_t0 - t0)
        _set_unit(unit, t0=new_t0, dur=_r(dur - delta), src_in=_r(src_in + delta * speed))
        remap.setdefault(str(unit["unit_id"]), []).append(
            _seg(str(unit["unit_id"]), t0, new_t0, end, new_t0, _r(end - new_t0))
        )
    else:
        hi = _next_start(units, unit, fps)
        src_dur = unit.get("src_dur_s")
        if isinstance(src_dur, (int, float)) and not isinstance(src_dur, bool):
            hi = min(hi, _r(t0 + max(0.0, float(src_dur) - src_in) / speed))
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
    speed = _speed(unit)
    end = _r(t0 + dur)
    md = min_dur(fps) if strict else 1e-6
    if at <= t0 + md - 1e-9 or at >= end - md + 1e-9:
        raise EditError("E_SPLIT_TOO_CLOSE", "切点离剪段边缘不足一帧")

    right_id = next_unit_id(units)
    right = copy.deepcopy(unit)
    right["unit_id"] = right_id
    _set_unit(right, t0=at, dur=_r(end - at), src_in=_r(src_in + (at - t0) * speed))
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
    _split_unit(units, unit, _time_arg(unit, cmd.get("at"), fps), fps, remap, strict=not _is_subframe(unit, fps))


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
        speed = _speed(other)
        if head and tail:
            right_id = next_unit_id(units)
            right = copy.deepcopy(other)
            right["unit_id"] = right_id
            _set_unit(right, t0=end, dur=_r(o_end - end),
                      src_in=_r(_num(other.get("src_in_s", 0), "src_in_s") + (end - o_start) * speed))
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
            _set_unit(other, t0=end, dur=_r(o_end - end), src_in=_r(old_src + (end - o_start) * speed))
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
    to = _time_arg(unit, cmd.get("to"), fps)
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
    a_raw = _num(cmd.get("start"), "start")
    b_raw = _num(cmd.get("end"), "end")
    # 如果抽掉的区间完全落在一个亚帧剪段内，保留精确秒；否则仍按帧量化。
    subframe_range = any(
        _is_subframe(unit, fps)
        and a_raw >= _num(unit["t0"], "t0") - 1e-9
        and b_raw <= _end(unit) + 1e-9
        for unit in units
    )
    a = _r(a_raw) if subframe_range else quantize(a_raw, fps)
    b = _r(b_raw) if subframe_range else quantize(b_raw, fps)
    if b - a < (1e-6 if subframe_range else min_dur(fps)) - 1e-9:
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
# 事件编辑（A02 BGM / KFN 关键帧 / TRN 转场）
# --------------------------------------------------------------------------- #
def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _events(docs: Dict[str, Any], rel: str) -> List[Dict[str, Any]]:
    doc = docs.get(rel)
    if doc is None:
        docs[rel] = {"events": []}
        return docs[rel]["events"]
    events = doc.get("events")
    if not isinstance(events, list):
        raise EditError("E_BAD_DOC", f"{rel} 缺 events 数组")
    return events


def _b4_array(docs: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    doc = docs.get(B4)
    if doc is None:
        docs[B4] = {}
        doc = docs[B4]
    array = doc.get(key)
    if array is None:
        doc[key] = []
        array = doc[key]
    if not isinstance(array, list):
        raise EditError("E_BAD_DOC", f"{B4}.{key} 必须是数组")
    return array


def _find_event(events: Sequence[Dict[str, Any]], event_id: Any, label: str = "事件") -> Dict[str, Any]:
    for event in events:
        if isinstance(event, dict) and event.get("event_id") == event_id:
            return event
    raise EditError("E_NO_EVENT", f"{label}不存在：{event_id}", status=404)


def _event_span(event: Dict[str, Any]) -> Tuple[float, float]:
    t0 = _num(event.get("t0"), "t0")
    dur = _num(event.get("dur", 0), "dur")
    return _r(t0), _r(t0 + dur)


def _units_by_id(units: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {str(u["unit_id"]): u for u in units if isinstance(u.get("unit_id"), str)}


def _lens_ids(units: Sequence[Dict[str, Any]]) -> set:
    return {u["lens_id"] for u in units if isinstance(u.get("lens_id"), str)}


def _timeline_end(units: Sequence[Dict[str, Any]]) -> float:
    return max([_end(u) for u in units] or [0.0])


def _bgm_bounds(events: Sequence[Dict[str, Any]], event: Dict[str, Any], fps: float) -> Tuple[float, float]:
    """事件两侧的可用边界：左=上一条 BGM 的尾，右=下一条 BGM 的头（没有就是 0 / +inf）。"""
    start, end = _event_span(event)
    eps = eps_of(fps)
    left = [_event_span(o)[1] for o in events if o is not event and _event_span(o)[1] <= start + eps]
    right = [_event_span(o)[0] for o in events if o is not event and _event_span(o)[0] >= end - eps]
    return (max(left) if left else 0.0), (min(right) if right else math.inf)


def normalize_a02(docs: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A02 v2 入点规整（协议 §3.1）：只补能被现有字段唯一推出的值，不猜素材长度。"""
    filled: List[Dict[str, Any]] = []
    events = (docs.get(A02) or {}).get("events")
    if not isinstance(events, list):
        return filled
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = str(event.get("event_id") or "")
        dur = event.get("dur")
        in_s, out_s = event.get("in_s"), event.get("out_s")
        if not _is_num(in_s) and _is_num(dur):
            event["in_s"] = 0.0
            in_s = 0.0
            filled.append({"event_id": event_id, "field": "in_s", "value": 0.0})
        if not _is_num(out_s) and _is_num(in_s) and _is_num(dur):
            value = _r(float(in_s) + float(dur))
            event["out_s"] = value
            out_s = value
            filled.append({"event_id": event_id, "field": "out_s", "value": value})
        if _is_num(in_s) and _is_num(out_s) and abs((float(out_s) - float(in_s)) - float(dur or 0)) > 0.05:
            value = _r(float(out_s) - float(in_s))
            event["dur"] = value
            filled.append({"event_id": event_id, "field": "dur", "value": value})
    return filled


def _issue_key(issue: Dict[str, Any]) -> Tuple[str, str, str]:
    return (str(issue.get("event_id") or ""), str(issue.get("code") or ""), str(issue.get("field") or ""))


def _a02_errors(events: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    report = schema.validate_a02_events(events)
    return [i for i in report.get("issues", []) if i.get("level") == schema.ERROR]


def _a02_overlap(events: Sequence[Dict[str, Any]], fps: float) -> None:
    spans = sorted((_event_span(e) + (str(e.get("event_id") or "?"),)) for e in events if isinstance(e, dict))
    eps = eps_of(fps)
    for prev, cur in zip(spans, spans[1:]):
        if prev[1] > cur[0] + eps:
            raise EditError(
                "E_OVERLAP",
                f"BGM 段重叠：{prev[2]} 到 {prev[1]}s，{cur[2]} 从 {cur[0]}s 开始",
            )


def a02_gate(before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]], edited_id: str,
             fps: float = DEFAULT_FPS) -> None:
    """A02 v2 硬门禁：被编辑事件自身必须干净，且不允许新引入 error。"""
    _a02_overlap(after, fps)
    baseline = {_issue_key(i) for i in _a02_errors(before)}
    fresh = [i for i in _a02_errors(after) if _issue_key(i) not in baseline or str(i.get("event_id") or "") == edited_id]
    if fresh:
        raise EditError("E_A02_GATE", f"A02 v2 门禁未通过：{fresh[0].get('message', '')}", status=422, issues=fresh)


def _check_bgm_overlap(events: Sequence[Dict[str, Any]], candidate: Dict[str, Any], fps: float) -> None:
    start, end = _event_span(candidate)
    eps = eps_of(fps)
    for other in events:
        if not isinstance(other, dict):
            continue
        if other is candidate or other.get("event_id") == candidate.get("event_id"):
            continue
        o_start, o_end = _event_span(other)
        if end <= o_start + eps or start >= o_end - eps:
            continue
        raise EditError("E_OVERLAP", f"与 {other.get('event_id')} 重叠：{start}-{end}s vs {o_start}-{o_end}s")


def _trim_bgm(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float) -> str:
    event = _find_event(events, cmd.get("event_id"), "BGM 段")
    edge = cmd.get("edge")
    if edge not in ("head", "tail"):
        raise EditError("E_BAD_EDGE", "edge 只能是 head 或 tail")
    to = quantize(cmd.get("to"), fps)
    start, end = _event_span(event)
    in_s = _num(event.get("in_s", 0), "in_s")
    md = min_dur(fps)
    prev_end, next_start = _bgm_bounds(events, event, fps)

    if edge == "head":
        lo = max(prev_end, _r(start - in_s), 0.0)
        hi = _r(end - md)
        new_t0 = min(max(to, lo), hi) if hi >= lo - 1e-9 else lo
        delta = _r(new_t0 - start)
        new_dur = _r(end - new_t0)
        event["t0"] = new_t0
        event["dur"] = new_dur
        event["in_s"] = _r(in_s + delta)
        event["out_s"] = _r(float(event["in_s"]) + new_dur)
    else:
        new_end = max(min(to, next_start), _r(start + md))
        new_dur = _r(new_end - start)
        event["t0"] = start
        event["dur"] = new_dur
        event["in_s"] = _r(in_s)
        event["out_s"] = _r(in_s + new_dur)
    return str(event["event_id"])


def _move_bgm(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float) -> str:
    event = _find_event(events, cmd.get("event_id"), "BGM 段")
    to = quantize(cmd.get("to"), fps)
    if to < -1e-9:
        raise EditError("E_NEGATIVE_TIME", "起点不能为负")
    start, end = _event_span(event)
    dur = _r(end - start)
    prev_end, next_start = _bgm_bounds(events, event, fps)
    hi = math.inf if next_start is math.inf else _r(next_start - dur)
    if hi < prev_end - 1e-9:
        raise EditError("E_NO_ROOM", "前后 BGM 段之间没有容纳这一段的空位")
    event["t0"] = _r(min(max(to, prev_end), hi))
    return str(event["event_id"])


def _update_bgm(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float) -> str:
    event = _find_event(events, cmd.get("event_id"), "BGM 段")
    patch = cmd.get("patch")
    if not isinstance(patch, dict):
        raise EditError("E_BAD_COMMAND", "update_bgm 需要 patch 对象")
    unknown = sorted(set(patch) - set(BGM_PATCH_FIELDS))
    if unknown:
        raise EditError("E_BAD_FIELD", f"A02 不可编辑这些字段：{unknown}")

    candidate = copy.deepcopy(event)
    for key, value in patch.items():
        if key == "hard_cut":
            if not isinstance(value, bool):
                raise EditError("E_BAD_TYPE", "hard_cut 必须是布尔值")
            candidate[key] = value
            continue
        candidate[key] = _num(value, key)

    in_s = _num(candidate.get("in_s"), "in_s")
    out_s = _num(candidate.get("out_s"), "out_s")
    if in_s < -1e-9:
        raise EditError("E_RANGE", "in_s 不能为负")
    if out_s - in_s < min_dur(fps) - 1e-9:
        raise EditError("E_RANGE", "out_s 必须比 in_s 至少大一帧")
    dur = _r(out_s - in_s)
    candidate["dur"] = dur
    gain = candidate.get("gain")
    if gain is not None:
        gain = _num(gain, "gain")
        if not 0.0 <= gain <= 1.0:
            raise EditError("E_RANGE", "gain 需落在 0.0–1.0")
    for key in ("fade_in_s", "fade_out_s"):
        if candidate.get(key) is None:
            continue
        value = _num(candidate[key], key)
        if value < -1e-9 or value > dur + 1e-9:
            raise EditError("E_RANGE", f"{key} 需落在 0–{dur}s")
    _check_bgm_overlap(events, candidate, fps)

    events[events.index(event)] = candidate
    return str(candidate["event_id"])


def _unit_at(units: Sequence[Dict[str, Any]], t: float, fps: float) -> Optional[Dict[str, Any]]:
    """时刻落在哪个剪段里；正好在切点上取右段（与"从这一段开始"的直觉一致）。"""
    eps = eps_of(fps)
    hits = [u for u in units if _num(u["t0"], "t0") - eps <= t <= _end(u) + eps]
    if not hits:
        return None
    return max(hits, key=lambda u: _num(u["t0"], "t0"))


def _move_kfn(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
              units: Sequence[Dict[str, Any]]) -> str:
    event = _find_event(events, cmd.get("event_id"), "关键帧")
    to = quantize(cmd.get("to"), fps)
    if to < -1e-9:
        raise EditError("E_NEGATIVE_TIME", "关键帧时刻不能为负")
    if _is_num(event.get("t")):
        event["t"] = to
        return str(event["event_id"])

    unit = _unit_at(units, to, fps)
    if unit is None:
        raise EditError("E_OUT_OF_RANGE", f"{to}s 处没有任何剪段，关键帧无处落点")
    event["at"] = str(unit["unit_id"])
    if "target" in event:
        event["target"] = str(unit["unit_id"])
    event["offset_s"] = _r(to - _num(unit["t0"], "t0"))
    return str(event["event_id"])


def _validate_kfn(event: Dict[str, Any], units: Sequence[Dict[str, Any]], fps: float) -> None:
    kind = event.get("kind")
    if not isinstance(kind, str) or not kind:
        raise EditError("E_BAD_FIELD", "关键帧缺 kind")
    if kind not in KFN_KINDS:
        raise EditError("E_BAD_ENUM", f"kind 只能是 {list(KFN_KINDS)}，收到 {kind!r}")

    max_end = _timeline_end(units)
    t = event.get("t")
    units_by_id = _units_by_id(units)
    if _is_num(t):
        if float(t) < -1e-9 or float(t) > max_end + 1e-9:
            raise EditError("E_OUT_OF_RANGE", f"t={t}s 超出成片范围 0–{max_end}s")
    else:
        ref = event.get("at") if isinstance(event.get("at"), str) else event.get("target")
        if not isinstance(ref, str) or not ref:
            raise EditError("E_KFN_NO_TIME", "关键帧既没有 t，也没有 at/target 落点")
        if ref in units_by_id:
            offset = _num(event.get("offset_s", 0), "offset_s")
            limit = _num(units_by_id[ref].get("dur", 0), "dur")
            if offset < -1e-9 or offset > limit + eps_of(fps):
                raise EditError("E_OUT_OF_RANGE", f"offset_s={offset}s 超出落点剪段时长 {limit}s")
        elif ref not in _lens_ids(units):
            raise EditError("E_UNKNOWN_REF", f"锚点不存在：{ref}")

    for key in ("at", "target"):
        value = event.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value:
            raise EditError("E_BAD_TYPE", f"{key} 必须是非空字符串")
        if value not in units_by_id and value not in _lens_ids(units):
            raise EditError("E_UNKNOWN_REF", f"{key} 指向的剪段/镜不存在：{value}")

    dur = event.get("dur")
    if dur is not None:
        value = _num(dur, "dur")
        if value < -1e-9 or value > max_end + 1e-9:
            raise EditError("E_OUT_OF_RANGE", f"dur={value}s 超出成片范围")


def next_event_id(events: Sequence[Dict[str, Any]], prefix: str) -> str:
    used = {str(e.get("event_id")) for e in events if isinstance(e, dict)}
    best = 0
    head = prefix + "-"
    for event_id in used:
        if event_id.startswith(head):
            tail = event_id[len(head):]
            if tail.isdigit():
                best = max(best, int(tail))
    candidate = best + 1
    while f"{head}{candidate:03d}" in used:
        candidate += 1
    return f"{head}{candidate:03d}"


def _update_kfn(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
                units: Sequence[Dict[str, Any]]) -> str:
    event = _find_event(events, cmd.get("event_id"), "关键帧")
    patch = cmd.get("patch")
    if not isinstance(patch, dict):
        raise EditError("E_BAD_COMMAND", "update_kfn 需要 patch 对象")
    unknown = sorted(set(patch) - set(KFN_PATCH_FIELDS))
    if unknown:
        raise EditError("E_BAD_FIELD", f"KFN 不可编辑这些字段：{unknown}")

    candidate = copy.deepcopy(event)
    for key, value in patch.items():
        if key in ("kind", "at", "target"):
            if not isinstance(value, str) or not value:
                raise EditError("E_BAD_TYPE", f"{key} 必须是非空字符串")
            candidate[key] = value
        else:
            candidate[key] = _num(value, key)
    _validate_kfn(candidate, units, fps)
    events[events.index(event)] = candidate
    return str(candidate["event_id"])


def _add_kfn(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
             units: Sequence[Dict[str, Any]]) -> str:
    raw = cmd.get("event")
    if not isinstance(raw, dict):
        raise EditError("E_BAD_COMMAND", "add_kfn 需要 event 对象")
    unknown = sorted(set(raw) - set(KFN_PATCH_FIELDS) - {"event_id", "lens_id"})
    if unknown:
        raise EditError("E_BAD_FIELD", f"KFN 不可写这些字段：{unknown}")

    candidate = copy.deepcopy(raw)
    event_id = candidate.get("event_id")
    if event_id is None:
        candidate["event_id"] = next_event_id(events, "KFN")
    elif not isinstance(event_id, str) or not event_id:
        raise EditError("E_BAD_TYPE", "event_id 必须是非空字符串")
    elif any(isinstance(e, dict) and e.get("event_id") == event_id for e in events):
        raise EditError("E_DUPLICATE_ID", f"event_id 已存在：{event_id}")

    _validate_kfn(candidate, units, fps)
    if "lens_id" in candidate and not isinstance(candidate["lens_id"], str):
        raise EditError("E_BAD_TYPE", "lens_id 必须是字符串")
    events.append(candidate)
    return str(candidate["event_id"])


def _delete_kfn(events: List[Dict[str, Any]], cmd: Dict[str, Any]) -> str:
    event = _find_event(events, cmd.get("event_id"), "关键帧")
    events.remove(event)
    return str(event.get("event_id"))


def _update_trn(events: List[Dict[str, Any]], cmd: Dict[str, Any], fps: float,
                units: Sequence[Dict[str, Any]]) -> str:
    event = _find_event(events, cmd.get("event_id"), "转场")
    patch = cmd.get("patch")
    if not isinstance(patch, dict):
        raise EditError("E_BAD_COMMAND", "update_trn 需要 patch 对象")
    unknown = sorted(set(patch) - set(TRN_PATCH_FIELDS))
    if unknown:
        raise EditError("E_BAD_FIELD", f"TRN 不可编辑这些字段：{unknown}")

    candidate = copy.deepcopy(event)
    for key, value in patch.items():
        candidate[key] = value if key == "kind" else _num(value, key)

    kind = candidate.get("kind")
    if kind not in TRN_KINDS:
        raise EditError("E_BAD_ENUM", f"kind 只能是 {list(TRN_KINDS)}，收到 {kind!r}")
    dur = _num(candidate.get("dur", 0.0), "dur")
    md = min_dur(fps)
    if dur < -1e-9:
        raise EditError("E_RANGE", "转场时长不能为负")
    if kind == "cut":
        if abs(dur) > 1e-9:
            raise EditError("E_BAD_VALUE", "cut 的时长必须为 0")
        candidate["dur"] = 0.0
        events[events.index(event)] = candidate
        return str(candidate["event_id"])

    if dur < md - 1e-9:
        raise EditError("E_RANGE", f"非 cut 转场至少一帧（{md}s）")
    ref = candidate.get("at") if isinstance(candidate.get("at"), str) else candidate.get("target")
    units_by_id = _units_by_id(units)
    unit = units_by_id.get(str(ref)) if isinstance(ref, str) else None
    if unit is None:
        raise EditError("E_TRN_NO_NEIGHBOR", f"转场必须锚在剪段上，收到 {ref!r}")
    ordered = sorted(units, key=lambda u: _num(u["t0"], "t0"))
    index = next((i for i, u in enumerate(ordered) if u is unit), -1)
    if index <= 0:
        raise EditError("E_TRN_NO_NEIGHBOR", f"{unit.get('unit_id')} 前面没有剪段，转场无落点")
    prev = ordered[index - 1]
    limit = _r(min(_num(prev.get("dur", 0), "dur"), _num(unit.get("dur", 0), "dur")))
    if dur > limit + 1e-9:
        raise EditError(
            "E_TRN_BOUNDARY",
            f"转场 {dur}s 超出前后剪段边界（{prev.get('unit_id')}.dur / {unit.get('unit_id')}.dur 取小 = {limit}s）",
        )
    events[events.index(event)] = candidate
    return str(candidate["event_id"])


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
        if dur <= 1e-9:
            raise EditError("E_BAD_DOC", f"{uid} 时长必须为正")
        # 亚帧剪段合法：合成同构 EP01 样本有 0.027s / 0.029s，编辑时保留精确秒并标 needs_review。
        if src_in < -1e-9:
            raise EditError("E_BAD_DOC", f"{uid} 源入点为负")
        speed = unit.get("speed", 1.0)
        if not _is_num(speed) or float(speed) <= 0:
            raise EditError("E_BAD_DOC", f"{uid} 的 speed 必须是正数")
        expected_src = dur / float(speed)
        if abs((src_out - src_in) - expected_src) > 0.05:
            raise EditError("E_BAD_DOC", f"{uid} 的 dur/speed 与 src_out-src_in 不一致")
        spans.append((t0, _r(t0 + dur), uid))
    spans.sort()
    for (a_start, a_end, a_id), (b_start, _b_end, b_id) in zip(spans, spans[1:]):
        if a_end > b_start + eps_of(fps):
            raise EditError("E_BAD_DOC", f"{a_id} 与 {b_id} 在时间轴上重叠")


def validate_events(docs: Dict[str, Any]) -> None:
    """事件文档的结构校验：id 唯一 + KFN/TRN 枚举合法（restore 也走这里）。"""
    b4 = docs.get(B4) or {}
    for key in B4_ARRAYS:
        seen: set = set()
        for index, event in enumerate(b4.get(key) or []):
            if not isinstance(event, dict):
                raise EditError("E_BAD_DOC", f"{B4}:{key}[{index}] 不是对象")
            event_id = event.get("event_id")
            if not isinstance(event_id, str) or not event_id:
                raise EditError("E_BAD_DOC", f"{B4}:{key}[{index}] 缺 event_id")
            if event_id in seen:
                raise EditError("E_BAD_DOC", f"{B4}:{key} 的 event_id 重复：{event_id}")
            seen.add(event_id)
            if key == "kfn" and event.get("kind") not in KFN_KINDS:
                raise EditError("E_BAD_DOC", f"{B4}:kfn 的 kind 非法：{event.get('kind')!r}")
            if key == "trn":
                if event.get("kind") not in TRN_KINDS:
                    raise EditError("E_BAD_DOC", f"{B4}:trn 的 kind 非法：{event.get('kind')!r}")
                dur = event.get("dur", 0.0)
                if not _is_num(dur) or float(dur) < -1e-9:
                    raise EditError("E_BAD_DOC", f"{B4}:trn 的 dur 非法：{dur!r}")

    for rel in (A02, A01, A04):
        doc = docs.get(rel) or {}
        seen = set()
        for index, event in enumerate(doc.get("events") or []):
            if not isinstance(event, dict):
                raise EditError("E_BAD_DOC", f"{rel}:events[{index}] 不是对象")
            event_id = event.get("event_id")
            if event_id is None:
                continue
            if not isinstance(event_id, str) or not event_id:
                raise EditError("E_BAD_DOC", f"{rel}:events[{index}] 的 event_id 非法")
            if event_id in seen:
                raise EditError("E_BAD_DOC", f"{rel} 的 event_id 重复：{event_id}")
            seen.add(event_id)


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
    validate_events(docs)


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
        at = _time_arg(unit, command.get("at"), fps)
        right = _split_unit(units, unit, at, fps, remap, strict=not _is_subframe(unit, fps))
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
    elif op in ("trim_bgm", "move_bgm", "update_bgm"):
        events = _events(work, A02)
        summary["backfilled"] = normalize_a02(work)
        before = copy.deepcopy(events)
        if op == "trim_bgm":
            summary["event_id"] = _trim_bgm(events, command, fps)
        elif op == "move_bgm":
            summary["event_id"] = _move_bgm(events, command, fps)
        else:
            summary["event_id"] = _update_bgm(events, command, fps)
        a02_gate(before, events, str(summary["event_id"]), fps)
    elif op == "move_kfn":
        summary["event_id"] = _move_kfn(_b4_array(work, "kfn"), command, fps, units)
    elif op == "update_kfn":
        summary["event_id"] = _update_kfn(_b4_array(work, "kfn"), command, fps, units)
    elif op == "add_kfn":
        summary["event_id"] = _add_kfn(_b4_array(work, "kfn"), command, fps, units)
    elif op == "delete_kfn":
        summary["event_id"] = _delete_kfn(_b4_array(work, "kfn"), command)
    elif op == "update_trn":
        summary["event_id"] = _update_trn(_b4_array(work, "trn"), command, fps, units)
    else:
        raise EditError("E_BAD_OP", f"未知操作：{op!r}")

    units.sort(key=lambda u: (float(u.get("t0", 0)), str(u.get("unit_id", ""))))
    validate_docs(work, fps)
    warnings = reconcile(work, remap, removals, fps) if (remap or removals) else []
    warnings.extend(_review_warnings(units, fps))
    summary["needs_review"] = [str(u.get("unit_id")) for u in units if u.get("needs_review") is True]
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


def _item_key(item: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(item, dict):
        return None
    for key in ("event_id", "unit_id"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return key, value
    return None


def _match_number_types(old: Any, new: Any) -> Any:
    """让新值沿用旧文件的数字书写（11.0 不变成 11，1 也不变成 1.0）。

    这样"改完再撤销"能回到逐字节相同的文件，不会留下无意义的格式 diff。
    只做 int/float 同值互转，不做任何数值改动。

    列表优先按 ``event_id`` / ``unit_id`` 配对再递归：新增/删除事件后列表长度会变，
    按下标配对会整体退化成"直接采用新值"，把浮点写成整数。
    """
    if isinstance(old, bool) or isinstance(new, bool):
        return new
    if isinstance(old, float) and isinstance(new, int):
        return float(new)
    if isinstance(old, int) and isinstance(new, float) and float(new).is_integer():
        return int(new)
    if isinstance(old, dict) and isinstance(new, dict):
        return {key: _match_number_types(old[key], value) if key in old else value for key, value in new.items()}
    if isinstance(old, list) and isinstance(new, list):
        by_key = {_item_key(item): item for item in old if _item_key(item)}
        if by_key:
            return [
                _match_number_types(by_key[_item_key(item)], item) if _item_key(item) in by_key else item
                for item in new
            ]
        if len(old) == len(new):
            return [_match_number_types(item, value) for item, value in zip(old, new)]
    return new


def write_docs(base: Path, docs: Dict[str, Any], *, expected_revision: Optional[str] = None,
               op: str = "edit", summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """按协议 §5 写回：revision 闸门 → .bak → 原子写 → 编辑日志。只写白名单文件。

    十轨项目走 ``derive.write_projection``：只改十轨白名单字段，原条目的 jitter/trimmed
    等字段原样保留；``state.json`` / ``ledger.json`` / ``project.json`` 仍然永不写。
    """
    if derive.is_ten_track_project(base):
        try:
            # 只把这次真正变化的文档交给投影：避免一次 V01 编辑顺手把 B4 的
            # type→kind / 属性→preset 规范化写回源文件。
            baseline = derive.load_six_docs(base)
            changed_docs = {
                rel: doc for rel, doc in docs.items() if isinstance(rel, str) and doc != baseline.get(rel)
            }
            # B4 是四条视觉轨合订本：只把本次变化的数组交给投影，
            # 避免改 KFN 时把 TRN/FX/FLT 的字段顺序或别名顺手写回。
            if isinstance(changed_docs.get(B4), dict) and isinstance(baseline.get(B4), dict):
                changed_docs[B4] = {
                    key: value
                    for key, value in changed_docs[B4].items()
                    if key in derive.B4_ARRAYS and value != baseline[B4].get(key)
                } | {
                    key: value
                    for key, value in changed_docs[B4].items()
                    if key not in derive.B4_ARRAYS and key not in ("_unmapped",)
                }
                if not any(key in derive.B4_ARRAYS for key in changed_docs[B4]):
                    changed_docs.pop(B4, None)
            if not changed_docs:
                return {"revision": revision_of(base), "changed": []}
            written = derive.write_projection(
                base,
                changed_docs,
                expected_revision=expected_revision,
                op=op,
                summary=summary,
            )
        except derive.ContractError as exc:
            raise EditError(exc.code, exc.message, status=exc.status, **exc.extra) from exc
        return {"revision": written["revision"], "changed": written["changed"]}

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
