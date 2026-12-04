# -*- coding: utf-8 -*-
"""Tela Studio v0.3.1 — Visual Workbench & Production Backend for sfumato-ai/tela."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
import datetime
import importlib
import io
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import site
import socket
import subprocess
import sys
import threading
import time
import traceback
from typing import Any
from urllib.parse import urlparse
import webbrowser

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import requests

from studio.model_registry import (
    MODEL_CATALOG,
    _read_safetensors_header,
    build_bundle_model_ids,
    flatten_subfolders_with_hardlinks,
    inspect_safetensors_header,
    inspect_text_encoder_header,
    scan_models_directory,
)

STUDIO_VERSION = "0.3.1"
STUDIO_DIR = Path(__file__).resolve().parent
ROOT_DIR = STUDIO_DIR.parent
BIN_DIR = ROOT_DIR / "bin"
TELA_EXE = BIN_DIR / ("tela.exe" if os.name == "nt" else "tela")
OUTPUT_DIR = ROOT_DIR / "outputs"
CONFIG_FILE = ROOT_DIR / "studio_config.json"
RECIPES_FILE = ROOT_DIR / "studio_recipes.json"

BIN_DIR.mkdir(parents=True, exist_ok=True)
for sub in ("images", "videos", "swaps", "uploads", "cache"):
    (OUTPUT_DIR / sub).mkdir(parents=True, exist_ok=True)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\].*?(?:\x07|\x1b\\)")
HUD_UP_RE = re.compile(r"\x1b\[(\d+)A")
HUD_HIDE_CURSOR = "\x1b[?25l"
HUD_SHOW_CURSOR = "\x1b[?25h"
HUD_EL = "\x1b[K"

# Official 32-multiple video resolution ladder (0.4 ~ 2.0 MP, matching official ceiling)
VIDEO_SIZE_MAP: dict[str, dict[str, str]] = {
    "0.4": {"16:9": "832x480", "9:16": "480x832", "4:3": "736x544", "3:4": "544x736", "1:1": "640x640"},
    "0.5": {"16:9": "928x544", "9:16": "544x928", "4:3": "832x608", "3:4": "608x832", "1:1": "704x704"},
    "0.7": {"16:9": "1120x640", "9:16": "640x1120", "4:3": "960x736", "3:4": "736x960", "1:1": "832x832"},
    "0.98": {"16:9": "1312x736", "9:16": "736x1312", "4:3": "1152x864", "3:4": "864x1152", "1:1": "992x992"},
    "1.5": {"16:9": "1632x928", "9:16": "928x1632", "4:3": "1408x1056", "3:4": "1056x1408", "1:1": "1216x1216"},
    "2.0": {"16:9": "1888x1056", "9:16": "1056x1888", "4:3": "1632x1216", "3:4": "1216x1632", "1:1": "1408x1408"},
}

# Corrected standard still-image resolution grid (true 9:16, 3:4, 16:9, 1:1 up to 16MP)
IMAGE_SIZE_MAP: dict[tuple[str, str], str] = {
    ("9:16", "4mp"): "1536x2720",
    ("9:16", "8mp"): "2144x3808",
    ("9:16", "16mp"): "3072x5440",
    ("3:4", "4mp"): "1728x2304",
    ("3:4", "8mp"): "2432x3264",
    ("3:4", "16mp"): "3456x4608",
    ("16:9", "4mp"): "2560x1440",
    ("16:9", "8mp"): "3840x2176",
    ("16:9", "16mp"): "5120x2880",
    ("1:1", "4mp"): "2048x2048",
    ("1:1", "8mp"): "2816x2816",
    ("1:1", "16mp"): "4096x4096",
}

BUILTIN_RECIPES: list[dict[str, Any]] = [
    {
        "id": "builtin_czx15",
        "name": "CZX 15步渐进流 (电影级画质)",
        "builtin": True,
        "badge": "社区高口碑",
        "source": "builtin",
        "desc": "免 LoRA 原生 FL2VA 15 步渐进 Sigma 曲线 + sol-attn 稀疏保护，镜头运动与光影质感突出。",
        "params": {
            "prefer_role": "fl2va",
            "lora": "none",
            "lora_strength": 1.0,
            "sampler": "euler",
            "steps": 15,
            "cfg": 1.0,
            "shift": "",
            "knots": "1,0.99,0.975,0.95,0.915,0.87,0.81,0.735,0.645,0.545,0.435,0.325,0.22,0.13,0.055,0",
            "spark_mode": "on",
            "spark_tau": 1.3,
            "spark_warmup": 0.2,
            "spark_min_rows": 12288,
            "step_cache": "off",
            "step_cache_thresh": 0.15,
            "aspect": "16:9",
            "mp": "0.5",
            "seconds": 15,
        },
    },
    {
        "id": "builtin_lightx2v8",
        "name": "LightX2V 8步官方极速 (FL2VA 首选)",
        "builtin": True,
        "badge": "官方首推",
        "source": "builtin",
        "desc": "上游官方主推 FL2VA 加速组合：8 步 Euler + Shift 6/3，速度与运动稳定性兼顾。",
        "params": {
            "prefer_role": "fl2va",
            "lora": "auto_lightx2v",
            "lora_strength": 1.0,
            "sampler": "euler",
            "steps": 8,
            "cfg": 1.0,
            "shift": "6/3",
            "knots": "",
            "spark_mode": "on",
            "spark_tau": None,
            "spark_warmup": None,
            "spark_min_rows": None,
            "step_cache": "off",
            "step_cache_thresh": 0.15,
            "aspect": "16:9",
            "mp": "0.7",
            "seconds": 5,
        },
    },
    {
        "id": "builtin_pika6",
        "name": "Pika Flex 6步极速 (换人 / 图生)",
        "builtin": True,
        "badge": "极速默认",
        "source": "builtin",
        "desc": "6 步 LCM 蒸馏曲线，适配 Ref2VA 视频换人与图生视频快速出片。",
        "params": {
            "prefer_role": "ref2va",
            "lora": "auto_pika",
            "lora_strength": 1.0,
            "sampler": "lcm",
            "steps": 6,
            "cfg": 1.0,
            "shift": "",
            "knots": "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
            "spark_mode": "on",
            "spark_tau": None,
            "spark_warmup": None,
            "spark_min_rows": None,
            "step_cache": "off",
            "step_cache_thresh": 0.15,
            "aspect": "16:9",
            "mp": "0.98",
            "seconds": 5,
        },
    },
    {
        "id": "builtin_native25_tea",
        "name": "原生 25步全质量 + TeaCache",
        "builtin": True,
        "badge": "无LoRA满血",
        "source": "builtin",
        "desc": "不挂加速 LoRA 的原生 25 步 Euler，开启 TeaCache 跳过冗余步并保持无损纹理。",
        "params": {
            "prefer_role": "fl2va",
            "lora": "none",
            "lora_strength": 1.0,
            "sampler": "euler",
            "steps": 25,
            "cfg": 1.0,
            "shift": "",
            "knots": "",
            "spark_mode": "on",
            "spark_tau": None,
            "spark_warmup": None,
            "spark_min_rows": None,
            "step_cache": "tea",
            "step_cache_thresh": 0.15,
            "aspect": "16:9",
            "mp": "0.98",
            "seconds": 5,
        },
    },
]


# ==============================================================================
# Config & Environment Helpers
# ==============================================================================
def load_config() -> dict[str, Any]:
    default_models = os.environ.get("TELA_MODELS") or os.environ.get("H3_MODELS") or ""
    cfg: dict[str, Any] = {
        "onboarding_done": False,
        "user_mode": "",
        "user_ui_mode": "beginner",  # beginner | pro
        "models_dir": default_models,
        "vram_policy": "auto",  # auto | quality | speed | low_vram
        "text_int4": False,
        "llm_api_base": "",
        "llm_api_key": "",
        "llm_model": "deepseek-chat",
        "llm_auto_analyze": True,
    }
    if CONFIG_FILE.is_file():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def load_user_recipes() -> list[dict[str, Any]]:
    if not RECIPES_FILE.is_file():
        return []
    try:
        data = json.loads(RECIPES_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict) and r.get("id") and r.get("name")]
    except Exception:
        pass
    return []


def save_user_recipes(recipes: list[dict[str, Any]]) -> None:
    tmp = RECIPES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(recipes, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(RECIPES_FILE)


def refresh_windows_path() -> None:
    if os.name != "nt":
        return
    try:
        import winreg  # type: ignore

        parts: list[str] = []
        for root, subkey in (
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            (winreg.HKEY_CURRENT_USER, r"Environment"),
        ):
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "Path")
                    if val:
                        parts.append(os.path.expandvars(str(val)))
            except OSError:
                pass
        if parts:
            os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.pathsep.join(parts)
    except Exception:
        pass


def set_persistent_env_models(models_dir: str) -> None:
    os.environ["TELA_MODELS"] = models_dir
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
                winreg.SetValueEx(key, "TELA_MODELS", 0, winreg.REG_SZ, models_dir)
        except Exception:
            pass


def find_tool(name: str) -> str:
    exe_name = f"{name}.exe" if os.name == "nt" else name
    local_bin = BIN_DIR / exe_name
    if local_bin.is_file():
        return str(local_bin)
    found = shutil.which(name)
    if found:
        return found
    refresh_windows_path()
    return shutil.which(name) or ""


REQUIRED_CUDA_DLLS = ("cudart64_12.dll", "cublas64_12.dll", "cublasLt64_12.dll")


def discover_nvidia_cuda_bin_dirs() -> list[Path]:
    """Discovers unmodified official NVIDIA CUDA 12 runtime directories (pip packages & CUDA Toolkit)."""
    if os.name != "nt":
        return []
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if p.is_dir():
            key = str(p.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(p)

    site_roots: list[Path] = []
    try:
        for sp in site.getsitepackages():
            site_roots.append(Path(sp))
    except Exception:
        pass
    try:
        usp = site.getusersitepackages()
        if usp:
            site_roots.append(Path(usp))
    except Exception:
        pass
    for sp in sys.path:
        if sp:
            site_roots.append(Path(sp))

    cfg_models = load_config().get("models_dir", "")
    if cfg_models:
        mp = Path(cfg_models)
        site_roots.extend([
            mp.parent.parent / "python_embeded" / "Lib" / "site-packages",
            mp.parent / "venv" / "Lib" / "site-packages",
        ])

    for root in site_roots:
        for rel in (
            Path("nvidia") / "cuda_runtime" / "bin",
            Path("nvidia") / "cublas" / "bin",
            Path("torch") / "lib",
        ):
            _add(root / rel)

    cuda_root = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
    if cuda_root.is_dir():
        for ver_dir in sorted(cuda_root.glob("v12.*"), reverse=True):
            _add(ver_dir / "bin")

    return found


def inject_nvidia_cuda_paths() -> list[Path]:
    """Prepends discovered official CUDA 12 runtime bin dirs to process PATH (zero DLL copying)."""
    dirs = discover_nvidia_cuda_bin_dirs()
    if not dirs:
        return []
    cur_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    cur_norm = {p.rstrip("\\/").lower() for p in cur_parts}
    to_prepend = [str(d) for d in dirs if str(d).rstrip("\\/").lower() not in cur_norm]
    if to_prepend:
        os.environ["PATH"] = os.pathsep.join(to_prepend + cur_parts)
    return dirs


def check_cuda_runtime_details() -> dict[str, Any]:
    if os.name != "nt":
        return {"ok": True, "missing_dlls": []}
    inject_nvidia_cuda_paths()
    path_dirs = [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    missing: list[str] = []
    for dll_name in REQUIRED_CUDA_DLLS:
        if (BIN_DIR / dll_name).is_file():
            continue
        if any((d / dll_name).is_file() for d in path_dirs):
            continue
        missing.append(dll_name)
    return {"ok": len(missing) == 0, "missing_dlls": missing}


def check_cublas_installed() -> bool:
    return bool(check_cuda_runtime_details()["ok"])


def inspect_nvidia_driver() -> dict[str, Any]:
    res: dict[str, Any] = {
        "has_gpu": False,
        "gpu_name": "",
        "driver_version": "",
        "vram_total_gb": 0.0,
        "driver_ok": True,
        "driver_warn": "",
        "message": "待检测",
    }
    if os.name != "nt":
        return res
    smi = shutil.which("nvidia-smi")
    if not smi:
        sys32_smi = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        if sys32_smi.is_file():
            smi = str(sys32_smi)
    if not smi:
        res["driver_ok"] = False
        res["message"] = "未检测到 NVIDIA 显卡驱动（请先安装 NVIDIA 官方驱动 572+）"
        return res
    try:
        proc = subprocess.run(
            [smi, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        first_line = (proc.stdout or "").strip().splitlines()[0] if (proc.stdout or "").strip() else ""
        parts = [x.strip() for x in first_line.split(",")]
        if len(parts) >= 3:
            res["has_gpu"] = True
            res["gpu_name"] = parts[0]
            res["driver_version"] = parts[1]
            res["vram_total_gb"] = round(float(parts[2]) / 1024.0, 1)
            major = int(parts[1].split(".")[0])
            if major < 570:
                res["driver_ok"] = False
                res["driver_warn"] = f"当前驱动 {parts[1]} 低于 CUDA 12.8 要求，请升级至 NVIDIA 572+ 驱动"
                res["message"] = res["driver_warn"]
            elif major < 572:
                res["driver_ok"] = True
                res["driver_warn"] = f"当前驱动 {parts[1]} 建议升级至 572+ 以获得完整 CUDA 12.8 支持"
                res["message"] = f"{parts[0]} ({res['vram_total_gb']:.0f}GB) · 驱动 {parts[1]}"
            else:
                res["driver_ok"] = True
                res["message"] = f"{parts[0]} ({res['vram_total_gb']:.0f}GB) · 驱动 {parts[1]}"
    except Exception as exc:
        res["message"] = f"驱动读取提示: {exc}"
    return res


def get_host_memory_info() -> dict[str, float]:
    """Reads real physical RAM AND Windows total/available commit memory (RAM + PageFile)."""
    info = {
        "ram_total_gb": 0.0,
        "ram_avail_gb": 0.0,
        "commit_total_gb": 0.0,
        "commit_avail_gb": 0.0,
        "pagefile_gb": 0.0,
    }
    if os.name == "nt":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(stat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                info["ram_total_gb"] = round(stat.ullTotalPhys / (1024**3), 1)
                info["ram_avail_gb"] = round(stat.ullAvailPhys / (1024**3), 1)
                info["commit_total_gb"] = round(stat.ullTotalPageFile / (1024**3), 1)
                info["commit_avail_gb"] = round(stat.ullAvailPageFile / (1024**3), 1)
                info["pagefile_gb"] = round(max(0.0, (stat.ullTotalPageFile - stat.ullTotalPhys) / (1024**3)), 1)
                return info
        except Exception:
            pass
    else:
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            total = round((pages * page_size) / (1024**3), 1)
            info["ram_total_gb"] = total
            info["commit_total_gb"] = total
        except Exception:
            pass
    return info


def get_host_ram_gb() -> float:
    return get_host_memory_info()["ram_total_gb"]


def compute_vram_budget_flags(vram_total_gb: float, vram_policy: str) -> list[str]:
    """Computes exact --vram-budget and --qkv-chunk flags for RTX 30/40/50 6GB~32GB+ GPUs."""
    if vram_policy == "low_vram":
        return ["--vram-budget", "6gb", "--qkv-chunk", "auto"]
    if vram_total_gb <= 0:
        return ["--qkv-chunk", "auto"]
    if vram_total_gb <= 8.8:
        return ["--vram-budget", "6gb", "--qkv-chunk", "auto"]
    if vram_total_gb <= 13.0:
        return ["--vram-budget", "10gb", "--qkv-chunk", "auto"]
    if vram_total_gb <= 17.5:
        return ["--vram-budget", "14gb", "--qkv-chunk", "auto"]
    return ["--qkv-chunk", "auto"]


def list_windows_drives() -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = []
    if os.name == "nt":
        for letter in "CDEFGHIJ":
            root = Path(f"{letter}:\\")
            if root.exists():
                try:
                    usage = shutil.disk_usage(str(root))
                    drives.append({
                        "drive": f"{letter}:",
                        "default_dir": f"{letter}:\\Tela_Models",
                        "free_gb": round(usage.free / (1024**3), 1),
                        "total_gb": round(usage.total / (1024**3), 1),
                    })
                except OSError:
                    pass
    else:
        usage = shutil.disk_usage(str(ROOT_DIR))
        drives.append({
            "drive": "/",
            "default_dir": str(ROOT_DIR / "models"),
            "free_gb": round(usage.free / (1024**3), 1),
            "total_gb": round(usage.total / (1024**3), 1),
        })
    return drives


def get_tela_version() -> str:
    if not TELA_EXE.is_file():
        return ""
    try:
        proc = subprocess.run(
            [str(TELA_EXE), "--version"],
            cwd=str(BIN_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        m = re.search(r"tela\s+([0-9]+\.[0-9]+\.[0-9]+[^\s]*)", out, re.I)
        return m.group(1) if m else out[:40]
    except Exception:
        return ""


def run_tela_doctor(models_dir: str = "") -> dict[str, Any]:
    """Runs `tela doctor --json` and merges real Windows physical + commit memory stats."""
    mem = get_host_memory_info()
    info: dict[str, Any] = {
        "tela_exists": TELA_EXE.is_file(),
        "tela_version": get_tela_version(),
        "gpu_name": "未检测到 NVIDIA GPU",
        "gpu_cc": 0,
        "gpu_support": "unknown",
        "cc_supported": True,
        "is_blackwell": False,
        "recommended_precision": "int4",
        "vram_total_gb": 0.0,
        "vram_free_gb": 0.0,
        "cuda_driver_version": 0,
        "cuda_runtime_version": 0,
        "max_resident_blocks": {},
        "ram_total_gb": mem["ram_total_gb"],
        "ram_avail_gb": mem["ram_avail_gb"],
        "commit_total_gb": mem["commit_total_gb"],
        "commit_avail_gb": mem["commit_avail_gb"],
        "pagefile_gb": mem["pagefile_gb"],
        "vram_tier": "mid",
        "raw_output": "",
    }
    drv = inspect_nvidia_driver()
    if drv["has_gpu"]:
        info["gpu_name"] = drv["gpu_name"]
        info["vram_total_gb"] = drv["vram_total_gb"]

    if TELA_EXE.is_file() and check_cublas_installed():
        cmd = [str(TELA_EXE), "doctor", "--json"]
        if models_dir:
            cmd += ["--models", models_dir]
        env = dict(os.environ)
        env["NO_COLOR"] = "1"
        if models_dir:
            env["TELA_MODELS"] = models_dir
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(BIN_DIR),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=12,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            raw_out = (proc.stdout or "").strip()
            info["raw_output"] = raw_out or (proc.stderr or "").strip()
            # Parse JSON regardless of exit code (doctor returns 1 if models aren't found yet)
            s_idx = raw_out.find("{")
            e_idx = raw_out.rfind("}")
            if s_idx != -1 and e_idx > s_idx:
                data = json.loads(raw_out[s_idx : e_idx + 1])
                gpu = data.get("gpu") or {}
                host = data.get("host") or {}
                if gpu.get("name"):
                    info["gpu_name"] = str(gpu["name"])
                if gpu.get("cc") is not None:
                    info["gpu_cc"] = int(gpu["cc"])
                if gpu.get("support"):
                    info["gpu_support"] = str(gpu["support"])
                if gpu.get("vram_total_mb"):
                    info["vram_total_gb"] = round(float(gpu["vram_total_mb"]) / 1024.0, 1)
                if gpu.get("vram_free_mb"):
                    info["vram_free_gb"] = round(float(gpu["vram_free_mb"]) / 1024.0, 1)
                if gpu.get("driver_version"):
                    info["cuda_driver_version"] = int(gpu["driver_version"])
                if gpu.get("runtime_version"):
                    info["cuda_runtime_version"] = int(gpu["runtime_version"])
                if isinstance(gpu.get("max_resident_blocks"), dict):
                    info["max_resident_blocks"] = gpu["max_resident_blocks"]
                if host.get("ram_total_mb") and info["ram_total_gb"] <= 0:
                    info["ram_total_gb"] = round(float(host["ram_total_mb"]) / 1024.0, 1)
                if host.get("ram_avail_mb") and info["ram_avail_gb"] <= 0:
                    info["ram_avail_gb"] = round(float(host["ram_avail_mb"]) / 1024.0, 1)
        except Exception as exc:
            info["raw_output"] = f"doctor --json 调用异常: {exc}"

    cc = info["gpu_cc"]
    info["cc_supported"] = cc == 0 or cc >= 86
    info["is_blackwell"] = cc >= 120
    info["recommended_precision"] = "nvfp4" if cc >= 120 else "int4"

    total_vram = info["vram_total_gb"]
    if total_vram >= 20.0:
        info["vram_tier"] = "high"
    elif total_vram >= 11.5:
        info["vram_tier"] = "mid"
    elif total_vram > 0:
        info["vram_tier"] = "low"
    return info


# ==============================================================================
# Global Task Runner & Live Log Broadcaster (Single GPU Serial Queue)
# ==============================================================================
DEBUG_LOG_FILE = OUTPUT_DIR / "latest_debug.log"


class TaskManager:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.task_type = ""
        self.title = ""
        self.progress_text = ""
        self.last_result: dict[str, Any] | None = None
        self.last_error: str = ""
        self.proc: subprocess.Popen[str] | None = None
        self.cancel_flag = False
        self.history: deque[str] = deque(maxlen=2000)
        self.hud_lines: list[str] = []
        self.hud_status: str = ""
        self.subscribers: list[queue.Queue[dict[str, Any]]] = []

    def _broadcast(self, payload: dict[str, Any]) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass

    def update_hud(self, lines: list[str]) -> None:
        self.hud_lines = list(lines)
        for raw_ln in lines:
            plain = ANSI_RE.sub("", raw_ln).replace("▀", "").strip()
            if plain and any(k in plain for k in ("step ", "encode", "decode", "calibrate", "done ", "loading")):
                self.progress_text = plain[:140]
                break
        self._broadcast({"hud_lines": self.hud_lines})

    def update_hud_status(self, raw_line: str) -> None:
        self.hud_status = raw_line
        plain = ANSI_RE.sub("", raw_line).strip()
        if plain:
            self.progress_text = plain[:140]
        self._broadcast({"hud_status": self.hud_status})

    def log(self, msg: str, is_progress_cr: bool = False, preserve_ansi: bool = False) -> None:
        clean = ANSI_RE.sub("", msg).rstrip("\r\n")
        if not clean.strip():
            return
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        prefix = f"[{ts}] [进度] " if is_progress_cr else f"[{ts}] "
        line = f"{prefix}{clean}"
        self.history.append(line)
        self.progress_text = clean[:140]
        try:
            with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as lf:
                lf.write(line + "\n")
        except OSError:
            pass
        payload: dict[str, Any] = {"line": line}
        if preserve_ansi and "\x1b[" in msg:
            payload["ansi"] = f"{prefix}{msg.rstrip(chr(13) + chr(10))}"
        self._broadcast(payload)

    def start_task(self, task_type: str, title: str, target_fn, *args) -> None:
        with self.lock:
            if self.running:
                raise HTTPException(status_code=409, detail=f"当前正在执行任务：{self.title}，请等待完成或先点击停止。")
            self.running = True
            self.task_type = task_type
            self.title = title
            self.progress_text = "正在启动..."
            self.last_error = ""
            self.last_result = None
            self.cancel_flag = False
            self.history.clear()
            self.hud_lines = []
            self.hud_status = ""
            self._broadcast({"clear_hud": True})
            try:
                DEBUG_LOG_FILE.write_text(
                    f"=== Tela Studio v{STUDIO_VERSION} Debug Log ({datetime.datetime.now().isoformat()}) ===\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

        def wrapper() -> None:
            self.log(f"▶ 开始任务：{title} (类型={task_type})")
            self.log(f"[调试信息] Python={sys.executable} | 工作目录={ROOT_DIR}")
            try:
                res = target_fn(*args)
                if self.cancel_flag:
                    self.last_error = "任务已手动取消"
                    self.log("⏹ 任务已由用户手动取消。")
                else:
                    self.last_result = res or {"ok": True}
                    self.log(f"✅ 任务完成：{title}")
            except RuntimeError as exc:
                self.last_error = str(exc)
                self.log(f"❌ 任务未完成：{exc}")
            except Exception as exc:
                self.last_error = str(exc)
                self.log(f"❌ 程序内部异常：{exc}")
                for tb_line in traceback.format_exc().splitlines():
                    if tb_line.strip():
                        self.log(f"  [Traceback] {tb_line}")
            finally:
                with self.lock:
                    self.proc = None
                    self.running = False

        threading.Thread(target=wrapper, daemon=True).start()

    def run_cmd(
        self,
        cmd: list[str],
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        capture_tela_hud: bool = False,
    ) -> int:
        if self.cancel_flag:
            raise RuntimeError("任务已取消")
        work_cwd = cwd or BIN_DIR
        cmd_display = " ".join(f'"{c}"' if (" " in c and not c.startswith('"')) else c for c in cmd)
        self.log(f"[CMD] {cmd_display}")
        if env:
            env_summary = ", ".join(f"{k}={v}" for k, v in env.items() if v != "")
            if env_summary:
                self.log(f"[ENV] {env_summary}")

        merged_env = dict(os.environ)
        merged_env["PYTHONUNBUFFERED"] = "1"
        merged_env["PYTHONIOENCODING"] = "utf-8"
        merged_env["NO_COLOR"] = "1"
        merged_env["PIP_PROGRESS_BAR"] = "on"
        merged_env["TQDM_MININTERVAL"] = "1.0"
        if env:
            for k, v in env.items():
                if v == "":
                    merged_env.pop(k, None)
                else:
                    merged_env[k] = v

        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        if capture_tela_hud:
            proc = subprocess.Popen(
                cmd,
                cwd=str(work_cwd),
                env=merged_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=creationflags,
            )
            assert proc.stdout is not None
            stream = io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace", newline="")
        else:
            proc = subprocess.Popen(
                cmd,
                cwd=str(work_cwd),
                env=merged_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            assert proc.stdout is not None
            stream = proc.stdout
        with self.lock:
            self.proc = proc

        buf = ""
        last_cr_emit = 0.0
        in_hud = False
        hud_rows: list[str] = []
        hud_expected_rows = 0
        last_hud_emit = 0.0
        while True:
            ch = stream.read(1)
            if not ch:
                if hud_rows:
                    self.update_hud(hud_rows)
                    hud_rows = []
                if buf.strip():
                    self.log(buf, preserve_ansi=capture_tela_hud)
                break

            if capture_tela_hud:
                if ch == "\n":
                    line = buf
                    buf = ""
                    if HUD_HIDE_CURSOR in line:
                        in_hud = True
                        hud_rows = []
                        hud_expected_rows = 0
                        self.update_hud_status("")
                        line = line.replace(HUD_HIDE_CURSOR, "")
                    m_up = HUD_UP_RE.search(line)
                    if m_up:
                        if hud_rows:
                            self.update_hud(hud_rows)
                        in_hud = True
                        hud_expected_rows = int(m_up.group(1))
                        hud_rows = []
                        line = HUD_UP_RE.sub("", line).lstrip("\r")
                        if not line:
                            continue
                    has_show = HUD_SHOW_CURSOR in line
                    if has_show:
                        line = line.replace(HUD_SHOW_CURSOR, "")

                    if in_hud and (HUD_EL in line or "▀" in line):
                        row = line.replace(HUD_EL, "").rstrip("\r")
                        hud_rows.append(row)
                        now = time.monotonic()
                        if hud_expected_rows > 0:
                            if len(hud_rows) >= hud_expected_rows:
                                self.update_hud(hud_rows)
                                last_hud_emit = now
                        elif now - last_hud_emit >= 0.08:
                            self.update_hud(hud_rows)
                            last_hud_emit = now
                    else:
                        if in_hud:
                            if hud_rows:
                                self.update_hud(hud_rows)
                            in_hud = False
                        clean_chunk = line.replace(HUD_EL, "")
                        if clean_chunk.strip():
                            self.log(clean_chunk, preserve_ansi=True)

                    if has_show:
                        if hud_rows:
                            self.update_hud(hud_rows)
                        in_hud = False
                        self.update_hud_status("")
                elif ch == "\r":
                    m_up = HUD_UP_RE.search(buf)
                    if m_up:
                        if hud_rows:
                            self.update_hud(hud_rows)
                        in_hud = True
                        hud_expected_rows = int(m_up.group(1))
                        hud_rows = []
                        buf = ""
                    elif HUD_SHOW_CURSOR in buf:
                        if hud_rows:
                            self.update_hud(hud_rows)
                        in_hud = False
                        self.update_hud_status("")
                        buf = ""
                    elif not in_hud and HUD_EL in buf:
                        status_txt = buf.replace(HUD_EL, "")
                        self.update_hud_status(status_txt if status_txt.strip() else "")
                        buf = ""
                else:
                    buf += ch
                    if buf.endswith(HUD_HIDE_CURSOR):
                        in_hud = True
                        hud_rows = []
                        hud_expected_rows = 0
                        self.update_hud_status("")
                        buf = buf[: -len(HUD_HIDE_CURSOR)]
                    elif buf.endswith(HUD_SHOW_CURSOR):
                        if hud_rows:
                            self.update_hud(hud_rows)
                        in_hud = False
                        self.update_hud_status("")
                        buf = buf[: -len(HUD_SHOW_CURSOR)]
                    elif not in_hud and buf.endswith(HUD_EL):
                        status_txt = buf[: -len(HUD_EL)]
                        self.update_hud_status(status_txt if status_txt.strip() else "")
                        buf = ""
            else:
                if ch == "\n":
                    if buf.strip():
                        self.log(buf, is_progress_cr=False)
                    buf = ""
                elif ch == "\r":
                    now = time.monotonic()
                    if buf.strip() and (now - last_cr_emit >= 0.9 or "100%" in buf):
                        self.log(buf, is_progress_cr=True)
                        last_cr_emit = now
                    buf = ""
                else:
                    buf += ch

            if self.cancel_flag and proc.poll() is None:
                proc.terminate()
                break

        if capture_tela_hud and self.hud_lines:
            summary_parts = [ANSI_RE.sub("", ln).replace("▀", "").strip() for ln in self.hud_lines]
            summary_parts = [s for s in summary_parts if s]
            if summary_parts:
                try:
                    with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as lf:
                        lf.write("[TELA HUD SUMMARY]\n" + "\n".join(summary_parts) + "\n")
                except OSError:
                    pass

        rc = proc.wait()
        self.log(f"[EXIT] 子进程退出码: {rc}")
        with self.lock:
            self.proc = None
        return rc

    def last_tela_error(self) -> str:
        """Finds the actual `tela:` error line, ignoring `[tela:perf]` timing lines."""
        for line in reversed(self.history):
            if "[tela:perf]" in line:
                continue
            m = re.search(r"(?:^|\s)tela:\s*(.+)$", line)
            if m:
                return m.group(1).strip()
        return ""

    def cancel(self) -> None:
        self.cancel_flag = True
        with self.lock:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except Exception:
                    pass


TASKS = TaskManager()
app = FastAPI(title="Tela Studio", version=STUDIO_VERSION)
app.mount("/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")
app.mount("/static", StaticFiles(directory=str(STUDIO_DIR / "static")), name="static")


# ==============================================================================
# Media Probing, Frame/Size Grid & CLI Flag Resolution
# ==============================================================================
def probe_media_file(file_path: Path) -> dict[str, Any]:
    ffprobe = find_tool("ffprobe")
    res: dict[str, Any] = {
        "width": 0,
        "height": 0,
        "duration": 0.0,
        "fps": 24.0,
        "has_audio": False,
        "suggested_aspect": "9:16",
        "suggested_size": "736x1312",
    }
    if not ffprobe or not file_path.is_file():
        return res
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        data = json.loads(proc.stdout or "{}")
        for st in data.get("streams", []):
            ctype = st.get("codec_type")
            if ctype == "video" and res["width"] == 0:
                res["width"] = int(st.get("width") or 0)
                res["height"] = int(st.get("height") or 0)
                r_fps = st.get("r_frame_rate", "24/1")
                if "/" in r_fps:
                    num, den = r_fps.split("/", 1)
                    if float(den) > 0:
                        res["fps"] = round(float(num) / float(den), 2)
            elif ctype == "audio":
                res["has_audio"] = True
        dur = data.get("format", {}).get("duration")
        if dur:
            res["duration"] = round(float(dur), 2)

        w, h = res["width"], res["height"]
        if w > 0 and h > 0:
            ratio = w / h
            if ratio >= 1.55:
                res["suggested_aspect"] = "16:9"
                res["suggested_size"] = VIDEO_SIZE_MAP["0.98"]["16:9"]
            elif ratio >= 1.15:
                res["suggested_aspect"] = "4:3"
                res["suggested_size"] = VIDEO_SIZE_MAP["0.98"]["4:3"]
            elif ratio <= 0.65:
                res["suggested_aspect"] = "9:16"
                res["suggested_size"] = VIDEO_SIZE_MAP["0.98"]["9:16"]
            elif ratio <= 0.88:
                res["suggested_aspect"] = "3:4"
                res["suggested_size"] = VIDEO_SIZE_MAP["0.98"]["3:4"]
            else:
                res["suggested_aspect"] = "1:1"
                res["suggested_size"] = VIDEO_SIZE_MAP["0.98"]["1:1"]
    except Exception:
        pass
    return res


def align32(val: int) -> int:
    return max(256, int(round(val / 32.0)) * 32)


def seconds_to_h3_frames(sec: float) -> int:
    """Snaps any positive duration (including decimals like 2.5s) @ 24fps onto MiniMax-H3's nearest 17k+5 frame grid."""
    s = max(0.5, float(sec))
    k = max(1, int(round((s * 24.0 - 5.0) / 17.0)))
    return 17 * k + 5


