"""广告位数据访问。

广告是管理员在后台配置的控制台横幅：图片 + 可选跳转链接。
"""
from app.database import db

_COLUMNS = "id, title, image_url, link_url, enabled, sort_order, created_at"


def list_enabled():
    rows = db.fetchall(
        "SELECT %s FROM ads WHERE enabled = 1 ORDER BY sort_order ASC, id ASC" % _COLUMNS)
    return [dict(r) for r in rows]


def list_all():
    rows = db.fetchall("SELECT %s FROM ads ORDER BY sort_order ASC, id ASC" % _COLUMNS)
    return [dict(r) for r in rows]


def get(ad_id):
    row = db.fetchone("SELECT %s FROM ads WHERE id = ?" % _COLUMNS, (ad_id,))
    return dict(row) if row else None


def create(title, image_url, link_url="", enabled=1, sort_order=0):
    return db.execute(
        "INSERT INTO ads (title, image_url, link_url, enabled, sort_order) "
        "VALUES (?, ?, ?, ?, ?)",
        (title, image_url, link_url, 1 if enabled else 0, int(sort_order)))


def update(ad_id, fields):
    """按传入字段局部更新；返回受影响行数。"""
    allowed = ("title", "image_url", "link_url", "enabled", "sort_order")
    sets, params = [], []
    for key in allowed:
        if key not in fields:
            continue
        sets.append("%s = ?" % key)
        value = fields[key]
        if key == "enabled":
            value = 1 if value else 0
        elif key == "sort_order":
            value = int(value)
        params.append(value)
    if not sets:
        return 0
    params.append(ad_id)
    return db.execute_rowcount("UPDATE ads SET %s WHERE id = ?" % ", ".join(sets), params)


def delete(ad_id):
    return db.execute_rowcount("DELETE FROM ads WHERE id = ?", (ad_id,))
