#!/usr/bin/env bash
set -euo pipefail
# ss-local fallback when Outline VPN is OFF. When VPN is ON, bot uses direct API.
exec ss-local -c /home/vitamind/rf-apartment-bot/config/ss-local.json -u
