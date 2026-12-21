"""节点/用户流量采样。"""
from datetime import datetime, timedelta, timezone

from app.database import db


class TrafficMixin:
    @classmethod
    def _update_proxy_traffic(cls, node_id, proxy_traffic):
        """按 frps 上报的 per-proxy 今日流量更新隧道计数，并给对应用户采样。
        主/备用节点都可能上报：同时匹配 node_id 与 backup_node_id。
        """
        rows = db.fetchall(
            "SELECT t.tunnel_id, t.name, t.user_id, u.token FROM tunnels t "
            "LEFT JOIN users u ON u.id = t.user_id "
            "WHERE t.node_id = ? OR t.backup_node_id = ?", (node_id, node_id))
        affected = set()
        for row in rows:
            name = str(row.get("name") or "")
            token = str(row.get("token") or "").strip()
            keys = [name]
            if token:
                keys.append(token + "." + name)
            for key in keys:
                item = proxy_traffic.get(key)
                if not isinstance(item, dict):
                    continue
                try:
                    up = max(0, min(int(item.get("up") or 0), 10 ** 15))
                    down = max(0, min(int(item.get("down") or 0), 10 ** 15))
                except (TypeError, ValueError, OverflowError):
                    break
                db.execute(
                    "UPDATE tunnels SET traffic_up = ?, traffic_down = ? WHERE tunnel_id = ?",
                    (up, down, row.get("tunnel_id")))
                affected.add(row.get("user_id"))
                break
        for user_id in affected:
            if user_id:
                cls._sample_user_traffic(user_id)

    @staticmethod
    def _sample_user_traffic(user_id):
        """每 5 分钟记录一次用户当日累计流量。"""
        try:
            row = db.fetchone(
                "SELECT COALESCE(SUM(traffic_up), 0) AS up, "
                "COALESCE(SUM(traffic_down), 0) AS down FROM tunnels WHERE user_id = ?",
                (user_id,))
            up = int((row or {}).get("up") or 0)
            down = int((row or {}).get("down") or 0)
            last = db.fetchone(
                "SELECT sampled_at FROM user_traffic_samples WHERE user_id = ? "
                "ORDER BY id DESC LIMIT 1", (user_id,))
            if last and last.get("sampled_at"):
                try:
                    ts = datetime.fromisoformat(str(last["sampled_at"]).replace("Z", "+00:00"))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                    if (datetime.now(timezone.utc) - ts).total_seconds() < 300:
                        return
                except Exception:
                    pass
            db.execute(
                "INSERT INTO user_traffic_samples (user_id, up, down) VALUES (?, ?, ?)",
                (user_id, up, down))
            try:
                cutoff = (datetime.now(timezone.utc) - timedelta(days=8)).strftime(
                    '%Y-%m-%d %H:%M:%S')
                db.execute("DELETE FROM user_traffic_samples WHERE sampled_at < ?",
                           (cutoff,))
            except Exception:
                pass
        except Exception:
            pass

