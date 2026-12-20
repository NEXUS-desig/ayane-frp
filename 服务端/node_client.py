#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FRP节点捐赠客户端
用于在其他服务器上运行FRP服务端并捐赠给面板使用
"""

import os
import sys
import time
import json
import argparse
import subprocess
import requests
import psutil
import platform

class FRPNodeClient:
    def __init__(self, name, host, port, token, panel_url, interval=30):
        self.name = name
        self.host = host
        self.port = port
        self.auth_token = token
        self.panel_url = panel_url.rstrip('/')
        self.interval = interval
        self.frps_process = None
        self.node_id = None
        self.last_stats = {
            'cpu_usage': 0,
            'memory_usage': 0,
            'upload_speed': 0,
            'download_speed': 0,
            'total_upload': 0,
            'total_download': 0,
            'client_count': 0
        }
    
    @staticmethod
    def get_ip_info(ip):
        """获取IP地理位置和运营商信息"""
        try:
            response = requests.get(f'http://ip-api.com/json/{ip}?lang=zh-CN', timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get('status') == 'success':
                    region = data.get('regionName', '')
                    city = data.get('city', '')
                    isp = data.get('isp', '')
                    return region, city, isp
        except Exception as e:
            print(f"获取IP信息失败: {e}")
        return None, None, None
    
    @staticmethod
    def generate_node_name(ip):
        """根据IP自动生成节点名称"""
        region, city, isp = FRPNodeClient.get_ip_info(ip)
        if region and city:
            if region == city:
                base_name = f"{city}"
            else:
                base_name = f"{region}{city}"
        elif region:
            base_name = f"{region}"
        elif city:
            base_name = f"{city}"
        else:
            import socket
            hostname = socket.gethostname()
            base_name = f"{hostname}"
        
        if isp:
            base_name = f"{base_name} {isp}"
        
        return base_name
    
    @staticmethod
    def generate_unique_token():
        """生成唯一的节点token"""
        import uuid
        return str(uuid.uuid4()).replace('-', '')[:16]
    
    def get_frps_path(self):
        """获取FRP服务端可执行文件路径"""
        # 检查当前目录
        if os.path.exists('frps.exe'):
            return 'frps.exe'
        elif os.path.exists('frps'):
            return './frps'
        
        # 检查上级目录
        parent_dir = os.path.dirname(os.getcwd())
        if os.path.exists(os.path.join(parent_dir, 'frps.exe')):
            return os.path.join(parent_dir, 'frps.exe')
        elif os.path.exists(os.path.join(parent_dir, 'frps')):
            return os.path.join(parent_dir, 'frps')
        
        # 检查chmlfrp目录
        chmlfrp_dir = os.path.join(os.getcwd(), 'chmlfrp')
        if os.path.exists(chmlfrp_dir):
            if os.path.exists(os.path.join(chmlfrp_dir, 'frps.exe')):
                return os.path.join(chmlfrp_dir, 'frps.exe')
            elif os.path.exists(os.path.join(chmlfrp_dir, 'frps')):
                return os.path.join(chmlfrp_dir, 'frps')
        
        return None
    
    def create_frps_config(self):
        """创建FRP服务端配置文件"""
        # 使用更大的端口号避免冲突 (9000-9999范围)
        dashboard_port = 9000 + (self.port % 1000)
        
        config_content = f"""# FRP Server Config - {self.name}
