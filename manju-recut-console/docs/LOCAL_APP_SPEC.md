# 本地二创工作台 · 可执行规格（LOCAL_APP_SPEC）

> 版本：v0.1（规格稿，不含实现）
> 日期：2026-12-17
> 适用目录：`manju-recut-console/`（分支 `feature/manju-recut-console`）
> 状态：**只描述规格，不改代码、不新增依赖**。文中出现的接口、字段、状态、错误码均为待实现契约。
> 上游依据：`docs/EDIT_PROTOCOL.md`、`docs/API_CONTRACT.md`、`docs/ARCHITECTURE.md`、`docs/UI_SPEC.md`、`docs/AUDIO_TRACKS.md`；本轮六份评估报告（Editroom / OpenMontage / MoneyPrinterTurbo / Explainer Video / Voicebox / VideoAgent）。

---

## 0. 阅读指引

| 你是 | 先读 |
|---|---|
| 产品/评审 | §1、§6、§9、§10 |
| 后端实现 | §2、§3、§4、§5、§7 |
| 前端实现 | §3.2、§6、§7.4、§8.2 |
| 打包/交付 | §8、§9.2 |

术语：

- **provider**：一个能提供某种能力的执行体（本地进程、外部 HTTP 服务、系统二进制）。
- **capability**：能力标识，形如 `tts.synthesize`、`asr.words`、`video.generate`。
- **probe**：只读探测，判定 provider 当前能不能用，**不得**触发模型下载或长任务。
- **provision**：把 provider 从"缺件"变成"可用"的动作（下载权重、同意许可、写配置）。
- **节点**：原版管线 41 个节点（`s0_video` … `audit`），见 §7.1。
- **入口**：本规格新定义的 8 个用户/Agent 入口，见 §6。

---

## 1. 产品定义与边界

### 1.1 一句话

**本地桌面端漫剧/视频二创工作台**：把"原片 → 拆解 → 重写 → 配音 → 选镜 → 铺轨 → 出片 → 质检"做成一条可在 Windows 上离线运行、可被 Agent 通过 Skill 调用的确定性流水线；**界面是 pywebview 原生窗口（WebView2），不是浏览器网页**；**模型与渲染引擎一律由外部 provider 提供，本应用不托管、不内置权重**；其中**生成只能走 Tela**，编辑与出片可完全离线。

### 1.2 目标用户与任务

| 用户 | 任务 | 成功标准 |
|---|---|---|
| 二创作者（主力） | 把一条 3-10 分钟原片改成 1 分钟解说/漫剧 | 30 分钟内出片，改一句台词只重跑该句 |
| 运营/批量 | 一次导入多集，批量出多平台版本 | 队列可查、可停、可续；失败可定位到节点 |
| Agent（Trae Skill） | 用自然语言驱动上述流程 | 每个入口有稳定 JSON 契约与错误码 |

### 1.3 桌面端应用 + Agent Skill

**主形态是桌面端应用，不是浏览器网页。**

1. **桌面端应用**：`launcher.py` 启动 `console_server.py`（127.0.0.1）后，用 **pywebview** 打开原生窗口（Windows 走 **WebView2/EdgeChromium**），**默认不打开系统浏览器**。
   - 桌面壳只负责窗口与生命周期，不承载业务逻辑；业务仍在 `console_server.py`。
   - `--browser` **仅作调试**：同一后端改用系统浏览器打开，用于 DevTools 远程调试、多显示器排障；发布版不暴露该入口。
2. **Agent Skill**：`skills/manju-recut/SKILL.md` 声明 8 个入口 → 同一套 HTTP 契约（见 §6），Agent 不直接碰文件。

两种形态共享：能力注册表、probe、router、任务队列、写回协议。

| 项 | 规格 |
|---|---|
| 窗口技术 | pywebview（`gui="edgechromium"`）；不内嵌 CEF、不打包 Chromium |
| 单实例 | Windows 命名互斥量 `Global\ManjuRecut` + 锁文件 `var/state/app.lock`；第二次启动只把已有窗口前置并退出，**不新开后端、不占第二个端口** |
| 窗口尺寸 | 默认 1440×900；最小 1180×720；启动时恢复上次尺寸/位置/最大化，记录在 `var/state/window.json` |
| 关闭行为 | 无活跃任务 → 直接优雅退出；有任务 → 弹确认（"N 个任务进行中，退出将中断"），确认后 `POST /api/shutdown` 等待 ≤10 s，超时再 kill；**默认不驻留托盘** |
| WebView2 缺失 | 启动前探测（注册表 `Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` 或 `msedgewebview2.exe`）；缺失 → 原生提示框说明原因 + 官方安装链接 + "以浏览器模式打开（调试）"按钮；**不允许白屏静默失败** |
| 高 DPI | 跟随系统缩放，不写死 `device-scale-factor`；多屏切换后窗口不越界 |

### 1.4 平台矩阵

| 维度 | 支持 | 说明 |
|---|---|---|
| OS | **Windows 10 21H2+ / Windows 11**（主）；Linux 仅开发用 | 路径含空格与中文必须通过；避免 260 字符长路径 |
| GPU | **NVIDIA，驱动 ≥ 535，VRAM ≥ 8 GB 为推荐** | 4-6 GB 允许但自动降分辨率/降并发 |
| 无 GPU | **支持降级**：`video.generate` 不可用；`tts`/`asr` 走 CPU 或外部服务；时间轴与出片仍可用 | UI 必须显式标 `DEGRADED`，不得静默降质 |
| Python | 3.10-3.12（内置 `python_embeded` 或系统 Python） | 业务本体零第三方依赖；**唯一例外是桌面壳 `pywebview`**（锁定版本、随包分发，不进 `recut/`） |
| 桌面外壳 | **pywebview + WebView2**（Windows 10/11 自带运行时） | 桌面窗口内渲染单页前端；`--browser` 仅供调试 |
| 浏览器（仅调试） | Chromium 内核（Edge/Chrome 最新两版） | 调试模式不保证 Firefox 的 `AudioContext` 时序 |

### 1.5 不做什么（硬边界）

| 不做 | 原因 |
|---|---|
| 不内置/不分发模型权重 | 体积、许可、更新频率；权重属于用户机器 |
| 不链接 torch / onnxruntime / transformers | 破坏"零依赖可打包"约束 |
| 不实现推理引擎 | 图片/视频/超分**只交由 Tela**；TTS/ASR 交由 Voicebox 等本地服务；本应用只做适配与编排 |
| 不做云端托管与账号体系 | 本地优先、无遥测 |
| 不改 tela 引擎源码 | 只通过 `run_tela.py` 与 CLI 参数交互 |
| 不做自动更新模型 | 模型更新需用户显式同意（§4.6） |

### 1.6 与 Tela / 原版管线的关系

```
[桌面壳 pywebview/WebView2] ──127.0.0.1──> [本应用 console_server]
                                              │──HTTP/CLI──> [Tela] 生图/生视频/超分（唯一生成引擎）
                                              │──HTTP──> [Voicebox] TTS/ASR（可选）
                                              │──exec──> [ffmpeg] 探测/合成/质检
                                              └── 读写 ──> data/<project>/timeline/*.json（6 文件契约）
                                                            ↑ 适配层：原版十轨 JSON ⇄ 本应用 6 文件
```

**定位修正**：
- **编辑、字幕、混音、出片可完全离线**（只依赖 ffmpeg）。
- **生成（`image.generate` / `video.generate` / `video.upscale`）必须走 Tela**：没有 Tela 就是 `MISSING/INCOMPATIBLE`，用户显式允许时才降级为"纯剪辑版"，且导出必须带 `degraded=no_gen`。
- **本应用不自建生成实现，也不伪造生成结果**；Tela 不改源码，只做适配层（§2.5）。

---

## 2. 能力注册表（provider schema）

### 2.1 注册表文件

- 内置条目：`manju-recut-console/providers/builtin.json`（随包发，只读）
- 用户覆盖：`%LOCALAPPDATA%/ManjuRecut/providers.user.json`（可写，合并优先级高）
- 运行时状态：`var/state/providers.state.json`（probe 结果缓存，可删）

合并规则：按 `id` 覆盖；`capabilities` 取并集；`requires` 深合并；`fallback` 整体替换。

### 2.2 provider schema

```jsonc
{
  "schema_version": 1,
  "id": "tts.qwen3-0.6b",              // 全局唯一，小写点分
  "name": "Qwen3-TTS 0.6B",
  "kind": "external-service",           // external-service | local-model | system-binary | engine
  "capabilities": ["tts.synthesize", "tts.voice.clone", "tts.instruct"],
  "requires": {
    "os": ["windows", "linux"],
    "arch": ["x64"],
    "runtime": { "name": "voicebox", "min_version": "0.7.2", "url": "http://127.0.0.1:17493" },
    "gpu": { "required": false, "vendor": "nvidia", "min_vram_gb": 1.5, "cpu_ok": true },
    "disk_gb": 1.4,
    "ffmpeg": false
  },
  "probe": {
    "mode": "http",                     // http | exec | file | import
    "endpoint": "/engines",
    "timeout_ms": 1500,
    "expect": { "engine_id": "qwen3-tts-0.6b" },
    "partial_when": ["endpoint_ok", "weights_missing"]
  },
  "provision": {
    "sources": [
      { "kind": "hf",     "repo": "Qwen/Qwen3-TTS-0.6B", "revision": "main", "files": ["*.safetensors", "*.json"] },
      { "kind": "mirror", "base": "https://hf-mirror.com", "same_as": "hf" },
      { "kind": "local",  "accept": ["dir", "zip"] }
    ],
    "verify": { "sha256_manifest": true, "min_files": 3, "loadable_check": "http:/health" },
    "resume": true,
    "est_download_mb": 1200
  },
  "license": {
    "spdx": "Apache-2.0",
    "weights_license": "Apache-2.0",
    "commercial_ok": true,
    "redistribute": false,
    "consent_required": true,
    "url": "https://huggingface.co/Qwen/Qwen3-TTS-0.6B"
  },
  "cost": { "unit": "per_1k_chars", "usd": 0, "local_watt_h": 1.2, "note": "本地推理，仅电费" },
  "quality": {
    "zh": { "mos_est": 4.2, "cer_est": 0.045, "source": "unknown" },
    "en": { "mos_est": 4.0, "cer_est": 0.05, "source": "unknown" },
    "latency_ms_p50": 900,
    "sample_rate": 24000,
    "words": false                       // 是否原生给词级时间戳
  },
  "limits": { "max_chars": 800, "max_seconds": 60, "concurrency": 1 },
  "io": {
    "input_schema": "schemas/tts.request.json",
    "output_schema": "schemas/tts.response.json"
  },
  "fallback": ["tts.kokoro", "tts.edge"],
  "ui": { "group": "配音", "order": 20, "badge": "推荐（中文）" }
}
```

