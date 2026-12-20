# -*- coding: utf-8 -*-
"""Contract tests for the tep-server plugin (TEP-1 / TUP-1 S3, native.v1)."""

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


class FakeTela:
    """Minimal in-memory Tela v0.5.3 behaviour behind httpx.MockTransport."""

    def __init__(self) -> None:
        self.paused = False
        self.task_running = False
        self.queue: list[dict] = []
        self.active: dict | None = None
        self.history: dict[str, dict] = {}
        self.uploads: dict[str, dict] = {}
        self.generate_calls: list[tuple[str, dict]] = []
        self.delete_calls: list[str] = []
        self.preview_ok = True
        self.preview_reasons: list[str] = []
        self.vram_free_gb = 12.0
        self.polish_ok = True
        self.recipes = [
            {"id": "builtin_lightx2v8", "name": "LightX2V 8步官方极速",
             "target_task": "video", "schema_version": 2,
             "params": {"prefer_role": "fl2va", "sampler": "euler", "steps": 8,
                        "cfg": 1.0, "shift": "6/3", "knots": "", "spark_mode": "on",
                        "step_cache": "off", "lora": "auto_lightx2v",
                        "lora_strength": 1.0, "aspect": "16:9", "mp": "0.98",
                        "seconds": 5}},
            {"id": "builtin_image_2k", "name": "H3-Image 2K 商业精图",
             "target_task": "image", "schema_version": 2,
             "params": {"aspect": "3:4", "megapixels": "4mp"}},
        ]

    # -- helpers -----------------------------------------------------------
    def status(self) -> dict:
        return {
            "version": "0.5.3",
            "integrity": {"ok": True, "stage": "local"},
            "config": {},
            "queue": {"paused": self.paused, "pending_count": len(self.queue),
                      "total_queued": len(self.queue) + (1 if self.active else 0),
                      "history_count": len(self.history)},
            "task": {"running": self.task_running},
            "video_size_map": {"0.98": {"16:9": "928x544"}, "0.5": {"16:9": "704x416"}},
            "image_size_map": {"9:16|4mp": "1536x2720"},
            "env": {
                "gpus": [{"index": 0, "name": "FakeGPU", "vram_total_gb": 12.0,
                          "vram_free_gb": self.vram_free_gb, "driver_version": "1.0",
                          "gpu_cc": 89}],
                "ram_avail_gb": 32.0,
                "active_gpu_device": 0,
            },
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/status":
            return httpx.Response(200, json=self.status())
        if path == "/api/hw":
            return httpx.Response(200, json={
                "ok": True,
                "gpu": {"ok": True, "util": 1.0},
                "cpu": {"pct": 0.0},
                "ram": {"used_gb": 1.0, "total_gb": 64.0, "pct": 1.0},
                "task": {"running": self.task_running, "title": "", "progress": ""},
                "run": {"text": "", "detail": "", "has_run": False},
            })
        if path == "/api/queue":
            return httpx.Response(200, json={
                "paused": self.paused,
                "active": self.active,
                "pending": list(self.queue),
                "pending_count": len(self.queue),
                "total_queued": len(self.queue) + (1 if self.active else 0),
                "history_count": len(self.history),
            })
        if path == "/api/recipes":
            return httpx.Response(200, json={"recipes": list(self.recipes)})
        if path == "/api/polish-prompt":
            if not self.polish_ok:
                return httpx.Response(400, json={"detail": "尚未配置大模型接口"})
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json={"prompt": f"POLISHED({body.get('mode')}): {body.get('raw_text')}"})
        if path == "/api/preview-cmd":
            body = json.loads(request.content.decode("utf-8"))
            ready = self.preview_ok
            return httpx.Response(200, json={
                "readiness": {"ready": ready,
                              "reasons": [] if ready else (self.preview_reasons or ["missing model"])},
                "step_desc": "test-plan",
                "effective": {"step_desc": "test-plan"},
                "task": body.get("task"),
            })
        if path.startswith("/api/generate/"):
            kind = path.rsplit("/", 1)[-1]
            body = json.loads(request.content.decode("utf-8"))
            self.generate_calls.append((kind, body))
            task = {"id": f"20261217_000000_{len(self.generate_calls):06d}",
                    "kind": kind, "status": "queued", "title": "t"}
            self.queue.append(task)
            return httpx.Response(200, json={"ok": True, "queued": 1, "tasks": [task],
                                             "queue": {}, "auto_shutdown": {}})
        if path == "/api/task/cancel":
            if self.active:
                self._finish_active("canceled", error="")
            return httpx.Response(200, json={"ok": True})
        if path.startswith("/api/queue/") and request.method == "DELETE":
            tid = path.rsplit("/", 1)[-1]
            self.delete_calls.append(tid)
            before = len(self.queue)
            self.queue = [t for t in self.queue if t.get("id") != tid]
            if len(self.queue) == before:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"ok": True, "action": "removed_pending",
                                             "task": {}, "queue": {}})
        if path == "/api/upload":
            # multipart: extract filename + bytes crudely
            raw = request.content
            name = "upload.bin"
            idx = raw.find(b'filename="')
            if idx >= 0:
                end = raw.find(b'"', idx + 10)
                name = raw[idx + 10:end].decode("utf-8", "replace")
            marker = b"\r\n\r\n"
            start = raw.find(marker)
            body = raw[start + 4:]
            cut = body.rfind(b"\r\n--")
            content = body[:cut] if cut > 0 else body
            import hashlib
            sha = hashlib.sha256(content).hexdigest()
            url = f"/outputs/uploads/{name}"
            self.uploads[sha] = {"name": name, "url": url}
            return httpx.Response(200, json={"ok": True, "path": f"C:/fake/{name}",
                                             "url": url, "filename": name,
                                             "media_type": "image", "sha256": sha,
                                             "deduplicated": False, "meta": {}})
        if path.startswith("/api/history/"):
            tid = path.rsplit("/", 1)[-1]
            item = self.history.get(tid)
            if item is None:
                return httpx.Response(404, json={"detail": "找不到指定任务记录"})
            return httpx.Response(200, json={"ok": True, "task": item})
        if path == "/api/history":
            return httpx.Response(200, json={"items": list(self.history.values()),
                                             "total": len(self.history)})
        return httpx.Response(404, json={"detail": f"unmocked {path}"})

    # -- test drivers ------------------------------------------------------
    def start_active(self, task_id: str) -> None:
        self.queue = [t for t in self.queue if t.get("id") != task_id]
        self.active = {"id": task_id, "kind": "image", "status": "running",
                       "title": "t", "progress_text": "渲染 42%"}
        self.task_running = True

    def _finish_active(self, status: str, error: str = "") -> None:
        task = self.active or {"id": "x"}
        self.active = None
        self.task_running = False
        self.history[task["id"]] = {
            "id": task["id"], "kind": task.get("kind", "image"), "status": status,
            "title": "t", "prompt": "", "error": error,
            "result_url": "/outputs/images/done.png" if status == "done" else "",
            "output_rel": "done.png" if status == "done" else "",
            "output_name": "done.png" if status == "done" else "",
            "output_path": "", "elapsed_sec": 12.5, "elapsed_text": "12.5 秒",
        }

    def finish_done(self, task_id: str) -> None:
        if self.active and self.active.get("id") == task_id:
            self._finish_active("done")
        else:
            self.queue = [t for t in self.queue if t.get("id") != task_id]
            self.history[task_id] = {
                "id": task_id, "kind": "image", "status": "done", "title": "t",
                "prompt": "", "error": "", "result_url": "/outputs/images/done.png",
                "output_rel": "done.png", "output_name": "done.png", "output_path": "",
                "elapsed_sec": 5.0, "elapsed_text": "5 秒",
            }


class TepServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["TELA_SOCKET_FILE"] = str(Path(self.tmp.name) / "sockets.json")
        os.environ["TELA_SOCKET_ASSET_DIR"] = str(Path(self.tmp.name) / "socket-assets")
        os.environ["TELA_TEP_ASSET_DIR"] = str(Path(self.tmp.name) / "tep-assets")
        os.environ["TELA_TEP_JOB_FILE"] = str(Path(self.tmp.name) / "tep-jobs.json")
        os.environ["TELA_DOCK_REGISTRY"] = str(Path(self.tmp.name) / "registry.json")

        cfg = DockConfig.load({"port": 17900, "host": "127.0.0.1", "headless": False})
        self.host = DockHost(cfg)
        # registry.json is shared with the legacy-only suite, which disables
        # tep-server; make sure this suite runs with it enabled.
        self.host.set_plugin_enabled("tep-server", True)
        self.host.engine.tela_port = 17860
        self.host.engine.version = "0.5.3"
        self.host.engine.state = "ready"

        async def fake_probe():
            return 17860, {"version": "0.5.3"}

        self.host.engine.probe = fake_probe

        self.tela = FakeTela()
        self.host.client = httpx.AsyncClient(transport=httpx.MockTransport(self.tela.handle))
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.host.app),
            base_url="http://127.0.0.1:17900",
        )

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.host.client.aclose()
        await self.host.shutdown()
        for key in ("TELA_SOCKET_FILE", "TELA_SOCKET_ASSET_DIR",
                    "TELA_TEP_ASSET_DIR", "TELA_TEP_JOB_FILE",
                    "TELA_DOCK_REGISTRY"):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    async def _session(self, **overrides) -> dict:
        payload = {
            "protocol": "tep/1",
            "host": {"app_id": "test", "name": "tep-contract", "version": "1.0"},
            "wants": [{"profile": "std.image.standard@1", "tiers": ["balanced"]}],
            "constraints": {"egress": "local", "priority": "normal"},
        }
        payload.update(overrides)
        r = await self.client.post("/engine/v1/sessions", json=payload)
        assert r.status_code == 201, r.text
        return r.json()

    def _auth(self, sess: dict) -> dict:
        return {"Authorization": f"Bearer {sess['token']}"}

    # ---------- manifest / schema ----------
    async def test_manifest(self):
        r = await self.client.get("/engine/v1/manifest")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["protocol"], "tep/1")
        self.assertTrue(d["state"]["ready"])
        ids = [p["id"] for p in d["profiles"]]
        self.assertIn("std.image.standard@1", ids)
        self.assertIn("std.video.fl2va@1", ids)
        self.assertTrue(d["integrity"]["ok"])
        self.assertTrue(d["integrity"]["manifest_sha256"])
        self.assertEqual(d["policy"]["egress"], ["local"])
        self.assertEqual(d["limits"]["max_asset_bytes"], 64 * 1024 * 1024)
        # live enums from the fake engine
        self.assertIn("0.98", d["live_enums"]["video_megapixels"])

    async def test_schema_endpoint(self):
        r = await self.client.get("/engine/v1/schemas/std.image.standard@1")
        self.assertEqual(r.status_code, 200)
        self.assertIn("schema", r.headers.get("content-type", ""))
        schema = r.json()
        self.assertIn("prompt", schema["properties"])
        self.assertFalse(schema["additionalProperties"])
        missing = await self.client.get("/engine/v1/schemas/nope@1")
        self.assertEqual(missing.status_code, 404)

    async def test_manifest_alias_mount(self):
        r = await self.client.get("/plug/native/v1/manifest")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["protocol"], "tep/1")

    # ---------- sessions ----------
    async def test_session_negotiation(self):
        sess = await self._session()
        self.assertEqual(sess["protocol"], "tep/1")
        self.assertEqual(len(sess["agreed"]), 1)
        self.assertEqual(sess["agreed"][0]["state"], "accepted")

    async def test_session_partial_and_rejected(self):
        sess = await self._session(wants=[
            {"profile": "std.image.standard@1"},
            {"profile": "std.nope@9"},
        ])
        self.assertEqual(len(sess["agreed"]), 1)
        self.assertEqual(sess["rejected"][0]["reason"], "PROFILE_UNSUPPORTED")

    async def test_session_no_common_profile(self):
        r = await self.client.post("/engine/v1/sessions", json={
            "protocol": "tep/1", "wants": [{"profile": "std.nope@9"}],
        })
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "NO_COMMON_PROFILE")

    async def test_session_egress_cloud_rejected(self):
        r = await self.client.post("/engine/v1/sessions", json={
            "protocol": "tep/1", "constraints": {"egress": "cloud"},
        })
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "EGRESS_NOT_SATISFIED")

    async def test_session_not_ready_when_paused(self):
        self.tela.paused = True
        r = await self.client.post("/engine/v1/sessions", json={"protocol": "tep/1"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["error"]["code"], "ENGINE_PAUSED")
        self.tela.paused = False

    async def test_jobs_require_token(self):
        r = await self.client.get("/engine/v1/jobs")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["error"]["code"], "UNAUTHORIZED")

    # ---------- quote ----------
    async def test_quote_ok(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/quote", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "a cat", "aspect": "9:16", "megapixels": "4mp"},
        })
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["feasible"])
        self.assertEqual(d["normalized"]["aspect"], "9:16")
        self.assertIn("eta_sec", d["estimate"])

    async def test_quote_param_invalid(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/quote", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x", "batch_count": 99},
        })
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "PARAM_INVALID")

    async def test_quote_preflight_not_ready(self):
        sess = await self._session()
        self.tela.preview_ok = False
        self.tela.preview_reasons = ["缺少模型 foo"]
        r = await self.client.post("/engine/v1/quote", headers=self._auth(sess), json={
            "profile": "std.image.standard@1", "params": {"prompt": "x"},
        })
        self.assertEqual(r.status_code, 422)
        self.assertIn("缺少模型", r.json()["error"]["message"])
        self.tela.preview_ok = True

    async def test_quote_insufficient_vram(self):
        sess = await self._session()
        self.tela.vram_free_gb = 1.0
        r = await self.client.post("/engine/v1/quote", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "inputs": {"first_frame": "asset://sha256:" + "0" * 64},
            "params": {"prompt": "x"},
        })
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "INSUFFICIENT_VRAM")
        self.tela.vram_free_gb = 12.0

    # ---------- submit / job lifecycle ----------
    async def test_submit_and_lifecycle(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "idempotency_key": "k1",
            "profile": "std.image.standard@1",
            "params": {"prompt": "a cat", "aspect": "9:16"},
            "output": {"namespace": "drama/ep01"},
        })
        self.assertEqual(r.status_code, 202, r.text)
        d = r.json()
        self.assertEqual(d["state"], "queued")
        job_id = d["job_id"]
        task_id = d["tasks"][0]["task_id"]

        # generate body translation
        kind, body = self.tela.generate_calls[-1]
        self.assertEqual(kind, "image")
        self.assertEqual(body["image_submode"], "standard")
        self.assertEqual(body["prompt"], "a cat")
        self.assertEqual(body["aspect"], "9:16")
        self.assertIn("out_name", body)
        self.assertTrue(body["out_name"].startswith("drama_ep01_"))

        # idempotent replay
        again = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "idempotency_key": "k1",
            "profile": "std.image.standard@1",
            "params": {"prompt": "a cat", "aspect": "9:16"},
            "output": {"namespace": "drama/ep01"},
        })
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.headers.get("idempotent-replayed"), "true")
        self.assertEqual(again.json()["job_id"], job_id)

        # conflicting payload
        conflict = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "idempotency_key": "k1",
            "profile": "std.image.standard@1",
            "params": {"prompt": "a dog"},
        })
        self.assertEqual(conflict.status_code, 409)

        # queued job view
        view = await self.client.get(f"/engine/v1/jobs/{job_id}", headers=self._auth(sess))
        self.assertEqual(view.status_code, 200)
        self.assertEqual(view.json()["state"], "queued")

        # running
        self.tela.start_active(task_id)
        await state_poll(self.host)
        view = await self.client.get(f"/engine/v1/jobs/{job_id}", headers=self._auth(sess))
        self.assertEqual(view.json()["state"], "running")
        self.assertEqual(view.json()["progress"]["percent"], 42)

        # done + artifacts
        self.tela.finish_done(task_id)
        await state_poll(self.host)
        view = await self.client.get(f"/engine/v1/jobs/{job_id}", headers=self._auth(sess))
        d = view.json()
        self.assertEqual(d["state"], "done")
        self.assertEqual(len(d["artifacts"]), 1)
        self.assertEqual(d["artifacts"][0]["url"], "/outputs/images/done.png")
        self.assertIsNone(d["error"])

        # list
        listing = await self.client.get("/engine/v1/jobs?state=done",
                                        headers=self._auth(sess))
        self.assertEqual(listing.status_code, 200)
        self.assertTrue(any(i["job_id"] == job_id for i in listing.json()["items"]))

        # foreign session cannot see the job
        other = await self._session()
        foreign = await self.client.get(f"/engine/v1/jobs/{job_id}",
                                        headers=self._auth(other))
        self.assertEqual(foreign.status_code, 404)

    async def test_submit_unknown_field(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1", "params": {"prompt": "x"}, "bogus": 1,
        })
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "PARAM_INVALID")

    async def test_submit_ignores_unknown_ext_namespace(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x"},
            "ext": {"unknown_vendor": {"a": 1}},
        })
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        self.assertNotIn("unknown_vendor", body)

    async def test_submit_ext_tela_passthrough(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x"},
            "ext": {"tela": {"steps": 12, "sampler": "euler"}},
        })
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        self.assertEqual(body["steps"], 12)
        self.assertEqual(body["sampler"], "euler")

    # ---------- v0.5.7 recipe passthrough ----------
    async def _upload_ref(self, sess: dict, name: str = "f.png") -> str:
        up = await self.client.post("/engine/v1/assets", headers=self._auth(sess),
                                    files={"file": (name, b"fake-bytes", "image/png")})
        return up.json()["asset"]

    async def test_schema_video_exposes_recipe_enum(self):
        r = await self.client.get("/engine/v1/schemas/std.video.fl2va@1")
        self.assertEqual(r.status_code, 200)
        schema = r.json()
        recipe = schema["properties"].get("recipe")
        self.assertIsNotNone(recipe, "video schema must expose recipe")
        self.assertIn("builtin_lightx2v8", recipe.get("enum") or [])

    async def test_submit_video_recipe_expands_slots(self):
        sess = await self._session()
        ref = await self._upload_ref(sess)
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "inputs": {"first_frame": ref},
            "params": {"prompt": "ep01 opening", "recipe": "builtin_lightx2v8",
                       "seconds": 4},
        })
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        # recipe sampling knobs grafted onto the engine body
        self.assertEqual(body["steps"], 8)
        self.assertEqual(body["sampler"], "euler")
        self.assertEqual(body["cfg"], 1.0)
        self.assertEqual(body["shift"], "6/3")
        self.assertEqual(body["spark_mode"], "on")
        self.assertEqual(body["step_cache"], "off")
        self.assertEqual(body["lora"], "auto_lightx2v")
        # explicit caller param beats the recipe default (5 -> 4)
        self.assertEqual(body["seconds"], 4)
        self.assertEqual(body["video_submode"], "fl2va")

    async def test_submit_recipe_explicit_param_wins(self):
        sess = await self._session()
        ref = await self._upload_ref(sess)
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "inputs": {"first_frame": ref},
            "params": {"prompt": "p", "recipe": "builtin_lightx2v8", "steps": 25},
        })
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        self.assertEqual(body["steps"], 25)  # explicit wins over recipe 8

    async def test_submit_unknown_recipe_rejected(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x", "recipe": "builtin_nope"},
        })
        self.assertEqual(r.status_code, 400)
        d = r.json()
        self.assertEqual(d["error"]["code"], "PARAM_INVALID")
        self.assertIn("builtin_lightx2v8", d["error"]["details"].get("available") or [])

    async def test_submit_recipe_kind_mismatch_rejected(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x", "recipe": "builtin_lightx2v8"},
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("targets 'video'", r.json()["error"]["message"])

    async def test_quote_recipe_note(self):
        sess = await self._session()
        ref = await self._upload_ref(sess)
        r = await self.client.post("/engine/v1/quote", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "inputs": {"first_frame": ref},
            "params": {"prompt": "p", "recipe": "builtin_lightx2v8"},
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(any("builtin_lightx2v8" in w for w in r.json()["warnings"]))

    # ---------- scene translator ----------
    async def test_translate_image_scene(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"summary": "夜晚雨巷，霓虹反光", "intent": "image",
                      "aspect": "9:16", "seed": 7},
        })
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["profile"], "std.image.standard@1")
        self.assertEqual(d["params"]["prompt"], "夜晚雨巷，霓虹反光")
        self.assertEqual(d["params"]["aspect"], "9:16")
        self.assertEqual(d["params"]["seed"], 7)
        self.assertEqual(d["prompt"]["channel"], "none")
        self.assertEqual(d["job_template"]["profile"], "std.image.standard@1")

    async def test_translate_video_recipe_with_polish(self):
        sess = await self._session()
        ref = await self._upload_ref(sess)
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"summary": "主角推门走入旧宅", "intent": "video",
                      "recipe": "builtin_lightx2v8", "refs": [ref], "seconds": 4},
            "polish": True,
        })
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["profile"], "std.video.fl2va@1")
        # official prompt channel hooked in
        self.assertEqual(d["prompt"]["channel"], "polish-prompt")
        self.assertTrue(d["prompt"]["final"].startswith("POLISHED(video_fl2va):"))
        self.assertEqual(d["inputs"]["first_frame"], ref)
        self.assertEqual(d["recipe"]["id"], "builtin_lightx2v8")
        self.assertIn("steps", d["recipe"]["expanded"])
        self.assertEqual(d["params"]["seconds"], 4)
        # job_template is directly submit-able
        sub = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                     json=d["job_template"])
        self.assertEqual(sub.status_code, 202, sub.text)
        _, body = self.tela.generate_calls[-1]
        self.assertEqual(body["steps"], 8)
        self.assertEqual(body["video_submode"], "fl2va")

    async def test_translate_polish_failure_keeps_raw(self):
        sess = await self._session()
        self.tela.polish_ok = False
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"summary": "海边日出", "intent": "image"},
            "polish": True,
        })
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["prompt"]["channel"], "none")
        self.assertEqual(d["params"]["prompt"], "海边日出")
        self.assertTrue(any("polish-prompt unavailable" in w for w in d["warnings"]))

    async def test_translate_intent_recipe_mismatch(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"summary": "x", "intent": "image", "recipe": "builtin_lightx2v8"},
        })
        self.assertEqual(r.status_code, 422)
        self.assertIn("targets 'video'", r.json()["error"]["message"])

    async def test_translate_requires_summary(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"intent": "image"},
        })
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["details"].get("param"), "scene.summary")

    async def test_translate_drops_inapplicable_field_explicitly(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/translate", headers=self._auth(sess), json={
            "scene": {"summary": "x", "intent": "image", "seconds": 6},
        })
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertNotIn("seconds", d["params"])
        self.assertTrue(any("'seconds' not applicable" in w for w in d["warnings"]))

    async def test_translate_requires_token(self):
        r = await self.client.post("/engine/v1/translate", json={
            "scene": {"summary": "x"}})
        self.assertEqual(r.status_code, 401)

    async def test_cancel_queued_job(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1", "params": {"prompt": "x"},
        })
        job_id = r.json()["job_id"]
        task_id = r.json()["tasks"][0]["task_id"]
        c = await self.client.post(f"/engine/v1/jobs/{job_id}/cancel",
                                   headers=self._auth(sess), json={})
        self.assertEqual(c.status_code, 200)
        self.assertEqual(c.json()["state"], "canceled")
        self.assertIn(task_id, self.tela.delete_calls)

    async def test_cancel_running_job(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1", "params": {"prompt": "x"},
        })
        job_id = r.json()["job_id"]
        task_id = r.json()["tasks"][0]["task_id"]
        self.tela.start_active(task_id)
        await state_poll(self.host)
        c = await self.client.post(f"/engine/v1/jobs/{job_id}/cancel",
                                   headers=self._auth(sess), json={})
        self.assertEqual(c.status_code, 202)
        self.assertEqual(c.json()["state"], "canceling")
        await state_poll(self.host)
        view = await self.client.get(f"/engine/v1/jobs/{job_id}", headers=self._auth(sess))
        self.assertEqual(view.json()["state"], "canceled")

    async def test_not_ready_when_engine_down(self):
        self.host.engine.state = "off"
        self.host.engine.tela_port = 0

        async def dead_probe():
            return 0, {}

        self.host.engine.probe = dead_probe
        sess_resp = await self.client.post("/engine/v1/sessions", json={"protocol": "tep/1"})
        self.assertEqual(sess_resp.status_code, 503)
        self.assertEqual(sess_resp.json()["error"]["code"], "NOT_READY")
        self.host.engine.state = "ready"
        self.host.engine.tela_port = 17860

    # ---------- assets ----------
    async def test_asset_upload_download_range_and_scope(self):
        sess = await self._session()
        payload = b"0123456789abcdef"
        up = await self.client.post("/engine/v1/assets", headers=self._auth(sess),
                                    files={"file": ("a.png", payload, "image/png")})
        self.assertEqual(up.status_code, 201, up.text)
        d = up.json()
        self.assertTrue(d["asset"].startswith("asset://sha256:"))
        sha = d["sha256"]

        again = await self.client.post("/engine/v1/assets", headers=self._auth(sess),
                                       files={"file": ("a.png", payload, "image/png")})
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["deduplicated"])

        ranged = await self.client.get(f"/engine/v1/assets/{sha}",
                                       headers={**self._auth(sess), "Range": "bytes=0-3"})
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, b"0123")

        whole = await self.client.get(f"/engine/v1/assets/{sha}", headers=self._auth(sess))
        self.assertEqual(whole.status_code, 200)
        self.assertEqual(whole.content, payload)

        other = await self._session()
        denied = await self.client.get(f"/engine/v1/assets/{sha}",
                                       headers=self._auth(other))
        self.assertEqual(denied.status_code, 404)

    async def test_submit_with_asset_input_pushes_to_tela(self):
        sess = await self._session()
        payload = b"fake-image-bytes"
        up = await self.client.post("/engine/v1/assets", headers=self._auth(sess),
                                    files={"file": ("f.png", payload, "image/png")})
        ref = up.json()["asset"]
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "inputs": {"first_frame": ref},
            "params": {"prompt": "move"},
        })
        self.assertEqual(r.status_code, 202, r.text)
        kind, body = self.tela.generate_calls[-1]
        self.assertEqual(kind, "video")
        self.assertEqual(body["video_submode"], "fl2va")
        # D6: prefer the engine's absolute `path` (what the official UI sends);
        # the `/outputs/uploads/...` url is drive-relative and tela.exe rejects it.
        self.assertEqual(body["first_frame"], "C:/fake/f.png")
        self.assertEqual(body["audio_mode"], "generate")

    async def test_submit_missing_required_input(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.video.fl2va@1",
            "params": {"prompt": "move"},
        })
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "PARAM_INVALID")

    async def test_submit_unknown_input_role(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess), json={
            "profile": "std.image.standard@1",
            "inputs": {"bogus_role": "asset://sha256:" + "0" * 64},
            "params": {"prompt": "x"},
        })
        self.assertEqual(r.status_code, 400)

    # ---------- tup integration ----------
    async def test_native_plug_in_hello_and_attach(self):
        hello = await self.client.get("/.well-known/engine-socket")
        plugs = [p["id"] for p in hello.json()["plugs"]]
        self.assertIn("native.v1", plugs)
        self.assertIn("legacy.v053", plugs)

        r = await self.client.post("/socket/v1/attach", json={
            "socket_protocol": "tup/1",
            "plug": "native.v1",
            "host": {"app_id": "test"},
            "constraints": {"egress": "local"},
        })
        self.assertEqual(r.status_code, 201, r.text)
        d = r.json()
        self.assertEqual(d["plug"], "native.v1")
        self.assertEqual(d["mount"], "/plug/native/v1")
        self.assertTrue(d["agreed"])
        # native attach must work without a live engine binding
        self.host.engine.tela_port = 0
        self.host.engine.state = "off"

        async def dead_probe():
            return 0, {}

        self.host.engine.probe = dead_probe
        r2 = await self.client.post("/socket/v1/attach", json={
            "socket_protocol": "tup/1", "plug": "native.v1", "host": {},
        })
        self.assertEqual(r2.status_code, 201)
        self.host.engine.tela_port = 17860
        self.host.engine.state = "ready"


    # ---------- v0.5.7: parameter dictionary + prompt validation ----------
    async def test_dictionary_index_no_token(self):
        r = await self.client.get("/engine/v1/dictionary")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        ids = [p["profile"] for p in d["profiles"]]
        self.assertIn("std.video.fl2va@1", ids)
        self.assertIn("std.image.standard@1", ids)
        self.assertIn("std.swap.ref2va@1", ids)
        self.assertIn("std.upscale@1", ids)
        self.assertIn("prompt_spec", d)

    async def test_dictionary_detail_ui_labels_and_groups(self):
        r = await self.client.get(
            "/engine/v1/dictionary/std.video.fl2va@1")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        by_name = {p["name"]: p for p in d["params"]}
        # UI-aligned granularity: sampling/frame/model params all exposed
        for name in ("steps", "cfg", "sampler", "aspect", "seconds",
                     "checkpoint", "dit_quant", "upscaler", "crf",
                     "batch_count", "prompt", "negative_prompt"):
            self.assertIn(name, by_name, f"{name} missing from dictionary")
        # every entry carries the UI label the operator sees
        steps = by_name["steps"]
        self.assertEqual(steps["label"], "步数 (0=自动)")
        self.assertEqual(steps["group"], "sampling")
        self.assertIn("sampling", d["groups"])
        # prompt grammar documented for external agents
        tokens = [s["token"] for s in d["prompt_spec"]["syntax"]]
        self.assertIn("<Picture N>", tokens)

    async def test_dictionary_unknown_profile_404(self):
        r = await self.client.get("/engine/v1/dictionary/nope@1")
        self.assertEqual(r.status_code, 404)

    async def test_dictionary_live_enum_recipe(self):
        r = await self.client.get(
            "/engine/v1/dictionary/std.video.fl2va@1")
        self.assertEqual(r.status_code, 200, r.text)
        by_name = {p["name"]: p for p in r.json()["params"]}
        recipe = by_name.get("recipe")
        self.assertIsNotNone(recipe)
        self.assertIn("enum", recipe)  # live from /api/recipes
        self.assertIn("builtin_lightx2v8", recipe["enum"])

    async def test_schema_exposes_ui_params(self):
        r = await self.client.get("/engine/v1/schemas/std.video.fl2va@1")
        self.assertEqual(r.status_code, 200, r.text)
        props = r.json()["properties"]
        # UI-aligned params must now be part of the accepted contract
        for name in ("steps", "cfg", "checkpoint", "crf", "pix_fmt",
                     "upscaler", "batch_count", "negative_prompt"):
            self.assertIn(name, props, f"{name} not in schema")

    async def test_submit_ui_param_reaches_engine_body(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                   json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "x", "steps": 12,
                       "checkpoint": "foo.safetensors",
                       "upscaler": "relayvsr", "batch_count": 2},
        })
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        self.assertEqual(body["steps"], 12)
        self.assertEqual(body["checkpoint"], "foo.safetensors")
        self.assertEqual(body["upscaler"], "relayvsr")
        self.assertEqual(body["batch_count"], 2)

    async def test_submit_omitted_ui_param_stays_engine_default(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                   json={"profile": "std.image.standard@1",
                                         "params": {"prompt": "x"}})
        self.assertEqual(r.status_code, 202, r.text)
        _, body = self.tela.generate_calls[-1]
        self.assertNotIn("steps", body)
        self.assertNotIn("upscaler", body)

    async def test_prompt_placeholder_overrun_rejected(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                   json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "character in <Picture 3>"},
            "inputs": {"reference_images": ["asset://sha256:aa"]},
        })
        self.assertEqual(r.status_code, 400, r.text)
        err = r.json()["error"]
        self.assertEqual(err["code"], "PARAM_INVALID")
        self.assertIn("<Picture 3>", err["message"])

    async def test_prompt_unknown_placeholder_rejected(self):
        sess = await self._session()
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                   json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "see <Picutre 1>"},
            "inputs": {"reference_images": ["asset://sha256:aa"]},
        })
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("unknown placeholder", r.json()["error"]["message"])

    async def test_prompt_placeholder_within_uploads_accepted(self):
        sess = await self._session()
        refs = []
        for i in range(2):
            up = await self.client.post(
                "/engine/v1/assets", headers=self._auth(sess),
                files={"file": (f"{i}.png", b"img" + bytes([i]), "image/png")})
            self.assertEqual(up.status_code, 201, up.text)
            refs.append(up.json()["asset"])
        r = await self.client.post("/engine/v1/jobs", headers=self._auth(sess),
                                   json={
            "profile": "std.image.standard@1",
            "params": {"prompt": "the person in <Picture 1> beside <Picture 2>"},
            "inputs": {"reference_images": refs},
        })
        self.assertEqual(r.status_code, 202, r.text)


async def state_poll(host) -> None:
    """Run one reconciliation pass of the tep poller synchronously."""
    tep = getattr(host, "_tep_server_state", None)
    assert tep is not None
    await tep.poll_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
