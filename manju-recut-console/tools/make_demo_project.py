# -*- coding: utf-8 -*-
"""生成 demo 项目数据（可重跑，产物确定性）。

为什么要有这个脚本：控制台的时间轴、入点建议、卡点放置三条链路都需要一份"形状正确"
的项目数据才能验收。手写 JSON 容易漂移，所以用脚本生成，评审时能一条命令复现。

产物：``data/demo/`` 下的 project.json / timeline/*.json / state.json / ledger.json /
sfx_library.json / assets/bgm/*.wav（合成床乐，非版权素材）。
"""

from __future__ import annotations

import array
import json
import math
import random
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "data" / "demo"
SR = 8000

ACTS = [
    ("A1", "冷开场钩", "cold_open", 0, 8),
    ("A2", "铺垫", "setup", 8, 10),
    ("A3", "冲突", "conflict", 18, 12),
    ("A4", "转折", "turn", 30, 10),
    ("A5", "高潮", "climax", 40, 12),
    ("A6", "回落", "release", 52, 10),
    ("A7", "收束", "outro", 62, 10),
]

# (unit_id, lens_id, t0, dur)
UNITS = [
    ("U001", "L001", 0.0, 4.0),
    ("U002", "L001", 4.0, 4.0),
    ("U003", "L002", 8.0, 5.0),
    ("U004", "L003", 13.0, 5.0),
    ("U005", "L004", 18.0, 6.0),
    ("U006", "L004", 24.0, 6.0),
    ("U007", "L005", 30.0, 5.0),
    ("U008", "L006", 35.0, 5.0),
    ("U009", "L007", 40.0, 6.0),
    ("U010", "L008", 46.0, 6.0),
    ("U011", "L009", 52.0, 5.0),
    ("U012", "L010", 57.0, 5.0),
    ("U013", "L011", 62.0, 5.0),
    ("U014", "L012", 67.0, 5.0),
]

NARRATION = [
    ("U001", 0.6, 2.4, "她推开门的时候，屋里没有开灯。"),
    ("U002", 4.6, 2.2, "手机在桌上震了一下，然后停住。"),
    ("U003", 8.8, 2.6, "「你确定要这么做？」他在电话那头问。"),
    ("U004", 14.0, 2.1, "她没有回答，只是把窗户推开。"),
    ("U005", 19.2, 2.5, "楼下那辆车已经停了三个小时。"),
    ("U006", 25.0, 2.3, "钥匙插进锁孔的声音，比想象中响。"),
    ("U007", 31.0, 2.2, "「东西我放在老地方了。」"),
    ("U008", 36.2, 2.4, "他看了一眼时间，把烟按熄。"),
    ("U009", 41.0, 2.6, "电梯停在十七层，门却没有开。"),
    ("U010", 47.0, 2.2, "走廊尽头的灯，一盏一盏灭下去。"),
    ("U011", 53.0, 2.5, "她终于明白，那封信不是写给她的。"),
    ("U012", 58.0, 2.3, "雨水顺着玻璃往下淌，像在数时间。"),
]

KFN = [
    ("KFN-001", "L001", "push_in", "U001", 0.0),
    ("KFN-002", "L001", "push_in", "U002", 4.0),
    ("KFN-003", "L002", "push_in", "U003", 8.0),
    ("KFN-004", "L003", "push_in", "U004", 13.0),
    ("KFN-005", "L004", "push_in", "U005", 18.0),
    ("KFN-006", "L004", "shake", "U006", 24.0),
    ("KFN-007", "L005", "push_in", "U007", 30.0),
    ("KFN-008", "L006", "hold", "U008", 35.0),
    ("KFN-009", "L007", "push_in", "U009", 40.0),
    ("KFN-010", "L008", "shake", "U010", 46.0),
    ("KFN-011", "L009", "push_in", "U011", 52.0),
    ("KFN-012", "L010", "hold", "U012", 57.0),
    ("KFN-013", "L011", "push_in", "U013", 62.0),
    ("KFN-014", "L012", "shake", "U014", 67.0),
]

