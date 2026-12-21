"""
用户服务 - 处理用户相关的业务逻辑
"""
import hashlib
import hmac
import re
import secrets

import bcrypt
from datetime import datetime, timedelta
from app.database import db

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_一-龥.-]{2,50}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(value):
    text = str(value or "").strip().lower()
    return text if len(text) <= 254 and _EMAIL_RE.match(text) else None


class UserService:
    """用户服务类"""
    
    @staticmethod
    def hash_password(password):
        """密码哈希：bcrypt（新的默认算法）"""
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    
    @staticmethod
    def verify_password(password, password_hash):
        """验证密码：bcrypt 优先，兼容历史 MD5（登录成功后自动升级）"""
        if not password_hash:
            return False
        ph = str(password_hash)
        if ph.startswith(("$2a$", "$2b$", "$2y$")):
            try:
                return bcrypt.checkpw(password.encode("utf-8"), ph.encode("ascii"))
            except ValueError:
                return False
        return hmac.compare_digest(hashlib.md5(password.encode()).hexdigest(), ph)

    @staticmethod
    def password_fingerprint(password_hash):
        """会话指纹：密码哈希变化（改密/重置）后旧会话自动失效。"""
        return hashlib.sha256(("cloudfrp-pw:" + str(password_hash or "")).encode()).hexdigest()[:32]

    @classmethod
    def check_session(cls, username, user_id=None, pw_fp=None):
        """校验会话对应的账号仍有效。

        返回 (status, payload):
          ("ok", (user, fingerprint)) / ("missing", None) /
          ("banned", until) / ("stale", None)
        """
        user = cls.get_by_username(username) if username else None
        if not user:
            return "missing", None
        if user_id is not None and str(user.get("id")) != str(user_id):
            return "missing", None
        until = cls._parse_ts(user.get("banned_until"))
        if until and until > datetime.utcnow():
            return "banned", until.strftime("%Y-%m-%d %H:%M UTC")
        fp = cls.password_fingerprint(user.get("password"))
        if pw_fp and not hmac.compare_digest(str(pw_fp), fp):
            return "stale", None
        return "ok", (user, fp)

    @classmethod
    def resolve_login_username(cls, username_or_email):
        """把登录输入（用户名或邮箱）归一为账号的真实用户名；不存在时返回小写原值。

        登录锁定按归一后的用户名计数，避免用「用户名 / 邮箱」交替尝试绕过失败上限。
        """
        raw = str(username_or_email or "").strip()
        if not raw:
            return ""
        row = cls.get_by_username(raw)
        if not row:
            row = cls.get_by_email(raw.lower())
        return str(row.get("username") if row else raw).lower()

    @staticmethod
    def generate_token():
        """生成随机 Token"""
        return secrets.token_hex(16)
    
    @staticmethod
    def membership_active(user):
        """会员是否在有效期内：membership_expiry 为空表示免费/永久档，始终有效。"""
        exp = (user or {}).get("membership_expiry")
        if not exp:
            return True
        parsed = UserService._parse_ts(exp)
        if parsed is None:
            return True
        return parsed > datetime.now()

    @classmethod
    def effective_speed(cls, user):
        """用户有效限速（MB/s）：管理员覆盖优先，否则取会员等级 speed_limit。"""
        if not user:
            return 0
        try:
            override = int(user.get("bandwidth_limit") or 0)
        except (TypeError, ValueError):
            override = 0
        if override > 0:
            return override
        row = cls._level_row(user)
        return int(row.get("speed_limit") or 0) if row else 0

    @classmethod
    def _level_row(cls, user):
        level = (user or {}).get("membership_level")
        if level in (None, ""):
            return None
        if not cls.membership_active(user):
            return None
        try:
            if str(level).isdigit():
                return db.fetchone("SELECT * FROM membership_levels WHERE id = ?", (int(level),))
            return db.fetchone("SELECT * FROM membership_levels WHERE level_name = ?", (level,))
        except Exception:
            return None

    @classmethod
    def effective_limits(cls, user):
        """有效额度：用户定制覆盖优先，否则取会员等级。"""
        level_row = cls._level_row(user)

        def pick(custom_key, level_key):
            try:
                value = int((user or {}).get(custom_key) or 0)
            except (TypeError, ValueError):
                value = 0
            if value > 0:
                return value
            try:
                return int((level_row or {}).get(level_key) or 0)
            except (TypeError, ValueError):
                return 0

        return {
            "tunnel": pick("custom_tunnel_limit", "tunnel_limit"),
            "node": pick("custom_node_limit", "node_limit"),
            "domain": pick("custom_domain_limit", "domain_limit"),
            "ssl": pick("custom_ssl_limit", "ssl_limit"),
        }

    @classmethod
    def update_custom_limits(cls, user_id, data):
        values = {}
        for key, column in (("tunnel", "custom_tunnel_limit"),
                            ("node", "custom_node_limit"),
                            ("domain", "custom_domain_limit"),
                            ("ssl", "custom_ssl_limit")):
            try:
                value = int((data or {}).get(key, 0) or 0)
            except (TypeError, ValueError):
                return False, "额度必须为整数"
            if value < 0 or value > 10000:
                return False, "额度范围 0–10000（0 = 跟随会员等级）"
            values[column] = value
        if not cls.get_by_id(user_id):
            return False, "用户不存在"
        db.execute(
            "UPDATE users SET custom_tunnel_limit = ?, custom_node_limit = ?, "
            "custom_domain_limit = ?, custom_ssl_limit = ? WHERE id = ?",
            (values["custom_tunnel_limit"], values["custom_node_limit"],
             values["custom_domain_limit"], values["custom_ssl_limit"], user_id))
        return True, "定制额度已更新"

    @classmethod
    def update_bandwidth(cls, user_id, limit):
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            return False, "限速必须为整数（MB/s）"
        if limit < 0 or limit > 10000:
            return False, "限速范围 0–10000 MB/s"
        user = cls.get_by_id(user_id)
        if not user:
            return False, "用户不存在"
        db.execute("UPDATE users SET bandwidth_limit = ? WHERE id = ?", (limit, user_id))
        return True, "已更新用户限速" if limit > 0 else "已恢复跟随会员等级"

    @classmethod
    def register(cls, username, password, email):
        """用户注册"""
        if not isinstance(username, str):
            return False, '用户名不能为空'
        username = username.strip()
        if not username or len(username) > 50 or any(ord(ch) < 32 for ch in username):
            return False, '用户名格式无效'
        if not isinstance(password, str):
            return False, '密码长度至少6位'
        if not isinstance(email, str):
            email = (email or '')
        if email:
            email = _valid_email(email)
            if not email:
                return False, '邮箱格式无效'

        # 检查用户名
        if cls.get_by_username(username):
            return False, '用户名已存在'

        # 检查邮箱
        if email and cls.get_by_email(email):
            return False, '邮箱已被注册'

        # 密码长度检查
        if len(password) < 6:
            return False, '密码长度至少6位'
        
        # 创建用户
        password_hash = cls.hash_password(password)
        token = cls.generate_token()
        
        try:
            user_id = db.execute('''
                INSERT INTO users (username, password, email, token, points, role, membership_level)
                VALUES (?, ?, ?, ?, 0, 'user', 'free')
            ''', (username, password_hash, email, token))
            return True, '注册成功'
        except Exception as e:
            if "UNIQUE" in str(e).upper() or "Duplicate" in str(e):
                if cls.get_by_username(username):
                    return False, '用户名已存在'
                return False, '邮箱已被注册'
            print("[!] 用户注册写入失败: %s" % e)
            return False, '注册失败，请稍后重试'

    @classmethod
    def login(cls, username_or_email, password):
        """用户登录"""
        raw = str(username_or_email or "").strip()
        if not raw or not isinstance(password, str):
            return False, None
        # 先尝试用户名
        user = cls.get_by_username(raw)

        # 再尝试邮箱（邮箱统一小写存储）
        if not user:
            user = cls.get_by_email(raw.lower())
        
        if not user:
            return False, None
        
        # 验证密码
        if cls.verify_password(password, user['password']):
            # 历史 MD5 哈希：登录成功后透明升级为 bcrypt
            if not str(user['password']).startswith("$2"):
                new_hash = cls.hash_password(password)
                db.execute('UPDATE users SET password = ? WHERE id = ?',
                           (new_hash, user['id']))
                try:
                    user['password'] = new_hash
                except TypeError:
                    pass
            return True, user
        
        return False, None
    
    @staticmethod
    def _parse_ts(value):
        """把数据库里的时间（sqlite 字符串 / MySQL datetime）转成 datetime。"""
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return None

    @classmethod
    def banned_until(cls, username):
        """未过期时返回封禁截止时间字符串，否则 None。"""
        if not username:
            return None
        row = db.fetchone("SELECT banned_until FROM users WHERE username = ?", (username,))
        until = cls._parse_ts((row or {}).get("banned_until"))
        if until and until > datetime.utcnow():
            return until.strftime("%Y-%m-%d %H:%M UTC")
        return None

    @staticmethod
    def _ban_active(user):
        """user 行中的 banned_until 是否仍在封禁期内（已过期返回 None）。"""
        until = UserService._parse_ts((user or {}).get("banned_until"))
        if until and until > datetime.utcnow():
            return until.strftime("%Y-%m-%d %H:%M UTC")
        return None

    @classmethod
    def is_banned(cls, username):
        """账号是否处于临时封禁期（流量风控第三次命中）。"""
        return cls.banned_until(username) is not None

    @classmethod
    def ban_for_hours(cls, user_id, hours=24):
        """临时封禁用户；返回截止时间字符串。"""
        hours = max(1, min(int(hours or 24), 24 * 30))
        until = (datetime.utcnow() + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        db.execute("UPDATE users SET banned_until = ? WHERE id = ?", (until, user_id))
        return until

    @staticmethod
    def get_by_username(username):
        """通过用户名获取用户"""
        return db.fetchone('SELECT * FROM users WHERE username = ?', (username,))
    
    @staticmethod
    def is_admin(username):
        """True if the account is an administrator."""
        if not username:
            return False
        row = db.fetchone('SELECT role, username FROM users WHERE username = ?', (username,))
        if not row:
            return False
        try:
            role = row['role']
        except Exception:
            role = None
        return role == 'admin'

    @staticmethod
    def get_by_email(email):
        """通过邮箱获取用户"""
        if not email:
            return None
        return db.fetchone('SELECT * FROM users WHERE email = ?', (email,))

    @staticmethod
    def get_by_token(token):
        """通过Token获取用户"""
        if not token:
            return None
        return db.fetchone('SELECT * FROM users WHERE token = ?', (token,))
    
    @staticmethod
    def get_by_id(user_id):
        """通过ID获取用户"""
        return db.fetchone('SELECT * FROM users WHERE id = ?', (user_id,))
    
    @classmethod
    def update_password(cls, username, current_password, new_password):
        """更新密码"""
        if not isinstance(current_password, str) or not isinstance(new_password, str):
            return False, '密码不能为空'
        user = cls.get_by_username(username)
        if not user:
            return False, '用户不存在'

        if not cls.verify_password(current_password, user['password']):
            return False, '当前密码错误'

        if len(new_password) < 6:
            return False, '新密码长度至少6位'

        new_hash = cls.hash_password(new_password)
        db.execute('UPDATE users SET password = ? WHERE username = ?', (new_hash, username))
        return True, '密码更新成功'

    @classmethod
    def reset_password(cls, user_id, new_password):
        """重置密码（管理员用）"""
        if not isinstance(new_password, str) or len(new_password) < 6:
            return False, '密码长度至少6位'
        if not cls.get_by_id(user_id):
            return False, '用户不存在'

        new_hash = cls.hash_password(new_password)
        db.execute('UPDATE users SET password = ? WHERE id = ?', (new_hash, user_id))
        return True, '密码已重置'
    
    @staticmethod
    def regenerate_token(username):
        """重新生成 Token"""
        new_token = UserService.generate_token()
        db.execute('UPDATE users SET token = ? WHERE username = ?', (new_token, username))
        return new_token
    
    @staticmethod
    def update_email(username, new_email):
        """更新邮箱"""
        new_email = _valid_email(new_email)
        if not new_email:
            return False, '邮箱格式无效'
        # 检查邮箱是否已被使用
        existing = db.fetchone('SELECT id FROM users WHERE email = ? AND username != ?',
                               (new_email, username))
        if existing:
            return False, '邮箱已被其他用户使用'
        
        db.execute('UPDATE users SET email = ? WHERE username = ?', (new_email, username))
        return True, '邮箱更新成功'
    
    @staticmethod
    def update_username(user_id, new_username):
        """更新用户名（校验格式与唯一性，避免空值/超长/控制字符）"""
        name = str(new_username or "").strip()
        if not name:
            return False, "用户名不能为空"
        if len(name) > 50:
            return False, "用户名不能超过 50 个字符"
        if not _USERNAME_RE.match(name):
            return False, "用户名只能包含中英文、数字、下划线、点、连字符（2-50 位）"

        existing = db.fetchone('SELECT id FROM users WHERE username = ?', (name,))
        if existing and int(existing.get("id")) != int(user_id):
            return False, "用户名已存在"

        db.execute('UPDATE users SET username = ? WHERE id = ?', (name, user_id))
        return True, "用户名修改成功"

    @staticmethod
    def update_qq(user_id, qq):
        """更新 QQ 号"""
        qq = str(qq or "").strip()
        if qq and not re.match(r"^\d{5,12}$", qq):
            return False, "QQ 号格式无效（5-12 位数字）"
        db.execute('UPDATE users SET qq = ? WHERE id = ?', (qq, user_id))
        return True, 'QQ号更新成功'

    @staticmethod
    def update_phone(user_id, phone):
        phone = str(phone or "").strip()
        if phone and not re.match(r"^1\d{10}$", phone):
            return False, "手机号格式无效（11 位大陆手机号）"
        db.execute('UPDATE users SET phone = ? WHERE id = ?', (phone, user_id))
        return True, "手机号更新成功"

    @staticmethod
    def update_wechat(user_id, wechat):
        wechat = str(wechat or "").strip()
        if wechat and not re.match(r"^[A-Za-z][A-Za-z0-9_-]{5,19}$", wechat):
            return False, "微信号格式无效（6-20 位，字母开头）"
        db.execute('UPDATE users SET wechat = ? WHERE id = ?', (wechat, user_id))
        return True, "微信号更新成功"
    
    @staticmethod
    def update_avatar(user_id, avatar_url):
        """更新头像"""
        db.execute('UPDATE users SET avatar_url = ? WHERE id = ?', (avatar_url, user_id))
        return True, '头像更新成功'

    @staticmethod
    def _valid_id_number(value):
        s = str(value or "").strip().upper()
        if not re.match(r"^\d{17}[\dX]$", s):
            return False
        weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
        check = "10X98765432"
        if check[sum(int(s[i]) * weights[i] for i in range(17)) % 11] != s[17]:
            return False
        try:
            datetime.strptime(s[6:14], "%Y%m%d")
        except ValueError:
            return False
        return True

    @classmethod
    def submit_realname(cls, user_id, real_name, id_number):
        name = str(real_name or "").strip()
        if not re.match(r"^[一-龥A-Za-z·\s]{2,30}$", name):
            return False, "姓名格式无效（2-30 位中文或字母）"
        raw_id = str(id_number or "").strip().upper()
        if not cls._valid_id_number(raw_id):
            return False, "身份证号格式或校验位不正确"
        id_hash = hashlib.sha256(("cloudfrp-id:" + raw_id).encode()).hexdigest()
        other = db.fetchone(
            "SELECT id FROM users WHERE id_hash = ? AND id <> ?", (id_hash, user_id))
        if other:
            return False, "该身份证号已被其他账号使用"
        user = cls.get_by_id(user_id)
        if user and user.get("verify_status") == "approved":
            return False, "该账号已完成实名认证"
        db.execute(
            "UPDATE users SET real_name = ?, id_last4 = ?, id_hash = ?, "
            "verify_status = 'pending', verify_note = '', verified_at = NULL WHERE id = ?",
            (name, raw_id[-4:], id_hash, user_id))

        # 配置了自动核验接口时直接调用；未配置/接口异常则保持 pending 转人工
        from . import realname_service
        status, message = realname_service.verify(name, raw_id)
        if status == "approved":
            db.execute(
                "UPDATE users SET verify_status = 'approved', verify_note = ?, verified_at = ? "
                "WHERE id = ?",
                (message[:100], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user_id))
            return True, "实名认证已通过"
        if status == "rejected":
            db.execute(
                "UPDATE users SET verify_status = 'rejected', verify_note = ? WHERE id = ?",
                (message[:100], user_id))
            return False, "实名核验未通过：" + message
        return True, message

    @staticmethod
    def review_realname(user_id, status, note=""):
        if status not in ("approved", "rejected"):
            return False, "审核状态无效"
        user = UserService.get_by_id(user_id)
        if not user or not user.get("id_hash"):
            return False, "该用户尚未提交实名信息"
        db.execute(
            "UPDATE users SET verify_status = ?, verify_note = ?, "
            "verified_at = ? WHERE id = ?",
            (status, str(note or "")[:100],
             datetime.now().strftime("%Y-%m-%d %H:%M:%S") if status == "approved" else None,
             user_id))
        return True, "已通过实名认证" if status == "approved" else "已驳回实名认证"

    @staticmethod
    def update_background(user_id, background_url):
        """更新控制台背景图"""
        db.execute('UPDATE users SET background_url = ? WHERE id = ?', (background_url, user_id))
        return True, '背景图已更新'
    
    @staticmethod
    def get_all_users():
        """获取所有用户（管理员用）"""
        return db.fetchall('''
            SELECT u.*, COUNT(t.id) as tunnel_count 
            FROM users u 
            LEFT JOIN tunnels t ON u.id = t.user_id 
            GROUP BY u.id 
            ORDER BY u.created_at DESC
        ''')
    
    @staticmethod
    def delete_user(user_id, actor_id=None, forbid_self=False):
        """删除用户。

        forbid_self=True 时（管理员后台）禁止删除当前登录账号；
        任何情况下都禁止删除最后一个管理员。
        """
        user = UserService.get_by_id(user_id)
        if not user:
            return False, '用户不存在'

        if forbid_self and actor_id is not None and int(actor_id) == int(user_id):
            return False, '不能删除当前登录账号'

        if UserService.is_admin(user['username']):
            admins = db.fetchone(
                "SELECT COUNT(*) AS count FROM users WHERE role = 'admin'"
            )
            if not admins or int(admins.get('count') or 0) <= 1:
                return False, '不能删除最后一个管理员'

        try:
            db.execute('DELETE FROM users WHERE id = ?', (user_id,))
        except Exception:
            return False, '删除失败：该账号仍有关联数据'
        return True, '用户已删除'
    
    @staticmethod
    def add_points(user_id, points):
        """增加积分"""
        db.execute('UPDATE users SET points = points + ? WHERE id = ?', (points, user_id))
        return True
    
    @staticmethod
    def get_user_stats(user_id):
        """获取用户统计"""
        # 隧道数量
        tunnel_count = db.fetchone(
            'SELECT COUNT(*) as count FROM tunnels WHERE user_id = ?', 
            (user_id,)
        )['count']
        
        # 在线隧道
        online_count = db.fetchone(
            "SELECT COUNT(*) as count FROM tunnels WHERE user_id = ? AND status = ?",
            (user_id, 'running')
        )['count']
        
        return {
            'tunnel_count': tunnel_count,
            'online_count': online_count
        }


# 全局服务实例
user_service = UserService()
