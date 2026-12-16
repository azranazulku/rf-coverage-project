#!/usr/bin/env bash
# Pull the latest code from GitHub and restart the services.
#     bash deploy/update.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
git pull --ff-only
sudo systemctl restart rf-web rf-collector
echo "Updated to $(git log -1 --format='%h %s')"
