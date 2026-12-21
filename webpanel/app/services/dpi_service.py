"""流量风控：处理节点 DPI 上报的可疑加密流量标记。

处置策略（按同一隧道 7 天内的累计命中次数）：
  第 1 次  notified  仅标记并通知管理员
  第 2 次  disabled  自动停用该隧道（客户端无法再获取配置）
  第 3 次+ banned    临时封禁账号 24 小时并发送邮件警告
"""
import math
import threading
from datetime import datetime, timedelta

from app.database import db
from . import email_service

ESCALATION_DAYS = 7
BAN_HOURS = 24
DEDUPE_SECONDS = 60

_VERDICTS = {
    "tls_no_sni": "TLS 握手缺少 SNI",
    "tls_bad_sni": "TLS SNI 异常",
    "tls_malformed": "TLS 握手异常",
    "high_entropy": "高熵加密流量",
    "udp_entropy": "UDP 高熵流量",
}
_REASONS = {
    "tls_no_sni": "ClientHello 未携带 SNI，疑似隐藏真实目标",
    "tls_bad_sni": "SNI 不是正常域名，疑似伪装或随机域名",
    "tls_malformed": "记录层像 TLS 但握手无法解析，疑似伪 TLS 代理",
    "high_entropy": "非 TLS 且载荷熵值很高，疑似加密代理隧道",
    "udp_entropy": "UDP 载荷熵值很高，疑似代理/VPN 流量",
}


def _now():
    return datetime.utcnow()


def _stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _clean(value, limit):
    return str(value or "").strip()[:limit]


