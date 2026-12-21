"""面板数据容灾：SQLite 自动快照、手动备份、在线恢复。"""
import glob
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time

from config import config

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BACKUP_DIR = os.path.join(ROOT, "backups")
# 保留策略：自动快照（auto）8 份（6 小时一次，约覆盖 2 天）；手动/恢复前等其余备份合计 8 份
AUTO_KEEP = 8
OTHER_KEEP = 8
KEEP = AUTO_KEEP  # 兼容旧常量
_BACKUP_NAME_RE = re.compile(r"^cloudfrp-(.+)-(\d{8}-\d{6})\.db$")
DATA_DIR = os.path.join(ROOT, "data")
VACUUM_STAMP = os.path.join(DATA_DIR, "last_vacuum")
VACUUM_INTERVAL = 24 * 3600
_lock = threading.RLock()
_maintenance_lock = threading.Lock()
_maintenance_count = 0
MAINTENANCE = False  # 恢复期间为 True，写请求被拒绝
_started = False


def _require_sqlite():
    if config.USE_MYSQL:
        raise RuntimeError("当前使用 MySQL，请在服务器上用 mysqldump 备份/恢复")


def ensure_dir():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    return BACKUP_DIR


def _stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _enter_maintenance():
    """恢复期间开启维护模式（带引用计数，支持并发恢复安全嵌套/退出）。"""
    global MAINTENANCE, _maintenance_count
    with _maintenance_lock:
        _maintenance_count += 1
        MAINTENANCE = True


def _exit_maintenance():
    global MAINTENANCE, _maintenance_count
    with _maintenance_lock:
        _maintenance_count = max(0, _maintenance_count - 1)
        MAINTENANCE = _maintenance_count > 0


def create_backup(prefix="manual"):
    """用 SQLite VACUUM INTO 生成紧凑一致快照，返回文件路径。

    写临时文件到 BACKUP_DIR 内再原子 os.replace 到最终文件名，避免半成品
    快照与残留临时文件；VACUUM INTO 同时去除已删除 traffic_samples 留下的空闲页。
    """
    _require_sqlite()
    ensure_dir()
    with _lock:
        name = "cloudfrp-%s-%s.db" % (prefix, _stamp())
        path = os.path.join(BACKUP_DIR, name)
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                prefix=".cloudfrp-tmp-", suffix=".db", dir=BACKUP_DIR)
            os.close(fd)
            # VACUUM INTO 要求目标文件不存在
            os.remove(tmp_path)
            src = sqlite3.connect(config.SQLITE_DB_PATH, timeout=15)
            try:
                src.execute("PRAGMA busy_timeout = 15000")
                src.execute("VACUUM INTO ?", (tmp_path,))
            finally:
                src.close()
            os.replace(tmp_path, path)
            tmp_path = None
        except Exception:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise
        prune()
        return path


def _vacuum_stamp_path():
    """允许测试/运维单独覆盖 VACUUM_STAMP 或 DATA_DIR。"""
    default_stamp = os.path.join(ROOT, "data", "last_vacuum")
    if VACUUM_STAMP != default_stamp:
        return VACUUM_STAMP
    return os.path.join(DATA_DIR, "last_vacuum")


def _last_vacuum_ts():
    try:
        with open(_vacuum_stamp_path(), encoding="utf-8") as fh:
            return float(fh.read().strip() or 0)
    except (OSError, ValueError):
        return 0.0


