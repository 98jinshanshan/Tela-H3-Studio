# -*- coding: utf-8 -*-
"""git-safe update engine (D5 migration out of studio/updater.py).

The ~518-line "Git Repository Safe Update" block (3-way merge, whitelist,
backups, fetch, resign helper) is moved verbatim from the protected file
`studio/updater.py` into this plugin so the official baseline stays pristine
(TDK-1 §7 step 3/4: 9 protected files untouched, official signature kept).

Official-only helpers (is_git_repo, normalize_relpath, whitelist, create_backup,
get_update_paths, _write_last_result, _clear_pycache, mirror helpers) are still
read from studio.updater at runtime via _upd(); everything git-safe-specific
lives here. Resign only runs when a local key exists (.keys/ + tools/sign),
so a stock/official install never rewrites the official manifest.

Consumers: plugins/update-git-safe/server.py (state/apply endpoints).
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

GIT_UPSTREAM_URL = "https://github.com/panxxpan/Tela-H3-Studio.git"

_UPD: Any = None

# Fetch candidate order: custom mirror -> GitHub official (proxy-stripped) ->
# public mirrors. The official attempt runs with HTTP(S) proxy variables
# removed because an injected local proxy can 502 CONNECT tunnels to
# github.com even when direct egress works fine.
GIT_FALLBACK_MIRRORS_ORDERED: tuple[tuple[str, str], ...] = (
    ("https://gh-proxy.com/", "公共镜像 gh-proxy"),
    ("https://ghfast.top/", "公共镜像 ghfast"),
    ("https://ghproxy.net/", "公共镜像 ghproxy"),
)


def _upd() -> Any:
    """studio.updater module (sys.path must already include the Tela root)."""
    global _UPD
    if _UPD is None:
        import studio.updater as updater  # type: ignore

        _UPD = updater
    return _UPD


# ==============================================================================
# Git Repository Safe Update (fetch upstream tag, never overwrite local edits)
# ==============================================================================
GIT_SAFE_ACTION = "git_safe_update"
GIT_RESTART_PENDING_ACTION = "restart_only"
GIT_UPDATE_REF = "refs/tela-updater/target"
GIT_FALLBACK_MIRRORS: tuple[str, ...] = ("https://gh-proxy.com/",)
GIT_FETCH_TIMEOUT_SEC = 240
GIT_LOCAL_TIMEOUT_SEC = 60


def _git_run(
    root_dir: Path,
    args: list[str],
    *,
    timeout: float = GIT_LOCAL_TIMEOUT_SEC,
    clean_env: bool = False,
) -> subprocess.CompletedProcess:
    """Run git non-interactively in `root_dir` and return raw byte streams.

    ``clean_env=True`` strips HTTP(S) proxy variables: when the shell carries
    an injected proxy (e.g. ``127.0.0.1:64746``) that proxy can 502 CONNECT
    tunnels to github.com even though direct egress works — used for the
    GitHub-official fetch attempt so the proxy can never break it.
    """
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env.setdefault("GIT_ASKPASS", "echo")
    if clean_env:
        for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                    "all_proxy", "ALL_PROXY"):
            env.pop(key, None)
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

    upd = _upd()
    norm_mirror = upd.normalize_update_mirror(mirror)
    base_url = get_git_update_upstream_url(root_dir)
    candidates: list[tuple[str, str, bool]] = []  # (url, label, clean_env)

    def _add(url: str, label: str, clean_env: bool = False) -> None:
        if url and not any(url == c[0] for c in candidates):
            candidates.append((url, label, clean_env))

    if norm_mirror:
        _add(upd.apply_mirror_url(base_url, norm_mirror), "自定义加速镜像")
    # GitHub official with proxies stripped: an injected local proxy may 502
    # CONNECT tunnels to github.com while direct egress works fine.
    _add(base_url, "GitHub 官方", clean_env=True)
    for fallback, label in GIT_FALLBACK_MIRRORS_ORDERED:
        _add(upd.apply_mirror_url(base_url, fallback), label)

    refspec = f"+refs/tags/{tag}:{GIT_UPDATE_REF}"
    last_err = ""
    for url, label, clean_env in candidates:
        if log_cb:
            log_cb(f"→ 正在通过 {label} 拉取上游仓库标签 {tag}...")
        try:
            proc = _git_run(
                root_dir,
                ["fetch", "--no-tags", "--force", url, refspec],
                timeout=timeout,
                clean_env=clean_env,
            )
        except RuntimeError as exc:
            last_err = str(exc)
            if log_cb:
                log_cb(f"  ⚠ {label} 拉取失败：{last_err[:200]}")
            continue
        if proc.returncode == 0:
            resolved = _git_text(root_dir, ["rev-parse", "--verify", f"{GIT_UPDATE_REF}^{{commit}}"])
            if resolved:
                if log_cb:
                    log_cb(f"  ✓ 已通过 {label} 拉取标签 {tag}")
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

    upd = _upd()
    if not upd.is_git_repo(root_dir):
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
    preserved_root = upd.get_update_paths(root_dir)["updates_dir"] / "preserved" / (to_version or "target")

    for status, raw_path in entries:
        rel = upd.normalize_relpath(raw_path)
        if not rel or not upd.is_allowed_update_relpath(rel):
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
        backup = upd.create_backup(root_dir, from_version or "0.0.0")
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
        upd._clear_pycache(root_dir)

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
    _upd()._write_last_result(root_dir, payload)


def write_git_restart_pending(
    root_dir: Path,
    *,
    from_version: str,
    to_version: str,
    requirements_changed: bool = False,
    changed_count: int = 0,
) -> Path:
    paths = _upd().get_update_paths(root_dir)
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



def restart_pending_file(root_dir: Path) -> Path:
    """Path of the supervised-restart pending file written after an apply."""
    return _upd().get_update_paths(root_dir)["pending_file"]
