# TPS-1 插件宿主与界面挂载设计 v1

> 目标：让「引擎连接指示灯、外部接入协议、以及我们自己做的所有小改动」不再写进 Tela 受保护文件，而是由仓库外的 **Tela Dock 插件宿主** 在运行时挂载。Tela 升级时替换自身文件，Dock 与插件无需重签、无需重新打补丁。

关联文档：`TEP-1_引擎标准接口协议_v1.md`、`TUP-1_万能适配插口协议_v1.md`、`二次开发声明与合规清单.md`、`漫剧生产线接入与嵌入方案.md`。

---

## 1. 结论

**可行，且推荐把「插件系统」和「万能适配插口」合成同一个东西：Tela Dock。**

Dock 是一个仓库外、独立运行的本地服务，同时承担四件事：

1. **反向代理**：浏览器访问 Dock 端口，Dock 把请求流式转发给 Tela 本机端口（17860–17889）。
2. **运行时注入**：代理 HTML 响应时，把一段 `<script src="/__dock/bootstrap.js">` 注入到 `</body>` 前，不修改磁盘上的 `index.html` / `main.js`。
3. **插件宿主**：加载 `plugins/` 目录下的插件，提供 UI 插槽、事件总线、动作桥、插件后端路由、插件管理页。
4. **协议插口**：对外暴露 TUP-1 的 `/.well-known/engine-socket`、`/socket/v1/*` 与 TEP-1 的 `/engine/v1/*`，并把老 `/api/*`、MCP、外部 Agent 统一转进来。

启动器 `Tela Studio.exe` 以后启动 Dock 并打开 Dock 地址；Tela 仍然只监听 loopback，原启动脚本和 `.bat` 都可保留。

---

## 2. 连接指示灯按钮应该放在哪

### 2.1 主位置：顶栏（全局常驻，不放进任何单个工作窗口）

当前顶栏（`studio/static/index.html`）结构：

- 左：Logo、版本号、官方声明徽章、语言切换、显卡状态 chip
- 中：四个生产窗口页签（视频换人 / 视频生成 / 超清生图 / 高清超分）
- 右：新手/专业模式、任务队列、参考手册、模型管家、设置、主题切换

**建议挂在顶栏右侧分组、`设置` 按钮左边**，形态为一个紧凑胶囊按钮：

- 灯 + 短文案：`● 引擎未配置` / `● 引擎已连接` / `● 引擎已断开`
- 三种状态沿用上一轮确定的三态：绿实心 + 轻呼吸、红实心、灰空心
- 点击弹出详情浮层：引擎名、版本、协议版本、可用 Profile 数、完整性状态、最近心跳、延迟、重连按钮
- 新手模式下只显示灯 + `引擎`，专业模式显示完整短文案
- 颜色/字号/圆角沿用现有 `.ver-tag` / `.gpu-chip` 的视觉语言
- **必须全局可见**：因为它表示「外部应用 ↔ 本机 Tela 引擎」的通道状态，不属于视频换人、生图等任何一个业务窗口

不选顶栏左侧的原因：左侧已有官方徽章 + 语言切换 + 显卡 chip，窄屏容易挤压换行；右侧靠近「设置 / 模型管家」，与引擎配置、插件管理的入口在同一区域，更符合操作动线。

### 2.2 第二位置：设置弹窗新增「引擎与插件」分区

- 引擎地址 / 自动发现开关（本地端口、sidecar 端口、云端 Locator）
- 当前握手结果与协议详情
- 插件列表：启用/停用、重载、配置、日志、安装
- 等价于 Dock 的插件管理页 `/__dock/`，Tela 内只嵌入一个入口和摘要

### 2.3 第三位置：外部宿主嵌入时的紧凑形态

- 外部漫剧工作台用 iframe 嵌入 Tela 工作窗口时，在宿主自己的顶栏显示 `● 引擎已连接`，Tela 内部通过 `?embed=1` 隐藏自己的顶栏指示，避免重复
- 宿主不嵌入页面、纯 API 调用时，状态灯由宿主自己的 UI 调 `/engine/v1/manifest` 或 `/.well-known/engine-socket` 绘制

### 2.4 第四位置：独立兜底页

- 如果某个 Tela 版本 DOM 变化导致顶栏插槽挂不上，Dock 自动降级为右下角悬浮灯；仍失败则可直接打开 `http://127.0.0.1:<dock_port>/__dock/` 的状态与插件面板
- 指示灯永远不会“消失到找不到”

---

## 3. 为什么不在当前项目里直接加按钮

当前 `studio/static/index.html` 与 `studio/static/js/main.js` 都在 9 个受保护文件清单里：

- 直接改它们：触发完整性告警，必须 `python tools/sign_integrity.py` 重签；
- 每次 Tela 升级若上游也改了这两个文件，3-way merge 容易冲突，仍要重新合并、重签；
- 我们的定制会与上游官方 manifest 签名长期分叉。

Dock 方案不改任何一个受保护文件，`git diff` 对 9 个文件始终为空，完整性校验天然通过。

---

## 4. Dock 运行时注入流程

