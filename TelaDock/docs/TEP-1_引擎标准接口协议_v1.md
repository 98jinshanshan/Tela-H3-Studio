# TEP-1：Tela 引擎标准接口协议 v1

- 协议编号：TEP-1（Tela Engine Protocol 1）
- 版本：v1.0（2026-12-17，草案定稿）
- 适用对象：Tela Studio v0.5.3 及以上；任何希望实现同名 Profile 的其他本地/云端引擎
- 配套协议：TUP-1《万能适配插口协议》（见 `TelaDock/docs/TUP-1_万能适配插口协议_v1.md`）。TUP-1 的 `native.v1` 插头就是本协议。
- 参考实现范围：Tela v0.5.3 现有任务队列、编译器、模型运行器、图库与完整性体系；本协议只新增接口层，不要求改动现有 `/api/*` 与控制台页面。

---

## 1. 定位

Tela 在这套协议里不再是"一个有页面的工作室"，而是**本地算力引擎**：

- 宿主（漫剧生产线、外部工作台、Tela 自己的控制台、Agent）都是**客户端**；
- 引擎负责：本机 GPU 推理、任务排队、模型编译执行、产物生成、完整性校验；
- 协议只规定**发现、握手、能力协商、作业、资产、事件、错误**七件事，不规定项目、剧本、分镜表、图库管理、预设、模型下载、系统设置、更新重启。

协议遵循三层结构（"通用口 + 公共设备类 + 厂商扩展"）：

| 层 | 命名空间 | 是否必需 | 含义 |
|---|---|---|---|
| 通用底座 | 无（`/engine/v1` 固定端点） | 必需 | 发现、会话、作业信封、资产、事件、错误码。所有引擎都能接，保证最低可用。 |
| 标准 Profile | `std.*` | 可选实现 | 语义固定的公共生产方式（生图、首尾帧视频、换人、超分、连拍故事板）。不同引擎实现同一 `std.*@1` 即可互换。 |
| 厂商扩展 | `x-*` 与 `ext` 对象 | 可选 | 引擎独有能力、私有参数与私有档位；只由认识的客户端使用，不认识的必须忽略，不得因此拒绝接入。 |

设计原则：

1. **单实例、单端口、多客户端**。一个引擎进程一份队列、一份显存池；多个宿主同时连接表现为多个会话（session），不是多实例。
2. **控制面与数据面分离**。控制面是轻量 JSON；媒体走内容寻址资产（`asset://sha256:...`），支持推、拉、Range 续传。
3. **核心严格、扩展宽松**。核心字段严格校验、拒绝未知字段；`ext` 内未知命名空间忽略。
4. **产物归宿主**。作业完成后产物归宿主所有；引擎不承担长期归档责任，只在声明的保留期内保留可下载副本与 `artifact://` 引用。
5. **失败可解释，优先回退**。能力谈不拢时降级并说明原因，而不是静默失败或拒绝连接。

传输：HTTP/1.1 + UTF-8 JSON；事件流用 SSE（`text/event-stream`）；默认仅回环（`127.0.0.1`）。基础路径统一为 `/engine/v1`。

---

## 2. 术语

| 术语 | 说明 |
|---|---|
| Engine（引擎） | 一个实现本协议的 Tela 进程或其兼容实现 |
| Instance（实例） | 一个正在运行的引擎进程，对应一个端口、一份队列、一份显存池 |
| Host（宿主） | 调用引擎的外部应用或控制台 |
| Session（会话） | 宿主与引擎的一次握手结果，携带令牌、议定的 Profile 与优先级 |
| Profile（生产方式） | 带版本的能力标识，如 `std.video.fl2va@1` |
| Tier（算力档位） | `turbo` / `balanced` / `eco`，决定调度优先级与资源独占程度，不改变语义 |
| Priority（会话优先级） | `interactive` / `normal` / `batch`，多客户端共用一块显卡时的让路规则 |
| Job（作业） | 一次提交，可能包含一个或多个底层任务（如连拍拆分） |
| Asset（资产） | 内容寻址的输入媒体，`asset://sha256:<64hex>` |
| Artifact（产物） | 作业产出的媒体条目，含资产引用与技术元数据 |
| Ext（扩展） | 作业信封内以命名空间划分的引擎私有字段，如 `ext.tela` |

---

## 3. 发现与身份

### 3.1 Manifest

`GET /engine/v1/manifest`（无需鉴权，可被任何客户端读取；客户端**必须**以此作为唯一能力来源，不得写死）。

```json
{
  "protocol": "tep/1",
  "engine_id": "tela",
  "instance_id": "tela-7f3a9c21",
  "name": "Tela Studio",
  "engine_version": "0.5.3",
  "api_base": "/engine/v1",
  "state": {
    "ready": true,
    "paused": false,
    "maintenance": false,
    "queue_depth": 2,
    "active_job": null
  },
  "auth": { "mode": "loopback", "session_endpoint": "/engine/v1/sessions" },
  "profiles": [
    {
      "id": "std.video.fl2va@1",
      "status": "stable",
      "tiers": ["turbo", "balanced", "eco"],
      "inputs": [
        { "role": "first_frame", "media": "image", "required": true, "max_bytes": 67108864 },
        { "role": "last_frame", "media": "image", "required": false, "max_bytes": 67108864 },
        { "role": "audio", "media": "audio", "required": false, "max_bytes": 67108864 }
      ],
      "outputs": [{ "role": "primary", "media": "video", "multiple": false }],
      "params_schema": "/engine/v1/schemas/std.video.fl2va@1",
      "eta_class": "minutes"
    }
  ],
  "extensions": ["ext.tela", "x-tela.video.standard@1", "x-tela.video.inpaint@1"],
  "resources": {
    "gpus": [{ "index": 0, "name": "NVIDIA ...", "vram_total_mb": 24576, "vram_free_mb": 18420 }],
    "ram_free_gb": 31.2,
    "active_gpu": 0
  },
  "limits": {
    "max_asset_bytes": 67108864,
    "max_concurrency": 4,
    "max_queued": 20,
    "job_ttl_hours": 168,
    "artifact_ttl_hours": 168
  },
  "policy": {
    "egress": ["local"],
    "remote": false,
    "data_retention": "host_only",
    "console_admin_exposed": false
  },
  "integrity": {
    "ok": true,
    "manifest_sha256": "<hex>",
    "signature": "<base64>"
  }
}
```

