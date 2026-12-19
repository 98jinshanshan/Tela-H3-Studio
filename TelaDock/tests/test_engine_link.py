# -*- coding: utf-8 -*-
"""Contract tests for the engine-link plugin (D2 status light)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DOCK_ROOT))

import httpx  # noqa: E402

from dock.config import DockConfig  # noqa: E402
from dock.host import DockHost  # noqa: E402

BASE = "/__dock/api/engine-link"

MANIFEST = {
    "protocol": "tep/1",
    "engine_version": "0.5.3",
    "state": {"ready": True},
    "profiles": [{"id": "std.image.standard@1"}, {"id": "std.video.fl2va@1"}],
    "integrity": {"ok": True, "manifest_sha256": "deadbeef" * 4},
}


class EngineLinkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        # Isolate the plugin registry: set_plugin_enabled() persists enablement,
        # which must never touch the live data/registry.json.
        os.environ["TELA_DOCK_REGISTRY"] = str(root / "registry.json")
        os.environ["TELA_SOCKET_FILE"] = str(root / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(root / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(root / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(root / "tep-jobs.json")

        cfg = DockConfig.load({"port": 17902, "host": "127.0.0.1", "headless": False,
                               "tela_root": str(root / "tela")})
        (root / "tela").mkdir(parents=True)
        self.host = DockHost(cfg)
        self.host.set_plugin_enabled("engine-link", True)
        self.host.set_plugin_enabled("tep-server", True)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"
        self.host.engine.version = "0.5.3"
        self.host.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        self.manifest_up = True
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17902",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.client.aclose()
        await self.host.shutdown()
        for key in ("TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR", "TELA_TEP_ASSET_DIR",
                    "TELA_TEP_JOB_FILE", "TELA_DOCK_REGISTRY"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    @staticmethod
    def _handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/engine/v1/manifest":
            return httpx.Response(200, json=MANIFEST)
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"version": "0.5.3"})
        return httpx.Response(404, json={"detail": f"unmocked {request.url.path}"})

    async def fake_probe(self):
        return 17860, {"version": "0.5.3"}

    # ---------- state ----------
    async def test_state_green_ready_with_protocol(self):
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["light"], "green")
        self.assertFalse(d["degraded"])
        self.assertTrue(d["protocol_available"])
        self.assertEqual(d["protocol"]["protocol"], "tep/1")
        self.assertEqual(d["protocol"]["engine_version"], "0.5.3")
        self.assertTrue(d["protocol"]["ready"])
        self.assertIn("std.image.standard@1", d["protocol"]["profiles"])
        self.assertTrue(d["protocol"]["integrity_ok"])
        self.assertIsNone(d["active_job"])
        # no real absolute paths leaked
        self.assertNotIn("tela_root", json.dumps(d))

    async def test_state_degraded_when_tep_disabled(self):
        self.host.set_plugin_enabled("tep-server", False)
        r = await self.client.get(f"{BASE}/state")
        d = r.json()
        self.assertTrue(d["degraded"])
        self.assertIsNone(d["protocol"])
        self.assertFalse(d["protocol_available"])
        self.assertEqual(d["light"], "green")  # read-only liveness lamp still works
        self.assertTrue(any("tep-server disabled" in n for n in d["notes"]))

    async def test_state_red_when_engine_unreachable(self):
        self.host.engine.state = "error"
        self.host.engine.reason = "engine unreachable"
        self.host.engine.tela_port = 0
        r = await self.client.get(f"{BASE}/state")
        d = r.json()
        self.assertEqual(d["light"], "red")
        self.assertEqual(d["engine"]["reason"], "engine unreachable")

    async def test_state_amber_when_paused(self):
        self.host.engine.reason = "engine_paused"
        self.host.engine.state = "ready"
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.json()["light"], "amber")

    async def test_active_job_reported(self):
        tep = self.host._tep_server_state
        tep.jobs["job_x"] = {
            "job_id": "job_x", "state": "running", "profile": "std.image.standard@1",
            "progress": {"stage": "render", "percent": 42, "message": ""},
            "tela_task_id": "t1", "created_ts": 0.0,
        }
        r = await self.client.get(f"{BASE}/state")
        d = r.json()
        self.assertEqual(d["active_job"]["job_id"], "job_x")
        self.assertEqual(d["active_job"]["progress"]["percent"], 42)
        tep.jobs.clear()

    # ---------- reconnect ----------
    async def test_reconnect_reprobes(self):
        self.host.engine.probe = self.fake_probe
        r = await self.client.post(f"{BASE}/reconnect")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["engine"]["tela_port"], 17860)
        self.assertEqual(d["protocol"]["protocol"], "tep/1")

    # ---------- events ----------
    async def _read_sse_until(self, path: str, needle: bytes,
                              query: str = "", max_chunks: int = 20) -> bytes:
        """Drive the ASGI app directly: httpx ASGITransport buffers the whole
        body, which deadlocks on an endless SSE stream. Collect chunks from
        the ASGI send() callable until `needle` shows up (or max_chunks),
        then cancel the app task. Returns everything collected."""
        buf = bytearray()
        got = asyncio.Event()

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "GET", "scheme": "http",
            "path": path, "raw_path": path.encode(),
            "query_string": query.encode(),
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 1), "server": ("testserver", 80),
        }

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                buf.extend(message["body"])
                if needle in buf:
                    got.set()

        task = asyncio.ensure_future(self.host.app(scope, receive, send))
        try:
            await asyncio.wait_for(got.wait(), timeout=10)
        finally:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        return bytes(buf)

    async def test_events_streams_snapshot(self):
        chunk = await self._read_sse_until(
            "/__dock/api/engine-link/events", b"snapshot")
        self.assertIn(b"event: engine.state", chunk)
        self.assertIn(b"snapshot", chunk)
        self.assertIn(b'"light"', chunk)

    async def test_events_replay_from_last_event_id(self):
        await self.host.events.publish("engine.state", {"state": "ready"})
        chunk = await self._read_sse_until(
            "/__dock/api/engine-link/events", b'"state": "ready"',
            query="last_event_id=0")
        self.assertIn(b"event: engine.state", chunk)
        self.assertIn(b'"state": "ready"', chunk)

    # ---------- disabled ----------
    async def test_disabled_plugin_403(self):
        self.host.set_plugin_enabled("engine-link", False)
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
