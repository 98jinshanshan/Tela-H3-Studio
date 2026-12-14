# 001-recut-console · 任务清单（tasks）

> 规则：每条任务 = 可独立验收的最小单元；含 **ID / 目标 / 依赖 / 成本 / 涉及文件 / 映射（模块·节点·屏·R-UI）/ 验收命令**。
> 本轮（S2）**只做规格与原型**：`T-DOC-*`、`T-SPEC-*`、`T-ARCH-*`、`T-UI-*` 已在本分支完成；
> `T-M*` 为后续实施任务，**未开工**，仅登记。验收命令均为可执行命令，不写「人工检查」。
>
> 状态图例：`[x]` 本分支已完成 ｜ `[ ]` 未开工（后续阶段）

## 0. 本分支已完成（S2 交付物）

| ID | 目标 | 产出 | 验收命令 | 状态 |
|---|---|---|---|---|
| T-DOC-01 | 8 模块 / 41 节点 / 8 屏基线 | `docs/DESIGN_BASELINE.md` | `grep -c "^| [0-9]" docs/DESIGN_BASELINE.md` ≥ 41 | [x] |
| T-SPEC-01 | 22 条需求与验收 | `specs/001-recut-console/spec.md` | 22 个 `### R-` 标题 | [x] |
| T-SPEC-02 | 架构与技术决策 | `specs/001-recut-console/plan.md` | 12 条 `D-xx` + 零环表 | [x] |
| T-SPEC-03 | 数据模型 | `specs/001-recut-console/data-model.md` | 17 实体 + 10 条校验 V-01~10 | [x] |
| T-SPEC-04 | 模块接口四要素 | `specs/001-recut-console/contracts/module-interfaces.md` | 38 函数 × 4 要素 = 100% | [x] |
| T-SPEC-05 | HTTP 契约 | `specs/001-recut-console/contracts/http-api.md` | 增量 13 条 × 4 要素 | [x] |
| T-SPEC-06 | 调研记录 | `specs/001-recut-console/research.md` | 15 条 R-xx | [x] |
| T-ARCH-01 | 模块依赖图 | `docs/architecture/v3/01-modules.html` + png | `node bin/archify.mjs finalize` 回执 ok | [x] |
| T-ARCH-02 | 41 节点 DAG | `docs/architecture/v3/02-pipeline-dag.html` + png | 同上，节点数 41 | [x] |
| T-ARCH-03 | 8 屏 IA / 导航 | `docs/architecture/v3/03-screens-ia.html` + png | 同上，屏数 8 | [x] |
| T-ARCH-04 | 运行时与 Tela 边界 | `docs/architecture/v3/04-runtime-boundary.html` + png | 同上，含真源四表 | [x] |
| T-UI-01 | 屏0 总览（41 DAG / 九态 / 右栏 / 打开项目） | `design/v3/` | 浏览器点击路径 6 步 + 截图 | [x] |
| T-UI-02 | 屏1–5 阶段工作台（8/5/8/11/6） | 同上 | 每屏节点计数断言 | [x] |
| T-UI-03 | 屏6 作品库（ledger + 版本血缘） | 同上 | 筛选 4 维 + 版本列表 | [x] |
| T-UI-04 | 屏7 治理台（审计/多集/provider/AI/悬账） | 同上 | 5 个 tab 可切 + 悬账 4 条 | [x] |
| T-UI-05 | R-UI-12 三级防护（L1/L2/L3） | 同上 | `data-risk` 覆盖 100% | [x] |
| T-UI-06 | BGM 曲库 + 试听占位 | 同上 | 幕级 top-3 + 基线 + 试听按钮 | [x] |

