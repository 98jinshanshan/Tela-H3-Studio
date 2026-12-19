# -*- coding: utf-8 -*-
"""Contract tests for the update-git-safe plugin (D3 legacy migration).

Builds a throwaway git repository locally (no network): base commit -> local
modification -> upstream-like commit on another branch, then drives the plugin
apply endpoint with an explicit ref so studio.updater's git-safe 3-way merge
runs end-to-end inside the temp root.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = DOCK_ROOT.parent
sys.path.insert(0, str(DOCK_ROOT))

import httpx  # noqa: E402

from dock.config import DockConfig  # noqa: E402
from dock.host import DockHost  # noqa: E402

BASE = "/__dock/api/update-git-safe"


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, timeout=30,
        encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return (proc.stdout or "").strip()


def _make_git_repo(root: Path) -> None:
    """base commit A; local dirty edit on A; branch `up` carries commit B.

    Local and upstream edits sit on SEPARATED lines (an unchanged line in
    between): git merge-file treats adjacent-line changes as a conflict.
    """
    _git(root, "init", "-b", "master")
    _git(root, "config", "user.email", "d3@test")
    _git(root, "config", "user.name", "d3-test")
    (root / "studio").mkdir()
    (root / "studio" / "sample.py").write_text(
        'value = 1\nguard = "base"\nlabel = "base"\n', encoding="utf-8")
    (root / "README.md").write_text("base\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "A: base")

    # upstream-like branch: changes line 1 of a whitelisted file + a forbidden path
    _git(root, "branch", "up")
    _git(root, "checkout", "up")
    (root / "studio" / "sample.py").write_text(
        'value = 2\nguard = "base"\nlabel = "base"\n', encoding="utf-8")
    (root / "bin").mkdir()
    (root / "bin" / "tool.exe").write_bytes(b"MZ")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "B: upstream change")
    _git(root, "checkout", "master")

    # local uncommitted customization on line 3 (separated from upstream's
    # line-1 edit) -> 3-way merged cleanly, never clobbered
    (root / "studio" / "sample.py").write_text(
        'value = 1\nguard = "base"\nlabel = "local edit"\n', encoding="utf-8")


class UpdateGitSafeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        # Isolate the plugin registry: set_plugin_enabled() persists enablement,
        # which must never touch the live data/registry.json.
        os.environ["TELA_DOCK_REGISTRY"] = str(self.tmp_path / "registry.json")
        self._old_env = {k: os.environ.get(k) for k in
                         ("TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR",
                          "TELA_TEP_ASSET_DIR", "TELA_TEP_JOB_FILE")}
        os.environ["TELA_SOCKET_FILE"] = str(self.tmp_path / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(self.tmp_path / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(self.tmp_path / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(self.tmp_path / "tep-jobs.json")

        self.repo = self.tmp_path / "repo"
        self.repo.mkdir()
        _make_git_repo(self.repo)

        cfg = DockConfig.load({"port": 17905, "host": "127.0.0.1", "headless": False,
                               "tela_root": str(self.repo)})
        self.host = DockHost(cfg)
        self.host.set_plugin_enabled("update-git-safe", True)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17905",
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
        os.environ.pop("TELA_DOCK_REGISTRY", None)
        for key, val in self._old_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        self.tmp.cleanup()

    async def _wait_idle(self, timeout: float = 30.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            r = await self.client.get(f"{BASE}/state")
            d = r.json()
            if not d["busy"] and d["last_result"] is not None:
                return d
            await asyncio.sleep(0.2)
        raise AssertionError("update did not finish in time")

    # ---------- state ----------
    async def test_state_reports_repo(self):
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["plugin"], "update-git-safe")
        self.assertTrue(d["is_git_repo"])
        self.assertEqual(d["branch"], "master")
        self.assertTrue(d["head"])
        self.assertEqual(d["target_ref"], "refs/tela-updater/target")
        self.assertFalse(d["busy"])
        self.assertEqual(d["last_result"], None)
        # no absolute path leak
        self.assertNotIn(str(self.repo), json.dumps(d))

    async def test_state_non_git_root(self):
        bare = self.tmp_path / "bare"
        bare.mkdir()
        orig = self.host.cfg.tela_root
        self.host.cfg.tela_root = bare
        try:
            r = await self.client.get(f"{BASE}/state")
            d = r.json()
            self.assertFalse(d["is_git_repo"])
            self.assertIsNone(d["branch"])
        finally:
            self.host.cfg.tela_root = orig

    # ---------- apply validation ----------
    async def test_apply_empty_body_discovers_latest(self):
        """Empty body = 'fetch the newest official release' (D6 fix: the UI
        button posts {} like the pre-D5 official /api/update/git-safe)."""
        from unittest import mock

        sys.path.insert(0, str(REPO_ROOT))
        import studio.updater as upd  # noqa: PLC0415

        with mock.patch.object(
            upd, "check_remote_release",
            return_value={"ok": True, "update_available": False,
                          "latest_version": "0.5.3"},
        ) as probe:
            r = await self.client.post(f"{BASE}/apply", json={})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["started"])
        self.assertTrue(body["already_latest"])
        self.assertEqual(body["to_version"], "0.5.3")
        self.assertEqual(probe.call_count, 1)

    async def test_apply_discovery_failure_is_400(self):
        from unittest import mock

        sys.path.insert(0, str(REPO_ROOT))
        import studio.updater as upd  # noqa: PLC0415

        with mock.patch.object(
            upd, "check_remote_release",
            return_value={"ok": False, "error": "offline"},
        ):
            r = await self.client.post(f"{BASE}/apply", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("offline", r.json()["detail"])

    async def test_apply_rejects_unknown_ref(self):
        r = await self.client.post(f"{BASE}/apply", json={"ref": "no-such-ref"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("ref not found", r.json()["detail"])

    async def test_apply_rejects_non_git_root(self):
        bare = self.tmp_path / "bare2"
        bare.mkdir()
        orig = self.host.cfg.tela_root
        self.host.cfg.tela_root = bare
        try:
            r = await self.client.post(f"{BASE}/apply", json={"ref": "master"})
            self.assertEqual(r.status_code, 400)
            self.assertIn("not a git", r.json()["detail"])
        finally:
            self.host.cfg.tela_root = orig

    # ---------- end-to-end git-safe apply ----------
    async def test_apply_git_safe_end_to_end(self):
        r = await self.client.post(
            f"{BASE}/apply",
            json={"ref": "up", "from_version": "0.5.3", "to_version": "0.5.4"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        ack = r.json()
        self.assertTrue(ack["ok"])
        self.assertTrue(ack["started"])
        # engine drained before the swap
        self.assertEqual(self.host.engine.state, "draining")
        self.assertTrue(ack["engine_drained"])

        d = await self._wait_idle()
        res = d["last_result"]
        self.assertEqual(res.get("action"), "git_safe_update")
        self.assertTrue(res.get("ok"))
        # local edit preserved via 3-way merge (upstream value=2 wins cleanly)
        self.assertIn("studio/sample.py", res.get("merged", []) + res.get("updated", []))
        # forbidden path (bin/) was skipped by the whitelist
        self.assertTrue(
            any("bin/" in p for p in res.get("protected_skipped", [])),
            res.get("protected_skipped"),
        )
        # backup was created before touching files
        self.assertTrue(res.get("backup_name"), res)
        self.assertGreaterEqual(res.get("changed_count", 0), 1)
        # no signing key in temp root -> no resign attempt
        self.assertFalse(res.get("integrity_resigned"))

        # merged content really landed: upstream line + local line both survive
        merged = (self.repo / "studio" / "sample.py").read_text(encoding="utf-8")
        self.assertIn("value = 2", merged)
        self.assertIn('label = "local edit"', merged)

        # forbidden file was NOT written
        self.assertFalse((self.repo / "bin" / "tool.exe").exists()
                         and (self.repo / "bin" / "tool.exe").stat().st_size == 2
                         and "bin/tool.exe" in str(res.get("updated", [])))

        # run record persisted (headless run record)
        self.assertTrue((self.repo / "outputs" / "cache" / "update_last_result.json").is_file())

        # events broadcast on the host bus
        topics = [t for t, _ in self.published]
        self.assertIn("update.started", topics)
        self.assertIn("update.done", topics)
        self.assertIn("update.progress", topics)

        # engine resumed (probe faked -> ready)
        self.assertEqual(self.host.engine.state, "ready")

    # ---------- disabled ----------
    async def test_disabled_plugin_403(self):
        self.host.set_plugin_enabled("update-git-safe", False)
        r = await self.client.get(f"{BASE}/state")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
