# CLEANUP_PLAN — 文档归位与仓库去污方案（**只出方案，不动手**）

- **依据**：`REPO_INVENTORY.md`（同目录，2026-12-18 实测）
- **本文件不执行任何操作**：不移动、不删除、不提交、不 push。所有命令只作为待批准的步骤草案。
- **硬约束**（沿用已定口径）：
  1. 唯一真源仓库 = `98jinshanshan/manju-recut`（PRIVATE），主线分支 `restore/real-baseline`（当前 tip `50e6156`）。
  2. `main`（`239bc6d`）不动；`feat/s3-intent-status`（`32d48bf`）冻结不碰；**不 force-push、不重写历史**。
  3. 不提交任何含 API Key / 本地配置的文件。
  4. 文档迁移只动 `specs/` 与新增索引，**不动 `tests/`、`.trae/skills/`、`二创模板库/`、`vendor/`、`samples/`**。

---

## 0. 问题定义

用户“找不到文档”不是文件丢了，是**存放点分散且无索引**：

| 症状 | 实测事实 |
|---|---|
| 在 `manju-recut` 找 S3-① | 不存在（它在 `Tela-H3-Studio@376c03b` 根目录） |
| 在 `manju-recut` 找 8 份过程文档 | 全部不存在（裁定单 / 人闸结论 / 输入映射 / 待钉死重理） |
| 在 `Tela-H3-Studio` 找 S1 需求 | 在，但和 139 文件旧 demo 混在同一分支 |
| 同一份 S2 设计 | 两仓库各一份，sha1 相同，改一处另一处就旧 |
| 现行 7 份 vs 旧版 19 份 | 同目录平铺，无区分 |

**目标终态**：`manju-recut/specs/manju-recut-ui/` 是全套 UDSP 文档的唯一落点，且**一个索引文件能查到每份文档的阶段、状态、commit**；`Tela-H3-Studio` 只留 Tela 自身代码。

---

## 1. 分类处置表

### 1.1 确定属于本次重构 → 迁入 `manju-recut`（唯一真源）

| 文件（当前在 `Tela-H3-Studio@376c03b` 根目录） | 建议目标路径 | 理由 |
|---|---|---|
| `S1_INPUT_MAP.md` | `specs/manju-recut-ui/S1_INPUT_MAP.md` | S1 需求的上游溯源，S1-① 判据要查 |
| `S1_保留项裁定_v1.md` | `specs/manju-recut-ui/裁定/S1_保留项裁定_v1.md` | 已被 v2 取代，但需留痕（Q1/Q2/Q8 裁定过程） |
| `S1_保留项裁定_v2.md` | `specs/manju-recut-ui/裁定/S1_保留项裁定_v2.md` | v3 里 R-SPLIT-06/R-ADAPT-08/R-ASM-07 的出处 |
| `S1_待钉死问题_解决方案.md` | `specs/manju-recut-ui/裁定/S1_待钉死问题_解决方案.md` | 用户已签的四条方案，v3 入库依据 |
| `S1_人闸结论.md` | `specs/manju-recut-ui/裁定/S1_人闸结论.md` | S1-① 人闸放行的唯一书面记录 |
| `S1_CF5_CF6_裁定单.md` | `specs/manju-recut-ui/裁定/S1_CF5_CF6_裁定单.md` | CF-5=C / CF-6=A 的原始裁定 |
| `S2_待钉死问题_重理.md` | `specs/manju-recut-ui/裁定/S2_待钉死问题_重理.md` | S2 设计 v3 的范围依据（16 条） |
| `S3-①_开干前讨论.md` | `specs/manju-recut-ui/S3-①_开干前讨论.md` | **当前最新工作产物**，结论“拒绝开工”，等 4 项签认 |
| `总纲v7.0.md` | **不迁** | `manju-recut` 已有同名同内容文件：`.trae/skills/manju-recut/references/v6.0_full.md`（sha1 `d1b16fe2…` 完全一致）。再放一份就是新的双份 |

> 5 份已双份存在的文档（`S1_意图与需求_v3`、`S2_设计_v3`、`S2-①`、`S2-②`、`S2-③`）：**以 `manju-recut@50e6156` 版本为准**，`Tela-H3-Studio` 侧删除，不做反向覆盖。

### 1.2 归档（保留，但从主目录撤出）

