#!/usr/bin/env bash
# 绫音FRP 捐赠节点一键安装（由面板生成，无需任何参数）
# 用法：sudo bash cloudfrp-node-install.sh
# 可选：--uninstall（卸载）  --regenerate-token（更换 FRP Token）  --skip-frps（复用已有 frps）  --insecure（HTTPS 自签证书）
set -euo pipefail

# 先探测 python3，供卸载分支与后续步骤共用（set -u 下不能引用未定义变量）
PYBIN="${PYBIN:-$(command -v python3 2>/dev/null || true)}"

PANEL='@@PANEL@@'
HOST='@@HOST@@'
NODE_NAME='@@NAME@@'
FRPS_PORT='@@PORT@@'
FRPS_TOKEN='@@TOKEN@@'
FRPS_VHOST_HTTP='@@VHOST_HTTP_PORT@@'
FRPS_VHOST_HTTPS='@@VHOST_HTTPS_PORT@@'
# 节点元信息（面板策略/展示字段，写入 node.env 供客户端注册时上报）
NODE_REGION='@@REGION@@'
BANDWIDTH_MBPS='@@BANDWIDTH_MBPS@@'
ADMIN_PORT='@@ADMIN_PORT@@'
ALLOWED_PORTS='@@ALLOWED_PORTS@@'
EXPIRES_AT='@@EXPIRES_AT@@'
IS_OVERSEAS='@@IS_OVERSEAS@@'
FRP_VER="0.61.0"

ETC_DIR=/etc/cloudfrp
STATE_DIR=/var/lib/cloudfrp
ENV_FILE="$ETC_DIR/node.env"
FRPS_CONFIG="$ETC_DIR/frps.toml"
NODE_SERVICE=/etc/systemd/system/cloudfrp-node.service
FRPS_SERVICE=/etc/systemd/system/frps.service
CLIENT_DST=/opt/cloudfrp/node_client.py
DPI_DST=/opt/cloudfrp/traffic_inspector.py
DPI_SERVICE=/etc/systemd/system/cloudfrp-dpi.service
RUN_WRAPPER=/opt/cloudfrp/run-node.sh
INSTALL_MARKER="$ETC_DIR/.installed-frps"

log()  { printf '\033[1;34m==> \033[0m%s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[✗]\033[0m %s\n' "$*" >&2; exit 1; }

# 读取 node.env 中 KEY="value" / KEY=value 的值（不存在时输出空）
env_file_get() {
  local key="$1"
  [ -f "$ENV_FILE" ] || return 0
  sed -n "s/^${key}=\"\{0,1\}\([^\"#]*\)\"\{0,1\}[[:space:]]*\$/\1/p" "$ENV_FILE" 2>/dev/null | head -n1
}

[ "$(id -u)" -eq 0 ] || die "请用 root 运行：sudo bash $0"

have_systemd() {
  [ -d /run/systemd/system ] || return 1
  command -v systemctl >/dev/null 2>&1 || return 1
  systemctl show -p Version --value >/dev/null 2>&1
}
SYSTEMD=0
have_systemd && SYSTEMD=1

UNINSTALL=0; REGEN=0; SKIP_FRPS=0; INSECURE=0
for arg in "$@"; do
  case "$arg" in
    --uninstall) UNINSTALL=1 ;;
    --regenerate-token) REGEN=1 ;;
    --skip-frps) SKIP_FRPS=1 ;;
    --insecure) INSECURE=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) warn "忽略未知参数：$arg" ;;
  esac
done

managed_frps_service() {
  [ -f "$FRPS_SERVICE" ] && grep -q 'Managed-by: cloudfrp-installer' "$FRPS_SERVICE"
}

if [ "$UNINSTALL" -eq 1 ]; then
  log "停止并移除 绫音FRP 节点服务..."
  if [ "$SYSTEMD" -eq 1 ]; then
    systemctl disable --now cloudfrp-node.service 2>/dev/null || true
  elif [ -f "$CLIENT_DST" ]; then
    "$PYBIN" "$CLIENT_DST" --stop >/dev/null 2>&1 || true
  fi
  if managed_frps_service; then
    [ "$SYSTEMD" -eq 1 ] && systemctl disable --now frps.service 2>/dev/null || true
    rm -f "$FRPS_SERVICE"
    if [ -f "$INSTALL_MARKER" ]; then rm -f /usr/local/bin/frps; fi
  fi
  rm -f "$NODE_SERVICE"
  [ "$SYSTEMD" -eq 1 ] && systemctl daemon-reload 2>/dev/null || true
  if command -v crontab >/dev/null 2>&1; then
    crontab -l 2>/dev/null | grep -v 'cloudfrp-node' | crontab - 2>/dev/null || true
  fi
  # 带宽限速：停止开机自启服务、清 tc/iptables 规则
  if [ "$SYSTEMD" -eq 1 ]; then
    systemctl disable --now cloudfrp-bandwidth.service 2>/dev/null || true
  fi
  rm -f /etc/systemd/system/cloudfrp-bandwidth.service

  # 流量检测
  if [ "$SYSTEMD" -eq 1 ]; then
    systemctl disable --now cloudfrp-dpi.service 2>/dev/null || true
  fi
  rm -f "$DPI_SERVICE" "$DPI_DST"
  [ "$SYSTEMD" -eq 1 ] && systemctl daemon-reload 2>/dev/null || true

  # 撤销本脚本写入的 SSH 密码登录配置
  if [ -f /etc/ssh/sshd_config.d/99-cloudfrp-password.conf ]; then
    rm -f /etc/ssh/sshd_config.d/99-cloudfrp-password.conf
    systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
    log "已移除 cloudfrp 的 SSH 密码登录配置"
  fi
  if [ -x /opt/cloudfrp/bandwidth.sh ]; then
    /opt/cloudfrp/bandwidth.sh clear >/dev/null 2>&1 || true
  fi
  if [ -f /etc/cloudfrp/bandwidth.conf ]; then
    # shellcheck disable=SC1091
    . /etc/cloudfrp/bandwidth.conf 2>/dev/null || true
    if [ -n "${BANDWIDTH_UID:-}" ]; then
      iptables -t mangle -D OUTPUT -m owner --uid-owner "$BANDWIDTH_UID" -j MARK --set-mark 20 >/dev/null 2>&1 || true
      ip6tables -t mangle -D OUTPUT -m owner --uid-owner "$BANDWIDTH_UID" -j MARK --set-mark 20 >/dev/null 2>&1 || true
    fi
  fi

  # 系统用户（仅在 /var/lib/cloudfrp 记录过时清理对应账号）
  SYSUSER=""
  if [ -f "$STATE_DIR/system-user.txt" ]; then
    SYSUSER=$(sed -n 's/^SYS_USER=//p' "$STATE_DIR/system-user.txt" 2>/dev/null | head -n1)
  fi
  if [ -z "$SYSUSER" ] && [ -f "$STATE_DIR/panel-account.txt" ]; then
    SYSUSER=$(sed -n 's/^系统用户：//p' "$STATE_DIR/panel-account.txt" 2>/dev/null | head -n1 | tr -d ' ')
  fi
  case "$SYSUSER" in
    cfrp_*)
      if id "$SYSUSER" >/dev/null 2>&1; then
        userdel "$SYSUSER" >/dev/null 2>&1 || warn "系统用户 $SYSUSER 删除失败，请手动处理"
        log "已删除系统用户 $SYSUSER"
      fi
      ;;
  esac

  [ "$SYSTEMD" -eq 1 ] && systemctl daemon-reload 2>/dev/null || true
  rm -rf "$ETC_DIR" /opt/cloudfrp "$STATE_DIR"
  log "已卸载节点客户端、配置与由本脚本安装的 frps。"
  UNINSTALL_PORTS="${FRPS_PORT}"
  case "$FRPS_VHOST_HTTP" in ''|*[!0-9]*) ;; *) [ "$FRPS_VHOST_HTTP" -gt 0 ] && UNINSTALL_PORTS="$UNINSTALL_PORTS ${FRPS_VHOST_HTTP}" ;; esac
  case "$FRPS_VHOST_HTTPS" in ''|*[!0-9]*) ;; *) [ "$FRPS_VHOST_HTTPS" -gt 0 ] && UNINSTALL_PORTS="$UNINSTALL_PORTS ${FRPS_VHOST_HTTPS}" ;; esac
  log "如需撤销防火墙放行：ufw delete allow <端口>/tcp 或 firewall-cmd --permanent --remove-port=<端口>/tcp（本次端口：${UNINSTALL_PORTS}）"
  exit 0
