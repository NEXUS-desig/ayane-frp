"""兑换码服务：生成、使用、失败锁定、管理。"""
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
        """使用兑换码（原子占用 + 失败次数锁定，防止批量爆破）"""
        blocked, retry = cls._check_blocked(user_id)
        if blocked:
            return False, '尝试次数过多，请 %d 分钟后再试' % max(1, retry // 60)
        code = (code or "").strip()
        if not code:
            cls._record_failure(user_id)
            return False, '兑换码不存在或已使用'
        code_info = db.fetchone('SELECT * FROM redeem_codes WHERE code = ? AND is_used = 0', (code,))

        if not code_info:
            cls._record_failure(user_id)
            return False, '兑换码不存在或已使用'

        # 先原子占用兑换码；rowcount=0 说明被其他请求抢先使用
        claimed = db.execute_rowcount('''
            UPDATE redeem_codes SET is_used = 1, used_by = ?, used_at = CURRENT_TIMESTAMP
            WHERE code = ? AND is_used = 0
        ''', (user_id, code))
        if claimed != 1:
            cls._record_failure(user_id)
            return False, '兑换码不存在或已使用'

        usage_type = code_info.get('usage_type', 'points')

        if usage_type == 'points':
            # 积分兑换
            db.execute('UPDATE users SET points = points + ? WHERE id = ?',
                      (int(code_info.get('points') or 0), user_id))
        elif usage_type == 'membership':
            # 会员兑换
            expiry = datetime.now() + timedelta(days=int(code_info.get('duration_days') or 30))
            db.execute('''
                UPDATE users SET membership_level = ?, membership_expiry = ? WHERE id = ?
            ''', (code_info['membership_level'], expiry, user_id))

        cls._clear_failure(user_id)
        return True, '兑换成功'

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
        """创建兑换码"""
        code = data.get('code') or cls.generate_code()
        
        # 检查是否已存在
        existing = db.fetchone('SELECT id FROM redeem_codes WHERE code = ?', (code,))
        if existing:
            return False, '兑换码已存在'
        
        db.execute('''
            INSERT INTO redeem_codes 
            (code, points, membership_level, duration_days, usage_type, speed_upgrade, tunnel_upgrade, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            code,
            data.get('points', 0),
            data.get('membership_level'),
            data.get('duration_days', 30),
            data.get('usage_type', 'points'),
            data.get('speed_upgrade', 0),
            data.get('tunnel_upgrade', 0),
            created_by
        ))
        return True, code
    
    @staticmethod
    def delete_code(code_id):
        """删除兑换码"""
        db.execute('DELETE FROM redeem_codes WHERE id = ?', (code_id,))
        return True, '兑换码已删除'


# 全局服务实例
redeem_code_service = RedeemCodeService()
