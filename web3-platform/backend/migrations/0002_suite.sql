-- Enterprise & institutional suite: RBAC, org mode, rostering, breaks,
-- leave management, punch regularization, kiosk fencing, webhooks.

-- ---------------------------------------------------------------- settings
CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT INTO settings (key, value) VALUES ('org_mode', 'corporate'); -- or 'academic'

-- ------------------------------------------------------------- departments
CREATE TABLE departments (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

-- ------------------------------------------------------------------- users
-- Roles: SuperAdmin | HRAdmin | DeptSupervisor | PayrollOfficer | Member
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,        -- sha256(salt|pbkdf2) handled by backend
    role          TEXT NOT NULL DEFAULT 'Member',
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Revocable bearer sessions (only the sha256 of the token is stored).
CREATE TABLE sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL
);
CREATE INDEX idx_sessions_user ON sessions (user_id);

-- ---------------------------------------------------------------- rostering
-- start/end in minutes since midnight; end < start means it crosses midnight.
CREATE TABLE shifts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    start_min   INTEGER NOT NULL,
    end_min     INTEGER NOT NULL,
    grace_min   INTEGER NOT NULL DEFAULT 10,
    target_min  INTEGER NOT NULL DEFAULT 480
);

CREATE TABLE shift_assignments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    shift_id    INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    date_from   TEXT NOT NULL,
    date_to     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_shift_assignments_employee ON shift_assignments (employee_id, date_from);

-- ---------------------------------------------- attendance extra columns
ALTER TABLE attendance ADD COLUMN break_start TEXT;   -- HH:MM
ALTER TABLE attendance ADD COLUMN break_end   TEXT;
ALTER TABLE attendance ADD COLUMN break_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attendance ADD COLUMN on_duty     INTEGER NOT NULL DEFAULT 0; -- mission / field visit
ALTER TABLE attendance ADD COLUMN overtime_regular INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attendance ADD COLUMN overtime_night   INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attendance ADD COLUMN overtime_weekend INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attendance ADD COLUMN overtime_approved INTEGER NOT NULL DEFAULT 0;
ALTER TABLE attendance ADD COLUMN late_minutes INTEGER NOT NULL DEFAULT 0;

-- ------------------------------------------------------------ leave engine
CREATE TABLE leave_types (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL UNIQUE,     -- annual | sick | emergency | parental | unpaid
    label_key      TEXT NOT NULL,            -- i18n key for the UI
    paid           INTEGER NOT NULL DEFAULT 1,
    annual_quota   INTEGER NOT NULL DEFAULT 30,
    accrual_per_month INTEGER NOT NULL DEFAULT 2
);
INSERT INTO leave_types (code, label_key, paid, annual_quota, accrual_per_month) VALUES
    ('annual',    'leave_annual',    1, 30, 2),
    ('sick',      'leave_sick',      1, 15, 1),
    ('emergency', 'leave_emergency', 1, 10, 1),
    ('parental',  'leave_parental',  1, 90, 0),
    ('unpaid',    'leave_unpaid',    0,  0, 0);

CREATE TABLE leave_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    type_id     INTEGER NOT NULL REFERENCES leave_types(id),
    date_from   TEXT NOT NULL,
    date_to     TEXT NOT NULL,
    days        INTEGER NOT NULL,
    reason      TEXT,
    status      TEXT NOT NULL DEFAULT 'pending', -- pending | approved | rejected
    decided_by  INTEGER REFERENCES users(id),
    decided_at  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_leave_requests_employee ON leave_requests (employee_id, date_from);

-- ------------------------------------------- punch regularization workflow
-- The original attendance row is never modified in place by this table;
-- an approved correction appends a signed audit entry and updates the row
-- while the raw punch stays in attendance + audit_log history.
CREATE TABLE punch_corrections (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    attendance_id  INTEGER NOT NULL REFERENCES attendance(id) ON DELETE CASCADE,
    employee_id    INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    requested_in   TEXT,
    requested_out  TEXT,
    reason         TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    decided_by     INTEGER REFERENCES users(id),
    decided_at     TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ------------------------------------------------------ kiosk fencing/tokens
CREATE TABLE kiosk_tokens (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    label      TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    is_active  INTEGER NOT NULL DEFAULT 1,
    last_seen  TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ------------------------------------------------------------- ERP webhooks
CREATE TABLE webhooks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    label      TEXT NOT NULL,
    url        TEXT NOT NULL,           -- must be a LAN address
    secret     TEXT NOT NULL,           -- sent as X-Vexel-Key
    event      TEXT NOT NULL DEFAULT 'punch', -- punch | leave | correction
    is_active  INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ------------------------------------------------------------------ backups
CREATE TABLE backups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    file       TEXT NOT NULL,
    bytes      INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
