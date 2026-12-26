"""Web 安全加固：响应头 / CSP、限流、登录锁定、CSRF 同源校验、会话固定防护。"""
import re
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse, unquote

from flask import jsonify, render_template, request, session

_LOCK = threading.Lock()
_RATE = defaultdict(deque)
_FAIL = {}

LOGIN_MAX_FAIL = 5
LOGIN_WINDOW = 15 * 60
LOGIN_BLOCK = 15 * 60

_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "media-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)

_HEARTBEAT = re.compile(r"^/api/nodes/[^/]+/heartbeat$")

# 常见采集器 / 扫描器 UA（正常浏览器和启动器不受影响）
_BAD_UA = (
    # 漏洞扫描 / 渗透工具
    "sqlmap", "nikto", "nuclei", "nessus", "openvas", "acunetix", "netsparker",
    "burpsuite", "burp collaborator", "zaproxy", "owasp zap", "dirsearch",
    "gobuster", "ffuf", "feroxbuster", "wpscan", "joomscan", "droopescan",
    "masscan", "zgrab", "nmap", "hydra", "arachni", "w3af", "whatweb",
    "wafw00f", "xsstrike", "commix", "dalfox", "subfinder", "httpx",
    "katana", "naabu", "amass", "assetnote", "shodan", "censys", "zoomeye",
    "binaryedge", "rapid7", "qualys", "tenable", "invicti", "detectify",
    "probely", "intruder", "appscan", "paros", "webinspect", "skipfish",
    "dirbuster", "dirb", "wfuzz", "patator", "medusa", "ncrack",
    "metasploit", "cobalt strike", "beef", "xray", "goby", "fscan",
    "vulmap", "pocsuite", "tangscan", "bugscan", "w13scan", "wpscan",
    # 商业 SEO / AI 采集器
    "ahrefs", "semrush", "mj12bot", "dotbot", "bytespider", "petalbot",
    "gptbot", "ccbot", "claudebot", "claude-web", "anthropic-ai",
    "perplexitybot", "youbot", "meta-externalagent", "diffbot", "omgili",
    "imagesiftbot", "google-extended", "applebot", "amazonbot", "cohere-ai",
    "googlebot", "bingbot", "yandexbot", "baiduspider", "duckduckbot",
)
# 只在 HTML 页面拦截的命令行/脚本 UA（API 安装脚本、节点心跳不受影响）
_SCRIPT_UA = (
    "curl/", "wget/", "python-requests", "python-urllib", "aiohttp",
    "httpx/", "go-http-client", "java/", "okhttp", "libwww-perl",
    "lwp-", "mechanize", "scrapy", "node-fetch", "axios/", "httpclient",
)
# 查询串里的典型攻击载荷
_ATTACK_QUERY = re.compile(
    r"(union\s+select|information_schema|sleep\(\s*\d|benchmark\(|"
    r"\.\./\.\./|/etc/passwd|php://|<script|onerror\s*=|javascript:|"
    r"cmd=|exec\(|base64_decode\(|jndi:|%00)",
    re.IGNORECASE)
_BAD_PATH = re.compile(
    r"(^/\.|/\.git|/\.env|/\.ds_store|/wp-|/wordpress|/phpmyadmin|"
    r"/xmlrpc|/vendor/|/adminer|/actuator|/server-status|/cgi-bin|"
    r"/boaform|/hnap1|/login\.php|/config\.php|/backup\.zip)",
    re.IGNORECASE)
_404_HITS = defaultdict(deque)
_ABUSE = defaultdict(deque)
_BANNED = {}
_HONEYPOT = "/__trap"


def client_ip():
    """真实客户端 IP（用于展示）。"""
    return (request.remote_addr or "unknown").strip()


def _rate_bucket_ip(ip=None):
    """限流键：IPv4 原样；IPv6 归并到 /64，避免换地址绕过。"""
    value = (ip or client_ip()).strip()
    if ":" not in value:
        return value
    try:
        import ipaddress
        addr = ipaddress.ip_address(value)
        if addr.version == 6:
            return str(ipaddress.ip_network("%s/64" % addr, strict=False))
    except ValueError:
        pass
    return value


def _is_banned(ip):
    until = _BANNED.get(ip)
    if not until:
        return False
    if until > time.time():
        return True
    _BANNED.pop(ip, None)
    return False


def _note_abuse(ip):
    """同一 IP 频繁触发限流 → 封禁 1 小时。"""
    now = time.time()
    q = _ABUSE[ip]
    q.append(now)
    while q and now - q[0] > 600:
        q.popleft()
    if len(q) >= 30:
        ban_ip(ip, 3600)
        q.clear()


