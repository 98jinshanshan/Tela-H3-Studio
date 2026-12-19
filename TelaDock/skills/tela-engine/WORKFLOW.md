# tela-engine 通用工作流（TSK-1 S1）

本文件是 Skill 内核的与前端无关的工作流正文。Agent 薄壳只负责触发与指向本文。

## 1. 定位

Skill 不是协议，也不是服务端。它是 Agent 侧的三样东西：触发知识、工作流、确定性脚本。
协议细节由 `scripts/tela.py` 承担，决策与红线由本文承担。

依赖链：Agent → Skill 内核 → Dock `tup-socket` → `legacy.v053` 插头 → Tela `/api/*`。
S1 阶段只有 `legacy.v053` 可用；`native.v1` / `mcp.v1` / `quote` / `submit` / `events` / `assets`
需要 `tep-server`（TDK D1 / TUP-1 S3）落地后才能启用。

## 2. 三步铁律

1. 先 `doctor` 自检；
2. 再 `capabilities` 确认 plug、binding、integrity、limits；
3. 最后才允许 `attach` 并进入作业相关动作。

任何一步出现 `INTEGRITY_FAILED`：立即停止，不重试、不绕过，上报用户。

## 3. 命令

```text
py -3.11 scripts/tela.py discover                # 本地端口文件 + 端口段探测
py -3.11 scripts/tela.py doctor                  # 自检：Dock / binding / 完整性 / 插头级别
py -3.11 scripts/tela.py attach                  # 握手，保存会话令牌
py -3.11 scripts/tela.py capabilities           # manifest、plugs、agreed
py -3.11 scripts/tela.py status                 # 插座状态、活跃会话、队列摘要
py -3.11 scripts/tela.py quote   <json>          # S3 起可用
py -3.11 scripts/tela.py submit  <json>          # S3 起可用
py -3.11 scripts/tela.py events  [--since N]     # S3 起可用
py -3.11 scripts/tela.py assets  <ref>           # S3 起可用
py -3.11 scripts/tela.py cancel  <job_id>        # S3 起可用
```

可用环境变量：

- `TELA_DOCK_ENDPOINT`：显式指定 Dock 地址，优先于自动发现；
- `TELA_SOCKET_FILE`：覆盖端口文件位置（默认 `%LOCALAPPDATA%\TelaStudio\sockets.json`）；
- `TELA_SKILL_SESSION_FILE`：覆盖会话令牌保存位置。

## 4. 发现顺序

1. `TELA_DOCK_ENDPOINT`；
2. `sockets.json` 中的 `endpoints`；
3. 端口段 `17900–17909`（独立 sidecar 插口）；
4. 端口段 `17860–17889`（Tela / 内嵌插口）。

命中条件：`GET /.well-known/engine-socket` 返回 200 且 `socket_protocol == "tup/1"`。

## 5. 插头降级

S1 只注册 `legacy.v053`，因此不产生自动降级，但 `doctor` 会明确列出降级原因：

- `native.v1` 未实现：无能力协商、无 SSE、无 quote、无幂等；
- `mcp.v1` 未实现：Agent 工具总线退化为 CLI 调用；
- 引擎未启动：`NO_ENGINE_BINDING`，`retryable=true`。

S3 之后顺序为 `native.v1` → `mcp.v1` → `legacy.v053`，每次降级必须在输出中说明所用插头与原因。

## 6. 红线

- 不修改 Tela 的 9 个受保护文件，`git diff` 始终为空；
- 不通过 `legacy.v053` 调用 `/api/settings`、`/api/update/*`、`/api/llm/*`、`/api/mcp/*`、
  `/api/integrity/*`、`/api/download-*`、`/api/quantize*` 等管理接口；
- 遇到 `SCOPE_DENIED` 直接跳过，不尝试换路径绕过；
- 产物只通过资产接口取，不猜本机绝对路径；
- 完整性签名未就绪时不得假装已签名，按 `hello.notes` 如实说明；
- 官方 Tela 升级由 Dock 自动重连，Skill 不介入。

## 7. 错误策略

| 错误码 | 动作 |
|---|---|
| `NOT_READY` / `NO_ENGINE_BINDING` / `QUEUE_FULL` / `LEASE_EXCEEDED` | 等待后重试，不直接报错给用户 |
| `INTEGRITY_FAILED` | 立即停止，上报用户 |
| `SCOPE_DENIED` | 跳过，不碰管理接口 |
| `PLUG_UNSUPPORTED` | 读 `details.supported_plugs` 换插头，并说明降级 |
| `EGRESS_NOT_SATISFIED` | 说明 scope 限制，不伪造 cloud 出战 |
| `FEATURE_UNSUPPORTED` | 说明需要 `tep-server`（TDK D1 / S3） |
| `SESSION_EXPIRED` | 重新 `attach` |

## 8. 参考索引

- `TelaDock/docs/TEP-1_引擎标准接口协议_v1.md`：Profile、状态机、错误码、资产模型
- `TelaDock/docs/TUP-1_万能适配插口协议_v1.md`：hello、attach、插头矩阵、legacy 白名单、错误归一化
- `TelaDock/docs/TSK-1_Agent_Skill适配方案_v1.md`：内核/薄壳、胖瘦 Skill、开发路线
- `TelaDock/docs/TDK-1_插件全家桶嵌合模型_v1.md`：D1/D2 分期与验收
