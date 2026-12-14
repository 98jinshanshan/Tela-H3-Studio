# -*- coding: utf-8 -*-
"""BGM 入点匹配：滑窗打分、结构/拍点吸附、候选协议、同曲延续。"""

from __future__ import annotations

import unittest

import _helper  # noqa: F401

from recut import bgm_match


def make_track(key: str = "tA", duration: float = 40.0, bucket: float = 4.0) -> dict:
    buckets = int(duration / bucket)
    rising = [round(i / max(1, buckets - 1), 3) for i in range(buckets)]
    return {
        "track_key": key,
        "src": f"{key}.wav",
        "duration_s": duration,
        "bucket_s": bucket,
        "energy_curve": rising,
        "beat_times": [round(i * 0.6, 3) for i in range(int(duration / 0.6))],
        "section_bounds": [0.0, 16.0, 32.0, duration],
        "tempo_bpm": 100.0,
    }


ACT = {"act_id": "A1", "name": "冷开场钩", "role": "cold_open", "t0": 0.0, "dur": 12.0}


class MatchCase(unittest.TestCase):
    def test_proposal_shape_and_bounds(self) -> None:
        proposals = bgm_match.match_track(ACT, make_track(), bgm_match.target_curve(ACT), top_n=3)
        self.assertEqual(len(proposals), 3)
        for p in proposals:
            self.assertGreaterEqual(p["in_s"], 0.0)
            self.assertLessEqual(p["out_s"] + 0.01, 40.0)
            self.assertAlmostEqual(p["dur"], 12.0)
            self.assertAlmostEqual(p["out_s"] - p["in_s"], 12.0, places=3)
            self.assertIn("beat_ref", p)

    def test_windows_are_not_overlapping(self) -> None:
        proposals = bgm_match.match_track(ACT, make_track(), bgm_match.target_curve(ACT), top_n=3)
        ins = sorted(p["in_s"] for p in proposals)
        for a, b in zip(ins, ins[1:]):
            self.assertGreaterEqual(b - a, 6.0)

    def test_structure_snap_preferred(self) -> None:
        track = make_track()
        proposals = bgm_match.match_track(ACT, track, bgm_match.target_curve(ACT), top_n=3)
        snapped = [p for p in proposals if p["snap"].get("to_section") is not None]
        self.assertTrue(snapped, "至少一条候选应吸附到结构边界")
        for p in snapped:
            self.assertIn(p["in_s"], track["section_bounds"])

    def test_beat_snap_when_no_section(self) -> None:
        track = make_track()
        track["section_bounds"] = [0.0, 40.0]  # 远离所有窗口
        p = bgm_match.match_track(ACT, track, bgm_match.target_curve(ACT), top_n=1)[0]
        self.assertIsNone(p["snap"].get("to_section"))
        self.assertIsNotNone(p["snap"].get("to_beat"))
        self.assertIn(p["in_s"], track["beat_times"])

    def test_first_beat_after_in_point(self) -> None:
        track = make_track()
        for p in bgm_match.match_track(ACT, track, bgm_match.target_curve(ACT), top_n=3):
            self.assertGreaterEqual(p["beat_ref"]["first_beat"], p["in_s"] - 1e-6)

    def test_same_track_continuity(self) -> None:
        prev = {"track_key": "tA", "out_s": 24.0}
        result = bgm_match.match_act(ACT, [make_track()], top_n=3, prev=prev)
        self.assertAlmostEqual(result["same_track_min_in_s"], 24.0)
        for p in result["proposals"]:
            self.assertGreaterEqual(p["in_s"], 24.0 - 1e-6)

    def test_baseline_present(self) -> None:
        result = bgm_match.match_act(ACT, [make_track()], top_n=2)
        self.assertEqual(result["baseline"]["kind"], "silence_baseline")
        self.assertEqual(result["baseline"]["gain"], 0.0)

    def test_short_track_returns_nothing(self) -> None:
        self.assertEqual(bgm_match.match_track(ACT, make_track(duration=8.0), bgm_match.target_curve(ACT)), [])

    def test_cross_track_diversity(self) -> None:
        result = bgm_match.match_act(ACT, [make_track("tA"), make_track("tB")], top_n=2)
        self.assertEqual({p["track_key"] for p in result["proposals"]}, {"tA", "tB"})

    def test_project_level_act_order(self) -> None:
        project = {
            "project_id": "t1",
            "acts": [
                {"act_id": "A1", "role": "cold_open", "t0": 0.0, "dur": 8.0},
                {"act_id": "A2", "role": "climax", "t0": 8.0, "dur": 8.0},
            ],
        }
        result = bgm_match.match_project(project, [make_track()], top_n=2)
        self.assertEqual(result["act_count"], 2)
        self.assertEqual([a["act_id"] for a in result["acts"]], ["A1", "A2"])
        self.assertTrue(result["read_only"])

    def test_unknown_role_uses_default_profile(self) -> None:
        self.assertEqual(len(bgm_match.target_curve({"role": "unknown"})), 4)


if __name__ == "__main__":
    unittest.main()