## 1. M1 runner 核心（外部仓，契约对齐）

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M1-01 | 41 节点注册 + `deliverables` 非空 | — | L | `pipeline_manifest.py`（外部） | 全 41 · 屏0–5 · R-UI-05 | `python -c "from pipeline_manifest import NODES; assert len(NODES)==41; assert all(n['deliverables'] for n in NODES)"` |
| T-M1-02 | `compute()` 九态判定表落地 | T-M1-01 | M | `scripts/runner.py` | 全 41 · 屏0 · R-UI-03 | 41 行 fixture 逐项比对，差异 0 |
| T-M1-03 | agent 节点 `do_run()` 抛 `GATE_REQUIRED` | T-M1-02 | S | `scripts/runner.py` | `roots`/`s0_review`/`b0b1`/`b2_write`/`b4_anchor`/`g_select` · 屏1/2/4 · R-UI-04 | 单测：6 个 agent 节点调用次数 = 0 |
| T-M1-04 | `status_snapshot()` 输出 up_bad_map | T-M1-02 | S | `scripts/runner.py` | 全 41 · 屏0 | JSON schema 校验通过 |

## 2. M2 状态机与陈旧传导【推断】

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M2-01 | `propagate_stale()` 上游变更→下游 stale | T-M1-02 | M | `recut/state.py`（新） | 传导边 · 屏0 顶栏/屏3 时长闸 · R-DISP-01 | 改 `b3` 后 `b4` 起下游全 stale，数量 = 预期 18 |
| T-M2-02 | `impact()` 图遍历（不触发执行） | T-M2-01 | S | `recut/state.py` | 屏0 L3 面板 · R-UI-12 | `GET /api/impact/b3` 返回 `downstream_count=18` 且无回执新增 |
| T-M2-03 | 熔断：`max_rounds` / 同错 2 次停重试 | T-M2-01 | S | `recut/state.py` | 屏7 AI/悬账 · R-AI-03 | 连续 2 次同错后 `check_circuit.open=true` |
| T-M2-04 | receipts 对账（orphan/drift） | T-M2-01 | S | `recut/state.py` | 屏6 对账 · R-DISP-01 | 人为造 1 条 orphan，reconcile 报 1 |

## 3. M3 provider 层

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M3-01 | `probe()` 四探针并行（console/app/mcp/ffmpeg） | — | M | `recut/tela_bridge.py` | 屏0 健康条/屏7 · R-UI-02【推断】 | 全离线时 200 + 4 个 degrade，无 5xx |
| T-M3-02 | `enqueue()` 缺锚拒绝 + in-flight≤1 | T-M3-01 | M | `recut/tela_bridge.py` | `g_video` · 屏4 · R-TELA-02/04、R-DISP-01 | 无锚请求 400 且消息含缺锚项；并发 2 条第 2 条 409 |
| T-M3-03 | `contract_check()` 三类差异 + uncertain | T-M3-01 | M | `recut/tela_bridge.py` | `contract` · 屏7 · R-TELA-03 | 造 1 个类型变更 → `type_changed=1`；超时 → `uncertain=true` |
| T-M3-04 | 参数表哈希入 `contract_snapshot` | T-M3-03 | S | `recut/tela_bridge.py` | 屏7 provider · R-TELA-01 | 版本变化后 `param_hash` 改变且 `drift>0` |

## 4. M4 媒体节点库（29 节点，分批）

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M4-01 | 拆解 8 节点脚本 + schema | T-M1-01 | L | `recut/nodes/s0_*.py` | 8 节点 · 屏1 · R-UI-05/09 | 8/8 产物存在 + schema 通过 |
| T-M4-02 | 改编/配音 13 节点脚本 | T-M4-01 | L | `recut/nodes/b*.py`、`s7_*.py` | 13 节点 · 屏2/3 · R-UI-09 | 13/13 产物存在；`b2_write` 逐字不折叠 |
| T-M4-03 | 生成 11 节点脚本 | T-M4-02 | XL | `recut/nodes/g_*.py` | 11 节点 · 屏4 · R-UI-11、R-TELA | 11/11 产物存在；`g_select` 双栏候选 ≥2 |
| T-M4-04 | 组装 9 节点脚本 | T-M4-03 | L | `recut/nodes/s9_*.py`、`params_adapt.py` | 9 节点 · 屏5/6 · R-UI-10、R-LEDGER | 9/9 产物存在；A02 带 `in_s/out_s` |
| T-M4-05 | `slot_state()` 四态与九态隔离 | T-M4-03 | S | `recut/timeline.py` | `g_select` · 屏4 · C-06 | 四态取值 ⊆ 4 值枚举，且与九态集合交集 = ∅ |

