#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

SPLIT="$PWD/scripts/split-routes.sh"
chmod +x "$SPLIT"

sudo -A tee /etc/sudoers.d/rf-split-routes >/dev/null <<EOF
vitamind ALL=(root) NOPASSWD: $SPLIT
EOF
sudo -A chmod 440 /etc/sudoers.d/rf-split-routes

# Remove old guards that broke VPN
systemctl --user disable --now rf-outline-disconnect.timer rf-route-guard.timer 2>/dev/null || true

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/rf-split-routes.service << EOF
[Unit]
Description=Split tunnel: Cursor/Tailscale bypass Outline VPN

[Service]
Type=oneshot
ExecStart=/usr/bin/sudo $SPLIT
EOF

cat > ~/.config/systemd/user/rf-split-routes.timer << 'EOF'
[Unit]
Description=Apply split routes while Outline VPN is active

[Timer]
OnBootSec=15
OnUnitActiveSec=10
AccuracySec=1

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now rf-split-routes.timer
sudo -A "$SPLIT" || true

systemctl --user restart rf-apartment-bot

echo "Split-tunnel installed. Outline VPN stays ON."
echo "Cursor + Tailscale go direct. Telegram goes via VPN."
