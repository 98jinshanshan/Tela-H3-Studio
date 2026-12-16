# -*- coding: utf-8 -*-
"""A02 BGM / KFN 关键帧 / TRN 转场的编辑算子（docs/EDIT_PROTOCOL.md §2.1 §3.1 的可执行断言）。"""

from __future__ import annotations

import copy
import os
import unittest
from pathlib import Path

import _helper as H

from recut import edit, timeline


def _docs(project: Path):
    return edit.load_docs(project)


def _kfn(docs):
    return {e["event_id"]: e for e in docs[edit.B4]["kfn"]}


def _bgm(docs):
    return {e["event_id"]: e for e in docs[edit.A02]["events"]}


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def with_bgm_tail(self):
        """追加一段紧贴 B1 尾部的 BGM（B1 [0,8]，B2 [8,12]），用于验证两侧限位。"""
        docs = copy.deepcopy(self.docs)
        docs[edit.A02]["events"].append(
            {"event_id": "B2", "src": "b.wav", "t0": 8.0, "dur": 4.0, "gain": 0.25}
        )
        return docs


class BgmCase(_Base):
    def test_trim_head_moves_in_point(self) -> None:
        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "trim_bgm", "event_id": "B1", "edge": "head", "to": 2.0}, 24.0
        )
        b1 = _bgm(docs)["B1"]
        self.assertAlmostEqual(b1["t0"], 2.0)
        self.assertAlmostEqual(b1["dur"], 6.0)
        self.assertAlmostEqual(b1["in_s"], 4.0)
        self.assertAlmostEqual(b1["out_s"], 10.0)
        self.assertAlmostEqual(b1["out_s"] - b1["in_s"], b1["dur"])
        self.assertEqual(summary["event_id"], "B1")

    def test_trim_head_clamped_by_previous_segment(self) -> None:
        docs, _, _ = edit.apply_command(
            self.with_bgm_tail(), {"op": "trim_bgm", "event_id": "B2", "edge": "head", "to": 0.0}, 24.0
        )
        self.assertAlmostEqual(_bgm(docs)["B2"]["t0"], 8.0)
        self.assertAlmostEqual(_bgm(docs)["B2"]["dur"], 4.0)

    def test_trim_tail_clamped_by_next_segment(self) -> None:
        docs, _, _ = edit.apply_command(
            self.with_bgm_tail(), {"op": "trim_bgm", "event_id": "B1", "edge": "tail", "to": 20.0}, 24.0
        )
        self.assertAlmostEqual(_bgm(docs)["B1"]["dur"], 8.0)
        self.assertAlmostEqual(_bgm(docs)["B1"]["out_s"], 10.0)

    def test_move_is_clamped_between_neighbours(self) -> None:
        docs, _, _ = edit.apply_command(
            self.with_bgm_tail(), {"op": "move_bgm", "event_id": "B1", "to": 30.0}, 24.0
        )
        self.assertAlmostEqual(_bgm(docs)["B1"]["t0"], 0.0)  # 8 - 8 = 0，没空位

        docs2, _, _ = edit.apply_command(
            self.with_bgm_tail(), {"op": "move_bgm", "event_id": "B2", "to": 0.0}, 24.0
        )
        self.assertAlmostEqual(_bgm(docs2)["B2"]["t0"], 8.0)

    def test_move_negative_rejected(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(self.docs, {"op": "move_bgm", "event_id": "B1", "to": -2}, 24.0)
        self.assertEqual(ctx.exception.code, "E_NEGATIVE_TIME")

    def test_update_bgm_gain_and_out_point(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs,
            {"op": "update_bgm", "event_id": "B1", "patch": {"gain": 0.5, "out_s": 9.0}},
            24.0,
        )
        b1 = _bgm(docs)["B1"]
        self.assertAlmostEqual(b1["gain"], 0.5)
        self.assertAlmostEqual(b1["dur"], 7.0)
        self.assertAlmostEqual(b1["out_s"], 9.0)
        self.assertAlmostEqual(b1["in_s"], 2.0)

    def test_update_bgm_rejects_bad_values(self) -> None:
        cases = [
            ({"gain": 1.5}, "E_RANGE"),
            ({"in_s": -1.0}, "E_RANGE"),
            ({"out_s": 2.0}, "E_RANGE"),
            ({"fade_out_s": 99.0}, "E_RANGE"),
            ({"gain": "0.5"}, "E_BAD_NUMBER"),
        ]
        for patch, code in cases:
            with self.assertRaises(edit.EditError) as ctx:
                edit.apply_command(
                    self.docs, {"op": "update_bgm", "event_id": "B1", "patch": patch}, 24.0
                )
            self.assertEqual(ctx.exception.code, code, patch)

    def test_update_bgm_rejects_unknown_field(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_bgm", "event_id": "B1", "patch": {"t0": 3.0}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_FIELD")

    def test_update_bgm_rejects_overlap(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.with_bgm_tail(),
                {"op": "update_bgm", "event_id": "B1", "patch": {"out_s": 12.0}},
                24.0,
            )
        self.assertEqual(ctx.exception.code, "E_OVERLAP")

    def test_missing_in_points_are_backfilled(self) -> None:
        docs, summary, _ = edit.apply_command(
            self.with_bgm_tail(),
            {"op": "update_bgm", "event_id": "B2", "patch": {"gain": 0.2}},
            24.0,
        )
        b2 = _bgm(docs)["B2"]
        self.assertAlmostEqual(b2["in_s"], 0.0)
        self.assertAlmostEqual(b2["out_s"], 4.0)
        self.assertAlmostEqual(b2["dur"], 4.0)
        fields = {(f["event_id"], f["field"]) for f in summary["backfilled"]}
        self.assertIn(("B2", "in_s"), fields)
        self.assertIn(("B2", "out_s"), fields)
        self.assertFalse(
            [w for w in edit.a02_warnings(docs) if w.get("ref") == "B2"],
            "补齐入点后 B2 不应再有 v2 error",
        )

    def test_edited_event_with_new_error_is_rejected_by_gate(self) -> None:
        docs = self.with_bgm_tail()
        # 缺 src / gain：入点能被补齐，但 v2 必填项仍不全 → 门禁必须拒绝
        docs[edit.A02]["events"].append({"event_id": "B3", "t0": 20.0, "dur": 2.0})
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                docs, {"op": "update_bgm", "event_id": "B3", "patch": {"in_s": 0.5}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_A02_GATE")
        self.assertEqual(ctx.exception.status, 422)
        self.assertTrue(ctx.exception.extra.get("issues"))


class KfnCase(_Base):
    def test_move_kfn_with_explicit_t_only_changes_t(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "move_kfn", "event_id": "K2", "to": 6.5}, 24.0
        )
        k2 = _kfn(docs)["K2"]
        self.assertAlmostEqual(k2["t"], 6.5)
        self.assertEqual(k2["at"], "U3")

    def test_move_kfn_without_t_rebinds_to_unit(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "move_kfn", "event_id": "K1", "to": 5.0}, 24.0
        )
        k1 = _kfn(docs)["K1"]
        self.assertEqual(k1["at"], "U3")
        self.assertAlmostEqual(k1["offset_s"], 1.0)

    def test_move_kfn_outside_timeline_rejected(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(self.docs, {"op": "move_kfn", "event_id": "K1", "to": 30.0}, 24.0)
        self.assertEqual(ctx.exception.code, "E_OUT_OF_RANGE")

    def test_update_kfn_kind_enum(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "update_kfn", "event_id": "K1", "patch": {"kind": "hold"}}, 24.0
        )
        self.assertEqual(_kfn(docs)["K1"]["kind"], "hold")

        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_kfn", "event_id": "K1", "patch": {"kind": "sparkle"}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_ENUM")

    def test_update_kfn_offset_must_fit_unit(self) -> None:
        for offset in (-1.0, 9.0):
            with self.assertRaises(edit.EditError) as ctx:
                edit.apply_command(
                    self.docs,
                    {"op": "update_kfn", "event_id": "K1", "patch": {"offset_s": offset}},
                    24.0,
                )
            self.assertEqual(ctx.exception.code, "E_OUT_OF_RANGE", offset)

    def test_update_kfn_rejects_unknown_field_and_ref(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_kfn", "event_id": "K1", "patch": {"strength": 2}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_FIELD")

        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_kfn", "event_id": "K1", "patch": {"at": "U404"}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_UNKNOWN_REF")

    def test_add_kfn_generates_id_and_rejects_duplicate(self) -> None:
        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "add_kfn", "event": {"kind": "shake", "at": "U2"}}, 24.0
        )
        added = summary["event_id"]
        self.assertTrue(added.startswith("KFN-"))
        self.assertIn(added, _kfn(docs))

        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs,
                {"op": "add_kfn", "event": {"event_id": "K1", "kind": "shake", "at": "U2"}},
                24.0,
            )
        self.assertEqual(ctx.exception.code, "E_DUPLICATE_ID")

    def test_add_kfn_without_time_rejected(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "add_kfn", "event": {"kind": "hold"}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_KFN_NO_TIME")

    def test_delete_kfn(self) -> None:
        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "delete_kfn", "event_id": "K1"}, 24.0
        )
        self.assertNotIn("K1", _kfn(docs))
        self.assertEqual(summary["event_id"], "K1")

        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(docs, {"op": "delete_kfn", "event_id": "K1"}, 24.0)
        self.assertEqual(ctx.exception.status, 404)

    def test_kfn_edit_leaves_v01_untouched(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "move_kfn", "event_id": "K1", "to": 5.0}, 24.0
        )
        self.assertEqual(docs[edit.V01], self.docs[edit.V01])