字段规则：

- `profiles[]` 是引擎当前**真实可用**的生产方式；`status` 取 `stable` 或 `experimental`。`experimental` 不承诺跨引擎兼容。
- `params_schema` 指向该 Profile 的完整 JSON Schema（`GET` 返回 `application/schema+json`）；客户端提交前可据此本地校验，不依赖服务端报错。
- `limits.max_asset_bytes` 为单文件上限。Tela v0.5.3 默认 `67108864`（64 MB，受 MCP 上传路径限制；REST 层可按引擎配置放宽，以 manifest 实际声明为准）。
- `policy.egress` 声明该引擎会接触的数据边界：`local` 表示素材不出本机；若配置了云端大模型参与辅助环节，必须如实声明 `cloud`。
- `integrity.ok=false` 时：manifest 仍可读（便于宿主向用户解释原因），但新建会话/作业必须返回 `INTEGRITY_FAILED`。
- `integrity.signature` 为对规范化 manifest（剔除 `integrity` 字段本身后按 RFC 8785 排序序列化）的签名，沿用 Tela 完整性体系；客户端可校验，也可仅记录。

### 3.2 非多播发现（v1 最小集）

客户端按以下顺序找口：环境变量/配置中的 `host:port` → 端口文件 → 端口段探测 `17860–17889` → 对候选发 `GET /engine/v1/manifest`（或 TUP-1 的 `/.well-known/engine-socket`），确认 `protocol` 与 `engine_id`。多实例属于发现层问题，不在协议语义内：**每个实例就是清单里的一条记录，`engine_id` 表示引擎品牌，`instance_id` 标识具体进程**。v1 只需单实例。

---

## 4. 会话握手与能力协商

### 4.1 建立会话

`POST /engine/v1/sessions`

```json
{
  "protocol": "tep/1",
  "host": { "app_id": "drama-line", "name": "漫剧生产线", "version": "2.3.0" },
  "wants": [
    { "profile": "std.video.fl2va@1", "tiers": ["turbo", "balanced"] },
    { "profile": "std.image.standard@1", "tiers": ["balanced", "eco"] }
  ],
  "constraints": { "egress": "local", "priority": "normal", "max_wait_sec": 900 }
}
```

响应 `201 Created`：

```json
{
  "session_id": "ses_5c1e0a7b",
  "token": "<bearer-token>",
  "protocol": "tep/1",
  "expires_at": "2026-12-18T08:00:00+08:00",
  "agreed": [
    {
      "requested": "std.video.fl2va@1",
      "profile": "std.video.fl2va@1",
      "state": "accepted",
      "tier": "balanced",
      "downgrades": []
    }
  ],
  "rejected": [
    { "profile": "std.image.standard@1", "reason": "PROFILE_UNSUPPORTED" }
  ],
  "lease": { "priority": "normal", "concurrency": 1, "max_queued": 20 },
  "server_time": "2026-12-17T08:30:00+08:00"
}
```

协商规则（对应 PD 握手）：

1. 引擎对 `wants` 逐项在 manifest 中查交集；版本必须精确匹配 `id@major`，不做跨主版本猜测。
2. 命中项按宿主给出的 `tiers` 顺序取引擎支持的**最高共同档**；宿主没给 `tiers` 时取引擎默认档（`balanced`）。
3. 部分命中：返回被接受的项，未命中的进 `rejected` 并给出原因；会话照常建立。
4. 全部未命中：`422`，错误码 `NO_COMMON_PROFILE`，`details.supported_profiles` 列出引擎可用 Profile，供宿主降级重试。
5. `egress: "local"` 时，引擎不得调度任何会产生云端出站的 Profile；不满足则该项进 `rejected`，原因 `EGRESS_NOT_SATISFIED`。
6. `priority` 是宿主申请值，引擎可在 `lease.priority` 中下调，并在 `downgrades` 说明。
7. 令牌为 Bearer，绑定 `session_id`，有效期默认 12 小时；过期后除 manifest/schema 外一律 `401 SESSION_EXPIRED`。

### 4.2 优先级与显存租约

- `interactive`：控制台手动试镜头等交互操作，优先出队，可抢占尚未开始的 `batch` 排队项（不打断已运行任务）。
- `normal`：默认，按 FIFO。
- `batch`：漫剧批量镜头，排在交互与普通之后；队列满时可被拒绝（`QUEUE_FULL`，可重试）。
- `lease.concurrency` 是同时允许在队/在跑的会话作业上限，超出返回 `429 LEASE_EXCEEDED`。
- 显存以 manifest 的 `resources` 为准，不在 v1 作为硬性配额字段；引擎按实际可用显存动态调度，若资源不足，提交时返回 `INSUFFICIENT_VRAM`，或经 `quote` 提前给出降级替代项。

---

## 5. 预检与报价（Quote）

`POST /engine/v1/quote`，请求体与作业信封相同（可省略 `idempotency_key` / `output`）。**无副作用，不排队，不预留资源。**

响应 `200`：

```json
{
  "feasible": true,
  "profile": "std.video.fl2va@1",
  "tier": "balanced",
  "normalized": { "seconds": 5, "aspect": "16:9", "megapixels": "0.98" },
  "estimate": { "class": "minutes", "eta_sec": [90, 240], "queue_wait_sec": 20, "vram_estimate_mb": 15200 },
  "warnings": [],
  "alternatives": [
    { "if": { "megapixels": "0.5" }, "effect": "eta 约减半、显存约降 30%", "reason": "当前可用显存偏紧" }
  ]
}
```