def ban_ip(ip, seconds=24 * 3600):
    now = time.time()
    if len(_BANNED) > 10000:
        for key in [k for k, until in _BANNED.items() if until < now]:
            _BANNED.pop(key, None)
    _BANNED[ip] = now + seconds


def _rate_rule(method, path):
    if method == "POST" and path == "/login":
        return 30, 300
    if method == "POST" and path == "/register":
        return 10, 3600
    if method == "POST" and path == "/api/register/send-code":
        return 5, 300
    if method == "POST" and path == "/api/email/send-code":
        return 10, 300
    if path == "/api/captcha/new":
        return 60, 60
    if method == "POST" and path == "/api/redeem-code":
        return 10, 300
    if method == "POST" and path == "/api/membership/exchange":
        return 10, 60
    if method == "POST" and path == "/api/server-orders":
        return 5, 3600
    if method == "POST" and path == "/api/realname/submit":
        return 5, 3600
    if method == "POST" and path == "/api/checkin":
        return 10, 60
    if method == "POST" and _HEARTBEAT.match(path):
        return 300, 60
    return None


def _allow(key, limit, window):
    now = time.time()
    with _LOCK:
        if len(_RATE) > 20000:
            for k in [k for k, q in _RATE.items() if not q or now - q[-1] > 300]:
                _RATE.pop(k, None)
        q = _RATE[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False, int(window - (now - q[0])) + 1
        q.append(now)
        return True, 0


def _fail_entry(key):
    entry = _FAIL.get(key)
    if not entry:
        return None
    if entry.get("until", 0) > time.time():
        return entry
    if time.time() - entry.get("first", 0) > LOGIN_WINDOW:
        _FAIL.pop(key, None)
        return None
    return entry


def _login_key(username, ip):
    return "lu:%s:%s" % (str(username or "").strip().lower(), ip)


def login_precheck(username, ip):
    with _LOCK:
        entry = _fail_entry(_login_key(username, ip))
        if entry and entry.get("until", 0) > time.time():
            return False, "尝试次数过多，请 15 分钟后再试", int(entry["until"] - time.time())
    return True, "", 0


def record_login_failure(username, ip):
    now = time.time()
    key = _login_key(username, ip)
    with _LOCK:
        if len(_FAIL) > 5000:
            for k in [k for k, v in _FAIL.items() if v.get("until", 0) < now]:
                _FAIL.pop(k, None)
        entry = _fail_entry(key) or {"count": 0, "first": now, "until": 0}
        entry["count"] = entry.get("count", 0) + 1
        if entry["count"] >= LOGIN_MAX_FAIL:
            entry["until"] = now + LOGIN_BLOCK
            entry["count"] = 0
            entry["first"] = now
        _FAIL[key] = entry


def clear_login_failures(username, ip):
    with _LOCK:
        _FAIL.pop(_login_key(username, ip), None)


def _same_origin():
    origin = request.headers.get("Origin")
    if origin:
        if origin == "null":
            return False
        try:
            if urlparse(origin).netloc.lower() != request.host.lower():
                return False
        except ValueError:
            return False
    referer = request.headers.get("Referer")
    if referer:
        # 只比较主机（含端口），不要求协议一致：反代 HTTPS/HTTP 切换时 Referer 的 scheme 可能不同
        try:
            if urlparse(referer).netloc.lower() != request.host.lower():
                return False
        except ValueError:
            return False
    return True


def init_security(app):
    @app.before_request
    def _security_before():
        path = request.path
        method = request.method
        ip = client_ip()
        ip_key = _rate_bucket_ip(ip)

        if _is_banned(ip_key) and path != "/api/health":
            if path.startswith("/api/"):
                return jsonify({"success": False, "message": "访问已被限制"}), 403
            return "Forbidden", 403

        if path == _HONEYPOT:
            ban_ip(ip_key)
            return "Not Found", 404

        if method.upper() in ("TRACE", "TRACK"):
            return "Method Not Allowed", 405

        # 允许 ACME HTTP-01 校验路径，其余 /. 开头的扫描路径一律 404
        if ".." in path or (not path.startswith("/.well-known/") and _BAD_PATH.search(path)):
            return "Not Found", 404

        ua = (request.headers.get("User-Agent") or "").lower()
        client_hdr = (request.headers.get("X-CloudFRP-Client") or "").lower() == "launcher"
        if ua and any(token in ua for token in _BAD_UA):
            ban_ip(ip_key)
            print("[security] banned scanner UA: %s (%s)" % (ip, ua[:80]), flush=True)
            if path.startswith("/api/"):
                return jsonify({"success": False, "message": "Forbidden"}), 403
            return "Forbidden", 403

        is_page = not path.startswith("/api/") and not path.startswith("/static/")
        if is_page and not client_hdr:
            if not ua:
                ban_ip(ip_key, 3600)
                return "Forbidden", 403
            if any(token in ua for token in _SCRIPT_UA):
                # 命令行访问 HTML 只拦截，不封 IP，避免误伤监控/调试
                return "Forbidden", 403

        # 捐赠安装脚本的 panel 参数由接口自身严格校验，避免测试/合法调用被 WAF 误封
        if request.query_string and path != "/api/nodes/donate-install.sh":
            try:
                qs = unquote(request.query_string.decode("utf-8", "ignore"))
            except Exception:
                qs = ""
            match = _ATTACK_QUERY.search(qs)
            if match:
                ban_ip(ip_key)
                print("[security] banned attack query: %s qs=%r hit=%r" % (ip, qs[:160], match.group(0)), flush=True)
                if path.startswith("/api/"):
                    return jsonify({"success": False, "message": "Forbidden"}), 403
                return "Forbidden", 403

        # 全局 API 限流：所有客户端 1200 次/分钟，防批量拉取
        if path.startswith("/api/") and path != "/api/health":
            ok, retry = _allow("api:%s" % ip_key, 1200, 60)
            if not ok:
                _note_abuse(ip_key)
                r = app.make_response(jsonify({"success": False, "message": "请求过于频繁，请稍后再试"}))
                r.status_code = 429
                r.headers["Retry-After"] = str(retry)
                return r

        # 页面级限流：同一 IP 每分钟最多 120 次页面请求（静态资源不计）
        if not path.startswith("/api/") and not path.startswith("/static/"):
            ok, retry = _allow("page:%s" % ip_key, 120, 60)
            if not ok:
                _note_abuse(ip_key)
                r = app.make_response("请求过于频繁，请稍后再试")
                r.status_code = 429
                r.headers["Retry-After"] = str(retry)
                return r

        # 数据库恢复期间（维护模式）拒绝写请求，避免与恢复过程交叉写入
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            try:
                from .services import backup_service as _bs
                if _bs.MAINTENANCE and path != "/api/admin/backup/restore":
                    return jsonify({"success": False,
                                    "message": "正在恢复数据，请稍后再试"}), 503
            except Exception:
                pass

        # 除了管理员恢复备份，其他请求不允许超大体积（防止内存耗尽）
        limit = 64 * 1024 * 1024 if path == "/api/admin/backup/restore" else 12 * 1024 * 1024
        if request.content_length and request.content_length > limit:
            if path.startswith("/api/"):
                return jsonify({"success": False, "message": "请求体过大"}), 413
            return "请求体过大", 413
        if method in ("POST", "PUT", "PATCH", "DELETE") and not _same_origin():
            if path.startswith("/api/"):
                return jsonify({"success": False, "message": "请求来源不合法"}), 403
            return "请求来源不合法", 403

        rule = _rate_rule(method, path)
        if rule:
            ok, retry = _allow("%s:%s:%s" % (ip_key, method, path), *rule)
            if not ok:
                _note_abuse(ip_key)
                resp = (jsonify({"success": False, "message": "请求过于频繁，请稍后再试"})
                        if path.startswith("/api/") else
                        "请求过于频繁，请稍后再试")
                r = app.make_response(resp)
                r.status_code = 429
                r.headers["Retry-After"] = str(retry)
                return r
        return None

    @app.after_request
    def _security_headers(resp):
        if (resp.status_code == 404 and not request.path.startswith("/static/")
                and not request.path.startswith("/api/")
                and request.path not in ("/favicon.ico",)):
            ip = _rate_bucket_ip()
            now = time.time()
            q = _404_HITS[ip]
            q.append(now)
            while q and now - q[0] > 300:
                q.popleft()
            if len(q) >= 20:
                ban_ip(ip, 3600)
                q.clear()
                print("[security] banned 404 flood: %s" % ip, flush=True)
            if len(_404_HITS) > 10000:
                for k in [k for k, v in _404_HITS.items() if not v or now - v[-1] > 300]:
                    _404_HITS.pop(k, None)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive, nosnippet"
        resp.headers.setdefault("Content-Security-Policy", _CSP)
        if request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security",
                                    "max-age=31536000; includeSubDomains")
        if request.path.startswith("/api/") or request.path in ("/login", "/register", "/dashboard"):
            resp.headers.setdefault("Cache-Control", "no-store")
        # 不暴露服务端软件版本
        resp.headers.pop("Server", None)
        return resp

    @app.errorhandler(413)
    def _too_large(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "上传文件过大"}), 413
        return "上传文件过大", 413

    @app.errorhandler(500)
    def _server_error(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "服务器内部错误"}), 500
        return render_template("error.html"), 500