fi

case "$FRPS_PORT" in
  ''|*[!0-9]*) die "FRPS 端口无效：$FRPS_PORT" ;;
esac
if [ "$FRPS_PORT" -lt 1 ] || [ "$FRPS_PORT" -gt 65535 ]; then
  die "FRPS 端口必须在 1-65535 之间：$FRPS_PORT"
fi
validate_vhost_port() {
  local label="$1" value="$2"
  case "$value" in
    ''|0) printf '0'; return 0 ;;
    *[!0-9]*) die "${label}无效：$value" ;;
  esac
  if [ "$value" -lt 0 ] || [ "$value" -gt 65535 ]; then
    die "${label}必须在 0-65535 之间：$value"
  fi
  printf '%s' "$value"
}
FRPS_VHOST_HTTP=$(validate_vhost_port "VHOST HTTP 端口" "$FRPS_VHOST_HTTP")
FRPS_VHOST_HTTPS=$(validate_vhost_port "VHOST HTTPS 端口" "$FRPS_VHOST_HTTPS")
[ -n "$FRPS_TOKEN" ] || die "FRP Token 为空，请回到面板重新生成安装脚本"

# ── 节点元信息清洗：去除换行/引号/命令替换字符，数值做范围钳制 ──────────────
sanitize_text() {
  local value="$1" maxlen="$2"
  printf '%s' "$value" \
    | tr -d '\r\n"'"'"'\\`$' \
    | cut -c "1-${maxlen}" \
    | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}
sanitize_uint() {
  local value="$1" default="$2" max="$3"
  case "$value" in ''|*[!0-9]*) value="$default" ;; esac
  [ -n "$value" ] || value="$default"
  if [ -n "$max" ] && [ "$value" -gt "$max" ]; then value="$max"; fi
  printf '%s' "$value"
}
sanitize_port_list() {
  printf '%s' "$1" | tr -cd '0-9,\-' | cut -c1-256
}
sanitize_date() {
  printf '%s' "$1" | tr -cd '0-9:TZ +-.' | cut -c1-32
}
NODE_REGION=$(sanitize_text "$NODE_REGION" 64)
BANDWIDTH_MBPS=$(sanitize_uint "$BANDWIDTH_MBPS" 0 1000000)
ADMIN_PORT=$(sanitize_uint "$ADMIN_PORT" 0 65535)
ALLOWED_PORTS=$(sanitize_port_list "$ALLOWED_PORTS")
EXPIRES_AT=$(sanitize_date "$EXPIRES_AT")
case "$IS_OVERSEAS" in 1|true|TRUE|yes|YES|on|ON) IS_OVERSEAS=1 ;; *) IS_OVERSEAS=0 ;; esac
if [ -n "$ALLOWED_PORTS" ]; then
  log "面板端口策略：允许端口 ${ALLOWED_PORTS}（由面板分配与校验，本脚本继续安装）"
fi

# 配置/状态目录必须在写入 marker、下载 frps 之前就存在（set -e 下 touch 不会自己建目录）
install -d -m 0755 "$ETC_DIR" "$STATE_DIR" /opt/cloudfrp

# ── 幂等：替换前先停止已有服务，并保留既有 Token ────────────────────────────
log "停止已有服务（替换前先停止，避免端口冲突）..."
if [ "$SYSTEMD" -eq 1 ]; then
  systemctl stop cloudfrp-node.service 2>/dev/null || true
  if managed_frps_service; then systemctl stop frps.service 2>/dev/null || true; fi
elif [ -f "$CLIENT_DST" ]; then
  "$PYBIN" "$CLIENT_DST" --stop >/dev/null 2>&1 || true
fi

if [ "$REGEN" -eq 0 ] && [ -f "$ENV_FILE" ]; then
  OLD_TOKEN=$(sed -n 's/^CLOUDFRP_TOKEN="\{0,1\}\([^"#]*\)"\{0,1\}[[:space:]]*$/\1/p' "$ENV_FILE" | head -n1)
  if [ -n "${OLD_TOKEN:-}" ]; then
    log "沿用已有 FRP Token（如需更换请加 --regenerate-token）"
    if [ "$OLD_TOKEN" != "$FRPS_TOKEN" ]; then
      warn "已有节点 Token 与本次脚本的共享 Token 不一致：已保留旧 Token。"
      warn "  如需切换为面板共享 Token（备用节点自动回源要求所有节点 Token 一致），请加 --regenerate-token 重新运行。"
    fi
    FRPS_TOKEN="$OLD_TOKEN"
  fi