- 常见 `feasible=false` 原因：`NOT_READY`、`PROFILE_UNSUPPORTED`、`PARAM_INVALID`、`MEDIA_TOO_LARGE`、`INSUFFICIENT_VRAM`。
- `alternatives` 是建议不是承诺；客户端可改参数重新 quote 或直接提交。

---

## 6. 作业

### 6.1 提交作业

`POST /engine/v1/jobs` → `202 Accepted`

```json
{
  "idempotency_key": "drama-01-ep02-shot014-v3",
  "profile": "std.video.fl2va@1",
  "tier": "balanced",
  "inputs": {
    "first_frame": "asset://sha256:6b1f...c9a0",
    "audio": "asset://sha256:2d77...11be"
  },
  "params": {
    "prompt": "雨夜霓虹街道，主角回头特写，电影感",
    "seconds": 5,
    "aspect": "16:9",
    "megapixels": "0.98",
    "seed": 20261217,
    "audio_mode": "use_input"
  },
  "output": { "namespace": "drama/prj_001/ep_002" },
  "ext": { "tela": { "steps": 8, "sampler": "auto" } }
}
```

响应 `202`：

```json
{
  "job_id": "job_01HQ8Z6M2K",
  "state": "queued",
  "profile": "std.video.fl2va@1",
  "tier": "balanced",
  "priority": "normal",
  "tasks": [{ "task_id": "20261217_083100_123456", "role": "primary" }],
  "accepted_at": "2026-12-17T08:31:00+08:00",
  "downgrades": [],
  "events_url": "/engine/v1/jobs/job_01HQ8Z6M2K/events"
}
```

规则：

- **输入引用**只允许两种：`asset://sha256:<hex>`（通过资产接口上传或登记）与 `artifact://<job_id>/<artifact_id>`（引用同会话此前作业的产物，用于二次超分、续写等；超过保留期返回 `ARTIFACT_EXPIRED`）。
- **幂等**：同一会话内相同 `idempotency_key` 且请求载荷（剔除 `ext` 中未知命名空间后）一致，返回原作业，响应头 `Idempotent-Replayed: true`（状态码 `200`）；同键不同载荷返回 `409 IDEMPOTENCY_CONFLICT`。幂等窗口 24 小时。
- **输出命名**：`output.namespace` 是宿主的逻辑目录（建议 `项目/分集`），引擎映射到自身输出位置；跨作业不覆盖。具体命名与 `out_name` 语义由引擎实现决定，但**同一命名空间内不同 `job_id` 不得互相覆盖**。
- **未知核心字段**（顶层、`inputs` 未被 Profile 声明的角色、`params` 未被 Schema 声明的键）一律 `400 PARAM_INVALID`。`ext` 内未知命名空间/键必须忽略。
- 引擎未就绪（`state.ready=false`、暂停、维护）返回 `503 NOT_READY` / `ENGINE_PAUSED` / `MAINTENANCE`，`retryable=true`。

### 6.2 状态机

```
                ┌──────────── cancel (queued) ────────────┐
                ▼                                         │
[created] → queued ──start──→ running ──finish──→ done     │
                │                │  │                      │
                │                │  └─error──→ failed      │
                │                │                         │
                └─cancel─────────┴─→ canceling ──stopped──→ canceled
```

- 终态：`done`、`failed`、`canceled`。
- `canceling` 是过渡态：已开始运行的任务收到取消请求后进入，引擎在安全点停机后转 `canceled`；若任务在停机前自然完成，则转 `done`（产物有效）。
- `GET /engine/v1/jobs/{job_id}` 返回完整作业对象：

```json
{
  "job_id": "job_01HQ8Z6M2K",
  "state": "done",
  "profile": "std.video.fl2va@1",
  "tier": "balanced",
  "progress": { "stage": "render", "percent": 100, "message": "" },
  "created_at": "2026-12-17T08:31:00+08:00",
  "started_at": "2026-12-17T08:31:05+08:00",
  "finished_at": "2026-12-17T08:33:41+08:00",
  "elapsed_sec": 156.0,
  "artifacts": [
    {
      "artifact_id": "art_vid_01",
      "role": "primary",
      "media_type": "video",
      "asset": "asset://sha256:9c0e...44ab",
      "bytes": 18230412,
      "sha256": "9c0e...44ab",
      "metadata": {
        "width": 1312, "height": 736, "duration_sec": 5.0, "fps": 24,
        "has_audio": true, "codec": "h264", "seed": 20261217
      },
      "expires_at": "2026-12-24T08:33:41+08:00"
    }
  ],
  "error": null
}
```

- `progress.stage` 是自由字符串，仅用于展示，宿主不得据此做逻辑分支；`percent` 为 0–100 的估算值，允许不单调。
- 失败时 `error` 遵循第 9 节错误对象，`artifacts` 可为空或含已产出的部分产物（如拆分成功的部分分镜），`error.details.partial_artifacts` 标明。

### 6.3 查询与列表

- `GET /engine/v1/jobs/{job_id}`：只允许创建该作业的会话访问，否则 `404 JOB_NOT_FOUND`（不泄露存在性）。
- `GET /engine/v1/jobs?state=active|done|failed|canceled&profile=&limit=20&cursor=`：仅返回本会话的作业；`state=active` 等价于 `queued|running|canceling`。
- 保留期见 manifest `limits.job_ttl_hours`；过期作业返回 `404 JOB_NOT_FOUND`，其 `artifact://` 引用随 `artifact_ttl_hours` 失效。

### 6.4 取消

`POST /engine/v1/jobs/{job_id}/cancel`：幂等请求。

