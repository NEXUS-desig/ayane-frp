"""Node API blueprint (registration, heartbeat, admin CRUD, installer)."""
import os
import secrets

from flask import Blueprint, Response, request, jsonify, session

from app.database import db
from config import config
from ..services.node_service import node_service
from ..services.node_guards import (
    _check_registration_rate, _client_ip, _rate_limited_response, _safe_frp_token,
    _validate_host, _validate_name, _validate_panel, _validate_port,
)
from ..script_templates import render as render_script
from .helpers import fail, login_required, admin_required

bp = Blueprint("api_node", __name__)


def _load_embedded_client():
    """内嵌客户端优先取面板内自维护的副本，其次取项目捐赠目录（只读参考）。"""
    api_dir = os.path.dirname(os.path.abspath(__file__))
    webpanel_dir = os.path.dirname(os.path.dirname(api_dir))
    project_root = os.path.dirname(webpanel_dir)
    candidates = (
        os.path.join(webpanel_dir, "app", "static", "client", "node_client.py"),
        os.path.join(project_root, "cloudfrp节点捐赠", "node_client.py"),
    )
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as fh:
                content = fh.read()
            if content.strip():
                return content
        except OSError:
            continue
    return ""


# ── 节点接口 ─────────────────────────────────────────────────────────────────
@bp.route("/api/nodes")
@login_required
def get_nodes():
    nodes = node_service.get_all_nodes()
    from ..services.user_service import user_service as _us
    is_admin = _us.is_admin(session["username"])
    # 节点心跳令牌/frps 令牌只对节点自身可见，绝不能下发给登录用户
    for node in nodes:
        node.pop("node_token", None)
        node.pop("auth_token", None)
        if not is_admin:
            # 普通用户看不到节点公网 IP / 端口
            node["host"] = ""
            node["port"] = None
    approved_nodes = [n for n in nodes if int(n.get("approved") or 0) == 1]
    online_approved = [n for n in approved_nodes if n.get("status") == "online"]
    summary = {
        "online_tunnels": sum(int(n.get("running_tunnels") or 0) for n in approved_nodes),
        "clients": sum(int((n.get("stats") or {}).get("client_count") or 0)
                       for n in online_approved),
        "today_upload": sum(int((n.get("stats") or {}).get("daily_upload") or 0)
                            for n in online_approved),
        "today_download": sum(int((n.get("stats") or {}).get("daily_download") or 0)
                              for n in online_approved),
    }
    return jsonify({"nodes": nodes, "is_admin": is_admin, "summary": summary})


@bp.route("/api/admin/donations")
@admin_required
def admin_donations():
    """管理后台：只看捐赠节点（is_donated=1），返回完整地址与审核状态。"""
    nodes = node_service.get_all_nodes()
    donations = []
    for node in nodes:
        flag = node.get("is_donated")
        if flag is None:
            # 兼容尚未跑迁移的旧库
            is_donated = bool((node.get("donated_by") or "").strip())
        else:
            is_donated = int(flag or 0) == 1
        if not is_donated:
            continue
        node.pop("node_token", None)
        node.pop("auth_token", None)
        audit = str(node.get("audit_status") or "").strip().lower()
        if audit not in ("pending", "approved", "rejected"):
            audit = "approved" if int(node.get("approved") or 0) else "pending"
        node["audit_status"] = audit
        donations.append(node)
    return jsonify({
        "donations": donations,
        "total": len(donations),
        "pending": sum(1 for n in donations if n.get("audit_status") == "pending"),
        "rejected": sum(1 for n in donations if n.get("audit_status") == "rejected"),
        "online": sum(1 for n in donations
                      if n.get("status") == "online" and int(n.get("approved") or 0) == 1),
    })


@bp.route("/api/nodes/stats")
@login_required
def get_nodes_stats():
    return jsonify(node_service.get_stats())


