# -*- coding: utf-8 -*-
"""V01 编辑算子 + 锚点迁移 + 写回协议（docs/EDIT_PROTOCOL.md 的可执行断言）。"""

from __future__ import annotations

import copy
import json
import os
import time
import unittest
from pathlib import Path

import _helper as H

from recut import edit, store, timeline


def _docs(project: Path):
    return edit.load_docs(project)


def _units(docs):
    return {u["unit_id"]: u for u in docs[edit.V01]["units"]}


class TimeBaseCase(unittest.TestCase):
    def test_quantize_uses_half_up(self) -> None:
        self.assertAlmostEqual(edit.quantize(1.03, 24), 1.041667, places=6)
        self.assertAlmostEqual(edit.quantize(1.0 / 48, 24), 0.041667, places=6)
        self.assertAlmostEqual(edit.quantize(0.0, 24), 0.0)

    def test_bad_numbers_rejected(self) -> None:
        for value in ("1.0", None, float("nan"), float("inf")):
            with self.assertRaises(edit.EditError):
                edit.quantize(value, 24)

    def test_fps_falls_back(self) -> None:
        self.assertEqual(edit.fps_of({"fps": 0}), 24.0)
        self.assertEqual(edit.fps_of({}), 24.0)


class TrimCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def _apply(self, command):
        docs, summary, warnings = edit.apply_command(self.docs, command, 24.0)
        return docs, summary, warnings

    def test_trim_head_moves_source_in(self) -> None:
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U2", "edge": "head", "to": 2.5})
        unit = _units(docs)["U2"]
        self.assertAlmostEqual(unit["t0"], 2.5)
        self.assertAlmostEqual(unit["dur"], 1.5)
        self.assertAlmostEqual(unit["src_in_s"], 5.5)
        self.assertAlmostEqual(unit["src_out_s"], 7.0)

    def test_trim_head_blocked_by_previous_unit(self) -> None:
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U2", "edge": "head", "to": 1.0})
        self.assertAlmostEqual(_units(docs)["U2"]["t0"], 2.0)

    def test_trim_head_cannot_pass_source_start(self) -> None:
        # U1: src_in=1.0，最多只能往左延 1s（t0=0 已经是 0，所以被 0 挡住）
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U1", "edge": "head", "to": -5})
        self.assertAlmostEqual(_units(docs)["U1"]["t0"], 0.0)

    def test_trim_tail_updates_duration_and_source_out(self) -> None:
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U1", "edge": "tail", "to": 1.5})
        unit = _units(docs)["U1"]
        self.assertAlmostEqual(unit["dur"], 1.5)
        self.assertAlmostEqual(unit["src_out_s"], 2.5)

    def test_trim_tail_blocked_by_next_unit(self) -> None:
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U1", "edge": "tail", "to": 9.0})
        self.assertAlmostEqual(_units(docs)["U1"]["dur"], 2.0)

    def test_trim_never_shorter_than_one_frame(self) -> None:
        docs, _, _ = self._apply({"op": "trim", "unit_id": "U4", "edge": "tail", "to": 8.0})
        self.assertAlmostEqual(_units(docs)["U4"]["dur"], 1 / 24, places=6)

    def test_trim_unknown_unit(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            self._apply({"op": "trim", "unit_id": "U999", "edge": "tail", "to": 1})
        self.assertEqual(ctx.exception.status, 404)


class SplitCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_split_keeps_source_continuous(self) -> None:
        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "split", "unit_id": "U3", "at": 5.0}, 24.0
        )
        units = _units(docs)
        left, right = units["U3"], units[summary["right"]]
        self.assertAlmostEqual(left["dur"], 1.0)
        self.assertAlmostEqual(left["src_in_s"], 9.0)
        self.assertAlmostEqual(left["src_out_s"], 10.0)
        self.assertAlmostEqual(right["t0"], 5.0)
        self.assertAlmostEqual(right["dur"], 3.0)
        self.assertAlmostEqual(right["src_in_s"], 10.0)
        self.assertAlmostEqual(right["src_out_s"], 13.0)
        self.assertEqual(right["lens_id"], "L2")
        self.assertNotEqual(right["unit_id"], "U3")

    def test_split_rebinds_anchored_events_to_the_side_they_fall_on(self) -> None:
        docs = copy.deepcopy(self.docs)
        docs[edit.A01]["events"].append(
            {"event_id": "N2", "at": "U3", "offset_s": 2.0, "dur": 1.0, "text": "后半段旁白"}
        )
        docs, summary, _ = edit.apply_command(docs, {"op": "split", "unit_id": "U3", "at": 5.0}, 24.0)
        kfn = {e["event_id"]: e for e in docs[edit.B4]["kfn"]}
        trn = docs[edit.B4]["trn"][0]
        n2 = {e["event_id"]: e for e in docs[edit.A01]["events"]}["N2"]
        # K2 用显式 t=5.5，不参与改绑
        self.assertEqual(kfn["K2"]["t"], 5.5)
        self.assertEqual(kfn["K2"]["at"], "U3")
        # T1/F1 锚在 U3 起点（old_t=4），留在左段
        self.assertEqual(trn["at"], "U3")
        self.assertEqual(trn.get("offset_s", 0.0), 0.0)
        # N2 的 old_t = 4 + 2 = 6 → 右段 offset = 6 - 5 = 1
        self.assertEqual(n2["at"], summary["right"])
        self.assertAlmostEqual(n2["offset_s"], 1.0)

    def test_split_too_close_to_edge(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(self.docs, {"op": "split", "unit_id": "U3", "at": 4.0}, 24.0)
        self.assertEqual(ctx.exception.code, "E_SPLIT_TOO_CLOSE")


class RippleCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_ripple_delete_shifts_later_units(self) -> None:
        docs, _, _ = edit.apply_command(self.docs, {"op": "ripple_delete", "unit_id": "U2"}, 24.0)
        units = _units(docs)
        self.assertNotIn("U2", units)
        self.assertAlmostEqual(units["U3"]["t0"], 2.0)
        self.assertAlmostEqual(units["U4"]["t0"], 6.0)

    def test_ripple_delete_shrinks_bgm_and_keeps_invariant(self) -> None:
        docs, _, _ = edit.apply_command(self.docs, {"op": "ripple_delete", "unit_id": "U2"}, 24.0)
        bgm = docs[edit.A02]["events"][0]
        self.assertAlmostEqual(bgm["t0"], 0.0)
        self.assertAlmostEqual(bgm["dur"], 6.0)
        self.assertAlmostEqual(bgm["in_s"], 4.0)
        self.assertAlmostEqual(bgm["out_s"] - bgm["in_s"], bgm["dur"])

    def test_ripple_delete_loses_anchor_of_removed_unit(self) -> None:
        docs, _, _ = edit.apply_command(self.docs, {"op": "ripple_delete", "unit_id": "U1"}, 24.0)
        n1 = docs[edit.A01]["events"][0]
        self.assertTrue(n1.get("anchor_lost"))
        self.assertTrue(n1.get("needs_review"))

    def test_removing_the_last_unit_is_refused(self) -> None:
        docs = copy.deepcopy(self.docs)
        docs[edit.V01]["units"] = [docs[edit.V01]["units"][0]]
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(docs, {"op": "ripple_delete", "unit_id": "U1"}, 24.0)
        self.assertEqual(ctx.exception.code, "E_EMPTY_TIMELINE")

    def test_remove_range_cuts_both_ends_and_closes_gap(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "remove_range", "start": 1.0, "end": 3.0}, 24.0
        )
        spans = sorted((round(u["t0"], 6), round(u["dur"], 6)) for u in docs[edit.V01]["units"])
        # U1 切出 [0,1]；U2 的 [2,3] 被删、[3,4] 落到 1；U3/U4 各左移 2s
        self.assertEqual([s[0] for s in spans], [0.0, 1.0, 2.0, 6.0])
        self.assertEqual([s[1] for s in spans], [1.0, 1.0, 4.0, 4.0])

    def test_remove_range_refuses_too_short(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(self.docs, {"op": "remove_range", "start": 1.0, "end": 1.01}, 24.0)
        self.assertEqual(ctx.exception.code, "E_BAD_RANGE")

    def test_overhanging_anchor_follows_shift_without_warning(self) -> None:
        # 数据里常有"旁白拖到镜头之外"的锚点：编辑前就超出段尾，不该被当成被裁掉。
        docs = copy.deepcopy(self.docs)
        docs[edit.A01]["events"].append(
            {"event_id": "N9", "at": "U2", "offset_s": 3.0, "dur": 1.0, "text": "拖尾旁白"}
        )
        docs2, _, warnings = edit.apply_command(docs, {"op": "ripple_delete", "unit_id": "U1"}, 24.0)
        n9 = {e["event_id"]: e for e in docs2[edit.A01]["events"]}["N9"]
        unit = {u["unit_id"]: u for u in docs2[edit.V01]["units"]}["U2"]
        self.assertEqual(n9.get("offset_s"), 3.0)
        self.assertFalse(n9.get("needs_review"))
        self.assertAlmostEqual(unit["t0"] + n9["offset_s"], 3.0)  # 原 2+3=5，整段左移 2s 后 3.0
        self.assertFalse([w for w in warnings if w.get("ref") == "N9"])


class MoveCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_move_overwrites_neighbours(self) -> None:
        docs, _, _ = edit.apply_command(self.docs, {"op": "move", "unit_id": "U3", "to": 1.0}, 24.0)
        units = _units(docs)
        self.assertAlmostEqual(units["U1"]["dur"], 1.0)   # 尾被裁
        self.assertNotIn("U2", units)                      # 整段被覆盖
        self.assertAlmostEqual(units["U3"]["t0"], 1.0)
        self.assertAlmostEqual(units["U4"]["t0"], 8.0)

    def test_move_overwritten_unit_loses_anchor(self) -> None:
        docs = copy.deepcopy(self.docs)
        docs[edit.B4]["kfn"].append({"event_id": "K9", "at": "U2", "kind": "hold"})
        docs2, _, warnings = edit.apply_command(docs, {"op": "move", "unit_id": "U3", "to": 1.0}, 24.0)
        k9 = {e["event_id"]: e for e in docs2[edit.B4]["kfn"]}["K9"]
        self.assertTrue(k9.get("anchor_lost"))
        self.assertTrue(any(w["code"] == "ANCHOR_LOST" for w in warnings))

    def test_move_negative_rejected(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(self.docs, {"op": "move", "unit_id": "U3", "to": -1}, 24.0)
        self.assertEqual(ctx.exception.code, "E_NEGATIVE_TIME")


class ProtocolCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = H.make_project(self.root)
        H.use_data_root(self.root)
        self.docs = _docs(self.base)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_restore_rejects_forbidden_files(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs,
                {"op": "restore", "documents": {edit.V01: self.docs[edit.V01], "ledger.json": {"events": []}}},
                24.0,
            )
        self.assertEqual(ctx.exception.code, "E_FORBIDDEN_FILE")

    def test_restore_rejects_overlapping_units(self) -> None:
        units = copy.deepcopy(self.docs[edit.V01]["units"])
        units[1]["t0"] = units[0]["t0"] + 0.5
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(
                self.docs, {"op": "restore", "documents": {edit.V01: {"units": units}}}, 24.0
            )
        self.assertEqual(ctx.exception.code, "E_BAD_DOC")

    def test_write_bumps_revision_and_keeps_state_ledger_untouched(self) -> None:
        before_state = (self.base / "state.json").read_bytes()
        before_ledger = (self.base / "ledger.json").read_bytes()
        before_rev = edit.revision_of(self.base)

        docs, summary, _ = edit.apply_command(
            self.docs, {"op": "trim", "unit_id": "U1", "edge": "tail", "to": 1.5}, 24.0
        )
        result = edit.write_docs(self.base, docs, expected_revision=before_rev, op="trim", summary=summary)

        self.assertNotEqual(result["revision"], before_rev)
        self.assertIn(edit.V01, result["changed"])
        self.assertEqual(before_state, (self.base / "state.json").read_bytes())
        self.assertEqual(before_ledger, (self.base / "ledger.json").read_bytes())
        self.assertTrue((self.base / "timeline/V01_cuts.json.bak").is_file())
        self.assertTrue((self.base / "timeline/.edit_log.jsonl").is_file())

        # 再写一次同样的内容：不应产生新 revision / 新 mtime
        mtime = (self.base / edit.V01).stat().st_mtime_ns
        again = edit.write_docs(self.base, docs, expected_revision=result["revision"], op="trim")
        self.assertEqual(again["changed"], [])
        self.assertEqual(again["revision"], result["revision"])
        self.assertEqual(mtime, (self.base / edit.V01).stat().st_mtime_ns)

    def test_stale_revision_is_refused(self) -> None:
        with self.assertRaises(edit.EditError) as ctx:
            edit.write_docs(self.base, self.docs, expected_revision="deadbeefdeadbeef")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "E_REVISION")

    def test_restore_is_byte_identical_after_editing(self) -> None:
        """改完再撤销要回到"不再重写文件"的状态（前端 JSON 会把 11.0 变成 11）。"""
        original = (self.base / edit.V01).read_bytes()
        before = edit.load_docs(self.base)
        docs, summary, _ = edit.apply_command(before, {"op": "split", "unit_id": "U3", "at": 5.0}, 24.0)
        edit.write_docs(self.base, docs, op="split", summary=summary)
        self.assertNotEqual(original, (self.base / edit.V01).read_bytes())

        def intify(value):
            if isinstance(value, float) and value.is_integer():
                return int(value)
            if isinstance(value, dict):
                return {key: intify(item) for key, item in value.items()}
            if isinstance(value, list):
                return [intify(item) for item in value]
            return value

        restored, _, _ = edit.apply_command(docs, {"op": "restore", "documents": intify(before)}, 24.0)
        result = edit.write_docs(self.base, restored, op="restore")
        self.assertEqual(result["changed"], [edit.V01])
        self.assertEqual(edit.load_docs(self.base)[edit.V01], before[edit.V01])

        # 再撤销一次就是纯 no-op：语义相同 → 不写盘，mtime 不动
        again, _, _ = edit.apply_command(restored, {"op": "restore", "documents": intify(before)}, 24.0)
        mtime = (self.base / edit.V01).stat().st_mtime_ns
        self.assertEqual(edit.write_docs(self.base, again, op="restore")["changed"], [])
        self.assertEqual(mtime, (self.base / edit.V01).stat().st_mtime_ns)

    def test_timeline_reflects_edit_and_keeps_read_only_view(self) -> None:
        docs, _, _ = edit.apply_command(
            self.docs, {"op": "ripple_delete", "unit_id": "U2"}, 24.0
        )
        edit.write_docs(self.base, docs, op="ripple_delete")
        data = timeline.build_timeline("t1")
        self.assertTrue(data["read_only"])
        self.assertEqual(data["counts"]["v01"], 3)
        self.assertAlmostEqual(data["tracks"]["v01"][1]["t0"], 2.0)
        # project.json 显式给了 duration_s=12，读端以它为真源（不因编辑改写项目元信息）
        self.assertAlmostEqual(data["duration_s"], 12.0)


if __name__ == "__main__":
    unittest.main()
