# TUP-1：Tela 万能适配插口协议 v1

- 协议编号：TUP-1（Tela Universal Plug 1）
- 版本：v1.0（2026-12-17，草案定稿）
- 定位：**半成品万能插口**。一端已经接好 Tela 引擎，另一端等待外部应用接入；插头侧不必为每个业务重写对接，只要符合任意一种已支持插头（或按本协议新增插头），就能互通。同时统一承担**本地端口发现**与**云端 GPU 实例发现**。
- 依赖：`native.v1` 插头即 `TelaDock/docs/TEP-1_引擎标准接口协议_v1.md`（下称 TEP-1）；其余插头为不同方言的翻译适配器。

---

## 1. 为什么需要它

TEP-1 定义的是"现代标准口"。现实中外部应用有三种插头：

1. **原生 Type-C**：直接实现 TEP-1 的新应用（漫剧生产线、新工作台）——能力最全；
2. **另一种现代通用线（"苹果线"）**：会用 MCP / 结构化工具调用的 Agent 与集成平台，不可能为了 Tela 改写成 TEP-1；
3. **旧版手机插头**：已经按 Tela v0.5.x 的 `/api/*` 写死的老客户端、脚本、旧版界面。

以及两种"口"所在的位置：

- **本地口**：同一台机器上应用通过端口探测找到引擎；
- **云端口**：连到云端 GPU 实例上的同一套引擎，需要注册、发现、寻址。

TUP-1 把这两件事合成一个东西：**一个插座进程（可内嵌或独立 sidecar），左侧绑定 Tela，右侧同时接受多种插头，并对外广播自己（本地端口文件 / mDNS 可选 / 云端 Locator 注册）**。插座只做协议翻译与寻址，不做业务逻辑，也不复制模型流水线。

```
外部应用                                   万能插口 (TUP-1)                          Tela 引擎
┌──────────────┐   native.v1 (TEP-1)   ┌──────────────────────┐   绑定 (TEP-1或内部)   ┌────────────┐
│ 漫剧生产线    │ ────────────────────▶ │ /plug/native/v1/*    │ ───────────────────▶ │ 队列/编译器 │
│ 新工作台      │                       │ /plug/mcp           │                      │ 模型运行器  │
├──────────────┤   mcp.v1 (JSON-RPC)   │ /plug/legacy/api/*   │                      │ 图库/完整性 │
│ Agent / 集成  │ ────────────────────▶ │                      │                      └────────────┘
├──────────────┤   legacy.v053         │ 归一化 → 能力协商     │        ▲
│ 旧脚本/旧客户端│ ────────────────────▶ │ 发现/会话/资产/事件   │        │ 启动自检：绑定就绪
└──────────────┘                       └──────────┬───────────┘
                                                   │ 注册/心跳
                                         ┌─────────▼─────────┐
                                         │ Locator（云端发现）│ ←── 外部宿主按 profile/区域查询
                                         └───────────────────┘
```

"半成品"的含义：

- 插座可以先于全部插头就绪就上线：先接好 Tela（绑定），先提供 `hello` 与 `native.v1`、`legacy.v053`，`mcp.v1` 等后续插头按注册表挂入，不改 Tela 代码；
- 外部应用也只需实现**一种插头的最小集**（最早可用的是 `legacy.v053` 的"上传→提交→轮询→取件"）即可互通，不用理解全部协议；
- Tela 没启动时插座仍可运行，`hello` 里 `bindings[].state` 为 `unavailable`，绑定自动重连，不被视为插座故障。

---

## 2. 术语

| 术语 | 说明 |
|---|---|
| Socket（插口/插座） | 实现本协议的进程或进程内模块，`socket_id` 唯一 |
| Binding（绑定） | 插座到已接好引擎的连接配置与状态，v1 一个插座绑定一个引擎实例 |
| Plug（插头） | 一种方言协议，用 `plug id` + 版本标识，如 `native.v1`、`mcp.v1`、`legacy.v053` |
| Mount（挂载点） | 某插头在插座上的路径前缀，如 `/plug/native/v1` |
| Attach（统合握手） | `POST /socket/v1/attach`：任意插头通用的接入握手，换会话令牌与议定能力 |
| Locator（发现服务） | 可选的中心/局域网注册表，用于云端与跨机发现 |
| Scope（发现域） | `local` 或 `cloud` |
| DiscoveryRecord（发现记录） | 本地与云端统一的实例描述对象，见第 7 节 |