字段硬约束：

| 字段 | 必填 | 约束 |
|---|---|---|
| `id` | 是 | `^[a-z][a-z0-9]*(\.[a-z0-9-]+)+$`；一经发布不得改名 |
| `capabilities` | 是 | 必须来自 §2.3 的枚举，不许自造 |
| `requires.gpu` | 是 | `required=false` 时必须给 `cpu_ok=true` 或明确 `unsupported_reason` |
| `probe` | 是 | **只读**；超时上限 3000 ms；不得写磁盘、不得下载 |
| `provision` | 是（`system-binary` 可为空） | 必须至少一个 `sources`；`local` 永远作为兜底 |
| `license` | 是 | 缺 `spdx` 视为 `NOASSERTION`，UI 必须红标 |
| `fallback` | 是 | 允许空数组，表示无回退（失败即阻塞） |
| `quality.source` | 是 | `official` / `measured` / `unknown`；`unknown` 不得用于对用户宣称效果 |

### 2.3 capability 命名空间

| capability | 含义 | 谁提供 |
|---|---|---|
| `tts.synthesize` | 文本→音频 | TTS provider |
| `tts.voice.clone` | 零样本克隆 | TTS provider |
| `tts.instruct` | 情绪/风格指令 | TTS provider |
| `tts.words` | 原生词级时间戳 | TTS provider（多数没有） |
| `asr.transcribe` | 音频→文本 | ASR provider |
| `asr.words` | 词级时间戳 | ASR provider |
| `asr.srt` | 直接出 SRT/VTT | ASR provider |
| `llm.chat` | 通用对话 | LLM provider |
| `llm.json` | 结构化输出（JSON Schema 约束） | LLM provider |
| `video.generate` | 文/图→视频 | **仅 Tela** |
| `image.generate` | 文/图→图 | **仅 Tela** |
| `video.upscale` | 超分（真实超分，非普通缩放） | **仅 Tela**；ffmpeg `scale` 只是缩放，不计入此能力 |
| `media.probe` | 时长/帧率/流信息 | ffmpeg |
| `media.scene-detect` | 镜头切分 | ffmpeg（scdet） |
| `media.contact-sheet` | 9 宫格取帧 | ffmpeg |
| `audio.mix` | 多轨混音 + ducking | ffmpeg |
| `audio.loudnorm` | 响度归一 | ffmpeg |
| `bgm.select` | 按特征选曲 | 本地曲库 |
| `edit.export` | 时间线→成片 | ffmpeg |

### 2.4 TTS 条目

> 全部为 **Voicebox 引擎描述符**（`kind=engine`），本应用不下载、不加载权重；`probe` 查 Voicebox `/engines`。
> 体积为官方约值，**必须在首次 provision 后用实测值回写** `requires.disk_gb`。

| id | 引擎/模型 | 体积 | 中文 | 克隆 | 指令 | 原生词级 | VRAM | License（代码/权重） | 默认优先级 |
|---|---|---|---|---|---|---|---|---|---|
| `tts.qwen3-0.6b` | Qwen3-TTS 0.6B | **1.2 GB** | ✅ 强 | ✅ | ✅ | ❌ | ~1.2 GB | Apache-2.0 / Apache-2.0 | **1（中文默认）** |
| `tts.qwen3-1.7b` | Qwen3-TTS 1.7B | **3.5 GB** | ✅ 最强 | ✅ | ✅ | ❌ | ~3.4 GB | Apache-2.0 / Apache-2.0 | 2（质量优先） |
| `tts.chatterbox` | Chatterbox | **3.2 GB** | ✅（23 语） | ✅ | ⚠️ 有限 | ❌ | ~3.2 GB | MIT / MIT | 3 |
| `tts.kokoro` | Kokoro 82M | **350 MB** | ⚠️ 可用（zh 音色少） | ❌ | ❌ | ❌ | CPU 可 | Apache-2.0 / Apache-2.0 | 4（英文/快速） |
| `tts.luxtts` | LuxTTS | **300 MB** | ❌ 仅英文 | ✅ | ❌ | ❌ | CPU 可 | Apache-2.0 / Apache-2.0 | 5（英文） |
| `tts.tada` | TADA 3B | **6-8 GB** | ⚠️ 需实测 | ✅ | ⚠️ | ⚠️ | ≥8 GB | Llama-3.2 社区 / 同左 | 6（高配） |
| `tts.omnivoice` | OmniVoice | **6-8 GB** | ⚠️ 需实测 | ✅ | ⚠️ | ⚠️ | ≥8 GB | **CC-BY-NC（非商用）** | **禁用（默认不出现）** |
| `tts.edge` | Microsoft Edge TTS | 0（云端） | ✅ 可用 | ❌ | ⚠️ SSML | ❌ | 无 | 服务条款 / — | **99（回退）** |

补充规则：

1. `tts.omnivoice` 在 `builtin.json` 中 `"enabled": false`，理由字段 `"non_commercial_only"`；UI 需二次确认且导出时打水印标记。
2. `tts.edge` **必须联网**，`requires.network = true`，离线时状态为 `INCOMPATIBLE`。
3. 任何 TTS 都**不产词级时间**（`quality.words=false`），词级由 `asr.words` 回灌，见 §6.5。
4. `tts.kokoro`/`tts.luxtts` 允许 `gpu.required=false`，CPU 推理延迟写进 `quality.latency_ms_p50`。

### 2.5 Tela 条目（唯一生成引擎）

**原则：Tela 不改源码，本应用只做适配层。** 适配层文件固定为 `recut/providers/tela.py`，职责五件事：**端口发现/分配、健康检查、能力映射、队列/暂停/取消、参数编组**。

| 字段 | 值 |
|---|---|
| `id` | `video.tela` |
| `kind` | `external-service` |
| `capabilities` | `video.generate`、`image.generate`、`video.upscale` |
| `requires.runtime` | `{ "name": "tela", "min_version": "0.5.19", "base_url": "http://127.0.0.1:17860" }` |
| `requires.gpu` | `{ "required": true, "vendor": "nvidia", "min_vram_gb": 6 }` |
| `probe` | 见下方"probe 细分"；**只读**，不触发生成 |
| `provision.sources` | `[]`（由 Tela 自带安装器负责，本应用只做引导、探测与端口配置） |
| `license` | 引擎自身条款（**待补**）；`redistribute=false` |
| `fallback` | `[]`（生成无替代；编辑/出片不依赖它） |
| `limits` | `concurrency=1`（Tela 单队列），`max_batch=3` |

#### 2.5.1 适配层职责

| 职责 | 规格 |
|---|---|
| **端口发现** | 读取 `config.tela.base_url` → `GET /health`；未配置时按 `17860-17879` 顺序探测，命中即写 `var/state/tela.port.json`（含 `pid_hint`、`version`、`discovered_at`） |
| **端口分配** | 仅当 `tela.autostart=true` 时由本应用拉起 Tela：先选空闲端口，再以 `--port` 传入；拉起超时 `launch_timeout_s`（默认 20 s），失败不重试第二次 |
| **健康检查** | `/health` 返回 2xx 且 `version ≥ 0.5.19`；再读 `/api/status` 拿 `vram_free`、`queue_depth`、`device` |
| **能力映射** | 见 §2.5.2；映射不到的能力一律拒绝，不发"猜测参数"的请求 |
| **队列控制** | 查询 `queue_depth/jobs[]`；`pause` = 不再提交新任务（已提交的跑完）；`cancel` = 对指定 job 发取消并清理临时文件；**不做抢占式 kill 引擎** |
| **参数编组** | 把节点参数编组成 Tela 的提交体（prompt/negative/aspect/fps/duration/seed/anchor_image/ref_image/upscale_factor）；未知参数直接报错 `RECUT-6006`，不静默丢弃 |
| **结果回传** | 生成产物落到 `data/<project>/_gen/`，由本应用写 `probe.json`（ffprobe 实测时长/帧数），**不信任引擎自报时长** |

#### 2.5.2 能力映射

| 本应用 capability | Tela 能力/入口 | 前置条件 | 失败/缺失时 |
|---|---|---|---|
| `image.generate` | 文生图 / 图生图（`submit_image`） | 引擎在线；显存 ≥ 6 GB | `PARTIAL`（可出图不可出视频）或 `INCOMPATIBLE` |
| `video.generate` | 图生视频 / 文生视频（`submit_video`） | 引擎在线；显存 ≥ 6 GB；队列未满 | `INCOMPATIBLE`（能力未启用）或 `DEGRADED`（显存不足） |
| `video.upscale` | 超分（`upscale`） | 引擎在线；显存 ≥ 4 GB | `PARTIAL`（缺超分能力，其余可用） |

