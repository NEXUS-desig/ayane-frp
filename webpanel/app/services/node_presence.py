"""节点心跳、在线判定、隧道状态同步与统计。"""
import math
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from app.database import db
from config import config
from .node_features import apply_feature_defaults, is_expired

# 心跳每 10 秒一次，但时序采样（折线图）每 60 秒落一条即可，避免 traffic_samples
# 在 7 天保留期内堆积近百条/节点的数据（同时拖大数据库与自动备份）。
_SAMPLE_INTERVAL = 60.0
_SAMPLE_RETENTION_DAYS = 7
_SAMPLE_STATE_CAP = 4096
_sample_lock = threading.Lock()
# 值为最近一次成功写入采样的 time.monotonic()；缺失表示尚未采样（首次心跳必采样）
_last_sample_at = {}


def _sample_cutoff(days=_SAMPLE_RETENTION_DAYS):
    """与 SQLite CURRENT_TIMESTAMP / MySQL DATETIME 兼容的 UTC 截止时间字符串。"""
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        '%Y-%m-%d %H:%M:%S')


def forget_sample_state(node_id):
    """删除节点时清理采样节流状态，避免内存字典无限增长/残留。"""
    with _sample_lock:
        _last_sample_at.pop(str(node_id), None)


def reset_sample_state():
    """清空采样节流状态（测试/热重置用）。"""
    with _sample_lock:
        _last_sample_at.clear()


