# v4 架构基线 · 总纲（Master Outline）

> 冻结日期：2026-12-17 ｜ 版本：v4.0-freeze
> 适用代码基线：`manju-recut-console`（`origin/feature/manju-recut-console`）；规格基线：[LOCAL_APP_SPEC.md](../../../manju-recut-console/docs/LOCAL_APP_SPEC.md)
> 证据基线：原版审计分支 `98jinshanshan/manju-recut@audit/original-project-gaps`（`29872fa`，34 文件、EP01 真实十轨）
> **本文是 v4 的唯一总入口**：所有图、决策、追溯都从这里索引；与旧 v3 图无继承关系（v3 未改名、未覆盖）。
> **2026-12-17 已对齐总纲 v7.1（`98jinshanshan/manju-recut@docs/desktop-product-form` / `76d34e4`）**：产品形态=桌面端、端口=17920、BR-6 已改定。**同轮完成事实修正**：六阶段→三动作 8/24/9、9 轨→十轨、9 文件→6+SUB、屏名/人闸/九态归位（见 §10.2），图 03/04/05 已同步。

---

## 0. 冻结声明与推断标记

| 类别 | 状态 | 说明 |
|---|---|---|
| 已有原文 | ✅ | `LOCAL_APP_SPEC.md`（10 章）、六仓库评估报告、EP01 十轨 JSON、`pipeline_manifest.py`（41 节点）、`_master.json`（十轨计数） |
| **推断** | ⚠️ | `S2_设计` 原文缺失 → **M8 为新增候选**、屏↔节点归属为推断；`UDSP v1.6-rc1` 缺失；三动作分组已按 `S1_节点裁决.md:529` 落实，不再是推断 |
| 不可考 | ❌ | 原版 S5/S6 正文（仅自查记录）、十轨统一 JSON Schema（原版无，只能从 13 个真实 JSON 反推） |

标记约定：本文及六张图中出现 **〔推断〕** 的内容，表示缺少原文、按现有证据归纳，**不得当成原版事实**。

---

## 1. 产品定义

**本地桌面端漫剧/视频二创工作台**：把「原片 → 拆解 → 重做 → 配音 → 视觉 → 铺轨 → 出片 → 质检」做成可在 Windows 10/11 离线运行的确定性流水线，并提供 Agent Skill 接口。

| 项 | 定义 |
|---|---|
| 主形态 | **桌面应用**：`launcher.py` → `console_server.py`（`127.0.0.1:17920`）→ **pywebview 原生窗口（WebView2）**；默认不开浏览器；`--browser` 仅调试回退，Web 控制台保留为调试模式 |
| 次形态 | **Agent Skill（仅 2b 解说切片）**：8 个入口 → 同一套 HTTP 契约，Agent 不直接改文件；SKILL 不是桌面应用，2a 仅接口；41 节点管线是产品内部工作流 |
| 端口（BR-6 v7.1） | 默认 **17920**，`--port` 可覆盖；冲突向后探测 **17921–17939**；**不得占用 Tela 17860/17890**；区间全占用则 fail-fast |
| 生成边界 | **图片/视频/超分只能走 Tela**（`recut/providers/tela.py` 适配，不改引擎源码）；无 Tela = `MISSING/INCOMPATIBLE`，显式允许才降级为纯剪辑 |
| 编辑边界 | 编辑、字幕、混音、出片**可完全离线**，只依赖 ffmpeg |
| 模型边界 | 不托管、不分发权重；TTS/ASR 由 Voicebox 等本地服务提供，本应用只做 probe/provision/route |
| 数据边界 | 项目真源 = `data/<project>/timeline/*.json`（**6 文件 + SUB = 7**；TXT/C01 为 pending 未裁）；原版十轨 JSON 只读导入 |

### 非目标（v4 不做）

1. 不做云端托管、账号体系、遥测；
2. 不内嵌推理引擎、不链接 torch/onnxruntime；
3. 不改 Tela 源码，不伪造生成结果；
4. 不做多用户/远程协作/版本托管；
5. 不做模型自动更新（需用户同意许可）；
6. 不在 v4 重写播放器内核（沿用现有时间轴渲染）。

