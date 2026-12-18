#!/usr/bin/env bash
# Start the offline stack on Linux (server or workstation).
#   ./scripts/start-linux.sh            # core stack
#   ./scripts/start-linux.sh usb        # + USB bridge with /dev/bus/usb passthrough
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  cp .env.example .env
  echo ">> created .env from .env.example"
fi

if grep -q '^ADMIN_TOKEN=CHANGE_ME' .env; then
  TOKEN=$(openssl rand -hex 32)
  sed -i "s|^ADMIN_TOKEN=.*|ADMIN_TOKEN=$TOKEN|" .env
  echo ">> generated a random ADMIN_TOKEN in .env"
fi

if [ "${1:-}" = "usb" ]; then
  docker compose -f docker-compose.yml -f docker-compose.linux-usb.yml --profile usb-bridge up --build -d
else
  docker compose up --build -d
fi

docker compose ps
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "Platform is up."
echo "  Open:  https://${IP:-<server-ip>}/"
echo "  Trust the LAN certificate once:  http://${IP:-<server-ip>}/ca/root.crt"
