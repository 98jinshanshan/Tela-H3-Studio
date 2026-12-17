# 音轨方案（BGM 入点 + 卡点音效）

公式与阈值都能在 `recut/bgm_match.py`、`recut/sfx_place.py`、`recut/schema.py` 里逐条对上。

## 一、BGM：从"人耳找入点"到"机器算、人耳裁"

### 1. 入点算法（`bgm_match.match_track`）

输入：候选曲 `energy_curve`（4s 桶归一能量弧）、`section_bounds`、`beat_times`；
需求侧：幕级目标能量弧 `target_curve(act)`（项目显式 `energy_profile` 优先，否则取 `ACT_PROFILES` 角色默认值）。

1. **滑动相关**：窗长 = 幕时长，按 1 桶步进，`corr = 皮尔逊(window, target_resampled)`；
2. **高潮项**：曲内能量峰与幕内目标峰的时间差 ≤ 幕长 15% 时给分，
   `score = 0.85 × max(0, corr) + 0.15 × climax_term`；
3. **结构吸附**：`in_s` 就近吸附 `section_bounds`（±2s），否则最近拍点（±0.5s），否则原样保留；
4. **拍格锚定**：`first_beat = in_s 后第一个拍点`；成片任意时刻 `t` 的拍位 = `first_beat + (t − t0)` 映射回曲内拍点。

### 2. 候选协议

每幕 **top-3 + 1 条无音乐基线**，各带 `preview = in_s .. in_s+15s`。先保证每首曲各占一席，
再按分数补位；基线 `kind=silence_baseline, gain=0`，用于判"这段到底需不需要 BGM"。

### 3. 段间延续

- 同曲相邻幕：`in_s` 从上一段 `out_s` 顺推（`same_track_min_in_s`），不回退不重叠；
- 换曲只允许在幕界/TRN 转场点（`W_SWAP_OFF_BOUNDARY`）；
- 每段 `fade_out_s ≥ 1s`，硬切必须显式 `hard_cut=true`；
- 旁白密集幕优先低能量窗（v1 落在角色档位，未做逐句降权）。

### 4. 入点防丢三道门

| 门 | 位置 | 状态 |
|---|---|---|
| 写入门 | `schema.validate_a02_event`：`in_s/out_s` 必填、`dur` 一致、gain 域 | 已实现 + 测试 |
| 编译门 | `s9_bgm` 走 `atrim=start=in_s`；`s9_compile` 兜底仅"事件表缺失"时启用且标 `role=legacy` | 工程侧待改（根目录之外） |
| 读回门 | R-AUD-01：成片分窗解码验证选中段频段存在 | 未实现（需成片） |

### 5. A02 事件 v2 数据形状

```json
{
  "event_id": "EP01.S1.BGM-002",
  "src": "assets/bgm/bed_a.wav",
  "track_key": "bed_a",
  "in_s": 51.18, "out_s": 78.50,
  "t0": 27.40, "dur": 27.32,
  "gain": 0.30,
  "duck": {"target": "A01", "depth_db": -10},
  "fade_in_s": 0.8, "fade_out_s": 1.5,
  "beat_ref": {"track_key": "bed_a", "first_beat": 51.30, "tempo_bpm": 100.0},
  "continuity": "inherit"
}
```

演示数据 `EP01.A02-003` **故意缺 `in_s/out_s`**，用来验证写入门确实会拒：
`/api/schema/a02` 返回 `ok=false` 与 3 个 error。

## 二、卡点音效 A04（`sfx_place.place`）

### 1. 六类映射（Q-AUD-06 草案）

| 类 | 画面事件源 | 同类最小间隔 | 默认增益 |
|---|---|---|---|
| impact | KFN `shake` / `push_in` | 0.4s | 0.55 |
| whoosh | TRN（任何转场） | 1.0s | 0.35 |
| card | FX 卡片 | 0.6s | 0.4 |
| stinger | KFN `hold` | 0.5s | 0.5 |
| ambience | 空镜/环境（预留） | 2.0s | 0.25 |
| silence | 明写留白（预留，不发声） | — | 0 |

