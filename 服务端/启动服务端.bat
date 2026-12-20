@echo off
chcp 936 >nul
echo ========================================
echo       FRP 服务端启动脚本
echo ========================================
echo.
echo 管理面板地址: http://localhost:7500
echo 用户名: admin
echo 密码: 123456
echo.
echo 按 Ctrl+C 停止服务
echo ========================================
echo.

frps.exe -c frps.toml

pause
