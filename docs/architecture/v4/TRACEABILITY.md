# v4 追溯矩阵（TRACEABILITY）

> 冻结日期：2026-12-17
> 读法：每一行都可沿「借用点 → 模块 → 契约/章节 → 测试」追到落点；**采纳**＝写进 v4 基线，**借设计**＝只借思路不复制代码，**封存**＝不进入 v4。
> 图与文档索引见 [00-MASTER-OUTLINE.md](00-MASTER-OUTLINE.md) §8。

---

## 1. 六仓库借用点

| # | 仓库 | License | 借用点（具体） | 落到模块 | 落到契约/章节 | 测试落点 | 判定 |
|---|---|---|---|---|---|---|---|
| 1 | **MoneyPrinterTurbo** | MIT | `stage_graph` 内容指纹与增量重跑 | M1 | 00 §9「不猜/不静默/不伪造」；03 卡片 | `tests/test_incremental.py` | **采纳（重写）** |
| 2 | MoneyPrinterTurbo | MIT | 任务状态机 `-1/1/4` + `failed_stage` + 预占并发 | M2 | 00 §6；02 状态图 | `tests/test_tasks.py` | **采纳（重写）** |
| 3 | MoneyPrinterTurbo | MIT | provider registry（62 LLM / 15 素材 / 19 TTS 的分类法） | M3 | 00 §6 注册表；02 卡片 | `tests/test_provider_schema.py` | **借设计** |
| 4 | MoneyPrinterTurbo | MIT | `scene_clips[]` 片段清单 + 资产快照 | M5/M8 | 04 ③「6+SUB」；06 manifest | `tests/test_manifest.py` | **借设计** |
| 5 | **Explainer Video** | MIT | 侧链 ducking（阈值/比率/起停）+ −14 LUFS 目标 | M3（ffmpeg 适配） | 04 A02 `duck` 字段；06 卡片 | `tests/test_mix.py`（ebur128 区间断言） | **借设计** |
| 6 | Explainer Video | MIT | QA 判据：黑帧 / 冻结帧 / 静音 + 文本安全区 | M8 | 00 §6；06 卡片 | `tests/test_qc.py` | **借设计** |
| 7 | Explainer Video | MIT | 词级 cue 聚合（≤7 词）与 SRT 时间格式 | M3/M5 | 04 SUB 映射；UI 屏6 | `tests/test_subtitle.py` | **借设计** |
| 8 | **Voicebox** | 代码 MIT / 二进制 GPL-3.0 / 权重分流 | `/v1/audio/speech`、`/v1/audio/transcriptions`（verbose_json 词级） | M3 | 00 §6；04 A01 `words[]` | `tests/test_voice_adapter.py`（mock HTTP） | **外部调用** |
| 9 | Voicebox | 同上 | voice profile 三段式（cloned/preset/designed）+ 能力拒绝 | M3/M5 | 04 `voices/<id>.json`；02 卡片 | `tests/test_voice_profile.py` | **借设计** |
| 10 | Voicebox | 同上 | 串行队列 + take 指纹失效 | M2/M1 | 02 卡片；00 §6 | `tests/test_take_cache.py` | **借设计** |
| 11 | Voicebox | 同上 | **不打包二进制**（GPL 边界） | M8 | 06 卡片；DECISIONS D6 | 发布检查清单（人工） | **封存** |
| 12 | **VideoAgent** | MIT | ffmpeg `scdet` 场景检测 + 结果落盘缓存 | M7 | 03 ④ 视觉；UI 屏4 | `tests/test_scout.py` | **借设计（重写 30 行）** |
| 13 | VideoAgent | MIT | 9 宫格 contact sheet + 先 trim 再重采样 | M7 | UI 屏4；03 卡片 | `tests/test_contact_sheet.py` | **借设计** |
| 14 | VideoAgent | MIT | 非破坏 `Clip{start,end,speed,crop,transition}` 字段 | M5 | 04 V01 映射（`speed/crop`） | `tests/test_contract_mapping.py` | **借设计** |
| 15 | VideoAgent | MIT | Research Mode 多智能体/ImageBind/8 GB 依赖 | — | — | — | **封存** |
| 16 | **Editroom** | MIT | 时间线分层渲染、播放头/吸附交互细节 | M6 | UI §5 交互 | 手工走查 | **封存** |
| 17 | **OpenMontage** | AGPL-3.0 | EDL 导出字段（cuts/overlays/audio） | M8 | 04 导出投影 | `tests/test_edl_export.py` | **借设计（不复制代码）** |
| 18 | OpenMontage | AGPL-3.0 | checkpoint + 决策日志 + 归档 | M4 | 00 §2；04 写回 | `tests/test_ledger.py` | **借设计** |
| 19 | OpenMontage | AGPL-3.0 | 只读看板降级（坏 JSON 不炸板） | M2/M6 | UI §3 四态 | `tests/test_panel_degrade.py` | **借设计** |
| 20 | OpenMontage | AGPL-3.0 | `tests/conftest.py` 网络闸门 | M8（测试基建） | 00 §9 | `tests/conftest.py` | **借设计（自写 20 行）** |
| 21 | OpenMontage | AGPL-3.0 | 任何 `.py/.tsx` 代码 | — | — | — | **封存（AGPL 传染）** |

---

## 1.1 v4.1 已裁项（2026-12-17）

