#!/usr/bin/env bash
# Unified technician installer - Vexel Attendance Platform (Ubuntu/Debian).
#
#   ./install.sh              # interactive menu
#   ./install.sh --offline    # air-gapped USB bundle
#   ./install.sh --online     # fresh install, builds images locally
set -euo pipefail
cd "$(dirname "$0")"

MODE=""
for arg in "$@"; do
  case "$arg" in
    --offline) MODE="offline" ;;
    --online)  MODE="online" ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [ -z "$MODE" ]; then
  if [ -t 0 ]; then
    echo
    echo "============================== VEXEL INSTALLER =============================="
    echo " [1] Offline Installation  (air-gapped USB bundle - zero internet required)"
    echo " [2] Online Installation   (download Docker & build fresh images)"
    echo "============================================================================="
    read -rp "Choose [1/2]: " CHOICE
    case "$CHOICE" in
      1) MODE="offline" ;;
      2) MODE="online" ;;
      *) echo "invalid choice" >&2; exit 2 ;;
    esac
  else
    MODE="auto"
  fi
fi
if [ "$MODE" = "auto" ]; then
  if ls attendance-offline-bundle.tar* >/dev/null 2>&1 || [ -d docker-installers/linux-deb ]; then
    MODE="offline"
  else
    MODE="online"
  fi
fi
echo ">> install mode: $MODE"

# ------------------------------------------------------------ checksums
if [ "$MODE" = "offline" ] && [ -f SHA256SUMS.txt ]; then
  echo ">> verifying SHA256 checksums"
  sha256sum -c SHA256SUMS.txt --ignore-missing
fi

# ------------------------------------------------------------ Docker
if ! command -v docker >/dev/null 2>&1; then
  if [ "$MODE" = "offline" ] && [ -d docker-installers/linux-deb ]; then
    echo ">> installing Docker Engine offline from bundled .deb packages"
    DEBS=(docker-installers/linux-deb/*.deb)
    sudo dpkg -i "${DEBS[@]}" || sudo apt-get -y -f install
    sudo systemctl enable --now docker
    sudo usermod -aG docker "$USER" || true
  elif [ "$MODE" = "online" ]; then
    echo ">> installing Docker Engine from the official apt repository"
    sudo apt-get update
    sudo apt-get install -y ca-certificates curl gnupg
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL "https://download.docker.com/linux/$(. /etc/os-release && echo "$ID")/gpg" \
      | sudo gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
    . /etc/os-release
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/${ID} ${VERSION_CODENAME} stable" \
      | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo systemctl enable --now docker
    sudo usermod -aG docker "$USER" || true
  else
    echo "ERROR: Docker is missing and no offline packages were bundled." >&2
    exit 1
  fi
fi

if docker info >/dev/null 2>&1; then DOCKER="docker"; elif sudo docker info >/dev/null 2>&1; then DOCKER="sudo docker"; else
  echo "ERROR: the Docker daemon is not reachable" >&2; exit 1
fi
$DOCKER compose version >/dev/null 2>&1 || { echo "ERROR: docker compose plugin missing" >&2; exit 1; }

# ------------------------------------------------------------ LAN wizard
DETECTED_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
read -rp "Server LAN IP [${DETECTED_IP:-none}]: " LAN_INPUT
LAN_IP="${LAN_INPUT:-$DETECTED_IP}"
[ -n "$LAN_IP" ] || { echo "ERROR: enter a LAN IP" >&2; exit 1; }

[ -f .env ] || cp .env.example .env
gen() { openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
for VAR in SECRET_KEY DB_PASSWORD DEVICE_API_KEY MAIL_ADMIN_KEY; do
  if grep -qE "^${VAR}=(CHANGE_ME|change-me)" .env; then
    sed -i "s|^${VAR}=.*|${VAR}=$(gen)|" .env
    echo ">> generated ${VAR}"
  fi
done
grep -q '^LAN_IP=' .env && sed -i "s|^LAN_IP=.*|LAN_IP=$LAN_IP|" .env || echo "LAN_IP=$LAN_IP" >> .env

COMPOSE=(docker-compose.yml)
PROFILE=()
if [ -t 0 ] && [ -f docker-compose.linux-usb.yml ]; then
  read -rp "Attach a USB fingerprint scanner to this server? [y/N] " USB
  case "$USB" in y|Y) COMPOSE+=("docker-compose.linux-usb.yml"); PROFILE=(--profile usb-bridge) ;; esac
fi
FILES=()
for f in "${COMPOSE[@]}"; do FILES+=(-f "$f"); done

# ------------------------------------------------------------ install/start
if [ "$MODE" = "offline" ]; then
  ARCHIVE=$(ls attendance-offline-bundle.tar.gz attendance-offline-bundle.tar 2>/dev/null | head -1 || true)
  if [ -n "$ARCHIVE" ]; then
    echo ">> loading images from $ARCHIVE"
    gunzip -c "$ARCHIVE" 2>/dev/null | $DOCKER load || $DOCKER load -i "$ARCHIVE"
  fi
  echo ">> starting the stack (no build)"
  $DOCKER compose "${FILES[@]}" "${PROFILE[@]}" up -d --no-build
else
  echo ">> building and starting the stack (internet needed for base images and packages)"
  $DOCKER compose "${FILES[@]}" "${PROFILE[@]}" up -d --build
fi
echo ">> applying database migrations"
$DOCKER compose "${FILES[@]}" run --rm --no-deps app alembic upgrade head

echo ">> waiting for the LAN HTTPS endpoint"
for _ in $(seq 1 90); do
  curl -fsSk https://localhost/api/health >/dev/null 2>&1 && break
  sleep 2
done

$DOCKER compose "${FILES[@]}" ps
cat <<EOF

================================================================
 Platform is running.
   Portal:        https://${LAN_IP}/
   Trust the CA:  http://${LAN_IP}/ca.crt   (install once per device)
   First run:     https://${LAN_IP}/setup   (create the postmaster)
================================================================
EOF
