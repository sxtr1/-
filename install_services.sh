#!/usr/bin/env bash
# Install systemd services on main PC (hub + telegram bot)
set -euo pipefail
cd "$(dirname "$0")"

mkdir -p ~/.config/systemd/user

cat > ~/.config/systemd/user/rf-apartment-hub.service << EOF
[Unit]
Description=RF Apartment Hub (Cian + Avito ingest)
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/python -m bot.hub_main
Restart=always
RestartSec=20

[Install]
WantedBy=default.target
EOF

cat > ~/.config/systemd/user/rf-apartment-bot.service << EOF
[Unit]
Description=RF Apartment Telegram Bot
After=network-online.target rf-apartment-hub.service
Wants=rf-apartment-hub.service

[Service]
Type=simple
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/python -m bot.main
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
EOF

loginctl enable-linger "$USER" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable rf-apartment-hub.service rf-apartment-bot.service
systemctl --user restart rf-apartment-hub.service rf-apartment-bot.service

echo "==> Hub status"
systemctl --user status rf-apartment-hub.service --no-pager | head -10
echo "==> Bot status"
systemctl --user status rf-apartment-bot.service --no-pager | head -10
