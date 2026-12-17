# 桌面壳（原生窗口）

`python launcher.py` 的默认形态：先把 `console_server` 起起来，再用 **pywebview**
（Windows 走 `gui="edgechromium"`）开一个原生窗口加载 `http://127.0.0.1:<port>/`，
**默认不打开浏览器**。`--browser` / `--no-window` 只是调试与无界面场景的入口。

| 维度 | 约定 |
|---|---|
| 第三方依赖 | 只有 `pywebview`，锁在 `requirements-desktop.txt`（`pywebview==6.2`） |
| 业务本体 | `recut/`、`console_server.py`、`web/` 仍然**零第三方依赖**；不装 pywebview 也能 `--browser` / `--no-window` |
| HTTP 契约 | 不改 `console_server` 的 14 GET + 7 POST；`/api/shutdown` 是桌面壳运行期给 handler 打的补丁（见第五节） |
| Tela 引擎 | 不碰引擎源码、不派发生成任务；关窗也不会强杀 Tela 里的任务 |
| 运行期产物 | `logs/app.lock`、`logs/window_state.json`（`logs/` 已被 .gitignore 排除） |

代码目录：`desktop/`（`single_instance.py` / `window_state.py` / `webview2.py` /
`lifecycle.py` / `app.py`），入口仍是根目录 `launcher.py`。

## 一、安装与依赖

```bash
pip install -r requirements-desktop.txt      # 只装 pywebview==6.2
python launcher.py --check                   # 仍只查 Python/端口/data/ffmpeg/tela 入口
```

- Windows 上 pywebview 自带 `pythonnet`（EdgeChromium 后端需要），不用另装。
- **WebView2 运行时属于系统组件**：本程序只探测、只给下载入口，**不自动安装**（见第六节）。
- 未装 pywebview 时默认窗口模式会打印安装提示并以退出码 `2` 退出；它**不会**偷偷改成开浏览器。

## 二、启动方式

| 命令 | 行为 |
|---|---|
| `python launcher.py` | **默认**：原生窗口（1440×900，最小 1180×720），不开浏览器 |
| `python launcher.py --browser` | 调试：不开窗口，用系统默认浏览器打开同一个地址 |
| `python launcher.py --browser`（旧名 `--open-browser`） | 同上，旧名保留 |
| `python launcher.py --no-window` | 调试/常驻：只跑 HTTP 服务，不开窗口也不开浏览器 |
| `start.bat` | Windows：依赖检查 → 原生窗口 |
| `./start.sh` | Linux/macOS：依赖检查 → 后台 `--no-window` 常驻（`logs/console.pid`） |

`--browser` 与 `--no-window` 互斥（argparse 直接报错），避免「既不开窗又开浏览器」的含糊组合。
Linux/macOS 上不做 WebView2 检查，交给 pywebview 自选后端（需要系统装了 GTK/Qt）。

### 打开本机十轨项目

顶栏「打开项目」→ `desktop/app.py::ProjectPicker`（pywebview `js_api`）弹原生目录选择框
（`window.create_file_dialog(FOLDER_DIALOG)`）→ 前端 `POST /api/projects/open {path}`
→ 后端校验绝对路径 / 存在 / 是目录 / 可读 / 含 `V01_视频轨.json` → 登记到
`var/state/projects.json` 并设为当前项目 → 五块面板按该目录刷新。

| 场景 | 行为 |
|---|---|
| 桌面窗口 | 原生文件夹选择框；取消返回 `null`，不报错、不打开任何东西 |
| `--browser` / `--no-window` | 没有原生对话框，页面显示绝对路径输入框兜底 |
| `js_api` 边界 | 只返回路径字符串，不校验、不读取、不打开；打开动作仍走后端校验 |
| 同一目录再打开 | 路径哈希 id 不变，登记簿覆盖同一条记录 |
| 源目录 | 只读：登记簿写在控制台自己的 `var/state/projects.json`，不写项目目录 |

## 三、单实例

两层守卫，各管一件事：

