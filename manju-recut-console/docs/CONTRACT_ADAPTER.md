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

两边字段名不同。直接把十轨项目目录接到控制台时，`V01_cuts.json` 里没有 `unit_id`，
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

> 真实原版 V01 用 `events[]`，6 文件用 `units[]`；`_v01_units()` 两者都接受，写回按源文件
> 实际数组名写，不新增平行数组。

| 十轨字段 | 6 文件字段 | 说明 |
|---|---|---|
| `id` | `unit_id` | 必填；完全相同 |
| `lens` | `lens_id` | |
| `src` | `src` | |
| `src_t0` | `src_in_s` | 秒 |
| `src_dur` | `src_out_s` | `src_out_s = src_t0 + src_dur` |
| `t0` | `t0` | 成片时间，秒 |
| `dur` | `dur` | 成片时长，秒 |
| `speed` | `speed` | 可选；原版语义 `speed = dur / src_dur`，即 `src_dur = dur / speed` |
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

`validate_v01` 的不变式扩展为：`src_out_s - src_in_s == dur / speed`，`speed` 缺省为 1，
因此旧的 1x 数据行为完全不变。合成同构 EP01 样本的 187 条 V01 均满足该式（V001：0.506 ≈ 0.527 / 1.0425）。

### 2.2 KFN（属性关键帧 vs 三种预设）

6 文件只接受三种预设：`push_in / shake / hold`。十轨属性关键帧按以下**明确规则**映射：

| 源属性 | 判定 | 6 文件 kind |
|---|---|---|
| `kind/type/preset = push_in/shake/hold` | 显式预设 | 同名 |
| `attr=scale`（或 `zoom` / `scale_x` / `scale_y`），`to > from` | 放大 | `push_in` |
| 同上，`to == from` | 不变 | `hold` |
| `attr=rotation/rotate/shake/translate/x/y/position/offset` | 位移/旋转 | `shake` |
| `attr=hold/freeze/none` | 保持 | `hold` |
| `prop=crop.zoom` / `*.zoom` / `*.scale`，`keys[].v` 上升 | 放大 | `push_in` |
| `prop=screen.shake` / `*.shake` | 抖动 | `shake` |
| `prop=overlay.x` / `overlay.y` | 位置运动 | `shake`（若 keys 值不变则 `hold`） |
| `prop=alpha`（opacity 淡入淡出） | 三种预设无法表达 | 不映射，进 `_unmapped` + warning |

属性关键帧的 `attr/from/to/ease`、`prop/keys` 原样放进条目的 `_unknown`；写回时保留原属性，
并额外写 `preset = kind`，供能读预设的引擎使用。本层**不会**替用户编造 `from/to` 曲线。

### 2.3 TRN（type vs kind）

| 十轨 | 6 文件 |
|---|---|
| `id` | `event_id` |
| `type` | `kind` |
| `at / target / t / offset_s / dur` | 同名（秒） |

取值映射：`crossfade / cross_fade / dissolve → dissolve`，`none / hard_cut / fast_switch → cut`，
`fade_in / fade_out / black / dip_to_black → fade`。未知 `type` 不猜，整条进 `_unmapped` + warning。
原版 `hard_cut/fast_switch` 常带 1 帧 `dur`（EP01 为 0.033s）；6 文件 cut 需要 `dur=0`，原始值存
`_unknown._source_dur`，写回时还原。

写回时输出 `type`（不是 `kind`），保持十轨源文件命名。

### 2.4 FX / FLT / CARD

`id → event_id`，`type → kind`，`t/t0/offset_s/dur` 同名（秒）；`card/text/name` 原样保留，
其余字段进 `_unknown`。真实 `FX_特效轨` 没有事件级 `type`，但带 `png/window`，适配层补
`kind="card"`；`t0` 直接映射（不再只靠 `at` 反解）。写回输出 `type`。

