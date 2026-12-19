# -*- coding: utf-8 -*-
"""Tests for the tela-engine skill kernel CLI (TSK-1 S1)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DOCK_ROOT = Path(__file__).resolve().parents[1]
CLI = DOCK_ROOT / "skills" / "tela-engine" / "scripts" / "tela.py"

HELLO = {
    "socket_protocol": "tup/1",
    "socket_id": "sock_test0001",
    "socket_version": "0.1.0",
    "scope": ["local"],
    "endpoint": "http://127.0.0.1:17900",
    "bindings": [{
        "binding_id": "tela-main", "engine_id": "tela", "instance_id": "tela-offline",
        "engine_version": "0.5.3", "engine_protocol": "tela-http/v0.5.3",
        "state": "unavailable", "ready": False,
    }],
    "plugs": [{"id": "legacy.v053", "mount": "/plug/legacy", "status": "compat", "protocol": "tela-http/v0.5.3"}],
    "auth": {"local": "loopback-or-session-token", "cloud": None, "attach_endpoint": "/socket/v1/attach"},
    "discovery": {"port_range": [17900, 17909], "locator": None, "record_ttl_sec": 45},
    "limits": {"max_asset_bytes": 67108864},
    "notes": ["native.v1 pending tep-server (TDK D1 / TUP-1 S3)"],
    "integrity": {"ok": True, "signature": "0" * 64},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/.well-known/engine-socket":
            return self._send(200, HELLO)
        if self.path == "/socket/v1/status":
            return self._send(200, {"socket_id": "sock_test0001", "active_sessions": 0, "plugs": ["legacy.v053"]})
        if self.path == "/plug/legacy/api/status":
            return self._send(503, {"error": {"code": "NO_ENGINE_BINDING", "message": "unavailable",
                                              "retryable": True, "details": {}}})
        return self._send(404, {"error": {"code": "NOT_FOUND", "message": "no", "retryable": False, "details": {}}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/socket/v1/attach":
            return self._send(503, {"error": {"code": "NO_ENGINE_BINDING", "message": "not ready",
                                              "retryable": True, "details": {}}})
        return self._send(404, {"error": {"code": "NOT_FOUND", "message": "no", "retryable": False, "details": {}}})


class TelaSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TELA_DOCK_ENDPOINT"] = f"http://127.0.0.1:{self.port}"
        self.env["TELA_SOCKET_FILE"] = str(Path(self.tmp.name) / "sockets.json")
        self.env["TELA_SKILL_SESSION_FILE"] = str(Path(self.tmp.name) / "session.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            env=self.env, capture_output=True, text=True, timeout=30,
        )

    def test_discover(self):
        r = self.run_cli("discover")
        self.assertEqual(r.returncode, 0, r.stderr)
        items = json.loads(r.stdout)
        self.assertTrue(any(i["socket_id"] == "sock_test0001" for i in items))

    def test_doctor(self):
        r = self.run_cli("doctor")
        d = json.loads(r.stdout)
        self.assertEqual(d["socket_id"], "sock_test0001")
        self.assertEqual(d["plug"], "legacy.v053")
        self.assertTrue(d["socket_ready"])
        self.assertFalse(d["engine_ready"])
        self.assertFalse(d["ready"])
        self.assertTrue(any("NO_ENGINE_BINDING" in x for x in d["degradations"]))
        self.assertIsInstance(d["profiles"], list)

    def test_capabilities(self):
        r = self.run_cli("capabilities")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["plugs"][0]["id"], "legacy.v053")
        self.assertFalse(d["session"]["attached"])

    def test_status(self):
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["socket_id"], "sock_test0001")

    def test_attach_reports_retryable(self):
        r = self.run_cli("attach")
        self.assertEqual(r.returncode, 4)
        self.assertIn("NO_ENGINE_BINDING", r.stderr)

    def test_unsupported_without_session(self):
        # quote/submit/events/assets/cancel/jobs need an attached native.v1
        # session; without one the CLI must fail loudly (not fake success).
        cases = [("quote",), ("submit",), ("events",), ("cancel",),
                 ("jobs",), ("assets", "upload")]
        for args in cases:
            with self.subTest(args=args):
                r = self.run_cli(*args)
                self.assertEqual(r.returncode, 2)
                self.assertIn("UNAUTHORIZED", r.stderr)


# ---------------------------------------------------------------------------
# native.v1 mock: hello advertises native.v1, attach succeeds, /engine/v1 works
# ---------------------------------------------------------------------------

NATIVE_HELLO = dict(HELLO)
NATIVE_HELLO["plugs"] = [
    {"id": "native.v1", "mount": "/plug/native/v1", "status": "stable", "protocol": "tep/1"},
    {"id": "legacy.v053", "mount": "/plug/legacy", "status": "compat", "protocol": "tela-http/v0.5.3"},
]
NATIVE_HELLO["bindings"] = [dict(HELLO["bindings"][0], state="ready", ready=True)]
NATIVE_HELLO["notes"] = ["tep/1 implemented in-process (native.v1 backend)"]

MANIFEST = {
    "protocol": "tep/1",
    "engine_id": "tela",
    "instance_id": "tela-17860",
    "name": "Tela Studio",
    "engine_version": "0.5.3",
    "api_base": "/engine/v1",
    "state": {"ready": True, "paused": False, "queue_depth": 0},
    "profiles": [
        {"id": "std.image.standard@1", "status": "stable", "tiers": ["turbo", "balanced", "eco"],
         "inputs": [], "outputs": [{"role": "image", "media": "image"}],
         "params_schema": "/engine/v1/schemas/std.image.standard@1", "eta_class": "seconds"},
        {"id": "std.video.fl2va@1", "status": "stable", "tiers": ["balanced"],
         "inputs": [{"role": "first_frame", "media": "image", "required": True}],
         "outputs": [{"role": "primary", "media": "video"}],
         "params_schema": "/engine/v1/schemas/std.video.fl2va@1", "eta_class": "minutes"},
    ],
    "limits": {"max_asset_bytes": 67108864},
    "integrity": {"ok": True, "manifest_sha256": "ab", "signature": "cd"},
    "notes": ["tep/1 implemented in-process (native.v1 backend)"],
}


class NativeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status: int, payload, ctype: str = "application/json"):
        if isinstance(payload, (dict, list)):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        elif isinstance(payload, str):
            body = payload.encode("utf-8")
        else:
            body = payload
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _token_ok(self) -> bool:
        auth = self.headers.get("Authorization") or ""
        return auth.startswith("Bearer ") and len(auth) > 10

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/.well-known/engine-socket":
            return self._send(200, NATIVE_HELLO)
        if path == "/engine/v1/manifest":
            return self._send(200, MANIFEST)
        if path == "/engine/v1/jobs/job_ok1":
            if not self._token_ok():
                return self._send(401, {"error": {"code": "UNAUTHORIZED", "retryable": False}})
            return self._send(200, {"job_id": "job_ok1", "state": "done", "profile": "std.image.standard@1",
                                    "artifacts": [], "error": None})
        if path == "/engine/v1/jobs":
            if not self._token_ok():
                return self._send(401, {"error": {"code": "UNAUTHORIZED", "retryable": False}})
            return self._send(200, {"items": [], "total": 0})
        if path == "/engine/v1/jobs/job_ok1/events":
            sse = (
                "id: 1\nevent: job.state\ndata: {\"seq\":1,\"type\":\"job.state\",\"job_id\":\"job_ok1\",\"state\":\"queued\"}\n\n"
                "id: 2\nevent: job.state\ndata: {\"seq\":2,\"type\":\"job.state\",\"job_id\":\"job_ok1\",\"state\":\"done\"}\n\n"
            )
            return self._send(200, sse, ctype="text/event-stream")
        if path.startswith("/engine/v1/assets/"):
            if not self._token_ok():
                return self._send(401, {"error": {"code": "UNAUTHORIZED", "retryable": False}})
            sha = path.rsplit("/", 1)[-1]
            data = b"0123456789abcdef"
            rng = self.headers.get("Range")
            if rng == "bytes=0-3":
                self.send_response(206)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Range", f"bytes 0-3/{len(data)}")
                self.send_header("Content-Length", "4")
                self.end_headers()
                self.wfile.write(data[:4])
                return None
            return self._send(200, data, ctype="application/octet-stream")
        return self._send(404, {"error": {"code": "NOT_FOUND"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        path = self.path.split("?", 1)[0]
        if path == "/socket/v1/attach":
            payload = json.loads(raw or b"{}")
            if payload.get("plug") != "native.v1":
                return self._send(415, {"error": {"code": "PLUG_UNSUPPORTED"}})
            return self._send(201, {
                "session_id": "ses_native1", "token": "tok_native_0123456789",
                "socket_protocol": "tup/1", "plug": "native.v1",
                "mount": "/plug/native/v1", "engine_base": "/engine/v1",
                "socket_id": "sock_test0001", "expires_at": "2026-12-18T00:00:00+00:00",
                "agreed": [{"profile": "std.image.standard@1", "state": "accepted",
                            "tier": "balanced", "downgrades": []}],
                "rejected": [], "notes": [], "lease": {"priority": "normal", "concurrency": 1},
            })
        if not self._token_ok():
            return self._send(401, {"error": {"code": "UNAUTHORIZED", "retryable": False}})
        if path == "/engine/v1/quote":
            body = json.loads(raw or b"{}")
            return self._send(200, {"feasible": True, "profile": body.get("profile"),
                                    "tier": "balanced", "normalized": {},
                                    "estimate": {"class": "seconds", "eta_sec": [10, 60]},
                                    "warnings": [], "alternatives": []})
        if path == "/engine/v1/jobs":
            body = json.loads(raw or b"{}")
            return self._send(202, {"job_id": "job_new1", "state": "queued",
                                    "profile": body.get("profile"), "tier": "balanced",
                                    "priority": "normal",
                                    "tasks": [{"task_id": "t1", "role": "primary"}],
                                    "accepted_at": "2026-12-17T12:00:00+00:00",
                                    "downgrades": [],
                                    "events_url": "/engine/v1/jobs/job_new1/events"})
        if path == "/engine/v1/jobs/job_new1/cancel":
            return self._send(200, {"job_id": "job_new1", "state": "canceled"})
        if path == "/engine/v1/assets":
            # multipart: pull the bytes after the first blank line
            marker = b"\r\n\r\n"
            idx = raw.find(marker)
            content = raw[idx + 4:] if idx >= 0 else raw
            cut = content.rfind(b"\r\n--")
            if cut > 0:
                content = content[:cut]
            import hashlib
            sha = hashlib.sha256(content).hexdigest()
            return self._send(201, {"asset": f"asset://sha256:{sha}", "sha256": sha,
                                    "bytes": len(content), "media_type": "image",
                                    "metadata": {}, "deduplicated": False})
        return self._send(404, {"error": {"code": "NOT_FOUND"}})


class NativeSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), NativeHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TELA_DOCK_ENDPOINT"] = f"http://127.0.0.1:{self.port}"
        self.env["TELA_SOCKET_FILE"] = str(Path(self.tmp.name) / "sockets.json")
        self.env["TELA_SKILL_SESSION_FILE"] = str(Path(self.tmp.name) / "session.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            env=self.env, capture_output=True, text=True, timeout=30,
        )

    def test_attach_prefers_native(self):
        r = self.run_cli("attach")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["attached"])
        self.assertEqual(d["plug"], "native.v1")
        self.assertEqual(d["mount"], "/plug/native/v1")
        self.assertEqual(d["session_id"], "ses_native1")

    def _attach(self):
        r = self.run_cli("attach")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_capabilities_reads_manifest(self):
        self._attach()
        r = self.run_cli("capabilities")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["manifest"]["protocol"], "tep/1")
        ids = [p["id"] for p in d["profiles"]]
        self.assertIn("std.image.standard@1", ids)
        self.assertEqual(d["pending"], [])

    def test_doctor_native(self):
        self._attach()
        r = self.run_cli("doctor")
        d = json.loads(r.stdout)
        self.assertEqual(d["plug"], "native.v1")
        self.assertTrue(d["ready"])
        self.assertTrue(any("manifest" in x for x in [d["profile_source"]]))

    def test_quote_and_submit(self):
        self._attach()
        q = self.run_cli("quote", "--profile", "std.image.standard@1",
                         "--param", "prompt=hello")
        self.assertEqual(q.returncode, 0, q.stderr)
        self.assertTrue(json.loads(q.stdout)["feasible"])

        s = self.run_cli("submit", "--profile", "std.image.standard@1",
                         "--param", "prompt=hello")
        self.assertEqual(s.returncode, 0, s.stderr)
        d = json.loads(s.stdout)
        self.assertEqual(d["job_id"], "job_new1")
        self.assertEqual(d["state"], "queued")

    def test_jobs_get_and_list(self):
        self._attach()
        g = self.run_cli("jobs", "job_ok1")
        self.assertEqual(g.returncode, 0, g.stderr)
        self.assertEqual(json.loads(g.stdout)["state"], "done")
        l = self.run_cli("jobs", "--state", "active")
        self.assertEqual(l.returncode, 0, l.stderr)

    def test_events_stream(self):
        self._attach()
        e = self.run_cli("events", "job_ok1", "--timeout", "5")
        self.assertEqual(e.returncode, 0, e.stderr)
        self.assertIn("job.state", e.stdout)
        self.assertIn("done", e.stdout)

    def test_cancel(self):
        self._attach()
        c = self.run_cli("cancel", "job_new1")
        self.assertEqual(c.returncode, 0, c.stderr)
        self.assertEqual(json.loads(c.stdout)["state"], "canceled")

    def test_assets_upload_download(self):
        self._attach()
        src = Path(self.tmp.name) / "in.bin"
        src.write_bytes(b"0123456789abcdef")
        u = self.run_cli("assets", "upload", str(src))
        self.assertEqual(u.returncode, 0, u.stderr)
        up = json.loads(u.stdout)
        self.assertTrue(up["asset"].startswith("asset://sha256:"))

        out = Path(self.tmp.name) / "out.bin"
        d = self.run_cli("assets", "download", up["asset"], "--out", str(out))
        self.assertEqual(d.returncode, 0, d.stderr)
        self.assertTrue(out.is_file())
        self.assertEqual(out.read_bytes(), b"0123456789abcdef")


FAKE_DOCK = '''\
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        if self.path == "/.well-known/engine-socket":
            body = json.dumps({"socket_protocol": "tup/1", "socket_id": "fake_boot",
                               "plugs": [], "scope": ["local"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


class FatSkillBootTests(unittest.TestCase):
    """TSK-1 S3: fat skill boots its bundled Dock idempotently and reuses it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skill = self.root / "tela-engine"
        (self.skill / "scripts").mkdir(parents=True)
        (self.skill / "assets" / "teladock").mkdir(parents=True)
        shutil.copy2(CLI, self.skill / "scripts" / "tela.py")
        self.env = os.environ.copy()
        # isolate discovery: no endpoint override, no shared socket file
        self.env.pop("TELA_DOCK_ENDPOINT", None)
        self.env.pop("TELA_NO_BOOT", None)
        self.env["TELA_SOCKET_FILE"] = str(self.root / "sockets.json")
        self.env["TELA_SKILL_SESSION_FILE"] = str(self.root / "session.json")
        self.env["TELA_SKILL_ROOT"] = str(self.skill)
        self.env["TELA_BOOT_PORT"] = "17909"
        self.port = 17909
        self.pid: int | None = None

    def tearDown(self):
        if self.pid:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/PID", str(self.pid)],
                               capture_output=True)
            else:
                try:
                    os.kill(self.pid, 9)
                except OSError:
                    pass
        self.tmp.cleanup()

    def _write_bundle(self):
        (self.skill / "assets" / "bundle.json").write_text(json.dumps({
            "schema": "teladock-bundle/1", "skill_version": "0.0-test",
            "dock": {"entry": "assets/teladock/run_dock.py", "default_port": 17909},
            "plugins": [],
        }), encoding="utf-8")

    def _run(self, *args, timeout=60):
        return subprocess.run(
            [sys.executable, str(self.skill / "scripts" / "tela.py"), *args],
            env=self.env, capture_output=True, text=True, timeout=timeout,
        )

    def test_boot_requires_fat_package(self):
        r = self._run("boot")
        self.assertEqual(r.returncode, 1)
        self.assertIn("fat skill", json.loads(r.stdout)["error"])

    def test_boot_spawns_then_reuses(self):
        self._write_bundle()
        (self.skill / "assets" / "teladock" / "run_dock.py").write_text(
            FAKE_DOCK, encoding="utf-8")

        # first trigger: spawn the bundled Dock and wait for tup/1
        r1 = self._run("boot", "--timeout", "30")
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        d1 = json.loads(r1.stdout)
        self.assertTrue(d1["booted"])
        self.assertFalse(d1["reused"])
        self.assertEqual(d1["endpoint"], f"http://127.0.0.1:{self.port}")
        self.pid = d1["pid"]
        self.assertTrue(self.pid)

        # second trigger (new process): must reuse, not spawn again
        r2 = self._run("boot", "--timeout", "30")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        d2 = json.loads(r2.stdout)
        self.assertTrue(d2["reused"])
        self.assertEqual(d2["endpoint"], d1["endpoint"])
        self.assertIn(d2["reason"], ("discovered", "lock-alive"))
        # single-instance arbitration: the second run must not have spawned
        self.assertFalse(d2["booted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
