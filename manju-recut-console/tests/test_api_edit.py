# -*- coding: utf-8 -*-
"""写回通道的 HTTP 契约：revision 闸门、白名单、只读边界（docs/EDIT_PROTOCOL.md §5）。"""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import unittest
from pathlib import Path

import _helper as H

import console_server
from recut import edit


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ApiEditCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = H.temp_dir()
        cls.base = H.make_project(cls.root)
        os.environ["RECUT_DATA_ROOT"] = str(cls.root)
        os.environ["RECUT_TELA_BASE"] = "http://127.0.0.1:9"
        os.environ["RECUT_TELA_DISCOVER"] = "0"
        cls.port = _free_port()
        cls.server = console_server.serve("127.0.0.1", cls.port)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        os.environ.pop("RECUT_DATA_ROOT", None)
        os.environ.pop("RECUT_TELA_BASE", None)
        os.environ.pop("RECUT_TELA_DISCOVER", None)

    def request(self, path: str, method: str = "GET", body: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        payload = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, json.loads(raw.decode("utf-8"))

    def revision(self) -> str:
        status, data = self.request("/api/timeline?project=t1")
        self.assertEqual(status, 200)
        return data["revision"]

    def apply(self, command: dict, revision: str | None = None):
        return self.request(
            "/api/timeline/apply?project=t1",
            "POST",
            {"base_revision": revision if revision is not None else self.revision(), "command": command},
        )

    def mtimes(self) -> dict:
        return {
            str(path.relative_to(self.base)): path.stat().st_mtime_ns
            for path in sorted(self.base.rglob("*.json"))
            if path.is_file()
        }

    def test_get_timeline_exposes_edit_capability_without_writing(self) -> None:
        before = self.mtimes()
        status, data = self.request("/api/timeline?project=t1")
        self.assertEqual(status, 200)
        self.assertTrue(data["read_only"])
        self.assertTrue(data["revision"])
        self.assertEqual(data["edit"]["tracks"], ["v01", "bgm", "kfn", "trn"])
        self.assertIn("update_bgm", data["edit"]["ops"])
        self.assertIn(edit.V01, data["docs"])
        self.assertEqual(before, self.mtimes())

    def test_apply_event_edits_write_only_b4_and_a02(self) -> None:
        state_before = (self.base / "state.json").read_bytes()
        ledger_before = (self.base / "ledger.json").read_bytes()

        status, data = self.apply({"op": "update_kfn", "event_id": "K1", "patch": {"kind": "hold"}})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["changed"], [edit.B4])
        k1 = next(e for e in data["docs"][edit.B4]["kfn"] if e["event_id"] == "K1")
        self.assertEqual(k1["kind"], "hold")

        status, data = self.apply({"op": "trim_bgm", "event_id": "B1", "edge": "head", "to": 1.0})
        self.assertEqual(status, 200, data)
        self.assertIn(edit.A02, data["changed"])
        b1 = data["docs"][edit.A02]["events"][0]
        self.assertAlmostEqual(b1["t0"], 1.0)
        self.assertAlmostEqual(b1["in_s"], 3.0)
        self.assertAlmostEqual(b1["out_s"] - b1["in_s"], b1["dur"])

        self.assertEqual(state_before, (self.base / "state.json").read_bytes())
        self.assertEqual(ledger_before, (self.base / "ledger.json").read_bytes())

    def test_apply_trim_writes_only_whitelisted_file(self) -> None:
        state_before = (self.base / "state.json").read_bytes()
        ledger_before = (self.base / "ledger.json").read_bytes()
        status, data = self.apply({"op": "trim", "unit_id": "U1", "edge": "tail", "to": 1.5})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["changed"], [edit.V01])
        self.assertAlmostEqual(data["timeline"]["tracks"]["v01"][0]["dur"], 1.5)
        self.assertAlmostEqual(data["docs"][edit.V01]["units"][0]["dur"], 1.5)
        self.assertEqual(state_before, (self.base / "state.json").read_bytes())
        self.assertEqual(ledger_before, (self.base / "ledger.json").read_bytes())
        self.assertTrue((self.base / edit.V01).with_name("V01_cuts.json.bak").is_file())

    def test_split_then_restore_round_trips(self) -> None:
        _, first = self.request("/api/timeline?project=t1")
        original = first["docs"]
        status, data = self.apply({"op": "split", "unit_id": "U3", "at": 5.0})
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["docs"][edit.V01]["units"]), 5)

        status, restored = self.request(
            "/api/timeline/apply?project=t1",
            "POST",
            {"base_revision": data["revision"], "command": {"op": "restore", "documents": original}},
        )
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored["docs"][edit.V01], original[edit.V01])
        self.assertEqual(restored["summary"]["op"], "restore")

    def test_stale_revision_is_a_conflict(self) -> None:
        status, data = self.apply({"op": "trim", "unit_id": "U1", "edge": "tail", "to": 1.0}, revision="deadbeefdeadbeef")
        self.assertEqual(status, 409)
        self.assertEqual(data["code"], "E_REVISION")
        self.assertTrue(data["revision"])

    def test_missing_revision_is_rejected(self) -> None:
        status, data = self.request(
            "/api/timeline/apply?project=t1", "POST", {"command": {"op": "split", "unit_id": "U1", "at": 1.0}}
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_NO_REVISION")

    def test_forbidden_documents_are_rejected(self) -> None:
        status, data = self.apply({"op": "restore", "documents": {"state.json": {"GEN": {}}}})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_FORBIDDEN_FILE")

    def test_unknown_unit_is_404(self) -> None:
        status, data = self.apply({"op": "move", "unit_id": "U404", "to": 1.0})
        self.assertEqual(status, 404)
        self.assertEqual(data["code"], "E_NO_UNIT")


if __name__ == "__main__":
    unittest.main()
