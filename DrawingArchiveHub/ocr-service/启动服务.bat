@echo off
chcp 936 >nul
title OCR 服务 - 运行中（关闭窗口即停止）
cd /d "%~dp0"

echo 正在启动 OCR 服务，监听 http://127.0.0.1:8811 ...
echo 按 Ctrl+C 停止服务。
echo.
call python.bat run.py
if errorlevel 9009 (
  echo [错误] 未找到 Python 运行时，请先运行【下载运行时.bat】或在有 Python 的电脑生成 runtime 目录。
)
pause
