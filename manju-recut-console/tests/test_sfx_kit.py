# -*- coding: utf-8 -*-
"""sfx-kit 索引查询、落点计算、素材降级与只读 API。"""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import unittest
from pathlib import Path
from unittest import mock

import _helper as H

from recut import sfx_kit

import console_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SfxKitIndexCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = sfx_kit.load_index()
        cls.entries = sfx_kit.entries_of(cls.data)

    def test_index_shape(self) -> None:
        self.assertEqual(self.data["version"], "v1.0.0")
        self.assertEqual(self.data["commit"], "71815349a59fd9aa157fd61fedb2ae8482c96f39")
        self.assertEqual(len(self.entries), 320)
        self.assertEqual(len(sfx_kit.categories_of(self.data)), 28)
        self.assertEqual(self.data["entry_count"], 320)
        for field in sfx_kit.ENTRY_FIELDS:
            self.assertIn(field, self.entries[0])

    def test_filter_category_and_search(self) -> None:
        fast = sfx_kit.filter_entries(self.entries, category="whooshes", q="fast")
        self.assertTrue(fast)
        self.assertTrue(all(item["category"] == "whooshes" for item in fast))
        self.assertTrue(any("fast" in item["id"] for item in fast))
        tag = sfx_kit.filter_entries(self.entries, tag="whoosh")
        self.assertTrue(tag)
        self.assertTrue(all(any("whoosh" in t for t in item["tags"]) for item in tag))
        use = sfx_kit.filter_entries(self.entries, use_for="transition")
        self.assertTrue(use)
        avoid = sfx_kit.filter_entries(self.entries, avoid_for="speech")
        self.assertTrue(avoid)
        self.assertFalse(sfx_kit.filter_entries(self.entries, category="not-a-category"))

    def test_filter_duration_and_fits(self) -> None:
        short = sfx_kit.filter_entries(self.entries, max_duration=0.25)
        self.assertTrue(short)
        self.assertTrue(all(item["duration"] <= 0.25 for item in short))
        fitted = sfx_kit.filter_entries(self.entries, fit=0.3)
        self.assertTrue(fitted)
        for item in fitted:
            self.assertIsInstance(item["fits_seconds"], list)
            self.assertLessEqual(item["fits_seconds"][0], 0.3)
            self.assertGreaterEqual(item["fits_seconds"][1], 0.3)

    def test_placement_and_voiceover_gain(self) -> None:
        entry = sfx_kit.get_entry("whoosh-fast-hard", self.data)
        self.assertIsNotNone(entry)
        result = sfx_kit.placement(entry, 10.0, covered_by_voiceover=True)
        self.assertAlmostEqual(result["sync_at"], 0.092)
        self.assertAlmostEqual(result["at"], 9.908)
        self.assertEqual(result["gain_db"], entry["under_voiceover_db"])
        no_cover = sfx_kit.placement(entry, 10.0)
        self.assertEqual(no_cover["gain_db"], 0.0)
        with self.assertRaises(sfx_kit.SfxKitError):
            sfx_kit.placement(entry, float("nan"))

    def test_audio_resolution_and_traversal(self) -> None:
        missing = sfx_kit.resolve_audio("whoosh-fast-hard", self.data)
        self.assertIn(missing["status"], ("ready", "missing"))
        self.assertEqual(missing["path"], "assets/sfx_kit/whoosh-fast-hard.wav")
        self.assertEqual(sfx_kit.resolve_audio("no-such-id", self.data)["status"], "unknown_id")
        self.assertEqual(sfx_kit.resolve_audio("../x", self.data)["status"], "bad_id")
        with self.assertRaises(sfx_kit.SfxKitError):
            sfx_kit.audio_path("..")
        with self.assertRaises(sfx_kit.SfxKitError):
            sfx_kit.get_entry("Whoosh Fast", self.data)
        with mock.patch.object(sfx_kit, "AUDIO_ROOT", H.temp_dir("sfx-audio-")):
            ready = sfx_kit.resolve_audio("whoosh-fast-hard", self.data)
            self.assertEqual(ready["status"], "missing")
            self.assertFalse(ready["exists"])


class SfxKitApiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ["RECUT_DATA_ROOT"] = str(H.ROOT / "data")
        os.environ["RECUT_TELA_BASE"] = "http://127.0.0.1:9"
        os.environ["RECUT_TELA_DISCOVER"] = "0"
        cls.port = _free_port()
        cls.server = console_server.serve("127.0.0.1", cls.port)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        for key in ("RECUT_DATA_ROOT", "RECUT_TELA_BASE", "RECUT_TELA_DISCOVER"):
            os.environ.pop(key, None)

    def request(self, path: str, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        ctype = resp.getheader("Content-Type", "")
        data = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
        return resp.status, data, dict(resp.getheaders())

    def test_kit_list_filters(self) -> None:
        status, data, _ = self.request("/api/sfx/kit?category=whooshes&q=fast&limit=5")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["read_only"])
        self.assertEqual(data["source"]["version"], "v1.0.0")
        self.assertEqual(data["source"]["entry_count"], 320)
        self.assertGreater(data["total"], 0)
        self.assertLessEqual(data["count"], 5)
        self.assertTrue(all(item["category"] == "whooshes" for item in data["entries"]))
        self.assertTrue(all(item["audio"]["status"] in ("ready", "missing") for item in data["entries"]))

        status, all_data, _ = self.request("/api/sfx/kit")
        self.assertEqual(status, 200)
        self.assertEqual(all_data["total"], 320)
        self.assertEqual(all_data["count"], 320)

    def test_kit_detail_and_placement(self) -> None:
        status, data, _ = self.request("/api/sfx/kit/whoosh-fast-hard?moment=10&voiceover=1")
        self.assertEqual(status, 200)
        self.assertEqual(data["entry"]["id"], "whoosh-fast-hard")
        self.assertAlmostEqual(data["placement"]["at"], 10.0 - data["entry"]["sync"]["at"])
        self.assertEqual(data["placement"]["gain_db"], data["entry"]["under_voiceover_db"])
        self.assertFalse(data["entry"]["audio"]["exists"] if data["entry"]["audio"]["status"] == "missing" else False)

    def test_kit_unknown_and_bad_id(self) -> None:
        status, data, _ = self.request("/api/sfx/kit/no-such-id")
        self.assertEqual(status, 404)
        self.assertEqual(data["code"], "E_SFX_NOT_FOUND")
        status, data, _ = self.request("/api/sfx/kit/..%2F..%2Fconsole_server.py")
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "E_SFX_BAD_ID")

    def test_audio_missing_is_404(self) -> None:
        status, data, _ = self.request("/api/sfx/kit/audio/whoosh-fast-hard")
        if status == 200:
            self.skipTest("本机 assets/sfx_kit 已下载该素材")
        self.assertEqual(status, 404)
        self.assertEqual(data["code"], "E_SFX_AUDIO_MISSING")

    def test_audio_ready_and_range(self) -> None:
        tmp = H.temp_dir("sfx-audio-ready-")
        wav = H.write_click_track(tmp / "whoosh-fast-hard.wav", bpm=120, seconds=0.2)
        with mock.patch.object(sfx_kit, "AUDIO_ROOT", tmp):
            status, body, headers = self.request("/api/sfx/kit/audio/whoosh-fast-hard")
            self.assertEqual(status, 200)
            self.assertIn("audio/wav", headers.get("Content-Type", ""))
            self.assertEqual(len(body), wav.stat().st_size)
            status, part, headers = self.request(
                "/api/sfx/kit/audio/whoosh-fast-hard", headers={"Range": "bytes=0-9"}
            )
            self.assertEqual(status, 206)
            self.assertEqual(len(part), 10)
            self.assertEqual(headers.get("Content-Range"), f"bytes 0-9/{wav.stat().st_size}")
            status, data, _ = self.request("/api/sfx/kit/audio/no-such-id")
            self.assertEqual(status, 404)
            self.assertEqual(data["code"], "E_SFX_NOT_FOUND")

    def test_kit_list_is_read_only(self) -> None:
        index = H.ROOT / "docs/sfx_kit/sounds.index.json"
        before = index.stat().st_mtime_ns
        self.request("/api/sfx/kit")
        self.assertEqual(before, index.stat().st_mtime_ns)


if __name__ == "__main__":
    unittest.main()
