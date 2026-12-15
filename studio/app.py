# -*- coding: utf-8 -*-
"""Tela Studio v0.4.15 — Visual Workbench & Production Backend for sfumato-ai/tela."""

from __future__ import annotations

import asyncio
import base64
from collections import deque
import ctypes
import datetime
import hashlib
import importlib
import io
import json
import math
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shlex
import shutil
import site
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from typing import Any
from urllib.parse import urlparse
import uuid
import webbrowser
import zipfile

from fastapi import Body, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import requests

from studio.i18n import message, request_language
from studio.h3_prompt_skill import (
    H3_MAX_TOKENS,
    H3_TEMPERATURE,
    H3SkillError,
    H3SkillRoute,
    build_h3_repair_instruction,
    build_h3_system_prompt,
    resolve_h3_skill_route,
    validate_h3_prompt_output,
)

from studio.model_registry import (
    MODEL_CATALOG,
    _read_safetensors_header,
    build_bundle_model_ids,
    flatten_subfolders_with_hardlinks,
    inspect_controlnet_header,
    inspect_dial_header,
    inspect_latent_upscaler_header,
    inspect_safetensors_header,
    inspect_text_encoder_header,
    resolve_model_cli_spec,
    scan_models_directory,
)
from studio.updater import (
    BACKUP_NAME_RE,
    GITHUB_RELEASES_URL,
    TELA_RELEASES_URL,
    UPDATE_RESTART_EXIT_CODE,
    apply_pending_update,
    check_remote_release,
    create_backup,
    download_release_archive,
    evaluate_tela_compatibility,
    get_update_paths,
    is_git_repo,
    list_backups,
    load_cached_check,
    mark_last_result_seen,
    normalize_update_mirror,
    read_last_result,
    save_cached_check,
    stage_archive_for_apply,
    validate_update_archive,
)
from studio.task_queue import (
    BatchQueueController,
    KIND_TO_FOLDER,
    TaskHistoryStore,
    expand_batch_seeds,
    extract_video_last_frame,
    outputs_url,
    resolve_out_path,
)
from studio.mcp_server import (
    DEFAULT_MCP_PORT,
    McpBridge,
    McpServerManager,
    configure_lan_firewall_rule,
    generate_mcp_token,
    resolve_opaque_media_id,
)

STUDIO_VERSION = "0.4.15"
RECOMMENDED_TELA_VERSION = "0.5.1"
BEST_TELA_VERSION = "0.5.20"
os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")

from studio.core.context import (
    ANSI_RE,
    BIN_DIR,
    CONFIG_FILE,
    DEBUG_LOG_FILE,
    DEFAULT_CONTEXT,
    HUD_DOWN_RE,
    HUD_EL,
    HUD_HIDE_CURSOR,
    HUD_SHOW_CURSOR,
    HUD_UP_RE,
    OUTPUT_DIR,
    PROMPTS_FILE,
    RECIPES_FILE,
    ROOT_DIR,
    STUDIO_DIR,
    StudioContext,
    TASK_HISTORY_FILE,
    TELA_EXE,
    UPLOAD_DIR,
    _EXIT_CODE_OVERRIDE,
    _SEG_TMP_RE,
    _UVICORN_SERVER,
    _configure_utf8_stdio,
    _decode_text_bytes,
    _read_text_utf8_or_gbk,
    app_attr,
)
from studio.core.config_store import (
    BUILTIN_RECIPES,
    MODEL_DOWNLOAD_SOURCES,
    MODEL_DOWNLOAD_SOURCE_LABELS,
    _CONFIG_IO_LOCK,
    _MAX_SAVED_PROMPTS,
    _MAX_SESSION_PROMPTS_PER_KIND,
    _SESSION_PROMPTS,
    _SESSION_PROMPTS_LOCK,
    _VALID_PROMPT_KINDS,
    _atomic_write_json,
    _fallback_model_roots,
    _norm_model_dir_key,
    _normalize_extra_models_dirs,
    _normalize_gpu_limit,
    _normalize_model_download_source,
    _normalize_ram_budget_mode,
    _normalize_text_quant,
    _normalize_vram_budget_mode,
    _normalize_vram_policy,
    _prompt_short_title,
    _resolve_comfy_models_dir,
    _safe_float,
    _safe_int,
    _tela_runtime_env,
    delete_session_prompt,
    list_prompts_payload,
    load_config,
    load_saved_prompts,
    load_user_recipes,
    record_session_prompt,
    save_config,
    save_saved_prompts,
    save_user_recipes,
)
from studio.core.hardware_doctor import (
    REQUIRED_CU12_DLLS,
    REQUIRED_CU13_DLLS,
    REQUIRED_CUDA_DLLS,
    _CLI_CAPS_CACHE,
    _CLI_CAPS_CACHE_LOCK,
    _DOCTOR_CACHE,
    _DOCTOR_CACHE_LOCK,
    _GPU_LIST_CACHE,
    _GPU_LIST_CACHE_LOCK,
    _device_cli_flags,
    _find_nvidia_smi,
    _infer_required_cuda_major,
    _invalidate_gpu_caches,
    _is_dir_in_windows_user_path,
    _is_gpu_cc_supported,
    _normalize_win_path_entry,
    _parse_compute_cap,
    _parse_vram_budget_gb,
    _probe_exe_output,
    _probe_tela_cli_capabilities,
    _probe_tela_doctor_json,
    _query_nvidia_smi_gpus,
    _win_short_path,
    add_dir_to_persistent_windows_path,
    check_cublas_installed,
    check_cuda_runtime_details,
    compute_ram_budget_flags,
    compute_tela_capabilities,
    compute_vram_budget_flags,
    discover_nvidia_cuda_bin_dirs,
    enumerate_nvidia_gpus,
    find_tool,
    get_active_gpu_device,
    get_cached_doctor,
    get_host_memory_info,
    get_host_ram_gb,
    get_tela_version,
    inject_nvidia_cuda_paths,
    inspect_nvidia_driver,
    list_windows_drives,
    parse_semver,
    probe_ffmpeg_capabilities,
    refresh_windows_path,
    resolve_effective_vram_budget_gb,
    run_tela_doctor,
    set_persistent_env_models,
    tela_version_at_least,
)
from studio.schemas import (
    AiWritePromptReq,
    AnalyzeMediaReq,
    ComfyParseReq,
    ComfySetupReq,
    CommonGenMixin,
    ControlNetMixin,
    DEPRECATED_FIELD_ALIASES,
    DeleteGalleryReq,
    DeleteRefModReq,
    DetectCutsReq,
    DownloadBundleReq,
    DownloadReq,
    ExtractLastFrameReq,
    ImageGenReq,
    LatentUpscalerMixin,
    LlmModelsReq,
    LlmTestReq,
    McpConfigReq,
    McpFirewallReq,
    MigratedModel,
    NewbieSetupReq,
    PolishPromptReq,
    PostUpscalerMixin,
    PreviewCmdReq,
    PromptInpaintMixin,
    PromptItemReq,
    QuantizeReq,
    QueuePauseReq,
    QueueReorderReq,
    RefModBuildReq,
    SaveRecipeReq,
    SettingsReq,
    StorageDedupReq,
    StoryboardConcatReq,
    SwapGenReq,
    SwapWatchReq,
    TaskClearReq,
    TaskIdsReq,
    UpdatePrepareReq,
    UpdateRollbackReq,
    UpdateSkipReq,
    UpscaleReq,
    VideoGenReq,
    VideoSwapSharedMixin,
)
from studio.runtime import (
    TaskManager,
    TelaHudParser,
    _HUD_MILESTONE_RE,
    fmt_elapsed,
)
from studio.compilers import (
    CZX_15STEP_KNOTS,
    GUIDE_MP_CARTOON,
    HARD_SINGLE_WINDOW_FRAMES,
    IMAGE_SIZE_MAP,
    MAX_RECOMMENDED_WINDOW_FRAMES,
    MAX_SAFE_SINGLE_PASS_SECONDS,
    MULTISTEP_SAMPLERS,
    NATIVE_SAMPLERS,
    PIKA_6STEP_KNOTS,
    PlanDiagnostics,
    StageSizeChain,
    TASK_COMPILER_REGISTRY,
    TaskCompilerProtocol,
    VALID_SAMPLERS,
    VIDEO_SIZE_MAP,
    VIGGLE_EDIT_KNOTS,
    VIGGLE_SWAP_KNOTS,
    _ACCEL_LORA_FAMILIES,
    _GUARDED_CLI_FLAGS,
    _IMAGE_EXTS,
    _LINT_ANCHOR_RE,
    _LINT_APPEAR_RE,
    _LINT_NEG_RE,
    _LINT_SECTION_RE,
    _MEDIA_SIZE_TAG_RE,
    _PIN_NONE_TOKENS,
    _READINESS_CONFLICTS,
    _SHOT_LABEL_RE,
    _TEXT_QUANT_COMPAT_PRECISIONS,
    _VIDEO_EXTS,
    _WIN_LABEL_RE,
    _add_conflict,
    _add_model_readiness,
    _analyze_video_window_safety,
    _audit_extra_cli_args,
    _auto_split_latent_steps,
    _build_chained_post_upscale_cmd,
    _build_controlnet_cli_args,
    _build_latent_upscaler_cli_spec,
    _build_mask_cli_spec,
    _build_upscaler_cli_spec,
    _calc_h3_tail_pad_frames,
    _classify_aspect_for_dimensions,
    _compute_pipeline_stage_sizes,
    _compute_streaming_budget,
    _detect_requested_window_beats,
    _enrich_vram_plan_policy,
    _format_cmd_display,
    _format_lora_spec,
    _format_ref_spec_with_modifiers,
    _format_vram_budget_gb,
    _has_audio_slice_suffix,
    _infer_default_total_steps,
    _infer_is_fasth3_omni,
    _is_audio_path,
    _is_video_path,
    _lint_prompt_density,
    _normalize_extra_loras,
    _normalize_shots_payload,
    _pad_video_tail_frames,
    _parse_custom_size,
    _parse_dial_entries,
    _parse_jpeg_exif_orientation,
    _parse_ref_item_modifiers,
    _parse_refmod_entries,
    _parse_window_blend,
    _plan_readiness,
    _probe_image_dimensions,
    _resolve_auto_text_encoder_cli,
    _resolve_default_nested_text_encoder,
    _resolve_effective_sampler,
    _resolve_effective_video_vae_cli,
    _resolve_guide_mp,
    _resolve_nested_catalog_vae,
    _resolve_quant_text_encoder_cli,
    _split_ref_item_spec,
    _strip_lint_anchor,
    _trim_video_to_exact_frames,
    _validate_and_format_ref_list,
    _validate_l0_l2_l3_common,
    align32,
    ceil_h3_window_frames,
    compile_image_plan,
    compile_swap_plan,
    compile_upscale_plan,
    compile_video_plan,
    compute_safe_vram_gb,
    compute_vram_budget_presets,
    compute_window_for_beats,
    count_h3_windows,
    count_prompt_window_beats,
    detect_shot_cuts,
    estimate_resident_weight_gb,
    estimate_tela_single_pass_gb,
    evaluate_vram_and_window,
    generate_scheduler_knots,
    infer_ckpt_precision,
    infer_ckpt_role,
    infer_lora_family,
    infer_lora_role,
    is_accel_lora,
    parse_and_validate_pins,
    parse_extra_cli_args,
    plan_shot_segments,
    probe_media_file,
    recommend_long_video_beats,
    resolve_auto_checkpoint_and_lora,
    resolve_dwd_adapter,
    resolve_image_size,
    resolve_video_size,
    seconds_to_h3_frames,
    select_quant_and_lora_flags,
    should_auto_window,
    snap_h3_window_frames,
    snap_h3_window_overlap,
    validate_knots_csv,
)

DEFAULT_CONTEXT.ensure_runtime_dirs()

# ==============================================================================
# Global Task Runner & Live Log Broadcaster (Single GPU Serial Queue)
# ==============================================================================
TASKS = TaskManager()
TASK_HISTORY = TaskHistoryStore(TASK_HISTORY_FILE, max_items=500)
_LAST_BROADCAST_COMP_SEQ = 0


def _broadcast_queue_change(snap: dict[str, Any]) -> None:
    global _LAST_BROADCAST_COMP_SEQ
    comp_seq = int(snap.get("completion_seq") or 0)
    payload: dict[str, Any] = {"queue_updated": True, "queue": snap}
    if comp_seq > _LAST_BROADCAST_COMP_SEQ and snap.get("active") is None and snap.get("last_completed"):
        _LAST_BROADCAST_COMP_SEQ = comp_seq
        payload["queue_event"] = "done"
        payload["completed"] = snap["last_completed"]
    TASKS._broadcast(payload)


QUEUE_CTRL = BatchQueueController(
    history_store=TASK_HISTORY,
    run_render_item=TASKS.run_queued_render,
    on_queue_change=_broadcast_queue_change,
    max_remote_pending=20,
)
MCP_SERVER = McpServerManager()
app = FastAPI(title="Tela Studio", version=STUDIO_VERSION)
app.mount("/outputs", StaticFiles(directory=str(OUTPUT_DIR)), name="outputs")
app.mount("/static", StaticFiles(directory=str(STUDIO_DIR / "static")), name="static")


@app.middleware("http")
async def _static_no_cache_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/") and "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"
    return response


# ==============================================================================
# ComfyUI High-Value Parameter Extractor (API JSON + UI Workflow JSON)
# ==============================================================================
def _snap_aspect(raw_aspect: str) -> str:
    low = (raw_aspect or "").lower()
    for asp in ("21:9", "16:9", "9:16", "4:3", "3:4", "1:1"):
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
    installed_tes: dict[str, str] = {}
    for t in scan.get("available_text_encoders", []):
        fn = str(t.get("filename") or "")
        if fn:
            installed_tes[fn.lower()] = fn
            installed_tes.setdefault(Path(fn).name.lower(), fn)
    installed_loras: dict[str, str] = {}
    for l in scan.get("available_loras", []):
        fn = str(l.get("filename") or "")
        if fn:
            installed_loras[fn.lower()] = fn
            installed_loras.setdefault(Path(fn).name.lower(), fn)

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
            if raw_samp in VALID_SAMPLERS:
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
            if isinstance(sval, (int, float)) and float(sval) > 0:
                # ComfyUI exposes a single float; tela `--shift` wants `video/audio`,
                # so carry it over as "<video>/<audio=3>".
                extracted["shift"] = f"{float(sval):g}/3"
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
            raw_l = str(inp.get("lora_name") or "").replace("\\", "/").strip()
            lname = Path(raw_l).name
            lstr = inp.get("strength_model", 1.0)
            try:
                lstr_val = round(float(lstr), 2)
            except Exception:
                lstr_val = 1.0
            if lname and lstr_val > 0.0:
                matched_l = installed_loras.get(raw_l.lower()) or installed_loras.get(lname.lower())
                if matched_l:
                    extracted["lora"] = matched_l
                else:
                    # Never silently attach an auto distillation LoRA onto a 10+ step native Sigmas workflow!
                    extracted["lora"] = "none" if (extracted.get("knots") and extracted.get("steps", 0) >= 10) else "auto"
                    mapped_notes.append(f"工作流引用 LoRA `{lname}` 本机未安装，已设为 {extracted['lora']}")
                extracted["lora_strength"] = lstr_val
                highlights.append({"key": "加速 LoRA", "value": f"{lname} (强度 {extracted['lora_strength']})"})
            elif lname and lstr_val <= 0.0:
                ignored_notes.append(f"已忽略强度为 0 的旁路 LoRA `{lname}`")
        elif ct == "CLIPLoader":
            raw_c = str(inp.get("clip_name") or "").replace("\\", "/").strip()
            cname = Path(raw_c).name
            if cname:
                matched_te = installed_tes.get(raw_c.lower()) or installed_tes.get(cname.lower())
                if matched_te:
                    extracted["text_encoder"] = matched_te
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


# API Request Models are defined in studio.schemas and re-exported above.


_HW_LOCK = threading.Lock()
_CPU_LAST: dict[str, tuple[int, int, int]] = {}
_GPU_LIVE_CACHE: dict[int, tuple[float, dict[str, Any]]] = {}
_LAST_RUN: dict[str, Any] = {}


def _cpu_percent() -> float:
    """Samples host CPU utilization via psutil or Windows GetSystemTimes delta."""
    try:
        import psutil  # type: ignore
        return round(float(psutil.cpu_percent(interval=None)), 1)
    except Exception:
        pass
    if os.name != "nt":
        return 0.0
    try:
        import ctypes
        from ctypes import wintypes

        class _FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            i = (idle.dwHighDateTime << 32) | idle.dwLowDateTime
            k = (kern.dwHighDateTime << 32) | kern.dwLowDateTime
            u = (user.dwHighDateTime << 32) | user.dwLowDateTime
            with _HW_LOCK:
                prev = _CPU_LAST.get("v")
                _CPU_LAST["v"] = (i, k, u)
            if prev:
                total = (k - prev[1]) + (u - prev[2])
                if total > 0:
                    return round(max(0.0, min(100.0, (total - (i - prev[0])) * 100.0 / total)), 1)
    except Exception:
        pass
    return 0.0


def _gpu_live(device: int = 0) -> dict[str, Any]:
    """Queries live GPU utilization/VRAM/temperature with a 1-second per-device cache."""
    dev = max(0, int(device or 0))
    now = time.monotonic()
    with _HW_LOCK:
        cached = _GPU_LIVE_CACHE.get(dev)
        if cached and (now - cached[0]) < 1.0:
            return dict(cached[1])
    out: dict[str, Any] = {
        "ok": False,
        "device": dev,
        "util": None,
        "mem_used_gb": None,
        "mem_total_gb": None,
        "temp": None,
        "power": None,
        "power_limit": None,
    }
    smi = _find_nvidia_smi()
    if smi:
        try:
            proc = subprocess.run(
                [
                    smi,
                    "-i",
                    str(dev),
                    "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            lines = (proc.stdout or "").strip().splitlines()
            parts = [x.strip() for x in lines[0].split(",")] if lines else []
            if len(parts) >= 4:
                def _num(v: str) -> float | None:
                    try:
                        val = float(v)
                        return round(val, 1) if math.isfinite(val) else None
                    except Exception:
                        return None

                u_mib = _num(parts[1])
                t_mib = _num(parts[2])
                out.update({
                    "ok": True,
                    "util": _num(parts[0]),
                    "mem_used_gb": round(u_mib / 1024.0, 2) if u_mib is not None else None,
                    "mem_total_gb": round(t_mib / 1024.0, 1) if t_mib is not None else None,
                    "temp": _num(parts[3]),
                    "power": _num(parts[4]) if len(parts) > 4 else None,
                    "power_limit": _num(parts[5]) if len(parts) > 5 else None,
                })
        except Exception:
            pass
    with _HW_LOCK:
        _GPU_LIVE_CACHE[dev] = (now, dict(out))
    return out


def _record_last_run(
    kind: str,
    *,
    checkpoint: str = "",
    lora: str = "",
    size: str = "",
    frames: int = 0,
    duration: float = 0.0,
    quant: str = "",
    shots: int = 1,
    name: str = "",
) -> None:
    rec = {
        "kind": kind,
        "checkpoint": Path(checkpoint).stem if checkpoint else "",
        "lora": Path(lora).stem if lora and lora not in ("auto", "none") else "",
        "size": size,
        "frames": int(frames or 0),
        "duration": round(float(duration or 0.0), 1),
        "quant": quant,
        "shots": max(1, int(shots or 1)),
        "name": name,
        "at": datetime.datetime.now().strftime("%H:%M:%S"),
    }
    with _HW_LOCK:
        _LAST_RUN.clear()
        _LAST_RUN.update(rec)


def _load_last_run_from_meta() -> dict[str, Any]:
    newest_t = 0.0
    newest_p: Path | None = None
    for sub in ("swaps", "videos", "images", "upscales"):
        sub_dir = OUTPUT_DIR / sub
        if not sub_dir.is_dir():
            continue
        for mp in sub_dir.glob("*.meta.json"):
            try:
                mt = float(mp.stat().st_mtime)
                if mt > newest_t:
                    newest_t = mt
                    newest_p = mp
            except OSError:
                continue
    if newest_p is None:
        return {}
    try:
        obj = json.loads(_read_text_with_fallback(newest_p))
    except Exception:
        return {}
    if not isinstance(obj, dict):
        return {}
    dur = float(obj.get("duration") or obj.get("seconds") or 0.0)
    frames = int(obj.get("frames") or (round(dur * 24) if dur > 0 else 0))
    return {
        "kind": str(obj.get("kind") or ""),
        "checkpoint": Path(str(obj.get("checkpoint") or "")).stem if obj.get("checkpoint") else "",
        "lora": Path(str(obj.get("lora") or "")).stem if obj.get("lora") not in (None, "", "auto", "none") else "",
        "size": str(obj.get("size") or ""),
        "frames": frames,
        "duration": round(dur, 1),
        "shots": max(1, int(obj.get("shots_count") or 1)),
        "name": newest_p.stem.replace(".meta", ""),
        "at": str(obj.get("created_at") or "")[-8:],
    }


def _run_fingerprint(cfg: dict[str, Any]) -> dict[str, Any]:
    with _HW_LOCK:
        if not _LAST_RUN:
            loaded = _load_last_run_from_meta()
            if loaded:
                _LAST_RUN.update(loaded)
        info = dict(_LAST_RUN)
    with _DOCTOR_CACHE_LOCK:
        doc_ver = str((_DOCTOR_CACHE.get("data") or {}).get("tela_version") or "").strip()
    bits: list[str] = []
    if doc_ver:
        bits.append(f"tela {doc_ver}")
    tq = str(cfg.get("text_quant") or "").upper()
    if tq and tq != "AUTO":
        bits.append(f"text={tq}")
    if info.get("lora"):
        bits.append(str(info["lora"])[:18])
    if info.get("size"):
        bits.append(str(info["size"]))
    if info.get("frames"):
        bits.append(f"{info['frames']}帧")
    shots_n = int(info.get("shots") or 1)
    if shots_n > 1:
        bits.append(f"{shots_n}镜")
    detail = " · ".join(x for x in (info.get("checkpoint"), info.get("name"), info.get("at")) if x)
    return {
        "text": " · ".join(bits) if bits else "就绪",
        "detail": detail,
        "has_run": bool(info),
    }


# ==============================================================================
# Core Routes: Status, Hardware Telemetry, Tasks, Logs, Recipes, Settings
# ==============================================================================
@app.get("/", response_class=HTMLResponse)
def index_page() -> FileResponse:
    return FileResponse(STUDIO_DIR / "static" / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico() -> FileResponse:
    return FileResponse(STUDIO_DIR / "static" / "favicon.svg", media_type="image/svg+xml")


@app.get("/api/hw")
def api_hw() -> dict[str, Any]:
    """Lightweight 3-second telemetry endpoint for the top hardware & run-fingerprint strip."""
    cfg = load_config()
    dev = get_active_gpu_device(cfg)
    gpu = _gpu_live(device=dev)
    cpu_pct = _cpu_percent()
    mem = get_host_memory_info()
    ram_tot = float(mem.get("ram_total_gb") or 0.0)
    ram_avail = float(mem.get("ram_avail_gb") or 0.0)
    ram_used = round(max(0.0, ram_tot - ram_avail), 1)
    ram_pct = round(ram_used * 100.0 / ram_tot, 1) if ram_tot > 0 else 0.0
    return {
        "ok": True,
        "gpu": gpu,
        "cpu": {"pct": cpu_pct},
        "ram": {"used_gb": ram_used, "total_gb": ram_tot, "pct": ram_pct},
        "task": {
            "running": bool(TASKS.running),
            "title": TASKS.title or "",
            "progress": TASKS.progress_text or "",
        },
        "run": _run_fingerprint(cfg),
    }


@app.post("/api/video/detect-cuts")
def api_video_detect_cuts(req: DetectCutsReq) -> dict[str, Any]:
    if not req.video_path.strip():
        raise HTTPException(status_code=400, detail="请先上传或选择视频文件")
    vpath = _ensure_upload_path(req.video_path)
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise HTTPException(status_code=400, detail="识别视频切镜需要 FFmpeg，请先在『模型管家』配置完整版 FFmpeg。")
    meta = probe_media_file(vpath)
    dur = float(meta.get("duration") or 0.0)
    fps = float(meta.get("fps") or 24.0) or 24.0
    if dur <= 0:
        raise HTTPException(status_code=400, detail="无法读取视频时长，请检查视频文件完整性。")
    cuts = detect_shot_cuts(vpath, ffmpeg, threshold=req.threshold)
    segments = plan_shot_segments(dur, cuts, fps=fps)
    return {
        "ok": True,
        "duration": round(dur, 2),
        "fps": round(fps, 2),
        "cuts": cuts,
        "segments": segments,
    }


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    cfg = load_config()
    models_path = Path(cfg["models_dir"]) if cfg.get("models_dir") else None
    cuda_info = check_cuda_runtime_details()
    gpus = enumerate_nvidia_gpus()
    active_dev = get_active_gpu_device(cfg, gpus=gpus)
    drv_info = inspect_nvidia_driver(device=active_dev)
    ffmpeg_caps = probe_ffmpeg_capabilities()
    ffmpeg_path = ffmpeg_caps["ffmpeg_path"]
    ffprobe_path = ffmpeg_caps["ffprobe_path"]
    doctor = run_tela_doctor(cfg.get("models_dir", ""), device=active_dev)
    scan = scan_models_directory(
        models_path,
        gpu_cc=doctor.get("gpu_cc", 0),
        extra_roots=_fallback_model_roots(cfg, doctor),
        tela_version=str(doctor.get("tela_version") or ""),
    )
    extra_roots_summary: list[dict[str, Any]] = []
    for ep in cfg.get("extra_models_dirs") or []:
        ep_p = Path(ep)
        if ep_p.is_dir():
            sub_scan = scan_models_directory(
                ep_p,
                gpu_cc=doctor.get("gpu_cc", 0),
                tela_version=str(doctor.get("tela_version") or ""),
            )
            extra_roots_summary.append({
                "path": ep,
                "exists": True,
                "installed_count": sum(bool(item["installed"]) for item in sub_scan["catalog"]),
                "checkpoint_count": len(sub_scan["available_dit"]),
            })
        else:
            extra_roots_summary.append({
                "path": ep,
                "exists": False,
                "installed_count": 0,
                "checkpoint_count": 0,
            })
    scan["extra_roots_summary"] = extra_roots_summary
    if models_path:
        for item in scan["catalog"]:
            if item["installed"]:
                continue
            temp = models_path / "_studio_dl_tmp"
            item["has_download_cache"] = (
                bool(item.get("hf_path") and (temp / item["hf_path"]).is_file())
                or bool(item.get("ms_path") and (temp / "modelscope" / item["id"] / item["ms_path"]).is_file())
            )
    # Never leak API key plaintext unnecessarily while indicating configured status
    safe_cfg = dict(cfg)
    safe_cfg["gpu_device"] = active_dev
    safe_cfg["has_llm_key"] = bool((cfg.get("llm_api_key") or "").strip())
    safe_cfg["llm_api_key"] = ""
    safe_cfg["mcp_lan_token"] = ""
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
            "cuda_toolkit": cuda_info.get("toolkit", "cu12"),
            "cuda_missing_dlls": cuda_info["missing_dlls"],
            "driver": drv_info,
            "gpus": gpus,
            "active_gpu_device": active_dev,
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", "").strip(),
            "ffmpeg_ok": bool(ffmpeg_caps["ok"]),
            "ffmpeg_path": ffmpeg_path,
            "ffprobe_path": ffprobe_path,
            "ffmpeg_version": ffmpeg_caps["version"],
            "ffmpeg_full_build": ffmpeg_caps["is_full_build"],
            "ffmpeg_in_path": ffmpeg_caps["in_user_path"],
            "ffmpeg_needs_upgrade": ffmpeg_caps["needs_upgrade"],
            "ffmpeg_has_libx264": ffmpeg_caps["has_libx264"],
            "doctor": doctor,
            "vram_presets": compute_vram_budget_presets(
                float(doctor.get("vram_total_gb") or 0.0),
                float(doctor.get("vram_free_gb") or 0.0),
                tela_version=str(doctor.get("tela_version") or ""),
            ),
            "drives": list_windows_drives(),
        },
        "models": scan,
        "update": _build_update_local_meta(cfg, doctor),
        "queue": QUEUE_CTRL.snapshot(),
        "mcp": _build_mcp_status(cfg),
        "task": {
            "running": TASKS.running,
            "task_type": TASKS.task_type,
            "title": TASKS.title,
            "progress_text": TASKS.progress_text,
            "elapsed_sec": TASKS.elapsed_sec,
            "elapsed_text": fmt_elapsed(TASKS.elapsed_sec) if TASKS.elapsed_sec else "",
            "last_error": TASKS.last_error,
            "last_result": TASKS.last_result,
            "download_items": TASKS.download_snapshot(),
        },
    }


@app.post("/api/preview-cmd")
def api_preview_cmd(req: PreviewCmdReq) -> dict[str, Any]:
    """Single source of truth preview + L0-L6 conflict & anti-WDDM VRAM diagnostics."""
    cfg = load_config()
    models_dir = cfg.get("models_dir", "")
    doc = run_tela_doctor(models_dir) if req.fresh else get_cached_doctor(models_dir, max_age=8.0)
    return _preview_render_plan(req, cfg, doc)


def _preview_render_plan(req: PreviewCmdReq, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    raw = dict(req.params or {})
    task_kind = (req.task or "video").strip().lower()
    if task_kind == "video":
        raw.setdefault("prompt", "")
        vreq = VideoGenReq(**{k: v for k, v in raw.items() if k in VideoGenReq.model_fields})
        plan = compile_video_plan(vreq, cfg, doc, is_preview=True)
    elif task_kind == "swap":
        if not str(raw.get("role_image") or "").strip() and not (raw.get("refmods") or []):
            raw["role_image"] = "<role_image>"
        raw.setdefault("guide_video", "<guide_video>")
        clip_dur = float(raw.pop("clip_duration", 0.0) or 0.0)
        sreq = SwapGenReq(**{k: v for k, v in raw.items() if k in SwapGenReq.model_fields})
        plan = compile_swap_plan(sreq, cfg, doc, clip_dur=clip_dur, is_preview=True)
    elif task_kind == "upscale":
        ureq = UpscaleReq(**{k: v for k, v in raw.items() if k in UpscaleReq.model_fields})
        plan = compile_upscale_plan(ureq, cfg, doc, is_preview=True)
    else:
        raw.setdefault("prompt", "")
        ireq = ImageGenReq(**{k: v for k, v in raw.items() if k in ImageGenReq.model_fields})
        plan = compile_image_plan(ireq, cfg, doc, is_preview=True)
    plan.pop("cmd", None)
    plan.pop("post_upscale_cmd", None)
    plan.pop("stage2_tmp_path", None)
    plan["readiness"] = _plan_readiness(plan, task_kind)
    return plan


@app.get("/api/task")
def api_task_state() -> dict[str, Any]:
    return {
        "running": TASKS.running,
        "task_type": TASKS.task_type,
        "title": TASKS.title,
        "progress_text": TASKS.progress_text,
        "elapsed_sec": TASKS.elapsed_sec,
        "elapsed_text": fmt_elapsed(TASKS.elapsed_sec) if TASKS.elapsed_sec else "",
        "last_error": TASKS.last_error,
        "last_result": TASKS.last_result,
        "download_items": TASKS.download_snapshot(),
        "queue": QUEUE_CTRL.snapshot(),
    }


@app.post("/api/task/cancel")
def api_task_cancel() -> dict[str, Any]:
    TASKS.cancel()
    return {"ok": True}


@app.get("/api/logs/full")
def api_logs_full() -> dict[str, Any]:
    with TASKS.lock:
        lines = list(TASKS.history)
    return {"lines": lines, "log_file": str(DEBUG_LOG_FILE)}


@app.get("/api/logs/stream")
async def api_logs_stream() -> StreamingResponse:
    q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=500)
    with TASKS.lock:
        hist_slice = list(TASKS.history)[-450:]
        hud_lines_snap = list(TASKS.hud_lines)
        hud_status_snap = TASKS.hud_status
    # Replay only the latest 450 log lines so live HUD frames/status are never evicted by queue.Full
    for old_line in hist_slice:
        try:
            q.put_nowait({"line": old_line})
        except queue.Full:
            break
    if hud_lines_snap:
        try:
            q.put_nowait({"hud_lines": hud_lines_snap})
        except queue.Full:
            pass
    if hud_status_snap:
        try:
            q.put_nowait({"hud_status": hud_status_snap})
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


@app.get("/api/prompts")
def api_list_prompts(kind: str = "") -> dict[str, Any]:
    return list_prompts_payload(kind)


@app.post("/api/prompts/temp")
def api_record_temp_prompt(req: PromptItemReq) -> dict[str, Any]:
    item = record_session_prompt(req.kind, req.text)
    payload = list_prompts_payload()
    return {"ok": True, "item": item, **payload}


@app.delete("/api/prompts/temp/{prompt_id}")
def api_delete_temp_prompt(prompt_id: str) -> dict[str, Any]:
    delete_session_prompt(prompt_id)
    return {"ok": True, **list_prompts_payload()}


@app.post("/api/prompts/saved")
def api_save_prompt(req: PromptItemReq) -> dict[str, Any]:
    kind = (req.kind or "").strip().lower()
    text = (req.text or "").strip()
    if kind not in _VALID_PROMPT_KINDS:
        raise HTTPException(status_code=400, detail="无效的提示词类型")
    if not text:
        raise HTTPException(status_code=400, detail="请先输入提示词内容")
    saved = load_saved_prompts()
    now_str = datetime.datetime.now().strftime("%m-%d %H:%M")
    existing = next((p for p in saved if p["kind"] == kind and p["text"] == text), None)
    if existing:
        if req.title.strip():
            existing["title"] = req.title.strip()[:48]
        existing["saved_at"] = now_str
        saved = [existing] + [p for p in saved if p["id"] != existing["id"]]
        entry = existing
    else:
        entry = {
            "id": f"prm_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}",
            "kind": kind,
            "title": (req.title or "").strip()[:48] or _prompt_short_title(text),
            "text": text,
            "saved_at": now_str,
        }
        saved.insert(0, entry)
    save_saved_prompts(saved)
    return {"ok": True, "item": entry, **list_prompts_payload()}


@app.delete("/api/prompts/saved/{prompt_id}")
def api_delete_saved_prompt(prompt_id: str) -> dict[str, Any]:
    saved = [p for p in load_saved_prompts() if p.get("id") != prompt_id]
    save_saved_prompts(saved)
    return {"ok": True, **list_prompts_payload()}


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
def api_pick_folder(request: Request) -> dict[str, str]:
    if os.name != "nt":
        return {"path": ""}
    title = message("请选择文件夹", request_language(request.headers.get("accept-language", ""))).replace("'", "''")
    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
        f"$f.Description = '{title}'; "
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


@app.post("/api/scan-model-directory")
def api_scan_model_directory(req: ComfySetupReq) -> dict[str, Any]:
    if not req.path.strip().strip('"').strip():
        raise HTTPException(status_code=400, detail="请先选择或输入模型目录路径")
    models_dir = _resolve_comfy_models_dir(req.path)
    if not models_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"找不到目录：{models_dir}")
    cfg = load_config()
    doc = get_cached_doctor(cfg.get("models_dir", ""))
    scan = scan_models_directory(
        models_dir,
        gpu_cc=doc.get("gpu_cc", 0),
        tela_version=str(doc.get("tela_version") or ""),
    )
    return {
        "models_dir": str(models_dir),
        "installed_count": sum(bool(item["installed"]) for item in scan["catalog"]),
        "checkpoint_count": len(scan["available_dit"]),
    }