原版 `CARD_卡片轨` 与 `FX_特效轨` 是同一套 overlay 卡片：
- 只有 CARD 没有 FX → CARD 作为 FX 别名接入；
- 两者都有且内容相同 → 只按 FX 接入，不重复；
- 两者都有但内容不同 → `DUPLICATE_TRACK` warning，按 FX 接入，CARD 源文件保留不写回。

`TXT_花字标题` 目前没有 6 文件落点：0 条事件时静默通过；非空时 `UNSUPPORTED_TRACK` warning，
不映射、不伪造、源文件保留。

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
  `in_s/dur` 都在时按 `out_s = in_s + dur` 唯一推出；`volume → gain`（写回仍输出 `volume`）；
  `t0/dur/fade_*/hard_cut/track_key/continuity` 同名字段。合成样本的 A02 是整轨 BGM，
  只有 `src/t0/dur/volume/role/duck`，**没有 `in_s/out_s`**；适配层不猜源入点，保留缺失并由
  时间轴 `BGM_NO_IN_POINT` warning 提示。
- A03：`id → event_id`，`type → kind`，`at/target/t/t0/offset_s/dur` 同名字段，
  `origin/src/sfx_id/class/gain` 原样保留；真实 `src_t/rms_db` 进 `_unknown`。
- A04：`id → event_id`，`type → kind`，`sfx → sfx_id`（写回仍输出 `sfx`），
  `visual_t/onset_t` 秒，其余同名字段；真实 `event_ref/src_event/snapped/why` 进 `_unknown`。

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

| 轨 | 候选路径（真实原版名在前） |
|---|---|
| V01 | `timeline/V01_视频轨.json`、`V01_视频轨.json`、`timeline/V01_cuts.json`、`timeline/V01.json`、`V01_cuts.json` |
| B4 | `timeline/B4_events.json`、`B4_events.json` |
| KFN | `timeline/KFN_关键帧轨.json`、`KFN_关键帧轨.json`、`timeline/KFN.json`、`KFN.json` |
| TRN | `timeline/TRN_转场轨.json`、`TRN_转场轨.json`、`timeline/TRN.json`、`TRN.json` |
| FX | `timeline/FX_特效轨.json`、`FX_特效轨.json`、`timeline/FX.json`、`FX.json` |
| CARD | `timeline/CARD_卡片轨.json`、`CARD_卡片轨.json`（FX 别名） |
| FLT | `timeline/FLT_滤镜轨.json`、`FLT_滤镜轨.json`、`timeline/FLT.json`、`FLT.json` |
| A01 | `timeline/A01_旁白轨.json`、`A01_旁白轨.json`、`timeline/A01_narration.json` |
| A02 | `timeline/A02_BGM.json`、`A02_BGM.json`、`timeline/A02_bgm.json` |
| A03 | `timeline/A03_SFX.json`、`A03_SFX.json`、`timeline/A03_sfx.json` |
| A04 | `timeline/A04_BEAT.json`、`A04_BEAT.json`、`timeline/A04_beat_sfx.json` |
| SUB | `timeline/SUB_字幕轨.json`、`SUB_字幕轨.json`、`timeline/SUB_subtitles.json` |
| TXT | `timeline/TXT_花字标题.json`、`TXT_花字标题.json`（无 6 文件落点） |
| 元信息 | `project.json`；缺失时回退 `_master.json`（fps/total_dur/canvas） |

契约模式自动判定：V01 单位里出现 `unit_id/src_in_s` → `six`；出现 `id/src_t0/src_dur` 且没有
`unit_id` → `ten`。两种模式都走 `to_six_files`；`six` 模式原样返回，不做二次改名。

## 5. 错误码与 warnings

