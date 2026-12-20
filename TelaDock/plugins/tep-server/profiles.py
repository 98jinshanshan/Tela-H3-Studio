# -*- coding: utf-8 -*-
"""TEP-1 standard profiles: schemas, validation and Tela v0.5.3 translation.

Pure module (no FastAPI / no host import) so contract tests can exercise the
translation without a running Dock.

Mapping reference: TelaDock/docs/TEP-1_引擎标准接口协议_v1.md section 11 & 12.
"""

from __future__ import annotations

import re
from typing import Any

ASPECT_IMAGE = ["9:16", "3:4", "4:3", "16:9", "21:9", "1:1"]
ASPECT_VIDEO = ["16:9", "21:9", "9:16", "4:3", "3:4", "1:1"]
MP_IMAGE = ["1mp", "2mp", "4mp", "6mp", "8mp", "12mp", "16mp"]
TIERS = ["turbo", "balanced", "eco"]
UPSCALER_BY_QUALITY = {"fast": "relayvsr", "high": "seedvr2-3b", "max": "seedvr2-7b"}
AUDIO_MODE_MAP = {"generate": "generate", "use_input": "custom_file", "none": "none"}

# Tela v0.5.7 recipe params -> Tela body fields. prefer_role folds into
# video_submode; prefer_precision is a workshop-internal hint and is dropped.
_RECIPE_BODY_KEYS = (
    "sampler", "steps", "cfg", "shift", "knots", "spark_mode", "spark_tau",
    "spark_warmup", "spark_min_rows", "step_cache", "step_cache_thresh",
    "window_mode", "dwd_adapter", "lora", "lora_strength",
)


def _copy_params(body: dict[str, Any], params: dict[str, Any], keys: tuple[str, ...]) -> None:
    """Copy caller-supplied params into the engine body.

    Omitted keys stay absent so the engine applies its own default — the same
    behavior as the Tela UI, which only sends what the operator touched.
    """
    for key in keys:
        if key in params and params[key] is not None:
            body[key] = params[key]


def _p_str(default: Any = None, **kw: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string"}
    if default is not None:
        schema["default"] = default
    schema.update(kw)
    return schema


def _p_int(default: Any = None, **kw: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "integer"}
    if default is not None:
        schema["default"] = default
    schema.update(kw)
    return schema


def _p_num(default: Any = None, **kw: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "number"}
    if default is not None:
        schema["default"] = default
    schema.update(kw)
    return schema


def _p_bool(default: Any = None, **kw: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "boolean"}
    if default is not None:
        schema["default"] = default
    if kw:
        schema.update(kw)
    return schema


def _p_enum(values: list[Any], default: Any = None, **kw: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string" if values and isinstance(values[0], str) else "number",
                              "enum": values}
    if kw:
        schema.update(kw)
    if default is not None:
        schema["default"] = default
    return schema


IMAGE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["prompt"],
    "properties": {
        "prompt": {"type": "string", "minLength": 1, "description": "正向提示词"},
        "negative_prompt": _p_str("", description="反向提示词"),
        "aspect": _p_enum(ASPECT_IMAGE, "9:16"),
        "megapixels": _p_enum(MP_IMAGE, "4mp"),
        "size": _p_str("", description='显式尺寸 "WxH"，给出时覆盖 aspect+megapixels'),
        "seed": _p_int(-1, minimum=-1, description="-1 表示随机"),
        "batch_count": _p_int(1, minimum=1, maximum=8),
        "batch_seed_mode": _p_enum(["random", "increment", "same"]),
        "recipe": _p_str(description="0.5.7 配置方案 id；服务端展开其 slots，"
                                     "显式参数优先于配方默认值"),
        # --- UI 专业模式参数（与 Tela 界面控件颗粒度对齐） ---
        "checkpoint": _p_str(description="底座模型（auto=按硬件自动）"),
        "sampler": _p_str(description="采样器（auto/euler/lcm/…）"),
        "steps": _p_int(minimum=0, maximum=100, description="0=自动"),
        "cfg": _p_num(minimum=0, maximum=20, description="1.0=关"),
        "lora": _p_str(description="主 LoRA（none/auto/文件名）"),
        "lora_strength": _p_num(minimum=0, maximum=2, description="主 LoRA 强度"),
        "text_encoder": _p_str(description="文本编码器"),
        "image_vae": _p_str(description="2D 生图 VAE"),
        "color_match": _p_str(description="色彩匹配（off/…）"),
        "diff_diffusion": _p_str(description="差分扩散"),
        "mask_invert": _p_bool(),
        "mask_grow": _p_int(minimum=0, maximum=256, description="蒙版外扩 px"),
        "mask_feather": _p_int(minimum=0, maximum=256, description="蒙版羽化 px"),
        "upscaler": _p_enum(["off", "relayvsr", "relayvsr-x4", "seedvr2-3b",
                             "seedvr2-7b"]),
        "upscaler_scale": _p_num(minimum=1, maximum=4),
        "upscaler_quant": _p_enum(["int8", "bf16"]),
        "upscaler_detail": _p_num(minimum=0, maximum=1),
        "upscaler_interval": _p_int(minimum=1),
        "upscaler_color_fix": _p_enum(["lab", "wavelet", "adain", "off"]),
        "upscaler_tile": _p_int(minimum=0, description="0=关闭"),
    },
}

