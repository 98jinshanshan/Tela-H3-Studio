# 编辑协议（V01 剪辑轨 + A02/KFN/TRN 事件编辑）

> 适用范围：屏 6 时间轴的 `V01` 剪段、`A02` BGM 段、`KFN` 关键帧、`TRN` 转场可编辑；
> `FX / FLT / A01 / A04` 仍然只做**锚点迁移**（不接受字段编辑）；
> `slots` 永远是 V01 的派生视图，任何情况下不接受写入。
> 实现：`recut/edit.py`（算子 + 写回）、`console_server.py`（`POST /api/timeline/apply`）。
> 本文是代码的规范；两者不一致时以测试 `tests/test_edit.py`、`tests/test_edit_events.py` 为准并修文档。

## 0. 边界（硬约束）

| 约束 | 落地 |
|---|---|
| 不碰生成链 | 只写 `timeline/*.json`；`state.json`、`ledger.json`、`features/*` 读都只读、写一律拒绝 |
| 不碰 GPU | 全程纯 Python 计算 + 文件替换，无 ffmpeg/无解码 |
| 不做整份项目快照 undo | undo 仅在前端内存中保存**可编辑文档集**（5 个白名单文件）的快照；写回走 `restore` 命令并逐文件校验 |
| 读接口零写入 | `GET /api/timeline` 只读；`tests/test_api.py::test_get_routes_are_read_only` 继续成立 |

## 1. 时间模型

- 统一用**秒（float）**；`fps` 取 `project.json.fps`（demo = 24）。
- 帧量化：`quantize(t) = floor(t * fps + 0.5) / fps`（Py/JS 同一实现，避免银行家舍入差异）。
- 最小片段：普通剪段 `min_dur = 1 / fps`（24fps = 0.0417s）；亚帧剪段允许 `< min_dur`，保留精确秒并标 `needs_review`。
- 比较容差：`eps = 0.5 / fps`。所有"贴着/越过"的判断都用 `eps`。
- 剪段不变式：`dur ≈ (src_out_s - src_in_s) * speed`，即 `src_out_s - src_in_s ≈ dur / speed`；`speed` 缺省 1，原样保留，不归一。`t0 >= 0`，同轨不重叠。
- 源时间换算：`src_t = src_in_s + (t - t0) * speed`。`speed=1.03–1.31` 的变速素材也按此换算，不做 1x 归一。

## 2. 可编辑字段白名单

| 文件 | 可改字段 | 说明 |
|---|---|---|
| `timeline/V01_cuts.json` | `units[].unit_id / lens_id / src / src_in_s / src_out_s / t0 / dur / speed(可选) / crop(可选) / src_dur_s(可选)` | 真源；`unit_id` 仅在 split 时新增，不回收；`needs_review` 仅为视图标记，不写入十轨源 |
| `timeline/B4_events.json` | `kfn[]` 的 `kind / t / at / target / offset_s / dur`；`trn[]` 的 `kind / dur`；`fx[]/flt[]` 仅 `at / target / offset_s / t / dur / needs_review / anchor_lost` | KFN/TRN 见 §2.1；FX/FLT 只迁移锚点，不改 `card/name` |
| `timeline/A01_narration.json` | `events[]` 的 `at / offset_s / t / needs_review / anchor_lost` | 不改 `text/dur` |
| `timeline/A02_bgm.json` | `events[]` 的 `t0 / dur / in_s / out_s / gain / fade_in_s / fade_out_s / hard_cut / needs_review` | 绝对时间式；`dur` 永远由 `out_s - in_s` 派生 |
| `timeline/A04_beat_sfx.json` | `beat_grid.first_beat`、`events[]` 的 `visual_t / onset_t / needs_review` | `sfx_id/gain/class` 不动 |

**永不可写**：`state.json`、`ledger.json`、`features/*`、`project.json`（`duration_s` 由 V01 推导，见 §6）。

