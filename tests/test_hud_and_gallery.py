"""Unit tests for TelaHudParser (v0.4.x ANSI preview HUD) and gallery filtering."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from studio import app as studio_app


class TelaHudAndGalleryTests(unittest.TestCase):
    def test_hud_parser_preserves_truecolor_frames_across_inplace_row_patches_and_redraws(self):
        hud_frames: list[list[str]] = []
        statuses: list[str] = []
        logs: list[str] = []

        parser = studio_app.TelaHudParser(
            on_hud=lambda rows: hud_frames.append(list(rows)),
            on_status=lambda s: statuses.append(s),
            on_log=lambda msg, **kw: logs.append(msg),
            emit_interval=0.0,
        )

        # 1. Pre-HUD loading status + normal log line
        parser.feed("loading models...\n")
        parser.feed("\r\x1b[38;2;200;195;189mloading 12/50\x1b[K")
        self.assertEqual(logs, ["loading models..."])
        self.assertTrue(any("loading 12/50" in s for s in statuses))

        # 2. Enter HUD with blank/border row + truecolor half-block preview rows + status row
        px_row1 = "\x1b[38;2;240;235;228m\x1b[48;2;60;55;50m▀\x1b[38;2;120;115;110m\x1b[48;2;30;28;26m▀\x1b[0m"
        px_row2 = "\x1b[38;2;90;85;80m\x1b[48;2;20;18;16m▀\x1b[0m"
        frame1 = (
            "\x1b[?25l"
            "  Sfumato Preview\n"           # Note: NO \x1b[K and NO ▀ — must NOT exit HUD!
            "\n"                             # Blank separator row — must NOT exit HUD!
            + px_row1 + "\x1b[K\n"
            + px_row2 + "\x1b[K\n"
            + "step 1/8 · 2.1 s/step\x1b[K\n"
        )
        parser.feed(frame1)
        self.assertTrue(parser.in_hud)
        self.assertEqual(len(parser.rows), 5)
        self.assertEqual(parser.rows[2], px_row1)
        self.assertEqual(parser.rows[3], px_row2)
        self.assertEqual(parser.rows[4], "step 1/8 · 2.1 s/step")

        # 3. tela v0.4.x in-place single-row patch: \x1b[1A\r<new status>\x1b[1B\r
        parser.feed("\x1b[1A\rstep 2/8 · 1.9 s/step\x1b[K\x1b[1B\r")
        self.assertTrue(parser.in_hud)
        self.assertEqual(len(parser.rows), 5)
        # Pixel preview rows MUST remain 100% intact!
        self.assertEqual(parser.rows[2], px_row1)
        self.assertEqual(parser.rows[3], px_row2)
        self.assertEqual(parser.rows[4], "step 2/8 · 1.9 s/step")
        self.assertEqual(hud_frames[-1][2], px_row1)
        self.assertEqual(hud_frames[-1][4], "step 2/8 · 1.9 s/step")

        # 4. Full-frame redraw: \x1b[5A\r + 5 updated rows
        px_row1_v2 = "\x1b[38;2;255;250;245m\x1b[48;2;10;10;10m▀\x1b[0m"
        redraw = (
            "\x1b[5A\r"
            "  Sfumato Preview\n"
            "\n"
            + px_row1_v2 + "\x1b[K\n"
            + px_row2 + "\x1b[K\n"
            + "step 8/8 · done\x1b[K\n"
        )
        parser.feed(redraw)
        self.assertEqual(len(parser.rows), 5)
        self.assertEqual(parser.rows[2], px_row1_v2)
        self.assertEqual(parser.rows[4], "step 8/8 · done")

        # 5. Exit HUD and resume normal logging
        parser.feed("\x1b[?25h\nrender · 5.0 s\n")
        self.assertFalse(parser.in_hud)
        self.assertIn("render · 5.0 s", logs)
        # Pixel preview rows must NEVER have leaked into plain text logs
        self.assertFalse(any("▀" in ln for ln in logs))

    def test_gallery_kind_filter_and_seg_exclusion(self):
        with TemporaryDirectory() as td:
            out = Path(td)
            for sub in ("swaps", "videos", "images"):
                (out / sub).mkdir()
            (out / "swaps" / "swap_1.mp4").write_bytes(b"ok")
            (out / "swaps" / "swap_1_orig_ref.mp4").write_bytes(b"ref")
            (out / "swaps" / "swap_1_seg0.mp4").write_bytes(b"tmpseg")
            (out / "videos" / "vid_1.mp4").write_bytes(b"ok")
            (out / "images" / "img_1.png").write_bytes(b"ok")

            with patch.object(studio_app, "OUTPUT_DIR", out):
                all_items = studio_app.api_gallery()["items"]
                self.assertEqual({x["name"] for x in all_items}, {"swap_1.mp4", "vid_1.mp4", "img_1.png"})
                swap_only = studio_app.api_gallery("swap")["items"]
                self.assertEqual([x["name"] for x in swap_only], ["swap_1.mp4"])
                vid_only = studio_app.api_gallery("video")["items"]
                self.assertEqual([x["name"] for x in vid_only], ["vid_1.mp4"])
                img_only = studio_app.api_gallery("image")["items"]
                self.assertEqual([x["name"] for x in img_only], ["img_1.png"])


if __name__ == "__main__":
    unittest.main()
