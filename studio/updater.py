# -*- coding: utf-8 -*-
"""Tela Studio self-updater (Plan A) with SHA-256 verification, atomic backup/rollback,
whitelist protection, Git-repo guard, and best-compatible Tela engine checks.

This module is designed so `--apply` uses ONLY Python standard library modules and
can be invoked safely by `run_tela.py` in a fresh process after the web server exits
with exit code 42 (`UPDATE_RESTART_EXIT_CODE`).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable
from urllib.parse import urlparse
import zipfile

STUDIO_REPO = "panxxpan/Tela-H3-Studio"
GITHUB_API_LATEST = f"https://api.github.com/repos/{STUDIO_REPO}/releases/latest"
GITHUB_RELEASES_URL = f"https://github.com/{STUDIO_REPO}/releases"
GITHUB_MANIFEST_LATEST_URL = (
    f"https://github.com/{STUDIO_REPO}/releases/latest/download/update-manifest.json"
)
TELA_RELEASES_URL = "https://github.com/sfumato-ai/tela/releases"

UPDATE_RESTART_EXIT_CODE = 42
CHECK_CACHE_TTL_SEC = 6 * 3600
MAX_BACKUPS = 3
MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024  # 64 MB zip-bomb ceiling

ALLOWED_TOP_FILES: frozenset[str] = frozenset({
    "README.md",
    "README.zh-CN.md",
    "CHANGELOG.md",
    "CHANGELOG.zh-CN.md",
    "LICENSE",
    "requirements.txt",
    "run_tela.py",
    "启动Tela创作中台.bat",
})

ALLOWED_DIR_PREFIXES: tuple[str, ...] = (
    "studio/",
    "docs/",
)

H3_SKILL_BUNDLE_FILES: frozenset[str] = frozenset({
    "studio/h3_prompt_skill.py",
    "studio/skills/h3-prompt-writing/SKILL.md",
    "studio/skills/h3-prompt-writing/references/base-en.txt",
    "studio/skills/h3-prompt-writing/references/ref-en.txt",
})

REQUIRED_CORE_FILES: frozenset[str] = frozenset({
    "run_tela.py",
    "studio/__init__.py",
    "studio/STUDIO_LICENSE.txt",
    "studio/app.py",
    "studio/core/integrity_guard.py",
    "studio/integrity_manifest.json",
    "studio/fast_hf_downloader.py",
    "studio/h3_prompt_skill.py",
    "studio/skills/h3-prompt-writing/SKILL.md",
    "studio/skills/h3-prompt-writing/references/base-en.txt",
    "studio/skills/h3-prompt-writing/references/ref-en.txt",
    "studio/updater.py",
    "studio/i18n.py",
    "studio/model_registry.py",
    "studio/task_queue.py",
    "studio/mcp_server.py",
    "studio/bootstrap.ps1",
    "studio/services/auto_shutdown.py",
    "studio/services/completion_notify.py",
    "studio/static/index.html",
    "studio/static/js/modals/anti-resale.js",
    "studio/static/assets/author_avatar.png",
    "studio/static/favicon.svg",
    "studio/static/video_done.wav",
    "studio/static/i18n.js",
    "studio/static/i18n.css",
    "studio/static/locales/zh-CN.json",
    "studio/static/locales/zh-TW.json",
    "studio/static/locales/en.json",
})

FORBIDDEN_DIR_PREFIXES: tuple[str, ...] = (
    "bin/",
    "presets/",
    "outputs/",
    "python_embeded/",
    ".git/",
    ".keys/",
    "__pycache__/",
    "node_modules/",
)

FORBIDDEN_TOP_FILES: frozenset[str] = frozenset({
    "studio_config.json",
    "studio_recipes.json",
    "studio_prompts.json",
    "studio_task_history.json",
    "studio_gallery_stars.json",
})

EXCLUDED_SUFFIXES: frozenset[str] = frozenset({
    ".pyc",
    ".pyo",
    ".pyd",
    ".tmp",
    ".bak",
    ".log",
})

SHA256_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
BACKUP_NAME_RE = re.compile(r"^backup_v([0-9]+\.[0-9]+\.[0-9]+)_(\d{8}_\d{6})\.zip$")


# ==============================================================================
# Paths & Version Helpers
# ==============================================================================
def get_update_paths(root_dir: Path) -> dict[str, Path]:
    cache_dir = root_dir / "outputs" / "cache"
    updates_dir = cache_dir / "updates"
    backups_dir = cache_dir / "backups"
    return {
        "cache_dir": cache_dir,
        "updates_dir": updates_dir,
        "staging_dir": updates_dir / "staging",
        "pending_file": updates_dir / "pending_apply.json",
        "check_cache_file": cache_dir / "update_check.json",
        "last_result_file": cache_dir / "update_last_result.json",
        "backups_dir": backups_dir,
    }


def parse_semver(ver: str) -> tuple[int, int, int] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", ver or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def compare_versions(a: str, b: str) -> int | None:
    pa = parse_semver(a)
    pb = parse_semver(b)
    if pa is None or pb is None:
        return None
    if pa < pb:
        return -1
    if pa > pb:
        return 1
    return 0


def is_git_repo(root_dir: Path) -> bool:
    return (root_dir / ".git").exists()


def normalize_update_mirror(raw: str) -> str:
    """Validate and normalize an optional GitHub download mirror prefix.

    Allowed:
    - Empty string (direct / system proxy)
    - `https://host[/path]` (or `https://host/{url}` template)
    - `http://127.0.0.1[:port]...` / `http://localhost[:port]...` for local testing
    """
    val = (raw or "").strip()
    if not val:
        return ""
    if any(ch in val for ch in (" ", "\t", "\r", "\n", '"', "'", "<", ">", ";", "|", "`")):
        raise ValueError("加速前缀包含非法字符，请填写纯 HTTPS 网址。")
    probe = val.replace("{url}", "https://github.com/test")
    parsed = urlparse(probe)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if parsed.username or parsed.password:
        raise ValueError("加速前缀不允许包含账号密码信息。")
    if scheme == "https" and host:
        return val if "{url}" in val else (val if val.endswith("/") else val + "/")
    if scheme == "http" and host in ("127.0.0.1", "localhost"):
        return val if "{url}" in val else (val if val.endswith("/") else val + "/")
    raise ValueError("加速前缀必须以 https:// 开头（例如 https://gh-proxy.com/）。")


def apply_mirror_url(url: str, mirror: str) -> str:
    norm = normalize_update_mirror(mirror)
    if not norm:
        return url
    if "{url}" in norm:
        return norm.replace("{url}", url)
    return norm + url


# ==============================================================================
# Whitelist & Archive Security Verification
# ==============================================================================
def normalize_relpath(raw_name: str) -> str | None:
    """Normalize a zip/relative path and reject any traversal or unsafe pattern."""
    if not raw_name or "\x00" in raw_name:
        return None
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return None
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def is_allowed_update_relpath(raw_name: str) -> bool:
    rel = normalize_relpath(raw_name)
    if not rel:
        return False
    parts = rel.split("/")
    if any(p == "__pycache__" or p == ".git" for p in parts):
        return False
    if Path(rel).suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    if rel.lower().endswith(".private.json"):
        return False
    if rel in FORBIDDEN_TOP_FILES:
        return False
    for bad in FORBIDDEN_DIR_PREFIXES:
        if rel == bad.rstrip("/") or rel.startswith(bad):
            return False
    if rel in ALLOWED_TOP_FILES:
        return True
    return any(rel.startswith(prefix) for prefix in ALLOWED_DIR_PREFIXES)


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 512)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def validate_update_archive(
    archive_path: Path,
    *,
    expected_sha256: str = "",
    require_core_files: bool = True,
) -> dict[str, Any]:
    """Verify SHA-256, zip integrity, Zip-Slip, symlinks, size cap, and path whitelist."""
    if not archive_path.is_file():
        raise ValueError("找不到待校验的更新压缩包。")

    actual_sha = compute_file_sha256(archive_path)
    if expected_sha256:
        exp = expected_sha256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", exp):
            raise ValueError("官方 SHA-256 校验值格式无效，已中止更新。")
        if not hmac.compare_digest(actual_sha, exp):
            raise ValueError(
                f"更新包 SHA-256 校验失败（期望 {exp[:12]}…，实际 {actual_sha[:12]}…），可能下载损坏或镜像异常，已中止安装。"
            )

    if not zipfile.is_zipfile(archive_path):
        raise ValueError("下载的文件不是有效的 Zip 压缩包，已中止更新。")

    entries: list[str] = []
    entry_sizes: dict[str, int] = {}
    total_uncompressed = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"更新压缩包内文件损坏：{bad_member}")

        for info in zf.infolist():
            if info.is_dir():
                continue
            # Reject UNIX symlinks embedded in zip archives
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ValueError(f"更新包包含不安全的符号链接：{info.filename}")

            rel = normalize_relpath(info.filename)
            if not rel or not is_allowed_update_relpath(rel):
                raise ValueError(f"更新包包含不在白名单内的文件路径：{info.filename}")

            total_uncompressed += max(0, int(info.file_size))
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("更新包解压体积超出安全上限，已中止更新。")

            entries.append(rel)
            entry_sizes[rel] = max(0, int(info.file_size))

    entry_set = set(entries)
    if not entry_set:
        raise ValueError("更新压缩包为空，已中止更新。")

    if require_core_files:
        missing = sorted(REQUIRED_CORE_FILES - entry_set)
        if missing:
            raise ValueError(f"更新包缺少核心程序文件：{', '.join(missing[:5])}")

    # Enforce atomic completeness of the bundled H3 prompt skill (never accept partial skill bundles)
    has_any_h3_skill = any(
        f in H3_SKILL_BUNDLE_FILES or f.startswith("studio/skills/h3-prompt-writing/")
        for f in entry_set
    )
    if has_any_h3_skill:
        missing_skill = sorted(H3_SKILL_BUNDLE_FILES - entry_set)
        if missing_skill:
            raise ValueError(
                f"更新包内的 H3 写词规范文件不完整，缺少：{', '.join(missing_skill)}"
            )
        empty_skill = sorted(f for f in H3_SKILL_BUNDLE_FILES if entry_sizes.get(f, 0) <= 0)
        if empty_skill:
            raise ValueError(
                f"更新包内的 H3 写词规范文件为空：{', '.join(empty_skill)}"
            )

    return {
        "sha256": actual_sha,
        "files": sorted(entry_set),
        "file_count": len(entry_set),
        "uncompressed_bytes": total_uncompressed,
    }


# ==============================================================================
# Best Compatible Tela Version Evaluation
# ==============================================================================
def extract_tela_compat_from_text(
    body: str,
    fallback_min: str,
    fallback_best: str,
) -> tuple[str, str]:
    """Parse optional min/best Tela version hints from release notes as a fallback."""
    txt = body or ""
    min_ver = fallback_min
    best_ver = fallback_best

    # Match explicit lines like "Best compatible Tela: v0.4.23" or "最佳兼容 Tela：v0.4.23"
    m_best = re.search(
        r"(?:best\s+compatible\s+tela|最佳兼容\s*tela|recommended\s+tela)[^\n0-9]{0,20}v?(\d+\.\d+\.\d+)",
        txt,
        re.I,
    )
    if m_best:
        best_ver = m_best.group(1)

    m_min = re.search(
        r"(?:min(?:imum)?\s+(?:compatible\s+)?tela|最低(?:完整功能)?要求[^\n0-9]{0,12}tela|tela\s*>=)[^\n0-9]{0,12}v?(\d+\.\d+\.\d+)",
        txt,
        re.I,
    )
    if m_min:
        min_ver = m_min.group(1)

    if parse_semver(best_ver) and parse_semver(min_ver):
        if parse_semver(best_ver) < parse_semver(min_ver):
            best_ver = min_ver
    return min_ver, best_ver


def evaluate_tela_compatibility(
    local_tela_version: str,
    tela_exists: bool,
    *,
    min_tela_version: str,
    best_tela_version: str,
) -> dict[str, Any]:
    min_v = (min_tela_version or "0.4.21").strip().lstrip("vV")
    best_v = (best_tela_version or min_v).strip().lstrip("vV")
    if parse_semver(best_v) and parse_semver(min_v) and parse_semver(best_v) < parse_semver(min_v):
        best_v = min_v
    local_v = (local_tela_version or "").strip().lstrip("vV")
    local_parsed = parse_semver(local_v)
    min_parsed = parse_semver(min_v) or (0, 4, 21)
    best_parsed = parse_semver(best_v) or min_parsed

    if not tela_exists:
        status = "missing"
        summary = f"未检测到 bin/tela.exe，建议安装最佳兼容版 Tela v{best_v} （最低完整功能要求 v{min_v}）。"
    elif local_parsed is None:
        status = "unknown"
        summary = f"已检测到 bin/tela.exe，但未能识别版本号；最佳兼容版本为 Tela v{best_v} （最低完整功能要求 v{min_v}）。"
    elif local_parsed < min_parsed:
        status = "upgrade_required"
        summary = f"当前本机 Tela v{local_v} 低于完整功能要求 v{min_v}，建议升级 bin/tela.exe 至最佳兼容版 v{best_v}。"
    elif local_parsed < best_parsed:
        status = "compatible_upgradable"
        summary = f"当前本机 Tela v{local_v} 已完整兼容全部功能；推荐最佳兼容版 v{best_v} （含 Windows 冷启动提速与最新修复）。"
    else:
        status = "optimal"
        summary = f"当前本机 Tela v{local_v} 已达到最佳兼容版本要求 （推荐 v{best_v}）。"

    return {
        "local_version": local_v,
        "tela_exists": bool(tela_exists),
        "min_version": min_v,
        "best_version": best_v,
        "releases_url": TELA_RELEASES_URL,
        "status": status,
        "summary": summary,
    }


# ==============================================================================
# Remote Release Fetching & Checksum Resolution
# ==============================================================================
def _parse_sha256sums_text(text: str, asset_name: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            fname = parts[-1].lstrip("*")
            if fname == asset_name or Path(fname).name == asset_name:
                return parts[0].lower()
    # Fallback: single hash line
    m = SHA256_RE.search(text or "")
    return m.group(1).lower() if m else ""


def _parse_sha256_from_body(body: str) -> str:
    for line in (body or "").splitlines():
        if "sha-256" in line.lower() or "sha256" in line.lower():
            m = SHA256_RE.search(line)
            if m:
                return m.group(1).lower()
    return ""


def _http_get_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    import requests

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Tela-Studio-Updater",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict):
        raise ValueError("远程更新清单 JSON 结构无效。")
    return data


def _http_get_text(url: str, timeout: float = 8.0) -> str:
    import requests

    headers = {"User-Agent": "Tela-Studio-Updater"}
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def check_remote_release(
    *,
    current_version: str,
    default_min_tela: str,
    default_best_tela: str,
    mirror: str = "",
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Query GitHub Releases (with optional mirror fallback) for the latest Tela Studio release."""
    norm_mirror = normalize_update_mirror(mirror)
    release_data: dict[str, Any] | None = None
    manifest_data: dict[str, Any] | None = None
    api_direct_ok = False
    used_mirror = False
    last_err = ""

    # 1. Prefer official GitHub API directly (authoritative source for release notes + digest)
    try:
        release_data = _http_get_json(GITHUB_API_LATEST, timeout=timeout)
        api_direct_ok = True
    except Exception as exc:
        last_err = str(exc)

    # 2. If direct GitHub API failed and user configured a mirror, fall back to mirrored
    #    update-manifest.json (bypasses GitHub API rate limits and works on standard gh-proxy mirrors)
    if release_data is None and norm_mirror:
        try:
            manifest_url = apply_mirror_url(GITHUB_MANIFEST_LATEST_URL, norm_mirror)
            manifest_data = _http_get_json(manifest_url, timeout=timeout)
            used_mirror = True
        except Exception as exc:
            last_err = str(exc)

    # 3. Also try direct latest manifest if API was rate-limited (403/429) but github.com is reachable
    if release_data is None and manifest_data is None:
        try:
            manifest_data = _http_get_json(GITHUB_MANIFEST_LATEST_URL, timeout=timeout)
        except Exception as exc:
            if not last_err:
                last_err = str(exc)

    if release_data is None and manifest_data is None:
        return {
            "ok": False,
            "status": "offline",
            "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "current_version": current_version,
            "latest_version": "",
            "update_available": False,
            "error": f"暂时无法连接 GitHub 获取最新版本（{last_err[:140]}）",
            "min_tela_version": default_min_tela,
            "best_tela_version": default_best_tela,
            "releases_url": GITHUB_RELEASES_URL,
            "used_mirror": used_mirror,
        }

    # Parse metadata from release_data and/or manifest_data
    latest_version = ""
    asset_name = ""
    asset_url = ""
    asset_size = 0
    release_url = GITHUB_RELEASES_URL
    published_at = ""
    release_notes = ""
    expected_sha256 = ""
    sha256_source = ""
    min_tela = default_min_tela
    best_tela = default_best_tela

    if release_data is not None:
        tag = str(release_data.get("tag_name") or "").strip()
        latest_version = tag.lstrip("vV")
        release_url = str(release_data.get("html_url") or GITHUB_RELEASES_URL)
        published_at = str(release_data.get("published_at") or "")
        release_notes = str(release_data.get("body") or "").strip()
        assets = release_data.get("assets") or []

        zip_asset = None
        manifest_asset = None
        sums_asset = None
        for a in assets:
            if not isinstance(a, dict):
                continue
            name = str(a.get("name") or "")
            low = name.lower()
            if low.startswith("tela-h3-studio-") and low.endswith(".zip"):
                zip_asset = a
            elif low == "update-manifest.json":
                manifest_asset = a
            elif low in ("sha256sums.txt", "sha256sums"):
                sums_asset = a

        if zip_asset:
            asset_name = str(zip_asset.get("name") or "")
            asset_url = str(zip_asset.get("browser_download_url") or "")
            asset_size = int(zip_asset.get("size") or 0)
            # GitHub Releases API exposes `digest: "sha256:<hex>"` natively
            digest = str(zip_asset.get("digest") or "").strip()
            if digest.lower().startswith("sha256:"):
                cand = digest.split(":", 1)[1].strip().lower()
                if re.fullmatch(r"[0-9a-f]{64}", cand):
                    expected_sha256 = cand
                    sha256_source = "github_api_digest"

        # Fetch update-manifest.json asset when available (contains min_tela_version & best_tela_version)
        if manifest_asset and manifest_asset.get("browser_download_url"):
            m_url = str(manifest_asset["browser_download_url"])
            try:
                manifest_data = _http_get_json(
                    apply_mirror_url(m_url, norm_mirror) if norm_mirror else m_url,
                    timeout=timeout,
                )
            except Exception:
                if norm_mirror:
                    try:
                        manifest_data = _http_get_json(m_url, timeout=timeout)
                    except Exception:
                        pass

        # Fetch SHA256SUMS.txt if we still don't have a pinned SHA-256
        if not expected_sha256 and sums_asset and sums_asset.get("browser_download_url"):
            s_url = str(sums_asset["browser_download_url"])
            try:
                sums_txt = _http_get_text(
                    apply_mirror_url(s_url, norm_mirror) if norm_mirror else s_url,
                    timeout=timeout,
                )
                cand = _parse_sha256sums_text(sums_txt, asset_name)
                if cand:
                    expected_sha256 = cand
                    sha256_source = "sha256sums"
            except Exception:
                pass

        # Fallback: parse SHA-256 from official release body
        if not expected_sha256 and release_notes:
            cand = _parse_sha256_from_body(release_notes)
            if cand:
                expected_sha256 = cand
                sha256_source = "release_body"

        min_tela, best_tela = extract_tela_compat_from_text(release_notes, min_tela, best_tela)

    if manifest_data is not None:
        m_ver = str(manifest_data.get("version") or "").strip().lstrip("vV")
        if m_ver and not latest_version:
            latest_version = m_ver
        if not asset_name and manifest_data.get("asset_name"):
            asset_name = str(manifest_data["asset_name"]).strip()
        if not asset_url and latest_version and asset_name:
            asset_url = (
                f"https://github.com/{STUDIO_REPO}/releases/download/"
                f"v{latest_version}/{asset_name}"
            )
        if not asset_size and manifest_data.get("size_bytes"):
            asset_size = int(manifest_data["size_bytes"])
        if not published_at and manifest_data.get("published_at"):
            published_at = str(manifest_data["published_at"])
        if manifest_data.get("min_tela_version"):
            min_tela = str(manifest_data["min_tela_version"]).strip().lstrip("vV")
        if manifest_data.get("best_tela_version"):
            best_tela = str(manifest_data["best_tela_version"]).strip().lstrip("vV")
        if not release_notes and manifest_data.get("notes"):
            release_notes = str(manifest_data["notes"]).strip()
        # Only use manifest sha256 if direct GitHub API digest was not already pinned
        m_sha = str(manifest_data.get("sha256") or "").strip().lower()
        if not expected_sha256 and re.fullmatch(r"[0-9a-f]{64}", m_sha):
            expected_sha256 = m_sha
            sha256_source = "manifest"
        if latest_version and release_url == GITHUB_RELEASES_URL:
            release_url = f"https://github.com/{STUDIO_REPO}/releases/tag/v{latest_version}"

    cmp_res = compare_versions(current_version, latest_version)
    update_available = cmp_res == -1

    # Security rule: only allow 1-click self-update when download URL AND expected SHA-256 exist
    has_verified_sha = bool(re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or ""))
    return {
        "ok": True,
        "status": "update_available" if update_available else "up_to_date",
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "current_version": current_version,
        "latest_version": latest_version,
        "update_available": update_available,
        "asset_name": asset_name,
        "asset_url": asset_url,
        "asset_size": asset_size,
        "expected_sha256": expected_sha256,
        "sha256_source": sha256_source,
        "has_verified_sha256": has_verified_sha,
        "api_direct_ok": api_direct_ok,
        "used_mirror": used_mirror,
        "release_url": release_url,
        "published_at": published_at,
        "release_notes": release_notes[:6000],
        "min_tela_version": min_tela,
        "best_tela_version": best_tela,
        "releases_url": GITHUB_RELEASES_URL,
        "error": "",
    }