---

## 2. 模块（M1–M7 原文 + M8 新增候选）

> `S2_设计.md:16-22` 原文只有 **M1–M7**；**M8 不是原文模块**，是 v4 新增候选「交付与打包」，待人裁后再给编号。

| 模块 | 名称 | 职责 | 主要产物 | v4 变更 |
|---|---|---|---|---|
| **M1** | runner / manifest | 41 节点 DAG、状态判定、增量执行 | `pipeline_manifest.py`、回执 | 节点加 `needs` 能力声明 |
| **M2** | Web 服务 | REST、SSE 进度、写回校验 | `console_server.py`、`/api/*` | 加 tasks/capabilities/provision/export |
| **M3** | **provider 层（Tela 防腐层）** | 唯一对外执行出口：Tela/Voicebox/ffmpeg；端口发现、能力映射、队列控制、参数编组 | `recut/providers/*.py` | **重点扩展**：tela/voicebox/edge/ffmpeg 四个适配器 |
| **M4** | ledger | 候选账本、ID 总账、审计 | `ledger.json`、`.edit_log.jsonl` | 不变 |
| **M5** | 映射登记表 | 十轨↔6 文件映射、contract 指纹 | `mapping_registry.json`、`derive.report.json` | 扩展真源与 `_unknown` |
| **M6** | 前端 | 8 屏、时间轴、检查器、四态 | `web/` | 桌面壳 + 能力中心 + 配置向导 |
| **M7** | gen 链脚本 | `g_frame`–`g_upscale` 执行体 | `_gen/*.mp4`、`probe.json` | 全部经 M3 提交/轮询/回写 |
| **M8** 〔新增候选，非原文〕 | 交付与打包 | 便携包、安装包、更新、日志导出、QC 汇总 | `manifest.json`、`qc.json`、安装包 | 待人裁；未并卷前不计入「原文 8 模块」 |

**依赖方向（零环）**：M4 → M5 → M3 → M1 → M7 → M2 → M6；M8（候选）依赖 M2/M6 的产物，不被任何模块反向依赖。

---

## 3. 41 节点 / 三动作

41 节点 = **拆解 8 + 重做 24 + 组装 9**（`S1_节点裁决.md:529`；`pipeline_manifest.py` 实测 41）。

原文只有**三动作**（`v6.0_full.md:68-91`）；「八阶段」是 UDSP 的开发阶段（S1–S8），不是管线视图。

| 动作 | 节点 | 数量 | 人闸 |
|---|---|---|---|
| ① 拆解 | `s0_video` `s0_audio` `s0_text` `s0_rms` `roots` `s0_assemble` `s0_review` `contract` | 8 | `s0_review`（创作节点） |
| ② 重做（剧本 5） | `b0b1` `b2_write` `b2_convert` `b2_profanity` `b2_deai` | 5 | `b0b1` / `b2_write` |
| ② 重做（配音 8） | `s7_calibrate` `s7_voices` `s7_plan` `s7_synth` `s7_measure` `s7_atempo` `s9_voice` `s7_measure2` | 8 | heavy（TTS 等） |
| ② 重做（视觉 11） | `b3` `b4` `g_frame` `b4_anchor` `g_prompt` `g_img` `g_select` `g_video` `g_probe` `g_framerate` `g_upscale` | 11 | `g_select`（双段闸） |
| ③ 组装（铺轨 6） | `params_adapt` `s9_plan` `s9_sfx` `s9_cards` `s9_bgm` `s9_verify` | 6 | — |
| ③ 组装（交付 3） | `s9_compile` `s9_qc` `audit` | 3 | — |
| 合计 | — | **41** | **人闸 = 全部 heavy + 5 创作节点**（`roots` `b0b1` `b2_write` `s0_review` `g_select`） |

> `audit` 是 **0-FAIL 审计门**（`v6.0_full.md:358`），不是人闸。
> 说明：模块是工程视图，三动作是流水线视图；两者不是一一对应（见 [03](03-pipeline-41-dag.html)）。

---

## 4. 十轨（原文）

