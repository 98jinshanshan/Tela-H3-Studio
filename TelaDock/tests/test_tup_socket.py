# -*- coding: utf-8 -*-
"""Contract tests for the tup-socket plugin (TUP-1 S1/S2)."""

from __future__ import annotations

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


class TupSocketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.socket_file = Path(self.tmp.name) / "TelaStudio" / "sockets.json"
        self.asset_dir = Path(self.tmp.name) / "socket-assets"
        os.environ["TELA_SOCKET_FILE"] = str(self.socket_file)
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(self.asset_dir)
        # Isolate the plugin registry: set_plugin_enabled() persists enablement,
        # which must never touch the live data/registry.json.
        os.environ["TELA_DOCK_REGISTRY"] = str(Path(self.tmp.name) / "registry.json")

        cfg = DockConfig.load({"port": 17900, "host": "127.0.0.1", "headless": False})
        self.host = DockHost(cfg)
        # This suite is the legacy-only contract: disable tep-server so the
        # socket advertises just legacy.v053 (native.v1 is covered in
        # test_tep_server.py).
        self.host.set_plugin_enabled("tep-server", False)
        # Fake a ready Tela binding; no real engine or GPU is needed.
        self.host.engine.tela_port = 17860
        self.host.engine.version = "0.5.3"
        self.host.engine.state = "ready"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe

        def upstream(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True, "path": request.url.path})

        self.host.client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17900",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.client.aclose()
        await self.host.shutdown()
        os.environ.pop("TELA_SOCKET_FILE", None)
        os.environ.pop("TELA_SOCKET_ASSET_DIR", None)
        os.environ.pop("TELA_DOCK_REGISTRY", None)
        self.tmp.cleanup()

    async def _attach(self, **overrides):
        payload = {
            "socket_protocol": "tup/1",
            "plug": "legacy.v053",
            "host": {"app_id": "test", "name": "contract-test", "version": "1.0"},
            "constraints": {"egress": "local", "priority": "normal"},
        }
        payload.update(overrides)
        return await self.client.post("/socket/v1/attach", json=payload)

    # ---------- hello ----------
    async def test_hello(self):
        r = await self.client.get("/.well-known/engine-socket")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["socket_protocol"], "tup/1")
        self.assertEqual(d["scope"], ["local"])
        self.assertEqual([p["id"] for p in d["plugs"]], ["legacy.v053"])
        self.assertEqual(d["bindings"][0]["state"], "ready")
        self.assertTrue(d["bindings"][0]["ready"])
        self.assertTrue(d["integrity"]["ok"])
        self.assertEqual(len(d["integrity"]["signature"]), 64)
        self.assertEqual(d["auth"]["attach_endpoint"], "/socket/v1/attach")
        self.assertEqual(d["discovery"]["port_range"], [17900, 17909])
        self.assertTrue(any("native.v1" in n for n in d["notes"]))

    # ---------- attach / status / detach ----------
    async def test_attach_status_detach(self):
        r = await self._attach()
        self.assertEqual(r.status_code, 201)
        d = r.json()
        self.assertEqual(d["plug"], "legacy.v053")
        self.assertEqual(d["mount"], "/plug/legacy")
        self.assertEqual(len(d["agreed"]), 4)
        token = d["token"]

        s = await self.client.get("/socket/v1/status", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(s.status_code, 200)
        self.assertEqual(s.json()["active_sessions"], 1)
        self.assertEqual(s.json()["binding"]["state"], "ready")

        det = await self.client.post("/socket/v1/detach", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(det.status_code, 200)
        self.assertTrue(det.json()["detached"])

        bad = await self.client.get("/socket/v1/status", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(bad.json()["error"]["code"], "UNAUTHORIZED")

    async def test_attach_unsupported_plug(self):
        r = await self._attach(plug="native.v1")
        self.assertEqual(r.status_code, 415)
        self.assertEqual(r.json()["error"]["code"], "PLUG_UNSUPPORTED")
        self.assertEqual(r.json()["error"]["details"]["supported_plugs"], ["legacy.v053"])

    async def test_attach_bad_protocol(self):
        r = await self._attach(socket_protocol="tup/2")
        self.assertEqual(r.status_code, 426)
        self.assertEqual(r.json()["error"]["code"], "PLUG_VERSION_UNSUPPORTED")

    async def test_attach_egress_cloud_rejected(self):
        r = await self._attach(constraints={"egress": "cloud"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "EGRESS_NOT_SATISFIED")

    async def test_attach_no_binding(self):
        self.host.engine.tela_port = 0
        self.host.engine.state = "off"

        async def dead_probe():
            return 0, {}

        self.host.engine.probe = dead_probe
        r = await self._attach()
        self.assertEqual(r.status_code, 503)
        err = r.json()["error"]
        self.assertEqual(err["code"], "NO_ENGINE_BINDING")
        self.assertTrue(err["retryable"])

    async def test_attach_priority_downgrade_note(self):
        r = await self._attach(constraints={"egress": "local", "priority": "batch"})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(any("legacy.v053" in n for n in r.json()["notes"]))
        self.assertEqual(r.json()["lease"]["priority"], "normal")

    # ---------- legacy.v053 ----------
    async def test_legacy_allowed_path(self):
        r = await self.client.get("/plug/legacy/api/status")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["path"], "/api/status")
        self.assertNotIn("x-engine-code", r.headers)

    async def test_legacy_generate_path_allowed(self):
        r = await self.client.post("/plug/legacy/api/generate/image", json={"prompt": "x"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["path"], "/api/generate/image")

    async def test_legacy_management_paths_denied(self):
        forbidden = [
            ("GET", "/plug/legacy/api/settings"),
            ("GET", "/plug/legacy/api/update/status"),
            ("GET", "/plug/legacy/api/llm/config"),
            ("GET", "/plug/legacy/api/integrity/verify"),
            ("GET", "/plug/legacy/api/mcp/rotate-token"),
            ("GET", "/plug/legacy/api/download-model"),
            ("GET", "/plug/legacy/api/gallery/delete"),
        ]
        for method, path in forbidden:
            with self.subTest(path=path):
                r = await self.client.request(method, path)
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.headers.get("x-engine-code"), "SCOPE_DENIED")
                self.assertIn("detail", r.json())

    async def test_legacy_whitelist_method_mismatch(self):
        r = await self.client.get("/plug/legacy/api/generate/image")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.headers.get("x-engine-code"), "SCOPE_DENIED")

    async def test_legacy_denied_even_when_no_binding(self):
        self.host.engine.tela_port = 0
        self.host.engine.state = "off"

        async def dead_probe():
            return 0, {}

        self.host.engine.probe = dead_probe
        r = await self.client.get("/plug/legacy/api/settings")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.headers.get("x-engine-code"), "SCOPE_DENIED")

    async def test_legacy_no_binding(self):
        self.host.engine.tela_port = 0
        self.host.engine.state = "off"

        async def dead_probe():
            return 0, {}

        self.host.engine.probe = dead_probe
        r = await self.client.get("/plug/legacy/api/status")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["error"]["code"], "NO_ENGINE_BINDING")
        self.assertEqual(r.headers.get("x-engine-code"), "NO_ENGINE_BINDING")

    async def test_legacy_info(self):
        r = await self.client.get("/plug/legacy")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["plug"], "legacy.v053")
        self.assertGreater(len(r.json()["whitelist"]), 10)

    async def test_mcp_probe_not_implemented(self):
        r = await self.client.post("/mcp", json={"jsonrpc": "2.0", "method": "initialize"})
        self.assertEqual(r.status_code, 415)
        self.assertEqual(r.json()["error"]["code"], "PLUG_UNSUPPORTED")

    # ---------- public assets ----------
    async def test_asset_upload_dedupe_range_and_scope(self):
        payload = b"0123456789abcdef"
        up = await self.client.post(
            "/socket/v1/assets",
            files={"file": ("shot.png", payload, "image/png")},
        )
        self.assertEqual(up.status_code, 201)
        d = up.json()
        self.assertTrue(d["asset"].startswith("asset://sha256:"))
        self.assertEqual(d["media_type"], "image")
        self.assertFalse(d["deduplicated"])
        sha = d["sha256"]

        again = await self.client.post(
            "/socket/v1/assets",
            files={"file": ("shot.png", payload, "image/png")},
        )
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["deduplicated"])

        ranged = await self.client.get(f"/socket/v1/assets/asset://sha256:{sha}",
                                      headers={"Range": "bytes=0-3"})
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, b"0123")
        self.assertEqual(ranged.headers["content-range"], f"bytes 0-3/{len(payload)}")

        whole = await self.client.get(f"/socket/v1/assets/{sha}")
        self.assertEqual(whole.status_code, 200)
        self.assertEqual(whole.content, payload)

        missing = await self.client.get("/socket/v1/assets/artifact://job_1/art_1")
        self.assertEqual(missing.status_code, 501)
        self.assertEqual(missing.json()["error"]["code"], "FEATURE_UNSUPPORTED")

    async def test_asset_session_scope(self):
        attach = await self._attach()
        token = attach.json()["token"]
        up = await self.client.post(
            "/socket/v1/assets",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("a.png", b"scoped", "image/png")},
        )
        sha = up.json()["sha256"]
        other = await self._attach()
        token2 = other.json()["token"]
        r = await self.client.get(f"/socket/v1/assets/{sha}",
                                  headers={"Authorization": f"Bearer {token2}"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["error"]["code"], "ASSET_NOT_FOUND")

    # ---------- discovery ----------
    async def test_port_file_lifecycle(self):
        for handler in self.host.app.router.on_startup:
            if callable(handler):
                result = handler()
                if hasattr(result, "__await__"):
                    await result
        self.assertTrue(self.socket_file.is_file())
        raw = json.loads(self.socket_file.read_text(encoding="utf-8"))
        self.assertEqual(len(raw["sockets"]), 1)
        self.assertEqual(raw["sockets"][0]["endpoints"], ["http://127.0.0.1:17900"])

        for handler in self.host.app.router.on_shutdown:
            if callable(handler):
                result = handler()
                if hasattr(result, "__await__"):
                    await result
        self.assertFalse(self.socket_file.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
