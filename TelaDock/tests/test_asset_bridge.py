# -*- coding: utf-8 -*-
"""Contract tests for the asset-bridge plugin (TDK-1 data plane)."""

from __future__ import annotations

import hashlib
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

BASE = "/__dock/api/asset-bridge"


class AssetBridgeTests(unittest.IsolatedAsyncioTestCase):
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
        os.environ["TELA_ASSET_WORKSPACE"] = str(root / "workspace")

        cfg = DockConfig.load({"port": 17901, "host": "127.0.0.1", "headless": False,
                               "tela_root": str(root / "tela")})
        (root / "tela" / "outputs").mkdir(parents=True)
        self.host = DockHost(cfg)
        self.host.set_plugin_enabled("asset-bridge", True)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"
        self.workspace = root / "workspace"
        self.outputs = root / "tela" / "outputs"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17901",
        )
        self.published: list[tuple[str, dict]] = []
        orig_publish = self.host.events.publish

        async def spy_publish(topic, data):
            self.published.append((topic, data))
            return await orig_publish(topic, data)

        self.host.events.publish = spy_publish

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.shutdown()
        for key in ("TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR", "TELA_TEP_ASSET_DIR",
                    "TELA_TEP_JOB_FILE", "TELA_ASSET_WORKSPACE", "TELA_DOCK_REGISTRY"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    # ---------- roots / listing ----------
    async def test_roots(self):
        r = await self.client.get(f"{BASE}/roots")
        self.assertEqual(r.status_code, 200)
        ids = {x["id"]: x["mode"] for x in r.json()["roots"]}
        self.assertEqual(ids.get("workspace"), "rw")
        self.assertEqual(ids.get("outputs"), "ro")
        self.assertEqual(ids.get("tep-assets"), "ro")
        # real absolute paths must never leak
        self.assertNotIn("path", r.json()["roots"][0])

    async def test_list_and_missing_root(self):
        (self.workspace / "sub").mkdir()
        (self.workspace / "a.txt").write_text("hello", encoding="utf-8")
        r = await self.client.get(f"{BASE}/files", params={"root": "workspace"})
        self.assertEqual(r.status_code, 200)
        names = {e["name"] for e in r.json()["entries"]}
        self.assertEqual(names, {"sub", "a.txt"})
        missing = await self.client.get(f"{BASE}/files", params={"root": "nope"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "ROOT_NOT_FOUND")

    # ---------- import ----------
    async def test_import_list_download_roundtrip(self):
        payload = b"asset-bridge payload \xe4\xb8\xad\xe6\x96\x87"
        sha = hashlib.sha256(payload).hexdigest()
        r = await self.client.post(
            f"{BASE}/files", params={"root": "workspace", "path": "notes/in.txt"},
            files={"file": ("in.txt", payload, "text/plain")})
        self.assertEqual(r.status_code, 201, r.text)
        d = r.json()
        self.assertEqual(d["sha256"], sha)
        self.assertEqual(d["path"], "notes/in.txt")
        self.assertFalse(d["deduplicated"])

        # bytes really landed in the virtual root
        self.assertEqual((self.workspace / "notes" / "in.txt").read_bytes(), payload)

        # dedup on identical re-import (200 + deduplicated flag)
        again = await self.client.post(
            f"{BASE}/files", params={"root": "workspace", "path": "notes/in.txt"},
            files={"file": ("in.txt", payload, "text/plain")})
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["deduplicated"])

        # assets.created was broadcast on the host event bus
        self.assertIn("assets.created", [t for t, _ in self.published])

        # full download
        dl = await self.client.get(f"{BASE}/files/workspace/notes/in.txt")
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.content, payload)
        self.assertEqual(dl.headers.get("accept-ranges"), "bytes")

        # Range download
        part = await self.client.get(f"{BASE}/files/workspace/notes/in.txt",
                                     headers={"Range": "bytes=6-10"})
        self.assertEqual(part.status_code, 206)
        self.assertEqual(part.content, payload[6:11])
        self.assertEqual(part.headers.get("content-range"),
                         f"bytes 6-10/{len(payload)}")

        # invalid range -> 416
        bad = await self.client.get(f"{BASE}/files/workspace/notes/in.txt",
                                    headers={"Range": "bytes=9999-"})
        self.assertEqual(bad.status_code, 416)

    async def test_import_into_readonly_root_rejected(self):
        r = await self.client.post(
            f"{BASE}/files", params={"root": "outputs"},
            files={"file": ("x.png", b"png", "image/png")})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["error"]["code"], "ROOT_READ_ONLY")

    async def test_too_large(self):
        self.host._asset_bridge_state.max_bytes = 8
        r = await self.client.post(
            f"{BASE}/files", params={"root": "workspace"},
            files={"file": ("big.bin", b"0123456789", "application/octet-stream")})
        self.assertEqual(r.status_code, 413)

    # ---------- traversal / security ----------
    async def test_path_traversal_refused(self):
        # Unit level: resolve() must refuse every escape form.
        state = self.host._asset_bridge_state
        for bad in ("../secrets.txt", "..", "a/../../b", "C:/windows/system32",
                    "sub/../../../x"):
            with self.assertRaises(Exception) as ctx:
                state.resolve("workspace", bad)
            self.assertEqual(getattr(ctx.exception, "code", None), "PATH_FORBIDDEN", bad)

        # A rooted path like /etc/passwd is normalized to a root-relative path
        # (etc/passwd) and must land INSIDE the virtual root, not escape it.
        inside = state.resolve("workspace", "/etc/passwd")
        self.assertTrue(str(inside).startswith(str(self.workspace.resolve())))

        # HTTP level: %2e%2e%2f survives client-side URL normalization and is
        # decoded server-side into `..` — must still be refused with 403.
        for path in ("..%2fsecrets.txt", "%2e%2e/%2e%2e/x", "..%5cwindows"):
            r = await self.client.get(f"{BASE}/files/workspace/{path}")
            self.assertEqual(r.status_code, 403, f"{path} -> {r.status_code}")
            self.assertEqual(r.json()["error"]["code"], "PATH_FORBIDDEN")

        # import cannot escape either (query params are never normalized)
        r2 = await self.client.post(
            f"{BASE}/files", params={"root": "workspace", "path": "../escape.txt"},
            files={"file": ("e.txt", b"x", "text/plain")})
        self.assertEqual(r2.status_code, 403)
        self.assertFalse((Path(self.tmp.name) / "escape.txt").exists())

    async def test_missing_file_404(self):
        r = await self.client.get(f"{BASE}/files/workspace/ghost.txt")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["error"]["code"], "FILE_NOT_FOUND")

    # ---------- thumbnails / audit ----------
    async def test_thumbnail_image(self):
        try:
            from PIL import Image
        except Exception:
            self.skipTest("Pillow not installed")
        img_path = self.workspace / "pic.png"
        Image.new("RGB", (64, 48), (200, 30, 30)).save(img_path)
        r = await self.client.get(f"{BASE}/thumb/workspace/pic.png")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("content-type"), "image/jpeg")

        # non-image -> 415
        (self.workspace / "doc.txt").write_text("text", encoding="utf-8")
        r2 = await self.client.get(f"{BASE}/thumb/workspace/doc.txt")
        self.assertEqual(r2.status_code, 415)

    async def test_audit_trail(self):
        (self.workspace / "audited.txt").write_text("audit me", encoding="utf-8")
        await self.client.get(f"{BASE}/files/workspace/audited.txt")
        r = await self.client.get(f"{BASE}/audit")
        self.assertEqual(r.status_code, 200)
        actions = [x["action"] for x in r.json()["items"]]
        self.assertIn("download", actions)
        # audit jsonl exists on disk (run record — even headless)
        self.assertTrue(self.host._asset_bridge_state.audit_file.is_file())

    # ---------- disabled plugin ----------
    async def test_disabled_plugin_403(self):
        self.host.set_plugin_enabled("asset-bridge", False)
        r = await self.client.get(f"{BASE}/roots")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