---

## 3. 插座自身协议（与插头无关的公共面）

所有插座都必须实现以下端点，路径固定，无需先知道对方是什么插头。

### 3.1 `GET /.well-known/engine-socket`（无需鉴权）

```json
{
  "socket_protocol": "tup/1",
  "socket_id": "sock_3fa9c1d2",
  "socket_version": "0.1.0",
  "scope": ["local"],
  "endpoint": "http://127.0.0.1:17900",
  "bindings": [
    {
      "binding_id": "tela-main",
      "engine_id": "tela",
      "instance_id": "tela-7f3a9c21",
      "engine_version": "0.5.3",
      "engine_protocol": "tep/1",
      "state": "ready",
      "ready": true
    }
  ],
  "plugs": [
    { "id": "native.v1", "mount": "/plug/native/v1", "status": "stable", "protocol": "tep/1" },
    { "id": "mcp.v1", "mount": "/plug/mcp", "status": "beta", "protocol": "mcp/2025-03-26" },
    { "id": "legacy.v053", "mount": "/plug/legacy", "status": "compat", "protocol": "tela-http/v0.5.3" }
  ],
  "auth": {
    "local": "loopback-or-session-token",
    "cloud": "bearer-or-ticket",
    "attach_endpoint": "/socket/v1/attach"
  },
  "discovery": {
    "port_range": [17900, 17909],
    "locator": null,
    "record_ttl_sec": 45
  },
  "limits": { "max_asset_bytes": 67108864 },
  "integrity": { "ok": true, "signature": "<base64>" }
}
```

- `bindings[].state`：`ready | degraded | unavailable`；`unavailable` 表示已配置但 Tela 当前未连上，客户端可等待重试。
- `plugs[]` 是插头注册表当前有效条目，外部据此决定用哪种插头接入。
- 客户端可校验 `integrity.signature`，也可仅记录；`integrity.ok=false` 时插座仍应答 `hello`，但 `attach` 会失败（见第 8 节）。

### 3.2 `POST /socket/v1/attach`（统合握手）

任何插头都先走这一步拿会话与挂载点，或对 `native.v1` 直接走 TEP-1 握手（二选一，推荐统一走 attach）。

请求：

```json
{
  "socket_protocol": "tup/1",
  "plug": "native.v1",
  "host": { "app_id": "drama-line", "name": "漫剧生产线", "version": "2.3.0" },
  "wants": [ { "profile": "std.video.fl2va@1", "tiers": ["balanced", "eco"] } ],
  "constraints": { "egress": "local", "priority": "normal" }
}
```

响应 `201`：

```json
{
  "session_id": "ses_5c1e0a7b",
  "token": "<socket-session-token>",
  "plug": "native.v1",
  "mount": "/plug/native/v1",
  "socket_id": "sock_3fa9c1d2",
  "expires_at": "2026-12-18T08:00:00+08:00",
  "agreed": [
    { "requested": "std.video.fl2va@1", "profile": "std.video.fl2va@1", "state": "accepted", "tier": "balanced" }
  ],
  "rejected": [],
  "notes": []
}
```

规则：

1. `plug` 必须是 `hello.plugs[].id` 之一；否则 `415 PLUG_UNSUPPORTED`，`details.supported_plugs` 给出可用列表。
2. 会话令牌作用于该插头的 `mount` 前缀与插座公共资产端点；每个插头用自己的方言鉴权方式携带（HTTP `Authorization: Bearer`；MCP 亦然；legacy 支持 token 或回环直连）。
3. 能力协商由插座转交 TEP-1 绑定完成，结果原样返回；全部未命中返回 `422 NO_COMMON_PROFILE`。
4. `legacy.v053` 不要求 `wants`：宿主不声明能力时，插座默认接受该插头支持的全部固定能力，`agreed` 返回其静态能力摘要。
5. `scope` 含 `cloud` 时，`endpoint` 必须为 HTTPS；本地回环 HTTP 只在 `local` 域有效。