- `queued`：立即转 `canceled`，响应 `200` 及最新作业对象。
- `running`：转 `canceling`，响应 `202` 及最新作业对象；最终状态经事件/轮询确认。
- 终态：返回 `200` 及当前作业对象（不报错，便于客户端重试取消）。
- 不存在或非本会话：`404 JOB_NOT_FOUND`。

---

## 7. 资产与产物互换

### 7.1 上传 / 登记

`POST /engine/v1/assets`，`multipart/form-data`，字段 `file`；可带查询参数 `?namespace=`（仅用于引擎内部分桶，不影响引用）。

响应 `201`（命中已有内容时 `200`）：

```json
{
  "asset": "asset://sha256:6b1f...c9a0",
  "sha256": "6b1f...c9a0",
  "bytes": 1048576,
  "media_type": "image",
  "metadata": { "width": 1024, "height": 1536 },
  "deduplicated": false
}
```

- 按 SHA-256 去重；`media_type` 取 `image|video|audio`；音频不接受裸 `.aac`（Tela 限制，返回 `MEDIA_UNSUPPORTED`）。
- 超过 `limits.max_asset_bytes` 返回 `413 MEDIA_TOO_LARGE`。
- 同一会话内重复上传相同内容不重复占用磁盘。

### 7.2 下载

`GET /engine/v1/assets/{sha256}`（带会话令牌）：

- 支持 `Range: bytes=start-end`，响应 `206` 与 `Content-Range`；大产物可断点续传。
- 仅允许下载本会话作业产物或本会话上传的资产；其他返回 `404 ASSET_NOT_FOUND`。
- 产物在保留期内可通过 `artifact.asset` 直接下载，无需另换 URL。

### 7.3 引擎拉取（可选能力）

`POST /engine/v1/assets:fetch`

```json
{
  "url": "https://host.example.com/media/shot014_first.png",
  "sha256": "6b1f...c9a0",
  "bytes": 1048576,
  "headers": { "Authorization": "Bearer <host-token>" }
}
```

- 引擎主动去宿主 URL 拉取并校验哈希；适用于跨机/大文件，避免宿主反向推送。
- 仅当 manifest 的 `extensions` 含 `feature.asset_fetch` 时可用，否则 `501 FEATURE_UNSUPPORTED`。
- 引擎必须限制目标（防 SSRF），宿主地址需显式允许；失败返回 `ASSET_FETCH_FAILED`（`retryable=true`）。

---

## 8. 事件流

`GET /engine/v1/events`（会话级）或 `GET /engine/v1/jobs/{job_id}/events`（作业级），`Accept: text/event-stream`。

```
id: 1042
event: job.state
data: {"seq":1042,"ts":"2026-12-17T08:31:05+08:00","type":"job.state","job_id":"job_01HQ8Z6M2K","state":"running"}

id: 1043
event: job.progress
data: {"seq":1043,"ts":"...","type":"job.progress","job_id":"job_01HQ8Z6M2K","progress":{"stage":"render","percent":42,"message":""}}

id: 1044
event: artifact.created
data: {"seq":1044,"ts":"...","type":"artifact.created","job_id":"job_01HQ8Z6M2K","artifact":{"artifact_id":"art_vid_01","role":"primary","media_type":"video","asset":"asset://sha256:9c0e...44ab"}}

id: 1045
event: job.state
data: {"seq":1045,"ts":"...","type":"job.state","job_id":"job_01HQ8Z6M2K","state":"done"}
```

规则：

- 事件类型 v1 固定四种：`job.state`、`job.progress`、`artifact.created`、`engine.state`（引擎暂停/恢复/维护/就绪变化）。
- `seq` 单调递增；客户端断线重连时带 `Last-Event-ID: <seq>`，引擎在可重放窗口（默认 5 分钟，manifest 可扩展 `events_replay_sec`）内补发缺失事件；超出窗口则补发当前所有活跃作业的 `job.state` 快照。
- 心跳注释行每 15 秒一次（`: ping`）；客户端必须容忍。
- 事件仅作通知，**最终状态以 `GET /jobs/{id}` 为准**；不允许仅凭事件流推导业务状态。
- 不支持 SSE 的客户端用轮询；轮询间隔建议 ≥ 1s，并遵守 `Retry-After`。

---

## 9. 错误模型

统一错误体（`application/json`）：

```json
{
  "error": {
    "code": "INSUFFICIENT_VRAM",
    "message": "当前可用显存不足以运行该档位",
    "retryable": false,
    "details": { "required_mb": 18000, "available_mb": 11200 },
    "retry_after_sec": null
  }
}
```

| HTTP | code | 含义 | retryable |
|---|---|---|---|
| 400 | `PARAM_INVALID` | 请求体/核心字段/Profile 参数不符合 Schema | 否 |
| 401 | `UNAUTHORIZED` | 缺少或无效会话令牌 | 否 |
| 401 | `SESSION_EXPIRED` | 会话过期，需重新握手 | 否 |
| 403 | `FORBIDDEN_SCOPE` | 令牌无权访问该资源/接口 | 否 |
| 403 | `INTEGRITY_FAILED` | 引擎完整性校验失败，暂停执行 | 否（需人工处理） |
| 404 | `JOB_NOT_FOUND` | 作业不存在、过期或非本会话 | 否 |
| 404 | `ASSET_NOT_FOUND` | 资产不存在或非本会话 | 否 |
| 404 | `ARTIFACT_EXPIRED` | `artifact://` 引用已超保留期 | 否 |
| 409 | `IDEMPOTENCY_CONFLICT` | 同幂等键不同载荷 | 否 |
| 413 | `MEDIA_TOO_LARGE` | 单文件超过引擎上限 | 否 |
| 415 | `MEDIA_UNSUPPORTED` | 媒体格式不支持 | 否 |
| 422 | `PROFILE_UNSUPPORTED` | 引擎未实现该 Profile | 否 |
| 422 | `NO_COMMON_PROFILE` | 会话请求的 Profile 全未命中 | 否 |
| 422 | `EGRESS_NOT_SATISFIED` | 约束（如仅本地）无法满足 | 否 |
| 429 | `LEASE_EXCEEDED` | 超出会话并发租约 | 是（按 Retry-After） |
| 429 | `RATE_LIMITED` | 频率限制 | 是 |
| 501 | `FEATURE_UNSUPPORTED` | 可选能力未开启（如资产拉取） | 否 |
| 503 | `NOT_READY` | 引擎未就绪 | 是 |
| 503 | `ENGINE_PAUSED` | 队列被用户暂停 | 是 |
| 503 | `MAINTENANCE` | 维护中 | 是 |
| 502 | `ASSET_FETCH_FAILED` | 引擎拉取资产失败 | 是 |
| 503 | `QUEUE_FULL` | 队列已满 | 是 |
| 422 | `INSUFFICIENT_VRAM` | 显存不足（可降档重试） | 否 |
| 500 | `INTERNAL` | 引擎内部错误 | 是（限次） |

