#!/usr/bin/env bash
# Roll back the app to the previous image (tagged automatically by deploy.sh
# before every rebuild) and revert the last database migration.
set -euo pipefail
cd "$(dirname "$0")/.."

echo ">> Reverting last database migration"
docker compose run --rm app alembic downgrade -1 || echo "(no migration to revert)"

echo ">> Restoring previous app image"
docker tag vexel-attendance-app:prev vexel-attendance-app
docker compose up -d --no-build app

echo ">> Done. Current status:"
docker compose ps app
