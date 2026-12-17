# -*- coding: utf-8 -*-
"""控制台 HTTP 契约：路由、只读性、降级、错误码。"""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import unittest
from pathlib import Path

import _helper as H

from recut import store

import console_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ApiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ["RECUT_DATA_ROOT"] = str(H.ROOT / "data")
        os.environ["RECUT_TELA_BASE"] = "http://127.0.0.1:9"  # 必然拒连 → 降级分支
        os.environ["RECUT_TELA_DISCOVER"] = "0"  # 关端口发现，避免本机真跑着 Tela 时结果漂移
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
        ctype = resp.getheader("Content-Type", "")
        data = json.loads(raw.decode("utf-8")) if "json" in ctype else raw.decode("utf-8", "replace")
        return resp.status, data

    def test_health(self) -> None:
        status, data = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["read_only"])
        self.assertIn(data["deps"]["mode"], ("live", "degrade"))

    def test_projects(self) -> None:
        status, data = self.request("/api/projects")
        self.assertEqual(status, 200)
        self.assertIn("demo", [p["project_id"] for p in data["projects"]])

    def test_timeline(self) -> None:
        status, data = self.request("/api/timeline?project=demo")
        self.assertEqual(status, 200)
        self.assertEqual(data["project_id"], "demo")
        self.assertTrue(data["read_only"])
        self.assertEqual(data["counts"]["slots_total"], 12)
        for track in ("slots", "v01", "kfn", "fx", "trn", "flt", "narration", "bgm", "beat_sfx"):
            self.assertIn(track, data["tracks"])
        codes = {w["code"] for w in data["warnings"]}
        self.assertIn("UNRESOLVED_TIME", codes)
        self.assertIn("BGM_NO_IN_POINT", codes)

    def test_bgm_candidates(self) -> None:
        status, data = self.request("/api/bgm/candidates?project=demo")
        self.assertEqual(status, 200)
        self.assertEqual(data["act_count"], 7)
        for act in data["acts"]:
            self.assertIn("baseline", act)
            self.assertLessEqual(len(act["proposals"]), 3)
            for prop in act["proposals"]:
                self.assertIsNotNone(prop["beat_ref"]["first_beat"])

    def test_sfx_place(self) -> None:
        status, data = self.request("/api/sfx/place?project=demo")
        self.assertEqual(status, 200)
        self.assertEqual(data["track"], "A04")
        self.assertGreater(len(data["events"]), 0)
        self.assertIsNotNone(data["beat_grid"]["first_beat"])
        for ev in data["events"]:
            self.assertIn(ev["route"], ("beat", "free"))
            self.assertLessEqual(ev["onset_t"], ev["visual_t"])

    def test_schema_a02_flags_legacy_segment(self) -> None:
        status, data = self.request("/api/schema/a02?project=demo")
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(data["events"], 3)
        self.assertIn("E_MISSING", [i["code"] for i in data["issues"]])

    def test_unknown_project(self) -> None:
        status, data = self.request("/api/timeline?project=ghost")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])

    def test_bad_project_id(self) -> None:
        status, data = self.request("/api/timeline?project=..%2Fetc")
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_tela_degrade_not_error(self) -> None:
        status, data = self.request("/api/tela/queue")
        self.assertEqual(status, 200)
        self.assertFalse(data["reachable"])
        self.assertEqual(data["degrade"], "DEGRADE_PASS")

    def test_tela_pause_degrade(self) -> None:
        status, data = self.request("/api/tela/pause", method="POST", body={"paused": True})
        self.assertEqual(status, 200)
        self.assertEqual(data["degrade"], "DEGRADE_PASS")

    def test_unknown_post(self) -> None:
        status, _ = self.request("/api/nope", method="POST", body={})
        self.assertEqual(status, 404)

    def test_delete_refused(self) -> None:
        status, data = self.request("/api/timeline", method="DELETE")
        self.assertEqual(status, 405)
        self.assertIn("写接口", data["error"])

    def test_index_served(self) -> None:
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("屏 6", body)

    def test_path_traversal_blocked(self) -> None:
        status, _ = self.request("/../console_server.py")
        self.assertIn(status, (400, 404))

    def test_get_routes_are_read_only(self) -> None:
        base = Path(H.ROOT / "data" / "demo")
        before = store.snapshot_mtimes(base)
        for path in (
            "/api/health",
            "/api/projects",
            "/api/timeline?project=demo",
            "/api/bgm/features?project=demo",
            "/api/bgm/candidates?project=demo",
            "/api/sfx/place?project=demo",
            "/api/sfx/kit",
            "/api/sfx/kit/whoosh-fast-hard",
            "/api/schema/a02?project=demo",
            "/api/tela/queue",
        ):
            self.request(path)
        self.assertEqual(before, store.snapshot_mtimes(base))


if __name__ == "__main__":
    unittest.main()
