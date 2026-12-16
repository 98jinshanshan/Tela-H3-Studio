# VideoAgent 评估 + 本轮六对象总消化

> 评估日期：2026-12-17
> 对象：`https://github.com/HKUDS/VideoAgent`（`main` @ `2b3f7a0`，MIT；论文 *VideoAgent: All-in-One Agent for Video Understanding, Retrieval, Editing and Generation*，EMNLP 2026）
> 对照：Tela-H3-Studio `feature/manju-recut-console`（`83cf307`）下 `manju-recut-console/`；原版二创管线 `98jinshanshan/manju-recut`（`e1f38c5`）
> 方法：GitHub API + `git clone --depth 1` 读源码 + 安装可编辑包实跑测试。**未改任何代码、未提交**；外部仓库在 `/tmp/va` 取证。
> 本报告同时收口本轮六份评估（Editroom / OpenMontage / MoneyPrinterTurbo / Explainer Video / Voicebox / VideoAgent）。

---

## 0. 结论速览

| 问题 | 结论 |
|---|---|
| 是不是研究 demo？ | **是**。论文配套工程；Research Mode 需要 8 GB GPU + 5-6 个本地权重（CosyVoice / fish-speech / seed-vc / DiffSinger / Whisper / ImageBind）+ Gemini API |
| 能生产吗？ | **Light Mode 可以当"单人剪辑助手"用**（OpenRouter 单 key、无 GPU、非破坏时间线、ffmpeg 本地出片）；Research Mode 是研究代码，**不建议进生产** |
| 对我方价值 | **借设计，不引依赖**。最值钱的是三件：**ffmpeg scdet 场景检测 + 磁盘缓存**、**非破坏 timeline 的 clip 字段与算子集**、**contact sheet 低成本看片** |
| 能补「选镜/分镜/剪辑决策/QA」吗？ | 选镜 ✅（设计可借）、分镜 ⚠️（需要 VLM 描述，依赖外部模型）、剪辑决策 ✅（字段与算子可借）、**QA ❌（只有时长校验，没有文本/黑帧/冻结帧门禁）** |
| 直接复用代码？ | 仅 `cli_entrypoints/videoagent_pi/timeline.py` 与 `scenes.py` 的**纯 ffmpeg 片段**值得读后重写；其余不建议复制 |

一句话：**它证明"LLM 能规划剪辑"，但没有解决"剪辑结果对不对"**。我方核心命题（9 轨编辑 + 写回协议 + 交付门禁）它一个都没有，所以是参考对象而不是替代品。

---

## 1. 事实核验

### 1.1 元数据

GitHub API `/repos/HKUDS/VideoAgent`（2026-12-17）：

| 项 | 值 |
|---|---|
| 描述 | [EMNLP 2026] All-in-One Agent for Video Understanding, Retrieval, Editing and Generation |
| 主语言 | Python |
| License | **MIT**（`LICENSE:1-3`，Copyright 2025 Data Intelligence Lab@HKU） |
| 活跃度 | **2,239★ / 275 forks / 270 commits / 6 contributors / 19 open issues**；创建 2025-07-16，最近推送 2026-12-16T05:24Z（仍在更新） |
| 体量 | 143 MB（含 `VideoEdit/` 示例需求与 `dataset/` 音频样本） |
| 运行形态 | **两套并存**：`main` 默认 **Light Mode**；重依赖原框架在 `research-mode` 分支（README:38） |

### 1.2 技术栈与依赖

| 形态 | 依赖 | 是否需要 API Key | 是否需要 GPU |
|---|---|---|---|
| **Light Mode**（main 默认） | `openai`（OpenRouter 客户端）+ `pydantic` + **ffmpeg**；无 torch | **是**：`OPENROUTER_API_KEY` 单 key（`cli_entrypoints/videoagent_light.py`） | **否**（README:38「No local GPU or model downloads required」） |
| **Research Mode**（`research-mode` 分支） | torch、moviepy、faster-whisper、ImageBind、CosyVoice、fish-speech、seed-vc、DiffSinger、neo4j/vectordb 等 | Gemini（VLM 打标）+ 可选 OpenAI | **8 GB VRAM**（README:291） |

Light Mode 的模型分工（`README.md:257`）：
- **DeepSeek Flash**（经 OpenRouter）做规划与看帧；
- 另一个 omni 模型看视频/听音频片段；
- `whisper-large-v3-turbo`（API）做转写；
- `gemini-2.5-flash-tts` 做配音；
- 视频**限制 16 MB**、片段默认 30 s（`videoagent_light.py` 的 `MAX_MEDIA_BYTES` / `DEFAULT_DURATION`）。

