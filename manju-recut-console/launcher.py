# -*- coding: utf-8 -*-
"""一键启动器：依赖检查 → 端口配置 → 日志 → 原生窗口（默认）或前台长驻服务。

用法::

    python launcher.py                  # 默认：原生窗口（pywebview + WebView2），不开浏览器
    python launcher.py --browser        # 调试：不开窗口，改用系统浏览器
    python launcher.py --no-window      # 调试：只跑 HTTP 服务（后台常驻用这个）
    python launcher.py --check          # 只做依赖检查，退出码 0/1
    python launcher.py --port 18000     # 覆盖端口
    python launcher.py --log-level DEBUG

后台长期运行请用同目录的 start.sh / start.bat（它们负责 nohup / start /b 与 PID 文件）。

依赖判定（required=True 缺失则 --check 失败）：
* Python ≥ 3.10                     required
* 端口可绑定                          required
* data/ 与 logs/ 可写                 required
* ffmpeg（R-AUD-09 特征提取要用）      warn（缺失时只影响特征提取与试听导出）
* tela 入口（run_tela.py / bin/tela）  info（缺失时队列面板走 DEGRADE_PASS）

桌面模式的运行时依赖只有 ``pywebview``（见 requirements-desktop.txt）；缺它时
``--check`` 仍通过，默认窗口模式会给出安装提示并退出码 2，不会偷偷打开浏览器。
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from recut import config, store, tela_process  # noqa: E402
from third_party.tela_studio import launcher as tlauncher  # noqa: E402

import console_server  # noqa: E402

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s | %(message)s"

MODE_WINDOW = "window"
MODE_BROWSER = "browser"
MODE_HEADLESS = "headless"


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def check(host: str, port: int) -> List[Dict[str, Any]]:
    """逐项自检，返回 [{name, ok, required, detail}]。"""
    items: List[Dict[str, Any]] = []

    version_ok = sys.version_info >= (3, 10)
    items.append(
        {
            "name": "python",
            "ok": version_ok,
            "required": True,
            "detail": f"{sys.version.split()[0]}（需要 ≥3.10）",
        }
    )

    free = _port_free(host, port)
    items.append({"name": "port", "ok": free, "required": True, "detail": f"{host}:{port} {'可绑定' if free else '已被占用'}"})

    try:
        store.data_root().mkdir(parents=True, exist_ok=True)
        config.log_dir()
        writable = os.access(store.data_root(), os.W_OK)
    except OSError as exc:
        writable = False
        detail = str(exc)
    else:
        detail = str(store.data_root())
    items.append({"name": "data_dir", "ok": writable, "required": True, "detail": detail})

    ffmpeg = tela_process.probe_program(["ffmpeg", "-version"])
    items.append(
        {
            "name": "ffmpeg",
            "ok": bool(ffmpeg.get("ok")),
            "required": False,
            "detail": ffmpeg.get("first_line") or ffmpeg.get("error", "未安装"),
        }
    )

    picked = tela_process.resolve()
    items.append(
        {
            "name": "tela_entry",
            "ok": bool(picked.get("ok")),
            "required": False,
            "detail": (picked.get("candidate") or {}).get("source") or picked.get("error", ""),
        }
    )
    return items


def _setup_logging(level: str) -> Path:
    log_dir = config.log_dir()
    path = log_dir / "console.log"
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=LOG_FORMAT,
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(path, encoding="utf-8")],
        force=True,
    )
    return path


def build_parser(cfg: Dict[str, Any] | None = None) -> argparse.ArgumentParser:
    """CLI 定义单独拆出来：测试只做参数解析，不需要真起服务。"""
    cfg = cfg or config.load()
    parser = argparse.ArgumentParser(description="漫剧重剪控制台启动器")
    parser.add_argument("--check", action="store_true", help="只做依赖检查")
    parser.add_argument("--host", default=cfg["host"])
    parser.add_argument("--port", type=int, default=cfg["port"])
    parser.add_argument("--log-level", default=os.environ.get("RECUT_LOG_LEVEL", "INFO"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--browser",
        "--open-browser",
        dest="browser",
        action="store_true",
        help="调试：不开原生窗口，改用系统浏览器（--open-browser 为旧名）",
    )
    group.add_argument(
        "--no-window",
        dest="no_window",
        action="store_true",
        help="调试：只跑 HTTP 服务，不开窗口也不开浏览器",
    )
    return parser


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    return build_parser(config.load()).parse_args(argv)


def mode_of(args: argparse.Namespace) -> str:
    """window（默认）：原生窗口；browser / headless 只作调试入口。"""
    if getattr(args, "no_window", False):
        return MODE_HEADLESS
    if getattr(args, "browser", False):
        return MODE_BROWSER
    return MODE_WINDOW


def main(argv: List[str] | None = None) -> int:
    tlauncher.ensure_utf8_stdio()
    args = parse_args(argv)
    mode = mode_of(args)

    items = check(args.host, args.port)
    if args.check:
        for item in items:
            flag = "OK  " if item["ok"] else ("FAIL" if item["required"] else "WARN")
            print(f"[{flag}] {item['name']:<10} {item['detail']}")
        failed = [i for i in items if i["required"] and not i["ok"]]
        return 1 if failed else 0

    log_path = _setup_logging(args.log_level)
    log = logging.getLogger("launcher")
    for item in items:
        if not item["ok"]:
            log.warning("依赖 %s 未满足：%s", item["name"], item["detail"])
    failed = [i for i in items if i["required"] and not i["ok"]]
    if failed:
        for item in failed:
            print(f"[FAIL] {item['name']}: {item['detail']}", file=sys.stderr)
        return 1

    instance = None
    desktop_app = None
    if mode == MODE_WINDOW:
        # 单实例先于监听端口：第二次启动不该再抢一个端口，只把已有窗口拎到前面。
        from desktop import app as desktop_app_module, single_instance

        desktop_app = desktop_app_module
        instance = single_instance.SingleInstance(config.log_dir() / "app.lock")
        if not instance.acquire():
            owner = instance.read_owner()
            focused = desktop_app.focus_existing(owner)
            log.warning(
                "已有实例在跑 pid=%s url=%s（前置窗口%s）",
                owner.get("pid"),
                owner.get("url"),
                "成功" if focused else "未找到窗口句柄",
            )
            print(f"[console] 已有实例：{owner.get('url') or '端口未知'}（本次不重复启动）", flush=True)
            return 0

    server = None
    pid_file = config.log_dir() / "console.pid"
    try:
        server = console_server.serve(args.host, args.port)
        actual = server.server_address[1]
        url = f"http://{args.host}:{actual}/"

        pid_file.write_text(str(os.getpid()), encoding="utf-8")
        log.info("console pid=%s pid_file=%s mode=%s", os.getpid(), pid_file, mode)
        log.info("serving %s at %s", console_server.WEB_DIR, url)
        log.info("logs: %s", log_path)
        print(f"[console] {url}", flush=True)

        if instance is not None and desktop_app is not None:
            instance.update_owner(
                pid=os.getpid(),
                host=args.host,
                port=actual,
                url=url,
                title=desktop_app.WINDOW_TITLE,
                mode=mode,
            )
            return desktop_app.run(
                server,
                url,
                host=args.host,
                port=actual,
                state_path=config.log_dir() / "window_state.json",
                log=log,
            )

        if mode == MODE_BROWSER:
            import webbrowser

            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log.info("received Ctrl+C, shutting down")
    finally:
        if server is not None:
            try:
                server.server_close()
            except OSError:
                pass
        try:
            pid_file.unlink()
        except OSError:
            pass
        if instance is not None:
            instance.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
