---
description: Offline/local stack health check + end-to-end attendance flow
---

Run the automated local verification for this repository. No internet calls
are allowed. Execute every step, show the exact command and its output, and
stop at the first FAIL. `$ARGUMENTS` may override the HTTP base URL
(default `http://localhost`).

## 1. Stack is up

```bash
docker compose ps
```

PASS: every service is `running`/`healthy` (or `Up`). FAIL: any service
`exited`, `restarting`, or missing.

## 2. No external runtime URLs remain

```bash
grep -rnE "https?://" --include="*.py" --include="*.html" --include="*.js" \
  --include="*.conf" --include="*.yml" --include="*.json" \
  app/ employee-app/ mail-admin/ biometric-bridge/ nginx/ docker-compose.yml .env.example \
  | grep -vE "vexel-soft\.dz|localhost|127\.0\.0\.1|10\.10\.10\.50|w3\.org|app:8000|mail-admin:8080|db:5432|mailserver"
```

PASS: no output. FAIL: any external host remains at runtime.

## 3. Health endpoints

```bash
docker compose exec -T app python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/health').read().decode())"
docker compose exec -T employee-app python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/api/health').read().decode())"
docker compose exec -T mail-admin python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8080/health').read().decode())"
curl -fsS http://localhost/api/health
```

PASS: all four return `"status": "ok"` (or equivalent JSON). FAIL: connection
errors or non-200.

## 4. Secrets fail closed

```bash
docker compose exec -T app python -c "import config; print('SECRET_KEY accepted:', bool(config.SECRET_KEY))"
```

PASS: prints `SECRET_KEY accepted: True`. FAIL: a RuntimeError with
`CHANGE_ME`/placeholder message means `.env` still holds placeholders - fix
`.env` (see README Quick start).

## 5. Database health + migrations

```bash
docker compose exec -T app alembic check
```

PASS: "No new upgrade operations detected." FAIL: drift between models and
migrations.

## 6. End-to-end attendance flow (device API)

Requires at least one employee (`EMP-0001` or set `EMP_CODE`). On the server:

```bash
set -a; . ./.env; set +a
EMP_CODE=${EMP_CODE:-EMP-0001}
curl -fsS -X POST http://localhost/api/device/punch \
  -H "Content-Type: application/json" \
  -H "X-Device-Key: $DEVICE_API_KEY" \
  -d "{\"employee_code\": \"$EMP_CODE\", \"direction\": \"in\"}"
docker compose exec -T db psql -U "${DB_USER:-attendance}" -d "${DB_NAME:-attendance}" \
  -c "select employee_id, work_date, check_in, check_out, source from attendance order by id desc limit 1;"
```

PASS: the API returns `{"ok": true, ...}` and the latest attendance row shows
`source = device` with a `check_in` timestamp. FAIL: 401 (wrong device key),
404 (unknown employee), or no new row.

## 7. Test suite

```bash
docker compose exec -T app python -m pytest -q
```

PASS: all tests pass. FAIL: report the failing test names and tracebacks.

## Summary

Output a table: step, PASS/FAIL, one-line evidence. If everything passes,
state "LOCAL VERIFICATION OK". If a step could not run (e.g. no Docker on
this host), mark it NOT RUNNABLE with the reason, and do not claim it passed.
