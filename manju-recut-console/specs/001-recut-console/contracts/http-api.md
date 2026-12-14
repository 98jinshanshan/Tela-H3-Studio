# 001-recut-console · HTTP 契约（contracts/http-api）

> 本文件是 v3 的**目标契约**，与 `docs/API_CONTRACT.md`（现状 14 条，已实现并被测试锁定）并存：
> 现状 14 条继续有效、字段不变；本文只列 **v3 增量 13 条**，并标注状态 `已实现` / `规格目标（未实施）`。
> 每条必须含四要素：**入参 / 出参 / 错误码 / 超时**（S2-02，缺一即 fail）。

## 0. 公共约定

| 项 | 约定 |
|---|---|
| Base | `http://127.0.0.1:17920`（占用则从 17920 起取首个空闲；固定不随机，便于契约测试） |
| Content-Type | 请求/响应均 `application/json; charset=utf-8` |
| 缓存 | `Cache-Control: no-store` |
| 项目参数 | `?project=<id>`，正则 `^[A-Za-z0-9_-]+$`，缺省 `demo` |
| 通用错误体 | `{"ok": false, "error": "<原因>", "code": "<机器码>"}` |
| 通用错误码 | 400 `BAD_REQUEST`（参数非法/含 `..`/body 非 JSON）、404 `NOT_FOUND`、405 `METHOD_NOT_ALLOWED`、500 `INTERNAL`、504 `UPSTREAM_TIMEOUT` |
| 只读性质 | 除标 `写` 的 3 条外全部只读；读前后真源 mtime 不变（`test_get_routes_are_read_only` 扩展覆盖） |
| 降级 | Tela 相关接口离线返回 HTTP 200 + `degrade:"DEGRADE_PASS"`，绝不 5xx |

## 1. 增量端点总表（13 条）

| # | 方法 | 路径 | 读写 | 超时 | 状态 |
|---|---|---|---|---|---|
| 15 | GET | `/api/nodes` | 只读 | 2s | 规格目标 |
| 16 | GET | `/api/node/{nid}` | 只读 | 2s | 规格目标 |
| 17 | GET | `/api/artifact` | 只读 | 5s | 规格目标 |
| 18 | GET | `/api/ledger` | 只读 | 2s | 规格目标 |
| 19 | GET | `/api/lineage` | 只读 | 3s | 规格目标 |
| 20 | GET | `/api/versions` | 只读 | 3s | 规格目标 |
| 21 | GET | `/api/impact/{nid}` | 只读 | 2s | 规格目标 |
| 22 | GET | `/api/audit` | 只读 | 3s | 规格目标 |
| 23 | GET | `/api/providers` | 只读 | 6s | 规格目标 |
| 24 | GET | `/api/suspended` | 只读 | 2s | 规格目标 |
| 25 | GET | `/api/bgm/hook` | 只读 | 2s | 规格目标 |
| 26 | POST | `/api/run/{nid}` | 写（经人闸） | 8s | 规格目标 |
| 27 | POST | `/api/gate/confirm` | 写（经人闸） | 5s | 规格目标 |

---

### 15. `GET /api/nodes`

- **入参**：`project`（query，可选，默认 `demo`）
- **出参**：
  ```json
  { "project_id": "demo",
    "nodes": [ { "id":"s0_video","title":"镜头切分","kind":"auto","group":"decompose",
                 "screen":1,"heavy":false,"optional":false,
                 "state":"done","progress":null,"note":"","up_bad":[],
                 "deliverables":["01-decompose/shots.json"] } ],
    "counts": { "total":41,"decompose":8,"redo":24,"assemble":9 },
    "state_counts": { "idle":3,"queued":0,"running":1,"gated":2,"done":31,"fail":0,
                      "waived":1,"stale":2,"blocked":1 },
    "source": "compute()" }
  ```
- **错误码**：400 `BAD_REQUEST`（project 非法）；404 `NOT_FOUND`（项目不存在）；500 `INTERNAL`
- **超时**：2s（纯内存/文件读 + `compute()` 结果快照）

### 16. `GET /api/node/{nid}`

- **入参**：`nid`（path，必须 ∈ 41 id 集）；`project`（query）
- **出参**：
  ```json
  { "node": { "id":"g_select","state":"gated", "...": "同 #15 单条" },
    "artifacts": [ { "path":"_ids/ledger.json","bytes":18234,"mtime":"2026-12-13T21:26:11Z",
                     "exists":true,"preview_kind":"json","lineage":[] } ],
    "upstream": ["g_img"], "downstream": ["g_video"],
    "receipts": [ { "round":1,"exit_code":0,"at":"2026-12-13T21:26:11Z" } ],
    "actions": [ { "action_id":"run","risk":"L2","undo":false,"enabled":true } ] }
  ```
