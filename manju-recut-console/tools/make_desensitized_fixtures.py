# -*- coding: utf-8 -*-
"""确定性生成「合成同构 EP01」十轨样本（tests/fixtures/demo_EP01）。

设计目标：
- 只依赖标准库，不读取任何真实项目目录、真实台词、真实磁盘路径；
- 结构与计数同构：V01 187 事件 / 154 镜槽位，A01 136，A02 1，A03 30，A04 14，
  CARD 2，KFN 60（58 可映射 + K002/K004 alpha 未映射），FX 2，TRN 21，FLT 0，
  SUB 136，TXT 0，_master，state B3.shots=154，ledger rows=537；
- 文本统一 DEMO / SPK_01 / [line nnn] / [subtitle nnn]，路径统一 demo/...；
- 时间、speed、属性关键帧保持合法，继续触发 speed-aware、亚帧、KFN 属性映射等断言。

重新生成：

    python3 tools/make_desensitized_fixtures.py
    python3 tools/make_desensitized_fixtures.py --out /tmp/demo_EP01
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "tests" / "fixtures" / "demo_EP01"

FPS = 30.0
TOTAL_DUR = 240.798
UNIT_COUNT = 187
LENS_COUNT = 154
SOURCE = "demo/media/source.mp4"


def _r(value: float) -> float:
    return round(float(value), 3)


def _lens_for(unit_index: int) -> str:
    """187 个剪段覆盖 154 个镜：前 66 段两两同镜，其余一段一镜。"""
    if unit_index in (1, 2):
        return "L0003"
    if unit_index in (3, 4):
        return "L0001"
    if unit_index in (5, 6):
        return "L0002"
    if unit_index <= 66:
        return f"L{(unit_index - 7) // 2 + 4:04d}"
    return f"L{34 + (unit_index - 67):04d}"


def _duration_for(unit_index: int) -> float:
    if unit_index == 1:
        return 0.527
    if unit_index == 45:
        return 0.027
    if unit_index == 111:
        return 0.029
    if unit_index == UNIT_COUNT:
        return 4.145
    return 1.290


def _speed_for(unit_index: int) -> float:
    if unit_index == 63:
        return 1.3116
    if unit_index == 133:
        return 1.0303
    return 1.0425


def build_v01_events() -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    t0 = 0.0
    for index in range(1, UNIT_COUNT + 1):
        dur = _duration_for(index)
        speed = _speed_for(index)
        src_t0 = _r(6.9 + (index - 1) * 3.0)
        src_dur = _r(dur / speed)
        events.append(
            {
                "id": f"V{index:03d}",
                "lens": _lens_for(index),
                "src": SOURCE,
                "src_t0": src_t0,
                "src_dur": src_dur,
                "dur": dur,
                "t0": _r(t0),
                "speed": speed,
                "jitter": speed,
                "trimmed": 0.521 if index == 1 else dur,
            }
        )
        t0 += dur
    return events


def build_a01_events(v01: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for index in range(1, 137):
        anchor = v01[index - 1]
        events.append(
            {
                "id": f"A{index:03d}",
                "src": f"demo/audio/narration/line_{index:03d}.wav",
                "text": f"[line {index:03d}]",
                "dur": 1.742 if index == 1 else _r(0.9 + (index % 7) * 0.13),
                "t0": anchor["t0"],
                "at": anchor["id"],
                "sentence_idx": index - 1,
                "kind": "narration",
                "speaker": "SPK_01",
            }
        )
    return events


def build_sub_events(a01: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "id": f"S{index:03d}",
            "text": f"[subtitle {index:03d}]",
            "t0": event["t0"],
            "dur": event["dur"],
            "kind": "narration",
            "speaker": "SPK_01",
        }
        for index, event in enumerate(a01, start=1)
    ]


def build_a03_events() -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for index in range(1, 31):
        events.append(
            {
                "id": f"F{index:03d}",
                "src": f"demo/audio/sfx/sfx_{index:03d}.wav",
                "type": "sfx_from_source",
                "t0": 43.819 if index == 1 else _r(43.819 + (index - 1) * 6.4),
                "dur": 0.65,
                "origin": "source",
                "sfx_id": f"S{100 + index:04d}",
                "class": "whoosh" if index % 2 else "impact",
                "gain": 0.55,
            }
        )
    return events


def build_a04_events() -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for index in range(1, 15):
        visual_t = _r(8.0 + (index - 1) * 8.5)
        events.append(
            {
                "id": f"K{index:03d}",
                "type": "beat_sfx",
                "sfx": f"S{index + 3:04d}",
                "class": "whoosh" if index % 2 else "impact",
                "visual_t": visual_t,
                "onset_t": _r(visual_t + 0.04),
                "dur": 0.3,
                "gain": 0.6,
                "event_ref": f"V{index:03d}",
                "snapped": True,
                "why": "demo",
            }
        )
    return events


def build_kfn_events() -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = [
        {
            "id": "K001",
            "lens": "L0001",
            "prop": "overlay.x",
            "keys": [{"t": 1.0, "v": 0.0}, {"t": 1.6, "v": 0.12}],
        },
        {
            "id": "K002",
            "lens": "L0002",
            "prop": "alpha",
            "keys": [{"t": 2.0, "v": 0.0}, {"t": 2.5, "v": 1.0}],
        },
        {
            "id": "K003",
            "lens": "L0003",
            "prop": "crop.zoom",
            "keys": [{"t": 3.0, "v": 1.0}, {"t": 4.0, "v": 1.25}],
        },
        {
            "id": "K004",
            "lens": "L0001",
            "prop": "alpha",
            "keys": [{"t": 4.5, "v": 1.0}, {"t": 5.0, "v": 0.0}],
        },
    ]
    for index in range(5, 61):
        start = _r(2.0 + index * 0.5)
        if index % 2 == 0:
            events.append(
                {
                    "id": f"K{index:03d}",
                    "lens": f"L{index:04d}",
                    "prop": "crop.zoom",
                    "keys": [{"t": start, "v": 1.0}, {"t": _r(start + 0.6), "v": 1.2}],
                }
            )
        else:
            events.append(
                {
                    "id": f"K{index:03d}",
                    "lens": f"L{index:04d}",
                    "prop": "screen.shake",
                    "keys": [{"t": start, "v": 0.0}, {"t": _r(start + 0.4), "v": 0.08}],
                }
            )
    return events


def build_trn_events() -> List[Dict[str, Any]]:
    return [
        {
            "id": f"T{index:03d}",
            "type": "hard_cut",
            "dur": 0.033,
            "at": f"V{index:03d}",
            "target": f"V{index + 1:03d}",
        }
        for index in range(1, 22)
    ]


def build_fx_events() -> List[Dict[str, Any]]:
    return [
        {
            "id": "E001",
            "png": "demo/overlays/card_001.png",
            "anchor": "bottom_left",
            "w_ratio": 0.18,
            "window": {"x": 0.02, "y": 0.72, "w": 0.2, "h": 0.2},
            "t0": 55.261,
            "dur": 3.0,
            "card": "CARD_A",
            "text": "DEMO_CARD_A",
        },
        {
            "id": "E002",
            "png": "demo/overlays/card_002.png",
            "anchor": "top_right",
            "w_ratio": 0.16,
            "window": {"x": 0.76, "y": 0.08, "w": 0.2, "h": 0.2},
            "t0": 120.5,
            "dur": 2.4,
            "card": "CARD_B",
            "text": "DEMO_CARD_B",
        },
    ]


def build_master(v01: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "project": "DEMO_EP01",
        "source_video": SOURCE,
        "total_dur": TOTAL_DUR,
        "fps": FPS,
        "canvas": {
            "w": 1920,
            "h": 1080,
            "mode": "center_crop",
            "platform": "demo",
            "source": "DEMO.ADAPT",
        },
        "rules": {"min_gap_sec": 0.02, "tolerance_sec": 0.25},
        "event_counts": {
            "V01_视频轨": len(v01),
            "A01_旁白轨": 136,
            "SUB_字幕轨": 136,
            "TRN_转场轨": 21,
            "TXT_花字标题": 0,
            "A02_BGM": 1,
            "A03_SFX": 30,
            "FX_特效轨": 2,
            "FLT_滤镜轨": 0,
            "KFN_关键帧轨": 60,
            "CARD_卡片轨": 2,
            "A04_BEAT": 14,
        },
    }


def build_state(lenses: List[str]) -> Dict[str, Any]:
    by_lens: Dict[str, Any] = {}
    for index, lens in enumerate(lenses, start=1):
        name = f"DEMO.GEN-{index:04d}"
        by_lens[lens] = {
            "route": "gen",
            "candidates": [name],
            "selected": name,
            "probe": {},
            "selected_cat": "GEN",
            "selected_img": name,
        }
    return {
        "B3": {
            "done": True,
            "artifact": "demo/state/B3.json",
            "shots": 154,
            "pairs": 136,
            "audio_measured": 136,
        },
        "B4": {
            "done": True,
            "artifact": "demo/state/B4.json",
            "counts": {"KFN": 60, "FX": 2, "FLT": 0, "TRN": 21},
            "measured_lines": 136,
        },
        "GEN": {"by_lens": by_lens},
        "ADAPT": {
            "meta": {
                "generated_at": "2026-01-01 00:00:00",
                "project": "DEMO_EP01",
                "platform_active": "demo",
                "coverage_self_assess": 0.5,
                "note": "synthetic fixture generated by tools/make_desensitized_fixtures.py",
            }
        },
    }


def build_ledger() -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for index in range(1, 538):
        rows.append(
            {
                "id": f"DEMO.S0.R{index:03d}",
                "type": ("video", "audio", "image")[index % 3],
                "path": f"demo/ledger/asset_{index:03d}.dat",
                "sha1": f"{index:040x}",
                "upstream": [],
                "produced_by": {"node": f"s{index % 9}", "operator": "human"},
                "state": "sel",
                "meta": {
                    "width": 1920,
                    "height": 1080,
                    "long_edge": 1920,
                    "fps": FPS,
                    "duration_s": _r(1.0 + index * 0.1),
                    "decodable": True,
                },
            }
        )
    return {"schema": "3", "project": "DEMO_EP01", "rows": rows}


def build_missing_manifest() -> str:
    return """# 合成同构 EP01 样本 — 清单核对

