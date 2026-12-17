# Vexel Soft · Attendance Platform

Employee attendance platform for the LAN: auth, employee management,
check-in/check-out, manual entries, leave management, period reports with PDF
statements and CSV export, company webmail, and server monitoring.
UI in **FR / EN / AR** (Arabic is RTL), branded VEXEL SOFT.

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
| `backup` | postgres:16-alpine | Daily DB backups (`--profile backup`) |

No Rust, no external CDN, no web fonts: the frontend is plain HTML/CSS/JS served locally.

## Domains

Main domain: **vexel-soft.dz** (resolved on the LAN).

| URL | Service |
|---|---|
| `https://vexel-soft.dz` | Attendance portal (postmaster / admin) |
| `https://pointage.vexel-soft.dz` | Employee app (check-in / check-out) |
| `https://mail.vexel-soft.dz` | Webmail (Roundcube) |
| `https://netdata.vexel-soft.dz` | Monitoring (Netdata) |

Point these names to the server IP (`10.10.10.50`) in your LAN DNS or hosts files.

## One-click deploy from GitHub

Push to `main` and GitHub Actions deploys automatically
(`.github/workflows/deploy.yml`): it runs the tests, copies the project to the
server over SSH, rebuilds the containers and applies migrations.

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

See `biometric-bridge/` for a bridge example that connects a vendor SDK to this API.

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
CDN, no web fonts, no third-party JS libraries. For a fully offline install,
export the Docker images on a machine with internet:

```bash
docker compose build
bash deploy/export-images.sh
# copy deploy/images/ to the server, then:
for f in deploy/images/*.tar; do sudo docker load -i "$f"; done
docker compose up -d --no-build
```

## Backups

```bash
docker compose --profile backup up -d     # daily pg_dump, 14 days retention
# mail data lives in the mail_data / mail_state volumes
```
