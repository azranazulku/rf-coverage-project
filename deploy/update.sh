#!/usr/bin/env bash
# Pull the latest code from GitHub, refresh the systemd units and restart the services.
#     bash deploy/update.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
git pull --ff-only
bash deploy/install-units.sh
sudo systemctl restart rf-web rf-collector
echo "Updated to $(git log -1 --format='%h %s')"
