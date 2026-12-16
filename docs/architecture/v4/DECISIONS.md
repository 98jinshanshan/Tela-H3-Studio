# v4 待裁清单（DECISIONS）

> 冻结日期：2026-12-17 ｜ 状态：**待裁**（v4 已给出暂定口径，确认后改为「已定」并写入规格）
> 每条含：问题 → 证据 → 选项 → 建议 → 影响面 → 不决的后果。
> 证据仓库：`98jinshanshan/manju-recut@audit/original-project-gaps`（`29872fa`）。

---

## D1 · A02 是否保留"整轨 BGM"

| 项 | 内容 |
|---|---|
| 问题 | 原版 A02 是**一条事件覆盖全片**，还是应拆成分段 BGM？ |
| 证据 | `timeline/EP01/A02_BGM.json`：`events` 仅 1 条，`t0=0`、`dur=240.798`、`volume=0.3`、`duck{threshold:0.03, ratio:8, attack:20, release:400}`，`note` 写"旁白起 sidechain 压 -8~-12dB" |
| 选项 | A. 只支持整轨；B. 只支持分段；C. 兼容两者（`events[]` 多段，整轨=一段） |
| 建议 | **C**：schema 用 `events[]`，默认导入为 1 段；分段是增量能力 |
| 影响 | `A02_bgm.json`、`recut/mix.py`、屏5、导出清单 |
| 不决后果 | 若只做整轨，后续"前段轻/后段强"必须改 schema；若只做分段，EP01 导入会拆成 1 段但字段不兼容 |

---

## D2 · KFN 的 `alpha` 与 target 语义

| 项 | 内容 |
|---|---|
| 问题 | KFN 是"只作用于视频轨"，还是可作用于任意图层（含卡片 C001）？`alpha` 是否要可视化编辑？ |
| 证据 | `KFN_关键帧轨.json`：`target:"C001"`，`prop:"overlay.x"` 与 `"alpha"`，`keys[{t,v,ease}]`；`CARD_卡片轨.json` 的 `track` 却写成 `FX_特效轨` |
| 选项 | A. KFN 仅 V01；B. KFN 支持任意 target，alpha 只读；C. 支持 alpha 曲线编辑 |
| 建议 | **B**：target 任意图层，`raw_keys` 原样保留；v4 只做预设（淡入/淡出/位移），不做贝塞尔编辑 |
| 影响 | 03 视觉节点、屏6 检查器、`B4_events.kfn` |
| 不决后果 | 选 A 会丢 EP01 的卡片动画；选 C 会把工期拉进曲线编辑器 |

---

## D3 · TXT（花字/标题）空轨怎么处理

| 项 | 内容 |
|---|---|
| 问题 | `TXT_花字标题.json` 为空且 `needs_review=true`，v4 是否建轨、是否阻塞出片？ |
| 证据 | 文件存在、事件 0、`needs_review: true`；`_master.json` 把 TXT 计入十轨 |
| 选项 | A. 不建轨（并入 SUB）；B. 建空轨 + UI"待补"；C. 建轨且为空则阻断出片 |
| 建议 | **B**：建 `TXT_titles.json`，空态可出片但在清单标 `txt_missing` |
| 影响 | 04「6 + SUB = 7」、屏5/屏6、manifest |
| 不决后果 | 选 C 会让 EP01 永远出不了片；选 A 会丢花字这一轨的语义 |

---

## D4 · V01 是否新增 `crop`

| 项 | 内容 |
|---|---|
| 问题 | 原版 V01 无 `crop`；二次构图（横转竖）是否要在契约层表达？ |
| 证据 | `V01_视频轨.json` 字段仅 `id/lens/src/src_t0/src_dur/dur/t0/speed/jitter/trimmed` |
| 选项 | A. 不加，裁切放渲染参数；B. 加可选 `crop{x,y,w,h}`（0-1 归一）；C. 加 crop 且必填 |
| 建议 | **B**：可选，缺失=原片；写入白名单，参与写回 revision |
| 影响 | 04 映射、`recut/edit.py` 算子、屏6 检查器 |
| 不决后果 | 选 C 会让全部旧数据失效；选 A 会导致"预览与成片裁切不一致" |

---

## D5 · EP02 缺失如何回归

| 项 | 内容 |
|---|---|
| 问题 | 审计只有 EP01；没有第二集如何证明契约通用？ |
| 证据 | `audit/original/timeline/` 仅 `EP01`；`S0_TIMELINE.json` 只覆盖 EP01 |
| 选项 | A. 只测 EP01；B. 手工造 EP02；C. 用脚本生成合成 EP02（标注合成） |
| 建议 | **C**：`tests/fixtures/EP02_synthetic/`，字段覆盖 A01–A04/KFN/TRN/SUB/TXT/CARD，README 明示"合成，非真实项目" |
| 影响 | 测试基线、04 契约、屏1 导入 |
| 不决后果 | 只测 EP01 会把"字段假设"当事实，换项目即空轴 |

---

## D6 · LICENSE 与代码边界

| 项 | 内容 |
|---|---|
| 问题 | 原版仓库无 LICENSE；本应用用什么许可？可否复用原版代码？ |
| 证据 | 根目录无 `LICENSE`；`THIRD_PARTY.md` 仅登记 `vendor/crawl4ai`（Apache-2.0）；vendor 占 31 MB/932 文件 |
| 选项 | A. 闭源分发；B. MIT/Apache-2.0 开源；C. 源码可见但禁止商用 |
| 建议 | **A + 内部引用**：不复制原版代码；v4 只保留文档级契约；第三方组件逐个登记；Voicebox 二进制（GPL-3.0）不打包 |
| 影响 | 发布包、安装协议、Agent Skill 分发 |
| 不决后果 | 无许可即默认"保留所有权利"，对外分发有法律风险；vendor 整包会污染许可边界 |