fi

# ── 依赖：curl 必需；python3-psutil 可选（缺失也能运行） ─────────────────────
if ! command -v curl >/dev/null 2>&1; then
  log "安装 curl ..."
  if command -v apt-get >/dev/null 2>&1; then apt-get update -qq && apt-get install -y curl
  elif command -v dnf >/dev/null 2>&1; then dnf install -y curl
  elif command -v yum >/dev/null 2>&1; then yum install -y curl
  else die "缺少 curl 且无法自动安装，请先安装 curl 后重试"; fi
fi
if ! command -v python3 >/dev/null 2>&1; then
  log "安装 python3 ..."
  if command -v apt-get >/dev/null 2>&1; then apt-get update -qq && apt-get install -y python3
  elif command -v dnf >/dev/null 2>&1; then dnf install -y python3
  elif command -v yum >/dev/null 2>&1; then yum install -y python3
  else die "缺少 python3 且无法自动安装"; fi
fi
PYBIN=$(command -v python3)
[ -x "$PYBIN" ] || die "python3 路径无效：$PYBIN"
if ! "$PYBIN" -c 'import psutil' >/dev/null 2>&1; then
  log "安装 python3-psutil（可选，失败不影响心跳）..."
  { command -v apt-get >/dev/null 2>&1 && apt-get install -y python3-psutil; } \
    || { command -v dnf >/dev/null 2>&1 && dnf install -y python3-psutil; } \
    || { command -v yum >/dev/null 2>&1 && yum install -y python3-psutil; } \
    || "$PYBIN" -m pip install --quiet psutil \
    || warn "psutil 安装失败，客户端将使用 /proc 回退采集"
fi

# ── IPv6 模式：on=强制只走 IPv6；off=仅 IPv4；auto=IPv6 优先、IPv4 兜底 ─────
IPV6_MODE='@@IPV6@@'

has_v6() {
  command -v ip >/dev/null 2>&1 \
    && ip -6 addr show scope global 2>/dev/null | grep -q "inet6"
}

# ── 节点地址自动探测（auto 时优先取 IPv6） ───────────────────────────────────
if [ -z "$HOST" ]; then
  log "自动探测公网 IP..."
  if [ "$IPV6_MODE" != "off" ]; then
    HOST=$(curl -6 -fsS --max-time 8 https://api6.ipify.org 2>/dev/null \
        || curl -6 -fsS --max-time 8 https://v6.ident.me 2>/dev/null)
    if [ -n "$HOST" ]; then log "探测到 IPv6 地址"; fi
  fi
  [ -n "$HOST" ] || HOST=$(curl -4 -fsS --max-time 8 https://api.ipify.org 2>/dev/null \
      || curl -4 -fsS --max-time 8 https://ifconfig.me/ip 2>/dev/null \
      || hostname -I 2>/dev/null | awk '{print $1}')
fi
[ -n "$HOST" ] || die "无法探测公网 IP，请在面板填写节点地址后重新下载脚本"
log "节点地址：$HOST   面板：$PANEL   端口：$FRPS_PORT"

# ── 面板健康检查（脚本可验证面板 URL 是否可达） ──────────────────────────────
PANEL_CURL=(-fsS --connect-timeout 5 --max-time 10)
# 二进制下载单独使用更宽松的超时/重试，并跟随 301/302 跳转（海外链路常见 HTTP→HTTPS）
BIN_CURL=(-fL --connect-timeout 15 --max-time 300 --retry 3 --retry-delay 2)
if [ "$INSECURE" -eq 1 ]; then
  PANEL_CURL+=(-k)
  BIN_CURL+=(-k)
fi
health_ok() {
  local body
  body=$(curl "${PANEL_CURL[@]}" "${PANEL}/api/health" 2>/dev/null || true)
  printf '%s' "$body" | grep -q '"ok"[[:space:]]*:[[:space:]]*true'
}
log "检查面板健康状态 ${PANEL}/api/health ..."
HEALTH=0
for _ in 1 2 3; do
  if health_ok; then HEALTH=1; break; fi
  sleep 2
done
if [ "$HEALTH" -ne 1 ]; then
  die "无法访问面板 ${PANEL}/api/health。请确认：1) 地址与端口正确；2) 本机可出站访问面板；3) 面板已启动。修复后重新运行本脚本。"
fi

# ── 判断是否需要安装/启动 frps ───────────────────────────────────────────────
port_in_use() {
  if command -v ss >/dev/null 2>&1; then
    ss -ltn "sport = :$1" 2>/dev/null | grep -q LISTEN
  elif command -v netstat >/dev/null 2>&1; then
    netstat -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$1\$"
  else
    return 1
  fi
}

MANAGE_FRPS=1
if [ "$SKIP_FRPS" -eq 1 ]; then MANAGE_FRPS=0; fi
if port_in_use "$FRPS_PORT"; then
  if command -v frps >/dev/null 2>&1 \
      || { command -v pgrep >/dev/null 2>&1 && pgrep -x frps >/dev/null 2>&1; }; then
    log "端口 ${FRPS_PORT} 已有 frps 在监听，复用现有 frps（不创建 frps.service）"
    MANAGE_FRPS=0
  else
    die "端口 ${FRPS_PORT} 已被其他进程占用。请释放该端口，或在面板换一个端口重新生成脚本。"
  fi
fi
if [ "$MANAGE_FRPS" -eq 0 ] && ! command -v frps >/dev/null 2>&1; then
  warn "未检测到 frps 可执行文件；节点会上报心跳，但隧道无法转发流量"
fi
if [ "$MANAGE_FRPS" -eq 0 ]; then
  if [ "$FRPS_VHOST_HTTP" -gt 0 ] || [ "$FRPS_VHOST_HTTPS" -gt 0 ]; then
    warn "当前复用已有 frps（未托管配置）：域名回源需要该 frps 已启用 vhostHTTPPort=${FRPS_VHOST_HTTP} / vhostHTTPSPort=${FRPS_VHOST_HTTPS} 并放行对应端口"
  fi
else
  # 托管的 frps 只要有一个端口绑定失败就会整体退出：仅写入确认可用的 vhost 端口
  if [ "$FRPS_VHOST_HTTP" -gt 0 ]; then
    if [ "$FRPS_VHOST_HTTP" = "$FRPS_PORT" ]; then
      warn "警告：${FRPS_VHOST_HTTP} 与 FRP 端口冲突，已跳过 vhostHTTPPort，HTTP 回源不可用；请更换端口后重跑脚本"
      FRPS_VHOST_HTTP=0
    elif port_in_use "$FRPS_VHOST_HTTP"; then
      warn "警告：${FRPS_VHOST_HTTP} 被占用，已跳过 vhostHTTPPort，HTTP 回源不可用；请释放端口后重跑脚本"
      FRPS_VHOST_HTTP=0
    fi
  fi
  if [ "$FRPS_VHOST_HTTPS" -gt 0 ]; then
    if [ "$FRPS_VHOST_HTTPS" = "$FRPS_PORT" ]; then
      warn "警告：${FRPS_VHOST_HTTPS} 与 FRP 端口冲突，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请更换端口后重跑脚本"
      FRPS_VHOST_HTTPS=0
    elif [ "$FRPS_VHOST_HTTP" -gt 0 ] && [ "$FRPS_VHOST_HTTPS" = "$FRPS_VHOST_HTTP" ]; then
      warn "警告：${FRPS_VHOST_HTTPS} 与 vhostHTTPPort 冲突，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请更换端口后重跑脚本"
      FRPS_VHOST_HTTPS=0
    elif port_in_use "$FRPS_VHOST_HTTPS"; then
      warn "警告：${FRPS_VHOST_HTTPS} 被占用，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请释放端口后重跑脚本"
      FRPS_VHOST_HTTPS=0
    fi
  fi
fi

# ── frps 管理 API（仅托管模式）：127.0.0.1 随机端口 + 随机凭据 ──────────────
# 节点客户端用它读取当前已连上的 proxy 列表，心跳上报给面板更新隧道在线状态。
# 复用已有 frps 时：沿用 node.env 中已有凭据，或接受调用方通过
# CLOUDFRP_FRPS_ADMIN_PORT / CLOUDFRP_FRPS_ADMIN_USER / CLOUDFRP_FRPS_ADMIN_PASS 提供的凭据。
FRPS_ADMIN_PORT=$(env_file_get CLOUDFRP_FRPS_ADMIN_PORT)
FRPS_ADMIN_USER=$(env_file_get CLOUDFRP_FRPS_ADMIN_USER)
FRPS_ADMIN_PASS=$(env_file_get CLOUDFRP_FRPS_ADMIN_PASS)
[ -n "${CLOUDFRP_FRPS_ADMIN_PORT:-}" ] && FRPS_ADMIN_PORT="$CLOUDFRP_FRPS_ADMIN_PORT"
[ -n "${CLOUDFRP_FRPS_ADMIN_USER:-}" ] && FRPS_ADMIN_USER="$CLOUDFRP_FRPS_ADMIN_USER"
[ -n "${CLOUDFRP_FRPS_ADMIN_PASS:-}" ] && FRPS_ADMIN_PASS="$CLOUDFRP_FRPS_ADMIN_PASS"
case "$FRPS_ADMIN_PORT" in ''|*[!0-9]*) FRPS_ADMIN_PORT="" ;; esac
if [ -n "$FRPS_ADMIN_PORT" ] && { [ "$FRPS_ADMIN_PORT" -lt 1 ] || [ "$FRPS_ADMIN_PORT" -gt 65535 ]; }; then
  FRPS_ADMIN_PORT=""
