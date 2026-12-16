# 十轨 ↔ 6 文件契约适配层（CONTRACT_ADAPTER）

> 实现：`recut/derive.py`；接入点：`recut/timeline.py`（只读聚合）、`recut/edit.py`（写回内核）。
> 本文是映射表与错误码的规范。代码与本文不一致时，以 `tests/test_derive_contract.py` 为准并修文档。

## 0. 为什么需要这一层

原版漫剧项目是**十轨**结构，V01 剪段字段为：

```
{id, lens, src, src_t0, src_dur, dur, t0, speed, jitter, trimmed}
```

本控制台的 6 文件契约是：

```
{unit_id, lens_id, src, src_in_s, src_out_s, t0, dur}
```

两边字段名不同。直接把真实项目目录接到控制台时，`V01_cuts.json` 里没有 `unit_id`，
`_units_by_id()` 得到空字典，时间轴会**静默空轴**——页面不报错，只是什么都没有。
本层把"字段名不同"变成显式契约：能映射的映射，不能映射的留 `_unknown` / `_unmapped`，
空轴返回 `RECUT-3005`，缺文件进 `warnings[]`。

## 1. 十轨与 6 文件的对应

| # | 十轨逻辑名 | 6 文件落点 |
|---|---|---|
| 1 | V01 剪段 | `timeline/V01_cuts.json` |
| 2 | KFN 关键帧 | `timeline/B4_events.json` → `kfn[]` |
| 3 | TRN 转场 | `timeline/B4_events.json` → `trn[]` |
| 4 | FX 卡片 | `timeline/B4_events.json` → `fx[]` |
| 5 | FLT 滤镜 | `timeline/B4_events.json` → `flt[]` |
| 6 | A01 旁白 | `timeline/A01_narration.json` |
| 7 | A02 BGM | `timeline/A02_bgm.json` |
| 8 | A03 SFX | `timeline/A03_sfx.json` |
| 9 | A04 卡点 | `timeline/A04_beat_sfx.json` |
| 10 | SUB 字幕 | `timeline/SUB_subtitles.json`（新增，可选） |

## 2. 字段映射表

机器可读版本是 `recut/derive.py::FIELD_MAP`（别名 `MAPPING_TABLE`）。

### 2.1 V01

| 十轨字段 | 6 文件字段 | 说明 |
|---|---|---|
| `id` | `unit_id` | 必填；完全相同 |
| `lens` | `lens_id` | |
| `src` | `src` | |
| `src_t0` | `src_in_s` | 秒 |
| `src_dur` | `src_out_s` | `src_out_s = src_t0 + src_dur` |
| `t0` | `t0` | 成片时间，秒 |
| `dur` | `dur` | 成片时长，秒 |
| `speed` | `speed` | 可选，原样保留；`speed != 1` 时 `src_dur = dur × speed` |
| `crop` | `crop` | 可选，原样保留 |
| `jitter` | `_unknown.jitter` | 6 文件没有对应字段，写回时还原 |
| `trimmed` | `_unknown.trimmed` | 同上 |

反向（6 → 十轨）：

```
id       = unit_id
lens     = lens_id
src_t0   = src_in_s
src_dur  = src_out_s - src_in_s
dur      = dur
t0       = t0
speed/crop 若 6 文件里有则原样带回
_unknown 中的 jitter/trimmed/自定义字段原样合入
```

`validate_v01` 的不变式扩展为：`src_out_s - src_in_s == dur × speed`，`speed` 缺省为 1，
因此旧的 1x 数据行为完全不变。

### 2.2 KFN（属性关键帧 vs 三种预设）

6 文件只接受三种预设：`push_in / shake / hold`。十轨属性关键帧按以下**明确规则**映射：