@bp.route("/api/nodes/register", methods=["POST"])
def register_node():
    """Register a donated node (called by the node client, unauthenticated)."""
    data = request.get_json(silent=True) or {}

    if not data.get("name") or not data.get("host"):
        return fail("缺少必填字段 name 或 host", 400)

    host = data.get("host", request.remote_addr)
    try:
        port = int(data.get("port", 7001))
    except (TypeError, ValueError):
        return fail("端口必须为整数", 400)
    if port < 1 or port > 65535:
        return fail("端口号必须在 1-65535 之间", 400)

    node_id = str(data.get("node_id") or secrets.token_hex(16))

    # 已注册节点携带正确 node_token 的更新请求不计入限流，保证重跑安装脚本不受影响
    provided_token = str(data.get("node_token") or "")
    existing = node_service.get_node_by_id(node_id) if data.get("node_id") else None
    is_authenticated_update = bool(
        existing and provided_token
        and secrets.compare_digest(provided_token, str(existing.get("node_token") or "")))
    if not is_authenticated_update:
        retry_after = _check_registration_rate(_client_ip())
        if retry_after:
            return _rate_limited_response(retry_after)

    success, message, node_token = node_service.register_node(node_id, {
        "name": (data.get("name") or "").strip()[:100],
        "host": str(host).strip(),
        "port": port,
        "auth_token": data.get("auth_token", ""),
        "donated_by": (data.get("donated_by") or data.get("name") or "匿名").strip()[:100],
        "node_token": data.get("node_token", ""),
    })
    if success:
        node = node_service.get_node_by_id(node_id) or {}
        return jsonify({"success": True, "node_id": node_id,
                        "node_token": node_token, "message": message,
                        "approved": bool(node.get("approved")),
                        "audit_status": node.get("audit_status") or "pending"})
    return fail(message, 400)


# legacy alias — POST /api/nodes also maps to registration
@bp.route("/api/nodes", methods=["POST"])
def register_node_alias():
    return register_node()


def _firewall_spec(node_id):
    """该节点上所有隧道占用的远程端口（tcp/udp）。

    节点客户端收到后会在本机防火墙放行这些端口：
    隧道一创建，端口就保持放行，启动时无需再等一轮心跳，也避免启停反复开关规则。
    若节点承载 HTTP/HTTPS 自定义域名隧道（或作为其备用回源节点），额外下发
    VHOST_HTTP_PORT / VHOST_HTTPS_PORT（frps vhost 回源端口，默认 80/443）。
    """
    tcp, udp = set(), set()
    needs_vhost = False
    try:
        rows = db.fetchall(
            "SELECT remote_port, type, custom_domain FROM tunnels WHERE node_id = ?",
            (node_id,))
    except Exception:  # noqa: BLE001 - 心跳不能因统计失败中断
        rows = []
    for row in rows:
        ttype = str(row.get("type") or "").lower()
        if ttype in ("http", "https") and str(row.get("custom_domain") or "").strip():
            needs_vhost = True
        try:
            port = int(row.get("remote_port") or 0)
        except (TypeError, ValueError):
            continue
        if 1 <= port <= 65535:
            if ttype == "udp":
                udp.add(port)
            else:
                tcp.add(port)
    if not needs_vhost:
        try:
            backup = db.fetchone(
                "SELECT 1 AS ok FROM tunnels WHERE backup_node_id = ? "
                "AND LOWER(type) IN ('http', 'https') "
                "AND custom_domain IS NOT NULL AND custom_domain != '' LIMIT 1",
                (node_id,))
            needs_vhost = backup is not None
        except Exception:  # noqa: BLE001
            needs_vhost = False
    if needs_vhost:
        for raw_port in (getattr(config, "VHOST_HTTP_PORT", 80),
                         getattr(config, "VHOST_HTTPS_PORT", 443)):
            try:
                vport = int(raw_port)
            except (TypeError, ValueError):
                continue
            if 1 <= vport <= 65535:
                tcp.add(vport)
    return {"tcp": sorted(tcp), "udp": sorted(udp)}


