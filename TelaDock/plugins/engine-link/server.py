# -*- coding: utf-8 -*-
"""engine-link plugin: D2 engine status light service.

Backend for the topbar three-state lamp, the detail popover and the settings
section. Degradation rule (TDK-1 §4.2): when tep-server is disabled the
plugin still works as a read-only liveness lamp (no manifest/protocol info),
so disabling any one plugin never breaks the others.

  GET    /__dock/api/engine-link/state      combined engine + protocol state
  GET    /__dock/api/engine-link/events     SSE replay of engine.state/task.updated
  POST   /__dock/api/engine-link/reconnect  re-probe the engine now
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

PID = "engine-link"
PREFIX = "/__dock/api/engine-link"

LIGHT_BY_REASON = {
    "engine_unreachable": "red",
    "engine_paused": "amber",
    "integrity_failed": "red",
    "engine_busy": "green",
}
LIGHT_BY_STATE = {
    "ready": "green", "busy": "green", "warming": "amber",
    "draining": "amber", "error": "red", "off": "grey",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tep(host: Any) -> Any:
    """tep-server state if that plugin is loaded and enabled, else None."""
    if not host.is_plugin_enabled("tep-server"):
        return None
    return getattr(host, "_tep_server_state", None)


def _engine_view(host: Any) -> dict[str, Any]:
    eng = host.engine.snapshot()
    reason = str(eng.get("reason") or "")
    return {
        "state": eng.get("state"),
        "reason": reason,
        "light": LIGHT_BY_REASON.get(reason) or LIGHT_BY_STATE.get(eng.get("state"), "grey"),
        "version": eng.get("version") or "",
        "tela_port": eng.get("tela_port") or 0,
        "pid": eng.get("pid") or 0,
        "last_check": eng.get("last_check") or 0,
        "uptime_sec": round(time.time() - float(eng.get("started_at") or 0), 1)
        if eng.get("started_at") else None,
        "log": eng.get("log") or "",
    }


async def _fetch_manifest(host: Any, tep: Any) -> dict[str, Any] | None:
    if tep is None:
        return None
    port = await tep.engine.port()
    if not port:
        return None
    try:
        # /engine/v1/manifest is served by the DOCK itself (not the Tela
        # engine), so target the Dock port; the engine port only tells us an
        # engine binding exists.
        dock_port = int(host.cfg.port)
        resp = await host.client.get(
            f"http://127.0.0.1:{dock_port}/engine/v1/manifest", timeout=20.0)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, dict):
            return None
        data["_ts"] = time.time()
        host._engine_link_manifest = data
        return data
    except Exception:
        return None


async def _refresh_manifest(host: Any, tep: Any) -> dict[str, Any] | None:
    cached = getattr(host, "_engine_link_manifest", None)
    # manifest generation costs ~10s on a cold engine probe; cache for 30s so
    # the lamp polls stay snappy (protocol facts do not change second-to-second).
    if cached and time.time() - float(cached.get("_ts") or 0) < 30.0:
        return cached
    return await _fetch_manifest(host, tep)


async def _active_job(tep: Any) -> dict[str, Any] | None:
    if tep is None:
        return None
    for job in tep.jobs.values():
        if job.get("state") in ("queued", "running", "canceling"):
            return {
                "job_id": job.get("job_id"),
                "state": job.get("state"),
                "profile": job.get("profile"),
                "progress": job.get("progress") or {},
                "tela_task_id": job.get("tela_task_id"),
            }
    return None


async def state_payload(host: Any) -> dict[str, Any]:
    engine = _engine_view(host)
    tep = _tep(host)
    active = await _active_job(tep)
    manifest = await _refresh_manifest(host, tep)
    protocol: dict[str, Any] | None = None
    if manifest and not manifest.get("_stale"):
        protocol = {
            "protocol": manifest.get("protocol"),
            "engine_version": manifest.get("engine_version"),
            "ready": bool((manifest.get("state") or {}).get("ready")),
            "profiles": [p.get("id") for p in manifest.get("profiles") or []
                         if isinstance(p, dict)],
            "integrity_ok": bool((manifest.get("integrity") or {}).get("ok")),
            "manifest_sha256": (manifest.get("integrity") or {}).get("manifest_sha256"),
        }
    light = engine["light"]
    if protocol is not None and not protocol["ready"] and light == "green":
        light = "amber"
    return {
        "light": light,
        "engine": engine,
        "protocol": protocol,
        "protocol_available": tep is not None,
        "active_job": active,
        "checked_at": _now_iso(),
        "degraded": tep is None,
        "notes": ["tep-server disabled: read-only liveness lamp"] if tep is None else [],
    }


def register(host: Any) -> None:  # noqa: ANN001
    if getattr(host, "_engine_link_registered", False):
        return
    host._engine_link_registered = True

    async def get_state() -> JSONResponse:
        return JSONResponse(await state_payload(host))

    async def reconnect() -> JSONResponse:
        """Force a fresh engine probe (and manifest refetch) now."""
        await host.engine.probe()
        engine = _engine_view(host)
        manifest = await _fetch_manifest(host, _tep(host))
        protocol = None
        if manifest:
            protocol = {
                "protocol": manifest.get("protocol"),
                "ready": bool((manifest.get("state") or {}).get("ready")),
                "engine_version": manifest.get("engine_version"),
            }
        return JSONResponse({
            "ok": bool(engine.get("tela_port")),
            "light": engine["light"],
            "engine": engine,
            "protocol": protocol,
            "checked_at": _now_iso(),
        })

    async def events(request: Request) -> StreamingResponse:
        last_id = request.query_params.get("last_event_id")
        try:
            last = int(last_id) if last_id else None
        except ValueError:
            last = None

        async def stream():
            if last is None:
                # First connection: push a snapshot so the lamp is painted
                # immediately instead of waiting for the next transition.
                snap = await state_payload(host)
                payload = (
                    f"id: 0\nevent: engine.state\ndata: "
                    f"{_json({'topic': 'engine.state', 'state': 'snapshot', **snap})}\n\n"
                )
                yield payload
            async for chunk in host.events.sse(last):
                yield chunk

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                     "X-Accel-Buffering": "no"},
        )

    host.add_api_route(PREFIX + "/state", get_state, methods=["GET"], plugin_id=PID)
    host.add_api_route(PREFIX + "/reconnect", reconnect, methods=["POST"], plugin_id=PID)
    host.add_api_route(PREFIX + "/events", events, methods=["GET"], plugin_id=PID)


def _json(value: Any) -> str:
    import json as _json_mod
    return _json_mod.dumps(value, ensure_ascii=False)
