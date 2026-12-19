# TSK-1 · Agent Skill 适配方案 v1

> 目标：把 Tela 引擎的生产能力，做成**任意 Agent 装上就能调用**的 Skill。
> 前提：不修改 Tela 的 9 个受保护文件；协议层（TEP-1/TUP-1）与 Dock 插件均位于仓库外。
> 状态：设计稿。截至本文写作，TEP-1/TUP-1 端点**尚未在代码中实现**，D0 只提供 `/__dock/api/*` 与 `/api/*` 代理。

---

## 1. 结论

可以，而且 Skill 正是整条链路里缺的那一环。

前面已经完成的东西，各自解决不同问题：

| 层次 | 解决什么 | 类比 | 现状 |
|---|---|---|---|
| TEP-1 / TUP-1 协议 | 插头长什么样、怎么握手、怎么传数据 | Type-C 规格书 | 文档已完成，代码未实现 |
| Dock + 插件 | 把插座真正装到机器上、把 Tela 接进来 | 插线板 / 适配器 | D0 骨架已跑通 |
| MCP `:17890` | 一种具体的工具总线插头 | 一种线材标准 | Tela 自带，能力是子集 |
| **Skill** | **教 Agent 怎么发现、握手、下单、取件、避坑** | **设备里的驱动 + 说明书** | **本文要设计的** |

协议再标准，Agent 不知道"先探测哪个端口、attach 带什么参数、shots 任务怎么拆、失败码怎么处理"，一样用不起来。Skill 就是把这些程序性知识装进 Agent 的东西。

---

## 2. Skill 在链路里的准确定位

Skill **不是**新的协议，也**不是**服务端。它是安装在 Agent 侧的三样东西：

1. **触发知识**（SKILL.md）：什么用户意图该用它；
2. **工作流**（SKILL.md 正文）：发现 → 握手 → 报价 → 下单 → 监控 → 取件 → 取消，每一步做什么；
3. **确定性脚本**（scripts/）：把上面每一步封装成命令行，避免 Agent 每次现写 HTTP、拼错字段。

关键判断：**让脚本承担协议细节，让 SKILL.md 承担决策与红线**。协议文档放 `references/`，按需加载，不占常驻上下文。这符合 skill 的三级渐进加载（metadata → SKILL.md → references/scripts）。

---

## 3. 跨平台现实：一份内核 + 多份薄壳

"一个 Skill 适配所有 Agent"不能靠把同一份文件到处复制——各家的入口格式不一样：

| Agent | Skill 入口 | 格式要点 |
|---|---|---|
| WorkBuddy / CodeBuddy | `~/.workbuddy/skills/<id>/SKILL.md` | YAML frontmatter：`name`、`description`、`agent_created` |
| Claude Code | `~/.claude/skills/<id>/SKILL.md` | 同源格式，基本可直接复用 |
| Cursor | `.cursor/rules/<id>.mdc` | frontmatter：`description`、`globs`、`alwaysApply` |
| OpenAI Codex | `AGENTS.md` | 纯 Markdown 指令，无 frontmatter |
| Gemini CLI | `GEMINI.md` | 纯 Markdown 指令 |
| 任意 Agent | 一份提示词 Markdown | 就是已有的 `外部接入提示词包.md` |

因此采用 **内核 / 薄壳分离**：

```text
tela-engine-kernel/            ← 内核，Agent 无关，唯一真相
├── scripts/tela.py            ← 纯 Python CLI，只依赖标准库 + httpx
├── references/                ← TEP-1/TUP-1 协议原文、Profile 表、错误码
├── assets/bundle.json         ← 插件/Dock 版本锁定（胖 skill 用）
└── WORKFLOW.md                ← 与前端无关的通用工作流正文

薄壳（每个 Agent 一份，只有几行）：
├── workbuddy/SKILL.md         ← frontmatter + "读 WORKFLOW.md 并执行"
├── claude-code/SKILL.md       ← 同上
├── cursor/tela.mdc            ← Cursor 格式 + 同上
├── codex/AGENTS.md            ← 纯文本 + 同上
└── generic/prompt.md          ← 已有提示词包
```

