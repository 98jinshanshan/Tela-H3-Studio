# -*- coding: utf-8 -*-
"""A02 v2 schema：入点必填、数值域、段间延续。"""

from __future__ import annotations

import unittest

import _helper  # noqa: F401

from recut import schema


def event(**over) -> dict:
    base = {
        "event_id": "EP01.A02-001",
        "src": "bed.mp3",
        "in_s": 12.0,
        "out_s": 40.0,
        "t0": 0.0,
        "dur": 28.0,
        "gain": 0.3,
        "fade_out_s": 1.5,
    }
    base.update(over)
    return base


def codes(issues) -> list:
    return [i["code"] for i in issues]


class SingleEventCase(unittest.TestCase):
    def test_valid_event_passes(self) -> None:
        self.assertEqual(schema.validate_a02_event(event()), [])

    def test_missing_in_point_is_error(self) -> None:
        issues = schema.validate_a02_event(event(in_s=None))
        self.assertIn("E_MISSING", codes(issues))
        self.assertEqual({i["level"] for i in issues}, {"error"})

    def test_missing_out_point_is_error(self) -> None:
        ev = event()
        ev.pop("out_s")
        self.assertIn("E_MISSING", codes(schema.validate_a02_event(ev)))

    def test_out_must_exceed_in(self) -> None:
        self.assertIn("E_RANGE", codes(schema.validate_a02_event(event(in_s=40.0, out_s=12.0))))

    def test_dur_mismatch(self) -> None:
        self.assertIn("E_DUR_MISMATCH", codes(schema.validate_a02_event(event(dur=10.0))))

    def test_gain_bounds(self) -> None:
        self.assertIn("E_RANGE", codes(schema.validate_a02_event(event(gain=1.4))))

    def test_type_guard(self) -> None:
        self.assertIn("E_TYPE", codes(schema.validate_a02_event(event(in_s="12"))))

    def test_short_fade_warns_unless_hard_cut(self) -> None:
        self.assertIn("W_FADE_OUT", codes(schema.validate_a02_event(event(fade_out_s=0.2))))
        self.assertNotIn("W_FADE_OUT", codes(schema.validate_a02_event(event(fade_out_s=0.2, hard_cut=True))))

    def test_bad_beat_ref_warns(self) -> None:
        self.assertIn("W_BEAT_REF", codes(schema.validate_a02_event(event(beat_ref={"track_key": "x"}))))

    def test_non_object(self) -> None:
        self.assertIn("E_NOT_OBJECT", codes(schema.validate_a02_event("nope")))


class BatchCase(unittest.TestCase):
    def test_batch_reports_reject(self) -> None:
        report = schema.validate_a02_events([event(), event(event_id="B2", in_s=None)])
        self.assertFalse(report["ok"])
        self.assertEqual(report["events"], 2)
        self.assertGreaterEqual(report["errors"], 1)

    def test_batch_ok(self) -> None:
        self.assertTrue(schema.validate_a02_events([event()])["ok"])


class SegmentCase(unittest.TestCase):
    def test_overlap_detected(self) -> None:
        issues = schema.check_segments(
            [event(event_id="A", t0=0.0, dur=10.0), event(event_id="B", t0=8.0, dur=6.0)],
            act_bounds=[0.0, 8.0],
        )
        self.assertIn("E_OVERLAP", codes(issues))

    def test_swap_off_boundary_warns(self) -> None:
        issues = schema.check_segments(
            [event(event_id="A", src="a.mp3", t0=0.0, dur=10.0), event(event_id="B", src="b.mp3", t0=10.0, dur=6.0)],
            act_bounds=[0.0, 20.0],
        )
        self.assertIn("W_SWAP_OFF_BOUNDARY", codes(issues))

    def test_swap_on_boundary_ok(self) -> None:
        issues = schema.check_segments(
            [event(event_id="A", src="a.mp3", t0=0.0, dur=10.0), event(event_id="B", src="b.mp3", t0=10.0, dur=6.0)],
            act_bounds=[0.0, 10.0],
        )
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
