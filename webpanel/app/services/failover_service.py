"""Cloudflare DNS 自动回源（HTTP/HTTPS 自定义域名隧道的主备节点切换）。

当隧道配置了 backup_node_id 时，后台线程定期检查主节点心跳：
  - 主节点在线（已审核且心跳未超时）→ 域名 A 记录指向主节点 host；
  - 主节点离线、备用节点在线 → A 记录切换到备用节点 host；
  - 主节点恢复 → A 记录自动切回主节点。
frpc 配置中的 serverAddr 使用自定义域名，因此 DNS 切换同时迁移控制连接与 HTTP 入口。
"""
import ipaddress
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from app.database import db
from config import config
from .node_features import is_expired

CF_API_BASE = "https://api.cloudflare.com/client/v4"
REQUEST_TIMEOUT = 8

_state = {}
_lock = threading.RLock()
_start_lock = threading.Lock()
_started = False


def is_enabled():
    token = str(getattr(config, "CLOUDFLARE_API_TOKEN", "") or "").strip()
    zone = str(getattr(config, "CLOUDFLARE_ZONE_ID", "") or "").strip()
    return bool(token and zone)


def _cf_error_message(data, fallback):
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, list) and errors:
            parts = []
            for item in errors:
                if isinstance(item, dict):
                    message = str(item.get("message") or "").strip()
                    if message:
                        parts.append(message)
                elif item:
                    parts.append(str(item))
            if parts:
                return "; ".join(parts[:3])
    return fallback