### 3.3 插座公共资产代理

- `GET /socket/v1/assets/{asset_or_artifact_ref}`：用当前会话令牌流式取资产/产物，支持 `Range`、`206`；屏蔽底层引擎与 Tela 输出目录差异。`asset_or_artifact_ref` 接受 `asset://sha256:...` 与 `artifact://...` 两种引用的 URL 安全编码形式，也接受裸 sha256。
- `POST /socket/v1/assets`：统一上传入口（multipart `file`），任何插头都可用；返回与 TEP-1 相同的资产对象。主要用于 `mcp.v1` 等不自带上传的插头，避免重复实现。

### 3.4 其他公共端点

- `GET /socket/v1/status`：插座与绑定状态（需会话令牌或回环），包含绑定健康、活跃会话数、队列摘要（来自引擎）。
- `POST /socket/v1/detach`：主动结束会话，释放令牌与租约。

---

## 4. 插头定义（v1 三种）

### 4.1 `native.v1` — 原生插头（Type-C）

- 协议：TEP-1，`mount` 为 `/plug/native/v1`；插座将 `mount` 之后的路径按 TEP-1 透传/代理到绑定引擎（等价于引擎的 `/engine/v1`）。
- 能力：manifest 声明的全部 Profile、SSE 事件、`quote`、优先级与租约、`ext` 透传、幂等、取消。
- 这是唯一"满功率"插头；其他插头都是它的受限映射。

### 4.2 `mcp.v1` — 现代通用插头（"苹果线"）

- 协议：MCP Streamable HTTP，JSON-RPC 2.0，挂载 `/plug/mcp`；用于 Agent/集成平台，不需要改写其调用框架。
- 鉴权：`Authorization: Bearer <socket token>`。
- 工具集由 `hello.bindings` 对应的 manifest **动态生成**（不再手工维护子集）：

| 工具 | 用途 | 对应 TEP-1 |
|---|---|---|
| `list_profiles` | 列出 Profile 与参数 Schema 摘要 | manifest |
| `get_job` / `list_jobs` | 查状态 | `GET /jobs/{id}` / `GET /jobs` |
| `submit_job` | 通用提交：`{profile, params, inputs, output, tier?, idempotency_key?}` | `POST /jobs`（同步等待过久时返回 `job_id`，由宿主轮询） |
| `cancel_job` | 取消 | `POST /jobs/{id}/cancel` |
| `quote_job` | 预检报价 | `POST /quote` |
| `upload_asset` | Base64 上传小文件（受 `max_asset_bytes` 限制） | `POST /assets` |
| `get_artifact_url` | 取产物下载地址（带短期令牌） | `GET /assets/{sha}` |

- 兼容别名：保留 Tela 旧 MCP 工具名 `submit_image`、`submit_video`、`submit_swap`、`get_task_status`，内部映射到 `submit_job`/`get_job`；新代码应使用上表。
- 限制：v1 不提供服务端推送（无 SSE），靠轮询；`ext` 作为 `submit_job` 的可选对象原样透传。

### 4.3 `legacy.v053` — 旧版插头（旧手机插头）

- 协议：Tela v0.5.3 现有 `/api/*` 的一个安全子集，挂载 `/plug/legacy`（即 `/plug/legacy/api/...` 转发到 Tela 的 `/api/...`）；老客户端只需把基地址从 `http://127.0.0.1:17860` 换成 `http://127.0.0.1:17900/plug/legacy` 即可，不改请求/响应字段。
- 默认回环直连（兼容旧脚本无令牌），可配置要求 Bearer。
- 白名单（仅这些路径允许穿透）：

| 路径 | 说明 |
|---|---|
| `GET /api/status` | 引擎状态（旧客户端用来确认就绪） |
| `POST /api/upload` | 上传媒体 |
| `POST /api/generate/image`、`/video`、`/swap`、`/upscale` | 四类提交（全部子模式/引擎字段保持原样） |
| `GET /api/queue` | 队列快照 |
| `GET /api/task`、`POST /api/task/cancel` | 运行态与取消 |
| `GET /api/history/{task_id}` | 历史任务详情（含结果） |
| `DELETE /api/queue/{task_id}`、`POST /api/queue/pause`、`GET /api/logs/stream` | 队列与日志 |
| `POST /api/extract-last-frame`、`POST /api/storyboard/concat`、`POST /api/video/detect-cuts` | 结果后处理工具 |

