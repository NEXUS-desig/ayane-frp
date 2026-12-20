"""流量风控标记 API（管理员）。"""
from flask import Blueprint, jsonify, request

from ..services import dpi_service
from .helpers import admin_required, fail

bp = Blueprint("api_dpi", __name__)


@bp.route("/api/admin/traffic-flags")
@admin_required
def list_traffic_flags():
    limit = request.args.get("limit", "100")
    return jsonify({
        "success": True,
        "stats": dpi_service.stats(),
        "flags": dpi_service.recent(limit),
    })


@bp.route("/api/admin/traffic-flags/reenable", methods=["POST"])
@admin_required
def reenable_tunnel():
    data = request.get_json(silent=True) or {}
    tunnel_id = str(data.get("tunnel_id") or "").strip()
    if not tunnel_id:
        return fail("缺少 tunnel_id", 400)
    if not dpi_service.reenable(tunnel_id):
        return fail("隧道不存在或无需恢复", 404)
    return jsonify({"success": True, "message": "隧道已恢复，用户可重新获取配置"})
