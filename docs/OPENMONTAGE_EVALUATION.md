# OpenMontage 评估 + 原版二创项目核对 + 综合结论

> 评估日期：2026-12-17
> 对照对象：Tela-H3-Studio `feature/manju-recut-console`（`83cf307`）下 `manju-recut-console/`
> 方法：`git clone` 逐文件读源码 + 实跑测试；本报告未改动任何代码、未合并任何分支。
> 所有结论附「仓库/文件:行号/提交」。外部仓库克隆仅作取证（`/tmp/om`、`/tmp/manju`），不进入本仓库。

---

## 0. 结论速览

| 对象 | 判定 | 一句话理由 |
|---|---|---|
| **OpenMontage**（`OpenMontageInc/OpenMontage`） | **只参考设计（不借代码）** | AGPL-3.0 + Agent 编排 + Node/Remotion 渲染三件事同时与我方「闭源分发 / 确定性 Python / 零第三方依赖」冲突；可借的是 `edit_decisions` 导出契约、checkpoint/决策日志、只读看板与测试网络闸门的设计 |
| **原版二创项目**（`98jinshanshan/manju-recut`） | **代码完整、数据缺失** | 41 节点 runner / 控制台 / 八屏稿 / 测试齐备，但 `timeline/` 数据、EP 项目、素材与模型全部按设计不入库；且其十轨字段名与我方 6 文件模型不一致 |
| **我方实现** | 可继续演进，但**先补适配层** | 166 条 Python + 38 条前端用例全绿，编辑写回协议自洽；最大风险是「自造 demo 数据」与「原版真源」不同构 |

**最重要的单条发现**：我方 `recut/store.py:8-15` 固化了 6 个文件名与字段（`V01_cuts.json / units[].unit_id`），原版 `s9_compile.py:388-414` 产出的是十轨（`V01_视频轨.json / events[].id`）。两边**不是同一套契约**，接真实项目前必须写适配层，否则控制台只能跑 demo。

---

## 1. OpenMontage 评估

### 1.1 候选与选择依据

GitHub 搜索 `OpenMontage` 命中 384 个仓库，主要候选：

| 仓库 | ★ | Fork? | License | 创建/最近推送 | 判定 |
|---|---|---|---|---|---|
| **OpenMontageInc/OpenMontage** | 89,005 | 否（官方组织） | AGPL-3.0 | 2026-03-29 / 2026-12-16 | **选中** |
| charliewwdev/OpenMontage | 124 | 否（同名不同实现） | AGPL-3.0 | 2026-10-14 / 2026-12-08 | 候选，但 4 周前起分叉独立演进 |
| 47thtechcorner/RayCodes_OpenMontage | 86 | 否 | 无 | 2026-06-22 / 2026-06-22 | 一次性快照，6 个月未动 |
| OpenMontage-desktop/OpenMontage | 5 | 否 | — | 2026-11-23 | 下载站镜像，非源码主体 |
| deenojo/OpenMontage | 22 | 否（README 自述 mirror of calesthio/OpenMontage） | AGPL-3.0 | 2026-08-29 | 镜像，滞后 |

选择依据：① 官方组织命名 + 官网 `openmontage.video` 指向；② 活跃度（最近推送 2026-12-16，127 contributors，749 commits）；③ 描述与「用 Agent 做视频制作」完全吻合（`description` 字段）；④ 其余均为同名实现、镜像或 6 个月未动的快照。
取证：GitHub API `/repos/OpenMontageInc/OpenMontage`；`/commits?per_page=1` 的 `Link` 尾页 = 749；`/contributors?per_page=1` 尾页 = 127。

### 1.2 事实核验：技术栈 / License / 活跃度

| 维度 | 事实 | 证据 |
|---|---|---|
| License | **AGPL-3.0**（强 copyleft，含网络服务条款） | `LICENSE:1-2`；`README.md:31`；`CONTRIBUTING.md:5`（贡献同样归入 AGPLv3） |
| 语言 | Python 3.10+ 为主（676 个 `.py`）；TypeScript/React 渲染层（56 个 `.tsx`）；Markdown 知识层 1,106 个 | 扩展名统计；`Makefile:1` `PYTHON_VERSION ?= 3.10` |
| Python 依赖 | pyyaml / pydantic / jsonschema / Pillow / numpy / requests / fastapi / uvicorn / watchfiles / openai / google-genai … | `requirements.txt:1-20` |
| 前端依赖 | Remotion 4.x + React 18，要求 Node `^22.23.4` | `remotion-composer/package.json:1-24` |
| 规模 | 165 MB；`tools/` 238 文件、`tests/` 226 文件、`skills/` 158 文件 | `du -sh`、逐目录计数 |
| 活跃度 | 89,005★ / 12,167 forks / 376 open issues / 127 contributors / 749 commits | GitHub API（2026-12-17 抓取） |
| 发布 | GitHub Releases **无条目**（API 返回空数组），产品以官网 Studio 桌面版分发 | `/releases?per_page=3` |
| 最新提交 | `2026-12-16T17:25:28Z` `fix(video_compose): pass per-cut tone and filter to CinematicRenderer (#920)` | `/commits?per_page=1` |
| 架构范式 | **「没有 Python 编排器」**：由 IDE 里的 LLM Agent 读 YAML 清单 + Markdown 技能，直接调 Python 工具并写 checkpoint | `docs/ARCHITECTURE.md:5`、`:92-96` |