- 禁止穿透（返回 `403 SCOPE_DENIED`）：`/api/settings`、`/api/update/*`、`/api/llm/*`、`/api/analyze-media`、`/api/ai-write-prompt`、`/api/polish-prompt`、`/api/swap/watch-prompt`、`/api/refmod*`、`/api/download-*`、`/api/quantize*`、`/api/fix-*`、`/api/setup-*`、`/api/pick-folder`、`/api/scan-model-directory`、`/api/gallery/delete`、`/api/open-folder`、`/api/storage/*`、`/api/queue/auto-shutdown*`、`/api/mcp/*`、`/api/integrity/verify`、`/api/integrity/status`。
- 无能力协商、无幂等、无 `priority`（按 `normal` 处理）、无事件模型（沿用旧轮询与旧日志流）。

### 4.4 插头矩阵

| 能力 | `native.v1` | `mcp.v1` | `legacy.v053` |
|---|---|---|---|
| Profile 覆盖 | manifest 全部 | manifest 全部（经 `submit_job`） | 固定四类提交 + 旧工具 |
| 事件 | SSE（TEP-1） | 轮询（v1） | 旧轮询 / 旧日志流 |
| 能力协商 / 降级说明 | 有 | 有（attach） | 无（静态全集） |
| `quote` | 有 | 有 | 无 |
| 幂等 | 有 | 有（参数透传） | 无 |
| 优先级 | 有 | 有（attach） | 无 |
| `ext` 透传 | 有 | 有 | 不适用（字段本身即全部方言） |
| 资产上传 | `POST /assets` | `upload_asset` 或公共 `POST /socket/v1/assets` | `POST /api/upload` |
| 产物取回 | `GET /assets/{sha}` | URL（短期令牌）或公共资产代理 | 旧结果路径 / URL |
| 鉴权 | 会话 Bearer | 会话 Bearer | 回环 / 可选 Bearer |

### 4.5 插头注册表（可扩展）

插座从内置表 + 可选目录 `plugs.d/*.json` 加载插头定义，条目结构：

```json
{
  "id": "myplug.v1",
  "status": "beta",
  "protocol": "myproto/1.0",
  "mount": "/plug/myplug",
  "transport": "http-json",
  "auth": { "type": "bearer" },
  "capabilities": {
    "profiles": ["std.video.fl2va@1"],
    "features": ["submit", "poll", "upload", "artifact-url"]
  },
  "detection": { "path_prefix": "/plug/myplug", "probe": { "method": "GET", "path": "/hello" } },
  "adapter": "myplug_adapter"
}
```

新增插头 = 一个适配器模块 + 一条注册条目，不改 Tela 引擎与 TEP-1。存在 `plugs.d/` 中无法识别的插头 id 时，插座跳过并在 `hello` 的 `notes` 中说明，不影响其他插头。

**插头识别规则**（避免靠猜）：

1. 显式 `POST /socket/v1/attach` 的 `plug` 字段；
2. 已带挂载前缀的路径（`/plug/<id>/...`）；
3. 根路径旧探测：`/mcp` 上的 JSON-RPC `initialize` 视为 `mcp.v1`；`/api/*` 视为 `legacy.v053`（只在该路径位于挂载点内时）；其余返回 `415` 并给出 `hello` 地址。
   不对请求体做模糊嗅探；未知路径一律明确报错。

---

## 5. 归一化规则

所有插头最终映射到 TEP-1 的规范模型，再由绑定送往引擎：