映射硬规则：
1. 能力来自**运行时探测**（引擎的 `/api/capabilities` 或版本矩阵），不是写死；探测不到 → `PARTIAL` 并在 UI 列出"未声明能力"。
2. 引擎声明不支持的能力，**不允许**用相邻能力顶替（如用图生视频冒充超分）。
3. 生成失败必须返回真实错误（`6001/6002/6003/6005`），**不生成占位素材、不复制原片冒充**。

#### 2.5.3 probe 细分

| 探测结果 | 状态 | 理由码 |
|---|---|---|
| `/health` 不通（端口扫描全空） | `MISSING` | `tela_not_running` |
| 通但版本 < 0.5.19 | `INCOMPATIBLE` | `version_too_old` |
| 通、版本够、但能力列表缺 `video.generate` | `PARTIAL` | `capability_missing:video.generate` |
| 通、能力全、`vram_free < 6 GB` | `DEGRADED` | `vram_low`（可出图，视频需降分辨率） |
| 通、能力全、`queue_depth ≥ max_batch` | `READY`（但 router 排队） | `queue_busy` |
| 无 NVIDIA 驱动/设备 | `INCOMPATIBLE` | `no_gpu` |
| 端口被非 Tela 进程占用（健康检查指纹不符） | `INCOMPATIBLE` | `port_conflict` |

### 2.6 ffmpeg 条目

| 字段 | 值 |
|---|---|
| `id` | `media.ffmpeg` |
| `kind` | `system-binary` |
| `capabilities` | `media.probe`、`media.scene-detect`、`media.contact-sheet`、`audio.mix`、`audio.loudnorm`、`edit.export` |
| `requires` | `{ "ffmpeg": true, "min_version": "6.1" }` |
| `probe` | `exec ffmpeg -version`，取首行版本；再 `exec ffmpeg -filters` 检查 `scdet`/`sidechaincompress`/`loudnorm` 是否在列 |
| `provision` | 三种：随包 `third_party/ffmpeg/`、系统 PATH、用户指定路径 |
| `license` | 二进制许可取决于构建（GPL/LGPL）；`redistribute=false`，随包仅提供下载脚本 |
| `fallback` | `[]` |
| 特判 | 缺 `sidechaincompress` → `PARTIAL`（BGM ducking 不可用，其余可用） |

**ffmpeg 是唯一的硬依赖**：缺失时全应用进入 `READY` 之外的 `INCOMPATIBLE` 总状态，只允许打开设置页。

### 2.7 ASR 条目

| id | 模型 | 体积 | 中文 | 词级 | 备注 |
|---|---|---|---|---|---|
| `asr.whisper-large-v3-turbo` | Whisper large-v3-turbo | ~1.6 GB | ✅ | ✅（需 `word_timestamps`） | 默认；英文最强 |
| `asr.faster-whisper-medium` | faster-whisper medium | ~1.5 GB | ✅ | ✅ | CPU 友好，速度优先 |
| `asr.paraformer-zh` | Paraformer-zh | ~1.0 GB | ✅ 强 | ✅ | 纯中文场景，标点更稳 |
| `asr.voicebox` | Voicebox `/v1/audio/transcriptions` | 0 | ✅ | ✅（`verbose_json`） | 外部服务，随 Voicebox 可用 |

约束：
- 所有 ASR 必须支持 `response_format ∈ {text, srt, vtt, verbose_json}`；不支持 `srt/vtt` 的，由本应用本地渲染（`recut/subtitle.py`）。
- `asr.*` 的 `quality.zh.cer_est` 默认 `unknown`，首次使用后由 `tools/audit_cer.py`（待建）写回 `measured`。

### 2.8 LLM 条目

| id | 形态 | 能力 | 备注 |
|---|---|---|---|
| `llm.openai-compatible` | 外部 HTTP | `llm.chat`、`llm.json` | base_url + api_key + model 三件套；覆盖 DeepSeek/Qwen/OpenRouter/本地 vLLM |
| `llm.local-llamacpp` | 本地进程 | `llm.chat`、`llm.json` | 可选；GGUF 由用户提供 |
| `llm.none` | 空实现 | — | 离线且无本地模型时：`script` 入口阻塞，`edit/export` 可用 |

硬规则：
1. `llm.json` 必须走 **JSON Schema 约束 + 本地二次校验**；校验失败重试 1 次，仍失败返回 `RECUT-4002`。
2. **禁止**把 API Key 写入项目目录或日志；只存 `%LOCALAPPDATA%/ManjuRecut/secrets.json`（权限 600），日志脱敏。
3. `probe` 只做 `GET /models`（或 `/v1/models`），**不发推理请求**，避免产生费用。

### 2.9 BGM / 曲库条目

| 字段 | 值 |
|---|---|
| `id` | `bgm.local-library` |
| `kind` | `local-model`（此处指本地数据资产） |
| `capabilities` | `bgm.select` |
| `requires` | `{ "disk_gb": 2, "formats": ["mp3", "wav", "m4a"] }` |
| `probe` | 统计曲目数 + 索引文件 `features/bgm_features.json` 是否存在且可解析 |
| `provision` | 用户选择目录导入；**本应用不分发任何曲库** |
| `license` | `NOASSERTION`（用户自备）；UI 必须提示"商用需自行确认曲库授权" |
| 质量字段 | 每曲记录 `bpm/key/energy/valence`（离线特征），用于按段落情绪匹配 |

---

## 3. Probe 状态机

### 3.1 状态图

```
                    ┌──────────────┐
       首次/重置 ──> │   MISSING    │
                    └──────┬───────┘
                           │ 发现部分文件/服务存在
                           ▼
                    ┌──────────────┐  下载/安装   ┌──────────────┐
                    │   PARTIAL    │────────────> │ DOWNLOADING  │
                    └──────┬───────┘              └──────┬───────┘
                           │ 全部就绪                     │ 完成
                           ▼                             ▼
   ┌────────────┐    ┌──────────────┐  校验失败   ┌──────────────┐
   │INCOMPATIBLE│<───│    READY     │<────────────│  VERIFYING   │
   └────────────┘    └──────┬───────┘             └──────┬───────┘
        │  环境变化           │ 能力受限                    │ 需要写配置
        │                   ▼                            ▼
        │            ┌──────────────┐             ┌──────────────┐
        │            │   DEGRADED   │             │ CONFIGURING  │
        │            └──────┬───────┘             └──────┬───────┘
        │                   │ 恢复                         │
        │                   └──────> READY               │
        ▼                                                ▼
   ┌──────────────┐                               ┌──────────────┐
   │   FAILED     │<──────────────────────────────│  (任何环节)  │
   └──────────────┘        不可恢复错误            └──────────────┘
```

> 说明：`READY` 是唯一允许直接执行业务的状态；`DEGRADED` 允许执行但必须带 `degraded=[...]` 标记；其余状态对外一律返回 `409`（§5.4）。

### 3.2 九状态判定表

| 状态 | 判定条件（按顺序短路） | UI 展示 | 允许的动作 |
|---|---|---|---|
| `MISSING` | probe 目标不存在（无文件/无进程/无端点） | 灰卡 + "未安装" + 体积/许可摘要 | probe、provision、查看许可、跳过 |
| `PARTIAL` | 存在但缺关键件：权重文件数 < `min_files`、或 ffmpeg 缺 filter、或服务在但引擎未加载 | 黄卡 + "缺 N 个文件/引擎未加载" + 明细 | probe、provision（续传）、打开目录、强制重检 |
| `READY` | probe 成功 + 校验通过 + 版本满足 +（GPU 需求满足） | 绿卡 + 版本/延迟/显存占用 | 使用、probe、重配、停用 |
| `INCOMPATIBLE` | 平台/架构/驱动/版本不满足；或 `license.commercial_ok=false` 且用户选商用模式 | 红卡 + 明确原因码（`os`/`arch`/`driver`/`version`/`license`） | 查看原因、换 provider、反馈；**不可** provision |
| `DEGRADED` | 可运行但受限：VRAM 不足、CPU-only、网络受限（edge TTS 离线）、缺 ducking filter | 橙卡 + `degraded` 列表 + 预计影响 | 使用（带标记）、调低参数、切换 provider |
| `DOWNLOADING` | 有活跃下载任务 | 进度条 + 速度/剩余 + 取消 | 取消（回滚）、暂停、查看日志 |
| `VERIFYING` | 下载完成，正在校验 sha256/文件数/可加载 | 进度条（不确定态）+ "校验中" | 取消（回滚） |
| `CONFIGURING` | 需要写配置/同意许可/设环境变量 | 表单 + 许可全文链接 | 提交、取消 |
| `FAILED` | 上述之外的可恢复/不可恢复错误（校验不符、解压失败、端口占用、权限） | 红卡 + 错误码 + "查看日志" | 重试、回滚、导入本地副本、反馈 |

### 3.3 判定算法（规格，非实现）

```
probe(provider):
  1. 环境闸门: os/arch 不匹配            -> INCOMPATIBLE(reason=platform)
  2. 运行时依赖: runtime 未安装          -> MISSING
     已安装但版本 < min                  -> INCOMPATIBLE(reason=version)
  3. 端点探测（http/exec）:
     超时/拒绝                          -> MISSING(retry=1, 1.5s)
     通但 expect 不匹配                  -> PARTIAL(reason=engine_not_loaded)
  4. 权重探测:
     目录不存在                          -> MISSING
     文件数 < min_files                  -> PARTIAL(reason=weights_incomplete)
     sha256 不符                         -> FAILED(code=RECUT-2003)
  5. 能力闸门:
     GPU 必须但不可用                    -> INCOMPATIBLE(reason=gpu)
     GPU 可用但 VRAM < min               -> DEGRADED(reason=vram)
     缺可选 filter/特性                  -> DEGRADED(reason=feature)
     网络必须但离线                      -> INCOMPATIBLE(reason=offline)
  6. 许可闸门:
     consent_required 且未同意           -> CONFIGURING(reason=license)
     commercial_ok=false 且项目为商用     -> INCOMPATIBLE(reason=license)
  7. 全部通过 -> READY
```

