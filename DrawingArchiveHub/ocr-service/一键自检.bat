@echo off
chcp 936 >nul
title OCR 服务 - 一键自检
cd /d "%~dp0"

echo ============================================
echo   OCR 服务一键自检
echo ============================================
echo.

echo [1/2] 运行契约冒烟测试（健康检查 / 识别 / 边界）...
call python.bat smoke_test.py
if errorlevel 1 ( echo [结果] 自检未通过 & pause & exit /b 1 )

echo.
echo [2/2] 检查端口 8811 是否被占用...
netstat -ano | findstr ":8811" >nul
if not errorlevel 1 (
  echo [提示] 端口 8811 已被占用（可能服务正在运行），属正常现象。
) else (
  echo [提示] 端口 8811 空闲，可运行【启动服务.bat】。
)

echo.
echo [结果] 全部正常，OCR 服务模块自检通过。
pause
