# Editroom 评估与适配报告

> 评估对象：https://github.com/robbietilton/Editroom（`main` @ `bc3d5ae`，2026-12-12，v1.3.7 build 38）
> 对照对象：Tela-H3-Studio `feature/manju-recut-console` 分支下 `manju-recut-console/`
> 方法：`git clone` + 逐文件读源码（Swift 全部 46,763 行、我方 82 个文件），本报告所有结论均附「文件:行号」。
> 未修改任何代码；`/tmp` 下的克隆仅作取证，不进入任何仓库。

---

## 0. 一句话结论

**Editroom 不是 Web 项目，是一个 macOS 原生（Swift/SwiftUI + AppKit + AVFoundation）剪辑器**：MIT 许可、4 周 624 commit、2.6k star，工程成熟度很高，但**一行代码都不能直接进我们的 vanilla JS + Python 栈**。

它真正可用的价值在**时间轴编辑语义的"参考实现"**：覆盖写、trim 限位、ripple 家族、吸附、拖拽状态机、快照式 undo 合并、`.room` JSON 持久化、MCP 工具面。这些是纯算法/纯契约，可以按本文 8.1 的落点用 JS/Python 重写。

**判定：只参考设计（借语义与交互契约，不借代码）。** 理由见 §8.6。

---

## 1. 事实核验

### 1.1 技术栈与工程

| 维度 | 事实 | 证据 |
|---|---|---|
| 语言/框架 | Swift 100%，SwiftUI + AppKit（`NSView` 自绘时间轴），无 Web 层 | `Editroom/UI/TimelineCanvas.swift:59`（`final class TimelineCanvas: NSView`） |
| 规模 | 139 个文件，Swift 46,763 行；最大的三个：`InspectorView.swift` 4,063 行、`SelfTest.swift` 3,915 行、`EditorModel.swift` 3,437 行 | `wc -l` |
| 构建 | 仅 Xcode 工程（`Editroom.xcodeproj`），要求 Xcode 26 / macOS 14+ / Apple Silicon | `README.md` Requirements 段 |
| 前端构建链 | 无（原生），设计稿是 `design/*.html` 静态 mock，不参与构建 | `design/polish-mock.html` 等 |
| 依赖 | 系统框架 AVFoundation / CoreImage / Metal / MetalFX / VideoToolbox / Vision / Speech / FoundationModels；外部仅 Sparkle（MIT）与 FFmpeg 9.1（LGPL，独立进程） | `grep '^import ' Editroom/Engine/*.swift`；`Vendor/ffmpeg/README.md:1-8` |
| License | MIT，Copyright (c) 2026 Wonder Assembly LLC | `LICENSE:1-3` |
| 商用 | MIT 允许商用、闭源二次分发；FFmpeg 以**独立可执行**方式调用（非链接），义务落在外发包里附 LGPL 声明与源码获取方式，不污染我方代码 | `README.md` License 段；`Editroom/Engine/MediaStore.swift:801-808` |

### 1.2 活跃度与社区（对"能否长期参考"很关键）

| 指标 | 数值 | 证据 |
|---|---|---|
| 首次提交 → 最新提交 | 2026-11-15 → 2026-12-12（约 4 周） | `git log --reverse --date=short` |
| commit 总数 | 624 | `git rev-list --count HEAD` |
| 周分布 | W45:3 / W46:315 / W47:171 / W48:84 / W49:51 | `git log --date=format:'%Y-W%W'` |
| 作者集中度 | Robbie 602 / 624（96%）；另 6 人共 22 个 commit | `git shortlog -sne` |
| 发布节奏 | v1.2.x → v1.3.7，几乎每天一发，Sparkle 自动更新 | `appcast.xml:4-8` |
| 社区 | 2.6k stars、335 forks、6 open issues | shields.io `github/stars|forks/issues` |
| CI | **无** `.github/workflows` | `ls .github/workflows` → 不存在 |
| 测试 | 无 XCTest target；测试是 App 内置自检，`--selftest` 启动跑（3,915 行） | `Editroom/App/SelfTest.swift:9`、`:443` |

**判读**：项目"很热但很年轻"，单作者主导、无 CI、测试与 UI 强耦合（必须在 macOS 上跑起 App）。**长期跟踪价值高，但把它的代码当依赖是不可能的**——它连自己的回归都只能在真机 GUI 里跑。

### 1.3 与我方形态的根本差异

| | Editroom | manju-recut-console |
|---|---|---|
| 形态 | 桌面 App（macOS only） | 本地 Web 控制台（浏览器） |
| 语言 | Swift | Python 标准库 + 原生 ES Module |
| 时间轴真源 | 单一 `.room`（JSON）文件 | 6 个 `timeline/*.json` + `state.json` + `ledger.json` |
| 编辑能力 | 全量（trim/split/ripple/覆盖/转场/变速/调色/导出） | **零写回**（有意为之） |

---

## 2. 时间轴数据模型

### 2.1 三层结构：`Project` → `Track[]` → `Clip[]`（扁平引用，非嵌套）

`Editroom/Model/Project.swift:605-640`：

```swift
struct Project: Codable, Equatable {
    var width = 1920; var height = 1080; var fps: Double = 30
    /// Index 0 is the bottom-most video track (V1).
    var videoTracks: [Track] = [Track(kind: .video), Track(kind: .video)]
    /// Index 0 is the top-most audio track (A1).
    var audioTracks: [Track] = [Track(kind: .audio), Track(kind: .audio)]
    var clips: [Clip] = []          // 所有 clip 平铺，用 trackID 归属
    var assets: [MediaAsset] = []
    var markers: [Marker]?; var inPoint: Double?; var outPoint: Double?
    var captions: CaptionTrack?      // 字幕是"项目级一条轨"，不是 clip
}
```

- **没有嵌套序列/复合片段/分组**。唯一"分组"是 `Clip.linkID`（`Project.swift:181`）：同一素材的视频与音频成对，`Project.linked(_:)`（`Project.swift:718-722`）把选择扩散到整组。
- **轨道顺序有硬约定**：视频 index 0 是 V1（最底层），音频 index 0 是 A1（最顶层），见 `Project.swift:615-618` 注释；绘制与合成依赖此约定。
- 轨道可任意增删：`addTrack`/`removeTrack`（`Project.swift:828-843`），删轨连带删 clip。

### 2.2 字段级 schema

