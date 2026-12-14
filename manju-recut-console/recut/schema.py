# -*- coding: utf-8 -*-
"""A02 BGM 事件 v2 schema 校验。

会话里的铁律：``in_s/out_s`` 必填无默认——下游 ``atrim=start=0`` 会静默吞掉入点，
所以防线放在写入门，而不是靠下游记得读。这里把铁律写成可执行断言。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

REQUIRED_FIELDS = ("event_id", "src", "in_s", "out_s", "t0", "dur", "gain")
NUMERIC_FIELDS = ("in_s", "out_s", "t0", "dur", "gain")

ERROR = "error"
WARN = "warn"


def _issue(level: str, code: str, field: str, message: str) -> Dict[str, str]:
    return {"level": level, "code": code, "field": field, "message": message}


def validate_a02_event(event: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    if not isinstance(event, dict):
        return [_issue(ERROR, "E_NOT_OBJECT", "", "事件必须是 JSON 对象")]

    for field in REQUIRED_FIELDS:
        if field not in event or event[field] is None:
            issues.append(_issue(ERROR, "E_MISSING", field, f"必填字段缺失：{field}"))

    for field in NUMERIC_FIELDS:
        value = event.get(field)
        if value is None:
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            issues.append(_issue(ERROR, "E_TYPE", field, f"{field} 必须是数字"))

    in_s, out_s, dur = event.get("in_s"), event.get("out_s"), event.get("dur")
    if isinstance(in_s, (int, float)) and isinstance(out_s, (int, float)):
        if in_s < 0:
            issues.append(_issue(ERROR, "E_RANGE", "in_s", "源入点不能为负"))
        if out_s <= in_s:
            issues.append(_issue(ERROR, "E_RANGE", "out_s", f"out_s({out_s}) 必须大于 in_s({in_s})"))
        if isinstance(dur, (int, float)) and abs((out_s - in_s) - dur) > 0.05:
            issues.append(
                _issue(ERROR, "E_DUR_MISMATCH", "dur", f"dur({dur}) 与 out_s-in_s({round(out_s - in_s, 3)}) 不一致")
            )

    gain = event.get("gain")
    if isinstance(gain, (int, float)) and not 0.0 <= gain <= 1.0:
        issues.append(_issue(ERROR, "E_RANGE", "gain", "gain 需落在 0.0–1.0"))

    fade_out = event.get("fade_out_s", 1.0)
    if isinstance(fade_out, (int, float)) and fade_out < 1.0 and not event.get("hard_cut"):
        issues.append(
            _issue(WARN, "W_FADE_OUT", "fade_out_s", "段尾淡出 <1s 且未声明 hard_cut，幕界外硬切需明写")
        )

    beat_ref = event.get("beat_ref")
    if beat_ref is not None and not (
        isinstance(beat_ref, dict) and isinstance(beat_ref.get("first_beat"), (int, float))
    ):
        issues.append(_issue(WARN, "W_BEAT_REF", "beat_ref", "beat_ref 缺 first_beat，卡点轨无法锚定拍格"))

    continuity = event.get("continuity")
    if continuity not in (None, "inherit", "crossfade", "restart"):
        issues.append(_issue(WARN, "W_CONTINUITY", "continuity", f"未知延续方式：{continuity}"))

    return issues


def validate_a02_events(events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """批量校验。任何 error 级问题 → ok=false（写入应被拒绝）。"""
    issues: List[Dict[str, str]] = []
    count = 0
    for idx, event in enumerate(events):
        count += 1
        for issue in validate_a02_event(event):
            item = dict(issue)
            item["event_id"] = (event or {}).get("event_id") or f"#{idx}"
            issues.append(item)
    errors = [i for i in issues if i["level"] == ERROR]
    return {"ok": not errors, "events": count, "errors": len(errors), "issues": issues}


def check_segments(events: Iterable[Dict[str, Any]], act_bounds: Iterable[float], tol_s: float = 0.5) -> List[Dict[str, str]]:
    """段间延续规则：换曲只允许发生在幕界（或转场点，转场点由调用方并入 act_bounds）。"""
    issues: List[Dict[str, str]] = []
    ordered = sorted((e for e in events if isinstance(e, dict)), key=lambda e: float(e.get("t0", 0.0)))
    bounds = sorted(float(b) for b in act_bounds)
    prev = None
    for event in ordered:
        if prev is not None and prev.get("src") != event.get("src"):
            t0 = float(event.get("t0", 0.0))
            if not any(abs(t0 - b) <= tol_s for b in bounds):
                issues.append(
                    _issue(
                        WARN,
                        "W_SWAP_OFF_BOUNDARY",
                        "src",
                        f"{event.get('event_id')} 换曲于 t0={t0}s，不在幕界/转场点上",
                    )
                )
        if prev is not None:
            prev_out = float(prev.get("t0", 0.0)) + float(prev.get("dur", 0.0))
            gap = float(event.get("t0", 0.0)) - prev_out
            if gap < -0.01:
                issues.append(_issue(ERROR, "E_OVERLAP", "t0", f"{event.get('event_id')} 与上一段重叠 {round(-gap, 3)}s"))
        prev = event
    return issues