| 源属性 | 判定 | 6 文件 kind |
|---|---|---|
| `kind/type/preset = push_in/shake/hold` | 显式预设 | 同名 |
| `attr=scale`（或 `zoom` / `scale_x` / `scale_y`），`to > from` | 放大 | `push_in` |
| 同上，`to == from` | 不变 | `hold` |
| `attr=rotation/rotate/shake/translate/x/y/position/offset` | 位移/旋转 | `shake` |
| `attr=hold/freeze/none` | 保持 | `hold` |
| 其它属性（如 `opacity`）或 `to/from` 缺失 | **无法判定** | 不映射，进 `_unmapped` + warning |

属性关键帧的 `attr/from/to/ease` 原样放进条目的 `_unknown`；写回时保留原属性，并额外写
`preset = kind`，供能读预设的引擎使用。本层**不会**替用户编造 `from/to` 曲线。

### 2.3 TRN（type vs kind）

| 十轨 | 6 文件 |
|---|---|
| `id` | `event_id` |
| `type` | `kind` |
| `at / target / t / offset_s / dur` | 同名（秒） |

取值映射：`crossfade / cross_fade / dissolve → dissolve`，`none / hard_cut → cut`，
`fade_in / fade_out / black / dip_to_black → fade`。未知 `type` 不猜，整条进 `_unmapped` + warning。

写回时输出 `type`（不是 `kind`），保持十轨源文件命名。

### 2.4 FX / FLT

`id → event_id`，`type → kind`，`at/target/t/offset_s/dur` 同名字段；`card/text/name` 原样保留，
其余字段进 `_unknown`。写回输出 `type`。

### 2.5 A01（新增可选 voice_id / rate / words[]）

| 十轨 | 6 文件 |
|---|---|
| `id` | `event_id` |
| `offset` | `offset_s` |
| `at / target / t / t0 / dur / text` | 同名（秒） |
| `voice / voice_id` | `voice_id`（事件级，可选） |
| `rate` | `rate`（事件级，可选） |
| `words[]` | `words[]`（可选，词级 `t0/t1/start/end` 统一秒） |

文档级 `voice_id` / `rate` 原样保留在 A01 文档顶层；`words` 不改写词表内容，只统一时间单位。

### 2.6 A02 / A03 / A04

- A02：`id → event_id`；`src_in_s/src_t0 → in_s`，`src_out_s → out_s`；缺 `out_s` 且
  `in_s/dur` 都在时按 `out_s = in_s + dur` 唯一推出；`t0/dur/gain/fade_*/hard_cut/track_key/
  continuity` 同名字段。
- A03：`id → event_id`，`type → kind`，`at/target/t/t0/offset_s/dur` 同名字段，
  `origin/src/sfx_id/class/gain` 原样保留。
- A04：`id → event_id`，`type → kind`，`visual_t/onset_t` 秒，其余同名字段。

### 2.7 SUB（新增可选文件）

```json
{
  "track": "SUB",
  "events": [
    {"event_id": "SUB001", "t0": 0.5, "dur": 1.5, "text": "字幕", "speaker": "旁白",
     "words": [{"w": "字", "t0": 0.5, "t1": 0.7}]}
  ]
}
```

十轨映射：`id/sub_id → event_id`，`start/start_s/t → t0`，`end → dur = end - start`（可唯一推出时），
`text/content → text`，`speaker`、`words` 原样保留。写回输出 `start`。

## 3. 时间单位

- 6 文件一律**秒（float）**。
- 源项目 `project.json` 若显式声明 `time_unit`，支持 `s/sec/seconds`、`ms/milliseconds`、
  `frame/frames/fps`（按 `fps` 换算）。
- 未声明时按 `s` 处理；**不会**根据数值大小猜单位。
- 写回投影使用源项目声明的单位，保证往返后源文件单位不变。
- `speed` 是倍率，不参与时间单位换算；`gain/rate` 也不是时间字段。

## 4. 源目录布局探测

按以下顺序找文件（找到第一个即用；单轨文件优先于 B4 合订本）：

