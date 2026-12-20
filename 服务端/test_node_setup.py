#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试节点设置和数据库连接
"""

import sys
import os
import json

# 添加项目路径
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'webpanel'))

try:
    from app.models.database import db_config
    print("✓ 成功导入数据库配置")
except Exception as e:
    print(f"✗ 导入数据库配置失败: {e}")
    sys.exit(1)

def test_database_connection():
    """测试数据库连接"""
    try:
        conn = db_config.get_connection()
        print("✓ 成功连接到数据库")
        
        with conn.cursor() as cursor:
            # 测试查询
            cursor.execute("SELECT 1")
            result = cursor.fetchone()
            if result:
                print("✓ 数据库查询成功")
            else:
                print("✗ 数据库查询失败")
        
        conn.close()
        return True
    except Exception as e:
        print(f"✗ 数据库连接失败: {e}")
        return False

def test_node_client():
    """测试节点客户端功能"""
    try:
        # 导入节点客户端
        from node_client import FRPNodeClient
        print("✓ 成功导入节点客户端")
        
        # 测试生成节点名称
        test_ip = "127.0.0.1"
        node_name = FRPNodeClient.generate_node_name(test_ip)
        print(f"✓ 成功生成节点名称: {node_name}")
        
        # 测试生成唯一token
        token = FRPNodeClient.generate_unique_token()
        print(f"✓ 成功生成唯一token: {token}")
        
        return True
    except Exception as e:
        print(f"✗ 测试节点客户端失败: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """主函数"""
    print("测试节点设置...")
    print("=" * 60)
    
    # 测试数据库连接
    db_ok = test_database_connection()
    print()
    
    # 测试节点客户端
    client_ok = test_node_client()
    print()
    
    print("=" * 60)
    if db_ok and client_ok:
        print("✓ 所有测试通过，节点设置准备就绪")
    else:
        print("✗ 测试失败，请检查错误信息")
    
    input("按回车键退出...")

if __name__ == '__main__':
    main()
