"""节点 host 校验（被 registry / guards 共用）。"""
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