def _mark_vacuum(ts=None):
    """持久化最近一次主库 VACUUM 时间，避免每次重启都重复 VACUUM。"""
    path = _vacuum_stamp_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("%.0f\n" % (time.time() if ts is None else ts))
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def vacuum_main_db(force=False):
    """对主库执行 VACUUM（默认按持久化时间戳每日最多一次）；返回是否执行。"""
    _require_sqlite()
    with _lock:
        now = time.time()
        if not force and now - _last_vacuum_ts() < VACUUM_INTERVAL:
            return False
        conn = sqlite3.connect(config.SQLITE_DB_PATH, timeout=15, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout = 15000")
            conn.execute("VACUUM")
        finally:
            conn.close()
        _mark_vacuum(now)
        return True


def _backup_prefix(path):
    """从 cloudfrp-<prefix>-YYYYMMDD-HHMMSS.db 提取前缀。"""
    name = os.path.basename(path)
    match = _BACKUP_NAME_RE.match(name)
    if match:
        return match.group(1)
    stem = name[len("cloudfrp-"):-3] if name.startswith("cloudfrp-") and name.endswith(".db") else name
    idx = stem.rfind("-")
    return stem[:idx] if idx > 0 else stem


def _safe_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:  # 含 FileNotFoundError：排序期间文件被删除
        return -1.0


def prune(keep=None):
    """按前缀分组保留备份：auto 保留 AUTO_KEEP 份，其余前缀合计保留 OTHER_KEEP 份。

    - `keep` 非空时作为所有前缀的统一上限（兼容旧调用）；
    - 排序时容错文件已消失（getmtime FileNotFoundError）。
    """
    try:
        files = glob.glob(os.path.join(BACKUP_DIR, "cloudfrp-*.db"))
    except OSError:
        return
    auto_files = []
    other_files = []
    for path in files:
        if _backup_prefix(path) == "auto":
            auto_files.append(path)
        else:
            other_files.append(path)
    auto_limit = keep if keep is not None else AUTO_KEEP
    other_limit = keep if keep is not None else OTHER_KEEP
    for group, limit in ((auto_files, auto_limit), (other_files, other_limit)):
        try:
            group.sort(key=lambda p: (_safe_mtime(p), p), reverse=True)
        except Exception:  # noqa: BLE001 - 排序异常不阻塞备份
            continue
        for old in group[limit:]:
            try:
                os.remove(old)
            except OSError:
                pass


def list_backups():
    ensure_dir()
    items = []
    try:
        paths = glob.glob(os.path.join(BACKUP_DIR, "cloudfrp-*.db"))
        paths.sort(key=lambda p: (_safe_mtime(p), p), reverse=True)
    except OSError:
        return items
    for path in paths:
        try:
            stat = os.stat(path)
        except OSError:
            continue
        items.append({
            "name": os.path.basename(path),
            "size": stat.st_size,
            "mtime": int(stat.st_mtime),
        })
    return items


def validate_backup(path):
    """校验上传文件确实是本面板的 SQLite 数据库。返回 (ok, message)。"""
    try:
        if os.path.getsize(path) < 4096:
            return False, "备份文件过小，不是有效数据库"
        conn = sqlite3.connect(path)
        try:
            check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                return False, "数据库完整性校验失败"
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"users", "tunnels", "nodes"}
            missing = required - tables
            if missing:
                return False, "缺少数据表：" + ", ".join(sorted(missing))
            # 校验核心列，防止恢复结构不兼容的库导致面板启动后全部 500
            for table, cols in (
                    ("users", {"id", "username", "password"}),
                    ("tunnels", {"tunnel_id", "user_id"}),
                    ("nodes", {"node_id", "host", "port"})):
                have = {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)}
                lack = cols - have
                if lack:
                    return False, "%s 表缺少必要字段：%s" % (table, ", ".join(sorted(lack)))
        finally:
            conn.close()
        return True, "ok"
    except sqlite3.DatabaseError:
        return False, "不是有效的 SQLite 数据库"
    except OSError:
        return False, "无法读取备份文件"