## 5. M5 账本与血缘

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M5-01 | `next_event_id()` 五段制唯一 | — | S | `recut/ledger.py`（新） | 全 41 · 屏6 · R-LEDGER-01 | 生成 1000 条，重复 0，正则全命中 |
| T-M5-02 | `lineage()` 断点数 | T-M5-01 | M | `recut/ledger.py` | 屏6 · R-UI-07 | demo 全产物断点 = 0 |
| T-M5-03 | `versions()` + sha1 对比 | T-M5-01 | S | `recut/versions.py`（新） | 屏6 · R-UI-07 | 两版本列表倒序 + sha1 不同 |
| T-M5-04 | `mutate_trash()` 软删除 30 天 | T-M5-01 | S | `recut/store.py` | 屏7 悬账 · R-UI-12、R-STORE-01 | 删除后文件在 `_trash/{date}/`，`restorable_until` = +30d |
| T-M5-05 | 路径越界拒绝 | T-M5-04 | S | `recut/store.py` | 全局 · R-STORE-01 | `path=../../etc` → 400 |

## 6. M6 前端八屏

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M6-01 | 打开已有项目入口（R-UI-01 补缺） | T-M7-03 | S | `web/index.html`、`web/js/main.js` | 屏0 顶栏/屏6 · R-UI-01 | 点击后列表项数 = `/api/projects` 返回项数 |
| T-M6-02 | 屏0 41 节点三列 DAG | T-M7-02 | L | `web/js/main.js`、`web/css/layout.css` | 屏0 · R-UI-03 | `grep -c 'class="nd"'` = 41 |
| T-M6-03 | 节点详情右栏 + 执行控制分流 | T-M6-02 | M | `web/js/inspector.js` | 屏0 右栏 · R-UI-04 | blocked 节点点执行 → 0 请求；agent → 派发 |
| T-M6-04 | 产物行五元组渲染 | T-M6-02 | M | `web/js/inspector.js` | 全屏 · R-UI-05 | 41/41 有 deliverables；字节/mtime 与 stat 相等 |
| T-M6-05 | 五类预览抽屉 | T-M7-04 | M | `web/js/inspector.js` | 全屏 · R-UI-06 | 5 类各 1 次；预览前后 mtime 不变 |
| T-M6-06 | 屏2 逐字人审（不折叠） | T-M4-02 | S | `web/js/main.js` | 屏2 `b2_write` · R-UI-09 | DOM 文本长度 = 源文件字符数 |
| T-M6-07 | 屏5 BGM 曲库 + 试听 | T-M7-06 | M | `web/js/bgm.js` | 屏5 · R-UI-10 | 每幕 top-3 + 基线 1；试听不写 A02 |
| T-M6-08 | 屏4 双栏双段闸参照卡 | T-M4-03 | M | `web/js/main.js` | 屏4 `g_select` · R-UI-11 | 每候选四人面 + 左列原片镜窗 |
| T-M6-09 | R-UI-12 三级防护绑定 | T-M6-03 | M | `web/js/dom.js`、`web/js/main.js` | 全屏 · R-UI-12 | `data-risk` 覆盖 100%；L1 有撤销、L2 四问、L3 预演 |
| T-M6-10 | 九态图例 + 幕条 | T-M6-02 | S | `web/css/components.css` | 屏0 · R-UI-03 | 9 个图例项；`--state-*` 全定义 |

