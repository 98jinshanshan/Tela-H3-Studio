# -*- coding: utf-8 -*-
"""Contract tests for D4 全家桶: bundle resolve/install/rollback + isolation."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DOCK_ROOT))

import httpx  # noqa: E402

from dock import bundle as bundlem  # noqa: E402
from dock.cli import cmd_bundle, main as cli_main  # noqa: E402
from dock.config import DockConfig  # noqa: E402
from dock.host import DockHost  # noqa: E402

SUITE_BUNDLE = DOCK_ROOT / "bundles" / "tela-suite-v1.json"


class FakeHost:
    """Minimal host shape for pure resolve_plan() tests."""

    def __init__(self, records: dict[str, dict]) -> None:
        self.plugin_records = records


def _record(enabled: bool) -> dict:
    return {"enabled": enabled}


class BundleCoreTests(unittest.TestCase):
    """Pure functions: load / validate / resolve_plan / pack (no HTTP)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ["TELA_DOCK_PLUGINS"] = str(self.root / "plugins")
        os.environ["TELA_DOCK_BUNDLES"] = str(self.root / "bundles")
        os.environ["TELA_DOCK_REGISTRY"] = str(self.root / "registry.json")
        (self.root / "plugins").mkdir()
        (self.root / "bundles").mkdir()

    def tearDown(self) -> None:
        for key in ("TELA_DOCK_PLUGINS", "TELA_DOCK_BUNDLES", "TELA_DOCK_REGISTRY"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    # -- helpers ----------------------------------------------------------

    def _mk_plugin(self, pid: str, version: str = "1.0.0",
                   enabled: bool = True, requires: list | None = None) -> None:
        d = Path(os.environ["TELA_DOCK_PLUGINS"]) / pid
        d.mkdir(parents=True, exist_ok=True)
        manifest = {"id": pid, "version": version, "enabled": enabled,
                    "requires": requires or []}
        (d / "plugin.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def _mk_bundle(self, name: str, data: dict) -> Path:
        p = Path(os.environ["TELA_DOCK_BUNDLES"]) / f"{name}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        return p

    @staticmethod
    def _bundle_data(**over) -> dict:
        data = {
            "schema": "teladock-bundle/1",
            "id": "demo",
            "version": "1.0.0",
            "plugins": [
                {"id": "core", "version": "^1.0.0"},
                {"id": "addon", "version": "^1.0.0", "requires": ["core"]},
                {"id": "opt-in", "version": "^1.0.0", "enable": False},
            ],
            "profiles": {
                "creator": ["addon"],
                "headless": ["core", "addon"],
                "full": ["*"],
            },
        }
        data.update(over)
        return data

    # -- load / validate --------------------------------------------------

    def test_load_bundle_by_id(self):
        self._mk_bundle("demo", self._bundle_data())
        data, meta = bundlem.load_bundle("demo")
        self.assertEqual(data["id"], "demo")
        self.assertEqual(meta["kind"], "json")

    def test_load_bundle_missing_raises(self):
        with self.assertRaises(bundlem.BundleError):
            bundlem.load_bundle("no-such-bundle")

    def test_validate_ok(self):
        self.assertEqual(bundlem.validate_bundle(self._bundle_data()), [])

    def test_validate_catches_errors(self):
        errs = bundlem.validate_bundle({
            "schema": "wrong/9", "id": "", "version": "",
            "plugins": [{"id": "a"}, {"id": "a"}, {"id": "b", "version": "1",
                                                    "requires": ["ghost"]}],
            "profiles": {"full": ["nope", "a"]},
        })
        joined = " | ".join(errs)
        self.assertIn("schema", joined)
        self.assertIn("missing id", joined)
        self.assertIn("duplicate", joined)
        self.assertIn("unknown bundle plugin ghost", joined)
        self.assertIn("unknown plugin nope", joined)

    # -- resolve_plan -----------------------------------------------------

    def test_plan_full_profile_enables_everything(self):
        for pid in ("core", "addon", "opt-in"):
            self._mk_plugin(pid)
        host = FakeHost({pid: _record(False) for pid in ("core", "addon", "opt-in")})
        plan, notes = bundlem.resolve_plan(self._bundle_data(), host, "full")
        by_id = {p["id"]: p for p in plan}
        self.assertEqual(by_id["core"]["action"], "enable")
        self.assertEqual(by_id["addon"]["action"], "enable")
        # enable:false plugin is never touched by install
        self.assertEqual(by_id["opt-in"]["action"], "keep_default_off")
        self.assertEqual(by_id["opt-in"]["target"], False)
        self.assertEqual(notes, [])

    def test_plan_headless_disables_outside_profile(self):
        for pid in ("core", "addon", "opt-in"):
            self._mk_plugin(pid)
        host = FakeHost({"core": _record(True), "addon": _record(True),
                         "opt-in": _record(False)})
        plan, _ = bundlem.resolve_plan(self._bundle_data(), host, "headless")
        by_id = {p["id"]: p for p in plan}
        self.assertEqual(by_id["core"]["action"], "unchanged")
        self.assertEqual(by_id["addon"]["action"], "unchanged")
        self.assertEqual(by_id["opt-in"]["action"], "keep_default_off")

        # creator profile: only addon stays on, core gets disabled
        plan2, _ = bundlem.resolve_plan(self._bundle_data(), host, "creator")
        by_id2 = {p["id"]: p for p in plan2}
        self.assertEqual(by_id2["core"]["target"], False)
        self.assertEqual(by_id2["core"]["action"], "disable")
        self.assertEqual(by_id2["addon"]["action"], "unchanged")

    def test_plan_missing_plugin_strict(self):
        self._mk_plugin("core")
        # addon not on disk
        host = FakeHost({"core": _record(False)})
        with self.assertRaises(bundlem.BundleError) as ctx:
            bundlem.resolve_plan(self._bundle_data(), host, "full")
        self.assertIn("addon", str(ctx.exception))

    def test_plan_unknown_profile(self):
        self._mk_plugin("core")
        with self.assertRaises(bundlem.BundleError):
            bundlem.resolve_plan(self._bundle_data(), FakeHost({}), "nope")

    def test_plan_version_drift_note(self):
        for pid in ("core", "addon", "opt-in"):
            self._mk_plugin(pid, version="9.9.9" if pid == "core" else "1.0.0")
        plan, notes = bundlem.resolve_plan(self._bundle_data(), FakeHost({}), "full")
        self.assertTrue(any("core" in n and "9.9.9" in n for n in notes))

    def test_plan_degraded_note_when_dependency_off(self):
        for pid in ("core", "addon", "opt-in"):
            self._mk_plugin(pid)
        # core target off (not in creator profile), addon target on
        host = FakeHost({"core": _record(True), "addon": _record(False),
                         "opt-in": _record(False)})
        _, notes = bundlem.resolve_plan(self._bundle_data(), host, "creator")
        self.assertTrue(any("degraded" in n and "addon" in n for n in notes))

    # -- pack -------------------------------------------------------------

    def test_pack_and_reload_roundtrip(self):
        for pid in ("core", "addon", "opt-in"):
            self._mk_plugin(pid)
            (Path(os.environ["TELA_DOCK_PLUGINS"]) / pid / "server.py").write_text(
                "def register(host):\n    pass\n", encoding="utf-8")
        self._mk_bundle("demo", self._bundle_data())
        out = bundlem.pack_bundle("demo", self.root / "out")
        self.assertTrue(out.is_file())
        data, meta = bundlem.load_bundle(str(out))
        self.assertEqual(meta["kind"], "zip")
        self.assertEqual(data["id"], "demo")
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
        self.assertIn("bundle.json", names)
        self.assertIn("plugins/core/server.py", names)

    def test_cli_inspect(self):
        shutil.copy2(SUITE_BUNDLE,
                     Path(os.environ["TELA_DOCK_BUNDLES"]) / "tela-suite-v1.json")
        rc = cmd_bundle(argparse.Namespace(action="inspect", path="tela-suite-v1",
                                           out=None))
        self.assertEqual(rc, 0)

    def test_cli_inspect_bad_bundle(self):
        p = self._mk_bundle("bad", {"schema": "nope"})
        rc = cmd_bundle(argparse.Namespace(action="inspect", path=str(p), out=None))
        self.assertEqual(rc, 1)


class BundleInstallTests(unittest.IsolatedAsyncioTestCase):
    """install / rollback against a real DockHost with isolated plugins tree."""

    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        os.environ["TELA_DOCK_REGISTRY"] = str(root / "registry.json")
        os.environ["TELA_DOCK_PLUGINS"] = str(root / "plugins")
        os.environ["TELA_DOCK_BUNDLES"] = str(root / "bundles")
        os.environ["TELA_SOCKET_FILE"] = str(root / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(root / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(root / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(root / "tep-jobs.json")
        os.environ["TELA_ASSET_WORKSPACE"] = str(root / "workspace")
        (root / "workspace").mkdir()

        # Copy the real plugin tree (minus junk) so install runs against the
        # real 8-plugin suite without touching the live plugins directory.
        shutil.copytree(
            DOCK_ROOT / "plugins", root / "plugins",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        (root / "bundles").mkdir(exist_ok=True)
        shutil.copy2(SUITE_BUNDLE, root / "bundles" / "tela-suite-v1.json")

        cfg = DockConfig.load({"port": 17907, "host": "127.0.0.1",
                               "headless": False, "tela_root": str(root / "tela")})
        (root / "tela").mkdir()
        self.host = DockHost(cfg)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe

        async def mock_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"detail": "unmocked"})

        self.host.client = httpx.AsyncClient(
            transport=httpx.MockTransport(mock_handler))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17907",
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
        for key in ("TELA_DOCK_REGISTRY", "TELA_DOCK_PLUGINS", "TELA_DOCK_BUNDLES",
                    "TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR",
                    "TELA_TEP_ASSET_DIR", "TELA_TEP_JOB_FILE",
                    "TELA_ASSET_WORKSPACE"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    # -- API ---------------------------------------------------------------

    async def test_bundles_list_and_inspect(self):
        r = await self.client.get("/__dock/api/plugin-manager/bundles")
        self.assertEqual(r.status_code, 200)
        ids = [b["id"] for b in r.json()["bundles"]]
        self.assertIn("tela-suite-v1", ids)

        r2 = await self.client.get(
            "/__dock/api/plugin-manager/bundles/tela-suite-v1/inspect")
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertTrue(body["valid"], body.get("errors"))
        self.assertIn("engine-link", body["plugins"])

        r3 = await self.client.get(
            "/__dock/api/plugin-manager/bundles/ghost/inspect")
        self.assertEqual(r3.status_code, 404)

    async def test_install_dry_run_changes_nothing(self):
        before = json.dumps(self.host._registry(), sort_keys=True)
        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": "tela-suite-v1",
                                         "profile": "full", "dry_run": True})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["dry_run"])
        self.assertEqual(json.dumps(self.host._registry(), sort_keys=True), before)
        # D6: update-git-safe is on by default (official git-mode one-click is
        # disabled upstream; this plugin is the executable update path). It is
        # no longer opt-in, so the plan converges it on (enable when off,
        # unchanged when already on) — never keep_default_off.
        item = next(p for p in body["plan"] if p["id"] == "update-git-safe")
        self.assertIn(item["action"], ("enable", "unchanged"))
        self.assertTrue(item["target"])

    async def test_install_converges_and_snapshots(self):
        # start with engine-link off to prove convergence turns it on
        self.host.set_plugin_enabled("engine-link", False)
        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": "tela-suite-v1",
                                         "profile": "full"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"], body)
        snap = Path(body["snapshot"])
        self.assertTrue(snap.is_file())
        snap_data = json.loads(snap.read_text(encoding="utf-8"))
        self.assertFalse(
            snap_data["plugins"]["engine-link"]["enabled"],
            "snapshot must capture the PRE-install state")

        rec = self.host.plugin_records
        self.assertTrue(rec["engine-link"]["enabled"])
        self.assertTrue(rec["integrity-tools"]["enabled"])
        # D6: update-git-safe now defaults on and is converged like the rest
        self.assertTrue(rec["update-git-safe"]["enabled"])
        # plugin.installed events fired for the suite
        installed = [d["plugin"] for t, d in self.published
                     if t == "plugin.installed"]
        self.assertIn("engine-link", installed)
        self.assertIn("integrity-tools", installed)
        self.assertIn("update-git-safe", installed)

    async def test_install_profile_headless_disables_engine_link(self):
        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": "tela-suite-v1",
                                         "profile": "headless"})
        self.assertEqual(r.status_code, 200, r.text)
        rec = self.host.plugin_records
        self.assertFalse(rec["engine-link"]["enabled"])
        self.assertTrue(rec["tep-server"]["enabled"])
        self.assertTrue(rec["plugin-manager"]["enabled"])

    async def test_install_bad_bundle_400(self):
        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": "nope-not-here"})
        self.assertEqual(r.status_code, 400)
        r2 = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                    json={})
        self.assertEqual(r2.status_code, 400)

    async def test_rollback_restores_previous_state(self):
        self.host.set_plugin_enabled("engine-link", False)
        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": "tela-suite-v1"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(self.host.plugin_records["engine-link"]["enabled"])

        r2 = await self.client.post("/__dock/api/plugin-manager/bundles/rollback",
                                    json={"bundle": "tela-suite-v1"})
        self.assertEqual(r2.status_code, 200, r2.text)
        body = r2.json()
        self.assertTrue(body["ok"])
        self.assertFalse(self.host.plugin_records["engine-link"]["enabled"])
        changed = {c["plugin"] for c in body["changed"]}
        self.assertIn("engine-link", changed)
        self.assertIn("plugins.changed", [t for t, _ in self.published])

        # double rollback refused
        r3 = await self.client.post("/__dock/api/plugin-manager/bundles/rollback",
                                    json={"bundle": "tela-suite-v1"})
        self.assertEqual(r3.status_code, 400)

    async def test_rollback_without_record_400(self):
        r = await self.client.post("/__dock/api/plugin-manager/bundles/rollback",
                                   json={"bundle": "never-installed"})
        self.assertEqual(r.status_code, 400)

    # -- zip install -------------------------------------------------------

    def _make_demo_zip(self) -> Path:
        zpath = Path(self.tmp.name) / "demo-suite.zip"
        bundle = {
            "schema": "teladock-bundle/1",
            "id": "demo-zip",
            "version": "1.0.0",
            "plugins": [{"id": "demo-plugin", "version": "^1.0.0"}],
            "profiles": {"full": ["*"]},
        }
        server = (
            "def register(host):\n"
            "    async def ping():\n"
            "        return {'ok': True, 'plugin': 'demo-plugin'}\n"
            "    host.add_api_route('/__dock/api/demo-plugin/ping', ping,\n"
            "                       methods=['GET'], plugin_id='demo-plugin')\n"
        )
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("bundle.json", json.dumps(bundle))
            zf.writestr("plugins/demo-plugin/plugin.json",
                        json.dumps({"id": "demo-plugin", "version": "1.0.0",
                                    "enabled": True}))
            zf.writestr("plugins/demo-plugin/server.py", server)
        return zpath

    async def test_zip_install_extracts_and_rollback_removes(self):
        zpath = self._make_demo_zip()
        self.assertFalse((Path(os.environ["TELA_DOCK_PLUGINS"]) /
                          "demo-plugin").exists())

        r = await self.client.post("/__dock/api/plugin-manager/bundles/install",
                                   json={"bundle": str(zpath), "profile": "full"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["extracted"], ["demo-plugin"])
        self.assertTrue((Path(os.environ["TELA_DOCK_PLUGINS"]) /
                         "demo-plugin" / "plugin.json").is_file())

        # extracted plugin is live immediately (hot-loaded)
        r2 = await self.client.get("/__dock/api/demo-plugin/ping")
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertTrue(r2.json()["ok"])

        # rollback removes the extracted dir (moved aside, not deleted)
        r3 = await self.client.post("/__dock/api/plugin-manager/bundles/rollback",
                                    json={"bundle": "demo-zip"})
        self.assertEqual(r3.status_code, 200, r3.text)
        body3 = r3.json()
        self.assertEqual(body3["removed_plugins"], ["demo-plugin"])
        self.assertFalse((Path(os.environ["TELA_DOCK_PLUGINS"]) /
                          "demo-plugin").exists())
        backups = list((Path(os.environ["TELA_DOCK_REGISTRY"]).parent /
                        "backups").glob("plugin-demo-plugin-*"))
        self.assertTrue(backups, "removed plugin must be preserved as backup")

        # route no longer serves for a plugin that is gone from the registry
        r4 = await self.client.get("/__dock/api/demo-plugin/ping")
        self.assertEqual(r4.status_code, 403)


class PluginIsolationTests(unittest.IsolatedAsyncioTestCase):
    """TDK-1 D4 acceptance: disabling/breaking one plugin must not drag down
    the others (403 for the disabled one, everything else still 200)."""

    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        os.environ["TELA_DOCK_REGISTRY"] = str(root / "registry.json")
        os.environ["TELA_DOCK_PLUGINS"] = str(root / "plugins")
        os.environ["TELA_SOCKET_FILE"] = str(root / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(root / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(root / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(root / "tep-jobs.json")
        os.environ["TELA_ASSET_WORKSPACE"] = str(root / "workspace")
        (root / "workspace").mkdir()
        shutil.copytree(DOCK_ROOT / "plugins", root / "plugins",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        cfg = DockConfig.load({"port": 17908, "host": "127.0.0.1",
                               "headless": False, "tela_root": str(root / "tela")})
        (root / "tela").mkdir()
        self.host = DockHost(cfg)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe
        self.host.client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(404, json={"detail": "unmocked"})))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17908",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.shutdown()
        for key in ("TELA_DOCK_REGISTRY", "TELA_DOCK_PLUGINS",
                    "TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR",
                    "TELA_TEP_ASSET_DIR", "TELA_TEP_JOB_FILE",
                    "TELA_ASSET_WORKSPACE"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    async def test_disable_one_plugin_keeps_others_alive(self):
        # baseline: everything answers
        for url in ("/__dock/api/asset-bridge/roots",
                    "/__dock/api/plugin-manager/plugins",
                    "/__dock/api/engine-link/state"):
            r = await self.client.get(url)
            self.assertEqual(r.status_code, 200, f"{url} -> {r.status_code}")

        # disable asset-bridge only
        r = await self.client.post(
            "/__dock/api/plugin-manager/asset-bridge/disable")
        self.assertEqual(r.status_code, 200, r.text)

        # disabled plugin: 403, others: still 200
        r = await self.client.get("/__dock/api/asset-bridge/roots")
        self.assertEqual(r.status_code, 403)
        for url in ("/__dock/api/plugin-manager/plugins",
                    "/__dock/api/engine-link/state",
                    "/.well-known/engine-socket"):
            r = await self.client.get(url)
            self.assertEqual(r.status_code, 200,
                             f"{url} -> {r.status_code} (must survive)")

        # engine-link keeps working while a dependency is off (degraded lamp)
        d = (await self.client.get("/__dock/api/engine-link/state")).json()
        self.assertFalse(d["degraded"])  # tep-server itself is still on

        # re-enable and confirm recovery
        await self.client.post("/__dock/api/plugin-manager/asset-bridge/enable")
        r = await self.client.get("/__dock/api/asset-bridge/roots")
        self.assertEqual(r.status_code, 200)

    async def test_broken_plugin_does_not_drag_down_others(self):
        # plant a plugin whose server.py explodes at import time
        bad = Path(os.environ["TELA_DOCK_PLUGINS"]) / "broken-thing"
        bad.mkdir()
        (bad / "plugin.json").write_text(
            json.dumps({"id": "broken-thing", "version": "1.0.0",
                        "enabled": True}), encoding="utf-8")
        (bad / "server.py").write_text(
            "raise RuntimeError('boom at import')\n", encoding="utf-8")

        self.host.plugin_records.clear()
        self.host.load_plugins()

        rec = self.host.plugin_records["broken-thing"]
        self.assertFalse(rec["enabled"])
        self.assertIn("load failed", rec["error"])

        # the healthy plugins still answer
        for url in ("/__dock/api/plugin-manager/plugins",
                    "/__dock/api/asset-bridge/roots",
                    "/__dock/api/engine-link/state"):
            r = await self.client.get(url)
            self.assertEqual(r.status_code, 200,
                             f"{url} -> {r.status_code} (must survive)")


class CliTests(unittest.TestCase):
    """CLI surface: bundle inspect / rollback error path (no server started)."""

    def test_cli_rollback_without_record_fails_cleanly(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            os.environ["TELA_DOCK_REGISTRY"] = str(Path(tmp.name) / "registry.json")
            os.environ["TELA_DOCK_PLUGINS"] = str(Path(tmp.name) / "plugins")
            shutil.copytree(DOCK_ROOT / "plugins", Path(tmp.name) / "plugins",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            rc = cli_main(["rollback"])
            self.assertEqual(rc, 2)
        finally:
            for key in ("TELA_DOCK_REGISTRY", "TELA_DOCK_PLUGINS"):
                os.environ.pop(key, None)
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
