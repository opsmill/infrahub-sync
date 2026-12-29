"""Statements and rows of ``destination_check_jobs`` (spec 036, FR-022, research R8, T028, T032).

A configuration check that reads the destination schema runs as a job of a sync worker, for every
destination. The Sync API writes one row when a person asks for a destination check, submits a flow run of
the stage ``destination-check``, and answers ``202`` with the identifier of the row. The worker claims the
row with a fresh proof (the row keeps only its verifier, and the claim ends at ``claim_expires_at``), asks
the Sync API for the stored credential that the destination of the checked sync configuration names, reads the
destination schema and writes the result on the row. ``GET /configs/checks/{check_id}`` reads the row.

A row holds the sync configuration of a check of an unregistered sync configuration until the check ends, because the worker
checks that sync configuration; a check of a registered version holds the configuration and the version instead. The
result holds the findings of the check, which the Sync API redacts again when it pages them. No row holds a
credential value, a response body or the text of an exception.

A row that ended, that no worker claimed, or whose claim ended, more than :data:`CHECK_RETENTION_SECONDS` ago is
removed with its sync configuration when a new row is written. The product store removes no run record, so the check jobs have their own
retention. A new check, once its flow run is submitted, replaces the open check of the same account and kind for the same
configuration version or sync configuration: that check ends with the failure ``replaced``.

One account can have at most :data:`CHECK_ACCOUNT_LIMIT` destination checks at a time, because each check starts one
process on the sync worker, which reads the destination schema. A check counts from the moment its row is written
until its flow run ends, and for at most :data:`CHECK_CLAIM_SECONDS` after it was queued or, once claimed, after its
claim. The replacement of a check does not stop its flow run, so a replaced check still counts until that flow run
asks for the claim or records its end; the store then writes ``claim_expires_at``, and the check no longer counts.

``store.py`` holds the transactions; this module holds what they execute with their cursor, as
``pending_installs.py`` does.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from infrahub_sync.product_store.worker_readiness import stored_time

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub_sync.product_store.adapter_versions import Sql
    from infrahub_sync.product_store.store import _Cursor

__all__ = [
    "CHECK_ACCOUNT_LIMIT",
    "CHECK_CLAIM_SECONDS",
    "CHECK_FAILURES",
    "CHECK_RETENTION_SECONDS",
    "CheckFailure",
    "CheckKind",
    "CheckState",
    "DestinationCheckJob",
    "DestinationCheckLimitError",
]

CHECK_CLAIM_SECONDS: Final = 600
"""How long the claim of a worker lasts. After it, the Sync API releases no value to the claim, and the
check reads as failed with ``check_expired``. A queued check counts towards :data:`CHECK_ACCOUNT_LIMIT` for the
same time."""
CHECK_ACCOUNT_LIMIT: Final = 5
"""How many destination checks of one account can wait for or run on a sync worker at a time. The Sync API refuses
the next one."""
CHECK_RETENTION_SECONDS: Final = 7 * 24 * 3600
"""How long a row is kept after its check ended."""

CheckKind = Literal["configuration", "version"]
CheckState = Literal["queued", "running", "done", "failed"]
CheckFailure = Literal[
    "replaced",
    "adapter_unavailable",
    "credential_unavailable",
    "check_expired",
    "orchestration_unavailable",
    "internal_error",
]
CHECK_FAILURES: Final[tuple[str, ...]] = (
    "replaced",
    "adapter_unavailable",
    "credential_unavailable",
    "check_expired",
    "orchestration_unavailable",
    "internal_error",
)

TABLE: Final = "destination_check_jobs"
_FIELDS: Final = (
    "check_id",
    "actor",
    "kind",
    "config_id",
    "registry_version",
    "sync_configuration",
    "configuration_checksum",
    "destination_name",
    "credential_name",
    "branch",
    "page_offset",
    "page_limit",
    "state",
    "created_at",
    "claimed_at",
    "claim_expires_at",
    "claiming_worker_id",
    "flow_run_id",
    "verifier",
    "ended_at",
    "result",
    "failure",
)
_SELECT: Final = f"SELECT {', '.join(_FIELDS)} FROM {TABLE} WHERE check_id = ?"  # noqa: S608 - module constants only.
_INSERT: Final = f"INSERT INTO {TABLE} ({', '.join(_FIELDS)}) VALUES ({', '.join('?' for _ in _FIELDS)})"  # noqa: S608 - module constants only.
# A running row whose claim ended before the cutoff is removed too: its worker stopped without recording an end,
# and the Sync API fails such a row only when someone reads it.
_DELETE_OLD: Final = (
    f"DELETE FROM {TABLE} WHERE (ended_at IS NOT NULL AND ended_at < ?) "  # noqa: S608 - module constants only.
    "OR (state = 'queued' AND created_at < ?) OR (state = 'running' AND claim_expires_at < ?)"
)
# The open checks of the same person, of the same kind, for the same configuration version or the same sync configuration,
# that a new check replaces (decided by the product owner on 2026-12-08). Only a check created before the new one
# is replaced, and only while the new one is open, so two checks submitted at the same time do not replace each
# other: the later one, by its creation time and then its identifier, stays.
_REPLACE: Final = (
    f"UPDATE {TABLE} SET state = 'failed', failure = 'replaced', ended_at = ?, sync_configuration = NULL "  # noqa: S608 - module constants only.
    "WHERE actor = ? AND state IN ('queued', 'running') AND check_id <> ? AND kind = ? "
    "AND (created_at < ? OR (created_at = ? AND check_id < ?)) AND ("
    "(kind = 'version' AND config_id = ? AND registry_version = ?) OR (kind = 'configuration' AND configuration_checksum = ?)) "
    # A newer check replaces unless its submission failed: a fast worker may already have ended it.
    f"AND EXISTS (SELECT 1 FROM {TABLE} AS newer WHERE newer.check_id = ? "
    "AND (newer.failure IS NULL OR newer.failure <> 'orchestration_unavailable'))"
)
# The checks that count for the limit of an account: a queued or running check, and a replaced check whose flow run did
# not end yet. The time bounds end the count when no worker takes the check, or when its flow run stops without
# recording an end. Only a check that no worker claimed has no `claim_expires_at`.
_COUNT_NOT_ENDED: Final = (
    f"SELECT COUNT(*) FROM {TABLE} WHERE actor = ? "  # noqa: S608 - module constants only.
    "AND (state IN ('queued', 'running') OR (state = 'failed' AND failure = 'replaced')) "
    "AND ((claim_expires_at IS NULL AND created_at > ?) OR claim_expires_at > ?)"
)
# Serializes, on PostgreSQL, the transactions that count the checks of one account and then write a check: without it,
# two transactions could both count four checks and both write one. SQLite takes its write lock before the count. The
# transaction-level lock is released at commit or rollback. No other transaction takes it, and it is taken first, so
# it adds no lock order to the one of the release of a credential (the row of the check, then the row of the account).
POSTGRESQL_CHECK_ACCOUNT_LOCK: Final = (
    "SELECT pg_advisory_xact_lock(hashtextextended('infrahub_sync.product_store.destination_checks.' "
    "|| current_schema() || '.' || ?, 0))"
)
_CLAIM: Final = (
    f"UPDATE {TABLE} SET state = 'running', claimed_at = ?, claim_expires_at = ?, "  # noqa: S608 - module constants only.
    "claiming_worker_id = ?, flow_run_id = ?, verifier = ? WHERE check_id = ? AND state = 'queued'"
)
_CLAIMED: Final = "check_id = ? AND state = 'running' AND claiming_worker_id = ? AND flow_run_id = ? AND verifier = ?"
# A claim that expired records no end: the Sync API reads that check as failed with `check_expired`.
_FINISH: Final = (
    f"UPDATE {TABLE} SET state = ?, ended_at = ?, result = ?, failure = ?, sync_configuration = NULL "  # noqa: S608 - module constants only.
    f"WHERE {_CLAIMED} AND claim_expires_at > ?"
)
# Ends the count of a replaced check when its flow run ends: the flow run asked for the claim after the replacement, or
# recorded its end after the replacement. The claim then ended with the check, at `ended_at`, a time of the Sync API
# that counts the checks, so a worker whose clock is ahead does not make the check count longer.
_STOP_COUNT: Final = (
    f"UPDATE {TABLE} SET claim_expires_at = ended_at WHERE check_id = ? AND state = 'failed' AND failure = 'replaced' "  # noqa: S608 - module constants only.
)
_STOP_COUNT_UNCLAIMED: Final = _STOP_COUNT + "AND claim_expires_at IS NULL"
_STOP_COUNT_CLAIMED: Final = _STOP_COUNT + "AND claiming_worker_id = ? AND flow_run_id = ? AND verifier = ?"
_FAIL_UNCLAIMED: Final = (
    f"UPDATE {TABLE} SET state = 'failed', ended_at = ?, failure = ?, sync_configuration = NULL "  # noqa: S608 - module constants only.
    "WHERE check_id = ? AND state = ?"
)
_LOCK: Final = f"UPDATE {TABLE} SET state = state WHERE check_id = ?"  # noqa: S608 - module constants only.

SCHEMA: Final = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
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
"""


