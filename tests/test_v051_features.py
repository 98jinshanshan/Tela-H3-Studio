import json
import os
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio import app as studio_app
from studio import model_registry


def _write_dummy_safetensors(path: Path, meta: dict | None = None, tensors: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header_obj = dict(tensors or {})
    if meta is not None:
        header_obj["__metadata__"] = meta
    max_end = 0
    for k, val in header_obj.items():
        if k == "__metadata__" or not isinstance(val, dict):
            continue
        offs = val.get("data_offsets")
        if isinstance(offs, list) and len(offs) == 2 and isinstance(offs[1], int):
            max_end = max(max_end, offs[1])
    raw = json.dumps(header_obj, ensure_ascii=False).encode("utf-8")
    pad = max(max_end, 16)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(raw)))
        f.write(raw)
        f.write(b"\x00" * pad)


def _write_dit_safetensors(path: Path, *, audio: bool = True, pdd_steps: int = 0) -> None:
    tensors = {
        "adaln_t_table": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
        "blocks.0.qweight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]},
    }
    if audio:
        tensors["audio_proj.weight"] = {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]}
    meta = {"pdd_steps": str(pdd_steps)} if pdd_steps > 0 else None
    _write_dummy_safetensors(path, meta=meta, tensors=tensors)
    # scan_models_directory ignores <10MB stubs in diffusion_models/
    with open(path, "r+b") as f:
        f.truncate(12 * 1024 * 1024)


def _write_lora_safetensors(path: Path, tensors: dict | None = None) -> None:
    _write_dummy_safetensors(path, tensors=tensors)
    # scan_models_directory ignores <=1MB stubs in loras/
    with open(path, "r+b") as f:
        f.truncate(2 * 1024 * 1024)


def _dummy_doc(**overrides) -> dict:
    doc = {
        "tela_exists": True,
        "tela_version": "0.5.1",
        "abi_version": 4,
        "gpu_device": 0,
        "gpu_count": 1,
        "gpu_name": "NVIDIA GeForce RTX 5090",
        "gpu_cc": 120,
        "cc_supported": True,
        "is_blackwell": True,
        "recommended_precision": "nvfp4",
        "vram_total_gb": 32.0,
        "vram_free_gb": 30.0,
        "commit_total_gb": 96.0,
        "commit_avail_gb": 70.0,
        "ram_total_gb": 64.0,
        "ram_avail_gb": 50.0,
        "models_roots": [],
    }
    doc.update(overrides)
    return doc


def _dummy_cfg(models_dir: Path, **overrides) -> dict:
    cfg = {
        "models_dir": str(models_dir),
        "vram_policy": "auto",
        "text_int4": False,
        "text_quant": "auto",
        "gpu_limit": 0,
        "comfyui_fallback": True,
        "gpu_device": 0,
    }
    cfg.update(overrides)
    return cfg


class ModelRegistryV051Tests(unittest.TestCase):
    def test_issue7_fl2va_lora_primary_filename_and_v051_catalog_entries(self):
        by_id = {m["id"]: m for m in model_registry.MODEL_CATALOG}
        fl2va = by_id["lora_lightx2v_fl2va_8step"]
        self.assertEqual(fl2va["filename"], "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors")
        self.assertIn("minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors", fl2va["alt_filenames"])
        for mid in (
            "qwen3vl_int4",
            "qwen3vl_nvfp4_awq",
            "dit_viggle_remake_swap_int4",
            "dit_viggle_remake_edit_int4",
            "dit_viggle_remake_swap_nvfp4",
            "dit_viggle_remake_edit_nvfp4",
        ):
            self.assertIn(mid, by_id)

    def test_text_encoder_header_validates_w4a8_nvfp4_and_rejects_legacy_8b(self):
        with tempfile.TemporaryDirectory() as tmp:
            te_dir = Path(tmp) / "text_encoders"

            w4a8_p = te_dir / "qwen3vl_h3_32b_w4a8.safetensors"
            _write_dummy_safetensors(
                w4a8_p,
                tensors={"model.layers.0.qweight": {"dtype": "I8", "shape": [1, 1], "data_offsets": [0, 1]}},
            )
            res_w4 = model_registry.inspect_text_encoder_header(w4a8_p, gpu_cc=89)
            self.assertTrue(res_w4["valid"], res_w4)
            self.assertEqual(res_w4["precision"], "w4a8")

            fp4_p = te_dir / "qwen3_vl_h3_nvfp4_awq.safetensors"
            _write_dummy_safetensors(
                fp4_p,
                tensors={"model.layers.0.weight_scale_2": {"dtype": "F8_E4M3", "shape": [1, 1], "data_offsets": [0, 1]}},
            )
            res_fp4_40 = model_registry.inspect_text_encoder_header(fp4_p, gpu_cc=89)
            self.assertFalse(res_fp4_40["valid"])
            res_fp4_50 = model_registry.inspect_text_encoder_header(fp4_p, gpu_cc=120)
            self.assertTrue(res_fp4_50["valid"], res_fp4_50)
            self.assertEqual(res_fp4_50["precision"], "nvfp4_awq")

            bad_p = te_dir / "qwen3_vl_h3_8b.safetensors"
            _write_dummy_safetensors(bad_p, tensors={"w": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]}})
            self.assertFalse(model_registry.inspect_text_encoder_header(bad_p, gpu_cc=120)["valid"])

    def test_scan_models_directory_multi_root_comfyui_fallback_and_refmods(self):
        with tempfile.TemporaryDirectory() as tmp:
            primary = Path(tmp) / "tela_models"
            comfy = Path(tmp) / "ComfyUI" / "models"
            (primary / "diffusion_models").mkdir(parents=True)
            _write_dit_safetensors(comfy / "diffusion_models" / "minimax-h3-ref2va-int4.safetensors")
            _write_dummy_safetensors(comfy / "refmods" / "hero_alice.safetensors", meta={"concept": "character"})

            scan = model_registry.scan_models_directory(primary, gpu_cc=89, extra_roots=[comfy])
            self.assertTrue(
                any(d["filename"] == "minimax-h3-ref2va-int4.safetensors" and d.get("from_fallback") for d in scan["available_dit"]),
                scan["available_dit"],
            )
            cat_by_id = {c["id"]: c for c in scan["catalog"]}
            self.assertTrue(cat_by_id["dit_ref2va_int4"]["installed"])
            self.assertTrue(cat_by_id["dit_ref2va_int4"]["from_fallback"])
            self.assertTrue(any(r["name"] == "hero_alice" for r in scan["available_refmods"]))

    def test_build_bundle_model_ids_defaults_and_viggle_precision(self):
        ids_50 = model_registry.build_bundle_model_ids("nvfp4", ["swap", "remake"], gpu_cc=120)
        self.assertEqual(ids_50[0], "qwen3vl_nvfp4_awq")
        self.assertIn("dit_viggle_remake_swap_nvfp4", ids_50)
        self.assertIn("dit_viggle_remake_edit_nvfp4", ids_50)

        ids_40 = model_registry.build_bundle_model_ids("int4", ["video", "remake"], gpu_cc=89)
        self.assertEqual(ids_40[0], "qwen3vl_int4")
        self.assertIn("dit_viggle_remake_swap_int4", ids_40)
        self.assertIn("dit_viggle_remake_edit_int4", ids_40)


