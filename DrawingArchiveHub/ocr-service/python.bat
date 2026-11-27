@echo off
chcp 936 >nul
rem ============================================================
rem  统一 Python 入口：优先用内置嵌入式运行时（目标机零 Python 依赖）
rem  查找顺序：内置 runtime\python\python.exe  >  系统 python
rem  两者都没有 -> 明确中文指引，不静默失败
rem  用法：call python.bat -m pip install ...
rem        call python.bat run.py
rem        call python.bat smoke_test.py
rem ============================================================

set "PYEXE=%~dp0runtime\python\python.exe"
if exist "%PYEXE%" (
  "%PYEXE%" %*
  exit /b %ERRORLEVEL%
)

where python >nul 2>nul
if not errorlevel 1 (
  python %*
  exit /b %ERRORLEVEL%
)

echo [错误] 未找到可用的 Python。
echo   本包应自带运行时：请确认 runtime\python\python.exe 存在（解压时勿删 runtime 目录）。
echo   若缺失，请在有 Python 的电脑上重新运行【下载运行时.bat】生成 runtime 目录后再拷贝过来。
exit /b 9009
