#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FRP Client White - 现代化纯白界面FRP客户端
使用Python和tkinter开发，无需编译
"""

import os
import sys
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime

class FRPClient:
    def __init__(self, root):
        self.root = root
        self.root.title("FRP Client")
        self.root.geometry("720x580")
        self.root.resizable(False, False)
        
        # 配置
        self.config_files = []
        self.current_config = ""
        self.is_running = False
        self.process = None
        self.log_thread = None
        self.should_stop = False
        
        # 创建UI
        self.create_ui()
        self.update_config_list()
        
    def create_ui(self):
        """创建现代化UI界面"""
        # 样式配置
        style = ttk.Style()
        style.theme_use('clam')
        
        # 颜色定义
        bg_color = "#ffffff"
        fg_color = "#303133"
        accent_color = "#409eff"
        light_bg = "#f8f9fa"
        border_color = "#e4e7eb"
        
        # 配置样式
        style.configure('TFrame', background=bg_color)
        style.configure('TLabel', background=bg_color, foreground=fg_color, font=('Microsoft YaHei UI', 9))
        style.configure('TButton', background=accent_color, foreground='white', font=('Microsoft YaHei UI', 9, 'bold'))
        style.configure('TCombobox', fieldbackground=light_bg, background=bg_color, foreground=fg_color)
        style.configure('TCheckbutton', background=bg_color, foreground=fg_color)
        style.configure('Header.TLabel', font=('Microsoft YaHei UI', 14, 'bold'), foreground=fg_color)
        style.configure('Group.TLabel', font=('Microsoft YaHei UI', 9, 'bold'), foreground=fg_color)
        
        # 主框架
        main_frame = ttk.Frame(self.root)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)
        
        # 标题
        title_label = ttk.Label(main_frame, text="FRP Client", style='Header.TLabel')
        title_label.pack(pady=(0, 30))
        
        # 配置文件区域
        config_frame = ttk.Frame(main_frame)
        config_frame.pack(fill=tk.X, pady=(0, 20))
        
        ttk.Label(config_frame, text="配置文件管理", style='Group.TLabel').pack(anchor=tk.W, pady=(0, 10))
        
        config_row = ttk.Frame(config_frame)
        config_row.pack(fill=tk.X)
        
        self.config_var = tk.StringVar()
        self.config_combo = ttk.Combobox(config_row, textvariable=self.config_var, width=40, state='readonly')
        self.config_combo.pack(side=tk.LEFT, padx=(0, 10))
        
        button_frame = ttk.Frame(config_row)
        button_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        ttk.Button(button_frame, text="刷新", command=self.update_config_list, width=8).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="浏览", command=self.browse_config, width=8).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="创建示例", command=self.create_sample_config, width=10).pack(side=tk.LEFT, padx=5)
        
        # 控制面板
        control_frame = ttk.Frame(main_frame)
        control_frame.pack(fill=tk.X, pady=(0, 20))
        
        ttk.Label(control_frame, text="控制面板", style='Group.TLabel').pack(anchor=tk.W, pady=(0, 10))
        
        control_row = ttk.Frame(control_frame)
        control_row.pack(fill=tk.X)
        
        self.start_btn = ttk.Button(control_row, text="▶ 启动服务", command=self.start_client, width=12)
        self.start_btn.pack(side=tk.LEFT, padx=5)
        
        self.stop_btn = ttk.Button(control_row, text="⏹ 停止服务", command=self.stop_client, width=12, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=5)
        
        # 选项
        options_frame = ttk.Frame(control_row)
        options_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=20)
        
        self.auto_start_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="开机自动启动", variable=self.auto_start_var).pack(side=tk.LEFT, padx=15)
        
        self.min_tray_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_frame, text="最小化到托盘", variable=self.min_tray_var).pack(side=tk.LEFT, padx=15)
        
        # 日志区域
        log_frame = ttk.Frame(main_frame)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 20))
        
        log_header = ttk.Frame(log_frame)
        log_header.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(log_header, text="运行日志", style='Group.TLabel').pack(side=tk.LEFT)
        ttk.Button(log_header, text="清空日志", command=self.clear_log, width=8).pack(side=tk.RIGHT, padx=5)
        ttk.Button(log_header, text="关于", command=self.show_about, width=6).pack(side=tk.RIGHT, padx=5)
        
        # 日志文本框
        self.log_text = tk.Text(log_frame, bg=light_bg, fg=fg_color, font=('Microsoft YaHei UI', 8),
                               wrap=tk.WORD, state=tk.DISABLED, bd=1, relief=tk.SUNKEN)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        # 滚动条
        scrollbar = ttk.Scrollbar(self.log_text, command=self.log_text.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.config(yscrollcommand=scrollbar.set)
        
        # 状态栏
        status_frame = ttk.Frame(main_frame, relief=tk.GROOVE, borderwidth=1)
        status_frame.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(status_frame, text="状态:").pack(side=tk.LEFT, padx=10, pady=5)
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(status_frame, textvariable=self.status_var, font=('Microsoft YaHei UI', 9, 'bold')).pack(side=tk.LEFT, padx=5, pady=5)
        
        # 初始日志
        self.log_message("FRP Client 已启动", "success")
        self.log_message("请选择配置文件并点击启动", "info")
    
    def update_config_list(self):
        """更新配置文件列表"""
        self.config_files = []
        
        # 搜索当前目录和configs目录
        search_dirs = [os.getcwd(), os.path.join(os.getcwd(), 'configs')]
        
        for search_dir in search_dirs:
            if not os.path.exists(search_dir):
                continue
            
            for ext in ['.toml', '.ini']:
                for file in os.listdir(search_dir):
                    if file.endswith(ext) and file not in self.config_files:
                        self.config_files.append(file)
        
        # 更新下拉框
        if self.config_files:
            self.config_combo['values'] = self.config_files
            self.config_combo.current(0)
            self.current_config = self.config_files[0]
        else:
            self.config_combo['values'] = ["请选择配置文件"]
            self.config_combo.current(0)
            self.current_config = ""
    
    def browse_config(self):
        """浏览配置文件"""
        filetypes = [
            ("配置文件", "*.toml *.ini"),
            ("TOML文件", "*.toml"),
            ("INI文件", "*.ini"),
            ("所有文件", "*.*")
        ]
        
        file_path = filedialog.askopenfilename(title="选择配置文件", filetypes=filetypes)
        if file_path:
            filename = os.path.basename(file_path)
            if filename not in self.config_files:
                self.config_files.append(filename)
                self.config_combo['values'] = self.config_files
            
            index = self.config_files.index(filename)
            self.config_combo.current(index)
            self.current_config = filename
    
    def create_sample_config(self):
        """创建示例配置文件"""
        # TOML格式
        toml_content = """# FRP 客户端配置示例 (TOML格式)
