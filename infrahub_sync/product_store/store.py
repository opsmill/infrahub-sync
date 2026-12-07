"""Durable relational and immutable artifact providers for product records."""

# pylint: disable=too-many-lines  # one module owns the provider contract and both backends

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite
from pathlib import Path, PurePosixPath
from tempfile import mkdtemp
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar, cast
from uuid import UUID, uuid4

import structlog
from packaging.version import Version
from pydantic import SecretStr, TypeAdapter, ValidationError

from infrahub_sync.account_roles import Permission, effective_permissions, schedule_permission
from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES
from infrahub_sync.cache.paths import generate_run_id
from infrahub_sync.configuration import (
    ConfigurationPackage,
    ConfigurationPackageParseError,
    RemovedCredentialFormatError,
    ValidationFinding,
    parse_stored_configuration_package,
    validate_package_credentials,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DeclarationSource
from infrahub_sync.configuration.credential_admission import (
    StoredCredentialCheckError,
    named_credentials,
    stored_credential_findings,
)
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.removed_credential_format import (
    CREDENTIAL_FORMAT_REMOVED_REASON,
    STORED_VERSION_FORMAT_REMOVED_MESSAGE,
)
from infrahub_sync.configuration.validation import AdapterValidation, validate_for_adapter
from infrahub_sync.execution import REDACTED, json_string_forms, redact, redact_ordered, redaction_order
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import accounts as account_statements
from infrahub_sync.product_store import adapter_builds as build_statements
from infrahub_sync.product_store import adapter_health as health_statements
from infrahub_sync.product_store import adapter_installs as install_statements
from infrahub_sync.product_store import adapter_sources as source_statements
from infrahub_sync.product_store import adapter_versions as adapter_statements
from infrahub_sync.product_store import run_adapter_uses as run_adapter_statements
from infrahub_sync.product_store import stored_credentials as credential_statements
from infrahub_sync.product_store.accounts import (
    SIGN_IN_ATTEMPTS_BOUND,
    AccountIdentifierAllocationError,
    AccountNameTakenError,
    AccountTokenNameTakenError,
    DuplicateCredentialError,
)
from infrahub_sync.product_store.adapter_installs import (
    AdapterVersionActiveError,
    AdapterVersionNotKeptError,
    InvalidConfiguration,
)
from infrahub_sync.product_store.adapter_versions import (
    AdapterVersionExistsError,
    AdapterVersionNotFoundError,
    ConfigurationAdapterChangedError,
    RegistryDeclarationSource,
    ValidatedAdapter,
)
from infrahub_sync.product_store.bundle import (
    FINAL_CHECKPOINT_ARTIFACT_ID,
    MAX_BUNDLE_BYTES,
    PLAN_CHECKPOINT_ARTIFACT_ID,
)
from infrahub_sync.product_store.claim_proof import ReleaseClaim, new_claim_proof, verifier
from infrahub_sync.product_store.models import (
    ADAPTER_NAME_PATTERN,
    AUTOMATIC_RESUME_ACTOR,
    DEFAULT_LIMIT,
    MAX_CONSECUTIVE_FAILURES,
    RUN_ALREADY_CANCELLED_MESSAGE,
    RUN_CANCELLED_MESSAGE,
    SCHEDULE_START_OPERATION,
    SCHEDULE_STOPPED_EVENT_TYPE,
    SHA256_PATTERN,
    Account,
    AccountRoleRequest,
    AccountSession,
    AccountToken,
    AdapterVersion,
    AdapterVersionPage,
    AdapterVersionRef,
    ApplyProgress,
    ApplyProgressSave,
    ArtifactReference,
    AuditEvent,
    AutomaticResume,
    AutomaticResumeState,
    BaselineWriteback,
    BootstrapRecord,
    BranchReviewOutcome,
    ConfigurationBaseline,
    ConfigurationPage,
    ConfigurationSummary,
    ConfigurationVersion,
    ConfigurationVersionPage,
    ConfigurationVersionSummary,
    CredentialBlock,
    CredentialUse,
    EventDetails,
    EventFilters,
    EventOrder,
    EventPage,
    ExecutionFinishWriteback,
    ExecutionMergeWriteback,
    ExecutionWriteback,
    LookupResult,
    MutationReceipt,
    NewAdapterVersion,
    PrefectExecutionLink,
    ProductRun,
    RelatedResource,
    ResolvedCredential,
    RunApproval,
    RunFilters,
    RunPage,
    RunReference,
    ScheduleBranch,
    ScheduleBranchState,
    ScheduledStartDecision,
    ScheduledStartNotRun,
    ScheduledStartResult,
    ScheduledStartRun,
    ScheduleFilters,
    SchedulePage,
    ScheduleRecord,
    SignInAttempt,
    StoredCredential,
    StoredCredentialPage,
    StoredCredentialRevision,
    already_approved_body,
    approval_error_body,
    normalized_adapter_version,
    not_approvable_message,
    sync_adapter_refusal,
)

if TYPE_CHECKING:
    # Typing only: importing the engine package at runtime would load the whole engine into the store.
    from infrahub_sync.account_roles import Role
    from infrahub_sync.adapter_files.declaration import AdapterDeclaration
    from infrahub_sync.potenda.read_progress import Side
    from infrahub_sync.product_store.accounts import AccountAuthority
    from infrahub_sync.product_store.adapter_access_value import EncryptedValue
    from infrahub_sync.product_store.adapter_builds import BuildJob, NewBuildJob
    from infrahub_sync.product_store.adapter_health import AdapterHealthSummary
    from infrahub_sync.product_store.adapter_installs import (
        ActiveVersion,
        AdapterAction,
        AdapterOverview,
        AdapterOverviewPage,
        HistoryEntry,
        HistoryFinding,
        HistoryPage,
        InstallSource,
        NotValidConfiguration,
    )
    from infrahub_sync.product_store.adapter_sources import AdapterSource
    from infrahub_sync.product_store.adapter_versions import AdapterVersionChange
    from infrahub_sync.product_store.run_adapter_uses import RunAdapterUse
    from infrahub_sync.product_store.stored_credentials import Encrypt

logger = structlog.get_logger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS product_runs (
    run_id TEXT PRIMARY KEY, operation TEXT NOT NULL, configuration_reference TEXT NOT NULL,
    actor TEXT, audit_links TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    phase TEXT NOT NULL, outcome TEXT, summary TEXT NOT NULL, results TEXT NOT NULL,
    reconciliation_required BOOLEAN NOT NULL DEFAULT FALSE,
    config_id TEXT, registry_version INTEGER, package_checksum TEXT, destination_branch TEXT,
    approved_by TEXT, approved_at TEXT, approved_checksum TEXT, approval_reason TEXT,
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
    config_id TEXT NOT NULL, registry_version INTEGER NOT NULL, package_checksum TEXT NOT NULL,
    declared_content TEXT NOT NULL, created_at TEXT NOT NULL,
    registered_by TEXT, registration_reason TEXT,
    PRIMARY KEY (config_id, registry_version),
    FOREIGN KEY (config_id) REFERENCES configurations(config_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS configuration_versions_checksum
    ON configuration_versions (config_id, package_checksum);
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
    role TEXT NOT NULL CHECK (role IN ('viewer', 'configuration-manager', 'adapter-manager', 'credential-manager',
                                       'planner', 'approver', 'applier', 'account-manager')),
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
CREATE TABLE IF NOT EXISTS store_migrations (
    name TEXT PRIMARY KEY
);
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
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64), size_bytes INTEGER NOT NULL,
    python_tag TEXT NOT NULL, platform TEXT NOT NULL, declaration TEXT NOT NULL, sync_versions TEXT NOT NULL,
    libraries TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('api', 'image')),
    state TEXT NOT NULL CHECK (state IN ('registered', 'removed')),
    registered_by TEXT NOT NULL, registered_at TEXT NOT NULL, removed_by TEXT, removed_at TEXT,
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
    PRIMARY KEY (run_id, role), FOREIGN KEY (run_id) REFERENCES product_runs(run_id)
);
CREATE TABLE IF NOT EXISTS adapter_history (
    history_id TEXT NOT NULL PRIMARY KEY, adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    action TEXT NOT NULL CHECK (action IN ('install', 'activate', 'start')),
    previous_version TEXT, actor TEXT NOT NULL, reason TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('archive', 'adapter-source', 'file', 'image')),
    source TEXT NOT NULL, build_job_id TEXT,
    invalid_configurations INTEGER NOT NULL CHECK (invalid_configurations >= 0), recorded_at TEXT NOT NULL,
    reserved_name_override BOOLEAN NOT NULL DEFAULT FALSE,
    CHECK (NOT reserved_name_override OR source_kind = 'file'),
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
CREATE TABLE IF NOT EXISTS adapter_build_jobs (
    build_job_id TEXT NOT NULL PRIMARY KEY,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('archive', 'adapter-source')),
    archive_sha256 TEXT, adapter_source_name TEXT, adapter_source_address TEXT, git_reference TEXT, directory TEXT,
    git_commit TEXT,
    state TEXT NOT NULL CHECK (state IN ('waiting', 'building', 'built', 'failed')),
    "check" BOOLEAN NOT NULL, cause TEXT, reason TEXT NOT NULL, adapter_name TEXT, adapter_version TEXT,
    sha256 TEXT CHECK (sha256 IS NULL OR length(sha256) = 64), history_id TEXT,
    requested_by TEXT NOT NULL, requested_at TEXT NOT NULL, started_at TEXT, ended_at TEXT, worker_identity TEXT,
    deadline_at TEXT, cause_library TEXT, cause_library_version TEXT, cause_address TEXT, install_result TEXT,
    CHECK ((source_kind = 'archive' AND archive_sha256 IS NOT NULL AND adapter_source_name IS NULL
            AND NOT "check")
        OR (source_kind = 'adapter-source' AND archive_sha256 IS NULL AND adapter_source_name IS NOT NULL
            AND adapter_source_address IS NOT NULL AND git_reference IS NOT NULL)),
    CHECK ((state = 'waiting' AND started_at IS NULL AND worker_identity IS NULL AND ended_at IS NULL)
        OR (state = 'building' AND started_at IS NOT NULL AND worker_identity IS NOT NULL AND ended_at IS NULL)
        OR (state IN ('built', 'failed') AND started_at IS NOT NULL AND worker_identity IS NOT NULL
            AND ended_at IS NOT NULL)
        OR (state = 'failed' AND started_at IS NULL AND worker_identity IS NULL AND ended_at IS NOT NULL)),
    CHECK ((state = 'failed' AND cause IS NOT NULL AND sha256 IS NULL) OR (state <> 'failed' AND cause IS NULL)),
    CHECK (history_id IS NULL OR state = 'built'),
    CHECK (install_result IS NULL OR state = 'built'),
    CHECK ((cause_library IS NULL AND cause_library_version IS NULL AND cause_address IS NULL) OR state = 'failed')
);
CREATE TABLE IF NOT EXISTS build_release_claims (
    build_job_id TEXT PRIMARY KEY REFERENCES adapter_build_jobs(build_job_id) ON DELETE CASCADE, verifier TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS adapter_build_jobs_building ON adapter_build_jobs (state) WHERE state = 'building';
CREATE TABLE IF NOT EXISTS adapter_sources (
    name TEXT NOT NULL PRIMARY KEY, address TEXT NOT NULL,
    token_key_id TEXT, token_nonce TEXT, token_ciphertext TEXT,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_by TEXT, updated_at TEXT,
    CHECK ((token_key_id IS NULL AND token_nonce IS NULL AND token_ciphertext IS NULL)
        OR (token_key_id IS NOT NULL AND token_nonce IS NOT NULL AND token_ciphertext IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS adapter_build_jobs_source ON adapter_build_jobs (adapter_source_name)
    WHERE adapter_source_name IS NOT NULL;
"""
# The table of the adapter sources (spec 031, data-model.md, ``adapter_sources``, FR-072) is a new
# table, created whole on an earlier database. A token is three encrypted columns; the check keeps
# them together. ``address`` never changes. The index on
# ``adapter_build_jobs.adapter_source_name`` serves the check that refuses to delete an adapter
# source while a build job of it is ``waiting`` or ``building``.
# The table of build jobs (spec 031, data-model.md, ``adapter_build_jobs``) is a new table, created
# whole on an earlier database; a database whose table an earlier build of this branch created without
# the columns of the deadline, of the message and of the install refusal is refused at start-up
# (``_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD``). A ``waiting`` job that no worker took ends ``failed`` with
# no worker and no start. ``check`` is a reserved word of SQL, so the schema and every
# statement of ``adapter_builds.py`` quote it. The checks hold the two enumerations, the fields of
# each kind of source, the fields of each state and the cause of a failed job. The state moves
# ``waiting`` -> ``building`` -> ``built`` or ``failed`` through compare-and-set statements only.
# ``adapter_history.build_job_id`` keeps no foreign key: a history entry holds copies (FR-057), as
# its ``source`` does, and the install that writes it does not read the job.
# The three tables of one active version (spec 031, data-model.md, revised on 2026-11-30) are new
# tables, created whole on an earlier database:
# - ``adapter_history`` holds each install, activation and activation by a start. No statement of
#   the store updates or deletes a row. ``source`` is JSON text of copies, never a token.
#   ``build_job_id`` has no foreign key (see the note on ``adapter_build_jobs`` above).
#   ``reserved_name_override`` is true for a prebuilt file installed under a reserved name with the
#   option ``allow_reserved_name``, and for an activation that copied that source (decision of
#   2026-12-01); the check allows it for the source ``file`` only. A table of an earlier build of
#   this branch without it is refused at start-up (``_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD``).
# - ``adapter_history_findings`` holds the warning of one history entry: each configuration
#   version that was not valid with the version that the entry made active, with the code, the
#   severity and the location of each finding, and no message.
# - ``adapter_active_versions`` holds the active version of each adapter. A row is inserted by the
#   first install and never deleted. Every transaction that changes it, or reads it to validate,
#   takes the lock of the adapter name first and then the lock of the row
#   (``adapter_installs.lock_active_version``).
# The two tables that tie a configuration version and a run to an adapter version (spec 031,
# data-model.md) are new tables, created whole on an earlier database. A configuration holds no
# adapter version of its own (decision A of 2026-11-30): the table ``configuration_adapters`` of
# an earlier build of this branch is gone, and a development database that still holds it is not
# upgraded in place (data-model.md, "The rule on tables").
# - ``configuration_version_adapters`` holds each adapter version that a configuration version
#   was validated with. No statement of the store updates or deletes a row.
# - ``run_adapter_uses`` holds what a run loaded. It holds copies and no reference to
#   ``adapter_versions``, so a row stays readable after the adapter version is removed.
# ``role`` has no check constraint: this build writes ``source`` only, and a later role must not
# need a change to a constraint of an existing table.
# The table of adapter versions (spec 031) is a new table, created whole on an earlier database,
# as the stored credential tables are. Its checks hold the two enumerations and the length of
# the checksum. The signature columns of an earlier build of this branch are gone (decision F of
# 2026-11-30); a development database that still holds them is not upgraded in place
# (data-model.md, "The rule on tables"). No check that one schema text can share between SQLite and PostgreSQL holds the
# character set of the checksum; ``NewAdapterVersion`` refuses any character that is not a
# lower-case hexadecimal digit before a row is written.
# The stored credential tables (spec 027) are new tables, created whole on an earlier database;
# none adds a column to an existing table, so ``_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD`` is unchanged.
# The nonce and the ciphertext of a revision are base64 text: the store has no binary column, and
# one schema text serves SQLite and PostgreSQL.
# The columns that a build with schedules added to tables that already existed. The store
# has no migration: a new column is part of its ``CREATE TABLE`` statement and reaches only a
# new database. A database whose table lacks one of them was created by an earlier build, and
# start-up refuses it before it creates anything (spec 021, research R12). The same refusal
# covers the receipt ``CHECK`` constraint and triggers of a build before schedules, which do not
# accept the resource kind ``schedule``. A later kind replaces the check by its name instead
# (see ``_MUTATION_RECEIPT_RESOURCE_CONSTRAINT``).
_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD: dict[str, tuple[str, ...]] = {
    "product_runs": ("trigger_type", "schedule_id", "scheduled_start_at"),
    "audit_events": ("details",),
    # Spec 031: the build job table of an earlier build of this branch (chunk 7 of Phase 11).
    "adapter_build_jobs": ("deadline_at", "cause_library", "cause_library_version", "cause_address", "install_result"),
    # Spec 031: the history of an earlier build of this branch, before the option of a reserved name (T181).
    "adapter_history": ("reserved_name_override",),
}
# The columns that this build no longer has, in a table that an earlier build of this branch
# created (spec 031, data-model.md). Such a column has no value in a row that this build writes,
# so start-up refuses the database before it writes anything.
_COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD: dict[str, tuple[str, ...]] = {
    "adapter_versions": ("signature_state", "signature_key_id"),
}
_SELECT_SQLITE_TABLE_COLUMNS = "SELECT name FROM pragma_table_info(?)"
_SELECT_POSTGRESQL_TABLE_COLUMNS = (
    "SELECT column_name FROM information_schema.columns WHERE table_name = ? AND table_schema = current_schema()"
)
# ``accounts_name_key`` is a plain unique index. SQLite and PostgreSQL both treat two empty
# (NULL) values as different, so every deleted account can have an empty key while two accounts
# cannot share a name.
_SQLITE_EXECUTION_TIMESTAMP_FUNCTION = "infrahub_sync_execution_timestamp_microseconds"
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_CANCELLATION_DEADLINE_ERROR = "execution cancellation recovery deadline is invalid"
_CANCELLATION_POSITION_ERROR = "execution cancellation position is invalid"
_SELECT_LATEST_EXECUTION_RESULTS = (
    "SELECT results FROM product_runs WHERE run_id = ? AND (SELECT latest.flow_run_id "
    "FROM prefect_executions AS latest WHERE latest.run_id = product_runs.run_id "
    "ORDER BY latest.position DESC LIMIT 1) = ?"
)
_UPDATE_LATEST_EXECUTION_RESULTS = (
    "UPDATE product_runs SET results = ? WHERE run_id = ? AND (SELECT latest.flow_run_id "
    "FROM prefect_executions AS latest WHERE latest.run_id = product_runs.run_id "
    "ORDER BY latest.position DESC LIMIT 1) = ?"
)
_UPDATE_LATEST_EXECUTION_FINISH = (
    "UPDATE product_runs SET phase = ?, outcome = ?, finished_at = ?, summary = ?, results = ? "
    "WHERE run_id = ? AND (SELECT latest.flow_run_id FROM prefect_executions AS latest "
    "WHERE latest.run_id = product_runs.run_id ORDER BY latest.position DESC LIMIT 1) = ?"
)
# A run in phase ``cancelled`` keeps it: a withdrawn plan admits only a ``verify``, and that
# verify being abandoned or interrupted must not move the run to a phase that admits an apply.
_UPDATE_LATEST_EXECUTION_TERMINAL = (
    "UPDATE product_runs SET phase = ?, outcome = ?, finished_at = ? WHERE run_id = ? AND phase <> 'cancelled' "
    "AND (SELECT latest.flow_run_id FROM prefect_executions AS latest "
    "WHERE latest.run_id = product_runs.run_id ORDER BY latest.position DESC LIMIT 1) = ?"
)
_UPDATE_LATEST_EXECUTION_CANCELLED = (
    "UPDATE product_runs SET phase = 'cancelled', outcome = 'cancelled', finished_at = ? WHERE run_id = ? "
    "AND (SELECT latest.flow_run_id FROM prefect_executions AS latest "
    "WHERE latest.run_id = product_runs.run_id ORDER BY latest.position DESC LIMIT 1) = ?"
)

# Indexes for listing runs newest first: unfiltered, filtered by configuration, and filtered
# by configuration and version; for each version's most recently applied run, a partial index
# over applied runs only, in the order ``_SELECT_LATEST_VERSION_RUNS`` ranks them; and for the
# configuration list, its ``(created_at, config_id)`` order (the unique index of
# ``_CONFIGURATION_UNIQUE_INDEXES`` serves its name filter).
# ``IF NOT EXISTS`` makes each re-run a no-op. SQLite and PostgreSQL both scan an
# ascending index backwards for a descending order, and both support partial indexes.
_RUN_LISTING_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS product_runs_started ON product_runs (started_at, run_id)",
    "CREATE INDEX IF NOT EXISTS product_runs_config_started ON product_runs (config_id, started_at, run_id)",
    "CREATE INDEX IF NOT EXISTS product_runs_binding_started "
    "ON product_runs (config_id, registry_version, started_at, run_id)",
    "CREATE INDEX IF NOT EXISTS product_runs_binding_applied "
    "ON product_runs (config_id, registry_version, finished_at, run_id) WHERE phase = 'applied'",
    "CREATE INDEX IF NOT EXISTS configurations_created ON configurations (created_at, config_id)",
    # The runs of one schedule, newest first (the ``schedule_id`` filter of the run list).
    "CREATE INDEX IF NOT EXISTS product_runs_schedule_started ON product_runs (schedule_id, started_at, run_id)",
    # The automatic resume rows that the liveness reconciler still moves (spec 030, research R14).
    "CREATE INDEX IF NOT EXISTS automatic_resumes_open ON automatic_resumes (state) WHERE state <> 'ended'",
)
# One run for each start of a schedule: two flow runs of the same start cannot both create a
# run (spec 021, research R2). A manual run holds NULL in both columns, and SQLite and
# PostgreSQL both treat NULLs as distinct, so the index does not constrain manual runs. The two
# partial indexes hold the rules of the schedule itself: a name is unique among schedules that
# are not deleted, and a configuration has at most one schedule that is not deleted.
# A name is unique among configurations. A configuration without a name holds NULL, and SQLite
# and PostgreSQL both treat NULLs as distinct, so the index does not constrain those. The
# unique index replaces the plain index ``configurations_name`` of an earlier build.
_CONFIGURATION_UNIQUE_INDEXES: tuple[str, ...] = (
    "CREATE UNIQUE INDEX IF NOT EXISTS configurations_name_unique ON configurations (name)",
    "DROP INDEX IF EXISTS configurations_name",
)
# Every configuration whose name another configuration also has, which an earlier build allowed.
_SELECT_DUPLICATE_CONFIGURATION_NAMES = (
    "SELECT name, config_id FROM configurations WHERE name IN "
    "(SELECT name FROM configurations WHERE name IS NOT NULL GROUP BY name HAVING COUNT(*) > 1) "
    "ORDER BY name, config_id"
)
_SELECT_CONFIGURATION_WITH_NAME = "SELECT config_id FROM configurations WHERE name = ? AND config_id <> ?"
_SCHEDULE_UNIQUE_INDEXES: tuple[str, ...] = (
    "CREATE UNIQUE INDEX IF NOT EXISTS product_runs_schedule_start ON product_runs (schedule_id, scheduled_start_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS schedules_name_not_deleted ON schedules (name) WHERE state <> 'deleted'",
    "CREATE UNIQUE INDEX IF NOT EXISTS schedules_config_not_deleted ON schedules (config_id) WHERE state <> 'deleted'",
)
# The versions that name a credential, for the check that refuses to delete one in use (spec 027,
# research R8): the link holds the name, so a credential deleted and created again is found.
_STORED_CREDENTIAL_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS configuration_version_credentials_name "
    "ON configuration_version_credentials (credential_name)",
)
# The read state of each side of a plan or sync execution: one JSON document per side, so the
# two read threads never write the same column (spec 013, research R3).
_SIDE_READ_COLUMNS: dict[Side, str] = {"source": "source_read", "destination": "destination_read"}
# The fields and values a side's read document may hold. The store checks them before it writes,
# so a document cannot carry an exception message, an address, or a secret into the run record.
# The read modes repeat `ReadMode` in the engine, which the store does not import at run time.
_SIDE_READ_FIELDS = frozenset({"state", "started_at", "ended_at", "read_mode", "nodes_by_kind", "error_class"})
_SIDE_READ_STATES = frozenset({"waiting", "reading", "succeeded", "failed"})
_SIDE_READ_MODES = frozenset({"full", "incremental"})
_SIDE_READ_ERROR_CLASS_MAX_LENGTH = 200
# The parts of the plan step of a `plan` or `sync` execution, one JSON document (spec 019,
# research R11). The two reads keep their own columns and waiting is derived from the
# execution's times, so neither is a stored part (FR-015). `preparing` is derived today and
# accepted so that a later release can store it. The store checks the keys and values before it
# writes, so the document cannot carry an exception message or a data value (FR-021).
_PLAN_STEP_FIELDS = frozenset({"running", "parts"})
_PLAN_STEP_PARTS = frozenset({"preparing", "comparing", "checking", "saving"})
_PLAN_STEP_PART_FIELDS = frozenset({"started_at", "ended_at"})
_CONFIGURATION_BINDING_CONSTRAINT = "product_runs_configuration_binding_consistent"
_CONFIGURATION_BINDING_CHECK_EXPRESSION = (
    "(config_id IS NULL AND registry_version IS NULL AND package_checksum IS NULL) "
    "OR (config_id IS NOT NULL AND registry_version IS NOT NULL AND package_checksum IS NOT NULL)"
)
# The receipt check is named after the resource kinds it accepts. A build that adds a kind
# gives the check a new name, and start-up drops the check of an earlier build by its name
# before it creates the new one (spec 027 adds ``credential``, spec 031 adds
# ``adapter_version``, then ``adapter_install`` and ``adapter_activation``, and then
# ``adapter_source``). Without the new
# name, the check of an earlier build would be found and kept, and would refuse the new kind. A
# build that adds a kind moves the current names to the earlier names and never removes an
# earlier name.
_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES = (
    "mutation_receipts_kinds_with_account_role_insert",
    "mutation_receipts_kinds_with_account_role_update",
)
_EARLIER_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES = (
    "mutation_receipts_kinds_with_adapter_source_insert",
    "mutation_receipts_kinds_with_adapter_source_update",
    "mutation_receipts_resource_consistent_insert",
    "mutation_receipts_resource_consistent_update",
    "mutation_receipts_resource_kinds_insert",
    "mutation_receipts_resource_kinds_update",
    "mutation_receipts_kinds_with_adapter_version_insert",
    "mutation_receipts_kinds_with_adapter_version_update",
    "mutation_receipts_kinds_with_adapter_activation_insert",
    "mutation_receipts_kinds_with_adapter_activation_update",
    "mutation_receipts_kinds_with_adapter_access_insert",
    "mutation_receipts_kinds_with_adapter_access_update",
)
# The resource kinds of a receipt that names no run. One text for the SQLite triggers and the
# PostgreSQL check.
_RECEIPT_KINDS_WITHOUT_RUN = (
    "'configuration', 'configuration-registry', 'schedule', 'credential', 'adapter_version', "
    "'adapter_install', 'adapter_activation', 'adapter_source', 'account-role'"
)
_SQLITE_MUTATION_RECEIPT_RESOURCE_CHECK = f"""NOT (
    (NEW.resource_kind = 'run' AND NEW.run_id IS NOT NULL AND NEW.prefect_key IS NOT NULL)
    OR (NEW.resource_kind IN ({_RECEIPT_KINDS_WITHOUT_RUN})
        AND NEW.run_id IS NULL AND NEW.prefect_key IS NULL AND NEW.target_run_id IS NULL AND NEW.flow_run_id IS NULL)
)"""
_SQLITE_MUTATION_RECEIPT_RESOURCE_INSERT_TRIGGER = f"""
CREATE TRIGGER IF NOT EXISTS {_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES[0]}
BEFORE INSERT ON mutation_receipts
FOR EACH ROW WHEN {_SQLITE_MUTATION_RECEIPT_RESOURCE_CHECK}
BEGIN SELECT RAISE(ABORT, 'mutation receipt resource identity is inconsistent'); END;
"""
_SQLITE_MUTATION_RECEIPT_RESOURCE_UPDATE_TRIGGER = f"""
CREATE TRIGGER IF NOT EXISTS {_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES[1]}
BEFORE UPDATE ON mutation_receipts
FOR EACH ROW WHEN {_SQLITE_MUTATION_RECEIPT_RESOURCE_CHECK}
BEGIN SELECT RAISE(ABORT, 'mutation receipt resource identity is inconsistent'); END;
"""
_MUTATION_RECEIPT_RESOURCE_CONSTRAINT = "mutation_receipts_kinds_with_account_role"
_EARLIER_MUTATION_RECEIPT_RESOURCE_CONSTRAINTS = (
    "mutation_receipts_kinds_with_adapter_source",
    "mutation_receipts_resource_consistent",
    "mutation_receipts_resource_kinds",
    "mutation_receipts_kinds_with_adapter_version",
    "mutation_receipts_kinds_with_adapter_activation",
    "mutation_receipts_kinds_with_adapter_access",
)
_MUTATION_RECEIPT_RESOURCE_CHECK = (
    "(resource_kind = 'run' AND run_id IS NOT NULL AND prefect_key IS NOT NULL) OR "
    f"(resource_kind IN ({_RECEIPT_KINDS_WITHOUT_RUN}) "
    "AND run_id IS NULL AND prefect_key IS NULL AND target_run_id IS NULL AND flow_run_id IS NULL)"
)
_SQLITE_CONFIGURATION_BINDING_INSERT_TRIGGER_NAME = "product_runs_configuration_binding_insert"
_SQLITE_CONFIGURATION_BINDING_UPDATE_TRIGGER_NAME = "product_runs_configuration_binding_update"
# Both names must exist for the constraint to be considered present: SQLite enforcement is this
# pair of triggers, not either one alone (see ``_configuration_binding_constraint_exists``).
_SQLITE_CONFIGURATION_BINDING_TRIGGER_NAMES = (
    _SQLITE_CONFIGURATION_BINDING_INSERT_TRIGGER_NAME,
    _SQLITE_CONFIGURATION_BINDING_UPDATE_TRIGGER_NAME,
)
_SQLITE_CONFIGURATION_BINDING_INSERT_TRIGGER = f"""
CREATE TRIGGER IF NOT EXISTS {_SQLITE_CONFIGURATION_BINDING_INSERT_TRIGGER_NAME}
BEFORE INSERT ON product_runs
WHEN NOT (
    (NEW.config_id IS NULL AND NEW.registry_version IS NULL AND NEW.package_checksum IS NULL)
    OR (NEW.config_id IS NOT NULL AND NEW.registry_version IS NOT NULL AND NEW.package_checksum IS NOT NULL)
)
BEGIN
    SELECT RAISE(ABORT, 'product_runs configuration-binding columns must be all NULL or all NOT NULL');
END
"""
_SQLITE_CONFIGURATION_BINDING_UPDATE_TRIGGER = f"""
CREATE TRIGGER IF NOT EXISTS {_SQLITE_CONFIGURATION_BINDING_UPDATE_TRIGGER_NAME}
BEFORE UPDATE ON product_runs
WHEN NOT (
    (NEW.config_id IS NULL AND NEW.registry_version IS NULL AND NEW.package_checksum IS NULL)
    OR (NEW.config_id IS NOT NULL AND NEW.registry_version IS NOT NULL AND NEW.package_checksum IS NOT NULL)
)
BEGIN
    SELECT RAISE(ABORT, 'product_runs configuration-binding columns must be all NULL or all NOT NULL');
END
"""

# Stable SQLite extended result codes. Python 3.10's sqlite3 module does not expose
# their symbolic names even when an exception provides ``sqlite_errorcode``.
_SQLITE_UNIQUE_CONSTRAINT_CODES = frozenset({1555, 2067})
_POSTGRESQL_SCHEMA_CONFLICT_CODES = frozenset({"23505", "42P07", "42710"})
# What schema initialization retries on PostgreSQL: the duplicate-catalog conflicts above,
# and a deadlock (40P01). The advisory lock below serializes initializers, but not a writer
# that is already running: `add_prefect_execution` updates `product_runs` and then inserts
# into `prefect_executions`, while an initializer locks the two tables in the opposite
# order, so PostgreSQL can abort the initializer with 40P01.
_POSTGRESQL_SCHEMA_INITIALIZATION_RETRY_CODES = _POSTGRESQL_SCHEMA_CONFLICT_CODES | {"40P01"}
# The stages one run's admission arbitrates against each other. Cancellation is
# deliberately outside the set: it targets the execution a write already owns and never
# reserves a stage of its own, so a claimed write stays cancellable. A resume (spec 016)
# reserves through `reserve_resume`, and its unresolved receipt blocks every other stage.
_ARBITRATED_OPERATIONS = ("plan", "verify", "apply", "sync", "resume")
# Another unresolved receipt of an arbitrated stage on the run. Built from the tuple above, so
# an operation the service answers itself, such as ``approve``, is outside it without a second list.
_SELECT_UNRESOLVED_ARBITRATED_RECEIPT = (
    "SELECT 1 FROM mutation_receipts WHERE run_id = ? AND receipt_id <> ? AND state <> 'accepted' "  # noqa: S608 - placeholders only.
    f"AND operation IN ({', '.join('?' for _ in _ARBITRATED_OPERATIONS)})"
)
# The two stages that reach a destination. The store's SQL spells them literally; this is
# the Python-side membership test for the same pair.
_WRITE_OPERATIONS = ("apply", "sync")
# Every execution purpose that reaches a destination: the two admitted writes, and a
# `resume` of an interrupted one (spec 016). A resume holds a `resume_admissions` row, not
# the run's `write_admissions` row, so it is kept out of `_WRITE_OPERATIONS`. Public, so the
# Sync API's run progress view tests the same set (`service/resume_view.py`).
WRITE_PURPOSES: tuple[str, ...] = ("apply", "sync", "resume")
# The artifact ID of a run's published plan review document. The plan stage and a `sync`
# publish it before any write, so a run without it wrote nothing. Public, so the Sync API
# reads the same plan the store's resumable-run rule tests (spec 016, research R14).
PLAN_ARTIFACT_ID = "plan-review"
# Why a run whose write stage stopped before it published its plan is not resumable.
NO_SAVED_PLAN_MESSAGE = (
    "this Sync run saved no plan, so its write stage stopped before any write and there is "
    "nothing to resume; start a new `plan` or `sync` run"
)
_RUN_NOT_RESUMABLE = "run-not-resumable"
# Whether the run's plan review document is published: the same predicate as the references
# a run lookup returns (`_SELECT_RUN_ARTIFACT_REFERENCES`). Parameters: the run ID, the artifact ID.
_SELECT_PLAN_PUBLISHED = (
    "SELECT 1 FROM artifact_refs WHERE run_id = ? AND artifact_id = ? AND published = 1 AND visibility = 'public'"
)
# The resumable-run rule (`_run_is_resumable`). Parameters: the run ID three times, the
# plan's artifact ID.
_SELECT_RESUMABLE_RUN = (
    "SELECT 1 FROM product_runs WHERE run_id = ? AND reconciliation_required AND phase <> 'cancelled' "
    "AND NOT EXISTS (SELECT 1 FROM prefect_executions WHERE prefect_executions.run_id = ? "
    "AND prefect_executions.terminal_at IS NULL) "
    "AND EXISTS (SELECT 1 FROM artifact_refs WHERE artifact_refs.run_id = ? AND artifact_refs.artifact_id = ? "
    "AND artifact_refs.published = 1 AND artifact_refs.visibility = 'public')"
)
_VERIFY_REQUIRED = "verify-required"
_RESUME_IN_PROGRESS_MESSAGE = "another resume of this Sync run is in progress"
_VERIFY_REQUIRED_MESSAGE = (
    "no verify passed on this Sync run after its latest write; run verify, review its report, then resume"
)
_RESUMED_APPEND_REFUSED = "appending a resume execution requires the mutation receipt that holds its resume admission"
_RUN_EXECUTION_CONFLICT = "run-execution-conflict"
_RUN_EXECUTION_CONFLICT_MESSAGE = (
    "this Sync run already has a write admission, an unresolved submission, or a running "
    "execution; review the run and create a new plan or sync run"
)
# Gives back the write admission a `sync` reserved at creation. Only the `sync`'s own
# admission matches, never an apply's, and never on a run that requires reconciliation.
_RELEASE_STOPPED_SYNC_ADMISSION = (
    "DELETE FROM write_admissions WHERE run_id = ? AND operation = 'sync' AND NOT EXISTS "
    "(SELECT 1 FROM product_runs WHERE run_id = ? AND reconciliation_required)"
)
_ADMITTED_APPEND_REFUSED = (
    "appending a write execution requires the mutation receipt that holds this run's write admission"
)
_UNRESOLVED_APPEND_REFUSED = "appending an execution requires an unresolved mutation receipt for this run"
_REPEATED_APPEND_REFUSED = "this mutation receipt has already appended its one execution"
_PREFECT_POSITION_ATTEMPTS = 3
# The run-bundle protocol fixes these two identifiers, so their one writer is a product
# stage that may repeat a completed publication after losing the response to it.
_FIXED_CHECKPOINT_ARTIFACT_IDS = frozenset({PLAN_CHECKPOINT_ARTIFACT_ID, FINAL_CHECKPOINT_ARTIFACT_ID})
_SCHEMA_INITIALIZATION_ATTEMPTS = 2
# Serializes schema initialization across processes that start together, per schema, so the
# second initializer finds the tables, indexes and constraints the first one committed
# instead of creating the same catalog entries at the same time. The transaction-level lock
# is released at commit or rollback.
_POSTGRESQL_SCHEMA_INITIALIZATION_LOCK = (
    "SELECT pg_advisory_xact_lock(hashtextextended('infrahub_sync.product_store.schema.' || current_schema(), 0))"
)
# Two failed sign-ins recorded at the same moment read and then write the same table. This
# transaction-level lock makes them run one after the other in one schema.
_POSTGRESQL_SIGN_IN_ATTEMPTS_LOCK = (
    "SELECT pg_advisory_xact_lock(hashtextextended('infrahub_sync.product_store.sign_in_attempts.' "
    "|| current_schema(), 0))"
)
# Measured, not guessed: across roughly 4,800 trials of 8 concurrent distinct-checksum
# add_configuration_version() callers against SQLite (the tightest case, single-writer
# locking), the worst observed attempt count for any one caller was 5-7. This budget
# supports up to 8 concurrent writers with margin above that observed worst case.
_CONFIGURATION_VERSION_ATTEMPTS = 8
# Takes SQLite's write lock before the first read of a transaction, so two threads that read and
# then write the same rows run one after the other instead of refusing each other.
_SQLITE_BEGIN_IMMEDIATE = "BEGIN IMMEDIATE"
# An account identifier has 128 random bits and a short identifier 32. A second attempt is
# needed about once in four billion creations for each account that exists.
_ACCOUNT_IDENTIFIER_ATTEMPTS = 4
_CREDENTIAL_IDENTIFIER_ATTEMPTS = 4
_JSON_MAPPING_ADAPTER = TypeAdapter(dict[str, Any])
_JSON_LIST_ADAPTER = TypeAdapter(list[str])
_INVALID_SERVICE_WORKER_ID = "service worker identity is invalid"

_INSERT_CONFIGURATION = "INSERT INTO configurations (config_id, created_at) VALUES (?, ?)"
_SELECT_LATEST_REGISTRY_VERSION = "SELECT MAX(registry_version) FROM configuration_versions WHERE config_id = ?"
# The adapter that the latest version of a configuration was validated with: every validation of
# one configuration version names the adapter of its source (spec 031, FR-022a).
_LATEST_VERSION_ADAPTER = """(SELECT MIN(checked.adapter_name) FROM configuration_version_adapters AS checked
WHERE checked.config_id = configurations.config_id AND checked.role = 'source'
AND checked.registry_version = (SELECT MAX(versions.registry_version) FROM configuration_versions AS versions
WHERE versions.config_id = configurations.config_id))"""
# A configuration summary: identity, current name, the highest registered version, and the active
# version of the adapter of its latest version (spec 031, FR-022).
_CONFIGURATION_SUMMARY_COLUMNS = f"""configurations.config_id, configurations.created_at, configurations.name,
(SELECT MAX(versions.registry_version) FROM configuration_versions AS versions
WHERE versions.config_id = configurations.config_id),
(SELECT active.adapter_name FROM adapter_active_versions AS active WHERE active.adapter_name = {_LATEST_VERSION_ADAPTER}),
(SELECT active.adapter_version FROM adapter_active_versions AS active
WHERE active.adapter_name = {_LATEST_VERSION_ADAPTER})"""  # noqa: S608 - module constants only.
_SELECT_CONFIGURATION = "SELECT " + _CONFIGURATION_SUMMARY_COLUMNS + " FROM configurations WHERE config_id = ?"  # noqa: S608 - module constants only.
# The one stated configurations listing order. ``created_at`` alone is not total — the clock
# can give two registrations one timestamp — so ``config_id`` makes the order deterministic.
_SELECT_CONFIGURATIONS = (
    "SELECT " + _CONFIGURATION_SUMMARY_COLUMNS + " FROM configurations ORDER BY created_at, config_id"  # noqa: S608 - module constants only.
)
# The paged configuration list is assembled from these fixed fragments; every value is bound.
# Newest first, with ``config_id`` breaking equal creation times, keyset paged like the run list.
_SELECT_CONFIGURATION_LIST = "SELECT " + _CONFIGURATION_SUMMARY_COLUMNS + " FROM configurations"  # noqa: S608 - module constants only.
_CONFIGURATION_LIST_NAME = "configurations.name = ?"
_CONFIGURATION_LIST_AFTER = (
    "(configurations.created_at < ? OR (configurations.created_at = ? AND configurations.config_id < ?))"
)
_CONFIGURATION_LIST_ORDER = " ORDER BY configurations.created_at DESC, configurations.config_id DESC LIMIT ?"
_UPDATE_CONFIGURATION_NAME = "UPDATE configurations SET name = ? WHERE config_id = ?"
_INSERT_CONFIGURATION_VERSION = """INSERT INTO configuration_versions (config_id, registry_version, package_checksum,
declared_content, created_at, registered_by, registration_reason) VALUES (?, ?, ?, ?, ?, ?, ?)"""
# A version registered without validation (spec 025) has a row in its own table, so a database
# created by an earlier build gains it at start-up; no row reads as ``false``. The column is a
# correlated ``EXISTS`` rather than a join, so the unqualified fragments below stay unambiguous.
_INSERT_CONFIGURATION_VERSION_UNVALIDATED = (
    "INSERT INTO configuration_versions_unvalidated (config_id, registry_version) VALUES (?, ?)"
)
_UNVALIDATED_COLUMN = """EXISTS (SELECT 1 FROM configuration_versions_unvalidated AS unvalidated
WHERE unvalidated.config_id = configuration_versions.config_id
AND unvalidated.registry_version = configuration_versions.registry_version)"""
# The paged version list: summaries without the package, newest version first.
_CONFIGURATION_VERSION_SUMMARY_COLUMNS = (
    "config_id, registry_version, package_checksum, created_at, registered_by, registration_reason, "
    + _UNVALIDATED_COLUMN
)
_SELECT_CONFIGURATION_VERSION_LIST = (
    "SELECT " + _CONFIGURATION_VERSION_SUMMARY_COLUMNS + " FROM configuration_versions WHERE config_id = ?"  # noqa: S608 - module constants only.
)
_CONFIGURATION_VERSION_LIST_AFTER = " AND registry_version < ?"
_CONFIGURATION_VERSION_LIST_ORDER = " ORDER BY registry_version DESC LIMIT ?"
# For every version on one page, the newest run and the most recently applied run, in one query.
# The first branch ranks the version's runs by ``(started_at, run_id)`` descending. The applied
# branch ranks by ``(finished_at, run_id)`` descending: an apply advances the plan run in place,
# so ``started_at`` is when the plan was created, while ``finished_at`` is written with
# ``phase = 'applied'`` when the apply stage finishes. Each branch keeps its first row;
# ``ROW_NUMBER`` is available on SQLite 3.25+ and PostgreSQL. ``{0}`` is a list of ``?``.
_SELECT_LATEST_VERSION_RUNS = """SELECT registry_version, kind, run_id, phase, outcome, started_at, finished_at FROM (
SELECT registry_version, 'latest' AS kind, run_id, phase, outcome, started_at, finished_at,
ROW_NUMBER() OVER (PARTITION BY registry_version ORDER BY started_at DESC, run_id DESC) AS position
FROM product_runs WHERE config_id = ? AND registry_version IN ({0})
UNION ALL
SELECT registry_version, 'applied' AS kind, run_id, phase, outcome, started_at, finished_at,
ROW_NUMBER() OVER (PARTITION BY registry_version ORDER BY finished_at DESC, run_id DESC) AS position
FROM product_runs WHERE config_id = ? AND registry_version IN ({0}) AND phase = 'applied'
) ranked WHERE position = 1"""
_CONFIGURATION_VERSION_COLUMNS = (
    "config_id, registry_version, package_checksum, declared_content, created_at, " + _UNVALIDATED_COLUMN
)
_SELECT_FROM_CONFIGURATION_VERSIONS = "SELECT " + _CONFIGURATION_VERSION_COLUMNS + " FROM configuration_versions"  # noqa: S608 - module constants only.
_SELECT_CONFIGURATION_VERSION = _SELECT_FROM_CONFIGURATION_VERSIONS + " WHERE config_id = ? AND registry_version = ?"
_CONFIGURATION_VERSION_EXISTS = "SELECT 1 FROM configuration_versions WHERE config_id = ? AND registry_version = ?"
_SELECT_CONFIGURATION_VERSION_BY_CHECKSUM = (
    _SELECT_FROM_CONFIGURATION_VERSIONS + " WHERE config_id = ? AND package_checksum = ?"
)
_SELECT_CONFIGURATION_VERSIONS = _SELECT_FROM_CONFIGURATION_VERSIONS + " WHERE config_id = ? ORDER BY registry_version"
_SELECT_NEXT_CONFIGURATION_VERSION = (
    "SELECT COALESCE(MAX(registry_version) + 1, 1) FROM configuration_versions WHERE config_id = ?"
)

_INSERT_PRODUCT_RUN = """INSERT INTO product_runs (run_id, operation, configuration_reference, config_id,
registry_version, package_checksum, actor, audit_links, started_at, finished_at, phase, outcome, summary, results,
reconciliation_required, destination_branch, approved_by, approved_at, approved_checksum, approval_reason,
trigger_type, schedule_id, scheduled_start_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_PRODUCT_RUN_COLUMNS = """run_id, operation, configuration_reference, actor, audit_links, started_at,
finished_at, phase, outcome, summary, results, config_id, registry_version, package_checksum, reconciliation_required,
destination_branch, approved_by, approved_at, approved_checksum, approval_reason, trigger_type, schedule_id,
scheduled_start_at"""
_SELECT_PRODUCT_RUN = "SELECT " + _PRODUCT_RUN_COLUMNS + " FROM product_runs WHERE run_id = ?"  # noqa: S608 - module constants only.
# The run list is assembled from these fixed fragments only; every value is a bound parameter.
# The keyset predicate is the row comparison ``(started_at, run_id) < (?, ?)`` written out as an
# OR, which SQLite and PostgreSQL both evaluate identically over the UTC text timestamps.
_SELECT_PRODUCT_RUN_LIST = "SELECT " + _PRODUCT_RUN_COLUMNS + " FROM product_runs"  # noqa: S608 - module constants only.
_RUN_LIST_CONFIGURATION = "config_id = ?"
_RUN_LIST_VERSION = "registry_version = ?"
_RUN_LIST_TRIGGER_TYPE = "trigger_type = ?"
_RUN_LIST_SCHEDULE = "schedule_id = ?"
_RUN_LIST_SCHEDULED_START = "scheduled_start_at = ?"
_RUN_LIST_AFTER = "(started_at < ? OR (started_at = ? AND run_id < ?))"
_RUN_LIST_ORDER = " ORDER BY started_at DESC, run_id DESC LIMIT ?"
_SELECT_AUDIT_LINKS_FOR_RUNS = (
    "SELECT run_id, event_id FROM audit_events WHERE run_id IN ({}) ORDER BY created_at, event_id"
)
_SELECT_RUN_ARTIFACT_REFERENCES = """SELECT run_id, artifact_id, kind, media_type, digest, size, object_key,
manifest_key, created_at, expires_at, published, visibility FROM artifact_refs
WHERE run_id = ? AND published = 1 AND visibility = 'public' ORDER BY artifact_id"""
_SELECT_ARTIFACT_REFERENCE = """SELECT run_id, artifact_id, kind, media_type, digest, size, object_key,
manifest_key, created_at, expires_at, published, visibility FROM artifact_refs WHERE run_id = ? AND artifact_id = ?"""
_SELECT_ARTIFACT_REFERENCE_BY_VISIBILITY = """SELECT run_id, artifact_id, kind, media_type, digest, size, object_key,
manifest_key, created_at, expires_at, published, visibility FROM artifact_refs
WHERE run_id = ? AND artifact_id = ? AND visibility = ?"""
_SELECT_CONFIGURATION_BASELINE = """SELECT config_id, source_row_counts, runs_since_full_extract, updated_at
FROM configuration_baselines WHERE config_id = ?"""
# The table holds one row at most: `record_id` is always 1, so a write for another version or
# work pool replaces the first. A write for the same version and work pool changes nothing, so
# a repeated bootstrap on a converged deployment leaves the database as it was (spec 018 FR-010).
_UPSERT_BOOTSTRAP_RECORD = """INSERT INTO bootstrap_record (record_id, sync_version, work_pool, completed_at)
VALUES (1, ?, ?, ?)
ON CONFLICT (record_id) DO UPDATE SET sync_version = EXCLUDED.sync_version,
work_pool = EXCLUDED.work_pool, completed_at = EXCLUDED.completed_at
WHERE bootstrap_record.sync_version <> EXCLUDED.sync_version OR bootstrap_record.work_pool <> EXCLUDED.work_pool"""
_SELECT_BOOTSTRAP_RECORD = "SELECT sync_version, work_pool, completed_at FROM bootstrap_record WHERE record_id = 1"
# PostgreSQL's `undefined_table`: the bootstrap has never created the product schema here.
_POSTGRESQL_UNDEFINED_TABLE_CODE = "42P01"
_UPSERT_CONFIGURATION_BASELINE = """INSERT INTO configuration_baselines (config_id, source_row_counts,
runs_since_full_extract, updated_at) VALUES (?, ?, ?, ?)
ON CONFLICT (config_id) DO UPDATE SET source_row_counts = EXCLUDED.source_row_counts,
runs_since_full_extract = EXCLUDED.runs_since_full_extract, updated_at = EXCLUDED.updated_at"""
_INSERT_ARTIFACT_REFERENCE = """INSERT INTO artifact_refs (run_id, artifact_id, kind, media_type, digest, size,
object_key, manifest_key, created_at, expires_at, published, visibility)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_SELECT_PREFECT_EXECUTIONS = """SELECT run_id, flow_run_id, deployment_id, purpose, attempt, last_observed_state,
last_observed_at, submitted_at, claimed_at, claiming_worker_id, stalled_at, cancellation_requested_at,
cancellation_recovery_deadline_at, cancellation_receipt_id, cancellation_acknowledged_at, terminal_at, terminal_state,
terminal_outcome, position, source_read, destination_read, apply_progress, plan_step FROM prefect_executions
WHERE run_id = ? ORDER BY position"""
_INSERT_PREFECT_EXECUTION = """INSERT INTO prefect_executions (run_id, flow_run_id, deployment_id, purpose, attempt,
last_observed_state, last_observed_at, submitted_at, claimed_at, claiming_worker_id, stalled_at,
cancellation_requested_at, cancellation_recovery_deadline_at, cancellation_receipt_id, cancellation_acknowledged_at,
terminal_at, terminal_state, terminal_outcome, position, mutation_receipt_id, source_read, destination_read,
apply_progress, plan_step) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_INSERT_MUTATION_RECEIPT = """INSERT INTO mutation_receipts (receipt_id, actor, key_digest, operation,
target_run_id, request_fingerprint, reason, resource_kind, resource_id, run_id, prefect_key, state, response_status, response_body,
flow_run_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_SELECT_MUTATION_RECEIPT = """SELECT receipt_id, actor, key_digest, operation, target_run_id,
request_fingerprint, reason, resource_kind, resource_id, run_id, prefect_key, state, response_status, response_body, flow_run_id,
created_at, updated_at FROM mutation_receipts WHERE actor = ? AND key_digest = ?"""
# The receipt of one operation that holds a flow run ID; the oldest wins if two ever do.
_SELECT_MUTATION_RECEIPT_FOR_EXECUTION = """SELECT receipt_id, actor, key_digest, operation, target_run_id,
request_fingerprint, reason, resource_kind, resource_id, run_id, prefect_key, state, response_status, response_body, flow_run_id,
created_at, updated_at FROM mutation_receipts WHERE run_id = ? AND flow_run_id = ? AND operation = ?
ORDER BY created_at, receipt_id"""
_INSERT_AUDIT_EVENT = """INSERT INTO audit_events (event_id, run_id, actor, operation, reason, outcome, created_at,
event_type, config_id, registry_version, branch, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
_INSERT_AUDIT_EVENT_RESOURCE = "INSERT INTO audit_event_resources (event_id, kind, resource_id) VALUES (?, ?, ?)"
_AUDIT_EVENT_COLUMNS = (
    "event_id, run_id, actor, operation, reason, outcome, created_at, event_type, config_id, registry_version, "
    "branch, details"
)
_SELECT_AUDIT_EVENTS = f"SELECT {_AUDIT_EVENT_COLUMNS} FROM audit_events WHERE run_id = ? ORDER BY created_at, event_id"  # noqa: S608
_SELECT_ALL_AUDIT_EVENTS = f"SELECT {_AUDIT_EVENT_COLUMNS} FROM audit_events ORDER BY created_at, event_id"  # noqa: S608
_SELECT_AUDIT_EVENT_RESOURCES = "SELECT event_id, kind, resource_id FROM audit_event_resources WHERE event_id IN ({})"
# An event names one related resource; bound to (kind, resource_id).
_EVENT_HAS_RESOURCE = (
    "EXISTS (SELECT 1 FROM audit_event_resources AS resource WHERE resource.event_id = audit_events.event_id "
    "AND resource.kind = ? AND resource.resource_id = ?)"
)
# The fixed ORDER BY clause of an event list, by its order; no caller text reaches the statement.
_EVENT_ORDER_CLAUSES: dict[str, str] = {
    "asc": "ORDER BY created_at, event_id",
    "desc": "ORDER BY created_at DESC, event_id DESC",
}
# Event IDs read per related-resource query, well under SQLite's bound-parameter limit.
_EVENT_RESOURCE_BATCH = 500
_SELECT_AUDIT_LINKS = "SELECT event_id FROM audit_events WHERE run_id = ? ORDER BY created_at, event_id"

_SCHEDULE_COLUMNS = """schedule_id, name, config_id, registry_version, cron, timezone, operation, write_target,
write_when_left_out, left_out_set_by, left_out_set_at, overlap_policy, start_late_by_at_most_seconds, state,
state_reason, owner, consecutive_failures, last_start_at, prefect_schedule_id, prefect_synced, waiting_start_at,
created_at, updated_at"""
_INSERT_SCHEDULE = (
    "INSERT INTO schedules (" + _SCHEDULE_COLUMNS + ") VALUES (" + ", ".join("?" for _ in range(23)) + ")"  # noqa: S608 - module constants only.
)
_SELECT_SCHEDULE = "SELECT " + _SCHEDULE_COLUMNS + " FROM schedules WHERE schedule_id = ?"  # noqa: S608 - module constants only.
# Takes the write lock of one schedule row before anything is read from it, the same
# write-first pattern as the lock of a run row. Bound to the schedule ID.
_LOCK_SCHEDULE = "UPDATE schedules SET schedule_id = schedule_id WHERE schedule_id = ?"
# The schedule list is assembled from these fixed fragments; every value is bound. Newest
# first, with ``schedule_id`` breaking equal creation times, keyset paged like the run list.
_SELECT_SCHEDULE_LIST = "SELECT " + _SCHEDULE_COLUMNS + " FROM schedules"  # noqa: S608 - module constants only.
_SCHEDULE_LIST_CONFIGURATION = "config_id = ?"
_SCHEDULE_LIST_STATE = "state = ?"
_SCHEDULE_LIST_NOT_DELETED = "state <> 'deleted'"
_SCHEDULE_LIST_AFTER = "(created_at < ? OR (created_at = ? AND schedule_id < ?))"
_SCHEDULE_LIST_ORDER = " ORDER BY created_at DESC, schedule_id DESC LIMIT ?"
# What a change of a schedule writes. The admission of a start and the end of a scheduled run
# own ``last_start_at``, ``waiting_start_at`` and ``consecutive_failures``; the count is
# written here only to set it to zero.
_UPDATE_SCHEDULE = """UPDATE schedules SET registry_version = ?, cron = ?, timezone = ?, operation = ?, write_target = ?,
write_when_left_out = ?, left_out_set_by = ?, left_out_set_at = ?, overlap_policy = ?,
start_late_by_at_most_seconds = ?, state = ?, state_reason = ?, owner = ?, consecutive_failures = ?,
prefect_schedule_id = ?, prefect_synced = ?, updated_at = ? WHERE schedule_id = ?"""
# The state a schedule may move to, by its stored state (spec 021 data-model.md). A deleted
# schedule accepts no action. A paused schedule moves to `stopped` only when a resume finds a
# reason that stops it, in one write with the event of the stop.
_SCHEDULE_TRANSITIONS: dict[str, frozenset[str]] = {
    "active": frozenset({"active", "paused", "stopped", "deleted"}),
    "paused": frozenset({"paused", "active", "stopped", "deleted"}),
    "stopped": frozenset({"stopped", "active", "deleted"}),
}
_SCHEDULE_FIXED_FIELDS = ("name", "config_id", "created_at")
# The settings whose change ends the start that waits under the `queue` policy.
_SCHEDULE_WAIT_FIELDS = ("cron", "timezone", "overlap_policy", "operation")


def _ends_waiting_start(stored: ScheduleRecord, changed: ScheduleRecord) -> bool:
    """Whether a change of a schedule ends its waiting start: it is no longer active, or its cadence or policy changed."""
    if stored.waiting_start_at is None:
        return False
    return changed.state != "active" or any(
        getattr(changed, field) != getattr(stored, field) for field in _SCHEDULE_WAIT_FIELDS
    )


_SCHEDULE_BRANCH_COLUMNS = "run_id, schedule_id, branch, proposed_change_id, state, replaced_by_run_id, created_at"
_INSERT_SCHEDULE_BRANCH = (
    "INSERT INTO schedule_branches (" + _SCHEDULE_BRANCH_COLUMNS + ") VALUES (?, ?, ?, ?, ?, ?, ?)"  # noqa: S608 - module constants only.
)
_SELECT_SCHEDULE_BRANCH = "SELECT " + _SCHEDULE_BRANCH_COLUMNS + " FROM schedule_branches WHERE run_id = ?"  # noqa: S608 - module constants only.
_SELECT_SCHEDULE_BRANCHES = "SELECT " + _SCHEDULE_BRANCH_COLUMNS + " FROM schedule_branches WHERE schedule_id = ?"  # noqa: S608 - module constants only.
_SCHEDULE_BRANCH_ORDER = " ORDER BY created_at, run_id"
# The state a branch row may move to, by its stored state. ``removed``, ``replaced`` and
# ``kept`` are final.
_SCHEDULE_BRANCH_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"pending", "open", "removed", "replaced", "kept"}),
    "open": frozenset({"open", "replaced", "kept"}),
}
_SCHEDULE_BRANCH_FIXED_FIELDS = ("schedule_id", "branch", "created_at")
_EARLIER_BRANCH_STATES: tuple[ScheduleBranchState, ...] = ("pending", "open")
# The decision rows of automatic resume (spec 030, data-model.md).
_AUTOMATIC_RESUME_COLUMNS = (
    "run_id, interrupted_flow_run_id, cause, worker_name, state, decision, reason, reason_detail, "
    "operations_not_checked, start_after, check_flow_run_id, resume_flow_run_id, decided_at, updated_at"
)
_AUTOMATIC_RESUME_FIELDS = tuple(column.strip() for column in _AUTOMATIC_RESUME_COLUMNS.split(","))
_INSERT_AUTOMATIC_RESUME = (
    "INSERT INTO automatic_resumes (" + _AUTOMATIC_RESUME_COLUMNS + ") "
    "VALUES (" + ", ".join("?" for _ in _AUTOMATIC_RESUME_FIELDS) + ")"
)
_SELECT_AUTOMATIC_RESUMES = "SELECT " + _AUTOMATIC_RESUME_COLUMNS + " FROM automatic_resumes"  # noqa: S608 - module constants only.
_AUTOMATIC_RESUME_ORDER = " ORDER BY decided_at, run_id, interrupted_flow_run_id"
# The fields a move may change. The key, the cause, the worker and the insert time are fixed;
# the state changes through the move's own arguments.
_AUTOMATIC_RESUME_MOVABLE_FIELDS = frozenset(
    {
        "decision",
        "reason",
        "reason_detail",
        "operations_not_checked",
        "start_after",
        "check_flow_run_id",
        "resume_flow_run_id",
        "updated_at",
    }
)
# The states a row may move to, by its stored state (data-model.md, "State transitions").
# ``ended`` is final.
_AUTOMATIC_RESUME_TRANSITIONS: dict[AutomaticResumeState, frozenset[AutomaticResumeState]] = {
    "waiting-check": frozenset({"checking", "ended"}),
    "checking": frozenset({"waiting-resume", "ended"}),
    "waiting-resume": frozenset({"resuming", "ended"}),
    "resuming": frozenset({"ended"}),
}
# The run of one start of a schedule. Bound to the schedule ID and the start time in UTC.
_SELECT_RUN_OF_START = "SELECT run_id FROM product_runs WHERE schedule_id = ? AND scheduled_start_at = ?"
# The schedule of a scheduled run whose ``sync`` execution ended. A stage that a person
# starts on the run afterwards, such as an ``apply``, is not the end of the scheduled run.
# Bound to the run ID twice and the flow run ID.
_SELECT_SCHEDULE_OF_ENDED_SYNC = (
    "SELECT schedule_id FROM product_runs WHERE run_id = ? AND trigger_type = 'scheduled' AND EXISTS "
    "(SELECT 1 FROM prefect_executions WHERE prefect_executions.run_id = ? "
    "AND prefect_executions.flow_run_id = ? AND prefect_executions.purpose = 'sync')"
)
# The execution that an automatic resume row interrupted, for the automatic resume that the
# row started. Bound to the run ID and the flow run ID of the automatic resume.
_SELECT_EXECUTION_AN_AUTOMATIC_RESUME_RESUMED = (
    "SELECT interrupted_flow_run_id FROM automatic_resumes WHERE run_id = ? AND resume_flow_run_id = ?"
)
# The newest run of a configuration that has an execution with no terminal verdict, or an
# automatic resume row that is not ``ended`` (spec 030, research R11).
_SELECT_RUN_WITH_OPEN_EXECUTION = (
    "SELECT run_id FROM product_runs WHERE config_id = ? AND (EXISTS (SELECT 1 FROM prefect_executions "
    "WHERE prefect_executions.run_id = product_runs.run_id AND prefect_executions.terminal_at IS NULL) "
    "OR EXISTS (SELECT 1 FROM automatic_resumes WHERE automatic_resumes.run_id = product_runs.run_id "
    "AND automatic_resumes.state <> 'ended')) "
    "ORDER BY started_at DESC, run_id DESC LIMIT 1"
)
# One run of a configuration and its write executions that a worker claimed: one row per such
# execution with its flow run ID and terminal time, or one row with both empty when it has none.
# No row when the run does not exist or belongs to another configuration. Bound with
# ``WRITE_PURPOSES``, then the run ID, then the configuration ID. A worker claims its execution
# before any other work, so an execution that no worker claimed cannot hold the configuration's
# write guard. The terminal times are compared in Python, not as text: they are written with
# ``isoformat()``, so their offsets are not guaranteed to be the same.
_SELECT_RUN_WRITE_STATE = (
    "SELECT prefect_executions.flow_run_id, prefect_executions.terminal_at "  # noqa: S608 - placeholders only.
    "FROM product_runs LEFT JOIN prefect_executions "
    "ON prefect_executions.run_id = product_runs.run_id AND prefect_executions.claimed_at IS NOT NULL "
    f"AND prefect_executions.purpose IN ({', '.join('?' for _ in WRITE_PURPOSES)}) "
    "WHERE product_runs.run_id = ? AND product_runs.config_id = ?"
)
# The unresolved receipts of a stage operation on the runs of a configuration, newest run
# first. Built from ``_ARBITRATED_OPERATIONS``, bound after the configuration ID.
_SELECT_UNRESOLVED_STAGE_RECEIPTS = (
    "SELECT product_runs.run_id, mutation_receipts.created_at FROM mutation_receipts "  # noqa: S608 - placeholders only.
    "JOIN product_runs ON product_runs.run_id = mutation_receipts.run_id "
    "WHERE product_runs.config_id = ? AND mutation_receipts.state <> 'accepted' "
    f"AND mutation_receipts.operation IN ({', '.join('?' for _ in _ARBITRATED_OPERATIONS)}) "
    "ORDER BY product_runs.started_at DESC, product_runs.run_id DESC"
)
# The status of the receipt that the admission of a scheduled start writes already accepted.
_SCHEDULED_START_STATUS = 202


@dataclass(frozen=True)
class HolderState:
    """What the run records say about the run named as a write guard's holder.

    ``writing`` is true while that run has a write execution that a worker claimed and that
    has no terminal verdict. ``write_ended_at`` is the latest terminal time of the run's claimed
    write executions, in UTC, or ``None`` when none of them has ended.
    """

    writing: bool
    write_ended_at: datetime | None = None


class DuplicateRunError(ValueError):
    """The requested stable Sync run ID already exists."""


class EarlierProductDatabaseError(RuntimeError):
    """The product database was created by an earlier build: it lacks a column this build stores, or holds one it dropped.

    The message names the tables and their columns, and no value of the database.
    """

    def __init__(
        self, missing: Mapping[str, Sequence[str]], removed: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        removed = removed or {}
        columns = "; ".join(
            [f"table {table!r} lacks {', '.join(names)}" for table, names in missing.items()]
            + [f"table {table!r} holds the removed {', '.join(names)}" for table, names in removed.items()]
        )
        super().__init__(
            "The product database was created by an earlier build of Infrahub Sync and cannot be used: "
            f"{columns}. Infrahub Sync does not upgrade a product database in place. Replace it with a new, "
            "empty database, then start Infrahub Sync again."
        )
        self.missing = {table: tuple(names) for table, names in missing.items()}
        self.removed = {table: tuple(names) for table, names in removed.items()}


class DuplicateConfigurationNamesError(RuntimeError):
    """The product database holds several configurations with the same name.

    An earlier build allowed it; this build requires a name to be unique among configurations.
    ``duplicates`` maps each such name to the IDs of the configurations that have it.
    """

    def __init__(self, duplicates: Mapping[str, Sequence[str]]) -> None:
        names = "; ".join(f"{name!r} ({', '.join(ids)})" for name, ids in duplicates.items())
        super().__init__(
            "The product database holds several configurations with the same name, which this build of "
            f"Infrahub Sync does not allow: {names}. Infrahub Sync does not change the configurations itself. "
            "With the earlier build, register a new version with another name for all but one configuration "
            "of each name, or replace the database with a new, empty one. Then start Infrahub Sync again."
        )
        self.duplicates = {name: tuple(ids) for name, ids in duplicates.items()}


class ProductStoreProviderError(RuntimeError):
    """A driver-neutral durable-provider failure with an optional SQLSTATE."""

    def __init__(self, *, sqlstate: str | None = None) -> None:
        super().__init__("product store provider failed")
        self.sqlstate = sqlstate


class DuplicateArtifactError(ValueError):
    """The artifact ID or immutable object key is already reserved or published."""


class DuplicatePrefectExecutionError(ValueError):
    """The Prefect flow-run ID is already linked to this Sync run."""


class WriteAdmissionConflictError(ValueError):
    """A product run cannot admit another execution while a cancellation is in flight."""


class ArtifactUnavailableError(RuntimeError):
    """A referenced artifact is not available as a complete, valid publication."""


class AdapterFileKeyError(ValueError):
    """An adapter name, an adapter version or a checksum cannot be part of the key of an adapter file."""


class AdapterFileStoreError(RuntimeError):
    """The object store could not store or delete an adapter file. Nothing is known to be written."""

    def __init__(self) -> None:
        super().__init__("the object store could not store or delete the adapter file")


class AdapterFileUnavailableError(RuntimeError):
    """The object of an adapter file is missing, or the object store could not be read."""

    def __init__(self) -> None:
        super().__init__("the adapter file cannot be read from the object store")


class AdapterFileTooLargeError(ValueError):
    """The recorded size of an adapter file is over the limit of the reader. Nothing was read.

    The object and its record can agree: the limit of this deployment is lower than the size of
    a file that was registered under a higher limit.
    """

    def __init__(self) -> None:
        super().__init__("the adapter file is larger than the limit on an adapter file")


class AdapterFileChecksumError(ValueError):
    """The size or the SHA-256 of an adapter file differs from the size or the checksum that names it."""

    def __init__(self) -> None:
        super().__init__("the adapter file does not have the size and the SHA-256 that its record states")


class RunNotFoundError(ValueError):
    """A requested mutation targets a Sync run ID that does not exist."""


class ConfigurationNotFoundError(ValueError):
    """A requested mutation targets a configuration ID that does not exist."""


class ConfigurationVersionAllocationError(ValueError):
    """Every allocation attempt for a new configuration version was exhausted by contention."""


class DuplicateConfigurationError(ValueError):
    """The generated configuration ID already exists."""


class ConfigurationNameInUseError(ValueError):
    """Raised when another configuration already has the name of the package.

    ``config_id`` and ``name`` identify that configuration.
    """

    def __init__(self, *, config_id: str, name: str) -> None:
        self.config_id = config_id
        self.name = name
        super().__init__(f"a configuration named {name!r} already exists ({config_id})")


class ScheduleNotFoundError(ValueError):
    """Raised when no schedule, or no schedule branch, is stored under the given identifier."""


class ScheduleNameInUseError(ValueError):
    """Raised when a schedule that is not deleted already has the requested name."""


class ScheduleExistsForConfigurationError(ValueError):
    """Raised when the configuration already has a schedule that is not deleted.

    ``schedule_id`` and ``name`` identify that schedule.
    """

    def __init__(self, *, config_id: str, schedule_id: str, name: str) -> None:
        self.config_id = config_id
        self.schedule_id = schedule_id
        self.name = name
        super().__init__(f"configuration {config_id!r} already has the schedule {name!r} ({schedule_id})")


class ScheduleVersionNotValidForAdapterError(ValueError):
    """The configuration version of a schedule has an error finding with the active version of its adapter.

    The transaction that would write the schedule locks the active version of the adapter that
    the source of the version names, and validates the version with it when no validation of the
    pair is recorded (spec 031, FR-026b). An install or an activation that committed after an
    earlier validation leads here. ``validation`` holds
    the findings. Nothing was written.
    """

    def __init__(self, validation: AdapterValidation) -> None:
        self.validation = validation
        super().__init__("the configuration version has an error finding with the adapter version in use")


class ScheduleDeletedError(ValueError):
    """Raised when a change is requested on a deleted schedule, which accepts no action."""


class ScheduleTransitionError(ValueError):
    """Raised when a schedule or a schedule branch is asked to move to a state it cannot reach."""


class ScheduleChangedError(ValueError):
    """Raised when a write was decided from a schedule that no longer matches the stored one.

    Nothing is written. The caller reads the schedule again and decides again.
    """


class ScheduledStartAlreadyRecordedError(ValueError):
    """Raised when a start that created no run is admitted again, or a start earlier than the last one.

    The start was already recorded, as skipped or as missed, so nothing is written a second time.
    """


_DUPLICATE_CREDENTIAL_MESSAGE = "The store already holds this token or session"


class _Cursor(Protocol):
    rowcount: int

    def execute(self, operation: str, parameters: Sequence[Any] = ()) -> _Cursor: ...

    def fetchone(self) -> Sequence[Any] | None: ...

    def fetchall(self) -> Sequence[Sequence[Any]]: ...

    def close(self) -> None: ...


class DBAPIConnection(Protocol):
    """Minimal synchronous DB-API connection required by the PostgreSQL profile."""

    def cursor(self) -> _Cursor: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def close(self) -> None: ...


class _RunStore(Protocol):  # pylint: disable=too-many-public-methods
    def create(self, run: ProductRun) -> None: ...

    def lookup(self, run_id: str) -> LookupResult[ProductRun]: ...

    def exists(self, run_id: str) -> bool: ...

    def reserve_artifact(self, reference: ArtifactReference) -> None: ...

    def mark_artifact_published(self, reference: ArtifactReference) -> None: ...

    def lookup_artifact_reference(
        self, run_id: str, artifact_id: str, *, visibility: Literal["public", "internal"] | None = None
    ) -> LookupResult[tuple[ArtifactReference, bool]]: ...

    def has_pending_artifacts(self, run_id: str) -> bool: ...

    def lookup_configuration_baseline(self, config_id: str) -> LookupResult[ConfigurationBaseline]: ...

    def write_bootstrap_record(self, record: BootstrapRecord) -> None: ...

    def add_prefect_execution(
        self, run_id: str, link: PrefectExecutionLink, *, receipt_id: str, allocate_attempt: bool = False
    ) -> PrefectExecutionLink: ...

    def observe_prefect_execution(
        self, run_id: str, flow_run_id: str, *, state: str | None, observed_at: datetime
    ) -> None: ...

    def record_side_reads(self, run_id: str, flow_run_id: str, documents: Mapping[Side, Mapping[str, Any]]) -> bool: ...

    def record_apply_progress(self, run_id: str, flow_run_id: str, document: ApplyProgress) -> ApplyProgressSave: ...

    def record_plan_step(self, run_id: str, flow_run_id: str, document: Mapping[str, Any]) -> bool: ...

    def claim_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        claimed_at: datetime,
        admission_deadline_at: datetime,
        claim_verifier: str,
        expected_stage: str | None,
    ) -> bool: ...

    def last_write_actor(self, run_id: str) -> str | None: ...

    def mark_execution_stalled(self, run_id: str, flow_run_id: str, *, stalled_at: datetime) -> bool: ...

    def abandon_execution(self, run_id: str, flow_run_id: str, *, terminal_at: datetime) -> bool: ...

    def interrupt_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_at: datetime,
        event: AuditEvent | None = None,
        automatic_resume: AutomaticResume | None = None,
        automatic_resume_event: AuditEvent | None = None,
    ) -> bool: ...

    def automatic_resumes_of(self, run_id: str) -> tuple[AutomaticResume, ...]: ...

    def automatic_resume_counts(self, run_ids: Sequence[str]) -> dict[str, int]: ...

    def open_automatic_resumes(self) -> tuple[AutomaticResume, ...]: ...

    def move_automatic_resume(
        self,
        run_id: str,
        interrupted_flow_run_id: str,
        *,
        from_state: AutomaticResumeState,
        to_state: AutomaticResumeState,
        event: AuditEvent | None = None,
        **fields: object,
    ) -> bool: ...

    def commit_claimed_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        terminal_at: datetime,
        terminal_state: Literal["completed", "failed", "interrupted"],
        terminal_outcome: Literal["succeeded", "failed", "ambiguous"],
        writeback: ExecutionWriteback,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
    ) -> bool: ...

    def request_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        requested_at: datetime,
        recovery_deadline_at: datetime,
        recovery_seconds: float,
        expected_latest_position: int,
        receipt_id: str,
    ) -> bool: ...

    def acknowledge_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        acknowledged_at: datetime,
        response_status: int,
        response_body: Mapping[str, Any],
        event: AuditEvent | None = None,
        refusal_events: Mapping[int, AuditEvent] | None = None,
    ) -> bool: ...

    def cancel_execution(
        self, run_id: str, flow_run_id: str, *, terminal_at: datetime, event: AuditEvent | None = None
    ) -> bool: ...

    def expire_execution_cancellation(self, run_id: str, flow_run_id: str, *, terminal_at: datetime) -> bool: ...

    def pending_executions(self) -> tuple[tuple[str, PrefectExecutionLink], ...]: ...

    def reserve_mutation(
        self, receipt: MutationReceipt, run: ProductRun | None, *, admit_write: bool = False
    ) -> tuple[MutationReceipt, bool]: ...

    def reserve_resume(self, run_id: str, receipt: MutationReceipt) -> tuple[MutationReceipt, bool]: ...

    def lookup_mutation(self, actor: str, key_digest: str) -> LookupResult[MutationReceipt]: ...

    def record_approval(
        self,
        run_id: str,
        approval: RunApproval,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        updated_at: datetime,
        events: Sequence[AuditEvent] = (),
    ) -> bool: ...

    def cancel_planned_run(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        cancelled_at: datetime,
        updated_at: datetime,
        events: Sequence[AuditEvent] = (),
    ) -> bool: ...

    def lookup_mutation_for_execution(
        self, run_id: str, flow_run_id: str, operation: str
    ) -> LookupResult[MutationReceipt]: ...

    def complete_mutation(
        self,
        receipt_id: str,
        *,
        response_status: int,
        response_body: Mapping[str, Any],
        flow_run_id: str | None,
        updated_at: datetime,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
    ) -> MutationReceipt: ...

    def claim_mutation(self, receipt_id: str, *, updated_at: datetime) -> bool: ...

    def release_mutation(self, receipt_id: str, *, updated_at: datetime) -> None: ...

    def record_audit(self, event: AuditEvent) -> None: ...

    def audit_events(self, run_id: str | None = None) -> tuple[AuditEvent, ...]: ...

    def list_events(
        self, filters: EventFilters, *, limit: int, offset: int, order: EventOrder = "asc"
    ) -> EventPage: ...

    def configuration_exists(self, config_id: str) -> bool: ...

    def create_configuration(
        self,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        declarations: DeclarationSource,
        validated: ValidatedAdapter | None = None,
    ) -> ConfigurationVersion: ...

    def add_configuration_version(
        self,
        config_id: str,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        declarations: DeclarationSource,
        validated: ValidatedAdapter | None = None,
    ) -> tuple[ConfigurationVersion, bool]: ...

    def lookup_configuration(self, config_id: str) -> LookupResult[ConfigurationSummary]: ...

    def lookup_configuration_version(
        self, config_id: str, registry_version: int
    ) -> LookupResult[ConfigurationVersion]: ...

    def configuration_version_exists(self, config_id: str, registry_version: int) -> bool: ...

    def list_configurations(self) -> tuple[ConfigurationSummary, ...]: ...

    def list_configuration_versions(self, config_id: str) -> tuple[ConfigurationVersion, ...]: ...

    def list_configuration_page(
        self, *, name: str | None = None, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationPage: ...

    def list_configuration_version_page(
        self, config_id: str, *, after: int | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationVersionPage: ...

    def list_runs(
        self, filters: RunFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> RunPage: ...

    def create_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        events: Sequence[AuditEvent] = (),
        declarations: DeclarationSource = PACKAGED_DECLARATIONS,
        secrets: Sequence[str] = (),
    ) -> None: ...

    def lookup_schedule(self, schedule_id: str) -> LookupResult[ScheduleRecord]: ...

    def list_schedules(
        self, filters: ScheduleFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> SchedulePage: ...

    def update_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        expected_updated_at: datetime | None = None,
        events: Sequence[AuditEvent] = (),
        declarations: DeclarationSource = PACKAGED_DECLARATIONS,
        secrets: Sequence[str] = (),
    ) -> ScheduleRecord: ...

    def record_schedule_prefect_sync(
        self,
        schedule_id: str,
        *,
        prefect_schedule_id: str | None,
        synced: bool,
        expected_updated_at: datetime | None = None,
    ) -> bool: ...

    def schedule_branches(
        self, schedule_id: str, *, states: Sequence[ScheduleBranchState] = ()
    ) -> tuple[ScheduleBranch, ...]: ...

    def lookup_schedule_branch(self, run_id: str) -> LookupResult[ScheduleBranch]: ...

    def update_schedule_branch(
        self, branch: ScheduleBranch, *, events: Sequence[AuditEvent] = ()
    ) -> ScheduleBranch: ...

    def record_branch_review_outcome(
        self,
        outcome: BranchReviewOutcome,
        *,
        events: Sequence[AuditEvent] = (),
        earlier_events: Mapping[str, Sequence[AuditEvent]] | None = None,
    ) -> BranchReviewOutcome: ...

    def admit_scheduled_start(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        schedule_id: str,
        scheduled_start_at: datetime,
        flow_run_id: str,
        worker_id: str,
        now: datetime,
        decision: ScheduledStartDecision,
        *,
        claim_verifier: str,
        receipt_age_limit: timedelta | None = None,
    ) -> ScheduledStartResult: ...

    def run_in_progress(self, config_id: str, now: datetime, receipt_age_limit: timedelta) -> str | None: ...

    def write_holder_state(self, run_id: str, config_id: str) -> HolderState | None: ...

    def create_account(
        self,
        *,
        name: str,
        password_hash: str | None,
        administrator: bool = False,
        environment_managed: bool = False,
        custodian_id: str | None = None,
        now: datetime | None = None,
        event_for: Callable[[str], AuditEvent] | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> Account: ...

    def lookup_account(self, account_id: str) -> Account | None: ...

    def lookup_account_by_name(self, name: str) -> Account | None: ...

    def lookup_accounts(self, account_ids: Sequence[str]) -> dict[str, Account]: ...

    def list_accounts(self, *, disabled: bool | None = None) -> tuple[Account, ...]: ...

    def handoff_required_for(self, account_id: str) -> tuple[str, ...]: ...

    def decide_account_role(
        self,
        receipt: MutationReceipt,
        role: Role,
        *,
        granted: bool,
        event: AuditEvent,
        credential_id: str | None = None,
    ) -> MutationReceipt: ...

    def review_role_request(
        self, receipt: MutationReceipt, *, approve: bool, credential_id: str | None = None
    ) -> AccountRoleRequest: ...

    def list_role_requests(self, actor: str, *, after: str, limit: int) -> tuple[AccountRoleRequest, ...]: ...

    def set_account_role(self, account_id: str, role: Role, *, granted: bool) -> bool: ...

    def set_account_level(
        self,
        account_id: str,
        *,
        administrator: bool,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        credential_id: str | None = None,
    ) -> bool: ...

    def set_account_password_hash(
        self, account_id: str, *, password_hash: str, now: datetime | None = None
    ) -> bool: ...

    def replace_account_password(
        self,
        account_id: str,
        *,
        password_hash: str,
        event: AuditEvent,
        keep_session_id: str | None = None,
        clear_sign_in_name: str | None = None,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
        handoff: bool = False,
        checked: Account | None = None,
    ) -> bool: ...

    def disable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool: ...

    def enable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool: ...

    def delete_account(
        self,
        account_id: str,
        *,
        event: AuditEvent,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> Account | None: ...

    def create_account_token(
        self,
        account_id: str,
        *,
        name: str,
        digest: str,
        expires_at: datetime | None = None,
        environment_managed: bool = False,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        issuing_credential: str | None = None,
    ) -> AccountToken: ...

    def list_account_tokens(self, account_id: str) -> tuple[AccountToken, ...]: ...

    def delete_account_token(
        self,
        account_id: str,
        token_id: str,
        *,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool: ...

    def delete_account_tokens(self, account_id: str) -> int: ...

    def create_account_session(
        self,
        account_id: str,
        *,
        digest: str,
        now: datetime | None = None,
        signed_in: Account | None = None,
        event: AuditEvent | None = None,
    ) -> AccountSession: ...

    def list_account_sessions(self, account_id: str) -> tuple[AccountSession, ...]: ...

    def delete_account_session(self, session_id: str, *, event: AuditEvent | None = None) -> bool: ...

    def delete_account_sessions(self, account_id: str) -> int: ...

    def resolve_digest(self, digest: str, *, now: datetime | None = None) -> ResolvedCredential | None: ...

    def apply_environment_account(
        self,
        *,
        name: str,
        password_hash_for: Callable[[str | None], str | None],
        token_name: str,
        token_digest: str | None,
        now: datetime | None = None,
        administrator: bool = True,
        claim_existing: bool = True,
    ) -> Account: ...

    def read_sign_in_attempt(self, name: str) -> SignInAttempt | None: ...

    def record_sign_in_failure(
        self, name: str, *, now: datetime | None = None, bound: int = SIGN_IN_ATTEMPTS_BOUND
    ) -> SignInAttempt: ...

    def clear_sign_in_attempts(
        self, name: str, *, event: AuditEvent | None = None, managed_target: tuple[str, AccountAuthority] | None = None
    ) -> bool: ...

    def create_stored_credential(
        self,
        *,
        name: str,
        description: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential: ...

    def lookup_stored_credential(self, name: str) -> StoredCredential | None: ...

    def list_stored_credentials(self, *, offset: int = 0, limit: int = DEFAULT_LIMIT) -> StoredCredentialPage: ...

    def change_stored_credential_value(
        self,
        *,
        name: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential: ...

    def set_stored_credential_description(
        self,
        *,
        name: str,
        description: str,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential: ...

    def delete_stored_credential(
        self, *, name: str, event_for: Callable[[StoredCredential], AuditEvent] | None = None
    ) -> StoredCredential: ...

    def lookup_stored_credential_revision(
        self, credential_id: str, revision: int
    ) -> StoredCredentialRevision | None: ...

    def record_version_credentials(
        self, config_id: str, registry_version: int, credentials: Mapping[CredentialBlock, str]
    ) -> None: ...

    def version_credentials(self, config_id: str, registry_version: int) -> dict[CredentialBlock, str]: ...

    def authorize_credential_release(
        self,
        claim: ReleaseClaim,
        *,
        uses: Sequence[CredentialUse] = (),
        event: AuditEvent | None = None,
    ) -> bool: ...

    def record_credential_uses(self, uses: Sequence[CredentialUse], *, event: AuditEvent | None = None) -> None: ...

    def credential_uses(self, run_id: str) -> tuple[CredentialUse, ...]: ...

    def register_adapter_version(
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterVersionChange: ...

    def remove_adapter_version(
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterVersionChange: ...

    def install_adapter_version(
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        reason: str,
        source: InstallSource,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction: ...

    def check_adapter_declaration(
        self,
        adapter_name: str,
        adapter_version: str,
        declaration: AdapterDeclaration,
        *,
        source: InstallSource,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
    ) -> AdapterAction: ...

    def activate_adapter_version(
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        reason: str,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction: ...

    def start_adapter_version(
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        cannot_run: Callable[[AdapterVersion], bool],
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction | None: ...

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None: ...

    def list_adapter_overviews(
        self, *, name: str | None = None, after: str | None = None, limit: int = DEFAULT_LIMIT
    ) -> AdapterOverviewPage: ...

    def read_not_valid_configurations(self, adapter_name: str) -> tuple[NotValidConfiguration, ...]: ...

    def read_adapter_history(
        self, adapter_name: str, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> HistoryPage: ...

    def read_adapter_history_entry(self, adapter_name: str, history_id: str) -> HistoryEntry | None: ...

    def read_adapter_history_findings(self, history_id: str) -> tuple[HistoryFinding, ...]: ...

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None: ...

    def list_adapter_versions(
        self,
        *,
        adapter_name: str | None = None,
        include_removed: bool = False,
        after: tuple[str, str] | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> AdapterVersionPage: ...

    def newest_supported_version(self, adapter_name: str, sync_version: str) -> AdapterVersion | None: ...

    def has_registered_adapter_version(self, adapter_name: str) -> bool: ...

    def adapter_health_summary(self) -> AdapterHealthSummary: ...

    def validate_version_for_adapter(
        self,
        config_id: str,
        registry_version: int,
        *,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        expected: AdapterVersionRef | None = None,
    ) -> AdapterValidation | None: ...

    def record_run_adapter_use(
        self, run_id: str, *, adapter_name: str, adapter_version: str, sha256_hex: str, now: datetime | None = None
    ) -> RunAdapterUse: ...

    def read_run_adapter_use(self, run_id: str) -> RunAdapterUse | None: ...

    def run_adapter_uses(self, run_ids: Sequence[str]) -> dict[str, RunAdapterUse]: ...

    def create_build_job(self, new: NewBuildJob, *, now: datetime | None = None) -> BuildJob: ...

    def read_build_job(self, build_job_id: str) -> BuildJob | None: ...

    def take_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        claim_verifier: str,
        time_limit_seconds: float | None = None,
        now: datetime | None = None,
    ) -> BuildJob: ...

    def record_build_source(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        git_commit: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
    ) -> BuildJob: ...

    def renew_build_deadline(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        time_limit_seconds: float,
    ) -> BuildJob: ...

    def end_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        state: Literal["built", "failed"],
        cause: str | None = None,
        sha256_hex: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
        history_id: str | None = None,
        install_result: Mapping[str, Any] | None = None,
        cause_library: str | None = None,
        cause_library_version: str | None = None,
        cause_address: str | None = None,
        now: datetime | None = None,
    ) -> BuildJob: ...

    def record_build_install(self, build_job_id: str, *, history_id: str) -> BuildJob: ...

    def end_lost_build_jobs(
        self, *, live_workers: Collection[str] | None, grace_seconds: float, now: datetime | None = None
    ) -> tuple[BuildJob, ...]: ...

    def end_waiting_build_job(self, build_job_id: str, *, now: datetime | None = None) -> BuildJob: ...

    def end_waiting_build_jobs(self, *, limit_seconds: float, now: datetime | None = None) -> tuple[BuildJob, ...]: ...

    def read_adapter_source(self, name: str) -> AdapterSource | None: ...

    def list_adapter_sources(self) -> tuple[AdapterSource, ...]: ...

    def create_adapter_source(
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
    ) -> AdapterSource: ...

    def set_adapter_source_token(
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
    ) -> AdapterSource: ...

    def delete_adapter_source(
        self, *, name: str, event_for: Callable[[AdapterSource], AuditEvent] | None = None
    ) -> AdapterSource: ...

    def create_adapter_source_build_job(
        self, name: str, job_for: Callable[[AdapterSource], NewBuildJob], *, now: datetime | None = None
    ) -> BuildJob: ...

    def record_results(self, run_id: str, results: Mapping[str, Any]) -> None: ...

    def finish(
        self,
        run_id: str,
        *,
        phase: str,
        outcome: str,
        finished_at: datetime,
        summary: Mapping[str, Any],
        results: Mapping[str, Any],
    ) -> None: ...


class _RelationalRunStore:  # pylint: disable=too-many-public-methods
    """Small SQL implementation shared by the SQLite and PostgreSQL profiles."""

    def __init__(
        self,
        connect: Callable[[], DBAPIConnection],
        *,
        placeholder: str,
        dialect: Literal["sqlite", "postgresql"],
        initialization_retry_codes: frozenset[str] = frozenset(),
    ) -> None:
        self._connect = connect
        self._placeholder = placeholder
        self._dialect = dialect
        self._initialization_retry_codes = initialization_retry_codes
        self._initialize()

    def _build_time(self, cursor: _Cursor) -> datetime:
        """Read the database wall clock for build claims, renewal and credential release.

        PostgreSQL's transaction timestamp can predate a wait on the build row.
        """
        if self._dialect == "postgresql":
            cursor.execute("SELECT clock_timestamp()")
        else:
            cursor.execute("SELECT strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')")
        row = cursor.fetchone()
        assert row is not None
        value = row[0]
        return value if isinstance(value, datetime) else datetime.fromisoformat(value)

    def _sql(self, statement: str) -> str:
        """Translate placeholders in module-owned SQL without string literals containing ``?``."""
        return statement.replace("?", self._placeholder)

    @contextmanager
    def _reading(self) -> Iterator[_Cursor]:
        """Yield a cursor on a new connection, then close both without committing."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                yield cursor
            finally:
                cursor.close()
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[_Cursor]:
        """Yield a cursor on a new connection and commit when the block ends.

        An exception from the block or from the commit rolls the transaction back and is
        raised again. The cursor and then the connection are closed either way.
        """
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                yield cursor
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        finally:
            connection.close()

    def _initialize(self) -> None:
        for attempt in range(_SCHEMA_INITIALIZATION_ATTEMPTS):
            connection = self._connect()
            try:
                cursor = connection.cursor()
                try:
                    if self._dialect == "postgresql":
                        cursor.execute(_POSTGRESQL_SCHEMA_INITIALIZATION_LOCK)
                    # Before any statement: SQLite commits each DDL statement on its own, so
                    # a later refusal would leave the new tables on the earlier database. The
                    # duplicate names would also make the unique index on the configuration
                    # name fail with a message that names no configuration.
                    self._refuse_earlier_database(cursor)
                    self._refuse_duplicate_configuration_names(cursor)
                    for statement in _SCHEMA.split(";"):
                        if statement.strip():
                            cursor.execute(statement)
                    # Claim the migration in this transaction. SQLite takes its writer lock here;
                    # PostgreSQL already holds the initialization advisory lock.
                    cursor.execute(
                        "INSERT INTO store_migrations (name) VALUES ('account-roles-viewer') ON CONFLICT (name) DO NOTHING"
                    )
                    if cursor.rowcount == 1:
                        cursor.execute(
                            "INSERT INTO account_roles (account_id, role) SELECT account_id, 'viewer' FROM accounts "
                            "WHERE deleted_at IS NULL AND NOT administrator AND NOT environment_managed"
                        )
                    column_query = (
                        _SELECT_SQLITE_TABLE_COLUMNS if self._dialect == "sqlite" else _SELECT_POSTGRESQL_TABLE_COLUMNS
                    )
                    cursor.execute(self._sql(column_query), ("schedules",))
                    if "operation" not in {row[0] for row in cursor.fetchall()}:
                        cursor.execute("ALTER TABLE schedules ADD COLUMN operation TEXT NOT NULL DEFAULT 'sync'")
                    self._ensure_run_listing_indexes(cursor)
                    self._ensure_mutation_receipt_resource_constraint(cursor)
                    self._ensure_configuration_binding_constraint(cursor)
                    connection.commit()
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    # Synchronous DB-API drivers do not share a common error base; retry only
                    # the PostgreSQL SQLSTATEs in `initialization_retry_codes` (duplicate
                    # catalog entries and a deadlock).
                    connection.rollback()
                    if _sqlstate(exc) not in self._initialization_retry_codes:
                        raise
                    if attempt + 1 == _SCHEMA_INITIALIZATION_ATTEMPTS:
                        raise
                else:
                    return
                finally:
                    cursor.close()
            finally:
                connection.close()

    def _refuse_earlier_database(self, cursor: _Cursor) -> None:
        """Raise when a table of an earlier build lacks a column this build stores, or holds one it removed.

        A table that does not exist yet has no column, and is created whole afterwards. The
        column names are read from the catalog, so the check changes nothing and aborts no
        transaction.
        """
        statement = _SELECT_SQLITE_TABLE_COLUMNS if self._dialect == "sqlite" else _SELECT_POSTGRESQL_TABLE_COLUMNS
        missing: dict[str, tuple[str, ...]] = {}
        for table, required in _COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD.items():
            cursor.execute(self._sql(statement), (table,))
            present = {str(row[0]) for row in cursor.fetchall()}
            absent = tuple(column for column in required if column not in present)
            if present and absent:
                missing[table] = absent
        removed: dict[str, tuple[str, ...]] = {}
        for table, dropped in _COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD.items():
            cursor.execute(self._sql(statement), (table,))
            present = {str(row[0]) for row in cursor.fetchall()}
            held = tuple(column for column in dropped if column in present)
            if held:
                removed[table] = held
        if missing or removed:
            raise EarlierProductDatabaseError(missing, removed)

    def _refuse_duplicate_configuration_names(self, cursor: _Cursor) -> None:
        """Raise when several configurations have the same name; the check changes nothing.

        A database without a ``configurations`` table, or whose table has no ``name`` column,
        has no configuration name and passes.
        """
        statement = _SELECT_SQLITE_TABLE_COLUMNS if self._dialect == "sqlite" else _SELECT_POSTGRESQL_TABLE_COLUMNS
        cursor.execute(self._sql(statement), ("configurations",))
        if "name" not in {str(row[0]) for row in cursor.fetchall()}:
            return
        cursor.execute(_SELECT_DUPLICATE_CONFIGURATION_NAMES)
        duplicates: dict[str, list[str]] = {}
        for name, config_id in cursor.fetchall():
            duplicates.setdefault(str(name), []).append(str(config_id))
        if duplicates:
            raise DuplicateConfigurationNamesError(duplicates)

    @staticmethod
    def _ensure_run_listing_indexes(cursor: _Cursor) -> None:
        """Create the listing indexes, the unique indexes of names and the index of version credentials."""
        for statement in (
            *_RUN_LISTING_INDEXES,
            *_CONFIGURATION_UNIQUE_INDEXES,
            *_SCHEDULE_UNIQUE_INDEXES,
            *_STORED_CREDENTIAL_INDEXES,
        ):
            cursor.execute(statement)

    def _mutation_receipt_resource_constraint_exists(self, cursor: _Cursor) -> bool:
        if self._dialect == "sqlite":
            cursor.execute(
                self._sql("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN (?, ?)"),
                _SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES,
            )
            return {str(row[0]) for row in cursor.fetchall()} >= set(_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES)
        return self._postgresql_receipt_constraint_exists(cursor, _MUTATION_RECEIPT_RESOURCE_CONSTRAINT)

    def _postgresql_receipt_constraint_exists(self, cursor: _Cursor, name: str) -> bool:
        cursor.execute(
            self._sql(
                "SELECT 1 FROM information_schema.table_constraints "
                "WHERE table_name = ? AND constraint_name = ? AND table_schema = current_schema()"
            ),
            ("mutation_receipts", name),
        )
        return cursor.fetchone() is not None

    def _drop_earlier_mutation_receipt_resource_constraint(self, cursor: _Cursor) -> None:
        """Drop the receipt check of an earlier build, which refuses a resource kind this build adds.

        On SQLite, ``DROP TRIGGER IF EXISTS`` changes nothing when the trigger is absent. On
        PostgreSQL, the constraint is dropped only when the catalog names it, so a database that
        never had it receives no ``ALTER TABLE``.
        """
        if self._dialect == "sqlite":
            for name in _EARLIER_SQLITE_MUTATION_RECEIPT_RESOURCE_TRIGGER_NAMES:
                cursor.execute(f"DROP TRIGGER IF EXISTS {name}")
            return
        for name in _EARLIER_MUTATION_RECEIPT_RESOURCE_CONSTRAINTS:
            if self._postgresql_receipt_constraint_exists(cursor, name):
                cursor.execute(f"ALTER TABLE mutation_receipts DROP CONSTRAINT IF EXISTS {name}")

    def _ensure_mutation_receipt_resource_constraint(self, cursor: _Cursor) -> None:
        """Give mutation receipts their database-enforced resource shape.

        SQLite commits each ``CREATE TRIGGER`` on its own, so a start-up can stop between the
        two, and two processes can both find the pair incomplete. ``IF NOT EXISTS`` on each
        trigger makes both cases complete the pair instead of failing on the trigger that exists.
        """
        self._drop_earlier_mutation_receipt_resource_constraint(cursor)
        if self._mutation_receipt_resource_constraint_exists(cursor):
            return
        if self._dialect == "sqlite":
            cursor.execute(_SQLITE_MUTATION_RECEIPT_RESOURCE_INSERT_TRIGGER)
            cursor.execute(_SQLITE_MUTATION_RECEIPT_RESOURCE_UPDATE_TRIGGER)
        else:
            cursor.execute(
                f"ALTER TABLE mutation_receipts ADD CONSTRAINT {_MUTATION_RECEIPT_RESOURCE_CONSTRAINT} "
                f"CHECK ({_MUTATION_RECEIPT_RESOURCE_CHECK})"
            )

    def _configuration_binding_constraint_exists(self, cursor: _Cursor) -> bool:
        """Check for the binding safeguard by name instead of attempting and hoping.

        PostgreSQL has no ``ADD CONSTRAINT IF NOT EXISTS``, and a retry loop that tolerates
        the resulting ``42710`` only buys another attempt, not success: it re-raises once
        attempts run out, so a repeated construction over an existing database would
        still fail without this check.

        SQLite's enforcement is a *pair* of triggers (``BEFORE INSERT`` and ``BEFORE UPDATE``):
        both names must be present for the constraint to count as existing. Reporting existence
        from only one would let the other stay missing forever once construction is repeated,
        since a later construction would see the survivor and skip recreating the pair.

        The PostgreSQL query is schema-qualified: without ``table_schema = current_schema()``, a
        same-named constraint in another schema would satisfy this check and leave the current
        schema's table unguarded.
        """
        if self._dialect == "sqlite":
            cursor.execute(
                self._sql("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN (?, ?)"),
                _SQLITE_CONFIGURATION_BINDING_TRIGGER_NAMES,
            )
            found = {str(row[0]) for row in cursor.fetchall()}
            return found >= set(_SQLITE_CONFIGURATION_BINDING_TRIGGER_NAMES)
        cursor.execute(
            self._sql(
                "SELECT 1 FROM information_schema.table_constraints "
                "WHERE table_name = ? AND constraint_name = ? AND table_schema = current_schema()"
            ),
            ("product_runs", _CONFIGURATION_BINDING_CONSTRAINT),
        )
        return cursor.fetchone() is not None

    def _ensure_configuration_binding_constraint(self, cursor: _Cursor) -> None:
        """Refuse a partially bound run row before any writer exists to produce one.

        SQLite's enforcement is a pair of ``BEFORE INSERT``/``BEFORE UPDATE`` triggers;
        PostgreSQL's is a genuine multi-column ``CHECK`` constraint. Both are created only
        after ``_configuration_binding_constraint_exists`` reports they are still missing, so
        repeated construction over the same database is idempotent on both backends without
        depending on either an already-exists error or the surrounding retry loop.
        """
        if self._configuration_binding_constraint_exists(cursor):
            return
        if self._dialect == "sqlite":
            cursor.execute(_SQLITE_CONFIGURATION_BINDING_INSERT_TRIGGER)
            cursor.execute(_SQLITE_CONFIGURATION_BINDING_UPDATE_TRIGGER)
        else:
            cursor.execute(
                f"ALTER TABLE product_runs ADD CONSTRAINT {_CONFIGURATION_BINDING_CONSTRAINT} "
                f"CHECK ({_CONFIGURATION_BINDING_CHECK_EXPRESSION})"
            )

    def create(self, run: ProductRun) -> None:
        with self._transaction() as cursor:
            try:
                self._insert_product_run_row(cursor, run)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                # Synchronous DB-API drivers do not share an integrity-error
                # base class; inspect uniqueness only for the stable run ID.
                if _is_unique_violation(exc):
                    msg = f"Sync run ID {run.run_id!r} already exists"
                    raise DuplicateRunError(msg) from exc
                raise
            for position, link in enumerate(run.prefect_executions):
                # A link embedded in the run being created has no receipt to own it:
                # `reserve_mutation` is what mints one, and it runs against a run that
                # already exists. Stated rather than defaulted so a caller that does
                # have a receipt cannot append without naming it.
                self._insert_prefect_execution(cursor, run.run_id, link, position, mutation_receipt_id=None)

    def _insert_product_run(self, cursor: _Cursor, run: ProductRun) -> None:
        self._insert_product_run_row(cursor, run)
        for position, link in enumerate(run.prefect_executions):
            self._insert_prefect_execution(cursor, run.run_id, link, position, mutation_receipt_id=None)

    def _insert_product_run_row(self, cursor: _Cursor, run: ProductRun) -> None:
        cursor.execute(
            self._sql(_INSERT_PRODUCT_RUN),
            (
                run.run_id,
                run.operation,
                run.configuration_reference,
                run.config_id,
                run.registry_version,
                run.package_checksum,
                run.actor,
                _json(run.audit_links),
                # Stored as UTC so that text order equals time order when runs are listed,
                # even when an injected service clock is not UTC.
                _utc_iso(run.started_at),
                None if run.finished_at is None else _utc_iso(run.finished_at),
                run.phase,
                run.outcome,
                _json(run.summary),
                _json(run.results),
                run.reconciliation_required,
                run.destination_branch,
                *_approval_columns(run.approval),
                run.trigger_type,
                run.schedule_id,
                # Stored as UTC: the unique index compares text, so one instant written
                # with two offsets must be one value.
                None if run.scheduled_start_at is None else _utc_iso(run.scheduled_start_at),
            ),
        )

    def lookup(self, run_id: str) -> LookupResult[ProductRun]:
        with self._reading() as cursor:
            cursor.execute(
                self._sql(_SELECT_PRODUCT_RUN),
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return LookupResult(value=None, reason="run-not-found")
            cursor.execute(
                self._sql(_SELECT_RUN_ARTIFACT_REFERENCES),
                (run_id,),
            )
            references = cursor.fetchall()
            cursor.execute(
                self._sql(_SELECT_PREFECT_EXECUTIONS),
                (run_id,),
            )
            links = cursor.fetchall()
            cursor.execute(self._sql(_SELECT_AUDIT_LINKS), (run_id,))
            audit_links = cursor.fetchall()
        return LookupResult(value=_run_from_rows(row, references, links, audit_links))

    def exists(self, run_id: str) -> bool:
        """Return run existence without hydrating child records."""
        with self._reading() as cursor:
            cursor.execute(self._sql("SELECT 1 FROM product_runs WHERE run_id = ?"), (run_id,))
            return cursor.fetchone() is not None

    def reserve_artifact(self, reference: ArtifactReference) -> None:
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                self._insert_reference(cursor, reference, published=False)
                connection.commit()
            except Exception as exc:
                connection.rollback()
                if _is_unique_violation(exc):
                    msg = (
                        f"Artifact {reference.artifact_id!r} already has a pending or published reservation "
                        f"on run {reference.run_id!r}"
                    )
                    raise DuplicateArtifactError(msg) from exc
                raise
            finally:
                cursor.close()
        finally:
            connection.close()

    def mark_artifact_published(self, reference: ArtifactReference) -> None:
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE artifact_refs SET published = 1 WHERE run_id = ? AND artifact_id = ? "
                    "AND digest = ? AND object_key = ? AND manifest_key = ? AND published = 0"
                ),
                (
                    reference.run_id,
                    reference.artifact_id,
                    reference.digest,
                    reference.object_key,
                    reference.manifest_key,
                ),
            )
            _require_publication_marked(cursor, reference)

    def lookup_artifact_reference(
        self, run_id: str, artifact_id: str, *, visibility: Literal["public", "internal"] | None = None
    ) -> LookupResult[tuple[ArtifactReference, bool]]:
        """Resolve one reference, optionally only when it carries `visibility`."""
        with self._reading() as cursor:
            if visibility is None:
                cursor.execute(self._sql(_SELECT_ARTIFACT_REFERENCE), (run_id, artifact_id))
            else:
                cursor.execute(
                    self._sql(_SELECT_ARTIFACT_REFERENCE_BY_VISIBILITY),
                    (run_id, artifact_id, visibility),
                )
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="artifact-reference-not-found")
        return LookupResult(value=(_reference_from_row(row), bool(row[10])))

    def has_pending_artifacts(self, run_id: str) -> bool:
        with self._reading() as cursor:
            cursor.execute(
                self._sql("SELECT COUNT(*) FROM artifact_refs WHERE run_id = ? AND published = 0"),
                (run_id,),
            )
            row = cursor.fetchone()
        return row is not None and int(row[0]) > 0

    def add_prefect_execution(
        self,
        run_id: str,
        link: PrefectExecutionLink,
        *,
        receipt_id: str,
        allocate_attempt: bool = False,
    ) -> PrefectExecutionLink:
        last_conflict: BaseException | None = None
        for attempt in range(_PREFECT_POSITION_ATTEMPTS):
            connection = self._connect()
            try:
                cursor = connection.cursor()
                try:
                    cursor.execute(
                        self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"),
                        (run_id,),
                    )
                    cursor.execute(
                        self._sql(
                            "SELECT 1 FROM prefect_executions WHERE run_id = ? AND terminal_at IS NULL "
                            "AND cancellation_requested_at IS NOT NULL"
                        ),
                        (run_id,),
                    )
                    if cursor.fetchone() is not None:
                        _raise_active_cancellation_conflict(run_id)
                    self._require_append_owner(cursor, run_id, receipt_id, purpose=link.purpose)
                    cursor.execute(
                        self._sql("SELECT COALESCE(MAX(position) + 1, 0) FROM prefect_executions WHERE run_id = ?"),
                        (run_id,),
                    )
                    position_row = cursor.fetchone()
                    position = int(position_row[0]) if position_row is not None else 0
                    allocated_link = link
                    if allocate_attempt:
                        cursor.execute(
                            self._sql(
                                "SELECT COALESCE(MAX(attempt) + 1, 1) FROM prefect_executions "
                                "WHERE run_id = ? AND purpose = ?"
                            ),
                            (run_id, link.purpose),
                        )
                        attempt_row = cursor.fetchone()
                        ordinal = int(attempt_row[0]) if attempt_row is not None else 1
                        allocated_link = link.model_copy(update={"attempt": ordinal})
                    self._insert_prefect_execution(
                        cursor, run_id, allocated_link, position, mutation_receipt_id=receipt_id
                    )
                    connection.commit()
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    # DB-API drivers do not share an integrity-error base class;
                    # inspect only documented SQLite/PostgreSQL uniqueness markers.
                    connection.rollback()
                    if not _is_unique_violation(exc):
                        raise
                    last_conflict = exc
                else:
                    return allocated_link
                finally:
                    cursor.close()
            finally:
                connection.close()

            if self._prefect_execution_exists(run_id, link.flow_run_id):
                msg = f"Prefect flow-run ID {link.flow_run_id!r} is already linked to Sync run {run_id!r}"
                raise DuplicatePrefectExecutionError(msg) from last_conflict
            if attempt + 1 == _PREFECT_POSITION_ATTEMPTS:
                msg = f"Could not allocate a Prefect execution position for Sync run {run_id!r}"
                raise RuntimeError(msg) from last_conflict
        msg = "Prefect execution allocation loop exited unexpectedly"
        raise AssertionError(msg)

    def _require_append_owner(self, cursor: _Cursor, run_id: str, receipt_id: str, *, purpose: str) -> None:
        """Refuse an execution append that no unresolved receipt of this run owns.

        A receipt is unresolved until it carries a stored response, refusals included, so
        the append belongs to a submission still in flight, and it appends at most once. A
        write append additionally requires the run's write-admission row to name this exact
        receipt and this exact operation: the admission is what one request won, and nothing
        else may spend it. A run holding a write admission accepts no read append, except the
        ``verify`` a resumable run admitted (spec 016, research R5): its receipt must be a
        ``verify`` receipt, and the run must still be resumable under the lock the caller holds.
        A ``resume`` append requires a ``resume_admissions`` row naming this exact receipt.
        """
        cursor.execute(
            self._sql("SELECT 1 FROM mutation_receipts WHERE receipt_id = ? AND run_id = ? AND state <> 'accepted'"),
            (receipt_id, run_id),
        )
        if cursor.fetchone() is None:
            raise ValueError(_UNRESOLVED_APPEND_REFUSED)
        cursor.execute(
            self._sql("SELECT 1 FROM prefect_executions WHERE mutation_receipt_id = ?"),
            (receipt_id,),
        )
        if cursor.fetchone() is not None:
            raise ValueError(_REPEATED_APPEND_REFUSED)
        if purpose == "resume":
            cursor.execute(
                self._sql("SELECT 1 FROM resume_admissions WHERE run_id = ? AND receipt_id = ?"), (run_id, receipt_id)
            )
            if cursor.fetchone() is None:
                raise ValueError(_RESUMED_APPEND_REFUSED)
            return
        cursor.execute(self._sql("SELECT receipt_id, operation FROM write_admissions WHERE run_id = ?"), (run_id,))
        admission = cursor.fetchone()
        if purpose in _WRITE_OPERATIONS:
            if admission is None or (str(admission[0]), str(admission[1])) != (receipt_id, purpose):
                raise ValueError(_ADMITTED_APPEND_REFUSED)
            return
        if admission is not None and not (
            purpose == "verify"
            and self._receipt_operation(cursor, receipt_id) == "verify"
            and self._run_is_resumable(cursor, run_id)
        ):
            raise ValueError(_ADMITTED_APPEND_REFUSED)

    def _receipt_operation(self, cursor: _Cursor, receipt_id: str) -> str | None:
        cursor.execute(self._sql("SELECT operation FROM mutation_receipts WHERE receipt_id = ?"), (receipt_id,))
        row = cursor.fetchone()
        return None if row is None else str(row[0])

    def _insert_prefect_execution(
        self,
        cursor: _Cursor,
        run_id: str,
        link: PrefectExecutionLink,
        position: int,
        *,
        mutation_receipt_id: str | None,
    ) -> None:
        if link.plan_step is not None:
            # The same check as `record_plan_step`, before any SQL runs (FR-021).
            _check_plan_step_document(link.plan_step)
        cursor.execute(
            self._sql(_INSERT_PREFECT_EXECUTION),
            (
                run_id,
                link.flow_run_id,
                link.deployment_id,
                link.purpose,
                link.attempt,
                link.last_observed_state,
                _iso(link.last_observed_at),
                _iso(link.submitted_at),
                _iso(link.claimed_at),
                link.claiming_worker_id,
                _iso(link.stalled_at),
                _iso(link.cancellation_requested_at),
                _iso(link.cancellation_recovery_deadline_at),
                link.cancellation_receipt_id,
                _iso(link.cancellation_acknowledged_at),
                _iso(link.terminal_at),
                link.terminal_state,
                link.terminal_outcome,
                position,
                mutation_receipt_id,
                None if link.source_read is None else _json(link.source_read),
                None if link.destination_read is None else _json(link.destination_read),
                None if link.apply_progress is None else _json(link.apply_progress.model_dump(mode="json")),
                None if link.plan_step is None else _json(link.plan_step),
            ),
        )

    def _prefect_execution_exists(self, run_id: str, flow_run_id: str) -> bool:
        with self._reading() as cursor:
            cursor.execute(
                self._sql("SELECT 1 FROM prefect_executions WHERE run_id = ? AND flow_run_id = ?"),
                (run_id, flow_run_id),
            )
            return cursor.fetchone() is not None

    def observe_prefect_execution(
        self, run_id: str, flow_run_id: str, *, state: str | None, observed_at: datetime
    ) -> None:
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE prefect_executions SET last_observed_state = ?, last_observed_at = ? "
                    "WHERE run_id = ? AND flow_run_id = ?"
                ),
                (state, observed_at.isoformat(), run_id, flow_run_id),
            )
            _require_execution_observed(cursor, run_id, flow_run_id)

    def claim_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        claimed_at: datetime,
        admission_deadline_at: datetime,
        claim_verifier: str,
        expected_stage: str | None,
    ) -> bool:
        """Atomically assign an unclaimed, non-terminal execution to one worker."""
        statement = (
            "UPDATE prefect_executions SET claimed_at = ?, claiming_worker_id = ? "
            "WHERE run_id = ? AND flow_run_id = ? AND claimed_at IS NULL AND terminal_at IS NULL "
            "AND cancellation_requested_at IS NULL "
            "AND infrahub_sync_execution_timestamp_microseconds(submitted_at) "
            "> infrahub_sync_execution_timestamp_microseconds(?)"
            if self._dialect == "sqlite"
            else "UPDATE prefect_executions SET claimed_at = ?, claiming_worker_id = ? "
            "WHERE run_id = ? AND flow_run_id = ? AND claimed_at IS NULL AND terminal_at IS NULL "
            "AND cancellation_requested_at IS NULL "
            "AND CAST(submitted_at AS TIMESTAMPTZ) > CAST(? AS TIMESTAMPTZ)"
        )
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(statement),
                (claimed_at.isoformat(), worker_id, run_id, flow_run_id, admission_deadline_at.isoformat()),
            )
            if cursor.rowcount != 1:
                return False
            # The CAS above and the authorizer's account lock are in this transaction.
            # A role change therefore commits either before the actual claim or after it.
            cursor.execute(
                self._sql(
                    "SELECT e.purpose, r.actor FROM prefect_executions e LEFT JOIN mutation_receipts r "
                    "ON r.receipt_id = e.mutation_receipt_id AND r.run_id = e.run_id AND r.operation = e.purpose "
                    "WHERE e.run_id = ? AND e.flow_run_id = ?"
                ),
                (run_id, flow_run_id),
            )
            row = cursor.fetchone()
            assert row is not None
            purpose, actor = row
            if (expected_stage is not None and purpose != expected_stage) or not self._claim_authorized(
                cursor, run_id, purpose, actor
            ):
                # A refused claim can never be retried after a later grant. No worker acquired
                # a proof or dispatched writes. An interrupted run stays available for recovery.
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET claimed_at = NULL, claiming_worker_id = NULL, terminal_at = ?, "
                        "terminal_state = 'abandoned', terminal_outcome = 'abandoned' WHERE run_id = ? AND flow_run_id = ?"
                    ),
                    (_utc_iso(claimed_at), run_id, flow_run_id),
                )
                cursor.execute(
                    self._sql(_UPDATE_LATEST_EXECUTION_TERMINAL),
                    ("abandoned", "abandoned", _utc_iso(claimed_at), run_id, flow_run_id),
                )
                self._keep_interrupted_run_resumable(cursor, run_id)
                return False
            self._bind_execution_verifier(cursor, run_id, flow_run_id, claim_verifier)
            return True

    def _claim_authorized(self, cursor: _Cursor, run_id: str, purpose: str, actor: str | None) -> bool:
        if purpose not in WRITE_PURPOSES and actor != AUTOMATIC_RESUME_ACTOR:
            return True
        if actor == AUTOMATIC_RESUME_ACTOR:
            actor = self._last_write_actor(cursor, run_id)
        if actor is None:
            return False
        try:
            account = account_statements.lock_active_account(cursor, self._sql, actor)
        except account_statements.AccountNotActiveError:
            return False
        return Permission.APPLY in effective_permissions(
            account.roles,
            administrator=account.administrator,
            worker=account.environment_managed and account.name == "worker",
        )

    def _last_write_actor(self, cursor: _Cursor, run_id: str) -> str | None:
        # Automatic continuations use the last claimed human write, including a manual
        # takeover. A missing historical receipt makes the identity unprovable.
        cursor.execute(
            self._sql(
                "SELECT r.actor FROM prefect_executions e LEFT JOIN mutation_receipts r "
                "ON r.receipt_id = e.mutation_receipt_id AND r.run_id = e.run_id AND r.operation = e.purpose "
                "WHERE e.run_id = ? AND e.claimed_at IS NOT NULL AND e.purpose IN ('apply', 'sync', 'resume') "
                "AND (r.actor IS NULL OR r.actor <> ?) ORDER BY e.position DESC LIMIT 1"
            ),
            (run_id, AUTOMATIC_RESUME_ACTOR),
        )
        row = cursor.fetchone()
        return None if row is None else row[0]

    def last_write_actor(self, run_id: str) -> str | None:
        with self._reading() as cursor:
            return self._last_write_actor(cursor, run_id)

    def _bind_execution_verifier(self, cursor: _Cursor, run_id: str, flow_run_id: str, claim_verifier: str) -> None:
        cursor.execute(
            self._sql("INSERT INTO execution_release_claims (run_id, flow_run_id, verifier) VALUES (?, ?, ?)"),
            (run_id, flow_run_id, claim_verifier),
        )

    def record_side_reads(self, run_id: str, flow_run_id: str, documents: Mapping[Side, Mapping[str, Any]]) -> bool:
        """Store one or both sides' read documents in one write while the execution is not terminal.

        Returns whether a row changed. A write that arrives after the execution ended, for
        example from a worker that kept running after it was marked interrupted, changes
        nothing. Each side selects a column, so the sides are checked before any SQL runs.
        """
        if not documents:
            msg = "record_side_reads needs at least one side"
            raise ValueError(msg)
        columns = [_side_read_column(side) for side in documents]
        for side, document in documents.items():
            _check_side_read_document(side, document)
        assignments = ", ".join(f"{column} = ?" for column in columns)
        return self._execution_update(
            f"UPDATE prefect_executions SET {assignments} "  # noqa: S608 - columns from a fixed two-name map
            "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL",
            (*(_json(dict(document)) for document in documents.values()), run_id, flow_run_id),
        )

    def record_plan_step(self, run_id: str, flow_run_id: str, document: Mapping[str, Any]) -> bool:
        """Replace the plan step document of an execution while the execution is not terminal.

        Returns whether a row changed. A write that arrives after the execution's verdict, or
        for an execution the run does not have, changes nothing. The document is checked
        before any SQL runs (`_check_plan_step_document`).
        """
        _check_plan_step_document(document)
        return self._execution_update(
            "UPDATE prefect_executions SET plan_step = ? WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL",
            (_json(dict(document)), run_id, flow_run_id),
        )

    def record_apply_progress(self, run_id: str, flow_run_id: str, document: ApplyProgress) -> ApplyProgressSave:
        """Store a write execution's progress marker while the execution is not terminal.

        Returns `saved` when the row changed. A write that arrives after the execution ended,
        for example from a worker that kept running after liveness marked it interrupted,
        changes nothing and returns `ended`, so the worker can stop at once (spec 016, research
        R2 and R4); a write to an execution the run does not have returns `unknown`. The
        document is validated again before any SQL runs, so a caller that bypassed the model's
        checks cannot store another shape.

        The update and the read that explains a refused update share one transaction. An
        execution's `terminal_at` is only ever set, never cleared, so `ended` stays true once read.
        """
        checked = ApplyProgress.model_validate(document.model_dump())
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE prefect_executions SET apply_progress = ? "
                    "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL"
                ),
                (_json(checked.model_dump(mode="json")), run_id, flow_run_id),
            )
            answer: ApplyProgressSave = "saved"
            if cursor.rowcount != 1:
                cursor.execute(
                    self._sql("SELECT 1 FROM prefect_executions WHERE run_id = ? AND flow_run_id = ?"),
                    (run_id, flow_run_id),
                )
                answer = "unknown" if cursor.fetchone() is None else "ended"
        return answer

    def _run_is_resumable(self, cursor: _Cursor, run_id: str) -> bool:
        """Whether the run's write was interrupted and nothing holds the run now.

        A run is resumable when `reconciliation_required` is true, its phase is not
        `cancelled`, none of its executions is unfinished, and its plan is published (spec
        016 data-model.md "State rules", research R1 and R14). A `sync` whose worker was
        ended while it was still planning requires reconciliation, because a worker that
        liveness ended can still publish its plan and write; until that plan exists the run
        wrote nothing and there is nothing to resume.
        """
        cursor.execute(self._sql(_SELECT_RESUMABLE_RUN), (run_id, run_id, run_id, PLAN_ARTIFACT_ID))
        return cursor.fetchone() is not None

    def _plan_published(self, cursor: _Cursor, run_id: str) -> bool:
        """Whether the run's plan review document is published (see `_run_is_resumable`)."""
        cursor.execute(self._sql(_SELECT_PLAN_PUBLISHED), (run_id, PLAN_ARTIFACT_ID))
        return cursor.fetchone() is not None

    def mark_execution_stalled(self, run_id: str, flow_run_id: str, *, stalled_at: datetime) -> bool:
        """Record the first informational stall without changing claim eligibility."""
        return self._execution_update(
            "UPDATE prefect_executions SET stalled_at = ? WHERE run_id = ? AND flow_run_id = ? "
            "AND stalled_at IS NULL AND claimed_at IS NULL AND terminal_at IS NULL",
            (stalled_at.isoformat(), run_id, flow_run_id),
        )

    def abandon_execution(self, run_id: str, flow_run_id: str, *, terminal_at: datetime) -> bool:
        """Atomically terminalize an unclaimed execution and its owning product run."""
        return self._terminalize_execution(
            run_id,
            flow_run_id,
            terminal_at=terminal_at,
            claimed=False,
            terminal_state="abandoned",
            terminal_outcome="abandoned",
            phase="abandoned",
            outcome="abandoned",
        )

    def interrupt_execution(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_at: datetime,
        event: AuditEvent | None = None,
        automatic_resume: AutomaticResume | None = None,
        automatic_resume_event: AuditEvent | None = None,
    ) -> bool:
        """Atomically terminalize an orphaned claimed execution and its product run, with its event.

        ``automatic_resume``, when given, is inserted in the same transaction, and only when the
        execution moves to its interrupted verdict (spec 030, FR-013): a second interruption of
        the same execution changes nothing and inserts nothing. While the inserted row is not
        ``ended``, the end of a scheduled run is not counted yet (research R11).
        ``automatic_resume_event`` is the event of that decision, written with the row (FR-017).

        Raises:
            ValueError: ``automatic_resume`` names another run or another execution.
        """
        if automatic_resume is not None and (automatic_resume.run_id, automatic_resume.interrupted_flow_run_id) != (
            run_id,
            flow_run_id,
        ):
            msg = "an automatic resume record must name the run and the execution that are interrupted"
            raise ValueError(msg)
        return self._terminalize_execution(
            run_id,
            flow_run_id,
            terminal_at=terminal_at,
            claimed=True,
            terminal_state="interrupted",
            terminal_outcome="ambiguous",
            phase="interrupted",
            outcome="ambiguous",
            event=event,
            automatic_resume=automatic_resume,
            automatic_resume_event=automatic_resume_event,
        )

    def automatic_resumes_of(self, run_id: str) -> tuple[AutomaticResume, ...]:
        """Return the automatic resume rows of one run, oldest first."""
        with self._reading() as cursor:
            cursor.execute(
                self._sql(_SELECT_AUTOMATIC_RESUMES + " WHERE run_id = ?" + _AUTOMATIC_RESUME_ORDER), (run_id,)
            )
            return tuple(_automatic_resume_from_row(row) for row in cursor.fetchall())

    def automatic_resume_counts(self, run_ids: Sequence[str]) -> dict[str, int]:
        """Return, for each run of ``run_ids`` that has any, the number of rows whose resume Sync submitted.

        A row whose resume no worker picked up counts too (`AutomaticResume.resume_submitted`).
        """
        counts: dict[str, int] = {}
        unique = tuple(dict.fromkeys(run_ids))
        with self._reading() as cursor:
            for start in range(0, len(unique), _EVENT_RESOURCE_BATCH):
                batch = unique[start : start + _EVENT_RESOURCE_BATCH]
                placeholders = ", ".join("?" for _ in batch)
                cursor.execute(
                    self._sql(
                        "SELECT run_id, COUNT(*) FROM automatic_resumes "  # noqa: S608 - placeholders only.
                        f"WHERE resume_flow_run_id IS NOT NULL AND run_id IN ({placeholders}) GROUP BY run_id"
                    ),
                    batch,
                )
                counts.update({str(run_id): int(count) for run_id, count in cursor.fetchall()})
        return counts

    def open_automatic_resumes(self) -> tuple[AutomaticResume, ...]:
        """Return the automatic resume rows that are not ``ended``, oldest first."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_AUTOMATIC_RESUMES + " WHERE state <> 'ended'" + _AUTOMATIC_RESUME_ORDER))
            return tuple(_automatic_resume_from_row(row) for row in cursor.fetchall())

    def move_automatic_resume(
        self,
        run_id: str,
        interrupted_flow_run_id: str,
        *,
        from_state: AutomaticResumeState,
        to_state: AutomaticResumeState,
        event: AuditEvent | None = None,
        **fields: object,
    ) -> bool:
        """Move one automatic resume row from ``from_state`` to ``to_state`` and set ``fields``.

        The move is a compare-and-set on the row's key and its state, so when two Sync API
        processes move the same row, one of them moves it and the other gets ``False``
        (data-model.md, "State transitions"). ``fields`` must include ``updated_at``. The moved
        row is checked as an `AutomaticResume` before the transaction commits. ``event`` is
        written in the transaction of the move, and only when the row moved (FR-017). A move
        to ``ended`` with the decision ``no-resume`` counts a scheduled run as one failed run
        in the same transaction (`_settle_scheduled_run_end`, research R11).

        Raises:
            ValueError: ``fields`` names a field that a move cannot set or lacks ``updated_at``,
                the move is not one of the state transitions, or the moved row is not valid.
        """
        unknown = set(fields) - _AUTOMATIC_RESUME_MOVABLE_FIELDS
        if unknown:
            msg = f"a move of an automatic resume row cannot set {', '.join(sorted(unknown))}"
            raise ValueError(msg)
        if "updated_at" not in fields:
            msg = "a move of an automatic resume row must set updated_at"
            raise ValueError(msg)
        if to_state not in _AUTOMATIC_RESUME_TRANSITIONS.get(from_state, frozenset()):
            msg = f"an automatic resume row in the state {from_state!r} cannot move to the state {to_state!r}"
            raise ValueError(msg)
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    _SELECT_AUTOMATIC_RESUMES + " WHERE run_id = ? AND interrupted_flow_run_id = ? AND state = ?"
                ),
                (run_id, interrupted_flow_run_id, from_state),
            )
            row = cursor.fetchone()
            if row is None:
                return False
            stored = _automatic_resume_from_row(row)
            moved = AutomaticResume.model_validate({**stored.model_dump(), **fields, "state": to_state})
            names = sorted(fields)
            cursor.execute(
                self._sql(
                    "UPDATE automatic_resumes SET state = ?, "  # noqa: S608 - column names from a fixed set.
                    + ", ".join(f"{name} = ?" for name in names)
                    + " WHERE run_id = ? AND interrupted_flow_run_id = ? AND state = ?"
                ),
                (
                    to_state,
                    *(_automatic_resume_column_value(moved, name) for name in names),
                    run_id,
                    interrupted_flow_run_id,
                    from_state,
                ),
            )
            moved_row = cursor.rowcount == 1
            if moved_row and event is not None:
                self._insert_event(cursor, event)
            if moved_row and to_state == "ended" and moved.decision == "no-resume":
                # The run stays interrupted, so it counts as one failed run (research R11).
                self._settle_scheduled_run_end(
                    cursor, run_id, interrupted_flow_run_id, verdict="failed", ended_at=moved.updated_at
                )
            if moved_row and to_state == "resuming" and moved.resume_flow_run_id is not None:
                self._settle_resume_ended_before_its_move(
                    cursor, run_id, moved.resume_flow_run_id, ended_at=moved.updated_at
                )
        return moved_row

    def _settle_resume_ended_before_its_move(
        self, cursor: _Cursor, run_id: str, resume_flow_run_id: str, *, ended_at: datetime
    ) -> None:
        """Count a scheduled run whose automatic resume ended before the row named it (research R11).

        The end of an automatic resume counts for the run's ``sync`` through the row's
        ``resume_flow_run_id``, which the move to ``resuming`` sets after the submission. When a
        restart or a lost answer delays that move, the resume can end first, and its end then
        counted nothing. The move counts it here instead, with the verdict its end would have
        given. A resume that was interrupted and whose next row is not ``ended`` counts nothing:
        that row's end counts the run.

        The resume's execution row is locked before its verdict is read, so on PostgreSQL the
        transaction that ends the execution and this move cannot both miss each other: one
        waits for the other, and exactly one of them counts the run.
        """
        cursor.execute(
            self._sql("UPDATE prefect_executions SET flow_run_id = flow_run_id WHERE run_id = ? AND flow_run_id = ?"),
            (run_id, resume_flow_run_id),
        )
        cursor.execute(
            self._sql(
                "SELECT terminal_state, terminal_outcome FROM prefect_executions "
                "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NOT NULL"
            ),
            (run_id, resume_flow_run_id),
        )
        ended = cursor.fetchone()
        if ended is None:
            return
        cursor.execute(
            self._sql("SELECT state FROM automatic_resumes WHERE run_id = ? AND interrupted_flow_run_id = ?"),
            (run_id, resume_flow_run_id),
        )
        next_row = cursor.fetchone()
        if next_row is not None and str(next_row[0]) != "ended":
            return
        verdict = _scheduled_run_verdict(str(ended[0]), str(ended[1]))
        self._settle_scheduled_run_end(cursor, run_id, resume_flow_run_id, verdict=verdict, ended_at=ended_at)

    def commit_claimed_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        terminal_at: datetime,
        terminal_state: Literal["completed", "failed", "interrupted"],
        terminal_outcome: Literal["succeeded", "failed", "ambiguous"],
        writeback: ExecutionWriteback,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
    ) -> bool:
        """Commit one claimed worker verdict, its business writeback and its events together.

        ``event`` and then each event of ``events`` are written in the transaction of the
        verdict. The end of a scheduled run also updates its schedule's count of failed runs
        in a row in that transaction (`_settle_scheduled_run_end`).
        """
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET terminal_at = ?, terminal_state = ?, terminal_outcome = ? "
                        "WHERE run_id = ? AND flow_run_id = ? AND claimed_at IS NOT NULL "
                        "AND claiming_worker_id = ? AND terminal_at IS NULL"
                    ),
                    (
                        terminal_at.isoformat(),
                        terminal_state,
                        terminal_outcome,
                        run_id,
                        flow_run_id,
                        worker_id,
                    ),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                if isinstance(writeback, ExecutionFinishWriteback):
                    cursor.execute(
                        self._sql(_UPDATE_LATEST_EXECUTION_FINISH),
                        (
                            writeback.phase,
                            writeback.outcome,
                            _utc_iso(writeback.finished_at),
                            _json(writeback.summary),
                            _json(writeback.results),
                            run_id,
                            flow_run_id,
                        ),
                    )
                    # Only a write that actually succeeded may become the next run's
                    # safety reference. A failed or ambiguous terminal leaves the previous
                    # baseline standing, because it is still the last state known good.
                    if writeback.baseline is not None and (terminal_state, terminal_outcome) == (
                        "completed",
                        "succeeded",
                    ):
                        self._record_configuration_baseline(cursor, run_id, writeback.baseline, terminal_at)
                    # A `sync` that stopped after its plan, before any dispatch, gives back
                    # its write admission in this same transaction, so the team can apply
                    # the reviewed plan once (spec 007 FR-012, ADR 0020).
                    if _releases_write_admission(writeback, terminal_state, terminal_outcome):
                        cursor.execute(self._sql(_RELEASE_STOPPED_SYNC_ADMISSION), (run_id, run_id))
                    self._settle_own_branch(cursor, run_id, writeback, terminal_state, terminal_outcome)
                else:
                    cursor.execute(
                        self._sql(_SELECT_LATEST_EXECUTION_RESULTS),
                        (run_id, flow_run_id),
                    )
                    row = cursor.fetchone()
                    if row is not None:
                        current = _JSON_MAPPING_ADAPTER.validate_json(str(row[0]))
                        cursor.execute(
                            self._sql(_UPDATE_LATEST_EXECUTION_RESULTS),
                            (_json({**current, **writeback.results}), run_id, flow_run_id),
                        )
                cursor.execute(
                    self._sql(
                        "SELECT cancellation_receipt_id FROM prefect_executions WHERE run_id = ? AND flow_run_id = ? "
                        "AND cancellation_requested_at IS NOT NULL AND cancellation_acknowledged_at IS NULL"
                    ),
                    (run_id, flow_run_id),
                )
                cancellation = cursor.fetchone()
                if cancellation is not None:
                    receipt_id = str(cancellation[0])
                    self._complete_receipt_row(
                        cursor,
                        receipt_id,
                        response_status=409,
                        response_body=_cancellation_terminal_response(run_id, receipt_id),
                        flow_run_id=flow_run_id,
                        updated_at=terminal_at,
                    )
                self._record_write_ambiguity(
                    cursor,
                    run_id,
                    flow_run_id,
                    terminal_state=terminal_state,
                    terminal_outcome=terminal_outcome,
                )
                self._settle_resume(
                    cursor, run_id, flow_run_id, terminal_state=terminal_state, terminal_outcome=terminal_outcome
                )
                self._settle_scheduled_run_end(
                    cursor,
                    run_id,
                    flow_run_id,
                    verdict=_scheduled_run_verdict(terminal_state, terminal_outcome, writeback, flow_run_id),
                    ended_at=terminal_at,
                )
                for item in _merged_events(event, events):
                    self._insert_event(cursor, item)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            else:
                return True
            finally:
                cursor.close()
        finally:
            connection.close()

    def _settle_own_branch(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        run_id: str,
        writeback: ExecutionFinishWriteback,
        terminal_state: str,
        terminal_outcome: str,
    ) -> None:
        """Move the branch row of a run with branch review to ``removed`` when its committed result says so.

        The first part of ``branch_review`` is saved with the stage result (spec 021,
        data-model.md): a run whose plan held no operation deleted its own branch.
        """
        if _removed_own_branch(writeback, terminal_state, terminal_outcome):
            cursor.execute(
                self._sql("UPDATE schedule_branches SET state = 'removed' WHERE run_id = ? AND state = 'pending'"),
                (run_id,),
            )

    def _record_configuration_baseline(
        self,
        cursor: _Cursor,
        run_id: str,
        baseline: BaselineWriteback,
        updated_at: datetime,
    ) -> None:
        """Replace the run's configuration baseline inside the caller's transaction.

        The counts replace rather than merge: the baseline describes one run's source, so
        carrying forward a resource this configuration no longer extracts would let the
        next run's guardrail compare against something nothing produces any more.
        """
        cursor.execute(self._sql("SELECT config_id FROM product_runs WHERE run_id = ?"), (run_id,))
        run_row = cursor.fetchone()
        if run_row is None or run_row[0] is None:
            # A run with no registered configuration has nothing to scope a baseline to.
            return
        config_id = str(run_row[0])
        cursor.execute(self._sql(_SELECT_CONFIGURATION_BASELINE), (config_id,))
        stored = cursor.fetchone()
        previous = 0 if stored is None else int(stored[2])
        runs_since_full_extract = 0 if baseline.full_extract else previous + 1
        cursor.execute(
            self._sql(_UPSERT_CONFIGURATION_BASELINE),
            (
                config_id,
                _json(baseline.source_row_counts),
                runs_since_full_extract,
                updated_at.isoformat(),
            ),
        )

    def write_bootstrap_record(self, record: BootstrapRecord) -> None:
        """Replace the one bootstrap record when it names another version or work pool (spec 018 FR-007b)."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    self._sql(_UPSERT_BOOTSTRAP_RECORD),
                    (record.sync_version, record.work_pool, record.completed_at.isoformat()),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        finally:
            connection.close()

    def lookup_configuration_baseline(self, config_id: str) -> LookupResult[ConfigurationBaseline]:
        """Return the configuration's durable safety reference, if a write has set one."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION_BASELINE), (config_id,))
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="configuration-baseline-not-found")
        return LookupResult(
            value=ConfigurationBaseline.model_validate(
                {
                    "config_id": row[0],
                    "source_row_counts": _JSON_MAPPING_ADAPTER.validate_json(str(row[1])),
                    "runs_since_full_extract": row[2],
                    "updated_at": row[3],
                }
            )
        )

    def request_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        requested_at: datetime,
        recovery_deadline_at: datetime,
        recovery_seconds: float,
        expected_latest_position: int,
        receipt_id: str,
    ) -> bool:
        """Persist first cancellation intent on one link for one claimed receipt."""
        if not isfinite(recovery_seconds) or recovery_seconds <= 0:
            raise ValueError(_CANCELLATION_DEADLINE_ERROR)
        if recovery_deadline_at != requested_at + timedelta(seconds=recovery_seconds):
            raise ValueError(_CANCELLATION_DEADLINE_ERROR)
        with self._transaction() as cursor:
            cursor.execute(self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"), (run_id,))
            cursor.execute(
                self._sql(
                    "UPDATE prefect_executions SET cancellation_requested_at = ?, "
                    "cancellation_recovery_deadline_at = ?, cancellation_receipt_id = ? "
                    "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL "
                    "AND (SELECT COALESCE(MAX(position), -1) FROM prefect_executions WHERE run_id = ?) = ? "
                    "AND ((cancellation_requested_at IS NULL AND NOT EXISTS (SELECT 1 FROM prefect_executions "
                    "WHERE run_id = ? AND terminal_at IS NULL AND cancellation_requested_at IS NOT NULL)) "
                    "OR (cancellation_requested_at = ? AND cancellation_recovery_deadline_at = ? "
                    "AND cancellation_receipt_id = ?)) AND EXISTS (SELECT 1 FROM mutation_receipts "
                    "WHERE receipt_id = ? AND run_id = ? AND operation = 'cancel' AND state = 'processing')"
                ),
                (
                    requested_at.isoformat(),
                    recovery_deadline_at.isoformat(),
                    receipt_id,
                    run_id,
                    flow_run_id,
                    run_id,
                    expected_latest_position,
                    run_id,
                    requested_at.isoformat(),
                    recovery_deadline_at.isoformat(),
                    receipt_id,
                    receipt_id,
                    run_id,
                ),
            )
            updated = cursor.rowcount == 1
        return updated

    def acknowledge_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        acknowledged_at: datetime,
        response_status: int,
        response_body: Mapping[str, Any],
        event: AuditEvent | None = None,
        refusal_events: Mapping[int, AuditEvent] | None = None,
    ) -> bool:
        """Persist remote acknowledgement, the replay result and its event in one transaction.

        ``event`` is written only when the acknowledgement is accepted. When it is turned into
        an ambiguous (409) or unconfirmed (503) refusal, the event of ``refusal_events`` for
        that status is written instead, in the transaction that stores the refusal (FR-014).
        """
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET flow_run_id = flow_run_id "
                        "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL "
                        "AND cancellation_requested_at IS NOT NULL"
                    ),
                    (run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(
                        "SELECT claimed_at, cancellation_recovery_deadline_at, cancellation_receipt_id, "
                        "cancellation_acknowledged_at, purpose FROM prefect_executions "
                        "WHERE run_id = ? AND flow_run_id = ?"
                    ),
                    (run_id, flow_run_id),
                )
                row = _require_cancellation_receipt_row(cursor.fetchone())
                if row[3] is not None:
                    connection.commit()
                    return False
                receipt_id = str(row[2])
                claimed = row[0] is not None
                # A claimed apply or sync may already have reached the destination, so
                # acknowledgement cannot promise a clean stop however early it arrives.
                claimed_write = claimed and str(row[4]) in WRITE_PURPOSES
                if claimed_write or acknowledged_at >= datetime.fromisoformat(str(row[1])):
                    state, outcome, phase = (
                        ("interrupted", "ambiguous", "interrupted")
                        if claimed
                        else ("abandoned", "abandoned", "abandoned")
                    )
                    cursor.execute(
                        self._sql(
                            "UPDATE prefect_executions SET terminal_at = ?, terminal_state = ?, terminal_outcome = ? "
                            "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL "
                            "AND cancellation_acknowledged_at IS NULL"
                        ),
                        (acknowledged_at.isoformat(), state, outcome, run_id, flow_run_id),
                    )
                    if cursor.rowcount != 1:
                        connection.commit()
                        return False
                    cursor.execute(
                        self._sql(_UPDATE_LATEST_EXECUTION_TERMINAL),
                        (phase, outcome, _utc_iso(acknowledged_at), run_id, flow_run_id),
                    )
                    self._record_write_ambiguity(
                        cursor, run_id, flow_run_id, terminal_state=state, terminal_outcome=outcome
                    )
                    self._keep_interrupted_run_resumable(cursor, run_id)
                    # A person asked to cancel the run, so this ambiguous end does not change
                    # its schedule's count of failed runs.
                    self._settle_scheduled_run_end(
                        cursor, run_id, flow_run_id, verdict="unchanged", ended_at=acknowledged_at
                    )
                    refusal = (
                        _cancellation_ambiguous_response(run_id, receipt_id)
                        if claimed_write
                        else _cancellation_unconfirmed_response(run_id, receipt_id)
                    )
                    refusal_status = int(refusal["error"]["status"])
                    self._complete_receipt_row(
                        cursor,
                        receipt_id,
                        response_status=refusal_status,
                        response_body=refusal,
                        flow_run_id=flow_run_id,
                        updated_at=acknowledged_at,
                    )
                    refusal_event = (refusal_events or {}).get(refusal_status)
                    if refusal_event is not None:
                        self._insert_event(cursor, refusal_event)
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET cancellation_acknowledged_at = ? "
                        "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL "
                        "AND cancellation_acknowledged_at IS NULL"
                    ),
                    (acknowledged_at.isoformat(), run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                self._complete_receipt_row(
                    cursor,
                    receipt_id,
                    response_status=response_status,
                    response_body=response_body,
                    flow_run_id=flow_run_id,
                    updated_at=acknowledged_at,
                )
                if event is not None:
                    self._insert_event(cursor, event)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            else:
                return True
            finally:
                cursor.close()
        finally:
            connection.close()

    def cancel_execution(
        self, run_id: str, flow_run_id: str, *, terminal_at: datetime, event: AuditEvent | None = None
    ) -> bool:
        """Commit clean cancellation, and its event, only from acknowledged durable cancelled observation."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET terminal_at = ?, terminal_state = 'cancelled', "
                        "terminal_outcome = 'cancelled' WHERE run_id = ? AND flow_run_id = ? "
                        "AND terminal_at IS NULL AND cancellation_acknowledged_at IS NOT NULL "
                        "AND last_observed_state = 'cancelled'"
                    ),
                    (terminal_at.isoformat(), run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(_UPDATE_LATEST_EXECUTION_CANCELLED),
                    (_utc_iso(terminal_at), run_id, flow_run_id),
                )
                self._keep_interrupted_run_resumable(cursor, run_id)
                # A run that a person cancelled does not change its schedule's count of failed runs.
                self._settle_scheduled_run_end(cursor, run_id, flow_run_id, verdict="unchanged", ended_at=terminal_at)
                if event is not None:
                    self._insert_event(cursor, event)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            else:
                return True
            finally:
                cursor.close()
        finally:
            connection.close()

    def expire_execution_cancellation(self, run_id: str, flow_run_id: str, *, terminal_at: datetime) -> bool:
        """Expire bounded cancellation recovery under one serialized row decision."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET flow_run_id = flow_run_id WHERE run_id = ? AND flow_run_id = ? "
                        "AND terminal_at IS NULL AND cancellation_requested_at IS NOT NULL"
                    ),
                    (run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(
                        "SELECT claimed_at, cancellation_recovery_deadline_at, cancellation_receipt_id, "
                        "cancellation_acknowledged_at, last_observed_state FROM prefect_executions "
                        "WHERE run_id = ? AND flow_run_id = ?"
                    ),
                    (run_id, flow_run_id),
                )
                row = cursor.fetchone()
                if row is None or datetime.fromisoformat(str(row[1])) > terminal_at:
                    connection.commit()
                    return False
                acknowledged = row[3] is not None
                observed_state = None if row[4] is None else str(row[4])
                if acknowledged and observed_state == "cancelled":
                    connection.commit()
                    return False
                claimed = row[0] is not None
                state, outcome, phase = (
                    ("interrupted", "ambiguous", "interrupted") if claimed else ("abandoned", "abandoned", "abandoned")
                )
                cursor.execute(
                    self._sql(
                        "UPDATE prefect_executions SET terminal_at = ?, terminal_state = ?, terminal_outcome = ? "
                        "WHERE run_id = ? AND flow_run_id = ? AND terminal_at IS NULL"
                    ),
                    (terminal_at.isoformat(), state, outcome, run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(_UPDATE_LATEST_EXECUTION_TERMINAL),
                    (phase, outcome, _utc_iso(terminal_at), run_id, flow_run_id),
                )
                self._record_write_ambiguity(
                    cursor, run_id, flow_run_id, terminal_state=state, terminal_outcome=outcome
                )
                self._keep_interrupted_run_resumable(cursor, run_id)
                # The execution ended because a person asked to cancel it, whatever verdict the
                # expired recovery left, so its schedule's count of failed runs does not change.
                self._settle_scheduled_run_end(cursor, run_id, flow_run_id, verdict="unchanged", ended_at=terminal_at)
                if not acknowledged:
                    receipt_id = str(row[2])
                    self._complete_receipt_row(
                        cursor,
                        receipt_id,
                        response_status=503,
                        response_body=_cancellation_unconfirmed_response(run_id, receipt_id),
                        flow_run_id=flow_run_id,
                        updated_at=terminal_at,
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            else:
                return True
            finally:
                cursor.close()
        finally:
            connection.close()

    def pending_executions(self) -> tuple[tuple[str, PrefectExecutionLink], ...]:
        """Return durable non-terminal execution links and their owning run IDs."""
        with self._reading() as cursor:
            cursor.execute(self._sql("SELECT DISTINCT run_id FROM prefect_executions WHERE terminal_at IS NULL"))
            run_ids = tuple(str(row[0]) for row in cursor.fetchall())
        pending: list[tuple[str, PrefectExecutionLink]] = []
        for run_id in run_ids:
            run = self.lookup(run_id).value
            if run is not None:
                pending.extend((run_id, link) for link in run.prefect_executions if link.terminal_at is None)
        return tuple(pending)

    def _execution_update(self, statement: str, values: tuple[Any, ...]) -> bool:
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), values)
            updated = cursor.rowcount == 1
        return updated

    def _record_write_ambiguity(
        self,
        cursor: _Cursor,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_state: str,
        terminal_outcome: str,
    ) -> None:
        """Record durable write ambiguity in the transaction that made it terminal.

        The condition is derived from the verdict and the execution's own purpose rather
        than passed in, so no caller can write the column false and no write-uncertain
        terminal path can forget it. `interrupted` / `ambiguous` is only ever written to a
        claimed execution, so an apply or sync bearing it is a worker that may already have
        reached the destination.
        """
        if (terminal_state, terminal_outcome) != ("interrupted", "ambiguous"):
            return
        cursor.execute(
            self._sql(
                "UPDATE product_runs SET reconciliation_required = TRUE WHERE run_id = ? AND EXISTS "
                "(SELECT 1 FROM prefect_executions WHERE run_id = ? AND flow_run_id = ? "
                "AND purpose IN ('apply', 'sync', 'resume'))"
            ),
            (run_id, run_id, flow_run_id),
        )

    def _keep_interrupted_run_resumable(self, cursor: _Cursor, run_id: str) -> None:
        """Keep a run whose write was interrupted in phase ``interrupted`` when a later execution ends.

        On a run that requires reconciliation, only a ``verify`` or a ``resume`` can still run
        (spec 016, research R5). When one of them is cancelled or abandoned, the run's write
        is still interrupted and possibly partly applied, so the run keeps phase
        ``interrupted`` and outcome ``ambiguous``: it stays resumable, and the next resume
        requires a new ``verify``. ``reconciliation_required`` is never cleared here. Before
        spec 016 no run that required reconciliation admitted another execution, so this
        changes nothing for an earlier run.
        """
        cursor.execute(
            self._sql(
                "UPDATE product_runs SET phase = 'interrupted', outcome = 'ambiguous' "
                "WHERE run_id = ? AND reconciliation_required AND phase IN ('cancelled', 'abandoned')"
            ),
            (run_id,),
        )

    def _settle_resume(
        self, cursor: _Cursor, run_id: str, flow_run_id: str, *, terminal_state: str, terminal_outcome: str
    ) -> None:
        """Clear ``reconciliation_required`` and set phase ``applied`` when a resume succeeded.

        A ``resume`` execution that ends ``completed`` / ``succeeded`` applied every operation
        after the run's saved position, so the whole plan is applied (spec 016, research R8).
        Any other verdict leaves the run requiring reconciliation; an interrupted resume is
        recorded by `_record_write_ambiguity` like an interrupted apply.
        """
        if (terminal_state, terminal_outcome) != ("completed", "succeeded"):
            return
        cursor.execute(
            self._sql(
                "UPDATE product_runs SET reconciliation_required = FALSE, phase = 'applied' WHERE run_id = ? "
                "AND EXISTS (SELECT 1 FROM prefect_executions WHERE run_id = ? AND flow_run_id = ? "
                "AND purpose = 'resume')"
            ),
            (run_id, run_id, flow_run_id),
        )

    def _terminalize_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_at: datetime,
        claimed: bool,
        terminal_state: str,
        terminal_outcome: str,
        phase: str,
        outcome: str,
        event: AuditEvent | None = None,
        automatic_resume: AutomaticResume | None = None,
        automatic_resume_event: AuditEvent | None = None,
    ) -> bool:
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                statement = (
                    "UPDATE prefect_executions SET terminal_at = ?, terminal_state = ?, terminal_outcome = ? "
                    "WHERE run_id = ? AND flow_run_id = ? AND claimed_at IS NOT NULL AND terminal_at IS NULL "
                    "AND cancellation_requested_at IS NULL"
                    if claimed
                    else "UPDATE prefect_executions SET terminal_at = ?, terminal_state = ?, terminal_outcome = ? "
                    "WHERE run_id = ? AND flow_run_id = ? AND claimed_at IS NULL AND terminal_at IS NULL "
                    "AND cancellation_requested_at IS NULL"
                )
                cursor.execute(
                    self._sql(statement),
                    (terminal_at.isoformat(), terminal_state, terminal_outcome, run_id, flow_run_id),
                )
                if cursor.rowcount != 1:
                    connection.commit()
                    return False
                cursor.execute(
                    self._sql(_UPDATE_LATEST_EXECUTION_TERMINAL),
                    (phase, outcome, _utc_iso(terminal_at), run_id, flow_run_id),
                )
                self._record_write_ambiguity(
                    cursor,
                    run_id,
                    flow_run_id,
                    terminal_state=terminal_state,
                    terminal_outcome=terminal_outcome,
                )
                self._keep_interrupted_run_resumable(cursor, run_id)
                verdict = _scheduled_run_verdict(terminal_state, terminal_outcome)
                if automatic_resume is not None:
                    cursor.execute(self._sql(_INSERT_AUTOMATIC_RESUME), _automatic_resume_values(automatic_resume))
                    # The schedule counts the run once the automatic resume ends (research R11).
                    if automatic_resume.state != "ended":
                        verdict = "unchanged"
                self._settle_scheduled_run_end(cursor, run_id, flow_run_id, verdict=verdict, ended_at=terminal_at)
                if event is not None:
                    self._insert_event(cursor, event)
                if automatic_resume is not None and automatic_resume_event is not None:
                    self._insert_event(cursor, automatic_resume_event)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            else:
                return True
            finally:
                cursor.close()
        finally:
            connection.close()

    def _settle_scheduled_run_end(
        self,
        cursor: _Cursor,
        run_id: str,
        flow_run_id: str,
        *,
        verdict: _ScheduledRunVerdict,
        ended_at: datetime,
    ) -> None:
        """Update a schedule's count of failed runs in a row when the ``sync`` of its run ends (FR-032).

        Runs with the caller's cursor, so the count, the stop and its event are saved in the
        transaction that saves the end of the run. ``succeeded`` sets the count to zero and
        ``failed`` adds one; ``unchanged`` writes nothing. When the count reaches
        ``MAX_CONSECUTIVE_FAILURES`` on an active schedule, the schedule moves to the state
        ``stopped`` with the reason ``repeated-failures``, its Prefect schedule is marked as
        not matching the record, and the event ``infrahub_sync.schedule.stopped`` names the
        run. A paused schedule keeps its state. A run that no schedule started, and a stage
        that a person starts on a scheduled run, change nothing. The end of an automatic
        resume counts as the end of the execution its chain of rows interrupted first, so the
        end of a scheduled run's automatic resume counts as the end of its ``sync`` (spec 030,
        research R11).
        """
        if verdict == "unchanged":
            return
        flow_run_id = self._execution_an_automatic_resume_chain_started_from(cursor, run_id, flow_run_id)
        cursor.execute(self._sql(_SELECT_SCHEDULE_OF_ENDED_SYNC), (run_id, run_id, flow_run_id))
        row = cursor.fetchone()
        if row is None:
            return
        schedule_id = str(row[0])
        if verdict == "succeeded":
            cursor.execute(
                self._sql("UPDATE schedules SET consecutive_failures = 0 WHERE schedule_id = ? AND state <> 'deleted'"),
                (schedule_id,),
            )
            return
        cursor.execute(
            self._sql(
                "UPDATE schedules SET consecutive_failures = consecutive_failures + 1 "
                "WHERE schedule_id = ? AND state <> 'deleted'"
            ),
            (schedule_id,),
        )
        cursor.execute(
            self._sql(
                "UPDATE schedules SET state = 'stopped', state_reason = 'repeated-failures', "
                "prefect_synced = FALSE, waiting_start_at = NULL, updated_at = ? WHERE schedule_id = ? AND state = 'active' "
                "AND consecutive_failures >= ?"
            ),
            (_utc_iso(ended_at), schedule_id, MAX_CONSECUTIVE_FAILURES),
        )
        if cursor.rowcount != 1:
            return
        schedule = self._read_schedule(cursor, schedule_id)
        if schedule is not None:
            self._insert_event(cursor, _schedule_stopped_event(schedule, run_id, ended_at))

    def _execution_an_automatic_resume_chain_started_from(self, cursor: _Cursor, run_id: str, flow_run_id: str) -> str:
        """Return the execution that the automatic resumes ending in ``flow_run_id`` resumed first.

        An automatic resume is the execution that a row of ``automatic_resumes`` names as its
        ``resume_flow_run_id``. Its end, and the end of a row that an interrupted automatic
        resume inserted, count for the execution that the first row of the chain interrupted:
        for a scheduled run, its ``sync`` (spec 030, research R11). Any other execution,
        including a resume that a person started, is returned unchanged.
        """
        seen = {flow_run_id}
        while True:
            cursor.execute(self._sql(_SELECT_EXECUTION_AN_AUTOMATIC_RESUME_RESUMED), (run_id, flow_run_id))
            row = cursor.fetchone()
            if row is None or str(row[0]) in seen:
                return flow_run_id
            flow_run_id = str(row[0])
            seen.add(flow_run_id)

    def reserve_mutation(
        self,
        receipt: MutationReceipt,
        run: ProductRun | None,
        *,
        admit_write: bool = False,
    ) -> tuple[MutationReceipt, bool]:
        """Atomically arbitrate one run stage, reserve actor/key, and create any new run.

        The arbitration and the reservation are one transaction on purpose: whichever
        request wins a run's single write admission is decided here, before either
        competitor can submit anything to Prefect. A loser is answered durably, by a stored
        refusal on its own receipt, so replaying its client key replays the refusal rather
        than racing again.
        """
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                try:
                    stored = self._arbitrate_reservation(cursor, receipt, run, admit_write=admit_write)
                    cursor.execute(self._sql(_INSERT_MUTATION_RECEIPT), _receipt_values(stored))
                    if run is not None:
                        self._insert_product_run(cursor, run)
                    if admit_write and stored.state != "accepted":
                        cursor.execute(
                            self._sql("INSERT INTO write_admissions (run_id, receipt_id, operation) VALUES (?, ?, ?)"),
                            (receipt.run_id, receipt.receipt_id, receipt.operation),
                        )
                    connection.commit()
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    connection.rollback()
                    if not _is_unique_violation(exc):
                        raise
                    existing = self.lookup_mutation(receipt.actor, receipt.key_digest)
                    if existing.value is not None:
                        return existing.value, False
                    if run is not None and self.exists(run.run_id):
                        msg = f"Sync run ID {run.run_id!r} already exists"
                        raise DuplicateRunError(msg) from exc
                    raise
            finally:
                cursor.close()
        finally:
            connection.close()
        return stored, True

    def _arbitrate_reservation(
        self,
        cursor: _Cursor,
        receipt: MutationReceipt,
        run: ProductRun | None,
        *,
        admit_write: bool,
    ) -> MutationReceipt:
        """Return the receipt to store: the request itself, or its stored refusal.

        A run being created cannot lose: its own insert is the serialization point and it
        has no records to arbitrate against. For an existing run, the run's authoritative
        row is locked with the store's write-first pattern before anything is read, so two
        competing reservations cannot both observe the same unadmitted run.
        """
        if run is not None or receipt.resource_kind != "run" or receipt.operation not in _ARBITRATED_OPERATIONS:
            return receipt
        run_id = receipt.run_id
        assert run_id is not None  # a run receipt carries its run ID (MutationReceipt invariant).
        cursor.execute(self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"), (run_id,))
        if not self._reservation_refused(
            cursor, run_id, receipt.receipt_id, operation=receipt.operation, admit_write=admit_write
        ):
            return receipt
        return receipt.model_copy(
            update={
                "state": "accepted",
                "response_status": 409,
                "response_body": _run_execution_conflict_response(run_id, receipt.receipt_id),
            }
        )

    def _reservation_refused(
        self, cursor: _Cursor, run_id: str, receipt_id: str, *, operation: str, admit_write: bool
    ) -> bool:
        """Answer whether this run may still admit the requested stage.

        A run that has admitted its one write never admits another stage of any kind, even
        after that write becomes terminal: terminal write evidence is immutable and the
        operator's next step is a new run. The one exception is a ``verify`` on a resumable
        run (spec 016, research R5, critique E1): it reads the destination and writes nothing,
        and it is admitted only while no other receipt of the run is unresolved, so two
        ``verify`` requests never both win. A write additionally needs the run quiet — no
        other unresolved submission and no unfinished execution — so an apply cannot race
        a verify that has reserved but not yet submitted. A write is also refused once the
        run is in phase ``cancelled``: the caller holds the same row lock as
        ``cancel_planned_run``, so a cancel and an apply never both succeed.
        """
        cursor.execute(self._sql("SELECT 1 FROM write_admissions WHERE run_id = ?"), (run_id,))
        if cursor.fetchone() is not None:
            if operation != "verify" or admit_write or not self._run_is_resumable(cursor, run_id):
                return True
            return self._other_receipt_unresolved(cursor, run_id, receipt_id)
        if not admit_write:
            return False
        cursor.execute(self._sql("SELECT phase FROM product_runs WHERE run_id = ?"), (run_id,))
        row = cursor.fetchone()
        if row is not None and row[0] == "cancelled":
            return True
        # Every stage a run arbitrates is every run mutation except cancellation, which
        # targets the execution a write already owns rather than reserving a stage, and
        # approval, which submits no execution: the approval columns decide what an apply
        # may do, and an approve receipt left reserved by a crash must not block every write.
        if self._other_receipt_unresolved(cursor, run_id, receipt_id):
            return True
        cursor.execute(
            self._sql("SELECT 1 FROM prefect_executions WHERE run_id = ? AND terminal_at IS NULL"),
            (run_id,),
        )
        return cursor.fetchone() is not None

    def _other_receipt_unresolved(self, cursor: _Cursor, run_id: str, receipt_id: str) -> bool:
        """Whether another stage receipt of the run is still unresolved.

        Cancellation and approval are left out: a cancellation targets the execution a stage
        already owns, and an approval submits no execution.
        """
        cursor.execute(
            self._sql(_SELECT_UNRESOLVED_ARBITRATED_RECEIPT),
            (run_id, receipt_id, *_ARBITRATED_OPERATIONS),
        )
        return cursor.fetchone() is not None

    def reserve_resume(self, run_id: str, receipt: MutationReceipt) -> tuple[MutationReceipt, bool]:
        """Reserve the actor/key of a ``resume`` request and, when admitted, its resume admission.

        One transaction on the run's locked row (the write-first pattern every reservation
        uses) decides the request, so two concurrent resumes of one run never both win (spec
        016, research R5). The resume is admitted when no other resume of the run is
        unfinished, no other stage receipt is unresolved, the run is resumable, and the run's
        latest ``verify`` execution comes after its latest write execution and succeeded. A
        refused request is stored with its refusal, so replaying its client key replays the
        refusal. The run's ``write_admissions`` row is kept.

        Returns:
            The stored receipt, and whether this call created it.

        Raises:
            ValueError: The receipt is not a ``resume`` receipt for ``run_id``.
        """
        if receipt.operation != "resume" or receipt.resource_kind != "run" or receipt.run_id != run_id:
            msg = "a resume reservation requires a resume mutation receipt for the same Sync run"
            raise ValueError(msg)
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                try:
                    cursor.execute(self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"), (run_id,))
                    refusal = self._resume_refusal(cursor, run_id, receipt.receipt_id)
                    stored = (
                        receipt
                        if refusal is None
                        else receipt.model_copy(
                            update={"state": "accepted", "response_status": 409, "response_body": refusal}
                        )
                    )
                    cursor.execute(self._sql(_INSERT_MUTATION_RECEIPT), _receipt_values(stored))
                    if refusal is None:
                        cursor.execute(
                            self._sql(
                                "INSERT INTO resume_admissions (run_id, resume_number, receipt_id) "
                                "SELECT ?, COALESCE(MAX(resume_number), 0) + 1, ? FROM resume_admissions "
                                "WHERE run_id = ?"
                            ),
                            (run_id, receipt.receipt_id, run_id),
                        )
                    connection.commit()
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    connection.rollback()
                    if not _is_unique_violation(exc):
                        raise
                    existing = self.lookup_mutation(receipt.actor, receipt.key_digest)
                    if existing.value is not None:
                        return existing.value, False
                    raise
            finally:
                cursor.close()
        finally:
            connection.close()
        return stored, True

    def _resume_refusal(self, cursor: _Cursor, run_id: str, receipt_id: str) -> dict[str, Any] | None:
        """Return the refusal a ``resume`` request gets on this run, or ``None`` to admit it.

        The checks run in this order, so each refusal names the first thing in the way:

        1. ``run-execution-conflict``: an earlier resume of the run is unfinished, because its
           receipt is not answered yet or its execution has not ended.
        2. ``run-not-resumable``: another stage receipt of the run is unresolved, or the run
           does not require reconciliation, is cancelled, or has an unfinished execution.
        3. ``verify-required``: the run's latest ``verify`` execution does not come after its
           latest write execution, or did not succeed.
        """
        cursor.execute(
            self._sql(
                "SELECT 1 FROM resume_admissions JOIN mutation_receipts "
                "ON mutation_receipts.receipt_id = resume_admissions.receipt_id "
                "WHERE resume_admissions.run_id = ? AND resume_admissions.receipt_id <> ? "
                "AND (mutation_receipts.state <> 'accepted' OR EXISTS (SELECT 1 FROM prefect_executions "
                "WHERE prefect_executions.mutation_receipt_id = resume_admissions.receipt_id "
                "AND prefect_executions.terminal_at IS NULL))"
            ),
            (run_id, receipt_id),
        )
        if cursor.fetchone() is not None:
            return _resume_refusal_response(_RUN_EXECUTION_CONFLICT, _RESUME_IN_PROGRESS_MESSAGE, run_id, receipt_id)
        not_resumable = self._not_resumable_reason(cursor, run_id, receipt_id)
        if not_resumable is not None:
            return _resume_refusal_response(_RUN_NOT_RESUMABLE, not_resumable, run_id, receipt_id)
        if not self._verify_passed_after_latest_write(cursor, run_id):
            return _resume_refusal_response(_VERIFY_REQUIRED, _VERIFY_REQUIRED_MESSAGE, run_id, receipt_id)
        return None

    def _not_resumable_reason(self, cursor: _Cursor, run_id: str, receipt_id: str) -> str | None:
        """Say why the run is not resumable now, or return ``None`` when it is."""
        cursor.execute(self._sql("SELECT reconciliation_required, phase FROM product_runs WHERE run_id = ?"), (run_id,))
        row = cursor.fetchone()
        if row is None or not bool(row[0]):
            return "this Sync run has no interrupted write to resume"
        if row[1] == "cancelled":
            return "this Sync run is cancelled"
        if not self._plan_published(cursor, run_id):
            return NO_SAVED_PLAN_MESSAGE
        if self._other_receipt_unresolved(cursor, run_id, receipt_id) or not self._run_is_resumable(cursor, run_id):
            return "this Sync run has an unfinished execution; wait for it to end"
        return None

    def _verify_passed_after_latest_write(self, cursor: _Cursor, run_id: str) -> bool:
        """Whether the run's latest ``verify`` execution follows its latest write execution and succeeded.

        Executions are ordered by their position in the run, never by time (spec 016 FR-012).
        """
        cursor.execute(
            self._sql(
                "SELECT position, terminal_state, terminal_outcome FROM prefect_executions "
                "WHERE run_id = ? AND purpose = 'verify' ORDER BY position DESC LIMIT 1"
            ),
            (run_id,),
        )
        verify = cursor.fetchone()
        if verify is None or (verify[1], verify[2]) != ("completed", "succeeded"):
            return False
        cursor.execute(
            self._sql(
                "SELECT MAX(position) FROM prefect_executions WHERE run_id = ? AND purpose IN ('apply', 'sync', 'resume')"
            ),
            (run_id,),
        )
        write = cursor.fetchone()
        return write is None or write[0] is None or int(verify[0]) > int(write[0])

    def lookup_mutation(self, actor: str, key_digest: str) -> LookupResult[MutationReceipt]:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_MUTATION_RECEIPT), (actor, key_digest))
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="mutation-receipt-not-found")
        return LookupResult(value=_receipt_from_row(row))

    def lookup_mutation_for_execution(
        self, run_id: str, flow_run_id: str, operation: str
    ) -> LookupResult[MutationReceipt]:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_MUTATION_RECEIPT_FOR_EXECUTION), (run_id, flow_run_id, operation))
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="mutation-receipt-not-found")
        return LookupResult(value=_receipt_from_row(row))

    def record_approval(
        self,
        run_id: str,
        approval: RunApproval,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        updated_at: datetime,
        events: Sequence[AuditEvent] = (),
    ) -> bool:
        """Store a run's one approval and complete its request's receipt in one transaction.

        The run's row is locked first, with the write-first pattern a write admission and a
        withdrawal take, so the execution check and the update below see one state. The
        conditional update stores the approval only on a run that has none and no unfinished
        execution, and that is in phase ``planned`` or is resumable: its write stopped part-way,
        so it requires reconciliation, and it is not cancelled (spec 016 FR-019). Of two
        concurrent approvals exactly one stores, and no
        approval is stored while an execution such as an ``apply`` is running. A write admitted
        but not yet submitted does not block the approval: once approval is required, retrying
        that ``apply`` needs this approval. The loser's receipt is completed with a stored
        refusal instead: ``already-approved`` with the approval that won, ``run-cancelled`` for
        a withdrawn run, or ``run-not-approvable`` when an execution is unfinished or the run is
        neither planned nor resumable. Either way a retry with the same key replays what this
        transaction stored. ``events`` are written only with a stored approval, in the same
        transaction (spec 012, FR-014).

        Returns:
            Whether this call stored the approval.

        Raises:
            ValueError: The receipt is not awaiting completion; nothing is stored.
        """
        with self._transaction() as cursor:
            cursor.execute(self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"), (run_id,))
            active_stage = self._unfinished_execution_purpose(cursor, run_id)
            stored = False
            if active_stage is None:
                cursor.execute(
                    self._sql(
                        "UPDATE product_runs SET approved_by = ?, approved_at = ?, approved_checksum = ?, "
                        "approval_reason = ? WHERE run_id = ? AND approved_by IS NULL "
                        "AND (phase = 'planned' OR (reconciliation_required AND phase <> 'cancelled'))"
                    ),
                    (*_approval_columns(approval), run_id),
                )
                stored = cursor.rowcount == 1
            if stored:
                for event in events:
                    self._insert_event(cursor, event)
            status, body = (
                (200, response)
                if stored
                else self._approval_refusal(cursor, run_id, receipt.receipt_id, active_stage=active_stage)
            )
            self._answer_receipt_row(
                cursor, receipt.receipt_id, response_status=status, response_body=body, updated_at=updated_at
            )
        return stored

    def cancel_planned_run(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        cancelled_at: datetime,
        updated_at: datetime,
        events: Sequence[AuditEvent] = (),
    ) -> bool:
        """Withdraw a finished plan: set phase ``cancelled`` and complete the cancel receipt, in one transaction.

        The run's row is locked with the write-first pattern before anything is read, the same
        lock a write admission and an approval take, so a cancel and an ``apply`` or ``approve``
        of the run never both succeed. The run is withdrawn only while it is in phase
        ``planned`` with no admitted write, no unresolved receipt other than a cancel, and no
        unfinished execution. Otherwise the run is left unchanged and the receipt is completed
        with the matching refusal: ``run-execution-conflict`` when other work holds the run,
        ``run-already-cancelled`` for a cancelled run, ``execution-terminal`` for any other phase.
        A retry with the same key replays what this transaction stored. ``events`` are written
        only with a withdrawal, in the same transaction (spec 012, FR-014).

        Returns:
            Whether this call withdrew the run.

        Raises:
            ValueError: The receipt is not awaiting completion; nothing is stored.
        """
        with self._transaction() as cursor:
            cursor.execute(self._sql("UPDATE product_runs SET run_id = run_id WHERE run_id = ?"), (run_id,))
            cursor.execute(self._sql("SELECT phase FROM product_runs WHERE run_id = ?"), (run_id,))
            row = cursor.fetchone()
            refusal = self._withdrawal_refusal(cursor, run_id, receipt.receipt_id, None if row is None else row[0])
            withdrawn = refusal is None
            if refusal is None:
                cursor.execute(
                    self._sql(
                        "UPDATE product_runs SET phase = 'cancelled', outcome = 'cancelled', finished_at = ? "
                        "WHERE run_id = ? AND phase = 'planned'"
                    ),
                    (_utc_iso(cancelled_at), run_id),
                )
                for event in events:
                    self._insert_event(cursor, event)
                status, body = 200, response
            else:
                status, body = refusal
            self._answer_receipt_row(
                cursor, receipt.receipt_id, response_status=status, response_body=body, updated_at=updated_at
            )
        return withdrawn

    def _withdrawal_refusal(
        self, cursor: _Cursor, run_id: str, receipt_id: str, phase: str | None
    ) -> tuple[int, dict[str, Any]] | None:
        """Return the refusal a withdrawal stores, or None when the locked run may be withdrawn."""
        if phase is None:
            return 404, approval_error_body(
                404, "run-not-found", "the requested Sync run does not exist", run_id=run_id, mutation_id=receipt_id
            )
        if phase == "cancelled":
            return 409, approval_error_body(
                409, "run-already-cancelled", RUN_ALREADY_CANCELLED_MESSAGE, run_id=run_id, mutation_id=receipt_id
            )
        if phase != "planned":
            return 409, _cancellation_terminal_response(run_id, receipt_id)
        if self._reservation_refused(cursor, run_id, receipt_id, operation="cancel", admit_write=True):
            return 409, _run_execution_conflict_response(run_id, receipt_id)
        return None

    def _answer_receipt_row(
        self,
        cursor: _Cursor,
        receipt_id: str,
        *,
        response_status: int,
        response_body: Mapping[str, Any],
        updated_at: datetime,
    ) -> None:
        """Complete a receipt the service answers itself, with no flow run, in the caller's transaction."""
        cursor.execute(
            self._sql(
                "UPDATE mutation_receipts SET state = 'accepted', response_status = ?, response_body = ?, "
                "updated_at = ? WHERE receipt_id = ? AND state IN ('reserved', 'processing')"
            ),
            (response_status, _json(response_body), updated_at.isoformat(), receipt_id),
        )
        if cursor.rowcount != 1:
            msg = f"Mutation receipt {receipt_id!r} is unavailable for completion"
            raise ValueError(msg)

    def _unfinished_execution_purpose(self, cursor: _Cursor, run_id: str) -> str | None:
        """Return the stage of the run's latest unfinished execution, or None when every execution finished."""
        cursor.execute(
            self._sql(
                "SELECT purpose FROM prefect_executions WHERE run_id = ? AND terminal_at IS NULL "
                "ORDER BY position DESC LIMIT 1"
            ),
            (run_id,),
        )
        row = cursor.fetchone()
        return None if row is None else str(row[0])

    def _approval_refusal(
        self, cursor: _Cursor, run_id: str, receipt_id: str, *, active_stage: str | None = None
    ) -> tuple[int, dict[str, Any]]:
        """Return the status and refusal a losing approval stores, read in the losing transaction.

        ``active_stage`` names the unfinished execution that refused the approval, if any; it is
        reported before an existing approval, in the order the service checks the two.
        """
        cursor.execute(
            self._sql(
                "SELECT phase, approved_by, approved_at, approved_checksum, approval_reason "
                "FROM product_runs WHERE run_id = ?"
            ),
            (run_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return 404, approval_error_body(
                404, "run-not-found", "the requested Sync run does not exist", run_id=run_id, mutation_id=receipt_id
            )
        if row[0] == "cancelled":
            return 409, approval_error_body(
                409, "run-cancelled", RUN_CANCELLED_MESSAGE, run_id=run_id, mutation_id=receipt_id
            )
        existing = RunApproval.from_columns(row[1], row[2], row[3], row[4])
        if existing is not None and active_stage is None:
            return 409, already_approved_body(existing, run_id=run_id, mutation_id=receipt_id)
        return 409, approval_error_body(
            409,
            "run-not-approvable",
            not_approvable_message(str(row[0]), active_stage),
            run_id=run_id,
            mutation_id=receipt_id,
        )

    def complete_mutation(
        self,
        receipt_id: str,
        *,
        response_status: int,
        response_body: Mapping[str, Any],
        flow_run_id: str | None,
        updated_at: datetime,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
    ) -> MutationReceipt:
        """Complete a receipt with its stored answer; ``event`` and then ``events`` are saved with it."""
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE mutation_receipts SET state = 'accepted', response_status = ?, response_body = ?, "
                    "flow_run_id = ?, updated_at = ? WHERE receipt_id = ? AND state IN ('reserved', 'processing')"
                ),
                (response_status, _json(response_body), flow_run_id, updated_at.isoformat(), receipt_id),
            )
            completed = cursor.rowcount == 1
            if completed:
                for item in _merged_events(event, events):
                    self._insert_event(cursor, item)
        receipt = self._lookup_mutation_by_id(receipt_id)
        if completed:
            return receipt
        if (
            receipt.state == "accepted"
            and receipt.response_status == response_status
            and receipt.flow_run_id == flow_run_id
        ):
            return receipt
        msg = f"Mutation receipt {receipt_id!r} is already complete with a different response"
        raise ValueError(msg)

    def _complete_receipt_row(
        self,
        cursor: _Cursor,
        receipt_id: str,
        *,
        response_status: int,
        response_body: Mapping[str, Any],
        flow_run_id: str,
        updated_at: datetime,
    ) -> None:
        """Complete a processing receipt inside its caller's open transaction."""
        cursor.execute(
            self._sql(
                "UPDATE mutation_receipts SET state = 'accepted', response_status = ?, response_body = ?, "
                "flow_run_id = ?, updated_at = ? WHERE receipt_id = ? AND state = 'processing'"
            ),
            (
                response_status,
                _json(response_body),
                flow_run_id,
                updated_at.isoformat(),
                receipt_id,
            ),
        )
        if cursor.rowcount != 1:
            msg = f"Mutation receipt {receipt_id!r} is unavailable for completion"
            raise ValueError(msg)

    def claim_mutation(self, receipt_id: str, *, updated_at: datetime) -> bool:
        """Claim one retryable receipt before its service call begins."""
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE mutation_receipts SET state = 'processing', updated_at = ? "
                    "WHERE receipt_id = ? AND state = 'reserved'"
                ),
                (updated_at.isoformat(), receipt_id),
            )
            claimed = cursor.rowcount == 1
        return claimed

    def release_mutation(self, receipt_id: str, *, updated_at: datetime) -> None:
        """Return an unsuccessful in-flight receipt to retryable reservation state."""
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE mutation_receipts SET state = 'reserved', updated_at = ? "
                    "WHERE receipt_id = ? AND state = 'processing'"
                ),
                (updated_at.isoformat(), receipt_id),
            )

    def _lookup_mutation_by_id(self, receipt_id: str) -> MutationReceipt:
        with self._reading() as cursor:
            cursor.execute(
                self._sql(
                    "SELECT receipt_id, actor, key_digest, operation, target_run_id, request_fingerprint, "
                    "reason, resource_kind, resource_id, run_id, prefect_key, state, response_status, response_body, flow_run_id, "
                    "created_at, updated_at FROM mutation_receipts WHERE receipt_id = ?"
                ),
                (receipt_id,),
            )
            row = cursor.fetchone()
        if row is None:
            msg = f"Mutation receipt {receipt_id!r} is unavailable"
            raise RunNotFoundError(msg)
        return _receipt_from_row(row)

    def _insert_event(self, cursor: _Cursor, event: AuditEvent) -> None:
        """Write one event row and its related-resource rows with the caller's cursor.

        The caller commits or rolls back, so an event written with a decision is saved in
        that decision's transaction (FR-014).
        """
        cursor.execute(
            self._sql(_INSERT_AUDIT_EVENT),
            (
                event.event_id,
                event.run_id,
                event.actor,
                event.operation,
                event.reason,
                event.outcome,
                _utc_iso(event.created_at),
                event.event_type,
                event.config_id,
                event.registry_version,
                event.branch,
                None if event.details is None else _json(event.details.model_dump(mode="json", exclude_none=True)),
            ),
        )
        for resource in event.related:
            cursor.execute(self._sql(_INSERT_AUDIT_EVENT_RESOURCE), (event.event_id, resource.kind, resource.id))

    def _read_event_resources(self, cursor: _Cursor, rows: Sequence[Sequence[Any]]) -> dict[str, list[tuple[str, str]]]:
        """Return the related resources of the events in ``rows``, by event ID."""
        resources: dict[str, list[tuple[str, str]]] = {str(row[0]): [] for row in rows}
        event_ids = tuple(resources)
        for start in range(0, len(event_ids), _EVENT_RESOURCE_BATCH):
            batch = event_ids[start : start + _EVENT_RESOURCE_BATCH]
            placeholders = ", ".join("?" for _ in batch)
            cursor.execute(self._sql(_SELECT_AUDIT_EVENT_RESOURCES.format(placeholders)), batch)
            for event_id, kind, resource_id in cursor.fetchall():
                resources[str(event_id)].append((str(kind), str(resource_id)))
        return resources

    def record_audit(self, event: AuditEvent) -> None:
        with self._transaction() as cursor:
            self._insert_event(cursor, event)

    def audit_events(self, run_id: str | None = None) -> tuple[AuditEvent, ...]:
        with self._reading() as cursor:
            if run_id is None:
                cursor.execute(_SELECT_ALL_AUDIT_EVENTS)
            else:
                cursor.execute(self._sql(_SELECT_AUDIT_EVENTS), (run_id,))
            rows = cursor.fetchall()
            resources = self._read_event_resources(cursor, rows)
        return tuple(_audit_from_row(row, resources[str(row[0])]) for row in rows)

    def list_events(self, filters: EventFilters, *, limit: int, offset: int, order: EventOrder = "asc") -> EventPage:
        """Return up to ``limit`` typed events matching ``filters`` after the first ``offset``.

        Events are ordered by ``created_at`` and then ``event_id``: oldest first for ``asc``,
        newest first, both descending, for ``desc``. An event without a type,
        a request refused for a missing or invalid token, is never listed (research R6).

        Raises:
            ValueError: ``limit`` is less than 1 or ``offset`` is negative.
        """
        if offset < 0:
            msg = "offset must be zero or a positive integer"
            raise ValueError(msg)
        conditions = ["event_type IS NOT NULL"]
        parameters: list[object] = []
        if filters.run_id is not None:
            conditions.append("run_id = ?")
            parameters.append(filters.run_id)
        if filters.config_id is not None:
            conditions.append(f"(config_id = ? OR {_EVENT_HAS_RESOURCE})")
            parameters.extend((filters.config_id, "config", filters.config_id))
        if filters.event_types:
            conditions.append(f"event_type IN ({', '.join('?' for _ in filters.event_types)})")
            parameters.extend(filters.event_types)
        for resource in filters.related:
            conditions.append(_EVENT_HAS_RESOURCE)
            parameters.extend((resource.kind, resource.id))
        if filters.since is not None:
            conditions.append("created_at >= ?")
            parameters.append(_utc_iso(filters.since))
        if filters.until is not None:
            conditions.append("created_at < ?")
            parameters.append(_utc_iso(filters.until))
        statement = (
            f"SELECT {_AUDIT_EVENT_COLUMNS} FROM audit_events WHERE {' AND '.join(conditions)} "  # noqa: S608
            f"{_EVENT_ORDER_CLAUSES[order]} LIMIT ? OFFSET ?"
        )
        resources: dict[str, list[tuple[str, str]]] = {}

        def read_resources(cursor: _Cursor, page: Sequence[Sequence[Any]]) -> None:
            resources.update(self._read_event_resources(cursor, page))

        rows, has_more = self._read_page(statement, parameters, limit, read_resources, trailing=(offset,))
        return EventPage(items=tuple(_audit_from_row(row, resources[str(row[0])]) for row in rows), has_more=has_more)

    def configuration_exists(self, config_id: str) -> bool:
        """Return configuration existence without hydrating its versions."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION), (config_id,))
            return cursor.fetchone() is not None

    def create_configuration(
        self,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        declarations: DeclarationSource,
        validated: ValidatedAdapter | None = None,
    ) -> ConfigurationVersion:
        """Durably register a brand-new configuration and its first version.

        ``registered_without_validation`` marks the version in the same transaction.

        ``validated`` is the active version of the adapter of the source, whose declaration
        ``declarations`` gives, or ``None`` when that declaration is the one of the fallback. The
        transaction requires that it is still the active version (``_require_active_adapter``),
        and records the validation (spec 031, FR-022, FR-022a).

        Raises:
            ConfigurationNameInUseError: Another configuration has the name of the package.
            ConfigurationAdapterChangedError: ``validated`` is not the active version now, or it
                is ``None`` and the adapter of the source has an active version now.
        """
        config_id = _generate_config_id()
        version = ConfigurationVersion(
            config_id=config_id,
            registry_version=1,
            package_checksum=package.checksum(),
            declared_content=package.declared_content(),
            created_at=datetime.now(timezone.utc),
            registered_without_validation=registered_without_validation,
        )
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                self._require_active_adapter(cursor, None, package, validated)
                self._require_valid_package(cursor, package, declarations, validated)
                cursor.execute(self._sql(_INSERT_CONFIGURATION), (config_id, version.created_at.isoformat()))
                self._insert_configuration_version_row(
                    cursor,
                    version,
                    name=package.configuration.name or None,
                    registered_by=registered_by,
                    registration_reason=registration_reason,
                )
                self._insert_version_credentials(cursor, version, package)
                if validated is not None:
                    adapter_statements.record_validation(
                        cursor,
                        self._sql,
                        config_id=config_id,
                        registry_version=1,
                        adapter=validated,
                        now=version.created_at,
                    )
                    version = version.model_copy(update={"validated_with": (validated.ref,)})
                connection.commit()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                # DB-API drivers do not share an integrity-error base class;
                # inspect only documented SQLite/PostgreSQL uniqueness markers.
                connection.rollback()
                if _is_unique_violation(exc):
                    # Two registrations can both pass the name check; the unique index refuses
                    # the second, and the check on a new connection names the configuration.
                    self._refuse_configuration_name_in_use_now(package.configuration.name or None, config_id)
                    msg = f"Configuration ID {config_id!r} already exists"
                    raise DuplicateConfigurationError(msg) from exc
                raise
            finally:
                cursor.close()
        finally:
            connection.close()
        return version

    def _require_active_adapter(
        self, cursor: _Cursor, config_id: str | None, package: ConfigurationPackage, validated: ValidatedAdapter | None
    ) -> None:
        """Lock the active version of the adapter of the source, and require that the caller validated with it.

        Runs first in the transaction that registers a version, before the stored credentials
        are locked: the lock of the adapter name, then the row of ``adapter_active_versions``,
        the order of an install and of an activation. The adapter is the one that the source of
        ``package`` names, whatever an earlier version of the configuration named (FR-022).
        ``validated`` is the active version that the caller validated the package with, before
        this transaction began (research R12, "A race"), or ``None`` when it used the declaration
        of its fallback. A source that names an adapter of the Sync package has no active version
        (FR-022b).

        Raises:
            ConfigurationAdapterChangedError: an install, an activation or a start changed the
                active version after the validation (``409 config-adapter-changed``).
        """
        source_name = package.configuration.source.name
        if source_name in SYNC_ADAPTER_NAMES:
            if validated is not None:
                msg = "an adapter of the Sync package has no adapter version"
                raise ValueError(msg)
            return
        if validated is not None and validated.adapter_name != source_name:
            msg = "a package is validated with a version of the adapter that its source names"
            raise ValueError(msg)
        self._lock_adapter_name(cursor, source_name)
        active = install_statements.lock_active_version(cursor, self._sql, source_name)
        active_version = None if active is None else active.adapter_version
        validated_version = None if validated is None else validated.adapter_version
        if active_version != validated_version:
            raise ConfigurationAdapterChangedError(config_id)

    def _lock_active_of_stored_version(
        self, cursor: _Cursor, config_id: str, registry_version: int
    ) -> ActiveVersion | None:
        """Lock the active version of the adapter that a stored version names, and return it.

        ``None``, with no lock, when the source names an adapter of the Sync package or nothing that can be
        read, and ``None`` when the adapter has no active version. The lock order is the one of
        :meth:`_require_active_adapter`.
        """
        source_name = self._stored_source_name_at(cursor, config_id, registry_version)
        if source_name is None or source_name in SYNC_ADAPTER_NAMES:
            return None
        self._lock_adapter_name(cursor, source_name)
        return install_statements.lock_active_version(cursor, self._sql, source_name)

    def _lock_adapter_name(self, cursor: _Cursor, adapter_name: str) -> None:
        """Serialize the transactions that read or change whether an adapter has a registered version.

        PostgreSQL takes a lock for the transaction, keyed by the adapter name. SQLite takes its
        write lock now, unless the transaction holds it already: Python's driver begins a
        transaction only at the first write, so a first read would otherwise run without it.
        """
        if self._dialect == "postgresql":
            cursor.execute(self._sql(adapter_statements.POSTGRESQL_ADAPTER_NAME_LOCK), (adapter_name,))
            return
        connection = getattr(cursor, "connection", None)
        if not getattr(connection, "in_transaction", True):
            cursor.execute(_SQLITE_BEGIN_IMMEDIATE)

    def _validated_package(
        self,
        cursor: _Cursor,
        package: ConfigurationPackage,
        declaration: AdapterDeclaration | None,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
    ) -> AdapterValidation:
        """Lock the stored credentials the package names, and validate the package with ``declaration``.

        ``declaration`` is the one of the source adapter, and ``declarations`` gives the one of
        the destination adapter.

        The rows of the credentials stay locked until the transaction ends, so no deletion and
        no value change of a named credential commits between this check and what the
        transaction writes (spec 027, research R8, critique E4). The result is the one of
        ``validate_for_adapter``, which defines "validated" (spec 031, research R12).
        """
        named = named_credentials(package)
        held: dict[str, tuple[str, ...] | None] = {}
        if named:
            held = credential_statements.lock_and_read_fields(cursor, self._sql, tuple(named.values()))
        return validate_for_adapter(
            package, declaration, declarations=declarations, stored_fields=held.get, secrets=secrets
        )

    def _require_valid_package(
        self,
        cursor: _Cursor,
        package: ConfigurationPackage,
        declarations: DeclarationSource,
        validated: ValidatedAdapter | None,
    ) -> None:
        """Refuse a package that the transaction must not record; nothing was written.

        A named stored credential that cannot serve its block always refuses. With
        ``validated``, the transaction records that the package was validated with an adapter
        version, so every error finding of ``validate_for_adapter`` refuses: the caller of the
        store checked the declared content before the transaction, with the same declarations.
        Without it, the declared content is judged by that caller only, as before adapter
        versions were recorded.

        Raises:
            CredentialConfigurationError: ``validated`` is given and the declared content has an
                error finding.
            StoredCredentialCheckError: a named credential does not exist, or does not hold a
                field its block needs.
        """
        if validated is None:
            # Only the stored credentials are judged here, so the declared content is not
            # validated a second time inside the write transaction.
            named = named_credentials(package)
            if not named:
                return
            held = credential_statements.lock_and_read_fields(cursor, self._sql, tuple(named.values()))
            refused = stored_credential_findings(package, held.get, declarations=declarations)
            if refused:
                raise StoredCredentialCheckError(refused)
            return
        declaration = declarations.get(package.configuration.source.name)
        validation = self._validated_package(cursor, package, declaration, declarations)
        stored = {(item.code, item.finding.location) for item in validation.stored_credentials}
        for finding in validation.errors:
            if (finding.code, finding.location) not in stored:
                raise CredentialConfigurationError(finding.message)
        if validation.stored_credentials:
            raise StoredCredentialCheckError(validation.stored_credentials)

    def _insert_version_credentials(
        self, cursor: _Cursor, version: ConfigurationVersion, package: ConfigurationPackage
    ) -> None:
        """Record the credential each block of the version names, in the transaction that inserts it."""
        credential_statements.write_version_credentials(
            cursor,
            self._sql,
            config_id=version.config_id,
            registry_version=version.registry_version,
            credentials=named_credentials(package),
        )

    def _insert_configuration_version_row(
        self,
        cursor: _Cursor,
        version: ConfigurationVersion,
        *,
        name: str | None,
        registered_by: str | None = None,
        registration_reason: str | None = None,
    ) -> None:
        """Insert one version and make ``name``, its package's name, the configuration's name.

        Runs inside the transaction that allocates the version, which is always the newest
        one, so the configuration's name is always its latest version's name. ``name`` is
        ``None`` when the package declares an empty name. A version marked
        ``registered_without_validation`` gets its mark row after the version row, which the
        mark's foreign key requires.

        Raises:
            ConfigurationNameInUseError: Another configuration has ``name``. The check runs after
                the version row, so a known checksum still answers with its stored version.
        """
        _require_checksum_digests_content(version.package_checksum, version.declared_content)
        cursor.execute(
            self._sql(_INSERT_CONFIGURATION_VERSION),
            (
                version.config_id,
                version.registry_version,
                version.package_checksum,
                _json(version.declared_content),
                version.created_at.isoformat(),
                registered_by,
                registration_reason,
            ),
        )
        self._refuse_configuration_name_in_use(cursor, name, version.config_id)
        if version.registered_without_validation:
            cursor.execute(
                self._sql(_INSERT_CONFIGURATION_VERSION_UNVALIDATED), (version.config_id, version.registry_version)
            )
        cursor.execute(
            self._sql(_UPDATE_CONFIGURATION_NAME),
            (name, version.config_id),
        )

    def _refuse_configuration_name_in_use(self, cursor: _Cursor, name: str | None, config_id: str) -> None:
        """Raise when a configuration other than ``config_id`` has ``name``; no name is never in use."""
        if name is None:
            return
        cursor.execute(self._sql(_SELECT_CONFIGURATION_WITH_NAME), (name, config_id))
        row = cursor.fetchone()
        if row is not None:
            raise ConfigurationNameInUseError(config_id=str(row[0]), name=name)

    def _refuse_configuration_name_in_use_now(self, name: str | None, config_id: str) -> None:
        """Run the name check on a new connection, after a unique index refused a write."""
        with self._reading() as cursor:
            self._refuse_configuration_name_in_use(cursor, name, config_id)

    def add_configuration_version(
        self,
        config_id: str,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        declarations: DeclarationSource,
        validated: ValidatedAdapter | None = None,
    ) -> tuple[ConfigurationVersion, bool]:
        """Atomically allocate the next version, or return the existing one for a known checksum.

        An existing version is returned unchanged: its actor, reason and
        ``registered_without_validation`` mark stay those of the request that created it.

        ``validated`` is the active version of the adapter that the source names, whose
        declaration ``declarations`` gives, or ``None`` when that declaration is the one of the
        fallback. The transaction first locks the active version and compares (research R12, "A
        race"). With ``validated``, it records the validation of the version it returns, new or
        existing (spec 031, FR-022, FR-022a). The source may name another adapter than an
        earlier version of the configuration.

        Raises:
            ConfigurationAdapterChangedError: the active version of the adapter is not the one
                that the caller validated with. Nothing was written.
        """
        checksum = package.checksum()
        last_conflict: BaseException | None = None
        for attempt in range(_CONFIGURATION_VERSION_ATTEMPTS):
            connection = self._connect()
            try:
                cursor = connection.cursor()
                try:
                    self._require_active_adapter(cursor, config_id, package, validated)
                    self._require_valid_package(cursor, package, declarations, validated)
                    now = datetime.now(timezone.utc)
                    # Read under the lock, before any insert: a known checksum must not end in a
                    # unique violation, which would undo what this transaction records for it.
                    cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION_BY_CHECKSUM), (config_id, checksum))
                    known = cursor.fetchone()
                    created = known is None
                    if known is None:
                        cursor.execute(self._sql(_SELECT_NEXT_CONFIGURATION_VERSION), (config_id,))
                        next_row = cursor.fetchone()
                        next_version = int(next_row[0]) if next_row is not None else 1
                        version = ConfigurationVersion(
                            config_id=config_id,
                            registry_version=next_version,
                            package_checksum=checksum,
                            declared_content=package.declared_content(),
                            created_at=now,
                            registered_without_validation=registered_without_validation,
                        )
                        self._insert_configuration_version_row(
                            cursor,
                            version,
                            name=package.configuration.name or None,
                            registered_by=registered_by,
                            registration_reason=registration_reason,
                        )
                        self._insert_version_credentials(cursor, version, package)
                    else:
                        version = _configuration_version_from_row(known)
                    if validated is not None:
                        adapter_statements.record_validation(
                            cursor,
                            self._sql,
                            config_id=config_id,
                            registry_version=version.registry_version,
                            adapter=validated,
                            now=now,
                        )
                    recorded = adapter_statements.read_validations(
                        cursor, self._sql, config_id, version.registry_version
                    )
                    version = version.model_copy(update={"validated_with": recorded.get(version.registry_version, ())})
                    connection.commit()
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    # DB-API drivers do not share an integrity-error base class;
                    # inspect only documented SQLite/PostgreSQL uniqueness markers.
                    connection.rollback()
                    if not _is_unique_violation(exc):
                        raise
                    last_conflict = exc
                else:
                    return version, created
                finally:
                    cursor.close()
            finally:
                connection.close()

            # The unique index on the name refused a registration that passed the name check. A
            # checksum that another request registered at the same time is found by the next
            # attempt, which reads it under the lock.
            self._refuse_configuration_name_in_use_now(package.configuration.name or None, config_id)
            if attempt + 1 == _CONFIGURATION_VERSION_ATTEMPTS:
                msg = f"Could not allocate a configuration version for {config_id!r}"
                raise ConfigurationVersionAllocationError(msg) from last_conflict
        msg = "Configuration version allocation loop exited unexpectedly"
        raise AssertionError(msg)

    def _lookup_configuration_version_by_checksum(self, config_id: str, checksum: str) -> ConfigurationVersion | None:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION_BY_CHECKSUM), (config_id, checksum))
            row = cursor.fetchone()
            if row is None:
                return None
            return _configuration_version_from_row(
                row, adapter_statements.read_validations(cursor, self._sql, config_id, int(row[1]))
            )

    def lookup_configuration(self, config_id: str) -> LookupResult[ConfigurationSummary]:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION), (config_id,))
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="configuration-not-found")
        return LookupResult(value=_configuration_summary_from_row(row))

    def lookup_configuration_version(self, config_id: str, registry_version: int) -> LookupResult[ConfigurationVersion]:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION), (config_id, registry_version))
            row = cursor.fetchone()
            if row is None:
                return LookupResult(value=None, reason="configuration-version-not-found")
            validated = adapter_statements.read_validations(cursor, self._sql, config_id, registry_version)
        return LookupResult(value=_configuration_version_from_row(row, validated))

    def configuration_version_exists(self, config_id: str, registry_version: int) -> bool:
        """Return whether one configuration version exists, without reading its package."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_CONFIGURATION_VERSION_EXISTS), (config_id, registry_version))
            return cursor.fetchone() is not None

    def list_configurations(self) -> tuple[ConfigurationSummary, ...]:
        """Return every registered configuration in the one stated order (see the SQL)."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATIONS))
            rows = cursor.fetchall()
        return tuple(_configuration_summary_from_row(row) for row in rows)

    def list_configuration_versions(self, config_id: str) -> tuple[ConfigurationVersion, ...]:
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSIONS), (config_id,))
            rows = cursor.fetchall()
            validated = adapter_statements.read_validations(cursor, self._sql, config_id)
        return tuple(_configuration_version_from_row(row, validated) for row in rows)

    def list_configuration_page(
        self, *, name: str | None = None, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationPage:
        """Return up to ``limit`` configurations, newest first, after the ``after`` key.

        Configurations are ordered by ``(created_at, config_id)`` descending; ``after`` is the
        last key of the previous page. ``name`` keeps only configurations whose current name
        is exactly ``name``. The query reads one row past the page to detect a further page.
        """
        conditions: list[str] = []
        parameters: list[object] = []
        if name is not None:
            conditions.append(_CONFIGURATION_LIST_NAME)
            parameters.append(name)
        if after is not None:
            conditions.append(_CONFIGURATION_LIST_AFTER)
            parameters.extend(_keyset_parameters(after))
        statement = _filtered(_SELECT_CONFIGURATION_LIST, conditions) + _CONFIGURATION_LIST_ORDER
        rows, has_more = self._read_page(statement, parameters, limit)
        return ConfigurationPage(items=tuple(_configuration_summary_from_row(row) for row in rows), has_more=has_more)

    def _read_page(
        self,
        statement: str,
        parameters: Sequence[object],
        limit: int,
        follow_up: Callable[[_Cursor, Sequence[Sequence[Any]]], None] | None = None,
        *,
        trailing: Sequence[object] = (),
    ) -> tuple[Sequence[Sequence[Any]], bool]:
        """Read up to ``limit`` rows of ``statement`` and whether more rows follow them.

        ``statement`` has a ``LIMIT ?`` placeholder that this method binds to ``limit + 1``,
        so one row past the page tells whether a further page exists. ``trailing`` binds the
        placeholders after it, such as an ``OFFSET ?``.
        ``follow_up`` runs on the same cursor with the page's rows when the page is not empty.

        Raises:
            ValueError: ``limit`` is less than 1.
        """
        if limit < 1:
            msg = "limit must be a positive integer"
            raise ValueError(msg)
        with self._reading() as cursor:
            cursor.execute(self._sql(statement), (*parameters, limit + 1, *trailing))
            rows = cursor.fetchall()
            page = rows[:limit]
            if follow_up is not None and page:
                follow_up(cursor, page)
        return page, len(rows) > limit

    def list_configuration_version_page(
        self, config_id: str, *, after: int | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationVersionPage:
        """Return up to ``limit`` version summaries of one configuration, newest version first.

        ``after`` is the last ``registry_version`` of the previous page. A second query, one
        per page, reads each listed version's newest run and newest applied run.
        """
        statement = _SELECT_CONFIGURATION_VERSION_LIST
        parameters: list[object] = [config_id]
        if after is not None:
            statement += _CONFIGURATION_VERSION_LIST_AFTER
            parameters.append(after)
        statement += _CONFIGURATION_VERSION_LIST_ORDER
        latest: dict[tuple[int, str], RunReference] = {}
        validated: dict[int, tuple[AdapterVersionRef, ...]] = {}

        def read_latest_runs(cursor: _Cursor, page: Sequence[Sequence[Any]]) -> None:
            validated.update(adapter_statements.read_validations(cursor, self._sql, config_id))
            versions = tuple(int(row[1]) for row in page)
            placeholders = ", ".join("?" for _ in versions)
            cursor.execute(
                self._sql(_SELECT_LATEST_VERSION_RUNS.format(placeholders)),
                (config_id, *versions, config_id, *versions),
            )
            for registry_version, kind, run_id, phase, outcome, started_at, finished_at in cursor.fetchall():
                latest[int(registry_version), str(kind)] = RunReference(
                    run_id=run_id, phase=phase, outcome=outcome, started_at=started_at, finished_at=finished_at
                )

        rows, has_more = self._read_page(statement, parameters, limit, read_latest_runs)
        return ConfigurationVersionPage(
            items=tuple(_configuration_version_summary_from_row(row, latest, validated) for row in rows),
            has_more=has_more,
        )

    def list_runs(
        self, filters: RunFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> RunPage:
        """Return up to ``limit`` runs matching ``filters``, newest first, after the ``after`` key.

        Runs are ordered by ``(started_at, run_id)`` descending; ``after`` is the last key of
        the previous page, so a run created since then is newer and never appears. One query
        reads one row past the page to detect a further page, and one more reads the page's
        audit links. Artifact references and execution links are not loaded.
        """
        conditions: list[str] = []
        parameters: list[object] = []
        if filters.config_id is not None:
            conditions.append(_RUN_LIST_CONFIGURATION)
            parameters.append(filters.config_id)
        if filters.registry_version is not None:
            conditions.append(_RUN_LIST_VERSION)
            parameters.append(filters.registry_version)
        if filters.trigger_type is not None:
            conditions.append(_RUN_LIST_TRIGGER_TYPE)
            parameters.append(filters.trigger_type)
        if filters.schedule_id is not None:
            conditions.append(_RUN_LIST_SCHEDULE)
            parameters.append(filters.schedule_id)
        if filters.scheduled_start_at is not None:
            conditions.append(_RUN_LIST_SCHEDULED_START)
            parameters.append(_utc_iso(filters.scheduled_start_at))
        if after is not None:
            conditions.append(_RUN_LIST_AFTER)
            parameters.extend(_keyset_parameters(after))
        statement = _filtered(_SELECT_PRODUCT_RUN_LIST, conditions) + _RUN_LIST_ORDER
        audit_links: dict[str, list[Sequence[Any]]] = {}

        def read_audit_links(cursor: _Cursor, page: Sequence[Sequence[Any]]) -> None:
            audit_links.update({row[0]: [] for row in page})
            placeholders = ", ".join("?" for _ in page)
            cursor.execute(self._sql(_SELECT_AUDIT_LINKS_FOR_RUNS.format(placeholders)), tuple(audit_links))
            for run_id, event_id in cursor.fetchall():
                audit_links[run_id].append((event_id,))

        rows, has_more = self._read_page(statement, parameters, limit, read_audit_links)
        return RunPage(items=tuple(_run_from_rows(row, (), (), audit_links[row[0]]) for row in rows), has_more=has_more)

    def create_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        events: Sequence[AuditEvent] = (),
        declarations: DeclarationSource = PACKAGED_DECLARATIONS,
        secrets: Sequence[str] = (),
    ) -> None:
        """Store a new schedule, in the state ``active``, and ``events`` in one transaction.

        The transaction locks the active version of the adapter of the configuration version and
        requires that the version of the schedule is valid with it
        (``_require_schedule_version_valid``), so an install or an activation cannot commit
        between that check and the insert. ``declarations`` gives the declaration of the
        destination adapter, and ``secrets`` are redacted from the findings.

        Raises:
            ValueError: The schedule is not in the state ``active``.
            ScheduleNameInUseError: A schedule that is not deleted has the name.
            ScheduleExistsForConfigurationError: The configuration has a schedule that is not deleted.
            ScheduleVersionNotValidForAdapterError: The version has an error finding with the
                active version of its adapter.
            VersionCredentialsMissingError: A stored credential the version names does not exist.
        """
        if schedule.state != "active":
            msg = "a schedule is created in the state active"
            raise ValueError(msg)
        try:
            with self._transaction() as cursor:
                if authorized_by is not None:
                    self._require_schedule_authority(cursor, authorized_by, schedule.operation)
                self._refuse_schedule_conflict(cursor, schedule)
                self._require_schedule_version_valid(
                    cursor, schedule.config_id, schedule.registry_version, declarations, secrets
                )
                credential_statements.lock_version_credentials(
                    cursor, self._sql, config_id=schedule.config_id, registry_version=schedule.registry_version
                )
                cursor.execute(self._sql(_INSERT_SCHEDULE), _schedule_values(schedule))
                for event in events:
                    self._insert_event(cursor, event)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Synchronous DB-API drivers do not share an integrity-error base class. Two
            # requests can both pass the check above; the unique indexes refuse the second,
            # and the check on a new connection then names which rule it broke.
            if not _is_unique_violation(exc):
                raise
            with self._reading() as cursor:
                self._refuse_schedule_conflict(cursor, schedule)
            raise

    def _require_schedule_authority(self, cursor: _Cursor, actor: str, *operations: str) -> None:
        try:
            account = account_statements.lock_active_account(cursor, self._sql, actor)
        except account_statements.AccountNotActiveError:
            msg = "the schedule actor is unavailable"
            raise PermissionError(msg) from None
        if not all(account.allows(schedule_permission(operation)) for operation in operations):
            msg = "the account lacks authority for this schedule operation"
            raise PermissionError(msg)

    def _require_schedule_version_valid(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        config_id: str,
        registry_version: int,
        declarations: DeclarationSource,
        secrets: Sequence[str],
    ) -> None:
        """Lock the active version of the adapter of a schedule's version, and require that the version is valid with it.

        Runs in the transaction that writes the schedule, before the stored credentials are locked
        (the lock order of ``_require_active_adapter``). A recorded validation of the pair is
        enough. Otherwise the stored version is validated here, and a pass is recorded (spec 031,
        FR-026b). A version whose source names the Infrahub adapter, or an adapter with no active
        version, is not validated: there is no adapter version to validate with, and a run of it
        is refused with ``adapter-not-installed``.

        Raises:
            ScheduleVersionNotValidForAdapterError: the version has an error finding.
        """
        current = self._lock_active_of_stored_version(cursor, config_id, registry_version)
        if current is None:
            return
        recorded = adapter_statements.read_validations(cursor, self._sql, config_id, registry_version)
        if _active_ref(current) in recorded.get(registry_version, ()):
            return
        validation = self._validate_stored_version(
            cursor, config_id, registry_version, current, declarations, secrets=secrets, now=_now(None)
        )
        if not validation.valid:
            raise ScheduleVersionNotValidForAdapterError(validation)

    def _refuse_schedule_conflict(self, cursor: _Cursor, schedule: ScheduleRecord) -> None:
        """Raise when another schedule that is not deleted has the name or the configuration."""
        cursor.execute(
            self._sql("SELECT 1 FROM schedules WHERE name = ? AND state <> 'deleted' AND schedule_id <> ?"),
            (schedule.name, schedule.schedule_id),
        )
        if cursor.fetchone() is not None:
            msg = f"a schedule that is not deleted already has the name {schedule.name!r}"
            raise ScheduleNameInUseError(msg)
        cursor.execute(
            self._sql(
                "SELECT schedule_id, name FROM schedules WHERE config_id = ? AND state <> 'deleted' "
                "AND schedule_id <> ?"
            ),
            (schedule.config_id, schedule.schedule_id),
        )
        row = cursor.fetchone()
        if row is not None:
            raise ScheduleExistsForConfigurationError(
                config_id=schedule.config_id, schedule_id=str(row[0]), name=str(row[1])
            )

    def _read_schedule(self, cursor: _Cursor, schedule_id: str) -> ScheduleRecord | None:
        cursor.execute(self._sql(_SELECT_SCHEDULE), (schedule_id,))
        row = cursor.fetchone()
        return None if row is None else _schedule_from_row(row)

    def _locked_schedule(self, cursor: _Cursor, schedule_id: str) -> ScheduleRecord:
        """Lock one schedule row for the caller's transaction, then read it.

        Raises:
            ScheduleNotFoundError: No schedule has the identifier.
        """
        cursor.execute(self._sql(_LOCK_SCHEDULE), (schedule_id,))
        schedule = self._read_schedule(cursor, schedule_id)
        if schedule is None:
            msg = f"schedule {schedule_id!r} is not stored"
            raise ScheduleNotFoundError(msg)
        return schedule

    def lookup_schedule(self, schedule_id: str) -> LookupResult[ScheduleRecord]:
        """Look up one schedule by its identifier; a deleted schedule is returned too."""
        with self._reading() as cursor:
            schedule = self._read_schedule(cursor, schedule_id)
        if schedule is None:
            return LookupResult(value=None, reason="schedule is not stored")
        return LookupResult(value=schedule)

    def list_schedules(
        self, filters: ScheduleFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> SchedulePage:
        """Return up to ``limit`` schedules matching ``filters``, newest first, after the ``after`` key.

        Schedules are ordered by ``(created_at, schedule_id)`` descending; ``after`` is the last
        key of the previous page. Without a state filter, deleted schedules are left out. The
        query reads one row past the page to detect a further page.
        """
        conditions: list[str] = []
        parameters: list[object] = []
        if filters.config_id is not None:
            conditions.append(_SCHEDULE_LIST_CONFIGURATION)
            parameters.append(filters.config_id)
        if filters.prefect_synced is not None:
            conditions.append("prefect_synced = ?")
            parameters.append(filters.prefect_synced)
        if filters.operation is not None:
            conditions.append("operation = ?")
            parameters.append(filters.operation)
        if filters.state is None:
            conditions.append(_SCHEDULE_LIST_NOT_DELETED)
        else:
            conditions.append(_SCHEDULE_LIST_STATE)
            parameters.append(filters.state)
        if after is not None:
            conditions.append(_SCHEDULE_LIST_AFTER)
            parameters.extend(_keyset_parameters(after))
        statement = _filtered(_SELECT_SCHEDULE_LIST, conditions) + _SCHEDULE_LIST_ORDER
        rows, has_more = self._read_page(statement, parameters, limit)
        return SchedulePage(items=tuple(_schedule_from_row(row) for row in rows), has_more=has_more)

    def update_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        expected_updated_at: datetime | None = None,
        events: Sequence[AuditEvent] = (),
        declarations: DeclarationSource = PACKAGED_DECLARATIONS,
        secrets: Sequence[str] = (),
    ) -> ScheduleRecord:
        """Save a change of a schedule's settings, state or owner, with ``events``, and return what is stored.

        The row is locked first, so the checks and the update see one state. The change
        writes the version, the cadence, the write settings, the state and its reason, the
        owner, the Prefect schedule fields and ``updated_at``. It does not write
        ``last_start_at`` or the count of failed runs, which the admission of a start and the
        end of a run own; a schedule that leaves the reason ``repeated-failures``, by a resume
        or by a stop with another reason, gets the count set to zero (FR-032). It clears ``waiting_start_at`` when the schedule leaves the
        state ``active`` or its cadence or overlap policy changes: the waiting flow run then
        creates no run, and the wait must not block the later starts.

        Raises:
            ScheduleNotFoundError: No schedule has the identifier.
            ScheduleDeletedError: The stored schedule is deleted.
            ScheduleChangedError: ``expected_updated_at`` is given and differs from the stored value.
            ScheduleTransitionError: The stored state cannot move to the requested state.
            ValueError: The change sets the name, the configuration or the creation time.
            ScheduleVersionNotValidForAdapterError: The change pins another version, and that
                version has an error finding with the adapter version that the configuration
                uses (``declarations`` and ``secrets`` as for ``create_schedule``).
            VersionCredentialsMissingError: The change pins another version, and a stored
                credential that version names does not exist.
        """
        with self._transaction() as cursor:
            stored = self._locked_schedule(cursor, schedule.schedule_id)
            if stored.state == "deleted":
                msg = f"schedule {schedule.schedule_id!r} is deleted and accepts no action"
                raise ScheduleDeletedError(msg)
            if expected_updated_at is not None and stored.updated_at != expected_updated_at:
                msg = f"schedule {schedule.schedule_id!r} changed after it was read"
                raise ScheduleChangedError(msg)
            if authorized_by is not None:
                self._require_schedule_authority(cursor, authorized_by, stored.operation, schedule.operation)
            for field in _SCHEDULE_FIXED_FIELDS:
                if getattr(schedule, field) != getattr(stored, field):
                    msg = f"a change cannot set the {field} of a schedule"
                    raise ValueError(msg)
            if schedule.state not in _SCHEDULE_TRANSITIONS[stored.state]:
                msg = f"a schedule in the state {stored.state!r} cannot move to the state {schedule.state!r}"
                raise ScheduleTransitionError(msg)
            if schedule.state != "deleted" and schedule.registry_version != stored.registry_version:
                # The same locks and checks as a creation: neither an install, an activation nor a
                # deletion of a credential that the new version names can commit beside this change.
                self._require_schedule_version_valid(
                    cursor, schedule.config_id, schedule.registry_version, declarations, secrets
                )
                credential_statements.lock_version_credentials(
                    cursor, self._sql, config_id=schedule.config_id, registry_version=schedule.registry_version
                )
            # A schedule that leaves a stop for repeated failures counts its failed runs from zero
            # again: when it is resumed, and when a resume stores another reason to stop it, so a
            # later change that makes it active does not keep the old count.
            resumed_after_failures = (
                stored.state_reason == "repeated-failures" and schedule.state_reason != "repeated-failures"
            )
            cursor.execute(
                self._sql(_UPDATE_SCHEDULE),
                (
                    schedule.registry_version,
                    schedule.cron,
                    schedule.timezone,
                    schedule.operation,
                    schedule.write_target or "",
                    schedule.write_when_left_out,
                    schedule.left_out_set_by,
                    None if schedule.left_out_set_at is None else _utc_iso(schedule.left_out_set_at),
                    schedule.overlap_policy,
                    schedule.start_late_by_at_most_seconds,
                    schedule.state,
                    schedule.state_reason,
                    schedule.owner,
                    0 if resumed_after_failures else stored.consecutive_failures,
                    schedule.prefect_schedule_id,
                    schedule.prefect_synced,
                    _utc_iso(schedule.updated_at),
                    schedule.schedule_id,
                ),
            )
            if _ends_waiting_start(stored, schedule):
                cursor.execute(
                    self._sql("UPDATE schedules SET waiting_start_at = NULL WHERE schedule_id = ?"),
                    (schedule.schedule_id,),
                )
            for event in events:
                self._insert_event(cursor, event)
            updated = self._read_schedule(cursor, schedule.schedule_id)
        assert updated is not None
        return updated

    def record_schedule_prefect_sync(
        self,
        schedule_id: str,
        *,
        prefect_schedule_id: str | None,
        synced: bool,
        expected_updated_at: datetime | None = None,
    ) -> bool:
        """Record the Prefect schedule of a schedule and whether it matches the record.

        Only these two fields are written, so a call made after a request to Prefect cannot
        undo a change that was saved in between. With ``expected_updated_at``, nothing is
        written when the stored schedule changed after it was read: the Prefect schedule was
        made from the earlier record, so the change keeps ``prefect_synced`` as it saved it.
        Returns whether a schedule was written.
        """
        if expected_updated_at is None:
            return self._execution_update(
                "UPDATE schedules SET prefect_schedule_id = ?, prefect_synced = ? WHERE schedule_id = ?",
                (prefect_schedule_id, synced, schedule_id),
            )
        return self._execution_update(
            "UPDATE schedules SET prefect_schedule_id = ?, prefect_synced = ? WHERE schedule_id = ? AND updated_at = ?",
            (prefect_schedule_id, synced, schedule_id, _utc_iso(expected_updated_at)),
        )

    def _read_schedule_branches(
        self, cursor: _Cursor, schedule_id: str, states: Sequence[ScheduleBranchState]
    ) -> tuple[ScheduleBranch, ...]:
        statement = _SELECT_SCHEDULE_BRANCHES
        if states:
            statement += f" AND state IN ({', '.join('?' for _ in states)})"
        cursor.execute(self._sql(statement + _SCHEDULE_BRANCH_ORDER), (schedule_id, *states))
        return tuple(_schedule_branch_from_row(row) for row in cursor.fetchall())

    def schedule_branches(
        self, schedule_id: str, *, states: Sequence[ScheduleBranchState] = ()
    ) -> tuple[ScheduleBranch, ...]:
        """Return the branch rows of a schedule, oldest first, optionally only those in ``states``."""
        with self._reading() as cursor:
            return self._read_schedule_branches(cursor, schedule_id, states)

    def lookup_schedule_branch(self, run_id: str) -> LookupResult[ScheduleBranch]:
        """Look up the branch row of one run with branch review."""
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_SCHEDULE_BRANCH), (run_id,))
            row = cursor.fetchone()
        if row is None:
            return LookupResult(value=None, reason="the run has no schedule branch")
        return LookupResult(value=_schedule_branch_from_row(row))

    def update_schedule_branch(self, branch: ScheduleBranch, *, events: Sequence[AuditEvent] = ()) -> ScheduleBranch:
        """Save the state, the proposed change and the replacing run of a branch row, with ``events``.

        A row moves from ``pending`` to ``open``, ``removed``, ``replaced`` or ``kept``, and
        from ``open`` to ``replaced`` or ``kept``. A row in a final state accepts no change.

        Raises:
            ScheduleNotFoundError: The run has no branch row.
            ScheduleTransitionError: The stored state cannot move to the requested state.
            ValueError: The change sets the schedule, the branch name or the creation time.
        """
        with self._transaction() as cursor:
            cursor.execute(self._sql("UPDATE schedule_branches SET run_id = run_id WHERE run_id = ?"), (branch.run_id,))
            cursor.execute(self._sql(_SELECT_SCHEDULE_BRANCH), (branch.run_id,))
            row = cursor.fetchone()
            if row is None:
                msg = f"run {branch.run_id!r} has no schedule branch"
                raise ScheduleNotFoundError(msg)
            stored = _schedule_branch_from_row(row)
            for field in _SCHEDULE_BRANCH_FIXED_FIELDS:
                if getattr(branch, field) != getattr(stored, field):
                    msg = f"a change cannot set the {field} of a schedule branch"
                    raise ValueError(msg)
            if branch.state not in _SCHEDULE_BRANCH_TRANSITIONS.get(stored.state, frozenset()):
                msg = f"a schedule branch in the state {stored.state!r} cannot move to the state {branch.state!r}"
                raise ScheduleTransitionError(msg)
            cursor.execute(
                self._sql(
                    "UPDATE schedule_branches SET state = ?, proposed_change_id = ?, replaced_by_run_id = ? "
                    "WHERE run_id = ?"
                ),
                (branch.state, branch.proposed_change_id, branch.replaced_by_run_id, branch.run_id),
            )
            for event in events:
                self._insert_event(cursor, event)
        return branch

    def record_branch_review_outcome(
        self,
        outcome: BranchReviewOutcome,
        *,
        events: Sequence[AuditEvent] = (),
        earlier_events: Mapping[str, Sequence[AuditEvent]] | None = None,
    ) -> BranchReviewOutcome:
        """Save the part of a run's ``branch_review`` that follows its write, in one transaction.

        The run's own branch row moves from ``pending`` to ``open`` when the run opened its
        proposed change; a row that another run already handled stays as it is. Each run of ``outcome.replaced`` moves to ``replaced`` and each run
        of ``outcome.kept`` whose cause is ``merged`` or ``closed`` moves to ``kept``; a run
        kept because it is ``approved`` stays ``open``. An earlier row that is no longer in
        the state ``pending`` or ``open`` was handled by another run: it is left as it is,
        left out of the saved outcome, and its events of ``earlier_events`` are not written.
        The saved outcome is merged into ``branch_review`` of the run's results, and
        ``events`` and the events of the handled earlier rows are written.

        Raises:
            ScheduleNotFoundError: The run has no branch row.
        """
        by_run = earlier_events or {}
        with self._transaction() as cursor:
            cursor.execute(
                self._sql("UPDATE schedule_branches SET run_id = run_id WHERE run_id = ?"), (outcome.run_id,)
            )
            cursor.execute(self._sql(_SELECT_SCHEDULE_BRANCH), (outcome.run_id,))
            row = cursor.fetchone()
            if row is None:
                msg = f"run {outcome.run_id!r} has no schedule branch"
                raise ScheduleNotFoundError(msg)
            own = _schedule_branch_from_row(row)
            if outcome.proposed_change_id is not None:
                # A later run of the schedule may have replaced this run's `pending` row while
                # the proposed change was opened (research R15); that row stays as it is.
                cursor.execute(
                    self._sql(
                        "UPDATE schedule_branches SET state = 'open', proposed_change_id = ? "
                        "WHERE run_id = ? AND state = 'pending'"
                    ),
                    (outcome.proposed_change_id, outcome.run_id),
                )
            handled: list[str] = []
            replaced = [
                earlier
                for earlier in outcome.replaced
                if self._settle_earlier_branch(cursor, own.schedule_id, earlier, "replaced", outcome.run_id)
            ]
            handled.extend(replaced)
            kept = [
                item
                for item in outcome.kept
                if self._settle_earlier_branch(
                    cursor, own.schedule_id, item.run_id, "open" if item.cause == "approved" else "kept", None
                )
            ]
            handled.extend(item.run_id for item in kept)
            saved = outcome.model_copy(update={"replaced": tuple(replaced), "kept": tuple(kept)})
            cursor.execute(self._sql("SELECT results FROM product_runs WHERE run_id = ?"), (outcome.run_id,))
            results_row = cursor.fetchone()
            current = {} if results_row is None else dict(_JSON_MAPPING_ADAPTER.validate_json(str(results_row[0])))
            previous = current.get("branch_review")
            entry = dict(previous) if isinstance(previous, Mapping) else {}
            current["branch_review"] = {**entry, **saved.results_entry()}
            cursor.execute(
                self._sql("UPDATE product_runs SET results = ? WHERE run_id = ?"), (_json(current), outcome.run_id)
            )
            for event in (*events, *(item for run_id in handled for item in by_run.get(run_id, ()))):
                self._insert_event(cursor, event)
        return saved

    def _settle_earlier_branch(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        schedule_id: str,
        run_id: str,
        state: ScheduleBranchState,
        replaced_by_run_id: str | None,
    ) -> bool:
        """Move an earlier branch row of the schedule to ``state``; return whether it was still pending or open."""
        cursor.execute(
            self._sql(
                "UPDATE schedule_branches SET state = ?, replaced_by_run_id = ? "
                "WHERE run_id = ? AND schedule_id = ? AND state IN ('pending', 'open')"
            ),
            (state, replaced_by_run_id, run_id, schedule_id),
        )
        return cursor.rowcount == 1

    def _run_of_start(self, cursor: _Cursor, schedule_id: str, scheduled_start_at: datetime) -> str | None:
        cursor.execute(self._sql(_SELECT_RUN_OF_START), (schedule_id, _utc_iso(scheduled_start_at)))
        row = cursor.fetchone()
        return None if row is None else str(row[0])

    def admit_scheduled_start(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        schedule_id: str,
        scheduled_start_at: datetime,
        flow_run_id: str,
        worker_id: str,
        now: datetime,
        decision: ScheduledStartDecision,
        *,
        claim_verifier: str,
        receipt_age_limit: timedelta | None = None,
    ) -> ScheduledStartResult:
        """Write the decision on one start of a schedule in one transaction (spec 021, research R2).

        The schedule row is locked first, so two admissions of one schedule run one after the
        other. A schedule that is not ``active`` writes nothing and answers
        ``schedule-not-active``. Otherwise the transaction moves the rows of
        ``decision.kept_run_ids`` to the state ``kept``, writes the events of the decision, and
        sets ``last_start_at`` to the start when it is later. A start queued under the ``queue``
        policy becomes ``waiting_start_at``; any other decision on the waiting start clears it,
        and that start is exempt from the check against ``last_start_at``. A decision with the
        cause ``approval-required`` or ``owner-not-found`` also moves the schedule to the state
        ``stopped`` with that reason. For a start that runs it also writes the run, its
        receipt already accepted, its ``sync`` write admission, its one execution already
        claimed by ``worker_id``, and a ``pending`` branch row for a run with branch review.
        When ``receipt_age_limit`` is given, a start that runs checks again, in the transaction,
        that no run of the configuration is in progress (`run_in_progress`). This finds a run that
        a person started while the decision was made, which can take seconds when it reads
        Infrahub. It does not close the race: a person's request takes no lock that this
        transaction holds, so on PostgreSQL one that commits between this check and the commit
        of the admission is not seen.

        Raises:
            ScheduleNotFoundError: No schedule has the identifier.
            DuplicateRunError: The start already has a run; nothing is written.
            ScheduledStartAlreadyRecordedError: The start is not later than ``last_start_at``,
                is not the waiting start and has no run, so it was already recorded.
            ScheduleChangedError: The decision was made from another ``last_start_at``,
                ``waiting_start_at`` or ``updated_at``, its
                run does not match the stored schedule, a kept run has no branch row in
                the states ``pending`` and ``open``, or a run of the configuration started
                after a decision to run.
            ConfigurationNotFoundError: The schedule's configuration version is not registered.
        """
        try:
            with self._transaction() as cursor:
                result = self._admit_scheduled_start(
                    cursor,
                    schedule_id,
                    scheduled_start_at,
                    flow_run_id,
                    worker_id,
                    now,
                    decision,
                    receipt_age_limit=receipt_age_limit,
                )
                if result.run_id is not None:
                    self._bind_execution_verifier(cursor, result.run_id, flow_run_id, claim_verifier)
                return result
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # The unique index on the start is what refuses a second run if the check under
            # the lock did not; DB-API drivers share no integrity-error base class.
            if not _is_unique_violation(exc):
                raise
            with self._reading() as cursor:
                existing = self._run_of_start(cursor, schedule_id, scheduled_start_at)
            if existing is None:
                raise
            raise DuplicateRunError(_start_has_run_message(schedule_id, scheduled_start_at, existing)) from exc

    def _admit_scheduled_start(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        schedule_id: str,
        scheduled_start_at: datetime,
        flow_run_id: str,
        worker_id: str,
        now: datetime,
        decision: ScheduledStartDecision,
        *,
        receipt_age_limit: timedelta | None = None,
    ) -> ScheduledStartResult:
        schedule = self._locked_schedule(cursor, schedule_id)
        if schedule.state != "active":
            return ScheduledStartResult(started=False, cause="schedule-not-active", schedule=schedule)
        existing = self._run_of_start(cursor, schedule_id, scheduled_start_at)
        if existing is not None:
            raise DuplicateRunError(_start_has_run_message(schedule_id, scheduled_start_at, existing))
        # The start that waits under the `queue` policy was recorded when it was queued; its
        # later admissions are the same start (research R7).
        waiting = schedule.waiting_start_at is not None and scheduled_start_at == schedule.waiting_start_at
        if not waiting and schedule.last_start_at is not None and scheduled_start_at <= schedule.last_start_at:
            msg = (
                f"the start {_utc_iso(scheduled_start_at)} of schedule {schedule_id!r} is not later than "
                "its last recorded start"
            )
            raise ScheduledStartAlreadyRecordedError(msg)
        _refuse_stale_decision(schedule, decision)
        self._check_start_authority(cursor, schedule, decision)
        if isinstance(decision, ScheduledStartRun) and receipt_age_limit is not None:
            self._refuse_run_started_since(cursor, schedule.config_id, now - receipt_age_limit)
        for kept_run_id in decision.kept_run_ids:
            cursor.execute(
                self._sql(
                    "UPDATE schedule_branches SET state = 'kept' WHERE run_id = ? AND schedule_id = ? "
                    "AND state IN ('pending', 'open')"
                ),
                (kept_run_id, schedule_id),
            )
            if cursor.rowcount != 1:
                msg = f"run {kept_run_id!r} has no pending or open branch of schedule {schedule_id!r}"
                raise ScheduleChangedError(msg)
        run_id: str | None = None
        cause = None
        if isinstance(decision, ScheduledStartRun):
            run_id = decision.run.run_id
            self._insert_scheduled_run(cursor, schedule, scheduled_start_at, flow_run_id, worker_id, now, decision)
        else:
            cause = decision.cause
        for event in decision.events:
            self._insert_event(cursor, event)
        # A queued start waits; the waiting start's own admission ends the wait unless it is
        # queued again. `last_start_at` never moves back to the waiting start.
        if cause == "queued":
            waiting_start_at: datetime | None = scheduled_start_at
        elif waiting:
            waiting_start_at = None
        else:
            waiting_start_at = schedule.waiting_start_at
        last_start_at = (
            scheduled_start_at if schedule.last_start_at is None else max(schedule.last_start_at, scheduled_start_at)
        )
        cursor.execute(
            self._sql("UPDATE schedules SET last_start_at = ?, waiting_start_at = ? WHERE schedule_id = ?"),
            (
                _utc_iso(last_start_at),
                None if waiting_start_at is None else _utc_iso(waiting_start_at),
                schedule_id,
            ),
        )
        self._stop_for_cause(cursor, schedule_id, cause, now)
        stored = self._read_schedule(cursor, schedule_id)
        assert stored is not None
        earlier = self._read_schedule_branches(cursor, schedule_id, _EARLIER_BRANCH_STATES)
        return ScheduledStartResult(
            started=run_id is not None,
            cause=cause,
            run_id=run_id,
            schedule=stored,
            earlier_branches=tuple(branch for branch in earlier if branch.run_id != run_id),
        )

    def _refuse_run_started_since(self, cursor: _Cursor, config_id: str, oldest: datetime) -> None:
        """Raise ``ScheduleChangedError`` when a run of the configuration is in progress.

        The decision to run read the runs in progress outside the admission's transaction,
        possibly seconds earlier while it read Infrahub: a run admitted since then makes the
        caller decide again.
        """
        in_progress = self._run_in_progress(cursor, config_id, oldest)
        if in_progress is not None:
            msg = f"run {in_progress!r} of configuration {config_id!r} started after the decision to run"
            raise ScheduleChangedError(msg)

    def _check_start_authority(
        self, cursor: _Cursor, schedule: ScheduleRecord, decision: ScheduledStartDecision
    ) -> None:
        """Order a start's owner decision with grants or revocations in the same transaction."""
        try:
            owner = account_statements.lock_active_account(cursor, self._sql, schedule.owner)
            loss = None if owner.allows(schedule_permission(schedule.operation)) else "permission-lost"
        except account_statements.AccountNotActiveError:
            loss = "owner-not-found"
        expected = (
            decision.cause
            if isinstance(decision, ScheduledStartNotRun) and decision.cause in {"owner-not-found", "permission-lost"}
            else None
        )
        if expected != loss:
            msg = "schedule owner authority changed during admission"
            raise ScheduleChangedError(msg)

    def _stop_for_cause(self, cursor: _Cursor, schedule_id: str, cause: str | None, now: datetime) -> None:
        """Stop the schedule when the cause of the decision is ``approval-required`` or ``owner-not-found``.

        The worker found, when it admitted a start, that the schedule writes to the default
        branch while the Sync API requires approval (research R6), or that the owner's account
        is disabled or deleted. The stop is saved in the transaction of that admission, with the
        events of the decision, and the cause is the reason. ``updated_at`` moves, so a request
        of the Sync API made from the schedule as it was read is refused and reads it again.
        Any other cause does nothing.
        """
        if cause not in {"approval-required", "owner-not-found", "permission-lost"}:
            return
        cursor.execute(
            self._sql(
                "UPDATE schedules SET state = ?, state_reason = ?, "
                "prefect_synced = FALSE, waiting_start_at = NULL, updated_at = ? WHERE schedule_id = ?"
            ),
            ("paused" if cause == "permission-lost" else "stopped", cause, _utc_iso(now), schedule_id),
        )

    def _insert_scheduled_run(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        schedule: ScheduleRecord,
        scheduled_start_at: datetime,
        flow_run_id: str,
        worker_id: str,
        now: datetime,
        decision: ScheduledStartRun,
    ) -> None:
        """Write the run of a start with its receipt, its write admission and its claimed execution."""
        run = decision.run
        from_schedule = (schedule.schedule_id, schedule.owner, schedule.config_id, schedule.registry_version)
        if (
            (run.schedule_id, run.actor, run.config_id, run.registry_version) != from_schedule
            or run.operation != schedule.operation
            or run.scheduled_start_at != scheduled_start_at
            or decision.branch_review is not (schedule.write_target == "branch-review")
        ):
            msg = f"the run of the start does not match the stored schedule {schedule.schedule_id!r}"
            raise ScheduleChangedError(msg)
        cursor.execute(
            self._sql(
                "SELECT package_checksum FROM configuration_versions WHERE config_id = ? AND registry_version = ?"
            ),
            (schedule.config_id, schedule.registry_version),
        )
        version = cursor.fetchone()
        if version is None:
            msg = f"configuration version {schedule.config_id}@{schedule.registry_version} is not registered"
            raise ConfigurationNotFoundError(msg)
        if str(version[0]) != run.package_checksum:
            msg = f"the run of the start does not hold the package of {schedule.config_id}@{schedule.registry_version}"
            raise ScheduleChangedError(msg)
        receipt = _scheduled_start_receipt(run, flow_run_id, now)
        self._insert_product_run_row(cursor, run)
        cursor.execute(self._sql(_INSERT_MUTATION_RECEIPT), _receipt_values(receipt))
        if schedule.operation == "sync":
            cursor.execute(
                self._sql("INSERT INTO write_admissions (run_id, receipt_id, operation) VALUES (?, ?, ?)"),
                (run.run_id, receipt.receipt_id, receipt.operation),
            )
        link = PrefectExecutionLink(
            flow_run_id=flow_run_id,
            purpose=schedule.operation,
            attempt=1,
            submitted_at=now,
            claimed_at=now,
            claiming_worker_id=worker_id,
        )
        self._insert_prefect_execution(cursor, run.run_id, link, 0, mutation_receipt_id=receipt.receipt_id)
        if decision.branch_review:
            cursor.execute(
                self._sql(_INSERT_SCHEDULE_BRANCH),
                (run.run_id, schedule.schedule_id, run.destination_branch, None, "pending", None, _utc_iso(now)),
            )

    def run_in_progress(self, config_id: str, now: datetime, receipt_age_limit: timedelta) -> str | None:
        """Return the newest run of a configuration that is in progress, or ``None`` (research R7).

        A run is in progress when one of its executions has no terminal verdict, when it has
        an automatic resume row that is not ``ended`` (spec 030, research R11), or when it
        has an unresolved receipt of a stage operation that was created less than
        ``receipt_age_limit`` before ``now``. A run in phase ``planned`` that waits for a
        person, an abandoned execution, and an interrupted run with no automatic resume row
        waiting or running all have a terminal verdict, so they are not in progress. The
        receipt times are compared as times, not as text.
        """
        with self._reading() as cursor:
            return self._run_in_progress(cursor, config_id, now - receipt_age_limit)

    def _run_in_progress(self, cursor: _Cursor, config_id: str, oldest: datetime) -> str | None:
        """`run_in_progress` with the caller's cursor; a receipt counts when created after ``oldest``."""
        cursor.execute(self._sql(_SELECT_RUN_WITH_OPEN_EXECUTION), (config_id,))
        row = cursor.fetchone()
        if row is not None:
            return str(row[0])
        cursor.execute(self._sql(_SELECT_UNRESOLVED_STAGE_RECEIPTS), (config_id, *_ARBITRATED_OPERATIONS))
        for run_id, created_at in cursor.fetchall():
            if datetime.fromisoformat(str(created_at)) > oldest:
                return str(run_id)
        return None

    def write_holder_state(self, run_id: str, config_id: str) -> HolderState | None:
        """Return whether one run of a configuration still has an open write, in one read.

        ``None`` when the run does not exist or belongs to another configuration. Otherwise
        ``HolderState.writing`` is true when the run has an execution whose purpose is in
        ``WRITE_PURPOSES``, that a worker claimed and that has no terminal verdict, and
        ``HolderState.write_ended_at`` is the latest terminal time of those claimed write
        executions, in UTC.
        """
        with self._reading() as cursor:
            cursor.execute(self._sql(_SELECT_RUN_WRITE_STATE), (*WRITE_PURPOSES, run_id, config_id))
            rows = cursor.fetchall()
        if not rows:
            return None
        writing = False
        ended: list[datetime] = []
        for flow_run_id, terminal_at in rows:
            if flow_run_id is None:
                continue
            if terminal_at is None:
                writing = True
            else:
                ended.append(datetime.fromisoformat(str(terminal_at)).astimezone(timezone.utc))
        return HolderState(writing=writing, write_ended_at=max(ended, default=None))

    def create_account(
        self,
        *,
        name: str,
        password_hash: str | None,
        administrator: bool = False,
        environment_managed: bool = False,
        custodian_id: str | None = None,
        now: datetime | None = None,
        event_for: Callable[[str], AuditEvent] | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> Account:
        """Create an active account with a new identifier and a new short identifier.

        ``event_for`` builds the event of the creation from the new identifier; the event is
        written in the transaction of the account, so a failure of either writes neither.

        Raises:
            AccountNameTakenError: an account that is not deleted has this name, in any letter case.
            AccountIdentifierAllocationError: every generated identifier was already in use.
        """
        created_at = _now(now)
        for _attempt in range(_ACCOUNT_IDENTIFIER_ATTEMPTS):
            try:
                with self._transaction() as cursor:
                    if managed_by:
                        subjects, _ = account_statements.lock_access_participants(cursor, self._sql, managed_by.actor)
                        managed_by.recheck(cursor, self._sql)
                        manager = account_statements.require_manager(
                            subjects, managed_by.actor, administrator=administrator
                        )
                        custodian_id = None if manager.administrator else managed_by.actor
                    account = account_statements.create_account(
                        cursor,
                        self._sql,
                        name=name,
                        password_hash=password_hash,
                        administrator=administrator,
                        environment_managed=environment_managed,
                        custodian_id=custodian_id,
                        now=created_at,
                    )
                    if event_for is not None:
                        self._insert_event(cursor, event_for(account.account_id))
                    return account
            except Exception as exc:  # pylint: disable=broad-exception-caught
                # DB-API drivers do not share an integrity-error base class;
                # inspect only documented SQLite/PostgreSQL uniqueness markers.
                if not _is_unique_violation(exc):
                    raise
            # The refused transaction is over. A new read tells a taken name from an identifier
            # that is in use; only the second is worth another attempt.
            if self.lookup_account_by_name(name) is not None:
                msg = f"The account name {name!r} is already taken"
                raise AccountNameTakenError(msg)
        msg = "Could not choose an unused account identifier"
        raise AccountIdentifierAllocationError(msg)

    def lookup_account(self, account_id: str) -> Account | None:
        """Return the account with this identifier, deleted or not."""
        with self._reading() as cursor:
            return account_statements.read_account(cursor, self._sql, account_id)

    def lookup_account_by_name(self, name: str) -> Account | None:
        """Return the account that has this name, in any letter case."""
        with self._reading() as cursor:
            return account_statements.read_account_by_name(cursor, self._sql, name)

    def lookup_accounts(self, account_ids: Sequence[str]) -> dict[str, Account]:
        """Return the accounts among these identifiers, deleted or not, by identifier."""
        if not account_ids:
            return {}
        with self._reading() as cursor:
            return account_statements.read_accounts(cursor, self._sql, account_ids)

    def list_accounts(self, *, disabled: bool | None = None) -> tuple[Account, ...]:
        """Return the accounts that are not deleted, by name; only one state when ``disabled`` is given."""
        with self._reading() as cursor:
            return account_statements.list_accounts(cursor, self._sql, disabled=disabled)

    def _record_role_receipt(self, cursor: _Cursor, receipt: MutationReceipt) -> MutationReceipt | None:
        """Reserve the caller's key, or return the original outcome for exactly the same request."""
        cursor.execute(
            self._sql(_INSERT_MUTATION_RECEIPT + " ON CONFLICT (actor, key_digest) DO NOTHING"),
            _receipt_values(receipt),
        )
        if cursor.rowcount:
            return None
        cursor.execute(self._sql(_SELECT_MUTATION_RECEIPT), (receipt.actor, receipt.key_digest))
        row = cursor.fetchone()
        if row is None or (prior := _receipt_from_row(row)).request_fingerprint != receipt.request_fingerprint:
            raise account_statements.RoleDecisionError(account_statements.ROLE_KEY_CONFLICT)
        return prior

    def handoff_required_for(self, account_id: str) -> tuple[str, ...]:
        """Report which grants require independent password handoff for this account."""
        with self._reading() as cursor:
            return account_statements.handoff_required_for(cursor, self._sql, account_id)

    def decide_account_role(
        self,
        receipt: MutationReceipt,
        role: Role,
        *,
        granted: bool,
        event: AuditEvent,
        credential_id: str | None = None,
    ) -> MutationReceipt:
        """Apply a held role to a peer, or persist an inert request for independent review."""
        with self._transaction() as cursor:
            subjects, custodians = account_statements.lock_access_participants(
                cursor, self._sql, receipt.resource_id, receipt.actor
            )
            account_statements.AccountAuthority(receipt.actor, credential_id).recheck(cursor, self._sql)
            manager = account_statements.require_manager(subjects, receipt.actor)
            target = account_statements.require_target(subjects, receipt.resource_id)
            direct = manager.administrator or (role in manager.roles and manager.account_id != target.account_id)
            if direct and granted:
                account_statements.require_custody(target, subjects, custodians, role=role)
            request_id = f"req-{uuid4().hex}"
            if not direct:
                receipt = receipt.model_copy(
                    update={
                        "response_status": 202,
                        "response_body": {
                            **(receipt.response_body or {}),
                            "state": "pending",
                            "request_id": request_id,
                        },
                    }
                )
            replay = self._record_role_receipt(cursor, receipt)
            if replay is not None:
                if replay.response_status == 200 and not direct:
                    raise account_statements.RoleDecisionError(account_statements.ROLE_CHANGE_FORBIDDEN)
                return replay
            if direct:
                account_statements.set_account_role(cursor, self._sql, target.account_id, role, granted=granted)
            else:
                if (role in target.roles) == granted:
                    raise account_statements.RoleDecisionError(account_statements.ROLE_REQUEST_CONFLICT)
                cursor.execute(
                    self._sql(
                        "INSERT INTO account_role_requests (request_id, requester_id, target_id, role, action, state, created_at) "
                        "VALUES (?, ?, ?, ?, ?, 'pending', ?)"
                    ),
                    (
                        request_id,
                        receipt.actor,
                        target.account_id,
                        role.value,
                        "grant" if granted else "revoke",
                        receipt.created_at.isoformat(),
                    ),
                )
                event = event.model_copy(
                    update={
                        "event_type": "infrahub_sync.account.role_requested",
                        "outcome": "pending",
                        "details": EventDetails(reason_detail={"request_id": request_id}),
                    }
                )
            self._insert_event(cursor, event)
            return receipt

    def review_role_request(
        self, receipt: MutationReceipt, *, approve: bool, credential_id: str | None = None
    ) -> AccountRoleRequest:
        """Revalidate all parties, record the terminal decision and update rights exactly once.

        An approval rechecks the requester, the target and the role the target holds. A decline
        changes no right, so it only needs an independent administrator: a request whose requester
        lost Account Manager, whose target is disabled or deleted, or that no longer applies can
        still be declined instead of staying pending.
        """
        with self._transaction() as cursor:
            before = account_statements.read_role_request(cursor, self._sql, receipt.resource_id)
            subjects, custodians = account_statements.lock_access_participants(
                cursor, self._sql, before.target_id, before.requester_id, receipt.actor
            )
            request = account_statements.read_role_request(cursor, self._sql, before.request_id)
            account_statements.AccountAuthority(receipt.actor, credential_id).recheck(cursor, self._sql)
            account_statements.require_manager(subjects, receipt.actor, administrator=True)
            if receipt.actor in (request.target_id, request.requester_id):
                raise account_statements.RoleDecisionError(account_statements.ROLE_CHANGE_FORBIDDEN)
            granted = request.action == "grant"
            target = None
            if approve:
                account_statements.require_manager(subjects, request.requester_id)
                target = account_statements.require_target(subjects, request.target_id)
                if granted:
                    account_statements.require_custody(target, subjects, custodians, role=request.role)
            state = "approved" if approve else "declined"
            decision = request.model_copy(
                update={"state": state, "decider_id": receipt.actor, "decided_at": receipt.created_at}
            )
            result = request if request.state != "pending" else decision
            receipt = receipt.model_copy(update={"response_body": result.model_dump(mode="json")})
            self._record_role_receipt(cursor, receipt)
            if request.state != "pending":
                if request.state != state:
                    raise account_statements.RoleDecisionError(account_statements.ROLE_REQUEST_CONFLICT)
                return request
            if target is not None:
                if (request.role in target.roles) == granted:
                    raise account_statements.RoleDecisionError(account_statements.ROLE_REQUEST_CONFLICT)
                account_statements.set_account_role(cursor, self._sql, request.target_id, request.role, granted=granted)
            cursor.execute(
                self._sql(
                    "UPDATE account_role_requests SET state = ?, decider_id = ?, decided_at = ? WHERE request_id = ?"
                ),
                (state, receipt.actor, receipt.created_at.isoformat(), request.request_id),
            )
            self._insert_event(
                cursor,
                AuditEvent(
                    event_id=f"a-{uuid4().hex}",
                    run_id=None,
                    actor=receipt.actor,
                    outcome=state,
                    reason=None,
                    operation=f"{receipt.operation}-{request.action}-{request.role.value}",
                    event_type="infrahub_sync.account.role_decided",
                    created_at=receipt.created_at,
                    related=tuple(
                        RelatedResource(kind="account", id=i)
                        for i in sorted({receipt.actor, request.requester_id, request.target_id})
                    ),
                    details=EventDetails(reason_detail={"request_id": request.request_id}),
                ),
            )
            return decision

    def list_role_requests(self, actor: str, *, after: str, limit: int) -> tuple[AccountRoleRequest, ...]:
        """Read a cursor page scoped to the current manager.

        A read: the web interface polls it, so it takes no account row lock and no write
        transaction, which on SQLite would wait for every other writer.
        """
        with self._reading() as cursor:
            account = account_statements.read_account(cursor, self._sql, actor)
            manager = account_statements.require_manager({} if account is None else {actor: account}, actor)
            return account_statements.list_role_requests(
                cursor, self._sql, None if manager.administrator else actor, after, limit
            )

    def set_account_role(self, account_id: str, role: Role, *, granted: bool) -> bool:
        """Change one assignment in the account row's transaction. Return whether it changed."""
        with self._transaction() as cursor:
            subjects, custodians = account_statements.lock_access_participants(cursor, self._sql, account_id)
            if granted and (target := subjects.get(account_id)) is not None:
                account_statements.require_custody(target, subjects, custodians, role=role)
            return account_statements.set_account_role(cursor, self._sql, account_id, role, granted=granted)

    def set_account_level(
        self,
        account_id: str,
        *,
        administrator: bool,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        credential_id: str | None = None,
    ) -> bool:
        """Set whether the account is an administrator, and write ``event`` in the same transaction.

        Return whether an account changed; the event is written only then.
        """
        with self._transaction() as cursor:
            subjects, custodians = account_statements.lock_access_participants(
                cursor, self._sql, account_id, *((event.actor,) if event else ())
            )
            if event:
                account_statements.AccountAuthority(event.actor, credential_id).recheck(cursor, self._sql)
                account_statements.require_manager(subjects, event.actor, administrator=True)
            if administrator and (target := subjects.get(account_id)) is not None:
                account_statements.require_custody(target, subjects, custodians, promotion=True)
            changed = account_statements.set_account_level(
                cursor, self._sql, account_id, administrator=administrator, now=_now(now)
            )
            if changed and event is not None:
                self._insert_event(cursor, event)
            return changed

    def set_account_password_hash(self, account_id: str, *, password_hash: str, now: datetime | None = None) -> bool:
        """Replace the password hash of the account. Return whether an account changed."""
        with self._transaction() as cursor:
            return account_statements.set_account_password_hash(
                cursor, self._sql, account_id, password_hash=password_hash, now=_now(now)
            )

    def replace_account_password(
        self,
        account_id: str,
        *,
        password_hash: str,
        event: AuditEvent,
        keep_session_id: str | None = None,
        clear_sign_in_name: str | None = None,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
        handoff: bool = False,
        checked: Account | None = None,
    ) -> bool:
        """Store a new password hash, end the sessions and write the event, in one transaction.

        Every session of the account ends, except ``keep_session_id`` when it is given. The failed
        sign-ins counted for ``clear_sign_in_name`` are deleted. Return whether an account
        changed; nothing is written when no account that is not deleted has the identifier.
        """
        with self._transaction() as cursor:
            if managed_by:
                manager = account_statements.require_management(
                    cursor, self._sql, account_id, managed_by, administrator=handoff
                )
                if handoff:
                    if managed_by.actor == account_id:
                        raise account_statements.RoleDecisionError(account_statements.ROLE_CHANGE_FORBIDDEN)
                    cursor.execute(self._sql("DELETE FROM account_custody WHERE account_id = ?"), (account_id,))
                    cursor.execute(
                        self._sql("DELETE FROM account_prior_custodians WHERE account_id = ?"), (account_id,)
                    )
                    account_statements.delete_tokens(cursor, self._sql, account_id)
                elif not manager.administrator:
                    account_statements.record_custody(cursor, self._sql, account_id, managed_by.actor)
                    account_statements.delete_tokens(cursor, self._sql, account_id)
            if checked is not None:
                if handoff:
                    latest = account_statements.read_account(cursor, self._sql, account_id)
                    if latest is None or latest.password_hash != checked.password_hash:
                        raise account_statements.RoleDecisionError(account_statements.HANDOFF_STALE)
                else:
                    account_statements.lock_active_account(cursor, self._sql, account_id, signed_in=checked)
            if not account_statements.set_account_password_hash(
                cursor, self._sql, account_id, password_hash=password_hash, now=_now(now)
            ):
                return False
            if keep_session_id is None:
                account_statements.delete_sessions(cursor, self._sql, account_id)
            else:
                account_statements.delete_other_sessions(cursor, self._sql, account_id, keep_session_id)
            if clear_sign_in_name is not None:
                account_statements.clear_sign_in_attempts(cursor, self._sql, clear_sign_in_name)
            self._insert_event(cursor, event)
            return True

    def disable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool:
        """Disable the account, delete its tokens and its sessions, and write ``event``, in one transaction.

        Return whether an account changed; the event is written only then.
        """
        with self._transaction() as cursor:
            if managed_by:
                account_statements.require_management(cursor, self._sql, account_id, managed_by)
            changed = account_statements.disable_account(cursor, self._sql, account_id, now=_now(now))
            if changed and event is not None:
                self._insert_event(cursor, event)
            return changed

    def enable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool:
        """Enable the account and write ``event``, in one transaction. Return whether an account changed."""
        with self._transaction() as cursor:
            if managed_by:
                account_statements.require_management(cursor, self._sql, account_id, managed_by)
            changed = account_statements.enable_account(cursor, self._sql, account_id, now=_now(now))
            if changed and event is not None:
                self._insert_event(cursor, event)
            return changed

    def delete_account(
        self,
        account_id: str,
        *,
        event: AuditEvent,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> Account | None:
        """Delete the account and write the event of the deletion, in one transaction.

        Return the account as it was before the deletion, or nothing when no account that is not
        deleted has the identifier; the event is then not written. A failure of the event rolls
        the deletion back.
        """
        with self._transaction() as cursor:
            if managed_by:
                account_statements.require_management(cursor, self._sql, account_id, managed_by)
            deleted = account_statements.delete_account(cursor, self._sql, account_id, now=_now(now))
            if deleted is not None:
                self._insert_event(cursor, event)
            return deleted

    def create_account_token(
        self,
        account_id: str,
        *,
        name: str,
        digest: str,
        expires_at: datetime | None = None,
        environment_managed: bool = False,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        issuing_credential: str | None = None,
    ) -> AccountToken:
        """Create an API token row from the digest of its value, and write ``event``, in one transaction.

        The row of the account is locked first, so a disable or a deletion of the account that
        runs at the same time either is seen here or deletes the new token.

        Raises:
            AccountNotActiveError: the account is missing, disabled or deleted; nothing is written.
            AccountTokenNameTakenError: the account already has a token with this name.
            DuplicateCredentialError: the store already holds this digest.
        """
        try:
            with self._transaction() as cursor:
                account_statements.lock_active_account(cursor, self._sql, account_id)
                if issuing_credential is not None:
                    account_statements.require_current_credential(cursor, self._sql, account_id, issuing_credential)
                token = account_statements.create_token(
                    cursor,
                    self._sql,
                    account_id,
                    name=name,
                    digest=digest,
                    expires_at=expires_at,
                    environment_managed=environment_managed,
                    now=_now(now),
                )
                if event is not None:
                    self._insert_event(cursor, event)
                return token
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # DB-API drivers do not share an integrity-error base class;
            # inspect only documented SQLite/PostgreSQL uniqueness markers.
            if not _is_unique_violation(exc):
                raise
        # Raised outside the handler, so the driver's error, which can quote the digest, is
        # neither the cause nor the context of the exception that leaves the store.
        with self._reading() as cursor:
            name_taken = account_statements.token_name_exists(cursor, self._sql, account_id, name)
        if name_taken:
            msg = f"The account already has an API token named {name!r}"
            raise AccountTokenNameTakenError(msg)
        raise DuplicateCredentialError(_DUPLICATE_CREDENTIAL_MESSAGE)

    def list_account_tokens(self, account_id: str) -> tuple[AccountToken, ...]:
        """Return the API tokens of the account, oldest first."""
        with self._reading() as cursor:
            return account_statements.list_tokens(cursor, self._sql, account_id)

    def delete_account_token(
        self,
        account_id: str,
        token_id: str,
        *,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
    ) -> bool:
        """Delete one API token of the account and write ``event``, in one transaction.

        Return whether a token was deleted; the event is written only then.
        """
        with self._transaction() as cursor:
            if managed_by:
                account_statements.require_management(cursor, self._sql, account_id, managed_by)
            deleted = account_statements.delete_token(cursor, self._sql, account_id, token_id)
            if deleted and event is not None:
                self._insert_event(cursor, event)
            return deleted

    def delete_account_tokens(self, account_id: str) -> int:
        """Delete every API token of the account. Return the number deleted."""
        with self._transaction() as cursor:
            return account_statements.delete_tokens(cursor, self._sql, account_id)

    def create_account_session(
        self,
        account_id: str,
        *,
        digest: str,
        now: datetime | None = None,
        signed_in: Account | None = None,
        event: AuditEvent | None = None,
    ) -> AccountSession:
        """Create a session row from the digest of its session token, and write ``event``, in one transaction.

        The row of the account is locked first, so a disable, a deletion or a password change of
        the account that runs at the same time either is seen here or deletes the new session.
        ``signed_in`` is the account as the sign-in read it before it checked the password: the
        session is created only when the password hash and its time of change are still the same.
        The failed sign-ins counted for its name are deleted in the same transaction.

        Raises:
            AccountNotActiveError: the account is missing, disabled or deleted, or its password
                changed after ``signed_in`` was read; nothing is written.
            DuplicateCredentialError: the store already holds this digest.
        """
        try:
            with self._transaction() as cursor:
                account = account_statements.lock_active_account(cursor, self._sql, account_id, signed_in=signed_in)
                if signed_in is not None and account.name is not None:
                    account_statements.clear_sign_in_attempts(cursor, self._sql, account.name)
                session = account_statements.create_session(cursor, self._sql, account_id, digest=digest, now=_now(now))
                if event is not None:
                    self._insert_event(cursor, event)
                return session
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # DB-API drivers do not share an integrity-error base class;
            # inspect only documented SQLite/PostgreSQL uniqueness markers.
            if not _is_unique_violation(exc):
                raise
        # Raised outside the handler: see ``create_account_token``.
        raise DuplicateCredentialError(_DUPLICATE_CREDENTIAL_MESSAGE)

    def list_account_sessions(self, account_id: str) -> tuple[AccountSession, ...]:
        """Return the sessions of the account, oldest first."""
        with self._reading() as cursor:
            return account_statements.list_sessions(cursor, self._sql, account_id)

    def delete_account_session(self, session_id: str, *, event: AuditEvent | None = None) -> bool:
        """Delete one session and write ``event``, in one transaction.

        Return whether a session was deleted; the event is written only then.
        """
        with self._transaction() as cursor:
            deleted = account_statements.delete_session(cursor, self._sql, session_id)
            if deleted and event is not None:
                self._insert_event(cursor, event)
            return deleted

    def delete_account_sessions(self, account_id: str) -> int:
        """Delete every session of the account. Return the number deleted."""
        with self._transaction() as cursor:
            return account_statements.delete_sessions(cursor, self._sql, account_id)

    def resolve_digest(self, digest: str, *, now: datetime | None = None) -> ResolvedCredential | None:
        """Read the token or the session of a digest with its account, and record the use.

        One connection and one transaction. See ``accounts.resolve_digest``.
        """
        with self._transaction() as cursor:
            return account_statements.resolve_digest(cursor, self._sql, digest, now=_now(now))

    def apply_environment_account(
        self,
        *,
        name: str,
        password_hash_for: Callable[[str | None], str | None],
        token_name: str,
        token_digest: str | None,
        now: datetime | None = None,
        administrator: bool = True,
        claim_existing: bool = True,
    ) -> Account:
        """Make the account that the environment defines match the environment, in one transaction.

        Two callers that start together are serialized: PostgreSQL takes the lock of schema
        initialization for the transaction, and SQLite takes its write lock before the first read.
        See ``accounts.apply_environment_account``.

        Raises:
            DuplicateCredentialError: another token of the store already holds this digest.
            EnvironmentAccountConflictError: ``claim_existing`` is false and an account with the
                name exists that the environment does not manage. Nothing was written.
        """
        try:
            with self._transaction() as cursor:
                if self._dialect == "postgresql":
                    cursor.execute(_POSTGRESQL_SCHEMA_INITIALIZATION_LOCK)
                else:
                    cursor.execute(_SQLITE_BEGIN_IMMEDIATE)
                return account_statements.apply_environment_account(
                    cursor,
                    self._sql,
                    name=name,
                    password_hash_for=password_hash_for,
                    token_name=token_name,
                    token_digest=token_digest,
                    now=_now(now),
                    administrator=administrator,
                    claim_existing=claim_existing,
                )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # DB-API drivers do not share an integrity-error base class;
            # inspect only documented SQLite/PostgreSQL uniqueness markers.
            if not _is_unique_violation(exc):
                raise
        # Raised outside the handler: see ``create_account_token``. The lock leaves one cause: a
        # token of another account already has the digest.
        raise DuplicateCredentialError(_DUPLICATE_CREDENTIAL_MESSAGE)

    def read_sign_in_attempt(self, name: str) -> SignInAttempt | None:
        """Return the failed sign-ins counted for this name, in any letter case, or nothing."""
        with self._reading() as cursor:
            return account_statements.read_sign_in_attempt(cursor, self._sql, name)

    def record_sign_in_failure(
        self, name: str, *, now: datetime | None = None, bound: int = SIGN_IN_ATTEMPTS_BOUND
    ) -> SignInAttempt:
        """Count one failed sign-in for this name, in one transaction.

        Two callers that fail at the same moment are serialized, so no count is lost and no
        caller receives the error of a duplicate row: PostgreSQL takes a lock for the
        transaction, and SQLite takes its write lock before the first read. See
        ``accounts.record_sign_in_failure``.
        """
        with self._transaction() as cursor:
            if self._dialect == "postgresql":
                cursor.execute(_POSTGRESQL_SIGN_IN_ATTEMPTS_LOCK)
            else:
                cursor.execute(_SQLITE_BEGIN_IMMEDIATE)
            return account_statements.record_sign_in_failure(cursor, self._sql, name, now=_now(now), bound=bound)

    def clear_sign_in_attempts(
        self, name: str, *, event: AuditEvent | None = None, managed_target: tuple[str, AccountAuthority] | None = None
    ) -> bool:
        """Delete the failed sign-ins counted for this name and write ``event``, in one transaction.

        Return whether a row was deleted. The event is written either way.
        """
        with self._transaction() as cursor:
            if managed_target:
                account_statements.require_management(cursor, self._sql, *managed_target)
            cleared = account_statements.clear_sign_in_attempts(cursor, self._sql, name)
            if event is not None:
                self._insert_event(cursor, event)
            return cleared

    def create_stored_credential(
        self,
        *,
        name: str,
        description: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential:
        """Create a credential and its revision 1, and the event ``event_for`` builds, in one transaction.

        ``encrypt`` is called with the new identifier and revision 1 inside the transaction.

        Raises:
            StoredCredentialInvalidError: the name, the description or the set of fields breaks a rule.
            CredentialNameTakenError: a credential already has this name.
            CredentialIdentifierAllocationError: every generated identifier was already in use.
        """
        created_at = _now(now)
        for _attempt in range(_CREDENTIAL_IDENTIFIER_ATTEMPTS):
            try:
                with self._transaction() as cursor:
                    credential = credential_statements.create_credential(
                        cursor,
                        self._sql,
                        name=name,
                        description=description,
                        fields=fields,
                        encrypt=encrypt,
                        actor=actor,
                        now=created_at,
                    )
                    if event_for is not None:
                        self._insert_event(cursor, event_for(credential))
                    return credential
            except Exception as exc:  # pylint: disable=broad-exception-caught
                # DB-API drivers do not share an integrity-error base class;
                # inspect only documented SQLite/PostgreSQL uniqueness markers.
                if not _is_unique_violation(exc):
                    raise
            # The refused transaction is over. A new read tells a taken name from an identifier
            # that is in use; only the second is worth another attempt. The driver's error is
            # not chained: it can quote the refused row.
            if self.lookup_stored_credential(name) is not None:
                msg = f"The credential name {name!r} is already taken"
                raise credential_statements.CredentialNameTakenError(msg)
        msg = "Could not choose an unused credential identifier"
        raise credential_statements.CredentialIdentifierAllocationError(msg)

    def lookup_stored_credential(self, name: str) -> StoredCredential | None:
        """Return the credential with this name, or ``None``."""
        with self._reading() as cursor:
            return credential_statements.read_credential_by_name(cursor, self._sql, name)

    def list_stored_credentials(self, *, offset: int = 0, limit: int = DEFAULT_LIMIT) -> StoredCredentialPage:
        """Return one page of credentials sorted by name, in byte order."""
        with self._reading() as cursor:
            return credential_statements.list_credentials(
                cursor, self._sql, dialect=self._dialect, offset=offset, limit=limit
            )

    def change_stored_credential_value(
        self,
        *,
        name: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential:
        """Write the next revision of a credential with the whole new set of fields, in one transaction.

        ``encrypt`` is called with the identifier and the next revision once the row is locked.

        Raises:
            StoredCredentialInvalidError: the set of fields breaks a rule.
            StoredCredentialNotFoundError: no credential has this name.
        """
        with self._transaction() as cursor:
            credential = credential_statements.change_value(
                cursor, self._sql, name=name, fields=fields, encrypt=encrypt, actor=actor, now=_now(now)
            )
            if event_for is not None:
                self._insert_event(cursor, event_for(credential))
            return credential

    def set_stored_credential_description(
        self,
        *,
        name: str,
        description: str,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
    ) -> StoredCredential:
        """Replace the description of a credential; its revision stays.

        Raises:
            StoredCredentialInvalidError: the description is too long.
            StoredCredentialNotFoundError: no credential has this name.
        """
        with self._transaction() as cursor:
            credential = credential_statements.set_description(
                cursor, self._sql, name=name, description=description, actor=actor, now=_now(now)
            )
            if event_for is not None:
                self._insert_event(cursor, event_for(credential))
            return credential

    def delete_stored_credential(
        self, *, name: str, event_for: Callable[[StoredCredential], AuditEvent] | None = None
    ) -> StoredCredential:
        """Delete a credential that nothing current names, with its revisions and the event, in one transaction.

        The transaction locks the credential row first, as a registration that names the
        credential does, and as a schedule does that is created or changed to pin a version that
        names it, so the two cannot both pass their check (research R8, critique E4).

        Returns:
            The credential as it was before the deletion.

        Raises:
            StoredCredentialNotFoundError: no credential has this name.
            CredentialInUseError: the latest version of a configuration, or a schedule that is
                not deleted, names the credential. Nothing was removed and no event was written.
        """
        with self._transaction() as cursor:
            credential = credential_statements.delete_credential(cursor, self._sql, name)
            if event_for is not None:
                self._insert_event(cursor, event_for(credential))
            return credential

    def lookup_stored_credential_revision(self, credential_id: str, revision: int) -> StoredCredentialRevision | None:
        """Return one revision of a credential, with its key identifier, nonce and ciphertext."""
        with self._reading() as cursor:
            return credential_statements.read_revision(cursor, self._sql, credential_id, revision)

    def record_version_credentials(
        self, config_id: str, registry_version: int, credentials: Mapping[CredentialBlock, str]
    ) -> None:
        """Record the credential name each block of a version names, in a transaction of its own.

        Registration calls ``stored_credentials.write_version_credentials`` with its own cursor
        instead, so the rows are written with the version.
        """
        with self._transaction() as cursor:
            credential_statements.write_version_credentials(
                cursor, self._sql, config_id=config_id, registry_version=registry_version, credentials=credentials
            )

    def version_credentials(self, config_id: str, registry_version: int) -> dict[CredentialBlock, str]:
        """Return the credential name each block of a version names."""
        with self._reading() as cursor:
            return credential_statements.read_version_credentials(
                cursor, self._sql, config_id=config_id, registry_version=registry_version
            )

    def authorize_credential_release(
        self,
        claim: ReleaseClaim,
        *,
        uses: Sequence[CredentialUse] = (),
        event: AuditEvent | None = None,
    ) -> bool:
        """Lock the claim and commit its optional release event only while the proof is valid."""
        with self._transaction() as cursor:
            if claim.flow_run_id is None:
                if event is not None:
                    cursor.execute(
                        self._sql("UPDATE adapter_build_jobs SET state = state WHERE build_job_id = ?"),
                        (claim.resource_id,),
                    )
                statement = (
                    "SELECT j.deadline_at FROM adapter_build_jobs j JOIN build_release_claims c "
                    "ON c.build_job_id = j.build_job_id WHERE j.build_job_id = ? AND j.worker_identity = ? "
                    "AND j.state = 'building' AND c.verifier = ?"
                )
                params = (claim.resource_id, claim.worker_id, claim.digest)
            else:
                if event is not None:
                    cursor.execute(
                        self._sql(
                            "UPDATE prefect_executions SET purpose = purpose WHERE run_id = ? AND flow_run_id = ?"
                        ),
                        (claim.resource_id, claim.flow_run_id),
                    )
                statement = (
                    "SELECT NULL FROM prefect_executions e JOIN execution_release_claims c "
                    "ON c.run_id = e.run_id AND c.flow_run_id = e.flow_run_id WHERE e.run_id = ? AND e.flow_run_id = ? "
                    "AND e.claiming_worker_id = ? AND e.claimed_at IS NOT NULL AND e.terminal_at IS NULL "
                    "AND e.cancellation_requested_at IS NULL AND c.verifier = ?"
                )
                params = (claim.resource_id, claim.flow_run_id, claim.worker_id, claim.digest)
            cursor.execute(self._sql(statement), params)
            row = cursor.fetchone()
            if row is None:
                return False
            if row[0] is not None and datetime.fromisoformat(row[0]) <= self._build_time(cursor):
                return False
            if event is not None:
                credential_statements.record_credential_uses(cursor, self._sql, uses)
                self._insert_event(cursor, event)
            return True

    def record_credential_uses(self, uses: Sequence[CredentialUse], *, event: AuditEvent | None = None) -> None:
        """Record the revisions a stage execution received, and ``event``, in one transaction."""
        with self._transaction() as cursor:
            credential_statements.record_credential_uses(cursor, self._sql, uses)
            if event is not None:
                self._insert_event(cursor, event)

    def credential_uses(self, run_id: str) -> tuple[CredentialUse, ...]:
        """Return the credentials every stage execution of a run received."""
        with self._reading() as cursor:
            return credential_statements.read_credential_uses(cursor, self._sql, run_id)

    def register_adapter_version(
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterVersionChange:
        """Record an adapter version and the event ``event_for`` builds, in one transaction.

        ``event_for`` is called only when the row was written: a registration that finds the
        same checksum registered already writes no event.

        Raises:
            AdapterVersionExistsError: the key is recorded with another checksum. Nothing was
                written; the caller records the refusal.
        """
        with self._transaction() as cursor:
            # The lock that an install, an activation and a registration of a configuration take
            # first (`_require_active_adapter`).
            self._lock_adapter_name(cursor, new.adapter_name)
            change = adapter_statements.register_adapter_version(cursor, self._sql, new, actor=actor, now=_now(now))
            if event_for is not None and change.changed:
                self._insert_event(cursor, event_for(change))
            return change

    def remove_adapter_version(
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterVersionChange:
        """Move an adapter version that is not active to ``removed`` and write the event, in one transaction.

        The transaction locks the adapter name, then the row of its active version, then the row
        of the version, as an activation does (FR-042). No history entry changes (FR-044).

        Raises:
            AdapterVersionNotFoundError: no row exists for the key.
            AdapterVersionActiveError: the version is the active version. Nothing was written.
        """
        with self._transaction() as cursor:
            self._lock_adapter_name(cursor, adapter_name)
            active = install_statements.lock_active_version(cursor, self._sql, adapter_name)
            change = install_statements.remove_kept_version(
                cursor,
                self._sql,
                adapter_name,
                adapter_version,
                actor=actor,
                now=_now(now),
                active_version=None if active is None else active.adapter_version,
            )
            if event_for is not None and change.changed:
                self._insert_event(cursor, event_for(change))
            return change

    def install_adapter_version(  # pylint: disable=too-many-arguments,too-many-locals
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        reason: str,
        source: InstallSource,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction:
        """Install one adapter version and make it active, in one transaction (FR-051 to FR-055, FR-057).

        1. Lock the adapter name, then the row of its active version, then the row of the version.
        2. Refuse another checksum for the name and the version.
        3. Validate the configurations whose source names the adapter (``_validate_configurations``).
        4. Unless ``check``, and unless the version is active already: record the row of the version
           (new, restored or unchanged), the validations that pass, the history entry with its
           warning, the active version and the event; then the automatic removal (FR-058).

        With ``check``, or for the version that is active already, nothing is written.

        Raises:
            AdapterVersionExistsError: the name and the version are recorded with another checksum.
        """
        at = _now(now)
        with self._transaction() as cursor:
            self._lock_adapter_name(cursor, new.adapter_name)
            active = install_statements.lock_active_version(cursor, self._sql, new.adapter_name)
            previous = None if active is None else active.adapter_version
            existing = adapter_statements.lock_adapter_version(cursor, self._sql, new.adapter_name, new.adapter_version)
            if existing is not None and existing.sha256 != new.sha256:
                raise AdapterVersionExistsError(existing)
            is_active = existing is not None and existing.state == "registered" and previous == existing.adapter_version
            if check or is_active:
                validated, _passes, invalid = self._validate_configurations(
                    cursor,
                    new.adapter_name,
                    AdapterVersionRef(name=new.adapter_name, version=new.adapter_version),
                    adapter_statements.declaration_of_document(new.declaration),
                    declarations,
                    secrets,
                )
                return install_statements.AdapterAction(
                    adapter_name=new.adapter_name,
                    adapter_version=new.adapter_version,
                    sha256=new.sha256,
                    action="install",
                    outcome="unchanged",
                    previous_version=previous,
                    check=check,
                    history_id=None,
                    source=source,
                    version=existing,
                    validated=validated,
                    configurations_not_valid=invalid,
                )
            change = adapter_statements.register_adapter_version(cursor, self._sql, new, actor=actor, now=at)
            return self._make_active(
                cursor,
                change.version,
                _ActivationRequest(
                    action="install",
                    outcome=_install_outcome(change),
                    actor=actor,
                    reason=reason,
                    source=source,
                    declarations=declarations,
                    secrets=secrets,
                    now=at,
                    event_for=event_for,
                    expired_event_for=expired_event_for,
                ),
                active,
            )

    def check_adapter_declaration(  # pylint: disable=too-many-arguments
        self,
        adapter_name: str,
        adapter_version: str,
        declaration: AdapterDeclaration,
        *,
        source: InstallSource,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
    ) -> AdapterAction:
        """Validate the configurations with a declaration only, as the check of a source does (FR-055).

        No file exists, so no checksum is compared and nothing is written: the result is the
        warning that an install of a version with this declaration would answer.
        """
        with self._reading() as cursor:
            active = install_statements.read_active_version(cursor, self._sql, adapter_name)
            existing = adapter_statements.read_adapter_version(cursor, self._sql, adapter_name, adapter_version)
            validated, _passes, invalid = self._validate_configurations(
                cursor,
                adapter_name,
                AdapterVersionRef(name=adapter_name, version=adapter_version),
                declaration,
                declarations,
                secrets,
            )
        return install_statements.AdapterAction(
            adapter_name=adapter_name,
            adapter_version=adapter_version,
            sha256=None,
            action="install",
            outcome="unchanged",
            previous_version=None if active is None else active.adapter_version,
            check=True,
            history_id=None,
            source=source,
            version=existing,
            validated=validated,
            configurations_not_valid=invalid,
        )

    def activate_adapter_version(  # pylint: disable=too-many-arguments
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        reason: str,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction:
        """Make a kept version active, in one transaction (FR-056), as an install does but with no file.

        The history entry copies the source of the entry that first installed the version. With
        ``check``, nothing is written.

        Raises:
            AdapterVersionNotFoundError: no row exists for the name and the version.
            AdapterVersionNotKeptError: the version is removed.
            AdapterVersionActiveError: the version is active already.
        """
        at = _now(now)
        with self._transaction() as cursor:
            self._lock_adapter_name(cursor, adapter_name)
            active = install_statements.lock_active_version(cursor, self._sql, adapter_name)
            version = adapter_statements.lock_adapter_version(cursor, self._sql, adapter_name, adapter_version)
            if version is None:
                raise AdapterVersionNotFoundError(adapter_name, adapter_version)
            if version.state != "registered":
                raise AdapterVersionNotKeptError(version)
            if active is not None and active.adapter_version == version.adapter_version:
                raise AdapterVersionActiveError(version)
            source = install_statements.first_source_of(cursor, self._sql, version)
            request = _ActivationRequest(
                action="activate",
                outcome="unchanged",
                actor=actor,
                reason=reason,
                source=source,
                declarations=declarations,
                secrets=secrets,
                now=at,
                event_for=event_for,
                expired_event_for=expired_event_for,
            )
            if not check:
                return self._make_active(cursor, version, request, active)
            validated, _passes, invalid = self._validate_configurations(
                cursor,
                adapter_name,
                AdapterVersionRef(name=version.adapter_name, version=version.adapter_version),
                adapter_statements.declaration_of(version),
                declarations,
                secrets,
            )
            return install_statements.AdapterAction(
                adapter_name=version.adapter_name,
                adapter_version=version.adapter_version,
                sha256=version.sha256,
                action="activate",
                outcome="unchanged",
                previous_version=None if active is None else active.adapter_version,
                check=True,
                history_id=None,
                source=source,
                version=version,
                validated=validated,
                configurations_not_valid=invalid,
            )

    def start_adapter_version(  # pylint: disable=too-many-arguments
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        cannot_run: Callable[[AdapterVersion], bool],
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction | None:
        """Apply the start rule to one adapter version of the image, in one transaction (FR-032, decision E).

        1. Lock the adapter name, then the row of its active version, then the row of the version.
        2. A row in the state ``removed`` is left as it is: a start never adds a version again.
        3. The version becomes active, with the history action ``start``, when the adapter has no
           active version, or when ``cannot_run`` is true for its active version. A version with no
           row is recorded first; a ``registered`` row with the same checksum is activated as it is.
           The start validates and warns as an install does (``_make_active``).
        4. Otherwise a version with no row is recorded as a kept version that is not active.

        After a new row, the versions that FR-058 no longer keeps are moved to ``removed``, each
        with the event of ``expired_event_for``. Returns ``None`` when nothing was written.

        Raises:
            AdapterVersionExistsError: the name and the version are recorded with another checksum.
        """
        at = _now(now)
        with self._transaction() as cursor:
            self._lock_adapter_name(cursor, new.adapter_name)
            active = install_statements.lock_active_version(cursor, self._sql, new.adapter_name)
            existing = adapter_statements.lock_adapter_version(cursor, self._sql, new.adapter_name, new.adapter_version)
            if existing is not None and existing.sha256 != new.sha256:
                raise AdapterVersionExistsError(existing)
            if existing is not None and existing.state != "registered":
                return None
            reason = self._start_reason(cursor, active, cannot_run)
            if existing is not None and (
                reason is None or (active is not None and active.adapter_version == existing.adapter_version)
            ):
                return None
            if reason is not None:
                version = existing
                outcome: Literal["registered", "restored", "unchanged"] = "unchanged"
                if version is None:
                    change = adapter_statements.register_adapter_version(cursor, self._sql, new, actor=actor, now=at)
                    version, outcome = change.version, _install_outcome(change)
                request = _ActivationRequest(
                    action="start",
                    outcome=outcome,
                    actor=actor,
                    reason=reason,
                    source=install_statements.InstallSource(kind="image"),
                    declarations=declarations,
                    secrets=secrets,
                    now=at,
                    event_for=event_for,
                    expired_event_for=expired_event_for,
                )
                return self._make_active(cursor, version, request, active)
            assert active is not None  # A start with no active version always activates.
            change = adapter_statements.register_adapter_version(cursor, self._sql, new, actor=actor, now=at)
            expired = install_statements.expire_versions(
                cursor, self._sql, new.adapter_name, active.adapter_version, now=at
            )
            if expired_event_for is not None:
                for removed in expired:
                    self._insert_event(cursor, expired_event_for(removed))
            return install_statements.AdapterAction(
                adapter_name=new.adapter_name,
                adapter_version=new.adapter_version,
                sha256=new.sha256,
                action="start",
                outcome=_install_outcome(change),
                previous_version=active.adapter_version,
                check=False,
                history_id=None,
                source=install_statements.InstallSource(kind="image"),
                version=change.version,
                expired=expired,
            )

    def _start_reason(
        self, cursor: _Cursor, active: ActiveVersion | None, cannot_run: Callable[[AdapterVersion], bool]
    ) -> str | None:
        """Return the reason for which a start activates a version of the image, or ``None`` (FR-032)."""
        if active is None:
            return install_statements.START_REASON_NO_ACTIVE_VERSION
        row = adapter_statements.read_adapter_version(cursor, self._sql, active.adapter_name, active.adapter_version)
        if row is None or cannot_run(row):
            return install_statements.START_REASON_ACTIVE_CANNOT_RUN
        return None

    def _make_active(
        self,
        cursor: _Cursor,
        version: AdapterVersion,
        request: _ActivationRequest,
        active: ActiveVersion | None,
    ) -> AdapterAction:
        """Validate, record and make ``version`` active, in the caller's transaction, which holds the locks.

        Writes the validations that pass (FR-052), the history entry and its warning (FR-053,
        FR-057), the active version, the event of ``request``, and then moves each version that
        FR-058 no longer keeps to ``removed`` with its event. The caller deletes their objects.
        """
        target = AdapterVersionRef(name=version.adapter_name, version=version.adapter_version)
        validated, passes, invalid = self._validate_configurations(
            cursor,
            version.adapter_name,
            target,
            adapter_statements.declaration_of(version),
            request.declarations,
            request.secrets,
        )
        adapter = ValidatedAdapter(version.adapter_name, version.adapter_version)
        for config_id, registry_version in passes:
            adapter_statements.record_validation(
                cursor,
                self._sql,
                config_id=config_id,
                registry_version=registry_version,
                adapter=adapter,
                now=request.now,
            )
        history_id = f"h-{uuid4().hex}"
        previous = None if active is None else active.adapter_version
        install_statements.insert_history(
            cursor,
            self._sql,
            history_id=history_id,
            version=version,
            action=request.action,
            previous_version=previous,
            actor=request.actor,
            reason=request.reason,
            source=request.source,
            invalid=invalid,
            now=request.now,
        )
        install_statements.set_active_version(
            cursor,
            self._sql,
            current=active,
            adapter_name=version.adapter_name,
            adapter_version=version.adapter_version,
            history_id=history_id,
            now=request.now,
        )
        expired = install_statements.expire_versions(
            cursor, self._sql, version.adapter_name, version.adapter_version, now=request.now
        )
        result = install_statements.AdapterAction(
            adapter_name=version.adapter_name,
            adapter_version=version.adapter_version,
            sha256=version.sha256,
            action=request.action,
            outcome=request.outcome,
            previous_version=previous,
            check=False,
            history_id=history_id,
            source=request.source,
            version=version,
            validated=validated,
            configurations_not_valid=invalid,
            expired=expired,
        )
        if request.event_for is not None:
            self._insert_event(cursor, request.event_for(result))
        if request.expired_event_for is not None:
            for change in expired:
                self._insert_event(cursor, request.expired_event_for(change))
        return result

    def _validate_configurations(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        cursor: _Cursor,
        adapter_name: str,
        target: AdapterVersionRef,
        declaration: AdapterDeclaration,
        declarations: DeclarationSource,
        secrets: Sequence[str],
    ) -> tuple[int, tuple[tuple[str, int], ...], tuple[InvalidConfiguration, ...]]:
        """Validate the configuration versions that an install or an activation covers (FR-052), writing nothing.

        The configurations whose latest version has a source that names the adapter, in the order
        of their registration. For each, the latest version and each version that a schedule that
        is not deleted names. A pair that has a validation row with ``target`` is valid and is not
        validated again.

        Returns the number of those configurations, the pairs that were validated now with no
        error finding (the rows to record), and the warning: each configuration with a version
        that has an error finding.
        """
        selected: list[tuple[str, str | None, tuple[install_statements.ValidatedVersion, ...]]] = []
        for config_id, name in install_statements.read_configurations(cursor, self._sql):
            versions = install_statements.read_validated_versions(cursor, self._sql, config_id)
            if (
                versions
                and self._stored_source_name_at(cursor, config_id, versions[0].registry_version) == adapter_name
            ):
                selected.append((config_id, name, versions))
        pending: list[tuple[str, int]] = []
        for config_id, _name, versions in selected:
            recorded = adapter_statements.read_validations(cursor, self._sql, config_id)
            pending.extend(
                (config_id, version.registry_version)
                for version in versions
                if target not in recorded.get(version.registry_version, ())
            )
        findings = self._findings_of_stored_versions(cursor, pending, declaration, declarations, secrets)

        def has_error(pair: tuple[str, int]) -> bool:
            return any(finding.severity == "error" for finding in findings.get(pair, ()))

        invalid: list[InvalidConfiguration] = []
        for config_id, name, versions in selected:
            bad = tuple(
                install_statements.InvalidVersion(
                    registry_version=version.registry_version,
                    latest=version.latest,
                    schedules=version.schedules,
                    findings=findings[config_id, version.registry_version],
                )
                for version in versions
                if has_error((config_id, version.registry_version))
            )
            if bad:
                invalid.append(InvalidConfiguration(config_id=config_id, name=name, versions=bad))
        passes = tuple(pair for pair in pending if not has_error(pair))
        return len(selected), passes, tuple(invalid)

    def _findings_of_stored_versions(
        self,
        cursor: _Cursor,
        pairs: Sequence[tuple[str, int]],
        declaration: AdapterDeclaration,
        declarations: DeclarationSource,
        secrets: Sequence[str],
    ) -> dict[tuple[str, int], tuple[ValidationFinding, ...]]:
        """Validate stored versions of several configurations with one declaration, and return their findings.

        The stored credentials that all the versions name are locked once, together, in sorted
        order, so this transaction and a registration cannot wait for each other. Nothing is
        written. A stored version that this Sync cannot read as a package gives one error finding.
        """
        packages: dict[tuple[str, int], ConfigurationPackage] = {}
        found: dict[tuple[str, int], tuple[ValidationFinding, ...]] = {}
        for pair in pairs:
            cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION), pair)
            content = _configuration_version_from_row(_required_row(cursor.fetchone())).declared_content
            try:
                packages[pair] = parse_stored_configuration_package(content).package
            except RemovedCredentialFormatError:
                found[pair] = (
                    _unreadable_version_finding(
                        CREDENTIAL_FORMAT_REMOVED_REASON, STORED_VERSION_FORMAT_REMOVED_MESSAGE
                    ),
                )
            except ConfigurationPackageParseError:
                found[pair] = (
                    _unreadable_version_finding(_CONFIGURATION_VERSION_INVALID, _CONFIGURATION_VERSION_INVALID_MESSAGE),
                )
        named = {name for package in packages.values() for name in named_credentials(package).values()}
        held: dict[str, tuple[str, ...] | None] = {}
        if named:
            held = credential_statements.lock_and_read_fields(cursor, self._sql, tuple(named))
        for pair, package in packages.items():
            validation = validate_for_adapter(
                package, declaration, declarations=declarations, stored_fields=held.get, secrets=secrets
            )
            found[pair] = tuple(validation.findings)
        return found

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        """Return the active version of an adapter, or ``None`` when it has none."""
        with self._reading() as cursor:
            return install_statements.read_active_version(cursor, self._sql, adapter_name)

    def read_adapter_history(
        self, adapter_name: str, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> HistoryPage:
        """Return one page of the history of an adapter, newest first."""
        with self._reading() as cursor:
            return install_statements.read_history(cursor, self._sql, adapter_name, after=after, limit=limit)

    def read_adapter_history_entry(self, adapter_name: str, history_id: str) -> HistoryEntry | None:
        """Return one history entry of an adapter, or ``None``."""
        with self._reading() as cursor:
            return install_statements.read_history_entry(cursor, self._sql, adapter_name, history_id)

    def read_adapter_history_findings(self, history_id: str) -> tuple[HistoryFinding, ...]:
        """Return the warning of one history entry."""
        with self._reading() as cursor:
            return install_statements.read_history_findings(cursor, self._sql, history_id)

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return the row of one adapter version in any state, or ``None``."""
        with self._reading() as cursor:
            return adapter_statements.read_adapter_version(cursor, self._sql, adapter_name, adapter_version)

    def list_adapter_versions(
        self,
        *,
        adapter_name: str | None = None,
        include_removed: bool = False,
        after: tuple[str, str] | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> AdapterVersionPage:
        """Return one page of adapter versions, by adapter name and then by the text of the version."""
        with self._reading() as cursor:
            return adapter_statements.list_adapter_versions(
                cursor,
                self._sql,
                dialect=self._dialect,
                limit=limit,
                adapter_name=adapter_name,
                include_removed=include_removed,
                after=after,
            )

    def newest_supported_version(self, adapter_name: str, sync_version: str) -> AdapterVersion | None:
        """Return the newest registered version of an adapter that supports a Sync version, or ``None``."""
        with self._reading() as cursor:
            return adapter_statements.newest_supported_version(cursor, self._sql, adapter_name, sync_version)

    def has_registered_adapter_version(self, adapter_name: str) -> bool:
        """Return whether an adapter has a version in the state ``registered``."""
        with self._reading() as cursor:
            return adapter_statements.has_registered_version(cursor, self._sql, adapter_name)

    def _latest_source_names(self, cursor: _Cursor) -> dict[str, str]:
        """Return, for each configuration, the adapter that the source of its latest version names.

        A configuration with no version, or whose latest version names nothing that can be read,
        is left out.
        """
        names: dict[str, str] = {}
        for config_id, _name in install_statements.read_configurations(cursor, self._sql):
            cursor.execute(self._sql(_SELECT_LATEST_REGISTRY_VERSION), (config_id,))
            row = cursor.fetchone()
            if row is None or row[0] is None:
                continue
            name = self._stored_source_name_at(cursor, config_id, int(row[0]))
            if name is not None:
                names[config_id] = name
        return names

    def _adapter_overview(self, cursor: _Cursor, name: str, configurations: int) -> AdapterOverview:
        versions = tuple(
            version
            for text in install_statements.read_version_texts(cursor, self._sql, name)
            if (version := adapter_statements.read_adapter_version(cursor, self._sql, name, text)) is not None
        )
        active = install_statements.read_active_version(cursor, self._sql, name)
        entry = (
            None
            if active is None
            else install_statements.read_history_entry(cursor, self._sql, name, active.history_id)
        )
        return install_statements.AdapterOverview(
            name=name,
            versions=tuple(sorted(versions, key=lambda version: Version(version.adapter_version))),
            active=active,
            active_entry=entry,
            configurations=configurations,
        )

    def list_adapter_overviews(
        self, *, name: str | None = None, after: str | None = None, limit: int = DEFAULT_LIMIT
    ) -> AdapterOverviewPage:
        """Return one page of the adapters that have a version, by name, each with its versions and active version."""
        with self._reading() as cursor:
            names, has_more = install_statements.read_adapter_names(
                cursor, self._sql, dialect=self._dialect, limit=limit, name=name, after=after
            )
            counts: dict[str, int] = {}
            for adapter_name in self._latest_source_names(cursor).values():
                counts[adapter_name] = counts.get(adapter_name, 0) + 1
            items = tuple(self._adapter_overview(cursor, item, counts.get(item, 0)) for item in names)
        return install_statements.AdapterOverviewPage(items=items, has_more=has_more)

    def read_not_valid_configurations(self, adapter_name: str) -> tuple[NotValidConfiguration, ...]:
        """Return the configuration versions that the history entry of the active version listed as not valid.

        Each one that was validated with the active version since then is left out. Sorted by
        configuration and then by version, the highest first. Empty when the adapter has no active
        version.
        """
        with self._reading() as cursor:
            active = install_statements.read_active_version(cursor, self._sql, adapter_name)
            if active is None:
                return ()
            return self._not_valid_configurations(cursor, active)

    def _not_valid_configurations(self, cursor: _Cursor, active: ActiveVersion) -> tuple[NotValidConfiguration, ...]:
        """Return what :meth:`read_not_valid_configurations` returns, in the caller's read transaction."""
        names = dict(install_statements.read_configurations(cursor, self._sql))
        found: list[NotValidConfiguration] = []
        for item in install_statements.read_history_findings(cursor, self._sql, active.history_id):
            recorded = adapter_statements.read_validations(cursor, self._sql, item.config_id, item.registry_version)
            if _active_ref(active) in recorded.get(item.registry_version, ()):
                continue
            found.append(
                install_statements.NotValidConfiguration(
                    config_id=item.config_id, name=names.get(item.config_id), registry_version=item.registry_version
                )
            )
        return tuple(found)

    def _configurations_still_not_valid(self, cursor: _Cursor, active: ActiveVersion) -> frozenset[str]:
        """Return the configurations that a run of the active version would refuse for a listed version.

        A configuration counts while a version that the history entry of the active version listed,
        with no validation with it since then, is still its latest version or a version that a
        schedule that is not deleted names. A fixed configuration version registered since then
        ends the count of its configuration.
        """
        found: set[str] = set()
        for item in self._not_valid_configurations(cursor, active):
            if item.config_id in found:
                continue
            runs = {
                version.registry_version
                for version in install_statements.read_validated_versions(cursor, self._sql, item.config_id)
            }
            if item.registry_version in runs:
                found.add(item.config_id)
        return frozenset(found)

    def adapter_health_summary(self) -> AdapterHealthSummary:
        """Return the facts of FR-034 for every adapter that has an active version.

        One read transaction, with no lock. Each configuration counts for the adapter that the
        source of its latest version names (spec 031, FR-022). The Infrahub adapter never has an
        active version, so it is never in the summary.
        """
        counts: dict[str, int] = {}
        with self._reading() as cursor:
            for name in self._latest_source_names(cursor).values():
                counts[name] = counts.get(name, 0) + 1
            adapters: list[health_statements.ActiveAdapterHealth] = []
            for active in install_statements.read_active_versions(cursor, self._sql):
                versions = tuple(
                    version
                    for text in install_statements.read_version_texts(cursor, self._sql, active.adapter_name)
                    if (
                        version := adapter_statements.read_adapter_version(cursor, self._sql, active.adapter_name, text)
                    )
                    is not None
                )
                row = next((version for version in versions if version.adapter_version == active.adapter_version), None)
                if row is None:
                    continue
                adapters.append(
                    health_statements.ActiveAdapterHealth(
                        active=row,
                        versions=versions,
                        configurations=counts.get(active.adapter_name, 0),
                        not_valid_configurations=self._configurations_still_not_valid(cursor, active),
                    )
                )
        return health_statements.AdapterHealthSummary(adapters=tuple(adapters))

    def _stored_source_name_at(self, cursor: _Cursor, config_id: str, registry_version: int) -> str | None:
        """Return the adapter name that the source of a stored version states, or ``None``.

        The stored content is read as it is, without the rules of a package, so a version in a
        format that this Sync no longer reads still names its adapter.
        """
        cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION), (config_id, registry_version))
        row = cursor.fetchone()
        content: Any = None if row is None else _configuration_version_from_row(row).declared_content
        for key in ("configuration", "source", "name"):
            content = content.get(key) if isinstance(content, Mapping) else None
        return content if isinstance(content, str) else None

    def validate_version_for_adapter(
        self,
        config_id: str,
        registry_version: int,
        *,
        declarations: DeclarationSource,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        expected: AdapterVersionRef | None = None,
    ) -> AdapterValidation | None:
        """Validate a configuration version with the active version of its adapter, and record a pass.

        The adapter is the one that the source of the stored version names. A pair that is
        recorded already is not validated again, and the result then has no finding; that read
        takes no lock. Otherwise one transaction locks the active version, validates the stored
        version with its declaration, and inserts the validation row when there is no error
        finding (spec 031, FR-026a, FR-026b). A version with an error finding writes nothing.

        ``declarations`` gives the declaration of the destination adapter. Returns ``None`` when
        the source names the Infrahub adapter, or an adapter with no active version: there is
        nothing to validate with.

        ``expected`` is the adapter version that the caller is about to load. When another
        version is active under the lock, nothing is validated or written.

        Raises:
            LookupError: the configuration version does not exist.
            ConfigurationPackageParseError: the stored content is not a package.
            ConfigurationAdapterChangedError: ``expected`` is not the active version.
        """
        if expected is not None:
            with self._reading() as cursor:
                active = install_statements.read_active_version(cursor, self._sql, expected.name)
                recorded = adapter_statements.read_validations(cursor, self._sql, config_id, registry_version)
            if (
                active is not None
                and _active_ref(active) == expected
                and expected in recorded.get(registry_version, ())
            ):
                return AdapterValidation(findings=())
        with self._transaction() as cursor:
            current = self._lock_active_of_stored_version(cursor, config_id, registry_version)
            if expected is not None and (current is None or _active_ref(current) != expected):
                raise ConfigurationAdapterChangedError(config_id)
            if current is None:
                return None
            recorded = adapter_statements.read_validations(cursor, self._sql, config_id, registry_version)
            if _active_ref(current) in recorded.get(registry_version, ()):
                return AdapterValidation(findings=())
            return self._validate_stored_version(
                cursor, config_id, registry_version, current, declarations, secrets=secrets, now=_now(now)
            )

    def _validate_stored_version(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cursor: _Cursor,
        config_id: str,
        registry_version: int,
        adapter: ActiveVersion,
        declarations: DeclarationSource,
        *,
        secrets: Sequence[str],
        now: datetime,
    ) -> AdapterValidation:
        """Validate one stored version with the active version of its adapter, in the caller's transaction.

        The caller holds the lock of the active version. The validation row is inserted when the
        result has no error finding.
        """
        cursor.execute(self._sql(_SELECT_CONFIGURATION_VERSION), (config_id, registry_version))
        row = cursor.fetchone()
        if row is None:
            msg = f"configuration {config_id!r} has no registered version {registry_version}"
            raise LookupError(msg)
        package = parse_stored_configuration_package(_configuration_version_from_row(row).declared_content).package
        used = adapter_statements.read_adapter_version(cursor, self._sql, adapter.adapter_name, adapter.adapter_version)
        declaration = None if used is None else adapter_statements.declaration_of(used)
        validation = self._validated_package(cursor, package, declaration, declarations, secrets)
        if validation.valid:
            adapter_statements.record_validation(
                cursor,
                self._sql,
                config_id=config_id,
                registry_version=registry_version,
                adapter=ValidatedAdapter(adapter.adapter_name, adapter.adapter_version),
                now=now,
            )
        return validation

    def record_run_adapter_use(
        self, run_id: str, *, adapter_name: str, adapter_version: str, sha256_hex: str, now: datetime | None = None
    ) -> RunAdapterUse:
        """Record the adapter version that a run loaded for its source, and return the row of the run."""
        with self._transaction() as cursor:
            return run_adapter_statements.record_run_adapter_use(
                cursor,
                self._sql,
                run_id=run_id,
                adapter_name=adapter_name,
                adapter_version=adapter_version,
                sha256=sha256_hex,
                now=_now(now),
            )

    def read_run_adapter_use(self, run_id: str) -> RunAdapterUse | None:
        """Return the adapter version that a run loaded for its source, or ``None``."""
        with self._reading() as cursor:
            return run_adapter_statements.read_run_adapter_use(cursor, self._sql, run_id)

    def run_adapter_uses(self, run_ids: Sequence[str]) -> dict[str, RunAdapterUse]:
        """Return, for each run of ``run_ids`` that loaded a source adapter, what it loaded."""
        found: dict[str, RunAdapterUse] = {}
        unique = tuple(dict.fromkeys(run_ids))
        with self._reading() as cursor:
            for start in range(0, len(unique), _EVENT_RESOURCE_BATCH):
                batch = unique[start : start + _EVENT_RESOURCE_BATCH]
                found.update(run_adapter_statements.read_run_adapter_uses(cursor, self._sql, batch))
        return found

    def create_build_job(self, new: NewBuildJob, *, now: datetime | None = None) -> BuildJob:
        """Record a new build job in the state ``waiting``."""
        with self._transaction() as cursor:
            return build_statements.create_build_job(cursor, self._sql, new, now=_now(now))

    def read_build_job(self, build_job_id: str) -> BuildJob | None:
        """Return the build job, or ``None``."""
        with self._reading() as cursor:
            return build_statements.read_build_job(cursor, self._sql, build_job_id)

    def take_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        claim_verifier: str,
        time_limit_seconds: float | None = None,
        now: datetime | None = None,
    ) -> BuildJob:
        """Move a ``waiting`` job to ``building`` for one worker."""
        with self._transaction() as cursor:
            return build_statements.take_build_job(
                cursor,
                self._sql,
                build_job_id,
                worker_identity=worker_identity,
                claim_verifier=claim_verifier,
                now=self._build_time(cursor) if now is None else now,
                time_limit_seconds=time_limit_seconds,
            )

    def record_build_source(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        git_commit: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
    ) -> BuildJob:
        """Record the commit, and the name and version of the declaration, that the worker read."""
        with self._transaction() as cursor:
            return build_statements.record_build_source(
                cursor,
                self._sql,
                build_job_id,
                worker_identity=worker_identity,
                git_commit=git_commit,
                adapter_name=adapter_name,
                adapter_version=adapter_version,
            )

    def renew_build_deadline(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        time_limit_seconds: float,
    ) -> BuildJob:
        """Set the deadline of a ``building`` job to now plus the time limit, as it enters its install step."""
        with self._transaction() as cursor:
            return build_statements.renew_build_deadline(
                cursor,
                self._sql,
                build_job_id,
                worker_identity=worker_identity,
                clock=lambda: self._build_time(cursor),
                time_limit_seconds=time_limit_seconds,
            )

    def end_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        state: Literal["built", "failed"],
        cause: str | None = None,
        sha256_hex: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
        history_id: str | None = None,
        install_result: Mapping[str, Any] | None = None,
        cause_library: str | None = None,
        cause_library_version: str | None = None,
        cause_address: str | None = None,
        now: datetime | None = None,
    ) -> BuildJob:
        """End a ``building`` job that this worker took, as ``built`` or ``failed``."""
        with self._transaction() as cursor:
            return build_statements.end_build_job(
                cursor,
                self._sql,
                build_job_id,
                worker_identity=worker_identity,
                state=state,
                now=_now(now),
                cause=cause,
                sha256=sha256_hex,
                adapter_name=adapter_name,
                adapter_version=adapter_version,
                history_id=history_id,
                install_result=install_result,
                cause_library=cause_library,
                cause_library_version=cause_library_version,
                cause_address=cause_address,
            )

    def record_build_install(self, build_job_id: str, *, history_id: str) -> BuildJob:
        """Record the history entry of the install that followed a ``built`` job."""
        with self._transaction() as cursor:
            return build_statements.record_build_install(cursor, self._sql, build_job_id, history_id=history_id)

    def end_lost_build_jobs(
        self, *, live_workers: Collection[str] | None, grace_seconds: float, now: datetime | None = None
    ) -> tuple[BuildJob, ...]:
        """End each ``building`` job whose worker is not live, with ``adapter-build-worker-lost``."""
        with self._transaction() as cursor:
            return build_statements.end_lost_build_jobs(
                cursor,
                self._sql,
                live_workers=live_workers,
                now=self._build_time(cursor) if now is None else now,
                grace_seconds=grace_seconds,
            )

    def end_waiting_build_job(self, build_job_id: str, *, now: datetime | None = None) -> BuildJob:
        """End one ``waiting`` job with ``adapter-build-not-taken``."""
        with self._transaction() as cursor:
            return build_statements.end_waiting_build_job(cursor, self._sql, build_job_id, now=_now(now))

    def end_waiting_build_jobs(self, *, limit_seconds: float, now: datetime | None = None) -> tuple[BuildJob, ...]:
        """End each ``waiting`` job that no worker took within ``limit_seconds``."""
        with self._transaction() as cursor:
            return build_statements.end_waiting_build_jobs(
                cursor, self._sql, now=_now(now), limit_seconds=limit_seconds
            )

    def read_adapter_source(self, name: str) -> AdapterSource | None:
        """Return the adapter source with this name, or ``None`` (spec 031, FR-072)."""
        with self._reading() as cursor:
            return source_statements.read_adapter_source(cursor, self._sql, name)

    def list_adapter_sources(self) -> tuple[AdapterSource, ...]:
        """Return every adapter source, by name in byte order."""
        with self._reading() as cursor:
            return source_statements.list_adapter_sources(cursor, self._sql, dialect=self._dialect)

    def create_adapter_source(
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
    ) -> AdapterSource:
        """Create an adapter source, and write the event that ``event_for`` builds, in one transaction."""
        try:
            with self._transaction() as cursor:
                source = source_statements.create_adapter_source(
                    cursor, self._sql, name=name, address=address, token=token, actor=actor, now=_now(now)
                )
                if event_for is not None:
                    self._insert_event(cursor, event_for(source))
                return source
        except source_statements.AdapterSourceExistsError:
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # A creation of the same name at the same moment. The driver's error is not chained:
            # it can quote the refused row.
            if not _is_unique_violation(exc):
                raise
        raise source_statements.AdapterSourceExistsError(name)

    def set_adapter_source_token(
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
    ) -> AdapterSource:
        """Replace or remove the token of an adapter source, and write the event, in one transaction."""
        with self._transaction() as cursor:
            source = source_statements.set_adapter_source_token(
                cursor, self._sql, name=name, address=address, token=token, actor=actor, now=_now(now)
            )
            if event_for is not None:
                self._insert_event(cursor, event_for(source))
            return source

    def delete_adapter_source(
        self, *, name: str, event_for: Callable[[AdapterSource], AuditEvent] | None = None
    ) -> AdapterSource:
        """Delete an adapter source that no build job in progress names, with the event, in one transaction."""
        with self._transaction() as cursor:
            source = source_statements.delete_adapter_source(cursor, self._sql, name)
            if event_for is not None:
                self._insert_event(cursor, event_for(source))
            return source

    def create_adapter_source_build_job(
        self, name: str, job_for: Callable[[AdapterSource], NewBuildJob], *, now: datetime | None = None
    ) -> BuildJob:
        """Lock the adapter source, then record the job that ``job_for`` builds from it, in one transaction."""
        with self._transaction() as cursor:
            source = source_statements.lock_adapter_source(cursor, self._sql, name)
            if source is None:
                raise source_statements.AdapterSourceNotFoundError(name)
            return build_statements.create_build_job(cursor, self._sql, job_for(source), now=_now(now))

    def record_results(self, run_id: str, results: Mapping[str, Any]) -> None:
        with self._transaction() as cursor:
            cursor.execute(
                self._sql("UPDATE product_runs SET results = ? WHERE run_id = ?"),
                (_json(results), run_id),
            )
            _require_run_results_recorded(cursor, run_id)

    def _insert_reference(self, cursor: _Cursor, reference: ArtifactReference, *, published: bool) -> None:
        cursor.execute(
            self._sql(_INSERT_ARTIFACT_REFERENCE),
            (
                reference.run_id,
                reference.artifact_id,
                reference.kind,
                reference.media_type,
                reference.digest,
                reference.size,
                reference.object_key,
                reference.manifest_key,
                reference.created_at.isoformat(),
                _iso(reference.expires_at),
                int(published),
                reference.visibility,
            ),
        )

    def finish(
        self,
        run_id: str,
        *,
        phase: str,
        outcome: str,
        finished_at: datetime,
        summary: Mapping[str, Any],
        results: Mapping[str, Any],
    ) -> None:
        with self._transaction() as cursor:
            cursor.execute(
                self._sql(
                    "UPDATE product_runs SET phase = ?, outcome = ?, finished_at = ?, summary = ?, results = ? "
                    "WHERE run_id = ?"
                ),
                (phase, outcome, _utc_iso(finished_at), _json(summary), _json(results), run_id),
            )
            _require_run_finished(cursor, run_id)


class SQLiteRunStore(_RelationalRunStore):
    """SQLite relational provider rooted at an explicit cache location."""

    def __init__(self, database: Path) -> None:
        database.parent.mkdir(parents=True, exist_ok=True)

        def connect() -> DBAPIConnection:
            connection = sqlite3.connect(database)
            connection.execute("PRAGMA foreign_keys = ON")
            connection.create_function(
                _SQLITE_EXECUTION_TIMESTAMP_FUNCTION,
                1,
                _execution_timestamp_microseconds,
                deterministic=True,
            )
            return cast("DBAPIConnection", connection)

        super().__init__(connect, placeholder="?", dialect="sqlite")


class PostgreSQLRunStore(_RelationalRunStore):
    """PostgreSQL DB-API provider; the caller supplies its connection factory."""

    def __init__(self, connect: Callable[[], DBAPIConnection]) -> None:
        super().__init__(
            connect,
            placeholder="%s",
            dialect="postgresql",
            initialization_retry_codes=_POSTGRESQL_SCHEMA_INITIALIZATION_RETRY_CODES,
        )


class _ArtifactStore(Protocol):
    def publish(self, reference: ArtifactReference, data: bytes) -> None: ...

    def lookup(self, reference: ArtifactReference) -> LookupResult[bytes]: ...

    def read_bounded(self, reference: ArtifactReference, *, limit: int) -> LookupResult[bytes]:
        """Return the object only if it is at most `limit` bytes.

        The stored size is checked from provider metadata first, so an oversized object
        is refused without transferring it; the transfer is then itself bounded, because
        metadata is part of the same store the object came from.
        """

    def put_object_if_absent(self, key: str, data: bytes) -> None:
        """Write one object that belongs to no run, unless the key holds an object already.

        An object already present is left as it is and counts as success.
        """

    def object_size(self, key: str) -> int | None:
        """Return the stored size of one object, or ``None`` when the key holds none."""

    def read_object_bounded(self, key: str, *, limit: int) -> bytes | None:
        """Return at most ``limit + 1`` bytes of one object, or ``None`` when the key holds none."""

    def delete_object(self, key: str) -> None:
        """Delete one object; a key that holds none is not an error."""


class FileArtifactStore:
    """Filesystem artifact provider using an atomic directory rename as commit."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        root = self.root.resolve()
        path = self.root.joinpath(*key.split("/")).resolve()
        if not path.is_relative_to(root):
            msg = f"artifact key escapes its configured root: {key!r}"
            raise ValueError(msg)
        return path

    def _publication_checkpoint(self) -> None:
        """Private fault-injection seam after data and before manifest publication."""

    def publish(self, reference: ArtifactReference, data: bytes) -> None:
        _validate_file_artifact_layout(reference)
        final_dir = self._path(reference.manifest_key).parent
        if final_dir.exists():
            manifest = final_dir / "manifest.json"
            if manifest.exists():
                msg = f"Artifact {reference.artifact_id!r} is already published"
                raise DuplicateArtifactError(msg)
            existing_data = final_dir / "data"
            if not existing_data.is_file() or not _matches_reference(reference, existing_data.read_bytes()):
                msg = f"Artifact {reference.artifact_id!r} has an incomplete publication with different data"
                raise DuplicateArtifactError(msg)
            self._publication_checkpoint()
            temporary = Path(mkdtemp(prefix=".manifest-repair-", dir=final_dir))
            try:
                staged_manifest = temporary / "manifest.json"
                _write_fsynced(staged_manifest, _manifest_bytes(reference))
                _fsync_directory(temporary)
                staged_manifest.replace(manifest)
                temporary.rmdir()
                _fsync_directory(final_dir)
                _fsync_directory(final_dir.parent)
            except BaseException:
                with suppress(BaseException):
                    _remove_private_publication(temporary)
                raise
            return
        final_dir.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(mkdtemp(prefix=f".{reference.artifact_id}-", dir=final_dir.parent))
        try:
            data_path = temporary / "data"
            _write_fsynced(data_path, data)
            self._publication_checkpoint()
            _write_fsynced(temporary / "manifest.json", _manifest_bytes(reference))
            _fsync_directory(temporary)
            temporary.replace(final_dir)
            _fsync_directory(final_dir.parent)
        except BaseException:
            with suppress(BaseException):
                _remove_private_publication(temporary)
            raise

    def lookup(self, reference: ArtifactReference) -> LookupResult[bytes]:
        if _expired(reference):
            return LookupResult(value=None, reason="artifact-expired")
        try:
            manifest = self._path(reference.manifest_key).read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            return LookupResult(value=None, reason="manifest-unavailable")
        try:
            data = self._path(reference.object_key).read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            return LookupResult(value=None, reason="data-unavailable")
        return _validate_publication(reference, manifest, data)

    def read_bounded(self, reference: ArtifactReference, *, limit: int) -> LookupResult[bytes]:
        if _expired(reference):
            return LookupResult(value=None, reason="artifact-expired")
        try:
            manifest = self._path(reference.manifest_key).read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            return LookupResult(value=None, reason="manifest-unavailable")
        path = self._path(reference.object_key)
        try:
            if path.stat().st_size > limit:
                return LookupResult(value=None, reason="artifact-too-large")
            with path.open("rb") as handle:
                data = handle.read(limit + 1)
        except (FileNotFoundError, NotADirectoryError):
            return LookupResult(value=None, reason="data-unavailable")
        if len(data) > limit:
            return LookupResult(value=None, reason="artifact-too-large")
        return _validate_publication(reference, manifest, data)

    def put_object_if_absent(self, key: str, data: bytes) -> None:
        """Write one object with an atomic rename, unless the path holds a file already."""
        path = self._path(key)
        if path.is_file():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(mkdtemp(prefix=".object-", dir=path.parent))
        try:
            staged = temporary / "data"
            _write_fsynced(staged, data)
            # A write of the same key at the same time holds the same bytes: the caller puts
            # the checksum of the bytes in the key.
            staged.replace(path)
            _fsync_directory(path.parent)
        finally:
            with suppress(OSError):
                _remove_private_publication(temporary)

    def object_size(self, key: str) -> int | None:
        """Return the size of the file at the key, or ``None`` when there is none."""
        try:
            return self._path(key).stat().st_size
        except (FileNotFoundError, NotADirectoryError):
            return None

    def read_object_bounded(self, key: str, *, limit: int) -> bytes | None:
        """Return at most ``limit + 1`` bytes of the file at the key, or ``None`` when there is none."""
        try:
            with self._path(key).open("rb") as handle:
                return handle.read(limit + 1)
        except (FileNotFoundError, NotADirectoryError):
            return None

    def delete_object(self, key: str) -> None:
        """Delete the file at the key; a missing file is not an error."""
        with suppress(FileNotFoundError, NotADirectoryError):
            self._path(key).unlink()


class S3Client(Protocol):
    """Minimal operations required from an S3-compatible object client."""

    def put(self, *, bucket: str, key: str, data: bytes, if_absent: bool = False) -> None:
        """Write one object.

        When ``if_absent`` is true, the write must be atomic and create-only.
        Implementations must raise :class:`DuplicateArtifactError` if the key
        already exists instead of replacing it.
        """

    def get(self, *, bucket: str, key: str) -> bytes | None: ...

    def head(self, *, bucket: str, key: str) -> int | None:
        """Return the stored object's length, or None when the key is absent."""

    def get_bounded(self, *, bucket: str, key: str, limit: int) -> bytes | None:
        """Return at most `limit + 1` bytes, so an overrun is visible without buffering it."""

    def copy(self, *, bucket: str, source: str, destination: str) -> None: ...

    def delete(self, *, bucket: str, key: str) -> None: ...


class S3ArtifactStore:
    """S3-compatible provider that commits publication with a manifest put."""

    def __init__(self, client: S3Client, *, bucket: str, prefix: str = "") -> None:
        self._client = client
        self._bucket = bucket
        self._prefix = prefix.strip("/")

    def _key(self, key: str) -> str:
        return f"{self._prefix}/{key}" if self._prefix else key

    def _publication_checkpoint(self) -> None:
        """Private fault-injection seam after data and before manifest publication."""

    def publish(self, reference: ArtifactReference, data: bytes) -> None:
        manifest_key = self._key(reference.manifest_key)
        if self._client.get(bucket=self._bucket, key=manifest_key) is not None:
            msg = f"Artifact {reference.artifact_id!r} is already published"
            raise DuplicateArtifactError(msg)
        object_key = self._key(reference.object_key)
        temporary_key = f"{object_key}.uncommitted"
        self._client.put(bucket=self._bucket, key=temporary_key, data=data)
        try:
            self._client.copy(bucket=self._bucket, source=temporary_key, destination=object_key)
            self._publication_checkpoint()
            self._client.put(
                bucket=self._bucket,
                key=manifest_key,
                data=_manifest_bytes(reference),
                if_absent=True,
            )
        except BaseException:
            with suppress(BaseException):
                self._client.delete(bucket=self._bucket, key=temporary_key)
            raise
        with suppress(BaseException):
            self._client.delete(bucket=self._bucket, key=temporary_key)

    def lookup(self, reference: ArtifactReference) -> LookupResult[bytes]:
        if _expired(reference):
            return LookupResult(value=None, reason="artifact-expired")
        manifest = self._client.get(bucket=self._bucket, key=self._key(reference.manifest_key))
        if manifest is None:
            return LookupResult(value=None, reason="manifest-unavailable")
        data = self._client.get(bucket=self._bucket, key=self._key(reference.object_key))
        if data is None:
            return LookupResult(value=None, reason="data-unavailable")
        return _validate_publication(reference, manifest, data)

    def read_bounded(self, reference: ArtifactReference, *, limit: int) -> LookupResult[bytes]:
        if _expired(reference):
            return LookupResult(value=None, reason="artifact-expired")
        manifest = self._client.get(bucket=self._bucket, key=self._key(reference.manifest_key))
        if manifest is None:
            return LookupResult(value=None, reason="manifest-unavailable")
        object_key = self._key(reference.object_key)
        stored = self._client.head(bucket=self._bucket, key=object_key)
        if stored is not None and stored > limit:
            return LookupResult(value=None, reason="artifact-too-large")
        # An absent object reports itself the same way through either call, so the
        # missing-metadata case needs no branch of its own.
        data = self._client.get_bounded(bucket=self._bucket, key=object_key, limit=limit)
        if data is None:
            return LookupResult(value=None, reason="data-unavailable")
        if len(data) > limit:
            return LookupResult(value=None, reason="artifact-too-large")
        return _validate_publication(reference, manifest, data)

    def put_object_if_absent(self, key: str, data: bytes) -> None:
        """Write one object with the create-only precondition; an object already present is kept."""
        with suppress(DuplicateArtifactError):
            self._client.put(bucket=self._bucket, key=self._key(key), data=data, if_absent=True)

    def object_size(self, key: str) -> int | None:
        """Return the stored length of the object, or ``None`` when the key holds none."""
        return self._client.head(bucket=self._bucket, key=self._key(key))

    def read_object_bounded(self, key: str, *, limit: int) -> bytes | None:
        """Return at most ``limit + 1`` bytes of the object, or ``None`` when the key holds none."""
        return self._client.get_bounded(bucket=self._bucket, key=self._key(key), limit=limit)

    def delete_object(self, key: str) -> None:
        """Delete the object; S3 answers a missing key as a success."""
        self._client.delete(bucket=self._bucket, key=self._key(key))


class ProductProjection:  # pylint: disable=too-many-public-methods
    """One product-record contract over interchangeable relational/object providers."""

    def __init__(self, records: _RunStore, artifacts: _ArtifactStore) -> None:
        self._records = records
        self._artifacts = artifacts

    def create_run(self, run: ProductRun, *, secrets: Sequence[str] = ()) -> None:
        """Create an unfinished run with metadata/links; reject completion fields/artifacts."""
        if run.finished_at is not None or run.outcome is not None or run.artifact_refs:
            msg = "a new product record must be unfinished and have no artifact references"
            raise ValueError(msg)
        _require_submitted_executions(run)
        self._records.create(_redacted_run(run, secrets))

    def lookup_run(self, run_id: str) -> LookupResult[ProductRun]:
        """Look up a product record by stable Sync run ID."""
        return self._records.lookup(run_id)

    def add_prefect_execution(
        self,
        run_id: str,
        link: PrefectExecutionLink,
        *,
        receipt_id: str,
        allocate_attempt: bool = False,
        secrets: Sequence[str] = (),
    ) -> PrefectExecutionLink:
        """Append the one execution `receipt_id` owns, allocating its ordinal atomically.

        `receipt_id` is the exact unresolved mutation receipt this submission reserved. It
        is the store's internal owner relation and appears in no public resource.
        """
        if link.submitted_at is None:
            msg = "new Prefect execution requires submitted_at"
            raise ValueError(msg)
        if not self._records.exists(run_id):
            msg = f"Cannot link a Prefect execution to unavailable Sync run ID {run_id!r}"
            raise RunNotFoundError(msg)
        sanitized = PrefectExecutionLink.model_validate(_redact_value(link.model_dump(mode="json"), secrets))
        return self._records.add_prefect_execution(
            run_id, sanitized, receipt_id=redact(receipt_id, secrets), allocate_attempt=allocate_attempt
        )

    def observe_prefect_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        state: str | None,
        secrets: Sequence[str] = (),
    ) -> None:
        """Update live detail for an existing link without creating a retry link."""
        self._records.observe_prefect_execution(
            redact(run_id, secrets),
            redact(flow_run_id, secrets),
            state=None if state is None else redact(state, secrets),
            observed_at=datetime.now(timezone.utc),
        )

    def last_write_actor(self, run_id: str) -> str | None:
        """Return the authorizer of the last claimed human write when its receipt proves the identity."""
        return self._records.last_write_actor(run_id)

    def writer_can_resume(self, run_id: str) -> bool:
        """Check the current rights of the account that authorized the interrupted write."""
        writer = self.last_write_actor(run_id)
        account = self.lookup_account(writer) if writer else None
        return account is not None and account.allows(Permission.APPLY)

    def claim_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        claimed_at: datetime | None = None,
        admission_ttl_seconds: int = 300,
        expected_stage: str | None = None,
        proof: SecretStr | None = None,
    ) -> bool:
        """Claim one pending execution; only a canonical Prefect worker UUID is accepted."""
        if not _is_canonical_uuid(worker_id):
            raise ValueError(_INVALID_SERVICE_WORKER_ID)
        effective_claimed_at = claimed_at if claimed_at is not None else datetime.now(timezone.utc)
        _require_execution_timestamp(effective_claimed_at)
        admission_deadline_at = effective_claimed_at - timedelta(seconds=admission_ttl_seconds)
        return self._records.claim_execution(
            run_id,
            flow_run_id,
            worker_id=worker_id,
            claimed_at=effective_claimed_at,
            admission_deadline_at=admission_deadline_at,
            expected_stage=expected_stage,
            claim_verifier=verifier(proof or new_claim_proof()),
        )

    def record_side_reads(self, run_id: str, flow_run_id: str, documents: Mapping[Side, Mapping[str, Any]]) -> bool:
        """Store read documents, keyed by side, on a non-terminal execution; return whether it changed.

        Each document holds a state, times, a read mode, node counts and an error class name,
        never an exception message (spec 013 data-model.md). An unknown side is refused.
        """
        return self._records.record_side_reads(run_id, flow_run_id, documents)

    def record_apply_progress(self, run_id: str, flow_run_id: str, document: ApplyProgress) -> ApplyProgressSave:
        """Store a write execution's progress marker on a non-terminal execution.

        Returns `saved`, `ended` when the execution is terminal, or `unknown` when the run has
        no such execution (`_RelationalRunStore.record_apply_progress`).

        The marker holds positions, an operation identifier and a time, never a value
        (spec 016 data-model.md "Execution progress marker").
        """
        return self._records.record_apply_progress(run_id, flow_run_id, document)

    def record_plan_step(self, run_id: str, flow_run_id: str, document: Mapping[str, Any]) -> bool:
        """Store the plan step document on a non-terminal execution; return whether it changed.

        The document names the parts of the plan step with their start and end times, and the
        part that runs; never an error message or a data value (spec 019 data-model.md).
        """
        return self._records.record_plan_step(run_id, flow_run_id, document)

    def mark_execution_stalled(self, run_id: str, flow_run_id: str, *, stalled_at: datetime | None = None) -> bool:
        """Set the first stall marker while leaving a pre-TTL execution claimable."""
        effective_stalled_at = stalled_at if stalled_at is not None else datetime.now(timezone.utc)
        _require_execution_timestamp(effective_stalled_at)
        return self._records.mark_execution_stalled(run_id, flow_run_id, stalled_at=effective_stalled_at)

    def abandon_execution(self, run_id: str, flow_run_id: str, *, terminal_at: datetime | None = None) -> bool:
        """CAS an unclaimed execution into the terminal abandoned verdict."""
        effective_terminal_at = terminal_at if terminal_at is not None else datetime.now(timezone.utc)
        _require_execution_timestamp(effective_terminal_at)
        return self._records.abandon_execution(run_id, flow_run_id, terminal_at=effective_terminal_at)

    def interrupt_execution(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_at: datetime | None = None,
        event: AuditEvent | None = None,
        secrets: Sequence[str] = (),
        automatic_resume: AutomaticResume | None = None,
        automatic_resume_event: AuditEvent | None = None,
    ) -> bool:
        """CAS a claimed execution into the terminal interrupted/ambiguous verdict, with its event.

        ``automatic_resume`` and its ``automatic_resume_event`` are inserted in the same
        transaction, only when the verdict is saved (spec 030, FR-013, FR-017).
        """
        effective_terminal_at = terminal_at if terminal_at is not None else datetime.now(timezone.utc)
        _require_execution_timestamp(effective_terminal_at)
        return self._records.interrupt_execution(
            run_id,
            flow_run_id,
            terminal_at=effective_terminal_at,
            event=_redacted_event(event, secrets),
            automatic_resume=automatic_resume,
            automatic_resume_event=_redacted_event(automatic_resume_event, secrets),
        )

    def automatic_resumes_of(self, run_id: str) -> tuple[AutomaticResume, ...]:
        """Return the automatic resume rows of one run, oldest first."""
        return self._records.automatic_resumes_of(run_id)

    def automatic_resume_counts(self, run_ids: Sequence[str]) -> dict[str, int]:
        """Return, for each run of ``run_ids`` that has any, the number of automatic resumes it received."""
        return self._records.automatic_resume_counts(run_ids)

    def open_automatic_resumes(self) -> tuple[AutomaticResume, ...]:
        """Return the automatic resume rows that are not ``ended``, oldest first."""
        return self._records.open_automatic_resumes()

    def move_automatic_resume(
        self,
        run_id: str,
        interrupted_flow_run_id: str,
        *,
        from_state: AutomaticResumeState,
        to_state: AutomaticResumeState,
        event: AuditEvent | None = None,
        **fields: object,
    ) -> bool:
        """Compare-and-set one automatic resume row from ``from_state`` to ``to_state`` with ``fields``.

        ``updated_at`` defaults to the current time. Returns ``False`` when the row is not in
        ``from_state``, because another process moved it first. ``event`` is written with the
        move, and only when the row moved.
        """
        fields.setdefault("updated_at", datetime.now(timezone.utc))
        return self._records.move_automatic_resume(
            run_id, interrupted_flow_run_id, from_state=from_state, to_state=to_state, event=event, **fields
        )

    def commit_claimed_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        worker_id: str,
        terminal_at: datetime,
        terminal_state: Literal["completed", "failed", "interrupted"],
        terminal_outcome: Literal["succeeded", "failed", "ambiguous"],
        writeback: ExecutionWriteback,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
    ) -> bool:
        """Atomically commit one claimed verdict, its business writeback, ``event`` and then ``events``.

        A live worker that may already have reached the destination commits
        `interrupted` / `ambiguous`; the same transaction records that the run requires
        reconciliation, so the verdict and its safety evidence cannot come apart.
        """
        if not _is_canonical_uuid(worker_id):
            raise ValueError(_INVALID_SERVICE_WORKER_ID)
        if (terminal_state, terminal_outcome) not in {
            ("completed", "succeeded"),
            ("failed", "failed"),
            ("interrupted", "ambiguous"),
        }:
            msg = "claimed execution terminal verdict is invalid"
            raise ValueError(msg)
        _require_execution_timestamp(terminal_at)
        if isinstance(writeback, ExecutionFinishWriteback):
            if terminal_state == "completed" and self._records.has_pending_artifacts(run_id):
                msg = f"Sync run ID {run_id!r} has an incomplete artifact publication"
                raise ArtifactUnavailableError(msg)
            run = self.lookup_run(run_id).value
            if run is None:
                msg = f"Sync run ID {run_id!r} is unavailable"
                raise RunNotFoundError(msg)
            for reference in run.artifact_refs:
                result = self._artifacts.lookup(reference)
                if not result.available:
                    msg = f"Artifact {reference.artifact_id!r} is unavailable: {result.reason}"
                    raise ArtifactUnavailableError(msg)
            sanitized: ExecutionWriteback = ExecutionFinishWriteback(
                phase=redact(writeback.phase, secrets),
                outcome=redact(writeback.outcome, secrets),
                finished_at=writeback.finished_at,
                summary=cast("dict[str, Any]", _redact_value(_normalize_mapping(writeback.summary), secrets)),
                results=cast("dict[str, Any]", _redact_value(_normalize_mapping(writeback.results), secrets)),
                baseline=_redacted_baseline(writeback.baseline, secrets),
                release_write_admission=writeback.release_write_admission,
            )
        else:
            sanitized = ExecutionMergeWriteback(
                results=cast("dict[str, Any]", _redact_value(_normalize_mapping(writeback.results), secrets))
            )
        return self._records.commit_claimed_execution(
            redact(run_id, secrets),
            redact(flow_run_id, secrets),
            worker_id=worker_id,
            terminal_at=terminal_at,
            terminal_state=terminal_state,
            terminal_outcome=terminal_outcome,
            writeback=sanitized,
            event=_redacted_event(event, secrets),
            events=tuple(_redact_event(item, secrets) for item in events),
        )

    def request_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        requested_at: datetime,
        recovery_deadline_at: datetime,
        recovery_seconds: float,
        expected_latest_position: int,
        receipt_id: str,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Persist cancellation intent before any remote cancellation request."""
        _require_execution_timestamp(requested_at)
        _require_execution_timestamp(recovery_deadline_at)
        if expected_latest_position < 0:
            raise ValueError(_CANCELLATION_POSITION_ERROR)
        return self._records.request_execution_cancellation(
            redact(run_id, secrets),
            redact(flow_run_id, secrets),
            requested_at=requested_at,
            recovery_deadline_at=recovery_deadline_at,
            recovery_seconds=recovery_seconds,
            expected_latest_position=expected_latest_position,
            receipt_id=redact(receipt_id, secrets),
        )

    def acknowledge_execution_cancellation(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        acknowledged_at: datetime,
        response_status: int,
        response_body: Mapping[str, Any],
        event: AuditEvent | None = None,
        refusal_events: Mapping[int, AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Commit acknowledgement, its replay response and its event together.

        ``refusal_events`` maps the status of a late or claimed-write refusal (409 or 503) to
        the event saved with it.
        """
        _require_execution_timestamp(acknowledged_at)
        sanitized = cast("Mapping[str, Any]", _redact_value(_normalize_mapping(response_body), secrets))
        return self._records.acknowledge_execution_cancellation(
            redact(run_id, secrets),
            redact(flow_run_id, secrets),
            acknowledged_at=acknowledged_at,
            response_status=response_status,
            response_body=sanitized,
            event=_redacted_event(event, secrets),
            refusal_events={
                status: _redact_event(refusal, secrets) for status, refusal in (refusal_events or {}).items()
            },
        )

    def cancel_execution(
        self,
        run_id: str,
        flow_run_id: str,
        *,
        terminal_at: datetime | None = None,
        event: AuditEvent | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Commit clean cancellation, and its event, only after durable acknowledgement and observation."""
        if terminal_at is not None:
            _require_execution_timestamp(terminal_at)
        return self._records.cancel_execution(
            run_id,
            flow_run_id,
            terminal_at=terminal_at if terminal_at is not None else datetime.now(timezone.utc),
            event=_redacted_event(event, secrets),
        )

    def expire_execution_cancellation(
        self, run_id: str, flow_run_id: str, *, terminal_at: datetime | None = None
    ) -> bool:
        """Expire bounded cancellation recovery at its inclusive durable deadline."""
        if terminal_at is not None:
            _require_execution_timestamp(terminal_at)
        return self._records.expire_execution_cancellation(
            run_id,
            flow_run_id,
            terminal_at=terminal_at if terminal_at is not None else datetime.now(timezone.utc),
        )

    def pending_executions(self) -> tuple[tuple[str, PrefectExecutionLink], ...]:
        """Return executions that have not received a Sync-owned terminal verdict."""
        return self._records.pending_executions()

    def reserve_mutation(
        self,
        receipt: MutationReceipt,
        *,
        run: ProductRun | None = None,
        admit_write: bool = False,
        secrets: Sequence[str] = (),
    ) -> tuple[MutationReceipt, bool]:
        """Reserve one actor/key mutation and optional run/write admission atomically."""
        sanitized_receipt = MutationReceipt.model_validate(_redact_value(receipt.model_dump(mode="json"), secrets))
        sanitized_run = None if run is None else _redacted_run(run, secrets)
        if sanitized_run is not None:
            if (
                sanitized_run.finished_at is not None
                or sanitized_run.outcome is not None
                or sanitized_run.artifact_refs
            ):
                msg = "a mutation-created product record must be unfinished and have no artifact references"
                raise ValueError(msg)
            _require_submitted_executions(sanitized_run)
            if sanitized_run.run_id != sanitized_receipt.run_id:
                msg = "a mutation receipt and its atomically created product run must share one run ID"
                raise ValueError(msg)
        return self._records.reserve_mutation(sanitized_receipt, sanitized_run, admit_write=admit_write)

    def reserve_resume(
        self, run_id: str, receipt: MutationReceipt, *, secrets: Sequence[str] = ()
    ) -> tuple[MutationReceipt, bool]:
        """Reserve a ``resume`` request and, when the run admits it, its resume admission, atomically.

        A refused request is stored with its refusal (``run-execution-conflict``,
        ``run-not-resumable`` or ``verify-required``) on its receipt (spec 016, research R5).
        """
        sanitized_receipt = MutationReceipt.model_validate(_redact_value(receipt.model_dump(mode="json"), secrets))
        return self._records.reserve_resume(run_id, sanitized_receipt)

    def lookup_mutation(self, actor: str, key_digest: str) -> LookupResult[MutationReceipt]:
        """Look up the durable receipt for an actor and hashed client key."""
        return self._records.lookup_mutation(actor, key_digest)

    def record_approval(
        self,
        run_id: str,
        approval: RunApproval,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
    ) -> bool:
        """Store a run's one approval with its request's secret-safe response and events, or the stored refusal.

        Returns:
            Whether this call stored the approval; when it did not, the receipt holds the refusal
            and no event of ``events`` is written.
        """
        # Only the caller's text is redacted. The checksum and the time are written by the service,
        # and a secret that occurs inside either would corrupt the values the approval is checked by.
        sanitized_approval = approval.model_copy(
            update={
                "approved_by": redact(approval.approved_by, secrets),
                "reason": None if approval.reason is None else redact(approval.reason, secrets),
            }
        )
        sanitized = cast("Mapping[str, Any]", _redact_value(_normalize_mapping(response), secrets))
        return self._records.record_approval(
            run_id,
            sanitized_approval,
            receipt,
            sanitized,
            updated_at=datetime.now(timezone.utc),
            events=tuple(_redact_event(event, secrets) for event in events),
        )

    def cancel_planned_run(
        self,
        run_id: str,
        receipt: MutationReceipt,
        response: Mapping[str, Any],
        *,
        cancelled_at: datetime,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
    ) -> bool:
        """Withdraw a finished plan with its request's secret-safe response and events, or store the refusal.

        Returns:
            Whether this call withdrew the run; when it did not, the receipt holds the refusal
            and no event of ``events`` is written.
        """
        sanitized = cast("Mapping[str, Any]", _redact_value(_normalize_mapping(response), secrets))
        return self._records.cancel_planned_run(
            run_id,
            receipt,
            sanitized,
            cancelled_at=cancelled_at,
            updated_at=datetime.now(timezone.utc),
            events=tuple(_redact_event(event, secrets) for event in events),
        )

    def lookup_mutation_for_execution(
        self, run_id: str, flow_run_id: str, operation: str
    ) -> LookupResult[MutationReceipt]:
        """Look up the receipt of ``operation`` that holds a run's flow run ID, such as the request that started it."""
        return self._records.lookup_mutation_for_execution(run_id, flow_run_id, operation)

    def complete_mutation(
        self,
        receipt_id: str,
        *,
        response_status: int,
        response_body: Mapping[str, Any],
        flow_run_id: str | None,
        event: AuditEvent | None = None,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
    ) -> MutationReceipt:
        """Persist the exact accepted HTTP response, Prefect identity and the decision's events together.

        ``event`` and then each event of ``events`` are saved in the transaction of the answer.
        """
        sanitized = cast("Mapping[str, Any]", _redact_value(_normalize_mapping(response_body), secrets))
        return self._records.complete_mutation(
            redact(receipt_id, secrets),
            response_status=response_status,
            response_body=sanitized,
            flow_run_id=None if flow_run_id is None else redact(flow_run_id, secrets),
            updated_at=datetime.now(timezone.utc),
            event=_redacted_event(event, secrets),
            events=tuple(_redact_event(item, secrets) for item in events),
        )

    def claim_mutation(self, receipt_id: str, *, secrets: Sequence[str] = ()) -> bool:
        """Atomically make one retryable receipt the sole in-flight service caller."""
        return self._records.claim_mutation(redact(receipt_id, secrets), updated_at=datetime.now(timezone.utc))

    def release_mutation(self, receipt_id: str, *, secrets: Sequence[str] = ()) -> None:
        """Make a failed in-flight receipt available for a later retry."""
        self._records.release_mutation(redact(receipt_id, secrets), updated_at=datetime.now(timezone.utc))

    def record_audit(self, event: AuditEvent, *, secrets: Sequence[str] = ()) -> None:
        """Append one immutable, secret-safe event that saves nothing else, such as a refusal."""
        self._records.record_audit(_redact_event(event, secrets))

    def audit_events(self, run_id: str | None = None) -> tuple[AuditEvent, ...]:
        """Return all audit evidence, optionally narrowed to one Sync run."""
        return self._records.audit_events(run_id)

    def list_events(
        self, filters: EventFilters, *, limit: int = DEFAULT_LIMIT, offset: int = 0, order: EventOrder = "asc"
    ) -> EventPage:
        """Return one page of typed events matching ``filters``, oldest first, or newest first for ``desc``.

        Raises:
            ValueError: ``limit`` is less than 1 or ``offset`` is negative.
        """
        return self._records.list_events(filters, limit=limit, offset=offset, order=order)

    def create_configuration(
        self,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        secrets: Sequence[str] = (),
        declarations: DeclarationSource | None = None,
    ) -> ConfigurationVersion:
        """Validate, then durably register a brand-new configuration's first version.

        ``registered_by`` and ``registration_reason`` are recorded on the version with every
        value in ``secrets`` redacted, and ``registered_without_validation`` marks it.

        The source of the package is validated with the active version of its adapter, and the
        validation is recorded (spec 031, FR-022, FR-022a). A source whose adapter has no active
        version has no declaration, so validation reports ``missing-adapter`` (FR-025). A source
        that names the Infrahub adapter is validated with ``declarations``. ``declarations`` also
        gives the declaration of the destination adapter. Without it, the declarations stored in
        the Sync package are used. A caller that already built the
        :class:`RegistryDeclarationSource` of the package passes it as ``declarations``.

        Raises:
            ConfigurationNameInUseError: Another configuration has the name of the package.
            ConfigurationAdapterChangedError: the active version of the adapter changed between
                the validation and the registration. Nothing was written.
        """
        source = (
            declarations
            if isinstance(declarations, RegistryDeclarationSource)
            else self.new_configuration_declarations(package.configuration.source.name, fallback=declarations)
        )
        validate_package_credentials(package, declarations=source)
        actor, reason = _redacted_registration(registered_by, registration_reason, secrets)
        return self._records.create_configuration(
            package,
            registered_by=actor,
            registration_reason=reason,
            registered_without_validation=registered_without_validation,
            declarations=source,
            validated=source.validated,
        )

    def new_configuration_declarations(
        self, source_name: str, *, fallback: DeclarationSource | None = None
    ) -> RegistryDeclarationSource:
        """Return the declarations that a package of a new configuration is validated with.

        The adapter that ``source_name`` names gets its active version. ``fallback`` gives every
        other declaration; without it, the declarations stored in the Sync package are used.
        """
        return RegistryDeclarationSource.for_package(
            self, source_name, fallback=PACKAGED_DECLARATIONS if fallback is None else fallback
        )

    def configuration_declarations(
        self,
        source_name: str,
        *,
        fallback: DeclarationSource | None = None,
    ) -> RegistryDeclarationSource:
        """Return the declarations that a package of an existing configuration is validated with.

        The adapter that ``source_name`` names gets its active version, whatever adapter an
        earlier version of the configuration named. ``fallback`` gives every other declaration;
        without it, the declarations stored in the Sync package are used.
        """
        return RegistryDeclarationSource.for_package(
            self, source_name, fallback=PACKAGED_DECLARATIONS if fallback is None else fallback
        )

    def add_configuration_version(
        self,
        config_id: str,
        package: ConfigurationPackage,
        *,
        registered_by: str | None = None,
        registration_reason: str | None = None,
        registered_without_validation: bool = False,
        secrets: Sequence[str] = (),
        declarations: DeclarationSource | None = None,
    ) -> tuple[ConfigurationVersion, bool]:
        """Validate, then atomically add a version to an existing configuration.

        ``registered_by`` and ``registration_reason`` are recorded on a created version with
        every value in ``secrets`` redacted, and ``registered_without_validation`` marks it;
        an identical existing version keeps its own values.

        The source of the package is validated with the active version of the adapter that it
        names, which may be another adapter than the one of an earlier version, and the
        validation is recorded (spec 031, FR-022, FR-022a). This also holds for a package whose
        checksum the configuration already has. A source whose adapter has no active version
        reports ``missing-adapter`` (FR-025).

        ``declarations`` gives the declaration of the destination adapter. Without it, the
        declarations stored in the Sync package are used. A caller that already built the
        :class:`RegistryDeclarationSource` of the package passes it as ``declarations``.

        Raises:
            ConfigurationNotFoundError: no configuration has ``config_id``.
            ConfigurationNameInUseError: Another configuration has the name of the package. A
                package whose checksum the configuration already has returns that version.
            ConfigurationAdapterChangedError: the active version of the adapter changed between
                the validation and the registration. Nothing was written.
        """
        if isinstance(declarations, RegistryDeclarationSource):
            source = declarations
        else:
            if not self._records.configuration_exists(config_id):
                raise ConfigurationNotFoundError(_unavailable_configuration(config_id))
            source = self.configuration_declarations(package.configuration.source.name, fallback=declarations)
        validate_package_credentials(package, declarations=source)
        if not self._records.configuration_exists(config_id):
            raise ConfigurationNotFoundError(_unavailable_configuration(config_id))
        actor, reason = _redacted_registration(registered_by, registration_reason, secrets)
        return self._records.add_configuration_version(
            config_id,
            package,
            registered_by=actor,
            registration_reason=reason,
            registered_without_validation=registered_without_validation,
            declarations=source,
            validated=source.validated,
        )

    def lookup_configuration(self, config_id: str) -> LookupResult[ConfigurationSummary]:
        """Look up a configuration's registry identity by its server-generated ID."""
        return self._records.lookup_configuration(config_id)

    def lookup_configuration_version(self, config_id: str, registry_version: int) -> LookupResult[ConfigurationVersion]:
        """Look up one immutable configuration version by its integer ordinal."""
        return self._records.lookup_configuration_version(config_id, registry_version)

    def configuration_version_exists(self, config_id: str, registry_version: int) -> bool:
        """Return whether one configuration version exists, without reading or parsing its package."""
        return self._records.configuration_version_exists(config_id, registry_version)

    def list_configurations(self) -> tuple[ConfigurationSummary, ...]:
        """Return every registered configuration's identity, ordered by creation time then ID."""
        return self._records.list_configurations()

    def list_configuration_versions(self, config_id: str) -> tuple[ConfigurationVersion, ...]:
        """Return every registered version of one configuration, oldest first."""
        return self._records.list_configuration_versions(config_id)

    def list_configuration_page(
        self, *, name: str | None = None, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationPage:
        """Return one page of configurations, newest first, optionally only those named ``name``."""
        return self._records.list_configuration_page(name=name, after=after, limit=limit)

    def list_configuration_version_page(
        self, config_id: str, *, after: int | None = None, limit: int = DEFAULT_LIMIT
    ) -> ConfigurationVersionPage:
        """Return one page of a configuration's version summaries, newest version first."""
        return self._records.list_configuration_version_page(config_id, after=after, limit=limit)

    def list_runs(
        self, filters: RunFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> RunPage:
        """Return one page of runs, newest first, without artifact references or execution links."""
        return self._records.list_runs(filters, after=after, limit=limit)

    def create_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
        declarations: DeclarationSource | None = None,
    ) -> None:
        """Store a new active schedule and its secret-safe events in one transaction.

        The version of the schedule must be valid with the adapter version that the
        configuration uses, in the transaction of the insert (spec 031, FR-026b). ``declarations``
        gives the declaration of the destination adapter; without it, the declarations stored in
        the Sync package are used.

        Raises:
            ScheduleNameInUseError: A schedule that is not deleted has the name.
            ScheduleExistsForConfigurationError: The configuration has a schedule that is not
                deleted; the error holds its identifier and its name.
            ScheduleVersionNotValidForAdapterError: The version has an error finding with the
                active version of its adapter; the error holds the findings.
            VersionCredentialsMissingError: A stored credential the version names does not exist.
        """
        self._records.create_schedule(
            _redacted_schedule(schedule, secrets),
            authorized_by=authorized_by,
            events=tuple(_redact_event(event, secrets) for event in events),
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
        )

    def lookup_schedule(self, schedule_id: str) -> LookupResult[ScheduleRecord]:
        """Look up one schedule by its identifier; a deleted schedule is returned too."""
        return self._records.lookup_schedule(schedule_id)

    def list_schedules(
        self, filters: ScheduleFilters, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> SchedulePage:
        """Return one page of schedules, newest first; without a state filter, deleted ones are left out."""
        return self._records.list_schedules(filters, after=after, limit=limit)

    def update_schedule(
        self,
        schedule: ScheduleRecord,
        *,
        authorized_by: str | None = None,
        expected_updated_at: datetime | None = None,
        events: Sequence[AuditEvent] = (),
        secrets: Sequence[str] = (),
        declarations: DeclarationSource | None = None,
    ) -> ScheduleRecord:
        """Save a change of a schedule with its secret-safe events, and return the stored schedule.

        The change follows the state transitions of the schedule and cannot set its name, its
        configuration or its creation time. ``expected_updated_at`` refuses a change that was
        made from a schedule that changed since it was read. The store keeps
        ``last_start_at``, ``waiting_start_at`` and the count of failed runs as they are stored.

        A change that pins another version validates it as ``create_schedule`` does.

        Raises:
            ScheduleNotFoundError, ScheduleDeletedError, ScheduleChangedError,
            ScheduleTransitionError, ValueError, ScheduleVersionNotValidForAdapterError,
            VersionCredentialsMissingError: see `_RelationalRunStore.update_schedule`.
        """
        return self._records.update_schedule(
            _redacted_schedule(schedule, secrets),
            authorized_by=authorized_by,
            expected_updated_at=expected_updated_at,
            events=tuple(_redact_event(event, secrets) for event in events),
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
        )

    def record_schedule_prefect_sync(
        self,
        schedule_id: str,
        *,
        prefect_schedule_id: str | None,
        synced: bool,
        expected_updated_at: datetime | None = None,
    ) -> bool:
        """Record a schedule's Prefect schedule and whether it matches the record; nothing else changes.

        With ``expected_updated_at``, nothing is written when the schedule changed after it was read.
        """
        return self._records.record_schedule_prefect_sync(
            schedule_id,
            prefect_schedule_id=prefect_schedule_id,
            synced=synced,
            expected_updated_at=expected_updated_at,
        )

    def schedule_branches(
        self, schedule_id: str, *, states: Sequence[ScheduleBranchState] = ()
    ) -> tuple[ScheduleBranch, ...]:
        """Return the branch rows of a schedule, oldest first, optionally only those in ``states``."""
        return self._records.schedule_branches(schedule_id, states=states)

    def lookup_schedule_branch(self, run_id: str) -> LookupResult[ScheduleBranch]:
        """Look up the branch row of one run with branch review."""
        return self._records.lookup_schedule_branch(run_id)

    def update_schedule_branch(
        self, branch: ScheduleBranch, *, events: Sequence[AuditEvent] = (), secrets: Sequence[str] = ()
    ) -> ScheduleBranch:
        """Save the state, the proposed change and the replacing run of a branch row, with its events.

        Raises:
            ScheduleNotFoundError, ScheduleTransitionError, ValueError: see
            `_RelationalRunStore.update_schedule_branch`.
        """
        # Validated again, so a copy made with an update cannot store a row the model refuses.
        checked = ScheduleBranch.model_validate(branch.model_dump())
        return self._records.update_schedule_branch(
            checked, events=tuple(_redact_event(event, secrets) for event in events)
        )

    def record_branch_review_outcome(
        self,
        outcome: BranchReviewOutcome,
        *,
        events: Sequence[AuditEvent] = (),
        earlier_events: Mapping[str, Sequence[AuditEvent]] | None = None,
        secrets: Sequence[str] = (),
    ) -> BranchReviewOutcome:
        """Save the part of a run's ``branch_review`` that follows its write, with its events.

        ``earlier_events`` holds, by earlier run, the events that are written only when that
        run's branch row was still ``pending`` or ``open``. Returns the outcome as saved.

        Raises:
            ScheduleNotFoundError: The run has no branch row.
        """
        checked = BranchReviewOutcome.model_validate(outcome.model_dump())
        return self._records.record_branch_review_outcome(
            checked,
            events=tuple(_redact_event(event, secrets) for event in events),
            earlier_events={
                run_id: tuple(_redact_event(event, secrets) for event in items)
                for run_id, items in (earlier_events or {}).items()
            },
        )

    def admit_scheduled_start(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        schedule_id: str,
        scheduled_start_at: datetime,
        flow_run_id: str,
        worker_id: str,
        now: datetime,
        decision: ScheduledStartDecision,
        *,
        proof: SecretStr | None = None,
        receipt_age_limit: timedelta | None = None,
        secrets: Sequence[str] = (),
    ) -> ScheduledStartResult:
        """Write the worker's decision on one start of a schedule in one transaction.

        A start that runs gets its run, its accepted receipt, its write admission, its
        execution claimed by ``worker_id`` and its events; a start that does not run gets only
        its events. Either way ``last_start_at`` of the schedule becomes the start. A schedule
        that is not active writes nothing and answers ``schedule-not-active``. Only a canonical
        Prefect worker UUID is accepted, as for `claim_execution`.

        Raises:
            DuplicateRunError: The start already has a run.
            ScheduleNotFoundError, ScheduledStartAlreadyRecordedError, ScheduleChangedError,
            ConfigurationNotFoundError: see `_RelationalRunStore.admit_scheduled_start`.
        """
        if not _is_canonical_uuid(worker_id):
            raise ValueError(_INVALID_SERVICE_WORKER_ID)
        _require_execution_timestamp(now)
        _require_execution_timestamp(scheduled_start_at)
        updates: dict[str, Any] = {"events": tuple(_redact_event(event, secrets) for event in decision.events)}
        if isinstance(decision, ScheduledStartRun):
            updates["run"] = _redacted_run(decision.run, secrets)
        return self._records.admit_scheduled_start(
            schedule_id,
            scheduled_start_at,
            flow_run_id,
            worker_id,
            now,
            decision.model_copy(update=updates),
            receipt_age_limit=receipt_age_limit,
            claim_verifier=verifier(proof or new_claim_proof()),
        )

    def run_in_progress(self, config_id: str, now: datetime, receipt_age_limit: timedelta) -> str | None:
        """Return the newest run of a configuration that is in progress, or ``None``.

        In progress means an execution with no terminal verdict, or an unresolved receipt of
        a stage operation created less than ``receipt_age_limit`` before ``now``.
        """
        return self._records.run_in_progress(config_id, now, receipt_age_limit)

    def write_holder_state(self, run_id: str, config_id: str) -> HolderState | None:
        """Return whether one run of a configuration still has an open write, and when its write last ended.

        ``None`` when the run does not exist or belongs to another configuration: see
        `_RelationalRunStore.write_holder_state`.
        """
        return self._records.write_holder_state(run_id, config_id)

    def create_account(
        self,
        *,
        name: str,
        password_hash: str | None,
        administrator: bool = False,
        environment_managed: bool = False,
        custodian_id: str | None = None,
        now: datetime | None = None,
        event_for: Callable[[str], AuditEvent] | None = None,
        managed_by: AccountAuthority | None = None,
        secrets: Sequence[str] = (),
    ) -> Account:
        """Create an active account. ``password_hash`` is stored as given; the store reads no password.

        ``event_for`` builds the secret-safe event of the creation from the new identifier, and
        the event is written in the transaction of the account.

        Raises:
            AccountNameTakenError: an account that is not deleted has this name, in any letter case.
        """
        return self._records.create_account(
            managed_by=managed_by,
            name=name,
            password_hash=password_hash,
            administrator=administrator,
            environment_managed=environment_managed,
            custodian_id=custodian_id,
            now=now,
            event_for=None if event_for is None else lambda account_id: _redact_event(event_for(account_id), secrets),
        )

    def lookup_account(self, account_id: str) -> Account | None:
        """Return the account with this identifier, deleted or not."""
        return self._records.lookup_account(account_id)

    def lookup_account_by_name(self, name: str) -> Account | None:
        """Return the account that has this name, in any letter case. A deleted account has no name."""
        return self._records.lookup_account_by_name(name)

    def lookup_accounts(self, account_ids: Sequence[str]) -> dict[str, Account]:
        """Return the accounts among these identifiers, deleted or not, by identifier, in one store call."""
        return self._records.lookup_accounts(account_ids)

    def list_accounts(self, *, disabled: bool | None = None) -> tuple[Account, ...]:
        """Return the accounts that are not deleted, by name; only one state when ``disabled`` is given."""
        return self._records.list_accounts(disabled=disabled)

    def handoff_required_for(self, account_id: str) -> tuple[str, ...]:
        """Return the role keys and administrator promotion currently blocked by custody."""
        return self._records.handoff_required_for(account_id)

    def decide_account_role(
        self,
        receipt: MutationReceipt,
        role: Role,
        *,
        granted: bool,
        event: AuditEvent,
        credential_id: str | None = None,
    ) -> MutationReceipt:
        """Apply or request a role change and store its fixed, credential-free receipt."""
        return self._records.decide_account_role(
            receipt, role, granted=granted, event=event, credential_id=credential_id
        )

    def review_role_request(
        self, receipt: MutationReceipt, *, approve: bool, credential_id: str | None = None
    ) -> AccountRoleRequest:
        """Decide the exact, immutable request as the currently authorized administrator."""
        return self._records.review_role_request(receipt, approve=approve, credential_id=credential_id)

    def list_role_requests(self, actor: str, *, after: str, limit: int) -> tuple[AccountRoleRequest, ...]:
        """Return a bounded page visible to the requesting account."""
        return self._records.list_role_requests(actor, after=after, limit=limit)

    def set_account_role(self, account_id: str, role: Role, *, granted: bool) -> bool:
        """Grant or revoke one ordinary role. Return whether an assignment changed."""
        return self._records.set_account_role(account_id, role, granted=granted)

    def set_account_level(
        self,
        account_id: str,
        *,
        administrator: bool,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        credential_id: str | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Set whether the account is an administrator, and write the secret-safe event, in one transaction.

        Return whether an account changed; the event is written only then.
        """
        return self._records.set_account_level(
            account_id,
            administrator=administrator,
            now=now,
            credential_id=credential_id,
            event=_redacted_event(event, secrets),
        )

    def set_account_password_hash(self, account_id: str, *, password_hash: str, now: datetime | None = None) -> bool:
        """Replace the password hash of the account. Return whether an account changed."""
        return self._records.set_account_password_hash(account_id, password_hash=password_hash, now=now)

    def replace_account_password(
        self,
        account_id: str,
        *,
        password_hash: str,
        event: AuditEvent,
        keep_session_id: str | None = None,
        clear_sign_in_name: str | None = None,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
        handoff: bool = False,
        checked: Account | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Store a new password hash, end the sessions and write the secret-safe event, in one transaction.

        Every session of the account ends, except ``keep_session_id`` when it is given; the tokens
        stay. The failed sign-ins counted for ``clear_sign_in_name`` are deleted. Return whether an
        account changed; nothing is written when no account that is not deleted has the identifier.
        """
        return self._records.replace_account_password(
            account_id,
            managed_by=managed_by,
            handoff=handoff,
            checked=checked,
            password_hash=password_hash,
            event=_redact_event(event, secrets),
            keep_session_id=keep_session_id,
            clear_sign_in_name=clear_sign_in_name,
            now=now,
        )

    def disable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Disable the account, delete its tokens and its sessions, and write the secret-safe event.

        One transaction. Return whether an account changed; the event is written only then.
        """
        return self._records.disable_account(
            account_id, managed_by=managed_by, now=now, event=_redacted_event(event, secrets)
        )

    def enable_account(
        self,
        account_id: str,
        *,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Enable the account and write the secret-safe event, in one transaction. Return whether it changed."""
        return self._records.enable_account(
            account_id, managed_by=managed_by, now=now, event=_redacted_event(event, secrets)
        )

    def delete_account(
        self,
        account_id: str,
        *,
        event: AuditEvent,
        now: datetime | None = None,
        managed_by: AccountAuthority | None = None,
        secrets: Sequence[str] = (),
    ) -> Account | None:
        """Delete the account and write the secret-safe event of the deletion, in one transaction.

        The name, the key and the password hash are emptied, the tokens, the sessions and the
        failed sign-ins of the name are deleted, and the identifier and the short identifier stay.
        No run, approval, receipt, audit event or configuration version changes. Return the account
        as it was before the deletion, or nothing when no account that is not deleted has the
        identifier.
        """
        return self._records.delete_account(
            account_id, managed_by=managed_by, event=_redact_event(event, secrets), now=now
        )

    def create_account_token(
        self,
        account_id: str,
        *,
        name: str,
        digest: str,
        expires_at: datetime | None = None,
        environment_managed: bool = False,
        now: datetime | None = None,
        event: AuditEvent | None = None,
        issuing_credential: str | None = None,
        secrets: Sequence[str] = (),
    ) -> AccountToken:
        """Create an API token row from the SHA-256 digest of its value, with its secret-safe event.

        One transaction, which inserts the row only while the account is active and not deleted.

        Raises:
            AccountNotActiveError: the account is missing, disabled or deleted; nothing is written.
            AccountTokenNameTakenError: the account already has a token with this name.
            DuplicateCredentialError: the store already holds this digest.
        """
        return self._records.create_account_token(
            account_id,
            issuing_credential=issuing_credential,
            name=name,
            digest=digest,
            expires_at=expires_at,
            environment_managed=environment_managed,
            now=now,
            event=_redacted_event(event, secrets),
        )

    def list_account_tokens(self, account_id: str) -> tuple[AccountToken, ...]:
        """Return the API tokens of the account, oldest first."""
        return self._records.list_account_tokens(account_id)

    def delete_account_token(
        self,
        account_id: str,
        token_id: str,
        *,
        event: AuditEvent | None = None,
        managed_by: AccountAuthority | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Delete one API token of the account and write the secret-safe event, in one transaction.

        Return whether a token was deleted; the event is written only then.
        """
        return self._records.delete_account_token(
            account_id, token_id, managed_by=managed_by, event=_redacted_event(event, secrets)
        )

    def delete_account_tokens(self, account_id: str) -> int:
        """Delete every API token of the account. Return the number deleted."""
        return self._records.delete_account_tokens(account_id)

    def create_account_session(
        self,
        account_id: str,
        *,
        digest: str,
        now: datetime | None = None,
        signed_in: Account | None = None,
        event: AuditEvent | None = None,
        secrets: Sequence[str] = (),
    ) -> AccountSession:
        """Create a session row from the SHA-256 digest of its session token, with its secret-safe event.

        One transaction, which inserts the row only while the account is active and not deleted
        and, when ``signed_in`` is given, while its password is the one the sign-in checked. The
        failed sign-ins of the name of ``signed_in`` are deleted in the same transaction.

        Raises:
            AccountNotActiveError: the account is missing, disabled or deleted, or its password
                changed after ``signed_in`` was read; nothing is written.
            DuplicateCredentialError: the store already holds this digest.
        """
        return self._records.create_account_session(
            account_id, digest=digest, now=now, signed_in=signed_in, event=_redacted_event(event, secrets)
        )

    def list_account_sessions(self, account_id: str) -> tuple[AccountSession, ...]:
        """Return the sessions of the account, oldest first."""
        return self._records.list_account_sessions(account_id)

    def delete_account_session(
        self, session_id: str, *, event: AuditEvent | None = None, secrets: Sequence[str] = ()
    ) -> bool:
        """Delete one session and write the secret-safe event, in one transaction.

        Return whether a session was deleted; the event is written only then.
        """
        return self._records.delete_account_session(session_id, event=_redacted_event(event, secrets))

    def delete_account_sessions(self, account_id: str) -> int:
        """Delete every session of the account. Return the number deleted."""
        return self._records.delete_account_sessions(account_id)

    def resolve_digest(self, digest: str, *, now: datetime | None = None) -> ResolvedCredential | None:
        """Return the API token or the session that holds this digest, with its account.

        One store call. The use is recorded when the stored time is empty or more than a minute
        old, and the result carries the time stored before this call. Nothing is refused here:
        the caller checks the account's state, a token's expiry date and a session's idle period.
        """
        return self._records.resolve_digest(digest, now=now)

    def apply_environment_account(
        self,
        *,
        name: str,
        password_hash_for: Callable[[str | None], str | None],
        token_name: str,
        token_digest: str | None,
        now: datetime | None = None,
        administrator: bool = True,
        claim_existing: bool = True,
    ) -> Account:
        """Make the account that the environment defines match the environment, in one transaction.

        The account is created when it is missing. ``password_hash_for`` receives the stored hash,
        or nothing for a new account, and returns the hash to store, or nothing to keep the stored
        one; a new hash for an existing account ends its sessions. The account keeps one token
        that the environment manages, or none when ``token_digest`` is empty. The record of failed
        sign-in attempts for the name is deleted. Two processes that start together do not
        conflict. The store reads no password and returns no digest.

        Raises:
            DuplicateCredentialError: another token of the store already holds this digest.
            EnvironmentAccountConflictError: ``claim_existing`` is false and an account with the
                name exists that the environment does not manage. Nothing was written.
        """
        return self._records.apply_environment_account(
            name=name,
            password_hash_for=password_hash_for,
            token_name=token_name,
            token_digest=token_digest,
            now=now,
            administrator=administrator,
            claim_existing=claim_existing,
        )

    def read_sign_in_attempt(self, name: str) -> SignInAttempt | None:
        """Return the failed sign-ins counted for this name, in any letter case, or nothing.

        The row can hold a refusal that has passed: the caller compares ``refused_until`` with
        its clock.
        """
        return self._records.read_sign_in_attempt(name)

    def record_sign_in_failure(
        self, name: str, *, now: datetime | None = None, bound: int = SIGN_IN_ATTEMPTS_BOUND
    ) -> SignInAttempt:
        """Count one failed sign-in for this name, and return what the store then holds for it.

        The count restarts when the window of 15 minutes or a refusal has passed. The fifth
        failure of a window refuses the name for 15 minutes. A name that is refused keeps its row
        as it is. The table never holds more than ``bound`` rows: the rows whose window has passed
        are deleted first, then the rows with the oldest window, and a row whose refusal is in
        force is never deleted. Two callers that fail at the same moment do not conflict.

        Raises:
            ValueError: the lower-case name is empty, longer than 64 characters or holds a NUL
                character. Nothing is written.
            SignInAttemptsFullError: the table is full and its rows hold refusals in force, so
                the new name is not recorded. Nothing is written.
        """
        return self._records.record_sign_in_failure(name, now=now, bound=bound)

    def clear_sign_in_attempts(
        self,
        name: str,
        *,
        event: AuditEvent | None = None,
        managed_target: tuple[str, AccountAuthority] | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Delete the failed sign-ins counted for this name and write the secret-safe event, in one transaction.

        Return whether a row was deleted. The event is written either way.
        """
        return self._records.clear_sign_in_attempts(
            name, managed_target=managed_target, event=_redacted_event(event, secrets)
        )

    def create_stored_credential(
        self,
        *,
        name: str,
        description: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> StoredCredential:
        """Create a credential and its revision 1 from the value ``encrypt`` encrypts.

        The store receives the key identifier, the nonce and the ciphertext, never the value.
        ``encrypt`` is called with the new identifier and revision 1 inside the transaction, and
        the secret-safe event that ``event_for`` builds is written in the same transaction.

        Raises:
            StoredCredentialInvalidError: the name, the description or the set of fields breaks a rule.
            CredentialNameTakenError: a credential already has this name.
        """
        return self._records.create_stored_credential(
            name=name,
            description=description,
            fields=fields,
            encrypt=encrypt,
            actor=actor,
            now=now,
            event_for=_redacted_event_for(event_for, secrets),
        )

    def lookup_stored_credential(self, name: str) -> StoredCredential | None:
        """Return the credential with this name, or ``None``."""
        return self._records.lookup_stored_credential(name)

    def list_stored_credentials(self, *, offset: int = 0, limit: int = DEFAULT_LIMIT) -> StoredCredentialPage:
        """Return one page of credentials sorted by name, in byte order."""
        return self._records.list_stored_credentials(offset=offset, limit=limit)

    def change_stored_credential_value(
        self,
        *,
        name: str,
        fields: Collection[str],
        encrypt: Encrypt,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> StoredCredential:
        """Write the next revision of a credential with the whole new set of fields.

        ``encrypt`` is called with the identifier and the next revision once the row is locked.

        Raises:
            StoredCredentialInvalidError: the set of fields breaks a rule.
            StoredCredentialNotFoundError: no credential has this name.
        """
        return self._records.change_stored_credential_value(
            name=name,
            fields=fields,
            encrypt=encrypt,
            actor=actor,
            now=now,
            event_for=_redacted_event_for(event_for, secrets),
        )

    def set_stored_credential_description(
        self,
        *,
        name: str,
        description: str,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> StoredCredential:
        """Replace the description of a credential; its revision stays.

        Raises:
            StoredCredentialInvalidError: the description is too long.
            StoredCredentialNotFoundError: no credential has this name.
        """
        return self._records.set_stored_credential_description(
            name=name,
            description=description,
            actor=actor,
            now=now,
            event_for=_redacted_event_for(event_for, secrets),
        )

    def delete_stored_credential(
        self,
        *,
        name: str,
        event_for: Callable[[StoredCredential], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> StoredCredential:
        """Delete a credential that nothing current names, with every revision (FR-010).

        The secret-safe event that ``event_for`` builds is written in the same transaction.

        Returns:
            The credential as it was before the deletion.

        Raises:
            StoredCredentialNotFoundError: no credential has this name.
            CredentialInUseError: the latest version of a configuration, or a schedule that is
                not deleted, names the credential.
        """
        return self._records.delete_stored_credential(name=name, event_for=_redacted_event_for(event_for, secrets))

    def lookup_stored_credential_revision(self, credential_id: str, revision: int) -> StoredCredentialRevision | None:
        """Return one revision of a credential, with its key identifier, nonce and ciphertext."""
        return self._records.lookup_stored_credential_revision(credential_id, revision)

    def record_version_credentials(
        self, config_id: str, registry_version: int, credentials: Mapping[CredentialBlock, str]
    ) -> None:
        """Record the credential name each block of a version names (research R8)."""
        self._records.record_version_credentials(config_id, registry_version, credentials)

    def version_credentials(self, config_id: str, registry_version: int) -> dict[CredentialBlock, str]:
        """Return the credential name each block of a version names; a block that names none is absent."""
        return self._records.version_credentials(config_id, registry_version)

    def authorize_credential_release(
        self,
        claim: ReleaseClaim,
        *,
        uses: Sequence[CredentialUse] = (),
        event: AuditEvent | None = None,
        secrets: Sequence[str] = (),
    ) -> bool:
        """Authorize a credential release and record the successful release atomically."""
        return self._records.authorize_credential_release(claim, uses=uses, event=_redacted_event(event, secrets))

    def record_credential_uses(
        self, uses: Sequence[CredentialUse], *, event: AuditEvent | None = None, secrets: Sequence[str] = ()
    ) -> None:
        """Record the revisions a stage execution received, replacing an earlier release, with the event."""
        self._records.record_credential_uses(uses, event=_redacted_event(event, secrets))

    def credential_uses(self, run_id: str) -> tuple[CredentialUse, ...]:
        """Return the credentials every stage execution of a run received (research R9)."""
        return self._records.credential_uses(run_id)

    def register_adapter_version(
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterVersionChange:
        """Record one registered version of an adapter (spec 031, FR-013, FR-014).

        The caller stores the file first (:meth:`put_adapter_file`). The outcome of the result
        is ``registered`` for a new version, ``restored`` for a removed version registered again
        with the same checksum, and ``unchanged`` when the name, the version and the checksum are
        registered already. The secret-safe event that ``event_for`` builds is written in the
        same transaction, and only when the row was written.

        Raises:
            AdapterVersionExistsError: the name and the version are recorded with another
                checksum, in any state. Nothing was written.
        """
        return self._records.register_adapter_version(
            new, actor=actor, now=now, event_for=_redacted_change_event_for(event_for, secrets)
        )

    def remove_adapter_version(
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterVersionChange:
        """Remove one kept adapter version that is not active (spec 031, FR-042 to FR-044; research R7).

        One transaction locks the adapter name, then the row of its active version, then the row
        of the version, refuses the active version, sets the state ``removed`` with the account
        and the time, and writes the secret-safe event that ``event_for`` builds. An activation of
        the same version takes the same locks first, so the two never both succeed. The row and
        the history entries stay, so an earlier run, an earlier configuration version and the
        history still show the name and the version (FR-044). After that transaction, the object
        of the adapter file is deleted, and ``file_deleted`` of the result says whether it was.

        When the object store cannot delete the object, the removal has still succeeded: the
        row is ``removed``, one log line names the adapter version, and ``file_deleted`` is
        false. No run reads the object of a removed version, and an install of the same file
        finds the object present.

        A version that is removed already is returned with the outcome ``unchanged``: no event
        is written and the object store is not called.

        An install of the same file that runs at the same moment stores its object before its
        transaction, so this deletion, which comes after the transaction of the removal, can
        come after the install restored the row and leave a registered version with no object.
        A run of that version is then refused with ``adapter-file-unavailable``; installing the
        file again stores the object again.

        Raises:
            AdapterVersionNotFoundError: no row exists for the name and the version.
            AdapterVersionActiveError: the version is the active version of its adapter. Nothing
                was written and nothing was deleted.
        """
        change = self._records.remove_adapter_version(
            adapter_name,
            adapter_version,
            actor=actor,
            now=now,
            event_for=_redacted_change_event_for(event_for, secrets),
        )
        if not change.changed:
            return change
        return replace(change, file_deleted=self._delete_removed_file(change.version))

    def _delete_removed_file(self, removed: AdapterVersion) -> bool:
        """Delete the object of a version whose row is ``removed``, and return whether it was deleted.

        A failure is logged with the adapter version and not raised: the removal has succeeded.
        """
        try:
            self.delete_adapter_file(removed.adapter_name, removed.adapter_version, removed.sha256)
        except (AdapterFileKeyError, AdapterFileStoreError):
            # The error of an object provider can quote an address, so only its fact is logged.
            logger.warning(
                "adapter file not deleted after the removal of its adapter version",
                adapter=removed.adapter_name,
                version=removed.adapter_version,
                sha256=removed.sha256,
            )
            return False
        return True

    def install_adapter_version(  # pylint: disable=too-many-arguments
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        reason: str,
        source: InstallSource,
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction:
        """Install one adapter version and make it active (spec 031, FR-051 to FR-055, FR-057, FR-058).

        The caller stores the file first (:meth:`put_adapter_file`), unless ``check``. One
        transaction takes the lock of the adapter name and of the row of its active version,
        records the row of the version (new, or restored for a removed version with the same
        checksum), validates the latest version of each configuration whose source names the
        adapter and each version that a schedule that is not deleted names, records the
        validations that pass, and writes the history entry with its warning, the active version
        and the secret-safe event that ``event_for`` builds. Then the versions that FR-058 no
        longer keeps are moved to ``removed`` in the same transaction, each with the event that
        ``expired_event_for`` builds, and their objects are deleted after it (``expired``).

        The version becomes active whatever the findings (FR-053): ``configurations_not_valid``
        of the result is the warning. With ``check``, or when the version is active already,
        the result holds the warning, ``history_id`` is ``None`` and nothing is written (FR-055).

        ``declarations`` gives the declaration of the destination adapter; without it, the
        declarations stored in the Sync package are used. ``secrets`` are redacted from the
        declared keys that a finding names, from the reason and the source that the history entry
        keeps, and from the events.

        Raises:
            AdapterVersionExistsError: the name and the version are recorded with another
                checksum, in any state. Nothing was written.
        """
        action = self._records.install_adapter_version(
            new,
            actor=actor,
            reason=_redact_value(reason, secrets),
            source=_redacted_source(source, secrets),
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
            check=check,
            now=now,
            event_for=_redacted_action_event_for(event_for, secrets),
            expired_event_for=_redacted_change_event_for(expired_event_for, secrets),
        )
        return self._delete_expired_files(action)

    def check_adapter_declaration(  # pylint: disable=too-many-arguments
        self,
        adapter_name: str,
        adapter_version: str,
        declaration: AdapterDeclaration,
        *,
        source: InstallSource,
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterAction:
        """Validate the configurations whose source names the adapter with a declaration only (FR-055).

        The check of a source archive or of an adapter source reads the declaration and builds no
        file, so the result has no checksum, ``check`` is true and ``history_id`` is ``None``.
        Nothing is written. The configurations and the versions covered are those of an install.
        """
        return self._records.check_adapter_declaration(
            adapter_name,
            adapter_version,
            declaration,
            source=_redacted_source(source, secrets),
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
        )

    def activate_adapter_version(  # pylint: disable=too-many-arguments
        self,
        adapter_name: str,
        adapter_version: str,
        *,
        actor: str,
        reason: str,
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
        check: bool = False,
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction:
        """Make a kept version of an adapter active (spec 031, FR-056), validated and warned as an install is.

        The transaction reads no object: the declaration is the one of the row. The history entry
        copies the source of the entry that first installed the version, or the origin of the row
        when no entry did. The caller checks before that the version can run under this Sync
        release; the row of a version never changes, so the check holds in the transaction.

        Raises:
            AdapterVersionNotFoundError: no row exists for the name and the version.
            AdapterVersionNotKeptError: the file of the version was removed.
            AdapterVersionActiveError: the version is active already.
        """
        action = self._records.activate_adapter_version(
            adapter_name,
            adapter_version,
            actor=actor,
            reason=_redact_value(reason, secrets),
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
            check=check,
            now=now,
            event_for=_redacted_action_event_for(event_for, secrets),
            expired_event_for=_redacted_change_event_for(expired_event_for, secrets),
        )
        return self._delete_expired_files(action)

    def start_adapter_version(  # pylint: disable=too-many-arguments
        self,
        new: NewAdapterVersion,
        *,
        actor: str,
        cannot_run: Callable[[AdapterVersion], bool],
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        event_for: Callable[[AdapterAction], AuditEvent] | None = None,
        expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None = None,
    ) -> AdapterAction | None:
        """Install, activate or add one adapter version of the Sync image by the start rule (spec 031, FR-032).

        The caller stores the file first (:meth:`put_adapter_file`) when the version has no row.
        One transaction takes the lock of the adapter name and of the row of its active version.
        A version whose row is ``removed`` is left as it is, so a start never adds it again. When
        the adapter has no active version, or ``cannot_run`` is true for the row of its active
        version, the version becomes active with the history action ``start``, validated and
        warned as an install is (FR-052, FR-053), with the event that ``event_for`` builds.
        Otherwise a version with no row is recorded as a kept version that is not active, and the
        result has no ``history_id``. After a new row, the versions that FR-058 no longer keeps
        are moved to ``removed``, each with the event that ``expired_event_for`` builds, and their
        objects are deleted after the transaction.

        Returns ``None`` when nothing was written: the row is ``removed``, or it is ``registered``
        and the start rule activates nothing.

        Raises:
            AdapterVersionExistsError: the name and the version are recorded with another
                checksum, in any state. Nothing was written.
        """
        action = self._records.start_adapter_version(
            new,
            actor=actor,
            cannot_run=cannot_run,
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
            now=now,
            event_for=_redacted_action_event_for(event_for, secrets),
            expired_event_for=_redacted_change_event_for(expired_event_for, secrets),
        )
        return None if action is None else self._delete_expired_files(action)

    def _delete_expired_files(self, action: AdapterAction) -> AdapterAction:
        """Delete the objects of the versions that the automatic removal of ``action`` moved to ``removed``."""
        if not action.expired:
            return action
        return replace(
            action,
            expired=tuple(
                replace(change, file_deleted=self._delete_removed_file(change.version)) for change in action.expired
            ),
        )

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        """Return the active version of an adapter, or ``None`` when it has none (spec 031, FR-051)."""
        return self._records.read_active_version(adapter_name)

    def list_adapter_overviews(
        self, *, name: str | None = None, after: str | None = None, limit: int = DEFAULT_LIMIT
    ) -> AdapterOverviewPage:
        """Return one page of the adapters that have a version, by name (spec 031, FR-016).

        Each item holds every version of the adapter, its active version with the history entry
        that made it active, and the number of configurations whose latest version names it.
        ``after`` is the name of the last item of the page before.
        """
        return self._records.list_adapter_overviews(name=name, after=after, limit=limit)

    def read_adapter_overview(self, adapter_name: str) -> AdapterOverview | None:
        """Return one adapter as :meth:`list_adapter_overviews` gives it, or ``None`` when it has no version."""
        page = self._records.list_adapter_overviews(name=adapter_name, limit=1)
        return page.items[0] if page.items else None

    def read_not_valid_configurations(self, adapter_name: str) -> tuple[NotValidConfiguration, ...]:
        """Return the configuration versions that are not valid with the active version (FR-034, FR-053).

        Those that the history entry of the active version listed, and that were not validated
        with it since then.
        """
        return self._records.read_not_valid_configurations(adapter_name)

    def read_adapter_history(
        self, adapter_name: str, *, after: tuple[datetime, str] | None = None, limit: int = DEFAULT_LIMIT
    ) -> HistoryPage:
        """Return one page of the history of an adapter, newest first (spec 031, FR-057, FR-059).

        ``after`` is the time and the identifier of the last entry of the page before. Each entry
        says whether the file of its version is kept.
        """
        return self._records.read_adapter_history(adapter_name, after=after, limit=limit)

    def read_adapter_history_entry(self, adapter_name: str, history_id: str) -> HistoryEntry | None:
        """Return one history entry of an adapter, or ``None``."""
        return self._records.read_adapter_history_entry(adapter_name, history_id)

    def read_adapter_history_findings(self, history_id: str) -> tuple[HistoryFinding, ...]:
        """Return the warning of one history entry: each configuration version that was not valid (FR-053)."""
        return self._records.read_adapter_history_findings(history_id)

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return one adapter version in any state, or ``None`` when no row exists."""
        return self._records.read_adapter_version(adapter_name, adapter_version)

    def list_adapter_versions(
        self,
        *,
        adapter_name: str | None = None,
        include_removed: bool = False,
        after: tuple[str, str] | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> AdapterVersionPage:
        """Return one page of adapter versions, by adapter name and then by the text of the version.

        ``after`` is the adapter name and the version of the last item of the page before.
        Removed versions are listed only with ``include_removed``.
        """
        return self._records.list_adapter_versions(
            adapter_name=adapter_name, include_removed=include_removed, after=after, limit=limit
        )

    def newest_supported_version(self, adapter_name: str, sync_version: str) -> AdapterVersion | None:
        """Return the newest registered version of an adapter whose ``sync_versions`` includes a Sync version."""
        return self._records.newest_supported_version(adapter_name, sync_version)

    def has_registered_adapter_version(self, adapter_name: str) -> bool:
        """Return whether an adapter has a version in the state ``registered``."""
        return self._records.has_registered_adapter_version(adapter_name)

    def adapter_health_summary(self) -> AdapterHealthSummary:
        """Return what the health check ``adapters`` reads (spec 031, FR-034).

        For each adapter that has an active version: the row of that version, the rows of its
        other versions, the number of configurations whose source names it, and the
        configurations that are not valid with it. The read takes no lock, changes nothing, and
        reads no object of the object store.
        """
        return self._records.adapter_health_summary()

    def validate_version_for_adapter(
        self,
        config_id: str,
        registry_version: int,
        *,
        declarations: DeclarationSource | None = None,
        secrets: Sequence[str] = (),
        now: datetime | None = None,
        expected: AdapterVersionRef | None = None,
    ) -> AdapterValidation | None:
        """Validate a configuration version with the active version of the adapter that its source names.

        One transaction validates the stored version and records the validation when it has no
        error finding (spec 031, FR-026b). Returns ``None`` when the source names the Infrahub
        adapter or an adapter with no active version, and a result with no finding when the pair
        is recorded already.
        ``declarations`` gives the declaration of the destination adapter; without it, the
        declarations stored in the Sync package are used. ``secrets`` are redacted from the
        declared keys that a finding names.

        ``expected`` is the adapter version that a run is about to load (research R10, step 4):
        the validation is then made, and recorded, only while that version is active, so the
        recorded pair is the pair that the run loads.

        Raises:
            LookupError: the configuration version does not exist.
            ConfigurationPackageParseError: the stored content is not a package.
            ConfigurationAdapterChangedError: ``expected`` is not the active version.
        """
        return self._records.validate_version_for_adapter(
            config_id,
            registry_version,
            declarations=PACKAGED_DECLARATIONS if declarations is None else declarations,
            secrets=secrets,
            now=now,
            expected=expected,
        )

    def record_run_adapter_use(
        self, run_id: str, *, adapter_name: str, adapter_version: str, sha256_hex: str, now: datetime | None = None
    ) -> RunAdapterUse:
        """Record the adapter version that a run loaded for its source, and return the row of the run (FR-023).

        The process of the run calls this after it verified the checksum ``sha256_hex`` and
        before it reads the source. The row holds copies of the name, the version and the
        checksum, so it stays readable after a removal (FR-044). A run has one row, which is
        never changed: when the run has a row already, nothing is written and that row is
        returned, so the caller can compare it with what it loaded.
        """
        return self._records.record_run_adapter_use(
            run_id, adapter_name=adapter_name, adapter_version=adapter_version, sha256_hex=sha256_hex, now=now
        )

    def read_run_adapter_use(self, run_id: str) -> RunAdapterUse | None:
        """Return the adapter version that a run loaded for its source, or ``None`` for a run that loaded none."""
        return self._records.read_run_adapter_use(run_id)

    def run_adapter_uses(self, run_ids: Sequence[str]) -> dict[str, RunAdapterUse]:
        """Return, for each run of ``run_ids`` that loaded a source adapter, what it loaded (spec 031, FR-023)."""
        return self._records.run_adapter_uses(run_ids)

    def create_build_job(self, new: NewBuildJob, *, now: datetime | None = None) -> BuildJob:
        """Record a new build job in the state ``waiting`` (FR-062), and return its row.

        Raises:
            BuildJobExistsError: a job with this identifier exists.
        """
        return self._records.create_build_job(new, now=now)

    def read_build_job(self, build_job_id: str) -> BuildJob | None:
        """Return the build job, or ``None`` when there is none with this identifier."""
        return self._records.read_build_job(build_job_id)

    def take_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        proof: SecretStr | None = None,
        time_limit_seconds: float | None = None,
        now: datetime | None = None,
    ) -> BuildJob:
        """Move a ``waiting`` job to ``building`` for the worker ``worker_identity``, and return its row.

        ``worker_identity`` is the identifier of the worker in the work pool. Only one worker takes
        a job; a lost job is never taken again (FR-074). ``time_limit_seconds`` is the time limit of
        the build of this worker; the row records the deadline that the backstop reads.

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``waiting``, and this worker does not hold it.
        """
        return self._records.take_build_job(
            build_job_id,
            worker_identity=worker_identity,
            time_limit_seconds=time_limit_seconds,
            now=now,
            claim_verifier=verifier(proof or new_claim_proof()),
        )

    def record_build_source(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        git_commit: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
    ) -> BuildJob:
        """Record the commit, and the name and version of the declaration, that the worker of the job read.

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``building``, or another worker took it.
        """
        return self._records.record_build_source(
            build_job_id,
            worker_identity=worker_identity,
            git_commit=git_commit,
            adapter_name=adapter_name,
            adapter_version=adapter_version,
        )

    def renew_build_deadline(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        time_limit_seconds: float,
    ) -> BuildJob:
        """Set the deadline of a ``building`` job to now plus ``time_limit_seconds``, and return its row.

        The worker calls it as the job enters its install step, so the install has a time limit of
        its own and the backstop does not end the job as lost while the install runs. The store reads the database
        clock after locking the row. When the build deadline has passed, renewal also revokes the
        expired credential proof.

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``building``, or another worker took it.
        """
        return self._records.renew_build_deadline(
            build_job_id, worker_identity=worker_identity, time_limit_seconds=time_limit_seconds
        )

    def end_build_job(
        self,
        build_job_id: str,
        *,
        worker_identity: str,
        state: Literal["built", "failed"],
        cause: str | None = None,
        sha256_hex: str | None = None,
        adapter_name: str | None = None,
        adapter_version: str | None = None,
        history_id: str | None = None,
        install_result: Mapping[str, Any] | None = None,
        cause_library: str | None = None,
        cause_library_version: str | None = None,
        cause_address: str | None = None,
        now: datetime | None = None,
    ) -> BuildJob:
        """End a ``building`` job that this worker took, as ``built`` or ``failed``, and return its row.

        ``built`` names the checksum of the adapter file, except for a check, and the result of the
        install that followed: ``install_result`` (the status and the body of the answer of the install,
        or of its refusal) and ``history_id`` when the install wrote a history entry. ``failed`` names its cause code, and the library, its version
        or the address of a package index that the cause names. A failed job changes no active
        version (FR-062).

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``building``, or another worker took it.
        """
        return self._records.end_build_job(
            build_job_id,
            worker_identity=worker_identity,
            state=state,
            cause=cause,
            sha256_hex=sha256_hex,
            adapter_name=adapter_name,
            adapter_version=adapter_version,
            history_id=history_id,
            install_result=install_result,
            cause_library=cause_library,
            cause_library_version=cause_library_version,
            cause_address=cause_address,
            now=now,
        )

    def record_build_install(self, build_job_id: str, *, history_id: str) -> BuildJob:
        """Record the history entry of the install that followed a ``built`` job, and return its row.

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``built``, or holds a history entry already.
        """
        return self._records.record_build_install(build_job_id, history_id=history_id)

    def end_lost_build_jobs(
        self, *, live_workers: Collection[str] | None, grace_seconds: float, now: datetime | None = None
    ) -> tuple[BuildJob, ...]:
        """End each ``building`` job whose worker is not live as ``failed`` with ``adapter-build-worker-lost``.

        ``live_workers`` holds the identifiers of the live workers of the work pool (record 0056), or
        ``None`` when the pool gave no detail of its workers. A job taken less than
        ``grace_seconds`` ago is not ended for a worker that is not live. A job whose deadline
        passed by ``grace_seconds`` is ended whatever the pool reports. No other worker takes a
        lost job (FR-074).
        """
        return self._records.end_lost_build_jobs(live_workers=live_workers, grace_seconds=grace_seconds, now=now)

    def end_waiting_build_job(self, build_job_id: str, *, now: datetime | None = None) -> BuildJob:
        """End one ``waiting`` job as ``failed`` with ``adapter-build-not-taken``, and return its row.

        The Sync API calls it when the orchestrator did not confirm the flow run of the job, so
        that the job cannot run beside the one of an install sent again.

        Raises:
            BuildJobNotFoundError: there is no such job.
            BuildJobStateError: the job is not ``waiting``: a worker took it meanwhile.
        """
        return self._records.end_waiting_build_job(build_job_id, now=now)

    def end_waiting_build_jobs(self, *, limit_seconds: float, now: datetime | None = None) -> tuple[BuildJob, ...]:
        """End each ``waiting`` job requested ``limit_seconds`` ago or more as ``failed`` with ``adapter-build-not-taken``."""
        return self._records.end_waiting_build_jobs(limit_seconds=limit_seconds, now=now)

    def read_adapter_source(self, name: str) -> AdapterSource | None:
        """Return the adapter source with this name, or ``None`` (spec 031, FR-072)."""
        return self._records.read_adapter_source(name)

    def list_adapter_sources(self) -> tuple[AdapterSource, ...]:
        """Return every adapter source, by name in byte order."""
        return self._records.list_adapter_sources()

    def create_adapter_source(  # pylint: disable=too-many-arguments
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterSource:
        """Create an adapter source with its encrypted token, and the secret-safe event, in one transaction.

        Raises:
            AdapterSourceExistsError: an adapter source already has this name.
        """
        return self._records.create_adapter_source(
            name=name,
            address=address,
            token=token,
            actor=actor,
            now=now,
            event_for=_redacted_event_for(event_for, secrets),
        )

    def set_adapter_source_token(  # pylint: disable=too-many-arguments
        self,
        *,
        name: str,
        address: str,
        token: EncryptedValue | None,
        actor: str,
        now: datetime | None = None,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterSource:
        """Replace the token of an adapter source, or remove it with ``token`` ``None``.

        ``address`` is the address the token was encrypted for; the row must still hold it.

        Raises:
            AdapterSourceNotFoundError: no adapter source has this name and this address.
        """
        return self._records.set_adapter_source_token(
            name=name,
            address=address,
            token=token,
            actor=actor,
            now=now,
            event_for=_redacted_event_for(event_for, secrets),
        )

    def delete_adapter_source(
        self,
        *,
        name: str,
        event_for: Callable[[AdapterSource], AuditEvent] | None = None,
        secrets: Sequence[str] = (),
    ) -> AdapterSource:
        """Delete an adapter source, refused while a build job of it is ``waiting`` or ``building`` (FR-072).

        Raises:
            AdapterSourceNotFoundError: no adapter source has this name.
            AdapterSourceInUseError: a build job of the adapter source is in progress; nothing was removed.
        """
        return self._records.delete_adapter_source(name=name, event_for=_redacted_event_for(event_for, secrets))

    def create_adapter_source_build_job(
        self, name: str, job_for: Callable[[AdapterSource], NewBuildJob], *, now: datetime | None = None
    ) -> BuildJob:
        """Record a ``waiting`` build job of the adapter source ``name``, with the address stored with it (FR-061).

        The transaction takes the lock of the adapter source first, as its deletion does, so a
        deletion and a new job never both pass: a deletion that waited sees the new job and is
        refused, and a job that waited finds no adapter source. ``job_for`` builds the job from the
        locked row, so the job copies the address that the row holds at that moment.

        Raises:
            AdapterSourceNotFoundError: no adapter source has this name; nothing was recorded.
            BuildJobExistsError: a job with the identifier exists.
        """
        return self._records.create_adapter_source_build_job(name, job_for, now=now)

    def put_adapter_file(self, adapter_name: str, adapter_version: str, data: bytes) -> str:
        """Store an adapter file under ``adapters/<name>/<version>/<sha256>/file`` and return its SHA-256.

        The key holds the checksum of ``data``, so an object already present at the key holds
        the same bytes and counts as success (research R6).

        Raises:
            AdapterFileKeyError: the name or the version cannot be part of a key.
            AdapterFileStoreError: the object store could not store the file.
        """
        checksum = sha256(data).hexdigest()
        key = adapter_file_key(adapter_name, adapter_version, checksum)
        try:
            self._artifacts.put_object_if_absent(key, data)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # Object providers share no error base; the provider's error can quote an address.
            raise AdapterFileStoreError from None
        return checksum

    def put_source_archive(self, data: bytes) -> str:
        """Store a source archive under ``adapter-sources/<sha256>/archive`` and return its SHA-256.

        The checksum of the archive is its object key (data-model.md, ``adapter_build_jobs``), so an
        object already present at the key holds the same bytes and counts as success.

        Raises:
            AdapterFileStoreError: the object store could not store the archive.
        """
        checksum = sha256(data).hexdigest()
        try:
            self._artifacts.put_object_if_absent(source_archive_key(checksum), data)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # Object providers share no error base; the provider's error can quote an address.
            raise AdapterFileStoreError from None
        return checksum

    def read_source_archive(self, sha256_hex: str, *, limit: int) -> bytes:
        """Return the bytes of a source archive, only when they have the SHA-256 of its key.

        Raises:
            AdapterFileKeyError: the checksum is not 64 lower-case hexadecimal digits.
            AdapterFileUnavailableError: the object is missing, or the object store could not be read.
            AdapterFileTooLargeError: the stored object is larger than ``limit``. Nothing is read.
            AdapterFileChecksumError: the SHA-256 of the object differs from its key.
        """
        key = source_archive_key(sha256_hex)
        try:
            stored = self._artifacts.object_size(key)
            data = None if stored is None or stored > limit else self._artifacts.read_object_bounded(key, limit=stored)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            raise AdapterFileUnavailableError from None
        if stored is None:
            raise AdapterFileUnavailableError
        if stored > limit:
            raise AdapterFileTooLargeError
        if data is None:
            raise AdapterFileUnavailableError
        if sha256(data).hexdigest() != sha256_hex:
            raise AdapterFileChecksumError
        return data

    def read_adapter_file(
        self, adapter_name: str, adapter_version: str, sha256_hex: str, *, size_bytes: int, limit: int
    ) -> bytes:
        """Return the bytes of an adapter file, only when they have the recorded size and SHA-256.

        ``size_bytes`` and ``sha256_hex`` are those of the row. The stored size is checked first,
        so an object of another size is refused without a transfer, and the transfer is bounded
        by ``limit``, as the bounded read of a run artifact is.

        Raises:
            AdapterFileKeyError: the name, the version or the checksum cannot be part of a key.
            AdapterFileUnavailableError: the object is missing, or the object store could not be read.
            AdapterFileTooLargeError: the recorded size is over ``limit``. Nothing is read.
            AdapterFileChecksumError: the size or the SHA-256 of the object differs from the row.
        """
        key = adapter_file_key(adapter_name, adapter_version, sha256_hex)
        if size_bytes > limit:
            raise AdapterFileTooLargeError
        try:
            stored = self._artifacts.object_size(key)
            data = (
                None
                if stored is None or stored != size_bytes
                else self._artifacts.read_object_bounded(key, limit=size_bytes)
            )
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # Object providers share no error base; the provider's error can quote an address.
            raise AdapterFileUnavailableError from None
        if stored is None:
            raise AdapterFileUnavailableError
        if stored != size_bytes:
            raise AdapterFileChecksumError
        if data is None:
            raise AdapterFileUnavailableError
        if len(data) != size_bytes or sha256(data).hexdigest() != sha256_hex:
            raise AdapterFileChecksumError
        return data

    def delete_adapter_file(self, adapter_name: str, adapter_version: str, sha256_hex: str) -> None:
        """Delete the object of an adapter file; an object that is missing already is not an error.

        Raises:
            AdapterFileKeyError: the name, the version or the checksum cannot be part of a key.
            AdapterFileStoreError: the object store could not delete the file.
        """
        key = adapter_file_key(adapter_name, adapter_version, sha256_hex)
        try:
            self._artifacts.delete_object(key)
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            raise AdapterFileStoreError from None

    def record_results(
        self,
        run_id: str,
        results: Mapping[str, Any],
        *,
        secrets: Sequence[str] = (),
    ) -> None:
        """Update retained result evidence without changing the run lifecycle."""
        sanitized = cast("Mapping[str, Any]", _redact_value(_normalize_mapping(results), secrets))
        self._records.record_results(redact(run_id, secrets), sanitized)

    def publish_artifact(
        self,
        run_id: str,
        *,
        artifact_id: str,
        kind: str,
        media_type: str,
        data: bytes,
        visibility: Literal["public", "internal"] = "public",
        secrets: Sequence[str] = (),
    ) -> ArtifactReference:
        """Reserve the immutable reference, publish bytes and manifest, then expose it.

        Internal bytes are stored exactly as given. Redaction rewrites a byte sequence
        wherever it occurs, which inside a binary container corrupts the archive rather
        than protecting anything: no client ever receives these bytes, and their
        integrity is established by stored size and digest before anything parses them.
        """
        if not self._records.exists(run_id):
            msg = f"Cannot publish an artifact for unavailable Sync run ID {run_id!r}"
            raise RunNotFoundError(msg)
        sanitized = data if visibility == "internal" else _redacted_public_bytes(data, media_type, secrets)
        artifact_id = redact(artifact_id, secrets)
        kind = redact(kind, secrets)
        media_type = redact(media_type, secrets)
        digest = sha256(sanitized).hexdigest()
        base = f"runs/{run_id}/artifacts/{artifact_id}/{digest}"
        reference = ArtifactReference(
            artifact_id=artifact_id,
            run_id=run_id,
            kind=kind,
            media_type=media_type,
            digest=digest,
            size=len(sanitized),
            object_key=f"{base}/data",
            manifest_key=f"{base}/manifest.json",
            created_at=datetime.now(timezone.utc),
            visibility=visibility,
        )
        stored = self._records.lookup_artifact_reference(run_id, artifact_id)
        already_marked = False
        if stored.value is None:
            self._records.reserve_artifact(reference)
        else:
            existing, published = stored.value
            if not _same_publication(existing, reference):
                state = "published record" if published else "pending publication"
                msg = f"Artifact {artifact_id!r} has a {state} with different content or metadata; retry rejected"
                raise DuplicateArtifactError(msg)
            reference = existing
            already_marked = published
            publication = self._artifacts.lookup(reference)
            if publication.available:
                if not published:
                    self._records.mark_artifact_published(reference)
                    return reference
                # A fixed internal checkpoint has one writer — the product's own stage —
                # which repeats the publication when it loses the response rather than
                # the write. Reaching here means the request's metadata equals the
                # committed reference and the stored bytes have just been validated
                # complete against it, so this retry is the publication that already
                # succeeded. Any other artifact keeps the conflict: a repeat there is a
                # second author, not a lost answer.
                if _is_fixed_internal_checkpoint(reference):
                    return reference
                msg = f"Artifact {artifact_id!r} is already published on run {run_id!r}"
                raise DuplicateArtifactError(msg)
            if publication.reason != "manifest-unavailable":
                msg = f"Artifact {artifact_id!r} has an incomplete publication that cannot be resumed: {publication.reason}"
                raise ArtifactUnavailableError(msg)
        self._artifacts.publish(reference, sanitized)
        if not already_marked:
            self._records.mark_artifact_published(reference)
        return reference

    def lookup_configuration_baseline(self, config_id: str) -> LookupResult[ConfigurationBaseline]:
        """Return one configuration's durable source-count and full-extract reference."""
        return self._records.lookup_configuration_baseline(config_id)

    def write_bootstrap_record(
        self, sync_version: str, work_pool: str, *, completed_at: datetime | None = None
    ) -> BootstrapRecord:
        """Record the Sync version and work pool the bootstrap set up, replacing a record of another one.

        The bootstrap calls this as its last step. The Sync API and the worker read the record
        with `read_bootstrap_record` before they start (spec 018 FR-007b). A record that already
        names this version and work pool is left as it is, with its first completion time, so
        a repeated bootstrap changes nothing (FR-010). Returns the record as this call asked it
        to be written.
        """
        record = BootstrapRecord(
            sync_version=sync_version,
            work_pool=work_pool,
            completed_at=completed_at or datetime.now(timezone.utc),
        )
        self._records.write_bootstrap_record(record)
        return record

    def lookup_artifact(self, run_id: str, artifact_id: str) -> LookupResult[bytes]:
        """Resolve only a published, public, run-owned reference, with explicit unavailability."""
        return self._resolve_artifact(run_id, artifact_id, visibility="public")

    def lookup_internal_artifact(
        self, run_id: str, artifact_id: str, *, limit: int = MAX_BUNDLE_BYTES
    ) -> LookupResult[bytes]:
        """Resolve one of the product's own internal artifacts for a later stage."""
        stored = self._internal_reference(run_id, artifact_id)
        if stored.value is None:
            return LookupResult(value=None, reason=stored.reason)
        reference = stored.value[0]
        # The committed reference already records the size, so an oversized artifact is
        # refused here without the provider being contacted at all.
        if reference.size > limit:
            return LookupResult(value=None, reason="artifact-too-large")
        return self._artifacts.read_bounded(reference, limit=limit)

    def lookup_internal_reference(self, run_id: str, artifact_id: str) -> LookupResult[ArtifactReference]:
        """Return the committed internal reference, which is a stage's bundle evidence."""
        stored = self._internal_reference(run_id, artifact_id)
        if stored.value is None:
            return LookupResult(value=None, reason=stored.reason)
        return LookupResult(value=stored.value[0])

    def _resolve_artifact(
        self, run_id: str, artifact_id: str, *, visibility: Literal["public", "internal"]
    ) -> LookupResult[bytes]:
        stored = (
            self._internal_reference(run_id, artifact_id)
            if visibility == "internal"
            else self._public_reference(run_id, artifact_id)
        )
        if stored.value is None:
            return LookupResult(value=None, reason=stored.reason)
        return self._artifacts.lookup(stored.value[0])

    def _public_reference(self, run_id: str, artifact_id: str) -> LookupResult[tuple[ArtifactReference, bool]]:
        if not self._records.exists(run_id):
            return LookupResult(value=None, reason="run-not-found")
        stored = self._records.lookup_artifact_reference(run_id, artifact_id, visibility="public")
        if stored.value is None:
            return LookupResult(value=None, reason=stored.reason)
        if not stored.value[1]:
            return LookupResult(value=None, reason="artifact-publication-incomplete")
        return stored

    def _internal_reference(self, run_id: str, artifact_id: str) -> LookupResult[tuple[ArtifactReference, bool]]:
        if not self._records.exists(run_id):
            return LookupResult(value=None, reason="run-not-found")
        stored = self._records.lookup_artifact_reference(run_id, artifact_id, visibility="internal")
        if stored.value is None:
            return LookupResult(value=None, reason=stored.reason)
        if not stored.value[1]:
            return LookupResult(value=None, reason="artifact-publication-incomplete")
        return stored

    def finish_run(
        self,
        run_id: str,
        *,
        phase: str,
        outcome: str,
        summary: Mapping[str, Any],
        results: Mapping[str, Any],
        secrets: Sequence[str] = (),
    ) -> None:
        """Finish a run when artifacts are available, or retain a safe failed terminal state."""
        run = self.lookup_run(run_id)
        if run.value is None:
            msg = f"Sync run ID {run_id!r} is unavailable"
            raise RunNotFoundError(msg)
        if outcome != "failed" and self._records.has_pending_artifacts(run_id):
            msg = f"Sync run ID {run_id!r} has an incomplete artifact publication"
            raise ArtifactUnavailableError(msg)
        for reference in run.value.artifact_refs:
            result = self._artifacts.lookup(reference)
            if not result.available:
                msg = f"Artifact {reference.artifact_id!r} is unavailable: {result.reason}"
                raise ArtifactUnavailableError(msg)
        sanitized_summary = cast(
            "Mapping[str, Any]",
            _redact_value(_normalize_mapping(summary), secrets),
        )
        sanitized_results = cast(
            "Mapping[str, Any]",
            _redact_value(_normalize_mapping(results), secrets),
        )
        self._records.finish(
            run_id,
            phase=redact(phase, secrets),
            outcome=redact(outcome, secrets),
            finished_at=datetime.now(timezone.utc),
            summary=sanitized_summary,
            results=sanitized_results,
        )


def local_product_projection(cache_location: Path) -> ProductProjection:
    """Build the SQLite/filesystem profile at an explicit, cwd-independent root."""
    root = cache_location.expanduser()
    if not root.is_absolute():
        msg = f"cache_location must be absolute after user expansion, got {str(cache_location)!r}"
        raise ValueError(msg)
    return ProductProjection(SQLiteRunStore(root / "product-records.sqlite3"), FileArtifactStore(root / "artifacts"))


def production_product_projection(
    *,
    connect: Callable[[], DBAPIConnection],
    s3_client: S3Client,
    bucket: str,
    prefix: str = "infrahub-sync",
) -> ProductProjection:
    """Build the PostgreSQL/S3-compatible profile from production clients."""
    return ProductProjection(
        PostgreSQLRunStore(connect),
        S3ArtifactStore(s3_client, bucket=bucket, prefix=prefix),
    )


def read_bootstrap_record(connection: DBAPIConnection) -> BootstrapRecord | None:
    """Return the bootstrap record, or None when there is none, on a plain connection.

    This runs no schema initialization and no column migration, so a process that refuses to
    start after this read has changed nothing in the database. A database in which the table
    does not exist (SQLite's "no such table", PostgreSQL's `undefined_table`) holds no record.
    The read is rolled back in every case, so the connection is not left in an aborted
    transaction. The caller owns the connection and closes it.
    """
    cursor = connection.cursor()
    try:
        cursor.execute(_SELECT_BOOTSTRAP_RECORD)
        row = cursor.fetchone()
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # DB-API drivers share no error base; only an absent table means "no record".
        connection.rollback()
        if _is_undefined_table_error(exc):
            return None
        raise
    finally:
        cursor.close()
    connection.rollback()
    if row is None:
        return None
    return BootstrapRecord.model_validate({"sync_version": row[0], "work_pool": row[1], "completed_at": row[2]})


def _is_undefined_table_error(exc: BaseException) -> bool:
    if isinstance(exc, sqlite3.OperationalError):
        return "no such table" in str(exc).lower()
    return _sqlstate(exc) == _POSTGRESQL_UNDEFINED_TABLE_CODE


def _side_read_column(side: str) -> str:
    """The column that stores `side`'s read document; refuses any other side name."""
    # Compared, not looked up: `side` comes from a caller and may be any string.
    column = next((column for name, column in _SIDE_READ_COLUMNS.items() if name == side), None)
    if column is None:
        msg = f"unknown read side {side!r}; expected 'source' or 'destination'"
        raise ValueError(msg)
    return column


def _check_side_read_document(side: str, document: Mapping[str, Any]) -> None:
    """Refuse a read document that holds a field or a value the read state does not allow.

    The error names the side and the field, never the value, because a refused value may be
    an exception message or a secret.
    """
    if not isinstance(document, Mapping):
        msg = f"the {side} read document is not a mapping"
        raise ValueError(msg)  # noqa: TRY004 - one error type for every refused document
    for key in document:
        if not isinstance(key, str) or key not in _SIDE_READ_FIELDS:
            msg = f"the {side} read document holds a field that is not allowed"
            raise ValueError(msg)
    for key, value in document.items():
        if not _side_read_value_allowed(key, value):
            msg = f"the {side} read document has a value for {key!r} that is not allowed"
            raise ValueError(msg)
    if "state" not in document:
        msg = f"the {side} read document has no 'state'"
        raise ValueError(msg)


def _side_read_value_allowed(key: str, value: Any) -> bool:
    """Whether `value` is an allowed value for the read-document field `key`."""
    if key == "state":
        return isinstance(value, str) and value in _SIDE_READ_STATES
    if key == "nodes_by_kind":
        return isinstance(value, Mapping) and all(
            isinstance(kind, str) and isinstance(count, int) and not isinstance(count, bool) and count >= 0
            for kind, count in value.items()
        )
    if value is None or not isinstance(value, str):
        return value is None
    if key == "read_mode":
        return value in _SIDE_READ_MODES
    if key == "error_class":
        return len(value) <= _SIDE_READ_ERROR_CLASS_MAX_LENGTH and value.isidentifier()
    return _is_iso_timestamp(value)


def _check_plan_step_document(document: Mapping[str, Any]) -> None:
    """Refuse a plan step document that holds a key or a value the plan step does not allow.

    The document holds `parts`, a mapping of part names to `started_at` and an optional
    `ended_at`, each an ISO 8601 time with a time zone, and an optional `running` that names a
    part that started and has not ended. The error names the key, never the value, because a
    refused value may be an exception message or a secret (FR-021).
    """
    if not isinstance(document, Mapping):
        msg = "the plan step document is not a mapping"
        raise ValueError(msg)  # noqa: TRY004 - one error type for every refused document
    if any(not isinstance(key, str) or key not in _PLAN_STEP_FIELDS for key in document):
        msg = "the plan step document holds a key that is not allowed"
        raise ValueError(msg)
    parts = document.get("parts")
    if not isinstance(parts, Mapping):
        msg = "the plan step document has no 'parts' mapping"
        raise ValueError(msg)  # noqa: TRY004 - one error type for every refused document
    for name, part in parts.items():
        if not isinstance(name, str) or name not in _PLAN_STEP_PARTS:
            msg = "the plan step document names a part that is not allowed"
            raise ValueError(msg)
        _check_plan_step_part(name, part)
    if "running" in document:
        running = document["running"]
        if not isinstance(running, str) or running not in _PLAN_STEP_PARTS:
            msg = "the plan step document has a value for 'running' that is not allowed"
            raise ValueError(msg)
        if running not in parts or "ended_at" in parts[running]:
            msg = f"the plan step document names {running!r} as running, but that part did not start or has ended"
            raise ValueError(msg)


def _check_plan_step_part(name: str, part: Any) -> None:
    """Refuse one part entry of a plan step document; the error names the part, never a value."""
    if not isinstance(part, Mapping):
        msg = f"the plan step document has a {name!r} part that is not a mapping"
        raise ValueError(msg)  # noqa: TRY004 - one error type for every refused document
    if any(not isinstance(key, str) or key not in _PLAN_STEP_PART_FIELDS for key in part):
        msg = f"the plan step document has a {name!r} part that holds a key that is not allowed"
        raise ValueError(msg)
    if "started_at" not in part:
        msg = f"the plan step document has a {name!r} part with no 'started_at'"
        raise ValueError(msg)
    for key, value in part.items():
        if not isinstance(value, str) or not _is_aware_iso_timestamp(value):
            msg = f"the plan step document has a value for {name!r} {key!r} that is not allowed"
            raise ValueError(msg)


def _is_aware_iso_timestamp(value: str) -> bool:
    """Whether `value` is an ISO 8601 timestamp with a time zone."""
    try:
        return datetime.fromisoformat(value).utcoffset() is not None
    except ValueError:
        return False


def _is_iso_timestamp(value: str) -> bool:
    """Whether `value` is an ISO 8601 timestamp, the form of `started_at` and `ended_at`."""
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _json(value: Any) -> str:
    return canonical_json_bytes(value).decode()


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _unavailable_configuration(config_id: str) -> str:
    """Return the message of a version request for a configuration that does not exist."""
    return f"Cannot add a version to unavailable configuration ID {config_id!r}"


def _now(value: datetime | None) -> datetime:
    """Return the caller's time, or the current time in UTC when the caller gives none."""
    return datetime.now(timezone.utc) if value is None else value


def _utc_iso(value: datetime) -> str:
    """Format an aware timestamp in UTC, so that stored text order equals time order.

    ``started_at`` and ``finished_at`` are ranked as text (run lists, the most recently
    applied run). An injected clock that is not UTC would otherwise break that order.
    """
    return value.astimezone(timezone.utc).isoformat()


def _execution_timestamp_microseconds(value: str) -> int:
    """Convert one persisted aware ISO timestamp to a comparable integer."""
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        msg = "persisted execution timestamps must include a timezone"
        raise ValueError(msg)
    elapsed = parsed.astimezone(timezone.utc) - _UNIX_EPOCH
    return ((elapsed.days * 86400) + elapsed.seconds) * 1_000_000 + elapsed.microseconds


def _is_canonical_uuid(value: str) -> bool:
    """Accept only a canonical UUID string, never a non-canonical spelling."""
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _approval_columns(approval: RunApproval | None) -> tuple[str | None, str | None, str | None, str | None]:
    """Return the four stored ``product_runs`` approval columns for ``approval``."""
    if approval is None:
        return None, None, None, None
    return approval.approved_by, _utc_iso(approval.approved_at), approval.plan_checksum, approval.reason


def _stored_apply_progress(value: str | None, *, run_id: str) -> ApplyProgress | None:
    """Parse the stored progress marker; a value that does not parse reads as ``None``.

    The marker is a progress report, so a damaged value must not stop a run from being read.
    The warning names the run and the error class, never the stored text.
    """
    if value is None:
        return None
    try:
        return ApplyProgress.model_validate_json(value)
    except ValidationError as exc:
        logger.warning(
            "Ignoring an unreadable apply-progress column: run_id=%s error=%s",
            run_id,
            type(exc).__name__,
        )
        return None


def _stored_side_read(value: str | None, *, run_id: str, column: str) -> dict[str, Any] | None:
    """Parse one stored side-read column; a value that is not a JSON object reads as ``None``.

    A side's read state is a progress report, so a damaged value must not stop a run from being
    read. The warning names the run, the column and the error class, never the stored text.
    """
    return _stored_json_object(value, run_id=run_id, column=column, label="side-read")


def _stored_plan_step(value: str | None, *, run_id: str) -> dict[str, Any] | None:
    """Parse the stored plan step column; a value that is not a JSON object reads as ``None``.

    The timings are a progress report, so a damaged value must not stop a run from being read
    (FR-019). The response derivation checks each key again before it returns a part.
    """
    return _stored_json_object(value, run_id=run_id, column="plan_step", label="plan-step")


def _stored_json_object(value: str | None, *, run_id: str, column: str, label: str) -> dict[str, Any] | None:
    """Parse one stored JSON-object column; the warning names the run, the column and the error class only."""
    if value is None:
        return None
    try:
        document = json.loads(value)
    except (json.JSONDecodeError, TypeError) as exc:
        logger.warning(
            "Ignoring an unreadable %s column: run_id=%s column=%s error=%s",
            label,
            run_id,
            column,
            type(exc).__name__,
        )
        return None
    if not isinstance(document, dict):
        logger.warning(
            "Ignoring a %s column that is not a JSON object: run_id=%s column=%s type=%s",
            label,
            run_id,
            column,
            type(document).__name__,
        )
        return None
    return document


def _run_from_rows(
    row: Sequence[Any],
    references: Sequence[Sequence[Any]],
    links: Sequence[Sequence[Any]],
    service_audit_links: Sequence[Sequence[Any]],
) -> ProductRun:
    audit_links = tuple(dict.fromkeys((*json.loads(row[4]), *(str(item[0]) for item in service_audit_links))))
    return ProductRun.model_validate(
        {
            "run_id": row[0],
            "operation": row[1],
            "configuration_reference": row[2],
            "actor": row[3],
            "audit_links": audit_links,
            "started_at": row[5],
            "finished_at": row[6],
            "phase": row[7],
            "outcome": row[8],
            "summary": json.loads(row[9]),
            "results": json.loads(row[10]),
            "config_id": row[11],
            "registry_version": row[12],
            "package_checksum": row[13],
            # SQLite stores a BOOLEAN column as 0/1; PostgreSQL returns a bool.
            "reconciliation_required": bool(row[14]),
            "destination_branch": row[15],
            "approval": RunApproval.from_columns(row[16], row[17], row[18], row[19]),
            "trigger_type": row[20],
            "schedule_id": row[21],
            "scheduled_start_at": row[22],
            "artifact_refs": [_reference_from_row(item).model_dump() for item in references],
            "prefect_executions": [
                {
                    "flow_run_id": item[1],
                    "deployment_id": item[2],
                    "purpose": item[3],
                    "attempt": item[4],
                    "last_observed_state": item[5],
                    "last_observed_at": item[6],
                    "submitted_at": item[7],
                    "claimed_at": item[8],
                    "claiming_worker_id": item[9],
                    "stalled_at": item[10],
                    "cancellation_requested_at": item[11],
                    "cancellation_recovery_deadline_at": item[12],
                    "cancellation_receipt_id": item[13],
                    "cancellation_acknowledged_at": item[14],
                    "terminal_at": item[15],
                    "terminal_state": item[16],
                    "terminal_outcome": item[17],
                    "source_read": _stored_side_read(item[19], run_id=row[0], column="source_read"),
                    "destination_read": _stored_side_read(item[20], run_id=row[0], column="destination_read"),
                    "apply_progress": _stored_apply_progress(item[21], run_id=row[0]),
                    "plan_step": _stored_plan_step(item[22], run_id=row[0]),
                }
                for item in links
            ],
        }
    )


_ScheduledRunVerdict = Literal["succeeded", "failed", "unchanged"]


def _scheduled_run_verdict(
    terminal_state: str,
    terminal_outcome: str,
    writeback: ExecutionWriteback | None = None,
    flow_run_id: str | None = None,
) -> _ScheduledRunVerdict:
    """Say how the end of an execution counts for its schedule's failed runs in a row (FR-032).

    A run that ends as failed, interrupted or ambiguous counts as failed. A run that succeeds,
    or that ends with no change, sets the count to zero. A run that stopped for a review of
    records left out is a completed stage that gives back its write admission; it changes
    nothing, and neither does a cancelled or an abandoned execution.

    A ``sync`` refused for its adapter (``adapter_unavailable``, spec 031) changes nothing
    either: it neither counts as failed nor sets the count to zero. Its failure record is in
    the results of ``writeback`` and names ``flow_run_id``, the execution that ends.
    """
    if (
        flow_run_id is not None
        and isinstance(writeback, ExecutionFinishWriteback)
        and sync_adapter_refusal(writeback.results, flow_run_id) is not None
    ):
        return "unchanged"
    if (terminal_state, terminal_outcome) == ("completed", "succeeded"):
        stopped_for_review = isinstance(writeback, ExecutionFinishWriteback) and writeback.release_write_admission
        return "unchanged" if stopped_for_review else "succeeded"
    if terminal_outcome in {"failed", "ambiguous"}:
        return "failed"
    return "unchanged"


def _merged_events(event: AuditEvent | None, events: Sequence[AuditEvent]) -> tuple[AuditEvent, ...]:
    """Return the single ``event`` of a call, if any, followed by its ``events``."""
    return (*(() if event is None else (event,)), *events)


def _schedule_values(schedule: ScheduleRecord) -> tuple[Any, ...]:
    """Return the values of one schedule row, in the order of ``_SCHEDULE_COLUMNS``; times are in UTC."""

    def when(value: datetime | None) -> str | None:
        return None if value is None else _utc_iso(value)

    return (
        schedule.schedule_id,
        schedule.name,
        schedule.config_id,
        schedule.registry_version,
        schedule.cron,
        schedule.timezone,
        schedule.operation,
        schedule.write_target or "",
        schedule.write_when_left_out,
        schedule.left_out_set_by,
        when(schedule.left_out_set_at),
        schedule.overlap_policy,
        schedule.start_late_by_at_most_seconds,
        schedule.state,
        schedule.state_reason,
        schedule.owner,
        schedule.consecutive_failures,
        when(schedule.last_start_at),
        schedule.prefect_schedule_id,
        schedule.prefect_synced,
        when(schedule.waiting_start_at),
        # Stored as UTC so that text order equals time order when schedules are listed.
        _utc_iso(schedule.created_at),
        _utc_iso(schedule.updated_at),
    )


_SCHEDULE_FIELDS = tuple(name.strip() for name in _SCHEDULE_COLUMNS.split(","))


def _schedule_from_row(row: Sequence[Any]) -> ScheduleRecord:
    values = dict(zip(_SCHEDULE_FIELDS, row, strict=True))
    values["write_target"] = values["write_target"] or None
    return ScheduleRecord.model_validate(values)


def _automatic_resume_values(record: AutomaticResume) -> tuple[Any, ...]:
    return (
        record.run_id,
        record.interrupted_flow_run_id,
        record.cause,
        record.worker_name,
        record.state,
        record.decision,
        record.reason,
        None if record.reason_detail is None else _json(record.reason_detail),
        record.operations_not_checked,
        record.start_after,
        record.check_flow_run_id,
        record.resume_flow_run_id,
        _utc_iso(record.decided_at),
        _utc_iso(record.updated_at),
    )


def _automatic_resume_column_value(record: AutomaticResume, name: str) -> Any:
    """Return the stored form of one field of ``record``, as ``_automatic_resume_values`` writes it."""
    return _automatic_resume_values(record)[_AUTOMATIC_RESUME_FIELDS.index(name)]


def _automatic_resume_from_row(row: Sequence[Any]) -> AutomaticResume:
    values = dict(zip(_AUTOMATIC_RESUME_FIELDS, row, strict=True))
    if values["reason_detail"] is not None:
        values["reason_detail"] = _JSON_MAPPING_ADAPTER.validate_json(str(values["reason_detail"]))
    return AutomaticResume.model_validate(values)


def _schedule_branch_from_row(row: Sequence[Any]) -> ScheduleBranch:
    return ScheduleBranch.model_validate(
        {
            "run_id": row[0],
            "schedule_id": row[1],
            "branch": row[2],
            "proposed_change_id": row[3],
            "state": row[4],
            "replaced_by_run_id": row[5],
            "created_at": row[6],
        }
    )


def _start_has_run_message(schedule_id: str, scheduled_start_at: datetime, run_id: str) -> str:
    return f"the start {_utc_iso(scheduled_start_at)} of schedule {schedule_id!r} already has the Sync run {run_id!r}"


def _refuse_stale_decision(schedule: ScheduleRecord, decision: ScheduledStartDecision) -> None:
    """Raise `ScheduleChangedError` when a decision on a start was made from another state of the schedule.

    The decision names the ``last_start_at`` and ``waiting_start_at`` it was made from, so no
    missed start is recorded twice, and the ``updated_at``, so a change of the cadence, the
    left-out setting or the overlap policy saved after the read is not admitted under the
    earlier settings. The caller decides again from the stored schedule.
    """
    if (decision.last_start_at, decision.waiting_start_at) != (schedule.last_start_at, schedule.waiting_start_at):
        msg = f"schedule {schedule.schedule_id!r} recorded another start after the decision was made"
        raise ScheduleChangedError(msg)
    if decision.schedule_updated_at is not None and decision.schedule_updated_at != schedule.updated_at:
        msg = f"schedule {schedule.schedule_id!r} changed after the decision was made"
        raise ScheduleChangedError(msg)


def _scheduled_start_receipt(run: ProductRun, flow_run_id: str, now: datetime) -> MutationReceipt:
    """Build the receipt of a scheduled run, already accepted (spec 021 data-model.md).

    The key digest and the request fingerprint come from the schedule and the start time
    only, so a second attempt of one start builds the same key.
    """
    assert run.schedule_id is not None
    assert run.scheduled_start_at is not None
    assert run.actor is not None
    start = _utc_iso(run.scheduled_start_at)
    receipt_id = f"m-{uuid4().hex}"
    identity = {"schedule_id": run.schedule_id, "scheduled_start_at": start}
    return MutationReceipt(
        receipt_id=receipt_id,
        actor=run.actor,
        key_digest=sha256(f"schedule:{run.schedule_id}:{start}".encode()).hexdigest(),
        operation=run.operation,
        request_fingerprint=sha256(canonical_json_bytes(identity)).hexdigest(),
        reason=None,
        resource_id=run.run_id,
        run_id=run.run_id,
        prefect_key=sha256(f"infrahub-sync:{receipt_id}".encode()).hexdigest(),
        state="accepted",
        response_status=_SCHEDULED_START_STATUS,
        response_body={"run": {"run_id": run.run_id}, **identity},
        flow_run_id=flow_run_id,
        created_at=now,
        updated_at=now,
    )


def _schedule_stopped_event(schedule: ScheduleRecord, run_id: str, created_at: datetime) -> AuditEvent:
    """Build the event of a schedule that stopped because its fifth run in a row failed.

    The event names the run, the owner's account, the configuration, its version and the
    schedule, as every schedule event does (spec 021 contracts/events.md).
    """
    return AuditEvent(
        event_id=f"a-{uuid4().hex}",
        run_id=run_id,
        actor=schedule.owner,
        operation=SCHEDULE_START_OPERATION,
        reason=None,
        outcome="repeated-failures",
        created_at=created_at,
        event_type=SCHEDULE_STOPPED_EVENT_TYPE,
        config_id=schedule.config_id,
        registry_version=schedule.registry_version,
        related=(
            RelatedResource(kind="account", id=schedule.owner),
            RelatedResource(kind="config", id=schedule.config_id),
            RelatedResource(kind="config_version", id=f"{schedule.config_id}@{schedule.registry_version}"),
            RelatedResource(kind="schedule", id=schedule.schedule_id),
        ),
    )


def _redacted_schedule(schedule: ScheduleRecord, secrets: Sequence[str]) -> ScheduleRecord:
    """Return ``schedule`` with every configured secret removed from the text a caller supplies."""
    values = schedule.model_dump()
    if secrets:
        for field in ("name", "cron", "timezone", "owner", "left_out_set_by"):
            if values[field] is not None:
                values[field] = redact(values[field], secrets)
    # Validated again also with no secret, so a copy made with an update cannot store a record
    # that the model refuses.
    return ScheduleRecord.model_validate(values)


def _receipt_values(receipt: MutationReceipt) -> tuple[Any, ...]:
    return (
        receipt.receipt_id,
        receipt.actor,
        receipt.key_digest,
        receipt.operation,
        receipt.target_run_id,
        receipt.request_fingerprint,
        receipt.reason,
        receipt.resource_kind,
        receipt.resource_id,
        receipt.run_id,
        receipt.prefect_key,
        receipt.state,
        receipt.response_status,
        None if receipt.response_body is None else _json(receipt.response_body),
        receipt.flow_run_id,
        receipt.created_at.isoformat(),
        receipt.updated_at.isoformat(),
    )


def _receipt_from_row(row: Sequence[Any]) -> MutationReceipt:
    return MutationReceipt.model_validate(
        {
            "receipt_id": row[0],
            "actor": row[1],
            "key_digest": row[2],
            "operation": row[3],
            "target_run_id": row[4],
            "request_fingerprint": row[5],
            "reason": row[6],
            "resource_kind": row[7],
            "resource_id": row[8],
            "run_id": row[9],
            "prefect_key": row[10],
            "state": row[11],
            "response_status": row[12],
            "response_body": None if row[13] is None else json.loads(row[13]),
            "flow_run_id": row[14],
            "created_at": row[15],
            "updated_at": row[16],
        }
    )


def _releases_write_admission(writeback: ExecutionFinishWriteback, terminal_state: str, terminal_outcome: str) -> bool:
    """Answer whether a finish writeback gives back the run's write admission.

    The writeback must ask for the release, and the run record it commits must show that no
    operation was dispatched: a succeeded verdict, the `planned` phase, and no applied
    operation in the summary or the results. The SQL statement adds the last two conditions:
    the admission is a `sync`'s, and the run does not require reconciliation.
    """
    return (
        writeback.release_write_admission
        and (terminal_state, terminal_outcome) == ("completed", "succeeded")
        and writeback.phase == "planned"
        and not writeback.summary.get("applied_operations")
        and not writeback.results.get("applied_operations")
    )


def _removed_own_branch(writeback: ExecutionFinishWriteback, terminal_state: str, terminal_outcome: str) -> bool:
    """Answer whether a succeeded finish writeback says that a run with branch review deleted its branch."""
    entry = writeback.results.get("branch_review")
    return (
        (terminal_state, terminal_outcome) == ("completed", "succeeded")
        and isinstance(entry, Mapping)
        and entry.get("branch_state") == "removed"
    )


def _run_execution_conflict_response(run_id: str, receipt_id: str) -> dict[str, Any]:
    """The one refusal a losing plan/verify/apply/sync reservation stores on its receipt."""
    return {
        "error": {
            "code": _RUN_EXECUTION_CONFLICT,
            "message": _RUN_EXECUTION_CONFLICT_MESSAGE,
            "status": 409,
            "run_id": run_id,
            "mutation_id": receipt_id,
        }
    }


def _resume_refusal_response(code: str, message: str, run_id: str, receipt_id: str) -> dict[str, Any]:
    """The refusal a ``resume`` reservation stores on its receipt (spec 016, contracts/http-api.md)."""
    return {
        "error": {
            "code": code,
            "message": message,
            "status": 409,
            "run_id": run_id,
            "mutation_id": receipt_id,
        }
    }


def run_apply_progress(run: ProductRun) -> ApplyProgress | None:
    """Return the run's position: the highest saved progress marker over all its write executions.

    A resume stopped before its first save has no marker of its own, so taking the latest
    write execution's marker would show no progress; the highest position over every
    ``apply``, ``sync`` and ``resume`` execution is the run's position (spec 016, critique
    E2). Position 0 is a real position. Returns ``None`` when no write execution saved one.
    """
    markers = [
        link.apply_progress
        for link in run.prefect_executions
        if link.purpose in WRITE_PURPOSES and link.apply_progress is not None
    ]
    if not markers:
        return None
    return max(markers, key=lambda marker: (marker.position, marker.saved_at))


def _cancellation_ambiguous_response(run_id: str, receipt_id: str) -> dict[str, Any]:
    """The answer to cancelling a claimed write: terminal, and possibly already written."""
    return {
        "error": {
            "code": "cancellation-ambiguous",
            "message": (
                "the cancelled write may already have reached the destination; inspect it and create a new plan run"
            ),
            "status": 409,
            "run_id": run_id,
            "mutation_id": receipt_id,
        }
    }


def _cancellation_terminal_response(run_id: str, receipt_id: str) -> dict[str, Any]:
    return {
        "error": {
            "code": "execution-terminal",
            "message": "the service execution is already terminal",
            "status": 409,
            "run_id": run_id,
            "mutation_id": receipt_id,
        }
    }


def _cancellation_unconfirmed_response(run_id: str, receipt_id: str) -> dict[str, Any]:
    return {
        "error": {
            "code": "cancellation-unconfirmed",
            "message": "Prefect did not confirm cancellation before the recovery deadline",
            "status": 503,
            "run_id": run_id,
            "mutation_id": receipt_id,
        }
    }


# Event fields this module or the clock writes, never caller text, so no secret can be in them.
# Redacting them could only break their validation: a secret such as `infrahub` would turn the
# event type into text the type pattern refuses, and fail the decision the event is saved with.
_EVENT_FIXED_FIELDS = frozenset({"event_id", "event_type", "created_at", "registry_version"})
# The text keys of an event's ``details`` that are redacted. Its start times, its counts and
# the run it names are computed by Sync, and redacting one could only break its validation.
_EVENT_DETAILS_TEXT_KEYS = frozenset({"branch", "proposed_change_id", "cause"})


def _redact_event(event: AuditEvent, secrets: Sequence[str]) -> AuditEvent:
    """Return ``event`` with every configured secret removed from its caller-supplied values."""
    ordered = redaction_order(secrets)
    values = event.model_dump(mode="json")
    details = values.pop("details")
    redacted = {
        name: value if name in _EVENT_FIXED_FIELDS else _redact_ordered_value(value, ordered, numbers=False)
        for name, value in values.items()
    }
    if details is not None:
        redacted["details"] = {
            key: _redact_ordered_value(value, ordered, numbers=False) if key in _EVENT_DETAILS_TEXT_KEYS else value
            for key, value in details.items()
        }
        if details.get("changes") is not None:
            # The text values of a changed setting, such as a cadence or a time zone, are
            # redacted as the stored schedule is; the setting's name and the numbers are not.
            redacted["details"]["changes"] = [
                {
                    **change,
                    **{
                        side: _redact_ordered_value(change[side], ordered, numbers=False)
                        for side in ("before", "after")
                        if isinstance(change[side], str)
                    },
                }
                for change in details["changes"]
            ]
    return AuditEvent.model_validate(redacted)


def _redacted_event(event: AuditEvent | None, secrets: Sequence[str]) -> AuditEvent | None:
    return None if event is None else _redact_event(event, secrets)


_Subject = TypeVar("_Subject")


def _redacted_event_for(
    event_for: Callable[[_Subject], AuditEvent] | None, secrets: Sequence[str]
) -> Callable[[_Subject], AuditEvent] | None:
    """Wrap a builder of an event, such as a stored credential's, so that the event it builds is secret-safe."""
    if event_for is None:
        return None
    return lambda subject: _redact_event(event_for(subject), secrets)


def _redacted_change_event_for(
    event_for: Callable[[AdapterVersionChange], AuditEvent] | None, secrets: Sequence[str]
) -> Callable[[AdapterVersionChange], AuditEvent] | None:
    """Wrap a builder of an adapter version's event so that the event it builds is secret-safe."""
    if event_for is None:
        return None
    return lambda change: _redact_event(event_for(change), secrets)


def _redacted_action_event_for(
    event_for: Callable[[AdapterAction], AuditEvent] | None, secrets: Sequence[str]
) -> Callable[[AdapterAction], AuditEvent] | None:
    """Wrap a builder of the event of an install or an activation so that the event it builds is secret-safe."""
    if event_for is None:
        return None
    return lambda action: _redact_event(event_for(action), secrets)


def _redacted_source(source: InstallSource, secrets: Sequence[str]) -> InstallSource:
    """Return the source of an install with every value in ``secrets`` redacted from its copies."""
    if not secrets:
        return source
    return replace(source, details={key: _redact_value(value, secrets) for key, value in source.details.items()})


def _active_ref(active: ActiveVersion) -> AdapterVersionRef:
    """Return the adapter name and the version of an active version."""
    return AdapterVersionRef(name=active.adapter_name, version=active.adapter_version)


def _install_outcome(change: AdapterVersionChange) -> Literal["registered", "restored", "unchanged"]:
    """Return what an install did to the row of its version; a registration never removes a row."""
    if change.outcome == "removed":
        msg = "a registration of an adapter version removed its row"
        raise RuntimeError(msg)
    return change.outcome


@dataclass(frozen=True)
class _ActivationRequest:  # pylint: disable=too-many-instance-attributes
    """What a transaction that makes a version active records besides the version (``_make_active``)."""

    action: Literal["install", "activate", "start"]
    outcome: Literal["registered", "restored", "unchanged"]
    actor: str
    reason: str
    source: InstallSource
    declarations: DeclarationSource
    secrets: Sequence[str]
    now: datetime
    event_for: Callable[[AdapterAction], AuditEvent] | None
    expired_event_for: Callable[[AdapterVersionChange], AuditEvent] | None


_CONFIGURATION_VERSION_INVALID = "configuration-version-invalid"
_CONFIGURATION_VERSION_INVALID_MESSAGE = "the registered configuration version is invalid"


def _unreadable_version_finding(code: str, message: str) -> ValidationFinding:
    """Return the error finding of a stored version that this Sync cannot read as a package."""
    return ValidationFinding(code=code, severity="error", location="", message=message)


def _required_row(row: Sequence[Any] | None) -> Sequence[Any]:
    if row is None:
        msg = "a configuration version disappeared while its transaction held the lock of its configuration"
        raise RuntimeError(msg)
    return row


_ADAPTER_FILE_NAME = re.compile(ADAPTER_NAME_PATTERN)
_ADAPTER_FILE_SHA256 = re.compile(SHA256_PATTERN)
# The characters of a normalized version: digits, lower-case letters, and ``.``, ``+`` and ``!``.
_ADAPTER_FILE_VERSION = re.compile(r"^[0-9a-z.+!]+$")


def source_archive_key(sha256_hex: str) -> str:
    """Return the key of a source archive below the prefix of the store: ``adapter-sources/<sha256>/archive``.

    Raises:
        AdapterFileKeyError: the checksum is not 64 lower-case hexadecimal digits.
    """
    if _ADAPTER_FILE_SHA256.fullmatch(sha256_hex) is None:
        msg = "a source archive is named by its SHA-256 checksum"
        raise AdapterFileKeyError(msg)
    return f"adapter-sources/{sha256_hex}/archive"


def adapter_file_key(adapter_name: str, adapter_version: str, sha256_hex: str) -> str:
    """Return the key of an adapter file below the prefix of the store: ``adapters/<name>/<version>/<sha256>/file``.

    The version is normalized, as the table ``adapter_versions`` holds it.

    Raises:
        AdapterFileKeyError: the name is not an adapter name, the version cannot be ordered, or
            the checksum is not 64 lower-case hexadecimal digits. The message repeats none of them.
    """
    try:
        version = normalized_adapter_version(adapter_version)
    except ValueError:
        version = ""
    if (
        _ADAPTER_FILE_NAME.fullmatch(adapter_name) is None
        or _ADAPTER_FILE_VERSION.fullmatch(version) is None
        or _ADAPTER_FILE_SHA256.fullmatch(sha256_hex) is None
    ):
        msg = "an adapter file is named by an adapter name, a version and a SHA-256 checksum"
        raise AdapterFileKeyError(msg)
    return f"adapters/{adapter_name}/{version}/{sha256_hex}/file"


def _audit_from_row(row: Sequence[Any], related: Sequence[tuple[str, str]] = ()) -> AuditEvent:
    return AuditEvent.model_validate(
        {
            "event_id": row[0],
            "run_id": row[1],
            "actor": row[2],
            "operation": row[3],
            "reason": row[4],
            "outcome": row[5],
            "created_at": row[6],
            "event_type": row[7],
            "config_id": row[8],
            "registry_version": row[9],
            "branch": row[10],
            "related": tuple({"kind": kind, "id": resource_id} for kind, resource_id in related),
            "details": None if row[11] is None else json.loads(row[11]),
        }
    )


def _generate_config_id() -> str:
    """Return a sortable, low-collision configuration identifier.

    Delegates to ``infrahub_sync.cache.paths.generate_run_id`` so the registry shares one
    identifier scheme and implementation with run IDs, rather than maintaining a second one
    that a docstring claims mirrors it but nothing enforces.
    """
    return generate_run_id()


def _redacted_registration(
    registered_by: str | None, registration_reason: str | None, secrets: Sequence[str]
) -> tuple[str | None, str | None]:
    """Return a registration's actor and reason with every value in ``secrets`` redacted."""
    return _redact_value(registered_by, secrets), _redact_value(registration_reason, secrets)


def _configuration_summary_from_row(row: Sequence[Any]) -> ConfigurationSummary:
    adapter = None if row[4] is None else AdapterVersionRef(name=str(row[4]), version=str(row[5]))
    return ConfigurationSummary(
        config_id=row[0], created_at=row[1], name=row[2], latest_version=row[3], adapter=adapter
    )


def _configuration_version_summary_from_row(
    row: Sequence[Any],
    latest: Mapping[tuple[int, str], RunReference],
    validated: Mapping[int, tuple[AdapterVersionRef, ...]],
) -> ConfigurationVersionSummary:
    """Build one version summary.

    ``latest`` maps ``(registry_version, kind)`` to that run, and ``validated`` maps a
    ``registry_version`` to the adapter versions that it was validated with.
    """
    return ConfigurationVersionSummary(
        validated_with=validated.get(int(row[1]), ()),
        config_id=row[0],
        registry_version=row[1],
        package_checksum=row[2],
        created_at=row[3],
        registered_by=row[4],
        registration_reason=row[5],
        registered_without_validation=bool(row[6]),
        latest_run=latest.get((int(row[1]), "latest")),
        latest_applied_run=latest.get((int(row[1]), "applied")),
    )


def _keyset_parameters(after: tuple[datetime, str]) -> tuple[str, str, str]:
    """Return the bound values of a ``(timestamp, identifier)`` descending keyset clause.

    The clause compares the UTC ISO timestamp twice (strictly older, or equal with a
    smaller identifier), so the timestamp is bound twice before the identifier.
    """
    when = after[0].astimezone(timezone.utc).isoformat()
    return when, when, after[1]


def _filtered(statement: str, conditions: Sequence[str]) -> str:
    """Return ``statement`` with ``conditions`` joined into one ``WHERE`` clause, if any."""
    return statement + " WHERE " + " AND ".join(conditions) if conditions else statement


def _configuration_version_from_row(
    row: Sequence[Any], validated: Mapping[int, tuple[AdapterVersionRef, ...]] | None = None
) -> ConfigurationVersion:
    """Build one version; ``validated`` maps a ``registry_version`` to the adapter versions it was validated with."""
    return ConfigurationVersion.model_validate(
        {
            "validated_with": () if validated is None else validated.get(int(row[1]), ()),
            "config_id": row[0],
            "registry_version": row[1],
            "package_checksum": row[2],
            "declared_content": json.loads(row[3]),
            "created_at": row[4],
            # SQLite returns the ``EXISTS`` column as 0 or 1, PostgreSQL as a boolean.
            "registered_without_validation": bool(row[5]),
        }
    )


def _reference_from_row(row: Sequence[Any]) -> ArtifactReference:
    return ArtifactReference.model_validate(
        {
            "run_id": row[0],
            "artifact_id": row[1],
            "kind": row[2],
            "media_type": row[3],
            "digest": row[4],
            "size": row[5],
            "object_key": row[6],
            "manifest_key": row[7],
            "created_at": row[8],
            "expires_at": row[9],
            "visibility": row[11],
        }
    )


def _is_fixed_internal_checkpoint(reference: ArtifactReference) -> bool:
    """Whether this reference is one of the two run-bundle checkpoints the protocol fixes."""
    return reference.visibility == "internal" and reference.artifact_id in _FIXED_CHECKPOINT_ARTIFACT_IDS


def _same_publication(existing: ArtifactReference, requested: ArtifactReference) -> bool:
    return existing.model_dump(exclude={"created_at"}) == requested.model_dump(exclude={"created_at"})


def _is_unique_violation(exc: BaseException) -> bool:
    if isinstance(exc, sqlite3.IntegrityError):
        error_code = getattr(exc, "sqlite_errorcode", None)
        if error_code is not None:
            return error_code in _SQLITE_UNIQUE_CONSTRAINT_CODES
        return str(exc).startswith(("UNIQUE constraint failed", "PRIMARY KEY constraint failed"))

    if getattr(exc, "sqlstate", None) == "23505" or getattr(exc, "pgcode", None) == "23505":
        return True
    diagnostic = getattr(exc, "diag", None)
    return getattr(diagnostic, "sqlstate", None) == "23505"


def _sqlstate(exc: BaseException) -> str | None:
    direct = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if isinstance(direct, str):
        return direct
    diagnostic = getattr(exc, "diag", None)
    value = getattr(diagnostic, "sqlstate", None)
    return value if isinstance(value, str) else None


def _require_checksum_digests_content(checksum: str, declared_content: Mapping[str, Any]) -> None:
    """Refuse to persist a configuration version whose checksum does not digest its own
    declared content.

    ``create_configuration``/``add_configuration_version`` trust ``package.checksum()`` and
    separately persist ``package.declared_content()``; nothing else checks the two
    correspond, and ``configuration_versions`` is append-only, so any future drift between
    them would write a permanently mismatched row with no later chance to catch it.
    """
    expected = sha256(canonical_json_bytes(declared_content, kind="configuration-package")).hexdigest()
    if checksum != expected:
        msg = f"package checksum {checksum!r} does not digest its own declared content"
        raise AssertionError(msg)


def _require_publication_marked(cursor: _Cursor, reference: ArtifactReference) -> None:
    if cursor.rowcount != 1:
        msg = f"Artifact {reference.artifact_id!r} on run {reference.run_id!r} has no matching pending publication"
        raise ArtifactUnavailableError(msg)


def _require_run_finished(cursor: _Cursor, run_id: str) -> None:
    if cursor.rowcount != 1:
        msg = f"Cannot finish unavailable Sync run ID {run_id!r}"
        raise RunNotFoundError(msg)


def _require_execution_observed(cursor: _Cursor, run_id: str, flow_run_id: str) -> None:
    if cursor.rowcount != 1:
        msg = f"Prefect flow-run ID {flow_run_id!r} is not linked to Sync run {run_id!r}"
        raise RunNotFoundError(msg)


def _require_run_results_recorded(cursor: _Cursor, run_id: str) -> None:
    if cursor.rowcount != 1:
        msg = f"Cannot record results for unavailable Sync run ID {run_id!r}"
        raise RunNotFoundError(msg)


def _require_cancellation_receipt_row(row: Sequence[Any] | None) -> Sequence[Any]:
    if row is None:
        msg = "execution cancellation receipt is unavailable"
        raise RunNotFoundError(msg)
    return row


def _require_execution_timestamp(value: datetime) -> None:
    if value.utcoffset() is None:
        msg = "execution timestamps must include a timezone"
        raise ValueError(msg)


def _redacted_baseline(baseline: BaselineWriteback | None, secrets: Sequence[str]) -> BaselineWriteback | None:
    """Sanitize a baseline's resource names, which reach the store from a worker."""
    if baseline is None:
        return None
    return BaselineWriteback(
        source_row_counts=cast("dict[str, int]", _redact_value(baseline.source_row_counts, secrets)),
        full_extract=baseline.full_extract,
    )


def _redact_value(value: Any, secrets: Sequence[str], *, numbers: bool = False) -> Any:
    """Redact every string, and every mapping key, reachable from `value`.

    With `numbers`, a number whose JSON text carries a secret is masked whole.
    Only a published document asks for it: a stored record keeps its typed fields.
    """
    return _redact_ordered_value(value, redaction_order(secrets), numbers=numbers)


def _redact_ordered_value(value: Any, ordered: Sequence[str], *, numbers: bool) -> Any:
    """Apply `_redact_value` with values already in `redaction_order`, ordered once per document."""
    if isinstance(value, str):
        return redact_ordered(value, ordered)
    if numbers and isinstance(value, (int, float)) and not isinstance(value, bool):
        text = json.dumps(value)
        cleaned = redact_ordered(text, ordered)
        return value if cleaned == text else REDACTED
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            sanitized_key = redact_ordered(str(key), ordered)
            if sanitized_key in sanitized:
                msg = f"Redaction would collapse multiple mapping keys into {sanitized_key!r}"
                raise ValueError(msg)
            sanitized[sanitized_key] = _redact_ordered_value(item, ordered, numbers=numbers)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [_redact_ordered_value(item, ordered, numbers=numbers) for item in value]
    return value


def _redacted_run(run: ProductRun, secrets: Sequence[str]) -> ProductRun:
    return ProductRun.model_validate(_redact_value(run.model_dump(mode="json"), secrets))


def _require_submitted_executions(run: ProductRun) -> None:
    if any(link.submitted_at is None for link in run.prefect_executions):
        msg = "new Prefect execution requires submitted_at"
        raise ValueError(msg)


def _raise_active_cancellation_conflict(run_id: str) -> None:
    msg = f"Sync run {run_id!r} has an active execution cancellation"
    raise WriteAdmissionConflictError(msg)


def _redacted_public_bytes(data: bytes, media_type: str, secrets: Sequence[str]) -> bytes:
    """Return public artifact bytes carrying no collected value in any form they encode it in.

    A JSON document is redacted on its decoded values first. A serializer escapes a quote, a
    backslash, a control character and, with ``ensure_ascii``, every non-ASCII letter, so the
    bytes can hold a secret in a spelling no raw match finds; the decoded strings hold it
    exactly, whatever the serializer did. Bytes are re-serialized only when something was
    replaced, so a document without a secret is published byte for byte.

    The byte pass then runs over every artifact, JSON or not, for the raw value and its JSON
    string forms: a payload that is not a JSON document, and text that quotes JSON inside it.
    """
    if _is_json_media_type(media_type):
        data = _redacted_json_bytes(data, secrets)
    return _redact_bytes(data, secrets)


def _is_json_media_type(media_type: str) -> bool:
    essence = media_type.split(";", 1)[0].strip().lower()
    return essence == "application/json" or essence.endswith("+json")


def _redacted_json_bytes(data: bytes, secrets: Sequence[str]) -> bytes:
    """Redact decoded JSON values using original and normalized number spellings."""
    # A decoded string can itself hold JSON text, such as a field that stores a serialized
    # document, so it is matched against the JSON string forms as well as the raw value.
    forms = json_string_forms(secrets)
    if not forms:
        # With no secret there is nothing to replace, so the document is not decoded.
        return data
    number_redacted = False

    def number_contains_secret(token: str, value: float) -> bool:
        """Check the document's number spelling before conversion loses it."""
        nonlocal number_redacted
        if redact_ordered(token, forms) != token or _redact_ordered_value(value, forms, numbers=True) == REDACTED:
            number_redacted = True
            return True
        return False

    def parse_integer(token: str) -> int | str:
        """Preserve integer values unless either spelling contains a secret."""
        value = int(token)
        return REDACTED if number_contains_secret(token, value) else value

    def parse_decimal(token: str) -> float | str:
        """Preserve float values unless either spelling contains a secret."""
        value = float(token)
        return REDACTED if number_contains_secret(token, value) else value

    try:
        document = json.loads(data, parse_int=parse_integer, parse_float=parse_decimal)
    except (ValueError, RecursionError):
        # Declared JSON that does not parse gets the byte pass alone.
        return data
    sanitized = _redact_ordered_value(document, forms, numbers=True)
    if not number_redacted and sanitized == document:
        return data
    return json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode()


def _redact_bytes(data: bytes, secrets: Sequence[str]) -> bytes:
    for form in json_string_forms(secrets):
        data = data.replace(form.encode(), REDACTED.encode())
    return data


def _manifest_bytes(reference: ArtifactReference) -> bytes:
    return canonical_json_bytes({"format_version": 1, **reference.model_dump(mode="json")})


def _validate_publication(reference: ArtifactReference, manifest: bytes, data: bytes) -> LookupResult[bytes]:
    try:
        stored = json.loads(manifest)
        if not isinstance(stored, Mapping):
            return LookupResult(value=None, reason="manifest-invalid")
        parsed = ArtifactReference.model_validate(
            {key: value for key, value in stored.items() if key != "format_version"}
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return LookupResult(value=None, reason="manifest-invalid")
    if parsed != reference or sha256(data).hexdigest() != reference.digest or len(data) != reference.size:
        return LookupResult(value=None, reason="artifact-integrity-failed")
    return LookupResult(value=data)


def _expired(reference: ArtifactReference) -> bool:
    return reference.expires_at is not None and reference.expires_at <= datetime.now(timezone.utc)


def _matches_reference(reference: ArtifactReference, data: bytes) -> bool:
    return sha256(data).hexdigest() == reference.digest and len(data) == reference.size


def _validate_file_artifact_layout(reference: ArtifactReference) -> None:
    object_key = PurePosixPath(reference.object_key)
    manifest_key = PurePosixPath(reference.manifest_key)
    if (
        object_key.is_absolute()
        or manifest_key.is_absolute()
        or object_key.parent != manifest_key.parent
        or object_key.name != "data"
        or manifest_key.name != "manifest.json"
    ):
        msg = "filesystem artifact keys must be relative sibling paths ending in 'data' and 'manifest.json'"
        raise ValueError(msg)


def _normalize_mapping(value: Any) -> Mapping[str, Any]:
    validated = _JSON_MAPPING_ADAPTER.validate_python(value)
    return _JSON_MAPPING_ADAPTER.dump_python(validated, mode="json")


def _write_fsynced(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _remove_private_publication(path: Path) -> None:
    if not path.exists():
        return
    for child in path.iterdir():
        child.unlink()
    path.rmdir()