FL2VA_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["prompt"],
    "properties": {
        "prompt": {"type": "string", "minLength": 1},
        "negative_prompt": _p_str(""),
        "seconds": _p_num(5, minimum=1, maximum=15),
        "aspect": _p_enum(ASPECT_VIDEO, "16:9"),
        "megapixels": _p_str("0.98", description="分辨率档，枚举随引擎 video_size_map 变化"),
        "size": _p_str(""),
        "seed": _p_int(-1, minimum=-1),
        "audio_mode": _p_enum(["generate", "use_input", "none"], "generate"),
        "recipe": _p_str(description="0.5.7 配置方案 id（如 builtin_lightx2v8）；"
                                     "服务端展开其 slots 覆盖采样/LoRA 参数，显式参数优先"),
        # Recipe knob overrides (v0.5.7 sampling/LoRA slots). Optional, no
        # defaults — omitted means "take the recipe's value, else engine default".
        "sampler": _p_str(),
        "steps": _p_int(description="覆盖配方步数（0=配方自带 knots）"),
        "cfg": _p_num(description="覆盖配方 CFG"),
        "shift": _p_str(description="覆盖配方 shift 档"),
        "knots": _p_str(description="覆盖配方 sigmas knots"),
        "spark_mode": _p_str(description="覆盖配方 spark 模式"),
        "spark_tau": _p_num(minimum=0),
        "spark_warmup": _p_num(minimum=0),
        "spark_min_rows": _p_int(minimum=0),
        "step_cache": _p_str(description="覆盖配方 step_cache（off/tea/…）"),
        "step_cache_thresh": _p_num(minimum=0, maximum=1),
        "window_mode": _p_str(),
        "dwd_adapter": _p_str(),
        "lora": _p_str(description="覆盖配方 LoRA"),
        "lora_strength": _p_num(minimum=0, maximum=2),
        # --- UI 专业模式参数（与 Tela 界面控件颗粒度对齐） ---
        "batch_count": _p_int(minimum=1, maximum=8),
        "batch_seed_mode": _p_enum(["random", "increment", "same"]),
        "checkpoint": _p_str(description="视频底座 DiT（auto=按硬件自动）"),
        "dit_quant": _p_enum(["auto", "nvfp4", "nvfp4a8", "w4a8", "int8", "bf16"],description="DiT 精度"),
        "text_encoder": _p_str(description="文本编码器"),
        "lora2": _p_str(description="副 LoRA"),
        "lora2_strength": _p_num(minimum=0, maximum=2, description="副 LoRA 强度"),
        "lora_mode": _p_enum(["auto", "branch", "fold"],
                             description="LoRA 挂载模式"),
        "controlnet": _p_str(description="ControlNet（off/…，仅 INT8/BF16）"),
        "controlnet_strength": _p_num(minimum=0.1, maximum=2),
        "controlnet_start": _p_num(minimum=0, maximum=1),
        "controlnet_end": _p_num(minimum=0, maximum=1),
        "latent_upscaler": _p_str(description="潜空间二采模型（off/…）"),
        "latent_upscaler_denoise": _p_num(minimum=0, maximum=1),
        "upscaler": _p_enum(["off", "relayvsr", "relayvsr-x4", "seedvr2-3b",
                             "seedvr2-7b"]),
        "upscaler_scale": _p_num(minimum=1, maximum=4),
        "upscaler_quant": _p_enum(["int8", "bf16"]),
        "upscaler_detail": _p_num(minimum=0, maximum=1),
        "upscaler_interval": _p_int(minimum=1),
        "upscaler_color_fix": _p_enum(["lab", "wavelet", "adain", "off"]),
        "upscaler_tile": _p_int(minimum=0, description="0=关闭"),
        "crf": _p_int(minimum=0, maximum=51, description="视频 CRF"),
        "pix_fmt": _p_enum(["yuv420p", "yuv444p"],
                           description="色彩格式"),
        "mask_invert": _p_bool(),
        "mask_grow": _p_int(minimum=0, maximum=256),
        "mask_feather": _p_int(minimum=0, maximum=256),
        "diff_diffusion": _p_str(),
        "window_frames": _p_int(minimum=0, description="分窗帧数（17k+5）"),
        "window_overlap": _p_int(minimum=0, description="分窗重叠（17j+5）"),
        "spark_reblock_reuse": _p_enum(["on", "off"],
                                       description="Spark 块序复用"),
    },
}

SWAP_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": [],
    "properties": {
        "prompt": _p_str("", description="换人补充指令（Tela custom_prompt）"),
        "role_desc": _p_str("", description="换成什么样的角色"),
        "target_desc": _p_str("", description="目标角色描述"),
        "duration_mode": _p_enum(["preview_5s", "full"], "preview_5s"),
        "keep_background": _p_bool(True, description="保留原背景与光影"),
        "background_blur": _p_enum(["none", "head_only", "full_body"], "none"),
        "character_type": _p_enum(["realistic", "cartoon_3d", "anime"],
                                  "realistic"),
        "seed": _p_int(-1, minimum=-1, description="-1 表示随机"),
        # --- UI 专业模式参数（与 Tela 界面控件颗粒度对齐） ---
        "swap_engine": _p_str(description="换人引擎（ref2va）"),
        "aspect": _p_str(description="输出比例（auto=跟随原片）"),
        "mp": _p_str(description="官方像素档位"),
        "start_sec": _p_num(minimum=0, description="试片起始秒"),
        "is_turnaround": _p_bool(description="角色图是三视图"),
        "batch_count": _p_int(minimum=1, maximum=8),
        "batch_seed_mode": _p_enum(["random", "increment", "same"]),
        "checkpoint": _p_str(description="主模型底座"),
        "dit_quant": _p_enum(["auto", "nvfp4", "nvfp4a8", "w4a8", "int8"],description="DiT 精度"),
        "text_encoder": _p_str(description="文本编码器"),
        "lora": _p_str(description="加速/风格 LoRA"),
        "lora_strength": _p_num(minimum=0, maximum=2),
        "latent_upscaler": _p_str(description="潜空间二采模型"),
        "latent_upscaler_denoise": _p_num(minimum=0, maximum=1),
        "upscaler": _p_enum(["off", "relayvsr", "relayvsr-x4", "seedvr2-3b",
                             "seedvr2-7b"]),
        "upscaler_scale": _p_num(minimum=1, maximum=4),
        "upscaler_quant": _p_enum(["int8", "bf16"]),
        "upscaler_detail": _p_num(minimum=0, maximum=1),
        "upscaler_interval": _p_int(minimum=1),
        "upscaler_color_fix": _p_enum(["lab", "wavelet", "adain", "off"]),
        "upscaler_tile": _p_int(minimum=0, description="0=关闭"),
        "crf": _p_int(minimum=0, maximum=51),
        "pix_fmt": _p_enum(["yuv420p", "yuv444p"]),
        "audio_mode": _p_enum(["generate", "forced", "none"],description="音轨策略"),
        "negative_prompt": _p_str(description="反向提示词"),
        "controlnet": _p_str(),
        "controlnet_strength": _p_num(minimum=0.1, maximum=2),
        "controlnet_start": _p_num(minimum=0, maximum=1),
        "controlnet_end": _p_num(minimum=0, maximum=1),
        "spark_reblock_reuse": _p_enum(["on", "off"]),
    },
}

