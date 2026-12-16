# Voicebox 配音能力评估与融合方案

> 评估日期：2026-12-17
> 对象：`https://github.com/jamiepine/voicebox`（`main` @ `3448b18`，v0.7.3）
> 对照：Tela-H3-Studio `feature/manju-recut-console`（`83cf307`）下 `manju-recut-console/`；原版二创管线 `98jinshanshan/manju-recut`（`e1f38c5`）
> 方法：GitHub API 元数据 + `git clone --depth 1` 读源码 + 在 `/tmp/vbpy` 装 CPU 版依赖实跑测试。**未改任何代码、未提交**；外部仓库仅在 `/tmp/vb` 取证。
> 结论先行：**以「调用用户本机的 Voicebox HTTP 服务」为主，少量纯逻辑重写借鉴，不 vendor、不打包它的二进制。**

---

## 0. 判定速览

| 融合方式 | 判定 | 范围 |
|---|---|---|
| **直接复用代码** | **仅少量纯函数可读后重写**（不建议原样复制） | `dub/timing.py` 的槽位/预算/语速校准、`store.fingerprint`、`transcript.to_srt`、`dub/fit.py` 的静音修剪与停顿压缩策略 |
| **作为外部服务调用** | **主路径** | `POST /v1/audio/speech`（TTS，含 `speed`）、`POST /v1/audio/transcriptions`（`srt/vtt/verbose_json` + 词级时间）、`POST /dub/projects`（整片配音） |
| **只借设计** | **次路径** | 三协议后端抽象、能力声明 + 显式拒绝、voice profile 三段式、line→take→fit→mix→export 流水线、take 指纹失效、分块 + 交叉淡化 |
| **不适用** | 明确排除 | Tauri 前端、SQLite/SQLAlchemy、torch/MLX 运行栈、Stories 多轨编辑器、把 MCP 作为主接口 |

一句话：**Voicebox 是「配音能力供应商」，不是「配音数据模型」**。它的 profile / generation 模型适合当外部服务，不适合替换我方 A01；它的 dub 时序算法值得抄思路。

---

## 1. 事实核验

### 1.1 元数据

GitHub API `/repos/jamiepine/voicebox`（2026-12-17 抓取）：

| 项 | 值 |
|---|---|
| 描述 | The open-source AI voice studio. Clone, dictate, create. |
| 官网 | `https://voicebox.sh` |
| 主语言 | Python（后端）+ TypeScript/React（Tauri 前端） |
| **代码 License** | **MIT**（`LICENSE:1-3`） |
| 活跃度 | **63,025★ / 8,011 forks / 1,212 commits / 118 contributors**；创建 2026-01-25，最近推送 2026-12-16T05:30Z |
| 版本/发布 | `v0.7.3`（2026-12-11），Release 持续 5 个版本（0.6.1 → 0.7.3，两周内） |
| 规模 | 68 MB 源码；521 open issues |
| 默认分支 | `main`，未归档 |

### 1.2 本地还是云

**纯本地**，且明确反云：

> "No cloud fallback, no bring-your-own-API-key. Local is the product."（`docs/content/docs/overview/introduction.mdx`）

- 推理跑本机 GPU/CPU（PyTorch）或 Apple Silicon（MLX）；
- 无 API Key，`Authorization` 头"accepted and ignored"（`backend/services/capabilities.py` 的 `auth.mode = "none"`）；
- 模型权重按需从 HuggingFace 下载并缓存，可完全离线运行（`backend/utils/hf_offline_patch.py:81 force_offline_if_cached`）。

### 1.3 License：代码 MIT，但**发行二进制是 GPL-3.0**

这是本轮最容易踩的坑，仓库自己写得很清楚：

| 层 | 许可 | 证据 |
|---|---|---|
| 源码 | **MIT** | `LICENSE:1-3` |
| **官方安装包/服务端归档** | **GPL-3.0** | `legal/SOURCE_OFFER.md`："installers and server archives ... bundle GPL-3.0 components, so those binaries are distributed under the GNU General Public License, version 3" |
| 随包 GPL 组件 | pedalboard 0.9.20、espeak-ng 1.52.0、piper_phonemize、phonemizer-fork、pykakasi | `legal/SOURCE_OFFER.md`、`legal/gpl-source-pins.env` |
| 附带的 ffmpeg/ffprobe | LGPL 独立可执行文件 | `legal/SOURCE_OFFER.md` |

对我方的含义：
- **只调 HTTP**（用户自己装 Voicebox）→ 不构成分发，**无传染**；
- **把它的二进制打进我们的包** → 整个分发物按 **GPL-3.0** 走，与"闭源分发界面层"冲突；
- 从源码 `pip install` 自建 → 取决于是否把 GPL 组件一起分发；只装 `backend/requirements.txt` 也会拉入 `piper_phonemize`、`pykakasi`（GPL）。

### 1.4 模型与权重 License

权重与代码分开授权，仓库内置了机器可读的能力表（`backend/backends/__init__.py:127-139`，`licence_allows_commercial_use()`）：

