# -*- coding: utf-8 -*-
"""真实项目打开主链：目录校验、登记簿、按目录聚合时间轴、源目录零写入。"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path

import _helper as H

from recut import derive, projects, store, timeline

FIXTURE = H.ROOT / "tests/fixtures/demo_EP01"


def _snapshot(root: Path) -> dict:
    """文件内容摘要 + mtime：证明读接口与 open 都没写源目录。"""
    snap = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            stat = path.stat()
            snap[str(path.relative_to(root))] = (
                stat.st_size,
                stat.st_mtime_ns,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return snap


class ProjectsBase(unittest.TestCase):
    def setUp(self) -> None:
        self.state = H.temp_dir("recut-projects-")
        self._old_state = os.environ.get("RECUT_STATE_DIR")
        os.environ["RECUT_STATE_DIR"] = str(self.state)

    def tearDown(self) -> None:
        if self._old_state is None:
            os.environ.pop("RECUT_STATE_DIR", None)
        else:
            os.environ["RECUT_STATE_DIR"] = self._old_state


class OpenProjectCase(ProjectsBase):
    def test_open_fixture_metadata(self) -> None:
        result = projects.open_project_dir(str(FIXTURE))
        project = result["project"]
        self.assertEqual(project["title"], "DEMO_EP01")
        self.assertEqual(project["name"], "DEMO_EP01")
        self.assertEqual(project["kind"], "opened")
        self.assertEqual(project["mode"], "ten")
        self.assertEqual(project["tracks"]["V01"], "V01_视频轨.json")
        self.assertEqual(project["sidecars"]["state"], "state/EP01/_pipeline_state.json")
        self.assertEqual(project["sidecars"]["ledger"], "ids/EP01/ledger.json")
        self.assertEqual(project["fps"], 30.0)
        self.assertAlmostEqual(float(project["duration_s"]), 240.798, places=3)
        self.assertEqual(len(project["missing"]), 0)
        self.assertGreaterEqual(project["track_count"], 10)
        self.assertRegex(project["project_id"], r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

    def test_open_returns_inventory_not_file_contents(self) -> None:
        result = projects.open_project_dir(str(FIXTURE))
        self.assertNotIn("docs", result)
        self.assertNotIn("v01", result)
        self.assertEqual(result["inspect"]["event_counts"]["V01_视频轨"], 187)
        # 只给相对文件名，不给任意文件读取入口
        self.assertNotIn("/", result["project"]["tracks"]["V01"])

    def test_project_id_is_stable_for_same_dir(self) -> None:
        first = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        second = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        self.assertEqual(first, second)
        self.assertEqual(first, projects.project_id_for(FIXTURE.resolve()))

    def test_registry_lives_outside_source(self) -> None:
        result = projects.open_project_dir(str(FIXTURE))
        registry = Path(result["registry"])
        self.assertEqual(registry.parent, self.state)
        self.assertTrue(registry.is_file())
        payload = json.loads(registry.read_text(encoding="utf-8"))
        self.assertEqual(payload["current"], result["project"]["project_id"])

    def test_open_writes_nothing_to_source_dir(self) -> None:
        before = _snapshot(FIXTURE)
        project_id = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        timeline.build_timeline(project_id, base=projects.resolve_base(project_id))
        after = _snapshot(FIXTURE)
        self.assertEqual(before, after)

    def test_relative_path_rejected(self) -> None:
        with self.assertRaises(projects.ProjectError) as ctx:
            projects.open_project_dir("tests/fixtures/demo_EP01")
        self.assertEqual(ctx.exception.code, projects.ERROR_PATH_RELATIVE)
        self.assertEqual(ctx.exception.status, 400)

    def test_missing_path_rejected(self) -> None:
        with self.assertRaises(projects.ProjectError) as ctx:
            projects.open_project_dir(str(self.state / "nope"))
        self.assertEqual(ctx.exception.code, projects.ERROR_NOT_FOUND)

    def test_file_path_rejected(self) -> None:
        with self.assertRaises(projects.ProjectError) as ctx:
            projects.open_project_dir(str(FIXTURE / "V01_视频轨.json"))
        self.assertEqual(ctx.exception.code, projects.ERROR_NOT_DIR)

    def test_empty_path_rejected(self) -> None:
        for raw in (None, "", "   "):
            with self.assertRaises(projects.ProjectError) as ctx:
                projects.open_project_dir(raw)
            self.assertEqual(ctx.exception.code, projects.ERROR_PATH_REQUIRED)

    def test_directory_without_tracks_rejected(self) -> None:
        empty = H.temp_dir("recut-empty-")
        with self.assertRaises(projects.ProjectError) as ctx:
            projects.open_project_dir(str(empty))
        self.assertEqual(ctx.exception.code, projects.ERROR_NO_TRACKS)
        self.assertEqual(ctx.exception.status, 400)


class ListCurrentCloseCase(ProjectsBase):
    def test_list_merges_demo_and_opened(self) -> None:
        project_id = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        data = projects.list_projects()
        ids = [item["project_id"] for item in data["projects"]]
        self.assertIn(project_id, ids)
        self.assertIn("demo", ids)
        self.assertEqual(data["current"], project_id)
        opened = [item for item in data["projects"] if item["project_id"] == project_id][0]
        self.assertEqual(opened["kind"], "opened")
        self.assertEqual(opened["path"], str(FIXTURE.resolve()))
        self.assertTrue(opened["valid"])

    def test_current_none_before_open(self) -> None:
        self.assertIsNone(projects.current_project()["project"])

    def test_current_after_open(self) -> None:
        project = projects.open_project_dir(str(FIXTURE))["project"]
        current = projects.current_project()
        self.assertEqual(current["current"], project["project_id"])
        self.assertEqual(current["project"]["title"], "DEMO_EP01")
        self.assertTrue(current["project"]["valid"])

    def test_close_removes_current(self) -> None:
        project_id = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        closed = projects.close_project()
        self.assertEqual(closed["closed"], project_id)
        self.assertIsNone(projects.current_project()["project"])
        ids = [item["project_id"] for item in projects.list_projects()["projects"]]
        self.assertNotIn(project_id, ids)


class TimelineByDirectoryCase(ProjectsBase):
    def test_fixture_has_187_cuts_and_154_shots(self) -> None:
        project_id = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        data = timeline.build_timeline(project_id, base=projects.resolve_base(project_id))
        self.assertEqual(data["counts"]["v01"], 187)
        self.assertEqual(data["counts"]["slots_total"], 154)
        self.assertEqual(data["title"], "DEMO_EP01")
        self.assertEqual(data["contract"]["mode"], "ten")
        self.assertTrue(data["contract"]["has_sub"])
        self.assertEqual(data["counts"]["sub"], 136)

    def test_sidecar_state_is_loaded(self) -> None:
        """state/EP01 与目录名不同名时也要读到（否则镜槽状态全变待产且无痕）。"""
        base = FIXTURE
        self.assertEqual(derive.find_sidecar(base, "state"), base / "state/EP01/_pipeline_state.json")
        self.assertEqual(derive.find_sidecar(base, "ledger"), base / "ids/EP01/ledger.json")

        # 用合成项目验证 state 真的进了聚合：目录名与 EP02 不同名，只能靠 glob 命中。
        side = H.temp_dir("recut-sidecar-")
        (side / "V01_视频轨.json").write_text(
            '{"units": [{"id": "U1", "lens": "L1", "src_t0": 0, "src_dur": 2, "t0": 0, "dur": 2}]}',
            encoding="utf-8",
        )
        (side / "_master.json").write_text('{"project": "SIDECAR", "fps": 24}', encoding="utf-8")
        (side / "state/EP02").mkdir(parents=True)
        (side / "state/EP02/_pipeline_state.json").write_text(
            '{"GEN": {"by_lens": {"L1": {"selected_cat": "VID"}}}}', encoding="utf-8"
        )
        project_id = projects.open_project_dir(str(side))["project"]["project_id"]
        data = timeline.build_timeline(project_id, base=projects.resolve_base(project_id))
        self.assertEqual(data["counts"]["slots"]["selected"], 1)

    def test_empty_v01_reports_recut_3005(self) -> None:
        base = H.temp_dir("recut-emptyv01-")
        (base / "V01_视频轨.json").write_text('{"units": []}', encoding="utf-8")
        (base / "_master.json").write_text('{"project": "EMPTY_EP01", "fps": 24}', encoding="utf-8")
        project_id = projects.open_project_dir(str(base))["project"]["project_id"]
        data = timeline.build_timeline(project_id, base=projects.resolve_base(project_id))
        codes = {warning["code"] for warning in data["warnings"]}
        self.assertIn("RECUT-3005", codes)
        self.assertEqual(data["counts"]["v01"], 0)

    def test_missing_optional_tracks_become_warnings(self) -> None:
        base = H.temp_dir("recut-partial-")
        (base / "V01_视频轨.json").write_text(
            '{"units": [{"id": "U1", "lens": "L1", "src_t0": 0, "src_dur": 1, "t0": 0, "dur": 1}]}',
            encoding="utf-8",
        )
        (base / "_master.json").write_text('{"project": "PARTIAL", "fps": 24}', encoding="utf-8")
        project_id = projects.open_project_dir(str(base))["project"]["project_id"]
        data = timeline.build_timeline(project_id, base=projects.resolve_base(project_id))
        codes = {warning["code"] for warning in data["warnings"]}
        self.assertIn("MISSING_FILE", codes)
        self.assertEqual(data["counts"]["v01"], 1)

    def test_resolve_missing_registered_path_is_404(self) -> None:
        project_id = projects.open_project_dir(str(FIXTURE))["project"]["project_id"]
        registry = projects.read_registry()
        registry["projects"][project_id]["path"] = str(self.state / "gone")
        projects._write_registry(registry)
        with self.assertRaises(projects.ProjectError) as ctx:
            projects.resolve_base(project_id)
        self.assertEqual(ctx.exception.code, projects.ERROR_MISSING)
        self.assertEqual(ctx.exception.status, 404)

    def test_unknown_project_id_falls_back_to_data_root(self) -> None:
        self.assertEqual(projects.resolve_base("demo"), store.project_dir("demo"))


if __name__ == "__main__":
    unittest.main()
