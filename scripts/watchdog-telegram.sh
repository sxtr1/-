#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source .env 2>/dev/null || true

probe() {
  local proxy="$1"
  if [[ -n "$proxy" ]]; then
    curl -sS --max-time 12 --proxy "$proxy" "https://api.telegram.org/bot${BOT_TOKEN}/getMe" | grep -q '"ok":true'
  else
    curl -sS --max-time 12 "https://api.telegram.org/bot${BOT_TOKEN}/getMe" | grep -q '"ok":true'
  fi
}

if probe "${TELEGRAM_PROXY:-}" || probe "" || probe "socks5h://127.0.0.1:1080"; then
  exit 0
fi

logger -t rf-bot-watchdog "Telegram down, restarting bot + proxy"
systemctl --user restart rf-telegram-proxy rf-apartment-bot
