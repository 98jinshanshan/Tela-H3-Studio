# -*- coding: utf-8 -*-
"""plugin-manager plugin: registry API for listing/enabling/disabling/reloading plugins."""

from __future__ import annotations

from fastapi import HTTPException

PID = "plugin-manager"


def register(host) -> None:  # noqa: ANN001
    async def list_plugins() -> dict:
        return {"plugins": host.plugin_list(), "adapter": host.adapter}

    async def enable(plugin_id: str) -> dict:
        return host.set_plugin_enabled(plugin_id, True)

    async def disable(plugin_id: str) -> dict:
        return host.set_plugin_enabled(plugin_id, False)

    async def reload_all() -> dict:
        host.plugin_records.clear()
        host.load_plugins()
        return {"plugins": host.plugin_list()}

    async def registry() -> dict:
        return host._registry()

    host.add_api_route("/__dock/api/plugin-manager/plugins", list_plugins, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/{plugin_id}/enable", enable, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/{plugin_id}/disable", disable, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/reload", reload_all, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/registry", registry, methods=["GET"], plugin_id=PID)
