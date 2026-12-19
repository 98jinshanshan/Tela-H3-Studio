# -*- coding: utf-8 -*-
"""TelaDock command line entrypoint."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import uvicorn

from .bundle import (
    BundleError, install_bundle, load_bundle, pack_bundle, rollback_bundle,
    validate_bundle,
)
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

    bundle = sub.add_parser("bundle", help="Inspect or pack a plugin bundle")
    bundle.add_argument("action", choices=["inspect", "pack", "list"])
    bundle.add_argument("path", nargs="?")
    bundle.add_argument("--out", default=None, help="pack: output directory")

    inst = sub.add_parser("install", help="One-shot bundle install (TDK-1 D4)")
    inst.add_argument("--bundle", required=True,
                      help="bundle id (bundles/<id>.json), .json path or .zip path")
    inst.add_argument("--profile", default="full",
                      help="profile to converge to (default: full)")
    inst.add_argument("--dry-run", action="store_true",
                      help="print the enablement plan without changing anything")

    roll = sub.add_parser("rollback", help="Restore the registry snapshot of a bundle install")
    roll.add_argument("bundle", nargs="?", default=None,
                      help="bundle id (default: most recent install)")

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
    try:
        if args.action == "list":
            from .bundle import list_bundles
            print(json.dumps(list_bundles(), ensure_ascii=False, indent=2))
            return 0
        if not args.path:
            print("bundle path or id required", file=sys.stderr)
            return 2
        if args.action == "pack":
            out = pack_bundle(args.path, args.out)
            print(f"packed {out}")
            return 0
        data, meta = load_bundle(args.path)
        errors = validate_bundle(data)
        out = {
            "id": data.get("id"),
            "version": data.get("version"),
            "tela": data.get("tela"),
            "host_api": data.get("host_api"),
            "source": str(meta.get("path")),
            "kind": meta.get("kind"),
            "plugins": [p.get("id") for p in data.get("plugins", [])
                        if isinstance(p, dict)],
            "profiles": list((data.get("profiles") or {}).keys()),
            "valid": not errors,
            "errors": errors,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    except BundleError as exc:
        print(f"bundle error: {exc}", file=sys.stderr)
        return 2


def cmd_install(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    host = DockHost(cfg)

    async def run() -> dict:
        return await install_bundle(host, args.bundle,
                                    profile=args.profile,
                                    dry_run=args.dry_run)

    try:
        res = asyncio.run(run())
    except BundleError as exc:
        print(f"install failed: {exc}", file=sys.stderr)
        return 2

    verb = "would install" if res.get("dry_run") else "installed"
    print(f"{verb} {res['bundle']} v{res.get('version')} profile={res['profile']}")
    for item in res.get("plan", []):
        mark = {"enable": "+", "disable": "-", "unchanged": "=",
                "missing": "?", "keep_default_off": "*"}.get(item["action"], "?")
        print(f"  [{mark}] {item['id']} {item['action']} "
              f"(target={'on' if item['target'] else 'off'})")
    for note in res.get("notes", []):
        print(f"  [note] {note}")
    for err in res.get("failed", []):
        print(f"  [fail] {err['id']}: {err['error']}", file=sys.stderr)
    if res.get("snapshot"):
        print(f"  snapshot: {res['snapshot']}")
    return 0 if res.get("ok") else 1


def cmd_rollback(args: argparse.Namespace) -> int:
    cfg = _cfg_from_args(args)
    host = DockHost(cfg)

    async def run() -> dict:
        return await rollback_bundle(host, args.bundle)

    try:
        res = asyncio.run(run())
    except BundleError as exc:
        print(f"rollback failed: {exc}", file=sys.stderr)
        return 2
    print(f"rolled back {res['bundle']}")
    print(f"  restored registry: {res['restored_registry']}")
    for pid in res.get("removed_plugins", []):
        print(f"  removed extracted plugin dir: {pid} (moved to backups)")
    for ch in res.get("changed", []):
        state = "enabled" if ch["enabled"] else "disabled"
        print(f"  {ch['plugin']}: {state}")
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
    if args.command == "install":
        return cmd_install(args)
    if args.command == "rollback":
        return cmd_rollback(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