> 本文件由 `tools/make_desensitized_fixtures.py` 确定性生成，仅用于契约适配回归测试，
> 不含任何真实项目、角色、台词或本机路径。

| 状态 | 数量 |
|---|---:|
| FOUND | 12 |
| PARTIAL | 3 |
| MISSING | 7 |
| 有意未推 | 1 |

主表 20 项：12 FOUND / 3 PARTIAL / 4 MISSING / 1「有意未推」。
次表 7 项：3 FOUND / 2 PARTIAL / 2 MISSING。
合计（不含「有意未推」）：15 FOUND / 5 PARTIAL / 6 MISSING。
"""


def build_push_report() -> str:
    return """# 合成同构 EP01 样本 — 推送与人裁记录

> 本文件由 `tools/make_desensitized_fixtures.py` 确定性生成，仅用于测试解析形状。

1. LICENSE：合成样本不含许可证正文，公开交付前需单独确认。
2. 依赖：合成样本只用标准库 JSON，不引入 numpy/Pillow。
3. 跨平台：合成样本不含 Windows 专用模块，Linux 只读/写回均可用。
4. 十轨 schema：以 `recut/derive.py` 的 FIELD_MAP 作为机器可读起点。
5. 项目范围：本样本只覆盖合成 EP01，不代表其他项目已验证。
"""


def build_docs() -> Dict[str, Any]:
    v01 = build_v01_events()
    a01 = build_a01_events(v01)
    lenses = sorted({event["lens"] for event in v01})
    fx = build_fx_events()
    docs: Dict[str, Any] = {
        "V01_视频轨.json": {"track": "V01_视频轨", "type": "video", "route": "demo", "events": v01},
        "A01_旁白轨.json": {"track": "A01_旁白轨", "type": "narration", "route": "demo", "events": a01},
        "A02_BGM.json": {
            "track": "A02_BGM",
            "type": "audio",
            "route": "demo",
            "events": [
                {
                    "id": "B001",
                    "src": "demo/audio/bgm/bgm_demo.m4a",
                    "t0": 0.0,
                    "dur": TOTAL_DUR,
                    "role": "bgm_pick",
                    "volume": 0.3,
                    "duck": {"threshold": 0.03, "ratio": 8, "attack": 20, "release": 400},
                }
            ],
        },
        "A03_SFX.json": {"track": "A03_SFX", "type": "audio", "route": "demo", "events": build_a03_events()},
        "A04_BEAT.json": {
            "track": "A04_BEAT",
            "type": "beat",
            "route": "demo",
            "beat_grid": {"first_beat": 0.5, "bpm": 120},
            "events": build_a04_events(),
        },
        "CARD_卡片轨.json": {"track": "CARD_卡片轨", "type": "overlay", "route": "demo", "events": fx},
        "FX_特效轨.json": {"track": "FX_特效轨", "type": "overlay", "route": "demo", "events": fx},
        "KFN_关键帧轨.json": {"track": "KFN_关键帧轨", "type": "keyframe", "route": "demo", "events": build_kfn_events()},
        "TRN_转场轨.json": {"track": "TRN_转场轨", "type": "transition", "route": "demo", "events": build_trn_events()},
        "FLT_滤镜轨.json": {"track": "FLT_滤镜轨", "type": "filter", "route": "demo", "events": []},
        "SUB_字幕轨.json": {"track": "SUB_字幕轨", "type": "subtitle", "route": "demo", "events": build_sub_events(a01)},
        "TXT_花字标题.json": {"track": "TXT_花字标题", "type": "text", "route": "demo", "events": []},
        "_master.json": build_master(v01),
        "state/EP01/_pipeline_state.json": build_state(lenses),
        "ids/EP01/ledger.json": build_ledger(),
    }
    return docs


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    _write_text(path, text)


def generate(out: Path) -> None:
    docs = build_docs()
    for rel, payload in docs.items():
        if rel.endswith(".md"):
            continue
        _write_json(out / rel, payload)
    _write_text(out / "MISSING_MANIFEST.md", build_missing_manifest())
    _write_text(out / "PUSH_REPORT.md", build_push_report())


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成合成同构 EP01 十轨样本")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录（默认 tests/fixtures/demo_EP01）")
    args = parser.parse_args(argv)
    out = Path(args.out)
    generate(out)
    print(f"generated {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
