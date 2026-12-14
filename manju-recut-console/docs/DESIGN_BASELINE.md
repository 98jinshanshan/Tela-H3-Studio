# 设计基线（S2 规格/设计 · v3 重建）

> 当前节点 = S2 规格/设计 ｜ ① 开干前讨论（按上级指令以 S2-01~06 判据组织产出）
>
> 本文档是 v3 架构与 UI 重建的**唯一基线**。所有结论标证据来源；无原文可查的一律标
> `【推断】` 并写明推断依据与缺口，不代裁、不补写人裁项。

## 0. 坐标声明

| 项 | 值 |
|---|---|
| current_stage | S2 规格/设计 |
| 本轮对象 | 漫剧二创重剪控制台（manju-recut-console）v3 架构 + UI 重建 |
| upstream_assets | `UDSP-v1.5-开发八阶段节点提示词.md`（用户附件，S2-01~06 判据源）；Trae 分享会话 54 条（`LLR537F1A9OGJY`，2026-12-13 18:12 ~ 2026-12-14）；仓库 `Tela-H3-Studio` 分支 `feature/manju-recut-console` @ `72b6eb4`（基线 `b48047a` 之后 2 个提交，以最新为准） |
| primary_layer | A2（接口契约 / 设计层） |
| inherited_slots | 41 节点 ID 集、8 屏边界、九态编码、R-UI-01~12、timeline 真源四表、ledger 事件 ID 制、Tela :17860/:17890 双端 |

### 0.1 证据编号表（全文引用）

| 编号 | 证据 | 位置 |
|---|---|---|
| E1 | 41 节点全表（id + kind 逐行） | 会话第 14 轮 `Get-Content pipeline_manifest.py` 输出：`总节点 = 41` 起 41 行 |
| E2 | 41 = 8 拆解 / 24 重做 / 9 组装 | 会话第 46 轮思考：「41 节点真源核对完毕（8 拆解 / 24 重做 / 9 组装）」 |
| E3 | 8 屏边界人裁 | `S1_需求.md` v1.3 变更行：「屏边界改 8 屏=屏0 总览+6 阶段工作台+治理台（落点在 S2 §4）」 |
| E4 | 九态编码 | 会话第 46–48 轮：`○ 未跑 / ◷ 排队 / ◐ 在跑% / ⏸ 待人闸 / ● 已过 / ✕ 失败 / ⊘ 豁免 / ⟳ 陈旧失效 / ⛔ blocked` |
| E5 | 需求 19→22 | `S1_需求.md` v1.2 变更行：「R-UI-11 / R-DISP-01 / R-STORE-01 三条并卷，需求总数 19→22」 |
| E6 | R-UI-03 验收：状态词同源于 compute() | `S1_需求.md` L64–66；会话第 49 轮用户复述「UI 不做本地二次判定」 |
| E7 | R-UI-04 A 变体（agent 节点=发起任务，不代跑） | `S1_需求.md` v1.3 修订行；`do_run()` 调用次数恒 0 |
| E8 | R-UI-05 产物映射四要素 | `S1_需求.md` L72–74：路径/字节/mtime/存在性/预览入口，41/41 |
| E9 | R-UI-12 三级防护全文 | 会话第 54 轮 R-UI-12 定义（L1 可撤销 / L2 四问确认 / L3 影响预演） |
| E10 | 仓库现状代码 | `manju-recut-console/`：console_server.py 316 行、recut/ 9 模块、web/ 13 文件、tests/ 13 文件、data/demo |
| E11 | 屏 0 实物断言 41/41 | 会话第 46 轮：屏0 三列 DAG，`grep class="nd" = 41` |
| E12 | 屏 6 语义混装 | 会话第 43 轮用户：「屏6 把 ledger、血缘、审计、多集、provider、AI 接入六类塞进一屏，"作品库"名不副实」 |
| E13 | 屏 6/屏 7 拆分落稿 | 会话第 52 轮 `Write ui_mock_屏6_作品库.html` + `Write ui_mock_屏7_治理台.html` |
| E14 | S2 模块表仅 M1/M3/M6 可见 | 会话第 40 轮 grep `S2D:16 M1 runner 核心改造` / `S2D:21 M6 前端五屏`；M3 见 `§1.1 M3` 交叉引用 |
| E15 | 打开已有项目入口缺失 | 会话第 54 轮用户：「R-UI-01 要的"打开已有项目列表"在 8 屏里一个都没有」 |
| E16 | 镜槽四态实现 | `recut/timeline.py::slot_state()`：选定>过闸>在产>待产 |
| E17 | 只读契约锁定 | `tests/test_api.py::test_get_routes_are_read_only`、`test_timeline.py::test_read_only_mtime` |
| E18 | 屏 1–5 节点数 8/5/8/11/6 | 会话第 53 轮用户 brief；与 E1 顺序切分自洽（见 §2.2 校验） |