def _prune_sample_state_locked():
    """清理已不存在节点的节流记录；极端情况下按最旧时间截断。"""
    if len(_last_sample_at) <= 1024:
        return
    try:
        rows = db.fetchall("SELECT node_id FROM nodes")
        present = {str(r.get("node_id")) for r in rows or [] if r.get("node_id") is not None}
        for key in [k for k in _last_sample_at if k not in present]:
            _last_sample_at.pop(key, None)
    except Exception:
        pass
    if len(_last_sample_at) > _SAMPLE_STATE_CAP:
        ordered = sorted(_last_sample_at.items(), key=lambda item: item[1])
        for key, _ts in ordered[:len(_last_sample_at) - _SAMPLE_STATE_CAP // 2]:
            _last_sample_at.pop(key, None)


class PresenceMixin:
    @staticmethod
    def get_all_nodes():
        """获取所有节点"""
        nodes = db.fetchall('SELECT * FROM nodes ORDER BY created_at DESC')
        # 每个节点当前处于 running 状态的隧道数
        running_by_node = {}
        try:
            for row in db.fetchall(
                    "SELECT node_id, COUNT(*) AS cnt FROM tunnels WHERE status = 'running' "
                    "GROUP BY node_id"):
                running_by_node[str(row.get("node_id") or "")] = int(row.get("cnt") or 0)
        except Exception:
            running_by_node = {}
        result = []
        for node in nodes:
            node_dict = dict(node)
            # 在线判定：优先用 epoch 秒（与数据库时区无关），兼容旧数据
            age = None
            hb_ts = node.get("last_heartbeat_ts")
            if hb_ts not in (None, ""):
                try:
                    age = time.time() - float(hb_ts)
                except (TypeError, ValueError):
                    age = None
            last_heartbeat = node.get('last_heartbeat')
            if age is None and last_heartbeat:
                if isinstance(last_heartbeat, str):
                    try:
                        last_heartbeat = datetime.fromisoformat(last_heartbeat.replace('Z', '+00:00'))
                    except Exception:
                        last_heartbeat = None
                if last_heartbeat:
                    # SQLite CURRENT_TIMESTAMP 是 UTC，统一按 UTC 比较
                    if last_heartbeat.tzinfo is None:
                        last_heartbeat = last_heartbeat.replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - last_heartbeat).total_seconds()
            node_dict['heartbeat_age'] = int(max(0, age)) if age is not None else None
            offline_seconds = max(1, int(getattr(config, 'NODE_OFFLINE_SECONDS', 30) or 30))
            node_dict = apply_feature_defaults(node_dict)
            online = age is not None and age < offline_seconds
            # 过期节点视为不可用：即使仍有心跳也按离线展示，不参与在线统计/建隧道
            if node_dict['expired']:
                online = False
            node_dict['status'] = 'online' if online else 'offline'
            audit = str(node.get('audit_status') or '').strip().lower()
            if audit not in ('pending', 'approved', 'rejected'):
                audit = 'approved' if int(node.get('approved') or 0) else 'pending'
            node_dict['audit_status'] = audit
            
            # 构建统计信息
            node_dict['stats'] = {
                'cpu_usage': node.get('cpu_usage', 0) or 0,
                'memory_usage': node.get('memory_usage', 0) or 0,
                'upload_speed': node.get('upload_speed', 0) or 0,
                'download_speed': node.get('download_speed', 0) or 0,
                'total_upload': node.get('total_upload', 0) or 0,
                'total_download': node.get('total_download', 0) or 0,
                'daily_upload': node.get('daily_upload', 0) or 0,
                'daily_download': node.get('daily_download', 0) or 0,
                'client_count': node.get('client_count', 0) or 0
            }
            node_dict['running_tunnels'] = running_by_node.get(node.get('node_id'), 0)
            result.append(node_dict)
        return result

    @staticmethod
    def _sanitize_stats(stats):
        """心跳统计清洗：强制数值、有限值、非负。"""
        stats = stats or {}

        def num(key, integer=False):
            try:
                v = float(stats.get(key, 0))
            except (TypeError, ValueError):
                v = 0.0
            if not math.isfinite(v) or v < 0:
                v = 0.0
            return int(v) if integer else v

        return {
            'cpu_usage': num('cpu_usage'),
            'memory_usage': num('memory_usage'),
            'upload_speed': num('upload_speed'),
            'download_speed': num('download_speed'),
            'total_upload': num('total_upload', integer=True),
            'total_download': num('total_download', integer=True),
            'client_count': num('client_count', integer=True),
        }

    @classmethod
    def update_heartbeat(cls, node_id, node_token, stats, running_proxies=None, proxy_traffic=None):
        """
        更新节点心跳 — 需验证 node_token
        running_proxies: None = 客户端未上报（不动隧道状态）；列表 = frps 当前已注册的 proxy 名
        返回: True / 'invalid_token' / 'not_found' / False
        """
        node = cls.get_node_by_id(node_id)
        if not node:
            return 'not_found'

        # 验证 node_token（常量时间比较，避免时序侧信道；按字节比较以兼容任意 Unicode 输入）
        from .node_validators import token_matches
        if not token_matches(node_token, node.get('node_token')):
            return 'invalid_token'

        if not isinstance(stats, dict):
            stats = {}
        stats = cls._sanitize_stats(stats)

        # 检查是否需要重置每日流量（SQLite CURRENT_TIMESTAMP 为 UTC，日期同样用 UTC）
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        daily_upload = max(int(node.get('daily_upload') or 0), 0)
        daily_download = max(int(node.get('daily_download') or 0), 0)

        if node.get('last_reset_date') != today:
            daily_upload = 0
            daily_download = 0

        # 计算今日流量增量
        old_total_upload = max(int(node.get('total_upload') or 0), 0)
        old_total_download = max(int(node.get('total_download') or 0), 0)
        new_total_upload = stats['total_upload']
        new_total_download = stats['total_download']

        if new_total_upload > old_total_upload:
            daily_upload += (new_total_upload - old_total_upload)
        if new_total_download > old_total_download:
            daily_download += (new_total_download - old_total_download)

        db.execute('''
            UPDATE nodes SET
                status = 'online',
                last_heartbeat = CURRENT_TIMESTAMP,
                last_heartbeat_ts = ?,
                cpu_usage = ?, memory_usage = ?,
                upload_speed = ?, download_speed = ?,
                total_upload = ?, total_download = ?,
                client_count = ?,
                daily_upload = ?, daily_download = ?,
                last_reset_date = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE node_id = ?
        ''', (
            time.time(),
            stats['cpu_usage'],
            stats['memory_usage'],
            stats['upload_speed'],
            stats['download_speed'],
            new_total_upload,
            new_total_download,
            stats['client_count'],
            daily_upload,
            daily_download,
            today,
            node_id
        ))

        # 时序采样（折线图数据源），每节点每 60 秒最多一条；
        # 首次心跳（无记录）必定采样；仅在 INSERT 成功后才更新时间戳（失败下次重试）。
        with _sample_lock:
            now_mono = time.monotonic()
            last_sample = _last_sample_at.get(node_id)
            if last_sample is None or now_mono - last_sample >= _SAMPLE_INTERVAL:
                try:
                    db.execute(
                        "INSERT INTO traffic_samples (node_id, up_speed, down_speed, cpu_usage, memory_usage, client_count) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (node_id,
                         stats['upload_speed'],
                         stats['download_speed'],
                         stats['cpu_usage'],
                         stats['memory_usage'],
                         stats['client_count']))
                except Exception as exc:  # noqa: BLE001 - 采样失败不能拖垮心跳
                    print("[!] 写入节点流量采样失败: %s" % exc)
                else:
                    _last_sample_at[node_id] = now_mono
                    try:
                        # 使用 Python 计算的 UTC 截止时间（? 参数），SQLite/MySQL 通用
                        db.execute(
                            "DELETE FROM traffic_samples WHERE sampled_at < ?",
                            (_sample_cutoff(),))
                    except Exception as exc:  # noqa: BLE001
                        print("[!] 清理过期流量采样失败: %s" % exc)
                _prune_sample_state_locked()

        # 节点上报了 frps 当前 proxy 列表 → 同步该节点下隧道的在线状态
        # 未审核/已撤销/已过期的节点不允许把隧道重新标记为 running（立即失效）。
        approved = bool(int(node.get('approved') or 0))
        usable = approved and not is_expired(node.get('expires_at'))
        if running_proxies is not None:
            if usable:
                cls._sync_tunnel_statuses(node_id, running_proxies)
            else:
                try:
                    db.execute("UPDATE tunnels SET status = 'stopped' WHERE node_id = ?",
                               (node_id,))
                except Exception:
                    pass
        if usable and isinstance(proxy_traffic, dict) and proxy_traffic:
            cls._update_proxy_traffic(node_id, proxy_traffic)
        return True

    @staticmethod
    def _sync_tunnel_statuses(node_id, names):
        """按 frps 实际注册的 proxy 名更新隧道状态。

        frpc 生成的 proxy 名是 "<用户token>.<隧道名>"（配置里有 user = token），
        所以同时接受纯隧道名和带前缀的名字，避免错判离线。
        主/备用节点都可能上报 proxy：同时匹配 node_id 与 backup_node_id。
        """
        reported = set()
        if not isinstance(names, (list, tuple)):
            names = []
        for raw in names[:500]:
            value = str(raw or "").strip()
            if value and len(value) <= 200 and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value):
                reported.add(value)
        try:
            rows = db.fetchall(
                "SELECT t.tunnel_id, t.name, t.node_id, t.backup_node_id, u.token, "
                "p.approved AS primary_approved, "
                "p.expires_at AS primary_expires_at, "
                "p.last_heartbeat_ts AS primary_hb_ts, "
                "p.last_heartbeat AS primary_hb "
                "FROM tunnels t "
                "LEFT JOIN users u ON u.id = t.user_id "
                "LEFT JOIN nodes p ON p.node_id = t.node_id "
                "WHERE t.node_id = ? OR t.backup_node_id = ?",
                (node_id, node_id))
            from . import failover_service
            for row in rows:
                name = str(row.get("name") or "")
                token = str(row.get("token") or "").strip()
                keys = {name}
                if token:
                    keys.add(token + "." + name)
                if keys & reported:
                    status = "running"
                else:
                    primary_id = str(row.get("node_id") or "")
                    is_primary_reporting = primary_id == str(node_id)
                    if not is_primary_reporting:
                        # 备用节点上报空列表时，只有主节点确实离线（备用才是当前入口）才置 stopped，
                        # 否则备用 frps 空载的心跳会把主节点上正在运行的隧道误标为离线。
                        primary_node = {
                            "approved": row.get("primary_approved"),
                            "expires_at": row.get("primary_expires_at"),
                            "last_heartbeat_ts": row.get("primary_hb_ts"),
                            "last_heartbeat": row.get("primary_hb"),
                        }
                        if failover_service._node_online(primary_node):
                            continue
                    status = "stopped"
                db.execute("UPDATE tunnels SET status = ? WHERE tunnel_id = ?",
                           (status, row.get("tunnel_id")))
        except Exception as exc:  # noqa: BLE001 - 状态同步失败不能拖垮心跳
            print("[!] 同步隧道在线状态失败: %s" % exc)

    @classmethod
    def get_stats(cls):
        """获取节点统计：仅统计已审核节点；客户端/流量只汇总在线且已审核节点。"""
        nodes = cls.get_all_nodes()
        approved = [n for n in nodes if int(n.get('approved') or 0) == 1]
        online = [n for n in approved if n.get('status') == 'online']
        online_count = len(online)
        total_clients = sum(int((n.get('stats') or {}).get('client_count') or 0) for n in online)
        total_upload = sum(int((n.get('stats') or {}).get('total_upload') or 0) for n in online)
        total_download = sum(int((n.get('stats') or {}).get('total_download') or 0) for n in online)

        return {
            'total_nodes': len(approved),
            'online_nodes': online_count,
            'offline_nodes': len(approved) - online_count,
            'total_clients': total_clients,
            'total_upload': total_upload,
            'total_download': total_download
        }


# 全局服务实例

