# -*- coding: utf-8 -*-
"""单实例守卫：Windows 具名互斥量 ``Global\\ManjuRecut`` + ``logs/app.lock``。

两层是互不替代的：

* **互斥量**负责「同一时刻只能有一个进程进入桌面模式」。名字放 ``Global\\`` 命名空间，
  跨登录会话（快速切换用户 / 远程桌面）也能撞上；非管理员会话建不了 Global 对象时
  退回 ``Local\\ManjuRecut``，并如实记一笔（见 :meth:`SingleInstance.acquire`）。
* **app.lock** 负责「第二实例要拿到第一实例的端口与窗口标题」，以及互斥量不可用时的兜底。
  内容是 JSON：``{"pid", "host", "port", "url", "title", "started_at"}``。

进程存活判定在 Windows 上用 ``tasklist``（**不能**用 ``os.kill(pid, 0)``：Windows 上
那会真的 TerminateProcess），POSIX 上才用信号 0。
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

MUTEX_NAME = r"Global\ManjuRecut"
FALLBACK_MUTEX_NAME = r"Local\ManjuRecut"
ERROR_ALREADY_EXISTS = 183

MutexFactory = Callable[[str], Optional["NamedMutex"]]
AliveFn = Callable[[Optional[int]], bool]


def pid_alive(pid: Optional[int]) -> bool:
    """进程是否还活着（诚实判定，不猜）。"""
    if not pid or int(pid) <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return str(int(pid)) in (out.stdout or "")
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


class NamedMutex:
    """Windows 具名互斥量（ctypes 直达 kernel32，不引第三方包）。"""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self._handle: Optional[int] = None

    def acquire(self) -> Optional[bool]:
        """True=新建成功；False=已有同名互斥量（另一实例在跑）；None=创建失败（不可用）。"""
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            return None
        self._handle = handle
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            self.release()
            return False
        return True

    def release(self) -> None:
        if not self._handle:
            return
        import ctypes

        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(ctypes.c_void_p(self._handle))
        self._handle = None


def windows_mutex(name: str = MUTEX_NAME) -> Optional[NamedMutex]:
    """非 Windows 返回 None（只靠 app.lock）；Windows 返回可 acquire 的互斥量。"""
    if os.name != "nt":
        return None
    return NamedMutex(name)


class SingleInstance:
    """单实例守卫：互斥量判在场，app.lock 传运行期信息。"""

    def __init__(
        self,
        lock_path: Path,
        mutex_name: str = MUTEX_NAME,
        mutex_factory: Optional[MutexFactory] = None,
        alive: AliveFn = pid_alive,
    ) -> None:
        self.lock_path = Path(lock_path)
        self.mutex_name = mutex_name
        self._mutex_factory = mutex_factory or windows_mutex
        self._alive = alive
        self._mutex: Optional[NamedMutex] = None
        self._held = False

    # --- 公共接口 ---
    def acquire(self) -> bool:
        """抢单实例：True=拿到；False=已有实例在跑（调用方应只前置窗口后退出）。"""
        if self._held:
            return True

        mutex = self._mutex_factory(self.mutex_name)
        if mutex is not None:
            state = mutex.acquire()
            if state is False:
                return False
            if state is None:
                # Global\ 建不了（受限会话）→ 退回 Local\ 再试一次，仍不行就只靠 app.lock。
                mutex = self._mutex_factory(FALLBACK_MUTEX_NAME)
                if mutex is not None:
                    state = mutex.acquire()
                    if state is False:
                        return False
                    if state is None:
                        mutex = None

        if not self._take_lock_file():
            if mutex is not None:
                mutex.release()
            return False

        self._mutex = mutex
        self._held = True
        return True

    def read_owner(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def update_owner(self, **fields: Any) -> None:
        """服务起来后把端口/URL/窗口标题补进 app.lock，供第二实例前置用。"""
        owner = self.read_owner()
        owner.update(fields)
        owner.setdefault("pid", os.getpid())
        owner.setdefault("started_at", time.time())
        try:
            self.lock_path.write_text(json.dumps(owner, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def release(self) -> None:
        if not self._held:
            return
        owner = self.read_owner()
        if owner.get("pid") in (None, os.getpid()):
            try:
                self.lock_path.unlink()
            except OSError:
                pass
        if self._mutex is not None:
            self._mutex.release()
        self._mutex = None
        self._held = False

    # --- 内部 ---
    def _take_lock_file(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                owner = self.read_owner()
                if owner and self._alive(owner.get("pid")):
                    return False
                # 上次崩溃留下的陈旧锁：删掉重抢一次。
                try:
                    self.lock_path.unlink()
                except OSError:
                    return False
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(
                    {"pid": os.getpid(), "started_at": time.time(), "mutex": self.mutex_name},
                    fh,
                    ensure_ascii=False,
                )
            return True
        return False
