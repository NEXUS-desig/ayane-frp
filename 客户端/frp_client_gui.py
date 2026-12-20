#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FRP 客户端 GUI 版本
一个基于 tkinter 的图形界面客户端
"""

import os
import sys
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import time
from pathlib import Path

class FRPClientGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("FRP 客户端")
        self.root.geometry("600x500")
        self.root.resizable(True, True)
        
        # 设置深色主题
        self.root.configure(bg="#1a1a2e")
        
        # 创建深色主题样式
        self.style = ttk.Style()
        self.style.theme_use('clam')
        
        # 配置深色主题
        self.style.configure('TFrame', background='#1a1a2e')
        self.style.configure('TLabel', background='#1a1a2e', foreground='#ffffff')
        self.style.configure('TButton', background='#16213e', foreground='#ffffff', borderwidth=1)
        self.style.configure('TCombobox', fieldbackground='#16213e', background='#16213e', foreground='#ffffff')
        self.style.configure('TLabelframe', background='#1a1a2e', foreground='#ffffff')
        self.style.configure('TLabelframe.Label', background='#1a1a2e', foreground='#ffffff')
        
        # 设置图标（如果有）
        self.base_dir = Path(__file__).parent
        self.frpc_path = self.base_dir / "frpc.exe"
        self.config_dir = self.base_dir / "configs"
        self.config_dir.mkdir(exist_ok=True)
        
        self.process = None
        self.is_running = False
        self.log_text = ""
        
        self.create_widgets()
        self.update_config_list()
    
    def create_widgets(self):
        """创建界面组件"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 配置文件选择
        config_frame = ttk.LabelFrame(main_frame, text="配置文件", padding="10")
        config_frame.pack(fill=tk.X, pady=5)
        
        self.config_var = tk.StringVar()
        self.config_combo = ttk.Combobox(config_frame, textvariable=self.config_var, width=40)
        self.config_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        
        ttk.Button(config_frame, text="刷新", command=self.update_config_list).pack(side=tk.LEFT, padx=5)
        ttk.Button(config_frame, text="浏览", command=self.browse_config).pack(side=tk.LEFT, padx=5)
        ttk.Button(config_frame, text="创建示例", command=self.create_sample_config).pack(side=tk.LEFT, padx=5)
        
        # 操作按钮
        button_frame = ttk.Frame(main_frame, padding="5")
        button_frame.pack(fill=tk.X, pady=5)
        
        self.start_button = ttk.Button(button_frame, text="启动", command=self.start_client, width=15)
        self.start_button.pack(side=tk.LEFT, padx=5)
        
        self.stop_button = ttk.Button(button_frame, text="停止", command=self.stop_client, width=15, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=5)
        
        ttk.Button(button_frame, text="退出", command=self.exit_app, width=15).pack(side=tk.RIGHT, padx=5)
        
        # 日志显示
        log_frame = ttk.LabelFrame(main_frame, text="运行日志", padding="10")
        log_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.log_textbox = tk.Text(log_frame, wrap=tk.WORD, state=tk.DISABLED, bg="#16213e", fg="#ffffff", insertbackground="#ffffff")
        self.log_textbox.pack(fill=tk.BOTH, expand=True)
        
        # 滚动条
        scrollbar = ttk.Scrollbar(self.log_textbox, command=self.log_textbox.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_textbox.config(yscrollcommand=scrollbar.set)
        
        # 状态标签
        self.status_var = tk.StringVar(value="就绪")
        status_frame = ttk.Frame(main_frame, padding="5")
        status_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(status_frame, text="状态:").pack(side=tk.LEFT)
        ttk.Label(status_frame, textvariable=self.status_var, font=('Arial', 10, 'bold')).pack(side=tk.LEFT, padx=5)
        
    def update_config_list(self):
        """更新配置文件列表"""
        configs = self.list_configs()
        config_names = [config.name for config in configs]
        
        self.config_combo['values'] = config_names
        if config_names:
            self.config_combo.current(0)
        else:
            self.config_combo.set("请选择配置文件")
    
    def list_configs(self):
        """列出所有配置文件"""
        configs = []
        for ext in ['.toml', '.ini', '.conf']:
            configs.extend(list(self.config_dir.glob(f"*{ext}")))
            configs.extend(list(self.base_dir.glob(f"*{ext}")))
        return configs
    
    def browse_config(self):
        """浏览选择配置文件"""
        filetypes = [
            ("配置文件", "*.toml *.ini *.conf"),
            ("TOML 文件", "*.toml"),
            ("INI 文件", "*.ini"),
            ("所有文件", "*.*")
        ]
        
        file_path = filedialog.askopenfilename(
            title="选择配置文件",
            filetypes=filetypes,
            initialdir=str(self.base_dir)
        )
        
        if file_path:
            config_name = Path(file_path).name
            self.config_var.set(config_name)
    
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
        
        self.update_config_list()
        messagebox.showinfo("成功", f"已创建示例配置文件：\n- {sample_toml.name}\n- {sample_ini.name}")
    
    def start_client(self):
        """启动客户端"""
        config_name = self.config_var.get()
        if not config_name or config_name == "请选择配置文件":
            messagebox.showerror("错误", "请选择配置文件！")
            return
        
        if not self.frpc_path.exists():
            messagebox.showerror("错误", f"找不到 frpc.exe！")
            return
        
        # 找到配置文件路径
        configs = self.list_configs()
        config_path = None
        for config in configs:
            if config.name == config_name:
                config_path = config
                break
        
        if not config_path:
            messagebox.showerror("错误", f"找不到配置文件：{config_name}")
            return
        
        self.log("正在启动 FRP 客户端...")
        self.log(f"使用配置: {config_name}")
        self.status_var.set("启动中...")
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        
        # 在后台线程中启动 frpc
        threading.Thread(target=self.run_client, args=(config_path,), daemon=True).start()
    
    def run_client(self, config_path):
        """在后台运行客户端"""
        try:
            self.process = subprocess.Popen(
                [str(self.frpc_path), "-c", str(config_path)],
                cwd=str(self.base_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True
            )
            
            self.is_running = True
            self.status_var.set("运行中")
            
            # 读取输出
            for line in iter(self.process.stdout.readline, ''):
                if not self.is_running:
                    break
                self.log(line.strip())
            
            # 等待进程结束
            self.process.wait()
            
        except Exception as e:
            self.log(f"错误: {e}")
        finally:
            self.is_running = False
            self.status_var.set("已停止")
            self.start_button.config(state=tk.NORMAL)
            self.stop_button.config(state=tk.DISABLED)
            self.log("FRP 客户端已停止")
    
    def stop_client(self):
        """停止客户端"""
        if not self.is_running or not self.process:
            messagebox.showinfo("提示", "客户端未运行")
            return
        
        if messagebox.askyesno("确认", "确定要停止客户端吗？"):
            self.log("正在停止 FRP 客户端...")
            self.is_running = False
            
            try:
                if self.process.poll() is None:
                    self.process.terminate()
                    # 等待进程结束
                    for _ in range(5):
                        if self.process.poll() is not None:
                            break
                        time.sleep(0.5)
                    if self.process.poll() is None:
                        self.process.kill()
            except Exception as e:
                self.log(f"停止错误: {e}")
    
    def log(self, message):
        """添加日志"""
        self.log_text += message + "\n"
        self.log_textbox.config(state=tk.NORMAL)
        self.log_textbox.insert(tk.END, message + "\n")
        self.log_textbox.see(tk.END)
        self.log_textbox.config(state=tk.DISABLED)
    
    def exit_app(self):
        """退出应用"""
        if self.is_running:
            if messagebox.askyesno("确认", "客户端仍在运行，确定要退出吗？"):
                self.stop_client()
            else:
                return
        self.root.quit()

def main():
    root = tk.Tk()
    app = FRPClientGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()