fi
if [ "$MANAGE_FRPS" -eq 1 ]; then
  if [ -z "$FRPS_ADMIN_PORT" ]; then
    FRPS_ADMIN_PORT=""
    for cand in $(seq 7400 7599); do
      if command -v ss >/dev/null 2>&1; then
        ss -ltn 2>/dev/null | grep -q ":$cand " || { FRPS_ADMIN_PORT=$cand; break; }
      else
        FRPS_ADMIN_PORT=$cand
        break
      fi
    done
    [ -n "$FRPS_ADMIN_PORT" ] || FRPS_ADMIN_PORT=7400
  fi
  [ -n "$FRPS_ADMIN_USER" ] || FRPS_ADMIN_USER="cf$(( RANDOM % 9000 + 1000 ))"
  if [ -z "$FRPS_ADMIN_PASS" ]; then
    FRPS_ADMIN_PASS=$(head -c 96 /dev/urandom | tr -dc 'A-Fa-f0-9' | head -c 24)
    [ -n "$FRPS_ADMIN_PASS" ] || FRPS_ADMIN_PASS=$(date +%s%N | tail -c 25)
  fi
elif ! { [ -n "$FRPS_ADMIN_PORT" ] && [ -n "$FRPS_ADMIN_USER" ] && [ -n "$FRPS_ADMIN_PASS" ]; }; then
  FRPS_ADMIN_PORT=""
  FRPS_ADMIN_USER=""
  FRPS_ADMIN_PASS=""
  warn "复用已有 frps：未检测到管理 API 凭据（CLOUDFRP_FRPS_ADMIN_PORT/USER/PASS）"
  warn "  节点仍会上报心跳，但面板无法获取隧道在线状态与流量统计。"
  warn "  请在已有 frps 的配置里启用 webServer（127.0.0.1），并以环境变量形式提供上述三项后重跑本脚本，"
  warn "  或手动写入 ${ENV_FILE} 后重启 cloudfrp-node 服务。"
fi

# ── 定位 / 安装 frps（已有则复用；优先面板，其次镜像） ──────────────────────
is_elf() {
  [ -f "$1" ] || return 1
  [ "$(stat -c %s "$1" 2>/dev/null || echo 0)" -ge 5000000 ] || return 1
  [ "$(head -c 4 "$1" | od -An -tx1 | tr -d ' \n')" = "7f454c46" ]
}
is_gzip() {
  [ -f "$1" ] || return 1
  [ "$(stat -c %s "$1" 2>/dev/null || echo 0)" -ge 5000000 ] || return 1
  [ "$(head -c 2 "$1" | od -An -tx1 | tr -d ' \n')" = "1f8b" ]
}
sha256_of() {
  [ -f "$1" ] || return 1
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$1" | awk '{print $NF}'
  else
    return 1
  fi
}

# 解析实际使用的 frps 可执行文件路径：复用系统里已有的（如 /usr/bin/frps），
# 避免 unit 硬编码 /usr/local/bin/frps 与实际路径不一致。
FRPS_BIN=""
if [ "$MANAGE_FRPS" -eq 1 ]; then
  FRPS_BIN=$(command -v frps 2>/dev/null || true)
  if [ -z "$FRPS_BIN" ] && [ -x /usr/local/bin/frps ]; then
    FRPS_BIN=/usr/local/bin/frps
  fi
