#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
chmod 600 config/ss-local.json 2>/dev/null || true

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/rf-telegram-proxy.service << EOF
[Unit]
Description=Local SOCKS proxy for Telegram (Shadowsocks)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=$PWD/run_ss_local.sh
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF

loginctl enable-linger "$USER" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now rf-telegram-proxy.service
sleep 2
systemctl --user status rf-telegram-proxy.service --no-pager | head -10

TOKEN=$(grep BOT_TOKEN .env | cut -d= -f2)
curl -sS --max-time 15 --proxy socks5h://127.0.0.1:1080 "https://api.telegram.org/bot${TOKEN}/getMe"