原文十轨（`v6.0_full.md:269-274`）：**V01 视频 / V02 画中画 / BGM 音乐 / SFX 音效 / SUB 字幕 / TXT 花字 / TRN 转场 / FX 特效 / KFN 关键帧 / FLT 滤镜**。

真实 EP01 实况（`audit/original-project-gaps:timeline/EP01`）用另一套命名：**A01 旁白 / A02 BGM / A03 SFX / A04 卡点 / SUB / TRN / TXT / FX / FLT / KFN**，另有 **CARD** 未计入 `_master.json.event_counts`。

**当前控制台**（`feature/manju-recut-console`）只渲染 **8 行**（镜槽 + V01 + KFN + FX + TRN + FLT + A01 + A02），缺 A03/A04/SUB/TXT/CARD，**不是 9 轨**。

**差异结论**：`CARD_卡片轨.json` 的 `track` 字段写成 `FX_特效轨`（命名冲突）；TXT/FLT 为空轨。详见 [04](04-contract-ten-track-six-file.html) 与 [DECISIONS](DECISIONS.md) D1–D4。

---

## 5. 8 屏

`S1_需求 v1.3` 定「屏0 总览 + 6 个工作台 + 治理台 = 8 屏」（原文「6 阶段工作台」为屏分组，不是管线阶段）；屏名取 `README.md:72` 原文：**总览 / 拆解 / 改编 / 配音 / 生成 / 铺轨成片 / 作品库 / 治理台**。

| 屏 | 名称〔推断〕 | 主数据源 | 对应节点 |
|---|---|---|---|
| 屏0 | 总览（41 节点 DAG） | `GET /api/projects`、`/api/p/{p}/status`、`/reconcile` | 全部 |
| 屏1 | 拆解工作台 | `/api/p/{p}/timeline`、`S0_*` | 拆解 8 |
| 屏2 | **改编**工作台 | `B2_*.md`、`b2_convert` 产物 | `b0b1` `b2_*` |
| 屏3 | 配音工作台 | `A01_narration.json`、`S7_plan` | `s7_*` `s9_voice` |
| 屏4 | **生成**工作台 | `_gen/*`、`g_select`、Tela iframe | `b3` `b4` `g_*` |
| 屏5 | **铺轨成片**（时间轴主场） | `A02/A03/A04`、`s9_plan` | `params_adapt` `s9_*` |
| 屏6 | **作品库** | `ledger.json`、版本/血缘 | 人工环 |
| 屏7 | 治理台 | `/audit`、`/ledger`、`/impact` | `audit` |

每屏状态：`loading / ready / empty / error`（`data-panel` + `data-state`，沿用 `UI_SPEC.md` §4），另加能力态 `degraded`。

> **两种状态不要混**：节点徽标是 **9 态**（○未跑 ◷排队 ◐在跑 ⏸人闸 ●已过 ✕失败 ⊘豁免 ⟳陈旧 ⛔blocked，`S1_节点裁决.md:521`）；节点状态词是 **6 值**（done/stale/ready/await/blocked/skipped）；**probe 能力态是另一套**（见 §6），三者不得互相替换。

---

## 6. 能力注册表 / 探针 / 配置器

| 层 | 规格锚点 |
|---|---|
| 注册表 | `providers/builtin.json`：TTS 6 条（Kokoro 350 MB / Qwen3-0.6B 1.2 GB / 1.7B 3.5 GB / Chatterbox 3.2 GB / LuxTTS 300 MB / TADA 6–8 GB）+ Tela + ffmpeg + ASR 4 + LLM 3 + BGM |
| Probe | 能力态（v4 自造，**不叫「九态」**）：MISSING / PARTIAL / READY / INCOMPATIBLE / DEGRADED / DOWNLOADING / VERIFYING / CONFIGURING / FAILED；**只读、幂等、5 s 缓存**。节点九态徽标见 §5 注 |
| Provisioner | HF 官方 → hf-mirror → 本地导入；断点续传 8 MB；四层校验；磁盘 ×1.15 / VRAM / 路径 <240 字符预检 |
| 路由 | 节点 `needs` → 能力过滤 → 六段排序（**id 字典序兜底保证确定性**）→ 失败沿 `fallback` 链最多 3 跳 |
| 降级 | 编辑/出片不可降级；生成缺失 → `409 RECUT-6001`，显式 `allow_degraded` 才出纯剪辑版 |