class DestinationCheckLimitError(RuntimeError):
    """The account already has :data:`CHECK_ACCOUNT_LIMIT` destination checks that have not ended.

    Nothing was written.
    """

    def __init__(self) -> None:
        self.limit = CHECK_ACCOUNT_LIMIT
        super().__init__(f"the account already has {self.limit} destination checks that have not ended")


@dataclass(frozen=True)
class DestinationCheckJob:  # pylint: disable=too-many-instance-attributes
    """One destination check job and its state.

    ``kind`` is ``configuration`` for a check of a sync configuration that is not registered (``sync_configuration`` holds it until the
    check ends) and ``version`` for a check of a registered version (``config_id`` and
    ``registry_version``). ``credential_name`` is the stored credential that the destination of the checked
    sync configuration names, or ``None``: the only credential the Sync API releases to the claim of the job.
    ``branch`` is the Infrahub branch of the check, ``None`` for the declared branch or for a destination
    without branches. ``page_offset`` and ``page_limit`` page the findings of the result as the request that
    queued the check asked. ``actor`` is the account that started the check.

    ``result`` is the body of the finished check before paging: the findings, the schema fingerprint and
    how the destination read ended. ``failure`` is one of :data:`CHECK_FAILURES` for a failed check.
    ``verifier`` is the digest of the claim proof, never the proof. ``claim_expires_at`` of a check that was replaced
    is the time of the replacement once its flow run ended, also when no worker claimed the check.
    """

    check_id: str
    actor: str
    kind: CheckKind
    config_id: str | None
    registry_version: int | None
    sync_configuration: Mapping[str, Any] | None
    configuration_checksum: str
    destination_name: str
    credential_name: str | None
    branch: str | None
    page_offset: int
    page_limit: int
    state: CheckState
    created_at: datetime
    claimed_at: datetime | None = None
    claim_expires_at: datetime | None = None
    claiming_worker_id: str | None = None
    flow_run_id: str | None = None
    verifier: str | None = None
    ended_at: datetime | None = None
    result: Mapping[str, Any] | None = None
    failure: CheckFailure | None = None