---

## 1. 一句话结论

这是一条**在 Tela 引擎之上、以 41 节点 DAG 为骨架的"二创短剧重剪"流水线**，加一层本地只读控制台。
v3 的重建任务不是加功能，而是把**已经裁过但只存在于会话里的 8 屏信息架构**落成可核对的设计基线：
状态词只从 `compute()` 来、产物只从 `deliverables` 声明来、高危动作分三级防护、时间轴真源唯一。

---

## 2. 41 节点清单

### 2.1 全表（E1 + E2，顺序即 manifest 顺序）

`kind` 取自 E1 第三列；`heavy/optional` 在 E1 输出中为 `-`（即未标注），沿用 v1.3 口径按需在 S3 补；
`组` 按 E2；`屏` 按 E18 切分 + §2.2 校验。

| # | 节点 ID | 中文题 | kind | 组 | 屏 | 主要产物（【推断】自节点语义 + E8 声明机制） |
|---|---|---|---|---|---|---|
| 1 | `s0_video` | 镜头切分 | auto | 拆解 | 屏1 | `01-decompose/shots.json`（镜表） |
| 2 | `s0_audio` | 音轨分离 | auto | 拆解 | 屏1 | `01-decompose/audio/*.wav`（demucs） |
| 3 | `s0_text` | 台词转写 | auto | 拆解 | 屏1 | `01-decompose/transcript.json` |
| 4 | `s0_rms` | 能量曲线 | auto | 拆解 | 屏1 | `01-decompose/rms.json` |
| 5 | `roots` | 母题/根决策 | **agent** | 拆解 | 屏1 | `01-decompose/roots.md`（人闸） |
| 6 | `s0_assemble` | 拆解装配 | auto | 拆解 | 屏1 | `01-decompose/decompose.json` |
| 7 | `s0_review` | 拆解复核 | **agent** | 拆解 | 屏1 | `01-decompose/review.md`（人闸） |
| 8 | `contract` | 输入契约校验 | auto | 拆解 | 屏1 | `_logs/contract_snapshot.json` |
| 9 | `b0b1` | 六拍结构/分集改编 | **agent** | 重做 | 屏2 | `02-newcontent/B1_六拍结构表.json` |
| 10 | `b2_write` | 分集稿撰写 | **agent** | 重做 | 屏2 | `02-newcontent/B2_分集稿.md`（R-UI-09 逐字人审） |
| 11 | `b2_convert` | 结构化转换 | auto | 重做 | 屏2 | `02-newcontent/B2_convert.json` |
| 12 | `b2_profanity` | 违禁词检查 | auto | 重做 | 屏2 | `02-newcontent/profanity_report.json` |
| 13 | `b2_deai` | 去 AI 味 | auto | 重做 | 屏2 | `02-newcontent/deai_report.json` |
| 14 | `s7_calibrate` | 语速校准 | auto | 重做 | 屏3 | `state.S7_CALIB.chars_per_sec` |
| 15 | `s7_voices` | 音色选型 | auto | 重做 | 屏3 | `state.S7_VOICE` + `03-dub/voices/*` |
| 16 | `s7_plan` | 配音计划 | auto | 重做 | 屏3 | `03-dub/_s7_plan.json` |
| 17 | `s7_synth` | 语音合成 | auto | 重做 | 屏3 | `03-dub/segments/*.wav` |
| 18 | `s7_measure` | 时长测量 | auto | 重做 | 屏3 | `03-dub/measure.json` |
| 19 | `s7_atempo` | 变速偏移表 | auto | 重做 | 屏3 | `03-dub/atempo.json` |
| 20 | `s9_voice` | 旁白事件 A01 | auto | 重做 | 屏3 | `timeline/A01_narration.json` |
| 21 | `s7_measure2` | 复测/时长闸 | auto | 重做 | 屏3 | `03-dub/measure2.json`（时长闸判定） |
| 22 | `b3` | 选镜重排 | auto | 重做 | 屏4 | `timeline/V01_cuts.json`（剪段表，一切落点解析依据） |
| 23 | `b4` | 语义锚点 | auto | 重做 | 屏4 | `timeline/B4_events.json`（四表 + BEAT_INDEX 七幕） |
| 24 | `g_frame` | 帧骨架 | auto | 重做 | 屏4 | `04-gen/frames/*.png` |
| 25 | `b4_anchor` | 锚点补采 | **agent** | 重做 | 屏4 | `04-gen/anchors.json`（人闸补采） |
| 26 | `g_prompt` | 提示词编组 | auto | 重做 | 屏4 | `04-gen/prompts.json` |
| 27 | `g_img` | 生图 | auto | 重做 | 屏4 | `04-gen/gen/<lens>.png`（heavy/GPU） |
| 28 | `g_select` | 双段闸人审 | **agent** | 重做 | 屏4 | `_ids/ledger.json` sel 唯一 + `g_select_grid.html`（R-UI-11） |
| 29 | `g_video` | 生视频 | auto | 重做 | 屏4 | `04-gen/vid/<lens>.mp4`（heavy/GPU，`-an` 剥音轨） |
| 30 | `g_probe` | 生成探针 | auto | 重做 | 屏4 | `04-gen/probe.json` |
| 31 | `g_framerate` | 帧率/时长规整 | auto | 重做 | 屏4 | `04-gen/framerate.json` |
| 32 | `g_upscale` | 放大 | auto | 重做 | 屏4 | `04-gen/upscale/*` |
| 33 | `params_adapt` | 参数适配 | auto | 组装 | 屏5 | `state_ADAPT.json` |
| 34 | `s9_plan` | 铺轨计划 | auto | 组装 | 屏5 | `05-assemble/plan.json` |
| 35 | `s9_sfx` | 音效铺床 A03 | auto | 组装 | 屏5 | `timeline/A03_sfx.json` |
| 36 | `s9_cards` | 卡片轨 | auto | 组装 | 屏5 | `CARD_card_track.json` |
| 37 | `s9_bgm` | BGM 段化 A02 | auto | 组装 | 屏5 | `timeline/A02_bgm.json`（`in_s/out_s` 必填） |
| 38 | `s9_verify` | 铺轨校验 | auto | 组装 | 屏5 | `05-assemble/verify.json` |
| 39 | `s9_compile` | 成片合成 | auto | 组装 | 屏6 | `05-assemble/s9_out.mp4`（heavy） |
| 40 | `s9_qc` | 成片 QC | auto | 组装 | 屏6 | `05-assemble/qc.json`（响度/黑帧/时长） |
| 41 | `audit` | 审计门禁 | auto | 组装 | 屏6 | `_logs/audit.json`（0 FAIL 才可交付） |