| 项 | 决定 | 模块 | 契约/接口 | 测试/门禁 | 状态 |
|---|---|---|---|---|---|
| 产品形态 | 桌面端（pywebview），Web 控制台降调试 | M6 + 桌面壳 | `launcher.py`、`--browser` | 手工走查：单实例/关窗/WebView2 回退 | **已裁**（D9） |
| 端口 / BR-6 | 默认 17920，`--port`，冲突探测 17921–17939，不占 17860/17890 | M2 | `server.port`、`/api/config` | 起服冒烟 + 端口冲突用例 | **已裁**（D10） |
| S1 R-UI-13 | 桌面端壳需求 | M6 | S1 v1.5（待批） | 待写 | **pending**（D11） |
| 依据 | `98jinshanshan/manju-recut@76d34e4`（总纲 v7.1） | — | — | — | — |

---

## 2. 原版审计缺口 → v4 决策

审计分支：`98jinshanshan/manju-recut@audit/original-project-gaps`（`29872fa`，34 文件；EP01 真实十轨）。

| # | 审计发现 | 证据 | v4 决策 | 决策号 |
|---|---|---|---|---|
| A1 | A02 是**单条整轨**（`t0=0, dur=240.798, volume=0.3, duck{threshold,ratio,attack,release}`），无 `in_s/out_s/gain` | `timeline/EP01/A02_BGM.json` | v4 兼容整轨与分段：`events[]` 保留 `t0/dur/volume/duck`，`in_s/out_s` 为可选别名 | D1 |
| A2 | KFN 的 target 是 **C001 卡片**，prop 为 `overlay.x` / `alpha` | `timeline/EP01/KFN_关键帧轨.json` | KFN 支持任意图层 target；`alpha/overlay.x` 原样存 `raw_keys`，v4 不做曲线编辑 | D2 |
| A3 | `TXT_花字标题.json` 为空且 `needs_review=true` | 同上 | 建 `TXT_titles.json`，允许空；UI 标"待补"，不阻塞出片 | D3 |
| A4 | V01 无 `crop` 字段（只有 speed/jitter/trimmed） | `V01_视频轨.json` | 新增可选 `crop{ x,y,w,h }`（0-1 归一），缺失即原片 | D4 |
| A5 | 仅有 EP01，无 EP02 | `audit/original/timeline/` 仅 `EP01` | v4 不依赖第二集；用合成 fixture 做回归并标注"合成" | D5 |
| A6 | 仓库**无 LICENSE**；vendor/crawl4ai 为 Apache-2.0 | 根目录无 LICENSE；`THIRD_PARTY.md` | 原版代码仅内部参考，不复制；v4 文档许可单独确认 | D6 |
| A7 | 代码用 numpy/Pillow，但**无 requirements 声明** | `audio_readback.py` / `sfx_bank.py` / `bgm_features.py` / `cast_register.py` | v4 不引入；用 ffmpeg/标准库重写所需能力；确需时列入可选 extras | D7 |
| A8 | `ledger.py` 用 `msvcrt.locking`（Windows 专用，已有 try/except） | `scripts/ledger.py:33-35,108-114` | v4 双实现（msvcrt / fcntl），Linux 测试不得跳过写回用例 | D8 |
| A9 | `contract_snapshot.json` 只覆盖 Tela 版本与锚点，**无逐轨 PASS/WARN 汇总** | `ids/EP01/contract_snapshot.json` | v4 由 `contract` 节点产出逐轨报告（含 WARN），屏1 必须可见并可逐条处理 | D3/D4 |
| A10 | `CARD_卡片轨.json` 的 `track` 写成 `FX_特效轨` | 同文件 | v4 `C01_cards.json` 独立；`track` 字段由契约校验拒绝重复 | D2 |
| A11 | `A04` 未计入 `_master.event_counts`（master 为十轨） | `_master.json` | v4 以 10 轨 + A04/CARD 两文件共 12 个来源对齐；以 `derive.report.json` 显式列出未计数文件 | D1 |
| A12 | 十轨无统一 JSON Schema | 全仓无 schema | v4 以 04 字段映射为基线，先写 JSON Schema 再写代码 | D1–D4 |

---

## 3. 测试覆盖对照（v4 门禁）

| 层 | 用例 | 阻断级别 |
|---|---|---|
| 契约 | `test_contract_mapping.py`、`test_derive_unknown.py`、`test_empty_axis.py` | **FAIL 阻断** |
| 写回 | `test_revision_conflict.py`、`test_whitelist.py`、`test_anchor_reconcile.py` | **FAIL 阻断** |
| 能力 | `test_probe_states.py`、`test_provision_resume.py`、`test_router_determinism.py` | **FAIL 阻断** |
| 媒体 | `test_scout.py`、`test_mix.py`、`test_subtitle.py`、`test_qc.py` | FAIL 阻断 |
| 桌面 | 单实例、WebView2 缺失、关闭确认 | 手工走查（发布清单） |
| 打包 | 便携包冷启动、无模型首启、便携模式不写注册表 | 手工走查 |

---

## 4. 反向索引（文档 → 图）

| 文档章节 | 图 |
|---|---|
| 00 §2 八模块 / §7 桌面与打包 | 01、06 |
| 00 §6 能力/探针/路由 | 02 |
| 00 §3 41 节点 / 三道人闸 | 03 |
| 00 §4 九轨与十轨差异 | 04 |
| 00 §5 八屏与四态 | 05 |
| DECISIONS D1–D8 | 02（许可/VRAM/磁盘闸）、04（字段）、06（打包/安全） |
