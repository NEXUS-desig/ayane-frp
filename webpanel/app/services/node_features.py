"""节点扩展属性的校验、归一化与到期判定（共享给注册/元数据/安装票据/隧道/回源）。

到期口径：`expires_at` 为 `YYYY-MM-DD`，按北京时间（UTC+8）自然日比较；
到期日当天仍可用，次日 00:00 起视为过期（`expired=True`）。
"""
import re
from datetime import datetime, timedelta, timezone

BEIJING_TZ = timezone(timedelta(hours=8))
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_TEXT_RE = re.compile(r"[\"'`\\$;&|<>]")

FEATURE_DEFAULTS = {
    "region": "",
    "bandwidth_mbps": 0,
    "admin_port": 0,
    "allowed_ports": "",
    "expires_at": "",
    "is_overseas": 0,
}


def beijing_today():
    """北京时间今天的 YYYY-MM-DD 字符串。"""
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def is_expired(expires_at, today=None):
    """expires_at 非空且早于今天（北京时间）视为已过期；空/非法值按未过期处理。"""
    text = str(expires_at or "").strip()
    if not text or not _DATE_RE.match(text):
        return False
    return text < (today or beijing_today())


def normalize_region(raw):
    text = str(raw if raw is not None else "").strip()
    if len(text) > 64:
        raise ValueError("区域名称过长（最多 64 字符）")
    if _CONTROL_RE.search(text) or _UNSAFE_TEXT_RE.search(text):
        raise ValueError("区域名称包含不安全字符")
    return text


def normalize_expires_at(raw):
    text = str(raw if raw is not None else "").strip()
    if not text:
        return ""
    if not _DATE_RE.match(text):
        raise ValueError("到期日期格式无效，应为 YYYY-MM-DD")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise ValueError("到期日期无效，应为 YYYY-MM-DD")
    return text


def _normalize_int(raw, label, min_v, max_v):
    if raw is None or raw == "":
        return 0
    if isinstance(raw, bool):
        raise ValueError("%s必须为 %d-%d 的整数" % (label, min_v, max_v))
    if isinstance(raw, float):
        if not raw.is_integer():
            raise ValueError("%s必须为 %d-%d 的整数" % (label, min_v, max_v))
        value = int(raw)
    else:
        text = str(raw).strip()
        if text == "":
            return 0
        try:
            value = int(text)
        except (TypeError, ValueError):
            raise ValueError("%s必须为 %d-%d 的整数" % (label, min_v, max_v))
    if value < min_v or value > max_v:
        raise ValueError("%s必须在 %d-%d 之间" % (label, min_v, max_v))
    return value


def normalize_bandwidth_mbps(raw):
    return _normalize_int(raw, "带宽 bandwidth_mbps", 0, 100000)


def normalize_admin_port(raw):
    return _normalize_int(raw, "管理端口 admin_port", 0, 65535)


def normalize_is_overseas(raw):
    if raw is None or raw == "":
        return 0
    if isinstance(raw, bool):
        return 1 if raw else 0
    if isinstance(raw, (int, float)):
        if raw == 0:
            return 0
        if raw == 1:
            return 1
        raise ValueError("is_overseas 必须为 0 或 1")
    text = str(raw).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return 1
    if text in ("0", "false", "no", "off", ""):
        return 0
    raise ValueError("is_overseas 必须为 0 或 1")


def normalize_allowed_ports(raw, parse_fn=None):
    text = str(raw if raw is not None else "").strip()
    if len(text) > 255:
        raise ValueError("允许端口范围过长（最多 255 字符）")
    if not text:
        return ""
    if _CONTROL_RE.search(text) or _UNSAFE_TEXT_RE.search(text):
        raise ValueError("端口范围格式无效，示例：10000-20000,30000")
    if parse_fn is None:
        from .node_registry import RegistryMixin
        parse_fn = RegistryMixin.parse_port_spec
    try:
        ranges = parse_fn(text)
    except (TypeError, ValueError):
        raise ValueError("端口范围格式无效，示例：10000-20000,30000")
    if not ranges:
        raise ValueError("端口范围格式无效，示例：10000-20000,30000")
    return text


def extract_features(data, existing=None, parse_fn=None):
    """从 data 提取并校验扩展属性；data 未提供的键沿用 existing（无则默认值）。

    返回 (fields_dict|None, error_message|None)。
    """
    data = data if isinstance(data, dict) else {}
    source = existing if isinstance(existing, dict) else {}

    def pick(key):
        if key in data:
            return data.get(key)
        if existing is not None:
            return source.get(key)
        return FEATURE_DEFAULTS[key]

    try:
        fields = {
            "region": normalize_region(pick("region")),
            "bandwidth_mbps": normalize_bandwidth_mbps(pick("bandwidth_mbps")),
            "admin_port": normalize_admin_port(pick("admin_port")),
            "allowed_ports": normalize_allowed_ports(pick("allowed_ports"), parse_fn),
            "expires_at": normalize_expires_at(pick("expires_at")),
            "is_overseas": normalize_is_overseas(pick("is_overseas")),
        }
    except ValueError as exc:
        return None, str(exc)
    return fields, None


def apply_feature_defaults(node):
    """保证节点字典始终带有契约字段（类型归一化），并写入 expired 标记。"""
    node = dict(node or {})

    def _int(key, default=0):
        try:
            return int(node.get(key) if node.get(key) not in (None, "") else default)
        except (TypeError, ValueError):
            return default

    node["region"] = str(node.get("region") or "")
    node["bandwidth_mbps"] = _int("bandwidth_mbps")
    node["admin_port"] = _int("admin_port")
    node["allowed_ports"] = str(node.get("allowed_ports") or "")
    node["expires_at"] = str(node.get("expires_at") or "")
    node["is_overseas"] = _int("is_overseas")

    raw_latency = node.get("latency_ms")
    if raw_latency in (None, ""):
        node["latency_ms"] = None
    else:
        try:
            node["latency_ms"] = float(raw_latency)
        except (TypeError, ValueError):
            node["latency_ms"] = None
    node["latency_checked_at"] = str(node.get("latency_checked_at") or "")
    node["expired"] = is_expired(node["expires_at"])
    return node