| 引擎 | 模型（HF） | 权重 License | 商用 | 语言数 | 下载体积 |
|---|---|---|---|---|---|
| Qwen3-TTS Base 1.7B / 0.6B | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` 等 | **Apache-2.0** | ✅ | 10（含 zh/en） | 3.5 GB / 1.2 GB |
| Qwen CustomVoice 1.7B / 0.6B | `Qwen3-TTS-…-CustomVoice` | **Apache-2.0** | ✅ | 10（含 zh/en） | 3.5 GB / 1.2 GB |
| Qwen VoiceDesign 1.7B | `Qwen3-TTS-…-VoiceDesign` | **Apache-2.0** | ✅ | 10（含 zh/en） | 3.5 GB |
| Chatterbox Multilingual | `ResembleAI/chatterbox` | **MIT** | ✅ | **23（含 zh/en）** | 3.2 GB（MLX 3.0 GB + 0.47 GB tokenizer） |
| Chatterbox Turbo | `ResembleAI/chatterbox-turbo` | **MIT** | ✅ | 1（en） | 1.5 GB |
| TADA 1B / 3B-ML | `HumeAI/tada-1b` / `tada-3b-ml` | **Llama-3.2 社区许可** | ✅（有条件） | 1 / 10（3B 含 zh） | 4 GB / 8 GB |
| Kokoro 82M | `hexgrad/Kokoro-82M` | **Apache-2.0** | ✅ | 8-9（含 zh） | 350 MB |
| LuxTTS | `YatharthS/LuxTTS` | **Apache-2.0** | ✅ | 1（**仅 en**） | 300 MB |
| OmniVoice | `k2-fsa/OmniVoice` | **CC-BY-NC** | ❌ **非商用** | 24（含 zh） | 3.3 GB |
| ZONOS3-Mini（实验） | `Zyphra/ZONOS3-Mini-hf` | **Apache-2.0** | ✅ | 22（含 zh） | 2.25 GB |
| Whisper base→large-v3 / turbo | `openai/whisper-*` | Apache-2.0 / turbo MIT | ✅ | 多语 | 150 MB – 3 GB |
| Parakeet TDT 0.6B v3 | `nvidia/parakeet-…`（MLX/ONNX 重打包） | **CC-BY-4.0** | ✅ | 25 欧洲语（**无中文**） | 2.4 GB / 670 MB |

关键点：
- **中文可用**：Qwen3-TTS、Chatterbox、Kokoro、TADA-3B、OmniVoice、Zonos3 都声明 `zh`；
- **中文不可用**：LuxTTS、Chatterbox Turbo（英文标签引擎）、Parakeet（STT 无中文）；
- **非商用红线**：OmniVoice 权重 CC-BY-NC，仓库自己在 UI 标 "non-commercial" 且"never make this engine a default"（`backends/__init__.py:606-614`）；
- **TADA 是 Llama-3.2 社区许可**：商用需遵守其条款（含可接受使用政策）。

### 1.5 中英支持与语言枚举

- HTTP 层允许 24 个语言码（`backend/models.py:103-105` 的 `pattern` 含 `zh|en|ja|ko|…`）；
- 但**引擎级再校验**：`check_generation_controls()` 会在语言不在该引擎 `languages` 列表时**直接报错并列出可选值**（`backend/services/engine_capabilities.py:130-140`）；
- 中文预设音色：Kokoro 有 Xiaobei/Xiaoni/Xiaoxiao/Xiaoyi，Qwen CustomVoice 有 Vivian/Serena/Uncle Fu/Dylan/Eric（`docs/.../preset-voices.mdx:103-134`）。

### 1.6 GPU / CPU 需求

| 平台 | 后端 | 证据 |
|---|---|---|
| macOS Apple Silicon | MLX/Metal（比 PyTorch 快 4-5×） | `docs/.../gpu-acceleration.mdx` 后端矩阵 |
| Windows + NVIDIA | PyTorch CUDA（cu128） | 同上；CUDA 运行时单独 4 GB 下载 |
| Linux + NVIDIA | PyTorch CUDA | 同上 |
| Linux + AMD | PyTorch ROCm | 同上 |
| 任意无 GPU | PyTorch CPU（**5-50× 更慢**） | 同上 |

显存/内存参考（官方文档）：

| 引擎 | 显存 | 速度 |
|---|---|---|
| Kokoro 82M | **~150 MB**（可纯 CPU） | CPU 实时 |
| LuxTTS | ~1 GB | **CPU 150× 实时** |
| Qwen3-TTS 1.7B / 0.6B | **~3.5 GB / ~1.2 GB** | GPU 推荐；CPU 5-10× 慢 |
| Chatterbox / TADA / OmniVoice | 3-8 GB 量级 | GPU 推荐 |
| 一般建议 | **8 GB+ VRAM** 更稳；最低 6 GB | `docs/.../remote-mode.mdx:157`、`troubleshooting.mdx:219` |

CPU 回退开关：`VOICEBOX_FORCE_CPU=1`（`backend/backends/base.py:110-114`），并且启动时做 GPU 自检，失败自动落 CPU 而不是崩溃（`gpu-acceleration.mdx:161`）。

### 1.7 代码结构（与我方相关的部分）

```
backend/
  backends/         # TTS/STT/LLM 三协议 + 11 个 TTS 引擎 + 2 个 STT
  routes/           # speak/generate/dub/stories/profiles/openai_compat/tasks/…
  services/         # task_queue(串行) / generation / voices / profiles / dub/*
  database/         # SQLAlchemy + SQLite（profiles/samples/generations/stories）
  mcp_server/       # MCP 工具（speak/transcribe/dub_*）