def resolve_video_size(aspect: str, mp: str, fallback_size: str = "") -> str:
    """Resolves official aspect x MP (0.4/0.5/0.7/0.98/1.5/2.0) to exact 32-multiple WxH."""
    mp_key = (mp or "").strip().lower().replace("mp", "")
    asp_key = (aspect or "").strip()
    if mp_key in VIDEO_SIZE_MAP and asp_key in VIDEO_SIZE_MAP[mp_key]:
        return VIDEO_SIZE_MAP[mp_key][asp_key]
    if fallback_size and "x" in fallback_size.lower():
        try:
            ws, hs = fallback_size.lower().split("x", 1)
            return f"{align32(int(ws))}x{align32(int(hs))}"
        except Exception:
            pass
    return VIDEO_SIZE_MAP["0.98"]["16:9"]


def validate_knots_csv(raw_knots: str) -> str:
    """Validates strictly decreasing sigma knots in [0.0, 1.0] with >= 2 points."""
    cleaned = (raw_knots or "").strip()
    if not cleaned:
        return ""
    parts = [p.strip() for p in re.split(r"[\s,，]+", cleaned) if p.strip()]
    if len(parts) < 2:
        raise RuntimeError("手动 Sigmas (--knots) 至少需要 2 个递减数值（例如 1.0, 0.5, 0.0）。")
    vals: list[float] = []
    for p in parts:
        try:
            v = float(p)
        except ValueError as exc:
            raise RuntimeError(f"手动 Sigmas 包含无效数字：{p}") from exc
        if v < 0.0 or v > 1.0:
            raise RuntimeError(f"手动 Sigmas 数值必须在 [0, 1] 范围内，发现越界值：{v}")
        if vals and v >= vals[-1]:
            raise RuntimeError(f"手动 Sigmas 必须严格递减（{vals[-1]} 之后不能出现 {v}）。")
        vals.append(v)
    return ",".join(f"{v:g}" for v in vals)


