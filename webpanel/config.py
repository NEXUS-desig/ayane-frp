"""
配置文件 - 集中管理所有配置项
"""
import os
import re
import secrets
import sys
import tempfile
import threading
from contextlib import contextmanager
from dotenv import load_dotenv

_DEFAULT_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
ENV_PATH = _DEFAULT_ENV_PATH
# 兼容旧名称
env_path = ENV_PATH

# 加载 .env 文件
load_dotenv(ENV_PATH)


def _env_int(name, default):
    """读取整数环境变量；空值或非法值回退默认值，避免启动直接崩溃。"""
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return int(default)
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return int(default)


def _env_float(name, default):
    """读取浮点环境变量；空值、非法值或非有限值回退默认值。"""
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return float(default)
    if value != value or value in (float("inf"), float("-inf")):
        return float(default)
    return value


class Config:
    """应用配置类"""
    
    # Flask 配置
    SECRET_KEY = os.environ.get('SECRET_KEY', '')
    if not SECRET_KEY or SECRET_KEY == 'your_secret_key_here':
        import secrets
        SECRET_KEY = secrets.token_hex(32)
    
    PERMANENT_SESSION_LIFETIME = 30 * 24 * 60 * 60  # 30天
    
    # 数据库配置
    USE_MYSQL = os.environ.get('USE_MYSQL', 'false').lower() == 'true'
    DB_HOST = os.environ.get('DB_HOST', 'localhost')
    DB_PORT = int(os.environ.get('DB_PORT', '3306'))
    DB_USER = os.environ.get('DB_USER', 'root')
    DB_PASSWORD = os.environ.get('DB_PASSWORD', '')
    DB_NAME = os.environ.get('DB_NAME', 'frp_panel')
    DB_POOL_MIN = int(os.environ.get('DB_POOL_MIN', '2'))
    DB_POOL_MAX = int(os.environ.get('DB_POOL_MAX', '20'))
    
    # SQLite 配置
    SQLITE_DB_PATH = os.path.join(os.path.dirname(__file__), 'frp_panel.db')
    REQUIRE_REALNAME = os.environ.get('REQUIRE_REALNAME', 'false').lower() == 'true'
    # 实名认证自动核验（阿里云市场等 AppCode 接口）
    # 购买接口后把「请求地址 + AppCode + 参数名」填到 .env；留空则保持人工审核
    REALNAME_API_URL = os.environ.get('REALNAME_API_URL', '')
    REALNAME_API_APPCODE = os.environ.get('REALNAME_API_APPCODE', '')
    REALNAME_API_METHOD = os.environ.get('REALNAME_API_METHOD', 'POST').upper()
    REALNAME_API_NAME_FIELD = os.environ.get('REALNAME_API_NAME_FIELD', 'name')
    REALNAME_API_ID_FIELD = os.environ.get('REALNAME_API_ID_FIELD', 'idcard')
    REALNAME_API_TIMEOUT = int(os.environ.get('REALNAME_API_TIMEOUT', '8'))
    REALNAME_API_SUCCESS_FIELD = os.environ.get('REALNAME_API_SUCCESS_FIELD', '')
    REALNAME_API_SUCCESS_VALUES = os.environ.get(
        'REALNAME_API_SUCCESS_VALUES', '1,01,true,success,一致,匹配,核验通过')
    REALNAME_API_FAIL_VALUES = os.environ.get(
        'REALNAME_API_FAIL_VALUES', '2,02,false,不一致,不匹配')
    CHECKIN_POINTS_MIN = int(os.environ.get('CHECKIN_POINTS_MIN', '1'))
    CHECKIN_POINTS_MAX = int(os.environ.get('CHECKIN_POINTS_MAX', '2000'))
    SERVER_PLAN_NAME = os.environ.get('SERVER_PLAN_NAME', '2H2G NAT 服务器')
    SERVER_PLAN_SPEC = os.environ.get(
        'SERVER_PLAN_SPEC', '2 核 CPU / 2G 内存 / 20G 硬盘 / 5Mbps / NAT 共享 IP / 不限端口 / 电信')
    SERVER_PLAN_POINTS = int(os.environ.get('SERVER_PLAN_POINTS', '20000'))
    SERVER_PLAN_DURATION = os.environ.get('SERVER_PLAN_DURATION', '1 个月')
    
    # FRP 默认配置
    # 留空时由 Config.get_auth_token() 生成强随机 Token 并持久化到 webpanel/.env，
    # 所有捐赠节点共享同一个 Token（离线自动回源/备用节点要求两端 Token 一致）。
    # 如需与已有 frps 配置保持一致，可显式填写。
    DEFAULT_AUTH_TOKEN = os.environ.get('DEFAULT_AUTH_TOKEN', '')
    DEFAULT_SERVER_PORT = int(os.environ.get('DEFAULT_SERVER_PORT', '7000'))
    DEFAULT_DASHBOARD_PORT = int(os.environ.get('DEFAULT_DASHBOARD_PORT', '7500'))
    # 捐赠节点 frps 的 HTTP/HTTPS 域名回源端口（0 表示关闭；域名隧道依赖这两个端口）
    VHOST_HTTP_PORT = _env_int('VHOST_HTTP_PORT', 80)
    VHOST_HTTPS_PORT = _env_int('VHOST_HTTPS_PORT', 443)

    # 面板配置
    PANEL_PORT = int(os.environ.get('PANEL_PORT', '3592'))
    PANEL_HOST = os.environ.get('PANEL_HOST', '0.0.0.0')
    DEBUG = os.environ.get('DEBUG', 'false').lower() == 'true'
    # 面板公网访问地址（捐赠节点安装脚本默认面板地址；留空则回退为当前访问地址）
    PUBLIC_PANEL_URL = os.environ.get('PUBLIC_PANEL_URL', '').strip().rstrip('/')
    # 受信反代地址（逗号分隔）：仅当直连对端在此列表内时才采信 X-Forwarded-For/Proto/Host
    TRUSTED_PROXIES = os.environ.get('TRUSTED_PROXIES', '127.0.0.1,::1,::ffff:127.0.0.1')

    # Cloudflare DNS 自动回源（HTTP/HTTPS 自定义域名隧道主节点离线时切换 A 记录到备用节点）
    CLOUDFLARE_API_TOKEN = os.environ.get('CLOUDFLARE_API_TOKEN', '')
    CLOUDFLARE_ZONE_ID = os.environ.get('CLOUDFLARE_ZONE_ID', '')
    FAILOVER_CHECK_INTERVAL = max(1, _env_int('FAILOVER_CHECK_INTERVAL', 30))
    # 节点心跳每 10 秒一次；超过该秒数视为离线（与节点在线判定保持一致）
    NODE_OFFLINE_SECONDS = max(1, _env_int('NODE_OFFLINE_SECONDS', 35))

    # 捐赠节点安装票据有效期（秒，默认 1800 = 30 分钟）
    NODE_INSTALL_TICKET_TTL = max(1, _env_int('NODE_INSTALL_TICKET_TTL', 1800))
    # 节点延迟后台探测：间隔（秒）与单节点 TCP 连接超时（秒）
    NODE_LATENCY_INTERVAL = max(1, _env_int('NODE_LATENCY_INTERVAL', 60))
    LATENCY_TIMEOUT = max(0.1, _env_float('LATENCY_TIMEOUT', 3.0))
    # 管理员上传的 SSL 证书目录（默认 <webpanel>/data/certs，权限 0700）
    CERTS_DIR = (os.environ.get('CERTS_DIR', '').strip()
                 or os.path.join(os.path.dirname(__file__), 'data', 'certs'))
    
    # 运行与运维
    # 首次启动创建默认管理员 admin 的初始密码；留空则在首次建库时随机生成并打印一次
    ADMIN_DEFAULT_PASSWORD = os.environ.get('ADMIN_DEFAULT_PASSWORD', '')
    PANEL_VERSION = os.environ.get('CLOUDFRP_VERSION', '1.1.0')
    CLOUDFRP_CERT_PATH = os.environ.get('CLOUDFRP_CERT_PATH', '')
    NODE_REGISTER_RATE = int(os.environ.get('NODE_REGISTER_RATE', '5') or 5)
    FRPS_BIN = os.environ.get('FRPS_BIN', '')
    # 节点系统用户限速（Mbit/s），生成安装脚本时的默认值
    NODE_USER_SPEED = int(os.environ.get('NODE_USER_SPEED', '10'))
    # 启动器免验证码签名密钥（留空则由 SECRET_KEY 派生）
    CLIENT_SIGN_KEY = os.environ.get('CLIENT_SIGN_KEY', 'chuanyun-launcher-v1')

    # 日志配置
    LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO')
    LOG_DIR = os.path.join(os.path.dirname(__file__), 'logs')

    @staticmethod
    def get_auth_token(env_path=None, env=None):
        """获取所有捐赠节点共享的 FRP Token（见模块级 get_auth_token）。"""
        return get_auth_token(env_path=env_path, env=env)


