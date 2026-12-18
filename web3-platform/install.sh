#!/usr/bin/env bash
# Unified installer for the Vexel Web3 Attendance Platform (Ubuntu/Debian).
#
#   ./install.sh              # auto: offline bundle if present, else online
#   ./install.sh --offline    # air-gapped: bundled images + bundled Docker .debs
#   ./install.sh --online     # fresh install: apt Docker repo, build locally
#
# Runtime is always 100% offline/LAN-only; "online" only affects installation.
set -euo pipefail
cd "$(dirname "$0")"

MODE="auto"
for arg in "$@"; do
  case "$arg" in
    --offline) MODE="offline" ;;
    --online)  MODE="online" ;;
    --auto)    MODE="auto" ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

BUNDLE_ARCHIVE=""
for candidate in attendance-offline-bundle.tar.gz attendance-offline-bundle.tar \
                 ../attendance-offline-bundle.tar.gz ../attendance-offline-bundle.tar; do
  if [ -f "$candidate" ]; then BUNDLE_ARCHIVE="$candidate"; break; fi
done
HAS_DEBS=0
[ -d docker-installers/linux-deb ] && HAS_DEBS=1

has_internet() {
  curl -fsI --max-time 5 https://download.docker.com >/dev/null 2>&1
}

if [ "$MODE" = "auto" ]; then
  if [ -n "$BUNDLE_ARCHIVE" ] || [ "$HAS_DEBS" = "1" ]; then
    MODE="offline"
  elif has_internet; then
    MODE="online"
  else
    echo "ERROR: no offline bundle found and no internet connectivity detected." >&2
    echo "  Offline: copy the whole attendance-airgapped-release folder (plus the image archive) here." >&2
    echo "  Online : check the network, then rerun with --online." >&2
    exit 1
  fi
fi
echo ">> install mode: $MODE"

# ---------------------------------------------------------------- checksums
if [ "$MODE" = "offline" ] && [ -f SHA256SUMS.txt ]; then
  echo ">> verifying SHA256 checksums"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c SHA256SUMS.txt --ignore-missing
  else
    shasum -a 256 -c SHA256SUMS.txt --ignore-missing
  fi
fi

# ------------------------------------------------------------------- Docker
install_docker_offline() {
  DEBS=(docker-installers/linux-deb/*.deb)
  if [ ! -e "${DEBS[0]}" ]; then
    echo "ERROR: Docker is missing and no bundled .deb packages were found." >&2
    exit 1
  fi
  echo ">> installing Docker Engine offline (${#DEBS[@]} packages)"
  sudo dpkg -i "${DEBS[@]}" || sudo apt-get -y -f install
  sudo systemctl enable --now docker
  sudo usermod -aG docker "$USER" || true
}

install_docker_online() {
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
}

if ! command -v docker >/dev/null 2>&1; then
  if [ "$MODE" = "offline" ]; then install_docker_offline; else install_docker_online; fi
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

# ----------------------------------------------------------- LAN wizard
echo
echo ">> LAN configuration"
DETECTED_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
if [ -t 0 ]; then
  read -rp "Server LAN IP [${DETECTED_IP:-none detected}]: " LAN_INPUT
else
  LAN_INPUT=""
fi
LAN_IP="${LAN_INPUT:-$DETECTED_IP}"
if [ -z "$LAN_IP" ]; then
  echo "ERROR: could not detect a LAN IP - rerun interactively and enter one." >&2
  exit 1
fi

[ -f .env ] || cp .env.example .env
if grep -q '^ADMIN_TOKEN=CHANGE_ME' .env; then
  if command -v openssl >/dev/null 2>&1; then
    TOKEN=$(openssl rand -hex 32)
  else
    TOKEN=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  fi
  sed -i "s|^ADMIN_TOKEN=.*|ADMIN_TOKEN=$TOKEN|" .env
  echo ">> generated ADMIN_TOKEN in .env"
fi
if grep -q '^LAN_IP=' .env; then
  sed -i "s|^LAN_IP=.*|LAN_IP=$LAN_IP|" .env
else
  printf '\n# Informational - used by the installer and docs only\nLAN_IP=%s\n' "$LAN_IP" >> .env
fi

COMPOSE=(docker-compose.yml)
PROFILE=()
if [ -f docker-compose.linux-usb.yml ] && [ -t 0 ]; then
  read -rp "Attach a USB fingerprint scanner to this server? [y/N] " USB_ANSWER
  case "$USB_ANSWER" in
    y|Y) COMPOSE+=("docker-compose.linux-usb.yml"); PROFILE=(--profile usb-bridge) ;;
  esac
fi
COMPOSE_ARGS=()
for file in "${COMPOSE[@]}"; do COMPOSE_ARGS+=(-f "$file"); done

# ------------------------------------------------------------- install/start
if [ "$MODE" = "offline" ]; then
  if [ -z "$BUNDLE_ARCHIVE" ]; then
    echo "ERROR: offline mode needs the image archive (attendance-offline-bundle.tar.gz)." >&2
    exit 1
  fi
  echo ">> loading images from $BUNDLE_ARCHIVE"
  gunzip -c "$BUNDLE_ARCHIVE" 2>/dev/null | $DOCKER load || $DOCKER load -i "$BUNDLE_ARCHIVE"
  echo ">> starting the stack (no build)"
  $DOCKER compose "${COMPOSE_ARGS[@]}" "${PROFILE[@]}" up -d --no-build
else
  echo ">> building and starting the stack (internet needed for base images and packages)"
  echo "   note: WASM/ONNX face models are NOT downloaded automatically - drop them in"
  echo "   frontend/public/models/ before this step to bundle them into the image."
  $DOCKER compose "${COMPOSE_ARGS[@]}" "${PROFILE[@]}" up -d --build
fi

echo ">> waiting for the LAN HTTPS endpoint"
HEALTHY=0
for _ in $(seq 1 90); do
  if curl -fsSk https://localhost/api/health >/dev/null 2>&1; then HEALTHY=1; break; fi
  sleep 2
done
if [ "$HEALTHY" != "1" ]; then
  echo "ERROR: stack did not become healthy - inspect: $DOCKER compose logs" >&2
  exit 1
fi

$DOCKER compose ps
cat <<EOF

================================================================
 Platform is running (offline/LAN-only at runtime).
   Portal:       https://${LAN_IP}/
   Trust the CA: http://${LAN_IP}/ca/root.crt
                 (install once on every phone/tablet/PC, then
                  camera, WebAuthn, WebUSB and WebHID work)
   Admin token:  see ADMIN_TOKEN in .env
================================================================
EOF
