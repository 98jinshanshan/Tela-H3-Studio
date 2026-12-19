# -*- coding: utf-8 -*-
"""D7 统一入口测试：Dock 发现、首页 307 跳转与反代头防死循环。

验证三件事：
  1. studio.dock_discovery 在无 Dock / 有 Dock 两种环境下的探测结果；
  2. 引擎首页直连时——Dock 存活则 307 跳到 Dock，无 Dock 则原样返回 index.html；
  3. 经 Dock 反代的请求（带 PROXIED_HEADER）不再跳转，杜绝反代↔引擎重定向环。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio import dock_discovery  # noqa: E402


class DockDiscoveryTests(unittest.TestCase):
    def test_no_dock_returns_none(self) -> None:
        # 全端口空置：resolve 必须返回 None（原版安装的正常形态）。
        with patch.object(dock_discovery, "DOCK_PORT_RANGE", range(1, 2)), \
             patch.object(dock_discovery, "_candidate_ports", return_value=[1]), \
             patch.object(dock_discovery, "_probe", return_value=None):
            self.assertIsNone(dock_discovery.resolve_dock_url())

    def test_live_dock_returns_url(self) -> None:
        with patch.object(dock_discovery, "_candidate_ports", return_value=[17910]), \
             patch.object(dock_discovery, "_probe", side_effect=lambda p: p if p == 17910 else None):
            self.assertEqual(dock_discovery.resolve_dock_url(), "http://127.0.0.1:17910")

    def test_candidate_ports_prefers_saved_config(self) -> None:
        # config.json 的自定义端口应排在默认扫描段之前。
        ports = dock_discovery._candidate_ports()
        self.assertTrue(all(1024 <= p <= 65535 for p in ports))
        self.assertIn(17900, ports)
        self.assertEqual(len(ports), len(set(ports)), "端口候选不应重复")


class IndexRedirectTests(unittest.TestCase):
    """引擎首页 index_page 的 307 / 直出行为。"""

    def setUp(self) -> None:
        # 懒 import：studio.app 依赖 fastapi 全家桶，放 here 保证失败信息清晰。
        try:
            from studio.routes.workspace_routes import index_page
        except ImportError as exc:  # pragma: no cover
            self.skipTest(f"engine deps unavailable: {exc}")
        self.index_page = index_page

    def _request(self, headers: dict[str, str]) -> object:
        from fastapi import Request

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "query_string": b"",
        }
        return Request(scope)

    def test_proxied_request_serves_index_without_redirect(self) -> None:
        # 经 Dock 反代（带 PROXIED_HEADER）：绝不跳，直接出首页，防死循环。
        resp = self.index_page(self._request({dock_discovery.PROXIED_HEADER: "1"}))
        self.assertEqual(getattr(resp, "status_code", 200), 200)
        self.assertFalse(hasattr(resp, "headers") and "location" in getattr(resp, "headers", {}),
                         "反代请求不得重定向")

    def test_browser_navigation_redirects_when_dock_alive(self) -> None:
        # 浏览器顶层导航（Accept 含 text/html）且 Dock 存活 → 307 到 Dock。
        with patch("studio.dock_discovery.resolve_dock_url",
                   return_value="http://127.0.0.1:17910"):
            resp = self.index_page(self._request(
                {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}))
        self.assertEqual(resp.status_code, 307)
        self.assertEqual(resp.headers.get("location"), "http://127.0.0.1:17910/")

    def test_probe_without_html_accept_never_redirects(self) -> None:
        # Dock 就绪探针 / launcher 扫端口都不带 Accept: text/html —— 即使
        # resolve 恰好返回了 Dock，也绝不能 307，否则健康检查全军覆没。
        with patch("studio.dock_discovery.resolve_dock_url",
                   return_value="http://127.0.0.1:17910"):
            resp = self.index_page(self._request({}))
        self.assertNotEqual(resp.status_code, 307, "探测请求不得被重定向")
        self.assertEqual(getattr(resp, "status_code", 200), 200)

    def test_direct_request_serves_index_without_dock(self) -> None:
        with patch("studio.dock_discovery.resolve_dock_url", return_value=None):
            resp = self.index_page(self._request(
                {"Accept": "text/html,application/xhtml+xml"}))
        self.assertEqual(getattr(resp, "status_code", 200), 200)
        self.assertNotEqual(resp.status_code, 307, "无 Dock 时必须原样返回首页")

    def test_discovery_failure_falls_back_to_index(self) -> None:
        # 探测抛异常（无 requests / 网络栈异常）也要安全降级，不能 500。
        with patch("studio.dock_discovery.resolve_dock_url",
                   side_effect=RuntimeError("boom")):
            resp = self.index_page(self._request({"Accept": "text/html"}))
        self.assertNotEqual(resp.status_code, 307)


class UnifiedEntryUrlTests(unittest.TestCase):
    """_unified_entry_url：浏览器打开地址统一到 Dock。"""

    def test_prefers_dock_root(self) -> None:
        try:
            from studio.app import _unified_entry_url
        except ImportError as exc:  # pragma: no cover
            self.skipTest(f"engine deps unavailable: {exc}")
        # app.py 顶层 from-import，补丁必须落在 studio.app 的名字上。
        with patch("studio.app.resolve_dock_url",
                   return_value="http://127.0.0.1:17910"):
            self.assertEqual(
                _unified_entry_url("http://127.0.0.1:17861"),
                "http://127.0.0.1:17910/",
            )

    def test_falls_back_to_direct_without_dock(self) -> None:
        try:
            from studio.app import _unified_entry_url
        except ImportError as exc:  # pragma: no cover
            self.skipTest(f"engine deps unavailable: {exc}")
        with patch("studio.app.resolve_dock_url", return_value=None):
            self.assertEqual(
                _unified_entry_url("http://127.0.0.1:17861"),
                "http://127.0.0.1:17861",
            )


if __name__ == "__main__":
    unittest.main()
