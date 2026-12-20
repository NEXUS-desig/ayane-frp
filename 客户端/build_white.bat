@echo off
chcp 65001 >nul
title FRP Client White - 编译脚本

echo ============================================
echo    FRP Client White - 编译脚本
echo ============================================
echo.

echo [信息] 正在编译 FRP Client White...
echo [信息] 请确保已安装 Visual Studio 2019/2022 或 MinGW-w64

echo.

:: 检查是否安装了 Visual Studio
set "MSBUILD_PATH="

:: 尝试查找 VS2019/2022 的 MSBuild
for %%v in (2022 2019) do (
    for %%e in (Enterprise Professional Community) do (
        if exist "C:\Program Files\Microsoft Visual Studio\%%v\%%e\MSBuild\Current\Bin\MSBuild.exe" (
            set "MSBUILD_PATH=C:\Program Files\Microsoft Visual Studio\%%v\%%e\MSBuild\Current\Bin\MSBuild.exe"
            goto :found_msbuild
        )
    )
)

:: 检查 MinGW
where g++ >nul 2>&1
if %errorlevel% == 0 (
    echo [信息] 找到 MinGW 编译器
    goto :use_mingw
)

echo [错误] 未找到 Visual Studio 或 MinGW 编译器！
echo.
echo 请安装以下任一编译器：
echo  1. Visual Studio 2019/2022 (推荐)
echo     下载地址: https://visualstudio.microsoft.com/
echo  2. MinGW-w64
echo     下载地址: https://www.mingw-w64.org/
echo.
pause
exit /b 1

:found_msbuild
echo [信息] 找到 MSBuild: %MSBUILD_PATH%
echo.

:: 创建项目文件
echo [步骤 1/3] 创建 Visual Studio 项目文件...

:: 创建 .vcxproj 文件
(
echo ^<?xml version="1.0" encoding="utf-8"?^>
echo ^<Project DefaultTargets="Build" xmlns="http://schemas.microsoft.com/developer/msbuild/2003"^>
echo   ^<ItemGroup Label="ProjectConfigurations"^>
echo     ^<ProjectConfiguration Include="Release|x64"^>
echo       ^<Configuration^>Release^</Configuration^>
echo       ^<Platform^>x64^</Platform^>
echo     ^</ProjectConfiguration^>
echo   ^</ItemGroup^>
echo   ^<PropertyGroup Label="Globals"^>
echo     ^<VCProjectVersion^>16.0^</VCProjectVersion^>
echo     ^<ProjectGuid^>{12345678-1234-1234-1234-123456789013}^</ProjectGuid^>
echo     ^<RootNamespace^>FRPClientWhite^</RootNamespace^>
echo     ^<WindowsTargetPlatformVersion^>10.0^</WindowsTargetPlatformVersion^>
echo   ^</PropertyGroup^>
echo   ^<Import Project="$(VCTargetsPath)\Microsoft.Cpp.Default.props" /^>
echo   ^<PropertyGroup Condition="'$(Configuration)|$(Platform)'=='Release|x64'" Label="Configuration"^>
echo     ^<ConfigurationType^>Application^</ConfigurationType^>
echo     ^<UseDebugLibraries^>false^</UseDebugLibraries^>
echo     ^<PlatformToolset^>v143^</PlatformToolset^>
echo     ^<WholeProgramOptimization^>true^</WholeProgramOptimization^>
echo     ^<CharacterSet^>Unicode^</CharacterSet^>
echo   ^</PropertyGroup^>
echo   ^<Import Project="$(VCTargetsPath)\Microsoft.Cpp.props" /^>
echo   ^<ImportGroup Label="PropertySheets" Condition="'$(Configuration)|$(Platform)'=='Release|x64'"^>
echo     ^<Import Project="$(UserRootDir)\Microsoft.Cpp.$(Platform).user.props" Condition="exists('$(UserRootDir)\Microsoft.Cpp.$(Platform).user.props')" Label="LocalAppDataPlatform" /^>
echo   ^</ImportGroup^>
echo   ^<PropertyGroup Condition="'$(Configuration)|$(Platform)'=='Release|x64'"^>
echo     ^<LinkIncremental^>false^</LinkIncremental^>
echo   ^</PropertyGroup^>
echo   ^<ItemDefinitionGroup Condition="'$(Configuration)|$(Platform)'=='Release|x64'"^>
echo     ^<ClCompile^>
echo       ^<WarningLevel^>Level3^</WarningLevel^>
echo       ^<FunctionLevelLinking^>true^</FunctionLevelLinking^>
echo       ^<IntrinsicFunctions^>true^</IntrinsicFunctions^>
echo       ^<SDLCheck^>true^</SDLCheck^>
echo       ^<PreprocessorDefinitions^>NDEBUG;_WINDOWS;%(PreprocessorDefinitions)^</PreprocessorDefinitions^>
echo       ^<ConformanceMode^>true^</ConformanceMode^>
echo       ^<LanguageStandard^>stdcpp17^</LanguageStandard^>
echo     ^</ClCompile^>
echo     ^<Link^>
echo       ^<SubSystem^>Windows^</SubSystem^>
echo       ^<EnableCOMDATFolding^>true^</EnableCOMDATFolding^>
echo       ^<OptimizeReferences^>true^</OptimizeReferences^>
echo       ^<GenerateDebugInformation^>true^</GenerateDebugInformation^>
echo       ^<AdditionalDependencies^>comctl32.lib;shell32.lib;gdiplus.lib;dwmapi.lib;%(AdditionalDependencies)^</AdditionalDependencies^>
echo     ^</Link^>
echo   ^</ItemDefinitionGroup^>
echo   ^<ItemGroup^>
echo     ^<ClCompile Include="FRPClientWhite.cpp" /^>
echo   ^</ItemGroup^>
echo   ^<Import Project="$(VCTargetsPath)\Microsoft.Cpp.targets" /^>
echo ^</Project^>
) > FRPClientWhite.vcxproj

