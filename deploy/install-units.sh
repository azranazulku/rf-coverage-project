#!/usr/bin/env bash
# Render the systemd unit templates for this user and folder, and reload systemd.
# Called by install.sh and update.sh.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER_NAME="$(id -un)"

for unit in rf-web rf-collector; do
  sed -e "s|@USER@|$USER_NAME|g" -e "s|@PROJECT_DIR@|$PROJECT_DIR|g" \
    "$PROJECT_DIR/deploy/$unit.service" | sudo tee "/etc/systemd/system/$unit.service" >/dev/null
done
sudo systemctl daemon-reload