# 有一条故意只写 target 指向不存在的段，用来演示"解析不出就留 null + warning"
KFN.append(("KFN-015", "L012", "push_in", "U999", None))

TRN = [
    ("TRN-001", "U003", "dissolve", 0.6),
    ("TRN-002", "U005", "cut", 0.0),
    ("TRN-003", "U007", "dissolve", 0.8),
    ("TRN-004", "U009", "cut", 0.0),
    ("TRN-005", "U011", "dissolve", 0.6),
    ("TRN-006", "U013", "cut", 0.0),
    ("TRN-007", "U014", "fade", 1.0),
]

FX = [
    ("FX-001", "U003", "档案卡"),
    ("FX-002", "U010", "时间戳卡"),
]

FLT = [
    ("FLT-001", "U006", "冷暖对切"),
    ("FLT-002", "U012", "雨天颗粒"),
]

STATUS_STATE = {
    "GEN": {
        "by_lens": {
            "L001": {"selected_cat": "VID", "first_frame_gen": "gen/L001.png", "selected": "EP01.VID.L001-02"},
            "L002": {"selected_cat": "VID", "first_frame_gen": "gen/L002.png", "selected": "EP01.VID.L002-01"},
            "L003": {"selected_cat": "VID", "first_frame_gen": "gen/L003.png", "selected": "EP01.VID.L003-03"},
            "L004": {"selected_cat": "VID", "first_frame_gen": "gen/L004.png", "selected": "EP01.VID.L004-01"},
            "L005": {"first_frame_gen": "gen/L005.png"},
            "L006": {"first_frame_gen": "gen/L006.png"},
            "L007": {"first_frame_gen": "gen/L007.png"},
            "L008": {},
            "L009": {},
            "L010": {},
            "L011": {},
            "L012": {},
        }
    }
}

LEDGER = {
    "events": [
        {"event_id": "EP01.GEN.L001-01", "cat": "GEN", "lens_id": "L001", "at": "2026-12-13T21:10:04Z"},
        {"event_id": "EP01.VID.L001-02", "cat": "VID", "lens_id": "L001", "at": "2026-12-13T21:26:11Z"},
        {"event_id": "EP01.GEN.L002-01", "cat": "GEN", "lens_id": "L002", "at": "2026-12-13T21:12:40Z"},
        {"event_id": "EP01.VID.L002-01", "cat": "VID", "lens_id": "L002", "at": "2026-12-13T21:31:02Z"},
        {"event_id": "EP01.GEN.L003-01", "cat": "GEN", "lens_id": "L003", "at": "2026-12-13T21:14:22Z"},
        {"event_id": "EP01.VID.L003-03", "cat": "VID", "lens_id": "L003", "at": "2026-12-13T21:44:51Z"},
        {"event_id": "EP01.GEN.L004-01", "cat": "GEN", "lens_id": "L004", "at": "2026-12-13T21:16:03Z"},
        {"event_id": "EP01.VID.L004-01", "cat": "VID", "lens_id": "L004", "at": "2026-12-13T21:50:18Z"},
        {"event_id": "EP01.GEN.L005-01", "cat": "GEN", "lens_id": "L005", "at": "2026-12-13T21:18:44Z"},
        {"event_id": "EP01.GEN.L006-01", "cat": "GEN", "lens_id": "L006", "at": "2026-12-13T21:19:10Z"},
        {"event_id": "EP01.GEN.L007-01", "cat": "GEN", "lens_id": "L007", "at": "2026-12-13T21:20:33Z"},
        {"event_id": "EP01.GEN.L008-01", "cat": "GEN", "lens_id": "L008", "at": "2026-12-13T22:02:15Z"},
        {"event_id": "EP01.GEN.L008-02", "cat": "GEN", "lens_id": "L008", "at": "2026-12-13T22:04:40Z"},
        {"event_id": "EP01.VID.L009-01", "cat": "VID", "lens_id": "L009", "at": "2026-12-13T22:11:09Z"},
    ]
}


