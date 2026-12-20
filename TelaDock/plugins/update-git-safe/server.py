# -*- coding: utf-8 -*-
"""update-git-safe plugin (D3 migration, D5 self-contained): git 3-way safe update.

Migration target from TDK-1 §2: the legacy git-safe update capability runs as a
Dock plugin. D5 (基线归零) moved the whole git-safe engine out of the protected
`studio/updater.py` into this plugin's own `git_safe.py`, so the official
baseline stays pristine and the official signature is never rewritten.

Dock lifecycle around the engine:

  1. drain the engine (state=draining stops new work / probing),
  2. fetch the upstream tag into refs/tela-updater/target (network step),
  3. apply_git_safe_update() — whitelist-only, 3-way merge, local preserved,
  4. write the run record (outputs/cache/update_last_result.json),
  5. write the supervised-restart pending file (official apply_pending_update
     consumes it on the official `restart_only` path... which is official-only;
     see _schedule_restart below — the Dock restarts the engine itself),
  6. publish update.started/progress/done|failed on the host event bus,
  7. resume the engine (probe -> ready) so Dock reconnects automatically.

Endpoints:
  GET  /__dock/api/update-git-safe/state    repo/branch/last-result/backups
  POST /__dock/api/update-git-safe/apply    {tag?, ref?, mirror?, ...} -> 202

The 9 protected Tela files are never touched by this plugin directly; the
updater's whitelist skips non-update paths and preserves local modifications.
"""

from __future__ import annotations

import asyncio
import importlib.util as _ilu
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from dock.config import DOCK_ROOT

PID = "update-git-safe"

_UPDATER: Any = None
_UPDATER_ROOT: str = ""
_GIT_SAFE: Any = None


def _load_modules(root: Path) -> tuple[Any, Any]:
    """Load (studio.updater, git_safe) for the Tela root.

    studio.updater is imported from the Tela install root (official helpers:
    is_git_repo, whitelist, create_backup, read_last_result, ...). The
    git-safe engine itself ships with this plugin (git_safe.py) — D5 moved it
    out of the protected updater so an official baseline needs no local edits.
    """
    global _UPDATER, _UPDATER_ROOT, _GIT_SAFE
    if _UPDATER is not None and _UPDATER_ROOT == str(root):
        return _UPDATER, _GIT_SAFE
    for candidate in (root, DOCK_ROOT.parent):
        if not (candidate / "studio" / "updater.py").is_file():
            continue
        if str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
        import studio.updater as updater  # type: ignore

        _spec = _ilu.spec_from_file_location(
            "teladock_plugin_update_git_safe_engine",
            Path(__file__).resolve().with_name("git_safe.py"))
        engine: Any = _ilu.module_from_spec(_spec)
        assert _spec and _spec.loader
        _spec.loader.exec_module(engine)

        _UPDATER = updater
        _GIT_SAFE = engine
        _UPDATER_ROOT = str(root)
        return updater, engine
    raise HTTPException(409, detail="studio/updater.py not found under tela_root")


def _pid_listening(port: int) -> int:
    """PID of the process listening on 127.0.0.1:port (Windows netstat)."""
    import subprocess as _sp
    if not port:
        return 0
    try:
        proc = _sp.run(["netstat", "-ano", "-p", "tcp"],
                       stdout=_sp.PIPE, stderr=_sp.DEVNULL,
                       timeout=10, creationflags=0x08000000)
    except Exception:  # noqa: BLE001
        return 0
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if "LISTENING" not in line:
            continue
        cols = line.split()
        if len(cols) >= 5 and cols[1].endswith(f":{port}"):
            try:
                return int(cols[4])
            except ValueError:
                return 0
    return 0


