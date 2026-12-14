# 001-recut-console · 实施计划（plan）

> 上游：`spec.md`（22 条需求）+ `docs/DESIGN_BASELINE.md`（8 模块 / 41 节点 / 8 屏基线）。
> 本文件回答「怎么搭」，不写业务实现。所有决策标 `D-xx`，证据/推断标记与基线一致。

## 1. 架构总览

```
用户浏览器（屏0–屏7，无构建 ES 模块）
      │ HTTP/1.1 JSON（M7 契约，R-UI-08）
      ▼
console_server.py（M7 控制台 API：只读聚合 + 写动作经人闸）
      ├─► M2 状态机/陈旧传导（读 receipts、算 up_bad、算 stale）
      ├─► M3 provider 防腐层（tela_bridge / tela_process，DEGRADE_PASS）
      ├─► M4 媒体节点库（s0_* / s7_* / s9_* 29 节点脚本，ffmpeg 封装）
      ├─► M5 账本与血缘（ledger.json、版本、_trash）
      └─► M1 runner 契约（节点注册 / compute() / do_run()，外部仓）
数据真源（唯一，控制台零写）：data/<proj>/{timeline/*.json, state.json, ledger.json, features/, _logs/}
M8 门禁（s6_audit / s8_audit / watchdog / make_package）只读观察，不进请求链
```

分层与依赖方向（与基线 §3.1 一致，零环）：

| 层 | 模块 | 允许依赖 | 禁止 |
|---|---|---|---|
| L0 内核 | M1 | 无 | 反向依赖任何 UI/API |
| L1 能力 | M2、M3、M4、M5 | M1 | 横向互相 import（M2/M3/M4/M5 之间零依赖） |
| L2 契约 | M7 | M1–M5 | import `web/` |
| L3 表现 | M6 | 仅 M7（HTTP/JSON） | 直接读 `data/`、直接 import `recut/` |
| L4 观察 | M8 | 只读全部 | 被任何模块 import |

## 2. 技术决策（D-01 ~ D-12）

| 编号 | 决策 | 备选 | 取舍理由 | 证据 |
|---|---|---|---|---|
| **D-01** | 前端保持**无构建 ES 模块 + 单页 hash 路由**（`#/screen0`…`#/screen7`） | React/Vue + 打包链 | 现状已是零依赖 `web/js`（9 模块 3.1k 行），打包链会让「离线单机安装包」多一层 Node 依赖；hash 路由无需服务端 rewrite，`python -m http.server` 即可预览原型 | `web/js/main.js`、`tools/make_package.py` |
| **D-02** | 状态词**只在 M1 `compute()` 产出**，M7 透传原值，M6 只做渲染与图例映射 | 前端本地推导状态 | 双份判定必然漂移（R-UI-03 验收要求 100% 一致）；已由 C-06 事故（九态/四态混用）证明 | spec R-UI-03、基线 C-06 |
| **D-03** | 九态与镜槽四态**两套编码、两套 CSS 变量**，命名空间隔离（`--state-*` / `--slot-*`） | 合并成一套色板 | 语义不同（节点生命周期 vs 候选成熟度），合并即回到 C-06 | 基线 §4.1 |
| **D-04** | 写操作一律**三分类**：L1 可撤销（5s 内反操作）/ L2 四问确认 / L3 影响预演（真源 `GET /impact/{nid}`） | 统一二次确认弹窗 | 「一键撤销」与「不可逆」不能同一交互；影响预演数据必须与 `compute()` 同源，否则数字会骗人 | spec R-UI-12 |
| **D-05** | Tela 交互走**防腐层**（`recut/tela_bridge.py` façade），控制台不 import tela 内部模块、不写 tela 安装目录 | 直接调 tela Python API | 引擎版本兼容性不可控（基线记最佳 v0.5.19）；直连会把引擎内部结构泄进 UI | spec R-TELA-01、基线 C-07 |
| **D-06** | 离线**不是错误**：`reachable=false` + `degrade="DEGRADE_PASS"` + HTTP 200 | 503 + 错误页 | 单机工具 90% 时间引擎未启动；503 会让整屏不可用，违反「其余面板照常」 | `docs/API_CONTRACT.md` §三 |
| **D-07** | 数据真源**四表固定**：`V01_cuts`（落点基准）、`B4_events`（六表四事件）、`A01–A04`（四音轨）、`state/ledger` | 引入 SQLite | 现状 timeline 是 JSON 且已被 `test_timeline.py` 锁 mtime；换库等于重写 5 个模块 + 破坏只读断言 | `recut/timeline.py` |
| **D-08** | 产物行**字段固定五元组**：路径 / 字节 / mtime / 存在性 / 预览入口，外加血缘 | 按节点自定义列 | 41 节点若各写各的列，R-UI-05 的 41/41 无法机器核对 | spec R-UI-05、R-UI-08 |
| **D-09** | 账本 `event_id` **五段制** `{proj}-{ep}-{cat}-{lens}-{seq}`，唯一性由 M5 单点分配 | 自增整数 / UUID | 人可读 + 可排序 + 可按四维筛选（R-LEDGER-02）；UUID 无法人眼对账 | spec R-LEDGER-01/02 |
| **D-10** | 软删除一律 `_trash/{date}/`，30 天可恢复；**不存在物理删除 API** | 直接 `os.remove` | 创作类工具误删代价高；且 R-UI-12 L1 撤销需要落点 | spec R-UI-12 |
| **D-11** | 原型（`design/v3/`）与落地（`web/`）**同源 token**：`design/v3/tokens.css` 从 `web/css/tokens.css` 派生，不另起一套色板 | 原型独立配色 | 原型→落地如果换色板，高保真就失真，评审结论不可迁移 | `web/css/tokens.css` |
| **D-12** | 原型**内联 demo 数据 + 单一 HTML 入口**，零网络请求即可点通 8 屏 | 起 mock server | 交付物要能双击打开评审；也便于无头浏览器截图回归 | 基线 C-09 |

