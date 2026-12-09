-- The tables of a product database that Infrahub Sync 3.0.0a6 created on SQLite (spec 031, T268).
-- 3.0.0a7 (commit a14806269, published with no tag) creates the same tables. Neither has an adapter table.
-- Generated once with the store of tag 3.0.0a6; the statements are those of its sqlite_master.
CREATE TABLE product_runs (
    run_id TEXT PRIMARY KEY, operation TEXT NOT NULL, configuration_reference TEXT NOT NULL,
    actor TEXT, audit_links TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    phase TEXT NOT NULL, outcome TEXT, summary TEXT NOT NULL, results TEXT NOT NULL,
    reconciliation_required BOOLEAN NOT NULL DEFAULT FALSE,
    config_id TEXT, registry_version INTEGER, package_checksum TEXT, destination_branch TEXT,
    approved_by TEXT, approved_at TEXT, approved_checksum TEXT, approval_reason TEXT,
    trigger_type TEXT NOT NULL DEFAULT 'manual', schedule_id TEXT, scheduled_start_at TEXT
);
CREATE TABLE artifact_refs (
    run_id TEXT NOT NULL, artifact_id TEXT NOT NULL, kind TEXT NOT NULL, media_type TEXT NOT NULL,
    digest TEXT NOT NULL, size INTEGER NOT NULL, object_key TEXT NOT NULL UNIQUE,
    manifest_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT, published INTEGER NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'public',
    PRIMARY KEY (run_id, artifact_id), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE configuration_baselines (
    config_id TEXT PRIMARY KEY, source_row_counts TEXT NOT NULL,
    runs_since_full_extract INTEGER NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE mutation_receipts (
    receipt_id TEXT PRIMARY KEY, actor TEXT NOT NULL, key_digest TEXT NOT NULL,
    operation TEXT NOT NULL, target_run_id TEXT, request_fingerprint TEXT NOT NULL,
    reason TEXT, resource_kind TEXT NOT NULL DEFAULT 'run', resource_id TEXT NOT NULL, run_id TEXT, prefect_key TEXT,
    state TEXT NOT NULL, response_status INTEGER, response_body TEXT, flow_run_id TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE (actor, key_digest)
);
CREATE TABLE prefect_executions (
    run_id TEXT NOT NULL, flow_run_id TEXT NOT NULL, deployment_id TEXT, purpose TEXT NOT NULL,
    attempt INTEGER NOT NULL, last_observed_state TEXT, last_observed_at TEXT, submitted_at TEXT,
    claimed_at TEXT, claiming_worker_id TEXT, stalled_at TEXT, cancellation_requested_at TEXT,
    cancellation_recovery_deadline_at TEXT, cancellation_receipt_id TEXT, cancellation_acknowledged_at TEXT,
    terminal_at TEXT, terminal_state TEXT, terminal_outcome TEXT, position INTEGER NOT NULL,
    mutation_receipt_id TEXT UNIQUE, source_read TEXT, destination_read TEXT, apply_progress TEXT,
    plan_step TEXT,
    PRIMARY KEY (run_id, flow_run_id), FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (mutation_receipt_id) REFERENCES mutation_receipts(receipt_id)
);
CREATE UNIQUE INDEX prefect_executions_run_position
    ON prefect_executions (run_id, position);
CREATE UNIQUE INDEX prefect_executions_run_purpose_attempt
    ON prefect_executions (run_id, purpose, attempt);
CREATE TABLE write_admissions (
    run_id TEXT PRIMARY KEY, receipt_id TEXT NOT NULL UNIQUE, operation TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (receipt_id) REFERENCES mutation_receipts(receipt_id)
);
CREATE TABLE resume_admissions (
    run_id TEXT NOT NULL, resume_number INTEGER NOT NULL, receipt_id TEXT NOT NULL UNIQUE,
    PRIMARY KEY (run_id, resume_number), FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (receipt_id) REFERENCES mutation_receipts(receipt_id)
);
CREATE TABLE audit_events (
    event_id TEXT PRIMARY KEY, run_id TEXT, actor TEXT NOT NULL, operation TEXT NOT NULL,
    reason TEXT, outcome TEXT NOT NULL, created_at TEXT NOT NULL,
    event_type TEXT, config_id TEXT, registry_version INTEGER, branch TEXT, details TEXT
);
CREATE INDEX audit_events_run_created
    ON audit_events (run_id, created_at);
CREATE INDEX audit_events_created
    ON audit_events (created_at, event_id);
CREATE TABLE audit_event_resources (
    event_id TEXT NOT NULL, kind TEXT NOT NULL, resource_id TEXT NOT NULL,
    PRIMARY KEY (event_id, kind, resource_id), FOREIGN KEY (event_id) REFERENCES audit_events(event_id)
);
CREATE INDEX audit_event_resources_kind_resource
    ON audit_event_resources (kind, resource_id);
CREATE TABLE configurations (
    config_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT
);
CREATE TABLE configuration_versions (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, package_checksum TEXT NOT NULL,
    declared_content TEXT NOT NULL, created_at TEXT NOT NULL,
    registered_by TEXT, registration_reason TEXT,
    PRIMARY KEY (config_id, registry_version),
    FOREIGN KEY (config_id) REFERENCES configurations(config_id)
);
CREATE UNIQUE INDEX configuration_versions_checksum
    ON configuration_versions (config_id, package_checksum);
CREATE TABLE configuration_versions_unvalidated (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL,
    PRIMARY KEY (config_id, registry_version),
    FOREIGN KEY (config_id, registry_version) REFERENCES configuration_versions(config_id, registry_version)
);
CREATE TABLE accounts (
    account_id TEXT PRIMARY KEY, short_id TEXT NOT NULL UNIQUE, name TEXT, name_key TEXT, password_hash TEXT,
    administrator BOOLEAN NOT NULL DEFAULT FALSE, disabled BOOLEAN NOT NULL DEFAULT FALSE,
    environment_managed BOOLEAN NOT NULL DEFAULT FALSE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    password_changed_at TEXT NOT NULL, deleted_at TEXT
);
CREATE UNIQUE INDEX accounts_name_key
    ON accounts (name_key);
CREATE TABLE account_tokens (
    token_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
    created_at TEXT NOT NULL, expires_at TEXT, last_used_at TEXT,
    environment_managed BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
CREATE UNIQUE INDEX account_tokens_digest
    ON account_tokens (digest);
CREATE UNIQUE INDEX account_tokens_account_name
    ON account_tokens (account_id, name);
CREATE TABLE account_sessions (
    session_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, digest TEXT NOT NULL,
    created_at TEXT NOT NULL, last_used_at TEXT NOT NULL,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);
CREATE UNIQUE INDEX account_sessions_digest
    ON account_sessions (digest);
CREATE INDEX account_sessions_account
    ON account_sessions (account_id);
CREATE TABLE sign_in_attempts (
    name_key TEXT PRIMARY KEY, failed_count INTEGER NOT NULL, window_started_at TEXT NOT NULL,
    refused_until TEXT
);
CREATE TABLE bootstrap_record (
    record_id INTEGER PRIMARY KEY CHECK (record_id = 1), sync_version TEXT NOT NULL,
    work_pool TEXT NOT NULL, completed_at TEXT NOT NULL
);
CREATE TABLE schedules (
    schedule_id TEXT PRIMARY KEY, name TEXT NOT NULL, config_id TEXT NOT NULL,
    registry_version INTEGER NOT NULL, cron TEXT NOT NULL, timezone TEXT NOT NULL DEFAULT 'UTC',
    write_target TEXT NOT NULL DEFAULT 'branch-review', write_when_left_out BOOLEAN NOT NULL DEFAULT FALSE,
    left_out_set_by TEXT, left_out_set_at TEXT, overlap_policy TEXT NOT NULL DEFAULT 'reject',
    start_late_by_at_most_seconds INTEGER NOT NULL DEFAULT 3600, state TEXT NOT NULL, state_reason TEXT,
    owner TEXT NOT NULL, consecutive_failures INTEGER NOT NULL DEFAULT 0, last_start_at TEXT,
    prefect_schedule_id TEXT, prefect_synced BOOLEAN NOT NULL DEFAULT FALSE, waiting_start_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE schedule_branches (
    run_id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL, branch TEXT NOT NULL, proposed_change_id TEXT,
    state TEXT NOT NULL, replaced_by_run_id TEXT, created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (schedule_id) REFERENCES schedules(schedule_id)
);
CREATE TABLE stored_credentials (
    credential_id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '',
    current_revision INTEGER NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE stored_credential_revisions (
    credential_id TEXT NOT NULL, revision INTEGER NOT NULL, fields TEXT NOT NULL, key_id TEXT NOT NULL,
    nonce TEXT NOT NULL, ciphertext TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (credential_id, revision),
    FOREIGN KEY (credential_id) REFERENCES stored_credentials(credential_id)
);
CREATE TABLE configuration_version_credentials (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, block TEXT NOT NULL, credential_name TEXT NOT NULL,
    PRIMARY KEY (config_id, registry_version, block),
    FOREIGN KEY (config_id, registry_version) REFERENCES configuration_versions(config_id, registry_version)
);
CREATE TABLE run_credential_uses (
    run_id TEXT NOT NULL, flow_run_id TEXT NOT NULL, stage TEXT NOT NULL, block TEXT NOT NULL,
    credential_id TEXT NOT NULL, credential_name TEXT NOT NULL, revision INTEGER NOT NULL, released_at TEXT NOT NULL,
    PRIMARY KEY (run_id, flow_run_id, block), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE automatic_resumes (
    run_id TEXT NOT NULL, interrupted_flow_run_id TEXT NOT NULL, cause TEXT NOT NULL, worker_name TEXT,
    state TEXT NOT NULL, decision TEXT, reason TEXT, reason_detail TEXT, operations_not_checked INTEGER,
    start_after INTEGER, check_flow_run_id TEXT, resume_flow_run_id TEXT, decided_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, interrupted_flow_run_id),
    FOREIGN KEY (run_id, interrupted_flow_run_id) REFERENCES prefect_executions(run_id, flow_run_id)
);
CREATE INDEX product_runs_started ON product_runs (started_at, run_id);
CREATE INDEX product_runs_config_started ON product_runs (config_id, started_at, run_id);
CREATE INDEX product_runs_binding_started ON product_runs (config_id, registry_version, started_at, run_id);
CREATE INDEX product_runs_binding_applied ON product_runs (config_id, registry_version, finished_at, run_id) WHERE phase = 'applied';
CREATE INDEX configurations_created ON configurations (created_at, config_id);
CREATE INDEX product_runs_schedule_started ON product_runs (schedule_id, started_at, run_id);
CREATE INDEX automatic_resumes_open ON automatic_resumes (state) WHERE state <> 'ended';
CREATE UNIQUE INDEX configurations_name_unique ON configurations (name);
CREATE UNIQUE INDEX product_runs_schedule_start ON product_runs (schedule_id, scheduled_start_at);
CREATE UNIQUE INDEX schedules_name_not_deleted ON schedules (name) WHERE state <> 'deleted';
CREATE UNIQUE INDEX schedules_config_not_deleted ON schedules (config_id) WHERE state <> 'deleted';
CREATE INDEX configuration_version_credentials_name ON configuration_version_credentials (credential_name);
CREATE TRIGGER mutation_receipts_resource_kinds_insert
BEFORE INSERT ON mutation_receipts
FOR EACH ROW WHEN NOT (
    (NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL)
    OR (NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential') AND NEW.run_id IS NULL
        AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)
)
BEGIN SELECT RAISE(ABORT, 'mutation receipt resource identity is inconsistent'); END;
CREATE TRIGGER mutation_receipts_resource_kinds_update
BEFORE UPDATE ON mutation_receipts
FOR EACH ROW WHEN NOT (
    (NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL)
    OR (NEW.resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential') AND NEW.run_id IS NULL
        AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)
)
BEGIN SELECT RAISE(ABORT, 'mutation receipt resource identity is inconsistent'); END;
CREATE TRIGGER product_runs_configuration_binding_insert
BEFORE INSERT ON product_runs
WHEN NOT (
    (NEW.config_id IS NULL AND NEW.registry_version IS NULL AND NEW.package_checksum IS NULL)
    OR (NEW.config_id IS NOT NULL AND NEW.registry_version IS NOT NULL AND NEW.package_checksum IS NOT NULL)
)
BEGIN
    SELECT RAISE(ABORT, 'product_runs configuration-binding columns must be all NULL or all NOT NULL');
END;
CREATE TRIGGER product_runs_configuration_binding_update
BEFORE UPDATE ON product_runs
WHEN NOT (
    (NEW.config_id IS NULL AND NEW.registry_version IS NULL AND NEW.package_checksum IS NULL)
    OR (NEW.config_id IS NOT NULL AND NEW.registry_version IS NOT NULL AND NEW.package_checksum IS NOT NULL)
)
BEGIN
    SELECT RAISE(ABORT, 'product_runs configuration-binding columns must be all NULL or all NOT NULL');
END;
