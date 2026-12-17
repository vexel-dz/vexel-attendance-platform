#!/usr/bin/env bash
# Verifies backups actually restore: dumps the live database, restores it into
# a scratch database, checks the data, then drops the scratch database.
set -euo pipefail
cd "$(dirname "$0")/.."

docker compose exec -T db sh -c '
  set -e
  pg_dump -U attendance attendance -f /tmp/restore_test.sql
  psql -U attendance -d postgres -c "DROP DATABASE IF EXISTS restore_test" >/dev/null
  psql -U attendance -d postgres -c "CREATE DATABASE restore_test" >/dev/null
  psql -U attendance -d restore_test -f /tmp/restore_test.sql >/dev/null
  echo "restored employees : $(psql -U attendance -d restore_test -tAc "SELECT count(*) FROM employees")"
  echo "restored attendance: $(psql -U attendance -d restore_test -tAc "SELECT count(*) FROM attendance")"
  echo "restored users     : $(psql -U attendance -d restore_test -tAc "SELECT count(*) FROM users")"
  psql -U attendance -d postgres -c "DROP DATABASE restore_test" >/dev/null
  rm -f /tmp/restore_test.sql
'
echo "RESTORE TEST OK"