| code | 级别 | 触发 | 行为 |
|---|---|---|---|
| `RECUT-3005` | error | V01 文件缺失，或 `units/events` 为空，或没有任何一条可映射剪段 | `to_six_files(strict=True)` 抛 `ContractError`；`strict=False` 返回 `{ok:false, code}`；时间轴额外写 `RECUT-3005` warning，不静默空轴 |
| `RECUT-3006` | error | 源目录不存在 / 不是十轨时要求反向投影 | `ContractError`，不写盘 |
| `E_REVISION` | error（409） | 写回时 `expected_revision` 与当前源文件摘要不一致 | 拒绝写回，返回当前 `revision` |
| `MISSING_FILE` | warning | 可选的 A01–A04 / B4 文件缺失 | 该轨不派生，`warnings[]` + `missing[]` 列出，不伪造空事件 |
| `PROJECT_META_MISSING` | warning | `project.json` 与 `_master.json` 都缺 | fps 按 24，时长按 V01 推导 |
| `TIME_UNIT_UNKNOWN` | warning | `time_unit` 不在支持表 | 按秒处理，并明确告警 |
| `TRACK_ALIAS` | warning | 只有 CARD、没有 FX | CARD 作为 FX 别名接入 |
| `DUPLICATE_TRACK` | warning | CARD 与 FX 内容不同 | 按 FX 接入，CARD 源文件保留，不静默二选一 |
| `UNSUPPORTED_TRACK` | warning | TXT 有事件 | 6 文件无落点，不映射、不伪造 |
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

- `edit.apply_command` 已 speed-aware：`trim/split/move/ripple_delete/remove_range` 全部按成片
  时间轴计算，源时间用 `src_in_s + (t - t0) * speed`，并保持 `src_out_s - src_in_s ≈ dur / speed`；
- `speed` 原样保留，不归一；合成同构 EP01 样本的 187 条 V01（1.03–1.3116）可直接编辑；
- 亚帧剪段（`V045=0.027s`、`V111=0.029s`）不吸附、不报错，保留精确秒并标
  `needs_review` / `SUBFRAME_NEEDS_REVIEW`；
- 读取、时间轴聚合、`restore` 校验同样支持 `speed` 不变式；`E_SPEED_UNSUPPORTED` 已移除。

## 7. 十轨项目接入

```bash
# 合成同构样本（由生成器确定性重建）
python3 -m recut.derive inspect tests/fixtures/demo_EP01

# 只读诊断：模式/文件/轨道计数/缺失
python3 -m recut.derive inspect "<十轨项目目录>"

# 派生 6 文件到独立目录（源目录只读）
python3 -m recut.derive derive "<十轨项目目录>" --out /tmp/six

# 6 文件反向投影（纯计算，打印十轨 JSON）
python3 -m recut.derive project /tmp/six

# 把 6 文件写回十轨源目录（revision + .bak + 原子写）
python3 -m recut.derive write "<十轨项目目录>" --out /tmp/six/docs.json --revision <rev>
```

控制台侧更简单：`RECUT_DATA_ROOT` 指向十轨项目父目录，项目目录名符合
`[A-Za-z0-9_-]` 即可在页面下拉框选中。V01 不再是空轴；`warnings[]` 会如实列出缺失文件。
十轨项目的 `state/<id>/_pipeline_state.json` 与 `ids/<id>/ledger.json` 由
`derive.find_sidecar()` 自动发现（项目根、`state/<id>`、`../state/<id>`、`ids/<id>` 等），
只读，不写。

## 8. 合成同构样例验证

样例由 `tools/make_desensitized_fixtures.py` 确定性生成，固化为 `tests/fixtures/demo_EP01/`。
13 个十轨 JSON（V01/A01-A04/CARD/KFN/FX/TRN/FLT/SUB/TXT/_master）与合成
`state/EP01/_pipeline_state.json`、`ids/EP01/ledger.json` 保留原审计样例的结构与计数，
但项目名、角色名、台词、字幕与本机路径全部替换为 `DEMO_*` / `SPK_01` / `[line nnn]` /
`[subtitle nnn]` / `demo/...`。

