# MoneyPrinterTurbo × Explainer Video 评估与结合方案

> 评估日期：2026-12-17
> 对照对象：Tela-H3-Studio `feature/manju-recut-console`（`83cf307`）下 `manju-recut-console/`；原版二创项目 `98jinshanshan/manju-recut`（`e1f38c5`）
> 方法：GitHub API 取元数据 + `git clone --depth 1` 逐文件读源码 + 实跑测试。本轮**未改动任何代码、未合并分支、未提交**；外部仓库仅克隆到 `/tmp/mpt`、`/tmp/ev` 取证。
> 姊妹报告：`docs/OPENMONTAGE_EVALUATION.md`、`docs/EDITROOM_EVALUATION.md`（体例一致：表格 + 文件:行号 + 实跑数据 + 明确的信息缺口）。

---

## 0. 结论速览

| 对象 | License | 判定 | 一句话理由 |
|---|---|---|---|
| **MoneyPrinterTurbo**（`harry0703/MoneyPrinterTurbo`） | **MIT** | **可直接借鉴代码/设计（选择性）** | 它是「脚本→TTS→字幕→素材→BGM→合成→导出」的完整生产流水线，任务状态机、provider registry、`video_project` 场景清单与增量重渲染与我们缺口高度同构；但它的时间轴是**无轨道的素材拼接**，替代不了我方 9 轨编辑面 |
| **Explainer Video**（`doorlessai/explainer-video`） | **MIT** | **只借音频/QA 设计，不借渲染栈** | 它不是编辑器而是「确定性场景 HTML + seekTo(t) 抽帧」，但有三个高价值件：**词级 TTS 对齐**、**侧链 ducking + −14 LUFS 母带**、**文本越界/碰撞/冻结帧 QA**；Three.js/Playwright/Node 栈与我方零依赖 Python 冲突 |

**最重要的单条结论**：两家都能「补生产链」，但都不能「补编辑面」。
- 我方缺的是**配音/字幕/BGM/铺轨/交付/任务队列/provider 层**——这正好是 MPT 的正面能力；`explainer-video` 补的是其中 **BGM ducking、母带响度、字幕 QA** 三个具体算法。
- 我方已有的 **9 轨 + 13 个编辑算子 + revision 写回协议**，两家都没有对应物；不要试图用它们的模型替换我方 `timeline/*.json` 真源。

---

## 1. MoneyPrinterTurbo

### 1.1 元数据与候选

GitHub API `/repos/harry0703/MoneyPrinterTurbo`（2026-12-17 抓取）：

| 项 | 值 |
|---|---|
| 描述 | 利用 AI 大模型与自动化工作流，按主题/关键词一键生成高清短视频 |
| 主语言 | Python |
| License | **MIT**（`LICENSE:1-2`；`pyproject.toml:14` `license = { text = "MIT" }`） |
| 活跃度 | **149,425★ / 24,131 forks / 1,340 commits / 189 contributors**；创建 2024-03-11，最近推送 2026-12-16T04:41Z |
| 默认分支 | `main`；`archived: false`；106 open issues |
| 规模 | 仓库 545 MB（含 `resource/` 字体与 29 个内置 mp3）；576 个 `.py` |
| 同名候选 | 无需区分：`harry0703` 是 README 与 PyPI `mpt` 指向的官方主体；其余同名仓库为 fork/镜像（fork 数 24k 量级即证） |

### 1.2 端到端流水线

唯一编排入口 `_run_pipeline()`（`app/services/task.py:1708-2221`），七段推进，`stop_at` 可截断（`script/terms/audio/subtitle/materials/video`）：

| # | 阶段 | 实现 | 进度 | 产物（`storage/tasks/<task_id>/`） |
|---|---|---|---|---|
| 0 | preflight | `task.py:1739-1954`：字幕配色、宽高比、素材源 Key、BGM 服务、FFmpeg 探测，全部**在消耗额度前**失败 | 5 | — |
| 1 | script | `generate_script()`（`task.py:488`）→ `app/services/llm.py:366` | 10 | 脚本字符串 |
| 2 | terms | `generate_terms()`（`task.py:509`）→ `llm.py:498`；`video_source=local` 跳过 | 20 | 搜索词 |
| 3 | audio | `generate_audio()`（`task.py:680-776`）→ `voice.tts()`（`voice.py:646`） | 30 | `audio.mp3` + `sub_maker` 时间轴 |
| 4 | subtitle | `generate_subtitle()`（`task.py:778-851`）→ `voice.create_subtitle()` / `subtitle.create()`（Whisper） | 30 | `subtitle.srt` |
| 5 | materials | `get_video_materials()`（`task.py:852`）→ `material.py` 按 provider 下载/生成 | 40-50 | `*.mp4` 素材 |
| 6 | video | `generate_final_videos()`（`task.py:1168`）→ `combine_videos()`（`video.py:976`）+ `generate_video()`（`video.py:1645`） | 50-100 | `combined-*.mp4`、`final-*.mp4` |
| 7 | cross-post | `_schedule_cross_post()`（`task.py:1652`）异步，不阻塞成片返回 | — | `cross_post_state` |

**合成细节（可借鉴的工程约束）**：
- 素材按 `max_clip_duration × speed` 反推源时长再切片，保证变速下源时间线连续、无跳帧（`video.py:1017-1022`，注释写得很清楚）；
- 并发用线程池逐段编码，**每段独立临时文件**，避免共享路径（`video.py:1150-1160`）；
- 片段总长不足旁白时**循环素材补齐**（`video.py:1247-1257`），最终用 ffmpeg concat（`concat_video_clips_with_ffmpeg`，`video.py:626`）；
- 编码器存在性探测 + Codec 回退（`video.py:331-486`），避免「配置里写了硬件编码但机器没有」直接炸。
- 混音：`CompositeAudioClip([voice, bgm])`，BGM 走 `MultiplyVolume(bgm_volume)` + `AudioLoop` + `AudioFadeOut(3)`（`video.py:1985-1997`）；**BGM 失败只降级警告，不失败任务**（`video.py:1999-2004`）。

### 1.3 时间轴 / EDL / 模板

