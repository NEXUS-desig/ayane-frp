"""节点延迟后台探测：定期 TCP 连接每个节点的 host:port，记录 RTT（毫秒）。

- 后台守护线程启动时立即探测一轮，之后每 NODE_LATENCY_INTERVAL 秒重复；
- 单节点连接超时 LATENCY_TIMEOUT 秒，最多 16 个并发；
- 成功写入 round(ms, 1)，失败写入 -1.0，并更新 latency_checked_at（UTC ISO Z）；
- 所有异常均被捕获，绝不拖垮面板或后台线程。
"""
import math
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from app.database import db
from config import config

_start_lock = threading.Lock()
_started = False
_MAX_WORKERS = 16


def _interval():
    try:
        value = int(getattr(config, "NODE_LATENCY_INTERVAL", 60) or 60)
    except (TypeError, ValueError):
        value = 60
    return max(1, value)


def _timeout():
    try:
        value = float(getattr(config, "LATENCY_TIMEOUT", 3.0))
    except (TypeError, ValueError):
        value = 3.0
    if not math.isfinite(value) or value <= 0:
        value = 3.0
    return max(0.1, min(value, 30.0))


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _measure(host, port, timeout):
    """测量一次 TCP 连接耗时（毫秒）；失败返回 -1.0。"""
    started = time.perf_counter()
    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        return round((time.perf_counter() - started) * 1000.0, 1)
    except Exception:  # noqa: BLE001 - 超时/拒绝/DNS 失败统一记为不可达
        return -1.0
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _targets():
    try:
        # 仅探测已通过审核的节点：未审核注册是免登录接口，若探测待审核节点，
        # 任意人可注册 host=内网地址 的节点借面板发起 TCP 探测（SSRF）。
        rows = db.fetchall(
            "SELECT node_id, host, port FROM nodes WHERE COALESCE(approved, 0) = 1")
    except Exception as exc:  # noqa: BLE001
        print("[!] 读取节点列表失败（延迟探测）: %s" % exc)
        return []
    targets = []
    seen = set()
    for row in rows or []:
        node_id = str(row.get("node_id") or "").strip()
        host = str(row.get("host") or "").strip()
        if not node_id or node_id in seen or not host:
            continue
        try:
            port = int(row.get("port"))
        except (TypeError, ValueError):
            continue
        if not (1 <= port <= 65535):
            continue
        seen.add(node_id)
        targets.append((node_id, host, port))
    return targets


def probe_once():
    """执行一轮延迟探测并写回数据库；返回 {node_id: latency_ms}。"""
    targets = _targets()
    if not targets:
        return {}
    timeout = _timeout()
    results = {}
    try:
        workers = max(1, min(_MAX_WORKERS, len(targets)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="node-probe") as pool:
            futures = {
                pool.submit(_measure, host, port, timeout): node_id
                for node_id, host, port in targets
            }
            for fut in as_completed(futures):
                node_id = futures[fut]
                try:
                    results[node_id] = float(fut.result())
                except Exception:  # noqa: BLE001
                    results[node_id] = -1.0
    except Exception as exc:  # noqa: BLE001
        print("[!] 节点延迟探测失败: %s" % exc)
    checked_at = _now_iso()
    for node_id, latency in results.items():
        try:
            db.execute(
                "UPDATE nodes SET latency_ms = ?, latency_checked_at = ? WHERE node_id = ?",
                (latency, checked_at, node_id))
        except Exception as exc:  # noqa: BLE001 - 单节点写失败不影响其他节点
            print("[!] 写入节点延迟失败 %s: %s" % (node_id, exc))
    return results


def start_latency_prober():
    """启动延迟探测后台线程（幂等）。"""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True

    def loop():
        while True:
            try:
                probe_once()
            except Exception as exc:  # noqa: BLE001 - 后台线程永不退出
                print("[!] 节点延迟探测线程异常: %s" % exc)
            time.sleep(_interval())

    threading.Thread(target=loop, daemon=True, name="cloudfrp-node-latency").start()
