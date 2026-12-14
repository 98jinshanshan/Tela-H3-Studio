# 001-recut-console · 数据模型（data-model）

> 真源原则：**控制台零写入**。以下实体分两类——「真源实体」（磁盘上已存在，控制台只读）
> 与「派生实体」（由 M7 聚合计算，不落盘）。任何派生字段必须可追溯到真源字段或 `compute()`。

## 1. 实体总览

| # | 实体 | 类别 | 真源位置 | 生产模块 | 消费屏 |
|---|---|---|---|---|---|
| E-01 | `Project` | 真源 | `data/<proj>/project.json` | M4 | 屏0 顶栏、屏6 列表 |
| E-02 | `Node` | 派生（M1 manifest） | `pipeline_manifest.py`（外部仓） | M1 | 屏0–屏5 |
| E-03 | `NodeState` | 派生（`compute()`） | `_pipeline_state.json` + receipts | M1/M2 | 屏0–屏5 |
| E-04 | `ArtifactRow` | 派生（stat + deliverables） | 节点产物路径 | M1/M5/M7 | 全屏节点卡 |
| E-05 | `LedgerEvent` | 真源 | `data/<proj>/ledger.json` | M5 | 屏6、屏0 右栏 |
| E-06 | `LineageEdge` | 派生 | ledger + manifest 依赖边 | M5 | 屏6、节点详情 |
| E-07 | `VersionRef` | 真源（文件系统）+ 派生（sha1） | 产物 mtime/sha1 | M5 | 屏6 版本血缘 |
| E-08 | `Cut`（V01 剪段） | 真源 | `timeline/V01_cuts.json` | M4 | 屏4、屏5 |
| E-09 | `BeatEvent`（B4 六表四事件） | 真源 | `timeline/B4_events.json` | M4 | 屏0 DAG 幕条、屏5 |
| E-10 | `AudioSeg`（A01–A04） | 真源 | `timeline/A0*.json` | M4 | 屏3、屏5 |
| E-11 | `SlotState`（镜槽四态） | 派生 | `state.GEN.by_lens` | M4（`timeline.py`） | 屏4 双段闸 |
| E-12 | `BgmTrack` / `BgmCandidate` | 真源（特征）/ 派生（匹配） | `features/bgm_features.json` | M4 | 屏5 曲库 |
| E-13 | `ProviderHealth` | 派生（探测） | `:17860`/`:17890` 探针 | M3 | 屏0 健康条、屏7 |
| E-14 | `AuditFinding` | 真源 | `_logs/audit.json`、`s6/s8_audit` 输出 | M8 | 屏7 审计 |
| E-15 | `SuspendedAccount`（悬账） | 真源 | `docs/TRACEABILITY.md` 的 Q-* 项 | 人 | 屏7 悬账区 |
| E-16 | `RiskAction`（三级防护） | 派生（静态声明） | 前端 `data-risk` | M6 | 全屏写按钮 |
| E-17 | `ImpactPreview` | 派生 | `GET /impact/{nid}`（与 `compute()` 同源） | M2/M7 | L3 面板 |

## 2. 核心字段表

### E-02 `Node`（41 条固定）

| 字段 | 类型 | 约束 | 来源 |
|---|---|---|---|
| `id` | string | 41/41 唯一，与基线 §2.1 逐一相同 | manifest |
| `title` | string（中文） | 非空 | manifest |
| `kind` | enum `auto`\|`agent` | 41 值全在枚举内 | manifest |
| `group` | enum `decompose`\|`redo`\|`assemble` | 8 / 24 / 9 | 基线 E2 |
| `screen` | int 0–6 | 屏1–5 为 8/5/8/11/6，交付段 3 属屏6 | 基线 §2.2 |
| `heavy` | bool | agent 或 GPU 节点为 true | manifest（v1 为 `-`，v3 补） |
| `optional` | bool | 默认 false | manifest |
| `deliverables` | string[] | **长度 ≥ 1**（R-UI-05 断言 41/41） | manifest |
| `depends_on` | string[] | 必须 ⊆ 41 id 集，且构成 DAG（0 环） | manifest |
| `max_rounds` | int | 默认 3 | M2 熔断参数 |

### E-03 `NodeState`（九态，枚举封闭）

| 字段 | 类型 | 约束 |
|---|---|---|
| `node_id` | string | FK → `Node.id` |
| `state` | enum | `idle`(○) / `queued`(◷) / `running`(◐) / `gated`(⏸) / `done`(●) / `fail`(✕) / `waived`(⊘) / `stale`(⟳) / `blocked`(⛔) |
| `progress` | float 0–100 | 仅 `running` 有效，其余为 null |
| `note` | string | 自由文本，可空 |
| `up_bad` | string[] | 上游未通过节点 id 列表；非空 ⇒ `state` 必须为 `blocked` |
| `updated_at` | ISO8601 | 最近一次 `compute()` 时刻 |