| 规范对象 | TEP-1 定义 | 各插头的映射 |
|---|---|---|
| Session | `session_id` + 令牌 + 议定 Profile + 优先级 | native 原生；mcp 由 attach 生成，工具调用携带令牌；legacy 隐式会话（无令牌时按回环单会话） |
| Job | 信封 + Profile + `inputs`/`params`/`ext` | native 原样；mcp `submit_job` 参数即信封核心；legacy 依据路由判断类型，`out_name`、子模式、`swap_engine` 等落入对应 `x-tela.*` 或 `std.*` Profile 的等价提交 |
| Asset | `asset://sha256:...` | native 原生；mcp Base64 或公共上传；legacy `/api/upload` 的本地绝对路径/ID 由插座登记为资产或内部别名 |
| Artifact | `artifact` 数组 + `asset` 引用 | native 原生；mcp 返回摘要与下载 URL；legacy 转换为旧响应字段（不改变字段名） |
| Error | TEP-1 错误对象 | 见第 8 节 |

约束：

- 翻译只改**语法**，不改语义；但方言表达不了的东西按插头能力矩阵明确降级（例如 `legacy.v053` 无法表达 `priority=batch`，一律按 `normal`）。
- 未知 `ext` 必须继续"忽略不报错"；legacy 的旧字段始终原样转发，不做删改。
- 归一化失败（如 legacy 提交里引用了不存在路径）必须返回该插头原生的错误形式，同时带规范错误码。

---

## 6. 本地发现

### 6.1 发现顺序

1. 宿主配置显式 `endpoint`（最高优先）；
2. 本地端口文件；
3. 端口段探测：
   - `17860–17889`：Tela/内嵌插口所在端口（`GET /.well-known/engine-socket`；老版本无此端点时退回 `GET /api/status` 判断是否为 Tela v0.5.3）；
   - `17900–17909`：独立 sidecar 插口默认端口段（探测 `GET /.well-known/engine-socket`）。
4. 探活超时建议 300 ms/候选，命中返回 200 且 `socket_protocol` 匹配 `tup/1`（或 TEP-1 `manifest.protocol=tep/1`）才采纳。

### 6.2 本地端口文件

实现落盘于 Tela 用户配置目录（Windows：`%LOCALAPPDATA%\TelaStudio\sockets.json`；其他平台：`~/.config/tela/sockets.json`），仅本机当前用户可读：

```json
{
  "updated_at": "2026-12-17T08:30:00+08:00",
  "sockets": [
    {
      "socket_id": "sock_3fa9c1d2",
      "scope": ["local"],
      "endpoints": ["http://127.0.0.1:17900"],
      "pid": 12345,
      "started_at": "2026-12-17T08:00:00+08:00"
    }
  ]
}
```

- 启动时写入/更新条目；退出时删除；崩溃残留条目由客户端通过探活识别并忽略。
- 可选 mDNS 广播 `_tela-socket._tcp.local`（`hello` 摘要 + `endpoint`），v1 不强制。

---

## 7. 云端 / 多实例发现（Locator）

云端 GPU 实例与同机多实例都用同一套东西表达：**每个插座注册成一条 `DiscoveryRecord`**。多实例不再是引擎协议概念，而是 Locator 上多条记录：选哪条由宿主的查询条件（profile、区域、负载）决定。

### 7.1 DiscoveryRecord（本地与云端共用）

```json
{
  "socket_id": "sock_3fa9c1d2",
  "scope": "cloud",
  "endpoint": "https://gpu-01.example.com:17900",
  "region": "cn-east-1",
  "socket_protocol": "tup/1",
  "bindings": [
    { "engine_id": "tela", "instance_id": "tela-7f3a9c21", "engine_version": "0.5.3", "state": "ready" }
  ],
  "plugs": ["native.v1", "mcp.v1"],
  "profiles": ["std.video.fl2va@1", "std.upscale@1"],
  "tiers": ["turbo", "balanced"],
  "load": { "queue_depth": 2, "busy": false },
  "expires_at": "2026-12-17T08:31:15+08:00",
  "signature": "<socket 私钥对规范化记录签名>"
}
```

### 7.2 注册与心跳

