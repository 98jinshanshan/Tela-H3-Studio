# CR-1 · 云端自有仓库改造为「Tela 分支插件仓库」初步方案 v0.1

> 状态：初稿 / 待决。本文只做方案与问题梳理，不含仓库改名、remote 改写等实际变更。
> 聚焦场景：**插件 + Agent Skill 结合**（外部 Agent 装 Skill 调用本机/云端 Tela 引擎）。
> 依据：当前仓库实测状态（`origin` = `98jinshanshan/Tela-H3-Studio`，分支 `codex/local-custom-v0.4.13`，本地 ahead 23；`upstream` = `panxxpan/Tela-H3-Studio`）。

---

## 0. 一句话结论

**把自有 fork 重定位为「插件仓库」在工程组织上是对的，但它不减少任何技术或法律层面的限制；真正减少「受保护文件限制」影响的是插件外置架构（已在 TDK-1/TSK-1 设计）。** 因此推荐采用「上游只读镜像 + 插件层自有 + 明确同步白名单」的双层仓库模型，把仓库改名当作治理动作而非权限突破手段。

---

## 1. 先厘清「原项目开发权限限制」到底指什么

这是整个方案的地基。含糊地说「权限限制」会导致选错解法。拆成四类，各自的现实与解法完全不同：

| 限制类别 | 真实来源 | 仓库改名能否减少 | 真正的解法 |
|---|---|---|---|
| **A. 受保护文件改动触发完整性告警** | 本地 `integrity_guard` 校验 9 个文件 SHA-256 + 私钥签名 | **不能**。校验读磁盘文件，与仓库名/remote 无关 | 插件外置（零改 9 文件）；或改后 `sign_integrity.py` 重签（本仓已做） |
| **B. 官方远程签名校验** | `force_remote=true` 时拉官方 manifest，自签判 `untrusted_remote_manifest` | **不能**。取决于密钥归属 | 接受自签边界，或取得官方私钥授权；本地校验路径不受影响 |
| **C. 许可协议条款** | `LICENSE` 第 2/3/5 条：可改但须保留署名/声明/完整性文件，不得收费转卖 | **不能**。法律文本与仓库定位无关 | 合规改造 + 显著标注修改（清单已建于 `TelaDock/docs/二次开发声明与合规清单.md`） |
| **D. GitHub 写权限 / PR 是否被接受** | 账号协作权限 | **部分**。对自己 `origin` 本就有写权；对 `upstream` 改名也拿不到写权 | 继续 fork + 本地分支；想回流只能发 PR，接受与否由上游决定 |

**结论**：A/B/C 无法靠仓库操作解决，D 本来就够用。仓库重定位的收益在**组织与发布治理**（见第 2 节），不要把它当作「绕开限制」的手段——那会落空。

---

## 2. 可行的仓库关系（三选一，推荐 B）

### 方案 A：单仓库 + 分支（现状延续）
- 一个 `origin`，分支 `codex/local-custom-v0.4.13` 承载全部定制，`upstream` 只作 fetch 源。
- 优点：零迁移成本；已有 merge commit（`428b92b`）证明可合。
- 缺点：核心镜像与插件代码混在一个分支，同步冲突面大；"插件仓库"名不副实。

### 方案 B：上游镜像分支 + 插件主分支（推荐）
```text
origin (自有)
├── upstream-mirror      ← 只跟随 upstream/main，几乎不改（受保护文件原样）
└── main (插件主分支)     ← 从 mirror 定期合并，承载 TelaDock/plugins/docs/Skill
upstream (panxxpan，只读)
        │ fetch
        ▼
   upstream-mirror ──merge──▶ main ──bundle──▶ Agent Skill zip
```
- 关键：**同步发生在 mirror 分支，插件开发发生在 main 分支**，两条线解耦。
- 受保护文件只在 mirror 分支保持官方原样；main 分支若要改，必须走重签流程并在 CI 拦截。
- 优点：同步冲突面最小；插件版本可独立打 tag；权限模型清晰（谁能碰 mirror、谁只能碰 plugins）。
- 缺点：需要一次性迁移和建立合并规范。