| 轨 | 事件数 | 映射结果 | 进入 `_unknown` / `_unmapped` | 字段缺失 |
|---|---:|---|---|---|
| V01 | 187（154 镜） | ✅ 187/187 | `jitter`、`trimmed` | 无（`speed` 全部保留） |
| A01 | 136 | ✅ 136/136 | `src`、`sentence_idx`、`kind`、`speaker` | 无（voice/rate/words 合成样本没有） |
| A02 | 1 | ✅ 1/1 | `role`、`duck` | **`in_s/out_s` 合成样本没有**，不猜 |
| A03 | 30 | ✅ 30/30 | — | 无（`origin/src/sfx_id/class/gain` 均映射） |
| A04 | 14 | ✅ 14/14 | `event_ref`、`snapped`、`why` | 无 |
| CARD | 2 | ✅ 2/2（与 FX 同源） | `png`、`anchor`、`w_ratio`、`window` | 无 |
| KFN | 60 | ⚠️ 58/60 | 58 条 `prop/keys` 全进 `_unknown`；2 条 `alpha` 进 `_unmapped` | `alpha` 无三种预设对应 |
| FX | 2 | ✅ 2/2 | `png`、`anchor`、`w_ratio`、`window` | 无（补 `kind=card`、`t0`） |
| TRN | 21 | ✅ 21/21 | cut 原 `dur` 存 `_source_dur` | 无 |
| FLT | 0 | ✅（空轨） | — | — |
| SUB | 136 | ✅ 136/136 | `kind` | 无 |
| TXT | 0 | ✅（空轨，无落点） | 非空才会 `UNSUPPORTED_TRACK` | 6 文件契约暂无 TXT 落点 |
| _master | — | ✅ 元信息回退 | 作为 `project.json` 缺失时的 fps/时长来源 | 无 |

汇总：

- **V01 空轴消失**：`timeline.build_timeline("EP01")` 得到 `counts.v01=187`、`slots_total=154`；
  `contract.mode=ten`、`has_sub=true`、`missing=[]`。
- **十轨通过率**：事件级映射为 V01 187 + A01 136 + A02 1 + A03 30 + A04 14 + KFN 58 +
  FX 2 + TRN 21 + SUB 136 = 585；未映射 2 条 KFN alpha，
  **通过率 585/587 ≈ 99.66%**，按事件数；空轨 FLT/TXT 不计失败。CARD 与 FX 同源，不重复计数。
- **speed**：187 条 V01 全部保留 `speed`；`dur ≈ (src_out-src_in) × speed`，即
  `src_out-src_in ≈ dur/speed`（V001：0.506 vs 0.527/1.0425=0.5055）。
- **crop**：合成样本 13 个 JSON 中没有 `crop` 字段；适配层只在源出现时原样保留，因此
  **crop 通过“可选字段不破坏”验证，但没有正样本**。
- **写回**：V01 只改白名单字段，`events[]` 不被替换成 `units[]`；`jitter/trimmed` 保留；
  `.bak` 生成；state/ledger sha256 前后不变。
- **B4 写回**：`KFN_关键帧轨.json` 写回仍保持 `events[]`，60 条全保留，`alpha` 未丢；
  `TRN_转场轨.json` 的 `cut` 写回恢复 `dur=0.033`。
- **时间轴告警**：`UNMAPPED_EVENT`（K002/K004 alpha）+ `BGM_NO_IN_POINT`（A02 无源入点）；
  没有 `RECUT-3005`。

## 9. 审计清单形状（MISSING_MANIFEST / PUSH_REPORT）

`tests/fixtures/demo_EP01/MISSING_MANIFEST.md` 与 `PUSH_REPORT.md` 由生成器确定性产出，
保留原审计报告的**可解析形状**，但内容全部是合成占位，不代表任何真实项目结论：

- 主表 20 项口径：12 FOUND / 3 PARTIAL / 4 MISSING / 1「有意未推」；
- 次表 7 项：3 FOUND / 2 PARTIAL / 2 MISSING；
- `PUSH_REPORT.md` 保留 5 项人裁编号。

对适配层的含义：

- 十轨 schema 仍应优先用 `FIELD_MAP` + 合成样本 + `tests/test_derive_contract.py` 做验收，
  不需要再写一份手写文档。
- 合成样本只用标准库 JSON，不引入 numpy/Pillow，也不依赖 Windows 专用模块；
  真实项目重建后的引擎侧依赖仍需单独验证。
