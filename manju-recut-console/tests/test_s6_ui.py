# -*- coding: utf-8 -*-
"""S6 门禁的回归锁：静态判据必须过，且破坏安全约束时必须红。

E2E（headless Chrome）不在单测里跑：CI 机器不一定有浏览器。
浏览器侧由 `python3 tools/s6_audit.py` 单独执行，作为交付前的手工门禁。
"""

from __future__ import annotations

import importlib.util
import shutil
import unittest
from pathlib import Path
from typing import Any

import _helper as H


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("s6_audit_under_test", H.ROOT / "tools/s6_audit.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


AUDIT = _load()


class S6StaticCase(unittest.TestCase):
    def _verdicts(self, root: Path) -> dict:
        report = AUDIT.run(root, e2e=False)
        return {c["id"]: c["verdict"] for c in report["criteria"]}

    def _copy(self) -> Path:
        dst = H.temp_dir("s6-audit-")
        target = dst / "manju-recut-console"
        shutil.copytree(
            H.ROOT,
            target,
            ignore=shutil.ignore_patterns("__pycache__", "logs", "dist", ".git", "screenshots"),
        )
        self.addCleanup(shutil.rmtree, dst, True)
        return target

    def test_static_criteria_pass(self) -> None:
        report = AUDIT.run(H.ROOT, e2e=False)
        criteria = {c["id"]: c for c in report["criteria"]}

        # 安全扫描完全静态，必须整项 pass
        self.assertEqual(criteria["S6-04"]["verdict"], "pass", "安全扫描不干净")

        # 槽位判据：静态项（契约键集合、九轨、镜槽数）必须 pass；
        # DOM 项在无浏览器时按口径记 uncertain，不当 pass 放行。
        static_items = [i for i in criteria["S6-02"]["items"] if not i["where"].startswith("E2E")]
        self.assertTrue(static_items)
        self.assertTrue(all(i["verdict"] == "pass" for i in static_items), static_items)

        # 无 E2E 时总体必须是 uncertain，而不是 pass：灰区不许冒充结论
        self.assertEqual(report["overall"], "uncertain")

    def test_s6_06_structural_tokens_pass(self) -> None:
        report = AUDIT.run(H.ROOT, e2e=False)
        crit = next(c for c in report["criteria"] if c["id"] == "S6-06")
        structural = [i for i in crit["items"] if i["where"].startswith("web/")]
        self.assertTrue(structural)
        self.assertTrue(all(i["verdict"] == "pass" for i in structural))
        # 人评项必须保持 fail：这是等用户复评，不是代码能改绿的
        self.assertEqual(crit["verdict"], "fail")

    def test_innerhtml_is_detected(self) -> None:
        root = self._copy()
        target = root / "web/js/format.js"
        target.write_text(
            target.read_text(encoding="utf-8")
            + '\nexport function unsafe(value) { const node = document.createElement("div"); node.innerHTML = `<b>${value}</b>`; return node; }\n',
            encoding="utf-8",
        )
        self.assertEqual(self._verdicts(root)["S6-04"], "fail")

    def test_dropped_contract_key_is_detected(self) -> None:
        root = self._copy()
        import json

        fixture = root / "tests/fixtures/timeline_keys.json"
        keys = json.loads(fixture.read_text(encoding="utf-8"))
        fixture.write_text(json.dumps(keys + ["tracks.fake_track"], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self._verdicts(root)["S6-02"], "fail")


if __name__ == "__main__":
    unittest.main()