def load_cached_check(root_dir: Path, max_age_sec: int = CHECK_CACHE_TTL_SEC) -> dict[str, Any] | None:
    p = get_update_paths(root_dir)["check_cache_file"]
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        ts = float(data.get("_cached_ts") or 0)
        if max_age_sec > 0 and (time.time() - ts) > max_age_sec:
            return None
        return data
    except Exception:
        return None


def save_cached_check(root_dir: Path, payload: dict[str, Any]) -> None:
    paths = get_update_paths(root_dir)
    paths["cache_dir"].mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["_cached_ts"] = time.time()
    tmp = paths["check_cache_file"].with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(paths["check_cache_file"])


# ==============================================================================
# Backup, Download, Staging, Apply & Automatic Rollback
# ==============================================================================
def collect_installed_whitelisted_files(root_dir: Path) -> list[tuple[Path, str]]:
    items: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for name in sorted(ALLOWED_TOP_FILES):
        fp = root_dir / name
        if fp.is_file():
            items.append((fp, name))
            seen.add(name)
    for prefix in ALLOWED_DIR_PREFIXES:
        sub = root_dir / prefix.rstrip("/")
        if not sub.is_dir():
            continue
        for fp in sorted(sub.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(root_dir).as_posix()
            if rel in seen or not is_allowed_update_relpath(rel):
                continue
            seen.add(rel)
            items.append((fp, rel))
    return items


def create_backup(
    root_dir: Path,
    current_version: str,
    *,
    protect: set[str] | None = None,
) -> Path:
    paths = get_update_paths(root_dir)
    backups_dir = paths["backups_dir"]
    backups_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9.]", "", current_version or "0.0.0") or "0.0.0"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = backups_dir / f"backup_v{safe_ver}_{stamp}.zip"
    tmp = dst.with_suffix(".zip.part")

    files = collect_installed_whitelisted_files(root_dir)
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for full, rel in files:
            zf.write(full, arcname=rel)

    with zipfile.ZipFile(tmp, "r") as zf:
        if zf.testzip() is not None:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("备份当前版本失败：备份压缩包自检异常。")

    tmp.replace(dst)
    prune_old_backups(root_dir, keep=MAX_BACKUPS, protect=protect)
    return dst