def _normalize(item):
    if not isinstance(item, dict):
        return None
    try:
        port = int(item.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if not 1 <= port <= 65535:
        return None
    verdict = _clean(item.get("verdict"), 32)
    if not verdict:
        return None
    try:
        entropy = float(item.get("entropy") or 0)
    except (TypeError, ValueError):
        entropy = 0.0
    if not math.isfinite(entropy):
        entropy = 0.0
    return {
        "port": port,
        "peer": _clean(item.get("peer"), 64),
        "verdict": verdict,
        "reason": _clean(item.get("reason") or _REASONS.get(verdict, ""), 64),
        "entropy": round(max(0.0, min(entropy, 8.0)), 2),
        "sni": _clean(item.get("sni"), 255),
    }


def _find_tunnel(node_id, port):
    return db.fetchone(
        "SELECT tunnel_id, user_id, name FROM tunnels "
        "WHERE (node_id = ? OR backup_node_id = ?) AND remote_port = ? "
        "ORDER BY CASE WHEN node_id = ? THEN 0 ELSE 1 END, id DESC LIMIT 1",
        (node_id, node_id, port, node_id))


def _count_recent(tunnel_id, days=ESCALATION_DAYS):
    cutoff = _stamp(_now() - timedelta(days=days))
    row = db.fetchone(
        "SELECT COUNT(*) AS n FROM traffic_flags "
        "WHERE tunnel_id = ? AND created_at >= ?",
        (tunnel_id, cutoff))
    try:
        return int(row.get("n") or 0)
    except (TypeError, ValueError):
        return 0


def _dedupe_hit(node_id, item):
    cutoff = _stamp(_now() - timedelta(seconds=DEDUPE_SECONDS))
    row = db.fetchone(
        "SELECT id FROM traffic_flags WHERE node_id = ? AND port = ? AND peer = ? "
        "AND verdict = ? AND created_at >= ? ORDER BY id DESC LIMIT 1",
        (node_id, item["port"], item["peer"], item["verdict"], cutoff))
    return row is not None


def _admin_emails():
    try:
        rows = db.fetchall(
            "SELECT email FROM users WHERE role = 'admin' AND email IS NOT NULL AND email != ''")
    except Exception:  # noqa: BLE001
        return []
    return [r.get("email") for r in rows if r.get("email")]


def _send_async(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def _notify_admins(node_id, tunnel, item):
    if not email_service.is_configured():
        return
    emails = _admin_emails()
    if not emails:
        return
    title = "检测到可疑加密流量"
    intro = (
        "节点 %s 的远程端口 %d 命中规则「%s」。\n"
        "对端：%s\n隧道：%s\n熵值：%.2f\nSNI：%s\n\n"
        "这是该隧道 7 天内的第 1 次命中，已自动标记，暂不影响用户。"
        % (node_id, item["port"], _VERDICTS.get(item["verdict"], item["verdict"]),
           item["peer"] or "-", (tunnel or {}).get("name") or "-",
           item["entropy"], item["sni"] or "-"))
    for addr in emails:
        try:
            email_service.send_system_mail(addr, "【绫音FRP】可疑加密流量告警", title, intro)
        except Exception:  # noqa: BLE001
            continue


def _warn_user(addr, tunnel, until):
    if not addr or not email_service.is_configured():
        return
    try:
        email_service.send_system_mail(
            addr,
            "【绫音FRP】流量风控警告：账号已被临时限制",
            "账号已被临时限制",
            "隧道「%s」在 7 天内第 3 次命中可疑加密流量检测，账号已被临时限制至 %s。"
            % ((tunnel or {}).get("name") or "-", until),
            warning="如你认为这是误判，请联系管理员说明用途；请勿继续将节点用于未经许可的加密代理/VPN 等用途。")
    except Exception:  # noqa: BLE001
        pass


def handle_flag(node_id, item):
    """处理一条节点上报；返回实际执行的动作（notified/disabled/banned）。"""
    item = _normalize(item)
    if not item:
        return None
    if _dedupe_hit(node_id, item):
        return None

    tunnel = _find_tunnel(node_id, item["port"])
    tunnel_id = str((tunnel or {}).get("tunnel_id") or "")
    user_id = (tunnel or {}).get("user_id")
    prior = _count_recent(tunnel_id) if tunnel_id else 0

    if prior <= 0:
        action = "notified"
    elif prior == 1:
        action = "disabled"
    else:
        action = "banned"

    db.execute(
        "INSERT INTO traffic_flags "
        "(node_id, user_id, tunnel_id, port, peer, verdict, reason, entropy, sni, action, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (node_id, user_id, tunnel_id, item["port"], item["peer"], item["verdict"],
         item["reason"], item["entropy"], item["sni"], action, _stamp(_now())))

    if action == "notified":
        _send_async(_notify_admins, node_id, tunnel, item)
    elif action == "disabled" and tunnel_id:
        db.execute("UPDATE tunnels SET disabled = 1 WHERE tunnel_id = ?", (tunnel_id,))
    elif action == "banned" and user_id:
        from .user_service import user_service
        until = user_service.ban_for_hours(user_id, BAN_HOURS)
        row = db.fetchone("SELECT email FROM users WHERE id = ?", (user_id,))
        _send_async(_warn_user, (row or {}).get("email"), tunnel, until)
    return action


def recent(limit=100):
    try:
        limit = int(limit or 100)
    except (TypeError, ValueError):
        limit = 100
    limit = max(1, min(limit, 500))
    rows = db.fetchall(
        "SELECT f.*, u.username AS username, t.name AS tunnel_name "
        "FROM traffic_flags f LEFT JOIN users u ON u.id = f.user_id "
        "LEFT JOIN tunnels t ON t.tunnel_id = f.tunnel_id "
        "ORDER BY f.id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def stats():
    row = db.fetchone(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN action = 'disabled' THEN 1 ELSE 0 END) AS disabled, "
        "SUM(CASE WHEN action = 'banned' THEN 1 ELSE 0 END) AS banned "
        "FROM traffic_flags")
    row = row or {}

    def num(v):
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0

    return {"total": num(row.get("total")),
            "disabled": num(row.get("disabled")),
            "banned": num(row.get("banned"))}


def reenable(tunnel_id):
    row = db.fetchone("SELECT disabled FROM tunnels WHERE tunnel_id = ?", (tunnel_id,))
    if not row or not int(row.get("disabled") or 0):
        return False
    db.execute("UPDATE tunnels SET disabled = 0 WHERE tunnel_id = ?", (tunnel_id,))
    return True