### 1.3 时间轴数据模型

OpenMontage **没有轨道式时间轴**。它的"时间轴"是一份由 Edit Agent 产出的**扁平剪辑决策表**：

`schemas/artifacts/edit_decisions.schema.json`
- 顶层必填：`version` / `cuts` / `render_runtime`（`:7`）
- `cuts[]`（`:10-77`）：`id`、`source`、`in_seconds`、`out_seconds`、`speed`、`layer ∈ {primary, overlay, background}`、`transform{scale, position, animation, crop}`、`transition_in` / `transition_out` / `transition_duration`、`tone`、`filter`、`reason`
- `overlays[]`（`:78`）：多图层叠加（asset + 起止 + 位置 + 透明度）
- `audio.narration.segments[]` / `audio.music`（含 ducking 阈值/attack/release）/ `audio.sfx[]`
- `subtitles`（sentence / word-by-word / karaoke）
- `transitions[]`（`:193`，全局转场表，官方注明"优先用 per-cut"）
- `render_runtime ∈ {remotion, hyperframes, ffmpeg}`（`:211`）、`renderer_family`、`composition_mode`

另有 `schemas/artifacts/action_timeline.schema.json`，但那是**角色动作时间轴**（`scene_id + start/end + actions[at_seconds, character_id, pose]`），用于手绘/木偶动画，不是影视轨。

对照结论：
- **没有 track 概念**：`layer` 只是三档叠放等级，不等于 V01/KFN/TRN/FLT 这种语义轨；
- **没有关键帧**：`transform.animation` 是字符串枚举（`ken-burns-slow-zoom` 等），没有 `keys[{t,v,ease}]`（我方的 KFN、原版的属性关键帧都不存在于 OpenMontage）；
- **转场挂在入场 cut 上**，字段只有类型 + 时长，位置由相邻 cut 推导——这点与我方 TRN 的"边界夹取"语义同源。

### 1.4 编辑操作（trim / split / drag / ripple / snap / undo）

| 操作 | OpenMontage | 证据 |
|---|---|---|
| trim | 有，但是 **CLI 工具**不是交互：`video_trimmer._cut/_speed/_concat`（ffmpeg 调用） | `tools/video/video_trimmer.py:117,168,206` |
| split | 无独立算子；等价能力靠"多写一条 cut"实现 | `edit_decisions.cuts[]` |
| drag / snap / ripple | **完全没有**（全仓 `def .*(trim\|split\|snap\|ripple\|undo)` 仅命中 `snap_frames`/`snap_dimension`，属分辨率对齐） | grep 结果 `tools/video/_wan_engine.py:61,76` |
| undo | **没有**：`lib/ tools/ backlot/` 全域 `undo` 零命中 | grep |
| 交互界面 | 无。`backlot` 是**只读**看板，`backlot/ui` 无 `<video>`、无 `draggable`/`dragstart` | `backlot/README.md:3`；grep `backlot/ui` |

也就是说：OpenMontage 的"剪辑"= LLM 写 `edit_decisions` + ffmpeg 执行，**没有人在环拖拽**。这与我方「屏 6 时间轴上直接 trim/split/拖段 + 撤销」是两条路线，不构成替代关系。

### 1.5 状态与持久化

| 机制 | 实现 | 证据 |
|---|---|---|
| 项目布局 | `projects/<id>/`：`project.json` + `checkpoint_<stage>.json` + `artifacts/` + `history/` + `events.jsonl` + `renders/` | `lib/checkpoint.py:212-232`；`backlot/README.md:18-30`（表格逐项列出磁盘来源） |
| 状态写入 | `write_checkpoint()`：jsonschema 校验 → 旧 checkpoint 归档到 `history/` → 合并决策日志 | `lib/checkpoint.py:442`、`:369`（`_archive_superseded_checkpoint`）、`:412`（`_merge_decision_log`） |
| 校验 | `validate_checkpoint()` + `validate_artifact()` 双层 | `lib/checkpoint.py:174`、`:124` |
| 事件流 | `events.jsonl` 追加写，工具层自动埋点，**写失败静默丢弃**（可观测性不得阻断生产） | `lib/events.py:1-13` |
| 只读看板 | FastAPI + `watchfiles` + SSE；"恶意 JSON 不许炸板"，缺 checkpoint 自动降级 | `backlot/README.md:1-12`、`backlot/state.py:1-8` |
| 回放 | 已完成 run 可按 checkpoint 历史 + 事件时间戳整段回放 | `backlot/README.md:36` |

这套"磁盘即状态、看板纯派生"的模型，与我方 `GET /api/timeline` 只读聚合 + `state.json/ledger.json` 只读边界**同构度最高**，是最值得借鉴的部分。

### 1.6 渲染 / 预览 / 导出