```text
浏览器 / 外部宿主
      │  http://127.0.0.1:17900/  (Dock)
      ▼
┌──────────────────── Tela Dock (独立进程) ────────────────────┐
│ 1. 发现：探测 17860-17889 的 /api/status，缓存版本与端口       │
│ 2. 反代：/api/* /static/* /outputs/* /favicon.ico → Tela      │
│          SSE/大文件 Range 流式透传，不落盘、不缓冲整包          │
│ 3. 注入：GET / 的 HTML 响应在 </body> 前插入 bootstrap.js      │
│ 4. 插件宿主：/__dock/* 提供 SDK、插件静态资源、插件后端 API     │
│ 5. 协议口：/engine/v1/*（TEP-1）与 /.well-known/engine-socket │
│          与 /socket/v1/*（TUP-1）                              │
│ 6. 事件中继：订阅 Tela SSE 并分发给插件与外部订阅者             │
└──────────────────────────────────────────────────────────────┘
      │  loopback 转发
      ▼
 Tela Studio (17860，原样运行，磁盘文件 0 改动)
```

注入的 `bootstrap.js` 做四件事：

1. 读取 Dock 下发的插件清单与启停状态；
2. 根据 Tela 版本选择**界面适配档**（adapter profile），定位顶栏、设置弹窗等锚点；
3. 在页面角落建立 `#tela-dock-root`，按插槽顺序挂载各插件 UI；
4. 暴露 `window.TelaDock` SDK：`mountSlot`、`on`、`callAction`、`http`、`openModal` 等。

Tela 页面本身的脚本完全不知道 Dock 存在，原有逻辑不受影响。

---

## 5. 界面适配档（让按钮跨版本存活）

Dock 不把 DOM 选择器写死在插件里，而是维护界面适配档：

```json
{
  "tela_range": ">=0.5.0 <0.6.0",
  "slots": {
    "topbar.right.before_settings": "header.topbar .top-r > button:last-of-type",
    "topbar.left.after_gpu": "header.topbar .gpu-chip",
    "settings.section": "#settingsModal .modal-body",
    "drawer.task.tabs": "#taskDrawer .drawer-tabs"
  },
  "actions": {
    "setTask": "setTask",
    "setMode": "setMode",
    "openModal": "openModal"
  }
}
```

- 启动时用 `/api/status` 的 `version` 选最接近的适配档；
- 每个插槽按“首选选择器 → 备选选择器 → 创建浮动容器”三级回退；
- 顶栏结构改动只需给 Dock 增加一份新的适配档，不动任何插件代码；
- Dock 后台每 10 秒探活，探测到 Tela 升级并重启后自动重新取页面、重新注入，插件无需重装；
- 插件 UI 用 Shadow DOM 隔离样式，不污染 Tela 既有 CSS；
- 插件静态资源由 Dock 提供，可加 `?v=<plugin_version>` 防缓存。

---

## 6. 插件包规范

目录建议：

```text
Tela-Dock/
  dock.py                      # 启动入口与反代
  plugins/
    engine-link/
      plugin.json
      ui/index.js
      ui/style.css
      server.py                # 可选：插件自己的后端
    plugin-manager/
      plugin.json
      ui/index.js
    update-git-safe/           # 现有 git-safe 更新迁移目标
      plugin.json
      server.py
      ui/index.js
      three_way_merge.py
  data/
    registry.json              # 启停状态、配置、最近错误
    logs/
```

`plugin.json` 示例：

```json
{
  "id": "engine-link",
  "name": "引擎连接指示灯",
  "version": "1.0.0",
  "host_api": ">=1",
  "tela": ">=0.5.0",
  "slots": [
    { "name": "topbar.right.before_settings", "order": 20 },
    { "name": "settings.section", "order": 10 }
  ],
  "permissions": ["tela.api", "tela.sse", "tela.actions", "dock.http"],
  "config_schema": {
    "engine_url": { "type": "string", "default": "auto" },
    "probe_interval_ms": { "type": "number", "default": 5000 }
  }
}
```

插件类型：

- **纯 UI 插件**：只提供 `ui/`，适合状态灯、快捷入口、批量操作增强；
- **纯服务插件**：只提供 `server.py`，如外部漫剧适配器、更新器；
- **混合插件**：UI + 自己的后端路由 `/__dock/api/<plugin_id>/*`。

插件可以热重载：Dock 向所有打开的页面广播 `plugins.changed`，前端重新拉取清单并重挂插槽；不需要重启 Tela，也不需要刷新浏览器（必要时可局部重载）。

---

## 7. 插件宿主 JS API（建议最小集）

```js
// 挂载 UI 到具名插槽
const handle = await TelaDock.mountSlot('topbar.right.before_settings', {
  id: 'engine-link',
  render(el, ctx) { ... },
  order: 20
});

// 调用 Tela 既有全局动作（同源页面内）
TelaDock.actions.setTask('video');
TelaDock.actions.setMode('pro', true);
TelaDock.actions.openModal('settingsModal');

// 与 Tela 后端/插件后端通信（自动带同源与错误归一）
await TelaDock.http.get('/api/status');
await TelaDock.http.post('/__dock/api/engine-link/reconnect');

// 订阅事件：任务状态、SSE 日志、引擎状态、插件变更
TelaDock.on('engine.state', fn);
TelaDock.on('task.updated', fn);
TelaDock.on('plugins.changed', fn);

// 读取本插件配置
const cfg = await TelaDock.config.get('engine-link');
```