### 2.2 分组校验（机器可数）

| 校验 | 计算 | 结果 |
|---|---|---|
| 总数 | 41 行 | 41 ✅ |
| 拆解 | `s0_*` 4 + `roots` + `s0_assemble` + `s0_review` + `contract` | 8 ✅ |
| 重做 | #9–#32 | 24 ✅ |
| 组装 | #33–#41 | 9 ✅ |
| 屏 1–5 | 8 / 5 / 8 / 11 / 6 | 38 |
| 屏 6 交付 | `s9_compile` / `s9_qc` / `audit` | 3 |
| 合计 | 38 + 3 | **41 ✅**（与 E2 自洽） |

> 这张校验表是**屏 6 语义冲突（C-01）的裁定依据**：41 节点只能被 6 个工作台 + 交付段整除，
> 唯一自洽解是「屏 6 = 交付段（3 节点）+ 作品库视图」。

---

## 3. 8 模块表（M1–M8）

> E14：S2_设计.md 模块表在分享页只可见 M1/M3/M6 三行，且 M1/M6 行文本被截断。
> 因此 **M1/M3/M6 标【证据】，M2/M4/M5/M7/M8 标【推断】**，推断依据写在「推断依据」列。

| 模块 | 职责 | 涉及文件（现状 → v3 目标） | 对应节点 | 对应屏 | 对应 R-UI | 依赖 | 成本（改动量） | 测试方案 |
|---|---|---|---|---|---|---|---|---|
| **M1** runner 核心改造【证据 E14】 | 节点注册、依赖拓扑、`compute()` 状态机、`do_run()` 唯一执行入口 | `scripts/runner.py`、`pipeline_manifest.py`（外部仓，本目录未含）→ v3 需 manifest 41 节点 + `deliverables` 声明 | 全部 41 | 屏0 主 + 各工作台读 | R-UI-03、R-UI-04、R-UI-05 | 无（根） | L：41 节点注册 + 状态词 9 值 + 声明字段 | 状态词与 `runner status` 逐项一致（41/41）；blocked 节点 `do_run()` 调用 = 0 |
| **M2** 状态机与陈旧传导【推断】 | 上游变更→下游 `stale` 传导、receipts 对账、熔断（max_rounds/regression_guard） | `runner.py` 的 stale 段 + `_logs/runner_receipts.json`；本目录 `docs/MONITORING.md` 已登记口径 | 全部 41（传导边） | 屏0 顶栏、屏3 时长闸、屏6 对账 | R-UI-03、R-DISP-01 | M1 | M：stale 传播 + 对账 2 端点 | `up_bad>0` 时状态词不得为 idle（反例测试）；改 b3 后 b4 起下游全 stale |
| **M3** 生成源/provider 层【证据 E14】 | Tela 防腐层、参数编组、契约漂移检测、`configure(provider, base_url, auth_ref)` | `recut/tela_bridge.py`、`recut/tela_process.py`、`third_party/tela_studio/launcher.py`（现状只做队列透传）；v3 增 `contract_snapshot` 分 provider 节 | `g_img`、`g_video`、`g_probe`、`g_framerate`、`g_upscale`（+ `contract` 读） | 屏4 生成源卡、屏7 provider 面板 | R-TELA-01~04 | M1 | L：4 端点 + 契约快照 | Tela 离线返回 `DEGRADE_PASS` 而非 5xx（`test_tela_degrade_not_error`）；契约漂移检测报告断言 |
| **M4** 媒体处理节点库【推断】 | 拆解/配音/铺轨/交付的脚本集合与 ffmpeg 封装 | 现状：`recut/{timeline,bgm_features,bgm_match,sfx_place,schema,store,config}.py`（只覆盖 5 节点口径）；目标：`s0_*/s7_*/s9_*` 29 节点脚本 | 29（#1–4、#6、#8、#11–24、#26、#29–41） | 屏1/屏3/屏5/屏6 | R-UI-05、R-UI-10 | M1、M2 | XL：29 节点，逐节点 1 产物 | 每节点产物存在性 + schema 校验（`A02 v2` 的 `in_s/out_s` 必填已有先例） |
| **M5** 账本与血缘【推断】 | ledger 事件 ID 制、候选/采纳记录、版本列表（mtime/sha1）、重跑协议 | 现状：`data/demo/ledger.json` + `recut/store.py`；目标：`_ids/ledger.json` + `/api/ledger`、`/api/lineage`、`/api/versions` | 全部 41（每条产物落一条账） | 屏6、屏0 右栏、节点详情 | R-LEDGER-01/02、R-UI-07 | M1 | M：3 端点 + ID 唯一性校验 | ID 唯一 + 血缘断点 0 + 版本对比 mtime/sha1 |
| **M6** 前端八屏【证据 E14】 | 单页 + 无构建 ES 模块，自绘 SVG DAG | 现状：`web/index.html`（143 行）、`web/js/{api,dom,format,timeline,inspector,bgm,sfx,schema,main}.js`、`web/css/{tokens,base,layout,components}.css`；v3：`design/v3/` 高保真原型 → `web/` 落地 | 全部 41 | 屏0–屏7 | R-UI-01~12 | M7 | L：8 屏 + 4 态 + 九态图例 | `tools/s6_audit.py` 四态/安全扫描；`node --test tests/web/` |
| **M7** 控制台 HTTP API【推断】 | 只读聚合 + Tela 透传，HTTP/1.1 长连接 | 现状：`console_server.py`（10 GET + 4 POST，与 `docs/API_CONTRACT.md` 集合相等）；v3 目标 ≈ 8 屏所需端点（会话记「屏1~5 45 + 屏6 6 = 51 组」） | 全部 41（读） | 全部 | R-UI-08 | M2、M3、M4、M5 | M：路由表 + 契约文档同步 | 路由集合 Diff（多/少一条即 fail）；只读性 mtime 比对；错误码 400/404/405/500 |
| **M8** 测试与门禁【推断】 | 确定性审计、打包门禁、看门狗 | 现状：`tools/{s6_audit,s8_audit,make_package,watchdog,gen_bgm_features,make_demo_project}.py`、`tests/` 13 文件、`.github/workflows/manju-recut-console.yml` | 全部 41（门禁观察者） | 屏7 审计页 | R-DISP-01、R-STORE-01 | M1…M7（叶） | M：门禁口径随 v3 增项 | 自身退出码 0/1/2 三态；`s8_audit` 27 条追溯重算 |

