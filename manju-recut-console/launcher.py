# -*- coding: utf-8 -*-
"""一键启动器：依赖检查 → 端口配置 → 日志 → 前台长驻服务。

用法::

    python launcher.py --check          # 只做依赖检查，退出码 0/1
    python launcher.py                  # 前台启动（Ctrl+C 退出）
    python launcher.py --port 18000     # 覆盖端口
    python launcher.py --log-level DEBUG

后台长期运行请用同目录的 start.sh / start.bat（它们负责 nohup / start /b 与 PID 文件）。

依赖判定（required=True 缺失则 --check 失败）：
* Python ≥ 3.10                     required
* 端口可绑定                          required
* data/ 与 logs/ 可写                 required
* ffmpeg（R-AUD-09 特征提取要用）      warn（缺失时只影响特征提取与试听导出）
* tela 入口（run_tela.py / bin/tela）  info（缺失时队列面板走 DEGRADE_PASS）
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


def main(argv: List[str] | None = None) -> int:
    tlauncher.ensure_utf8_stdio()
    cfg = config.load()

    parser = argparse.ArgumentParser(description="漫剧重剪控制台启动器")
    parser.add_argument("--check", action="store_true", help="只做依赖检查")
    parser.add_argument("--host", default=cfg["host"])
    parser.add_argument("--port", type=int, default=cfg["port"])
    parser.add_argument("--log-level", default=os.environ.get("RECUT_LOG_LEVEL", "INFO"))
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args(argv)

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

    server = console_server.serve(args.host, args.port)
    actual = server.server_address[1]
    url = f"http://{args.host}:{actual}/"

    pid_file = config.log_dir() / "console.pid"
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    log.info("console pid=%s pid_file=%s", os.getpid(), pid_file)
    log.info("serving %s at %s", console_server.WEB_DIR, url)
    log.info("logs: %s", log_path)
    print(f"[console] {url}", flush=True)

    if args.open_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("received Ctrl+C, shutting down")
    finally:
        server.server_close()
        try:
            pid_file.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
