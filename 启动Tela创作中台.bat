@echo off
cd /d "%~dp0"
title Tela Studio v0.3.4
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\bootstrap.ps1"
if errorlevel 1 (
    echo.
    pause
)