1. **Windows 具名互斥量** `Global\ManjuRecut`（`desktop/single_instance.py`）
   - 名字放 `Global\` 命名空间：跨登录会话（快速切换用户、远程桌面）也能撞上；
   - 受限会话建不了 Global 对象时退回 `Local\ManjuRecut`，仍失败就只靠 `app.lock`；
   - 判断进程存活用 `tasklist`，**不用** `os.kill(pid, 0)`——Windows 上那会真的终止进程。
2. **`logs/app.lock`**：JSON `{pid, host, port, url, title, mode, started_at}`
   - 第二实例据此知道第一实例的端口与窗口标题；
   - 上次崩溃留下的陈旧锁（pid 已不在）会被接管，不会把程序永久锁死。

二次启动的行为：读到 `app.lock` → `FindWindowW(title)` → `ShowWindow(SW_RESTORE)` +
`SetForegroundWindow` 前置已有窗口 → 本进程退出码 `0`。**不会再抢一个端口、不会起第二个服务。**

## 四、窗口与几何记忆

| 项 | 值 |
|---|---|
| 默认尺寸 | 1440×900 |
| 最小尺寸 | 1180×720（`min_size` + 读回时夹取） |
| 位置/大小记忆 | `logs/window_state.json`，`resized` / `moved` 事件即时更新，关窗时再落盘一次 |

读数时做两件事：非法/缺失值回落默认；小于下限的值夹到 1180×720（避免历史记忆把窗口缩成一条缝）。
换显示器导致的坐标越界不做自动纠正（见「已知限制」）。

## 五、关闭流程

```
点关闭
  ├─ 无任务            → POST /api/shutdown → 等 ≤10s → 退出进程
  └─ 有任务            → MessageBoxW 确认（OK=退出 / 取消=留在窗口）
                          ├─ 取消 → 窗口继续开着，服务不动
                          └─ 确定 → POST /api/shutdown → 等 ≤10s
                                      ├─ 停住 → 退出进程
                                      └─ 超时 → os._exit(1) 强制结束（不半死）
