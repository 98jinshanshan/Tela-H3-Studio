# -*- coding: utf-8 -*-
"""控制台健康探针 / 告警执行器（S8-03）。

单次探测 ``/api/health``，按 `docs/MONITORING.md` 的信号与阈值给出确定性判定，
用「退出码 + stderr 一行 JSON + 可选 webhook」三种方式告警。零第三方依赖。

退出码::

    0  健康
    1  CRITICAL：不可用 / 健康契约被破坏
    2  用法错误
    3  WARN：控制台自洽，但 Tela 依赖降级

判定只做字段存在性与取值枚举比较，不含概率判断；因此同一输入必然同一结论，
适合放进 cron / systemd timer 反复执行。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

HEALTH_PATH = "/api/health"
REQUIRED_KEYS = ("ok", "service", "version", "deps", "tela_process")
EXPECTED_SERVICE = "manju-recut-console"

EXIT_OK = 0
EXIT_CRITICAL = 1
EXIT_USAGE = 2
EXIT_WARN = 3


def probe(url: str, timeout: float = 3.0) -> Dict[str, Any]:
    """探测一次健康接口，返回 {level, reasons, health}。"""
    target = url.rstrip("/") + HEALTH_PATH
    reasons: List[str] = []
    health: Optional[Dict[str, Any]] = None

    req = urllib.request.Request(target, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return {"level": "critical", "reasons": [f"HTTP {exc.code}"], "health": None}
    except (urllib.error.URLError, OSError) as exc:
        return {"level": "critical", "reasons": [f"连不上 {target}：{exc}"], "health": None}

    if status != 200:
        reasons.append(f"HTTP {status}")
    try:
        health = json.loads(raw)
    except ValueError:
        return {"level": "critical", "reasons": reasons + ["响应不是合法 JSON"], "health": None}

    if not isinstance(health, dict):
        return {"level": "critical", "reasons": reasons + ["响应不是 JSON 对象"], "health": None}

    missing = [k for k in REQUIRED_KEYS if k not in health]
    if missing:
        reasons.append(f"健康契约缺字段：{missing}")
    if health.get("ok") is not True:
        reasons.append(f"ok != true：{health.get('ok')!r}")
    if health.get("service") != EXPECTED_SERVICE:
        reasons.append(f"service 不匹配：{health.get('service')!r}")

    deps = health.get("deps") or {}
    mode = deps.get("mode") if isinstance(deps, dict) else None
    proc = health.get("tela_process") or {}

    if reasons:
        return {"level": "critical", "reasons": reasons, "health": health}

    warns: List[str] = []
    if mode == "degrade":
        warns.append("Tela 依赖降级（DEGRADE_PASS）：只读页面仍可用")
    if isinstance(proc, dict) and proc.get("alive") and not proc.get("reachable"):
        warns.append("tela 进程存活但队列不可达（可能正在启动或端口不对）")
    if warns:
        return {"level": "warning", "reasons": warns, "health": health}
    return {"level": "ok", "reasons": [], "health": health}


def notify(webhook: str, result: Dict[str, Any], url: str, timeout: float = 3.0) -> Optional[str]:
    """把非 OK 结果 POST 到 webhook；返回错误描述或 None。"""
    payload = {
        "level": result["level"],
        "url": url,
        "reasons": result["reasons"],
        "health": result["health"],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return None
    except (urllib.error.URLError, OSError, urllib.error.HTTPError) as exc:
        return str(exc)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="控制台健康探针（退出码即告警级别）")
    parser.add_argument("--url", default=os.environ.get("RECUT_WATCH_URL", "http://127.0.0.1:17920"))
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--webhook", default=os.environ.get("RECUT_ALERT_WEBHOOK", ""))
    parser.add_argument("--json", action="store_true", help="输出完整 JSON（默认一行摘要）")
    args = parser.parse_args(argv)

    result = probe(args.url, args.timeout)
    level = result["level"]

    if args.webhook and level != "ok":
        err = notify(args.webhook, result, args.url, args.timeout)
        if err:
            sys.stderr.write(f"[watchdog] webhook 发送失败：{err}\n")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif level == "ok":
        health = result["health"] or {}
        print(f"OK {args.url} service={health.get('service')} version={health.get('version')}")
    else:
        print(f"{level.upper()} {args.url} :: " + "；".join(result["reasons"]))

    if level == "ok":
        return EXIT_OK
    if level == "warning":
        return EXIT_WARN
    return EXIT_CRITICAL


if __name__ == "__main__":
    sys.exit(main())
