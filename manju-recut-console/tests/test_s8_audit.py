# -*- coding: utf-8 -*-
"""S8 四项判据的回归锁：审计器必须对本仓库 pass，且对人为破坏必须 fail。

后半部分是关键：只断言「本仓库通过」的测试等于橡皮章，所以每条负例都真的把某一项
判据破坏一次，要求审计器红——证明门禁有牙齿，而不是恒定输出 pass。
"""

from __future__ import annotations

import importlib.util
import shutil
import unittest
from pathlib import Path
from typing import Any

import _helper as H


def _load_audit() -> Any:
    spec = importlib.util.spec_from_file_location("s8_audit_under_test", H.ROOT / "tools/s8_audit.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


AUDIT = _load_audit()


class S8AuditCase(unittest.TestCase):
    def _copy(self) -> Path:
        dst = H.temp_dir("s8-audit-")
        target = dst / "manju-recut-console"
        shutil.copytree(
            H.ROOT,
            target,
            ignore=shutil.ignore_patterns("__pycache__", "data", "*.html", "logs", "dist", ".git"),
        )
        self.addCleanup(shutil.rmtree, dst, True)
        return target

    def _verdict(self, root: Path, cid: str) -> str:
        report = AUDIT.run(root)
        return next(c["verdict"] for c in report["criteria"] if c["id"] == cid)

    # --- 正例：本仓库四项全过 ------------------------------------------------
    def test_repo_passes_all_four_criteria(self) -> None:
        report = AUDIT.run(H.ROOT)
        verdicts = {c["id"]: c["verdict"] for c in report["criteria"]}
        self.assertEqual(verdicts, {"S8-01": "pass", "S8-02": "pass", "S8-03": "pass", "S8-04": "pass"})
        self.assertEqual(report["overall"], "pass")
        self.assertEqual(AUDIT.main(["--root", str(H.ROOT)]), 0)

    # --- 负例：拆掉一张契约文档 → S8-02 必须红 -------------------------------
    def test_missing_contract_doc_fails_s8_02(self) -> None:
        root = self._copy()
        (root / "docs/API_CONTRACT.md").unlink()
        self.assertEqual(self._verdict(root, "S8-02"), "fail")

    # --- 负例：文档说错路由数 → S8-02 必须红 --------------------------------
    def test_wrong_route_count_in_readme_fails_s8_02(self) -> None:
        root = self._copy()
        readme = root / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8").replace("14 个 GET", "15 个 GET"), encoding="utf-8")
        self.assertEqual(self._verdict(root, "S8-02"), "fail")

    # --- 负例：删掉一条需求追溯行 → S8-01 必须红 ----------------------------
    def test_missing_traceability_row_fails_s8_01(self) -> None:
        root = self._copy()
        doc = root / "docs/TRACEABILITY.md"
        kept = [ln for ln in doc.read_text(encoding="utf-8").splitlines() if not ln.startswith("| Q-AUD-01 ")]
        doc.write_text("\n".join(kept), encoding="utf-8")
        self.assertEqual(self._verdict(root, "S8-01"), "fail")

    # --- 负例：漏检台账缺字段 → S8-04 必须红 --------------------------------
    def test_backflow_missing_field_fails_s8_04(self) -> None:
        root = self._copy()
        doc = root / "docs/DEFECT_BACKFLOW.md"
        text = doc.read_text(encoding="utf-8").replace("should_have_been_caught_at", "caught_somewhere")
        doc.write_text(text, encoding="utf-8")
        self.assertEqual(self._verdict(root, "S8-04"), "fail")

    # --- 负例：归因层名非法 → S8-04 必须红 ----------------------------------
    def test_backflow_bad_layer_fails_s8_04(self) -> None:
        root = self._copy()
        doc = root / "docs/DEFECT_BACKFLOW.md"
        text = doc.read_text(encoding="utf-8").replace("| S6 | A5 |", "| S6 | A9 |", 1)
        doc.write_text(text, encoding="utf-8")
        self.assertEqual(self._verdict(root, "S8-04"), "fail")

    # --- 负例：拿掉告警执行器 → S8-03 必须红 --------------------------------
    def test_missing_watchdog_fails_s8_03(self) -> None:
        root = self._copy()
        (root / "tools/watchdog.py").unlink()
        self.assertEqual(self._verdict(root, "S8-03"), "fail")


if __name__ == "__main__":
    unittest.main()
