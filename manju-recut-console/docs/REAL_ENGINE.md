# 真实引擎与真实数据接入

这份文档回答三件事：**后台怎么真的拉起外部 tela**、**真实项目数据怎么接**、
**当前环境验证到了哪一步**。

## 一、真实进程调用（不是降级桩）

代码：`recut/tela_process.py`；接口：`GET /api/tela/process`、`POST /api/tela/launch`、`POST /api/tela/stop`。

### 1. 入口探测顺序

| 优先级 | 候选名 | 实际命令 | 说明 |
|---|---|---|---|
| 1 | `configured` | `config.json` 的 `tela.cmd` 或环境变量 `RECUT_TELA_CMD` | 显式指定，按空格切分 |
| 2 | `studio` | `[python, <仓库根>/run_tela.py]` | Tela Studio 工作台（拉起后有 `/api/queue` 等接口） |
| 3 | `tela_bin` | `<仓库根>/bin/tela.exe` 或 `bin/tela` | tela 引擎 CLI |
| 4 | `embedded` | `<仓库根>/python_embeded/python.exe + run_tela.py` | Windows 便携包形态 |

不存在就跳过并如实标 `exists: false`，不会假装启动成功。

### 2. 启动/停止的真实语义

```
POST /api/tela/launch {"name": "studio"}     # 不传 name = 选第一个存在的候选
  → subprocess.Popen(cmd, cwd=<仓库根>, stdout/stderr → logs/tela.launch.log,
                     start_new_session=True)  → PID 写 logs/tela.pid
  → 轮询 tela.launch_timeout_s 秒：进程是否退出、队列接口是否可达
  → 返回 {ok, pid, exit_code, alive, reachable, log_tail}

POST /api/tela/stop {}
  → SIGTERM 进程组 → 等 5s → SIGKILL（Windows 用 taskkill /T /F）
  → 子进程由本进程 wait() 回收，避免僵尸被误判成"还活着"
```

`GET /api/tela/process` 同时报告三件互不替代的事实：PID 是否存活、`/api/queue` 是否可达、
日志尾巴。三者可以出现"活着但队列不可达"（正在启动或端口不对），这是**如实**状态而不是错误。

### 3. 队列操作（真实 HTTP，不再只降级）

Tela 起来之后，控制台原有的三个调用会自然变成 live：

| 控制台接口 | 转发到 Tela | 用途 |
|---|---|---|
| `GET /api/tela/queue` | `GET /api/queue` | 读 active/pending/paused |
| `POST /api/tela/pause` | `POST /api/queue/pause` | 暂停/恢复派发 |
| `POST /api/tela/cancel` | `POST /api/task/cancel` | 取消在跑任务 |

`config.json` 的 `tela.base_url` 决定打哪个地址（默认 `http://127.0.0.1:17860`），
Tela 不在时返回 `DEGRADE_PASS`，页面其余部分不受影响。

注意 Tela Studio 自己是「**17860 起第一个空闲端口**」：端口被占（例如刚停掉的进程还在
TIME_WAIT）时会落到 17861。所以探活失败时 `tela_process.status()` 会调
`tela_bridge.discover_quiet()` 扫 17860 起 30 个端口，命中就把运行期基址记下来，
`/api/tela/queue` 随之变为 live。想关掉这个行为：`RECUT_TELA_DISCOVER=0`（测试里就这么做，
否则本机真跑着 Tela 时会把降级用例变成 live）。

### 4. 依赖探针

`GET /api/tools/probe` 会真的执行一次 `ffmpeg -version`，返回退出码与首行——
这是验证"外部程序调用链是通的"的最短路径。

## 二、真实项目数据接入

控制台的数据根默认是 `manju-recut-console/data/`，可用 `RECUT_DATA_ROOT` 指向任意目录：

```bash
RECUT_DATA_ROOT=/path/to/real-project-data python3 launcher.py --port 17920
```

或者把真实项目目录直接放进 `data/<project_id>/`（ID 只允许 `[A-Za-z0-9_-]`）。
页面左上角的项目下拉框会列出 `data/` 下所有合法目录，切换即拉取。

必需文件（缺哪个就少哪条轨，并在 warnings 里写清）：