def parse_extra_cli_args(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    try:
        tokens = shlex.split(raw.strip(), posix=False)
    except Exception:
        tokens = raw.strip().split()
    out: list[str] = []
    for tok in tokens:
        if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
            out.append(tok[1:-1])
        else:
            out.append(tok)
    return out


def resolve_auto_checkpoint_and_lora(
    models_dir: str,
    requested_ckpt: str,
    requested_lora: str,
    prefer_role: str,  # "ref2va" | "fl2va" | "image"
    gpu_cc: int = 0,
) -> tuple[str, str]:
    """Resolves 'auto' checkpoint/LoRA while 100% respecting any explicit user selection."""
    scan = scan_models_directory(Path(models_dir) if models_dir else None, gpu_cc=gpu_cc)
    dits = scan.get("available_dit", [])
    loras = scan.get("available_loras", [])

    if not requested_ckpt or requested_ckpt == "auto":
        if prefer_role == "fl2va":
            picked = next((d["filename"] for d in dits if d["role"] == "fl2va"), "")
            if not picked:
                picked = next((d["filename"] for d in dits if d["role"] != "image"), "")
        elif prefer_role == "ref2va":
            picked = next((d["filename"] for d in dits if d["role"] == "ref2va"), "")
            if not picked:
                picked = next((d["filename"] for d in dits if d["role"] != "image"), "")
        else:
            picked = next((d["filename"] for d in dits if d["role"] == "image"), "")
            if not picked and dits:
                picked = dits[0]["filename"]
        if not picked and dits:
            picked = dits[0]["filename"]
        final_ckpt = picked
    else:
        final_ckpt = requested_ckpt

    if not final_ckpt:
        raise RuntimeError("未检测到可用的 MiniMax-H3 主模型，请先在顶部『模型管家』下载或关联 ComfyUI 目录。")

    req_lora = (requested_lora or "auto").strip()
    if req_lora == "auto_lightx2v":
        matched = next((l["filename"] for l in loras if "fl2v_turbo_8step" in l["filename"].lower()), "")
        if not matched:
            matched = next((l["filename"] for l in loras if l["role"] == "fl2va"), "")
        final_lora = matched or "none"
    elif req_lora == "auto_pika":
        role_want = "fl2va" if "fl2va" in final_ckpt.lower() else "ref2va"
        matched = next(
            (l["filename"] for l in loras if "pika" in l["filename"].lower() and l["role"] == role_want),
            "",
        )
        if not matched:
            matched = next((l["filename"] for l in loras if l["role"] == role_want), "")
        final_lora = matched or "none"
    elif not req_lora or req_lora == "auto":
        ckpt_low = final_ckpt.lower()
        if "image" in ckpt_low:
            final_lora = "none"
        elif "fl2va" in ckpt_low:
            # Prefer LightX2V 8-step for FL2VA, fallback to any FL2VA LoRA
            matched = next((l["filename"] for l in loras if "fl2v_turbo_8step" in l["filename"].lower()), "")
            if not matched:
                matched = next((l["filename"] for l in loras if l["role"] == "fl2va"), "")
            final_lora = matched or "none"
        else:
            if prefer_role == "fl2va":
                final_lora = "none"
            else:
                matched = next((l["filename"] for l in loras if l["role"] == "ref2va"), "")
                final_lora = matched or "none"
    else:
        final_lora = req_lora

    return final_ckpt, final_lora


def _format_lora_spec(lora_file: str, strength: float, lora_mode: str, is_lowbit_ckpt: bool) -> str:
    s = max(0.0, min(2.0, float(strength if strength is not None else 1.0)))
    mode = (lora_mode or "auto").strip().lower()
    if mode == "branch" or (mode == "auto" and is_lowbit_ckpt):
        return f"{lora_file}:{s:g}:branch"
    if mode == "fold":
        return f"{lora_file}:{s:g}:fold"
    if mode == "ref":
        return f"{lora_file}:{s:g}:ref"
    return f"{lora_file}:{s:g}"


def select_quant_and_lora_flags(
    checkpoint: str,
    lora_file: str,
    vram_total_gb: float,
    vram_policy: str,
    *,
    gpu_cc: int = 0,
    text_int4: bool = False,
    dit_quant: str = "auto",
    attn_quant: str = "auto",
    vae_enc_quant: str = "auto",
    vae_dec_quant: str = "auto",
    cuda_graph: str = "auto",
    ref_vlm_drop: str = "auto",
    lora_strength: float = 1.0,
    lora_mode: str = "auto",
    lora2_file: str = "",
    lora2_strength: float = 1.0,
    dwd_adapter: str = "",
    steps: int = 0,
    sampler: str = "auto",
    cfg: float = 1.0,
    shift: str = "",
    knots: str = "",
    spark_mode: str = "auto",
    spark_tau: float | None = None,
    spark_warmup: float | None = None,
    spark_min_rows: int | None = None,
    spark_topk: float | None = None,
    step_cache: str = "off",
    step_cache_thresh: float | None = None,
    text_encoder: str = "",
    is_video: bool = True,
) -> list[str]:
    """Compiles verified Tela v0.4.x CLI flags (never emits deprecated v0.3 flags)."""
    flags: list[str] = []
    ckpt_low = checkpoint.lower()
    is_nvfp4 = "nvfp4" in ckpt_low
    is_int4 = "int4" in ckpt_low
    is_bf16 = "bf16" in ckpt_low
    is_lowbit = is_nvfp4 or is_int4

    # 1. DiT quantization (strict v0.4.x vocabulary: nvfp4|nvfp4a8|w4a8|int8|bf16)
    dq = (dit_quant or "auto").strip().lower()
    if dq in ("", "auto"):
        if is_nvfp4:
            dq = "nvfp4"
        elif is_int4:
            dq = "w4a8"
        elif is_bf16:
            dq = "bf16"
        else:
            dq = "int8"
    elif dq == "int4":
        dq = "w4a8"
    elif dq == "w4a4" and gpu_cc >= 90:
        dq = "nvfp4" if is_nvfp4 and gpu_cc >= 120 else "w4a8"
    flags += ["--quant", f"dit={dq}"]

    # 2. Video VAE quantization (strict v0.4.7: vae-video-enc=int8|fp16, vae-video-dec=int8|int4 [no int4 on sm_90+])
    veq = (vae_enc_quant or "auto").strip().lower()
    if veq == "fp16" or (veq == "auto" and vram_policy == "quality" and vram_total_gb >= 20.0):
        flags += ["--quant", "vae-video-enc=fp16"]
    elif veq == "int8":
        flags += ["--quant", "vae-video-enc=int8"]

    vdq = (vae_dec_quant or "auto").strip().lower()
    if vdq == "int4" and 0 < gpu_cc < 90:
        flags += ["--quant", "vae-video-dec=int4"]
    else:
        flags += ["--quant", "vae-video-dec=int8"]

    # 3. Attention, Text Encoder, CUDA Graph & Ref VLM Drop (v0.4.7)
    aq = (attn_quant or "auto").strip().lower()
    if aq in ("fp8", "int8"):
        flags += ["--quant", f"attn={aq}"]
    if text_int4:
        flags += ["--quant", "text=int4"]

    cg = (cuda_graph or "auto").strip().lower()
    if cg in ("on", "off"):
        flags += ["--cuda-graph", cg]

    rvd = (ref_vlm_drop or "auto").strip().lower()
    if rvd in ("on", "off"):
        flags += ["--ref-vlm-drop", rvd]

    if text_encoder and text_encoder.strip() not in ("", "auto"):
        flags += ["--text-encoder", text_encoder.strip()]

    flags += compute_vram_budget_flags(vram_total_gb, vram_policy)

    # 4. Spark sparse attention (must be explicit because --checkpoint skips presets/default.txt!)
    sm = (spark_mode or "auto").strip().lower()
    if is_video:
        if sm == "off":
            flags += ["--spark", "off"]
        elif sm == "on" or (sm == "auto" and vram_policy != "quality"):
            flags += ["--spark", "on"]
            if spark_tau is not None and float(spark_tau) > 0:
                flags += ["--spark-tau", f"{float(spark_tau):g}"]
            if spark_warmup is not None and 0.0 <= float(spark_warmup) <= 1.0:
                flags += ["--spark-warmup", f"{float(spark_warmup):g}"]
            if spark_min_rows is not None and int(spark_min_rows) > 0:
                flags += ["--spark-min-rows", str(int(spark_min_rows))]
            if spark_topk is not None and 0.0 < float(spark_topk) <= 1.0:
                flags += ["--spark-topk", f"{float(spark_topk):g}"]

    # 5. Step cache (TeaCache / Taylor / Reuse)
    sc = (step_cache or "off").strip().lower()
    if is_video and sc in ("tea", "taylor", "reuse", "reuse+tea"):
        flags += ["--step-cache", sc]
        if step_cache_thresh is not None and float(step_cache_thresh) > 0:
            flags += ["--step-cache-thresh", f"{float(step_cache_thresh):g}"]

    # 6. LoRAs & optional pi-H3 DWD adapter
    flags += ["--lora", "none"]
    lora_low = (lora_file or "none").strip().lower()
    if lora_file and lora_low not in ("none", ""):
        flags += ["--lora", _format_lora_spec(lora_file.strip(), lora_strength, lora_mode, is_lowbit)]
    if lora2_file and lora2_file.strip().lower() not in ("none", ""):
        flags += ["--lora", _format_lora_spec(lora2_file.strip(), lora2_strength, lora_mode, is_lowbit)]

    has_dwd = bool(dwd_adapter and dwd_adapter.strip().lower() not in ("", "none"))
    if has_dwd:
        flags += ["--dwd-adapter", dwd_adapter.strip()]

    # 7. Sampler, CFG, Shift, Knots / Steps
    valid_knots = validate_knots_csv(knots)
    samp = (sampler or "auto").strip().lower()
    if samp in ("", "auto"):
        if has_dwd or "pi_h3" in lora_low:
            samp = "piflow"
        elif valid_knots:
            samp = "lcm" if "pika" in lora_low else "euler"
        elif lora_low == "none":
            samp = "" if "image" in ckpt_low else "euler"
        elif "8step" in lora_low or "fl2v_turbo" in lora_low:
            samp = "euler"
        else:
            samp = ""

    if samp in ("lcm", "euler", "piflow"):
        flags += ["--sampler", samp]

    eff_cfg = float(cfg) if cfg is not None else 1.0
    if eff_cfg > 1.0:
        flags += ["--cfg", f"{eff_cfg:g}"]
    elif samp == "euler" or lora_low == "none" or "8step" in lora_low:
        flags += ["--cfg", "1.0"]

    eff_shift = (shift or "").strip()
    if not eff_shift and ("8step" in lora_low or "fl2v_turbo" in lora_low) and not valid_knots:
        eff_shift = "6/3"
    if eff_shift:
        flags += ["--shift", eff_shift]

    if valid_knots:
        flags += ["--knots", valid_knots]
    elif steps and int(steps) > 0:
        flags += ["--steps", str(int(steps))]
    else:
        if has_dwd or "4step" in lora_low or "pi_h3" in lora_low:
            flags += ["--steps", "4"]
        elif "8step" in lora_low or "fl2v_turbo" in lora_low:
            flags += ["--steps", "8"]
        elif lora_low == "none" and "image" not in ckpt_low:
            flags += ["--steps", "25"]

    return flags


def should_auto_window(vram_total_gb: float, width: int, height: int, seconds: float) -> bool:
    """Real VRAM-aware single-pass threshold (no arbitrary 10s hard cutoff)."""
    mp_val = (max(256, width) * max(256, height)) / 1_000_000.0
    mp_sec = mp_val * max(1.0, seconds)
    if vram_total_gb >= 28.0:
        return seconds > 20.0 or mp_sec > 14.5
    if vram_total_gb >= 20.0:
        return seconds > 15.0 or mp_sec > 10.0
    if vram_total_gb >= 14.0:
        return seconds > 10.0 or mp_sec > 6.5
    return seconds > 6.0 or mp_sec > 3.8


# ==============================================================================
# ComfyUI High-Value Parameter Extractor (API JSON + UI Workflow JSON)
# ==============================================================================
def _snap_aspect(raw_aspect: str) -> str:
    low = (raw_aspect or "").lower()
    for asp in ("16:9", "9:16", "4:3", "3:4", "1:1"):
        if asp in low:
            return asp
    return "16:9"


def _snap_mp(raw_mp: float) -> str:
    choices = [0.4, 0.5, 0.7, 0.98, 1.5, 2.0]
    best = min(choices, key=lambda c: abs(c - raw_mp))
    return f"{best:g}"


def _parse_comfy_workflow_json(raw_json: str, models_dir: str = "", gpu_cc: int = 0) -> dict[str, Any]:
    """Extracts ONLY quality-impacting H3 parameters from a ComfyUI API or UI workflow JSON.
    Ignores second-pass latent upscaling, tiny preview VAE (taeh3), VHS muxers, and UI glue nodes.
    """
    try:
        doc = json.loads(raw_json)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"JSON 格式无效，请确认粘贴了完整的 ComfyUI 工作流 JSON：{exc}") from exc

    if not isinstance(doc, dict):
        raise HTTPException(status_code=400, detail="ComfyUI JSON 根节点必须是对象")

    # Normalize BOTH API-format {id: {class_type, inputs, _meta}} AND UI-format {nodes: [...]}
    nodes: dict[str, dict[str, Any]] = {}
    if isinstance(doc.get("nodes"), list):
        for n in doc["nodes"]:
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id", len(nodes)))
            ctype = str(n.get("type") or "")
            wvals = n.get("widgets_values") if isinstance(n.get("widgets_values"), list) else []
            title = str(n.get("title") or ctype)
            inputs: dict[str, Any] = {}
            # Map common UI widget positions to semantic keys
            if ctype == "ManualSigmas" and wvals:
                inputs["sigmas"] = wvals[0]
            elif ctype == "BlockSparseAttention" and len(wvals) >= 5:
                inputs["selection"] = wvals[0]
                inputs["selection.tau"] = wvals[1]
                inputs["start_percent"] = wvals[2]
                inputs["end_percent"] = wvals[3]
                if len(wvals) >= 6:
                    inputs["min_tokens"] = wvals[5]
            elif ctype == "KSamplerSelect" and wvals:
                inputs["sampler_name"] = wvals[0]
            elif ctype == "UNETLoader" and wvals:
                inputs["unet_name"] = wvals[0]
            elif ctype == "CLIPLoader" and wvals:
                inputs["clip_name"] = wvals[0]
            elif ctype in ("LoraLoader", "LoraLoaderModelOnly") and len(wvals) >= 2:
                inputs["lora_name"] = wvals[0]
                inputs["strength_model"] = wvals[1]
            elif ctype == "ResolutionSelector" and len(wvals) >= 2:
                inputs["aspect_ratio"] = wvals[0]
                inputs["megapixels"] = wvals[1]
            elif ctype in ("PrimitiveFloat", "PrimitiveInt") and wvals:
                inputs["value"] = wvals[0]
            elif ctype == "RandomNoise" and wvals:
                inputs["noise_seed"] = wvals[0]
            elif ctype in ("PrimitiveStringMultiline", "CLIPTextEncode") and wvals:
                inputs["value"] = wvals[0]
            elif ctype in ("ModelSamplingAuraFlow", "ModelSamplingSD3") and wvals:
                inputs["shift"] = wvals[0]
            elif ctype == "CFGGuider" and wvals:
                inputs["cfg"] = wvals[0]
            nodes[nid] = {"class_type": ctype, "inputs": inputs, "_meta": {"title": title}}
    else:
        for nid, node in doc.items():
            if isinstance(node, dict) and node.get("class_type"):
                nodes[str(nid)] = node

    if not nodes:
        raise HTTPException(status_code=400, detail="未在 JSON 中识别到有效的 ComfyUI 节点。")

    extracted: dict[str, Any] = {
        "prefer_role": "fl2va",
        "lora": "none",
        "lora_strength": 1.0,
        "sampler": "euler",
        "steps": 15,
        "cfg": 1.0,
        "shift": "",
        "knots": "",
        "spark_mode": "on",
        "spark_tau": None,
        "spark_warmup": None,
        "spark_min_rows": None,
        "step_cache": "off",
        "step_cache_thresh": 0.15,
        "aspect": "16:9",
        "mp": "0.5",
        "seconds": 15,
        "text_encoder": "",
        "seed": -1,
    }
    highlights: list[dict[str, str]] = []
    mapped_notes: list[str] = []
    ignored_notes: list[str] = []
    suggested_name = "导入的 ComfyUI 配方"
    extracted_prompt = ""

    scan = scan_models_directory(Path(models_dir) if models_dir else None, gpu_cc=gpu_cc)
    installed_tes = {t["filename"].lower(): t["filename"] for t in scan.get("available_text_encoders", [])}
    installed_loras = {l["filename"].lower(): l["filename"] for l in scan.get("available_loras", [])}

    def _resolve_scalar(val: Any) -> Any:
        if isinstance(val, list) and len(val) >= 1 and str(val[0]) in nodes:
            src = nodes[str(val[0])]
            s_in = src.get("inputs") or {}
            if "value" in s_in:
                return _resolve_scalar(s_in["value"])
            if "values.a" in s_in:
                return _resolve_scalar(s_in["values.a"])
        return val

    # 1. ManualSigmas (pick primary first-pass starting >= 0.90; ignore 2nd-pass denoise sigmas!)
    sigma_candidates: list[tuple[float, str, str]] = []
    for nid, n in nodes.items():
        if n.get("class_type") == "ManualSigmas":
            raw_s = str((n.get("inputs") or {}).get("sigmas") or "").strip()
            title = str((n.get("_meta") or {}).get("title") or f"节点#{nid}")
            try:
                norm_s = validate_knots_csv(raw_s)
                first_v = float(norm_s.split(",")[0])
                sigma_candidates.append((first_v, norm_s, title))
            except Exception:
                pass
    if sigma_candidates:
        sigma_candidates.sort(key=lambda x: x[0], reverse=True)
        top_first, top_knots, top_title = sigma_candidates[0]
        extracted["knots"] = top_knots
        extracted["steps"] = len(top_knots.split(",")) - 1
        if top_title and top_title != "ManualSigmas":
            suggested_name = top_title.replace("{", "(").replace("}", ")")
        highlights.append({
            "key": "手动 Sigmas (--knots)",
            "value": f"{extracted['steps']} 步渐进曲线 ({top_knots[:42]}{'...' if len(top_knots) > 42 else ''})",
        })
        for fval, _, tname in sigma_candidates[1:]:
            ignored_notes.append(f"已忽略二采/重绘曲线「{tname}」(起始 σ={fval:g}，Tela 单次直出无需二采)")

    # 2. BlockSparseAttention -> Spark params
    for nid, n in nodes.items():
        if n.get("class_type") == "BlockSparseAttention":
            inp = n.get("inputs") or {}
            tau = inp.get("selection.tau")
            warmup = inp.get("start_percent")
            min_tok = inp.get("min_tokens")
            extracted["spark_mode"] = "on"
            if tau is not None:
                extracted["spark_tau"] = float(tau)
            if warmup is not None:
                extracted["spark_warmup"] = float(warmup)
            if min_tok is not None:
                extracted["spark_min_rows"] = int(min_tok)
            highlights.append({
                "key": "Spark 稀疏注意力",
                "value": f"开启 · tau={extracted['spark_tau']} · warmup={extracted['spark_warmup']} · min_rows={extracted['spark_min_rows']}",
            })
            break

    # 3. Sampler & Guider (BasicGuider vs CFGGuider)
    for nid, n in nodes.items():
        ct = n.get("class_type")
        inp = n.get("inputs") or {}
        if ct == "KSamplerSelect":
            raw_samp = str(inp.get("sampler_name") or "").lower()
            if raw_samp in ("lcm", "euler", "piflow"):
                extracted["sampler"] = raw_samp
                highlights.append({"key": "采样器", "value": raw_samp})
            elif raw_samp:
                extracted["sampler"] = "euler"
                mapped_notes.append(f"采样器 `{raw_samp}` 已自动映射为 Tela 原生 `euler`（配合同款 Sigmas 曲线还原节奏）")
                highlights.append({"key": "采样器 (已映射)", "value": f"{raw_samp} -> euler"})
        elif ct == "BasicGuider":
            extracted["cfg"] = 1.0
            highlights.append({"key": "CFG 引导", "value": "1.0 (无负面引导，单次前向)"})
        elif ct == "CFGGuider":
            cval = _resolve_scalar(inp.get("cfg"))
            if isinstance(cval, (int, float)):
                extracted["cfg"] = round(float(cval), 2)
                highlights.append({"key": "CFG 引导", "value": f"{extracted['cfg']}"})
        elif ct in ("ModelSamplingAuraFlow", "ModelSamplingSD3"):
            sval = _resolve_scalar(inp.get("shift"))
            if isinstance(sval, (int, float)):
                extracted["shift"] = f"{float(sval):g}"
                highlights.append({"key": "Shift 偏移", "value": extracted["shift"]})

    # 4. UNETLoader & LoRA & CLIPLoader
    for nid, n in nodes.items():
        ct = n.get("class_type")
        inp = n.get("inputs") or {}
        if ct == "UNETLoader":
            uname = str(inp.get("unet_name") or "")
            ulow = uname.lower()
            if "ref2va" in ulow or "singularity" in ulow:
                extracted["prefer_role"] = "ref2va"
            elif "image" in ulow:
                extracted["prefer_role"] = "image"
            else:
                extracted["prefer_role"] = "fl2va"
            if "fp8" in ulow:
                mapped_notes.append(
                    f"工作流主模型 `{Path(uname).name}` 为 FP8 格式，已自动映射为本机同系列 {extracted['prefer_role'].upper()} 模型 (NVFP4/INT4/INT8)"
                )
            highlights.append({"key": "底座路线", "value": extracted["prefer_role"].upper()})
        elif ct in ("LoraLoader", "LoraLoaderModelOnly"):
            lname = Path(str(inp.get("lora_name") or "")).name
            lstr = inp.get("strength_model", 1.0)
            if lname:
                if lname.lower() in installed_loras:
                    extracted["lora"] = installed_loras[lname.lower()]
                else:
                    extracted["lora"] = "auto"
                    mapped_notes.append(f"工作流引用 LoRA `{lname}` 本机未安装，已设为自动匹配")
                try:
                    extracted["lora_strength"] = round(float(lstr), 2)
                except Exception:
                    pass
                highlights.append({"key": "加速 LoRA", "value": f"{lname} (强度 {extracted['lora_strength']})"})
        elif ct == "CLIPLoader":
            cname = Path(str(inp.get("clip_name") or "")).name
            if cname:
                if cname.lower() in installed_tes:
                    extracted["text_encoder"] = installed_tes[cname.lower()]
                    highlights.append({"key": "文本编码器", "value": f"{cname} (本机已就绪)"})
                else:
                    extracted["text_encoder"] = ""
                    mapped_notes.append(f"工作流使用了 `{cname}`，本机暂未安装该变体，将使用默认 Qwen3-VL 编码器")

    # 5. Resolution, Duration, Seed & optional Prompt
    for nid, n in nodes.items():
        ct = n.get("class_type")
        inp = n.get("inputs") or {}
        title = str((n.get("_meta") or {}).get("title") or "")
        if ct == "ResolutionSelector":
            asp = _snap_aspect(str(inp.get("aspect_ratio") or "16:9"))
            try:
                mp_val = float(inp.get("megapixels") or 0.5)
            except Exception:
                mp_val = 0.5
            snapped_mp = _snap_mp(mp_val)
            extracted["aspect"] = asp
            extracted["mp"] = snapped_mp
            highlights.append({
                "key": "推荐画幅与像素",
                "value": f"{asp} · {snapped_mp} MP ({resolve_video_size(asp, snapped_mp)})",
            })
        elif ct == "MiniMaxH3ReferenceToVideo":
            len_val = _resolve_scalar(inp.get("length"))
            if isinstance(len_val, (int, float)):
                # If linked from PrimitiveFloat seconds, len_val is seconds (<= 180); if frames, divide by 24
                sec_est = int(round(len_val)) if len_val <= 180 else int(round(len_val / 24.0))
                if sec_est >= 2:
                    extracted["seconds"] = sec_est
                    highlights.append({"key": "推荐时长", "value": f"{sec_est} 秒 ({seconds_to_h3_frames(sec_est)} 帧)"})
        elif ct == "PrimitiveFloat" and ("时长" in title or "sec" in title.lower() or "duration" in title.lower()):
            v = inp.get("value")
            if isinstance(v, (int, float)) and 1 <= v <= 300:
                extracted["seconds"] = int(round(v))
        elif ct == "RandomNoise":
            sv = inp.get("noise_seed")
            if isinstance(sv, int):
                extracted["seed"] = sv
        elif ct == "PrimitiveStringMultiline" and not extracted_prompt:
            val = str(inp.get("value") or "").strip()
            if len(val) > 10:
                extracted_prompt = val

        # Record cleanly skipped non-Tela ComfyUI nodes
        if ct in ("ModelPreviewOverrideKJ", "ModelAttentionBackend", "VHS_VideoCombine", "LatentUpscale", "LatentUpscaleBy"):
            ignored_notes.append(f"已忽略 ComfyUI 专属节点 `{ct}` ({title})")
        elif "忽略" in ct or "Reroute" in ct:
            pass

    if not any(h["key"].startswith("加速 LoRA") for h in highlights):
        highlights.append({"key": "加速 LoRA", "value": "无 LoRA (原生满血去噪)"})

    return {
        "ok": True,
        "suggested_name": suggested_name,
        "params": extracted,
        "extracted_prompt": extracted_prompt,
        "highlights": highlights,
        "mapped": mapped_notes,
        "ignored": ignored_notes[:8],
    }