fi

if [ "$MANAGE_FRPS" -eq 1 ] && [ -z "$FRPS_BIN" ]; then
  FRPS_SHA256=""
  case "$(uname -m)" in
    x86_64|amd64)  FRP_ARCH=amd64; FRPS_SHA256="3231238ffc16588e8bbb035336885f5e88b2fa5972202d1f29af74bdd3cbba5f" ;;
    aarch64|arm64) FRP_ARCH=arm64; FRPS_SHA256="f8419e5460762de873301aa9fbe15f90364bb0ca89e841ad4ff291dc371b53d1" ;;
    armv7l|armv6l|armhf) FRP_ARCH=arm ;;
    i386|i686|x86) FRP_ARCH=386 ;;
    *) die "不支持的 CPU 架构：$(uname -m)。请手动安装 frps 到 /usr/local/bin/frps 后重跑。" ;;
  esac
  if [ -n "$FRPS_SHA256" ] && ! sha256_of /dev/null >/dev/null 2>&1; then
    die "缺少 sha256sum/shasum/openssl，无法校验 frps 二进制完整性；请安装 coreutils 后重试"
  fi
  FRP_FILE="frp_${FRP_VER}_linux_${FRP_ARCH}.tar.gz"
  GH_URL="https://github.com/fatedier/frp/releases/download/v${FRP_VER}/${FRP_FILE}"
  TMPD=$(mktemp -d)
  cleanup() { rm -rf "$TMPD"; }
  trap cleanup EXIT INT TERM
  DL_OK=0

  log "尝试从面板获取 frps (${FRP_ARCH}) ..."
  if curl "${BIN_CURL[@]}" -o "$TMPD/frps.bin" "${PANEL}/static/bin/frps-linux-${FRP_ARCH}" 2>/dev/null \
      && is_elf "$TMPD/frps.bin"; then
    if [ -n "$FRPS_SHA256" ]; then
      GOT_SHA=$(sha256_of "$TMPD/frps.bin" || true)
      if [ "$GOT_SHA" != "$FRPS_SHA256" ]; then
        die "面板提供的 frps 校验失败（期望 ${FRPS_SHA256}，实际 ${GOT_SHA:-空}），已停止安装。请联系面板管理员确认 app/static/bin/frps-linux-${FRP_ARCH}。"
      fi
    fi
    install -m 0755 "$TMPD/frps.bin" /usr/local/bin/frps
    touch "$INSTALL_MARKER" 2>/dev/null || true
    FRPS_BIN=/usr/local/bin/frps
    DL_OK=1
    log "frps 安装完成（来自面板，SHA256 校验通过）"
  else
    warn "面板未提供可用的 frps（或架构不匹配），改用镜像下载"
  fi

  if [ "$DL_OK" -eq 0 ]; then
    MIRRORS=(
      "https://ghfast.top/${GH_URL}"
      "https://ghproxy.net/${GH_URL}"
      "https://gh-proxy.com/${GH_URL}"
      "https://mirror.ghproxy.com/${GH_URL}"
      "${GH_URL}"
    )
    for url in "${MIRRORS[@]}"; do
      log "尝试下载：$url"
      rm -f "$TMPD/frp.tgz"
      if curl "${BIN_CURL[@]}" -o "$TMPD/frp.tgz" "$url" 2>/dev/null \
          && is_gzip "$TMPD/frp.tgz" \
          && tar tzf "$TMPD/frp.tgz" >/dev/null 2>&1; then
        tar xzf "$TMPD/frp.tgz" -C "$TMPD"
        FOUND=$(find "$TMPD" -type f -name frps | head -n1)
        if [ -n "$FOUND" ] && is_elf "$FOUND"; then
          if [ -n "$FRPS_SHA256" ]; then
            GOT_SHA=$(sha256_of "$FOUND" || true)
            if [ "$GOT_SHA" != "$FRPS_SHA256" ]; then
              warn "下载内容 SHA256 校验失败（期望 ${FRPS_SHA256}，实际 ${GOT_SHA:-空}），拒绝该下载源，继续尝试下一个镜像"
              rm -f "$FOUND"
              continue
            fi
          fi
          install -m 0755 "$FOUND" /usr/local/bin/frps
          touch "$INSTALL_MARKER" 2>/dev/null || true
          FRPS_BIN=/usr/local/bin/frps
          DL_OK=1
          log "frps 安装完成（来自镜像，SHA256 校验通过）"
          break
        fi
        warn "下载内容校验失败（可能被网关替换为 HTML），继续尝试下一个镜像"
      fi
    done
  fi

  if [ "$DL_OK" -ne 1 ]; then
    cat >&2 <<EOF_MANUAL

[✗] frps 下载失败（面板与镜像均不可达或校验不通过）。

手动解决方法：
  1. 在任意可上网的机器下载：
     https://github.com/fatedier/frp/releases/download/v${FRP_VER}/${FRP_FILE}
  2. 解压后取其中的 frps，上传到本机 /usr/local/bin/frps
  3. chmod +x /usr/local/bin/frps
  4. 重新运行本脚本（检测到 frps 后会跳过下载）

EOF_MANUAL
    exit 1
  fi
fi
if [ "$MANAGE_FRPS" -eq 1 ] && [ -z "$FRPS_BIN" ]; then
  FRPS_BIN=/usr/local/bin/frps
fi

# ── 写入客户端与配置（Token 只进 EnvironmentFile，不放到命令行） ─────────────
# ── 清理旧版本「自动开户」遗留：SSH 密码登录配置与 cfrp_* 登录账号 ─────────
if [ -f /etc/ssh/sshd_config.d/99-cloudfrp-password.conf ]; then
  rm -f /etc/ssh/sshd_config.d/99-cloudfrp-password.conf
  systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
  log "已撤销旧版本写入的 SSH 密码登录配置"
fi
if command -v getent >/dev/null 2>&1; then
  for old_user in $(getent passwd | awk -F: '$1 ~ /^cfrp_/ {print $1}'); do
    case "$old_user" in
      cfrp_*)
        usermod -L -s "$(command -v nologin 2>/dev/null || echo /bin/false)" "$old_user" >/dev/null 2>&1 || true
        passwd -l "$old_user" >/dev/null 2>&1 || true
        ;;
    esac
  done
fi

