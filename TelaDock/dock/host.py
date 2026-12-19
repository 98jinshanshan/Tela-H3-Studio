# -*- coding: utf-8 -*-
"""TelaDock host: loopback reverse proxy, runtime HTML injection, plugin loader."""

from __future__ import annotations

import asyncio
import functools
import importlib.util
import json
import mimetypes
import sys
import time
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse

from .config import (
    CONFIG_PATH, DOCK_ROOT, DATA_DIR, PLUGINS_DIR, plugins_dir, registry_path,
    DockConfig, read_json, write_json,
)
from .engine import EngineController
from .events import EventBus

HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length", "content-encoding",
}
REQUEST_DROP_HEADERS = {"host", "content-length", "accept-encoding", "connection"}
INJECT_TAG = (
    '\n<!-- TelaDock runtime injection -->\n'
    '<link rel="stylesheet" href="/__dock/dock.css" />\n'
    '<script type="module" src="/__dock/bootstrap.js"></script>\n'
)


class DockHost:
    def __init__(self, cfg: DockConfig | None = None) -> None:
        self.cfg = cfg or DockConfig.load()
        self.cfg.tela_root.mkdir(parents=True, exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.app = FastAPI(title="TelaDock", docs_url=None, redoc_url=None)
        self.events = EventBus()
        self.engine = EngineController(self)
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=3.0),
            follow_redirects=False,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        self.plugin_records: dict[str, dict[str, Any]] = {}
        self._plugin_modules: dict[str, Any] = {}
        self.adapter: dict[str, Any] = self._load_adapter()
        self._catch_all_route = None
        self._register_core_routes()
        self.load_plugins()

    # ---------- config / adapter ----------

    def _load_adapter(self) -> dict[str, Any]:
        path = DOCK_ROOT / "dock" / "adapters" / "tela-0.5.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"tela_range": ">=0.5.0", "slots": {}}

    # ---------- plugin registry ----------

    def _registry(self) -> dict[str, Any]:
        raw = read_json(registry_path(), {"plugins": {}})
        if not isinstance(raw.get("plugins"), dict):
            raw["plugins"] = {}
        return raw

    def _save_registry(self, registry: dict[str, Any]) -> None:
        write_json(registry_path(), registry)

    def is_plugin_enabled(self, plugin_id: str) -> bool:
        rec = self.plugin_records.get(plugin_id)
        return bool(rec and rec.get("enabled"))

    def load_plugins(self) -> None:
        registry = self._registry()
        pdir = plugins_dir()
        if not pdir.is_dir():
            return
        for folder in sorted(p for p in pdir.iterdir() if p.is_dir()):
            manifest_path = folder / "plugin.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                self.plugin_records[folder.name] = {
                    "id": folder.name, "enabled": False, "error": f"bad manifest: {exc}",
                    "ui": "", "slots": [], "version": "0", "path": str(folder),
                }
                continue
            pid = str(manifest.get("id") or folder.name)
            saved = registry["plugins"].get(pid, {})
            enabled = bool(saved.get("enabled", manifest.get("enabled", True)))
            ui_rel = manifest.get("ui") or ("ui/index.js" if (folder / "ui" / "index.js").is_file() else "")
            rec = {
                "id": pid,
                "name": manifest.get("name", pid),
                "version": str(manifest.get("version", "0")),
                "description": manifest.get("description", ""),
                "type": manifest.get("type", "service"),
                "enabled": enabled,
                "ui": f"/__dock/plugins/{pid}/ui/{ui_rel.split('/', 1)[1]}" if ui_rel.startswith("ui/") else "",
                "slots": manifest.get("slots", []),
                "path": str(folder),
                "error": "",
            }
            self.plugin_records[pid] = rec
            if enabled:
                self._load_plugin_module(pid, folder)

    def _load_plugin_module(self, pid: str, folder: Path) -> None:
        server = folder / "server.py"
        if not server.is_file():
            return
        try:
            module_name = f"teladock_plugin_{pid.replace('-', '_')}"
            cached = self._plugin_modules.get(module_name)
            if cached is not None:
                # Already loaded and registered once. Re-exec would re-run
                # register() on unguarded plugins and duplicate routes, and
                # importlib.reload() cannot work here anyway: our synthetic
                # module names are not resolvable through sys.path lookups.
                # The enabled gate inside add_api_route() handles toggling.
                sys.modules[module_name] = cached
                return
            spec = importlib.util.spec_from_file_location(module_name, server)
            if not spec or not spec.loader:
                raise RuntimeError("cannot load plugin module")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            register = getattr(module, "register", None)
            if callable(register):
                register(self)
            # Cache only after register() succeeded so a failed plugin is
            # retried on the next load_plugins() instead of being stuck.
            self._plugin_modules[module_name] = module
        except Exception as exc:
            self.plugin_records[pid]["enabled"] = False
            self.plugin_records[pid]["error"] = f"load failed: {exc}"

    def plugin_list(self) -> list[dict[str, Any]]:
        return [dict(v) for v in sorted(self.plugin_records.values(), key=lambda x: x["id"])]

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        rec = self.plugin_records.get(plugin_id)
        if not rec:
            raise HTTPException(404, detail=f"unknown plugin: {plugin_id}")
        registry = self._registry()
        registry["plugins"][plugin_id] = {"enabled": bool(enabled)}
        self._save_registry(registry)
        rec["enabled"] = bool(enabled)
        module_name = f"teladock_plugin_{plugin_id.replace('-', '_')}"
        if enabled and module_name not in self._plugin_modules:
            self._load_plugin_module(plugin_id, Path(rec["path"]))
        asyncio.create_task(self.events.publish("plugins.changed", {
            "plugin": plugin_id, "enabled": bool(enabled),
        }))
        return dict(rec)

    # ---------- core routes ----------

    def _register_core_routes(self) -> None:
        app = self.app

        @app.on_event("startup")
        async def _startup() -> None:
            await self.engine.start_monitor()
            if self.cfg.headless:
                asyncio.create_task(self.engine.ensure_started())
            else:
                asyncio.create_task(self.engine.probe())

        @app.on_event("shutdown")
        async def _shutdown() -> None:
            await self.engine.close()
            await self.client.aclose()

        @app.get("/__dock/", response_class=HTMLResponse)
        async def dock_page() -> HTMLResponse:
            return HTMLResponse(
                "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Tela Dock</title>"
                '<link rel="stylesheet" href="/__dock/dock.css"></head><body>'
                '<main id="dock-page" class="dock-page">'
                '<div class="dock-head">'
                '<div><h1>Tela Dock</h1>'
                '<p class="dock-sub">本地引擎插排 · 插件宿主状态</p></div>'
                '<button type="button" class="dock-btn" id="dock-back-btn" '
                'style="display:none;" title="返回打开本面板的页面">返回原页面</button>'
                '</div>'
                '<div id="dock-slots"></div>'
                '</main><script type="module" src="/__dock/bootstrap.js"></script>'
                '<script>(function(){var b=document.getElementById("dock-back-btn");'
                'if(window.parent&&window.parent!==window){b.style.display="";'
                'b.onclick=function(){window.parent.postMessage({type:"tela-dock-close"},"*");};}'
                '})();</script>'
                '</body></html>'
            )

        @app.get("/__dock/config.json")
        async def dock_config() -> JSONResponse:
            return JSONResponse({
                "base": "/__dock",
                "adapter": self.adapter,
                "plugins": [r for r in self.plugin_records.values() if r.get("enabled")],
                "tela_root": str(self.cfg.tela_root),
                "headless": self.cfg.headless,
            })

        @app.get("/__dock/manifest.json")
        async def dock_manifest() -> JSONResponse:
            return JSONResponse({
                "schema": "teladock-manifest/1",
                "plugins": [
                    {
                        "id": r["id"], "version": r["version"], "ui": r["ui"],
                        "slots": r["slots"], "name": r.get("name", r["id"]),
                    }
                    for r in self.plugin_records.values() if r.get("enabled") and r.get("ui")
                ],
            })

        @app.get("/__dock/events")
        async def dock_events(request: Request):
            last_id = request.query_params.get("last_event_id")
            try:
                last = int(last_id) if last_id else None
            except ValueError:
                last = None

            async def stream():
                async for chunk in self.events.sse(last):
                    yield chunk

            return StreamingResponse(
                stream(), media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
            )

        @app.get("/__dock/bootstrap.js")
        def bootstrap_js():
            return FileResponse(DOCK_ROOT / "dock" / "static" / "bootstrap.js", media_type="text/javascript")

        @app.get("/__dock/sdk.js")
        def sdk_js():
            return FileResponse(DOCK_ROOT / "dock" / "static" / "sdk.js", media_type="text/javascript")

        @app.get("/__dock/dock.css")
        def dock_css():
            return FileResponse(DOCK_ROOT / "dock" / "static" / "dock.css", media_type="text/css")

        @app.get("/__dock/plugins/{plugin_id}/ui/{asset_path:path}")
        def plugin_ui(plugin_id: str, asset_path: str):
            rec = self.plugin_records.get(plugin_id)
            if not rec:
                raise HTTPException(404, "plugin not found")
            base = Path(rec["path"]) / "ui"
            target = (base / asset_path).resolve()
            if not str(target).startswith(str(base.resolve())) or not target.is_file():
                raise HTTPException(404, "asset not found")
            media, _ = mimetypes.guess_type(str(target))
            return FileResponse(target, media_type=media or "application/octet-stream")

        # TEP-1/TUP-1 plugins register under this namespace.
        self.app.add_api_route(
            "/__dock/api/plugins", self._api_plugins, methods=["GET"],
        )

        # Catch-all proxy must be registered last.
        self.app.add_api_route(
            "/{path:path}", self._proxy,
            methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
            include_in_schema=False,
        )
        self._catch_all_route = self.app.router.routes[-1]

    # ---------- plugin API helpers ----------

    def add_api_route(self, path: str, endpoint: Callable, *, methods: list[str], plugin_id: str) -> None:
        @functools.wraps(endpoint)
        async def guarded(*args: Any, **kwargs: Any) -> Any:
            if not self.is_plugin_enabled(plugin_id):
                raise HTTPException(status_code=403, detail=f"plugin disabled: {plugin_id}")
            result = endpoint(*args, **kwargs)
            if asyncio.iscoroutine(result):
                result = await result
            return result

        self.app.add_api_route(path, guarded, methods=methods, include_in_schema=False)
        route = self.app.router.routes.pop()
        if self._catch_all_route and self._catch_all_route in self.app.router.routes:
            idx = self.app.router.routes.index(self._catch_all_route)
            self.app.router.routes.insert(idx, route)
        else:
            self.app.router.routes.append(route)

    async def _api_plugins(self) -> dict[str, Any]:
        return {
            "plugins": [
                {k: v for k, v in rec.items() if k != "path"}
                for rec in self.plugin_records.values()
            ],
            "adapter": self.adapter.get("tela_range", ""),
            "dock_root": str(DOCK_ROOT),
        }

    # ---------- proxy ----------

    @staticmethod
    def _clean_request_headers(request: Request) -> dict[str, str]:
        headers = {}
        for key, value in request.headers.items():
            lk = key.lower()
            if lk in REQUEST_DROP_HEADERS:
                continue
            headers[key] = value
        headers["Accept-Encoding"] = "identity"
        return headers

    @staticmethod
    def _clean_response_headers(headers: httpx.Headers) -> dict[str, str]:
        return {k: v for k, v in headers.items() if k.lower() not in HOP_HEADERS}

    async def _proxy(self, request: Request, path: str) -> Response:
        port = self.engine.tela_port or (await self.engine.probe())[0]
        if not port:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "ENGINE_NOT_READY",
                    "message": "Tela engine is not running. Start Dock with --headless or open Tela Studio.exe.",
                    "engine": self.engine.snapshot(),
                },
            )
        url = f"http://127.0.0.1:{port}/{path}"
        headers = self._clean_request_headers(request)
        # D7 统一入口：告诉引擎此请求已过 Dock 反代，首页不要再 307 跳回
        # Dock（否则反代 ↔ 引擎互相重定向死循环）。头名与
        # studio/dock_discovery.PROXIED_HEADER 保持一致。
        headers["X-TelaDock-Proxied"] = "1"
        body = await request.body() if request.method in ("POST", "PUT", "PATCH", "DELETE") else None
        upstream = self.client.build_request(
            request.method, url, params=request.query_params, headers=headers, content=body,
        )

        if path == "" or path == "/":
            resp = await self.client.send(upstream, stream=False)
            text = resp.text
            if "</body>" in text.lower():
                idx = text.lower().rfind("</body>")
                text = text[:idx] + INJECT_TAG + text[idx:]
            else:
                text += INJECT_TAG
            return HTMLResponse(
                text, status_code=resp.status_code,
                headers=self._clean_response_headers(resp.headers),
            )

        resp = await self.client.send(upstream, stream=True)

        async def body_stream():
            try:
                async for chunk in resp.aiter_bytes():
                    yield chunk
            finally:
                await resp.aclose()

        media_type = resp.headers.get("content-type", "").split(";", 1)[0] or None
        return StreamingResponse(
            body_stream(), status_code=resp.status_code,
            headers=self._clean_response_headers(resp.headers), media_type=media_type,
        )

    # ---------- lifecycle ----------

    async def startup(self) -> None:
        await self.engine.start_monitor()
        if self.cfg.headless:
            asyncio.create_task(self.engine.ensure_started())
        else:
            asyncio.create_task(self.engine.probe())

    async def shutdown(self) -> None:
        await self.engine.close()
        await self.client.aclose()
