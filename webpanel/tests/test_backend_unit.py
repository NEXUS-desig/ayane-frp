"""后端单元/集成测试（unittest，标准库 + Flask test_client）。

不依赖正在运行的面板：使用独立临时 SQLite 数据库，禁用后台线程。
运行：cd webpanel && python -m unittest tests.test_backend_unit -v
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="cloudfrp_unit_")

from config import config  # noqa: E402

config.USE_MYSQL = False
config.SQLITE_DB_PATH = os.path.join(_TMPDIR, "unit.db")
config.SECRET_KEY = "unit-test-secret-key-not-for-production"
config.CLIENT_SIGN_KEY = "chuanyun-launcher-v1"
config.PUBLIC_PANEL_URL = ""
config.NODE_REGISTER_RATE = 1000
config.TRUSTED_PROXIES = "127.0.0.1,::1,::ffff:127.0.0.1"

# 禁用后台线程（必须在 create_app 之前打补丁：factory 在调用时 import 这些名字）
import app.services.frps_service as _frps_service  # noqa: E402
import app.services.backup_service as _backup_service  # noqa: E402
import app.services.failover_service as _failover_service  # noqa: E402
import app.services.node_latency as _node_latency  # noqa: E402

_frps_service.start_background_sync = lambda: None
_backup_service.start_backup_scheduler = lambda: None
_failover_service.start_failover_scheduler = lambda: None
_node_latency.start_latency_prober = lambda: None

from app.factory import create_app  # noqa: E402
from app.database import db  # noqa: E402
from app.services import email_service, dpi_service  # noqa: E402
from app.services.user_service import user_service  # noqa: E402
from app.services.points_service import points_service  # noqa: E402
from app.services.redeem_service import redeem_code_service  # noqa: E402
from app.services import server_service  # noqa: E402
from app.services import backup_service  # noqa: E402
from app.services.node_validators import token_matches  # noqa: E402
from app.services.tunnel_service import tunnel_service  # noqa: E402
from app.api.captcha_api import launcher_signature  # noqa: E402

import contextlib  # noqa: E402
import io  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    APP = create_app()
APP.config["TESTING"] = True


def _launcher_headers():
    return {"X-CloudFRP-Ticket": launcher_signature(int(time.time()) // 300)}


def _new_client():
    return APP.test_client()


def _login(client, username, password, ip="127.0.0.1"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        headers=_launcher_headers(),
        environ_base={"REMOTE_ADDR": ip},
    )


def _make_user(username, password="Passw0rd!", email=None, **extra):
    email = email or (username + "@example.com")
    ok, msg = user_service.register(username, password, email)
    assert ok, msg
    u = user_service.get_by_username(username)
    if extra:
        sets = ", ".join("%s = ?" % k for k in extra)
        db.execute("UPDATE users SET %s WHERE id = ?" % sets, list(extra.values()) + [u["id"]])
        u = user_service.get_by_username(username)
    return u


def _add_node(node_id, host="203.0.113.10", port=7001, approved=1, **extra):
    fields = {
        "node_id": node_id, "name": node_id, "host": host, "port": port,
        "auth_token": "tok_" + node_id, "node_token": "ntok_" + node_id,
        "donated_by": "test", "status": "online", "approved": approved,
        "is_donated": 1, "audit_status": "approved" if approved else "pending",
        "last_heartbeat_ts": time.time(),
    }
    fields.update(extra)
    cols = ", ".join(fields)
    qs = ", ".join(["?"] * len(fields))
    db.execute("INSERT INTO nodes (%s) VALUES (%s)" % (cols, qs), list(fields.values()))


class BaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._seq = 0

    @classmethod
    def _uniq(cls, prefix):
        cls._seq += 1
        return "%s_%d_%d" % (prefix, int(time.time() * 1000) % 100000, cls._seq)


class SecurityTests(BaseTest):
    def test_admin_role_not_username(self):
        """管理员改名后，普通用户注册 'admin' 不应获得管理员权限，重启迁移也不得提升。"""
        try:
            db.execute("UPDATE users SET username = 'boss_tmp' WHERE username = 'admin'")
            u = _make_user("admin", "Passw0rd!", "squatter@example.com")
            self.assertEqual(str(u.get("role")), "user")
            self.assertFalse(user_service.is_admin("admin"))
            # 模拟下次启动执行迁移
            db._migrate_roles()
            self.assertFalse(user_service.is_admin("admin"))
            self.assertTrue(user_service.is_admin("boss_tmp"))
            client = _new_client()
            _login(client, "admin", "Passw0rd!", ip="198.51.100.21")
            resp = client.get("/api/admin/users")
            self.assertEqual(resp.status_code, 403)
        finally:
            db.execute("DELETE FROM users WHERE username = 'admin'")
            db.execute("UPDATE users SET username = 'admin' WHERE username = 'boss_tmp'")
        self.assertTrue(user_service.is_admin("admin"))

    def test_password_fingerprint_invalidates_other_sessions(self):
        uname = self._uniq("pwuser")
        u = _make_user(uname)
        c1, c2 = _new_client(), _new_client()
        _login(c1, uname, "Passw0rd!", ip="198.51.100.22")
        _login(c2, uname, "Passw0rd!", ip="198.51.100.23")
        self.assertEqual(c1.get("/api/user-info").status_code, 200)
        self.assertEqual(c2.get("/api/user-info").status_code, 200)
        # c1 改密：c1 会话刷新后仍有效，c2 旧会话失效
        resp = c1.post("/api/update-password", json={
            "current_password": "Passw0rd!", "new_password": "NewPassw0rd!"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["success"])
        self.assertEqual(c1.get("/api/user-info").status_code, 200)
        self.assertEqual(c2.get("/api/user-info").status_code, 401)
        # 旧密码不能再登录
        c3 = _new_client()
        resp = _login(c3, uname, "Passw0rd!", ip="198.51.100.24")
        self.assertNotIn(resp.status_code, (301, 302))
        # 删除账号后会话失效（直接服务层删除，避免依赖邮件验证码）
        self.assertTrue(user_service.delete_user(u["id"])[0])
        self.assertEqual(c1.get("/api/user-info").status_code, 401)

    def test_login_lock_canonical_username_and_email(self):
        uname = self._uniq("lockuser")
        _make_user(uname, "RightPass1!", uname + "@example.com")
        ip = "198.51.100.31"
        client = _new_client()
        for i in range(5):
            who = uname if i % 2 == 0 else uname + "@example.com"
            resp = _login(client, who, "WrongPass!", ip=ip)
            self.assertNotIn(resp.status_code, (301, 302))
        # 第 6 次（换用邮箱）应被锁定 429
        resp = _login(client, uname + "@example.com", "WrongPass!", ip=ip)
        self.assertEqual(resp.status_code, 429)
        self.assertIn("Retry-After", resp.headers)

    def test_proxy_headers_only_trusted_from_loopback(self):
        c = _new_client()
        r = c.get("/api/health", headers={
            "X-Forwarded-For": "1.2.3.4", "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.example"},
            environ_base={"REMOTE_ADDR": "203.0.113.77"})
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data["scheme"], "http")
        self.assertNotEqual(data["host"], "evil.example")

        r2 = c.get("/api/health", headers={
            "X-Forwarded-Proto": "https", "X-Forwarded-Host": "panel.example"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"})
        data2 = r2.get_json()
        self.assertEqual(data2["scheme"], "https")
        self.assertEqual(data2["host"], "panel.example")

    def test_json_non_object_body_not_500(self):
        uname = self._uniq("jsonuser")
        _make_user(uname)
        c = _new_client()
        _login(c, uname, "Passw0rd!", ip="198.51.100.41")
        r = c.post("/api/tunnels", json=[])
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.get_json()["success"])
        r = c.post("/api/update-qq", data="not-json",
                   content_type="application/json")
        self.assertIn(r.status_code, (200, 400))

    def test_safe_token_compare_unicode(self):
        self.assertFalse(token_matches("令牌", "abc"))
        self.assertFalse(token_matches(None, "abc"))
        self.assertTrue(token_matches("abc", "abc"))
        self.assertFalse(token_matches("abc", "abd"))

    def test_mysql_adapt_sql_ignores_quoted_question_mark(self):
        old = db.use_mysql
        try:
            db.use_mysql = True
            sql = "SELECT '?' AS q, \"?\" AS q2 FROM t WHERE a = ? AND b = ?"
            adapted = db._adapt_sql(sql)
            self.assertEqual(adapted.count("%s"), 2)
            self.assertIn("'?'", adapted)
            self.assertIn('"?"', adapted)
        finally:
            db.use_mysql = old


class TunnelTests(BaseTest):
    def test_generate_config_sanitizes_legacy_values(self):
        uname = self._uniq("cfguser")
        u = _make_user(uname)
        node_id = self._uniq("node")
        _add_node(node_id, host="203.0.113.50")
        tid = "cfg" + self._uniq("t")
        evil_name = 'a"b\\c\nserverAddr = "1.2.3.4'
        db.execute(
            "INSERT INTO tunnels (user_id, tunnel_id, name, node_id, type, local_ip, "
            "local_port, remote_port, custom_domain, backup_node_id, status) "
            "VALUES (?, ?, ?, ?, 'http', '127.0.0.1', 8080, 18080, ?, ?, 'stopped')",
            (u["id"], tid, evil_name, node_id, 'evil.example.com"\nserverPort = 1', node_id))
        cfg = tunnel_service.generate_config(u["id"], tid, u["token"])
        toml = cfg["toml"]
        lines = toml.splitlines()
        # 注入行不得出现：配置键行只出现一次
        self.assertEqual(sum(1 for ln in lines if ln.startswith("serverAddr =")), 1)
        self.assertEqual(sum(1 for ln in lines if ln.startswith("serverPort =")), 1)
        self.assertEqual(sum(1 for ln in lines if ln.startswith("auth.token =")), 1)
        self.assertFalse(any(ln.startswith('serverAddr = "1.2.3.4"') for ln in lines))
        name_lines = [ln for ln in lines if ln.startswith("name = ")]
        self.assertEqual(len(name_lines), 1)
        self.assertNotIn('\\', name_lines[0])
        self.assertTrue(name_lines[0].startswith('name = "a_b_c'))
        # 合法配置保留正常字段
        self.assertIn('serverAddr = "203.0.113.50"', toml)
        self.assertIn("localPort = 8080", toml)

    def test_tunnel_name_validation_rejects_config_breakers(self):
        uname = self._uniq("nameuser")
        _make_user(uname)
        for bad in ('bad"name', "bad\\name", "bad[name]"):
            fields, err = tunnel_service._validate_fields({
                "name": bad, "type": "tcp", "local_ip": "127.0.0.1",
                "local_port": 8080, "remote_port": 18081, "node_id": "auto"})
            self.assertIsNone(fields)
            self.assertIn("引号", err)

    def test_tunnel_id_collision_safe_and_ports(self):
        ids = {tunnel_service.generate_tunnel_id() for _ in range(50)}
        self.assertGreater(len(ids), 40)
        uname = self._uniq("tuser")
        u = _make_user(uname)
        node_id = self._uniq("tnode")
        _add_node(node_id, host="203.0.113.51")
        ok, tid = tunnel_service.create_tunnel(u["id"], {
            "name": "t1", "type": "tcp", "local_ip": "127.0.0.1",
            "local_port": 8000, "remote_port": 19001, "node_id": node_id})
        self.assertTrue(ok, tid)
        ok2, msg = tunnel_service.create_tunnel(u["id"], {
            "name": "t2", "type": "tcp", "local_ip": "127.0.0.1",
            "local_port": 8001, "remote_port": 19001, "node_id": node_id})
        self.assertFalse(ok2)
        self.assertIn("已被使用", msg)
        # 备用节点 allowed_ports 不包含端口时拒绝
        backup_id = self._uniq("bnode")
        _add_node(backup_id, host="203.0.113.52", allowed_ports="20000-20010")
        ok3, msg3 = tunnel_service.create_tunnel(u["id"], {
            "name": "t3", "type": "http", "local_ip": "127.0.0.1",
            "local_port": 8002, "remote_port": 19002, "node_id": node_id,
            "backup_node_id": backup_id, "custom_domain": "a.example.com"})
        self.assertFalse(ok3)
        self.assertIn("端口", msg3)


class HeartbeatTests(BaseTest):
    def test_heartbeat_validation_and_firewall_backup_ports(self):
        node_id = self._uniq("hbnode")
        _add_node(node_id, host="203.0.113.60")
        # 该节点作为备用节点承载的隧道端口也应下发到防火墙
        db.execute(
            "INSERT INTO tunnels (user_id, tunnel_id, name, node_id, backup_node_id, type, "
            "local_ip, local_port, remote_port, status) VALUES (1, ?, 'bt', 'auto', ?, 'tcp', "
            "'127.0.0.1', 9000, 19555, 'stopped')", (self._uniq("bkt"), node_id))
        c = _new_client()
        base = "/api/nodes/%s/heartbeat" % node_id
        r = c.post(base, json={"node_token": "令牌✗", "stats": {}})
        self.assertEqual(r.status_code, 401)
        r = c.post(base, json={"node_token": "ntok_" + node_id, "stats": []})
        self.assertEqual(r.status_code, 400)
        r = c.post(base, json={"node_token": "ntok_" + node_id,
                               "stats": {"total_upload": float("inf")}})
        self.assertEqual(r.status_code, 400)
        r = c.post(base, json={"node_token": "ntok_" + node_id, "stats": {},
                               "running_proxies": "oops"})
        self.assertEqual(r.status_code, 400)
        r = c.post(base, json={"node_token": "ntok_" + node_id,
                               "stats": {"cpu_usage": 1, "total_upload": 123},
                               "running_proxies": []})
        self.assertEqual(r.status_code, 200)
        fw = r.get_json()["firewall"]
        self.assertIn(19555, fw["tcp"])

    def test_node_latency_only_approved(self):
        ok_id = self._uniq("lat_ok")
        bad_id = self._uniq("lat_bad")
        _add_node(ok_id, host="203.0.113.61", approved=1)
        _add_node(bad_id, host="203.0.113.62", approved=0)
        ids = {t[0] for t in _node_latency._targets()}
        self.assertIn(ok_id, ids)
        self.assertNotIn(bad_id, ids)


class CheckinTests(BaseTest):
    def test_checkin_stats_beijing_day_and_expired_membership(self):
        from datetime import datetime, timedelta, timezone
        from app.services.node_features import BEIJING_TZ
        uname = self._uniq("ckuser")
        u = _make_user(uname)
        future = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        expired = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        # 有效会员：有加成
        db.execute("UPDATE users SET membership_level = 3, membership_expiry = ? WHERE id = ?",
                   (future, u["id"]))
        ok, res = points_service.checkin(u["id"])
        self.assertTrue(ok, res)
        self.assertIn("会员加成", res["message"])
        # 同一天重复签到失败
        ok2, _ = points_service.checkin(u["id"])
        self.assertFalse(ok2)

        # 过期会员：无加成、限速归零
        u2 = _make_user(self._uniq("ckexp"))
        db.execute("UPDATE users SET membership_level = 3, membership_expiry = ? WHERE id = ?",
                   (expired, u2["id"]))
        ok3, res3 = points_service.checkin(u2["id"])
        self.assertTrue(ok3, res3)
        self.assertNotIn("会员加成", res3["message"])
        fresh = user_service.get_by_id(u2["id"])
        self.assertEqual(user_service.effective_speed(fresh), 0)
        self.assertEqual(user_service.effective_limits(fresh)["tunnel"], 0)

        # 北京时间 00:30（UTC 前一日 16:30）签到应算作北京时间"今天"
        u3 = _make_user(self._uniq("ckbj"))
        today_bj = datetime.now(BEIJING_TZ).date()
        bj_midnight_plus = datetime.combine(today_bj, datetime.min.time(),
                                            tzinfo=BEIJING_TZ) + timedelta(minutes=30)
        utc_str = bj_midnight_plus.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        db.execute("INSERT INTO checkins (user_id, points, created_at) VALUES (?, 5, ?)",
                   (u3["id"], utc_str))
        stats = points_service.get_checkin_stats(u3["id"])
        self.assertEqual(stats["streak"], 1)
        self.assertEqual(stats["month"], 1)
        self.assertEqual(stats["total"], 1)


class RedeemTests(BaseTest):
    def test_redeem_code_validation_and_atomic_rollback(self):
        uname = self._uniq("rcuser")
        u = _make_user(uname)
        ok, msg = redeem_code_service.create_code({"usage_type": "membership"}, 1)
        self.assertFalse(ok)
        ok, msg = redeem_code_service.create_code({"code": "bad code!", "points": 1}, 1)
        self.assertFalse(ok)
        ok, code = redeem_code_service.create_code(
            {"usage_type": "points", "points": 150, "code": self._uniq("PTS").upper()}, 1)
        self.assertTrue(ok, code)
        ok, msg = redeem_code_service.use_code(u["id"], code)
        self.assertTrue(ok, msg)
        self.assertEqual(int(user_service.get_by_id(u["id"])["points"]), 150)
        ok2, _ = redeem_code_service.use_code(u["id"], code)
        self.assertFalse(ok2)
        self.assertEqual(int(user_service.get_by_id(u["id"])["points"]), 150)

        # 配置损坏的会员码：应整体回滚（码不被占用、用户不变）
        bad_code = self._uniq("BADMEM").upper()
        db.execute(
            "INSERT INTO redeem_codes (code, points, membership_level, duration_days, "
            "usage_type, is_used, created_by) VALUES (?, 0, NULL, 30, 'membership', 0, 1)",
            (bad_code,))
        ok3, _ = redeem_code_service.use_code(u["id"], bad_code)
        self.assertFalse(ok3)
        row = db.fetchone("SELECT is_used FROM redeem_codes WHERE code = ?", (bad_code,))
        self.assertEqual(int(row["is_used"]), 0)


class ServerOrderTests(BaseTest):
    def test_create_and_review_order_transaction(self):
        uname = self._uniq("souser")
        u = _make_user(uname, email=uname + "@example.com", qq="123456", points=25000)
        ok, res = server_service.create_order(u["id"])
        self.assertTrue(ok, res)
        self.assertEqual(int(user_service.get_by_id(u["id"])["points"]), 5000)
        ok2, _ = server_service.create_order(u["id"])
        self.assertFalse(ok2)
        order_id = res["order_id"]
        ok3, _ = server_service.review_order(order_id, "rejected", "no stock", "admin")
        self.assertTrue(ok3)
        self.assertEqual(int(user_service.get_by_id(u["id"])["points"]), 25000)
        ok4, _ = server_service.review_order(order_id, "approved", "", "admin")
        self.assertFalse(ok4)
        self.assertEqual(int(user_service.get_by_id(u["id"])["points"]), 25000)


class FailoverTests(BaseTest):
    def setUp(self):
        _failover_service._state.clear()
        self.calls = []

    def _make_pair(self, domain):
        p_id, b_id = self._uniq("fp"), self._uniq("fb")
        _add_node(p_id, host="203.0.113.71", approved=1, last_heartbeat_ts=time.time())
        _add_node(b_id, host="203.0.113.72", approved=1, last_heartbeat_ts=time.time())
        tid = self._uniq("ft")
        db.execute(
            "INSERT INTO tunnels (user_id, tunnel_id, name, node_id, backup_node_id, type, "
            "local_ip, local_port, custom_domain, status) "
            "VALUES (1, ?, ?, ?, ?, 'http', '127.0.0.1', 8080, ?, 'stopped')",
            (tid, "fn" + tid, p_id, b_id, domain))
        return tid, p_id, b_id

    def test_evaluate_releases_lock_during_network_and_is_idempotent(self):
        tid, p_id, b_id = self._make_pair("failover1.example.com")
        started = threading.Event()

        def fake_cf(domain, ip):
            self.calls.append((domain, ip))
            started.set()
            time.sleep(0.35)
            return True, "ok"

        with mock.patch.object(_failover_service, "cloudflare_ensure_a_record", side_effect=fake_cf):
            t = threading.Thread(target=_failover_service.evaluate_once)
            t.start()
            self.assertTrue(started.wait(2.0))
            # 网络调用进行中：forget_tunnel 不应被锁阻塞
            t0 = time.time()
            _failover_service.forget_tunnel("nonexistent-tid")
            elapsed = time.time() - t0
            t.join(3.0)
            self.assertLess(elapsed, 0.2)
            self.assertEqual(self.calls, [("failover1.example.com", "203.0.113.71")])
            # 幂等：主节点地址未变，不再调用 Cloudflare
            _failover_service.evaluate_once()
            self.assertEqual(len(self.calls), 1)

    def test_disabled_tunnel_excluded_from_failover(self):
        tid, _p, _b = self._make_pair("failover2.example.com")
        db.execute("UPDATE tunnels SET disabled = 1 WHERE tunnel_id = ?", (tid,))
        ids = {str(r["tunnel_id"]) for r in _failover_service._failover_tunnels()}
        self.assertNotIn(tid, ids)


class DpiTests(BaseTest):
    def test_dpi_helpers(self):
        item = dpi_service._normalize({"port": 443, "verdict": "high_entropy",
                                       "entropy": float("nan")})
        self.assertIsNotNone(item)
        self.assertEqual(item["entropy"], 0.0)
        self.assertIsNone(dpi_service._normalize({"port": 99999, "verdict": "x"}))
        # 非法 limit 不应抛异常
        self.assertIsInstance(dpi_service.recent("not-a-number"), list)
        # 备用节点上的隧道也能命中
        tid = self._uniq("dpit")
        db.execute(
            "INSERT INTO tunnels (user_id, tunnel_id, name, node_id, backup_node_id, type, "
            "local_ip, local_port, remote_port, status) VALUES (1, ?, 'dn', 'auto', 'bnode_x', "
            "'tcp', '127.0.0.1', 8000, 19876, 'stopped')", (tid,))
        row = dpi_service._find_tunnel("bnode_x", 19876)
        self.assertIsNotNone(row)
        self.assertEqual(str(row["tunnel_id"]), tid)
        self.assertFalse(dpi_service.reenable(tid))
        db.execute("UPDATE tunnels SET disabled = 1 WHERE tunnel_id = ?", (tid,))
        self.assertTrue(dpi_service.reenable(tid))
        self.assertFalse(dpi_service.reenable("no-such-tunnel"))


class EmailTests(BaseTest):
    def test_issue_code_failure_cleanup_and_utc_expiry(self):
        from datetime import datetime, timezone
        env = {"SMTP_HOST": "smtp.example.com", "SMTP_USER": "a@example.com",
               "SMTP_PASS": "x", "SMTP_PORT": "465", "SMTP_SSL": "1"}
        with mock.patch.dict(os.environ, env):
            with mock.patch.object(email_service, "_send_mail", side_effect=RuntimeError("boom")):
                ok, msg = email_service.issue_code(0, "register", "new@example.com",
                                                   target="new@example.com")
                self.assertFalse(ok)
                self.assertNotIn("boom", msg)
                row = db.fetchone(
                    "SELECT id FROM email_codes WHERE target = ? ORDER BY id DESC LIMIT 1",
                    ("new@example.com",))
                self.assertIsNone(row)
            captured = {}

            def fake_send(to_addr, subject, body, html=None, inline_images=None):
                captured["html"] = html

            with mock.patch.object(email_service, "_send_mail", side_effect=fake_send):
                ok, msg = email_service.issue_code(0, "register", "new@example.com",
                                                   target="new@example.com")
                self.assertTrue(ok, msg)
            row = db.fetchone(
                "SELECT * FROM email_codes WHERE target = ? ORDER BY id DESC LIMIT 1",
                ("new@example.com",))
            self.assertIsNotNone(row)
            exp = datetime.fromisoformat(str(row["expires_at"])).replace(tzinfo=timezone.utc)
            delta = (exp - datetime.now(timezone.utc)).total_seconds()
            self.assertGreater(delta, 8 * 60)
            self.assertLess(delta, 11 * 60)

    def test_consume_code_expired_utc(self):
        from datetime import datetime, timedelta, timezone
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        uid = _make_user(self._uniq("ecuser"))["id"]
        db.execute("INSERT INTO email_codes (user_id, purpose, code_hash, attempts, expires_at, used) "
                   "VALUES (?, 'regenerate_token', ?, 0, ?, 0)",
                   (uid, email_service._hash("111111"), past))
        ok, _ = email_service.consume_code(uid, "regenerate_token", "111111")
        self.assertFalse(ok)
        db.execute("INSERT INTO email_codes (user_id, purpose, code_hash, attempts, expires_at, used) "
                   "VALUES (?, 'regenerate_token', ?, 0, ?, 0)",
                   (uid, email_service._hash("222222"), future))
        ok2, msg2 = email_service.consume_code(uid, "regenerate_token", "222222")
        self.assertTrue(ok2, msg2)


class BackupTests(BaseTest):
    def test_validate_backup_checks_schema(self):
        bad = os.path.join(_TMPDIR, "bad.db")
        conn = sqlite3.connect(bad)
        conn.execute("CREATE TABLE users (id INTEGER, username TEXT, password TEXT)")
        conn.execute("CREATE TABLE tunnels (id INTEGER)")
        conn.execute("CREATE TABLE nodes (id INTEGER)")
        conn.execute("INSERT INTO users VALUES (1, 'a', 'b')")
        conn.commit()
        conn.close()
        ok, msg = backup_service.validate_backup(bad)
        self.assertFalse(ok)
        self.assertIn("缺少", msg)

    def test_create_and_restore_backup_roundtrip(self):
        old_dir = backup_service.BACKUP_DIR
        backup_service.BACKUP_DIR = os.path.join(_TMPDIR, "backups")
        try:
            path = backup_service.create_backup("unit")
            self.assertTrue(os.path.isfile(path))
            ok, msg = backup_service.validate_backup(path)
            self.assertTrue(ok, msg)
            db.execute("INSERT INTO panel_config (config_key, config_value) VALUES ('unit_roundtrip', '1')")
            ok2, msg2 = backup_service.restore_backup(path)
            self.assertTrue(ok2, msg2)
            row = db.fetchone("SELECT config_value FROM panel_config WHERE config_key = 'unit_roundtrip'")
            self.assertIsNone(row)
        finally:
            backup_service.BACKUP_DIR = old_dir


def tearDownModule():
    shutil.rmtree(_TMPDIR, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