- **运行时三选一，且在 proposal 阶段锁定**（`edit_decisions.render_runtime`，`:211`）：
  - `remotion`：`npx remotion render`，React 组件栈、逐词字幕、TalkingHead；
  - `hyperframes`：HTML/CSS/GSAP 渲染；
  - `ffmpeg`：concat/trim，仅用于简单剪切。
  - 源码自述："**Silent runtime swaps are forbidden by governance**"（`tools/video/video_compose.py:24-29`）。
- **没有时间轴级预览器**：没有可拖动播放头、没有多轨预览；`backlot` 只有场次胶片条与产物卡片。预览能力落在 Remotion Studio（`npm start` → `npx remotion studio`，`remotion-composer/package.json:7`）。
- 导出走 `publishers/`（打包）+ 各运行时产物，无 OTIO/EDL 导出（全仓 `otio|edl` 仅命中 `skills/pipelines/explainer/edit-director.md` 一篇文档）。

### 1.7 测试与工程结构（实跑）

| 项 | 事实 |
|---|---|
| 测试文件 | 209 个 `test_*.py`；分层：`tests/tools/` 130、`tests/contracts/` 50、`tests/lib/` 15、`tests/backlot/` 8、`tests/qa/` 6、`tests/eval/` 4 |
| 网络闸门 | `tests/conftest.py:1-24` 在 **socket 层**禁出网，回环放行；真调外部 API 需 `OPENMONTAGE_ALLOW_NETWORK=1` + `@pytest.mark.live_api` |
| CI | `.github/workflows/ci.yml`：Python 3.11 + ffmpeg → `make lint`（4 个模块 `py_compile`）→ `make test`（`pytest tests/ -v`） |
| 实跑（本次） | `pytest tests/contracts -q` → **1816 passed, 25 skipped in 87.78s**；`pytest tests/backlot -q` → **63 passed, 1 skipped in 11.25s** |
| 未跑 | 全量 `tests/`（209 文件，含重型工具与渲染用例）；本报告不对全量绿灯做断言 |

工程结构评价：**契约测试密度极高**（单目录 1816 条），schema 驱动（`schemas/artifacts/*.json` 20 份 + `schemas/pipelines/pipeline_manifest.schema.json`），工具注册靠 `pkgutil` 自动发现，`BaseTool` 契约字段齐全（`tier/capability/provider/runtime/dependencies/retry_policy/resource_profile`，`docs/ARCHITECTURE.md:110-135`）。这是它最成熟的地方。

### 1.8 与我方栈的适配判断

| OpenMontage 部件 | 与我方（vanilla JS + 标准库 Python）关系 | 判断 |
|---|---|---|
| `edit_decisions` 扁平 EDL | 语义表达力弱于我方 9 轨（无轨、无关键帧），但**适合做导出投影** | **借字段，不借模型** |
| checkpoint + `decision_log` + 归档 | 与我方 `revision/.bak/.edit_log.jsonl` 互补（我方是编辑写回，它是阶段推进） | **借设计** |
| `backlot`（磁盘派生 + SSE + 降级 + 回放） | 我方控制台同样是"读 JSON 渲染"，但缺实时刷新与回放 | **借设计** |
| `tests/conftest.py` 网络闸门 | 我方测试会打 Tela HTTP（`DEGRADE_PASS` 分支），有误触真实队列的风险 | **值得照搬思路**（自己实现 20 行） |
| `render_runtime` 锁定 + 禁静默替换 | 我方未来要出片（ffmpeg / 剪映草稿），最怕静默换引擎导致成片不一致 | **借治理规则** |
| Remotion / HyperFrames | 需 Node 22 + npm 依赖树 + 无头 Chromium，与我方"零第三方依赖、可打包成 exe"直接冲突 | **放弃** |
| Agent 编排（无 Python 编排器） | 我方是确定性 Python 流水线（原版 41 节点 `runner.compute()`） | **冲突，放弃** |
| AGPL 代码 | 若复制进本仓库，整个分发物需按 AGPL 开源（含网络服务） | **禁止复制** |

成本与风险：

| 风险 | 等级 | 说明与缓解 |
|---|---|---|
| AGPL 传染 | 高 | 只读源码、只借思路；不复制任何 `.py/.tsx`；文档中登记"设计参考" |
| 双真源 | 中 | `edit_decisions` 只能做**派生导出**（`export/edl.json`），不得成为第二真源 |
| 运行时膨胀 | 中 | 不引入 Remotion；出片继续走 ffmpeg / 剪映草稿 |
| 借鉴过度 | 低 | 看板/回放属"锦上添花"，优先级低于数据契约对齐 |

### 1.9 判定

**只参考设计。** 具体采纳 4 条（见 §3.2：EDL 导出字段、决策日志/归档、只读看板降级原则、测试网络闸门），其余全部放弃。
理由：① AGPL 与我方闭源分发不兼容；② 它没有交互式时间轴，解决不了我方核心命题；③ 它的强项（Agent 编排、多 provider 生成）不在我方范围内。

---

## 2. 原版二创项目核对

### 2.1 先回答「在不在团队仓库」

**不在。** 我在本任务环境里做了全量核对：

