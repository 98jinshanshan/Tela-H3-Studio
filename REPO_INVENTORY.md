# REPO_INVENTORY — 仓库 / 路径 / 文档 全量盘点

- **盘点时间**：2026-12-18 18:11–18:20（Asia/Shanghai）
- **盘点方式**：只读命令。`pwd`、`ls -la /workspace`、`find -name .git`、`git remote -v`、`git branch -vv`、`git log -1`、`git status --short`、`git rev-parse --abbrev-ref HEAD`、`gh repo view --json`、`git ls-remote --heads`、`git ls-files`、`git ls-tree`、`git grep`
- **口径**：仓库名与 URL **全部取自 `git remote -v` / `gh repo view` 实测**，未凭记忆填写；remote 内嵌的访问 token 一律脱敏为 `***`；**沙箱磁盘副本**与**已推送分支**分两节写，不混排。
- **本文件不移动、不删除、不提交任何东西。**

---

## 0. 一句话结论

文档没有丢，是被切成了两处：**5 份现行流程文档在 `manju-recut` 的 `specs/manju-recut-ui/`**，而 **9 份文档（总纲 1 份 + 过程文档 8 份：输入映射、保留项裁定 v1/v2、待钉死解决方案、人闸结论、CF 裁定单、待钉死重理、S3-①）只存在于 `Tela-H3-Studio` 的 `feature/manju-recut-console` 分支根目录**；同一份总纲在两仓库各有一份（sha1 相同）。所以「在 `manju-recut` 里找全套 S1/S2/S3 文档」必然缺这 9 份。

---

## 1. 工作区实测（第 1 步）

```
$ pwd
/workspace
$ ls -la /workspace
drwxr-xr-x  .screenshots/
drwxr-xr-x  Tela-H3-Studio-uwrrmit9/
drwxr-xr-x  .uploads/            （空）
$ find /workspace -maxdepth 4 -name .git -type d
/workspace/Tela-H3-Studio-uwrrmit9/.git
$ find /tmp -maxdepth 5 -name .git -type d
/tmp/rt3/.git
/tmp/rt4/.git
/tmp/toolhost-snapshots/6b1f93240d9d38c6ab5c6613/v2/.git
```

全机只有 **4 个工作副本**：1 个在 `/workspace`，3 个在 `/tmp`。除这 4 个外没有其它克隆/副本。

---

## 2. 已推送分支（远端事实）

### 2.1 两个仓库的身份（`gh repo view` 实测）

| 仓库 | 可见性 | 默认分支 |
|---|---|---|
| `98jinshanshan/manju-recut` | **PRIVATE** | `main` |
| `98jinshanshan/Tela-H3-Studio` | **PUBLIC** | `main` |

> 注意：本次重构文档里含总纲、需求、裁定内容，被提交进的是 **PUBLIC** 的 `Tela-H3-Studio`。

### 2.2 `98jinshanshan/manju-recut`（本次重构仓库，PRIVATE）

remote（脱敏）：`https://github.com/98jinshanshan/manju-recut.git`

| 分支 | tip | 日期 | 角色 |
|---|---|---|---|
| `restore/real-baseline` | `50e6156` | 2026-12-18 | **本次重构主线**（S1 v3.2 + S2 v3 全套已入库） |
| `main` | `239bc6d` | 2026-12-17 | 默认分支，`restore/real-baseline` 的祖先；**未动** |
| `feat/s3-intent-status` | `32d48bf` | 2026-12-18 | 冻结分支，不合并不续写 |
| `docs/desktop-product-form` | `bc44330` | 2026-12-17 | 旧文档分支 |
| `audit/original-project-gaps` | `29872fa` | 2026-12-17 | 旧审计分支 |

`restore/real-baseline` 完整提交链（本地已 unshallow 后实测）：

```
50e6156  docs(s2): S2-②/③ CONVERGED，修复 10 项并闭合 S2（仅内测）
3f3c9a5  docs(s2): 新增 S2 设计 v3（6 模块/26 契约/8 实体/6 屏）
a464a54  docs(s1): 新增 S1 意图与需求 v3.2（42 条）并冻结 v1.5
871d4e6  docs(s2): 新增 S2 设计 v2（…）结论允许进入 S3
7ae77db  docs(s1): S1 v2 补完（…）并给 S1-① 允许开工结论
0f12324  docs(s1): 新增 S1 意图与需求 v2.0-draft 第一章（…）
9c1d583  docs(s1): 校正账本中 §10 追加行行号引用
81e6b6f  docs(s1): 修复 S1 六项缺陷并重启 S1-① 复核
f8f6e34  chore: 搬迁真实 manju-recut 工程与八屏 UI 基线
239bc6d  docs: 总纲口径统一为 v7.0 并显式文件名映射
6e1d147  docs: README 补治理文档阅读顺序
e1f38c5  manju-recut 漫剧二创管线初始快照
```