### 3.1 依赖图与零环校验（S2-04）

```
M1 ──► M2 ──┐
 ├───► M3 ───┼──► M7 ──► M6
 ├───► M4 ───┤
 └───► M5 ───┘
M1..M7 ──► M8（叶，只读观察）
```

| 检查 | 结果 |
|---|---|
| 环数 | **0**（M1 为唯一根，M8 为唯一叶；M2/M3/M4/M5 之间无横向依赖，靠 M7 汇聚） |
| 反向依赖 | 0（前端不反向 import 后端；`web/js` 零依赖，已由 `UI_SPEC.md §6` 约束） |
| 跨层直连 | 0（M6 只走 M7 HTTP；`console_server.py` 不 import web） |

### 3.2 成本汇总（S2-05）

| 模块 | 文件数（现状/目标） | 新增端点 | 新增测试 | 档位 |
|---|---|---|---|---|
| M1 | 0/2（外部仓） | 0 | 6 | L |
| M2 | 1/2 | 2 | 4 | M |
| M3 | 3/4 | 4 | 5 | L |
| M4 | 7/29 | 0 | 29 | XL |
| M5 | 2/4 | 3 | 5 | M |
| M6 | 13/20 | 0 | 8 | L |
| M7 | 1/3 | 51（会话口径） | 12 | M |
| M8 | 6/8 | 0 | 4 | M |

