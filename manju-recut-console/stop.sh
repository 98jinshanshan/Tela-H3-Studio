#!/usr/bin/env bash
# 停止后台实例（只停本目录 logs/console.pid 记录的进程）。
set -uo pipefail
cd "$(dirname "$0")"

if [ ! -f logs/console.pid ]; then
  echo "[stop] 没有 logs/console.pid，可能未启动"
  exit 0
fi

PID="$(cat logs/console.pid)"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID" && echo "[stop] 已发送 SIGTERM 给 pid=$PID"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 "$PID" 2>/dev/null || break
    sleep 0.3
  done
  kill -0 "$PID" 2>/dev/null && kill -9 "$PID" && echo "[stop] 已 SIGKILL"
else
  echo "[stop] pid=$PID 不在运行"
fi
rm -f logs/console.pid
