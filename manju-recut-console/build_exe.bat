@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem ===========================================================================
rem  Windows 本地兜底构建：产出 dist\ManjuRecut\ManjuRecut.exe 与
rem  dist\ManjuRecut-windows-x64.zip（onedir 便携包，解压即用）。
rem  等价于 .github/workflows/build-windows-exe.yml 的本机版本。
rem  需要：Python 3.10+（推荐 3.12）、能访问 PyPI 与 sfx-kit 的静态资源地址。
rem ===========================================================================

if "%PYTHON%"=="" set "PYTHON=python"
set "VENV=.venv-build"
set "DIST=dist"
set "NAME=ManjuRecut"

echo [1/6] 检查 Python...
"%PYTHON%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo [x] 需要 Python 3.10+；请安装后重试，或用 set PYTHON=C:\path\python.exe 指定。
  exit /b 1
)

echo [2/6] 准备构建虚拟环境 %VENV% ...
if not exist "%VENV%\Scripts\python.exe" (
  "%PYTHON%" -m venv "%VENV%"
  if errorlevel 1 (
    echo [x] venv 创建失败。
    exit /b 1
  )
)
call "%VENV%\Scripts\activate.bat"
python -m pip install --upgrade pip
if errorlevel 1 goto :fail
python -m pip install -r requirements-desktop.txt "pyinstaller==6.11.1"
if errorlevel 1 goto :fail

echo [3/6] 拉取 sfx-kit 素材（320 个 WAV，gitignored，不入库）...
python tools\fetch_sfx_kit.py --dest assets\sfx_kit
if errorlevel 1 goto :fail
python tools\fetch_sfx_kit.py --dest assets\sfx_kit --check
if errorlevel 1 goto :fail

echo [4/6] PyInstaller 打包（onedir / windowed）...
python -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name %NAME% ^
  --distpath %DIST% --workpath build --specpath build ^
  --hidden-import desktop.app ^
  --hidden-import desktop.single_instance ^
  --hidden-import desktop.lifecycle ^
  --hidden-import desktop.webview2 ^
  --hidden-import desktop.window_state ^
  --hidden-import webview.platforms.edgechromium ^
  --hidden-import webview.platforms.winforms ^
  --hidden-import clr ^
  --collect-submodules webview ^
  --collect-data webview ^
  --add-data "web;web" ^
  --add-data "data;data" ^
  --add-data "config.json;." ^
  --add-data "assets/sfx_kit;assets/sfx_kit" ^
  --add-data "docs/sfx_kit;docs/sfx_kit" ^
  desktop_entry.py
if errorlevel 1 goto :fail

echo [5/6] 自检与 --check...
if not exist "%DIST%\%NAME%\%NAME%.exe" (
  echo [x] 缺少 %DIST%\%NAME%\%NAME%.exe
  goto :fail
)
set /a WAVCOUNT=0
for %%f in ("%DIST%\%NAME%\_internal\assets\sfx_kit\*.wav") do set /a WAVCOUNT+=1
echo     wav_count=!WAVCOUNT!
if not "!WAVCOUNT!"=="320" (
  echo [x] WAV 数量不是 320：!WAVCOUNT!
  goto :fail
)
if not exist "%DIST%\%NAME%\_internal\docs\sfx_kit\sounds.index.json" (
  echo [x] 缺少 sounds.index.json
  goto :fail
)
"%DIST%\%NAME%\%NAME%.exe" --check
echo     check_exit=%errorlevel%（明细见 %DIST%\%NAME%\logs\check.txt）

echo [6/6] 压缩便携包...
if exist "%DIST%\%NAME%-windows-x64.zip" del /q "%DIST%\%NAME%-windows-x64.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%DIST%\%NAME%\*' -DestinationPath '%DIST%\%NAME%-windows-x64.zip' -CompressionLevel Optimal -Force"
if errorlevel 1 goto :fail

echo.
echo [ok] 完成：
echo      %CD%\%DIST%\%NAME%\%NAME%.exe
echo      %CD%\%DIST%\%NAME%-windows-x64.zip
echo      目标机若提示缺 WebView2 运行时，按窗口提示装一次系统组件即可。
exit /b 0

:fail
echo.
echo [x] 构建失败，退出码 %errorlevel%。上面最后一段就是失败步骤。
exit /b 1