class CompilerAndDoctorV051Tests(unittest.TestCase):
    def test_doctor_capabilities_and_chcp65001_json_parsing(self):
        caps_051 = studio_app.compute_tela_capabilities("0.5.1")
        for key in (
            "text_4bit",
            "window_warmup",
            "gpu_limit",
            "multi_video_ref",
            "inpaint",
            "refmod",
            "shots_batch",
            "comfyui_multi_root",
            "doctor_abi_v4",
        ):
            self.assertTrue(caps_051[key], key)
        self.assertFalse(caps_051["needs_upgrade"])
        self.assertFalse(studio_app.compute_tela_capabilities("0.4.21")["text_4bit"])

        noisy_json = (
            'Active code page: 65001\n'
            '{"abi_version": 4, "gpu": {"name": "RTX 5090", "cc": 120}, '
            '"models": {"roots": [{"path": "D:/ComfyUI/models", "source": "comfyui", "exists": true}], "write_dir": "D:/Models"}}'
        )
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "tela.exe"
            fake_exe.write_bytes(b"MZ")
            with patch.object(studio_app, "TELA_EXE", fake_exe), \
                 patch.object(studio_app, "check_cublas_installed", return_value=True), \
                 patch.object(studio_app.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=noisy_json, stderr="")):
                parsed, _ = studio_app._probe_tela_doctor_json(tmp, device=0, comfyui_fallback=True)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["abi_version"], 4)
        self.assertEqual(parsed["models"]["roots"][0]["source"], "comfyui")

    def test_window_blend_validation(self):
        for good in ("pin", "pin:5", "pin:auto", "pin:full", "warmup", "warmup:4", "warmup:4:5", "average", "auto"):
            val, err = studio_app._parse_window_blend(good)
            self.assertEqual(err, "", f"{good} -> {err}")
            self.assertTrue(bool(val))
        for bad in ("warmup:0", "pin:2", "invalid_blend"):
            _, err = studio_app._parse_window_blend(bad)
            self.assertTrue(bool(err), bad)

    def test_video_multiref_inpaint_shots_and_blackwell_text_quant(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_ref2va_pruned_int4_awq.safetensors")
            _write_dummy_safetensors(
                mdir / "text_encoders" / "qwen3_vl_32B_instruct_h3_w4a8.safetensors",
                tensors={"qweight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]}},
            )

            cfg = _dummy_cfg(mdir, text_quant="w4a8", gpu_limit=75)
            doc = _dummy_doc(gpu_cc=89, is_blackwell=False)
            req = studio_app.VideoGenReq(
                video_submode="multiref",
                ref_items=["clip1.mp4", "clip2.mp4", "hero.png"],
                prompt="Two actors dance <Video 1> <Video 2> <Picture 1>",
                window_mode="off",
                window_blend="warmup:4:5",
            )
            plan = studio_app.compile_video_plan(req, cfg, doc, is_preview=True)
            self.assertFalse(plan["has_errors"], plan["conflicts"])
            cmd = plan["cmd"]
            self.assertIn("--gpu-limit", cmd)
            self.assertIn("75%", cmd)
            self.assertTrue(any("--quant" == cmd[i] and "text=w4a8" in cmd[i + 1] for i in range(len(cmd) - 1)))

            # >16 video limit
            too_many = studio_app.VideoGenReq(
                video_submode="multiref",
                ref_items=[f"v{i}.mp4" for i in range(17)],
                prompt="test",
            )
            plan_many = studio_app.compile_video_plan(too_many, cfg, doc, is_preview=True)
            self.assertTrue(any(c["id"] == "too_many_videos" and c["hard"] for c in plan_many["conflicts"]))

            # Multi-video + manual window conflict
            req_win = studio_app.VideoGenReq(
                video_submode="multiref",
                ref_items=["v1.mp4", "v2.mp4"],
                prompt="test",
                window_mode="manual",
                seconds=10.0,
            )
            plan_win = studio_app.compile_video_plan(req_win, cfg, doc, is_preview=True)
            self.assertTrue(any(c["id"] == "multi_video_window_mutex" for c in plan_win["conflicts"]), plan_win["conflicts"])

            # Non-Blackwell text_quant=nvfp4 -> L0 error
            cfg_bad_nvfp4 = _dummy_cfg(mdir, text_quant="nvfp4")
            plan_bad_te = studio_app.compile_video_plan(
                studio_app.VideoGenReq(prompt="hello"),
                cfg_bad_nvfp4,
                doc,
                is_preview=True,
            )
            self.assertTrue(any(c["id"] == "text_nvfp4_requires_blackwell" and c["hard"] for c in plan_bad_te["conflicts"]), plan_bad_te["conflicts"])

            # Video inpaint + mask + facefix + canvas audio kept
            req_inp = studio_app.VideoGenReq(
                video_submode="inpaint",
                canvas_path="base.mp4",
                mask_path="mask.png",
                mask_invert=True,
                mask_grow=4,
                mask_feather=8,
                denoise=0.65,
                diff_diffusion="on",
                facefix=True,
                prompt="fix face",
                window_mode="off",
            )
            plan_inp = studio_app.compile_video_plan(req_inp, cfg, doc, audio_resolved="", is_preview=True)
            self.assertFalse(plan_inp["has_errors"], plan_inp["conflicts"])
            inp_cmd = plan_inp["cmd"]
            self.assertIn("--canvas", inp_cmd)
            self.assertIn("--mask", inp_cmd)
            self.assertIn("mask.png:invert:grow=4:feather=8", inp_cmd)
            self.assertIn("--facefix", inp_cmd)
            self.assertIn("base.mp4", inp_cmd)

            # Storyboard --shots
            req_shots = studio_app.VideoGenReq(
                video_submode="shots",
                shots=[{"prompt": "shot 1", "seconds": 3.0, "chain": False}, {"prompt": "shot 2", "seconds": 4.0, "chain": True}],
                refmods=["hero_alice:0.9"],
                window_mode="off",
            )
            plan_shots = studio_app.compile_video_plan(req_shots, cfg, doc, shots_arg="@shots.json", is_preview=True)
            self.assertFalse(plan_shots["has_errors"], plan_shots["conflicts"])
            self.assertIn("--shots", plan_shots["cmd"])
            self.assertIn("@shots.json", plan_shots["cmd"])
            self.assertIn("--refmod", plan_shots["cmd"])
            self.assertEqual(plan_shots["effective"]["shots_count"], 2)

    def test_still_inpaint_selects_ref2va_and_viggle_refmod_pins_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_image_int4_awq.safetensors", audio=False, pdd_steps=6)
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_ref2va_pruned_int4_awq.safetensors")
            _write_dit_safetensors(mdir / "diffusion_models" / "viggle-remake-swap-int4.safetensors")
            _write_dit_safetensors(mdir / "diffusion_models" / "viggle-remake-edit-int4.safetensors")
            _write_dummy_safetensors(mdir / "loras" / "pika_video_ref2v_lora_weights.safetensors")
            _write_dummy_safetensors(
                mdir / "text_encoders" / "qwen3_vl_32B_instruct_h3_w4a8.safetensors",
                tensors={"qweight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]}},
            )
            cfg = _dummy_cfg(mdir)
            doc = _dummy_doc(gpu_cc=89, is_blackwell=False)

            # Still inpaint MUST pick Ref2VA instead of H3-Image
            img_req = studio_app.ImageGenReq(
                image_submode="inpaint",
                canvas_path="photo.png",
                mask_path="face_mask.png",
                denoise=0.7,
                facefix=True,
                prompt="crisp portrait details",
            )
            img_plan = studio_app.compile_image_plan(img_req, cfg, doc, is_preview=True)
            self.assertFalse(img_plan["has_errors"], img_plan["conflicts"])
            self.assertIn("ref2va", img_plan["effective"]["checkpoint"].lower())
            self.assertIn("--canvas", img_plan["cmd"])
            self.assertIn("--facefix", img_plan["cmd"])

            # Viggle swap with RefMod and zero raw PNGs succeeds
            swap_refmod = studio_app.SwapGenReq(
                swap_engine="viggle_swap",
                role_image="",
                refmods=["hero_alice:1.0"],
                guide_video="dance.mp4",
            )
            swap_plan = studio_app.compile_swap_plan(swap_refmod, cfg, doc, clip_dur=5.0, target_size="720x1280", is_preview=True)
            self.assertFalse(swap_plan["has_errors"], swap_plan["conflicts"])
            self.assertIn("--refmod", swap_plan["cmd"])
            self.assertIn("viggle-remake-swap-int4", swap_plan["effective"]["checkpoint"])

            # Viggle edit with pins="0,2" but only 1 raw PNG (RefMod doesn't occupy pins!) -> error
            swap_bad_pins = studio_app.SwapGenReq(
                swap_engine="viggle_edit",
                role_image="pin0.png",
                refmods=["hero_alice:1.0"],
                pins="0,2",
                guide_video="dance.mp4",
                custom_prompt="turn neon",
            )
            bad_pins_plan = studio_app.compile_swap_plan(swap_bad_pins, cfg, doc, clip_dur=5.0, target_size="720x1280", is_preview=True)
            self.assertTrue(any(c["id"] == "pins_count_mismatch" and c["hard"] for c in bad_pins_plan["conflicts"]), bad_pins_plan["conflicts"])

    def test_worker_build_refmod_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            ref_img = Path(tmp) / "alice.png"
            ref_img.write_bytes(b"\x89PNG\r\n")
            recorded = []

            def fake_run_cmd(cmd, **kwargs):
                recorded.append(cmd)
                out_file = mdir / "refmods" / "alice_pack.safetensors"
                _write_dummy_safetensors(out_file)
                return 0

            req = studio_app.RefModBuildReq(
                name="alice_pack",
                concept="character",
                retention="strongly_retained",
                dtype="bf16",
                ref_items=[str(ref_img)],
            )
            with patch.object(studio_app.TASKS, "run_cmd", side_effect=fake_run_cmd), \
                 patch.object(studio_app.TASKS, "log"):
                res = studio_app._worker_build_refmod(req, _dummy_cfg(mdir), _dummy_doc())
            self.assertTrue(res["ok"])
            self.assertEqual(res["refmod_name"], "alice_pack")
            self.assertIn("refmod", recorded[0])
            self.assertIn("--concept", recorded[0])
            self.assertIn("character", recorded[0])


class FfmpegAndPathInstallerTests(unittest.TestCase):
    def _build_fake_ffmpeg_zip(self, zip_path: Path, include_traversal: bool = False) -> None:
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("ffmpeg-master-latest-win64-gpl/bin/ffmpeg.exe", b"MZ_FFMPEG")
            zf.writestr("ffmpeg-master-latest-win64-gpl/bin/ffprobe.exe", b"MZ_FFPROBE")
            zf.writestr("ffmpeg-master-latest-win64-gpl/bin/ffplay.exe", b"MZ_FFPLAY")
            if include_traversal:
                zf.writestr("../outside_evil.exe", b"EVIL")

    def test_extract_ffmpeg_zip_validates_libx264_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zpath = root / "ffmpeg.zip"
            bdir = root / "bin"
            self._build_fake_ffmpeg_zip(zpath, include_traversal=True)

            with patch.object(
                studio_app,
                "_probe_exe_output",
                side_effect=[(True, "V..... libx264 H.264 / AVC"), (True, "ffprobe version 7.1")],
            ):
                ok = studio_app._extract_ffmpeg_zip_to_bin(zpath, bdir)
            self.assertTrue(ok)
            self.assertTrue((bdir / "ffmpeg.exe").is_file())
            self.assertTrue((bdir / "ffprobe.exe").is_file())
            self.assertFalse((root / "outside_evil.exe").exists())

            (bdir / "ffmpeg.exe").write_bytes(b"GOOD_OLD")
            with patch.object(
                studio_app,
                "_probe_exe_output",
                side_effect=[(True, "V..... mpeg4"), (True, "ffprobe")],
            ):
                ok_bad = studio_app._extract_ffmpeg_zip_to_bin(zpath, bdir)
            self.assertFalse(ok_bad)
            self.assertEqual((bdir / "ffmpeg.exe").read_bytes(), b"GOOD_OLD")

    def test_persistent_windows_path_and_probe_capabilities(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            store = {"Path": (r"C:\Windows\System32;%USERPROFILE%\bin", 2)}

            class FakeKey:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False

            fake_winreg = SimpleNamespace(
                HKEY_CURRENT_USER="HKCU",
                REG_SZ=1,
                REG_EXPAND_SZ=2,
                OpenKey=lambda root, sub: FakeKey(),
                CreateKey=lambda root, sub: FakeKey(),
                QueryValueEx=lambda k, name: store[name],
                SetValueEx=lambda k, name, res, rtype, val: store.__setitem__(name, (val, rtype)),
            )

            with patch.dict("sys.modules", {"winreg": fake_winreg}), \
                 patch.dict(os.environ, {"PATH": r"C:\Windows\System32"}), \
                 patch.object(studio_app.os, "name", "nt"):
                added = studio_app.add_dir_to_persistent_windows_path(fake_bin)
                self.assertTrue(added)
                self.assertIn(str(fake_bin), store["Path"][0])
                self.assertEqual(store["Path"][1], 2)
                self.assertTrue(studio_app._is_dir_in_windows_user_path(fake_bin))

                prev_val = store["Path"][0]
                studio_app.add_dir_to_persistent_windows_path(str(fake_bin).upper() + "\\")
                self.assertEqual(store["Path"][0], prev_val)


class AntiRepetitionAndReleaseV041Tests(unittest.TestCase):
    def test_five_ref_15s_20s_locks_single_pass_and_blocks_unsafe_false_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax-h3-ref2va-int4.safetensors")
            cfg = _dummy_cfg(mdir)
            doc_24g = _dummy_doc(vram_total_gb=24.0, vram_free_gb=22.0, gpu_cc=89, is_blackwell=False)
            doc_16g = _dummy_doc(vram_total_gb=16.0, vram_free_gb=14.0, gpu_cc=89, is_blackwell=False)

            for doc_case, mp_case, sec_list in (
                (doc_24g, "0.98", (15.0, 20.0)),
                (doc_16g, "0.5", (15.0, 20.0)),
                (doc_16g, "0.98", (15.0,)),
            ):
                for sec in sec_list:
                    req = studio_app.VideoGenReq(
                        video_submode="multiref",
                        ref_items=[f"ref{i}.png" for i in range(5)],
                        prompt="Cinematographic tracking shot of <Picture 1> through the rain.",
                        seconds=sec,
                        mp=mp_case,
                        window_mode="auto",
                    )
                    plan = studio_app.compile_video_plan(req, cfg, doc_case, is_preview=True)
                    self.assertFalse(plan["has_errors"], plan["conflicts"])
                    self.assertFalse(plan["effective"]["use_window"])
                    self.assertTrue(plan["vram_plan"]["single_pass_locked"], plan["vram_plan"])
                    cmd = plan["cmd"]
                    self.assertIn("--vram-budget", cmd)
                    self.assertIn("--window-frames", cmd)
                    wf_val = int(cmd[cmd.index("--window-frames") + 1])
                    self.assertGreaterEqual(wf_val, plan["effective"]["frames"])
                    self.assertEqual((wf_val - 5) % 17, 0)

            # Heavy 16G 0.98MP 20s / 8G 1.5MP 20s with 5 refs exceeds single-pass stream floor -> never lock & never claim green ok
            doc_8g = _dummy_doc(vram_total_gb=8.0, vram_free_gb=6.8, commit_avail_gb=48.0, gpu_cc=89, is_blackwell=False)
            for doc_tight, mp_tight, sec_tight in ((doc_16g, "0.98", 20.0), (doc_8g, "1.5", 20.0)):
                req_heavy = studio_app.VideoGenReq(
                    video_submode="multiref",
                    ref_items=[f"ref{i}.png" for i in range(5)],
                    prompt="Heavy shot",
                    seconds=sec_tight,
                    mp=mp_tight,
                    window_mode="auto",
                )
                heavy_plan = studio_app.compile_video_plan(req_heavy, cfg, doc_tight, is_preview=True)
                self.assertFalse(heavy_plan["vram_plan"]["single_pass_locked"])
                self.assertNotIn("--window-frames", heavy_plan["cmd"])
                self.assertNotEqual(heavy_plan["vram_plan"]["level"], "ok")
                self.assertTrue(
                    any(c["id"] in ("small_vram_single_pass_tight", "tela_auto_window_risk") for c in heavy_plan["conflicts"]),
                    heavy_plan["conflicts"],
                )

            # Multi-video ref (>=2 videos) MUST never emit --window-frames
            req_mv = studio_app.VideoGenReq(
                video_submode="multiref",
                ref_items=["clip1.mp4", "clip2.mp4"],
                prompt="Two actors walk",
                seconds=15.0,
                window_mode="off",
            )
            mv_plan = studio_app.compile_video_plan(req_mv, cfg, doc_16g, is_preview=True)
            self.assertNotIn("--window-frames", mv_plan["cmd"])

    def test_long_video_30s_60s_120s_auto_beats_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax-h3-ref2va-int4.safetensors")
            cfg = _dummy_cfg(mdir)
            doc = _dummy_doc()

            for sec in (30.0, 60.0, 120.0):
                rec = studio_app.recommend_long_video_beats(sec)
                self.assertGreaterEqual(rec, 4 if sec == 30.0 else 9)
                self.assertEqual(studio_app._detect_requested_window_beats("One continuous street shot", sec), rec)

                # Unsplit long video -> L4 error + 1-click AI split fix
                req_bad = studio_app.VideoGenReq(prompt="One continuous shot", seconds=sec, window_mode="auto")
                bad_plan = studio_app.compile_video_plan(req_bad, cfg, doc, is_preview=True)
                self.assertTrue(bad_plan["has_errors"], bad_plan["conflicts"])
                self.assertTrue(any(c["id"] == "long_video_requires_prompt_beats" and c["hard"] for c in bad_plan["conflicts"]))

                # Properly split with recommended || beats -> valid multi-window with <=209f per window
                split_prompt = " || ".join(f"Beat {i + 1} progression" for i in range(rec))
                req_ok = studio_app.VideoGenReq(prompt=split_prompt, seconds=sec, window_mode="auto")
                ok_plan = studio_app.compile_video_plan(req_ok, cfg, doc, is_preview=True)
                self.assertFalse(ok_plan["has_errors"], ok_plan["conflicts"])
                self.assertTrue(ok_plan["effective"]["use_window"])
                self.assertLessEqual(ok_plan["effective"]["window_frames"], studio_app.MAX_RECOMMENDED_WINDOW_FRAMES)

            # Too few || beats on 60s -> window > 532f -> blocked
            req_few = studio_app.VideoGenReq(prompt="First half || Second half", seconds=60.0, window_mode="auto")
            few_plan = studio_app.compile_video_plan(req_few, cfg, doc, is_preview=True)
            self.assertTrue(any(c["id"] == "window_per_beat_too_long" and c["hard"] for c in few_plan["conflicts"]), few_plan["conflicts"])

    def test_runtime_auto_window_log_warning_and_v041_version_sync(self):
        tm = studio_app.TaskManager()
        tm.log("tela: context windowing enabled (single-pass needs ~14.8 GiB > 12.0 GiB VRAM budget; 4 windows of 141f, blend=auto).")
        tm.log("tela: warning: prompt has 1 beats for 4 context windows (using the full prompt for all 4 windows).")
        joined = "\n".join(tm.history)
        self.assertIn("context windowing enabled", joined)
        self.assertIn("自动切分了时间窗", joined)
        self.assertIn("多出窗口将复用原提示词", joined)

        root = Path(__file__).resolve().parents[1]
        self.assertEqual(studio_app.STUDIO_VERSION, "0.4.5")
        self.assertEqual(studio_app.RECOMMENDED_TELA_VERSION, "0.5.1")
        self.assertEqual(studio_app.BEST_TELA_VERSION, "0.5.18")
        bat_txt = (root / "启动Tela创作中台.bat").read_text(encoding="utf-8")
        self.assertIn("Tela Studio v0.4.5", bat_txt)
        for loc in ("en.json", "zh-CN.json", "zh-TW.json"):
            data = json.loads((root / "studio/static/locales" / loc).read_text(encoding="utf-8"))
            self.assertIn("v0.4.5", data["bootstrap.title"], loc)

    def test_storyboard_shots_first_last_frame_refmod_and_ref_mutex(self):
        norm, errs = studio_app._normalize_shots_payload([
            {
                "prompt": "Shot 1 open",
                "seconds": 4.0,
                "chain": False,
                "first_frame": "s1_first.png",
                "refmod": ["alice:0.9", {"name": "park_scene", "strength": 0.75}],
            },
            {
                "prompt": "Shot 2 close",
                "seconds": 5.0,
                "chain": True,
                "last_frame": "s2_last.png",
            },
        ])
        self.assertEqual(errs, [])
        self.assertEqual(norm[0]["first_frame"], "s1_first.png")
        self.assertEqual(norm[0]["refmod"], ["alice:0.9", "park_scene:0.75"])
        self.assertEqual(norm[1]["last_frame"], "s2_last.png")

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax-h3-fl2va-int4.safetensors")
            cfg = _dummy_cfg(mdir)
            doc = _dummy_doc()
            req = studio_app.VideoGenReq(
                video_submode="shots",
                first_frame="open.png",
                last_frame="close.png",
                refmods=["alice:0.9"],
                shots=norm,
                window_mode="off",
            )
            plan = studio_app.compile_video_plan(req, cfg, doc, shots_arg="@shots.json", is_preview=True)
            self.assertFalse(plan["has_errors"], plan["conflicts"])
            cmd = plan["cmd"]
            self.assertIn("--first-frame", cmd)
            self.assertIn("open.png", cmd)
            self.assertIn("--last-frame", cmd)
            self.assertIn("close.png", cmd)
            self.assertIn("--refmod", cmd)
            self.assertIn("--shots", cmd)

            bad_req = studio_app.VideoGenReq(
                video_submode="shots",
                first_frame="open.png",
                shots=[{"prompt": "Conflicting shot", "seconds": 4.0, "ref": ["ref1.png"]}],
                window_mode="off",
            )
            bad_plan = studio_app.compile_video_plan(bad_req, cfg, doc, is_preview=True)
            self.assertTrue(
                any(c["id"] == "shot_ref_frame_mutex" and c["hard"] for c in bad_plan["conflicts"]),
                bad_plan["conflicts"],
            )


class ReleaseV043AndTela058Tests(unittest.TestCase):
    def test_v058_capabilities_doctor_build_and_cuda13_detection(self):
        caps_058 = studio_app.compute_tela_capabilities("0.5.8")
        for key in (
            "res_multistep",
            "multistep_samplers",
            "multi_audio_ref",
            "multi_video_window",
            "pins_none",
            "window_ref_scope",
            "anyflow2",
            "sub4gb_vram",
            "doctor_abi_v5",
        ):
            self.assertTrue(caps_058[key], key)
        self.assertFalse(caps_058["needs_upgrade"])
        self.assertTrue(caps_058["recommend_upgrade_best"])

        caps_0518 = studio_app.compute_tela_capabilities("0.5.18")
        for key in ("text_nvfp4_ampere", "shot_ref_with_frames", "vae_audio_auto"):
            self.assertTrue(caps_0518[key], key)
        self.assertFalse(caps_0518["recommend_upgrade_best"])

        caps_051 = studio_app.compute_tela_capabilities("0.5.1")
        self.assertFalse(caps_051["needs_upgrade"])
        self.assertTrue(caps_051["recommend_upgrade_best"])
        self.assertFalse(caps_051["multistep_samplers"])

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            (fake_bin / "cudart64_13.dll").write_bytes(b"MZ")
            (fake_bin / "cublasLt64_13.dll").write_bytes(b"MZ")
            with patch.object(studio_app, "BIN_DIR", fake_bin), \
                 patch.object(studio_app, "inject_nvidia_cuda_paths", return_value=[]):
                details = studio_app.check_cuda_runtime_details()
            self.assertTrue(details["ok"], details)
            self.assertEqual(details["toolkit"], "cu13")
            self.assertEqual(details["missing_dlls"], [])

    def test_v058_model_catalog_anyflow2_fasth3_omni_and_lokr_headers(self):
        by_id = {m["id"]: m for m in model_registry.MODEL_CATALOG}
        for mid in ("dit_fasth3_omni_int8", "lora_anyflow2_ref2va_4step", "lora_anyflow2_t2va_4step"):
            self.assertIn(mid, by_id, mid)

        self.assertEqual(studio_app.infer_ckpt_role("fasth3_omniref_8step_pruned_int8_convrot.safetensors"), "ref2va")
        self.assertEqual(studio_app.infer_lora_family("anyflow2_h3_t2va_33b_4step_bf16.safetensors"), "anyflow2")
        self.assertEqual(studio_app.infer_lora_role("anyflow2_h3_t2va_33b_4step_bf16.safetensors"), "fl2va")

        with tempfile.TemporaryDirectory() as tmp:
            lokr_p = Path(tmp) / "h3_style_lokr.safetensors"
            _write_dummy_safetensors(
                lokr_p,
                tensors={
                    "blocks.0.attn.qkv.lokr_w1": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]},
                    "blocks.0.attn.qkv.lokr_w2": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]},
                },
            )
            res = model_registry.inspect_h3_lora_header(lokr_p)
            self.assertTrue(res["valid_tela_lora"], res)

            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "fasth3_omniref_8step_pruned_int8_convrot.safetensors", pdd_steps=8)
            _write_lora_safetensors(
                mdir / "loras" / "anyflow2_h3_t2va_33b_4step_bf16.safetensors",
                tensors={"blocks.0.attn.lora_A.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}},
            )
            scan = model_registry.scan_models_directory(mdir, gpu_cc=120)
            self.assertTrue(any(d["filename"] == "fasth3_omniref_8step_pruned_int8_convrot.safetensors" and d["role"] == "ref2va" for d in scan["available_dit"]))
            self.assertTrue(any(l["filename"] == "anyflow2_h3_t2va_33b_4step_bf16.safetensors" and l["role"] == "fl2va" for l in scan["available_loras"]))

    def test_v058_samplers_multistep_blend_and_anyflow2_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax-h3-fl2va-int4.safetensors")
            _write_dit_safetensors(mdir / "diffusion_models" / "fasth3_omniref_8step_pruned_int8_convrot.safetensors", pdd_steps=8)
            _write_lora_safetensors(
                mdir / "loras" / "anyflow2_h3_t2va_33b_4step_bf16.safetensors",
                tensors={"blocks.0.attn.lora_A.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}},
            )
            cfg = _dummy_cfg(mdir)
            doc_058 = _dummy_doc(tela_version="0.5.8", abi_version=5)
            doc_051 = _dummy_doc(tela_version="0.5.1", abi_version=4)

            # er_sde blocked on 0.5.1, allowed on 0.5.8 in single-pass or pin blend, blocked on average/warmup blend
            req_er_old = studio_app.VideoGenReq(lora="none", sampler="er_sde", steps=25, prompt="Sunset")
            old_plan = studio_app.compile_video_plan(req_er_old, cfg, doc_051, is_preview=True)
            self.assertTrue(any(c["id"] == "sampler_requires_055" and c["hard"] for c in old_plan["conflicts"]))

            req_er_bad_blend = studio_app.VideoGenReq(
                lora="none",
                sampler="er_sde",
                steps=25,
                window_mode="manual",
                window_blend="average",
                seconds=10.0,
                prompt="Beat 1 || Beat 2",
            )
            bad_blend = studio_app.compile_video_plan(req_er_bad_blend, cfg, doc_058, is_preview=True)
            self.assertTrue(any(c["id"] == "multistep_window_blend_pin_only" and c["hard"] for c in bad_blend["conflicts"]))

            req_er_pin = req_er_bad_blend.model_copy(update={"window_blend": "pin"})
            ok_pin = studio_app.compile_video_plan(req_er_pin, cfg, doc_058, is_preview=True)
            self.assertFalse(ok_pin["has_errors"], ok_pin["conflicts"])
            self.assertIn("er_sde", ok_pin["cmd"])

            # FastH3 Omni 8-step native should NOT trigger native_too_few_steps at 8 steps
            req_omni = studio_app.VideoGenReq(
                checkpoint="fasth3_omniref_8step_pruned_int8_convrot.safetensors",
                lora="none",
                sampler="euler",
                steps=8,
                prompt="Portrait speaking cleanly",
            )
            omni_plan = studio_app.compile_video_plan(req_omni, cfg, doc_058, is_preview=True)
            self.assertFalse(omni_plan["has_errors"], omni_plan["conflicts"])

            # AnyFlow 2.0 4-step recipe
            req_af = studio_app.VideoGenReq(lora="auto_anyflow2", prompt="Calm ocean wave")
            af_plan = studio_app.compile_video_plan(req_af, cfg, doc_058, is_preview=True)
            self.assertFalse(af_plan["has_errors"], af_plan["conflicts"])
            self.assertIn("12/3", af_plan["cmd"])
            self.assertIn("4", af_plan["cmd"])

            # ComfyUI KSamplerSelect preserves res_multistep on 0.4.3+
            wf_json = json.dumps({
                "1": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
            })
            parsed_cf = studio_app._parse_comfy_workflow_json(wf_json, str(mdir))
            self.assertEqual(parsed_cf["params"]["sampler"], "res_multistep")

    def test_v058_multi_audio_multi_video_window_ref_scope_pins_none_and_3gb_vram(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax-h3-ref2va-int4.safetensors")
            _write_dit_safetensors(mdir / "diffusion_models" / "viggle-remake-swap-int4.safetensors")
            cfg = _dummy_cfg(mdir)
            doc_058 = _dummy_doc(tela_version="0.5.8", abi_version=5)
            doc_051 = _dummy_doc(tela_version="0.5.1", abi_version=4)

            # Multi-audio (<Audio 1..2>) + multi-video windowing + :w0 scoping allowed on 0.5.8
            req_ma = studio_app.VideoGenReq(
                video_submode="multiref",
                ref_items=["speaker1.png:w0-2", "clip1.mp4:0.23mp:w0", "clip2.mp4", "v1.wav", "v2.wav"],
                prompt="Two speakers talking <Video 1> || Continuation <Picture 1> <Audio 1> <Audio 2>",
                audio_mode="forced",
                window_mode="manual",
                window_blend="warmup:4:5",
                seconds=10.0,
            )
            ma_plan = studio_app.compile_video_plan(req_ma, cfg, doc_058, is_preview=True)
            self.assertFalse(ma_plan["has_errors"], ma_plan["conflicts"])
            cmd = ma_plan["cmd"]
            self.assertIn("speaker1.png:0.5mp:w0-2" if False else "speaker1.png:0.92mp:w0-2", cmd)
            self.assertIn("clip1.mp4:0.23mp:w0", cmd)
            self.assertIn("v1.wav", cmd)
            self.assertIn("v2.wav", cmd)
            self.assertEqual(ma_plan["effective"]["audio_arg"], "generate")
            self.assertTrue(any(c["id"] == "multi_audio_forced_conflict" for c in ma_plan["conflicts"]))

            # Same :w0 scope on 0.5.1 is blocked at L0
            old_scope_plan = studio_app.compile_video_plan(req_ma, cfg, doc_051, is_preview=True)
            self.assertTrue(any(c["id"] == "ref_window_scope_requires_055" and c["hard"] for c in old_scope_plan["conflicts"]))

            # --pins none,0 allowed on 0.5.8, blocked on 0.5.1
            req_pins = studio_app.SwapGenReq(
                swap_engine="viggle_swap",
                role_image="sheet.png",
                extra_ref_images=["pin0.png"],
                guide_video="guide.mp4",
                pins="none,0",
            )
            pins_ok = studio_app.compile_swap_plan(req_pins, cfg, doc_058, is_preview=True)
            self.assertFalse(pins_ok["has_errors"], pins_ok["conflicts"])
            self.assertIn("--pins", pins_ok["cmd"])
            self.assertIn("none,0", pins_ok["cmd"])

            pins_old = studio_app.compile_swap_plan(req_pins, cfg, doc_051, is_preview=True)
            self.assertTrue(any(c["id"] == "pins_none_requires_055" and c["hard"] for c in pins_old["conflicts"]))

            # 3 GB VRAM floor unlocked for tela >= 0.5.7
            vp_058 = studio_app.compute_vram_budget_presets(6.0, 4.5, tela_version="0.5.8")
            self.assertEqual(vp_058["min_custom_gb"], 3.0)
            self.assertEqual(vp_058["low_flag"], "3gb")


class ReleaseV045AndTela0518Tests(unittest.TestCase):
    def test_v0518_ampere_nvfp4_awq_and_shot_ref_with_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_fl2va_pruned_int8_convrot.safetensors")
            te_path = mdir / "text_encoders" / "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
            _write_dummy_safetensors(te_path, tensors={"model.layers.0.weight_scale_2": [1]})

            old_res = model_registry.inspect_text_encoder_header(te_path, gpu_cc=86, allow_ampere_nvfp4=False)
            self.assertFalse(old_res["valid"])
            new_res = model_registry.inspect_text_encoder_header(te_path, gpu_cc=86, allow_ampere_nvfp4=True)
            self.assertTrue(new_res["valid"], new_res)

            cfg_nv = _dummy_cfg(mdir, text_quant="nvfp4")
            doc_ada_0518 = _dummy_doc(tela_version="0.5.18", abi_version=5, gpu_cc=89, gpu_name="RTX 4090", is_blackwell=False)
            plan_te = studio_app.compile_video_plan(studio_app.VideoGenReq(prompt="hello"), cfg_nv, doc_ada_0518, is_preview=True)
            self.assertFalse(any(c["id"] == "text_nvfp4_requires_blackwell" for c in plan_te["conflicts"]), plan_te["conflicts"])

            cfg_a8 = _dummy_cfg(mdir, text_quant="nvfp4a8")
            plan_a8 = studio_app.compile_video_plan(studio_app.VideoGenReq(prompt="hello"), cfg_a8, doc_ada_0518, is_preview=True)
            self.assertTrue(any(c["id"] == "text_nvfp4_requires_blackwell" and c["hard"] for c in plan_a8["conflicts"]))

            # tela >= 0.5.13 unlocks combining first_frame + ref in Storyboard shots (#163)
            req_mix = studio_app.VideoGenReq(
                video_submode="shots",
                first_frame="open.png",
                shots=[{"prompt": "Mixed shot", "seconds": 4.0, "ref": ["ref1.png"]}],
                window_mode="off",
            )
            plan_0518 = studio_app.compile_video_plan(req_mix, _dummy_cfg(mdir), _dummy_doc(tela_version="0.5.18"), is_preview=True)
            self.assertFalse(any(c["id"] == "shot_ref_frame_mutex" for c in plan_0518["conflicts"]), plan_0518["conflicts"])

    def test_bug1_storyboard_pika_follow_shot1_and_refmod_routing(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_fl2va_pruned_int8_convrot.safetensors")
            _write_dit_safetensors(mdir / "diffusion_models" / "minimax_h3_ref2va_pruned_int8_convrot.safetensors")
            _write_lora_safetensors(mdir / "loras" / "pika_h3_flex_fl2v_lora.safetensors", {"blocks.0.attn.lora_down.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}})
            _write_lora_safetensors(mdir / "loras" / "pika_h3_flex_ref2v_lora.safetensors", {"blocks.0.attn.lora_down.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}})
            _write_dummy_safetensors(mdir / "refmods" / "scene_a.safetensors", meta={"concept": "scene"}, tensors={"image_latent": [1]})

            cfg = _dummy_cfg(mdir)
            doc = _dummy_doc(tela_version="0.5.18")

            # Mode 2 (RefMod storyboard) routes to Ref2VA + Pika Ref2VA LoRA
            req_m2 = studio_app.VideoGenReq(
                video_submode="shots",
                lora="pika_h3_flex_fl2v_lora.safetensors",
                shots=[
                    {"prompt": "Shot 1 wide", "seconds": 4.0, "refmod": ["scene_a"]},
                    {"prompt": "Shot 2 closeup", "seconds": 4.0, "refmod": ["scene_a"]},
                ],
                window_mode="off",
            )
            plan_m2 = studio_app.compile_video_plan(req_m2, cfg, doc, is_preview=True)
            self.assertEqual(plan_m2["effective"]["ckpt_role"], "ref2va")
            self.assertEqual(plan_m2["effective"]["lora"], "pika_h3_flex_ref2v_lora.safetensors")
            self.assertIn(studio_app.PIKA_6STEP_KNOTS, plan_m2["cmd"])

            # Shot 2+ cfg follows Shot 1 cfg when shots_follow_first=True
            norm, errs = studio_app._normalize_shots_payload(
                [
                    {"prompt": "One", "seconds": 4.0, "cfg": 1.0},
                    {"prompt": "Two", "seconds": 4.0, "cfg": 7.5},
                ],
                shots_follow_first=True,
            )
            self.assertEqual(errs, [])
            self.assertEqual(norm[0]["cfg"], 1.0)
            self.assertEqual(norm[1]["cfg"], 1.0)

    def test_bug2_refmod_delete_endpoint_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            rm_file = mdir / "refmods" / "hero.safetensors"
            _write_dummy_safetensors(rm_file, meta={"concept": "character"}, tensors={"image_latent": [1]})
            cfg = {"models_dir": str(mdir), "comfyui_fallback": True}

            res = studio_app._delete_refmod_file("hero", cfg)
            self.assertTrue(res["ok"])
            self.assertFalse(rm_file.exists())

            with self.assertRaises(studio_app.HTTPException) as ctx404:
                studio_app._delete_refmod_file("hero", cfg)
            self.assertEqual(ctx404.exception.status_code, 404)

            with self.assertRaises(studio_app.HTTPException) as ctx400:
                studio_app._delete_refmod_file("../escape", cfg)
            self.assertEqual(ctx400.exception.status_code, 400)

            # Read-only external fallback RefMod must NOT be deleted
            fb_dir = Path(tmp) / "comfy_models"
            fb_rm = fb_dir / "refmods" / "external_rm.safetensors"
            _write_dummy_safetensors(fb_rm, meta={"concept": "character"}, tensors={"image_latent": [1]})
            with patch.object(studio_app, "get_cached_doctor", return_value={"gpu_cc": 120, "tela_version": "0.5.18"}), \
                 patch.object(studio_app, "_fallback_model_roots", return_value=[fb_dir]):
                with self.assertRaises(studio_app.HTTPException) as ctx_fb:
                    studio_app._delete_refmod_file("external_rm", cfg)
                self.assertEqual(ctx_fb.exception.status_code, 400)
                self.assertTrue(fb_rm.is_file())

    def test_issues_16_18_19_20_fixes(self):
        # #19: CUDA_DEVICE_ORDER=PCI_BUS_ID in runtime env
        env = studio_app._tela_runtime_env({"comfyui_fallback": True})
        self.assertEqual(env.get("CUDA_DEVICE_ORDER"), "PCI_BUS_ID")

        # #18: Tsinghua -> official PyPI fallback
        calls: list[list[str]] = []

        def fake_run_cmd(cmd, **kw):
            calls.append(list(cmd))
            return 1 if len(calls) == 1 else 0

        with patch.object(studio_app.TASKS, "run_cmd", side_effect=fake_run_cmd), \
             patch.object(studio_app.TASKS, "log"):
            rc = studio_app._pip_install_with_pypi_fallback(["modelscope"], desc="SDK", upgrade=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn("https://pypi.tuna.tsinghua.edu.cn/simple", calls[0])
        self.assertIn("https://pypi.org/simple", calls[1])

        # #16: Recursive subfolder scan without hardlink writes + CLI nested path pass-through
        with tempfile.TemporaryDirectory() as tmp:
            comfy = Path(tmp) / "ComfyUI" / "models"
            nested_ckpt = comfy / "diffusion_models" / "H3" / "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
            nested_lora = comfy / "loras" / "H3" / "pika_h3_flex_fl2v_lora.safetensors"
            nested_te = comfy / "text_encoders" / "H3" / "qwen3vl_32b_minimax_h3_int4.safetensors"
            _write_dit_safetensors(nested_ckpt)
            _write_lora_safetensors(nested_lora, {"blocks.0.attn.lora_down.weight": {"dtype": "BF16", "shape": [2, 2], "data_offsets": [0, 8]}})
            _write_dummy_safetensors(nested_te, tensors={"model.q_weight": {"dtype": "I8", "shape": [2], "data_offsets": [0, 2]}})
            _write_dummy_safetensors(comfy / "vae" / "minimax_h3_video_vae_int8_convrot.safetensors")
            _write_dummy_safetensors(comfy / "vae" / "minimax_h3_audio_vae_fp32.safetensors")

            with patch.object(studio_app, "CONFIG_FILE", Path(tmp) / "config.json"), \
                 patch.object(studio_app, "set_persistent_env_models"), \
                 patch.object(studio_app, "inject_nvidia_cuda_paths"), \
                 patch.object(studio_app, "run_tela_doctor", return_value=_dummy_doc(tela_version="0.5.18")):
                setup_res = studio_app.api_setup_comfyui(studio_app.ComfySetupReq(path=str(comfy)))
            self.assertTrue(setup_res["ok"])
            self.assertEqual(setup_res["linked_count"], 0)
            self.assertFalse((comfy / "diffusion_models" / nested_ckpt.name).exists())
            self.assertFalse((comfy / "loras" / nested_lora.name).exists())

            plan = studio_app.compile_video_plan(
                studio_app.VideoGenReq(prompt="hello", checkpoint="H3/minimax_h3_fl2va_pruned_int8_convrot.safetensors", lora="H3/pika_h3_flex_fl2v_lora.safetensors"),
                _dummy_cfg(comfy),
                _dummy_doc(tela_version="0.5.18"),
                is_preview=True,
            )
            self.assertEqual(plan["cmd"][plan["cmd"].index("--checkpoint") + 1], str(nested_ckpt))
            lora_arg = plan["cmd"][plan["cmd"].index("--lora") + 1]
            self.assertTrue(lora_arg.startswith(str(nested_lora).replace("\\", "/")), lora_arg)

            # #20: PNG dimensions + JPEG EXIF portrait rotation + gallery dimensions
            import struct
            png_p = Path(tmp) / "portrait_img.png"
            png_bytes = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 720, 1280) + b"\x08\x02\x00\x00\x00"
            png_p.write_bytes(png_bytes)
            m_png = studio_app.probe_media_file(png_p)
            self.assertTrue(m_png["probed"])
            self.assertEqual((m_png["width"], m_png["height"]), (720, 1280))
            self.assertEqual(m_png["suggested_aspect"], "9:16")
            self.assertEqual(m_png["orientation"], "portrait")

            # Minimal JPEG with EXIF Orientation=6 (rotated 90 deg portrait from 1920x1080 raw sensor)
            exif_body = b"Exif\x00\x00II*\x00\x08\x00\x00\x00\x01\x00\x12\x01\x03\x00\x01\x00\x00\x00\x06\x00\x00\x00\x00\x00\x00\x00"
            app1 = b"\xff\xe1" + struct.pack(">H", len(exif_body) + 2) + exif_body
            sof0_data = b"\x08" + struct.pack(">HH", 1080, 1920) + b"\x03\x01\x11\x00"
            sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_data) + 2) + sof0_data
            jpg_p = Path(tmp) / "rotated.jpg"
            jpg_p.write_bytes(b"\xff\xd8" + app1 + sof0 + b"\xff\xda\xff\xd9")
            m_jpg = studio_app.probe_media_file(jpg_p)
            self.assertEqual((m_jpg["width"], m_jpg["height"], m_jpg["rotation"]), (1080, 1920, 90))
            self.assertEqual(m_jpg["suggested_aspect"], "9:16")

            out_dir = Path(tmp) / "outputs"
            (out_dir / "images").mkdir(parents=True)
            (out_dir / "images" / "p_sample.png").write_bytes(png_bytes)
            with patch.object(studio_app, "OUTPUT_DIR", out_dir):
                gal = studio_app.api_gallery("image")["items"]
            self.assertEqual(gal[0]["width"], 720)
            self.assertEqual(gal[0]["height"], 1280)
            self.assertEqual(gal[0]["orientation"], "portrait")


if __name__ == "__main__":
    unittest.main()