A04 的 sfx-kit 可选元数据 `source_id / sync_at / under_vo_db / sha256` 只作为只读溯源字段，
不属于可编辑白名单；P1a 已提供只读音效库 API/面板，但仍未修改 `recut/sfx_place.py`、
写入协议或混音器，选中试听不写回 A04。

### 2.1 三类事件的可编辑字段（唯一白名单）

| 轨 | 允许的 `patch` 键 | 类型 / 取值 | 说明 |
|---|---|---|---|
| `A02` | `in_s`、`out_s` | 秒，`0 <= in_s < out_s`，`out_s - in_s >= min_dur` | 改一边即重算 `dur`；不做帧量化（音频采样精度） |
| `A02` | `gain` | 0.0–1.0 | 越界拒绝 |
| `A02` | `fade_in_s`、`fade_out_s` | `0 <= x <= dur` | 越界拒绝 |
| `A02` | `hard_cut` | bool | 与 `schema.validate_a02_event` 的 `W_FADE_OUT` 例外配套 |
| `KFN` | `kind` | `push_in / shake / hold` | 枚举外拒绝 `E_BAD_ENUM` |
| `KFN` | `t` | 秒，`0 <= t <= V01 末段` | 显式时刻；落在这个区间外拒绝 `E_OUT_OF_RANGE` |
| `KFN` | `at`、`target` | 必须存在于 V01 的 `unit_id` 或派生 `lens_id` | 不存在拒绝 `E_UNKNOWN_REF` |
| `KFN` | `offset_s` | `0 <= offset_s <= 落点 unit.dur`（锚在 lens 时只要求 `>= 0`） | 越界拒绝 |
| `KFN` | `dur` | 秒，`0 <= dur <= V01 末段` | 可选参数 |
| `TRN` | `kind` | `cut / dissolve / fade` | 枚举外拒绝 `E_BAD_ENUM` |
| `TRN` | `dur` | `cut` 必须为 0；其余 `min_dur <= dur <= min(前段.dur, 本段.dur)` | 越界拒绝 `E_TRN_BOUNDARY` |

白名单以外的键一律 `E_BAD_FIELD`；`event_id`、`src`、`track_key`、`card`、`name`、`text`、`lens_id` 永不通过 `patch` 改。

## 3. 操作定义与拒绝条件

