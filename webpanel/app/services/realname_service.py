"""实名认证自动核验。

对接阿里云市场等 AppCode 接口（如身份证二要素核验：姓名 + 身份证号）。
接口地址、AppCode、参数名与判定值全部来自 .env；未配置时保持人工审核。
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from config import config


def is_configured():
    return bool(str(config.REALNAME_API_URL or "").strip()
                and str(config.REALNAME_API_APPCODE or "").strip())


def _values(raw):
    return {str(v).strip().lower() for v in str(raw or "").split(",") if str(v).strip()}


def _dig(data, path):
    node = data
    for part in str(path or "").split("."):
        if not part or not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _as_bool(value, success_values, fail_values):
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in success_values:
        return True
    if text in fail_values:
        return False
    return None


def _judge(payload):
    """返回 True=一致 / False=不一致 / None=无法判断。"""
    success_values = _values(config.REALNAME_API_SUCCESS_VALUES)
    fail_values = _values(config.REALNAME_API_FAIL_VALUES)
    if not isinstance(payload, dict):
        return None

    field = str(config.REALNAME_API_SUCCESS_FIELD or "").strip()
    if field:
        value = _dig(payload, field)
        if value is not None:
            return _as_bool(value, success_values, fail_values)

    for key in ("result", "code", "status", "success", "state", "resCode", "respCode"):
        if key in payload:
            verdict = _as_bool(payload.get(key), success_values, fail_values)
            if verdict is not None:
                return verdict

    for container in ("data", "result"):
        node = payload.get(container)
        if isinstance(node, dict):
            for key in ("result", "code", "status", "success", "state"):
                if key in node:
                    verdict = _as_bool(node.get(key), success_values, fail_values)
                    if verdict is not None:
                        return verdict
    return None


def _message(payload, fallback):
    if isinstance(payload, dict):
        for key in ("message", "msg", "desc", "remark", "reason"):
            text = payload.get(key)
            if text:
                return str(text)[:100]
        node = payload.get("data")
        if isinstance(node, dict):
            for key in ("message", "msg", "desc"):
                if node.get(key):
                    return str(node[key])[:100]
    return fallback


def verify(name, id_number):
    """返回 (status, message)；status: approved / rejected / pending。"""
    if not is_configured():
        return "pending", "实名信息已提交，等待管理员审核"

    url = str(config.REALNAME_API_URL).strip()
    if not url.lower().startswith(("http://", "https://")):
        return "pending", "实名接口地址配置无效，已转人工审核"

    fields = {
        str(config.REALNAME_API_NAME_FIELD or "name"): name,
        str(config.REALNAME_API_ID_FIELD or "idcard"): id_number,
    }
    method = str(config.REALNAME_API_METHOD or "POST").upper()
    headers = {
        "Authorization": "APPCODE " + str(config.REALNAME_API_APPCODE).strip(),
        "Accept": "application/json",
    }
    data = None
    if method == "GET":
        sep = "&" if "?" in url else "?"
        url = url + sep + urllib.parse.urlencode(fields)
    else:
        data = urllib.parse.urlencode(fields).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=max(3, int(config.REALNAME_API_TIMEOUT or 8))) as resp:
            body = resp.read().decode("utf-8", "ignore")
            status = resp.status
    except urllib.error.HTTPError as exc:
        # 401/403 多为 AppCode 失效；其它 4xx/5xx 也走人工审核
        return "pending", "实名接口暂时不可用（HTTP %s），已转人工审核" % exc.code
    except (urllib.error.URLError, OSError):
        return "pending", "实名接口连接失败，已转人工审核"

    if status != 200:
        return "pending", "实名接口暂时不可用，已转人工审核"

    try:
        payload = json.loads(body) if body.strip() else {}
    except ValueError:
        text = body.strip().lower()
        success = _values(config.REALNAME_API_SUCCESS_VALUES)
        fail = _values(config.REALNAME_API_FAIL_VALUES)
        if any(v and v in text for v in success):
            return "approved", "自动核验通过"
        if any(v and v in text for v in fail):
            return "rejected", "姓名与身份证号不一致"
        return "pending", "实名接口返回无法解析，已转人工审核"

    verdict = _judge(payload)
    if verdict is True:
        return "approved", "自动核验通过"
    if verdict is False:
        return "rejected", _message(payload, "姓名与身份证号不一致")
    return "pending", "实名接口返回无法判断，已转人工审核"
