"""绫音FRP 节点流量检测（被动、只读、元数据）。

在节点服务器上运行，仅观察隧道远程端口的前几个包：
- 解析 TLS ClientHello 的 SNI / ALPN / 握手合法性
- 对非 TLS 载荷计算香农熵
- 命中的可疑流量只把元数据写入 dpi.jsonl，由 node_client 心跳上报面板
不解密、不落盘载荷、不修改流量。Linux / root 使用（AF_PACKET）。

启动：
    python3 traffic_inspector.py --state-dir /var/lib/cloudfrp
"""
import argparse
import json
import math
import os
import socket
import struct
import sys
import time

MAX_FLOWS = 8192
FLOW_TTL = 90
MAX_BUF = 4096
MAX_EVENTS_PER_MIN = 120
LOG_MAX_BYTES = 5 * 1024 * 1024

_BENIGN_PREFIXES = (
    b"GET ", b"POST", b"HEAD", b"PUT ", b"OPTI", b"CONN", b"DELE", b"PATC", b"HTTP",
    b"SSH-", b"RFB ", b"220 ", b"EHLO", b"HELO", b"PRI *",  # HTTP/SSH/VNC/SMTP/HTTP2
    b"\x03\x00", b"\xfeSMB", b"\xffSMB",              # RDP TPKT / SMB
)


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = float(len(data))
    h = 0.0
    for c in counts:
        if c:
            p = c / n
            h -= p * math.log2(p)
    return h


def _u16(b, o):
    return struct.unpack_from("!H", b, o)[0]


def _u24(b, o):
    return (b[o] << 16) | (b[o + 1] << 8) | b[o + 2]


def parse_tls_client_hello(buf):
    """返回 (ok, sni, alpn)；ok=False 表示不像 TLS。"""
    if len(buf) < 6 or buf[0] != 0x16 or buf[1] != 0x03:
        return False, "", []
    rec_len = _u16(buf, 3)
    if rec_len > MAX_BUF:
        return False, "", []
    if len(buf) < 5 + rec_len:
        return None, "", []          # 数据还不够，继续等
    if rec_len < 4 or buf[5] != 0x01:  # handshake: ClientHello
        return False, "", []
    hs_len = _u24(buf, 6)
    body = buf[9:9 + hs_len]
    if len(body) < 38:
        return None, "", []
    try:
        p = 2 + 32                      # version + random
        sid_len = body[p]
        p += 1 + sid_len
        cs_len = _u16(body, p)
        p += 2 + cs_len
        comp_len = body[p]
        p += 1 + comp_len
        if p + 2 > len(body):
            return True, "", []
        ext_total = _u16(body, p)
        p += 2
        end = min(len(body), p + ext_total)
        sni, alpn = "", []
        while p + 4 <= end:
            etype = _u16(body, p)
            elen = _u16(body, p + 2)
            p += 4
            ext = body[p:p + elen]
            p += elen
            if etype == 0x0000 and len(ext) >= 5:       # server_name
                q = 2
                while q + 3 <= len(ext):
                    ntype = ext[q]
                    nlen = _u16(ext, q + 1)
                    q += 3
                    if ntype == 0:
                        sni = ext[q:q + nlen].decode("ascii", "ignore")
                        break
                    q += nlen
            elif etype == 0x0010 and len(ext) >= 3:     # ALPN
                q = 2
                while q + 1 <= len(ext):
                    nlen = ext[q]
                    q += 1
                    alpn.append(ext[q:q + nlen].decode("ascii", "ignore"))
                    q += nlen
        return True, sni, alpn
    except (IndexError, struct.error):
        return None, "", []


def _sni_suspicious(sni):
    if not sni:
        return False
    name = sni.rstrip(".").lower()
    if len(name) < 4 or "." not in name:
        return True
    label = name.split(".")[0]
    if len(label) < 3:
        return True
    if entropy(label.encode()) > 4.3:
        return True
    return False


