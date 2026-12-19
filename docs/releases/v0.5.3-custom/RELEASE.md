# Tela Studio v0.5.3-custom 自研版本归档

- **归档日期**：2026-12-17
- **基线**：上游 Tela Studio v0.5.3（panxxpan/Tela-H3-Studio，worktree `Tela-baseline-v0.5.3` = `ff4210f`）
- **云端仓库**：https://github.com/98jinshanshan/Tela-H3-Studio
- **归档时 HEAD**：`b957d49`（`main` 与 `codex/local-custom-v0.4.13` 同步指向）
- **本目录性质**：自研内容按版本归档——推送确认后的版本快照文档（变更清单 / 提交记录 / 插件清单 / 验收记录）

---

## 1. 变更清单（自研内容总览）

### 1.1 引擎侧（9 受保护文件保持官方原样，定制全部绕开）

| 模块 | 文件 | 变更 |
|---|---|---|
| D7 统一入口 | `studio/dock_discovery.py`（新增） | Dock 存活探测：binding/config 端口 + 默认范围（17910…），`/__dock/config.json` 探活，返回 Dock 根地址 |
| D7 统一入口 | `studio/routes/workspace_routes.py` | 首页三分支：反代请求（`X-TelaDock-Proxied`）直出；探测请求（Accept 非 text/html）直出；浏览器导航且 Dock 存活 → 307 跳 Dock。防重定向环 + 防健康检查误判 |
| D7 统一入口 | `TelaDock/dock/host.py` | 反代转发根路径时注入 `X-TelaDock-Proxied: 1` |
| D7 文案 | `studio/services/model_env_ops.py` | `block_reason` 三处改为指向「安全拉取仓库更新」按钮（git 模式官方一键更新本就禁用） |
| git-safe 更新集成 | `studio/services/model_env_ops.py` | `_worker_git_safe_update`、`git_safe_update_service`、`can_git_safe_update` / `git_result` 字段（合入自 origin/main） |
| git-safe 更新集成 | `studio/routes/system_ops_routes.py` | `POST /api/update/git-safe` 路由 |
| git-safe 更新集成 | `studio/static/js/modals/system-modals.js` | `startGitSafeUpdate()`、`btnGitSafeUpdate` 显隐、`updGitResult` 上次更新回显、`refreshModelManagerStatus` |
| git-safe 更新集成 | `studio/static/index.html` | `updGitResult` 容器、`btnGitSafeUpdate` 按钮、模型状态刷新按钮（合入自 origin/main） |
| D6 FFmpeg 探针 | `studio/services/model_env_ops.py` | 校准改为探针优先：本地查找 → `-version` → libx2564 校验 → 瞬时失败重试一次 → 才允许联网下载；全程 `tasks.log` 可见 |
| 运行时修复 | `studio/runtime.py` | `__all__` 补 `DOWNLOAD_PROGRESS_RE`（修既有 test_model_readiness 失败） |
| 文案 | `studio/static/locales/{en,zh-CN,zh-TW}.json` | D7/git-safe 文案三语键（en.json 合并后 5418 键） |

### 1.2 TelaDock 插件栈（源码已入库，运行时数据已 ignore）

| 插件 | 职责 |
|---|---|
| `tep-server` | TEP-1 引擎标准接口：manifest / sessions / quote / jobs / assets（Range）/ events；asset://sha256 登记；参数编译警告透传 |
| `tup-socket` | TUP-1 万能适配插口：发现端点、握手、native.v1 插头 |
| `asset-bridge` | 虚拟资产目录 / 上传 / Range 下载 / 缩略图 / 审计 |
| `engine-link` | 引擎三态灯 / 详情浮层 / 设置分区 / 重连 |
| `update-git-safe` | 安全拉取仓库更新（保留本地修改、仅更新未改动文件、快照回滚） |
| `integrity-tools` | 完整性签名 / 校验工具面 |
| `plugin-manager` | 插件注册表 API + **D4 全家桶**（bundle inspect / install / rollback） |
| `headless-engine` | TPS-2 无界面后台引擎模式 |
| `model-status` | 模型状态刷新 |

