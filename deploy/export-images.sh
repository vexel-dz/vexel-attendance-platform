#!/usr/bin/env bash
# Export every Docker image to deploy/images/*.tar for offline installation.
# Run on a machine WITH internet + Docker (after `docker compose build`),
# then copy deploy/images/ to the server and run:
#   for f in deploy/images/*.tar; do sudo docker load -i "$f"; done
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p deploy/images

IMAGES="postgres:16-alpine nginx:stable-alpine netdata/netdata:stable ghcr.io/docker-mailserver/docker-mailserver:latest roundcube/roundcubemail:latest"

# The two app images are built locally
docker compose build app employee-app

for img in $IMAGES vexel-attendance-app vexel-attendance-employee-app; do
  file="deploy/images/$(echo "$img" | tr '/:' '__').tar"
  if [ -f "$file" ]; then
    echo "skip  $file"
  else
    echo "pull  $img"
    docker pull "$img" || true
    echo "save  $file"
    docker save "$img" -o "$file"
  fi
done

echo "Done: $(ls deploy/images | wc -l) image archives in deploy/images/"