| 轨 | 候选路径 |
|---|---|
| V01 | `timeline/V01_cuts.json`、`timeline/V01.json`、`V01_cuts.json`、`V01.json` |
| B4 | `timeline/B4_events.json`、`B4_events.json` |
| KFN | `timeline/KFN.json`、`timeline/KFN_keyframes.json`、`KFN.json` |
| TRN | `timeline/TRN.json`、`timeline/TRN_transitions.json`、`TRN.json` |
| FX | `timeline/FX.json`、`timeline/FX_cards.json`、`FX.json` |
| FLT | `timeline/FLT.json`、`timeline/FLT_filters.json`、`FLT.json` |
| A01 | `timeline/A01_narration.json`、`timeline/A01.json`、`A01_narration.json` |
| A02 | `timeline/A02_bgm.json`、`timeline/A02.json`、`A02_bgm.json` |
| A03 | `timeline/A03_sfx.json`、`timeline/A03.json`、`A03_sfx.json` |
| A04 | `timeline/A04_beat_sfx.json`、`timeline/A04.json`、`A04_beat_sfx.json` |
| SUB | `timeline/SUB_subtitles.json`、`timeline/SUB.json`、`timeline/subtitles.json` |

契约模式自动判定：V01 单位里出现 `unit_id/src_in_s` → `six`；出现 `id/src_t0/src_dur` 且没有
`unit_id` → `ten`。两种模式都走 `to_six_files`；`six` 模式原样返回，不做二次改名。

## 5. 错误码与 warnings

| code | 级别 | 触发 | 行为 |
|---|---|---|---|
| `RECUT-3005` | error | V01 文件缺失，或 `units` 为空，或没有任何一条可映射剪段 | `to_six_files(strict=True)` 抛 `ContractError`；`strict=False` 返回 `{ok:false, code}`；时间轴额外写 `RECUT-3005` warning，不静默空轴 |
| `RECUT-3006` | error | 源目录不存在 / 不是十轨时要求反向投影 | `ContractError`，不写盘 |
| `E_REVISION` | error（409） | 写回时 `expected_revision` 与当前源文件摘要不一致 | 拒绝写回，返回当前 `revision` |
| `MISSING_FILE` | warning | 可选的 A01–A04 / B4 文件缺失 | 该轨不派生，`warnings[]` + `missing[]` 列出，不伪造空事件 |
| `PROJECT_META_MISSING` | warning | 缺 `project.json` | fps 按 24，时长按 V01 推导 |
| `TIME_UNIT_UNKNOWN` | warning | `time_unit` 不在支持表 | 按秒处理，并明确告警 |
| `UNMAPPED_UNIT` | warning | V01 单位缺 `id/src_t0/src_dur/dur/t0` | 原条目进 `_unmapped`，不猜 |
| `UNMAPPED_EVENT` | warning | 事件缺 id，或 KFN 属性无法判定，或 TRN type 未收录 | 原条目进 `_unmapped`，不猜 |

`_unknown` 是**条目级**原字段容器；`_unmapped` 是**文档级**整条容器。两者都会在 6 → 十轨投影时
原样带回，写回十轨源文件时也不会丢失。

## 6. 只读派生与写回投影

### 6.1 只读派生

```python
from recut import derive

result = derive.to_six_files("/path/to/real-project")
result["docs"][derive.V01]["units"]      # 6 文件视图（秒）
result["warnings"]                       # 缺文件 / 未映射 / 单位告警
```

- 只读：`to_six_files` / `to_ten_tracks` / `derive.inspect` 不写任何文件；
- 时间轴自动接入：`timeline.build_timeline()` 内部调用 `derive.load_view()`，十轨项目直接出
  非空 V01；返回体新增 `contract{mode,missing,files,has_sub}`；
- 编辑内核仍只看见 5 个可编辑 6 文件文档（`edit.load_docs` 过滤），行为不变。

### 6.2 写回投影

```python
rev = derive.revision_of_source(base)
derive.write_projection(base, six_docs, expected_revision=rev)
```

规则：

1. **只改白名单字段**（`derive.WRITE_WHITELIST`）：以源条目为基底，只覆盖映射字段；
   `jitter/trimmed/自定义字段`、B4 `beat_index`、文档顶层未知键全部保留；