### 2.3 `98jinshanshan/Tela-H3-Studio`（团队仓库，PUBLIC）

remote（脱敏）：`https://github.com/98jinshanshan/Tela-H3-Studio.git`

| 分支 | tip | 含本次重构文档数 | 说明 |
|---|---|---|---|
| `feature/manju-recut-console` | `376c03b` | **13** | **污染点**：本次重构文档 + 旧 demo 全在这条分支 |
| `main` | `f534957` | 0 | 未动 |
| `codex/local-custom-v0.4.13` / `codex/model-manager-actions` / `codex/model-readiness` | — | 0 | Tela 自身功能分支 |
| `design/v3-architecture-ui` / `docs/v4-desktop-alignment` / `feat/contract-adapter` / `feat/desktop-shell` | — | 0 | Tela 自身功能分支 |
| `trae/agent-*` ×6 | — | 0 | 工具宿主自动分支 |

> 实测：除 `feature/manju-recut-console` 外，其余 14 条远端分支**均不含**本次重构文档（`git ls-tree -r | grep -c` 全为 0）。污染范围可控。

---

## 3. 沙箱磁盘副本（本地工作副本）

| 类别 | 路径 | remote | 分支 / tip | 干净/有未提交 | 角色 |
|---|---|---|---|---|---|
| 团队仓库克隆（主工作区） | `/workspace/Tela-H3-Studio-uwrrmit9` | `https://github.com/98jinshanshan/Tela-H3-Studio.git` | `feature/manju-recut-console` @ `376c03b`；本地 `main` @ `f534957` 跟踪 `origin/main` | **干净**（`git status` 空） | 唯一可预览工作区；13 份重构草稿已在此分支提交 |
| 临时沙箱副本（旧） | `/tmp/rt3` | `https://***@github.com/98jinshanshan/manju-recut.git`（URL 内嵌 token） | `restore/real-baseline` @ `3f3c9a5`，**浅克隆**，落后主线 1 个提交 | 干净 | 旧工作副本，S2-②/③ 之前的状态，可弃 |
| 临时沙箱副本（新） | `/tmp/rt4` | 同上（URL 内嵌 token） | `restore/real-baseline` @ `50e6156`；已 `git fetch --unshallow` 补全历史，另拉 `main`/`feat/s3-intent-status`/`docs/*`/`audit/*` | 干净 | **最新、可信的核对副本**（本盘点第 3 步数据取自此处） |
| 工具宿主快照 | `/tmp/toolhost-snapshots/6b1f93240d9d38c6ab5c6613/v2` | **无 remote** | `main` @ `a090a0c`（`init empty branch`）；另有分支 `6b1f93240d9d38c6ab5c6613` @ `ea4ca19`、`empty` @ `a090a0c` | **有未提交**：`D  base/version_file_first_graph.json`（已暂存删除） | 工具宿主 VCS 快照，**不是项目副本**，目录内只有 `.git` |

> **安全项**：`/tmp/rt3`、`/tmp/rt4` 的 remote URL 内嵌 `x-access-token`（形如 `ghu_kJ…`）。本报告已脱敏，未写入任何文件；建议后续清理这两个临时副本。

---

## 4. 文档清单：`specs/manju-recut-ui/`（第 3 步）

`specs/` 共 43 个文件：40 个在 `manju-recut-ui/` 下，另 3 个在 `specs/` 根（UDSP 规则源）。

### 4.1 现行文档（本次重构，必须保留）

| 文件 | 阶段 | 已提交 | 最新 commit | 状态 |
|---|---|---|---|---|
| `S1_意图与需求_v3.md` | S1（v3.2-draft，42 条需求 / 32 槽位） | 是 | `a464a54` | **现行真源**（文件头仍写“草稿·未提交 git”，与实际不符） |
| `S1_需求.md` | S1（v1.5） | 是 | `a464a54` | 冻结留档（顶部已加“已被 v3.2 取代”） |
| `S1_节点裁决.md` | 台账/裁定（跨 S1–S7 裁决 + S2 四项签认） | 是 | `50e6156` | **台账，现行** |
| `S2-①_开干前讨论.md` | S2-① | 是 | `3f3c9a5` | 现行 |
| `S2_设计_v3.md` | S2（6 模块/26 契约/8 实体/6 屏） | 是 | `50e6156` | **现行真源**（文件头同样写“草稿·未提交 git”，与实际不符） |
| `S2-②_纠偏.md` | S2-② | 是 | `50e6156` | 现行（CONVERGED） |
| `S2-③_整体研判.md` | S2-③ | 是 | `50e6156` | 现行（CONVERGED，仅内测） |

