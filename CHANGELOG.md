# Changelog

## 1.0.0 - 2026-12-17
First complete release of the Vexel Soft attendance platform.

### Platform
- FastAPI portal (postmaster / manager / employee roles), employee web app on
  `pointage.vexel-soft.dz`, Postgres 16, nginx reverse proxy with local HTTPS,
  docker-mailserver + Roundcube webmail, Netdata monitoring, LAN DNS (dnsmasq).
- Three languages: FR / EN / AR (RTL), VEXEL SOFT branding, light/dark theme.

### Attendance
- Self-service punch (face, fingerprint, badge QR + password, PIN), terminal
  kiosk (camera QR, face, fingerprint HID), multiple sessions per day,
  Auto / Check-in / Check-out modes, live wall, badges with QR.
- Reports with hours, late, overtime, expected vs worked, PDF statement,
  CSV export, payroll CSV and payslip PDF.

### Identity & security
- Face identification (OpenCV LBPH, no images stored), WebAuthn fingerprints,
  PINs, ZKTeco device PINs, 2FA (TOTP), rate limiting, CSRF origin guard,
  local CA HTTPS, audit log, per-employee data export.

### Hardware
- Universal bridge (auto/serial/TCP/file/HID) as script or server container,
  ZKTeco ADMS push, device API with keys, device registry page,
  USB reader check script with driver detection.

### Administration
- Employees, shifts, leaves with approvals and calendar, holidays, overtime
  approval, users & roles, devices, assistant, mailbox quotas, mailbox API.

### Operations
- Alembic migrations, test suite + CI, backup container, restore test,
  rollback script, offline image export, log rotation, Makefile.
