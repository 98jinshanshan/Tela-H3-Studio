# -*- coding: utf-8 -*-
"""pywebview 原生窗口 + WebView2 缺失回退 + 二次启动前置已有窗口。

窗口规格：默认 1440×900，最小 1180×720，位置/大小记在 ``logs/window_state.json``。
关闭：无任务直接退；有任务先弹原生确认；确认后 ``POST /api/shutdown``，等 ≤10 秒，
仍未停就 ``os._exit``（比留一个半死的服务进程诚实）。

WebView2 缺失时**不白屏、不自动装**：先查注册表与 ``msedgewebview2.exe``，
再用原生 ``MessageBoxW`` 给三个选项——「是」打开下载页、「否」用系统浏览器打开控制台、
「取消」退出。
"""

from __future__ import annotations

import logging
import os
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from . import lifecycle, webview2, window_state
from recut import config

WINDOW_TITLE = "漫剧重剪控制台"

MB_OKCANCEL = 0x00000001
MB_YESNOCANCEL = 0x00000003
MB_ICONWARNING = 0x00000030
MB_SETFOREGROUND = 0x00010000
IDOK = 1
IDYES = 6
IDNO = 7
IDCANCEL = 2
SW_RESTORE = 9


def _message_box(text: str, title: str, flags: int) -> int:
    """原生 MessageBoxW（仅 Windows）；测试里直接替换这个函数即可覆盖三个分支。"""
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    return int(user32.MessageBoxW(None, text, title, flags))


def ask_fallback(reason: str, title: str = WINDOW_TITLE, platform_name: Optional[str] = None) -> str:
    """WebView2 缺失 / 建窗失败时的三选一（下载 / 浏览器模式 / 退出）。"""
    platform = os.name if platform_name is None else platform_name
    if platform != "nt":
        # 非 Windows 没有 MessageBoxW：不留白窗、也不崩，直接转浏览器模式并留日志。
        logging.getLogger("desktop").warning("原生窗口不可用（%s），转浏览器模式：%s", platform, reason)
        return "browser"
    text = (
        "原生窗口不可用。\n\n"
        f"原因：{reason}\n\n"
        "「是」打开 WebView2 下载页（装完重新启动本程序）；\n"
        "「否」改用系统浏览器打开控制台；\n"
        "「取消」退出。\n\n"
        "本程序不会自动下载或安装任何组件。"
    )
    code = _message_box(text, title, MB_YESNOCANCEL | MB_ICONWARNING | MB_SETFOREGROUND)
    if code == IDYES:
        return "download"
    if code == IDNO:
        return "browser"
    return "exit"


def _confirm_close(tasks: Dict[str, Any], platform_name: Optional[str] = None) -> bool:
    """有任务时的退出确认；返回 True = 退出，False = 留在窗口。"""
    if (os.name if platform_name is None else platform_name) != "nt":
        logging.getLogger("desktop").warning("非 Windows 无原生确认框，有任务也按确认退出处理")
        return True
    active = (tasks.get("active") or {}).get("title") or (tasks.get("active") or {}).get("id")
    detail = "Tela 队列不可达，无法确认是否有任务在跑" if not tasks.get("reachable") else (
        f"正在跑：{active}" if active else f"排队中：{tasks.get('pending_count', 0)} 个任务"
    )
    text = (
        f"{detail}。\n\n"
        "退出会先请求控制台停止服务（POST /api/shutdown）；\n"
        "Tela 里的生成任务不会被强制终止。\n\n"
        "确定退出？"
    )
    return _message_box(text, WINDOW_TITLE, MB_OKCANCEL | MB_ICONWARNING | MB_SETFOREGROUND) == IDOK


def focus_existing(owner: Dict[str, Any]) -> bool:
    """把已有实例的窗口前置（Windows：FindWindowW + ShowWindow + SetForegroundWindow）。"""
    title = str((owner or {}).get("title") or WINDOW_TITLE)
    if os.name != "nt":
        return False
    try:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # HWND 是 64 位句柄：不声明 restype 会被默认 c_int 截断成非法句柄。
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.FindWindowW.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
        user32.ShowWindow.argtypes = (ctypes.c_void_p, ctypes.c_int)
        user32.SetForegroundWindow.argtypes = (ctypes.c_void_p,)
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _hard_exit(log: logging.Logger) -> None:
    """≤10 秒还没停住：直接结束进程（窗口随之销毁，不留半死服务）。"""
    log.error("HTTP 服务 %.0f 秒内未退出，强制结束进程", lifecycle.SHUTDOWN_TIMEOUT_S)
    logging.shutdown()
    os._exit(1)


def _serve_until_closed(http_thread: threading.Thread) -> None:
    try:
        while http_thread.is_alive():
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass


class ProjectPicker:
    """pywebview ``js_api``：只暴露一个原生目录选择框，返回路径字符串。

    安全边界：这里**只选目录**，不校验、不读取、不打开；真正的打开动作仍走
    ``POST /api/projects/open``（后端做绝对路径/存在/十轨校验）。
    """

    def __init__(self, webview_module: Any) -> None:
        self._webview = webview_module

    def select_project_folder(self) -> Optional[str]:
        windows = getattr(self._webview, "windows", None) or []
        dialog = getattr(self._webview, "FOLDER_DIALOG", None)
        if not windows or dialog is None:
            logging.getLogger("desktop").warning("目录选择框不可用：pywebview 未提供窗口或 FOLDER_DIALOG")
            return None
        try:
            result = windows[0].create_file_dialog(dialog)
        except Exception:  # 原生对话框异常不应炸窗口
            logging.getLogger("desktop").exception("目录选择框调用失败")
            return None
        if not result:
            return None  # 用户取消
        first = result[0] if isinstance(result, (list, tuple)) else result
        return str(first) if first else None


def _run_window(
    webview: Any,
    url: str,
    host: str,
    port: int,
    state_file: Path,
    log: logging.Logger,
    wait_stopped: Callable[[float], bool],
) -> str:
    """建窗并进入 GUI 主循环；返回 ``closed``（正常关）/ ``browser``（建窗失败转浏览器）/ ``exit``。"""
    state = window_state.load(state_file)
    try:
        window = webview.create_window(
            WINDOW_TITLE,
            url,
            width=state["width"],
            height=state["height"],
            x=state.get("x"),
            y=state.get("y"),
            min_size=window_state.MIN_SIZE,
            js_api=ProjectPicker(webview),
        )

        def on_resized(width: int, height: int) -> None:
            state["width"], state["height"] = int(width), int(height)

        def on_moved(x: int, y: int) -> None:
            state["x"], state["y"] = int(x), int(y)

        window.events.resized += on_resized
        window.events.moved += on_moved

        def on_closing() -> bool:
            window_state.save(state_file, state)
            tasks = lifecycle.probe_tasks(url)
            result = lifecycle.close_app(
                has_tasks=bool(tasks.get("has_tasks")),
                confirm=lambda: _confirm_close(tasks),
                request_shutdown=lambda: lifecycle.request_shutdown(host, port),
                wait_stopped=wait_stopped,
                force_kill=lambda: _hard_exit(log),
            )
            if not result["closed"]:
                log.info("用户取消关闭，窗口继续运行")
            else:
                log.info(
                    "窗口关闭：%s（stopped=%s forced=%s）", result["reason"], result["stopped"], result["forced"]
                )
            return bool(result["closed"])

        window.events.closing += on_closing

        webview.start(gui="edgechromium" if os.name == "nt" else None)
    except Exception as exc:  # 建窗/后端初始化失败：不留白窗，转三选一
        log.exception("原生窗口启动失败")
        choice = ask_fallback(f"原生窗口启动失败：{exc}")
        if choice == "download":
            webbrowser.open(webview2.DOWNLOAD_URL)
            return "exit"
        return "browser" if choice == "browser" else "exit"

    window_state.save(state_file, state)
    return "closed"


def run(
    server: Any,
    url: str,
    *,
    host: str,
    port: int,
    state_path: Optional[Path] = None,
    log: Optional[logging.Logger] = None,
) -> int:
    """桌面模式入口：起 HTTP 线程 → 建窗 → 关窗后收尾。返回进程退出码。"""
    log = log or logging.getLogger("desktop")
    state_file = Path(state_path) if state_path else (config.log_dir() / "window_state.json")

    lifecycle.install_shutdown_route(server)
    http_thread = threading.Thread(target=server.serve_forever, name="console-http", daemon=True)
    http_thread.start()

    def wait_stopped(timeout_s: float) -> bool:
        http_thread.join(timeout=timeout_s)
        return not http_thread.is_alive()

    try:
        try:
            import webview
        except ImportError:
            log.error(
                "未安装 pywebview，无法打开原生窗口。安装依赖：pip install -r requirements-desktop.txt；"
                "或改用调试入口 --browser / --no-window"
            )
            return 2

        probe = webview2.probe()
        log.info("WebView2 探测：%s", probe["detail"])
        if not probe["ok"]:
            choice = ask_fallback(probe["detail"])
            if choice == "download":
                webbrowser.open(webview2.DOWNLOAD_URL)
                return 0
            if choice == "browser":
                log.warning("WebView2 缺失，用户选择浏览器模式：%s", url)
                webbrowser.open(url)
                _serve_until_closed(http_thread)
                return 0
            log.warning("WebView2 缺失，用户选择退出")
            return 1

        outcome = _run_window(webview, url, host, port, state_file, log, wait_stopped)
        if outcome == "browser":
            log.warning("原生窗口不可用，转浏览器模式：%s", url)
            webbrowser.open(url)
            _serve_until_closed(http_thread)
        return 0 if outcome in ("closed", "browser") else 1
    finally:
        if http_thread.is_alive():
            try:
                server.shutdown()
            except Exception:
                pass
            http_thread.join(timeout=lifecycle.SHUTDOWN_TIMEOUT_S)
        try:
            server.server_close()
        except Exception:
            pass
