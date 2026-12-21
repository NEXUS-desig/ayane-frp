"""Admin API blueprint: user management."""
import datetime
import glob
import os
import ssl
import time

from flask import Blueprint, Response, request, jsonify, session, send_file

from ..services.user_service import user_service
from ..services.points_service import points_service
from ..services.tunnel_service import tunnel_service
from ..services import backup_service, cert_service, failover_service, server_service
from .helpers import fail, admin_required, row_to_dict, xrw_required, json_body

bp = Blueprint("api_admin", __name__)


def _cert_candidates():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    root = os.path.dirname(here)
    from config import config
    out = [config.CLOUDFRP_CERT_PATH]
    out += sorted(glob.glob(os.path.join(root, "https证书", "*fullchain*.pem")))
    out += sorted(glob.glob(os.path.join(root, "https证书", "*.pem")))
    out += [
        "/etc/letsencrypt/live/leaf.mcawa.top/fullchain.pem",
        "/etc/ssl/certs/leaf.mcawa.top.pem",
    ]
    return [p for p in out if p and os.path.isfile(p)]


@bp.route("/api/admin/certificate")
@admin_required
def certificate_info():
    paths = _cert_candidates()
    if not paths:
        return jsonify({"found": False, "message": "未找到证书文件（可设置 CLOUDFRP_CERT_PATH）"})
    path = paths[0]
    try:
        info = ssl._ssl._test_decode_cert(path)
        subject = dict(x[0] for x in info.get("subject", ()))
        issuer = dict(x[0] for x in info.get("issuer", ()))
        not_after = info.get("notAfter", "")
        days_left = None
        expired = None
        try:
            exp = datetime.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
                tzinfo=datetime.timezone.utc)
            days_left = (exp - datetime.datetime.now(datetime.timezone.utc)).days
            expired = days_left < 0
        except Exception:
            pass
        key_dir = os.path.dirname(path)
        has_key = any(os.path.isfile(os.path.join(key_dir, name))
                      for name in ("privkey.pem", "private.key", "key.pem"))
        if not has_key:
            try:
                has_key = any(f.lower().endswith(".key") or "private" in f.lower()
                              for f in os.listdir(key_dir))
            except OSError:
                has_key = False
        return jsonify({
            "found": True,
            "path": path,
            "domain": subject.get("commonName", ""),
            "issuer": issuer.get("organizationName") or issuer.get("commonName", ""),
            "not_before": info.get("notBefore", ""),
            "not_after": not_after,
            "days_left": days_left,
            "expired": expired,
            "has_private_key": has_key,
        })
    except Exception as exc:  # noqa: BLE001
        return jsonify({"found": True, "path": path, "error": str(exc),
                        "has_private_key": False})


@bp.route("/api/admin/users")
@admin_required
def get_all_users():
    users = user_service.get_all_users()
    out = []
    for u in users:
        raw = row_to_dict(u) or {}
        # 白名单：绝不返回 password / token / id_hash 等凭据字段
        item = {k: raw.get(k) for k in (
            "id", "username", "email", "points", "membership_level",
            "membership_expiry", "role", "qq", "phone", "wechat",
            "real_name", "id_last4", "verify_status", "verify_note",
            "bandwidth_limit", "created_at", "last_checkin_date",
            "custom_tunnel_limit", "custom_node_limit",
            "custom_domain_limit", "custom_ssl_limit", "tunnel_count",
        ) if k in raw}
        item["effective_speed"] = user_service.effective_speed(u)
        item["effective_limits"] = user_service.effective_limits(u)
        out.append(item)
    return jsonify({"users": out})


@bp.route("/api/admin/users/<int:user_id>", methods=["DELETE"])
@admin_required
def delete_user(user_id):
    success, message = user_service.delete_user(
        user_id, actor_id=session.get("user_id"), forbid_self=True)
    if success:
        return jsonify({"success": True, "message": message})
    return fail(message, 400)


@bp.route("/api/admin/users/<int:user_id>/password", methods=["PUT"])
@admin_required
def reset_password(user_id):
    data = json_body()
    success, message = user_service.reset_password(user_id, data.get("password"))
    if success:
        if str(session.get("user_id")) == str(user_id):
            fresh = user_service.get_by_id(user_id)
            session["pw"] = user_service.password_fingerprint((fresh or {}).get("password"))
        return jsonify({"success": True, "message": message})
    return fail(message, 400)


@bp.route("/api/admin/users/<int:user_id>/tunnels")
@admin_required
def user_tunnels(user_id):
    tunnels = tunnel_service.get_user_tunnels(user_id)
    return jsonify({"tunnels": [row_to_dict(t) for t in tunnels]})


@bp.route("/api/admin/users/<int:user_id>/limits", methods=["PUT"])
@admin_required
def update_limits(user_id):
    data = json_body()
    success, message = user_service.update_custom_limits(user_id, data)
    return jsonify({"success": success, "message": message})


@bp.route("/api/admin/users/<int:user_id>/bandwidth", methods=["PUT"])
@admin_required
def update_bandwidth(user_id):
    data = json_body()
    success, message = user_service.update_bandwidth(user_id, data.get("limit", 0))
    return jsonify({"success": success, "message": message})


@bp.route("/api/admin/users/<int:user_id>/points", methods=["PUT"])
@admin_required
def update_points(user_id):
    data = json_body()
    success, message = points_service.update_user_points(user_id, data.get("points", 0))
    return jsonify({"success": success, "message": message})