_AUTH_TOKEN_LOCK = threading.Lock()
_AUTH_TOKEN_MEMORY = {}
_ENV_TOKEN_RE = re.compile(
    r'^[ \t]*(?:export[ \t]+)?DEFAULT_AUTH_TOKEN[ \t]*=[ \t]*(.*?)[ \t]*\r?$', re.M)


def _resolve_env_path(override=None):
    if override:
        return os.path.abspath(str(override))
    default_abs = os.path.abspath(_DEFAULT_ENV_PATH)
    for name in ("ENV_PATH", "env_path", "_ENV_PATH"):
        candidate = globals().get(name)
        if candidate and os.path.abspath(str(candidate)) != default_abs:
            return os.path.abspath(str(candidate))
    return default_abs


def _unquote_env_value(value):
    value = str(value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    return value


def _read_env_token(path):
    try:
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
    except OSError:
        return ""
    match = _ENV_TOKEN_RE.search(content)
    if not match:
        return ""
    raw = match.group(1)
    if raw and raw[0] not in ("'", '"'):
        raw = raw.split("#", 1)[0]
    return _unquote_env_value(raw)


@contextmanager
def _env_file_lock(path):
    """跨进程文件锁（<env>.lock，0600）。锁文件不可创建时退化为仅进程内锁。"""
    lock_path = path + ".lock"
    fd = None
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        yield
        return
    locked = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                try:
                    if os.fstat(fd).st_size == 0:
                        os.write(fd, b"\0")
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                    locked = True
                except OSError:
                    locked = False
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
                locked = True
        except (ImportError, OSError):
            locked = False
        yield
    finally:
        if fd is not None:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass


def _write_env_token_locked(path, token):
    """在已持有文件锁的前提下，原子写入 Token 到 .env（不存在则创建，权限 0600）。"""
    if not path:
        return False
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if not os.path.isdir(directory):
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError:
            return False
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                content = fh.read()
        except OSError:
            return False
    else:
        content = ""
    line = "DEFAULT_AUTH_TOKEN=%s" % token
    if _ENV_TOKEN_RE.search(content):
        new_content = _ENV_TOKEN_RE.sub(lambda _m: line, content, count=1)
    else:
        if content and not content.endswith("\n"):
            content += "\n"
        new_content = content + line + "\n"
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".env.tmp-", dir=directory)
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fd = None
                fh.write(new_content)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        os.replace(tmp, path)
        tmp = None
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except OSError:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


