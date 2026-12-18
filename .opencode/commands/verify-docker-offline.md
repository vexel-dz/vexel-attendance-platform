---
description: Validate the offline Docker stack (compose config, forge test, cargo test, frontend build, zero external URLs)
---

Validate the `web3-platform/` stack end-to-end on a Docker host, offline-first.
Run each step, show the exact command and output, and stop at the first FAIL.
$ARGUMENTS may contain extra forge/cargo flags.

## 1. docker-compose.yml is valid

```bash
cd web3-platform
ADMIN_TOKEN=validation-only docker compose config --quiet && echo "COMPOSE OK"
```

PASS: `COMPOSE OK`. FAIL: any YAML or interpolation error.

## 2. Smart contract build + tests

```bash
docker run --rm -v "$PWD/contracts:/app" -w /app ghcr.io/foundry-rs/foundry:latest sh -c "forge build && forge test -vvv $ARGUMENTS"
```

PASS: all `AttendanceMerkleRegistryTest` tests green. FAIL: any compile error or red test.

## 3. Backend build + tests (Rust)

```bash
docker run --rm -v "$PWD/backend:/app" -w /app rust:1-bookworm sh -c "cargo test $ARGUMENTS"
```

PASS: `cargo test` finishes with `test result: ok` (Merkle proof tests included). FAIL: compile error or red test.

## 4. Frontend build (TypeScript + Vite)

```bash
docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine sh -c "npm install --no-audit --no-fund && npm run build"
```

PASS: `tsc` clean and `vite build` emits `dist/`. FAIL: any type error.

## 5. Zero external URLs in runtime code

```bash
grep -rnE "https?://" \
  --include="*.py" --include="*.rs" --include="*.ts" --include="*.tsx" \
  --include="*.js" --include="*.json" --include="*.html" --include="*.css" \
  --include="*.yml" --include="*.conf" --include="*.toml" \
  backend/src frontend/src frontend/index.html frontend/public contracts/src \
  Caddyfile docker-compose.yml \
  | grep -vE "localhost|127\.0\.0\.1|anvil:8545|w3\.org|schema\.org" || echo "NO EXTERNAL URLS"
```

PASS: `NO EXTERNAL URLS`. FAIL: any CDN, public RPC or external asset host listed.

## 6. Summary

| Step | Status | Evidence |
|---|---|---|
| compose config | PASS/FAIL | ... |
| forge test | PASS/FAIL | ... |
| cargo test | PASS/FAIL | ... |
| frontend build | PASS/FAIL | ... |
| external URL scan | PASS/FAIL | ... |

If a tool is unavailable on the host (no Docker), mark NOT RUNNABLE with the
reason - never report it as passed.
