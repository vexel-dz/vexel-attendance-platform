-- Initial schema: employees, attendance, hash-chained audit log, on-chain anchors.

CREATE TABLE employees (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    full_name           TEXT NOT NULL,
    department          TEXT,
    face_embedding      BLOB,             -- local WASM model output (never an image)
    fingerprint_template TEXT,            -- opaque template, vendor-specific
    webauthn_credentials TEXT,             -- JSON array of credential ids
    is_active           INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE attendance (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id     INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    direction       TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    source          TEXT NOT NULL DEFAULT 'kiosk',  -- kiosk | enroll | api
    worked_seconds  INTEGER,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_attendance_employee_day ON attendance (employee_id, created_at);

-- Append-only hash chain: hash = sha256(prev_hash | at | action | detail)
CREATE TABLE audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL DEFAULT (datetime('now')),
    actor     TEXT,
    action    TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT '',
    prev_hash TEXT NOT NULL,
    hash      TEXT NOT NULL UNIQUE
);

-- One row per Merkle root anchored on the local EVM chain.
CREATE TABLE anchors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    merkle_root TEXT NOT NULL,
    leaf_count  INTEGER NOT NULL,
    last_id     INTEGER NOT NULL,   -- last audit_log id covered by this anchor
    tx_hash     TEXT,
    anchored_at TEXT NOT NULL DEFAULT (datetime('now'))
);
