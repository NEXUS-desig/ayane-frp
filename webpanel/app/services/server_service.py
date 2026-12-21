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
    cost = plan["points"]
    user = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
    if not user:
        return False, "用户不存在"
    ok, message, _missing = purchase_status(user)
    if not ok:
        return False, message
    adapt = db._adapt_sql
    try:
        with db.transaction(immediate=True) as conn:
            cur = conn.cursor()
            if db.use_mysql:
                # MySQL 行锁串行化同一用户的并发下单
                cur.execute(adapt("SELECT id FROM users WHERE id = ? FOR UPDATE"), (user_id,))
                cur.fetchone()
            cur.execute(adapt(
                "SELECT id FROM server_orders WHERE user_id = ? AND status = 'pending'"), (user_id,))
            if cur.fetchone() is not None:
                return False, "你已有一个待审批的服务器订单，请等待管理员处理"
            cur.execute(adapt(
                "UPDATE users SET points = points - ? WHERE id = ? AND COALESCE(points, 0) >= ?"),
                (cost, user_id, cost))
            if cur.rowcount != 1:
                return False, "积分不足"
            cur.execute(adapt(
                "INSERT INTO server_orders (user_id, plan_name, spec, points_cost, status, contact, duration) "
                "VALUES (?, ?, ?, ?, 'pending', ?, ?)"),
                (user_id, plan["name"], plan["spec"], cost, _contact_snapshot(user), plan["duration"]))
            order_id = cur.lastrowid
        return True, {"order_id": order_id, "message": "申请已提交，等待管理员审批"}
    except Exception as exc:  # noqa: BLE001 - 事务已回滚，积分不会被扣
        msg = str(exc)
        if "uniq_pending_order" in msg or "UNIQUE" in msg.upper() or "Duplicate" in msg:
            return False, "你已有一个待审批的服务器订单，请等待管理员处理"
        print("[!] 创建服务器订单失败: %s" % exc)
        return False, "下单失败，积分已退回，请重试"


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
    adapt = db._adapt_sql
    try:
        with db.transaction(immediate=True) as conn:
            cur = conn.cursor()
            cur.execute(adapt("SELECT * FROM server_orders WHERE id = ?"), (order_id,))
            row = cur.fetchone()
            if row is None:
                return False, "订单不存在"
            if hasattr(row, "keys"):
                order = dict(row)
            else:
                cols = [d[0] for d in (cur.description or [])]
                order = dict(zip(cols, row))
            if order.get("status") != "pending":
                return False, "该订单已处理"
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cur.execute(adapt(
                "UPDATE server_orders SET status = ?, note = ?, reviewed_at = ?, reviewer = ? "
                "WHERE id = ? AND status = 'pending'"),
                (status, str(note or "")[:200], now, str(reviewer or "")[:64], order_id))
            if cur.rowcount != 1:
                return False, "该订单已处理"
            if status == "rejected":
                cur.execute(adapt("UPDATE users SET points = COALESCE(points, 0) + ? WHERE id = ?"),
                            (int(order.get("points_cost") or 0), order.get("user_id")))
                return True, "已驳回，积分已退回用户"
            return True, "已通过，请及时联系用户"
    except Exception as exc:  # noqa: BLE001
        print("[!] 审核服务器订单失败: %s" % exc)
        return False, "审核失败，请稍后重试"


def stats():
    rows = db.fetchall("SELECT status, COUNT(*) AS cnt FROM server_orders GROUP BY status")
    out = {"pending": 0, "approved": 0, "rejected": 0, "total": 0}
    for row in rows or []:
        key = str(row.get("status") or "")
        if key in out:
            out[key] = int(row.get("cnt") or 0)
        out["total"] += int(row.get("cnt") or 0)
    return out