| op | 入参 | 语义 | 拒绝（400） |
|---|---|---|---|
| `trim` | `unit_id, edge(head/tail), to` | 拖边：head 改 `t0+dur+src_in_s`，tail 改 `dur+src_out_s`；源入点按 `src_in += Δt * speed`，源出点按 `src_out = src_in + dur / speed` 反算。越界**夹到限位**（前段尾 / 后段头 / 素材余量 / 普通段最短一帧；亚帧段最短 1e-6s），不报错 | unit 不存在；`to` 非有限数或非数字 |
| `split` | `unit_id, at` | 在 `at` 切成两段；左段保 `unit_id`，右段用新 id；右段 `src_in = 旧 src_in + (at - t0) * speed`，两段都保持 `dur/speed` 不变式 | 普通段 `at` 距两边 < `min_dur`；亚帧段只拒绝贴边（< 1e-6s）；unit 不存在 |
| `move` | `unit_id, to` | 改 `t0`，`dur/src_in/src_out/speed` 不变；按"覆盖写"处理同轨重叠（被压住的段裁头/裁尾/一分为二，裁剪同样按 speed 换算源点） | `to < 0`；unit 不存在；移动后自身 `dur` 不变 |
| `ripple_delete` | `unit_id` | 删除该段，后面所有段左移其 `dur`（整片抽时间） | V01 会变空；unit 不存在 |
| `remove_range` | `start, end` | 抽掉 `[start,end)`：跨界的段切齐、区间内的段删除、后面整体左移 `gap`。普通区间仍守 `min_dur`；完全落在亚帧剪段内的区间允许精确秒 | 普通区间 `end - start < min_dur`；区间外无内容且区间覆盖全片 |
| `restore` | `documents{5 个文件: doc}` | 前端 undo/redo 写回；逐文件做白名单 + 结构校验 | 非白名单文件；缺关键字段；unit/事件 id 重复；同轨重叠；`dur` 与源长不符 |
| `trim_bgm` | `event_id, edge(head/tail), to` | 拖 A02 段边：head 同时改 `t0/dur/in_s/out_s`（入点随听感走），tail 只改 `dur/out_s`。越界**夹到限位**（前段尾 / 后段头 / 源 `in_s=0` / 最短一帧） | 事件不存在（404）；`to` 非有限数；`in_s` 会被夹到负数（由限位保证不会发生） |
| `move_bgm` | `event_id, to` | 整段平移：只改 `t0`，`in_s/out_s/dur` 不变；夹在前后 BGM 段之间 | `to < 0`（`E_NEGATIVE_TIME`）；事件不存在；前后没有空位（`E_NO_ROOM`） |
| `update_bgm` | `event_id, patch{§2.1}` | 检查器改 `in_s/out_s/gain/fade_*`；`dur` 自动派生 | 未知字段 `E_BAD_FIELD`；`in_s<0` / `out_s<=in_s` / `gain∉[0,1]` / `fade>dur` 一律 `E_RANGE`；与相邻 BGM 段重叠 `E_OVERLAP`；A02 v2 门禁新增错误 `E_A02_GATE`（422） |
| `move_kfn` | `event_id, to` | 拖关键帧：事件有显式 `t` 就改 `t`；否则改绑到 `to` 所在剪段并写 `offset_s = to - unit.t0` | 事件不存在；`to < 0`；`to` 不落在任何剪段内（`E_OUT_OF_RANGE`） |
| `update_kfn` | `event_id, patch{§2.1}` | 检查器改 `kind / t / at / target / offset_s / dur` | 未知字段；`kind` 枚举外；时刻越界；锚点 ref 不存在；`offset_s` 超出落点段长 |
| `add_kfn` | `event{kind, at?/target?, t?, offset_s?, lens_id?, event_id?}` | 新增关键帧；缺 `event_id` 按 `KFN-nnn` 自增（不复用） | `kind` 缺失/枚举外；既无有效 `t` 也无有效锚点（`E_KFN_NO_TIME`）；`event_id` 重复 |
| `delete_kfn` | `event_id` | 删除关键帧（KFN 独立于 V01，不动时间轴） | 事件不存在（404） |
| `update_trn` | `event_id, patch{kind?, dur?}` | 改转场类型与时长；**只做边界校验，不裁 V01** | 未知字段；`kind` 枚举外；`cut` 带非零 `dur`；`dur` 超出 `min(前段.dur, 本段.dur)`；`at/target` 不是剪段（`E_TRN_NO_NEIGHBOR`） |

`fps <= 0`、`NaN/Inf`、`to` 为字符串 → 一律 400 `E_BAD_NUMBER`。

### 3.1 A02 v2 门禁（`update_bgm` / `trim_bgm` / `move_bgm` 的写回前置）

1. **入点规整**：命令执行前后对整份 `A02_bgm.json` 做一次确定性补齐——缺 `in_s` 就写 `0`，缺 `out_s` 就写 `in_s + dur`，缺 `dur` 就写 `out_s - in_s`。只补"能被现有字段唯一推出"的值，不猜素材长度；补了哪些事件记在 `summary.backfilled[]`。
2. **门禁**：补齐后用 `recut/schema.py::validate_a02_events` + 段间重叠检查（`check_segments` 的 `E_OVERLAP`）复验。
3. **拒绝口径**：被编辑事件自身仍有 error，或这次操作**新引入** error（相对编辑前的基线集合）→ `422 E_A02_GATE`，`issues[]` 原样回传。历史数据里既有的、与本次编辑无关的 error 不阻断（否则 demo 里 `EP01.A02-003` 会让所有 BGM 编辑都写不进去）。
4. **效果**：只要事件补上了 `in_s/out_s`，`GET /api/timeline` 的 `BGM_NO_IN_POINT` 警告就会随下一次聚合消失（`recut/timeline.py` 按字段是否存在判断，不做缓存）。

