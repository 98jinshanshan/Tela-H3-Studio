# 桌面端形态对齐变更记录（v4 → v4.1）

> 日期：2026-12-17 ｜ 依据：人裁「以桌面端为准，改总纲/端口/BR-6」
> 范围：**只改文档**；不改业务代码、不改阶段指针（`UDSP-v1.5` S8-② 不动）、不合并 main。
> 上游：`98jinshanshan/manju-recut@docs/desktop-product-form`（`76d34e4` + `bc44330`）。

---

## 1. 仓库 A 变更（manju-recut）

### 1.1 逐文件 diff

| 文件 | 变更 | 关键内容 |
|---|---|---|
| `.trae/skills/manju-recut/references/v6.0_full.md` | +28/−1 | 标题 v7.0→v7.1；顶部 changelog（形态/端口/BR-6/SKILL/S1 待补）；新增 **§0.1 产品形态与 SKILL 边界**（产品=桌面端、调试=Web 控制台、SKILL 仅 2b、41 节点=内部工作流、端口四规则）；§10 变更表加 v7.1 行 |
| `.trae/skills/manju-recut/SKILL.md` | +7 | 新增 §0.1：SKILL 不是桌面应用，只覆盖 2b；2a 仅接口；41 节点由 runner 编排；端口 17920/探测区间 |
| `specs/manju-recut-ui/S1_需求.md` | +5/−4 | 顶部加 **v1.5 待批**（不改 23 条正文）；R-UI-08 服务行、**BR-6**、E3 端口异常、§8 槽位表端口同步 |
| `specs/manju-recut-ui/S2_设计.md` | +1/−1 | 服务框架端口行同步（17920 + 探测区间 + 不占 Tela） |
| `specs/manju-recut-ui/S3_方案与配置.md` | +2/−2 | port 槽位 + 端口登记表同步 |
| `README.md` | +3/−3 | 标题与简介改「桌面端应用（pywebview，默认 17920）」；Web 控制台标 `--browser` 调试 |
| `.trae/skills/manju-recut/start_all.bat` | +1/−1 | 注释端口 17891→17920 + 探测区间 |
| `specs/manju-recut-ui/config_draft/console_config.json` | +2/−2 | `"port": 17891 → 17920`；注释改「桌面端/控制台唯一配置真源」 |

### 1.2 关键规则（生效口径）

- 默认 `127.0.0.1:17920`；`--port` 可覆盖；
- 冲突向后探测 `17921–17939`；区间全占用 → fail-fast 报占用进程；
- **不得占用 Tela 17860 / 17890**；
- Web 控制台保留为 `--browser` 调试模式，发布版不暴露。

### 1.3 未同步项（逐条判定）

| 文件/位置 | 残留 | 原因 |
|---|---|---|
| `S1_节点裁决.md`（6 处） | 17891 | **历史裁决账，明确不回改**；第十八轮终裁仍是历史事实，生效口径由 BR-6 v7.1 覆盖 |
| `S6_自查记录.md`（7 处） | 17891 | **历史核查记录**（活体 :17891 的取证），回改会破坏可追溯性 |
| `S7_锚点供给方案.md:72` | 17891 | 当轮「本轮在线」陈述，历史语义；不改 |
| `S1_需求.md`（3 处） | 17891 | 均为**变更注记内的历史对照**（v1.5 待批 / BR-6 注记），非生效值 |
| `v6.0_full.md`（4 处） | 17891 | 均为 changelog 与「历史沿革」引用 |
| `S3_方案与配置.md`（1 处） | 17891 | 同上，历史注记 |
| `S1_需求.md` 标题 / `S2`/`S3`/`S4`/`S7` 标题 | 「Web 控制台」 | **S1 正文不改**（人裁要求）；文档标题属历史命名，待 R-UI-13 并卷时统一 |
| `.trae/skills/manju-recut/SKILL.md` 标题下描述 | 「漫剧二创 · 解说切片技能」 | 与产品形态不冲突（技能本就只覆盖 2b） |

### 1.4 提交与推送

| 项 | 值 |
|---|---|
| 分支 | `docs/desktop-product-form`（基于 `239bc6d6`，**未改 main**） |
| 提交 1 | `76d34e4` `docs: 产品形态改为桌面端，端口 17891→17920，BR-6 同步` |
| 提交 2 | `bc44330` `docs: README 与配置注释同步桌面端形态` |
| 推送 | ✅ `origin/docs/desktop-product-form`（`76d34e4..bc44330`） |

---

## 2. 仓库 B 变更（Tela-H3-Studio / v4 文档）

| 文件 | 变更 |
|---|---|
| `docs/architecture/v4/00-MASTER-OUTLINE.md` | 顶部警告 → **已对齐 v7.1**；§1 主形态加 17920/`--browser`；新增「端口（BR-6 v7.1）」行与 SKILL 边界；§7 新增端口行；§10.2 第 7/8 项改「已裁」；新增 §10.3 待批（R-UI-13） |
| `design/v4/05-ui-information-architecture.html` | 桌面壳/8 屏/能力中心/检查器/四态；端口 17920、pywebview、WebView2 |
| `docs/architecture/v4/06-deployment-packaging.html` | 启动链、17920/17921–17939、WebView2 回退、models 外置、Tela 17860/17890 只读 |
| `design/v4/UI-INFORMATION-ARCHITECTURE.md` | 窗口骨架补后端 17920 / `--browser` 调试 |
| `docs/architecture/v4/TRACEABILITY.md` | 新增 §1.1「v4.1 已裁项」（形态/端口=已裁，R-UI-13=pending，依据 `76d34e4`） |
| `docs/architecture/v4/DECISIONS.md` | 新增 **D9 产品形态【已裁】**、**D10 端口【已裁】**、**D11 R-UI-13【pending】** |

> 其余 6 项待裁（A02 整轨、KFN alpha、TXT、crop、EP02、LICENSE、numpy/Pillow、msvcrt）**未动**。

---

## 3. 门禁

| 图 | validate | deliver | check | browser-check | 结果 |
|---|---|---|---|---|---|
| `design/v4/05-ui-information-architecture.html` | pass | pass | pass | pass | **PASS**（第一次因 `desktop-readability` 文案过小被拒，收窄服务带后 review-2 通过） |
| `docs/architecture/v4/06-deployment-packaging.html` | pass | pass | pass | pass | **PASS**（首轮即过） |

- 使用 `--quality showcase`；browser-check 走真实 Chrome（`ARCHIFY_CHROME=/opt/google/chrome/chrome`）。
- 自动校验通过，**未做人工视觉复核**。
- 图内字符串核对：05 含 17920×5、pywebview×23、WebView2×20、屏0–屏7 各 8 次、**17891×0**；06 含 17920×8、17921×5、17860×5、17890×5。