# ==============================================================================
# API Request Models
# ==============================================================================
class ComfySetupReq(BaseModel):
    path: str


class NewbieSetupReq(BaseModel):
    path: str


class DownloadBundleReq(BaseModel):
    path: str = ""
    precision: str = "auto"  # auto | nvfp4 | int4 | int8
    playstyles: list[str] = ["swap"]  # swap | image | video


class DownloadReq(BaseModel):
    model_ids: list[str]


class QuantizeReq(BaseModel):
    src_checkpoint: str
    format: str = "int4"  # int4 | nvfp4
    dst_filename: str = ""


class SettingsReq(BaseModel):
    models_dir: str | None = None
    vram_policy: str | None = None
    text_int4: bool | None = None
    user_ui_mode: str | None = None
    llm_api_base: str | None = None
    llm_api_key: str | None = None
    clear_llm_key: bool = False
    llm_model: str | None = None
    llm_auto_analyze: bool | None = None


class LlmTestReq(BaseModel):
    llm_api_base: str = ""
    llm_api_key: str = ""
    llm_model: str = ""


class LlmModelsReq(BaseModel):
    llm_api_base: str = ""
    llm_api_key: str = ""


class AnalyzeMediaReq(BaseModel):
    role_image: str = ""
    guide_video: str = ""


class AiWritePromptReq(BaseModel):
    mode: str = "image"  # image | video_standard | video_multiref | video_fl2va
    images: list[str] = []
    frame_role: str = ""
    other_refs: list[str] = []
    user_text: str = ""


class PolishPromptReq(BaseModel):
    mode: str  # image | video_base | video_multiref | video_fl2va | swap
    raw_text: str
    has_ref_image: bool = False
    blur_mode: str = "none"
    keep_bg: bool = True
    char_type: str = "realistic"
    prompt_style: str = "concise"
    is_turnaround: bool = False
    extra_ref_count: int = 0
    target_desc: str = ""


class ComfyParseReq(BaseModel):
    raw_json: str


class SaveRecipeReq(BaseModel):
    id: str = ""
    name: str
    desc: str = ""
    badge: str = "已保存配方"
    source: str = "custom"
    params: dict[str, Any]


class ImageGenReq(BaseModel):
    checkpoint: str = "auto"
    lora: str = "none"
    lora_strength: float = 1.0
    lora_mode: str = "auto"
    lora2: str = ""
    lora2_strength: float = 1.0
    image_vae: str = "auto"  # auto | off | <filename>
    text_encoder: str = ""
    dit_quant: str = "auto"
    attn_quant: str = "auto"
    cuda_graph: str = "auto"
    prompt: str
    prompt_neg: str = ""
    keep_raw_prompt: bool = False
    aspect: str = "9:16"
    megapixels: str = "4mp"
    ref_image: str = ""
    ref_images: list[str] = []
    sampler: str = "auto"
    steps: int = 0
    cfg: float = 1.0
    shift: str = ""
    knots: str = ""
    seed: int = -1
    extra_args: str = ""


class VideoGenReq(BaseModel):
    checkpoint: str = "auto"
    lora: str = "auto"
    lora_strength: float = 1.0
    lora_mode: str = "auto"
    lora2: str = ""
    lora2_strength: float = 1.0
    dwd_adapter: str = ""
    text_encoder: str = ""
    dit_quant: str = "auto"
    attn_quant: str = "auto"
    vae_enc_quant: str = "auto"
    vae_dec_quant: str = "auto"
    cuda_graph: str = "auto"
    ref_vlm_drop: str = "auto"
    crf: int = 16
    pix_fmt: str = "yuv420p"
    prompt: str
    prompt_neg: str = ""
    keep_raw_prompt: bool = False
    video_submode: str = "standard"  # standard | multiref | fl2va
    ref_image: str = ""
    ref_items: list[str] = []
    first_frame: str = ""
    last_frame: str = ""
    audio_file: str = ""
    aspect: str = "16:9"
    mp: str = "0.98"
    size: str = ""  # Optional fallback; aspect + mp takes priority when valid
    seconds: float = 5.0
    sampler: str = "auto"
    steps: int = 0
    cfg: float = 1.0
    shift: str = ""
    knots: str = ""
    spark_mode: str = "auto"  # auto | on | off
    spark_tau: float | None = None
    spark_warmup: float | None = None
    spark_min_rows: int | None = None
    spark_topk: float | None = None
    step_cache: str = "off"  # off | tea | taylor | reuse | reuse+tea
    step_cache_thresh: float | None = None
    window_mode: str = "auto"  # auto | off | manual
    window_frames: int = 141
    window_overlap: int = 39
    window_blend: str = "auto"  # auto | pin | average
    window_rope: str = "local"  # local | global
    audio_mode: str = "generate"  # generate | forced | custom_file | none
    seed: int = -1
    extra_args: str = ""


class SwapGenReq(BaseModel):
    checkpoint: str = "auto"
    lora: str = "auto"
    lora_strength: float = 1.0
    lora_mode: str = "auto"
    lora2: str = ""
    lora2_strength: float = 1.0
    text_encoder: str = ""
    dit_quant: str = "auto"
    attn_quant: str = "auto"
    vae_enc_quant: str = "auto"
    vae_dec_quant: str = "auto"
    cuda_graph: str = "auto"
    ref_vlm_drop: str = "auto"
    crf: int = 16
    pix_fmt: str = "yuv420p"
    use_codecopsd: bool = False
    ref_tokens: str = "full"  # full | codec | pcrg
    ref_mask: str = ""
    role_image: str
    extra_ref_images: list[str] = []
    guide_video: str
    role_desc: str = ""
    target_desc: str = ""
    custom_prompt: str = ""
    prompt_neg: str = ""
    char_type: str = "realistic"
    prompt_style: str = "concise"
    is_turnaround: bool = False
    keep_bg: bool = True
    blur_mode: str = "none"  # none | head_only | full_body
    guide_mp: str = "auto"
    duration_mode: str = "preview_5s"  # preview_5s | full
    start_sec: float = 4.0
    aspect: str = "auto"
    mp: str = "0.98"
    size: str = "auto"
    sampler: str = "auto"
    steps: int = 0
    cfg: float = 1.0
    shift: str = ""
    knots: str = ""
    spark_mode: str = "auto"
    spark_tau: float | None = None
    spark_warmup: float | None = None
    spark_min_rows: int | None = None
    step_cache: str = "off"
    step_cache_thresh: float | None = None
    window_mode: str = "auto"
    window_frames: int = 141
    window_overlap: int = 39
    window_blend: str = "auto"
    window_rope: str = "local"
    audio_mode: str = "auto"
    seed: int = 1489
    extra_args: str = ""


class DeleteGalleryReq(BaseModel):
    kind: str
    name: str


# ==============================================================================
# Core Routes: Status, Tasks, Logs, Recipes, Settings
# ==============================================================================
@app.get("/", response_class=HTMLResponse)
def index_page() -> FileResponse:
    return FileResponse(STUDIO_DIR / "static" / "index.html")


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    cfg = load_config()
    models_path = Path(cfg["models_dir"]) if cfg.get("models_dir") else None
    cuda_info = check_cuda_runtime_details()
    drv_info = inspect_nvidia_driver()
    ffmpeg_path = find_tool("ffmpeg")
    ffprobe_path = find_tool("ffprobe")
    doctor = run_tela_doctor(cfg.get("models_dir", ""))
    scan = scan_models_directory(models_path, gpu_cc=doctor.get("gpu_cc", 0))
    # Never leak API key plaintext unnecessarily while indicating configured status
    safe_cfg = dict(cfg)
    safe_cfg["has_llm_key"] = bool((cfg.get("llm_api_key") or "").strip())
    safe_cfg["llm_api_key"] = ""
    return {
        "version": STUDIO_VERSION,
        "config": safe_cfg,
        "llm_enabled": _llm_configured(cfg),
        "video_size_map": VIDEO_SIZE_MAP,
        "image_size_map": {f"{a}|{m}": sz for (a, m), sz in IMAGE_SIZE_MAP.items()},
        "env": {
            "root_dir": str(ROOT_DIR),
            "ram_total_gb": doctor["ram_total_gb"],
            "ram_avail_gb": doctor["ram_avail_gb"],
            "commit_total_gb": doctor["commit_total_gb"],
            "commit_avail_gb": doctor["commit_avail_gb"],
            "pagefile_gb": doctor["pagefile_gb"],
            "tela_exe_ok": TELA_EXE.is_file(),
            "cublas_ok": cuda_info["ok"],
            "cuda_missing_dlls": cuda_info["missing_dlls"],
            "driver": drv_info,
            "ffmpeg_ok": bool(ffmpeg_path and ffprobe_path),
            "ffmpeg_path": ffmpeg_path,
            "doctor": doctor,
            "drives": list_windows_drives(),
        },
        "models": scan,
        "task": {
            "running": TASKS.running,
            "task_type": TASKS.task_type,
            "title": TASKS.title,
            "progress_text": TASKS.progress_text,
            "last_error": TASKS.last_error,
            "last_result": TASKS.last_result,
        },
    }


@app.get("/api/task")
def api_task_state() -> dict[str, Any]:
    return {
        "running": TASKS.running,
        "task_type": TASKS.task_type,
        "title": TASKS.title,
        "progress_text": TASKS.progress_text,
        "last_error": TASKS.last_error,
        "last_result": TASKS.last_result,
    }


@app.post("/api/task/cancel")
def api_task_cancel() -> dict[str, Any]:
    TASKS.cancel()
    return {"ok": True}


@app.get("/api/logs/full")
def api_logs_full() -> dict[str, Any]:
    return {"lines": list(TASKS.history), "log_file": str(DEBUG_LOG_FILE)}


@app.get("/api/logs/stream")
async def api_logs_stream() -> StreamingResponse:
    q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=500)
    for old_line in list(TASKS.history):
        try:
            q.put_nowait({"line": old_line})
        except queue.Full:
            break
    if TASKS.hud_lines:
        try:
            q.put_nowait({"hud_lines": list(TASKS.hud_lines)})
        except queue.Full:
            pass
    if TASKS.hud_status:
        try:
            q.put_nowait({"hud_status": TASKS.hud_status})
        except queue.Full:
            pass
    TASKS.subscribers.append(q)

    async def event_gen():
        try:
            while True:
                try:
                    ev = q.get_nowait()
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    yield ": ping\n\n"
                    await asyncio.sleep(0.15)
        finally:
            if q in TASKS.subscribers:
                TASKS.subscribers.remove(q)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/recipes")
def api_list_recipes() -> dict[str, Any]:
    return {"recipes": BUILTIN_RECIPES + load_user_recipes()}


@app.post("/api/recipes")
def api_save_recipe(req: SaveRecipeReq) -> dict[str, Any]:
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写配方名称")
    knots_raw = str(req.params.get("knots") or "").strip()
    if knots_raw:
        try:
            req.params["knots"] = validate_knots_csv(knots_raw)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    user_list = load_user_recipes()
    rid = req.id.strip() or f"custom_{int(time.time() * 1000)}"
    if any(b["id"] == rid for b in BUILTIN_RECIPES):
        rid = f"custom_{int(time.time() * 1000)}"
    entry = {
        "id": rid,
        "name": name,
        "builtin": False,
        "badge": req.badge.strip() or "已保存配方",
        "source": req.source or "custom",
        "desc": req.desc.strip() or "用户自定义/工作流导入采样配方",
        "saved_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "params": req.params,
    }
    user_list = [r for r in user_list if r.get("id") != rid]
    user_list.insert(0, entry)
    save_user_recipes(user_list)
    return {"ok": True, "recipe": entry, "recipes": BUILTIN_RECIPES + user_list}


@app.delete("/api/recipes/{recipe_id}")
def api_delete_recipe(recipe_id: str) -> dict[str, Any]:
    if any(b["id"] == recipe_id for b in BUILTIN_RECIPES):
        raise HTTPException(status_code=400, detail="内置官方配方不可删除")
    user_list = load_user_recipes()
    new_list = [r for r in user_list if r.get("id") != recipe_id]
    save_user_recipes(new_list)
    return {"ok": True, "recipes": BUILTIN_RECIPES + new_list}


@app.post("/api/recipes/parse-comfy")
def api_parse_comfy_recipe(req: ComfyParseReq) -> dict[str, Any]:
    cfg = load_config()
    doc = run_tela_doctor(cfg.get("models_dir", ""))
    return _parse_comfy_workflow_json(req.raw_json, cfg.get("models_dir", ""), gpu_cc=doc.get("gpu_cc", 0))


@app.post("/api/pick-folder")
def api_pick_folder() -> dict[str, str]:
    if os.name != "nt":
        return {"path": ""}
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$f.Description = '请选择文件夹'; "
        "$f.ShowNewFolderButton = $true; "
        "if ($f.ShowDialog() -eq 'OK') { [Console]::Out.Write($f.SelectedPath) }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Sta", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return {"path": (proc.stdout or "").strip()}
    except Exception:
        return {"path": ""}


def _resolve_comfy_models_dir(raw_path: str) -> Path:
    p = Path(raw_path.strip().strip('"'))
    if (p / "diffusion_models").is_dir() or (p / "vae").is_dir() or p.name.lower() == "models":
        return p
    if (p / "models").is_dir():
        return p / "models"
    if (p / "ComfyUI" / "models").is_dir():
        return p / "ComfyUI" / "models"
    return p


@app.post("/api/setup-comfyui")
def api_setup_comfyui(req: ComfySetupReq) -> dict[str, Any]:
    if not req.path.strip():
        raise HTTPException(status_code=400, detail="请先选择或输入 ComfyUI 目录路径")
    models_dir = _resolve_comfy_models_dir(req.path)
    if not models_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"找不到目录：{models_dir}")

    for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
        (models_dir / sub).mkdir(parents=True, exist_ok=True)

    linked = flatten_subfolders_with_hardlinks(models_dir)
    set_persistent_env_models(str(models_dir))
    cfg = load_config()
    cfg["onboarding_done"] = True
    cfg["user_mode"] = "comfyui"
    cfg["models_dir"] = str(models_dir)
    save_config(cfg)
    inject_nvidia_cuda_paths()
    doc = run_tela_doctor(str(models_dir))

    return {
        "ok": True,
        "models_dir": str(models_dir),
        "linked_count": len(linked),
        "linked_files": linked[:20],
        "scan": scan_models_directory(models_dir, gpu_cc=doc.get("gpu_cc", 0)),
    }


@app.post("/api/setup-newbie")
def api_setup_newbie(req: NewbieSetupReq) -> dict[str, Any]:
    raw = req.path.strip().strip('"')
    if not raw:
        raise HTTPException(status_code=400, detail="请选择模型存放文件夹路径")
    models_dir = Path(raw)
    try:
        for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
            (models_dir / sub).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法创建目录 {models_dir}：{exc}") from exc

    set_persistent_env_models(str(models_dir))
    cfg = load_config()
    cfg["onboarding_done"] = True
    cfg["user_mode"] = "newbie"
    cfg["models_dir"] = str(models_dir)
    save_config(cfg)
    doc = run_tela_doctor(str(models_dir))
    return {
        "ok": True,
        "models_dir": str(models_dir),
        "scan": scan_models_directory(models_dir, gpu_cc=doc.get("gpu_cc", 0)),
    }


@app.post("/api/settings")
def api_save_settings(req: SettingsReq) -> dict[str, Any]:
    cfg = load_config()
    if req.models_dir is not None and req.models_dir.strip():
        mdir = _resolve_comfy_models_dir(req.models_dir)
        for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
            (mdir / sub).mkdir(parents=True, exist_ok=True)
        flatten_subfolders_with_hardlinks(mdir)
        set_persistent_env_models(str(mdir))
        cfg["models_dir"] = str(mdir)
    if req.vram_policy is not None:
        cfg["vram_policy"] = req.vram_policy
    if req.text_int4 is not None:
        cfg["text_int4"] = bool(req.text_int4)
    if req.user_ui_mode in ("beginner", "pro"):
        cfg["user_ui_mode"] = req.user_ui_mode
    if req.llm_api_base is not None:
        cfg["llm_api_base"] = req.llm_api_base.strip()
    if req.clear_llm_key:
        cfg["llm_api_key"] = ""
    elif req.llm_api_key is not None and req.llm_api_key.strip():
        cfg["llm_api_key"] = req.llm_api_key.strip()
    if req.llm_model is not None:
        cfg["llm_model"] = req.llm_model.strip()
    if req.llm_auto_analyze is not None:
        cfg["llm_auto_analyze"] = bool(req.llm_auto_analyze)
    save_config(cfg)
    return {"ok": True, "config": cfg}