@bp.route("/api/admin/users/<int:user_id>/membership", methods=["PUT"])
@admin_required
def update_membership(user_id):
    data = json_body()
    success, message = points_service.update_user_membership(
        user_id, data.get("level_id", 0), data.get("days", 30))
    return jsonify({"success": success, "message": message})


# ---------- 容灾备份 ----------

@bp.route("/api/admin/backup/download")
@admin_required
def download_backup():
    try:
        path = backup_service.create_backup("manual")
    except RuntimeError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        print("[!] 创建备份失败: %s" % exc)
        return jsonify({"success": False, "message": "创建备份失败"}), 500
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@bp.route("/api/admin/backup/list")
@admin_required
def backup_list():
    return jsonify({"backups": backup_service.list_backups()})


@bp.route("/api/admin/backup/file/<name>")
@admin_required
def backup_file(name):
    if not name.startswith("cloudfrp-") or not name.endswith(".db") or "/" in name or "\\" in name:
        return jsonify({"success": False, "message": "文件名无效"}), 400
    path = os.path.join(backup_service.BACKUP_DIR, name)
    if not os.path.isfile(path):
        return jsonify({"success": False, "message": "备份不存在"}), 404
    return send_file(path, as_attachment=True, download_name=name)


@bp.route("/api/admin/backup/restore", methods=["POST"])
@admin_required
def restore_backup():
    file = request.files.get("backup")
    if not file or not file.filename:
        return jsonify({"success": False, "message": "请选择备份文件"}), 400
    if not file.filename.lower().endswith(".db"):
        return jsonify({"success": False, "message": "仅支持 .db 备份文件"}), 400
    backup_service.ensure_dir()
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="upload-", suffix=".db", dir=backup_service.BACKUP_DIR)
    os.close(fd)
    file.save(tmp)
    try:
        ok, message = backup_service.validate_backup(tmp)
        if not ok:
            return jsonify({"success": False, "message": message}), 400
        # 维护模式与锁由 backup_service.restore_backup 在恢复全程内部管理
        ok, message = backup_service.restore_backup(tmp)
        status = 200 if ok else 500
        return jsonify({"success": ok, "message": message}), status
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


@bp.route("/api/admin/users/<int:user_id>/realname", methods=["PUT"])
@admin_required
def review_realname(user_id):
    data = json_body()
    success, message = user_service.review_realname(
        user_id, data.get("status"), data.get("note", ""))
    return jsonify({"success": success, "message": message}), (200 if success else 400)


# ---------- 积分兑换服务器订单 ----------

# ---------- DNS 自动回源状态 ----------

@bp.route("/api/admin/failover/status")
@admin_required
def failover_status():
    return jsonify(failover_service.get_status())


@bp.route("/api/admin/server-orders")
@admin_required
def admin_server_orders():
    status = (request.args.get("status") or "").strip()
    return jsonify({
        "orders": server_service.list_all_orders(status or None),
        "stats": server_service.stats(),
    })


@bp.route("/api/admin/server-orders/<int:order_id>", methods=["PUT"])
@admin_required
def review_server_order(order_id):
    data = json_body()
    success, message = server_service.review_order(
        order_id, data.get("status"), data.get("note", ""), session.get("username", ""))
    return jsonify({"success": success, "message": message}), (200 if success else 400)


# ---------- SSL 证书管理 ----------

@bp.route("/api/admin/certs", methods=["GET"])
@admin_required
def list_certs():
    try:
        items = cert_service.list_certs()
    except Exception as exc:  # noqa: BLE001
        print("[!] 读取证书列表失败: %s" % exc)
        return fail("读取证书列表失败", 500)
    return jsonify({"items": items})


@bp.route("/api/admin/certs", methods=["POST"])
@admin_required
@xrw_required
def create_cert():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return fail("请求体必须为 JSON 对象", 400)
    item, error = cert_service.create_cert(data)
    if error:
        message, status = error
        return fail(message, status)
    payload = dict(item)
    payload["success"] = True
    return jsonify(payload), 201


@bp.route("/api/admin/certs/<int:cert_id>", methods=["PUT"])
@admin_required
@xrw_required
def update_cert(cert_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return fail("请求体必须为 JSON 对象", 400)
    item, error = cert_service.update_cert(cert_id, data)
    if error:
        message, status = error
        return fail(message, status)
    payload = dict(item)
    payload["success"] = True
    return jsonify(payload)


@bp.route("/api/admin/certs/<int:cert_id>", methods=["DELETE"])
@admin_required
@xrw_required
def delete_cert(cert_id):
    ok, error = cert_service.delete_cert(cert_id)
    if not ok:
        message, status = error
        return fail(message, status)
    return jsonify({"success": True, "ok": True, "id": cert_id})


@bp.route("/api/admin/certs/<int:cert_id>/download", methods=["GET"])
@admin_required
def download_cert(cert_id):
    part = request.args.get("part") or ""
    info, error = cert_service.get_download(cert_id, part)
    if error:
        message, status = error
        return fail(message, status)
    try:
        with open(info["path"], "rb") as fh:
            raw = fh.read()
    except OSError:
        return fail("证书文件读取失败", 500)
    resp = Response(raw, mimetype="application/x-pem-file")
    resp.headers["Content-Disposition"] = (
        'attachment; filename="%s"' % info["filename"])
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
