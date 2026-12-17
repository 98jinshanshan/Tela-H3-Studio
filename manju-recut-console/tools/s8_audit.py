# -*- coding: utf-8 -*-
"""S8 交付/上线 四项判据的确定性审计器（只读，不改任何文件）。

判据（阈值均为 100%）::

    S8-01 全局需求追溯   每个需求 ID 必须有「落点代码 + 锁定它的测试」或「显式延后裁决」
    S8-02 文档完整       必需文档齐备，且文档里的可数事实与代码一致
    S8-03 监控告警       健康信号、契约断言、告警执行器、阈值与处置手册齐备
    S8-04 漏检回流       漏检记录可按字段校验，且能追到上游工单

设计约束（对应 UDSP 7.2「按缺陷类型选检测手段」）：

* 能数的用确定性算法：路由数、测试数、文档数一律从源码 AST/正则重算，不信任文档自述；
* 结构合规用 Schema：漏检记录必须字段齐全，层名必须是 A1–A5 或原文的 L0；
* 能比的用 Diff：文档声明值 vs 代码实算值逐条比对。

用法::

    python3 tools/s8_audit.py                 # 审计本目录
    python3 tools/s8_audit.py --root <dir>    # 审计任意快照（修复前后对照）
    python3 tools/s8_audit.py --json          # 机器可读输出

退出码：0 = 四项全 pass；1 = 存在 fail；2 = 存在 uncertain（灰区，需换源重判）。
同一份检测器对修复前后两棵树各跑一次，即为「同一判据、同一检测器」的复验。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent

PASS, FAIL, UNCERTAIN = "pass", "fail", "uncertain"

REQUIRED_DOCS = (
    "README.md",
    "docs/ARCHITECTURE.md",
    "docs/API_CONTRACT.md",
    "docs/TRACEABILITY.md",
    "docs/MONITORING.md",
    "docs/DEFECT_BACKFLOW.md",
    "docs/S1_DECISIONS.md",
    "docs/AUDIO_TRACKS.md",
    "docs/BORROWED.md",
    "docs/REAL_ENGINE.md",
)

HEALTH_KEYS = ("ok", "service", "version", "deps", "tela_process")
BACKFLOW_FIELDS = (
    "found_at_stage",
    "root_cause_stage",
    "root_cause_layer",
    "should_have_been_caught_at",
    "upstream_ticket",
    "fix_layer",
)
VALID_LAYERS = {"A1", "A2", "A3", "A4", "A5", "L0"}


# --------------------------------------------------------------------------- #
# 基础事实采集（全部从源码重算，不读文档自述）
# --------------------------------------------------------------------------- #
def read(root: Path, rel: str) -> str:
    path = root / rel
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def count_routes(root: Path) -> Tuple[List[str], List[str]]:
    """从 console_server.py 的路由表重算 GET/POST 路由集合。"""
    src = read(root, "console_server.py")
    get_block = re.search(r"GET_ROUTES[^{]*\{(.*?)\n\}", src, re.S)
    post_block = re.search(r"POST_ROUTES[^{]*\{(.*?)\n\}", src, re.S)
    dynamic_block = re.search(r"DYNAMIC_GET_ROUTE_PATHS\s*=\s*\((.*?)\)", src, re.S)
    gets = re.findall(r'"(/api/[^"]+)"', get_block.group(1)) if get_block else []
    if dynamic_block:
        gets.extend(re.findall(r'"(/api/[^"]+)"', dynamic_block.group(1)))
    gets = list(dict.fromkeys(gets))
    posts = re.findall(r'"(/api/[^"]+)"', post_block.group(1)) if post_block else []
    return gets, posts


def count_tests(root: Path) -> Tuple[int, List[str], Dict[str, List[str]]]:
    """从 AST 重算测试方法数、测试文件清单、每个文件里的用例名。"""
    files = sorted((root / "tests").glob("test_*.py"))
    per_file: Dict[str, List[str]] = {}
    total = 0
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        names: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                names.append(node.name)
        per_file[f"tests/{path.name}"] = sorted(names)
        total += len(names)
    return total, [f.name for f in files], per_file


def requirement_universe(root: Path) -> List[str]:
    """需求全集：S1 裁决里的编号 + 落地清单 12 条（I-01…I-12）。"""
    text = read(root, "docs/S1_DECISIONS.md")
    ids = sorted(set(re.findall(r"(?:Q-AUD|R-AUD|R-UI)-\d+", text)))
    items = re.findall(r"^\|\s*(\d+)\s*\|", text, re.M)
    items = [f"I-{int(n):02d}" for n in items if 1 <= int(n) <= 12]
    return sorted(set(ids) | set(items))


def parse_md_table(text: str, key: Optional[str] = None) -> List[Dict[str, str]]:
    """解析 markdown 表为 [{列名: 值}]。

    ``key`` 给定时，返回第一个表头包含该列名的表（文档里可能先有说明性小表）。
    """
    blocks: List[List[Dict[str, str]]] = []
    header: Optional[List[str]] = None
    rows: List[Dict[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            if header and rows:
                blocks.append(rows)
            header, rows = None, []
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        if header is None:
            header = cells
            continue
        if len(cells) != len(header):
            continue
        rows.append(dict(zip(header, cells)))
    if header and rows:
        blocks.append(rows)

    if key is None:
        return blocks[0] if blocks else []
    for block in blocks:
        if block and key in block[0]:
            return block
    return []


def _backticked(cell: str) -> List[str]:
    return re.findall(r"`([^`]+)`", cell)


def _test_ref_exists(rel: str, per_file: Dict[str, List[str]]) -> bool:
    """`tests/x.py::test_a` 或 `tests/x.py` 是否存在（后者要求文件里有用例）。"""
    if "::" not in rel:
        return bool(per_file.get(rel))
    file_part, func = rel.split("::", 1)
    return func in per_file.get(file_part, [])


# --------------------------------------------------------------------------- #
# S8-01 全局需求追溯
# --------------------------------------------------------------------------- #
def audit_s8_01(root: Path) -> Dict[str, Any]:
    universe = requirement_universe(root)
    _, _, per_file = count_tests(root)
    text = read(root, "docs/TRACEABILITY.md")
    items: List[Dict[str, Any]] = []

    if not text:
        items.append({"id": "-", "verdict": FAIL, "reason": "缺少 docs/TRACEABILITY.md"})
        return _verdict(
            "S8-01", items, universe, note="追溯矩阵缺失，需求无落点证据", score=f"0/{len(universe)}"
        )

    rows = parse_md_table(text, key="需求ID")
    covered = {r.get("需求ID") or r.get("需求") or "": r for r in rows}
    traced = 0
    for rid in universe:
        row = covered.get(rid)
        if row is None:
            items.append({"id": rid, "verdict": FAIL, "reason": "追溯矩阵无此行"})
            continue
        status = (row.get("状态") or "").strip()
        code_cell = row.get("落点") or ""
        test_cell = row.get("测试") or ""
        evidence = (row.get("证据") or "").strip()
        if status in ("implemented", "实现"):
            missing_code = [p for p in _backticked(code_cell) if not (root / p).exists()]
            tests = [t for t in _backticked(test_cell) if t.startswith("tests/")]
            bad_tests = [t for t in tests if not _test_ref_exists(t, per_file)]
            if not _backticked(code_cell):
                items.append({"id": rid, "verdict": FAIL, "reason": "implemented 但未给出落点文件"})
            elif missing_code:
                items.append({"id": rid, "verdict": FAIL, "reason": f"落点文件不存在：{missing_code}"})
            elif not tests:
                items.append({"id": rid, "verdict": FAIL, "reason": "implemented 但未绑定测试"})
            elif bad_tests:
                items.append({"id": rid, "verdict": FAIL, "reason": f"测试引用不存在：{bad_tests}"})
            else:
                traced += 1
                items.append({"id": rid, "verdict": PASS, "reason": f"代码+测试齐全（{tests[0]}）"})
        elif status in ("deferred", "延后", "blocked"):
            if evidence:
                traced += 1
                items.append({"id": rid, "verdict": PASS, "reason": f"显式延后：{evidence[:40]}"})
            else:
                items.append({"id": rid, "verdict": FAIL, "reason": "延后但未写裁决依据"})
        else:
            items.append({"id": rid, "verdict": FAIL, "reason": f"状态非法：{status!r}"})

    extra = sorted(set(covered) - set(universe) - {""})
    return _verdict(
        "S8-01",
        items,
        universe,
        note=f"需求全集 {len(universe)} 条，可追溯 {traced} 条；矩阵多出 {extra or '无'}",
        score=f"{traced}/{len(universe)}",
    )


# --------------------------------------------------------------------------- #
# S8-02 文档完整
# --------------------------------------------------------------------------- #
def _doc_claims(root: Path, gets: Sequence[str], posts: Sequence[str], n_tests: int, n_files: int) -> List[Dict[str, Any]]:
    """文档声明值 vs 代码实算值。只检查「可数事实」，主观描述不在此列。"""
    checks: List[Dict[str, Any]] = []
    sources = ("README.md", "docs/ARCHITECTURE.md", "docs/REAL_ENGINE.md")
    patterns: List[Tuple[str, int, str]] = [
        (r"(\d+)\s*个\s*GET", len(gets), "GET 路由数"),
        (r"(\d+)\s*个\s*POST", len(posts), "POST 路由数"),
        (r"(?<!个 )(\d+)\s*GET\b", len(gets), "GET 路由数"),
        (r"(?<!个 )(\d+)\s*POST\b", len(posts), "POST 路由数"),
        (r"(\d+)\s*条只读接口", len(gets), "只读接口数"),
        (r"(\d+)\s*条\s*(?:unittest|单元测试|测试)", n_tests, "测试条数"),
        (r"(\d+)\s*个测试文件", n_files, "测试文件数"),
    ]

    for rel in sources:
        for lineno, line in enumerate(read(root, rel).splitlines(), 1):
            seen: set = set()
            claims: List[Tuple[str, int, str]] = []
            for pat, actual, label in patterns:
                m = re.search(pat, line)
                if m is None:
                    continue
                key = (m.span(), label)
                if key not in seen:
                    seen.add(key)
                    claims.append((m.group(0).strip(), actual, label))
            if "测试" in line and not any(c[2] == "测试条数" for c in claims):
                # 「（71 条）」这类省略了量词宾语的写法，同样属于可数事实
                m = re.search(r"(\d+)\s*条", line)
                if m:
                    claims.append((m.group(0).strip(), n_tests, "测试条数"))
            for claim, actual, label in claims:
                got = int(re.search(r"\d+", claim).group(0))
                if got != actual:
                    checks.append(
                        {
                            "verdict": FAIL,
                            "where": f"{rel}:{lineno}",
                            "reason": f"{label}声明「{claim}」，代码实算 {actual}",
                        }
                    )
    return checks


def audit_s8_02(root: Path) -> Dict[str, Any]:
    gets, posts = count_routes(root)
    n_tests, files, _ = count_tests(root)
    items: List[Dict[str, Any]] = []

    missing = [d for d in REQUIRED_DOCS if not (root / d).is_file()]
    for doc in REQUIRED_DOCS:
        items.append(
            {
                "verdict": FAIL if doc in missing else PASS,
                "where": doc,
                "reason": "缺失" if doc in missing else "存在",
            }
        )

    # 契约文档必须与代码路由集合逐条一致（能比的用 Diff）
    contract = read(root, "docs/API_CONTRACT.md")
    if contract:
        declared = set(re.findall(r"`(/api/[^`]+)`", contract))
        for path in sorted(declared ^ (set(gets) | set(posts))):
            items.append(
                {
                    "verdict": FAIL,
                    "where": "docs/API_CONTRACT.md",
                    "reason": f"契约与代码不一致：{path}",
                }
            )
    items.extend(_doc_claims(root, gets, posts, n_tests, len(files)))

    return _verdict(
        "S8-02",
        items,
        REQUIRED_DOCS,
        note=f"代码实算：{len(gets)} GET + {len(posts)} POST，{len(files)} 个测试文件 {n_tests} 条用例",
    )


# --------------------------------------------------------------------------- #
# S8-03 监控告警
# --------------------------------------------------------------------------- #
def audit_s8_03(root: Path) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    server = read(root, "console_server.py")
    watchdog = read(root, "tools/watchdog.py")
    mon = read(root, "docs/MONITORING.md")
    api_tests = read(root, "tests/test_api.py")

    items.append(
        {
            "verdict": PASS if '"/api/health"' in server else FAIL,
            "where": "console_server.py",
            "reason": "健康检查路由" if '"/api/health"' in server else "缺少 /api/health",
        }
    )
    absent = [k for k in HEALTH_KEYS if f'"{k}"' not in server]
    items.append(
        {
            "verdict": FAIL if absent else PASS,
            "where": "console_server.py",
            "reason": f"健康信号缺 {absent}" if absent else f"健康信号齐全 {list(HEALTH_KEYS)}",
        }
    )
    items.append(
        {
            "verdict": PASS if "/api/health" in api_tests else FAIL,
            "where": "tests/test_api.py",
            "reason": "健康契约有用例锁定" if "/api/health" in api_tests else "健康契约无用例",
        }
    )

    if not watchdog:
        items.append({"verdict": FAIL, "where": "tools/watchdog.py", "reason": "无告警执行器"})
    else:
        needs = ("/api/health", "exit", "webhook")
        gap = [n for n in needs if n not in watchdog]
        items.append(
            {
                "verdict": FAIL if gap else PASS,
                "where": "tools/watchdog.py",
                "reason": f"执行器缺 {gap}" if gap else "执行器具备探活/退出码/告警通道",
            }
        )

    sections = ("信号", "阈值", "告警", "处置")
    gap = [s for s in sections if s not in mon]
    items.append(
        {
            "verdict": FAIL if (not mon or gap) else PASS,
            "where": "docs/MONITORING.md",
            "reason": "手册缺失" if not mon else (f"缺章节 {gap}" if gap else "信号/阈值/告警/处置齐备"),
        }
    )
    return _verdict("S8-03", items, HEALTH_KEYS, note="监控告警五项：健康路由 / 信号 / 契约用例 / 执行器 / 手册")


# --------------------------------------------------------------------------- #
# S8-04 漏检回流
# --------------------------------------------------------------------------- #
def audit_s8_04(root: Path) -> Dict[str, Any]:
    text = read(root, "docs/DEFECT_BACKFLOW.md")
    items: List[Dict[str, Any]] = []
    if not text:
        items.append({"verdict": FAIL, "where": "docs/DEFECT_BACKFLOW.md", "reason": "漏检回流台账缺失"})
        return _verdict("S8-04", items, BACKFLOW_FIELDS, note="无台账即无法回流")

    rows = parse_md_table(text, key="found_at_stage")
    header_ok = bool(rows) and all(f in (rows[0] if rows else {}) for f in BACKFLOW_FIELDS)

    if not rows:
        items.append({"verdict": FAIL, "where": "docs/DEFECT_BACKFLOW.md", "reason": "台账无可校验的数据行"})
    elif not header_ok:
        items.append(
            {
                "verdict": FAIL,
                "where": "docs/DEFECT_BACKFLOW.md",
                "reason": f"表头缺字段，必须有 {list(BACKFLOW_FIELDS)}",
            }
        )
    else:
        for idx, row in enumerate(rows, 1):
            missing = [f for f in BACKFLOW_FIELDS if not row.get(f) or row.get(f) in ("-", "—")]
            layer = (row.get("root_cause_layer") or "").strip("` ")
            if missing:
                items.append({"verdict": FAIL, "where": f"第 {idx} 行", "reason": f"缺字段 {missing}"})
            elif layer not in VALID_LAYERS:
                items.append({"verdict": FAIL, "where": f"第 {idx} 行", "reason": f"层名非法：{layer}"})
            else:
                items.append({"verdict": PASS, "where": f"第 {idx} 行", "reason": f"{row.get('id', '')} 字段齐全，层={layer}"})
    return _verdict("S8-04", items, BACKFLOW_FIELDS, note="漏检记录逐行校验字段与归因层")


# --------------------------------------------------------------------------- #
# 汇总
# --------------------------------------------------------------------------- #
def _verdict(
    cid: str, items: Sequence[Dict[str, Any]], universe: Iterable[str], note: str, score: Optional[str] = None
) -> Dict[str, Any]:
    fails = [i for i in items if i["verdict"] == FAIL]
    unc = [i for i in items if i["verdict"] == UNCERTAIN]
    total = len(items)
    ok = total - len(fails) - len(unc)
    verdict = FAIL if fails else (UNCERTAIN if unc else PASS)
    universe = list(universe)
    return {
        "id": cid,
        "verdict": verdict,
        "score": score or f"{ok}/{total}",
        "items": list(items),
        "note": note,
        "universe": len(universe),
    }


def run(root: Path) -> Dict[str, Any]:
    criteria = [audit_s8_01(root), audit_s8_02(root), audit_s8_03(root), audit_s8_04(root)]
    verdicts = {c["id"]: c["verdict"] for c in criteria}
    if FAIL in verdicts.values():
        overall = FAIL
    elif UNCERTAIN in verdicts.values():
        overall = UNCERTAIN
    else:
        overall = PASS
    return {"root": str(root), "overall": overall, "criteria": criteria}


def render(report: Dict[str, Any]) -> str:
    lines = [f"S8 交付/上线 审计  root={report['root']}  总体={report['overall'].upper()}", ""]
    for crit in report["criteria"]:
        lines.append(f"[{crit['verdict'].upper():9s}] {crit['id']}  {crit['score']}  {crit['note']}")
        for item in crit["items"]:
            if item["verdict"] != PASS:
                tag = f"{item['id']} " if item.get("id") and item["id"] != "-" else ""
                lines.append(f"    - {tag}{item.get('where', '')}: {item.get('reason', '')}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="S8 四项判据确定性审计")
    parser.add_argument("--root", default=str(ROOT), help="审计根目录（默认本目录）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    report = run(Path(args.root).resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))
    if report["overall"] == PASS:
        return 0
    return 2 if report["overall"] == UNCERTAIN else 1


if __name__ == "__main__":
    sys.exit(main())