**状态判定表（互斥且完备）**

| 优先级 | 条件 | 结果 |
|---|---|---|
| 1 | `up_bad` 非空 | `blocked` |
| 2 | 有 receipt 且 exit≠0 | `fail` |
| 3 | 有 receipt 且产物 mtime < 上游 mtime | `stale` |
| 4 | 有人工豁免记录 | `waived` |
| 5 | 队列中有该节点 | `queued` |
| 6 | 正在执行（有进度） | `running` |
| 7 | agent/heavy 且待确认 | `gated` |
| 8 | 产物齐且新鲜 | `done` |
| 9 | 其余 | `idle` |

### E-04 `ArtifactRow`

| 字段 | 类型 | 约束 | 来源 |
|---|---|---|---|
| `node_id` | string | FK → `Node.id` | manifest |
| `path` | string | 相对 `data/<proj>/`，拒绝 `..` | deliverables |
| `bytes` | int \| null | 与 `os.stat().st_size` 逐字符相等 | stat |
| `mtime` | ISO8601 \| null | 与 `os.stat().st_mtime` 一致 | stat |
| `exists` | bool | false 时整行降透明但**不隐藏** | stat |
| `preview_kind` | enum `image`\|`text`\|`audio`\|`video`\|`json`\|`none` | 扩展名映射 | M7 |
| `lineage` | `LineageEdge[]` | 断点数 0 才通过 | M5 |

### E-05 `LedgerEvent`

| 字段 | 类型 | 约束 |
|---|---|---|
| `event_id` | string | **五段制** `{EP}-{CAT}-{LENS}-{SEQ}`（示例 `EP01.VID.L001-02`）；全库唯一，重复率 0 |
| `cat` | enum `GEN`\|`VID`\|`SEL`\|`AUD`\|`SFX`\|`BGM` | 与 `event_id` 第 2 段一致 |
| `lens_id` | string | `L###` 形态 |
| `at` | ISO8601 | 事件时刻；缺失时走 `at/target` → V01 落点解析，仍解析不出则 `t=None` + warning（不编造） |
| `t` | float \| null | 派生：落在成片时间轴上的秒数 |
| `path` | string \| null | 候选文件相对路径 |
| `reason` | string | 淘汰/驳回理由，可空 |
| `supersedes` | string \| null | 被本事件替代的 `event_id`（血缘） |

### E-07 `VersionRef`

| 字段 | 类型 | 约束 |
|---|---|---|
| `artifact_path` | string | FK → `ArtifactRow.path` |
| `mtime` | ISO8601 | 排序键（倒序） |
| `sha1` | string(40) | 内容摘要，用于版本比对 |
| `trash_path` | string \| null | 软删除落 `_trash/{date}/`，30 天可恢复 |

### E-08 `Cut`（V01，落点基准）

| 字段 | 类型 | 约束 |
|---|---|---|
| `cut_id` | string | 唯一 |
| `src_in` / `src_out` | float | 源片区间，`src_out > src_in` |
| `dst_in` / `dst_out` | float | 成片区间，`dst_out > dst_in` |
| `act_id` | string | FK → `Project.acts[].act_id` |
| `lens_id` | string | 关联镜号 |

### E-11 `SlotState`（镜槽四态，**与九态无关**）

| 值 | 判据 | 色 token |
|---|---|---|
| `selected` 选定 | `state.GEN.by_lens[l].selected` 存在 | `--slot-selected` |
| `passed` 过闸 | 有 `SEL` 事件但未选定 | `--slot-passed` |
| `producing` 在产 | 队列中有该 lens 任务 | `--slot-producing` |
| `pending` 待产 | 其余 | `--slot-pending` |

优先级：选定 > 过闸 > 在产 > 待产（与 `recut/timeline.py::slot_state()` 一致，E16）。

### E-16 `RiskAction`

| 字段 | 类型 | 约束 |
|---|---|---|
| `action_id` | string | 唯一 |
| `risk` | enum `L1`\|`L2`\|`L3` | 高危按钮 `data-risk` 命中率 100% |
| `undo` | bool | `risk=L1 ⇒ undo=true`；`L2/L3 ⇒ undo=false`（不得出现一键撤销） |
| `questions` | string[4] | 仅 L2 必填：影响对象数 / 是否可恢复 / 预估成本 / 替代路径 |
| `impact_source` | string | 仅 L3 必填：`GET /impact/{nid}` |

