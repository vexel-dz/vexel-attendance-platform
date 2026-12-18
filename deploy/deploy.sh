#!/usr/bin/env bash
# Deploy the Vexel attendance platform to an Ubuntu server over SSH.
# Usage:  HOST=it@10.10.10.50 ./deploy/deploy.sh
# Optional: DIR=/opt/vexel-attendance
set -euo pipefail

HOST="${HOST:?set HOST=user@server}"
DIR="${DIR:-/opt/vexel-attendance}"

cd "$(dirname "$0")/.."

echo ">> Uploading project to $HOST:$DIR"
tar czf - --exclude .env --exclude .git --exclude __pycache__ --exclude nginx/certs --exclude deploy/images . \
  | ssh "$HOST" "mkdir -p '$DIR' && tar xzf - -C '$DIR'"

echo ">> Generating local HTTPS certificates (if missing)"
ssh "$HOST" "cd '$DIR' && bash deploy/gen-certs.sh"

echo ">> Building and starting containers"
ssh "$HOST" "cd '$DIR' && if [ ! -f .env ]; then echo 'ERROR: .env missing on the server - create it from .env.example with real secrets (or run deploy/install.sh once).' >&2; exit 1; fi && docker compose up -d --build && docker compose run --rm --no-deps app alembic upgrade head"

echo ">> Status"
ssh "$HOST" "cd '$DIR' && docker compose ps"
