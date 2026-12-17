# HTTP API 契约（S8-02 / A2 层）

本文件是控制台对外的**唯一契约真源**：路由集合、参数、读写性质、错误码。
`console_server.py` 的 `GET_ROUTES` / `POST_ROUTES` 必须与本表逐条相等，由 `tools/s8_audit.py`
重算并做集合 Diff（多一条、少一条都判 fail）。

- 服务：标准库 `ThreadingHTTPServer`，`HTTP/1.1`（隧道反代需要 Content-Length + 长连接复用）
- 编码：全部 `application/json; charset=utf-8`，响应带 `Cache-Control: no-store`
- 默认主机端口：`127.0.0.1:17920`（被占用时从 17920 起取第一个空闲端口）
- 项目参数：`?project=<id>`，ID 只允许 `[A-Za-z0-9_-]`，缺省 `demo`

## 一、路由总表（14 GET + 7 POST）

| # | 方法 | 路径 | 读写 | 参数 | 响应关键字段 |
|---|---|---|---|---|---|
| 1 | GET | `/api/health` | 只读 | - | `ok`, `service`, `version`, `data_root`, `read_only`, `deps{tela,mode}`, `tela_process` |
| 2 | GET | `/api/projects` | 只读 | - | `projects[]`（demo + 已打开，含 `kind` / `path` / `current`）, `opened[]`, `demo[]`, `current`, `data_root`, `registry` |
| 3 | GET | `/api/projects/current` | 只读 | - | `ok`, `project`（或 `null`）, `current`, `registry`, `warnings[]`（目录已不可用时 `PROJECT_PATH_MISSING`） |
| 4 | GET | `/api/timeline` | 只读 | `project` | `project_id`, `duration_s`, `tracks{v01,kfn,fx,trn,flt,narration,bgm,beat_sfx,slots,sub?}`, `counts`, `warnings[]`, `unresolved[]`, `state_colors`, `revision`, `edit{enabled,tracks,ops,writable,forbidden}`, `docs{5 个可编辑文件}`, `contract{mode,missing,files,has_sub}` |
| 5 | GET | `/api/bgm/features` | 只读 | `project` | `feature_version`, `bucket_s`, `track_count`, `failed_count`, `tracks[]` |
| 6 | GET | `/api/bgm/candidates` | 只读 | `project` | `acts[]`（幕级 top-3 + 无音乐基线），无特征时 `note` |
| 7 | GET | `/api/sfx/place` | 只读 | `project` | `project_id`, `events[]`（A04），`read_only` |
| 8 | GET | `/api/sfx/kit` | 只读 | `category`, `q`, `tag`, `use_for`, `avoid_for`, `min_duration`, `max_duration`, `fit`, `limit`, `offset` | `source{version,commit,license,entry_count}`, `categories[]`, `filters`, `total`, `count`, `entries[]`（12 字段 + `audio{status,exists,path}`） |
| 9 | GET | `/api/sfx/kit/{id}` | 只读 | 路径 `id`；可选 `moment`, `voiceover=1` | `entry`（12 字段 + `audio`）, `placement{moment,sync_at,at,gain_db}` 或 `null` |
| 10 | GET | `/api/sfx/kit/audio/{id}` | 只读（二进制） | 路径 `id`；可选 `Range: bytes=` | `audio/wav`，200 或 206；缺失 404；非法 id 400 |
| 11 | GET | `/api/schema/a02` | 只读 | `project` | `ok`, `issues[{level,code,event_id,message}]`, `project_id` |
| 12 | GET | `/api/tela/queue` | 只读 | - | `reachable`, `degrade`, `base_url`, `paused`, `active`, `pending_count`, `pending[]` |
| 13 | GET | `/api/tela/process` | 只读 | - | `pid`, `alive`, `reachable`, `base_url`, `queue`, `log_path`, `log_tail`, `candidates[]`, `state` |
| 14 | GET | `/api/tools/probe` | 只读 | - | `ffmpeg{ok,exit_code,first_line,error}` |
| 15 | POST | `/api/projects/open` | 写（本机登记簿） | body `{"path": "G:\\\\二创视频\\\\EP01"}`，必须是绝对路径 | `ok`, `project{project_id,title,name,path,kind,tracks,missing,sidecars,fps,duration_s}`, `inspect{event_counts,warnings}`, `registry`；只返回清单，不返回文件内容 |
| 16 | POST | `/api/projects/close` | 写（本机登记簿） | body `{}` | `ok`, `closed`, `current` |
| 17 | POST | `/api/timeline/apply` | 写（本地真源） | body `{"base_revision": "...", "command": {...}}` | `ok`, `revision`, `changed[]`, `summary`, `warnings[]`, `docs`, `timeline` |
| 18 | POST | `/api/tela/pause` | 写（透传） | body `{"paused": bool}` | `reachable`, `paused`, `queue` 或 `degrade` |
| 19 | POST | `/api/tela/cancel` | 写（透传） | body `{}` | `reachable`, `cancelled`, `queue` 或 `degrade` |
| 20 | POST | `/api/tela/launch` | 写（进程） | body `{"name": "studio"}`，仅接受候选名 | `ok`, `pid`, `alive`, `reachable`, `log_tail`, `candidates[]` |
| 21 | POST | `/api/tela/stop` | 写（进程） | body `{}` | `ok`, `stopped`, `pid`, `signal` |

