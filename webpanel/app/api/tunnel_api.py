"""Tunnel API blueprint."""
import urllib.parse

from flask import Blueprint, Response, current_app, request, jsonify, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import config
from ..services.user_service import user_service
from ..script_templates import render as render_script
from ..services.tunnel_service import (
    tunnel_service, TunnelUnavailableError, TunnelConfigError,
)
from .helpers import fail, login_required, row_to_dict, json_body

bp = Blueprint("api_tunnel", __name__)

# 一条命令安装的签名有效期（面板重新打开配置页即可拿到新链接）
DEPLOY_MAX_AGE = 7 * 24 * 3600


def _deploy_serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="cloudfrp-tunnel-deploy")


def _deploy_key(tunnel_id, user_id):
    return _deploy_serializer().dumps({"t": str(tunnel_id), "u": int(user_id)})


def _deploy_payload(tunnel_id):
    key = (request.args.get("key") or "").strip()
    if not key:
        return None
    try:
        payload = _deploy_serializer().loads(key, max_age=DEPLOY_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if str(payload.get("t")) != str(tunnel_id):
        return None
    return payload


def _resolve_owner(tunnel_id):
    """会话优先；没有会话时用签名 key。返回 (user_id, user_row)。

    被封禁 / 已删除 / 已改密的账号（无论会话还是签名 key）都拒绝下发配置。
    """
    if session.get("username"):
        status, info = user_service.check_session(
            session.get("username"), session.get("user_id"), session.get("pw"))
        if status != "ok":
            session.clear()
            return None, None
        user, _fp = info
        return user["id"], user
    payload = _deploy_payload(tunnel_id)
    if payload:
        user = user_service.get_by_id(payload.get("u"))
        if not user or user_service.banned_until(user.get("username")):
            return None, None
        return user["id"], user
    return None, None


@bp.route("/api/tunnels")
@login_required
def get_tunnels():
    tunnels = tunnel_service.get_user_tunnels(session["user_id"])
    return jsonify({"tunnels": [row_to_dict(t) for t in tunnels]})


@bp.route("/api/tunnels", methods=["POST"])
@login_required
def create_tunnel():
    if getattr(config, "REQUIRE_REALNAME", False):
        user = user_service.get_by_id(session["user_id"]) or {}
        if user.get("role") != "admin" and user.get("verify_status") != "approved":
            return fail("请先完成实名认证后再创建隧道", 403)
    data = json_body()
    success, result = tunnel_service.create_tunnel(session["user_id"], data)
    if success:
        return jsonify({"success": True, "tunnel_id": result})
    return fail(result, 400)


@bp.route("/api/tunnels/<tunnel_id>", methods=["DELETE"])
@login_required
def delete_tunnel(tunnel_id):
    success, message = tunnel_service.delete_tunnel(session["user_id"], tunnel_id)
    if success:
        return jsonify({"success": True, "message": message})
    return fail(message, 404)


@bp.route("/api/tunnels/<tunnel_id>", methods=["PUT"])
@login_required
def update_tunnel(tunnel_id):
    data = json_body()
    success, message = tunnel_service.update_tunnel(session["user_id"], tunnel_id, data)
    if success:
        return jsonify({"success": True, "message": message})
    return fail(message, 400)


def _generate_checked_config(user_id, tunnel_id, user_token):
    """生成配置并统一处理审核撤销/配置错误；返回 (config|None, error_response|None)。"""
    try:
        config = tunnel_service.generate_config(user_id, tunnel_id, user_token)
    except TunnelUnavailableError as exc:
        return None, fail(str(exc), 403, code="NODE_NOT_APPROVED")
    except TunnelConfigError as exc:
        return None, fail(str(exc), 500, code="TOKEN_CONFIG_ERROR")
    if not config:
        return None, fail("隧道不存在", 404)
    return config, None


@bp.route("/api/tunnels/<tunnel_id>/config")
@login_required
def get_tunnel_config(tunnel_id):
    if tunnel_service.is_disabled(session["user_id"], tunnel_id):
        return fail("该隧道因流量风控已被停用，请联系管理员恢复", 403)
    user = user_service.get_by_username(session["username"])
    config, error = _generate_checked_config(
        session["user_id"], tunnel_id, user["token"])
    if error:
        return error
    return jsonify(config)


@bp.route("/api/random-port")
@login_required
def get_random_port():
    node_id = (request.args.get("node_id") or "").strip()
    return jsonify({"port": tunnel_service.get_random_port(node_id or None)})


def _prepare_install_config(user_id, tunnel_id, user_token):
    """安装脚本等入口的公共检查：存在性、风控停用、节点审核状态。"""
    tunnel = tunnel_service.get_tunnel_by_id(tunnel_id, user_id)
    if not tunnel:
        return None, fail("隧道不存在", 404)
    if tunnel_service.is_disabled(user_id, tunnel_id):
        return None, fail("该隧道因流量风控已被停用，请联系管理员恢复", 403)
    ok, message = tunnel_service.runtime_node_status(tunnel)
    if not ok:
        return None, fail(message, 403, code="NODE_NOT_APPROVED")
    return _generate_checked_config(user_id, tunnel_id, user_token)


@bp.route("/api/tunnels/<tunnel_id>/install.sh")
def install_script(tunnel_id):
    """一条命令安装（会话或 7 天有效的签名 key）。"""
    user_id, user = _resolve_owner(tunnel_id)
    if not user:
        return fail("链接已失效，请在面板重新打开隧道配置获取新命令", 403)
    config, error = _prepare_install_config(user_id, tunnel_id, user["token"])
    if error:
        return error
    script = render_script("frpc_install.sh", {"TOML": config.get("toml", "")})
    safe_tid = "".join(ch for ch in str(tunnel_id) if ch.isalnum() or ch in "._-")[:64] or "tunnel"
    return Response(script, mimetype="text/x-shellscript",
                    headers={"Content-Disposition": f'attachment; filename="cloudfrp-{safe_tid}.sh"',
                             "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})


@bp.route("/api/tunnels/<tunnel_id>/install.ps1")
def install_ps1(tunnel_id):
    user_id, user = _resolve_owner(tunnel_id)
    if not user:
        return fail("链接已失效，请在面板重新打开隧道配置获取新命令", 403)
    config, error = _prepare_install_config(user_id, tunnel_id, user["token"])
    if error:
        return error
    script = render_script("frpc_install.ps1", {"TOML": config.get("toml", "")})
    safe_tid = "".join(ch for ch in str(tunnel_id) if ch.isalnum() or ch in "._-")[:64] or "tunnel"
    return Response(script, mimetype="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="cloudfrp-{safe_tid}.ps1"',
                             "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})


@bp.route("/api/tunnels/<tunnel_id>/deploy")
@login_required
def deploy_commands(tunnel_id):
    tunnel = tunnel_service.get_tunnel_by_id(tunnel_id, session["user_id"])
    if not tunnel:
        return fail("隧道不存在", 404)
    if tunnel_service.is_disabled(session["user_id"], tunnel_id):
        return fail("该隧道因流量风控已被停用，请联系管理员恢复", 403)
    ok, message = tunnel_service.runtime_node_status(tunnel)
    if not ok:
        return fail(message, 403, code="NODE_NOT_APPROVED")
    base = (getattr(config, "PUBLIC_PANEL_URL", "") or request.host_url).rstrip("/")
    safe_tid = urllib.parse.quote(str(tunnel_id), safe="")
    key = urllib.parse.quote(_deploy_key(tunnel_id, session["user_id"]), safe="")
    linux = f'curl -fsSL "{base}/api/tunnels/{safe_tid}/install.sh?key={key}" | sudo bash'
    windows = ("powershell -NoProfile -ExecutionPolicy Bypass -Command "
               f"\"irm '{base}/api/tunnels/{safe_tid}/install.ps1?key={key}' | iex\"")
    return jsonify({"linux": linux, "windows": windows, "expires_days": DEPLOY_MAX_AGE // 86400})

