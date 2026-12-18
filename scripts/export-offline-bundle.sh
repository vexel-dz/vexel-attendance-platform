#!/usr/bin/env bash
# Build and export a fully self-contained air-gapped release bundle for the
# unified attendance platform. Run on a build machine WITH internet + Docker.
#
#   ./scripts/export-offline-bundle.sh
#   ./scripts/export-offline-bundle.sh --no-docker-engine
#   ./scripts/export-offline-bundle.sh --deb-arch arm64 --deb-distro ubuntu:jammy
#
# Result:
#   dist/attendance-offline-bundle.tar.gz           all Docker images
#   dist/attendance-airgapped-release/              self-contained release folder
#     ├── docker-compose.yml / compose.tools.yml / .env.example
#     ├── install.sh / install.ps1
#     ├── usb-bridge/                              bridge sources
#     ├── docker-installers/linux-deb/*.deb         (optional)
#     └── SHA256SUMS.txt
set -euo pipefail
cd "$(dirname "$0")/.."

BUNDLE_DIR="dist/attendance-airgapped-release"
ARCHIVE="dist/attendance-offline-bundle.tar.gz"
INCLUDE_DOCKER=1
DEB_ARCH="amd64"
DEB_DISTRO="ubuntu:noble"

while [ $# -gt 0 ]; do
  case "$1" in
    --include-docker-engine) INCLUDE_DOCKER=1 ;;
    --no-docker-engine)      INCLUDE_DOCKER=0 ;;
    --deb-arch)   DEB_ARCH="${2:?missing value}"; shift ;;
    --deb-distro) DEB_DISTRO="${2:?missing value}"; shift ;;
    -h|--help)    sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker is required" >&2; exit 1; }
command -v curl   >/dev/null 2>&1 || { echo "ERROR: curl is required" >&2; exit 1; }

# compose interpolation requires the fail-closed secrets even at build time
export SECRET_KEY="${SECRET_KEY:-build-time-placeholder}"
export DB_PASSWORD="${DB_PASSWORD:-build-time-placeholder}"
export MAIL_ADMIN_KEY="${MAIL_ADMIN_KEY:-build-time-placeholder}"

echo ">> building all images"
docker compose build

echo ">> resolving images"
IMAGES=$(docker compose config --images | sort -u)
echo "$IMAGES" | sed 's/^/   /'

echo ">> saving images to $ARCHIVE (this can take a while)"
mkdir -p dist
docker save $IMAGES | gzip -9 > "$ARCHIVE"

echo ">> assembling $BUNDLE_DIR"
rm -rf "$BUNDLE_DIR"
mkdir -p "$BUNDLE_DIR"
cp docker-compose.yml compose.tools.yml .env.example install.sh install.ps1 "$BUNDLE_DIR"/
cp -r usb-bridge "$BUNDLE_DIR/usb-bridge"
rm -rf "$BUNDLE_DIR/usb-bridge/target"

# ---------------------------------------------------------------- installers
if [ "$INCLUDE_DOCKER" = "1" ]; then
  DEB_DIR="$BUNDLE_DIR/docker-installers/linux-deb"
  mkdir -p "$DEB_DIR"
  DISTRO_NAME="${DEB_DISTRO%%:*}"
  DISTRO_CODENAME="${DEB_DISTRO##*:}"
  INDEX_URL="https://download.docker.com/linux/${DISTRO_NAME}/dists/${DISTRO_CODENAME}/stable/binary-${DEB_ARCH}/Packages"
  echo ">> fetching Docker package index: $INDEX_URL"
  INDEX=$(curl -fsSL "$INDEX_URL")
  for pkg in containerd.io docker-ce-cli docker-ce docker-buildx-plugin docker-compose-plugin; do
    REL=$(printf '%s\n' "$INDEX" | awk -v p="$pkg" '
      $1 == "Package:" && $2 == p { found = 1; next }
      found && $1 == "Filename:" { print $2; exit }')
    if [ -z "${REL:-}" ]; then
      echo "ERROR: $pkg not found in $INDEX_URL" >&2
      exit 1
    fi
    FILE="$DEB_DIR/$(basename "$REL")"
    if [ -f "$FILE" ]; then
      echo "   skip  $pkg (already downloaded)"
    else
      echo "   fetch $pkg"
      curl -fL --retry 3 -o "$FILE" "https://download.docker.com/${REL}"
    fi
  done
else
  echo ">> skipping Docker installers (--no-docker-engine)"
fi

# ---------------------------------------------------------------- checksums
echo ">> writing SHA256SUMS.txt"
cd "$BUNDLE_DIR"
if command -v sha256sum >/dev/null 2>&1; then SHA="sha256sum"; else SHA="shasum -a 256"; fi
find . -type f ! -name SHA256SUMS.txt -print0 | sort -z | xargs -0 $SHA > SHA256SUMS.txt
( cd .. && $SHA "$(basename "$ARCHIVE")" ) >> SHA256SUMS.txt
cd - >/dev/null

echo
echo "Air-gapped release ready:"
echo "  images : $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
echo "  release: $BUNDLE_DIR ($(du -sh "$BUNDLE_DIR" | cut -f1))"
echo "Next: copy dist/ to a USB drive, then on the offline server run ./install.sh --offline"
