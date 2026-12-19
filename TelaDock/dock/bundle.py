# -*- coding: utf-8 -*-
"""Bundle (全家桶) lifecycle: resolve / validate / install / rollback / pack.

TDK-1 D4:
- ``install --bundle <id|json|zip> [--profile] [--dry-run]`` converges plugin
  enablement to a bundle profile, snapshotting ``registry.json`` first so the
  change is always reversible.
- ``rollback`` restores the snapshot (and removes plugin dirs a zip bundle
  extracted), then hot-reloads the plugin registry.
- ``bundle pack`` zips a bundle manifest plus its plugin trees into the
  ``tela-plugin``-style archive used for distribution.

State lives next to the registry file (``registry_path().parent``), so tests
that isolate ``TELA_DOCK_REGISTRY`` automatically isolate snapshots and
install records too.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

from .config import DOCK_ROOT, plugins_dir, read_json, registry_path, write_json


class BundleError(Exception):
    """User-facing bundle failure (bad ref, validation, missing plugin)."""


def bundles_dir() -> Path:
    """Bundle manifests directory (overridable for tests via TELA_DOCK_BUNDLES)."""
    override = os.environ.get("TELA_DOCK_BUNDLES")
    if override:
        return Path(override).expanduser().resolve()
    return DOCK_ROOT / "bundles"


def backup_dir() -> Path:
    return registry_path().parent / "backups"


def installs_dir() -> Path:
    return registry_path().parent / "bundle-installs"


# ---------------------------------------------------------------------------
# load / validate
# ---------------------------------------------------------------------------

def load_bundle(ref: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve a bundle ref (id, .json path, or .zip path).

    Returns ``(bundle, meta)`` where meta carries ``kind`` ("json" | "zip"),
    ``path`` and — for zips — ``zip_prefix`` / ``zip_plugin_ids``.
    """
    ref = str(ref or "").strip()
    if not ref:
        raise BundleError("bundle ref required (id, .json path or .zip path)")

    p = Path(ref).expanduser()
    if not p.is_absolute() and not p.is_file():
        alt = DOCK_ROOT / ref
        if alt.is_file():
            p = alt

    if p.is_file() and p.suffix.lower() == ".zip":
        return _load_zip_bundle(p)
    if p.is_file() and p.suffix.lower() == ".json":
        return _read_json_bundle(p), {"kind": "json", "path": p.resolve()}

    # Bundle id -> bundles/<id>.json (accept "id" or "id.json").
    stem = ref[:-5] if ref.lower().endswith(".json") else ref
    cand = bundles_dir() / f"{stem}.json"
    if cand.is_file():
        return _read_json_bundle(cand), {"kind": "json", "path": cand}
    raise BundleError(f"bundle not found: {ref}")


