# 编辑协议（V01 剪辑轨 MVP）

> 适用范围：屏 6 时间轴的 `V01` 轨可编辑；`KFN / TRN / FX / FLT / A01 / A02 / A04` 只做**锚点迁移**；
> `slots` 永远是 V01 的派生视图，任何情况下不接受写入。
> 实现：`recut/edit.py`（算子 + 写回）、`console_server.py`（`POST /api/timeline/apply`）。
> 本文是代码的规范；两者不一致时以测试 `tests/test_edit.py` 为准并修文档。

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
- 最小片段：`min_dur = 1 / fps`（24fps = 0.0417s）。
- 比较容差：`eps = 0.5 / fps`。所有"贴着/越过"的判断都用 `eps`。
- 剪段不变式：`dur == src_out_s - src_in_s`（1x 速度），`t0 >= 0`，同轨不重叠。

## 2. 可编辑字段白名单

| 文件 | 可改字段 | 说明 |
|---|---|---|
| `timeline/V01_cuts.json` | `units[].unit_id / lens_id / src / src_in_s / src_out_s / t0 / dur / src_dur_s(可选)` | 真源；`unit_id` 仅在 split 时新增，不回收 |
| `timeline/B4_events.json` | `kfn[]/fx[]/trn[]/flt[]` 的 `at / target / offset_s / t / dur / needs_review / anchor_lost` | 只迁移锚点，不改 `kind/card/name` |
| `timeline/A01_narration.json` | `events[]` 的 `at / offset_s / t / needs_review / anchor_lost` | 不改 `text/dur` |
| `timeline/A02_bgm.json` | `events[]` 的 `t0 / dur / in_s / out_s / needs_review` | 删时间时 `in_s` 前移同量、`dur` 收缩，保持 `dur == out_s - in_s` |
| `timeline/A04_beat_sfx.json` | `beat_grid.first_beat`、`events[]` 的 `visual_t / onset_t / needs_review` | `sfx_id/gain/class` 不动 |

**永不可写**：`state.json`、`ledger.json`、`features/*`、`project.json`（`duration_s` 由 V01 推导，见 §6）。

## 3. 操作定义与拒绝条件

| op | 入参 | 语义 | 拒绝（400） |
|---|---|---|---|
| `trim` | `unit_id, edge(head/tail), to` | 拖边：head 改 `t0+dur+src_in_s`，tail 改 `dur+src_out_s` | unit 不存在；`to` 非有限数；head `to < 前一段 end - eps`；head `to < t0 - src_in_s`；`dur < min_dur`；tail `to > 后一段 t0 + eps`；已知 `src_dur_s` 时越源尾 |
| `split` | `unit_id, at` | 在 `at` 切成两段；左段保 `unit_id`，右段用新 id；`src` 连续 | `at` 距两边 < `min_dur`；unit 不存在 |
| `move` | `unit_id, to` | 改 `t0`，按"覆盖写"处理同轨重叠（被压住的段裁头/裁尾/一分为二） | `to < 0`；unit 不存在；移动后自身 `dur` 不变 |
| `ripple_delete` | `unit_id` | 删除该段，后面所有段左移其 `dur`（整片抽时间） | V01 会变空；unit 不存在 |
| `remove_range` | `start, end` | 抽掉 `[start,end)`：跨界的段切齐、区间内的段删除、后面整体左移 `gap` | `end - start < min_dur`；区间外无内容且区间覆盖全片 |
| `restore` | `documents{5 个文件: doc}` | 前端 undo/redo 写回；逐文件做白名单 + 结构校验 | 非白名单文件；缺关键字段；unit id 重复；同轨重叠；`dur` 与源长不符 |

`fps <= 0`、`NaN/Inf`、`to` 为字符串 → 一律 400 `E_BAD_NUMBER`。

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
- 校验：每次 apply 后对 A02 事件重跑 `schema.validate_a02_events`（`in_s/out_s` 必填、`dur` 一致、gain 域），失败只作为 `warnings` 返回，不阻断编辑（写入门仍在 `s9_bgm`）。
- 空片：`ripple_delete`/`remove_range` 若会让 V01 变空，直接 400 `E_EMPTY_TIMELINE`。

## 7. 前端行为契约

| 交互 | 行为 |
|---|---|
| 拖块体 | `pointerdown` 进 `pending`，位移 >3px 升级 `move`；像素吸附阈值 8px；`pointerup` 一次性提交 |
| 拖左右手柄 | `trim`，实时改宽度，`pointerup` 提交；限位由后端裁决，前端只做视觉夹取 |
| 点选 / `Shift` 点选 | 多选剪段；`Esc` 清空 |
| 框选 | 空白处拖出矩形，选中相交剪段 |
| `S` | 在播放头处 split 选中段（无选中则分播放头下的段） |
| `Delete` / `Backspace` | ripple delete 选中段 |
| `Ctrl/⌘+Z` / `Ctrl/⌘+Shift+Z` | undo / redo（快照栈，上限 200，连续同类操作 0.8s 内合并为一步） |
| 播放头 | 点标尺设置；`←/→` 移一帧 |

任何一次成功 apply 都返回完整文档快照，前端把它压入 undo 栈；undo 通过 `restore` 写回。刷新页面历史丢失（内存栈），文档里有此说明。
