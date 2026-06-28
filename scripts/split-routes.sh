#!/usr/bin/env bash
# Split tunnel: Outline VPN ON for Telegram, but Cursor + Tailscale + LAN bypass VPN.
set -euo pipefail

LAN_DEV="${LAN_DEV:-enp10s0}"
LAN_GW="${LAN_GW:-$(ip route show dev "$LAN_DEV" 2>/dev/null | awk '/^default /{print $3; exit}')}"
METRIC="${METRIC:-50}"

if [[ -z "${LAN_GW:-}" ]]; then
  LAN_GW=$(ip route | awk '/default via/ && $0 !~ /outline/ {print $3; exit}')
fi

outline_up=0
for tun in outline-tun1 outline-tun0; do
  if ip link show "$tun" &>/dev/null && ip link show "$tun" | grep -q "state UNKNOWN\|state UP"; then
    if ip route show default 2>/dev/null | grep -q "dev $tun"; then
      outline_up=1
      break
    fi
  fi
done

if [[ "$outline_up" != "1" ]]; then
  exit 0
fi

add_host_routes() {
  local host="$1"
  local ip
  while read -r ip; do
    [[ -n "$ip" ]] || continue
    [[ "$ip" == *:* ]] && continue
    ip route replace "$ip/32" via "$LAN_GW" dev "$LAN_DEV" metric "$METRIC" 2>/dev/null \
      || ip route add "$ip/32" via "$LAN_GW" dev "$LAN_DEV" metric "$METRIC" 2>/dev/null \
      || true
  done < <(getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' | sort -u)
}

# Local network + Tailscale
ip route replace 192.168.0.0/24 dev "$LAN_DEV" metric "$METRIC" 2>/dev/null || true
ip route replace 100.64.0.0/10 dev tailscale0 metric "$METRIC" 2>/dev/null || true
ip route replace 100.96.0.0/11 dev tailscale0 metric "$METRIC" 2>/dev/null || true

# Cursor / IDE (direct, not through VPN)
for host in \
  api2.cursor.sh api3.cursor.sh cursor.sh cursor.com \
  marketplace.cursorapi.com repo42.cursor.sh \
  api.cursor.sh api4.cursor.sh; do
  add_host_routes "$host"
done

# Home server via Tailscale (optional, set HOME_SERVER_IP in env)
if [[ -n "${HOME_SERVER_IP:-}" ]]; then
  ip route replace "${HOME_SERVER_IP}/32" dev tailscale0 metric "$METRIC" 2>/dev/null || true
fi

logger -t rf-split-routes "Split routes applied (Outline ON, Cursor/Tailscale bypass LAN)"