## 3. 目标目录结构（v3）

```
manju-recut-console/
├─ console_server.py                # M7（现状 316 行，v3 扩端点，不改只读性质）
├─ recut/
│  ├─ timeline.py  state.py(新)     # M2/M4：真源解析
│  ├─ ledger.py(新)  versions.py(新) # M5：账本/版本/血缘
│  ├─ tela_bridge.py tela_process.py # M3：防腐层
│  └─ nodes/                         # M4：29 节点脚本（s0_*/s7_*/s9_*）
├─ web/                              # M6 落地（index.html + js/ + css/）
├─ design/v3/                        # 本版交付：8 屏高保真可点击原型
│  ├─ index.html  tokens.css  app.js  data.demo.js
│  └─ screens/  screenshots/
├─ docs/
│  ├─ DESIGN_BASELINE.md  API_CONTRACT.md
│  └─ architecture/v3/01..04*.html   # Archify 四图（+ screenshots/）
├─ specs/001-recut-console/          # 本规格包
└─ tests/                            # 现有 13 文件 + v3 增项
```

## 4. 槽位继承（S2-03）

| 继承项 | 来源 | 在 v3 的落点 | 是否允许一对多 |
|---|---|---|---|
| 41 节点 ID 集 | 基线 §2.1（E1） | `data-model.md §2 Node`、DAG 图、8 屏分配 | 否（ID 必须 41/41 逐一相同） |
| 8 屏边界 | 基线 §4（E3/E12/E13） | `design/v3/` 8 个路由 | 否 |
| 九态编码 | 基线 §4.1（E4） | `tokens.css --state-*`、图例组件 | 否 |
| R-UI-01~12 + R-TELA/LEDGER/AI/DISP/STORE | spec §4（22 条） | 每屏 `data-req` 标注 + tasks 映射 | 是（R-UI-12 横切全屏），映射率见 §7 |
| 真源四表 | 基线 §7（D-07） | `data-model.md §4` | 否 |
| Tela 双端端口 | 基线 C-07 | `plan` D-05、`contracts/http-api.md` | 否 |

## 5. 零循环依赖校验（S2-04）

| 检查 | 方法 | 结果 |
|---|---|---|
| 模块环 | 对 §2 依赖边做拓扑排序 | 0 环（M1→{M2,M3,M4,M5}→M7→M6，M8 叶） |
| 前端反向依赖 | `grep -r "import .*recut\|from recut" web/` | 0 命中（现状已成立） |
| 服务端反向依赖 | `grep -r "import .*web" console_server.py recut/` | 0 命中 |
| 数据层越权 | M6 只允许访问 M7 路径前缀 `/api/` | 静态扫描 `fetch(` 目标 |