def _act_index(t: float) -> int:
    for idx, (_, _, _, t0, dur) in enumerate(ACTS):
        if t0 <= t < t0 + dur:
            return idx
    return len(ACTS) - 1


def _synth_bed(path: Path, bpm: float, base_freq: float, seed: int) -> None:
    """合成一段 72s 床乐：底鼓瞬态 + 低音持续音 + 逐幕能量阶跃。"""
    rng = random.Random(seed)
    total = int(72.0 * SR)
    buf = array.array("h", bytes(2 * total))
    beat_gap = 60.0 / bpm
    act_energy = [0.16, 0.27, 0.55, 0.34, 1.00, 0.26, 0.10]
    decay = int(0.028 * SR)

    beat_t = 0.0
    while beat_t < 72.0:
        start = int(beat_t * SR)
        amp = act_energy[_act_index(beat_t)]
        for k in range(decay):
            if start + k >= total:
                break
            env = math.exp(-k / (0.007 * SR))
            sign = 1 if (k % 2 == 0) else -1
            buf[start + k] += int(14000 * amp * env * sign)
        beat_t += beat_gap

    for i in range(total):
        t = i / SR
        amp = act_energy[_act_index(t)]
        tone = math.sin(2 * math.pi * base_freq * t) * 0.12 + math.sin(2 * math.pi * base_freq * 2 * t) * 0.05
        buf[i] += int(9000 * amp * tone)

    for i in range(total):
        buf[i] = max(-32768, min(32767, buf[i]))

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(buf.tobytes())