@bp.route("/api/nodes/<node_id>/heartbeat", methods=["POST"])
def node_heartbeat(node_id):
    """Node heartbeat, authenticated by node_token."""
    data = request.get_json(silent=True) or {}
    node_token = data.get("node_token", "")
    if not node_token:
        return fail("缺少节点认证令牌 node_token", 401)

    stats = data.get("stats", {}) or {}
    try:
        heartbeat_data = {
            "cpu_usage": float(stats.get("cpu_usage", 0)),
            "memory_usage": float(stats.get("memory_usage", 0)),
            "upload_speed": float(stats.get("upload_speed", 0)),
            "download_speed": float(stats.get("download_speed", 0)),
            "total_upload": int(stats.get("total_upload", 0)),
            "total_download": int(stats.get("total_download", 0)),
            "client_count": int(stats.get("client_count", 0)),
            "frps_healthy": bool(stats.get("frps_healthy", False)),
        }
    except (TypeError, ValueError):
        return fail("统计数据格式错误", 400)

    proxies_present = "running_proxies" in data
    running_proxies = data.get("running_proxies")
    if proxies_present and not isinstance(running_proxies, list):
        return fail("running_proxies 必须为数组", 400)
    proxy_traffic = data.get("proxy_traffic")
    if proxy_traffic is not None and not isinstance(proxy_traffic, dict):
        return fail("proxy_traffic 必须为对象", 400)

    result = node_service.update_heartbeat(
        node_id, node_token, heartbeat_data,
        running_proxies=running_proxies if proxies_present else None,
        proxy_traffic=proxy_traffic)
    if result is True:
        # 节点 DPI 上报的可疑加密流量（最多 50 条/次，单条异常不影响心跳）
        flags = data.get("dpi_flags")
        if isinstance(flags, list) and flags:
            from ..services import dpi_service
            for item in flags[:50]:
                try:
                    dpi_service.handle_flag(node_id, item)
                except Exception as exc:  # noqa: BLE001
                    print("[!] 处理 DPI 标记失败: %s" % exc)
        # 下发该节点应放行的远程端口，节点客户端据此维护防火墙规则
        return jsonify({"success": True, "firewall": _firewall_spec(node_id)})
    if result == "invalid_token":
        return fail("节点认证令牌无效", 401, code="INVALID_TOKEN")
    if result == "not_found":
        return fail("节点不存在，请先注册", 404, code="NODE_NOT_FOUND")
    return fail("心跳处理失败", 500)


@bp.route("/api/nodes/<node_id>", methods=["DELETE"])
@admin_required
def delete_node(node_id):
    success, message = node_service.delete_node(node_id, session["username"])
    if success:
        return jsonify({"success": True, "message": message})
    return fail(message, 403)


@bp.route("/api/nodes/<node_id>/name", methods=["PUT"])
@login_required
def update_node_name(node_id):
    data = request.json or {}
    success, message = node_service.update_name(node_id, data.get("name", ""),
                                                session["username"])
    if success:
        return jsonify({"success": True, "message": message})
    return fail(message, 403)