`details` 必须包含足以支持下一步决策的信息（例如可用 Profile 列表、所需/可用显存、冲突的幂等键作业 ID）。

---

## 10. 安全与完整性

1. 默认只监听回环；`manifest.policy.remote=false`。任何对外暴露必须由用户显式开启，并在 manifest 中如实反映。
2. 权限面：引擎端口只暴露 `/engine/v1/*`（及 Tela 静态页面与用户显式启用的 TUP-1 插口）。**不得**通过引擎端口暴露 `/api/settings`、`/api/update/*`、`/api/llm/*`、`/api/queue/auto-shutdown*`、`/api/refmod*`、`/api/download-*`、`/api/quantize*`、`/api/mcp/rotate-token` 等控制台管理接口。
3. 会话令牌最小权限：仅能访问本会话创建的作业、上传的资产与相关产物。
4. 完整性失败（`integrity.ok=false`）：拒绝新建会话/作业/取消之外的写操作，统一返回 `INTEGRITY_FAILED`；只读 manifest 仍可用，便于诊断。
5. `policy.egress` 与 `constraints.egress` 必须由引擎强制执行，而非仅文档约定。
6. 日志与错误信息不得回显密钥、令牌、完整本机绝对路径。

---

## 11. 标准 Profile（v1 第一批）

通用约定：

- 标准 Profile 只定义**语义最小集**：决定内容与规格的字段。Tela 其余旋钮（`checkpoint`、`lora`、`sampler`、`steps`、`cfg`、`spark_*`、`window_*` 等）放入 `ext.tela`，字段名与 Tela 现有请求字段一致；不使用 `ext.tela` 时取 Tela 默认值。
- 客户端**必须**先查 manifest 中该 Profile 的 `params_schema` 确认可选枚举与上限（不同引擎实现可支持不同档位）。
- `seed: -1` 表示随机；结果中的 `metadata.seed` 回报实际种子。
- 所有 Profile 支持 `tier` 与 `output.namespace`，不再重复列出。

### 11.1 `std.image.standard@1` — 文生图

| 项 | 内容 |
|---|---|
| 输入 | `reference_images`：`image[]`，可选，最多 4 张 |
| 输出 | `image` × `batch_count`（`role: "image"`，`index` 从 0 开始） |

| 参数 | 类型 / 枚举 | 默认 | 说明 | Tela v0.5.3 对应 |
|---|---|---|---|---|
| `prompt` | string，必填 | — | 正向提示词 | `prompt` |
| `negative_prompt` | string | `""` | 反向提示词 | `prompt_neg` |
| `aspect` | enum `9:16,3:4,4:3,16:9,21:9,1:1` | `9:16` | 画幅 | `aspect` |
| `megapixels` | enum `1mp,2mp,4mp,6mp,8mp,12mp,16mp` | `4mp` | 像素档 | `megapixels` |
| `size` | string `"WxH"` | `""` | 显式尺寸；给出时覆盖 `aspect`+`megapixels` | `size` |
| `seed` | int（-1 随机） | `-1` | 随机种子 | `seed` |
| `batch_count` | int 1–8 | `1` | 批量张数 | `batch_count` |

`ext.tela` 常用：`lora`、`lora_strength`、`sampler`、`steps`、`cfg`、`image_vae`、`facefix`、`color_match`。

### 11.2 `std.video.fl2va@1` — 首帧 / 首尾帧生成视频

| 项 | 内容 |
|---|---|
| 输入 | `first_frame`：`image`，**必填**；`last_frame`：`image`，可选；`audio`：`audio`，可选（配合 `audio_mode=use_input`） |
| 输出 | `video`（`role: "primary"`），内嵌音频视 `audio_mode` 而定 |

| 参数 | 类型 / 枚举 | 默认 | 说明 | Tela v0.5.3 对应 |
|---|---|---|---|---|
| `prompt` | string，必填 | — | 视频提示词 | `prompt` |
| `negative_prompt` | string | `""` | 反向提示词 | `prompt_neg` |
| `seconds` | number 1–15 | `5` | 时长（秒） | `seconds` |
| `aspect` | enum `16:9,21:9,9:16,4:3,3:4,1:1` | `16:9` | 画幅 | `aspect` |
| `megapixels` | string（档位见 Schema） | `"0.98"` | 分辨率档 | `mp` |
| `size` | string `"WxH"` | `""` | 显式尺寸，覆盖上面两项 | `size` |
| `seed` | int | `-1` | 随机种子 | `seed` |
| `audio_mode` | enum `generate,use_input,none` | `generate` | 音频来源 | `audio_mode`（`use_input`→`custom_file`/`forced`） |

`ext.tela` 常用：`checkpoint`、`lora`、`steps`、`cfg`、`sampler`、`dwd_adapter`、`refmods`。

