# S1 裁决与待裁清单（从分享会话还原）

> 原 `specs/manju-recut-ui/S1_节点裁决.md`（第 36 轮后 56,644B / 379 行）在用户本机，
> 本环境不可得。这里只依据分享页可见内容重建摘要；未出现在可见文本的条目一律标"未见原文"，
> 不代裁、不补写。

## 一、已裁生效（三裁）

| 编号 | 裁决 | 本目录落点 |
|---|---|---|
| Q-AUD-01 | **方案 B 混合**：BGM 走曲库 CLAP 检索 + 幕级段化；卡点走 CC0 采样事件驱动；重点氛围 SFX 以 HunyuanVideo-Foley 试点 | `bgm_match.py` + `sfx_place.py` |
| Q-AUD-02 | **A03 混合替换**：氛围床暂留但 ledger 标 `origin=source` 隔离，动作点/卡点全部新造 | 演示 `A03_sfx.json` 带 `origin: source` |
| Q-AUD-04 | **维持全剥离**：Tela 自生声不入介质；V2A 专项另开口 | `tela_bridge.py` 只碰队列 |

## 二、登记入 S8 的硬结论

1. **BGM 入点必带**：`s9_bgm` 有 `in_s`，`s9_compile` 兜底整曲通铺会丢入点；
2. 同类多轨 `_load_track` 单值取轨隐患 → 改列表遍历（工程侧）；
3. **R-AUD-01 导出读回检测** 新增为验收项（880/440Hz 特征频点分窗解码）；
4. 卡点公理：一切对齐以采纳素材**实测**时间为基础；同步点公式 + 六分类 + 稀疏化进 A04。

## 三、余量待裁（移交 S8-① 人闸）

| 编号 | 问题 | 本目录现状 |
|---|---|---|
| Q-AUD-03 | BGM 粒度：幕级 7 段确认或段内再细分 | 已按幕级实现（`granularity: act`） |
| Q-AUD-05 | `bgm_atlas` 34 类氛围标签 → 成片情绪集映射表 | `ACT_PROFILES` 为草案，标注待裁 |
| Q-AUD-06 | A04 是否入 manifest（新 CAT，涉 ledger 扩类） | 输出 `track: A04`，未写 ledger |
| Q-AUD-07 | 六类定义与稀疏阈值是否照草案 | `CLASS_RULES` 标注草案 |
| Q-AUD-08 | CC0 采样库具体库与许可登记方式 | `sfx_library.json` 占位索引 |
| Q-AUD-09 | `bgm_features` 离线预处理 | **已实现**（`tools/gen_bgm_features.py`） |

另：R-UI-01~11 只在摘要中出现（R-UI-11 = 双栏双段闸网格、R-UI-12 = 视觉体系、R-UI-13 = iframe 嵌合页）；
R-UI-01~10 逐条原文未见于可见文本。

## 四、本目录"不需要生图/生视频"的落地清单

| 序号 | 事项 | 状态 | 验证 |
|---|---|---|---|
| 1 | 时间轴只读聚合（屏 6 数据源） | ✅ | `tests/test_timeline.py` |
| 2 | 镜槽四态判据 | ✅ | 同上（四态各一例） |
| 3 | 落点解析与诚实留空 | ✅ | `UNRESOLVED_TIME` + 断言 |
| 4 | R-AUD-09 曲库离线特征 | ✅ | `tests/test_bgm_features.py` |
| 5 | 幕级入点建议 + 无音乐基线 | ✅ | `tests/test_bgm_match.py` |
| 6 | A02 v2 写入门 | ✅ | `tests/test_schema.py` |
| 7 | A04 卡点事件表 | ✅ | `tests/test_sfx_place.py` |
| 8 | Tela 队列降级桥 | ✅ | `tests/test_api.py` |
| 9 | 试听播放器（hook 预听） | ⬜ | 需前端播放与真实素材 |
| 10 | A03 原片裁床替换流水线 | ⬜ | 需 Q-AUD-02 处置细则 |
| 11 | V2A（HunyuanVideo-Foley）试点 | ⬜ | 需 GPU/权重，违反当前约束 |
| 12 | 写回（拖拽改段/段级重铺） | ⬜ | J-b/J-c，需人闸 + 并发锁 |

## 五、下一步建议（按优先级）

1. **P0 换真数据**：接真实 `timeline/*.json`（154 镜 / 240.8s），验证 C/F 系 target 的落点口径；
2. **P0 真曲库跑 R-AUD-09**：先 pilot 12 曲对拍 `bgm_features_pilot.json`，再上 1290 曲；
3. **P1 人闸试听**：top-3 + 基线的 12–20s hook 预听，通过后再考虑写回 A02；
4. **P1 补 A04 素材实测**：没有真实 `peak_offset_s`，峰值补偿只是形式正确；
5. **P2 Q-AUD-05 映射表**：34 类氛围标签 → 7 幕角色，agent 出草案、人裁；
6. **P2 写回 J-b/J-c**：等 S8-① 裁完 Q-AUD-03/06 再动。
