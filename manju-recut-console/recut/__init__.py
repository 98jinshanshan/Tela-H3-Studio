# -*- coding: utf-8 -*-
"""漫剧重剪控制台（manju-recut-console）。

隔离边界：
* 不 import Tela Studio 的任何模块，双方只通过 HTTP 契约交互（见 recut/tela_bridge.py）；
* 不派发生成任务、不申请显存、不写 Tela 配置；
* 项目数据真源是本目录 data/<project>/，与仓库根目录的 studio/ 互不影响。
"""

__version__ = "0.1.0"
