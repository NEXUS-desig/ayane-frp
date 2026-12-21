"""节点注册 / 审核 / 元数据。"""
import re
import secrets

from app.database import db
from .node_features import extract_features
from .node_validators import _valid_host
from config import config


class RegistryMixin:
    @staticmethod
    def _is_admin(username):
        from app.services.user_service import UserService
        return UserService.is_admin(username)
    """节点服务类"""

    @staticmethod
    def generate_node_token():
        """生成节点 Token"""
        return secrets.token_hex(16)

    @staticmethod
    def get_node_by_id(node_id):
        """通过ID获取节点"""
        return db.fetchone('SELECT * FROM nodes WHERE node_id = ?', (node_id,))

    @classmethod
    def register_node(cls, node_id, data):
        """
        注册/更新节点
        返回: (success: bool, message: str, node_token: str|None)
        """
        node_id = str(node_id or "").strip()
        if not node_id or len(node_id) > 64:
            return False, '节点 ID 无效', None
        if node_id.lower() == 'auto':
            return False, '节点 ID 不能使用保留值 auto', None
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]{0,63}', node_id):
            return False, '节点 ID 格式无效（仅允许字母、数字、点、下划线、连字符，且不能以点或连字符开头）', None
        data = data or {}

        host = str(data.get('host') or '').strip()
        if not _valid_host(host):
            return False, '节点地址 host 格式无效', None
        try:
            port = int(data.get('port', 7001))
        except (TypeError, ValueError):
            return False, '节点端口必须为整数', None
        if port < 1 or port > 65535:
            return False, '节点端口必须在 1-65535 之间', None

        name = re.sub(r'[\x00-\x1f\x7f]', '', str(data.get('name') or '')).strip()[:100]
        if not name:
            name = f'节点-{node_id[:8]}'
        donated_by = re.sub(r'[\x00-\x1f\x7f]', '',
                            str(data.get('donated_by') or name or '匿名')).strip()[:100]
        auth_token = str(data.get('auth_token') or '').strip()
        # auth_token 会写入其他用户下载的 frpc TOML/INI，必须限制字符集，
        # 防止未认证注册者通过换行/引号注入配置。
        if auth_token and (len(auth_token) > 128
                           or not re.match(r'^[A-Za-z0-9._\-]+$', auth_token)):
            return False, 'auth_token 含不安全字符（仅允许字母、数字、点、下划线、连字符）', None

        existing = cls.get_node_by_id(node_id)

        features, ferr = extract_features(data, existing=existing, parse_fn=cls.parse_port_spec)
        if ferr:
            return False, ferr, None

        if existing:
            # 节点已存在：必须先通过 node_token 认证，避免任意请求劫持节点
            from .node_validators import token_matches
            if not token_matches(data.get('node_token'), existing.get('node_token')):
                return False, '节点已存在，请提供有效的 node_token 以更新', None
            # 保留 node_token / approved / audit_status / status 等既有状态
            db.execute('''
                UPDATE nodes SET
                    host = ?, port = ?, auth_token = ?, name = ?, donated_by = ?,
                    region = ?, bandwidth_mbps = ?, admin_port = ?, allowed_ports = ?,
                    expires_at = ?, is_overseas = ?,
                    is_donated = 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE node_id = ?
            ''', (host, port, auth_token, name, donated_by,
                  features['region'], features['bandwidth_mbps'], features['admin_port'],
                  features['allowed_ports'], features['expires_at'], features['is_overseas'],
                  node_id))
            return True, '节点更新成功', str(existing.get('node_token') or '')
        else:
            # 新建节点：approved=0 / audit_status=pending（等待管理员审核），所有注册节点均为捐赠节点
            node_token = cls.generate_node_token()
            try:
                db.execute('''
                    INSERT INTO nodes
                    (node_id, name, host, port, auth_token, node_token, donated_by, status,
                     approved, is_donated, audit_status,
                     region, bandwidth_mbps, admin_port, allowed_ports, expires_at, is_overseas)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'offline', 0, 1, 'pending', ?, ?, ?, ?, ?, ?)
                ''', (node_id, name, host, port, auth_token, node_token, donated_by,
                      features['region'], features['bandwidth_mbps'], features['admin_port'],
                      features['allowed_ports'], features['expires_at'], features['is_overseas']))
            except Exception as exc:
                # 并发注册同一 node_id：唯一约束冲突时按已存在处理
                if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                    return False, '节点已存在，请提供有效的 node_token 以更新', None
                print("[!] 节点注册写入失败: %s" % exc)
                return False, '节点注册失败，请稍后重试', None
            return True, '节点注册成功，等待管理员审核', node_token

    @classmethod
    def approve_node(cls, node_id, approved, audit_status=None):
        """管理员审核节点：通过 / 驳回 / 重置待审核。

        取消或驳回审核时立即停用引用该节点的隧道（主/备用），并保留审核状态供
        配置/安装脚本入口复核拒绝；回源线程下一轮会按审核状态自动回切 DNS。
        """
        node = cls.get_node_by_id(node_id)
        if not node:
            return False, '节点不存在'
        status = str(audit_status or '').strip().lower()
        if status not in ('pending', 'approved', 'rejected'):
            status = 'approved' if approved else 'rejected'
        approved_val = 1 if status == 'approved' else 0
        try:
            with db.transaction(immediate=True) as conn:
                cur = conn.cursor()
                adapt = db._adapt_sql
                cur.execute(adapt(
                    "UPDATE nodes SET approved = ?, audit_status = ?, "
                    "updated_at = CURRENT_TIMESTAMP WHERE node_id = ?"),
                    (approved_val, status, node_id))
                if approved_val == 0:
                    cur.execute(adapt(
                        "UPDATE tunnels SET status = 'stopped' "
                        "WHERE node_id = ? OR backup_node_id = ?"),
                        (node_id, node_id))
        except Exception as exc:  # noqa: BLE001
            print("[!] 更新节点审核状态失败: %s" % exc)
            return False, '更新审核状态失败：%s' % exc

        messages = {
            'approved': '节点已通过审核',
            'rejected': '节点已驳回，相关隧道已停用',
            'pending': '节点已重置为待审核，相关隧道已停用',
        }
        return True, messages.get(status, '节点审核状态已更新')

    @classmethod
    def delete_node(cls, node_id, username):
        """删除节点（单事务）：清理该节点隧道、解除其他隧道的备用引用并清理流量采样。"""
        if not cls._is_admin(username):
            return False, '权限不足，只有管理员可以删除节点'

        node = cls.get_node_by_id(node_id)
        if not node:
            return False, '节点不存在'

        own_ids = []
        backup_ids = []
        removed_tunnels = 0
        cleared_backups = 0
        try:
            with db.transaction(immediate=True) as conn:
                cur = conn.cursor()
                adapt = db._adapt_sql
                cur.execute(adapt("SELECT tunnel_id FROM tunnels WHERE node_id = ?"),
                            (node_id,))
                own_ids = [str(r["tunnel_id"]) for r in cur.fetchall()]
                cur.execute(adapt(
                    "SELECT tunnel_id FROM tunnels WHERE backup_node_id = ? "
                    "AND (node_id IS NULL OR node_id != ?)"), (node_id, node_id))
                backup_ids = [str(r["tunnel_id"]) for r in cur.fetchall()]
                cur.execute(adapt("DELETE FROM tunnels WHERE node_id = ?"), (node_id,))
                removed_tunnels = max(0, int(cur.rowcount or 0))
                cur.execute(adapt(
                    "UPDATE tunnels SET backup_node_id = NULL WHERE backup_node_id = ? "
                    "AND (node_id IS NULL OR node_id != ?)"), (node_id, node_id))
                cleared_backups = max(0, int(cur.rowcount or 0))
                cur.execute(adapt("DELETE FROM traffic_samples WHERE node_id = ?"),
                            (node_id,))
                cur.execute(adapt("DELETE FROM nodes WHERE node_id = ?"), (node_id,))
                if int(cur.rowcount or 0) <= 0:
                    raise LookupError("node gone")
        except LookupError:
            return False, '节点不存在或已被删除'
        except Exception as exc:  # noqa: BLE001
            print("[!] 删除节点失败: %s" % exc)
            return False, '节点删除失败：%s' % exc

        try:
            from .node_presence import forget_sample_state
            forget_sample_state(node_id)
        except Exception:
            pass
        try:
            from . import failover_service
            failover_service.forget_tunnels(own_ids)
            if backup_ids:
                failover_service.recover_tunnels(backup_ids)
            failover_service.forget_node(node_id)
        except Exception as exc:  # noqa: BLE001
            print("[!] 清理节点回源状态失败: %s" % exc)

        message = '节点删除成功，已清理关联隧道 %d 条' % removed_tunnels
        if cleared_backups:
            message += '，已解除 %d 条隧道的备用节点引用' % cleared_backups
        return True, message

    @classmethod
    def update_meta(cls, node_id, data, username=None, *legacy_args):
        """更新节点元数据（部分更新：仅更新请求中出现的字段）。

        兼容旧调用：update_meta(node_id, description, allowed_ports, username)。
        """
        if not isinstance(data, dict):
            legacy_desc = data
            legacy_allowed = username if username is not None else ""
            actor = legacy_args[0] if legacy_args else None
            data = {"description": legacy_desc, "allowed_ports": legacy_allowed}
            username = actor
        if not cls._is_admin(username):
            return False, "权限不足"
        node = cls.get_node_by_id(node_id)
        if not node:
            return False, "节点不存在"
        features, ferr = extract_features(data, existing=node, parse_fn=cls.parse_port_spec)
        if ferr:
            return False, ferr
        desc = str(node.get("description") or "").strip()[:200]
        if "description" in data:
            desc = str(data.get("description") or "").strip()[:200]
        try:
            db.execute(
                "UPDATE nodes SET description = ?, region = ?, bandwidth_mbps = ?, "
                "admin_port = ?, allowed_ports = ?, expires_at = ?, is_overseas = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE node_id = ?",
                (desc, features["region"], features["bandwidth_mbps"],
                 features["admin_port"], features["allowed_ports"],
                 features["expires_at"], features["is_overseas"], node_id))
        except Exception as exc:  # noqa: BLE001
            print("[!] 节点信息写入失败: %s" % exc)
            return False, "节点信息保存失败，请检查数据库字段"
        return True, "节点信息已更新"

    @classmethod
    def update_name(cls, node_id, new_name, username):
        """修改节点名称"""
        if not cls._is_admin(username):
            return False, '仅管理员可修改节点名称'
        
        if not new_name or not new_name.strip():
            return False, '节点名称不能为空'

        cleaned = re.sub(r'[\x00-\x1f\x7f]', '', str(new_name)).strip()[:100]
        if not cleaned:
            return False, '节点名称不能为空'
        if any(ch in cleaned for ch in '"\'`\\$;&|<>'):
            return False, '节点名称包含不安全字符'

        node = cls.get_node_by_id(node_id)
        if not node:
            return False, '节点不存在'

        db.execute('UPDATE nodes SET name = ?, updated_at = CURRENT_TIMESTAMP WHERE node_id = ?',
                   (cleaned, node_id))
        return True, '节点名称修改成功'

    @staticmethod
    def parse_port_spec(spec):
        """解析 "10000-20000,30000" → [(10000,20000),(30000,30000)]，非法抛 ValueError。"""
        ranges = []
        for part in str(spec or "").split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                a, b = part.split("-", 1)
                a, b = int(a), int(b)
            else:
                a = b = int(part)
            if not (1 <= a <= 65535 and 1 <= b <= 65535 and a <= b):
                raise ValueError(part)
            ranges.append((a, b))
        return ranges

