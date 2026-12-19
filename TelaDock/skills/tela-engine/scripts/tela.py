#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tela-engine skill kernel CLI (TSK-1 S1).

Agent-agnostic driver: only the Python standard library is required.
S1 talks to the tup-socket plugin through the legacy.v053 plug; native.v1 /
mcp.v1 / quote / submit / events / assets commands require tep-server
(TDK D1 / TUP-1 S3) and are reported explicitly rather than faked.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SOCKET_PROTOCOL = "tup/1"
LEGACY_PLUG = "legacy.v053"
NATIVE_PLUG = "native.v1"
TEP_BASE = "/engine/v1"
DOCK_PORT_RANGE = range(17900, 17910)
TELA_PORT_RANGE = range(17860, 17890)
DEFAULT_TIMEOUT = 8.0
PROBE_TIMEOUT = 0.6
PREFERRED_TIMEOUT = 6.0
TERMINAL_STATES = ("done", "failed", "canceled")


def _socket_file() -> Path:
    override = os.environ.get("TELA_SOCKET_FILE")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return base / "TelaStudio" / "sockets.json"
    return Path.home() / ".config" / "tela" / "sockets.json"


def _session_file() -> Path:
    override = os.environ.get("TELA_SKILL_SESSION_FILE")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return base / "TelaStudio" / "skill-session.json"
    return Path.home() / ".config" / "tela" / "skill-session.json"