| 问题 | 事实 | 证据 |
|---|---|---|
| 有轨道式时间轴？ | **没有**。全仓无 track/clip/keyframe 模型 | `grep otio/EDL/edl` 在 `app/` 无命中 |
| 有 EDL/OTIO 导出？ | **没有** | 同上 |
| 有"时间轴"吗？ | 有**场景清单**：`episode.json` 的 `scenes[]`，这是最接近 EDL 的东西 | `docs/video-projects.md:24-60` |
| 场景清单字段 | `project_id` / `settings{width,height,fps,narration_volume,bgm_volume}` / `scenes[{id,footage,audio,narration,duration}]` / `bgm` | 同上 |
| 粒度 | 一个 scene = 一段成片画面 + 一段旁白，**没有轨、没有关键帧、没有转场字段** | `docs/video-projects.md:78-84`（自述：转场/overlay/词级字幕"not implemented"） |
| 模板 | 无"模板"体系；等价物是 `VideoParams` 的样式参数集（字幕位置/描边/背景/字体、转场模式枚举、画面比例） | `app/models/schema.py:104-177` |

**但 `video_project` 的增量渲染设计非常值得借**（见 §3）：
- `stage_graph()`（`app/services/video_project.py:172-244`）为每个 scene 生成 `audio → timing → scene` 三段 + `assembly → export` 两段，**每段一个内容指纹**（`_fingerprint([transform, ...])`）；
- 场景资产按 SHA-256 内容寻址快照（`_asset()`，`video_project.py:269-291`），原始文件后续被改**不会静默改变已提交 revision**；
- `revise/plan/render/status/compare/cancel/save-preset` 七个动词（`docs/video-projects.md:60-120`），`status` 报告"哪段被重建、哪段复用、哪个产物校验失败"；
- 输出 `scene_clips[]`（`scene_id/path/sha256`，按时间轴顺序）——**这就是可交付的单场景片段清单**，不用再切总片（`docs/video-projects.md:68-72`）。
- 变更影响面写成了表：改单场景素材 → 只重建该场景 + 组装 + 导出；改 BGM → 只重建 export（`docs/video-projects.md:92-101`）。

### 1.4 Provider 抽象（LLM / TTS / 素材 / BGM）

四层共用同一套「声明与实现分离」范式：**registry 只存元数据，不 import SDK、不发网络请求**。

| 层 | 规模 | 关键实现 |
|---|---|---|
| LLM | **62 个 provider 定义**（`app/providers/llm/definitions/*.py`）+ **5 个 adapter**（`openai/gemini/qwen/litellm/claude_code`） | `LLMProviderSpec`（`llm/spec.py:23-62`）：`adapter/default_model/default_base_url/requires_*/deprecated_models/extra_fields/service_endpoints`；调用仍由 `services/llm.py:103 _generate_response` 负责 |
| TTS | **15 个 provider**（`tts/registry.py`） | `TTSProviderSpec`（`provider_id/label/group/voice_prefix/required_fields/credential_fields/credential_env/model_*/speed_help`）；`resolve_fallback_credential()` 明确"专用→共享→环境变量"优先级且**类型错误不静默换源**（`registry.py` 末段）；`configured_tts_providers()` 只做本地就绪判断 |
| 素材 | **19 个 provider**，分 4 组：`stock_video`(pexels/pixabay/coverr/aigei)、`ai_video`(11)、`ai_image`(3)、`local` | `MaterialProviderSpec`（`material/registry.py:7-20`），`cli_supported` 区分 CLI 能力；`SUPPORTED_VIDEO_SOURCES` 由 registry 派生（`:33`） |
| BGM | 内置曲库 + 用户上传 + 3 个生成式音乐服务 | `bgm.py:74 should_use_bgm`、`bgm.py:327/341` 上传校验（ffmpeg 解码首段音频流验证）、`get_bgm_file`（`video.py:888`） |

**可复用的三个具体设计**：① 注册表内 `len(REGISTRY) != len(dict)` 直接 raise，防重复 id（`tts/registry.py` 末段、`material/registry.py:26-28`）；② `configured_*` 只判断"有没有填"，不冒充"连得上"；③ 凭据字段与 provider 能力分开声明，**不把 Key 写进 manifest**（`video_project.py:126-129`、`:295-303` 明确拒绝未知字段与凭据）。

### 1.5 任务队列 / 状态 / 持久化

| 机制 | 实现 | 证据 |
|---|---|---|
| 状态机 | 只有三态：`FAILED=-1 / COMPLETE=1 / PROCESSING=4`，外加 `progress` 与 `failed_stage` | `app/models/const.py:34-36`；`_mark_task_failed()`（`task.py:387`）写入 `failed_stage/error/error_key` |
| 队列 | `TaskManager` 内存队列：并发上限 + **排队上限**，先预占并发名额再起线程 | `app/controllers/manager/base_manager.py:46-110` |
| 跨进程队列 | `RedisManager`：Lua 脚本原子化 `RPUSH` + running-slot `ZSET` + owner `HASH`，含**租约续期**与**过期槽位回收** | `redis_manager.py:30-110`（脚本）、`:149-216`（调度/恢复） |
| 状态存储 | `BaseState` 抽象 → `MemoryState` / `RedisState`；Redis 用 Lua 做「持锁写入」 | `app/services/state.py:101/136/201`；`_WRITE_OWNED_TASK_SCRIPT`（`:38-60`） |
| 持久化 | 任务记录（hash）+ 任务目录 `storage/tasks/<task_id>/`（音频/字幕/成片）；项目级另有 `storage/projects/<id>/` | `utils.task_dir()`；`video_project.VideoProject.directory` |
| 恢复 | `recover_interrupted_cross_posts()`、`fail_tasks_of_expired_slots()`、`resume_queued_tasks()` | `task.py:1406`；`redis_manager.py:183/252` |
| 并发语义 | 单 revision 单写者（文件锁），不同 revision 可并行并共享不可变产物 | `video_project.py:76-114`（`_lock`）、`docs/video-projects.md:110-120` |

评价：这是「**生产者-消费者 + 租约 + 幂等产物**」的成熟写法；比我方目前"HTTP 请求内同步跑"更抗崩，但引入 Redis 会破坏我方零依赖约束——**借设计、不借依赖**。

### 1.6 Web / API / CLI

