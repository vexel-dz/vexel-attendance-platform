# AGENTS.md - web3-platform

Offline/LAN-only attendance platform: React PWA frontend, Rust/Axum backend with
SQLite (WAL), local Foundry Anvil chain anchoring Merkle roots of a hash-chained
audit log. Everything runs in Docker; nothing reaches the internet at runtime.

## Architecture map

| Layer | Where | Notes |
|---|---|---|
| Frontend | `frontend/` | React + TypeScript + Vite + Tailwind, built statically at image build time, served by nginx, offline PWA (`public/sw.js`). Trilingual FR/EN/AR with automatic RTL (`src/lib/i18n.ts`). Hardware auto-detection: `src/lib/hardware.ts` (camera / WebAuthn / WebUSB / WebHID), in-browser face pipeline `src/lib/face.ts` (ONNX WASM, models under `/models`). |
| Backend / DB | `backend/` | Rust + Axum 0.8 + SQLx 0.8, SQLite in WAL mode (`src/db.rs`), migrations embedded from `migrations/`, hash-chained audit log (`src/audit.rs`), Merkle tree + proofs (`src/merkle.rs`), REST + WebSocket presence (`src/routes/`). Enterprise modules: `rbac.rs` (5 roles), `time_engine.rs` (overnight shifts, grace, overtime tiers), `auth/oidc.rs` (Casdoor SSO), `erp/` (Dolibarr/Odoo + outbox), `settings.rs` (encrypted secrets), `fencing.rs` (LAN subnets), `backups.rs` (encrypted backups), `totp.rs` (kiosk QR). |
| Local Web3 / Contracts | `contracts/` | `AttendanceMerkleRegistry.sol` (append-only Merkle root registry) on a local Anvil node (`anvil` service, chain 31337). Deployed by the one-shot `contract-deploy` service; address lands in the shared volume. The alloy anchor worker (`backend/src/anchor.rs`) anchors hourly roots on-chain. |
| Attendance check-in flow | kiosk -> backend | Browser (any phone/PC/tablet) -> `POST /api/attendance/punch` -> SQLite row + audit hash chain entry -> WebSocket presence event -> receipt hash returned. Hourly: audit leaves -> Merkle root -> anchored on the local chain -> admin UI verifies proofs. |
| USB bridge | `../usb-bridge/` (repository root) | Optional Rust service (hidapi) streaming legacy scanner reports over `ws://<host>:8765`. |

## Port map

| Port | Service | Exposure |
|---|---|---|
| 80 / 443 | Caddy (LAN HTTPS, `tls internal`, `/root.crt` CA download) | LAN |
| 8545 | Anvil JSON-RPC | internal Docker network only |
| 3000 | Backend API + WS | internal (via Caddy) |
| 8765 | USB bridge WebSocket | LAN, only with `--profile usb-bridge` |

## Commands

```bash
# Stack (Linux / macOS / Windows Docker Desktop - the core file is OS-agnostic)
docker compose up --build -d                # build & start everything
docker compose ps                          # status
docker compose logs -f backend             # logs
docker compose down                        # stop (volumes persist)

# Linux host with a USB fingerprint scanner attached to the server
docker compose -f docker-compose.yml -f docker-compose.linux-usb.yml --profile usb-bridge up -d

# Convenience launchers
./scripts/start-linux.sh        # or: ./scripts/start-linux.sh usb
.\scripts\start-windows.ps1     # Docker Desktop (WebUSB/WebHID instead of the bridge)

# Unified installer (offline air-gapped or online fresh install)
./install.sh                   # --offline | --online | auto
.\install.ps1 -Mode offline     # offline | online | auto

# Air-gapped USB bundle
./scripts/export-offline-bundle.sh     # on a machine with internet
.\scripts\export-offline-bundle.ps1

# Contracts (inside the foundry image, no local toolchain needed)
docker run --rm -v "$PWD/contracts:/app" -w /app ghcr.io/foundry-rs/foundry:latest forge test -vvv
docker run --rm -v "$PWD/contracts:/app" -w /app ghcr.io/foundry-rs/foundry:latest forge build

# Backend
docker build -t vexel-backend ./backend
docker run --rm -v "$PWD/backend:/app" -w /app rust:1-bookworm cargo test

# Frontend
docker build -t vexel-frontend ./frontend
docker run --rm -v "$PWD/frontend:/app" -w /app node:22-alpine sh -c "npm install --no-audit --no-fund && npm run build"

# Full offline verification
/verify-docker-offline   # in OpenCode, or run .opencode/commands/verify-docker-offline.md
```

## Strict rules

1. **Offline/LAN only.** No runtime internet calls: no CDN scripts/styles/fonts,
   no public RPC endpoints, no remote telemetry. Web3 targets the local Anvil
   node only (`http://anvil:8545`). Assets and WASM/ONNX models are bundled into
   the images at build time. Only the installer's *online* mode
   (`install.sh --online`, `install.ps1 -Mode online`) or a explicit build/export
   step may use the internet - the running stack never does.
2. **Secrets fail closed.** Never commit `.env`, private keys or real
   certificates. Placeholders (`CHANGE_ME...`) must abort startup. Only the
   well-known Anvil dev keys may appear in `.env.example`, clearly marked as
   public test keys.
3. **Live verification is mandatory** after changes: `docker compose config`,
   `forge test`, `cargo test`, frontend build, and the zero-external-URL scan.
   Report exact command output, never assumptions.
4. **Deterministic local chain.** Never change the chain id (31337) or add
   public RPCs. Anvil state lives in the `anvil_data` volume - treat it as data
   to preserve.
5. **Images are air-gappable.** Any new dependency must be installable at build
   time and then work fully offline (`docker save` export documented in README).
6. **Trilingual UI only.** Every user-visible string goes through `t()` from
   `frontend/src/lib/i18n.ts` (English, French, Arabic). Arabic must set
   `dir="rtl"` automatically - never hardcode LTR layout assumptions. No web
   fonts: only the local system font stack (which includes Arabic-capable
   fonts). Check every new screen in all three languages, RTL included.
7. **SSO/ERP endpoints stay on the LAN.** `fencing::is_lan_url` must reject
   public hosts; never relax it without an explicit admin opt-in. ERP/SSO
   secrets are AES-256-GCM encrypted with a key derived from `ADMIN_TOKEN`
   and must always be masked in API responses.
8. **The raw punch history is append-only.** Corrections, regularizations and
   overrides append to the audit chain; never delete or rewrite original rows.
