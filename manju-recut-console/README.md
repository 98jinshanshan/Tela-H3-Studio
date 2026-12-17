# manju-recut-console（漫剧重剪控制台 · 只读）

从 2026-12-14 那次 Trae 会话（"漫剧重剪 / manju-recut"）里**不依赖真实生图/生视频的部分**
隔离出来的本地控制台：时间轴只读聚合、曲库离线特征（R-AUD-09）、幕级 BGM 入点建议、
卡点音效 A04 事件表、A02 v2 schema 门禁，以及一个可看的时间轴页面。

## 与仓库其余部分（Tela-H3-Studio）的边界

| 维度 | 约定 |
|---|---|
| 代码依赖 | 只在 `third_party/tela_studio/launcher.py` 借用了根目录 `run_tela.py` 的两个纯函数（UTF-8 stdio、空闲端口），来源见 [docs/BORROWED.md](docs/BORROWED.md) |
| 第三方依赖 | 业务本体**零**：只用 Python 标准库 + `ffmpeg`（仅特征提取时解码音频）；桌面壳额外只依赖 `pywebview`（锁在 `requirements-desktop.txt`，见 [docs/DESKTOP.md](docs/DESKTOP.md)） |
| 运行时耦合 | 只通过 HTTP 访问 Tela：`/api/queue`、`/api/queue/pause`、`/api/task/cancel`；Tela 不在线时返回 `DEGRADE_PASS` |
| 数据 | 全部落在本目录 `data/<project>/`；不读写根目录的 `studio_config.json`、`outputs/`、`models/` |
| 反向影响 | 根目录 `studio/`、`tools/`、`tests/` 不 import 本目录任何模块；本目录也不 import 它们 |
| 引擎 | 不派发生成任务、不申请显存、不改 tela 引擎 |

## 本地启动

一次性检查依赖（Python≥3.10 / 端口 / data 可写 / ffmpeg / tela 入口）：

```bash
python3 launcher.py --check
```

一键启动：

```bash
pip install -r requirements-desktop.txt   # 可选：只有要用原生窗口才需要 pywebview
./start.sh            # Linux/macOS：后台常驻 + logs/console.pid + logs/console.log（--no-window）
./stop.sh             # 停止
start.bat             # Windows：依赖检查 + 原生窗口（需要 pywebview）
python launcher.py    # 任意平台：原生窗口（默认，不开浏览器；Ctrl+C 或关窗退出）
python launcher.py --browser     # 调试：不开窗口，用系统浏览器
python launcher.py --no-window   # 调试：只跑 HTTP 服务，不开浏览器
# 地址 http://127.0.0.1:17920/
```

桌面壳（单实例、窗口记忆、WebView2 回退、关窗流程）见 [docs/DESKTOP.md](docs/DESKTOP.md)。

端口/路径/外部程序都走配置：`config.json`（或环境变量 `RECUT_PORT`、`RECUT_HOST`、
`RECUT_TELA_BASE`、`RECUT_TELA_CMD`、`RECUT_LOG_DIR`、`RECUT_DATA_ROOT`）。

## 打开真实项目（十轨目录）

真实项目不在本仓库 `data/` 下，而是本机任意目录（例如 `G:\二创视频\<剧名>`）。打开方式：

1. **桌面端**：点顶栏「打开项目」→ 弹出 Windows 原生目录选择框 → 选中十轨目录
   （`V01_视频轨.json` 所在目录）→ 后端校验并登记 → 五个面板全部按该目录刷新。
2. **浏览器调试**：同样点「打开项目」，此时没有原生对话框，按提示粘贴/输入**绝对路径**后回车。
3. 也可以直接调接口（`project_id` 从响应里取，之后所有只读接口用它）：

```bash
curl -X POST http://127.0.0.1:17920/api/projects/open \
  -H "Content-Type: application/json" \
  -d '{"path": "G:\\二创视频\\DEMO_EP01"}'
curl "http://127.0.0.1:17920/api/timeline?project=<project_id>"
curl http://127.0.0.1:17920/api/projects/current
curl -X POST http://127.0.0.1:17920/api/projects/close -d '{}'
```

识别与边界：

