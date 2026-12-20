"""积分兑换服务器：下单扣分、后台审批、驳回退分。"""
from datetime import datetime

from config import config
from app.database import db


def plan_info():
    return {
        "name": getattr(config, "SERVER_PLAN_NAME", "2H2G NAT 服务器"),
        "spec": getattr(config, "SERVER_PLAN_SPEC", "2 核 / 2G / 20G / 5Mbps / NAT / 不限端口"),
        "points": int(getattr(config, "SERVER_PLAN_POINTS", 20000)),
        "duration": getattr(config, "SERVER_PLAN_DURATION", "1 个月"),
    }


def _contact_snapshot(user):
    parts = []
    if user.get("email"):
        parts.append("邮箱: " + str(user.get("email")))
    if user.get("qq"):
        parts.append("QQ: " + str(user.get("qq")))
    if user.get("wechat"):
        parts.append("微信: " + str(user.get("wechat")))
    if user.get("phone"):
        parts.append("手机: " + str(user.get("phone")))
    return " | ".join(parts)


def purchase_status(user):
    """返回 (ok, message, missing_list)。购买条件：已绑定邮箱 + QQ/微信/手机号至少一个。"""
    missing = []
    if not (user.get("email") or "").strip():
        missing.append("邮箱")
    if not any((user.get(k) or "").strip() for k in ("qq", "wechat", "phone")):
        missing.append("QQ/微信/手机号")
    if missing:
        return False, "请先绑定" + "、".join(missing) + "后再兑换服务器", missing
    return True, "", []


def create_order(user_id):
    plan = plan_info()
    user = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
    if not user:
        return False, "用户不存在"
    ok, message, _missing = purchase_status(user)
    if not ok:
        return False, message
    pending = db.fetchone(
        "SELECT id FROM server_orders WHERE user_id = ? AND status = 'pending'", (user_id,))
    if pending:
        return False, "你已有一个待审批的服务器订单，请等待管理员处理"
    cost = plan["points"]
    if int(user.get("points") or 0) < cost:
        return False, "积分不足，需要 %d 积分" % cost

    claimed = db.execute_rowcount(
        "UPDATE users SET points = points - ? WHERE id = ? AND COALESCE(points, 0) >= ?",
        (cost, user_id, cost))
    if claimed != 1:
        return False, "积分不足"
    try:
        order_id = db.execute(
            "INSERT INTO server_orders (user_id, plan_name, spec, points_cost, status, contact, duration) "
            "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
            (user_id, plan["name"], plan["spec"], cost, _contact_snapshot(user), plan["duration"]))
    except Exception as exc:  # noqa: BLE001 - 落单失败必须退回积分
        db.execute("UPDATE users SET points = points + ? WHERE id = ?", (cost, user_id))
        if "uniq_pending_order" in str(exc) or "UNIQUE" in str(exc).upper():
            return False, "你已有一个待审批的服务器订单，请等待管理员处理"
        return False, "下单失败，积分已退回，请重试"
    return True, {"order_id": order_id, "message": "申请已提交，等待管理员审批"}


def list_user_orders(user_id, limit=20):
    return db.fetchall(
        "SELECT id, plan_name, spec, points_cost, status, note, contact, duration, created_at, reviewed_at "
        "FROM server_orders WHERE user_id = ? AND status <> 'rejected' ORDER BY id DESC LIMIT ?",
        (user_id, int(limit)))


def list_all_orders(status=None, limit=200):
    if status in ("pending", "approved", "rejected"):
        return db.fetchall(
            "SELECT o.*, u.username, u.email FROM server_orders o "
            "LEFT JOIN users u ON u.id = o.user_id WHERE o.status = ? "
            "ORDER BY o.id DESC LIMIT ?", (status, int(limit)))
    return db.fetchall(
        "SELECT o.*, u.username, u.email FROM server_orders o "
        "LEFT JOIN users u ON u.id = o.user_id ORDER BY o.id DESC LIMIT ?", (int(limit),))


def review_order(order_id, status, note, reviewer):
    if status not in ("approved", "rejected"):
        return False, "审核状态无效"
    order = db.fetchone("SELECT * FROM server_orders WHERE id = ?", (order_id,))
    if not order:
        return False, "订单不存在"
    if order.get("status") != "pending":
        return False, "该订单已处理"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    changed = db.execute_rowcount(
        "UPDATE server_orders SET status = ?, note = ?, reviewed_at = ?, reviewer = ? "
        "WHERE id = ? AND status = 'pending'",
        (status, str(note or "")[:200], now, str(reviewer or "")[:64], order_id))
    if changed != 1:
        return False, "该订单已处理"
    if status == "rejected":
        db.execute("UPDATE users SET points = points + ? WHERE id = ?",
                   (int(order.get("points_cost") or 0), order.get("user_id")))
        return True, "已驳回，积分已退回用户"
    return True, "已通过，请及时联系用户"


def stats():
    rows = db.fetchall("SELECT status, COUNT(*) AS cnt FROM server_orders GROUP BY status")
    out = {"pending": 0, "approved": 0, "rejected": 0, "total": 0}
    for row in rows or []:
        key = str(row.get("status") or "")
        if key in out:
            out[key] = int(row.get("cnt") or 0)
        out["total"] += int(row.get("cnt") or 0)
    return out
