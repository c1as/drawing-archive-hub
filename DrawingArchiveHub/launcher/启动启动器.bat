@echo off
title 图纸识别归档中枢 - 启动器
chcp 936 >nul
set "EXE=%~dp0图纸识别归档中枢启动器.exe"
if exist "%EXE%" (
  start "" "%EXE%"
  exit /b 0
)
set "PY=C:/Users/ccccc/AppData/Local/Programs/Python/Python312/pythonw.exe"
if not exist "%PY%" set "PY=pythonw"
start "" "%PY%" "%~dp0launcher.py"
