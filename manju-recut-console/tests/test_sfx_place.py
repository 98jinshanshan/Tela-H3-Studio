# -*- coding: utf-8 -*-
"""A04 卡点放置：峰值补偿、拍位吸附、稀疏化、诚实留白。"""

from __future__ import annotations

import unittest

import _helper  # noqa: F401

from recut import sfx_place

LIBRARY = [
    {"sfx_id": "I1", "class": "impact", "src": "i1.wav", "transient_start_s": 0.02, "peak_offset_s": 0.06, "duration_s": 0.9},
    {"sfx_id": "W1", "class": "whoosh", "src": "w1.wav", "transient_start_s": 0.1, "peak_offset_s": 0.3, "duration_s": 1.0},
    {"sfx_id": "C1", "class": "card", "src": "c1.wav", "transient_start_s": 0.0, "peak_offset_s": 0.04, "duration_s": 0.5},
]


def visual(track: str, kind: str, t: float, eid: str) -> dict:
    return {"track": track, "kind": kind, "t": t, "event_id": eid}


class PlacementCase(unittest.TestCase):
    def test_peak_compensation_shifts_onset_earlier(self) -> None:
        result = sfx_place.place([visual("kfn", "push_in", 10.0, "K1")], LIBRARY)
        ev = result["events"][0]
        self.assertAlmostEqual(ev["peak_comp_s"], 0.06)
        self.assertAlmostEqual(ev["onset_t"], 9.94, places=3)
        self.assertLess(ev["onset_t"], ev["visual_t"])

    def test_beat_snap_within_tolerance(self) -> None:
        grid = {"tempo_bpm": 100.0, "first_beat": 0.0, "beats": [9.9, 10.5, 11.1]}
        result = sfx_place.place([visual("kfn", "push_in", 10.0, "K1")], LIBRARY, beat_grid=grid)
        ev = result["events"][0]
        self.assertEqual(ev["route"], "beat")
        # 峰值对拍：拍点 9.9 - peak_offset 0.06 = 起点 9.84，峰值正好落在拍上
        self.assertAlmostEqual(ev["onset_t"], 9.84, places=3)
        self.assertAlmostEqual(ev["beat_pos"]["t"], 9.9, places=3)

    def test_off_beat_kept_and_flagged(self) -> None:
        grid = {"tempo_bpm": 100.0, "first_beat": 0.0, "beats": [10.15, 10.75]}
        result = sfx_place.place([visual("kfn", "push_in", 10.0, "K1")], LIBRARY, beat_grid=grid)
        ev = result["events"][0]
        self.assertEqual(ev["route"], "free")
        self.assertTrue(ev["needs_review"])

    def test_class_mapping(self) -> None:
        self.assertEqual(sfx_place.classify("kfn", "shake"), "impact")
        self.assertEqual(sfx_place.classify("kfn", "push_in"), "impact")
        self.assertEqual(sfx_place.classify("trn", "dissolve"), "whoosh")
        self.assertEqual(sfx_place.classify("fx", "card"), "card")
        self.assertIsNone(sfx_place.classify("flt", "cold"))

    def test_same_class_min_gap_suppresses(self) -> None:
        events = [visual("kfn", "shake", 10.0, "K1"), visual("kfn", "shake", 10.2, "K2")]
        result = sfx_place.place(events, LIBRARY)
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(len(result["suppressed"]), 1)
        self.assertIn("最小间隔", result["suppressed"][0]["reason"])

    def test_density_cap(self) -> None:
        events = [
            visual("kfn", "shake", 10.00, "K1"),
            visual("trn", "dissolve", 10.05, "T1"),
            visual("fx", "card", 10.10, "F1"),
            visual("kfn", "hold", 10.15, "K2"),
        ]
        result = sfx_place.place(events, LIBRARY)
        self.assertEqual(len(result["events"]), 3)
        self.assertEqual(len(result["suppressed"]), 1)

    def test_missing_library_marks_v2a(self) -> None:
        result = sfx_place.place([visual("kfn", "shake", 5.0, "K1")], [])
        ev = result["events"][0]
        self.assertIsNone(ev["sfx_id"])
        self.assertIn("V2A", ev["note"])

    def test_unresolved_time_skipped(self) -> None:
        result = sfx_place.place([visual("kfn", "push_in", None, "K1")], LIBRARY)
        self.assertEqual(result["events"], [])

    def test_result_is_read_only_flag(self) -> None:
        self.assertTrue(sfx_place.place([], LIBRARY)["read_only"])


class BeatGridCase(unittest.TestCase):
    def test_grid_shifted_into_film_time(self) -> None:
        grid = sfx_place.beat_grid_from_segment(
            {"in_s": 10.0, "t0": 30.0, "track_key": "bed", "tempo_bpm": 100.0},
            [0.0, 9.5, 10.0, 10.6, 11.2],
        )
        self.assertAlmostEqual(grid["first_beat"], 30.0)  # in_s 之后第一个拍点映射到 t0
        self.assertEqual(grid["beats"], [30.0, 30.6, 31.2])
        self.assertEqual(grid["track_key"], "bed")

    def test_empty_grid(self) -> None:
        self.assertIsNone(sfx_place.beat_grid_from_segment({"in_s": 0, "t0": 0}, [])["first_beat"])


if __name__ == "__main__":
    unittest.main()