> 成本口径用**可数量**（文件/端点/测试），不用人日，避免不可核对的时间估计。

---

## 4. 8 屏清单

| 屏 | 名称 | 节点 | 屏职责（一句话） | 主 R-UI | 现状 |
|---|---|---|---|---|---|
| **屏0** | 总览 | 0（DAG 全量视图） | 41 节点三列 DAG + 九态 + 七类计数 + 右栏节点详情 + 打开项目入口 | R-UI-03/04、R-UI-01 | 会话第 46 轮落稿 `ui_mock_屏0_总览.html`，仓库无 |
| **屏1** | 拆解段 | 8 | 源片入 → 镜表/转写/能量/根决策/复核/契约 | R-UI-05/09 | 会话第 44 轮落稿，仓库无 |
| **屏2** | 改编段 | 5 | 六拍结构 → 分集稿（逐字人审）→ 转换/违禁/去 AI 味 | R-UI-09 | 同上 |
| **屏3** | 配音段 | 8 | 语速校准 → 音色 → 计划 → 合成 → 测长 → 变速 → A01 → 时长闸 | R-UI-05 | 同上 |
| **屏4** | 生成段 | 11 | 选镜重排/锚点 → 骨架 → 提示词 → 生图 → 双段闸 → 生视频 → 探针/帧率/放大 | R-UI-11、R-TELA | 同上 + `g_select_grid.html` |
| **屏5** | 铺轨段 | 6 | 参数适配 → 计划 → A03/A04 → 卡片 → A02 段化 → 校验 | R-UI-10、R-UI-05 | 同上 |
| **屏6** | 作品库（交付段） | 3 | 成片合成/QC/审计 + ledger 全量 + 血缘 + 版本血缘树 | R-UI-07、R-LEDGER、R-UI-01 | 会话第 52 轮拆出 `ui_mock_屏6_作品库.html` |
| **屏7** | 治理台 | 0（横切） | 审计流水、多集矩阵、provider 健康、AI 接入、悬账集中裁决、豁免/对账 | R-DISP-01、R-AI-01~04、R-UI-12 | 会话第 52 轮落稿 `ui_mock_屏7_治理台.html`；仓库无 |

### 4.1 九态图例（E4，唯一编码）

| 符号 | 状态 | 判据（来自 `compute()`） | 色 token |
|---|---|---|---|
| ○ | 未跑 | 依赖未满足或从未执行 | `--state-idle` |
| ◷ | 排队 | 已派发未开始（in-flight ≤1 队列） | `--state-queued` |
| ◐ | 在跑 % | 有进度百分比 | `--state-running` |
| ⏸ | 待人闸 | agent/heavy 待人工确认 | `--state-gated` |
| ● | 已过 | 产物齐 + 新鲜（非 stale） | `--state-done` |
| ✕ | 失败 | 退出码 ≠ 0 | `--state-fail` |
| ⊘ | 豁免 | 人工豁免且留痕 | `--state-waived` |
| ⟳ | 陈旧失效 | 上游 mtime 更新导致 stale | `--state-stale` |
| ⛔ | blocked | `up_bad` 非空 | `--state-blocked` |

> **九态（runner 节点）× 四态（镜槽候选）是两套编码，不得混用**（C-06）。
> 镜槽四态实现见 `recut/timeline.py`（E16）：选定 `#059669` / 过闸 `#2563eb` / 在产 `#d97706` / 待产 `#4b5563`。

---

## 5. 覆盖矩阵

### 5.1 8 模块 × 41 节点（M×N，`●` 主责、`○` 参与、空=无关）

