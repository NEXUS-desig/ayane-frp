#!/usr/bin/env bash
# 绫音FRP 一条命令安装（由面板生成）
set -euo pipefail
log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERR\033[0m %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "请用 root 运行：在命令前加 sudo"

log "写入 /etc/frp/frpc.toml"
mkdir -p /etc/frp
cat > /etc/frp/frpc.toml <<'CFGEOF'
@@TOML@@
CFGEOF
chmod 600 /etc/frp/frpc.toml

if ! command -v frpc >/dev/null 2>&1 && [ ! -x /usr/local/bin/frpc ]; then
  case "$(uname -m)" in
    x86_64|amd64) A=amd64 ;;
    aarch64|arm64) A=arm64 ;;
    armv7l|armv6l|armhf) A=arm ;;
    i386|i686) A=386 ;;
    *) die "不支持的架构: $(uname -m)" ;;
  esac
  VER=0.61.0
  URL="https://github.com/fatedier/frp/releases/download/v${VER}/frp_${VER}_linux_${A}.tar.gz"
  TMPD=$(mktemp -d)
  trap 'rm -rf "$TMPD"' EXIT INT TERM
  log "下载 frpc (${A}) ..."
  OK=0
  for M in "https://ghfast.top/$URL" "https://ghproxy.net/$URL" "https://gh-proxy.com/$URL" "$URL"; do
    if curl -fL --retry 2 --connect-timeout 10 --max-time 180 -o "$TMPD/frp.tgz" "$M" 2>/dev/null \
        && tar tzf "$TMPD/frp.tgz" >/dev/null 2>&1; then
      tar xzf "$TMPD/frp.tgz" -C "$TMPD"
      F=$(find "$TMPD" -type f -name frpc | head -n1)
      if [ -n "$F" ]; then install -m 0755 "$F" /usr/local/bin/frpc; OK=1; break; fi
    fi
  done
  [ "$OK" -eq 1 ] || die "frpc 下载失败，请手动下载 frp_${VER}_linux_${A}.tar.gz，把 frpc 放到 /usr/local/bin/frpc 后重试"
  log "frpc 安装完成"
fi

if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
  log "注册 systemd 服务"
  cat > /etc/systemd/system/frpc.service <<'SVCEOF'
[Unit]
Description=frpc (绫音FRP)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/bin/frpc -c /etc/frp/frpc.toml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SVCEOF
  systemctl daemon-reload
  systemctl enable frpc >/dev/null 2>&1 || true
  systemctl restart frpc
  sleep 1
  systemctl --no-pager --lines=5 status frpc || true
  echo "完成。查看日志：journalctl -u frpc -f"
else
  log "未检测到 systemd，后台运行"
  pkill -f 'frpc -c /etc/frp/frpc.toml' >/dev/null 2>&1 || true
  nohup /usr/local/bin/frpc -c /etc/frp/frpc.toml >/var/log/cloudfrp-frpc.log 2>&1 &
  echo $! > /run/cloudfrp-frpc.pid
  echo "完成。日志：tail -f /var/log/cloudfrp-frpc.log"
fi