---

## 7. 桌面端与打包

| 项 | 基线 |
|---|---|
| 端口 | 默认 `127.0.0.1:17920`；`--port` 覆盖；冲突探测 `17921–17939`；不占 Tela `17860/17890`（BR-6 v7.1） |
| 窗口 | pywebview + WebView2；1440×900（最小 1180×720）；记忆位置 |
| 单实例 | `Global\ManjuRecut` + `app.lock`；二次启动只前置窗口 |
| 关闭 | 无任务直接退；有任务弹确认；`POST /api/shutdown` 等 ≤10 s |
| WebView2 缺失 | 原生 MessageBox：安装链接 / 浏览器调试 / 退出；不自动装 |
| 包体 | 便携 zip <140 MB（含 `python_embeded` + pywebview + ffmpeg，不含模型）；安装包可选 |
| 模型 | `models/<provider_id>/<version>/`，可外置盘；不随包、需许可同意 |
| 更新 | 应用更新需确认 + 校验 + `app.prev` 回滚；模型不自动更新 |
| 安全 | 仅 127.0.0.1、CSRF token、禁 pickle、密钥只进 `secrets.json`、导出 manifest 不含绝对路径 |

---

## 8. 图索引（v4 冻结集）

| 图 | 内容 | 追溯章节 |
|---|---|---|
| [01 逻辑架构](01-logical-architecture.html) | 桌面壳/API/编排/能力/providers/数据/编辑/QA 七层，依赖零环 | 本文 §2、§7 |
| [02 能力·探针·配置](02-capability-probe-provision.html) | Probe 九状态、三级源、路由与 fallback、License/VRAM/磁盘闸门 | 本文 §6；SPEC §3–§5 |
| [03 41 节点 DAG](03-pipeline-41-dag.html) | 三动作 8/24/9、agent/auto、分级人闸、数据真源 | 本文 §3；manifest 41 节点 |
| [04 十轨↔6 文件](04-contract-ten-track-six-file.html) | 字段映射、写回协议、EP01 真实差异、错误码 | 本文 §4；EP01 十轨 JSON |
| [05 UI 信息架构](../../../design/v4/05-ui-information-architecture.html) | 桌面窗口 + 8 屏 + 能力中心/配置向导 + 检查器 + 四态 | 本文 §5；`UI_SPEC.md` §3–§4 |
| [06 部署打包](06-deployment-packaging.html) | Windows 便携包、WebView2、models 外置、更新、日志/安全 | 本文 §7；SPEC §8 |

配套文档：[TRACEABILITY.md](TRACEABILITY.md)（借用点→模块→契约→测试）、[DECISIONS.md](DECISIONS.md)（9 项待裁）。

---

## 9. 基线的三条硬规则

1. **不猜**：未知字段进 `_unknown`，未知轨/未知节点不静默丢弃；
2. **不静默降级**：任何 `DEGRADED` 必须带 `reason + impact`，导出清单记录 `degraded[]`；
3. **不伪造**：生成缺失就阻塞或显式纯剪辑；空轴（`units=0`）直接 `RECUT-3005` 失败。

违反任一条，视为 v4 基线破坏，需走 [DECISIONS.md](DECISIONS.md) 变更流程。

---

## 10. 原文依据（2026-12-17 补，`239bc6d6`）

> 本节只登记「v4 依据哪份原文、哪段被推翻」，**不改上图与旧章节**。完整对账见 [GOVERNANCE_READ_REPORT.md](GOVERNANCE_READ_REPORT.md)。

### 10.1 原文入口（按 README 阅读顺序）

