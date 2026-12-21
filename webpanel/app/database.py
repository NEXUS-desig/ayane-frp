"""
数据库抽象层 - 统一处理 SQLite 和 MySQL
"""
import sqlite3
import pymysql
from contextlib import contextmanager
from config import config
from .db_schema import SchemaMixin
from .db_migrations import MigrationsMixin


class Database(SchemaMixin, MigrationsMixin):
    """数据库管理类 - 支持 SQLite 和 MySQL"""
    
    def __init__(self):
        self.use_mysql = config.USE_MYSQL
        self._mysql_pool = None
        if self.use_mysql:
            from dbutils.pooled import PooledDB
            self._mysql_pool = PooledDB(
                creator=pymysql,
                mincached=max(0, config.DB_POOL_MIN),
                maxcached=max(config.DB_POOL_MIN, config.DB_POOL_MAX),
                maxconnections=max(config.DB_POOL_MIN, config.DB_POOL_MAX),
                blocking=True,
                ping=1,
                host=config.DB_HOST,
                port=config.DB_PORT,
                user=config.DB_USER,
                password=config.DB_PASSWORD,
                database=config.DB_NAME,
                charset='utf8mb4',
                connect_timeout=10,
                read_timeout=30,
                write_timeout=30,
                cursorclass=pymysql.cursors.DictCursor,
            )
        self._init_sqlite()
    
    def _sqlite_connect(self):
        """SQLite 连接：统一开启 WAL + busy_timeout，避免并发写锁报错。"""
        conn = sqlite3.connect(config.SQLITE_DB_PATH, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_sqlite(self):
        """初始化 SQLite 数据库"""
        if not self.use_mysql:
            conn = self._sqlite_connect()
            try:
                # WAL 是持久化设置：写入数据库文件后后续连接自动生效
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
                conn.commit()
            finally:
                conn.close()

    @contextmanager
    def get_connection(self):
        """获取数据库连接（上下文管理器）"""
        if self.use_mysql:
            conn = self._mysql_pool.connection()
        else:
            conn = self._sqlite_connect()

        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
    
    @contextmanager
    def get_cursor(self):
        """获取数据库游标（上下文管理器）"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            try:
                yield cursor
            finally:
                cursor.close()

    @contextmanager
    def transaction(self, immediate=False):
        """显式事务：异常回滚，成功提交。SQLite 可 BEGIN IMMEDIATE 提前抢占写锁。"""
        if self.use_mysql:
            conn = self._mysql_pool.connection()
        else:
            conn = self._sqlite_connect()
        try:
            if self.use_mysql:
                try:
                    conn.begin()
                except Exception:
                    pass
            elif immediate:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError:
                    conn.execute("BEGIN")
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()
    
    def _adapt_sql(self, sql):
        """业务 SQL 统一使用 ? 占位；MySQL(pymysql) 需要 %s。

        只替换引号字符串之外的 ?，避免把 LIKE '%?%' 之类的字面量误改成占位符。
        """
        if not self.use_mysql or "?" not in sql:
            return sql
        out = []
        quote = None
        for ch in sql:
            if quote:
                out.append(ch)
                if ch == quote:
                    quote = None
            elif ch in ("'", '"', "`"):
                quote = ch
                out.append(ch)
            elif ch == "?":
                out.append("%s")
            else:
                out.append(ch)
        return "".join(out)

    @staticmethod
    def _exec(cursor, sql, params=None):
        """无参数时不传 args：pymysql 仅在 args 非 None 时做 % 格式化，
        否则 SQL 里的字面量 %（如 LIKE '%定制%'）会被当成格式化符而报错。"""
        if params:
            cursor.execute(sql, params)
        else:
            cursor.execute(sql)

    def execute(self, sql, params=None):
        """执行 SQL 语句"""
        sql = self._adapt_sql(sql)
        with self.get_cursor() as cursor:
            self._exec(cursor, sql, params)
            return cursor.lastrowid

    def execute_rowcount(self, sql, params=None):
        """执行写语句并返回受影响行数（用于原子的 compare-and-set）。"""
        sql = self._adapt_sql(sql)
        with self.get_cursor() as cursor:
            self._exec(cursor, sql, params)
            return cursor.rowcount

    def fetchone(self, sql, params=None):
        """查询单条记录"""
        sql = self._adapt_sql(sql)
        with self.get_cursor() as cursor:
            self._exec(cursor, sql, params)
            row = cursor.fetchone()
            if row is None:
                return None
            # 统一转为字典，兼容 sqlite3.Row 和 pymysql.DictCursor
            if hasattr(row, 'keys'):
                return dict(row)
            return row

    def fetchall(self, sql, params=None):
        """查询多条记录"""
        sql = self._adapt_sql(sql)
        with self.get_cursor() as cursor:
            self._exec(cursor, sql, params)
            rows = cursor.fetchall()
            # 统一转为字典列表，兼容 sqlite3.Row 和 pymysql.DictCursor
            if rows and hasattr(rows[0], 'keys'):
                return [dict(r) for r in rows]
            return rows
    
    def init_tables(self):
        """初始化数据库表（所有迁移均可重复执行）"""
        if self.use_mysql:
            self._init_mysql_tables()
        else:
            self._init_sqlite_tables()
        self._migrate_roles()
        self._migrate_user_profile()
        self._migrate_limits_bonus()
        self._migrate_level_scaling()
        self._migrate_custom_limits()
        self._migrate_user_traffic()
        self._migrate_risk_control()
        self._migrate_node_meta()
        self._migrate_node_features()
        self._migrate_proxy_protocol()
        self._migrate_install_tickets()
        self._migrate_certificates()
        self._migrate_background_and_heartbeat()
        self._migrate_realname()
        self._migrate_server_orders()
        self._migrate_email_codes()
        self._migrate_tunnels()
        self._migrate_traffic()
        self._migrate_node_approval()
        self._migrate_node_audit()
        self._migrate_user_cascade()
        self._migrate_orphan_tunnels()
        self._migrate_performance_indexes()

    # ---- schema introspection (make migrations idempotent) -----------------


# 全局数据库实例
db = Database()