补充规则：
- **probe 幂等**：同一 provider 在 5 s 内重复 probe 直接返回缓存（`var/state/providers.state.json`）。
- **probe 无副作用**：不得创建目录、不得下载、不得启动模型；只允许读文件、读版本、读端点。
- **降级不静默**：`DEGRADED` 的每一项都必须有 `reason` + `impact` 文案，前端不得只显示橙色。
- **状态写入竞态**：provision 期间 probe 返回 `DOWNLOADING/VERIFYING`，不允许被旧缓存覆盖（带 `job_id` 校验）。

### 3.4 UI 契约

每个 provider 卡片必须有：`状态徽标`、`一句原因`、`主按钮`（随状态变化）、`次按钮`（查看日志/目录/许可）、`最后探测时间`。
批量视图（能力视图）按 capability 分组展示"可用 provider 数 / 总 provider 数"，例如：
`配音：2 可用 / 6 已配置（其中 1 个降级）`。

---

## 4. Provisioner

### 4.1 三层来源（严格顺序）

| 顺序 | 来源 | 触发 | 说明 |
|---|---|---|---|
| 1 | **HF 官方** | 默认 | `https://huggingface.co/<repo>`；支持 `HF_TOKEN`（仅当模型 gated） |
| 2 | **hf-mirror** | 官方超时/403/用户选镜像 | `https://hf-mirror.com`；同一 `repo/revision/files`，仅换 host |
| 3 | **本地导入** | 前两者失败或离线 | 目录/zip；必须含 `manifest.sha256` 或用 `verify` 规则二次校验 |

切换规则：官方连续失败 2 次（超时 15 s 或 5xx）→ 自动切镜像，UI 提示"已切换镜像源"；镜像再失败 → 转本地导入引导。

### 4.2 流程

```
precheck → consent → plan → download(resume) → verify → configure → probe → READY
   │          │        │          │              │          │
   └─ 磁盘/VRAM 不足 → 直接拒绝（不进入下载）
```

### 4.3 预检（precheck）

| 检查 | 阈值 | 失败错误码 |
|---|---|---|
| 可用磁盘 | ≥ `disk_gb × 1.15`（留 15% 解压余量） | `RECUT-2002` |
| 目标目录可写 | 能创建并删除临时文件 | `RECUT-2006` |
| VRAM | `min_vram_gb`（GPU 必需时）；不可用则提示"将使用 CPU/降级" | `RECUT-2005` |
| 网络 | 官方/镜像 HEAD 可达（离线模式跳过） | `RECUT-2004` |
| 端口 | Voicebox/Tela 端口未被占用 | `RECUT-2007` |
| 路径 | 目标路径总长 < 240 字符（Windows） | `RECUT-2008` |

### 4.4 下载与断点续传

- 单文件用 HTTP `Range` 续传；分片大小 8 MB；并发 1（避免触发限流）。
- 断点信息写 `var/downloads/<provider_id>.json`：`{url, etag, bytes_done, total, sha256, updated_at}`。
- 支持"暂停/继续/取消"；取消即删除临时文件（除非用户勾选"保留分片"）。
- 速度与剩余时间写入任务队列（§6.2），前端 1 s 轮询。

### 4.5 校验

| 层 | 做法 | 失败 |
|---|---|---|
| 字节数 | `total` 与实际一致 | `RECUT-2003` |
| 哈希 | `manifest.sha256` 逐文件（缺失时用 HF 的 `etag` 兜底） | `RECUT-2003` |
| 文件数 | ≥ `min_files` 且必需文件名在列 | `RECUT-2003` |
| 可加载 | `verify.loadable_check`（HTTP `/health` 或本地 `--dry-run`） | `RECUT-2009` |

校验通过后写 `models/<provider_id>/<version>/.verified.json`（含 `sha256_manifest`、`verified_at`、`probe_snapshot`）；后续 probe 见到该文件可跳过全量哈希，只做存在性检查。

### 4.6 License 同意

- 首次 provision 必须弹许可页：`spdx`、`weights_license`、`commercial_ok`、官方链接、**本地保存位置**。
- 同意记录写 `var/state/consents.json`：`{provider_id, license_hash, accepted_at, app_version}`；`license_hash` 变化需重新同意。
- `commercial_ok=false` 的模型（如 OmniVoice）：需输入"非商用"确认短语，且项目 `project.json` 打 `non_commercial=true`，导出时强制加标记（§6.8）。

### 4.7 代理 / 离线

- 配置项：`network.mode ∈ {auto, proxy, offline}`、`network.proxy`、`network.mirror ∈ {auto, hf, hf-mirror, none}`。
- `offline` 模式下：provision 只允许 `local` 来源；`tts.edge`/`llm.openai-compatible` 直接 `INCOMPATIBLE(reason=offline)`。
- `proxy` 只影响下载与 LLM 请求，不影响 `127.0.0.1` 本地服务。
- 镜像域名可配置，避免硬编码。

### 4.8 失败回滚

| 阶段 | 回滚动作 |
|---|---|
| 下载中 | 删临时分片（或保留，按用户选择）；状态回 `PARTIAL/MISSING` |
| 校验失败 | 删除已下载文件，保留 `.failed.json` 记录原因；状态 `FAILED` |
| 配置中 | 还原 `providers.user.json` 备份（`.bak`） |
| 已 READY 后被新版本替换 | 旧版本目录保留为 `<version>.prev`，失败自动切回 |

**任何回滚都不得删除用户手动导入的模型目录**，只删本应用下载的受管目录 `models/`。

---

## 5. 路由

### 5.1 节点声明能力

每个节点在 `pipeline_manifest` 等价物中新增 `needs` 字段：

```jsonc
{ "id": "s7_synth", "needs": ["tts.synthesize"], "optional": false,
  "fallback_policy": "chain",       // chain | block | degrade
  "prefer": ["tts.qwen3-0.6b"] }
```

规则：
1. `needs` 为空表示纯计算节点（如 `s9_verify`）。
2. 一个节点可声明多个能力，全部满足才可执行（AND）。
3. 节点的 `prefer` 只是偏好，最终由 router 按 §5.2 打分决定。

### 5.2 选择算法

```
候选 = 所有满足 needs ⊆ capabilities 的 provider
候选 = 过滤 status ∈ {READY, DEGRADED}
候选 = 过滤 limits 与输入规模冲突（max_chars/并发/时长）
排序键（字典序）:
  1. prefer 命中（显式偏好优先）
  2. status READY > DEGRADED
  3. quality（项目语言对应的 mos/cer；unknown 排后）
  4. cost（本地 < 云；免费 < 付费）
  5. latency
  6. id 字典序（**保证确定性**）
选中后写入 `state.routing[node_id] = {provider_id, reason, at}`
```

**确定性要求**：同一项目、同一输入、同一 provider 状态集合，必须选出同一 provider；禁止随机。

### 5.3 fallback 链

- provider 级：`fallback: ["tts.kokoro", "tts.edge"]`，按序尝试；每个失败记 `reason` 后继续。
- 节点级：`fallback_policy=degrade` 时，允许"无 provider 也执行"，但输出必须带 `degraded`（例如无 BGM 就出无 BGM 版本）。
- **禁止跨能力回退**：`tts` 失败不得回退到 `asr`。
- 链上限 3 跳，防环（A→B→A 直接判 `RECUT-5001`）。

### 5.4 阻塞 / 降级矩阵

| 能力 | 缺失时 | 可降级为 | 用户可见结果 |
|---|---|---|---|
| `tts.synthesize` | 节点阻塞 | `tts.edge`（联网）；再不行 → 静音 + 字幕 | 有字幕无配音，`degraded=no_tts` |
| `asr.words` | 阻塞词级 | 句级字幕（按标点切） | `degraded=no_word_ts` |
| `llm.json` | `script` 入口阻塞 | 人工填写模板 | 需用户输入 |
| `video.generate` | `visual.gen` 阻塞（**生成必须 Tela**） | 用户显式 `allow_degraded=true` → 纯剪辑（复用原片镜头） | `degraded=no_gen` + 导出清单标注；未显式允许则 `409 RECUT-6001` |
| `image.generate` | `g_img` 阻塞 | 跳过图生图，直接用已选帧 | `degraded=no_img` |
| `audio.mix` | 阻塞 | 单轨直出 | `degraded=no_mix` |
| `edit.export` | **全阻塞** | 无 | 不可出片 |

HTTP 语义：provider 不可用时，业务接口返回 `409 RECUT-5001`，body 带 `{capability, tried:[...], next_actions:[...]}`。

---

## 6. 八个入口

> 统一前缀 `/api`；统一响应包装 `{ok, data, error:{code,message,detail}, degraded[], routing}`。
> 统一错误码见附录 A。所有写操作要求 `If-Match: <revision>`（沿 `EDIT_PROTOCOL.md` §2），冲突返回 `409 RECUT-7001`。

### 6.1 capabilities