def _cf_request(method, url, payload=None):
    """调用 Cloudflare API；返回 (ok, body_dict, error_message)。"""
    token = str(getattr(config, "CLOUDFLARE_API_TOKEN", "") or "").strip()
    headers = {
        "Authorization": "Bearer %s" % token,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "cloudfrp-panel/%s" % getattr(config, "PANEL_VERSION", "1.0"),
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
            body = json.loads(raw.decode("utf-8") or "{}")
            return False, body, _cf_error_message(body, "Cloudflare API HTTP %s" % exc.code)
        except Exception:  # noqa: BLE001
            return False, {}, "Cloudflare API HTTP %s" % exc.code
    except Exception as exc:  # noqa: BLE001 - 网络/超时/URL 错误
        return False, {}, "Cloudflare API 请求失败：%s" % exc
    try:
        body = json.loads(raw.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return False, {}, "Cloudflare API 返回非 JSON 内容"
    if not isinstance(body, dict):
        return False, {}, "Cloudflare API 返回格式异常"
    success = body.get("success")
    if success is False or (success is None and body.get("errors")):
        return False, body, _cf_error_message(body, "Cloudflare API 返回失败")
    return True, body, None


def cloudflare_ensure_a_record(domain, ip):
    """确保 domain 的 A 记录指向 ip；存在则 PATCH content，不存在则创建。

    仅依赖标准库 urllib，超时 8 秒；返回 (ok: bool, message: str)。
    """
    token = str(getattr(config, "CLOUDFLARE_API_TOKEN", "") or "").strip()
    zone_id = str(getattr(config, "CLOUDFLARE_ZONE_ID", "") or "").strip()
    if not token or not zone_id:
        return False, "未配置 CLOUDFLARE_API_TOKEN / CLOUDFLARE_ZONE_ID"

    name = str(domain or "").strip().lower().rstrip(".")
    target = str(ip or "").strip()
    if not name:
        return False, "域名不能为空"
    try:
        addr = ipaddress.ip_address(target)
    except ValueError:
        return False, "节点地址不是有效的 IP：%s" % target
    if addr.version != 4:
        return False, "Cloudflare A 记录仅支持 IPv4 地址：%s" % target

    zone_seg = urllib.parse.quote(zone_id, safe="")
    records_url = "%s/zones/%s/dns_records" % (CF_API_BASE, zone_seg)
    query = urllib.parse.urlencode({"type": "A", "name": name, "per_page": 100})
    ok, body, err = _cf_request("GET", records_url + "?" + query)
    if not ok:
        return False, err

    record = None
    for item in body.get("result") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        item_name = str(item.get("name") or "").strip().lower().rstrip(".")
        item_type = str(item.get("type") or "A").strip().upper()
        if item_type != "A":
            continue
        if item_name and item_name != name:
            continue
        record = item
        break

    if record and record.get("id"):
        rid = urllib.parse.quote(str(record["id"]), safe="")
        ok, body, err = _cf_request(
            "PATCH", records_url + "/" + rid, {"content": target})
        if not ok:
            return False, err
        return True, "已更新 A 记录 %s -> %s" % (name, target)

    payload = {
        "type": "A",
        "name": name,
        "content": target,
        "ttl": 60,
        "proxied": False,
    }
    ok, body, err = _cf_request("POST", records_url, payload)
    if not ok:
        return False, err
    return True, "已创建 A 记录 %s -> %s" % (name, target)


def _node_online(node, now=None):
    """节点是否在线：已审核、未过期且心跳年龄不超过 NODE_OFFLINE_SECONDS。"""
    if not node:
        return False
    try:
        if not int(node.get("approved") or 0):
            return False
    except (TypeError, ValueError):
        return False
    if is_expired(node.get("expires_at")):
        return False
    now = time.time() if now is None else float(now)
    age = None
    hb_ts = node.get("last_heartbeat_ts")
    if hb_ts not in (None, ""):
        try:
            age = now - float(hb_ts)
        except (TypeError, ValueError):
            age = None
    if age is None:
        last_heartbeat = node.get("last_heartbeat")
        if isinstance(last_heartbeat, str):
            try:
                last_heartbeat = datetime.fromisoformat(
                    last_heartbeat.replace("Z", "+00:00"))
            except ValueError:
                last_heartbeat = None
        if isinstance(last_heartbeat, datetime):
            if last_heartbeat.tzinfo is None:
                last_heartbeat = last_heartbeat.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - last_heartbeat).total_seconds()
    if age is None:
        return False
    try:
        threshold = float(getattr(config, "NODE_OFFLINE_SECONDS", 35) or 35)
    except (TypeError, ValueError):
        threshold = 35.0
    return age <= threshold


def _failover_tunnels():
    try:
        rows = db.fetchall(
            "SELECT tunnel_id, node_id, backup_node_id, type, custom_domain "
            "FROM tunnels WHERE backup_node_id IS NOT NULL AND backup_node_id != '' "
            "AND custom_domain IS NOT NULL AND custom_domain != '' "
            "AND COALESCE(disabled, 0) = 0")
    except Exception:  # noqa: BLE001 - 数据库异常不能拖垮后台线程
        return []
    out = []
    for row in rows or []:
        if str(row.get("type") or "").lower() in ("http", "https"):
            out.append(row)
    return out


def _ipv4_error(node_id, host):
    """Cloudflare A 记录只支持 IPv4；节点地址为 IPv6/主机名/空时返回清晰提示。"""
    host = str(host or "").strip()
    if not host:
        return "节点 %s 未配置地址，跳过" % node_id
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return "节点 %s 地址不是有效的 IPv4（%s），Cloudflare A 记录仅支持 IPv4，跳过" % (
            node_id, host)
    if addr.version != 4:
        return "节点 %s 地址为 IPv6（%s），Cloudflare A 记录仅支持 IPv4，跳过" % (
            node_id, host)
    return None


def _nodes_map():
    try:
        rows = db.fetchall(
            "SELECT node_id, name, host, port, approved, expires_at, "
            "last_heartbeat, last_heartbeat_ts FROM nodes")
    except Exception:  # noqa: BLE001
        return {}
    return {str(r.get("node_id")): r for r in (rows or []) if r.get("node_id") is not None}


def reset_state():
    """清空内存状态（测试/热重置用）。"""
    with _lock:
        _state.clear()


def forget_tunnel(tunnel_id):
    """丢弃单条隧道的回源缓存状态（隧道删除/编辑后下次重新判定）。"""
    with _lock:
        _state.pop(str(tunnel_id), None)


def forget_tunnels(tunnel_ids):
    with _lock:
        for tunnel_id in tunnel_ids or []:
            _state.pop(str(tunnel_id), None)


def forget_node(node_id):
    """丢弃引用该节点的全部回源状态。"""
    nid = str(node_id)
    with _lock:
        for key in [k for k, st in _state.items()
                    if str(st.get("primary") or "") == nid
                    or str(st.get("backup") or "") == nid]:
            _state.pop(key, None)


def recover_tunnels(tunnel_ids):
    """备用节点被删除/解除后调用：若主节点在线，立即把域名 A 记录切回主节点。

    常规的悬空 backup_node_id 由 evaluate_once 处理（主节点在线时不再因备用节点
    缺失而跳过）；这里处理 delete_node 已清空 backup_node_id、隧道不再进入
    _failover_tunnels 的情况，保证 DNS 仍能回源到主节点。
    """
    ids = [str(t) for t in (tunnel_ids or []) if t]
    if not ids:
        return []
    with _lock:
        states = {tid: dict(_state.get(tid) or {}) for tid in ids}
    nodes = _nodes_map()
    now = time.time()
    results = []
    for tunnel_id in ids:
        try:
            row = db.fetchone(
                "SELECT tunnel_id, node_id, backup_node_id, type, custom_domain "
                "FROM tunnels WHERE tunnel_id = ?", (tunnel_id,))
        except Exception:  # noqa: BLE001
            row = None
        state = states.get(tunnel_id) or {}
        if row:
            domain = str(row.get("custom_domain") or "").strip()
            primary_id = str(row.get("node_id") or "")
        else:
            domain = str(state.get("domain") or "").strip()
            primary_id = str(state.get("primary") or "")
        primary = nodes.get(primary_id)
        if not domain or not _node_online(primary, now):
            continue
        desired_ip = str(primary.get("host") or "").strip()
        ip_err = _ipv4_error(primary_id, desired_ip)
        if ip_err:
            results.append({"tunnel_id": tunnel_id, "domain": domain,
                            "ok": False, "message": ip_err})
            continue
        if state.get("last_ip") == desired_ip and state.get("active_node") == primary_id:
            continue
        with _lock:
            _state.pop(tunnel_id, None)
        try:
            ok, message = cloudflare_ensure_a_record(domain, desired_ip)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, str(exc)
        results.append({"tunnel_id": tunnel_id, "domain": domain,
                        "ok": ok, "message": message})
        if ok:
            print("[failover] 备用节点移除，%s 已回切主节点 %s" % (domain, desired_ip))
        else:
            print("[!] failover 回切 %s -> %s 失败: %s" % (domain, desired_ip, message))
    return results


def evaluate_once():
    """执行一轮回源判定；返回本轮各隧道的状态快照列表。

    锁只保护内存状态读写；Cloudflare API 调用全部在锁外执行，
    避免网络慢/失败时阻塞 forget_tunnel / get_status 等请求线程。
    """
    tunnels = _failover_tunnels()
    nodes = _nodes_map()
    now = time.time()
    order = []
    snapshots = {}
    plan = []  # (tunnel_id, domain, desired_ip, active_node)
    with _lock:
        active_ids = set()
        for tunnel in tunnels:
            tunnel_id = str(tunnel.get("tunnel_id") or "")
            if not tunnel_id:
                continue
            active_ids.add(tunnel_id)
            order.append(tunnel_id)
            domain = str(tunnel.get("custom_domain") or "").strip()
            primary_id = str(tunnel.get("node_id") or "")
            backup_id = str(tunnel.get("backup_node_id") or "")
            state = _state.setdefault(tunnel_id, {
                "tunnel_id": tunnel_id,
                "domain": domain,
                "primary": primary_id,
                "backup": backup_id,
                "active_node": None,
                "last_ip": None,
                "last_error": "",
                "updated_at": None,
                "primary_online": False,
                "backup_online": False,
                "backup_missing": False,
                "_skip_logged": None,
                "_last_domain": None,
            })
            state["domain"] = domain
            state["primary"] = primary_id
            state["backup"] = backup_id

            primary = nodes.get(primary_id)
            backup = nodes.get(backup_id) if backup_id else None
            primary_online = _node_online(primary, now)
            backup_online = _node_online(backup, now) if backup else False
            state["primary_online"] = primary_online
            state["backup_online"] = backup_online
            state["backup_missing"] = bool(backup_id) and backup is None

            def _record_error(message, state=state, domain=domain, tunnel_id=tunnel_id):
                state["last_error"] = message
                if state.get("_skip_logged") != message:
                    print("[failover] 跳过 %s：%s" % (domain, message))
                    state["_skip_logged"] = message
                snapshots[tunnel_id] = {k: v for k, v in state.items() if not k.startswith("_")}

            if not primary:
                _record_error("主节点不存在，跳过（保留现有 DNS 记录）")
                continue

            if primary_online:
                # 只要主节点在线就始终指向主节点——即使备用节点已被删除/悬空也照常回切
                desired_ip = str(primary.get("host") or "").strip()
                active_node = primary_id
            elif backup_online:
                desired_ip = str(backup.get("host") or "").strip()
                active_node = backup_id
            elif not backup_id or backup is None:
                _record_error("主节点离线且备用节点不存在，跳过（保留现有 DNS 记录）")
                continue
            else:
                _record_error("主备节点均离线，跳过（保留现有 DNS 记录）")
                continue

            if not desired_ip:
                _record_error("节点 %s 未配置地址，跳过" % active_node)
                continue
            ip_err = _ipv4_error(active_node, desired_ip)
            if ip_err:
                _record_error(ip_err)
                continue

            # 自定义域名变更后必须重新确保新域名的 A 记录
            if state.get("_last_domain") != domain:
                state["_last_domain"] = domain
                state["last_ip"] = None
                state["active_node"] = None
            state["_skip_logged"] = None
            if state.get("last_ip") == desired_ip:
                state["active_node"] = active_node
                state["last_error"] = ""
                snapshots[tunnel_id] = {k: v for k, v in state.items() if not k.startswith("_")}
            else:
                plan.append((tunnel_id, domain, desired_ip, active_node))

        # 清理已删除/已取消备用节点的内存状态
        for stale in [key for key in _state if key not in active_ids]:
            _state.pop(stale, None)

    # 网络调用在锁外执行
    for tunnel_id, domain, desired_ip, active_node in plan:
        try:
            ok, message = cloudflare_ensure_a_record(domain, desired_ip)
        except Exception as exc:  # noqa: BLE001 - 单个域名失败不能中断其他隧道
            ok, message = False, str(exc)
        with _lock:
            state = _state.get(tunnel_id)
            if state is None or state.get("domain") != domain:
                continue  # 期间隧道被删除或改了域名，丢弃本次结果
            if ok:
                state["last_ip"] = desired_ip
                state["active_node"] = active_node
                state["last_error"] = ""
                state["updated_at"] = int(time.time())
                print("[failover] %s -> %s（节点 %s）：%s" % (
                    domain, desired_ip, active_node, message))
            else:
                state["last_error"] = message
                state["updated_at"] = int(time.time())
                print("[!] failover %s -> %s 失败: %s" % (domain, desired_ip, message))
            snapshots[tunnel_id] = {k: v for k, v in state.items() if not k.startswith("_")}

    return [snapshots[tid] for tid in order if tid in snapshots]


def get_status():
    """管理后台状态：当前回源配置与最近一次切换结果。"""
    tunnels = _failover_tunnels()
    nodes = _nodes_map()
    now = time.time()
    records = []
    with _lock:
        for tunnel in tunnels:
            tunnel_id = str(tunnel.get("tunnel_id") or "")
            primary_id = str(tunnel.get("node_id") or "")
            backup_id = str(tunnel.get("backup_node_id") or "")
            primary = nodes.get(primary_id) or {}
            backup = nodes.get(backup_id) or {}
            state = _state.get(tunnel_id) or {}
            records.append({
                "tunnel_id": tunnel_id,
                "domain": str(tunnel.get("custom_domain") or "").strip(),
                "primary": primary_id,
                "backup": backup_id,
                "primary_name": primary.get("name") or primary_id,
                "backup_name": backup.get("name") or backup_id,
                "primary_online": _node_online(primary, now) if primary else False,
                "backup_online": _node_online(backup, now) if backup else False,
                "backup_missing": bool(backup_id) and not bool(backup),
                "active_node": state.get("active_node"),
                "last_ip": state.get("last_ip"),
                "last_error": state.get("last_error") or "",
                "updated_at": state.get("updated_at"),
            })
    return {
        "enabled": is_enabled(),
        "records": records,
        "check_interval": getattr(config, "FAILOVER_CHECK_INTERVAL", 30),
        "node_offline_seconds": getattr(config, "NODE_OFFLINE_SECONDS", 35),
    }


def start_failover_scheduler():
    """启动后台回源检查线程（幂等；未配置 Cloudflare 时禁用）。"""
    global _started
    if not is_enabled():
        return
    with _start_lock:
        if _started:
            return
        _started = True

    def _interval():
        try:
            return max(1, int(getattr(config, "FAILOVER_CHECK_INTERVAL", 30) or 30))
        except (TypeError, ValueError):
            return 30

    def loop():
        time.sleep(min(5, _interval()))
        while True:
            try:
                evaluate_once()
            except Exception as exc:  # noqa: BLE001 - 后台线程永不退出
                print("[!] DNS 自动回源检查异常: %s" % exc)
            time.sleep(_interval())

    threading.Thread(target=loop, daemon=True, name="cloudfrp-failover").start()
