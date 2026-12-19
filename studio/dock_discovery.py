# -*- coding: utf-8 -*-
"""TelaDock discovery for the unified entry (D7).

引擎页面与浏览器打开路径都需要知道本机是否有存活的 TelaDock，以便把用户
送到 Dock 地址（插件 UI —— 包括 git-safe 更新按钮 —— 只在 Dock 反代页注入），
而不是裸引擎端口。

发现顺序：
  1. TelaDock/data/binding.json -> dock_port（Dock 探测引擎时写入）
  2. TelaDock/data/config.json  -> port（Dock 启动配置）
  3. 并行探测 127.0.0.1:17900-17912 的 /__dock/config.json

只依赖标准库 + requests（引擎已有依赖），不 import Dock 代码——
在没有 TelaDock/ 的原版安装里也必须能安全运行（返回 None）。
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

# Dock 反代注入的请求头；引擎据此区分「经 Dock 代理」与「直连」。
# 直连时给首页加 Refresh 跳转，经代理时绝不加，避免重定向死循环。
PROXIED_HEADER = "X-TelaDock-Proxied"

DOCK_PORT_RANGE = range(17900, 17913)
_CONFIG_PROBE = "/__dock/config.json"
_TIMEOUT = 0.6

# 回环探测绝不走系统代理（与 launcher.go 的 Proxy: nil 保持一致）。
_session = requests.Session()
_session.trust_env = False


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _candidate_ports() -> list[int]:
    ports: list[int] = []
    # Dock 启动配置（若保存过自定义端口）。binding.json 只有引擎端口，不读。
    try:
        raw = json.loads(
            (_repo_root() / "TelaDock" / "data" / "config.json").read_text(encoding="utf-8")
        )
        port = int(raw.get("port") or 0)
        if 1024 <= port <= 65535:
            ports.append(port)
    except Exception:
        pass
    ports.extend(p for p in DOCK_PORT_RANGE if p not in ports)
    return ports


def _probe(port: int) -> int | None:
    try:
        resp = _session.get(f"http://127.0.0.1:{port}{_CONFIG_PROBE}", timeout=_TIMEOUT)
        if resp.status_code == 200 and "json" in (resp.headers.get("content-type") or ""):
            return port
    except Exception:
        return None
    return None


def resolve_dock_url() -> str | None:
    """返回存活 Dock 的 'http://127.0.0.1:<port>'，没有则返回 None。"""
    ports = _candidate_ports()
    try:
        with ThreadPoolExecutor(max_workers=max(4, len(ports))) as pool:
            for found in pool.map(_probe, ports):
                if found:
                    return f"http://127.0.0.1:{found}"
    except Exception:
        return None
    return None
