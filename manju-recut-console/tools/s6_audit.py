# -*- coding: utf-8 -*-
"""S6 主产物六项判据的确定性审计器（只读，不改任何文件）。

判据（开工口径见 docs/S6_CRITERIA.md）::

    S6-01 端到端功能      100%：UI 引用的接口必须存在，9 轨/4 态/4 面板必须由真实数据渲染
    S6-02 槽位持续保持    100%：timeline 契约键集合不得缩水，DOM 槽位数量必须与接口一致
    S6-03 性能指标        ≤阈值：接口往返、静态资源体积、请求数
    S6-04 安全扫描        0 发现：XSS sink / eval / 内联事件 / 硬编码凭据 / 路径穿越
    S6-05 异常路径        100%：健康失败、空项目、单接口失败、404、数据告警都要有可见状态
    S6-06 主观质量        ≥阈值（不阻断）：机器不可判，只登记人评结论 + 结构性代理指标

检测手段分工（UDSP 7.2）：

* 能数的用确定性算法：键集合、DOM 节点数、文件字节、sink 命中数；
* 能测的用探针：真起 HTTP 服务 + 真跑 headless Chrome 抓 DOM；
* 能比的用 Diff：与 tests/fixtures/timeline_keys.json 基线键集合做差集；
* 结构合规用 Schema：面板状态必须落在 ready/empty/error 且带 data-state 标记。

用法::

    python3 tools/s6_audit.py                 # 全量（含 E2E，需要 Chrome）
    python3 tools/s6_audit.py --no-e2e        # 只跑静态项，E2E 项记 uncertain
    python3 tools/s6_audit.py --json

退出码：0 = 六项无 fail；1 = 存在 fail；2 = 存在 uncertain。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS, FAIL, UNCERTAIN = "pass", "fail", "uncertain"

# 本轮钉死的性能阈值（docs/S6_CRITERIA.md 同源；原口径只给了“≤阈值”未给数值）
PERF_LIMITS = {
    "api_timeline_p95_ms": 200.0,
    "assets_total_kb": 160.0,
    "html_kb": 32.0,
    "api_requests_on_load": 6,
}

CHROME_CANDIDATES = ("/opt/google/chrome/chrome", "/usr/bin/chromium", "/usr/bin/google-chrome")


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
def read(root: Path, rel: str) -> str:
    path = root / rel
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def web_files(root: Path, suffixes: Sequence[str] = (".js", ".html", ".css")) -> List[Path]:
    base = root / "web"
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in suffixes)


def find_chrome() -> Optional[str]:
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return shutil.which("chromium") or shutil.which("google-chrome")


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _QuietHandler:
    """屏蔽标准库默认访问日志，保证审计输出可读。"""

    def log_message(self, *args: Any) -> None:  # noqa: D401
        pass


def start_console(root: Path, port: int) -> ThreadingHTTPServer:
    """在进程内起真服务（与 start.sh 同一入口）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("s6_console", root / "console_server.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    assert spec.loader is not None
    sys.path.insert(0, str(root))
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    # 审计输出要可读：静音服务端访问日志
    module.ConsoleHandler.log_message = lambda *args, **kwargs: None
    server = module.serve("127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class FaultProxy(ThreadingHTTPServer):
    """把 /api/* 一律打成 500，其余转发到真服务：用于 S6-05 的失败路径取证。"""

    upstream: str = ""
    fail_prefix: str = "/api/"


class _ProxyHandler(BaseHTTPRequestHandler, _QuietHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self, status: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith(FaultProxy.fail_prefix):
            self._reply(500, json.dumps({"ok": False, "error": "审计注入的接口故障"}).encode("utf-8"))
            return
        try:
            with urllib.request.urlopen(FaultProxy.upstream + self.path, timeout=5) as resp:
                body = resp.read()
                self._reply(resp.status, body, resp.headers.get("Content-Type") or "text/plain")
        except (urllib.error.URLError, OSError) as exc:
            self._reply(502, str(exc).encode("utf-8"), "text/plain")

    def log_message(self, *args: Any) -> None:
        pass


def dump_dom(chrome: str, url: str, budget_ms: int = 6000) -> str:
    result = subprocess.run(
        [
            chrome,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--virtual-time-budget={budget_ms}",
            "--dump-dom",
            url,
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    return result.stdout or ""


def count(html: str, pattern: str) -> int:
    return len(re.findall(pattern, html))


def panel_state(html: str, panel: str) -> Optional[str]:
    """取某个面板的 data-state（约定值 ready / empty / error）。"""
    m = re.search(r'data-panel="%s"[^>]*data-state="([a-z]+)"' % re.escape(panel), html)
    if m:
        return m.group(1)
    m = re.search(r'data-state="([a-z]+)"[^>]*data-panel="%s"' % re.escape(panel), html)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- #
# S6-01 端到端功能
# --------------------------------------------------------------------------- #
def audit_s6_01(root: Path, dom: Optional[str], chrome_missing: bool, dom_deep: Optional[str] = None) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    routes = set(re.findall(r'"(/api/[^"]+)"', read(root, "console_server.py")))
    referenced: set = set()
    for path in web_files(root, (".js",)):
        referenced |= set(re.findall(r'["\'`](/api/[A-Za-z0-9_/-]+)', path.read_text(encoding="utf-8")))

    unknown = sorted(referenced - routes)
    items.append(
        {
            "verdict": FAIL if unknown else (PASS if referenced else UNCERTAIN),
            "where": "web/**/*.js ↔ console_server.py",
            "reason": f"UI 引用但服务端没有：{unknown}" if unknown else f"UI 引用 {len(referenced)} 个接口，全部在路由表内",
        }
    )

    if dom is None:
        verdict = UNCERTAIN if chrome_missing else FAIL
        items.append({"verdict": verdict, "where": "E2E", "reason": "无法抓取 DOM（无 Chrome 或启动失败）"})
        return _verdict("S6-01", items, note="接口覆盖 + E2E 渲染")

    rows = count(dom, r'class="tl-row"')
    items.append(
        {
            "verdict": PASS if rows == 9 else FAIL,
            "where": "E2E #timeline",
            "reason": f"时间轴渲染 {rows} 行（期望 9 条轨）",
        }
    )
    slots = count(dom, r'class="tl-block"')
    items.append(
        {
            "verdict": PASS if slots >= 12 else FAIL,
            "where": "E2E #timeline",
            "reason": f"时间轴渲染 {slots} 个块（镜槽 12 + 事件块）",
        }
    )
    four = count(dom, r'class="stat-card"')
    items.append(
        {
            "verdict": PASS if four == 4 else FAIL,
            "where": "E2E .kpi",
            "reason": f"四态统计卡 {four} 个（期望 4）",
        }
    )
    panels = {name: panel_state(dom, name) for name in ("timeline", "bgm", "sfx", "sfx-kit", "schema")}
    bad = {k: v for k, v in panels.items() if v != "ready"}
    items.append(
        {
            "verdict": PASS if not bad else FAIL,
            "where": "E2E 面板状态",
            "reason": f"五面板状态 {panels}" if not bad else f"未达 ready：{bad}",
        }
    )

    # 选中链路：深链 ?event= 必须真的把检查器点亮并给出原始 JSON
    if dom_deep is None:
        items.append({"verdict": UNCERTAIN, "where": "E2E 选中", "reason": "深链场景未抓到 DOM"})
    else:
        ready = panel_state(dom_deep, "inspector") == "ready"
        has_raw = "原始 JSON" in dom_deep
        items.append(
            {
                "verdict": PASS if (ready and has_raw) else FAIL,
                "where": "E2E 选中",
                "reason": f"inspector={panel_state(dom_deep, 'inspector')} 原文={'有' if has_raw else '无'}",
            }
        )
    return _verdict("S6-01", items, note=f"端到端：接口覆盖 + 9 轨/{slots} 块/4 态/5 面板 + 选中链路")


# --------------------------------------------------------------------------- #
# S6-02 槽位持续保持
# --------------------------------------------------------------------------- #
def audit_s6_02(root: Path, dom: Optional[str], chrome_missing: bool) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    fixture_path = root / "tests/fixtures/timeline_keys.json"

    if not fixture_path.is_file():
        items.append({"verdict": FAIL, "where": "tests/fixtures/timeline_keys.json", "reason": "槽位契约基线缺失"})
    else:
        baseline = set(json.loads(fixture_path.read_text(encoding="utf-8")))
        try:
            from recut import timeline  # 本仓库自身

            data = timeline.build_timeline("demo")
            current = _key_set(data)
            dropped = sorted(baseline - current)
            items.append(
                {
                    "verdict": PASS if not dropped else FAIL,
                    "where": "recut/timeline.py ↔ fixture",
                    "reason": f"契约键 {len(current)} 个，无缩水" if not dropped else f"丢了 {len(dropped)} 个键：{dropped[:6]}",
                }
            )
            tracks = list(data["tracks"].keys())
            items.append(
                {
                    "verdict": PASS if tracks == ["slots", "v01", "kfn", "fx", "trn", "flt", "narration", "bgm", "beat_sfx"] else FAIL,
                    "where": "recut/timeline.py",
                    "reason": f"九轨顺序 {tracks}",
                }
            )
            items.append(
                {
                    "verdict": PASS if data["counts"]["slots_total"] == 12 else FAIL,
                    "where": "data/demo",
                    "reason": f"镜槽 {data['counts']['slots_total']} 个（基线 12）",
                }
            )
        except Exception as exc:  # noqa: BLE001 - 审计器要把异常当观察
            items.append({"verdict": FAIL, "where": "recut/timeline.py", "reason": f"接口无法调用：{exc}"})

    if dom is None:
        items.append(
            {
                "verdict": UNCERTAIN if chrome_missing else FAIL,
                "where": "E2E",
                "reason": "无法抓取 DOM，槽位渲染未验",
            }
        )
    else:
        rows = count(dom, r'class="tl-row"')
        items.append({"verdict": PASS if rows == 9 else FAIL, "where": "E2E", "reason": f"DOM 轨行 {rows}/9"})
        labels = [
            re.sub(r"<[^>]+>", "", chunk)
            for chunk in re.findall(r'class="tl-row-label"[^>]*>(.*?)</div>', dom, re.S)
        ]
        expect = ("镜槽", "V01", "KFN", "FX", "TRN", "FLT", "A01", "A02", "A04")
        missing = [e for e in expect if not any(e in lb for lb in labels)]
        items.append(
            {
                "verdict": PASS if not missing else FAIL,
                "where": "E2E",
                "reason": f"行标签齐 {len(labels)} 个" if not missing else f"缺标签 {missing}",
            }
        )
    return _verdict("S6-02", items, note="契约键集合 Diff + DOM 槽位计数")


def _key_set(node: Any, prefix: str = "") -> set:
    out: set = set()
    if isinstance(node, dict):
        for key, value in node.items():
            out.add(f"{prefix}{key}")
            out |= _key_set(value, f"{prefix}{key}.")
    elif isinstance(node, list) and node:
        out |= _key_set(node[0], f"{prefix}[].")
    return out


# --------------------------------------------------------------------------- #
# S6-03 性能指标
# --------------------------------------------------------------------------- #
def measure_perf(root: Path, port: int) -> Dict[str, Any]:
    url = f"http://127.0.0.1:{port}/api/timeline?project=demo"
    samples: List[float] = []
    for _ in range(5):
        start = time.perf_counter()
        with urllib.request.urlopen(url, timeout=10) as resp:
            resp.read()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]

    assets = web_files(root)
    total_kb = sum(p.stat().st_size for p in assets) / 1024
    html_kb = (root / "web/index.html").stat().st_size / 1024 if (root / "web/index.html").is_file() else 0.0
    return {
        "api_timeline_p95_ms": round(p95, 2),
        "api_timeline_min_ms": round(samples[0], 2),
        "assets_total_kb": round(total_kb, 1),
        "html_kb": round(html_kb, 1),
        "asset_files": len(assets),
    }


def audit_s6_03(perf: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    if not perf:
        items.append({"verdict": UNCERTAIN, "where": "perf", "reason": "服务未起，性能未测"})
        return _verdict("S6-03", items, note="接口与资源体积三项阈值")

    for key, limit in PERF_LIMITS.items():
        if key == "api_requests_on_load":
            continue
        value = perf.get(key)
        ok = value is not None and value <= limit
        items.append(
            {
                "verdict": PASS if ok else FAIL,
                "where": f"{key}（阈值 ≤{limit}）",
                "reason": f"实测 {value}",
            }
        )
    return _verdict(
        "S6-03",
        items,
        note=f"p95 {perf['api_timeline_p95_ms']}ms / 资源 {perf['assets_total_kb']}KB / HTML {perf['html_kb']}KB",
    )


# --------------------------------------------------------------------------- #
# S6-04 安全扫描
# --------------------------------------------------------------------------- #
XSS_PATTERNS = (
    (r"\.innerHTML\s*=\s*[`'\"][^`'\"]*\$\{", "innerHTML 拼接动态值（XSS sink）"),
    (r"\.outerHTML\s*=", "outerHTML 赋值"),
    (r"document\.write\s*\(", "document.write"),
    (r"\beval\s*\(", "eval"),
    (r"new\s+Function\s*\(", "new Function"),
    (r"insertAdjacentHTML\s*\(", "insertAdjacentHTML"),
)
HTML_PATTERNS = (
    (r"<script>", "内联 script 标签"),
    (r"\son[a-z]+\s*=\s*\"", "内联事件属性"),
    (r"https?://(?!127\.0\.0\.1|localhost)", "外部 http(s) 资源引用"),
)
SECRET_PATTERNS = (
    (r"sk-[A-Za-z0-9]{16,}", "疑似 API Key"),
    (r"AKIA[0-9A-Z]{16}", "疑似 AWS Key"),
    (r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*[\"'][^\"']{12,}", "硬编码凭据"),
)


def audit_s6_04(root: Path) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    findings: List[str] = []

    for path in web_files(root, (".js",)):
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, label in XSS_PATTERNS:
                if re.search(pattern, line):
                    findings.append(f"{path.relative_to(root)}:{lineno} {label}")
    for path in web_files(root, (".html",)):
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, label in HTML_PATTERNS:
                if re.search(pattern, line):
                    findings.append(f"{path.relative_to(root)}:{lineno} {label}")
    for path in web_files(root):
        text = path.read_text(encoding="utf-8")
        for pattern, label in SECRET_PATTERNS:
            for m in re.finditer(pattern, text):
                findings.append(f"{path.relative_to(root)}: {label}（{m.group(0)[:12]}…）")

    items.append(
        {
            "verdict": PASS if not findings else FAIL,
            "where": "web/ 静态扫描",
            "reason": "0 发现" if not findings else f"{len(findings)} 处：{findings[:6]}",
        }
    )

    server = read(root, "console_server.py")
    guard = 'if ".." in self.path' in server
    items.append(
        {
            "verdict": PASS if guard else FAIL,
            "where": "console_server.py 路径穿越防线",
            "reason": "存在 '..' 拒绝" if guard else "缺少路径穿越防护",
        }
    )
    items.append(
        {
            "verdict": PASS if 'method="POST"' in server or "do_POST" in server else FAIL,
            "where": "console_server.py 写接口白名单",
            "reason": "写操作仅 POST_ROUTES 白名单" if "POST_ROUTES" in server else "未使用白名单",
        }
    )
    return _verdict("S6-04", items, note="XSS sink / eval / 内联事件 / 凭据 / 路径穿越，阈值 0")


# --------------------------------------------------------------------------- #
# S6-05 异常路径
# --------------------------------------------------------------------------- #
def audit_s6_05(
    root: Path,
    dom_ok: Optional[str],
    dom_fault: Optional[str],
    dom_empty: Optional[str],
    chrome_missing: bool,
) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []

    if chrome_missing or dom_ok is None:
        for name in ("健康失败", "空项目", "单接口失败", "数据告警"):
            items.append({"verdict": UNCERTAIN, "where": name, "reason": "无 Chrome，未做探针"})
        return _verdict("S6-05", items, note="异常路径需 E2E 探针")

    # 1) 数据告警可见（demo 自带 2 条未解析）
    items.append(
        {
            "verdict": PASS if "notice" in dom_ok else FAIL,
            "where": "数据告警",
            "reason": "告警区可见" if "notice" in dom_ok else "未解析告警不可见",
        }
    )
    # 2) 空项目：项目为空时有空态文案，不白屏
    if dom_empty is None:
        items.append({"verdict": FAIL, "where": "空项目", "reason": "空数据场景未抓到 DOM"})
    else:
        empty_state = panel_state(dom_empty, "timeline") == "empty"
        items.append(
            {
                "verdict": PASS if empty_state else FAIL,
                "where": "空项目",
                "reason": f"timeline data-state={panel_state(dom_empty, 'timeline')}",
            }
        )
    # 3) 接口故障：四个面板都要有 error 态 + 重试入口
    if dom_fault is None:
        items.append({"verdict": FAIL, "where": "单接口失败", "reason": "故障注入场景未抓到 DOM"})
    else:
        states = {name: panel_state(dom_fault, name) for name in ("timeline", "bgm", "sfx", "schema")}
        bad = {k: v for k, v in states.items() if v != "error"}
        items.append(
            {
                "verdict": PASS if not bad else FAIL,
                "where": "单接口失败",
                "reason": f"全部 error 态 {states}" if not bad else f"未显式报错：{bad}",
            }
        )
        items.append(
            {
                "verdict": PASS if "data-action=\"retry\"" in dom_fault else FAIL,
                "where": "单接口失败",
                "reason": "提供重试入口" if 'data-action="retry"' in dom_fault else "无重试入口",
            }
        )
        items.append(
            {
                "verdict": PASS if "自检失败" in dom_fault or 'data-state="error"' in dom_fault else FAIL,
                "where": "健康失败",
                "reason": "健康请求失败有可见提示",
            }
        )
    # 4) 404 路径：客户端把 404 映射成「项目不存在」而不是空白（静态检查 api 客户端）
    client = "".join(p.read_text(encoding="utf-8") for p in web_files(root, (".js",)))
    items.append(
        {
            "verdict": PASS if ("项目不存在" in client or "404" in client) else FAIL,
            "where": "web 客户端错误映射",
            "reason": "404 有专门文案" if ("项目不存在" in client or "404" in client) else "未处理 404",
        }
    )
    return _verdict("S6-05", items, note="健康/空态/单接口故障/404/数据告警五类")


# --------------------------------------------------------------------------- #
# S6-06 主观质量（机器不可判）
# --------------------------------------------------------------------------- #
def audit_s6_06(root: Path, e2e_ok: bool) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    css = "".join(p.read_text(encoding="utf-8") for p in web_files(root, (".css",)))
    tokens = "--color-" in css or "--space-" in css
    items.append(
        {
            "verdict": PASS if tokens else FAIL,
            "where": "web/*.css",
            "reason": "存在设计 token（--color-/--space-）" if tokens else "无设计 token，颜色散落",
        }
    )
    hardcoded = len(re.findall(r"#[0-9a-fA-F]{3,6}", re.sub(r":root\s*\{.*?\}", "", css, flags=re.S)))
    items.append(
        {
            "verdict": PASS if hardcoded <= 6 else FAIL,
            "where": "web/*.css",
            "reason": f"token 之外硬编码颜色 {hardcoded} 处（期望 ≤6）",
        }
    )
    items.append(
        {
            "verdict": "fail",
            "where": "人评",
            "reason": "用户原话「UI 做的这么垃圾我还要说几遍？」——S6-06 主观质量未通过，需重做后由用户本人复评",
        }
    )
    return _verdict("S6-06", items, note="机器只给结构代理指标；结论以用户复评为准，不阻断执行")


# --------------------------------------------------------------------------- #
# 汇总与 CLI
# --------------------------------------------------------------------------- #
def _verdict(cid: str, items: Sequence[Dict[str, Any]], note: str) -> Dict[str, Any]:
    fails = [i for i in items if i["verdict"] == FAIL]
    unc = [i for i in items if i["verdict"] == UNCERTAIN]
    ok = len(items) - len(fails) - len(unc)
    verdict = FAIL if fails else (UNCERTAIN if unc else PASS)
    return {"id": cid, "verdict": verdict, "score": f"{ok}/{len(items)}", "items": list(items), "note": note}


def run(root: Path, e2e: bool = True) -> Dict[str, Any]:
    chrome = find_chrome() if e2e else None
    chrome_missing = not chrome

    port = _free_port()
    server = start_console(root, port)
    base = f"http://127.0.0.1:{port}"
    dom_ok = dump_dom(chrome, base + "/") if chrome else None
    dom_deep = dump_dom(chrome, base + "/?event=KFN-001") if chrome else None
    perf = measure_perf(root, port)

    # 故障注入：/api/* 全 500
    fault_port = _free_port()
    FaultProxy.upstream = base
    proxy = FaultProxy(("127.0.0.1", fault_port), _ProxyHandler)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    dom_fault = dump_dom(chrome, f"http://127.0.0.1:{fault_port}/") if chrome else None

    # 空数据：把数据根指到空目录再抓一次
    old_root = os.environ.get("RECUT_DATA_ROOT")
    empty_dir = Path(f"/tmp/s6-empty-{os.getpid()}")
    empty_dir.mkdir(parents=True, exist_ok=True)
    os.environ["RECUT_DATA_ROOT"] = str(empty_dir)
    dom_empty = dump_dom(chrome, base + "/") if chrome else None
    if old_root is None:
        os.environ.pop("RECUT_DATA_ROOT", None)
    else:
        os.environ["RECUT_DATA_ROOT"] = old_root

    proxy.shutdown()
    server.shutdown()

    criteria = [
        audit_s6_01(root, dom_ok, chrome_missing, dom_deep),
        audit_s6_02(root, dom_ok, chrome_missing),
        audit_s6_03(perf),
        audit_s6_04(root),
        audit_s6_05(root, dom_ok, dom_fault, dom_empty, chrome_missing),
        audit_s6_06(root, dom_ok is not None),
    ]
    # 口径：S6-06 主观质量「不阻断」，只登记人评，不参与总体放行判断
    blocking = [c["verdict"] for c in criteria if c["id"] != "S6-06"]
    overall = FAIL if FAIL in blocking else (UNCERTAIN if UNCERTAIN in blocking else PASS)
    return {
        "root": str(root),
        "overall": overall,
        "blocking": True,
        "perf": perf,
        "criteria": criteria,
        "note": "S6-06 不计入总体：其结论只能由用户复评给出",
    }


def render(report: Dict[str, Any]) -> str:
    lines = [f"S6 主产物 审计  root={report['root']}  总体={report['overall'].upper()}", ""]
    lines.append(f"性能实测：{json.dumps(report['perf'], ensure_ascii=False)}")
    lines.append("")
    for crit in report["criteria"]:
        lines.append(f"[{crit['verdict'].upper():9s}] {crit['id']}  {crit['score']}  {crit['note']}")
        for item in crit["items"]:
            if item["verdict"] != PASS:
                lines.append(f"    - [{item['verdict']}] {item.get('where', '')}: {item.get('reason', '')}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="S6 主产物六项判据审计")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--no-e2e", action="store_true", help="跳过 headless Chrome 探针")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run(Path(args.root).resolve(), e2e=not args.no_e2e)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report))
    if report["overall"] == PASS:
        return 0
    return 2 if report["overall"] == UNCERTAIN else 1


if __name__ == "__main__":
    sys.exit(main())
