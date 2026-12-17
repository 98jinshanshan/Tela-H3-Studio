# 整体架构理解（基于 2026-12-14 分享会话 + 本仓库勘察）

## 0. 一句话结论

上次会话做的不是 Tela Studio 本身，而是**在 Tela 之上的一条"二创短剧重剪"流水线 + 它的本地控制台**：
画面侧已完成"拆解 → 改编 → 配音 → 生成 → 铺轨"，声音侧只兑现了旁白，
BGM/SFX/卡点三条停在"能响"而不是"贴合"。会话落到 **S8 交付/上线**，用户要求**先做不需要生图/生视频的前期工作**。
本目录就是这部分前期工作的隔离实现。

## 1. 上次工作在做什么（还原）

| 事实 | 证据（会话原文） |
|---|---|
| 项目代号 `manju-recut`，原形态是 `.trae/skills/manju-recut/` 本地控制台 | 交付路径 `...\.trae\skills\manju-recut\console_server.py`、`web/app.js`、`tests/test_api.py` |
| 第 35 轮：屏 6 剪辑页 v0 交付，67 测试全绿，活体 `240.798s / 154 镜 / KFN60 FX2 TRN21` | 完成声明四件套 |
| 第 36 轮：音轨专题开题（Q-BGM-01），盘出 A03 违反"全部新造"、卡点无独立轨 | 音轨讨论稿 |
| 第 37 轮：三裁生效（Q-AUD-01/02/04），开工 R-AUD-09 | `S1_节点裁决.md` 56,644B |
| 第 54 轮：八屏静态稿 298KB、后端 93 测试仍有效；自评"组件装配≠防护" | 末轮报告 |
| 用户纠偏 | "优先选择实现不需要直接生图/视频的前期所有任务" |

## 2. 流水线 DAG

```
s0 拆解 → s0_assemble / s0_review / roots
b0/b1/b2 改编 → b3/b4 配音（A01）
S7 gen 链：锚点供给 → g_img → g_select（双段闸）→ g_pushin → 视频
S9 铺轨：s9_bgm（段化选区，atrim=start=in_s）→ s9_compile（兜底）
新增：bgm_match / sfx_match / sfx_gen
```

**数据真源**：`timeline/*.json`。B4 四表 = BEAT_INDEX 七幕 + 带时码事件；V01 = 剪段表（一切"落点"的解析依据）；
A01 旁白 / A02 BGM / A03 SFX / A04 卡点；生成状态 `state.GEN.by_lens`；候选资产 `ledger`。

## 3. 八屏与控制台分工

| 屏 | 段 | 主要节点 | 本目录是否覆盖 |
|---|---|---|---|
| 屏 1 | 拆解段 | s0_assemble / s0_review / roots | 否 |
| 屏 2 | 改编段 | b0 / b1 / b2 | 否 |
| 屏 3 | 配音段 | S7 前置 + b3 / b4 | 否 |
| 屏 4 | 生成段 | gen 九节点 + 双栏双段闸 + Tela 嵌合面 | 部分（镜槽四态/台账计数） |
| 屏 5 | 铺轨成片段 | S9 九节点 + A04 | **是（核心）** |
| 屏 6 | 治理段 | ledger / 血缘 / 审计 / 多集矩阵 / provider | 部分（只读聚合 + 诚实边界） |
| 屏 0 | 总览（末轮报告称 DAG 39 链闭环） | — | 否 |
| 屏 7 | 运行/治理（撤销豁免/模式切换/暂停恢复/快照重采五写按钮） | — | 部分（Tela 队列暂停/取消透传） |

> 诚实边界：可见文本只明确屏 1–6 的段名；屏 0/屏 7 定位来自末轮报告的"屏 0 DAG 39 链"与"屏 7 五写按钮"。

## 4. 三条音轨的现状

| 轨 | 会话时状态 | 判定 |
|---|---|---|
| A01 旁白 | 136 事件，TTS 新造 | 唯一走通"新造"的轨 |
| A02 BGM | 1 首全片 240.8s 通铺，volume 0.3 + duck | 无段落切换、无拍位设计；兜底路径丢入点 |
| A03 SFX | 30 事件全部 `sfx_from_source` | 违反"介质全部新造"，抬高成片哈希 |
| A04 卡点 | 无独立轨（画面侧 KFN/TRN/FX 齐全） | 缺口 |

方向（Q-AUD-01 = 方案 B 混合）：BGM 走曲库 CLAP 检索 + 幕级段化；卡点走 CC0 采样事件驱动；
重点氛围 SFX 用 HunyuanVideo-Foley 试点；A03 原片床"混合替换"逐步迁出。
公式与阈值见 [AUDIO_TRACKS.md](AUDIO_TRACKS.md)，裁决见 [S1_DECISIONS.md](S1_DECISIONS.md)。

## 5. 本目录在整体架构中的位置

```
Tela-H3-Studio（引擎 GUI，根目录）
  studio/app.py: /api/queue, /api/queue/pause, /api/task/cancel
        │ HTTP（只停/查，不派发）
        ▼
manju-recut-console（本目录，只读）
  console_server.py → timeline / bgm_features / bgm_match / sfx_place / schema / tela_bridge
        │ 读
        ▼
  data/<project>/timeline/*.json, data/<project>/features/bgm_features.json
```

为什么这样切：

1. **不需要 GPU**：四条链路都是"读 JSON / 算特征 / 算建议"，与 gen 链争卡解耦（BR-7）；
2. **写回受控**：只有 V01 剪段与 A02/KFN/TRN 事件可写（`POST /api/timeline/apply`，revision 闸门 + 白名单 + `.bak`），
   `state.json` / `ledger.json` 仍是生成链独占真源，控制台只读；协议见 `EDIT_PROTOCOL.md`；
3. **可降级**：Tela 不在线仍能跑（`DEGRADE_PASS`）；
4. **口径可验**：`in_s/out_s` 必填、落点解析不出就 warning、编辑后锚点迁移与写回边界、桌面壳单实例/窗口记忆、音效库筛选与落点，都有测试锁住（235 条）。

## 6. 与根目录工程的对照

| | 根目录 Tela-H3-Studio | 本目录 |
|---|---|---|
| 定位 | 引擎的本地 Web 工作台（界面层） | 二创重剪流程的本地控制台（流程层） |
| 后端 | FastAPI + uvicorn，542KB 单文件 | 标准库 ThreadingHTTPServer，13 GET + 5 POST |
| 前端 | 578KB 单页 + 三语词典 + i18n 审计 | 14 个 ES 模块 + 4 层 CSS（v0.3），中文单语 |
| 状态 | 队列落盘 + SSE | 无队列，只读聚合 + V01 编辑写回 |
| 测试 | 12 个 Python 测试 + i18n.test.cjs | 16 个测试文件 235 条 + 41 条前端 node 测试 |
| 共享 | 仅 `run_tela.py` 两个纯函数 + HTTP 队列契约 | 见 BORROWED.md |