def _time(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _json(value: object) -> Mapping[str, Any] | None:
    return None if value is None else cast("Mapping[str, Any]", json.loads(str(value)))


def _from_row(row: Sequence[Any]) -> DestinationCheckJob:
    created_at = _time(row[13])
    assert created_at is not None
    return DestinationCheckJob(
        check_id=str(row[0]),
        actor=str(row[1]),
        kind=cast("CheckKind", str(row[2])),
        config_id=None if row[3] is None else str(row[3]),
        registry_version=None if row[4] is None else int(row[4]),
        sync_configuration=_json(row[5]),
        configuration_checksum=str(row[6]),
        destination_name=str(row[7]),
        credential_name=None if row[8] is None else str(row[8]),
        branch=None if row[9] is None else str(row[9]),
        page_offset=int(row[10]),
        page_limit=int(row[11]),
        state=cast("CheckState", str(row[12])),
        created_at=created_at,
        claimed_at=_time(row[14]),
        claim_expires_at=_time(row[15]),
        claiming_worker_id=None if row[16] is None else str(row[16]),
        flow_run_id=None if row[17] is None else str(row[17]),
        verifier=None if row[18] is None else str(row[18]),
        ended_at=_time(row[19]),
        result=_json(row[20]),
        failure=None if row[21] is None else cast("CheckFailure", str(row[21])),
    )


def _stored(value: datetime | None) -> str | None:
    return None if value is None else stored_time(value)


def _dumped(value: Mapping[str, Any] | None) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"))


def holds_claim(
    job: DestinationCheckJob, *, worker_id: str, flow_run_id: str, digest: str | None, now: datetime
) -> bool:
    """Return whether this worker execution, with the verifier ``digest``, holds the running claim of ``job`` at ``now``."""
    if digest is None or job.state != "running" or job.claim_expires_at is None:
        return False
    return (job.claiming_worker_id, job.flow_run_id, job.verifier) == (worker_id, flow_run_id, digest) and (
        now < job.claim_expires_at
    )


def create_check(cursor: _Cursor, sql: Sql, job: DestinationCheckJob, *, now: datetime) -> None:
    """Write a new queued row and remove the old rows, unless the account is at its limit at ``now``.

    The caller holds the lock that serializes the new checks of the account, so the count stays true until the
    transaction ends. Every check of the account counts, also one that the new check will replace.

    A row that ended, that no worker claimed, or whose claim ended, more than :data:`CHECK_RETENTION_SECONDS`
    before ``now`` is removed with its sync configuration. The earlier checks that the new one replaces stay open
    until :func:`replace_earlier_checks` runs, once the flow run of the new check is submitted.

    Raises:
        DestinationCheckLimitError: the account has :data:`CHECK_ACCOUNT_LIMIT` checks that have not ended.
    """
    queued_after = stored_time(now - timedelta(seconds=CHECK_CLAIM_SECONDS))
    cursor.execute(sql(_COUNT_NOT_ENDED), (job.actor, queued_after, stored_time(now)))
    counted = cursor.fetchone()
    assert counted is not None
    if int(counted[0]) >= CHECK_ACCOUNT_LIMIT:
        raise DestinationCheckLimitError
    cutoff = stored_time(now - timedelta(seconds=CHECK_RETENTION_SECONDS))
    cursor.execute(sql(_DELETE_OLD), (cutoff, cutoff, cutoff))
    cursor.execute(
        sql(_INSERT),
        (
            job.check_id,
            job.actor,
            job.kind,
            job.config_id,
            job.registry_version,
            _dumped(job.sync_configuration),
            job.configuration_checksum,
            job.destination_name,
            job.credential_name,
            job.branch,
            job.page_offset,
            job.page_limit,
            job.state,
            stored_time(job.created_at),
            _stored(job.claimed_at),
            _stored(job.claim_expires_at),
            job.claiming_worker_id,
            job.flow_run_id,
            job.verifier,
            _stored(job.ended_at),
            _dumped(job.result),
            job.failure,
        ),
    )


def replace_earlier_checks(cursor: _Cursor, sql: Sql, job: DestinationCheckJob, *, ended_at: datetime) -> int:
    """End the open checks that ``job`` supersedes with the failure ``replaced``, and return how many.

    An earlier queued or running check of the same account and the same kind, for the same
    configuration version (or, for an unregistered sync configuration, the same sync configuration checksum), ends as
    ``failed``: a worker can no longer claim it, receive its credential or record its result. A
    ``job`` that a worker already finished still replaces them; nothing changes when ``job`` failed
    with ``orchestration_unavailable``, because its flow run was never submitted.

    The flow run of a replaced check still starts, or still reads. The check therefore counts for the limit of the
    account until :func:`claim_check` or :func:`finish_check` refuses that flow run.
    """
    created = stored_time(job.created_at)
    cursor.execute(
        sql(_REPLACE),
        (
            stored_time(ended_at),
            job.actor,
            job.check_id,
            job.kind,
            created,
            created,
            job.check_id,
            job.config_id,
            job.registry_version,
            job.configuration_checksum,
            job.check_id,
        ),
    )
    return cursor.rowcount


def read_check(cursor: _Cursor, sql: Sql, check_id: str, *, lock: bool = False) -> DestinationCheckJob | None:
    """Return the row of one check, or ``None``; with ``lock``, hold the row until the transaction ends."""
    if lock:
        cursor.execute(sql(_LOCK), (check_id,))
    cursor.execute(sql(_SELECT), (check_id,))
    row = cursor.fetchone()
    return None if row is None else _from_row(row)


def claim_check(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    check_id: str,
    *,
    worker_id: str,
    flow_run_id: str,
    verifier: str,
    claimed_at: datetime,
    expires_at: datetime,
) -> bool:
    """Give a queued check to one worker execution; ``False`` when it is not queued.

    The flow run that is refused ends without a read. When the check was replaced before a worker claimed it, the
    check then no longer counts for the limit of the account.
    """
    cursor.execute(
        sql(_CLAIM),
        (stored_time(claimed_at), stored_time(expires_at), worker_id, flow_run_id, verifier, check_id),
    )
    if cursor.rowcount == 1:
        return True
    cursor.execute(sql(_STOP_COUNT_UNCLAIMED), (check_id,))
    return False


def finish_check(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    check_id: str,
    *,
    worker_id: str,
    flow_run_id: str,
    verifier: str,
    ended_at: datetime,
    result: Mapping[str, Any] | None,
    failure: CheckFailure | None,
) -> bool:
    """End a running check of this claim with its result or its failure.

    ``False`` when the claim is not held, or when it expired before ``ended_at``. When the check was replaced after
    this claim took it, the read has ended, and the check then no longer counts for the limit of the account.
    """
    state = "failed" if failure is not None else "done"
    cursor.execute(
        sql(_FINISH),
        (
            state,
            stored_time(ended_at),
            _dumped(result),
            failure,
            check_id,
            worker_id,
            flow_run_id,
            verifier,
            stored_time(ended_at),
        ),
    )
    if cursor.rowcount == 1:
        return True
    cursor.execute(sql(_STOP_COUNT_CLAIMED), (check_id, worker_id, flow_run_id, verifier))
    return False


def fail_check(
    cursor: _Cursor, sql: Sql, check_id: str, *, from_state: CheckState, failure: CheckFailure, ended_at: datetime
) -> bool:
    """End a check that is still in ``from_state`` with ``failure``; ``False`` when it moved on."""
    cursor.execute(sql(_FAIL_UNCLAIMED), (stored_time(ended_at), failure, check_id, from_state))
    return cursor.rowcount == 1