- **错误码**：400 `BAD_REQUEST`（`nid` 不在 41 集）；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：2s

### 17. `GET /api/artifact`

- **入参**：`project`、`path`（query，相对 `data/<proj>/`，强制规范化且拒绝 `..`）、`mode`∈`meta|preview`（默认 `meta`）
- **出参（meta）**：`{ "path", "bytes", "mtime", "exists", "preview_kind", "sha1" }`
- **出参（preview）**：`image`→原始字节 `image/png`；`text`/`json`→UTF-8 原文（不折叠）；`audio`/`video`→支持 Range 的字节流；`none`→`{"ok":false,"code":"TOO_LARGE","download":true}`
- **错误码**：400 `BAD_REQUEST`（路径穿越/非法）；404 `NOT_FOUND`；413 `TOO_LARGE`（>32 MB）；416 `RANGE_NOT_SATISFIABLE`；500 `INTERNAL`
- **超时**：5s（含 stat 与 sha1 只对 ≤32 MB 计算）

### 18. `GET /api/ledger`

- **入参**：`project`、`cat`（可选，多值逗号分隔）、`lens`（可选）、`ep`（可选）、`since`/`until`（ISO8601，可选）、`limit`（默认 100，上限 500）、`offset`（默认 0）
- **出参**：
  ```json
  { "project_id":"demo","total":12,"limit":100,"offset":0,
    "events":[ { "event_id":"EP01.VID.L001-02","cat":"VID","lens_id":"L001",
                 "at":"2026-12-13T21:26:11Z","t":3.5,"path":"04-gen/vid/L001.mp4",
                 "reason":null,"supersedes":"EP01.VID.L001-01" } ],
    "filters_applied": { "cat":["VID"],"lens":null,"ep":null } }
  ```
- **错误码**：400 `BAD_REQUEST`（limit 越界/时间格式错）；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：2s

### 19. `GET /api/lineage`

- **入参**：`project`、`path`（产物相对路径）或 `event_id`（二选一，同时给则 400）
- **出参**：
  ```json
  { "artifact":"05-assemble/s9_out.mp4",
    "chain":[ { "node_id":"g_video","path":"04-gen/vid/L001.mp4","exists":true },
              { "node_id":"s9_compile","path":"05-assemble/s9_out.mp4","exists":true } ],
    "broken":0 }
  ```
- **错误码**：400 `BAD_REQUEST`（两者都缺/都给）；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：3s

### 20. `GET /api/versions`

- **入参**：`project`、`path`（产物相对路径）、`limit`（默认 20）
- **出参**：`{ "path":"…","versions":[ {"mtime":"…","sha1":"…","bytes":123,"current":true} ], "trash":[ {"trash_path":"_trash/2026-12-14/…","mtime":"…"} ] }`
- **错误码**：400 `BAD_REQUEST`；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：3s

### 21. `GET /impact/{nid}`

- **入参**：`nid`（path）、`project`（query）
- **出参**：
  ```json
  { "node_id":"b3","downstream_count":18,
    "downstream":["b4","g_frame","…"],
    "artifacts_affected":24,"recompute_cost":"18 节点 / 24 产物",
    "source":"compute()","stale_predicted":18 }
  ```
- **错误码**：400 `BAD_REQUEST`（nid 非法）；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：2s（纯图遍历，不允许触发实际执行）

### 22. `GET /api/audit`

- **入参**：`project`、`level`∈`FAIL|WARN|INFO`（可选）、`limit`（默认 200）
- **出参**：`{ "ok": true, "fail":0, "warn":2, "info":9, "findings":[ {"level":"WARN","code":"A02_SLOT","event_id":"…","message":"…"} ], "generated_at":"…" }`
- **错误码**：400 `BAD_REQUEST`；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：3s

### 23. `GET /api/providers`

- **入参**：无（`project` 不适用）
- **出参**：
  ```json
  { "console": { "ok":true },
    "tela_app": { "reachable":true,"base_url":"http://127.0.0.1:17860","latency_ms":3,"version":"0.5.19" },
    "tela_mcp": { "reachable":false,"base_url":"http://127.0.0.1:17890","degrade":"DEGRADE_PASS" },
    "ffmpeg":   { "ok":true,"exit_code":0,"first_line":"ffmpeg version …" },
    "contract_snapshot": { "param_hash":"sha1:…","drift":0 } }
  ```
