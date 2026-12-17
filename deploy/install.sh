#!/usr/bin/env bash
# One-command installer: prepares .env, certificates, starts every container
# and applies the database migrations.
#   bash deploy/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required first: https://docs.docker.com/engine/install/"
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose plugin is required (docker-compose-plugin)."
  exit 1
fi

if [ ! -f .env ]; then
  cp .env.example .env
  DB_PASSWORD=$(openssl rand -hex 16)
  SECRET_KEY=$(openssl rand -hex 32)
  DEVICE_API_KEY=$(openssl rand -hex 20)
  MAIL_ADMIN_KEY=$(openssl rand -hex 20)
  sed -i "s|^DB_PASSWORD=.*|DB_PASSWORD=$DB_PASSWORD|" .env
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$SECRET_KEY|" .env
  sed -i "s|^DEVICE_API_KEY=.*|DEVICE_API_KEY=$DEVICE_API_KEY|" .env
  sed -i "s|^MAIL_ADMIN_KEY=.*|MAIL_ADMIN_KEY=$MAIL_ADMIN_KEY|" .env
  echo ">> .env created with generated secrets"
else
  echo ">> .env already present - keeping it"
fi

if [ ! -f nginx/certs/fullchain.pem ]; then
  bash deploy/gen-certs.sh
else
  echo ">> HTTPS certificates already present"
fi

echo ">> Starting all containers (first time pulls images, takes a while)..."
docker compose up -d --build

echo ">> Applying database migrations..."
docker compose run --rm --no-deps app alembic upgrade head

echo
echo "============================================================"
echo " Platform is up."
echo " Open https://<your-domain>/setup to create the postmaster"
echo " (super admin) account, then log in at /login."
echo "============================================================"
docker compose ps
