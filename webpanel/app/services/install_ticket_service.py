"""捐赠节点安装票据：管理员生成带预填参数的限时下载链接。

- 票据保存在 node_install_tickets 表，params_json 为校验后的安装参数；
- 有效期内可重复下载，每次下载刷新 used_at；
- 过期（expires_at <= 当前 UTC 时间）或不存在均视为无效。
"""
import json
import secrets
from datetime import datetime, timedelta, timezone

from app.database import db
from config import config

_TS_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _now():
    return datetime.now(timezone.utc)


def _fmt(dt):
    return dt.astimezone(timezone.utc).strftime(_TS_FMT)


def ticket_ttl():
    try:
        ttl = int(getattr(config, "NODE_INSTALL_TICKET_TTL", 1800) or 1800)
    except (TypeError, ValueError):
        ttl = 1800
    return max(1, ttl)


def create_ticket(params, created_by=""):
    """创建安装票据，返回 {ticket, created_at, expires_at}。"""
    token = secrets.token_urlsafe(32)
    now = _now()
    created_at = _fmt(now)
    expires_at = _fmt(now + timedelta(seconds=ticket_ttl()))
    db.execute(
        "INSERT INTO node_install_tickets "
        "(token, params_json, created_at, expires_at, created_by, used_at) "
        "VALUES (?, ?, ?, ?, ?, NULL)",
        (token,
         json.dumps(params or {}, ensure_ascii=False, separators=(",", ":")),
         created_at, expires_at, str(created_by or "")[:100]))
    return {"ticket": token, "created_at": created_at, "expires_at": expires_at}


def _parse_ts(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_ticket(token):
    """返回未过期的票据行；不存在/已过期/格式异常返回 None。"""
    token = str(token or "").strip()
    if not token or len(token) > 128:
        return None
    try:
        row = db.fetchone(
            "SELECT * FROM node_install_tickets WHERE token = ?", (token,))
    except Exception:  # noqa: BLE001
        return None
    if not row:
        return None
    expires = _parse_ts(row.get("expires_at"))
    if expires is None or _now() >= expires:
        return None
    return row


def parse_params(row):
    """解析票据中保存的参数 JSON；异常返回 None。"""
    try:
        params = json.loads(str((row or {}).get("params_json") or "{}"))
    except (TypeError, ValueError):
        return None
    return params if isinstance(params, dict) else None


def mark_used(token):
    """记录最近一次下载时间（不阻止有效期内再次下载）。"""
    try:
        db.execute(
            "UPDATE node_install_tickets SET used_at = ? WHERE token = ?",
            (_fmt(_now()), str(token or "")))
    except Exception as exc:  # noqa: BLE001
        print("[!] 更新安装票据 used_at 失败: %s" % exc)
