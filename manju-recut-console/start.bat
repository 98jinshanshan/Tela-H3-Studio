@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if "%PYTHON%"=="" set "PYTHON=python"

echo [start] 依赖检查...
"%PYTHON%" launcher.py --check
if errorlevel 1 (
  echo [start] 依赖检查未通过：请修复上面的 FAIL 项后重试
  exit /b 1
)

if not exist logs mkdir logs

echo [start] 后台启动控制台...
start "manju-recut-console" /b "%PYTHON%" launcher.py --open-browser %*
echo [start] 地址 http://127.0.0.1:17920/  日志 logs\console.log
echo [stop] 停止：taskkill /IM python.exe /F（或结束标题为 manju-recut-console 的窗口）