def register(host) -> None:  # noqa: ANN001
    state: dict[str, Any] = {"busy": False, "task": None, "last_error": "",
                             "progress": {"stage": "idle", "pct": 0, "detail": ""}}

    def _root() -> Path:
        return Path(host.cfg.tela_root).resolve()

    def _publish(topic: str, data: dict[str, Any],
                 loop: asyncio.AbstractEventLoop | None = None) -> None:
        def _emit() -> None:
            asyncio.ensure_future(host.events.publish(topic, data))

        target = loop
        if target is None:
            try:
                target = asyncio.get_running_loop()
            except RuntimeError:
                return  # no loop (sync context) — record still lands in last_result
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is target:
            _emit()
        else:  # called from a worker thread (log_cb inside to_thread)
            target.call_soon_threadsafe(_emit)

    async def get_state() -> dict[str, Any]:
        root = _root()
        out: dict[str, Any] = {
            "plugin": PID,
            "busy": state["busy"],
            "last_error": state["last_error"],
            "progress": dict(state.get("progress") or
                             {"stage": "idle", "pct": 0, "detail": ""}),
            "is_git_repo": False,
            "branch": None,
            "head": None,
            "upstream_url": None,
            "target_ref": None,
            "target_exists": False,
            "last_result": None,
            "backups": [],
        }
        if not (root / ".git").exists():
            return out
        upd, eng = _load_modules(root)
        out["is_git_repo"] = True
        out["branch"] = eng._git_text(root, ["rev-parse", "--abbrev-ref", "HEAD"]) or None
        out["head"] = eng._git_text(root, ["rev-parse", "--short", "HEAD"]) or None
        out["upstream_url"] = eng.get_git_update_upstream_url(root)
        out["target_ref"] = eng.GIT_UPDATE_REF
        out["target_exists"] = bool(
            eng._git_text(root, ["rev-parse", "--verify", f"{eng.GIT_UPDATE_REF}^{{commit}}"])
        )
        out["last_result"] = upd.read_last_result(root)
        out["backups"] = upd.list_backups(root)
        return out

    async def apply(request: Request) -> Any:
        root = _root()
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - empty body
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(400, detail="JSON object body required")
        upd, eng = _load_modules(root)
        if not upd.is_git_repo(root):
            raise HTTPException(400, detail="tela_root is not a git repository")
        if state["busy"]:
            raise HTTPException(409, detail="an update is already running")
        ref = str(body.get("ref") or "").strip()
        tag = str(body.get("tag") or "").strip()
        mirror = str(body.get("mirror") or "").strip()
        # Current version: studio.updater does NOT export STUDIO_VERSION (it
        # lives in studio.app / studio.core.context). Without the fallback the
        # current version arrives empty, check_remote_release then reports
        # update_available=False and every update misfires as "already latest".
        from_version = str(body.get("from_version") or "")
        if not from_version:
            try:
                from studio.core.context import STUDIO_VERSION as _CUR_VER
                from_version = str(_CUR_VER or "")
            except Exception:  # noqa: BLE001
                from_version = ""
            if not from_version and hasattr(upd, "STUDIO_VERSION"):
                from_version = str(upd.STUDIO_VERSION or "")
        if not ref and not tag:
            # No explicit target: discover the latest official release tag,
            # mirroring the pre-D5 official _worker_git_safe_update flow.
            info = await asyncio.to_thread(
                upd.check_remote_release,
                current_version=from_version,
                default_min_tela="", default_best_tela="",
                mirror=mirror, timeout=12.0,
            )
            if not info.get("ok"):
                raise HTTPException(400, detail=str(
                    info.get("error") or "暂时无法连接 GitHub 获取更新信息。"))
            if not info.get("update_available"):
                return {"ok": True, "started": False, "already_latest": True,
                        "to_version": info.get("latest_version") or ""}
            tag = f"v{str(info['latest_version']).strip().lstrip('vV')}"
        if ref and not eng._git_text(root, ["rev-parse", "--verify", f"{ref}^{{commit}}"]):
            raise HTTPException(400, detail=f"ref not found: {ref}")
        to_version = str(body.get("to_version") or tag or ref).lstrip("vV")

        # Drain the engine so no job is mid-flight while files swap underneath.
        prev_state = host.engine.state
        if prev_state in ("ready", "busy", "warming"):
            host.engine._set_state("draining", "git-safe update")

        state.update({"busy": True, "last_error": ""})
        _publish("update.started", {"plugin": PID, "tag": tag or "", "ref": ref or ""})

        loop_holder: dict[str, asyncio.AbstractEventLoop | None] = {"loop": None}

        def log(msg: str) -> None:
            # Runs inside to_thread — hop back onto the main loop.
            _publish("update.progress", {"plugin": PID, "message": msg},
                     loop=loop_holder["loop"])
            _progress_stage(msg)

        def _progress_stage(msg: str) -> None:
            """Fold the log line into the visible progress state (for UI polling)."""
            text = str(msg)
            if "正在通过" in text or "拉取" in text:
                stage, pct = "fetching", 25
            elif "比对上游差异" in text or "三方" in text or "合并" in text:
                stage, pct = "merging", 60
            elif "备份" in text:
                stage, pct = "backing_up", 80
            elif text.startswith("→ 正在核对") or "元数据" in text:
                stage, pct = "checking", 10
            else:
                stage = str(state.get("progress", {}).get("stage") or "working")
                pct = int(state.get("progress", {}).get("pct") or 15)
            state["progress"] = {"stage": stage, "pct": pct, "detail": text[:160]}

        state["progress"] = {"stage": "checking", "pct": 5,
                             "detail": "准备安全拉取上游仓库更新…"}

        async def runner() -> None:
            loop = asyncio.get_running_loop()
            loop_holder["loop"] = loop
            try:
                target = ref or eng.GIT_UPDATE_REF
                if not ref and tag:
                    target = await asyncio.to_thread(
                        eng.fetch_git_update_target, root, tag,
                        mirror=mirror, log_cb=log,
                    )
                result = await asyncio.to_thread(
                    eng.apply_git_safe_update, root, target,
                    from_version=from_version, to_version=to_version, log_cb=log,
                )
                eng.write_git_update_result(root, result)
                state["last_error"] = ""

                # ---- restart the engine so the new code actually loads ----
                # Files swapped underneath a live process; without a restart
                # the UI keeps serving the OLD build and the update looks
                # like it never happened. Two paths:
                #   a) engine is Dock-managed (pid owned by Dock) -> stop +
                #      ensure_started relaunches run_tela.py --worker;
                #   b) engine runs standalone (pid 0 / not ours) -> kill the
                #      listening process tree, then ensure_started relaunches.
                # Skipped entirely when no engine is running (state off, no
                # pid, no port) so tests / idle installs never spawn one.
                restarted = False
                engine_up = (
                    host.engine.state in ("ready", "busy", "warming", "draining")
                    or bool(host.engine.pid)
                    or bool(host.engine.tela_port)
                )
                try:
                    if not engine_up:
                        state["progress"] = {"stage": "done", "pct": 100,
                                             "detail": "更新已写入（引擎当前未运行，下次启动即生效）"}
                    else:
                        state["progress"] = {"stage": "restarting", "pct": 92,
                                             "detail": "更新完成，正在重启引擎加载新版本…"}
                        _publish("update.progress",
                                 {"plugin": PID, "message": "更新完成，正在重启引擎…"},
                                 loop)
                        managed = bool(host.engine.pid) and host.engine._proc \
                            and host.engine._proc.poll() is None
                        if managed:
                            await host.engine.stop()
                        else:
                            # standalone engine (started by the .bat / manual run):
                            # kill whatever listens on the engine port so the
                            # relaunch can rebind it.
                            port_now = host.engine.tela_port or 0
                            victim = _pid_listening(port_now)
                            if victim and victim != os.getpid():
                                import subprocess as _sp
                                if os.name == "nt":
                                    _sp.run(["taskkill", "/F", "/T", "/PID", str(victim)],
                                            stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                                            check=False, creationflags=0x08000000)
                                else:
                                    import signal as _sig
                                    try:
                                        os.kill(victim, _sig.SIGTERM)
                                    except OSError:
                                        pass
                                # Wait until the port is really free, otherwise
                                # ensure_started's probe would adopt the dying
                                # old process and serve stale code.
                                for _ in range(20):
                                    await asyncio.sleep(0.5)
                                    if _pid_listening(port_now) != victim:
                                        break
                            host.engine.tela_port = 0
                            host.engine.pid = 0
                        snap = await host.engine.ensure_started()
                        restarted = snap.get("state") == "ready"
                        if restarted:
                            state["progress"] = {"stage": "done", "pct": 100,
                                                 "detail": "引擎已重启并加载新版本"}
                        else:
                            state["progress"] = {"stage": "done", "pct": 100,
                                                 "detail": "更新已写入；引擎重启未就绪，"
                                                           f"请手动重启（{snap.get('reason') or '原因未知'}）"}
                except Exception as rex:  # noqa: BLE001
                    state["progress"] = {"stage": "done", "pct": 100,
                                         "detail": f"更新已写入；引擎重启失败：{str(rex)[:160]}"}

                _publish("update.done", {
                    "plugin": PID,
                    "changed_count": result.get("changed_count", 0),
                    "merged": result.get("merged", []),
                    "preserved": len(result.get("preserved", []) or []),
                    "protected_skipped": len(result.get("protected_skipped", []) or []),
                    "integrity_resigned": bool(result.get("integrity_resigned")),
                    "app_updated": bool(result.get("app_updated")),
                    "engine_restarted": restarted,
                    "to_version": to_version,
                }, loop)
            except Exception as exc:  # noqa: BLE001
                state["last_error"] = str(exc)[:300]
                state["progress"] = {"stage": "failed", "pct": 0,
                                     "detail": state["last_error"]}
                _publish("update.failed", {"plugin": PID, "error": state["last_error"]}, loop)
            finally:
                if state.get("progress", {}).get("stage") not in ("failed", "done"):
                    state["progress"] = {"stage": "done" if not state["last_error"] else "failed",
                                         "pct": 100, "detail": ""}
                state["busy"] = False
                # Resume: probe the engine so the lamp returns to green.
                try:
                    port, _ = await host.engine.probe()
                    host.engine._set_state("ready" if port else "off", "")
                except Exception:  # noqa: BLE001
                    host.engine._set_state("off", "")

        asyncio.create_task(runner())
        return {"ok": True, "started": True, "accepted_ref": ref or eng.GIT_UPDATE_REF,
                "tag": tag, "engine_drained": host.engine.state == "draining"}

    host.add_api_route("/__dock/api/update-git-safe/state", get_state, methods=["GET"], plugin_id=PID)
    host.add_api_route("/__dock/api/update-git-safe/apply", apply, methods=["POST"], plugin_id=PID)
