# -*- coding: utf-8 -*-
"""十轨 ↔ 6 文件契约适配层（docs/CONTRACT_ADAPTER.md 的可执行断言）。"""

from __future__ import annotations

import copy
import json
import os
import unittest
from pathlib import Path

import _helper as H

from recut import derive, edit, store, timeline


def make_ten_project(root: Path, project_id: str = "real", time_unit: str = "s") -> Path:
    """合成十轨项目：V01/KFN/TRN/FX/FLT/A01/A02/A03/A04/SUB 十轨齐全。"""
    base = root / project_id
    (base / "timeline").mkdir(parents=True, exist_ok=True)
    scale = 1000.0 if time_unit == "ms" else 1.0
    (base / "project.json").write_text(
        json.dumps(
            {
                "project_id": project_id,
                "title": "真实十轨样本",
                "episode": "EP01",
                "fps": 24,
                "duration_s": 9.0,
                "time_unit": time_unit,
                "acts": [
                    {"act_id": "A1", "name": "开场", "role": "cold_open", "t0": 0.0, "dur": 4.0},
                    {"act_id": "A2", "name": "推进", "role": "setup", "t0": 4.0, "dur": 5.0},
                ],
                "engine_meta": {"source": "manju-recut"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/V01_cuts.json").write_text(
        json.dumps(
            {
                "version": 1,
                "units": [
                    {
                        "id": "C001",
                        "lens": "L001",
                        "src": "src/EP01.mp4",
                        "src_t0": 11.0 * scale,
                        "src_dur": 4.0 * scale,
                        "dur": 4.0 * scale,
                        "t0": 0.0,
                        "speed": 1.0,
                        "jitter": 0.02,
                        "trimmed": True,
                        "project_flag": "keep-me",
                    },
                    {
                        "id": "C002",
                        "lens": "L002",
                        "src": "src/EP01.mp4",
                        "src_t0": 20.0 * scale,
                        "src_dur": 5.0 * scale,
                        "dur": 5.0 * scale,
                        "t0": 4.0 * scale,
                        "speed": 1.0,
                        "jitter": 0.0,
                        "trimmed": False,
                        "crop": {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/B4_events.json").write_text(
        json.dumps(
            {
                "beat_index": [{"act_id": "A1", "name": "开场", "t0": 0.0, "dur": 4.0}],
                "kfn": [
                    {
                        "id": "K001",
                        "lens": "L001",
                        "t": 0.0,
                        "attr": "scale",
                        "from": 1.0,
                        "to": 1.12,
                        "ease": "easeOut",
                    },
                    {"id": "K002", "lens": "L001", "t": 2.0, "attr": "rotation", "from": 0.0, "to": 3.0},
                    {"id": "K003", "lens": "L002", "t": 3.0, "kind": "hold"},
                    {"id": "K004", "lens": "L002", "t": 3.5, "attr": "opacity", "from": 1.0, "to": 0.0},
                ],
                "trn": [
                    {"id": "T001", "at": "C001", "type": "crossfade", "dur": 0.5},
                    {"id": "T002", "at": "C002", "type": "cut", "dur": 0.0},
                ],
                "fx": [{"id": "F001", "at": "C001", "type": "card", "card": "档案卡", "dur": 2.5}],
                "flt": [{"id": "FL001", "at": "C002", "type": "color", "name": "冷暖对切"}],
                "unknown_top": "keep",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/A01_narration.json").write_text(
        json.dumps(
            {
                "track": "A01",
                "engine": "tts",
                "voice_id": "zh-CN-Xiaoxiao",
                "rate": 1.1,
                "events": [
                    {
                        "id": "N001",
                        "at": "C001",
                        "offset": 0.5 * scale,
                        "dur": 2.0 * scale,
                        "text": "她推开门的时候，屋里没有开灯。",
                        "voice_id": "zh-CN-Yunxi",
                        "rate": 1.05,
                        "words": [{"w": "她", "t0": 0.5 * scale, "t1": 0.7 * scale}],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/A02_bgm.json").write_text(
        json.dumps(
            {
                "schema": "a02.v2",
                "events": [
                    {
                        "id": "B001",
                        "src": "assets/bgm/bed_a.wav",
                        "track_key": "bed_a",
                        "in_s": 1.0 * scale,
                        "out_s": 5.0 * scale,
                        "t0": 0.0,
                        "dur": 4.0 * scale,
                        "gain": 0.3,
                        "fade_out_s": 1.5 * scale,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/A03_sfx.json").write_text(
        json.dumps(
            {
                "track": "A03",
                "events": [
                    {"id": "S001", "at": "C001", "type": "ambience", "origin": "source", "dur": 3.0 * scale}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/A04_beat_sfx.json").write_text(
        json.dumps(
            {
                "track": "A04",
                "events": [
                    {"id": "A001", "visual_t": 2.0 * scale, "onset_t": 1.9 * scale, "type": "hit"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "timeline/SUB_subtitles.json").write_text(
        json.dumps(
            {
                "track": "SUB",
                "events": [
                    {
                        "id": "SUB001",
                        "start": 0.5 * scale,
                        "dur": 1.5 * scale,
                        "text": "她推开门。",
                        "speaker": "旁白",
                        "words": [{"w": "她", "t0": 0.5 * scale, "t1": 0.7 * scale}],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (base / "state.json").write_text('{"GEN": {"by_lens": {"L001": {"selected_cat": "VID"}}}}', encoding="utf-8")
    (base / "ledger.json").write_text('{"events": [{"event_id": "E1", "cat": "VID", "lens_id": "L001"}]}', encoding="utf-8")
    return base


class DeriveCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = make_ten_project(self.root)

    def test_v01_field_mapping_and_unknown(self) -> None:
        result = derive.to_six_files(self.base)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "ten")
        units = result["docs"][derive.V01]["units"]
        first = units[0]
        self.assertEqual(first["unit_id"], "C001")
        self.assertEqual(first["lens_id"], "L001")
        self.assertEqual(first["src_in_s"], 11.0)
        self.assertEqual(first["src_out_s"], 15.0)
        self.assertEqual(first["t0"], 0.0)
        self.assertEqual(first["dur"], 4.0)
        self.assertEqual(first["speed"], 1.0)
        self.assertNotIn("id", first)
        self.assertEqual(first["_unknown"]["jitter"], 0.02)
        self.assertTrue(first["_unknown"]["trimmed"])
        self.assertEqual(first["_unknown"]["project_flag"], "keep-me")
        self.assertEqual(units[1]["crop"], {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0})
        self.assertEqual(result["docs"][derive.V01]["version"], 1)

    def test_all_ten_tracks_map(self) -> None:
        result = derive.to_six_files(self.base)
        b4 = result["docs"][derive.B4]
        self.assertEqual([e["kind"] for e in b4["kfn"]], ["push_in", "shake", "hold"])
        self.assertEqual([e["kind"] for e in b4["trn"]], ["dissolve", "cut"])
        self.assertEqual(b4["fx"][0]["kind"], "card")
        self.assertEqual(b4["flt"][0]["kind"], "color")
        self.assertEqual(b4["beat_index"][0]["act_id"], "A1")
        self.assertEqual(b4["unknown_top"], "keep")
        self.assertEqual(b4["_unmapped"]["kfn"][0]["id"], "K004")

        a01 = result["docs"][derive.A01]
        self.assertEqual(a01["voice_id"], "zh-CN-Xiaoxiao")
        event = a01["events"][0]
        self.assertEqual(event["event_id"], "N001")
        self.assertEqual(event["offset_s"], 0.5)
        self.assertEqual(event["voice_id"], "zh-CN-Yunxi")
        self.assertEqual(event["rate"], 1.05)
        self.assertEqual(event["words"][0]["t1"], 0.7)

        self.assertEqual(result["docs"][derive.A02]["events"][0]["event_id"], "B001")
        self.assertEqual(result["docs"][derive.A03]["events"][0]["kind"], "ambience")
        self.assertEqual(result["docs"][derive.A04]["events"][0]["kind"], "hit")
        sub = result["docs"][derive.SUB]["events"][0]
        self.assertEqual(sub["event_id"], "SUB001")
        self.assertEqual(sub["t0"], 0.5)
        self.assertEqual(sub["dur"], 1.5)
        self.assertEqual(sub["speaker"], "旁白")

    def test_missing_optional_file_is_warning_not_fabricated(self) -> None:
        (self.base / "timeline/A03_sfx.json").unlink()
        result = derive.to_six_files(self.base)
        self.assertNotIn(derive.A03, result["docs"])
        warning = next(w for w in result["warnings"] if w["code"] == "MISSING_FILE" and w["ref"] == "A03")
        self.assertIn("A03_sfx.json", warning["detail"])
        self.assertIn("timeline/A03_sfx.json", result["missing"])

    def test_empty_axis_returns_recut_3005(self) -> None:
        (self.base / "timeline/V01_cuts.json").write_text('{"units": []}', encoding="utf-8")
        with self.assertRaises(derive.ContractError) as ctx:
            derive.to_six_files(self.base)
        self.assertEqual(ctx.exception.code, "RECUT-3005")
        payload = derive.to_six_files(self.base, strict=False)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "RECUT-3005")

    def test_missing_v01_returns_recut_3005(self) -> None:
        (self.base / "timeline/V01_cuts.json").unlink()
        with self.assertRaises(derive.ContractError) as ctx:
            derive.to_six_files(self.base)
        self.assertEqual(ctx.exception.code, "RECUT-3005")
        self.assertIn("MISSING_FILE", [w["code"] for w in ctx.exception.extra.get("warnings", [])])

    def test_roundtrip_is_idempotent(self) -> None:
        first = derive.to_six_files(self.base)["docs"]
        ten = derive.to_ten_tracks(first)["tracks"]
        second = derive.to_six_files(ten)["docs"]
        self.assertEqual(first, second)
        third = derive.to_ten_tracks(second)["tracks"]
        fourth = derive.to_six_files(third)["docs"]
        self.assertEqual(second, fourth)

    def test_unknown_fields_roundtrip_and_projection(self) -> None:
        first = derive.to_six_files(self.base)["docs"]
        ten = derive.to_ten_tracks(first)["tracks"]
        v01 = {u["id"]: u for u in ten["V01"]["units"]}
        self.assertEqual(v01["C001"]["jitter"], 0.02)
        self.assertTrue(v01["C001"]["trimmed"])
        self.assertEqual(v01["C001"]["project_flag"], "keep-me")
        self.assertEqual(ten["B4"]["kfn"][0]["attr"], "scale")
        self.assertEqual(ten["B4"]["kfn"][0]["preset"], "push_in")
        self.assertEqual(ten["B4"]["trn"][0]["type"], "dissolve")
        self.assertEqual(ten["B4"]["kfn"][-1]["id"], "K004")

    def test_derivation_is_read_only(self) -> None:
        before = store.snapshot_mtimes(self.base)
        derive.to_six_files(self.base)
        derive.to_ten_tracks(self.base)
        derive.inspect(self.base)
        self.assertEqual(before, store.snapshot_mtimes(self.base))

    def test_time_unit_ms_normalized_to_seconds(self) -> None:
        ms_root = H.temp_dir()
        ms_base = make_ten_project(ms_root, "real_ms", time_unit="ms")
        result = derive.to_six_files(ms_base)
        unit = result["docs"][derive.V01]["units"][0]
        self.assertEqual(unit["src_in_s"], 11.0)
        self.assertEqual(unit["src_out_s"], 15.0)
        self.assertEqual(unit["dur"], 4.0)
        bgm = result["docs"][derive.A02]["events"][0]
        self.assertEqual(bgm["in_s"], 1.0)
        self.assertEqual(bgm["out_s"], 5.0)
        self.assertEqual(bgm["gain"], 0.3)
        self.assertEqual(bgm["fade_out_s"], 1.5)
        back = derive.to_ten_tracks(result["docs"], time_unit="ms")["tracks"]
        self.assertEqual(back["V01"]["units"][0]["src_t0"], 11000.0)
        self.assertEqual(back["V01"]["units"][0]["src_dur"], 4000.0)


class WriteProjectionCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = make_ten_project(self.root)

    def test_write_only_whitelist_and_bak(self) -> None:
        docs = derive.to_six_files(self.base)["docs"]
        docs[derive.V01]["units"][0]["t0"] = 0.5
        docs[derive.V01]["units"][0]["dur"] = 3.5
        docs[derive.V01]["units"][0]["src_out_s"] = 14.5
        before_state = (self.base / "state.json").read_bytes()
        before_ledger = (self.base / "ledger.json").read_bytes()

        revision = derive.revision_of_source(self.base)
        result = derive.write_projection(self.base, {derive.V01: docs[derive.V01]}, expected_revision=revision)
        self.assertTrue(result["ok"])
        self.assertIn(derive.V01, result["changed"])
        self.assertNotIn(derive.B4, result["changed"])

        unit = json.loads((self.base / "timeline/V01_cuts.json").read_text(encoding="utf-8"))["units"][0]
        self.assertEqual(unit["id"], "C001")
        self.assertEqual(unit["t0"], 0.5)
        self.assertEqual(unit["dur"], 3.5)
        self.assertEqual(unit["src_t0"], 11.0)
        self.assertEqual(unit["src_dur"], 3.5)
        self.assertEqual(unit["jitter"], 0.02)
        self.assertTrue(unit["trimmed"])
        self.assertEqual(unit["project_flag"], "keep-me")
        self.assertNotIn("_unknown", unit)
        self.assertTrue((self.base / "timeline/V01_cuts.json.bak").is_file())
        self.assertEqual(before_state, (self.base / "state.json").read_bytes())
        self.assertEqual(before_ledger, (self.base / "ledger.json").read_bytes())

    def test_revision_mismatch_blocks_write(self) -> None:
        docs = derive.to_six_files(self.base)["docs"]
        with self.assertRaises(derive.ContractError) as ctx:
            derive.write_projection(self.base, {derive.V01: docs[derive.V01]}, expected_revision="stale")
        self.assertEqual(ctx.exception.code, "E_REVISION")
        self.assertEqual(ctx.exception.status, 409)
        self.assertFalse((self.base / "timeline/V01_cuts.json.bak").exists())

    def test_projection_preserves_unmapped_kfn(self) -> None:
        docs = derive.to_six_files(self.base)["docs"]
        docs[derive.B4]["kfn"][0]["kind"] = "shake"
        result = derive.write_projection(self.base, {derive.B4: docs[derive.B4]},
                                         expected_revision=derive.revision_of_source(self.base))
        self.assertIn(derive.B4, result["changed"])
        b4 = json.loads((self.base / "timeline/B4_events.json").read_text(encoding="utf-8"))
        self.assertEqual([e["id"] for e in b4["kfn"]], ["K001", "K002", "K003", "K004"])
        self.assertEqual(b4["kfn"][0]["kind"], "shake")
        self.assertEqual(b4["kfn"][0]["attr"], "scale")
        self.assertEqual(b4["kfn"][3]["attr"], "opacity")


class TimelineIntegrationCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = make_ten_project(self.root)
        H.use_data_root(self.root)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_real_project_directory_timeline_not_empty(self) -> None:
        data = timeline.build_timeline("real")
        self.assertEqual(data["contract"]["mode"], "ten")
        self.assertGreater(data["counts"]["v01"], 0)
        self.assertEqual(data["counts"]["v01"], 2)
        self.assertEqual(data["counts"]["kfn"], 3)
        self.assertEqual(data["counts"]["trn"], 2)
        self.assertEqual(data["counts"]["fx"], 1)
        self.assertEqual(data["counts"]["flt"], 1)
        self.assertEqual(data["counts"]["narration"], 1)
        self.assertEqual(data["counts"]["bgm"], 1)
        self.assertEqual(data["counts"]["sub"], 1)
        self.assertTrue(data["contract"]["has_sub"])
        self.assertNotIn("RECUT-3005", [w["code"] for w in data["warnings"]])

    def test_real_project_edit_roundtrip_keeps_source_fields(self) -> None:
        docs = edit.load_docs(self.base)
        self.assertEqual(set(docs), set(edit.EDITABLE))
        self.assertEqual(docs[edit.V01]["units"][0]["unit_id"], "C001")
        revision = edit.revision_of(self.base)

        new_docs, summary, _ = edit.apply_command(
            docs, {"op": "move", "unit_id": "C001", "to": 1.0}, 24.0
        )
        written = edit.write_docs(self.base, new_docs, expected_revision=revision)
        self.assertIn(edit.V01, written["changed"])
        self.assertNotIn(edit.B4, written["changed"])

        source = json.loads((self.base / "timeline/V01_cuts.json").read_text(encoding="utf-8"))
        self.assertEqual(source["units"][0]["id"], "C001")
        self.assertEqual(source["units"][0]["t0"], 1.0)
        self.assertTrue(source["units"][0]["trimmed"])
        self.assertEqual(source["units"][0]["jitter"], 0.02)
        self.assertEqual(source["units"][0]["project_flag"], "keep-me")
        self.assertTrue((self.base / "timeline/V01_cuts.json.bak").is_file())

    def test_empty_axis_timeline_reports_recut_3005(self) -> None:
        (self.base / "timeline/V01_cuts.json").write_text('{"units": []}', encoding="utf-8")
        data = timeline.build_timeline("real")
        self.assertEqual(data["counts"]["v01"], 0)
        self.assertIn("RECUT-3005", [w["code"] for w in data["warnings"]])


class SpeedUnitCase(unittest.TestCase):
    def test_speed_unit_is_derived_and_edit_is_blocked(self) -> None:
        root = H.temp_dir()
        base = root / "speed"
        (base / "timeline").mkdir(parents=True)
        (base / "project.json").write_text('{"fps": 24, "duration_s": 3.0}', encoding="utf-8")
        (base / "timeline/V01_cuts.json").write_text(
            json.dumps(
                {
                    "units": [
                        {
                            "id": "C001",
                            "lens": "L1",
                            "src": "a.mp4",
                            "src_t0": 10.0,
                            "src_dur": 6.0,
                            "dur": 3.0,
                            "t0": 0.0,
                            "speed": 2.0,
                            "jitter": 0.0,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (base / "timeline/B4_events.json").write_text('{"kfn": [], "trn": [], "fx": [], "flt": []}', encoding="utf-8")
        for name in ("A01_narration", "A02_bgm", "A03_sfx", "A04_beat_sfx"):
            (base / f"timeline/{name}.json").write_text('{"events": []}', encoding="utf-8")

        docs = derive.to_six_files(base)["docs"]
        unit = docs[derive.V01]["units"][0]
        self.assertEqual(unit["speed"], 2.0)
        self.assertEqual(unit["src_out_s"], 16.0)
        self.assertEqual(unit["dur"], 3.0)

        loaded = edit.load_docs(base)
        with self.assertRaises(edit.EditError) as ctx:
            edit.apply_command(loaded, {"op": "move", "unit_id": "C001", "to": 1.0}, 24.0)
        self.assertEqual(ctx.exception.code, "E_SPEED_UNSUPPORTED")


if __name__ == "__main__":
    unittest.main()