app/                # Tauri + React 前端（不适用）
docker-compose.yml  # 默认 CPU，端口 17493
```

---

## 2. 配音能力

### 2.1 Zero-shot / 声音克隆

- **是 zero-shot 克隆**：10-30 秒参考音频 → 声纹 prompt → 任意文本合成（`docs/.../voice-cloning.mdx:7-30`）。
- 支持克隆的引擎：`qwen`、`luxtts`、`chatterbox`、`chatterbox_turbo`、`tada`、`omnivoice`、`zonos3`（`backend/services/profiles.py:34` 的 `CLONING_ENGINES`）。
- **多参考音频可合并**：`combine_voice_prompts(audio_paths, reference_texts)`（`backend/backends/base.py:294`），用于提升音色稳定性。
- 另有两条非克隆路线：
  - **预设音色**（Kokoro 50 个 / Qwen CustomVoice 9 个）——`PRESET_VOICE_ENGINES`（`engine_capabilities.py:33`）；
  - **文字设计音色**（Qwen VoiceDesign）——`DESIGN_ENGINES`（`profiles.py:39`），无参考音频。

### 2.2 多说话人

- **配音项目级多说话人**：`/dub` 有 `speakers`、`speaker_id`、每个 speaker 绑一个 voice profile（`backend/services/dub/voice.py` 的 `voice_for()`；`routes/dub.py` 的 lines/speakers 接口）。
- **Stories 多轨**：`StoryItem` 有 `track/start_time_ms/trim_start_ms/trim_end_ms/volume`（`backend/database/models.py:109-123`），支持多轨对话/播客。
- **单条 `/generate` 是单说话人**：`profile_id` 一个。
- 对我方：多角色（漫剧对白）应走 **dub 项目**，不要一条条调 `/generate` 自己拼时间。

### 2.3 情绪 / 语速

| 控制 | 支持情况 | 证据 |
|---|---|---|
| **情绪/表演指令 `instruct`** | Qwen CustomVoice、Qwen VoiceDesign、OmniVoice 支持；Qwen Base **明确不支持**（`supports_instruct=False`，避免静默丢弃） | `backends/__init__.py:433-434/462/493`；`engine_capabilities.py:36-42` |
| **副语言标签**（笑/叹气/耳语…） | 仅 `chatterbox_turbo`（19 种标签） | `engine_capabilities.py:17-30` |
| **语速** | `GenerationRequest` **没有 rate/speed 字段**；OpenAI 兼容层有 `speed 0.25-4.0`，**合成后 librosa 变速（保音高）** | `routes/openai_compat.py:149-155`、`:343-348` |
| **配音槽位压缩** | dub 里用 Signalsmith Stretch（`python-stretch`，MIT）压缩到槽位，**从不减速**；ffmpeg `atempo` 兜底 | `services/dub/fit.py:1-17` |
| **种子** | `seed` 可复现 | `models.py:107` |

结论：**"rate" 不是模型参数，而是后处理**。我方若要在 A01 里放 `rate`，必须明确它对应"后处理变速"，并且要接受"变速会改变时长 → 影响字幕对齐"。

### 2.4 词级时间戳

这是最容易误解的一点：

| 环节 | 是否给词级时间 | 证据 |
|---|---|---|
| **TTS 合成** | **否**。`generate()` 只返回 `(audio_array, sample_rate)` | `backends/base.py:210-233`；`models.py:134-155`（GenerationResponse 只有 `duration`） |
| **STT 转写** | **是（可选）**。Whisper 用 cross-attention/DTW 给词级时间 | `utils/transcript.py:1-8`；`backends/base.py` 的 `transcribe_timed(word_timestamps=True)` |
| OpenAI 兼容 | `verbose_json` + `timestamp_granularities[]=word` 才带词级 | `routes/openai_compat.py:36-47` |
| 默认能力文档 | `"timestamps": false`（指默认转写不返回） | `services/capabilities.py` |

**因此"词级时间戳进 SRT"只有两条路**：
1. **句级 SRT**（Voicebox 默认）：用 dub line 的 `start/end` 直接写 SRT（`services/dub/export.py:137-160`，`render_text(fmt="srt")`）；
2. **词级 SRT**：TTS 出音频后**回灌 STT**（`/v1/audio/transcriptions?response_format=verbose_json&timestamp_granularities[]=word`）拿到词时间，再用**原文**替换 ASR 文本。代价是多一次 Whisper 推理，且词边界来自 ASR、与原文可能错位（需要类似 WhisperX 的强制对齐，Voicebox **没有**内置）。

### 2.5 批量

- **整片批量**：`POST /dub/projects`（上传视频/音频）→ 自动分离/转写/断句 → 逐行翻译 → 逐行合成 → fit → mix → 导出（`backend/services/dub/pipeline.py`）。
- **串行策略**：全局单条生成队列，避免 GPU 争用（`services/task_queue.py:1-18`）；dub 逐行入队并等待（`services/dub/generate.py:1-10`）。
- **长文本分块**：`max_chunk_chars` 默认 800，句/从句边界切分，50 ms 交叉淡化拼接（`utils/chunked_tts.py:85-260`；`models.py:117-126`）。
- **只重做脏行**：take 指纹变化才重渲染（`services/dub/generate.py:50-80`）。

### 2.6 缓存（四层）

| 层 | Key | 证据 |
|---|---|---|
| 模型文件 | HF repo + 快照完整性（含 `.incomplete` 检测） | `backends/base.py:49-108` |
| 声纹 prompt | `get_cache_key(audio_path, reference_text)` | `backends/pytorch_backend.py:169-191` |
| 生成历史 | `generations` 表（text/profile/language/engine/seed/status/audio_path） | `database/models.py:66-94` |
| 配音 take | `fingerprint("take", text, profile_id, engine, model_size, language, direction)` → 24 hex；不匹配即 `stale` | `services/dub/store.py:55-58`、`services/dub/generate.py:50-72` |
| 混音 | `mix_fingerprint(db, project, language)` | `services/dub/mix.py:229` |

这套"内容指纹 → stale → 只重做脏段"与我方 revision 写回、以及上一轮 MPT 的 `stage_graph` 同源，可直接对齐。

---

## 3. 接口

### 3.1 服务形态

| 形态 | 事实 |
|---|---|
| 服务 | FastAPI，默认 `http://127.0.0.1:17493`（`docs/.../docker.mdx:18`、`README.md:326-345`） |
| 鉴权 | **无**。`Authorization` 接受但忽略；浏览器请求需配置 `VOICEBOX_ALLOWED_HOSTS` / `VOICEBOX_CORS_ORIGINS`（`capabilities.py` auth 段） |
| 发现 | `GET /.well-known/voicebox` 返回能力文档（端点、格式、MCP 地址） |
| MCP | `/mcp`（streamable-http）+ `voicebox-mcp` stdio shim；工具：`voicebox_speak`、`voicebox_transcribe`、`voicebox_list_profiles`、`voicebox_dub_start/status/get_lines/export` |
| CLI | **没有面向用户的子命令**；只有 `voicebox-server` 启动器（`backend/server.py:90`）。`docs/cli.json` 是文档站配置，不是 CLI 定义 |
| SDK | 无官方 SDK；用 OpenAI SDK 指 `base_url=http://127.0.0.1:17493/v1` 即可（`README.md:340`） |

