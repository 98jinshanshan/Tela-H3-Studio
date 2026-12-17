# TDK-1 插件全家桶嵌合模型 v1

> 原则：**所有后续改动都以插件/宿主形式与 Tela 官方版嵌合，不改 Tela 的 9 个受保护文件，不改官方源码。** UI 按钮、协议口、无界面引擎、后台文件通道、旧定制迁移，统一由仓库外的 **Tela Dock** 承载。

关联：`TEP-1_引擎标准接口协议_v1.md`、`TUP-1_万能适配插口协议_v1.md`、`TPS-1_插件宿主与界面挂载设计_v1.md`、`TPS-2_无界面后台引擎模式_v1.md`、`二次开发声明与合规清单.md`。

---

## 1. 总体嵌合模型

```text
┌──────────────────────── 外部生态 ────────────────────────┐
│ 漫剧生产线 │ 第三方客户端 │ Agent │ 云端 GPU 调度器         │
└───────────────────────┬────────────────────────────────┘
                        │ TEP-1 / TUP-1 / MCP / legacy /assets
┌───────────────────────▼────────────────────────────────┐
│              Tela Dock（独立宿主，插件全家桶）             │
│                                                        │
│  dock-core：反代 · HTML 注入 · 插槽 · 事件总线 · 会话     │
│  ├─ headless-engine：无界面拉起/唤醒/休眠                 │
│  ├─ tup-socket：发现 · attach · 三种插头                  │
│  ├─ tep-server：manifest/quote/jobs/events               │
│  ├─ asset-bridge：虚拟资产目录与后台文件传输               │
│  ├─ engine-link：顶栏三态灯 + 详情浮层 + 设置分区          │
│  ├─ plugin-manager：安装/绑定/启停/配置/日志              │
│  ├─ update-git-safe：3-way 安全更新（迁移目标）           │
│  └─ integrity-tools：本地签名辅助与校验提示               │
└───────────────────────┬────────────────────────────────┘
                        │ loopback 127.0.0.1（TELA_NO_BROWSER=1）
┌───────────────────────▼────────────────────────────────┐
│      Tela 官方版（原样安装/更新，受保护文件 0 改动）        │
│  /api/* · /static/* · 任务队列 · 模型引擎 · 图库 · MCP      │
└────────────────────────────────────────────────────────┘
```

**Dock 是“插排”，插件是“插头”，Tela 是“电器/引擎”。** Tela 升级时只换电器，插排和插头不动。

---

## 2. 全家桶组件与职责

| 插件 | 类型 | 核心职责 | 依赖 |
|---|---|---|---|
| `dock-core` | 宿主底座（非普通插件） | 反代、HTML 运行时注入、UI 插槽、事件总线、会话/令牌、插件加载、配置与日志 | 无 |
| `headless-engine` | 服务插件 | 隐藏拉起 Tela、按需唤醒、空闲休眠、`off/warming/ready/busy/draining/error` 状态机 | core |
| `tup-socket` | 协议插件 | `/.well-known/engine-socket`、`/socket/v1/attach`、`native.v1`/`mcp.v1`/`legacy.v053` 三插头、本地与云端发现 | core、headless |
| `tep-server` | 协议插件 | `/engine/v1/*`：manifest、sessions、quote、jobs、events、assets、稳定错误码 | headless、asset-bridge |
| `asset-bridge` | 数据面插件 | 虚拟资产目录、上传/导入/Range 下载/缩略图、权限范围与审计 | core |
| `engine-link` | UI + 服务插件 | 顶栏三态灯、详情浮层、设置分区、探活与 SSE 状态刷新 | tep-server 或 tup-socket |
| `plugin-manager` | UI + 服务插件 | 插件安装/绑定、启停、配置、日志、热重载、兼容检查 | core |
| `update-git-safe` | 服务插件（迁移目标） | Dock 侧执行 git 3-way 安全更新；排空队列、更新后重连 | core、headless |
| `integrity-tools` | 服务插件（迁移目标） | 本地签名辅助、校验提示；不替换官方保护机制 | core |
| `drama-kit`（可选） | 示例/业务插件 | 漫剧 Profile 到 TEP-1 Job 的映射、分镜批量提交、回调示例 | tep-server、asset-bridge |

