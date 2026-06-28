#!/usr/bin/env bash
# Deploy Avito agent to a secondary machine (no VPN) via Tailscale SSH
set -euo pipefail

HOME_HOST="${HOME_HOST:-user@your-home-server}"
HUB_IP="${HUB_IP:-your-hub-tailscale-ip}"
REMOTE_DIR="${REMOTE_DIR:-~/rf-apartment-bot}"
HUB_SECRET="${HUB_SECRET:-change-me}"

echo "==> Deploy to ${HOME_HOST}:${REMOTE_DIR}"

ssh -o StrictHostKeyChecking=accept-new "${HOME_HOST}" "mkdir -p ${REMOTE_DIR}/data/profiles/avito"

rsync -avz --delete \
  --exclude '.venv' \
  --exclude 'data/profiles/cian' \
  --exclude 'data/apartments.db' \
  --exclude '__pycache__' \
  /home/vitamind/rf-apartment-bot/ \
  "${HOME_HOST}:${REMOTE_DIR}/"

ssh "${HOME_HOST}" bash -s <<EOF
set -euo pipefail
cd ${REMOTE_DIR}
python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
.venv/bin/playwright install chromium

cat > .env <<ENVEOF
RUN_MODE=avito_agent
HUB_URL=http://${HUB_IP}:8787
HUB_SECRET=${HUB_SECRET}
CHECK_INTERVAL_MINUTES=10
MAX_PAGES_PER_SOURCE=54
ENRICH_DETAILS=1
WIDE_SCAN=1
MAX_ENRICH_PER_SOURCE=100
ENVEOF

chmod +x run_agent.sh login.sh
echo "Deploy OK"
EOF

echo "==> Starting Avito agent on home server..."
ssh "${HOME_HOST}" "cd ${REMOTE_DIR} && nohup ./run_agent.sh > data/agent.log 2>&1 &"

echo "Done. Hub URL: http://${HUB_IP}:8787"
