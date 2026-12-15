# -*- coding: utf-8 -*-
"""FastAPI router for generation enqueue, queue/history control, storyboard concat, and LLM/vision assistants."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from studio.core.config_store import load_config, record_session_prompt
from studio.core.context import app_attr
from studio.schemas import (
    AiWritePromptReq,
    AnalyzeMediaReq,
    ExtractLastFrameReq,
    ImageGenReq,
    LlmModelsReq,
    LlmTestReq,
    PolishPromptReq,
    QueuePauseReq,
    QueueReorderReq,
    StoryboardConcatReq,
    SwapGenReq,
    SwapWatchReq,
    TaskClearReq,
    TaskIdsReq,
    UpscaleReq,
    VideoGenReq,
)
from studio.services.comfy_llm import (
    run_ai_write_prompt,
    run_analyze_media,
    run_llm_models,
    run_llm_test,
    run_polish_prompt,
    run_swap_watch_prompt,
)
from studio.services.generation_runner import (
    _enqueue_render_batch,
    _get_doc_for_enqueue,
    rerun_history_task,
)
from studio.services.media_gallery import concat_storyboard_service, extract_last_frame_service

router = APIRouter()


def _submit_webui_generation(kind: str, req: Any, *, prompt_to_record: str | None = None) -> dict[str, Any]:
    cfg = app_attr("load_config", load_config)()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    if prompt_to_record is not None:
        app_attr("record_session_prompt", record_session_prompt)(kind, prompt_to_record)
    doc = app_attr("_get_doc_for_enqueue", _get_doc_for_enqueue)(cfg)
    return app_attr("_enqueue_render_batch", _enqueue_render_batch)(kind, req, cfg, doc, source="webui")


@router.post("/api/generate/image")
def api_gen_image(req: ImageGenReq) -> dict[str, Any]:
    return _submit_webui_generation("image", req, prompt_to_record=req.prompt)


@router.post("/api/generate/video")
def api_gen_video(req: VideoGenReq) -> dict[str, Any]:
    return _submit_webui_generation("video", req, prompt_to_record=req.prompt)


@router.post("/api/generate/swap")
def api_gen_swap(req: SwapGenReq) -> dict[str, Any]:
    cp = req.custom_prompt if (req.custom_prompt or "").strip() else None
    return _submit_webui_generation("swap", req, prompt_to_record=cp)


@router.post("/api/generate/upscale")
def api_gen_upscale(req: UpscaleReq) -> dict[str, Any]:
    return _submit_webui_generation("upscale", req)


@router.post("/api/extract-last-frame")
def api_extract_last_frame(req: ExtractLastFrameReq) -> dict[str, Any]:
    return extract_last_frame_service(req)


@router.post("/api/storyboard/concat")
def api_storyboard_concat(req: StoryboardConcatReq) -> dict[str, Any]:
    return concat_storyboard_service(req)


@router.get("/api/queue")
def api_get_queue() -> dict[str, Any]:
    return app_attr("QUEUE_CTRL", None).snapshot()


@router.post("/api/queue/pause")
def api_queue_pause(req: QueuePauseReq) -> dict[str, Any]:
    queue_ctrl = app_attr("QUEUE_CTRL", None)
    paused = queue_ctrl.set_paused(bool(req.paused))
    return {"ok": True, "paused": paused, "queue": queue_ctrl.snapshot()}


@router.post("/api/queue/{task_id}/reorder")
def api_queue_reorder(task_id: str, req: QueueReorderReq) -> dict[str, Any]:
    queue_ctrl = app_attr("QUEUE_CTRL", None)
    moved = queue_ctrl.reorder_pending(task_id, req.direction)
    return {"ok": moved, "queue": queue_ctrl.snapshot()}


@router.delete("/api/queue/{task_id}")
def api_queue_remove(task_id: str) -> dict[str, Any]:
    queue_ctrl = app_attr("QUEUE_CTRL", None)
    tasks = app_attr("TASKS", None)
    snap = queue_ctrl.snapshot()
    active = snap.get("active")
    if active and active.get("id") == task_id:
        if tasks is not None:
            tasks.cancel()
        return {"ok": True, "action": "canceling_active", "queue": queue_ctrl.snapshot()}
    removed = queue_ctrl.remove_pending(task_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="队列中找不到指定任务")
    return {"ok": True, "action": "removed_pending", "task": removed, "queue": queue_ctrl.snapshot()}


@router.post("/api/queue/clear")
def api_queue_clear() -> dict[str, Any]:
    queue_ctrl = app_attr("QUEUE_CTRL", None)
    cleared = queue_ctrl.clear_pending()
    return {"ok": True, "cleared": cleared, "queue": queue_ctrl.snapshot()}


@router.get("/api/history")
def api_get_history(kind: str = "", status: str = "", search: str = "", limit: int = 200) -> dict[str, Any]:
    task_history = app_attr("TASK_HISTORY", None)
    items = task_history.list_items(kind=kind, status=status, search=search, limit=min(max(1, limit), 500))
    return {"items": items, "total": task_history.count()}


@router.get("/api/history/{task_id}")
def api_get_history_detail(task_id: str) -> dict[str, Any]:
    queue_ctrl = app_attr("QUEUE_CTRL", None)
    item = queue_ctrl.get_task(task_id, sanitize_paths=False)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到指定任务记录")
    return {"ok": True, "task": item}


@router.post("/api/history/{task_id}/rerun")
def api_history_rerun(task_id: str) -> dict[str, Any]:
    return rerun_history_task(task_id)


@router.delete("/api/history/{task_id}")
def api_history_delete_one(task_id: str) -> dict[str, Any]:
    task_history = app_attr("TASK_HISTORY", None)
    deleted = task_history.delete_one(task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到指定任务记录")
    return {"ok": True, "total": task_history.count()}


@router.post("/api/history/delete-many")
def api_history_delete_many(req: TaskIdsReq) -> dict[str, Any]:
    task_history = app_attr("TASK_HISTORY", None)
    removed = task_history.delete_many(req.ids)
    return {"ok": True, "deleted": removed, "total": task_history.count()}


@router.post("/api/history/clear")
def api_history_clear(req: TaskClearReq) -> dict[str, Any]:
    if not req.confirm:
        raise HTTPException(status_code=400, detail="清空历史任务需要二次确认")
    task_history = app_attr("TASK_HISTORY", None)
    removed = task_history.clear()
    return {"ok": True, "cleared": removed, "total": 0}


@router.post("/api/swap/watch-prompt")
def api_swap_watch_prompt(req: SwapWatchReq) -> dict[str, Any]:
    return run_swap_watch_prompt(req)


@router.post("/api/llm/test")
def api_llm_test(req: LlmTestReq) -> dict[str, Any]:
    return run_llm_test(req)


@router.post("/api/llm/models")
def api_llm_models(req: LlmModelsReq) -> dict[str, Any]:
    return run_llm_models(req)


@router.post("/api/analyze-media")
def api_analyze_media(req: AnalyzeMediaReq) -> dict[str, Any]:
    return run_analyze_media(req)


@router.post("/api/ai-write-prompt")
def api_ai_write_prompt(req: AiWritePromptReq) -> dict[str, Any]:
    return run_ai_write_prompt(req)


@router.post("/api/polish-prompt")
def api_polish_prompt(req: PolishPromptReq) -> dict[str, Any]:
    return run_polish_prompt(req)


__all__ = [
    "api_ai_write_prompt",
    "api_analyze_media",
    "api_extract_last_frame",
    "api_gen_image",
    "api_gen_swap",
    "api_gen_upscale",
    "api_gen_video",
    "api_get_history",
    "api_get_history_detail",
    "api_get_queue",
    "api_history_clear",
    "api_history_delete_many",
    "api_history_delete_one",
    "api_history_rerun",
    "api_llm_models",
    "api_llm_test",
    "api_polish_prompt",
    "api_queue_clear",
    "api_queue_pause",
    "api_queue_remove",
    "api_queue_reorder",
    "api_storyboard_concat",
    "api_swap_watch_prompt",
    "router",
]