| # 节点 | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 |
|---|---|---|---|---|---|---|---|---|
| 1 s0_video | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 2 s0_audio | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 3 s0_text | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 4 s0_rms | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 5 roots | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 6 s0_assemble | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 7 s0_review | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 8 contract | ● | ○ | ○ | ● | ○ | ○ | ○ | ○ |
| 9 b0b1 | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 10 b2_write | ● | ○ | | ● | ○ | ● | ○ | ○ |
| 11 b2_convert | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 12 b2_profanity | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 13 b2_deai | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 14 s7_calibrate | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 15 s7_voices | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 16 s7_plan | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 17 s7_synth | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 18 s7_measure | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 19 s7_atempo | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 20 s9_voice | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 21 s7_measure2 | ● | ● | | ● | ○ | ○ | ○ | ○ |
| 22 b3 | ● | ● | | ● | ○ | ○ | ○ | ○ |
| 23 b4 | ● | ● | | ● | ○ | ○ | ○ | ○ |
| 24 g_frame | ● | ● | ○ | ● | ○ | ○ | ○ | ○ |
| 25 b4_anchor | ● | ○ | ○ | ● | ○ | ● | ○ | ○ |
| 26 g_prompt | ● | ○ | | ● | ○ | ○ | ○ | ○ |
| 27 g_img | ● | ● | ● | ● | ● | ○ | ○ | ○ |
| 28 g_select | ● | ● | ○ | ● | ● | ● | ○ | ○ |
| 29 g_video | ● | ● | ● | ● | ● | ○ | ○ | ○ |
| 30 g_probe | ● | ● | ● | ● | ○ | ○ | ○ | ○ |
| 31 g_framerate | ● | ○ | ○ | ● | ○ | ○ | ○ | ○ |
| 32 g_upscale | ● | ● | ● | ● | ○ | ○ | ○ | ○ |
| 33 params_adapt | ● | ○ | ○ | ● | ○ | ○ | ○ | ○ |
| 34 s9_plan | ● | ● | | ● | ○ | ○ | ○ | ○ |
| 35 s9_sfx | ● | ○ | | ● | ● | ● | ○ | ○ |
| 36 s9_cards | ● | ○ | | ● | ● | ○ | ○ | ○ |
| 37 s9_bgm | ● | ○ | | ● | ● | ● | ○ | ○ |
| 38 s9_verify | ● | ● | | ● | ● | ○ | ○ | ○ |
| 39 s9_compile | ● | ○ | | ● | ● | ○ | ○ | ○ |
| 40 s9_qc | ● | ○ | | ● | ● | ○ | ○ | ○ |
| 41 audit | ● | ○ | | ○ | ● | ○ | ○ | ● |

### 5.2 41 节点 × 8 屏（N×S，`●` 主屏、`○` 详情/概览可见）

所有节点在屏 0 与屏 7 均可检索（`○`），下表只标主屏：

| 屏 | 节点 | 数量 |
|---|---|---|
| 屏0 | 全部 41（DAG 视图） | 41 |
| 屏1 | 1–8 | 8 |
| 屏2 | 9–13 | 5 |
| 屏3 | 14–21 | 8 |
| 屏4 | 22–32 | 11 |
| 屏5 | 33–38 | 6 |
| 屏6 | 39–41 + ledger/血缘/版本 | 3 |
| 屏7 | 0（横切：审计/多集/provider/AI/悬账） | 0 |

### 5.3 8 模块 × 8 屏（M×S）

| 模块 | 屏0 | 屏1 | 屏2 | 屏3 | 屏4 | 屏5 | 屏6 | 屏7 |
|---|---|---|---|---|---|---|---|---|
| M1 runner | ● | ○ | ○ | ○ | ○ | ○ | ○ | ○ |
| M2 状态机 | ● | ○ | | ○ | ○ | ○ | ○ | ○ |
| M3 provider | | | | | ● | | | ○ |
| M4 媒体节点库 | | ● | ● | ● | ● | ● | ● | |
| M5 账本血缘 | ○ | | | | | | ● | ○ |
| M6 前端 | ● | ● | ● | ● | ● | ● | ● | ● |
| M7 API | ● | ● | ● | ● | ● | ● | ● | ● |
| M8 门禁 | ○ | | | | | | ○ | ● |

### 5.4 R-UI 落点（S2-01 需求覆盖）