**好处**：协议升级、脚本修 bug 只改内核一次；某个 Agent 的格式变了只改对应薄壳。这正是你前面说的"一个协议匹配多种业务"在 Agent 侧的映射——内核是通用口，薄壳是各家线材的端子。

---

## 4. 两种分发形态

### 形态 A：瘦 Skill（只带驱动）

- 包里只有内核 + 一份薄壳；**要求机器上已经有 Dock 在跑**。
- Skill 首次触发时：探测 → 发现已有 Dock 就 attach → 没有就报"请先启动 Dock"并给出命令。
- 优点：小、更新快、与 Dock 版本解耦；适合已经部署了 Dock 的机器。
- 缺点：冷启动要先装 Dock。

### 形态 B：胖 Skill（自带 Dock + 插件，即你问的"专用 skill"）

- `assets/` 里打包整个 `TelaDock/` 运行时 + `bundle.json` 锁定的插件包。
- 首次触发时脚本幂等拉起：`python {skill}/assets/teladock/run_dock.py --headless start`，轮询到 `ready`；之后各 Agent 复用同一个 Dock 进程。
- **单实例仲裁**：谁先起谁绑定端口，后来的探测到就复用，不重复拉起——多 Agent 同时装也不会起多个引擎抢显卡。
- 优点：装一个 Skill = 获得完整能力，真正的"插上就能用"；跨机器分发只需一个 zip。
- 缺点：包体积大；Skill 版本与 Dock 版本需通过 `bundle.json` 一起管理。

### 形态 C：专用业务 Skill（在 A 或 B 之上再包一层）

例如 `tela-drama-kit`：把漫剧的"分集→分镜→批次出片"工作流写进 SKILL.md，依赖内核 Skill，自带漫剧专用 Profile 映射和验收清单。这是"一个通用协议 + 多种业务"的终点：**内核只有一个，业务 Skill 可以有很多个**。

---

## 5. 内核脚本设计（`scripts/tela.py`）

脚本本身就是 TUP-1 的**客户端实现**：内置三种插头的驱动，自动挑一个能用的，这就是"万能插口"在 Agent 侧的落地。

```text
tela discover            # 本地端口发现 + sockets.json + 可选 Locator；输出候选列表
tela attach [--plug ...] # 握手；优先 native，降级 mcp，再降级 legacy
tela capabilities        # 打印可用 profile / tier / egress / 完整性状态
tela quote  <json>       # 预检报价
tela submit <json>       # 幂等下单，返回 job_id
tela status <job_id>     # 查状态（含归一化状态机）
tela events [--since N]  # SSE 事件，带序号续传
tela assets <ref>        # 取产物/资产（支持 Range）
tela cancel <job_id>     # 安全取消
tela doctor              # 自检：Dock 在不在、版本、完整性、能连哪种插头
```

**插头自动降级顺序**：`native.v1`（`/engine/v1/*`）→ `mcp.v1`（`/plug/mcp`）→ `legacy.v053`（`/__dock/api/*` + 代理 `/api/*`）。任何一层不可用就退到下一层，并在输出里说明用了哪种插头和降级原因。

**错误码翻译**（SKILL.md 里写清 Agent 该怎么做）：

- `NOT_READY` → 等待 `retry_after` 重试，不报错给用户；
- `UNSUPPORTED_PROFILE` → 换插头或退回 experimental Profile，并明确告知降级；
- `INSUFFICIENT_VRAM` → 给出降分辨率/换引擎/排队三个选项；
- `INTEGRITY_FAILED` → **立即停止，不重试、不绕过**，上报用户；
- `SCOPE_DENIED` → 不碰管理接口，跳过。

---

## 6. SKILL.md 怎么写

frontmatter 示例（WorkBuddy/Claude）：

```yaml
---
name: tela-engine
description: 调用本机 Tela Studio 引擎生成图片、视频、AI 换人、高清超分，或查询/取消任务、读取产物时使用。支持漫剧分镜批量出片与外部应用接入。用户提到 Tela、出图、生成视频、换脸、超分、渲染任务、漫剧出片时应触发本 Skill。
agent_created: true
---
```

