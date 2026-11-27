@echo off
chcp 936 >nul
title OCR 服务 - 环境诊断
cd /d "%~dp0"
echo ============================================
echo   OCR 服务环境诊断（请把本窗口内容发给技术支持）
echo ============================================
echo.
echo [1] 当前代码页（应显示 活动代码页: 936）:
chcp
echo.
echo [2] 脚本所在目录:
echo %~dp0
echo.
echo [3] 内置运行时检查:
if exist "%~dp0runtime\python\python.exe" (
  echo   [OK] 找到 runtime\python\python.exe
  "%~dp0runtime\python\python.exe" --version
) else (
  echo   [缺失] 没有 runtime\python\python.exe —— 请确认解压完整、没删 runtime 目录
)
echo.
echo [4] 离线依赖 wheels 数量（应为 20 左右）:
dir /b "%~dp0wheels\*.whl" 2>nul | find /c ".whl"
echo.
echo [5] pip 模块状态:
"%~dp0runtime\python\python.exe" -m pip --version 2>&1
echo.
echo [6] 端口 8811 是否被占用:
netstat -ano | findstr ":8811"
echo   （无输出=端口空闲，正常）
echo.
echo ============================================
echo 诊断完成。若上面任一项显示 [缺失] 或报错，请截图反馈。
pause
