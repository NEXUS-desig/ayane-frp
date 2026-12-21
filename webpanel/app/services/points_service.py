"""
积分服务 - 处理积分、签到、会员相关的业务逻辑
"""
import random
import threading
import time
from datetime import datetime, time as dtime, timedelta, timezone
from app.database import db
from config import config
from .node_features import BEIJING_TZ, beijing_today


def _beijing_date(value):
    """把数据库时间（约定为 UTC，兼容 naive datetime / 字符串）转为北京时间日期。"""
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(BEIJING_TZ).date()


def _utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class PointsService:
    """积分服务类"""
    
    @staticmethod
    def get_user_points(user_id):
        """获取用户积分信息"""
        user = db.fetchone('SELECT points, membership_level, membership_expiry FROM users WHERE id = ?', (user_id,))
        if not user:
            return None
        
        # 获取签到统计
        today = datetime.now().strftime('%Y-%m-%d')
        checkin_count = db.fetchone(
            'SELECT COUNT(*) as count FROM checkins WHERE user_id = ?',
            (user_id,)
        )['count']
        
        return {
            'points': user.get('points', 0) or 0,
            'membership_level': user.get('membership_level', 0) or 0,
            'membership_expiry': user.get('membership_expiry'),
            'checkin_count': checkin_count
        }
    
    @classmethod
    def checkin(cls, user_id):
        """用户签到（原子操作，防止并发重复发放积分；自然日按北京时间）"""
        today = beijing_today()

        # 计算签到积分：基础随机 1-2000（可通过 .env 调整）+ 有效会员积分加成
        low = max(0, int(getattr(config, "CHECKIN_POINTS_MIN", 1)))
        high = max(low, int(getattr(config, "CHECKIN_POINTS_MAX", 2000)))
        points = random.randint(low, high)
        bonus = 0
        try:
            from .user_service import user_service
            u = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
            level = user_service._level_row(u) if u else None
            if level:
                bonus = int(level.get("points_bonus") or 0)
        except Exception:
            bonus = 0
        bonus = max(0, min(bonus, 1000))
        if bonus > 0:
            points += int(round(points * bonus / 100.0))
        points = min(high, max(low, points))

        # 同一事务内 compare-and-set + 写签到记录：要么都成功，要么都回滚
        adapt = db._adapt_sql
        with db.transaction(immediate=True) as conn:
            cur = conn.cursor()
            cur.execute(adapt('''
                UPDATE users SET
                    points = COALESCE(points, 0) + ?,
                    last_checkin_date = ?
                WHERE id = ? AND (last_checkin_date IS NULL OR last_checkin_date != ?)
            '''), (points, today, user_id, today))
            if cur.rowcount != 1:
                return False, '今天已经签到过了'
            cur.execute(adapt('''
                INSERT INTO checkins (user_id, points, created_at) VALUES (?, ?, ?)
            '''), (user_id, points, _utc_stamp()))

        message = f'签到成功，获得 {points} 积分'
        if bonus > 0:
            message += f'（会员加成 {bonus}%）'
        return True, {'points': points, 'message': message}

    @staticmethod
    def get_checkin_stats(user_id):
        """获取签到统计（自然日按北京时间；created_at 按 UTC 存储后换算）"""
        # 总签到次数
        total = db.fetchone(
            'SELECT COUNT(*) as count FROM checkins WHERE user_id = ?',
            (user_id,)
        )['count']

        today_bj = datetime.now(BEIJING_TZ).date()
        month_start_bj = today_bj.replace(day=1)
        month_start_utc = datetime.combine(
            month_start_bj, dtime.min, tzinfo=BEIJING_TZ).astimezone(timezone.utc)
        month = db.fetchone(
            'SELECT COUNT(*) as count FROM checkins WHERE user_id = ? AND created_at >= ?',
            (user_id, month_start_utc.strftime('%Y-%m-%d %H:%M:%S'))
        )['count']

        # 连续签到天数（只取最近 400 条，避免历史数据无限增长拖慢查询）
        streak = 0
        rows = db.fetchall(
            'SELECT created_at FROM checkins WHERE user_id = ? ORDER BY id DESC LIMIT 400',
            (user_id,)
        ) or []
        dates = set()
        for r in rows:
            d = _beijing_date(r.get('created_at'))
            if d is not None:
                dates.add(d)
        for i in range(len(dates) + 1):
            if (today_bj - timedelta(days=i)) in dates:
                streak += 1
            else:
                break

        return {'total': total, 'month': month, 'streak': streak}
    
    @staticmethod
    def get_membership_levels():
        """获取会员等级列表"""
        return db.fetchall('SELECT * FROM membership_levels ORDER BY points_required ASC')
    
    @staticmethod
    def _is_free_level(level):
        """free / 免费档：积分 0 且有效期 0（如 level 1 'free'）。"""
        name = str(level.get('level_name') or '').strip().lower()
        if name in ('free', '免费', '免费档'):
            return True
        try:
            return int(level.get('points_required') or 0) == 0 and \
                int(level.get('duration_days') or 0) == 0
        except (TypeError, ValueError):
            return False

    @classmethod
    def exchange_membership(cls, user_id, level_id):
        """兑换会员（原子扣分，防止并发超额兑换）"""
        try:
            level_id = int(level_id)
        except (TypeError, ValueError):
            return False, '会员等级无效'
        user = db.fetchone('SELECT points FROM users WHERE id = ?', (user_id,))
        level = db.fetchone('SELECT * FROM membership_levels WHERE id = ?', (level_id,))
        
        if not user or not level:
            return False, '用户或会员等级不存在'
        
        cost = int(level.get('points_required') or 0)
        if cost < 0:
            cost = 0
        if (user.get('points', 0) or 0) < cost:
            return False, '积分不足'
        
        # 免费档不设置到期时间；付费档按等级时长计算
        duration = int(level.get('duration_days') or 30)
        if cls._is_free_level(level) or duration >= 99999:
            expiry = None  # 免费档或永久档
        else:
            expiry = datetime.now() + timedelta(days=duration)
        
        # 原子扣分：余额在条件中复核，避免两次请求同时通过余额检查
        claimed = db.execute_rowcount('''
            UPDATE users SET
                points = points - ?,
                membership_level = ?,
                membership_expiry = ?
            WHERE id = ? AND COALESCE(points, 0) >= ?
        ''', (cost, level_id, expiry, user_id, cost))
        if claimed != 1:
            return False, '积分不足'

        if expiry is None:
            return True, f'成功兑换 {level["level_name"]}（免费档）'
        return True, f'成功兑换 {level["level_name"]}，有效期至 {expiry.strftime("%Y-%m-%d")}'

    @staticmethod
    def _coerce_int(value, field):
        if isinstance(value, bool):
            raise ValueError(f'{field}必须为整数')
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError(f'{field}必须为整数')
            value = int(value)
        elif isinstance(value, str):
            value = int(value.strip())
        elif not isinstance(value, int):
            raise ValueError(f'{field}必须为整数')
        return value

    @staticmethod
    def update_user_points(user_id, points):
        """管理员修改用户积分（校验：非负整数、用户必须存在）"""
        try:
            points = PointsService._coerce_int(points, '积分')
        except (TypeError, ValueError):
            return False, '积分必须为非负整数'
        if points < 0:
            return False, '积分不能为负数'
        if not db.fetchone('SELECT id FROM users WHERE id = ?', (user_id,)):
            return False, '用户不存在'
        db.execute('UPDATE users SET points = ? WHERE id = ?', (points, user_id))
        return True, '积分已更新'

    @staticmethod
    def update_user_membership(user_id, level_id, days=30):
        """管理员修改用户会员（免费档写 NULL 到期时间，付费档校验天数）"""
        try:
            level_id = PointsService._coerce_int(level_id, '会员等级')
        except (TypeError, ValueError):
            return False, '会员等级无效'
        level = db.fetchone('SELECT * FROM membership_levels WHERE id = ?', (level_id,))
        if not level:
            return False, '会员等级不存在'

        if PointsService._is_free_level(level):
            expiry = None  # free 档无到期时间
        else:
            try:
                days = PointsService._coerce_int(days, '有效天数')
            except (TypeError, ValueError):
                return False, '有效天数无效'
            if days >= 99999:
                expiry = None  # 永久
            elif days < 1 or days > 3650:
                return False, '有效天数必须在 1-3650 之间（99999 = 永久）'
            else:
                expiry = datetime.now() + timedelta(days=days)

        if not db.fetchone('SELECT id FROM users WHERE id = ?', (user_id,)):
            return False, '用户不存在'
        db.execute('''
            UPDATE users SET membership_level = ?, membership_expiry = ? WHERE id = ?
        ''', (level_id, expiry, user_id))
        return True, '会员已更新'



# 全局服务实例
points_service = PointsService()


from .redeem_service import redeem_code_service  # noqa: E402,F401