# 请根据实际情况修改以下配置

serverAddr = "chml.eu.cc"
serverPort = 7001

# 认证令牌（必须与服务端一致）
auth.token = "your_token_here"

# SSH 隧道示例
[[proxies]]
name = "ssh"
type = "tcp"
localIP = "127.0.0.1"
localPort = 22
remotePort = 6000
"""
        
        # INI格式
        ini_content = """# FRP 客户端配置示例 (INI格式)

[common]
server_addr = chml.eu.cc
server_port = 7001
token = your_token_here

[ssh]
type = tcp
local_ip = 127.0.0.1
local_port = 22
remote_port = 6000
"""
        
        # 写入文件
        with open("frpc.example.toml", "w", encoding='utf-8') as f:
            f.write(toml_content)
        
        with open("frpc.example.ini", "w", encoding='utf-8') as f:
            f.write(ini_content)
        
        # 更新配置列表
        self.update_config_list()
        
        messagebox.showinfo("创建成功", "已创建示例配置文件：\n\n• frpc.example.toml (TOML格式)\n• frpc.example.ini (INI格式)\n\n请根据实际情况修改配置后使用。")
        self.log_message("已创建示例配置文件", "success")
    
    def start_client(self):
        """启动FRP客户端"""
        if self.is_running:
            self.log_message("客户端已经在运行中", "warning")
            return
        
        if not self.current_config or self.current_config == "请选择配置文件":
            messagebox.showwarning("提示", "请先选择一个配置文件！")
            return
        
        # 检查frpc.exe
        frpc_path = os.path.join(os.getcwd(), "frpc.exe")
        if not os.path.exists(frpc_path):
            messagebox.showerror("错误", "找不到 frpc.exe！请确保它与本程序在同一目录。")
            return
        
        # 获取配置文件路径
        config_path = self.get_config_path(self.current_config)
        if not config_path:
            messagebox.showerror("错误", "找不到配置文件！")
            return
        
        self.log_message(f"正在启动 FRP 客户端...", "info")
        self.log_message(f"配置文件: {self.current_config}", "info")
        
        self.status_var.set("启动中...")
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        
        # 启动FRP
        cmd = [frpc_path, "-c", config_path]
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8'
        )
        
        self.is_running = True
        self.should_stop = False
        self.status_var.set("运行中")
        
        # 启动日志读取线程
        self.log_thread = threading.Thread(target=self.read_logs)
        self.log_thread.daemon = True
        self.log_thread.start()
        
        self.log_message("FRP 客户端已启动", "success")
    
    def stop_client(self):
        """停止FRP客户端"""
        if not self.is_running or not self.process:
            self.log_message("客户端未在运行", "warning")
            return
        
        self.log_message("正在停止 FRP 客户端...", "warning")
        self.should_stop = True
        
        # 终止进程
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            
        self.is_running = False
        self.status_var.set("已停止")
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        
        self.log_message("FRP 客户端已停止", "warning")
    
    def read_logs(self):
        """读取FRP日志"""
        if not self.process:
            return
        
        while not self.should_stop:
            try:
                line = self.process.stdout.readline()
                if not line:
                    break
                
                line = line.strip()
                if line:
                    # 确定日志级别
                    level = "info"
                    if any(keyword in line for keyword in ["error", "Error", "失败"]):
                        level = "error"
                    elif any(keyword in line for keyword in ["success", "Success", "成功", "running"]):
                        level = "success"
                    elif any(keyword in line for keyword in ["warn", "Warn", "警告"]):
                        level = "warning"
                    
                    self.log_message(line, level)
                    
            except Exception as e:
                break
        
        # 进程结束
        if self.is_running:
            self.is_running = False
            self.status_var.set("已停止")
            self.start_btn.config(state=tk.NORMAL)
            self.stop_btn.config(state=tk.DISABLED)
            self.log_message("FRP 客户端已停止", "warning")
    
    def get_config_path(self, config_name):
        """获取配置文件完整路径"""
        # 检查当前目录
        path = os.path.join(os.getcwd(), config_name)
        if os.path.exists(path):
            return path
        
        # 检查configs目录
        path = os.path.join(os.getcwd(), "configs", config_name)
        if os.path.exists(path):
            return path
        
        return None
    
    def log_message(self, message, level="info"):
        """添加日志消息"""
        timestamp = datetime.now().strftime("[%H:%M:%S]")
        log_line = f"{timestamp} {message}"
        
        # 设置颜色
        color = "#303133"  # 普通
        if level == "success":
            color = "#67c23a"  # 成功
        elif level == "error":
            color = "#f56c6c"  # 错误
        elif level == "warning":
            color = "#e6a23c"  # 警告
        
        # 添加到日志
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, log_line + "\n")
        
        # 设置颜色
        start = self.log_text.index(tk.END + "-2l")
        end = self.log_text.index(tk.END + "-1c")
        self.log_text.tag_add(level, start, end)
        self.log_text.tag_config(level, foreground=color)
        
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)
    
    def clear_log(self):
        """清空日志"""
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete(1.0, tk.END)
        self.log_text.config(state=tk.DISABLED)
    
    def show_about(self):
        """显示关于信息"""
        about_text = "FRP Client White v1.0\n\n现代化纯白界面FRP客户端\n支持系统托盘、自动启动等功能\n\n作者: Cloud FRP Team"
        messagebox.showinfo("关于", about_text)
    
    def on_closing(self):
        """窗口关闭处理"""
        if self.is_running:
            if messagebox.askyesno("确认退出", "FRP客户端正在运行，确定要退出吗？"):
                self.stop_client()
                self.root.destroy()
        else:
            self.root.destroy()

if __name__ == "__main__":
    # 确保configs目录存在
    if not os.path.exists("configs"):
        os.makedirs("configs")
    
    root = tk.Tk()
    app = FRPClient(root)
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()
