"""页面路由（HTML），与 JSON API 分离。

以 add_url_rule + 显式 endpoint 注册，保持 url_for('login') / url_for('dashboard')
等历史 endpoint 名称不变，避免模板与旧链接失效。
"""
from flask import make_response, redirect, render_template, request, session, url_for

from config import config
from .api.captcha_api import captcha_ok
from .security import (clear_login_failures, client_ip, login_precheck,
                       record_login_failure)

_POLICY_PAGES = {
    "terms": ("服务条款", "使用绫音FRP 前请阅读以下条款", "terms"),
    "content-policy": ("内容策略", "禁止发布的内容与处置方式", "content"),
    "privacy": ("隐私政策", "我们收集哪些信息，以及如何使用与保护", "privacy"),
    "contact": ("联系方式", "获取帮助与反馈问题的渠道", "contact"),
    "open-source": ("开源组件", "绫音FRP 使用的开源项目与许可证", "opensource"),
    "api-docs": ("API 文档", "面板公开接口与调用说明", "api"),
}


def _logged_in():
    if "username" not in session:
        return False
    from .services.user_service import user_service as us
    status, info = us.check_session(
        session.get("username"), session.get("user_id"), session.get("pw"))
    if status != "ok":
        session.clear()
        return False
    _user, fp = info
    if session.get("pw") != fp:
        session["pw"] = fp
    return True


def home():
    """官网首页：实时统计与会员等级来自数据库，失败时退回静态展示。"""
    ctx = {"user_count": 0, "tunnel_count": 0, "node_count": 0, "levels": []}
    try:
        from .database import db

        def _count(sql):
            row = db.fetchone(sql) or {}
            try:
                return int(row.get("n") or 0)
            except (TypeError, ValueError):
                return 0

        ctx["user_count"] = _count("SELECT COUNT(*) AS n FROM users")
        ctx["tunnel_count"] = _count("SELECT COUNT(*) AS n FROM tunnels")
        # 公开首页只统计已通过审核的捐赠节点，避免把待审核/已驳回节点算进去
        ctx["node_count"] = _count(
            "SELECT COUNT(*) AS n FROM nodes WHERE COALESCE(approved, 0) = 1")
        # 官网只展示常规等级：排除后台定制/永久套餐，最多 4 档
        rows = db.fetchall(
            "SELECT level_name, points_required, speed_limit, tunnel_limit, node_limit, "
            "domain_limit, ssl_limit FROM membership_levels "
            "WHERE level_name NOT LIKE '%定制%' AND level_name NOT LIKE '%永久%' "
            "AND COALESCE(duration_days, 30) < 99999 "
            "ORDER BY points_required ASC, id ASC LIMIT 4") or []
        ctx["levels"] = [dict(r) for r in rows]
    except Exception:  # noqa: BLE001 - 首页不能因统计失败打不开
        pass
    return render_template("home.html", **ctx)


def login():
    if request.method == "GET":
        return render_template("auth.html")

    username = request.form.get("username")
    password = request.form.get("password")
    ip = client_ip()

    from .services.user_service import user_service as us
    # 归一为账号真实用户名：防止用「用户名 / 邮箱」交替尝试绕过失败锁定
    lock_name = us.resolve_login_username(username)

    ok, msg, retry = login_precheck(lock_name, ip)
    if not ok:
        resp = make_response(render_template("auth.html", error=msg))
        resp.status_code = 429
        resp.headers["Retry-After"] = str(retry)
        return resp

    if not captcha_ok(request.form.get("captcha_id")):
        return render_template("auth.html", error="请完成图片验证码")

    success, user = us.login(username, password)
    if success:
        until = us.banned_until(user["username"])
        if until:
            return render_template("auth.html", error="账号因流量风控被临时限制至 %s" % until)
        clear_login_failures(lock_name, ip)
        clear_login_failures(user["username"], ip)
        # 防会话固定：登录成功后重建会话
        session.clear()
        # 勾选"保持登录状态"才使用长期会话
        session.permanent = request.form.get("remember") is not None
        session["username"] = user["username"]
        session["user_id"] = user["id"]
        # 密码指纹：改密/管理员重置后旧会话自动失效
        session["pw"] = us.password_fingerprint(user.get("password"))
        return redirect(url_for("dashboard"))
    record_login_failure(lock_name, ip)
    return render_template("auth.html", error="用户名/邮箱或密码错误")


def register():
    if request.method == "GET":
        return render_template("auth.html")

    from .services import email_service
    from .services.user_service import user_service as us

    username = request.form.get("username")
    password = request.form.get("password")
    email = (request.form.get("email") or "").strip().lower()
    email_code = request.form.get("email_code", "")

    if not email_service.is_configured():
        return render_template("auth.html", error="邮箱服务未配置，暂时无法注册，请联系管理员")

    # 先做能立即判断的检查，避免验证码被无谓消耗
    if us.get_by_username(username):
        return render_template("auth.html", error="用户名已被使用")
    if us.get_by_email(email):
        return render_template("auth.html", error="邮箱已被注册")

    ok, msg = email_service.consume_code_for_email(email, "register", email_code)
    if not ok:
        return render_template("auth.html", error=msg)

    success, message = us.register(username, password, email)
    if success:
        return render_template("auth.html", success="注册成功，请登录")
    return render_template("auth.html", error=message)


def logout():
    session.clear()
    return redirect(url_for("login"))


def _spa_page():
    if not _logged_in():
        return redirect(url_for("login"))
    return render_template("app.html", username=session["username"],
                           public_panel_url=config.PUBLIC_PANEL_URL)


def docs():
    return render_template("docs.html", username=session.get("username"))


def about():
    return redirect(url_for("docs"))


def favicon():
    from flask import current_app
    return current_app.response_class("", status=204, mimetype="image/x-icon")


def robots_txt():
    from flask import current_app
    body = "User-agent: *" + chr(10) + "Disallow: /" + chr(10)
    return current_app.response_class(body, mimetype="text/plain")


def _policy(slug):
    title, subtitle, page = _POLICY_PAGES[slug]
    return render_template("policy.html", title=title, subtitle=subtitle, page=page)


def _policy_view(slug):
    def view():
        return _policy(slug)
    view.__name__ = "policy_" + slug.replace("-", "_")
    return view


def register_pages(app):
    """注册页面路由，显式保持历史 endpoint 名称。"""
    rules = [
        ("/", "home", home, ["GET"]),
        ("/login", "login", login, ["GET", "POST"]),
        ("/register", "register", register, ["GET", "POST"]),
        ("/logout", "logout", logout, ["GET"]),
        ("/favicon.ico", "favicon", favicon, ["GET"]),
        ("/robots.txt", "robots_txt", robots_txt, ["GET"]),
        ("/dashboard", "dashboard", _spa_page, ["GET"]),
        ("/index", "dashboard", _spa_page, ["GET"]),
        ("/nodes", "nodes_page", _spa_page, ["GET"]),
        ("/user-center", "user_center", _spa_page, ["GET"]),
        ("/points-shop", "points_shop", _spa_page, ["GET"]),
        ("/docs", "docs", docs, ["GET"]),
        ("/about", "about", about, ["GET"]),
    ]
    for rule, endpoint, view, methods in rules:
        app.add_url_rule(rule, endpoint=endpoint, view_func=view, methods=methods)

    for slug in _POLICY_PAGES:
        app.add_url_rule("/" + slug, endpoint="policy_" + slug.replace("-", "_"),
                         view_func=_policy_view(slug), methods=["GET"])