Research Mode 的本地权重（`README.md:326-366`）：`PillowTa1k/CosyVoice`、`fishaudio/fish-speech-1.5`、`PillowTa1k/seed-vc`、`PillowTa1k/DiffSinger`、`openai/whisper-large-v3-turbo`，外加 ImageBind。**这些都不是 pip 能解决的，且权重许可需逐个确认**（CosyVoice/fish-speech 均为 Apache-2.0，但 seed-vc/DiffSinger 上游条款另计）。

### 1.3 工程结构

```
environment/            # Research Mode：多智能体框架
  agents/base.py        # Agent 抽象 + FunctionRegistry（自动注册）
  agents/multi.py       # 规划-执行-反思主循环（605 行）
  roles/                # 22 个角色模块、66 个 BaseTool 工具类：vid_searcher/vid_editor/vid_qa/voice_generator…
  config/               # intents.yml（20 意图）、graph.txt（规划提示词）、llm.py
  tools/videorag/       # split/asr/caption/feature + nano-vectordb
main.py                 # Research Mode 入口（--requirement）
cli_entrypoints/
  videoagent_light.py   # Light Mode 会话（OpenRouter）
  videoagent_pi/        # Pi agent 宿主：worker(工具)/timeline/scenes/workspace
tests/                  # 3 个文件、415 行（light/pi/scenes）
VideoEdit/              # 示例：video_reqs.json / audio_reqs.json / workbench.ipynb
```

---

## 2. 架构

### 2.1 Research Mode：规划 → 校验 → 执行 → 反思

`MultiAgentSystem.process_requirement()`（`environment/agents/multi.py:319-500`）是一个**四段式 LLM 编排**，最多 3 轮反思：

| 步 | 方法 | 产出 | 证据 |
|---|---|---|---|
| 1 | `intents_analysis()` | 从 20 个意图里选（`intents.yml`），按意图过滤工具 | `multi.py:52-110` |
| 2 | `generate_agent_graph()` | **LLM 直接生成 agent graph + chain + user input graph**（JSON） | `multi.py:111-163` |
| 3 | `judge_agent_graph()` | LLM 当裁判，判可行性，不过则带理由重生成 | `multi.py:164-270` |
| 4 | `execute_agent_chain()` | 按图实例化角色、**按参数名连线**（`context["{agent}.{input}"]` → 下游） | `multi.py:271-318` |
| 反思 | `max_reflections = 3`，`MAX_Retries = 3` | 失败带 `reflection` 文本回炉 | `multi.py:15`、`:320-500` |

工具注册是**装饰器自动发现**：`FunctionRegistry` + `@registry.register(...)`（`agents/base.py:37-110`），`get_agent_class(agent_name)` 按名实例化。

关键设计判断：
- **规划器是"LLM 写 DSL"**（agent graph 用 JSON 描述节点与连线），不是确定性 pipeline；
- **没有持久化记忆**：`context` 是单次请求内的 dict，跨请求只剩 `.videoagent/memory/` 的场景切分缓存（`scenes.py`）与 Pi 的 `deque(maxlen=20)` 对话窗口；
- **没有回滚**：失败靠重试，不靠事务。

### 2.2 Light Mode：Pi 宿主 + Python 媒体 worker

```
用户 → Pi agent（对话/规划，外部 CLI）
          └─ 子进程 JSON-RPC → worker.dispatch()（19 个工具）
                                ├─ 文件类：list/read/write/edit_file
                                ├─ 探测类：inspect_media
                                ├─ 场景类：detect_scenes / get_scene(+include_frames)
                                ├─ 看片类：view_frame / view_image / view_contact_sheet
                                ├─ 理解类：view_video / listen_audio / transcribe / generate_speech
                                └─ 时间线：create/read/edit/preview/render_timeline
```

工具清单与分发在 `cli_entrypoints/videoagent_pi/worker.py:96-129`。

**三个值得抄的实现**：

1. **场景检测 = ffmpeg `scdet`，结果落盘缓存**（`videoagent_pi/scenes.py`）：
   - 不需要 PySceneDetect/torch；
   - 缓存 key 含文件路径 + mtime/size，第二次直接读；
   - `get_scene(window_index)` 支持"同一镜头多窗口"，因为长镜头需要分窗看。
