# -*- coding: utf-8 -*-
"""BGM 入点匹配（幕级选曲 + 结构吸附 + 拍格锚定）。

对应会话第 36 轮后的"入点从人耳找变机器算、人耳裁"：

1. 滑动相关：窗长=幕时长，在候选曲能量弧上按 1 桶步进，得分 = 皮尔逊相关 + 高潮位置项；
2. 结构吸附：in_s 吸附到最近 ``section_bounds``（±2s），否则吸附最近拍点（±0.5s）；
3. 拍格锚定：``first_beat`` = in_s 后第一个拍点，供 A04 卡点轨对齐；
4. 候选协议：top-3 + 1 条"无音乐基线"，各带 15s 预听窗。

本模块只产出建议（proposal），不写任何事件表——写回属 J-b/J-c，需人闸。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

SNAP_SECTION_TOL_S = 2.0
SNAP_BEAT_TOL_S = 0.5
PREVIEW_SECONDS = 15.0
DEFAULT_FADE_IN = 0.8
DEFAULT_FADE_OUT = 1.5
DEFAULT_GAIN = 0.3

# Q-AUD-05 草案：幕角色 → 目标能量弧（0..1）。全片是"冷开场钩→…→收束"的起伏，
# 这里只给 v1 默认值，映射表本身待人裁。
ACT_PROFILES: Dict[str, List[float]] = {
    "cold_open": [0.35, 0.55, 0.85, 0.45],
    "setup": [0.30, 0.40, 0.50, 0.55],
    "conflict": [0.55, 0.70, 0.95, 0.65],
    "turn": [0.60, 0.45, 0.75, 0.55],
    "climax": [0.75, 0.95, 1.00, 0.70],
    "release": [0.50, 0.35, 0.30, 0.25],
    "outro": [0.40, 0.30, 0.25, 0.15],
}


def _pearson(a: Sequence[float], b: Sequence[float]) -> float:
    n = min(len(a), len(b))
    if n < 2:
        return 0.0
    ma = sum(a[:n]) / n
    mb = sum(b[:n]) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((v - ma) ** 2 for v in a[:n]))
    db = math.sqrt(sum((v - mb) ** 2 for v in b[:n]))
    if da == 0 or db == 0:
        return 0.0
    return num / (da * db)


def _resample(curve: Sequence[float], length: int) -> List[float]:
    if length <= 0 or not curve:
        return []
    if len(curve) == length:
        return [float(v) for v in curve]
    if len(curve) == 1:
        return [float(curve[0])] * length
    out: List[float] = []
    step = (len(curve) - 1) / float(length - 1)
    for i in range(length):
        pos = i * step
        lo = int(math.floor(pos))
        hi = min(lo + 1, len(curve) - 1)
        frac = pos - lo
        out.append(curve[lo] * (1 - frac) + curve[hi] * frac)
    return out


def target_curve(act: Dict[str, Any]) -> List[float]:
    """幕级目标能量弧：项目显式给 profile 优先，否则按幕角色取草案表。"""
    explicit = act.get("energy_profile")
    if isinstance(explicit, list) and explicit:
        return [float(v) for v in explicit]
    return list(ACT_PROFILES.get(str(act.get("role", "")), ACT_PROFILES["setup"]))


def _snap_in_point(
    in_s: float,
    section_bounds: Sequence[float],
    beat_times: Sequence[float],
) -> Dict[str, Any]:
    best_section: Optional[float] = None
    for bound in section_bounds:
        if abs(bound - in_s) <= SNAP_SECTION_TOL_S:
            if best_section is None or abs(bound - in_s) < abs(best_section - in_s):
                best_section = bound
    if best_section is not None:
        return {"to_section": round(best_section, 3), "tol_s": SNAP_SECTION_TOL_S, "in_s": round(best_section, 3)}

    best_beat: Optional[float] = None
    for beat in beat_times:
        if abs(beat - in_s) <= SNAP_BEAT_TOL_S:
            if best_beat is None or abs(beat - in_s) < abs(best_beat - in_s):
                best_beat = beat
    if best_beat is not None:
        return {"to_beat": round(best_beat, 3), "tol_s": SNAP_BEAT_TOL_S, "in_s": round(best_beat, 3)}

    return {"to_section": None, "to_beat": None, "tol_s": SNAP_SECTION_TOL_S, "in_s": round(in_s, 3)}


def _first_beat(beat_times: Sequence[float], in_s: float) -> Optional[float]:
    for beat in beat_times:
        if beat >= in_s - 1e-6:
            return round(beat, 3)
    return None


def match_track(
    act: Dict[str, Any],
    track: Dict[str, Any],
    target: Sequence[float],
    *,
    top_n: int = 3,
    min_in_s: float = 0.0,
) -> List[Dict[str, Any]]:
    """单曲 × 单幕：滑窗打分 → 去重取 top-n → 吸附/锚定。"""
    act_dur = float(act.get("dur", 0.0))
    curve = track.get("energy_curve") or []
    bucket_s = float(track.get("bucket_s", 4.0)) or 4.0
    track_dur = float(track.get("duration_s", 0.0))
    if act_dur <= 0 or not curve:
        return []

    window = max(1, int(round(act_dur / bucket_s)))
    if window > len(curve):
        return []
    target_resampled = _resample(target, window)
    target_climax = max(range(len(target_resampled)), key=lambda i: target_resampled[i]) if target_resampled else 0
    climax_tol_buckets = max(1.0, 0.15 * window)

    scored: List[Dict[str, Any]] = []
    for offset in range(0, len(curve) - window + 1):
        window_vals = curve[offset:offset + window]
        corr = _pearson(window_vals, target_resampled)
        peak_idx = max(range(len(window_vals)), key=lambda i: window_vals[i])
        climax_delta_buckets = abs(peak_idx - target_climax)
        climax_term = max(0.0, 1.0 - climax_delta_buckets / climax_tol_buckets)
        scored.append(
            {
                "offset": offset,
                "in_s": round(offset * bucket_s, 3),
                "corr": round(corr, 4),
                "climax_delta_s": round(climax_delta_buckets * bucket_s, 3),
                "score": round(max(0.0, corr) * 0.85 + climax_term * 0.15, 4),
            }
        )

    scored.sort(key=lambda item: item["score"], reverse=True)

    picked: List[Dict[str, Any]] = []
    for cand in scored:
        if len(picked) >= top_n:
            break
        if cand["in_s"] < min_in_s - 1e-6:
            continue
        in_s = float(cand["in_s"])
        if in_s + act_dur > track_dur + 0.01:
            continue
        if any(abs(in_s - p["in_s"]) < act_dur / 2.0 for p in picked):
            continue
        snap = _snap_in_point(in_s, track.get("section_bounds") or [], track.get("beat_times") or [])
        snapped_in = float(snap["in_s"])
        if snapped_in + act_dur > track_dur + 0.01:
            continue
        beat = _first_beat(track.get("beat_times") or [], snapped_in)
        picked.append(
            {
                "kind": "candidate",
                "track_key": track.get("track_key"),
                "src": track.get("src"),
                "act_id": act.get("act_id"),
                "act_t0": float(act.get("t0", 0.0)),
                "act_dur": act_dur,
                "in_s": snapped_in,
                "out_s": round(snapped_in + act_dur, 3),
                "t0": float(act.get("t0", 0.0)),
                "dur": round(act_dur, 3),
                "gain": DEFAULT_GAIN,
                "fade_in_s": DEFAULT_FADE_IN,
                "fade_out_s": DEFAULT_FADE_OUT,
                "score": cand["score"],
                "corr": cand["corr"],
                "climax_delta_s": cand["climax_delta_s"],
                "snap": snap,
                "beat_ref": {
                    "track_key": track.get("track_key"),
                    "first_beat": beat,
                    "tempo_bpm": track.get("tempo_bpm"),
                },
                "preview": {"in_s": snapped_in, "out_s": round(snapped_in + PREVIEW_SECONDS, 3)},
            }
        )
    return picked


def match_act(
    act: Dict[str, Any],
    tracks: Sequence[Dict[str, Any]],
    *,
    top_n: int = 3,
    prev: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """一幕 × 全曲库：跨曲取 top-n，并附"无音乐基线"供人闸对比。"""
    target = target_curve(act)
    proposals: List[Dict[str, Any]] = []
    same_track_min_in = 0.0
    for track in tracks:
        min_in = 0.0
        if prev and prev.get("track_key") == track.get("track_key"):
            # 同曲相邻幕：in_s 从上一段 out_s 顺推，不回退、不重叠
            min_in = float(prev.get("out_s", 0.0))
            same_track_min_in = min_in
        for proposal in match_track(act, track, target, top_n=top_n, min_in_s=min_in):
            proposals.append(proposal)

    proposals.sort(key=lambda p: p["score"], reverse=True)
    kept: List[Dict[str, Any]] = []
    seen_tracks = set()
    # 先保证每首曲各占一席（避免 top-3 全是同一首的三个窗口，人闸就没得比）
    for proposal in proposals:
        if len(kept) >= top_n:
            break
        if proposal["track_key"] in seen_tracks:
            continue
        kept.append(proposal)
        seen_tracks.add(proposal["track_key"])
    for proposal in proposals:
        if len(kept) >= top_n:
            break
        if proposal in kept:
            continue
        if any(
            p["track_key"] == proposal["track_key"] and abs(p["in_s"] - proposal["in_s"]) < proposal["act_dur"] / 2.0
            for p in kept
        ):
            continue
        kept.append(proposal)
    kept.sort(key=lambda p: p["score"], reverse=True)

    baseline = {
        "kind": "silence_baseline",
        "track_key": None,
        "src": None,
        "act_id": act.get("act_id"),
        "act_t0": float(act.get("t0", 0.0)),
        "act_dur": float(act.get("dur", 0.0)),
        "in_s": None,
        "out_s": None,
        "t0": float(act.get("t0", 0.0)),
        "dur": float(act.get("dur", 0.0)),
        "gain": 0.0,
        "score": None,
        "note": "无音乐基线：人闸判「这段到底需不需要 BGM」",
    }

    return {
        "act_id": act.get("act_id"),
        "act_name": act.get("name"),
        "act_role": act.get("role"),
        "t0": float(act.get("t0", 0.0)),
        "dur": float(act.get("dur", 0.0)),
        "target_curve": [round(v, 3) for v in target],
        "proposals": kept,
        "baseline": baseline,
        "same_track_min_in_s": round(same_track_min_in, 3),
    }


def match_project(project: Dict[str, Any], tracks: Sequence[Dict[str, Any]], *, top_n: int = 3) -> Dict[str, Any]:
    """全片幕级选曲：按幕顺序推进，保证同曲延续不回退。"""
    acts = project.get("acts") or []
    results: List[Dict[str, Any]] = []
    prev_choice: Optional[Dict[str, Any]] = None
    for act in acts:
        result = match_act(act, tracks, top_n=top_n, prev=prev_choice)
        results.append(result)
        if result["proposals"]:
            prev_choice = result["proposals"][0]
    return {
        "project_id": project.get("project_id"),
        "granularity": "act",
        "act_count": len(acts),
        "track_count": len(tracks),
        "acts": results,
        "read_only": True,
        "note": "本结果仅为建议；写回 A02 需人闸（L2）+ schema 校验",
    }
