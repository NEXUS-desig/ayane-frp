@echo off
chcp 936 >nul
title Cloud FRP Panel
cd /d "%~dp0"

echo ================================================
echo        Cloud FRP - Web Panel
echo ================================================
echo   URL:  http://localhost:3592
echo   Admin: admin (初始密码见启动日志或 .env ADMIN_DEFAULT_PASSWORD)
echo   Ctrl+C to stop
echo ================================================
echo.

python server.py
pause