| 面 | 事实 |
|---|---|
| API | FastAPI，`/videos`、`/subtitle`、`/audio`（异步建任务），`/tasks`、`/tasks/{id}`、`DELETE /tasks/{id}`，`/bgm`(list/upload)、`/materials`(list/upload)、`/stream/{path}`(支持 Range)、`/download/{path}`；另有 `/scripts`、`/terms`、`/social-metadata`（`app/controllers/v1/video.py:214-620`、`llm.py:22-70`） |
| WebUI | Streamlit（`webui/Main.py` 802 行 + `features/`、`settings/`、`components/`） |
| CLI | 单命令 + 分组参数（script/materials/video/audio/subtitle/execution），`--stop-at` 截断流水线，`--batch-file` 支持 JSON 数组或 JSONL（≤100 任务、≤1 MiB），未知字段拒绝（`cli.py:245-310`、`:1141-1263`） |
| 桌面 | Tauri v2（`desktop/src-tauri/`），三平台构建脚本 `build-macos.sh / build-ubuntu.sh / build-windows.ps1` |

### 1.7 测试与部署（实跑）

| 项 | 事实 |
|---|---|
| 测试规模 | `test/` 下 **322 个 `test_*.py`**（其中 `test/services/` 305 个） |
| CI | `.github/workflows/ci.yml`：Py 3.11/3.13 矩阵 + **Redis service**；`compileall` → `ruff` → `pytest`（带 coverage 门禁）→ 装 ffmpeg 跑 13 个原生媒体用例 → 可选 TwelveLabs → 覆盖率报告；另有 **windows-smoke** 与 **Playwright WebUI 浏览器测试** job |
| 其他工作流 | `docker-ghcr.yml`（多架构镜像）、`security.yml` |
| 部署 | `Dockerfile` + 4 个 compose（cpu/gpu/release/claude）、`pyproject.toml` 可 `pip install mpt`、Tauri 桌面包 |
| **本轮实跑** | `uv sync --frozen`（Python 3.13.5，成功）后 `pytest test/services/test_task.py test_task_manager.py test_state.py test_bgm_final_fade.py` → **113 passed, 6 skipped, 59 subtests passed in 7.39s**（跳过项为未设 `MPT_TEST_REDIS_HOST` 的 Redis 用例、Windows 进程 API 用例、集成开关用例） |
| 未跑 | 全量 322 文件（含浏览器/重型媒体用例）；本报告不对全量绿灯做断言 |

### 1.8 与我方结合点预判

- **能补**：任务队列与阶段状态、字幕/配音生成链、BGM 管理、provider registry、场景清单与增量重渲染、交付片段清单。
- **不能补**：9 轨编辑面、KFN 属性关键帧、TRN 边界语义、revision 写回白名单——MPT 完全没有这些概念。
- **冲突**：MoviePy + Streamlit + faster-whisper + Redis 全是重依赖；我方是标准库 `ThreadingHTTPServer` + 原生 ES Module、零第三方依赖。

---

## 2. Explainer Video

### 2.1 元数据

由 GitHub API `/repos/doorlessai/explainer-video`（2026-12-17）：

| 项 | 值 |
|---|---|
| 描述 | 用纯 Three.js/Canvas 代码复刻 100+ 爆款 YouTube 3D/动画频道画风，$0 AI 生成成本；面向 Claude Code / Codex / Antigravity / Cursor 的 Skill |
| 主语言 | HTML（270 个 `.html`）；核心是 29 个 `.js` + 15 个 `.mjs` + 3 个 `.py` |
| License | **MIT**（`LICENSE`；`package.json:12` `"license": "MIT"`） |
| 活跃度 | **2,622★ / 381 forks / 45 commits / 2 contributors**；创建 **2026-12-06**，最近推送 2026-12-16T10:26Z（10 天新仓，增长快） |
| 版本 | `package.json` v4.0.0；依赖仅 `playwright-core ^1.50.0` + `three ^0.170.0` |
| 体量 | 218 MB；**132 套 style**（`styles/` 397 文件）+ `docs/` 340 文件（含静态站与多语 README） |

### 2.2 端到端流水线

它**不是**「主题→成片」的自动流水线，而是 **Agent 驱动的 5 步工作流**（`skills/explainer-video/SKILL.md:20-110`）：

| 步 | 动作 | 产物 |
|---|---|---|
| 1 | 选 style（132 套）+ 宽高比（16:9 / 9:16），解析 `$EXPLAINER_ROOT` | `styles/<id>/STYLE.md` + `demo/index.html` 作为质量基线 |
| 2 | 写"留存优先"旁白与分镜；**先跑 TTS 拿真实时长**再定场景时间戳 | `narration.txt` → `voice.wav` + `captions.json` + `.srt` |
| 3 | 写确定性场景 HTML：`window.seekTo(t)` 为纯函数，禁用 `Math.random`/`Date.now` | `<project>/index.html` |
| 4 | 强制双宽高比 `readcheck` QA（文本越界/碰撞/黑帧/冻结帧） | `passed: true/false` + issues |
| 5 | `build-film.mjs` 一键：TTS → 程序化 SFX/BGM → 侧链混音 → 无头 Chrome 抽帧 → ffmpeg 出 MP4 | `*.mp4` + `.srt` + `poster.webp` + 可选动图 WebP |

一键入口 `buildCompleteFilm()`（`core/build-film.mjs:21-128`）的编排顺序：**QA → 读 `window.EXPLAINER_META` → TTS → mix → render**，任一步失败即中止（`:34-39`）。

### 2.3 时间轴 / EDL / 模板

| 问题 | 事实 | 证据 |
|---|---|---|
| 轨道式时间轴 | **没有**。没有 track/clip/关键帧/拖拽，全仓无 timeline 数据结构 | `grep timeline` 仅命中函数名 `testCoreMotion` |
| EDL/OTIO | **没有** | `grep otio/EDL` 在 `core/` 无命中 |
| 它的"时间轴" | `ExplainerStage` 的 **meta 契约**：`{id,title,duration,fps,chapters[],captions[],events[],bg,narration,lang}` | `core/runtime/stage.js:30-39` |
| chapters | `[{title,start,end}]`，渲染成底部章节导轨 | `stage.js:512-560` |
| captions | `[{start,end,text}]`，画在安全区内，逐词/逐句 | `stage.js:458-510` |
| events | `[{t,sfx,gain,pan}]`，驱动 Foley 音效 | `stage.js:36`；`mix_master.py` docstring |
| 时间语义 | **帧号 = 时间**：`seekTo(f / fps)` 抽帧，`render-video.mjs:114-166` | `docs/ARCHITECTURE.md:14-24` |
| 模板 | **132 套 style**，每套 = `STYLE.md`（分镜表/配色/构图/来源）+ `style.json`（元数据）+ `demo/index.html`（可跑场景） | `styles/vox-halftone/` 三件套 |
| 双宽高比 | `ASPECT_PRESETS` 固化 1920×1080 / 1080×1920 与安全区 | `stage.js:10-13` |