```
data/<id>/project.json             title / fps / duration_s / acts[{act_id,name,role,t0,dur}]
data/<id>/timeline/V01_cuts.json   units[{unit_id,lens_id,src_in_s,src_out_s,t0,dur}]
data/<id>/timeline/B4_events.json  kfn/fx/trn/flt[{event_id,at|target|t,kind,dur}]
data/<id>/timeline/A01_narration.json  events[{event_id,at,offset_s,dur,text}]
data/<id>/timeline/A02_bgm.json    events[{event_id,src,track_key,in_s,out_s,t0,dur,gain,...}]  ← in_s/out_s 必填
data/<id>/timeline/A03_sfx.json    events[...]
data/<id>/timeline/A04_beat_sfx.json
data/<id>/state.json               GEN.by_lens{lens: {selected_cat, first_frame_gen}}
data/<id>/ledger.json              events[{event_id,cat,lens_id}]
data/<id>/sfx_library.json         items[{sfx_id,class,transient_start_s,peak_offset_s,...}]
data/<id>/features/bgm_features.json   由 tools/gen_bgm_features.py 生成
```

把会话里那部真片（154 镜 / 240.8s）接进来只需要：

1. 拷贝/软链它的 `timeline/*.json` 与 `state.json`、`ledger.json` 到 `data/<id>/`；
2. `python tools/gen_bgm_features.py --project <id> --glob "assets/bgm/*"` 生成曲库特征；
3. 刷新页面，`UNRESOLVED_TIME` 会如实列出 target 指向 C/F 系（档案卡/震屏）而没有 V01 落点的条目。

## 三、当前环境能验证到哪一步

| 能力 | 状态 | 证据 |
|---|---|---|
| 控制台 HTTP 服务 / 页面 / 14 条只读接口 | ✅ 真实验证 | `start.sh` 起服务后逐接口 200，桌面 Chrome 渲染出五块面板 |
| 外部进程调用链（spawn / PID / 日志 / 停止） | ✅ 真实验证 | `POST /api/tela/launch` 真的拉起了 `run_tela.py`；`POST /api/tela/stop` 后 17860 端口关闭；再 launch 换到 17861 |
| Tela 队列 live（active/pending/pause/cancel） | ✅ 真实验证 | 装齐 `requirements.txt` 后 `run_tela.py` 真的监听 17860/17861：`pause true→false` 在 Tela 侧同步生效，`cancel` 返回 Tela 自己的 `{"ok": true}` |
| 页面自身发起的真实请求 | ✅ 真实验证 | `logs/console.log` 记录浏览器依次请求 health / timeline / bgm.candidates / sfx.place / schema.a02 / tela.process / tools.probe |
| ffmpeg 真实调用 | ✅ 真实验证 | `GET /api/tools/probe` 返回 `ffmpeg version 7.1.5` 与 exit 0 |
| A02/A04/BGM/时间轴算法 | ✅ 真实验证 | 274 条 Python 测试 + 48 条前端测试 + 接口数值 |
| tela 引擎 CLI（`bin/tela`）与 CUDA 出片 | ⚠️ 未验证 | 仓库不含 `bin/`、模型权重、GPU，属分发后才具备 |
| 154 镜十轨项目数据 | ⚠️ 部分验证 | `tests/fixtures/demo_EP01` 已按目录打开并聚合出 187 剪段 / 154 镜；用户本机 `<十轨项目目录>` 与 Windows 原生目录选择框仍需实机验证 |

即：**调用链和队列都是真的**（真的 spawn、真的 SIGTERM、真的读到 Tela 的 paused 字段），
缺的是 tela 引擎本体（`bin/tela` + 模型权重 + GPU）和真实片源数据这两块外部条件。
本沙箱的 Tela 是用临时 venv 装齐 `requirements.txt` 跑起来的界面层，能验证队列与 HTTP
契约，但点「生成」不会有出片结果。

## 四、组装成软件

### 1. 便携包（本环境可产）

```bash
python tools/make_package.py          # → dist/manju-recut-console-0.1.0.zip
```

解压后目标机器只需 Python ≥ 3.10（后端零第三方依赖），双击/执行启动脚本即可。

### 2. 单文件可执行（在有 PyInstaller 的机器上）

```bash
pip install pyinstaller
pyinstaller --noconfirm --onefile --name manju-recut-console ^
  --add-data "web;web" --add-data "data;data" --add-data "config.json;." ^
  launcher.py
```

注意三件事：`console_server.WEB_DIR` 需按 `sys._MEIPASS` 解析（打包时改成运行期常量）；
`config.json` 与 `logs/` 要落在 exe 同目录而不是临时解包目录；Windows 上用 `--noconsole` 时
日志必须只走文件。

### 3. 开机/常驻

- Windows：把 `start.bat` 的快捷方式放进启动目录，或用「任务计划程序」以「登录时」触发；
- Linux/macOS：`start.sh` 已带 nohup + PID，可再包一层 systemd unit（`ExecStart=.../start.sh`，
  `Restart=on-failure`）；
- 容器里（如本沙箱）：后台进程可能在回合结束时被回收——这是平台行为，不是程序问题，
  所以本轮同时保留了前台启动方式（`python launcher.py`）供持续观察。
