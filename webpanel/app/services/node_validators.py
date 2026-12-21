"""节点 host 校验（被 registry / guards 共用）。"""
import hmac
import re

_HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)"
                      r"(\.[A-Za-z0-9-]{1,63}(?<!-))*$")


def _valid_host(value):
    """节点 host：接受 IP 字面量或合法主机名，拒绝空白/控制字符。"""
    value = (value or "").strip()
    if not value or len(value) > 253:
        return False
    try:
        import ipaddress
        ipaddress.ip_address(value)
        return True
    except ValueError:
        pass
    return bool(_HOST_RE.match(value))


def token_matches(provided, expected):
    """常量时间比较令牌；按字节比较，任意 Unicode 输入都不会抛 TypeError。"""
    if provided is None or expected is None:
        return False
    a = str(provided).encode("utf-8", "surrogatepass")
    b = str(expected).encode("utf-8", "surrogatepass")
    if not a or not b:
        return False
    return hmac.compare_digest(a, b)
