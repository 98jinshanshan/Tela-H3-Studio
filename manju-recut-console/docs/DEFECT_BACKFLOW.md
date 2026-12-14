# 漏检回流台账（S8-04）

**判据**：交付之后才发现的问题，必须逐条写清「在哪个阶段发现 / 根因在哪个阶段 / 根因在哪一层 /
本该在哪个阶段拦住 / 上游工单」，阈值 **100%**，由 `tools/s8_audit.py` 按字段 Schema 校验。

字段含义（沿用 S8-04 口径）：

| 字段 | 含义 |
|---|---|
| `id` | 台账内唯一编号 |
| `found_at_stage` | 本次在哪个阶段发现（本表全部是 S8） |
| `root_cause_stage` | 根因引入的阶段 |
| `root_cause_layer` | 根因所在修复层：`A1`…`A5`（`L0` 仅在原文如此标注时使用） |
| `should_have_been_caught_at` | 本该拦住它的阶段与门禁 |
| `upstream_ticket` | 回填给上游阶段的具体工单条目（见下方「上游工单」小节） |
| `fix_layer` | 本轮实际修复层 |
| `note` | 偏差本身与证据（文件:行号） |

> 关于 `L0`：若某条漏检的**原文修复层为 L0**，本表 `fix_layer` 就记 `L0（原文修复层为 L0）`，
> 并完成上游工单字段。本文件不对 L0 另作定义，也不把它换算成 A1–A5。

| id | found_at_stage | root_cause_stage | root_cause_layer | should_have_been_caught_at | upstream_ticket | fix_layer | note |
|---|---|---|---|---|---|---|---|
| E-01 | S8 | S6 | A5 | S7 文档同步门禁 | TICKET-S6-DOC-SYNC-001 | A5 | 文档可数事实漂移：README.md:84 写「11 个 GET」（实为 10），docs/ARCHITECTURE.md:88 写「9 GET + 2 POST」（实为 10 + 4），ARCHITECTURE.md:81/91 写「71 条」「6 个测试文件」（实为 80 条 / 7 个），docs/REAL_ENGINE.md:99 写「9 条只读接口」（实为 10） |
| E-02 | S8 | S6 | A2 | S6 契约先行评审 | TICKET-S6-API-CONTRACT-001 | A2 | 无 API 契约文档：14 条路由只散落在 console_server.py 注释与 README 描述里，改路由无从对照 |
| E-03 | S8 | S4 | A5 | S5 需求冻结 | TICKET-S4-TRACE-001 | A5 | 无全局需求追溯：S1 裁决 15 个编号 + 落地清单 12 条，无一处绑定「代码 + 测试」 |
| E-04 | S8 | S6 | A3 | S7 可观测性评审 | TICKET-S6-OBS-001 | A3 | 无监控告警：有 GET /api/health 但无判定阈值、无执行器、无处置手册，故障只能靠人肉发现 |
| E-05 | S8 | S6 | A3 | S7 工程门禁评审 | TICKET-S6-UI-ENG-001 | A1 | UI 工程化缺口：web/ 无模块边界、无前端测试、无设计规范（R-UI-12）、无 CI；是否纳入本轮范围需人裁，故升 A1 |
| E-06 | S8 | S8 | A5 | S8 交付环境评审 | TICKET-S8-DELIVERY-001 | A5 | 交付可访问性依赖临时沙箱：dist/ 便携包被 .gitignore 排除（根 .gitignore `*.zip`），仓库内无生产版本可验；本环境 127.0.0.1:17920 亦不可达（curl exit 7） |

## 上游工单（回填动作，不擅自施工）

| 工单 | 归属阶段 | 动作 | 验收判据 |
|---|---|---|---|
| TICKET-S6-DOC-SYNC-001 | S6 实现 | 任何改路由/改测试数量的提交，必须在同一提交内同步 README 与 docs 里的可数事实 | `python3 tools/s8_audit.py` 的 S8-02 为 pass |
| TICKET-S6-API-CONTRACT-001 | S6 实现 | 路由变更先改 `docs/API_CONTRACT.md`，再改 `console_server.py` | 契约表与代码路由集合 Diff 为空 |
| TICKET-S4-TRACE-001 | S4 规划 | 新需求进 `docs/S1_DECISIONS.md` 时，同步在 `docs/TRACEABILITY.md` 建行 | 需求全集与矩阵行集相等 |
| TICKET-S6-OBS-001 | S6 实现 | 新增对外接口时同时给出健康信号与告警判定 | S8-03 五项齐备 |
| TICKET-S6-UI-ENG-001 | S6 实现 | 前端拆分模块 / 补前端测试 / 立设计规范 / 接 CI | 需人裁范围后再定判据 |
| TICKET-S8-DELIVERY-001 | S8 交付 | 每轮 S8 必须产出 `dist/` 便携包并在干净解压目录里真启动一次 | 解压后 `/api/health` 返回 200 且 `ok=true` |

## 待查（无证据，不计偏差）

以下线索在本仓库（含 `git log --all`）里找不到任何证据，按「没有证据的不算偏差」处理，只登记待查：

| 线索 | 已做的独立核对 | 结论 |
|---|---|---|
| 「31 个 stop 按钮只有 29 个带 `data-risk`」 | `grep -rn data-risk` 全仓 0 命中；`git log --all -S"data-risk"` 无提交；本目录 `web/` 为只读页，无 stop 按钮；根 `studio/static/index.html` 的 28 处 `stop` 全是 `event.stopPropagation()` | 待查（unverified）：疑似出自上一轮八屏静态稿，产物未入库，需人提供路径 |
| 真实 154 镜 / 240.8s 项目数据 | `data/` 下只有 `demo`（14 剪段 / 12 镜 / 7 幕 / 72.0s），无第二套 timeline | 待查（环境约束）：需按 REAL_ENGINE.md §二 接入 |
| `bin/tela` 引擎与 CUDA 出片 | 仓库不含 `bin/`、模型权重、GPU（根 .gitignore 排除 `bin/`） | 待查（分发后条件）：本环境不可验 |

## 复验方式

```bash
python3 tools/s8_audit.py --json | python3 -c "import json,sys;print(json.load(sys.stdin)['criteria'][3])"
python3 -m unittest tests.test_s8_audit -v
```