**Track**（`Project.swift:14-51`）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` / `kind` | UUID / `video|audio` | |
| `hidden` / `muted` / `solo` | Bool | 静音/独奏语义：`isAudible`（`:695-698`） |
| `gainDB` | Double | 轨增益 |
| `locked` | Bool | 锁定后不可选/移/裁/切（`:22-23`） |
| `duckUnder` / `duckDB` | UUID? / Double | **音频闪避**：指定"被谁压下去"，默认 -12dB（`:24-26`） |
| `name` | String? | 用户命名 |

**Clip**（`Project.swift:167-262`，共 40+ 字段，此处列编辑相关）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `trackID` / `kind` | UUID / `video|audio|image|solid|text` | |
| `assetID` | UUID? | solid/text 为 nil |
| `start` / `duration` | Double | **时间轴秒** |
| `sourceStart` | Double | **素材内秒**（in 点） |
| `speed` / `ramp` | Double / `SpeedRamp?` | 变速/变速曲线 |
| `fadeIn` / `fadeOut` / `*Curve` | Double / `FadeCurve?` | 画面淡入淡出 |
| `gainDB` | Double | 片段音量 |
| `linkID` | UUID? | 音视频配对 |
| `transitionIn` | `Transition?` | **转场挂在"入点那个 clip"上**，不是独立轨 |
| `grade` / `transform` / `mask` / `blend` / `grain` / `eq` / `voiceIsolation` | 可选结构 | 效果栈，nil = 未加 |
| `freeze` / `reversed` / `reversedFrom` | Bool?/结构 | 冻结帧/倒放 |
| `captioned` | Bool? | 参与字幕轨 |

**Transition**（`Project.swift:268-284`）：只有两个字段，`kind ∈ {dissolve, dipToBlack, wipe}` + `duration: Double`（秒，"may be shortened to what the clips allow"）。**位置完全由相邻 clip 推导**：`transitionSpan(from:into:)`（`Project.swift:1135-1150`）算出跨切点的区间，`previous(touching:)`/`next(touching:)`（`:1110-1119`）用 ±0.5 帧容差找邻居。

**Marker**（`Project.swift:642-661`）：`time: Double` + `name` + `tint`（6 色）。另有 in/out 区间 `inPoint/outPoint`（`:627-628`）。

### 2.3 时间单位：**全程 Double 秒，按 fps 量化**

- 唯一时间基是 `Double` 秒；`fps` 是量化步长（`Project.swift:610`、`:670`）：
  ```swift
  func snapFrame(_ t: Double) -> Double { (t * fps).rounded() / fps }
  ```
- 最小片段 `minClip = 1.0/60.0`（`Project.swift:664`）；比较容差普遍是 `0.5/fps`（如 `:915`、`:960`、`:1034`、`:1111`）。
- **只有在 AVFoundation 边界才转 CMTime**，并且固定 60000 时基：`CompositionBuilder.swift:63-73`（`timescale = 60000`，NTSC 用 1001/…）。这与"模型层不出现 CMTime"是同一个好设计，值得抄。
- 时码显示/解析在模型内自带：`Timecode.string/parse`（`Project.swift:1344-1396`），支持 `HH:MM:SS:FF` 与简单秒两种。

### 2.4 关键帧：**不存在通用关键帧系统**（重要差异）

全文 `grep -rn "keyframe"` 在模型层只命中 UI 文案（`Project.swift:523-525` 注释里的"keyframe button"）。它有的是**四种预置曲线**，全部存成固定控制点，而不是任意 keyframe 列表：

| 能力 | 结构 | 曲线形状 |
|---|---|---|
| 变速曲线 | `SpeedRamp`（`Model/SpeedRamp.swift:7-122`）：`inFrom/inTo/outFrom/outTo + startSpeed/endSpeed` | 两段 log 空间平滑过渡，`span()` 用 Simpson 积分算时长 |
| 推近/拉远 | `ZoomMove`（`Model/ZoomMove.swift:5-50`）：`mode ∈ {in,inOut,out}` + `p1..p4` 四个时间点 | 固定四段 |
| 平移 | `AxisMove`（`ZoomMove.swift:95+`） | 同上 |
| 调色 | `ColorGrade`（`Model/ColorGrade.swift:4-80`） | 静态参数，无动画 |

**结论**：我们的 KFN 轨若要做成"任意关键帧曲线"，Editroom **给不出模型**，只能给"预置曲线 + 四点时间参数"的思路。这是需要自研的部分。

### 2.5 我方 9 轨 ↔ Editroom 概念对照

我方数据形状取自 `data/demo/timeline/*.json`，语义来自 `recut/timeline.py:32-42`（`TRACK_LABELS`）与 `:148-249`（`build_timeline`）。

| 轨 | 我方真实字段（demo） | Editroom 对应 | 可迁移度 |
|---|---|---|---|
| `slots` 镜槽 | **派生**：由 V01 的 `t0/dur` 按 `lens_id` 合并（`timeline.py:80-94`）+ 四态（`slot_state` `:49-57`） | 无对应（Editroom 无派生轨） | **0%**，只能保持只读派生 |
| `v01` V01 剪段 | `unit_id/lens_id/src/src_in_s/src_out_s/t0/dur`（`V01_cuts.json:3-129`） | `Clip(start,duration,sourceStart,assetID)` | **高（≈90%）** |
| `kfn` 关键帧 | `event_id/lens_id/kind(push_in|hold|shake)/at/target/t`（`B4_events.json:53-69`） | `ClipTransform.zoom` / `AxisMove` / `SpeedRamp` | 中：需先把 `kind` 参数化 |
| `fx` FX 卡片 | `at/kind=card/card/dur=2.5` | `Clip(kind:.text/.image)` 放视频轨 | **高** |
| `trn` 转场 | `at/kind(dissolve|cut)/dur`（如 `TRN-001` 0.6s） | `Clip.transitionIn`（挂入点 clip） | 高，但**位置语义不同**（见 §8.3-3） |
| `flt` 滤镜 | `at/name`（`冷暖对切`/`雨天颗粒`），无参数 | `Clip.grade: ColorGrade` | 中：我们只有名字，没有参数模型 |
| `A01` 旁白 | `at/offset_s/dur/text`（`A01_narration.json:2-10`） | `Clip(kind:.audio)` + `captions` | 中：资产是 TTS 产物，不是库素材 |
| `A02` BGM | `src/in_s/out_s/t0/dur/gain/fade_in_s/fade_out_s/duck{target,depth_db}/beat_ref/continuity`（`A02_bgm.json`） | `Clip(audio)` 的 `sourceStart/duration/gainDB/fade*` + `Track.duckUnder/duckDB` | **很高**，字段几乎一一对应 |
| `A04` 卡点 | `beat_grid{first_beat,tempo_bpm}` + `events[onset_t,in_s,gain,class]` | `Clip(audio)` + `Marker` | 中高 |

> 我方还有一层 Editroom 完全没有的东西：**事件用锚点引用剪段**（`at: "U003"` / `target`），时刻由 `resolve_time()`（`recut/timeline.py:97-115`）现场解析，解析不出就 `None + warning`（`:126-145`）。这是编辑化最大的结构性障碍，见 §8.3-1。

---

## 3. 编辑操作

### 3.1 操作清单与实现位置

| 操作 | 实现位置 | 关键行为 |
|---|---|---|
| 拖拽移动 | `TimelineCanvas.swift:818-909` `updateMove` | 时间位移 + 跨轨位移；`⌥` 复制；联动音频"同号轨"跟随；目标轨被占则退让 |
| 拖拽裁剪（自由） | `TimelineCanvas.swift:911-951` `updateTrim` | 左右边统一按 delta，先吸附再夹到 `trimLimits` |
| 拖拽裁剪（sticky 联动） | `TimelineCanvas.swift:996-1065` `updateStickyTrim` | 左裁保位置改内容，右裁把后续 clip 顶走；冲突时 24 次二分找"能放下"的极限 |
| 剪切 split | `Project.swift:912-937` `split(ids:at:)` | 右半段新 UUID、`trimHead`、联动 link 重新分配、两侧淡变清零；太靠边（<0.5 帧）直接忽略 |
| 删除（可 ripple） | `Project.swift:939-948` `remove(ids:ripple:)` | ripple 只把**同轨**后方 clip 左移 |
| 区间 ripple 删除 | `Project.swift:953-965` `rippleRemove(from:to:tracks:)` | 跨轨同步：两端切齐 → 删中间 → 后面整体左移 `gap`；锁定轨不动 |
| 覆盖写 | `Project.swift:865-910` `resolveOverlaps(keeping:)` | 被压住的 clip 头/尾裁、整段覆盖则一分为二（新 UUID），并修补 link |
| 吸附 | `TimelineCanvas.swift:346-361` | 阈值按**像素**而非秒：`pixels(8)/pps`；`⌘` 临时关闭 |
| 吸附目标集合 | `Project.swift:757-767` | 0 + markers + in/out + 所有非选中 clip 的两端 |
| 裁剪限位 | `Project.swift:778-796` `trimLimits` | 左边界：前一个 clip 的尾 / 素材余量；右边界：后一个 clip 的头 / 素材余量；最小 1 帧 |
| 移动/时间吸附的"合适性"判定 | `Project.swift:1071-1082` `fits` | 无负起点、同轨不重叠 |
| 关门（close gaps） | `Project.swift:1278-1286` | 循环 500 次 `pullLeft` |
| 拉齐 | `Project.swift:1256-1275` `pullLeft` | 二分 30 次求"最远可左移量"，联动 linked |
| 多选 | `TimelineCanvas.swift:720-740` 框选 + `:614` shift 点选；组扩散 `Project.linked` | 框选结果自动补全联动组；锁定轨排除 |
| 全选 | `EditorModel.swift:2330-2336` | |
| 删除选中 | `EditorModel.swift:2154-2160` | 先过 `unlocked(linked(...))` 双重过滤 |
| 播放头处分割 | `EditorModel.swift:2162-2169` | 有选中就只切选中的，否则切所有穿过播放头的 |
| Ripple Trim（Q/W） | `EditorModel.swift:2175-2208` | 取播放头所在 clip 到"最近编辑点"的区间，`rippleRemove`；有选中则只影响其轨 |
| 解除音视频链接 | `EditorModel.swift:2321-2324` | |
| 撤销/重做 | `EditorModel.swift:1035-1081` | 见 §3.7 |
| 快捷键 | `App/Shortcuts.swift:212-252` | 见 §3.8 |

### 3.2 拖拽状态机（最值得抄的交互结构）

`TimelineCanvas.swift:70-105` 用 7 个 `Zone` × 1 个 `Drag` 枚举表达全部交互：

```swift
private enum Zone { case body, left, right, fadeIn, fadeOut, gain, transitionEdge }
private enum Drag {
    case none
    case scrub
    case pendingMove(grabbed: Clip, point: CGPoint, time: Double)   // 3px 死区前
    case move(grabbed: Clip, time: Double, originals: [Clip])
    case trim(grabbed: Clip, left: Bool, time: Double, originals: [Clip])
    case marquee(origin: CGPoint, base: Set<UUID>, captionBase: Set<String>)
    case transitionEdge(into: UUID, cut: Double, outward: Double, dip: Bool, base: Project)
}
```

要点：
1. **鼠标按下只决定"进入哪个 Region + 记下 originals"**，不做变更（`:599-637`）；真正的变更在 `mouseDragged`（`:639-647`）。
2. 移动有 **3px 死区**才从 `pendingMove` 升级为 `move`（`:655-662`）——避免单击变位移。
3. 拖拽期间所有结果写进 `overrides: [UUID: Clip]`（`:108`）**只在内存里绘制**，`mouseUp` 时才落成一次 `mutate`（`:754-800`）——所以一次拖拽 = 一步 undo。
4. 吸附得到的对齐点单独记 `snapLine`（`:115`）用于画竖线，且只有"真的被夹住没被限位改写"时才显示（`:937`、`:1022`）。

### 3.3 trim 的数学

自由裁剪（`:918-950`）对多选的所有 clip 取**限位区间交集**再统一夹：

```swift
var lo = -inf, hi = +inf
for c in originals {
    let range = project.trimLimits(c, left: left, excluding: ids)
    lo = max(lo, range.lowerBound); hi = min(hi, range.upperBound)
}
let clamped = min(max(d, lo), max(lo, hi))
```

`trimHead`/`trimTail`（`Project.swift:242-261`）除了改 `start/duration/sourceStart`，还会 **修淡变**（`clampFades`）和 **平移关键帧**（`transform?.zoom?.shift/fit`）——这个"改时长要顺手修补片段内效果"的细节，是我们 9 轨里 KFN 轨必须学的。

### 3.4 ripple 家族（三档，别混用）

| 招式 | 影响面 | 代码 |
|---|---|---|
| `remove(ripple:true)` | 只把**该轨**后方左移 | `Project.swift:939-948` |
| `rippleRemove(from:to:tracks:)` | **指定轨集合**同步左移（保持音画同步） | `Project.swift:953-965` |
| `retime(sticky:)` + `carried(by:)` | 变速/改时长时**贴边联动**，被撞到的往后推 | `Project.swift:990-1068` |

`carried(by:)`（`:1033-1068`）用 BFS 沿"接触边"传播位移，且"被编辑的 clip 自己不传播"（`:1050`），避免重复计算。

### 3.5 吸附实现（可直接照抄成 JS）

```swift
private func snap(_ candidates: [Double], to targets: [Double], pixels: CGFloat = 8) -> (delta: Double, target: Double)? {
    guard snappingActive else { return nil }
    let threshold = Double(pixels / pps)      // 像素 → 秒
    var best: (delta: Double, target: Double)?
    for c in candidates { for t in targets {
        let d = t - c
        if abs(d) <= threshold, best == nil || abs(d) < abs(best!.delta) { best = (d, t) }
    } }
    return best
}
```
`TimelineCanvas.swift:350-361`。`⌘` 反转吸附开关（`:346-348`）。

### 3.6 undo/redo：快照 + 合并

```swift
private var undoStack: [Project] = []      // 整份值类型快照，上限 200
private var redoStack: [Project] = []
private var liveSnapshot: Project?          // 拖拽期间的"起点"
```
`EditorModel.swift:195-200`、`:964-965`（截断到 200）。

- 单步变更：`mutate`（`:958-970`）——`commitLive()` → 改副本 → `sanitize()`（`Project.swift:1314-1331`）→ **`guard p != project`（值相等才产生 undo 步）** → push。
- 连续变更（拖拽/滑杆）：`live`（`:988-1011`）——首次记 `liveSnapshot`，0.8s 无新变更则 `commitLive()` 合并为一步（`:1006-1010`）。
- `undo`/`redo`（`:1035-1081`）：整份替换，但**素材库与 Magic 历史不回滚**（`:1040-1047`），这是"撤销剪辑但别撤销导入"的产品判断。
- 有 Playhead/选区失效清理：`didChange`（`:1083-1105`）。

### 3.7 快捷键（默认表，`Shortcuts.swift:212-252`）

| 键 | 动作 | 键 | 动作 |
|---|---|---|---|
| `Space` | 播放/暂停 | `⌘K` | 播放头分割 |
| `←/→` | 逐帧 | `↑/↓`、`⇧←/⇧→` | 上/下一个编辑点 |
| `Q` / `W` | ripple trim 头/尾 | `⌫` / `⇧⌫` | 删除 / ripple 删除 |
| `V`/`A` | 选择工具 | `C` | 刀片工具 |
| `S` | 吸附开关 | `R` | sticky 开关 |
| `K` | skimming 开关 | `⇧S` | 音频刮擦 |
| `M` | 加标记 | `I`/`O`/`⇧X` | in/out/清区间 |
| `⌘=`/`⌘-`/`⌘0` | 缩放/适配 | `L` | 循环 |

快捷键是**可改的**（`KeyCombo: Codable`，`Shortcuts.swift:5-30`，存 UserDefaults）。

---

## 4. 状态管理与持久化

### 4.1 前端 store

- `EditorModel: ObservableObject`（`EditorModel.swift:52`），`@Published project: Project` + 选区 + 播放头 + 视图状态分离：
  - `TimelineViewState`（`:17-36`）：`pps`（每秒像素）、`scrollX/Y`、`rowHeight`——**缩放/滚动不属于文档**。
  - `Clock`（`:37-44`）：播放时钟。
- 视图与模型靠 Combine 订阅刷新：`model.objectWillChange.sink { self?.needsDisplay = true }`（`TimelineCanvas.swift:169`）。
- 重建节流：`setNeedsRebuild`（`:1112-1124`）合并 30ms 内的重建请求，拖拽时 `rebuildSuspended`（`:1107-1110`）。

### 4.2 项目文件格式：`.room` = 单个 JSON

```swift
struct SavedDocument: Codable { ... }     // EditorModel.swift:46-52
let encoder = JSONEncoder(); encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
let data = try? encoder.encode(SavedDocument(project: saved))
```
写盘 `EditorModel.swift:745-750`：**prettyPrinted + sortedKeys + `.atomic`**。JSON 可读、可 diff、可外部工具改——这点和我们 `timeline/*.json` 的取向一致。

素材寻址：`MediaAsset.path` 绝对路径 + `relativePath`（`Project.swift:534-555`），`stampRelativePaths`（`:557-572`）在保存时算相对项目目录的路径，`resolveMovedMedia`（`:576-594`）打开时按相对路径找回——**"工程搬目录后素材还能找到"**，我们的 `src: "src/EP01.mp4"` 相对路径思路相同，但缺"搬走后自动重定位"。

### 4.3 自动保存与崩溃恢复

| 机制 | 实现 |
|---|---|
| 定时器 | 每 1s 检查（`EditorModel.swift:668-670`） |
| 触发条件 | `isDirty && liveSnapshot == nil && !needsRestore && !autosaveInFlight && 距上次编辑 > 2s`（`:734-735`）——**拖拽中绝不落盘** |
| 写入 | 后台队列编码 + `.atomic`（`:745-751`），主线程不阻塞播放 |
| 草稿 | 未命名工程写到 `~/Library/Application Support/Editroom/Recovery/Untitled.room`（`:686-695`） |
| 崩溃恢复 | 启动 `restoreIfNeeded`（`:861-887`）读回草稿并置 `isDirty` |
| 关闭开关 | Auto-save 关掉时，**项目文件只在 Save 写，但草稿照写**（`:718-720`、`:767-789`） |

这个"**编辑即草稿、显式即正本**"的双层策略，比我们现在的"零写盘"更适合做可编辑控制台。

---

## 5. 渲染/预览

| 层 | 技术 | 证据 |
|---|---|---|
| 时间轴绘制 | `NSView.draw(_:)` 直接 CoreGraphics 画，**不是 Canvas/WebGL**；胶片带、波形、调色轮都是自绘 | `TimelineCanvas.swift:1425` `draw(_:)`、`:1721` `drawRuler`、`:1884` `drawClip`、`:2209` `drawFilmstrip`、`:2279` `drawWaveform` |
| 合成 | `AVMutableComposition` 拼轨道 + `AVMutableAudioMix` 混音 | `Engine/CompositionBuilder.swift:108`、`:263`、`:330` |
| 预览播放 | AVFoundation 解码 + `AVSampleBufferDisplayLayer`/VideoToolbox，CIImage/Metal 做效果 | `Engine/PlaybackEngine.swift`、`Engine/TimelineCompositor.swift`、`Engine/ClipEffects.swift:11-12`（共享 Metal CIContext） |
| 帧缓存/刮擦 | 预生成 scrub cache（低分辨率帧序列），拖播放头不重新解码 | `Engine/ScrubCache.swift`、`Engine/ScrubStrips.swift`；`TimelineCanvas.swift:982-993`（trim 时直接推缓存帧） |
| 音画同步 | 独立音频流 `AVAssetReader` 读 composition，音频时钟驱动；`AudioStream.swift:9`、`:754-758` | |
| 音频处理 | LUFS 响度、限幅、EQ、降噪（`Loudness.swift`、`Limiter.swift`、`EqualizerFilter.swift`、`AudioEnhancer.swift`） | |

**对我们的意义**：这一层**完全不可移植**（AVFoundation 是 macOS 私有栈），而且**也不该移植**——我们的成片渲染应继续交给 tela / ffmpeg，控制台只做"帧级缩略图 + `<video>` 预览"。Editroom 值得抄的只有两点：
1. **trim 时显示落点帧**（`showTrimFrame` `TimelineCanvas.swift:968-994`）：拖边时把"新首帧/新尾帧"推到预览区，并标 `In`/`Out`；
2. **scrape 缓存**思路：预生成 1 帧/0.5s 的缩略条，时间轴胶片带和 trim 预览共用（我们可用 `ffmpeg -vf fps=2,scale=...` 离线生成）。

---

## 6. 导出与后端依赖

| 项 | 事实 | 证据 |
|---|---|---|
| 格式 | `Video(mp4 h264/hevc)` / `Audio(wav)` / `FCPXML` | `Engine/Exporter.swift:6-9` |
| 尺寸 | 序列原尺寸，或竖屏 9:16 / 方 1:1 / 4:5，可指定 reframe 中心点 | `Exporter.swift:20-60` |
| 区间 | 只导 in/out 区间（内部先 `cropped` 再导出） | `Exporter.swift:26-33`；`Project.swift:743-755` |
| 响度 | 目标 LUFS（-14 等）+ 真峰值 -1 dBTP + 限幅回补 | `Exporter.swift:145-162`、`:188` |
| 管线 | `AVAssetReader` →（可选 CI 滤镜/限幅）→ `AVAssetWriter`，带 stall 检测 | `Exporter.swift:365-367`、`:447-448`、`:605` |
| 外部依赖 | 仅当 AVFoundation 打不开容器时，调**独立进程** ffmpeg 转封装/转码 | `MediaStore.swift:801-808`、`MediaInfo` 探测 `:130-152` |
| 后端服务 | 无。全本地，无服务器依赖 | — |
| 与 AI 的接口 | 本机 MCP：`127.0.0.1:47920/mcp`，Streamable HTTP，工具面 ~40 个 | `MCP/MCPServer.swift:6-17`、`MCP/MCPTools.swift:55-146` |

MCP 工具面对我们**很有参考价值**（我们已有 `studio/mcp_server.py`，控制台也可挂一套）：

```
get_project / list_media / import_media / analyze_media / get_transcript
add_clip / add_title / move_clip / trim_clip / set_speed / set_speed_ramp
split_clip / delete_clips / remove_range / set_transition / set_audio / set_grade
history(undo|redo) / playback / save_project / export / export_status
```
`MCPTools.swift:57-144`。注意它的两个设计选择：
- **每个工具调用 = 一步 undo**（`:9-10` 注释、`:142`），
- `remove_range(start,end,tracks)` 是"整片抽时间"的**唯一入口**，`delete_clips(ripple)` 只管单轨（`:122-125`）。这个"轨道级 vs 序列级"的二分，正好对上我们 ripple 的语义。

---

## 7. 测试与工程结构

| 项 | 事实 |
|---|---|
| 单元测试 | **无 XCTest**。测试是 App 内置自检：`SelfTest.run(mediaDir:outDir:)`（`SelfTest.swift:443`），启动参数 `--selftest` |
| 覆盖 | 时间轴缩放/滚动极限（`:952-958`）、ripple trim（`:1422-1435`）、变速曲线 split/镜像（`:819-877`）、zoom 跨 split（`:1792-1837`）、覆盖写（`:2505-2515`）、MCP 全流程（`:2808-2844`）、导出响度（`:1886-1916`） |
| 断言方式 | `check("label")` 打印 `OK/FAIL` 行，人眼/脚本读日志（`:873-877`） |
| UI 测试 | 用命令行参数驱动 App 自身：`--open`/`--seek`/`--pps`/`--scrub-test`/`--loop-test`（`EditorModel.swift:265-320`） |
| CI | 无 |
| 代码卫生 | `.githooks/pre-commit` 拦 API Key、token、私钥、家目录路径（`.githooks/pre-commit:1-30`）——**这条我们该抄**（我方 `.gitignore` 已排除 `studio_config.json`，但缺提交期扫描） |
| 目录结构 | `App/`（生命周期/快捷键/自检）、`Model/`（数据+编辑算子）、`Engine/`（播放/导出/效果）、`UI/`（AppKit/SwiftUI）、`MCP/`、`Magic/`（AI 剪辑）、`Vendor/` |

**判读**：工程分层很干净（Model 层零 UI 依赖，纯值类型 + pure mutating 函数，`SelfTest` 直接调 Model 就能测），**这个分层是我们该抄的**；但测试基础设施（必须 macOS GUI）对我们零价值。

---

## 8. 适配判断

### 8.1 可以"借"的（设计/算法级，附我方落点）

> 说明：由于语言与平台不同，**没有"复制文件即可用"的项**。下表是"按行号读懂 → 用 JS/Python 重写"的移植清单，按性价比排序。

| # | 借用内容 | Editroom 证据 | 我方落点（新建/改造） | 工作量 |
|---|---|---|---|---|
| 1 | **编辑算子签名与语义**：`split(ids:at:)` / `remove(ripple:)` / `rippleRemove(from:to:tracks:)` / `resolveOverlaps(keeping:)` / `trimLimits` / `fits` / `pullLeft` / `closeAllGaps` | `Project.swift:778-796`、`:865-910`、`:912-948`、`:953-965`、`:1071-1082`、`:1256-1286` | 新建 `recut/edit.py`，纯函数、入参出参都是 dict，逐一对应 | 3-4 人日 |
| 2 | **吸附**：像素阈值 + 候选/目标笛卡尔积 + 最近者胜 | `TimelineCanvas.swift:350-361`、目标集合 `Project.swift:757-767` | `web/js/edit/snap.js`（约 30 行） | 0.5 人日 |
| 3 | **拖拽状态机**：Zone × Drag 枚举 + 3px 死区 + overrides 只在内存 + mouseUp 一次提交 | `TimelineCanvas.swift:70-105`、`:599-662`、`:754-800` | `web/js/edit/drag.js` | 2-3 人日 |
| 4 | **快照 undo + live 合并**：整份文档快照（200 上限）+ 0.8s 合并 + 值相等才入栈 | `EditorModel.swift:195-200`、`:958-970`、`:988-1011`、`:1023-1033` | `web/js/edit/store.js` + 后端 `recut/history.py`（服务端也要有一份，防刷新丢失） | 2-3 人日 |
| 5 | **`sanitize()` 收尾**：删除孤儿 clip、纠正负起点、修补淡变/曲线 | `Project.swift:1314-1331` | `recut/edit.py::sanitize`，命令处理最后一步必调 | 0.5 人日 |
| 6 | **帧量化与容差体系**：`snapFrame`、`minClip=1/60`、比较容差 `0.5/fps` | `Project.swift:664-670`、`:915`、`:960` | `recut/edit.py::quantize`，与 `project.json.fps`(24) 绑定 | 0.5 人日 |
| 7 | **时间码解析/格式化**（`HH:MM:SS:FF` ↔ 秒） | `Project.swift:1344-1396` | `web/js/edit/timecode.js` + Python 同名函数 | 0.5 人日 |
| 8 | **MCP 工具面命名与粒度**（尤其 `remove_range` vs `delete_clips(ripple)`） | `MCPTools.swift:121-125`、`:142` | 扩 `studio/mcp_server.py` 或控制台新增 `mcp_edit.py` | 1-2 人日 |
| 9 | **双层保存**：编辑即草稿（Recovery），显式才写正本；后台线程 + atomic | `EditorModel.swift:734-817` | 后端 `recut/autosave.py`（复用 `store.write_json_atomic:86-99`） | 1-2 人日 |
| 10 | **trim 显示落点帧** + 胶片带/波形缓存 | `TimelineCanvas.swift:968-994`、`:2209-2355` | `web/js/edit/preview.js` + `ffmpeg` 离线缩略条 | 2 人日 |
| 11 | **提交期密钥扫描 hook** | `.githooks/pre-commit:1-30` | 我方 `.githooks/pre-commit` | 0.5 人日 |
| 12 | **可改快捷键表**（数据驱动，不是硬编码 switch） | `Shortcuts.swift:5-30`、`:212-252` | `web/js/edit/keys.js`（默认表对齐 `Q/W/⌘K/⇧⌫`） | 0.5 人日 |

**合计可借项：约 14-19 人日**，但这只是"编辑内核 + 交互"，不含锚点联动与写回（见 8.3/8.4）。

### 8.2 必须改造才能进 vanilla JS + Python 的

| Editroom 做法 | 为什么不能照搬 | 改造方案 |
|---|---|---|
| `Project` 值类型 + `Equatable` 快照 undo | JS 没有值语义；`JSON.parse(JSON.stringify())` 对 240s/154 事件尚可，但每次拖拽都深拷贝会卡 | 用浅层 patch（命令日志）+ 每 N 步全量快照；或 `structuredClone`（现代浏览器）+ 拖拽期间不拷贝 |
| Combine/`objectWillChange` 驱动重绘 | 无框架 | 单 `store.subscribe(fn)` + `requestAnimationFrame` 合帧重绘 |
| `NSView` 逐帧 `draw(_:)` 画 9 条轨 | DOM 节点太多会掉帧（154 事件 × 多段） | 时间轴用 `<canvas>` 画块/波形，交互命中用几何计算（`hitTest` 纯函数），DOM 只做行标签与 tooltip |
| `trimLimits` 依赖"素材真实时长" | 我方 `src` 是视频文件，时长需探测（ffprobe） | 探测结果缓存进 `features/media_probe.json`，无探测时退化为"不限制源尾" |
| `AVMutableComposition` 预览 | macOS 私有 | `<video>` 单文件预览 + 自绘时间轴；多轨合成预览留给 tela/ffmpeg 出片 |
| `duckUnder` 音频闪避在渲染层实现 | 我们不出片 | 只做**模型与校验**（A02 `duck.target/depth_db` 已有），出片仍由 `s9_bgm` 负责 |
| `SelfTest` 内置自检 | 需要 GUI | 用 Python `unittest` 测编辑算子（纯函数），用 node 测前端纯函数（我方已有 20 条 node 测试传统） |

### 8.3 与 9 轨语义的冲突（按严重度）

**1. 时间基准冲突（最严重）：绝对时间 vs 锚点引用**
Editroom 所有 clip 的 `start` 都是绝对秒，改 V01 不会影响别人。我方 `kfn/fx/trn/flt/A01/A04` 用 `at: "U003"` / `target` 锚到剪段，时刻由 `resolve_time()`（`recut/timeline.py:97-115`）解析；**只要 V01 被 trim/split/ripple，所有下游事件时刻都会变**。
→ 必须自研"锚点重算 + 显式时刻迁移策略"：锚点事件跟随（推荐），显式 `t` 事件按"是否落在被删区间"分流（保留/平移/进 `needs_review`）。**Editroom 对此零参考**。

**2. 轨道语义冲突：同质容器 vs 固定语义通道**
Editroom 轨道是同质容器，可任意增删（`Project.swift:828-843`），轨道本身无业务含义；我方 9 轨是**固定语义通道**（`timeline.py:32-42`），其中 `slots` 是纯派生（`:168-182`）。`addTrack/removeTrack` 不适用，`slots` 永远不可编辑（否则四态/计数会与 `state.json`、`ledger.json` 打架）。

**3. 转场位置冲突：挂在 clip 上 vs 独立事件表**
Editroom 的 `transitionIn` 挂在**入点 clip**，且会为了凑素材余量**反向裁剪前一段**（`Project.swift:1155-1175`），甚至让整片变短（`:1152-1154` 注释）。我方 TRN 是独立轨的独立事件（`B4_events.json` `TRN-001` dissolve 0.6s、`TRN-002` cut 0.0s），**不允许自动裁 V01**——那会改掉 `s9` 的剪段真源。
→ 要么保留 TRN 为真源、把 Editroom 的"余量检查"降级为**校验+警告**；要么把 TRN 改成派生（从 V01 的 `transitionIn` 生成），但这会破坏 `schema`/测试/审计链。**建议前者**。

**4. 覆盖写冲突：Editroom 切线，我们叠层**
`resolveOverlaps`（`Project.swift:865-910`）会把被压住的 clip 切开。我方 FX 卡片、A04 音效是**叠加**在 V01 之上（不同轨/不同类），不该覆盖 V01；只有**同轨**（V01 内两个 unit）才需要覆盖/顶开语义。照搬会误伤。

**5. 关键帧冲突：预置四点曲线 vs KFN 的 kind 模型**
我方 KFN 数据是 `kind: push_in|hold|shake` + `at/target`，**没有参数也没有曲线**。Editroom 的 `SpeedRamp/ZoomMove/AxisMove` 是"固定形状 + 四个时间点"，没有通用关键帧（§2.4）。
→ 需要先定义 KFN 的参数 schema（如 `push_in: {from_scale, to_scale, ease}`），再决定是否引入关键帧列表。**这一步是产品决策，不是移植**。

**6. 音视频联动冲突：linkID 配对 vs 三条独立音轨**
Editroom 的 `linkID` 是"同一素材的 video+audio 对"（`EditorModel.swift:2090-2113`）。我方 A01/A02/A04 是独立素材，不存在配对；真正的关系是 **A02 duckUnder A01** 这种跨轨闪避——恰好对上 `Track.duckUnder/duckDB`（`Project.swift:24-26`），但 `linkID` 语义不适用。

**7. 素材寻址冲突：MediaAsset 库 vs `src` 字符串**
Editroom 有资产库（UUID + 绝对/相对路径 + 探测到的时长/帧率，`Project.swift:534-555`）。我方直接写 `src: "src/EP01.mp4"`，无 UUID、无探测元数据。
→ 若不引入 `assets` 层，`trimLimits` 的"素材余量"上限无法计算，trim 只能靠 `src_out_s` 自证。**建议补一个只读 probe 缓存**（ffprobe 一次性），但**不要**引入完整资产库（会与 tela 的输出目录管理重复）。

**8. 撤销边界冲突：整份文档快照 vs 多文件真源**
Editroom undo 是整份 `Project` 快照，包含素材库（且有"素材库不回滚"的例外，`:1040-1047`）。我方真源是 6 个 JSON，且 `state.json`/`ledger.json` 由生成链持续写入——**整份快照回滚会覆盖流水线刚写的数据**。
→ undo 必须限定在"时间轴文件的可编辑字段子集"，且写回带 `revision` 戳（读时记录 mtime/hash，写时校验未变，否则要求用户确认）。**这是最大的工程风险，不是算法问题**。

### 8.4 接入成本（人日量级，单人）

| 阶段 | 内容 | 人日 |
|---|---|---|
| A | `recut/edit.py`：编辑算子（split/trim/ripple/overlap/fits/pullLeft/closeGaps）+ 帧量化 + sanitize + 单测 | 4-6 |
| B | 写回层：命令式 API `POST /api/timeline/apply`、revision 校验、`write_json_atomic`、`.bak` 备份、只读 GET 契约保持 | 3-4 |
| C | 锚点联动：`at/target` 重算、显式 `t` 的迁移策略、`needs_review` 产出、9 轨一致性校验 | 3-5 |
| D | 前端编辑交互：canvas 时间轴、拖拽状态机、trim、框选、吸附、播放头、快捷键 | 6-9 |
| E | undo/redo + 草稿（前端 store + 后端 history） | 2-3 |
| F | 预览：`<video>` + trim 落点帧 + 缩略条 | 2-3 |
| G | 测试与门禁改造：新增写测试、**修掉"GET 只读 mtime"断言**（`tests/test_api.py:147-161`、`tests/test_timeline.py:54-59`）、前端 node 测 | 3-4 |
| **合计（完整可交付编辑台）** | | **23-34** |
| MVP（仅 V01 的 trim/split/ripple + undo + 写回 + 只读轨跟随展示） | A(裁剪版)+B+C 的校验部分+G | **10-14** |

前置依赖：`ffprobe` 可用（`probe_program` 已有，`console_server.py:99-101`）。

### 8.5 主要风险

| 风险 | 说明 | 缓解 |
|---|---|---|
| **双写/数据踩踏** | 控制台写 `timeline/*.json` 时，`s9` 流水线可能正在写 `state.json`/`ledger.json`；`ARCHITECTURE.md:79` 已明确"写回会把控制台变成第二个真源" | 写回只碰 `timeline/*`，加 `.lock` + `revision` + 自动 `.bak`；`state.json` 永不写 |
| **锚点漂移未定义** | trim 后 KFN 只剩 `at` 没 `t`、或 TRN 落在被删段内，语义不清 | 先写一份"锚点迁移规则"（建议：跟随；跨删除区间 → `needs_review`），并用测试锁死 |
| **帧量化不一致** | Python `round()` 是银行家舍入，JS `Math.round` 是 half-up；24fps 下 0.5 帧误差会导致 `dur` 与 `src_out - src_in` 对不上，触发 `schema.validate_a02_event` 的 `E_DUR_MISMATCH`（`recut/schema.py:45-48`，容差 0.05s） | 统一 `quantize(t) = round(t*fps)/fps` 的**同一实现**（Python 用 `math.floor(x+0.5)`），并保留 0.05s 容差 |
| **只读门禁自相矛盾** | 现有 3 处测试断言"GET 后 mtime 不变"，加写接口后必须区分"读接口仍只读"与"写接口存在" | 保留 GET 只读测试，新增写测试独立目录（temp project），不放松原断言 |
| **性能** | 真实项目 154 镜 / 240s / 数百事件；DOM 渲染会掉帧 | canvas 绘制 + 视口裁剪（只画 `scrollX..scrollX+width` 的块） |
| **许可证** | MIT 允许，但**逐行翻译 Swift 到 JS 仍属衍生作品**，需保留版权声明 | 只借"算法与契约"，代码自行实现；如确需对齐某段，在该文件头注明来源与 MIT 声明 |
| **上游不稳定** | 4 周 624 commit、单作者、无 CI；API/数据模型随时变 | 固定参考 commit（`bc3d5ae`），只在报告/注释里引用行号 |

### 8.6 结论：**只参考设计（不采用 / 不移植代码）**

| 选项 | 判断 | 理由 |
|---|---|---|
| 采用（引入其代码/作为依赖） | ❌ | Swift/macOS 原生，无 Web 层；无法在我方 Python + vanilla JS 栈运行；引入等于重写平台 |
| 移植（逐文件翻译） | ❌ | 46.7k 行 Swift，重依赖 AppKit/AVFoundation；翻译成本 > 自研；且衍生作品义务与维护负担不可控 |
| **借设计（推荐）** | ✅ | 编辑语义（覆盖/裁剪/ripple/吸附/undo 合并/命令式 MCP 工具面）是**语言无关**的成熟答案，按 §8.1 的 12 条落点重写，MVP 10-14 人日可交付 |
| 放弃（不看） | ❌ | 它把"剪辑工作台该有的手感"（3px 死区、像素级吸附、sticky 联动、trim 预览帧、草稿式保存）都实现并验证过了，这些细节自己踩坑更贵 |

**一句话给决策层**：Editroom 是一份**高质量的剪辑语义参考实现**，不是可复用的库。我们该做的是"照着它的行为规格，用我们的栈实现 9 轨编辑内核"，并且**第一件事不是写拖拽，而是定死锚点迁移规则与写回边界**——这两件是它帮不了我们的、也是决定这个工作台能不能交付的关键。

---

## 9. 建议的最小落地路线（供排期参考）

1. **P0 规格**（1-2 人日）：写 `docs/EDIT_MODEL.md`——V01 可编辑字段、9 轨联动规则、锚点迁移策略、revision/备份协议。**先文档后代码**。
2. **P1 内核**（4-6 人日）：`recut/edit.py` 纯函数 + `tests/test_edit.py`（split 保 `src_in+src_out` 连续、ripple 后 `t0` 连续、trim 不越界、sanitize 幂等）。
3. **P2 写回**（3-4 人日）：`POST /api/timeline/apply`（单命令 + 幂等键 + revision）+ `.bak`；GET 契约不变。
4. **P3 交互**（6-9 人日）：canvas 时间轴 + 拖拽/trim/框选/吸附 + `Q/W/⌘K/⇧⌫`。
5. **P4 undo/预览**（4-6 人日）：快照 undo + 草稿 + trim 落点帧。
6. **P5 门禁**（3-4 人日）：把"零写盘"测试拆成"GET 只读 / POST 受控写入"两套；前端纯函数 node 测试。

---

## 10. 证据索引与复现

```bash
# Editroom
git clone https://github.com/robbietilton/Editroom.git && cd Editroom
git rev-list --count HEAD                    # 624
git shortlog -sne HEAD                       # 作者集中度
sed -n '605,640p' Editroom/Model/Project.swift          # Project 模型
sed -n '912,965p' Editroom/Model/Project.swift          # split / remove / rippleRemove
sed -n '958,1033p' Editroom/Model/EditorModel.swift     # mutate / live / commitLive
sed -n '70,105p'  Editroom/UI/TimelineCanvas.swift      # 拖拽状态机
sed -n '818,951p' Editroom/UI/TimelineCanvas.swift      # move / trim
sed -n '55,146p'  Editroom/MCP/MCPTools.swift           # 工具面

# 我方对照（feature/manju-recut-console）
git fetch origin feature/manju-recut-console
git show FETCH_HEAD:manju-recut-console/recut/timeline.py | sed -n '32,42p;148,249p'
git show FETCH_HEAD:manju-recut-console/console_server.py | sed -n '207,283p'
git show FETCH_HEAD:manju-recut-console/docs/ARCHITECTURE.md | sed -n '76,81p'
git show FETCH_HEAD:manju-recut-console/README.md | sed -n '115,123p'
```

### 关键行号速查

| 事实 | 位置 |
|---|---|
| MIT | `LICENSE:1-3` |
| 时间轴模型 | `Editroom/Model/Project.swift:14-51`（Track）、`:167-262`（Clip）、`:605-640`（Project） |
| 转场模型 | `Editroom/Model/Project.swift:268-284`、`:1135-1175` |
| 无通用关键帧 | `Editroom/Model/SpeedRamp.swift:7-122`、`ZoomMove.swift:5-50` |
| 帧量化 | `Editroom/Model/Project.swift:664-670` |
| 覆盖写 | `Editroom/Model/Project.swift:865-910` |
| split / ripple | `Editroom/Model/Project.swift:912-965` |
| 裁剪限位 | `Editroom/Model/Project.swift:778-796` |
| 吸附 | `Editroom/UI/TimelineCanvas.swift:346-361` |
| undo 合并 | `Editroom/Model/EditorModel.swift:958-1033` |
| 自动保存/恢复 | `Editroom/Model/EditorModel.swift:686-817` |
| 导出 | `Editroom/Engine/Exporter.swift:6-60`、`:365-448` |
| MCP 工具面 | `Editroom/MCP/MCPTools.swift:55-146` |
| 我方 9 轨标签 | `manju-recut-console/recut/timeline.py:32-42` |
| 我方只读聚合 | `manju-recut-console/recut/timeline.py:148-249` |
| 我方零写接口 | `manju-recut-console/console_server.py:207-283` |
| 我方只读理由 | `manju-recut-console/docs/ARCHITECTURE.md:79`、`README.md:122` |
| 我方只读测试 | `manju-recut-console/tests/test_api.py:147-161`、`tests/test_timeline.py:54-59` |