### 3.2 端点与格式

| 端点 | 输入 | 输出 |
|---|---|---|
| `POST /generate` | `GenerationRequest{profile_id,text,language,seed,model_size,instruct,engine,max_chunk_chars,crossfade_ms,normalize,effects_chain}` | `GenerationResponse{id,audio_path,duration,status,…}`（异步状态查询） |
| `POST /speak` | 同上（同步语义，返回同一形状） | 同上 |
| `POST /transcribe` | 音频 + `model_size/language` | 文本 / `TimedTranscript` |
| `GET /profiles`、`POST /profiles`、`…/samples` | profile CRUD + 参考音频 | 声纹档案 |
| `GET /history`、`/history/{id}`、`/audio/{id}` | 历史与音频流 | 文件 |
| `POST /dub/projects`、`GET /dub/projects/{id}/lines`、`POST …/generate`、`…/export` | 整片配音 | lines/takes/SRT/VTT/混音 |
| `POST /v1/audio/speech` | `{model,input,voice,response_format,speed,instructions}` | `wav/mp3/flac/opus/pcm/aac` |
| `POST /v1/audio/transcriptions` | multipart `file` + `response_format` + `timestamp_granularities[]` | `json/text/srt/vtt/verbose_json` |
| `GET /v1/audio/voices`、`/v1/models` | — | 音色/模型清单（OpenAI 形状） |
| `GET /health`、`/system/accelerator` | — | 后端/GPU/自检 |

语音输出格式：`wav`（默认）、`mp3`、`flac`、`opus`、`pcm`、`aac`（需 ffmpeg）；`pcm` 固定 24 kHz 单声道 16-bit（`openai_compat.py:44-53`、`:287-320`）。

### 3.3 是否可离线

**可以**，但有两个前提：
1. 模型权重已下载并缓存（`is_model_cached` 校验快照完整）；
2. `HF_HUB_OFFLINE` 被正确设置 —— 仓库为此专门打了补丁，避免 transformers 的元数据请求在离线时报错（`backend/utils/hf_offline_patch.py:17-149`）。

另外 `require_downloaded=true` 时缺模型返回 **409**，而不是静默下载（`models.py:126-131`）—— 这个"缺模型就明说"的策略值得我方借鉴。

---

## 4. 融合矩阵（对照我方 A01 / B3·B4 / P2 / M3 / P0）

> 说明：`M3 provider 层` 在我方现有文档中没有编号定义。本报告按上一轮方案的口径，把它理解为**新增的 `recut/providers.py` provider 注册与适配层**（当前对应物是 `recut/tela_bridge.py`、`recut/tela_process.py` 直接拼 CLI）。若 M3 另有所指，结论中的"provider 层"一栏仍适用，只需换文件名。

### 4.1 直接复用代码（A）

