#!/usr/bin/env bash
# Install route guard: Outline can connect but won't steal default route.
set -euo pipefail
cd "$(dirname "$0")"

GUARD="$PWD/scripts/guard-routes.sh"
chmod +x "$GUARD"

sudo -A tee /etc/sudoers.d/rf-route-guard >/dev/null <<EOF
vitamind ALL=(root) NOPASSWD: $GUARD
EOF
sudo -A chmod 440 /etc/sudoers.d/rf-route-guard

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/rf-route-guard.service << EOF
[Unit]
Description=Block Outline from hijacking default route

[Service]
Type=oneshot
ExecStart=/usr/bin/sudo $GUARD
EOF

cat > ~/.config/systemd/user/rf-route-guard.timer << 'EOF'
[Unit]
Description=Run route guard every 15 seconds

[Timer]
OnBootSec=10
OnUnitActiveSec=15
AccuracySec=1

[Install]
WantedBy=timers.target
EOF

loginctl enable-linger "$USER" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now rf-route-guard.timer

WATCHDOG="$PWD/scripts/watchdog-telegram.sh"
chmod +x "$WATCHDOG"
cat > ~/.config/systemd/user/rf-bot-watchdog.service << EOF2
[Unit]
Description=Restart Telegram bot if proxy fails

[Service]
Type=oneshot
ExecStart=$WATCHDOG
EOF2

cat > ~/.config/systemd/user/rf-bot-watchdog.timer << 'EOF3'
[Unit]
Description=Check Telegram bot health every minute

[Timer]
OnBootSec=30
OnUnitActiveSec=60
AccuracySec=5

[Install]
WantedBy=timers.target
EOF3

systemctl --user daemon-reload
systemctl --user enable --now rf-bot-watchdog.timer

# Apply immediately
sudo -A "$GUARD"

# Restart bot stack after fix
systemctl --user restart rf-telegram-proxy rf-apartment-bot 2>/dev/null || true

echo "Route guard installed. Outline full-tunnel will be neutralized every 15s."
echo "Use ss-local (127.0.0.1:1080) for Telegram — NOT Outline Connect button."