### 4.2 旧版 / 历史（本次重构之外，建议归档）

| 文件 | 阶段 | 已提交 | 最新 commit | 判定 |
|---|---|---|---|---|
| `S1_二次原创拆解与ID汇编.md` | S1 旧拆解稿（2026-12-12） | 是 | `e1f38c5` | 旧版 |
| `S1_意图与需求_v2.md` | S1 v2.0（32 条 / 27 槽） | 是 | `7ae77db` | 旧版 |
| `S1_自查记录.md` | S1-② 主观词自查 | 是 | `81e6b6f` | 旧版证据 |
| `S2_设计.md` | S2 v1.1（19 条需求 / 17 槽） | 是 | `e1f38c5` | 旧版 |
| `S2_设计_v2.md` | S2 v2.0-draft（32 条 / 七模块） | 是 | `871d4e6` | 旧版 |
| `S2_自查记录.md` | S2-② 自查 | 是 | `e1f38c5` | 旧版证据 |
| `S3_嵌合与云端部署研究.md` | S3 研究稿（待裁） | 是 | `e1f38c5` | 旧版研究稿 |
| `S3_方案与配置.md` | S3 v1.0 | 是 | `e1f38c5` | 旧版（被 v3 口径取代） |
| `S3_自查记录.md` | S3-② 自查 | 是 | `e1f38c5` | 旧版证据 |
| `S4_素材接收记录.md` | S4 v1.3 | 是 | `e1f38c5` | 旧版 |
| `S4_自查记录.md` | S4-② 自查 | 是 | `e1f38c5` | 旧版证据 |
| `S5_自查记录.md` | S5 编码本体自查 | 是 | `e1f38c5` | 旧版证据 |
| `S6_自查记录.md` | S6 端到端自查 | 是 | `e1f38c5` | 旧版证据 |
| `S7_OTIO对表与画风锁.md` | S7 交付规格 | 是 | `e1f38c5` | 旧版 |
| `S7_锚点供给方案.md` | S7 方案 | 是 | `e1f38c5` | 旧版 |
| `S7_自查记录.md` | S7 自查 | 是 | `e1f38c5` | 旧版证据 |
| `UI_评审_问题清单与整改方案.md` | UI 一轮评审 | 是 | `e1f38c5` | 旧版 |
| `UI_二轮评审_整改复核.md` | UI 二轮评审 | 是 | `e1f38c5` | 旧版 |
| `UI_三轮评审_八屏复核.md` | UI 三轮评审 | 是 | `e1f38c5` | 旧版 |
| `config_draft/console_config.json` 等 6 件 | 旧 S3 配置草稿 | 是 | `console_config.json`=`f8f6e34`，其余 `e1f38c5` | 旧版配置 |
| `ui_mock_屏0_总览.html` … `屏7_治理台.html`（8 件） | 旧 UI 高保真 demo | 是 | `e1f38c5` | 旧版 demo（用户已判“旧 demo 不可用”） |

### 4.3 **不在** `manju-recut` 里的本次重构文档（找不到文档的根因）

下表 9 个文件在 `manju-recut` 全分支均**不存在**（`git cat-file -e HEAD:<path>` 与 `git ls-files` 双查），只存在于 `Tela-H3-Studio` 的 `feature/manju-recut-console` 分支根目录：

| 文件 | 字节 | 所在处 commit | 阶段 |
|---|---|---|---|
| `总纲v7.0.md` | 48,670 | `8b053aa` | 意图源（与 `manju-recut` 的 `.trae/skills/manju-recut/references/v6.0_full.md` **sha1 完全一致** `d1b16fe2…`） |
| `S1_INPUT_MAP.md` | 21,285 | `8b053aa` | S1 输入映射（已审通过） |
| `S1_保留项裁定_v1.md` | 10,280 | `8b053aa` | 裁定（Q1/Q2/Q8 初版） |
| `S1_保留项裁定_v2.md` | 16,531 | `8b053aa` | 裁定（三条新口径） |
| `S1_待钉死问题_解决方案.md` | 6,905 | `8b053aa` | S1 待钉死方案（已签） |
| `S1_人闸结论.md` | 5,859 | `8b053aa` | S1-① 人闸结论 |
| `S1_CF5_CF6_裁定单.md` | 5,119 | `8b053aa` | 裁定（CF-5=C、CF-6=A） |
| `S2_待钉死问题_重理.md` | 21,678 | `33afdaf` | S2 待钉死重理（16 条） |
| `S3-①_开干前讨论.md` | 9,136 | `376c03b` | **S3-① 最新草稿（结论：拒绝开工）** |

