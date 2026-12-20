"""应用工厂：配置、会话、安全、数据层、蓝图与后台任务的唯一装配点。

server.py 只负责 create_app() 和启动，不再承载任何路由或业务装配。
"""
import os
import secrets
from datetime import timedelta

from flask import Flask, render_template
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ProxyAwareSessionInterface(SecureCookieSessionInterface):
    """HTTPS（含反代 X-Forwarded-Proto）时给会话 Cookie 加 Secure，HTTP 下不加。"""

    def get_cookie_secure(self, app):
        from flask import request
        return bool(request.is_secure or app.config.get("SESSION_COOKIE_SECURE", False))


def create_app():
    app = Flask(
        __name__,
        static_folder=os.path.join(_HERE, "app", "static"),
        static_url_path="/static",
        template_folder=os.path.join(_HERE, "templates"),
    )
    from config import config
    app.secret_key = config.SECRET_KEY
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.config.update(
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
    )
    app.permanent_session_lifetime = timedelta(days=30)

    # HTTPS 反代会注入 X-Forwarded-Proto: https，让生成的链接使用 https；
    # 只信任一层反代（本机 nginx）传来的 X-Forwarded-For / Host，
    # 使 request.remote_addr 与 request.host 仍是真实客户端信息（限流、登录锁定、
    # 同源校验都依赖它们）。
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.session_interface = ProxyAwareSessionInterface()

    # ---- 安全中间件、数据层、API 蓝图、页面路由 ----
    from .database import db
    from .api import register_api_blueprints
    from .security import init_security
    from .pages import register_pages

    init_security(app)
    db.init_tables()
    register_api_blueprints(app)
    register_pages(app)

    @app.errorhandler(404)
    def page_not_found(_e):
        return render_template("error.html", error="页面未找到"), 404

    @app.errorhandler(500)
    def internal_error(_e):
        return render_template("error.html", error="服务器内部错误"), 500

    # ---- 后台任务（幂等，重复创建应用不会重复启动） ----
    from .services.frps_service import start_background_sync
    from .services.backup_service import start_backup_scheduler
    from .services.failover_service import start_failover_scheduler
    from .services.node_latency import start_latency_prober

    start_background_sync()
    start_backup_scheduler()
    start_failover_scheduler()
    start_latency_prober()
    return app
