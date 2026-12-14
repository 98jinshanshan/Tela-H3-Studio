# -*- coding: utf-8 -*-
"""卡点音效放置（A04_BEAT 事件表生成）。

会话里"卡点无独立轨"是两条硬伤之一：画面侧事件源齐全（KFN 推镜/震屏、TRN 转场、
FX 卡片），声音侧为零。本模块把画面事件映射成六类卡点，并按"音乐跟画"的方向放置：

* 感知峰值补偿：``onset = visual_t - peak_offset_s``。人耳认定的"发声时刻"是峰值，
  不是文件起点；盖子啪嗒这类短瞬态如果不补偿，听感就会晚一帧。
* 拍位吸附：与 BGM 拍格 ``first_beat + n × 60/BPM`` 比对，|偏差| ≤ 120ms 时**把峰值
  对到拍上**（``onset = 拍点 - peak_offset_s``），而不是把文件起点对到拍上——后者会让
  峰值整体偏后一帧。超出容差则按 off-beat 保留并登记（不硬塞进拍子）。
* 稀疏化：同类最小间隔 + 每秒上限，超限记 ``suppressed`` 而不是静默丢弃。

只产出事件表建议，不写盘、不调用 ffmpeg。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

SNAP_TOL_S = 0.12
REVIEW_TOL_S = 0.25

# 六类卡点 → 视觉事件源（Q-AUD-06 草案，待人裁）
CLASS_RULES = {
    "impact": {"sources": [("kfn", "shake"), ("kfn", "push_in")], "min_gap_s": 0.4, "gain": 0.55},
    "whoosh": {"sources": [("trn", None)], "min_gap_s": 1.0, "gain": 0.35},
    "card": {"sources": [("fx", None)], "min_gap_s": 0.6, "gain": 0.4},
    "stinger": {"sources": [("kfn", "hold")], "min_gap_s": 0.5, "gain": 0.5},
    "ambience": {"sources": [], "min_gap_s": 2.0, "gain": 0.25},
    "silence": {"sources": [], "min_gap_s": 0.0, "gain": 0.0},
}

MAX_EVENTS_PER_SECOND = 3.0


def classify(track: str, kind: Optional[str]) -> Optional[str]:
    """视觉事件 → 卡点类。映射不上的返回 None（不硬凑）。"""
    for klass, rule in CLASS_RULES.items():
        for src_track, src_kind in rule["sources"]:
            if track == src_track and (src_kind is None or src_kind == kind):
                return klass
    return None


def beat_grid_from_segment(segment: Dict[str, Any], beat_times: Sequence[float]) -> Dict[str, Any]:
    """把 BGM 段落 + 曲内拍点换成成片时间轴上的拍格。"""
    in_s = float(segment.get("in_s") or 0.0)
    t0 = float(segment.get("t0") or 0.0)
    beats = [round(t0 + (beat - in_s), 4) for beat in beat_times if beat >= in_s]
    return {
        "track_key": segment.get("track_key") or segment.get("src"),
        "tempo_bpm": segment.get("tempo_bpm"),
        "first_beat": beats[0] if beats else None,
        "beats": beats,
    }


def nearest_beat(beats: Sequence[float], onset: float) -> Optional[Dict[str, Any]]:
    if not beats:
        return None
    best = min(beats, key=lambda b: abs(b - onset))
    delta = onset - best
    return {"t": round(best, 4), "delta_s": round(delta, 4), "delta_ms": round(delta * 1000.0, 1)}


def place(
    visual_events: Sequence[Dict[str, Any]],
    sfx_library: Sequence[Dict[str, Any]],
    *,
    beat_grid: Optional[Dict[str, Any]] = None,
    project_id: str = "",
) -> Dict[str, Any]:
    """生成 A04 事件表。

    ``visual_events``：``[{"track": "kfn"/"trn"/"fx", "kind": ..., "t": 12.3, "event_id": ...}]``
    ``sfx_library``：``[{"sfx_id", "class", "src", "transient_start_s", "peak_offset_s", "duration_s"}]``
    """
    beats = list((beat_grid or {}).get("beats") or [])
    pool: Dict[str, List[Dict[str, Any]]] = {}
    for item in sfx_library:
        pool.setdefault(str(item.get("class")), []).append(item)

    events: List[Dict[str, Any]] = []
    suppressed: List[Dict[str, Any]] = []
    needs_review: List[str] = []
    last_t_by_class: Dict[str, float] = {}
    seq = 0

    ordered = sorted(visual_events, key=lambda e: float(e.get("t") or 0.0))
    for visual in ordered:
        visual_t = visual.get("t")
        if visual_t is None:
            continue
        klass = classify(str(visual.get("track")), visual.get("kind"))
        if klass is None:
            continue
        rule = CLASS_RULES[klass]
        onset = float(visual_t)

        library = pool.get(klass) or []
        peak_comp = 0.0
        sample: Optional[Dict[str, Any]] = None
        if library:
            sample = library[len(events) % len(library)]
            peak_comp = float(sample.get("peak_offset_s") or 0.0)
            onset = round(onset - peak_comp, 4)

        # 稀疏化：同类最小间隔
        prev_t = last_t_by_class.get(klass)
        if prev_t is not None and onset - prev_t < float(rule["min_gap_s"]):
            suppressed.append(
                {
                    "src_event": visual.get("event_id"),
                    "class": klass,
                    "onset_t": onset,
                    "reason": f"{klass} 最小间隔 {rule['min_gap_s']}s 未满足（上一条 {prev_t}）",
                }
            )
            continue

        # 每秒总密度上限
        window_start = onset - 1.0
        crowded = sum(1 for e in events if e["onset_t"] > window_start)
        if crowded >= MAX_EVENTS_PER_SECOND:
            suppressed.append(
                {
                    "src_event": visual.get("event_id"),
                    "class": klass,
                    "onset_t": onset,
                    "reason": f"1s 内已 {crowded} 条，超过上限 {MAX_EVENTS_PER_SECOND}",
                }
            )
            continue

        beat = nearest_beat(beats, float(visual_t))
        route = "free"
        if beat and abs(beat["delta_s"]) <= SNAP_TOL_S:
            # 峰值对拍：文件起点提前 peak_comp，让峰值正好落在拍点上
            onset = round(beat["t"] - peak_comp, 4)
            route = "beat"
        elif beat and abs(beat["delta_s"]) <= REVIEW_TOL_S:
            needs_review.append(
                f"{visual.get('event_id')}: off-beat {beat['delta_ms']}ms（未吸附，需试听决定是否挪拍）"
            )

        seq += 1
        events.append(
            {
                "event_id": f"{project_id + '.' if project_id else ''}A04-{seq:03d}",
                "class": klass,
                "route": route,
                "src_event": visual.get("event_id"),
                "visual_t": round(float(visual_t), 4),
                "onset_t": round(onset, 4),
                "peak_comp_s": round(peak_comp, 4),
                "beat_pos": beat,
                "sfx_id": (sample or {}).get("sfx_id"),
                "src": (sample or {}).get("src"),
                "in_s": (sample or {}).get("transient_start_s"),
                "gain": rule["gain"],
                "needs_review": bool(route == "free" and beat and abs(beat["delta_s"]) > SNAP_TOL_S),
                "note": "" if sample else "音效库无同类素材（走 V2A 或补库）",
            }
        )
        last_t_by_class[klass] = onset

    return {
        "track": "A04",
        "type": "beat_sfx",
        "route": "mixed",
        "beat_grid": {
            "track_key": (beat_grid or {}).get("track_key"),
            "first_beat": (beat_grid or {}).get("first_beat"),
            "tempo_bpm": (beat_grid or {}).get("tempo_bpm"),
            "beat_count": len(beats),
        },
        "events": events,
        "suppressed": suppressed,
        "needs_review": needs_review,
        "read_only": True,
        "note": "六类映射与稀疏阈值均为 Q-AUD-06/07 草案；写回 A04 需人闸 + schema 校验",
    }
