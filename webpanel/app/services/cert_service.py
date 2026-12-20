"""SSL 证书存储与管理：PEM 文件保存在 CERTS_DIR（目录 0700 / 文件 0600）。

数据库 certificates 表保存元数据与文件路径；所有文件读写前均校验路径位于
CERTS_DIR 内，防止路径穿越；删除证书记录时同步清理对应 PEM 文件。
"""
import os
import re
import secrets
import tempfile
from datetime import datetime, timezone

from app.database import db
from config import config

_WEBPANEL_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MAX_PEM_BYTES = 128 * 1024
_CERT_MARKER = "-----BEGIN CERTIFICATE-----"
_KEY_MARKER = "PRIVATE KEY"
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_FILENAME_BAD_RE = re.compile(r"[^A-Za-z0-9._-]")
_DOMAIN_RE = re.compile(r"^(?:\*\.)?[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")


def certs_dir():
    raw = str(getattr(config, "CERTS_DIR", "") or "").strip()
    if not raw:
        raw = os.path.join(_WEBPANEL_DIR, "data", "certs")
    elif not os.path.isabs(raw):
        raw = os.path.join(_WEBPANEL_DIR, raw)
    return os.path.abspath(raw)


def ensure_certs_dir():
    path = certs_dir()
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _within_dir(path, base=None):
    base_real = os.path.realpath(base or certs_dir())
    try:
        target = os.path.realpath(str(path))
        return os.path.commonpath([base_real, target]) == base_real and target != base_real
    except (OSError, ValueError):
        return False


