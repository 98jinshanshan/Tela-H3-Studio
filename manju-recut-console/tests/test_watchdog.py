# -*- coding: utf-8 -*-
"""告警执行器契约：健康 / 降级 / 不可用三态判定、退出码、webhook 推送。

关键点：判定必须只依赖 /api/health 的真实响应，所以用例里既起真的控制台，
也起一个假的 Tela 队列接口来把 mode 从 degrade 翻成 live。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import _helper as H

import console_server


def _load_watchdog() -> Any:
    spec = importlib.util.spec_from_file_location("watchdog_under_test", H.ROOT / "tools/watchdog.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


WD = _load_watchdog()


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _serve(handler: Any, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class _StubTela(BaseHTTPRequestHandler):
    """只应答队列接口的假 Tela：让 health 的 mode 变成 live。"""

    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"paused": False, "active": None, "pending": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


class _StubHook(BaseHTTPRequestHandler):
    """捕获 webhook 载荷。"""

    protocol_version = "HTTP/1.1"
    received: List[Dict[str, Any]] = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        type(self).received.append(json.loads(raw.decode("utf-8")))
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


class _BrokenHealth(BaseHTTPRequestHandler):
    """只返回半个健康契约的服务：模拟字段被改坏后的回归。"""

    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"ok": True, "service": "manju-recut-console"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


class WatchdogCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._env = {k: os.environ.get(k) for k in ("RECUT_DATA_ROOT", "RECUT_TELA_BASE", "RECUT_TELA_DISCOVER")}
        os.environ["RECUT_DATA_ROOT"] = str(H.ROOT / "data")
        os.environ["RECUT_TELA_DISCOVER"] = "0"

        cls.port = _free_port()
        cls.server = _serve(console_server.ConsoleHandler, cls.port)
        cls.url = f"http://127.0.0.1:{cls.port}"

        cls.tela_port = _free_port()
        cls.tela = _serve(_StubTela, cls.tela_port)

        cls.hook_port = _free_port()
        cls.hook = _serve(_StubHook, cls.hook_port)

    @classmethod
    def tearDownClass(cls) -> None:
        for server in (cls.server, cls.tela, cls.hook):
            server.shutdown()
            server.server_close()
        for key, value in cls._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _run(self, argv: List[str]) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return WD.main(argv)

    def test_healthy_console_exit_zero(self) -> None:
        os.environ["RECUT_TELA_BASE"] = f"http://127.0.0.1:{self.tela_port}"
        self.assertEqual(self._run(["--url", self.url]), WD.EXIT_OK)
        self.assertEqual(WD.probe(self.url)["level"], "ok")

    def test_tela_degrade_is_warning_not_critical(self) -> None:
        os.environ["RECUT_TELA_BASE"] = "http://127.0.0.1:9"  # 必然拒连
        result = WD.probe(self.url)
        self.assertEqual(result["level"], "warning")
        self.assertEqual(self._run(["--url", self.url]), WD.EXIT_WARN)

    def test_unreachable_console_is_critical(self) -> None:
        port = _free_port()
        result = WD.probe(f"http://127.0.0.1:{port}", timeout=0.5)
        self.assertEqual(result["level"], "critical")
        self.assertEqual(self._run(["--url", f"http://127.0.0.1:{port}", "--timeout", "0.5"]), WD.EXIT_CRITICAL)

    def test_health_contract_missing_field_is_critical(self) -> None:
        port = _free_port()
        broken = _serve(_BrokenHealth, port)
        self.addCleanup(broken.server_close)
        self.addCleanup(broken.shutdown)
        result = WD.probe(f"http://127.0.0.1:{port}", timeout=1.0)
        self.assertEqual(result["level"], "critical")
        self.assertTrue(any("缺字段" in r for r in result["reasons"]))

    def test_webhook_receives_critical_payload(self) -> None:
        _StubHook.received.clear()
        port = _free_port()
        hook = f"http://127.0.0.1:{self.hook_port}/alert"
        code = self._run(["--url", f"http://127.0.0.1:{port}", "--timeout", "0.5", "--webhook", hook])
        self.assertEqual(code, WD.EXIT_CRITICAL)
        self.assertEqual(len(_StubHook.received), 1)
        payload = _StubHook.received[0]
        self.assertEqual(payload["level"], "critical")
        self.assertTrue(payload["reasons"])

    def test_webhook_not_sent_when_healthy(self) -> None:
        _StubHook.received.clear()
        os.environ["RECUT_TELA_BASE"] = f"http://127.0.0.1:{self.tela_port}"
        hook = f"http://127.0.0.1:{self.hook_port}/alert"
        self.assertEqual(self._run(["--url", self.url, "--webhook", hook]), WD.EXIT_OK)
        self.assertEqual(_StubHook.received, [])


if __name__ == "__main__":
    unittest.main()