`/api/projects/open` 只登记目录，**不写源目录**（唯一落盘是 `var/state/projects.json`）；
登记后其 `project_id` 可直接用于其余只读接口的 `?project=`。十轨目录 → 6 文件视图由
`recut/derive.py` 在内存里派生，缺失文件进 `warnings`，空 V01 报 `RECUT-3005`。

`/api/timeline/apply` 只写 `timeline/` 下 5 个白名单文件（V01 + 4 个事件文档），
命令集 `trim / split / move / ripple_delete / remove_range / restore`（V01）+
`trim_bgm / move_bgm / update_bgm`（A02）+ `move_kfn / update_kfn / add_kfn / delete_kfn`（KFN）+
`update_trn`（TRN），锚点迁移与拒绝条件见
`docs/EDIT_PROTOCOL.md`。`state.json` / `ledger.json` / `project.json` 永不写。

静态资源不属于 API：`GET /` 返回 `web/index.html`，`GET /static/<file>` 映射到 `web/`。

## 二、错误码

| 状态 | 触发条件 | 响应体 |
|---|---|---|
| 200 | 正常 | 各接口载荷 |
| 400 | 项目 ID 不合法（含 `..`、非法字符） | `{"ok": false, "error": "项目 ID 不合法：…"}` |
| 400 | POST body 不是合法 JSON | `{"ok": false, "error": "请求体不是合法 JSON"}` |
| 400 | 静态路径含 `..` | `{"ok": false, "error": "非法路径"}` |
| 404 | 项目不存在 | `{"ok": false, "error": "项目不存在：…"}` |
| 404 | sfx-kit id 不在索引 / WAV 未下载 | `{"ok": false, "code": "E_SFX_NOT_FOUND"}` / `{"ok": false, "code": "E_SFX_AUDIO_MISSING", "hint": …}` |
| 400 | sfx-kit id 非法（含 `..`、大写、斜杠）或筛选参数不是数字 | `{"ok": false, "code": "E_SFX_BAD_ID"}` / `{"ok": false, "code": "E_SFX_BAD_QUERY"}` |
| 404 | 未注册的 POST 路径 / 要编辑的剪段不存在 | `{"ok": false, "error": "未知接口：…"}` / `{"ok": false, "code": "E_NO_UNIT", …}` |
| 405 | DELETE 等写方法 | `{"ok": false, "error": "控制台不提供写接口"}` |
| 409 | `base_revision` 与磁盘现状不一致（编辑写回） | `{"ok": false, "code": "E_REVISION", "revision": "<当前>"}` |
| 400 | 编辑命令不合法（越界、切点太靠边、白名单外文件等） | `{"ok": false, "code": "E_*", "error": "<原因>"}` |
| 400 | 打开项目：缺 path / 不是绝对路径 / 目录不存在 / 不是目录 / 不可读 / 没有 V01 十轨文件 | `{"ok": false, "code": "E_PROJECT_PATH_REQUIRED"}` / `E_PROJECT_PATH_RELATIVE` / `E_PROJECT_NOT_FOUND` / `E_PROJECT_NOT_DIR` / `E_PROJECT_NOT_READABLE` / `E_PROJECT_NO_TRACKS` |
| 404 | 已登记项目的目录被删/改名后继续访问 | `{"ok": false, "code": "E_PROJECT_MISSING", "detail": {…}}` |
| 500 | 登记簿损坏或不可写 | `{"ok": false, "code": "E_PROJECT_REGISTRY", "error": "<原因>"}` |
| 500 | `ValueError` / `OSError`（数据损坏等） | `{"ok": false, "error": "<原因>"}` |

## 三、降级契约

Tela 未启动或端口不对时，队列类接口**不报错**：返回 `reachable: false` 且 `degrade: "DEGRADE_PASS"`，
页面其余部分照常可用。这是设计特性，不是异常路径；契约层面保证「HTTP 200 + 结构不变」。
`/api/tela/process` 额外把 `alive` 与 `reachable` 分开报告，允许「活着但队列不可达」。

## 四、契约锁定

| 被锁定的性质 | 用例 |
|---|---|
| 健康信号五项齐备 | `tests/test_api.py::test_health` |
| 14 条 GET 全部只读（读前后 mtime 不变） | `tests/test_api.py::test_get_routes_are_read_only` |
| 打开真实项目：绝对路径/目录/十轨校验、源目录零写入、187 剪段 154 镜 | `tests/test_projects.py`, `tests/test_api_projects.py` |
| sfx-kit 列表/详情只读、缺 WAV 404、非法 id 400 | `tests/test_sfx_kit.py` |
| sfx-kit 音频支持 Range（206）且只服务索引内 id | `tests/test_sfx_kit.py` |
| 降级不是错误（HTTP 200 + DEGRADE_PASS） | `tests/test_api.py::test_tela_degrade_not_error` |
| 未注册 POST → 404；DELETE → 405 | `tests/test_api.py::test_unknown_post`, `tests/test_api.py::test_delete_refused` |
| 路径穿越被拒 | `tests/test_api.py::test_path_traversal_blocked` |
| 本表与代码路由集合一致 | `tests/test_s8_audit.py::test_repo_passes_all_four_criteria` |

> 改路由的正确顺序：先改本文件 → 再改 `console_server.py` → 再补/改用例 → 跑
> `python3 tools/s8_audit.py`。顺序反了 S8-02 会红。
