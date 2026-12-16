# 借用清单（provenance）

来源：本仓库根目录（Tela-H3-Studio，HEAD `b1b21ad`，分支 `main`）。**根目录文件未做任何修改**：
本目录是新增子目录，只从根目录读取代码与约定。

## 1. 逐行借用（有实际代码复制）

| 本目录文件 | 来源 | 改动 |
|---|---|---|
| `third_party/tela_studio/launcher.py` → `ensure_utf8_stdio()` | 根目录 `run_tela.py` L30–L40 `_ensure_utf8_stdio` | 去掉 `sys.path`/CWD 注入，只保留 UTF-8 stdio；改名公开；用 `setdefault` 不覆盖调用方设置 |
| `third_party/tela_studio/launcher.py` → `pick_free_port()` | 根目录 `run_tela.py` L63–L73 `_pick_free_port` | 保留"起 30 个端口、全占用回退首选项"语义；改为可传参 |
| （不借用） | 根目录 `run_tela.py` L76–L140 supervisor / 退出码 42 更新重启 | 控制台无更新流程 |

## 2. 思路复刻（未逐行拷贝，方法同源）

| 本目录 | 来源 | 说明 |
|---|---|---|
| `recut/store.py::write_json_atomic` | 根目录 `studio/app.py::_atomic_write_json` | 同目录临时文件 + `fsync` + `os.replace`，避免半截 JSON |
| `recut/tela_bridge.py` | 根目录 `studio/app.py` 的 `/api/queue`、`/api/queue/pause`、`/api/task/cancel` | 按 HTTP 契约调用，不 import、不复制 `task_queue.py` |
| `recut/store.py::project_dir` | 根目录 `studio/app.py` 的路径校验约定 | 白名单正则 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` |
| `console_server.py` 错误形状 `{"ok": false, "error": ...}` | 根目录同一套 API 约定 | 保持同构，便于将来共用前端壳 |

## 3. 明确没有借用

`studio/task_queue.py`、`studio/model_registry.py`、`studio/updater.py`、`studio/mcp_server.py`、
`studio/h3_prompt_skill.py`、`studio/static/index.html`（578KB 单页）、`static/locales/*`、
`tools/build_release.py`、`tools/audit_i18n.py`。

理由：这些都与"跑 tela 引擎"强耦合（显存预算、模型下载、更新包白名单、MCP 工具面），
重剪控制台不需要；背过来反而会让两边升级互相牵制。

## 4. 可选复用清单（供后续，带行号）

| 设施 | 位置 | 复用条件 |
|---|---|---|
| 原子 JSON 写 | `studio/app.py` 的 `_atomic_write_json` | 已复刻 |
| 空闲端口 + UTF-8 stdio | `run_tela.py` L30–L73 | 已借用 |
| 队列暂停/重排/删除语义 | `studio/task_queue.py` 的 `QueuePauseReq` 等 | 需先决定是否共用同一队列，否则双写 |
| SSE 日志推送 | `studio/app.py` 的 `/api/logs/stream` | 只在需要实时任务日志时借 |
| 三语词典与审计 | `studio/i18n.py`、`tools/audit_i18n.py`、`tests/i18n.test.cjs` | 前端要做多语时再借；本目录 v0 中文单语 |
| 发布门禁 | `studio/updater.py::validate_update_archive`、`tools/build_release.py` | 本目录暂无发布包需求 |

## 5. Editroom（MIT）·只借算法与交互契约，无代码复制

来源：`https://github.com/robbietilton/Editroom`，`main` @ `bc3d5ae`（v1.3.7，MIT）。
它是 macOS 原生 Swift/AppKit 应用（46.7k 行，AVFoundation 渲染），**与本目录无共享代码**；
下列条目全部是"读行为 → 用 Python/JS 重新实现"，用于 V01 剪辑轨。

| 本目录 | Editroom 证据 | 说明 |
|---|---|---|
| `recut/edit.py::_overlap` | `Model/Project.swift:865-910` `resolveOverlaps` | 覆盖写：被压住的段裁头/裁尾/一分为二 |
| `recut/edit.py::_split_unit` | `Model/Project.swift:912-937` `split` | 右段新 id、素材点位连续、两侧最短一帧 |
| `recut/edit.py::_ripple_delete` / `_remove_range` | `Model/Project.swift:939-965` `remove(ripple:)` / `rippleRemove` | 轨道级 vs 序列级两档 ripple |
| `recut/edit.py::_trim` 的上下界 | `Model/Project.swift:778-796` `trimLimits` | 前段尾/后段头/素材余量三重限位 |
| `recut/edit.py::quantize` / `min_dur` | `Model/Project.swift:664-670` | 帧量化 + 最短 1 帧，比较容差 0.5 帧 |
| `web/js/edit/snap.js` | `UI/TimelineCanvas.swift:350-361` | 8px 像素阈值 → 秒；候选取最近 |
| `web/js/edit/controller.js` 拖拽状态机 | `UI/TimelineCanvas.swift:70-105 / 599-662` | pending→move 的 3px 死区、预览只改样式、抬手一次提交 |
| `web/js/edit/history.js` | `Model/EditorModel.swift:195-200 / 988-1033` | 快照栈 200 步 + 0.8s 同类操作合并 |
| `console_server.py::_api_timeline_apply` 的 revision 闸门 | `Model/EditorModel.swift:958-970` 的 `guard p != project` | 只在内容真的变化时产生一步；本目录加了跨进程乐观锁 |

**没有借用**：Swift 源码、Xcode 工程、AVFoundation 合成/导出、MCP 工具实现、Sparkle 更新。
理由见 `docs/EDIT_PROTOCOL.md` §5.3 与上一轮评估：语言/平台不可桥接，且本目录出片仍归 tela。