| Voicebox 件 | 我方落点 | 复用方式 | 注意 |
|---|---|---|---|
| `services/dub/timing.py`：`slot_seconds` / `budget_chars` / `calibrated_rate`（`:9-78`） | A01 时长预算 + B3 分镜"需秒/镜秒" | **读后重写**（约 60 行纯 Python，去 numpy 依赖） | 中文默认 5.5 字/秒、英文 15 字/秒的初始值可直接采用 |
| `services/dub/store.py:55-58` `fingerprint()` | 派生缓存 / take 失效 | 直接照抄 6 行 sha256 逻辑 | 与现有 `revision_of()` 同源，避免两套哈希 |
| `utils/transcript.py` 的 `to_srt`/`to_vtt` 时间格式与最小 cue 1 s 规则 | SUB 轨导出 | 重写 | 处理"end ≤ start"的坏 cue |
| `services/dub/fit.py` 的 `trim_silence` / `shorten_pauses` 阈值（−45 dB / −40 dB / 0.3 s） | A01 配音后处理 | 借鉴常数与策略 | 实现需 numpy/音频库；我方可用 ffmpeg `silenceremove` |
| `speak` 的 Markdown→可读文本（`utils/speakable.py`） | A01 文本预处理 | 只借规则清单 | 避免把 `**`、`#` 读出来 |

### 4.2 作为外部服务调用（B，主路径）

| 能力 | 我方调用 | 输入 | 输出 | 适配点 |
|---|---|---|---|---|
| 单句配音 | `POST /v1/audio/speech` | `{model:引擎, input:台词, voice:profile_id, response_format:"wav", speed:rate, instructions:instruct}` | wav 字节 | M3 provider 的 `tts.synthesize()` |
| 词级时间戳 | `POST /v1/audio/transcriptions` | 上一步 wav + `response_format=verbose_json&timestamp_granularities[]=word` | `segments[].words[{word,start,end}]` | P2 的 `tts_align()` |
| 整片配音 | `POST /dub/projects` | 视频/音频 + 语言 + 目标 profile | lines/takes + SRT/VTT + 混音 | 可选"整片外包"模式，不进主链路 |
| 音色管理 | `GET/POST /profiles` | 参考音频 10-30 s | `profile_id` | voice profile 存储（见 §5.3） |
| 健康检查 | `GET /health`、`/.well-known/voicebox` | — | 后端/GPU/模型就绪 | provider readiness |

**为什么主路径选它**：我方是零第三方依赖的标准库 Python，`urllib.request` 就能打 HTTP；不需要装 torch、不需要 vendor 68 MB 源码、不引入 GPL 二进制分发风险。

### 4.3 只借设计（C）

| 设计 | 借什么 | 落到我方 |
|---|---|---|
| 三协议后端抽象（`TTSBackend` / `STTBackend` / `LLMBackend`，`backends/__init__.py:160-290`） | "能力方法 + 统一返回形状" | M3 `providers.py`：`synthesize/transcribe/list_voices/readiness` 四个方法 |
| 能力声明 + **显式拒绝**（`check_generation_controls`，`engine_capabilities.py:104-145`） | 不支持就报错并列出可选值，绝不静默丢弃 | A01 的 `instruct/rate/engine` 组合校验；KFN 已有类似"拒绝而非静默"的先例 |
| voice profile 三段式（cloned / preset / designed）+ samples（`database/models.py:17-64`） | 声纹档案的数据形状 | A01 的 `voice_id` 指向 `voices/<id>.json` |
| 配音流水线 line→take→fit→mix→export（`services/dub/*`） | 阶段划分与"只重做脏行" | P2 的流程节点：`subtitle_split → tts_synth → tts_fit → sub_export` |
| 分块 + 交叉淡化（`utils/chunked_tts.py`） | 长文本切分策略（句末→从句→硬切） | A01 长旁白合成 |
| 串行生成队列（`task_queue.py`） | 单 GPU 争用控制 | P0 任务队列：TTS 类任务串行，编译类可并行 |
| `require_downloaded` → 409 | 缺资源就明说 | 我方缺模型/素材时的错误语义 |

### 4.4 不适用（D）

| 件 | 原因 |
|---|---|
| Tauri + React 前端（`app/`） | 与我方 9 轨控制台定位重复 |
| SQLite/SQLAlchemy/Alembic | 我方真源是 JSON 文件 + revision 写回协议；引入 ORM 会造第二真源 |
| torch / MLX / CUDA / ROCm 运行栈 | 与我方"可打包 exe、零第三方依赖"冲突；且 GPU 依赖用户环境 |
| Stories 多轨编辑器 | 我方已有 9 轨时间轴与 13 个编辑算子，功能更强 |
| MCP 作为主接口 | 我方是本地确定性流水线，不需要 Agent 协议；可作为可选出口 |
| Parakeet STT | **不支持中文**，对漫剧无意义 |
| OmniVoice | 权重 CC-BY-NC，商用不可用 |

### 4.5 补哪一层