@app.post("/api/setup-comfyui")
def api_setup_comfyui(req: ComfySetupReq) -> dict[str, Any]:
    if not req.path.strip():
        raise HTTPException(status_code=400, detail="请先选择或输入 ComfyUI 目录路径")
    models_dir = _resolve_comfy_models_dir(req.path)
    if not models_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"找不到目录：{models_dir}")

    for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
        (models_dir / sub).mkdir(parents=True, exist_ok=True)

    # Read-only ComfyUI scan (#16): do NOT mutate ComfyUI folders with hardlinks; pass nested paths directly to tela.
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
        "linked_count": 0,
        "linked_files": [],
        "scan": scan_models_directory(
            models_dir,
            gpu_cc=doc.get("gpu_cc", 0),
            tela_version=str(doc.get("tela_version") or ""),
        ),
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
        "scan": scan_models_directory(
            models_dir,
            gpu_cc=doc.get("gpu_cc", 0),
            tela_version=str(doc.get("tela_version") or ""),
        ),
    }


@app.post("/api/settings")
def api_save_settings(req: SettingsReq) -> dict[str, Any]:
    cfg = load_config()
    if req.models_dir is not None and req.models_dir.strip():
        mdir = _resolve_comfy_models_dir(req.models_dir)
        prev_mdir = str(cfg.get("models_dir") or "").strip()
        if str(mdir) != prev_mdir or not mdir.is_dir():
            try:
                for sub in ("diffusion_models", "text_encoders", "vae", "loras", "refmods"):
                    (mdir / sub).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"无法创建或访问模型目录 {mdir}：{exc}") from exc
        set_persistent_env_models(str(mdir))
        cfg["models_dir"] = str(mdir)
    if req.gpu_device is not None:
        cfg["gpu_device"] = max(0, int(req.gpu_device))
        _invalidate_gpu_caches()
    if req.vram_policy is not None:
        raw_pol = str(req.vram_policy).strip().lower()
        if raw_pol not in ("auto", "quality", "speed", "low_vram"):
            raise HTTPException(status_code=400, detail="无效的显存策略 (vram_policy)")
        cfg["vram_policy"] = raw_pol
    if req.vram_budget_mode is not None:
        raw_bm = str(req.vram_budget_mode).strip().lower()
        if raw_bm not in ("recommended", "low", "high", "custom"):
            raise HTTPException(status_code=400, detail="无效的显存预算档位 (vram_budget_mode)")
        cfg["vram_budget_mode"] = raw_bm
    if req.vram_budget_custom_gb is not None:
        try:
            cus_v = float(req.vram_budget_custom_gb)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="自定义显存上限必须是有效数字") from exc
        if not math.isfinite(cus_v) or cus_v < 0:
            raise HTTPException(status_code=400, detail="自定义显存上限不能为负数或无穷大")
        if cus_v > 0:
            cfg["vram_budget_custom_gb"] = round(cus_v, 1)
    if cfg.get("vram_budget_mode") == "custom":
        cus_saved = float(cfg.get("vram_budget_custom_gb") or 0.0)
        doc_lim = get_cached_doctor(cfg.get("models_dir", ""), max_age=30.0, device=cfg.get("gpu_device"))
        vram_tot_lim = float(doc_lim.get("vram_total_gb") or 0.0)
        presets = compute_vram_budget_presets(
            vram_tot_lim,
            float(doc_lim.get("vram_free_gb") or 0.0),
            tela_version=str(doc_lim.get("tela_version") or ""),
        )
        min_g = float(presets["min_custom_gb"])
        max_g = float(presets["max_custom_gb"]) if vram_tot_lim > 0 else 96.0
        if cus_saved < min_g or (max_g > 0 and cus_saved > max_g):
            if req.vram_budget_custom_gb is not None or req.vram_budget_mode is not None:
                # User is actively editing the budget -> surface a hard validation error.
                raise HTTPException(
                    status_code=400,
                    detail=f"自定义显存上限必须在 {min_g:g} ~ {max_g:g} GB 之间（当前为 {cus_saved:g} GB）。",
                )
            # Unrelated save (e.g. GPU switch): clamp the stale budget into the new
            # GPU's bounds instead of blocking the whole settings save with HTTP 400.
            cfg["vram_budget_custom_gb"] = round(max(min_g, min(max_g, cus_saved)), 1)
    if req.ram_budget_mode is not None:
        raw_rm = str(req.ram_budget_mode).strip().lower()
        if raw_rm not in ("auto", "custom"):
            raise HTTPException(status_code=400, detail="无效的系统内存预算模式 (ram_budget_mode)")
        cfg["ram_budget_mode"] = raw_rm
    if req.ram_budget_custom_gb is not None:
        try:
            cus_r = float(req.ram_budget_custom_gb)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="自定义系统内存上限必须是有效数字") from exc
        if not math.isfinite(cus_r) or cus_r < 0:
            raise HTTPException(status_code=400, detail="自定义系统内存上限不能为负数或无穷大")
        if cus_r > 0:
            cfg["ram_budget_custom_gb"] = round(cus_r, 1)
    if cfg.get("ram_budget_mode") == "custom":
        ram_saved = float(cfg.get("ram_budget_custom_gb") or 0.0)
        host_mem = get_host_memory_info()
        ram_tot = float(host_mem.get("ram_total_gb") or 0.0)
        max_r = max(128.0, round(ram_tot * 2.0, 1)) if ram_tot > 0 else 1024.0
        if ram_saved < 4.0 or ram_saved > max_r:
            if req.ram_budget_custom_gb is not None or req.ram_budget_mode is not None:
                # User is actively editing the RAM budget -> surface a hard validation error.
                raise HTTPException(
                    status_code=400,
                    detail=f"自定义系统内存上限必须在 4 ~ {max_r:g} GB 之间（当前为 {ram_saved:g} GB）。",
                )
            # Unrelated save (e.g. GPU switch): clamp the stale RAM budget into bounds
            # instead of blocking the whole settings save with HTTP 400.
            cfg["ram_budget_custom_gb"] = round(max(4.0, min(max_r, ram_saved)), 1)
    if req.spill_dir is not None:
        sdir = req.spill_dir.strip().strip('"')
        if sdir:
            sp = Path(sdir)
            try:
                sp.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"无法创建内存溢出目录 {sp}：{exc}") from exc
        cfg["spill_dir"] = sdir
    if req.text_quant is not None:
        cfg["text_quant"] = _normalize_text_quant(req.text_quant)
        cfg["text_int4"] = cfg["text_quant"] == "int4"
    elif req.text_int4 is not None:
        cfg["text_int4"] = bool(req.text_int4)
        cfg["text_quant"] = "int4" if cfg["text_int4"] else "auto"
    if req.gpu_limit is not None:
        cfg["gpu_limit"] = _normalize_gpu_limit(req.gpu_limit)
    if req.comfyui_fallback is not None:
        cfg["comfyui_fallback"] = bool(req.comfyui_fallback)
        _invalidate_gpu_caches()
    if req.extra_models_dirs is not None:
        norm_extra_dirs: list[str] = []
        prim_key = _norm_model_dir_key(str(cfg.get("models_dir") or ""))
        seen_ed: set[str] = set()
        for raw_ed in req.extra_models_dirs:
            s_ed = str(raw_ed or "").strip().strip('"').strip()
            if not s_ed:
                continue
            ed_p = _resolve_comfy_models_dir(s_ed)
            if not ed_p.is_dir():
                raise HTTPException(status_code=400, detail=f"找不到附加模型目录：{ed_p}")
            ed_str = str(ed_p)
            ed_k = _norm_model_dir_key(ed_str)
            if ed_k == prim_key or ed_k in seen_ed:
                continue
            seen_ed.add(ed_k)
            norm_extra_dirs.append(ed_str)
        if norm_extra_dirs != (cfg.get("extra_models_dirs") or []):
            _invalidate_gpu_caches()
        cfg["extra_models_dirs"] = norm_extra_dirs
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
    if req.auto_check_update is not None:
        cfg["auto_check_update"] = bool(req.auto_check_update)
    if req.update_mirror is not None:
        try:
            cfg["update_mirror"] = normalize_update_mirror(req.update_mirror)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if req.model_download_source is not None:
        raw_dl_source = str(req.model_download_source or "").strip().lower()
        if raw_dl_source not in MODEL_DOWNLOAD_SOURCES:
            raise HTTPException(status_code=400, detail="不支持的模型下载源路由")
        cfg["model_download_source"] = raw_dl_source
    if req.skipped_update_version is not None:
        cfg["skipped_update_version"] = req.skipped_update_version.strip().lstrip("vV")[:32]
    if req.expert_override_default is not None:
        cfg["expert_override_default"] = bool(req.expert_override_default)
    mcp_touched = False
    if req.mcp_lan_port is not None:
        port_val = int(req.mcp_lan_port)
        if not (1024 <= port_val <= 65535):
            raise HTTPException(status_code=400, detail="端口号必须在 1024-65535 之间")
        if int(cfg.get("mcp_lan_port") or DEFAULT_MCP_PORT) != port_val:
            cfg["mcp_lan_port"] = port_val
            mcp_touched = True
    if req.mcp_lan_enabled is not None:
        want_mcp = bool(req.mcp_lan_enabled)
        if bool(cfg.get("mcp_lan_enabled")) != want_mcp:
            cfg["mcp_lan_enabled"] = want_mcp
            mcp_touched = True
    if cfg.get("mcp_lan_enabled") and not str(cfg.get("mcp_lan_token") or "").strip():
        cfg["mcp_lan_token"] = generate_mcp_token()
    save_config(cfg)
    mcp_res = _sync_mcp_server_from_config(cfg) if mcp_touched else _build_mcp_status(cfg)
    safe_cfg = dict(cfg)
    safe_cfg["has_llm_key"] = bool((cfg.get("llm_api_key") or "").strip())
    safe_cfg["llm_api_key"] = ""
    safe_cfg["mcp_lan_token"] = ""
    return {"ok": True, "config": safe_cfg, "mcp": mcp_res}


# ==============================================================================
# Tela Studio Self-Updater & Compatible Tela Engine Metadata (Plan A)
# ==============================================================================
def _build_update_local_meta(cfg: dict[str, Any], doctor: dict[str, Any] | None = None) -> dict[str, Any]:
    paths = get_update_paths(ROOT_DIR)
    cached = load_cached_check(ROOT_DIR, max_age_sec=0)
    last_res = read_last_result(ROOT_DIR)
    unseen_res = last_res if (last_res and not last_res.get("seen")) else None
    git_managed = is_git_repo(ROOT_DIR)
    supervised = os.environ.get("TELA_SUPERVISED") == "1"
    pending_apply = paths["pending_file"].is_file()
    local_tela = (doctor or {}).get("tela_version") if isinstance(doctor, dict) else get_tela_version()
    tela_exists = (doctor or {}).get("tela_exists") if isinstance(doctor, dict) else TELA_EXE.is_file()
    min_tela = (
        str(cached.get("min_tela_version") or RECOMMENDED_TELA_VERSION)
        if (cached and cached.get("update_available"))
        else RECOMMENDED_TELA_VERSION
    )
    best_tela = (
        str(cached.get("best_tela_version") or BEST_TELA_VERSION)
        if (cached and cached.get("update_available"))
        else BEST_TELA_VERSION
    )
    tela_compat = evaluate_tela_compatibility(
        str(local_tela or ""),
        bool(tela_exists),
        min_tela_version=min_tela,
        best_tela_version=best_tela,
    )
    return {
        "current_version": STUDIO_VERSION,
        "git_managed": git_managed,
        "supervised": supervised,
        "pending_apply": pending_apply,
        "auto_check_update": cfg.get("auto_check_update", True) is not False,
        "update_mirror": cfg.get("update_mirror", ""),
        "skipped_update_version": cfg.get("skipped_update_version", ""),
        "backups": list_backups(ROOT_DIR),
        "unseen_result": unseen_res,
        "tela_compat": tela_compat,
        "releases_url": GITHUB_RELEASES_URL,
        "tela_releases_url": TELA_RELEASES_URL,
    }


def _enrich_update_check_response(
    raw: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    res = dict(raw)
    git_managed = is_git_repo(ROOT_DIR)
    supervised = os.environ.get("TELA_SUPERVISED") == "1"
    skipped_ver = str(cfg.get("skipped_update_version") or "").strip().lstrip("vV")
    latest_ver = str(res.get("latest_version") or "").strip().lstrip("vV")
    update_avail = bool(res.get("update_available"))
    has_sha = bool(res.get("has_verified_sha256"))
    has_asset = bool(res.get("asset_url"))

    local_tela = get_tela_version()
    tela_exists = TELA_EXE.is_file()
    min_tela = str(res.get("min_tela_version") or RECOMMENDED_TELA_VERSION)
    best_tela = str(res.get("best_tela_version") or BEST_TELA_VERSION)
    if not update_avail:
        min_tela = RECOMMENDED_TELA_VERSION
        best_tela = BEST_TELA_VERSION

    res["current_version"] = STUDIO_VERSION
    res["git_managed"] = git_managed
    res["supervised"] = supervised
    res["skipped"] = bool(update_avail and skipped_ver and latest_ver == skipped_ver)
    res["can_self_update"] = bool(update_avail and not git_managed and has_sha and has_asset)
    if update_avail and git_managed:
        res["block_reason"] = "检测到当前目录为 Git 仓库，请使用 git pull 更新，避免覆盖本地代码库。"
    elif update_avail and not has_asset:
        res["block_reason"] = "该版本未附带标准 Release 压缩包，请前往 GitHub Releases 手动下载。"
    elif update_avail and not has_sha:
        res["block_reason"] = "缺少官方 SHA-256 校验值，已拒绝自动覆盖，请前往 GitHub Releases 手动核对下载。"
    else:
        res["block_reason"] = ""
    res["pending_apply"] = get_update_paths(ROOT_DIR)["pending_file"].is_file()
    res["backups"] = list_backups(ROOT_DIR)
    res["tela_compat"] = evaluate_tela_compatibility(
        local_tela,
        tela_exists,
        min_tela_version=min_tela,
        best_tela_version=best_tela,
    )
    return res


@app.get("/api/update/status")
def api_update_status() -> dict[str, Any]:
    cfg = load_config()
    meta = _build_update_local_meta(cfg)
    cached = load_cached_check(ROOT_DIR, max_age_sec=0)
    if cached and cached.get("current_version") == STUDIO_VERSION:
        meta["last_check"] = _enrich_update_check_response(cached, cfg)
    else:
        meta["last_check"] = None
    return meta


@app.get("/api/update/check")
def api_update_check(force: bool = False) -> dict[str, Any]:
    cfg = load_config()
    mirror = str(cfg.get("update_mirror") or "")
    if not force:
        cached = load_cached_check(ROOT_DIR)
        if cached and cached.get("ok") and cached.get("current_version") == STUDIO_VERSION:
            return _enrich_update_check_response(cached, cfg)
    res = check_remote_release(
        current_version=STUDIO_VERSION,
        default_min_tela=RECOMMENDED_TELA_VERSION,
        default_best_tela=BEST_TELA_VERSION,
        mirror=mirror,
        timeout=8.0,
    )
    if res.get("ok"):
        save_cached_check(ROOT_DIR, res)
    return _enrich_update_check_response(res, cfg)


def _worker_prepare_studio_update(mirror_override: str | None) -> dict[str, Any]:
    if is_git_repo(ROOT_DIR):
        raise RuntimeError("检测到当前目录为 Git 仓库，请使用 git pull 更新，避免覆盖本地代码库。")

    cfg = load_config()
    mirror = normalize_update_mirror(
        mirror_override if mirror_override is not None else str(cfg.get("update_mirror") or "")
    )
    TASKS.log("→ 正在核对 GitHub 最新正式版元数据与官方 SHA-256 校验值...")
    info = check_remote_release(
        current_version=STUDIO_VERSION,
        default_min_tela=RECOMMENDED_TELA_VERSION,
        default_best_tela=BEST_TELA_VERSION,
        mirror=mirror,
        timeout=12.0,
    )
    if not info.get("ok"):
        raise RuntimeError(info.get("error") or "暂时无法连接 GitHub 获取更新信息。")
    if not info.get("update_available"):
        TASKS.log(f"✓ 当前已是最新版本 v{STUDIO_VERSION}，无需更新。")
        return {
            "kind": "update",
            "ready_to_restart": False,
            "already_latest": True,
            "from_version": STUDIO_VERSION,
            "to_version": info.get("latest_version") or STUDIO_VERSION,
        }
    if not info.get("asset_url") or not info.get("asset_name"):
        raise RuntimeError("最新版本缺少标准 Release 压缩包，请前往 GitHub 手动下载。")
    if not info.get("has_verified_sha256"):
        raise RuntimeError("缺少官方 SHA-256 校验值，已拒绝自动覆盖，请前往 GitHub Releases 手动核对下载。")

    latest_ver = str(info["latest_version"])
    expected_sha = str(info["expected_sha256"])
    paths = get_update_paths(ROOT_DIR)
    archive_path = paths["updates_dir"] / Path(str(info["asset_name"])).name

    download_release_archive(
        str(info["asset_url"]),
        archive_path,
        mirror=mirror,
        log_cb=TASKS.log,
        cancel_cb=lambda: TASKS.cancel_flag,
    )

    TASKS.log(f"→ 正在校验压缩包 SHA-256 与白名单路径安全 ({expected_sha[:12]}…)...")
    validate_update_archive(archive_path, expected_sha256=expected_sha, require_core_files=True)
    TASKS.log("  ✓ SHA-256 与白名单路径校验通过！")

    TASKS.log(f"→ 正在备份当前版本 v{STUDIO_VERSION}（不触碰配置文件、模型与输出作品）...")
    backup_zip = create_backup(ROOT_DIR, STUDIO_VERSION)
    TASKS.log(f"  ✓ 旧版备份已保存：{backup_zip.name}")

    TASKS.log("→ 正在安全解压到更新暂存区...")
    pending = stage_archive_for_apply(
        ROOT_DIR,
        archive_path,
        action="apply_update",
        from_version=STUDIO_VERSION,
        to_version=latest_ver,
        backup_zip=backup_zip,
        expected_sha256=expected_sha,
    )
    TASKS.log(f"✓ 更新包 v{latest_ver} 已校验并准备就绪，即将安全重启应用更新...")
    return {
        "kind": "update",
        "ready_to_restart": True,
        "from_version": STUDIO_VERSION,
        "to_version": latest_ver,
        "backup_name": backup_zip.name,
        "file_count": pending["file_count"],
        "requirements_changed": pending["requirements_changed"],
        "supervised": os.environ.get("TELA_SUPERVISED") == "1",
    }


@app.post("/api/update/prepare")
def api_update_prepare(req: UpdatePrepareReq | None = None) -> dict[str, Any]:
    if TASKS.running or QUEUE_CTRL.is_any_busy():
        raise HTTPException(status_code=409, detail="当前有任务正在运行，请等待完成后再更新。")
    if is_git_repo(ROOT_DIR):
        raise HTTPException(
            status_code=400,
            detail="检测到当前目录为 Git 仓库，请使用 git pull 更新，避免覆盖本地代码库。",
        )
    mirror_override = req.mirror if req is not None else None
    if mirror_override is not None:
        try:
            normalize_update_mirror(mirror_override)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    TASKS.start_task(
        "update",
        "下载并校验 Tela Studio 新版本",
        _worker_prepare_studio_update,
        mirror_override,
    )
    return {"ok": True}


@app.post("/api/update/rollback")
def api_update_rollback(req: UpdateRollbackReq) -> dict[str, Any]:
    if TASKS.running or QUEUE_CTRL.is_any_busy():
        raise HTTPException(status_code=409, detail="当前有任务正在运行，请等待完成后再回滚。")
    if is_git_repo(ROOT_DIR):
        raise HTTPException(
            status_code=400,
            detail="检测到当前目录为 Git 仓库，请直接使用 git 命令切换版本。",
        )
    raw_name = Path((req.backup_name or "").strip()).name
    if not raw_name or not BACKUP_NAME_RE.match(raw_name):
        raise HTTPException(status_code=400, detail="备份文件名无效。")
    paths = get_update_paths(ROOT_DIR)
    backup_path = (paths["backups_dir"] / raw_name).resolve()
    if not backup_path.is_file() or not backup_path.is_relative_to(paths["backups_dir"].resolve()):
        raise HTTPException(status_code=404, detail="找不到指定的历史版本备份。")

    m = BACKUP_NAME_RE.match(raw_name)
    target_ver = m.group(1) if m else "0.0.0"
    try:
        safety_backup = create_backup(ROOT_DIR, STUDIO_VERSION, protect={backup_path.name})
        pending = stage_archive_for_apply(
            ROOT_DIR,
            backup_path,
            action="rollback",
            from_version=STUDIO_VERSION,
            to_version=target_ver,
            backup_zip=safety_backup,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"准备回滚包失败：{exc}") from exc

    return {
        "ok": True,
        "ready_to_restart": True,
        "from_version": STUDIO_VERSION,
        "to_version": target_ver,
        "file_count": pending["file_count"],
        "supervised": os.environ.get("TELA_SUPERVISED") == "1",
    }


def _schedule_server_exit(exit_code: int, delay_sec: float = 0.35) -> None:
    global _EXIT_CODE_OVERRIDE
    _EXIT_CODE_OVERRIDE = int(exit_code)

    def _trigger() -> None:
        time.sleep(delay_sec)
        try:
            MCP_SERVER.stop()
        except Exception:
            pass
        srv = _UVICORN_SERVER
        if srv is not None:
            srv.should_exit = True
            time.sleep(5.0)
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(int(exit_code))

    threading.Thread(target=_trigger, daemon=True).start()


@app.post("/api/update/restart")
def api_update_restart() -> dict[str, Any]:
    if TASKS.running or QUEUE_CTRL.is_any_busy() or QUEUE_CTRL.snapshot().get("pending_count", 0) > 0:
        raise HTTPException(status_code=409, detail="当前有任务正在运行，请等待完成后再重启应用更新。")
    paths = get_update_paths(ROOT_DIR)
    if not paths["pending_file"].is_file():
        raise HTTPException(status_code=400, detail="没有已校验就绪的待应用更新。")

    supervised = os.environ.get("TELA_SUPERVISED") == "1"
    if supervised:
        _schedule_server_exit(UPDATE_RESTART_EXIT_CODE, delay_sec=0.35)
        return {
            "ok": True,
            "restarting": True,
            "supervised": True,
            "message": "正在应用更新并重启 Tela Studio，页面将自动刷新...",
        }

    # Unsupervised launch (e.g. `python -m studio.app` directly): apply files safely right now, then stop.
    res = apply_pending_update(ROOT_DIR, skip_pip=False)
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("error") or "应用更新失败。")
    _schedule_server_exit(0, delay_sec=0.45)
    return {
        "ok": True,
        "restarting": False,
        "supervised": False,
        "applied": True,
        "to_version": res.get("to_version") or "",
        "message": "更新已安装完成，请重新启动 Tela Studio 后刷新页面。",
    }


@app.post("/api/update/skip")
def api_update_skip(req: UpdateSkipReq) -> dict[str, Any]:
    cfg = load_config()
    cfg["skipped_update_version"] = (req.version or "").strip().lstrip("vV")[:32]
    save_config(cfg)
    return {"ok": True, "skipped_update_version": cfg["skipped_update_version"]}


@app.post("/api/update/ack-result")
def api_update_ack_result() -> dict[str, Any]:
    mark_last_result_seen(ROOT_DIR)
    return {"ok": True}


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
        return probe_ffmpeg_capabilities()["ok"]
    caps = probe_ffmpeg_capabilities()
    if caps["ok"] and caps["has_libx264"]:
        return True
    for r in extra_roots:
        if not r or not r.is_dir():
            continue
        try:
            candidates = list(r.rglob("ffmpeg.exe"))
        except OSError:
            candidates = []
        for cand_ff in candidates:
            cand_probe = cand_ff.with_name("ffprobe.exe")
            if not cand_probe.is_file():
                continue
            ok_v, _ = _probe_exe_output(str(cand_ff), ["-version"])
            ok_e, enc_out = _probe_exe_output(str(cand_ff), ["-hide_banner", "-encoders"])
            ok_p, _ = _probe_exe_output(str(cand_probe), ["-version"])
            if not (ok_v and ok_p and ok_e and "libx264" in enc_out):
                continue
            tmp_ff = BIN_DIR / "ffmpeg.exe.tmp_borrow"
            tmp_fp = BIN_DIR / "ffprobe.exe.tmp_borrow"
            try:
                shutil.copy2(str(cand_ff), str(tmp_ff))
                shutil.copy2(str(cand_probe), str(tmp_fp))
                # Verify standalone portability in BIN_DIR (catches DLL-dependent non-static builds)
                ok_standalone, enc_standalone = _probe_exe_output(str(tmp_ff), ["-hide_banner", "-encoders"])
                ok_probe_standalone, _ = _probe_exe_output(str(tmp_fp), ["-version"])
                if ok_standalone and ok_probe_standalone and "libx264" in enc_standalone:
                    os.replace(str(tmp_ff), str(BIN_DIR / "ffmpeg.exe"))
                    os.replace(str(tmp_fp), str(BIN_DIR / "ffprobe.exe"))
                    return True
            finally:
                for leftover in (tmp_ff, tmp_fp):
                    if leftover.exists():
                        try:
                            leftover.unlink()
                        except OSError:
                            pass
    return False


