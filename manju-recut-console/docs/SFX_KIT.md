# SFX Kit 元数据索引（P0 / P1a）

> 状态：P0 索引与文档完成；P1a 增加只读查询、试听 API 与屏 5 音效库面板。
> 仍未写 A04、未改混音/写入协议，也没有把 WAV 提交进仓库。
> 本文件定义 sfx-kit 元数据如何接入 A04 卡点音效；实际落点/混音仍是后续实现项。

## 1. 来源与 pin

| 项 | 值 |
|---|---|
| 仓库 | <https://github.com/wyzowl/sfx-kit> |
| 版本 | `v1.0.0`（tag） |
| commit | `71815349a59fd9aa157fd61fedb2ae8482c96f39` |
| 许可 | **CC0-1.0**（公共领域；署名非必需，保留 “SFX Kit by Wyzowl” 作为礼貌） |
| 上游 `sounds.json` | 637,217 字节，sha256 `67f4debfc7077d15391a896bac71a5d12c5c596dc194564e6054a844a98c9726` |
| 条目 | **320 条 / 28 类** |
| 音频格式 | `wav` / `pcm_s24le` / **48 kHz** / 24-bit / 2ch |
| 资产体积 | 发布包 `sfx-kit-1.0.0.zip` 约 55.5 MB；解压后 WAV 约 67 MB，**只进 `assets/`，不入库** |

### 为什么 pin 到 v1.0.0

上游仓库只有 2 个 commit，最近 push 为 2026-10-20；本仓库锁 `v1.0.0` 的 commit
`71815349…`，不追 `main`。上游元数据若变化，必须显式升级版本并重生成索引。

## 2. 索引文件

- 路径：`manju-recut-console/docs/sfx_kit/sounds.index.json`
- 大小：356,735 字节（约 349 KB）
- 顶层：`source / version / commit / license / category_count / entry_count /
  sounds_json_bytes / sounds_json_sha256 / missing_fields / entries`
- 每个条目**只保留**以下字段：

```text
id  category  duration  fits_seconds  sync  timing  level
under_voiceover_db  tags  use_for  avoid_for  sha256
```

> `fits_seconds` 在上游有 201 条未声明，索引中写 `null`；不根据 `duration` 反推，
> 也不伪造区间。其余 11 个字段 320 条全部存在。

## 3. 字段说明

| 字段 | 类型 | 含义 / 用法 |
|---|---|---|
| `id` | string | 上游稳定 id，如 `whoosh-fast-hard` |
| `category` | string | 28 类之一，如 `whooshes` / `impacts` / `interface` |
| `duration` | number | 素材总时长（秒） |
| `fits_seconds` | `[min,max]` \| `null` | 适合覆盖的画面事件时长窗口（秒）；`null` 表示上游未声明 |
| `sync` | object | `{at, meets, how}`；`at` 是应对齐“画面时刻”的素材内秒数 |
| `timing` | object | `audible_start/onset/peak/body_end/audible_end`，秒 |
| `level` | object | `{lufs, true_peak_dbtp, tier}`；响度与真峰值 |
| `under_voiceover_db` | number | A01 旁白覆盖时建议下压的 dB（通常为负） |
| `tags` | string[] | 英文检索标签 |
| `use_for` | string[] | 适合的场景（英文） |
| `avoid_for` | string[] | 不适合的场景（英文） |
| `sha256` | string | WAV 文件内容哈希，用于下载/缓存校验 |

英文元数据不直接展示给中文用户；后续需要一层中文映射（`category` 优先，`tags/use_for`
可做同义词表），本轮不建映射表。

## 4. A04 落点约定

### 4.1 对齐公式

设画面事件应命中的时刻为 `画面时刻`（A04 当前用 `visual_t` 或拍点），则素材起点：

```text
at = 画面时刻 − sync.at
```

现有 `recut/sfx_place.py` 用 `peak_offset_s` 做峰值补偿；接入 sfx-kit 时，`sync.at`
就是该素材的峰值/动作命中点，可直接替换或补充 `peak_offset_s`。**P0 不修改落点代码。**

### 4.2 `fits_seconds` 过滤

- 画面事件时长 `event_span` 落在 `[min,max]` 内才作为候选；
- `fits_seconds = null` 的 201 条不参与“时长过滤”，但仍可按 `category/tags` 候选，
  由后续实现决定是否降权；
- 不把 `duration` 当 `fits_seconds` 用：素材总长不等于适合覆盖的事件长度。

### 4.3 `level.lufs` 对齐

先按 `level.lufs` 计算到目标响度的增益：

