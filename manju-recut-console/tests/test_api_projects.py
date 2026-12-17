# -*- coding: utf-8 -*-
"""项目打开相关 HTTP 契约：open/list/current/close + 时间轴按目录 + 400 错误码。"""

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

FIXTURE = H.ROOT / "tests/fixtures/demo_EP01"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ProjectApiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.state_dir = H.temp_dir("recut-api-projects-")
        os.environ["RECUT_STATE_DIR"] = str(cls.state_dir)
        os.environ["RECUT_DATA_ROOT"] = str(H.ROOT / "data")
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
        for key in ("RECUT_STATE_DIR", "RECUT_DATA_ROOT", "RECUT_TELA_BASE", "RECUT_TELA_DISCOVER"):
            os.environ.pop(key, None)

    def setUp(self) -> None:
        self.request("/api/projects/close", method="POST", body={})

    def request(self, path: str, method: str = "GET", body: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        payload = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        ctype = resp.getheader("Content-Type", "")
        data = json.loads(raw.decode("utf-8")) if "json" in ctype else raw.decode("utf-8", "replace")
        return resp.status, data

    def _open_fixture(self) -> dict:
        status, data = self.request("/api/projects/open", method="POST", body={"path": str(FIXTURE)})
        self.assertEqual(status, 200, data)
        return data["project"]

    def test_projects_lists_demo_and_current(self) -> None:
        status, data = self.request("/api/projects")
        self.assertEqual(status, 200)
        ids = [item["project_id"] for item in data["projects"]]
        self.assertIn("demo", ids)
        self.assertIsNone(data["current"])
        self.assertTrue(data["registry"].endswith("projects.json"))

    def test_open_fixture_then_timeline_187_154(self) -> None:
        project = self._open_fixture()
        self.assertEqual(project["title"], "DEMO_EP01")
        self.assertEqual(project["kind"], "opened")

        status, data = self.request(f"/api/timeline?project={project['project_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(data["counts"]["v01"], 187)
        self.assertEqual(data["counts"]["slots_total"], 154)
        self.assertEqual(data["contract"]["mode"], "ten")
        self.assertEqual(data["project_id"], project["project_id"])
        self.assertTrue(data["read_only"])

    def test_open_does_not_return_file_contents(self) -> None:
        status, data = self.request("/api/projects/open", method="POST", body={"path": str(FIXTURE)})
        self.assertEqual(status, 200)
        self.assertNotIn("docs", data)
        self.assertNotIn("v01", data)
        self.assertNotIn("events", data)
        self.assertEqual(sorted(data["project"]["tracks"])[0], "A01")

    def test_current_after_open(self) -> None:
        project = self._open_fixture()
        status, data = self.request("/api/projects/current")
        self.assertEqual(status, 200)
        self.assertEqual(data["current"], project["project_id"])
        self.assertTrue(data["project"]["valid"])

        status, listing = self.request("/api/projects")
        self.assertEqual(listing["current"], project["project_id"])
        opened = [item for item in listing["projects"] if item["project_id"] == project["project_id"]][0]
        self.assertTrue(opened["current"])

    def test_close_clears_current_and_timeline_404(self) -> None:
        project = self._open_fixture()
        status, data = self.request("/api/projects/close", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(data["closed"], project["project_id"])

        status, data = self.request("/api/projects/current")
        self.assertIsNone(data["project"])

        status, data = self.request(f"/api/timeline?project={project['project_id']}")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])

    def test_open_rejects_relative_path(self) -> None:
        status, data = self.request("/api/projects/open", method="POST", body={"path": "relative/dir"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_PROJECT_PATH_RELATIVE")

    def test_open_rejects_missing_path(self) -> None:
        status, data = self.request(
            "/api/projects/open", method="POST", body={"path": str(self.state_dir / "nope")}
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_PROJECT_NOT_FOUND")

    def test_open_rejects_file(self) -> None:
        status, data = self.request(
            "/api/projects/open", method="POST", body={"path": str(FIXTURE / "V01_视频轨.json")}
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_PROJECT_NOT_DIR")

    def test_open_rejects_dir_without_tracks(self) -> None:
        empty = H.temp_dir("recut-api-empty-")
        status, data = self.request("/api/projects/open", method="POST", body={"path": str(empty)})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_PROJECT_NO_TRACKS")

    def test_open_rejects_bad_body(self) -> None:
        status, data = self.request("/api/projects/open", method="POST", body={})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_PROJECT_PATH_REQUIRED")

    def test_open_is_post_only(self) -> None:
        status, _ = self.request("/api/projects/open?path=/tmp")
        self.assertEqual(status, 404)

    def test_timeline_rejects_path_traversal_project_id(self) -> None:
        status, data = self.request("/api/timeline?project=../../etc/passwd")
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_timeline_unknown_project_404(self) -> None:
        status, data = self.request("/api/timeline?project=pffffffffffff")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])


if __name__ == "__main__":
    unittest.main()