这套模型的本质是「**一个场景一个 HTML，时间由函数决定**」，因此：**没有多轨叠加、没有跨场景剪辑、没有素材库铺轨**。它与我们的关系是"渲染与 QA 参考"，不是"编辑模型参考"。

### 2.4 音频（本轮最有价值的部分）

| 件 | 实现 | 证据 |
|---|---|---|
| TTS + 词级对齐 | `edge-tts` 的 `WordBoundary` 事件；按 ≤7 词聚合成 cue；输出 `.srt` + `captions.json`；edge 不可用时回退 macOS `say`（离线保证测试可跑） | `core/audio/tts_align.py:49-95`（`synthesize_edge_tts` / `group_words_to_cues`）、`:111`（`fallback_offline_tts`）、`:154`（`generate_voiceover`） |
| 程序化 SFX | **14 种**（whoosh/pop/click/keystroke/marker/riser/sub_drop/chime/radar_ping/paper_flip/data_tick/glitch/shutter/stamp），ADSR + panner，48 kHz 立体声 | `synth_audio.py:57`（`synth_sfx`）、`:281`（CLI 枚举） |
| 程序化 BGM | **6 种** bed（editorial_pulse/minimal_pad/cyber_grid/docu_drone/bento_warm/finance_drive），带低通避免与人声打架 | `synth_audio.py:204`（`synth_bgm`）、`:248` |
| 侧链 ducking | 人声包络（120 ms RMS + 220 ms attack/release）驱动 BGM 衰减 **−9 dB** | `mix_master.py:38-55`（`compute_ducking_envelope`） |
| 母带 | FFmpeg EBU R128 `loudnorm` → **−14 LUFS / −1.5 dBTP**（YouTube 标准） | `mix_master.py:110-146`、`:8` |
| 事件驱动 | `events-json` 里每个 `{t,sfx,gain,pan}` 在精确帧位置合成音效 | `mix_master.py:57-110` |

对我们是**直接可用的算法级参考**：我方 `A02_bgm.json` 已经声明了 `duck{target,depth_db}`（见 §3.3），但仓库里**没有任何代码读取它**（`git grep duck` 在 `recut/`、`web/js/` 无命中）——这正是缺口。

### 2.5 渲染 / QA / 导出

- **渲染**：Playwright 驱动本机 Chrome，逐帧 `seekTo(t)` 截图 → ffmpeg H.264；支持 9:16 与 16:9、可选动图 WebP 与封面（`render-video.mjs:14-200`）。
- **QA 门禁**（`readcheck.mjs`）：文本框越界（14 px 边距）、两两 IoU > 32% 判碰撞、像素方差过低判空白、相邻帧差分过低判冻结；结果 `{passed, aspects:{...issues}}`。
- **导出**：MP4 + SRT + poster + WebP；无 EDL/OTIO/剪映草稿。
- **浏览器发现**：`findChromeExecutable()` 枚举系统 Chrome/Chromium，可用 `CHROME_PATH` 覆盖（`browser.mjs:11-52`）。

### 2.6 Provider / 队列 / API

| 面 | 事实 |
|---|---|
| Provider | **没有 provider 抽象**。TTS 固定 edge-tts（+ macOS say 回退）；BGM/SFX 全部程序化合成；无 LLM 调用 |
| 任务队列 | **没有**。一次 `build-film` 同步跑完，无状态、无重试、无持久化 |
| API | 无 HTTP API；对外接口是 **MCP server**（`core/mcp/server.mjs` 320 行）：`open_explainer_studio` / `list_explainer_styles` / `get_style_spec` + `ui://` 资源 |
| CLI | `npx explainer-video <style|repo>`（`core/cli.mjs`，255 行）：`render`/预览/画廊；`repo-ingest.mjs` 把 GitHub 仓库/URL 解析成 `?payload=` 供 3D 发布模板使用 |

### 2.7 测试与部署（实跑）

| 项 | 事实 |
|---|---|
| 测试形态 | 自研脚本 `core/tests/run-all-tests.mjs`（441 行，**8 个阶段、17 处 pass() 断言**），无 pytest/vitest |
| 测试内容 | ①运动学/PRNG 确定性 ②132 style schema + 禁 `Math.random/Date.now` 审计 ③MCP JSON-RPC ④插件清单 ⑤程序化 SFX/离线 TTS/−14 LUFS 混音 ⑥**132 style 双宽高比无头 QA** ⑦画廊/README 死链 ⑧repo→video 与预告片 |
| CI | **无 `.github/`**；无 `requirements.txt` / `pyproject.toml`（Python 依赖靠文档口述） |
| 部署 | `npm` 包（`bin: explainer-video`）+ Claude/Codex/Cursor/Antigravity 插件清单；静态站 `docs/` 走 GitHub Pages |
| **本轮实跑** | `npm install`（node v22.23.4，成功）→ `EXPLAINER_PYTHON=… node core/tests/run-all-tests.mjs`：**阶段 1–5 全绿**（含 132 style 静态审计、MCP、程序化 SFX、离线 TTS + SRT、−14 LUFS 侧链混音）；**阶段 6 失败**：`page.waitForFunction` 12 s 超时（`macbook-3d-showcase`、`saas-spatial-tour`、`iphone-spatial-reel`、`spatial-command-k`，逐页直连可 `READY=true`，但 readcheck 走 `networkidle` + 12 s 硬超时，在此沙箱属临界抖动）；阶段 7–8 未执行 |
| 环境缺口（重要） | 音频脚本 `import numpy/scipy`、WebP 转换 `import PIL`，但仓库**没有声明任何 Python 依赖**。在干净机器上阶段 5 直接 `ModuleNotFoundError`——我手动装了 numpy/scipy/pillow 才通过 |

