# -*- coding: utf-8 -*-
"""Phase 1 architecture refactoring tests: catalog facade, composable schemas, and core app_attr bridge."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from studio import app as studio_app
from studio import catalog, model_registry, schemas
from studio.catalog import definitions as cat_defs
from studio.catalog import headers as cat_headers
from studio.catalog import scanner as cat_scanner
from studio.core import config_store, context as core_context, hardware_doctor


class SchemaArchitectureTests(unittest.TestCase):
    def test_composable_mixins_preserve_per_mode_defaults(self):
        img = schemas.ImageGenReq()
        vid = schemas.VideoGenReq()
        swp = schemas.SwapGenReq(guide_video="guide.mp4")
        ups = schemas.UpscaleReq()

        self.assertIsInstance(img, schemas.CommonGenMixin)
        self.assertIsInstance(img, schemas.PostUpscalerMixin)
        self.assertIsInstance(img, schemas.PromptInpaintMixin)
        self.assertIsInstance(vid, schemas.VideoSwapSharedMixin)
        self.assertIsInstance(vid, schemas.LatentUpscalerMixin)
        self.assertIsInstance(vid, schemas.ControlNetMixin)
        self.assertIsInstance(swp, schemas.VideoSwapSharedMixin)
        self.assertIsInstance(ups, schemas.MigratedModel)

        # Distinct per-model defaults must remain exact
        self.assertEqual(img.aspect, "9:16")
        self.assertEqual(vid.aspect, "16:9")
        self.assertEqual(swp.aspect, "auto")

        self.assertEqual(img.lora, "none")
        self.assertEqual(vid.lora, "auto")
        self.assertEqual(swp.lora, "auto")

        self.assertEqual(img.denoise, 0.75)
        self.assertEqual(vid.denoise, 0.85)
        self.assertNotIn("denoise", schemas.SwapGenReq.model_fields)

        self.assertEqual(img.size, "")
        self.assertEqual(vid.size, "")
        self.assertEqual(swp.size, "auto")

        self.assertEqual(vid.audio_mode, "generate")
        self.assertEqual(swp.audio_mode, "auto")
        self.assertIn("spark_topk", schemas.VideoGenReq.model_fields)
        self.assertNotIn("spark_topk", schemas.SwapGenReq.model_fields)

        self.assertEqual(ups.upscaler, "relayvsr")
        self.assertEqual(ups.scale, 2.0)
        self.assertEqual(ups.quant, "int8")
        self.assertEqual(ups.overlap, 2)
        self.assertEqual(ups.tile_overlap, 64)

        # Re-exported classes on studio.app must stay identical
        for cls_name in schemas.__all__:
            self.assertIs(getattr(studio_app, cls_name), getattr(schemas, cls_name))

    def test_deprecated_field_aliases_migration(self):
        with patch.dict(schemas.DEPRECATED_FIELD_ALIASES, {"legacy_aspect": "aspect", "legacy_steps": "steps"}):
            # Legacy key maps to current field name
            req = schemas.VideoGenReq(legacy_aspect="9:16", legacy_steps=12)
            self.assertEqual(req.aspect, "9:16")
            self.assertEqual(req.steps, 12)

            # Explicit new key takes precedence over deprecated alias
            req2 = schemas.VideoGenReq(legacy_aspect="9:16", aspect="21:9")
            self.assertEqual(req2.aspect, "21:9")

            # Unrelated target field on another schema is safely ignored
            ups = schemas.UpscaleReq(legacy_aspect="9:16", scale=4.0)
            self.assertEqual(ups.scale, 4.0)


class CoreMonkeypatchCompatibilityTests(unittest.TestCase):
    def test_version_constants_synced_between_app_and_core_context(self):
        self.assertEqual(core_context.STUDIO_VERSION, studio_app.STUDIO_VERSION)
        self.assertEqual(core_context.RECOMMENDED_TELA_VERSION, studio_app.RECOMMENDED_TELA_VERSION)
        self.assertEqual(core_context.BEST_TELA_VERSION, studio_app.BEST_TELA_VERSION)

    def test_patch_object_on_studio_app_intercepts_config_store(self):
        with TemporaryDirectory() as td:
            cfg_path = Path(td) / "studio_config.json"
            with patch.object(studio_app, "CONFIG_FILE", cfg_path):
                cfg = config_store.load_config()
                cfg["models_dir"] = str(Path(td) / "models")
                config_store.save_config(cfg)
                self.assertTrue(cfg_path.is_file())
                reloaded = config_store.load_config()
                self.assertEqual(reloaded["models_dir"], cfg["models_dir"])

        with TemporaryDirectory() as td:
            with patch.object(studio_app, "_SESSION_PROMPTS", []), \
                 patch.object(studio_app, "PROMPTS_FILE", Path(td) / "missing_prompts.json"):
                rec = config_store.record_session_prompt("video", "Cinematic drone over misty mountains")
                self.assertIsNotNone(rec)
                payload = config_store.list_prompts_payload("video")
                self.assertEqual(len(payload["temp"]), 1)
                self.assertEqual(len(studio_app._SESSION_PROMPTS), 1)
                config_store.delete_session_prompt(rec["id"])
                self.assertEqual(studio_app._SESSION_PROMPTS, [])

    def test_patch_object_on_studio_app_intercepts_hardware_doctor(self):
        with patch.object(studio_app, "find_tool", return_value="") as mock_find:
            caps = hardware_doctor.probe_ffmpeg_capabilities()
            self.assertFalse(caps["ok"])
            self.assertGreaterEqual(mock_find.call_count, 2)

        with TemporaryDirectory() as td:
            fake_bin = Path(td) / "bin"
            fake_bin.mkdir()
            fake_exe = fake_bin / "tela.exe"
            fake_exe.write_bytes(b"MZ_dummy")
            with patch.object(studio_app, "BIN_DIR", fake_bin), \
                 patch.object(studio_app, "TELA_EXE", fake_exe), \
                 patch.object(studio_app, "check_cublas_installed", return_value=True), \
                 patch.object(studio_app, "get_tela_version", return_value="0.5.20"), \
                 patch.object(studio_app, "_probe_tela_cli_capabilities", return_value={k: True for k in (
                     "upscaler", "ram_budget", "spill_dir", "res_2s", "swiglu_quant", "audio_window",
                     "relayvsr_x4", "latent_upscaler", "selflift", "controlnet", "dial",
                     "ref_match_max", "ref_prompt_only", "spark_reblock_reuse",
                 )}), \
                 patch.object(studio_app, "_probe_tela_doctor_json", return_value=(None, "")):
                doc = hardware_doctor.run_tela_doctor()
                self.assertTrue(doc["tela_exists"])
                self.assertEqual(doc["tela_version"], "0.5.20")
                self.assertTrue(doc["tela_caps"]["controlnet"])


class CatalogFacadeTests(unittest.TestCase):
    def test_catalog_and_model_registry_facade_parity(self):
        expected_public = [
            "MODEL_CATALOG",
            "NON_H3_MODEL_KEYWORDS",
            "H3_FILENAME_HINTS",
            "LEGAL_TELA_LORA_SUFFIXES",
            "build_bundle_model_ids",
            "is_h3_related_filename",
            "is_non_h3_safetensors",
            "inspect_h3_lora_header",
            "inspect_safetensors_header",
            "inspect_upscaler_header",
            "inspect_upscaler_vae_header",
            "inspect_latent_upscaler_header",
            "inspect_controlnet_header",
            "inspect_dial_header",
            "inspect_text_encoder_header",
            "flatten_subfolders_with_hardlinks",
            "resolve_model_cli_spec",
            "scan_models_directory",
        ]
        expected_underscore = [
            "_read_safetensors_header",
            "_parse_ver_tuple",
            "_tela_supports_ampere_nvfp4",
            "_collect_search_roots",
            "_iter_category_safetensors",
        ]
        for sym in expected_public:
            self.assertTrue(hasattr(catalog, sym), f"Missing {sym} on studio.catalog")
            self.assertTrue(hasattr(model_registry, sym), f"Missing {sym} on studio.model_registry")
            self.assertIs(getattr(catalog, sym), getattr(model_registry, sym))
        for sym in expected_underscore:
            self.assertTrue(hasattr(model_registry, sym), f"Missing {sym} on studio.model_registry")

        self.assertIs(model_registry.MODEL_CATALOG, cat_defs.MODEL_CATALOG)
        self.assertIs(model_registry._read_safetensors_header, cat_headers._read_safetensors_header)
        self.assertIs(model_registry.scan_models_directory, cat_scanner.scan_models_directory)


if __name__ == "__main__":
    unittest.main()