- **错误码**：**不因上游离线返回错误**（离线即 200 + `degrade`）；500 `INTERNAL` 仅在自身异常
- **超时**：6s（两路探针各 2s + ffmpeg 2s，并行）

### 24. `GET /api/suspended`

- **入参**：`project`（可选；缺省返回全部悬账）
- **出参**：`{ "items":[ { "id":"Q-AUD-03","title":"…","opened_at":"…","blocking_nodes":["s9_qc"],"owner":null,"status":"open" } ] }`
- **错误码**：400/404/500
- **超时**：2s

### 25. `GET /api/bgm/hook`

- **入参**：`project`、`track_id`、`in_s`（默认曲目 hook 起点）、`dur`（默认 15，上限 20）
- **出参**：`{ "track_id":"…","in_s":12.0,"out_s":27.0,"url":"/api/artifact?path=…&mode=preview","writes":false }`
- **错误码**：400 `BAD_REQUEST`（dur 越界）；404 `NOT_FOUND`；500 `INTERNAL`
- **超时**：2s（只给区间与地址，不转码）

### 26. `POST /api/run/{nid}`（写，经人闸）

- **入参**：`nid`（path）；body `{ "confirm": true, "risk":"L2"|"L3", "answers": {"affected":8,"recoverable":true,"cost":"…","alternative":"…"} }`
- **出参**：`{ "ok":true,"node_id":"g_img","dispatched":true,"receipt_id":"…","state":"queued" }`
- **错误码**：400 `BAD_REQUEST`（`confirm` 缺失 / L2 四问不全）；403 `FORBIDDEN`（blocked 节点 / agent 节点直接执行）；409 `CONFLICT`（in-flight ≥1，`R-DISP-01`）；500 `INTERNAL`；504 `UPSTREAM_TIMEOUT`
- **超时**：8s（派发为异步，返回受理回执而非执行结果）
- **硬约束**：`kind=agent` 的节点调用本端点返回 403，必须走 `POST /api/gate/confirm`（R-UI-04 A 变体，`do_run()`=0）

### 27. `POST /api/gate/confirm`（写，经人闸）

- **入参**：body `{ "node_id":"roots", "gate":"L2"|"L3", "decision":"approve"|"reject", "answers":{…}, "reason":"…" }`
- **出参**：`{ "ok":true,"node_id":"roots","decision":"approve","audit_id":"…","undoable":false }`
- **错误码**：400 `BAD_REQUEST`（gate 与节点 risk 不符）；404 `NOT_FOUND`（节点不在 gated）；409 `CONFLICT`（重复裁定）；500 `INTERNAL`
- **超时**：5s
- **硬约束**：`gate=L2|L3` 时出参 `undoable=false`；仅 `L1` 允许 `undoable=true`（R-UI-12：能一键撤销即应为 L1）

## 2. 契约一致性校验（可执行）

| 校验 | 方法 | 期望 |
|---|---|---|
| 路由集合 Diff | 解析本文表格 vs `GET_ROUTES ∪ POST_ROUTES` | 增量 13 条全部命中，差集 0 |
| 四要素完整 | 每节必须出现「入参/出参/错误码/超时」四段 | 13/13 |
| 只读性质 | 13 条中读 11 条，读前后真源 mtime 不变 | 0 变更 |
| 错误码封闭 | 所有错误码 ∈ {400,403,404,405,409,413,416,500,504} | 越界 0 |
| 超时单调 | `providers(6s) > artifact(5s) ≥ versions(3s) > nodes(2s)` | 成立 |
| 降级不报错 | `/api/providers` 离线时状态码 200 | 1/1 |

## 3. 与现状 14 条的关系

| 现状 | v3 处置 |
|---|---|
| `/api/health` | 保留；`/api/providers` 是其超集（健康条用 providers，老屏继续用 health） |
| `/api/projects` | 保留；R-UI-01「打开已有项目」直接消费，无需新增 |
| `/api/timeline` | 保留；屏6 血缘与屏4 时间轴继续用 |
| `/api/tela/*` | 保留；写透传仍走原 4 条，`/api/run` 只管本地节点 |
| `/api/bgm/features|/candidates` | 保留；新增 `/api/bgm/hook` 只补试听区间 |
