#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
chmod +x scripts/outline-disconnect.sh

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/rf-outline-disconnect.service << EOF
[Unit]
Description=Disconnect Outline full-tunnel when active

[Service]
Type=oneshot
ExecStart=$PWD/scripts/outline-disconnect.sh
EOF

cat > ~/.config/systemd/user/rf-outline-disconnect.timer << 'EOF'
[Unit]
Description=Neutralize Outline VPN every 20 seconds

[Timer]
OnBootSec=15
OnUnitActiveSec=20
AccuracySec=1

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now rf-outline-disconnect.timer
echo "Outline disconnect timer enabled."
