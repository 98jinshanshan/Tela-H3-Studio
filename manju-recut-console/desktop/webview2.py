# -*- coding: utf-8 -*-
"""WebView2 运行时探测：注册表 Client GUID + ``msedgewebview2.exe`` 双证据。

判据（两个独立来源，任一命中即认为可用，但要如实报出命中的是哪一路）：

1. 注册表 ``Microsoft\\EdgeUpdate\\Clients\\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`` 的 ``pv``
   （HKLM 原生视图 / WOW6432Node / HKCU 都查：Evergreen 运行时按机器或按用户装都可能）。
2. 标准安装目录下的 ``msedgewebview2.exe``
   （``%ProgramFiles(x86)%``、``%ProgramFiles%``、``%LOCALAPPDATA%`` 的
   ``Microsoft/EdgeWebView/Application/*/``）。

原则：**只探测，不安装**。探测不到时由 :func:`desktop.app.ask_fallback` 用原生
``MessageBoxW`` 给「下载 / 浏览器模式 / 退出」三个选项，绝不自动下载安装、绝不白屏。
"""

from __future__ import annotations

import glob
import os
from typing import Any, Callable, Dict, List, Optional

WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
DOWNLOAD_URL = "https://developer.microsoft.com/microsoft-edge/webview2/#download-section"

CLIENT_SUBKEYS = (
    "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\" + WEBVIEW2_CLIENT_GUID,
    "SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\" + WEBVIEW2_CLIENT_GUID,
)
EXE_REL_PATHS = (
    ("Microsoft", "EdgeWebView", "Application", "*", "msedgewebview2.exe"),
)
ENV_ROOTS = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")

VersionFn = Callable[[], Optional[str]]
ExeFn = Callable[[], Optional[str]]


def registry_version() -> Optional[str]:
    """从注册表读 ``pv``；读不到返回 None（不抛）。"""
    if os.name != "nt":
        return None
    import winreg

    views = [0]
    for flag in ("KEY_WOW64_32KEY", "KEY_WOW64_64KEY"):
        value = getattr(winreg, flag, None)
        if value is not None and value not in views:
            views.append(value)

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for subkey in CLIENT_SUBKEYS:
            for view in views:
                try:
                    with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view) as key:
                        version, _ = winreg.QueryValueEx(key, "pv")
                except OSError:
                    continue
                if version:
                    return str(version)
    return None


def find_runtime_exe() -> Optional[str]:
    """在标准安装目录里找 ``msedgewebview2.exe``；找不到返回 None。"""
    if os.name != "nt":
        return None
    hits: List[str] = []
    for env_name in ENV_ROOTS:
        root = os.environ.get(env_name)
        if not root:
            continue
        for parts in EXE_REL_PATHS:
            hits.extend(glob.glob(os.path.join(root, *parts)))
    if not hits:
        return None
    # 目录名是版本号，取最高的那一份（字符串比较对 120.x / 121.x 足够）。
    return sorted(hits)[-1]


def probe(
    version_reader: VersionFn = registry_version,
    exe_finder: ExeFn = find_runtime_exe,
    platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """返回 ``{ok, version, exe, source, detail}``；``source`` ∈ registry/exe/None。"""
    platform = os.name if platform_name is None else platform_name
    if platform != "nt":
        return {
            "ok": True,
            "version": None,
            "exe": None,
            "source": "platform",
            "detail": f"非 Windows（{platform}）：跳过 WebView2 检查，交给 pywebview 自选后端",
        }

    version = version_reader()
    exe = exe_finder()
    if version:
        detail = f"注册表 pv={version}" + (f"；运行时 {exe}" if exe else "")
        return {"ok": True, "version": version, "exe": exe, "source": "registry", "detail": detail}
    if exe:
        detail = f"注册表无 pv，但发现运行时文件 {exe}"
        return {"ok": True, "version": None, "exe": exe, "source": "exe", "detail": detail}
    return {
        "ok": False,
        "version": None,
        "exe": None,
        "source": None,
        "detail": "注册表无 pv，且标准目录下没有 msedgewebview2.exe",
    }
