---
description: Full offline verification - compose configs, forge test, cargo test, frontend build, zero external URLs
---

Verify the whole `web3-platform/` stack on a Docker host. Run every step, show
the exact command and its output, stop at the first FAIL. $ARGUMENTS may add
forge/cargo flags.

## 1. Both docker-compose files are valid

```bash
cd web3-platform
ADMIN_TOKEN=validation-only docker compose config --quiet && echo "COMPOSE OK"
ADMIN_TOKEN=validation-only docker compose -f docker-compose.yml -f docker-compose.linux-usb.yml config --quiet && echo "LINUX-USB OVERRIDE OK"
```

PASS: both lines print OK. FAIL: any YAML or interpolation error.

## 2. Contracts (Foundry)

```bash
docker run --rm -v "$PWD/contracts:/app" -w /app ghcr.io/foundry-rs/foundry:latest "forge build && forge test -vvv $ARGUMENTS"
```

PASS: `Suite result: ok`, 0 failed.

## 3. Backend (Rust)

```bash
docker run --rm -e CARGO_BUILD_JOBS=4 -e CARGO_PROFILE_DEV_DEBUG=0 -v "$PWD/backend:/app" -w /app rust:1-bookworm sh -c "cargo test $ARGUMENTS"
```

PASS: `test result: ok` including the Merkle proof tests.

## 4. Frontend production build

```bash
docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine sh -c "npm install --no-audit --no-fund && npm run build"
```

PASS: `tsc --noEmit` clean and `vite build` emits `dist/`.

## 5. Zero external URLs in runtime files

```bash
grep -rnE "https?://" \
  --include="*.rs" --include="*.ts" --include="*.tsx" --include="*.js" \
  --include="*.json" --include="*.html" --include="*.css" --include="*.yml" \
  --include="*.conf" --include="*.toml" \
  backend/src frontend/src frontend/index.html frontend/public contracts/src \
  Caddyfile docker-compose.yml docker-compose.linux-usb.yml \
  | grep -vE "localhost|127\.0\.0\.1|anvil:8545|w3\.org|schema\.org" || echo "NO EXTERNAL URLS"
```

PASS: `NO EXTERNAL URLS`. FAIL: any CDN, public RPC or external asset host.

## 6. i18n sanity (AR must be RTL)

```bash
grep -n "rtl" frontend/src/lib/i18n.ts | head -3
grep -c "ar:" frontend/src/lib/i18n.ts
```

PASS: `direction()` returns `rtl` for `ar` and the Arabic dictionary exists.

## 7. Backend enterprise suite

```bash
docker run --rm -e CARGO_HOME=/cache -e CARGO_BUILD_JOBS=4 -e CARGO_PROFILE_DEV_DEBUG=0 -v /home/it/cargo-cache:/cache -v "$PWD/backend:/app" -w /app rust:1-bookworm sh -c "cargo test 2>&1 | tail -20"
```

PASS: all unit tests (RBAC, time engine, Merkle, TOTP, encrypted settings,
backups, fencing, ERP) plus the end-to-end API test are green.

## Summary

Table: step / PASS-FAIL / evidence. Mark steps NOT RUNNABLE (with the reason)
when the host lacks Docker - never claim them as passed.