| 项 | 内容 |
|---|---|
| 目的 | 列出 provider 与状态；供 UI 与 Agent 决策 |
| 输入 | `GET /api/capabilities?capability=tts.synthesize&refresh=0` |
| 输出 | `ProviderView[]`（id/name/status/reason/degraded/capabilities/quality/cost/actions） |
| Schema | `schemas/capability.view.json` |
| 错误码 | `RECUT-1001` 未知 capability、`RECUT-1002` probe 超时 |
| 依赖 | 注册表、probe 缓存 |
| 验收 | 冷启动 2 s 内返回；6 个 TTS 均有状态；无 GPU 时 `video.tela=INCOMPATIBLE` 且有原因码 |

### 6.2 provision

| 项 | 内容 |
|---|---|
| 目的 | 把 provider 变为可用；管理下载任务 |
| 输入 | `POST /api/provision {id, source:"auto\|hf\|mirror\|local", accept_license:bool, local_path?}`；`GET /api/provision/{job_id}`；`POST /api/provision/{job_id}/{pause\|resume\|cancel}` |
| 输出 | `Job{job_id, provider_id, phase, bytes_done, bytes_total, speed_bps, eta_s, error}` |
| Schema | `schemas/provision.job.json` |
| 错误码 | `RECUT-2001` 未同意许可、`2002` 磁盘不足、`2003` 校验失败、`2004` 离线无副本、`2005` VRAM 不足、`2006` 目录不可写、`2007` 端口占用、`2008` 路径过长、`2009` 不可加载 |
| 依赖 | §4 全部 |
| 验收 | ① 断网 + 已有本地副本 → `READY`；② 下载到 50% 杀进程重启 → 从断点续传且字节数不回退；③ 篡改一个文件 → `FAILED/RECUT-2003` 且临时目录被清理 |

### 6.3 ingest

| 项 | 内容 |
|---|---|
| 目的 | 导入原片，产出五轨拆解与契约 |
| 输入 | `POST /api/ingest {project_id, sources:[{path, role:"main\|broll"}], options:{asr:"auto", demucs:bool}}` |
| 输出 | `{contract:{fail:0,warn:n}, tracks:{v:a:t:rms}, duration_s, scenes:n}`，并写 `SOURCES` 表 |
| Schema | `schemas/ingest.result.json` |
| 对应节点 | `s0_video`、`s0_audio`、`s0_text`、`s0_rms`、`roots`、`s0_assemble`、`s0_review`、`contract` |
| 错误码 | `RECUT-3001` 编码不支持、`3002` 无音轨、`3003` ASR 失败、`3004` 时长超限（>30 min） |
| 依赖 | `media.probe`、`media.scene-detect`、`asr.transcribe`、`asr.words` |
| 验收 | 3 分钟 mp4 → 五轨产物齐全 + `contract` 0 FAIL；重复 ingest 同文件不重复拷贝（按 sha256 去重） |

### 6.4 script

| 项 | 内容 |
|---|---|
| 目的 | 选材、六拍结构、双轨剧本、禁词与去 AI 味 |
| 输入 | `POST /api/script {project_id, episode, mode:"design\|write\|convert", brief?}` |
| 输出 | `{episode, md_path, artifact_path, profanity:{hits:[]}, deai:{score,issues:[]}}` |
| Schema | `schemas/script.result.json` |
| 对应节点 | `b0b1`、`b2_write`、`b2_convert`、`b2_profanity`、`b2_deai` |
| 错误码 | `RECUT-4001` LLM 不可用、`4002` JSON schema 校验失败、`4003` 禁词命中（warning 级）、`4004` 无 `episode` 元信息 |
| 依赖 | `llm.json`（`design/write`）、无（`convert/profanity/deai` 纯本地） |
| 验收 | `b2_convert` 产物可被 `b3` 读取；`deai` 0 error；同一 brief 两次生成结构一致（字段级） |

### 6.5 voice

| 项 | 内容 |
|---|---|
| 目的 | 音色分配、配音计划、合成、实测回写、SRT |
| 输入 | `POST /api/voice/plan {project_id, episode}`；`POST /api/voice/synth {project_id, unit_ids?, provider?}`；`POST /api/voice/measure`；`POST /api/voice/srt {project_id, mode:"sentence\|words"}` |
| 输出 | `A01_narration.json`（扩展字段）、`audio/<unit_id>.wav`、`SUB_subtitles.srt`、`measure:{offset_ms, drift_pct}` |
| Schema | `schemas/a01.event.json`、`schemas/subtitle.cue.json` |
| 对应节点 | `s7_calibrate`、`s7_voices`、`s7_plan`、`s7_synth`、`s7_measure`、`s7_atempo`、`s9_voice`、`s7_measure2` |
| 错误码 | `RECUT-5001` 全链失败、`5002` 文本超长、`5003` 音色不存在、`5004` 克隆授权缺失、`5005` 时长偏差超阈值 |
| 依赖 | `tts.synthesize`、`asr.words`（词级可选）、`audio.loudnorm` |
| 验收 | 5 句 → 5 wav + 1 srt；每句 `|实测 − 计划| / 计划 ≤ 8%`；重复合成命中缓存（0 次网络/推理） |

A01 扩展字段（全部可选，向后兼容）：

```jsonc
{
  "id": "a01_0007",
  "unit_id": "u_0031",            // 关联 V01
  "src": "tts",
  "text": "他抬起头，看见门外站着一个人。",
  "duration_plan_s": 4.2,
  "duration_actual_s": 4.31,
  "t0": 12.4,
  "at": "narration",
  "sentence_idx": 7,
  "voice_id": "v_narrator_cn_f",  // -> data/<project>/voices/v_narrator_cn_f.json
  "engine": "tts.qwen3-0.6b",
  "rate": 1.0,                    // 后处理变速，非模型参数
  "instruct": "低声、克制",         // 仅 tts.instruct 支持时下发，否则报 5006
  "language": "zh",
  "audio": "audio/u_0031.wav",
  "audio_sha256": "…",
  "words": [{"w":"他","t":0.0,"d":0.18}],   // 派生只读，禁止手改
  "degraded": []
}
```

### 6.6 visual

| 项 | 内容 |
|---|---|
| 目的 | 选镜、分镜增强、生成、探测回写、超分 |
| 输入 | `POST /api/visual/scout {project_id, threshold?:0.30}`；`POST /api/visual/shot-design`；`POST /api/visual/fx`；`POST /api/visual/gen {unit_ids, anchor_mode}` |
| 输出 | `scenes.json{scene_id,start,end,thumbs[]}`、`b3.json{pairs[]}`、`b4.json`、`_gen/*.mp4` + `probe.json` |
| Schema | `schemas/scene.list.json`、`schemas/b3.pair.json` |
| 对应节点 | `b3`、`b4`、`g_frame`、`b4_anchor`、`g_prompt`、`g_img`、`g_select`、`g_video`、`g_probe`、`g_framerate`、`g_upscale` |
| 错误码 | `RECUT-6001` Tela 不可用、`6002` VRAM 预算不足、`6003` 队列已满、`6004` 锚点缺失、`6005` 生成超时、`6006` 参数不被引擎接受、`6007` 端口冲突（非 Tela 占用） |
| 依赖 | `media.scene-detect`、`media.contact-sheet`、`video.generate`、`image.generate`（**后两者只能由 Tela 提供**） |
| 验收 | ① 1 条素材 → `scenes.json` 镜数 > 0 + 9 宫格 PNG；② `b3` 的 `pairs` 去重镜数 > 0；③ 无 Tela → `visual/gen` 返回 `409 RECUT-6001`，`edit/export` 不受影响；④ 有 Tela 但缺 `video.generate` → `PARTIAL`，`gen` 直接拒绝而非降级成图片 |

### 6.7 edit

| 项 | 内容 |
|---|---|
| 目的 | 9 轨时间轴编辑（现有能力）+ 补齐 `speed/crop/subtitle` |
| 输入 | 现有 `/api/timeline`、`/api/edit/*`；新增 `POST /api/edit {op:"set_speed"\|"set_crop"\|"upsert_subtitle", ...}` |
| 输出 | 新 `revision`、`timeline` 快照、`.edit_log.jsonl` 追加 |
| Schema | `docs/EDIT_PROTOCOL.md` §2 白名单扩展 |
| 对应节点 | 无（人工环）；为 `s9_plan` 提供输入 |
| 错误码 | `RECUT-7001` revision 冲突、`7002` 白名单外字段、`7003` 时间越界、`7004` 轨道不存在 |
| 依赖 | 无（纯本地；ffmpeg 仅用于预览） |
| 验收 | `set_speed` 后 `V01.units[].speed` 变化且 `duration = src_dur / speed`；`upsert_subtitle` 生成 `SUB_subtitles.json` 且 SRT 可导出；undo 恢复 revision 且 `.bak` 存在 |

### 6.8 export

| 项 | 内容 |
|---|---|
| 目的 | 铺轨、混音、出片、质检、交付清单 |
| 输入 | `POST /api/export {project_id, platform:"douyin\|kuaishou\|bilibili\|custom", mode:"preview\|final", allow_degraded:bool}` |
| 输出 | `out/<project>_<platform>.mp4`、`manifest.json{sha256,files[],qc}`、`qc.json`、`srt`（如需） |
| Schema | `schemas/export.manifest.json` |
| 对应节点 | `params_adapt`、`s9_plan`、`s9_sfx`、`s9_cards`、`s9_bgm`、`s9_verify`、`s9_compile`、`s9_qc`、`audit` |
| 错误码 | `RECUT-8001` QC 硬门失败（附子码）、`8002` ffmpeg 缺失、`8003` 时长偏差 >0.15 s、`8004` 缺 BGM 且未允许降级、`8005` 非商用项目试图商用导出 |
| 依赖 | `audio.mix`、`audio.loudnorm`、`edit.export`、`media.probe` |
| 验收 | ① 成片时长与 timeline 差 ≤ 0.15 s；② `audit` 0 FAIL；③ `manifest.sha256` 可复算；④ 阻断：删掉一条 BGM 且 `allow_degraded=false` → `8004` |