2. **看片三件套**（`worker.py:41-94`）：
   - `view_contact_sheet`：9 宫格 + 每格时间戳文字，一次调用看完整条片；
   - `get_scene(include_frames=True)`：抽 3 帧（≥1 s 的窗口）或 1 帧，**先 trim 再 fps 重采样**，避免 seek 落到下一镜；
   - 单帧 >4 MB 直接拒绝（`worker.py:19-23`），防止把上下文打爆。
3. **非破坏 timeline**（`videoagent_pi/timeline.py`）：
   - `Clip{path, start, end, speed, volume, crop, transition}`，`start/end` 是**源秒**，不是时间线秒；
   - 算子：`insert/remove/move/trim/split/set_volume/set_speed/crop/set_transition/add_text/add_subtitle`；
   - `preview` 先出低分辨率，`render` 才全量；渲染后校验 `abs(实际时长 − 计划时长) > 0.15` 就报错（`timeline.py` 的 `verify`）。

这三点与我方 `V01_cuts.units{src_in_s,src_out_s,dur,t0}` + `B4` 转场/关键帧在语义上**同源**，是最值得借的部分。

### 2.3 视频处理链路

| 环节 | Research Mode | Light Mode |
|---|---|---|
| 抽帧 | moviepy / ffmpeg | ffmpeg（`trim`+`fps`+`scale`） |
| 镜头切分 | 有（vid_preloader + VideoRAG split） | **ffmpeg `scdet`** + 缓存 |
| ASR | faster-whisper（本地） | Whisper API |
| 视觉理解 | ImageBind 特征 + Gemini 打标 | omni 模型看视频/帧 |
| 检索 | nano-vectordb（向量）+ 场景图 | 文件系统 + 场景列表 |
| 合成 | moviepy + ffmpeg | ffmpeg filter graph |
| 配音 | CosyVoice / fish-speech / seed-vc / DiffSinger | Gemini TTS API |

---

## 3. 能力边界

| 能力 | 支持度 | 证据与限制 |
|---|---|---|
| **理解**（看片/听音/转写） | ✅ 强 | 帧/窗口/9 宫格/整段视频/音频；Light 受 16 MB 限制 |
| **检索** | ✅（Research）/ ⚠️（Light） | VideoRAG 向量检索；Light 只有文件与场景枚举 |
| **编辑** | ✅ | 16 个 timeline 算子；**无关键帧曲线、无多轨语义分层**（只有主轨 + 字幕/音频） |
| **生成** | ⚠️ 仅 TTS | 不生成画面；Research 的 seed-vc 是音色转换，不是视频生成 |
| **QA** | ⚠️ 只有内容问答 | `vid_qa` 是"转写 + 对内容提问"；渲染侧只有"时长 vs 计划时长"校验；**没有**文本越界、黑帧、冻结帧、静音、响度检查 |
| **多轨** | ❌ | 时间线是"主轨 + 字幕/音频"，没有 V01/KFN/TRN/FLT 这类语义轨 |
| **可复现** | ⚠️ | 温度/种子未统一；规划器输出不确定；Research Mode 的 LLM 依赖 Gemini 版本 |

**结论：它能当"剪辑助手"，不能当"剪辑质量守门员"。** 我方 P4 交付 QA 仍需沿用 Explainer Video 的 readcheck 思路（降级实现）。

---

## 4. 接口

| 形态 | 事实 |
|---|---|
| CLI | `videoagent -g "需求"`（Light）；`python main.py --requirement "..."`（Research）；PyPI 包 `videoagent`（`pyproject.toml:20-21`） |
| HTTP API | **没有**（全仓无 FastAPI/uvicorn 路由；grep 仅命中 requirements 里的包名） |
| SDK | 无官方 SDK；可作为库 import `environment.agents.multi`，但无稳定 API |
| 输出 | Light：本地 mp4 + timeline JSON；Research：`VideoEdit/` 下的中间产物 |
| 离线 | Light **必须联网**（OpenRouter）；Research 可离线推理但需 Gemini 打标（可换本地） |

对我方：**不能作为服务调用**（没有 HTTP 面），只能"读代码抄实现"。

---

## 5. 对照我方：判定矩阵

> `M3` 延续上一轮口径，指新增的 `recut/providers.py` provider 层（当前对应 `recut/tela_bridge.py` / `tela_process.py`）。`P0/P2` 指上一轮方案里的任务队列与字幕轨。