# ==============================================================================
# Environment Auto-Fixers (Official CUDA 12 pip/PATH + Portable FFmpeg)
# ==============================================================================
def _local_ai_search_roots() -> list[Path]:
    roots: list[Path] = []
    for p in (
        os.environ.get("CONDA_PREFIX", ""),
        str(Path(sys.executable).resolve().parent),
        r"C:\AIGC",
        r"D:\AIGC",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
        os.path.join(os.environ.get("USERPROFILE", ""), "anaconda3"),
        os.path.join(os.environ.get("USERPROFILE", ""), "miniconda3"),
        r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA",
    ):
        if p and Path(p).is_dir():
            roots.append(Path(p))
    return roots


def _try_borrow_ffmpeg_from_paths(extra_roots: list[Path]) -> bool:
    if os.name != "nt":
        return bool(find_tool("ffmpeg") and find_tool("ffprobe"))
    for tool_stem in ("ffmpeg", "ffprobe"):
        if not find_tool(tool_stem):
            exe = f"{tool_stem}.exe"
            for r in extra_roots:
                if r and r.is_dir():
                    try:
                        found_exes = list(r.rglob(exe))
                    except OSError:
                        found_exes = []
                    if found_exes:
                        shutil.copy2(str(found_exes[0]), str(BIN_DIR / exe))
                        break
    return bool(find_tool("ffmpeg") and find_tool("ffprobe"))


def _worker_fix_cublas() -> dict[str, Any]:
    details = check_cuda_runtime_details()
    if details["ok"]:
        TASKS.log("✓ CUDA 12 核心运行库 (cudart / cublas / cublasLt) 已就绪！")
        return {"ok": True, "source": "already_installed"}

    missing = details["missing_dlls"]
    pkgs: list[str] = []
    if "cudart64_12.dll" in missing:
        pkgs.append("nvidia-cuda-runtime-cu12")
    if "cublas64_12.dll" in missing or "cublasLt64_12.dll" in missing:
        pkgs.append("nvidia-cublas-cu12")

    TASKS.log(f"⬇ 正在通过 pip 安装 NVIDIA 官方 CUDA 12 运行库包 ({', '.join(pkgs)})...")
    rc = TASKS.run_cmd([
        sys.executable,
        "-m",
        "pip",
        "install",
        "--only-binary=:all:",
        *pkgs,
        "-i",
        "https://pypi.tuna.tsinghua.edu.cn/simple",
    ])
    if rc != 0:
        TASKS.log("清华源响应超时，切换官方 PyPI 源重试...")
        rc = TASKS.run_cmd([
            sys.executable,
            "-m",
            "pip",
            "install",
            "--only-binary=:all:",
            *pkgs,
        ])
    if rc != 0:
        raise RuntimeError("自动安装 CUDA 12 运行库失败，请检查网络连接或手动安装 NVIDIA CUDA Toolkit 12。")

    importlib.invalidate_caches()
    injected = inject_nvidia_cuda_paths()
    if not check_cuda_runtime_details()["ok"]:
        raise RuntimeError("安装已完成但仍未检测到 CUDA 12 DLL，请重启程序后重试。")

    TASKS.log(f"✓ CUDA 12 运行库已就位：{', '.join(str(p) for p in injected)}")
    return {"ok": True, "packages": pkgs, "paths": [str(p) for p in injected]}


@app.post("/api/fix-cublas")
def api_fix_cublas() -> dict[str, Any]:
    TASKS.start_task("env_fix", "自动补齐 CUDA 12 运行库", _worker_fix_cublas)
    return {"ok": True}


def _download_file_stream(url: str, dst: Path, label: str) -> bool:
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        with requests.get(url, stream=True, timeout=30) as resp:
            if not resp.ok:
                return False
            total_bytes = int(resp.headers.get("content-length") or 0)
            done_bytes = 0
            last_report_mb = -5
            with open(tmp, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 512):
                    if TASKS.cancel_flag:
                        raise RuntimeError("任务已取消")
                    if not chunk:
                        continue
                    f.write(chunk)
                    done_bytes += len(chunk)
                    done_mb = int(done_bytes / (1024 * 1024))
                    if done_mb - last_report_mb >= 10:
                        last_report_mb = done_mb
                        if total_bytes > 0:
                            TASKS.log(f"  → 正在下载 {label}: {done_mb} MB / {total_bytes // (1024 * 1024)} MB")
                        else:
                            TASKS.log(f"  → 正在下载 {label}: {done_mb} MB")
        if tmp.is_file() and tmp.stat().st_size > 10 * 1024 * 1024:
            if dst.exists():
                dst.unlink()
            tmp.replace(dst)
            return True
    except RuntimeError:
        raise
    except Exception as exc:
        TASKS.log(f"  ⚠ 镜像直连提示 ({label}): {exc}")
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return False


def _worker_fix_ffmpeg() -> dict[str, Any]:
    if find_tool("ffmpeg") and find_tool("ffprobe"):
        TASKS.log("✓ FFmpeg 与 FFprobe 音视频组件已就绪！")
        return {"ok": True}

    if _try_borrow_ffmpeg_from_paths(_local_ai_search_roots()):
        TASKS.log("✓ 已从本机现有环境自动关联 FFmpeg 与 FFprobe！")
        return {"ok": True}

    if os.name == "nt":
        TASKS.log("⬇ 正在通过 HF-Mirror 拉取免安装绿色版 FFmpeg 与 FFprobe...")
        for exe_name in ("ffmpeg.exe", "ffprobe.exe"):
            stem = exe_name.replace(".exe", "")
            if find_tool(stem):
                continue
            mirror_url = f"https://hf-mirror.com/lj1995/VoiceConversionWebUI/resolve/main/{exe_name}"
            if _download_file_stream(mirror_url, BIN_DIR / exe_name, exe_name):
                TASKS.log(f"  ✓ 组件已就位：{BIN_DIR / exe_name}")

    if find_tool("ffmpeg") and find_tool("ffprobe"):
        return {"ok": True}

    TASKS.log("尝试调用 winget 兜底安装 FFmpeg ...")
    rc = TASKS.run_cmd([
        "winget",
        "install",
        "--id",
        "Gyan.FFmpeg",
        "-e",
        "--accept-source-agreements",
        "--accept-package-agreements",
    ])
    refresh_windows_path()
    if rc != 0 and not (find_tool("ffmpeg") and find_tool("ffprobe")):
        raise RuntimeError("自动配置 FFmpeg 未成功，请检查网络连接后重试。")
    TASKS.log(f"✓ FFmpeg 安装就绪：{find_tool('ffmpeg')}")
    return {"ok": True}


@app.post("/api/fix-ffmpeg")
def api_fix_ffmpeg() -> dict[str, Any]:
    TASKS.start_task("env_fix", "自动配置免安装 FFmpeg", _worker_fix_ffmpeg)
    return {"ok": True}


def _worker_fix_all_env() -> dict[str, Any]:
    _worker_fix_cublas()
    _worker_fix_ffmpeg()
    return {"ok": True}


@app.post("/api/fix-all-env")
def api_fix_all_env() -> dict[str, Any]:
    TASKS.start_task("env_fix", "一键自动补齐 CUDA 12 运行库与 FFmpeg", _worker_fix_all_env)
    return {"ok": True}


# ==============================================================================
# Smart Dual-Source Model Downloader + Header Completeness Verification
# ==============================================================================
def _ensure_download_sdks() -> None:
    missing: list[str] = []
    for mod, pkg in (("modelscope", "modelscope"), ("huggingface_hub", "huggingface_hub")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        TASKS.log(f"正在通过清华镜像准备下载引擎 ({', '.join(missing)}) ...")
        rc = TASKS.run_cmd([
            sys.executable,
            "-m",
            "pip",
            "install",
            "-U",
            *missing,
            "-i",
            "https://pypi.tuna.tsinghua.edu.cn/simple",
        ])
        if rc != 0:
            raise RuntimeError("安装下载组件失败，请检查网络连接。")


def _is_valid_downloaded_model(file_path: Path, category: str, gpu_cc: int = 0) -> bool:
    if not file_path.is_file() or file_path.stat().st_size < 5 * 1024 * 1024:
        return False
    if category == "diffusion_models":
        return bool(inspect_safetensors_header(file_path, gpu_cc=gpu_cc).get("valid"))
    if category == "text_encoders":
        return bool(inspect_text_encoder_header(file_path).get("valid"))
    hdr, _ = _read_safetensors_header(file_path)
    return hdr is not None


def _worker_download_models(model_ids: list[str], models_dir: Path, gpu_cc: int = 0) -> dict[str, Any]:
    if not check_cuda_runtime_details()["ok"]:
        TASKS.log("▶ [前置自检 1/2] 检测到缺少 CUDA 12 运行库，正在自动补齐...")
        _worker_fix_cublas()
    if not (find_tool("ffmpeg") and find_tool("ffprobe")):
        TASKS.log("▶ [前置自检 2/2] 检测到缺少 FFmpeg，正在自动配齐...")
        _worker_fix_ffmpeg()
    if not model_ids:
        TASKS.log("✓ 所选模型已全部齐备！")
        return {"ok": True, "completed": []}
    _ensure_download_sdks()
    catalog_by_id = {m["id"]: m for m in MODEL_CATALOG}
    targets = [catalog_by_id[mid] for mid in model_ids if mid in catalog_by_id]
    if not targets:
        raise RuntimeError("未选择有效的模型项")

    total = len(targets)
    completed: list[str] = []
    tmp_dl = models_dir / "_studio_dl_tmp"

    for idx, item in enumerate(targets, start=1):
        if TASKS.cancel_flag:
            break
        cat_dir = models_dir / item["category"]
        cat_dir.mkdir(parents=True, exist_ok=True)
        final_dst = cat_dir / item["filename"]

        if _is_valid_downloaded_model(final_dst, item["category"], gpu_cc=gpu_cc):
            TASKS.log(f"[{idx}/{total}] ✓ 校验完整，自动跳过：{item['name']} ({item['filename']})")
            completed.append(item["filename"])
            continue
        elif final_dst.is_file():
            TASKS.log(f"[{idx}/{total}] ⚠ 检测到不完整残缺文件，将重新下载：{item['filename']}")

        TASKS.log(f"[{idx}/{total}] ⬇ 准备下载：{item['name']} (约 {item['size_gb']} GB)")
        downloaded_ok = False

        # Priority 1: ModelScope Domestic Aliyun CDN
        if item.get("ms_repo") and item.get("ms_path"):
            TASKS.log(f"  → 优先连接阿里云 ModelScope 源：{item['ms_repo']} ...")
            ms_script = (
                "import sys, traceback, logging\n"
                "logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')\n"
                "try:\n"
                "    from modelscope.hub.file_download import model_file_download\n"
                "    p = model_file_download(model_id=sys.argv[1], file_path=sys.argv[2], local_dir=sys.argv[3])\n"
                "    print('MS_DOWNLOADED_PATH=' + str(p), flush=True)\n"
                "except Exception:\n"
                "    traceback.print_exc()\n"
                "    sys.exit(1)"
            )
            stage_dir = models_dir if "/" in item["ms_path"] else cat_dir
            rc = TASKS.run_cmd([
                sys.executable, "-u", "-c", ms_script, item["ms_repo"], item["ms_path"], str(stage_dir)
            ])
            cand_in_stage = stage_dir / item["ms_path"]
            if rc == 0 and _is_valid_downloaded_model(final_dst, item["category"], gpu_cc=gpu_cc):
                downloaded_ok = True
            elif rc == 0 and _is_valid_downloaded_model(cand_in_stage, item["category"], gpu_cc=gpu_cc):
                shutil.move(str(cand_in_stage), str(final_dst))
                downloaded_ok = True
            else:
                TASKS.log("  ⚠ ModelScope 源未完成，切换至 HF-Mirror 国内镜像源兜底...")

        # Priority 2: HF-Mirror with HF_HUB_DISABLE_XET=1
        if not downloaded_ok and item.get("hf_repo") and item.get("hf_path"):
            TASKS.log(f"  → 连接 HF-Mirror 镜像高速直连：{item['hf_repo']} ...")
            tmp_dl.mkdir(parents=True, exist_ok=True)
            hf_script = (
                "import os, sys, traceback\n"
                "os.environ['HF_HUB_DISABLE_XET'] = '1'\n"
                "os.environ['HF_ENDPOINT'] = 'https://hf-mirror.com'\n"
                "try:\n"
                "    from huggingface_hub import hf_hub_download\n"
                "    p = hf_hub_download(repo_id=sys.argv[1], filename=sys.argv[2], local_dir=sys.argv[3])\n"
                "    print('HF_DOWNLOADED_PATH=' + str(p), flush=True)\n"
                "except Exception:\n"
                "    traceback.print_exc()\n"
                "    sys.exit(1)"
            )
            rc = TASKS.run_cmd(
                [sys.executable, "-u", "-c", hf_script, item["hf_repo"], item["hf_path"], str(tmp_dl)],
                env={"HF_HUB_DISABLE_XET": "1", "HF_ENDPOINT": "https://hf-mirror.com"},
            )
            staged_file = tmp_dl / item["hf_path"]
            if rc == 0 and _is_valid_downloaded_model(staged_file, item["category"], gpu_cc=gpu_cc):
                if final_dst.exists():
                    final_dst.unlink(missing_ok=True)
                shutil.move(str(staged_file), str(final_dst))
                downloaded_ok = _is_valid_downloaded_model(final_dst, item["category"], gpu_cc=gpu_cc)

        if not downloaded_ok:
            raise RuntimeError(f"下载失败或文件校验未通过：{item['name']} ({item['filename']})，支持重新点击断点续传。")

        TASKS.log(f"  ✓ 下载并校验就位：{final_dst}")
        completed.append(item["filename"])

    # Clean up temporary HF cache only after the whole batch finishes successfully
    if not TASKS.cancel_flag and tmp_dl.is_dir():
        shutil.rmtree(str(tmp_dl), ignore_errors=True)
    flatten_subfolders_with_hardlinks(models_dir)
    return {"ok": True, "completed": completed}


@app.post("/api/download-models")
def api_download_models(req: DownloadReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先完成模型存放目录设置")
    mdir = Path(cfg["models_dir"])
    doc = run_tela_doctor(str(mdir))
    TASKS.start_task(
        "download",
        f"环境自检 + 智能双源下载 ({len(req.model_ids)} 项模型)",
        _worker_download_models,
        req.model_ids,
        mdir,
        doc.get("gpu_cc", 0),
    )
    return {"ok": True}


@app.post("/api/download-bundle")
def api_download_bundle(req: DownloadBundleReq) -> dict[str, Any]:
    cfg = load_config()
    raw = req.path.strip().strip('"') or cfg.get("models_dir", "")
    if not raw:
        raise HTTPException(status_code=400, detail="请先选择模型存放目录")
    models_dir = Path(raw)
    try:
        for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
            (models_dir / sub).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法创建目录 {models_dir}：{exc}") from exc

    set_persistent_env_models(str(models_dir))
    cfg["onboarding_done"] = True
    cfg["models_dir"] = str(models_dir)
    save_config(cfg)

    doc = run_tela_doctor(str(models_dir))
    gpu_cc = doc.get("gpu_cc", 0)
    prec = req.precision
    if prec == "auto":
        prec = doc.get("recommended_precision", "int4")

    target_ids = build_bundle_model_ids(prec, req.playstyles, gpu_cc=gpu_cc)
    scan = scan_models_directory(models_dir, gpu_cc=gpu_cc)
    installed_map = {c["id"]: c["installed"] for c in scan["catalog"]}
    missing_ids = [mid for mid in target_ids if not installed_map.get(mid, False)]

    TASKS.start_task(
        "download",
        f"一键配齐 ({prec.upper()} · {len(missing_ids)} 项待下载)",
        _worker_download_models,
        missing_ids,
        models_dir,
        gpu_cc,
    )
    return {"ok": True, "models_dir": str(models_dir), "precision": prec, "queued_models": len(missing_ids), "model_ids": missing_ids}


# ==============================================================================
# Local INT4 / NVFP4 Quantizer
# ==============================================================================
def _auto_quant_dst_name(src_ckpt: str, fmt: str) -> str:
    stem = Path(src_ckpt).stem
    stem = re.sub(r"[_-]?(int8|bf16|convrot|pruned)$", "", stem, flags=re.I)
    return f"{stem}-local-{fmt}.safetensors"


def _worker_quantize(models_dir: Path, src_ckpt: str, fmt: str, dst_name: str) -> dict[str, Any]:
    src_path = models_dir / "diffusion_models" / src_ckpt
    if not src_path.is_file():
        raise RuntimeError(f"找不到源模型：{src_path}")
    qfmt = "nvfp4" if fmt.lower().strip() == "nvfp4" else "int4"
    final_name = (dst_name or "").strip() or _auto_quant_dst_name(src_ckpt, qfmt)
    if not final_name.endswith(".safetensors"):
        final_name += ".safetensors"
    dst_path = models_dir / "diffusion_models" / final_name
    cmd = [
        str(TELA_EXE),
        "quantize",
        "--models",
        str(models_dir),
        "--in",
        str(src_path),
        "--format",
        qfmt,
        "-o",
        str(dst_path),
    ]
    TASKS.log(f"执行本机 {qfmt.upper()} 权重压制：{src_ckpt} -> {final_name}")
    rc = TASKS.run_cmd(cmd)
    if rc != 0 or not dst_path.is_file():
        raise RuntimeError(f"本机压制 {qfmt.upper()} 未成功：{TASKS.last_tela_error() or '请查看实时日志'}")
    return {"ok": True, "output_model": final_name, "format": qfmt}


@app.post("/api/quantize")
@app.post("/api/quantize-int4")
def api_quantize(req: QuantizeReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="尚未配置模型目录")
    qfmt = "nvfp4" if (req.format or "").lower().strip() == "nvfp4" else "int4"
    doc = run_tela_doctor(cfg["models_dir"])
    if qfmt == "nvfp4" and doc["gpu_cc"] > 0 and doc["gpu_cc"] < 120:
        raise HTTPException(status_code=400, detail=f"NVFP4 仅支持 RTX 50 系 (sm_120+)，当前显卡为 sm_{doc['gpu_cc']}，请选择 INT4。")
    dst_name = req.dst_filename.strip() or _auto_quant_dst_name(req.src_checkpoint, qfmt)
    TASKS.start_task(
        "quantize",
        f"本机压制 {qfmt.upper()} 权重 ({dst_name})",
        _worker_quantize,
        Path(cfg["models_dir"]),
        req.src_checkpoint,
        qfmt,
        dst_name,
    )
    return {"ok": True, "dst_filename": dst_name}


# ==============================================================================
# File Upload, Output Sidecar Metadata, Gallery & LLM Assistants
# ==============================================================================
@app.post("/api/upload")
async def api_upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    ext = Path(file.filename or "upload.bin").suffix.lower()
    if ext == ".aac":
        raise HTTPException(status_code=400, detail="Tela 暂不支持裸 .aac 音频文件，请转换为 .wav / .mp3 / .m4a / .flac / .ogg 后上传。")
    safe_stem = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5-]", "_", Path(file.filename or "media").stem)[:40]
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    out_name = f"{ts}_{safe_stem}{ext}"
    dst = OUTPUT_DIR / "uploads" / out_name
    content = await file.read()
    dst.write_bytes(content)
    if ext in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        media_type = "video"
        meta = probe_media_file(dst)
    elif ext in (".wav", ".mp3", ".m4a", ".flac", ".ogg"):
        media_type = "audio"
        meta = probe_media_file(dst)
    else:
        media_type = "image"
        meta = {}
    return {
        "ok": True,
        "path": str(dst),
        "url": f"/outputs/uploads/{out_name}",
        "filename": out_name,
        "orig_name": file.filename or out_name,
        "media_type": media_type,
        "meta": meta,
    }


def _write_output_meta(out_path: Path, payload: dict[str, Any]) -> None:
    try:
        meta_path = out_path.with_suffix(".meta.json")
        meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


@app.get("/api/gallery")
def api_gallery() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for folder, kind in (("swaps", "swap"), ("videos", "video"), ("images", "image")):
        d = OUTPUT_DIR / folder
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if p.suffix.lower() not in (".png", ".jpg", ".webp", ".mp4"):
                continue
            if p.name.endswith("_orig_ref.mp4"):
                continue
            orig_pair = d / f"{p.stem}_orig_ref.mp4"
            meta_file = p.with_suffix(".meta.json")
            meta_obj: dict[str, Any] = {}
            if meta_file.is_file():
                try:
                    meta_obj = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    meta_obj = {}
            items.append({
                "kind": kind,
                "name": p.name,
                "path": str(p),
                "url": f"/outputs/{folder}/{p.name}",
                "orig_url": f"/outputs/{folder}/{orig_pair.name}" if orig_pair.is_file() else "",
                "mtime": p.stat().st_mtime,
                "time_str": datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M"),
                "size_mb": round(p.stat().st_size / (1024**2), 2),
                "meta": meta_obj,
            })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return {"items": items[:40]}


@app.post("/api/gallery/delete")
def api_gallery_delete(req: DeleteGalleryReq) -> dict[str, Any]:
    folder_map = {"swap": "swaps", "video": "videos", "image": "images"}
    folder = folder_map.get(req.kind)
    if not folder:
        raise HTTPException(status_code=400, detail="无效的作品类型")
    name = req.name.strip()
    if not name or "/" in name or "\\" in name or ".." in name or Path(name).name != name:
        raise HTTPException(status_code=400, detail="无效的文件名")
    base_dir = (OUTPUT_DIR / folder).resolve()
    target = (base_dir / name).resolve()
    if target.parent != base_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="找不到指定作品文件")
    deleted: list[str] = []
    try:
        target.unlink()
        deleted.append(target.name)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"删除文件失败：{exc}") from exc
    meta_sidecar = target.with_suffix(".meta.json")
    if meta_sidecar.is_file():
        meta_sidecar.unlink(missing_ok=True)
    if req.kind == "swap":
        orig_pair = (base_dir / f"{target.stem}_orig_ref.mp4").resolve()
        if orig_pair.parent == base_dir and orig_pair.is_file():
            orig_pair.unlink(missing_ok=True)
            deleted.append(orig_pair.name)
    return {"ok": True, "deleted": deleted}