[common]
bind_addr = 0.0.0.0
bind_port = {self.port}
token = {self.auth_token}
dashboard_port = {dashboard_port}
dashboard_user = admin
dashboard_pwd = admin
max_pool_count = 100000000
tcp_mux = true
log_level = info
log_max_days = 3
"""
        
        config_path = 'frps_node.ini'
        with open(config_path, 'w', encoding='utf-8') as f:
            f.write(config_content)
        
        return config_path
    
    def is_port_in_use(self, port):
        """检查端口是否被占用"""
        import socket
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('0.0.0.0', port))
            return False
        except:
            return True
    
    def start_frps(self):
        """启动FRP服务端"""
        frps_path = self.get_frps_path()
        if not frps_path:
            print("错误: 找不到frps可执行文件")
            print("请从 https://github.com/fatedier/frp/releases 下载对应版本的FRP")
            return False
        
        # 尝试最多5个端口
        for i in range(5):
            current_port = self.port + i
            if not self.is_port_in_use(current_port):
                # 端口可用，使用此端口
                original_port = self.port
                self.port = current_port
                
                if i > 0:
                    print(f"端口 {original_port} 被占用，尝试使用端口 {current_port}")
                
                config_path = self.create_frps_config()
                
                try:
                    # 启动FRP服务端
                    self.frps_process = subprocess.Popen(
                        [frps_path, '-c', config_path],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        universal_newlines=True
                    )
                    
                    # 等待几秒钟确保服务启动
                    time.sleep(3)
                    
                    # 检查进程是否还在运行
                    if self.frps_process.poll() is None:
                        print(f"FRP服务端已启动，端口: {self.port}")
                        return True
                    else:
                        print(f"FRP服务端启动失败，端口: {self.port}")
                        if self.frps_process.stderr:
                            error_msg = self.frps_process.stderr.read()
                            print("错误信息:", error_msg)
                            # 如果是端口占用错误，继续尝试下一个端口
                            if "Only one usage of each socket address" in error_msg:
                                continue
                        return False
                except Exception as e:
                    print(f"启动FRP服务端时出错: {e}")
                    return False
            else:
                print(f"端口 {current_port} 被占用")
        
        print("错误: 连续5个端口都被占用，无法启动FRP服务端")
        return False
    
    def register_node(self):
        """注册节点到面板"""
        print(f"正在注册节点到面板: {self.panel_url}/api/nodes")
        print(f"节点信息: name={self.name}, host={self.host}, port={self.port}")
        
        try:
            response = requests.post(
                f"{self.panel_url}/api/nodes",
                json={
                    'name': self.name,
                    'host': self.host,
                    'port': self.port,
                    'auth_token': self.auth_token,
                    'donated_by': self.name
                },
                timeout=10
            )
            
            print(f"注册请求响应状态码: {response.status_code}")
            print(f"注册请求响应内容: {response.text}")
            
            if response.status_code == 200:
                data = response.json()
                if data.get('success'):
                    self.node_id = data.get('node_id')
                    print(f"✓ 节点注册成功，节点ID: {self.node_id}")
                    return True
                else:
                    print(f"✗ 节点注册失败: {data.get('error')}")
            else:
                print(f"✗ 注册节点时出错，状态码: {response.status_code}")
                print(f"响应内容: {response.text}")
        except requests.exceptions.ConnectionError as e:
            print(f"✗ 连接错误: 无法连接到面板服务器 {self.panel_url}")
            print(f"  请检查: 1. 面板是否运行 2. 网络连接 3. 防火墙设置")
        except requests.exceptions.Timeout as e:
            print(f"✗ 连接超时: 面板服务器响应时间过长")
        except Exception as e:
            print(f"✗ 注册节点时出错: {e}")
            import traceback
            traceback.print_exc()
        
        return False
    
    def get_system_stats(self):
        """获取系统统计信息"""
        stats = {
            'cpu_usage': psutil.cpu_percent(interval=1),
            'memory_usage': psutil.virtual_memory().percent,
            'upload_speed': 0,
            'download_speed': 0,
            'total_upload': 0,
            'total_download': 0,
            'client_count': 0
        }
        
        # 获取网络统计
        net_io = psutil.net_io_counters()
        stats['total_upload'] = net_io.bytes_sent
        stats['total_download'] = net_io.bytes_recv
        
        # 计算网络速度
        if hasattr(self, 'last_net_io'):
            time_diff = 1  # 因为cpu_percent已经等待了1秒
            stats['upload_speed'] = (net_io.bytes_sent - self.last_net_io.bytes_sent) / time_diff
            stats['download_speed'] = (net_io.bytes_recv - self.last_net_io.bytes_recv) / time_diff
        
        self.last_net_io = net_io
        self.last_stats = stats
        return stats
    
    def send_heartbeat(self):
        """发送心跳到面板"""
        if not self.node_id:
            return False
        
        stats = self.get_system_stats()
        
        try:
            response = requests.post(
                f"{self.panel_url}/api/nodes/{self.node_id}/heartbeat",
                json=stats,
                timeout=10
            )
            
            if response.status_code == 200:
                data = response.json()
                return data.get('success', False)
            else:
                print(f"发送心跳时出错，状态码: {response.status_code}")
        except Exception as e:
            print(f"发送心跳时网络错误: {e}")
        
        return False
    
    def stop_frps(self):
        """停止FRP服务端"""
        if self.frps_process:
            try:
                self.frps_process.terminate()
                self.frps_process.wait(timeout=5)
                print("FRP服务端已停止")
            except Exception as e:
                print(f"停止FRP服务端时出错: {e}")
    
    def run(self):
        """运行节点客户端"""
        print(f"启动FRP节点客户端: {self.name}")
        print(f"节点地址: {self.host}:{self.port}")
        print(f"面板地址: {self.panel_url}")
        print("=" * 60)
        
        # 启动FRP服务端
        if not self.start_frps():
            return
        
        # 注册节点
        if not self.register_node():
            self.stop_frps()
            return
        
        # 主循环
        try:
            while True:
                success = self.send_heartbeat()
                status = "+" if success else "-"
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {status} 发送心跳 - CPU: {self.last_stats['cpu_usage']:.1f}% - 内存: {self.last_stats['memory_usage']:.1f}%")
                time.sleep(self.interval)
        except KeyboardInterrupt:
            print("\n正在停止节点客户端...")
        finally:
            self.stop_frps()

def main():
    parser = argparse.ArgumentParser(description='FRP节点捐赠客户端')
    parser.add_argument('--name', help='节点名称（不指定则自动检测）')
    parser.add_argument('--host', required=True, help='节点公网IP')
    parser.add_argument('--port', type=int, default=7001, help='FRP服务端口')
    parser.add_argument('--token', help='认证令牌（不指定则自动生成）')
    parser.add_argument('--panel', required=True, help='面板地址')
    parser.add_argument('--interval', type=int, default=30, help='心跳间隔(秒)')
    
    args = parser.parse_args()
    
    node_name = args.name
    auth_token = args.token
    
    if node_name:
        print(f"使用指定的节点名称: {node_name}")
    else:
        print("正在检测节点地区和运营商信息...")
        node_name = FRPNodeClient.generate_node_name(args.host)
        print(f"自动生成的节点名称: {node_name}")
    
    if not auth_token:
        auth_token = FRPNodeClient.generate_unique_token()
        print(f"自动生成的节点Token: {auth_token}")
    else:
        print(f"使用指定的Token: {auth_token}")
    
    client = FRPNodeClient(
        name=node_name,
        host=args.host,
        port=args.port,
        token=auth_token,
        panel_url=args.panel,
        interval=args.interval
    )
    
    client.run()

if __name__ == '__main__':
    main()