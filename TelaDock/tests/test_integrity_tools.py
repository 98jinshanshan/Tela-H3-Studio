# -*- coding: utf-8 -*-
"""Contract tests for the integrity-tools plugin (D3 legacy migration)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = DOCK_ROOT.parent
sys.path.insert(0, str(DOCK_ROOT))

import httpx  # noqa: E402

from dock.config import DockConfig  # noqa: E402
from dock.host import DockHost  # noqa: E402

BASE = "/__dock/api/integrity-tools"


class IntegrityToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        # Isolate the plugin registry: set_plugin_enabled() persists enablement,
        # which must never touch the live data/registry.json.
        os.environ["TELA_DOCK_REGISTRY"] = str(Path(self.tmp.name) / "registry.json")
        self._old_env = {k: os.environ.get(k) for k in
                         ("TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR",
                          "TELA_TEP_ASSET_DIR", "TELA_TEP_JOB_FILE")}
        root = Path(self.tmp.name)
        os.environ["TELA_SOCKET_FILE"] = str(root / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(root / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(root / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(root / "tep-jobs.json")

        # tela_root points at the REAL repo so verify/boundary run against the
        # actual manifest — that is the D3 acceptance surface.
        cfg = DockConfig.load({"port": 17903, "host": "127.0.0.1", "headless": False,
                               "tela_root": str(REPO_ROOT)})
        self.host = DockHost(cfg)
        self.host.set_plugin_enabled("integrity-tools", True)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17903",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.shutdown()
        os.environ.pop("TELA_DOCK_REGISTRY", None)
        for key, val in self._old_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        self.tmp.cleanup()

    # ---------- state / verify (real repo, read-only) ----------
    async def test_state_summary_real_repo(self):
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["plugin"], "integrity-tools")
        self.assertTrue(d["is_git_repo"])
        self.assertEqual(d["protected_count"], 9)
        self.assertTrue(d["manifest_present"])
        # D5 基线归零: official signature in force -> no local signing key is
        # present (or it exists but is unused); signer stays on disk as an
        # official tool. Private key presence must NOT be required anymore.
        self.assertFalse(d["private_key_present"],
                         "D5: local signing key must be retired for official signature")
        self.assertTrue(d["signer_present"])
        self.assertTrue(d["protected_clean"], d["protected_dirty"])
        self.assertTrue(d["verify"]["ok"], d["verify"])
        self.assertEqual(d["verify"]["stage"], "local")
        # no absolute paths leak
        text = json.dumps(d)
        self.assertNotIn(str(REPO_ROOT), text)
        self.assertNotIn(str(REPO_ROOT).replace("\\", "/"), text)

    async def test_verify_read_only_local_stage(self):
        r = await self.client.get(f"{BASE}/verify")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["reason"], "ok")
        self.assertEqual(d["stage"], "local")
        self.assertEqual(d["tampered_files"], [])
        self.assertTrue(d["version"])

    async def test_boundary_check_passes(self):
        r = await self.client.get(f"{BASE}/boundary")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["exit_code"], 0)
        self.assertEqual(d["blocking"], [])
        self.assertTrue(any("[OK]" in line for line in d["checks"]), d["checks"])

    # ---------- resign guard rails ----------
    async def test_resign_requires_confirm_token(self):
        r = await self.client.post(f"{BASE}/resign", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("confirm", r.json()["detail"])
        r2 = await self.client.post(f"{BASE}/resign", json={"confirm": "yes"})
        self.assertEqual(r2.status_code, 400)

    async def test_resign_unavailable_without_key(self):
        # D5: the live repo has no local key either (official signature), so the
        # resign guard must refuse there too — not just on a bare root.
        r_live = await self.client.post(f"{BASE}/resign",
                                        json={"confirm": "re-sign"})
        self.assertEqual(r_live.status_code, 409)
        self.assertIn("key", r_live.json()["detail"])

        # Point tela_root at an empty dir: no .keys, no studio/ -> 409, not a crash.
        empty = Path(self.tmp.name) / "bare"
        empty.mkdir()
        host2 = DockHost(DockConfig.load(
            {"port": 17904, "headless": False, "tela_root": str(empty)}))
        try:
            host2.set_plugin_enabled("integrity-tools", True)
            client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=host2.app),
                base_url="http://127.0.0.1:17904",
            )
            try:
                r = await client.post(f"{BASE}/resign", json={"confirm": "re-sign"})
                self.assertEqual(r.status_code, 409)
                self.assertIn("key", r.json()["detail"])
            finally:
                await client.aclose()
        finally:
            await host2.shutdown()

        # state on a bare root degrades gracefully (verify = manifest_missing)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17903",
        )
        try:
            orig = self.host.cfg.tela_root
            self.host.cfg.tela_root = empty
            r = await client.get(f"{BASE}/state")
            d = r.json()
            self.assertFalse(d["private_key_present"])
            self.assertFalse(d["verify"]["ok"])
            self.assertEqual(d["verify"]["reason"], "manifest_missing")
            self.host.cfg.tela_root = orig
        finally:
            await client.aclose()

    # ---------- disabled ----------
    async def test_disabled_plugin_403(self):
        self.host.set_plugin_enabled("integrity-tools", False)
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
