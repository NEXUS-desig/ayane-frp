"""SQLite / MySQL 建表定义（由 Database 继承使用）。"""
from config import config


class SchemaMixin:
    def _init_sqlite_tables(self):
        """初始化 SQLite 表"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # 用户表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL,
                    email TEXT,
                    token TEXT,
                    points INTEGER DEFAULT 0,
                    membership_level INTEGER DEFAULT 0,
                    membership_expiry TIMESTAMP,
                    extra_speed INTEGER DEFAULT 0,
                    extra_tunnel INTEGER DEFAULT 0,
                    avatar_url TEXT DEFAULT '',
                    qq TEXT DEFAULT '',
                    last_checkin_date DATE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 隧道表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS tunnels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    tunnel_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    node_id TEXT,
                    type TEXT DEFAULT 'tcp',
                    local_ip TEXT DEFAULT '127.0.0.1',
                    local_port INTEGER,
                    remote_port INTEGER,
                    use_encryption INTEGER DEFAULT 0,
                    proxy_protocol TEXT DEFAULT '',
                    status TEXT DEFAULT 'stopped',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            ''')
            
            # 节点表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS nodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    node_id TEXT UNIQUE NOT NULL,
                    name TEXT,
                    host TEXT,
                    port INTEGER DEFAULT 7001,
                    auth_token TEXT,
                    node_token TEXT,
                    donated_by TEXT DEFAULT '匿名',
                    status TEXT DEFAULT 'offline',
                    cpu_usage REAL DEFAULT 0,
                    memory_usage REAL DEFAULT 0,
                    upload_speed REAL DEFAULT 0,
                    download_speed REAL DEFAULT 0,
                    total_upload INTEGER DEFAULT 0,
                    total_download INTEGER DEFAULT 0,
                    client_count INTEGER DEFAULT 0,
                    daily_upload INTEGER DEFAULT 0,
                    daily_download INTEGER DEFAULT 0,
                    last_reset_date DATE,
                    last_heartbeat TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    approved INTEGER DEFAULT 0,
                    is_donated INTEGER DEFAULT 0,
                    audit_status TEXT DEFAULT 'pending',
                    region TEXT DEFAULT '',
                    bandwidth_mbps INTEGER DEFAULT 0,
                    admin_port INTEGER DEFAULT 0,
                    allowed_ports TEXT DEFAULT '',
                    expires_at TEXT DEFAULT '',
                    is_overseas INTEGER DEFAULT 0,
                    latency_ms REAL,
                    latency_checked_at TEXT DEFAULT ''
                )
            ''')
            
            # 配置表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS panel_config (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    config_key TEXT UNIQUE NOT NULL,
                    config_value TEXT
                )
            ''')
            
            # 签到表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS checkins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    points INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            ''')
            
            # 会员等级表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS membership_levels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level_name TEXT NOT NULL,
                    points_required INTEGER DEFAULT 0,
                    duration_days INTEGER DEFAULT 30,
                    node_limit INTEGER DEFAULT 1,
                    tunnel_limit INTEGER DEFAULT 1,
                    domain_limit INTEGER DEFAULT 0,
                    ssl_limit INTEGER DEFAULT 0,
                    speed_limit INTEGER DEFAULT 10
                )
            ''')
            
            # 兑换码表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS redeem_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT UNIQUE NOT NULL,
                    points INTEGER DEFAULT 0,
                    membership_level INTEGER,
                    duration_days INTEGER,
                    usage_type TEXT DEFAULT 'points',
                    speed_upgrade INTEGER DEFAULT 0,
                    tunnel_upgrade INTEGER DEFAULT 0,
                    is_used INTEGER DEFAULT 0,
                    used_by INTEGER,
                    used_at TIMESTAMP,
                    created_by INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (used_by) REFERENCES users(id)
                )
            ''')
            
            # 广告位（控制台横幅，图片 + 跳转链接）
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS ads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT DEFAULT '',
                    image_url TEXT NOT NULL,
                    link_url TEXT DEFAULT '',
                    enabled INTEGER DEFAULT 1,
                    sort_order INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # 流量风控标记（节点 DPI 上报的可疑加密流量）
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS traffic_flags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    node_id TEXT DEFAULT '',
                    user_id INTEGER,
                    tunnel_id TEXT DEFAULT '',
                    port INTEGER DEFAULT 0,
                    peer TEXT DEFAULT '',
                    verdict TEXT DEFAULT '',
                    reason TEXT DEFAULT '',
                    entropy REAL DEFAULT 0,
                    sni TEXT DEFAULT '',
                    action TEXT DEFAULT 'notified',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_traffic_flags_tunnel ON traffic_flags (tunnel_id, created_at)')

            # 插入默认管理员（无弱口令：未配置 ADMIN_DEFAULT_PASSWORD 时随机生成并只打印一次）
            import secrets
            import bcrypt
            admin_password = str(getattr(config, "ADMIN_DEFAULT_PASSWORD", "") or "").strip()
            generated_password = False
            if not admin_password:
                admin_password = secrets.token_urlsafe(12)
                generated_password = True
            admin_hash = bcrypt.hashpw(admin_password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
            admin_token = secrets.token_hex(24)
            cursor.execute('''
                INSERT OR IGNORE INTO users (id, username, password, email, token, points)
                VALUES (1, 'admin', ?, 'admin@example.com', ?, 999999)
            ''', (admin_hash, admin_token))
            if generated_password and cursor.rowcount:
                print("[!] 首次初始化已创建管理员 admin，随机初始密码：%s（请登录后立即修改，"
                      "或在 .env 设置 ADMIN_DEFAULT_PASSWORD）" % admin_password, flush=True)

            # 插入默认会员等级
            cursor.execute('''
                INSERT OR IGNORE INTO membership_levels (id, level_name, points_required, duration_days, node_limit, tunnel_limit)
                VALUES 
                (1, '普通会员', 0, 30, 1, 1),
                (2, '高级会员', 100, 30, 3, 5),
                (3, 'VIP会员', 500, 30, 5, 10)
            ''')
            
            conn.commit()

    def _init_mysql_tables(self):
        """初始化 MySQL 表"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # 用户表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    password VARCHAR(255) NOT NULL,
                    email VARCHAR(100),
                    token VARCHAR(64),
                    points INT DEFAULT 0,
                    membership_level INT DEFAULT 0,
                    membership_expiry DATETIME,
                    extra_speed INT DEFAULT 0,
                    extra_tunnel INT DEFAULT 0,
                    avatar_url VARCHAR(255) DEFAULT '',
                    qq VARCHAR(20) DEFAULT '',
                    last_checkin_date DATE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 隧道表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS tunnels (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    tunnel_id VARCHAR(64) UNIQUE NOT NULL,
                    name VARCHAR(100),
                    node_id VARCHAR(64),
                    type VARCHAR(20) DEFAULT 'tcp',
                    local_ip VARCHAR(50) DEFAULT '127.0.0.1',
                    local_port INT,
                    remote_port INT,
                    use_encryption TINYINT DEFAULT 0,
                    proxy_protocol VARCHAR(8) DEFAULT '',
                    status VARCHAR(20) DEFAULT 'stopped',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            ''')
            
            # 节点表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS nodes (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    node_id VARCHAR(64) UNIQUE NOT NULL,
                    name VARCHAR(100),
                    host VARCHAR(50),
                    port INT DEFAULT 7001,
                    auth_token VARCHAR(255),
                    node_token VARCHAR(64),
                    donated_by VARCHAR(50) DEFAULT '匿名',
                    status VARCHAR(20) DEFAULT 'offline',
                    cpu_usage DECIMAL(5,2) DEFAULT 0,
                    memory_usage DECIMAL(5,2) DEFAULT 0,
                    upload_speed DECIMAL(10,2) DEFAULT 0,
                    download_speed DECIMAL(10,2) DEFAULT 0,
                    total_upload BIGINT DEFAULT 0,
                    total_download BIGINT DEFAULT 0,
                    client_count INT DEFAULT 0,
                    daily_upload BIGINT DEFAULT 0,
                    daily_download BIGINT DEFAULT 0,
                    last_reset_date DATE,
                    last_heartbeat TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    approved TINYINT DEFAULT 0,
                    is_donated TINYINT DEFAULT 0,
                    audit_status VARCHAR(16) DEFAULT 'pending',
                    region VARCHAR(64) DEFAULT '',
                    bandwidth_mbps INT DEFAULT 0,
                    admin_port INT DEFAULT 0,
                    allowed_ports VARCHAR(255) DEFAULT '',
                    expires_at VARCHAR(32) DEFAULT '',
                    is_overseas TINYINT DEFAULT 0,
                    latency_ms DOUBLE,
                    latency_checked_at VARCHAR(32) DEFAULT ''
                )
            ''')
            
            # 配置表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS panel_config (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    config_key VARCHAR(50) UNIQUE NOT NULL,
                    config_value TEXT
                )
            ''')
            
            # 签到表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS checkins (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    points INT DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            ''')
            
            # 会员等级表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS membership_levels (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    level_name VARCHAR(50) NOT NULL,
                    points_required INT DEFAULT 0,
                    duration_days INT DEFAULT 30,
                    node_limit INT DEFAULT 1,
                    tunnel_limit INT DEFAULT 1,
                    domain_limit INT DEFAULT 0,
                    ssl_limit INT DEFAULT 0,
                    speed_limit INT DEFAULT 10
                )
            ''')
            
            # 兑换码表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS redeem_codes (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    code VARCHAR(64) UNIQUE NOT NULL,
                    points INT DEFAULT 0,
                    membership_level INT,
                    duration_days INT,
                    usage_type VARCHAR(20) DEFAULT 'points',
                    speed_upgrade INT DEFAULT 0,
                    tunnel_upgrade INT DEFAULT 0,
                    is_used TINYINT DEFAULT 0,
                    used_by INT,
                    used_at TIMESTAMP,
                    created_by INT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (used_by) REFERENCES users(id) ON DELETE SET NULL
                )
            ''')
            
            # 广告位（控制台横幅，图片 + 跳转链接）
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS ads (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    title VARCHAR(100) DEFAULT '',
                    image_url VARCHAR(500) NOT NULL,
                    link_url VARCHAR(500) DEFAULT '',
                    enabled TINYINT DEFAULT 1,
                    sort_order INT DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # 流量风控标记（节点 DPI 上报的可疑加密流量）
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS traffic_flags (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    node_id VARCHAR(64) DEFAULT '',
                    user_id INT,
                    tunnel_id VARCHAR(64) DEFAULT '',
                    port INT DEFAULT 0,
                    peer VARCHAR(64) DEFAULT '',
                    verdict VARCHAR(32) DEFAULT '',
                    reason VARCHAR(64) DEFAULT '',
                    entropy DOUBLE DEFAULT 0,
                    sni VARCHAR(255) DEFAULT '',
                    action VARCHAR(32) DEFAULT 'notified',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_traffic_flags_tunnel (tunnel_id, created_at)
                )
            ''')

            # 插入默认管理员（无弱口令：未配置 ADMIN_DEFAULT_PASSWORD 时随机生成并只打印一次）
            import secrets
            import bcrypt
            admin_password = str(getattr(config, "ADMIN_DEFAULT_PASSWORD", "") or "").strip()
            generated_password = False
            if not admin_password:
                admin_password = secrets.token_urlsafe(12)
                generated_password = True
            admin_hash = bcrypt.hashpw(admin_password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
            admin_token = secrets.token_hex(24)
            cursor.execute('''
                INSERT IGNORE INTO users (id, username, password, email, token, points)
                VALUES (1, 'admin', %s, 'admin@example.com', %s, 999999)
            ''', (admin_hash, admin_token))
            if generated_password and cursor.rowcount:
                print("[!] 首次初始化已创建管理员 admin，随机初始密码：%s（请登录后立即修改，"
                      "或在 .env 设置 ADMIN_DEFAULT_PASSWORD）" % admin_password, flush=True)

            # 插入默认会员等级
            cursor.execute('''
                INSERT IGNORE INTO membership_levels (id, level_name, points_required, duration_days, node_limit, tunnel_limit)
                VALUES 
                (1, '普通会员', 0, 30, 1, 1),
                (2, '高级会员', 100, 30, 3, 5),
                (3, 'VIP会员', 500, 30, 5, 10)
            ''')
            
            conn.commit()