UPSCALE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": [],
    "properties": {
        "scale": _p_num(2.0, minimum=1.0, maximum=4.0),
        "quality": _p_enum(["fast", "high", "max"], "high"),
        "quant": _p_enum(["int8", "bf16"], "int8"),
        "detail": _p_num(1.0, minimum=0, maximum=1),
        "color_fix": _p_enum(["lab", "wavelet", "adain", "off"], "lab"),
        "crf": _p_int(minimum=0, maximum=51),
        "seed": _p_int(-1, minimum=-1, description="-1 表示随机"),
        # --- UI 参数（与 Tela 界面控件颗粒度对齐） ---
        "batch_count": _p_int(minimum=1, maximum=8),
        "batch_seed_mode": _p_enum(["random", "increment", "same"]),
        "batch_size": _p_int(minimum=0, maximum=65, step=4,
                             description="时序 Batch（0=自动）"),
        "overlap": _p_int(minimum=0, description="潜空间重叠帧"),
        "tile": _p_int(minimum=0, description="空域分块 px（0=关闭）"),
        "tile_overlap": _p_int(minimum=0, description="分块重叠 px"),
        "noise": _p_num(minimum=0, maximum=2, description="输入注入噪点"),
        "interval": _p_int(minimum=1, description="关键帧步距"),
        "pix_fmt": _p_enum(["yuv420p", "yuv444p"]),
        "out_name": _p_str(description="输出文件名"),
    },
}


class ProfileDef(dict):
    """dict with helper accessors; kept as plain dict for JSON-friendliness."""


PROFILES: dict[str, dict[str, Any]] = {
    "std.image.standard@1": {
        "id": "std.image.standard@1",
        "status": "stable",
        "kind": "image",
        "tiers": TIERS,
        "eta_class": "seconds",
        "eta_sec": [15, 90],
        "avg_sec": 45,
        "vram_estimate_mb": 7500,
        "inputs": [
            {"role": "reference_images", "media": "image", "required": False, "multiple": True, "max_items": 4},
        ],
        "outputs": [{"role": "image", "media": "image", "multiple": True}],
        "schema": IMAGE_SCHEMA,
    },
    "std.video.fl2va@1": {
        "id": "std.video.fl2va@1",
        "status": "stable",
        "kind": "video",
        "tiers": TIERS,
        "eta_class": "minutes",
        "eta_sec": [120, 600],
        "avg_sec": 300,
        "vram_estimate_mb": 9500,
        "inputs": [
            {"role": "first_frame", "media": "image", "required": True},
            {"role": "last_frame", "media": "image", "required": False},
            {"role": "audio", "media": "audio", "required": False},
        ],
        "outputs": [{"role": "primary", "media": "video", "multiple": False}],
        "schema": FL2VA_SCHEMA,
    },
    "std.swap.ref2va@1": {
        "id": "std.swap.ref2va@1",
        "status": "stable",
        "kind": "swap",
        "tiers": TIERS,
        "eta_class": "minutes",
        "eta_sec": [60, 480],
        "avg_sec": 240,
        "vram_estimate_mb": 10000,
        "inputs": [
            {"role": "role_image", "media": "image", "required": True},
            {"role": "guide_video", "media": "video", "required": True},
            {"role": "extra_reference_images", "media": "image", "required": False, "multiple": True},
        ],
        "outputs": [{"role": "primary", "media": "video", "multiple": False}],
        "schema": SWAP_SCHEMA,
    },
    "std.upscale@1": {
        "id": "std.upscale@1",
        "status": "stable",
        "kind": "upscale",
        "tiers": TIERS,
        "eta_class": "seconds",
        "eta_sec": [30, 300],
        "avg_sec": 120,
        "vram_estimate_mb": 6000,
        "inputs": [
            {"role": "input", "media": "video", "required": True},
        ],
        "outputs": [{"role": "primary", "media": "video", "multiple": False}],
        "schema": UPSCALE_SCHEMA,
    },
}


class ParamError(Exception):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


def profile_ids() -> list[str]:
    return list(PROFILES.keys())


def get_profile(profile_id: str) -> dict[str, Any] | None:
    return PROFILES.get(str(profile_id or ""))


def schema_for(profile_id: str, *, video_mp_enum: list[str] | None = None,
               image_mp_enum: list[str] | None = None,
               recipe_enum: list[str] | None = None) -> dict[str, Any]:
    """Return a copy of the profile schema, with live enum augmentation."""
    import copy

    prof = get_profile(profile_id)
    if not prof:
        raise KeyError(profile_id)
    schema = copy.deepcopy(prof["schema"])
    props = schema.get("properties", {})
    if profile_id == "std.video.fl2va@1" and video_mp_enum and "megapixels" in props:
        props["megapixels"] = {"type": "string", "enum": video_mp_enum,
                               "default": props["megapixels"].get("default", "0.98"),
                               "description": "分辨率档（来自引擎 video_size_map）"}
    if profile_id == "std.image.standard@1" and image_mp_enum and "megapixels" in props:
        props["megapixels"] = {"type": "string", "enum": image_mp_enum,
                               "default": props["megapixels"].get("default", "4mp")}
    if recipe_enum and "recipe" in props:
        props["recipe"] = {"type": "string", "enum": list(recipe_enum),
                           "description": "0.5.7 配方 id；服务端展开其 slots，"
                                          "显式参数优先于配方默认值"}
    return schema


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def _check_type(value: Any, typ: str) -> bool:
    if typ == "string":
        return isinstance(value, str)
    if typ == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if typ == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if typ == "boolean":
        return isinstance(value, bool)
    if typ == "object":
        return isinstance(value, dict)
    if typ == "array":
        return isinstance(value, list)
    return True


