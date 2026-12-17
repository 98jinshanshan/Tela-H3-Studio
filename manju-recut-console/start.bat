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

echo [start] 启动原生窗口（需要 pywebview：pip install -r requirements-desktop.txt）...
start "manju-recut-console" "%PYTHON%" launcher.py %*
echo [start] 调试入口：launcher.py --browser（系统浏览器）/ --no-window（只跑服务，不开浏览器）
echo [stop] 关闭窗口即退出；日志 logs\console.log