正文结构（控制在 5k words 内）：

1. **何时用 / 何时不用**（不用：纯聊天、与 Tela 无关的编程）；
2. **三步铁律**：先 `doctor` 自检 → 再 `capabilities` 确认 profile → 最后才 `submit`；
3. **工作流**：发现/握手/报价/下单/监控/取件，每步给出脚本命令 example；
4. **红线**：不碰 9 个受保护文件；不调用设置/更新/LLM 配置等管理接口；完整性失败立即停；产物只通过 `assets` 取，不猜本机路径；
5. **错误策略**：见第 5 节错误码表；
6. **参考文件索引**：需要详细字段时读 `references/tep1.md`、`references/profiles.md`。

写作风格用祈使句/不定式，不用第二人称——这是给另一个 Agent 读的操作手册。

---

## 7. 专用 Skill（携带插件）的落地细节

1. **打包**：`assets/teladock/` 放 Dock 运行时；`assets/plugins/` 放 `tup-socket`、`tep-server`、`headless-engine` 等；`assets/bundle.json` 锁版本。
2. **幂等启动脚本** `scripts/ensure_dock.py`：
   - 读 `sockets.json` / 探测 17900 → 已就绪则直接返回地址；
   - 未就绪则隐藏拉起（无浏览器、无黑框），轮询 `/__dock/manifest.json` 到 ready；
   - 超时给出日志路径，不静默失败。
3. **升级**：Skill 升级只更新自身目录；Tela 官方升级不影响 Skill；Dock/插件版本由 `bundle.json` 单独锁。
4. **签名**：插件包可用与完整性体系同源的签名校验，拒绝被篡改的插件。

---

## 8. 现状与诚实边界

- TEP-1/TUP-1 **目前只有文档**，代码里没有 `/engine/v1/*`、`/socket/v1/*` 端点。瘦 Skill 的 `native` 插头今天会探测失败，自动降级到 `legacy`（D0 的 `/__dock/api/*` + `/api/*` 代理）——这部分**现在就能用**。
- 要让 `native.v1` 真正可用，需要先实现 `tup-socket` 与 `tep-server` 两个 Dock 插件（TDK-1 里的 P1）：把 TEP-1 的 manifest/session/job/assets/events 映射到 Tela 现有 REST。
- Skill 只走协议/接口，不读 Tela 内部源码、不改任何受保护文件；本地自签密钥的边界仍适用（官方远程校验会判为非官方签名）。

---

## 9. 开发路线

| 阶段 | 内容 | 产物 |
|---|---|---|
| S0 | 用现有提示词包验证工作流（零代码） | 已完成的 `外部接入提示词包.md` |
| S1 | 建内核 + WorkBuddy 薄壳，脚本走 legacy 插头 | 可安装的瘦 Skill，`tela doctor` 能跑通 |
| S2 | 实现 `tup-socket`/`tep-server` 插件，切到 native 插头 | TEP-1 真正可用，三种插头自动降级 |
| S3 | 打胖 Skill（自带 Dock + 插件） | 一个 zip 装完整能力 |
| S4 | 生成 Claude/Cursor/Codex 薄壳；做 `tela-drama-kit` 业务 Skill | 多 Agent 覆盖 + 业务套餐 |

## 10. 验收清单

- [ ] `tela doctor` 在 Dock 已启动时返回 ready 且列出可用 profile；
- [ ]  plugs 按 native → mcp → legacy 自动降级，输出注明所用插头；
- [ ]  同一意图在 WorkBuddy 与 Claude Code 薄壳下得到一致结果；
- [ ]  幂等键重复提交不产生两条任务；
- [ ]  `INTEGRITY_FAILED` 时脚本停止并上报；
- [ ]  胖 Skill 首次触发能幂等拉起 Dock，第二次触发复用同一进程；
- [ ]  9 个受保护文件的 `git diff` 始终为空。
