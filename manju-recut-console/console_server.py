# -*- coding: utf-8 -*-
"""漫剧重剪控制台 · 本地 HTTP 服务（标准库实现，零第三方依赖）。

路由分区（全部 JSON，除静态页）::

    GET  /                         web/index.html
    GET  /static/<file>            web/ 静态资源
    GET  /api/health               自身 + Tela 依赖自检（含 DEGRADE_PASS）
    GET  /api/projects             项目列表
    GET  /api/timeline             屏 6 时间轴只读聚合
    GET  /api/bgm/features         曲库离线特征（R-AUD-09 产物摘要）
    GET  /api/bgm/candidates       幕级入点建议（top-3 + 无音乐基线）
    GET  /api/sfx/place            卡点音效 A04 事件表建议
    GET  /api/schema/a02           A02 v2 事件校验报告
    GET  /api/tela/queue           Tela 队列快照（只读）
    GET  /api/tela/process         真实子进程状态（PID 存活 / 队列探活 / 日志尾巴）
    GET  /api/tools/probe          依赖探针（真实执行 ffmpeg -version）
    POST /api/timeline/apply       V01 剪辑轨写回（白名单 5 文件 + revision 闸门 + .bak）
    POST /api/tela/pause           暂停/恢复 Tela 派发（透传）
    POST /api/tela/cancel          取消 Tela 在跑任务（透传）
    POST /api/tela/launch          真实拉起外部 tela（只接受候选名）
    POST /api/tela/stop            停止外部 tela（SIGTERM → SIGKILL）

读写边界：GET 一律零写入；写盘只有 `/api/timeline/apply`（仅 timeline/ 下 5 个白名单文件）
与 Tela 透传/进程控制。`state.json` / `ledger.json` / `project.json` 由生成链独占，本服务不写。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import parse_qs, urlparse

from recut import bgm_features, bgm_match, edit, schema, sfx_place, store, tela_bridge, tela_process, timeline
from third_party.tela_studio import launcher

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
DEFAULT_PROJECT = "demo"


def _json(handler: SimpleHTTPRequestHandler, status: int, payload: Any) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _project_of(query: Dict[str, list]) -> str:
    return (query.get("project") or [DEFAULT_PROJECT])[0] or DEFAULT_PROJECT


def _features_of(project_id: str) -> Dict[str, Any]:
    base = store.project_dir(project_id)
    return bgm_features.load_features(base / "features/bgm_features.json")


def _edit_capability() -> Dict[str, Any]:
    """前端据此决定哪些轨可编辑；协议见 docs/EDIT_PROTOCOL.md。"""
    return {
        "enabled": True,
        "tracks": ["v01", "bgm", "kfn", "trn"],
        "ops": [
            "trim",
            "split",
            "move",
            "ripple_delete",
            "remove_range",
            "restore",
            "trim_bgm",
            "move_bgm",
            "update_bgm",
            "move_kfn",
            "update_kfn",
            "add_kfn",
            "delete_kfn",
            "update_trn",
        ],
        "protocol": "docs/EDIT_PROTOCOL.md",
        "writable": list(edit.EDITABLE),
        "forbidden": list(edit.FORBIDDEN),
    }


def _api_timeline(query: Dict[str, list]) -> Dict[str, Any]:
    project_id = _project_of(query)
    base = store.project_dir(project_id)
    data = timeline.build_timeline(project_id)
    # 读接口依旧零写入：revision 只读文件摘要，用于写回的乐观锁。
    data["revision"] = edit.revision_of(base)
    data["edit"] = _edit_capability()
    # 前端 undo 栈的起点就是这 5 个文档；只给白名单文件，不给 state/ledger。
    data["docs"] = edit.load_docs(base)
    return data


def _api_timeline_apply(query: Dict[str, list], body: Dict[str, Any]) -> Dict[str, Any]:
    """单条编辑命令：revision 闸门 → 内存计算 + 锚点迁移 → 白名单原子写。

    只写 timeline/ 下 5 个可编辑文件；state.json / ledger.json 永不触碰。
    """
    body = body or {}
    project_id = _project_of(query)
    base = store.project_dir(project_id)
    expected = body.get("base_revision") or body.get("revision")
    if not isinstance(expected, str) or not expected:
        raise edit.EditError("E_NO_REVISION", "缺少 base_revision（先用 GET /api/timeline 取）")
    command = body.get("command")
    if not isinstance(command, dict):
        raise edit.EditError("E_BAD_COMMAND", "command 必须是对象")

    meta = store.read_json(base / "project.json") or {}
    fps = edit.fps_of(meta)
    docs = edit.load_docs(base)
    new_docs, summary, warnings = edit.apply_command(docs, command, fps)
    if summary.get("op") != "restore":
        # 只报"这次编辑新引入"的 A02 问题，避免把数据里既有的 E_MISSING 每次都刷一遍。
        baseline = {(w["code"], w["ref"], w["detail"]) for w in edit.a02_warnings(docs)}
        warnings = warnings + [
            w for w in edit.a02_warnings(new_docs) if (w["code"], w["ref"], w["detail"]) not in baseline
        ]
    written = edit.write_docs(
        base,
        new_docs,
        expected_revision=expected,
        op=str(summary.get("op") or "edit"),
        summary=summary,
    )

    data = timeline.build_timeline(project_id)
    data["revision"] = written["revision"]
    data["edit"] = _edit_capability()
    return {
        "ok": True,
        "revision": written["revision"],
        "changed": written["changed"],
        "summary": summary,
        "warnings": warnings,
        "docs": {rel: new_docs.get(rel) for rel in edit.EDITABLE},
        "timeline": data,
    }


def _api_projects(query: Dict[str, list]) -> Dict[str, Any]:
    return {"projects": store.list_projects(), "data_root": str(store.data_root())}


def _api_health(query: Dict[str, list]) -> Dict[str, Any]:
    return {
        "ok": True,
        "service": "manju-recut-console",
        "version": "0.1.0",
        "data_root": str(store.data_root()),
        "read_only": True,
        "deps": tela_bridge.health(),
        "tela_process": tela_process.status(),
    }


def _api_tela_process(query: Dict[str, list]) -> Dict[str, Any]:
    """真实子进程状态：PID 存活 + 队列接口探活 + 日志尾巴 + 候选入口。"""
    return tela_process.status()


def _api_tela_launch(query: Dict[str, list], body: Dict[str, Any]) -> Dict[str, Any]:
    """真实拉起外部 tela（只接受候选名，不接受任意命令）。"""
    return tela_process.launch((body or {}).get("name"))


def _api_tela_stop(query: Dict[str, list], body: Dict[str, Any]) -> Dict[str, Any]:
    return tela_process.stop()


def _api_tools_probe(query: Dict[str, list]) -> Dict[str, Any]:
    """依赖自检：真实跑一次 ffmpeg -version，返回退出码与首行。"""
    return {"ffmpeg": tela_process.probe_program(["ffmpeg", "-version"])}


def _api_bgm_features(query: Dict[str, list]) -> Dict[str, Any]:
    lib = _features_of(_project_of(query))
    tracks = lib.get("tracks") or []
    return {
        "feature_version": lib.get("feature_version"),
        "bucket_s": lib.get("bucket_s"),
        "track_count": lib.get("track_count", len(tracks)),
        "failed_count": lib.get("failed_count", 0),
        "tracks": [
            {
                "track_key": t.get("track_key"),
                "src": t.get("src"),
                "duration_s": t.get("duration_s"),
                "tempo_bpm": t.get("tempo_bpm"),
                "section_bounds": t.get("section_bounds"),
                "energy_curve": t.get("energy_curve"),
                "beat_count": len(t.get("beat_times") or []),
            }
            for t in tracks
        ],
    }


def _api_bgm_candidates(query: Dict[str, list]) -> Dict[str, Any]:
    project_id = _project_of(query)
    base = store.project_dir(project_id)
    meta = store.read_json(base / "project.json") or {}
    tracks = _features_of(project_id).get("tracks") or []
    if not tracks:
        return {
            "project_id": project_id,
            "acts": [],
            "note": "曲库特征为空：先跑 tools/gen_bgm_features.py",
        }
    meta["project_id"] = project_id
    return bgm_match.match_project(meta, tracks)


def _api_sfx_place(query: Dict[str, list]) -> Dict[str, Any]:
    project_id = _project_of(query)
    base = store.project_dir(project_id)
    tl = timeline.build_timeline(project_id)
    library = (store.read_json(base / "sfx_library.json") or {}).get("items", [])

    visual = []
    for track in ("kfn", "trn", "fx"):
        for event in tl["tracks"][track]:
            if event["t0"] is None:
                continue
            visual.append(
                {
                    "track": track,
                    "kind": (event.get("meta") or {}).get("kind"),
                    "t": event["t0"],
                    "event_id": event.get("event_id"),
                }
            )

    beat_grid = None
    bgm_events = [e for e in tl["tracks"]["bgm"] if e["t0"] is not None]
    if bgm_events:
        chosen = bgm_events[0]
        lib = _features_of(project_id).get("tracks") or []
        match = next((t for t in lib if t.get("track_key") == (chosen.get("meta") or {}).get("track_key")), None)
        if match:
            beat_grid = sfx_place.beat_grid_from_segment(
                {
                    "in_s": (chosen.get("meta") or {}).get("in_s"),
                    "t0": chosen["t0"],
                    "track_key": match.get("track_key"),
                    "tempo_bpm": match.get("tempo_bpm"),
                },
                match.get("beat_times") or [],
            )

    return sfx_place.place(visual, library, beat_grid=beat_grid, project_id=str(project_id).upper())


def _api_schema_a02(query: Dict[str, list]) -> Dict[str, Any]:
    project_id = _project_of(query)
    base = store.project_dir(project_id)
    events = (store.read_json(base / "timeline/A02_bgm.json") or {}).get("events", [])
    meta = store.read_json(base / "project.json") or {}
    act_bounds = [float(a.get("t0", 0.0)) for a in meta.get("acts", [])]
    report = schema.validate_a02_events(events)
    report["issues"].extend(schema.check_segments(events, act_bounds))
    report["ok"] = not [i for i in report["issues"] if i["level"] == "error"]
    report["project_id"] = project_id
    return report


def _api_tela_queue(query: Dict[str, list]) -> Dict[str, Any]:
    return tela_bridge.queue_snapshot()


def _api_tela_pause(query: Dict[str, list], body: Dict[str, Any]) -> Dict[str, Any]:
    return tela_bridge.set_paused(bool((body or {}).get("paused")))


def _api_tela_cancel(query: Dict[str, list], body: Dict[str, Any]) -> Dict[str, Any]:
    return tela_bridge.cancel_active()


GET_ROUTES: Dict[str, Callable[[Dict[str, list]], Dict[str, Any]]] = {
    "/api/health": _api_health,
    "/api/projects": _api_projects,
    "/api/timeline": _api_timeline,
    "/api/bgm/features": _api_bgm_features,
    "/api/bgm/candidates": _api_bgm_candidates,
    "/api/sfx/place": _api_sfx_place,
    "/api/schema/a02": _api_schema_a02,
    "/api/tela/queue": _api_tela_queue,
    "/api/tela/process": _api_tela_process,
    "/api/tools/probe": _api_tools_probe,
}

POST_ROUTES: Dict[str, Callable[[Dict[str, list], Dict[str, Any]], Dict[str, Any]]] = {
    "/api/timeline/apply": _api_timeline_apply,
    "/api/tela/pause": _api_tela_pause,
    "/api/tela/cancel": _api_tela_cancel,
    "/api/tela/launch": _api_tela_launch,
    "/api/tela/stop": _api_tela_stop,
}


class ConsoleHandler(SimpleHTTPRequestHandler):
    server_version = "ManjuRecutConsole/0.1"
    # HTTP/1.1 + Content-Length 才能让隧道反代（pinggy/serveo）正确复用连接；
    # HTTP/1.0 的隐式断连在 H2 边缘侧会被当成空响应。
    protocol_version = "HTTP/1.1"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def log_message(self, fmt: str, *args: Any) -> None:  # 静音默认访问日志
        if self.path.startswith("/api/"):
            sys.stderr.write("[console] %s %s\n" % (self.command, self.path))

    # --- 路由 ---
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        if route in GET_ROUTES:
            query = parse_qs(parsed.query)
            try:
                _json(self, HTTPStatus.OK, GET_ROUTES[route](query))
            except store.BadProjectId as exc:
                _json(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"项目 ID 不合法：{exc}"})
            except store.ProjectNotFound as exc:
                _json(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": f"项目不存在：{exc}"})
            except (ValueError, OSError) as exc:
                _json(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
            return
        if route == "/":
            self.path = "/index.html"
        elif route == "/static" or route.startswith("/static/"):
            self.path = self.path.replace("/static", "", 1) or "/index.html"
        if ".." in self.path:
            _json(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": "非法路径"})
            return
        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/")
        handler = POST_ROUTES.get(route)
        if handler is None:
            _json(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": f"未知接口：{route}"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            _json(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": "请求体不是合法 JSON"})
            return
        try:
            _json(self, HTTPStatus.OK, handler(parse_qs(parsed.query), body))
        except edit.EditError as exc:
            _json(self, exc.status, exc.payload())
        except store.BadProjectId as exc:
            _json(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"项目 ID 不合法：{exc}"})
        except store.ProjectNotFound as exc:
            _json(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": f"项目不存在：{exc}"})
        except (ValueError, OSError) as exc:
            _json(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        _json(self, HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "控制台不提供写接口"})


def serve(host: str = "127.0.0.1", port: Optional[int] = None) -> ThreadingHTTPServer:
    bind_port = port or launcher.pick_free_port(17920)
    mimetypes.add_type("application/javascript", ".js")
    return ThreadingHTTPServer((host, bind_port), ConsoleHandler)


def main(argv: Optional[list] = None) -> int:
    launcher.ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="漫剧重剪控制台（V01 可编辑）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 = 自动挑 17920 起的空闲端口")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    server = serve(args.host, args.port or None)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"[console] serving {WEB_DIR} at {url}", flush=True)
    if not args.no_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[console] bye", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
