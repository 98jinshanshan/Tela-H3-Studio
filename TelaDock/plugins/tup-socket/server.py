# -*- coding: utf-8 -*-
"""tup-socket plugin: TUP-1 S1/S2.

Implements the plug-independent socket face (hello, attach, status, detach,
public assets), local discovery via sockets.json, and the legacy.v053 plug
(whitelisted reverse proxy onto Tela's /api/*).

Not implemented yet (later stages): native.v1 (needs tep-server), mcp.v1,
cloud scope / Locator, signed DiscoveryRecord.

All state lives in the Dock process; no Tela protected file is touched.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from fastapi import File, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse

from dock.config import DATA_DIR, read_json, write_json

PID = "tup-socket"
SOCKET_PROTOCOL = "tup/1"
SOCKET_VERSION = "0.1.0"
LEGACY_PLUG = "legacy.v053"
LEGACY_MOUNT = "/plug/legacy"
NATIVE_PLUG = "native.v1"
NATIVE_MOUNT = "/plug/native/v1"
DEFAULT_MAX_ASSET_BYTES = 64 * 1024 * 1024
SESSION_TTL_SEC = 12 * 3600
BINDING_REFRESH_SEC = 3.0
HEX64 = re.compile(r"^[0-9a-f]{64}$")

# TUP-1 section 4.3 whitelist. Anything outside this list gets SCOPE_DENIED.
LEGACY_WHITELIST: list[tuple[str, re.Pattern[str]]] = [
    ("GET", re.compile(r"^/api/status$")),
    ("GET", re.compile(r"^/api/hw$")),
    ("POST", re.compile(r"^/api/upload$")),
    ("POST", re.compile(r"^/api/generate/(image|video|swap|upscale)$")),
    ("GET", re.compile(r"^/api/queue$")),
    ("GET", re.compile(r"^/api/task$")),
    ("POST", re.compile(r"^/api/task/cancel$")),
    ("GET", re.compile(r"^/api/history$")),
    ("GET", re.compile(r"^/api/history/[^/]+$")),
    ("DELETE", re.compile(r"^/api/queue/[^/]+$")),
    ("POST", re.compile(r"^/api/queue/pause$")),
    ("GET", re.compile(r"^/api/logs/stream$")),
    ("POST", re.compile(r"^/api/extract-last-frame$")),
    ("POST", re.compile(r"^/api/storyboard/concat$")),
    ("POST", re.compile(r"^/api/video/detect-cuts$")),
]

# Static capability summary returned by attach for the legacy plug (no wants
# negotiation; the plug exposes a fixed set of submission shapes).
LEGACY_CAPABILITIES = [
    {"profile": "std.image.standard@1", "state": "accepted", "tier": "balanced", "via": "/api/generate/image"},
    {"profile": "std.video.fl2va@1", "state": "accepted", "tier": "balanced", "via": "/api/generate/video"},
    {"profile": "std.swap.ref2va@1", "state": "accepted", "tier": "balanced", "via": "/api/generate/swap"},
    {"profile": "std.upscale@1", "state": "accepted", "tier": "balanced", "via": "/api/generate/upscale"},
]

SOCKET_NOTES = [
    "native.v1 is served by the tep-server plugin when enabled (TUP-1 S3)",
    "mcp.v1 pending TUP-1 S4",
    "cloud scope / Locator pending TUP-1 S5",
    "integrity.signature is a canonical digest; key-pair signing is not enforced in S1/S2",
]


def _tep_state(host: Any) -> Any:
    """Return the tep-server plugin state when that plugin is enabled."""
    try:
        if not host.is_plugin_enabled("tep-server"):
            return None
    except Exception:
        return None
    return getattr(host, "_tep_server_state", None)


def prof_ids(tep: Any) -> list[str]:
    """Profile ids advertised by the tep-server state (fall back to the spec list)."""
    ids = getattr(tep, "profile_ids", None)
    if callable(ids):
        try:
            return list(ids())
        except Exception:
            pass
    return ["std.image.standard@1", "std.video.fl2va@1", "std.swap.ref2va@1", "std.upscale@1"]


def _socket_file_path() -> Path:
    override = os.environ.get("TELA_SOCKET_FILE")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return base / "TelaStudio" / "sockets.json"
    return Path.home() / ".config" / "tela" / "sockets.json"


def _canonical_digest(value: dict[str, Any]) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _socket_error(status: int, code: str, message: str, *, retryable: bool = False,
                  details: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {
        "code": code, "message": message, "retryable": bool(retryable),
        "details": details or {},
    }})


def _legacy_socket_error(status: int, code: str, message: str, *, retryable: bool = False,
                         details: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "retryable": bool(retryable), "details": details or {}}},
        headers={"X-Engine-Code": code},
    )


def _legacy_scope_denied(message: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": message}, headers={"X-Engine-Code": "SCOPE_DENIED"})


def _is_loopback(request: Request) -> bool:
    client = request.client
    return bool(client and client.host in ("127.0.0.1", "::1", "localhost"))


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def _media_type(upload: UploadFile) -> str:
    ctype = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if ctype.startswith("image/"):
        return "image"
    if ctype.startswith("video/"):
        return "video"
    if ctype.startswith("audio/"):
        return "audio"
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"):
        return "image"
    if suffix in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        return "video"
    if suffix in (".wav", ".mp3", ".flac", ".m4a", ".ogg"):
        return "audio"
    return ""


def _content_type(meta: dict[str, Any]) -> str:
    return meta.get("content_type") or "application/octet-stream"


class SocketState:
    def __init__(self, host: Any) -> None:
        self.host = host
        self.socket_id = "sock_" + secrets.token_hex(4)
        self.started_at = time.time()
        self.sessions: dict[str, dict[str, Any]] = {}
        self.assets: dict[str, dict[str, Any]] = {}
        asset_override = os.environ.get("TELA_SOCKET_ASSET_DIR")
        self.asset_dir = Path(asset_override).expanduser().resolve() if asset_override else DATA_DIR / "socket-assets"
        self.asset_dir.mkdir(parents=True, exist_ok=True)
        self.socket_file = _socket_file_path()
        self.max_asset_bytes = int(self.host.adapter.get("max_asset_bytes", DEFAULT_MAX_ASSET_BYTES))
        self._binding_checked_at = 0.0
        self._load_assets()

        cfg = self.host.cfg
        bind_host = "127.0.0.1" if cfg.host in ("", "0.0.0.0", "::") else cfg.host
        self.endpoint = f"http://{bind_host}:{cfg.port}"
        self.plugs = [
            {"id": LEGACY_PLUG, "mount": LEGACY_MOUNT, "status": "compat", "protocol": "tela-http/v0.5.3"},
        ]

    def plug_list(self) -> list[dict[str, Any]]:
        """Plugs actually available right now (native.v1 needs tep-server)."""
        plugs = list(self.plugs)
        if _tep_state(self.host) is not None:
            plugs.insert(0, {"id": NATIVE_PLUG, "mount": NATIVE_MOUNT,
                             "status": "stable", "protocol": "tep/1"})
        return plugs

    # ---------- assets ----------
    def _load_assets(self) -> None:
        for meta_file in self.asset_dir.glob("*.json"):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                sha = meta.get("sha256")
                if sha and (self.asset_dir / sha).is_file():
                    self.assets[sha] = meta
            except Exception:
                continue

    def put_asset(self, data: bytes, upload: UploadFile, session_id: str | None) -> tuple[dict[str, Any], bool]:
        sha = hashlib.sha256(data).hexdigest()
        existed = sha in self.assets
        if not existed:
            (self.asset_dir / sha).write_bytes(data)
            meta = {
                "sha256": sha,
                "bytes": len(data),
                "media_type": _media_type(upload),
                "content_type": (upload.content_type or "").split(";", 1)[0].strip() or "application/octet-stream",
                "filename": upload.filename or "",
                "session_id": session_id,
                "created_at": time.time(),
            }
            (self.asset_dir / f"{sha}.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            self.assets[sha] = meta
        return self.assets[sha], existed

    # ---------- binding ----------
    def binding(self) -> dict[str, Any]:
        eng = self.host.engine
        port = eng.tela_port
        if port and eng.state in ("ready", "busy"):
            state = "ready"
        elif eng.state == "warming":
            state = "degraded"
        else:
            state = "unavailable"
        return {
            "binding_id": "tela-main",
            "engine_id": "tela",
            "instance_id": f"tela-{port or 'offline'}",
            "engine_version": eng.version or "0.5.3",
            "engine_protocol": "tela-http/v0.5.3",
            "state": state,
            "ready": state == "ready",
            "tela_port": port,
        }

    async def refresh_binding(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if force or now - self._binding_checked_at > BINDING_REFRESH_SEC:
            self._binding_checked_at = now
            if not self.host.engine.tela_port:
                try:
                    await self.host.engine.probe()
                except Exception:
                    pass
        return self.binding()

    # ---------- discovery ----------
    def write_port_file(self) -> None:
        path = self.socket_file
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = read_json(path, {"sockets": []}) if path.is_file() else {"sockets": []}
            sockets = [s for s in raw.get("sockets", []) if s.get("socket_id") != self.socket_id]
            sockets.append({
                "socket_id": self.socket_id,
                "scope": ["local"],
                "endpoints": [self.endpoint],
                "pid": os.getpid(),
                "started_at": self.started_at,
            })
            write_json(path, {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "sockets": sockets,
            })
        except Exception:
            # Discovery file is best-effort; never fail Dock startup.
            pass

    def remove_port_file(self) -> None:
        path = self.socket_file
        try:
            if not path.is_file():
                return
            raw = read_json(path, {"sockets": []})
            raw["sockets"] = [s for s in raw.get("sockets", []) if s.get("socket_id") != self.socket_id]
            if raw["sockets"]:
                write_json(path, raw)
            else:
                path.unlink(missing_ok=True)
        except Exception:
            pass

    # ---------- sessions ----------
    def new_session(self, *, plug: str, host_info: dict[str, Any], egress: str,
                    priority: str) -> dict[str, Any]:
        sid = "ses_" + secrets.token_hex(8)
        token = secrets.token_urlsafe(32)
        expires_ts = time.time() + SESSION_TTL_SEC
        sess = {
            "session_id": sid,
            "token": token,
            "socket_id": self.socket_id,
            "plug": plug,
            "host": host_info,
            "egress": egress,
            "priority": priority,
            "expires_ts": expires_ts,
            "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SEC)).isoformat(),
            "created_at": time.time(),
            "assets": set(),
        }
        self.sessions[token] = sess
        return sess

    def active_sessions(self) -> int:
        return sum(1 for s in self.sessions.values() if time.time() <= s["expires_ts"])


def register(host: Any) -> None:  # noqa: ANN001
    # Idempotent: plugin-manager reload_all() may call register() again.
    if getattr(host, "_tup_socket_registered", False):
        return
    state = SocketState(host)
    host._tup_socket_state = state
    host._tup_socket_registered = True

    # ---------- helpers ----------
    def session_or_error(request: Request, require_token: bool = False) -> tuple[dict[str, Any] | None, JSONResponse | None]:
        token = _bearer(request)
        if token:
            sess = state.sessions.get(token)
            if not sess:
                return None, _socket_error(401, "UNAUTHORIZED", "invalid session token")
            if time.time() > sess["expires_ts"]:
                state.sessions.pop(token, None)
                return None, _socket_error(401, "SESSION_EXPIRED", "session expired; attach again")
            return sess, None
        if require_token:
            return None, _socket_error(401, "UNAUTHORIZED", "session token required")
        if _is_loopback(request):
            return None, None
        return None, _socket_error(401, "UNAUTHORIZED", "session token required")

    # ---------- 3.1 hello ----------
    async def hello(request: Request) -> JSONResponse:
        del request
        binding = await state.refresh_binding()
        cfg = host.cfg
        body: dict[str, Any] = {
            "socket_protocol": SOCKET_PROTOCOL,
            "socket_id": state.socket_id,
            "socket_version": SOCKET_VERSION,
            "scope": ["local"],
            "endpoint": state.endpoint,
            "bindings": [binding],
            "plugs": state.plug_list(),
            "auth": {
                "local": "loopback-or-session-token",
                "cloud": None,
                "attach_endpoint": "/socket/v1/attach",
            },
            "discovery": {
                "port_range": [cfg.port, cfg.port + 9],
                "locator": None,
                "record_ttl_sec": 45,
            },
            "limits": {"max_asset_bytes": state.max_asset_bytes},
            "notes": SOCKET_NOTES,
            "server_time": datetime.now(timezone.utc).isoformat(),
        }
        body["integrity"] = {"ok": True, "signature": _canonical_digest(body)}
        return JSONResponse(body)

    # ---------- 3.2 attach ----------
    async def attach(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception:
            return _socket_error(400, "PARAM_INVALID", "invalid JSON body")
        if not isinstance(payload, dict):
            return _socket_error(400, "PARAM_INVALID", "body must be a JSON object")

        proto = payload.get("socket_protocol", SOCKET_PROTOCOL)
        if proto != SOCKET_PROTOCOL:
            return _socket_error(426, "PLUG_VERSION_UNSUPPORTED", "unsupported socket protocol version",
                                 details={"expected": SOCKET_PROTOCOL, "hello": "/.well-known/engine-socket"})

        plug = str(payload.get("plug") or LEGACY_PLUG)
        supported = [p["id"] for p in state.plug_list()]
        if plug not in supported:
            return _socket_error(415, "PLUG_UNSUPPORTED", "unsupported plug",
                                 details={"supported_plugs": supported, "hello": "/.well-known/engine-socket"})

        constraints = payload.get("constraints") or {}
        if not isinstance(constraints, dict):
            return _socket_error(400, "PARAM_INVALID", "constraints must be an object")
        egress = str(constraints.get("egress") or "local")
        scope = ["local"]
        if egress == "cloud" and "cloud" not in scope:
            return _socket_error(422, "EGRESS_NOT_SATISFIED", "socket scope does not include cloud",
                                 details={"scope": scope, "requested_egress": egress})

        priority = str(constraints.get("priority") or "normal")
        notes: list[str] = []
        if priority not in ("interactive", "normal", "batch"):
            notes.append(f"unknown priority {priority!r}, downgraded to normal")
            priority = "normal"

        if plug == NATIVE_PLUG:
            tep = _tep_state(host)
            if tep is None:  # pragma: no cover - plug_list already gates this
                return _socket_error(415, "PLUG_UNSUPPORTED", "tep-server plugin is not enabled",
                                     details={"supported_plugs": supported})
            # TEP-1 handshake: mint the /engine/v1 bearer token directly (the
            # skill replays it on /engine/v1/jobs, quote, events, assets).
            # require_ready=False keeps the documented S3 behaviour: attach
            # succeeds while the engine is down; submit then reports NOT_READY.
            # Engine binding is NOT required here (manifest/sessions stay
            # readable while the engine is down).
            if priority != "normal":
                notes.append("native.v1 downgrades priority to normal in S3 (no lease scheduler yet)")
                priority = "normal"
            wants = payload.get("wants")
            want_dicts = [w for w in wants if isinstance(w, dict)] if isinstance(wants, list) else []
            try:
                hs = await tep.handshake(
                    host_info=payload.get("host") or {},
                    egress=egress,
                    priority=priority,
                    wants=want_dicts if want_dicts else None,
                    require_ready=False,
                )
            except Exception as exc:  # noqa: BLE001
                # Plugins load without a package context, so SessionError from
                # tep-server cannot be imported here; duck-type its response.
                to_resp = getattr(exc, "to_response", None)
                if callable(to_resp):
                    return to_resp()
                return _socket_error(503, "NOT_READY", "tep-server session handshake failed",
                                     retryable=True, details={"reason": type(exc).__name__})
            sess = hs["session"]
            expires_at = (datetime.now(timezone.utc)
                          + timedelta(seconds=max(0, sess["expires_ts"] - time.time()))).isoformat()
            # Mirror the session into the socket registry so /socket/v1/status
            # and /socket/v1/detach accept the same bearer token.
            state.sessions[sess["token"]] = {
                "session_id": sess["session_id"],
                "token": sess["token"],
                "socket_id": state.socket_id,
                "plug": plug,
                "host": payload.get("host") or {},
                "egress": egress,
                "priority": priority,
                "expires_ts": sess["expires_ts"],
                "expires_at": expires_at,
                "created_at": sess["created_at"],
                "assets": set(),
            }
            return JSONResponse(status_code=201, content={
                "session_id": sess["session_id"],
                "token": sess["token"],
                "socket_protocol": SOCKET_PROTOCOL,
                "plug": plug,
                "mount": NATIVE_MOUNT,
                "engine_base": "/engine/v1",
                "socket_id": state.socket_id,
                "expires_at": expires_at,
                "agreed": hs["agreed"],
                "rejected": hs["rejected"],
                "notes": notes,
                "lease": hs["lease"],
            })

        # legacy.v053 needs a live engine binding to proxy against.
        binding = await state.refresh_binding(force=True)
        if not binding["ready"]:
            return _socket_error(503, "NO_ENGINE_BINDING", "Tela engine binding is not ready yet",
                                 retryable=True, details={"binding": binding})
        if priority != "normal":
            notes.append("legacy.v053 has no priority semantics; downgraded to normal")
            priority = "normal"

        sess = state.new_session(
            plug=plug,
            host_info=payload.get("host") or {},
            egress=egress,
            priority=priority,
        )
        return JSONResponse(status_code=201, content={
            "session_id": sess["session_id"],
            "token": sess["token"],
            "socket_protocol": SOCKET_PROTOCOL,
            "plug": plug,
            "mount": LEGACY_MOUNT,
            "socket_id": state.socket_id,
            "expires_at": sess["expires_at"],
            "agreed": LEGACY_CAPABILITIES,
            "rejected": [],
            "notes": notes,
            "lease": {"priority": priority, "concurrency": 1, "max_queued": 20},
        })

    # ---------- 3.4 status ----------
    async def status(request: Request) -> JSONResponse:
        _, err = session_or_error(request)
        if err:
            return err
        binding = await state.refresh_binding()
        eng = host.engine
        return JSONResponse({
            "socket_id": state.socket_id,
            "socket_protocol": SOCKET_PROTOCOL,
            "scope": ["local"],
            "endpoint": state.endpoint,
            "binding": binding,
            "active_sessions": state.active_sessions(),
            "queue_summary": {
                "engine_state": eng.state,
                "tela_port": eng.tela_port,
                "version": eng.version,
                "reason": eng.reason,
            },
            "plugs": [p["id"] for p in state.plug_list()],
            "server_time": datetime.now(timezone.utc).isoformat(),
        })

    # ---------- 3.4 detach ----------
    async def detach(request: Request) -> JSONResponse:
        sess, err = session_or_error(request, require_token=True)
        if err:
            return err
        assert sess is not None
        state.sessions.pop(sess["token"], None)
        return JSONResponse({"detached": True, "session_id": sess["session_id"]})

    # ---------- 3.3 public asset upload ----------
    async def upload_asset(request: Request, file: UploadFile = File(...)) -> JSONResponse:
        sess, err = session_or_error(request)
        if err:
            return err
        suffix = Path(file.filename or "").suffix.lower()
        if suffix == ".aac":
            return _socket_error(415, "MEDIA_UNSUPPORTED", "raw .aac is not supported by Tela")
        data = await file.read()
        if len(data) > state.max_asset_bytes:
            return _socket_error(413, "MEDIA_TOO_LARGE", "file exceeds max_asset_bytes",
                                 details={"max_asset_bytes": state.max_asset_bytes, "bytes": len(data)})
        session_id = sess["session_id"] if sess else None
        meta, existed = state.put_asset(data, file, session_id)
        if sess:
            sess["assets"].add(meta["sha256"])
        return JSONResponse(status_code=200 if existed else 201, content={
            "asset": f"asset://sha256:{meta['sha256']}",
            "sha256": meta["sha256"],
            "bytes": meta["bytes"],
            "media_type": meta["media_type"],
            "metadata": {"filename": meta["filename"]},
            "deduplicated": existed,
        })

    # ---------- 3.3 public asset download (Range / 206) ----------
    async def get_asset(request: Request, ref: str) -> Response:
        ref = unquote(ref)
        if ref.startswith("asset://sha256:"):
            sha = ref[len("asset://sha256:"):]
        elif ref.startswith("artifact://"):
            return _socket_error(501, "FEATURE_UNSUPPORTED", "artifact:// needs tep-server (TDK D1)")
        elif HEX64.fullmatch(ref):
            sha = ref
        else:
            return _socket_error(404, "ASSET_NOT_FOUND", "unrecognized asset reference")
        meta = state.assets.get(sha)
        if not meta:
            return _socket_error(404, "ASSET_NOT_FOUND", "asset not found")
        sess, err = session_or_error(request)
        if err:
            return err
        if sess and meta.get("session_id") and meta["session_id"] != sess["session_id"]:
            return _socket_error(404, "ASSET_NOT_FOUND", "asset belongs to another session")
        path = state.asset_dir / sha
        if not path.is_file():
            return _socket_error(404, "ASSET_NOT_FOUND", "asset file missing")

        size = path.stat().st_size
        start, end, status = 0, max(0, size - 1), 200
        range_header = request.headers.get("range")
        if range_header:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not m:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            a, b = m.groups()
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            else:
                start = max(0, size - int(b or 0))
                end = size - 1
            if start > end or start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            end = min(end, size - 1)
            status = 206

        length = end - start + 1
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"

        def iterator():
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(iterator(), status_code=status, headers=headers,
                                 media_type=_content_type(meta))

    # ---------- 4.3 legacy.v053 ----------
    async def legacy_info(request: Request) -> JSONResponse:
        del request
        return JSONResponse({
            "plug": LEGACY_PLUG,
            "protocol": "tela-http/v0.5.3",
            "mount": LEGACY_MOUNT,
            "usage": "point old clients at http://127.0.0.1:<dock-port>/plug/legacy",
            "hello": "/.well-known/engine-socket",
            "whitelist": [f"{m} {p.pattern}" for m, p in LEGACY_WHITELIST],
        })

    async def legacy_proxy(request: Request, path: str) -> Response:
        api_path = "/" + path.lstrip("/")

        # Deny first: a forbidden path must never become SCOPE_DENIED-free just
        # because the backend engine happens to be down (TUP-1 section 4.3/8).
        token = _bearer(request)
        if token and token not in state.sessions:
            return JSONResponse(status_code=401, content={"detail": "invalid session token"},
                                headers={"X-Engine-Code": "UNAUTHORIZED"})
        if not token and not _is_loopback(request):
            return JSONResponse(status_code=401, content={"detail": "session token required"},
                                headers={"X-Engine-Code": "UNAUTHORIZED"})

        allowed = any(m == request.method and pat.fullmatch(api_path) for m, pat in LEGACY_WHITELIST)
        if not allowed:
            return _legacy_scope_denied(f"path not allowed by legacy.v053: {api_path}")

        binding = await state.refresh_binding()
        if not binding["ready"]:
            return _legacy_socket_error(503, "NO_ENGINE_BINDING", "Tela engine binding unavailable",
                                        retryable=True, details={"binding": binding})

        port = host.engine.tela_port
        url = f"http://127.0.0.1:{port}{api_path}"
        headers = host._clean_request_headers(request)
        body = await request.body() if request.method in ("POST", "PUT", "PATCH", "DELETE") else None
        upstream = host.client.build_request(
            request.method, url, params=request.query_params, headers=headers, content=body,
        )
        try:
            resp = await host.client.send(upstream, stream=True)
        except Exception as exc:
            return _legacy_socket_error(503, "NO_ENGINE_BINDING", "engine request failed",
                                        retryable=True, details={"reason": type(exc).__name__})

        async def body_iter():
            try:
                async for chunk in resp.aiter_bytes():
                    yield chunk
            finally:
                await resp.aclose()

        out_headers = host._clean_response_headers(resp.headers)
        if resp.status_code >= 400:
            out_headers["X-Engine-Code"] = "LEGACY_UPSTREAM_ERROR"
        media = resp.headers.get("content-type", "").split(";", 1)[0] or None
        return StreamingResponse(body_iter(), status_code=resp.status_code,
                                 headers=out_headers, media_type=media)

    # ---------- plug detection fallback ----------
    async def mcp_probe(request: Request) -> JSONResponse:
        del request
        return _socket_error(415, "PLUG_UNSUPPORTED", "mcp.v1 is not implemented yet (TUP-1 S4)",
                             details={"supported_plugs": [p["id"] for p in state.plug_list()],
                                      "hello": "/.well-known/engine-socket"})

    # ---------- lifecycle ----------
    async def on_startup() -> None:
        state.write_port_file()

    async def on_shutdown() -> None:
        state.remove_port_file()

    # ---------- route registration ----------
    host.add_api_route("/.well-known/engine-socket", hello, methods=["GET"], plugin_id=PID)
    host.add_api_route("/socket/v1/attach", attach, methods=["POST"], plugin_id=PID)
    host.add_api_route("/socket/v1/status", status, methods=["GET"], plugin_id=PID)
    host.add_api_route("/socket/v1/detach", detach, methods=["POST"], plugin_id=PID)
    host.add_api_route("/socket/v1/assets", upload_asset, methods=["POST"], plugin_id=PID)
    host.add_api_route("/socket/v1/assets/{ref:path}", get_asset, methods=["GET"], plugin_id=PID)
    host.add_api_route("/plug/legacy", legacy_info, methods=["GET"], plugin_id=PID)
    host.add_api_route("/plug/legacy/{path:path}", legacy_proxy,
                       methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"], plugin_id=PID)
    host.add_api_route("/mcp", mcp_probe, methods=["GET", "POST"], plugin_id=PID)

    # Starlette 1.0 removed FastAPI.add_event_handler; the core host registers
    # its own lifecycle handlers on router.on_startup / on_shutdown, so follow it.
    host.app.router.on_startup.append(on_startup)
    host.app.router.on_shutdown.append(on_shutdown)