def _pip_install_with_pypi_fallback(
    pkgs: list[str],
    *,
    desc: str,
    only_binary: bool = False,
    upgrade: bool = False,
) -> int:
    """Installs pip packages trying Tsinghua PyPI mirror first and falling back to official PyPI."""
    base_cmd = [sys.executable, "-m", "pip", "install"]
    if upgrade:
        base_cmd.append("-U")
    if only_binary:
        base_cmd.append("--only-binary=:all:")
    base_cmd.extend(pkgs)
    rc = TASKS.run_cmd([*base_cmd, "-i", "https://pypi.tuna.tsinghua.edu.cn/simple"])
    if rc != 0:
        TASKS.log(f"⚠ {desc} 清华源失败，切换官方 PyPI 源 (https://pypi.org/simple) 重试...")
        rc = TASKS.run_cmd([*base_cmd, "-i", "https://pypi.org/simple"])
    return rc


def _worker_fix_cublas() -> dict[str, Any]:
    details = check_cuda_runtime_details()
    if details["ok"]:
        tk = str(details.get("toolkit") or "cu12").upper()
        TASKS.log(f"✓ {tk} 核心运行库 (cudart / cublas / cublasLt) 已就绪！")
        return {"ok": True, "source": "already_installed"}

    missing = details["missing_dlls"]
    is_cu13 = details.get("toolkit") == "cu13"
    pkgs: list[str] = []
    if is_cu13:
        if "cudart64_13.dll" in missing:
            pkgs.append("nvidia-cuda-runtime-cu13")
        if "cublasLt64_13.dll" in missing:
            pkgs.append("nvidia-cublas-cu13")
        tk_label = "CUDA 13"
    else:
        if "cudart64_12.dll" in missing:
            pkgs.append("nvidia-cuda-runtime-cu12")
        if "cublas64_12.dll" in missing or "cublasLt64_12.dll" in missing:
            pkgs.append("nvidia-cublas-cu12")
        tk_label = "CUDA 12"

    TASKS.log(f"⬇ 正在通过 pip 安装 NVIDIA 官方 {tk_label} 运行库包 ({', '.join(pkgs)})...")
    rc = _pip_install_with_pypi_fallback(pkgs, desc=f"{tk_label} 运行库", only_binary=True)
    if rc != 0:
        raise RuntimeError(f"自动安装 {tk_label} 运行库失败，请检查网络连接或手动安装 NVIDIA {tk_label} Toolkit。")

    importlib.invalidate_caches()
    injected = inject_nvidia_cuda_paths()
    if not check_cuda_runtime_details()["ok"]:
        raise RuntimeError(f"安装已完成但仍未检测到 {tk_label} DLL，请重启程序后重试。")

    TASKS.log(f"✓ {tk_label} 运行库已就位：{', '.join(str(p) for p in injected)}")
    return {"ok": True, "packages": pkgs, "paths": [str(p) for p in injected]}


@app.post("/api/fix-cublas")
def api_fix_cublas() -> dict[str, Any]:
    TASKS.start_task("env_fix", "自动补齐 CUDA 运行库", _worker_fix_cublas)
    return {"ok": True}


def _download_file_stream(url: str, dst: Path, label: str, *, min_bytes: int = 10 * 1024 * 1024) -> bool:
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        headers = {"User-Agent": "Tela-Studio/0.4"}
        with requests.get(url, stream=True, timeout=30, headers=headers) as resp:
            if not resp.ok:
                TASKS.log(f"  ⚠ 源返回状态 {resp.status_code} ({label})")
                return False
            total_bytes = int(resp.headers.get("content-length") or 0)
            done_bytes = 0
            last_report_mb = -10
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
        if tmp.is_file() and tmp.stat().st_size >= min_bytes:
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