def prune_old_backups(
    root_dir: Path,
    keep: int = MAX_BACKUPS,
    *,
    protect: set[str] | None = None,
) -> None:
    backups_dir = get_update_paths(root_dir)["backups_dir"]
    if not backups_dir.is_dir():
        return
    protected_names = {str(x) for x in (protect or set()) if x}
    zips = sorted(
        [p for p in backups_dir.glob("backup_v*.zip") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in zips[max(1, keep):]:
        if old.name in protected_names:
            continue
        try:
            old.unlink()
        except OSError:
            pass


def list_backups(root_dir: Path) -> list[dict[str, Any]]:
    backups_dir = get_update_paths(root_dir)["backups_dir"]
    if not backups_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    zips = sorted(
        [p for p in backups_dir.glob("backup_v*.zip") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for p in zips:
        m = BACKUP_NAME_RE.match(p.name)
        ver = m.group(1) if m else ""
        stamp = m.group(2) if m else ""
        created_at = ""
        if stamp:
            try:
                created_at = datetime.datetime.strptime(stamp, "%Y%m%d_%H%M%S").strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            except ValueError:
                created_at = stamp
        out.append({
            "name": p.name,
            "version": ver,
            "created_at": created_at,
            "size_kb": round(p.stat().st_size / 1024.0, 1),
        })
    return out


def download_release_archive(
    url: str,
    dst: Path,
    *,
    mirror: str = "",
    log_cb: Callable[[str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Download the release zip with optional mirror fallback and streaming progress."""
    import requests

    norm_mirror = normalize_update_mirror(mirror)
    candidates: list[tuple[str, str]] = []
    if norm_mirror:
        candidates.append((apply_mirror_url(url, norm_mirror), "加速镜像"))
        candidates.append((url, "GitHub 官方直连"))
    else:
        candidates.append((url, "GitHub 官方直连"))

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    last_err = ""

    for target_url, src_label in candidates:
        if cancel_cb and cancel_cb():
            raise RuntimeError("更新任务已取消")
        if log_cb:
            log_cb(f"⬇ 正在通过 {src_label} 下载更新包...")
        try:
            with requests.get(
                target_url,
                headers={"User-Agent": "Tela-Studio-Updater"},
                stream=True,
                timeout=timeout,
            ) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                done = 0
                last_pct = -20
                with open(tmp, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=128 * 1024):
                        if cancel_cb and cancel_cb():
                            raise RuntimeError("更新任务已取消")
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = int(done * 100 / total)
                            if pct - last_pct >= 20:
                                last_pct = pct
                                if log_cb:
                                    log_cb(f"  → 下载进度：{pct}% ({done // 1024} KB / {total // 1024} KB)")
            if tmp.is_file() and tmp.stat().st_size > 1024:
                tmp.replace(dst)
                return dst
            last_err = "下载文件过小或为空"
        except RuntimeError:
            tmp.unlink(missing_ok=True)
            raise
        except Exception as exc:
            last_err = str(exc)
            tmp.unlink(missing_ok=True)
            if log_cb:
                log_cb(f"  ⚠ {src_label} 下载失败：{exc}")

    raise RuntimeError(f"无法下载更新包（{last_err}），请检查网络代理或在设置中填写 GitHub 加速前缀。")


def stage_archive_for_apply(
    root_dir: Path,
    archive_path: Path,
    *,
    action: str,
    from_version: str,
    to_version: str,
    backup_zip: Path,
    expected_sha256: str = "",
) -> dict[str, Any]:
    """Validate archive, extract into staging directory, and write pending_apply.json."""
    info = validate_update_archive(
        archive_path,
        expected_sha256=expected_sha256,
        require_core_files=True,
    )
    paths = get_update_paths(root_dir)
    staging_dir = paths["staging_dir"]
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=False)
    staging_dir.mkdir(parents=True, exist_ok=True)

    staging_resolved = staging_dir.resolve()
    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel = normalize_relpath(member.filename)
            if not rel or not is_allowed_update_relpath(rel):
                raise ValueError(f"更新包包含非法路径：{member.filename}")
            out_path = (staging_dir / rel).resolve()
            if not out_path.is_relative_to(staging_resolved):
                raise ValueError(f"检测到路径穿越风险：{member.filename}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst)

    old_req = (root_dir / "requirements.txt").read_bytes() if (root_dir / "requirements.txt").is_file() else b""
    new_req = (staging_dir / "requirements.txt").read_bytes() if (staging_dir / "requirements.txt").is_file() else b""
    requirements_changed = bool(new_req) and (old_req != new_req)

    pending = {
        "action": action,
        "from_version": from_version,
        "to_version": to_version,
        "staging_dir": str(staging_dir),
        "backup_zip": str(backup_zip),
        "expected_sha256": info["sha256"],
        "file_count": info["file_count"],
        "requirements_changed": requirements_changed,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    tmp = paths["pending_file"].with_suffix(".tmp")
    tmp.write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(paths["pending_file"])
    return pending


def _write_last_result(root_dir: Path, payload: dict[str, Any]) -> None:
    paths = get_update_paths(root_dir)
    paths["cache_dir"].mkdir(parents=True, exist_ok=True)
    tmp = paths["last_result_file"].with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(paths["last_result_file"])


def read_last_result(root_dir: Path) -> dict[str, Any] | None:
    p = get_update_paths(root_dir)["last_result_file"]
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def mark_last_result_seen(root_dir: Path) -> None:
    data = read_last_result(root_dir)
    if data and not data.get("seen"):
        data["seen"] = True
        _write_last_result(root_dir, data)


def _prune_empty_update_dirs(root_dir: Path) -> None:
    """Remove empty subdirectories strictly under whitelisted update dirs (studio/, docs/)."""
    root_resolved = root_dir.resolve()
    for prefix in ALLOWED_DIR_PREFIXES:
        base = root_dir / prefix.rstrip("/")
        if not base.is_dir():
            continue
        base_resolved = base.resolve()
        for dirpath, _dirnames, _filenames in os.walk(base, topdown=False):
            cur = Path(dirpath)
            cur_resolved = cur.resolve()
            if cur_resolved == base_resolved:
                continue
            if not cur_resolved.is_relative_to(root_resolved):
                continue
            try:
                if not any(cur.iterdir()):
                    cur.rmdir()
            except OSError:
                pass


def _restore_from_backup(root_dir: Path, backup_zip: Path, newly_created: list[Path]) -> None:
    for fp in newly_created:
        try:
            if fp.is_file():
                fp.unlink()
        except OSError:
            pass
    if not backup_zip.is_file():
        _prune_empty_update_dirs(root_dir)
        return
    root_resolved = root_dir.resolve()
    with zipfile.ZipFile(backup_zip, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            rel = normalize_relpath(member.filename)
            if not rel or not is_allowed_update_relpath(rel):
                continue
            dst = (root_dir / rel).resolve()
            if not dst.is_relative_to(root_resolved):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".rb.tmp")
            with zf.open(member, "r") as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(tmp, dst)
    _prune_empty_update_dirs(root_dir)


def _clear_pycache(root_dir: Path) -> None:
    studio_dir = root_dir / "studio"
    if not studio_dir.is_dir():
        return
    for cache_dir in list(studio_dir.rglob("__pycache__")):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir, ignore_errors=True)


def _refresh_requirements(root_dir: Path) -> bool:
    req_file = root_dir / "requirements.txt"
    if not req_file.is_file():
        return True
    cmds = [
        [
            sys.executable, "-m", "pip", "install", "-r", str(req_file),
            "-i", "https://pypi.tuna.tsinghua.edu.cn/simple",
            "--no-warn-script-location",
        ],
        [
            sys.executable, "-m", "pip", "install", "-r", str(req_file),
            "--no-warn-script-location",
        ],
    ]
    for cmd in cmds:
        try:
            proc = subprocess.run(cmd, cwd=str(root_dir), timeout=180)
            if proc.returncode == 0:
                return True
        except Exception:
            pass
    return False


def apply_pending_update(
    root_dir: Path,
    *,
    skip_pip: bool = False,
) -> dict[str, Any]:
    """Atomically apply staged whitelisted files into root_dir with automatic rollback."""
    paths = get_update_paths(root_dir)
    pending_file = paths["pending_file"]
    if not pending_file.is_file():
        return {"ok": False, "error": "没有待应用的更新包。"}

    pending = json.loads(pending_file.read_text(encoding="utf-8"))
    staging_dir = Path(pending.get("staging_dir") or paths["staging_dir"])
    backup_zip = Path(pending.get("backup_zip") or "")
    action = str(pending.get("action") or "apply_update")
    from_ver = str(pending.get("from_version") or "")
    to_ver = str(pending.get("to_version") or "")
    req_changed = bool(pending.get("requirements_changed"))

    # Git-safe update already rewrote the worktree in place; this pending entry only
    # authorizes the supervised/unsupervised restart so the new files are loaded.
    if action == GIT_RESTART_PENDING_ACTION:
        pip_ok = True
        if req_changed and not skip_pip:
            pip_ok = _refresh_requirements(root_dir)
        pending_file.unlink(missing_ok=True)
        paths["check_cache_file"].unlink(missing_ok=True)
        return {
            "ok": True,
            "rolled_back": False,
            "action": action,
            "from_version": from_ver,
            "to_version": to_ver,
            "file_count": 0,
            "requirements_changed": req_changed,
            "pip_ok": pip_ok,
            "applied_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "seen": True,
        }

    if is_git_repo(root_dir):
        pending_file.unlink(missing_ok=True)
        return {"ok": False, "error": "检测到当前目录为 Git 仓库，已拒绝覆盖文件。"}

    if not staging_dir.is_dir():
        pending_file.unlink(missing_ok=True)
        return {"ok": False, "error": "更新暂存目录不存在，已取消应用。"}

    staged_files: list[tuple[Path, str]] = []
    for fp in sorted(staging_dir.rglob("*")):
        if not fp.is_file():
            continue
        rel = fp.relative_to(staging_dir).as_posix()
        if not is_allowed_update_relpath(rel):
            raise ValueError(f"暂存目录包含越界文件：{rel}")
        staged_files.append((fp, rel))

    if not staged_files:
        pending_file.unlink(missing_ok=True)
        return {"ok": False, "error": "更新暂存目录为空，已取消应用。"}

    existing_whitelisted = {rel for _, rel in collect_installed_whitelisted_files(root_dir)}
    root_resolved = root_dir.resolve()
    newly_created: list[Path] = []
    removed_rels: list[str] = []

    try:
        for src_fp, rel in staged_files:
            dst_fp = (root_dir / rel).resolve()
            if not dst_fp.is_relative_to(root_resolved):
                raise ValueError(f"目标路径越界：{rel}")
            existed = dst_fp.exists()
            dst_fp.parent.mkdir(parents=True, exist_ok=True)
            tmp_fp = dst_fp.with_name(dst_fp.name + ".upd.tmp")
            shutil.copy2(src_fp, tmp_fp)
            os.replace(tmp_fp, dst_fp)
            if not existed:
                newly_created.append(dst_fp)

        staged_rels = {rel for _, rel in staged_files}
        stale_rels = sorted(existing_whitelisted - staged_rels)
        for rel in stale_rels:
            if not is_allowed_update_relpath(rel):
                continue
            stale_fp = (root_dir / rel).resolve()
            if not stale_fp.is_relative_to(root_resolved):
                raise ValueError(f"目标路径越界：{rel}")
            if stale_fp.is_file():
                stale_fp.unlink()
                removed_rels.append(rel)
        _prune_empty_update_dirs(root_dir)
    except Exception as exc:
        _restore_from_backup(root_dir, backup_zip, newly_created)
        pending_file.unlink(missing_ok=True)
        shutil.rmtree(staging_dir, ignore_errors=True)
        res = {
            "ok": False,
            "rolled_back": True,
            "action": action,
            "from_version": from_ver,
            "to_version": to_ver,
            "error": f"替换文件失败，已自动回滚至 v{from_ver}：{exc}",
            "applied_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "seen": False,
        }
        _write_last_result(root_dir, res)
        return res

    _clear_pycache(root_dir)
    _prune_empty_update_dirs(root_dir)

    pip_ok = True
    if req_changed and not skip_pip:
        pip_ok = _refresh_requirements(root_dir)

    pending_file.unlink(missing_ok=True)
    shutil.rmtree(staging_dir, ignore_errors=True)
    paths["check_cache_file"].unlink(missing_ok=True)

    res = {
        "ok": True,
        "rolled_back": False,
        "action": action,
        "from_version": from_ver,
        "to_version": to_ver,
        "file_count": len(staged_files),
        "removed_count": len(removed_rels),
        "requirements_changed": req_changed,
        "pip_ok": pip_ok,
        "applied_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "seen": False,
    }
    _write_last_result(root_dir, res)
    return res


# ==============================================================================
# Git Repository Safe Update (fetch upstream tag, never overwrite local edits)
# ==============================================================================
GIT_SAFE_ACTION = "git_safe_update"
GIT_RESTART_PENDING_ACTION = "restart_only"
GIT_UPDATE_REF = "refs/tela-updater/target"
GIT_UPSTREAM_URL = f"https://github.com/{STUDIO_REPO}.git"
GIT_FALLBACK_MIRRORS: tuple[str, ...] = ("https://gh-proxy.com/",)
GIT_FETCH_TIMEOUT_SEC = 240
GIT_LOCAL_TIMEOUT_SEC = 60


def _git_run(
    root_dir: Path,
    args: list[str],
    *,
    timeout: float = GIT_LOCAL_TIMEOUT_SEC,
) -> subprocess.CompletedProcess:
    """Run git non-interactively in `root_dir` and return raw byte streams."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env.setdefault("GIT_ASKPASS", "echo")
    try:
        return subprocess.run(
            ["git", "-C", str(root_dir), "-c", "core.quotepath=false", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("未找到 git 命令，请先安装 Git 并加入 PATH。") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git 命令执行超时（{int(timeout)} 秒），已中止。") from exc


def _git_text(root_dir: Path, args: list[str], *, timeout: float = GIT_LOCAL_TIMEOUT_SEC) -> str:
    proc = _git_run(root_dir, args, timeout=timeout)
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", "replace").strip()


def get_git_update_upstream_url(root_dir: Path) -> str:
    """Resolve the upstream repository URL used for update fetches."""
    url = _git_text(root_dir, ["config", "--get", "remote.upstream.url"])
    if not url.startswith(("https://", "http://")):
        url = GIT_UPSTREAM_URL
    return url


def fetch_git_update_target(
    root_dir: Path,
    tag: str,
    *,
    mirror: str = "",
    log_cb: Callable[[str], None] | None = None,
    timeout: float = GIT_FETCH_TIMEOUT_SEC,
) -> str:
    """Fetch upstream tag `tag` into GIT_UPDATE_REF, trying mirrors then direct."""
    tag = (tag or "").strip()
    if not re.fullmatch(r"v?[0-9A-Za-z._-]{1,40}", tag):
        raise ValueError("更新标签格式无效。")
    if not tag.startswith("v"):
        tag = "v" + tag

    norm_mirror = normalize_update_mirror(mirror)
    base_url = get_git_update_upstream_url(root_dir)
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(url: str, label: str) -> None:
        if url and url not in seen:
            seen.add(url)
            candidates.append((url, label))

    if norm_mirror:
        _add(apply_mirror_url(base_url, norm_mirror), "自定义加速镜像")
    _add(base_url, "GitHub 官方")
    for fallback in GIT_FALLBACK_MIRRORS:
        _add(apply_mirror_url(base_url, fallback), "公共镜像")

    refspec = f"+refs/tags/{tag}:{GIT_UPDATE_REF}"
    last_err = ""
    for url, label in candidates:
        if log_cb:
            log_cb(f"→ 正在通过 {label} 拉取上游仓库标签 {tag}...")
        try:
            proc = _git_run(
                root_dir,
                ["fetch", "--no-tags", "--force", url, refspec],
                timeout=timeout,
            )
        except RuntimeError as exc:
            last_err = str(exc)
            if log_cb:
                log_cb(f"  ⚠ {label} 拉取失败：{last_err[:200]}")
            continue
        if proc.returncode == 0:
            resolved = _git_text(root_dir, ["rev-parse", "--verify", f"{GIT_UPDATE_REF}^{{commit}}"])
            if resolved:
                return GIT_UPDATE_REF
            last_err = "拉取成功但无法解析上游标签提交"
        else:
            err_lines = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            last_err = err_lines[-1] if err_lines else f"exit {proc.returncode}"
        if log_cb:
            log_cb(f"  ⚠ {label} 拉取失败：{last_err[:200]}")
    raise RuntimeError(f"无法从上游仓库拉取更新标签 {tag}（{last_err[:200]}），已中止更新。")

def _git_blob(root_dir: Path, rev: str, rel: str) -> bytes | None:
    proc = _git_run(root_dir, ["cat-file", "-p", f"{rev}:{rel}"], timeout=30)
    if proc.returncode != 0:
        return None
    return proc.stdout


def _git_diff_name_status(root_dir: Path, base: str, target: str) -> list[tuple[str, str]]:
    proc = _git_run(root_dir, ["diff", "--no-renames", "--name-status", "-z", base, target], timeout=90)
    if proc.returncode != 0:
        raise RuntimeError("读取上游仓库差异失败，已中止更新。")
    parts = proc.stdout.split(b"\0")
    entries: list[tuple[str, str]] = []
    i = 0
    while i + 1 < len(parts):
        status = parts[i].decode("utf-8", "replace").strip()[:1]
        path = parts[i + 1].decode("utf-8", "replace")
        i += 2
        if status and path:
            entries.append((status, path))
    return entries


def _git_worktree_dirty_paths(root_dir: Path) -> set[str]:
    """Every path with uncommitted worktree changes, including untracked files."""
    proc = _git_run(root_dir, ["status", "--porcelain=v1", "-z", "--untracked-files=all"], timeout=60)
    if proc.returncode != 0:
        raise RuntimeError("读取本地工作区状态失败，已中止更新以保护本地修改。")
    dirty: set[str] = set()
    parts = proc.stdout.split(b"\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy = entry[:2].decode("ascii", "replace")
        rel = entry[3:].decode("utf-8", "replace")
        dirty.add(rel)
        if "R" in xy or "C" in xy:
            if i < len(parts):
                orig = parts[i].decode("utf-8", "replace")
                i += 1
                if orig:
                    dirty.add(orig)
    return dirty


def _to_lf(data: bytes) -> bytes:
    """Normalize CRLF/CR to LF so Windows git checkouts (core.autocrlf=true) compare cleanly."""
    if b"\r" not in data:
        return data
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _match_eol(data: bytes, like: bytes | None) -> bytes:
    """Write merged upstream bytes using the local file's line-ending convention."""
    if like and b"\r\n" in like and b"\r\n" not in data:
        return data.replace(b"\n", b"\r\n")
    return data


def _three_way_merge_json(local_bytes: bytes, base_bytes: bytes, upstream_bytes: bytes) -> bytes | None:
    """Key-wise 3-way merge for flat JSON translation dictionaries.

    Returns merged LF JSON bytes, or None when a key was changed differently on both sides
    (caller keeps the local file and saves the upstream copy for review).
    """
    try:
        local = json.loads(_to_lf(local_bytes).decode("utf-8"))
        base = json.loads(_to_lf(base_bytes).decode("utf-8"))
        upstream = json.loads(_to_lf(upstream_bytes).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not (isinstance(local, dict) and isinstance(base, dict) and isinstance(upstream, dict)):
        return None
    merged = dict(local)
    for key, up_val in upstream.items():
        if key in base and base[key] == up_val:
            continue
        if key not in local:
            merged[key] = up_val
        elif local[key] == up_val or (key in base and local[key] == base[key]):
            merged[key] = up_val
        else:
            return None
    merged_bytes = (json.dumps(merged, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return _match_eol(merged_bytes, local_bytes)


def _three_way_merge_text(local_bytes: bytes, base_bytes: bytes, upstream_bytes: bytes) -> tuple[bytes, bool]:
    """3-way merge with git merge-file. Returns (content, has_conflict); content is local on conflict.

    Inputs are compared as LF bytes regardless of working-tree CRLF conversion; returned
    content keeps the local file's line-ending style.
    """
    raw_local = local_bytes
    local_bytes = _to_lf(local_bytes)
    base_bytes = _to_lf(base_bytes)
    upstream_bytes = _to_lf(upstream_bytes)
    if b"\x00" in local_bytes or b"\x00" in base_bytes or b"\x00" in upstream_bytes:
        # Binary file: keep local unless local is unchanged from base.
        if local_bytes == base_bytes:
            return _match_eol(upstream_bytes, raw_local), False
        return raw_local, True
    with tempfile.TemporaryDirectory(prefix="tela-merge-") as td:
        d = Path(td)
        p_local = d / "local"
        p_base = d / "base"
        p_upstream = d / "upstream"
        p_local.write_bytes(local_bytes)
        p_base.write_bytes(base_bytes)
        p_upstream.write_bytes(upstream_bytes)
        proc = _git_run(
            d,
            ["merge-file", "-p", "--marker-size=7", str(p_local), str(p_base), str(p_upstream)],
            timeout=30,
        )
        if proc.returncode == 0:
            return _match_eol(proc.stdout, raw_local), False
        if proc.returncode > 0:
            return raw_local, True
    raise RuntimeError("自动合并执行失败，已保留本地文件不变。")


def _save_preserved_copy(preserved_root: Path, root_dir: Path, rel: str, data: bytes) -> str:
    dst = preserved_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(dst)
    try:
        return dst.resolve().relative_to(root_dir.resolve()).as_posix()
    except ValueError:
        return str(dst)


def apply_git_safe_update(
    root_dir: Path,
    target_ref: str = GIT_UPDATE_REF,
    *,
    from_version: str = "",
    to_version: str = "",
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Apply upstream differences from `target_ref` while preserving every local modification.

    Rules:
    - Only whitelisted update paths are touched; configs, models, outputs and presets stay untouched.
    - Files the user never modified are updated (or deleted when upstream deleted them).
    - Files with uncommitted edits, local commits, or untracked content are 3-way merged when clean;
      otherwise the local file is kept byte-for-byte and the upstream copy is saved for manual review.
    """
    root_dir = Path(root_dir).resolve()

    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    if not is_git_repo(root_dir):
        raise RuntimeError("当前目录不是 Git 仓库，无法执行仓库安全更新。")
    head = _git_text(root_dir, ["rev-parse", "HEAD"])
    target = _git_text(root_dir, ["rev-parse", "--verify", f"{target_ref}^{{commit}}"])
    if not head or not target:
        raise RuntimeError("无法解析本地或上游提交，已中止更新。")

    base_result: dict[str, Any] = {
        "ok": True,
        "action": GIT_SAFE_ACTION,
        "from_version": from_version,
        "to_version": to_version,
        "updated": [],
        "merged": [],
        "deleted": [],
        "preserved": [],
        "protected_skipped": [],
        "preserved_dir": "",
        "backup_name": "",
        "app_updated": False,
        "requirements_changed": False,
        "changed_count": 0,
        "applied_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if head == target:
        return base_result

    mb = _git_run(root_dir, ["merge-base", "HEAD", target])
    base = mb.stdout.decode("utf-8", "replace").strip() if mb.returncode == 0 else ""
    if not base:
        raise RuntimeError("无法确定本地仓库与上游版本的共同祖先，已中止更新以保护本地内容。")

    entries = _git_diff_name_status(root_dir, base, target)
    committed_proc = _git_run(root_dir, ["diff", "--name-only", "-z", base, "HEAD"])
    committed_custom: set[str] = set()
    if committed_proc.returncode == 0:
        committed_custom = {
            p.decode("utf-8", "replace")
            for p in committed_proc.stdout.split(b"\0")
            if p
        }
    dirty = _git_worktree_dirty_paths(root_dir)

    updates: list[tuple[str, bytes]] = []
    merged: list[str] = []
    deletes: list[str] = []
    preserved: list[dict[str, str]] = []
    protected: list[str] = []
    preserved_root = get_update_paths(root_dir)["updates_dir"] / "preserved" / (to_version or "target")

    for status, raw_path in entries:
        rel = normalize_relpath(raw_path)
        if not rel or not is_allowed_update_relpath(rel):
            protected.append(raw_path)
            continue
        local_path = root_dir / rel
        customized = rel in dirty or rel in committed_custom

        if status == "D":
            if customized:
                preserved.append({"path": rel, "reason": "local_modified"})
            elif local_path.is_file():
                deletes.append(rel)
            continue

        upstream_bytes = _git_blob(root_dir, target, rel)
        if upstream_bytes is None:
            continue

        if not customized:
            if local_path.is_file() and _to_lf(local_path.read_bytes()) == _to_lf(upstream_bytes):
                continue
            updates.append((rel, _match_eol(upstream_bytes, local_path.read_bytes() if local_path.is_file() else None)))
            continue

        if not local_path.is_file():
            preserved.append({"path": rel, "reason": "local_deleted"})
            continue
        local_bytes = local_path.read_bytes()
        base_bytes = _git_blob(root_dir, base, rel)
        if base_bytes is None:
            saved = _save_preserved_copy(preserved_root, root_dir, rel, upstream_bytes)
            preserved.append({"path": rel, "reason": "local_untracked", "saved": saved})
            continue
        if _to_lf(base_bytes) == _to_lf(upstream_bytes):
            continue
        if rel.lower().endswith(".json"):
            json_merged = _three_way_merge_json(local_bytes, base_bytes, upstream_bytes)
            if json_merged is None:
                saved = _save_preserved_copy(preserved_root, root_dir, rel, upstream_bytes)
                preserved.append({"path": rel, "reason": "merge_conflict", "saved": saved})
                continue
            if json_merged != local_bytes:
                merged.append(rel)
                updates.append((rel, json_merged))
            continue
        merged_bytes, conflict = _three_way_merge_text(local_bytes, base_bytes, upstream_bytes)
        if conflict:
            saved = _save_preserved_copy(preserved_root, root_dir, rel, upstream_bytes)
            preserved.append({"path": rel, "reason": "merge_conflict", "saved": saved})
            continue
        if merged_bytes != local_bytes:
            merged.append(rel)
            updates.append((rel, merged_bytes))

    backup_name = ""
    root_resolved = root_dir.resolve()
    if updates or deletes:
        if log:
            log(f"→ 正在备份当前版本 v{from_version or '?'}（不改动配置、模型与输出作品）...")
        backup = create_backup(root_dir, from_version or "0.0.0")
        backup_name = backup.name

        for rel in deletes:
            fp = (root_dir / rel).resolve()
            if not fp.is_relative_to(root_resolved):
                continue
            if fp.is_file():
                fp.unlink()
                parent = fp.parent
                while parent != root_resolved and parent.is_relative_to(root_resolved):
                    try:
                        parent.rmdir()
                    except OSError:
                        break
                    parent = parent.parent
            log(f"  ✓ 已删除上游移除的文件：{rel}")

        for rel, data in updates:
            fp = (root_dir / rel).resolve()
            if not fp.is_relative_to(root_resolved):
                raise ValueError(f"目标路径越界：{rel}")
            fp.parent.mkdir(parents=True, exist_ok=True)
            tmp = fp.with_name(fp.name + ".gitupd.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, fp)
        _clear_pycache(root_dir)

    merged_set = set(merged)
    updated_only = [rel for rel, _ in updates if rel not in merged_set]
    changed = set(updated_only) | merged_set | set(deletes)
    integrity_resigned = False
    if changed:
        integrity_resigned = _resign_integrity_manifest_if_needed(root_dir, changed, log)
    base_result.update({
        "updated": updated_only,
        "merged": merged,
        "deleted": deletes,
        "preserved": preserved,
        "protected_skipped": protected,
        "preserved_dir": (
            preserved_root.relative_to(root_dir).as_posix() if preserved and preserved_root.exists() else ""
        ),
        "backup_name": backup_name,
        "app_updated": "studio/app.py" in changed,
        "requirements_changed": "requirements.txt" in changed,
        "changed_count": len(changed),
        "integrity_resigned": integrity_resigned,
    })
    return base_result


def _resign_integrity_manifest_if_needed(
    root_dir: Path,
    changed: set[str],
    log: Callable[[str], None] | None = None,
) -> bool:
    """Re-signs integrity_manifest.json when local custom builds touch protected files.

    Only runs when the repo carries a local signing key (.keys/studio_integrity_private.json)
    and tools/sign_integrity.py, so stock installs keep the official manifest untouched.
    """
    signer = root_dir / "tools" / "sign_integrity.py"
    key_file = root_dir / ".keys" / "studio_integrity_private.json"
    if not signer.is_file() or not key_file.is_file():
        return False
    watched = {
        "studio/integrity_manifest.json",
        "studio/core/integrity_guard.py",
        "tools/sign_integrity.py",
    }
    try:
        from studio.core.integrity_guard import PROTECTED_RELATIVE_PATHS

        watched.update(PROTECTED_RELATIVE_PATHS)
    except Exception:
        pass
    if not (changed & watched):
        return False
    if log:
        log("→ 检测到核心受保护文件变更，正在重新签署完整性校验清单...")
    try:
        proc = subprocess.run(
            [sys.executable, str(signer)],
            cwd=str(root_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except Exception as exc:
        if log:
            log(f"  ! 重新签名失败（不影响文件更新）：{exc}")
        return False
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        if log:
            log(f"  ! 重新签名失败（代码 {proc.returncode}）：{detail[-1] if detail else ''}")
        return False
    if log:
        log("  ✓ 完整性校验清单已用本地密钥重新签署")
    return True


def write_git_update_result(root_dir: Path, result: dict[str, Any]) -> None:
    payload = dict(result)
    payload["kind"] = "git_update"
    payload["seen"] = False
    _write_last_result(root_dir, payload)


def write_git_restart_pending(
    root_dir: Path,
    *,
    from_version: str,
    to_version: str,
    requirements_changed: bool = False,
    changed_count: int = 0,
) -> Path:
    paths = get_update_paths(root_dir)
    paths["pending_file"].parent.mkdir(parents=True, exist_ok=True)
    pending = {
        "action": GIT_RESTART_PENDING_ACTION,
        "from_version": from_version,
        "to_version": to_version,
        "staging_dir": "",
        "backup_zip": "",
        "expected_sha256": "",
        "file_count": int(changed_count),
        "requirements_changed": bool(requirements_changed),
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    tmp = paths["pending_file"].with_suffix(".tmp")
    tmp.write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(paths["pending_file"])
    return paths["pending_file"]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Tela Studio updater CLI helper.")
    parser.add_argument("--apply", action="store_true", help="Apply staged pending update.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--skip-pip", action="store_true", help="Skip pip refresh.")
    args = parser.parse_args(argv)
    if args.apply:
        res = apply_pending_update(args.root.resolve(), skip_pip=args.skip_pip)
        if res.get("ok"):
            removed = int(res.get("removed_count") or 0)
            removed_note = f", pruned {removed} stale" if removed else ""
            print(f"[Tela Updater] Applied {res.get('action')}: v{res.get('from_version')} -> v{res.get('to_version')} ({res.get('file_count')} files{removed_note})")
            return 0
        print(f"[Tela Updater] Failed: {res.get('error')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