### 方案 C：双仓库（镜像仓 + 插件仓）
- 镜像仓只跟上游；插件仓独立，`git submodule` 或构建时拉取镜像作为运行时底座。
- 优点：物理隔离最彻底，插件仓可完全公开、镜像仓可私有。
- 缺点：跨仓版本对齐复杂；本地开发需要额外的 assemble 步骤；对单人/小团队偏重。
- 适用：将来插件要作为独立产品分发、且希望与特定 Tela 版本解耦时再迁。

**建议**：现在走 B；预留升级到 C 的路径（插件层本就是独立目录，搬迁成本低）。

---

## 3. 同步边界（哪些跟、哪些不跟）

按实测文件域划三条线，与 `.gitignore` 现状对齐：

| 域 | 路径 | 是否跟随 upstream | 说明 |
|---|---|---|---|
| **核心镜像区** | `run_tela.py`、`启动Tela创作中台.bat`、`studio/`（除定制部分）、`tools/`（官方部分）、`README*`、`LICENSE` | **跟随**，用现有 `git-safe` 三方合并，保留本地定制 | 9 个受保护文件在此；改动即触发重签 |
| **插件开发区** | `TelaDock/`、`plugins/`、`tools/launcher/`、`TelaDock/docs/T*`、`docs/二次开发*`、`docs/外部接入*`、`docs/漫剧*` | **不跟**，本仓专有 | 上游没有这些路径，永不产生冲突，可任意改 |
| **私有域** | `.keys/`、`studio_config*.json`、`studio_prompts.json`、`outputs/`、`models/` | **禁止入库** | 已被 `.gitignore` 覆盖；自签密钥、API Key、产物绝不外泄 |

同步方向严格单向：`upstream → mirror → main`。**禁止反向自动推送**到 upstream；回流只走手工 PR。

关于"仓库重命名"：`git remote` 的 URL/仓库名改动只影响 fetch/push 地址，不影响上述任何边界——因此它属于第 2 节的治理动作，应在确定采用 B 方案后再执行，避免先改名后发现目录/分支要动又改一次。

---

## 4. 冲突处理

沿用已在 `studio/updater.py` 验证过的 git-safe 机制，不要重复造轮子：

1. **三方合并**：`_three_way_merge_text`（`git merge-file`）处理文本；CRLF/LF 差异用 `_to_lf`/`_match_eol` 归一化（已解决过 `core.autocrlf=true` 导致的假冲突）。
2. **JSON 按 key 合并**：`_three_way_merge_json` 用于 locale 字典等（`integrity_manifest.json` 等配置）。
3. **冲突保留策略**：冲突时**保留本地文件**，把上游版本另存为 `_upstream` 副本供人工审阅，绝不静默覆盖本地定制。
4. **受保护文件special case**：合并后若 `git diff` 命中 9 个受保护文件，自动触发 `_resign_integrity_manifest_if_needed` 重签；CI 中校验"改了受保护文件但 manifest 未更新"即失败。
5. **新增文件同名冲突**：插件区若与上游新增路径撞名，判定为边界错误，人工处理，不做自动合并。
6. **版本对齐**：mirror 分支打 `upstream-vX.Y.Z` 标签记录同步点；main 分支打 `plugin-vA.B.C` 标签记录插件版本；`bundle.json` 锁定二者兼容矩阵。

---

## 5. 权限风险评估

- **完整性风险（高）**：自签私钥 `.keys/studio_integrity_private.json` 已在 `.gitignore`，但本地仓库曾携带它；一旦误提交，任何人都可伪造"官方"清单。建议：密钥移出工作区到用户目录，仓库只留公钥模数。
- **远程校验风险（中）**：自签版本在 `force_remote=true` 下被判非官方，这是**设计内限制**，不是 bug。若对外分发需明确告知，不可宣称"官方正版"。
- **许可合规风险（中）**：若插件仓公开，须保留 LICENSE、署名、免费声明；`TelaDock/docs/二次开发声明与合规清单.md` 已列义务，发布流程中应作为勾选门槛。
- **供应链风险（中）**：插件/Skill 会被 Agent 自动安装执行，需签名校验 + 来源标注；否则恶意插件可借 Tela 通道执行任意代码。
- **同步权限风险（低）**：`upstream` 只读；`origin` 写权限仅限自己人；分支保护应禁止直接 push 到 mirror。

---

## 6. 聚焦场景：插件 + Agent Skill 结合