| 我方缺口 | Voicebox 能否补 | 判定 |
|---|---|---|
| **A01 旁白配音** | ✅ zero-shot 克隆 + 10-24 语 + 预设音色 | **外部服务**（主） |
| **B3 分镜"需秒/镜秒"** | ✅ `timing.py` 的字符预算与语速校准，正是 B3 需要的 | **复用代码（重写）** |
| **B4 配音相关事件** | 部分：`voice_focus` 类效果属后期，Voicebox 不产 FX | **不适用**（只借 `instruct` 表达情绪） |
| **P2 `voice_id/rate/words[]` + SUB 轨** | ✅ profile→voice_id；speed→rate；STT→words[]；SRT 导出 | **外部服务 + 适配层** |
| **M3 provider 层** | ✅ 三协议抽象 + 能力校验是最佳参照 | **只借设计**（不引 torch） |
| **P0 任务队列** | ✅ 串行队列 + 取消 + 排队位置 + take 指纹 | **只借设计**（我方用标准库线程） |

---

## 5. 具体方案

### 5.1 适配器放哪

```
manju-recut-console/
  recut/
    providers/
      __init__.py        # registry：tts/asr/compile 三类 spec，id 唯一校验
      base.py            # Protocol：synthesize/transcribe/list_voices/readiness
      voicebox.py        # HTTP 适配器（urllib，零依赖）
      edge.py            # 回退适配器（edge-tts CLI 或本地已有 TTS）
      local.py           # 包一层现有 tela_bridge（compile 用）
```

`voicebox.py` 只做四件事：拼 URL、发 JSON、收字节、映射错误。**不 import 任何第三方库**，用 `urllib.request` + `json`。

配置（`config.json`，不入库）：
```json
{
  "providers": {
    "tts": {"default": "voicebox", "fallback": "edge",
             "voicebox": {"base_url": "http://127.0.0.1:17493", "engine": "qwen", "timeout_s": 120}}
  }
}
```

### 5.2 A01 字段怎么改（向后兼容）

现状（`manju-recut-console/data/demo/timeline/A01_narration.json`）：
```json
{"event_id":"EP01.A01-001","at":"U001","offset_s":0.6,"dur":2.4,"text":"她推开门的时候，屋里没有开灯。"}
```

建议扩展（全部可选，缺省即旧行为）：
```json
{
  "event_id": "EP01.A01-001",
  "at": "U001",
  "offset_s": 0.6,
  "dur": 2.4,
  "text": "她推开门的时候，屋里没有开灯。",
  "voice_id": "V_LIN_01",          // 指向 voices/<id>.json
  "engine": "qwen",                 // 可选；缺省用 provider 默认
  "rate": 1.0,                      // 后处理变速，非模型参数
  "instruct": "压低声音，克制",       // 仅支持的引擎生效
  "words": [                        // 派生字段，由 tts_align 写入
    {"w": "她", "s": 0.62, "e": 0.78, "src": "asr"}
  ],
  "audio": "derive/audio/EP01.A01-001.wav",
  "audio_sha256": "…"
}
```
约束：
- `A01` 仍是**唯一旁白真源**；`words/audio/audio_sha256` 是**派生**，由 provider 结果回填，编辑时按现有白名单决定是否允许手改（建议只读）。
- `at` 仍指向 `unit_id`（锚点迁移规则不变，`docs/EDIT_PROTOCOL.md` §4）。

### 5.3 voice profile 怎么存

不复用 Voicebox 的 SQLite，改用文件（与我方 6 文件同构）：

```
data/<project>/voices/
  V_LIN_01.json      # {voice_id,name,kind:"cloned|preset|designed",engine,model_size,language,
                     #  refs:[{path,sha256,text}],remote_profile_id,created_at}
  refs/V_LIN_01_01.wav
```
- `kind=cloned`：`refs[]` 指向 10-30 s 参考音频（存 sha256，防静默替换）；
- `kind=preset`：`engine+preset_voice_id`（如 `kokoro:zf_xiaoxiao`）；
- `kind=designed`：`design_prompt`（Qwen VoiceDesign）。
- 首次使用 `kind=cloned` 时，适配器 `POST /profiles` 建远端档案，把返回的 `remote_profile_id` 缓存在本地；远端丢失时按 `refs[]` 重建（幂等）。

### 5.4 缓存 key

| 缓存 | Key | 失效条件 |
|---|---|---|
| 单句配音 | `sha256(text|voice_id|engine|model_size|rate|instruct|language)` | 任一字段变 |
| 声纹远端 | `sha256(refs[].sha256 + text)` | 参考音频变 |
| 词级时间 | `audio_sha256` | 音频变 |
| SRT | `sha256(所有 A01 event 的 (event_id,start,end,text))` | 任一 cue 变 |

与现有 `revision_of()`（`recut/edit.py:112`）保持同一哈希函数，避免两套口径。

### 5.5 失败回退（edge TTS）

**三级回退**，绝不静默降级成"无声"：

```
voicebox /v1/audio/speech  (timeout 120s, 连接失败 3 次退避)
   ├─ 失败(连接/5xx/模型未就绪) → provider=edge（edge-tts CLI，已有网络依赖）
   │     └─ 失败 → provider=silent（按字符预算生成静音，标记 degraded）
   └─ 成功但 words 缺失 → 回灌 /v1/audio/transcriptions(verbose_json, word)
         └─ 仍失败 → 句级 cue（A01 dur 均分），标记 words_src="estimated"
```

