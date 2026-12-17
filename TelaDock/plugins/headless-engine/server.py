# -*- coding: utf-8 -*-
"""headless-engine plugin: expose engine state and start/stop control to Dock."""

from __future__ import annotations

import asyncio

from fastapi.responses import JSONResponse

from dock.config import DOCK_ROOT


def register(host) -> None:  # noqa: ANN001
    plugin_id = "headless-engine"

    async def state() -> dict:
        return {
            "plugin": plugin_id,
            "engine": host.engine.snapshot(),
            "dock": {
                "port": host.cfg.port,
                "headless": host.cfg.headless,
                "tela_root": str(host.cfg.tela_root),
            },
        }

    async def start():
        # Never block the HTTP caller on a cold GPU/model start. Return 202 and
        # let the background task drive warming -> ready (or error).
        if host.engine.state in ("ready", "busy"):
            return host.engine.snapshot()
        if host.engine.state != "warming":
            asyncio.create_task(host.engine.ensure_started())
        return JSONResponse(status_code=202, content=host.engine.snapshot())

    async def stop() -> dict:
        return await host.engine.stop()

    async def config() -> dict:
        return {
            "adapters": str(DOCK_ROOT / "dock" / "adapters"),
            "state": host.engine.state,
            "available_states": host.engine.STATES,
        }

    host.add_api_route("/__dock/api/headless-engine/state", state, methods=["GET"], plugin_id=plugin_id)
    host.add_api_route("/__dock/api/headless-engine/start", start, methods=["POST"], plugin_id=plugin_id)
    host.add_api_route("/__dock/api/headless-engine/stop", stop, methods=["POST"], plugin_id=plugin_id)
    host.add_api_route("/__dock/api/headless-engine/config", config, methods=["GET"], plugin_id=plugin_id)