```

- **「有任务」以 Tela 队列为准**：`GET /api/tela/queue` 的 `active` 有值或 `pending_count > 0`。
  Tela 进程活着但队列不可达（`DEGRADE_PASS`）时按「查不到任务」处理，直接退。
- **`/api/shutdown` 不改契约**：`desktop/lifecycle.py::install_shutdown_route` 在运行期把
  server 的 handler 换成 `ConsoleHandler` 的子类，只在这个进程里多认一个路径；
  `console_server.POST_ROUTES` 仍是 14 GET + 7 POST，`tools/s8_audit.py` 的集合 Diff 不受影响。
  桌面模式之外（`--browser` / `--no-window`）没有这个路由，请求它是 404。
- 关窗**不会**强杀 Tela 的子进程；要停 Tela 请用页面上的「停止」或 `POST /api/tela/stop`。
- 超时 kill 用 `os._exit(1)`：比留下一个还在监听端口、却已经没有窗口的「半死进程」诚实。

## 六、WebView2 探测与回退（不白屏、不自动装）

`desktop/webview2.py::probe()` 查两路独立证据：

| 来源 | 判据 |
|---|---|
| 注册表 | `HKLM/HKCU` 下 `SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` 的 `pv`（64 位视图 + `WOW6432Node` + 每用户安装都查） |
| 文件 | `%ProgramFiles(x86)%`、`%ProgramFiles%`、`%LOCALAPPDATA%` 下 `Microsoft/EdgeWebView/Application/*/msedgewebview2.exe` |

任一命中即可用，返回 `{ok, version, exe, source, detail}` 并如实写出命中的是哪一路。

两路都缺时，`desktop/app.py::ask_fallback()` 用原生 `MessageBoxW`（`MB_YESNOCANCEL`）给三个选项：

| 按钮 | 行为 |
|---|---|
| 是 | 打开 WebView2 官方下载页（`DOWNLOAD_URL`），然后退出；**不下载、不安装** |
| 否 | 「浏览器模式」：用系统浏览器打开控制台，服务继续跑，直到关掉进程或 `POST /api/shutdown` |
| 取消 / 关闭对话框 | 直接退出（退出码 1） |

建窗阶段抛异常（后端初始化失败等）走同一个三选一，所以不会出现「白窗口 + 什么都不发生」。
Linux/macOS 跳过 WebView2 检查（`source="platform"`），由 pywebview 自选后端。

## 七、打包

### 1. 便携 zip（本仓库自带工具）

```bash
python3 tools/make_package.py     # → dist/manju-recut-console-0.1.0.zip
```

包里已包含 `desktop/` 与 `requirements-desktop.txt`；目标机器解压后：

```bash
pip install -r requirements-desktop.txt    # 想用原生窗口才需要
python launcher.py                         # 窗口
python launcher.py --no-window             # 纯服务
```

### 2. 单文件 exe（有 PyInstaller 的 Windows 机器）

```bat
pip install pyinstaller pywebview==6.2
pyinstaller --noconfirm --onefile --windowed --name manju-recut-console ^
  --hidden-import desktop.app --hidden-import desktop.single_instance ^
  --hidden-import desktop.lifecycle --hidden-import desktop.webview2 ^
  --hidden-import desktop.window_state ^
  --add-data "web;web" --add-data "data;data" --add-data "config.json;." ^
  launcher.py
```

注意事项：

- `desktop` 是运行期（函数内）动态导入，必须显式 `--hidden-import`，否则打包后窗口模式报 `ModuleNotFoundError`；
- `--windowed` 下没有控制台，日志只能看 `logs/console.log`（`launcher._setup_logging` 已经同时写文件）；
- `console_server.WEB_DIR` 与 `logs/` 要落在 exe 同目录而不是 `sys._MEIPASS` 临时解包目录（与 `docs/REAL_ENGINE.md` 的口径一致）；
- 目标机仍需系统级 WebView2 运行时（Win10/11 一般已预装）。

## 八、日志与排障

| 现象 | 看哪里 / 怎么做 |
|---|---|
| 窗口没起来，退出码 2 | 没装 pywebview → `pip install -r requirements-desktop.txt` |
| 弹「原生窗口不可用」 | 按提示装 WebView2 运行时，或选「否」先用浏览器模式 |
| 二次启动只闪一下就退 | 正常：已有实例，已前置它的窗口；`logs/app.lock` 里有 pid/url |
| 关窗后进程还在 | 看 `logs/console.log` 是否有「HTTP 服务 10 秒内未退出」；正常路径会停在 `POST /api/shutdown` |
| 窗口位置跑丢 | 删 `logs/window_state.json` 回到 1440×900 居中 |
| 点「打开项目」没弹选择框 | 看 `logs/console.log` 是否有「目录选择框不可用」；`--browser` 模式没有原生框，直接用输入框填绝对路径 |

## 九、测试与门禁

```bash
python3 -m unittest discover -s tests -p "test_*.py"     # 含 test_desktop_shell.py
python3 tools/s8_audit.py                                # 路由集合 / 文档一致性
```

`tests/test_desktop_shell.py` 覆盖（不需要真实 Windows / WebView2 / pywebview）：

- CLI：默认窗口模式、`--browser` / `--open-browser`、`--no-window`、二者互斥、host/port 覆盖；
- 单实例：互斥量独占、互斥量不可用回退 `app.lock`、陈旧锁接管、owner 元数据往返；
- WebView2 探测：注册表命中、仅 exe 命中、两路皆无、非 Windows 跳过（全部 mock）；
- 回退对话框：`IDYES/IDNO/IDCANCEL` 三个分支 + 关闭确认 OK/取消；
- 关闭流程：无任务直退、有任务取消、有任务确认、超时强制 kill、shutdown 请求失败仍能收尾；
- 契约护栏：`/api/shutdown` 不在 `console_server` 路由表；未打补丁的 server 对它仍回 404；
- 窗口几何：默认值、最小尺寸夹取、位置/大小往返、坏文件回落。

## 十、Windows 手动验证清单

自动测试覆盖不到「真的有窗口」的部分，发版前按这张表走一遍：

1. `pip install -r requirements-desktop.txt` → `python launcher.py`：原生窗口出现，**浏览器没有新标签页**；
2. 窗口初始 1440×900；拖到左下角并缩放成 1300×800 → 关窗 → 再启动：位置与大小被记住；
3. 把窗口拖到最小：停在 1180×720，不能再小；
4. 窗口开着时再执行一次 `python launcher.py`：第二个进程秒退，第一个窗口被拎到最前；
5. 无任务时关窗：进程退出，任务管理器里没有残留 python 进程；
6. 在 Tela 里排一个任务（`active` 或 `pending > 0`）再关窗：弹原生确认；点「取消」窗口还在、服务还在；
7. 同上再点「确定」：`logs/console.log` 出现 `POST /api/shutdown`，进程在 10 秒内退出；
8. 临时改注册表/目录使 `probe()` 判缺失（或断点模拟），启动后弹三选项：分别验证「是→下载页」「否→浏览器模式」「取消→退出」；全程无白窗口；
9. `python launcher.py --browser` 与 `--no-window` 各自行为正确，且都不加载 pywebview。

## 十一、已知限制

- 多显示器调整（拔掉副屏）后，记住的坐标可能落在屏幕外；目前不自动纠正，删 `logs/window_state.json` 即可复位。
- 二次启动前置依赖窗口标题 `漫剧重剪控制台`（`FindWindowW` 精确匹配）；改标题需同步 `desktop/app.py::WINDOW_TITLE`。
- 非 Windows 只做「能跑」级别支持：不查 WebView2、前置窗口为空操作（返回 False，如实记录日志）。
- `/api/shutdown` 只存在于桌面模式；`--browser` / `--no-window` 下仍是 404，这是有意的契约边界。