| 项 | 约定 |
|---|---|
| 必含 | `V01_视频轨.json`（或 `timeline/V01_cuts.json`）；缺它直接 `400 E_PROJECT_NO_TRACKS` |
| 可选 | `A01…A04`、`KFN/TRN/FX/FLT/CARD/TXT` 单轨、`_master.json`、`state/EP*/_pipeline_state.json`、`ids/EP*/ledger.json` |
| 项目名 | 优先 `_master.json` 的 `project`，否则目录名 |
| 项目 id | 目录绝对路径的稳定哈希（`p` + 12 位 hex），移动目录会得到新 id |
| 登记位置 | 本机 `var/state/projects.json`（已 gitignore）；**不写源目录** |
| 缺失文件 | 进 `warnings`（`MISSING_FILE`），不伪造；V01 为空报 `RECUT-3005` |
| 校验用例 | `tests/fixtures/demo_EP01` → 187 剪段 / 154 镜 |

`GET /api/projects` 同时列 demo 与已打开项目（`kind` 区分），`GET /api/projects/current` 给当前项目。

重造演示数据与特征（可重跑、产物确定）：

```bash
python3 tools/make_demo_project.py                 # data/demo/*.json + 合成床乐
python3 tools/gen_bgm_features.py --project demo   # R-AUD-09 → features/bgm_features.json
```

> 根目录 `.gitignore` 的 `assets/` 规则会排除 `data/demo/assets/`，因此演示用的合成床乐
> （`bed_a.wav` / `bed_b.wav`）不入库；它们由 `make_demo_project.py` 确定性再生成。
> 已入库的 `features/bgm_features.json` 是这两首的特征结果，所以只读页面不跑脚本也能用。

## 真实调用外部 tela（真进程，不是桩）

| 接口 | 行为 |
|---|---|
| `POST /api/tela/launch {"name":"studio"}` | 真的 `Popen` 仓库根 `run_tela.py`，PID 写 `logs/tela.pid`，stdout/stderr 落 `logs/tela.launch.log`，轮询进程存活与 `/api/queue` 可达 |
| `GET /api/tela/process` | 返回 PID 存活、队列可达、日志尾巴、候选入口（含 `exists` 实证） |
| `POST /api/tela/stop` | SIGTERM 进程组 → 5s → SIGKILL，并 `wait()` 回收避免僵尸 |
| `POST /api/tela/pause`、`/api/tela/cancel` | 转发到 Tela 的 `/api/queue/pause`、`/api/task/cancel` |
| `GET /api/tools/probe` | 真跑一次 `ffmpeg -version`，返回退出码与首行 |

Tela 未就绪时队列接口返回 `DEGRADE_PASS`（页面其余部分照常可用）。
接入真实项目数据、当前环境验证边界、打包成 exe/便携包：见 [docs/REAL_ENGINE.md](docs/REAL_ENGINE.md)。

## 组装成软件

```bash
python3 tools/make_package.py     # → dist/manju-recut-console-0.1.0.zip（含脚本/配置/前端/文档/demo）
```

单文件 exe 的 PyInstaller 命令与注意事项同样在 `docs/REAL_ENGINE.md`。

跑测试：

```bash
python3 -m unittest discover -s tests -p "test_*.py"
node --test tests/web/*.test.mjs
```

S6 / S8 门禁（退出码非 0 即拦；`--no-e2e` 用于无浏览器环境）：

```bash
python3 tools/s6_audit.py                        # S6-01…S6-06（S6-06 只登记人评，不阻断）
python3 tools/s8_audit.py                        # S8-01 追溯 / S8-02 文档 / S8-03 监控 / S8-04 回流
python3 tools/watchdog.py --url http://127.0.0.1:17920   # 健康探针，退出码 0/1/3 即告警级别
```

判据与阈值：S6 见 `docs/S6_CRITERIA.md`；S8 见 `docs/TRACEABILITY.md` / `docs/API_CONTRACT.md` /
`docs/MONITORING.md` / `docs/DEFECT_BACKFLOW.md`；界面规范（草案，待审定）见 `docs/UI_SPEC.md`。

## 目录

