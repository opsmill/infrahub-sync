"""Statements and results of an install and an activation of an adapter version (spec 031, phase 11).

``store.py`` holds the transaction of an install (``install_adapter_version``) and of an activation
(``activate_adapter_version``): it takes the lock of the adapter name, then the lock of the row of
``adapter_active_versions`` (:func:`lock_active_version`), validates the configurations with the
declaration of the version, and writes. The removal of a kept version (:func:`remove_kept_version`)
and the automatic removal (:func:`expire_versions`, FR-058) take the same locks first. This module holds what that transaction reads and writes
with its cursor, and the results that it returns. Every function takes a cursor and the store's
placeholder translator, as the functions of ``product_store/adapter_versions.py`` do. ``store.py``
imports this module, never the reverse at run time.

The tables (data-model.md):

- ``adapter_active_versions``: the active version of each adapter. A row is inserted by the first
  install and never deleted.
- ``adapter_history``: each install, activation and activation by a start. A row is never changed.
- ``adapter_history_findings``: the warning of one history entry, without the message of a finding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Final, Literal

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

__all__ = [
    "EXPIRY_ACTOR",
    "EXPIRY_REASON",
    "KEPT_VERSIONS",
    "START_REASON_ACTIVE_CANNOT_RUN",
    "START_REASON_NO_ACTIVE_VERSION",
    "ActiveVersion",
    "AdapterAction",
    "AdapterOverview",
    "AdapterOverviewPage",
    "AdapterVersionActiveError",
    "AdapterVersionNotKeptError",
    "HistoryEntry",
    "HistoryFinding",
    "HistoryPage",
    "InstallSource",
    "InvalidConfiguration",
    "InvalidVersion",
    "NotValidConfiguration",
    "ValidatedVersion",
]

# The reserved actor of an automatic removal (FR-058). No account has this identifier, and no
# request acts as it.
EXPIRY_ACTOR: Final = "sync:expiry"
# The reason that the event of an automatic removal holds (contracts/http-api.md, "Automatic removal").
EXPIRY_REASON: Final = "kept-versions-limit"
# The number of versions of an adapter that Sync keeps besides the active version (FR-058).
KEPT_VERSIONS: Final = 5
# The fixed reasons of a history entry of a start, which name its cause (data-model.md, FR-032).
START_REASON_NO_ACTIVE_VERSION: Final = "start: the adapter had no active version"
START_REASON_ACTIVE_CANNOT_RUN: Final = "start: the active version cannot run under this Sync release"

HistoryAction = Literal["install", "activate", "start"]
SourceKind = Literal["archive", "adapter-source", "file", "image"]
# What an install did to the row of the version: ``registered`` for a new row, ``restored`` for a
# removed row that the same file returns to ``registered``, ``unchanged`` for a registered row.
# An activation and a check have ``unchanged``.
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
    "build_job_id",
    "invalid_configurations",
    "recorded_at",
    "reserved_name_override",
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
# The entry that first installed a version, whose source an activation copies.
_SELECT_FIRST_SOURCE = (
    "SELECT source_kind, source, build_job_id, reserved_name_override FROM adapter_history "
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
    """The adapter version is the active version of its adapter (FR-043, ``409 adapter-version-active``).

    A removal of the active version and an activation of the active version are refused. ``version``
    is the row, which did not change.
    """

    def __init__(self, version: AdapterVersion) -> None:
        self.version = version
        super().__init__(
            f"the version {version.adapter_version!r} of the adapter {version.adapter_name!r} is the active version"
        )


class AdapterVersionNotKeptError(RuntimeError):
    """The file of the adapter version was removed, so it cannot be activated (``409 adapter-version-not-kept``)."""

    def __init__(self, version: AdapterVersion) -> None:
        self.version = version
        super().__init__(
            f"the file of the version {version.adapter_version!r} of the adapter {version.adapter_name!r} was removed"
        )


@dataclass(frozen=True)
class InstallSource:
    """Where the file of an install came from, as the history entry records it (FR-057).

    ``details`` holds copies: for ``archive`` the checksum of the archive, for ``adapter-source``
    the name and the address of the adapter source, the reference, the directory and the commit.
    Never a token. ``reserved_name_override`` is true for a prebuilt file that an administrator
    installed under a reserved name with the option ``allow_reserved_name`` (decision of
    2026-12-01, FR-020); an activation copies it with the rest of the source.
    """

    kind: SourceKind
    details: Mapping[str, str] = field(default_factory=dict)
    build_job_id: str | None = None
    reserved_name_override: bool = False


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
    """What an install, an activation or a check of one adapter version did (contracts/http-api.md).

    ``version`` is the row of the version, or ``None`` for a check of a version that has no row.
    ``sha256`` is ``None`` for a check of a source, which reads the declaration only and builds no
    file.
    ``history_id`` is ``None`` for a check, and for an install of the version that is active
    already: nothing changed then. ``validated`` is the number of configurations whose source
    names the adapter; ``configurations_not_valid`` is the warning. ``expired`` holds each version
    that the automatic removal moved to ``removed`` after this action, the oldest first, with
    ``file_deleted`` once the facade has deleted its object.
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
    """One row of ``adapter_history``, with whether the file of its version is kept (FR-057).

    ``reserved_name_override`` is true when the file was a prebuilt file installed under a reserved
    name with the option ``allow_reserved_name`` (decision of 2026-12-01).
    """

    history_id: str
    adapter_name: str
    adapter_version: str
    sha256: str
    action: HistoryAction
    previous_version: str | None
    actor: str
    reason: str
    source_kind: SourceKind
    source: dict[str, str]
    build_job_id: str | None
    invalid_configurations: int
    recorded_at: datetime
    file_kept: bool
    reserved_name_override: bool = False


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
    return value.astimezone(timezone.utc).isoformat()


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
    validate (install, activation, removal), calls this function before it locks a row of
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