def _read_json_bundle(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise BundleError(f"cannot read bundle {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise BundleError(f"bundle {path.name} is not a JSON object")
    return data


def _load_zip_bundle(zip_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        zf = zipfile.ZipFile(zip_path)
    except Exception as exc:  # noqa: BLE001
        raise BundleError(f"cannot open bundle zip: {exc}") from exc
    with zf:
        names = zf.namelist()
        prefix = ""
        cand = "bundle.json" if "bundle.json" in names else None
        if cand is None:
            nested = sorted(n for n in names if n.count("/") == 1 and n.endswith("/bundle.json"))
            if nested:
                cand = nested[0]
                prefix = cand.split("/", 1)[0] + "/"
        if cand is None:
            raise BundleError(f"{zip_path.name}: no bundle.json inside")
        try:
            bundle = json.loads(zf.read(cand).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise BundleError(f"{zip_path.name}: bad bundle.json ({exc})") from exc
        if not isinstance(bundle, dict):
            raise BundleError(f"{zip_path.name}: bundle.json is not an object")
        ids: set[str] = set()
        for n in names:
            n2 = n[len(prefix):] if prefix and n.startswith(prefix) else n
            if n2.startswith("plugins/"):
                rest = n2[len("plugins/"):]
                if "/" in rest:
                    ids.add(rest.split("/", 1)[0])
    return bundle, {
        "kind": "zip",
        "path": zip_path.resolve(),
        "zip_prefix": prefix,
        "zip_plugin_ids": sorted(ids),
    }


def validate_bundle(bundle: dict[str, Any]) -> list[str]:
    """Return a list of validation errors (empty list == valid)."""
    errs: list[str] = []
    if bundle.get("schema") != "teladock-bundle/1":
        errs.append(f"unsupported schema: {bundle.get('schema')!r}")
    if not bundle.get("id"):
        errs.append("missing id")
    if not bundle.get("version"):
        errs.append("missing version")

    plugins = bundle.get("plugins")
    ids: list[str] = []
    if not isinstance(plugins, list) or not plugins:
        errs.append("plugins must be a non-empty list")
        plugins = []
    for i, entry in enumerate(plugins):
        if not isinstance(entry, dict) or not entry.get("id"):
            errs.append(f"plugins[{i}] missing id")
            continue
        pid = str(entry["id"])
        if pid in ids:
            errs.append(f"duplicate plugin id: {pid}")
        ids.append(pid)
        if not entry.get("version"):
            errs.append(f"{pid}: missing version")
    for entry in plugins:
        if not isinstance(entry, dict):
            continue
        for dep in entry.get("requires") or []:
            if str(dep) not in ids:
                errs.append(f"{entry.get('id')}: requires unknown bundle plugin {dep}")

    profiles = bundle.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        errs.append("profiles must be a non-empty object")
    else:
        for name, members in profiles.items():
            if not isinstance(members, list):
                errs.append(f"profile {name}: must be a list")
                continue
            for m in members:
                if m != "*" and str(m) not in ids:
                    errs.append(f"profile {name}: unknown plugin {m}")
    return errs


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

def _disk_version(pid: str) -> str | None:
    mp = plugins_dir() / pid / "plugin.json"
    if not mp.is_file():
        return None
    try:
        return str(json.loads(mp.read_text(encoding="utf-8")).get("version", ""))
    except Exception:  # noqa: BLE001
        return None


def resolve_plan(
    bundle: dict[str, Any],
    host: Any,
    profile: str = "full",
    *,
    assume_present: set[str] | None = None,
    strict_missing: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Compute the enablement plan for ``profile``.

    Rules:
    - profile member (or ``"*"``) -> target enabled;
    - not in profile -> target disabled;
    - entry with ``"enable": false`` -> never changed by install (opt-in);
    - plugins missing on disk -> ``action="missing"`` (error when strict).

    Returns ``(plan, notes)``. Notes cover version drift and degraded-by-design
    dependencies (a plugin enabled while its ``requires`` target is disabled —
    TDK-1 §4.2 makes that a supported degrade, not a failure).
    """
    profiles = bundle.get("profiles") or {}
    if profile not in profiles:
        available = ", ".join(str(k) for k in profiles) or "(none)"
        raise BundleError(f"unknown profile {profile!r}; available: {available}")
    assume = set(assume_present or [])
    members = [str(m) for m in profiles[profile]]
    wildcard = "*" in members

    notes: list[str] = []
    plan: list[dict[str, Any]] = []
    for entry in bundle.get("plugins") or []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        pid = str(entry["id"])
        present = (plugins_dir() / pid / "plugin.json").is_file() or pid in assume
        disk_ver = _disk_version(pid) if (plugins_dir() / pid / "plugin.json").is_file() else None
        bundle_ver = str(entry.get("version", "")).lstrip("^~")
        if disk_ver and bundle_ver and disk_ver != bundle_ver:
            notes.append(f"{pid}: bundle={bundle_ver} disk={disk_ver}")

        rec = getattr(host, "plugin_records", {}).get(pid) if host is not None else None
        current = bool(rec.get("enabled")) if rec else False
        default_off = entry.get("enable") is False

        if not present:
            target: bool | None = None
            action = "missing"
        elif default_off:
            target = current
            action = "keep_default_off"
        elif wildcard or pid in members:
            target = True
            action = "unchanged" if current else "enable"
        else:
            target = False
            action = "unchanged" if not current else "disable"

        plan.append({
            "id": pid,
            "version": disk_ver or bundle_ver,
            "present": present,
            "current": current,
            "target": target,
            "action": action,
            "requires": [str(d) for d in entry.get("requires") or []],
            "default_off": default_off,
        })

    by_id = {item["id"]: item for item in plan}
    for item in plan:
        if not item["target"]:
            continue
        for dep in item["requires"]:
            dep_item = by_id.get(dep)
            if dep_item is not None and dep_item["target"] is False:
                notes.append(
                    f"{item['id']} enabled while {dep} disabled -> degraded mode (by design)"
                )

    missing = [item["id"] for item in plan if item["action"] == "missing"]
    if missing and strict_missing:
        raise BundleError(
            "plugins missing on disk: " + ", ".join(missing)
            + " (zip bundles must carry them)"
        )
    return plan, notes


# ---------------------------------------------------------------------------
# install / rollback
# ---------------------------------------------------------------------------

def _snapshot_registry() -> Path:
    dst_dir = backup_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    src = registry_path()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst = dst_dir / f"registry-{stamp}.json"
    n = 1
    while dst.exists():
        dst = dst_dir / f"registry-{stamp}_{n}.json"
        n += 1
    if src.is_file():
        shutil.copy2(src, dst)
    else:
        dst.write_text('{"plugins": {}}\n', encoding="utf-8")
    return dst


def _save_record(record: dict[str, Any]) -> Path:
    d = installs_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{record['bundle']}.json"
    data = read_json(path, {})
    history = [record] + list(data.get("history") or [])
    write_json(path, {"latest": record, "history": history[:20]})
    return path


def _latest_record_path(bundle_id: str | None) -> Path | None:
    d = installs_dir()
    if not d.is_dir():
        return None
    if bundle_id:
        p = d / f"{bundle_id}.json"
        return p if p.is_file() else None
    cands = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _extract_zip_plugins(zip_path: Path, prefix: str, ids: list[str]) -> list[str]:
    """Extract ``plugins/<id>/`` trees from a bundle zip into plugins_dir().

    Existing plugin dirs are never clobbered. Extraction goes through a temp
    dir so a failed zip cannot leave a half-written plugin behind.
    """
    dest_root = plugins_dir()
    dest_root.mkdir(parents=True, exist_ok=True)
    # Extract into a staging dir OUTSIDE the plugins root so a failed zip can
    # never leave a folder load_plugins() would mistake for a plugin.
    stage_root = registry_path().parent / "bundle-extract-tmp"
    stage_root.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    with zipfile.ZipFile(zip_path) as zf:
        for pid in ids:
            target = dest_root / pid
            if target.exists():
                continue
            base = f"{prefix}plugins/{pid}/"
            tmp = stage_root / pid
            if tmp.exists():
                shutil.rmtree(tmp)
            for info in zf.infolist():
                if not info.filename.startswith(base):
                    continue
                rel = info.filename[len(base):]
                if not rel or rel.endswith("/"):
                    continue
                out = (tmp / rel).resolve()
                if not str(out).startswith(str(tmp.resolve())):
                    raise BundleError(f"unsafe path in bundle zip: {info.filename}")
                out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(out, "wb") as fh:
                    shutil.copyfileobj(src, fh)
            if not any(tmp.rglob("*")):
                tmp.rmdir()
                continue
            if target.exists():
                shutil.rmtree(tmp)
                continue
            shutil.move(str(tmp), str(target))
            extracted.append(pid)
    try:
        stage_root.rmdir()
    except OSError:
        pass
    return extracted


async def install_bundle(
    host: Any,
    ref: str,
    *,
    profile: str = "full",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install a bundle: validate -> (extract) -> plan -> snapshot -> apply."""
    bundle, meta = load_bundle(ref)
    errors = validate_bundle(bundle)
    if errors:
        raise BundleError("; ".join(errors))

    zip_ids = list(meta.get("zip_plugin_ids") or [])
    would_extract = [pid for pid in zip_ids
                     if not (plugins_dir() / pid / "plugin.json").is_file()]
    extracted: list[str] = []
    if meta["kind"] == "zip" and not dry_run and would_extract:
        extracted = _extract_zip_plugins(meta["path"], meta.get("zip_prefix", ""),
                                         would_extract)
        if extracted:
            host.plugin_records.clear()
            host.load_plugins()

    assume = set(zip_ids) if meta["kind"] == "zip" else set()
    plan, notes = resolve_plan(bundle, host, profile,
                               assume_present=assume, strict_missing=True)

    if dry_run:
        return {
            "ok": True, "dry_run": True,
            "bundle": bundle.get("id"), "version": bundle.get("version"),
            "profile": profile, "plan": plan, "notes": notes,
            "would_extract": would_extract,
        }

    snapshot = _snapshot_registry()
    applied: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for item in plan:
        if item["action"] not in ("enable", "disable"):
            continue
        try:
            host.set_plugin_enabled(item["id"], bool(item["target"]))
            applied.append({"id": item["id"], "enabled": bool(item["target"])})
        except Exception as exc:  # noqa: BLE001
            failed.append({"id": item["id"], "error": str(exc)[:300]})

    record = {
        "bundle": str(bundle.get("id")),
        "version": str(bundle.get("version", "")),
        "profile": profile,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "snapshot": str(snapshot),
        "extracted": extracted,
        "applied": applied,
        "failed": failed,
        "plan": plan,
        "rolled_back": False,
    }
    _save_record(record)

    for item in plan:
        if item.get("present") and item.get("target"):
            await host.events.publish("plugin.installed", {
                "plugin": item["id"],
                "version": item.get("version") or "",
                "bundle": record["bundle"],
                "profile": profile,
            })

    return {
        "ok": not failed,
        "dry_run": False,
        "bundle": record["bundle"],
        "version": record["version"],
        "profile": profile,
        "snapshot": str(snapshot),
        "plan": plan,
        "applied": applied,
        "failed": failed,
        "extracted": extracted,
        "notes": notes,
    }


async def rollback_bundle(host: Any, bundle_id: str | None = None) -> dict[str, Any]:
    """Restore the registry snapshot taken by the last (or given) install.

    Plugin dirs that the install extracted from a zip are moved aside to the
    backup dir (never deleted), then the plugin registry is hot-reloaded.
    """
    path = _latest_record_path(bundle_id or None)
    if path is None:
        raise BundleError("no bundle install record found"
                          + (f" for {bundle_id}" if bundle_id else ""))
    data = read_json(path, {})
    record = data.get("latest") or {}
    if record.get("rolled_back"):
        raise BundleError(f"already rolled back: {record.get('bundle')} @ {record.get('at')}")
    snap = Path(str(record.get("snapshot") or ""))
    if not snap.is_file():
        raise BundleError(f"registry snapshot missing: {snap}")

    before = {pid: bool(rec.get("enabled"))
              for pid, rec in getattr(host, "plugin_records", {}).items()}

    shutil.copy2(snap, registry_path())

    removed: list[str] = []
    for pid in record.get("extracted") or []:
        d = plugins_dir() / str(pid)
        if d.is_dir():
            bdir = backup_dir()
            bdir.mkdir(parents=True, exist_ok=True)
            target = bdir / f"plugin-{pid}-{time.strftime('%Y%m%d_%H%M%S')}"
            n = 1
            while target.exists():
                target = bdir / f"plugin-{pid}-{time.strftime('%Y%m%d_%H%M%S')}_{n}"
                n += 1
            shutil.move(str(d), str(target))
            removed.append(str(pid))

    host.plugin_records.clear()
    host.load_plugins()

    changed: list[dict[str, Any]] = []
    for pid, rec in getattr(host, "plugin_records", {}).items():
        now = bool(rec.get("enabled"))
        if pid in before and before[pid] != now:
            changed.append({"plugin": pid, "enabled": now})
            await host.events.publish("plugins.changed", {"plugin": pid, "enabled": now})

    record["rolled_back"] = True
    record["rolled_back_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["latest"] = record
    write_json(path, data)

    return {
        "ok": True,
        "bundle": record.get("bundle"),
        "restored_registry": str(snap),
        "removed_plugins": removed,
        "changed": changed,
    }


# ---------------------------------------------------------------------------
# introspection / pack
# ---------------------------------------------------------------------------

def list_bundles() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    d = bundles_dir()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.json")):
        try:
            b = _read_json_bundle(f)
            out.append({
                "id": str(b.get("id") or f.stem),
                "version": str(b.get("version") or ""),
                "source": str(f),
                "plugins": [str(e.get("id")) for e in b.get("plugins", [])
                            if isinstance(e, dict)],
                "profiles": list((b.get("profiles") or {}).keys()),
                "valid": not validate_bundle(b),
            })
        except BundleError as exc:
            out.append({"id": f.stem, "source": str(f), "error": str(exc)})
    return out


def list_installs() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    d = installs_dir()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        rec = (read_json(f, {}).get("latest") or {})
        item = {k: rec.get(k) for k in
                ("bundle", "version", "profile", "at", "rolled_back",
                 "rolled_back_at", "extracted", "snapshot")}
        item["record"] = str(f)
        out.append(item)
    return out


def pack_bundle(ref: str, out_dir: str | Path | None = None) -> Path:
    """Zip a bundle manifest + its plugin trees into ``<id>.zip``."""
    bundle, meta = load_bundle(ref)
    errors = validate_bundle(bundle)
    if errors:
        raise BundleError("; ".join(errors))
    if meta["kind"] == "zip":
        # Already a zip; just return it.
        return meta["path"]

    out = Path(out_dir) if out_dir else DOCK_ROOT / "dist"
    out.mkdir(parents=True, exist_ok=True)
    zip_path = out / f"{bundle['id']}.zip"
    if zip_path.exists():
        zip_path.unlink()

    root = plugins_dir()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle.json",
                    json.dumps(bundle, ensure_ascii=False, indent=2) + "\n")
        for entry in bundle.get("plugins") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            pid = str(entry["id"])
            src = root / pid
            if not src.is_dir():
                raise BundleError(f"cannot pack: plugin missing on disk: {pid}")
            for path in sorted(src.rglob("*")):
                rel = path.relative_to(src)
                if set(rel.parts) & {"__pycache__", ".git", ".pytest_cache"}:
                    continue
                if path.suffix in (".pyc", ".pyo"):
                    continue
                if path.is_file():
                    zf.write(path, f"plugins/{pid}/{rel.as_posix()}")
    return zip_path