QC 三项硬指标（先做这三项，其余 warn）：
1. 黑帧：任意连续 ≥ 0.5 s 全黑；
2. 冻结帧：任意连续 ≥ 3 s 画面 SSIM > 0.995；
3. 静音：人声段 RMS < −50 dBFS 且时长 ≥ 1 s。

---

## 7. 与现有 8 模块 / 41 节点映射

### 7.1 模块 ↔ 节点

| # | 入口/模块 | 节点（原版 41） | 数量 | 状态 |
|---|---|---|---|---|
| 0 | `capabilities` + `provision` | 无（新能力层） | 0 | **新增 M0** |
| 1 | `ingest` | `s0_video`、`s0_audio`、`s0_text`、`s0_rms`、`roots`、`s0_assemble`、`s0_review`、`contract` | 8 | 已有实现，补 provider 化 |
| 2 | `script` | `b0b1`、`b2_write`、`b2_convert`、`b2_profanity`、`b2_deai` | 5 | 已有，接 `llm.json` |
| 3 | `voice` | `s7_calibrate`、`s7_voices`、`s7_plan`、`s7_synth`、`s7_measure`、`s7_atempo`、`s9_voice`、`s7_measure2` | 8 | **改造重点（M3）** |
| 4 | `visual` | `b3`、`b4`、`g_frame`、`b4_anchor`、`g_prompt`、`g_img`、`g_select`、`g_video`、`g_probe`、`g_framerate`、`g_upscale` | 11 | 已有，生成统一经 `recut/providers/tela.py` |
| 5 | `edit` | 无（人工环），产出供 `s9_plan` | 0 | 已有编辑器，补算子 |
| 6 | `export` | `params_adapt`、`s9_plan`、`s9_sfx`、`s9_cards`、`s9_bgm`、`s9_verify`、`s9_compile`、`s9_qc`、`audit` | 9 | 已有，补 manifest/QC |
| 合计 | — | — | **41** | — |

### 7.2 扩 M3 还是新增模块

| 变更 | 归属 | 说明 |
|---|---|---|
| provider 注册表 + probe + router | **新增 `recut/providers.py`** | 现 `tela_bridge.py`/`tela_process.py` 收敛为 provider 子模块 |
| **Tela 适配层** | **新增 `recut/providers/tela.py`** | 端口发现/分配、健康检查、能力映射、队列/暂停/取消、参数编组（§2.5）；**不改 Tela 源码** |
| provisioner | **新增 `recut/provision.py`** | 下载/校验/续传/回滚 |
| TTS/ASR 适配 | **新增 `recut/providers/voicebox.py`**、`recut/providers/edge_tts.py` | 均为 HTTP，不引包 |
| 字幕渲染 | **新增 `recut/subtitle.py`** | 句级/词级 → SRT/VTT |
| 混音/ducking | **新增 `recut/mix.py`** | ffmpeg filter graph |
| 选镜 | **新增 `recut/scout.py`** | ffmpeg `scdet` + 9 宫格 |
| 十轨↔6 文件 | **新增 `recut/derive.py`** | 见 §7.3 |
| 任务队列 | **新增 `recut/tasks.py`** | 见 §6.2 |
| 现有 `schema.py`/`store.py` | **扩展** | 只加可选字段，不改既有必填 |
| 现有 `edit.py` | **扩展** | 加 3 个算子，白名单同步 |

### 7.3 十轨 ↔ 6 文件适配层

**位置**：`manju-recut-console/recut/derive.py`（读原版 ten-track → 写本应用 6 文件）；反向投影在 `recut/export_projection.py`（可选，用于回写原版）。

单向原则：**原版 JSON 是只读输入**；本应用 6 文件是唯一可写真源；`derive` 只在项目首次导入或缺文件时运行，之后由 `revision` 管理。

| 原版轨 | 原版字段（证据：`s9_compile.py`） | 本应用落点 | 映射规则 |
|---|---|---|---|
| `V01_视频轨.json` | `events[]{id,lens,src,src_t0,src_dur,dur,t0,speed,jitter,trimmed}` | `V01_cuts.json` → `units[]{unit_id,lens_id,src,src_in_s,src_out_s,t0,dur,speed}` | `unit_id←id`、`lens_id←lens`、`src_in_s←src_t0`、`src_out_s←src_t0+src_dur`、`speed←speed??1.0`；`jitter/trimmed` 存 `_src_meta` 保留 |
| `A01_旁白轨.json` | `{id,src,text,dur,t0,at,sentence_idx}` | `A01_narration.json` → `events[]` | 同名直传；新增 `voice_id/engine/rate/words/audio` 由本应用写 |
| `A02_BGM轨.json` | `{id,in_s,out_s,gain,fade,duck}` | `A02_bgm.json` | 直传；`duck` 补齐实现（§6.8） |
| `A03_SFX轨.json` | `{id,at,src,in_s,out_s,gain}` | `A03_sfx.json` | 直传 |
| `A04_卡点音效.json` | `{id,at,src,gain}` | `A04_beat_sfx.json` | 直传 |
| `KFN_关键帧.json` | `{id,target,prop,keys[{t,v,ease}]}` | `B4_events.json` → `kfn[]` | `target+prop` 映射为 `kind`（`scale/opacity/position`）；`keys` 原样保留在 `raw_keys`，预设轨只读展示 |
| `TRN_转场.json` | `{id,at,type,dur,src_t}` | `B4_events.json` → `trn[]` | 直传；`at` 夹取到相邻 unit 边界（沿 `EDIT_PROTOCOL.md` §4） |
| `FX_特效轨.json` | `{id,at,type,dur,params}` | `B4_events.json` → `fx[]` | 直传 |
| `FLT_滤镜轨.json` | `{id,at,type,intensity}` | `B4_events.json` → `flt[]` | 直传 |
| `SUB_字幕轨.json` | `{id,start,end,text}` | **新增 `SUB_subtitles.json`** | 直传；无该文件时由 `A01` + `asr.words` 生成 |
| `CARD_卡片轨`（若启用） | `s9_cards` 产物 | **新增 `C01_cards.json`**（待定） | 首版只读展示；是否并入 `B4.fx` 需按实际 compile 输出确认 |

**契约缺口的三条硬规则**：
1. **不许猜**：`derive` 遇到未知字段写 `_unknown` 而不是丢弃，并在 `derive.report.json` 列出。
2. **不许静默空轴**：若 `V01` 解析出 0 个 unit，直接 `RECUT-3005` 失败，不生成空项目。
3. **单位统一**：内部一律秒（float），原版的帧号/毫秒在 `derive` 入口转换并记录 `source_unit`。

