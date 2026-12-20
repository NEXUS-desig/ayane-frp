@echo off
chcp 936 >nul
setlocal enabledelayedexpansion

set retryCount=0
set maxRetries=3

echo ========================================
echo       FRP 客户端启动脚本
echo ========================================
echo.
echo 已配置的端口映射:
echo   - SSH (本地22端口) -^> 服务端6000端口
echo.
echo ========================================
echo.

:retryLoop
if !retryCount! geq %maxRetries% (
    echo.
    echo [错误] 已尝试 %maxRetries% 次连接，均失败。
    echo [错误] 服务已停止，请检查服务端是否启动。
    echo.
    pause
    exit /b 1
)

if !retryCount! gtr 0 (
    echo.
    echo [提示] 第 !retryCount! 次重连...
    timeout /t 3 /nobreak >nul
)

echo [提示] 正在连接服务端...
echo.

frpc.exe -c frpc.toml
set exitCode=%errorlevel%

if %exitCode% neq 0 (
    set /a retryCount+=1
    echo.
    echo [警告] 连接失败，错误码: %exitCode%
    goto retryLoop
)

echo.
echo [提示] 服务已正常退出。
pause
