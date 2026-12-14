# 001-recut-console · 模块接口（contracts/module-interfaces）

> 8 个模块 M1–M8 的**函数级契约**。四要素：入参 / 出参 / 错误码 / 超时（S2-02）。
> 依赖方向严格按 `plan.md §2`，**零循环**（S2-04）。所有签名是规格，不是实现。

## 0. 通用约定

| 项 | 约定 |
|---|---|
| 错误模型 | 统一 `RecutError(code, message, ctx)`；code 为机器码字符串 |
| 错误码域 | `BAD_INPUT` / `NOT_FOUND` / `BLOCKED` / `CONFLICT` / `GATE_REQUIRED` / `UPSTREAM_DOWN` / `TIMEOUT` / `INTERNAL` |
| 超时 | 每函数给出 `timeout_s`；超时抛 `RecutError("TIMEOUT")`，不返回半成品 |
| 只读性 | M1/M2/M4/M5 的读函数不得写盘；写函数必须在名称前缀 `mutate_` / `write_` |
| 幂等 | 所有 `GET` 语义函数幂等；`mutate_*` 必须带 `idempotency_key` |

---

## M1 runner 核心契约【证据 E14】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M1-1 | `register_nodes()` | manifest 路径 | `Node[41]` | `BAD_INPUT`（id 重复/环） | 1s |
| M1-2 | `compute(project, state) -> NodeState[41]` | project id、state 快照 | 41 条 NodeState（九态） | `INTERNAL` | 2s |
| M1-3 | `do_run(node_id, confirm, idem_key)` | 节点 id、人工确认标志 | `Receipt{id, round, exit_code}` | `BLOCKED`（up_bad 非空）、`GATE_REQUIRED`（agent）、`CONFLICT`（in-flight≥1） | 异步受理 1s |
| M1-4 | `deliverables(node_id)` | 节点 id | `string[]`（≥1） | `NOT_FOUND` | 0.1s |
| M1-5 | `status_snapshot()` | 无 | `{nodes:41, state_counts, up_bad_map}` | — | 2s |

**硬约束**：`compute()` 是九态的唯一生产者（D-02）；`kind=agent` 的节点调用 `do_run()` 必须抛 `GATE_REQUIRED`（R-UI-04 A 变体，`do_run()` 计数 0）。

---

## M2 状态机与陈旧传导【推断 C-10】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M2-1 | `propagate_stale(graph, changed_node, old_mtime, new_mtime)` | DAG、变更节点、新旧 mtime | `node_id[]`（应置 stale 的下游集） | `BAD_INPUT` | 1s |
| M2-2 | `reconcile(project, receipts)` | 回执表 | `{matched, orphan, drift[]}` | `INTERNAL` | 2s |
| M2-3 | `impact(node_id)` | 节点 id | `{downstream:[], count, artifacts_affected, recompute_cost}` | `NOT_FOUND` | 2s |
| M2-4 | `check_circuit(node_id, history)` | 节点、轮次历史 | `{open:bool, reason}`（`max_rounds` / 同错 2 次） | `BAD_INPUT` | 0.5s |

**硬约束**：`impact()` 只做图遍历，**不得触发执行**（`GET /impact` 有超时 2s）；`up_bad>0` 时状态词不得为 `idle`。

---

## M3 生成源/provider 层【证据 E14】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M3-1 | `configure(provider, base_url, auth_ref)` | provider 名、地址、凭据引用（非明文 Key） | `{ok, provider, param_hash}` | `BAD_INPUT`、`UPSTREAM_DOWN` | 3s |
| M3-2 | `probe()` | 无 | `ProviderHealth{console, tela_app, tela_mcp, ffmpeg, contract_snapshot}` | 永不抛（离线=degrade） | 6s |
| M3-3 | `enqueue(req)` | `{lens_id, prompt, params, anchors}` | `{task_id, queue_pos}` 或 `{degrade:"DEGRADE_PASS"}` | `BAD_INPUT`（缺锚）、`CONFLICT`（in-flight≥1） | 4s |
| M3-4 | `cancel(task_id)` / `pause(bool)` | task_id / bool | `{reachable, cancelled/paused, queue}` | `UPSTREAM_DOWN` 仅在看门狗路径 | 4s |
| M3-5 | `contract_check(snapshot_a, snapshot_b)` | 两份参数表快照 | `{added[], removed[], type_changed[], uncertain:bool}` | `TIMEOUT`（判 uncertain 转人工） | 3s |

**硬约束**：不写 tela 安装目录（R-TELA-01）；离线一律 `DEGRADE_PASS` 不抛 5xx（D-06）。

---

## M4 媒体处理节点库【推断 C-10】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M4-1 | `run_node(node_id, project, ctx)` | 节点 id、项目、上下文 | `{artifacts:[path], metrics:{}}` | `BAD_INPUT`、`INTERNAL` | 按节点：拆解 120s / 重做 300s / 组装 600s |
| M4-2 | `validate_artifact(path, schema)` | 产物路径、schema 名 | `{ok, issues[]}` | `NOT_FOUND` | 5s |
| M4-3 | `slot_state(project, lens_id)` | 项目、镜号 | `selected|passed|producing|pending` | `BAD_INPUT` | 0.5s |
| M4-4 | `bgm_candidates(project)` | 项目 | `acts[]{top3, baseline}` | `NOT_FOUND`（无特征） | 2s |
| M4-5 | `sfx_place(project)` | 项目 | `events[]`（A04） | `NOT_FOUND` | 2s |