def validate_params(profile_id: str, params: Any) -> dict[str, Any]:
    """Validate params against the profile schema (strict core). Returns normalized copy."""
    prof = get_profile(profile_id)
    if not prof:
        raise ParamError(f"unknown profile: {profile_id}")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ParamError("params must be an object", {"got": type(params).__name__})
    schema = prof["schema"]
    props: dict[str, Any] = schema.get("properties", {})
    allowed = set(props.keys())

    unknown = sorted(k for k in params if k not in allowed)
    if unknown and not schema.get("additionalProperties", True):
        raise ParamError(f"unknown params: {', '.join(unknown)}",
                         {"unknown": unknown, "allowed": sorted(allowed)})

    out: dict[str, Any] = {}
    for key, value in params.items():
        spec = props.get(key)
        if spec is None:
            continue
        typ = spec.get("type")
        if typ and not _check_type(value, typ):
            raise ParamError(f"param {key} must be {typ}", {"param": key, "expected": typ})
        if "enum" in spec and value not in spec["enum"]:
            raise ParamError(f"param {key} must be one of {spec['enum']}",
                             {"param": key, "allowed": spec["enum"], "got": value})
        if typ in ("integer", "number"):
            if "minimum" in spec and value < spec["minimum"]:
                raise ParamError(f"param {key} must be >= {spec['minimum']}",
                                 {"param": key, "minimum": spec["minimum"], "got": value})
            if "maximum" in spec and value > spec["maximum"]:
                raise ParamError(f"param {key} must be <= {spec['maximum']}",
                                 {"param": key, "maximum": spec["maximum"], "got": value})
        if typ == "string" and "minLength" in spec and len(value) < spec["minLength"]:
            raise ParamError(f"param {key} must not be empty", {"param": key})
        out[key] = value

    for req in schema.get("required", []):
        if req not in out:
            raise ParamError(f"missing required param: {req}", {"param": req})
    # Apply defaults for omitted optional params.
    for key, spec in props.items():
        if key not in out and "default" in spec:
            out[key] = spec["default"]
    return out


def validate_inputs(profile_id: str, inputs: Any) -> dict[str, Any]:
    prof = get_profile(profile_id)
    if not prof:
        raise ParamError(f"unknown profile: {profile_id}")
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, dict):
        raise ParamError("inputs must be an object", {"got": type(inputs).__name__})
    declared = {item["role"]: item for item in prof["inputs"]}
    unknown = sorted(k for k in inputs if k not in declared)
    if unknown:
        raise ParamError(f"undeclared input roles: {', '.join(unknown)}",
                         {"unknown": unknown, "declared": sorted(declared)})
    for role, spec in declared.items():
        value = inputs.get(role)
        empty = value in (None, "", [])
        if spec.get("required") and empty:
            raise ParamError(f"missing required input: {role}", {"role": role})
        if not empty:
            if spec.get("multiple"):
                if not isinstance(value, list):
                    raise ParamError(f"input {role} must be an array", {"role": role})
                max_items = int(spec.get("max_items") or 0)
                if max_items and len(value) > max_items:
                    raise ParamError(f"input {role} accepts at most {max_items} items",
                                     {"role": role, "max_items": max_items})
            elif not isinstance(value, str):
                raise ParamError(f"input {role} must be a string reference", {"role": role})
    return {k: v for k, v in inputs.items() if v not in (None, "", [])}


def validate_ext(ext: Any) -> dict[str, Any]:
    """ext must be an object; unknown namespaces are ignored by design."""
    if ext is None:
        return {}
    if not isinstance(ext, dict):
        raise ParamError("ext must be an object", {"got": type(ext).__name__})
    return dict(ext)


# Placeholder grammar accepted in prompts (see PROMPT_SPEC). Token kinds that
# index into uploaded inputs must not exceed what the caller actually sent —
# a silent overrun would make the model read a dangling reference.
_PLACEHOLDER_RE = re.compile(r"<(Picture|Video|Audio|Subject|Shot)\s+(\d+)>")

# Per-profile input slot counts for each indexable token kind.
# Picture indexing follows Tela's own conventions (comfy_llm / h3_prompt_skill):
#   image:  reference_images (1..4)
#   video:  <Picture 1>=first_frame, <Picture 2>=last_frame
#   swap:   <Picture 1>=role_image, <Picture 2..>=extra_reference_images
#           <Video 1>=guide_video; <Subject N>/<Shot N> are free (not inputs)
def _placeholder_limits(profile_id: str, inputs: dict[str, Any]) -> dict[str, int]:
    def n(role: str) -> int:
        v = inputs.get(role)
        if isinstance(v, list):
            return len(v)
        return 1 if v else 0

    if profile_id == "std.image.standard@1":
        return {"Picture": n("reference_images"), "Video": 0, "Audio": 0,
                "Subject": 1 << 30, "Shot": 1 << 30}
    if profile_id == "std.video.fl2va@1":
        return {"Picture": n("first_frame") + n("last_frame"), "Video": 0,
                "Audio": 1 if inputs.get("audio") else 0,
                "Subject": 1 << 30, "Shot": 1 << 30}
    if profile_id == "std.swap.ref2va@1":
        extra = inputs.get("extra_reference_images") or []
        extra_n = len(extra) if isinstance(extra, list) else 0
        return {"Picture": n("role_image") + extra_n,
                "Video": n("guide_video"), "Audio": 0,
                "Subject": 1 << 30, "Shot": 1 << 30}
    # upscale: prompt is not used
    return {"Picture": 1 << 30, "Video": 1 << 30, "Audio": 1 << 30,
            "Subject": 1 << 30, "Shot": 1 << 30}