FFMPEG_FULL_WINDOWS_SOURCES: tuple[tuple[str, str], ...] = (
    (
        "gh-proxy 镜像 (BtbN Full GPL)",
        "https://gh-proxy.com/https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    ),
    (
        "GitHub 官方 (BtbN Full GPL)",
        "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    ),
    (
        "Gyan.dev 官方 (FFmpeg Release Essentials)",
        "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    ),
)


def _extract_ffmpeg_zip_to_bin(zip_path: Path, bin_dir: Path) -> bool:
    """Safely extract ffmpeg.exe, ffprobe.exe (and optional ffplay.exe) from an official zip archive."""
    wanted = ("ffmpeg.exe", "ffprobe.exe", "ffplay.exe")
    staged: dict[str, Path] = {}
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members: dict[str, zipfile.ZipInfo] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm_name = info.filename.replace("\\", "/")
                if norm_name.startswith("/") or ".." in Path(norm_name).parts:
                    continue
                base = Path(norm_name).name.lower()
                if base in wanted and (base not in members or "/bin/" in norm_name.lower()):
                    members[base] = info
            if "ffmpeg.exe" not in members or "ffprobe.exe" not in members:
                return False
            bin_dir.mkdir(parents=True, exist_ok=True)
            for base, info in members.items():
                tmp_exe = bin_dir / f"{base}.new"
                with zf.open(info, "r") as src, open(tmp_exe, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                staged[base] = tmp_exe

        ok_enc, enc_out = _probe_exe_output(str(staged["ffmpeg.exe"]), ["-hide_banner", "-encoders"])
        ok_probe, _ = _probe_exe_output(str(staged["ffprobe.exe"]), ["-version"])
        if not (ok_enc and ok_probe and "libx264" in enc_out):
            return False

        for base, tmp_exe in staged.items():
            os.replace(str(tmp_exe), str(bin_dir / base))
        return True
    finally:
        for tmp_exe in staged.values():
            if tmp_exe.exists():
                try:
                    tmp_exe.unlink()
                except OSError:
                    pass


def _worker_fix_ffmpeg(force_upgrade: bool = False) -> dict[str, Any]:
    caps = probe_ffmpeg_capabilities()
    if not force_upgrade and caps["ok"] and caps["has_libx264"] and caps["ffprobe_path"]:
        ff_dir = Path(caps["ffmpeg_path"]).resolve().parent
        path_added = add_dir_to_persistent_windows_path(ff_dir)
        TASKS.log(
            f"✓ FFmpeg 与 FFprobe 已就绪 ({caps['version'] or ff_dir})"
            + ("，并已确认写入系统用户 PATH。" if path_added else "。")
        )
        return {"ok": True, **probe_ffmpeg_capabilities()}

    if not force_upgrade and _try_borrow_ffmpeg_from_paths(_local_ai_search_roots()):
        add_dir_to_persistent_windows_path(BIN_DIR)
        caps_after = probe_ffmpeg_capabilities()
        TASKS.log(f"✓ 已从本机现有环境自动关联完整 FFmpeg，并写入用户 PATH：{BIN_DIR}")
        return {"ok": True, **caps_after}

    if os.name == "nt":
        archive_path = BIN_DIR / "ffmpeg_latest_win64.zip"
        try:
            for src_label, url in FFMPEG_FULL_WINDOWS_SOURCES:
                TASKS.log(f"⬇ 正在下载最新完整版 FFmpeg ({src_label})...")
                if _download_file_stream(url, archive_path, src_label, min_bytes=20 * 1024 * 1024):
                    TASKS.log("⚙ 正在解压校验 ffmpeg.exe / ffprobe.exe / libx264 编码器...")
                    if _extract_ffmpeg_zip_to_bin(archive_path, BIN_DIR):
                        add_dir_to_persistent_windows_path(BIN_DIR)
                        caps_new = probe_ffmpeg_capabilities()
                        TASKS.log(f"✓ 最新完整版 FFmpeg 安装完成 ({caps_new['version']})，并已自动写入 Windows 用户 PATH！")
                        return {"ok": True, **caps_new}
                    TASKS.log("  ⚠ 解压校验未通过，尝试下一镜像源...")
        finally:
            if archive_path.exists():
                try:
                    archive_path.unlink()
                except OSError:
                    pass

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
    caps_winget = probe_ffmpeg_capabilities()
    if rc == 0 or caps_winget["ok"]:
        if caps_winget.get("ffmpeg_path"):
            add_dir_to_persistent_windows_path(Path(caps_winget["ffmpeg_path"]).resolve().parent)
        caps_final = probe_ffmpeg_capabilities()
        if caps_final["ok"]:
            TASKS.log(f"✓ FFmpeg 安装就绪并已加入 PATH：{caps_final['ffmpeg_path']}")
            return {"ok": True, **caps_final}
    raise RuntimeError("自动配置完整版 FFmpeg 未成功，请检查网络连接后重试。")


@app.post("/api/fix-ffmpeg")
def api_fix_ffmpeg(force: bool = Query(default=False)) -> dict[str, Any]:
    title = "升级最新完整版 FFmpeg 并写入 PATH" if force else "自动配置完整版 FFmpeg 与 PATH"
    TASKS.start_task("env_fix", title, lambda: _worker_fix_ffmpeg(force_upgrade=force))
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
def _ensure_download_sdks(download_source: str = "auto") -> None:
    route = _normalize_model_download_source(download_source)
    required: list[tuple[str, str]] = []
    if route in ("auto", "modelscope"):
        required.append(("modelscope", "modelscope"))
    if route in ("auto", "hf_mirror", "huggingface"):
        required.append(("huggingface_hub", "huggingface_hub"))
    missing: list[str] = []
    for mod, pkg in required:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        TASKS.log(f"▶ 正在准备下载引擎 ({', '.join(missing)}) ...")
        rc = _pip_install_with_pypi_fallback(missing, desc="下载 SDK", only_binary=False, upgrade=True)
        if rc != 0:
            raise RuntimeError(f"安装下载组件 ({', '.join(missing)}) 失败：清华源与官方 PyPI 均未成功，请检查网络连接/系统代理后重试。")


def _is_valid_downloaded_model(file_path: Path, category: str, gpu_cc: int = 0) -> bool:
    min_bytes = 16 if category == "dials" else 5 * 1024 * 1024
    if not file_path.is_file() or file_path.stat().st_size < min_bytes:
        return False
    if category == "diffusion_models":
        return bool(inspect_safetensors_header(file_path, gpu_cc=gpu_cc).get("valid"))
    if category == "text_encoders":
        allow_amp = tela_version_at_least(get_tela_version(), (0, 5, 11))
        return bool(inspect_text_encoder_header(file_path, gpu_cc=gpu_cc, allow_ampere_nvfp4=allow_amp).get("valid"))
    if category == "latent_upscale_models":
        return bool(inspect_latent_upscaler_header(file_path).get("valid"))
    if category == "model_patches":
        return bool(inspect_controlnet_header(file_path).get("valid"))
    if category == "dials":
        return bool(inspect_dial_header(file_path).get("valid"))
    hdr, _ = _read_safetensors_header(file_path)
    return hdr is not None


def _worker_download_models(
    model_ids: list[str],
    models_dir: Path,
    gpu_cc: int = 0,
    download_source: str = "auto",
) -> dict[str, Any]:
    route = _normalize_model_download_source(download_source)
    route_label = MODEL_DOWNLOAD_SOURCE_LABELS[route]
    catalog_by_id = {m["id"]: m for m in MODEL_CATALOG}
    targets = [catalog_by_id[mid] for mid in dict.fromkeys(model_ids) if mid in catalog_by_id]
    with TASKS.lock:
        TASKS.download_items = [
            {"id": item["id"], "name": item["name"], "state": "pending", "source": "",
             "models_dir": str(models_dir)}
            for item in targets
        ]
    if not check_cuda_runtime_details()["ok"]:
        TASKS.log("▶ [前置自检 1/2] 检测到缺少 CUDA 12 运行库，正在自动补齐...")
        _worker_fix_cublas()
    if not (find_tool("ffmpeg") and find_tool("ffprobe")):
        TASKS.log("▶ [前置自检 2/2] 检测到缺少 FFmpeg，正在自动配齐...")
        _worker_fix_ffmpeg()
    if not model_ids:
        TASKS.log("✓ 所选模型已全部齐备！")
        return {"ok": True, "completed": []}
    if not targets:
        raise RuntimeError("未选择有效的模型项")
    TASKS.log(f"▶ 当前模型下载路由：{route_label}")
    _ensure_download_sdks(route)

    total = len(targets)
    completed: list[str] = []
    tmp_dl = models_dir / "_studio_dl_tmp"
    allow_ms = route in ("auto", "modelscope")
    if route == "auto":
        hf_endpoints: tuple[tuple[str, str], ...] = (
            ("HF-Mirror 镜像", "https://hf-mirror.com"),
            ("HuggingFace 官方源", "https://huggingface.co"),
        )
    elif route == "hf_mirror":
        hf_endpoints = (("HF-Mirror 镜像", "https://hf-mirror.com"),)
    elif route == "huggingface":
        hf_endpoints = (("HuggingFace 官方源", "https://huggingface.co"),)
    else:
        hf_endpoints = ()

    for idx, item in enumerate(targets, start=1):
        if TASKS.cancel_flag:
            break
        cat_dir = models_dir / item["category"]
        cat_dir.mkdir(parents=True, exist_ok=True)
        final_dst = cat_dir / item["filename"]

        if _is_valid_downloaded_model(final_dst, item["category"], gpu_cc=gpu_cc):
            TASKS.log(f"[{idx}/{total}] ✓ 校验完整，自动跳过：{item['name']} ({item['filename']})")
            TASKS.set_download_item(item["id"], state="installed")
            completed.append(item["filename"])
            continue
        elif final_dst.is_file():
            TASKS.log(f"[{idx}/{total}] ⚠ 检测到不完整残缺文件，将重新下载：{item['filename']}")

        TASKS.log(f"[{idx}/{total}] ⬇ 准备下载：{item['name']} (约 {item['size_gb']} GB)")
        TASKS.set_download_item(item["id"], state="downloading")
        downloaded_ok = False

        # Route ModelScope: used in 'auto' (Priority 1) or 'modelscope' (strict single-source, no fallback)
        # Uses multi-connection Range downloader (fast_hf_downloader.py --provider modelscope) with
        # automatic same-source fallback to single-thread ModelScope SDK.
        fast_dl_script = Path(__file__).resolve().with_name("fast_hf_downloader.py")
        if allow_ms:
            if item.get("ms_repo") and item.get("ms_path"):
                TASKS.log(f"  → 连接阿里云 ModelScope 源：{item['ms_repo']} ...")
                TASKS.set_download_item(item["id"], source="ModelScope")
                stage_dir = tmp_dl / "modelscope" / item["id"]
                stage_dir.mkdir(parents=True, exist_ok=True)
                rc = TASKS.run_cmd([
                    sys.executable,
                    "-u",
                    str(fast_dl_script),
                    "--provider",
                    "modelscope",
                    item["ms_repo"],
                    item["ms_path"],
                    str(stage_dir),
                ])
                cand_in_stage = stage_dir / item["ms_path"]
                if TASKS.cancel_flag:
                    raise RuntimeError("下载任务已取消")
                if rc == 0:
                    TASKS.set_download_item(item["id"], state="verifying")
                    if _is_valid_downloaded_model(cand_in_stage, item["category"], gpu_cc=gpu_cc):
                        if TASKS.cancel_flag:
                            raise RuntimeError("下载任务已取消")
                        os.replace(cand_in_stage, final_dst)
                        downloaded_ok = True
                if not downloaded_ok and route == "auto":
                    TASKS.set_download_item(item["id"], state="downloading")
                    TASKS.log("  ⚠ ModelScope 源未完成，切换至 HF-Mirror 国内镜像源兜底...")
            elif route == "modelscope":
                TASKS.set_download_item(item["id"], state="failed")
                raise RuntimeError(
                    f"当前下载路由（{route_label}）不支持该模型（未提供魔搭源）：{item['name']} ({item['filename']})。"
                    "请手动切换其他源或「自动智能 (auto)」路由后重试。"
                )

        # Route HF-Mirror / HuggingFace Official:
        # Uses multi-connection Range downloader (fast_hf_downloader.py) with automatic same-endpoint
        # fallback to single-thread hf_hub_download.
        # 'auto' falls back HF-Mirror -> HuggingFace; 'hf_mirror' and 'huggingface' are strict with no fallback.
        if not downloaded_ok and hf_endpoints:
            if item.get("hf_repo") and item.get("hf_path"):
                tmp_dl.mkdir(parents=True, exist_ok=True)
                for ep_label, ep_url in hf_endpoints:
                    if downloaded_ok or TASKS.cancel_flag:
                        break
                    TASKS.log(f"  → 连接 {ep_label} ({ep_url})：{item['hf_repo']} ...")
                    TASKS.set_download_item(item["id"], source=ep_label)
                    rc = TASKS.run_cmd(
                        [sys.executable, "-u", str(fast_dl_script), item["hf_repo"], item["hf_path"], str(tmp_dl)],
                        env={"HF_HUB_DISABLE_XET": "1", "HF_ENDPOINT": ep_url},
                    )
                    staged_file = tmp_dl / item["hf_path"]
                    if rc == 0 and not TASKS.cancel_flag:
                        TASKS.set_download_item(item["id"], state="verifying")
                        if _is_valid_downloaded_model(staged_file, item["category"], gpu_cc=gpu_cc):
                            if TASKS.cancel_flag:
                                raise RuntimeError("下载任务已取消")
                            os.replace(staged_file, final_dst)
                        else:
                            TASKS.set_download_item(item["id"], state="downloading")
                            continue
                        downloaded_ok = _is_valid_downloaded_model(final_dst, item["category"], gpu_cc=gpu_cc)
            elif route in ("hf_mirror", "huggingface"):
                TASKS.set_download_item(item["id"], state="failed")
                raise RuntimeError(
                    f"当前下载路由（{route_label}）不支持该模型（未提供 HuggingFace 源）：{item['name']} ({item['filename']})。"
                    "请手动切换其他源或「自动智能 (auto)」路由后重试。"
                )

        if not downloaded_ok:
            if TASKS.cancel_flag:
                raise RuntimeError("下载任务已取消")
            TASKS.set_download_item(item["id"], state="failed")
            if route == "auto":
                raise RuntimeError(
                    f"下载失败或文件校验未通过：{item['name']} ({item['filename']})。"
                    "如遇 SSL/代理连接错误，请检查系统代理或取消勾选 SSL 拦截后再点击重试（支持断点续传）。"
                )
            raise RuntimeError(
                f"当前下载路由（{route_label}）下载失败或文件校验未通过：{item['name']} ({item['filename']})。"
                "单源模式不自动回退，请手动切换其他源或「自动智能 (auto)」路由后重试（支持断点续传）。"
            )

        TASKS.set_download_item(item["id"], state="installed")
        TASKS.log(f"  ✓ 下载并校验就位：{final_dst}")
        completed.append(item["filename"])

    return {"ok": True, "completed": completed, "download_source": route}


@app.post("/api/download-models")
def api_download_models(req: DownloadReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先完成模型存放目录设置")
    if req.download_source is not None:
        raw_src = str(req.download_source or "").strip().lower()
        if raw_src not in MODEL_DOWNLOAD_SOURCES:
            raise HTTPException(status_code=400, detail="不支持的模型下载源路由")
        dl_source = raw_src
        if cfg.get("model_download_source") != dl_source:
            cfg["model_download_source"] = dl_source
            save_config(cfg)
    else:
        dl_source = _normalize_model_download_source(cfg.get("model_download_source"))
    mdir = Path(cfg["models_dir"])
    doc = run_tela_doctor(str(mdir))
    TASKS.start_task(
        "download",
        f"环境自检 + 模型下载 · {MODEL_DOWNLOAD_SOURCE_LABELS[dl_source]} ({len(req.model_ids)} 项模型)",
        _worker_download_models,
        req.model_ids,
        mdir,
        doc.get("gpu_cc", 0),
        dl_source,
    )
    return {"ok": True, "download_source": dl_source}


@app.post("/api/download-bundle")
def api_download_bundle(req: DownloadBundleReq) -> dict[str, Any]:
    cfg = load_config()
    raw = req.path.strip().strip('"') or cfg.get("models_dir", "")
    if not raw:
        raise HTTPException(status_code=400, detail="请先选择模型存放目录")
    if req.download_source is not None:
        raw_src = str(req.download_source or "").strip().lower()
        if raw_src not in MODEL_DOWNLOAD_SOURCES:
            raise HTTPException(status_code=400, detail="不支持的模型下载源路由")
        dl_source = raw_src
    else:
        dl_source = _normalize_model_download_source(cfg.get("model_download_source"))
    models_dir = Path(raw)
    try:
        for sub in ("diffusion_models", "text_encoders", "vae", "loras"):
            (models_dir / sub).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法创建目录 {models_dir}：{exc}") from exc

    set_persistent_env_models(str(models_dir))
    cfg["onboarding_done"] = True
    cfg["models_dir"] = str(models_dir)
    cfg["model_download_source"] = dl_source
    save_config(cfg)

    doc = run_tela_doctor(str(models_dir))
    gpu_cc = doc.get("gpu_cc", 0)
    prec = req.precision
    if prec == "auto":
        prec = doc.get("recommended_precision", "int4")

    target_ids = build_bundle_model_ids(prec, req.playstyles, gpu_cc=gpu_cc)
    scan = scan_models_directory(
        models_dir,
        gpu_cc=gpu_cc,
        extra_roots=_fallback_model_roots(cfg, doc),
        tela_version=str(doc.get("tela_version") or ""),
    )
    installed_map = {c["id"]: c["installed"] for c in scan["catalog"]}
    missing_ids = [mid for mid in target_ids if not installed_map.get(mid, False)]

    TASKS.start_task(
        "download",
        f"一键配齐 ({prec.upper()} · {MODEL_DOWNLOAD_SOURCE_LABELS[dl_source]} · {len(missing_ids)} 项待下载)",
        _worker_download_models,
        missing_ids,
        models_dir,
        gpu_cc,
        dl_source,
    )
    return {
        "ok": True,
        "models_dir": str(models_dir),
        "precision": prec,
        "queued_models": len(missing_ids),
        "model_ids": missing_ids,
        "download_source": dl_source,
    }


# ==============================================================================
# Local INT4 / NVFP4 Quantizer
# ==============================================================================
def _auto_quant_dst_name(src_ckpt: str, fmt: str) -> str:
    stem = Path(src_ckpt).stem
    stem = re.sub(r"[_-]?(int8|bf16|convrot|pruned)$", "", stem, flags=re.I)
    return f"{stem}-local-{fmt}.safetensors"


def _worker_quantize(
    models_dir: Path,
    src_ckpt: str,
    fmt: str,
    dst_name: str,
    gpu_device: int = 0,
    gpu_count: int = 1,
    category: str = "diffusion_models",
    extra_roots: list[Path] | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cat_sub = "text_encoders" if category == "text_encoders" else "diffusion_models"
    base_dir = (models_dir / cat_sub).resolve()
    raw_src = (src_ckpt or "").strip()
    if not raw_src or Path(raw_src).is_absolute():
        raise RuntimeError(f"非法的源模型路径：{src_ckpt}")
    src_path = (base_dir / raw_src).resolve()
    if not src_path.is_relative_to(base_dir) or not src_path.is_file():
        src_path_fallback: Path | None = None
        if extra_roots:
            scan_q = scan_models_directory(models_dir, extra_roots=extra_roots)
            pool = scan_q.get("available_text_encoders", []) if cat_sub == "text_encoders" else scan_q.get("available_dit", [])
            req_norm = raw_src.replace("\\", "/").lower()
            for entry in pool:
                fn = str(entry.get("filename") or "").replace("\\", "/").lower()
                if fn == req_norm or Path(fn).name.lower() == Path(req_norm).name:
                    cand = Path(str(entry.get("abs_path") or ""))
                    if cand.is_file():
                        src_path_fallback = cand
                        break
        if src_path_fallback is None:
            raise RuntimeError(f"找不到源模型：{src_path}")
        src_path = src_path_fallback
    qfmt = "nvfp4" if fmt.lower().strip() == "nvfp4" else "int4"
    final_name = Path((dst_name or "").strip() or _auto_quant_dst_name(src_ckpt, qfmt)).name
    if not final_name or final_name in (".", ".."):
        raise RuntimeError("非法的目标模型文件名")
    if not final_name.endswith(".safetensors"):
        final_name += ".safetensors"
    dst_dir = (models_dir / cat_sub).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst_path = (dst_dir / final_name).resolve()
    if not dst_path.is_relative_to(dst_dir):
        raise RuntimeError(f"非法的目标模型路径：{final_name}")
    dev_flags = ["--device", str(max(0, int(gpu_device)))] if (gpu_device > 0 or gpu_count > 1) else []
    cmd = [
        str(TELA_EXE),
        "quantize",
        *dev_flags,
        "--models",
        str(models_dir),
        "--in",
        str(src_path),
        "--format",
        qfmt,
        "-o",
        str(dst_path),
    ]
    TASKS.log(f"执行本机 {qfmt.upper()} 权重压制 ({cat_sub})：{src_ckpt} -> {final_name}")
    rc = TASKS.run_cmd(cmd, env=_tela_runtime_env(cfg if isinstance(cfg, dict) else load_config()))
    if rc != 0 or not dst_path.is_file():
        raise RuntimeError(f"本机压制 {qfmt.upper()} 未成功：{TASKS.last_tela_error() or '请查看实时日志'}")
    return {"ok": True, "output_model": final_name, "format": qfmt, "category": cat_sub}


@app.post("/api/quantize")
@app.post("/api/quantize-int4")
def api_quantize(req: QuantizeReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="尚未配置模型目录")
    qfmt = "nvfp4" if (req.format or "").lower().strip() == "nvfp4" else "int4"
    cat = "text_encoders" if (req.category or "").strip().lower() == "text_encoders" else "diffusion_models"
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
        int(doc.get("gpu_device") or 0),
        int(doc.get("gpu_count") or 1),
        cat,
        _fallback_model_roots(cfg, doc),
        cfg,
    )
    return {"ok": True, "dst_filename": dst_name, "category": cat}


def _worker_build_refmod(req: RefModBuildReq, cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    models_dir = Path(cfg["models_dir"])
    refmod_dir = (models_dir / "refmods").resolve()
    refmod_dir.mkdir(parents=True, exist_ok=True)
    raw_clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (req.name or "").strip()).strip(". ")
    stem = raw_clean[:-12].strip(". ") if raw_clean.lower().endswith(".safetensors") else raw_clean
    if not stem or stem in (".", "..") or ".." in stem:
        raise RuntimeError("请填写有效的 RefMod 模块名称（不能包含路径分隔符或特殊非法字符）。")
    out_file = (refmod_dir / f"{stem}.safetensors").resolve()
    if not out_file.is_relative_to(refmod_dir):
        raise RuntimeError("无效的 RefMod 输出路径。")

    items = [x.strip() for x in (req.ref_items or []) if x.strip()]
    if not items:
        raise RuntimeError("请至少选择 1 个参考图像、视频或音频来编译 RefMod。")
    for it in items:
        if not Path(it).is_file():
            raise RuntimeError(f"找不到参考素材：{it}")

    gpu_cc = int(doc.get("gpu_cc") or 0)
    tela_ver = str(doc.get("tela_version") or "")
    extra_roots_rm = _fallback_model_roots(cfg, doc)
    scan_rm = scan_models_directory(
        models_dir,
        gpu_cc=gpu_cc,
        extra_roots=extra_roots_rm,
        tela_version=tela_ver,
    )
    text_quant_rm = _normalize_text_quant(str(cfg.get("text_quant") or "auto"))
    text_int4_rm = bool(cfg.get("text_int4", False) or text_quant_rm == "int4")
    eff_tq_rm = "int4" if (text_quant_rm == "auto" and text_int4_rm) else text_quant_rm
    cli_te = _resolve_auto_text_encoder_cli(scan_rm, str(models_dir), text_quant_rm, text_int4_rm)
    cli_vvae = _resolve_effective_video_vae_cli(scan_rm, str(models_dir))
    cli_avae = _resolve_nested_catalog_vae(scan_rm, "audio_vae_fp32", str(models_dir))
    caps_rm = doc.get("tela_caps") if isinstance(doc.get("tela_caps"), dict) else compute_tela_capabilities(tela_ver, probe_cli=True)
    ram_flags_rm = compute_ram_budget_flags(
        cfg,
        ram_budget_supported=bool(caps_rm.get("ram_budget", False)),
        spill_dir_supported=bool(caps_rm.get("spill_dir", False)),
    )
    # P0-3: omit `--models` when ComfyUI fallback roots exist so tela keeps discovering
    # them (TELA_MODELS from _tela_runtime_env still pins the primary root).
    models_args_rm: list[str] = (
        [] if extra_roots_rm else ["--models", str(models_dir)]
    )
    # Honor the configured VRAM budget mode (custom / low / high) like the render compilers.
    vram_gb_rm = float(doc.get("vram_total_gb") or 0.0)
    vram_free_rm = float(doc.get("vram_free_gb") or 0.0)
    policy_rm = str(cfg.get("vram_policy") or "auto")
    vram_budget_rm, _, _, _ = _compute_streaming_budget(
        vram_gb_rm,
        compute_safe_vram_gb(vram_total_gb=vram_gb_rm, vram_free_gb=vram_free_rm),
        policy_rm,
        est_active_gb=12.0,
        vram_free_gb=vram_free_rm,
        vram_budget_mode=str(cfg.get("vram_budget_mode") or "recommended"),
        vram_budget_custom_gb=float(cfg.get("vram_budget_custom_gb") or 0.0),
        tela_version=tela_ver,
    )

    cmd = [
        str(TELA_EXE),
        "refmod",
        *_device_cli_flags(doc, cfg),
        *models_args_rm,
    ]
    if cli_te:
        cmd += ["--text-encoder", cli_te]
    if eff_tq_rm != "auto":
        cmd += ["--quant", f"text={eff_tq_rm}"]
    if cli_vvae:
        cmd += ["--video-vae", cli_vvae]
    if cli_avae:
        cmd += ["--audio-vae", cli_avae]
    # `tela refmod` parses budgets via model::parse (refmod_build.cpp) — forward the
    # same VRAM/RAM safety knobs the render compilers inject.
    cmd += compute_vram_budget_flags(
        vram_gb_rm,
        policy_rm,
        explicit_budget=vram_budget_rm,
        skip_auto_cap=not bool(vram_budget_rm),
    )
    cmd += ram_flags_rm
    rm_sz_mode = (getattr(req, "ref_size_mode", "1mp") or "1mp").strip().lower()
    if rm_sz_mode in ("match", "max") and not caps_rm.get("ref_match_max"):
        rm_sz_mode = "1mp"
    elif rm_sz_mode not in ("1mp", "match", "max"):
        rm_sz_mode = "1mp"
    for it in items:
        if _is_video_path(it) or _is_audio_path(it):
            cmd += ["--ref", it]
        else:
            cmd += ["--ref", f"{it}:{rm_sz_mode}"]
    if req.mask_path and req.mask_path.strip():
        cmd += ["--mask", req.mask_path.strip()]
    concept = (req.concept or "").strip().lower()
    if concept in ("character", "object", "scene", "motion", "audio"):
        cmd += ["--concept", concept]
    if req.description and req.description.strip():
        cmd += ["--description", req.description.strip()]
    retention = (req.retention or "").strip()
    if retention:
        cmd += ["--retention", retention]
    dtype = (req.dtype or "bf16").strip().lower()
    if dtype in ("f32", "f16", "bf16"):
        cmd += ["--dtype", dtype]
    cmd += ["--name", stem, "-o", stem]

    TASKS.log(f"正在预编码 RefMod 潜空间模块：{stem} (素材={len(items)}) ...")
    rc = TASKS.run_cmd(cmd, env=_tela_runtime_env(cfg))
    if rc != 0 or not out_file.is_file():
        raise RuntimeError(f"编译 RefMod 失败：{TASKS.last_tela_error() or '请查看实时日志'}")
    return {"ok": True, "kind": "refmod", "refmod_name": stem, "filename": out_file.name}


@app.post("/api/refmod")
def api_build_refmod(req: RefModBuildReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="尚未配置模型目录")
    doc = run_tela_doctor(cfg["models_dir"])
    if not tela_version_at_least(str(doc.get("tela_version") or ""), (0, 5, 0)):
        raise HTTPException(status_code=400, detail="构建 RefMod 潜空间模块需 tela v0.5.0+。")
    if not [x for x in (req.ref_items or []) if x.strip()]:
        raise HTTPException(status_code=400, detail="请至少选择 1 个参考素材。")
    TASKS.start_task(
        "refmod",
        f"编译 RefMod 模块 ({req.name.strip()})",
        _worker_build_refmod,
        req,
        cfg,
        doc,
    )
    return {"ok": True}


def _delete_refmod_file(refmod_name: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Safely deletes a compiled RefMod `.safetensors` file owned by `models_dir/refmods`."""
    models_dir_str = str(cfg.get("models_dir") or "").strip()
    if not models_dir_str:
        raise HTTPException(status_code=400, detail="尚未配置模型目录")
    raw = (refmod_name or "").strip().split(":", 1)[0].strip()
    if (
        not raw
        or raw.lower() in ("none", "off")
        or ".." in raw
        or "/" in raw
        or "\\" in raw
        or Path(raw).is_absolute()
    ):
        raise HTTPException(status_code=400, detail="无效的 RefMod 模块名称")
    stem = raw[:-12] if raw.lower().endswith(".safetensors") else raw
    if not stem:
        raise HTTPException(status_code=400, detail="无效的 RefMod 模块名称")

    refmod_root = (Path(models_dir_str) / "refmods").resolve()
    direct_target = (refmod_root / f"{stem}.safetensors").resolve()
    target: Path | None = None
    if direct_target.is_relative_to(refmod_root) and direct_target.is_file():
        target = direct_target
    elif refmod_root.is_dir():
        for cand in refmod_root.rglob("*.safetensors"):
            if cand.stem.lower() == stem.lower():
                cand_res = cand.resolve()
                if cand_res.is_relative_to(refmod_root) and cand_res.is_file():
                    target = cand_res
                    break

    if target is None:
        # Check whether it exists only in a read-only external ComfyUI root
        doc = get_cached_doctor(models_dir_str, max_age=30.0)
        scan_rm = scan_models_directory(
            Path(models_dir_str),
            gpu_cc=doc.get("gpu_cc", 0),
            extra_roots=_fallback_model_roots(cfg, doc),
            tela_version=str(doc.get("tela_version") or ""),
        )
        fb_hit = next(
            (r for r in (scan_rm.get("available_refmods") or []) if str(r.get("name") or "").lower() == stem.lower()),
            None,
        )
        if fb_hit and fb_hit.get("from_fallback"):
            raise HTTPException(
                status_code=400,
                detail=f"该 RefMod 位于外部只读模型目录（ComfyUI / 附加模型目录）中，为保护您的外部模型库，请手工删除：{fb_hit.get('abs_path', '')}",
            )
        raise HTTPException(status_code=404, detail=f"找不到 RefMod 模块：{stem}")

    try:
        target.unlink()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"删除 RefMod 失败：{exc}") from exc
    return {"ok": True, "name": target.stem, "deleted": target.name, "path": str(target)}


@app.delete("/api/refmods/{refmod_name}")
def api_delete_refmod(refmod_name: str) -> dict[str, Any]:
    return _delete_refmod_file(refmod_name, load_config())


@app.post("/api/refmods/delete")
def api_delete_refmod_post(req: DeleteRefModReq) -> dict[str, Any]:
    return _delete_refmod_file(req.name, load_config())


# ==============================================================================
# File Upload, Output Sidecar Metadata, Gallery & LLM Assistants
# ==============================================================================
_UPLOAD_INDEX_LOCK = threading.Lock()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1048576)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _load_upload_hash_index(uploads_dir: Path) -> dict[str, str]:
    idx_file = uploads_dir / ".sha256_index.json"
    if not idx_file.is_file():
        return {}
    try:
        raw = json.loads(_read_text_utf8_or_gbk(idx_file))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if k and v}
    except Exception:
        pass
    return {}


def _save_upload_hash_index(uploads_dir: Path, idx: dict[str, str]) -> None:
    uploads_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(uploads_dir / ".sha256_index.json", idx)


def _find_or_register_upload_by_hash(
    uploads_dir: Path,
    digest: str,
    ext: str,
    byte_size: int,
) -> Path | None:
    """Reuses an existing file in `uploads_dir` matching the exact SHA-256 and extension."""
    idx_changed = False
    idx = _load_upload_hash_index(uploads_dir)
    mapped_name = idx.get(digest, "")
    if mapped_name:
        cand = uploads_dir / Path(mapped_name).name
        if cand.is_file() and cand.suffix.lower() == ext and cand.stat().st_size == byte_size:
            if _file_sha256(cand) == digest:
                return cand
        idx.pop(digest, None)
        idx_changed = True

    # Lazy check for legacy pre-index uploads sharing exact size & extension
    if uploads_dir.is_dir():
        cands = sorted(
            (p for p in uploads_dir.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() == ext),
            key=lambda p: (p.stat().st_mtime, len(p.name), p.name),
        )
        for cand in cands:
            try:
                if cand.stat().st_size != byte_size:
                    continue
                cand_hash = _file_sha256(cand)
            except OSError:
                continue
            if cand_hash and cand_hash not in idx:
                idx[cand_hash] = cand.name
                idx_changed = True
            if cand_hash == digest:
                _save_upload_hash_index(uploads_dir, idx)
                return cand
    if idx_changed:
        _save_upload_hash_index(uploads_dir, idx)
    return None


@app.post("/api/upload")
async def api_upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    raw_ext = Path(file.filename or "upload.bin").suffix.lower()
    ext = re.sub(r"[^a-z0-9.]", "", raw_ext)
    if not ext or not ext.startswith("."):
        ext = ".bin"
    if ext == ".aac":
        raise HTTPException(status_code=400, detail="Tela 暂不支持裸 .aac 音频文件，请转换为 .wav / .mp3 / .m4a / .flac / .ogg 后上传。")

    content = await file.read()
    digest = hashlib.sha256(content).hexdigest()
    uploads_dir = OUTPUT_DIR / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    deduplicated = False
    with _UPLOAD_INDEX_LOCK:
        existing = _find_or_register_upload_by_hash(uploads_dir, digest, ext, len(content))
        if existing is not None:
            dst = existing
            out_name = existing.name
            deduplicated = True
        else:
            safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "_", Path(file.filename or "media").stem).strip("_")[:40] or "media"
            ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
            nonce = uuid.uuid4().hex[:6]
            out_name = f"{ts}_{nonce}_{safe_stem}{ext}"
            dst = uploads_dir / out_name
            dst.write_bytes(content)
            idx = _load_upload_hash_index(uploads_dir)
            idx[digest] = out_name
            _save_upload_hash_index(uploads_dir, idx)

    if ext in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        media_type = "video"
        meta = probe_media_file(dst)
    elif ext in (".wav", ".mp3", ".m4a", ".flac", ".ogg"):
        media_type = "audio"
        meta = probe_media_file(dst)
    else:
        media_type = "image"
        meta = probe_media_file(dst)
    return {
        "ok": True,
        "path": str(dst),
        "url": f"/outputs/uploads/{out_name}",
        "filename": out_name,
        "orig_name": file.filename or out_name,
        "media_type": media_type,
        "meta": meta,
        "deduplicated": deduplicated,
        "sha256": digest,
    }


def _collect_active_queue_paths() -> set[str]:
    """Collects normalized filesystem paths referenced by active or pending queue jobs."""
    refs: set[str] = set()

    def _walk(val: Any) -> None:
        if isinstance(val, str):
            s = val.strip()
            if s and ("\\" in s or "/" in s):
                try:
                    refs.add(os.path.normcase(str(Path(s).resolve())))
                except OSError:
                    pass
        elif isinstance(val, dict):
            for v in val.values():
                _walk(v)
        elif isinstance(val, (list, tuple)):
            for v in val:
                _walk(v)

    with QUEUE_CTRL._lock:
        entries = ([QUEUE_CTRL.active] if QUEUE_CTRL.active else []) + list(QUEUE_CTRL.pending)
        for ent in entries:
            if isinstance(ent, dict):
                _walk(ent.get("params"))
                _walk(ent.get("_args"))
    return refs


def _scan_bucket_duplicates(
    files: list[Path],
    bucket: str,
    *,
    active_paths: set[str],
) -> tuple[list[dict[str, Any]], int, int]:
    """Finds exact-SHA-256 duplicates in a file list after fast file-size grouping."""
    by_size: dict[int, list[Path]] = {}
    for fp in files:
        try:
            st = fp.stat()
            if st.st_size <= 0:
                continue
            by_size.setdefault(int(st.st_size), []).append(fp)
        except OSError:
            continue

    groups: list[dict[str, Any]] = []
    dup_count = 0
    reclaim_bytes = 0
    for sz, size_group in by_size.items():
        if len(size_group) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for fp in size_group:
            try:
                h = _file_sha256(fp)
                by_hash.setdefault(h, []).append(fp)
            except OSError:
                continue
        for h, hfiles in by_hash.items():
            if len(hfiles) < 2:
                continue

            def _keep_sort_key(p: Path) -> tuple[int, int, float, int, str]:
                p_norm = os.path.normcase(str(p.resolve()))
                is_active = 0 if p_norm in active_paths else 1
                has_meta = 0 if (bucket == "outputs" and p.with_suffix(".meta.json").is_file()) else 1
                try:
                    mtime = float(p.stat().st_mtime)
                except OSError:
                    mtime = 0.0
                return (is_active, has_meta, mtime, len(p.name), p.name.lower())

            ordered = sorted(hfiles, key=_keep_sort_key)
            keeper = ordered[0]
            dups = ordered[1:]
            dup_count += len(dups)
            reclaim_bytes += sz * len(dups)
            groups.append({
                "bucket": bucket,
                "sha256": h,
                "size_bytes": sz,
                "keep": str(keeper),
                "duplicates": [str(d) for d in dups],
            })
    return groups, dup_count, reclaim_bytes


def _scan_duplicate_storage(scope: str = "all") -> dict[str, Any]:
    sc = (scope or "all").strip().lower()
    if sc not in ("uploads", "outputs", "all"):
        raise HTTPException(status_code=400, detail="无效的去重范围 (scope 须为 uploads / outputs / all)")
    active_paths = _collect_active_queue_paths()

    groups: list[dict[str, Any]] = []
    up_dups = 0
    up_bytes = 0
    out_dups = 0
    out_bytes = 0

    if sc in ("uploads", "all"):
        uploads_dir = OUTPUT_DIR / "uploads"
        up_files = (
            [p for p in uploads_dir.iterdir() if p.is_file() and not p.name.startswith(".")]
            if uploads_dir.is_dir()
            else []
        )
        ug, up_dups, up_bytes = _scan_bucket_duplicates(up_files, "uploads", active_paths=active_paths)
        groups.extend(ug)

    if sc in ("outputs", "all"):
        out_files: list[Path] = []
        for sub in ("images", "videos", "swaps", "upscales"):
            sub_dir = OUTPUT_DIR / sub
            if not sub_dir.is_dir():
                continue
            for p in sub_dir.rglob("*"):
                if not p.is_file():
                    continue
                low_name = p.name.lower()
                if p.name.startswith(".") or low_name.endswith(".meta.json") or low_name.endswith("_orig_ref.mp4"):
                    continue
                out_files.append(p)
        og, out_dups, out_bytes = _scan_bucket_duplicates(out_files, "outputs", active_paths=active_paths)
        groups.extend(og)

    return {
        "ok": True,
        "scope": sc,
        "uploads_duplicates": up_dups,
        "uploads_reclaim_bytes": up_bytes,
        "outputs_duplicates": out_dups,
        "outputs_reclaim_bytes": out_bytes,
        "total_duplicates": up_dups + out_dups,
        "total_reclaim_bytes": up_bytes + out_bytes,
        "groups": groups,
    }


@app.get("/api/storage/duplicates")
def api_storage_duplicates(scope: str = "all") -> dict[str, Any]:
    return _scan_duplicate_storage(scope)


@app.post("/api/storage/deduplicate")
def api_storage_deduplicate(req: StorageDedupReq) -> dict[str, Any]:
    sc = (req.scope or "uploads").strip().lower()
    scan = _scan_duplicate_storage(sc)
    if req.dry_run:
        return {
            "ok": True,
            "scope": sc,
            "dry_run": True,
            "deleted_count": 0,
            "freed_bytes": 0,
            "skipped_active": 0,
            "deleted_files": [],
            "scan": scan,
        }

    active_paths = _collect_active_queue_paths()
    deleted_files: list[str] = []
    deleted_uploads: set[str] = set()
    freed_bytes = 0
    skipped_active = 0

    for grp in scan["groups"]:
        keep_p = Path(grp["keep"])
        exp_hash = grp["sha256"]
        if not keep_p.is_file():
            continue
        try:
            if _file_sha256(keep_p) != exp_hash:
                continue
        except OSError:
            continue
        for dup_raw in grp["duplicates"]:
            dup_p = Path(dup_raw)
            if not dup_p.is_file():
                continue
            if os.path.normcase(str(dup_p.resolve())) in active_paths:
                skipped_active += 1
                continue
            try:
                if _file_sha256(dup_p) != exp_hash:
                    continue
                sz = int(dup_p.stat().st_size)
                dup_p.unlink()
                deleted_files.append(str(dup_p))
                freed_bytes += sz
                if grp["bucket"] == "uploads":
                    deleted_uploads.add(dup_p.name)
                elif grp["bucket"] == "outputs":
                    meta_p = dup_p.with_suffix(".meta.json")
                    if meta_p.is_file():
                        meta_p.unlink(missing_ok=True)
                    orig_ref = dup_p.with_name(f"{dup_p.stem}_orig_ref.mp4")
                    if orig_ref.is_file():
                        orig_ref.unlink(missing_ok=True)
            except OSError:
                continue

    if deleted_uploads:
        uploads_dir = OUTPUT_DIR / "uploads"
        with _UPLOAD_INDEX_LOCK:
            idx = _load_upload_hash_index(uploads_dir)
            cleaned_idx = {h: fn for h, fn in idx.items() if fn not in deleted_uploads and (uploads_dir / fn).is_file()}
            if cleaned_idx != idx:
                _save_upload_hash_index(uploads_dir, cleaned_idx)

    return {
        "ok": True,
        "scope": sc,
        "dry_run": False,
        "deleted_count": len(deleted_files),
        "freed_bytes": freed_bytes,
        "skipped_active": skipped_active,
        "deleted_files": deleted_files,
    }


def _resolve_actual_output_size(
    out_path: Path,
    fallback_size: str,
    upscaler_spec: str,
    scale: float = 2.0,
    upscaler_family: str = "",
    latent_upscaler_spec: str = "",
    latent_scale: float = 2.0,
) -> str:
    """Resolves actual final output `WxH` dimensions when chained `--upscaler` or `--latent-upscaler` ran."""
    if not upscaler_spec and not latent_upscaler_spec:
        return fallback_size
    try:
        info = probe_media_file(out_path)
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        if w > 0 and h > 0:
            return f"{w}x{h}"
    except Exception:
        pass
    return _compute_pipeline_stage_sizes(
        fallback_size,
        latent_upscaler_spec=latent_upscaler_spec,
        latent_scale=latent_scale,
        upscaler_spec=upscaler_spec,
        upscaler_scale=scale,
        upscaler_family=upscaler_family,
    )["final_size"]


def _write_output_meta(out_path: Path, payload: dict[str, Any]) -> None:
    try:
        meta_path = out_path.with_suffix(".meta.json")
        meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


@app.get("/api/gallery")
def api_gallery(kind: str = "", page: int = 0, page_size: int = 0, limit: int = 0) -> dict[str, Any]:
    want = (kind or "").strip().lower()
    per_kind_limit = max(1, min(500, int(limit))) if limit and int(limit) > 0 else 500
    items: list[dict[str, Any]] = []
    for folder, item_kind in (("swaps", "swap"), ("videos", "video"), ("images", "image"), ("upscales", "upscale")):
        if want in ("swap", "video", "image", "upscale") and item_kind != want:
            continue
        d = OUTPUT_DIR / folder
        if not d.is_dir():
            continue
        folder_items: list[dict[str, Any]] = []
        base_resolved = d.resolve()
        for p in d.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".webp", ".mp4"):
                continue
            if p.name.endswith("_orig_ref.mp4") or _SEG_TMP_RE.search(p.name):
                continue
            try:
                rel_posix = p.resolve().relative_to(base_resolved).as_posix()
            except (ValueError, OSError):
                continue
            sub = "" if p.parent == d else p.parent.relative_to(d).as_posix() + "/"
            orig_pair = p.parent / f"{p.stem}_orig_ref.mp4"
            meta_file = p.with_suffix(".meta.json")
            meta_obj: dict[str, Any] = {}
            if meta_file.is_file():
                try:
                    meta_obj = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    meta_obj = {}
            gw, gh = 0, 0
            params_meta = meta_obj.get("params") if isinstance(meta_obj.get("params"), dict) else {}
            raw_sz = str(params_meta.get("size") or meta_obj.get("size") or "")
            if "x" in raw_sz.lower():
                try:
                    p_w, p_h = raw_sz.lower().split("x", 1)
                    gw, gh = int(p_w.strip()), int(p_h.strip())
                except (TypeError, ValueError):
                    gw, gh = 0, 0
            if (gw <= 0 or gh <= 0) and p.suffix.lower() in _IMAGE_EXTS:
                iw, ih, irot = _probe_image_dimensions(p)
                if iw > 0 and ih > 0:
                    gw, gh = (ih, iw) if irot in (90, 270) else (iw, ih)
            if gw <= 0 or gh <= 0:
                m_sz = _MEDIA_SIZE_TAG_RE.search(p.stem)
                if m_sz:
                    gw, gh = int(m_sz.group(1)), int(m_sz.group(2))
            if gw > 0 and gh > 0:
                g_aspect, _, g_orient = _classify_aspect_for_dimensions(gw, gh)
            else:
                g_aspect = str(params_meta.get("aspect") or ("9:16" if item_kind == "image" else "16:9"))
                g_orient = "portrait" if g_aspect in ("9:16", "3:4") else ("square" if g_aspect == "1:1" else "landscape")
            folder_items.append({
                "kind": item_kind,
                "name": p.name,
                "rel": rel_posix,
                "path": str(p),
                "url": f"/outputs/{folder}/{rel_posix}",
                "orig_url": f"/outputs/{folder}/{sub}{orig_pair.name}" if orig_pair.is_file() else "",
                "mtime": p.stat().st_mtime,
                "time_str": datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M"),
                "size_mb": round(p.stat().st_size / (1024**2), 2),
                "width": gw,
                "height": gh,
                "aspect": g_aspect,
                "orientation": g_orient,
                "meta": meta_obj,
            })
        folder_items.sort(key=lambda x: x["mtime"], reverse=True)
        items.extend(folder_items[:per_kind_limit])
    items.sort(key=lambda x: x["mtime"], reverse=True)
    items = items[:500]
    total = len(items)
    if page >= 1 and page_size >= 1:
        ps = max(1, min(100, int(page_size)))
        total_pages = max(1, math.ceil(total / ps))
        cur_page = min(int(page), total_pages)
        start = (cur_page - 1) * ps
        return {
            "items": items[start : start + ps],
            "page": cur_page,
            "page_size": ps,
            "total": total,
            "total_pages": total_pages,
            "has_more": cur_page < total_pages,
        }
    return {"items": items, "total": total}


@app.post("/api/gallery/delete")
def api_gallery_delete(req: DeleteGalleryReq) -> dict[str, Any]:
    folder_map = {"swap": "swaps", "video": "videos", "image": "images", "upscale": "upscales"}
    folder = folder_map.get(req.kind)
    if not folder:
        raise HTTPException(status_code=400, detail="无效的作品类型")
    rel_target = (req.rel or req.name or "").strip()
    if not rel_target or ".." in rel_target or rel_target.startswith(("/", "\\")) or Path(rel_target).is_absolute():
        raise HTTPException(status_code=400, detail="无效的文件名")
    base_dir = (OUTPUT_DIR / folder).resolve()
    target = (base_dir / rel_target).resolve()
    if not target.is_relative_to(base_dir) or target == base_dir or not target.is_file():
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
        orig_pair = (target.parent / f"{target.stem}_orig_ref.mp4").resolve()
        if orig_pair.is_relative_to(base_dir) and orig_pair.is_file():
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


def _post_chat_completion(url: str, *, headers: dict[str, str], payload: dict[str, Any], timeout: int | float) -> requests.Response:
    """Adapt once per rejected option (max_completion_tokens / temperature); other errors return unchanged."""
    body = dict(payload)
    if (
        urlparse(url).hostname == "api.openai.com"
        and "max_tokens" in body
        and re.match(r"^(?:gpt-[5-9]|o[1-9])(?:[.-]|$)", str(body.get("model", "")))
    ):
        body["max_completion_tokens"] = body.pop("max_tokens")
    while True:
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        if response.status_code != 400:
            return response
        try:
            data = response.json()
        except ValueError:
            return response
        error = data.get("error") if isinstance(data, dict) else None
        if not isinstance(error, dict):
            return response
        param = error.get("param")
        message_text = str(error.get("message", "")).lower()
        if param == "max_tokens" and param in body and "max_completion_tokens" in message_text:
            body["max_completion_tokens"] = body.pop(param)
        elif param == "temperature" and param in body and (
            error.get("code") in ("unsupported_parameter", "unsupported_value")
            or "not supported" in message_text
            or "does not support" in message_text
        ):
            body.pop(param)
        else:
            return response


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
    """Allows uploaded media as well as outputs/images|videos|swaps|upscales for seamless cross-panel handoff."""
    p = Path(raw_path.strip()).resolve()
    allowed_roots = [
        (OUTPUT_DIR / "uploads").resolve(),
        (OUTPUT_DIR / "images").resolve(),
        (OUTPUT_DIR / "videos").resolve(),
        (OUTPUT_DIR / "swaps").resolve(),
        (OUTPUT_DIR / "upscales").resolve(),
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


_FRAME_LABEL_FONTS = (
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
)


def _frame_label_font() -> str:
    for p in _FRAME_LABEL_FONTS:
        if Path(p).is_file():
            return p.replace("\\", "/").replace(":", "\\:")
    return ""


def _shot_frame_stamps(duration: float) -> list[float]:
    """Samples adaptive time-ordered frame stamps across a guide clip (1 / 6 / 9 / 12 frames)."""
    dur = float(duration or 0.0)
    if dur <= 1.5:
        return [0.0]
    n = 6 if dur <= 5.0 else (9 if dur <= 15.0 else 12)
    return [max(0.0, dur * (0.02 + 0.96 * i / max(1, n - 1))) for i in range(n)]


def _video_frames_to_data_uri(video_path: Path) -> str:
    """Renders a time-ordered contact-sheet grid from source video with optional timestamp labels."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise HTTPException(status_code=400, detail="抽取视频画面需要 FFmpeg，请先在顶部『模型管家』一键配置。")
    meta = probe_media_file(video_path)
    width, height = int(meta.get("width") or 0), int(meta.get("height") or 0)
    portrait = height > width
    full_dur = float(meta.get("duration") or 0.0)
    stamps = _shot_frame_stamps(full_dur)
    n = len(stamps)
    cols = 3 if n <= 9 else 4
    rows = (n + cols - 1) // cols
    if portrait:
        cell_w, cell_h = (288, 512) if cols == 3 else (216, 384)
    else:
        cell_w, cell_h = (448, 252) if cols == 3 else (336, 189)
    bar, head = 24, 42
    fs = 14 if cell_w >= 288 else 11
    inputs: list[str] = []
    for ts in stamps:
        inputs += ["-ss", f"{ts:.2f}", "-i", str(video_path)]
    fit = (
        f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
        f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )
    font = _frame_label_font()

    def _build_graph(with_labels: bool) -> str:
        parts: list[str] = []
        for idx, ts in enumerate(stamps):
            cell = f"[{idx}:v]{fit}"
            if with_labels and font:
                cell += (
                    f",pad={cell_w}:{cell_h + bar}:0:{bar}:color=0x141414"
                    f",drawtext=fontfile='{font}':text='{idx + 1}/{n} t={ts:.1f}s':x=6:y=5:fontsize={fs}:fontcolor=white"
                )
            parts.append(cell + f"[f{idx}];")
        graph = "".join(parts) + "".join(f"[f{idx}]" for idx in range(n))
        cell_h_eff = cell_h + (bar if (with_labels and font) else 0)
        if n > 1:
            layout = "|".join(f"{(i % cols) * cell_w}_{(i // cols) * cell_h_eff}" for i in range(n))
            graph += f"xstack=inputs={n}:layout={layout}:fill=0x141414"
        else:
            graph = graph.rstrip(";")
        if with_labels and font:
            total_w = cols * cell_w
            total_h = rows * cell_h_eff + head
            graph += (
                f",pad={total_w}:{total_h}:0:{head}:color=0x0b0b0b,"
                f"drawtext=fontfile='{font}':text='SAME VIDEO - SAME PERSON - TIME ORDER L->R TOP->DOWN':"
                f"x=8:y=12:fontsize=12:fontcolor=0x9fe8ff"
            )
        return graph

    tmp_jpg = OUTPUT_DIR / "cache" / f"_vlm_{os.getpid()}_{int(time.time() * 1000)}.jpg"
    try:
        proc = None
        for attempt in (("labels", "plain") if font else ("plain",)):
            graph = _build_graph(attempt == "labels")
            proc = subprocess.run(
                [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", graph, "-q:v", "2", "-frames:v", "1", str(tmp_jpg)],
                capture_output=True,
                timeout=45,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0 and tmp_jpg.is_file() and tmp_jpg.stat().st_size > 0:
                return "data:image/jpeg;base64," + base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
        raise HTTPException(status_code=500, detail="从原视频抽取画面失败，请确认视频文件完整。")
    finally:
        tmp_jpg.unlink(missing_ok=True)


_PERF_LEAK_RE = re.compile(
    r"\b(?:mannequin|dummy|white model|gray model|grey model|original performer|source actor|"
    r"白模|灰模|假人|木偶|原演员)\b",
    re.I,
)


def _scrub_performer(text: str) -> str:
    """Removes leaked source-performer/mannequin sentences from candidate descriptions."""
    if not text or not text.strip():
        return ""
    parts = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    kept = [s.strip() for s in parts if s.strip() and not _PERF_LEAK_RE.search(s)]
    return " ".join(kept).strip()


def _inline_phrase(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip()).rstrip(".,;:")
    return (s[0].lower() + s[1:]) if len(s) > 1 and s[0].isupper() and not s[:2].isupper() else s


def _split_watch_meta(raw: str) -> tuple[dict[str, Any], str]:
    text = (raw or "").strip()
    meta: dict[str, Any] = {}
    lines = text.splitlines()
    if lines:
        first = lines[0].strip()
        m = re.match(r"^(?:META\s*[:：]?\s*)(\{.*\})\s*$", first, re.I)
        if m:
            try:
                parsed = json.loads(m.group(1))
                if isinstance(parsed, dict):
                    meta = parsed
            except Exception:
                pass
            text = "\n".join(lines[1:]).strip()
    return meta, text


def _looks_turnaround(img_path: Path) -> bool:
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            w, h = im.size
        return w > 0 and h > 0 and (w / h) >= 2.2
    except Exception:
        return False


def _six_analysis_json(raw: str) -> dict[str, Any] | None:
    cleaned = _clean_model_output(raw)
    _, rest = _split_watch_meta(cleaned)
    cand = rest or cleaned
    try:
        obj = json.loads(cand)
        if isinstance(obj, dict) and ("shots" in obj or "cast" in obj or "scene" in obj):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", cand)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _parse_six_analysis_text(raw: str) -> dict[str, Any]:
    an: dict[str, Any] = {"cast": [], "shots": []}
    for line in _clean_model_output(raw).splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^style\s*:", s, re.I):
            an["style"] = re.split(r":", s, 1)[1].strip()
        elif re.match(r"^scene\s*:", s, re.I):
            an["scene"] = re.split(r":", s, 1)[1].strip()
        elif re.match(r"^soundscape\s*:", s, re.I):
            an["soundscape"] = re.split(r":", s, 1)[1].strip()
        elif re.match(r"^music\s*:", s, re.I):
            an["music"] = re.split(r":", s, 1)[1].strip()
        elif m := re.match(r"^cast\s*(\d+)\s*:\s*(.+)$", s, re.I):
            an["cast"].append({"pic": int(m.group(1)), "desc": m.group(2).strip()})
        elif m := re.match(r"^shot\s*\d+\s*:\s*(.+)$", s, re.I):
            an["shots"].append({"action": m.group(1).strip()})
    return an


def _compose_six_section(
    an: dict[str, Any],
    pic_count: int,
    *,
    keep_bg: bool = True,
    keep_audio: bool = True,
    char_type: str = "realistic",
    is_turnaround: bool = False,
) -> str:
    """Programmatically assembles an official 6-section Ref2VA swap prompt from structured analysis."""
    desc_by_pic: dict[int, str] = {}
    for item in (an.get("cast") or []):
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("pic"))
        except Exception:
            continue
        d = _scrub_performer(str(item.get("desc") or "").strip())
        if d:
            desc_by_pic[idx] = d if d.endswith(".") else f"{d}."
    n_cast = max([pic_count] + list(desc_by_pic.keys()))
    subs = [f"<Subject {i}>" for i in range(1, n_cast + 1)]

    style = _inline_phrase(_scrub_performer(str(an.get("style") or ""))) or "the same visual style as <Video 1>"
    scene = _inline_phrase(str(an.get("scene") or ""))
    soundscape = _scrub_performer(_inline_phrase(str(an.get("soundscape") or "")))
    music_raw = re.sub(r"\s+", " ", str(an.get("music") or "").strip())
    music = "N/A" if (not music_raw or re.match(r"^n\s*/?\s*a\b", music_raw, re.I)) else _inline_phrase(music_raw)

    prop_note = (
        " Preserve original compact 3D cartoon head-to-body proportions."
        if char_type == "cartoon_3d"
        else (" Keep authentic anime styling and proportions." if char_type == "anime" else "")
    )
    turn_note = " Render only ONE unified character from the multi-view sheet." if is_turnaround else ""
    env_phrase = "scene, background, lighting, props, framing, lens and camera movement" if keep_bg else "framing, lens, camera movement and motion timing"

    out: list[str] = ["subject_definitions:"]
    for i in range(1, n_cast + 1):
        desc = desc_by_pic.get(i) or f"the character shown in <Picture {i}>."
        out.append(
            f"<Subject {i}> is the character from <Picture {i}>. {desc} "
            f"Appearance is decided by <Picture {i}> alone: face, hair, skin, body proportions, garments and accessories "
            f"are rebuilt exclusively from <Picture {i}> across every frame.{prop_note}{turn_note}"
        )
    out.append(
        "<Video 1> is the source reference video supplying motion and camera trajectory, in which performers are replaced by "
        + ", ".join(subs)
        + " matching each corresponding reference image."
    )
    if keep_audio:
        out.append("<Audio 1> is the original audio track of <Video 1> reused continuously.")

    out += [
        "",
        "summary:",
        f"[video editing + reference generation{' + audio reuse' if keep_audio else ''}] "
        f"The target video is an edited version of <Video 1>. Replace the source performer(s) with {', '.join(subs)} "
        f"from frame 1 through the final frame; the {env_phrase} follow <Video 1>.",
        "",
        "retention_analysis:",
    ]
    for i in range(1, n_cast + 1):
        out.append(
            f"<Subject {i}> (every shot): fully_preserved - the face, hair, skin, body proportions, outfit and accessories from <Picture {i}>."
        )
    out.append(
        f"<Video 1> ({env_phrase}): {'fully_preserved' if keep_bg else 'weak_reference'} - layout, timing and motion trajectory follow <Video 1>."
    )
    if keep_audio:
        out.append("<Audio 1>: fully_copy - the original synchronized audio of <Video 1> is preserved intact.")

    out += ["", "detailed_description:"]
    stage_txt = (
        f"the setting follows {scene}"
        if (keep_bg and scene)
        else ("the setting matches <Video 1>" if keep_bg else "the motion staging follows <Video 1>")
    )
    out.append(
        f"The target video features {style}. {', '.join(subs)} appear from the opening frame onwards, "
        f"consistent in wide shots and close-ups alike; {stage_txt}."
    )
    shots = [s for s in (an.get("shots") or []) if isinstance(s, dict)][:4]
    if not shots:
        shots = [{"framing": "The same framing as <Video 1>", "camera": "matching camera movement", "action": "performing the action sequence from <Video 1>", "sound": ""}]
    for idx, sh in enumerate(shots, 1):
        segs = [
            str(sh.get("framing") or "").strip(),
            str(sh.get("camera") or "").strip(),
            _scrub_performer(str(sh.get("action") or "").strip()),
        ]
        body = ". ".join(x.rstrip(".") for x in segs if x) or "The performance follows <Video 1>"
        snd = str(sh.get("sound") or "").strip()
        out.append(f"[Shot {idx}] {body}." + (f" {snd}" if snd else ""))
    if keep_audio:
        out.append("The synchronized original audio of <Audio 1> continues uninterrupted.")

    out += [
        "",
        "overall_soundscape:",
        soundscape or ("The original audio of <Audio 1> and natural room ambience match <Video 1>." if keep_audio else "Natural physical motion sounds and ambient atmosphere."),
        "",
        "non_diegetic_music:",
        music,
    ]
    return "\n".join(out).strip()


@app.post("/api/swap/watch-prompt")
def api_swap_watch_prompt(req: SwapWatchReq) -> dict[str, Any]:
    """One-click analyze-then-assemble swap prompt generator from reference images + video grid."""
    if (req.swap_engine or "").strip().lower() == "viggle_edit":
        raise HTTPException(status_code=400, detail="Viggle 视频编辑模式不使用人物替换看片写词，请改用『AI 写词 / 扩写』。")
    cfg = load_config()
    if not _llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未配置大模型接口，请到右上角『设置』填写支持看图的模型。")
    if not req.role_image.strip():
        raise HTTPException(status_code=400, detail="请先上传目标人物参考图。")
    if not req.guide_video.strip():
        raise HTTPException(status_code=400, detail="请先上传原动作视频，看片写词需要视频画面。")
    model_name = (cfg.get("llm_model") or "").strip()
    if not model_name:
        raise HTTPException(status_code=400, detail="请先在『设置』填写支持看图的模型名称。")

    role_path = _ensure_upload_path(req.role_image)
    vid_path = _ensure_upload_path(req.guide_video)
    extra_paths = [_ensure_upload_path(x) for x in req.extra_images[:6] if str(x).strip()]
    pic_count = 1 + len(extra_paths)

    content: list[dict[str, Any]] = [
        {"type": "text", "text": "<Picture 1> (New replacement character reference):"},
        {"type": "image_url", "image_url": {"url": _image_to_data_uri(role_path, max_side=640)}},
    ]
    for i, ep in enumerate(extra_paths, 2):
        content.append({"type": "text", "text": f"<Picture {i}> (Supplementary character/outfit reference):"})
        content.append({"type": "image_url", "image_url": {"url": _image_to_data_uri(ep, max_side=640)}})
    content.append({"type": "text", "text": "<Video 1> sampled frame grid (chronological L->R top->bottom):"})
    content.append({"type": "image_url", "image_url": {"url": _video_frames_to_data_uri(vid_path)}})
    if (req.notes or "").strip():
        content.append({"type": "text", "text": f"Additional user notes: {req.notes.strip()}"})

    style_mode = (req.prompt_style or "h3_6section").strip().lower()
    if style_mode == "h3_6section":
        sys_prompt = (
            "You analyze character-swap assets for MiniMax-H3 Ref2VA and return STRICT JSON only (no markdown fences).\n"
            f"Images supplied: <Picture 1..{pic_count}> = replacement character(s); last image = <Video 1> sampled frame grid.\n"
            "CRITICAL: Describe character appearance ONLY from <Picture N>, and NEVER describe the original source performer's appearance or clothing inside scene/shots.\n"
            "Use positive wording only (avoid 'never/not/no/without').\n"
            'Return JSON with keys:\n'
            '- "char_type": "realistic" | "cartoon_3d" | "anime"\n'
            '- "is_turnaround": boolean (true only if <Picture 1> is a multi-view turnaround sheet)\n'
            '- "target_desc": short phrase identifying who to replace in multi-person shots, or "" for solo shots\n'
            '- "style": concise visual look phrase (e.g. "live-action photorealistic footage")\n'
            '- "scene": setting and lighting description of <Video 1>\n'
            '- "cast": [{"pic": 1, "desc": "25-40 word English description of visible face, hair, outfit and accessories in <Picture 1>"}]\n'
            '- "shots": [{"framing": "...", "camera": "...", "action": "motion and timing in <Video 1> without naming original performer traits", "sound": "..."}]\n'
            '- "soundscape": concise ambient sound description\n'
            '- "music": "N/A"'
        )
    else:
        multi_rule = (
            f"You have <Picture 1..{pic_count}>."
            if pic_count > 1
            else "CRITICAL: Only ONE reference image <Picture 1> exists; describe only <Subject 1> / <Picture 1> and use ZERO <Picture 2> tags."
        )
        sys_prompt = (
            "Write a concise single-paragraph English prompt for MiniMax-H3 character swap. Use positive wording only.\n"
            + multi_rule
            + "\nOutput line 1 strictly as: META "
            + '{"char_type":"realistic|cartoon_3d|anime","is_turnaround":false,"target_desc":""}\n'
            + "Then blank line and ONE concise prompt starting with 'Replace ... in <Video 1> with the character from <Picture 1>, ...', "
            + "describing <Picture 1>'s visible outfit/hair and <Video 1>'s motion/setting without describing the source actor's clothes."
        )

    try:
        resp = _post_chat_completion(
            _llm_chat_url(cfg["llm_api_base"]),
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            payload={
                "model": model_name,
                "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": content}],
                "temperature": 0.25,
                "max_tokens": 3000,
            },
            timeout=90,
        )
    except requests.exceptions.Timeout as exc:
        raise HTTPException(status_code=504, detail="看片写词超时（90秒），请重试。") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用大模型接口失败：{exc}") from exc
    if not resp.ok:
        raise _vision_error(resp, model_name)

    raw_out = _clean_model_output(_extract_llm_content(resp.json()))
    if not raw_out:
        raise HTTPException(status_code=502, detail="视觉模型返回了空内容，请重试。")

    meta_out: dict[str, Any] = {"char_type": "realistic", "is_turnaround": _looks_turnaround(role_path), "target_desc": ""}
    if style_mode == "h3_6section":
        an = _six_analysis_json(raw_out) or _parse_six_analysis_text(raw_out)
        if an.get("char_type") in ("realistic", "cartoon_3d", "anime"):
            meta_out["char_type"] = an["char_type"]
        if isinstance(an.get("is_turnaround"), bool):
            meta_out["is_turnaround"] = an["is_turnaround"] or meta_out["is_turnaround"]
        if isinstance(an.get("target_desc"), str):
            meta_out["target_desc"] = re.sub(r"^(the|a|an)\s+", "", an["target_desc"].strip(), flags=re.I)
        final_prompt = _compose_six_section(
            an,
            pic_count,
            keep_bg=bool(req.keep_bg),
            keep_audio=bool(req.keep_audio),
            char_type=meta_out["char_type"],
            is_turnaround=bool(meta_out["is_turnaround"]),
        )
    else:
        parsed_meta, clean_body = _split_watch_meta(raw_out)
        if parsed_meta.get("char_type") in ("realistic", "cartoon_3d", "anime"):
            meta_out["char_type"] = parsed_meta["char_type"]
        if isinstance(parsed_meta.get("is_turnaround"), bool):
            meta_out["is_turnaround"] = parsed_meta["is_turnaround"] or meta_out["is_turnaround"]
        if isinstance(parsed_meta.get("target_desc"), str):
            meta_out["target_desc"] = re.sub(r"^(the|a|an)\s+", "", parsed_meta["target_desc"].strip(), flags=re.I)
        final_prompt = clean_body

    lint_warnings = _lint_prompt_density(final_prompt, cfg=1.0, is_viggle_edit=False)
    return {
        "ok": True,
        "prompt": final_prompt,
        "meta": meta_out,
        "lint_warnings": lint_warnings,
        "model": model_name,
    }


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
        resp = _post_chat_completion(
            _llm_chat_url(base),
            headers=_llm_headers(key),
            payload={"model": model, "messages": [{"role": "user", "content": "Reply with OK only."}], "max_tokens": 64, "temperature": 0},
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
        resp = _post_chat_completion(
            _llm_chat_url(cfg["llm_api_base"]),
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            payload={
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


def _build_h3_video_prompt_rules(seconds: float, req_beats: int, *, is_multiref: bool = False) -> str:
    """Official MiniMax-H3 (sfumato-ai/tela) prompt rules: duration pacing, [Shot N], verbatim <d> dialogue, N/A music, and strict || beat control."""
    sec_val = max(1.0, float(seconds or 5.0))
    eff_sec = seconds_to_h3_frames(sec_val) / 24.0
    body_field = "detailed_description" if is_multiref else "integrated_multimodal_description"
    if req_beats >= 2:
        beat_dur = sec_val / float(req_beats)
        window_rule = (
            f"Multi-window rule: output EXACTLY {req_beats} sequential window prompts separated by ' || ' "
            f"(~{beat_dur:.1f}s each). Each beat must be a complete self-contained prompt block continuing seamlessly "
            "from where the previous beat ended—NEVER repeat events or scenes from earlier beats."
        )
    else:
        window_rule = (
            f"Single-pass rule: output ONE continuous prompt for the entire {sec_val:g}s video. "
            "Do NOT insert '||' separators and do NOT split the prompt into separate windows."
        )
    return (
        f"Target duration: {sec_val:g}s (actual {eff_sec:.2f}s at 24fps). Pace camera motion, physical actions, and dialogue naturally for this exact duration without repeating scenes. "
        f"Start {body_field} with '[Shot 1]' stating the visual style and opening framing (no timestamp on Shot 1). "
        f"If an intra-clip scene cut happens, write '[Shot 2] At 00:xx.xxx, the camera cuts to ...' with a strictly increasing timestamp within {eff_sec:.2f}s. "
        "Dialogue rule: assign stable speaker IDs like (S1), (S2) and format spoken lines as: (S1) says: <d>[Language] verbatim line</d> "
        "(e.g., <d>[Chinese] 报警！</d> or <d>[English] Wait!</d>). Keep spoken dialogue ONLY in its original language verbatim—"
        "NEVER translate it, NEVER append parenthetical English translations like (\"Call the police!\"), and NEVER repeat the line. "
        "overall_soundscape: 1–3 concise English sentences for ambient sound and physical foley only (do not repeat dialogue). "
        "non_diegetic_music: write 'N/A' UNLESS the user explicitly requests background music / BGM / score. "
        + window_rule
    )


def _execute_h3_skill_chat(
    *,
    cfg: dict[str, Any],
    model_name: str,
    route: H3SkillRoute,
    task_instruction: str,
    runtime_rules: str,
    user_content: Any,
    eff_sec: float,
    req_beats: int,
    timeout: int,
    use_vision_error: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Run an H3 prompt generation/rewrite using the bundled official skill with validation + 1 retry."""
    try:
        sys_prompt = build_h3_system_prompt(
            route=route,
            task_instruction=task_instruction,
            runtime_rules=runtime_rules,
            eff_sec=eff_sec,
            req_beats=req_beats,
        )
    except H3SkillError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"MiniMax-H3 官方写词规范缺失或不可读取：{exc}",
        ) from exc

    url = _llm_chat_url(cfg["llm_api_base"])
    headers = _llm_headers(cfg.get("llm_api_key", ""))
    base_messages = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_content},
    ]

    def _call(messages: list[dict[str, Any]]) -> str:
        try:
            resp = _post_chat_completion(
                url,
                headers=headers,
                payload={
                    "model": model_name,
                    "messages": messages,
                    "temperature": H3_TEMPERATURE,
                    "max_tokens": H3_MAX_TOKENS,
                },
                timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise HTTPException(status_code=504, detail=f"AI 写词超时（{timeout}秒），请重试。") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"调用大模型接口失败：{exc}") from exc
        if not resp.ok:
            if use_vision_error:
                raise _vision_error(resp, model_name)
            raise HTTPException(
                status_code=502,
                detail=f"大模型接口返回错误 ({resp.status_code}): {resp.text[:160]}",
            )
        return _extract_llm_content(resp.json())

    raw_out = _call(base_messages)
    validation = validate_h3_prompt_output(
        raw_out,
        route=route,
        eff_sec=eff_sec,
        req_beats=req_beats,
    )

    if not validation["ok"]:
        initial_errors = list(validation["errors"])
        repair_msg = build_h3_repair_instruction(
            initial_errors,
            route=route,
            eff_sec=eff_sec,
            req_beats=req_beats,
        )
        retry_messages = base_messages + [
            {"role": "assistant", "content": raw_out or ""},
            {"role": "user", "content": repair_msg},
        ]
        try:
            retry_raw = _call(retry_messages)
        except HTTPException:
            retry_raw = ""
        if retry_raw and retry_raw.strip():
            raw_out = retry_raw
            validation = validate_h3_prompt_output(
                raw_out,
                route=route,
                eff_sec=eff_sec,
                req_beats=req_beats,
            )
        validation["retried"] = True
        validation["initial_errors"] = initial_errors

    cleaned = _clean_model_output(raw_out)
    if not cleaned:
        raise HTTPException(status_code=502, detail="模型返回了空内容，请重试。")
    return cleaned, validation


def _build_h3_image_system_prompt(
    *,
    image_count: int = 0,
    pics: str = "",
    image_submode: str = "standard",
    facefix: bool = False,
    aspect: str = "",
    notes_line: str = "",
    is_vision: bool = False,
) -> str:
    """Build MiniMax-H3-Image-PE aligned plain-text prompt instructions for still-image modes."""
    sub = (image_submode or "standard").strip().lower()
    cnt = max(0, int(image_count or 0))
    pics_str = (pics or ", ".join(f"<Picture {i}>" for i in range(1, cnt + 1))).strip()
    aspect_clean = (aspect or "").strip()

    parts = [
        "You are an expert still-image prompt engineer for sfumato-ai/tela MiniMax-H3-Image, following MiniMax-H3-Image-PE still-image caption principles.",
        "Describe ONE finished, visually inspectable still image in fluent, concrete English rather than meta editing commands.",
        "For photographs, portraits, or depicted scenes: specify subject identity, explicit camera-relative orientation "
        "(front-facing, back-facing, left/right profile, front/rear three-quarter), readable pose and hand-to-object contact, "
        "garment fabric weave, environment, directional lighting, optical lens depth, and natural skin or material texture.",
        "For design or communication artifacts (posters, character cards, product sheets, infographics, UI screens, covers, packaging): "
        "organize reading-order layout slots (headline, hero visual, supporting callouts or labels, palette, intentional negative space) with concrete visible content.",
        "Preserve all requested visible text (Chinese, English, numbers, formulas, punctuation, casing) verbatim inside quotes and state where it sits on the surface.",
        "Respect exact requested subject count and left/right/depth spatial layout; use positive visual wording (avoid negative tokens such as no, never, or without under CFG=1.0).",
        "Avoid quality-tag spam such as 'masterpiece, 8k' and avoid writing raw pixel dimensions.",
    ]

    if sub == "inpaint" and facefix:
        parts.append(
            "Submode — FaceFix inpainting: focus on high-fidelity facial restoration inside the masked area (crisp eyes, authentic skin pores, natural expression), "
            "seamlessly matching surrounding skin tone, directional lighting, and fine grain."
            + (f" Preserve any explicitly cited references ({pics_str}) cleanly." if cnt > 0 and pics_str else "")
        )
    elif sub == "inpaint":
        ref_clause = f" Reference {pics_str} only for newly synthesized details inside the masked area." if cnt > 0 and pics_str else ""
        parts.append(
            "Submode — Still-image masked inpainting: describe the target completed appearance inside the masked area "
            "so it blends seamlessly with surrounding perspective, lighting, color grading, and grain." + ref_clause
        )
    elif cnt > 0:
        parts.append(
            f"Submode — Reference-guided still generation: attached references are {pics_str}. "
            "Cite these exact <Picture N> tags accurately and avoid inventing unattached <Picture M> tags; "
            "if a reference is a multi-view turnaround sheet, specify rendering only one unified character."
        )
    else:
        parts.append(
            "Submode — Text-to-Image still generation: expand into a rich completed English still-image caption "
            "(60-180 words, or longer when detailing posters, infographics, or character sheets)"
            + (", keeping any user-written <Picture N> tags intact." if not is_vision else ".")
        )

    if aspect_clean and aspect_clean.lower() not in ("auto", "custom"):
        parts.append(f"Compose naturally for a {aspect_clean} canvas without writing pixel dimensions into the caption.")

    if notes_line and notes_line.strip():
        parts.append(notes_line.strip())

    parts.append(
        "STRICT OUTPUT: Output ONLY ONE plain-text still-image English caption. "
        "Never wrap in JSON objects or Markdown code fences, omit explanations, and never output video section headers such as "
        "integrated_multimodal_description:, overall_soundscape:, non_diegetic_music:, or subject_definitions:."
    )
    return " ".join(parts)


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
    sec_val = max(1.0, float(req.seconds or 5.0))
    eff_sec = seconds_to_h3_frames(sec_val) / 24.0
    req_beats = _detect_requested_window_beats(notes, sec_val, req.window_beats)
    notes_line = (
        f" The user's notes: \"{notes[:1200]}\". Use them for scene, action, mood and spoken lines."
        if notes
        else " The user wrote no notes: choose a natural scene and action fitting the pictures."
    )
    unseen_line = (
        " Also reference unseen attachments: " + ", ".join(unseen) + "."
        if unseen
        else ""
    )

    content: list[dict[str, Any]] = [{"type": "text", "text": (f"Notes: {notes}" if notes else "No notes.") + " Write the prompt."}]
    for i, uri in enumerate(image_uris, 1):
        content.append({"type": "text", "text": f"<Picture {i}>:"})
        content.append({"type": "image_url", "image_url": {"url": uri}})

    route = resolve_h3_skill_route(
        mode=req.mode,
        image_count=len(image_uris),
        frame_role=req.frame_role,
    )
    if route is not None:
        rules = _build_h3_video_prompt_rules(sec_val, req_beats, is_multiref=route.is_multiref)
        if route.h3_input_mode == "Ref2VA":
            task_instruction = (
                f"Generate a complete MiniMax-H3 Ref2VA prompt from attached reference images ({pics}). "
                f"Keep all <Picture N>, <Subject N>, <Video N>, and <Audio N> tags consistent.{unseen_line}{notes_line}"
            )
        elif route.h3_input_mode == "FL2VA":
            task_instruction = (
                f"Generate a complete MiniMax-H3 FL2VA prompt connecting first frame <Picture 1> to last frame <Picture 2> "
                f"with a smooth, continuous physical path.{notes_line}"
            )
        elif route.h3_input_mode == "L2VA":
            task_instruction = (
                "Generate a complete MiniMax-H3 L2VA prompt where <Picture 1> is the final frame. "
                f"Infer a plausible opening state and converge smoothly onto <Picture 1> at the end.{notes_line}"
            )
        else:
            task_instruction = (
                "Generate a complete MiniMax-H3 I2VA prompt where <Picture 1> is the starting frame. "
                f"Anchor [Shot 1] on the subjects, clothing, composition, and scene in <Picture 1> before moving forward.{notes_line}"
            )
        out, validation = _execute_h3_skill_chat(
            cfg=cfg,
            model_name=model_name,
            route=route,
            task_instruction=task_instruction,
            runtime_rules=rules,
            user_content=content,
            eff_sec=eff_sec,
            req_beats=req_beats,
            timeout=90,
            use_vision_error=True,
        )
        return {
            "ok": True,
            "prompt": out,
            "model": model_name,
            "window_beats": req_beats,
            "skill_id": route.skill_id,
            "h3_input_mode": route.h3_input_mode,
            "h3_guide": route.h3_guide,
            "h3_validation": validation,
        }

    # Non-H3-video mode: H3-Image still-image prompt (does NOT load H3 video skill)
    sys_prompt = _build_h3_image_system_prompt(
        image_count=len(image_uris),
        pics=pics,
        image_submode=req.image_submode,
        facefix=req.facefix,
        aspect=req.aspect,
        notes_line=notes_line,
        is_vision=True,
    )

    try:
        resp = _post_chat_completion(
            _llm_chat_url(cfg["llm_api_base"]),
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            payload={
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
    return {"ok": True, "prompt": out, "model": model_name, "window_beats": req_beats}


@app.post("/api/polish-prompt")
def api_polish_prompt(req: PolishPromptReq) -> dict[str, Any]:
    cfg = load_config()
    text = req.raw_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先输入画面或角色要点，再调用 AI 扩写")
    if not _llm_configured(cfg):
        raise HTTPException(status_code=400, detail="尚未在右上角『设置』配置大模型接口；无 AI 接口时可直接手写或使用模板。")

    model_name = (cfg.get("llm_model") or "deepseek-chat").strip() or "deepseek-chat"
    base_url = _llm_chat_url(cfg["llm_api_base"])
    sec_val = max(1.0, float(req.seconds or 5.0))
    eff_sec = seconds_to_h3_frames(sec_val) / 24.0
    req_beats = _detect_requested_window_beats(text, sec_val, req.window_beats)

    route = resolve_h3_skill_route(
        mode=req.mode,
        prompt_style=req.prompt_style,
        image_count=req.image_count,
        frame_role=req.frame_role,
        has_ref_image=req.has_ref_image,
    )

    if route is not None:
        rules = _build_h3_video_prompt_rules(sec_val, req_beats, is_multiref=route.is_multiref)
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
            task_instruction = (
                "Rewrite the user's character-swap draft into a complete MiniMax-H3 Ref2VA 6-section video-editing prompt. "
                f"{type_hint}{turnaround_hint}{extra_hint}"
                f"Replace {target_subject} in <Video 1> with <Subject 1> from <Picture 1>. {bg_clause}"
            )
        elif route.h3_input_mode == "Ref2VA":
            task_instruction = (
                "Rewrite the user's multi-reference video draft into a complete MiniMax-H3 Ref2VA 6-section prompt. "
                "Keep all <Picture N>, <Video N>, <Audio N>, and <Subject N> tags consistent."
            )
        elif route.h3_input_mode == "FL2VA":
            task_instruction = (
                "Rewrite the user's draft into a complete MiniMax-H3 FL2VA prompt connecting first frame <Picture 1> "
                "to last frame <Picture 2> along a continuous physical path."
            )
        elif route.h3_input_mode == "L2VA":
            task_instruction = (
                "Rewrite the user's draft into a complete MiniMax-H3 L2VA prompt where <Picture 1> is the final frame, "
                "inferring a plausible opening state and landing smoothly on <Picture 1>."
            )
        elif route.h3_input_mode == "I2VA":
            task_instruction = (
                "Rewrite the user's draft into a complete MiniMax-H3 I2VA prompt anchored on <Picture 1> as the starting frame, "
                "preserving any <Picture N> tags verbatim."
            )
        else:
            task_instruction = (
                "Rewrite the user's draft into a complete MiniMax-H3 T2VA prompt with concrete camera moves, "
                "continuous physical actions, and synchronized sound."
            )

        out, validation = _execute_h3_skill_chat(
            cfg=cfg,
            model_name=model_name,
            route=route,
            task_instruction=task_instruction,
            runtime_rules=rules,
            user_content=text,
            eff_sec=eff_sec,
            req_beats=req_beats,
            timeout=90,
            use_vision_error=False,
        )
        return {
            "prompt": out,
            "engine": "llm",
            "window_beats": req_beats,
            "skill_id": route.skill_id,
            "h3_input_mode": route.h3_input_mode,
            "h3_guide": route.h3_guide,
            "h3_validation": validation,
        }

    # Non-H3-video modes: concise swap, viggle_edit, and H3-Image (never load H3 video skill)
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
        sys_prompt = (
            "You are the official prompt engineer for sfumato-ai/tela character swap. "
            f"{type_hint}{turnaround_hint}{extra_hint}"
            f"Start with 'Replace {target_subject} in <Video 1> with the character from <Picture 1>', repeating the same actions. {bg_clause} Output ONLY the prompt."
        )
    elif req.mode == "viggle_edit":
        extra_hint = (
            f"Reference additional details from {', '.join(f'<Picture {i}>' for i in range(2, req.extra_ref_count + 2))}. "
            if req.extra_ref_count > 0
            else ""
        )
        sys_prompt = (
            "You are a video editing prompt engineer for Viggle Remake (sfumato-ai/tela). "
            f"{extra_hint}Rewrite the user's video edit instruction into a clear, concise English instruction "
            "describing the exact visual edit while preserving camera motion, lighting consistency, and any <Picture N> / <Video 1> tags. "
            "Output ONLY the prompt text with no markdown fences."
        )
    else:
        img_cnt = max(0, int(req.image_count or (1 if req.has_ref_image else 0)))
        img_pics = ", ".join(f"<Picture {i}>" for i in range(1, img_cnt + 1))
        sys_prompt = _build_h3_image_system_prompt(
            image_count=img_cnt,
            pics=img_pics,
            image_submode=req.image_submode,
            facefix=req.facefix,
            aspect=req.aspect,
            is_vision=False,
        )

    payload: dict[str, Any] = {
        "model": model_name,
        "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": text}],
        "temperature": 0.35,
    }
    if req.mode == "image":
        payload["max_tokens"] = 1500

    try:
        resp = _post_chat_completion(
            base_url,
            headers=_llm_headers(cfg.get("llm_api_key", "")),
            payload=payload,
            timeout=60,
        )
        if not resp.ok:
            raise HTTPException(status_code=502, detail=f"大模型接口返回错误 ({resp.status_code}): {resp.text[:160]}")
        return {"prompt": _clean_model_output(_extract_llm_content(resp.json())), "engine": "llm", "window_beats": req_beats}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用大模型 API 失败: {exc}") from exc


# ==============================================================================
# Three Generation Pipelines: Image, Video+Audio, and Character Swap
# ==============================================================================
def _safe_tela_io_dir() -> Path:
    """Returns an ASCII-safe temp/cache folder for CLI args passed to tela.exe on Windows."""
    cache_dir = OUTPUT_DIR / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt" or str(cache_dir).isascii():
        return cache_dir
    short_cache = _win_short_path(str(cache_dir))
    if short_cache and short_cache.isascii():
        return Path(short_cache)
    for cand in (
        Path(tempfile.gettempdir()) / "tela_studio_io",
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "tela_studio_io",
        Path(cache_dir.drive + "\\tela_studio_io") if cache_dir.drive else Path(r"C:\tela_studio_io"),
    ):
        cand_short = _win_short_path(str(cand)) if not str(cand).isascii() else str(cand)
        if cand_short and cand_short.isascii():
            try:
                Path(cand_short).mkdir(parents=True, exist_ok=True)
                return Path(cand_short)
            except OSError:
                continue
    return cache_dir


def _prepare_render_out_path(out_path: Path) -> tuple[Path, bool]:
    """Stages -o to an ASCII temp filename on Windows when out_path contains non-ASCII characters."""
    if os.name != "nt" or str(out_path).isascii():
        return out_path, False
    stage_dir = _safe_tela_io_dir()
    ext = out_path.suffix or ".mp4"
    stage_path = stage_dir / f"stage_{datetime.datetime.now().strftime('%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}{ext}"
    return stage_path, True


def _finalize_render_out_path(tela_target: Path, final_out_path: Path, staged: bool) -> None:
    if not staged:
        return
    if not tela_target.is_file():
        return
    final_out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(tela_target), str(final_out_path))
    except OSError:
        shutil.copy2(str(tela_target), str(final_out_path))
        tela_target.unlink(missing_ok=True)


def _write_utf8_prompt_file(prefix: str, prompt_text: str) -> Path:
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S_%f")
    pfile = _safe_tela_io_dir() / f"{prefix}_{ts}_{uuid.uuid4().hex[:6]}_prompt.txt"
    clean = (prompt_text or "").lstrip("\ufeff").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    pfile.write_text(clean, encoding="utf-8", newline="\n")
    TASKS.log(f"[PROMPT UTF-8] {clean[:500]}")
    return pfile


def _stage_tela_input_path(raw_path: str, staged_files: list[Path], prefix: str = "in") -> str:
    """Ensures an existing input file path passed to tela.exe is ASCII-safe on Chinese GBK Windows.

    Prefers Windows 8.3 short paths (zero copy); falls back to a zero-space NTFS hardlink
    (or copy across volumes) inside `_safe_tela_io_dir()` when 8.3 names are disabled.
    """
    val = (raw_path or "").strip()
    if os.name != "nt" or not val or val.isascii():
        return raw_path
    short_p = _win_short_path(val)
    if short_p and short_p.isascii():
        return short_p
    src = Path(val)
    if not src.is_file():
        return raw_path
    ext = re.sub(r"[^a-zA-Z0-9.]", "", src.suffix) or ".bin"
    if not ext.startswith("."):
        ext = ".bin"
    stage_dir = _safe_tela_io_dir()
    dst = stage_dir / f"{prefix}_{uuid.uuid4().hex[:10]}{ext}"
    try:
        os.link(str(src), str(dst))
    except OSError:
        try:
            shutil.copy2(str(src), str(dst))
        except OSError:
            return raw_path
    staged_files.append(dst)
    return str(dst)


def _stage_tela_ref_spec(spec: str, staged_files: list[Path]) -> str:
    parsed = _parse_ref_item_modifiers(spec)
    clean_p = parsed["path"]
    if not clean_p or clean_p.isascii():
        return spec
    staged = _stage_tela_input_path(clean_p, staged_files, prefix="ref")
    if staged == clean_p:
        return spec
    return _format_ref_spec_with_modifiers(
        staged,
        size_spec=parsed["size_spec"],
        win_spec=parsed["win_spec"],
        prompt_only=bool(parsed["prompt_only"]),
    )


def _stage_tela_colon_spec(spec: str, staged_files: list[Path], *, prefix: str) -> str:
    """Stages `<path_or_alias>[:suffix...]` when the head path is a non-ASCII local file."""
    val = (spec or "").strip()
    if not val or val.isascii():
        return spec
    head = val[2:] if (len(val) >= 2 and val[1] == ":" and val[0].isalpha()) else val
    colon_idx = head.find(":")
    if colon_idx >= 0:
        split_at = colon_idx + (2 if head is not val else 0)
        base = val[:split_at]
        suffix = val[split_at:]
    else:
        base = val
        suffix = ""
    if not base or base.isascii():
        return spec
    staged = _stage_tela_input_path(base, staged_files, prefix=prefix)
    if staged == base:
        return spec
    return f"{staged}{suffix}"


def _stage_tela_mask_spec(spec: str, staged_files: list[Path]) -> str:
    val = (spec or "").strip()
    if not val or val.isascii():
        return spec
    m = re.search(r"((?::(?:invert|grow=\d+|feather=\d+))+)$", val, re.I)
    suffix = m.group(1) if m else ""
    base = val[: m.start()] if m else val
    staged = _stage_tela_input_path(base, staged_files, prefix="mask")
    return f"{staged}{suffix}"


def _stage_tela_audio_spec(spec: str, staged_files: list[Path]) -> str:
    val = (spec or "").strip()
    if not val or val.lower() in ("forced", "generate", "none") or val.isascii():
        return spec
    m = re.search(r"(:[0-9]+(?:\.[0-9]+)?-[0-9]+(?:\.[0-9]+)?)$", val)
    suffix = m.group(1) if m else ""
    base = val[: m.start()] if m else val
    staged = _stage_tela_input_path(base, staged_files, prefix="aud")
    return f"{staged}{suffix}"


def _stage_tela_cmd_for_windows(cmd: list[str]) -> tuple[list[str], list[Path]]:
    """Normalizes non-ASCII Windows CLI args for `tela.exe` (handles GBK/CP936 engines <= v0.5.18)."""
    if os.name != "nt" or not cmd:
        return list(cmd), []
    exe_name = Path(str(cmd[0])).name.lower()
    if exe_name not in ("tela.exe", "tela"):
        return list(cmd), []

    out = list(cmd)
    staged_files: list[Path] = []
    i = 1
    while i < len(out):
        flag = out[i]
        if i + 1 >= len(out):
            break
        val = out[i + 1]
        if flag in ("--models", "--spill-dir"):
            if val and not val.isascii():
                out[i + 1] = _win_short_path(val) or val
            i += 2
        elif flag in ("-i", "--input", "--first-frame", "--last-frame", "--canvas", "--in"):
            out[i + 1] = _stage_tela_input_path(val, staged_files, prefix="in")
            i += 2
        elif flag == "--ref":
            out[i + 1] = _stage_tela_ref_spec(val, staged_files)
            i += 2
        elif flag == "--mask":
            out[i + 1] = _stage_tela_mask_spec(val, staged_files)
            i += 2
        elif flag == "--audio":
            out[i + 1] = _stage_tela_audio_spec(val, staged_files)
            i += 2
        elif flag == "--control":
            out[i + 1] = _stage_tela_input_path(val, staged_files, prefix="ctrl")
            i += 2
        elif flag == "--controlnet":
            out[i + 1] = _stage_tela_colon_spec(val, staged_files, prefix="cn")
            i += 2
        elif flag == "--latent-upscaler":
            out[i + 1] = _stage_tela_colon_spec(val, staged_files, prefix="lup")
            i += 2
        elif flag == "--dial":
            out[i + 1] = _stage_tela_colon_spec(val, staged_files, prefix="dial")
            i += 2
        elif flag in ("--prompt", "--prompt-neg"):
            if val and not val.startswith("@") and not val.isascii():
                pfile = _write_utf8_prompt_file("cli_prompt", val)
                staged_files.append(pfile)
                out[i + 1] = f"@{pfile}"
            i += 2
        else:
            i += 1
    return out, staged_files


def _prepare_shots_for_tela(
    norm_shots: list[dict[str, Any]],
    *,
    force_windows_compat: bool | None = None,
) -> tuple[list[dict[str, Any]], list[Path]]:
    """Makes storyboard `shots.json` safe on Chinese GBK Windows (`tela <= 0.5.18` & `>= 0.5.19`).

    Older `tela.exe` builds probe inline `shots[*].prompt` strings via `std::filesystem::is_regular_file`
    under Windows CP_ACP (GBK), throwing `No mapping for the Unicode character exists in the target
    multi-byte code page.` on UTF-8 Chinese/fullwidth prompts. Writing non-ASCII shot prompts to
    pure-ASCII `@file` UTF-8 paths bypasses bare-string path probing on all `tela` versions.
    """
    use_win = (os.name == "nt") if force_windows_compat is None else bool(force_windows_compat)
    prepared: list[dict[str, Any]] = []
    staged_files: list[Path] = []
    for idx, sh in enumerate(norm_shots or [], 1):
        obj = dict(sh)
        if use_win:
            for pkey in ("prompt", "prompt_neg"):
                pval = obj.get(pkey)
                if isinstance(pval, str) and pval.strip() and not pval.strip().startswith("@") and not pval.isascii():
                    pfile = _write_utf8_prompt_file(f"shot{idx}_{pkey}", pval)
                    staged_files.append(pfile)
                    obj[pkey] = f"@{pfile}"
            for fkey in ("first_frame", "last_frame"):
                fval = obj.get(fkey)
                if isinstance(fval, str) and fval.strip() and not fval.isascii():
                    obj[fkey] = _stage_tela_input_path(fval, staged_files, prefix=f"shot{idx}_{fkey}")
            rval = obj.get("ref")
            if isinstance(rval, str) and rval.strip() and not rval.isascii():
                obj["ref"] = _stage_tela_ref_spec(rval, staged_files)
            elif isinstance(rval, list):
                obj["ref"] = [
                    _stage_tela_ref_spec(x, staged_files) if isinstance(x, str) and not x.isascii() else x
                    for x in rval
                ]
        prepared.append(obj)
    return prepared, staged_files


_COMPLETE_PROMPT_RE = re.compile(
    r"<Video\s+\d+>|<Audio\s+\d+>|^\s*(subject_definitions:|integrated_multimodal_description:|For the target video|How the reference pictures align|#\s*H3|##\s*【)",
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
    desc = role_desc.strip()
    has_desc = bool(desc)
    if not has_desc:
        desc = "the character"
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

    if not has_desc:
        return (
            f"Replace {target_short} in <Video 1> with the character shown in <Picture 1>{turnaround_note}{extra_clause} "
            f"strictly keeping the exact face, hairstyle, skin tone, and clothing from <Picture 1> consistent in every frame, "
            f"repeating the same actions and timing, and keeping the {others} from <Video 1>."
        )

    return (
        f"Replace {target_short} in <Video 1> with a single character ({desc}) from <Picture 1>{turnaround_note}, "
        f"with {retained} consistently in every frame{extra_clause} repeating the same actions and timing, keeping the {others} from <Video 1>."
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


def _raise_if_plan_blocked(plan: dict[str, Any]) -> None:
    conflicts = plan.get("conflicts", []) + plan.get("model_conflicts", [])
    errs = [c["message"] for c in conflicts if c.get("severity") == "error"]
    if errs:
        raise RuntimeError("参数冲突拦截（防呆保护）：" + "；".join(errs))
    for c in plan.get("conflicts", []):
        if c.get("severity") == "warn":
            TASKS.log(f"⚠ [{c['layer']}] {c['message']}")
    vp = plan.get("vram_plan") or {}
    if vp.get("summary"):
        TASKS.log(f"▶ 显存调度：{vp['summary']}")


def _refresh_doc_if_queued_stale(cfg: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    if isinstance(doc, dict) and doc.get("_stale_while_busy"):
        return run_tela_doctor(cfg.get("models_dir", ""), device=doc.get("gpu_device"))
    return doc


def _color_match_image(out_path: Path, src_path: Path, mode: str) -> bool:
    """Matches output RGB per-channel mean/std to the reference source image (Reinhard statistical transfer)."""
    if (mode or "off").strip().lower() not in ("reinhard", "mean"):
        return False
    if not out_path.is_file() or not src_path.is_file():
        return False
    try:
        from PIL import Image, ImageStat
    except ImportError:
        try:
            TASKS.log("色彩还原跳过：缺少 Pillow 依赖，请执行 pip install pillow>=10.0.0")
        except Exception:
            pass
        return False

    try:
        resampling = getattr(Image, "Resampling", Image).LANCZOS
        with Image.open(out_path) as im:
            has_alpha = im.mode == "RGBA"
            alpha = im.getchannel("A") if has_alpha else None
            out_rgb = im.convert("RGB")
            out_w, out_h = out_rgb.size
        with Image.open(src_path) as sm:
            ref_rgb = sm.convert("RGB").resize((out_w, out_h), resampling)

        try:
            import numpy as np  # type: ignore

            out_np = np.asarray(out_rgb).astype(np.float32)
            ref_np = np.asarray(ref_rgb).astype(np.float32)
            for c in range(3):
                o = out_np[..., c]
                r = ref_np[..., c]
                o_std = float(o.std()) + 1e-6
                r_std = float(r.std()) + 1e-6
                out_np[..., c] = (o - float(o.mean())) / o_std * r_std + float(r.mean())
            np.clip(out_np, 0, 255, out=out_np)
            matched = Image.fromarray(out_np.astype(np.uint8), mode="RGB")
        except ImportError:
            o_stat = ImageStat.Stat(out_rgb)
            r_stat = ImageStat.Stat(ref_rgb)
            bands = out_rgb.split()
            out_bands = []
            for ch_idx, band in enumerate(bands):
                om, osd = float(o_stat.mean[ch_idx]), max(1e-6, float(o_stat.stddev[ch_idx]))
                rm, rsd = float(r_stat.mean[ch_idx]), max(1e-6, float(r_stat.stddev[ch_idx]))
                scale = rsd / osd
                lut = [max(0, min(255, int(round((v - om) * scale + rm)))) for v in range(256)]
                out_bands.append(band.point(lut))
            matched = Image.merge("RGB", out_bands)

        if alpha is not None:
            matched = matched.convert("RGBA")
            matched.putalpha(alpha)
        matched.save(out_path, format="PNG")
        return True
    except Exception as exc:  # noqa: BLE001
        try:
            TASKS.log(f"色彩还原跳过（{mode}）：{exc}")
        except Exception:
            pass
        return False


def _resolve_runtime_seed(seed: int | None, *, avoid: set[int] | None = None) -> int:
    """Resolve a runtime seed: preserve explicit >= 0 seeds, or roll a 31-bit OS CSPRNG seed for < 0."""
    s = int(seed if seed is not None else -1)
    if s >= 0:
        return s
    for _ in range(16):
        cand = secrets.randbelow(2_147_483_647) + 1
        if not avoid or cand not in avoid:
            return cand
    return secrets.randbelow(2_147_483_647) + 1


def _worker_gen_image(
    req: ImageGenReq,
    cfg: dict[str, Any],
    doc: dict[str, Any],
    requested_seed: int | None = None,
) -> dict[str, Any]:
    doc = _refresh_doc_if_queued_stale(cfg, doc)
    raw_req_seed = int(req.seed if req.seed is not None else -1)
    orig_seed = raw_req_seed if requested_seed is None else int(requested_seed)
    actual_seed = _resolve_runtime_seed(raw_req_seed)
    run_req = req.model_copy(update={"seed": actual_seed}) if actual_seed != raw_req_seed else req
    size = resolve_image_size(req.aspect, req.megapixels, req.size)
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    auto_name = f"img_{ts}_{size}.png"
    img_root = OUTPUT_DIR / "images"
    out_path = resolve_out_path(img_root, req.out_name, auto_name, ".png")
    out_rel = out_path.resolve().relative_to(img_root.resolve()).as_posix()
    out_url = outputs_url(out_path, OUTPUT_DIR) or f"/outputs/images/{out_rel}"

    refs = [r.strip() for r in req.ref_images if r.strip()]
    if not refs and req.ref_image.strip():
        refs = [req.ref_image.strip()]
    refs = refs[:9]

    prompt = req.prompt.strip()
    if not prompt and (req.image_submode or "").strip().lower() == "inpaint" and req.facefix:
        prompt = "Restore crisp natural facial details matching surrounding skin tone and lighting"
    if refs and not req.keep_raw_prompt and "<Picture" not in prompt and not _is_complete_prompt(prompt):
        if len(refs) == 1:
            prompt = f"Portrait of the character from <Picture 1>, {prompt}"
        else:
            pic_tags = " and ".join(f"<Picture {i}>" for i in range(1, len(refs) + 1))
            prompt = f"Compose scene combining {pic_tags}: {prompt}"

    pfile = _write_utf8_prompt_file("img", prompt)
    neg_arg = ""
    if float(req.cfg or 1.0) > 1.0 and req.prompt_neg.strip():
        neg_file = _write_utf8_prompt_file("img_neg", req.prompt_neg)
        neg_arg = f"@{neg_file}"

    tela_out_path, is_staged = _prepare_render_out_path(out_path)
    plan = compile_image_plan(
        run_req,
        cfg,
        doc,
        out_path_str=str(tela_out_path),
        prompt_arg=f"@{pfile}",
        neg_prompt_arg=neg_arg,
        is_preview=False,
    )
    _raise_if_plan_blocked(plan)

    eff = plan["effective"]
    final_ckpt = eff["checkpoint"]
    final_lora = eff["lora"]
    is_h3_img = "image" in final_ckpt.lower()
    if is_h3_img:
        TASKS.log(f"执行超清生图 ({size}, 命中原生 H3-Image 底座: {final_ckpt}, 参考图={len(refs)}) ...")
    elif (req.image_submode or "standard").strip().lower() == "inpaint":
        TASKS.log(f"执行静帧局部重绘 / FaceFix ({size}, 底座: {final_ckpt}, denoise={req.denoise:g}) ...")
    else:
        TASKS.log(f"执行超清生图 ({size}, 底座: {final_ckpt}, 参考图={len(refs)}) ...")
    TASKS.log(f"实际随机种子：{actual_seed}" if orig_seed < 0 else f"固定种子：{actual_seed}")
    try:
        rc = TASKS.run_cmd(plan["cmd"], env=_tela_runtime_env(cfg), capture_tela_hud=True)
        if rc == 0:
            _finalize_render_out_path(tela_out_path, out_path, is_staged)
    finally:
        if is_staged:
            tela_out_path.unlink(missing_ok=True)
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"生图失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    cm_mode = (getattr(req, "color_match", "off") or "off").strip().lower()
    if cm_mode in ("reinhard", "mean"):
        cm_src_raw = (req.canvas_path or "").strip() if ((req.image_submode or "").strip().lower() == "inpaint" and (req.canvas_path or "").strip()) else (refs[0] if refs else "")
        if cm_src_raw and _color_match_image(out_path, Path(cm_src_raw), cm_mode):
            TASKS.log(f"已应用源图色彩还原 ({cm_mode})。")

    actual_size = _resolve_actual_output_size(
        out_path,
        size,
        str(eff.get("upscaler") or ""),
        float(getattr(req, "upscaler_scale", 2.0) or 2.0),
        str(eff.get("upscaler_family") or ""),
    )
    _write_output_meta(out_path, {
        "kind": "image",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": final_ckpt,
        "lora": final_lora,
        "used_h3_image_dit": is_h3_img,
        "size": actual_size,
        "base_size": size,
        "upscaler": str(eff.get("upscaler") or ""),
        "upscaler_family": str(eff.get("upscaler_family") or ""),
        "dials": list(eff.get("dials") or []),
        "aspect": req.aspect,
        "megapixels": req.megapixels,
        "color_match": cm_mode,
        "seed": actual_seed,
        "requested_seed": orig_seed,
        "prompt": req.prompt.strip(),
        "params": {**req.model_dump(), "seed": orig_seed},
    })
    _record_last_run("image", checkpoint=final_ckpt, lora=final_lora, size=actual_size, quant=str(cfg.get("text_quant") or ""), name=out_path.stem)
    return {
        "kind": "image",
        "path": str(out_path),
        "url": out_url,
        "name": out_path.name,
        "rel": out_rel,
        "output_rel": out_rel,
        "size": actual_size,
        "used_h3_image_dit": is_h3_img,
        "seed": actual_seed,
    }


def _split_storyboard_video_by_shots(
    video_path: Path,
    norm_shots: list[dict[str, Any]],
    ffmpeg_bin: str,
    base_meta: dict[str, Any],
) -> list[dict[str, Any]]:
    """Split a merged storyboard MP4 into per-shot clip files along exact cumulative 24fps frame boundaries."""
    if not video_path.is_file() or not norm_shots or len(norm_shots) < 2:
        return []
    if not ffmpeg_bin:
        TASKS.log("⚠ 未检测到 FFmpeg，已跳过故事板单镜拆分导出。")
        return []
    vid_root = (OUTPUT_DIR / "videos").resolve()
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    clips: list[dict[str, Any]] = []
    offset_frames = 0
    for idx, sh in enumerate(norm_shots, 1):
        sh_frames = int(sh.get("frames") or seconds_to_h3_frames(float(sh.get("seconds") or 5.0)))
        sh_frames = max(5, sh_frames)
        start_sec = offset_frames / 24.0
        dur_sec = sh_frames / 24.0
        offset_frames += sh_frames
        clip_path = resolve_out_path(
            video_path.parent,
            f"{video_path.stem}_shot{idx:02d}",
            f"{video_path.stem}_shot{idx:02d}.mp4",
            ".mp4",
        )
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{start_sec:.4f}",
            "-i",
            str(video_path),
            "-t",
            f"{dur_sec:.4f}",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(clip_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=180,
                creationflags=creationflags,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            clip_path.unlink(missing_ok=True)
            TASKS.log(f"⚠ 故事板第 {idx} 镜拆分失败：{exc}")
            continue
        if proc.returncode != 0 or not clip_path.is_file() or clip_path.stat().st_size <= 0:
            clip_path.unlink(missing_ok=True)
            err_txt = _decode_text_bytes(proc.stderr or b"").strip()[:120]
            TASKS.log(f"⚠ 故事板第 {idx} 镜拆分未生成有效文件：{err_txt or f'exit {proc.returncode}'}")
            continue
        try:
            rel_posix = clip_path.resolve().relative_to(vid_root).as_posix()
        except (ValueError, OSError):
            rel_posix = clip_path.name
        clip_url = outputs_url(clip_path, OUTPUT_DIR) or f"/outputs/videos/{rel_posix}"
        _write_output_meta(clip_path, {
            "kind": "video",
            "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "checkpoint": base_meta.get("checkpoint", ""),
            "lora": base_meta.get("lora", ""),
            "size": base_meta.get("size", ""),
            "seconds": round(dur_sec, 2),
            "frames": sh_frames,
            "prompt": str(sh.get("prompt") or ""),
            "parent_storyboard": video_path.name,
            "shot_index": idx,
        })
        clips.append({
            "shot_index": idx,
            "name": clip_path.name,
            "rel": rel_posix,
            "url": clip_url,
            "path": str(clip_path),
            "seconds": round(dur_sec, 2),
            "frames": sh_frames,
        })
    if clips:
        TASKS.log(f"✓ 故事板已自动拆分为 {len(clips)} 个单镜文件。")
    return clips


def _worker_gen_video(
    req: VideoGenReq,
    cfg: dict[str, Any],
    doc: dict[str, Any],
    requested_seed: int | None = None,
) -> dict[str, Any]:
    doc = _refresh_doc_if_queued_stale(cfg, doc)
    raw_req_seed = int(req.seed if req.seed is not None else -1)
    orig_seed = raw_req_seed if requested_seed is None else int(requested_seed)
    actual_seed = _resolve_runtime_seed(raw_req_seed)
    run_req = req.model_copy(update={"seed": actual_seed}) if actual_seed != raw_req_seed else req

    target_size = resolve_video_size(req.aspect, req.mp, req.size)
    frames = seconds_to_h3_frames(req.seconds)
    sec_tag = f"{req.seconds:g}"
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    auto_name = f"vid_{ts}_{sec_tag}s_{target_size}.mp4"
    vid_root = OUTPUT_DIR / "videos"
    out_path = resolve_out_path(vid_root, req.out_name, auto_name, ".mp4")
    out_rel = out_path.resolve().relative_to(vid_root.resolve()).as_posix()
    out_url = outputs_url(out_path, OUTPUT_DIR) or f"/outputs/videos/{out_rel}"

    submode = (req.video_submode or "standard").strip().lower()
    items = [x.strip() for x in req.ref_items if x.strip()]
    canvas_p = (req.canvas_path or "").strip()

    # Audio resolution with multi-video, inpaint canvas, and short-video forced-audio protection
    eff_req = run_req
    audio_resolved = ""
    if req.audio_mode == "custom_file":
        if req.audio_file.strip() and Path(req.audio_file.strip()).is_file():
            if Path(req.audio_file.strip()).suffix.lower() == ".aac":
                raise RuntimeError("外挂音轨不支持 .aac，请换用 .wav / .mp3 / .m4a / .flac / .ogg。")
        else:
            eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
    elif submode == "inpaint" and req.audio_mode in ("auto", "forced"):
        if canvas_p and Path(canvas_p).is_file() and probe_media_file(Path(canvas_p)).get("has_audio"):
            audio_resolved = canvas_p
        else:
            eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
            TASKS.log("提示：重绘底板无音轨，已自动切换为 AI 同步音频 (generate)。")
    elif req.audio_mode == "forced":
        cand_vids = [_split_ref_item_spec(p)[0] for p in items if _is_video_path(p)]
        cand_auds = [_split_ref_item_spec(p)[0] for p in items if _is_audio_path(p)]
        if len(cand_auds) >= 2:
            TASKS.log(f"提示：多音频参考 (<Audio 1..{len(cand_auds)}>) 不支持 --audio forced，已自动切换为 AI 混合立体声 (generate)。")
            eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
        elif len(cand_vids) > 1 and not cand_auds:
            TASKS.log("提示：多视频参考下未指定独立音轨，已自动切换为 AI 同步音频 (generate)。")
            eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
        elif cand_vids:
            vmeta = probe_media_file(Path(cand_vids[0]))
            if not vmeta.get("has_audio"):
                TASKS.log("提示：参考视频无音轨，已自动切换为 AI 同步立体声 (generate)。")
                eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
            elif vmeta.get("duration", 0.0) > 0 and vmeta["duration"] + 1.5 < req.seconds:
                TASKS.log(f"提示：参考视频时长 ({vmeta['duration']:.1f}s) 短于目标时长 ({req.seconds}s)，已自动切换为 AI 音频生成 (generate) 避免截断。")
                eff_req = eff_req.model_copy(update={"audio_mode": "generate"})
        elif not cand_auds:
            TASKS.log("提示：未检测到参考视频音轨，已自动切换为 AI 同步立体声 (generate)。")
            eff_req = eff_req.model_copy(update={"audio_mode": "generate"})

    prompt = req.prompt.strip()
    if submode == "multiref":
        img_refs = [x for x in items if not _is_video_path(x) and not _is_audio_path(x)][:9]
        vid_refs = [x for x in items if _is_video_path(x)][:16]
        aud_refs = [x for x in items if _is_audio_path(x)][:16]
        if not req.keep_raw_prompt and "<Picture" not in prompt and "<Video" not in prompt and "<Audio" not in prompt and not _is_complete_prompt(prompt):
            tags = [f"<Picture {i}>" for i in range(1, len(img_refs) + 1)]
            tags += [f"<Video {i}>" for i in range(1, len(vid_refs) + 1)]
            tags += [f"<Audio {i}>" for i in range(1, len(aud_refs) + 1)]
            prompt = f"Using multimodal references ({', '.join(tags)}): {prompt}"
    elif submode == "standard" and req.ref_image.strip():
        if not req.keep_raw_prompt and "<Picture 1>" not in prompt and not _is_complete_prompt(prompt):
            prompt = f"Animate <Picture 1>: {prompt}"

    shots_arg = "@storyboard.json"
    prompt_arg = "@prompt.txt"
    norm_shots: list[dict[str, Any]] = []
    shot_staged_files: list[Path] = []
    stage2_tmp_p: Path | None = None
    tela_out_path: Path | None = None
    is_staged = False
    inpaint_temp_files: list[Path] = []
    inpaint_trim_target = 0
    ffmpeg_inp = find_tool("ffmpeg") if (submode == "inpaint" and canvas_p and Path(canvas_p).is_file() and _is_video_path(canvas_p)) else ""
    rc = -1
    eff: dict[str, Any] = {}
    effective_ckpt = ""
    effective_lora = ""
    try:
        if ffmpeg_inp:
            cmeta = probe_media_file(Path(canvas_p))
            orig_cf = int(cmeta.get("nb_frames") or 0)
            if orig_cf <= 0 and float(cmeta.get("duration") or 0.0) > 0:
                orig_cf = int(round(float(cmeta["duration"]) * float(cmeta.get("fps") or 24.0)))
            grid_cf, pad_cf = _calc_h3_tail_pad_frames(orig_cf)
            floor_cf = (grid_cf - 17) if pad_cf > 0 else orig_cf
            if pad_cf > 0 and frames >= floor_cf:
                canvas_fps = float(cmeta.get("fps") or 24.0)
                padded_canvas = _safe_tela_io_dir() / f"inpaint_canvas_{ts}_{uuid.uuid4().hex[:6]}.mp4"
                if _pad_video_tail_frames(
                    ffmpeg_inp,
                    Path(canvas_p),
                    padded_canvas,
                    orig_frames=orig_cf,
                    pad_frames=pad_cf,
                    has_audio=bool(cmeta.get("has_audio")),
                    crf=18,
                    fps=canvas_fps,
                    preserve_fps=True,
                ):
                    inpaint_temp_files.append(padded_canvas)
                    updates: dict[str, Any] = {"canvas_path": str(padded_canvas)}
                    if audio_resolved == canvas_p:
                        audio_resolved = str(padded_canvas)
                    mask_raw_p = (eff_req.mask_path or "").strip()
                    if mask_raw_p and Path(mask_raw_p).is_file() and _is_video_path(mask_raw_p):
                        padded_mask = _safe_tela_io_dir() / f"inpaint_mask_{ts}_{uuid.uuid4().hex[:6]}.mp4"
                        if _pad_video_tail_frames(
                            ffmpeg_inp,
                            Path(mask_raw_p),
                            padded_mask,
                            orig_frames=orig_cf,
                            pad_frames=pad_cf,
                            has_audio=False,
                            crf=18,
                            fps=canvas_fps,
                            preserve_fps=True,
                        ):
                            inpaint_temp_files.append(padded_mask)
                            updates["mask_path"] = str(padded_mask)
                    eff_req = eff_req.model_copy(update=updates)
                    inpaint_trim_target = orig_cf
                    TASKS.log(
                        f"重绘底板 {orig_cf} 帧 ({orig_cf / 24.0:.2f}s) 已临时尾帧补齐 +{pad_cf} 帧至 {grid_cf} 帧防引擎截短，渲染后将裁回精确 {orig_cf} 帧。"
                    )

        if submode == "shots":
            follow_first = bool(getattr(req, "shots_follow_first", True))
            models_dir_v = cfg.get("models_dir", "")
            scan_vid_w = scan_models_directory(
                Path(models_dir_v) if models_dir_v else None,
                gpu_cc=int(doc.get("gpu_cc") or 0),
                extra_roots=_fallback_model_roots(cfg, doc),
                tela_version=str(doc.get("tela_version") or ""),
            )
            norm_shots, shot_errs = _normalize_shots_payload(
                req.shots,
                shots_follow_first=follow_first,
                scan_refmods=scan_vid_w.get("available_refmods"),
                global_refmod_specs=[
                    rm["spec"]
                    for rm in _parse_refmod_entries(req.refmods, scan_refmods=scan_vid_w.get("available_refmods"))
                ],
            )
            if shot_errs or not norm_shots:
                raise RuntimeError("故事板参数无效：" + ("；".join(shot_errs) if shot_errs else "至少需要 1 个分镜"))
            prepared_shots, shot_staged_files = _prepare_shots_for_tela(norm_shots)
            shot_used_seeds: set[int] = {actual_seed}
            for s_idx, sh_obj in enumerate(prepared_shots):
                sh_raw_seed = sh_obj.get("seed")
                if sh_raw_seed is not None and str(sh_raw_seed).strip() != "":
                    if int(sh_raw_seed) < 0:
                        sh_seed = actual_seed if s_idx == 0 else _resolve_runtime_seed(-1, avoid=shot_used_seeds)
                        sh_obj["seed"] = sh_seed
                        shot_used_seeds.add(sh_seed)
                    else:
                        shot_used_seeds.add(int(sh_raw_seed))
                elif orig_seed < 0:
                    sh_seed = actual_seed if s_idx == 0 else _resolve_runtime_seed(-1, avoid=shot_used_seeds)
                    sh_obj["seed"] = sh_seed
                    shot_used_seeds.add(sh_seed)
            shots_file = _safe_tela_io_dir() / f"vid_{ts}_{uuid.uuid4().hex[:6]}_shots.json"
            shots_file.write_text(
                json.dumps({"shots": prepared_shots}, ensure_ascii=True, indent=2),
                encoding="utf-8",
                newline="\n",
            )
            shots_arg = f"@{shots_file}"
            TASKS.log(f"[SHOTS JSON] 已生成 {len(norm_shots)} 镜连续故事板（跟随第1镜={follow_first}）：{shots_file.name}")
        else:
            pfile = _write_utf8_prompt_file("vid", prompt)
            prompt_arg = f"@{pfile}"

        eff_cfg_val = float(req.cfg or 1.0)
        if submode == "shots" and bool(getattr(req, "shots_follow_first", True)) and abs(eff_cfg_val - 1.0) < 1e-6:
            raw_sh0 = req.shots[0] if isinstance(req.shots, list) and req.shots and isinstance(req.shots[0], dict) else {}
            try:
                if raw_sh0.get("cfg") is not None and str(raw_sh0.get("cfg")).strip() != "":
                    eff_cfg_val = float(raw_sh0["cfg"])
            except (TypeError, ValueError):
                pass

        neg_arg = ""
        if eff_cfg_val > 1.0 and req.prompt_neg.strip():
            neg_file = _write_utf8_prompt_file("vid_neg", req.prompt_neg)
            neg_arg = f"@{neg_file}"

        tela_out_path, is_staged = _prepare_render_out_path(out_path)
        plan = compile_video_plan(
            eff_req,
            cfg,
            doc,
            out_path_str=str(tela_out_path),
            prompt_arg=prompt_arg,
            neg_prompt_arg=neg_arg,
            shots_arg=shots_arg,
            audio_resolved=audio_resolved,
            is_preview=False,
        )
        _raise_if_plan_blocked(plan)

        eff = plan["effective"]
        effective_ckpt = eff["checkpoint"]
        effective_lora = eff["lora"]
        if eff["use_window"]:
            TASKS.log(f"▶ 启用长视频 Context Window 分窗渲染 (窗口={eff['window_frames']}帧, 重叠={eff['window_overlap']}帧)")

        TASKS.log(f"执行视频渲染 (子模式={submode}, 底座={effective_ckpt}, 尺寸={target_size}, 目标={req.seconds:g}秒 → 对齐 {frames}帧/{frames/24.0:.2f}秒) ...")
        TASKS.log(f"实际随机种子：{actual_seed}" if orig_seed < 0 else f"固定种子：{actual_seed}")
        post_upscale_cmd = plan.get("post_upscale_cmd") or []
        stage2_tmp_p = Path(plan["stage2_tmp_path"]) if (post_upscale_cmd and plan.get("stage2_tmp_path")) else None
        runtime_env = _tela_runtime_env(cfg)
        if post_upscale_cmd and stage2_tmp_p is not None:
            TASKS.log(f"▶ [阶段 1/2] 正在执行一采 + 潜空间二采 (SelfLift → {eff.get('stage2_size', '')}) ...")
            rc = TASKS.run_cmd(plan["cmd"], env=runtime_env, capture_tela_hud=True)
            if rc == 0 and stage2_tmp_p.is_file():
                TASKS.log(f"▶ [阶段 2/2] 二采完成（显存已释放），接力执行像素后处理超分 (→ {eff.get('final_size', '')}) ...")
                rc = TASKS.run_cmd(post_upscale_cmd, env=runtime_env, capture_tela_hud=True)
        else:
            rc = TASKS.run_cmd(plan["cmd"], env=runtime_env, capture_tela_hud=True)
        if rc == 0:
            _finalize_render_out_path(tela_out_path, out_path, is_staged)
    finally:
        if stage2_tmp_p is not None:
            stage2_tmp_p.unlink(missing_ok=True)
        if is_staged and tela_out_path is not None:
            tela_out_path.unlink(missing_ok=True)
        for sf in (*shot_staged_files, *inpaint_temp_files):
            try:
                sf.unlink(missing_ok=True)
            except OSError:
                pass
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"视频生成失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    if inpaint_trim_target > 0 and ffmpeg_inp:
        raw_out_meta = probe_media_file(out_path)
        raw_f = int(raw_out_meta.get("nb_frames") or 0)
        if raw_f <= 0 and float(raw_out_meta.get("duration") or 0.0) > 0:
            raw_f = int(round(float(raw_out_meta["duration"]) * float(raw_out_meta.get("fps") or 24.0)))
        if raw_f > inpaint_trim_target:
            if _trim_video_to_exact_frames(
                ffmpeg_inp,
                out_path,
                inpaint_trim_target,
                crf=int(req.crf if req.crf is not None else 16),
                pix_fmt=req.pix_fmt,
            ):
                TASKS.log(
                    f"已裁去临时补齐的 {raw_f - inpaint_trim_target} 帧尾帧，成片精确对齐底板 {inpaint_trim_target} 帧 ({inpaint_trim_target / 24.0:.2f}s)。"
                )

    actual_size = _resolve_actual_output_size(
        out_path,
        target_size,
        str(eff.get("upscaler") or ""),
        float(getattr(req, "upscaler_scale", 2.0) or 2.0),
        str(eff.get("upscaler_family") or ""),
        latent_upscaler_spec=str(eff.get("latent_upscaler") or ""),
        latent_scale=float(eff.get("latent_upscaler_scale") or 2.0),
    )
    # Record accurate effective duration: inpaint auto-aligns to the canvas frame
    # count, storyboards sum every shot's frames/seconds.
    meta_frames = int(eff.get("frames") or frames) if submode == "inpaint" else frames
    meta_seconds = float(req.seconds)
    if submode == "inpaint":
        final_inp_meta = probe_media_file(out_path)
        probed_f = int(final_inp_meta.get("nb_frames") or 0)
        probed_d = float(final_inp_meta.get("duration") or 0.0)
        if probed_f > 0:
            meta_frames = probed_f
        elif inpaint_trim_target > 0:
            meta_frames = inpaint_trim_target
        if probed_d > 0:
            meta_seconds = round(probed_d, 2)
        elif meta_frames > 0:
            meta_seconds = round(meta_frames / 24.0, 2)
    meta_extra: dict[str, Any] = {}
    if submode == "shots" and norm_shots:
        total_sec = 0.0
        total_frames = 0
        for sh in norm_shots:
            if sh.get("frames"):
                total_frames += int(sh["frames"])
                total_sec += int(sh["frames"]) / 24.0
            else:
                sh_sec = float(sh.get("seconds") or 0.0)
                total_sec += sh_sec
                total_frames += seconds_to_h3_frames(sh_sec)
        meta_frames = total_frames
        meta_seconds = round(total_sec, 2)
        split_clips: list[dict[str, Any]] = []
        if bool(getattr(req, "shots_split_export", False)) and len(norm_shots) >= 2:
            split_clips = _split_storyboard_video_by_shots(
                out_path,
                norm_shots,
                find_tool("ffmpeg"),
                {"checkpoint": effective_ckpt, "lora": effective_lora, "size": actual_size},
            )
        meta_extra = {
            "shots_count": len(norm_shots),
            "shots_total_seconds": round(total_sec, 2),
            "shots_total_frames": total_frames,
            "shots_prompts": [str(sh.get("prompt") or "") for sh in norm_shots],
            "prompt": " || ".join(str(sh.get("prompt") or "") for sh in norm_shots),
            **({"split_clips": split_clips} if split_clips else {}),
        }
    _write_output_meta(out_path, {
        "kind": "video",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": effective_ckpt,
        "lora": effective_lora,
        "size": actual_size,
        "base_size": target_size,
        "upscaler": str(eff.get("upscaler") or ""),
        "upscaler_family": str(eff.get("upscaler_family") or ""),
        "latent_upscaler": str(eff.get("latent_upscaler") or ""),
        "controlnet": str(eff.get("controlnet") or ""),
        "dials": list(eff.get("dials") or []),
        "seconds": meta_seconds,
        "frames": meta_frames,
        "seed": actual_seed,
        "requested_seed": orig_seed,
        "prompt": req.prompt.strip(),
        "params": {**req.model_dump(), "seed": orig_seed},
        **meta_extra,
    })
    res_vid: dict[str, Any] = {
        "kind": "video",
        "path": str(out_path),
        "url": out_url,
        "name": out_path.name,
        "rel": out_rel,
        "output_rel": out_rel,
        "size": actual_size,
        "seconds": meta_seconds if submode == "inpaint" else req.seconds,
        "seed": actual_seed,
    }
    if meta_extra.get("split_clips"):
        res_vid["split_clips"] = meta_extra["split_clips"]
    _record_last_run(
        "video",
        checkpoint=effective_ckpt,
        lora=effective_lora,
        size=actual_size,
        frames=meta_frames,
        duration=meta_seconds,
        quant=str(cfg.get("text_quant") or ""),
        shots=len(norm_shots) if submode == "shots" else 1,
        name=out_path.stem,
    )
    return res_vid


def _worker_gen_swap(
    req: SwapGenReq,
    cfg: dict[str, Any],
    doc: dict[str, Any],
    requested_seed: int | None = None,
) -> dict[str, Any]:
    doc = _refresh_doc_if_queued_stale(cfg, doc)
    raw_req_seed = int(req.seed if req.seed is not None else -1)
    orig_seed = raw_req_seed if requested_seed is None else int(requested_seed)
    actual_seed = _resolve_runtime_seed(raw_req_seed)
    run_req = req.model_copy(update={"seed": actual_seed}) if actual_seed != raw_req_seed else req

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未检测到 FFmpeg，请先在顶部『模型管家』一键配置 FFmpeg。")

    role_raw = (req.role_image or "").strip()
    role_p = Path(role_raw) if role_raw else None
    guide_p = Path(req.guide_video.strip())
    scan_rm_pre = scan_models_directory(
        Path(cfg["models_dir"]) if cfg.get("models_dir") else None,
        gpu_cc=int(doc.get("gpu_cc") or 0),
        extra_roots=_fallback_model_roots(cfg, doc),
        tela_version=str(doc.get("tela_version") or ""),
    ) if cfg.get("models_dir") else {}
    has_visual_refmod = any(
        rm.get("has_visual")
        for rm in _parse_refmod_entries(req.refmods, scan_refmods=scan_rm_pre.get("available_refmods"))
    )
    if role_raw:
        if not role_p or not role_p.is_file():
            raise RuntimeError(f"找不到角色参考图：{role_raw}")
    elif not has_visual_refmod:
        raise RuntimeError("请上传角色参考图（或在 v0.5.1+ 中挂载视觉 RefMod 模块）。")
    if not guide_p.is_file():
        raise RuntimeError(f"找不到原动作视频：{guide_p}")

    meta = probe_media_file(guide_p)
    if (req.aspect or "").strip().lower() == "custom":
        target_size = resolve_video_size("custom", req.mp, req.size)
    elif req.aspect and req.aspect != "auto":
        target_size = resolve_video_size(req.aspect, req.mp, meta["suggested_size"])
    elif req.size and req.size != "auto" and "x" in req.size:
        ws, hs = req.size.split("x", 1)
        target_size = f"{align32(int(ws))}x{align32(int(hs))}"
    else:
        target_size = resolve_video_size(meta["suggested_aspect"], req.mp or "0.98", meta["suggested_size"])
    tw, th = [int(x) for x in target_size.split("x")]

    # Pre-flight validation BEFORE spending time on FFmpeg preprocessing!
    if req.duration_mode == "preview_5s":
        raw_est_f = min(124, max(5, int(meta.get("nb_frames") or round(float(meta.get("duration") or 5.0) * 24.0))))
        est_grid_f, _ = _calc_h3_tail_pad_frames(raw_est_f)
        est_dur = max(5.17, round(est_grid_f / 24.0, 2))
    else:
        raw_est_f = int(meta.get("nb_frames") or round(float(meta.get("duration") or 15.0) * 24.0))
        est_grid_f, _ = _calc_h3_tail_pad_frames(raw_est_f) if raw_est_f >= 5 else (0, 0)
        est_dur = round(est_grid_f / 24.0, 2) if est_grid_f > 0 else float(meta.get("duration") or 15.0)
    pre_plan = compile_swap_plan(run_req, cfg, doc, target_size=target_size, clip_dur=est_dur, is_preview=False)
    if pre_plan["has_errors"]:
        _raise_if_plan_blocked(pre_plan)

    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    stem = f"swap_{ts}_{'5s' if req.duration_mode == 'preview_5s' else 'full'}"
    swap_root = OUTPUT_DIR / "swaps"
    out_path = resolve_out_path(swap_root, req.out_name, f"{stem}.mp4", ".mp4")
    out_rel = out_path.resolve().relative_to(swap_root.resolve()).as_posix()
    out_url = outputs_url(out_path, OUTPUT_DIR) or f"/outputs/swaps/{out_rel}"
    orig_ref_path = out_path.with_name(f"{out_path.stem}_orig_ref.mp4")
    orig_url = outputs_url(orig_ref_path, OUTPUT_DIR)
    guide_input_path = _safe_tela_io_dir() / f"guide_{ts}_{uuid.uuid4().hex[:6]}_in.mp4"

    in_time_args: list[str] = []
    out_time_args: list[str] = []
    if req.duration_mode == "preview_5s":
        start_s = max(0.0, float(req.start_sec))
        src_dur = float(meta.get("duration") or 0.0)
        if src_dur > 0:
            if src_dur <= 5.5:
                if start_s > 0.0:
                    TASKS.log(f"原视频总长 {src_dur:.2f}s，已自动从 0.0s 起完整取段（忽略起始秒 {start_s:.1f}s）。")
                start_s = 0.0
            elif start_s + 5.17 > src_dur:
                clamped_s = max(0.0, round(src_dur - 5.20, 2))
                TASKS.log(f"起始秒 {start_s:.1f}s 剩余时长不足 5 秒，已自动前移至 {clamped_s:.2f}s。")
                start_s = clamped_s
        if start_s > 0:
            in_time_args = ["-ss", f"{start_s:.2f}"]
        out_time_args = ["-frames:v", "124", "-t", "5.18"]

    crop_fit = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1"

    TASKS.log("第 1/2 步：正在使用 FFmpeg 无变形居中裁切并对齐 24fps 帧率...")
    rc_orig = TASKS.run_cmd([
        ffmpeg, "-y", *in_time_args, "-i", str(guide_p),
        "-r", "24", "-vf", crop_fit, *out_time_args,
        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        str(orig_ref_path),
    ])
    if rc_orig != 0 or not orig_ref_path.is_file():
        raise RuntimeError("FFmpeg 预处理原视频失败。")

    # From here on, orig_ref_path / guide_input_path are temp artifacts owned by this
    # worker: on ANY failure (blur step, plan validation, tela run) unlink them so no
    # orphaned .mp4 lingers under outputs/swaps or the tela io cache. On success
    # orig_ref_path survives because it is served as the comparison `orig_url`.
    orig_frames = 0
    pad_frames = 0
    try:
        orig_meta = probe_media_file(orig_ref_path)
        orig_frames = int(orig_meta.get("nb_frames") or 0)
        if orig_frames <= 0 and float(orig_meta.get("duration") or 0.0) > 0:
            orig_frames = int(round(float(orig_meta["duration"]) * 24.0))
        grid_frames, pad_frames = _calc_h3_tail_pad_frames(orig_frames)
        orig_has_audio = bool(orig_meta.get("has_audio"))

        if req.blur_mode == "none":
            if pad_frames > 0:
                TASKS.log(
                    f"原片段 {orig_frames} 帧 ({orig_frames / 24.0:.2f}s) 不足 17k+5 网格，已临时尾帧补齐 +{pad_frames} 帧至 {grid_frames} 帧防引擎截短，渲染后将裁回精确 {orig_frames} 帧。"
                )
                if not _pad_video_tail_frames(
                    ffmpeg,
                    orig_ref_path,
                    guide_input_path,
                    orig_frames=orig_frames,
                    pad_frames=pad_frames,
                    has_audio=orig_has_audio,
                    crf=18,
                ):
                    raise RuntimeError("FFmpeg 尾帧补齐预处理原视频失败。")
            else:
                shutil.copy2(str(orig_ref_path), str(guide_input_path))
        else:
            if req.blur_mode == "full_body":
                blur_vf = "split[main][tmp];[tmp]crop=iw*0.68:ih*0.76:iw*0.16:ih*0.10,avgblur=22[blur];[main][blur]overlay=W*0.16:H*0.10"
            else:
                blur_vf = "split[main][tmp];[tmp]crop=iw*0.56:ih*0.42:iw*0.22:ih*0.08,avgblur=26[blur];[main][blur]overlay=W*0.22:H*0.08"
            if pad_frames > 0:
                TASKS.log(
                    f"原片段 {orig_frames} 帧 ({orig_frames / 24.0:.2f}s) 不足 17k+5 网格，已临时尾帧补齐 +{pad_frames} 帧至 {grid_frames} 帧防引擎截短，渲染后将裁回精确 {orig_frames} 帧。"
                )
                if not _pad_video_tail_frames(
                    ffmpeg,
                    orig_ref_path,
                    guide_input_path,
                    orig_frames=orig_frames,
                    pad_frames=pad_frames,
                    has_audio=orig_has_audio,
                    vf_prefix=blur_vf,
                    crf=18,
                ):
                    raise RuntimeError("FFmpeg 模糊预处理原视频失败。")
            else:
                rc_ff = TASKS.run_cmd([
                    ffmpeg, "-y", "-i", str(orig_ref_path),
                    "-r", "24", "-vf", blur_vf,
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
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
        is_viggle_edit = (req.swap_engine or "ref2va").strip().lower() == "viggle_edit"
        if custom_prompt.strip():
            final_prompt = custom_prompt.strip()
        elif is_viggle_edit:
            final_prompt = (req.role_desc or req.target_desc or "Edit the video according to the reference keyframes.").strip()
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

        clip_dur = float(in_meta.get("duration") or (5.17 if req.duration_mode == "preview_5s" else 15.0))
        pfile = _write_utf8_prompt_file("swap", final_prompt)
        neg_arg = ""
        if float(req.cfg or 1.0) > 1.0 and req.prompt_neg.strip():
            neg_file = _write_utf8_prompt_file("swap_neg", req.prompt_neg)
            neg_arg = f"@{neg_file}"

        tela_out_path, is_staged = _prepare_render_out_path(out_path)
        plan = compile_swap_plan(
            run_req,
            cfg,
            doc,
            target_size=target_size,
            clip_dur=clip_dur,
            final_audio=final_audio,
            guide_input_path_str=str(guide_input_path),
            out_path_str=str(tela_out_path),
            prompt_arg=f"@{pfile}",
            neg_prompt_arg=neg_arg,
            is_preview=False,
        )
        _raise_if_plan_blocked(plan)

        eff = plan["effective"]
        final_ckpt = eff["checkpoint"]
        final_lora = eff["lora"]
        if eff["guide_mp"]:
            TASKS.log(f"参考视频精细度：guide_megapixels={eff['guide_mp']} (默认 0.23)")
        if eff["use_window"]:
            TASKS.log(f"▶ 启用长视频分窗换人 (时长={clip_dur:.1f}s, 窗口={eff['window_frames']}帧, 重叠={eff['window_overlap']}帧)")

        eng_tag = "Viggle 视频编辑" if is_viggle_edit else ("Viggle 换人" if (req.swap_engine or "").strip().lower() == "viggle_swap" else "Tela 角色替换")
        TASKS.log(f"第 2/2 步：启动 {eng_tag} ({target_size}, 片段={clip_dur:.1f}s) ...")
        TASKS.log(f"实际随机种子：{actual_seed}" if orig_seed < 0 else f"固定种子：{actual_seed}")
        post_upscale_cmd_sw = plan.get("post_upscale_cmd") or []
        stage2_tmp_sw = Path(plan["stage2_tmp_path"]) if (post_upscale_cmd_sw and plan.get("stage2_tmp_path")) else None
        rc = -1
        try:
            runtime_env = _tela_runtime_env(cfg)
            if post_upscale_cmd_sw and stage2_tmp_sw is not None:
                TASKS.log(f"▶ [阶段 1/2] 正在执行换人一采 + 潜空间二采 (SelfLift → {eff.get('stage2_size', '')}) ...")
                rc = TASKS.run_cmd(plan["cmd"], env=runtime_env, capture_tela_hud=True)
                if rc == 0 and stage2_tmp_sw.is_file():
                    TASKS.log(f"▶ [阶段 2/2] 二采完成（显存已释放），接力执行像素后处理超分 (→ {eff.get('final_size', '')}) ...")
                    rc = TASKS.run_cmd(post_upscale_cmd_sw, env=runtime_env, capture_tela_hud=True)
            else:
                rc = TASKS.run_cmd(plan["cmd"], env=runtime_env, capture_tela_hud=True)
            if rc == 0:
                _finalize_render_out_path(tela_out_path, out_path, is_staged)
        finally:
            if stage2_tmp_sw is not None:
                stage2_tmp_sw.unlink(missing_ok=True)
            if is_staged:
                tela_out_path.unlink(missing_ok=True)
            guide_input_path.unlink(missing_ok=True)
        if rc != 0 or not out_path.is_file():
            raise RuntimeError(f"换人渲染失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")
    except BaseException:
        orig_ref_path.unlink(missing_ok=True)
        guide_input_path.unlink(missing_ok=True)
        raise

    if pad_frames > 0 and orig_frames > 0:
        raw_out_meta = probe_media_file(out_path)
        raw_out_frames = int(raw_out_meta.get("nb_frames") or 0)
        if raw_out_frames <= 0 and float(raw_out_meta.get("duration") or 0.0) > 0:
            raw_out_frames = int(round(float(raw_out_meta["duration"]) * 24.0))
        if raw_out_frames > orig_frames:
            if _trim_video_to_exact_frames(
                ffmpeg,
                out_path,
                orig_frames,
                crf=int(req.crf if req.crf is not None else 16),
                pix_fmt=req.pix_fmt,
            ):
                TASKS.log(
                    f"已裁去临时补齐的 {raw_out_frames - orig_frames} 帧尾帧，成片精确对齐原片段 {orig_frames} 帧 ({orig_frames / 24.0:.2f}s)。"
                )

    final_meta = probe_media_file(out_path)
    final_frames = int(final_meta.get("nb_frames") or 0)
    if final_frames <= 0 and float(final_meta.get("duration") or 0.0) > 0:
        final_frames = int(round(float(final_meta["duration"]) * 24.0))
    if final_frames <= 0:
        final_frames = orig_frames if orig_frames > 0 else int(round(clip_dur * 24.0))
    final_dur = float(final_meta.get("duration") or 0.0)
    if final_dur <= 0:
        final_dur = (orig_frames / 24.0) if orig_frames > 0 else clip_dur

    actual_size = _resolve_actual_output_size(
        out_path,
        target_size,
        str(eff.get("upscaler") or ""),
        float(getattr(req, "upscaler_scale", 2.0) or 2.0),
        str(eff.get("upscaler_family") or ""),
        latent_upscaler_spec=str(eff.get("latent_upscaler") or ""),
        latent_scale=float(eff.get("latent_upscaler_scale") or 2.0),
    )
    _write_output_meta(out_path, {
        "kind": "swap",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "checkpoint": final_ckpt,
        "lora": final_lora,
        "size": actual_size,
        "base_size": target_size,
        "upscaler": str(eff.get("upscaler") or ""),
        "upscaler_family": str(eff.get("upscaler_family") or ""),
        "latent_upscaler": str(eff.get("latent_upscaler") or ""),
        "controlnet": str(eff.get("controlnet") or ""),
        "dials": list(eff.get("dials") or []),
        "duration": round(final_dur, 2),
        "frames": final_frames,
        "seed": actual_seed,
        "requested_seed": orig_seed,
        "prompt": final_prompt,
        "params": {**req.model_dump(), "seed": orig_seed},
    })
    _record_last_run(
        "swap",
        checkpoint=final_ckpt,
        lora=final_lora,
        size=actual_size,
        frames=final_frames,
        duration=round(final_dur, 2),
        quant=str(cfg.get("text_quant") or ""),
        name=out_path.stem,
    )
    return {
        "kind": "swap",
        "path": str(out_path),
        "url": out_url,
        "orig_url": orig_url if orig_ref_path.is_file() else "",
        "name": out_path.name,
        "rel": out_rel,
        "output_rel": out_rel,
        "size": actual_size,
        "seed": actual_seed,
    }


def _worker_gen_upscale(
    req: UpscaleReq,
    cfg: dict[str, Any],
    doc: dict[str, Any],
    requested_seed: int | None = None,
) -> dict[str, Any]:
    doc = _refresh_doc_if_queued_stale(cfg, doc)
    raw_req_seed = int(req.seed if req.seed is not None else -1)
    orig_seed = raw_req_seed if requested_seed is None else int(requested_seed)
    actual_seed = _resolve_runtime_seed(raw_req_seed)
    run_req = req.model_copy(update={"seed": actual_seed}) if actual_seed != raw_req_seed else req

    in_p = Path((req.input_path or "").strip())
    if not in_p.is_file():
        raise RuntimeError(f"找不到输入文件：{req.input_path}")
    is_vid = _is_video_path(str(in_p))
    ext = ".mp4" if is_vid else ".png"
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    is_relay = "relay" in (req.upscaler or "").lower()
    eng_tag = "relayvsr" if is_relay else "seedvr2"
    auto_name = f"up_{eng_tag}_{ts}_{float(req.scale or 2.0):g}x{ext}"
    up_root = OUTPUT_DIR / "upscales"
    out_path = resolve_out_path(up_root, req.out_name, auto_name, ext)
    out_rel = out_path.resolve().relative_to(up_root.resolve()).as_posix()
    out_url = outputs_url(out_path, OUTPUT_DIR) or f"/outputs/upscales/{out_rel}"

    tela_out_path, is_staged = _prepare_render_out_path(out_path)
    plan = compile_upscale_plan(run_req, cfg, doc, out_path_str=str(tela_out_path), is_preview=False)
    _raise_if_plan_blocked(plan)

    eff = plan["effective"]
    TASKS.log(f"执行高清超分 ({eff['upscaler_family'] or req.upscaler}, {float(req.scale or 2.0):g}×, 输入={in_p.name}) ...")
    if not is_relay:
        TASKS.log(f"实际随机种子：{actual_seed}" if orig_seed < 0 else f"固定种子：{actual_seed}")
    rc = -1
    try:
        rc = TASKS.run_cmd(plan["cmd"], env=_tela_runtime_env(cfg), capture_tela_hud=True)
        if rc == 0:
            _finalize_render_out_path(tela_out_path, out_path, is_staged)
    finally:
        if is_staged:
            tela_out_path.unlink(missing_ok=True)
    if rc != 0 or not out_path.is_file():
        raise RuntimeError(f"高清超分失败：{TASKS.last_tela_error() or '请点击上方日志查看详情'}")

    out_size = ""
    if is_vid:
        ometa = probe_media_file(out_path)
        if ometa.get("width") and ometa.get("height"):
            out_size = f"{ometa['width']}x{ometa['height']}"
    else:
        iw, ih, _ = _probe_image_dimensions(out_path)
        if iw > 0 and ih > 0:
            out_size = f"{iw}x{ih}"

    _write_output_meta(out_path, {
        "kind": "upscale",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "upscaler": eff["upscaler"],
        "upscaler_family": eff["upscaler_family"],
        "scale": float(req.scale or 2.0),
        "size": out_size,
        "seed": actual_seed,
        "requested_seed": orig_seed,
        "params": {**req.model_dump(), "seed": orig_seed},
    })
    return {
        "kind": "upscale",
        "path": str(out_path),
        "url": out_url,
        "name": out_path.name,
        "rel": out_rel,
        "output_rel": out_rel,
        "size": out_size,
        "seed": actual_seed,
    }


# ==============================================================================
# Batch Queue, Persisted History, Last-Frame Extraction & Hardened LAN MCP
# ==============================================================================
def _get_doc_for_enqueue(cfg: dict[str, Any]) -> dict[str, Any]:
    mdir = cfg.get("models_dir", "")
    if QUEUE_CTRL.is_any_busy() or TASKS.running:
        doc = dict(get_cached_doctor(mdir, max_age=30.0))
        doc["_stale_while_busy"] = True
        return doc
    return run_tela_doctor(mdir)


def _render_task_base_title(kind: str, req: Any) -> str:
    if kind == "image":
        if (getattr(req, "image_submode", "standard") or "standard").strip().lower() == "inpaint":
            return "局部重绘 / FaceFix 图像"
        return "生成超清图像"
    if kind == "upscale":
        eng = "RelayVSR" if "relay" in str(getattr(req, "upscaler", "")).lower() else "SeedVR2"
        sc = float(getattr(req, "scale", 2.0) or 2.0)
        return f"高清超分 ({eng} {sc:g}×)"
    if kind == "video":
        vsub = (getattr(req, "video_submode", "standard") or "standard").strip().lower()
        if vsub == "shots":
            return f"多镜头故事板连拍 ({len(getattr(req, 'shots', None) or [])}镜)"
        if vsub == "inpaint":
            return f"视频局部重绘 ({req.seconds:g}秒)"
        frames = seconds_to_h3_frames(req.seconds)
        return f"生成 {req.seconds:g} 秒 ({frames}帧) 有声视频"
    eng = (getattr(req, "swap_engine", "ref2va") or "ref2va").strip().lower()
    prefix = "Viggle 视频编辑" if eng == "viggle_edit" else ("Viggle 换人" if eng == "viggle_swap" else "视频换人")
    return f"{prefix} (5秒试片)" if getattr(req, "duration_mode", "preview_5s") == "preview_5s" else f"{prefix} (全长输出)"


def _enqueue_render_batch(
    kind: str,
    req: ImageGenReq | VideoGenReq | SwapGenReq | UpscaleReq,
    cfg: dict[str, Any],
    doc: dict[str, Any],
    source: str = "webui",
) -> dict[str, Any]:
    worker_map = {
        "image": _worker_gen_image,
        "video": _worker_gen_video,
        "swap": _worker_gen_swap,
        "upscale": _worker_gen_upscale,
    }
    worker_fn = worker_map[kind]
    if source == "webui":
        readiness = _preview_render_plan(PreviewCmdReq(task=kind, params=req.model_dump()), cfg, doc)["readiness"]
        if not readiness["ready"]:
            raise HTTPException(status_code=400, detail="；".join(readiness["reasons"]))
    orig_requested_seed = int(req.seed if req.seed is not None else -1)
    seeds = expand_batch_seeds(orig_requested_seed, int(req.batch_count or 1), str(req.batch_seed_mode or "random"))
    total = len(seeds)
    batch_group = uuid.uuid4().hex[:8] if total > 1 else ""
    base_title = _render_task_base_title(kind, req)
    prompt_preview = (
        getattr(req, "prompt", "")
        or getattr(req, "custom_prompt", "")
        or getattr(req, "role_desc", "")
        or (Path(str(getattr(req, "input_path", "") or "")).name if kind == "upscale" else "")
        or ""
    ).strip()

    batch_specs: list[dict[str, Any]] = []
    used_seeds: set[int] = set()
    for idx, seed_val in enumerate(seeds, 1):
        actual_seed = _resolve_runtime_seed(seed_val, avoid=used_seeds)
        used_seeds.add(actual_seed)
        item_req = req.model_copy(
            deep=True,
            update={
                "seed": actual_seed,
                "batch_count": 1,
                "batch_seed_mode": req.batch_seed_mode,
            },
        )
        reuse_params = {**item_req.model_dump(mode="json"), "seed": orig_requested_seed}
        title = base_title
        if total > 1:
            seed_tag = f"seed={actual_seed}"
            title = f"{base_title} [{idx}/{total} · {seed_tag}]"
        batch_specs.append({
            "kind": kind,
            "title": title,
            "target_fn": worker_fn,
            "target_args": (item_req, cfg, doc, orig_requested_seed),
            "params": reuse_params,
            "prompt": prompt_preview,
            "out_name": str(item_req.out_name or ""),
            "seed": actual_seed,
            "seed_mode": str(req.batch_seed_mode or "random"),
            "batch_group": batch_group,
            "batch_index": idx,
            "batch_total": total,
        })

    try:
        queued_tasks = QUEUE_CTRL.enqueue_render_batch(batch_specs, source=source)
    except RuntimeError as exc:
        if source == "webui":
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raise

    return {
        "ok": True,
        "queued": len(queued_tasks),
        "tasks": queued_tasks,
        "queue": QUEUE_CTRL.snapshot(),
    }


@app.post("/api/generate/image")
def api_gen_image(req: ImageGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    record_session_prompt("image", req.prompt)
    doc = _get_doc_for_enqueue(cfg)
    return _enqueue_render_batch("image", req, cfg, doc, source="webui")


@app.post("/api/generate/video")
def api_gen_video(req: VideoGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    record_session_prompt("video", req.prompt)
    doc = _get_doc_for_enqueue(cfg)
    return _enqueue_render_batch("video", req, cfg, doc, source="webui")


@app.post("/api/generate/swap")
def api_gen_swap(req: SwapGenReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    if (req.custom_prompt or "").strip():
        record_session_prompt("swap", req.custom_prompt)
    doc = _get_doc_for_enqueue(cfg)
    return _enqueue_render_batch("swap", req, cfg, doc, source="webui")


@app.post("/api/generate/upscale")
def api_gen_upscale(req: UpscaleReq) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    doc = _get_doc_for_enqueue(cfg)
    return _enqueue_render_batch("upscale", req, cfg, doc, source="webui")


@app.post("/api/extract-last-frame")
def api_extract_last_frame(req: ExtractLastFrameReq) -> dict[str, Any]:
    ffmpeg_bin = find_tool("ffmpeg")
    if not ffmpeg_bin:
        raise HTTPException(status_code=400, detail="未检测到 FFmpeg，请先在顶部『模型管家』一键配置 FFmpeg。")
    rel_target = (req.rel or req.name or "").strip()
    try:
        return extract_video_last_frame(
            OUTPUT_DIR,
            UPLOAD_DIR,
            req.kind,
            rel_target,
            ffmpeg_bin=ffmpeg_bin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/storyboard/concat")
def api_storyboard_concat(req: StoryboardConcatReq) -> dict[str, Any]:
    clips_raw = [str(c or "").strip() for c in (req.clips or []) if str(c or "").strip()]
    if len(clips_raw) < 2:
        raise HTTPException(status_code=400, detail="请至少选择 2 个已生成的分镜视频再进行拼接")
    ffmpeg_bin = find_tool("ffmpeg")
    if not ffmpeg_bin:
        raise HTTPException(status_code=400, detail="未检测到 FFmpeg，请先在顶部『模型管家』一键配置 FFmpeg。")

    resolved_clips: list[Path] = []
    for raw_c in clips_raw:
        p = _ensure_upload_path(raw_c)
        if p.suffix.lower() not in _VIDEO_EXTS:
            raise HTTPException(status_code=400, detail=f"仅支持拼接视频文件：{p.name}")
        resolved_clips.append(p)

    vid_root = OUTPUT_DIR / "videos"
    ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
    out_path = resolve_out_path(vid_root, req.out_name, f"storyboard_concat_{ts}.mp4", ".mp4")
    out_rel = out_path.resolve().relative_to(vid_root.resolve()).as_posix()
    out_url = outputs_url(out_path, OUTPUT_DIR) or f"/outputs/videos/{out_rel}"

    concat_list = _safe_tela_io_dir() / f"concat_{ts}_{uuid.uuid4().hex[:6]}.txt"
    lines = []
    for cp in resolved_clips:
        escaped = str(cp.resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        used_reencode = bool(req.reencode)
        ok = False
        err_msg = ""
        if not req.reencode:
            copy_cmd = [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
            proc = subprocess.run(
                copy_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=180,
                creationflags=creationflags,
            )
            ok = proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0
            if not ok:
                out_path.unlink(missing_ok=True)
                err_msg = _decode_text_bytes(proc.stderr or b"").strip()

        if not ok:
            used_reencode = True
            enc_cmd = [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
            proc2 = subprocess.run(
                enc_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=300,
                creationflags=creationflags,
            )
            ok = proc2.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0
            if not ok:
                out_path.unlink(missing_ok=True)
                err2 = _decode_text_bytes(proc2.stderr or b"").strip()
                raise HTTPException(
                    status_code=500,
                    detail=f"分镜拼接失败：{(err2 or err_msg or f'exit {proc2.returncode}')[:200]}",
                )
    finally:
        concat_list.unlink(missing_ok=True)

    meta_probe = probe_media_file(out_path)
    sz_str = f"{meta_probe['width']}x{meta_probe['height']}" if (meta_probe.get("width") and meta_probe.get("height")) else ""
    _write_output_meta(out_path, {
        "kind": "video",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "storyboard_concat": True,
        "reencoded": used_reencode,
        "source_clips": [p.name for p in resolved_clips],
        "size": sz_str,
        "seconds": float(meta_probe.get("duration") or 0.0),
    })
    return {
        "ok": True,
        "kind": "video",
        "path": str(out_path),
        "url": out_url,
        "name": out_path.name,
        "rel": out_rel,
        "output_rel": out_rel,
        "size": sz_str,
        "seconds": float(meta_probe.get("duration") or 0.0),
        "clip_count": len(resolved_clips),
        "reencoded": used_reencode,
    }


@app.get("/api/queue")
def api_get_queue() -> dict[str, Any]:
    return QUEUE_CTRL.snapshot()


@app.post("/api/queue/pause")
def api_queue_pause(req: QueuePauseReq) -> dict[str, Any]:
    paused = QUEUE_CTRL.set_paused(bool(req.paused))
    return {"ok": True, "paused": paused, "queue": QUEUE_CTRL.snapshot()}


@app.post("/api/queue/{task_id}/reorder")
def api_queue_reorder(task_id: str, req: QueueReorderReq) -> dict[str, Any]:
    moved = QUEUE_CTRL.reorder_pending(task_id, req.direction)
    return {"ok": moved, "queue": QUEUE_CTRL.snapshot()}


@app.delete("/api/queue/{task_id}")
def api_queue_remove(task_id: str) -> dict[str, Any]:
    snap = QUEUE_CTRL.snapshot()
    active = snap.get("active")
    if active and active.get("id") == task_id:
        TASKS.cancel()
        return {"ok": True, "action": "canceling_active", "queue": QUEUE_CTRL.snapshot()}
    removed = QUEUE_CTRL.remove_pending(task_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="队列中找不到指定任务")
    return {"ok": True, "action": "removed_pending", "task": removed, "queue": QUEUE_CTRL.snapshot()}


@app.post("/api/queue/clear")
def api_queue_clear() -> dict[str, Any]:
    cleared = QUEUE_CTRL.clear_pending()
    return {"ok": True, "cleared": cleared, "queue": QUEUE_CTRL.snapshot()}


@app.get("/api/history")
def api_get_history(kind: str = "", status: str = "", search: str = "", limit: int = 200) -> dict[str, Any]:
    items = TASK_HISTORY.list_items(kind=kind, status=status, search=search, limit=min(max(1, limit), 500))
    return {"items": items, "total": TASK_HISTORY.count()}


@app.get("/api/history/{task_id}")
def api_get_history_detail(task_id: str) -> dict[str, Any]:
    item = QUEUE_CTRL.get_task(task_id, sanitize_paths=False)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到指定任务记录")
    return {"ok": True, "task": item}


@app.post("/api/history/{task_id}/rerun")
def api_history_rerun(task_id: str) -> dict[str, Any]:
    item = QUEUE_CTRL.get_task(task_id, sanitize_paths=False)
    if item is None:
        raise HTTPException(status_code=404, detail="找不到指定任务记录")
    kind = str(item.get("kind") or "").strip().lower()
    raw_params = item.get("params")
    if kind not in ("image", "video", "swap", "upscale") or not isinstance(raw_params, dict):
        raise HTTPException(status_code=400, detail="该历史记录缺少可重跑参数")
    cfg = load_config()
    if not cfg.get("models_dir"):
        raise HTTPException(status_code=400, detail="请先配置模型目录")
    doc = _get_doc_for_enqueue(cfg)
    if kind == "image":
        req_obj: ImageGenReq | VideoGenReq | SwapGenReq | UpscaleReq = ImageGenReq(
            **{k: v for k, v in raw_params.items() if k in ImageGenReq.model_fields}
        )
    elif kind == "video":
        req_obj = VideoGenReq(**{k: v for k, v in raw_params.items() if k in VideoGenReq.model_fields})
    elif kind == "upscale":
        req_obj = UpscaleReq(**{k: v for k, v in raw_params.items() if k in UpscaleReq.model_fields})
    else:
        req_obj = SwapGenReq(**{k: v for k, v in raw_params.items() if k in SwapGenReq.model_fields})
    return _enqueue_render_batch(kind, req_obj, cfg, doc, source="webui")


@app.delete("/api/history/{task_id}")
def api_history_delete_one(task_id: str) -> dict[str, Any]:
    deleted = TASK_HISTORY.delete_one(task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到指定任务记录")
    return {"ok": True, "total": TASK_HISTORY.count()}


@app.post("/api/history/delete-many")
def api_history_delete_many(req: TaskIdsReq) -> dict[str, Any]:
    removed = TASK_HISTORY.delete_many(req.ids)
    return {"ok": True, "deleted": removed, "total": TASK_HISTORY.count()}


@app.post("/api/history/clear")
def api_history_clear(req: TaskClearReq) -> dict[str, Any]:
    if not req.confirm:
        raise HTTPException(status_code=400, detail="清空历史任务需要二次确认")
    removed = TASK_HISTORY.clear()
    return {"ok": True, "cleared": removed, "total": 0}


def _build_mcp_bridge() -> McpBridge:
    def _resolve_id(mid: str) -> str:
        return str(resolve_opaque_media_id(mid, UPLOAD_DIR, OUTPUT_DIR))

    def _get_caps() -> dict[str, Any]:
        cfg = load_config()
        models_dir = cfg.get("models_dir", "")
        doc = get_cached_doctor(models_dir, max_age=10.0)
        scan = scan_models_directory(
            Path(models_dir) if models_dir else None,
            gpu_cc=doc.get("gpu_cc", 0),
            extra_roots=_fallback_model_roots(cfg, doc),
            tela_version=str(doc.get("tela_version") or ""),
        )
        q = QUEUE_CTRL.snapshot(sanitize_paths=True)
        return {
            "studio_version": STUDIO_VERSION,
            "gpu_name": doc.get("gpu_name", ""),
            "gpu_cc": doc.get("gpu_cc", 0),
            "vram_total_gb": doc.get("vram_total_gb", 0.0),
            "vram_free_gb": doc.get("vram_free_gb", 0.0),
            "tela_version": doc.get("tela_version", ""),
            "tela_caps": doc.get("tela_caps") or {},
            "ready_for_image": bool(scan.get("ready_for_image")),
            "ready_for_video": bool(scan.get("ready_for_video")),
            "ready_for_swap": bool(scan.get("ready_for_swap")),
            "ready_for_upscale": bool(scan.get("ready_for_upscale")),
            "ready_for_relayvsr": bool(scan.get("ready_for_relayvsr")),
            "ready_for_seedvr2_3b": bool(scan.get("ready_for_seedvr2_3b")),
            "ready_for_seedvr2_7b": bool(scan.get("ready_for_seedvr2_7b")),
            "has_h3_image_dit": bool(scan.get("has_h3_image_dit")),
            "has_viggle_remake_swap": bool(scan.get("has_viggle_remake_swap")),
            "has_viggle_remake_edit": bool(scan.get("has_viggle_remake_edit")),
            "checkpoints": [d.get("filename", "") for d in (scan.get("available_dit") or []) if d.get("filename")],
            "upscalers": [u.get("filename", "") for u in (scan.get("available_upscalers") or []) if u.get("filename")],
            "text_encoders": [t.get("filename", "") for t in (scan.get("available_text_encoders") or []) if t.get("filename")],
            "loras": [l.get("filename", "") for l in (scan.get("available_loras") or []) if l.get("filename")],
            "refmods": [r.get("name", "") for r in (scan.get("available_refmods") or []) if r.get("name")],
            "queue_active": q.get("active") is not None,
            "queue_pending_count": q.get("pending_count", 0),
            "queue_paused": bool(q.get("paused")),
        }

    def _submit_image(args: dict[str, Any]) -> dict[str, Any]:
        cfg = load_config()
        if not cfg.get("models_dir"):
            raise RuntimeError("请先在宿主机 Tela Studio 配置模型目录")
        doc = _get_doc_for_enqueue(cfg)
        refs = [_resolve_id(mid) for mid in (args.get("ref_media_ids") or [])[:9]]
        canvas_p = _resolve_id(str(args["canvas_media_id"])) if args.get("canvas_media_id") else ""
        mask_p = _resolve_id(str(args["mask_media_id"])) if args.get("mask_media_id") else ""
        req = ImageGenReq(
            image_submode="inpaint" if canvas_p or args.get("submode") == "inpaint" else "standard",
            prompt=str(args.get("prompt") or "").strip(),
            aspect=str(args.get("aspect") or "9:16"),
            megapixels=str(args.get("megapixels") or "4mp"),
            size=str(args.get("size") or ""),
            checkpoint=str(args.get("checkpoint") or "auto"),
            lora=str(args.get("lora") or "none"),
            lora_strength=float(args.get("lora_strength") if args.get("lora_strength") is not None else 1.0),
            steps=int(args.get("steps") or 0),
            cfg=float(args.get("cfg") if args.get("cfg") is not None else 1.0),
            seed=int(args.get("seed") if args.get("seed") is not None else -1),
            out_name=str(args.get("out_name") or ""),
            batch_count=int(args.get("count") or 1),
            batch_seed_mode=str(args.get("seed_mode") or "random"),
            ref_images=refs,
            canvas_path=canvas_p,
            mask_path=mask_p,
            mask_invert=bool(args.get("mask_invert", False)),
            mask_grow=int(args.get("mask_grow") or 0),
            mask_feather=int(args.get("mask_feather") or 0),
            denoise=float(args.get("denoise") if args.get("denoise") is not None else 0.75),
            diff_diffusion=str(args.get("diff_diffusion") or "auto"),
            facefix=bool(args.get("facefix", False)),
            color_match=str(args.get("color_match") or "off"),
            refmods=list(args.get("refmods") or []),
            gpu_limit=int(args["gpu_limit"]) if args.get("gpu_limit") is not None else None,
            extra_args="",
        )
        res = _enqueue_render_batch("image", req, cfg, doc, source="mcp")
        return {
            "ok": True,
            "queued": res["queued"],
            "task_ids": [t["id"] for t in res["tasks"]],
        }

    def _submit_video(args: dict[str, Any]) -> dict[str, Any]:
        cfg = load_config()
        if not cfg.get("models_dir"):
            raise RuntimeError("请先在宿主机 Tela Studio 配置模型目录")
        doc = _get_doc_for_enqueue(cfg)
        submode_raw = str(args.get("submode") or "single").strip().lower()
        submode = "standard" if submode_raw == "single" else submode_raw
        if submode not in ("standard", "multiref", "fl2va", "inpaint", "shots"):
            submode = "standard"
        single_p = _resolve_id(args["single_media_id"]) if args.get("single_media_id") else ""
        first_p = _resolve_id(args["first_media_id"]) if args.get("first_media_id") else ""
        last_p = _resolve_id(args["last_media_id"]) if args.get("last_media_id") else ""
        canvas_p = _resolve_id(str(args["canvas_media_id"])) if args.get("canvas_media_id") else ""
        mask_p = _resolve_id(str(args["mask_media_id"])) if args.get("mask_media_id") else ""
        ref_items = [_resolve_id(mid) for mid in (args.get("ref_media_ids") or [])[:26]]
        req = VideoGenReq(
            prompt=str(args.get("prompt") or "").strip(),
            video_submode=submode,
            aspect=str(args.get("aspect") or "16:9"),
            mp=str(args.get("megapixels") or "0.98"),
            size=str(args.get("size") or ""),
            seconds=float(args.get("seconds") if args.get("seconds") is not None else 5.0),
            checkpoint=str(args.get("checkpoint") or "auto"),
            lora=str(args.get("lora") or "auto"),
            lora_strength=float(args.get("lora_strength") if args.get("lora_strength") is not None else 1.0),
            steps=int(args.get("steps") or 0),
            cfg=float(args.get("cfg") if args.get("cfg") is not None else 1.0),
            seed=int(args.get("seed") if args.get("seed") is not None else -1),
            out_name=str(args.get("out_name") or ""),
            batch_count=int(args.get("count") or 1),
            batch_seed_mode=str(args.get("seed_mode") or "random"),
            ref_image=single_p,
            first_frame=first_p,
            last_frame=last_p,
            ref_items=ref_items,
            canvas_path=canvas_p,
            mask_path=mask_p,
            mask_invert=bool(args.get("mask_invert", False)),
            mask_grow=int(args.get("mask_grow") or 0),
            mask_feather=int(args.get("mask_feather") or 0),
            denoise=float(args.get("denoise") if args.get("denoise") is not None else 0.85),
            diff_diffusion=str(args.get("diff_diffusion") or "auto"),
            facefix=bool(args.get("facefix", False)),
            color_match=str(args.get("color_match") or "off"),
            refmods=list(args.get("refmods") or []),
            window_blend=str(args.get("window_blend") or "auto"),
            gpu_limit=int(args["gpu_limit"]) if args.get("gpu_limit") is not None else None,
            extra_args="",
        )
        res = _enqueue_render_batch("video", req, cfg, doc, source="mcp")
        return {
            "ok": True,
            "queued": res["queued"],
            "task_ids": [t["id"] for t in res["tasks"]],
        }

    def _submit_swap(args: dict[str, Any]) -> dict[str, Any]:
        cfg = load_config()
        if not cfg.get("models_dir"):
            raise RuntimeError("请先在宿主机 Tela Studio 配置模型目录")
        doc = _get_doc_for_enqueue(cfg)
        role_p = _resolve_id(str(args["role_media_id"])) if str(args.get("role_media_id") or "").strip() else ""
        vid_p = _resolve_id(str(args.get("video_media_id") or ""))
        extra_p = [_resolve_id(mid) for mid in (args.get("extra_media_ids") or [])[:6]]
        req = SwapGenReq(
            swap_engine=str(args.get("swap_engine") or "ref2va"),
            role_image=role_p,
            guide_video=vid_p,
            extra_ref_images=extra_p,
            refmods=list(args.get("refmods") or []),
            target_desc=str(args.get("target_desc") or ""),
            role_desc=str(args.get("role_desc") or ""),
            custom_prompt=str(args.get("custom_prompt") or ""),
            aspect=str(args.get("aspect") or "auto"),
            mp=str(args.get("megapixels") or "0.98"),
            size=str(args.get("size") or "auto"),
            duration_mode=str(args.get("duration_mode") or "preview_5s"),
            start_sec=float(args.get("start_sec") if args.get("start_sec") is not None else 0.0),
            seed=int(args.get("seed") if args.get("seed") is not None else -1),
            out_name=str(args.get("out_name") or ""),
            batch_count=int(args.get("count") or 1),
            batch_seed_mode=str(args.get("seed_mode") or "random"),
            pins=str(args.get("pins") or ""),
            keyframe_until=float(args.get("keyframe_until") if args.get("keyframe_until") is not None else 0.9),
            window_blend=str(args.get("window_blend") or "auto"),
            gpu_limit=int(args["gpu_limit"]) if args.get("gpu_limit") is not None else None,
            extra_args="",
        )
        res = _enqueue_render_batch("swap", req, cfg, doc, source="mcp")
        return {
            "ok": True,
            "queued": res["queued"],
            "task_ids": [t["id"] for t in res["tasks"]],
        }

    def _extract_last(kind: str, rel: str) -> dict[str, Any]:
        ffmpeg_bin = find_tool("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("宿主机未检测到 FFmpeg")
        res = extract_video_last_frame(OUTPUT_DIR, UPLOAD_DIR, kind, rel, ffmpeg_bin=ffmpeg_bin)
        return {
            "ok": True,
            "media_id": f"upload:{res['name']}",
            "name": res["name"],
            "width": res["width"],
            "height": res["height"],
        }

    def _get_status(task_id: str) -> dict[str, Any] | None:
        it = QUEUE_CTRL.get_task(task_id, sanitize_paths=True)
        if not it:
            return None
        kind = str(it.get("kind") or "")
        out_rel = str(it.get("output_rel") or it.get("output_name") or "")
        if it.get("status") == "done" and kind in KIND_TO_FOLDER and out_rel:
            it["output_id"] = f"{kind}:{out_rel}"
            it["artifact_path"] = f"/artifacts/{kind}/{out_rel}"
        return it

    def _cancel(task_id: str) -> dict[str, Any]:
        snap = QUEUE_CTRL.snapshot(sanitize_paths=True)
        active = snap.get("active")
        if active and active.get("id") == task_id:
            TASKS.cancel()
            return {"ok": True, "task_id": task_id, "action": "canceling_active"}
        removed = QUEUE_CTRL.remove_pending(task_id)
        if removed is not None:
            return {"ok": True, "task_id": task_id, "action": "removed_pending"}
        raise ValueError("队列中找不到指定任务")

    def _list_hist(kind: str, status: str, limit: int) -> list[dict[str, Any]]:
        raw = TASK_HISTORY.list_items(kind=kind, status=status, limit=min(max(1, limit), 100))
        sanitized: list[dict[str, Any]] = []
        for it in raw:
            pub = BatchQueueController.public_task(it, include_params=False, sanitize_paths=True)
            k = str(pub.get("kind") or "")
            out_rel = str(pub.get("output_rel") or pub.get("output_name") or "")
            if pub.get("status") == "done" and k in KIND_TO_FOLDER and out_rel:
                pub["output_id"] = f"{k}:{out_rel}"
                pub["artifact_path"] = f"/artifacts/{k}/{out_rel}"
            sanitized.append(pub)
        return sanitized

    return McpBridge(
        studio_version=STUDIO_VERSION,
        output_dir=OUTPUT_DIR,
        upload_dir=UPLOAD_DIR,
        get_capabilities=_get_caps,
        submit_image=_submit_image,
        submit_video=_submit_video,
        submit_swap=_submit_swap,
        extract_last_frame=_extract_last,
        list_queue=lambda: QUEUE_CTRL.snapshot(sanitize_paths=True),
        get_task_status=_get_status,
        cancel_task=_cancel,
        list_history=_list_hist,
    )


def _build_mcp_status(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    c = cfg if cfg is not None else load_config()
    st = MCP_SERVER.status()
    port = int(c.get("mcp_lan_port") or DEFAULT_MCP_PORT)
    token = str(c.get("mcp_lan_token") or "")
    enabled = bool(c.get("mcp_lan_enabled"))
    if not st["running"]:
        st["port"] = port
        local_url = f"http://127.0.0.1:{port}/mcp"
        lan_urls = [u.replace(f":{MCP_SERVER.status()['port']}/", f":{port}/") for u in st["lan_urls"]]
        st["local_url"] = local_url
        st["lan_urls"] = lan_urls
        primary_url = lan_urls[0] if lan_urls else local_url
        st["client_config_json"] = json.dumps(
            {
                "mcpServers": {
                    "tela-studio": {
                        "url": primary_url,
                        "headers": {"Authorization": f"Bearer {token or '<YOUR_MCP_TOKEN>'}"},
                    }
                }
            },
            ensure_ascii=False,
            indent=2,
        )
    return {
        **st,
        "enabled": enabled,
        "token": token,
        "has_token": bool(token),
    }


def _sync_mcp_server_from_config(cfg: dict[str, Any]) -> dict[str, Any]:
    enabled = bool(cfg.get("mcp_lan_enabled"))
    port = int(cfg.get("mcp_lan_port") or DEFAULT_MCP_PORT)
    if not enabled:
        MCP_SERVER.stop()
        return _build_mcp_status(cfg)
    token = str(cfg.get("mcp_lan_token") or "").strip()
    if not token:
        token = generate_mcp_token()
        cfg["mcp_lan_token"] = token
        save_config(cfg)
    res = MCP_SERVER.start(_build_mcp_bridge(), port, token)
    if not res.get("ok"):
        cfg["mcp_lan_enabled"] = False
        save_config(cfg)
    return _build_mcp_status(cfg)


@app.get("/api/mcp/status")
def api_mcp_status() -> dict[str, Any]:
    return _build_mcp_status()


@app.post("/api/mcp/config")
def api_mcp_config(req: McpConfigReq) -> dict[str, Any]:
    cfg = load_config()
    if req.port is not None:
        port_val = int(req.port)
        if not (1024 <= port_val <= 65535):
            raise HTTPException(status_code=400, detail="端口号必须在 1024-65535 之间")
        cfg["mcp_lan_port"] = port_val
    if req.enabled is not None:
        cfg["mcp_lan_enabled"] = bool(req.enabled)
    if cfg.get("mcp_lan_enabled") and not str(cfg.get("mcp_lan_token") or "").strip():
        cfg["mcp_lan_token"] = generate_mcp_token()
    save_config(cfg)
    want_enabled = bool(cfg.get("mcp_lan_enabled"))
    st = _sync_mcp_server_from_config(cfg)
    if want_enabled and not st.get("running"):
        raise HTTPException(status_code=500, detail=st.get("last_error") or "启动局域网 MCP 服务失败")
    return {"ok": True, "mcp": st}


@app.post("/api/mcp/rotate-token")
def api_mcp_rotate_token() -> dict[str, Any]:
    cfg = load_config()
    new_token = generate_mcp_token()
    cfg["mcp_lan_token"] = new_token
    save_config(cfg)
    MCP_SERVER.update_token(new_token)
    return {"ok": True, "mcp": _build_mcp_status(cfg)}


@app.post("/api/mcp/firewall")
def api_mcp_firewall(req: McpFirewallReq) -> dict[str, Any]:
    cfg = load_config()
    port = int(req.port if req.port is not None else (cfg.get("mcp_lan_port") or DEFAULT_MCP_PORT))
    res = configure_lan_firewall_rule(port, enable=bool(req.enable))
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "配置防火墙失败")
    return res


# ==============================================================================
# Standalone Window Launcher & Entrypoint
# ==============================================================================
def _find_free_port(preferred: int = 17860) -> int:
    for port in range(preferred, preferred + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


def _resolve_listen_port() -> int:
    raw = (os.environ.get("TELA_PORT") or "").strip()
    if raw.isdigit():
        pinned = int(raw)
        if 1024 <= pinned <= 65535:
            # During supervised restart, wait briefly for the previous worker socket to close
            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    try:
                        s.bind(("127.0.0.1", pinned))
                        return pinned
                    except OSError:
                        pass
                time.sleep(0.15)
            return _find_free_port(pinned)
    return _find_free_port(17860)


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
    global _UVICORN_SERVER
    import uvicorn

    _configure_utf8_stdio()
    port = _resolve_listen_port()
    url = f"http://127.0.0.1:{port}"
    cfg = load_config()
    mcp_st = _sync_mcp_server_from_config(cfg) if cfg.get("mcp_lan_enabled") else None
    print(f"\n========================================================")
    print(f"  Tela Studio v{STUDIO_VERSION} {message('console.started')} / {message('console.started', 'en')}: {url}")
    if mcp_st and mcp_st.get("running"):
        for lu in (mcp_st.get("lan_urls") or [mcp_st.get("local_url")]):
            print(f"  [LAN MCP] {lu} (Bearer Token Auth)")
    print(f"  ({message('console.keep_open')} / {message('console.keep_open', 'en')})")
    print(f"========================================================\n")
    if os.environ.get("TELA_NO_BROWSER") != "1":
        threading.Thread(target=_open_app_window, args=(url,), daemon=True).start()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    _UVICORN_SERVER = server
    try:
        server.run()
    finally:
        try:
            MCP_SERVER.stop()
        except Exception:
            pass
    if _EXIT_CODE_OVERRIDE:
        sys.exit(_EXIT_CODE_OVERRIDE)


if __name__ == "__main__":
    main()