echo [步骤 2/3] 编译项目 (Release x64)...
echo.

"%MSBUILD_PATH%" FRPClientWhite.vcxproj /p:Configuration=Release /p:Platform=x64 /m

if %errorlevel% neq 0 (
    echo.
    echo [错误] 编译失败！
    pause
    exit /b 1
)

goto :copy_files

:use_mingw
echo [步骤 1/2] 使用 MinGW 编译...
echo.

g++ -std=c++17 -O2 -mwindows -static-libgcc -static-libstdc++ ^
    FRPClientWhite.cpp -o FRPClientWhite.exe ^
    -lcomctl32 -lshell32 -lgdiplus -ldwmapi -lgdi32 -luser32 -lkernel32

if %errorlevel% neq 0 (
    echo.
    echo [错误] 编译失败！
    pause
    exit /b 1
)

:copy_files
echo.
echo [步骤 3/3] 复制文件到输出目录...

:: 创建输出目录
if not exist "dist_white" mkdir "dist_white"

:: 复制可执行文件
if exist "x64\Release\FRPClientWhite.exe" (
    copy /Y "x64\Release\FRPClientWhite.exe" "dist_white\FRPClientWhite.exe" >nul
) else if exist "FRPClientWhite.exe" (
    copy /Y "FRPClientWhite.exe" "dist_white\FRPClientWhite.exe" >nul
)

:: 复制 frpc.exe
if exist "frpc.exe" (
    copy /Y "frpc.exe" "dist_white\frpc.exe" >nul
)

:: 复制示例配置
if exist "frpc.toml" (
    copy /Y "frpc.toml" "dist_white\frpc.toml" >nul
)

:: 创建 configs 目录
if not exist "dist_white\configs" mkdir "dist_white\configs"

echo.
echo ============================================
echo    编译成功！
echo ============================================
echo.
echo 输出文件位置: %CD%\dist_white\
echo.
echo 特色功能:
echo   - 纯白精致UI界面
echo   - 透明窗口效果
echo   - 立体感设计（阴影、圆角）
echo   - 系统托盘支持
echo   - 自动启动管理
echo   - 实时彩色日志显示
echo.
pause
