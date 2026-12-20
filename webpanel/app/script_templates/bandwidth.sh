#!/usr/bin/env bash
# 绫音FRP 节点按用户限速（egress，基于 UID 标记 + tc HTB）
# 用法：bandwidth.sh apply <uid> <速率Mbit>   |   bandwidth.sh clear
set -uo pipefail

ACTION="${1:-apply}"

iface() {
  ip route show default 2>/dev/null | awk '{print $5; exit}'
}

clear_rules() {
  local dev; dev=$(iface)
  [ -n "$dev" ] || return 0
  tc qdisc del dev "$dev" root >/dev/null 2>&1 || true
}

apply_rules() {
  local uid="$1" mbit="$2"
  command -v tc >/dev/null 2>&1 || { echo "未安装 tc，跳过限速配置"; return 1; }
  command -v iptables >/dev/null 2>&1 || { echo "未安装 iptables，跳过限速配置"; return 1; }
  local dev; dev=$(iface)
  [ -n "$dev" ] || { echo "找不到默认出口网卡，跳过限速配置"; return 1; }

  # 清理旧规则（幂等）
  tc qdisc del dev "$dev" root >/dev/null 2>&1 || true
  iptables -t mangle -D OUTPUT -m owner --uid-owner "$uid" -j MARK --set-mark 20 >/dev/null 2>&1 || true
  ip6tables -t mangle -D OUTPUT -m owner --uid-owner "$uid" -j MARK --set-mark 20 >/dev/null 2>&1 || true

  tc qdisc add dev "$dev" root handle 1: htb default 30 || return 1
  tc class add dev "$dev" parent 1: classid 1:1 htb rate 1000mbit ceil 1000mbit quantum 15000 || return 1
  tc class add dev "$dev" parent 1:1 classid 1:20 htb rate "${mbit}mbit" ceil "${mbit}mbit" quantum 15000 || return 1
  tc class add dev "$dev" parent 1:1 classid 1:30 htb rate 1000mbit ceil 1000mbit quantum 15000 || return 1
  iptables -t mangle -A OUTPUT -m owner --uid-owner "$uid" -j MARK --set-mark 20 || return 1
  tc filter add dev "$dev" parent 1:0 protocol ip handle 20 fw flowid 1:20 || return 1
  # IPv6 出站同样打标限速（系统未启用 IPv6 时跳过）
  if command -v ip6tables >/dev/null 2>&1 && [ -d /proc/net/if_inet6 ]; then
    ip6tables -t mangle -A OUTPUT -m owner --uid-owner "$uid" -j MARK --set-mark 20 >/dev/null 2>&1 || true
    tc filter add dev "$dev" parent 1:0 protocol ipv6 handle 20 fw flowid 1:20 >/dev/null 2>&1 || true
  fi
  echo "已对 uid=${uid} 启用 ${mbit}Mbit/s 出站限速（网卡 ${dev}）"
  return 0
}

case "$ACTION" in
  apply)
    UID_ARG="${2:-}"; MBIT="${3:-}"
    [ -n "$UID_ARG" ] && [ -n "$MBIT" ] || { echo "用法：bandwidth.sh apply <uid> <Mbit>"; exit 2; }
    apply_rules "$UID_ARG" "$MBIT"
    ;;
  reapply)
    CONF=/etc/cloudfrp/bandwidth.conf
    [ -f "$CONF" ] || exit 0
    # shellcheck disable=SC1090
    . "$CONF"
    [ -n "${BANDWIDTH_UID:-}" ] && [ -n "${BANDWIDTH_MBIT:-}" ] || exit 0
    apply_rules "$BANDWIDTH_UID" "$BANDWIDTH_MBIT"
    ;;
  clear)
    clear_rules
    echo "已清除限速规则"
    ;;
  *)
    echo "用法：bandwidth.sh apply <uid> <Mbit> | reapply | clear"
    exit 2
    ;;
esac
