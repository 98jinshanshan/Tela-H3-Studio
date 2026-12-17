# -*- coding: utf-8 -*-
"""关闭流程：任务探测 → 原生确认 → ``POST /api/shutdown`` → 等 ≤10 秒 → 仍未停就 kill。

两处边界：

* **不改 ``console_server`` 的 API 契约**。``/api/shutdown`` 是桌面壳在运行期给
  ``ConsoleHandler`` 打的补丁（:func:`install_shutdown_route`），只覆盖本进程实际使用的
  handler 类；``console_server.POST_ROUTES`` 仍是 14 GET + 7 POST，S8-02 的集合 Diff 不受影响。
* **「有任务」以 Tela 队列为准**，不是「Tela 进程活着」：``active`` 有值或 ``pending_count > 0``
  才算有任务；队列不可达（``DEGRADE_PASS``）时按「查不到任务」处理，直接退，不拿用户挡在
  一个永远说不清的确认框前。
"""

from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import console_server

SHUTDOWN_PATH = "/api/shutdown"
SHUTDOWN_TIMEOUT_S = 10.0
QUEUE_TIMEOUT_S = 1.5


def probe_tasks(base_url: str, timeout_s: float = QUEUE_TIMEOUT_S) -> Dict[str, Any]:
    """读一次 ``/api/tela/queue``，判定「有没有在跑/排队的任务」。"""
    url = f"{base_url.rstrip('/')}/api/tela/queue"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"reachable": False, "has_tasks": False, "active": None, "pending_count": 0, "error": str(exc)}

    active = payload.get("active")
    pending = payload.get("pending_count")
    if pending is None:
        pending = len(payload.get("pending") or [])
    try:
        pending_count = int(pending)
    except (TypeError, ValueError):
        pending_count = 0
    return {
        "reachable": bool(payload.get("reachable")),
        "has_tasks": bool(active) or pending_count > 0,
        "active": active,
        "pending_count": pending_count,
    }


def request_shutdown(host: str, port: int, timeout_s: float = 2.0) -> Dict[str, Any]:
    """``POST /api/shutdown``；服务已经先挂了也当成「已停」，不抛。"""
    conn = http.client.HTTPConnection(host, int(port), timeout=timeout_s)
    try:
        conn.request("POST", SHUTDOWN_PATH, body=b"{}", headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        return {"ok": resp.status == HTTPStatus.OK, "status": resp.status, "body": payload}
    except (OSError, http.client.HTTPException) as exc:
        return {"ok": False, "status": None, "error": str(exc)}
    finally:
        conn.close()


def install_shutdown_route(server: Any) -> None:
    """给本进程的 HTTP server 换一个带 ``/api/shutdown`` 的 handler 子类。"""

    class DesktopConsoleHandler(console_server.ConsoleHandler):  # type: ignore[misc, valid-type]
        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path.rstrip("/") == SHUTDOWN_PATH:
                # 必须把请求体读干净：HTTP/1.1 长连接里残留的 body 会被当成下一个请求行（400）。
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                console_server._json(
                    self,
                    HTTPStatus.OK,
                    {"ok": True, "shutdown": True, "service": "manju-recut-console"},
                )
                # 先回包再停：shutdown() 会阻塞到 serve_forever 退出，不能在请求线程里直接等。
                threading.Thread(target=self.server.shutdown, name="console-shutdown", daemon=True).start()
                return
            return super().do_POST()

    server.RequestHandlerClass = DesktopConsoleHandler


def wait_until(predicate: Callable[[], bool], timeout_s: float, interval_s: float = 0.1) -> bool:
    """轮询到条件成立或超时；返回最终是否成立。"""
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval_s)


def close_app(
    *,
    has_tasks: bool,
    confirm: Callable[[], bool],
    request_shutdown: Callable[[], Any],
    wait_stopped: Callable[[float], bool],
    force_kill: Callable[[], Any],
    timeout_s: float = SHUTDOWN_TIMEOUT_S,
) -> Dict[str, Any]:
    """关窗三态：无任务直接退 / 有任务先确认 / 停不下来就 kill。

    ``confirm()`` 返回 False 表示用户取消关闭；此时不碰服务，让窗口继续开着。
    ``wait_stopped(timeout_s)`` 返回服务是否在期限内停住；超时则 ``force_kill()``。
    """
    if has_tasks and not confirm():
        return {"closed": False, "reason": "cancelled_by_user", "stopped": False, "forced": False}

    try:
        requested = request_shutdown()
    except Exception as exc:  # 服务端可能已经先挂掉：仍要往下走完退出流程
        requested = {"ok": False, "error": str(exc)}

    stopped = bool(wait_stopped(timeout_s))
    forced = False
    if not stopped:
        force_kill()
        forced = True
    return {
        "closed": True,
        "reason": "stopped" if stopped else "forced",
        "stopped": stopped,
        "forced": forced,
        "shutdown": requested,
    }