```text
gain_db = target_lufs − level.lufs
```

再用 `level.true_peak_dbtp` 检查峰值上限；若超过目标真峰值，先压增益，不硬削波。
具体 target/limiter 属于后续混音实现，P0 只约定使用这两个字段。

### 4.4 `under_voiceover_db` 与 A01 覆盖

当 A04 事件的时间窗被 A01 旁白覆盖时，在基础增益上叠加 `under_voiceover_db`（负值下压）；
A01 不覆盖时按 0 dB 处理。不要无条件把所有音效都下压，也不要改写 A01 文本/时长。

### 4.5 `sha256` 校验

下载或首次读取 WAV 后，对文件字节做 sha256，与索引条目比对：

- 一致：允许使用；
- 不一致：拒绝该素材并标记 `needs_review`，不静默替换成同名文件。

### 4.6 48 kHz 与变速后的 rate 复算

源素材固定 48 kHz。若播放倍率为 `r`（`r=1` 为原速）：

```text
播放时长      = duration / r
播放后的 sync = sync.at / r
at            = 画面时刻 − (sync.at / r)
48k 样本偏移  = round((sync.at / r) × 48000)
```

即：**不能只改 `at` 而不改 sample offset**。若引擎以 `48000 × r` 的速率读取再重采样到
48 kHz，需保证输出端仍是 48 kHz；若直接重采样，按上面的播放后 `sync.at` 重新计算。
`adapt.rate` 是上游给出的建议变速范围，本轮索引未包含该字段；后续实现若要限幅，
需补索引字段或回读上游 `sounds.json`。

### 4.7 立体声居中策略

上游全部为 2ch。默认按立体声原样、声像居中（pan 0）使用：

- 目标总线是立体声：保持 L/R，不加 HAAS/立体声扩展，避免与画面声场冲突；
- 目标总线是单声道：取 `(L+R)/2`，按约 −3 dB 汇总，再居中；
- 同一事件不重复叠加左右声道副本；`under_voiceover_db` 只作用于整体增益。

## 5. P1a 只读实现

| 层 | 文件 | 行为 |
|---|---|---|
| 下载工具 | `tools/fetch_sfx_kit.py` | 按 pin commit 下载到 `assets/sfx_kit/`；`--check` 只校验；已存在且 sha256 一致跳过；`.part` + Range 断点；逐文件 sha256 |
| 纯函数 | `recut/sfx_kit.py` | 加载索引、`filter_entries`、`placement`、`resolve_audio`；缺文件返回 `missing`，不猜 |
| API | `console_server.py` | `GET /api/sfx/kit`、`GET /api/sfx/kit/{id}`、`GET /api/sfx/kit/audio/{id}`；音频支持 Range，只服务索引内 id |
| 屏 5 | `web/js/sfx_kit.js` + `web/index.html` | 分类/搜索/时长/适配过滤；列表显示 id/category/duration/sync.at/under_voiceover_db；`<audio>` 试听；选中显示建议落点 |

真实浏览器验证截图：[screenshots/sfx-kit-screen5.png](screenshots/sfx-kit-screen5.png)。

缺 WAV 时的降级：

- 列表仍返回 320 条，每条 `audio.status` 为 `missing`，试听按钮禁用；
- 详情仍 200，`audio.exists=false`；
- 音频路由 404 `E_SFX_AUDIO_MISSING`，带 `hint` 提示运行下载工具；
- 不生成假文件、不把缺失素材当成静音成功。

`GET /api/sfx/kit/audio/{id}` 的 id 必须命中索引；含 `/`、`..`、大写或未知 id 分别返回 400/404，不拼接任意磁盘路径。

## 6. 风险与边界

1. **上游活跃度低**：仅 2 个 commit，2026-10-20 后未更新；锁 `v1.0.0`，不追 `main`。
2. **资产不入库**：67 MB WAV 只放 `assets/`（已被 `.gitignore` 排除），仓库只保存索引。
3. **英文元数据**：`tags/use_for/avoid_for` 是英文；中文界面需要映射层，本轮不做。
4. **缺字段**：201 条没有 `fits_seconds`，索引写 `null`，不反推、不伪造。
5. **未实现（P1b/P2）**：P1a 只做到只读列表/试听/建议落点；没有把
   `source_id/sync_at/under_vo_db/sha256` 写入 A04 事件，也没有改 `sfx_place.py`、
   混音器或写入协议。
6. **许可**：CC0-1.0 允许商用与再分发；仍建议在关于页保留来源与版本，便于追溯。
