# -*- coding: utf-8 -*-
"""时间轴聚合：四态判据、落点解析、只读性。"""

from __future__ import annotations

import os
import unittest

import _helper as H

from recut import store, timeline


class TimelineCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        H.make_project(self.root)
        H.use_data_root(self.root)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_slot_counts_four_states(self) -> None:
        data = timeline.build_timeline("t1")
        counts = data["counts"]["slots"]
        self.assertEqual(counts["selected"], 1)     # L1 selected_cat=VID
        self.assertEqual(counts["gated"], 1)        # L2 first_frame_gen
        self.assertEqual(counts["in_progress"], 1)  # L3 有 GEN/VID 候选
        self.assertEqual(counts["pending"], 0)
        self.assertEqual(data["counts"]["slots_total"], 3)

    def test_slot_window_merges_multi_units(self) -> None:
        data = timeline.build_timeline("t1")
        l1 = next(s for s in data["tracks"]["slots"] if s["lens_id"] == "L1")
        self.assertAlmostEqual(l1["t0"], 0.0)
        self.assertAlmostEqual(l1["dur"], 4.0)  # U1+U2 合并

    def test_event_time_resolution(self) -> None:
        data = timeline.build_timeline("t1")
        kfn = {e["event_id"]: e for e in data["tracks"]["kfn"]}
        self.assertAlmostEqual(kfn["K1"]["t0"], 0.0)   # at → U1.t0
        self.assertAlmostEqual(kfn["K2"]["t0"], 5.5)   # 显式 t 优先
        self.assertIsNone(kfn["K3"]["t0"])             # U404 不存在
        self.assertIn("UNRESOLVED_TIME", [w["code"] for w in data["warnings"]])

    def test_narration_offset_applied(self) -> None:
        data = timeline.build_timeline("t1")
        self.assertAlmostEqual(data["tracks"]["narration"][0]["t0"], 0.5)

    def test_bgm_with_in_point_has_no_warning(self) -> None:
        data = timeline.build_timeline("t1")
        self.assertNotIn("BGM_NO_IN_POINT", [w["code"] for w in data["warnings"]])

    def test_read_only_mtime(self) -> None:
        base = store.project_dir("t1")
        before = store.snapshot_mtimes(base)
        for _ in range(3):
            timeline.build_timeline("t1")
        self.assertEqual(before, store.snapshot_mtimes(base))

    def test_unknown_project(self) -> None:
        with self.assertRaises(store.ProjectNotFound):
            timeline.build_timeline("nope")

    def test_bad_project_id(self) -> None:
        with self.assertRaises(store.BadProjectId):
            timeline.build_timeline("../etc")


class DurationFallbackCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        base = H.make_project(self.root)
        (base / "project.json").write_text('{"project_id": "t1"}', encoding="utf-8")
        H.use_data_root(self.root)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_duration_derived_from_v01(self) -> None:
        data = timeline.build_timeline("t1")
        self.assertAlmostEqual(data["duration_s"], 12.0)
        self.assertIn("DURATION_DERIVED", [w["code"] for w in data["warnings"]])


if __name__ == "__main__":
    unittest.main()
