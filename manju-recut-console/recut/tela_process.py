# -*- coding: utf-8 -*-
"""真实外部进程调用：把 tela 引擎/工作台当子进程拉起、停掉、看日志。

这不是降级桩：``launch()`` 真的 ``subprocess.Popen`` 一个外部程序，stdout/stderr 落到
``logs/tela.launch.log``，PID 落 ``logs/tela.pid``；``status()`` 用 PID 存活 + 一次真实 HTTP
探活判断它到底起没起来；``stop()`` 先 SIGTERM 进程组、超时再 SIGKILL。

候选入口（按顺序探测，不存在就跳过，不假装成功）::

    1. 环境变量 / config.json 里的 ``tela.cmd``（字符串按空格切分）
    2. 仓库根 ``run_tela.py``   → [python, run_tela.py]      （Tela Studio 工作台）
    3. ``bin/tela.exe`` / ``bin/tela``                        （tela 引擎 CLI）
    4. ``python_embeded/python.exe`` + ``run_tela.py``        （Windows 便携包形态）

``POST /api/tela/launch`` 只接受"候选名"，不接受任意命令字符串——控制台不是远程 shell。
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config, tela_bridge

ROOT = config.ROOT
LOG_DIR = None  # 惰性求值，便于测试用 RECUT_LOG_DIR 覆盖

# pid → Popen：本进程拉起的子进程必须自己回收，否则 SIGTERM 之后是僵尸、
# os.kill(pid, 0) 仍返回成功，会被误判成"还活着"。
_SPAWNED: Dict[int, subprocess.Popen] = {}


def _dirs() -> Dict[str, Path]:
    base = config.log_dir()
    out = base / "tela.launch.log"  # Popen 的 stdout/stderr 都落这里，status() 也读它
    return {"log": out, "pid": base / "tela.pid", "out": out}


def _read_pid() -> Optional[int]:
    pid_file = _dirs()["pid"]
    if not pid_file.is_file():
        return None
    try:
        return int(pid_file.read_text(encoding="utf-8").strip() or 0) or None
    except (OSError, ValueError):
        return None


def _alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    proc = _SPAWNED.get(pid)
    if proc is not None:
        return proc.poll() is None
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True, timeout=5,
            )
            return str(pid) in out.stdout
        except (OSError, subprocess.SubprocessError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def candidates() -> List[Dict[str, Any]]:
    """可启动的入口清单（含是否存在的实证）。"""
    cfg = config.load()["tela"]
    items: List[Dict[str, Any]] = []

    if cfg.get("cmd"):
        items.append({"name": "configured", "cmd": shlex.split(str(cfg["cmd"])), "source": "config/env"})

    repo_root = ROOT.parent
    run_tela = repo_root / "run_tela.py"
    items.append(
        {
            "name": "studio",
            "cmd": [sys.executable, str(run_tela)],
            "source": "run_tela.py",
            "exists": run_tela.is_file(),
        }
    )

    for name, path in (("tela_bin", repo_root / "bin" / "tela.exe"), ("tela_bin", repo_root / "bin" / "tela")):
        items.append({"name": name, "cmd": [str(path)], "source": str(path), "exists": path.is_file()})

    embedded = repo_root / "python_embeded" / "python.exe"
    items.append(
        {
            "name": "embedded",
            "cmd": [str(embedded), str(run_tela)],
            "source": "python_embeded + run_tela.py",
            "exists": embedded.is_file() and run_tela.is_file(),
        }
    )

    for item in items:
        item.setdefault("exists", True)
    return items


def resolve(name: Optional[str] = None) -> Dict[str, Any]:
    """按名字选候选；不传则选第一个"存在"的。"""
    items = candidates()
    if name:
        for item in items:
            if item["name"] == name:
                if not item.get("exists", True):
                    return {"ok": False, "error": f"入口 {name} 不存在：{item['source']}"}
                return {"ok": True, "candidate": item}
        return {"ok": False, "error": f"没有名为 {name} 的入口", "available": [i["name"] for i in items]}

    for item in items:
        if item.get("exists", True):
            return {"ok": True, "candidate": item}
    return {"ok": False, "error": "没有可用的 tela 入口（run_tela.py / bin/tela 都不存在）", "candidates": items}


def _tail(path: Path, lines: int = 20) -> List[str]:
    if not path.is_file():
        return []
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return []


def _discovery_enabled() -> bool:
    return os.environ.get("RECUT_TELA_DISCOVER", "1") != "0"


def status() -> Dict[str, Any]:
    """真实状态：PID 存活 + 队列接口探活，两者独立如实报告。"""
    dirs = _dirs()
    pid = _read_pid()
    alive = _alive(pid)
    probe = tela_bridge.queue_snapshot()
    if not probe.get("reachable") and _discovery_enabled():
        # Tela 用「17860 起第一个空闲端口」，端口可能与配置不同：如实扫一遍
        found = tela_bridge.discover_quiet()
        if found:
            tela_bridge.set_runtime_base(found)
            probe = tela_bridge.queue_snapshot()
    return {
        "pid": pid,
        "alive": alive,
        "reachable": bool(probe.get("reachable")),
        "base_url": probe.get("base_url") or tela_bridge.base_url(),
        "queue": probe,
        "log_path": str(dirs["log"]),
        "log_tail": _tail(dirs["log"], 12),
        "candidates": candidates(),
        "state": "running" if alive and probe.get("reachable") else ("starting" if alive else "stopped"),
    }


def launch(name: Optional[str] = None, wait_s: Optional[float] = None) -> Dict[str, Any]:
    """真实拉起子进程。返回里带 pid 与首段日志，失败也给出可读原因。"""
    current = status()
    if current["alive"]:
        return {"ok": True, "already_running": True, **current}

    picked = resolve(name)
    if not picked.get("ok"):
        return {"ok": False, **picked}

    candidate = picked["candidate"]
    tela_bridge.set_runtime_base(None)  # 新进程可能换端口，先清掉旧发现值
    cfg = config.load()["tela"]
    cwd = Path(cfg.get("cwd") or "..")
    if not cwd.is_absolute():
        cwd = (ROOT / cwd).resolve()
    if not cwd.is_dir():
        cwd = ROOT.parent

    dirs = _dirs()
    dirs["log"].parent.mkdir(parents=True, exist_ok=True)
    with dirs["out"].open("a", encoding="utf-8") as launch_log:
        launch_log.write(
            f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} launch {candidate['name']} :: {' '.join(candidate['cmd'])} (cwd={cwd})\n"
        )
        launch_log.flush()
        try:
            proc = subprocess.Popen(
                candidate["cmd"],
                cwd=str(cwd),
                stdout=launch_log,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name != "nt"),
            )
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": f"进程启动失败：{exc}", "candidate": candidate["name"]}

    dirs["pid"].write_text(str(proc.pid), encoding="utf-8")
    _SPAWNED[proc.pid] = proc
    deadline = time.time() + float(wait_s if wait_s is not None else cfg.get("launch_timeout_s", 3.0))
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if tela_bridge.queue_snapshot().get("reachable"):
            break
        if _discovery_enabled():
            found = tela_bridge.discover_quiet()
            if found:
                tela_bridge.set_runtime_base(found)
                break
        time.sleep(0.25)

    code = proc.poll()
    snap = status()
    return {
        "ok": code is None,
        "candidate": candidate["name"],
        "cmd": candidate["cmd"],
        "cwd": str(cwd),
        "pid": proc.pid,
        "exit_code": code,
        "log_path": str(dirs["out"]),
        "log_tail": _tail(dirs["out"], 25),
        **{k: snap[k] for k in ("alive", "reachable", "base_url", "state")},
    }


def stop(timeout_s: float = 5.0) -> Dict[str, Any]:
    """先礼后兵：SIGTERM 进程组 → 等 → SIGKILL。"""
    pid = _read_pid()
    if not pid or not _alive(pid):
        _clear_pid()
        return {"ok": True, "stopped": False, "reason": "没有在跑的 tela 进程"}

    def _signal(sig: int) -> None:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
            else:
                os.killpg(os.getpgid(pid), sig)
        except (OSError, ProcessLookupError):
            pass

    _signal(signal.SIGTERM)
    proc = _SPAWNED.get(pid)
    if proc is not None:
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            pass
    deadline = time.time() + timeout_s
    while time.time() < deadline and _alive(pid):
        time.sleep(0.2)
    forced = False
    if _alive(pid):
        _signal(signal.SIGKILL if os.name != "nt" else signal.SIGTERM)
        forced = True
        if proc is not None:
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
        time.sleep(0.3)

    alive = _alive(pid)
    if not alive:
        _SPAWNED.pop(pid, None)
        _clear_pid()
        tela_bridge.set_runtime_base(None)
    return {"ok": not alive, "stopped": not alive, "pid": pid, "forced": forced, "alive": alive}


def _clear_pid() -> None:
    try:
        _dirs()["pid"].unlink()
    except OSError:
        pass


def probe_program(cmd: List[str], timeout_s: float = 5.0) -> Dict[str, Any]:
    """跑一次外部程序并取回真实退出码/输出（用于 ffmpeg 等依赖自检）。"""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "cmd": cmd, "error": str(exc)}
    out = (proc.stdout or proc.stderr or "").strip().splitlines()
    return {
        "ok": proc.returncode == 0,
        "cmd": cmd,
        "exit_code": proc.returncode,
        "first_line": out[0] if out else "",
        "lines": len(out),
    }