| 文件 | 建议位置 | 说明 |
|---|---|---|
| `S1_二次原创拆解与ID汇编.md`、`S1_意图与需求_v2.md`、`S2_设计.md`、`S2_设计_v2.md` | `specs/archive/legacy-2026-12-12/` | 旧版正文 |
| `S1_需求.md`（v1.5 冻结） | `specs/archive/legacy-2026-12-12/` | 已标“被 v3.2 取代”，留档即可 |
| `S1_自查记录.md`、`S2_自查记录.md`、`S3_自查记录.md`、`S4_自查记录.md`、`S5_自查记录.md`、`S6_自查记录.md`、`S7_自查记录.md` | `specs/archive/legacy-2026-12-12/selfcheck/` | 旧自查证据 |
| `S3_方案与配置.md`、`S3_嵌合与云端部署研究.md`、`S4_素材接收记录.md`、`S7_OTIO对表与画风锁.md`、`S7_锚点供给方案.md` | `specs/archive/legacy-2026-12-12/` | 旧 S3–S7 正文 |
| `UI_评审_问题清单与整改方案.md`、`UI_二轮评审_整改复核.md`、`UI_三轮评审_八屏复核.md` | `specs/archive/legacy-2026-12-12/ui-review/` | 旧 UI 评审 |
| `ui_mock_屏0…屏7.html`（8 件） | `specs/archive/legacy-2026-12-12/ui_mock/` | 旧高保真 demo，用户已判不可用 |
| `config_draft/`（6 件） | `specs/archive/legacy-2026-12-12/config_draft/` | 旧 S3 配置草稿。**注意**：`.trae/skills/manju-recut/scripts/app_config.py:8` 注释里按此路径指向配置真源，归档后该注释需同步改（仅注释，不改逻辑） |
| `S1_节点裁决.md` | **留在主目录** | 它是跨阶段台账（含 S2 四项签认），且在持续追加 |

### 1.3 排除（不放 `manju-recut`，也不要留在 `Tela-H3-Studio` 主分支）

| 对象 | 当前处 | 建议 |
|---|---|---|
| 9 份过程文档 + 5 份重复文档 | `Tela-H3-Studio/feature/manju-recut-console` 根目录 | 迁入 `manju-recut` 后，在 `Tela-H3-Studio` 用**新提交**删除（不 force-push、不改写历史） |
| `manju-recut-console/`（139 文件旧 demo） | 同上 | 用户已判“旧 demo 不可用”。建议：`Tela-H3-Studio` 侧删除目录；若要留证，只把 `docs/architecture.html` 与 `docs/BORROWED.md`（Editroom/OpenMontage 引用证据）迁到 `manju-recut/specs/archive/legacy-demo/` |
| `/tmp/rt3` | 沙箱 | 旧副本（tip `3f3c9a5`），迁完后可直接弃用 |
| `/tmp/toolhost-snapshots/6b1f93240d9d38c6ab5c6613/v2` | 沙箱 | 工具宿主快照，非项目副本；含暂存删除 `base/version_file_first_graph.json`，不参与迁移 |
| `/tmp/rt4` 的 remote token | 沙箱 | 迁移后重建克隆时改用干净 URL（`https://github.com/98jinshanshan/manju-recut.git`），不带 `x-access-token` |

### 1.4 确定删除（清空回收站级别，需逐项确认）

| 对象 | 判定 | 前置条件 |
|---|---|---|
| `Tela-H3-Studio` 分支上的 14 份文档 | 删除（内容已进 `manju-recut`，sha1 可核） | 先完成 B1 批次并核对 sha1 |
| `Tela-H3-Studio` 分支上的 `manju-recut-console/` | 删除（旧 demo） | 用户二次确认；或改为迁 `architecture.html`+`BORROWED.md` 后再删 |
| `specs/archive/` 内旧版 | **不删** | 保留为历史证据；如需瘦身，另开议题 |

---

## 2. 干净仓库建议结构（`manju-recut`）