| 我方对象 | VideoAgent 对应物 | 判定 | 具体怎么用 |
|---|---|---|---|
| **选镜**（B3 输入） | `detect_scenes`（ffmpeg scdet）+ `get_scene` + `view_contact_sheet` | **借设计，可直接重写** | 新增 `recut/scout.py`：`scdet` 切分 → `scenes.json{scene_id,start,end,thumbs[]}` → 9 宫格 PNG；**零 Python 依赖**（调 ffmpeg） |
| **分镜（B3）** | VLM 看帧 + 场景描述 | **需改造，不建议接** | 我方分镜是结构化输出（镜号/景别/时长/台词），VideoAgent 是自由文本描述；接进来会破坏 schema。只借"看 3 帧再描述"的采样策略 |
| **剪辑决策** | timeline 算子（insert/remove/move/trim/split/set_speed/set_volume/crop/set_transition） | **借字段与算子语义** | 我方已有 13 个算子（`recut/edit.py`），缺 `set_speed`、`crop`、`transition` 的显式编辑；`V01.units` 可加 `speed/crop`，`B4.trn` 已覆盖 transition |
| **QA** | 内容问答（`vid_qa`）+ 时长校验 | **不适用** | `vid_qa` 是 ASR+问答，不是交付质检；沿用 EV 的 readcheck（黑帧/冻结/静音三项先行），VideoAgent 的 `verify` 只值 10 行代码 |
| **A01 旁白** | Light `generate_speech`（Gemini TTS） | **不适用** | 中文音色与克隆能力弱于 Voicebox；只在无 Voicebox 时作二级回退（edge 之后） |
| **B3/B4 配音** | `listen_audio` / `transcribe` | **不适用** | 我方已有 STT 规划；不需要 |
| **M3 provider 层** | `FunctionRegistry` 自动注册 + `intents.yml` 过滤 | **借设计** | 我方 provider 用"能力声明 + 按能力过滤"，正好呼应上一轮结论 |
| **P0 任务队列** | 无（单次同步执行） | **不适用** | 仍用 MPT 的队列设计 |
| **P2 字幕轨** | `add_subtitle`（只存时间与文本） | **借字段** | SUB 轨 `{start,end,text}` 与其一致；词级仍需 Voicebox + 原文校正 |
| **EDL/导出** | timeline JSON（源秒 + 速度 + 裁剪 + 转场） | **借结构** | 可作为我方 `export/edl.json` 投影的字段参照（比 OpenMontage 的 `edit_decisions` 更接近我们） |

### 5.1 特别回答：能补「选镜/分镜/剪辑决策/QA」吗？

| 节点 | 能补吗 | 说明 |
|---|---|---|
| 选镜 | **能（设计层）** | `scdet` + 场景缓存 + 9 宫格，30-60 行纯 Python 即可；不依赖它的模型 |
| 分镜 | **不能直接补** | 它产自由文本描述；我方 B3 要产出结构化分镜表。可借"3 帧采样"降低 VLM 调用量，但分镜生成器仍要自研 |
| 剪辑决策 | **部分能** | 算子语义可对齐；但"决策"（哪段该删/该留）依赖 LLM，我方是确定性 41 节点，不应引入不确定性 |
| QA | **不能** | `vid_qa` 只做"内容问答"，不做交付质检；交付 QA 是我方必须自研的部分 |

---

## 6. 六对象总消化

### 6.1 总表

| 对象 | License | 能借的具体模块 | 不能借的原因 | 落地优先级 |
|---|---|---|---|---|
| **Editroom**（macOS Swift） | MIT | 只读时间线的渲染分层、播放头/吸附交互细节 | Swift/AppKit，无法移植到 Web | **封存**（已完成评估） |
| **OpenMontage** | **AGPL-3.0** | `edit_decisions` 导出字段、checkpoint+决策日志、只读看板降级、测试网络闸门 | AGPL 传染 + 无 Python 编排器 + Remotion 依赖 | **封存**（只留 4 条设计笔记） |
| **MoneyPrinterTurbo** | MIT | `stage_graph` 内容指纹、revision 对比、任务状态机、provider registry、`scene_clips` 清单、字幕 provider 策略 | MoviePy/Streamlit/Redis/faster-whisper 重依赖；无轨道模型 | **P0/P1 落地**（重写，不装包） |
| **Explainer Video** | MIT | 词级 cue 聚合、侧链 ducking（−9 dB）、−14 LUFS 母带、QA 判据、双宽高比安全区 | Three.js/Playwright 渲染栈；132 套 style 不可控 | **P1/P4 落地**（算法重写） |
| **Voicebox** | 代码 MIT / **发行二进制 GPL-3.0**；权重分流 | HTTP 配音（`/v1/audio/speech`）、STT 词级时间、voice profile 三段式、能力拒绝、串行队列 | torch/MLX 栈；二进制 GPL；中文无基准 | **P2 落地**（外部服务调用） |
| **VideoAgent** | MIT | `scdet` 场景检测+缓存、9 宫格看片、非破坏 timeline 字段与算子、时长校验 | 研究 demo；无 HTTP API；QA 缺失；Research 依赖 8 GB GPU 与多套权重 | **P3 选镜**（重写 30-60 行） |