class Inspector:
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.ports_path = os.path.join(state_dir, "firewall.json")
        self.log_path = os.path.join(state_dir, "dpi.jsonl")
        self.ports = set()
        self.ports_mtime = 0
        self.flows = {}
        self.event_times = []
        self.last_cleanup = 0

    def _load_ports(self):
        try:
            st = os.stat(self.ports_path)
            if st.st_mtime == self.ports_mtime:
                return
            with open(self.ports_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            ports = set()
            for raw in (data.get("tcp") or [])[:200]:
                try:
                    port = int(raw)
                except (TypeError, ValueError):
                    continue
                if 1 <= port <= 65535:
                    ports.add(port)
            self.ports = ports
            self.ports_mtime = st.st_mtime
        except (OSError, ValueError):
            pass

    def _emit(self, port, peer, verdict, reason, ent, sni, nbytes):
        now = time.time()
        self.event_times = [t for t in self.event_times if now - t < 60]
        if len(self.event_times) >= MAX_EVENTS_PER_MIN:
            return
        self.event_times.append(now)
        item = {
            "ts": int(now), "port": port, "peer": peer,
            "verdict": verdict, "reason": reason,
            "entropy": round(ent, 2), "sni": sni, "bytes": nbytes,
        }
        try:
            if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > LOG_MAX_BYTES:
                os.replace(self.log_path, self.log_path + ".1")
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            print("[dpi] %s port=%d peer=%s %s" % (verdict, port, peer, reason), flush=True)
        except OSError:
            pass

    def _classify(self, flow):
        buf = flow["buf"]
        if not buf:
            return
        port, peer = flow["port"], flow["peer"]
        if buf[:2] == b"\x16\x03":
            ok, sni, alpn = parse_tls_client_hello(bytes(buf))
            if ok is None:
                return  # 等更多数据
            if not ok:
                self._emit(port, peer, "tls_malformed",
                           "TLS 记录层异常，疑似伪 TLS 代理", entropy(buf[:512]),
                           "", len(buf))
            elif not sni:
                self._emit(port, peer, "tls_no_sni",
                           "TLS 握手未携带 SNI，疑似隐藏目标", entropy(buf[:512]),
                           "", len(buf))
            elif _sni_suspicious(sni):
                self._emit(port, peer, "tls_bad_sni",
                           "TLS SNI 不是正常域名，疑似伪装", entropy(buf[:512]),
                           sni, len(buf))
            flow["done"] = True
            return
        if any(buf.startswith(p) for p in _BENIGN_PREFIXES):
            flow["done"] = True
            return
        if len(buf) >= 640:
            ent = entropy(buf[:1024])
            if ent >= 7.2:
                self._emit(port, peer, "high_entropy",
                           "非 TLS 高熵载荷，疑似加密代理", ent, "", len(buf))
            flow["done"] = True

    def _on_payload(self, key, src, sport, dst, dport, payload):
        if not payload or dport not in self.ports:
            return
        flow = self.flows.get(key)
        if flow is None:
            if len(self.flows) >= MAX_FLOWS:
                return
            flow = {"buf": bytearray(), "port": dport, "peer": src,
                    "first": time.time(), "last": time.time(), "done": False}
            self.flows[key] = flow
        if flow["done"]:
            return
        flow["last"] = time.time()
        room = MAX_BUF - len(flow["buf"])
        if room > 0:
            flow["buf"].extend(payload[:room])
        self._classify(flow)

    def _cleanup(self):
        now = time.time()
        if now - self.last_cleanup < 10:
            return
        self.last_cleanup = now
        for key in [k for k, f in self.flows.items()
                    if now - f["last"] > FLOW_TTL or f["done"]]:
            self.flows.pop(key, None)

    def run(self):
        if not hasattr(socket, "AF_PACKET"):
            print("[✗] 当前系统不支持 AF_PACKET（仅支持 Linux）", file=sys.stderr)
            return 2
        try:
            sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW,
                                 socket.htons(0x0003))
        except PermissionError:
            print("[✗] 需要 root 权限才能抓包", file=sys.stderr)
            return 3
        sock.settimeout(0.5)
        print("[✓] 流量检测已启动（被动、仅元数据，端口列表 %s）" % self.ports_path, flush=True)
        while True:
            try:
                self._load_ports()
                try:
                    frame, addr = sock.recvfrom(4096)
                except socket.timeout:
                    self._cleanup()
                    continue
                ifname = addr[0] if addr else ""
                if not ifname or ifname == "lo" or ifname.startswith(("docker", "veth", "br-")):
                    continue
                self._handle_frame(frame)
                self._cleanup()
            except KeyboardInterrupt:
                break
            except Exception as exc:  # noqa: BLE001 - 单个坏包不能让进程退出
                print("[!] 抓包处理异常: %s" % exc, file=sys.stderr)
        return 0

    def _handle_frame(self, frame):
        if len(frame) < 34:
            return
        eth = _u16(frame, 12)
        off = 14
        if eth == 0x8100 and len(frame) > 18:
            eth = _u16(frame, 16)
            off = 18
        if eth == 0x0800:
            self._handle_ipv4(frame, off)
        elif eth == 0x86DD:
            self._handle_ipv6(frame, off)

    def _handle_ipv4(self, frame, off):
        if len(frame) < off + 20:
            return
        ihl = (frame[off] & 0x0F) * 4
        if ihl < 20 or frame[off + 9] != 6:  # 只看 TCP
            return
        total = _u16(frame, off + 2)
        src = socket.inet_ntoa(frame[off + 12:off + 16])
        dst = socket.inet_ntoa(frame[off + 16:off + 20])
        self._handle_tcp(frame, off + ihl, total - ihl, src, dst)

    def _handle_ipv6(self, frame, off):
        if len(frame) < off + 40 or frame[off + 6] != 6:
            return
        plen = _u16(frame, off + 4)
        src = socket.inet_ntop(socket.AF_INET6, frame[off + 8:off + 24])
        dst = socket.inet_ntop(socket.AF_INET6, frame[off + 24:off + 40])
        self._handle_tcp(frame, off + 40, plen, src, dst)

    def _handle_tcp(self, frame, off, avail, src, dst):
        if avail < 20 or len(frame) < off + 20:
            return
        sport, dport = _u16(frame, off), _u16(frame, off + 2)
        if dport not in self.ports and sport not in self.ports:
            return
        doff = (frame[off + 12] >> 4) * 4
        if doff < 20:
            return
        payload = frame[off + doff:off + max(doff, avail)]
        if not payload:
            return
        key = (src, sport, dst, dport)
        self._on_payload(key, src, sport, dst, dport, bytes(payload))


def main(argv=None):
    parser = argparse.ArgumentParser(description="绫音FRP 节点流量检测")
    parser.add_argument("--state-dir", default="/var/lib/cloudfrp",
                        help="与 node_client 共用状态目录（读取 firewall.json、写入 dpi.jsonl）")
    args = parser.parse_args(argv)
    os.makedirs(args.state_dir, exist_ok=True)
    return Inspector(args.state_dir).run()


if __name__ == "__main__":
    sys.exit(main())
