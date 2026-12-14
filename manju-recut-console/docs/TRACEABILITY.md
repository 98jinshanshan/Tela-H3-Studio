# 全局需求追溯矩阵（S8-01）

**判据**：需求全集里每一条都必须落到「代码文件 + 锁定它的测试」，或落到「有裁决依据的延后 / 待裁」。
阈值 **100%**，由 `tools/s8_audit.py` 确定性重算，不采信本文件的自我声明。

**需求全集来源**：`docs/S1_DECISIONS.md`（编号 `Q-AUD-*` / `R-AUD-*` / `R-UI-*`）与其中「§四 落地清单」12 条（记为 `I-01`…`I-12`），共 27 条。
检测器会重算这两个集合；本表多一行或少一行都判 fail。

**状态口径**（只允许三种）：

| 状态 | 含义 | 检测器要求 |
|---|---|---|
| `implemented` | 已实现 | 落点文件必须真实存在，且至少绑定一个真实存在的测试方法 |
| `deferred` | 有明确裁决/范围外的延后 | 必须写明依据（引用裁决编号或范围说明） |
| `blocked` | 落在 S8 内但缺实现或缺人裁 | 必须写明缺口与上游动作，并进「需要人裁定的事项」 |

> `blocked` 不等于通过：它只表示「追溯到了，不是无人认领的孤儿需求」。功能缺口本身在
> `docs/DEFECT_BACKFLOW.md` 与每轮 S8 报告的「需要人裁定的事项」里单列。

| 需求ID | 来源 | 落点 | 测试 | 证据 | 状态 |
|---|---|---|---|---|---|
| Q-AUD-01 | S1 §一 | `recut/bgm_match.py`, `recut/sfx_place.py` | `tests/test_bgm_match.py::test_proposal_shape_and_bounds`, `tests/test_sfx_place.py::test_class_mapping` | 方案 B 两翼都有实现与断言：幕级滑窗建议 + 六类卡点 | implemented |
| Q-AUD-02 | S1 §一 | `data/demo/timeline/A03_sfx.json` | - | 裁定已生效（A03 标 origin=source），但「混合替换流水线」未实现，见 S1 §四 第 10 项 ⬜，需处置细则 | blocked |
| Q-AUD-03 | S1 §三 | `recut/bgm_match.py` | `tests/test_bgm_match.py::test_project_level_act_order` | 输出 granularity=act，按幕序给建议，未做段内细分 | implemented |
| Q-AUD-04 | S1 §一 | `recut/tela_bridge.py` | `tests/test_api.py::test_tela_degrade_not_error` | 只碰队列三接口，不派发不占显存；Tela 不在时降级 | implemented |
| Q-AUD-05 | S1 §三 | `recut/bgm_match.py` | - | ACT_PROFILES 为草案，34 类氛围标签→7 幕映射表待裁 | deferred |
| Q-AUD-06 | S1 §三 | `recut/sfx_place.py` | - | 事件表输出 track=A04，未写 ledger；CAT 扩类涉审计口径待裁 | deferred |
| Q-AUD-07 | S1 §三 | `recut/sfx_place.py` | - | CLASS_RULES 六类定义与稀疏阈值为草案 | deferred |
| Q-AUD-08 | S1 §三 | `data/demo/sfx_library.json` | - | 采样库为占位索引，具体库与许可登记方式待裁 | deferred |
| Q-AUD-09 | S1 §三 | `tools/gen_bgm_features.py`, `recut/bgm_features.py` | `tests/test_bgm_features.py::test_demo_features_exist` | 离线特征可确定性重跑，产物已入库 | implemented |
| R-AUD-01 | S1 §二.3 | `recut/bgm_features.py` | - | 导出读回检测（880/440Hz 分窗解码）未实现，S1 把它登记为验收项后移交人闸 | blocked |
| R-AUD-09 | S1 §三 | `recut/bgm_features.py` | `tests/test_bgm_features.py::test_duration_and_bucket_count` | 能量弧 / 测速 / 拍点 / 结构边界四件产物 | implemented |
| R-UI-01 | S1 §三注 | - | - | 原文未见，仅在摘要里出现（R-UI-01~11 一并提及），无法还原细则，需人补原文 | blocked |
| R-UI-11 | S1 §三注 | - | - | 双栏双段闸网格属屏 3/4，本目录只做不需要生图/生视频部分 | deferred |
| R-UI-12 | S1 §三注 | - | - | 视觉体系与设计规范未建立，属 S8 登记缺口，见 DEFECT_BACKFLOW E-05 | blocked |
| R-UI-13 | S1 §三注 | - | - | iframe 嵌合页属屏 3/4，本目录范围外 | deferred |
| I-01 | S1 §四 | `recut/timeline.py` | `tests/test_timeline.py::test_read_only_mtime` | 时间轴只读聚合，读前后 mtime 不变 | implemented |
| I-02 | S1 §四 | `recut/timeline.py` | `tests/test_timeline.py::test_slot_counts_four_states` | 镜槽四态判据唯一入口 slot_state() | implemented |
| I-03 | S1 §四 | `recut/timeline.py` | `tests/test_timeline.py::test_event_time_resolution` | 解析不出时刻就不画格子，进 UNRESOLVED_TIME | implemented |
| I-04 | S1 §四 | `recut/bgm_features.py` | `tests/test_bgm_features.py::test_tempo_detected` | R-AUD-09 特征（抗倍频测速） | implemented |
| I-05 | S1 §四 | `recut/bgm_match.py` | `tests/test_bgm_match.py::test_baseline_present` | 幕级 top-3 + 无音乐基线 | implemented |
| I-06 | S1 §四 | `recut/schema.py` | `tests/test_schema.py::test_missing_in_point_is_error` | A02 v2 写入门：in_s/out_s 必填 | implemented |
| I-07 | S1 §四 | `recut/sfx_place.py` | `tests/test_sfx_place.py::test_beat_snap_within_tolerance` | A04 事件表：峰值补偿 + 拍位吸附 + 稀疏化 | implemented |
| I-08 | S1 §四 | `recut/tela_bridge.py` | `tests/test_api.py::test_tela_degrade_not_error` | Tela 队列降级桥（DEGRADE_PASS） | implemented |
| I-09 | S1 §四 | - | - | 试听播放器（hook 预听）未实现：需前端播放器与真实素材 | deferred |
| I-10 | S1 §四 | - | - | A03 原片裁床替换流水线未实现：需 Q-AUD-02 处置细则 | deferred |
| I-11 | S1 §四 | - | - | V2A（HunyuanVideo-Foley）试点未实现：需 GPU/权重 | deferred |
| I-12 | S1 §四 | - | - | 写回（拖拽改段/段级重铺）未实现：J-b/J-c 需人闸 + 并发锁 | deferred |

## 复验方式

```bash
python3 tools/s8_audit.py            # 退出码 0 才算 S8-01 过
python3 -m unittest tests.test_s8_audit -v
```

检测器对 `implemented` 行的检查是「文件存在 + 测试方法存在」，对 `deferred` / `blocked` 行检查
「依据非空」。因此本表无法靠改字过门：改状态会同时改掉检测器要核对的另一侧。