install -d -m 0755 /opt/cloudfrp "$ETC_DIR" "$STATE_DIR"
umask 077
cat > "$CLIENT_DST" <<'PYEOF_EMBED'
@@CLIENT_PY@@
PYEOF_EMBED
chmod 0755 "$CLIENT_DST"

cat > "$DPI_DST" <<'PYEOF_DPI'
@@DPI_PY@@
PYEOF_DPI
chmod 0755 "$DPI_DST"

cat > /opt/cloudfrp/bandwidth.sh <<'BANDWIDTH_SHEOF'
@@BANDWIDTH_SH@@
BANDWIDTH_SHEOF
chmod 0755 /opt/cloudfrp/bandwidth.sh

# 绑定地址：auto 时优先 IPv6（"::" 为双栈），失败后自动回退 IPv4
FRPS_BIND="0.0.0.0"
if [ "${IPV4_ONLY:-0}" != "1" ]; then
  if [ "$IPV6_MODE" = "on" ] || { [ "$IPV6_MODE" = "auto" ] && has_v6; }; then
    FRPS_BIND="::"
  fi
fi
FRPS_FALLBACK=0
if [ "$IPV6_MODE" = "auto" ] && [ "$FRPS_BIND" = "::" ]; then
  FRPS_FALLBACK=1
fi

# CVE-2026-139281：Linux 内核 IPv6 conntrack 重组漏洞（CVSS 9.1）
# 开启 IPv6 时提示，避免在未打补丁的内核上用有状态防火墙做隔离
if [ "$FRPS_BIND" = "::" ]; then
  KREL=$(uname -r)
  warn "已启用 IPv6。若内核未修复 CVE-2026-139281（IPv6 conntrack 防火墙绕过，CVSS 9.1），"
  warn "  IPv6 分片可能绕过 iptables/nftables 的有状态规则直达受限端口。当前内核：$KREL"
  warn "  建议：升级内核并重启（已修复版本 5.10.275 / 5.15.226 / 6.1.193 / 6.6.163 / 6.12.119 / 6.18.65 / 7.3.6），"
  warn "  或临时禁用 IPv6（sysctl -w net.ipv6.conf.all.disable_ipv6=1），或改用仅 IPv4 模式。"
fi

# ── 节点系统用户：仅用于出站限速，无密码、不可登录 ─────────────────────────
SYS_USER=""
SYS_SPEED='@@SPEED@@'
if [ "$MANAGE_FRPS" -eq 1 ] && [ "${SKIP_NODE_USER:-0}" != "1" ]; then
  # 用户名派生：先取节点名里的 ASCII，中文名会变空 → 退回用节点 IP，再兜底随机
  NAME_SLUG=$(printf '%s' "${NODE_NAME:-}" | tr -cd 'A-Za-z0-9' | cut -c1-12 | tr 'A-Z' 'a-z')
  if [ -z "$NAME_SLUG" ]; then
    NAME_SLUG=$(printf '%s' "${HOST:-}" | tr -cd 'A-Za-z0-9' | tail -c 13)
  fi
  [ -z "$NAME_SLUG" ] && NAME_SLUG=$(head -c 32 /dev/urandom | tr -dc 'a-z0-9' | head -c 6)
  SYS_USER="cfrp_${NAME_SLUG}"

  # 重装时复用上次的限速用户，避免每跑一次多一个 cfrp_* 账号
  PREV_SYS_USER=""
  if [ -f "$STATE_DIR/system-user.txt" ]; then
    PREV_SYS_USER=$(sed -n 's/^SYS_USER=//p' "$STATE_DIR/system-user.txt" 2>/dev/null | head -n1)
  fi
  if [ -z "$PREV_SYS_USER" ] && [ -f "$STATE_DIR/panel-account.txt" ]; then
    PREV_SYS_USER=$(sed -n 's/^系统用户：//p' "$STATE_DIR/panel-account.txt" 2>/dev/null | head -n1 | tr -d ' ')
  fi
  case "$PREV_SYS_USER" in cfrp_*) SYS_USER="$PREV_SYS_USER" ;; esac
  if id "$SYS_USER" >/dev/null 2>&1 && [ "$SYS_USER" != "$PREV_SYS_USER" ]; then
    SYS_USER="${SYS_USER}$(head -c 32 /dev/urandom | tr -dc 'a-z0-9' | head -c 4)"
  fi

  NOLOGIN=$(command -v nologin 2>/dev/null || echo /bin/false)
  USER_OK=0
  if id "$SYS_USER" >/dev/null 2>&1; then
    # 旧版本创建的账号可能带密码和 shell：立即锁定并改为不可登录
    usermod -L -s "$NOLOGIN" "$SYS_USER" >/dev/null 2>&1 || true
    passwd -l "$SYS_USER" >/dev/null 2>&1 || true
    USER_OK=1
  elif useradd -r -M -s "$NOLOGIN" "$SYS_USER" >/dev/null 2>&1        || useradd -M -s "$NOLOGIN" "$SYS_USER" >/dev/null 2>&1; then
    USER_OK=1
    log "已创建限速系统用户 ${SYS_USER}（无密码、不可登录）"
  fi

  if [ "$USER_OK" -eq 1 ]; then
    mkdir -p "$STATE_DIR"
    printf 'SYS_USER=%s\n' "$SYS_USER" > "$STATE_DIR/system-user.txt"
    chmod 600 "$STATE_DIR/system-user.txt" 2>/dev/null || true
    rm -f "$STATE_DIR/panel-account.txt"
    if [ -x /opt/cloudfrp/bandwidth.sh ]; then
      SYS_UID=$(id -u "$SYS_USER")
      /opt/cloudfrp/bandwidth.sh apply "$SYS_UID" "$SYS_SPEED" || warn "限速配置未生效（可稍后手动执行 bandwidth.sh）"
      mkdir -p /etc/cloudfrp
      printf 'BANDWIDTH_UID=%s\nBANDWIDTH_MBIT=%s\n' "$SYS_UID" "$SYS_SPEED" \
        > /etc/cloudfrp/bandwidth.conf
      chmod 600 /etc/cloudfrp/bandwidth.conf
      cat > /etc/systemd/system/cloudfrp-bandwidth.service <<'EOF_BW'
[Unit]
Description=绫音FRP node user bandwidth limit
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/opt/cloudfrp/bandwidth.sh reapply
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF_BW
      systemctl daemon-reload >/dev/null 2>&1 || true
      systemctl enable cloudfrp-bandwidth.service >/dev/null 2>&1 || true
    else
      warn "缺少 bandwidth.sh，跳过限速"
    fi
  else
    warn "限速系统用户创建失败，跳过"
    SYS_USER=""
  fi
