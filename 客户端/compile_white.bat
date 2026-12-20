@echo off
chcp 65001 >nul
title FRP Client White - 快速编译

echo ============================================
echo    FRP Client White - 快速编译
echo ============================================
echo.

:: 检查 MinGW
where g++ >nul 2>&1
if %errorlevel% == 0 (
    echo [信息] 找到 MinGW 编译器
    goto :compile
)

echo [错误] 未找到 MinGW 编译器！
echo.
echo 请安装 MinGW-w64：
echo   下载地址: https://www.mingw-w64.org/
echo   安装时选择 x86_64 架构
echo.
echo 或使用 Visual Studio 直接编译 FRPClientWhite.cpp
echo.
pause
exit /b 1

:compile
echo [步骤 1/2] 编译 FRP Client White...
echo.

g++ -std=c++17 -O2 -mwindows -static-libgcc -static-libstdc++ ^
    FRPClientWhite.cpp -o FRPClientWhite.exe ^
    -lcomctl32 -lshell32 -lgdiplus -ldwmapi -lgdi32 -luser32 -lkernel32

if %errorlevel% neq 0 (
    echo.
    echo [错误] 编译失败！
    echo 请检查 MinGW 是否正确安装
    pause
    exit /b 1
)

echo [步骤 2/2] 复制文件...

:: 创建输出目录
if not exist "dist_white" mkdir "dist_white"

:: 复制可执行文件
copy /Y "FRPClientWhite.exe" "dist_white\FRPClientWhite.exe" >nul

:: 复制 frpc.exe
if exist "frpc.exe" (
    copy /Y "frpc.exe" "dist_white\frpc.exe" >nul
)

:: 创建 configs 目录
if not exist "dist_white\configs" mkdir "dist_white\configs"

echo.
echo ============================================
echo    编译成功！
echo ============================================
echo.
echo 输出文件位置: %CD%\dist_white\FRPClientWhite.exe
echo.
echo 特色功能:
echo   - 纯白精致UI界面
echo   - 透明窗口效果
echo   - 立体感设计（阴影、圆角）
echo   - 系统托盘支持
echo   - 自动启动管理
echo   - 实时彩色日志显示
echo.
echo 使用方法:
echo   1. 运行 dist_white\FRPClientWhite.exe
echo   2. 选择配置文件
echo   3. 点击启动服务
echo.
pause