### 11.3 `std.swap.ref2va@1` — 视频换人（参考图驱动）

| 项 | 内容 |
|---|---|
| 输入 | `role_image`：`image`，**必填**；`guide_video`：`video`，**必填**；`extra_reference_images`：`image[]`，可选 |
| 输出 | `video`（`role: "primary"`） |

| 参数 | 类型 / 枚举 | 默认 | 说明 | Tela v0.5.3 对应 |
|---|---|---|---|---|
| `prompt` | string | `""` | 换人补充指令 | `custom_prompt` |
| `role_desc` | string | `""` | 角色描述 | `role_desc` |
| `target_desc` | string | `""` | 目标描述 | `target_desc` |
| `duration_mode` | enum `preview_5s,full` | `preview_5s` | 预览 5 秒或全片 | `duration_mode` |
| `keep_background` | bool | `true` | 保留背景 | `keep_bg` |
| `background_blur` | enum `none,head_only,full_body` | `none` | 背景模糊策略 | `blur_mode` |
| `character_type` | enum `realistic,anime` | `realistic` | 角色类型 | `char_type` |
| `seed` | int | `-1` | 随机种子 | `seed` |

`ext.tela` 常用：`swap_engine`（标准档固定 `ref2va`；要选 `viggle_swap`/`viggle_edit` 用 `x-tela.swap.viggle_swap@1` 等）、`pins`、`keyframe_until`、`ref_tokens`、`keep_bg` 以外的细节开关、`audio_mode`。

### 11.4 `std.upscale@1` — 视频超分

| 项 | 内容 |
|---|---|
| 输入 | `input`：`video`，**必填** |
| 输出 | `video`（`role: "primary"`） |

| 参数 | 类型 / 枚举 | 默认 | 说明 | Tela v0.5.3 对应 |
|---|---|---|---|---|
| `scale` | number 1.0–4.0 | `2.0` | 放大倍数 | `scale` |
| `quality` | enum `fast,high,max` | `high` | 质量档：`fast`→RelayVSR，`high`→SeedVR2-3B，`max`→SeedVR2-7B | `upscaler`（`relayvsr` / `seedvr2-3b` / `seedvr2-7b`） |
| `quant` | enum `int8,bf16` | `int8` | 量化 | `quant` |
| `detail` | number 0–1 | `1.0` | 细节增强 | `detail` |
| `color_fix` | enum `lab,wavelet,adain,off` | `lab` | 色彩修复 | `color_fix` |
| `crf` | int 0–51 | `16` | 视频质量 | `crf` |
| `seed` | int | `-1` | 随机种子 | `seed` |

`ext.tela` 常用：`upscaler`（精确指定实现，如 `relayvsr-x2`）、`tile`、`tile_overlap`、`overlap`、`batch_size`、`interval`、`noise`、`extra_args`。

### 11.5 `std.video.shots@1` — 一次生成连拍故事板（可拆分）

| 项 | 内容 |
|---|---|
| 输入 | `first_frame`：`image`，可选；`audio`：`audio`，可选 |
| 输出 | `video`（`role: "primary"`，整段）+ 当 `split_export=true` 且分镜数 ≥ 2 时每个分镜一条 `video`（`role: "clip"`，`index` 从 0 开始，`metadata.shot_index` 从 1 开始） |

| 参数 | 类型 / 枚举 | 默认 | 说明 | Tela v0.5.3 对应 |
|---|---|---|---|---|
| `shots` | array，必填，1–N 项 | — | 分镜数组；每项见下表 | `shots` |
| `follow_first` | bool | `true` | 后续分镜跟随第 1 镜的配置 | `shots_follow_first` |
| `split_export` | bool | `true` | 是否拆分导出单镜片段 | `shots_split_export` |
| `aspect` | enum `16:9,21:9,9:16,4:3,3:4,1:1` | `16:9` | 画幅 | `aspect` |
| `megapixels` | string | `"0.98"` | 分辨率档 | `mp` |
| `seed` | int | `-1` | 随机种子 | `seed` |

`shots[]` 每项（对齐 Tela `_normalize_shots_payload`）：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `prompt` | string | 是 | 该分镜提示词 |
| `negative_prompt` | string | 否 | 该分镜反向提示词（Tela 字段 `prompt_neg`） |
| `seconds` | number | 否 | 该分镜时长，默认 5 |
| `seed` | int | 否 | 该分镜种子；`-1` 时由引擎规划 |
| `cfg` | number | 否 | 该分镜 CFG（跟随第 1 镜时取第 1 镜值） |
| `first_frame` / `last_frame` | `asset://` 或 `artifact://` | 否 | 该分镜首/尾帧（Tela 本机路径在标准 Profile 中改由资产引用） |

`ext.tela` 常用：`cfg`、`checkpoint`、`lora`、`steps`、`spark_*`、`window_*`。

### 11.6 `x-tela.*` 实验性 Profile（v1 不保证跨引擎兼容）

| Profile | 对应 Tela 能力 | 说明 |
|---|---|---|
| `x-tela.image.inpaint@1` | 图片重绘 `image_submode=inpaint` | 额外输入 `canvas`、`mask` |
| `x-tela.video.standard@1` | 视频标准模式 `video_submode=standard` | 文本/参考生视频 |
| `x-tela.video.multiref@1` | 多参考 `video_submode=multiref` | `ref_items` 以资产引用表达 |
| `x-tela.video.inpaint@1` | 视频重绘 `video_submode=inpaint` | `canvas`、`mask` |
| `x-tela.video.extend@1` | 视频延长 `video_submode=extend` | `extend_clip`、`extend_frames`、`extend_at` |
| `x-tela.video.dub@1` | 视频配音 `video_submode=dub` | `dub_video`、`audio_file`、`audio_mode` |
| `x-tela.swap.viggle_swap@1` | `swap_engine=viggle_swap` | 与 `std.swap.ref2va@1` 同输入形状 |
| `x-tela.swap.viggle_edit@1` | `swap_engine=viggle_edit` | 同上 |

