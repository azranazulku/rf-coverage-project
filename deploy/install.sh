#!/usr/bin/env bash
# One-time setup on the Raspberry Pi. Run from the project folder:
#     bash deploy/install.sh
# Safe to run again (keeps an existing .env and its PIN).
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USER_NAME="$(id -un)"

if [[ "$USER_NAME" == "root" ]]; then
  echo "Run this as your normal user (it calls sudo itself), not as root." >&2
  exit 1
fi

echo "==> Installing system packages"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-flask python3-serial python3-sklearn python3-numpy \
  python3-waitress iw wireless-tools git

echo "==> Preparing data folder and .env"
mkdir -p "$PROJECT_DIR/data"
if [[ ! -f "$PROJECT_DIR/.env" ]]; then
  cp "$PROJECT_DIR/.env.example" "$PROJECT_DIR/.env"
  PIN="$(python3 -c "import secrets; a='abcdefghjkmnpqrstuvwxyz23456789'; print(''.join(secrets.choice(a) for _ in range(8)))")"
  sed -i "s/^RF_CONTROL_TOKEN=.*/RF_CONTROL_TOKEN=$PIN/" "$PROJECT_DIR/.env"
  echo "    created .env with a new control PIN"
fi
chmod 600 "$PROJECT_DIR/.env"

echo "==> Making sure $USER_NAME can read the GPS serial port"
sudo usermod -aG dialout "$USER_NAME"

echo "==> Installing systemd services"
for unit in rf-web rf-collector; do
  sed -e "s|@USER@|$USER_NAME|g" -e "s|@PROJECT_DIR@|$PROJECT_DIR|g" \
    "$PROJECT_DIR/deploy/$unit.service" | sudo tee "/etc/systemd/system/$unit.service" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now rf-web rf-collector
sudo systemctl restart rf-web rf-collector

PIN="$(grep '^RF_CONTROL_TOKEN=' "$PROJECT_DIR/.env" | cut -d= -f2-)"
echo
echo "Done. Both services start automatically at boot."
echo "  Dashboard : http://$(hostname).local:5000"
echo "  Phone app : http://$(hostname).local:5000/control"
echo "  Control PIN: $PIN   (stored in $PROJECT_DIR/.env)"
echo
echo "Logs: journalctl -u rf-collector -f    |    journalctl -u rf-web -f"
