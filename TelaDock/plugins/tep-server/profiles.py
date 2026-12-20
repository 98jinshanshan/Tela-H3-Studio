# -*- coding: utf-8 -*-
"""TEP-1 standard profiles: schemas, validation and Tela v0.5.3 translation.

Pure module (no FastAPI / no host import) so contract tests can exercise the
translation without a running Dock.

Mapping reference: TelaDock/docs/TEP-1_引擎标准接口协议_v1.md section 11 & 12.
"""

from __future__ import annotations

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


def _p_bool(default: Any = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "boolean"}
    if default is not None:
        schema["default"] = default
    return schema


def _p_enum(values: list[Any], default: Any = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string" if values and isinstance(values[0], str) else "number",
                              "enum": values}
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
        "recipe": _p_str(description="0.5.7 配置方案 id；服务端展开其 slots，"
                                     "显式参数优先于配方默认值"),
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
        "sampler": _p_str(description="覆盖配方采样器"),
        "steps": _p_int(minimum=0, description="覆盖配方步数（0=配方自带 knots）"),
        "cfg": _p_num(minimum=0, description="覆盖配方 CFG"),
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
    },
}

SWAP_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": [],
    "properties": {
        "prompt": _p_str("", description="换人补充指令（Tela custom_prompt）"),
        "role_desc": _p_str(""),
        "target_desc": _p_str(""),
        "duration_mode": _p_enum(["preview_5s", "full"], "preview_5s"),
        "keep_background": _p_bool(True),
        "background_blur": _p_enum(["none", "head_only", "full_body"], "none"),
        "character_type": _p_enum(["realistic", "anime"], "realistic"),
        "seed": _p_int(-1, minimum=-1),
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
        "crf": _p_int(16, minimum=0, maximum=51),
        "seed": _p_int(-1, minimum=-1),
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
            "batch_seed_mode": "random",
            "ref_images": list(inputs.get("reference_images") or []),
        }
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
            "out_name": "",
            "batch_count": 1,
            "batch_seed_mode": "random",
        }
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
