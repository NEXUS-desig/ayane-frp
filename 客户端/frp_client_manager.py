#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FRP 客户端管理器
一个简单易用的frp客户端管理工具
"""

import os
import sys
import subprocess
import json
import time
from pathlib import Path

class FRPClientManager:
    def __init__(self):
        self.base_dir = Path(__file__).parent
        self.config_dir = self.base_dir / "configs"
        self.config_dir.mkdir(exist_ok=True)
        self.frpc_path = self.base_dir / "frpc.exe"
        
    def list_configs(self):
        """列出所有配置文件"""
        configs = []
        for ext in ['.toml', '.ini', '.conf']:
            configs.extend(list(self.config_dir.glob(f"*{ext}")))
            configs.extend(list(self.base_dir.glob(f"*{ext}")))
        return configs
    
    def print_configs(self):
        """打印配置列表"""
        configs = self.list_configs()
        if not configs:
            print("\n❌ 未找到任何配置文件！")
            print("\n请将配置文件放入当前目录或 configs/ 文件夹中")
            return False
        
        print("\n📋 可用的配置文件：")
        print("-" * 60)
        for i, config in enumerate(configs, 1):
            print(f"  {i}. {config.name}")
        print("-" * 60)
        return True
    
    def start_frpc(self, config_path):
        """启动frpc"""
        if not self.frpc_path.exists():
            print(f"❌ 找不到 frpc.exe！")
            return False
        
        print(f"\n🚀 正在启动 frpc...")
        print(f"📄 使用配置: {config_path.name}")
        print("-" * 60)
        
        try:
            process = subprocess.Popen(
                [str(self.frpc_path), "-c", str(config_path)],
                cwd=str(self.base_dir)
            )
            
            print("\n✅ frpc 已启动！")
            print("💡 按 Ctrl+C 停止客户端")
            print("-" * 60)
            
            process.wait()
            return True
            
        except KeyboardInterrupt:
            print("\n\n⚠️  收到停止信号...")
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
            print("✅ frpc 已停止")
            return True
            
        except Exception as e:
            print(f"\n❌ 启动失败: {e}")
            return False
    
    def create_sample_config(self):
        """创建示例配置"""
        sample_toml = self.base_dir / "frpc.example.toml"
        sample_ini = self.base_dir / "frpc.example.ini"
        
        # TOML 格式示例
        toml_content = """# FRP 客户端配置示例 (TOML 格式)
# 将此文件重命名为 frpc.toml 并修改以下配置

serverAddr = "127.0.0.1"
serverPort = 7001

# 认证令牌（必须与服务端一致）
auth.token = "REPLACE_ME"

# SSH 隧道示例
[[proxies]]
name = "ssh"
type = "tcp"
localIP = "127.0.0.1"
localPort = 22
remotePort = 6000
transport.useEncryption = false
"""
        
        # INI 格式示例
        ini_content = """# FRP 客户端配置示例 (INI 格式)
# 将此文件重命名为 frpc.ini 并修改以下配置

[common]
server_addr = 127.0.0.1
server_port = 7001
token = REPLACE_ME
tls_enable = false

# SSH 隧道示例
[ssh]
type = tcp
local_ip = 127.0.0.1
local_port = 22
remote_port = 6000
use_encryption = false
"""
        
        sample_toml.write_text(toml_content, encoding='utf-8')
        sample_ini.write_text(ini_content, encoding='utf-8')
        
        print(f"\n✅ 已创建示例配置文件：")
        print(f"   - {sample_toml.name}")
        print(f"   - {sample_ini.name}")
        print("\n请根据需要修改配置后使用！")
    
    def show_menu(self):
        """显示主菜单"""
        print("\n" + "="*60)
        print("           🚀 FRP 客户端管理器")
        print("="*60)
        print("\n请选择操作：")
        print("  1. 启动 frpc 客户端")
        print("  2. 查看配置文件列表")
        print("  3. 创建示例配置文件")
        print("  4. 退出")
        print("-" * 60)
    
    def run(self):
        """运行管理器"""
        print("\n" + "="*60)
        print("           🚀 FRP 客户端管理器")
        print("="*60)
        
        # 如果只有一个配置文件，直接启动
        configs = self.list_configs()
        if len(configs) == 1:
            print(f"\n📄 找到配置文件: {configs[0].name}")
            confirm = input("\n是否直接启动？(Y/n): ").strip().lower()
            if confirm != 'n':
                self.start_frpc(configs[0])
                return
        
        while True:
            self.show_menu()
            choice = input("\n请输入选项 (1-4): ").strip()
            
            if choice == '1':
                if self.print_configs():
                    configs = self.list_configs()
                    try:
                        idx = int(input("\n请选择配置文件编号: ").strip()) - 1
                        if 0 <= idx < len(configs):
                            self.start_frpc(configs[idx])
                        else:
                            print("❌ 无效的编号！")
                    except ValueError:
                        print("❌ 请输入有效的数字！")
            
            elif choice == '2':
                self.print_configs()
            
            elif choice == '3':
                self.create_sample_config()
            
            elif choice == '4':
                print("\n👋 再见！")
                break
            
            else:
                print("❌ 无效的选项，请重新选择！")
            
            time.sleep(1)

def main():
    manager = FRPClientManager()
    try:
        manager.run()
    except KeyboardInterrupt:
        print("\n\n👋 再见！")
        sys.exit(0)

if __name__ == "__main__":
    main()
