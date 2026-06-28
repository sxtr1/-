#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

chmod +x scripts/watchdog-telegram.sh

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/rf-bot-watchdog.service << EOF
[Unit]
Description=Restart Telegram bot if proxy fails

[Service]
Type=oneshot
ExecStart=$PWD/scripts/watchdog-telegram.sh
EOF

cat > ~/.config/systemd/user/rf-bot-watchdog.timer << 'EOF'
[Unit]
Description=Check Telegram bot health every minute

[Timer]
OnBootSec=30
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now rf-bot-watchdog.timer
systemctl --user restart rf-telegram-proxy rf-apartment-bot

sleep 3
journalctl --user -u rf-telegram-proxy -n 3 --no-pager
journalctl --user -u rf-apartment-bot -n 5 --no-pager

TOKEN=$(grep BOT_TOKEN .env | cut -d= -f2)
curl -sS --max-time 15 --proxy socks5h://127.0.0.1:1080 "https://api.telegram.org/bot${TOKEN}/getMe" | head -c 120
echo
