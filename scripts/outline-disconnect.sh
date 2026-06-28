#!/usr/bin/env bash
# Auto-disconnect Outline full-tunnel VPN.
# Telegram bot uses ss-local on LAN — Outline Connect breaks Cursor and double-tunnels SS.
set -euo pipefail

if ! ip link show outline-tun1 &>/dev/null 2>&1; then
  exit 0
fi

if ! ip route show default 2>/dev/null | grep -q outline; then
  exit 0
fi

logger -t rf-outline-guard "Outline hijacked default route — requesting disconnect"

# Outline client DBus (if available)
if command -v dbus-send >/dev/null; then
  dbus-send --session --type=method_call --dest=org.outline.client \
    /org/outline/client org.outline.client.CloseVPN 2>/dev/null || true
fi

# Fallback: ask route guard (needs one-time sudo install)
GUARD="/home/vitamind/rf-apartment-bot/scripts/guard-routes.sh"
if [[ -x "$GUARD" ]] && sudo -n "$GUARD" 2>/dev/null; then
  exit 0
fi

logger -t rf-outline-guard "Run once: cd ~/rf-apartment-bot && sudo ./install_route_guard.sh"