### 2.8 判断

- **借**：`tts_align` 的词边界→cue 聚合策略、`mix_master` 的 ducking 包络与响度目标、`readcheck` 的 QA 判据、`events[{t,sfx,gain,pan}]` 的事件化音效模型。
- **不借**：Three.js/Canvas 场景栈、Playwright 抽帧、132 套 style 代码、MCP Studio 作为界面。
- **风险**：它是 10 天新仓、2 名贡献者、无 CI；把它的代码当"依赖"不稳妥，只当"算法参考"。

---

## 3. 结合矩阵

图例：**A=可直接借鉴**（MIT，代码或字段可复用，保留版权声明）；**B=需改造**（思路/字段可用，但结构或依赖必须改）；**C=不适用**。落点写我方模块与字段。

### 3.1 可直接借鉴（A）

| 来源 | 具体件 | 落到我方模块 | 落到字段/流程节点 | 为什么零冲突 |
|---|---|---|---|---|
| MPT | `video_project.stage_graph()` 内容指纹 + 依赖选择（`video_project.py:172-244`） | 新增 `recut/derive.py`（铺轨派生层） | 以 `unit_id`/`event_id` 为 stage key：`u001:trim → u001:render`、`assembly → export`；指纹含 `fps/源sha256/算子参数` | 纯标准库实现，不引入 MoviePy |
| MPT | revision 快照 + `compare(old,new)` + 产物校验（`video_project.py:269-291`、doc:86-108） | `recut/store.py` 扩展 | 现有 `revision sha256[:16]` + `.bak` + `.edit_log.jsonl` 之上，加 `assets/<sha256>` 与 `revisions/<rev>/spec.json` | 与我方写回协议同构 |
| MPT | 任务状态 `FAILED/COMPLETE/PROCESSING` + `progress` + `failed_stage`（`const.py:34-36`、`task.py:387`） | 新增 `recut/tasks.py` + `console_server.py` | `GET /api/tasks`、`GET /api/tasks/{id}`、`POST /api/tasks`；任务记录字段 `task_id/state/progress/stage/error` | JSON 文件落盘即可 |
| MPT | `stop_at` 阶段截断（`task.py:1977-2118`） | 任务 API | `scope ∈ {tts, subtitle, bgm, compile, deliver}`，每段独立可重跑 | 与我方 pipeline 节点天然对齐 |
| MPT | registry 范式：spec dataclass、id 唯一 raise、readiness 不冒充连通（`tts/registry.py`、`material/registry.py`） | 新增 `recut/providers.py` | TTS/素材/BGM 三类 spec：`provider_id/label/group/required_fields/credential_env/capability` | 纯数据，无 SDK |
| MPT | 字幕 provider 策略：edge 失败**不擅自**回落 Whisper（`task.py:812-830` 注释与分支） | A01 配音/字幕节点 | `subtitle_provider ∈ {tts-boundary, whisper, manual}`；失败保持无字幕并记录原因 | 防"静默下载数 GB 模型" |
| EV | 词级 TTS → cue 聚合（≤7 词）+ `.srt` + `captions.json`（`tts_align.py:71-95`） | A01 事件扩展 + 新增 `recut/subtitle.py` | `A01.events[].words[]`（可选）→ 派生成 `SUB` 轨 `{start,end,text}`；输出 `subtitle.srt` | 纯 Python 字符串/时间运算 |
| EV | 侧链 ducking 包络（120 ms RMS，220 ms attack/release，−9 dB）（`mix_master.py:38-55`） | 新增 `recut/bgm_mix.py` | 读 `A02.events[].duck{target,depth_db}`，按 `A01` 音轨包络压 BGM | 算法可重写为纯 Python/`audioop`；或用 ffmpeg `sidechaincompress` |
| EV | 母带目标 −14 LUFS / −1.5 dBTP（`mix_master.py:110-146`） | `recut/bgm_mix.py` 输出段 | 混音产物 + `loudness` 报告（`integrated_lufs/true_peak`） | 调 ffmpeg `loudnorm`（我方已依赖 ffmpeg 出片） |
| EV | 事件化音效 `{t,sfx,gain,pan}`（`stage.js:36`、`mix_master.py:57`） | A04 卡点音效 | `A04.events[]` 增加 `gain/pan`；`sfx` 枚举对齐 14 种程序化音色 | 字段级兼容，不影响现有 6 文件 |
| EV | QA 判据：文本越界 14 px / 两两 IoU > 32% / 像素方差 / 帧差分（`readcheck.mjs`） | 交付前门禁（S8） | 输出 `qa_report.json{passed,issues[]}`；子项 `text_out_of_safe/collision/blank/frozen` | 用 ffmpeg 抽关键帧 + Pillow 之外可用纯 Python PNG 统计；建议允许 ffmpeg |
| EV | 双宽高比安全区常量（`stage.js:10-13`） | 导出预设 | `export_presets{16:9:{1920,1080,safe}, 9:16:{1080,1920,safe}}` | 纯常量 |

### 3.2 需改造（B）