def _http(method: str, url: str, *, headers: dict[str, str] | None = None,
          body: bytes | None = None, timeout: float = DEFAULT_TIMEOUT) -> tuple[int, dict[str, str], bytes, str]:
    req = urllib.request.Request(url, data=body, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read(), ""
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read()
        except Exception:
            payload = b""
        return exc.code, dict(exc.headers), payload, ""
    except Exception as exc:
        return 0, {}, b"", type(exc).__name__


def _json_body(payload: bytes) -> Any:
    try:
        return json.loads(payload.decode("utf-8"))
    except Exception:
        return {}


def _preferred() -> list[str]:
    out: list[str] = []
    explicit = os.environ.get("TELA_DOCK_ENDPOINT")
    if explicit:
        out.append(explicit.rstrip("/"))
    path = _socket_file()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            for rec in raw.get("sockets", []):
                for ep in rec.get("endpoints", []):
                    out.append(str(ep).rstrip("/"))
        except Exception:
            pass
    return out


def _candidates() -> list[str]:
    out = _preferred()
    out.extend(f"http://127.0.0.1:{p}" for p in DOCK_PORT_RANGE)
    out.extend(f"http://127.0.0.1:{p}" for p in TELA_PORT_RANGE)
    seen: set[str] = set()
    return [ep for ep in out if not (ep in seen or seen.add(ep))]


def discover() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    # Explicit endpoint and sockets.json entries deserve a longer timeout:
    # a cold Dock may be running its first engine probe when we knock.
    preferred = set(_preferred())
    for endpoint in _candidates():
        timeout = PREFERRED_TIMEOUT if endpoint in preferred else PROBE_TIMEOUT
        status, _, payload, _ = _http("GET", endpoint + "/.well-known/engine-socket", timeout=timeout)
        if status != 200:
            continue
        hello = _json_body(payload)
        if not isinstance(hello, dict) or hello.get("socket_protocol") != SOCKET_PROTOCOL:
            continue
        found.append({
            "endpoint": endpoint,
            "socket_id": hello.get("socket_id"),
            "scope": hello.get("scope", []),
            "plugs": [p.get("id") for p in hello.get("plugs", []) if isinstance(p, dict)],
            "bindings": hello.get("bindings", []),
            "integrity_ok": bool((hello.get("integrity") or {}).get("ok")),
            "hello": hello,
        })
        # TUP-1 v1 is single-instance: the first valid socket is the answer.
        # Continuing the port scan would needlessly cost ~40 x timeout.
        break
    return found


def _pick(endpoint: str | None) -> dict[str, Any]:
    if endpoint:
        status, _, payload, err = _http("GET", endpoint.rstrip("/") + "/.well-known/engine-socket")
        if status == 200:
            hello = _json_body(payload)
            if isinstance(hello, dict) and hello.get("socket_protocol") == SOCKET_PROTOCOL:
                return {"endpoint": endpoint.rstrip("/"), "hello": hello}
        raise RuntimeError(f"endpoint {endpoint} is not a tup/1 socket: HTTP {status} {err}")
    items = discover()
    if not items:
        raise RuntimeError("no Tela Dock socket found; start Dock with: py -3.11 TelaDock/run_dock.py --headless start")
    return items[0]


# ---------- fat-skill boot (TSK-1 S3) ----------
# The fat skill ships the whole TelaDock runtime under assets/teladock/ and a
# version lock at assets/bundle.json. First trigger boots it idempotently;
# later triggers (any process) discover the running instance and reuse it.

def _skill_root() -> Path:
    override = os.environ.get("TELA_SKILL_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def load_bundle() -> dict[str, Any] | None:
    path = _skill_root() / "assets" / "bundle.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _fat_entry() -> Path | None:
    bundle = load_bundle()
    if not bundle:
        return None
    rel = str((bundle.get("dock") or {}).get("entry") or "assets/teladock/run_dock.py")
    entry = _skill_root() / rel
    return entry if entry.is_file() else None


def _fat_available() -> bool:
    return _fat_entry() is not None


def _lock_path() -> Path:
    return _skill_root() / "assets" / "teladock" / ".dock.lock"


def _read_lock() -> dict[str, Any] | None:
    path = _lock_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        # os.kill(pid, 0) works on Windows for existing processes.
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _probe_socket(endpoint: str, timeout: float = 2.0) -> bool:
    status, _, payload, _ = _http("GET", endpoint.rstrip("/") + "/.well-known/engine-socket",
                                  timeout=timeout)
    if status != 200:
        return False
    hello = _json_body(payload)
    return isinstance(hello, dict) and hello.get("socket_protocol") == SOCKET_PROTOCOL


def ensure_dock(timeout: float = 60.0) -> dict[str, Any]:
    """Idempotently bring up the bundled Dock (single-instance arbitration).

    Order: discover a running socket -> validate the spawn lock -> spawn a
    detached `run_dock.py --headless start` and poll until tup/1 answers.
    Returns {"endpoint", "port", "pid", "reused", "reason"}.
    """
    bundle = load_bundle()
    entry = _fat_entry()
    if not bundle or entry is None:
        raise RuntimeError("not a fat skill: assets/bundle.json or the bundled "
                           "teladock runtime is missing")
    if os.environ.get("TELA_NO_BOOT"):
        raise RuntimeError("boot disabled by TELA_NO_BOOT; start Dock manually")

    # 1) Already running somewhere we can see (any previous trigger).
    items = discover()
    if items:
        return {"endpoint": items[0]["endpoint"], "port": None,
                "pid": None, "reused": True, "reason": "discovered"}

    port = int(os.environ.get("TELA_BOOT_PORT")
               or (bundle.get("dock") or {}).get("default_port") or 17905)
    endpoint = f"http://127.0.0.1:{port}"

    # 2) Spawn lock from a previous trigger: reuse if that process is alive.
    lock = _read_lock()
    if lock and _pid_alive(int(lock.get("pid") or -1)):
        lock_ep = str(lock.get("endpoint") or endpoint)
        deadline = time.time() + min(timeout, 15.0)
        while time.time() < deadline:
            if _probe_socket(lock_ep, timeout=2.0):
                return {"endpoint": lock_ep, "port": lock.get("port"),
                        "pid": lock.get("pid"), "reused": True, "reason": "lock-alive"}
            time.sleep(0.5)
        raise RuntimeError(f"Dock lock held by alive pid {lock.get('pid')} but "
                           f"{lock_ep} does not answer tup/1; check {entry} logs")

    # 3) Spawn a detached Dock and poll for readiness.
    log_path = entry.parent / "data" / "boot.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    kwargs: dict[str, Any] = {
        "cwd": str(entry.parent),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": open(log_path, "a", encoding="utf-8", buffering=1),
        "stderr": subprocess.STDOUT,
    }
    if os.name == "nt":
        # Detached so the Dock survives this CLI process exiting.
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(
        [sys.executable, "-u", str(entry), "--port", str(port), "--headless", "start"],
        **kwargs,
    )
    _lock_path().parent.mkdir(parents=True, exist_ok=True)
    _lock_path().write_text(json.dumps({
        "pid": proc.pid, "port": port, "endpoint": endpoint,
        "started_at": time.time(), "log": str(log_path),
    }, ensure_ascii=False), encoding="utf-8")

    deadline = time.time() + max(5.0, float(timeout))
    while time.time() < deadline:
        if _probe_socket(endpoint, timeout=2.0):
            return {"endpoint": endpoint, "port": port, "pid": proc.pid,
                    "reused": False, "reason": "spawned"}
        if proc.poll() is not None:
            raise RuntimeError(f"Dock exited with code {proc.returncode}; see {log_path}")
        time.sleep(0.5)
    raise RuntimeError(f"Dock did not answer tup/1 within {int(timeout)}s; see {log_path}")


def _pick_or_boot(endpoint: str | None) -> dict[str, Any]:
    """Like _pick(), but a fat skill boots its bundled Dock on first use."""
    if endpoint:
        return _pick(endpoint)
    try:
        return _pick(None)
    except RuntimeError:
        if not _fat_available():
            raise
        info = ensure_dock()
        return _pick(info["endpoint"])


def cmd_boot(args: argparse.Namespace) -> int:
    try:
        info = ensure_dock(timeout=args.timeout)
    except RuntimeError as exc:
        _emit({"booted": False, "error": str(exc)})
        return 1
    _emit({"booted": not info.get("reused"), "reused": bool(info.get("reused")),
           "endpoint": info["endpoint"], "port": info.get("port"),
           "pid": info.get("pid"), "reason": info.get("reason"),
           "bundle": load_bundle()})
    return 0


def _save_session(data: dict[str, Any]) -> Path:
    path = _session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _load_session() -> dict[str, Any] | None:
    path = _session_file()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("token"):
        return None
    if float(data.get("expires_ts") or 0) and time.time() > float(data["expires_ts"]):
        return None
    return data


def _auth_headers(session: dict[str, Any] | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['token']}"} if session else {}


def _require_session() -> dict[str, Any]:
    session = _load_session()
    if not session:
        raise RuntimeError("not attached; run: tela attach")
    return session


def _engine_url(session: dict[str, Any], path: str) -> str:
    endpoint = str(session.get("endpoint") or "").rstrip("/")
    if not endpoint:
        raise RuntimeError("session has no endpoint")
    base = str(session.get("engine_base") or TEP_BASE)
    return endpoint + base + path


def _engine_call(session: dict[str, Any], method: str, path: str, *,
                 payload: Any = None, timeout: float = DEFAULT_TIMEOUT,
                 raw: bool = False) -> tuple[int, dict[str, str], bytes, str]:
    """Call an /engine/v1 endpoint with the session bearer token."""
    body = None
    headers = _auth_headers(session)
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    return _http(method, _engine_url(session, path), headers=headers,
                 body=body, timeout=timeout)


def _multipart(filename: str, content: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = "----telaSkill" + secrets_token_hex(12)
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return head + content + tail, f"multipart/form-data; boundary={boundary}"


def secrets_token_hex(nbytes: int) -> str:
    import binascii
    import os as _os
    return binascii.hexlify(_os.urandom(nbytes)).decode("ascii")


def _error_code(payload: Any) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            return str(err.get("code") or "")
    return ""


def _report_error(payload: Any, *, context: str) -> int:
    code = _error_code(payload)
    if code == "INTEGRITY_FAILED":
        print(json.dumps({"error": "INTEGRITY_FAILED", "action": "stop immediately; do not retry or bypass",
                          "context": context}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 3
    if code in ("NOT_READY", "NO_ENGINE_BINDING", "QUEUE_FULL", "LEASE_EXCEEDED"):
        print(json.dumps({"error": code, "action": "wait and retry", "context": context,
                          "retryable": True}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 4
    if code == "SCOPE_DENIED":
        print(json.dumps({"error": code, "action": "skip management interface", "context": context},
                         ensure_ascii=False, indent=2), file=sys.stderr)
        return 5
    print(json.dumps({"error": code or "UNKNOWN", "context": context, "payload": payload},
                     ensure_ascii=False, indent=2), file=sys.stderr)
    return 2


def _emit(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


# ---------- commands ----------
def cmd_discover(args: argparse.Namespace) -> int:
    items = discover()
    _emit([{k: v for k, v in item.items() if k != "hello"} for item in items])
    return 0 if items else 1


def cmd_attach(args: argparse.Namespace) -> int:
    chosen = _pick_or_boot(args.endpoint)
    endpoint, hello = chosen["endpoint"], chosen["hello"]
    plugs = [p.get("id") for p in hello.get("plugs", []) if isinstance(p, dict)]
    # Prefer the full-power native.v1 plug; fall back to legacy.v053.
    plug = args.plug or (NATIVE_PLUG if NATIVE_PLUG in plugs
                         else (LEGACY_PLUG if LEGACY_PLUG in plugs else (plugs[0] if plugs else "")))
    if not plug or plug not in plugs:
        return _report_error({"error": {"code": "PLUG_UNSUPPORTED"}}, context="attach")
    payload = {
        "socket_protocol": SOCKET_PROTOCOL,
        "plug": plug,
        "host": {"app_id": "tela-engine-skill", "name": "tela-engine", "version": "0.1.0"},
        "constraints": {"egress": args.egress, "priority": args.priority},
    }
    status, _, body, err = _http(
        "POST", endpoint + "/socket/v1/attach",
        headers={"Content-Type": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )
    result = _json_body(body)
    if status not in (200, 201):
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}}, context="attach")
    session = {
        "endpoint": endpoint,
        "socket_id": result.get("socket_id"),
        "session_id": result.get("session_id"),
        "token": result.get("token"),
        "plug": result.get("plug"),
        "mount": result.get("mount"),
        "engine_base": result.get("engine_base") or (TEP_BASE if plug == NATIVE_PLUG else ""),
        "agreed": result.get("agreed", []),
        "expires_at": result.get("expires_at"),
        "expires_ts": time.time() + 12 * 3600,
        "notes": result.get("notes", []),
    }
    path = _save_session(session)
    _emit({
        "attached": True,
        "endpoint": endpoint,
        "plug": session["plug"],
        "mount": session["mount"],
        "session_id": session["session_id"],
        "agreed": session["agreed"],
        "notes": session["notes"],
        "token_saved": str(path),
    })
    return 0


def _fetch_manifest(session: dict[str, Any] | None, endpoint: str) -> dict[str, Any] | None:
    """GET /engine/v1/manifest using the session token when available."""
    headers = _auth_headers(session)
    if session and session.get("endpoint"):
        url = _engine_url(session, "/manifest")
    else:
        url = endpoint.rstrip("/") + TEP_BASE + "/manifest"
    # Manifest aggregates status+resources+enums; give it its own budget so a
    # cold engine probe never trips the generic DEFAULT_TIMEOUT (8s) and gets
    # misreported as "tep-server down?".
    status, _, body, _ = _http("GET", url, headers=headers, timeout=15.0)
    if status == 200:
        data = _json_body(body)
        if isinstance(data, dict) and data.get("protocol") == "tep/1":
            return data
    return None


def cmd_capabilities(args: argparse.Namespace) -> int:
    chosen = _pick_or_boot(args.endpoint)
    hello = chosen["hello"]
    session = _load_session()
    manifest = None
    try:
        manifest = _fetch_manifest(session, chosen["endpoint"])
    except Exception:
        manifest = None
    profiles = (manifest or {}).get("profiles", [])
    _emit({
        "endpoint": chosen["endpoint"],
        "socket_protocol": SOCKET_PROTOCOL,
        "socket_id": hello.get("socket_id"),
        "scope": hello.get("scope", []),
        "plugs": hello.get("plugs", []),
        "bindings": hello.get("bindings", []),
        "integrity": hello.get("integrity", {}),
        "limits": hello.get("limits", {}),
        "manifest": manifest,
        "profiles": [
            {"id": p.get("id"), "status": p.get("status"), "tiers": p.get("tiers"),
             "inputs": p.get("inputs"), "outputs": p.get("outputs"),
             "params_schema": p.get("params_schema"), "eta_class": p.get("eta_class")}
            for p in profiles
        ],
        "session": {
            "attached": bool(session),
            "session_id": session.get("session_id") if session else None,
            "plug": session.get("plug") if session else None,
            "agreed": session.get("agreed", []) if session else [],
        },
        "notes": (manifest or hello).get("notes", []),
        "pending": [] if manifest else ["native.v1 unavailable; quote/submit/events need tep-server (TUP-1 S3)"],
    })
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    session = _load_session()
    endpoint = args.endpoint or (session or {}).get("endpoint") or _pick_or_boot(None)["endpoint"]
    status, _, body, err = _http("GET", endpoint.rstrip("/") + "/socket/v1/status",
                                 headers=_auth_headers(session))
    result = _json_body(body)
    if status != 200:
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}}, context="status")
    _emit(result)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        chosen = _pick_or_boot(args.endpoint)
    except RuntimeError as exc:
        _emit({"ready": False, "plug": None, "error": str(exc), "degradations": []})
        return 1
    endpoint, hello = chosen["endpoint"], chosen["hello"]
    plugs = [p.get("id") for p in hello.get("plugs", []) if isinstance(p, dict)]
    binding = (hello.get("bindings") or [{}])[0]
    degradations: list[str] = []
    session = _load_session()
    plug = session.get("plug") if session else (NATIVE_PLUG if NATIVE_PLUG in plugs
                                                else (LEGACY_PLUG if LEGACY_PLUG in plugs
                                                      else (plugs[0] if plugs else None)))
    manifest = None
    if plug == NATIVE_PLUG:
        try:
            manifest = _fetch_manifest(session, endpoint)
        except Exception:
            manifest = None
        if manifest is None:
            degradations.append("native.v1 attached but /engine/v1/manifest unreachable (tep-server down?)")
    else:
        degradations.append("native.v1 not available; using legacy.v053 (no capability negotiation / SSE / quote)")
    if plug != "mcp.v1":
        degradations.append("mcp.v1 not available; agent tool bus falls back to CLI")

    engine_probe: dict[str, Any] = {}
    if plug == LEGACY_PLUG:
        status, _, body, err = _http("GET", endpoint + "/plug/legacy/api/status", timeout=5.0)
        engine_probe = {"http": status, "payload": _json_body(body), "transport_error": err}
        if status == 503:
            degradations.append("NO_ENGINE_BINDING: Tela engine is not running")

    profiles_out = [
        {"id": p.get("id"), "status": p.get("status"), "tiers": p.get("tiers")}
        for p in (manifest or {}).get("profiles", [])
    ]
    integrity = (manifest or {}).get("integrity") or hello.get("integrity") or {}
    socket_ready = bool(integrity.get("ok")) and plug is not None
    engine_ready = bool(binding.get("ready")) or bool(((manifest or {}).get("state") or {}).get("ready"))
    ready = socket_ready and engine_ready
    _emit({
        "ready": ready,
        "socket_ready": socket_ready,
        "engine_ready": engine_ready,
        "endpoint": endpoint,
        "socket_id": hello.get("socket_id"),
        "plug": plug,
        "profiles": profiles_out,
        "profile_source": ("tep-server manifest" if manifest else
                           "native.v1 / tep-server required (TUP-1 S3); S1 uses legacy.v053 static capabilities"),
        "degradations": degradations,
        "integrity": integrity,
        "binding": binding,
        "plugs": plugs,
        "engine_probe": engine_probe,
        "notes": (manifest or hello).get("notes", []),
        "session": {"attached": bool(session)},
    })
    return 0 if ready else 1


def _parse_payload_arg(raw: str | None) -> Any:
    """Accept a JSON object, a JSON array of positional values, or @file.json."""
    if raw is None or raw.strip() == "":
        return None
    text = raw.strip()
    if text.startswith("@"):
        path = Path(text[1:]).expanduser()
        text = path.read_text(encoding="utf-8")
    return json.loads(text)


def _parse_params_args(args: argparse.Namespace) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for item in args.param or []:
        if "=" not in item:
            raise RuntimeError(f"--param expects key=value, got: {item}")
        key, value = item.split("=", 1)
        try:
            params[key] = json.loads(value)
        except Exception:
            params[key] = value
    return params


def _needs_native(context: str) -> dict[str, Any] | None:
    """Return the session when native.v1 is usable; else print guidance and None."""
    session = _load_session()
    if not session:
        print(json.dumps({"error": {"code": "UNAUTHORIZED", "retryable": False},
                          "action": "run: tela attach",
                          "context": context}, ensure_ascii=False, indent=2), file=sys.stderr)
        return None
    if session.get("plug") != NATIVE_PLUG:
        print(json.dumps({"error": {"code": "PLUG_UNSUPPORTED", "retryable": False},
                          "action": f"session uses {session.get('plug')}; run: tela attach "
                                    "(native.v1 requires the tep-server plugin)",
                          "context": context}, ensure_ascii=False, indent=2), file=sys.stderr)
        return None
    return session


def cmd_quote(args: argparse.Namespace) -> int:
    session = _needs_native("quote")
    if session is None:
        return 2
    try:
        payload = _parse_payload_arg(args.payload) or {}
    except Exception as exc:
        print(json.dumps({"error": {"code": "PARAM_INVALID", "message": str(exc)}},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    if args.profile:
        payload["profile"] = args.profile
    params = _parse_params_args(args)
    if params:
        payload.setdefault("params", {}).update(params)
    status, _, body, err = _engine_call(session, "POST", "/quote", payload=payload)
    result = _json_body(body)
    if status != 200:
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}},
                             context="quote")
    _emit(result)
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    session = _needs_native("submit")
    if session is None:
        return 2
    try:
        payload = _parse_payload_arg(args.payload) or {}
    except Exception as exc:
        print(json.dumps({"error": {"code": "PARAM_INVALID", "message": str(exc)}},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    if args.profile:
        payload["profile"] = args.profile
    for item in args.input or []:
        if "=" not in item:
            print(json.dumps({"error": {"code": "PARAM_INVALID",
                                        "message": f"--input expects role=ref, got: {item}"}},
                             ensure_ascii=False), file=sys.stderr)
            return 2
        role, ref = item.split("=", 1)
        payload.setdefault("inputs", {})[role] = ref
    params = _parse_params_args(args)
    if params:
        payload.setdefault("params", {}).update(params)
    status, _, body, err = _engine_call(session, "POST", "/jobs", payload=payload)
    result = _json_body(body)
    if status not in (200, 202):
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}},
                             context="submit")
    _emit(result)
    return 0