fi

if [ "$MANAGE_FRPS" -eq 1 ]; then
  FRPS_VHOST_LINES=""
  if [ "$FRPS_VHOST_HTTP" -gt 0 ]; then
    FRPS_VHOST_LINES="${FRPS_VHOST_LINES}vhostHTTPPort = ${FRPS_VHOST_HTTP}
"
  fi
  if [ "$FRPS_VHOST_HTTPS" -gt 0 ]; then
    FRPS_VHOST_LINES="${FRPS_VHOST_LINES}vhostHTTPSPort = ${FRPS_VHOST_HTTPS}
"
  fi
  cat > "$FRPS_CONFIG" <<EOF_FRPS
# Managed-by: cloudfrp-installer
bindAddr = "${FRPS_BIND}"
bindPort = ${FRPS_PORT}
auth.token = "${FRPS_TOKEN}"
${FRPS_VHOST_LINES}webServer.addr = "127.0.0.1"
webServer.port = ${FRPS_ADMIN_PORT}
webServer.user = "${FRPS_ADMIN_USER}"
webServer.password = "${FRPS_ADMIN_PASS}"
transport.maxPoolCount = 1000
transport.tcpMux = true
log.level = "info"
log.maxDays = 3
EOF_FRPS
  FRPS_USER_LINE=""
  FRPS_CAP_LINE=""
  if [ -n "${SYS_USER:-}" ] && chown root:"$(id -gn "$SYS_USER")" "$FRPS_CONFIG" 2>/dev/null; then
    chmod 0640 "$FRPS_CONFIG"
    FRPS_USER_LINE="User=${SYS_USER}"
    # 以后若把 vhost 80/443 放到 frps 上，也允许非 root 绑定低端口
    FRPS_CAP_LINE="AmbientCapabilities=CAP_NET_BIND_SERVICE"
  else
    chmod 0600 "$FRPS_CONFIG"
  fi
fi

{
  printf 'CLOUDFRP_PANEL="%s"\n' "$PANEL"
  printf 'CLOUDFRP_HOST="%s"\n' "$HOST"
  printf 'CLOUDFRP_PORT="%s"\n' "$FRPS_PORT"
  printf 'CLOUDFRP_NAME="%s"\n' "$NODE_NAME"
  printf 'CLOUDFRP_TOKEN="%s"\n' "$FRPS_TOKEN"
  printf 'CLOUDFRP_INTERVAL="10"\n'
  printf 'CLOUDFRP_VHOST_HTTP_PORT="%s"\n' "$FRPS_VHOST_HTTP"
  printf 'CLOUDFRP_VHOST_HTTPS_PORT="%s"\n' "$FRPS_VHOST_HTTPS"
  printf 'CLOUDFRP_REGION="%s"\n' "$NODE_REGION"
  printf 'CLOUDFRP_BANDWIDTH_MBPS="%s"\n' "$BANDWIDTH_MBPS"
  printf 'CLOUDFRP_ADMIN_PORT="%s"\n' "$ADMIN_PORT"
  printf 'CLOUDFRP_ALLOWED_PORTS="%s"\n' "$ALLOWED_PORTS"
  printf 'CLOUDFRP_EXPIRES_AT="%s"\n' "$EXPIRES_AT"
  printf 'CLOUDFRP_IS_OVERSEAS="%s"\n' "$IS_OVERSEAS"
  # frps 始终由独立 systemd 服务托管（或复用系统已有 frps），客户端只负责心跳
  printf 'CLOUDFRP_MANAGE_FRPS="0"\n'
  printf 'CLOUDFRP_STATE_DIR="%s"\n' "$STATE_DIR"
  if [ "$MANAGE_FRPS" -eq 1 ]; then
    printf 'CLOUDFRP_CONFIG="%s"\n' "$FRPS_CONFIG"
  fi
  if [ -n "$FRPS_ADMIN_PORT" ] && [ -n "$FRPS_ADMIN_USER" ] && [ -n "$FRPS_ADMIN_PASS" ]; then
    printf 'CLOUDFRP_FRPS_ADMIN_PORT="%s"\n' "$FRPS_ADMIN_PORT"
    printf 'CLOUDFRP_FRPS_ADMIN_USER="%s"\n' "$FRPS_ADMIN_USER"
    printf 'CLOUDFRP_FRPS_ADMIN_PASS="%s"\n' "$FRPS_ADMIN_PASS"
  fi
  if [ "$INSECURE" -eq 1 ]; then
    printf 'CLOUDFRP_INSECURE="1"\n'
  fi
} > "$ENV_FILE"
chmod 0600 "$ENV_FILE"

# ── systemd：frps（仅托管时）与节点客户端 ────────────────────────────────────
FRPS_AFTER=""
if [ "$MANAGE_FRPS" -eq 1 ]; then
  FRPS_AFTER=" frps.service"
  cat > "$FRPS_SERVICE" <<EOF_FRPS_SVC
# Managed-by: cloudfrp-installer
[Unit]
Description=绫音FRP donated node frps
After=network-online.target
Wants=network-online.target
ConditionPathExists=${FRPS_CONFIG}

[Service]
Type=simple
${FRPS_USER_LINE}
${FRPS_CAP_LINE}
WorkingDirectory=${ETC_DIR}
ExecStart=${FRPS_BIN} -c ${FRPS_CONFIG}
Restart=always
RestartSec=5
LimitNOFILE=1048576
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF_FRPS_SVC
fi

cat > "$NODE_SERVICE" <<EOF_NODE_SVC
# Managed-by: cloudfrp-installer
[Unit]
Description=绫音FRP donated node client
After=network-online.target${FRPS_AFTER}
Wants=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=30

[Service]
Type=simple
User=root
WorkingDirectory=/opt/cloudfrp
EnvironmentFile=${ENV_FILE}
ExecStart=/usr/bin/env python3 -u ${CLIENT_DST} --foreground
Restart=always
RestartSec=10
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=-${STATE_DIR} -/etc/ufw -/etc/firewalld -/run
StateDirectory=cloudfrp
StateDirectoryMode=0700
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF_NODE_SVC