```
manju-recut-console/
├── launcher.py         依赖检查 / 日志 / PID / 原生窗口（默认）或前台常驻
├── start.sh start.bat stop.sh   一键启动与停止（Windows / Linux / macOS）
├── config.json         host / port / 日志目录 / tela 入口与地址
├── requirements-desktop.txt   桌面壳唯一第三方依赖（pywebview==6.2）
├── console_server.py   标准库 HTTP：14 个 GET + 7 个 POST（时间轴写回 + 队列透传 + 进程控制 + 音效库 + 项目打开）
├── desktop/            桌面壳：单实例 / 窗口几何 / WebView2 探测 / 关窗与 /api/shutdown
├── recut/
│   ├── store.py        路径解析 / 原子写 / mtime 快照（路径穿越防线）
│   ├── projects.py     真实项目登记簿（打开/关闭/当前 + 目录校验，不写源目录）
│   ├── timeline.py     屏 6 聚合 + 镜槽四态 + at/target→V01 落点解析
│   ├── edit.py         V01 编辑算子 + 锚点迁移 + revision/.bak 写回协议
│   ├── derive.py       十轨↔6 文件契约适配（字段映射 / RECUT-3005 / 写回投影）
│   ├── sfx_kit.py      sfx-kit 索引查询 / 落点 / 素材状态（只读）
│   ├── bgm_features.py R-AUD-09：能量弧 / 测速（抗倍频）/ 拍点 / 结构边界
│   ├── bgm_match.py    幕级滑窗相关 + 结构吸附 + 拍格锚定 + top3/无音乐基线
│   ├── sfx_place.py    A04：六类映射 + 峰值补偿 + 峰值对拍 + 稀疏化
│   ├── schema.py       A02 v2 写入门（in_s/out_s 必填）
│   ├── tela_bridge.py  Tela 队列 HTTP 桥（可降级）
│   ├── tela_process.py 外部 tela 真实进程控制（spawn / 存活 / 停止 / 日志）
│   └── config.py       config.json + 环境变量配置
├── web/                屏 6 前端（15 个 ES 模块 + 4 层 CSS，零构建）
├── tools/              make_demo_project / gen_bgm_features / fetch_sfx_kit / make_package / s8_audit / s6_audit / watchdog
├── tests/              274 条 unittest + 48 条前端 node 测试（含只读 mtime、真实子进程、编辑写回、契约适配、桌面壳、音效库、真实项目打开、S6/S8 门禁自检）
├── data/demo/          演示项目（14 剪段 / 12 镜 / 7 幕 / 3 条 BGM 段）
├── third_party/tela_studio/  借用片段（含来源行号）
└── docs/               ARCHITECTURE / UI_SPEC / EDIT_PROTOCOL / S6_CRITERIA / API_CONTRACT /
                        TRACEABILITY / MONITORING / DEFECT_BACKFLOW / BORROWED / AUDIO_TRACKS /
                        S1_DECISIONS / REAL_ENGINE / CONTRACT_ADAPTER / DESKTOP / SFX_KIT
```

## 已实现 / 未实现

已实现：9 轨时间轴、四态判据、落点诚实留空、曲库特征、幕级入点建议、A04 卡点放置、
A02 v2 校验；一键启动与依赖自检；**外部 tela 真实进程控制**（spawn/PID/日志/SIGTERM）；
Tela 队列透传（就绪时 live，未就绪时 `DEGRADE_PASS`）；**桌面壳**（pywebview 原生窗口 /
`Global\ManjuRecut` 单实例 / WebView2 缺失三选一 / 关窗先 `POST /api/shutdown` 再退出）；**V01 剪辑轨编辑**
（拖拽移动 / 两端裁剪 / 播放头分割 / ripple 删除 / 框选 / 快捷键 / 撤销重做 / 锚点迁移写回）；
**A02 BGM / KFN 关键帧 / TRN 转场编辑**（拖段与两端、in_s/out_s/gain/fade、关键帧增删拖改、
转场类型与时长 + 边界校验，共用同一套吸附与 undo 栈，A02 写回过 v2 门禁）；**打开本机真实十轨项目**
（原生目录选择框 + 绝对路径校验 + 稳定项目 id + 登记簿，按目录读 187 剪段 / 154 镜，不写源目录）。

未实现（刻意不做）：段级重铺（re-layout）、多轨联动的成片时间重排、A03 原片裁床替换、
真实 CLAP/Essentia 特征、hook 试听播放器、多集矩阵与审计权限。
`state.json` / `ledger.json` 仍由生成链独占，控制台只读；写回仅限 `timeline/` 下 5 个白名单文件
（协议见 `docs/EDIT_PROTOCOL.md`）。