### 7.4 API 增量

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/capabilities` | §6.1 |
| POST | `/api/provision` | §6.2 |
| GET | `/api/provision/{job_id}` | §6.2 |
| POST | `/api/ingest` | §6.3（可先薄封装现有 ingest） |
| POST | `/api/script` | §6.4 |
| POST | `/api/voice/plan\|synth\|measure\|srt` | §6.5 |
| POST | `/api/visual/scout\|shot-design\|fx\|gen` | §6.6 |
| POST | `/api/export` | §6.8 |
| GET | `/api/tasks`、`GET /api/tasks/{id}` | 统一任务视图（含 provision/export/synth） |

约束：所有接口返回 `degraded[]`；所有写接口要求 `If-Match`；不允许 GET 产生副作用。

---

## 8. 本地封装

### 8.1 目录

```
manju-recut-console/
  console_server.py            # HTTP 入口（127.0.0.1）
  launcher.py                  # 桌面启动器：单实例/端口/自检/起后端/pywebview 窗口/退出清理
  desktop.py                   # （可选拆分）窗口生命周期与 WebView2 探测；launcher 保持薄
  config.json                  # 随包默认（只读）
  config.local.json            # 用户覆盖（gitignore）
  providers/builtin.json       # 能力注册表（随包）
  schemas/                     # JSON Schema（随包）
  recut/                       # 业务（现 11 文件 + 新增 9 模块，含 providers/ 子包）
  web/                         # 单页前端（只在桌面壳内加载；`--browser` 调试时由系统浏览器加载）
  skills/manju-recut/SKILL.md  # Agent Skill 声明
  third_party/                 # ffmpeg 等（download-only，不入库）
  data/<project>/              # 项目真源（6 文件 + 扩展）
    timeline/
    audio/
    voices/<voice_id>.json + refs/*.wav
    cache/tts/<sha256>.wav
    out/
  models/<provider_id>/<version>/   # 受管模型（gitignore）
  var/
    logs/app-YYYYMMDD.jsonl
    state/providers.state.json
    state/consents.json
    downloads/
    tmp/
```

### 8.2 启动器（桌面端）

| 步骤 | 行为 | 失败处理 |
|---|---|---|
| 1 | **WebView2 探测**（注册表/`msedgewebview2.exe`） | 缺失 → 原生提示框（§8.2.2），可选择"浏览器调试模式"或退出 |
| 2 | **单实例**：命名互斥量 + `var/state/app.lock` | 已运行 → 把已有窗口前置（`SetForegroundWindow`）并退出，不新开后端 |
| 3 | 端口：17920 起，占用则 +1（最多 +20） | 全占用 → 弹窗让用户填 |
| 4 | 环境自检：Python 版本、ffmpeg、数据目录可写 | 缺 ffmpeg → 窗口内引导页（不是浏览器） |
| 5 | 启动 `console_server.py`（子进程） | 3 s 内 `/health` 不通 → 收集 stderr，原生错误框 + "查看日志" |
| 6 | **pywebview 打开窗口** `http://127.0.0.1:<port>/`（`gui="edgechromium"`） | 创建窗口失败 → 回退提示（§8.2.2），**不静默白屏** |
| 7 | 进入主循环（窗口关闭事件 → 优雅退出） | 见 §8.2.1 |
| 8 | 退出：`POST /api/shutdown` → 等 ≤10 s → kill 子进程 → 删锁 | 残留进程清理 + 下次启动自检 |

`--browser` 仅调试：跳过第 6 步，用 `webbrowser` 打开；同时在后端日志打 `DEBUG_BROWSER_MODE`。发布包不建快捷方式指向该参数。

#### 8.2.1 窗口与生命周期

| 项 | 规格 |
|---|---|
| 尺寸 | 启动 1440×900；最小 1180×720；恢复上次尺寸/位置/最大化（`var/state/window.json`） |
| 位置 | 多显示器时若上次坐标不在任何屏幕内 → 居中到主屏 |
| 关闭（无任务） | 直接走退出流程；不弹确认 |
| 关闭（有任务） | 确认框："有 N 个任务进行中，退出将中断（导出任务建议等待）"，按钮：取消 / 后台继续（最小化）/ 强制退出 |
| 后台继续 | 仅最小化窗口，后端与任务继续；托盘图标为可选开关（默认关），开启后可从托盘恢复 |
| 崩溃恢复 | 异常退出后，下次启动检测 `app.lock` 残留 → 清理并提示"上次异常退出，已恢复" |
| 单实例聚焦 | 第二次启动只激活已有窗口；若窗口最小化则还原 |

#### 8.2.2 WebView2 缺失回退

检测顺序：① 注册表 `HKLM/HKCU\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`；② `%ProgramFiles(x86)%\Microsoft\EdgeWebView\Application\*\msedgewebview2.exe`；③ `webview2` Python 包自带检测。

缺失时弹原生对话框（`ctypes.windll.user32.MessageBoxW`，不依赖 GUI 框架）：

```
标题：需要 Microsoft Edge WebView2 运行时
正文：本应用使用系统 WebView2 显示界面，当前系统未安装（或版本过旧）。
      · 安装后重启本应用（推荐）
      · 或以浏览器模式打开（仅调试，功能一致但不支持窗口记忆）
按钮：[打开下载页] [浏览器模式打开] [退出]
```

规则：
- **不允许**自动下载安装 WebView2（需管理员权限，且属于系统级变更）；
- 选择浏览器模式后，本次会话标记 `shell=browser`，UI 顶部显示黄色提示条；
- WebView2 安装后无需改配置，下次启动自动走桌面窗口。

### 8.3 配置

| 键 | 默认 | 说明 |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `17920` | 不允许改成 `0.0.0.0`（除非显式 `--lan`，且提示风险） |
| `paths.models` | `models` | 可指向外置盘 |
| `paths.data` | `data` | 同 |
| `network.mode` | `auto` | `auto/proxy/offline` |
| `network.mirror` | `auto` | `auto/hf/hf-mirror/none` |
| `routing.prefer` | `{}` | 节点→provider 偏好 |
| `limits.max_concurrent_heavy` | `1` | 防显存打爆 |
| `ui.theme` / `ui.lang` | `auto` / `zh` | 三语文案 |
| `ui.shell` | `desktop` | `desktop`（pywebview 原生窗口）；`browser` 仅调试等价于 `--browser` |
| `ui.tray` | `false` | 关闭窗口时是否驻留托盘（默认关） |
| `tela.base_url` | `http://127.0.0.1:17860` | 留空则自动扫描 `17860-17879` |
| `tela.autostart` | `false` | 为 `true` 时由本应用分配端口并拉起 Tela（不改其源码，只传 `--port`） |
| `tela.launch_timeout_s` | `20` | 拉起 Tela 的等待上限 |

配置合并：`config.json` ← `config.local.json` ← 环境变量（`RECUT_*`）← 命令行。

### 8.4 日志

- 格式：JSONL，字段 `ts/level/module/event/duration_ms/error_code/detail`。
- 分文件：`app-*.jsonl`、`provision-*.jsonl`、`pipeline-*.jsonl`。
- 脱敏：`api_key`、`token`、绝对路径中的用户名 → `***`；**禁止**记录完整请求体中的文本（只记长度与 sha256 前 8 位）。
- 轮转：单文件 10 MB，保留 7 天；`var/logs` 可在 UI 一键导出 zip（脱敏后）。

### 8.5 模型目录

- 只读：`models/` 在校验通过后设只读（Windows 用 ACL，失败则记录警告）。
- 版本共存：`models/<id>/<version>/`；`current` 为软链接/文本指针，失败可切回 `.prev`。
- 迁移：设置页支持"更改模型目录"，迁移时校验 sha256，不全则重下。

### 8.6 便携包 / 安装包

| 形态 | 内容 | 体积目标 |
|---|---|---|
| **便携版 zip** | `python_embeded/` + **`pywebview`（含 pythonnet/clr-loader）** + 应用 + `third_party/ffmpeg/`（可选）+ 无模型 | < 140 MB |
| **安装包**（可选，Inno Setup） | 同上 + 开始菜单 + 卸载 + 关联 `.mrcproj` + 可选"安装 WebView2（检测缺失时）" | < 170 MB |
| 模型 | **一律不随包**，首启引导 provision | — |

规则：
- 便携版不得写注册表；配置写包内 `config.local.json` 或 `%LOCALAPPDATA%`（按是否可写自动选）。
- `pywebview` 版本锁定在 `third_party/wheels/`，不运行时 pip 安装；**只在 `launcher`/`desktop` 导入**，`recut/` 不得 import 它。
- 便携包启动脚本优先用内置 `python_embeded`，缺失才找系统 Python（并在窗口标题标注运行来源）。

### 8.7 更新策略

- 应用更新：检查 `manifest.json`（含版本、sha256、变更说明）→ 用户确认 → 下载 → 校验 → 覆盖（保留上一版 `app.prev`）→ 重启。
- **不静默更新**；**不自动更新模型**（模型更新走 provision，需再次同意许可）。
- 失败回滚：启动失败 2 次自动切 `app.prev` 并提示。

### 8.8 安全边界

| 项 | 规则 |
|---|---|
| 监听 | 默认仅 `127.0.0.1`；`--lan` 需显式且强制 token |
| CSRF | 写接口校验自定义头 `X-Recut-Token`（启动时随机生成，注入页面） |
| 路径 | 所有路径经 `project_dir()` 校验；禁止 `..`；符号链接不跟随 |
| 反序列化 | 只接受 JSON；模型只接受 `safetensors`/`gguf`/`onnx`，**禁止 pickle**（`*.pt`/`*.pth` 需 explicit unsafe 开关） |
| 子进程 | 参数数组传递，不拼 shell；ffmpeg 参数白名单 |
| 密钥 | 仅 `secrets.json`，权限 600；不进日志、不进项目目录、不进导出包 |
| 网络 | 无遥测；除 provision/LLM/edge 外不发请求；离线模式可全断 |
| 渲染面 | 窗口只允许加载 `http://127.0.0.1:<port>/`；外部链接先白名单再交给系统浏览器；**不暴露 `evaluate_js` 给页面**，前后端只走 HTTP |
| 导出 | `manifest.json` 不含绝对路径（只相对路径 + sha256） |

---

## 9. 两周实施计划

### 9.1 依赖顺序

```
P0 桌面壳(pywebview 窗口+单实例+WebView2 回退) ── 独立，可与 P1 并行
P1 注册表(schema+builtin) ──> P2 probe ──> P3 前端能力页
                                   │
P4 provisioner(下载/校验/续传) ─────┘
                                   │
P5 router+fallback ───────────────> P6 A01 扩展 + 音色档案
                                   │        │
                                   │        └─> P7 SRT（句级）
                                   │                  │
                                   └─> P8 voicebox 适配 + 缓存 ──> P9 ducking/母带
P2b Tela 适配层(端口/能力/队列/编组) ── 依赖 P2，供 P11 使用
P10 derive 十轨适配 + SUB 轨
P11 scout(scdet+宫格)
P12 tasks + export manifest + QC 三项
```

### 9.2 第一周

| 天 | 事项 | 产出 | 验收命令 |
|---|---|---|---|
| D1 | P0 桌面壳：pywebview 窗口 + 单实例 + WebView2 探测与回退 + 窗口记忆 | `launcher.py`/`desktop.py` | `python launcher.py` → 原生窗口打开（不弹浏览器）；再启一次 → 只前置窗口；改名注册表模拟缺失 → 弹出提示框 |
| D1 | P1 注册表：schema 定稿、`builtin.json`（6 TTS + Tela + ffmpeg + 4 ASR + 3 LLM + BGM） | `schemas/provider.schema.json`、`providers/builtin.json` | `python -c "import json;d=json.load(open('providers/builtin.json'));assert len(d['providers'])>=15"` |
| D2 | P2 probe：`http/exec/file` 三模式 + 状态缓存 + Tela 适配层骨架 | `GET /api/capabilities` 可用 | `curl -s localhost:17920/api/capabilities \| python -m json.tool`（6 个 TTS 均有 `status`） |
| D2 | P3 能力页：状态卡/原因/动作 | 前端能力页 | 手工：拔网线 → edge 显示 `INCOMPATIBLE(offline)`；停 Tela → `MISSING`；Tela 版本过低 → `INCOMPATIBLE(version_too_old)` |
| D3 | P4 provisioner：HF→镜像→本地、续传、校验、回滚 | `POST/GET /api/provision` | `pytest tests/test_provision.py`（新增：断点、篡改、离线三例） |
| D4 | P5 router：能力过滤 + 打分 + fallback | `state.routing` 落盘 | `python -m unittest tests.test_router -v`（同输入选同一 provider） |
| D5 | P6 A01 扩展 + 音色档案（`voices/*.json` + `consent`） | `schemas/a01.event.json`、档案读写 | `python -m unittest tests.test_a01_schema -v` |

### 9.3 第二周

| 天 | 事项 | 产出 | 验收命令 |
|---|---|---|---|
| D6 | P7 SRT 句级 + P8 voicebox 适配（`urllib`）+ 缓存 | `SUB_subtitles.srt`、`cache/tts/*.wav` | `python tools/make_srt.py --project demo > out/demo.srt`；二次合成 `0` 次请求（看日志） |
| D7 | P9 ducking + loudnorm（`sidechaincompress` + `loudnorm`） | `recut/mix.py`、`A02.duck` 生效 | `python -m unittest tests.test_mix -v`；`ffmpeg -i out.mp4 -af ebur128` 总响度 ∈ [−15,−13] |
| D8 | P10 derive 十轨→6 文件 + SUB 轨 | `recut/derive.py`、`derive.report.json` | `python tools/derive_check.py --project <real>` → `units>0`、`unknown=0`、`fail=0` |
| D9 | P11 scout（`scdet` + 9 宫格） + P12 tasks | `scenes.json`、`GET /api/tasks` | `python tools/scout.py --input sample.mp4 --out data/demo` → `scenes.json` 镜数 > 0 |
| D10 | P12 export manifest + QC 三项 + 全链路冒烟 | `manifest.json`、`qc.json` | `python -m unittest discover -s tests -q`（全绿）；`python tools/export_check.py --project demo` → 时长偏差 ≤ 0.15 s、audit 0 FAIL |

### 9.4 周验收（整体）

```
1) 冷启动：双击 launcher → 原生窗口（非浏览器）≤ 3 s 显示能力页；再启一次只前置窗口
2) 无 GPU：能力页 video.tela=INCOMPATIBLE，edit/export 仍可用
3) 断网：provision 只给本地导入；edge 标 INCOMPATIBLE；其余 READY 不受影响
4) 真实项目：derive 后 units>0，时间轴不空；改 1 句 → 只重跑该句
5) 出片：manifest.sha256 复算一致；QC 三项 0 硬失败
6) 生成：stop Tela → visual/gen 409；start Tela → READY 并可重跑成功
```

---

## 10. 风险清单

| # | 风险 | 等级 | 触发条件 | 缓解 |
|---|---|---|---|---|
| R1 | **License 冲突**（GPL 二进制 / 非商用权重） | 高 | 打包 Voicebox 二进制；启用 OmniVoice | 只调 HTTP；OmniVoice 默认禁用 + 商用导出拦截（`8005`） |
| R2 | **权重许可不明**（TADA/seed-vc/DiffSinger 等） | 高 | TADA 走 Llama-3.2 社区条款 | UI 展示原始链接；`consent_required`；不随包分发 |
| R3 | **模型体积/磁盘** | 中 | 用户装 1.7B + Chatterbox + Whisper | 预检 1.15× 余量；支持外置盘；单次只装必需 |
| R4 | **显存不足** | 高 | 8 GB 卡同时跑 Tela + TTS | `max_concurrent_heavy=1`；VRAM 预检；`DEGRADED` 显式 |
| R5 | **网络/镜像不可达** | 中 | 公司网/离线 | 三层来源 + 断点续传 + 离线模式 |
| R6 | **真实项目契约不一致** | **最高** | 十轨 JSON 字段名不同（`events[].id` vs `units[].unit_id`） | `derive.py` 适配 + `units==0` 硬失败 + `_unknown` 保留 |
| R7 | **中文配音效果不达预期** | 中 | Qwen 0.6B 在长句/情绪 | 默认中文用 0.6B；提供 A/B 试听；`quality.source=unknown` 不吹效果 |
| R8 | **词级时间戳偏差** | 中 | TTS 不给词级，回灌 STT | 原文对齐校验；偏差 >15% 标 `needs_review`；可退回句级 |
| R9 | **端口冲突/多实例** | 低 | 用户开两个 | 单实例锁 + 端口递增 |
| R10 | **Windows 长路径/中文路径** | 中 | 项目名过长 | 路径长度预检 240；项目 ID 白名单 |
| R11 | **API Key 泄漏** | 高 | 日志/项目/导出包 | 只存 `secrets.json`；日志脱敏；导出剔除 |
| R12 | **FFmpeg 构建缺 filter** | 中 | 精简版 ffmpeg | probe 检查 `scdet/sidechaincompress/loudnorm`；缺则 `PARTIAL` |
| R13 | **WebView2 缺失/被策略禁用** | 中 | 精简版 Win10、企业镜像 | 启动前探测 + 原生提示 + 浏览器调试回退（§8.2.2）；不在安装包装 WebView2 |
| R14 | **pywebview 引入第三方依赖** | 中 | 与"零依赖"约束冲突 | 限定只在桌面壳导入；锁定版本随包；`recut/` 禁止 import，测试加静态检查 |
| R15 | **Tela 端口漂移/被占用** | 中 | 用户改端口、多实例 | 端口扫描 17860-17879 + 指纹校验；命中非 Tela 报 `6007`；不自作主张 kill |

---

## 附录 A：错误码

| 段 | 含义 | 示例 |
|---|---|---|
| `RECUT-1xxx` | 能力层 | 1001 未知 capability；1002 probe 超时 |
| `RECUT-2xxx` | provision | 2001 许可；2002 磁盘；2003 校验；2004 离线；2005 VRAM；2006 权限；2007 端口；2008 路径；2009 不可加载 |
| `RECUT-3xxx` | ingest | 3001 编码；3002 无音轨；3003 ASR；3004 超长；3005 空轴 |
| `RECUT-4xxx` | script | 4001 LLM；4002 schema；4003 禁词；4004 元信息 |
| `RECUT-5xxx` | voice | 5001 全链失败；5002 超长；5003 音色；5004 克隆授权；5005 时长偏差；5006 instruct 不支持 |
| `RECUT-6xxx` | visual | 6001 Tela；6002 VRAM；6003 队列满；6004 锚点；6005 超时；6006 参数被拒；6007 端口冲突 |
| `RECUT-7xxx` | edit | 7001 revision；7002 白名单；7003 越界；7004 轨道 |
| `RECUT-8xxx` | export | 8001 QC；8002 ffmpeg；8003 时长；8004 降级；8005 非商用 |

HTTP 映射：参数错 `400`；未同意许可/依赖缺失/冲突 `409`；不存在 `404`；内部异常 `500`（必带 `error_code`）。

---

## 附录 B：六仓库借用点（只借设计与字段，不复制代码）

| 仓库 | 借用点 | 落在本规格哪一节 | 不借什么 |
|---|---|---|---|
| **MoneyPrinterTurbo**（MIT） | `stage_graph` 内容指纹 → 节点增量；`revision` 对比；任务状态机 `-1/1/4` + `failed_stage`；`scene_clips[]` 片段清单 | §5.2 确定性、§6.2 任务、§6.8 manifest | MoviePy/Streamlit/Redis/faster-whisper 依赖 |
| **Explainer Video**（MIT） | 侧链 ducking 参数、−14 LUFS 目标、QA 判据（黑帧/冻结/静音）、双画幅安全区 | §6.8 QC、§7.1 `export` | Three.js/Playwright/132 套 style |
| **Voicebox**（代码 MIT / 二进制 GPL-3.0 / 权重分流） | OpenAI 兼容 HTTP、`verbose_json` 词级、voice profile 三段式（cloned/preset/designed）、能力声明与显式拒绝、串行队列 | §2.4、§4.6、§6.5 | torch/MLX 栈、Tauri、打包二进制 |
| **VideoAgent**（MIT） | ffmpeg `scdet` 场景检测 + 缓存、9 宫格 contact sheet、"先 trim 再重采样"取帧、非破坏 `Clip{start,end,speed,crop,transition}`、时长校验 | §2.3 `media.scene-detect`、§6.6、§6.7 | 研究模式多智能体、ImageBind、8 GB 依赖 |
| **Editroom**（MIT） | 时间线渲染分层、播放头/吸附交互细节 | §6.7 UI 交互 | Swift/AppKit |
| **OpenMontage**（AGPL-3.0） | EDL 导出字段、checkpoint+决策日志、只读看板降级、测试网络闸门 | §6.8 导出投影、§4.8 回滚、§8.4 日志 | **任何代码**（AGPL 传染） |

---

## 附录 C：待决问题

1. `CARD_卡片轨` 是否并入 `B4.fx`，还是要独立 `C01_cards.json`？需按真实 `s9_cards` 产物核定。
2. `tada` 的权重实际条款（Llama-3.2 社区许可）是否允许商用输出？未确认前保持 `commercial_ok=false`。
3. `asr.paraformer-zh` 的词级时间戳精度是否足够做卡拉 OK 字幕？需自测 CER 与时间偏差。
4. 音色克隆的"授权声明"字段是否要强制（`consent.attested_by/at`）？法务口径未定。
5. `tts.edge` 的服务条款是否允许批量商用？未确认前仅作回退。
6. 十轨中 `jitter/trimmed` 的语义（抖动补偿/已裁剪标记）需与原版作者确认后再决定是否参与渲染。
7. Tela 是否提供 `/api/capabilities`（或等价能力枚举）？若没有，§2.5.2 的能力映射需改为"版本矩阵 + 启动参数白名单"，并在 probe 里标注 `capability_source=version_matrix`。
8. Tela 取消任务的真实语义（硬停/跑到下一检查点）需实测；§2.5.1 目前按"不抢占式 kill"写。
9. 关闭窗口时"有任务"的默认选项（取消/后台继续）需产品确认；当前默认弹确认并停在"取消"。