### 6.2 横向对比（关键维度）

| 维度 | Editroom | OpenMontage | MPT | Explainer | Voicebox | VideoAgent |
|---|---|---|---|---|---|---|
| 交互式时间轴 | ✅（原生） | ❌ | ❌ | ❌ | ❌ | ⚠️（LLM 驱动） |
| 多轨语义 | ⚠️ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 关键帧 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 任务队列 | ❌ | ✅（checkpoint） | ✅（Redis/内存） | ❌ | ✅（串行） | ❌ |
| provider 抽象 | ❌ | ⚠️（tool） | ✅（62+15+19） | ❌ | ✅（11 引擎） | ⚠️（registry） |
| 配音/字幕 | ❌ | ⚠️ | ✅ | ✅（对齐） | ✅✅ | ⚠️ |
| BGM/母带 | ❌ | ⚠️ | ✅ | ✅（ducking+LRA） | ❌ | ❌ |
| 交付 QA | ❌ | ⚠️ | ⚠️ | ✅ | ❌ | ❌ |
| 与我方技术栈冲突 | **高**（Swift） | **高**（AGPL+Node） | 中（重依赖） | 高（Node） | 中（torch/GPL 二进制） | 低（纯 ffmpeg 片段） |

**读法**：没有任何一个对象同时具备"多轨 + 关键帧 + 队列 + provider + 配音 + QA"。这正是我方控制台要自研的部分；六个对象是**零件库**，不是替代品。

### 6.3 「停止学习、进入消化」的结论

**是的，应该停。** 理由：
1. 六个对象的能力已被穷举，新增对象大概率是重复（同名仓库/镜像/论文复现）；
2. 我方缺口已经收敛为 **4 个可执行改造**（契约对齐、任务队列、配音字幕、选镜与 QA），继续调研的边际收益接近 0；
3. 真正的风险不在"还缺哪个参考"，而在"6 文件契约与原版十轨不一致导致静默空轴"——这是必须动手的工程问题。

### 6.4 接下来两周只做 3 件事

| 序 | 事项 | 范围 | 完成标准 | 不做什么 |
|---|---|---|---|---|
| **1** | **契约对齐 + 派生层** | `recut/store.py` 扩展 `V01.units.speed/crop`；新增 `SUB_subtitles.json`、`A01.voice_id/rate/words[]`；`recut/derive.py` 做十轨→6 文件映射与指纹 | 用原版真实项目数据跑通 `GET /api/timeline` 不空轴；改 1 个 unit 只重建该 unit | 不接任何外部服务 |
| **2** | **P0 任务队列 + 交付清单** | `recut/tasks.py` + `GET/POST /api/tasks` + `clips/<unit>.mp4` + `manifest{sha256}` + 基础 QA（黑帧/冻结/静音） | 任务可查进度、可中断、重启标 failed；交付有清单 | 不引 Redis、不引 MoviePy |
| **3** | **配音 + 字幕主链路** | `recut/providers/voicebox.py`（HTTP）+ `edge` 回退 + 句级 SRT + `bgm_mix` ducking/−14 LUFS | 5 条 A01 出 5 条 wav + 1 个 SRT；BGM 人声段降 8-12 dB；总响度 ∈ [−15,−13] LUFS | 不做词级（留 `--words` 可选）、不做克隆 UI |

**三件事的共同点**：全部只依赖 **Python 标准库 + ffmpeg**，不引入任何 Python 第三方包，不改变"零依赖、可打包"的产品约束。

### 6.5 暂时封存

