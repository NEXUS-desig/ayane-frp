"""
隧道服务 - 处理隧道相关的业务逻辑
"""
import ipaddress
import random
import re
import secrets
from datetime import datetime
from app.database import db
from config import config
from .node_features import is_expired
from .node_guards import _safe_frp_token

VALID_TUNNEL_TYPES = ("tcp", "udp", "http", "https")
_HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)"
                      r"(\.[A-Za-z0-9-]{1,63}(?<!-))*$")
_CONFIG_NAME_BAD_RE = re.compile(r'["\\\[\]\r\n\t]')
_DOMAIN_SAFE_RE = re.compile(r"^(?:\*\.)?[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
_TOKEN_SAFE_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


def _config_safe_name(value):
    """渲染 TOML/INI 用的隧道名：去掉控制字符与引号/反斜杠/方括号，兼容历史脏数据。"""
    text = "".join(ch for ch in str(value or "") if ord(ch) >= 32 and ord(ch) != 127)
    text = _CONFIG_NAME_BAD_RE.sub("_", text).strip()[:100]
    return text or "tunnel"


def _config_safe_domain(value):
    text = str(value or "").strip().lower().rstrip(".")
    if len(text) <= 253 and ".." not in text and _DOMAIN_SAFE_RE.match(text):
        return text
    return ""


def _config_safe_server(value):
    text = str(value or "").strip()
    if text and _valid_host(text) and all(33 <= ord(ch) < 127 for ch in text):
        return text
    return "127.0.0.1"


def _config_safe_token(value):
    text = "".join(ch for ch in str(value or "").strip() if ch.isalnum() or ch in "._-")
    return text[:128]


class TunnelUnavailableError(RuntimeError):
    """节点不存在/未通过审核（或审核被撤销），隧道当前不可用。"""


class TunnelConfigError(RuntimeError):
    """FRP Token 等面板配置错误导致无法生成配置。"""


def _valid_host(value, allow_localhost=True):
    """local_ip / node host: 接受 IP 字面量或合法主机名。"""
    value = (value or "").strip()
    if not value or len(value) > 253:
        return False
    if allow_localhost and value.lower() == "localhost":
        return True
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        pass
    return bool(_HOST_RE.match(value))


def _parse_port(value, field, required=True):
    """端口统一为 1..65535 的整数，返回 (port|None, error|None)。"""
    if value is None or value == "":
        if required:
            return None, f'{field}不能为空'
        return None, None
    if isinstance(value, bool):
        return None, f'{field}必须为 1-65535 的整数'
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None, f'{field}必须为 1-65535 的整数'
    if port < 1 or port > 65535:
        return None, f'{field}必须为 1-65535 的整数'
    return port, None


def _normalize_type(value):
    t = (value or "tcp").strip().lower()
    return t


class TunnelService:
    """隧道服务类"""
    
    @staticmethod
    def generate_tunnel_id():
        """生成隧道ID（毫秒时间戳 + 3 位随机后缀，降低并发碰撞概率）"""
        return "%d%03d" % (int(datetime.now().timestamp() * 1000), random.randint(0, 999))
    
    @staticmethod
    def stop_all(user_id):
        """停止该用户的所有隧道"""
        db.execute(
            "UPDATE tunnels SET status = 'stopped' WHERE user_id = ?",
            (user_id,)
        )

    @staticmethod
    def get_user_tunnels(user_id):
        """获取用户的所有隧道"""
        return db.fetchall('''
            SELECT t.*, n.host as node_host, n.port as node_port,
                   n.name as node_name,
                   bn.name as backup_node_name, bn.host as backup_node_host,
                   bn.port as backup_node_port
            FROM tunnels t
            LEFT JOIN nodes n ON t.node_id = n.node_id
            LEFT JOIN nodes bn ON t.backup_node_id = bn.node_id
            WHERE t.user_id = ?
            ORDER BY t.created_at DESC
        ''', (user_id,))
    
    @staticmethod
    def is_disabled(user_id, tunnel_id):
        """隧道是否被流量风控停用。"""
        row = db.fetchone(
            "SELECT disabled FROM tunnels WHERE tunnel_id = ? AND user_id = ?",
            (tunnel_id, user_id))
        try:
            return bool(row and int(row.get("disabled") or 0))
        except (TypeError, ValueError):
            return False

    @staticmethod
    def get_tunnel_by_id(tunnel_id, user_id=None):
        """通过ID获取隧道"""
        if user_id:
            return db.fetchone(
                'SELECT * FROM tunnels WHERE tunnel_id = ? AND user_id = ?',
                (tunnel_id, user_id)
            )
        return db.fetchone('SELECT * FROM tunnels WHERE tunnel_id = ?', (tunnel_id,))
    
    @staticmethod
    def _check_node_ports(node_id, remote_port):
        """节点配置了 allowed_ports 时，远程端口必须落在范围内。"""
        if not node_id or node_id == "auto" or remote_port is None:
            return True, None
        try:
            from .node_service import node_service
            node = node_service.get_node_by_id(node_id)
            spec = str((node or {}).get("allowed_ports") or "").strip()
            if not spec:
                return True, None
            port = int(remote_port)
            for start, end in node_service.parse_port_spec(spec):
                if start <= port <= end:
                    return True, None
            return False, "端口不在该节点允许范围内（%s）" % spec
        except Exception:
            return True, None

    @staticmethod
    def _check_node_exists(node_id):
        """非 auto 的节点必须存在于 nodes 表（节点被删除后不再允许新建隧道）"""
        if not node_id or node_id == 'auto':
            return True, None
        node = db.fetchone('SELECT node_id FROM nodes WHERE node_id = ?', (node_id,))
        if not node:
            return False, '所选节点不存在'
        return True, None

    @staticmethod
    def _check_node_approved(node_id):
        """非 auto 的节点必须存在、已通过审核且未过期"""
        if not node_id or node_id == 'auto':
            return True, None
        node = db.fetchone('SELECT approved, expires_at FROM nodes WHERE node_id = ?', (node_id,))
        if not node:
            return False, '所选节点不存在'
        if not int(node.get('approved') or 0):
            return False, '所选节点尚未通过管理员审核'
        if is_expired(node.get('expires_at')):
            return False, '所选节点已过期，请更换节点或联系管理员续期'
        return True, None

    @staticmethod
    def runtime_node_status(tunnel):
        """运行期复核主/备节点是否仍存在、已审核且未过期（审核撤销后立即失效）。"""
        tunnel = tunnel or {}
        node_id = str(tunnel.get('node_id') or '').strip()
        backup_id = str(tunnel.get('backup_node_id') or '').strip()
        backup_ok = False
        if backup_id:
            backup = db.fetchone(
                'SELECT approved, expires_at FROM nodes WHERE node_id = ?', (backup_id,))
            if not backup:
                return False, '备用节点已不存在，请重新编辑隧道'
            if not int(backup.get('approved') or 0):
                return False, '备用节点未通过管理员审核或审核已被取消，请重新编辑隧道'
            if is_expired(backup.get('expires_at')):
                return False, '备用节点已过期，请重新编辑隧道或联系管理员续期'
            backup_ok = True
        if node_id and node_id != 'auto':
            node = db.fetchone(
                'SELECT approved, expires_at FROM nodes WHERE node_id = ?', (node_id,))
            if not node:
                return False, '所选节点已不存在，请重新编辑隧道'
            if not int(node.get('approved') or 0):
                return False, '所选节点未通过管理员审核或审核已被取消，请联系管理员或更换节点'
            if is_expired(node.get('expires_at')) and not backup_ok:
                return False, '所选节点已过期，请更换节点或联系管理员续期'
        return True, None

    @classmethod
    def _validate_fields(cls, data, tunnel=None):
        """校验/归一化隧道字段（创建与更新共用）。

        返回 (fields:dict|None, error:str|None)。tunnel 非空时表示更新，
        未提供的字段沿用原值。
        """
        def pick(key, default=None):
            if key in data:
                return data.get(key)
            if tunnel is not None:
                return tunnel.get(key)
            return default

        ttype = _normalize_type(pick('type', 'tcp'))
        if ttype not in VALID_TUNNEL_TYPES:
            return None, '隧道类型必须为 tcp/udp/http/https'

        local_ip = str(pick('local_ip', '127.0.0.1') or '').strip()
        if not _valid_host(local_ip):
            return None, '本地地址格式无效（应为 IP 或主机名）'

        local_port, err = _parse_port(pick('local_port'), '本地端口', required=True)
        if err:
            return None, err

        # tcp/udp 必须有远程端口；http/https 可留空（使用自定义域名）
        remote_required = ttype in ('tcp', 'udp')
        remote_raw = pick('remote_port')
        if tunnel is not None and remote_raw in (None, ''):
            remote_required = False  # 更新时未传/留空则保持原值
            remote_raw = tunnel.get('remote_port')
        remote_port, err = _parse_port(remote_raw, '远程端口', required=remote_required)
        if err:
            return None, err

        name = str(pick('name', '') or '').strip()
        if len(name) > 100 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
            return None, '隧道名称格式无效'
        if any(ch in '"\\[]' for ch in name):
            return None, '隧道名称不能包含引号、反斜杠或方括号'
        if not name:
            name = (tunnel or {}).get('name') or '未命名隧道'

        domain = str(pick('custom_domain', '') or '').strip()
        if domain:
            check = domain[2:] if domain.startswith('*.') else domain
            if len(domain) > 253 or not _valid_host(check, allow_localhost=False):
                return None, '自定义域名格式无效'
            if ttype not in ('http', 'https'):
                return None, '自定义域名仅适用于 HTTP/HTTPS 隧道'
        else:
            domain = None

        node_id = pick('node_id') or (tunnel or {}).get('node_id') or 'auto'
        node_id = str(node_id).strip() or 'auto'
        if len(node_id) > 64:
            return None, '节点 ID 无效'

        backup_raw = pick('backup_node_id')
        backup_node_id = str(backup_raw or '').strip() or None
        if backup_node_id and len(backup_node_id) > 64:
            return None, '备用节点 ID 无效'

        if tunnel is not None and 'use_encryption' in data:
            enc = 1 if data.get('use_encryption') else 0
        elif tunnel is not None:
            enc = 1 if tunnel.get('use_encryption') else 0
        else:
            enc = 1 if data.get('use_encryption') else 0

        raw_proxy_protocol = pick('proxy_protocol', '')
        proxy_protocol = str(
            raw_proxy_protocol if raw_proxy_protocol is not None else '').strip().lower()
        if proxy_protocol in ('', 'none'):
            proxy_protocol = ''
        elif proxy_protocol not in ('v1', 'v2'):
            return None, 'proxy_protocol 仅支持空、v1、v2（或 none）'
        if proxy_protocol and ttype == 'http':
            return None, 'HTTP 类型隧道不支持 proxy_protocol（仅 tcp/udp/https 可用）'

        return {
            'name': name,
            'node_id': node_id,
            'type': ttype,
            'local_ip': local_ip,
            'local_port': local_port,
            'remote_port': remote_port,
            'use_encryption': enc,
            'custom_domain': domain,
            'backup_node_id': backup_node_id,
            'proxy_protocol': proxy_protocol,
        }, None

    @staticmethod
    def _check_backup_node(fields):
        """备用节点（离线自动回源）校验：仅 HTTP/HTTPS + 自定义域名可用。"""
        backup_id = (fields or {}).get('backup_node_id')
        if not backup_id:
            return True, None
        ttype = (fields or {}).get('type')
        if ttype not in ('http', 'https') or not (fields or {}).get('custom_domain'):
            return False, '备用节点（离线自动回源）仅适用于已设置自定义域名的 HTTP/HTTPS 隧道'
        if backup_id == 'auto':
            return False, '备用节点不存在'
        if backup_id == (fields or {}).get('node_id'):
            return False, '备用节点不能与主节点相同'
        node = db.fetchone('SELECT approved, expires_at FROM nodes WHERE node_id = ?', (backup_id,))
        if not node:
            return False, '备用节点不存在'
        if not int(node.get('approved') or 0):
            return False, '备用节点尚未通过管理员审核'
        if is_expired(node.get('expires_at')):
            return False, '备用节点已过期，请更换备用节点或联系管理员续期'
        return True, None

    @classmethod
    def create_tunnel(cls, user_id, data):
        """创建隧道"""
        data = dict(data or {})
        ttype = str(data.get("type") or "tcp").lower()
        if ttype in ("tcp", "udp") and not data.get("remote_port"):
            node_id = data.get("node_id")
            auto_port = cls.get_random_port(node_id if node_id not in (None, "", "auto") else None)
            if auto_port:
                data["remote_port"] = auto_port
        fields, err = cls._validate_fields(data)
        if err:
            return False, err

        ok, msg = cls._check_node_exists(fields['node_id'])
        if not ok:
            return False, msg
        ok, msg = cls._check_node_approved(fields['node_id'])
        if not ok:
            return False, msg
        ok, msg = cls._check_backup_node(fields)
        if not ok:
            return False, msg
        ok, msg = cls._check_node_ports(fields['node_id'], fields.get('remote_port'))
        if not ok:
            return False, msg
        if fields.get('backup_node_id'):
            ok, msg = cls._check_node_ports(fields['backup_node_id'], fields.get('remote_port'))
            if not ok:
                return False, msg

        # 会员/定制额度校验
        try:
            from .user_service import user_service
            user = user_service.get_by_id(user_id)
            limits = user_service.effective_limits(user)
            if limits.get("tunnel", 0) > 0:
                row = db.fetchone("SELECT COUNT(*) AS c FROM tunnels WHERE user_id = ?", (user_id,))
                if int(row.get("c") or 0) >= limits["tunnel"]:
                    return False, "已达到当前会员隧道上限（%d 条）" % limits["tunnel"]
            if fields.get("custom_domain") and limits.get("domain", 0) > 0:
                row = db.fetchone(
                    "SELECT COUNT(*) AS c FROM tunnels WHERE user_id = ? "
                    "AND custom_domain IS NOT NULL AND custom_domain != ''", (user_id,))
                if int(row.get("c") or 0) >= limits["domain"]:
                    return False, "已达到当前会员自定义域名上限（%d 个）" % limits["domain"]
        except Exception:
            pass

        remote_port = fields['remote_port']
        if remote_port is not None and cls.is_port_used(remote_port):
            return False, '该远程端口已被使用'

        adapt = db._adapt_sql
        last_error = None
        for _ in range(5):
            tunnel_id = cls.generate_tunnel_id()
            name = fields['name']
            if 'name' not in (data or {}) or not str(data.get('name') or '').strip():
                name = f'隧道-{tunnel_id[:8]}'
            try:
                with db.transaction(immediate=True) as conn:
                    cur = conn.cursor()
                    # 在写事务内复查端口占用，避免并发创建抢占同一端口
                    if remote_port is not None:
                        cur.execute(adapt("SELECT 1 AS x FROM tunnels WHERE remote_port = ? LIMIT 1"),
                                    (remote_port,))
                        if cur.fetchone() is not None:
                            return False, '该远程端口已被使用'
                    cur.execute(adapt('''
                        INSERT INTO tunnels
                        (user_id, tunnel_id, name, node_id, type, local_ip, local_port, remote_port, use_encryption, custom_domain, backup_node_id, proxy_protocol, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'stopped')
                    '''), (
                        user_id,
                        tunnel_id,
                        name,
                        fields['node_id'],
                        fields['type'],
                        fields['local_ip'],
                        fields['local_port'],
                        remote_port,
                        fields['use_encryption'],
                        fields['custom_domain'],
                        fields['backup_node_id'],
                        fields['proxy_protocol'],
                    ))
                return True, tunnel_id
            except Exception as e:
                last_error = e
                msg = str(e).lower()
                if "unique" in msg or "duplicate" in msg:
                    # tunnel_id 碰撞：换一个 ID 重试
                    continue
                print("[!] 创建隧道写入失败: %s" % e)
                return False, '创建隧道失败，请稍后重试'
        print("[!] 创建隧道多次 ID 碰撞: %s" % last_error)
        return False, '创建隧道失败，请稍后重试'
    
    @classmethod
    def delete_tunnel(cls, user_id, tunnel_id):
        """删除隧道"""
        tunnel = cls.get_tunnel_by_id(tunnel_id, user_id)
        if not tunnel:
            return False, '隧道不存在'
        
        db.execute('DELETE FROM tunnels WHERE tunnel_id = ? AND user_id = ?', (tunnel_id, user_id))
        try:
            from . import failover_service
            failover_service.forget_tunnel(tunnel_id)
        except Exception:
            pass
        return True, '隧道已删除'
    
    @classmethod
    def update_tunnel(cls, user_id, tunnel_id, data):
        """更新隧道"""
        tunnel = cls.get_tunnel_by_id(tunnel_id, user_id)
        if not tunnel:
            return False, '隧道不存在'

        data = data or {}
        fields, err = cls._validate_fields(data, tunnel)
        if err:
            return False, err

        ok, msg = cls._check_node_approved(fields['node_id'])
        if not ok:
            return False, msg
        ok, msg = cls._check_backup_node(fields)
        if not ok:
            return False, msg
        ok, msg = cls._check_node_ports(fields['node_id'], fields.get('remote_port'))
        if not ok:
            return False, msg
        if fields.get('backup_node_id'):
            ok, msg = cls._check_node_ports(fields['backup_node_id'], fields.get('remote_port'))
            if not ok:
                return False, msg

        # 未传 remote_port 时保持原端口；显式修改则检查占用
        new_port = fields['remote_port']
        if new_port is not None and new_port != tunnel['remote_port'] and cls.is_port_used(new_port, tunnel_id):
            return False, '新端口已被使用'

        db.execute('''
            UPDATE tunnels SET
                name = ?,
                node_id = ?,
                type = ?,
                local_ip = ?,
                local_port = ?,
                remote_port = ?,
                use_encryption = ?,
                custom_domain = ?,
                backup_node_id = ?,
                proxy_protocol = ?
            WHERE tunnel_id = ? AND user_id = ?
        ''', (
            fields['name'],
            fields['node_id'],
            fields['type'],
            fields['local_ip'],
            fields['local_port'],
            new_port,
            fields['use_encryption'],
            fields['custom_domain'],
            fields['backup_node_id'],
            fields['proxy_protocol'],
            tunnel_id,
            user_id
        ))
        try:
            relevant = ('node_id', 'type', 'custom_domain', 'backup_node_id', 'remote_port')
            if any(fields.get(k) != tunnel.get(k) for k in relevant):
                from . import failover_service
                failover_service.forget_tunnel(tunnel_id)
        except Exception:
            pass
        return True, '隧道已更新'
    
    @staticmethod
    def is_port_used(port, exclude_tunnel_id=None):
        """检查端口是否被使用"""
        if exclude_tunnel_id:
            result = db.fetchone(
                'SELECT id FROM tunnels WHERE remote_port = ? AND tunnel_id != ?',
                (port, exclude_tunnel_id)
            )
        else:
            result = db.fetchone('SELECT id FROM tunnels WHERE remote_port = ?', (port,))
        return result is not None
    
    @staticmethod
    def get_random_port(node_id=None):
        """获取随机可用端口；指定节点且配置了 allowed_ports 时只在范围内分配。"""
        ranges = None
        if node_id and node_id != "auto":
            try:
                node = db.fetchone("SELECT allowed_ports FROM nodes WHERE node_id = ?", (node_id,))
                spec = str((node or {}).get("allowed_ports") or "").strip()
                if spec:
                    from .node_service import node_service
                    ranges = node_service.parse_port_spec(spec)
            except Exception:
                ranges = None
        for _ in range(500):
            if ranges:
                start, end = random.choice(ranges)
                port = random.randint(start, end)
            else:
                port = random.randint(6000, 9000)
            if not TunnelService.is_port_used(port):
                return port
        if ranges:
            start, end = ranges[0]
            return random.randint(start, end)
        return random.randint(6000, 9000)
    
    @staticmethod
    def generate_config(user_id, tunnel_id, user_token):
        """生成FRP客户端配置；节点未审核/配置错误时抛出明确异常。"""
        tunnel = db.fetchone('''
            SELECT t.*, n.host as node_host, n.port as node_port, n.auth_token
            FROM tunnels t
            LEFT JOIN nodes n ON t.node_id = n.node_id
            WHERE t.tunnel_id = ? AND t.user_id = ?
        ''', (tunnel_id, user_id))

        if not tunnel:
            return None

        # 运行期复核审核状态：节点被撤销审核后立即拒绝下发配置/脚本
        ok, msg = TunnelService.runtime_node_status(tunnel)
        if not ok:
            raise TunnelUnavailableError(msg)

        # HTTP/HTTPS 自定义域名 + 备用节点：serverAddr 使用自定义域名，
        # 由 Cloudflare DNS 自动回源在主备节点间切换，frpc 控制连接随 DNS 一起迁移。
        raw_type = str(tunnel.get('type') or 'tcp').strip().lower()
        ttype = raw_type if raw_type in VALID_TUNNEL_TYPES else 'tcp'
        domain = _config_safe_domain(tunnel.get('custom_domain'))
        backup_node_id = str(tunnel.get('backup_node_id') or '').strip()
        failover_enabled = bool(
            backup_node_id and domain and ttype in ('http', 'https'))
        # 如果没有指定节点，使用默认配置
        if failover_enabled:
            server_addr = domain
        else:
            server_addr = _config_safe_server(tunnel.get('node_host'))
        try:
            server_port = int(tunnel.get('node_port') or 7000)
        except (TypeError, ValueError):
            server_port = 7000
        if not 1 <= server_port <= 65535:
            server_port = 7000
        # 渲染时再次清洗：兼容历史数据，避免把换行/引号写进 TOML/INI；
        # 节点未配置合法 Token 时回退到共享 Token（必须通过校验，绝不回退为空）。
        auth_token = _safe_frp_token(tunnel.get('auth_token'))
        if not auth_token:
            try:
                raw_shared = config.get_auth_token()
            except Exception as exc:  # noqa: BLE001
                raise TunnelConfigError("生成共享 FRP Token 失败：%s" % exc)
            auth_token = _safe_frp_token(raw_shared)
            if not auth_token:
                raise TunnelConfigError(
                    "DEFAULT_AUTH_TOKEN 配置包含不安全字符（仅允许字母、数字、点、下划线、连字符，1-128 位），请检查面板 .env")

        name = _config_safe_name(tunnel.get('name'))
        safe_user = _config_safe_token(user_token)
        local_ip = _config_safe_server(tunnel.get('local_ip'))
        try:
            local_port = int(tunnel.get('local_port') or 0)
        except (TypeError, ValueError):
            local_port = 0
        if not 1 <= local_port <= 65535:
            local_port = 1
        try:
            _rp_int = int(tunnel.get('remote_port') or 0)
        except (TypeError, ValueError):
            _rp_int = 0
        _rp = _rp_int if 1 <= _rp_int <= 65535 else None

        # 用户有效限速（管理员覆盖优先，否则有效会员等级；过期会员不再享受）
        speed = 0
        try:
            from .user_service import user_service
            u = db.fetchone(
                "SELECT bandwidth_limit, membership_level, membership_expiry "
                "FROM users WHERE id = ?", (user_id,))
            if u:
                speed = int(user_service.effective_speed(u) or 0)
        except Exception:
            speed = 0
        speed = max(0, min(speed, 100000))
        bw_toml = f'transport.bandwidthLimit = "{speed}MB"' + chr(10) if speed > 0 else ""
        bw_ini = f"bandwidth_limit = {speed}MB" + chr(10) if speed > 0 else ""

        domain_toml = ''
        domain_ini = ''
        if domain and ttype in ('http', 'https'):
            domain_toml = 'customDomains = ["' + domain + '"]' + chr(10)
            domain_ini = 'custom_domains = ' + domain + chr(10)

        remote_toml = f"remotePort = {_rp}" + chr(10) if _rp else ""
        remote_ini = f"remote_port = {_rp}" + chr(10) if _rp else ""

        use_encryption = 1 if str(tunnel.get('use_encryption', 0)).strip().lower() in ('1', 'true') else 0

        proxy_protocol = str(tunnel.get('proxy_protocol') or '').strip().lower()
        if proxy_protocol not in ('v1', 'v2'):
            proxy_protocol = ''
        proxy_toml = (f'transport.proxyProtocolVersion = "{proxy_protocol}"' + chr(10)
                      if proxy_protocol else "")
        proxy_ini = (f'proxy_protocol_version = {proxy_protocol}' + chr(10)
                     if proxy_protocol else "")

        # TOML 格式
        toml = f"""# FRP 客户端配置 - {name}
serverAddr = "{server_addr}"
serverPort = {server_port}
auth.token = "{auth_token}"
user = "{safe_user}"

[[proxies]]
name = "{name}"
type = "{ttype}"
localIP = "{local_ip}"
localPort = {local_port}
{remote_toml}transport.useEncryption = {str(bool(use_encryption)).lower()}
{proxy_toml}{bw_toml}{domain_toml}"""

        # INI 格式
        ini = f"""# FRP 客户端配置 - {name}
[common]
server_addr = {server_addr}
server_port = {server_port}
token = {auth_token}
user = {safe_user}

[{name}]
type = {ttype}
local_ip = {local_ip}
local_port = {local_port}
{remote_ini}use_encryption = {use_encryption}
{proxy_ini}{bw_ini}{domain_ini}"""

        return {'toml': toml, 'ini': ini}


# 全局服务实例
tunnel_service = TunnelService()