这些 Profile 的 Schema 由引擎通过 `params_schema` 提供；稳定并经过至少两个实现后，再升级为 `std.*@1`。

---

## 12. 与 Tela v0.5.3 现有实现的映射

| 协议对象 | Tela 现有能力（v0.5.3） |
|---|---|
| `std.image.standard@1` | `POST /api/generate/image`，`image_submode=standard` |
| `std.video.fl2va@1` | `POST /api/generate/video`，`video_submode=fl2va` |
| `std.swap.ref2va@1` | `POST /api/generate/swap`，`swap_engine=ref2va` |
| `std.upscale@1` | `POST /api/generate/upscale` |
| `std.video.shots@1` | `POST /api/generate/video`，`video_submode=shots`，`shots_split_export` |
| `x-tela.video.*` | `POST /api/generate/video` 其余 `video_submode` |
| 作业状态 | `/api/queue`（active/pending）+ `/api/history/{id}`（done/failed） |
| 取消 | active → `POST /api/task/cancel`；pending → `DELETE /api/queue/{id}` |
| 进度/日志 | `/api/task`、`/api/logs/stream`（SSE） |
| 上传 | `POST /api/upload`（multipart） |
| 产物 | `result.result_url` / 相对输出路径；适配层登记为 `artifact` 并计算 SHA-256 |
| 会话 | 新增概念；`priority`、`tier` 由适配层调度器映射到队列顺序与并发租约 |

落地约束：

- 全部新增代码放在新目录/新文件（建议 `studio/engine/` + 新路由模块），只允许在非受保护的 `studio/app.py`（或既有路由装配点）注册新路由；**不得改动 9 个受保护文件**，否则会触发完整性告警（详见 `TelaDock/docs/二次开发声明与合规清单.md`）。
- 现有 `/api/*` 保持原样，控制台与旧调用方不受影响；MCP 工具后续由 manifest/Profile 自动生成，不再手工维护子集。
- `std.video.fl2va@1` 等标准 Profile 的输入路径在本机解析为 Tela 上传目录/资产库文件，不向调用方暴露本机绝对路径。

---

## 13. 一致性等级与验收清单

| 等级 | 要求 |
|---|---|
| L1 只读 | 实现 manifest（含签名与 limits） |
| L2 接入 | 实现 sessions、assets 上传/下载、jobs、取消、错误模型 |
| L3 标准 | 实现至少一个 `std.*@1`，且参数按 Schema 严格校验 |
| L4 完整 | 实现 SSE 事件、Range、`quote`、优先级租约、保留期与过期语义 |

验收清单（实现后逐项验证）：

- [ ] manifest 无需令牌可读，字段齐全，`integrity.ok` 与本地校验一致
- [ ] 会话协商：部分命中、全部未命中、`egress:local` 不满足三种情况均返回约定结构
- [ ] 幂等：同键同载荷重放返回原作业；同键异载荷 409
- [ ] 状态机：queued→running→done / failed / canceled / canceling 全部可观测
- [ ] 资产：重复上传去重；> 上限返回 413；Range 返回 206
- [ ] 事件：`Last-Event-ID` 断线续传；心跳行存在
- [ ] 错误体：`code`/`retryable`/`details` 符合第 9 节
- [ ] 取消：queued 立即取消，running 进入 canceling 并最终 canceled，终态重复取消幂等
- [ ] 未知 `ext` 字段被忽略且作业成功
- [ ] 管理接口通过引擎端口不可达

---

## 14. v0.5.7 扩展：配方透传（recipe）

Tela v0.5.7 引入配方中心（`GET /api/recipes`，`schema_version=2`）。TEP 将其透传给外部客户端：

- `std.video.fl2va@1` / `std.image.standard@1` 的 params 新增 `recipe` 字段，取值为配方 id
  （`builtin_lightx2v8` / `builtin_anyflow2` / `builtin_pika6` / `builtin_czx15` /
  `builtin_native25_tea` / `builtin_pih3_dwd` 等，动态来自引擎）。
- `GET /engine/v1/schemas/{profile}` 的 `recipe` 属性携带实时 `enum`。
- 服务端展开配方 params 到引擎 body：`sampler/steps/cfg/shift/knots/spark_*/step_cache/
  window_mode/dwd_adapter/lora/lora_strength`。
- **显式参数永远优先**：调用方给出的同名参数覆盖配方值。
- 配方 `null` 值 = 引擎默认，不转发。
- 未知配方 id → `400 PARAM_INVALID`（`details.available` 列出可用 id）；
  配方 `target_task` 与 profile kind 不符 → `400 PARAM_INVALID`，**绝不静默降级**。
- `prefer_role` 并入 `video_submode`；`prefer_precision` 为工坊内部提示，丢弃。

## 15. v0.5.7 扩展：场景翻译器（translate）

`POST /engine/v1/translate`（Bearer）——把外部短剧平台的场景简报翻译成可直接提交的作业载荷：

```json
{
  "scene": {
    "summary": "月光下的古镇石桥，少女撑伞缓行",
    "intent": "video",
    "recipe": "builtin_lightx2v8",
    "refs": ["asset://sha256:<hex>"],
    "aspect": "16:9", "seconds": 4
  },
  "polish": true,
  "tier": "balanced"
}
```

- `intent`：`image | video | swap | upscale`；缺省时按 `recipe.target_task` 推断（video 否则 image）。
- `scene.refs` 语义按 intent 映射：video → `first_frame`(+`last_frame`)；swap → `role_image`/
  `guide_video`/`extra_*`；upscale → `input`；image → `reference_images`。超出个数的 ref 显式丢弃并出 warning。