def validate_prompt(profile_id: str, params: dict[str, Any],
                    inputs: dict[str, Any]) -> str:
    """Validate an external agent's prompt against the model input contract.

    Checks (TEP §8: explicit errors, never silent deformation):
      - prompt present when the profile requires one
      - `<Picture N>` / `<Video N>` / `<Audio N>` indices within the number of
        actually-uploaded inputs (dangling references are rejected)
      - well-formed placeholder syntax (stray `<...>` that is not a known token
        is reported so the caller can fix it rather than ship a dead reference)
    Returns the (stripped) prompt on success.
    """
    prof = get_profile(profile_id)
    if not prof:
        raise ParamError(f"unknown profile: {profile_id}")
    schema = prof.get("schema") or {}
    props = schema.get("properties", {})
    if "prompt" not in props:
        return ""
    prompt = params.get("prompt")
    if prompt is None:
        prompt = ""
    if not isinstance(prompt, str):
        raise ParamError("prompt must be a string", {"param": "prompt"})
    prompt = prompt.strip()
    if not prompt and "prompt" in (schema.get("required") or []):
        raise ParamError("prompt must not be empty", {"param": "prompt"})
    if not prompt:
        return ""

    limits = _placeholder_limits(profile_id, inputs)
    unknown: list[str] = []
    for m in re.finditer(r"<([^<>]{1,40})>", prompt):
        inner = m.group(1)
        if not re.fullmatch(r"(Picture|Video|Audio|Subject|Shot)\s+\d+", inner.strip()):
            unknown.append(m.group(0))
    overruns: list[dict[str, Any]] = []
    for m in _PLACEHOLDER_RE.finditer(prompt):
        kind, num = m.group(1), int(m.group(2))
        if num < 1:
            overruns.append({"token": m.group(0), "kind": kind, "index": num,
                             "available": limits.get(kind, 0)})
        elif limits.get(kind, 1 << 30) < num:
            overruns.append({"token": m.group(0), "kind": kind, "index": num,
                             "available": limits.get(kind, 0)})
    if overruns:
        raise ParamError(
            "prompt references inputs that were not uploaded: "
            + ", ".join(o["token"] for o in overruns),
            {"param": "prompt", "overruns": overruns,
             "limits": {k: v for k, v in limits.items() if v < (1 << 30)},
             "hint": "upload the referenced assets first, or renumber the "
                     "placeholders to match uploaded order"})
    if unknown:
        raise ParamError(
            "prompt contains unknown placeholder(s): " + ", ".join(unknown),
            {"param": "prompt", "unknown": unknown,
             "allowed": ["<Picture N>", "<Video N>", "<Audio N>",
                         "<Subject N>", "<Shot N>"],
             "hint": "placeholders must look like <Picture 1> (angle brackets, "
                     "single space, 1-based index)"})
    return prompt


# ---------------------------------------------------------------------------
# translation -> Tela /api/generate/* body
# ---------------------------------------------------------------------------