### 3.2 speed-aware 与亚帧（合成同构 EP01 样本）

合成同构 `V01` 的 187 条剪段全部 `speed ∈ [1.03, 1.3116]`（`speed = dur / src_dur`）。编辑器不再以 `E_SPEED_UNSUPPORTED` 拒绝，而是：

1. **时间轴优先**：`trim/split/move/ripple_delete/remove_range` 的入参 `to / at / start / end` 都是成片时间轴秒；
2. **源时间换算**：`src_t = src_in_s + (t - t0) * speed`，trim head / split 右段 / 覆盖写裁头都用这个式子；
3. **不变式**：每次写 `src_in_s` 后按 `src_out_s = src_in_s + dur / speed` 反算，`speed` 原样保留；
4. **亚帧**：`dur < 1/fps` 或源窗口 `< 1/fps` 的剪段（合成样本 `V045=0.027s`、`V111=0.029s`）不吸附、不归一，`dur` 与源窗口保留精确秒；
5. **检查标记**：亚帧剪段在编辑结果里带 `needs_review: true`，`summary.needs_review[]` 列出 id，`warnings[]` 给 `SUBFRAME_NEEDS_REVIEW`；
6. **写回**：只写白名单字段；`needs_review` 是视图标记，不写入十轨源；`dur/t0/src_*` 按精确秒投影，revision/`.bak`/原子写不变。

`E_SPEED_UNSUPPORTED` 已移除；`E_BAD_DOC: 时长不足一帧` 改为 `dur <= 0` 才拒绝。亚帧不是错误，是待人工确认的状态。

## 4. 锚点迁移（核心）

### 4.1 两种时间表述

1. **锚点式**（`kfn/fx/trn/flt/A01`）：`at` 或 `target` 指向 `unit_id` 或 `lens_id`，时刻 = `unit.t0 + offset_s`（与 `recut/timeline.py::resolve_time` 完全一致）。
2. **绝对式**（`A02` 的 `t0`、`A04` 的 `onset_t/visual_t`、少数 `kfn.t`）：直接是成片秒。

### 4.2 迁移规则

记一次编辑产生 `remap: 旧unit_id → 新段列表 [{unit_id, old_t0, old_end, t0, dur}]`，以及 `removals: [(a,b)]`（被抽掉的时间区间集合）。

**锚点式**：先按旧数据算 `old_t = old_unit.t0 + offset_s`（`offset_s` 缺省 0）。

| 情况 | 处理 |
|---|---|
| `old_t` 落在某个新段的旧区间 `[old_t0, old_end]` 内 | 改绑该段：`at = 新 unit_id`，`offset_s = old_t - 新 t0`（`target` 若也指向旧 unit 则同步） |
| `old_t` 落在被裁掉/被删除的区间 | 保留原字段，加 `needs_review: true`；若 unit 已不存在再加 `anchor_lost: true`，并把 `offset_s` 夹到 `[0, dur]`，保证读端仍能解析出一个时刻而不是 `null` |
| `at/target` 指向 `lens_id`（不是 unit） | 不动。lens 窗口由 V01 重算（`_lens_windows`），自动跟随 |
| 事件本身带显式 `t` | 先按 `removals` 映射（见下），不参与改绑 |

**绝对式**：用 `removals` 做时间映射

```
shift = 0
for (a, b) in removals 升序:
    if t >= b: shift -= (b - a)
    elif t > a: → 落在被删区间
return t + shift
```

- 落在被删区间：`A02` 的 `t0` 夹到 `a`、`dur` 减去重叠量（`dur < 0.5` 时 `needs_review`）；`A04`/`kfn.t` 保留原值 + `needs_review`。
- `A02` 若与删除区间部分重叠但 `t0` 在其后：`t0` 左移，`dur` 减重叠，`in_s` 前移重叠量（听感不跳）。
- `A04.beat_grid.first_beat` 走同一映射。

