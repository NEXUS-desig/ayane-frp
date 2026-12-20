@echo off
chcp 936 >nul
title FRP 客户端管理器

cd /d "%~dp0"

echo ========================================
echo       FRP 客户端管理器
echo ========================================
echo.

:: 检查 Python 是否安装
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python！
    echo.
    echo 请先安装 Python 3.6 或更高版本
    echo 下载地址: https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

:: 检查 frpc_client_manager.py 是否存在
if not exist "frp_client_manager.py" (
    echo [错误] 找不到 frp_client_manager.py！
    echo.
    pause
    exit /b 1
)

:: 启动管理器
echo [信息] 正在启动客户端管理器...
echo.
python frp_client_manager.py

if errorlevel 1 (
    echo.
    echo [错误] 程序运行出错！
    echo.
    pause
)