2. **revision 闸门**：`expected_revision` 不匹配 → `E_REVISION`，不落盘；
3. **`.bak` + 原子写**：改写前写 `<file>.bak`，落盘走 `store.write_json_atomic`（临时文件 +
   `os.replace`）；
4. **不碰生成链**：`state.json`、`ledger.json`、`project.json`、`features/*` 永不写；
5. **不顺手规范化无关文件**：`edit.write_docs` 只把本次真正变化的文档交给投影。一次 V01
   编辑不会把 B4 的 `type → kind` / 属性 → preset 写回去。

### 6.3 编辑内核边界

- `edit.apply_command` 仍是原 1x 算子；遇到 `speed != 1` 的剪段返回
  `E_SPEED_UNSUPPORTED`（422），避免把源入点/出点算错；
- 读取、时间轴聚合、`restore` 校验不受影响（`validate_v01` 支持 `speed` 不变式）。

## 7. 真实项目接入

```bash
# 只读诊断：模式/文件/轨道计数/缺失
python3 -m recut.derive inspect "G:/WEB CRAWLER/<项目目录>"

# 派生 6 文件到独立目录（源目录只读）
python3 -m recut.derive derive "G:/WEB CRAWLER/<项目目录>" --out /tmp/six

# 6 文件反向投影（纯计算，打印十轨 JSON）
python3 -m recut.derive project /tmp/six

# 把 6 文件写回十轨源目录（revision + .bak + 原子写）
python3 -m recut.derive write "G:/WEB CRAWLER/<项目目录>" --out /tmp/six/docs.json --revision <rev>
```

控制台侧更简单：`RECUT_DATA_ROOT` 指向真实项目父目录，项目目录名符合
`[A-Za-z0-9_-]` 即可在页面下拉框选中。V01 不再是空轴；`warnings[]` 会如实列出缺失文件。

## 8. 已知缺口（刻意不做）

1. **KFN 属性曲线不做数值反演**：`kind` 改成 `shake` 时不会自动生成 `from/to` 曲线，只写
   `preset` 并保留原属性；需要引擎侧按 preset 解释，或人工补曲线。
2. **`speed != 1` 不可编辑**：只读派生、写回投影、时间轴聚合支持；现有编辑算子只支持 1x，
   遇到 speed 单位明确拒绝（`E_SPEED_UNSUPPORTED`），不做隐式归一。
3. **A03 不在 5 文件编辑白名单**：`A03_sfx.json` 会被派生/读取，但不参与 `POST /api/timeline/apply`
   的写回（保持现有 edit 内核行为）。
4. **SUB 只读**：新增文件会出现在时间轴 `sub` 轨，但当前没有字幕编辑算子。
5. **没有真实 154 镜项目样本**：仓库不含用户本机的真实片源数据，测试用合成十轨样本覆盖
   十轨字段、空轴、未知字段、往返、写回与目录接入；真实项目接入后仍需按
   `inspect` 的 `warnings[]` 逐条确认。
6. **单位不猜**：只有 `project.json.time_unit` 显式声明时才换算；没有声明一律按秒。

## 9. 测试证据

`tests/test_derive_contract.py`（16 条）：

- V01 字段映射 + `_unknown` 保留；
- V01/KFN/TRN/FX/FLT/A01/A02/A03/A04/SUB 十轨全覆盖；
- 缺可选文件 → `MISSING_FILE` warning，不生成假事件；
- 空 V01 / 缺 V01 → `RECUT-3005`；
- 6 ↔ 十往返幂等；
- 未知字段（`jitter/trimmed/project_flag`、未映射 KFN 属性）往返保留；
- 只读派生 mtime 不变；
- `ms → 秒 → ms` 单位归一；
- 写回只改白名单字段 + `.bak` + revision 闸门 + `state/ledger` 不变；
- 真实十轨目录接入后 `timeline.build_timeline()` V01 非空；
- `speed != 1` 派生成功、编辑明确拒绝。
