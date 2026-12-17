# -*- coding: utf-8 -*-
"""桌面壳（可选层）：pywebview 原生窗口 + 单实例 + WebView2 回退。

边界：
* 业务本体（``recut/``、``console_server.py``、``web/``）保持零第三方依赖；
* 本包只在 ``python launcher.py`` 的默认窗口模式下被导入，
  ``--browser`` / ``--no-window`` 两个调试入口完全不碰它；
* 不改 ``console_server`` 的路由契约：``/api/shutdown`` 由
  :func:`desktop.lifecycle.install_shutdown_route` 在运行期给 handler 打补丁，
  ``console_server.POST_ROUTES`` 保持 10 GET + 5 POST 不变。

模块：
* :mod:`desktop.single_instance`  ``Global\\ManjuRecut`` 互斥量 + ``logs/app.lock``
* :mod:`desktop.window_state`    窗口尺寸/位置记忆（1440×900，最小 1180×720）
* :mod:`desktop.webview2`        WebView2 运行时探测（注册表 + msedgewebview2.exe）
* :mod:`desktop.lifecycle`       任务探测 / ``/api/shutdown`` / 关闭流程
* :mod:`desktop.app`             pywebview 窗口、原生 MessageBoxW 回退、单实例前置
"""

from __future__ import annotations

__all__ = ["app", "lifecycle", "single_instance", "webview2", "window_state"]