> 另有 5 份文件**两仓库都有**（内容 sha1 实测一致）：`S1_意图与需求_v3.md`、`S2_设计_v3.md`、`S2-①_开干前讨论.md`、`S2-②_纠偏.md`、`S2-③_整体研判.md`。即同一内容存在两份，一处是 `manju-recut@50e6156`，一处是 `Tela-H3-Studio@376c03b`。

---

## 5. 工作区根目录全清单（`/workspace/Tela-H3-Studio-uwrrmit9`）

| 条目 | 类型 | 已提交 | 最新 commit | 说明 |
|---|---|---|---|---|
| 上表 9 份文档 | 文档 | 是 | `8b053aa`/`33afdaf`/`376c03b` | 见 §4.3 |
| 上表 5 份文档 | 文档 | 是 | `8b053aa`/`0686823`/`9bc10bd` | 与 manju-recut 重复 |
| `manju-recut-console/` | 代码（139 文件 / 3.5 MB） | 是 | `376c03b` | 早期 demo 控制台：`console_server.py`、`recut/`、`web/`、`tools/`、`tests/`、`docs/`、`desktop/`、`third_party/tela_studio`、`launcher.py`、`config.json`（无密钥，仅 host/port/tela 参数） |
| `manju-recut-console/docs/architecture.html` | 交付物 | 是 | `376c03b` | Archify 生成的架构图 |
| `README.md` / `README.zh-CN.md` / `CHANGELOG*.md` / `LICENSE` / `run_tela.py` / `studio/` / `tests/` / `tools/` / `requirements.txt` / `启动Tela创作中台.bat` | Tela 原仓代码 | 是 | 未改动 | 本次重构**未触碰** |
| `.cache/udsp.md` | 缓存 | 否（被 `.gitignore` 的 `.cache/` 忽略） | — | UDSP v1.5 全文缓存 |
| `.archify/`、`.attachments/` | 工具目录 | 否 | — | 图与附件中间产物 |
| `REPO_INVENTORY.md` / `CLEANUP_PLAN.md` | 本报告 | 否 | — | 本次新写 |

> 说明：先前“根目录草稿不在 `git status` 里”的现象已查明——它们**确实已被提交**（`git ls-files` 可见，均为 `feature/manju-recut-console` 分支上的提交）；早先 `grep` 漏检是因为 `git ls-files` 默认把中文路径转义加引号（`core.quotepath=true`），不是被忽略。

---

## 6. 外部参考（只列引用，不访问、不克隆）

| 参考 | 仓库内证据（文件:行） | 许可/版本 | 性质 |
|---|---|---|---|
| **OpenMontage** | `二创模板库/00_总览.md:3`「来源：OpenMontage（AGPL，仅作结构参考，不随模板库分发）」；`二创模板库/02_工位2_逆向拆解.md:11`「OpenMontage 5 层结构」；`二创模板库/04_工位4_自动粗剪.md:5` | AGPL | 仅结构参考；**仓库内无 URL、无 vendored 代码** |
| **Editroom** | `manju-recut-console/docs/BORROWED.md:43-49`（写明来源 `https://github.com/robbietilton/Editroom`，`main` @ `bc3d5ae`，v1.3.7，MIT）；`manju-recut-console/recut/edit.py:4-6`；`web/js/edit/controller.js:3`、`history.js:1`、`snap.js:1-3`；`二创模板库/04:5` | MIT v1.3.7 | 只借算法与交互契约，声明“无代码复制” |
| **MoneyPrinterTurbo** | 两仓库 `git grep -ril` 均 **0 命中** | — | 本仓库无引用（可能在对话里提过但未落盘） |
| **Voicebox** | 同上 **0 命中** | — | 本仓库无引用 |
| **VideoAgent** | 同上 **0 命中** | — | 本仓库无引用 |
| `二创模板库/`（13 文件） | `manju-recut@50e6156`：`00_总览.md`、`02_工位2_逆向拆解.md`、`04_工位4_自动粗剪.md` 等 | 自有 | OpenMontage 五层结构 + 本机工具落地 |
| `vendor/crawl4ai` | `manju-recut@e1f38c5` 初始快照，932 文件 | Apache-2.0 | 第三方 vendored 代码，见 `THIRD_PARTY.md` |

