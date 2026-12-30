-- The schema of a PostgreSQL product database made by Infrahub Sync 3.0.0a8.
-- These are the statements that the store of the tag 3.0.0a8 runs on an empty database: the schema
-- text of infrahub_sync/product_store/store.py, then its indexes and its checks. Do not update this
-- file with the schema of a later build.
CREATE TABLE IF NOT EXISTS product_runs (
    run_id TEXT PRIMARY KEY, operation TEXT NOT NULL, configuration_reference TEXT NOT NULL,
    actor TEXT, audit_links TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    phase TEXT NOT NULL, outcome TEXT, summary TEXT NOT NULL, results TEXT NOT NULL,
    reconciliation_required BOOLEAN NOT NULL DEFAULT FALSE,
    config_id TEXT, registry_version INTEGER, configuration_checksum TEXT, destination_branch TEXT,
    trigger_type TEXT NOT NULL DEFAULT 'manual', schedule_id TEXT, scheduled_start_at TEXT
);
CREATE TABLE IF NOT EXISTS artifact_refs (
    run_id TEXT NOT NULL, artifact_id TEXT NOT NULL, kind TEXT NOT NULL, media_type TEXT NOT NULL,
    digest TEXT NOT NULL, size INTEGER NOT NULL, object_key TEXT NOT NULL UNIQUE,
    manifest_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT, published INTEGER NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'public',
    PRIMARY KEY (run_id, artifact_id), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE IF NOT EXISTS configuration_baselines (
    config_id TEXT PRIMARY KEY, source_row_counts TEXT NOT NULL,
    runs_since_full_extract INTEGER NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mutation_receipts (
    receipt_id TEXT PRIMARY KEY, actor TEXT NOT NULL, key_digest TEXT NOT NULL,
    operation TEXT NOT NULL, target_run_id TEXT, request_fingerprint TEXT NOT NULL,
    reason TEXT, resource_kind TEXT NOT NULL DEFAULT 'run', resource_id TEXT NOT NULL, run_id TEXT, prefect_key TEXT,
    state TEXT NOT NULL, response_status INTEGER, response_body TEXT, flow_run_id TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE (actor, key_digest)
);
CREATE TABLE IF NOT EXISTS prefect_executions (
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
CREATE UNIQUE INDEX IF NOT EXISTS prefect_executions_run_position
    ON prefect_executions (run_id, position);
CREATE UNIQUE INDEX IF NOT EXISTS prefect_executions_run_purpose_attempt
    ON prefect_executions (run_id, purpose, attempt);
CREATE TABLE IF NOT EXISTS execution_release_claims (
    run_id TEXT NOT NULL, flow_run_id TEXT NOT NULL, verifier TEXT NOT NULL,
    PRIMARY KEY (run_id, flow_run_id),
    FOREIGN KEY (run_id, flow_run_id) REFERENCES prefect_executions(run_id, flow_run_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS write_admissions (
    run_id TEXT PRIMARY KEY, receipt_id TEXT NOT NULL UNIQUE, operation TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (receipt_id) REFERENCES mutation_receipts(receipt_id)
);
CREATE TABLE IF NOT EXISTS resume_admissions (
    run_id TEXT NOT NULL, resume_number INTEGER NOT NULL, receipt_id TEXT NOT NULL UNIQUE,
    PRIMARY KEY (run_id, resume_number), FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (receipt_id) REFERENCES mutation_receipts(receipt_id)
);
CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY, run_id TEXT, actor TEXT NOT NULL, operation TEXT NOT NULL,
    reason TEXT, outcome TEXT NOT NULL, created_at TEXT NOT NULL,
    event_type TEXT, config_id TEXT, registry_version INTEGER, branch TEXT, details TEXT
);
CREATE INDEX IF NOT EXISTS audit_events_run_created
    ON audit_events (run_id, created_at);
CREATE INDEX IF NOT EXISTS audit_events_created
    ON audit_events (created_at, event_id);
CREATE TABLE IF NOT EXISTS audit_event_resources (
    event_id TEXT NOT NULL, kind TEXT NOT NULL, resource_id TEXT NOT NULL,
    PRIMARY KEY (event_id, kind, resource_id), FOREIGN KEY (event_id) REFERENCES audit_events(event_id)
);
CREATE INDEX IF NOT EXISTS audit_event_resources_kind_resource
    ON audit_event_resources (kind, resource_id);
CREATE TABLE IF NOT EXISTS configurations (
    config_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, name TEXT
);
CREATE TABLE IF NOT EXISTS configuration_versions (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, configuration_checksum TEXT NOT NULL,
    declared_content TEXT NOT NULL, created_at TEXT NOT NULL,
    registered_by TEXT, registration_reason TEXT,
    PRIMARY KEY (config_id, registry_version),
    FOREIGN KEY (config_id) REFERENCES configurations(config_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS configuration_versions_checksum
    ON configuration_versions (config_id, configuration_checksum);
CREATE TABLE IF NOT EXISTS configuration_versions_unvalidated (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL,
    PRIMARY KEY (config_id, registry_version),
    FOREIGN KEY (config_id, registry_version) REFERENCES configuration_versions(config_id, registry_version)
);
CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY, short_id TEXT NOT NULL UNIQUE, name TEXT, name_key TEXT, password_hash TEXT,
    administrator BOOLEAN NOT NULL DEFAULT FALSE, disabled BOOLEAN NOT NULL DEFAULT FALSE,
    environment_managed BOOLEAN NOT NULL DEFAULT FALSE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    password_changed_at TEXT NOT NULL, deleted_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS accounts_name_key
    ON accounts (name_key);
CREATE TABLE IF NOT EXISTS account_roles (
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    role TEXT NOT NULL CHECK (role IN ('configuration-manager', 'adapter-manager', 'credential-manager',
                                       'account-manager')),
    PRIMARY KEY (account_id, role)
);
CREATE TABLE IF NOT EXISTS account_custody (
    account_id TEXT PRIMARY KEY REFERENCES accounts(account_id),
    custodian_id TEXT NOT NULL REFERENCES accounts(account_id)
);
CREATE TABLE IF NOT EXISTS account_prior_custodians (
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    custodian_id TEXT NOT NULL REFERENCES accounts(account_id),
    PRIMARY KEY (account_id, custodian_id)
);
CREATE TABLE IF NOT EXISTS account_role_requests (
    request_id TEXT PRIMARY KEY, requester_id TEXT NOT NULL REFERENCES accounts(account_id),
    target_id TEXT NOT NULL REFERENCES accounts(account_id), role TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('grant', 'revoke')),
    state TEXT NOT NULL CHECK (state IN ('pending', 'approved', 'declined')),
    created_at TEXT NOT NULL, decider_id TEXT REFERENCES accounts(account_id), decided_at TEXT
);
CREATE INDEX IF NOT EXISTS role_requests_requester ON account_role_requests(requester_id, request_id);
CREATE INDEX IF NOT EXISTS role_requests_target ON account_role_requests(target_id, state);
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
CREATE TABLE IF NOT EXISTS sign_in_attempts (
    name_key TEXT PRIMARY KEY, failed_count INTEGER NOT NULL, window_started_at TEXT NOT NULL,
    refused_until TEXT
);
CREATE TABLE IF NOT EXISTS bootstrap_record (
    record_id INTEGER PRIMARY KEY CHECK (record_id = 1), sync_version TEXT NOT NULL,
    work_pool TEXT NOT NULL, completed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedules (
    schedule_id TEXT PRIMARY KEY, name TEXT NOT NULL, config_id TEXT NOT NULL,
    registry_version INTEGER NOT NULL, cron TEXT NOT NULL, timezone TEXT NOT NULL DEFAULT 'UTC',
    operation TEXT NOT NULL DEFAULT 'sync', write_target TEXT NOT NULL DEFAULT 'branch-review', write_when_left_out BOOLEAN NOT NULL DEFAULT FALSE,
    left_out_set_by TEXT, left_out_set_at TEXT, overlap_policy TEXT NOT NULL DEFAULT 'reject',
    start_late_by_at_most_seconds INTEGER NOT NULL DEFAULT 3600, state TEXT NOT NULL, state_reason TEXT,
    owner TEXT NOT NULL, consecutive_failures INTEGER NOT NULL DEFAULT 0, last_start_at TEXT,
    prefect_schedule_id TEXT, prefect_synced BOOLEAN NOT NULL DEFAULT FALSE, waiting_start_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedule_branches (
    run_id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL, branch TEXT NOT NULL, proposed_change_id TEXT,
    state TEXT NOT NULL, replaced_by_run_id TEXT, created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES product_runs(run_id),
    FOREIGN KEY (schedule_id) REFERENCES schedules(schedule_id)
);
CREATE TABLE IF NOT EXISTS stored_credentials (
    credential_id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '',
    current_revision INTEGER NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stored_credential_revisions (
    credential_id TEXT NOT NULL, revision INTEGER NOT NULL, fields TEXT NOT NULL, key_id TEXT NOT NULL,
    nonce TEXT NOT NULL, ciphertext TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (credential_id, revision),
    FOREIGN KEY (credential_id) REFERENCES stored_credentials(credential_id)
);
CREATE TABLE IF NOT EXISTS configuration_version_credentials (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, block TEXT NOT NULL, credential_name TEXT NOT NULL,
    PRIMARY KEY (config_id, registry_version, block),
    FOREIGN KEY (config_id, registry_version) REFERENCES configuration_versions(config_id, registry_version)
);
CREATE TABLE IF NOT EXISTS run_credential_uses (
    run_id TEXT NOT NULL, flow_run_id TEXT NOT NULL, stage TEXT NOT NULL, block TEXT NOT NULL,
    credential_id TEXT NOT NULL, credential_name TEXT NOT NULL, revision INTEGER NOT NULL, released_at TEXT NOT NULL,
    PRIMARY KEY (run_id, flow_run_id, block), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE IF NOT EXISTS automatic_resumes (
    run_id TEXT NOT NULL, interrupted_flow_run_id TEXT NOT NULL, cause TEXT NOT NULL, worker_name TEXT,
    state TEXT NOT NULL, decision TEXT, reason TEXT, reason_detail TEXT, operations_not_checked INTEGER,
    start_after INTEGER, check_flow_run_id TEXT, resume_flow_run_id TEXT, decided_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, interrupted_flow_run_id),
    FOREIGN KEY (run_id, interrupted_flow_run_id) REFERENCES prefect_executions(run_id, flow_run_id)
);
CREATE TABLE IF NOT EXISTS adapter_versions (
    adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    declaration TEXT NOT NULL, sync_versions TEXT NOT NULL,
    libraries TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('api')),
    state TEXT NOT NULL CHECK (state IN ('registered', 'removed')),
    registered_by TEXT NOT NULL, registered_at TEXT NOT NULL, removed_by TEXT, removed_at TEXT,
    adapter_source_name TEXT NOT NULL, adapter_source_address TEXT NOT NULL, git_reference TEXT NOT NULL,
    directory TEXT NOT NULL, git_commit TEXT NOT NULL,
    lock_sha256 TEXT NOT NULL CHECK (length(lock_sha256) = 64),
    PRIMARY KEY (adapter_name, adapter_version),
    CHECK ((state = 'registered' AND removed_by IS NULL AND removed_at IS NULL)
        OR (state = 'removed' AND removed_by IS NOT NULL AND removed_at IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS configuration_version_adapters (
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, role TEXT NOT NULL,
    adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL, validated_at TEXT NOT NULL,
    PRIMARY KEY (config_id, registry_version, role, adapter_version),
    FOREIGN KEY (config_id, registry_version) REFERENCES configuration_versions(config_id, registry_version),
    FOREIGN KEY (adapter_name, adapter_version) REFERENCES adapter_versions(adapter_name, adapter_version)
);
CREATE TABLE IF NOT EXISTS run_adapter_uses (
    run_id TEXT NOT NULL, role TEXT NOT NULL, adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64), recorded_at TEXT NOT NULL,
    git_commit TEXT, lock_sha256 TEXT CHECK (lock_sha256 IS NULL OR length(lock_sha256) = 64),
    PRIMARY KEY (run_id, role), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE IF NOT EXISTS adapter_version_sources (
    adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64), size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    content TEXT NOT NULL, stored_at TEXT NOT NULL,
    PRIMARY KEY (adapter_name, adapter_version),
    FOREIGN KEY (adapter_name, adapter_version) REFERENCES adapter_versions(adapter_name, adapter_version)
);
CREATE TABLE IF NOT EXISTS adapter_history (
    history_id TEXT NOT NULL PRIMARY KEY, adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    action TEXT NOT NULL CHECK (action IN ('install', 'start')),
    previous_version TEXT, actor TEXT NOT NULL, reason TEXT,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('adapter-source')),
    source TEXT NOT NULL,
    invalid_configurations INTEGER NOT NULL CHECK (invalid_configurations >= 0), recorded_at TEXT NOT NULL,
    FOREIGN KEY (adapter_name, adapter_version) REFERENCES adapter_versions(adapter_name, adapter_version)
);
CREATE INDEX IF NOT EXISTS adapter_history_of_adapter ON adapter_history (adapter_name, recorded_at, history_id);
CREATE TABLE IF NOT EXISTS adapter_history_findings (
    history_id TEXT NOT NULL, config_id TEXT NOT NULL, registry_version INTEGER NOT NULL,
    latest BOOLEAN NOT NULL, findings TEXT NOT NULL,
    PRIMARY KEY (history_id, config_id, registry_version),
    FOREIGN KEY (history_id) REFERENCES adapter_history(history_id),
    FOREIGN KEY (config_id) REFERENCES configurations(config_id)
);
CREATE TABLE IF NOT EXISTS adapter_active_versions (
    adapter_name TEXT NOT NULL PRIMARY KEY, adapter_version TEXT NOT NULL, history_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (adapter_name, adapter_version) REFERENCES adapter_versions(adapter_name, adapter_version),
    FOREIGN KEY (history_id) REFERENCES adapter_history(history_id)
);
CREATE TABLE IF NOT EXISTS adapter_sources (
    name TEXT NOT NULL PRIMARY KEY, address TEXT NOT NULL,
    token_key_id TEXT, token_nonce TEXT, token_ciphertext TEXT,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_by TEXT, updated_at TEXT,
    CHECK ((token_key_id IS NULL AND token_nonce IS NULL AND token_ciphertext IS NULL)
        OR (token_key_id IS NOT NULL AND token_nonce IS NOT NULL AND token_ciphertext IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS adapter_worker_readiness (
    host_name TEXT NOT NULL, started_at TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('sync-worker', 'sync-api')),
    ready_versions TEXT NOT NULL,
    last_error_code TEXT, last_error_adapter TEXT, last_error_version TEXT, last_error_at TEXT,
    refreshed_at TEXT NOT NULL,
    PRIMARY KEY (host_name, started_at)
);
CREATE TABLE IF NOT EXISTS adapter_pending_installs (
    adapter_name TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('install', 'migration')),
    adapter_version TEXT NOT NULL, tag TEXT NOT NULL, git_commit TEXT NOT NULL,
    cause TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS destination_check_jobs (
    check_id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('configuration', 'version')),
    config_id TEXT, registry_version INTEGER, sync_configuration TEXT,
    configuration_checksum TEXT NOT NULL, destination_name TEXT NOT NULL, credential_name TEXT, branch TEXT,
    page_offset INTEGER NOT NULL, page_limit INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'done', 'failed')),
    created_at TEXT NOT NULL, claimed_at TEXT, claim_expires_at TEXT, claiming_worker_id TEXT, flow_run_id TEXT,
    verifier TEXT, ended_at TEXT, result TEXT, failure TEXT
);
CREATE INDEX IF NOT EXISTS product_runs_started ON product_runs (started_at, run_id);
CREATE INDEX IF NOT EXISTS product_runs_config_started ON product_runs (config_id, started_at, run_id);
CREATE INDEX IF NOT EXISTS product_runs_binding_started ON product_runs (config_id, registry_version, started_at, run_id);
CREATE INDEX IF NOT EXISTS product_runs_binding_applied ON product_runs (config_id, registry_version, finished_at, run_id) WHERE phase = 'applied';
CREATE INDEX IF NOT EXISTS configurations_created ON configurations (created_at, config_id);
CREATE INDEX IF NOT EXISTS product_runs_schedule_started ON product_runs (schedule_id, started_at, run_id);
CREATE INDEX IF NOT EXISTS automatic_resumes_open ON automatic_resumes (state) WHERE state <> 'ended';
CREATE UNIQUE INDEX IF NOT EXISTS configurations_name_unique ON configurations (name);
DROP INDEX IF EXISTS configurations_name;
CREATE UNIQUE INDEX IF NOT EXISTS product_runs_schedule_start ON product_runs (schedule_id, scheduled_start_at);
CREATE UNIQUE INDEX IF NOT EXISTS schedules_name_not_deleted ON schedules (name) WHERE state <> 'deleted';
CREATE UNIQUE INDEX IF NOT EXISTS schedules_config_not_deleted ON schedules (config_id) WHERE state <> 'deleted';
CREATE INDEX IF NOT EXISTS configuration_version_credentials_name ON configuration_version_credentials (credential_name);
ALTER TABLE mutation_receipts ADD CONSTRAINT mutation_receipts_kinds_account_role_no_activation CHECK ((resource_kind = 'run' AND run_id IS NOT NULL AND prefect_key IS NOT NULL) OR (resource_kind IN ('configuration', 'configuration-registry', 'schedule', 'credential', 'adapter_version', 'adapter_install', 'adapter_source', 'account-role') AND run_id IS NULL AND prefect_key IS NULL AND target_run_id IS NULL AND flow_run_id IS NULL));
ALTER TABLE product_runs ADD CONSTRAINT product_runs_configuration_binding_consistent CHECK ((config_id IS NULL AND registry_version IS NULL AND configuration_checksum IS NULL) OR (config_id IS NOT NULL AND registry_version IS NOT NULL AND configuration_checksum IS NOT NULL));