def _remove_quiet(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _write_private(path, data):
    """原子写入文件并设置 0600 权限。"""
    parent = os.path.dirname(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".cert-", dir=parent)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
        tmp = None
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if tmp:
            _remove_quiet(tmp)


def _now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _clean_name(raw):
    name = str(raw if raw is not None else "").strip()
    if not name:
        raise ValueError("证书名称不能为空")
    if len(name) > 100:
        raise ValueError("证书名称过长（最多 100 字符）")
    if _CONTROL_RE.search(name):
        raise ValueError("证书名称包含控制字符")
    return name


def _clean_domain(raw):
    domain = str(raw if raw is not None else "").strip().lower()
    if not domain:
        raise ValueError("域名不能为空")
    if len(domain) > 253:
        raise ValueError("域名过长（最多 253 字符）")
    if _CONTROL_RE.search(domain) or any(ch.isspace() for ch in domain):
        raise ValueError("域名包含非法字符")
    if not _DOMAIN_RE.match(domain):
        raise ValueError("域名格式无效")
    return domain


def _clean_pem(raw, marker, label):
    if not isinstance(raw, str):
        raise ValueError("%s必须为 PEM 文本" % label)
    text = raw.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("%s不能为空" % label)
    data = (text + "\n").encode("utf-8")
    if len(data) > _MAX_PEM_BYTES:
        raise ValueError("%s大小不能超过 128KB" % label)
    if marker not in text:
        raise ValueError("%s不是有效的 PEM（缺少 %s 标记）" % (label, marker))
    return text + "\n"


def _public_row(row):
    return {
        "id": row.get("id"),
        "name": row.get("name") or "",
        "domain": row.get("domain") or "",
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def _get_row(cert_id):
    try:
        cid = int(cert_id)
    except (TypeError, ValueError):
        return None
    return db.fetchone(
        "SELECT id, name, domain, cert_path, key_path, created_at, updated_at "
        "FROM certificates WHERE id = ?", (cid,))


def list_certs():
    rows = db.fetchall(
        "SELECT id, name, domain, created_at, updated_at "
        "FROM certificates ORDER BY id DESC") or []
    return [_public_row(r) for r in rows]


def create_cert(data):
    """返回 (cert_dict, None) 或 (None, (message, status))。"""
    data = data if isinstance(data, dict) else {}
    try:
        name = _clean_name(data.get("name"))
        domain = _clean_domain(data.get("domain"))
        cert_text = _clean_pem(data.get("cert_pem"), _CERT_MARKER, "证书 cert_pem")
        key_text = _clean_pem(data.get("key_pem"), _KEY_MARKER, "私钥 key_pem")
    except ValueError as exc:
        return None, (str(exc), 400)

    try:
        directory = ensure_certs_dir()
    except OSError as exc:
        print("[!] 创建证书目录失败: %s" % exc)
        return None, ("创建证书目录失败，请检查目录权限", 500)
    stem = secrets.token_hex(16)
    cert_path = os.path.join(directory, stem + "-cert.pem")
    key_path = os.path.join(directory, stem + "-key.pem")
    now = _now_text()
    try:
        _write_private(cert_path, cert_text.encode("utf-8"))
        _write_private(key_path, key_text.encode("utf-8"))
        cert_id = db.execute(
            "INSERT INTO certificates "
            "(name, domain, cert_path, key_path, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, domain, cert_path, key_path, now, now))
    except Exception as exc:  # noqa: BLE001
        _remove_quiet(cert_path)
        _remove_quiet(key_path)
        print("[!] 保存证书失败: %s" % exc)
        return None, ("保存证书失败，请检查目录权限与数据库", 500)
    row = _get_row(cert_id) or {
        "id": cert_id, "name": name, "domain": domain,
        "created_at": now, "updated_at": now,
    }
    return _public_row(row), None


def update_cert(cert_id, data):
    row = _get_row(cert_id)
    if not row:
        return None, ("证书不存在", 404)
    data = data if isinstance(data, dict) else {}
    fields = ("name", "domain", "cert_pem", "key_pem")
    if not any(key in data for key in fields):
        return _public_row(row), None
    try:
        name = _clean_name(data.get("name")) if "name" in data else str(row.get("name") or "")
        domain = (_clean_domain(data.get("domain")) if "domain" in data
                  else str(row.get("domain") or ""))
        cert_text = (_clean_pem(data.get("cert_pem"), _CERT_MARKER, "证书 cert_pem")
                     if "cert_pem" in data else None)
        key_text = (_clean_pem(data.get("key_pem"), _KEY_MARKER, "私钥 key_pem")
                    if "key_pem" in data else None)
    except ValueError as exc:
        return None, (str(exc), 400)

    try:
        directory = ensure_certs_dir()
    except OSError as exc:
        print("[!] 创建证书目录失败: %s" % exc)
        return None, ("创建证书目录失败，请检查目录权限", 500)
    cert_path = str(row.get("cert_path") or "")
    key_path = str(row.get("key_path") or "")
    if not cert_path or not _within_dir(cert_path, directory):
        cert_path = os.path.join(directory, secrets.token_hex(16) + "-cert.pem")
    if not key_path or not _within_dir(key_path, directory):
        key_path = os.path.join(directory, secrets.token_hex(16) + "-key.pem")
    try:
        if cert_text is not None:
            _write_private(cert_path, cert_text.encode("utf-8"))
        if key_text is not None:
            _write_private(key_path, key_text.encode("utf-8"))
        now = _now_text()
        db.execute(
            "UPDATE certificates SET name = ?, domain = ?, cert_path = ?, "
            "key_path = ?, updated_at = ? WHERE id = ?",
            (name, domain, cert_path, key_path, now, row["id"]))
    except Exception as exc:  # noqa: BLE001
        print("[!] 更新证书失败: %s" % exc)
        return None, ("更新证书失败", 500)
    new_row = _get_row(row["id"]) or row
    return _public_row(new_row), None


def delete_cert(cert_id):
    row = _get_row(cert_id)
    if not row:
        return False, ("证书不存在", 404)
    try:
        db.execute("DELETE FROM certificates WHERE id = ?", (row["id"],))
    except Exception as exc:  # noqa: BLE001
        print("[!] 删除证书记录失败: %s" % exc)
        return False, ("删除证书失败", 500)
    base = certs_dir()
    for path in (row.get("cert_path"), row.get("key_path")):
        text = str(path or "")
        if text and _within_dir(text, base):
            _remove_quiet(text)
    return True, None


def get_download(cert_id, part):
    """返回 ({path, filename}, None) 或 (None, (message, status))。"""
    part = str(part or "").strip().lower()
    if part not in ("cert", "key"):
        return None, ("part 仅支持 cert 或 key", 400)
    row = _get_row(cert_id)
    if not row:
        return None, ("证书不存在", 404)
    path = str((row.get("cert_path") if part == "cert" else row.get("key_path")) or "")
    if not path or not _within_dir(path, certs_dir()):
        return None, ("证书文件路径无效", 400)
    if not os.path.isfile(path):
        return None, ("证书文件不存在", 404)
    domain = str(row.get("domain") or "cert").strip() or "cert"
    safe_domain = _FILENAME_BAD_RE.sub("_", domain).strip("._") or "cert"
    return {"path": path, "filename": "%s-%s.pem" % (safe_domain, part)}, None