| 来源 | 件 | 改造点 | 落点 | 风险 |
|---|---|---|---|---|
| MPT | `episode.json` 场景清单（scene = footage + audio） | 我方粒度是 **unit（镜头）** 而非 scene；需 `unit_id ↔ scene_id` 双向映射，并把 B4 的 KFN/TRN/FX/FLT 作为**独立派生 stage**而不是塞进 scene | `recut/derive.py` + `recut/schema.py` | 映射错位 → 增量重建失效或错重建 |
| MPT | `video_project` 的"改 BGM 只重建 export" | 我方 BGM 在 A02 与画面无依赖，可照搬；但**TRN 跨 unit 边界**导致相邻 unit 也必须重建 | `derive.plan()` 的失效传播 | 传播过宽 → 重建过多；过窄 → 成片不一致 |
| MPT | MoviePy 字幕烧录（`video.py:1339-1645` 的 `wrap_text`/TextClip/圆角背景） | 我方不打字幕进画面（交片方/剪映负责）；只把**样式参数**映射为导出侧 `ass/srt` 样式表 | `recut/subtitle.py` 的 `style_from_params()` | 字体度量差异 → 换行位置不同 |
| MPT | Redis 租约队列（`redis_manager.py:30-110`） | 只借"预占名额 + 超时回收 + 持有者校验"语义，落成 `tasks.py` 的 `threading.Lock + deadline`；**不引入 Redis** | `recut/tasks.py` | 单进程重启丢在跑任务；用落盘 `running.json` + 启动扫描缓解 |
| MPT | provider fallback 凭据优先级 | 我方 provider 是**本地引擎**（Tela）为主，需要"本地优先、云为可选"的 capability 标记，而非其"云优先" | `recut/providers.py` | 误把云 provider 当默认 → 产生费用 |
| EV | `build-film` 的"先 TTS 定长再排场景" | 我方镜头时长由 V01 `dur` 决定，TTS 只能"适配"不能"定长"；改成 **A01 超长告警 + 可选 `atempo` 适配**（原版已有 `s7_atempo` 节点） | A01 节点 + `s7_atempo` 对接 | 变速过度导致音质/口型问题 |
| EV | `readcheck` 的浏览器内文本注册（`st.drawText` 自动登记包围盒） | 我方无 Canvas 场景；改成"**导出后**从成片抽帧 + 依据 A01/SUB 时间轴估算文本区域"，精度低于原版 | S8 门禁 | 误报；建议先只做"黑帧/冻结帧/静音"三项硬指标 |
| EV | 132 套 style 的目录结构（`STYLE.md` + `style.json` + `demo/`） | 只借**模板目录规范**（分镜表/配色/来源/许可），不借实现；用于我方"漫剧二创模板库"的元数据化 | `presets/`（已 gitignore，本地） | 版权：style 内嵌地图/图片是 CC BY 4.0 等第三方素材，复制必须署名 |

### 3.3 不适用（C）

| 件 | 原因 |
|---|---|
| Streamlit WebUI（`webui/`）、Tauri 桌面（`desktop/`） | 与我方单页原生前端 + 本地 `ThreadingHTTPServer` 定位重复且更重 |
| Pexels / Pixabay / Coverr / AI 生视频 provider（19 个素材源） | 我方素材来自**本地镜头库（lens）**，不做在线素材检索；引入还会带来 Key 与费用 |
| 跨平台发布 `upload_post`（YouTube/TikTok） | 我方交付边界是"出片 + 清单"，不含发布 |
| faster-whisper / Redis / MoviePy / LiteLLM 依赖 | 破坏"零第三方依赖、可打包 exe"约束 |
| Remotion / Three.js / Playwright 抽帧（EV 全套渲染） | 需 Node 22 + npm 依赖树 + 无头 Chromium，与打包形态冲突 |
| EV 的 MCP Studio UI / 132 style 场景代码 | 与我方 9 轨控制台不是同一问题；场景代码体量大、审查成本高 |
| EV 的 Agent-skill 工作流（SKILL.md 驱动） | 我方是确定性流水线（41 节点 `runner.compute()`），不引入"Agent 即编排器" |

### 3.4 补哪一层：逐项对照我方缺口

| 我方缺口 | 现状证据 | 谁补 | 补法（字段/节点级） |
|---|---|---|---|
| **配音** | `A01_narration.json` 只有 `event_id/at/offset_s/dur/text`，无音色/语速/词级时间 | MPT（provider registry）+ EV（对齐） | `A01.events[]` 增 `voice_id/rate/words[]`；新增 TTS 节点 `tts_synth → tts_align`；失败策略照 MPT（不静默换源） |
| **字幕** | 6 文件里**没有 SUB 轨**（`store.py:8-15`）；原版十轨有 `SUB_字幕轨`（`s9_compile.py:392-393`） | 两者都补 | 新增第 7 文件 `SUB_subtitles.json`（或放 `A01` 派生）；由 `A01.words[]` 聚合 cue（EV ≤7 词），输出 `.srt` |
| **BGM** | `A02` 有 `in_s/out_s/gain/fade/duck{depth_db}`，但**无任何混音实现**（`git grep duck` 在 `recut/`、`web/js/` 零命中） | EV（算法）+ MPT（管理） | 新增 `recut/bgm_mix.py`：读 A02 + A01 → ducking 包络 → ffmpeg `loudnorm`；`A02` 增 `loudness_target` |
| **铺轨** | 9 轨只读展示（`timeline.py:31-42`），无"把 6 文件铺成可渲染时间线"的实现 | MPT（stage_graph） | `recut/derive.py`：`units/events → 每段 clips → assembly`；指纹增量 |
| **交付** | `console_server.py` 只有 10 GET + 5 POST（`:292-309`），无导出/清单接口 | MPT（scene_clips + status） | `POST /api/tasks {scope:compile|deliver}`；产物 `clips/<unit>.mp4` + `manifest.json{unit_id,path,sha256}` + `qa_report.json` |
| **任务队列** | 所有 API 同步返回；无任务概念 | MPT | `recut/tasks.py` + `GET/POST /api/tasks`；状态 `-1/1/4` + `progress` + `failed_stage` |
| **provider 层** | `tela_bridge.py/tela_process.py` 直接拼 CLI 参数，无注册表 | MPT | `recut/providers.py`：`TTS/ASR/Compile` 三类 spec；`tela` 作为 `compile` 的默认 provider |

### 3.5 License 与技术栈冲突

| 冲突项 | 对象 | 判定 | 处理 |
|---|---|---|---|
| License | MPT **MIT**；EV **MIT** | **无 copyleft 冲突**（对比 OpenMontage 的 AGPL-3.0） | 可复用代码，但保留 `LICENSE`/版权头，并在 `docs/BORROWED.md` 登记来源与文件 |
| 内置素材授权 | MPT `resource/songs/`（29 个 mp3）、`resource/fonts/`（ttc/ttf） | **需单独确认**：仓库 MIT 不等于素材可商用 | 不复制音频/字体；只借代码与结构 |
| 第三方数据署名 | EV 的 `STYLE.md` 引用 EOxCloudless（CC BY 4.0）、Mapzen Terrain 等 | **复制内容必须署名** | 不复制 style 资源；只借目录规范 |
| 技术栈 | MPT 的重依赖（MoviePy/Streamlit/faster-whisper/Redis/LiteLLM） | **冲突** | 只重写其纯逻辑（状态机、指纹、registry），不装包 |
| 技术栈 | EV 的 Node/Three/Playwright | **冲突** | 只重写算法（ducking、cue 聚合、QA 判据） |
| 事实风险 | EV 仓库创建仅 10 天、2 贡献者、无 CI、无依赖声明 | **稳定性风险** | 视为算法参考，不 pin 依赖、不 vendor |

