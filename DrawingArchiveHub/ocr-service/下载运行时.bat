@echo off
chcp 936 >nul
title 生成内置 Python 运行时（在有网的构建机上执行一次）
cd /d "%~dp0"

echo ============================================================
echo   生成内置 Python 运行时（python-embed 绿色版）
echo   本脚本只需在【有网络、且已装 Python 的电脑】上运行一次。
echo   生成的 runtime 目录可随整包拷贝到无 Python 的目标机。
echo ============================================================
echo.

rem 版本：Python 3.11.9 embed amd64（与开发一致；如需 32 位改 _amd64_ 为 _win32）
set "PYVER=3.11.9"
set "PYFILE=python-3.11.9-embed-amd64.zip"
set "PYURL=https://www.python.org/ftp/python/3.11.9/%PYFILE%"
set "RUNTIME=runtime\python"

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 本脚本需要一台已装 Python 的构建机来下载并解包运行时。
  echo        请在开发机上运行本脚本，生成 runtime 后再拷贝到目标机。
  pause & exit /b 1
)

if exist "%RUNTIME%\python.exe" (
  echo [提示] 内置运行时已存在：%RUNTIME%\python.exe，无需重复下载。
  pause & exit /b 0
)

echo [1/4] 下载 python-embed 绿色运行时...
if not exist runtime mkdir runtime
if not exist "%TEMP%\%PYFILE%" (
  python -c "import urllib.request;print('  下载中: %PYURL%');urllib.request.urlretrieve('%PYURL%', r'%TEMP%\%PYFILE%')"
  if errorlevel 1 ( echo [错误] 下载失败，请检查网络后重试 & pause & exit /b 1 )
)

echo [2/4] 解包到 %RUNTIME% ...
python -c "import zipfile;zipfile.ZipFile(r'%TEMP%\%PYFILE%').extractall(r'%RUNTIME%')"
if errorlevel 1 ( echo [错误] 解包失败 & pause & exit /b 1 )

echo [3/4] 启用 site-packages 与 pip（python-embed 默认禁用）...
for %%f in (%RUNTIME%\python*._pth) do (
  python -c "p=r'%%f';s=open(p,encoding='utf-8').read().replace('#import site','import site');open(p,'w',encoding='utf-8').write(s)"
)
python -c "import urllib.request;urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', r'%TEMP%\get-pip.py')" >nul 2>nul
"%RUNTIME%\python.exe" "%TEMP%\get-pip.py" --no-warn-script-location
if errorlevel 1 echo [警告] pip 引导失败，可手动运行：runtime\python\python.exe 路径\get-pip.py

echo [4/4] 验证内置运行时...
"%RUNTIME%\python.exe" --version
if errorlevel 1 ( echo [错误] 内置运行时不可用 & pause & exit /b 1 )

echo.
echo [完成] 内置运行时已生成：%RUNTIME%\python.exe
echo         现在可运行【一键安装.bat】安装依赖，之后整包拷到无 Python 的电脑即可使用。
pause
