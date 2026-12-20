@echo off
chcp 65001 >nul
title FRP Client White - 启动脚本

echo ============================================
echo    FRP Client White - 启动脚本
echo ============================================
echo.

:: 检查Python
where python >nul 2>&1
if %errorlevel% == 0 (
    echo [信息] 找到 Python 解释器
    goto :run
)

echo [错误] 未找到 Python 解释器！
echo.
echo 请安装 Python 3.6 或更高版本：
echo   下载地址: https://www.python.org/downloads/
echo.
pause
exit /b 1

:run
echo [信息] 启动 FRP Client White...
echo [信息] 正在加载图形界面...
echo.

:: 启动Python客户端
python FRPClientWhite.py

echo.
echo [信息] FRP Client White 已退出
pause
