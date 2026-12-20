@echo off

echo 正在编译 FRP 客户端...

:: 检查是否有 g++
g++ --version > nul 2>&1
if %errorlevel% equ 0 (
    g++ -std=c++11 -Wall FRPClient.cpp -o FRP客户端.exe -lcomctl32 -lshell32
    if %errorlevel% equ 0 (
        echo 编译成功！
        echo 正在运行客户端...
        start FRP客户端.exe
    ) else (
        echo 编译失败！
        pause
        exit /b 1
    )
) else (
    echo 未找到 g++，请确保已安装 MinGW 或其他 C++ 编译器
    pause
    exit /b 1
)