### 4.3 各操作的具体迁移面

| 操作 | 锚点式 | 绝对式 |
|---|---|---|
| `trim head` | 落在 `[旧 t0, 新 t0)` 的事件 → 绑到新 `t0`、`offset=0`、`needs_review` | 不变 |
| `trim tail` | 落在 `(新 end, 旧 end]` 的事件 → 绑到新 `end`、`offset=dur`、`needs_review` | 不变 |
| `split at T` | `< T` 留左段；`>= T` 改绑右段，`offset = old_t - T` | 不变 |
| `move` | 随段整体平移，`offset` 不变 | 不变（音乐/音效是绝对时间，不跟画面走） |
| `move` 压住邻居 | 邻居被裁/被切出的新段按其新 `t0` 重算；邻居被完全覆盖 → `needs_review + anchor_lost` | 不变 |
| `ripple_delete` / `remove_range` | 被删段的事件 → `needs_review + anchor_lost`；其余段的 `offset` 不变（`t0` 变了，读端自动跟随） | 按 §4.2 映射；`A02` 收缩 |
| `restore`（undo/redo） | 全量按快照恢复，不重算 | 同左 |
| `trim_bgm` / `move_bgm` / `update_bgm` | 不迁移（事件自身就是被编辑对象） | 只改被编辑事件的字段，其它 A02 段不动 |
| `move_kfn` / `update_kfn` / `add_kfn` / `delete_kfn` | 只动被编辑的 KFN，不重绑其它事件 | 若事件原本带显式 `t`，改的是 `t`；否则改 `at/target + offset_s` |
| `update_trn` | 只动被编辑的 TRN，`at/target` 不变 | 不适用（TRN 只有锚点式） |

事件自身的编辑（§3 后 8 个 op）**不触发 `reconcile`**：`remap` 与 `removals` 都为空，跑一遍只会把无关事件重新写一次。V01 的六个操作仍然照常迁移。

### 4.4 不编造

迁移只做"改绑 / 平移 / 标记"，**从不猜一个新的镜头或新的时刻**。凡是无法确定的，一律 `needs_review` 并把原因留在字段里；`recut/timeline.py` 原有的 `UNRESOLVED_TIME` 警告路径保持有效。

## 5. 写回协议

### 5.1 revision

- `revision = sha256(按路径排序的 "相对路径\n内容字节")[:16]`，覆盖 5 个白名单文件（缺失按空算）。
- `GET /api/timeline` 返回 `revision`；`POST /api/timeline/apply` 必须带 `base_revision`。
- 不匹配 → **409** `{"ok":false,"error":"revision mismatch","revision":"<当前>"}`，调用方应重新 GET 后重试。这是防止"流水线同时改了 V01"的唯一闸门。

### 5.2 写入步骤（单次 apply 的原子单元）

1. 校验 revision → 2. 在内存中算新文档 → 3. 结构校验（§3）→ 4. 逐文件：
   - 内容未变：跳过（不产生 mtime 变化）
   - 内容变化：把旧内容写入 `<name>.json.bak`（滚动，仅保留上一版）
   - `store.write_json_atomic`（同目录临时文件 + `fsync` + `os.replace`，不会出现半截 JSON）
5. 追加一行 `timeline/.edit_log.jsonl`：`{ts, project, op, base_revision, revision, summary}`
6. 返回新 `revision` + 新文档快照 + 重新聚合的 `timeline` + `warnings`

`*.bak` 与 `.edit_log.jsonl` 已在 `.gitignore` 排除，不参与真源。

### 5.3 与 state/ledger 的边界

- `state.json`（`GEN.by_lens`）与 `ledger.json`（候选台账）是**生成链的产物**，控制台只读。
- `restore` 命令即使请求体里带了 `state.json`，也直接 400（白名单外）。
- 镜像仓库边界：这一层不写 `assets/`、`outputs/`、`models/`，也不触发任何 tela 调用。

