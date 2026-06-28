#!/usr/bin/env bash
# Keep normal internet via LAN. Outline full-tunnel must NOT hijack default route.
# Telegram bot uses local ss-local on 127.0.0.1:1080 instead.
set -euo pipefail

LAN_DEV="${LAN_DEV:-enp10s0}"
GATEWAY="${GATEWAY:-$(ip route show dev "$LAN_DEV" | awk '/^default /{print $3; exit}')}"

if [[ -z "${GATEWAY:-}" ]]; then
  GATEWAY=$(ip route | awk '/default via/ && $0 !~ /outline/ {print $3; exit}')
fi

if [[ -z "${GATEWAY:-}" ]]; then
  exit 0
fi

changed=0
for tun in outline-tun0 outline-tun1; do
  if ! ip link show "$tun" &>/dev/null; then
    continue
  fi
  while ip route show default 2>/dev/null | grep -q "dev $tun"; do
    ip route del default dev "$tun" 2>/dev/null || break
    changed=1
  done
done

current_gw=$(ip route show default dev "$LAN_DEV" 2>/dev/null | awk '/^default /{print $3; exit}')
if [[ "$current_gw" != "$GATEWAY" ]] || ! ip route show default dev "$LAN_DEV" &>/dev/null; then
  ip route replace default via "$GATEWAY" dev "$LAN_DEV" metric 100
  changed=1
fi

# Tailscale must stay reachable
if command -v tailscale >/dev/null && tailscale status >/dev/null 2>&1; then
  :
fi

if [[ "$changed" == "1" ]]; then
  logger -t rf-route-guard "Restored default route via $GATEWAY dev $LAN_DEV (Outline bypass)"
fi
