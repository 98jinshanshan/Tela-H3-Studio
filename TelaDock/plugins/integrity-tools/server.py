# -*- coding: utf-8 -*-
"""integrity-tools plugin (D3): local integrity helpers running as a Dock plugin.

Migration target from TDK-1 §2: the legacy local customizations (git-safe update,
integrity re-sign) move out of ad-hoc CLI usage into the plugin family, while the
9 protected Tela files stay untouched (D3 acceptance: 受保护文件零改动).

Endpoints (all loopback, read-mostly):
  GET  /__dock/api/integrity-tools/state     summary: manifest/key/git/boundary
  GET  /__dock/api/integrity-tools/verify    read-only official local verification
  GET  /__dock/api/integrity-tools/boundary  run TelaDock/scripts/check_sync_boundaries.py
  POST /__dock/api/integrity-tools/resign    explicit-confirmed local re-sign

This plugin NEVER modifies protected file content itself. Re-signing only
rewrites studio/integrity_manifest.json (plus the public modulus constant in
integrity_guard.py, exactly like the legacy tools/sign_integrity.py), runs only
when the local private key exists, and requires body {"confirm": "re-sign"}.

Verification is local-stage only (RSA + SHA-256 against disk) — never touches
the network, so the endpoint is deterministic for contract tests.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from dock.config import DOCK_ROOT

PID = "integrity-tools"
CONFIRM_TOKEN = "re-sign"
_REPO_ROOT = DOCK_ROOT.parent


def _studio_root(host) -> Path:  # noqa: ANN001
    """Repo root that carries studio/ + .keys/ (Dock lives in <root>/TelaDock)."""
    return Path(host.cfg.tela_root).resolve()


def _git_text(root: Path, *args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotepath=false", *args],
            capture_output=True, text=True, timeout=20, encoding="utf-8",
            errors="replace",
        )
        return (proc.stdout or "").strip() if proc.returncode == 0 else ""
    except Exception:
        return ""


def _guard():
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))
    from studio.core import integrity_guard as guard  # type: ignore

    return guard


def _protected_list() -> tuple[str, ...]:
    try:
        return tuple(_guard().PROTECTED_RELATIVE_PATHS)
    except Exception:
        return ()


def _run_verify(root: Path) -> dict[str, Any]:
    """Local-stage verification via the official guard building blocks.

    Uses _evaluate_manifest_against_disk directly (no remote stage), keeping
    this endpoint offline-deterministic.
    """
    guard = _guard()
    manifest_path = root / "studio" / "integrity_manifest.json"
    if not manifest_path.is_file():
        return {
            "ok": False, "stage": "local", "reason": "manifest_missing",
            "version": "", "local_ok": False,
            "tampered_files": ["studio/integrity_manifest.json"],
        }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {
            "ok": False, "stage": "local", "reason": "manifest_parse_error",
            "version": "", "local_ok": False,
            "tampered_files": ["studio/integrity_manifest.json"],
        }
    expected_version = str(guard.STUDIO_VERSION)
    expected_notice = guard.compute_notice_sha256(guard.OFFICIAL_AUTHOR_INFO)
    ok, reason, mismatched = guard._evaluate_manifest_against_disk(
        manifest, root, expected_version=expected_version,
        expected_notice_sha=expected_notice,
    )
    # Whitelist fields: never leak absolute paths or raw exception text.
    return {
        "ok": bool(ok),
        "stage": "local",
        "reason": str(reason),
        "version": str(manifest.get("version") or ""),
        "local_ok": bool(ok),
        "tampered_files": list(mismatched),
    }


def register(host) -> None:  # noqa: ANN001
    def _state_payload() -> dict[str, Any]:
        root = _studio_root(host)
        key_path = root / ".keys" / "studio_integrity_private.json"
        manifest = root / "studio" / "integrity_manifest.json"
        signer = root / "tools" / "sign_integrity.py"
        branch = _git_text(root, "rev-parse", "--abbrev-ref", "HEAD")
        dirty = (
            _git_text(root, "diff", "--name-only", "HEAD", "--", *_protected_list())
            if branch else ""
        )
        dirty_files = [line for line in dirty.splitlines() if line.strip()]
        return {
            "root_kind": "studio-repo",
            "is_git_repo": (root / ".git").exists(),
            "branch": branch or None,
            "manifest_present": manifest.is_file(),
            "private_key_present": key_path.is_file(),
            "signer_present": signer.is_file(),
            "protected_count": len(_protected_list()),
            "protected_dirty": dirty_files,
            "protected_clean": bool(branch) and not dirty_files,
        }

    async def state() -> dict[str, Any]:
        payload = _state_payload()
        payload["plugin"] = PID
        try:
            payload["verify"] = _run_verify(_studio_root(host))
        except Exception as exc:  # noqa: BLE001
            payload["verify"] = {"ok": False, "reason": f"verify_unavailable: {type(exc).__name__}"}
        return payload

    async def verify() -> dict[str, Any]:
        out = _run_verify(_studio_root(host))
        out["plugin"] = PID
        return out

    async def boundary() -> dict[str, Any]:
        root = _studio_root(host)
        # Repo layout: <root>/TelaDock/scripts/...; fat-skill layout: this
        # plugin's own TelaDock root (assets/teladock) carries scripts/ too.
        candidates = (
            root / "TelaDock" / "scripts" / "check_sync_boundaries.py",
            DOCK_ROOT / "scripts" / "check_sync_boundaries.py",
        )
        script = next((c for c in candidates if c.is_file()), None)
        if script is None:
            raise HTTPException(404, detail="check_sync_boundaries.py not found")
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(root), capture_output=True, text=True, timeout=120,
            encoding="utf-8", errors="replace",
        )
        lines = [
            ln for ln in (proc.stdout or "").splitlines()
            if ln.startswith(("[OK]", "[WARN]", "[BLOCK]"))
        ]
        return {
            "plugin": PID,
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "checks": lines,
            "blocking": [ln for ln in lines if ln.startswith("[BLOCK]")],
        }

    async def resign(request: Request) -> dict[str, Any]:
        root = _studio_root(host)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - empty body
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(400, detail="JSON object body required")
        if str(body.get("confirm", "")).strip() != CONFIRM_TOKEN:
            raise HTTPException(400, detail=f"confirm='{CONFIRM_TOKEN}' required to re-sign")
        key_path = root / ".keys" / "studio_integrity_private.json"
        if not key_path.is_file():
            raise HTTPException(409, detail="local signing key absent; re-sign unavailable")
        signer = root / "tools" / "sign_integrity.py"
        if not signer.is_file():
            raise HTTPException(404, detail="tools/sign_integrity.py not found")
        proc = subprocess.run(
            [sys.executable, str(signer)],
            cwd=str(root), capture_output=True, text=True, timeout=180,
            encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise HTTPException(500, detail=err[-1] if err else f"sign exit {proc.returncode}")
        try:
            await host.events.publish("integrity.resigned", {"plugin": PID})
        except Exception:  # noqa: BLE001 - event bus optional in tests
            pass
        out = _run_verify(root)
        out.update({"plugin": PID, "resigned": True, "message": (proc.stdout or "").strip()})
        return out

    host.add_api_route("/__dock/api/integrity-tools/state", state, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/integrity-tools/verify", verify, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/integrity-tools/boundary", boundary, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/integrity-tools/resign", resign, methods=["POST"], plugin_id=PID)