强制规则（借 Voicebox 的"拒绝而非静默"）：
- `instruct` 非空但引擎不支持 → **报错**，不静默忽略；
- `rate` 超出 0.25-4.0 → 报错；
- 语言不在引擎 `languages` → 报错并列出可用语言。

### 5.6 词级时间戳怎么进 SRT

**推荐：句级为主，词级为辅。**

1. 逐条 A01 事件合成 → 每条一个 wav + 实测时长；
2. 若需词级：对该 wav 调 `/v1/audio/transcriptions`（`verbose_json` + `word`），得到 `words[{word,start,end}]`；
3. **用原文校正**：按字符序列做 LCS/编辑距离，把 ASR 词对齐到原文词（Voicebox 没有这一步，需我方实现约 80 行）；
4. 生成 SRT：
   - 词级：每 ≤7 词一个 cue（借 `tts_align.py` 的分组精神），cue 起点=首词 start，终点=末词 end；
   - 句级回退：`start = A01.offset_s + at_unit.t0`，`end = start + dur`，按标点切分；
5. 交叉校验：`Σcue.dur ≈ A01.dur`，偏差 > 15% 标 `needs_review`；
6. 输出 `timeline/SUB_subtitles.json`（新第 7 文件）+ `subtitle.srt`。

**不要**把 TTS 的词级时间当"真值"——Voicebox 明确不提供，ASR 返回的是"听到的词"。

---

## 6. 成本 / 风险

### 6.1 模型体积与显存

| 方案 | 下载 | 运行内存 | 适用场景 |
|---|---|---|---|
| Kokoro（预设，非克隆） | 350 MB | ~150 MB VRAM | 无 GPU 也能跑；中文 4 个预设音色 |
| LuxTTS（克隆，仅英文） | 300 MB | ~1 GB | 英文旁白、CPU 150× 实时 |
| Qwen3-TTS 0.6B（克隆，含中文） | 1.2 GB | ~1.2 GB | **中文漫剧首选性价比** |
| Qwen3-TTS 1.7B | 3.5 GB | ~3.5 GB | 质量优先 |
| Chatterbox Multilingual | 3.2 GB | 3-4 GB | 23 语，含中文；最广语种 |
| TADA 3B / OmniVoice | 8 GB / 3.3 GB | 6-8 GB | 长段连贯 / 非商用试验 |

对打包的影响：**我们不分发权重**。用户在 Voicebox 里自行下载；我方只存 `voice_id` 与参考音频。若用户没装 Voicebox，回退 edge TTS。

### 6.2 延迟

| 场景 | 延迟 | 依据 |
|---|---|---|
| LuxTTS CPU | 150× 实时（1 分钟音频约 0.4 s） | 官方文档 |
| Kokoro CPU | ~1× 实时 | 官方文档 |
| Qwen 0.6B/1.7B GPU | 未给数字；按同类 AR TTS 估算 3-10× 实时 | 文档未披露（**信息缺口**） |
| Qwen CPU | 5-10× 更慢 | `troubleshooting.mdx:224` |
| Whisper turbo（GPU/MLX） | 短音频 2-3 s | `gpu-acceleration.mdx:47` |
| 词级回灌（每句一次 STT） | 每句 +0.3-3 s | 取决于 STT 模型 |

风险：**逐句回灌 STT 会把总耗时放大 2-3 倍**。建议默认只做句级 SRT，词级作为 `--words` 可选。

### 6.3 中文效果

- 支持中文的引擎多，但**仓库没有任何中文 CER/MOS 基准**（只有英文 A/B 的 CER 改动记录，如 `zonos3_backend.py:660-662`）；
- 已知中文专用信息：Kokoro/Qwen 的中文预设音色列表（`preset-voices.mdx:103-134`）、`timing.py` 的中文语速默认值 5.5 字/秒；
- **结论：必须自测**。建议用 20 句漫剧台词（含短句、感叹、人名、数字）做三引擎 A/B：`qwen 0.6B` vs `qwen 1.7B` vs `chatterbox`，指标 = Whisper CER + 人工 MOS + 音色相似度（可用参考音频的 speaker embedding cosine）。

### 6.4 License 风险

| 风险 | 等级 | 说明与缓解 |
|---|---|---|
| 代码 MIT | 低 | 可读可改；保留版权声明 |
| **发行二进制 GPL-3.0** | **高** | 不打包 Voicebox 二进制；只调用户本机 HTTP 服务 |
| GPL 依赖（piper_phonemize/pykakasi/phonemizer-fork/pedalboard） | 中 | 不从源码构建进我方产物 |
| OmniVoice CC-BY-NC | 高 | 商用项目禁用；provider 层加 `commercial_ok=false` 拦截 |
| TADA Llama-3.2 社区许可 | 中 | 商用前读条款；默认不选 |
| 参考音频（声纹）权利 | **高** | 克隆真人音色需授权；我方应在 `voices/<id>.json` 记录 `consent` 字段与来源 |
| Parakeet CC-BY-4.0 | 低 | 需署名；且不支持中文 |

### 6.5 工程风险