| 序 | 文件 | 作用 | 本文引用位置 |
|---|---|---|---|
| 1 | `.trae/skills/manju-recut/references/v6.0_full.md`（自署 v7.0） | 产品总纲 / 三动作 / 十轨 / 门禁 | §1、§3、§4、§9 |
| 2 | `specs/UDSP-v1.5-开发八阶段节点提示词.md:13-18` | 阶段指针（S8-②） | §3 的阶段口径 |
| 3 | `.trae/skills/manju-recut/SKILL.md` | Agent 技能范围（仅 2b） | §1 边界 |
| 4 | `specs/manju-recut-ui/S1_需求.md` v1.4 | 23 条验收（12 UI + 1 DISP + 1 STORE + 4 TELA + 2 LEDGER + 3 AI） | §5 屏、§6 路由、§7 端口 |
| 5 | `specs/manju-recut-ui/S1_节点裁决.md`（54 轮） | 不回改裁决（人闸/41 节点/8 屏/9 态/生成面暂停） | §3、§7 |
| 6 | `specs/manju-recut-ui/S2_设计.md:16-34` | M1–M7 与依赖 | §2 |

### 10.2 被推翻的 8 处（1–6 已于 2026-12-17 修正落地，保留为记录）

| # | 本文原写法 | 原文事实 | 依据 |
|---|---|---|---|
| 1 | §3 六阶段 | **三动作 ①拆解 ②重做 ③组装**；分组 **8/24/9**；「八阶段」是 UDSP 开发阶段，非管线 | `v6.0_full.md:68-91`；`S1_节点裁决.md:529` |
| 2 | §4 9 轨 | **十轨**（V01/V02/BGM/SFX/SUB/TXT/TRN/FX/KFN/FLT；EP01 实况用 A01–A04/CARD） | `v6.0_full.md:269-274` |
| 3 | §1/§4 9 文件 | **6 文件 + SUB（7）**；TXT/C01 未获裁 | `feat/contract-adapter:CONTRACT_ADAPTER.md:13-27` |
| 4 | §5 屏2/5/6 名称 | 屏2 **改编**、屏5 **铺轨成片**（时间轴主场）、屏6 **作品库**、屏7 治理台 | `README.md:72`；`S1_节点裁决.md:574` |
| 5 | §3 三道人闸 | 人闸 = **全部 heavy + 5 创作节点**；audit 是 0-FAIL 审计门 | `S1_需求.md:26`、`:147` |
| 6 | §6 九态 probe | 「九态」是**节点徽标**（○◷◐⏸●✕⊘⟳⛔）；probe 状态须另起名 | `S1_节点裁决.md:521` |
| 7 | §1/§7 桌面应用 | **已裁（2026-12-17）：桌面端为产品形态**，总纲升 v7.1；Web 控制台降为调试模式 | `manju-recut@76d34e4`（v7.1 §0.1）；`S1_需求.md` v1.5 待批注记 |
| 8 | §7 端口 17920 | **已裁（2026-12-17）：默认 17920**，`--port` 覆盖，冲突探测 17921–17939，不占 Tela 17860/17890；BR-6 同步 | `manju-recut@76d34e4`（v7.1 §0.1 + S1 BR-6）；`S1_需求.md:159` |

### 10.3 待批（已裁实施项）

- **S1 R-UI-13 桌面端壳**：S1 v1.4 正文仍是 Web 控制台 23 条，仅在顶部记「v1.5 待批」；需求并卷待人工批准（`manju-recut@76d34e4`）。

### 10.4 仍是推断（原文缺失）

- **M8**：S2 只有 M1–M7，第 8 个是新增候选（已登记，待人裁）；
- 「8 模块」总数按原文应为 **7**，v4 的 8 是「7 + 1 候选」；
- 能力注册表 / HF provision / 磁盘·VRAM 预检：原文只有 M3 的 `local|cloud` 与 M5 映射表；
- 页面四态 `loading/empty/error/ready`：原文是 9 态徽标 + 六值状态；
- 写回 revision/409：分支实现，非原文；
- `S8_交付自查记录.md`、十轨统一 JSON Schema、`LICENSE`、EP02、「21 条需求」版本：**MISSING**。

### 10.5 当前阶段（不得自行改）

`UDSP-v1.5:16-18`：**S8 交付/上线 · ② 开干后纠偏校正 · 已锁定（2026-12-14 第五十四轮）**；下一批 = 卡级动作收敛口径 + 时间轴/曲库深化（待人令）；生成面按第 37 轮**暂停**。
