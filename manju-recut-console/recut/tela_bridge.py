# -*- coding: utf-8 -*-
"""Tela Studio 队列桥（只做"停/查"，不派发）。

边界：本控制台不直连 tela 引擎、不申请显存、不写 Tela 配置；只复用 Tela Studio 已暴露的
HTTP 契约（studio/app.py 的 /api/queue、/api/queue/pause、/api/task/cancel）做三件事：

* ``GET  /api/queue``         读队列快照（active / pending / paused）
* ``POST /api/queue/pause``   ``{"paused": bool}`` 暂停/恢复派发
* ``POST /api/task/cancel``   取消在跑任务

Tela 未启动时返回 ``degrade="DEGRADE_PASS"`` 而不是抛错：控制台的其余只读页面
（时间轴、曲库、入点建议）必须能在没有 Tela 的机器上单独跑通。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

DEFAULT_BASE = "http://127.0.0.1:17860"
TIMEOUT_S = 1.5
DEGRADE = "DEGRADE_PASS"


def base_url() -> str:
    return (os.environ.get("RECUT_TELA_BASE") or DEFAULT_BASE).rstrip("/")


def _request(path: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    url = f"{base_url()}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            body = resp.read().decode("utf-8", "replace")
            return {"ok": True, "status": resp.status, "body": json.loads(body) if body else {}}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "status": None, "error": str(exc)}


def _degraded(result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "reachable": False,
        "degrade": DEGRADE,
        "base_url": base_url(),
        "error": result.get("error") or f"HTTP {result.get('status')}",
    }


def queue_snapshot() -> Dict[str, Any]:
    result = _request("/api/queue")
    if not result["ok"]:
        return _degraded(result)
    snap = result["body"]
    active = snap.get("active") or {}
    pending = snap.get("pending") or []
    return {
        "reachable": True,
        "degrade": None,
        "base_url": base_url(),
        "paused": bool(snap.get("paused")),
        "active": {
            "id": active.get("id"),
            "title": active.get("title"),
            "kind": active.get("kind"),
        }
        if active
        else None,
        "pending_count": len(pending),
        "pending": [
            {"id": item.get("id"), "title": item.get("title"), "kind": item.get("kind")}
            for item in pending[:20]
        ],
    }


def set_paused(paused: bool) -> Dict[str, Any]:
    result = _request("/api/queue/pause", method="POST", payload={"paused": bool(paused)})
    if not result["ok"]:
        return _degraded(result)
    body = result["body"]
    return {"reachable": True, "degrade": None, "paused": bool(body.get("paused")), "queue": body.get("queue")}


def cancel_active() -> Dict[str, Any]:
    result = _request("/api/task/cancel", method="POST", payload={})
    if not result["ok"]:
        return _degraded(result)
    return {"reachable": True, "degrade": None, "cancelled": True, "queue": result["body"]}


def health() -> Dict[str, Any]:
    """控制台自身的 Tela 依赖自检：只读、带降级标记。"""
    snap = queue_snapshot()
    return {
        "tela": snap,
        "mode": "degrade" if snap.get("degrade") else "live",
    }