class TrnCase(_Base):
    def test_update_trn_kind_and_duration(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs,
            {"op": "update_trn", "event_id": "T1", "patch": {"kind": "fade", "dur": 1.5}},
            24.0,
        )
        trn = docs[edit.B4]["trn"][0]
        self.assertEqual(trn["kind"], "fade")
        self.assertAlmostEqual(trn["dur"], 1.5)

    def test_update_trn_over_boundary_rejected(self) -> None:
        # T1 锚在 U3：前段 U2 dur=2，本段 U3 dur=4 → 上界 2s
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_trn", "event_id": "T1", "patch": {"dur": 2.5}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_TRN_BOUNDARY")

    def test_cut_must_have_zero_duration(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs,
            {"op": "update_trn", "event_id": "T1", "patch": {"kind": "cut", "dur": 0.0}},
            24.0,
        )
        self.assertEqual(docs[edit.B4]["trn"][0]["kind"], "cut")
        self.assertEqual(docs[edit.B4]["trn"][0]["dur"], 0.0)

        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs,
                {"op": "update_trn", "event_id": "T1", "patch": {"kind": "cut", "dur": 0.5}},
                24.0,
            )
        self.assertEqual(ctx.exception.code, "E_BAD_VALUE")

    def test_unknown_kind_rejected(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "update_trn", "event_id": "T1", "patch": {"kind": "wipe"}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_ENUM")

    def test_transition_on_first_clip_has_no_neighbour(self) -> None:
        docs = copy.deepcopy(self.docs)
        docs[edit.B4]["trn"].append({"event_id": "T9", "at": "U1", "kind": "dissolve", "dur": 0.4})
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                docs, {"op": "update_trn", "event_id": "T9", "patch": {"dur": 0.8}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_TRN_NO_NEIGHBOR")

    def test_trn_edit_does_not_trim_v01(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs,
            {"op": "update_trn", "event_id": "T1", "patch": {"dur": 1.0}},
            24.0,
        )
        self.assertEqual(docs[edit.V01], self.docs[edit.V01])


class EventProtocolCase(_Base):
    def test_writeback_keeps_state_ledger_and_bumps_revision(self) -> None:
        before_state = (self.base / "state.json").read_bytes()
        before_ledger = (self.base / "ledger.json").read_bytes()
        before_rev = edit.revision_of(self.base)

        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "update_kfn", "event_id": "K1", "patch": {"kind": "hold"}}, 24.0
        )
        result = edit.write_docs(self.base, docs, expected_revision=before_rev, op="update_kfn", summary=summary)

        self.assertNotEqual(result["revision"], before_rev)
        self.assertIn(edit.B4, result["changed"])
        self.assertEqual(before_state, (self.base / "state.json").read_bytes())
        self.assertEqual(before_ledger, (self.base / "ledger.json").read_bytes())
        self.assertTrue((self.base / "timeline/B4_events.json.bak").is_file())

    def test_bgm_no_in_point_disappears_after_editing(self) -> None:
        edit.write_docs(self.base, self.with_bgm_tail(), op="seed")
        before = timeline.build_timeline("t1")
        self.assertTrue([w for w in before["warnings"] if w["code"] == "BGM_NO_IN_POINT"])

        docs, summary, _ = edit.apply_command(
            edit.load_docs(self.base),
            {"op": "update_bgm", "event_id": "B2", "patch": {"gain": 0.4}},
            24.0,
        )
        edit.write_docs(self.base, docs, op="update_bgm", summary=summary)
        after = timeline.build_timeline("t1")
        self.assertFalse([w for w in after["warnings"] if w["code"] == "BGM_NO_IN_POINT"])
        self.assertEqual(after["counts"]["bgm"], 2)

    def test_restore_rejects_duplicate_event_ids(self) -> None:
        b4 = copy.deepcopy(self.docs[edit.B4])
        b4["kfn"].append({"event_id": "K1", "kind": "hold", "at": "U1"})
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "restore", "documents": {edit.B4: b4}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_DOC")

    def test_number_formatting_survives_add_delete_undo(self) -> None:
        """列表长度变化时仍按 event_id 配对，避免撤销把 0.0 写成 0。"""
        old = [{"event_id": "A", "t": 0.0}, {"event_id": "B", "t": 1.0}]
        new = [{"event_id": "A", "t": 0}, {"event_id": "B", "t": 1}, {"event_id": "C", "t": 2}]
        out = edit._match_number_types(old, new)
        self.assertIsInstance(out[0]["t"], float)
        self.assertIsInstance(out[1]["t"], float)
        self.assertEqual(out[2]["t"], 2)

    def test_restore_returns_document_to_semantic_baseline(self) -> None:
        before = edit.load_docs(self.base)
        docs, summary, _ = edit.apply_command(
            before, {"op": "update_kfn", "event_id": "K1", "patch": {"kind": "hold"}}, 24.0
        )
        edit.write_docs(self.base, docs, op="update_kfn", summary=summary)
        self.assertEqual(edit.load_docs(self.base)[edit.B4], docs[edit.B4])

        restored, _, _ = edit.apply_command(docs, {"op": "restore", "documents": before}, 24.0)
        edit.write_docs(self.base, restored, op="restore")
        self.assertEqual(edit.load_docs(self.base)[edit.B4], before[edit.B4])


if __name__ == "__main__":
    unittest.main()
