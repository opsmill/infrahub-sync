-- Frozen account tables from before delegated roles. Loading these rows must precede store initialization.
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY, short_id TEXT NOT NULL UNIQUE, name TEXT, name_key TEXT, password_hash TEXT,
    administrator BOOLEAN NOT NULL DEFAULT FALSE, disabled BOOLEAN NOT NULL DEFAULT FALSE,
    environment_managed BOOLEAN NOT NULL DEFAULT FALSE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    password_changed_at TEXT NOT NULL, deleted_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS accounts_name_key
    ON accounts (name_key);
CREATE TABLE IF NOT EXISTS account_tokens (
    token_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
    created_at TEXT NOT NULL, expires_at TEXT, last_used_at TEXT,
    environment_managed BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS account_tokens_digest
    ON account_tokens (digest);
CREATE UNIQUE INDEX IF NOT EXISTS account_tokens_account_name
    ON account_tokens (account_id, name);
CREATE TABLE IF NOT EXISTS account_sessions (
    session_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, digest TEXT NOT NULL,
    created_at TEXT NOT NULL, last_used_at TEXT NOT NULL,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS account_sessions_digest
    ON account_sessions (digest);
CREATE INDEX IF NOT EXISTS account_sessions_account
    ON account_sessions (account_id);

INSERT INTO accounts VALUES
    ('acct_00000000000000000000000000000001', '00000001', 'admin', 'admin', 'legacy-hash', TRUE, FALSE, TRUE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', NULL),
    ('acct_00000000000000000000000000000002', '00000002', 'root', 'root', 'legacy-hash', TRUE, FALSE, FALSE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', NULL),
    ('acct_00000000000000000000000000000003', '00000003', 'worker', 'worker', NULL, FALSE, FALSE, TRUE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', NULL),
    ('acct_00000000000000000000000000000004', '00000004', 'ordinary', 'ordinary', 'legacy-hash', FALSE, FALSE, FALSE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', NULL),
    ('acct_00000000000000000000000000000005', '00000005', 'disabled', 'disabled', 'legacy-hash', FALSE, TRUE, FALSE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', NULL),
    ('acct_00000000000000000000000000000006', '00000006', NULL, NULL, NULL, FALSE, FALSE, FALSE, '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00');
INSERT INTO account_tokens VALUES
    ('old-token', 'acct_00000000000000000000000000000004', 'ci', 'd63918fd6a63de89c38e05416905623e8c82d6048697499f378feab500c91674', '2026-11-18T09:00:00+00:00', NULL, NULL, FALSE);
INSERT INTO account_sessions VALUES
    ('old-session', 'acct_00000000000000000000000000000004', 'fc5f3d429416841cb62c203d6575e288d2b18fa536100b42d9583ae827e3e4ac', '2026-11-18T09:00:00+00:00', '2026-11-18T09:00:00+00:00');

CREATE TABLE IF NOT EXISTS schedules (
    schedule_id TEXT PRIMARY KEY, name TEXT NOT NULL, config_id TEXT NOT NULL,
    registry_version INTEGER NOT NULL, cron TEXT NOT NULL, timezone TEXT NOT NULL DEFAULT 'UTC',
    write_target TEXT NOT NULL DEFAULT 'branch-review', write_when_left_out BOOLEAN NOT NULL DEFAULT FALSE,
    left_out_set_by TEXT, left_out_set_at TEXT, overlap_policy TEXT NOT NULL DEFAULT 'reject',
    start_late_by_at_most_seconds INTEGER NOT NULL DEFAULT 3600, state TEXT NOT NULL, state_reason TEXT,
    owner TEXT NOT NULL, consecutive_failures INTEGER NOT NULL DEFAULT 0, last_start_at TEXT,
    prefect_schedule_id TEXT, prefect_synced BOOLEAN NOT NULL DEFAULT FALSE, waiting_start_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

INSERT INTO schedules (schedule_id, name, config_id, registry_version, cron, write_target, state, owner, created_at, updated_at)
VALUES
('s-00000000000000000000000000000001','nightly','inventory',1,'0 2 * * *','branch-review','active','acct_00000000000000000000000000000003','2026-03-01T00:00:00+00:00','2026-03-01T00:00:00+00:00'),
('s-00000000000000000000000000000002','weekly','weekly-inventory',1,'0 2 * * 1','default-branch','paused','acct_00000000000000000000000000000003','2026-03-01T00:00:00+00:00','2026-03-01T00:00:00+00:00');