def merge_recipe(profile_id: str, user_params: dict[str, Any],
                 recipe_params: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Merge a v0.5.7 recipe's params under the caller's explicit params.

    Returns ``(schema_params, body_extra)``:
    - ``schema_params``: recipe values for schema-declared keys (aspect/mp/seconds…)
      with the user's explicit params winning — feed to validate_params().
    - ``body_extra``: recipe-only engine knobs (sampler/steps/cfg/shift/knots/
      spark_*/step_cache/lora…) to graft onto the generate body; keys the user
      set explicitly are excluded so nothing is silently overridden.
    Unknown recipe keys (prefer_role/prefer_precision/…) are dropped from both.
    """
    prof = get_profile(profile_id)
    if not prof:
        raise ParamError(f"unknown profile: {profile_id}")
    props: dict[str, Any] = prof["schema"].get("properties", {})
    user = dict(user_params or {})
    # null in a recipe means "engine default" — never forward it anywhere.
    rec = {k: v for k, v in (recipe_params or {}).items() if v is not None}

    base: dict[str, Any] = {}
    for key, value in rec.items():
        if key == "mp" and "megapixels" in props:
            base["megapixels"] = value
        elif key in props:
            base[key] = value
    base.update(user)  # explicit caller params always win

    extra: dict[str, Any] = {}
    for key in _RECIPE_BODY_KEYS:
        if key in rec and key not in user:
            # null in a recipe means "engine default" — never forward it.
            extra[key] = rec[key]
    return base, extra


def build_tela_body(profile_id: str, params: dict[str, Any], inputs: dict[str, Any],
                    ext: dict[str, Any],
                    recipe_extra: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Return (kind, tela_body) for the profile.

    ``inputs`` values must already be resolved to Tela-local upload paths.
    Unknown ``ext`` namespaces are ignored; ``ext.tela`` keys are merged last
    so advanced callers can override engine knobs (Tela ignores unknown keys).
    """
    prof = get_profile(profile_id)
    if not prof:
        raise ParamError(f"unknown profile: {profile_id}")
    kind = str(prof["kind"])
    body: dict[str, Any]

    if profile_id == "std.image.standard@1":
        body = {
            "image_submode": "standard",
            "prompt": params.get("prompt", ""),
            "prompt_neg": params.get("negative_prompt", ""),
            "aspect": params.get("aspect", "9:16"),
            "megapixels": params.get("megapixels", "4mp"),
            "size": params.get("size", ""),
            "seed": int(params.get("seed", -1)),
            "batch_count": int(params.get("batch_count", 1)),
            "batch_seed_mode": str(params.get("batch_seed_mode", "random")),
            "ref_images": list(inputs.get("reference_images") or []),
        }
        # UI professional params -> engine body (only set when caller passed them;
        # omitted means "engine default", matching the Tela UI's own behavior).
        _copy_params(body, params, (
            "checkpoint", "sampler", "steps", "cfg", "lora", "lora_strength",
            "text_encoder", "image_vae", "color_match", "diff_diffusion",
            "mask_invert", "mask_grow", "mask_feather", "upscaler",
            "upscaler_scale", "upscaler_quant", "upscaler_detail",
            "upscaler_interval", "upscaler_color_fix", "upscaler_tile",
        ))
        for key in _RECIPE_BODY_KEYS:
            if key in (recipe_extra or {}) and key not in body:
                body[key] = recipe_extra[key]
            if key in params:
                body[key] = params[key]
    elif profile_id == "std.video.fl2va@1":
        audio_mode = str(params.get("audio_mode", "generate"))
        audio_path = str(inputs.get("audio") or "")
        if audio_mode == "use_input" and not audio_path:
            raise ParamError("audio_mode=use_input requires the audio input",
                             {"role": "audio"})
        if not audio_path:
            audio_mode = "none" if audio_mode == "use_input" else audio_mode
        body = {
            "video_submode": "fl2va",
            "prompt": params.get("prompt", ""),
            "prompt_neg": params.get("negative_prompt", ""),
            "seconds": float(params.get("seconds", 5)),
            "aspect": params.get("aspect", "16:9"),
            "mp": params.get("megapixels", "0.98"),
            "size": params.get("size", ""),
            "seed": int(params.get("seed", -1)),
            "audio_mode": AUDIO_MODE_MAP.get(audio_mode, "generate"),
            "audio_file": audio_path,
            "first_frame": str(inputs.get("first_frame") or ""),
            "last_frame": str(inputs.get("last_frame") or ""),
        }
        _copy_params(body, params, (
            "batch_count", "batch_seed_mode", "checkpoint", "dit_quant",
            "text_encoder", "lora2", "lora2_strength", "lora_mode",
            "controlnet", "controlnet_strength", "controlnet_start",
            "controlnet_end", "latent_upscaler", "latent_upscaler_denoise",
            "upscaler", "upscaler_scale", "upscaler_quant", "upscaler_detail",
            "upscaler_interval", "upscaler_color_fix", "upscaler_tile",
            "crf", "pix_fmt", "mask_invert", "mask_grow", "mask_feather",
            "diff_diffusion", "window_frames", "window_overlap",
            "spark_reblock_reuse",
        ))
        # v0.5.7 recipe knobs: recipe slots first, explicit params win.
        for key in _RECIPE_BODY_KEYS:
            if key in (recipe_extra or {}) and key not in body:
                body[key] = recipe_extra[key]
            if key in params:
                body[key] = params[key]
    elif profile_id == "std.swap.ref2va@1":
        body = {
            "swap_engine": "ref2va",
            "role_image": str(inputs.get("role_image") or ""),
            "guide_video": str(inputs.get("guide_video") or ""),
            "extra_ref_images": list(inputs.get("extra_reference_images") or []),
            "custom_prompt": params.get("prompt", ""),
            "role_desc": params.get("role_desc", ""),
            "target_desc": params.get("target_desc", ""),
            "duration_mode": params.get("duration_mode", "preview_5s"),
            "keep_bg": bool(params.get("keep_background", True)),
            "blur_mode": params.get("background_blur", "none"),
            "char_type": params.get("character_type", "realistic"),
            "seed": int(params.get("seed", -1)),
        }
        _copy_params(body, params, (
            "swap_engine", "aspect", "mp", "start_sec", "is_turnaround",
            "batch_count", "batch_seed_mode", "checkpoint", "dit_quant",
            "text_encoder", "lora", "lora_strength", "latent_upscaler",
            "latent_upscaler_denoise", "upscaler", "upscaler_scale",
            "upscaler_quant", "upscaler_detail", "upscaler_interval",
            "upscaler_color_fix", "upscaler_tile", "crf", "pix_fmt",
            "audio_mode", "negative_prompt", "controlnet",
            "controlnet_strength", "controlnet_start", "controlnet_end",
            "spark_reblock_reuse",
        ))
    elif profile_id == "std.upscale@1":
        body = {
            "input_path": str(inputs.get("input") or ""),
            "upscaler": UPSCALER_BY_QUALITY.get(str(params.get("quality", "high")), "seedvr2-3b"),
            "scale": float(params.get("scale", 2.0)),
            "quant": params.get("quant", "int8"),
            "detail": float(params.get("detail", 1.0)),
            "color_fix": params.get("color_fix", "lab"),
            "crf": int(params.get("crf", 16)),
            "seed": int(params.get("seed", -1)),
            "out_name": str(params.get("out_name", "")),
            "batch_count": int(params.get("batch_count", 1)),
            "batch_seed_mode": str(params.get("batch_seed_mode", "random")),
        }
        _copy_params(body, params, (
            "batch_size", "overlap", "tile", "tile_overlap", "noise",
            "interval", "pix_fmt",
        ))
    else:  # pragma: no cover - guarded by get_profile
        raise ParamError(f"unknown profile: {profile_id}")

    tela_ext = ext.get("tela")
    if isinstance(tela_ext, dict):
        for key, value in tela_ext.items():
            if isinstance(key, str) and key:
                body[key] = value
    return kind, body


def normalized_view(profile_id: str, params: dict[str, Any],
                    size_map: dict[str, Any] | None) -> dict[str, Any]:
    """Best-effort normalized view used by quote (aspect / megapixels / size)."""
    out: dict[str, Any] = {}
    if profile_id == "std.image.standard@1":
        aspect = str(params.get("aspect", "9:16"))
        mp = str(params.get("megapixels", "4mp"))
        size = str(params.get("size") or "")
        if not size and size_map:
            size = str((size_map.get("image_size_map") or {}).get(f"{aspect}|{mp}") or "")
        out = {"aspect": aspect, "megapixels": mp, "size": size,
               "batch_count": int(params.get("batch_count", 1))}
    elif profile_id == "std.video.fl2va@1":
        aspect = str(params.get("aspect", "16:9"))
        mp = str(params.get("megapixels", "0.98"))
        size = str(params.get("size") or "")
        if not size and size_map:
            size = str(((size_map.get("video_size_map") or {}).get(mp) or {}).get(aspect) or "")
        out = {"seconds": float(params.get("seconds", 5)), "aspect": aspect,
               "megapixels": mp, "size": size}
    elif profile_id == "std.swap.ref2va@1":
        out = {"duration_mode": params.get("duration_mode", "preview_5s"),
               "character_type": params.get("character_type", "realistic")}
    elif profile_id == "std.upscale@1":
        out = {"scale": float(params.get("scale", 2.0)),
               "quality": params.get("quality", "high")}
    return out


# ---------------------------------------------------------------------------
# parameter dictionary (UI-aligned exposure for external agents)
# ---------------------------------------------------------------------------
# Each entry: engine param -> (UI label, group). Labels are the exact strings
# shown next to the corresponding control in Tela's own UI (index.html), so an
# external agent reasons about the same granularity the operator sees.
# Groups: prompt | frame | sampling | model | quality | control | output

_COMMON_GROUPS: dict[str, tuple[str, str]] = {
    "prompt": ("画面描述（提示词）", "prompt"),
    "negative_prompt": ("负向提示词 (--prompt-neg，仅 CFG > 1.0 生效)", "prompt"),
    "seed": ("随机种子 (-1随机)", "output"),
    "batch_count": ("批量数量", "output"),
    "batch_seed_mode": ("种子策略", "output"),
    "checkpoint": ("主模型底座", "model"),
    "dit_quant": ("DiT 精度", "model"),
    "text_encoder": ("文本编码器", "model"),
    "lora": ("主 LoRA + 强度", "model"),
    "lora_strength": ("主 LoRA 强度", "model"),
    "lora2": ("副 LoRA + 强度", "model"),
    "lora2_strength": ("副 LoRA 强度", "model"),
    "lora_mode": ("LoRA 挂载模式", "model"),
    "controlnet": ("ControlNet 权重 (仅 INT8/BF16 · 默认关闭)", "control"),
    "controlnet_strength": ("强度 strength (0.1–2)", "control"),
    "controlnet_start": ("介入起点 start", "control"),
    "controlnet_end": ("退出终点 end", "control"),
    "latent_upscaler": ("潜空间二采模型（二选一）", "quality"),
    "latent_upscaler_denoise": ("二段重绘强度 denoise (0–1)", "quality"),
    "upscaler": ("超分引擎", "quality"),
    "upscaler_scale": ("放大倍率", "quality"),
    "upscaler_quant": ("权重精度", "quality"),
    "upscaler_detail": ("锐度细节 detail (0–1)", "quality"),
    "upscaler_interval": ("关键帧间隔 interval (帧)", "quality"),
    "upscaler_color_fix": ("色彩校准 color-fix", "quality"),
    "upscaler_tile": ("空间分块 tile (省显存)", "quality"),
    "crf": ("视频 CRF (0–51)", "output"),
    "pix_fmt": ("色彩格式", "output"),
    "mask_invert": ("蒙版反相", "control"),
    "mask_grow": ("蒙版外扩 (px)", "control"),
    "mask_feather": ("蒙版羽化 (px)", "control"),
    "diff_diffusion": ("差分扩散", "control"),
    "out_name": ("输出文件名", "output"),
}

PARAM_META: dict[str, dict[str, tuple[str, str]]] = {
    "std.image.standard@1": {
        **_COMMON_GROUPS,
        "aspect": ("画面比例", "frame"),
        "megapixels": ("清晰度", "frame"),
        "size": ("自定义宽高 (32px对齐)", "frame"),
        "recipe": ("配置方案 (0.5.7 配方)", "sampling"),
        "sampler": ("采样器", "sampling"),
        "steps": ("步数 (0=原生6步)", "sampling"),
        "cfg": ("CFG (1.0=关)", "sampling"),
        "image_vae": ("2D 生图 VAE (--image-vae)", "model"),
        "color_match": ("色彩匹配", "quality"),
    },
    "std.video.fl2va@1": {
        **_COMMON_GROUPS,
        "aspect": ("画面比例", "frame"),
        "megapixels": ("官方分辨率档位", "frame"),
        "size": ("自定义宽高 (32px对齐)", "frame"),
        "seconds": ("视频时长（支持小数秒与长视频）", "frame"),
        "audio_mode": ("音频输出", "frame"),
        "recipe": ("配置方案 (0.5.7 配方)", "sampling"),
        "sampler": ("采样器", "sampling"),
        "steps": ("步数 (0=自动)", "sampling"),
        "cfg": ("CFG (1.0=关)", "sampling"),
        "shift": ("Shift (视/音)", "sampling"),
        "knots": ("Knots sigmas 曲线", "sampling"),
        "spark_mode": ("Spark 稀疏注意力", "sampling"),
        "spark_tau": ("Tau", "sampling"),
        "spark_warmup": ("Warmup", "sampling"),
        "spark_min_rows": ("Min Rows", "sampling"),
        "step_cache": ("TeaCache 步间缓存", "sampling"),
        "step_cache_thresh": ("TeaCache 阈值 (0–1)", "sampling"),
        "window_mode": ("长视频分窗模式 (MultiDiffusion)", "sampling"),
        "window_frames": ("窗口帧数 (17k+5 网格)", "sampling"),
        "window_overlap": ("重叠帧数 (17j+5 网格)", "sampling"),
        "spark_reblock_reuse": ("Spark 块序复用 (--spark-reblock-reuse)", "sampling"),
        "dwd_adapter": ("pi-H3 DWD 适配器", "model"),
    },
    "std.swap.ref2va@1": {
        **_COMMON_GROUPS,
        "prompt": ("换人补充指令（custom_prompt）", "prompt"),
        "role_desc": ("换成什么样的角色", "prompt"),
        "target_desc": ("目标角色描述", "prompt"),
        "swap_engine": ("换人引擎", "model"),
        "aspect": ("输出比例", "frame"),
        "mp": ("官方像素档位", "frame"),
        "duration_mode": ("换人时长", "frame"),
        "start_sec": ("试片起始秒", "frame"),
        "keep_background": ("保留原背景与光影", "control"),
        "background_blur": ("原片防残留柔化", "control"),
        "character_type": ("角色类型", "model"),
        "is_turnaround": ("角色图是三视图", "control"),
        "audio_mode": ("音轨策略", "output"),
        "negative_prompt": ("负向提示词", "prompt"),
        "spark_reblock_reuse": ("Spark 块序复用", "sampling"),
    },
    "std.upscale@1": {
        **_COMMON_GROUPS,
        "scale": ("放大倍率", "quality"),
        "quality": ("放大质量档", "quality"),
        "quant": ("权重精度", "quality"),
        "detail": ("细节强化 (detail 0–1)", "quality"),
        "color_fix": ("色彩校正 (color-fix)", "quality"),
        "batch_size": ("时序 Batch (0=自动 / 4k+1)", "output"),
        "overlap": ("潜空间重叠帧 (overlap)", "quality"),
        "tile": ("空域分块 (tile px, 0=关闭)", "quality"),
        "tile_overlap": ("分块重叠 (tile-overlap)", "quality"),
        "noise": ("输入注入噪点 (noise 0–2)", "quality"),
        "interval": ("关键帧步距 (interval ≥1)", "quality"),
        "pix_fmt": ("色彩格式", "output"),
    },
}

# Prompt placeholder grammar the engine (and Tela's own UI) understands.
PROMPT_SPEC: dict[str, Any] = {
    "syntax": [
        {"token": "<Picture N>", "meaning": "第 N 张参考图（1-based，按上传顺序）",
         "profiles": ["std.image.standard@1", "std.video.fl2va@1",
                      "std.swap.ref2va@1"]},
        {"token": "<Subject N>", "meaning": "第 N 个角色主体（换人场景）",
         "profiles": ["std.swap.ref2va@1"]},
        {"token": "<Shot N>", "meaning": "第 N 个分镜（多镜 shots 模式）",
         "profiles": ["std.video.fl2va@1"]},
        {"token": "<Video N>", "meaning": "第 N 段参考视频",
         "profiles": ["std.swap.ref2va@1"]},
        {"token": "<Audio N>", "meaning": "第 N 段参考音频",
         "profiles": ["std.swap.ref2va@1"]},
    ],
    "rules": [
        "正向提示词用 prompt；反向用 negative_prompt（仅 CFG > 1.0 生效）。",
        "占位符 N 从 1 开始，与 inputs 数组的上传顺序一一对应。",
        "video fl2va：首帧固定为 <Picture 1>，尾帧（若提供）为 <Picture 2>。",
        "swap：角色图是 <Picture 1>，引导视频是 <Video 1>，额外参考图从 <Picture 2> 起。",
        "提示词为纯文本，无长度硬上限；建议 ≤ 2000 字符以保证编码质量。",
        "外部件名用英文/中文皆可；引擎会按所选底座模型自行断句与编码。",
    ],
}


def param_dictionary(profile_id: str, *,
                     video_mp_enum: list[str] | None = None,
                     image_mp_enum: list[str] | None = None,
                     recipe_enum: list[str] | None = None,
                     engine_params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Full parameter dictionary for a profile.

    Combines three sources so external callers see exactly what the UI shows:
      1. TEP schema      -> accepted names, types, enums, defaults, ranges
      2. PARAM_META      -> UI label + group (granularity aligned with Tela UI)
      3. engine_params   -> engine-side defaults/enum hints (openapi), optional
    """
    schema = schema_for(profile_id, video_mp_enum=video_mp_enum,
                        image_mp_enum=image_mp_enum, recipe_enum=recipe_enum)
    prof = get_profile(profile_id)
    if not prof:
        raise KeyError(profile_id)
    meta = PARAM_META.get(profile_id, {})
    engine_params = engine_params or {}
    props = schema.get("properties", {})
    entries: list[dict[str, Any]] = []
    for name, spec in props.items():
        label, group = meta.get(name, (name, "other"))
        entry: dict[str, Any] = {
            "name": name,
            "label": label,
            "group": group,
            "type": spec.get("type", "string"),
            "required": name in (schema.get("required") or []),
            "default": spec.get("default"),
        }
        if "enum" in spec:
            entry["enum"] = spec["enum"]
        if "minimum" in spec or "maximum" in spec:
            entry["range"] = {k: spec[k] for k in ("minimum", "maximum")
                              if k in spec}
        if "minLength" in spec:
            entry["minLength"] = spec["minLength"]
        if spec.get("description"):
            entry["description"] = spec["description"]
        # Engine-side view (informational only; TEP schema wins on conflict).
        eng = engine_params.get(name)
        if isinstance(eng, dict):
            if "default" in eng and entry["default"] is None:
                entry["engine_default"] = eng["default"]
            if "enum" in eng and "enum" not in entry:
                entry["engine_enum"] = eng["enum"]
        entries.append(entry)
    groups: dict[str, list[str]] = {}
    for e in entries:
        groups.setdefault(e["group"], []).append(e["name"])
    return {
        "profile": profile_id,
        "kind": str(prof.get("kind")),
        "tiers": list(prof.get("tiers") or []),
        "params": entries,
        "groups": groups,
        "inputs": [dict(i) for i in (prof.get("inputs") or [])],
        "outputs": [dict(o) for o in (prof.get("outputs") or [])],
        "prompt_spec": PROMPT_SPEC,
    }
