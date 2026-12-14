# -*- coding: utf-8 -*-
"""真实外部进程调用：拉起 → 存活 → 停止，以及依赖探针。"""

from __future__ import annotations

import os
import sys
import unittest

import _helper as H

from recut import config, tela_process


class ProcessLifecycleCase(unittest.TestCase):
    def setUp(self) -> None:
        self.log_dir = H.temp_dir("recut-logs-")
        os.environ["RECUT_LOG_DIR"] = str(self.log_dir)
        os.environ["RECUT_TELA_DISCOVER"] = "0"
        # 用一个无害的长睡眠子进程充当"外部程序"，证明是真进程而不是桩
        os.environ["RECUT_TELA_CMD"] = f'{sys.executable} -c "import time; time.sleep(30)"'

    def tearDown(self) -> None:
        tela_process.stop(timeout_s=2.0)
        os.environ.pop("RECUT_LOG_DIR", None)
        os.environ.pop("RECUT_TELA_DISCOVER", None)
        os.environ.pop("RECUT_TELA_CMD", None)

    def test_candidates_include_configured_entry(self) -> None:
        items = tela_process.candidates()
        self.assertEqual(items[0]["name"], "configured")
        self.assertTrue(items[0]["exists"])

    def test_launch_then_stop(self) -> None:
        started = tela_process.launch(wait_s=0.5)
        self.assertTrue(started["ok"], started)
        self.assertTrue(started["alive"])
        pid = started["pid"]
        self.assertGreater(pid, 0)

        snap = tela_process.status()
        self.assertTrue(snap["alive"])
        self.assertEqual(snap["pid"], pid)
        self.assertEqual(snap["state"], "starting")  # 子进程不是 tela，队列不可达

        stopped = tela_process.stop(timeout_s=3.0)
        self.assertTrue(stopped["stopped"], stopped)
        self.assertFalse(tela_process.status()["alive"])

    def test_launch_is_idempotent_while_running(self) -> None:
        first = tela_process.launch(wait_s=0.5)
        self.assertTrue(first["ok"])
        second = tela_process.launch(wait_s=0.5)
        self.assertTrue(second["ok"])
        self.assertTrue(second.get("already_running"))

    def test_unknown_candidate_rejected(self) -> None:
        result = tela_process.launch(name="does-not-exist")
        self.assertFalse(result["ok"])
        self.assertIn("available", result)

    def test_stop_without_process(self) -> None:
        self.assertFalse(tela_process.stop()["stopped"])

    def test_status_shape(self) -> None:
        snap = tela_process.status()
        for key in ("pid", "alive", "reachable", "state", "candidates", "log_path"):
            self.assertIn(key, snap)

    def test_probe_program_real_exit_code(self) -> None:
        ok = tela_process.probe_program([sys.executable, "-c", "print('hello')"])
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["first_line"], "hello")
        bad = tela_process.probe_program([sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["exit_code"], 3)

    def test_probe_missing_binary(self) -> None:
        self.assertFalse(tela_process.probe_program(["definitely-not-a-binary-xyz"])["ok"])


class ConfigCase(unittest.TestCase):
    def test_defaults_and_env_override(self) -> None:
        os.environ["RECUT_PORT"] = "18099"
        os.environ["RECUT_TELA_BASE"] = "http://127.0.0.1:19999"
        try:
            cfg = config.load()
            self.assertEqual(cfg["port"], 18099)
            self.assertEqual(cfg["tela"]["base_url"], "http://127.0.0.1:19999")
        finally:
            os.environ.pop("RECUT_PORT", None)
            os.environ.pop("RECUT_TELA_BASE", None)


if __name__ == "__main__":
    unittest.main()