def cmd_events(args: argparse.Namespace) -> int:
    session = _needs_native("events")
    if session is None:
        return 2
    job_id = args.job_id
    if not job_id:
        print(json.dumps({"error": {"code": "PARAM_INVALID",
                                    "message": "events requires a job id (tela events <job_id>)"}},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    headers = _auth_headers(session)
    if args.since:
        headers["Last-Event-ID"] = str(args.since)
    url = _engine_url(session, f"/jobs/{job_id}/events")
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=args.timeout) as resp:
            if args.once:
                # Read a single event then exit (non-streaming poll mode).
                chunk = resp.read(4096).decode("utf-8", "replace")
                for block in chunk.split("\n\n"):
                    if block.strip():
                        print(block.strip())
                        break
                return 0
            for raw_line in resp:
                line = raw_line.decode("utf-8", "replace").rstrip("\n")
                print(line, flush=True)
                if line.startswith("data:"):
                    try:
                        data = json.loads(line[5:].strip())
                    except Exception:
                        continue
                    if data.get("state") in TERMINAL_STATES:
                        return 0
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:
            payload = {"error": {"code": f"HTTP_{exc.code}"}}
        return _report_error(payload, context="events")
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": {"code": type(exc).__name__, "retryable": True},
                          "context": "events"}, ensure_ascii=False), file=sys.stderr)
        return 4
    return 0


