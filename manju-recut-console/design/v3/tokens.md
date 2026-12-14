# design/v3 · 设计 token

> 来源：`web/css/tokens.css`（现状）派生，遵循 `plan.md D-11`：原型与落地同一套 token。
> 新增两套**互斥**命名空间：九态 `--state-*`（runner 节点）与镜槽四态 `--slot-*`（生成候选），
> 二者交集为空（`data-model.md V-05`，C-06 回归门）。
> 除 `tokens.css` 的 `:root` / `[data-theme="light"]` 外，其余样式不得出现颜色字面量。

## 1. 表面与文字

| token | 暗色 | 亮色 | 用途 |
|---|---|---|---|
| `--color-bg` | `#0b0d12` | `#f3f5f9` | 页面底 |
| `--color-surface` | `#12151c` | `#ffffff` | 卡片/面板 |
| `--color-surface-2` | `#171b24` | `#f7f9fc` | 次级面（输入、行 hover） |
| `--color-surface-3` | `#1d222d` | `#eef1f7` | 三级面（进度槽、Toast） |
| `--color-line` | `#262d39` | `#dde3ec` | 常规描边 |
| `--color-line-strong` | `#354052` | `#c3ccda` | 强描边/按钮边 |
| `--color-overlay` | `rgba(11,13,18,.72)` | `rgba(23,27,36,.42)` | 遮罩 |
| `--color-text` | `#e9edf5` | `#161b24` | 主文字 |
| `--color-text-dim` | `#a6afc1` | `#4a5464` | 次文字 |
| `--color-text-mute` | `#6d7789` | `#7b8698` | 弱文字/说明 |

## 2. 语义色

| token | 值 | 用途 |
|---|---|---|
| `--color-accent` | `#4d8dff` / `#2f6fe4` | 主操作、选中、链接 |
| `--color-ok` | `#2fbf85` | 通过、只读标记 |
| `--color-warn` | `#e8a33d` | 待确认、超限、演示数据 |
| `--color-err` | `#f0616d` | 失败、危险操作 |

## 3. 九态（runner 节点，唯一编码 · E4）

| token | 值 | 符号 | 含义 | 判据 |
|---|---|---|---|---|
| `--state-idle` | `#64748b` | ○ | 未跑 | 依赖未满足或从未执行 |
| `--state-queued` | `#7c8ba5` | ◷ | 排队 | 已派发未开始（在飞 ≤ 1） |
| `--state-running` | `#e8a33d` | ◐ | 在跑 % | 有进度百分比 |
| `--state-gated` | `#8b7bff` | ⏸ | 待人闸 | agent/heavy 待人工确认 |
| `--state-done` | `#2fbf85` | ● | 已过 | 产物齐且新鲜 |
| `--state-fail` | `#f0616d` | ✕ | 失败 | 退出码 ≠ 0 |
| `--state-waived` | `#4aa3a3` | ⊘ | 豁免 | 人工豁免且留痕 |
| `--state-stale` | `#c084fc` | ⟳ | 陈旧失效 | 上游 mtime 更新 |
| `--state-blocked` | `#ef4444` | ⛔ | blocked | `up_bad` 非空 |

使用规则：

1. 九态只由 `compute()` 产出，前端只做符号/颜色映射（D-02）。
2. `up_bad` 非空时状态词必须是 `blocked`，不得显示为 `idle`。
3. 状态色不得用于非状态语义（如品牌强调用 `--color-accent`）。

## 4. 镜槽四态（生成候选，E16）

| token | 值 | 含义 | 判据（`recut/timeline.py::slot_state`） |
|---|---|---|---|
| `--slot-selected` | `#059669` | 选定 | `state.GEN.by_lens[l].selected` 存在 |
| `--slot-passed` | `#2563eb` | 过闸 | 有 `SEL` 事件未选定 |
| `--slot-producing` | `#d97706` | 在产 | 队列有该 lens 任务 |
| `--slot-pending` | `#4b5563` | 待产 | 其余 |

优先级：选定 > 过闸 > 在产 > 待产。**与九态交集为空**，不得混用同一色板或同一图例。

## 5. 轨道色（低饱和，避免抢注意力）

| token | 值 | 轨道 |
|---|---|---|
| `--track-v01` | `#3a465e` | 剪段 V01 |
| `--track-kfn` | `#4d8dff` | 关键帧 |
| `--track-fx` | `#a06bff` | 特效 |
| `--track-trn` | `#2bb3c9` | 转场 |
| `--track-flt` | `#5b6678` | 滤镜 |
| `--track-narration` | `#c79a3e` | A01 旁白 |
| `--track-bgm` | `#2f9e7e` | A02 BGM |
| `--track-beat` | `#e06a6a` | A04 卡点 |

## 6. 字号 / 间距 / 圆角 / 尺寸

| 组 | token | 值 |
|---|---|---|
| 字号 | `--text-xs` / `sm` / `md` / `lg` / `xl` / `2xl` | 11 / 12 / 13 / 15 / 19 / 24 px |
| 字体 | `--font-sans` / `--font-mono` | 系统无衬线 / 等宽（数字与 ID 一律 mono） |
| 间距 | `--space-1..8` | 4 / 8 / 12 / 16 / 20 / 24 / 32 / 44 px |
| 圆角 | `--radius-xs/sm/md/lg/pill` | 4 / 6 / 10 / 14 / 999 px |
| 阴影 | `--shadow-panel` / `--shadow-pop` | 面板 / 浮层 |
| 结构 | `--nav-width` / `--rail-width` / `--header-height` | 208 / 344 / 56 px |

## 7. 可访问性与对比

- 正文 `--color-text` 对 `--color-surface` 对比度 ≥ 12:1；`--color-text-mute` ≥ 4.6:1（AA）。
- 状态不只靠颜色：九态与四态都附带符号/文字（`○ ◷ ◐ ⏸ ● ✕ ⊘ ⟳ ⛔`），满足色盲可辨。
- 风险级别不只靠颜色：按钮右上角显示 `L1/L2/L3` 文本徽标。
- 焦点可见：`:focus-visible` 统一 2px accent 外描边。
- 动效克制：仅 120ms 背景/边框过渡；无自动轮播；尊重「静态」阅读。

## 8. 与代码的映射

| 本文件 | 落地位置 |
|---|---|
| `design/v3/tokens.css` | 原型 |
| `web/css/tokens.css` | 生产（合并时只增补 `--state-*` / `--slot-*`，不改既有值） |
| 九态符号 | `compute()` 输出的 state 枚举 → 前端映射表 |
| 镜槽四态 | `recut/timeline.py::slot_state()` |
