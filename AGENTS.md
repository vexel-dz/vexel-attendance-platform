# AGENTS.md

Single unified repository for the Vexel attendance platform: FastAPI portal +
employee web app + Postgres, every service in Docker, designed for a LAN with
no internet access.

## Layout

| Path | Contents |
|---|---|
| `app/` | FastAPI backend (routers, services, migrations, tests, templates, translations) |
| `employee-app/` | Employee self-service web app (proxy to `/api/v1`) |
| `mail/`, `mail-admin/`, `roundcube/` | Mail server, mailbox API, webmail |
| `nginx/`, `dns/`, `netdata/` | Reverse proxy, LAN DNS, monitoring |
| `deploy/` | Deployment scripts (install, deploy, certs, mailbox, restore test) |
| `usb-bridge/` | Rust USB fingerprint bridge for legacy scanners |
| `install.sh` / `install.ps1` | Technician installers (offline USB bundle / online build) |
| `scripts/export-offline-bundle.*` | Air-gapped bundle exporters (Linux + Windows) |

## Integrity & enterprise layer (already in the root platform)

- Hash-chained audit log (`audit_log.prev_hash` / `hash`, migration
  `0011_audit_chain`) with the `/admin/audit?verify=1` chain verifier.
- Merkle root / proof service (`app/services/merkle.py`) and optional Anvil
  on-chain anchoring (`app/services/anchor.py`, `anvil` service in
  `compose.tools.yml`, profile `anchor`).
- 5-tier RBAC groups + `DeptSupervisor` department scoping (`0012_rbac_scope`).
- Casdoor OIDC SSO with PKCE and encrypted settings (`0013_app_settings`).
- Dolibarr/Odoo ERP connector + outbox worker (`0014_erp_outbox`).
- Localized XLSX export (`app/services/xlsx.py`).
- Rotating TOTP kiosk QR, kiosk tokens, break/on-duty tracking
  (`0015_kiosk_tracking`).
- Print-ready HTML/PDF statements and analytics/scorecards.
- Encrypted Postgres backups (openssl AES-256, backup profile).


Vexel Soft attendance platform - FastAPI portal + employee web app + Postgres,
every service in Docker, designed for a LAN with no internet access.

## Architecture map

| Layer | Where | Notes |
|---|---|---|
| Frontend (portal) | `app/templates/`, `app/static/` | Jinja2 + plain HTML/CSS/JS. No CDN, no web fonts, no TypeScript build step. |
| Frontend (employee app) | `employee-app/` | Separate FastAPI proxy served on `pointage.<domain>`; talks to the portal through `/api/v1` with Bearer tokens. Offline punch queue lives in `employee-app/templates/home.html` (localStorage + service worker `app/static/sw.js` caches static assets). |
| Backend API | `app/main.py`, `app/routers/` | FastAPI. Session cookies for the portal, signed Bearer tokens for `/api/v1`, device keys for hardware. |
| Database | `db` service (Postgres 16) | SQLAlchemy 2 models in `app/models.py`, Alembic migrations in `app/migrations/`. |
| Device / biometric endpoints | `app/routers/devices.py`, `app/routers/kiosk.py`, `app/face.py`, `biometric-bridge/` | `X-Device-Key` auth, ZKTeco ADMS push (`/iclock/*`), face histograms (LBPH, no images stored), PIN punches. |
| Mail | `mailserver`, `roundcube`, `mail-admin` | docker-mailserver + Roundcube + a mailbox API; `mail-admin` is the only service with the Docker socket. |
| Reverse proxy | `nginx/` | Local CA HTTPS (`deploy/gen-certs.sh`), HTTP :80 only for `/api/device/` punches. |
| Local Web3 / contracts | - | **None in this repo today** - no contract code, ABI, RPC or wallet modules exist. |

If Web3 is ever added: it MUST target a local node only (Anvil / Hardhat on
LAN or localhost), with deterministic local accounts, committed ABI + local
contract address wiring, and offline-capable signing. Never add public RPC
endpoints, CDN-hosted web3 libraries, or wallet flows that require internet.

## Commands

| Task | Command |
|---|---|
| Install / first run | `bash deploy/install.sh` |
| Generate HTTPS certs | `bash deploy/gen-certs.sh` |
| Build & start | `docker compose up -d --build` |
| Apply migrations | `docker compose run --rm --no-deps app alembic upgrade head` |
| Migration drift check | `docker compose exec -T app alembic check` |
| Tests | `docker compose exec -T app python -m pytest -q` |
| Deploy to LAN server | `HOST=it@10.10.10.50 ./deploy/deploy.sh` (or `make deploy`) |
| Full local verification | `/verify-local` in OpenCode, or run the checks in `.opencode/commands/verify-local.md` |

## Rules

1. **Local / LAN only.** No internet calls at runtime: no CDN assets, no
   external fonts/icons, no public RPCs, no telemetry. Internet is only for
   pulling images and pip packages during install.
2. **Secrets fail closed.** Never commit `.env`, private keys or certificates
   with private keys. Placeholder values (`CHANGE_ME...`) must abort startup,
   never silently fall back. `.env.example` holds placeholders only.
3. **Live verification is mandatory** after any change: run the tests and the
   verify-local checks, and report exact command output (pass/fail), not
   assumptions.
4. **Keep the stack whole.** Every service belongs in `docker-compose.yml`;
   avoid host-only side channels or undocumented manual steps.
5. **No phone-home dependencies.** Prefer the standard library and local
   assets; new packages must work offline.