**硬约束**：29 节点逐节点 1 产物（`deliverables` 长度 ≥1）；A02 写回必须带 `in_s/out_s`（R-UI-10）。

---

## M5 账本与血缘【推断 C-10】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M5-1 | `next_event_id(ep, cat, lens)` | 集号、类别、镜号 | `string`（五段制，唯一） | `BAD_INPUT` | 0.2s |
| M5-2 | `query_ledger(filters, limit, offset)` | cat/lens/ep/since/until | `{total, events[]}` | `BAD_INPUT`（limit>500） | 2s |
| M5-3 | `lineage(path_or_event)` | 产物路径或事件 id | `{chain[], broken}` | `BAD_INPUT`、`NOT_FOUND` | 3s |
| M5-4 | `versions(path)` | 产物路径 | `{versions[], trash[]}` | `NOT_FOUND` | 3s |
| M5-5 | `mutate_trash(path, reason)` | 产物路径、理由 | `{trash_path, restorable_until}` | `BAD_INPUT` | 1s |

**硬约束**：`event_id` 全库唯一；**不存在物理删除函数**（D-10），软删除 30 天可恢复。

---

## M6 前端八屏【证据 E14】

| # | 接口（前端内部） | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M6-1 | `render(screen_id, project)` | 屏号 0–7、项目 | DOM 更新完成 | 内部 `render_error`（面板级） | 首屏 ≤ 1s |
| M6-2 | `route(hash)` | `#/screen{n}?project=x` | 当前屏 | 未知 hash → 回落屏0 | 0.1s |
| M6-3 | `bindRisk(button)` | 按钮元素（`data-risk`） | 绑定 L1/L2/L3 行为 | `BAD_INPUT`（缺 data-risk） | 0.1s |
| M6-4 | `openDrawer(artifact)` | 产物行 | 预览抽屉（5 类） | `TOO_LARGE`（>32 MB） | 5s |
| M6-5 | `applyToken(name)` | token 名 | CSS 变量生效 | `NOT_FOUND` | 0.1s |

**硬约束**：只经 M7 的 `/api/*` 取数；**零** `import recut`、零直读 `data/`；状态词只渲染不判定。

---

## M7 控制台 HTTP API【推断 C-10】

| # | 函数 | 入参 | 出参 | 错误码 | 超时 |
|---|---|---|---|---|---|
| M7-1 | `route(method, path, query, body)` | 请求四元 | `(status, json)` | 400/403/404/405/409/413/416/500/504 | 见 `http-api.md` 逐条 |
| M7-2 | `aggregate_nodes(project)` | 项目 | `GET /api/nodes` 载荷 | `NOT_FOUND` | 2s |
| M7-3 | `serve_artifact(project, path, mode)` | 项目、路径、模式 | 字节流或 meta | `BAD_REQUEST`（穿越）、`TOO_LARGE` | 5s |
| M7-4 | `dispatch_write(action, payload, gate)` | 动作、载荷、闸级 | 受理回执 | `GATE_REQUIRED`、`CONFLICT` | 8s |
| M7-5 | `self_check()` | 无 | `/api/providers` 载荷 | — | 6s |

**硬约束**：路由集合必须与 `docs/API_CONTRACT.md` + 本文增量 13 条**集合相等**（多/少一条 fail）；不 import `web/`。

---

## M8 测试与门禁【推断 C-10】

| # | 函数/命令 | 入参 | 出参 | 错误码（退出码） | 超时 |
|---|---|---|---|---|---|
| M8-1 | `s6_audit()` | 无 | 四态/安全扫描报告 | 0 通过 / 1 违规 / 2 内部错 | 60s |
| M8-2 | `s8_audit()` | 无 | 27 条追溯重算 | 同上 | 120s |
| M8-3 | `watchdog()` | 无 | 存活/重启记录 | 同上 | 常驻 |
| M8-4 | `make_package()` | 版本号 | 更新包 + 强门禁校验 | 同上 | 300s |

**硬约束**：M8 只读观察，**不被任何模块 import**（唯一叶，S2-04）。

---

## 依赖矩阵（零环证明输入）

| 模块 | 依赖 | 被依赖 | 环 |
|---|---|---|---|
| M1 | — | M2,M3,M4,M5,M7 | 否 |
| M2 | M1 | M7 | 否 |
| M3 | M1 | M7 | 否 |
| M4 | M1 | M7 | 否 |
| M5 | M1 | M7 | 否 |
| M7 | M1,M2,M3,M4,M5 | M6 | 否 |
| M6 | M7（HTTP only） | — | 否 |
| M8 | 只读 M1–M7 | — | 否 |

拓扑序：`M1 → {M2,M3,M4,M5} → M7 → M6`，`M8` 独立叶。**环数 0**（S2-04）。

## 接口四要素自检（S2-02）

| 模块 | 函数数 | 四要素齐全数 | 覆盖率 |
|---|---|---|---|
| M1 | 5 | 5 | 100% |
| M2 | 4 | 4 | 100% |
| M3 | 5 | 5 | 100% |
| M4 | 5 | 5 | 100% |
| M5 | 5 | 5 | 100% |
| M6 | 5 | 5 | 100% |
| M7 | 5 | 5 | 100% |
| M8 | 4 | 4 | 100% |
| **合计** | **38** | **38** | **100%** |
