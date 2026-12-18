-- SSO links and the ERP sync outbox.

ALTER TABLE users ADD COLUMN sso_subject TEXT;

CREATE TABLE sso_links (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    subject  TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (provider, subject)
);

-- Outbound ERP events are queued here so biometric check-ins never block on
-- an unreachable ERP server. The worker retries with exponential backoff.
CREATE TABLE erp_sync_outbox (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    event           TEXT NOT NULL,          -- attendance | leave | employee
    payload         TEXT NOT NULL,          -- JSON
    status          TEXT NOT NULL DEFAULT 'pending', -- pending | sent | failed
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    next_attempt_at TEXT NOT NULL DEFAULT (datetime('now')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    sent_at         TEXT
);
CREATE INDEX idx_outbox_status ON erp_sync_outbox (status, next_attempt_at);