| 风险 | 缓解 |
|---|---|
| Voicebox 端口/鉴权假设（无鉴权、需配 Host 白名单） | 适配器固定 `127.0.0.1`；连接失败按 §5.5 回退 |
| 用户未安装/版本不匹配 | `GET /.well-known/voicebox` 读 `schema_version/version`，不匹配只警告 |
| 单条串行队列导致长任务排队 | 我方 P0 队列按 provider 分池；TTS 串行、编译并行 |
| 模型首次下载阻塞 | 调 `/models/status` 预检；`require_downloaded` 语义可映射为"缺模型直接回退" |
| 词级时间错位 | 原文校正 + 偏差阈值 + `needs_review` |

---

## 7. 信息缺口（诚实声明）

1. **未跑真实推理**：本轮只装了 CPU 版 torch 与测试依赖，跑的是能力/配置/配音时序的单元测试，**没有下载任何 TTS 权重、没有合成过音频**。因此"中文效果""实际延迟""显存占用"均为文档值，不是实测值。
2. **中文质量无官方基准**：仓库无中文 CER/MOS 数据，必须自测。
3. **词级时间戳需二次 ASR**：Voicebox 的 TTS 不产词级时间；"词级 SRT"方案依赖回灌 Whisper，精度受 ASR 限制，且仓库没有强制对齐（WhisperX 类）实现。
4. **`M3` 编号未在我方文档中找到**：本报告按"provider 层"理解；若 M3 指其他模块，请以实际模块定义为准，provider 部分结论不变。
5. **GPL 边界需法务确认**：本报告按"HTTP 调用不构成分发、打包二进制构成分发"的通行理解给建议；正式商用前应做一次合规评审。
6. **未验证 Windows 行为**：我方目标环境包含 Windows，Voicebox 的 CUDA 二进制替换、路径与端口策略未在 Windows 实测。

### 本轮实跑记录

| 项 | 结果 |
|---|---|
| 环境 | Python 3.13.5 容器，`/tmp/vbpy` venv，torch 2.16.0+cpu |
| 依赖补齐 | numpy / pydantic / sqlalchemy / fastapi / pytest / pytest-asyncio / soundfile / fastmcp / librosa / pillow / python-stretch / huggingface_hub |
| 测试 1 | `test_engine_capabilities.py` + `test_openai_compat.py` + `test_designed_profiles.py` → **29 passed, 1 skipped** |
| 测试 2 | `test_dub_core.py` + `test_dub_analysis.py` + `test_profile_default_model_size.py` + `test_profile_duplicate_names.py` → **51 passed, 1 skipped** |
| 未跑 | 114 个测试文件中的绝大多数（模型 E2E、GPU、CUDA/ROCm、下载、前端）；**不对全量绿灯做断言** |

---

## 8. 证据索引（`/tmp/vb`，`git clone --depth 1`，2026-12-17）

- License：`LICENSE:1-3`；GPL 边界 `legal/SOURCE_OFFER.md`、`legal/gpl-source-pins.env`、`legal/release-notes-source-offer.md`
- 模型与权重许可：`backend/backends/__init__.py:127-139`（许可表）、`:409-754`（Qwen/Chatterbox/TADA/Kokoro/OmniVoice/Zonos/Whisper/Parakeet 配置）
- 引擎能力：`backend/services/engine_capabilities.py:17-145`
- 后端协议：`backend/backends/base.py:160-290`（TTS/STT/LLM Protocol）、`:49-108`（模型缓存判断）、`:110-114`（`VOICEBOX_FORCE_CPU`）
- 生成请求/响应：`backend/models.py:98-155`
- OpenAI 兼容：`backend/routes/openai_compat.py:1-95`（字段语义）、`:149-155`（speed）、`:343-348`（time_stretch）
- 转写时间戳：`backend/utils/transcript.py:1-60`；`backend/backends/base.py` `transcribe_timed`
- 声纹档案：`backend/database/models.py:17-64`；`backend/services/profiles.py:34-124`
- 声纹缓存：`backend/backends/pytorch_backend.py:145-205`
- 配音流水线：`backend/services/dub/`（`timing.py`、`fit.py`、`generate.py`、`mix.py`、`export.py`、`subtitles.py`）
- 缓存指纹：`backend/services/dub/store.py:55-58`、`generate.py:50-72`、`mix.py:229`
- 队列：`backend/services/task_queue.py:1-80`
- 分块：`backend/utils/chunked_tts.py:85-260`
- 接口/端口/离线：`backend/services/capabilities.py`；`README.md:326-345`；`docs/content/docs/overview/docker.mdx:18`；`backend/utils/hf_offline_patch.py:81-149`
- GPU/显存/速度：`docs/content/docs/overview/gpu-acceleration.mdx`、`introduction.mdx:44-80`、`preset-voices.mdx:103-166`、`troubleshooting.mdx:219-224`
- MCP：`backend/mcp_server/tools.py`、`dub_tools.py:178-316`
- 我方对照：`manju-recut-console/data/demo/timeline/A01_narration.json`、`recut/store.py:8-15`、`recut/edit.py:112`、`docs/EDIT_PROTOCOL.md` §4；原版 `s7_tts.py:1-19`（IndexTTS2 逐句合成 + 实测时长）、`b3_shot_design.py:99-206`