后端插件路由示例：

```python
# plugins/engine-link/server.py
def register(app, host):
    @app.get("/__dock/api/engine-link/state")
    def state():
        return host.engine_probe()   # 返回连接状态、版本、协议、profile 数
```

---

## 8. 现有定制如何迁移为插件

| 现有定制 | 当前所在文件 | 迁移为插件后的归属 | 说明 |
|---|---|---|---|
| 引擎连接指示灯 | 尚未实现 | `engine-link` 插件 | 顶栏灯 + 设置分区 + 探活 + SSE |
| 协议 TEP-1 / TUP-1 | `docs/` 文档 | Dock 协议层 | 本来就是外置协议，直接由 Dock 暴露 |
| 下载更新不覆盖本地改动 | `studio/updater.py`、`app.py`、`index.html` 等 | `update-git-safe` 插件 | Dock 侧执行 git 3-way merge；不补丁 Tela |
| 完整性重签辅助 | `tools/sign_integrity.py`、`integrity_guard.py` 相关流程 | `integrity-tools` 插件 | 只做辅助与提示；不需要改受保护文件 |
| 启动器 exe | `tools/launcher/` + `Tela Studio.exe` | 保留在 Dock 外部 | 改为拉起 Dock 并打开 Dock 地址 |
| 提示词/适配文档 | `docs/` | 仍放仓库 `docs/` 或插件文档 | 无副作用 |

迁移顺序建议：新功能（引擎灯、插件管理器）直接按插件写；旧定制先保留，等插件宿主稳定后再逐项迁出，避免一次性推翻现有可用流程。

---

## 9. 跨版本更新为什么能“立即生效”

1. Tela 更新：只替换 Tela 仓库自身文件并重启；
2. 启动器重新拉起/保持 Dock；Dock 探测到新版本，选择对应界面适配档；
3. 用户浏览器刷新或页面重连后，Dock 注入的 `bootstrap.js` 再次加载插件；
4. 插件清单来自 Dock 自己的目录，不随 Tela 更新而丢失；
5. 全程不改 Tela 的受保护文件，所以不需要每次更新后重新签名；
6. 插件有错误时只影响自己的插槽，Dock 捕获异常并显示降级 UI，不阻塞 Tela 主页面。

真正需要留意的变化只有两类：

- **接口变化**：`/api/status`、`/api/logs/stream`、任务字段等如果改名，Dock 通过适配层兼容；
- **DOM 变化**：顶栏/弹窗锚点变化时更新适配档选择器，或使用兜底容器。

所以更准确的说法是：**Tela 升级不再需要改 Tela 源码；只有界面大改时才需要更新 Dock 的适配档，插件本身不动。**

---

## 10. 安全与隔离边界

- Dock 只监听 `127.0.0.1`；远程访问必须显式开启并启用 TUP-1 的 Token / 会话鉴权；
- 本地同源插件默认视为受信任代码，可以调用 Tela 的 `/api/*`；不要安装来路不明的插件；
- 对第三方插件可提供两种更严格模式：iframe + 独立端口 + `postMessage` 桥，或 Shadow DOM + 权限声明审计；
- Dock 不暴露 Tela 设置导出、配置写入、更新删除等管理接口给外部插头，沿用 TUP-1 的白名单；
- 完整性校验仍以 Tela 自己的 `integrity_manifest.json` 为准，Dock 不改磁盘文件，因此不会触发告警；
- Dock 自身日志、插件日志分目录放 `data/logs/`，便于排障。

---

## 11. 落地阶段

- **P0**：`dock-lite` 单文件反向代理 + HTML 注入 + 一个内置插件（顶栏三态灯 + 点击详情浮层），先证明“不改 Tela 文件即可出现按钮”；
- **P1**：插件清单、启停、配置、`/__dock/` 管理页、Shadow DOM 插槽、设置弹窗分区；
- **P2**：`engine-link` 接真实 TEP-1/TUP-1 探活与 SSE；Dock 同时暴露协议端点；
- **P3**：把 git-safe 更新、完整性工具迁为插件；启动器 exe 改为拉起 Dock；
- **P4**：插件开发者文档 + 示例插件 + 多版本适配档测试。

验收要点：

1. 9 个受保护文件的 `git diff` 始终为空，`/api/integrity/status` 返回 ok；
2. 用 Dock 地址访问，顶栏出现三态灯，切换模拟未配置/已连接/已断开时表现正确；
3. 停掉 Tela 再恢复，Dock 与指示灯自动从红变绿，无需刷新；
4. 模拟 Tela 版本变化（改标题版本号或替换页面结构），插件通过适配档仍能挂载或降级到浮窗；
5. 启停任一插件不影响其他插件与 Tela 主功能。