说明：`dock-core` 是宿主的运行时，不通过插件形式加载；除此之外所有功能均为可装卸插件。用户所说的“都以插件形式嵌合”，指的是**对 Tela 的一切改动都发生在 Dock 与插件里，Tela 本体零修改**。

---

## 3. 安装、绑定与启用

### 3.1 产物

```text
TelaDock/
  TelaDock.exe                 # GUI 宿主，无黑框；可 --headless
  dock/
    adapters/tela-0.5.json     # DOM 与 API 适配档
    core/                       # 宿主代码
    sdk/python/                 # 插件 Python SDK
    sdk/js/                     # 插件前端 SDK
    plugins/
      headless-engine/
      tup-socket/
      tep-server/
      asset-bridge/
      engine-link/
      plugin-manager/
      update-git-safe/
      integrity-tools/
      drama-kit/
    bundles/tela-suite-v1.json  # 全家桶版本与依赖锁定
    data/
      registry.json             # 已安装插件/启停/配置/权限
      sessions.json
      logs/
  sockets.json                  # 供外部应用发现的本地插口描述
```

插件包格式：`tela-plugin-<id>-<version>.zip`，内部包含 `plugin.json`、`ui/`、`server.py`、`README.md`。安装包可带签名清单，Dock 安装时校验哈希与签名。

### 3.2 绑定 Tela

Dock 不复制、不改写 Tela。绑定方式：

1. **自动探测**：扫描 17860–17889 的 `/api/status`，确认 `version` 与页面标题；
2. **配置文件**：`dock/data/binding.json` 写明 Tela 根目录与期望端口范围；
3. **启动器绑定**：`Tela Studio.exe` 传 `--tela-root=<path>` 给 Dock；
4. 绑定后 Dock 只依赖 HTTP 接口与适配档，不读取受保护文件的内容。

### 3.3 一键安装全家桶

```bash
TelaDock.exe install --bundle tela-suite-v1
TelaDock.exe plugin enable engine-link
TelaDock.exe --headless          # 无界面引擎模式
TelaDock.exe status              # 打印插口状态、版本、插件
```

UI 内也可由 `plugin-manager` 完成同样操作：选择本地 zip / URL → 校验 → 依赖检查 → 安装 → 启用 → 热挂载。

`bundle.json` 示例：

```json
{
  "id": "tela-suite",
  "version": "1.0.0",
  "host_api": ">=1.2",
  "tela": ">=0.5.0 <0.6.0",
  "plugins": [
    { "id": "headless-engine", "version": "^1.0.0" },
    { "id": "tup-socket", "version": "^1.0.0", "requires": ["headless-engine"] },
    { "id": "tep-server", "version": "^1.0.0", "requires": ["tup-socket", "asset-bridge"] },
    { "id": "asset-bridge", "version": "^1.0.0" },
    { "id": "engine-link", "version": "^1.2.0", "requires": ["tep-server"] },
    { "id": "plugin-manager", "version": "^1.0.0" }
  ],
  "profiles": {
    "creator": ["engine-link", "plugin-manager"],
    "headless": ["headless-engine", "tup-socket", "tep-server", "asset-bridge"],
    "full": ["*"]
  }
}
```

三种套餐：`creator`（只要按钮与管理）、`headless`（无界面引擎与外部接入）、`full`（全家桶）。

---

## 4. 插件 API 与协作规则

### 4.1 宿主 API

Python 侧（插件注册）：

```python
def register(host):
    host.routes.get("/__dock/api/<plugin>/state", handler)
    host.events.subscribe("engine.state", on_state)
    host.slots.declare("topbar.right.before_settings", render, order=20)
    host.assets.register_root("projects", path="...", mode="rw")
    host.lifecycle.on_tela_restart(reset_connections)
```

JS 侧（UI 插件）：

```js
await TelaDock.mountSlot('topbar.right.before_settings', { id: 'engine-link', render, order: 20 });
TelaDock.on('engine.state', render);               // 状态灯刷新
TelaDock.on('task.updated', updateBadge);          // 队列徽标
await TelaDock.http.get('/api/status');            // 同源反代
await TelaDock.http.post('/__dock/api/engine-link/reconnect');
TelaDock.actions.openModal('settingsModal');      // 复用 Tela 既有动作
```