def _install_params():
    """解析并校验安装脚本参数；返回 (mapping, error)。"""
    raw_name = request.args.get("name") or ""
    raw_host = request.args.get("host") or ""
    raw_port = request.args.get("port") or "7000"
    raw_panel_arg = (request.args.get("panel") or "").strip()
    raw_panel = raw_panel_arg or config.PUBLIC_PANEL_URL or request.host_url.rstrip("/")
    raw_speed = (request.args.get("speed") or "").strip()
    raw_ipv6 = (request.args.get("ipv6") or "auto").strip().lower()

    try:
        name = _validate_name(raw_name)
        host = _validate_host(raw_host)
        port = _validate_port(raw_port)
        panel = _validate_panel(raw_panel)
    except ValueError as exc:
        return None, str(exc)

    try:
        speed = int(raw_speed) if raw_speed else int(config.NODE_USER_SPEED)
    except (TypeError, ValueError):
        speed = int(config.NODE_USER_SPEED)
    speed = max(1, min(10000, speed))
    ipv6_mode = raw_ipv6 if raw_ipv6 in ("on", "off", "auto") else "auto"

    # 所有节点安装脚本共享同一个强随机 Token：.env 已有则复用，否则生成并写回，
    # 这样主备节点可以互相接管 frpc 连接（离线自动回源）。
    try:
        raw_token = config.get_auth_token()
    except Exception as exc:  # noqa: BLE001
        return None, "生成共享 FRP Token 失败：%s" % exc
    token = _safe_frp_token(raw_token)
    if token is None:
        return None, "DEFAULT_AUTH_TOKEN 配置包含不安全字符，请检查面板 .env"

    def _vhost_port(value):
        try:
            vport = int(value)
        except (TypeError, ValueError):
            return "0"
        return str(vport if 0 <= vport <= 65535 else 0)

    return {
        "PANEL": panel,
        "SPEED": str(speed),
        "IPV6": ipv6_mode,
        "HOST": host,
        "NAME": name,
        "PORT": str(port),
        "TOKEN": token,
        "VHOST_HTTP_PORT": _vhost_port(getattr(config, "VHOST_HTTP_PORT", 80)),
        "VHOST_HTTPS_PORT": _vhost_port(getattr(config, "VHOST_HTTPS_PORT", 443)),
    }, None


@bp.route("/api/nodes/donate-install.sh")
@admin_required
def donate_install_script():
    """生成捐赠节点一键安装脚本（Linux / bash）。"""
    mapping, error = _install_params()
    if error:
        return fail(error, 500 if "DEFAULT_AUTH_TOKEN" in error else 400)

    from ..script_templates import load as load_script
    client_py = _load_embedded_client()
    if not client_py.strip():
        return fail("面板缺少内嵌客户端 app/static/client/node_client.py", 500)

    mapping["CLIENT_PY"] = client_py
    mapping["BANDWIDTH_SH"] = load_script("bandwidth.sh")
    inspector = ""
    inspector_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "static", "client", "traffic_inspector.py")
    try:
        with open(inspector_path, encoding="utf-8") as fh:
            inspector = fh.read()
    except OSError:
        inspector = ""
    mapping["DPI_PY"] = inspector
    script = render_script("node_install.sh", mapping)

    return Response(script, mimetype="text/x-shellscript", headers={
        "Content-Disposition": 'attachment; filename="cloudfrp-node-install.sh"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


@bp.route("/api/nodes/donate-install.ps1")
@admin_required
def donate_install_ps1():
    """生成捐赠节点一键安装脚本（Windows / PowerShell）。"""
    mapping, error = _install_params()
    if error:
        return fail(error, 500 if "DEFAULT_AUTH_TOKEN" in error else 400)
    script = render_script("node_install.ps1", mapping)
    return Response(script, mimetype="text/plain", headers={
        "Content-Disposition": 'attachment; filename="cloudfrp-node-install.ps1"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


@bp.route("/api/nodes/<node_id>/meta", methods=["PUT"])
@admin_required
def update_node_meta(node_id):
    data = request.get_json(silent=True) or {}
    success, message = node_service.update_meta(
        node_id, data.get("description", ""), data.get("allowed_ports", ""),
        session["username"])
    return jsonify({"success": success, "message": message}), (200 if success else 400)


@bp.route("/api/nodes/<node_id>/approve", methods=["PUT"])
@admin_required
def approve_node(node_id):
    data = request.get_json(silent=True) or {}
    audit_status = data.get("audit_status")
    if audit_status is None and "status" in data:
        audit_status = data.get("status")
    if audit_status is not None:
        audit_status = str(audit_status).strip().lower()
        if audit_status not in ("pending", "approved", "rejected"):
            return fail("审核状态无效，仅支持 pending / approved / rejected", 400)
        approved = audit_status == "approved"
    else:
        approved = bool(data.get("approved", True))
    ok, message = node_service.approve_node(node_id, approved, audit_status=audit_status)
    return jsonify({"success": ok, "message": message}), (200 if ok else 404)