- 换项目前必须重跑 `inspect`，重点看文件名、KFN `prop` 枚举、A02 字段、CARD/TXT 是否存在。

## 10. 已知缺口（刻意不做）

1. **KFN 属性曲线不做数值反演**：`kind` 改成 `shake` 时不会自动生成 `from/to` 曲线，只写
   `preset` 并保留原属性；需要引擎侧按 preset 解释，或人工补曲线。
2. **2 条 KFN `alpha` 无落点**：合成同构 EP01 样本的 K002/K004 是 opacity 淡入淡出，三种预设没有
   对应项，进 `_unmapped`，写回保留原事件。
3. **`speed` 语义已接入编辑**：`trim/split/move/ripple_delete/remove_range` 按
   `src_t = src_in_s + (t - t0) * speed` 换算，并保持 `src_out_s - src_in_s ≈ dur / speed`；
   `speed` 原样保留、不归一。`E_SPEED_UNSUPPORTED` 已移除。
4. **亚帧剪段已放行**：合成 V045=0.027s、V111=0.029s 不再触发 `E_BAD_DOC`；编辑保留精确秒，
   打 `needs_review` + `SUBFRAME_NEEDS_REVIEW`，写回不吸附到 1 帧。是否需要成片阶段吸附/补帧
   仍属引擎侧决策，适配层不擅自改真实时长。
5. **A02 缺源入点**：合成样本的 A02 是整轨 BGM，没有 `in_s/out_s`；时间轴给
   `BGM_NO_IN_POINT`，适配层不猜 0。
6. **A03 不在 5 文件编辑白名单**：`A03_sfx.json` 会被派生/读取，但不参与
   `POST /api/timeline/apply` 的写回（保持现有 edit 内核行为）。
7. **SUB 只读**：新增文件会出现在时间轴 `sub` 轨，但当前没有字幕编辑算子。
8. **TXT 无 6 文件落点**：合成样本 TXT 为空；非空时只告警 + 保留源文件。
9. **crop 无正样本**：合成样本 13 个 JSON 没有 crop；只验证了可选字段不破坏，未验证真实裁剪。
10. **单位不猜**：只有 `project.json.time_unit` 显式声明时才换算；`_master.json` 不声明单位，
    合成样本按秒。

## 11. 测试证据

`tests/test_derive_contract.py`（21 条，全部基于 `tests/fixtures/demo_EP01/`）：

- 合成 V01 187 条 / 154 镜字段、speed 不变式、`_unknown`；
- 合成 A01/A02/A03/A04/CARD/KFN/FX/TRN/FLT/SUB/TXT 逐轨计数与字段；
- KFN `prop+keys` 映射（crop.zoom→push_in、screen.shake/overlay.x→shake、alpha→`_unmapped`）；
- TRN `hard_cut/fast_switch→cut` 且 `_source_dur=0.033`；
- 缺 A03 → `MISSING_FILE` warning，不生成假事件；
- 空 V01 → `RECUT-3005`；
- 合成 6↔十往返幂等；
- 只读派生 mtime 不变；
- 合成 V01/B4 写回白名单、`.bak`、revision 闸门、state/ledger sha256 不变；
- 合成项目 `timeline.build_timeline()` V01 非空、154 槽、`sub` 轨；
- 编辑内核 speed-aware：1.3116 与 1.03 剪段的 trim/split/move/ripple/remove_range，
  `src_in` 按 `Δt*speed`、`src_out-src_in ≈ dur/speed`；
- 亚帧 V045/V111：trim/split/remove_range 保留精确秒、`needs_review`、不吸附 1/30s；
- speed 编辑写回：`.bak`/revision/白名单、`jitter/trimmed` 保留、state/ledger sha256 不变、
  再派生幂等；no-op 不写盘；
- 合成审计样本形状：13 JSON / 187 cuts / 154 lens / B3.shots=154 / ledger 537 行 /
  PUSH_REPORT 5 项人裁。