### 6.1 应支持的能力（能力清单）
1. **发现**：Agent 装 Skill 后能找到本机/云端 Dock（端口发现、sockets.json、Locator）。
2. **握手**：attach 协商插头（native/mcp/legacy）与算力档位。
3. **能力查询**：列出可用 profile、tier、egress、完整性状态。
4. **下单**：生图 / 视频（7 子模式）/ 换人 / 超分 / 连拍分镜，幂等提交。
5. **监控与取件**：SSE 事件、状态机、产物 asset 引用（Range 续传）。
6. **安全**：取消、超时、错误码→动作；完整性失败即停。
7. **管理（可选）**：插件启停、版本切换、日志——仅本地管理面暴露。

### 6.2 集成点
- **仓库侧**：`TelaDock/plugins/*`（服务端能力）、`TelaDock/dock/*`（宿主/代理/注入）、`TelaDock/docs/T*`（协议契约）、Skill 内核（`scripts/tela.py`、`references/`、`WORKFLOW.md`）。
- **Tela 侧**：只经 `TUP-1`（`/.well-known/engine-socket`、`/socket/v1/attach`、三插头）与 `TEP-1`（`/engine/v1/*`）——目前仅文档，需补插件实现；在此之前降级走 `legacy.v053`（`/__dock/api/*` + `/api/*` 代理）。
- **Agent 侧**：薄壳（WorkBuddy/Claude `SKILL.md`、Cursor `.mdc`、Codex `AGENTS.md`、通用提示词）。

### 6.3 数据流
```text
upstream/main ──fetch──▶ mirror ──merge──▶ main(plugins)
                                            │ bundle.json 锁版本
                                            ▼
                                     Skill zip / bundle
                                            │ 安装
                                            ▼
Agent ──Skill 脚本──▶ Dock ──TEP/TUP/legacy──▶ Tela 引擎
                                            │ 产物
                                            ▼
                              asset:// 引用 ──▶ Agent / 外部漫剧线
```
要点：仓库只承担"生产与分发 Skill/插件"，**运行时数据流不经过仓库**；仓库改名对运行时零影响。

### 6.4 需要确认的约束（待核实，非假设）
- TEP-1/TUP-1 端点当前未实现：native 插头今天不可用，Skill 必须实现降级到 legacy。
- 本机完整性校验用自签公钥；对外分发的信任模型需单独设计。
- `tests/i18n.test.cjs` 仍有 9 条过时断言（前端模块化所致），与本次改造无关但会干扰 CI 绿灯。
- `.keys/` 私钥是否曾进入 git 历史需审计（`git log --all -- .keys/`）。

---

## 7. 待决问题（需你拍板）

| # | 问题 | 我的建议默认值 |
|---|---|---|
| Q1 | 采用仓库关系 A / B / C？ | **B**（镜像分支 + 插件主分支），预留 C 升级路径 |
| Q2 | 是否真的要"重命名仓库"，还是仅改分支定位与 README？ | 仅改定位与分支；仓库 URL 保持不变，避免 fork 关系和 clone 地址失效 |
| Q3 | 受保护文件在 plugin 主分支是否允许改动？ | **默认禁止**，CI 拦截；确需改则走重签 + 记录 |
| Q4 | 自签密钥是否移出工作区？ | **移出**到用户目录，仓库只留公钥模数 |
| Q5 | 插件仓/ Skill 是否公开分发？ | 先私有；公开前完成许可合规与签名体系 |
| Q6 | 是否立即实现 TEP/TUP 插件以启用 native 插头？ | 先让 Skill 跑 legacy，native 作为第二阶段 |
| Q7 | 同步策略：手动里程碑 vs 每次 upstream release 自动？ | 手动跟踪 release tag，合并前进回归测试 |
| Q8 | 是否清理过时测试与 CI 红灯？ | 与本次改造并行处理，避免掩盖真实失败 |

---

## 8. 下一步（待 Q1–Q8 确认后执行）
1. 按 Q1/Q2 建立分支结构与 remote 规范（不改动 upstream）。
2. 编写同步 SOP 与 CI 校验（受保护文件 diff、重签、密钥审计）。
3. 产出 Skill 内核 + 一份薄壳（TSK-1 的 S1），先在 legacy 插头跑通。
4. 补 TEP/TUP 插件，切 native 插头，做多 Agent 验收。