@app.post("/api/open-folder")
def api_open_folder() -> dict[str, Any]:
    if os.name == "nt":
        subprocess.Popen(["explorer", str(OUTPUT_DIR)])
    return {"ok": True, "path": str(OUTPUT_DIR)}


def _llm_is_local(base_url: str) -> bool:
    try:
        host = (urlparse(base_url.strip()).hostname or "").lower()
    except Exception:
        return False
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local")


def _llm_configured(cfg: dict[str, Any]) -> bool:
    base = (cfg.get("llm_api_base") or "").strip()
    key = (cfg.get("llm_api_key") or "").strip()
    return bool(base) and (bool(key) or _llm_is_local(base))


def _llm_chat_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url.endswith("/chat/completions"):
        url = url + "/chat/completions"
    return url


def _llm_models_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if not url.endswith("/models"):
        url = url + "/models"
    return url


def _llm_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    k = api_key.strip()
    if k:
        headers["Authorization"] = f"Bearer {k}"
    return headers


def _extract_llm_content(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") == "text"]
        return "\n".join(parts).strip()
    return ""


def _parse_llm_json(raw: str) -> dict[str, Any]:
    txt = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S | re.I).strip()
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.S | re.I)
    if m_fence:
        txt = m_fence.group(1).strip()
    else:
        s_idx = txt.find("{")
        e_idx = txt.rfind("}")
        if s_idx != -1 and e_idx > s_idx:
            txt = txt[s_idx : e_idx + 1]
    obj = json.loads(txt)
    if not isinstance(obj, dict):
        raise ValueError("JSON root is not an object")
    return obj


def _ensure_upload_path(raw_path: str) -> Path:
    """Allows uploaded media as well as outputs/images|videos|swaps for seamless cross-panel handoff."""
    p = Path(raw_path.strip()).resolve()
    allowed_roots = [
        (OUTPUT_DIR / "uploads").resolve(),
        (OUTPUT_DIR / "images").resolve(),
        (OUTPUT_DIR / "videos").resolve(),
        (OUTPUT_DIR / "swaps").resolve(),
    ]
    if not any(_is_within(p, r) for r in allowed_roots):
        raise HTTPException(status_code=400, detail="仅支持当前工作台已上传或已生成的素材文件")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="找不到指定的素材文件，请重新上传")
    return p


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _image_to_data_uri(img_path: Path, max_side: int = 1024) -> str:
    ffmpeg = find_tool("ffmpeg")
    ext = img_path.suffix.lower()
    need_resize = bool(ffmpeg) and (img_path.stat().st_size > 900_000 or ext not in (".jpg", ".jpeg", ".png", ".webp"))
    if need_resize:
        tmp_jpg = OUTPUT_DIR / "cache" / f"_vlm_{os.getpid()}_{int(time.time() * 1000)}.jpg"
        try:
            proc = subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error", "-i", str(img_path),
                    "-vf", f"scale='if(gt(iw,ih),min({max_side},iw),-2)':'if(gt(iw,ih),-2,min({max_side},ih))'",
                    "-q:v", "4", "-frames:v", "1", str(tmp_jpg),
                ],
                capture_output=True,
                timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0 and tmp_jpg.is_file() and tmp_jpg.stat().st_size > 0:
                return "data:image/jpeg;base64," + base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
        except Exception:
            pass
        finally:
            tmp_jpg.unlink(missing_ok=True)
    mime = mimetypes.guess_type(str(img_path))[0] or "image/jpeg"
    if not mime.startswith("image/"):
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(img_path.read_bytes()).decode("ascii")


def _video_frames_to_data_uri(video_path: Path) -> str:
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise HTTPException(status_code=400, detail="抽取视频画面需要 FFmpeg，请先在顶部『模型管家』一键配置。")
    meta = probe_media_file(video_path)
    width, height = int(meta.get("width") or 0), int(meta.get("height") or 0)
    cell_w, cell_h = (288, 512) if height > width else (512, 288)
    full_dur = float(meta.get("duration") or 0.0)
    stamps = [max(0.0, full_dur * r) for r in (0.2, 0.5, 0.8)] if full_dur > 1.5 else [0.0]
    inputs: list[str] = []
    for ts in stamps:
        inputs += ["-ss", f"{ts:.2f}", "-i", str(video_path)]
    fit = f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    graph = "".join(f"[{i}:v]{fit}[f{i}];" for i in range(len(stamps)))
    graph += "".join(f"[f{i}]" for i in range(len(stamps))) + f"hstack=inputs={len(stamps)}"
    tmp_jpg = OUTPUT_DIR / "cache" / f"_vlm_{os.getpid()}_{int(time.time() * 1000)}.jpg"
    try:
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", graph, "-q:v", "4", "-frames:v", "1", str(tmp_jpg)],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if proc.returncode != 0 or not tmp_jpg.is_file() or tmp_jpg.stat().st_size == 0:
            raise HTTPException(status_code=500, detail="从原视频抽取画面失败，请确认视频文件完整。")
        return "data:image/jpeg;base64," + base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
    finally:
        tmp_jpg.unlink(missing_ok=True)


_VISION_MODEL_HINT = "请到右上角『设置』换成支持看图的模型（如 qwen-vl-max、glm-4.5v、gpt-4o-mini）。"


def _vision_error(resp: requests.Response, model_name: str) -> HTTPException:
    snippet = resp.text[:200].strip()
    if resp.status_code in (400, 404, 422):
        return HTTPException(
            status_code=400,
            detail=f"当前模型「{model_name}」不支持看图或名称有误。{_VISION_MODEL_HINT}（返回 {resp.status_code}：{snippet}）",
        )
    return HTTPException(status_code=502, detail=f"视觉模型返回错误 ({resp.status_code})：{snippet}")


@app.post("/api/llm/test")
def api_llm_test(req: LlmTestReq) -> dict[str, Any]:
    cfg = load_config()
    base = (req.llm_api_base or cfg.get("llm_api_base") or "").strip()
    key = (req.llm_api_key if req.llm_api_key != "" else (cfg.get("llm_api_key") or "")).strip()
    model = (req.llm_model or cfg.get("llm_model") or "").strip()
    if not base:
        raise HTTPException(status_code=400, detail="请先填写接口地址（Base URL）")
    if not key and not _llm_is_local(base):
        raise HTTPException(status_code=400, detail="请填写 API Key（本地 Ollama / LM Studio 可留空）")
    if not model:
        raise HTTPException(status_code=400, detail="请先填写模型名称")

    t0 = time.monotonic()
    try:
        resp = requests.post(
            _llm_chat_url(base),
            headers=_llm_headers(key),
            json={"model": model, "messages": [{"role": "user", "content": "Reply with OK only."}], "max_tokens": 64, "temperature": 0},
            timeout=30,
        )
    except requests.exceptions.Timeout as exc:
        raise HTTPException(status_code=504, detail="连接超时（30秒），请检查网络或接口地址。") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"无法连接到接口：{exc}") from exc

    latency_ms = int((time.monotonic() - t0) * 1000)
    if resp.status_code == 401:
        raise HTTPException(status_code=502, detail="鉴权失败 (401)：API Key 无效或已过期。")
    if resp.status_code == 404:
        raise HTTPException(status_code=502, detail="路径或模型不存在 (404)：请检查 Base URL 和模型名。")
    if not resp.ok:
        raise HTTPException(status_code=502, detail=f"接口返回错误 ({resp.status_code})：{resp.text[:200].strip()}")
    try:
        data = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail="接口返回的不是有效 JSON。") from exc
    return {"ok": True, "model": data.get("model") or model, "reply": _extract_llm_content(data)[:60], "latency_ms": latency_ms}


@app.post("/api/llm/models")
def api_llm_models(req: LlmModelsReq) -> dict[str, Any]:
    cfg = load_config()
    base = (req.llm_api_base or cfg.get("llm_api_base") or "").strip()
    key = (req.llm_api_key if req.llm_api_key != "" else (cfg.get("llm_api_key") or "")).strip()
    if not base:
        raise HTTPException(status_code=400, detail="请先填写接口地址（Base URL）")
    if not key and not _llm_is_local(base):
        raise HTTPException(status_code=400, detail="请先填写 API Key")
    try:
        resp = requests.get(_llm_models_url(base), headers=_llm_headers(key), timeout=15)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取模型列表失败：{exc}") from exc
    if not resp.ok:
        raise HTTPException(status_code=502, detail=f"该服务商不支持拉取模型列表 ({resp.status_code})，请手动填写模型名称。")
    try:
        data = resp.json()
        raw_items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        ids = {str(m.get("id") or m.get("name") or "").strip() for m in raw_items if isinstance(m, dict)}
        models = sorted(i for i in ids if i)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"解析模型列表失败：{exc}") from exc
    return {"ok": True, "models": models[:300]}


@app.post("/api/analyze-media")
def api_analyze_media(req: AnalyzeMediaReq) -> dict[str, Any]:
    cfg = load_config()
    if not _llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未配置大模型接口，请到右上角『设置』填写支持看图的模型。")
    model_name = (cfg.get("llm_model") or "").strip()
    has_role = bool(req.role_image.strip())
    has_video = bool(req.guide_video.strip())
    if not model_name:
        raise HTTPException(status_code=400, detail="请先在『设置』填写模型名称。")
    if not has_role and not has_video:
        raise HTTPException(status_code=400, detail="请先上传角色参考图或原动作视频。")

    strict = "Return STRICT JSON only — no markdown fences, no commentary. "
    if has_role:
        path = _ensure_upload_path(req.role_image)
        image_uri = _image_to_data_uri(path)
        sys_prompt = (
            "You help fill in a character-swap form for a video generation model. The image is the reference of the NEW "
            "character that will replace a person in a video. " + strict +
            "Keys:\n"
            '- "role_desc": concise English description (20-40 words) of the visible traits that distinguish this character: '
            "gender and age impression, hair or headwear, every clothing layer with its color, notable accessories, body type. "
            "For cartoons, mascots or anime also give proportions and rendering style. "
            "Only describe what is visible; do not describe the background; do not write tags like <Picture 1>.\n"
            '- "char_type": "realistic", "cartoon_3d" or "anime".\n'
            '- "is_turnaround": true only if the image is a multi-view character sheet showing the same character several times.\n'
            '- "crop_warning": if the image looks like an uncropped phone screenshot, a short Chinese tip; otherwise "".'
        )
        user_content: Any = [
            {"type": "text", "text": "Describe the character in this reference image."},
            {"type": "image_url", "image_url": {"url": image_uri}},
        ]
    else:
        path = _ensure_upload_path(req.guide_video)
        image_uri = _video_frames_to_data_uri(path)
        sys_prompt = (
            "You help fill in a character-swap form. The image shows frames from the SOURCE video where ONE person will be replaced. "
            + strict +
            "Keys:\n"
            '- "target_desc": an English phrase, without a leading article, singling out the person to replace (clothing, colors, position). '
            'If only one person appears, return "".\n'
            '- "shot_note": one short Chinese sentence (40 chars max) naming who you picked, or "单人镜头，替换对象留空即可".'
        )
        user_content = [
            {"type": "text", "text": "Who in these source-video frames should be replaced?"},
            {"type": "image_url", "image_url": {"url": image_uri}},
        ]

    try:
        resp = requests.post(
            _llm_chat_url(cfg["llm_api_base"]),
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            json={
                "model": model_name,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0.2,
                "max_tokens": 1200,
            },
            timeout=60,
        )
    except requests.exceptions.Timeout as exc:
        raise HTTPException(status_code=504, detail="看图识别超时（60秒），请重试。") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用大模型接口失败：{exc}") from exc
    if not resp.ok:
        raise _vision_error(resp, model_name)

    raw_text = _extract_llm_content(resp.json())
    try:
        parsed = _parse_llm_json(raw_text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="模型返回内容不是有效 JSON，请重试或更换视觉模型。") from exc

    if has_role:
        char_type = str(parsed.get("char_type") or "").strip().lower()
        return {
            "ok": True,
            "model": model_name,
            "role_desc": str(parsed.get("role_desc") or "").strip(),
            "char_type": char_type if char_type in ("realistic", "cartoon_3d", "anime") else "realistic",
            "is_turnaround": str(parsed.get("is_turnaround")).strip().lower() in ("true", "1", "yes"),
            "crop_warning": str(parsed.get("crop_warning") or "").strip(),
        }
    target_desc = str(parsed.get("target_desc") or "").strip()
    return {
        "ok": True,
        "model": model_name,
        "target_desc": re.sub(r"^(the|a|an)\s+", "", target_desc, flags=re.I) if target_desc else "",
        "shot_note": str(parsed.get("shot_note") or "").strip(),
    }