def first_source_of(cursor: _Cursor, sql: Sql, version: AdapterVersion) -> InstallSource:
    """Return the source of the history entry that first installed a version, which an activation copies.

    A version with no such entry, such as one that an earlier build registered, gets the source
    of its origin: ``image`` for a version that a start added, ``file`` otherwise.
    """
    cursor.execute(sql(_SELECT_FIRST_SOURCE), (version.adapter_name, version.adapter_version))
    row = cursor.fetchone()
    if row is None:
        return InstallSource(kind="image" if version.origin == "image" else "file")
    return InstallSource(
        kind=row[0], details=json.loads(str(row[1])), build_job_id=row[2], reserved_name_override=bool(row[3])
    )


def insert_history(
    cursor: _Cursor,
    sql: Sql,
    *,
    history_id: str,
    version: AdapterVersion,
    action: HistoryAction,
    previous_version: str | None,
    actor: str,
    reason: str,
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
            source.build_job_id,
            len(invalid),
            utc_iso(now),
            source.reserved_name_override,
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
        reason=str(values["reason"]),
        source_kind=values["source_kind"],
        source=json.loads(str(values["source"])),
        build_job_id=None if values["build_job_id"] is None else str(values["build_job_id"]),
        invalid_configurations=int(values["invalid_configurations"]),
        recorded_at=datetime.fromisoformat(str(values["recorded_at"])),
        file_kept=row[len(_HISTORY_FIELDS)] == "registered",
        # SQLite returns 0 or 1 for a BOOLEAN column; PostgreSQL returns a bool.
        reserved_name_override=bool(values["reserved_name_override"]),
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


def versions_to_expire(
    versions: Sequence[AdapterVersion], active_version: str, *, kept: int = KEPT_VERSIONS
) -> tuple[AdapterVersion, ...]:
    """Return the registered versions that FR-058 no longer keeps, the oldest first.

    The ``kept`` versions installed or added most recently (by ``registered_at``) are kept, and the
    active version in addition. Two versions with the same time are ordered by the text of their
    version, so the answer does not depend on the order of the rows.
    """
    newest_first = sorted(
        (version for version in versions if version.state == "registered"),
        key=lambda version: (version.registered_at, version.adapter_version),
        reverse=True,
    )
    keep = {version.adapter_version for version in newest_first[:kept]} | {active_version}
    return tuple(reversed([version for version in newest_first if version.adapter_version not in keep]))


def expire_versions(
    cursor: _Cursor, sql: Sql, adapter_name: str, active_version: str, *, now: datetime
) -> tuple[AdapterVersionChange, ...]:
    """Move each version that FR-058 no longer keeps to ``removed``, the oldest first, and return them.

    The caller holds the lock of the adapter name and of the active version, so no other
    transaction installs, activates or removes a version of the adapter meanwhile. The caller
    writes the events and deletes the objects after the transaction.
    """
    changes: list[AdapterVersionChange] = []
    for version in versions_to_expire(registered_versions_of(cursor, sql, adapter_name), active_version):
        removed = mark_removed(cursor, sql, version, actor=EXPIRY_ACTOR, now=now)
        changes.append(AdapterVersionChange(removed, "removed"))
    return tuple(changes)


def remove_kept_version(
    cursor: _Cursor,
    sql: Sql,
    adapter_name: str,
    adapter_version: str,
    *,
    actor: str,
    now: datetime,
    active_version: str | None,
) -> AdapterVersionChange:
    """Lock one adapter version, check that it is not the active version, and move it to ``removed``.

    The caller holds the lock of the adapter name and of the row of ``adapter_active_versions``
    (:func:`lock_active_version`), and passes the active version that it read: an activation of
    the same version takes the same locks first, so a removal and an activation of one version
    never both succeed (FR-042). The row and the history entries stay, so an earlier run, an
    earlier configuration version and the history still show the name and the version (FR-044).
    The caller deletes the object after this transaction commits.

    A version that is removed already is returned with the outcome ``unchanged``.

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
    return AdapterVersionChange(mark_removed(cursor, sql, existing, actor=actor, now=now), "removed")
