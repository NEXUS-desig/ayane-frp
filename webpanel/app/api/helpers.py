"""Blueprint helpers: auth decorators and row serialization."""
from functools import wraps

from flask import jsonify, session


def fail(message, status=400, code=None, **extra):
    """统一的 JSON 失败响应。

    同时返回 error / message / success 三个字段，兼容旧前端与旧脚本。
    """
    payload = {"success": False, "message": message, "error": message}
    if code:
        payload["code"] = code
    payload.update(extra)
    return jsonify(payload), status


def json_error(message, status):
    """统一的 JSON 错误响应（401/403 等）。"""
    return fail(message, status)


def login_required(f):
    """Require a logged-in session."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return json_error("未登录", 401)
        from ..services.user_service import user_service
        until = user_service.banned_until(session["username"])
        if until:
            session.clear()
            return fail("账号因流量风控被临时限制至 %s" % until, 403, code="BANNED")
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    """Require the session to belong to an administrator (users.role)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return json_error("未登录", 401)
        from ..services.user_service import user_service
        until = user_service.banned_until(session["username"])
        if until:
            session.clear()
            return fail("账号因流量风控被临时限制至 %s" % until, 403, code="BANNED")
        if not user_service.is_admin(session["username"]):
            return json_error("权限不足", 403)
        return f(*args, **kwargs)
    return wrapper


def row_to_dict(row):
    """Convert a DB row (sqlite Row / dict / object) into a plain dict."""
    if row is None:
        return None
    if hasattr(row, "keys"):
        return {k: row[k] for k in row.keys()}
    return dict(row)
