#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查数据库结构，确保nodes表存在并且包含所有必要的字段
"""

import sys
import os

# 添加项目路径
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'webpanel'))

from app.models.database import db_config

def check_database_structure():
    """检查数据库结构"""
    conn = db_config.get_connection()
    try:
        with conn.cursor() as cursor:
            # 检查nodes表是否存在
            cursor.execute("""
                SHOW TABLES LIKE 'nodes'
            """)
            result = cursor.fetchone()
            
            if not result:
                print("错误: nodes表不存在")
                print("正在创建nodes表...")
                # 创建nodes表
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS nodes (
                        id INT AUTO_INCREMENT PRIMARY KEY,
                        node_id VARCHAR(64) UNIQUE NOT NULL,
                        name VARCHAR(100) NOT NULL,
                        host VARCHAR(100) NOT NULL,
                        port INT NOT NULL,
                        auth_token VARCHAR(100) NOT NULL,
                        node_token VARCHAR(100) NOT NULL,
                        donated_by VARCHAR(100) DEFAULT '匿名',
                        status VARCHAR(20) DEFAULT 'offline',
                        cpu_usage FLOAT DEFAULT 0,
                        memory_usage FLOAT DEFAULT 0,
                        upload_speed BIGINT DEFAULT 0,
                        download_speed BIGINT DEFAULT 0,
                        total_upload BIGINT DEFAULT 0,
                        total_download BIGINT DEFAULT 0,
                        daily_upload BIGINT DEFAULT 0,
                        daily_download BIGINT DEFAULT 0,
                        client_count INT DEFAULT 0,
                        last_heartbeat DATETIME,
                        last_reset_date DATE,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                conn.commit()
                print("✓ nodes表创建成功")
            else:
                print("✓ nodes表已存在")
                
                # 检查必要字段是否存在
                cursor.execute("""
                    SHOW COLUMNS FROM nodes
                """)
                columns = [column['Field'] for column in cursor.fetchall()]
                
                required_columns = [
                    'node_id', 'name', 'host', 'port', 'auth_token', 'node_token',
                    'donated_by', 'status', 'cpu_usage', 'memory_usage',
                    'upload_speed', 'download_speed', 'total_upload', 'total_download',
                    'daily_upload', 'daily_download', 'client_count', 'last_heartbeat',
                    'last_reset_date', 'created_at', 'updated_at'
                ]
                
                missing_columns = []
                for col in required_columns:
                    if col not in columns:
                        missing_columns.append(col)
                
                if missing_columns:
                    print(f"错误: 缺少字段: {', '.join(missing_columns)}")
                    print("请更新数据库结构")
                else:
                    print("✓ 所有必要字段都存在")
            
            # 检查users表是否存在
            cursor.execute("""
                SHOW TABLES LIKE 'users'
            """)
            result = cursor.fetchone()
            
            if not result:
                print("错误: users表不存在")
            else:
                print("✓ users表已存在")
                
                # 检查users表是否有points字段
                cursor.execute("""
                    SHOW COLUMNS FROM users
                """)
                user_columns = [column['Field'] for column in cursor.fetchall()]
                
                if 'points' not in user_columns:
                    print("警告: users表缺少points字段")
                    print("正在添加points字段...")
                    cursor.execute("""
                        ALTER TABLE users ADD COLUMN points INT DEFAULT 0
                    """)
                    conn.commit()
                    print("✓ points字段添加成功")
                else:
                    print("✓ points字段已存在")
                    
    except Exception as e:
        print(f"错误: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    print("检查数据库结构...")
    print("=" * 60)
    check_database_structure()
    print("=" * 60)
    print("检查完成")
    input("按回车键退出...")
