# -*- coding: utf-8 -*-
"""R-AUD-09 离线特征：解码、能量弧、拍点、结构边界。"""

from __future__ import annotations

import unittest

import _helper as H

from recut import bgm_features


class ClickTrackCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dir = H.temp_dir()
        cls.path = H.write_click_track(cls.dir / "click120.wav", bpm=120.0, seconds=24.0)
        cls.features = bgm_features.extract_features(cls.path, track_key="click120")

    def test_duration_and_bucket_count(self) -> None:
        self.assertAlmostEqual(self.features["duration_s"], 24.0, places=2)
        self.assertEqual(len(self.features["energy_curve"]), 6)  # 24s / 4s

    def test_tempo_detected(self) -> None:
        bpm = self.features["tempo_bpm"]
        self.assertGreaterEqual(bpm, 112.0)
        self.assertLessEqual(bpm, 128.0)

    def test_beat_times_monotonic_and_dense(self) -> None:
        beats = self.features["beat_times"]
        self.assertGreater(len(beats), 30)  # 24s @120BPM ≈ 48 拍
        self.assertEqual(beats, sorted(beats))
        self.assertTrue(all(0 <= b <= 24.2 for b in beats))

    def test_section_bounds_are_sane(self) -> None:
        bounds = self.features["section_bounds"]
        self.assertEqual(bounds[0], 0.0)
        self.assertAlmostEqual(bounds[-1], 24.0, places=3)
        self.assertEqual(bounds, sorted(bounds))

    def test_feature_is_json_serializable(self) -> None:
        import json

        self.assertIn("energy_curve", json.dumps(self.features))


class RampTrackCase(unittest.TestCase):
    def test_boundary_detected_at_energy_step(self) -> None:
        path = H.write_ramp_track(H.temp_dir() / "ramp.wav", seconds=24.0)
        bounds = bgm_features.extract_features(path)["section_bounds"]
        self.assertTrue(any(8.0 <= b <= 16.0 for b in bounds), bounds)

    def test_bucket_s_option(self) -> None:
        path = H.write_ramp_track(H.temp_dir() / "ramp2.wav", seconds=24.0)
        self.assertEqual(len(bgm_features.extract_features(path, bucket_s=2.0)["energy_curve"]), 12)


class DecodeGuardCase(unittest.TestCase):
    def test_missing_file(self) -> None:
        with self.assertRaises(bgm_features.DecodeError):
            bgm_features.extract_features(H.temp_dir() / "none.wav")

    def test_library_records_failures(self) -> None:
        good = H.write_click_track(H.temp_dir() / "ok.wav", seconds=8.0)
        lib = bgm_features.build_library([good, H.temp_dir() / "missing.wav"])
        self.assertEqual(lib["track_count"], 1)
        self.assertEqual(lib["failed_count"], 1)
        self.assertTrue(lib["failed"][0]["error"])


class DemoLibraryCase(unittest.TestCase):
    """demo 曲库特征必须已落盘，否则屏 6 的入点面板是空的。"""

    def test_demo_features_exist(self) -> None:
        lib = bgm_features.load_features(H.ROOT / "data/demo/features/bgm_features.json")
        self.assertGreaterEqual(lib.get("track_count", 0), 1)
        track = lib["tracks"][0]
        for key in ("energy_curve", "beat_times", "section_bounds", "tempo_bpm"):
            self.assertIn(key, track)


if __name__ == "__main__":
    unittest.main()