| 需求 | 内容（证据） | 落点屏 | 落点模块 | 覆盖 |
|---|---|---|---|---|
| R-UI-01 | 项目管理（新建 + 打开）【E15 缺打开入口】 | 屏0 顶栏、屏6 | M6/M7 | 本版补「打开已有项目」 |
| R-UI-02 | **原文缺失**【缺口】 | 推断：屏0 健康条 + 屏7 | M7/M3 | 【推断】环境自检/健康 |
| R-UI-03 | 41 节点 DAG 视图，状态词取自 `compute()`【E6】 | 屏0 | M1/M2/M6 | ✅ |
| R-UI-04 | 节点执行控制，agent 节点=发起任务不代跑【E7】 | 屏0 右栏 + 各工作台 | M1/M6 | ✅ |
| R-UI-05 | 产物映射四要素 + 41/41【E8】 | 全屏节点卡 | M1/M5/M6 | ✅ |
| R-UI-06 | 五类只读预览 | 全屏抽屉（图/文/音/视频/JSON） | M6/M7 | ✅ |
| R-UI-07 | 血缘回溯（产物级断点 0） | 屏6 + 节点详情 | M5 | ✅ |
| R-UI-08 | HTTP API 端点机器可读 | 全屏（消费方） | M7 | ✅ |
| R-UI-09 | 人审稿逐字不折叠 | 屏2 `b2_write` | M6 | ✅ |
| R-UI-10 | BGM 本地曲库浏览器（1290 曲） | 屏5 | M6/M4 | ✅ |
| R-UI-11 | 验收参照卡（双栏双段闸 + 四面 + 原片镜窗） | 屏4 `g_select` | M6/M3 | ✅ |
| R-UI-12 | 三级防护 L1/L2/L3【E9】 | 全屏写操作 | M6 | ✅（口径见 C-04） |

---

## 6. 缺口与冲突（S2-04 前的缺陷登记；不代裁）

| 编号 | 类型 | 内容 | 证据 | 影响判据 | 处置（本版） |
|---|---|---|---|---|---|
| **C-01** | 冲突 | 屏 6 语义三说：① v1.3「屏0 + **6 阶段工作台** + 治理台」；② 实物 `屏6_作品库治理段.html` 混装；③ 本轮 brief「屏6 作品库 / 屏7 治理台」 | E3 / E12 / E13 | S2-01 覆盖、S2-03 槽位 | 取 ③ 并给自洽证明：41 = 8+5+8+11+6+**3**（§2.2）。「第 6 个阶段工作台」= 屏6 交付段，与「作品库」同屏不同区 |
| **C-02** | 缺口 | **R-UI-02 原文全库缺失**：会话 54 条 0 命中，仓库 `TRACEABILITY.md` 0 命中 | 全文检索 | S2-01 | 【推断】= 环境自检/健康面板（依据：S1 v1 范围含「新建项目与环境自检按钮（C2）」，且屏0/屏7 有健康条需求）；标「待人补原文」 |
| **C-03** | 冲突 | 需求总数：brief 写「19→21」；原文写「19→**22**」（v1.2 三需求并卷） | E5 vs brief | S2-01 | 以 **22** 为准（R-UI-01~11 + R-TELA-01~04 + R-LEDGER-01~02 + R-AI-01~03 + R-DISP-01 + R-STORE-01 = 22）；brief 的 21 记为口径漂移 |
| **C-04** | 冲突 | **R-UI-12 语义二说**：会话=E「三级防护」；仓库 `docs/TRACEABILITY.md` 第 35 行=「视觉体系与设计规范未建立」 | E9 vs E10 | S2-01/02 | 采用会话口径（三级防护）为 R-UI-12；视觉体系另立 **R-UI-12b**，落 `design/v3/tokens.md` |
| **C-05** | 缺口 | 屏7 治理台稿在会话第 52 轮写出，但第 54 轮整改清单未覆盖它；仓库无该文件 | E13 | S2-06 可测 | 本版补设计（`design/v3/` 屏7）并列入 tasks |
| **C-06** | 冲突 | 旧六屏稿把「九态」与「镜槽四态」混用（八态色标 CSS 只有 3 个 dot） | 会话第 43 轮用户实测 | S2-02/03 | 两套图例分离（§4.1） |
| **C-07** | 冲突 | Tela 端口三说：`:17860` 主应用 / `:17890` MCP / 旧控制台 `:17891`；仓库默认 `17920` | 会话第 47 轮人裁 ③ + `console_server.py:287` | S2-02 | 契约固定：Tela 主应用 `17860`、MCP `17890`、本控制台 `17920` 起自动挑号；`17891` 只作历史 |
| **C-08** | 冲突 | 历史文本仍写「40 节点」（US-1、S6 门禁 40/40） | 会话第 40 轮 grep | S2-01 | 历史不回改；v3 一律 41，S6 门禁同步 41/41 |
| **C-09** | 缺口 | 曲库真库 1290 曲 vs 演示 3 曲（`data/demo/features/bgm_features.json`） | E10 | S2-05 | 演示数据只做交互，UI 标「演示数据」 |
| **C-10** | 缺口 | **M2/M4/M5/M7/M8 原文缺失**（S2_设计.md 只可见 M1/M3/M6 行且被截断） | E14 | S2-01~06 | 全部【推断】补齐，推断依据见 §3 各行；标待人补原文 |
| **C-11** | 缺口 | R-UI-12 的验收断言 `assert_r4.py` 不存在于任何可见材料 | E9 | S2-06 | tasks 中列为 T-UI-12 的可测项，本版给可执行断言草案 |
| **C-12** | 缺口 | 打开已有项目入口（R-UI-01）八屏皆无 | E15 | S2-01 | 本版在屏0 顶栏 + 屏6 作品库补入口，数据源 `GET /api/projects`（已存在） |

