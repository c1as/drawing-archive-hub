@echo off
chcp 936 >nul
title OCR 服务 - 一键安装（全离线）
cd /d "%~dp0"
echo ============================================
echo   OCR 服务一键安装（完全离线）
echo   基础服务 + PaddleOCR 真引擎 + 模型 均已随包内置
echo   全程不联网，目标机无需 Python
echo ============================================
echo.

set "PYEXE=%~dp0runtime\python\python.exe"
if not exist "%PYEXE%" goto NO_RUNTIME
if not exist "%~dp0wheels" goto NO_WHEELS

echo [1/2] 从内置 wheels 离线安装全部依赖（含 paddlepaddle / paddleocr）...
echo   依赖较多（约 340MB），首次安装约需 1-3 分钟，请耐心等待。
"%PYEXE%" -m pip install --no-index --find-links="%~dp0wheels" -r "%~dp0requirements-all.txt"
if errorlevel 1 goto FAIL

echo.
echo [2/2] 校验关键组件 ...
"%PYEXE%" -c "import fastapi, uvicorn, numpy, pypdfium2, paddle, paddleocr; print('  核心组件 OK: fastapi/uvicorn/numpy/pypdfium2/paddle/paddleocr 均已就绪')"
if errorlevel 1 goto FAIL

echo.
echo   模型已内置于 models\whl\，服务启动时会自动使用（零下载）。
echo   默认 OCR_ENGINE=stub；如需真引擎，在 启动服务.bat 中设为 paddle。
echo ============================================
echo   安装完成！接下来运行 一键自检.bat 验证。
echo ============================================
pause
exit /b 0

:NO_RUNTIME
echo [错误] 缺少内置运行时 runtime\python\python.exe，请确认解压完整。
pause
exit /b 1

:NO_WHEELS
echo [错误] 缺少内置依赖目录 wheels\，请确认解压完整。
pause
exit /b 1

:FAIL
echo [错误] 安装失败。请把本窗口内容反馈；常见原因是解压不完整。
pause
exit /b 1