def _clean_model_output(text: str) -> str:
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I).strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```\s*$", "", t)
    return t.strip()


@app.post("/api/ai-write-prompt")
def api_ai_write_prompt(req: AiWritePromptReq) -> dict[str, Any]:
    cfg = load_config()
    if not _llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未配置大模型接口，请到右上角『设置』填写支持看图的模型。")
    model_name = (cfg.get("llm_model") or "").strip()
    if not model_name:
        raise HTTPException(status_code=400, detail="请先在『设置』填写模型名称。")
    if req.mode not in ("image", "video_standard", "video_multiref", "video_fl2va"):
        raise HTTPException(status_code=400, detail=f"无效的写词模式：{req.mode}")
    image_uris = [_image_to_data_uri(_ensure_upload_path(p)) for p in req.images[:9] if p.strip()]
    if not image_uris:
        raise HTTPException(status_code=400, detail="没有参考图时请先写几句草稿，再点「AI 扩写」。")

    pics = ", ".join(f"<Picture {i}>" for i in range(1, len(image_uris) + 1))
    unseen = [t.strip() for t in req.other_refs if re.fullmatch(r"<(?:Video|Audio) \d+>", t.strip())]
    notes = (req.user_text or "").strip()
    notes_line = (
        f" The user's notes: \"{notes[:800]}\". Use them for scene, action, mood and spoken lines (keep spoken lines in original language inside quotes)."
        if notes
        else " The user wrote no notes: choose a natural scene and action fitting the pictures."
    )
    unseen_line = (
        " Also reference unseen attachments: " + ", ".join(unseen) + "."
        if unseen
        else ""
    )
    only = " Output ONLY the prompt text: no explanations, no markdown fences."
    headers_3 = "integrated_multimodal_description:\noverall_soundscape:\nnon_diegetic_music:\n"

    if req.mode == "video_multiref":
        sys_prompt = (
            "You write prompts for MiniMax-H3 Ref2VA video generation (sfumato-ai/tela). "
            f"The attached pictures are {pics}. Write the exact 6-section English H3 format:\n"
            "subject_definitions:\nsummary:\nretention_analysis:\ndetailed_description:\noverall_soundscape:\nnon_diegetic_music:\n"
            f"Keep all <Picture N> tags consistent.{unseen_line}{notes_line}{only}"
        )
    elif req.mode == "video_fl2va":
        if len(image_uris) >= 2:
            frames = "<Picture 1> is the FIRST frame and <Picture 2> is the LAST frame of one continuous shot."
        elif req.frame_role == "last":
            frames = "<Picture 1> is the FINAL frame of the shot: describe motion leading into it."
        else:
            frames = "<Picture 1> is the opening frame of the shot: carry the action forward naturally."
        sys_prompt = (
            "You write prompts for MiniMax-H3 FL2VA video generation (sfumato-ai/tela). " + frames
            + " Write the exact 3-section English H3 format:\n" + headers_3
            + f"Start integrated_multimodal_description with '[Shot 1]'.{notes_line}{only}"
        )
    elif req.mode == "video_standard":
        sys_prompt = (
            "You write prompts for MiniMax-H3 image-to-video generation (sfumato-ai/tela). <Picture 1> is the starting frame. "
            "Write the exact 3-section English H3 format:\n" + headers_3
            + f"Start integrated_multimodal_description with '[Shot 1] Starting from <Picture 1>, '.{notes_line}{only}"
        )
    else:
        sys_prompt = (
            "You write prompts for MiniMax-H3-Image photography (sfumato-ai/tela). "
            f"Attached references: {pics}. Write ONE photographic English prompt (40-100 words) citing <Picture N>, "
            f"with framing, outfit fabric, lighting, lens and natural texture. No tag spam.{notes_line}{only}"
        )

    content: list[dict[str, Any]] = [{"type": "text", "text": (f"Notes: {notes}" if notes else "No notes.") + " Write the prompt."}]
    for i, uri in enumerate(image_uris, 1):
        content.append({"type": "text", "text": f"<Picture {i}>:"})
        content.append({"type": "image_url", "image_url": {"url": uri}})

    try:
        resp = requests.post(
            _llm_chat_url(cfg["llm_api_base"]),
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            json={
                "model": model_name,
                "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": content}],
                "temperature": 0.35,
                "max_tokens": 3000,
            },
            timeout=90,
        )
    except requests.exceptions.Timeout as exc:
        raise HTTPException(status_code=504, detail="AI 写词超时（90秒），请重试。") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用大模型接口失败：{exc}") from exc
    if not resp.ok:
        raise _vision_error(resp, model_name)

    out = _clean_model_output(_extract_llm_content(resp.json()))
    if not out:
        raise HTTPException(status_code=502, detail="模型返回了空内容，请重试。")
    return {"ok": True, "prompt": out, "model": model_name}


@app.post("/api/polish-prompt")
def api_polish_prompt(req: PolishPromptReq) -> dict[str, str]:
    cfg = load_config()
    text = req.raw_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先输入画面或角色要点，再调用 AI 扩写")
    if not _llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未在右上角『设置』配置大模型接口；无 AI 接口时可直接手写或使用模板。")

    base_url = _llm_chat_url(cfg["llm_api_base"])

    if req.mode == "swap":
        target_raw = req.target_desc.strip()
        if target_raw:
            target_subject = f"the blurred {target_raw}" if req.blur_mode != "none" else f"the {target_raw}"
        else:
            target_subject = "the blurred person" if req.blur_mode != "none" else "the main person"
        turnaround_hint = (
            "<Picture 1> is a multi-view character sheet of ONE character; render only ONE character. "
            if req.is_turnaround
            else ""
        )
        extra_hint = (
            f"Reference additional details from {', '.join(f'<Picture {i}>' for i in range(2, req.extra_ref_count + 2))}. "
            if req.extra_ref_count > 0
            else ""
        )
        type_hint = {
            "cartoon_3d": "The character is a 3D cartoon/chibi mascot: preserve original head-to-body ratio and compact cartoon proportions. ",
            "anime": "The character is a stylized anime character: keep anime facial proportions, hair, outfit and shading. ",
        }.get(req.char_type, "The character is a realistic human: keep concrete face, hair and clothing fabric traits. ")
        bg_clause = (
            "Preserve the scene background, camera motion, and lighting from <Video 1>."
            if req.keep_bg
            else "Preserve the motion rhythm and camera movement from <Video 1>."
        )
        if req.prompt_style == "h3_6section":
            sys_prompt = (
                "You are the official MiniMax-H3 Ref2VA character-swap prompt engineer. "
                "Rewrite into the exact 6-section English H3 Ref2VA format:\n"
                "subject_definitions:\nsummary:\nretention_analysis:\ndetailed_description:\noverall_soundscape:\nnon_diegetic_music:\n"
                f"{type_hint}{turnaround_hint}{extra_hint}Replace {target_subject} with <Subject 1> from <Picture 1>. {bg_clause} Output ONLY the prompt."
            )
        else:
            sys_prompt = (
                "You are the official prompt engineer for sfumato-ai/tela character swap. "
                f"{type_hint}{turnaround_hint}{extra_hint}"
                f"Start with 'Replace {target_subject} in <Video 1> with the character from <Picture 1>', repeating the same actions. {bg_clause} Output ONLY the prompt."
            )
    elif req.mode == "image":
        sys_prompt = (
            "You are the official prompt engineer for sfumato-ai/tela MiniMax-H3-Image photography. "
            "Rewrite into a concrete, photographic English prompt (framing, fabric textures, lighting, optical lens, natural skin pores). "
            "Avoid tag spam like 'masterpiece, 8k'. Keep any <Picture N> tags intact. Output ONLY the prompt."
        )
    elif req.mode == "video_multiref":
        sys_prompt = (
            "You are the official MiniMax-H3 Ref2VA prompt writer. "
            "Rewrite into the exact 6-section English H3 Ref2VA format:\n"
            "subject_definitions:\nsummary:\nretention_analysis:\ndetailed_description:\noverall_soundscape:\nnon_diegetic_music:\n"
            "Keep <Picture N>, <Video N>, <Audio N> tags consistent and preserve quoted dialogue. Output ONLY the prompt."
        )
    else:
        sys_prompt = (
            "You are the official MiniMax-H3 T2VA/I2VA/FL2VA prompt writer. "
            "Rewrite into the exact 3-section English H3 Base format:\n"
            "integrated_multimodal_description:\noverall_soundscape:\nnon_diegetic_music:\n"
            "Describe concrete camera moves, continuous physical actions, and preserve any <Picture N>, || cuts, or quoted dialogue verbatim. Output ONLY the prompt."
        )

    try:
        resp = requests.post(
            base_url,
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            json={
                "model": cfg.get("llm_model") or "deepseek-chat",
                "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": text}],
                "temperature": 0.35,
            },
            timeout=30,
        )
        if not resp.ok:
            raise HTTPException(status_code=502, detail=f"大模型接口返回错误 ({resp.status_code}): {resp.text[:160]}")
        return {"prompt": _clean_model_output(_extract_llm_content(resp.json())), "engine": "llm"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用大模型 API 失败: {exc}") from exc


# ==============================================================================
# Three Generation Pipelines: Image, Video+Audio, and Character Swap
# ==============================================================================
def _write_utf8_prompt_file(prefix: str, prompt_text: str) -> Path:
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S_%f")
    pfile = OUTPUT_DIR / "cache" / f"{prefix}_{ts}_prompt.txt"
    pfile.write_text(prompt_text.strip(), encoding="utf-8")
    TASKS.log(f"[PROMPT UTF-8] {prompt_text.strip()[:500]}")
    return pfile


_COMPLETE_PROMPT_RE = re.compile(
    r"<Video\s+\d+>|<Audio\s+\d+>|^\s*(subject_definitions:|integrated_multimodal_description:|#\s*H3|##\s*【)",
    re.IGNORECASE | re.MULTILINE,
)
_SWAP_WRAP_HEAD = "replace the "
_SWAP_WRAP_MID = " in <video 1> with a single character ("


def _is_complete_prompt(text: str) -> bool:
    return bool(_COMPLETE_PROMPT_RE.search(text or ""))


def _build_swap_prompt(
    *,
    role_desc: str,
    target_desc: str = "",
    char_type: str = "realistic",
    prompt_style: str = "concise",
    is_turnaround: bool = False,
    keep_bg: bool = True,
    blur_mode: str = "none",
    keep_audio: bool = True,
    extra_count: int = 0,
) -> str:
    desc = role_desc.strip() or "the character"
    target_raw = target_desc.strip()
    blurred = blur_mode != "none"
    if target_raw:
        target_short = f"the blurred {target_raw}" if blurred else f"the {target_raw}"
    else:
        target_short = "the blurred person" if blurred else "the main person"
    lead = {"cartoon_3d": "the 3D cartoon character", "anime": "the anime character"}.get(char_type, "the character")
    turnaround_note = (
        " (which is a multi-view character turnaround sheet of a single character; render only ONE character)"
        if is_turnaround
        else ""
    )
    extra_tags = ", ".join(f"<Picture {i}>" for i in range(2, extra_count + 2))
    extra_clause = f", incorporating details from {extra_tags}," if extra_tags else ","

    if char_type == "cartoon_3d":
        retained = (
            "the 3D cartoon design, head-to-body proportions, limb length, surface texture and expression style "
            "from <Picture 1> are retained, without stretching into human proportions"
        )
        motion_tail = " onto its original compact cartoon body"
    elif char_type == "anime":
        retained = "the anime character design, facial style, hair, outfit and stylized proportions from <Picture 1> are retained"
        motion_tail = ""
    else:
        retained = "the face, hairstyle and outfit from <Picture 1> are retained"
        motion_tail = ""
    others = "other people, scene background, camera movement and lighting" if keep_bg else "other people and camera movement"

    if prompt_style == "h3_6section":
        lines = ["subject_definitions:", f"<Subject 1> is {lead} {desc} from <Picture 1>{turnaround_note}."]
        lines += [
            f"<Picture {i}> provides supplementary outfit/prop/scene details for <Subject 1>."
            for i in range(2, extra_count + 2)
        ]
        lines += [
            f"<Subject 2> is {target_short} in <Video 1>, the one being replaced.",
            f"<Subject 3> is everything else in <Video 1>: the {others}.",
            "<Video 1> is the source video for the target video edit.",
        ]
        if keep_audio:
            lines.append("<Audio 1> is the synchronized audio track of <Video 1> and is reused in the target video.")
        compact_note = ", keeping its whole compact cartoon body in proportion" if char_type == "cartoon_3d" else ""
        lines += [
            "",
            "summary:",
            f"[video editing + reference generation{' + audio reuse' if keep_audio else ''}] The target video is an edited "
            "version of <Video 1>. <Subject 2> is fully replaced by <Subject 1>, who stands in the same position and "
            "performs the same actions. Everything else in <Subject 3> stays as it is in <Video 1>.",
            "",
            "retention_analysis:",
            f"<Subject 1> (appears in [Shot 1]): fully_preserved - {retained}.",
            "<Subject 2> (position, actions and blocking): attribute_transfer - the exact position, posture, movements "
            f"and timing of <Subject 2> are transferred onto <Subject 1>{motion_tail}.",
            f"<Subject 3> (appears in [Shot 1]): fully_preserved - the {others} stay exactly as in <Video 1>.",
        ]
        if keep_audio:
            lines.append("<Audio 1>: fully_copy - <Audio 1> is reused 1:1 as the target video's complete final audio track.")
        lines += [
            "",
            "detailed_description:",
            f"[Shot 1] In the same framing as <Video 1>, <Subject 1> ({desc}) stands exactly where {target_short} stood "
            f"and repeats the same actions with the same timing{compact_note}{extra_clause} {target_short} is fully "
            f"replaced by <Subject 1>. The {others} stay exactly as in <Video 1>.",
            "",
            "overall_soundscape:",
            "The audio of <Audio 1> continues unchanged throughout the video." if keep_audio else "Natural ambient sound matching the scene.",
            "",
            "non_diegetic_music:",
            "N/A",
        ]
        return "\n".join(lines)

    return (
        f"Replace {target_short} in <Video 1> with a single character ({desc}) from <Picture 1>{turnaround_note}, "
        f"with {retained}{extra_clause} repeating the same actions and timing, keeping the {others} from <Video 1>."
    )


def _unwrap_nested_swap_prompt(prompt: str) -> str:
    text = (prompt or "").strip()
    low = text.lower()
    if not low.startswith(_SWAP_WRAP_HEAD):
        return text
    mid = low.find(_SWAP_WRAP_MID)
    if mid == -1:
        return text
    open_idx = mid + len(_SWAP_WRAP_MID) - 1
    depth = 0
    close_idx = -1
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                close_idx = i
                break
    if close_idx == -1 or not text[close_idx + 1 :].lstrip().lower().startswith("from <picture 1>"):
        return text
    inner = text[open_idx + 1 : close_idx].strip()
    return inner if _is_complete_prompt(inner) else text


def _is_video_path(p: str) -> bool:
    return Path(p).suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".avi")


def _is_audio_path(p: str) -> bool:
    return Path(p).suffix.lower() in (".wav", ".mp3", ".m4a", ".flac", ".ogg")


GUIDE_MP_CARTOON = "0.46"


def _resolve_guide_mp(guide_mp: str, char_type: str) -> str:
    val = (guide_mp or "auto").strip().lower()
    if val in ("", "auto"):
        val = GUIDE_MP_CARTOON if char_type == "cartoon_3d" else "0.23"
    val = val[:-2] if val.endswith("mp") else val
    try:
        num = float(val)
    except ValueError as exc:
        raise ValueError(f"参考视频精细度必须是数字（如 0.46）：{guide_mp!r}") from exc
    if not (0.05 <= num <= 4.0):
        raise ValueError(f"参考视频精细度超出合理范围 (0.05~4)：{guide_mp!r}")
    return "" if abs(num - 0.23) < 1e-6 else f"{num:g}"


def _worker_gen_image(req: ImageGenReq, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    models_dir = cfg["models_dir"]
    size = IMAGE_SIZE_MAP.get((req.aspect, req.megapixels), "1536x2720")
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    out_name = f"img_{ts}_{size}.png"
    out_path = OUTPUT_DIR / "images" / out_name

    gpu_cc = int(doc.get("gpu_cc") or 0)
    vram_gb = float(doc.get("vram_total_gb") or 0.0)
    policy = cfg.get("vram_policy", "auto")
    text_int4 = bool(cfg.get("text_int4", False))

    final_ckpt, final_lora = resolve_auto_checkpoint_and_lora(models_dir, req.checkpoint, req.lora, "image", gpu_cc=gpu_cc)
    img_vae = (req.image_vae or "auto").strip()

    cmd = [
        str(TELA_EXE),
        "render",
        "--models",
        models_dir,
        "--checkpoint",
        final_ckpt,
        "--image-vae",
        img_vae,
        *select_quant_and_lora_flags(
            final_ckpt,
            final_lora,
            vram_gb,
            policy,
            gpu_cc=gpu_cc,
            text_int4=text_int4,
            dit_quant=req.dit_quant,
            attn_quant=req.attn_quant,
            cuda_graph=req.cuda_graph,
            lora_strength=req.lora_strength,
            lora_mode=req.lora_mode,
            lora2_file=req.lora2,
            lora2_strength=req.lora2_strength,
            steps=req.steps,
            sampler=req.sampler,
            cfg=req.cfg,
            shift=req.shift,
            knots=req.knots,
            text_encoder=req.text_encoder,
            is_video=False,
        ),
        "--size",
        size,
        "--frames",
        "1",
        "--audio",
        "none",
        "--seed",
        str(req.seed),
    ]

    if req.cfg > 1.0 and req.prompt_neg.strip():
        neg_file = _write_utf8_prompt_file("img_neg", req.prompt_neg)
        cmd += ["--prompt-neg", f"@{neg_file}"]

    refs = [r.strip() for r in req.ref_images if r.strip()]
    if not refs and req.ref_image.strip():
        refs = [req.ref_image.strip()]
    refs = refs[:9]

    prompt = req.prompt.strip()
    if refs:
        mp_cap = "0.92mp" if len(refs) <= 2 else "0.5mp"
        for rp in refs:
            cmd += ["--ref", f"{rp}:{mp_cap}"]
        if not req.keep_raw_prompt and "<Picture" not in prompt and not _is_complete_prompt(prompt):
            if len(refs) == 1:
                prompt = f"Portrait of the character from <Picture 1>, {prompt}"
            else:
                pic_tags = " and ".join(f"<Picture {i}>" for i in range(1, len(refs) + 1))
                prompt = f"Compose scene combining {pic_tags}: {prompt}"

    cmd += parse_extra_cli_args(req.extra_args)
    pfile = _write_utf8_prompt_file("img", prompt)
    if "--preview" not in cmd:
        cmd += ["--preview", "on"]
    cmd += ["--prompt", f"@{pfile}", "-o", str(out_path)]

    is_h3_img = "image" in final_ckpt.lower()
    if is_h3_img:
        TASKS.log(f"执行超清生图 ({size}, 命中默认原生 H3-Image 底座: {final_ckpt}, 参考图={len(refs)}) ...")
    else:
        TASKS.log(f"执行超清生图 ({size}, 未检测到 H3-Image 底座，已自动降级使用视频底座出单帧: {final_ckpt}, 参考图={len(refs)}) ...")
    rc = TASKS.run_cmd(cmd, env={"TELA_PREVIEW_PROTO": "ansi", "NO_COLOR": ""}, capture_tela_hud=True)
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"生图失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    _write_output_meta(out_path, {
        "kind": "image",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": final_ckpt,
        "lora": final_lora,
        "used_h3_image_dit": is_h3_img,
        "size": size,
        "aspect": req.aspect,
        "megapixels": req.megapixels,
        "seed": req.seed,
        "prompt": req.prompt.strip(),
        "params": req.model_dump(),
    })
    return {
        "kind": "image",
        "path": str(out_path),
        "url": f"/outputs/images/{out_name}",
        "name": out_name,
        "size": size,
        "used_h3_image_dit": is_h3_img,
    }


def _worker_gen_video(req: VideoGenReq, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    models_dir = cfg["models_dir"]
    target_size = resolve_video_size(req.aspect, req.mp, req.size)
    tw, th = [int(x) for x in target_size.split("x")]
    frames = seconds_to_h3_frames(req.seconds)
    sec_tag = f"{req.seconds:g}"
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    out_name = f"vid_{ts}_{sec_tag}s_{target_size}.mp4"
    out_path = OUTPUT_DIR / "videos" / out_name

    gpu_cc = int(doc.get("gpu_cc") or 0)
    vram_gb = float(doc.get("vram_total_gb") or 0.0)
    policy = cfg.get("vram_policy", "auto")
    text_int4 = bool(cfg.get("text_int4", False))

    submode = req.video_submode or "standard"
    items = [x.strip() for x in req.ref_items if x.strip()]

    # Validate multi-ref constraints before launching Tela
    if submode == "multiref":
        if not items:
            raise RuntimeError("多参模式下请至少添加 1 个参考素材（图片 / 视频 / 音频）。")
        vid_refs = [x for x in items if _is_video_path(x)]
        aud_refs = [x for x in items if _is_audio_path(x)]
        bad_aac = [x for x in items if Path(x).suffix.lower() == ".aac"]
        if bad_aac:
            raise RuntimeError("Tela 不支持裸 .aac 音频，请转换为 .wav / .mp3 / .m4a / .flac / .ogg。")
        if len(vid_refs) > 1:
            raise RuntimeError("多参模式最多支持 1 个参考视频（传入 ≥2 个视频会触发 Tela 批处理模式）。")
        if len(aud_refs) > 1:
            raise RuntimeError("多参模式最多支持 1 个参考音频。")

    # Audio resolution with short-video forced-audio protection
    audio_arg = req.audio_mode
    if req.audio_mode == "custom_file":
        if req.audio_file.strip() and Path(req.audio_file.strip()).is_file():
            if Path(req.audio_file.strip()).suffix.lower() == ".aac":
                raise RuntimeError("外挂音轨不支持 .aac，请换用 .wav / .mp3 / .m4a / .flac / .ogg。")
            audio_arg = req.audio_file.strip()
        else:
            audio_arg = "generate"
    elif req.audio_mode == "forced":
        cand_vids = [p for p in items if _is_video_path(p)]
        if cand_vids:
            vmeta = probe_media_file(Path(cand_vids[0]))
            if not vmeta.get("has_audio"):
                TASKS.log("提示：参考视频无音轨，已自动切换为 AI 同步立体声 (generate)。")
                audio_arg = "generate"
            elif vmeta.get("duration", 0.0) > 0 and vmeta["duration"] + 1.5 < req.seconds:
                TASKS.log(f"提示：参考视频时长 ({vmeta['duration']:.1f}s) 短于目标时长 ({req.seconds}s)，已自动切换为 AI 音频生成 (generate) 避免截断。")
                audio_arg = "generate"
            else:
                audio_arg = "forced"
        else:
            TASKS.log("提示：未检测到参考视频音轨，已自动切换为 AI 同步立体声 (generate)。")
            audio_arg = "generate"

    is_pure_t2v = submode == "standard" and not req.ref_image.strip() and not items
    prefer_role = "fl2va" if (submode == "fl2va" or is_pure_t2v) else "ref2va"
    effective_ckpt, effective_lora = resolve_auto_checkpoint_and_lora(
        models_dir, req.checkpoint, req.lora, prefer_role, gpu_cc=gpu_cc
    )

    if submode == "fl2va" and "fl2va" not in effective_ckpt.lower():
        TASKS.log(f"⚠ 提示：当前处于首尾帧模式但所选主模型为 `{effective_ckpt}`，建议切换至 FL2VA 底座以获得精准首尾锁定。")

    # Windowed MultiDiffusion resolution & mutual-exclusion guards
    has_dwd = bool(req.dwd_adapter and req.dwd_adapter.strip().lower() not in ("", "none"))
    use_window = False
    if req.window_mode == "manual":
        use_window = True
    elif req.window_mode == "auto":
        use_window = should_auto_window(vram_gb, tw, th, req.seconds)

    eff_cfg = float(req.cfg)
    if use_window and (eff_cfg > 1.0 or has_dwd):
        if req.window_mode == "manual":
            raise RuntimeError("长视频分窗渲染 (Windowed MultiDiffusion) 与 CFG > 1.0 或 pi-H3 DWD 适配器互斥，请关闭其中一项。")
        if eff_cfg > 1.0:
            TASKS.log("⚠ 长视频自动分窗不支持 CFG > 1.0，已自动降回 CFG=1.0。")
            eff_cfg = 1.0
        if has_dwd:
            TASKS.log("⚠ pi-H3 DWD 模式不支持长视频分窗，已切换为单次整段渲染。")
            use_window = False

    cmd = [
        str(TELA_EXE),
        "render",
        "--models",
        models_dir,
        "--checkpoint",
        effective_ckpt,
        *select_quant_and_lora_flags(
            effective_ckpt,
            effective_lora,
            vram_gb,
            policy,
            gpu_cc=gpu_cc,
            text_int4=text_int4,
            dit_quant=req.dit_quant,
            attn_quant=req.attn_quant,
            vae_enc_quant=req.vae_enc_quant,
            vae_dec_quant=req.vae_dec_quant,
            cuda_graph=req.cuda_graph,
            ref_vlm_drop=req.ref_vlm_drop,
            lora_strength=req.lora_strength,
            lora_mode=req.lora_mode,
            lora2_file=req.lora2,
            lora2_strength=req.lora2_strength,
            dwd_adapter=req.dwd_adapter,
            steps=req.steps,
            sampler=req.sampler,
            cfg=eff_cfg,
            shift=req.shift,
            knots=req.knots,
            spark_mode=req.spark_mode,
            spark_tau=req.spark_tau,
            spark_warmup=req.spark_warmup,
            spark_min_rows=req.spark_min_rows,
            spark_topk=req.spark_topk,
            step_cache=req.step_cache,
            step_cache_thresh=req.step_cache_thresh,
            text_encoder=req.text_encoder,
            is_video=True,
        ),
        "--size",
        target_size,
        "--frames",
        str(frames),
        "--audio",
        audio_arg,
        "--crf",
        str(max(0, min(51, int(req.crf if req.crf is not None else 16)))),
        "--pix-fmt",
        req.pix_fmt if req.pix_fmt in ("yuv420p", "yuv444p") else "yuv420p",
        "--seed",
        str(req.seed),
    ]

    if eff_cfg > 1.0 and req.prompt_neg.strip():
        neg_file = _write_utf8_prompt_file("vid_neg", req.prompt_neg)
        cmd += ["--prompt-neg", f"@{neg_file}"]

    if use_window:
        wf = max(73, int(req.window_frames or 141))
        wo = max(17, min(wf - 17, int(req.window_overlap or 39)))
        w_rope = req.window_rope if req.window_rope in ("local", "global") else "local"
        w_blend = req.window_blend if req.window_blend in ("auto", "pin", "average") else "auto"
        cmd += ["--window-frames", str(wf), "--window-overlap", str(wo), "--window-rope", w_rope, "--window-blend", w_blend]
        TASKS.log(f"▶ 启用长视频 Context Window 分窗渲染 (窗口={wf}帧, 重叠={wo}帧, 融合={w_blend}, RoPE={w_rope})")

    prompt = req.prompt.strip()

    if submode == "fl2va":
        ff = req.first_frame.strip()
        lf = req.last_frame.strip()
        if not ff and not lf:
            raise RuntimeError("首尾帧模式下请至少上传一张『起始首帧图』或『结束尾帧图』。")
        if ff:
            cmd += ["--first-frame", ff]
        if lf:
            cmd += ["--last-frame", lf]
    elif submode == "multiref":
        img_refs = [x for x in items if not _is_video_path(x) and not _is_audio_path(x)][:9]
        vid_refs = [x for x in items if _is_video_path(x)][:1]
        aud_refs = [x for x in items if _is_audio_path(x)][:1]
        ordered = img_refs + vid_refs + aud_refs
        mp_cap = "0.92mp" if len(img_refs) <= 2 else "0.5mp"
        for it in ordered:
            if _is_video_path(it) or _is_audio_path(it):
                cmd += ["--ref", it]
            else:
                cmd += ["--ref", f"{it}:{mp_cap}"]
        if not req.keep_raw_prompt and "<Picture" not in prompt and "<Video" not in prompt and "<Audio" not in prompt and not _is_complete_prompt(prompt):
            tags = [f"<Picture {i}>" for i in range(1, len(img_refs) + 1)]
            if vid_refs:
                tags.append("<Video 1>")
            if aud_refs:
                tags.append("<Audio 1>")
            prompt = f"Using multimodal references ({', '.join(tags)}): {prompt}"
    else:
        if req.ref_image.strip():
            if not req.keep_raw_prompt and "<Picture 1>" not in prompt and not _is_complete_prompt(prompt):
                prompt = f"Animate <Picture 1>: {prompt}"
            cmd += ["--ref", f"{req.ref_image.strip()}:0.92mp"]

    cmd += parse_extra_cli_args(req.extra_args)
    pfile = _write_utf8_prompt_file("vid", prompt)
    if "--preview" not in cmd:
        cmd += ["--preview", "on"]
    cmd += ["--prompt", f"@{pfile}", "-o", str(out_path)]

    TASKS.log(f"执行视频渲染 (子模式={submode}, 底座={effective_ckpt}, 尺寸={target_size}, 目标={req.seconds:g}秒 → 对齐 {frames}帧/{frames/24.0:.2f}秒) ...")
    rc = TASKS.run_cmd(cmd, env={"TELA_PREVIEW_PROTO": "ansi", "NO_COLOR": ""}, capture_tela_hud=True)
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"视频生成失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    _write_output_meta(out_path, {
        "kind": "video",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": effective_ckpt,
        "lora": effective_lora,
        "size": target_size,
        "seconds": req.seconds,
        "frames": frames,
        "seed": req.seed,
        "prompt": req.prompt.strip(),
        "params": req.model_dump(),
    })
    return {
        "kind": "video",
        "path": str(out_path),
        "url": f"/outputs/videos/{out_name}",
        "name": out_name,
        "size": target_size,
        "seconds": req.seconds,
    }


def _worker_gen_swap(req: SwapGenReq, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    models_dir = cfg["models_dir"]
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未检测到 FFmpeg，请先在顶部『模型管家』一键配置 FFmpeg。")

    role_p = Path(req.role_image.strip())
    guide_p = Path(req.guide_video.strip())
    if not role_p.is_file():
        raise RuntimeError(f"找不到角色参考图：{role_p}")
    if not guide_p.is_file():
        raise RuntimeError(f"找不到原动作视频：{guide_p}")

    gpu_cc = int(doc.get("gpu_cc") or 0)
    vram_gb = float(doc.get("vram_total_gb") or 0.0)
    policy = cfg.get("vram_policy", "auto")
    text_int4 = bool(cfg.get("text_int4", False))

    meta = probe_media_file(guide_p)
    if req.aspect and req.aspect != "auto":
        target_size = resolve_video_size(req.aspect, req.mp, meta["suggested_size"])
    elif req.size and req.size != "auto" and "x" in req.size:
        ws, hs = req.size.split("x", 1)
        target_size = f"{align32(int(ws))}x{align32(int(hs))}"
    else:
        target_size = resolve_video_size(meta["suggested_aspect"], req.mp or "0.98", meta["suggested_size"])
    tw, th = [int(x) for x in target_size.split("x")]

    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    stem = f"swap_{ts}_{'5s' if req.duration_mode == 'preview_5s' else 'full'}"
    out_path = OUTPUT_DIR / "swaps" / f"{stem}.mp4"
    orig_ref_path = OUTPUT_DIR / "swaps" / f"{stem}_orig_ref.mp4"
    guide_input_path = OUTPUT_DIR / "cache" / f"{stem}_guide_in.mp4"

    time_args: list[str] = []
    if req.duration_mode == "preview_5s":
        start_s = max(0.0, float(req.start_sec))
        if meta["duration"] > 0 and start_s >= meta["duration"]:
            start_s = 0.0
        time_args = ["-ss", f"{start_s:.2f}", "-t", "5.1"]

    # Aspect-preserving center-crop filter (never stretches characters!)
    crop_fit = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1"

    TASKS.log("第 1/2 步：正在使用 FFmpeg 无变形居中裁切并对齐 24fps 帧率...")
    rc_orig = TASKS.run_cmd([
        ffmpeg, "-y", *time_args, "-i", str(guide_p),
        "-r", "24", "-vf", crop_fit,
        "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
        str(orig_ref_path),
    ])
    if rc_orig != 0 or not orig_ref_path.is_file():
        raise RuntimeError("FFmpeg 预处理原视频失败。")

    if req.blur_mode == "none":
        # Single-pass optimization: reuse the exact prepared unblurred clip directly!
        shutil.copy2(str(orig_ref_path), str(guide_input_path))
    else:
        if req.blur_mode == "full_body":
            vf = f"{crop_fit},split[main][tmp];[tmp]crop=iw*0.68:ih*0.76:iw*0.16:ih*0.10,avgblur=22[blur];[main][blur]overlay=W*0.16:H*0.10"
        else:
            vf = f"{crop_fit},split[main][tmp];[tmp]crop=iw*0.56:ih*0.42:iw*0.22:ih*0.08,avgblur=26[blur];[main][blur]overlay=W*0.22:H*0.08"
        rc_ff = TASKS.run_cmd([
            ffmpeg, "-y", *time_args, "-i", str(guide_p),
            "-r", "24", "-vf", vf,
            "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
            str(guide_input_path),
        ])
        if rc_ff != 0 or not guide_input_path.is_file():
            raise RuntimeError("FFmpeg 模糊预处理原视频失败。")

    in_meta = probe_media_file(guide_input_path)
    if req.audio_mode in ("auto", "forced"):
        if in_meta["has_audio"]:
            final_audio = "forced"
        else:
            final_audio = "generate"
            TASKS.log("提示：原动作视频不含音轨，已自动切换为 AI 同步配音 (generate)。")
    else:
        final_audio = req.audio_mode

    extra_imgs = [Path(p.strip()) for p in req.extra_ref_images if p.strip() and Path(p.strip()).is_file()][:6]

    custom_prompt = _unwrap_nested_swap_prompt(req.custom_prompt)
    if custom_prompt.strip():
        final_prompt = custom_prompt.strip()
    elif _is_complete_prompt(req.role_desc):
        final_prompt = req.role_desc.strip()
    else:
        final_prompt = _build_swap_prompt(
            role_desc=req.role_desc,
            target_desc=req.target_desc,
            char_type=req.char_type,
            prompt_style=req.prompt_style,
            is_turnaround=req.is_turnaround,
            keep_bg=req.keep_bg,
            blur_mode=req.blur_mode,
            keep_audio=final_audio == "forced",
            extra_count=len(extra_imgs),
        )

    final_ckpt, final_lora = resolve_auto_checkpoint_and_lora(models_dir, req.checkpoint, req.lora, "ref2va", gpu_cc=gpu_cc)

    # Smart windowing: only window when clip duration actually exceeds VRAM single-pass limit (not 4s clips!)
    clip_dur = float(in_meta.get("duration") or (5.0 if req.duration_mode == "preview_5s" else 15.0))
    use_window = False
    if req.window_mode == "manual":
        use_window = True
    elif req.window_mode == "auto":
        use_window = should_auto_window(vram_gb, tw, th, clip_dur)

    eff_cfg = 1.0 if (use_window and req.cfg > 1.0) else float(req.cfg)

    cmd = [
        str(TELA_EXE),
        "render",
        "--models",
        models_dir,
        "--checkpoint",
        final_ckpt,
        *select_quant_and_lora_flags(
            final_ckpt,
            final_lora,
            vram_gb,
            policy,
            gpu_cc=gpu_cc,
            text_int4=text_int4,
            dit_quant=req.dit_quant,
            attn_quant=req.attn_quant,
            vae_enc_quant=req.vae_enc_quant,
            vae_dec_quant=req.vae_dec_quant,
            cuda_graph=req.cuda_graph,
            ref_vlm_drop=req.ref_vlm_drop,
            lora_strength=req.lora_strength,
            lora_mode=req.lora_mode,
            lora2_file=req.lora2,
            lora2_strength=req.lora2_strength,
            steps=req.steps,
            sampler=req.sampler,
            cfg=eff_cfg,
            shift=req.shift,
            knots=req.knots,
            spark_mode=req.spark_mode,
            spark_tau=req.spark_tau,
            spark_warmup=req.spark_warmup,
            spark_min_rows=req.spark_min_rows,
            step_cache=req.step_cache,
            step_cache_thresh=req.step_cache_thresh,
            text_encoder=req.text_encoder,
            is_video=True,
        ),
    ]

    # Ref-tokens & CodecOPSD (note: Tela skips CodecOPSD in windowed mode)
    rtok = (req.ref_tokens or "full").strip().lower()
    if req.use_codecopsd or rtok == "codec":
        codec_file = Path(models_dir) / "loras" / "codecopsd_minimax_h3_ref2va.safetensors"
        if use_window:
            TASKS.log("提示：长视频分窗模式下引擎会自动跳过 CodecOPSD，已保持全量参考 Token。")
        elif codec_file.is_file():
            cmd += ["--lora", "codecopsd_minimax_h3_ref2va.safetensors:1.0:ref", "--ref-tokens", "codec"]
        else:
            TASKS.log("提示：未安装 codecopsd_minimax_h3_ref2va.safetensors，已回退全量参考 Token。")
    elif rtok.startswith("pcrg"):
        cmd += ["--ref-tokens", rtok]

    if req.ref_mask and req.ref_mask.strip():
        cmd += ["--ref-mask", req.ref_mask.strip()]

    img_cap = "0.92mp" if not extra_imgs else "0.6mp"
    cmd += ["--ref", f"{role_p}:{img_cap}"]
    for ep in extra_imgs:
        cmd += ["--ref", f"{ep}:0.5mp"]

    guide_mp = _resolve_guide_mp(req.guide_mp, req.char_type)
    if guide_mp:
        TASKS.log(f"参考视频精细度：guide_megapixels={guide_mp} (默认 0.23)")
    cmd += [
        "--ref",
        f"{guide_input_path}:{guide_mp}mp" if guide_mp else str(guide_input_path),
        "--size",
        target_size,
        "--audio",
        final_audio,
        "--crf",
        str(max(0, min(51, int(req.crf if req.crf is not None else 16)))),
        "--pix-fmt",
        req.pix_fmt if req.pix_fmt in ("yuv420p", "yuv444p") else "yuv420p",
        "--seed",
        str(req.seed),
    ]

    if eff_cfg > 1.0 and req.prompt_neg.strip():
        neg_file = _write_utf8_prompt_file("swap_neg", req.prompt_neg)
        cmd += ["--prompt-neg", f"@{neg_file}"]

    if use_window:
        wf = max(73, int(req.window_frames or 141))
        wo = max(17, min(wf - 17, int(req.window_overlap or 39)))
        w_rope = req.window_rope if req.window_rope in ("local", "global") else "local"
        w_blend = req.window_blend if req.window_blend in ("auto", "pin", "average") else "auto"
        cmd += ["--window-frames", str(wf), "--window-overlap", str(wo), "--window-rope", w_rope, "--window-blend", w_blend]
        TASKS.log(f"▶ 启用长视频分窗换人 (时长={clip_dur:.1f}s, 窗口={wf}帧, 重叠={wo}帧, 融合={w_blend})")

    cmd += parse_extra_cli_args(req.extra_args)
    pfile = _write_utf8_prompt_file("swap", final_prompt)
    if "--preview" not in cmd:
        cmd += ["--preview", "on"]
    cmd += ["--prompt", f"@{pfile}", "-o", str(out_path)]

    TASKS.log(f"第 2/2 步：启动 Tela 角色替换 ({target_size}, 片段={clip_dur:.1f}s) ...")
    rc = TASKS.run_cmd(cmd, env={"TELA_PREVIEW_PROTO": "ansi", "NO_COLOR": ""}, capture_tela_hud=True)
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"换人渲染失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    _write_output_meta(out_path, {
        "kind": "swap",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": final_ckpt,
        "lora": final_lora,
        "size": target_size,
        "duration": round(clip_dur, 1),
        "seed": req.seed,
        "prompt": final_prompt,
        "params": req.model_dump(),
    })
    return {
        "kind": "swap",
        "path": str(out_path),
        "url": f"/outputs/swaps/{out_path.name}",
        "orig_url": f"/outputs/swaps/{orig_ref_path.name}" if orig_ref_path.is_file() else "",
        "name": out_path.name,
        "size": target_size,
    }


@app.post("/api/generate/image")
def api_gen_image(req: ImageGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    doc = run_tela_doctor(cfg["models_dir"])
    TASKS.start_task("generate", "生成超清图像", _worker_gen_image, req, cfg, doc)
    return {"ok": True}


@app.post("/api/generate/video")
def api_gen_video(req: VideoGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    doc = run_tela_doctor(cfg["models_dir"])
    frames = seconds_to_h3_frames(req.seconds)
    TASKS.start_task("generate", f"生成 {req.seconds:g} 秒 ({frames}帧) 有声视频", _worker_gen_video, req, cfg, doc)
    return {"ok": True}


@app.post("/api/generate/swap")
def api_gen_swap(req: SwapGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    doc = run_tela_doctor(cfg["models_dir"])
    label = "视频换人 (5秒试片)" if req.duration_mode == "preview_5s" else "视频换人 (全长输出)"
    TASKS.start_task("generate", label, _worker_gen_swap, req, cfg, doc)
    return {"ok": True}


# ==============================================================================
# Standalone Window Launcher & Entrypoint
# ==============================================================================
def _find_free_port(preferred: int = 17860) -> int:
    for port in range(preferred, preferred + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def _open_app_window(url: str) -> None:
    time.sleep(1.2)
    if os.name == "nt":
        browser_candidates = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Google\Chrome\Application\chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
        ]
        for b in browser_candidates:
            if b.is_file():
                try:
                    subprocess.Popen([str(b), f"--app={url}", "--window-size=1400,920"])
                    return
                except Exception:
                    pass
    webbrowser.open(url)


def main() -> None:
    import uvicorn

    port = _find_free_port(17860)
    url = f"http://127.0.0.1:{port}"
    print(f"\n========================================================")
    print(f"  Tela Studio v{STUDIO_VERSION} 已启动：{url}")
    print(f"  (请保持此后台窗口开启，关闭浏览器即可退出)")
    print(f"========================================================\n")
    if os.environ.get("TELA_NO_BROWSER") != "1":
        threading.Thread(target=_open_app_window, args=(url,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