## 6. 派生与一致性

- `slots`：由 V01 的 `t0/dur` 按 `lens_id` 合并窗口（`_lens_windows`），编辑后自动变；四态来自 `state/ledger`，不受编辑影响。
- `duration_s`：`project.json` 里的值**不写**。若编辑后 V01 末段超过它，`build_timeline` 会走 `DURATION_DERIVED` 警告并按时长推导，保持"不编造"。
- 校验：每次 apply 后对 A02 事件重跑 `schema.validate_a02_events`（`in_s/out_s` 必填、`dur` 一致、gain 域），失败只作为 `warnings` 返回，不阻断编辑（写入门仍在 `s9_bgm`）；但 **A02 自己的编辑**要过 §3.1 的硬门禁，见下。
- `BGM_NO_IN_POINT`：只要 `in_s/out_s` 在文档里存在就会消失；`trim_bgm/move_bgm/update_bgm` 会先做 §3.1 的入点规整，所以"编辑一次即消除该告警"。
- `TRN` 是独立真源：`update_trn` 只改 `B4_events.json` 里那一条，**永不回头裁 V01**；前后剪段只用来裁决 `dur` 上界。
- 空片：`ripple_delete`/`remove_range` 若会让 V01 变空，直接 400 `E_EMPTY_TIMELINE`。

## 7. 前端行为契约

| 交互 | 行为 |
|---|---|
| 拖块体（V01） | `pointerdown` 进 `pending`，位移 >3px 升级 `move`；像素吸附阈值 8px；`pointerup` 一次性提交 `move` |
| 拖左右手柄（V01） | `trim`，实时改宽度，`pointerup` 提交；限位由后端裁决，前端只做视觉夹取 |
| 拖 A02 块体 / 两端 | 同一套状态机与吸附：块体 → `move_bgm`，两端 → `trim_bgm`；拖拽时块宽实时变 |
| 拖 KFN 块 | 只有块体拖动（无手柄）→ `move_kfn`；吸附目标与 V01 共用 |
| 选中 A02 / KFN / TRN | 右侧检查器渲染可编辑表单（数字/下拉），`change` 即提交 `update_bgm` / `update_kfn` / `update_trn`；错误原地显示，不弹窗 |
| KFN 增删 | 选中的 KFN 在检查器里有「删除」（`Delete` 键同效）；编辑栏「加关键帧」在播放头所在的剪段上新增 `push_in` |
| 点选 / `Shift` 点选 | 多选剪段；`Esc` 清空 |
| 框选 | 空白处拖出矩形，选中相交剪段 |
| `S` | 在播放头处 split 选中段（无选中则分播放头下的段） |
| `Delete` / `Backspace` | 选中 KFN 时删除该关键帧；否则 ripple delete 选中剪段 |
| `Ctrl/⌘+Z` / `Ctrl/⌘+Shift+Z` | undo / redo（快照栈，上限 200，连续同类操作 0.8s 内合并为一步） |
| 播放头 | 点标尺设置；`←/→` 移一帧 |

任何一次成功 apply 都返回完整文档快照，前端把它压入 undo 栈；undo 通过 `restore` 写回。**V01 与 A02/KFN/TRN 共用同一个 undo 栈**：一次事件编辑和一次剪段编辑是同一类步骤，撤销时按时间逆序回放。刷新页面历史丢失（内存栈）。

## 8. 本轮未做（边界声明）

- TRN 的整段拖动/改锚点：本轮只允许改 `kind` 与 `dur`，不提供拖动（避免在转场点上产生歧义）。
- A02 的新增/删除段、A02 交叉淡入淡出（`continuity`）联动：本轮不做，`continuity` 保持只读。
- KFN 参数的取值范围（强度/缓动曲线）没有 schema 定义，因此不开放这类字段；只开放 `§2.1` 列出的、数据里已存在的字段。
- 事件级编辑不重算 `state.json` / `ledger.json`，也不触发任何生成链动作（硬约束）。
