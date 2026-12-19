# -*- coding: utf-8 -*-
"""plugin-manager plugin: registry API for listing/enabling/disabling/reloading
plugins, plus the D4 全家桶 (bundle) install / inspect / rollback surface."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException, Request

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

    # ---------- D4 bundle surface ----------

    def _bundle_mod():
        # Imported lazily so a broken dock/bundle.py never kills plugin load.
        from dock import bundle as mod
        return mod

    async def bundles() -> dict:
        mod = _bundle_mod()
        return {"bundles": mod.list_bundles(), "installs": mod.list_installs()}

    async def bundle_inspect(bundle_id: str) -> dict:
        mod = _bundle_mod()
        try:
            data, meta = mod.load_bundle(bundle_id)
        except mod.BundleError as exc:
            raise HTTPException(404, detail=str(exc)) from exc
        errors = mod.validate_bundle(data)
        return {
            "id": data.get("id"),
            "version": data.get("version"),
            "source": str(meta.get("path")),
            "kind": meta.get("kind"),
            "plugins": [p.get("id") for p in data.get("plugins", [])
                        if isinstance(p, dict)],
            "profiles": list((data.get("profiles") or {}).keys()),
            "valid": not errors,
            "errors": errors,
        }

    async def bundle_install(request: Request) -> dict:
        mod = _bundle_mod()
        body: dict[str, Any] = {}
        try:
            raw = await request.body()
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    body = parsed
        except Exception:  # noqa: BLE001
            body = {}
        ref = str(body.get("bundle") or body.get("id") or "").strip()
        if not ref:
            raise HTTPException(400, detail="bundle field required")
        profile = str(body.get("profile") or "full")
        dry_run = bool(body.get("dry_run"))
        try:
            return await mod.install_bundle(host, ref, profile=profile,
                                            dry_run=dry_run)
        except mod.BundleError as exc:
            raise HTTPException(400, detail=str(exc)) from exc

    async def bundle_rollback(request: Request) -> dict:
        mod = _bundle_mod()
        body: dict[str, Any] = {}
        try:
            raw = await request.body()
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    body = parsed
        except Exception:  # noqa: BLE001
            body = {}
        bundle_id = str(body.get("bundle") or "").strip() or None
        try:
            return await mod.rollback_bundle(host, bundle_id)
        except mod.BundleError as exc:
            raise HTTPException(400, detail=str(exc)) from exc

    host.add_api_route("/__dock/api/plugin-manager/plugins", list_plugins, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/{plugin_id}/enable", enable, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/{plugin_id}/disable", disable, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/reload", reload_all, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/registry", registry, methods=["GET"], plugin_id=PID)
    # D4 全家桶. Fixed segments ("bundles/...") never collide with the
    # {plugin_id}/{enable|disable} wildcards above (different tail segments),
    # so registration order here is safe.
    host.add_api_route("/__dock/api/plugin-manager/bundles", bundles, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/bundles/{bundle_id}/inspect",
                       bundle_inspect, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/bundles/install",
                       bundle_install, methods=["POST"], plugin_id=PID)
    host.add_api_route("/__dock/api/plugin-manager/bundles/rollback",
                       bundle_rollback, methods=["POST"], plugin_id=PID)