## 6. 成本（S2-05，可数量口径）

| 模块 | 新增/改动文件 | 新增端点 | 新增测试 | 档位 |
|---|---|---|---|---|
| M1 | 0 / 2（外部仓，仅契约对齐） | 0 | 6 | L |
| M2 | 1 / 2 | 2 | 4 | M |
| M3 | 1 / 4 | 4 | 5 | L |
| M4 | 22 / 29 | 0 | 29 | XL |
| M5 | 2 / 4 | 3 | 5 | M |
| M6 | 7 / 20 | 0 | 8 | L |
| M7 | 0 / 3 | 13（v3 目标端点，见 contracts） | 12 | M |
| M8 | 2 / 8 | 0 | 4 | M |

## 7. 需求 → 模块 → 屏 → 任务映射（可核对）

| 需求 | 模块 | 屏 | 任务 |
|---|---|---|---|
| R-UI-01 | M6/M7 | 屏0 顶栏、屏6 | T-M6-01、T-M7-01 |
| R-UI-02【推断】 | M7/M3 | 屏0 健康条、屏7 | T-M7-02 |
| R-UI-03 | M1/M2/M6 | 屏0 | T-M2-01、T-M6-02 |
| R-UI-04 | M1/M6 | 屏0 右栏 + 工作台 | T-M1-01、T-M6-03 |
| R-UI-05 | M1/M5/M6 | 全屏 | T-M5-01、T-M6-04 |
| R-UI-06 | M6/M7 | 全屏抽屉 | T-M7-03、T-M6-05 |
| R-UI-07 | M5 | 屏6 | T-M5-02 |
| R-UI-08 | M7 | 全屏消费 | T-M7-04 |
| R-UI-09 | M6/M4 | 屏2 | T-M4-01、T-M6-06 |
| R-UI-10 | M6/M4 | 屏5 | T-M4-02、T-M6-07 |
| R-UI-11 | M6/M3 | 屏4 | T-M3-01、T-M6-08 |
| R-UI-12 | M6 | 全屏写操作 | T-M6-09 |
| R-TELA-01~04 | M3 | 屏4、屏7 | T-M3-02~04 |
| R-LEDGER-01/02 | M5 | 屏6 | T-M5-03 |
| R-AI-01~03 | M1/M2 | 屏7 | T-M2-02、T-M2-03 |
| R-DISP-01 | M2/M7 | 屏7 | T-M7-05 |
| R-STORE-01 | M5 | 屏7/全局 | T-M5-04 |

> 覆盖：22/22 条需求均有「模块 + 屏 + 任务」三元落点，缺一即判 S2-01 未过。

## 8. 风险与对策

| 风险 | 概率 | 影响 | 对策 |
|---|---|---|---|
| M1 在外部仓，契约无法本地验证 | 高 | 状态词 100% 一致不可证 | 先冻结「状态词样本 41 行」为 fixture，M7 只做映射，测试比对 fixture |
| M4 29 节点工作量吞掉其余模块 | 高 | 排期溢出 | 节点脚本按「先 8 拆解 → 24 重做 → 9 组装」分三批，每批独立可验 |
| 曲库真库 1290 曲在用户机器，演示 3 曲 | 中 | 交互结论不可迁移 | UI 标「演示数据」，曲库组件只依赖 `/api/bgm/features` 契约 |
| Tela 版本漂移 | 中 | 参数编组失效 | `contract_snapshot` 记录参数表哈希，漂移即报告（R-TELA-03），不静默 |
| 屏6 语义人裁未定（C-01） | 中 | IA 返工 | 本版取「交付段 3 节点 + 作品库视图」自洽解，屏6 内分两区，拆屏成本最低 |

## 9. S2 判据对照

| 判据 | 本 plan 的满足位置 |
|---|---|
| S2-01 需求覆盖 | §7 22/22 三元落点 |
| S2-02 接口四要素 | `contracts/module-interfaces.md`、`contracts/http-api.md` 每条含入参/出参/错误码/超时 |
| S2-03 槽位继承 | §4 六类继承项 + 一对多映射率 |
| S2-04 零循环依赖 | §5 四项检查全 0 |
| S2-05 成本 | §6 8/8 模块可数量 |
| S2-06 可测性 | §7 每需求挂任务；`tasks.md` 每任务带验收命令 |
