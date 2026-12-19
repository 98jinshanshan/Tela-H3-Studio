---
name: tela-engine
description: 发现并调用本机 Tela Studio 引擎（经 Tela Dock 万能插口）查询状态、握手、列出能力与自检；为生成图片、视频、换人、超分及外部应用接入提供统一入口。用户提到 Tela、Tela Dock、引擎状态、attach、能力协商、完整性校验、quote、submit、生成任务、取产物时应触发本 Skill。支持 quote 预检、幂等下单、SSE 事件、任务取消与资产上传下载；胖包形态可自动拉起内置 Dock。
agent_created: true
---

# tela-engine

调用本机 Tela 引擎的标准入口。先自检，再握手，不直接猜端口、不拼 HTTP、不改 Tela 源码。

## 何时用

- 用户要求连接 / 检查 Tela Studio 或 Tela Dock；
- 用户要求查看引擎能力、插头、完整性、会话状态；
- 用户要求生成图片/视频、预检报价、提交任务、监控进度、取回产物；
- 外部应用或 Agent 需要接入 Tela 生产链路。

## 何时不用

- 与 Tela 无关的编程、聊天、文档写作；
- 纯本地文件整理、不涉及引擎接口的运维操作。

## 三步铁律

1. 执行 `py -3.11 scripts/tela.py doctor` 自检；
2. 执行 `py -3.11 scripts/tela.py capabilities` 确认 plug、binding、integrity、limits；
3. 需要会话时执行 `py -3.11 scripts/tela.py attach`，再用 `status` 复核。

出现 `INTEGRITY_FAILED` 时立即停止，不重试、不绕过，直接上报用户。

## 胖包自动拉起（有 assets/bundle.json 时）

首次触发若发现没有 Dock 在跑，执行 `py -3.11 scripts/tela.py boot`：
幂等拉起内置 Dock（单实例仲裁——探测到已有实例直接复用，不会起第二个抢显卡）。
之后 `doctor` / `attach` 等命令也会在需要时自动 boot。设置 `TELA_NO_BOOT=1` 可禁用自动拉起。

## 工作流与红线

读取 `WORKFLOW.md` 并按其执行。重点：

- 不修改 Tela 的 9 个受保护文件；
- 不调用 `/api/settings`、`/api/update/*`、`/api/llm/*`、`/api/mcp/*`、`/api/integrity/*` 等管理接口；
- 遇到 `SCOPE_DENIED` 跳过，不换路径绕过；
- 产物只通过资产接口取，不猜本机绝对路径；
- 作业链路（`quote` / `submit` / `events` / `cancel` / `jobs` / `assets`）需要 `native.v1` 插头，即 `tup-socket` + `tep-server` 已启用；否则 `attach` 会降级到 `legacy.v053`（只读），并在输出里如实说明。

## 命令速查

```text
py -3.11 scripts/tela.py boot          # 胖包：幂等拉起内置 Dock
py -3.11 scripts/tela.py discover
py -3.11 scripts/tela.py doctor
py -3.11 scripts/tela.py attach
py -3.11 scripts/tela.py capabilities
py -3.11 scripts/tela.py status
py -3.11 scripts/tela.py quote  --profile std.image.standard@1 --param prompt='"..."'
py -3.11 scripts/tela.py submit --profile std.image.standard@1 --param prompt='"..."'
py -3.11 scripts/tela.py events <job_id> --timeout 300
py -3.11 scripts/tela.py jobs
py -3.11 scripts/tela.py cancel <job_id>
py -3.11 scripts/tela.py assets upload <file> | assets download <asset://sha256:...> --out <path>
```

## 参考

需要字段细节时读 `WORKFLOW.md` 第 8 节列出的协议文档，不把整份协议放进常驻上下文。
