@echo off
chcp 936 >nul
setlocal enabledelayedexpansion

title FRP 客户端启动器

set retryCount=0
set maxRetries=5
set configFile=

echo ========================================
echo       FRP 客户端启动器
echo ========================================
echo.

:: 自动检测配置文件
echo [信息] 正在查找配置文件...
if exist "frpc.toml" (
    set configFile=frpc.toml
    echo [成功] 找到配置文件: frpc.toml (TOML 格式)
) else if exist "frpc.ini" (
    set configFile=frpc.ini
    echo [成功] 找到配置文件: frpc.ini (INI 格式)
) else (
    echo.
    echo [错误] 未找到配置文件！
    echo.
    echo 请将从 Web 面板下载的配置文件放到本目录下，
    echo 并重命名为 frpc.toml 或 frpc.ini
    echo.
    pause
    exit /b 1
)
echo.

:: 显示配置信息
echo [信息] 正在读取配置...
echo.

:retryLoop
if !retryCount! geq %maxRetries% (
    echo.
    echo [错误] 已尝试 %maxRetries% 次连接，均失败。
    echo [错误] 服务已停止，请检查：
    echo   1. 服务端是否已启动
    echo   2. 配置文件中的 serverAddr 是否正确
    echo   3. auth.token 是否与服务端一致
    echo   4. 网络连接是否正常
    echo.
    pause
    exit /b 1
)

if !retryCount! gtr 0 (
    echo.
    echo [提示] 第 !retryCount! 次重连 (共 %maxRetries% 次)...
    timeout /t 3 /nobreak >nul
)

echo [提示] 正在启动 FRP 客户端...
echo [提示] 使用配置文件: %configFile%
echo.
echo ========================================
echo.

:: 启动 frpc
frpc.exe -c "%configFile%"
set exitCode=%errorlevel%

if %exitCode% neq 0 (
    set /a retryCount+=1
    echo.
    echo ========================================
    echo [警告] 连接失败，错误码: %exitCode%
    goto retryLoop
)

echo.
echo ========================================
echo [提示] 服务已正常退出。
pause
