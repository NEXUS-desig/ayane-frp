"""兑换码服务：生成、使用、失败锁定、管理。"""
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from app.database import db

_REDEEM_FAIL = {}
_REDEEM_LOCK = threading.Lock()
_REDEEM_MAX_FAIL = 10
_REDEEM_WINDOW = 30 * 60
_REDEEM_BLOCK = 30 * 60
_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


class _RedeemAbort(Exception):
    """事务内中止并回滚（兑换码数据配置错误）。"""


class RedeemCodeService:
    """兑换码服务类"""

    @staticmethod
    def _check_blocked(user_id):
        now = time.time()
        with _REDEEM_LOCK:
            entry = _REDEEM_FAIL.get(user_id)
            if not entry:
                return False, 0
            if entry.get("until", 0) > now:
                return True, int(entry["until"] - now)
            if now - entry.get("first", 0) > _REDEEM_WINDOW:
                _REDEEM_FAIL.pop(user_id, None)
            return False, 0

    @staticmethod
    def _record_failure(user_id):
        now = time.time()
        with _REDEEM_LOCK:
            entry = _REDEEM_FAIL.get(user_id) or {"count": 0, "first": now, "until": 0}
            entry["count"] = entry.get("count", 0) + 1
            if entry["count"] >= _REDEEM_MAX_FAIL:
                entry["until"] = now + _REDEEM_BLOCK
                entry["count"] = 0
                entry["first"] = now
            _REDEEM_FAIL[user_id] = entry

    @staticmethod
    def _clear_failure(user_id):
        with _REDEEM_LOCK:
            _REDEEM_FAIL.pop(user_id, None)
    
    @staticmethod
    def generate_code():
        """生成兑换码"""
        import secrets
        return secrets.token_hex(8).upper()
    
    @classmethod
    def use_code(cls, user_id, code):
        """使用兑换码（事务内原子占用 + 发放，失败次数锁定防止爆破）"""
        blocked, retry = cls._check_blocked(user_id)
        if blocked:
            return False, '尝试次数过多，请 %d 分钟后再试' % max(1, retry // 60)
        code = str(code or "").strip()
        if not code:
            cls._record_failure(user_id)
            return False, '兑换码不存在或已使用'

        adapt = db._adapt_sql
        try:
            with db.transaction(immediate=True) as conn:
                cur = conn.cursor()
                cur.execute(adapt('SELECT * FROM redeem_codes WHERE code = ? AND is_used = 0'), (code,))
                row = cur.fetchone()
                if row is None:
                    cls._record_failure(user_id)
                    return False, '兑换码不存在或已使用'
                if hasattr(row, 'keys'):
                    code_info = dict(row)
                else:
                    cols = [d[0] for d in (cur.description or [])]
                    code_info = dict(zip(cols, row))

                # 先原子占用兑换码；rowcount=0 说明被其他请求抢先使用
                cur.execute(adapt('''
                    UPDATE redeem_codes SET is_used = 1, used_by = ?, used_at = CURRENT_TIMESTAMP
                    WHERE code = ? AND is_used = 0
                '''), (user_id, code))
                if cur.rowcount != 1:
                    cls._record_failure(user_id)
                    return False, '兑换码不存在或已使用'

                usage_type = str(code_info.get('usage_type') or 'points')
                if usage_type == 'points':
                    pts = max(0, min(int(code_info.get('points') or 0), 10 ** 9))
                    cur.execute(adapt(
                        'UPDATE users SET points = COALESCE(points, 0) + ? WHERE id = ?'),
                        (pts, user_id))
                elif usage_type == 'membership':
                    level = code_info.get('membership_level')
                    if level in (None, ''):
                        raise _RedeemAbort('兑换码配置错误（缺少会员等级）')
                    try:
                        days = int(code_info.get('duration_days') or 30)
                    except (TypeError, ValueError):
                        days = 30
                    days = max(1, min(days, 36500))
                    expiry = datetime.now() + timedelta(days=days)
                    cur.execute(adapt('''
                        UPDATE users SET membership_level = ?, membership_expiry = ? WHERE id = ?
                    '''), (level, expiry, user_id))
                else:
                    raise _RedeemAbort('兑换码配置错误（未知类型）')

            cls._clear_failure(user_id)
            return True, '兑换成功'
        except _RedeemAbort as exc:
            cls._record_failure(user_id)
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001
            print("[!] 兑换码使用失败: %s" % exc)
            cls._record_failure(user_id)
            return False, '兑换失败，请稍后重试'

    @staticmethod
    def get_all_codes():
        """获取所有兑换码"""
        return db.fetchall('''
            SELECT r.*, u.username as used_by_name
            FROM redeem_codes r
            LEFT JOIN users u ON r.used_by = u.id
            ORDER BY r.created_at DESC
        ''')
    
    @classmethod
    def create_code(cls, data, created_by):
        """创建兑换码（参数校验 + 唯一性）"""
        data = data if isinstance(data, dict) else {}
        raw_code = str(data.get('code') or '').strip()
        code = raw_code or cls.generate_code()
        if not _CODE_RE.match(code):
            return False, '兑换码格式无效（3-64 位字母、数字、下划线或连字符）'

        usage_type = str(data.get('usage_type') or 'points').strip()
        if usage_type not in ('points', 'membership'):
            return False, '兑换类型无效（仅支持 points / membership）'
        try:
            points = max(0, min(int(data.get('points', 0) or 0), 10 ** 9))
        except (TypeError, ValueError):
            return False, '积分数必须为整数'
        try:
            duration_days = max(1, min(int(data.get('duration_days', 30) or 30), 36500))
        except (TypeError, ValueError):
            return False, '有效天数必须为整数'
        try:
            speed_upgrade = max(0, min(int(data.get('speed_upgrade', 0) or 0), 10000))
            tunnel_upgrade = max(0, min(int(data.get('tunnel_upgrade', 0) or 0), 10000))
        except (TypeError, ValueError):
            return False, '升级数值必须为整数'

        membership_level = data.get('membership_level')
        if usage_type == 'membership':
            if membership_level in (None, ''):
                return False, '会员兑换码必须指定会员等级'
            try:
                lvl = db.fetchone(
                    "SELECT id FROM membership_levels WHERE id = ? OR level_name = ?",
                    (int(membership_level) if str(membership_level).isdigit() else -1,
                     str(membership_level)))
            except Exception:
                lvl = None
            if not lvl:
                return False, '会员等级不存在'
        else:
            membership_level = None

        # 检查是否已存在
        existing = db.fetchone('SELECT id FROM redeem_codes WHERE code = ?', (code,))
        if existing:
            return False, '兑换码已存在'

        try:
            db.execute('''
                INSERT INTO redeem_codes
                (code, points, membership_level, duration_days, usage_type, speed_upgrade, tunnel_upgrade, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                code, points, membership_level, duration_days, usage_type,
                speed_upgrade, tunnel_upgrade, created_by
            ))
        except Exception as exc:  # noqa: BLE001
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                return False, '兑换码已存在'
            print("[!] 创建兑换码失败: %s" % exc)
            return False, '创建兑换码失败'
        return True, code
    
    @staticmethod
    def delete_code(code_id):
        """删除兑换码"""
        db.execute('DELETE FROM redeem_codes WHERE id = ?', (code_id,))
        return True, '兑换码已删除'


# 全局服务实例
redeem_code_service = RedeemCodeService()
