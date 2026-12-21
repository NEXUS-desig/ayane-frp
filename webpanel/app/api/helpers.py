"""Blueprint helpers: auth decorators and row serialization."""
from functools import wraps

from flask import jsonify, request, session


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


def json_body():
    """安全读取 JSON 对象请求体；非对象/非法 JSON 一律返回空 dict（避免 415/500）。"""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _verify_session():
    """校验会话：账号仍存在、未被封禁、密码未变更。

    返回 (user, error_response)。校验通过时顺带补写旧会话缺失的密码指纹。
    """
    username = session.get("username")
    if not username:
        return None, json_error("未登录", 401)
    from ..services.user_service import user_service
    status, info = user_service.check_session(
        username, session.get("user_id"), session.get("pw"))
    if status == "banned":
        session.clear()
        return None, fail("账号因流量风控被临时限制至 %s" % info, 403, code="BANNED")
    if status != "ok":
        session.clear()
        return None, json_error("未登录", 401)
    user, fp = info
    if session.get("pw") != fp:
        session["pw"] = fp
    return user, None


def login_required(f):
    """Require a logged-in session."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        _user, error = _verify_session()
        if error:
            return error
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    """Require the session to belong to an administrator (users.role)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        user, error = _verify_session()
        if error:
            return error
        if str(user.get("role") or "") != "admin":
            return json_error("权限不足", 403)
        return f(*args, **kwargs)
    return wrapper


def xrw_required(f):
    """写接口要求携带 X-Requested-With 请求头（CSRF 纵深防御，配合同源校验）。"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not (request.headers.get("X-Requested-With") or "").strip():
            return fail("缺少 X-Requested-With 请求头", 403, code="CSRF")
        return f(*args, **kwargs)
    return wrapper


def row_to_dict(row):
    """Convert a DB row (sqlite Row / dict / object) into a plain dict."""
    if row is None:
        return None
    if hasattr(row, "keys"):
        return {k: row[k] for k in row.keys()}
    return dict(row)