| 对象 | 封存方式 |
|---|---|
| Editroom | 归档评估，不再跟进 |
| OpenMontage | 归档；仅保留 4 条设计笔记（EDL 字段、checkpoint、看板降级、网络闸门） |
| MoneyPrinterTurbo | **只保留** `docs/MONEYPRINTERTURBO_AND_EXPLAINER_VIDEO.md` 的 P0/P1 结论；仓库不跟踪、不 vendor |
| Explainer Video | 只保留 ducking/LUFS/QA 三个算法结论；132 套 style 与 Node 栈封存 |
| Voicebox | 保留"HTTP 适配"一条路径；不打包二进制、不下载权重 |
| VideoAgent | 只保留 `scdet` + 9 宫格 + timeline 字段三条笔记；Research Mode 不看 |

**解封条件**（写死，避免反复）：只有当我方 P0-P3 全部落地并有真实项目跑通后，才允许重新评估"是否引入外部配音服务作为默认"。

---

## 7. 信息缺口

1. **只读代码 + 轻量测试，未做端到端跑通**：Light Mode 需要 `OPENROUTER_API_KEY`，本轮未调用真实模型；Research Mode 需 8 GB GPU 与 5 套权重，未下载。
2. **论文数据未复核**：README 中的 benchmark 数字（理解/编辑分数）未逐表核对，本报告不引用其效果宣称。
3. **Research Mode 与 main 的一致性**：README 称重框架在 `research-mode` 分支，但 main 仍保留 `environment/`；两者是否同步未验证。
4. **权重许可未逐个确认**：CosyVoice/fish-speech/seed-vc/DiffSinger 的上游条款需单独核；本报告不建议使用其权重。
5. **`M3` 编号仍按"provider 层"理解**（与我方现有文档无对应定义），若另有定义请以实际模块为准。
6. **场景检测缓存失效条件**：只读到 key 含路径与文件元数据，未逐行验证 mtime/大小变化的边界。

### 实跑记录

| 项 | 结果 |
|---|---|
| 环境 | Python 3.13.5；`/tmp/vbpy` venv（复用上一轮）；`pip install -e . --no-deps` 安装 `videoagent` |
| 测试 | `pytest tests` → **21 passed, 1 skipped in 12.51s**（3 个文件：`test_light.py`、`test_pi.py`、`test_scenes.py`） |
| 覆盖缺口 | **Research Mode 的 agent 主循环（`multi.py` 605 行）没有任何测试**；`vid_searcher`/`vid_editor`/VideoRAG 也无测试 |
| 未跑 | 端到端（需 API key）、Research Mode（需 GPU/权重） |

---

## 8. 证据索引（`/tmp/va`，`git clone --depth 1`，2026-12-17）

- License：`LICENSE:1-3`
- 两形态说明：`readme.md:38`（Light Mode 发布）、`:257`（Light 的模型分工）、`:285-300`（Research 环境）、`:326-366`（权重下载清单）
- Research 主循环：`environment/agents/multi.py:15`（`MAX_Retries`）、`:52`（意图）、`:111`（生成图）、`:164`（裁判）、`:271`（执行）、`:319-500`（反思循环）
- 工具注册：`environment/agents/base.py:37-110`
- 配置：`environment/config/intents.yml`（20 意图）、`environment/config/graph.txt`（规划提示词）、`environment/config/config.example.yml`、`environment/config/llm.py`
- VideoRAG：`environment/tools/videorag/_videoutil/{split,asr,caption,feature}.py`、`nano-vectordb`
- Light 工具与看片：`cli_entrypoints/videoagent_pi/worker.py:19-23`（4 MB 限制）、`:25-39`（先 trim 再重采样）、`:41-94`（帧/9 宫格）、`:96-129`（19 个工具分发）
- 场景检测：`cli_entrypoints/videoagent_pi/scenes.py`（ffmpeg `scdet` + 缓存）
- 非破坏时间线：`cli_entrypoints/videoagent_pi/timeline.py`（`Clip` 字段、16 个算子、`verify` 时长校验）
- 入口：`pyproject.toml:20-21`（`videoagent` 脚本）、`main.py:70`（Research 入口）
- 测试：`tests/test_light.py`、`tests/test_pi.py`、`tests/test_scenes.py`（415 行）
- 我方对照：`manju-recut-console/recut/store.py:8-15`、`recut/timeline.py:31-42`、`recut/edit.py:112`、`docs/EDIT_PROTOCOL.md` §2-§5；原版十轨 `s9_compile.py:388-414`
- 同轮报告：`docs/EDITROOM_EVALUATION.md`、`docs/OPENMONTAGE_EVALUATION.md`、`docs/MONEYPRINTERTURBO_AND_EXPLAINER_VIDEO.md`、`docs/VOICEBOX_EVALUATION.md`