---

## D7 · numpy / Pillow 依赖

| 项 | 内容 |
|---|---|
| 问题 | 原版用 numpy/Pillow（音频 RMS、BGM 特征、卡片渲染），但未声明依赖；v4 是否引入？ |
| 证据 | `audio_readback.py`、`sfx_bank.py`、`bgm_features.py`、`cast_register.py` 均 import；仓库无 `requirements.txt` |
| 选项 | A. 引入并锁定；B. 全部用 ffmpeg/标准库重写；C. 可选 extras（缺则降级） |
| 建议 | **B 为主，C 兜底**：RMS/响度用 `ffmpeg ebur128`，缩略图用 ffmpeg，卡片渲染交前端 Canvas；确需特征时用 C |
| 影响 | 打包体积、便携性、CI |
| 不决后果 | 直接 import 会让干净机器 `ModuleNotFoundError`（原版已复现） |

---

## D8 · `msvcrt` 平台绑定

| 项 | 内容 |
|---|---|
| 问题 | `ledger.py` 用 `msvcrt.locking` 做文件锁，Linux/CI 行为？ |
| 证据 | `scripts/ledger.py:33-35`（try/except import）、`:108-114`（`if msvcrt is None` 分支） |
| 选项 | A. 仅 Windows；B. 双实现（msvcrt + fcntl）；C. 去掉锁，靠单实例 |
| 建议 | **B**：`filelock_win()` / `filelock_posix()`，单实例保证 + 锁兜底；CI 强制跑写回并发用例 |
| 影响 | M4 ledger、写回测试、Linux 开发 |
| 不决后果 | 选 A 会让 Linux 下并发写回无保护；选 C 在多进程（Agent + 桌面）时丢更新 |

---

## D9 · 产品形态：Web 控制台还是桌面端【已裁】

| 项 | 内容 |
|---|---|
| 状态 | **已裁（2026-12-17，人裁）**：**桌面端为准** |
| 决定 | 产品形态 = 桌面端应用（pywebview 原生窗口 + 本地后端，默认不开浏览器）；Web 控制台保留为调试模式，`--browser` 仅调试回退 |
| 依据 | `98jinshanshan/manju-recut@76d34e4`：总纲升 v7.1、新增 §0.1；`SKILL.md` §0.1；S1 v1.5 待批注记 |
| 影响 | 00 §1/§7、05 图（桌面壳、8 屏）、06 图（launcher/pywebview/WebView2）；M6 前端不变 |
| 遗留 | S1 v1.4 正文 23 条未并卷，见 D11 |

---

## D10 · 控制台端口：17891 还是 17920【已裁】

| 项 | 内容 |
|---|---|
| 状态 | **已裁（2026-12-17，人裁）**：**默认 17920** |
| 决定 | 默认 `127.0.0.1:17920`；`--port` 可覆盖；冲突向后探测 `17921–17939`；**不得占用 Tela 17860/17890**；区间全占用 fail-fast |
| 依据 | `manju-recut@76d34e4`：总纲 §0.1、S1 BR-6/E3/槽位、S2/S3/README/start_all.bat 同步 |
| 历史 | 17891 为 S6 第十八轮「出 Tela 硬限带」终裁；历史裁决行不回改，生效口径以 BR-6 v7.1 为准 |
| 影响 | 00 §1/§7、06 图、任何写死 17920/17891 的文档 |

---

## D11 · S1 新增 R-UI-13 桌面端壳【pending】

| 项 | 内容 |
|---|---|
| 状态 | **pending（待人工批准并卷）** |
| 现状 | S1 需求 v1.4 仍是「Runner Web 控制台」23 条；仅在顶部记 v1.5 待批 |
| 建议 | 新增 **R-UI-13 桌面端壳**（单实例/窗口尺寸/关闭确认/WebView2 缺失回退/`--browser` 调试），验收写成可执行断言 |
| 依赖 | D9 已裁；S1 变更评审 |
| 不决后果 | 桌面壳无需求编号，S8-01 追溯会漏项；`assert_r4` 无法覆盖桌面行为 |

---

## 其他待裁（低优先，登记备查）

| # | 事项 | 现状 | 建议 |
|---|---|---|---|
| X1 | Tela 版本基线 | 审计快照为 `0.4.9`，规格写 `≥0.5.19` | 以实际安装版本为准，probe 只警告不阻断；版本矩阵待补 |
| X2 | 8 屏命名与屏↔节点归属 | S2 原文缺失，现为推断 | 与 S1 §29 / R-UI-03 原文核对后冻结 |
| X3 | `CARD_卡片轨.json` 的 `track` 字段写成 `FX_特效轨` | 真实数据缺陷 | v4 契约校验拒绝 track 重复；导入时改写并记 WARN |
| X4 | A04 未计入 `_master.event_counts` | 十轨计数不含 A04 | `derive.report.json` 显式列出"未计数文件"，UI 提示 |
| X5 | 屏6 是否兼作品库 | S1 说"屏6 拆作品库/治理台" | 屏6 保留时间轴 + 作品列表双栏，治理独立屏7 |
| X6 | 整轨 A02 的 `src` 为绝对路径 `G:\...` | EP01 数据含本机绝对路径 | 导入时转相对路径 + sha256，禁止回写绝对路径 |

---

## 变更流程

1. 提出：在本文追加条目（问题/证据/选项/建议）；
2. 裁决：产品 + 开发各一人签字，状态改「已定」；
3. 落地：同步改 `LOCAL_APP_SPEC.md` 与对应图（02/04/06），并补测试；
4. 回归：`python -m unittest discover -s tests -q` 全绿后才允许改冻结版本号。