```
manju-recut/
├─ README.md                      # 补一节「文档在哪」：指向 specs/SPECS_INDEX.md
├─ .trae/skills/manju-recut/
│   └─ references/v6.0_full.md    # = 总纲 v7.0（唯一实体，sha1 d1b16fe2…）
├─ specs/
│   ├─ SPECS_INDEX.md             # ★新增：全部文档的 阶段|状态|commit|一句话 索引
│   ├─ UDSP-v1.5-开发八阶段节点提示词.md
│   ├─ UDSP-v1.6-rc1-…-架构增强版.md
│   └─ manju-recut-ui/
│       ├─ S1_INPUT_MAP.md
│       ├─ S1_意图与需求_v3.md
│       ├─ S1_节点裁决.md          # 台账
│       ├─ S2-①_开干前讨论.md
│       ├─ S2_设计_v3.md
│       ├─ S2-②_纠偏.md
│       ├─ S2-③_整体研判.md
│       ├─ S3-①_开干前讨论.md
│       ├─ 裁定/
│       │   ├─ S1_保留项裁定_v1.md
│       │   ├─ S1_保留项裁定_v2.md
│       │   ├─ S1_待钉死问题_解决方案.md
│       │   ├─ S1_人闸结论.md
│       │   ├─ S1_CF5_CF6_裁定单.md
│       │   └─ S2_待钉死问题_重理.md
│       └─ (后续 S3-②/③ 按同规则平铺)
└─ specs/archive/
    ├─ legacy-2026-12-12/         # 旧 S1–S7 正文 + selfcheck/ + ui-review/ + ui_mock/ + config_draft/
    └─ legacy-demo/               # 旧 demo 的 architecture.html、BORROWED.md（若决定留证）
```

**命名规则**（写进 `SPECS_INDEX.md` 抬头，避免以后再混）：
- 阶段正文 `S{n}_{阶段名}_v{m}.md`（`v3` = 现行，`v1/v2` 一律进 `archive/`）
- 三段过程 `S{n}-{①②③}_{阶段名}.md`
- 裁定/人闸/待钉死 → `裁定/` 子目录，文件名保持原名不改
- 台账 `S1_节点裁决.md` 永不归档

---

## 3. 分批步骤（每批可独立回滚）

### B0 · 准备（当前仓库，零改动）
- 动作：在 `/tmp/rt4` 建新分支 `cleanup/docs-consolidation`（从 `restore/real-baseline@50e6156` 起）。
- 验证：`git rev-parse HEAD` = `50e615600a01ae3380904bcae41636ac8989e501`。
- 回滚点：删分支即可，主线零影响。

### B1 · 迁入 9 份缺失文档（**最高优先，直接解“找不到文档”**）
- 动作：从 `/workspace/Tela-H3-Studio-uwrrmit9` 复制 9 份文件（其中 8 份进 `specs/manju-recut-ui/`、6 份进 `裁定/`），`git add` 后一次提交：
  `docs(s1,s2,s3): 归位过程文档（输入映射/裁定/人闸/待钉死/S3-①）`
- 验证：
  1. `git ls-files specs/manju-recut-ui | wc -l` 从 40 → 48（新增 8；另 1 份总纲不迁）
  2. 逐文件 `sha1sum` 与工作区副本一致（迁移是复制，不改内容）
  3. `git status` 在新分支 clean
- 回滚点：`git reset --hard 50e6156`（仅新分支；主线未动）。
- **本批不删 `Tela-H3-Studio` 任何东西**，双份短暂共存是安全态。

### B2 · 建索引 `specs/SPECS_INDEX.md`
- 动作：对 `manju-recut` 全部 `specs/**` 逐文件登记：`路径 | 阶段 | 状态（现行/冻结/旧版/台账/裁定） | 最新 commit | 一句话说明`；README 加 3 行“文档在哪”。
- 验证：索引行数 = `git ls-files specs/ | wc -l`（当前 43 + B1 新增 8 = 51）；抽查 5 条 commit 与实际 `git log -1` 一致。
- 回滚点：删除该文件 + revert 该提交。

### B3 · 归档旧版
- 动作：`git mv`（保留 history）19 份旧文档 + `config_draft/` + `ui_mock_*` 进 `specs/archive/legacy-2026-12-12/`；同步修正 `app_config.py:8` 注释路径。
- 验证：主目录只剩 §2 结构所列文件；`git log --follow specs/archive/legacy-2026-12-12/S2_设计.md` 能追到 `e1f38c5`；`grep -rn 'specs/manju-recut-ui/config_draft' --include=*.py` 结果与新路径一致。
- 回滚点：`git revert <B3 commit>`。
- **风险**：S1/S2/S3 现行文档里若有正文指向旧文件名（如“见 `S2_设计.md` v1.1”），不改内容、只在索引里标注“旧名已归档”，避免动正文引出新口径偏差。