### 6.1 未修复 hard 缺陷（进 S2-① 待确认）

1. C-01 屏 6 语义需人裁确认（本版给自洽解，但「第 6 阶段 = 交付」属推断）。
2. C-03 需求总数 21 vs 22 需人裁（本版取 22）。
3. C-04 R-UI-12 双语义需人裁（本版取三级防护 + 视觉体系另编号）。

---

## 7. 数据真源与运行时边界

```
┌──────────────────────────── 用户浏览器 ────────────────────────────┐
│ 屏0–屏7（M6，无构建 ES 模块）                                      │
└───────────────┬────────────────────────────────────────────────────┘
                │ HTTP/1.1 JSON（R-UI-08 契约）
┌───────────────▼────────────────────────────────────────────────────┐
│ 控制台 console_server.py（M7）10 GET + 4 POST（现状）              │
│  只读聚合 → recut/{timeline,bgm_features,bgm_match,sfx_place,schema}│
│  Tela 透传 → recut/{tela_bridge,tela_process}（M3，DEGRADE_PASS）   │
└──────┬───────────────────────────────────┬─────────────────────────┘
       │ 读（零写入）                      │ HTTP :17860 / :17890
┌──────▼──────────────────┐        ┌───────▼─────────────────────────┐
│ 项目数据真源（唯一）     │        │ Tela-H3-Studio（引擎，外部成品） │
│ data/<proj>/            │        │ /api/queue /api/queue/pause      │
│  timeline/*.json  ◄── 真源四表     │ /api/task/cancel                 │
│   ├ V01_cuts  剪段表（落点基准）   │ gpu_limit=1 · 自有队列          │
│   ├ B4_events 六表四事件          └─────────────────────────────────┘
│   ├ A01/A02/A03/A04 四音轨
│  state.json     节点/镜槽状态
│  ledger.json    候选/采纳/血缘
│  features/bgm_features.json  曲库特征
│  _logs/runner_receipts.json  回执
└─────────────────────────┘
```

**三条硬边界（现状已有测试锁定）**

| 边界 | 约束 | 锁定测试 |
|---|---|---|
| 只读 | 除 Tela 透传外所有路由读前后 mtime 不变 | `test_api.py::test_get_routes_are_read_only` |
| 不编造时间 | 事件无 `t` 时按 `at/target` → V01 落点解析，解析不出留 `None` + warning | `test_timeline.py::test_event_time_resolution` |
| 降级不是错误 | Tela 离线 → HTTP 200 + `DEGRADE_PASS` | `test_api.py::test_tela_degrade_not_error` |

---

## 8. S2-01~06 自检（准出门）

| 判据 | 阈值 | 本基线结果 | 证据位置 |
|---|---|---|---|
| S2-01 需求覆盖率 | 100% | 22/22 条有落点（R-UI-12 条含 C-04 双语义；R-UI-02 为推断落点） | §5.4、§6 |
| S2-02 接口契约完整性 | 100% | 现状 14 条四要素齐（`API_CONTRACT.md`）；v3 新增端点见 `specs/001-recut-console/contracts/http-api.md`，每条带入参/出参/错误码/超时 | `contracts/http-api.md` |
| S2-03 槽位继承 | 100% | 41 节点 ID、8 屏、九态、R-UI 全量继承；C-01/C-03/C-04 为一对多映射，已在 §6 写明映射率 | §2、§4、§6 |
| S2-04 循环依赖 | 0 | M1→M2/M3/M4/M5→M7→M6，M8 叶；环 0 | §3.1 |
| S2-05 成本预估 | 全部 | 8/8 模块有可数量成本 | §3.2 |
| S2-06 可测性 | 100% | 8/8 模块有测试方案；41 节点逐节点产物存在性可测 | §3、§5.2 |

**结论：允许开工（S2-②）**，条件是把 §6.1 三条 hard 冲突交人裁；未裁前本基线按上述「处置」列取值，不阻塞设计与原型。

---

## 9. 下一步（交给 S2 规格包 + 原型）

1. `specs/001-recut-console/`：spec / plan / data-model / contracts / research / tasks。
2. `.archify/`：模块依赖图、41 节点 DAG、8 屏 IA、运行时边界（带 validate/deliver/browser-check 回执）。
3. `design/v3/`：8 屏高保真可点击原型（真实交互，非静态图）。
