# Vexel Web3 Attendance Platform

100% offline / LAN-only attendance platform:

- **Frontend** - React + TypeScript + Vite + Tailwind, offline PWA, any browser
  on the LAN (phone, tablet, PC). No dedicated terminal needed.
- **Backend** - Rust + Axum + SQLx, SQLite in WAL mode, hash-chained audit log,
  hourly Merkle roots anchored on a **local** EVM chain.
- **Contracts** - `AttendanceMerkleRegistry.sol` deployed to a local Foundry
  Anvil node (chain id 31337). No public RPC anywhere.
- **Hardware** - auto-detection of webcam (face, WASM model), WebAuthn
  fingerprint keys / Windows Hello / Touch ID, WebUSB/WebHID scanners, plus an
  optional USB bridge for legacy readers.

## Début - Quick start (beginner)

Windows (Docker Desktop) and Linux use the same core compose file; only the
launcher differs:

```bash
# Linux
./scripts/start-linux.sh        # add "usb" if the server has a USB scanner
# Windows (Docker Desktop, PowerShell)
.\scripts\start-windows.ps1
```

Or manually:

1. **Install Docker** on the server (already done on the LAN server) - the only
   prerequisite.
2. **Create the secrets file:**
   ```bash
   cd web3-platform
   cp .env.example .env
   # edit .env: replace CHANGE_ME_ADMIN_TOKEN with:  openssl rand -hex 32
   ```
   The stack refuses to start while placeholders remain.
3. **Start everything (single command):**
   ```bash
   docker compose up --build -d
   ```
4. **Open** `https://<server-ip>/` (or `https://vexel-soft.dz/` if your LAN DNS
   points there).
5. **Trust the LAN certificate** (needed once for camera, WebAuthn, WebUSB,
   WebHID):
   - On any device: open `http://<server-ip>/ca/root.crt` (plain HTTP works) and
     install it as a trusted root CA:
     - Android: Settings -> Security -> Install a certificate -> CA certificate.
     - iPhone/iPad: open the file, Settings -> Profile Downloaded -> Install, then
       Settings -> General -> About -> Certificate Trust Settings -> enable.
     - Windows: double-click -> Install Certificate -> Local Machine -> Trusted
       Root Certification Authorities.
     - Linux: `sudo cp root.crt /usr/local/share/ca-certificates/vexel.crt && sudo update-ca-certificates`.
6. **Enroll** an employee in the Enroll tab (face capture and/or fingerprint),
   then **punch** in the Kiosk tab.

## Verify

```bash
docker compose ps                      # services healthy
curl -k https://localhost/api/health    # {"status":"ok"}
docker run --rm -v "$PWD/contracts:/app" -w /app ghcr.io/foundry-rs/foundry:latest forge test -vvv
docker run --rm -v "$PWD/backend:/app" -w /app rust:1-bookworm cargo test
docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine sh -c "npm install --no-audit --no-fund && npm run build"
```

Or run the full automated check: `.opencode/commands/verify-all.md`
(`/verify-all` in OpenCode).

## Installation - one command

| Platform | Mode | Command |
|---|---|---|
| Linux | offline (USB bundle) | `cd attendance-airgapped-release && ./install.sh --offline` |
| Linux | online (fresh machine) | `./install.sh --online` |
| Linux | auto | `./install.sh` (offline bundle if present, else online if connected) |
| Windows | offline | `Expand-Archive attendance-offline-bundle.zip -DestinationPath release; cd release; .\install.ps1 -Mode offline` |
| Windows | online | `.\install.ps1 -Mode online` |
| Windows | auto | `.\install.ps1` |

The installer:

1. installs Docker if missing - offline from the bundled `.deb` packages
   (Linux) or the bundled Docker Desktop + WSL2 MSI (Windows), or online from
   the official apt repository / winget / official installer;
2. auto-detects your LAN IP, lets you confirm it, and writes `.env` with a
   random `ADMIN_TOKEN`;
3. opens firewall ports 80/443 on Windows, and optionally enables USB
   passthrough on Linux;
4. starts the stack and waits for the LAN HTTPS endpoint, then prints
   `https://<LAN_IP>/` and `http://<LAN_IP>/ca/root.crt`.

Bare-machine notes:

- **Ubuntu/Debian:** nothing else needed - the bundled packages cover Docker.
- **Windows:** enable WSL2 once (`dism /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux`
  and `VirtualMachinePlatform`, then reboot) before the offline installer.
- WASM/ONNX face models are **not downloaded automatically**: drop your
  `face_embedding.onnx` into `frontend/public/models/` before building/exporting
  so it gets baked into the image.

## Building the USB bundle (on a machine with internet)

```bash
# Linux build machine
./scripts/export-offline-bundle.sh                      # Docker installers bundled by default
./scripts/export-offline-bundle.sh --no-docker-engine   # images + project files only
./scripts/export-offline-bundle.sh --deb-arch arm64 --deb-distro ubuntu:jammy

# Windows build machine
.\scripts\export-offline-bundle.ps1
```

The exporter builds every image, saves them into
`dist/attendance-offline-bundle.tar.gz` (or `attendance-images.tar` on
Windows), downloads the official Docker installers, copies `install.sh` /
`install.ps1` into `dist/attendance-airgapped-release/`, and writes
`SHA256SUMS.txt`. Copy `dist/` to the USB drive, then run the installer on the
target machine - it verifies checksums, installs Docker offline if needed,
loads the images and starts the stack.

## Enterprise suite

| Feature | Endpoints / files |
|---|---|
| 5-tier RBAC (`SuperAdmin`, `HRAdmin`, `DeptSupervisor`, `PayrollOfficer`, `Member`) with department scoping | `rbac.rs`, `POST /api/auth/login`, `/api/admin/users` |
| Organization mode (`corporate` / `academic`) | `GET/PUT /api/admin/settings` |
| Shifts: fixed / overnight / flexible, grace, target hours | `/api/shifts`, `/api/shifts/assign` |
| Break tracking + on-duty missions + tiered overtime (regular/night/weekend) | `/api/attendance/break/start`, `/break/end`, `/on-duty`, `time_engine.rs` |
| Leave management (types, balances, approve/reject synced to ERP) | `/api/leaves`, `/api/leaves/{id}/decide` |
| Punch regularization (appends to the hash chain, raw history kept) | `/api/corrections`, `/api/corrections/{id}/decide` |
| LAN subnet fencing + authorized kiosk tokens | `fencing.rs`, `ALLOWED_CIDRS`, `/api/admin/kiosk-tokens` |
| Rotating TOTP QR (15 s window) + PIN fallback | `/api/kiosk/qr`, `totp.rs` |
| Casdoor OIDC SSO with PKCE, JIT linking, role-tag mapping, department scoping | `auth/oidc.rs`, `/api/auth/sso/login`, `/api/auth/sso/callback` |
| ERP connectors Dolibarr / Odoo with resilient outbox queue | `erp/`, `/api/admin/erp/test`, `/erp/import`, `/erp/outbox`, `/erp/retry` |
| Analytics: anomalies, department scorecards, WebSocket presence board | `/api/admin/analytics/anomalies`, `/scorecards`, `/ws/presence` |
| Localized exports: CSV (footer), XLSX (Arabic RTL sheet), print-ready HTML→PDF | `/api/admin/export.csv`, `/export.xlsx`, `/report/print` |
| Merkle certificate download per audit record | `/api/admin/merkle/certificate?index=N` |
| Scheduled AES-256-GCM encrypted backups (14-file retention) | `backups.rs`, `BACKUP_KEY`, `/data/backups` |

SSO and ERP secrets are stored AES-256-GCM encrypted in SQLite (key derived
from `ADMIN_TOKEN`) and always masked in API responses. SSO/ERP URLs must be
LAN addresses - the backend rejects public endpoints.

## Useful notes

- **Face model:** the in-browser face pipeline loads
  `frontend/public/models/face_embedding.onnx` at runtime. The binary model is
  not committed; drop your local ONNX model there before building to enable
  face capture (the UI degrades gracefully without it).
- **Contract address:** written by the `contract-deploy` service into the
  `contract_shared` volume, read by the backend anchor worker.
- **Anvil state:** persisted in the `anvil_data` volume - back it up together
  with the backend `backend_data` volume.
- **Anchor interval:** `ANCHOR_INTERVAL_SECS` in `.env` (default 3600 = hourly).