### 4.2 插件之间不直接互相 import

统一走三层事件：

- **引擎层**：`engine.state`、`engine.ready`、`engine.restarting`
- **作业层**：`job.created`、`task.updated`、`job.done`、`job.failed`
- **插件层**：`plugin.installed`、`plugins.changed`、`assets.created`、`config.updated`

好处：停用任一插件不会让别的插件崩溃；例如 `engine-link` 在 `tep-server` 被禁用时自动降级为只读探活灯。

### 4.3 权限声明

每个插件在 `plugin.json` 声明：`tela.api`、`tela.sse`、`tela.actions`、`assets.read`、`assets.write(roots)`、`dock.http`、`lifecycle.restart`、`secrets`。外部会话也复用同一权限模型（TEP-1 session scope）。

---

## 5. UI 嵌合清单

| 插槽 | 插件 | 表现 |
|---|---|---|
| `topbar.right.before_settings` | `engine-link` | 三态灯胶囊；点击弹详情浮层 |
| `settings.section.外部接入` | `engine-link` | 引擎地址/发现方式/协议/握手详情 |
| `settings.section.插件` | `plugin-manager` | 插件列表、启停、版本、配置、日志入口 |
| `drawer.task.tabs.外部作业` | `drama-kit`（可选） | 漫剧批次作业标签页 |
| `modal.overlay.asset-browser` | `asset-bridge`（可选 UI） | 虚拟资产浏览器，支持选取、预览、导入导出 |
| 独立页面 `/__dock/` | `plugin-manager` | 无 Tela 页面时也能管理、查看状态与插件 |
| 宿主嵌入紧凑灯 | `engine-link` | 外部漫剧页顶栏显示 `?embed=1` 精简灯 |

所有 UI 用 Shadow DOM 隔离样式；锚点变化时由 `adapters/tela-0.5.json` 回退到浮动容器。无界面模式只加载服务端插件，不挂载 UI。

---

## 6. 数据流与作业流（全家桶协作示例）

外部漫剧线提交一个 `std.video.fl2va@1` 镜头：

1. **发现**：外部应用读 `sockets.json` 或请求 Dock `/.well-known/engine-socket`，看到 `plug=native.v1`、`tup/tep` 可用、`binding=ready`；
2. **握手**：`POST /socket/v1/attach` 或 TEP-1 `POST /sessions`，协商 profile、tier、优先级、资产范围；
3. **预检**：`tep-server` 调 Tela `/api/status`、`/api/preview-cmd`，`quote` 返回档位与预计排队；
4. **素材**：`asset-bridge` 接收 `asset://` 引用或 URL，校验哈希、落到 `uploads/<session>`，返回可引用 ID；
5. **下单**：`tep-server` 生成幂等 job，内部映射到 Tela `POST /api/generate/video`，`out_name` 命名空间为 `projects/<project>/<episode>/<shot>_<take>`；
6. **执行**：`headless-engine` 保证引擎已就绪、UI 未打开也不影响；`dock-core` 订阅 `/api/logs/stream` 并广播 `task.updated`；
7. **状态灯**：`engine-link` 监听 `engine.state`/`task.updated`，顶栏从绿变“忙碌”，详情显示当前作业；
8. **取件**：`asset-bridge` 读取 `outputs` 与 `split_clips`，生成 `artifact://job/art` 引用；外部应用带会话令牌 Range 下载；
9. **完成**：job 转 `done`，引擎保留历史 TTL 168h，产物归宿主；可选回调通知外部漫剧线；
10. **界面点亮**：用户此时打开 Tela 页面，看到同一队列状态和产物，不影响进行中的外部作业。

---

## 7. 与 Tela 官方版的关系与“基线归零”

当前仓库里已有历史定制（git-safe 更新、签名重签、启动器、UI 改动）。全家桶稳定后走**基线归零**：

1. 把 `docs/` 中的协议/设计文档保留为插件文档或移到 Dock；
2. 把 UI、协议、更新、完整性、无界面能力全部由 Dock 插件提供；
3. 用官方上游标签重建干净基线，移除对 9 个受保护文件的本地修改；
4. 不再使用本地自签密钥覆盖官方签名；Dock 只读取/展示校验结果，不改官方清单；
5. Tela 后续升级回到普通官方更新，Dock 与插件不需要重签 Tela。

