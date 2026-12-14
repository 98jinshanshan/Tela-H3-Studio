# 监控与告警（S8-03）

**判据**：可被机器检查的健康信号 + 阈值 + 告警通道 + 处置手册，四项齐备才算 pass。
阈值 **100%**，由 `tools/s8_audit.py` 核对（健康路由、5 个健康信号、契约用例、执行器、本文四章节）。

## 一、信号

| 信号 | 来源 | 意义 | 缺失时判定 |
|---|---|---|---|
| `ok` | `GET /api/health` | 控制台自身是否在应答 | 取不到即 CRITICAL |
| `service` / `version` | 同上 | 身份与版本，防止探到别的服务 | 不等于 `manju-recut-console` 即 CRITICAL |
| `deps.tela.mode` | 同上 | `live` = Tela 队列可用；`degrade` = 依赖不可用但控制台自洽 | `degrade` 记 WARN |
| `tela_process.alive` / `reachable` | 同上 | 外部 tela 子进程存活 / 队列可达（两者独立，可「活着但不可达」） | 仅记录，不单独告警 |
| 端口与进程 | `logs/console.pid` + TCP 探活 | 后台常驻是否还活着 | 探不通即 CRITICAL |

## 二、阈值

| 条件 | 级别 | 说明 |
|---|---|---|
| 健康接口 TCP 拒连 / 超时（默认 3s） | CRITICAL | 服务已不可用，立即处置 |
| HTTP 非 200，或响应不是合法 JSON | CRITICAL | 隧道反代或进程异常 |
| `ok != true`，或缺 `service` / `version` / `deps` / `tela_process` | CRITICAL | 健康契约被破坏（回归） |
| `deps.tela.mode == "degrade"` | WARN | 设计上的可降级态：控制台只读页面仍可用，不算故障 |
| `deps.tela.mode` 连续 3 次探测为 `degrade` | WARN 升级为人工关注 | 说明 Tela 长时间不在，需确认是不是预期 |
| `tela_process.alive == true` 且 `reachable == false` | WARN | 进程在但队列不可达：可能正在启动或端口不对 |

判定只用确定性比较（字段存在性 + 取值枚举），不做概率判断。

## 三、告警

执行器：`tools/watchdog.py`（零第三方依赖，单次探测，适合 cron / systemd timer）。

| 结果 | 退出码 | 输出 |
|---|---|---|
| 健康 | `0` | 一行 `OK` 摘要 |
| 依赖降级 | `3` | `WARN` + 降级原因（含 Tela 地址与错误） |
| 不可用 / 契约破坏 | `1` | `CRITICAL` + 具体缺失项 |
| 参数错误 | `2` | 用法提示 |

告警通道：

1. **退出码**——交给 cron / systemd 的 `OnFailure` / 监控平台采集，最通用；
2. **stderr**——一行 JSON，便于日志平台抓取；
3. **Webhook**（可选）——设置 `RECUT_ALERT_WEBHOOK` 或 `--webhook`，非 OK 时 POST 一次 JSON：
   `{"level": "critical|warning", "url": ..., "reasons": [...], "health": {...}}`。

```bash
# 单次探测
python3 tools/watchdog.py --url http://127.0.0.1:17920

# cron：每分钟探一次，非 0 退出码由 cron 发信
* * * * * cd /path/to/manju-recut-console && python3 tools/watchdog.py >> logs/watchdog.log 2>&1

# systemd timer 形态
#   [Timer] OnUnitActiveSec=60s
#   [Service] ExecStart=/usr/bin/python3 tools/watchdog.py --webhook https://example/hook
```

## 四、处置

| 现象 | 处置 |
|---|---|
| CRITICAL：端口不通 | 看 `logs/console.boot.log` 尾部；`./start.sh` 重启；仍失败则 `python3 launcher.py --check` 逐项查（Python ≥3.10 / 端口 / data 可写） |
| CRITICAL：健康契约缺字段 | 视为回归，`git log -p console_server.py` 定位，跑 `python3 -m unittest discover -s tests` 复现后再改 |
| WARN：`mode=degrade` | 正常降级，不需要重启；确认 `config.json` 的 `tela.base_url` 端口（Tela 从 17860 起取第一个空闲端口，可能是 17861） |
| WARN：pid 存活但队列不可达 | `GET /api/tela/process` 看 `log_tail`；必要时 `POST /api/tela/stop` 再 `launch` |
| 告警通道本身失效 | 以退出码为准（通道可选、退出码必有），排查 webhook 地址与网络 |

## 五、边界（如实说明）

- 本控制台是**本地单机**工具，没有集中式指标存储，也不做趋势/容量分析；
- `degrade` 是设计特性而非故障，因此默认只到 WARN，避免把「没装 Tela」误报成线上事故；
- 告警只覆盖「控制台可用性 + Tela 依赖状态」，不覆盖 tela 引擎出片质量（引擎不在本仓库）。
