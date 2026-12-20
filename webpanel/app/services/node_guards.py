"""节点接口的输入校验与注册限流（与路由解耦，便于单测）。"""
import ipaddress
import os
import re
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from flask import jsonify, request

from .node_validators import _valid_host

# ── 未认证注册的限流（按 IP，默认 5 次/分钟） ───────────────────────────────
from config import config

_REGISTER_WINDOW = 60
_REGISTER_LIMIT = max(1, int(config.NODE_REGISTER_RATE))
_register_buckets = {}
_register_lock = threading.Lock()

# 用户输入中绝对不允许出现的字符（shell / systemd EnvironmentFile / TOML 注入面）
_FORBIDDEN_CHARS = set("\"'`\\$;&|<>")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HOST_ONLY_RE = re.compile(r"^[A-Za-z0-9._:\-]+$")
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


def _client_ip():
    """限流用客户端 IP。

    Waitress 默认会剥离 X-Forwarded-For，因此本机反代/测试场景下额外支持
    X-CloudFRP-Client-IP / X-Real-IP。仅在直连对端是回环地址时才采信这些头，
    外部客户端无法伪造。
    """
    remote = request.remote_addr or "unknown"
    if remote in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        for header in ("X-CloudFRP-Client-IP", "X-Real-IP", "X-Forwarded-For"):
            forwarded = (request.headers.get(header) or "").split(",")[0].strip()
            if forwarded:
                try:
                    ipaddress.ip_address(forwarded)
                    return forwarded
                except ValueError:
                    continue
    return remote


def _check_registration_rate(ip):
    """返回 0 表示放行，否则返回建议重试秒数。"""
    now = time.time()
    with _register_lock:
        bucket = _register_buckets.setdefault(ip, [])
        bucket[:] = [ts for ts in bucket if now - ts < _REGISTER_WINDOW]
        if len(bucket) >= _REGISTER_LIMIT:
            return max(1, int(_REGISTER_WINDOW - (now - bucket[0])) + 1)
        bucket.append(now)
        if len(_register_buckets) > 1024:
            stale = [key for key, hits in _register_buckets.items()
                     if not hits or now - hits[-1] > _REGISTER_WINDOW]
            for key in stale:
                _register_buckets.pop(key, None)
    return 0


def _rate_limited_response(retry_after):
    resp = jsonify({
        "success": False,
        "error": "注册请求过于频繁，请稍后再试",
        "code": "RATE_LIMITED",
        "retry_after": retry_after,
    })
    resp.status_code = 429
    resp.headers["Retry-After"] = str(retry_after)
    return resp


# ── 安装脚本参数校验 ─────────────────────────────────────────────────────────
def _validate_name(raw):
    name = (raw or "").strip()
    if len(name) > 100:
        raise ValueError("节点名称过长（最多 100 字符）")
    if _CONTROL_RE.search(name):
        raise ValueError("节点名称包含控制字符")
    if any(ch in _FORBIDDEN_CHARS for ch in name):
        raise ValueError("节点名称包含不安全字符（不允许引号、反斜杠、$、;、&、|、<、>）")
    return name


def _validate_host(raw):
    host = (raw or "").strip()
    if not host:
        return ""              # 允许留空，由安装脚本自动探测公网 IP
    if not _valid_host(host):
        raise ValueError("节点地址 host 格式无效")
    return host


def _validate_port(raw):
    try:
        port = int(str(raw if raw not in (None, "") else "7000"))
    except (TypeError, ValueError):
        raise ValueError("端口必须为整数")
    if port < 1 or port > 65535:
        raise ValueError("端口号必须在 1-65535 之间")
    return port


def _validate_panel(raw):
    panel = (raw or "").strip()
    if not panel:
        raise ValueError("面板地址不能为空")
    if _CONTROL_RE.search(panel) or any(ch.isspace() for ch in panel):
        raise ValueError("面板地址包含空白或控制字符")
    if any(ch in _FORBIDDEN_CHARS for ch in panel):
        raise ValueError("面板地址包含不安全字符")
    parts = urlsplit(panel)
    if parts.scheme not in ("http", "https"):
        raise ValueError("面板地址必须以 http:// 或 https:// 开头")
    if parts.username or parts.password:
        raise ValueError("面板地址不允许包含用户名/密码")
    if parts.query or parts.fragment:
        raise ValueError("面板地址不允许包含查询参数或锚点")
    host = parts.hostname or ""
    if not host or not _valid_host(host):
        raise ValueError("面板地址主机名无效")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("面板地址端口无效")
    path = parts.path or ""
    if path and not re.match(r"^/[A-Za-z0-9._~/\-]*$", path):
        raise ValueError("面板地址路径包含不安全字符")
    if ".." in path.split("/"):
        raise ValueError("面板地址路径不允许包含 ..")
    netloc = host
    if ":" in host and not host.startswith("["):
        netloc = "[%s]" % host
    if port:
        netloc = "%s:%d" % (netloc, port)
    return urlunsplit((parts.scheme, netloc, path.rstrip("/"), "", ""))


def _safe_frp_token(raw):
    token = str(raw or "").strip()
    return token if _SAFE_TOKEN_RE.match(token) else None