def _persist_env_token(path, token):
    """把 Token 写入 .env（更新已有行或追加；不存在则创建）；写前持文件锁。"""
    if not path:
        return False
    with _env_file_lock(path):
        return _write_env_token_locked(path, token)


def _sync_memory_token(token):
    """生成/读取 Token 后同步到内存配置，避免同进程后续读取再次生成。"""
    _cfg = globals().get("config")
    if _cfg is not None:
        try:
            setattr(_cfg, "DEFAULT_AUTH_TOKEN", token)
        except Exception:
            pass
    try:
        Config.DEFAULT_AUTH_TOKEN = token
    except Exception:
        pass


def _warn_persist_failure(path):
    message = (
        "[!] 无法把 DEFAULT_AUTH_TOKEN 持久化到 %s：当前仅保存在进程内存中，"
        "面板重启后会重新生成，届时已有节点需重新执行安装脚本或手动把 Token 写入该文件。"
        "请检查目录/文件写权限，或预先在 .env 中显式配置 DEFAULT_AUTH_TOKEN。"
        % path
    )
    print(message, file=sys.stderr, flush=True)


def get_auth_token(env_path=None, env=None):
    """返回共享的强随机 FRP Token。

    1. 显式传入 env / 内存中 config.DEFAULT_AUTH_TOKEN 非空时直接使用；
    2. 否则读取 .env 中已有的 DEFAULT_AUTH_TOKEN（上次生成并持久化的值）；
    3. 仍为空则生成 secrets.token_hex(24)：在进程内锁 + 跨进程文件锁保护下
       原子写回 .env（不存在则创建，权限 0600），并同步更新内存中的
       config.DEFAULT_AUTH_TOKEN，避免每次重启重复生成不同 Token；
    4. 若 .env 确实不可写：打印醒目警告并保留进程内存 Token（同进程内一致），
       但重启后会重新生成，需修复权限或手动配置 DEFAULT_AUTH_TOKEN。
    """
    if env is not None and str(env.get("DEFAULT_AUTH_TOKEN") or "").strip():
        return str(env.get("DEFAULT_AUTH_TOKEN")).strip()
    _cfg = globals().get("config") or Config
    configured = str(getattr(_cfg, "DEFAULT_AUTH_TOKEN", "") or "").strip()
    if configured:
        return configured
    path = _resolve_env_path(env_path)
    token = _read_env_token(path)
    if token:
        if env is None:
            _sync_memory_token(token)
        return token
    with _AUTH_TOKEN_LOCK:
        with _env_file_lock(path):
            token = _read_env_token(path)
            if token:
                if env is None:
                    _sync_memory_token(token)
                return token
            cached = _AUTH_TOKEN_MEMORY.get(path)
            if cached:
                if not _write_env_token_locked(path, cached):
                    _warn_persist_failure(path)
                if env is None:
                    _sync_memory_token(cached)
                return cached
            token = secrets.token_hex(24)
            persisted = _write_env_token_locked(path, token)
            if not persisted:
                _warn_persist_failure(path)
            _AUTH_TOKEN_MEMORY[path] = token
            if env is None:
                _sync_memory_token(token)
            return token


# 全局配置实例
config = Config()