**当前阶段不强制立即归零**：现有 git-safe 更新和启动器仍可用；迁移按 H/P 分期逐步完成，避免一次性打断当前工作流。

---

## 8. 生命周期与更新策略

- **插件更新**：`plugin-manager` 校验签名与 `host_api`/`tela` 版本 → 排队 → 停止旧实例 → 加载新实例 → 广播 `plugins.changed`；不重启 Tela；
- **Tela 更新**：`headless-engine` 收到上游更新事件 → `draining` 排空/暂停新作业 → 官方更新器重启 → Dock 自动重连 → 恢复 `ready`；
- **Dock 自身更新**：Dock 是无状态宿主，更新后重新读取 `registry.json` 与插件包，配置不丢；
- **不兼容处理**：Tela 版本超出插件 `tela` 范围时只禁用该插件 UI，保留核心引擎调用；提示安装新适配档；
- **回滚**：每个插件包保留上一版本目录，`plugin-manager` 可一键回滚；Dock 配置有备份。

---

## 9. 安全边界

- Dock 默认只监听 `127.0.0.1`；远程访问必须显式开启，并使用 TUP-1 的 Bearer Token / 会话令牌；
- 插件权限按最小原则声明；`assets.write` 只能写在授权根内；`lifecycle.restart` 需要显式授权；
- 外部会话不能调用 Tela 的设置导出、更新执行、密钥读取、文件删除等管理接口；沿用 TUP-1 白名单；
- 所有文件路径规范化并限制在虚拟根内，拒绝 `..`、符号链接/目录联接逃逸；不暴露真实绝对路径；
- 插件包签名校验；未签名插件只能进入“禁用/开发模式”，不能启用生产会话；
- 审计日志记录插件安装、权限变更、外部会话、资产读写与作业提交。

---

## 10. 开发套件与测试

`TelaDock/sdk/` 提供：

- Python 插件基类：`Plugin`、`register(host)`、配置读写、日志、事件；
- JS SDK：`mountSlot`、`on`、`http`、`actions`、`config`；
- `dock dev --plugin <dir>`：热重载插件，不需要重启 Tela；
- `dock test`：对插件跑 manifest/compat、插槽挂载、事件与权限单元测试；
- Mock Tela：模拟 `/api/status`、`/api/generate/*`、`/api/logs/stream`，在没有显卡的机器上做协议联调。

契约测试：

- TEP-1：manifest 字段、session 协商、job 幂等、状态机、错误码、SSE seq 续传；
- TUP-1：三插头 attach、白名单 403、未绑定引擎时 `unavailable` 自动重连；
- UI：三种灯态、适配档锚点变化/回退、无界面模式不挂 UI；
- 资产：授权根读写、`..` 逃逸拒绝、Range 续传、哈希校验。

---

## 11. 分期与验收

| 阶段 | 内容 | 验收 |
|---|---|---|
| D0 | `dock-core` + `headless-engine` + `plugin-manager` 骨架 | Dock 无界面拉起官方 Tela，`/__dock/` 可见插件状态 |
| D1 | `tup-socket` + `tep-server` + `asset-bridge` | 外部脚本 attach → 提交一单 → 无 UI 取回产物 |
| D2 | `engine-link` | 顶栏三态灯、详情浮层、设置分区；断开/重连正确 |
| D3 | 旧定制迁移 | git-safe 更新、完整性工具以插件运行；受保护文件无改动 |
| D4 | 全家桶打包/一键安装/回滚 | `install --bundle` 成功，禁用任一插件不拖垮其他插件 |
| D5 | 基线归零 | 官方上游干净基线 + Dock/插件完整嵌合，完整性使用官方签名 |

总验收标准：

1. Tela 的 9 个受保护文件 `git diff` 为空；
2. 官方 Tela 任意小版本更新后，Dock 自动重连、按钮仍在、协议仍可用；
3. UI 模式与无 UI 模式都能完成同一条生产链路；
4. 外部应用只凭 Dock 地址与会话令牌即可发现、握手、下单、取件、浏览授权资产；
5. 禁用/删除任一非核心插件不会破坏 Tela 原生功能。
