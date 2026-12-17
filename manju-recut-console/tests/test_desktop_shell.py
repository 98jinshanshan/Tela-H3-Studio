# -*- coding: utf-8 -*-
"""桌面壳：CLI 参数、单实例、WebView2 探测（mock）、关闭有任务分支。

这些用例不依赖真实 Windows / WebView2 / pywebview：注册表与文件探测、原生 MessageBoxW、
进程存活判定都通过参数注入或替换 ``desktop.app._message_box`` 来跑分支；
唯一真正起网络的是 ``/api/shutdown`` 与队列探活两条，用的是本机回环端口。
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import _helper as H  # noqa: F401  （把仓库根塞进 sys.path）

import console_server
import launcher
from desktop import app as desktop_app
from desktop import lifecycle, single_instance, webview2, window_state
from recut import config


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _FakeMutex:
    """按注入的 state 模拟 CreateMutexW：True=新建、False=已存在、None=建不了。"""

    def __init__(self, state) -> None:
        self.state = state
        self.released = False

    def acquire(self):
        return self.state

    def release(self) -> None:
        self.released = True


class CliCase(unittest.TestCase):
    """默认窗口模式；--browser / --no-window 只作调试入口，且互斥。"""

    def test_default_is_window_mode(self) -> None:
        args = launcher.parse_args([])
        self.assertFalse(args.browser)
        self.assertFalse(args.no_window)
        self.assertEqual(launcher.mode_of(args), launcher.MODE_WINDOW)
        cfg = config.load()
        self.assertEqual(args.host, cfg["host"])
        self.assertEqual(args.port, cfg["port"])

    def test_browser_flag(self) -> None:
        args = launcher.parse_args(["--browser"])
        self.assertEqual(launcher.mode_of(args), launcher.MODE_BROWSER)

    def test_open_browser_is_alias(self) -> None:
        args = launcher.parse_args(["--open-browser"])
        self.assertTrue(args.browser)
        self.assertEqual(launcher.mode_of(args), launcher.MODE_BROWSER)

    def test_no_window_flag(self) -> None:
        args = launcher.parse_args(["--no-window"])
        self.assertEqual(launcher.mode_of(args), launcher.MODE_HEADLESS)

    def test_browser_and_no_window_are_exclusive(self) -> None:
        with self.assertRaises(SystemExit):
            launcher.parse_args(["--browser", "--no-window"])

    def test_host_port_override(self) -> None:
        args = launcher.parse_args(["--host", "127.0.0.1", "--port", "18081"])
        self.assertEqual(args.port, 18081)
        self.assertEqual(args.host, "127.0.0.1")


class SingleInstanceCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="recut-lock-"))
        self.lock = self.tmp / "app.lock"

    def test_mutex_only_allows_one(self) -> None:
        first = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: _FakeMutex(True))
        self.assertTrue(first.acquire())
        second = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: _FakeMutex(False))
        self.assertFalse(second.acquire())
        first.release()

    def test_mutex_existing_does_not_touch_lock_file(self) -> None:
        instance = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: _FakeMutex(False))
        self.assertFalse(instance.acquire())
        self.assertFalse(self.lock.exists())

    def test_lock_file_fallback_when_mutex_unavailable(self) -> None:
        # Global\ 建不了 → 退回 Local\；两个都建不了就只靠 app.lock。
        instance = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: _FakeMutex(None))
        self.assertTrue(instance.acquire())
        self.assertTrue(self.lock.is_file())
        other = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: _FakeMutex(None))
        self.assertFalse(other.acquire())
        instance.release()
        self.assertFalse(self.lock.exists())

    def test_stale_lock_is_taken_over(self) -> None:
        self.lock.write_text(json.dumps({"pid": 999999}), encoding="utf-8")
        instance = single_instance.SingleInstance(
            self.lock,
            mutex_factory=lambda name: None,
            alive=lambda pid: False,
        )
        self.assertTrue(instance.acquire())
        self.assertEqual(instance.read_owner()["pid"], os.getpid())
        instance.release()

    def test_owner_metadata_roundtrip(self) -> None:
        instance = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: None)
        self.assertTrue(instance.acquire())
        instance.update_owner(pid=os.getpid(), port=17999, url="http://127.0.0.1:17999/", title="t")
        owner = single_instance.SingleInstance(self.lock, mutex_factory=lambda name: None).read_owner()
        self.assertEqual(owner["port"], 17999)
        self.assertEqual(owner["url"], "http://127.0.0.1:17999/")
        instance.release()

    def test_pid_alive_self(self) -> None:
        self.assertTrue(single_instance.pid_alive(os.getpid()))
        self.assertFalse(single_instance.pid_alive(0))
        self.assertFalse(single_instance.pid_alive(None))


class WindowStateCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="recut-window-"))
        self.path = self.tmp / "window_state.json"

    def test_defaults(self) -> None:
        state = window_state.load(self.path)
        self.assertEqual((state["width"], state["height"]), (1440, 900))
        self.assertIsNone(state["x"])

    def test_min_size_clamped(self) -> None:
        state = window_state.normalize({"width": 800, "height": 400, "x": 10, "y": -20})
        self.assertEqual((state["width"], state["height"]), (1180, 720))
        self.assertEqual((state["x"], state["y"]), (10, -20))

    def test_roundtrip_remembers_position_and_size(self) -> None:
        window_state.save(self.path, {"width": 1600, "height": 1000, "x": 120, "y": 80})
        state = window_state.load(self.path)
        self.assertEqual((state["width"], state["height"]), (1600, 1000))
        self.assertEqual((state["x"], state["y"]), (120, 80))

    def test_garbage_falls_back(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(window_state.load(self.path)["width"], 1440)
        state = window_state.normalize({"width": "wide", "height": None})
        self.assertEqual((state["width"], state["height"]), (1440, 900))


class WebView2ProbeCase(unittest.TestCase):
    def test_registry_hit(self) -> None:
        result = webview2.probe(version_reader=lambda: "120.0.2210.144", exe_finder=lambda: None, platform_name="nt")
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "registry")
        self.assertEqual(result["version"], "120.0.2210.144")

    def test_exe_only(self) -> None:
        exe = r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application\120.0.1\msedgewebview2.exe"
        result = webview2.probe(version_reader=lambda: None, exe_finder=lambda: exe, platform_name="nt")
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "exe")
        self.assertIn("msedgewebview2.exe", result["detail"])

    def test_missing_runtime(self) -> None:
        result = webview2.probe(version_reader=lambda: None, exe_finder=lambda: None, platform_name="nt")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["source"])
        self.assertIn("msedgewebview2.exe", result["detail"])

    def test_non_windows_skips_check(self) -> None:
        result = webview2.probe(version_reader=lambda: None, exe_finder=lambda: None, platform_name="posix")
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "platform")


class FallbackDialogCase(unittest.TestCase):
    """MessageBoxW 三选项：是=下载 / 否=浏览器 / 取消=退出。"""

    def _ask(self, code: int) -> str:
        with mock.patch.object(desktop_app, "_message_box", return_value=code):
            return desktop_app.ask_fallback("未检测到运行时", platform_name="nt")

    def test_download(self) -> None:
        self.assertEqual(self._ask(desktop_app.IDYES), "download")

    def test_browser(self) -> None:
        self.assertEqual(self._ask(desktop_app.IDNO), "browser")

    def test_exit(self) -> None:
        self.assertEqual(self._ask(desktop_app.IDCANCEL), "exit")

    def test_close_confirm_ok(self) -> None:
        tasks = {"reachable": True, "has_tasks": True, "active": {"id": "t1", "title": "第一集"}, "pending_count": 2}
        with mock.patch.object(desktop_app, "_message_box", return_value=desktop_app.IDOK):
            self.assertTrue(desktop_app._confirm_close(tasks, platform_name="nt"))
        with mock.patch.object(desktop_app, "_message_box", return_value=desktop_app.IDCANCEL):
            self.assertFalse(desktop_app._confirm_close(tasks, platform_name="nt"))

    def test_non_windows_dialogs_degrade(self) -> None:
        # 非 Windows 无 MessageBoxW：回退三选一给浏览器模式，关闭确认按「确认退出」处理。
        self.assertEqual(desktop_app.ask_fallback("x", platform_name="posix"), "browser")
        self.assertTrue(desktop_app._confirm_close({"has_tasks": True}, platform_name="posix"))

    def test_focus_existing_is_safe_off_windows(self) -> None:
        self.assertFalse(desktop_app.focus_existing({"title": "x"}))


class _QueueHandler(BaseHTTPRequestHandler):
    payload: dict = {}

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps(type(self).payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:  # 静音
        pass


def _queue_server(payload: dict) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    handler = type("QueueHandler", (_QueueHandler,), {"payload": payload})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


class TaskProbeCase(unittest.TestCase):
    def test_active_task_detected(self) -> None:
        server, thread, base = _queue_server(
            {"reachable": True, "active": {"id": "r1", "title": "镜头生成"}, "pending_count": 2}
        )
        try:
            tasks = lifecycle.probe_tasks(base)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
        self.assertTrue(tasks["has_tasks"])
        self.assertEqual(tasks["pending_count"], 2)

    def test_idle_queue(self) -> None:
        server, thread, base = _queue_server({"reachable": True, "active": None, "pending": []})
        try:
            tasks = lifecycle.probe_tasks(base)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
        self.assertFalse(tasks["has_tasks"])

    def test_unreachable_counts_as_no_tasks(self) -> None:
        tasks = lifecycle.probe_tasks(f"http://127.0.0.1:{_free_port()}", timeout_s=0.5)
        self.assertFalse(tasks["reachable"])
        self.assertFalse(tasks["has_tasks"])


class ShutdownRouteCase(unittest.TestCase):
    def test_console_contract_unchanged(self) -> None:
        # /api/shutdown 是桌面壳运行期补丁，不写进 console_server 的路由契约。
        self.assertNotIn(lifecycle.SHUTDOWN_PATH, console_server.POST_ROUTES)
        self.assertNotIn(lifecycle.SHUTDOWN_PATH, console_server.GET_ROUTES)

    def test_shutdown_stops_server(self) -> None:
        port = _free_port()
        server = console_server.serve("127.0.0.1", port)
        lifecycle.install_shutdown_route(server)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = lifecycle.request_shutdown("127.0.0.1", port)
            self.assertTrue(result["ok"], result)
            self.assertTrue(result["body"]["shutdown"])
            thread.join(lifecycle.SHUTDOWN_TIMEOUT_S)
            self.assertFalse(thread.is_alive())
        finally:
            server.server_close()

    def test_plain_server_still_refuses_unknown_post(self) -> None:
        port = _free_port()
        server = console_server.serve("127.0.0.1", port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = lifecycle.request_shutdown("127.0.0.1", port)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


class CloseFlowCase(unittest.TestCase):
    """关窗三态：无任务直退 / 有任务取消 / 有任务确认 / 停不住就 kill。"""

    def _calls(self) -> dict:
        return {"confirm": 0, "shutdown": 0, "wait": [], "kill": 0}

    def test_no_tasks_closes_directly(self) -> None:
        calls = self._calls()

        def confirm() -> bool:
            calls["confirm"] += 1
            return True

        result = lifecycle.close_app(
            has_tasks=False,
            confirm=confirm,
            request_shutdown=lambda: calls.__setitem__("shutdown", calls["shutdown"] + 1),
            wait_stopped=lambda timeout: calls["wait"].append(timeout) or True,
            force_kill=lambda: calls.__setitem__("kill", calls["kill"] + 1),
        )
        self.assertTrue(result["closed"])
        self.assertFalse(result["forced"])
        self.assertEqual(calls["confirm"], 0)  # 无任务不问
        self.assertEqual(calls["shutdown"], 1)
        self.assertEqual(calls["wait"], [lifecycle.SHUTDOWN_TIMEOUT_S])

    def test_tasks_cancelled_keeps_window(self) -> None:
        calls = self._calls()
        result = lifecycle.close_app(
            has_tasks=True,
            confirm=lambda: False,
            request_shutdown=lambda: calls.__setitem__("shutdown", calls["shutdown"] + 1),
            wait_stopped=lambda timeout: True,
            force_kill=lambda: calls.__setitem__("kill", calls["kill"] + 1),
        )
        self.assertFalse(result["closed"])
        self.assertEqual(result["reason"], "cancelled_by_user")
        self.assertEqual(calls["shutdown"], 0)

    def test_tasks_confirmed_shuts_down(self) -> None:
        calls = self._calls()

        def confirm() -> bool:
            calls["confirm"] += 1
            return True

        result = lifecycle.close_app(
            has_tasks=True,
            confirm=confirm,
            request_shutdown=lambda: calls.__setitem__("shutdown", calls["shutdown"] + 1),
            wait_stopped=lambda timeout: True,
            force_kill=lambda: calls.__setitem__("kill", calls["kill"] + 1),
        )
        self.assertTrue(result["closed"])
        self.assertFalse(result["forced"])
        self.assertEqual(calls["confirm"], 1)
        self.assertEqual(calls["shutdown"], 1)

    def test_timeout_forces_kill(self) -> None:
        calls = self._calls()
        result = lifecycle.close_app(
            has_tasks=True,
            confirm=lambda: True,
            request_shutdown=lambda: calls.__setitem__("shutdown", calls["shutdown"] + 1),
            wait_stopped=lambda timeout: False,
            force_kill=lambda: calls.__setitem__("kill", calls["kill"] + 1),
        )
        self.assertTrue(result["closed"])
        self.assertTrue(result["forced"])
        self.assertEqual(result["reason"], "forced")
        self.assertEqual(calls["kill"], 1)

    def test_shutdown_request_failure_still_finishes(self) -> None:
        def boom():
            raise OSError("connection refused")

        result = lifecycle.close_app(
            has_tasks=False,
            confirm=lambda: True,
            request_shutdown=boom,
            wait_stopped=lambda timeout: True,
            force_kill=lambda: None,
        )
        self.assertTrue(result["closed"])
        self.assertFalse(result["forced"])
        self.assertFalse(result["shutdown"]["ok"])


class ProjectPickerCase(unittest.TestCase):
    """pywebview 目录选择框：mock 窗口，不依赖真实 GUI。"""

    class _Window:
        def __init__(self, result=None, raises: bool = False) -> None:
            self.result = result
            self.raises = raises
            self.calls: list = []

        def create_file_dialog(self, dialog):
            self.calls.append(dialog)
            if self.raises:
                raise RuntimeError("dialog failed")
            return self.result

    class _Webview:
        def __init__(self, window=None, dialog=20) -> None:
            self.windows = [] if window is None else [window]
            self.FOLDER_DIALOG = dialog

    def test_returns_selected_path(self) -> None:
        window = self._Window([r"G:\二创视频\DEMO_EP01"])
        picker = desktop_app.ProjectPicker(self._Webview(window))
        self.assertEqual(picker.select_project_folder(), r"G:\二创视频\DEMO_EP01")
        self.assertEqual(window.calls, [20])

    def test_cancel_returns_none(self) -> None:
        picker = desktop_app.ProjectPicker(self._Webview(self._Window(None)))
        self.assertIsNone(picker.select_project_folder())

    def test_no_window_returns_none(self) -> None:
        picker = desktop_app.ProjectPicker(self._Webview(None))
        self.assertIsNone(picker.select_project_folder())

    def test_missing_dialog_constant_returns_none(self) -> None:
        picker = desktop_app.ProjectPicker(self._Webview(self._Window(["x"]), dialog=None))
        self.assertIsNone(picker.select_project_folder())

    def test_dialog_exception_returns_none(self) -> None:
        picker = desktop_app.ProjectPicker(self._Webview(self._Window(raises=True)))
        self.assertIsNone(picker.select_project_folder())

    def test_string_result_is_normalized(self) -> None:
        picker = desktop_app.ProjectPicker(self._Webview(self._Window(r"D:\proj")))
        self.assertEqual(picker.select_project_folder(), r"D:\proj")


if __name__ == "__main__":
    unittest.main()
