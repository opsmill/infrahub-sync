"""Statements and results of an install of an adapter version (spec 031, phase 11).

``store.py`` holds the transaction of an install (``install_adapter_version``): it takes the lock of
the adapter name, then the lock of the row of ``adapter_active_versions``
(:func:`lock_active_version`), validates the configurations with the declaration of the version,
and writes. The version installed most recently is the active version (FR-051); an install of the
same name, version and checksum makes it active again (FR-014). In the same transaction, the
expiry task (:func:`expire_sources`, FR-096) removes the stored source of each other version of the
adapter that no unfinished run uses. An administrator removes a version that is not active
(:func:`remove_kept_version`, decision of the product owner of 2026-12-08); it takes the same locks
first, and an unfinished run does not keep the version from it. This module holds what these
transactions read and write with their cursor, and the results that they return. Every function
takes a cursor and the store's placeholder translator, as the functions of
``product_store/adapter_versions.py`` do. ``store.py`` imports this module, never the reverse at
run time.

The tables (data-model.md):

- ``adapter_active_versions``: the active version of each adapter. A row is inserted by the first
  install and never deleted.
- ``adapter_history``: each install and each install by a start. A row is never changed.
- ``adapter_history_findings``: the warning of one history entry, without the message of a finding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, Literal

from infrahub_sync.product_store.adapter_sources_stored import remove_source
from infrahub_sync.product_store.adapter_versions import (
    AdapterVersionChange,
    AdapterVersionNotFoundError,
    lock_adapter_version,
    mark_removed,
    registered_versions_of,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub_sync.configuration.models import ValidationFinding
    from infrahub_sync.product_store.adapter_versions import Sql
    from infrahub_sync.product_store.models import AdapterVersion
    from infrahub_sync.product_store.store import _Cursor
    from infrahub_sync.product_store.worker_readiness import WorkerReadiness

__all__ = [
    "ADAPTERS_CHANNEL",
    "EXPIRY_ACTOR",
    "ActiveVersion",
    "AdapterAction",
    "AdapterOverview",
    "AdapterOverviewPage",
    "AdapterRemoval",
    "AdapterVersionActiveError",
    "HistoryEntry",
    "HistoryFinding",
    "HistoryPage",
    "InstallSource",
    "InvalidConfiguration",
    "InvalidVersion",
    "NotValidConfiguration",
    "ValidatedVersion",
]

# The channel of the notification that the install transaction sends on PostgreSQL (FR-094, T250). It
# carries the adapter name only; a worker trusts nothing in it and reads the active versions again.
ADAPTERS_CHANNEL: Final = "infrahub_sync_adapters"
_NOTIFY: Final = "SELECT pg_notify(?, ?)"

# The reserved actor of the expiry task, which removes the stored source of a version (FR-096,
# decision of T262). No account has this identifier, and no request acts as it.
EXPIRY_ACTOR: Final = "sync:expiry"
# The versions of an adapter that an unfinished run uses (FR-093, FR-096). A run is unfinished:
# - while it has no ``finished_at``, or an execution that has not ended (a verify of a withdrawn plan
#   runs while the run is ``cancelled`` and finished);
# - while its saved plan can still be applied (``planned``);
# - while its interrupted write can still be resumed: it requires reconciliation and is not cancelled,
#   as ``resume_view.run_is_resumable`` reads it, also after a later verify or resume ended ``failed``.
#   An interrupted plan (``interrupted`` without reconciliation) is planned again, never resumed.
# Every role counts.
_SELECT_VERSIONS_OF_UNFINISHED_RUNS = (
    "SELECT DISTINCT uses.adapter_version FROM run_adapter_uses AS uses "
    "JOIN product_runs AS runs ON runs.run_id = uses.run_id "
    "WHERE uses.adapter_name = ? AND (runs.finished_at IS NULL OR runs.phase = 'planned' "
    "OR (runs.reconciliation_required AND runs.phase <> 'cancelled') "
    "OR EXISTS (SELECT 1 FROM prefect_executions AS executions "
    "WHERE executions.run_id = runs.run_id AND executions.terminal_at IS NULL))"
)

HistoryAction = Literal["install", "start"]
SourceKind = Literal["adapter-source"]
# What an install did to the row of the version: ``registered`` for a new row, ``restored`` for a
# removed row that the same file returns to ``registered``, ``unchanged`` for a registered row.
# A check has ``unchanged``.
InstallOutcome = Literal["registered", "restored", "unchanged"]

_ACTIVE_FIELDS = ("adapter_name", "adapter_version", "history_id", "updated_at")
_SELECT_ACTIVE = f"SELECT {', '.join(_ACTIVE_FIELDS)} FROM adapter_active_versions WHERE adapter_name = ?"  # noqa: S608 - module constants only.
_SELECT_ALL_ACTIVE = f"SELECT {', '.join(_ACTIVE_FIELDS)} FROM adapter_active_versions"  # noqa: S608 - module constants only.
# Changes no value and takes the lock of the row until the transaction ends, as the lock of an
# adapter version does. With no row, nothing is locked: the caller holds the lock of the adapter
# name, which covers the first install.
_LOCK_ACTIVE = "UPDATE adapter_active_versions SET history_id = history_id WHERE adapter_name = ?"
_INSERT_ACTIVE = (
    "INSERT INTO adapter_active_versions (adapter_name, adapter_version, history_id, updated_at) VALUES (?, ?, ?, ?)"
)
_UPDATE_ACTIVE = (
    "UPDATE adapter_active_versions SET adapter_version = ?, history_id = ?, updated_at = ? WHERE adapter_name = ?"
)
_HISTORY_FIELDS = (
    "history_id",
    "adapter_name",
    "adapter_version",
    "sha256",
    "action",
    "previous_version",
    "actor",
    "reason",
    "source_kind",
    "source",
    "invalid_configurations",
    "recorded_at",
)
_INSERT_HISTORY = (
    f"INSERT INTO adapter_history ({', '.join(_HISTORY_FIELDS)}) "  # noqa: S608 - module constants only.
    f"VALUES ({', '.join('?' for _ in _HISTORY_FIELDS)})"
)
# Each entry with whether the file of its version is kept: the row of the version is ``registered``.
_SELECT_HISTORY = (
    f"SELECT {', '.join('history.' + name for name in _HISTORY_FIELDS)}, versions.state "  # noqa: S608 - module constants only.
    "FROM adapter_history AS history JOIN adapter_versions AS versions "
    "ON versions.adapter_name = history.adapter_name AND versions.adapter_version = history.adapter_version "
    "WHERE history.adapter_name = ?"
)
_HISTORY_AFTER = " AND (history.recorded_at < ? OR (history.recorded_at = ? AND history.history_id < ?))"
_HISTORY_ORDER = " ORDER BY history.recorded_at DESC, history.history_id DESC LIMIT ?"
_HISTORY_BY_ID = " AND history.history_id = ?"
# The entry that first installed a version: the provenance of the version.
_SELECT_FIRST_SOURCE = (
    "SELECT source_kind, source FROM adapter_history "
    "WHERE adapter_name = ? AND adapter_version = ? AND action IN ('install', 'start') "
    "ORDER BY recorded_at, history_id LIMIT 1"
)
_INSERT_FINDINGS = (
    "INSERT INTO adapter_history_findings (history_id, config_id, registry_version, latest, findings) "
    "VALUES (?, ?, ?, ?, ?)"
)
_SELECT_FINDINGS = (
    "SELECT config_id, registry_version, latest, findings FROM adapter_history_findings WHERE history_id = ?"
)
# The names of the adapters that have a version, for the list of adapters, in the byte order of the name.
# One row per adapter. `GROUP BY`, not `DISTINCT`: PostgreSQL refuses a `DISTINCT` whose `ORDER BY` holds
# the collated expression, which the select list does not hold.
_SELECT_ADAPTER_NAMES = "SELECT adapter_name FROM adapter_versions"
_NAMES_COLLATION: dict[str, str] = {"sqlite": "", "postgresql": ' COLLATE "C"'}
_SELECT_ALL_VERSIONS_OF_NAME = "SELECT adapter_version FROM adapter_versions WHERE adapter_name = ?"
# The configurations in the order of their registration, with their name.
_SELECT_CONFIGURATIONS = "SELECT config_id, name FROM configurations ORDER BY created_at, config_id"
# The versions that an install validates: the latest one, and each one that a schedule that is
# not deleted names (FR-052).
_SELECT_LATEST_VERSION = "SELECT MAX(registry_version) FROM configuration_versions WHERE config_id = ?"
_SELECT_SCHEDULES_OF_CONFIGURATION = (
    "SELECT schedule_id, name, registry_version FROM schedules WHERE config_id = ? AND state <> 'deleted'"
)


class AdapterVersionActiveError(RuntimeError):
    """The adapter version is the active version of its adapter (``409 adapter-version-active``).

    A removal of the active version is refused. ``version`` is the row, which did not change.
    """

    def __init__(self, version: AdapterVersion) -> None:
        self.version = version
        super().__init__(
            f"the version {version.adapter_version!r} of the adapter {version.adapter_name!r} is the active version"
        )


@dataclass(frozen=True)
class InstallSource:
    """Where the file of an install came from, as the history entry records it (FR-057).

    ``details`` holds copies: for ``adapter-source`` the name and the address of the adapter
    source, the reference, the directory and the commit. Never a token. The install of a prebuilt
    file and of an uploaded source archive are removed (FR-060 and FR-063 removed), and so are their
    kinds ``file`` and ``archive``.
    """

    kind: SourceKind
    details: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ActiveVersion:
    """The row of ``adapter_active_versions`` of one adapter."""

    adapter_name: str
    adapter_version: str
    history_id: str
    updated_at: datetime


@dataclass(frozen=True)
class ValidatedVersion:
    """One configuration version that an install validates, and the schedules that name it.

    ``latest`` is true for the latest version of the configuration. ``schedules`` holds the
    identifier and the name of each schedule, not deleted, that names the version, sorted.
    """

    registry_version: int
    latest: bool
    schedules: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class InvalidVersion:
    """One configuration version that has an error finding with the version of an action, and its findings."""

    registry_version: int
    latest: bool
    schedules: tuple[tuple[str, str], ...]
    findings: tuple[ValidationFinding, ...]


@dataclass(frozen=True)
class InvalidConfiguration:
    """One configuration of the warning of FR-053: its versions that are not valid, the highest first."""

    config_id: str
    name: str | None
    versions: tuple[InvalidVersion, ...]


@dataclass(frozen=True)
class AdapterAction:
    """What an install or a check of one adapter version did (contracts/http-api.md).

    ``version`` is the row of the version, or ``None`` for a check of a version that has no row.
    ``sha256`` is ``None`` for a check of a source, which reads the declaration only and builds no
    file.
    ``history_id`` is ``None`` for a check, and for an install of the version that is active
    already: nothing changed then. ``validated`` is the number of configurations whose source
    names the adapter; ``configurations_not_valid`` is the warning. ``expired`` holds each version
    whose stored source the expiry task removed in the transaction of the install (FR-096), by
    version.
    """

    adapter_name: str
    adapter_version: str
    sha256: str | None
    action: HistoryAction
    outcome: InstallOutcome
    previous_version: str | None
    check: bool
    history_id: str | None
    source: InstallSource
    version: AdapterVersion | None = None
    validated: int = 0
    configurations_not_valid: tuple[InvalidConfiguration, ...] = ()
    expired: tuple[AdapterVersionChange, ...] = ()

    @property
    def changed_active_version(self) -> bool:
        """Return whether the action made its version active."""
        return self.history_id is not None


@dataclass(frozen=True)
class HistoryEntry:
    """One row of ``adapter_history``, with whether the file of its version is kept (FR-057)."""

    history_id: str
    adapter_name: str
    adapter_version: str
    sha256: str
    action: HistoryAction
    previous_version: str | None
    actor: str
    reason: str | None
    source_kind: SourceKind
    source: dict[str, str]
    invalid_configurations: int
    recorded_at: datetime
    file_kept: bool


@dataclass(frozen=True)
class HistoryFinding:
    """One configuration version of the warning of a history entry: a row of ``adapter_history_findings``.

    ``findings`` holds the ``severity``, the ``code`` and the ``location`` of each finding, and no
    message.
    """

    config_id: str
    registry_version: int
    latest: bool
    findings: tuple[dict[str, str], ...]


@dataclass(frozen=True)
class AdapterOverview:
    """One adapter as the list and the page of an adapter show it (contracts/http-api.md).

    ``versions`` holds every version of the adapter, kept and removed. ``active`` is the row of
    its active version, or ``None``, and ``active_entry`` the history entry that made it active.
    ``configurations`` is the number of configurations whose latest version names the adapter.
    """

    name: str
    versions: tuple[AdapterVersion, ...]
    active: ActiveVersion | None
    active_entry: HistoryEntry | None
    configurations: int


@dataclass(frozen=True)
class AdapterOverviewPage:
    """One page of adapters, by name."""

    items: tuple[AdapterOverview, ...]
    has_more: bool


@dataclass(frozen=True)
class NotValidConfiguration:
    """One configuration version that the history entry of the active version listed, with no later validation."""

    config_id: str
    name: str | None
    registry_version: int


@dataclass(frozen=True)
class HistoryPage:
    """One page of the history of an adapter, newest first."""

    items: tuple[HistoryEntry, ...]
    has_more: bool


def utc_iso(value: datetime) -> str:
    """Format an aware time in UTC, as the other tables of the store hold their times."""
    if value.utcoffset() is None:
        msg = "adapter history timestamps must include a timezone"
        raise ValueError(msg)
    return value.astimezone(UTC).isoformat()


def _active_from_row(row: Sequence[Any]) -> ActiveVersion:
    return ActiveVersion(
        adapter_name=str(row[0]),
        adapter_version=str(row[1]),
        history_id=str(row[2]),
        updated_at=datetime.fromisoformat(str(row[3])),
    )


def read_active_version(cursor: _Cursor, sql: Sql, adapter_name: str) -> ActiveVersion | None:
    """Return the active version of an adapter, or ``None`` when it has none. Takes no lock."""
    cursor.execute(sql(_SELECT_ACTIVE), (adapter_name,))
    row = cursor.fetchone()
    return None if row is None else _active_from_row(row)


def read_active_versions(cursor: _Cursor, sql: Sql) -> tuple[ActiveVersion, ...]:
    """Return the active version of every adapter that has one, sorted by adapter name. Takes no lock."""
    cursor.execute(sql(_SELECT_ALL_ACTIVE))
    return tuple(sorted((_active_from_row(row) for row in cursor.fetchall()), key=lambda item: item.adapter_name))


def lock_active_version(cursor: _Cursor, sql: Sql, adapter_name: str) -> ActiveVersion | None:
    """Lock the row of the active version of an adapter until the transaction ends, and return it.

    The caller holds the lock of the adapter name already, which serializes the transactions of
    an adapter that has no row yet. Every transaction that changes the row, or reads it to
    validate (install, removal), calls this function before it locks a row of
    ``adapter_versions`` or a stored credential, so two of them cannot wait for each other.
    """
    cursor.execute(sql(_LOCK_ACTIVE), (adapter_name,))
    return read_active_version(cursor, sql, adapter_name)


def set_active_version(
    cursor: _Cursor,
    sql: Sql,
    *,
    current: ActiveVersion | None,
    adapter_name: str,
    adapter_version: str,
    history_id: str,
    now: datetime,
) -> None:
    """Make a version active; the caller holds the lock and passes the row that it read."""
    at = utc_iso(now)
    if current is None:
        cursor.execute(sql(_INSERT_ACTIVE), (adapter_name, adapter_version, history_id, at))
        return
    cursor.execute(sql(_UPDATE_ACTIVE), (adapter_version, history_id, at, adapter_name))


def notify_active_version(cursor: _Cursor, sql: Sql, adapter_name: str) -> None:
    """Send the notification of a new active version on PostgreSQL, in the caller's transaction (FR-094).

    ``NOTIFY`` takes no parameter, so the statement calls ``pg_notify``. PostgreSQL delivers the
    notification when the transaction commits, and drops it when the transaction is rolled back.
    """
    cursor.execute(sql(_NOTIFY), (ADAPTERS_CHANNEL, adapter_name))
    cursor.fetchall()


def first_source_of(cursor: _Cursor, sql: Sql, version: AdapterVersion) -> InstallSource:
    """Return the source of the history entry that first installed a version: its provenance.

    A version with no such entry, such as one that an earlier build registered, gets the source
    ``adapter-source`` with no details, because an account installs from an adapter source only.
    The Sync image carries no adapter, so no version comes from it (T222).
    """
    cursor.execute(sql(_SELECT_FIRST_SOURCE), (version.adapter_name, version.adapter_version))
    row = cursor.fetchone()
    if row is None:
        return InstallSource(kind="adapter-source")
    return InstallSource(kind=row[0], details=json.loads(str(row[1])))


def insert_history(
    cursor: _Cursor,
    sql: Sql,
    *,
    history_id: str,
    version: AdapterVersion,
    action: HistoryAction,
    previous_version: str | None,
    actor: str,
    reason: str | None,
    source: InstallSource,
    invalid: Sequence[InvalidConfiguration],
    now: datetime,
) -> None:
    """Write one history entry and the rows of its warning (FR-053, FR-057). A row is never changed."""
    cursor.execute(
        sql(_INSERT_HISTORY),
        (
            history_id,
            version.adapter_name,
            version.adapter_version,
            version.sha256,
            action,
            previous_version,
            actor,
            reason,
            source.kind,
            json.dumps(dict(source.details), sort_keys=True, separators=(",", ":")),
            len(invalid),
            utc_iso(now),
        ),
    )
    for configuration in invalid:
        for item in configuration.versions:
            findings = [
                {"severity": finding.severity, "code": finding.code, "location": finding.location}
                for finding in item.findings
            ]
            cursor.execute(
                sql(_INSERT_FINDINGS),
                (
                    history_id,
                    configuration.config_id,
                    item.registry_version,
                    item.latest,
                    json.dumps(findings, separators=(",", ":")),
                ),
            )


def _history_from_row(row: Sequence[Any]) -> HistoryEntry:
    values = dict(zip(_HISTORY_FIELDS, row[: len(_HISTORY_FIELDS)], strict=True))
    return HistoryEntry(
        history_id=str(values["history_id"]),
        adapter_name=str(values["adapter_name"]),
        adapter_version=str(values["adapter_version"]),
        sha256=str(values["sha256"]),
        action=values["action"],
        previous_version=None if values["previous_version"] is None else str(values["previous_version"]),
        actor=str(values["actor"]),
        reason=None if values["reason"] is None else str(values["reason"]),
        source_kind=values["source_kind"],
        source=json.loads(str(values["source"])),
        invalid_configurations=int(values["invalid_configurations"]),
        recorded_at=datetime.fromisoformat(str(values["recorded_at"])),
        file_kept=row[len(_HISTORY_FIELDS)] == "registered",
    )


def read_history(
    cursor: _Cursor,
    sql: Sql,
    adapter_name: str,
    *,
    limit: int,
    after: tuple[datetime, str] | None = None,
) -> HistoryPage:
    """Return one page of the history of an adapter, newest first (FR-059).

    ``after`` is the time and the identifier of the last entry of the page before.

    Raises:
        ValueError: ``limit`` is lower than 1.
    """
    if limit < 1:
        msg = "limit must be at least 1"
        raise ValueError(msg)
    statement = _SELECT_HISTORY
    parameters: list[Any] = [adapter_name]
    if after is not None:
        at = utc_iso(after[0])
        statement += _HISTORY_AFTER
        parameters.extend((at, at, after[1]))
    # One row past the page tells whether another page follows.
    cursor.execute(sql(statement + _HISTORY_ORDER), (*parameters, limit + 1))
    rows = cursor.fetchall()
    return HistoryPage(items=tuple(_history_from_row(row) for row in rows[:limit]), has_more=len(rows) > limit)


def read_history_entry(cursor: _Cursor, sql: Sql, adapter_name: str, history_id: str) -> HistoryEntry | None:
    """Return one history entry of an adapter, or ``None``."""
    cursor.execute(sql(_SELECT_HISTORY + _HISTORY_BY_ID), (adapter_name, history_id))
    row = cursor.fetchone()
    return None if row is None else _history_from_row(row)


def read_history_findings(cursor: _Cursor, sql: Sql, history_id: str) -> tuple[HistoryFinding, ...]:
    """Return the warning of one history entry, by configuration and then by version, the highest first."""
    cursor.execute(sql(_SELECT_FINDINGS), (history_id,))
    found = [
        HistoryFinding(
            config_id=str(row[0]),
            registry_version=int(row[1]),
            latest=bool(row[2]),
            findings=tuple(json.loads(str(row[3]))),
        )
        for row in cursor.fetchall()
    ]
    return tuple(sorted(found, key=lambda item: (item.config_id, -item.registry_version)))


def read_adapter_names(
    cursor: _Cursor,
    sql: Sql,
    *,
    dialect: str,
    limit: int,
    name: str | None = None,
    after: str | None = None,
) -> tuple[tuple[str, ...], bool]:
    """Return one page of the names of the adapters that have a version, and whether another page follows.

    Raises:
        ValueError: ``limit`` is lower than 1.
    """
    if limit < 1:
        msg = "limit must be at least 1"
        raise ValueError(msg)
    collation = _NAMES_COLLATION[dialect]
    conditions: list[str] = []
    parameters: list[Any] = []
    if name is not None:
        conditions.append("adapter_name = ?")
        parameters.append(name)
    if after is not None:
        conditions.append(f"adapter_name{collation} > ?")
        parameters.append(after)
    statement = _SELECT_ADAPTER_NAMES
    if conditions:
        statement += " WHERE " + " AND ".join(conditions)
    statement += f" GROUP BY adapter_name ORDER BY adapter_name{collation} LIMIT ?"
    # One row past the page tells whether another page follows.
    cursor.execute(sql(statement), (*parameters, limit + 1))
    names = tuple(str(row[0]) for row in cursor.fetchall())
    return names[:limit], len(names) > limit


def read_version_texts(cursor: _Cursor, sql: Sql, adapter_name: str) -> tuple[str, ...]:
    """Return the version of each row of an adapter, in any state, in no stated order."""
    cursor.execute(sql(_SELECT_ALL_VERSIONS_OF_NAME), (adapter_name,))
    return tuple(str(row[0]) for row in cursor.fetchall())


def read_configurations(cursor: _Cursor, sql: Sql) -> tuple[tuple[str, str | None], ...]:
    """Return every configuration with its name, in the order of their registration."""
    cursor.execute(sql(_SELECT_CONFIGURATIONS))
    return tuple((str(row[0]), None if row[1] is None else str(row[1])) for row in cursor.fetchall())


def read_validated_versions(cursor: _Cursor, sql: Sql, config_id: str) -> tuple[ValidatedVersion, ...]:
    """Return the versions of a configuration that an install validates (FR-052).

    The latest version, and each version that a schedule that is not deleted names, the highest
    version first. Empty for a configuration that has no version.
    """
    cursor.execute(sql(_SELECT_LATEST_VERSION), (config_id,))
    row = cursor.fetchone()
    if row is None or row[0] is None:
        return ()
    latest = int(row[0])
    schedules: dict[int, list[tuple[str, str]]] = {latest: []}
    cursor.execute(sql(_SELECT_SCHEDULES_OF_CONFIGURATION), (config_id,))
    for schedule_id, name, registry_version in cursor.fetchall():
        schedules.setdefault(int(registry_version), []).append((str(schedule_id), str(name)))
    return tuple(
        ValidatedVersion(
            registry_version=version, latest=version == latest, schedules=tuple(sorted(schedules[version]))
        )
        for version in sorted(schedules, reverse=True)
    )


def expire_sources(
    cursor: _Cursor, sql: Sql, adapter_name: str, active_version: str, *, now: datetime
) -> tuple[AdapterVersionChange, ...]:
    """Remove the stored source of each version of an adapter that FR-096 no longer keeps, and return them.

    The expiry task (``sync:expiry``) keeps the source of the active version and of each version that an
    unfinished run uses (FR-093). It removes the source of every other ``registered`` version and moves
    its row to ``removed`` with ``removed_by = sync:expiry``: ``state`` says whether the source is
    stored (decision of T261). The version row and the history rows stay (FR-044, FR-096). An install
    of the same name, version and checksum stores the source again (FR-014).

    The caller holds the lock of the adapter name and of the row of ``adapter_active_versions``, so no
    other install of the adapter changes the active version meanwhile, and writes the events. The
    versions are returned in the order of their text.
    """
    cursor.execute(sql(_SELECT_VERSIONS_OF_UNFINISHED_RUNS), (adapter_name,))
    kept = {str(row[0]) for row in cursor.fetchall()} | {active_version}
    changes: list[AdapterVersionChange] = []
    for version in sorted(registered_versions_of(cursor, sql, adapter_name), key=lambda row: row.adapter_version):
        if version.adapter_version in kept:
            continue
        remove_source(cursor, sql, adapter_name, version.adapter_version)
        removed = mark_removed(cursor, sql, version, actor=EXPIRY_ACTOR, now=now)
        changes.append(AdapterVersionChange(removed, "removed"))
    return tuple(changes)


@dataclass(frozen=True)
class AdapterRemoval:
    """What the transaction of a removal wrote and read, from which the answer of the removal is built (spec 037).

    The answer of the route shows the version, whether it is active and how many sync workers
    have it ready. The transaction reads the active version and the readiness rows with its own
    cursor, so the builder of the answer makes no store call while the transaction is open.
    """

    change: AdapterVersionChange
    active_version: str | None
    readiness: tuple[WorkerReadiness, ...]


def remove_kept_version(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    adapter_name: str,
    adapter_version: str,
    *,
    actor: str,
    now: datetime,
    active_version: str | None,
) -> AdapterVersionChange:
    """Lock one adapter version, refuse the active version, and remove it as the expiry task does.

    The caller holds the lock of the adapter name and of the row of ``adapter_active_versions``
    (:func:`lock_active_version`), and passes the active version that it read: an install takes the
    same locks first, so a removal never removes the version that an install made active. The stored
    source is removed and the row moves to ``removed`` with ``actor`` (decision of the product owner
    of 2026-12-08). An unfinished run does not keep the version: a later verify, apply or resume of
    its plan is refused with ``adapter-version-removed``. The row, the history entries and the run
    records stay (FR-044).

    A version that is removed already, by an account or by the expiry task, is returned with the
    outcome ``unchanged``.

    Raises:
        AdapterVersionNotFoundError: no row exists for the key.
        AdapterVersionActiveError: the version is the active version. Nothing was written.
    """
    existing = lock_adapter_version(cursor, sql, adapter_name, adapter_version)
    if existing is None:
        raise AdapterVersionNotFoundError(adapter_name, adapter_version)
    if existing.state == "removed":
        return AdapterVersionChange(existing, "unchanged")
    if existing.adapter_version == active_version:
        raise AdapterVersionActiveError(existing)
    remove_source(cursor, sql, adapter_name, adapter_version)
    return AdapterVersionChange(mark_removed(cursor, sql, existing, actor=actor, now=now), "removed")
