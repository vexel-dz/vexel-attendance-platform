#!/usr/bin/env bash
# Build and export a fully self-contained air-gapped release bundle.
#
# Run on a build machine WITH internet access (once): it builds every image,
# saves them, and optionally downloads the official offline Docker installers.
#
#   ./scripts/export-offline-bundle.sh                         # bundle Docker installers too
#   ./scripts/export-offline-bundle.sh --no-docker-engine      # images + project files only
#   ./scripts/export-offline-bundle.sh --deb-arch arm64 --deb-distro ubuntu:jammy
#   ./scripts/export-offline-bundle.sh --deb-distro debian:bookworm
#
# Result:
#   dist/attendance-offline-bundle.tar.gz        all Docker images
#   dist/attendance-airgapped-release/           self-contained release folder
#     ├── docker-compose.yml / docker-compose.linux-usb.yml
#     ├── Caddyfile / .env.example
#     ├── import-offline-bundle.sh / import-offline-bundle.ps1
#     ├── usb-bridge (pre-compiled binary)
#     ├── docker-installers/linux-deb/*.deb      (optional)
#     └── SHA256SUMS.txt
set -euo pipefail
cd "$(dirname "$0")/.."

BUNDLE_DIR="dist/attendance-airgapped-release"
ARCHIVE="dist/attendance-offline-bundle.tar.gz"
INCLUDE_DOCKER=1
DEB_ARCH="amd64"
DEB_DISTRO="ubuntu:noble" # ubuntu:noble | ubuntu:jammy | debian:bookworm

while [ $# -gt 0 ]; do
  case "$1" in
    --include-docker-engine) INCLUDE_DOCKER=1 ;;
    --no-docker-engine)      INCLUDE_DOCKER=0 ;;
    --deb-arch)    DEB_ARCH="${2:?missing value}"; shift ;;
    --deb-distro)  DEB_DISTRO="${2:?missing value}"; shift ;;
    -h|--help)     sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker is required on the build machine" >&2; exit 1; }
command -v curl  >/dev/null 2>&1 || { echo "ERROR: curl is required on the build machine" >&2; exit 1; }

# compose interpolation requires ADMIN_TOKEN even at build time
export ADMIN_TOKEN="${ADMIN_TOKEN:-build-time-placeholder}"

echo ">> building all images"
docker compose build

echo ">> resolving the image list from docker-compose.yml"
IMAGES=$(docker compose config --images | sort -u)
echo "$IMAGES" | sed 's/^/   /'

echo ">> saving images to $ARCHIVE (this can take a while)"
mkdir -p dist
docker save $IMAGES | gzip -9 > "$ARCHIVE"

echo ">> assembling $BUNDLE_DIR"
rm -rf "$BUNDLE_DIR"
mkdir -p "$BUNDLE_DIR"
cp docker-compose.yml docker-compose.linux-usb.yml Caddyfile .env.example "$BUNDLE_DIR"/
cp install.sh install.ps1 "$BUNDLE_DIR"/
cp scripts/import-offline-bundle.sh scripts/import-offline-bundle.ps1 "$BUNDLE_DIR"/

# Pre-compiled usb-bridge binary, copied out of the built image.
if docker compose config --images | grep -q 'usb-bridge'; then
  CID=$(docker create "$(docker compose config --images | grep 'usb-bridge' | head -1)")
  docker cp "$CID":/usr/local/bin/usb-bridge "$BUNDLE_DIR/usb-bridge"
  docker rm "$CID" >/dev/null
fi
# Windows build of the bridge, when produced on a Windows build machine.
if [ -f usb-bridge/target/release/usb-bridge.exe ]; then
  cp usb-bridge/target/release/usb-bridge.exe "$BUNDLE_DIR/"
fi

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
if command -v sha256sum >/dev/null 2>&1; then
  SHA="sha256sum"
else
  SHA="shasum -a 256"
fi
find . -type f ! -name SHA256SUMS.txt -print0 | sort -z | xargs -0 $SHA > SHA256SUMS.txt
# also cover the image archive that sits one level up
( cd .. && $SHA "$(basename "$ARCHIVE")" ) >> SHA256SUMS.txt
cd - >/dev/null

echo
echo "Air-gapped release ready:"
echo "  images : $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
echo "  release: $BUNDLE_DIR ($(du -sh "$BUNDLE_DIR" | cut -f1))"
echo
echo "Next: copy the whole dist/ folder to a USB drive, then on the offline server:"
echo "  tar xzf attendance-offline-bundle.tar.gz   # optional, the import script reads it directly"
echo "  cd attendance-airgapped-release && ./import-offline-bundle.sh"