### B4 · 清 `Tela-H3-Studio` 侧（需单独批准）
- 动作：在 `Tela-H3-Studio` 新建分支（不直接推 `feature/manju-recut-console`）：
  - 删除 14 份根目录文档；
  - 删除 `manju-recut-console/`（或先迁 `architecture.html`/`BORROWED.md` 到 `manju-recut/specs/archive/legacy-demo/` 再删）；
  - 一次提交：`chore: 移除 manju-recut 重构文档与旧 demo（已归位 manju-recut@<B1 sha>）`。
- 验证：`git ls-tree -r --name-only HEAD | grep -cE '^(S1_|S2-|S2_|S3-)'` = 0；`manju-recut` 侧对应文件 sha1 与删除前一致；Tela 的 `python -m unittest`（`tests/`）仍全绿。
- 回滚点：该提交是普通提交，`git revert` 即回到含文档状态；**不 force-push**。
- **前置**：B1、B2 完成并 push 成功。

### B5 · 收尾
- 动作：重建干净克隆（不带 token），弃用 `/tmp/rt3`；`/tmp/rt4` 仅作核对副本。
- 验证：新克隆 `git remote -v` 无 `x-access-token`；`git log -1` = 主线 tip。
- 回滚点：无（无副作用）。

---

## 4. 验证方法（每批都要跑）

| 检查项 | 命令 | 通过标准 |
|---|---|---|
| 文档是否到位 | `git -c core.quotepath=false ls-files specs/manju-recut-ui/ \| sort` | 与 `REPO_INVENTORY.md §4.1+§4.3` 清单逐行对应 |
| 内容未改 | `sha1sum <file>`（两边对比） | 迁移前后一致 |
| 历史可追 | `git log --follow -1 --format='%h %s' -- <new path>` | 追到原提交（`e1f38c5`/`3f3c9a5`/`50e6156` 等） |
| 无重复 | `git ls-files specs/ \| xargs -n1 basename \| sort \| uniq -d` | 空 |
| 代码未受影响 | `python -m unittest discover tests`（`manju-recut` 侧）；Tela 侧 `tests/` 同理 | 全绿 |
| 无密钥 | `git grep -nE 'ghu_\|ghp_\|sk-[A-Za-z0-9]{16,}' -- ':!tests/'` | 0 命中 |
| 分支卫生 | `git symbolic-ref -q HEAD` | 每条改动都在命名分支上，无 detached HEAD |

> 说明：`manju-recut` 仓库**没有** `tools/audit_i18n.py` 与 `build_release.py`（那是 `Tela-H3-Studio` 的发布门禁），文档迁移不触发三语词典与打包门禁；`manju-recut` 侧唯一被文档路径牵连的代码是 `.trae/skills/manju-recut/scripts/app_config.py:8` 的注释。

---

## 5. 不做的事（明确划线）

1. 不 force-push、不 rebase 已推送的 `restore/real-baseline`、不重写 `a464a54`/`3f3c9a5`/`50e6156` 历史。
2. 不动 `main`（`239bc6d`）、不动 `feat/s3-intent-status`（`32d48bf`）。
3. 不改 `specs/manju-recut-ui/*_v3.md` 正文内容（只允许改文件头“未提交 git”这句与实际情况不符的声明）。
4. 不把 `总纲v7.0.md` 再复制一份进 `manju-recut`（`v6.0_full.md` 已是同一实体）。
5. 不在 `Tela-H3-Studio` 的 `main` 上做任何清理。
6. 不删 `specs/archive/` 内任何旧版（归档 = 移动，不是删除）。
7. 不提交 `/tmp` 下任何副本，不携带 token。

---

## 6. 建议执行顺序与优先级

| 优先级 | 批次 | 收益 |
|---|---|---|
| **P0** | B1 + B2 | 一次性解决“找不到文档”：9 份补齐 + 一个索引页 |
| P1 | B3 | 主目录 7 份现行 vs 19 份旧版不再混排 |
| P2 | B4 | 去掉 PUBLIC 仓库上的重构文档与旧 demo |
| P3 | B5 | 清掉带 token 的临时副本 |
| 挂起 | — | `S3-①` 的 4 项签认（产出范围 / 施工对象 / 环境与责任人 / S3-01～06）与本次清理互不阻塞 |