## 7. M7 HTTP API

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M7-01 | `GET /api/projects` 复用（打开项目） | — | S | `console_server.py` | 屏0/屏6 · R-UI-01 | 现状已实现，补测试 |
| T-M7-02 | `GET /api/nodes` + `/api/node/{nid}` | T-M1-04 | M | `console_server.py` | 屏0–5 · R-UI-03/04 | 41 条 + 单条字段齐 |
| T-M7-03 | `GET /api/artifact`（5 类 + Range + 32MB 闸） | T-M5-04 | M | `console_server.py` | 全屏 · R-UI-06 | 5 类各 1 次；>32MB 返回 413 |
| T-M7-04 | `GET /api/ledger` 四维筛选 | T-M5-02 | M | `console_server.py` | 屏6 · R-LEDGER-02 | 4 维各 1 次，条数 ≤ limit |
| T-M7-05 | `GET /impact/{nid}` | T-M2-02 | S | `console_server.py` | 屏0 L3 · R-UI-12 | 与 `compute()` 同源，差异 0 |
| T-M7-06 | `GET /api/bgm/hook` | T-M4-04 | S | `console_server.py` | 屏5 · R-UI-10 | in_s/out_s 落在曲目时长内 |
| T-M7-07 | `POST /api/run/{nid}` + `/api/gate/confirm` | T-M1-03 | M | `console_server.py` | 全屏写 · R-UI-04/12、R-AI-02 | agent 走 gate；L2/L3 `undoable=false` |
| T-M7-08 | 路由集合 Diff 测试 | T-M7-02~07 | S | `tests/test_api.py` | 全屏 · R-UI-08 | 契约表 vs 代码集合差集 = 0 |
| T-M7-09 | `GET /api/providers` 超集健康 | T-M3-01 | S | `console_server.py` | 屏0/屏7 · R-UI-02 | 离线 200 + 4 degrade |

## 8. M8 测试与门禁

| ID | 目标 | 依赖 | 成本 | 涉及文件 | 映射 | 验收命令 |
|---|---|---|---|---|---|---|
| T-M8-01 | `s6_audit` 覆盖 v3 四态/安全 | T-M6-09 | S | `tools/s6_audit.py` | 屏7 · R-DISP-01 | 退出码 0；`data-risk` 覆盖 100% |
| T-M8-02 | `s8_audit` 41 节点追溯重算 | T-M7-08 | M | `tools/s8_audit.py` | 屏7 · R-STORE-01 | 27 条追溯全绿；路由 Diff 0 |
| T-M8-03 | 打包门禁 41/41（替换历史 40/40） | T-M8-02 | S | `tools/make_package.py` | — · C-08 | 打包时 41 节点校验通过 |
| T-M8-04 | 原型回归：8 屏点击 + 截图 | T-UI-01~06 | S | `tests/web/` | 8 屏 · R-UI-12 | 无头浏览器 8 屏截图非空 + 关键断言 |

## 9. 顺序与门禁

```
T-M1-01 → T-M1-02 → ┬ T-M1-03 → T-M7-07
                    ├ T-M2-01 → T-M2-02 → T-M7-05
                    ├ T-M3-01 → T-M3-02/03 → T-M7-09
                    ├ T-M4-01 → T-M4-02 → T-M4-03 → T-M4-04
                    └ T-M5-01 → T-M5-02/03/04 → T-M7-03/04
T-M7-02~09 → T-M6-01~10 → T-M8-01~04
```

| 门禁 | 条件 | 检查命令 |
|---|---|---|
| G1 契约冻结 | T-M7-08 差集 0 | `python3 tools/s8_audit.py` |
| G2 状态一致 | 41/41 与 fixture 相同 | `pytest tests/test_state_parity.py` |
| G3 只读不破 | 全部 GET 前后 mtime 不变 | `pytest tests/test_api.py -k read_only` |
| G4 两级编码隔离 | 九态 ∩ 四态 = ∅ | `pytest tests/test_slot_state.py` |
| G5 原型可点 | 8 屏无 JS 异常 + 截图非空 | `pytest tests/web/test_prototype.py` |
