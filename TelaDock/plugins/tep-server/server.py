# -*- coding: utf-8 -*-
"""tep-server plugin: TEP-1 (TUP-1 S3, native.v1 backend).

Implements /engine/v1/* on the Dock:

  manifest / sessions / quote / jobs / jobs SSE / assets (register + Range)
  schemas (params_schema endpoints)

Strategy: all execution goes through Tela's own /api/generate/* queue so jobs
appear in the official task center. Asset references (asset://sha256:...) are
resolved to Tela upload URLs (/outputs/uploads/<name>) by pushing bytes through
POST /api/upload when needed. Job state is a Dock-side machine reconciled
against /api/queue (active) and /api/history (terminal), with a lightweight
SSE replay window.

All state lives in the Dock process; no Tela protected file is touched.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util as _ilu
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from fastapi import File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse

from dock.config import DATA_DIR

# Plugin modules are loaded without a package context (importlib file spec),
# so a relative import would fail; load profiles.py under a unique name.
_spec = _ilu.spec_from_file_location(
    "teladock_plugin_tep_server_profiles", Path(__file__).resolve().with_name("profiles.py"))
prof: Any = _ilu.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(prof)

PID = "tep-server"
TEP_BASE = "/engine/v1"
NATIVE_PLUG = "native.v1"
NATIVE_MOUNT = "/plug/native/v1"
SESSION_TTL_SEC = 12 * 3600
IDEMPOTENCY_WINDOW_SEC = 24 * 3600
JOB_TTL_SEC = 168 * 3600
EVENT_REPLAY_SEC = 300
HEX64 = re.compile(r"^[0-9a-f]{64}$")

ACTIVE_TASK_STATES = ("queued", "running")
TERMINAL_STATES = ("done", "failed", "canceled")

TEP_NOTES = [
    "tep/1 implemented in-process (native.v1 backend); jobs execute on Tela's /api/generate/* queue",
    "priority: Tela v0.5.3 queue has no per-job priority; interactive/batch mapped to normal with a note",
    "ext namespaces other than ext.tela are ignored (spec: must not reject)",
    "mcp.v1 pending TUP-1 S4; cloud scope / Locator pending TUP-1 S5",
]

# Role -> Tela body field for media inputs (kind-specific).
_ROLE_FIELD = {
    "std.image.standard@1": {"reference_images": "ref_images"},
    "std.video.fl2va@1": {"first_frame": "first_frame", "last_frame": "last_frame", "audio": "audio_file"},
    "std.swap.ref2va@1": {"role_image": "role_image", "guide_video": "guide_video",
                          "extra_reference_images": "extra_ref_images"},
    "std.upscale@1": {"input": "input_path"},
}


def _err(status: int, code: str, message: str, *, retryable: bool = False,
         details: dict[str, Any] | None = None, retry_after: int | None = None,
         extra_headers: dict[str, str] | None = None) -> JSONResponse:
    headers = dict(extra_headers or {})
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(status_code=status, headers=headers, content={"error": {
        "code": code, "message": message, "retryable": bool(retryable),
        "details": details or {}, "retry_after_sec": retry_after,
    }})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_digest(value: dict[str, Any]) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _slug(text: str, limit: int = 40) -> str:
    out = re.sub(r"[^a-zA-Z0-9_-]", "_", str(text or "")).strip("_")
    return out[:limit] or "tep"


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def _is_loopback(request: Request) -> bool:
    client = request.client
    return bool(client and client.host in ("127.0.0.1", "::1", "localhost"))


# ---------------------------------------------------------------------------
# engine-backed Tela client (sync-safe: uses the shared httpx AsyncClient)
# ---------------------------------------------------------------------------

class EngineClient:
    """Thin wrapper over host.client + host.engine with friendly errors."""

    def __init__(self, host: Any) -> None:
        self.host = host

    async def _binding(self) -> dict[str, Any]:
        found, _ = await self.host.engine.probe()
        eng = self.host.engine
        ready = bool(found) and eng.state in ("ready", "busy")
        return {"state": "ready" if ready else eng.state, "ready": ready,
                "tela_port": eng.tela_port, "version": eng.version}

    async def port(self) -> int:
        eng = self.host.engine
        if eng.tela_port and eng.state in ("ready", "busy"):
            return eng.tela_port
        found, _ = await eng.probe()
        return int(found or 0)

    async def get_json(self, path: str, *, params: dict[str, Any] | None = None,
                       timeout: float = 20.0) -> tuple[int, Any, str]:
        port = await self.port()
        if not port:
            return 0, None, "NO_ENGINE_BINDING"
        url = f"http://127.0.0.1:{port}{path}"
        try:
            resp = await self.host.client.get(url, params=params, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - surfaced as retryable
            return 0, None, type(exc).__name__
        payload: Any
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": resp.text[:500]}
        return resp.status_code, payload, ""

    async def post_json(self, path: str, body: dict[str, Any], *,
                        timeout: float = 30.0) -> tuple[int, Any, str]:
        port = await self.port()
        if not port:
            return 0, None, "NO_ENGINE_BINDING"
        url = f"http://127.0.0.1:{port}{path}"
        try:
            resp = await self.host.client.post(url, json=body, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            return 0, None, type(exc).__name__
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": resp.text[:500]}
        return resp.status_code, payload, ""

    async def upload_bytes(self, filename: str, content: bytes, content_type: str) -> tuple[int, Any, str]:
        """POST /api/upload with raw bytes (multipart)."""
        port = await self.port()
        if not port:
            return 0, None, "NO_ENGINE_BINDING"
        boundary = "----telaep" + secrets.token_hex(12)
        fname = filename or "asset.bin"
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{fname}"\r\n'
            f"Content-Type: {content_type or 'application/octet-stream'}\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        raw = head + content + tail
        url = f"http://127.0.0.1:{port}/api/upload"
        try:
            resp = await self.host.client.post(
                url, content=raw,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                timeout=60.0,
            )
        except Exception as exc:  # noqa: BLE001
            return 0, None, type(exc).__name__
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": resp.text[:500]}
        return resp.status_code, payload, ""

    async def status_payload(self) -> dict[str, Any]:
        code, payload, _ = await self.get_json("/api/status")
        return payload if code == 200 and isinstance(payload, dict) else {}

    async def hw_payload(self) -> dict[str, Any]:
        code, payload, _ = await self.get_json("/api/hw")
        return payload if code == 200 and isinstance(payload, dict) else {}

    # ---------- local GPU probe (nvidia-smi) ----------
    _smi_cache: dict[str, Any] = {"ts": 0.0, "gpus": []}

    @classmethod
    def local_gpus(cls) -> list[dict[str, Any]]:
        """Best-effort GPU list from nvidia-smi, cached for 10s.

        The engine's own probes (env.gpus /api/hw) can both come back empty
        while nvidia-smi itself works fine; this keeps manifest resources and
        the quote VRAM check populated in that case. Never raises.
        """
        now = time.time()
        if now - float(cls._smi_cache.get("ts") or 0) < 10.0:
            return list(cls._smi_cache.get("gpus") or [])
        gpus: list[dict[str, Any]] = []
        try:
            if shutil.which("nvidia-smi"):
                out = subprocess.run(
                    ["nvidia-smi",
                     "--query-gpu=index,name,memory.total,memory.used,driver_version,compute_cap",
                     "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=3,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                for line in (out.stdout or "").splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) < 5 or not parts[0].isdigit():
                        continue
                    total, used = int(parts[2] or 0), int(parts[3] or 0)
                    if total <= 0:
                        continue
                    cc = None
                    if len(parts) > 5 and parts[5]:
                        try:
                            cc = float(parts[5])
                        except ValueError:
                            cc = None
                    gpus.append({
                        "index": int(parts[0]),
                        "name": parts[1],
                        "vram_total_mb": total,
                        "vram_free_mb": max(0, total - used),
                        "driver_version": parts[4],
                        "compute_capability": cc,
                    })
        except Exception:  # noqa: BLE001 — probe is advisory only
            gpus = []
        cls._smi_cache = {"ts": now, "gpus": gpus}
        return gpus

    async def queue_payload(self) -> dict[str, Any]:
        code, payload, _ = await self.get_json("/api/queue")
        return payload if code == 200 and isinstance(payload, dict) else {}

    async def history_payload(self, task_id: str, *, attempts: int = 3) -> dict[str, Any]:
        for i in range(attempts):
            code, payload, _ = await self.get_json(f"/api/history/{task_id}")
            if code == 200 and isinstance(payload, dict) and payload.get("task"):
                return payload["task"]
            if code >= 500 or code == 0:
                await asyncio.sleep(0.4 * (i + 1))
        return {}

    async def history_list(self, kind: str = "", limit: int = 50) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if kind:
            params["kind"] = kind
        code, payload, _ = await self.get_json("/api/history", params=params)
        if code == 200 and isinstance(payload, dict) and isinstance(payload.get("items"), list):
            return payload["items"]
        return []

    async def preview_plan(self, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        code, payload, _ = await self.post_json("/api/preview-cmd",
                                                {"task": kind, "mode": "pro", "fresh": False,
                                                 "params": params})
        if code == 200 and isinstance(payload, dict):
            return payload
        return {}


# ---------------------------------------------------------------------------
# event log (seq-monotonic, replay window)
# ---------------------------------------------------------------------------

class EventLog:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: deque[dict[str, Any]] = deque(maxlen=512)
        self._seq = 0

    def append(self, etype: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            event = {"seq": self._seq, "ts": _now_iso(), "type": etype}
            event.update(payload)
            self._items.append(event)
            return event

    def since(self, last_seq: int | None) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._items)
        if last_seq is None:
            return []
        return [e for e in items if int(e.get("seq") or 0) > int(last_seq)]

    def replayable_since(self, last_seq: int) -> bool:
        with self._lock:
            if not self._items:
                return True
            oldest = int(self._items[0].get("seq") or 0)
            newest = int(self._items[-1].get("seq") or 0)
        if last_seq >= newest:
            return True
        # Window: if the requested gap is still inside retained items, replay.
        return last_seq >= oldest - 1


# ---------------------------------------------------------------------------
# plugin state
# ---------------------------------------------------------------------------

def _job_file_path() -> Path:
    override = os.environ.get("TELA_TEP_JOB_FILE")
    if override:
        return Path(override).expanduser().resolve()
    return DATA_DIR / "tep-jobs.json"


class SessionError(Exception):
    """Gate failure raised by TepState.handshake(); rendered via _err()."""

    def __init__(self, status: int, code: str, message: str, *,
                 retryable: bool = False, details: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}

    def to_response(self) -> JSONResponse:
        return _err(self.status, self.code, self.message,
                    retryable=self.retryable, details=self.details)


class TepState:
    def __init__(self, host: Any) -> None:
        self.host = host
        self.engine = EngineClient(host)
        self.events = EventLog()
        self.sessions: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self.idem: dict[str, dict[str, Any]] = {}
        self.assets: dict[str, dict[str, Any]] = {}
        asset_override = os.environ.get("TELA_TEP_ASSET_DIR")
        self.asset_dir = (Path(asset_override).expanduser().resolve()
                          if asset_override else DATA_DIR / "tep-assets")
        self.asset_dir.mkdir(parents=True, exist_ok=True)
        self.max_asset_bytes = int(host.adapter.get("max_asset_bytes", 64 * 1024 * 1024))
        self._poll_task: asyncio.Task | None = None
        self._upload_cache: dict[str, str] = {}  # sha -> absolute Tela path
        self._recipe_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._openapi_cache: tuple[float, dict[str, Any]] | None = None
        self.job_file = _job_file_path()
        self._load_jobs()
        self._load_uploads()

    # ---------- persistence ----------
    def _load_jobs(self) -> None:
        try:
            if self.job_file.is_file():
                raw = json.loads(self.job_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("jobs"), dict):
                    now = time.time()
                    for jid, job in raw["jobs"].items():
                        if isinstance(job, dict) and float(job.get("created_ts") or 0) + JOB_TTL_SEC > now:
                            self.jobs[jid] = job
        except Exception:
            pass

    def _save_jobs(self) -> None:
        try:
            self.job_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.job_file.with_name(self.job_file.name + ".tmp")
            tmp.write_text(json.dumps({"jobs": self.jobs}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.job_file)
        except Exception:
            pass

    def _load_uploads(self) -> None:
        """Rebuild sha->reference cache from Tela's upload hash index if present.

        Stores the ABSOLUTE path (the format the official UI uses and
        tela.exe accepts), not the drive-relative /outputs/uploads/ URL.
        """
        try:
            root = Path(self.host.cfg.tela_root)
            idx = root / "outputs" / "uploads" / ".sha256_index.json"
            if idx.is_file():
                raw = json.loads(idx.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for sha, name in raw.items():
                        if HEX64.fullmatch(str(sha)) and isinstance(name, str):
                            self._upload_cache[str(sha)] = str(
                                (root / "outputs" / "uploads" / name).resolve())
        except Exception:
            pass

    # ---------- sessions ----------
    def profile_ids(self) -> list[str]:
        return prof.profile_ids()

    def new_session(self, *, host_info: dict[str, Any], egress: str, priority: str,
                    agreed: list[dict[str, Any]]) -> dict[str, Any]:
        sid = "ses_" + secrets.token_hex(8)
        token = secrets.token_urlsafe(32)
        sess = {
            "session_id": sid,
            "token": token,
            "plug": NATIVE_PLUG,
            "host": host_info,
            "egress": egress,
            "priority": priority,
            "agreed": agreed,
            "created_at": time.time(),
            "expires_ts": time.time() + SESSION_TTL_SEC,
            "assets": set(),
            "jobs": set(),
        }
        self.sessions[token] = sess
        return sess

    def session_for(self, token: str) -> dict[str, Any] | None:
        sess = self.sessions.get(token)
        if not sess:
            return None
        if time.time() > sess["expires_ts"]:
            self.sessions.pop(token, None)
            return None
        return sess

    async def handshake(self, *, host_info: dict[str, Any], egress: str, priority: str,
                        wants: Any = None, require_ready: bool = True) -> dict[str, Any]:
        """TEP-1 session handshake shared by POST /engine/v1/sessions and the
        tup-socket native.v1 attach, so both mint the SAME bearer token the
        skill replays on /engine/v1/jobs. Raises SessionError on gate failure.
        """
        if require_ready:
            ready = await self.ready_state()
            if not ready.get("ready"):
                reason = str(ready.get("reason") or "")
                if reason == "engine_paused":
                    raise SessionError(503, "ENGINE_PAUSED", "queue paused by user", retryable=True)
                if reason == "integrity_failed":
                    raise SessionError(403, "INTEGRITY_FAILED", "engine integrity check failed")
                raise SessionError(503, "NOT_READY",
                                   f"engine not ready: {reason or 'unknown'}", retryable=True)
        if egress != "local":
            raise SessionError(422, "EGRESS_NOT_SATISFIED",
                               "this engine only serves local egress",
                               details={"policy_egress": ["local"], "requested_egress": egress})
        if priority not in ("interactive", "normal", "batch"):
            priority = "normal"
        if wants is None:
            wants = [{"profile": p} for p in prof.profile_ids()]
        if not isinstance(wants, list) or not wants:
            raise SessionError(400, "PARAM_INVALID", "wants must be a non-empty array")

        agreed: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        supported = set(prof.profile_ids())
        for want in wants:
            if not isinstance(want, dict):
                rejected.append({"profile": None, "reason": "PARAM_INVALID"})
                continue
            pid_key = str(want.get("profile") or "")
            if pid_key not in supported:
                rejected.append({"profile": pid_key, "reason": "PROFILE_UNSUPPORTED"})
                continue
            tiers_req = want.get("tiers") or []
            tier = "balanced"
            if isinstance(tiers_req, list):
                for t in tiers_req:
                    if t in prof.PROFILES[pid_key]["tiers"]:
                        tier = str(t)
                        break
            downgrades: list[str] = []
            if priority != "normal":
                downgrades.append("priority downgraded to normal (Tela queue is FIFO)")
            agreed.append({
                "requested": pid_key,
                "profile": pid_key,
                "state": "accepted",
                "tier": tier,
                "downgrades": downgrades,
            })
        if not agreed:
            raise SessionError(422, "NO_COMMON_PROFILE", "no common profile with engine",
                               details={"supported_profiles": sorted(supported)})

        sess = self.new_session(host_info=host_info, egress=egress,
                                priority=priority, agreed=agreed)
        return {
            "session": sess,
            "agreed": agreed,
            "rejected": rejected,
            "lease": {"priority": priority, "concurrency": 1, "max_queued": 20},
        }

    # ---------- readiness / manifest inputs ----------
    async def ready_state(self, *, status: dict[str, Any] | None = None,
                          hw: dict[str, Any] | None = None) -> dict[str, Any]:
        # D6: callers that already fetched status/hw pass them in so the cold
        # manifest path stops re-probing the engine 6x sequentially (~10s).
        if status is None:
            status = await self.engine.status_payload()
        integrity = status.get("integrity") or {}
        queue = status.get("queue") or {}
        if hw is None:
            hw = await self.engine.hw_payload()
        task = hw.get("task") or {}
        paused = bool(queue.get("paused"))
        integrity_ok = bool(integrity.get("ok", True))
        ready = bool(status) and integrity_ok and not paused and not task.get("running")
        state: dict[str, Any] = {
            "ready": ready,
            "paused": paused,
            "maintenance": False,
            "queue_depth": int(queue.get("total_queued") or 0),
            "active_job": None,
        }
        if not status:
            state["reason"] = "engine_unreachable"
        elif not integrity_ok:
            state["reason"] = "integrity_failed"
        elif paused:
            state["reason"] = "engine_paused"
        elif task.get("running"):
            state["reason"] = "engine_busy"
        return state

    async def resources(self, *, status: dict[str, Any] | None = None,
                        hw: dict[str, Any] | None = None) -> dict[str, Any]:
        if status is None:
            status = await self.engine.status_payload()
        env = status.get("env") or {}
        gpus = []
        for g in env.get("gpus") or []:
            if not isinstance(g, dict):
                continue
            gpus.append({
                "index": int(g.get("index") or 0),
                "name": str(g.get("name") or ""),
                "vram_total_mb": int(round(float(g.get("vram_total_gb") or 0) * 1024)),
                "vram_free_mb": int(round(float(g.get("vram_free_gb") or 0) * 1024)),
                "driver_version": str(g.get("driver_version") or ""),
                "compute_capability": g.get("gpu_cc"),
            })
        if not gpus:
            # env.gpus is populated by an nvidia-smi probe that can come back
            # empty under load; fall back to the /api/hw telemetry snapshot.
            hw = await self.engine.hw_payload()
            gpu = hw.get("gpu") or {}
            if isinstance(gpu, dict) and gpu.get("mem_total_gb"):
                gpus.append({
                    "index": int(gpu.get("device") or 0),
                    "name": "",
                    "vram_total_mb": int(round(float(gpu.get("mem_total_gb") or 0) * 1024)),
                    "vram_free_mb": int(round(max(0.0, float(gpu.get("mem_total_gb") or 0)
                                                  - float(gpu.get("mem_used_gb") or 0)) * 1024)),
                    "driver_version": "",
                    "compute_capability": None,
                })
        if not gpus:
            # Last resort: probe nvidia-smi from the Dock side (cached, advisory).
            gpus = self.engine.local_gpus()
        ram_free = env.get("ram_avail_gb")
        if ram_free is None:
            if hw is None:
                hw = await self.engine.hw_payload()
            ram = hw.get("ram") or {}
            if isinstance(ram, dict) and ram.get("total_gb"):
                ram_free = round(float(ram["total_gb"]) - float(ram.get("used_gb") or 0), 1)
        return {
            "gpus": gpus,
            "ram_free_gb": ram_free,
            "active_gpu": int(env.get("active_gpu_device") or 0),
        }

    async def live_maps(self, *, status: dict[str, Any] | None = None) -> dict[str, Any]:
        if status is None:
            status = await self.engine.status_payload()
        return {"video_size_map": status.get("video_size_map") or {},
                "image_size_map": status.get("image_size_map") or {}}

    async def recipe_list(self) -> list[dict[str, Any]]:
        """v0.5.7 builtin/custom recipes from GET /api/recipes (30s cache)."""
        now = time.monotonic()
        if self._recipe_cache and now - self._recipe_cache[0] < 30.0:
            return self._recipe_cache[1]
        try:
            code, payload, _ = await self.engine.get_json("/api/recipes", timeout=8.0)
            recipes = (payload or {}).get("recipes") if code == 200 else None
            if not isinstance(recipes, list):
                recipes = []
            recipes = [r for r in recipes if isinstance(r, dict) and r.get("id")]
        except Exception:
            recipes = []
        self._recipe_cache = (now, recipes)
        return recipes

    async def recipe_by_id(self, recipe_id: str) -> dict[str, Any] | None:
        for item in await self.recipe_list():
            if item.get("id") == recipe_id:
                return item

    async def openapi_params(self) -> dict[str, dict[str, Any]]:
        """Engine openapi per-profile param specs (60s cache); {} on failure."""
        now = time.monotonic()
        if self._openapi_cache and now - self._openapi_cache[0] < 60.0:
            return self._openapi_cache[1]
        out: dict[str, dict[str, Any]] = {}
        try:
            code, payload, _ = await self.engine.get_json("/openapi.json", timeout=8.0)
            schemas = ((payload or {}).get("components") or {}).get("schemas") or {}
            name_by_kind = {"image": "ImageGenReq", "video": "VideoGenReq",
                            "swap": "SwapGenReq", "upscale": "UpscaleReq"}
            for kind, sname in name_by_kind.items():
                props = ((schemas.get(sname) or {}).get("properties")) or {}
                out[kind] = {k: {kk: v[kk] for kk in ("type", "default", "enum",
                                                      "minimum", "maximum")
                                 if kk in v}
                             for k, v in props.items() if isinstance(v, dict)}
        except Exception:  # noqa: BLE001 - dictionary degrades gracefully
            out = {}
        self._openapi_cache = (now, out)
        return out
        return None

    # ---------- asset resolution ----------
    async def resolve_input(self, ref: Any, role: str, sess: dict[str, Any] | None) -> str:
        """Resolve asset:// or artifact:// (or plain local path) to a Tela path."""
        if not isinstance(ref, str) or not ref:
            raise prof.ParamError(f"input {role} must be a non-empty reference", {"role": role})
        if ref.startswith("asset://sha256:"):
            sha = ref[len("asset://sha256:"):]
            if not HEX64.fullmatch(sha):
                raise prof.ParamError(f"input {role} has malformed asset reference", {"role": role})
            return await self.upload_to_tela(sha, sess)
        if ref.startswith("artifact://"):
            rest = ref[len("artifact://"):]
            parts = rest.split("/", 1)
            if len(parts) != 2:
                raise prof.ParamError(f"input {role} has malformed artifact reference", {"role": role})
            job = self.jobs.get(parts[0])
            if not job:
                raise prof.ParamError(f"artifact job not found: {parts[0]}", {"role": role})
            art = next((a for a in job.get("artifacts") or [] if a.get("artifact_id") == parts[1]), None)
            if not art or not art.get("local_path"):
                raise prof.ParamError(f"artifact not found: {ref}", {"role": role})
            return str(art["local_path"])
        # Plain path (e.g. produced by the console) — validate existence loosely.
        return ref

    async def upload_to_tela(self, sha: str, sess: dict[str, Any] | None) -> str:
        cached = self._upload_cache.get(sha)
        if cached:
            return cached
        meta = self.assets.get(sha)
        path = self.asset_dir / sha
        if not meta or not path.is_file():
            raise prof.ParamError(f"asset not registered or file missing: {sha}",
                                  {"sha256": sha})
        code, payload, err = await self.engine.upload_bytes(
            meta.get("filename") or f"{sha[:12]}.bin", path.read_bytes(),
            meta.get("content_type") or "application/octet-stream",
        )
        if code not in (200, 201) or not isinstance(payload, dict):
            raise RuntimeError(f"asset push to Tela failed (HTTP {code or err})")
        # The official UI stores the absolute `path` as the reference. The
        # engine's `url` (/outputs/uploads/...) is drive-relative on Windows
        # and resolves to \outputs\... — tela.exe then reports
        # "no such reference image". Prefer path; derive an absolute path
        # from the URL as a fallback.
        ref = str(payload.get("path") or "")
        if not ref:
            url = str(payload.get("url") or "")
            if url:
                ref = str((Path(self.host.cfg.tela_root) / url.lstrip("/")).resolve())
        if not ref:
            raise RuntimeError("asset push to Tela returned no path/url")
        self._upload_cache[sha] = ref
        return ref

    # ---------- job machine ----------
    def register_job(self, job: dict[str, Any]) -> None:
        self.jobs[job["job_id"]] = job
        self._save_jobs()
        self._bus("job.created", {"job_id": job["job_id"], "profile": job.get("profile"),
                                  "state": job.get("state")})

    def _bus(self, topic: str, data: dict[str, Any]) -> None:
        """Publish to the host event bus (TDK-1 §4.2 job layer). Fire-and-forget."""
        bus = getattr(self.host, "events", None)
        if bus is None or not hasattr(bus, "publish"):
            return
        try:
            asyncio.create_task(bus.publish(topic, data))
        except RuntimeError:
            # No running loop (e.g. synchronous test drivers): drop, the TEP
            # SSE log already carries the same transition for /jobs events.
            pass

    def job_view(self, job: dict[str, Any], *, full: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "job_id": job["job_id"],
            "state": job["state"],
            "profile": job["profile"],
            "tier": job.get("tier", "balanced"),
            "priority": job.get("priority", "normal"),
            "progress": job.get("progress") or {"stage": "", "percent": 0, "message": ""},
            "created_at": job.get("created_at"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "elapsed_sec": job.get("elapsed_sec"),
            "artifacts": job.get("artifacts") or [],
            "error": job.get("error"),
            "events_url": f"{TEP_BASE}/jobs/{job['job_id']}/events",
        }
        if full:
            out["session_id"] = job.get("session_id")
            out["idempotency_key"] = job.get("idempotency_key")
            out["tela_task_id"] = job.get("tela_task_id")
            out["output"] = job.get("output")
            out["warnings"] = job.get("warnings") or []
        return out

    async def poll_once(self) -> None:
        """Reconcile Dock jobs against Tela queue/history."""
        if not self.jobs:
            return
        try:
            queue = await self.engine.queue_payload()
        except Exception:
            queue = {}
        active = queue.get("active")
        pending = queue.get("pending") or []
        pending_ids = {str(t.get("id")) for t in pending if isinstance(t, dict)}
        active_id = str(active.get("id")) if isinstance(active, dict) else ""

        for job in list(self.jobs.values()):
            state = job.get("state")
            if state in TERMINAL_STATES:
                continue
            tid = str(job.get("tela_task_id") or "")
            if not tid:
                continue
            if tid == active_id:
                self._mark_running(job, active)
            elif tid in pending_ids:
                self._mark_queued(job)
            else:
                # Not in queue: look for terminal history record.
                hist = await self.engine.history_payload(tid)
                if hist:
                    self._apply_history(job, hist)
                elif state in ("queued", "running") and job.get("missing_since") is None:
                    job["missing_since"] = time.time()
                elif job.get("missing_since") and time.time() - float(job["missing_since"]) > 45:
                    self._finish(job, "failed",
                                 {"code": "TASK_LOST", "message": "task disappeared from queue/history",
                                  "retryable": True, "details": {}})
        if any(j.get("state") not in TERMINAL_STATES for j in self.jobs.values()):
            self._save_jobs()

    def _emit(self, job: dict[str, Any], etype: str, payload: dict[str, Any]) -> None:
        self.events.append(etype, {"job_id": job["job_id"], **payload})

    def _set_state(self, job: dict[str, Any], state: str, *, progress: dict[str, Any] | None = None) -> None:
        prev = job.get("state")
        job["state"] = state
        if progress is not None:
            old_pct = int((job.get("progress") or {}).get("percent") or 0)
            job["progress"] = progress
            if prev == "running" and state == "running" and \
                    int(progress.get("percent") or 0) != old_pct:
                self._emit(job, "job.progress", {"progress": progress})
                self._bus("task.updated", {
                    "job_id": job["job_id"], "tela_task_id": job.get("tela_task_id"),
                    "state": state, "progress": progress,
                })
        if prev != state:
            self._emit(job, "job.state", {"state": state, "previous": prev})
            err = job.get("error") or None
            bus_payload = {"job_id": job["job_id"], "tela_task_id": job.get("tela_task_id"),
                           "state": state, "previous": prev, "profile": job.get("profile"),
                           "progress": job.get("progress") or {},
                           "error": (err or {}).get("code") if isinstance(err, dict) else None}
            self._bus("job.state" if state not in TERMINAL_STATES
                      else {"done": "job.done", "failed": "job.failed",
                            "canceled": "job.canceled"}[state], bus_payload)
            # TDK-1 §4.2 job layer: the status light refreshes on task.updated.
            self._bus("task.updated", bus_payload)

    def _mark_queued(self, job: dict[str, Any]) -> None:
        if job.get("state") != "queued":
            self._set_state(job, "queued", progress={"stage": "queued", "percent": 0, "message": ""})

    def _mark_running(self, job: dict[str, Any], task: dict[str, Any]) -> None:
        if not job.get("started_at"):
            job["started_at"] = _now_iso()
            job["started_ts"] = time.time()
        percent = 0
        text = str(task.get("progress_text") or "")
        m = re.search(r"(\d{1,3})\s*%", text)
        if m:
            percent = max(0, min(100, int(m.group(1))))
        elif job.get("state") == "running":
            percent = int((job.get("progress") or {}).get("percent") or 0)
        if job.get("state") == "canceling":
            # Keep canceling until the engine reports a terminal state.
            job["progress"] = {"stage": "render", "percent": percent, "message": text}
            return
        self._set_state(job, "running",
                        progress={"stage": "render", "percent": percent, "message": text})

    def _apply_history(self, job: dict[str, Any], hist: dict[str, Any]) -> None:
        status = str(hist.get("status") or "").lower()
        if status not in TERMINAL_STATES:
            return
        result_url = str(hist.get("result_url") or "")
        local_path = str(hist.get("output_path") or "")
        artifacts: list[dict[str, Any]] = []
        if status == "done" and (result_url or local_path):
            artifacts.append({
                "artifact_id": "art_primary",
                "role": "primary",
                "media_type": _media_kind(str(job.get("profile") or ""), result_url, local_path),
                "url": result_url,
                "filename": str(hist.get("output_name") or (Path(local_path).name if local_path else "")),
                # Absolute path reported by the engine history — enrich_artifacts
                # hashes it and registers asset:// per TEP-1 §6/§7.2. Kept even
                # when the engine root differs from the Dock's tela_root binding.
                "local_path": local_path or None,
            })
        job["artifacts"] = artifacts
        err = None
        if status == "failed":
            err = {"code": "ENGINE_FAILED", "message": str(hist.get("error") or "engine task failed"),
                   "retryable": False, "details": {"tela_task_id": job.get("tela_task_id")}}
        job["elapsed_sec"] = hist.get("elapsed_sec")
        job["cancel_requested"] = False
        self._finish(job, status, err)
        if status == "done":
            self._emit(job, "artifact.created", {"artifact": artifacts[0] if artifacts else {}})

    def _finish(self, job: dict[str, Any], state: str, error: dict[str, Any] | None) -> None:
        job["finished_at"] = _now_iso()
        job["error"] = error
        if job.get("started_ts"):
            job["elapsed_sec"] = round(time.time() - float(job["started_ts"]), 1)
        self._set_state(job, state, progress=job.get("progress") or {})
        self._save_jobs()

    async def enrich_artifacts(self, job: dict[str, Any]) -> None:
        """Hash finished artifact files and register them as TEP assets.

        TEP-1 §7.2: a done job's artifact must be downloadable via
        `artifact.asset` -> GET /engine/v1/assets/{sha256} within the TTL.
        Resolution order:
          1. art["local_path"] — absolute path from the engine's /api/history
             (authoritative; works even when the engine root differs from the
             Dock's tela_root binding, e.g. a separate baseline install);
          2. <tela_root>/outputs/<url relative to /outputs/> — legacy fallback.
        The bytes are copied into the TEP asset store keyed by SHA-256 so the
        session-scoped download endpoint can serve them with Range support.
        """
        root = Path(self.host.cfg.tela_root).resolve()
        for art in job.get("artifacts") or []:
            if art.get("asset"):
                continue
            try:
                # Locate the file.
                local = str(art.get("local_path") or "")
                if local and Path(local).is_file():
                    path = Path(local).resolve()
                elif art.get("url"):
                    rel = str(art["url"]).split("/outputs/", 1)[-1]
                    path = (root / "outputs" / rel).resolve()
                    if not str(path).startswith(str(root)) or not path.is_file():
                        continue
                else:
                    continue

                # Hash once; reuse a previously computed digest.
                sha = str(art.get("sha256") or "")
                if not sha or not HEX64.fullmatch(sha):
                    h = hashlib.sha256()
                    with open(path, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                    sha = h.hexdigest()
                size = path.stat().st_size

                # Register in the TEP asset store (idempotent, scoped to the
                # job's session so only that session may download it).
                if sha not in self.assets:
                    shutil.copyfile(path, self.asset_dir / sha)
                    fname = str(art.get("filename") or path.name)
                    meta = {
                        "sha256": sha,
                        "bytes": size,
                        "media_type": _media_kind(str(job.get("profile") or ""),
                                                  str(art.get("url") or ""), str(path)),
                        "content_type": _mime_for_name(fname),
                        "filename": fname,
                        "session_id": job.get("session_id"),
                        "created_at": time.time(),
                    }
                    (self.asset_dir / f"{sha}.json").write_text(
                        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
                    self.assets[sha] = meta

                art["sha256"] = sha
                art["bytes"] = size
                art["local_path"] = str(path)
                art["asset"] = f"asset://sha256:{sha}"
                if art.get("role") is None:
                    art["role"] = "primary"
            except Exception:
                continue
        self._save_jobs()

    # ---------- polling loop ----------
    async def start_poller(self) -> None:
        if self._poll_task:
            return

        async def loop() -> None:
            while True:
                try:
                    await asyncio.sleep(2.5)
                    await self.poll_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    continue

        self._poll_task = asyncio.create_task(loop())

    async def stop_poller(self) -> None:
        if not self._poll_task:
            return
        task = self._poll_task
        self._poll_task = None
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            # Expected: we requested the cancel above; never let it escape
            # into on_shutdown (CancelledError is a BaseException).
            pass
        except Exception:
            pass


def _media_kind(profile: str, url: str, local_path: str) -> str:
    name = (url or local_path or "").lower()
    if any(name.endswith(ext) for ext in (".mp4", ".mov", ".mkv", ".webm", ".avi")):
        return "video"
    if any(name.endswith(ext) for ext in (".wav", ".mp3", ".m4a", ".flac", ".ogg")):
        return "audio"
    if any(name.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp")):
        return "image"
    if any(key in (profile or "") for key in ("video", "swap", "upscale")):
        return "video"
    return "image"


_MIME_BY_EXT = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
    ".webm": "video/webm", ".wav": "audio/wav", ".mp3": "audio/mpeg",
    ".flac": "audio/flac", ".m4a": "audio/mp4", ".aac": "audio/aac",
}


def _mime_for_name(name: str) -> str:
    """Content-Type for an artifact filename (asset download responses)."""
    return _MIME_BY_EXT.get(Path(name or "").suffix.lower(), "application/octet-stream")


# ---------------------------------------------------------------------------
# register()
# ---------------------------------------------------------------------------

def register(host: Any) -> None:  # noqa: ANN001
    if getattr(host, "_tep_server_registered", False):
        return
    state = TepState(host)
    host._tep_server_state = state
    host._tep_server_registered = True

    def session_or_error(request: Request, *, require_token: bool = True) -> tuple[dict[str, Any] | None, JSONResponse | None]:
        # TEP-1 section 10.3: job/asset endpoints require a session token.
        # Only manifest and params_schema are token-free (section 3.1).
        token = _bearer(request)
        if token:
            sess = state.session_for(token)
            if not sess:
                # Distinguish unknown vs expired is not tracked; both 401.
                return None, _err(401, "UNAUTHORIZED", "invalid or expired session token")
            return sess, None
        if require_token:
            return None, _err(401, "UNAUTHORIZED", "session token required")
        if _is_loopback(request):
            return None, None
        return None, _err(401, "UNAUTHORIZED", "session token required")

    async def resolve_recipe(profile_id: str, params: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        """Expand params.recipe (v0.5.7 preset) into schema params + body extra.

        Returns (merged_params, body_extra, notes). Raises ParamError on an
        unknown recipe or a recipe that does not target this profile's kind —
        never silently falls back to defaults (TEP §8: no silent mutation).
        """
        rid = str(params.get("recipe") or "")
        if not rid:
            return dict(params), {}, []
        pdef = prof.get_profile(profile_id)
        kind = str((pdef or {}).get("kind") or "")
        item = await state.recipe_by_id(rid)
        if not item:
            raise prof.ParamError(
                f"unknown recipe: {rid}",
                {"param": "recipe", "got": rid,
                 "available": [r.get("id") for r in await state.recipe_list()]})
        target = str(item.get("target_task") or "")
        if target and target != kind:
            raise prof.ParamError(
                f"recipe {rid} targets '{target}', not {kind}",
                {"param": "recipe", "got": rid, "expected_task": kind})
        merged, extra = prof.merge_recipe(profile_id, params, item.get("params") or {})
        note = f"recipe {rid} expanded ({item.get('name') or rid})"
        return merged, extra, [note]

    # ---------- manifest ----------
    async def manifest(request: Request) -> JSONResponse:
        del request
        # D6: one parallel round of engine probes instead of 6 sequential ones.
        # The cold path used to take ~10s > the skill CLI's 8s timeout, which
        # surfaced as a false "tep-server down?" degradation.
        status, hw = await asyncio.gather(
            state.engine.status_payload(), state.engine.hw_payload())
        ready = await state.ready_state(status=status, hw=hw)
        resources = await state.resources(status=status, hw=hw)
        maps = await state.live_maps(status=status)
        integrity = status.get("integrity") or {}
        video_mp = list((maps.get("video_size_map") or {}).keys())
        image_mp = sorted({k.split("|", 1)[1] for k in (maps.get("image_size_map") or {}) if "|" in k})

        profs_out = []
        for pid_key in prof.profile_ids():
            pdef = prof.PROFILES[pid_key]
            profs_out.append({
                "id": pid_key,
                "status": pdef["status"],
                "tiers": list(pdef["tiers"]),
                "inputs": list(pdef["inputs"]),
                "outputs": list(pdef["outputs"]),
                "params_schema": f"{TEP_BASE}/schemas/{pid_key}",
                "eta_class": pdef["eta_class"],
            })

        body: dict[str, Any] = {
            "protocol": "tep/1",
            "engine_id": "tela",
            "instance_id": f"tela-{state.host.engine.tela_port or 'offline'}",
            "name": "Tela Studio",
            "engine_version": state.host.engine.version or str(status.get("version") or ""),
            "api_base": TEP_BASE,
            "state": ready,
            "auth": {"mode": "loopback", "session_endpoint": f"{TEP_BASE}/sessions"},
            "profiles": profs_out,
            "extensions": ["ext.tela", "x-tela.*"],
            "resources": resources,
            "limits": {
                "max_asset_bytes": state.max_asset_bytes,
                "max_concurrency": 1,
                "max_queued": 20,
                "job_ttl_hours": 168,
                "artifact_ttl_hours": 168,
            },
            "policy": {
                "egress": ["local"],
                "remote": False,
                "data_retention": "host_only",
                "console_admin_exposed": False,
            },
            "integrity": {
                "ok": bool(integrity.get("ok", True)),
                "manifest_sha256": "",
                "signature": "",
            },
            "events_replay_sec": EVENT_REPLAY_SEC,
            "live_enums": {"video_megapixels": video_mp, "image_megapixels": image_mp},
            "notes": TEP_NOTES,
            "server_time": _now_iso(),
        }
        digest_src = {k: v for k, v in body.items() if k != "integrity"}
        body["integrity"]["manifest_sha256"] = _canonical_digest(digest_src)
        body["integrity"]["signature"] = _canonical_digest(body["integrity"])
        return JSONResponse(body)

    async def schema_endpoint(profile_id: str) -> Response:
        try:
            maps = await state.live_maps()
        except Exception:
            maps = {}
        try:
            schema = prof.schema_for(
                unquote(profile_id),
                video_mp_enum=list((maps.get("video_size_map") or {}).keys()) or None,
                image_mp_enum=sorted({k.split("|", 1)[1] for k in (maps.get("image_size_map") or {}) if "|" in k}) or None,
                recipe_enum=[str(r.get("id")) for r in await state.recipe_list()] or None,
            )
        except KeyError:
            return _err(404, "PROFILE_UNSUPPORTED", f"unknown profile: {profile_id}")
        return JSONResponse(schema, media_type="application/schema+json")

    # ---------- parameter dictionary (UI-aligned) ----------
    async def _live_enum_args() -> dict[str, Any]:
        try:
            maps = await state.live_maps()
        except Exception:
            maps = {}
        try:
            recipes = await state.recipe_list()
        except Exception:
            recipes = []
        try:
            engine_params = await state.openapi_params()
        except Exception:
            engine_params = {}
        return {
            "video_mp_enum": list((maps.get("video_size_map") or {}).keys()) or None,
            "image_mp_enum": sorted({k.split("|", 1)[1] for k in (maps.get("image_size_map") or {}) if "|" in k}) or None,
            "recipe_enum": [str(r.get("id")) for r in recipes] or None,
            "engine_params": engine_params,
        }

    async def dictionary_index(request: Request) -> Response:
        """GET /dictionary — index of all profile dictionaries (no token: same
        discovery surface as /manifest, read-only capability metadata)."""
        del request
        args = await _live_enum_args()
        items = []
        for pid in prof.profile_ids():
            try:
                d = prof.param_dictionary(pid, **args)
            except Exception:  # noqa: BLE001 - never fail the index
                continue
            items.append({
                "profile": pid,
                "kind": d["kind"],
                "param_count": len(d["params"]),
                "groups": sorted(d["groups"]),
                "href": f"{TEP_BASE}/dictionary/{pid}",
            })
        return JSONResponse({"profiles": items, "prompt_spec": prof.PROMPT_SPEC})

    async def dictionary_detail(profile_id: str) -> Response:
        """GET /dictionary/{profile} — full parameter dictionary: accepted
        names/types/enums/defaults/ranges + the exact UI label the Tela
        operator sees next to each control (granularity aligned)."""
        pid = unquote(profile_id)
        if not prof.get_profile(pid):
            return _err(404, "PROFILE_UNSUPPORTED", f"unknown profile: {profile_id}")
        args = await _live_enum_args()
        try:
            d = prof.param_dictionary(pid, **args)
        except Exception as exc:  # noqa: BLE001
            return _err(500, "DICTIONARY_FAILED", f"dictionary build failed: {exc}")
        return JSONResponse(d)

    # ---------- sessions ----------
    async def create_session(request: Request) -> Response:
        try:
            payload = await request.json()
        except Exception:
            return _err(400, "PARAM_INVALID", "invalid JSON body")
        if not isinstance(payload, dict):
            return _err(400, "PARAM_INVALID", "body must be a JSON object")
        if payload.get("protocol", "tep/1") != "tep/1":
            return _err(426, "PROTOCOL_UNSUPPORTED", "expected protocol tep/1",
                        details={"expected": "tep/1"})

        constraints = payload.get("constraints") or {}
        if not isinstance(constraints, dict):
            return _err(400, "PARAM_INVALID", "constraints must be an object")
        try:
            hs = await state.handshake(
                host_info=payload.get("host") or {},
                egress=str(constraints.get("egress") or "local"),
                priority=str(constraints.get("priority") or "normal"),
                wants=payload.get("wants"),
                require_ready=True,
            )
        except SessionError as exc:
            return exc.to_response()
        sess = hs["session"]
        return JSONResponse(status_code=201, content={
            "session_id": sess["session_id"],
            "token": sess["token"],
            "protocol": "tep/1",
            "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SEC)).isoformat(),
            "agreed": hs["agreed"],
            "rejected": hs["rejected"],
            "lease": hs["lease"],
            "server_time": _now_iso(),
        })

    # ---------- quote ----------
    async def quote(request: Request) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        try:
            payload = await request.json()
        except Exception:
            return _err(400, "PARAM_INVALID", "invalid JSON body")
        if not isinstance(payload, dict):
            return _err(400, "PARAM_INVALID", "body must be a JSON object")

        pid_key = str(payload.get("profile") or "")
        pdef = prof.get_profile(pid_key)
        if not pdef:
            return _err(422, "PROFILE_UNSUPPORTED", f"unknown profile: {pid_key}",
                        details={"supported_profiles": prof.profile_ids()})
        try:
            raw_params = payload.get("params")
            raw_params = dict(raw_params) if isinstance(raw_params, dict) else raw_params
            if isinstance(raw_params, dict) and raw_params.get("recipe"):
                merged_params, recipe_extra, recipe_notes = await resolve_recipe(pid_key, raw_params)
            else:
                merged_params, recipe_extra, recipe_notes = (raw_params or {}), {}, []
            params = prof.validate_params(pid_key, merged_params)
            inputs = prof.validate_inputs(pid_key, payload.get("inputs"))
            prof.validate_prompt(pid_key, params, inputs)
            prof.validate_ext(payload.get("ext"))
        except prof.ParamError as exc:
            return _err(400, "PARAM_INVALID", exc.message, details=exc.details)

        ready = await state.ready_state()
        warnings: list[str] = list(recipe_notes)
        if not ready.get("ready"):
            reason = str(ready.get("reason") or "")
            code = "ENGINE_PAUSED" if reason == "engine_paused" else "NOT_READY"
            if reason == "integrity_failed":
                return _err(403, "INTEGRITY_FAILED", "engine integrity check failed")
            return _err(503, code, f"engine not ready: {reason or 'unknown'}",
                        retryable=True, details={"state": ready})

        # Preflight through Tela's own plan compiler (catches missing models etc).
        kind = str(pdef["kind"])
        plan = await state.engine.preview_plan(kind, dict(params))
        readiness = plan.get("readiness") or {}
        if readiness and not readiness.get("ready", True):
            reasons = readiness.get("reasons") or ["engine preflight failed"]
            return _err(422, "PARAM_INVALID", "；".join(str(r) for r in reasons),
                        details={"reasons": reasons, "plan_step": plan.get("step_desc")})

        queue = await state.engine.queue_payload()
        pending = int(queue.get("pending_count") or 0)
        active = 1 if queue.get("active") else 0
        avg = float(pdef["avg_sec"])
        lo, hi = pdef["eta_sec"]
        eta = [max(lo, round(avg * 0.7)), max(hi, round(avg * 1.6))]
        if pending + active:
            queue_wait = int(round(avg * 0.5)) * (pending + active)
            warnings.append(f"queue busy: {pending} pending, {active} running")
        else:
            queue_wait = 0

        # VRAM hint from live telemetry. Hard-block only when clearly
        # impossible (<80% of the estimate); borderline cases proceed with a
        # warning — the engine itself fails fast on a real OOM, and desktop
        # apps routinely hold 4-5GB that may free up before load.
        resources = await state.resources()
        gpus = resources.get("gpus") or []
        need = int(pdef["vram_estimate_mb"])
        if gpus:
            free = int(gpus[0].get("vram_free_mb") or 0)
            if free and free < need * 0.8:
                return _err(422, "INSUFFICIENT_VRAM", "当前可用显存不足以运行该档位",
                            details={"required_mb": need, "available_mb": free})
            if free and free < need:
                warnings.append(f"vram tight: free {free}MB vs estimate {need}MB")

        return JSONResponse({
            "feasible": True,
            "profile": pid_key,
            "tier": str((payload.get("tier") or "balanced")),
            "normalized": prof.normalized_view(pid_key, params, await state.live_maps()),
            "estimate": {
                "class": pdef["eta_class"],
                "eta_sec": eta,
                "queue_wait_sec": queue_wait,
                "vram_estimate_mb": need,
            },
            "warnings": warnings,
            "alternatives": [],
        })

    # ---------- scene translator (external drama platform -> TEP job) ----------
    # Maps a high-level scene brief onto a validated, ready-to-submit job
    # template: intent -> profile, scene fields -> schema params, recipe ->
    # engine knobs, refs -> input roles, optional official polish-prompt pass.
    _INTENT_PROFILE = {
        "image": "std.image.standard@1",
        "video": "std.video.fl2va@1",
        "swap": "std.swap.ref2va@1",
        "upscale": "std.upscale@1",
    }
    _POLISH_MODE = {"image": "image", "video": "video_fl2va", "swap": "swap"}

    def _map_refs(intent: str, refs: list[Any], warnings: list[str]) -> dict[str, Any]:
        inputs: dict[str, Any] = {}
        if not refs:
            return inputs
        if intent == "image":
            inputs["reference_images"] = list(refs)
        elif intent == "video":
            inputs["first_frame"] = refs[0]
            if len(refs) > 1:
                inputs["last_frame"] = refs[1]
            if len(refs) > 2:
                warnings.append(f"video accepts at most 2 frame refs; {len(refs) - 2} extra ref(s) dropped")
        elif intent == "swap":
            inputs["role_image"] = refs[0]
            if len(refs) > 1:
                inputs["guide_video"] = refs[1]
            if len(refs) > 2:
                inputs["extra_reference_images"] = list(refs[2:])
        elif intent == "upscale":
            inputs["input"] = refs[0]
            if len(refs) > 1:
                warnings.append(f"upscale takes a single input; {len(refs) - 1} extra ref(s) dropped")
        return inputs

    async def translate(request: Request) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        try:
            payload = await request.json()
        except Exception:
            return _err(400, "PARAM_INVALID", "invalid JSON body")
        if not isinstance(payload, dict):
            return _err(400, "PARAM_INVALID", "body must be a JSON object")

        allowed_keys = {"scene", "polish", "tier", "ext"}
        unknown = sorted(k for k in payload if k not in allowed_keys)
        if unknown:
            return _err(400, "PARAM_INVALID", f"unknown fields: {', '.join(unknown)}",
                        details={"unknown": unknown})

        scene = payload.get("scene")
        if not isinstance(scene, dict):
            return _err(400, "PARAM_INVALID", "scene must be an object",
                        details={"param": "scene"})
        summary = str(scene.get("summary") or "").strip()
        if not summary:
            return _err(400, "PARAM_INVALID", "scene.summary is required",
                        details={"param": "scene.summary"})

        warnings: list[str] = []

        # ---- intent + recipe selection (no silent fallback on mismatch) ----
        recipe_id = str(scene.get("recipe") or "").strip()
        recipe_item = None
        if recipe_id:
            recipe_item = await state.recipe_by_id(recipe_id)
            if not recipe_item:
                return _err(422, "RECIPE_UNSUPPORTED", f"unknown recipe: {recipe_id}",
                            details={"param": "scene.recipe", "got": recipe_id,
                                     "available": [r.get("id") for r in await state.recipe_list()]})
        intent = str(scene.get("intent") or "").strip().lower()
        if not intent:
            intent = "video" if (recipe_item and recipe_item.get("target_task") == "video") else "image"
        pid_key = _INTENT_PROFILE.get(intent)
        if not pid_key:
            return _err(422, "PROFILE_UNSUPPORTED", f"unknown intent: {intent}",
                        details={"supported_intents": sorted(_INTENT_PROFILE)})
        if recipe_item:
            target = str(recipe_item.get("target_task") or "")
            if target and target != intent:
                return _err(422, "PARAM_INVALID",
                            f"recipe {recipe_id} targets '{target}' but intent is '{intent}'",
                            details={"param": "scene.recipe", "recipe_task": target,
                                     "intent": intent})

        # ---- scene fields -> schema params (inapplicable fields: explicit drop + report) ----
        lang_hint = str(scene.get("language") or "").strip()
        base: dict[str, Any] = {"prompt": summary}
        if scene.get("negative"):
            base["negative_prompt"] = str(scene["negative"])
        for key in ("aspect", "megapixels", "size", "seed", "seconds", "batch_count",
                    "audio_mode", "duration_mode", "scale", "quality"):
            val = scene.get(key)
            if val is not None and val != "":
                base[key] = val
        schema_props = (prof.PROFILES[pid_key].get("schema") or {}).get("properties") or {}
        for key in sorted(k for k in base if k not in schema_props):
            del base[key]
            warnings.append(f"scene field '{key}' not applicable to {intent}; dropped explicitly")

        # ---- optional hook: official prompt channel (/api/polish-prompt) ----
        channel = "none"
        polish_mode = _POLISH_MODE.get(intent, "")
        if payload.get("polish") and polish_mode:
            try:
                code, pl, _ = await state.engine.post_json("/api/polish-prompt", {
                    "mode": polish_mode,
                    "raw_text": summary,
                    "has_ref_image": bool(scene.get("refs")),
                    "aspect": str(base.get("aspect") or ""),
                    "seconds": float(base.get("seconds") or 5),
                    "language": lang_hint,
                    "frame_role": str(scene.get("frame_role") or ""),
                }, timeout=90.0)
                text = str((pl or {}).get("prompt") or "").strip() if isinstance(pl, dict) else ""
                if code == 200 and text:
                    base["prompt"] = text
                    channel = "polish-prompt"
                else:
                    warnings.append(f"polish-prompt unavailable (http {code}); raw summary kept")
            except Exception as exc:  # noqa: BLE001 - polish is best-effort
                warnings.append(f"polish-prompt failed ({type(exc).__name__}); raw summary kept")
        base.pop("_language", None)

        # ---- recipe expansion + validation (recipe values lose to explicit scene) ----
        recipe_extra: dict[str, Any] = {}
        recipe_view: dict[str, Any] | None = None
        if recipe_item:
            base, recipe_extra = prof.merge_recipe(
                pid_key, base, recipe_item.get("params") or {})
            warnings.append(
                f"recipe {recipe_item.get('id')} expanded ({recipe_item.get('name') or recipe_item.get('id')})")
            recipe_view = {"id": recipe_item.get("id"), "name": recipe_item.get("name"),
                           "target_task": recipe_item.get("target_task"),
                           "expanded": sorted(recipe_extra)}
        try:
            params = prof.validate_params(pid_key, base)
            inputs = _map_refs(intent, list(scene.get("refs") or []), warnings)
            inputs = prof.validate_inputs(pid_key, inputs)
            prof.validate_prompt(pid_key, params, inputs)
            prof.validate_ext(payload.get("ext"))
        except prof.ParamError as exc:
            return _err(400, "PARAM_INVALID", exc.message, details=exc.details)

        # ---- preflight through Tela's own plan compiler (missing models etc.) ----
        try:
            plan = await state.engine.preview_plan(str(prof.PROFILES[pid_key]["kind"]), dict(params))
        except Exception:
            plan = {}
        readiness = plan.get("readiness") or {}
        if readiness and not readiness.get("ready", True):
            reasons = readiness.get("reasons") or ["engine preflight failed"]
            return _err(422, "PARAM_INVALID", "；".join(str(r) for r in reasons),
                        details={"reasons": reasons, "plan_step": plan.get("step_desc")})

        tier = str(payload.get("tier") or "balanced")
        if tier not in prof.TIERS:
            return _err(400, "PARAM_INVALID", f"tier must be one of {prof.TIERS}",
                        details={"param": "tier", "allowed": prof.TIERS})
        return JSONResponse({
            "intent": intent,
            "profile": pid_key,
            "tier": tier,
            "params": params,
            "inputs": inputs,
            "prompt": {"raw": summary, "final": str(params.get("prompt") or ""),
                       "channel": channel},
            "recipe": recipe_view,
            "warnings": warnings,
            "job_template": {"profile": pid_key, "tier": tier,
                             "params": params, "inputs": inputs},
        })

    # ---------- jobs ----------
    async def submit(request: Request) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        try:
            payload = await request.json()
        except Exception:
            return _err(400, "PARAM_INVALID", "invalid JSON body")
        if not isinstance(payload, dict):
            return _err(400, "PARAM_INVALID", "body must be a JSON object")

        allowed_keys = {"idempotency_key", "profile", "tier", "inputs", "params",
                        "output", "ext"}
        unknown = sorted(k for k in payload if k not in allowed_keys)
        if unknown:
            return _err(400, "PARAM_INVALID", f"unknown fields: {', '.join(unknown)}",
                        details={"unknown": unknown})

        pid_key = str(payload.get("profile") or "")
        pdef = prof.get_profile(pid_key)
        if not pdef:
            return _err(422, "PROFILE_UNSUPPORTED", f"unknown profile: {pid_key}",
                        details={"supported_profiles": prof.profile_ids()})

        idem = payload.get("idempotency_key")
        idem_key = f"{sess['session_id']}:{idem}" if idem else None
        if idem_key and idem_key in state.idem:
            prev = state.idem[idem_key]
            if prev.get("fingerprint") == _canonical_digest({k: v for k, v in payload.items() if k != "ext"}):
                job = state.jobs.get(prev.get("job_id") or "")
                if job:
                    return JSONResponse(status_code=200,
                                        headers={"Idempotent-Replayed": "true"},
                                        content=state.job_view(job))
            return _err(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with different payload",
                        details={"job_id": prev.get("job_id")})

        try:
            raw_params = payload.get("params")
            raw_params = dict(raw_params) if isinstance(raw_params, dict) else raw_params
            if isinstance(raw_params, dict) and raw_params.get("recipe"):
                merged_params, recipe_extra, _recipe_notes = await resolve_recipe(pid_key, raw_params)
            else:
                merged_params, recipe_extra = (raw_params or {}), {}
            params = prof.validate_params(pid_key, merged_params)
            inputs = prof.validate_inputs(pid_key, payload.get("inputs"))
            prof.validate_prompt(pid_key, params, inputs)
            ext = prof.validate_ext(payload.get("ext"))
        except prof.ParamError as exc:
            return _err(400, "PARAM_INVALID", exc.message, details=exc.details)

        ready = await state.ready_state()
        if not ready.get("ready"):
            reason = str(ready.get("reason") or "")
            if reason == "engine_paused":
                return _err(503, "ENGINE_PAUSED", "queue paused by user", retryable=True)
            if reason == "integrity_failed":
                return _err(403, "INTEGRITY_FAILED", "engine integrity check failed")
            return _err(503, "NOT_READY", f"engine not ready: {reason or 'unknown'}", retryable=True)

        # Resolve inputs to Tela-local paths (asset push happens here).
        resolved: dict[str, Any] = {}
        role_field = _ROLE_FIELD.get(pid_key, {})
        for role, ref in inputs.items():
            field = role_field.get(role)
            if not field:
                continue
            try:
                if isinstance(ref, list):
                    # Multi-reference roles (reference_images / extra_ref_images):
                    # build_tela_body expects a list of resolved paths.
                    resolved[role] = [await state.resolve_input(r, role, sess)
                                      for r in ref]
                else:
                    resolved[role] = await state.resolve_input(ref, role, sess)
            except prof.ParamError as exc:
                return _err(400, "PARAM_INVALID", exc.message, details=exc.details)
            except Exception as exc:  # noqa: BLE001
                return _err(503, "NOT_READY", f"input resolution failed: {exc}", retryable=True)

        try:
            kind, body = prof.build_tela_body(pid_key, params, resolved, ext,
                                              recipe_extra=recipe_extra)
        except prof.ParamError as exc:
            return _err(400, "PARAM_INVALID", exc.message, details=exc.details)

        namespace = "tep"
        output = payload.get("output")
        if isinstance(output, dict) and isinstance(output.get("namespace"), str) and output["namespace"]:
            namespace = _slug(output["namespace"], 60)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        body["out_name"] = f"{namespace}_{stamp}_{secrets.token_hex(3)}"

        # Submit to Tela's queue (webui source so it lands in the task center).
        code, gen, gen_err = await state.engine.post_json(f"/api/generate/{kind}", body)
        if code in (0,):
            return _err(503, "NOT_READY", "engine unreachable", retryable=True,
                        details={"reason": gen_err})
        if code >= 500:
            return _err(502, "INTERNAL", "engine rejected request", retryable=True,
                        details={"status": code, "detail": str(gen)})
        if code == 400:
            return _err(400, "PARAM_INVALID", str(gen.get("detail") or "engine validation failed"),
                        details={"detail": gen})
        if code == 409:
            return _err(503, "QUEUE_FULL", "engine queue rejected the batch", retryable=True,
                        details={"detail": gen})
        if code not in (200, 201, 202) or not isinstance(gen, dict):
            return _err(500, "INTERNAL", "unexpected engine response", retryable=True,
                        details={"status": code, "detail": str(gen)[:300]})

        tasks = gen.get("tasks") or []
        if not tasks:
            return _err(500, "INTERNAL", "engine accepted but returned no task", retryable=True,
                        details={"response": gen})
        task_id = str(tasks[0].get("id") or "")

        job_id = "job_" + secrets.token_hex(6)
        now = _now_iso()
        job: dict[str, Any] = {
            "job_id": job_id,
            "session_id": sess["session_id"],
            "profile": pid_key,
            "tier": str(payload.get("tier") or "balanced"),
            "priority": "normal",
            "state": "queued",
            "progress": {"stage": "queued", "percent": 0, "message": ""},
            "created_at": now,
            "created_ts": time.time(),
            "started_at": None,
            "finished_at": None,
            "elapsed_sec": None,
            "artifacts": [],
            "error": None,
            "tela_task_id": task_id,
            "idempotency_key": idem,
            "output": output if isinstance(output, dict) else None,
            "warnings": [],
            "missing_since": None,
        }
        state.register_job(job)
        sess["jobs"].add(job_id)
        if idem_key:
            state.idem[idem_key] = {
                "job_id": job_id,
                "fingerprint": _canonical_digest({k: v for k, v in payload.items() if k != "ext"}),
                "ts": time.time(),
            }
            # prune old idempotency records
            for key, rec in list(state.idem.items()):
                if time.time() - float(rec.get("ts") or 0) > IDEMPOTENCY_WINDOW_SEC:
                    state.idem.pop(key, None)

        state.events.append("job.state", {"job_id": job_id, "state": "queued"})
        return JSONResponse(status_code=202, content={
            "job_id": job_id,
            "state": "queued",
            "profile": pid_key,
            "tier": job["tier"],
            "priority": "normal",
            "tasks": [{"task_id": task_id, "role": "primary"}],
            "accepted_at": now,
            "downgrades": ["priority=normal (Tela queue is FIFO)"] if payload.get("tier") else [],
            "events_url": f"{TEP_BASE}/jobs/{job_id}/events",
        })

    def _job_or_404(request: Request, job_id: str) -> tuple[dict[str, Any] | None, Response | None]:
        job = state.jobs.get(job_id)
        if not job:
            return None, _err(404, "JOB_NOT_FOUND", "job does not exist, expired, or belongs to another session")
        sess, err = session_or_error(request)
        if err:
            return None, err
        if sess is not None and job.get("session_id") != sess["session_id"]:
            return None, _err(404, "JOB_NOT_FOUND", "job does not exist, expired, or belongs to another session")
        if time.time() - float(job.get("created_ts") or 0) > JOB_TTL_SEC:
            return None, _err(404, "JOB_NOT_FOUND", "job expired")
        return job, None

    async def get_job(request: Request, job_id: str) -> Response:
        job, err = _job_or_404(request, job_id)
        if err:
            return err
        if job["state"] not in TERMINAL_STATES:
            await state.poll_once()
            job = state.jobs[job_id]
        if job["state"] == "done":
            await state.enrich_artifacts(job)
        return JSONResponse(state.job_view(job))

    async def list_jobs(request: Request, state_filter: str = Query("all", alias="state"),
                        limit: int = Query(20)) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        limit = max(1, min(int(limit or 20), 100))
        wanted = str(state_filter or "all")
        items = []
        for job in state.jobs.values():
            if sess is not None and job.get("session_id") != sess["session_id"]:
                continue
            st = str(job.get("state"))
            if wanted == "active" and st not in ACTIVE_TASK_STATES:
                continue
            if wanted in TERMINAL_STATES and st != wanted:
                continue
            items.append(state.job_view(job, full=False))
        items.sort(key=lambda j: str(j.get("created_at") or ""), reverse=True)
        return JSONResponse({"items": items[:limit], "total": len(items)})

    async def cancel_job(request: Request, job_id: str) -> Response:
        job, err = _job_or_404(request, job_id)
        if err:
            return err
        if job["state"] in TERMINAL_STATES:
            return JSONResponse(state.job_view(job))
        tid = str(job.get("tela_task_id") or "")
        status = str(job.get("state"))
        port = await state.engine.port()
        if not port:
            return _err(503, "NOT_READY", "engine unreachable", retryable=True)

        if status == "queued":
            # Remove exactly this pending task (never clear the whole queue).
            try:
                resp = await state.host.client.delete(
                    f"http://127.0.0.1:{port}/api/queue/{tid}", timeout=15.0)
            except Exception:
                return _err(503, "NOT_READY", "engine unreachable", retryable=True)
            if resp.status_code in (200, 404):
                state._finish(job, "canceled", None)
                return JSONResponse(state.job_view(job))
            return _err(500, "INTERNAL", "failed to remove queued task", retryable=True,
                        details={"status": resp.status_code})

        # running (or canceling): stop the active task via Tela's cancel endpoint.
        code, payload, _ = await state.engine.post_json("/api/task/cancel", {})
        if code == 200:
            job["cancel_requested"] = True
            if status == "running":
                state._set_state(job, "canceling",
                                 progress=job.get("progress") or {})
            state._save_jobs()
            return JSONResponse(status_code=202, content=state.job_view(job))
        return _err(503, "NOT_READY", "cancel failed; engine unreachable", retryable=True,
                    details={"status": code})

    # ---------- events (SSE) ----------
    async def job_events(request: Request, job_id: str) -> Response:
        job, err = _job_or_404(request, job_id)
        if err:
            return err

        last_header = request.headers.get("last-event-id")
        try:
            cursor = int(last_header) if last_header else int(request.query_params.get("last_event_id") or 0)
        except ValueError:
            cursor = 0

        def fmt(event: dict[str, Any]) -> str:
            return (f"id: {event['seq']}\nevent: {event['type']}\n"
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n")

        async def stream():
            nonlocal cursor
            while True:
                for event in state.events.since(cursor):
                    if event.get("job_id") != job_id:
                        continue
                    cursor = max(cursor, int(event.get("seq") or 0))
                    yield fmt(event)
                    if event.get("type") == "job.state" and event.get("state") in TERMINAL_STATES:
                        return
                cur = state.jobs.get(job_id)
                if cur is None:
                    return
                if cur.get("state") in TERMINAL_STATES:
                    # Terminal state reached with nothing new to replay (cold
                    # start / client joined late): emit one snapshot and stop.
                    snap = state.events.append("job.state",
                                               {"job_id": job_id, "state": cur["state"],
                                                "snapshot": True})
                    yield fmt(snap)
                    return
                await asyncio.sleep(2.0)
                yield ": ping\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                     "X-Accel-Buffering": "no"},
        )

    # ---------- assets ----------
    async def upload_asset(request: Request, file: UploadFile = File(...)) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        suffix = Path(file.filename or "").suffix.lower()
        if suffix == ".aac":
            return _err(415, "MEDIA_UNSUPPORTED", "raw .aac is not supported by Tela")
        content = await file.read()
        if len(content) > state.max_asset_bytes:
            return _err(413, "MEDIA_TOO_LARGE", "file exceeds max_asset_bytes",
                        details={"max_asset_bytes": state.max_asset_bytes, "bytes": len(content)})
        sha = hashlib.sha256(content).hexdigest()
        existed = sha in state.assets
        if not existed:
            (state.asset_dir / sha).write_bytes(content)
            meta = {
                "sha256": sha,
                "bytes": len(content),
                "media_type": _guess_media(file.filename, file.content_type),
                "content_type": (file.content_type or "").split(";", 1)[0] or "application/octet-stream",
                "filename": file.filename or "",
                "session_id": sess["session_id"] if sess else None,
                "created_at": time.time(),
            }
            (state.asset_dir / f"{sha}.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state.assets[sha] = meta
            state._bus("assets.created", {
                "sha256": sha, "bytes": meta["bytes"], "media_type": meta["media_type"],
                "source": "tep-server",
            })
        meta = state.assets[sha]
        if sess:
            sess["assets"].add(sha)
        return JSONResponse(status_code=200 if existed else 201, content={
            "asset": f"asset://sha256:{sha}",
            "sha256": sha,
            "bytes": meta["bytes"],
            "media_type": meta["media_type"],
            "metadata": {"filename": meta["filename"]},
            "deduplicated": existed,
        })

    async def download_asset(request: Request, sha256: str) -> Response:
        sess, err = session_or_error(request)
        if err:
            return err
        sha = unquote(sha256)
        if sha.startswith("asset://sha256:"):
            sha = sha[len("asset://sha256:"):]
        meta = state.assets.get(sha)
        if not meta:
            return _err(404, "ASSET_NOT_FOUND", "asset not found")
        if sess is not None and meta.get("session_id") and meta["session_id"] != sess["session_id"]:
            return _err(404, "ASSET_NOT_FOUND", "asset belongs to another session")
        path = state.asset_dir / sha
        if not path.is_file():
            return _err(404, "ASSET_NOT_FOUND", "asset file missing")

        size = path.stat().st_size
        start, end, status = 0, max(0, size - 1), 200
        range_header = request.headers.get("range")
        if range_header:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not m:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            a, b = m.groups()
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            else:
                start = max(0, size - int(b or 0))
                end = size - 1
            if start > end or start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            end = min(end, size - 1)
            status = 206
        length = end - start + 1
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"

        def iterator():
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(iterator(), status_code=status, headers=headers,
                                 media_type=meta.get("content_type") or "application/octet-stream")

    # ---------- lifecycle ----------
    async def on_startup() -> None:
        await state.start_poller()

    async def on_shutdown() -> None:
        await state.stop_poller()

    # ---------- routes ----------
    # Canonical TEP-1 base plus the TUP-1 native.v1 mount alias (same handlers).
    routes: list[tuple[str, Any, list[str]]] = [
        ("/manifest", manifest, ["GET"]),
        ("/dictionary", dictionary_index, ["GET"]),
        ("/dictionary/{profile_id:path}", dictionary_detail, ["GET"]),
        ("/schemas/{profile_id:path}", schema_endpoint, ["GET"]),
        ("/sessions", create_session, ["POST"]),
        ("/translate", translate, ["POST"]),
        ("/quote", quote, ["POST"]),
        ("/jobs", submit, ["POST"]),
        ("/jobs", list_jobs, ["GET"]),
        ("/jobs/{job_id}", get_job, ["GET"]),
        ("/jobs/{job_id}/cancel", cancel_job, ["POST"]),
        ("/jobs/{job_id}/events", job_events, ["GET"]),
        ("/assets", upload_asset, ["POST"]),
        ("/assets/{sha256:path}", download_asset, ["GET"]),
    ]
    for prefix in (TEP_BASE, NATIVE_MOUNT):
        for suffix, handler, methods in routes:
            host.add_api_route(prefix + suffix, handler, methods=methods, plugin_id=PID)

    host.app.router.on_startup.append(on_startup)
    host.app.router.on_shutdown.append(on_shutdown)


def _guess_media(filename: str | None, content_type: str | None) -> str:
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype.startswith("image/"):
        return "image"
    if ctype.startswith("video/"):
        return "video"
    if ctype.startswith("audio/"):
        return "audio"
    suffix = Path(filename or "").suffix.lower()
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"):
        return "image"
    if suffix in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        return "video"
    if suffix in (".wav", ".mp3", ".flac", ".m4a", ".ogg"):
        return "audio"
    return "application"