- `scene` 中不属于该 profile schema 的字段（如 image 传 `seconds`）→ 显式删除并出 warning，不静默吞掉。
- `polish: true` → 服务端调用官方 `POST /api/polish-prompt` 挂钩提示词通道；
  失败（如 LLM 未配置/余额不足）→ 保留原 `summary` 并出 warning，**不阻断翻译**。
- 响应 `200`：

```json
{
  "intent": "video", "profile": "std.video.fl2va@1", "tier": "balanced",
  "params": { "...": "已校验、已展开配方的完整参数" },
  "inputs": { "first_frame": "asset://sha256:..." },
  "prompt": { "raw": "...", "final": "...", "channel": "polish-prompt|none" },
  "recipe": { "id": "...", "name": "...", "target_task": "video", "expanded": ["steps", "..."] },
  "warnings": ["..."],
  "job_template": { "profile": "...", "tier": "...", "params": {}, "inputs": {} }
}
```

- `job_template` 可直接作为 `POST /engine/v1/jobs` 的 body 提交（实测 202→done）。
- 预检走 Tela 自身 `POST /api/preview-cmd`，缺模型时 `422 PARAM_INVALID`（含 `reasons`）。
- 错误：`400 PARAM_INVALID`（缺 summary/参数非法）、`422 RECIPE_UNSUPPORTED`（未知配方）、
  `422 PROFILE_UNSUPPORTED`（未知 intent）、`422 PARAM_INVALID`（intent 与配方 target_task 不符）。

---

## 16. v0.5.7 扩展：参数字典（dictionary）与提示词接收校验

### 16.1 动机：外部 Agent 的颗粒度必须与 Tela UI 对齐

Tela v0.5.7 的生成参数分散在三处：引擎 openapi（`ImageGenReq` 56 项 /
`VideoGenReq` 103 项 / `SwapGenReq` 96 项 / `UpscaleReq` 20 项）、UI 控件
（index.html 中的 label/select）、TEP profile schema（原 8/24/8/7 项）。
外部短剧平台若只拿得到 TEP 的精简 schema，就无法复现 UI 上可见的采样、
底座、超分、分窗等参数——颗粒度断层。

TEP 现在把三者合并为**参数字典**主动暴露：

```
GET /engine/v1/dictionary              # 全 profile 索引（无需 token，与 /manifest 同级）
GET /engine/v1/dictionary/{profile}    # 单 profile 完整字典（无需 token）
```

每条参数条目：

```json
{
  "name": "steps",
  "label": "步数 (0=自动)",
  "group": "sampling",
  "type": "integer",
  "required": false,
  "default": null,
  "range": {"minimum": 0},
  "description": "覆盖配方步数（0=配方自带 knots）"
}
```

- `label` 是 **Tela UI 上该控件旁的原文**（如 `随机种子 (-1随机)`、
  `CFG (1.0=关)`、`空间分块 tile (省显存)`），外部 Agent 按 label 推理
  即与操作员看到的完全一致。
- `group`：`prompt | frame | sampling | model | quality | control | output`。
- `default: null` 表示**未传时引擎自定**（TEP 不填充、不伪造默认）；
  引擎侧实际默认值在 `engine_default`（若可从 openapi 获取）。
- `enum` 为 TEP 接受的封闭白名单；`engine_enum` 为引擎侧候选（仅参考，
  冲突时以 TEP `enum` 为准）。
- `inputs` / `outputs` 为该 profile 的输入输出角色声明。
- `prompt_spec` 为提示词语法（见 16.3）。

分组统计见索引响应的 `groups`；实时枚举（配方 id、分辨率档）自动注入。

### 16.2 schema 扩展：UI 专业参数进入白名单

四 profile 的 params 已扩展至与 UI 可见参数对齐（image 29 / video 54 /
swap 38 / upscale 17 项），新增覆盖：

- **采样**：`sampler/steps/cfg/shift/knots/spark_*/step_cache/window_*`
- **模型**：`checkpoint/dit_quant/text_encoder/lora*/lora_mode/image_vae/dwd_adapter`
- **超分/质量**：`upscaler*/latent_upscaler*/color_match/crf/pix_fmt`
- **批量/输出**：`batch_count/batch_seed_mode/out_name`
- **控制**：`mask_*/controlnet*/diff_diffusion/keep_background/blur…`

规则：

1. **未传 = 引擎默认**。TEP 不为省事填 schema 默认值进 body——与 Tela UI
   "只发改过的项"行为一致，也保证配方 slots 不被 schema 默认值覆盖。
2. **显式参数 > 配方 > 引擎默认**（优先级链不变）。
3. `ext.tela` 直通合并仍在最后，高级调用者可覆盖任意引擎键。

### 16.3 提示词接收校验（validate_prompt）

外部 Agent 写的 prompt 在 quote / translate / jobs 三处统一过
`validate_prompt`：

- **空校验**：`prompt` 为 required 的 profile 拒绝全空白（400 PARAM_INVALID）。
- **占位符越界**：`<Picture N>` / `<Video N>` / `<Audio N>` 的 N 必须 ≤
  实际上传的输入数。索引约定：
  - image：`<Picture 1..k>` ↔ `reference_images[k]`（1..4）
  - video：`<Picture 1>`=first_frame，`<Picture 2>`=last_frame
  - swap：`<Picture 1>`=role_image，`<Picture 2..>`=extra_reference_images；
    `<Video 1>`=guide_video；`<Subject N>`/`<Shot N>` 为自由文本不校验
- **未知占位符**：`<...>` 内不是已知 token（如拼错 `<Picutre 1>`）→ 拒绝，
  `details.allowed` 列出合法形式，杜绝静默死引用。
- 通过校验的 prompt 原样进入引擎；TEP **不改写、不截断**（改写属
  `/api/polish-prompt` 的职责，见 §15）。

`GET /engine/v1/dictionary/{profile}` 的 `prompt_spec` 携带完整语法说明，
外部 Agent 接入时先读字典再写 prompt 即可一次通过。
