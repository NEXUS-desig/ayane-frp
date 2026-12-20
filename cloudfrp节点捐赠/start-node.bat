@echo off
chcp 65001 >nul
title 绫音FRP Donated Node
cd /d "%~dp0"

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY ( where python >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo [ERROR] 未找到 Python，请先安装 Python 3.8+：https://python.org
  pause & exit /b 1
)

%PY% -c "import requests, psutil" >nul 2>&1
if errorlevel 1 (
  echo [..] 安装依赖 requests psutil ...
  %PY% -m pip install --quiet requests psutil
)

if "%~1"=="" (
  echo 用法：start-node.bat --host 你的公网IP --panel http://面板地址:3592 [--port 7000] [--name hz01]
  pause & exit /b 1
)

%PY% node_client.py %*
pause