宿主设施：`TelaDock/dock/`（host / cli / config / engine / bundle / sdk.js / bootstrap.js / adapters）、`TelaDock/bundles/tela-suite-v1.json`（全家桶清单）、`TelaDock/skills/`（TSK-1 Skill 内核）。

### 1.3 协议文档（docs/）

`TEP-1` `TUP-1` `TPS-1` `TPS-2` `TDK-1` `TSK-1` `CR-1` `SOP_上游同步规范` `外部接入提示词包` `二次开发声明与合规清单`。

---

## 2. 提交记录（自研线，云端已推送）

```
b957d49 Merge origin/main: git-safe 更新集成（引擎侧）+ TelaDock 全家桶/统一标签页保留
943aa81 D7 统一入口到 Dock + TelaDock 源码入库
3eac297 D5 基线归零：9 受保护文件恢复官方原样，定制迁入 Dock 插件
92e2fff Add native GUI launcher exe for Tela Studio
6515c16 Re-sign integrity manifest for local customizations
428b92b Merge upstream Tela Studio v0.5.3 with local customizations
ff4210f release: Tela Studio v0.5.3 (upstream baseline)
```

> 历史版本线（v0.4.x 自研）见各版本 `docs/releases/` 归档；本目录为 v0.5.3-custom 首个归档。

---

## 3. 插件清单（归档时启用状态）

来源：`TelaDock/data/registry.json`（运行时数据，不入库；此处记录归档时点快照）。

- tep-server、tup-socket、asset-bridge、engine-link、update-git-safe、integrity-tools、plugin-manager、headless-engine、model-status —— 9 个插件目录均含 `plugin.json` + `server.py`（+ 部分含 `ui/`）。
- 全家桶：`tela-suite-v1.json`（profile: full）。

---

## 4. 验收记录

| 项 | 结果 |
|---|---|
| 引擎测试 `tests.test_updater` `tests.test_model_readiness` `tests.test_dock_unified_entry` | **36/36 OK**（含合入的 GitSafeUpdateTests 与 D7 统一入口 10 用例） |
| TelaDock 契约测试 `TelaDock/tests/` | 全绿（合并前验证；host.py 反代头改动已过契约） |
| i18n.test.cjs | 16 用例中 9 失败——**既有问题**（断言的 HTML/CSS 契约如 `--topbar-h: 54px` 在 HEAD / origin/main / base 任一 ref 的 index.html 中均不存在），与本次合并无关 |
| 语法门禁 | 全部改动 .py 过 `ast.parse`、.js 过 `node --check`、.json 过 `json.load` |
| D7 重定向环回归验证 | 引擎直连（无 Accept）200 不跳；浏览器导航 307 → Dock 单跳；Dock 反代 200 + 插件注入；exe 扫端口探测不误判 |
| 完整性清单 | `integrity_manifest.json` 取 ours 分支（与 ours 的 `integrity_guard.py` 公钥配套）；受保护 9 文件零改动 |
| 真机 E2E（前序轮次） | TEP 文生图 22.2s + 生视频 173.6s；参数编译器 2K→4mp→2560×1440 目检清晰 |

---

## 5. 已知遗留

1. `i18n.test.cjs` 9 个既有失败（见上），需单独排期对齐 HTML/CSS 契约断言。
2. 引擎侧 git-safe 与 Dock 插件 update-git-safe 双入口并存：引擎弹窗按钮走 `/api/update/git-safe`，Dock 插件走 `__dock/api/update-git-safe/apply`——两者共享 `update_last_result.json` 状态，行为一致但后续可收敛为单一入口。
3. `main` 与 `codex/local-custom-v0.4.13` 当前同指向 `b957d49`；后续按 `docs/SOP_上游同步规范_v1.md` 继续双分支同步。
