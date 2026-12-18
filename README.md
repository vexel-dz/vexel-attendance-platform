# Vexel Soft · Attendance Platform

Employee attendance platform for the LAN: auth, employee management,
check-in/check-out, manual entries, leave management, period reports with PDF
statements and CSV export, company webmail, and server monitoring.
UI in **FR / EN / AR** (Arabic is RTL), branded VEXEL SOFT.

Enterprise/integrity suite on top of the attendance core: hash-chained audit
log with `/admin/audit?verify=1`, Merkle root/proof service with optional
Anvil on-chain anchoring, 5-tier RBAC with department scoping, Casdoor SSO,
Dolibarr/Odoo ERP outbox, localized CSV/XLSX exports, rotating TOTP kiosk QR,
kiosk tokens, break/on-duty tracking, print-ready HTML/PDF statements,
analytics/scorecards and encrypted database backups.

## Stack (everything in Docker)

| Service | Image | Role |
|---|---|---|
| `nginx` | nginx:stable-alpine | Reverse proxy, ports 80/443, local HTTPS |
| `app` | built from `app/` | FastAPI portal + JSON API (attendance, reports, PDF) |
| `employee-app` | built from `employee-app/` | Light browser app for employees (phone/PC), offline punch queue |
| `db` | postgres:16-alpine | Database |
| `mailserver` | ghcr.io/docker-mailserver/docker-mailserver | SMTP/IMAP mail server |
| `roundcube` | roundcube/roundcubemail | Webmail UI |
| `netdata` | netdata/netdata | Server monitoring |
| `backup` | postgres:16 | Daily **encrypted** DB backups (`--profile backup`, needs `BACKUP_KEY`) |
| `anvil` | ghcr.io/foundry-rs/foundry | Optional local EVM node for Merkle anchoring (`--profile anchor`) |

The frontend is plain HTML/CSS/JS served locally - no CDN, no web fonts. The
only Rust component is the optional `usb-bridge/` for legacy USB scanners.

## Domains

Main domain: **vexel-soft.dz** (resolved on the LAN).

| URL | Service |
|---|---|
| `https://vexel-soft.dz` | Attendance portal (postmaster / admin) |
| `https://pointage.vexel-soft.dz` | Employee app (check-in / check-out) |
| `https://mail.vexel-soft.dz` | Webmail (Roundcube) |
| `https://netdata.vexel-soft.dz` | Monitoring (Netdata) |

Point these names to the server IP (`10.10.10.50`) in your LAN DNS or hosts files.

## Début - Quick start (first run)

Everything runs on your LAN. Internet is needed only once, to pull Docker
images and pip packages; afterwards the platform is fully offline.

1. **Get the project** onto the server (or any Linux machine with Docker):
   ```bash
   git clone https://github.com/vexel-dz/vexel-attendance-platform.git
   cd vexel-attendance-platform
   ```
2. **Create the secrets** - run the technician installer (interactive menu,
   offline or online) from the project root:
   ```bash
   ./install.sh        # Linux   (or: .\install.ps1 on Windows)
   ```
   It generates `SECRET_KEY`, `DB_PASSWORD`, `DEVICE_API_KEY` and
   `MAIL_ADMIN_KEY`, asks for the LAN IP, and starts the stack.
   To do it by hand instead:
   ```bash
   cp .env.example .env
   # then edit .env and set real random values for SECRET_KEY
   # (openssl rand -hex 32), DB_PASSWORD, DEVICE_API_KEY, MAIL_ADMIN_KEY
   ```
   The app refuses to start while `SECRET_KEY` or `DB_PASSWORD` is still a
   `CHANGE_ME...` placeholder (fail-closed - never commit `.env`).
3. **HTTPS certificates** (local CA, no internet needed):
   ```bash
   bash deploy/gen-certs.sh
   # install nginx/certs/ca.crt as a trusted root on client machines
   ```
4. **Start everything**:
   ```bash
   docker compose up -d --build
   docker compose run --rm --no-deps app alembic upgrade head
   ```
5. **Open the portal** at `https://vexel-soft.dz/setup`, create the
   postmaster account, then log in at `/login`.
6. **Verify a check-in.** Create an employee first (Admin -> Employees), then
   post a punch through the device API with the key from `.env`:
   ```bash
   source .env
   curl -X POST http://vexel-soft.dz/api/device/punch \
     -H "Content-Type: application/json" \
     -H "X-Device-Key: $DEVICE_API_KEY" \
     -d '{"employee_code": "EMP-0001", "direction": "in"}'
   ```
   The punch must appear in Admin -> Attendance (and on the live wall).
7. **Run the tests**:
   ```bash
   docker compose exec -T app python -m pytest -q
   ```

For a fully automated health + attendance-flow check see
`.opencode/commands/verify-local.md` (or run `/verify-local` in OpenCode).

## One-click deploy from GitHub

