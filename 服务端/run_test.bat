@echo off

rem 运行MySQL连接测试脚本
python test_mysql.py > test_output.txt 2>&1

rem 显示输出文件内容
type test_output.txt

pause