- 插座配置 `TELA_LOCATOR_URL` 且 `scope` 含 `cloud` 时启用：
  - `PUT {locator}/v1/sockets/{socket_id}`，请求体为 `DiscoveryRecord`；返回 `{ "ttl_sec": 45 }`。
  - 每 15 秒刷新一次；正常下线 `DELETE {locator}/v1/sockets/{socket_id}`；异常掉线由 TTL 过期剔除。
  - 仅在 `bindings[].state == "ready"` 时对外声明 `ready`；否则记录仍可存在但 `state=degraded|unavailable`，由宿主过滤。

### 7.3 查询

`GET {locator}/v1/sockets?plug=native.v1&profile=std.video.fl2va@1&tier=balanced&region=cn-east-1&state=ready&limit=20&cursor=`

响应：

```json
{
  "items": [ { "socket_id": "sock_3fa9c1d2", "scope": "cloud", "endpoint": "https://gpu-01.example.com:17900", "profiles": ["std.video.fl2va@1"], "load": { "queue_depth": 2, "busy": false }, "signature": "..." } ],
  "next_cursor": null
}
```

### 7.4 客户端接入口径

1. 用 Locator 查询（或本地端口探测）得到候选 `DiscoveryRecord`；
2. 向 `endpoint` 发 `GET /.well-known/engine-socket`，核对 `socket_id` 与记录一致、`integrity.ok=true`；
3. `POST /socket/v1/attach` 选插头并协商；
4. 按该插头挂载点工作；断线则回到第 1 步重新选。

- `scope=cloud` 必须 HTTPS；令牌/票据由部署方或 Locator 下发，客户端不得把本地回环的免鉴权假设带到云端。
- 若 Locator 不可达，本地发现路径不受影响。

---

## 8. 错误归一化

插座自身错误沿用 TEP-1 的 `{"error":{code,message,retryable,details}}` 外壳；各插头按各自方言呈现：

| 场景 | HTTP | code | 呈现方式 |
|---|---|---|---|
| 插头不支持 | 415 | `PLUG_UNSUPPORTED` | 统一错误体，`details.supported_plugs` |
| 插头协议版本不兼容 | 426 | `PLUG_VERSION_UNSUPPORTED` | 附 `hello` 地址 |
| 引擎绑定不可用 | 503 | `NO_ENGINE_BINDING` | `retryable=true` |
| 完整性校验失败 | 403 | `INTEGRITY_FAILED` | 三插头一致，不重试 |
| 会话无效/过期 | 401 | `UNAUTHORIZED` / `SESSION_EXPIRED` | MCP 为 JSON-RPC error，`data.code` 同码 |
| 越权路径 | 403 | `SCOPE_DENIED` | legacy 返回旧式 `{"detail": "..."}` + 头 `X-Engine-Code: SCOPE_DENIED` |
| 引擎业务错误 | 按 TEP-1 | TEP-1 错误码 | native 原样；mcp 转为 tool result `isError=true` 且 `content[0].text` 为 JSON 错误对象；legacy 保持旧 HTTP 状态与 `detail`，同时加 `X-Engine-Code` |

要求：所有插头都能让客户端拿到**同一套规范错误码**，只是在传输外壳上做适配，确保"换插头不换错误处理"。

---

## 9. 安全

1. **默认只开本地回环**。socket 的 `endpoint` 绑定 `127.0.0.1`；对局域网/公网开放必须显式配置，且 `scope` 记为 `cloud`。
2. 云端必须 HTTPS；由 sidecar 终止 TLS 或前置反向代理；不接受明文跨机。
3. 每个插头独立白名单；`legacy.v053` 永不放行管理接口（见 4.3），新插头默认只允许"提交/查询/资产/事件"四类动作。
4. 会话令牌绑定 `socket_id + plug + session_id`，只在该挂载点有效；`detach`/过期即失效。
5. 资产代理按令牌作用域校验：`artifact://` 引用只能被创建它所属会话的后代会话读取；`asset://` 只允许本会话上传或本会话作业产出的内容。
6. 上传上限统一使用 `hello.limits.max_asset_bytes`；超限 `413 MEDIA_TOO_LARGE`。
7. 不记录 Base64 媒体内容、完整令牌；日志脱敏。
8. Locator 记录带签名，客户端可校验证书链与记录签名；防伪造注册。

---

## 10. 部署形态

### 形态 A：内嵌插口（本地首选）