Push to `main` and GitHub Actions deploys automatically
(`.github/workflows/deploy.yml`): it runs the tests, copies the project to the
server over SSH, rebuilds the containers and applies migrations.
The deploy step fails closed if `.env` is missing on the server - it never
starts the stack with default/placeholder secrets.

Add these **repository secrets once** (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `SSH_HOST` | server address (e.g. `10.10.10.50`) |
| `SSH_USER` | SSH user |
| `SSH_PASSWORD` | SSH password |

## First run

After the first deploy, open **`https://<domain>/setup`** to create the
postmaster (super admin) account - no account is pre-created.

## Manual deploy

```bash
HOST=it@10.10.10.50 ./deploy/deploy.sh
```

or manually on the server, in the project directory:

```bash
cp .env.example .env          # then edit the secrets inside
bash deploy/gen-certs.sh      # local CA + server certificate
docker compose up -d --build
```

Requirements: Docker + Compose plugin on the server. Internet is only needed
to pull images and pip packages the first time; afterwards everything runs on the LAN.

## HTTPS without internet

`deploy/gen-certs.sh` creates a local CA (`nginx/certs/ca.crt`) and a server
certificate covering `vexel-soft.dz`, `*.vexel-soft.dz` and the server IP.
Install `ca.crt` as a trusted root certificate on client machines.

## Mail (1 GB per mailbox, extendable)

```bash
./deploy/mailbox.sh add postmaster@vexel-soft.dz '<password>'      # quota 1G by default
./deploy/mailbox.sh add john@vexel-soft.dz '<password>' 2G         # custom quota
./deploy/mailbox.sh quota john@vexel-soft.dz 5G                    # extend later
./deploy/mailbox.sh list
./deploy/mailbox.sh del john@vexel-soft.dz
```

Webmail: `https://mail.vexel-soft.dz`.

## Hardware integration (POS)

- **Badge / barcode USB scanners**: act as keyboards - the kiosk page and the
  manual attendance page read them directly.
- **USB camera**: kiosk page scans QR / barcodes (Chromium `BarcodeDetector`).
- **PIN fallback**: kiosk accepts code + PIN when scanners or camera are down.
- **Fingerprint / face readers, turnstiles, any device**: post punches over HTTP:

```bash
curl -X POST https://vexel-soft.dz/api/device/punch \
  -H "Content-Type: application/json" \
  -H "X-Device-Key: <DEVICE_API_KEY from .env>" \
  -d '{"employee_code": "EMP-0001", "direction": "in"}'
```

See `biometric-bridge/` for a bridge example that connects a vendor SDK to this
API, and `usb-bridge/` for the Rust WebSocket bridge for legacy USB scanners.

- **Rotating QR / PIN fallback**: the kiosk shows a 15-second HMAC-SHA256 TOTP
  code (`/kiosk/qr`) and accepts code + PIN when scanners or camera are down.
- **Break & on-duty tracking**: kiosk endpoints for `break/start`,
  `break/end` (break seconds are deducted automatically) and `on-duty`
  missions. Kiosk browser tokens can be created in `/admin/kiosk-tokens`.

If the POS is down, employees can still punch from their phone (employee app)
or the postmaster can add a manual entry.

## Active Directory (optional)

In `.env`:

```
AD_SERVER=ldap://10.10.10.50
AD_DOMAIN=vexel-soft.dz
```

Users then log in with their AD credentials; a local account is created on
first login. Leave `AD_SERVER` empty to use only local accounts.

## Offline assets

All frontend assets are local files in `app/static/` (CSS, JS, SVG logos) - no
CDN, no web fonts, no third-party JS libraries.

For a fully air-gapped install, export the complete bundle on a machine with
internet + Docker:

```bash
# Linux build machine
./scripts/export-offline-bundle.sh
# Windows build machine (PowerShell)
.\scripts\export-offline-bundle.ps1
```

Copy `dist/` to a USB drive, then on the offline server:

```bash
./install.sh --offline
```

## Anchoring (optional, local only)

With the `anchor` profile running (`ANVIL_RPC_URL=http://anvil:8545` in `.env`),
the app anchors the audit-chain Merkle root on the local Anvil node every hour
(`ANCHOR_INTERVAL_SECS`, default 3600). No public RPC is ever used.

```bash
docker compose -f compose.tools.yml --profile anchor up -d anvil
```

## Backups (encrypted)

```bash
docker compose --profile backup up -d     # daily encrypted pg_dump, 14 days retention
```

Set `BACKUP_KEY` in `.env` (`openssl rand -hex 32`) - the backup profile refuses
to run without it. Restore one dump:

```bash
openssl enc -d -aes-256-cbc -pbkdf2 -in db_<stamp>.sql.gz.enc -pass env:BACKUP_KEY \
  | gunzip | docker compose exec -T db psql -U attendance -d attendance
```

Mail data lives in the `mail_data` / `mail_state` volumes; Anvil state in the
`anvil_data` volume.
