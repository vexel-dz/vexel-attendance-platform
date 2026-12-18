#!/usr/bin/env bash
# Import and run the platform on an air-gapped Linux server (Ubuntu/Debian).
#
# Run from the extracted release folder (next to docker-compose.yml):
#   ./import-offline-bundle.sh                       # auto-detects the image archive
#   ./import-offline-bundle.sh /media/usb/attendance-offline-bundle.tar.gz
#
# It will, in order:
#   1. verify SHA256 checksums,
#   2. install Docker Engine OFFLINE from the bundled .deb packages if missing,
#   3. load every image,
#   4. create .env (asks for the server LAN IP) if missing,
#   5. start the stack with --no-build and wait for LAN HTTPS.
set -euo pipefail
cd "$(dirname "$0")"

ARCHIVE="${1:-}"
if [ -z "$ARCHIVE" ]; then
  for candidate in ./attendance-offline-bundle.tar.gz ../attendance-offline-bundle.tar.gz; do
    if [ -f "$candidate" ]; then ARCHIVE="$candidate"; break; fi
  done
fi
if [ -z "$ARCHIVE" ] || [ ! -f "$ARCHIVE" ]; then
  echo "ERROR: image archive not found - pass its path as the first argument" >&2
  exit 1
fi

# ------------------------------------------------------------- 1. checksums
echo ">> verifying SHA256 checksums"
if [ -f SHA256SUMS.txt ]; then
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c SHA256SUMS.txt --ignore-missing
  else
    shasum -a 256 -c SHA256SUMS.txt --ignore-missing
  fi
else
  echo "WARN: SHA256SUMS.txt missing - continuing without verification" >&2
fi

# ------------------------------------------------- 2. Docker Engine, offline
if ! command -v docker >/dev/null 2>&1; then
  DEBS=(docker-installers/linux-deb/*.deb)
  if [ ! -e "${DEBS[0]}" ]; then
    echo "ERROR: docker is not installed and no offline .deb packages are bundled" >&2
    exit 1
  fi
  echo ">> installing Docker Engine offline (${#DEBS[@]} .deb packages)"
  sudo dpkg -i "${DEBS[@]}" || sudo apt-get -y -f install
  sudo systemctl enable --now docker
  sudo usermod -aG docker "$USER" || true
  echo ">> Docker installed. Group change applies after re-login; this run uses sudo."
fi

if docker info >/dev/null 2>&1; then
  DOCKER="docker"
elif sudo docker info >/dev/null 2>&1; then
  DOCKER="sudo docker"
else
  echo "ERROR: the Docker daemon is not reachable" >&2
  exit 1
fi
$DOCKER compose version >/dev/null 2>&1 || { echo "ERROR: the docker compose plugin is missing" >&2; exit 1; }

# ------------------------------------------------------------- 3. load images
echo ">> loading images from $ARCHIVE"
gunzip -c "$ARCHIVE" | $DOCKER load

# ------------------------------------------------------------------ 4. .env
if [ ! -f .env ]; then
  cp .env.example .env
  read -rp "Server LAN IP (e.g. 10.10.10.50): " SERVER_LAN_IP
  printf '\n# Informational - used by the import script and docs only\nLAN_IP=%s\n' "$SERVER_LAN_IP" >> .env
  if grep -q '^ADMIN_TOKEN=CHANGE_ME' .env; then
    if command -v openssl >/dev/null 2>&1; then
      TOKEN=$(openssl rand -hex 32)
    else
      TOKEN=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
    fi
    sed -i "s|^ADMIN_TOKEN=.*|ADMIN_TOKEN=$TOKEN|" .env
    echo ">> generated ADMIN_TOKEN in .env"
  fi
else
  echo ">> .env already present - keeping it"
  SERVER_LAN_IP=$(grep -E '^LAN_IP=' .env | cut -d= -f2- || true)
fi
SERVER_LAN_IP="${SERVER_LAN_IP:-$(hostname -I 2>/dev/null | awk '{print $1}')}"

# -------------------------------------------------------------- 5. start up
echo ">> starting the stack (offline, no build)"
$DOCKER compose up -d --no-build

echo ">> waiting for the LAN HTTPS endpoint (Caddy internal certificate)"
HEALTHY=0
for _ in $(seq 1 90); do
  if curl -fsSk https://localhost/api/health >/dev/null 2>&1; then HEALTHY=1; break; fi
  sleep 2
done
if [ "$HEALTHY" != "1" ]; then
  echo "ERROR: the stack did not become healthy - inspect: $DOCKER compose logs" >&2
  exit 1
fi

$DOCKER compose ps
echo
echo "Platform is running."
echo "  Portal:   https://${SERVER_LAN_IP:-<server-ip>}/"
echo "  CA trust: http://${SERVER_LAN_IP:-<server-ip>}/ca/root.crt  (install once per device)"
echo "  Contract: $($DOCKER compose exec -T backend cat /data/contracts/address.txt 2>/dev/null || echo '(deploying...)')"
