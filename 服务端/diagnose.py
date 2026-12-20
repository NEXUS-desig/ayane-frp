#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FRP节点诊断工具
"""
import os
import sys
import socket
import subprocess

def check_python():
    """检查Python版本"""
    print("[1/6] 检查Python环境...")
    print(f"  Python版本: {sys.version}")
    if sys.version_info < (3, 7):
        print("  ❌ Python版本过低，需要3.7或更高")
        return False
    print("  ✓ Python环境正常")
    return True

def check_node_client():
    """检查node_client.py是否存在"""
    print("\n[2/6] 检查node_client.py...")
    if os.path.exists("node_client.py"):
        print("  ✓ node_client.py存在")
        return True
    else:
        print("  ❌ node_client.py不存在")
        return False

def check_frps():
    """检查frps可执行文件"""
    print("\n[3/6] 检查frps可执行文件...")
    frps_paths = [
        'frps.exe',
        '../frps.exe',
        'frps',
        '../frps',
        'chmlfrp/frps.exe'
    ]
    found = False
    for path in frps_paths:
        if os.path.exists(path):
            print(f"  ✓ 找到frps: {path}")
            found = True
            break
    if not found:
        print("  ❌ 未找到frps可执行文件")
        print("  请从 https://github.com/fatedier/frp/releases 下载")
    return found

def check_local_port(port):
    """检查本地端口是否被占用"""
    print(f"\n[4/6] 检查端口 {port} ...")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        result = sock.connect_ex(('127.0.0.1', port))
        if result == 0:
            print(f"  ⚠  端口 {port} 已被占用")
            return False
        else:
            print(f"  ✓ 端口 {port} 可用")
            return True
    finally:
        sock.close()

def check_network_connection(host, port):
    """检查网络连接"""
    print(f"\n[5/6] 检查网络连接到 {host}:{port} ...")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5)
        result = sock.connect_ex((host, port))
        sock.close()
        if result == 0:
            print(f"  ✓ 可以连接到 {host}:{port}")
            return True
        else:
            print(f"  ❌ 无法连接到 {host}:{port}")
            return False
    except Exception as e:
        print(f"  ❌ 连接测试失败: {e}")
        return False

def check_firewall():
    """简单的防火墙检查"""
    print("\n[6/6] 检查防火墙提示...")
    print("  ⚠  请确保防火墙允许以下连接：")
    print("    - 入站端口：10001 (FRP服务)")
    print("    - 出站连接：到面板的HTTP/HTTPS")
    print("  ✓ 提示已显示")

def main():
    print("=" * 60)
    print("  FRP节点诊断工具")
    print("=" * 60)
    
    all_passed = True
    all_passed &= check_python()
    all_passed &= check_node_client()
    all_passed &= check_frps()
    all_passed &= check_local_port(10001)
    all_passed &= check_network_connection("121.238.30.178", 3586)
    check_firewall()
    
    print("\n" + "=" * 60)
    if all_passed:
        print("  ✓ 所有基本检查通过！")
        print("  现在可以启动节点了。")
    else:
        print("  ❌ 有检查失败，请修复后再试。")
    print("=" * 60)
    
    print("\n按任意键退出...")
    input()

if __name__ == '__main__':
    main()