def restore_backup(path):
    """在线恢复备份：原子替换主库（兼容不同 page_size），恢复前自动生成 pre-restore 快照。

    整个恢复过程持有 `_lock`（RLock，允许内部 create_backup 重入）与维护模式；
    先在目标库同目录构造全新的临时 SQLite 文件（`src.backup(tmp)` 对空库总是成功，
    不受 page_size 不一致影响），再 `os.replace` 原子替换主库，避免 `src.backup(dst)`
    在页大小不同或中途失败时损坏现有的主库连接/文件。
    """
    _require_sqlite()
    ok, message = validate_backup(path)
    if not ok:
        return False, message
    _enter_maintenance()
    tmp_path = None
    try:
        with _lock:
            try:
                pre = create_backup("pre-restore")
            except Exception as exc:  # noqa: BLE001
                return False, "恢复失败：无法生成恢复前快照：%s" % exc

            main_db = config.SQLITE_DB_PATH
            main_dir = os.path.dirname(os.path.abspath(main_db)) or "."
            try:
                src = sqlite3.connect(path, timeout=15)
                try:
                    src.execute("PRAGMA busy_timeout = 15000")
                    fd, tmp_path = tempfile.mkstemp(
                        prefix=".restore-", suffix=".db", dir=main_dir)
                    os.close(fd)
                    # 新建的空文件作为 SQLite 目标库，page_size 自动跟随备份文件
                    tmp_conn = sqlite3.connect(tmp_path, timeout=15)
                    try:
                        src.backup(tmp_conn)
                        tmp_conn.commit()
                        check = tmp_conn.execute("PRAGMA integrity_check").fetchone()
                        if not check or check[0] != "ok":
                            return False, "恢复失败：备份写入临时库后完整性校验失败（恢复前快照：%s）" % os.path.basename(pre)
                    finally:
                        tmp_conn.close()
                finally:
                    src.close()

                # 替换前尽量把旧主库的 WAL 合并回主文件，随后清理旧 sidecar
                try:
                    old = sqlite3.connect(main_db, timeout=15)
                    try:
                        old.execute("PRAGMA busy_timeout = 15000")
                        old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    finally:
                        old.close()
                except sqlite3.DatabaseError:
                    pass
                try:
                    if os.path.isfile(main_db):
                        shutil.copymode(main_db, tmp_path)
                except OSError:
                    pass
                os.replace(tmp_path, main_db)
                tmp_path = None
                for suffix in ("-wal", "-shm"):
                    try:
                        os.remove(main_db + suffix)
                    except OSError:
                        pass
                try:
                    conn = sqlite3.connect(main_db, timeout=15)
                    try:
                        conn.execute("PRAGMA journal_mode = WAL")
                        conn.commit()
                    finally:
                        conn.close()
                except sqlite3.DatabaseError:
                    pass
            except (sqlite3.DatabaseError, OSError) as exc:
                return False, "恢复失败：%s（恢复前快照：%s）" % (
                    exc, os.path.basename(pre))
            finally:
                if tmp_path:
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

            # 恢复旧库后补齐新增字段（仍持有 _lock 与维护模式，避免并发写入）
            try:
                from app.database import db
                db.init_tables()
            except Exception as exc:  # noqa: BLE001
                print("[!] 恢复后迁移失败: %s" % exc)
            return True, "恢复完成，恢复前快照：%s" % os.path.basename(pre)
    finally:
        _exit_maintenance()


def start_backup_scheduler():
    """每 6 小时自动快照一次（auto 前缀保留 AUTO_KEEP 份）；主库 VACUUM 每日最多一次（持久化）。"""
    global _started
    if _started or config.USE_MYSQL:
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            try:
                path = create_backup("auto")
                print("[backup] 自动快照: %s" % path)
            except Exception as exc:  # noqa: BLE001
                print("[!] 自动备份失败: %s" % exc)
            try:
                if vacuum_main_db():
                    print("[backup] 主库 VACUUM 完成")
            except sqlite3.OperationalError as exc:
                print("[!] 主库 VACUUM 跳过（数据库繁忙）: %s" % exc)
            except Exception as exc:  # noqa: BLE001
                print("[!] 主库 VACUUM 失败: %s" % exc)
            time.sleep(6 * 3600)

    threading.Thread(target=loop, daemon=True, name="cloudfrp-backup").start()