## 3. 关系图

```
Project 1 ──< Cut >── 1 Act
Project 1 ──< LedgerEvent >── 1 Lens(镜号) ──< SlotState
Node 1 ──< NodeState (1:1 当前态)
Node 1 ──< ArtifactRow 1..n ──< VersionRef
ArtifactRow 1 ──< LineageEdge >── 1 Node（上游跳）
Node 1 ──< AuditFinding
Node 1 ──< ImpactPreview（派生，现算现弃）
```

## 4. 真源四表与派生边界

| 表 | 文件 | 只读断言 |
|---|---|---|
| 剪段表 | `timeline/V01_cuts.json` | 读前后 mtime 不变 |
| 事件表 | `timeline/B4_events.json` | 同上 |
| 音轨表 | `timeline/A01..A04*.json` | 同上 |
| 状态/账本 | `state.json` / `ledger.json` | 同上 |

派生实体（NodeState / ArtifactRow / LineageEdge / ImpactPreview / ProviderHealth）**不落盘**，
每次请求由 M7 现算；缓存只允许在单请求生命周期内。

## 5. 校验规则（可机器执行）

| 编号 | 规则 | 违反后果 |
|---|---|---|
| V-01 | `len(nodes) == 41` 且 id 集与基线逐一相同 | S2-03 槽位继承 fail |
| V-02 | 每个 node 的 `deliverables` 非空 | R-UI-05 41/41 fail |
| V-03 | `depends_on` 构成 DAG（拓扑排序后长度 = 41） | S2-04 零环 fail |
| V-04 | `up_bad` 非空 ⇒ `state == blocked` | R-UI-03 反例 fail |
| V-05 | 九态取值 ⊆ 9 值枚举；镜槽四态 ⊆ 4 值枚举；两集合不交叉 | C-06 回归 fail |
| V-06 | `event_id` 五段正则 `^EP\d{2}\.(GEN\|VID\|SEL\|AUD\|SFX\|BGM)\.L\d{3}-\d{2}$` 且全库唯一 | R-LEDGER-01 fail |
| V-07 | 所有 `path` 规范化后 `startswith(data_root)` | R-STORE-01 fail |
| V-08 | 高危按钮 `data-risk` 覆盖率 100% 且 `L1⇒undo` | R-UI-12 fail |
| V-09 | 事件 `t` 为 null 时必须同时存在 `warnings[]` 条目 | 「不编造时间」fail |
| V-10 | 41 节点 × 8 屏覆盖矩阵中每节点至少 1 个主屏 | §5.2 覆盖 fail |

## 6. demo 数据实例（截取，完整见 `data/demo/`）

```json
// project.json（E-01）
{ "project_id": "demo", "title": "漫剧重剪 · 演示项目", "episode": "EP01",
  "fps": 24, "duration_s": 72.0,
  "acts": [{ "act_id": "A1", "name": "冷开场钩", "role": "cold_open", "t0": 0.0, "dur": 8.0 }] }

// ledger.json（E-05）
{ "events": [
  { "event_id": "EP01.GEN.L001-01", "cat": "GEN", "lens_id": "L001", "at": "2026-12-13T21:10:04Z" },
  { "event_id": "EP01.VID.L001-02", "cat": "VID", "lens_id": "L001", "at": "2026-12-13T21:26:11Z" } ] }

// state.json（E-11 来源）
{ "GEN": { "by_lens": { "L001": { "selected_cat": "VID", "first_frame_gen": "gen/L001.png",
  "selected": "EP01.VID.L001-02" }, "L005": { "first_frame_gen": "gen/L005.png" } } } }
```

## 7. 空值与极值处理（与 spec §5 对齐）

| 场景 | 数据层表现 | UI 表现 |
|---|---|---|
| `state.json` 缺失 | `NodeState` 全 `idle`，`up_bad` 按下游依赖计算 | 「未初始化」+ 引导新建 |
| `timeline/` 空 | `Cut[]` / `BeatEvent[]` 为空数组（非 null） | `empty` + 原因 + 重试 |
| 154 镜 / 240.8s | `Cut[]` 长度 154，`duration_s=240.8` | 虚拟化后 DOM ≤ 3000 |
| 产物 > 32 MB | `ArtifactRow.bytes` 正常返回 | `preview_kind=none` + 下载入口 |
| 事件无 `t` 且解析不出 | `t=null` + `warnings[]` | 不画格，顶部 notice 列出 |
