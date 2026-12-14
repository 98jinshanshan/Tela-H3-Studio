# -*- coding: utf-8 -*-
"""测试公共设施：仓库根入 sys.path、临时 WAV 合成、时间轴样例。"""

from __future__ import annotations

import array
import math
import os
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SR = 8000


def write_click_track(path: Path, bpm: float = 120.0, seconds: float = 24.0, sr: int = SR) -> Path:
    """合成点击轨：每拍一个短瞬态，其余静音（用于拍点/速度检测的确定性用例）。"""
    total = int(seconds * sr)
    buf = array.array("h", bytes(2 * total))
    gap = 60.0 / bpm
    decay = int(0.02 * sr)
    t = 0.0
    while t < seconds:
        start = int(t * sr)
        for k in range(decay):
            if start + k >= total:
                break
            env = math.exp(-k / (0.004 * sr))
            buf[start + k] = int(24000 * env * (1 if k % 2 == 0 else -1))
        t += gap
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def write_ramp_track(path: Path, seconds: float = 24.0, sr: int = SR) -> Path:
    """合成能量阶跃轨：0-12s 轻，12-24s 重（用于结构边界用例）。"""
    total = int(seconds * sr)
    buf = array.array("h", bytes(2 * total))
    for i in range(total):
        t = i / sr
        amp = 0.12 if t < seconds / 2 else 0.85
        buf[i] = int(26000 * amp * math.sin(2 * math.pi * 220.0 * t))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def temp_dir(prefix: str = "recut-test-") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def make_project(root: Path, project_id: str = "t1") -> Path:
    """最小项目：3 幕 / 3 镜 / 4 剪段，覆盖四态与解析失败分支。"""
    base = root / project_id
    (base / "timeline").mkdir(parents=True, exist_ok=True)
    (base / "project.json").write_text(
        """
        {"project_id": "t1", "title": "测试项目", "fps": 24, "duration_s": 12.0,
         "acts": [{"act_id": "A1", "name": "钩子", "role": "cold_open", "t0": 0, "dur": 4},
                  {"act_id": "A2", "name": "铺垫", "role": "setup", "t0": 4, "dur": 4},
                  {"act_id": "A3", "name": "高潮", "role": "climax", "t0": 8, "dur": 4}]}
        """,
        encoding="utf-8",
    )
    (base / "timeline/V01_cuts.json").write_text(
        """
        {"units": [
          {"unit_id": "U1", "lens_id": "L1", "src_in_s": 1.0, "src_out_s": 3.0, "t0": 0.0, "dur": 2.0},
          {"unit_id": "U2", "lens_id": "L1", "src_in_s": 5.0, "src_out_s": 7.0, "t0": 2.0, "dur": 2.0},
          {"unit_id": "U3", "lens_id": "L2", "src_in_s": 9.0, "src_out_s": 13.0, "t0": 4.0, "dur": 4.0},
          {"unit_id": "U4", "lens_id": "L3", "src_in_s": 15.0, "src_out_s": 19.0, "t0": 8.0, "dur": 4.0}
        ]}
        """,
        encoding="utf-8",
    )
    (base / "timeline/B4_events.json").write_text(
        """
        {"kfn": [
            {"event_id": "K1", "lens_id": "L1", "kind": "push_in", "at": "U1"},
            {"event_id": "K2", "lens_id": "L2", "kind": "shake", "at": "U3", "t": 5.5},
            {"event_id": "K3", "lens_id": "L3", "kind": "push_in", "at": "U404"}
         ],
         "trn": [{"event_id": "T1", "at": "U3", "kind": "dissolve", "dur": 0.6}],
         "fx": [{"event_id": "F1", "at": "U3", "kind": "card"}],
         "flt": []}
        """,
        encoding="utf-8",
    )
    (base / "timeline/A01_narration.json").write_text(
        '{"events": [{"event_id": "N1", "at": "U1", "offset_s": 0.5, "dur": 1.5, "text": "测试旁白"}]}',
        encoding="utf-8",
    )
    (base / "timeline/A02_bgm.json").write_text(
        """
        {"events": [
          {"event_id": "B1", "src": "a.wav", "in_s": 2.0, "out_s": 10.0, "t0": 0.0, "dur": 8.0, "gain": 0.3,
           "fade_out_s": 1.5}
        ]}
        """,
        encoding="utf-8",
    )
    (base / "timeline/A03_sfx.json").write_text('{"events": []}', encoding="utf-8")
    (base / "timeline/A04_beat_sfx.json").write_text('{"events": []}', encoding="utf-8")
    (base / "state.json").write_text(
        """
        {"GEN": {"by_lens": {
            "L1": {"selected_cat": "VID"},
            "L2": {"first_frame_gen": "gen/L2.png"}
        }}}
        """,
        encoding="utf-8",
    )
    (base / "ledger.json").write_text(
        """
        {"events": [
          {"event_id": "E1", "cat": "GEN", "lens_id": "L3"},
          {"event_id": "E2", "cat": "VID", "lens_id": "L3"}
        ]}
        """,
        encoding="utf-8",
    )
    return base


def use_data_root(path: Path) -> None:
    os.environ["RECUT_DATA_ROOT"] = str(path)
