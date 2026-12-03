"""Statements for the build jobs of adapter sources (spec 031, data-model.md, table ``adapter_build_jobs``).

A build job turns a source archive or an adapter source into an adapter file (FR-062). The Sync API
creates the job in the state ``waiting`` and never builds. A worker takes it (``building``) and ends it
``built`` or ``failed``. The state never moves back. A job whose worker disappeared while it was
``building`` ends ``failed`` with :data:`WORKER_LOST_CAUSE`, and no other worker takes it (FR-074).

Every function takes a cursor and the store's placeholder translator, so the caller owns the
connection and the transaction, as in ``product_store/run_adapter_uses.py``. ``store.py`` imports this
module, never the reverse at run time.

Each change of the state is a compare-and-set on the row: the statement names the state that the
change starts from and, after the take, the worker that took the job. Two workers that take one job,
or a worker that ends a job while the liveness check ends it as lost, therefore meet no error of the
driver: one statement changes the row and the other changes nothing and reads the row that won.

``worker_identity`` holds the identifier of the worker in the work pool, the value that
``prefect_executions.claiming_worker_id`` holds for a run. The store does not decide whether a worker
is alive: the caller reads the work pool and passes the identifiers of the live workers, as the
liveness reconciler of record 0056 reads them for a run (``live_workers`` in
``infrahub_sync/service/liveness.py``).

Two backstops end a job that no worker will end (decisions of chunk 7, Phase 11):

- a ``waiting`` job that no worker took within the waiting limit ends ``failed`` with
  :data:`NOT_TAKEN_CAUSE` (:func:`end_waiting_build_jobs`); its ``started_at`` and
  ``worker_identity`` stay empty;
- a ``building`` job whose ``deadline_at`` (the time of the take plus the time limit of the
  build) passed by the grace period ends ``failed`` with :data:`WORKER_LOST_CAUSE`, even when
  the work pool gives no detail of its workers (:func:`end_lost_build_jobs`).

A ``built`` job records the result of the install that followed the build (``install_result``:
the status and the body of the answer that ``POST /api/adapters/install/file`` would give, or of
its refusal, an error envelope), and the history entry when the install wrote one. A ``failed``
job records what its message names: a library and its version, or the address of a package
index (``cause_library``, ``cause_library_version``, ``cause_address``).

A row holds no token, no password, no output of a process and no content of a file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from infrahub_sync.product_store.store import _Cursor

    # Turns the ``?`` placeholders of a statement into the placeholders of the store's driver.
    Sql = Callable[[str], str]

__all__ = [
    "NOT_TAKEN_CAUSE",
    "WORKER_LOST_CAUSE",
    "BuildJob",
    "BuildJobExistsError",
    "BuildJobNotFoundError",
    "BuildJobStateError",
    "NewBuildJob",
]

BuildJobState = Literal["waiting", "building", "built", "failed"]
BuildSourceKind = Literal["archive", "adapter-source"]

# The cause of a job whose worker disappeared while it was ``building`` (contracts/http-api.md,
# "Build job causes").
WORKER_LOST_CAUSE: Final = "adapter-build-worker-lost"
# The cause of a ``waiting`` job that no worker took within the waiting limit.
NOT_TAKEN_CAUSE: Final = "adapter-build-not-taken"
_SHA256_LENGTH: Final = 64
_HEXADECIMAL: Final = frozenset("0123456789abcdef")

# ``check`` is a reserved word of SQL, so every statement quotes the column.
_FIELDS = (
    "build_job_id",
    "source_kind",
    "archive_sha256",
    "adapter_source_name",
    "adapter_source_address",
    "git_reference",
    "directory",
    "git_commit",
    "state",
    '"check"',
    "cause",
    "reason",
    "adapter_name",
    "adapter_version",
    "sha256",
    "history_id",
    "requested_by",
    "requested_at",
    "started_at",
    "ended_at",
    "worker_identity",
    "deadline_at",
    "cause_library",
    "cause_library_version",
    "cause_address",
    "install_result",
)
_NAMES = tuple(field.strip('"') for field in _FIELDS)
_INSERT = (
    f"INSERT INTO adapter_build_jobs ({', '.join(_FIELDS)}) "  # noqa: S608 - module constants only.
    f"VALUES ({', '.join('?' for _ in _FIELDS)}) ON CONFLICT (build_job_id) DO NOTHING"
)
_SELECT = f"SELECT {', '.join(_FIELDS)} FROM adapter_build_jobs"  # noqa: S608 - module constants only.
_SELECT_ONE = _SELECT + " WHERE build_job_id = ?"
_SELECT_BUILDING = _SELECT + " WHERE state = 'building'"
_SELECT_WAITING = _SELECT + " WHERE state = 'waiting'"
_TAKE = (
    "UPDATE adapter_build_jobs SET state = 'building', worker_identity = ?, started_at = ?, deadline_at = ? "
    "WHERE build_job_id = ? AND state = 'waiting'"
)
_RECORD_SOURCE = (
    "UPDATE adapter_build_jobs SET git_commit = COALESCE(?, git_commit), "
    "adapter_name = COALESCE(?, adapter_name), adapter_version = COALESCE(?, adapter_version) "
    "WHERE build_job_id = ? AND state = 'building' AND worker_identity = ?"
)
_END = (
    "UPDATE adapter_build_jobs SET state = ?, cause = ?, sha256 = ?, ended_at = ?, "
    "adapter_name = COALESCE(?, adapter_name), adapter_version = COALESCE(?, adapter_version), "
    "history_id = ?, install_result = ?, cause_library = ?, cause_library_version = ?, cause_address = ? "
    "WHERE build_job_id = ? AND state = 'building' AND worker_identity = ?"
)
_END_LOST = (
    "UPDATE adapter_build_jobs SET state = 'failed', cause = ?, ended_at = ? "
    "WHERE build_job_id = ? AND state = 'building' AND worker_identity = ?"
)
_END_WAITING = "UPDATE adapter_build_jobs SET state = 'failed', cause = ?, ended_at = ? WHERE build_job_id = ? AND state = 'waiting'"
_RENEW_DEADLINE = "UPDATE adapter_build_jobs SET deadline_at = ? WHERE build_job_id = ? AND state = 'building' AND worker_identity = ?"
_RECORD_INSTALL = (
    "UPDATE adapter_build_jobs SET history_id = ? WHERE build_job_id = ? AND state = 'built' AND history_id IS NULL"
)


class BuildJobExistsError(ValueError):
    """A build job with this identifier exists already. The caller makes another identifier."""

    def __init__(self, build_job_id: str) -> None:
        self.build_job_id = build_job_id
        super().__init__(f"the build job {build_job_id!r} exists already")


class BuildJobNotFoundError(LookupError):
    """No build job has this identifier (``404 adapter-build-not-found``)."""

    def __init__(self, build_job_id: str) -> None:
        self.build_job_id = build_job_id
        super().__init__(f"there is no build job {build_job_id!r}")


class BuildJobStateError(RuntimeError):
    """The build job is not in the state that the change starts from, or another worker took it.

    ``job`` is the row as it is now, which the change did not write.
    """

    def __init__(self, job: BuildJob, change: str) -> None:
        self.job = job
        super().__init__(
            f"the build job {job.build_job_id!r} cannot {change}: it is {job.state!r}"
            + (f" with the cause {job.cause!r}" if job.cause else "")
        )


def _utc_iso(value: datetime) -> str:
    """Format an aware time in UTC, as the other tables of the store hold their times."""
    if value.utcoffset() is None:
        msg = "the times of a build job must include a timezone"
        raise ValueError(msg)
    return value.astimezone(timezone.utc).isoformat()


def _require_sha256(value: str, what: str) -> None:
    if len(value) != _SHA256_LENGTH or not set(value) <= _HEXADECIMAL:
        msg = f"{what} must be 64 lower-case hexadecimal characters"
        raise ValueError(msg)


@dataclass(frozen=True)
class NewBuildJob:
    """What the Sync API records when it accepts a source (FR-062).

    For ``archive``: ``archive_sha256``, the checksum of the source archive, which is also its object
    key. For ``adapter-source``: the name of the adapter source, a copy of its address, the tag or
    commit of the request and the optional directory. ``check`` is true for a job that runs
    ``--check`` on an adapter source (FR-055): a check on a source archive creates no job.
    ``adapter_name`` and ``adapter_version`` are those of the declaration when the Sync API read it
    before it created the job, as it does for a source archive; the worker records them otherwise.
    """

    build_job_id: str
    source_kind: BuildSourceKind
    reason: str
    requested_by: str
    archive_sha256: str | None = None
    adapter_source_name: str | None = None
    adapter_source_address: str | None = None
    git_reference: str | None = None
    directory: str | None = None
    check: bool = False
    adapter_name: str | None = None
    adapter_version: str | None = None

    def __post_init__(self) -> None:
        """Refuse a job whose fields do not describe one source."""
        if not self.build_job_id or not self.requested_by:
            msg = "a build job needs an identifier and the account that requested it"
            raise ValueError(msg)
        git_fields = (self.adapter_source_name, self.adapter_source_address, self.git_reference, self.directory)
        if self.source_kind == "archive":
            if self.archive_sha256 is None or any(value is not None for value in git_fields):
                msg = "a build job of a source archive names the checksum of the archive and no adapter source"
                raise ValueError(msg)
            _require_sha256(self.archive_sha256, "the checksum of a source archive")
            if self.check:
                msg = "a check on a source archive creates no build job"
                raise ValueError(msg)
        elif self.source_kind == "adapter-source":
            if self.archive_sha256 is not None or not all(git_fields[:3]):
                msg = "a build job of an adapter source names the adapter source, its address and a reference"
                raise ValueError(msg)
        else:
            msg = f"{self.source_kind!r} is not a kind of source of a build job"
            raise ValueError(msg)


@dataclass(frozen=True)
class BuildJob:  # pylint: disable=too-many-instance-attributes
    """One row of ``adapter_build_jobs``."""

    build_job_id: str
    source_kind: BuildSourceKind
    archive_sha256: str | None
    adapter_source_name: str | None
    adapter_source_address: str | None
    git_reference: str | None
    directory: str | None
    git_commit: str | None
    state: BuildJobState
    check: bool
    cause: str | None
    reason: str
    adapter_name: str | None
    adapter_version: str | None
    sha256: str | None
    history_id: str | None
    requested_by: str
    requested_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    worker_identity: str | None
    deadline_at: datetime | None = None
    cause_library: str | None = None
    cause_library_version: str | None = None
    cause_address: str | None = None
    install_result: Mapping[str, Any] | None = None

    @property
    def ended(self) -> bool:
        """Return whether the job is ``built`` or ``failed``."""
        return self.state in {"built", "failed"}

    @property
    def message(self) -> str | None:
        """Return the fixed text of the cause of a ``failed`` job, or ``None`` (contracts/http-api.md).

        The text names the library and its version, or the address of the package index, when the
        cause names one. It holds no output of a process and no credential.
        """
        if self.cause is None:
            return None
        text = _CAUSE_MESSAGES.get(self.cause, _CAUSE_MESSAGES["adapter-build-failed"])
        if self.cause_library is not None:
            library = self.cause_library + (f" {self.cause_library_version}" if self.cause_library_version else "")
            text = f"{text} Library: {library}."
        if self.cause_address is not None:
            text = f"{text} Address: {self.cause_address}."
        return text


# The fixed text of each cause of a build job (contracts/http-api.md, "Build job causes").
_CAUSE_MESSAGES: Final = {
    "adapter-source-invalid": "The source breaks a rule of an adapter source.",
    "adapter-source-lock-missing": "The project holds no uv.lock.",
    "adapter-source-lock-unreadable": "The uv.lock of the project cannot be read, or does not agree with pyproject.toml.",
    "adapter-source-local-path": (
        "The uv.lock takes a library from a local path, a Git repository or an address; publish it to the package "
        "index and lock the project again."
    ),
    "adapter-name-reserved": (
        "The declaration names a reserved adapter name. An adapter of the Sync image is installed only from an "
        "adapter source of https://github.com/opsmill/infrahub-sync at one of its tags."
    ),
    "adapter-source-installer-arguments": (
        "The project states installer-arguments, which a build does not accept; the deployment adds an index in "
        "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS of the build worker."
    ),
    "adapter-source-compiled-code": (
        "The package of the adapter holds compiled code; an adapter with compiled code of its own is not supported "
        "in Sync 3.0."
    ),
    "adapter-library-no-wheel": "The package index holds no wheel of a library of the lock for the target.",
    "adapter-library-hash-mismatch": "A wheel has another SHA-256 than the lock records.",
    "adapter-library-no-hash": "The lock records a library with no SHA-256.",
    "adapter-package-index-unavailable": "A package index cannot be reached, or refuses the user name and password.",
    "adapter-git-unavailable": "The repository of the adapter source cannot be read, or refuses the token.",
    "adapter-source-directory-not-found": "The directory of the request does not exist at the commit.",
    "adapter-git-reference-not-found": "The tag or commit does not exist in the repository.",
    "adapter-build-timeout": "The build passed its time limit. Every process that it started was ended.",
    "adapter-build-worker-lost": (
        "The worker that took the build job disappeared. No other worker takes it; send the install again."
    ),
    "adapter-build-not-taken": "No worker took the build job within its waiting limit; send the install again.",
    "adapter-source-builds-disabled": (
        "Building from source is turned off on this deployment (INFRAHUB_SYNC_SOURCE_BUILDS is false), so no "
        "source build runs; build the prebuilt adapter file with `infrahub-sync adapters build` and install it "
        "with `infrahub-sync adapters install --file`."
    ),
    "adapter-build-worker-settings-invalid": (
        "The worker that took the build job cannot run it: a setting of the adapter files, of the build or of the "
        "build network on the worker is not accepted, its netrc file cannot be read, or the worker cannot read the "
        "list of the adapter files of its image. The log of the worker names it; correct the worker and send the "
        "install again."
    ),
    "adapter-build-failed": "The build failed.",
}


def _time(value: Any) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _job_from_row(row: Sequence[Any]) -> BuildJob:
    values = dict(zip(_NAMES, row, strict=True))
    values["check"] = bool(values["check"])
    for name in ("requested_at", "started_at", "ended_at", "deadline_at"):
        values[name] = _time(values[name])
    result = values["install_result"]
    values["install_result"] = None if result is None else json.loads(str(result))
    return BuildJob(**values)


def read_build_job(cursor: _Cursor, sql: Sql, build_job_id: str) -> BuildJob | None:
    """Return the build job, or ``None`` when there is none with this identifier."""
    cursor.execute(sql(_SELECT_ONE), (build_job_id,))
    row = cursor.fetchone()
    return None if row is None else _job_from_row(row)


def _required(cursor: _Cursor, sql: Sql, build_job_id: str) -> BuildJob:
    job = read_build_job(cursor, sql, build_job_id)
    if job is None:
        raise BuildJobNotFoundError(build_job_id)
    return job


def create_build_job(cursor: _Cursor, sql: Sql, new: NewBuildJob, *, now: datetime) -> BuildJob:
    """Record a new build job in the state ``waiting``, and return its row.

    Raises:
        BuildJobExistsError: a job with this identifier exists.
    """
    cursor.execute(
        sql(_INSERT),
        (
            new.build_job_id,
            new.source_kind,
            new.archive_sha256,
            new.adapter_source_name,
            new.adapter_source_address,
            new.git_reference,
            new.directory,
            None,
            "waiting",
            new.check,
            None,
            new.reason,
            new.adapter_name,
            new.adapter_version,
            None,
            None,
            new.requested_by,
            _utc_iso(now),
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        ),
    )
    if cursor.rowcount != 1:
        raise BuildJobExistsError(new.build_job_id)
    return _required(cursor, sql, new.build_job_id)


def take_build_job(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    build_job_id: str,
    *,
    worker_identity: str,
    claim_verifier: str,
    now: datetime,
    time_limit_seconds: float | None = None,
) -> BuildJob:
    """Move a ``waiting`` job to ``building`` for one worker, and return its row.

    ``time_limit_seconds`` is the time limit of the build of this worker; the row records
    ``deadline_at``, the take plus the limit, which the backstop of :func:`end_lost_build_jobs`
    reads.

    Only one worker takes a job: the take of another worker finds the job ``building`` and changes
    nothing. A second take by the worker that holds the job returns the row, so a retry of the same
    worker is safe.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``waiting``, and this worker does not hold it.
    """
    if not worker_identity:
        msg = "a worker takes a build job with its identifier in the work pool"
        raise ValueError(msg)
    deadline = None if time_limit_seconds is None else _utc_iso(now + timedelta(seconds=time_limit_seconds))
    cursor.execute(sql(_TAKE), (worker_identity, _utc_iso(now), deadline, build_job_id))
    claimed = cursor.rowcount == 1
    if claimed:
        cursor.execute(
            sql("INSERT INTO build_release_claims (build_job_id, verifier) VALUES (?, ?)"),
            (build_job_id, claim_verifier),
        )
    job = _required(cursor, sql, build_job_id)
    if job.state != "building" or job.worker_identity != worker_identity:
        raise BuildJobStateError(job, "be taken")
    if not claimed:
        cursor.execute(
            sql("SELECT 1 FROM build_release_claims WHERE build_job_id = ? AND verifier = ?"),
            (build_job_id, claim_verifier),
        )
        if cursor.fetchone() is None:
            raise BuildJobStateError(job, "be taken")
    return job


def record_build_source(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    build_job_id: str,
    *,
    worker_identity: str,
    git_commit: str | None = None,
    adapter_name: str | None = None,
    adapter_version: str | None = None,
) -> BuildJob:
    """Record what the worker that took the job read: the commit, and the name and version of the declaration.

    A value that is ``None`` leaves the column as it is.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``building``, or another worker took it.
    """
    cursor.execute(sql(_RECORD_SOURCE), (git_commit, adapter_name, adapter_version, build_job_id, worker_identity))
    changed = cursor.rowcount == 1
    job = _required(cursor, sql, build_job_id)
    if not changed:
        raise BuildJobStateError(job, "record its source for this worker")
    return job


def renew_build_deadline(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    build_job_id: str,
    *,
    worker_identity: str,
    clock: Callable[[], datetime],
    time_limit_seconds: float,
) -> BuildJob:
    """Set the deadline of a ``building`` job to ``now`` plus the time limit, as the job enters its install step.

    The take set the deadline of the build. The install that follows the build gets a time limit
    of its own, so a slow install does not make the backstop of :func:`end_lost_build_jobs` end
    the job as lost while its worker still installs. The change is a compare-and-set on the state
    and the worker, as every change of a job is.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``building``, or another worker took it.
    """
    # Serialize with release, the liveness reconciler and another renewal before reading the clock.
    cursor.execute(
        sql(
            "UPDATE adapter_build_jobs SET state = state WHERE build_job_id = ? AND state = 'building' AND worker_identity = ?"
        ),
        (build_job_id, worker_identity),
    )
    owned = cursor.rowcount == 1
    job = _required(cursor, sql, build_job_id)
    if not owned:
        raise BuildJobStateError(job, "start its install for this worker")
    now = clock()
    deadline = _utc_iso(now + timedelta(seconds=time_limit_seconds))
    if job.deadline_at is not None and job.deadline_at <= now:
        # The install can still finish using the source it already built. Its new deadline
        # must never revive the expired authority to release the source credential.
        cursor.execute(sql("DELETE FROM build_release_claims WHERE build_job_id = ?"), (build_job_id,))
    cursor.execute(sql(_RENEW_DEADLINE), (deadline, build_job_id, worker_identity))
    return replace(job, deadline_at=datetime.fromisoformat(deadline))


def end_build_job(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    build_job_id: str,
    *,
    worker_identity: str,
    state: Literal["built", "failed"],
    now: datetime,
    cause: str | None = None,
    sha256: str | None = None,
    adapter_name: str | None = None,
    adapter_version: str | None = None,
    history_id: str | None = None,
    install_result: Mapping[str, Any] | None = None,
    cause_library: str | None = None,
    cause_library_version: str | None = None,
    cause_address: str | None = None,
) -> BuildJob:
    """End a ``building`` job that this worker took, as ``built`` or ``failed``, and return its row.

    ``built`` names the checksum of the adapter file, except for a check, which builds nothing,
    and the result of the install that followed: the history entry, or the refusal of the
    install: ``install_result`` holds ``status`` and ``body``, the answer of the install or the
    envelope of its refusal, and ``history_id`` the history entry that the install wrote, if any.
    ``failed`` names its
    cause code (contracts/http-api.md, "Build job causes"), and the library, its version or the
    address of a package index that the cause names. A job that the liveness check ended as lost
    stays ``failed``: the end of its worker changes nothing.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``building``, or another worker took it.
        ValueError: the cause or the checksum does not agree with the state.
    """
    if state == "failed":
        if not cause or sha256 is not None or history_id is not None or install_result is not None:
            msg = "a failed build job names its cause and no checksum and no install"
            raise ValueError(msg)
    elif state == "built":
        if cause is not None or any(
            value is not None for value in (cause_library, cause_library_version, cause_address)
        ):
            msg = "a built job has no cause"
            raise ValueError(msg)
        if history_id is not None and install_result is None:
            msg = "a built job that names the history entry of its install records the result of the install"
            raise ValueError(msg)
        if sha256 is not None:
            _require_sha256(sha256, "the checksum of an adapter file")
    else:
        msg = f"a build job cannot end {state!r}"
        raise ValueError(msg)
    current = _required(cursor, sql, build_job_id)
    if state == "built" and sha256 is None and not current.check:
        msg = "a built job names the checksum of the adapter file that it built"
        raise ValueError(msg)
    cursor.execute(
        sql(_END),
        (
            state,
            cause,
            sha256,
            _utc_iso(now),
            adapter_name,
            adapter_version,
            history_id,
            None if install_result is None else json.dumps(dict(install_result), sort_keys=True),
            cause_library,
            cause_library_version,
            cause_address,
            build_job_id,
            worker_identity,
        ),
    )
    changed = cursor.rowcount == 1
    job = _required(cursor, sql, build_job_id)
    if not changed:
        raise BuildJobStateError(job, f"end {state!r} for this worker")
    return job


def record_build_install(cursor: _Cursor, sql: Sql, build_job_id: str, *, history_id: str) -> BuildJob:
    """Record the history entry of the install that followed a ``built`` job, and return its row.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``built``, or holds a history entry already.
    """
    cursor.execute(sql(_RECORD_INSTALL), (history_id, build_job_id))
    changed = cursor.rowcount == 1
    job = _required(cursor, sql, build_job_id)
    if not changed:
        raise BuildJobStateError(job, "record an install")
    return job


def end_lost_build_jobs(
    cursor: _Cursor,
    sql: Sql,
    *,
    live_workers: Collection[str] | None,
    now: datetime,
    grace_seconds: float,
) -> tuple[BuildJob, ...]:
    """End each ``building`` job whose worker is lost as ``failed`` with :data:`WORKER_LOST_CAUSE`.

    A worker is lost when it is not in ``live_workers``, the identifiers of the workers that the
    work pool reports online with a recent heartbeat (record 0056). ``None`` means that the pool
    gave no detail of its workers: no job is ended for that reason then, because a snapshot without
    detail says nothing about one worker. A job taken less than ``grace_seconds`` ago is not ended,
    as the liveness reconciler leaves a claimed run alone in its first seconds.

    The backstop: a job whose ``deadline_at`` passed by ``grace_seconds`` is ended whatever the pool
    reports, ``None`` included. Its worker ends the build at ``deadline_at``, so a job still
    ``building`` after the grace period has a worker that no longer reports.

    Each end is a compare-and-set on the state and the worker, so a job that its worker ended
    meanwhile stays as its worker ended it. No other worker takes a lost job (FR-074).

    Returns the jobs that this call ended, in the order of their identifiers.
    """
    live = None if live_workers is None else frozenset(live_workers)
    cursor.execute(sql(_SELECT_BUILDING), ())
    candidates = sorted((_job_from_row(row) for row in cursor.fetchall()), key=lambda job: job.build_job_id)
    ended: list[BuildJob] = []
    for job in candidates:
        if job.started_at is None:
            continue
        overdue = job.deadline_at is not None and (now - job.deadline_at).total_seconds() >= grace_seconds
        worker_gone = live is not None and job.worker_identity not in live
        if worker_gone and max(0.0, (now - job.started_at).total_seconds()) < grace_seconds:
            worker_gone = False
        if not (overdue or worker_gone):
            continue
        cursor.execute(sql(_END_LOST), (WORKER_LOST_CAUSE, _utc_iso(now), job.build_job_id, job.worker_identity))
        if cursor.rowcount == 1:
            ended.append(_required(cursor, sql, job.build_job_id))
    return tuple(ended)


def end_waiting_build_job(cursor: _Cursor, sql: Sql, build_job_id: str, *, now: datetime) -> BuildJob:
    """End one ``waiting`` job as ``failed`` with :data:`NOT_TAKEN_CAUSE`, and return its row.

    The Sync API calls it when the orchestrator did not confirm the flow run of the job: no worker
    will take the job, and an administrator who sends the install again gets a new job, so the
    first one cannot run beside it. A job that a worker took meanwhile is not changed.

    Raises:
        BuildJobNotFoundError: there is no such job.
        BuildJobStateError: the job is not ``waiting``.
    """
    cursor.execute(sql(_END_WAITING), (NOT_TAKEN_CAUSE, _utc_iso(now), build_job_id))
    changed = cursor.rowcount == 1
    job = _required(cursor, sql, build_job_id)
    if not changed:
        raise BuildJobStateError(job, "end before a worker takes it")
    return job


def end_waiting_build_jobs(cursor: _Cursor, sql: Sql, *, now: datetime, limit_seconds: float) -> tuple[BuildJob, ...]:
    """End each ``waiting`` job requested ``limit_seconds`` ago or more as ``failed`` with :data:`NOT_TAKEN_CAUSE`.

    No worker took such a job: its ``started_at`` and ``worker_identity`` stay empty. Each end is
    a compare-and-set on the state, so a job that a worker takes meanwhile is not ended.

    Returns the jobs that this call ended, in the order of their identifiers.
    """
    cursor.execute(sql(_SELECT_WAITING), ())
    candidates = sorted((_job_from_row(row) for row in cursor.fetchall()), key=lambda job: job.build_job_id)
    ended: list[BuildJob] = []
    for job in candidates:
        if (now - job.requested_at).total_seconds() < limit_seconds:
            continue
        cursor.execute(sql(_END_WAITING), (NOT_TAKEN_CAUSE, _utc_iso(now), job.build_job_id))
        if cursor.rowcount == 1:
            ended.append(_required(cursor, sql, job.build_job_id))
    return tuple(ended)
