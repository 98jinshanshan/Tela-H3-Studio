# -*- coding: utf-8 -*-
"""Headless engine controller: hidden start, readiness probing and state machine."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from .config import BINDING_PATH, LOG_DIR, write_json


class EngineController:
    STATES = ("off", "warming", "ready", "busy", "draining", "error")

    def __init__(self, host: Any) -> None:
        self.host = host
        self.cfg = host.cfg
        self.state = "off"
        self.reason = ""
        self.tela_port: int = 0
        self.version = ""
        self.pid: int = 0
        self.started_at: float = 0.0
        self.last_check: float = 0.0
        self.log_path = LOG_DIR / "tela-engine.log"
        self._proc: subprocess.Popen | None = None
        self._log_handle = None
        self._lock = asyncio.Lock()
        self._monitor_task: asyncio.Task | None = None
        self._client = httpx.AsyncClient(timeout=self.cfg.probe_timeout, follow_redirects=False)

    async def close(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
        await self._client.aclose()
        if self._log_handle:
            try:
                self._log_handle.close()
            except Exception:
                pass

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "reason": self.reason,
            "tela_port": self.tela_port,
            "version": self.version,
            "pid": self.pid,
            "started_at": self.started_at,
            "last_check": self.last_check,
            "log": str(self.log_path),
            "tela_root": str(self.cfg.tela_root),
        }

    def _set_state(self, state: str, reason: str = "") -> None:
        if state not in self.STATES:
            raise ValueError(f"unknown engine state: {state}")
        changed = state != self.state
        self.state = state
        self.reason = reason
        if changed or state in ("ready", "error"):
            asyncio.create_task(self.host.events.publish("engine.state", self.snapshot()))

    async def _status_at(self, port: int) -> dict[str, Any] | None:
        # Probe the cheap HTML title first. Tela's /api/status can take several
        # seconds on a cold start, which would otherwise look like a dead port.
        try:
            root = await self._client.get(f"http://127.0.0.1:{port}/")
            if root.status_code == 200 and "<title>Tela Studio" in root.text:
                pass
            else:
                return None
        except Exception:
            return None

        data: dict[str, Any] = {}
        try:
            resp = await self._client.get(
                f"http://127.0.0.1:{port}/api/status",
                headers={"Accept": "application/json"},
                timeout=8.0,
            )
            if resp.status_code == 200 and isinstance(resp.json(), dict):
                data = resp.json()
        except Exception:
            pass
        return data

    async def probe(self) -> tuple[int, dict[str, Any]]:
        preferred: list[int] = []
        if self.tela_port:
            preferred.append(self.tela_port)
        preferred.extend(p for p in self.cfg.ports() if p not in preferred)
        # Probe ports concurrently: a sequential scan of 30 closed ports can take
        # tens of seconds on Windows and delays cold start.
        results = await asyncio.gather(*(self._status_at(p) for p in preferred), return_exceptions=True)
        for port, data in zip(preferred, results):
            if isinstance(data, dict):
                self.last_check = time.time()
                self.tela_port = port
                self.version = str(data.get("version") or "")
                write_json(BINDING_PATH, {
                    "tela_port": port,
                    "tela_root": str(self.cfg.tela_root),
                    "version": self.version,
                })
                return port, data
        return 0, {}

    def _free_port(self) -> int:
        for port in self.cfg.ports():
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return self.cfg.tela_port_start

    def _launch(self, port: int) -> subprocess.Popen:
        launcher = self.cfg.tela_root / "run_tela.py"
        if not launcher.is_file():
            raise FileNotFoundError(f"Tela launcher not found: {launcher}")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._log_handle = open(self.log_path, "a", encoding="utf-8", buffering=1)
        env = os.environ.copy()
        env.update({
            "TELA_NO_BROWSER": "1",
            "TELA_PORT": str(port),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        cmd = [sys.executable, "-u", str(launcher)]
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.cfg.tela_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        return proc

    async def ensure_started(self) -> dict[str, Any]:
        async with self._lock:
            port, status = await self.probe()
            if port:
                self._set_state("ready", "")
                return self.snapshot()

            self._set_state("warming", "starting hidden Tela engine")
            port = self._free_port()
            try:
                self._proc = self._launch(port)
                self.pid = self._proc.pid
                self.started_at = time.time()
            except Exception as exc:
                self._set_state("error", f"launch failed: {exc}")
                return self.snapshot()

            await self.host.events.publish("engine.starting", {"port": port, "pid": self.pid})
            deadline = time.monotonic() + self.cfg.start_timeout
            while time.monotonic() < deadline:
                await asyncio.sleep(0.7)
                found, status = await self.probe()
                if found:
                    self._set_state("ready", "")
                    await self.host.events.publish("engine.ready", self.snapshot())
                    return self.snapshot()
                if self._proc.poll() is not None:
                    self._set_state("error", f"engine exited with code {self._proc.returncode}; see {self.log_path}")
                    return self.snapshot()
            self._set_state("error", f"startup timeout after {int(self.cfg.start_timeout)}s; see {self.log_path}")
            return self.snapshot()

    async def stop(self) -> dict[str, Any]:
        async with self._lock:
            if self._proc and self._proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self._proc.pid)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                    )
                else:
                    self._proc.terminate()
                try:
                    self._proc.wait(timeout=8)
                except Exception:
                    pass
            self._proc = None
            self.pid = 0
            self.tela_port = 0
            self._set_state("off", "")
            await self.host.events.publish("engine.stopped", self.snapshot())
            return self.snapshot()

    async def start_monitor(self) -> None:
        if self._monitor_task:
            return

        async def loop() -> None:
            while True:
                await asyncio.sleep(5.0)
                if self.state == "draining":
                    continue
                port, _ = await self.probe()
                if port:
                    if self.state not in ("ready", "busy"):
                        self._set_state("ready", "")
                        await self.host.events.publish("engine.ready", self.snapshot())
                elif self.state in ("ready", "busy"):
                    self._set_state("error", "engine unreachable")
                elif self.state == "warming" and self.started_at and time.time() - self.started_at > self.cfg.start_timeout:
                    self._set_state("error", f"startup timeout; see {self.log_path}")

        self._monitor_task = asyncio.create_task(loop())
