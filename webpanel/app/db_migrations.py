"""幂等数据库迁移与 schema introspection（由 Database 继承使用）。"""
import hashlib

from config import config


class MigrationsMixin:
    def _migrate_performance_indexes(self):
        """补齐高频查询索引；迁移幂等，不影响现有数据。"""
        self._ensure_index("tunnels", "idx_tunnels_user", "user_id")
        self._ensure_index("tunnels", "idx_tunnels_node", "node_id")
        self._ensure_index("tunnels", "idx_tunnels_status", "status")
        self._ensure_index("tunnels", "idx_tunnels_remote_port", "remote_port")
        self._ensure_index("nodes", "idx_nodes_status", "status")
        self._ensure_index("nodes", "idx_nodes_heartbeat", "last_heartbeat")
        self._ensure_index("traffic_samples", "idx_traffic_samples_sampled_at",
                           "sampled_at")
        self._ensure_index("traffic_flags", "idx_traffic_flags_created",
                           "created_at")
        self._ensure_index("checkins", "idx_checkins_user_created",
                           "user_id, created_at")
        self._ensure_index("email_codes", "idx_email_codes_target",
                           "target, used")

    def _has_column(self, table, column):
        try:
            if self.use_mysql:
                row = self.fetchone(
                    "SELECT 1 AS ok FROM information_schema.columns "
                    "WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s",
                    (table, column))
                return row is not None
            rows = self.fetchall(f"PRAGMA table_info({table})")
            return any((r.get("name") == column) for r in rows)
        except Exception:
            return False

    def _has_index(self, table, index):
        try:
            if self.use_mysql:
                row = self.fetchone(
                    "SELECT 1 AS ok FROM information_schema.statistics "
                    "WHERE table_schema = DATABASE() AND table_name = %s AND index_name = %s",
                    (table, index))
                return row is not None
            rows = self.fetchall(f"PRAGMA index_list({table})")
            return any((r.get("name") == index) for r in rows)
        except Exception:
            return False

    def _ensure_index(self, table, index, columns):
        """创建索引（SQLite/MySQL 均幂等）。"""
        if self._has_index(table, index):
            return
        try:
            self.execute(f"CREATE INDEX {index} ON {table} ({columns})")
        except Exception:
            pass

    def _add_column(self, table, column, ddl):
        """仅在列不存在时执行 ALTER TABLE ADD COLUMN。"""
        if self._has_column(table, column):
            return
        try:
            self.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        except Exception:
            pass

    def _migrate_node_approval(self):
        """nodes.approved: 捐赠节点需管理员审核后才可用于建隧道（参考 frp-panel 的受控接入）"""
        col = "TINYINT DEFAULT 0" if self.use_mysql else "INTEGER DEFAULT 0"
        self._add_column("nodes", "approved", col)
        self._ensure_index("nodes", "idx_nodes_approved", "approved")

    def _migrate_node_audit(self):
        """nodes.is_donated / audit_status：区分捐赠节点与审核状态（pending/approved/rejected）。"""
        self._migrate_node_approval()
        flag = "TINYINT DEFAULT 0" if self.use_mysql else "INTEGER DEFAULT 0"
        status = "VARCHAR(16) DEFAULT 'pending'" if self.use_mysql else "TEXT DEFAULT 'pending'"
        self._add_column("nodes", "is_donated", flag)
        self._add_column("nodes", "audit_status", status)
        try:
            # 历史数据向后兼容：有捐赠者的节点都视为捐赠节点
            self.execute(
                "UPDATE nodes SET is_donated = 1 "
                "WHERE is_donated = 0 AND donated_by IS NOT NULL AND TRIM(donated_by) != ''")
        except Exception:
            pass
        try:
            # 旧库只有 approved 字段：approved=1 -> approved，其余保持 pending/rejected
            self.execute(
                "UPDATE nodes SET audit_status = 'approved' "
                "WHERE approved = 1 AND (audit_status IS NULL OR audit_status = '' OR audit_status = 'pending')")
            self.execute(
                "UPDATE nodes SET audit_status = 'pending' "
                "WHERE (approved IS NULL OR approved = 0) AND (audit_status IS NULL OR audit_status = '')")
        except Exception:
            pass

    def _migrate_user_cascade(self):
        """SQLite 外键未声明 ON DELETE CASCADE；用触发器补齐，与 MySQL 行为一致。

        MySQL 的 tunnels/checkins 已声明 ON DELETE CASCADE，redeem_codes 为 SET NULL。
        """
        if self.use_mysql:
            return
        try:
            self.execute("""
                CREATE TRIGGER IF NOT EXISTS trg_users_delete
                AFTER DELETE ON users
                BEGIN
                    DELETE FROM checkins WHERE user_id = OLD.id;
                    DELETE FROM tunnels WHERE user_id = OLD.id;
                    UPDATE redeem_codes SET used_by = NULL WHERE used_by = OLD.id;
                END
            """)
        except Exception:
            pass

    def _migrate_traffic(self):
        """traffic_samples: 心跳流量时序（折线图数据源），保留 7 天"""
        if self.use_mysql:
            ddl = """CREATE TABLE IF NOT EXISTS traffic_samples (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                node_id VARCHAR(64) NOT NULL,
                up_speed BIGINT DEFAULT 0,
                down_speed BIGINT DEFAULT 0,
                cpu_usage FLOAT DEFAULT 0,
                memory_usage FLOAT DEFAULT 0,
                client_count INT DEFAULT 0,
                sampled_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_traffic_samples_node_time (node_id, sampled_at)
            )"""
        else:
            ddl = """CREATE TABLE IF NOT EXISTS traffic_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                node_id TEXT NOT NULL,
                up_speed INTEGER DEFAULT 0,
                down_speed INTEGER DEFAULT 0,
                cpu_usage REAL DEFAULT 0,
                memory_usage REAL DEFAULT 0,
                client_count INTEGER DEFAULT 0,
                sampled_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        try:
            self.execute(ddl)
        except Exception:
            pass
        # 按节点 + 时间查询/清理；sampled_at 统一存 UTC（CURRENT_TIMESTAMP）。
        # sampled_at 只需要一个单列索引：统一使用 idx_traffic_samples_sampled_at，
        # 清理历史遗留的重复索引 idx_traffic_time。
        self._ensure_index("traffic_samples", "idx_traffic_samples_node_time",
                           "node_id, sampled_at")
        self._ensure_index("traffic_samples", "idx_traffic_samples_sampled_at",
                           "sampled_at")
        if self.use_mysql:
            if self._has_index("traffic_samples", "idx_traffic_time"):
                try:
                    self.execute("DROP INDEX idx_traffic_time ON traffic_samples")
                except Exception:
                    pass
        else:
            try:
                self.execute("DROP INDEX IF EXISTS idx_traffic_time")
            except Exception:
                pass

    def _migrate_tunnels(self):
        """tunnels.custom_domain: HTTP/HTTPS 隧道的自定义域名（ChmlFrp 同款能力）"""
        col = "VARCHAR(255)" if self.use_mysql else "TEXT"
        self._add_column("tunnels", "custom_domain", col)
        # 离线自动回源：HTTP/HTTPS 自定义域名隧道的备用节点
        backup_col = "VARCHAR(64) DEFAULT NULL" if self.use_mysql else "TEXT DEFAULT NULL"
        self._add_column("tunnels", "backup_node_id", backup_col)
        self._ensure_index("tunnels", "idx_tunnels_backup_node", "backup_node_id")

    def _migrate_email_codes(self):
        """email_codes: 一次性邮箱验证码（高风险操作二次确认）"""
        if self.use_mysql:
            ddl = """CREATE TABLE IF NOT EXISTS email_codes (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                user_id INT NOT NULL,
                purpose VARCHAR(32) NOT NULL,
                code_hash VARCHAR(128) NOT NULL,
                attempts INT DEFAULT 0,
                expires_at DATETIME NOT NULL,
                used TINYINT DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_email_codes_user (user_id, purpose)
            )"""
        else:
            ddl = """CREATE TABLE IF NOT EXISTS email_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                purpose TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                attempts INTEGER DEFAULT 0,
                expires_at TEXT NOT NULL,
                used INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        try:
            self.execute(ddl)
        except Exception:
            pass
        self._ensure_index("email_codes", "idx_email_codes_user", "user_id, purpose")
        # v2: 注册验证码按邮箱绑定（user 尚不存在）
        col = "VARCHAR(255)" if self.use_mysql else "TEXT"
        self._add_column("email_codes", "target", col)
        self._ensure_index("email_codes", "idx_email_codes_target", "target, purpose")

    def _migrate_roles(self):
        """users.role: 'admin' or 'user' (idempotent, SQLite and MySQL)"""
        col = "VARCHAR(16) DEFAULT 'user'" if self.use_mysql else "TEXT DEFAULT 'user'"
        self._add_column("users", "role", col)
        try:
            # 仅在库中还没有任何管理员时，才把名为 admin 的账号提升为管理员。
            # 否则管理员改名后，他人注册的 'admin' 会在下次启动被误提升（提权）。
            has_admin = self.fetchone("SELECT 1 AS ok FROM users WHERE role = 'admin' LIMIT 1")
            if not has_admin:
                self.execute("UPDATE users SET role = 'admin' WHERE username = 'admin'")
            self.execute("UPDATE users SET role = 'user' WHERE role IS NULL")
        except Exception:
            pass

    def _migrate_user_profile(self):
        """users.qq / users.avatar_url: 老库缺列会导致个人资料接口 500（幂等）。"""
        qq = "VARCHAR(20) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        avatar = "VARCHAR(255) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        self._add_column("users", "qq", qq)
        self._add_column("users", "avatar_url", avatar)

    def _migrate_limits_bonus(self):
        """users.bandwidth_limit（管理员限速覆盖）与 membership_levels.points_bonus（签到积分加成%）。"""
        had_limit = self._has_column("users", "bandwidth_limit")
        self._add_column("users", "bandwidth_limit", "INTEGER DEFAULT 0")
        had_bonus = self._has_column("membership_levels", "points_bonus")
        self._add_column("membership_levels", "points_bonus", "INTEGER DEFAULT 0")
        if had_bonus:
            return
        seeds = [
            ("free", 0), ("免费", 0), ("免费档", 0),
            ("普通会员", 10), ("高级会员", 20), ("超级会员", 30), ("VIP会员", 20),
            ("定制会员", 50),
        ]
        for name, bonus in seeds:
            try:
                if name in ("free", "免费", "免费档"):
                    self.execute("UPDATE membership_levels SET points_bonus = ? WHERE level_name = ?", (bonus, name))
                else:
                    self.execute("UPDATE membership_levels SET points_bonus = ? WHERE level_name LIKE ?",
                                 (bonus, name + "%"))
            except Exception:
                pass

    def _migrate_level_scaling(self):
        """会员权益阶梯：高级=普通×2，VIP=普通×3（以普通会员为基数，幂等）。"""
        base = self.fetchone("SELECT * FROM membership_levels WHERE level_name = ?", ("普通会员",))
        if not base:
            return

        def scale(name, mult):
            row = self.fetchone("SELECT * FROM membership_levels WHERE level_name = ?", (name,))
            if not row:
                return
            def num(key):
                try:
                    return int(row.get(key) or 0)
                except (TypeError, ValueError):
                    return 0
            try:
                base_node = int(base.get("node_limit") or 0)
                base_tunnel = int(base.get("tunnel_limit") or 0)
                base_domain = int(base.get("domain_limit") or 0)
                base_ssl = int(base.get("ssl_limit") or 0)
                base_speed = int(base.get("speed_limit") or 0)
            except (TypeError, ValueError):
                return
            self.execute(
                "UPDATE membership_levels SET node_limit = ?, tunnel_limit = ?, "
                "domain_limit = ?, ssl_limit = ?, speed_limit = ? WHERE id = ?",
                (base_node * mult, base_tunnel * mult, base_domain * mult,
                 base_ssl * mult, base_speed * mult, row.get("id")))

        scale("高级会员", 2)
        scale("高级会员永久", 2)
        try:
            self.execute("UPDATE membership_levels SET level_name = ? WHERE level_name = ?",
                         ("VIP会员", "超级会员"))
            self.execute("UPDATE membership_levels SET level_name = ? WHERE level_name = ?",
                         ("VIP会员永久", "超级会员永久"))
        except Exception:
            pass
        scale("VIP会员", 3)
        scale("VIP会员永久", 3)

    def _migrate_custom_limits(self):
        """定制会员：每用户可覆盖的隧道/节点/域名/SSL 上限（0=跟随会员等级）。"""
        self._add_column("users", "custom_tunnel_limit", "INTEGER DEFAULT 0")
        self._add_column("users", "custom_node_limit", "INTEGER DEFAULT 0")
        self._add_column("users", "custom_domain_limit", "INTEGER DEFAULT 0")
        self._add_column("users", "custom_ssl_limit", "INTEGER DEFAULT 0")

    def _migrate_user_traffic(self):
        """隧道的今日流量计数 + 用户流量采样表（用于控制台真实流量图表）。"""
        self._add_column("tunnels", "traffic_up", "INTEGER DEFAULT 0")
        self._add_column("tunnels", "traffic_down", "INTEGER DEFAULT 0")
        try:
            if self.use_mysql:
                self.execute(
                    "CREATE TABLE IF NOT EXISTS user_traffic_samples ("
                    "id INT AUTO_INCREMENT PRIMARY KEY, user_id INT, up BIGINT DEFAULT 0, "
                    "down BIGINT DEFAULT 0, sampled_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                    "INDEX idx_uts_user_time (user_id, sampled_at))")
            else:
                self.execute(
                    "CREATE TABLE IF NOT EXISTS user_traffic_samples ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, "
                    "up INTEGER DEFAULT 0, down INTEGER DEFAULT 0, "
                    "sampled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
                self.execute(
                    "CREATE INDEX IF NOT EXISTS idx_uts_user_time ON user_traffic_samples (user_id, sampled_at)")
        except Exception:
            pass

    def _migrate_server_orders(self):
        """积分兑换服务器：联系方式字段 + 订单表。"""
        txt = "VARCHAR(64) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        self._add_column("users", "phone", txt)
        self._add_column("users", "wechat", txt)
        if self.use_mysql:
            sql = """
                CREATE TABLE IF NOT EXISTS server_orders (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    plan_name VARCHAR(120) DEFAULT '',
                    spec VARCHAR(255) DEFAULT '',
                    points_cost INT DEFAULT 0,
                    status VARCHAR(20) DEFAULT 'pending',
                    note VARCHAR(255) DEFAULT '',
                    contact VARCHAR(500) DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    reviewed_at TIMESTAMP NULL,
                    reviewer VARCHAR(64) DEFAULT '',
                    INDEX idx_server_orders_status (status),
                    INDEX idx_server_orders_user (user_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        else:
            sql = """
                CREATE TABLE IF NOT EXISTS server_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    plan_name TEXT DEFAULT '',
                    spec TEXT DEFAULT '',
                    points_cost INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    note TEXT DEFAULT '',
                    contact TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    reviewed_at TIMESTAMP,
                    reviewer TEXT DEFAULT ''
                )
            """
        try:
            self.execute(sql)
            if not self.use_mysql:
                self.execute("CREATE INDEX IF NOT EXISTS idx_server_orders_status ON server_orders(status)")
                self.execute("CREATE INDEX IF NOT EXISTS idx_server_orders_user ON server_orders(user_id)")
        except Exception as exc:
            print("[!] server_orders 初始化失败: %s" % exc)
        # 同一用户同时只能有一个待审批订单（SQLite 支持部分唯一索引）
        if not self.use_mysql:
            try:
                self.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_pending_order "
                    "ON server_orders(user_id) WHERE status = 'pending'")
            except Exception as exc:
                print("[!] 订单唯一索引创建失败: %s" % exc)

        # 兼容旧表：新版本订单增加 duration
        self._add_column("server_orders", "duration",
                         "VARCHAR(40) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''")

    def _migrate_realname(self):
        """实名认证：只存姓名、身份证后四位和哈希，绝不存完整身份证号。"""
        self._add_column("users", "real_name", "TEXT DEFAULT ''")
        self._add_column("users", "id_last4", "TEXT DEFAULT ''")
        self._add_column("users", "id_hash", "TEXT DEFAULT ''")
        self._add_column("users", "verify_status", "TEXT DEFAULT 'none'")
        self._add_column("users", "verify_note", "TEXT DEFAULT ''")
        self._add_column("users", "verified_at", "TEXT")
        self._ensure_index("users", "idx_users_id_hash", "id_hash")

    def _migrate_background_and_heartbeat(self):
        """用户背景图；节点心跳用 epoch 秒，彻底避开时区差异。"""
        bg = "VARCHAR(255) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        self._add_column("users", "background_url", bg)
        self._add_column("nodes", "last_heartbeat_ts", "DOUBLE" if self.use_mysql else "REAL")

    def _migrate_risk_control(self):
        """流量风控：隧道停用标记 + 用户临时封禁截止时间。"""
        flag = "TINYINT DEFAULT 0" if self.use_mysql else "INTEGER DEFAULT 0"
        self._add_column("tunnels", "disabled", flag)
        self._add_column("users", "banned_until",
                         "DATETIME" if self.use_mysql else "TIMESTAMP")
        self._ensure_index("traffic_flags", "idx_traffic_flags_tunnel",
                           "tunnel_id, created_at")

    def _migrate_orphan_tunnels(self):
        """清理节点已不存在的孤儿隧道并解除悬空的备用节点引用（幂等）；保留 auto/NULL/空节点隧道。"""
        try:
            self.execute(
                "DELETE FROM tunnels WHERE node_id IS NOT NULL AND TRIM(node_id) != '' "
                "AND LOWER(node_id) != 'auto' "
                "AND NOT EXISTS (SELECT 1 FROM nodes n WHERE n.node_id = tunnels.node_id)")
        except Exception:
            pass
        try:
            self.execute(
                "UPDATE tunnels SET backup_node_id = NULL "
                "WHERE backup_node_id IS NOT NULL AND (TRIM(backup_node_id) = '' "
                "OR NOT EXISTS (SELECT 1 FROM nodes n WHERE n.node_id = tunnels.backup_node_id))")
        except Exception:
            pass

    def _migrate_node_meta(self):
        """节点描述与允许的远程端口范围（留空=不限制）。"""
        if self.use_mysql:
            self._add_column("nodes", "description", "TEXT")
            self._add_column("nodes", "allowed_ports", "VARCHAR(255) DEFAULT ''")
        else:
            self._add_column("nodes", "description", "TEXT DEFAULT ''")
            self._add_column("nodes", "allowed_ports", "TEXT DEFAULT ''")

    def _migrate_node_features(self):
        """节点扩展字段：区域/带宽/管理端口/到期日/海外/延迟探测结果。"""
        region = "VARCHAR(64) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        short = "VARCHAR(32) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        flag = "TINYINT DEFAULT 0" if self.use_mysql else "INTEGER DEFAULT 0"
        latency = "DOUBLE" if self.use_mysql else "REAL"
        self._add_column("nodes", "region", region)
        self._add_column("nodes", "bandwidth_mbps", "INTEGER DEFAULT 0")
        self._add_column("nodes", "admin_port", "INTEGER DEFAULT 0")
        self._add_column("nodes", "expires_at", short)
        self._add_column("nodes", "is_overseas", flag)
        self._add_column("nodes", "latency_ms", latency)
        self._add_column("nodes", "latency_checked_at", short)

    def _migrate_proxy_protocol(self):
        """tunnels.proxy_protocol：FRP 代理协议版本（''/v1/v2，仅 tcp/udp/https）。"""
        col = "VARCHAR(8) DEFAULT ''" if self.use_mysql else "TEXT DEFAULT ''"
        self._add_column("tunnels", "proxy_protocol", col)

    def _migrate_install_tickets(self):
        """node_install_tickets：管理员生成的一次性安装票据（有效期内可重复下载）。"""
        if self.use_mysql:
            ddl = """CREATE TABLE IF NOT EXISTS node_install_tickets (
                token VARCHAR(128) PRIMARY KEY,
                params_json TEXT NOT NULL,
                created_at VARCHAR(32) DEFAULT '',
                expires_at VARCHAR(32) DEFAULT '',
                created_by VARCHAR(100) DEFAULT '',
                used_at VARCHAR(32) DEFAULT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
        else:
            ddl = """CREATE TABLE IF NOT EXISTS node_install_tickets (
                token TEXT PRIMARY KEY,
                params_json TEXT NOT NULL,
                created_at TEXT,
                expires_at TEXT,
                created_by TEXT,
                used_at TEXT
            )"""
        try:
            self.execute(ddl)
        except Exception as exc:  # noqa: BLE001
            print("[!] node_install_tickets 初始化失败: %s" % exc)
        self._ensure_index("node_install_tickets", "idx_install_tickets_expires",
                           "expires_at")

    def _migrate_certificates(self):
        """certificates：管理员上传的 SSL 证书/私钥元数据（PEM 文件存于 CERTS_DIR）。"""
        if self.use_mysql:
            ddl = """CREATE TABLE IF NOT EXISTS certificates (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(100) DEFAULT '',
                domain VARCHAR(255) DEFAULT '',
                cert_path VARCHAR(500) DEFAULT '',
                key_path VARCHAR(500) DEFAULT '',
                created_at VARCHAR(32) DEFAULT '',
                updated_at VARCHAR(32) DEFAULT ''
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
        else:
            ddl = """CREATE TABLE IF NOT EXISTS certificates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                domain TEXT,
                cert_path TEXT,
                key_path TEXT,
                created_at TEXT,
                updated_at TEXT
            )"""
        try:
            self.execute(ddl)
        except Exception as exc:  # noqa: BLE001
            print("[!] certificates 初始化失败: %s" % exc)



