# -*- coding: utf-8 -*-
"""合成同构 EP01 十轨样本的契约适配回归测试。

13 个十轨 JSON + state/ledger 由 tools/make_desensitized_fixtures.py 确定性生成，
固化在 tests/fixtures/demo_EP01/；结构与计数同构，但文本、路径、项目名全部为合成值。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import unittest
from pathlib import Path

import _helper as H

from recut import derive, edit, timeline

DEMO = Path(__file__).resolve().parent / "fixtures" / "demo_EP01"
V01_NAME = "V01_视频轨.json"
KFN_NAME = "KFN_关键帧轨.json"
TRN_NAME = "TRN_转场轨.json"
FX_NAME = "FX_特效轨.json"
STATE_NAME = "state/EP01/_pipeline_state.json"
LEDGER_NAME = "ids/EP01/ledger.json"


def copy_demo(dst: Path) -> Path:
    shutil.copytree(DEMO, dst)
    return dst


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SyntheticSampleMappingCase(unittest.TestCase):
    """只读派生：合成同构 13 个 JSON 的逐轨映射。"""

    def test_v01_synthetic_fields_speed_and_unknown(self) -> None:
        result = derive.to_six_files(DEMO)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "ten")
        self.assertEqual(result["time_unit"], "s")
        self.assertEqual(result["project"]["fps"], 30)
        self.assertAlmostEqual(result["project"]["duration_s"], 240.798, places=3)
        units = result["docs"][derive.V01]["units"]
        self.assertEqual(len(units), 187)
        first = units[0]
        self.assertEqual(first["unit_id"], "V001")
        self.assertEqual(first["lens_id"], "L0003")
        self.assertEqual(first["src_in_s"], 6.9)
        self.assertEqual(first["src_out_s"], 7.406)
        self.assertEqual(first["t0"], 0.0)
        self.assertEqual(first["dur"], 0.527)
        self.assertEqual(first["speed"], 1.0425)
        self.assertIn("demo/media/source.mp4", first["src"])
        self.assertEqual(first["_unknown"]["jitter"], 1.0425)
        self.assertEqual(first["_unknown"]["trimmed"], 0.521)
        self.assertNotIn("crop", first)
        # 原版 speed = dur / src_dur，不是 src_dur / dur。
        self.assertLess(abs((first["src_out_s"] - first["src_in_s"]) - first["dur"] / first["speed"]), 0.002)
        lenses = {unit["lens_id"] for unit in units}
        self.assertEqual(len(lenses), 154)
        self.assertIn("L0154", lenses)

    def test_all_synthetic_tracks_map(self) -> None:
        result = derive.to_six_files(DEMO)
        docs = result["docs"]
        self.assertEqual(len(docs[derive.A01]["events"]), 136)
        self.assertEqual(len(docs[derive.A03]["events"]), 30)
        self.assertEqual(len(docs[derive.A04]["events"]), 14)
        self.assertEqual(len(docs[derive.SUB]["events"]), 136)
        self.assertEqual(len(docs[derive.A02]["events"]), 1)

        a01 = docs[derive.A01]["events"][0]
        self.assertEqual(a01["event_id"], "A001")
        self.assertEqual(a01["t0"], 0.0)
        self.assertEqual(a01["dur"], 1.742)
        self.assertEqual(a01["at"], "V001")
        self.assertEqual(a01["text"], "[line 001]")

        a02 = docs[derive.A02]["events"][0]
        self.assertEqual(a02["event_id"], "B001")
        self.assertEqual(a02["gain"], 0.3)
        self.assertNotIn("in_s", a02)
        self.assertNotIn("out_s", a02)
        raw_a02 = derive.read_source(DEMO)["raw"]["a02"]["events"][0]
        self.assertEqual(raw_a02["volume"], 0.3)

        a03 = docs[derive.A03]["events"][0]
        self.assertEqual(a03["event_id"], "F001")
        self.assertEqual(a03["kind"], "sfx_from_source")
        self.assertEqual(a03["t0"], 43.819)

        a04 = docs[derive.A04]["events"][0]
        self.assertEqual(a04["event_id"], "K001")
        self.assertEqual(a04["sfx_id"], "S0004")
        self.assertEqual(a04["class"], "whoosh")

        sub = docs[derive.SUB]["events"][0]
        self.assertEqual(sub["event_id"], "S001")
        self.assertEqual(sub["t0"], 0.0)
        self.assertEqual(sub["dur"], 1.742)

        b4 = docs[derive.B4]
        self.assertEqual(len(b4["kfn"]), 58)
        self.assertEqual(len(b4["trn"]), 21)
        self.assertEqual(len(b4["fx"]), 2)
        self.assertEqual(b4["flt"], [])
        self.assertEqual([e["id"] for e in b4["_unmapped"]["kfn"]], ["K002", "K004"])
        self.assertEqual({e["kind"] for e in b4["trn"]}, {"cut"})
        self.assertEqual(b4["fx"][0]["kind"], "card")
        self.assertEqual(b4["fx"][0]["t0"], 55.261)

        # CARD_卡片轨 与 FX_特效轨 内容一致，作为别名接入，不产生重复事件。
        self.assertEqual(len(docs[derive.B4]["fx"]), 2)
        self.assertFalse(any(w["code"] == "DUPLICATE_TRACK" for w in result["warnings"]))
        self.assertFalse(any(w["code"] == "UNSUPPORTED_TRACK" for w in result["warnings"]))
        self.assertIn("TXT", derive.read_source(DEMO)["files"])

    def test_synthetic_kfn_props_and_trn_type(self) -> None:
        docs = derive.to_six_files(DEMO)["docs"]
        kfn = docs[derive.B4]["kfn"]
        by_id = {event["event_id"]: event for event in kfn}
        self.assertEqual(by_id["K001"]["kind"], "shake")          # overlay.x 位置关键帧
        self.assertEqual(by_id["K001"]["_unknown"]["prop"], "overlay.x")
        self.assertEqual(len(by_id["K001"]["_unknown"]["keys"]), 2)
        zoom = next(e for e in kfn if e["_unknown"].get("prop") == "crop.zoom")
        self.assertEqual(zoom["kind"], "push_in")
        self.assertEqual({e["kind"] for e in kfn if e.get("kind")}, {"push_in", "shake"})
        alpha = {e["id"]: e for e in docs[derive.B4]["_unmapped"]["kfn"]}
        self.assertEqual(alpha["K002"]["prop"], "alpha")

        trn = docs[derive.B4]["trn"]
        self.assertTrue(all(e["kind"] == "cut" and e["dur"] == 0 for e in trn))
        self.assertEqual(trn[0]["_unknown"]["_source_dur"], 0.033)

    def test_synthetic_roundtrip_is_idempotent(self) -> None:
        first = derive.to_six_files(DEMO)["docs"]
        ten = derive.to_ten_tracks(first)["tracks"]
        second = derive.to_six_files(ten)["docs"]
        self.assertEqual(first, second)
        self.assertEqual(derive.to_six_files(derive.to_ten_tracks(second)["tracks"])["docs"], second)

    def test_synthetic_derivation_is_read_only(self) -> None:
        before = {path: path.stat().st_mtime_ns for path in DEMO.rglob("*") if path.is_file()}
        derive.to_six_files(DEMO)
        derive.to_ten_tracks(DEMO)
        derive.inspect(DEMO)
        after = {path: path.stat().st_mtime_ns for path in DEMO.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_missing_fixture_file_is_warning_not_fabricated(self) -> None:
        base = copy_demo(H.temp_dir() / "EP01")
        (base / "A03_SFX.json").unlink()
        result = derive.to_six_files(base)
        self.assertNotIn(derive.A03, result["docs"])
        warning = next(w for w in result["warnings"] if w["code"] == "MISSING_FILE" and w["ref"] == "A03")
        self.assertIn("A03_SFX.json", warning["detail"])
        self.assertTrue(any("A03" in path for path in result["missing"]))

    def test_empty_axis_returns_recut_3005(self) -> None:
        base = copy_demo(H.temp_dir() / "EP01")
        (base / V01_NAME).write_text('{"track": "V01_视频轨.json", "events": []}', encoding="utf-8")
        with self.assertRaises(derive.ContractError) as ctx:
            derive.to_six_files(base)
        self.assertEqual(ctx.exception.code, "RECUT-3005")
        payload = derive.to_six_files(base, strict=False)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "RECUT-3005")


class SyntheticWritebackCase(unittest.TestCase):
    def setUp(self) -> None:
        self.base = copy_demo(H.temp_dir() / "EP01")

    def test_v01_writeback_whitelist_bak_and_sidecars(self) -> None:
        before_state, before_ledger = sha(self.base / STATE_NAME), sha(self.base / LEDGER_NAME)
        docs = derive.to_six_files(self.base)["docs"]
        unit = docs[derive.V01]["units"][0]
        unit["t0"] = 0.0
        unit["dur"] = 0.5
        unit["src_out_s"] = 7.4
        result = derive.write_projection(
            self.base, {derive.V01: docs[derive.V01]}, expected_revision=derive.revision_of_source(self.base)
        )
        self.assertEqual(result["changed"], [V01_NAME])
        source = json.loads((self.base / V01_NAME).read_text(encoding="utf-8"))
        self.assertIn("events", source)
        self.assertNotIn("units", source)
        first = source["events"][0]
        self.assertEqual(first["id"], "V001")
        self.assertEqual(first["t0"], 0.0)
        self.assertEqual(first["dur"], 0.5)
        self.assertEqual(first["src_t0"], 6.9)
        self.assertEqual(first["src_dur"], 0.5)
        self.assertEqual(first["speed"], 1.0425)
        self.assertEqual(first["jitter"], 1.0425)
        self.assertEqual(first["trimmed"], 0.521)
        self.assertTrue((self.base / (V01_NAME + ".bak")).is_file())
        self.assertEqual(before_state, sha(self.base / STATE_NAME))
        self.assertEqual(before_ledger, sha(self.base / LEDGER_NAME))

    def test_b4_writeback_preserves_unmapped_and_source_shape(self) -> None:
        docs = derive.to_six_files(self.base)["docs"]
        docs[derive.B4]["kfn"][0]["kind"] = "push_in"
        result = derive.write_projection(
            self.base, {derive.B4: docs[derive.B4]}, expected_revision=derive.revision_of_source(self.base)
        )
        self.assertIn(KFN_NAME, result["changed"])
        kfn = json.loads((self.base / KFN_NAME).read_text(encoding="utf-8"))
        self.assertIn("events", kfn)
        self.assertNotIn("kfn", kfn)
        self.assertEqual(len(kfn["events"]), 60)
        first = kfn["events"][0]
        self.assertEqual(first["kind"], "push_in")
        self.assertEqual(first["preset"], "push_in")
        self.assertEqual(first["prop"], "overlay.x")
        self.assertEqual(len(first["keys"]), 2)
        alpha = next(e for e in kfn["events"] if e["id"] == "K002")
        self.assertEqual(alpha["prop"], "alpha")
        trn = json.loads((self.base / TRN_NAME).read_text(encoding="utf-8"))["events"]
        self.assertEqual(trn[0]["type"], "cut")
        self.assertEqual(trn[0]["dur"], 0.033)
        self.assertTrue((self.base / (KFN_NAME + ".bak")).is_file())

    def test_edit_write_only_changed_b4_array(self) -> None:
        docs = edit.load_docs(self.base)
        docs[edit.B4]["kfn"][0]["kind"] = "push_in"
        result = edit.write_docs(self.base, docs, expected_revision=edit.revision_of(self.base))
        self.assertEqual(result["changed"], [KFN_NAME])
        self.assertTrue((self.base / (KFN_NAME + ".bak")).is_file())
        self.assertFalse((self.base / (TRN_NAME + ".bak")).exists())

    def test_revision_mismatch_blocks_write(self) -> None:
        docs = derive.to_six_files(self.base)["docs"]
        with self.assertRaises(derive.ContractError) as ctx:
            derive.write_projection(self.base, {derive.V01: docs[derive.V01]}, expected_revision="stale")
        self.assertEqual(ctx.exception.code, "E_REVISION")
        self.assertFalse((self.base / (V01_NAME + ".bak")).exists())


class SyntheticTimelineCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = H.temp_dir()
        self.base = copy_demo(self.root / "EP01")
        H.use_data_root(self.root)
        self.before_state = sha(self.base / STATE_NAME)
        self.before_ledger = sha(self.base / LEDGER_NAME)

    def tearDown(self) -> None:
        os.environ.pop("RECUT_DATA_ROOT", None)

    def test_synthetic_project_v01_not_empty_and_154_slots(self) -> None:
        data = timeline.build_timeline("EP01")
        self.assertEqual(data["contract"]["mode"], "ten")
        self.assertTrue(data["contract"]["has_sub"])
        self.assertEqual(data["contract"]["missing"], [])
        self.assertEqual(data["counts"]["v01"], 187)
        self.assertEqual(data["counts"]["slots_total"], 154)
        self.assertEqual(data["counts"]["kfn"], 58)
        self.assertEqual(data["counts"]["trn"], 21)
        self.assertEqual(data["counts"]["fx"], 2)
        self.assertEqual(data["counts"]["flt"], 0)
        self.assertEqual(data["counts"]["narration"], 136)
        self.assertEqual(data["counts"]["bgm"], 1)
        self.assertEqual(data["counts"]["beat_sfx"], 14)
        self.assertEqual(data["counts"]["sub"], 136)
        codes = {w["code"] for w in data["warnings"]}
        self.assertNotIn("RECUT-3005", codes)
        self.assertIn("UNMAPPED_EVENT", codes)
        self.assertIn("BGM_NO_IN_POINT", codes)
        self.assertEqual(self.before_state, sha(self.base / STATE_NAME))
        self.assertEqual(self.before_ledger, sha(self.base / LEDGER_NAME))

    def test_edit_kernel_fixture_gaps(self) -> None:
        docs = edit.load_docs(self.base)
        self.assertEqual(set(docs), set(edit.EDITABLE))
        self.assertEqual(len(docs[edit.V01]["units"]), 187)
        # 合成样本 V01 全部 speed≠1；现有 1x 算子明确拒绝，避免算错源入点。
        with self.assertRaises(edit.EditError) as speed_ctx:
            edit.apply_command(docs, {"op": "move", "unit_id": "V001", "to": 1.0}, 30.0)
        self.assertEqual(speed_ctx.exception.code, "E_SPEED_UNSUPPORTED")
        # 即使绕过 speed 闸门，合成 V045=0.027s / V111=0.029s 仍小于 1/30s。
        with self.assertRaises(edit.EditError) as ctx:
            edit.validate_docs(docs, 30.0)
        self.assertEqual(ctx.exception.code, "E_BAD_DOC")
        self.assertIn("V045", ctx.exception.message)

    def test_edit_noop_does_not_write(self) -> None:
        docs = edit.load_docs(self.base)
        result = edit.write_docs(self.base, docs, expected_revision=edit.revision_of(self.base))
        self.assertEqual(result["changed"], [])
        self.assertFalse((self.base / (V01_NAME + ".bak")).exists())
        self.assertEqual(self.before_ledger, sha(self.base / LEDGER_NAME))


class AuditSnapshotCase(unittest.TestCase):
    def test_fixture_shape(self) -> None:
        self.assertEqual(len(list(DEMO.glob("*.json"))), 13)
        v01 = json.loads((DEMO / V01_NAME).read_text(encoding="utf-8"))["events"]
        self.assertEqual(len(v01), 187)
        self.assertEqual(len({event["lens"] for event in v01}), 154)
        state = json.loads((DEMO / STATE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(state["B3"]["shots"], 154)
        ledger = json.loads((DEMO / LEDGER_NAME).read_text(encoding="utf-8"))
        self.assertEqual(len(ledger["rows"]), 537)
        report = (DEMO / "PUSH_REPORT.md").read_text(encoding="utf-8")
        decisions = re.findall(r"^\d+\.\s", report, flags=re.M)
        self.assertEqual(len(decisions), 5)


if __name__ == "__main__":
    unittest.main()