- 作为路由模块挂进 Tela 进程（新增代码与路由，不改受保护文件）；与 `/engine/v1` 同端口（如 17860），`/.well-known/engine-socket`、`/socket/*`、`/plug/*` 同域提供。
- 优点：零额外进程、同源、本地端口文件最简单。
- 绑定方式：进程内直接绑定引擎（`binding.transport = "inproc"`）。

### 形态 B：Sidecar 插口（云端/共享机器首选）

- 独立进程（Node/Python 均可），启动参数/环境变量：
  - `TELA_BINDING_ENDPOINT=http://127.0.0.1:17860`（TEP-1 或 legacy 探测）
  - `TELA_SOCKET_HOST=0.0.0.0`、`TELA_SOCKET_PORT=17900`
  - `TELA_LOCATOR_URL=https://locator.example.com`、`TELA_SCOPE=local,cloud`
  - 令牌/TLS 配置
- 负责 TLS 终止、鉴权、Locator 注册、把多个方言翻译到本机 Tela；Tela 本身仍只监听回环。
- **云端多台 GPU 机器** = 每台一个 sidecar、一条 Locator 记录；不要在一个 sidecar 里聚合多台引擎（v1 一插口一绑定，多机由 Locator 层调度）。

### 形态 C：仅发现代理（可选，后续）

- 不绑引擎，只广播 `hello` 与 `DiscoveryRecord` 指向远端引擎；v1 不要求。

---

## 11. 实现分期（半成品路线）

| 阶段 | 交付 | 验证 |
|---|---|---|
| S1 插座骨架 + 本地发现 | 内嵌或 sidecar 的 `hello`、端口文件、端口探测 | 宿主可发现 socket、读到 `bindings` 状态 |
| S2 `legacy.v053` + 绑定 | 绑定 Tela 现有 `/api/*` 白名单透传、旧客户端改基址可用 | 旧生成脚本/控制台路径可经 `/plug/legacy` 跑通一个镜头 |
| S3 `native.v1` | TEP-1 端点落地（或 socket 代理到 `/engine/v1`）+ attach 协商 | 原生宿主完成 manifest→attach→submit→events→取件闭环 |
| S4 `mcp.v1` | 由 manifest 生成工具；保留旧工具别名 | Agent 经 `/plug/mcp` 提交视频并取回产物 |
| S5 Locator | 注册/心跳/查询、云端 TLS 与票据 | 云端 GPU 实例可被按 profile 查到并成功 attach |

---

## 12. 验收清单

- [ ] `GET /.well-known/engine-socket` 在 Tela 未启动时仍返回 200，且 `bindings[].state=unavailable`
- [ ] Tela 启动后绑定自动恢复 `ready`，无需重启插口
- [ ] 未知插头 attach 返回 `415` 并列出可用插头
- [ ] 同一 socket 同时服务 `native.v1` 与 `legacy.v053` 会话，互不干扰
- [ ] `legacy.v053` 访问任一管理接口返回 `403` 且带 `X-Engine-Code`
- [ ] `/socket/v1/assets/{ref}` 支持 Range 且受会话作用域限制
- [ ] 本地端口文件与端口段探测均能找到 socket；陈旧条目被探活忽略
- [ ] Locator 注册心跳、TTL 过期、按 profile 查询、signed record 校验一致
- [ ] `scope=cloud` 的端点拒绝明文 HTTP
- [ ] 三种插头遇到同一业务失败（如 `INSUFFICIENT_VRAM`）都能拿到同一规范错误码
- [ ] 日志不出现令牌明文与 Base64 媒体

---

## 13. 与 TEP-1 的关系

- TEP-1 是"标准口本身"——能力模型、Profile 语义、状态机与错误码的定义都在那里，TUP-1 不重复定义；
- TUP-1 是"插座"——把 TEP-1 与两种现实方言一起收进一个等待接入的通用口，并补上本地/云端的发现与寻址；
- 两者都只新增接口层，不要求修改 Tela 现有 `/api/*`、任务队列、编译器或 9 个受保护文件；
- 先落 TEP-1（从只读 manifest 开始），再落 TUP-1 的 S1/S2，是风险最低的顺序。
