# -*- coding: utf-8 -*-
"""TelaDock command line entrypoint."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import uvicorn

from .config import CONFIG_PATH, DOCK_ROOT, DockConfig, read_json
from .host import DockHost


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="TelaDock", description="Out-of-tree plugin host for Tela Studio")
    p.add_argument("--port", type=int, default=None, help="Dock listen port (default: 17900)")
    p.add_argument("--tela-root", default=None, help="Path to Tela Studio root")
    p.add_argument("--headless", action="store_true", help="Start Tela engine hidden and do not open browser")
    sub = p.add_subparsers(dest="command")

    start = sub.add_parser("start", help="Run Dock server")
    start.add_argument("--host", default=None)

    sub.add_parser("status", help="Show Dock and engine status")

    plug = sub.add_parser("plugin", help="Manage plugins")
    plug.add_argument("action", choices=["list", "enable", "disable", "reload"])
    plug.add_argument("plugin_id", nargs="?")

    bundle = sub.add_parser("bundle", help="Inspect a plugin bundle manifest")
    bundle.add_argument("action", choices=["inspect"])
    bundle.add_argument("path")

    return p


def _cfg_from_args(args: argparse.Namespace) -> DockConfig:
    overrides: dict = {}
    if args.port is not None:
        overrides["port"] = args.port
    if args.tela_root:
        overrides["tela_root"] = str(Path(args.tela_root).expanduser().resolve())
    if args.headless:
        overrides["headless"] = True
    if getattr(args, "host", None):
        overrides["host"] = args.host
    return DockConfig.load(overrides)


def cmd_start(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    host = DockHost(cfg)
    print(f"TelaDock listening on http://{cfg.host}:{cfg.port}/__dock/")
    print(f"Tela root: {cfg.tela_root}")
    if cfg.headless:
        print("Headless mode: Tela engine will start without a browser window.")
    uvicorn.run(host.app, host=cfg.host, port=cfg.port, log_level="warning")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    host = DockHost(cfg)

    async def run() -> None:
        await host.engine.probe()

    asyncio.run(run())
    engine = host.engine.snapshot()
    print("TelaDock")
    print(f"  dock_root   : {DOCK_ROOT}")
    print(f"  config      : {CONFIG_PATH}")
    print(f"  bind        : {cfg.host}:{cfg.port}")
    print(f"  tela_root   : {cfg.tela_root}")
    print(f"  engine      : {engine['state']} (reason={engine['reason'] or '-'})")
    print(f"  tela_port   : {engine['tela_port'] or '-'}")
    print(f"  version     : {engine['version'] or '-'}")
    print("Plugins")
    for rec in host.plugin_list():
        flag = "on " if rec["enabled"] else "off"
        print(f"  [{flag}] {rec['id']} v{rec['version']} {rec.get('error', '')}")
    return 0


def cmd_plugin(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    host = DockHost(cfg)

    if args.action == "list":
        for rec in host.plugin_list():
            print(f"{rec['id']}\t{rec['version']}\t{'on' if rec['enabled'] else 'off'}")
        return 0
    if not args.plugin_id:
        print("plugin id required", file=sys.stderr)
        return 2

    if args.action == "reload":
        host.plugin_records.clear()
        host.load_plugins()
        print("plugins reloaded")
        return 0

    async def run() -> None:
        host.set_plugin_enabled(args.plugin_id, args.action == "enable")

    asyncio.run(run())
    print(f"{args.plugin_id}: {args.action}d")
    return 0


def cmd_bundle(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    if not path.is_file():
        print(f"bundle not found: {path}", file=sys.stderr)
        return 2
    data = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps({
        "id": data.get("id"),
        "version": data.get("version"),
        "tela": data.get("tela"),
        "plugins": [p.get("id") for p in data.get("plugins", [])],
        "profiles": list((data.get("profiles") or {}).keys()),
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        args.command = "start"
    if args.command == "start":
        return cmd_start(args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "plugin":
        return cmd_plugin(args)
    if args.command == "bundle":
        return cmd_bundle(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