def _write(rel: str, payload) -> None:
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build() -> None:
    _write(
        "project.json",
        {
            "project_id": "demo",
            "title": "漫剧重剪 · 演示项目",
            "episode": "EP01",
            "fps": 24,
            "duration_s": 72.0,
            "acts": [
                {"act_id": a, "name": n, "role": r, "t0": float(t0), "dur": float(dur)}
                for a, n, r, t0, dur in ACTS
            ],
            "note": "演示数据；真实项目的数据真源是 timeline/*.json",
        },
    )

    _write(
        "timeline/V01_cuts.json",
        {
            "version": 1,
            "units": [
                {
                    "unit_id": uid,
                    "lens_id": lens,
                    "src": "src/EP01.mp4",
                    "src_in_s": round(t0 * 1.7 + 11.0, 3),
                    "src_out_s": round(t0 * 1.7 + 11.0 + dur, 3),
                    "t0": t0,
                    "dur": dur,
                }
                for uid, lens, t0, dur in UNITS
            ],
        },
    )

    _write(
        "timeline/B4_events.json",
        {
            "beat_index": [
                {"act_id": a, "name": n, "role": r, "t0": t0, "dur": dur} for a, n, r, t0, dur in ACTS
            ],
            "kfn": [
                {"event_id": eid, "lens_id": lens, "kind": kind, "at": at, "target": at, "t": t}
                for eid, lens, kind, at, t in KFN
            ],
            "trn": [{"event_id": eid, "at": at, "kind": kind, "dur": dur} for eid, at, kind, dur in TRN],
            "fx": [
                {"event_id": eid, "at": at, "kind": "card", "card": card, "dur": 2.5}
                for eid, at, card in FX
            ],
            "flt": [{"event_id": eid, "at": at, "name": name} for eid, at, name in FLT],
        },
    )

    _write(
        "timeline/A01_narration.json",
        {
            "track": "A01",
            "engine": "tts",
            "events": [
                {
                    "event_id": f"EP01.A01-{idx:03d}",
                    "at": at,
                    "offset_s": offset,
                    "dur": dur,
                    "text": text,
                }
                for idx, (at, offset, dur, text) in enumerate(NARRATION, start=1)
            ],
        },
    )

    _write(
        "timeline/A02_bgm.json",
        {
            "schema": "a02.v2",
            "events": [
                {
                    "event_id": "EP01.A02-001",
                    "src": "assets/bgm/bed_a.wav",
                    "track_key": "bed_a",
                    "in_s": 6.0,
                    "out_s": 36.0,
                    "t0": 0.0,
                    "dur": 30.0,
                    "gain": 0.3,
                    "fade_in_s": 0.8,
                    "fade_out_s": 1.5,
                    "duck": {"target": "A01", "depth_db": -10},
                    "continuity": "inherit",
                },
                {
                    "event_id": "EP01.A02-002",
                    "src": "assets/bgm/bed_b.wav",
                    "track_key": "bed_b",
                    "in_s": 14.0,
                    "out_s": 38.0,
                    "t0": 30.0,
                    "dur": 24.0,
                    "gain": 0.28,
                    "fade_in_s": 0.5,
                    "fade_out_s": 2.0,
                    "duck": {"target": "A01", "depth_db": -12},
                    "continuity": "crossfade",
                },
                {
                    "event_id": "EP01.A02-003",
                    "src": "assets/bgm/bed_a.wav",
                    "track_key": "bed_a",
                    "t0": 54.0,
                    "dur": 18.0,
                    "gain": 0.25,
                    "note": "legacy 段落：s9_compile 兜底整曲通铺，入点丢失（schema 应报错）",
                },
            ],
        },
    )

    _write(
        "timeline/A03_sfx.json",
        {
            "track": "A03",
            "events": [
                {"event_id": "EP01.A03-001", "at": "U005", "kind": "ambience", "origin": "source", "dur": 6.0},
                {"event_id": "EP01.A03-002", "at": "U009", "kind": "ambience", "origin": "source", "dur": 6.0},
                {"event_id": "EP01.A03-003", "at": "U013", "kind": "ambience", "origin": "source", "dur": 5.0},
            ],
            "note": "A03 现为原片裁床（origin=source），Q-AUD-02 裁定混合替换后逐步迁出",
        },
    )

    _write("timeline/A04_beat_sfx.json", {"track": "A04", "type": "beat_sfx", "route": "mixed", "events": []})

    _write("state.json", STATUS_STATE)
    _write("ledger.json", LEDGER)
    _write(
        "sfx_library.json",
        {
            "source": "CC0 采样库索引（VCSL / Freesound 子集）",
            "items": [
                {"sfx_id": "SFX-IMP-01", "class": "impact", "src": "assets/sfx/impact_01.wav", "transient_start_s": 0.02, "peak_offset_s": 0.05, "duration_s": 0.9},
                {"sfx_id": "SFX-IMP-07", "class": "impact", "src": "assets/sfx/impact_07.wav", "transient_start_s": 0.0, "peak_offset_s": 0.08, "duration_s": 1.2},
                {"sfx_id": "SFX-WHO-02", "class": "whoosh", "src": "assets/sfx/whoosh_02.wav", "transient_start_s": 0.10, "peak_offset_s": 0.34, "duration_s": 1.1},
                {"sfx_id": "SFX-CARD-01", "class": "card", "src": "assets/sfx/card_01.wav", "transient_start_s": 0.01, "peak_offset_s": 0.04, "duration_s": 0.5},
                {"sfx_id": "SFX-STG-03", "class": "stinger", "src": "assets/sfx/stinger_03.wav", "transient_start_s": 0.05, "peak_offset_s": 0.22, "duration_s": 2.0},
                {"sfx_id": "SFX-AMB-04", "class": "ambience", "src": "assets/sfx/amb_04.wav", "transient_start_s": 0.30, "peak_offset_s": 0.55, "duration_s": 8.0},
            ],
        },
    )

    _synth_bed(PROJECT / "assets/bgm/bed_a.wav", bpm=100.0, base_freq=55.0, seed=7)
    _synth_bed(PROJECT / "assets/bgm/bed_b.wav", bpm=128.0, base_freq=65.4, seed=11)
    print(f"[demo] wrote {PROJECT}")


if __name__ == "__main__":
    build()
    sys.exit(0)