映射不上的事件直接跳过，不硬凑声音。

### 2. 放置公式

```
onset = visual_t − peak_offset_s            # 感知峰值补偿：峰值而非文件起点对齐
若最近拍点 |visual_t − beat| ≤ 120ms:
    onset = beat − peak_offset_s            # 峰值对拍，而不是起点对拍
否则 route=free，|偏差| ≤ 250ms 时进 needs_review
```

`peak_offset_s` 来自素材特征（对应会话里的 `sfx_features.json`：
`transient_start_s / peak_offset_s / class / material`）。素材起点取 `transient_start_s`。

### 3. 稀疏化

同类最小间隔 + 每秒上限 `MAX_EVENTS_PER_SECOND = 3`。超限进 `suppressed` 并写明原因，不静默丢弃。

### 4. 输出形状（A04_BEAT.json）

```json
{
  "track": "A04", "type": "beat_sfx", "route": "mixed",
  "beat_grid": {"track_key": "bed_a", "first_beat": 0.0, "tempo_bpm": 100.0, "beat_count": 110},
  "events": [
    {"event_id": "DEMO.A04-007", "class": "impact", "route": "beat",
     "src_event": "KFN-005", "visual_t": 18.0, "onset_t": 18.0, "peak_comp_s": 0.05,
     "beat_pos": {"t": 18.0, "delta_ms": 0.0}, "sfx_id": "SFX-IMP-01",
     "in_s": 0.02, "gain": 0.55, "needs_review": false}
  ],
  "suppressed": [], "needs_review": []
}
```

### 5. 可选字段（sfx-kit P0）

索引见 [SFX_KIT.md](SFX_KIT.md) 与 `docs/sfx_kit/sounds.index.json`（320 条 / 28 类，CC0-1.0，
pin `v1.0.0`）。后续把索引素材落到 A04 时，事件允许增加以下**可选只读元数据**：

| 字段 | 类型 | 含义 | 来源 |
|---|---|---|---|
| `source_id` | string | sfx-kit 条目 `id` | 索引 `entries[].id` |
| `sync_at` | number（秒） | 素材内应对齐画面时刻的命中点 | 索引 `entries[].sync.at` |
| `under_vo_db` | number（dB） | A01 旁白覆盖时的下压量，通常为负 | 索引 `entries[].under_voiceover_db` |
| `sha256` | string | 使用的 WAV 内容哈希，用于校验 | 索引 `entries[].sha256` |

落点公式为 `onset_t = 画面时刻 − sync_at`；若使用了变速 `r`，则按
`sync_at / r` 复算后再对齐。`fits_seconds` 只用于候选过滤，`level.lufs` 只用于增益对齐，
二者不写入事件字段。

> **P1a 边界**：以上字段目前只在本文件与索引中定义，`recut/sfx_place.py`、写入协议、混音器
> 均未改；屏 5 已提供只读音效库选择器/试听，但选中条目不会写回 A04。P1a 不新增 WAV 入库。

## 三、特征字段（R-AUD-09，`bgm_features.json`）

| 字段 | 含义 | 备注 |
|---|---|---|
| `energy_curve` | 4s 桶归一能量弧（0–1） | 入点滑窗的相关对象 |
| `tempo_bpm` | 自相关测速 | 乘 120 BPM 中心的对数高斯权重，压倍频歧义 |
| `beat_times` | 拍点序列（秒） | 相位搜索取能量和最大的 offset |
| `section_bounds` | 结构边界（首尾必含） | 桶间能量突变峰的局部极大 + 最小间隔去抖 |
| `duration_s` / `sha1` / `sample_rate` | 溯源 | 换曲库时可核对 |

预处理一次性、零 GPU、纯本地：1290 曲跑完后，选曲与入点计算不再碰生成链。
