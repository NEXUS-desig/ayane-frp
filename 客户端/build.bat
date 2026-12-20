@echo off

:: 检查是否有Visual Studio命令提示符
if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat" (
    :: 使用Visual Studio 2019
    call "%ProgramFiles(x86)%\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat"
    cl /EHsc /W4 FRPClient.cpp /link /out:FRP客户端.exe
) else if exist "%ProgramFiles(x86)%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" (
    :: 使用Visual Studio 2022
    call "%ProgramFiles(x86)%\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
    cl /EHsc /W4 FRPClient.cpp /link /out:FRP客户端.exe
) else (
    echo 未找到Visual Studio，请确保已安装Visual Studio 2019或2022
    pause
    exit /b 1
)

if %errorlevel% equ 0 (
    echo 编译成功！
    echo 正在运行客户端...
    start FRP客户端.exe
) else (
    echo 编译失败！
    pause
    exit /b 1
)
