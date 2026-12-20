"""广告位 API。

公开接口给控制台取启用中的广告；管理接口由管理员维护图片与链接。
"""
import io
import os
import secrets

from flask import Blueprint, jsonify, request
from PIL import Image, ImageOps

from ..services import ad_service
from .helpers import admin_required, fail

bp = Blueprint("api_ads", __name__)

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_AD_DIR = os.path.join(_APP_DIR, "static", "uploads", "ads")
_UPLOAD_PREFIX = "/static/uploads/ads/"
_MAX_IMAGE = 4 * 1024 * 1024
_MAX_SIDE = 1600


def _clean_image(raw):
    url = str(raw or "").strip()
    if not url or len(url) > 500:
        return None
    low = url.lower()
    if low.startswith(("http://", "https://")) or url.startswith(_UPLOAD_PREFIX):
        return url
    return None


def _clean_link(raw):
    url = str(raw or "").strip()
    if not url:
        return ""
    if len(url) > 500:
        return None
    low = url.lower()
    if low.startswith(("http://", "https://")) or url.startswith("/"):
        return url
    return None


def _clean_title(raw):
    title = str(raw or "").strip()
    return title[:60]


def _clean_sort(raw):
    try:
        return max(-9999, min(9999, int(raw)))
    except (TypeError, ValueError):
        return 0


@bp.route("/api/ads")
def public_ads():
    ads = [{
        "id": a["id"],
        "title": a.get("title") or "",
        "image_url": a["image_url"],
        "link_url": a.get("link_url") or "",
    } for a in ad_service.list_enabled()]
    resp = jsonify({"success": True, "ads": ads})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/api/admin/ads")
@admin_required
def admin_list_ads():
    return jsonify({"success": True, "ads": ad_service.list_all()})


@bp.route("/api/admin/ads", methods=["POST"])
@admin_required
def admin_create_ad():
    data = request.get_json(silent=True) or {}
    image = _clean_image(data.get("image_url"))
    if not image:
        return fail("请上传广告图片或填写图片地址", 400)
    link = _clean_link(data.get("link_url"))
    if link is None:
        return fail("跳转链接必须是 http(s):// 或 / 开头的站内地址", 400)
    ad_id = ad_service.create(
        _clean_title(data.get("title")), image, link,
        bool(data.get("enabled", 1)), _clean_sort(data.get("sort_order")))
    return jsonify({"success": True, "id": ad_id, "message": "广告已添加"})


@bp.route("/api/admin/ads/<int:ad_id>", methods=["PUT"])
@admin_required
def admin_update_ad(ad_id):
    if not ad_service.get(ad_id):
        return fail("广告不存在", 404)
    data = request.get_json(silent=True) or {}
    fields = {}
    if "title" in data:
        fields["title"] = _clean_title(data.get("title"))
    if "image_url" in data:
        image = _clean_image(data.get("image_url"))
        if not image:
            return fail("图片地址无效", 400)
        fields["image_url"] = image
    if "link_url" in data:
        link = _clean_link(data.get("link_url"))
        if link is None:
            return fail("跳转链接必须是 http(s):// 或 / 开头的站内地址", 400)
        fields["link_url"] = link
    if "enabled" in data:
        fields["enabled"] = bool(data.get("enabled"))
    if "sort_order" in data:
        fields["sort_order"] = _clean_sort(data.get("sort_order"))
    if not fields:
        return fail("没有需要更新的内容", 400)
    ad_service.update(ad_id, fields)
    return jsonify({"success": True, "message": "已保存"})


@bp.route("/api/admin/ads/<int:ad_id>", methods=["DELETE"])
@admin_required
def admin_delete_ad(ad_id):
    if not ad_service.delete(ad_id):
        return fail("广告不存在", 404)
    return jsonify({"success": True, "message": "已删除"})


@bp.route("/api/admin/ads/upload", methods=["POST"])
@admin_required
def admin_upload_ad_image():
    file = request.files.get("image")
    if not file or not file.filename:
        return fail("请选择图片文件", 400)
    raw = file.read()
    if not raw:
        return fail("图片为空", 400)
    if len(raw) > _MAX_IMAGE:
        return fail("图片不能超过 4MB", 400)
    try:
        probe = Image.open(io.BytesIO(raw))
        probe.verify()
        fmt = (probe.format or "").upper()
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        return fail("不是有效的图片文件", 400)

    os.makedirs(_AD_DIR, exist_ok=True)
    if fmt == "GIF":
        # 保留动图
        name = secrets.token_hex(12) + ".gif"
        with open(os.path.join(_AD_DIR, name), "wb") as fh:
            fh.write(raw)
    else:
        img = ImageOps.exif_transpose(img).convert("RGB")
        if max(img.size) > _MAX_SIDE:
            img.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.LANCZOS)
        name = secrets.token_hex(12) + ".webp"
        img.save(os.path.join(_AD_DIR, name), "WEBP", quality=86, method=6)
    return jsonify({"success": True, "url": _UPLOAD_PREFIX + name})