---

## 4. 结合方案（按优先级，3–5 条可落地改造）

> 全部只设计、不改代码。每条给出：改哪个模块、输入/输出、依赖、风险、验收。

### P0 · 任务队列与交付状态（补"任务队列 + 交付"）

- **改哪里**：新增 `manju-recut-console/recut/tasks.py`；`console_server.py` 增 3 条路由（`GET /api/tasks`、`GET /api/tasks/{id}`、`POST /api/tasks`）。
- **输入**：`{project_id, scope ∈ {tts, subtitle, bgm, compile, deliver}, params}`；复用现有 `config.json` 与项目目录。
- **输出**：`data/<project>/tasks/<task_id>.json`（`state/progress/stage/started_at/finished_at/error/artifacts[]`）+ 产物路径；`GET` 返回快照，**不返回绝对路径以外的环境信息**。
- **依赖**：仅标准库（`threading`、`json`、`uuid`、`time`）；不引入 Redis。
- **实现要点（照 MPT）**：并发名额先预占再起线程（`base_manager.py:60-90`）；失败写 `failed_stage`（`task.py:387`）；`stop_at` 等价物是 `scope`；超时回收用 `deadline` + 启动扫描。
- **风险**：进程重启丢内存态 → 落盘 + 启动时把 `running` 标 `failed(stage=interrupted)`；并发写同一项目 → 复用现有 `.project.lock` 思路（`video_project.py:76-114`）。
- **验收**：`POST /api/tasks {scope:compile}` 后 3 秒内 `GET /api/tasks/{id}` 可见 `progress` 递增；杀进程重启后该任务变 `failed` 而非永久 `running`。

### P1 · BGM 侧链与母带（补"BGM"，把 `duck` 从声明变实现）

- **改哪里**：新增 `recut/bgm_mix.py`；`A02` 只读，不改 schema。
- **输入**：`timeline/A02_bgm.json`（`in_s/out_s/t0/dur/gain/fade_in_s/fade_out_s/duck{target,depth_db}`）+ `A01` 配音音轨（或 `audio.mp3`）。
- **输出**：`mix/bgm_mix.wav`（48 kHz 立体声）+ `mix/loudness.json{integrated_lufs,true_peak}`；旁白缺失时只做 BGM 铺底。
- **依赖**：ffmpeg（`sidechaincompress` + `loudnorm`）；若坚持零外部工具，退化路径 = 纯 Python 包络 + 线性增益（无响度归一）。
- **实现要点（照 EV）**：120 ms RMS 检测 + 220 ms attack/release，默认 −9 dB，`depth_db` 覆盖默认；目标 −14 LUFS / −1.5 dBTP。
- **风险**：ffmpeg 版本差异导致 `loudnorm` 两遍/一遍结果不同 → 固定 `-pass` 方案并在 `loudness.json` 记录 ffmpeg 版本；`in_s/out_s` 越界 → 复用现有 `_bgm_bounds`（`edit.py:446`）夹取。
- **验收**：给定 demo 的 `A02`（`duck.depth_db=-10/-12`），输出 BGM 在人声段能量下降 8–12 dB，且整体 `integrated_lufs ∈ [-15,-13]`。

### P2 · 配音→字幕→SRT（补"配音 + 字幕"）

- **改哪里**：`A01` 事件扩展（新增可选 `voice_id/rate/words[]`）；新增 `recut/subtitle.py`（cue 聚合 + SRT 写出 + 样式映射）；对应节点接在原版 `s7_tts → s7_measure` 之后。
- **输入**：`A01.events[].text` + TTS 返回的时间边界（词级优先，句级退化）+ 字幕样式参数。
- **输出**：`timeline/SUB_subtitles.json`（`{track:"SUB", events:[{start,end,text,unit_id,sentence_idx}]}`）+ `subtitle.srt`。
- **依赖**：若用 edge-tts 则有网络依赖；我方主路径应是**本地 TTS 拿不到词边界** → 按标点/字数估算并按 `dur` 缩放（EV 的 `group_words_to_cues` 思路可直接借用）。
- **风险**：估算时间轴与实际语音漂移 → 用 `A01.dur` 强制对齐到事件窗口，并在 `words[]` 标注 `source: estimated|boundary`；字幕越界 → 走 P4 门禁。
- **验收**：demo 5 条 A01 事件生成 5 组 SRT，末条 `end ≤ A01` 事件结束时间；`SUB` 与 `A01` 事件一一对应。

### P3 · 铺轨派生 + 增量重建 + 片段清单（补"铺轨 + 交付"）

- **改哪里**：新增 `recut/derive.py`；`timeline.py` 的只读聚合不动（保持看板真源）。
- **输入**：`V01_cuts.json` + `B4_events.json`（kfn/trn/fx/flt）+ `A01/A02/A03/A04` + lens 源文件。
- **输出**：`derive/<revision>/clips/<unit_id>.mp4` + `manifest.json{revision, stages:[{key,fingerprint,deps,artifact,sha256}], clips:[{unit_id,path,sha256,t0,dur}]}`。
- **依赖**：ffmpeg；指纹用 `hashlib.sha256`（与现有 `revision_of()` 同源，`edit.py:112`）。
- **实现要点（照 MPT）**：stage key 用 `unit_id`/`event_id`；BGM 只影响 `export`；TRN 影响相邻两 unit 的 `render`；FFmpeg 版本进指纹（`video_project.py:158-169`）。
- **风险**：指纹口径一变就全量重建 → 指纹里**只放稳定量**（fps、源 sha256、影响该段的算子参数），不放 mtime；跨平台文件锁 → 用现有 lock 语义（Windows `msvcrt` / POSIX `fcntl`），失败即降级为串行。
- **验收**：改 1 个 unit 的 `src_in_s` → `plan` 只列该 unit + assembly + export 三段；改 `A02.gain` → 只列 export。

