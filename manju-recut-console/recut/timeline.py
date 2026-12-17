# -*- coding: utf-8 -*-
"""时间轴只读聚合（对应会话里的 api_timeline 与屏 6 renderTimeline）。

三条硬约束，均以代码而非文档保证：

1. 只读：本模块只读 JSON，不写任何文件（tests/test_timeline.py 用 mtime 逐文件比对锁定）。
2. 不编造时间：事件无显式 ``t`` 时按 ``t0``/``at``/``target`` 解析到 V01 剪段落点；
   解析不出就诚实留 ``None`` 并产出 warning，绝不猜一个"看起来合理"的值。
3. 镜槽四态判据唯一入口：``slot_state()``。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import derive, store

STATE_ORDER = ("pending", "in_progress", "gated", "selected")
STATE_LABELS = {
    "pending": "待产",
    "in_progress": "在产",
    "gated": "过闸",
    "selected": "选定",
}
STATE_COLORS = {
    "pending": "#4b5563",
    "in_progress": "#d97706",
    "gated": "#2563eb",
    "selected": "#059669",
}

TRACK_LABELS = {
    "slots": "镜槽",
    "v01": "V01 剪段",
    "kfn": "KFN 关键帧",
    "fx": "FX 卡片",
    "trn": "TRN 转场",
    "flt": "FLT 滤镜",
    "narration": "A01 旁白",
    "bgm": "A02 BGM",
    "beat_sfx": "A04 卡点",
    "sub": "SUB 字幕",
}


def _warn(code: str, detail: str, ref: str = "") -> Dict[str, str]:
    return {"code": code, "ref": ref, "detail": detail}


def slot_state(lens_state: Dict[str, Any], ledger_cats: Sequence[str]) -> str:
    """镜槽四态：选定 > 过闸 > 在产 > 待产。"""
    if (lens_state or {}).get("selected_cat") == "VID":
        return "selected"
    if (lens_state or {}).get("first_frame_gen"):
        return "gated"
    if any(cat in ("GEN", "VID") for cat in ledger_cats):
        return "in_progress"
    return "pending"


def _load_bundle(project_id: str, base: Optional[Path] = None) -> Dict[str, Any]:
    """读项目；十轨项目先经 derive 派生为 6 文件视图（只读，不落盘）。

    ``base`` 给定时按该目录加载（已打开的真实项目），否则回落到 ``data/<project_id>``。
    """
    root = Path(base) if base is not None else store.project_dir(project_id)
    view = derive.load_view(root)
    docs = view.get("docs") or {}
    return {
        "base": root,
        "meta": view.get("project") or {},
        "v01": docs.get(derive.V01) or {"units": []},
        "b4": docs.get(derive.B4) or {},
        "a01": docs.get(derive.A01) or {"events": []},
        "a02": docs.get(derive.A02) or {"events": []},
        "a03": docs.get(derive.A03) or {"events": []},
        "a04": docs.get(derive.A04) or {"events": []},
        "sub": docs.get(derive.SUB),
        "state": store.read_json(derive.find_sidecar(root, "state") or (root / "state.json")) or {},
        "ledger": store.read_json(derive.find_sidecar(root, "ledger") or (root / "ledger.json")) or {"events": []},
        "view": view,
        "warnings": list(view.get("warnings") or []),
    }


def _units_by_id(bundle: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {u["unit_id"]: u for u in bundle["v01"].get("units", []) if "unit_id" in u}


def _lens_windows(units: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    """由 V01 剪段推出每个镜的成片窗口：t0 = 首个段起点，dur = 段时长累加。"""
    windows: Dict[str, Dict[str, float]] = {}
    for unit in sorted(units, key=lambda u: float(u.get("t0", 0.0))):
        lens = unit.get("lens_id")
        if not lens:
            continue
        t0 = float(unit.get("t0", 0.0))
        dur = float(unit.get("dur", 0.0))
        win = windows.get(lens)
        if win is None:
            windows[lens] = {"t0": t0, "dur": dur}
        else:
            win["dur"] = round(max(win["t0"] + win["dur"], t0 + dur) - win["t0"], 4)
    return windows


def resolve_time(
    event: Dict[str, Any],
    units_by_id: Dict[str, Dict[str, Any]],
    windows: Dict[str, Dict[str, float]],
) -> Optional[float]:
    """事件时刻解析：显式 t > 成片 t0 > at(段/镜) > target(段/镜)。解析不出返回 None。"""
    if isinstance(event.get("t"), (int, float)):
        return float(event["t"])
    if isinstance(event.get("t0"), (int, float)):
        return float(event["t0"])
    for key in ("at", "target"):
        ref = event.get(key)
        if not isinstance(ref, str):
            continue
        if ref in units_by_id:
            return float(units_by_id[ref].get("t0", 0.0)) + float(event.get("offset_s", 0.0) or 0.0)
        if ref in windows:
            return windows[ref]["t0"] + float(event.get("offset_s", 0.0) or 0.0)
    return None


def _event_track(
    items: Sequence[Dict[str, Any]],
    units_by_id: Dict[str, Dict[str, Any]],
    windows: Dict[str, Dict[str, float]],
    warnings: List[Dict[str, str]],
    default_dur: float = 0.0,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in items:
        t0 = resolve_time(item, units_by_id, windows)
        if t0 is None:
            warnings.append(
                _warn(
                    "UNRESOLVED_TIME",
                    "事件既无 t/t0，也解析不到 V01 落点",
                    str(item.get("event_id") or item.get("kind") or "?"),
                )
            )
        out.append(
            {
                "event_id": item.get("event_id"),
                "label": item.get("kind") or item.get("name") or item.get("event_id"),
                "t0": t0,
                "dur": float(item.get("dur", default_dur) or default_dur),
                "meta": {k: v for k, v in item.items() if k not in ("event_id", "t", "dur")},
            }
        )
    return out


def build_timeline(project_id: str, base: Optional[Path] = None) -> Dict[str, Any]:
    """屏 6 时间轴数据源：单次聚合，零写入。

    ``base`` 用于已打开的真实项目目录；不传则读 ``data/<project_id>/``。
    """
    bundle = _load_bundle(project_id, base)
    units = bundle["v01"].get("units", [])
    units_by_id = _units_by_id(bundle)
    windows = _lens_windows(units)
    warnings: List[Dict[str, str]] = list(bundle.get("warnings") or [])

    if not units:
        # 派生层和聚合层都拒绝"静默空轴"：真实项目字段不匹配时必须留痕。
        warnings.append(_warn("RECUT-3005", "V01 剪段为空或缺失，派生层拒绝静默空轴"))
        warnings.append(_warn("NO_V01_UNITS", "V01 剪段表为空，镜条无从驱动"))

    by_lens: Dict[str, Dict[str, Any]] = (bundle["state"].get("GEN") or {}).get("by_lens") or {}
    ledger_cats: Dict[str, List[str]] = {}
    for ev in bundle["ledger"].get("events", []):
        lens = ev.get("lens_id")
        if lens:
            ledger_cats.setdefault(lens, []).append(str(ev.get("cat", "")))

    universe = set(by_lens) | set(ledger_cats) | set(windows)

    # 镜槽：色带只在 V01 已铺剪段上出现（未入 V01 的镜不上条，但计入计数）
    slots: List[Dict[str, Any]] = []
    for lens, win in windows.items():
        st = slot_state(by_lens.get(lens, {}), ledger_cats.get(lens, []))
        slots.append(
            {
                "lens_id": lens,
                "t0": win["t0"],
                "dur": win["dur"],
                "state": st,
                "state_label": STATE_LABELS[st],
                "candidates": len(ledger_cats.get(lens, [])),
            }
        )
    slots.sort(key=lambda s: s["t0"])

    counts = {st: 0 for st in STATE_ORDER}
    for lens in universe:
        counts[slot_state(by_lens.get(lens, {}), ledger_cats.get(lens, []))] += 1

    v01 = [
        {
            "event_id": u.get("unit_id"),
            "label": u.get("lens_id") or u.get("unit_id"),
            "t0": float(u.get("t0", 0.0)),
            "dur": float(u.get("dur", 0.0)),
            "meta": {"src_in_s": u.get("src_in_s"), "src_out_s": u.get("src_out_s"), "src": u.get("src")},
        }
        for u in units
    ]

    b4 = bundle["b4"]
    tracks: Dict[str, List[Dict[str, Any]]] = {
        "slots": slots,
        "v01": v01,
        "kfn": _event_track(b4.get("kfn", []), units_by_id, windows, warnings),
        "fx": _event_track(b4.get("fx", []), units_by_id, windows, warnings, default_dur=3.0),
        "trn": _event_track(b4.get("trn", []), units_by_id, windows, warnings),
        "flt": _event_track(b4.get("flt", []), units_by_id, windows, warnings),
        "narration": _event_track(bundle["a01"].get("events", []), units_by_id, windows, warnings, default_dur=2.0),
        "bgm": _event_track(bundle["a02"].get("events", []), units_by_id, windows, warnings, default_dur=0.0),
        "beat_sfx": _event_track(bundle["a04"].get("events", []), units_by_id, windows, warnings),
    }
    # SUB 是可选新轨：只有源里存在 SUB_subtitles.json 时才出现在时间轴，避免给旧项目伪造空轨。
    if isinstance(bundle.get("sub"), dict):
        tracks["sub"] = _event_track(bundle["sub"].get("events", []), units_by_id, windows, warnings, default_dur=2.0)

    # BGM 入点缺失是 S8 的施工约束"一切 BGM 事件必带源入点"，这里如实报出
    for ev in bundle["a02"].get("events", []):
        if ev.get("in_s") is None or ev.get("out_s") is None:
            warnings.append(
                _warn("BGM_NO_IN_POINT", "BGM 事件缺 src 入点（v2 schema 必填）", str(ev.get("event_id")))
            )

    duration_s = float(bundle["meta"].get("duration_s") or 0.0)
    if not duration_s:
        duration_s = round(max([u["t0"] + u["dur"] for u in v01] or [0.0]), 3)
        warnings.append(_warn("DURATION_DERIVED", "project.json 未给 duration_s，按 V01 末段推导"))

    counts_out = {
        "slots": counts,
        "slots_total": len(universe),
        "v01": len(v01),
        "kfn": len(tracks["kfn"]),
        "fx": len(tracks["fx"]),
        "trn": len(tracks["trn"]),
        "flt": len(tracks["flt"]),
        "narration": len(tracks["narration"]),
        "bgm": len(tracks["bgm"]),
        "beat_sfx": len(tracks["beat_sfx"]),
    }
    if "sub" in tracks:
        counts_out["sub"] = len(tracks["sub"])
    view = bundle.get("view") or {}

    return {
        "project_id": project_id,
        "title": bundle["meta"].get("title", project_id),
        "episode": bundle["meta"].get("episode"),
        "fps": bundle["meta"].get("fps", 24),
        "duration_s": duration_s,
        "acts": bundle["meta"].get("acts", []),
        "state_labels": STATE_LABELS,
        "state_colors": STATE_COLORS,
        "track_labels": TRACK_LABELS,
        "tracks": tracks,
        "counts": counts_out,
        "warnings": warnings,
        "read_only": True,
        "contract": {
            "version": view.get("contract"),
            "mode": view.get("mode"),
            "missing": view.get("missing") or [],
            "files": view.get("files") or {},
            "has_sub": bool(view.get("has_sub")),
        },
    }