| 检查 | 命令 | 结果 |
|---|---|---|
| 本地分支 | `git branch -a`（fetch 前） | 只有 `main` + 当前工作分支 `trae/agent-c23887636bd3c2b0` |
| 远程分支 | `git ls-remote --heads origin` | 12 条：`main`、`feature/manju-recut-console`、`design/v3-architecture-ui`、`codex/local-custom-v0.4.13`、`codex/model-manager-actions`、`codex/model-readiness`、`trae/agent-*` ×4 等 |
| 全分支目录 | `git ls-tree -r --name-only <branch> \| grep -i 'manju\|recut'` | 仅 `manju-recut-console/`（我方控制台）与 `.archify/`；**无原版二创项目目录** |
| 全历史 | `git log --all --stat` | 最近提交为 `83cf307`（我方编辑写回）、`5454a3e`（仅新增 `docs/EDITROOM_EVALUATION.md`） |
| 上传目录 | `ls /workspace/.uploads` | 目录不存在 |
| 共享盘 | `ls /trae/shared/<agent-id>` | 仅 `keepalive/` |

另外两个 `trae/agent-*` 分支上的「新上传」内容只是 `.attachments/file_cit-tc5b50chao-042ffc4b/…UDSP-v1.5-开发八阶段节点提示词.md`（1,512 行提示词文档），**不是项目本体**。

原版项目实际在**独立私有仓库**：`98jinshanshan/manju-recut`（GitHub API 对匿名 clone 返回 404，需凭据；本环境用 `GH_TOKEN` 克隆成功）。

### 2.2 仓库事实

| 项 | 值 |
|---|---|
| 仓库 | `github.com/98jinshanshan/manju-recut`（private） |
| 分支 | **仅 `main`**（`refs/heads/main` → `e1f38c5`），无其他分支 |
| 提交 | **仅 1 个**：`e1f38c5` `2026-12-17 03:55:54 +0800` `98jinshanshan`「漫剧二创管线初始快照：41节点runner+Web控制台+八屏UI规格+tests(Ran 93 OK)+二创模板库+vendor/crawl4ai(Apache-2.0)」 |
| 规模 | 1,115 个跟踪文件 / 43 MB，其中 `vendor/crawl4ai` 932 文件 / 31 MB（第三方整包） |
| License | **无 LICENSE 文件**（仅 `THIRD_PARTY.md` 登记 vendor 的 Apache-2.0）；无版权声明 |

### 2.3 已有哪些（逐项核对）