---

## 7. 用户本地路径引用（只列引用，未访问）

| 本地路径 | 引用位置 |
|---|---|
| `G:\二创视频\…` | `README_REAL_BASELINE.md`；`.trae/skills/manju-recut/SKILL.md`；`references/v5.2_full.md`、`v6.0_full.md`；`scripts/bgm_features.py`、`sfx_bank.py`、`sfx_match.py`；`assets/目录骨架.txt`；`samples/real_EP01/_logs/runner_receipts.json`（多条命令回执） |
| `G:\WEB CRAWLER\…` | `references/v5.2_full.md`、`v6.0_full.md`；`scripts/bgm_library.py`；`scripts/_contract_samples/_events_audio.json`、`pipeline_state.json`；`GEQUBAO_TEST_REPORT.md`；`INSTALL_NOTES.md`；`README_REAL_BASELINE.md`；`gequbao_skill_test.py:4-5` |
| `G:\Tela-H3-Studio\Tela-H3-Studio-v0.4.9\…` | `samples/real_EP01/_ids/ledger.json`（3 处） |
| `G:\二创视频`（工作区侧） | `manju-recut-console/README.md:46,56`；`docs/API_CONTRACT.md:30`；`tests/test_desktop_shell.py:422`；`tests/web/projects.test.mjs:11,55`；`web/index.html:29`（占位符） |

> `R-FS-01` 需求里“`write` 工具只能写 `G:\WEB CRAWLER`，写 `G:\二创视频` 必须走 shell”这条约束，在仓库内只出现在需求文档，没有对应实现代码。

---

## 8. 污染判定（只陈述事实，不推断原因）

1. **双份**：5 份现行文档在 `manju-recut@50e6156` 与 `Tela-H3-Studio@376c03b` 各一份，sha1 相同。
2. **错位单向**：9 份文档（总纲 + 8 份过程文档，含 `S3-①`、全部裁定单、人闸结论、输入映射、待钉死重理）只在 PUBLIC 的 `Tela-H3-Studio`，`manju-recut` 里没有。
3. **旧物混放**：`manju-recut/specs/manju-recut-ui/` 里 19 份旧版文档 + 6 件旧配置 + 8 个旧 UI mock，与 7 份现行文档平铺同层，无任何目录/命名区分。
4. **旧 demo 混放**：`Tela-H3-Studio/feature/manju-recut-console` 同时承载 139 文件旧 demo 与 9 份现行文档。
5. **声明失真**：`S1_意图与需求_v3.md`、`S2_设计_v3.md` 文件头写“草稿·未提交 git”，实际已入库（`a464a54` / `50e6156`）。
6. **临时副本残留**：`/tmp/rt3`（旧 tip `3f3c9a5`，浅克隆）、`/tmp/rt4`（最新）、`/tmp/toolhost-snapshots/…/v2`（无 remote，含暂存删除）。
7. **凭证风险**：`/tmp/rt3`、`/tmp/rt4` 的 remote URL 内嵌 `x-access-token`；仓库内**未见**真实 API Key（命中项仅为 `tests/` 里的假值，如 `sk-test-mock-key`）。
8. **未发现**：`/workspace` 下除上述 4 个 `.git` 之外的克隆；`Tela-H3-Studio` 其余 14 条分支均不含重构文档。

---

## 9. 数据来源对照

| 结论 | 命令 |
|---|---|
| 仓库可见性/默认分支 | `gh repo view 98jinshanshan/{Tela-H3-Studio,manju-recut} --json nameWithOwner,visibility,defaultBranchRef` |
| remote 名与 URL | `git remote -v`（4 个副本各跑一次） |
| 分支与 tip | `git branch -vv`、`git log -1 --format='%H %d %s'`、`git ls-remote --heads origin` |
| 文档是否已提交 | `git ls-files`、`git cat-file -e HEAD:<path>`、`git log -1 --format='%h' -- <path>` |
| 两处副本是否同内容 | `sha1sum` 对比工作区文件与 `git show HEAD:<path>` |
| 分支是否含文档 | `git ls-tree -r --name-only <branch> \| grep -c` |
| 外部参考引用 | `git grep -n -E 'OpenMontage\|Editroom\|…' HEAD` |