if [ "$SYSTEMD" -eq 1 ]; then
  systemctl daemon-reload
  if [ "$MANAGE_FRPS" -eq 1 ]; then
    systemctl enable frps.service >/dev/null 2>&1 || true
    systemctl restart frps.service
    if [ "$FRPS_FALLBACK" -eq 1 ]; then
      sleep 2
      if ! systemctl is-active --quiet frps.service; then
        warn "IPv6 绑定失败，自动回退 IPv4（bindAddr = 0.0.0.0）"
        sed -i 's/^bindAddr = .*/bindAddr = "0.0.0.0"/' "$FRPS_CONFIG"
        systemctl restart frps.service
        # 回退 IPv4 后重新探测 IPv4 地址，避免继续上报已失效的 IPv6 地址
        NEW_HOST=$(curl -4 -fsS --max-time 8 https://api.ipify.org 2>/dev/null \
            || curl -4 -fsS --max-time 8 https://ifconfig.me/ip 2>/dev/null \
            || hostname -I 2>/dev/null | awk '{print $1}')
        if [ -n "${NEW_HOST:-}" ] && [ "$NEW_HOST" != "$HOST" ]; then
          log "IPv4 回退：更新节点地址 ${HOST} -> ${NEW_HOST}"
          HOST="$NEW_HOST"
          sed -i "s|^CLOUDFRP_HOST=.*|CLOUDFRP_HOST=\"${HOST}\"|" "$ENV_FILE"
        elif [ -z "${NEW_HOST:-}" ]; then
          warn "IPv4 回退后未能探测到 IPv4 地址，节点地址仍为 ${HOST}，请在面板确认节点地址"
        fi
      fi
    fi
  fi
  systemctl enable cloudfrp-node.service >/dev/null 2>&1 || true
else
  log "未检测到 systemd，改用后台进程 + cron 开机自启"
  cat > "$RUN_WRAPPER" <<EOF_RUN
#!/bin/sh
set -a
. "$ENV_FILE"
set +a
exec "$PYBIN" "$CLIENT_DST" --daemon
EOF_RUN
  chmod 0700 "$RUN_WRAPPER"
  if command -v crontab >/dev/null 2>&1; then
    { crontab -l 2>/dev/null | grep -v 'cloudfrp-node' || true
      echo "@reboot $RUN_WRAPPER >/dev/null 2>&1"
    } | crontab - 2>/dev/null || warn "写入 cron 自启失败，请在重启后手动运行 $RUN_WRAPPER"
  else
    warn "未检测到 crontab；重启服务器后需手动运行：$RUN_WRAPPER"
  fi
fi

# ── 首次注册验证（打印 Node ID，方便用户确认） ───────────────────────────────
log "验证面板注册..."
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
if "$PYBIN" "$CLIENT_DST" --once; then
  log "面板注册验证通过"
else
  warn "首次注册未成功，cloudfrp-node 服务会自动重试（journalctl -u cloudfrp-node -f）"
fi

if [ "$SYSTEMD" -eq 1 ]; then
  systemctl restart cloudfrp-node.service
else
  "$PYBIN" "$CLIENT_DST" --stop >/dev/null 2>&1 || true
  nohup "$RUN_WRAPPER" >/dev/null 2>&1 &
  sleep 1
  "$PYBIN" "$CLIENT_DST" --status || true
fi

# ── 流量检测（被动、仅元数据；仅 Linux） ────────────────────────────────────
if [ "$SYSTEMD" -eq 1 ] && [ -s "$DPI_DST" ]; then
  cat > "$DPI_SERVICE" <<EOF_DPI_SVC
[Unit]
Description=CloudFRP node traffic inspector (metadata only)
After=network-online.target cloudfrp-node.service
Wants=network-online.target

[Service]
Type=simple
ExecStart=${PYBIN} -u ${DPI_DST} --state-dir ${STATE_DIR}
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF_DPI_SVC
  systemctl daemon-reload >/dev/null 2>&1 || true
  systemctl enable cloudfrp-dpi.service >/dev/null 2>&1 || true
  systemctl restart cloudfrp-dpi.service >/dev/null 2>&1 || true
  log "流量检测已启动（被动元数据，命中后上报面板）"
fi

# ── 防火墙提示（ufw / firewalld，不存在则静默跳过） ──────────────────────────
if [ "$MANAGE_FRPS" -eq 1 ]; then
  FW_TCP_PORTS=("$FRPS_PORT")
  add_fw_port() {
    local p="$1" existing
    [ "$p" -gt 0 ] || return 0
    for existing in "${FW_TCP_PORTS[@]}"; do
      [ "$existing" = "$p" ] && return 0
    done
    FW_TCP_PORTS+=("$p")
  }
  add_fw_port "$FRPS_VHOST_HTTP"
  add_fw_port "$FRPS_VHOST_HTTPS"
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -qi "Status: active"; then
    for p in "${FW_TCP_PORTS[@]}"; do
      ufw allow "${p}/tcp" >/dev/null 2>&1 || true
    done
    log "已在 ufw 放行 ${FW_TCP_PORTS[*]}/tcp"
  fi
  if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
    for p in "${FW_TCP_PORTS[@]}"; do
      firewall-cmd --permanent --add-port="${p}/tcp" >/dev/null 2>&1 || true
    done
    firewall-cmd --reload >/dev/null 2>&1 || true
    log "已在 firewalld 放行 ${FW_TCP_PORTS[*]}/tcp"
  fi
fi

# ── 完成信息（不输出任何账号或密码） ─────────────────────────────────────
echo
echo "================ 节点信息 ================"
echo "面板地址：$PANEL"
echo "节点名称：$NODE_NAME"
echo "节点地址：${HOST:-自动}:$FRPS_PORT"
echo "服务用户：${SYS_USER:--}（无密码、不可登录，仅用于限速）"
echo "=========================================="
echo
sleep 2
log "完成！当前状态："
if [ "$SYSTEMD" -eq 1 ]; then
  systemctl --no-pager --lines=3 status cloudfrp-node.service || true
  if [ "$MANAGE_FRPS" -eq 1 ]; then
    systemctl --no-pager --lines=3 status frps.service || true
  fi
else
  "$PYBIN" "$CLIENT_DST" --status || true
  if command -v pgrep >/dev/null 2>&1; then pgrep -a frps || true; fi
fi
if [ -f "$STATE_DIR/node.id" ]; then
  log "Node ID: $(cat "$STATE_DIR/node.id")（管理员审核通过后即可被用户选用）"
fi
echo
if [ "$SYSTEMD" -eq 1 ]; then
  echo "日志：journalctl -u cloudfrp-node -f"
else
  echo "日志：tail -f $STATE_DIR/cloudfrp-node.log"
fi
echo "卸载：sudo bash $0 --uninstall"