### P4 · 交付 QA 门禁（补"交付"质量门）

- **改哪里**：`tools/s8_audit.py` 增子命令（或新增 `tools/qa_gate.py`），在 `deliver` 任务末尾调用。
- **输入**：成片 + `SUB`/`A01` 时间轴 + `export_presets` 安全区。
- **输出**：`qa_report.json{passed, checks:{black_frames, frozen_frames, silence, subtitle_out_of_safe, subtitle_collision}}`。
- **依赖**：ffmpeg（`blackdetect`/`freezedetect`/`silencedetect`）+ 纯 Python 时间轴区间重叠判定。
- **实现要点（照 EV 判据，降级实现）**：EV 靠 Canvas 注册文本包围盒；我方无该上下文，**优先做三项硬指标**（黑帧/冻结/静音），字幕项先只做"时间重叠/超窗"而非像素级越界。
- **风险**：误报导致交付被拦 → 门禁默认 `warn`，`--strict` 才 `fail`；大文件耗时 → 只抽检关键帧。
- **验收**：给定 demo 成片跑出 `passed:true`；人为插入 2 秒静音后 `silence` 项命中且 `passed:false`（strict）。

**优先级理由**：P0 是一切自动化的底座；P1/P2 是我方 6 文件里"声明了但没实现"的两个洞（`duck`、`SUB` 缺失）；P3 才谈铺轨与增量；P4 是交付前的最后一道闸。**不建议**先做 P3——没有 P0 的任务与 P1/P2 的音频字幕，铺轨出来仍是无声片。

---

## 5. 信息缺口（诚实声明）

1. **未跑全量测试**：MPT 只跑 4 个文件（113 passed / 6 skipped），EV 只跑到阶段 6；两家的浏览器/重型媒体用例均未完成。
2. **EV 阶段 6 失败原因未完全归因**：逐页直连 `READY=true`，但 `runReadcheck` 的 `networkidle + 12 s` 硬超时在本沙箱临界；不能据此判定 132 套 style 有缺陷。同样，EV **未声明 Python 依赖**（`numpy/scipy/PIL`），干净机器上音频与 WebP 步骤会直接失败，这属仓库事实而非环境问题。
3. **MPT 的 `video_project` 与主流水线是两套东西**：`video_project` 只处理"已备好的本地素材"，不做 TTS/素材检索（`docs/video-projects.md:78-84` 自述）。本报告把它作为"增量渲染/片段清单"的参考，不把它当端到端替代。
4. **MPT 内置 BGM/字体授权未核**：`resource/songs/` 与 `resource/fonts/` 的具体许可未逐文件确认；方案中一律不复制。
5. **我方 `duck` 未实现是推断+证据混合**：`git grep duck` 在 `recut/`、`web/js/` 零命中，且 `recut/` 无混音模块；但 `third_party/` 与 `tools/` 未逐行审，若已有实现需以代码为准。
6. **原版十轨与 6 文件契约缺口未在本轮复核字段级差异**（上一轮 `docs/OPENMONTAGE_EVALUATION.md` §2.3 已列），本轮只引用不作新结论。

---

## 6. 证据索引

**MoneyPrinterTurbo**（`/tmp/mpt`，`git clone --depth 1`，2026-12-17）
- License：`LICENSE:1-2`、`pyproject.toml:14`
- 流水线：`app/services/task.py:1708-2221`、`:488/509/680/778/852/1168`；`app/services/video.py:976-1336`（拼接）、`:1645-2032`（混音/字幕）
- 状态：`app/models/const.py:34-36`；`app/services/task.py:387`
- 队列：`app/controllers/manager/base_manager.py:46-110`；`app/controllers/manager/redis_manager.py:30-110/149-216`；`app/services/state.py:101/136/201`
- Provider：`app/providers/llm/spec.py:23-62`（62 定义 / 5 adapter）；`app/providers/tts/registry.py`（15 个）；`app/providers/material/registry.py:7-33`（19 个）
- 项目/增量：`app/services/video_project.py:110-291`；`docs/video-projects.md:24-130`
- API/CLI：`app/controllers/v1/video.py:214-620`；`cli.py:245-310/1141-1263`
- 测试/部署：`.github/workflows/ci.yml`；`test/` 322 个 `test_*.py`；`Dockerfile`；`desktop/src-tauri/`
- 实跑：`pytest test/services/{test_task,test_task_manager,test_state,test_bgm_final_fade}.py` → 113 passed / 6 skipped

**Explainer Video**（`/tmp/ev`，`git clone --depth 1`，2026-12-17）
- License：`LICENSE`、`package.json:12`
- 时间契约：`core/runtime/stage.js:10-39/458-560`；`docs/ARCHITECTURE.md:14-24`
- 音频：`core/audio/tts_align.py:49-95/111/154`；`core/audio/synth_audio.py:57/191-266/281`；`core/audio/mix_master.py:38-55/110-146`
- 渲染/QA：`core/render/render-video.mjs:14-200`；`core/render/readcheck.mjs:30-110`；`core/render/browser.mjs:11-52`
- 编排/CLI：`core/build-film.mjs:21-128`；`core/cli.mjs`；`core/mcp/server.mjs`；`core/repo-ingest.mjs:1-45`
- 工作流：`skills/explainer-video/SKILL.md:20-110`；`core/tests/run-all-tests.mjs:39-280`
- 实跑：阶段 1–5 绿；阶段 6 在 `waitForFunction` 12 s 超时（4 个 style 被点名）

**我方 / 原版**
- 9 轨：`origin/feature/manju-recut-console:manju-recut-console/recut/timeline.py:31-42`
- 6 文件契约：`…/recut/store.py:8-15`
- 编辑算子：`…/recut/edit.py:209/268/321/346/359/527`；协议 `…/docs/EDIT_PROTOCOL.md` §2–§5
- API：`…/console_server.py:292-309`
- 原版 41 节点：`/tmp/manju/.trae/skills/manju-recut/scripts/pipeline_manifest.py:118`
- 原版十轨：`…/s9_compile.py:388-414`；V01 事件字段 `:171-180`；A01 `:185-194`
- A02 声明 vs 实现：`data/demo/timeline/A02_bgm.json`（`duck.depth_db`）↔ `recut/` 无 `duck` 引用
