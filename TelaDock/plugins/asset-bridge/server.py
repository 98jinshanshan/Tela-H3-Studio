# -*- coding: utf-8 -*-
"""asset-bridge plugin: TDK-1 data-plane.

Virtual asset roots (never exposing real absolute paths):

  workspace   rw   local scratch/import area (TELA_ASSET_WORKSPACE or data/asset-workspace)
  outputs     ro   Tela outputs/  (produced artifacts)
  tep-assets  ro   TEP content-addressed store (asset://sha256:... files)

Features: directory listing, multipart import (with sha256 + assets.created
event), Range download, Pillow thumbnails, path-traversal refusal, and an
audit trail (memory ring + data/logs/asset-bridge-audit.jsonl).

All paths stay inside their virtual root: `..`, drive letters and symlink
escapes are rejected with PATH_FORBIDDEN.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import File, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from dock.config import DATA_DIR

PID = "asset-bridge"
PREFIX = "/__dock/api/asset-bridge"
DEFAULT_MAX_BYTES = 64 * 1024 * 1024
LIST_LIMIT_MAX = 500
THUMB_MAX = 256


class BridgeError(Exception):
    """Virtual-root violation or asset miss; rendered as a TEP-style error."""

    def __init__(self, status: int, code: str, message: str,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}

    def response(self) -> JSONResponse:
        return _err(self.status, self.code, self.message, details=self.details)


def _err(status: int, code: str, message: str,
         details: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {
        "code": code, "message": message, "retryable": False,
        "details": details or {}, "retry_after_sec": None,
    }})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _media_type(path: Path, content_type: str | None = None) -> str:
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype and ctype != "application/octet-stream":
        return ctype
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


class AssetBridgeState:
    def __init__(self, host: Any) -> None:
        self.host = host
        workspace = Path(
            os.environ.get("TELA_ASSET_WORKSPACE") or (DATA_DIR / "asset-workspace")
        ).expanduser().resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        tep_dir = Path(
            os.environ.get("TELA_TEP_ASSET_DIR") or (DATA_DIR / "tep-assets")
        ).expanduser().resolve()
        outputs = (Path(host.cfg.tela_root).resolve() / "outputs")
        self.roots: dict[str, dict[str, Any]] = {
            "workspace": {"path": workspace, "mode": "rw",
                          "description": "工作区：导入与暂存（可读写）"},
            "outputs": {"path": outputs, "mode": "ro",
                        "description": "Tela outputs：生成产物（只读）"},
            "tep-assets": {"path": tep_dir, "mode": "ro",
                           "description": "TEP 内容寻址资产 asset://sha256:…（只读）"},
        }
        self.max_bytes = int(host.adapter.get("max_asset_bytes", DEFAULT_MAX_BYTES))
        self.audit: deque[dict[str, Any]] = deque(maxlen=500)
        self.audit_file = DATA_DIR / "logs" / "asset-bridge-audit.jsonl"
        self.thumb_dir = DATA_DIR / "cache" / "asset-thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self.seen_sha: set[str] = set()

    # ---------- virtual root resolution ----------
    def _root(self, root: str) -> dict[str, Any]:
        rec = self.roots.get(str(root or ""))
        if not rec:
            raise BridgeError(404, "ROOT_NOT_FOUND", f"unknown asset root: {root}",
                              {"roots": sorted(self.roots)})
        return rec

    def resolve(self, root: str, rel: str, *, allow_root: bool = False) -> Path:
        rec = self._root(root)
        clean = str(rel or "").replace("\\", "/").strip("/")
        parts = [p for p in clean.split("/") if p not in ("", ".")]
        if not parts:
            if allow_root:
                return Path(rec["path"]).resolve()
            raise BridgeError(400, "PARAM_INVALID", "path is required")
        if any(p == ".." or ":" in p for p in parts):
            raise BridgeError(403, "PATH_FORBIDDEN",
                              "path traversal is not allowed", {"path": clean})
        base = Path(rec["path"]).resolve()
        target = base.joinpath(*parts)
        try:
            real = target.resolve()
        except Exception:
            raise BridgeError(403, "PATH_FORBIDDEN", "path cannot be resolved",
                              {"path": clean})
        try:
            if os.path.commonpath([str(base), str(real)]) != str(base):
                raise BridgeError(403, "PATH_FORBIDDEN",
                                  "path escapes the virtual root", {"path": clean})
        except ValueError:  # different drives on Windows
            raise BridgeError(403, "PATH_FORBIDDEN",
                              "path escapes the virtual root", {"path": clean})
        return real

    def mode_of(self, root: str) -> str:
        return str(self._root(root)["mode"])

    # ---------- audit ----------
    def audit_event(self, action: str, **fields: Any) -> None:
        rec = {"ts": _now_iso(), "action": action, **fields}
        self.audit.append(rec)
        try:
            self.audit_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.audit_file, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass

    # ---------- listing ----------
    def list_dir(self, root: str, rel: str, limit: int) -> dict[str, Any]:
        target = self.resolve(root, rel, allow_root=True)
        if not target.is_dir():
            raise BridgeError(404, "NOT_A_DIRECTORY", "path is not a directory",
                              {"path": str(rel or "")})
        entries: list[dict[str, Any]] = []
        try:
            with os.scandir(target) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        st = entry.stat(follow_symlinks=False)
                        entries.append({
                            "name": entry.name,
                            "type": "dir" if is_dir else "file",
                            "bytes": None if is_dir else int(st.st_size),
                            "mtime": datetime.fromtimestamp(
                                st.st_mtime, timezone.utc).isoformat(),
                        })
                    except OSError:
                        continue
        except PermissionError:
            raise BridgeError(403, "PATH_FORBIDDEN", "directory is not readable")
        entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"]))
        total = len(entries)
        return {"root": root, "path": str(rel or "").strip("/"),
                "mode": self.mode_of(root), "total": total,
                "entries": entries[:max(1, min(int(limit), LIST_LIMIT_MAX))]}

    # ---------- thumbnails ----------
    def thumbnail(self, root: str, rel: str) -> Path:
        target = self.resolve(root, rel)
        if not target.is_file():
            raise BridgeError(404, "FILE_NOT_FOUND", "file not found", {"path": rel})
        ctype = _media_type(target)
        if not ctype.startswith("image/"):
            raise BridgeError(415, "MEDIA_UNSUPPORTED", "not an image", {"media_type": ctype})
        try:
            from PIL import Image  # noqa: PLC0415 - optional dependency
        except Exception:
            raise BridgeError(501, "THUMB_UNSUPPORTED", "Pillow is not installed")
        st = target.stat()
        key = hashlib.sha1(
            f"{root}:{rel}:{st.st_mtime}:{st.st_size}".encode("utf-8")).hexdigest()
        out = self.thumb_dir / f"{key}.jpg"
        if out.is_file():
            return out
        with Image.open(target) as img:
            img = img.convert("RGB") if img.mode not in ("RGB", "L") else img
            img.thumbnail((THUMB_MAX, THUMB_MAX))
            img.save(out, "JPEG", quality=80)
        return out


def register(host: Any) -> None:  # noqa: ANN001
    if getattr(host, "_asset_bridge_registered", False):
        return
    state = AssetBridgeState(host)
    host._asset_bridge_state = state
    host._asset_bridge_registered = True

    def roots_view() -> dict[str, Any]:
        # TDK-1 §9: never expose real absolute paths to clients.
        return {"roots": [
            {"id": rid, "mode": rec["mode"], "description": rec["description"],
             "exists": Path(rec["path"]).is_dir()}
            for rid, rec in sorted(state.roots.items())
        ]}

    async def list_files(root: str = Query("workspace"), path: str = Query(""),
                         limit: int = Query(200)) -> Response:
        try:
            return JSONResponse(state.list_dir(root, path, limit))
        except BridgeError as exc:
            return exc.response()

    async def import_file(root: str = Query("workspace"), path: str = Query(""),
                          file: UploadFile = File(...)) -> Response:
        try:
            mode = state.mode_of(root)
        except BridgeError as exc:
            return exc.response()
        if mode != "rw":
            return _err(403, "ROOT_READ_ONLY", f"root {root} is read-only")
        name = Path(file.filename or "").name
        rel = str(path or "").strip("/") or name
        if not rel or not name and not path:
            return _err(400, "PARAM_INVALID", "path or filename is required")
        try:
            target = state.resolve(root, rel)
        except BridgeError as exc:
            return exc.response()
        content = await file.read()
        if len(content) > state.max_bytes:
            return _err(413, "MEDIA_TOO_LARGE", "file exceeds max_asset_bytes",
                        {"max_asset_bytes": state.max_bytes, "bytes": len(content)})
        sha = hashlib.sha256(content).hexdigest()
        existed = target.is_file() and _sha256_file(target) == sha
        if not existed:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(f".{target.name}.importing")
                tmp.write_bytes(content)
                os.replace(tmp, target)
            except OSError as exc:
                return _err(500, "WRITE_FAILED", f"cannot write file: {exc}")
        dedup = sha in state.seen_sha
        state.seen_sha.add(sha)
        ctype = _media_type(target, file.content_type)
        state.audit_event("import", root=root, path=rel, sha256=sha,
                          bytes=len(content), deduplicated=dedup)
        await host.events.publish("assets.created", {
            "source": "asset-bridge", "root": root, "path": rel,
            "sha256": sha, "bytes": len(content), "media_type": ctype,
        })
        return JSONResponse(status_code=200 if existed else 201, content={
            "root": root, "path": rel, "bytes": len(content), "sha256": sha,
            "media_type": ctype, "deduplicated": dedup,
            "url": f"{PREFIX}/files/{root}/{quote(rel)}",
        })

    async def download(root: str, file_path: str, request: Request) -> Response:
        try:
            target = state.resolve(root, file_path)
        except BridgeError as exc:
            return exc.response()
        if not target.is_file():
            return _err(404, "FILE_NOT_FOUND", "file not found", {"path": file_path})
        size = target.stat().st_size
        start, end, status = 0, max(0, size - 1), 200
        range_header = request.headers.get("range")
        if range_header:
            import re as _re
            m = _re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
            if not m:
                return Response(status_code=416,
                                headers={"Content-Range": f"bytes */{size}"})
            a, b = m.groups()
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            else:
                start = max(0, size - int(b or 0))
                end = size - 1
            if start > end or start >= size:
                return Response(status_code=416,
                                headers={"Content-Range": f"bytes */{size}"})
            end = min(end, size - 1)
            status = 206
        length = end - start + 1
        headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        state.audit_event("download", root=root, path=file_path,
                          bytes=length, status=status,
                          range=range_header or "")

        def iterator():
            with open(target, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(iterator(), status_code=status, headers=headers,
                                 media_type=_media_type(target))

    async def thumb(root: str, file_path: str) -> Response:
        try:
            out = state.thumbnail(root, file_path)
        except BridgeError as exc:
            return exc.response()
        state.audit_event("thumb", root=root, path=file_path)
        return FileResponse(out, media_type="image/jpeg")

    async def audit(limit: int = Query(50)) -> Response:
        items = list(state.audit)
        return JSONResponse({"items": items[-max(1, min(int(limit), 500)):][::-1],
                             "total": len(items)})

    routes = [
        ("/roots", roots_view, ["GET"]),
        ("/files", list_files, ["GET"]),
        ("/files", import_file, ["POST"]),
        ("/files/{root}/{file_path:path}", download, ["GET"]),
        ("/thumb/{root}/{file_path:path}", thumb, ["GET"]),
        ("/audit", audit, ["GET"]),
    ]
    for suffix, handler, methods in routes:
        host.add_api_route(PREFIX + suffix, handler, methods=methods, plugin_id=PID)
