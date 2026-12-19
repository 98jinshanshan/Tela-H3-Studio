# SOP · 上游同步规范 v1

> 适用仓库：自有 `origin`（`98jinshanshan/Tela-H3-Studio`），上游 `upstream`（`panxxpan/Tela-H3-Studio`，只读）。
> 分支模型：方案 B（上游镜像分支 + 插件主分支）。remote URL 保持不变。
> 配套脚本：`TelaDock/scripts/check_sync_boundaries.py`（只读边界校验）。

---

## 1. 分支结构与职责

| 分支 | 当前指向 | 跟踪 | 职责 | 允许改动 |
|---|---|---|---|---|
| `upstream-mirror` | `ff4210f` (v0.5.3) | `upstream/main` | 只读镜像，记录每个同步点 | **禁止任何本地提交** |
| `main` | `92e2fff` | `origin/main` | 插件主分支：核心镜像 + 插件开发区 | 插件区自由改；受保护文件需重签 |
| `codex/local-custom-v0.4.13` | `92e2fff` | `origin/codex/...` | 原工作分支，保留作回退 | 不再新增改动 |

数据流严格单向：`upstream/main → upstream-mirror → main → 插件/Skill 打包`。**禁止反向推送到 upstream。**

## 2. 同步前置检查（必做）

```bash
py -3.11 TelaDock/scripts/check_sync_boundaries.py
```

三项阻断：受保护文件有未提交改动、私钥被 git 跟踪、完整性校验失败。任一出现先修复再同步。

## 3. 标准同步流程

假设 upstream 发布了新版本 `vX.Y.Z`：

```bash
# ---- 步骤 1：拉取上游到镜像（用镜像地址，直连可能 schannel 失败）----
git fetch https://gh-proxy.com/https://github.com/panxxpan/Tela-H3-Studio.git \
    main:refs/heads/upstream-mirror

# ---- 步骤 2：核对新版本内容 ----
git log --oneline upstream-mirror -5
git diff --stat upstream-mirror~1 upstream-mirror   # 看改了哪些文件
git tag upstream-vX.Y.Z upstream-mirror             # 记录同步点

# ---- 步骤 3：切换到插件主分支，合并镜像 ----
git checkout main
py -3.11 TelaDock/scripts/check_sync_boundaries.py           # 再校验一次
git merge --no-ff upstream-mirror -m "merge upstream vX.Y.Z into plugin main"

# ---- 步骤 4：处理冲突（见第 4 节）----
# 冲突时：保留本地定制；受保护文件改动后必须重签
python tools/sign_integrity.py

# ---- 步骤 5：回归验证 ----
py -3.11 -m pytest tests/ -q
py -3.11 TelaDock/scripts/check_sync_boundaries.py
curl http://127.0.0.1:17860/api/status | grep version  # 启动后确认版本

# ---- 步骤 6：推送（网络可用时）----
git push origin main
git push origin upstream-mirror:refs/heads/upstream-mirror
```

## 4. 冲突处理规则

1. **插件开发区**（`TelaDock/`、`plugins/`、`tools/launcher/`、`TelaDock/docs/T*`、`TelaDock/docs/SOP*`、`scripts/`）：上游没有这些路径，不会产生冲突；若撞名，判定为边界错误，人工处理。
2. **受保护文件**（9 个）：用 `git merge-file` 三方合并；CRLF/LF 差异已由 updater 的 `_to_lf`/`_match_eol` 处理。冲突时**保留本地版本**，另存上游副本人工审阅。
3. **重签强制**：只要合并后受保护文件相对原版有变化，必须执行 `python tools/sign_integrity.py` 重签 `integrity_manifest.json`，否则启动会触发"正版完整性校验未通过"。
4. **JSON 配置**（locale 字典等）：用 `_three_way_merge_json` 按 key 合并，避免整文件冲突。

## 5. 推送通道说明（当前环境限制）

- **直连 GitHub**：`schannel: server closed abruptly` / `CONNECT tunnel failed 502`，不可用。
- **gh-proxy / ghfast.top**：pull/fetch 正常，但 push 被**静默丢弃**（返回 0 但远端无分支），是只读镜像行为，不可用于推送。
- **结论**：本环境只能完成本地分支建立；`git push origin main` 需在能直连 GitHub 的网络环境执行。禁止把"返回 0"当作推送成功——必须用 `git ls-remote origin refs/heads/main` 复核。

## 6. 回退

- 插件主分支出问题：`git checkout codex/local-custom-v0.4.13`（原工作分支完整保留）。
- 合并出错未推送：`git reset --hard ORIG_HEAD`（仅在确认本地无未提交成果时）。
- 完整性校验失败但文件无误：`python tools/sign_integrity.py` 重签后重启验证。

## 7. 同步后验收清单

- [ ] `TelaDock/scripts/check_sync_boundaries.py` 三项全 OK；
- [ ] `git diff --name-only HEAD -- <9 个受保护文件>` 为空或已重签；
- [ ] `git ls-remote origin refs/heads/main` 确认推送真实生效（不能只看 push 退出码）；
- [ ] Tela 启动后 `/api/status` 版本为同步目标版本；
- [ ] Skill 的 `tela doctor` 能连上 Dock 并列出 profile。

## 8. 与 Skill 分发的关系

仓库只负责"生产与分发插件/Skill"；运行时数据流（Agent → Skill → Dock → 引擎 → 产物）不经过 git 仓库。因此同步只影响**能力版本**，不影响已分发 Skill 的运行。`bundle.json` 锁定插件与 Tela 版本的兼容矩阵（见 TDK-1/TSK-1）。
