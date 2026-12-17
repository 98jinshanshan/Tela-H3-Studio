#!/usr/bin/env bash
# 一键后台启动（Linux / macOS）。前台调试用：python3 launcher.py
# 本脚本固定走 --no-window（纯 HTTP 常驻）；要原生窗口请前台执行 python3 launcher.py。
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
mkdir -p logs

if ! "$PY" launcher.py --check; then
  echo "[start] 依赖检查未通过：请修复上面 FAIL 项后重试"
  exit 1
fi

if [ -f logs/console.pid ] && kill -0 "$(cat logs/console.pid)" 2>/dev/null; then
  echo "[start] 已在运行 pid=$(cat logs/console.pid) → http://127.0.0.1:17920/"
  exit 0
fi

setsid nohup "$PY" launcher.py --no-window "$@" >> logs/console.boot.log 2>&1 &
echo $! > logs/console.pid
sleep 1.5

if kill -0 "$(cat logs/console.pid)" 2>/dev/null; then
  echo "[start] pid=$(cat logs/console.pid) 日志 logs/console.log（启动输出 logs/console.boot.log）"
  echo "[start] 打开 http://127.0.0.1:17920/"
else
  echo "[start] 启动失败，最后 20 行日志："
  tail -n 20 logs/console.boot.log || true
  exit 1
fi