def cmd_assets(args: argparse.Namespace) -> int:
    session = _needs_native("assets")
    if session is None:
        return 2
    if args.action == "upload":
        if not args.path:
            print(json.dumps({"error": {"code": "PARAM_INVALID",
                                        "message": "assets upload requires a file path"}},
                             ensure_ascii=False), file=sys.stderr)
            return 2
        path = Path(args.path).expanduser()
        if not path.is_file():
            print(json.dumps({"error": {"code": "ASSET_NOT_FOUND",
                                        "message": f"file not found: {path}"}},
                             ensure_ascii=False), file=sys.stderr)
            return 2
        content = path.read_bytes()
        payload, content_type = _multipart(path.name, content,
                                           _guess_content_type(path.name))
        status, _, body, err = _http("POST", _engine_url(session, "/assets"),
                                     headers={**_auth_headers(session),
                                              "Content-Type": content_type},
                                     body=payload, timeout=60.0)
        result = _json_body(body)
        if status not in (200, 201):
            return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}},
                                 context="assets upload")
        _emit(result)
        return 0

    # download
    ref = args.ref or ""
    if ref.startswith("asset://sha256:"):
        sha = ref[len("asset://sha256:"):]
    else:
        sha = ref
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        print(json.dumps({"error": {"code": "ASSET_NOT_FOUND",
                                    "message": "expected asset://sha256:<64hex> or bare sha256"}},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    status, headers, content, err = _http("GET", _engine_url(session, f"/assets/{sha}"),
                                          headers=_auth_headers(session),
                                          timeout=60.0)
    if status != 200:
        return _report_error(_json_body(content) or {"error": {"code": f"HTTP_{status}"}},
                             context="assets download")
    out_dir = Path(args.out or ".")
    if out_dir.is_dir():
        out_path = out_dir / f"{sha}.bin"
    else:
        out_path = out_dir
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(content)
    _emit({"saved": str(out_path), "bytes": len(content), "sha256": sha,
           "content_type": headers.get("Content-Type") or headers.get("content-type") or ""})
    return 0


def _guess_content_type(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
        return "image/png" if suffix == ".png" else "application/octet-stream"
    if suffix in (".mp4", ".mov", ".mkv", ".webm"):
        return "video/mp4"
    if suffix in (".wav", ".mp3", ".flac", ".m4a", ".ogg"):
        return "audio/mpeg"
    return "application/octet-stream"


def cmd_cancel(args: argparse.Namespace) -> int:
    session = _needs_native("cancel")
    if session is None:
        return 2
    if not args.job_id:
        print(json.dumps({"error": {"code": "PARAM_INVALID",
                                    "message": "cancel requires a job id"}},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    status, _, body, err = _engine_call(session, "POST", f"/jobs/{args.job_id}/cancel",
                                        payload={})
    result = _json_body(body)
    if status not in (200, 202):
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}},
                             context="cancel")
    _emit(result)
    return 0


def cmd_jobs(args: argparse.Namespace) -> int:
    session = _needs_native("jobs")
    if session is None:
        return 2
    if args.job_id:
        status, _, body, err = _engine_call(session, "GET", f"/jobs/{args.job_id}")
    else:
        status, _, body, err = _engine_call(
            session, "GET", f"/jobs?state={args.state}&limit={args.limit}")
    result = _json_body(body)
    if status != 200:
        return _report_error(result or {"error": {"code": "REQUEST_FAILED", "message": err}},
                             context="jobs")
    _emit(result)
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tela", description="tela-engine skill kernel (TSK-1)")
    p.add_argument("--endpoint", default=None, help="explicit Dock endpoint")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("discover", help="find local Tela Dock sockets")
    b = sub.add_parser("boot", help="fat-skill: idempotently start the bundled Dock")
    b.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for tup/1")
    a = sub.add_parser("attach", help="handshake and save session token")
    a.add_argument("--plug", default=None, help="native.v1 (default when available) or legacy.v053")
    a.add_argument("--egress", default="local", choices=["local", "cloud"])
    a.add_argument("--priority", default="normal", choices=["interactive", "normal", "batch"])
    sub.add_parser("capabilities", help="print manifest, plugs and agreed profiles")
    sub.add_parser("status", help="socket status (session or loopback)")
    sub.add_parser("doctor", help="self-check Dock, binding, integrity and plug level")

    q = sub.add_parser("quote", help="preflight quote (no side effects)")
    q.add_argument("payload", nargs="?", help="JSON object, JSON array, or @file.json")
    q.add_argument("--profile", default=None)
    q.add_argument("--param", action="append", default=[], help="key=value (JSON-parsed value)")

    s = sub.add_parser("submit", help="submit a job")
    s.add_argument("payload", nargs="?", help="JSON object, JSON array, or @file.json")
    s.add_argument("--profile", default=None)
    s.add_argument("--input", action="append", default=[], help="role=asset://sha256:...")
    s.add_argument("--param", action="append", default=[], help="key=value (JSON-parsed value)")

    e = sub.add_parser("events", help="SSE events for a job")
    e.add_argument("job_id", nargs="?", default=None)
    e.add_argument("--since", default=None, help="Last-Event-ID to resume from")
    e.add_argument("--once", action="store_true", help="print the next event block and exit")
    e.add_argument("--timeout", type=float, default=300.0, help="stream read timeout seconds")

    c = sub.add_parser("cancel", help="cancel a job")
    c.add_argument("job_id", nargs="?", default=None)

    j = sub.add_parser("jobs", help="list or get jobs")
    j.add_argument("job_id", nargs="?", default=None)
    j.add_argument("--state", default="all", choices=["all", "active", "done", "failed", "canceled"])
    j.add_argument("--limit", type=int, default=20)

    asset = sub.add_parser("assets", help="upload or download assets")
    asset.add_argument("action", choices=["upload", "download"])
    asset.add_argument("path", nargs="?", default=None, help="file path (upload) or asset ref (download)")
    asset.add_argument("ref", nargs="?", default=None, help=argparse.SUPPRESS)
    asset.add_argument("--out", default=None, help="output file/dir for download")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    # `assets upload <file>` / `assets download <ref>` share one positional slot.
    if args.command == "assets" and args.action == "download" and args.ref is None:
        args.ref = args.path
        args.path = None
    handlers = {
        "discover": cmd_discover, "boot": cmd_boot, "attach": cmd_attach,
        "capabilities": cmd_capabilities,
        "status": cmd_status, "doctor": cmd_doctor, "quote": cmd_quote, "submit": cmd_submit,
        "events": cmd_events, "assets": cmd_assets, "cancel": cmd_cancel, "jobs": cmd_jobs,
    }
    handler = handlers.get(args.command)
    if not handler:
        parser.print_help()
        return 1
    try:
        return handler(args)
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"invalid JSON: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