| 类别 | 现状 | 证据 |
|---|---|---|
| 项目清单 | 有「项目列表」接口，但**无样例项目**：`GET /api/projects` 扫 `server.project_root`（`G:\二创视频\`） | `console_server.py:57`；`config_draft/console_config.json:8` |
| 41 节点 pipeline_manifest | **齐**：41 个节点 id，`id/title/kind/heavy/optional/requires/cmd/check` 全字段 | `pipeline_manifest.py`（481 行，解析得 41 个 `id`）；`console_config.json:24` `node_count_expected: 41` |
| runner | **齐**：`runner.py` 373 行，`compute()` 唯一判定；exec 回执 + 审计 | `runner.py`；`pipeline_driver.py` 977 行 |
| 控制台后端 | **齐**：25 个路由（含 `/status`、`/nodes/{nid}/run`、`/lineage`、`/impact`、`/reconcile`、`/audit`、`/timeline`、`/bgm/*`） | `console_server.py`（749 行） |
| 控制台前端 | **齐但只 5 屏**：`web/index.html` + `app.js` 269 行 + `dag.js` 47 行；配置里 `ui.screens` 只 5 项 | `console_config.json:115` |
| 8 屏设计 | **齐**：`ui_mock_屏0…屏7` 共 8 份自包含 HTML（0 处外部 http 引用） | `specs/manju-recut-ui/ui_mock_*.html`（屏0 总览 / 屏1 拆解 / 屏2 改编 / 屏3 配音 / 屏4 生成 / 屏5 铺轨成片 / 屏6 作品库 / 屏7 治理台） |
| docs | **部分**：S1（需求/裁决/拆解/自查）、S2（设计/自查）、S3（方案/嵌合/自查）、S4（素材/自查）、S5 自查、S6 自查、S7（锚点/OTIO/自查）、UI 三轮评审、`config_draft/` 4 schema + prompt_templates | `specs/manju-recut-ui/` 19 份 md + 8 份 html；`specs/UDSP-v1.5/v1.6` 两份八阶段提示词 |
| tests | **齐**：13 个 `test_*.py`，覆盖 api/arch/ledger/manifest/project_storage/runner/s7_anchor/sfx/tela/ui/bgm | `tests/` 458+252+150+… 行；fixtures 含 contract_samples、negative_cases、openapi 快照 |
| 二创模板库 | **齐**：5 工位模板 + 7 条节奏骨架 | `二创模板库/00_总览.md` … `节奏骨架/G_节奏参数表.md` |
| 技能说明 | 齐：`SKILL.md` 7.8 KB（BR 系列硬规矩）、`references/AGENT_PROTOCOL.md`、`v5.2_full.md`、`v6.0_full.md` | `.trae/skills/manju-recut/` |
| timeline 数据（V01/A01–A04/B4） | **0 个文件**：全仓 `find` 无 `V01*`/`A01*`/`B4_*`；只有 `assets/目录骨架.txt` 描述结构 | `README.md`「数据面说明（不在仓库内）」 |
| 素材 / 模型 | **无**：`assets/` 下仅 `目录骨架.txt`；`scripts/_contract_samples/` 有 `sample.mp4` + 4 个 wav 作契约样本；无模型权重 | `git ls-files \| grep -c '^vendor/'` = 932，其余无媒体 |

### 2.4 缺哪些（缺口清单）

| 缺口 | 影响 | 证据 |
|---|---|---|
| `timeline/*.json` 真实数据（十轨） | 我方 loader / 编辑算子**无法用真实数据回归**，只能跑自造 demo | 全仓无 timeline 数据；`README.md` 数据面章节 |
| EP 项目目录（`_pipeline_state.json`/`_ids/ledger.json`/`_logs/`） | 控制台「打开已有项目」在本机是空的 | `ep1_fixture_manifest.json` 只登记了 Windows 绝对路径 `G:/二创视频/…` 与 sha1 |
| 素材与模型 | 无法复现出片；`vendor/crawl4ai` 之外无媒体资产 | `.gitignore` 仅忽略 `__pycache__/_trash/*.log/.env`，说明不是"忽略"而是"从未入库" |
| S8 治理文档 | README 自述「S1~S8 治理文档」，实际**无 S8**；S5/S6 只有 `_自查记录`，无设计/验收正文 | `ls specs/manju-recut-ui/*.md` |
| 依赖清单完整性 | `requirements.txt` 缺 `numpy` / `Pillow`（测试直接 `ModuleNotFoundError`） | `.trae/skills/manju-recut/requirements.txt`（10 项，无 numpy/Pillow） |
| 跨平台 | `tests/test_ledger.py` 依赖 `msvcrt`（Windows-only），Linux 直接 error | 实跑报错 `No module named 'msvcrt'` |
| 许可 | 无 LICENSE / 无版权头；只有 vendor 的 Apache-2.0 登记 | `THIRD_PARTY.md` |
| 内部命名一致性 | 「屏 6」在三处指代不同东西（见 §2.6） | 见下表 |

**测试实跑结果**（Python 3.13，安装 fastapi/uvicorn/jsonschema/networkx/requests 后）：

```
Ran 91 tests in 1.389s
FAILED (errors=8, skipped=3)
```
错误分布：`numpy` 缺失 ×2、`PIL` 缺失 ×3、`msvcrt` ×1、`test_tela` ×2。README/提交信息宣称 `Ran 93 OK`，在干净 Linux 环境**不可复现**（差 2 条 + 8 个环境错误）。

### 2.5 关键：数据契约不一致（我方 vs 原版）

这是本次核对最重要的技术结论。

| 维度 | 原版（`s9_compile.py`） | 我方（`manju-recut-console`） |
|---|---|---|
| 文件组织 | 十轨，**每轨一个文件**：`V01_视频轨.json`、`A01_旁白轨.json`、`A02_BGM.json`、`A03_SFX.json`、`TRN_转场轨.json`、`KFN_关键帧轨.json`、`FX_特效轨.json`、`FLT_滤镜轨.json`、`SUB_字幕轨.json`、`TXT_花字标题` + `_master.json` | 6 个文件：`V01_cuts.json`、`B4_events.json`（KFN/FX/TRN/FLT 合并）、`A01_narration.json`、`A02_bgm.json`、`A03_sfx.json`、`A04_beat_sfx.json` |
| 剪段字段 | `{id:"V001", lens:"L001", src, src_t0, src_dur, dur, t0, speed, jitter, trimmed}`（`s9_compile.py:177-185`） | `{unit_id:"U001", lens_id:"L001", src, src_in_s, src_out_s, t0, dur}`（`data/demo/timeline/V01_cuts.json`） |
| 旁白字段 | `{id:"A001", src, text, dur, t0, at:"V001", sentence_idx, kind, speaker}`（`:191-199`） | `{event_id, at:"U001", offset_s, dur, text}` |
| 转场字段 | `{id:"T001", at:"V001", type, dur, src_t}`（`:290-291`） | `{event_id, at:"U003", kind, dur}` |
| 关键帧字段 | `{id:"K001", target, prop:"screen.shake", keys:[{t,v,ease}]}`（`:382-386`） | `{event_id, lens_id, kind:"push_in/shake/hold", at, target, t}` |
| A04 卡点轨 | **不存在**（原版只有 A03_SFX；"卡点无独立轨"是老缺口） | 我方新增 `A04_beat_sfx.json` |
| 路径/命名解析 | 按 `V01_*.json` 等 glob（`console_server.py:571`） | 按固定文件名（`recut/store.py:8-15`、`recut/timeline.py:61-71`） |

后果：
1. 把真实项目的 `timeline/` 目录指向我方控制台，`_load_bundle()` 会全部读空（文件名不匹配），页面退化为空时间轴且**不报错**——这是"静默降级"的典型坑。
2. 即便改名，`unit_id`/`id`、`kind`/`type`、`offset_s` 等字段仍对不上，编辑写回会产出**原版 runner 不认识的 JSON**，下一轮 `s9_compile` 会把它当脏数据覆盖。
3. 我方 KFN 是"三种预设 + 时长"，原版是"属性 + 关键帧序列"，**不可无损互转**（只能单向降级）。

### 2.6 顺带发现：屏编号三套口径

| 来源 | 「屏 6」指什么 |
|---|---|
| 八屏设计稿（`ui_mock_屏6_作品库.html`） | 作品库 |
| 原版控制台代码注释（`console_server.py:569`「17 屏6 剪辑页时间轴」） | 剪辑页时间轴 |
| 我方 `manju-recut-console/docs/ARCHITECTURE.md` §3 | 治理段 |

同一编号三种含义，已在原版内部产生歧义；我方文档继承了代码注释口径，与设计稿口径冲突。**做追溯/验收时必须先统一编号**（建议以设计稿为准 + 附别名表）。

### 2.7 完整性判定

**判定：代码与设计"完整原版"，数据面"按设计缺失"，两者合起来只能算「部分上传」。**

- 作为**代码/规格参考**：完整度约 90%（缺 S8、S5/S6 正文、LICENSE）。
- 作为**可直接跑通的项目**：不完整——没有 EP 数据、没有素材、没有模型，且依赖清单与平台假设（Windows 路径/`msvcrt`）挡住了 Linux 复现。
- 作为**我方联调对象**：**不可用**（§2.5 契约不一致），必须先写适配层 + 造 fixture。

---

## 3. 综合结论

### 3.1 四方对照表

| 维度 | 我方 manju-recut-console | Editroom（已评估） | OpenMontage | 原版 manju-recut |
|---|---|---|---|---|
| 形态 | 本地 Web 控制台（stdio + 标准库 HTTP） | macOS 原生 App（SwiftUI/AppKit） | Agent 编排的 Python 工具集 + React 渲染 | 本地 Web 控制台（FastAPI） + 41 节点 CLI runner |
| 语言/依赖 | Python 标准库 + 原生 ES Module，零第三方 | Swift 46,763 行，系统框架 | Python 3.10+/Node 22/Remotion/ffmpeg | Python 3.13 + FastAPI/uvicorn + ffmpeg |
| License | 本仓库（Tela-H3-Studio）许可 | MIT | **AGPL-3.0** | **无 LICENSE** |
| 时间轴真源 | 6 文件（V01_cuts/B4_events/A01/A02/A03/A04） | 单一 `.room` JSON | `edit_decisions.json`（扁平 cuts） | 十轨 `timeline/*.json` |
| 轨/片段模型 | 9 轨：镜槽(派生)/V01/KFN/FX/TRN/FLT/A01/A02/A04 | Project→Track[]→Clip[]（扁平 clip + trackID） | 无轨；`layer` 三档 | 十轨，每轨 events[] |
| 关键帧 | `kind + 锚点/绝对时刻` | `speed/ramp/fade/transition`，无属性关键帧 | 无（`transform.animation` 字符串） | `prop + keys[{t,v,ease}]` |
| 编辑算子 | trim/split/move/ripple_delete/remove_range + BGM/KFN/TRN 事件编辑 + restore（13 个 op，`recut/edit.py:1093-1149`） | 全量（覆盖写/ripple/吸附/变速/调色） | 无交互；仅 ffmpeg trim/concat 工具 | **无**（只读 `/timeline`） |
| undo | 前端内存快照 5 个白名单文件 + `restore` 回写 | 快照式合并 undo | 无 | 无 |
| 写回保护 | `revision = sha256(...)[:16]` + 409 + 白名单 + `.bak` + `edit_log.jsonl` | 原子写 `.room` | checkpoint 全量重写 + 历史归档 | 节点回执 + 软删 `_trash/` 30 天 |
| 锚点迁移 | **有**（`reconcile`：改绑/平移/`needs_review`/`anchor_lost`） | 无此概念 | 无 | 无（无编辑） |
| 渲染/导出 | 不做（只到写回） | AVFoundation/MetalFX/FFmpeg | Remotion / HyperFrames / ffmpeg | `s9_compile` + ffmpeg + `pyjianyingdraft` 双路 |
| 测试 | 166 Python + 38 node，**全绿** | 无 XCTest，App 内 `--selftest` 3,915 行 | 209 文件；contracts 实测 1816 passed | 13 文件；实测 91 ran / 8 errors（宣称 93 OK） |
| 活跃度 | 本团队维护（2026-12-17 `83cf307`） | 4 周 624 commit，2.6k★ | 749 commit / 127 人 / 89k★ | 单提交快照 |

### 3.2 可借用的具体模块或字段

**A. 从 OpenMontage（只借设计/字段名）**

| 借用点 | 落点 | 说明 |
|---|---|---|
| `cuts[].in_seconds/out_seconds/speed/layer/transition_in/out/transition_duration` | 新增只读派生 `export/edl.json` | 我方 `V01.units` 字段足够映射（`src_in_s/src_out_s/t0/dur`），可一条命令生成，供 ffmpeg/剪映导出与三方对表。**不入真源** |
| `render_runtime` 锁定 + 禁静默替换 | `project.json` 增 `executor` 字段 + 门禁断言 | 防止"该走剪映草稿却静默回退 ffmpeg"导致成片不一致 |
| `_merge_decision_log` + `_archive_superseded_checkpoint` | `edit_log.jsonl` 增 `superseded_by` / `decision` 字段 | 让人裁放行/驳回也可追溯（当前只记 op/summary） |
| `backlot` 的"派生不崩 + 降级"原则 | `recut/timeline.py` 读取层 | 现在缺文件会静默空轴；应改为返回 `source_missing` 警告码（对齐我方 `warnings[]` 风格） |
| `tests/conftest.py` socket 闸门 | `tests/_netguard.py` | 我方测试会打 `127.0.0.1` Tela；应禁非回环出网，避免 CI 误触真实队列/计费 |

**B. 从原版 manju-recut（同源，可对齐而非"借"）**

| 借用点 | 落点 | 说明 |
|---|---|---|
| 十轨文件名与字段 | `recut/adapters/tentrack.py`（新增） | 双向映射：`V01_视频轨.events[].id ↔ V01_cuts.units[].unit_id`；`type ↔ kind`；`src_t0/src_dur ↔ src_in_s/src_out_s` |
| `validate_timeline` 不变式 | `recut/schema.py` 增检查 | ①`Σ V01.dur == _master.total_dur`；②`at/target` 必须存在于 V01；③事件不早于 0、同轨不重叠 |
| `runner.compute()` 判定口径 | 我方"节点状态"面板（若做） | 只读复用其 `_pipeline_state.json` + 回执，不自建第二套判定 |
| `config_draft/console_config.json` 单源配置 | 我方 `config.json` | 键名对齐 `server/gen/bgm/ledger` 分节，便于同一台机器共用 |
| `S1_需求` 的 R-UI-01~12 可执行断言写法 | 我方 `docs/S6_CRITERIA.md` | 把"验收句"写成 `assert_*` 可复跑项 |

### 3.3 必须自研（两方都没有 / 都不能用）

1. **9 轨聚合 + 镜槽四态**（待产/在产/过闸/选定）——OpenMontage 无轨，原版只有只读聚合且无四态语义。
2. **锚点迁移 `reconcile`**（改绑 / 平移 / `needs_review` / `anchor_lost`）——两者都没有编辑，自然没有迁移；这是我方独有资产（`recut/edit.py` + `EDIT_PROTOCOL.md §4`）。
3. **revision CAS + 白名单 + `.bak` 原子写回**——OpenMontage 是阶段全量重写，原版无写回。
4. **前端内存 undo/redo + `restore` 逐文件校验**。
5. **BGM 段化/入点/淡入淡出 + A04 卡点放置**（`bgm_match.py`/`sfx_place.py`）。
6. **ffmpeg 表达式执行面**（KFN 的 push_in/shake 真正落到画面）——原版有同类实现（`s9_compile.py:523`、`:635`、`:665`），但我方当前完全不做渲染，属于后续自研或同源移植。
7. **三语词典与 i18n 审计**（根仓库 `studio/static/locales` + `tools/audit_i18n.py`）——控制台目前中文单语。

### 3.4 原版项目的缺口（对我方的实际影响）

| 缺口 | 影响 | 建议处置 |
|---|---|---|
| 无 timeline 数据 | 我方 loader/编辑算子没有真实回归样本 | 用 `s9_compile.py:177-199,285-291,382-386` 的字段形状造 3 份 fixture（1 镜 / 多镜 / 含转场+关键帧） |
| 十轨 vs 6 文件契约不一致 | 接真实项目会**静默空轴** | P0 写适配层 + 读取层"缺文件→warn 而非静默" |
| 无 LICENSE | 若对外分发有合规风险 | 由项目所有者补 LICENSE（同源项目可直接沿用本仓库许可） |
| 依赖清单缺 numpy/Pillow、`msvcrt` | 干净环境跑不到 93 OK | 我方不依赖它；若要对表，固定一份 `requirements-dev.txt` |
| 无 S8、S5/S6 无正文 | 治理链断档，验收无据 | 我方以自己的 `S6_CRITERIA/S8` 体系为准，不引用其"完整 S1~S8"表述 |
| 屏编号歧义 | 追溯错位 | 统一以设计稿为准，文档加别名表 |

### 3.5 下一步优先级

**P0（本周，接真数据前必须做）**
1. `recut/adapters/` 十轨 ↔ 6 文件双向适配 + 单元测试（用 §3.4 的 fixture）。验收：真实形状 fixture 载入后 `GET /api/timeline` 的 9 轨计数非零、`revision` 稳定。
2. 读取层"缺文件/字段不匹配"从静默改为 `warnings[]`（复用现有 warning 通道）。验收：空目录返回 `SOURCE_MISSING` 而非空轴。
3. 锁死单一真源：明确"控制台只写 6 文件"，适配层默认只读；如需写回十轨，必须先过人裁（避免两套 schema 互踩）。

**P1（下一迭代）**
4. `export/edl.json` 派生导出（借 OpenMontage 字段）+ round-trip 测试（我们 → EDL → 回读，字段损失清单要显式）。
5. 结构不变式进 `recut/schema.py`：`Σdur == duration_s`、`at/target` 引用存在、同轨不重叠。验收：现有 166 条 + 新增 ≥8 条全绿。
6. 测试网络闸门（socket 层），杜绝测试打真实 Tela 队列。

**P2（有余力再做）**
7. 只读看板/回放（SSE + 磁盘派生），照 OpenMontage `backlot` 的降级原则实现（标准库即可，不引 FastAPI 依赖）。
8. KFN v2 设计（`prop + keys[{t,v,ease}]`）——先做"只读投影 + 损失报告"，不写回。
9. 屏编号统一（设计稿为准 + 别名表），同步 `docs/ARCHITECTURE.md` 与 `EDIT_PROTOCOL.md`。

### 3.6 证据索引

**我方（`feature/manju-recut-console` @ `83cf307`）**
- `manju-recut-console/recut/store.py:8-15` 数据契约注释（6 文件）
- `manju-recut-console/recut/timeline.py:31-42` 9 轨标签；`:61-71` 固定文件名加载；`:200-245` 轨聚合
- `manju-recut-console/recut/edit.py:1093-1149` 13 个 op 分派；1257 行
- `manju-recut-console/docs/EDIT_PROTOCOL.md` §1 时间模型 / §2 白名单 / §4 锚点迁移 / §5 revision
- `manju-recut-console/docs/ARCHITECTURE.md` §3 八屏分工 / §6 与根仓库对照
- 测试实跑：`Ran 166 tests in 9.498s`（OK）；`node --test tests/web/*.test.mjs` → 38 pass

**OpenMontage（`OpenMontageInc/OpenMontage` main @ 2026-12-16）**
- `LICENSE:1-2`、`README.md:31,775`、`CONTRIBUTING.md:5`（AGPL-3.0）
- `docs/ARCHITECTURE.md:5,92-96`（无 Python 编排器）、`:110-135`（BaseTool 契约）
- `schemas/artifacts/edit_decisions.schema.json:7,10,78,193,211`
- `tools/video/video_compose.py:1-33`（三运行时 + 禁静默替换）
- `tools/video/video_trimmer.py:117,168,206`（trim/speed/concat）
- `lib/checkpoint.py:212,369,412,442`（项目布局/归档/决策日志/写 checkpoint）
- `lib/events.py:1-13`、`backlot/README.md:1-12,18-30`、`backlot/state.py:1-8`
- `tests/conftest.py:1-24`（socket 网络闸门）、`.github/workflows/ci.yml`
- 实跑：`pytest tests/contracts -q` → 1816 passed / 25 skipped / 87.78s；`pytest tests/backlot -q` → 63 passed / 1 skipped

**原版 manju-recut（`98jinshanshan/manju-recut` main @ `e1f38c5`，2026-12-17 03:55）**
- `README.md`（目录结构、重建步骤、数据面说明）
- `.trae/skills/manju-recut/scripts/pipeline_manifest.py`（41 节点）
- `.trae/skills/manju-recut/scripts/runner.py` 373 行；`pipeline_driver.py` 977 行
- `.trae/skills/manju-recut/scripts/console_server.py:57-717`（25 路由）、`:571,575,598`（timeline 聚合）
- `.trae/skills/manju-recut/scripts/s9_compile.py:177-199`（V01/A01 字段）、`:285-291`（TRN）、`:382-386`（KFN）、`:388-414`（十轨）
- `specs/manju-recut-ui/config_draft/console_config.json:8,24,115`（project_root / 41 节点 / 5 屏）
- `specs/manju-recut-ui/ui_mock_屏0…屏7*.html`（8 份自包含设计稿）
- `tests/`（13 文件；实跑 91 ran / 8 errors / 3 skipped）

---

## 4. 方法与信息缺口（诚实声明）

1. 本仓库初始克隆为 **shallow + 单分支**；我执行了 `git fetch --depth=50 origin '+refs/heads/*:refs/remotes/origin/*'` 才看到 12 个远程分支。历史深度仍受 50 限制，`git log --all` 不代表完整历史。
2. `98jinshanshan/manju-recut` 为私有仓库，匿名 clone 失败；用环境内 `GH_TOKEN` 克隆只读取证，未做任何 push。其单提交意味着**无法区分"从更大工程裁剪"与"原生单快照"**。
3. OpenMontage 只跑了 `tests/contracts` 与 `tests/backlot` 两个子集（合计 1,879 passed），**未跑全量 209 个测试文件**；不对全量绿灯背书。
4. 原版项目**没有任何 timeline 真实数据**，因此"契约不一致"的结论来自**源码字段与自造 demo 的逐字段比对**，不是端到端实跑；接真机时需用 EP01 真数据复核。
5. Editroom 的结论直接引用上一轮已入库报告 `docs/EDITROOM_EVALUATION.md`（分支 `trae/agent-ba2d774e4f5079a7` @ `5454a3e`），本次未重新核验其源码。
