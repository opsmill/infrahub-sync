"""Statements for the registered versions of adapters (spec 031, data-model.md, table ``adapter_versions``).

Every function takes a cursor and the store's placeholder translator, so the caller owns the
connection and the transaction, as in ``product_store/stored_credentials.py``. ``store.py``
imports this module, never the reverse at run time.

A row is never deleted. Its ``state`` moves ``registered`` → ``removed`` → ``registered``, and its
``sha256`` never changes (research R7). ``sha256`` is the SHA-256 of the stored source, which the
table ``adapter_version_sources`` holds (``adapter_sources_stored.py``).

A registration inserts with ``ON CONFLICT DO NOTHING`` and, when the key exists, locks the row
before it reads it. Two registrations of one key at the same time therefore meet no error of
the driver: the second one waits for the first, reads its row and compares the checksums.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from importlib import metadata
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

from packaging.version import Version

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES, parse_declaration
from infrahub_sync.adapter_files.libraries import SYNC_DISTRIBUTION_NAME, packaged_provided_libraries
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.product_store.models import (
    AdapterVersion,
    AdapterVersionPage,
    AdapterVersionRef,
    NewAdapterVersion,
    normalized_adapter_version,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterFileDeclaration
    from infrahub_sync.configuration.capabilities import DeclarationSource
    from infrahub_sync.product_store.adapter_installs import ActiveVersion
    from infrahub_sync.product_store.run_adapter_uses import RunAdapterUse
    from infrahub_sync.product_store.store import _Cursor

    # Turns the ``?`` placeholders of a statement into the placeholders of the store's driver.
    Sql = Callable[[str], str]

# What a registration or a removal did to the row.
AdapterVersionOutcome = Literal["registered", "unchanged", "restored", "removed"]

_FIELDS = (
    "adapter_name",
    "adapter_version",
    "sha256",
    "declaration",
    "sync_versions",
    "libraries",
    "origin",
    "state",
    "registered_by",
    "registered_at",
    "removed_by",
    "removed_at",
    "adapter_source_name",
    "adapter_source_address",
    "git_reference",
    "directory",
    "git_commit",
    "lock_sha256",
)
# SQLite and PostgreSQL both accept ``ON CONFLICT ... DO NOTHING``. On PostgreSQL the statement
# waits for a registration of the same key that has not committed yet, and then inserts nothing.
_INSERT_VERSION = (
    f"INSERT INTO adapter_versions ({', '.join(_FIELDS)}) "  # noqa: S608 - module constants only.
    f"VALUES ({', '.join('?' for _ in _FIELDS)}) "
    "ON CONFLICT (adapter_name, adapter_version) DO NOTHING"
)
_SELECT_VERSIONS = f"SELECT {', '.join(_FIELDS)} FROM adapter_versions"  # noqa: S608 - module constants only.
_BY_KEY = " WHERE adapter_name = ? AND adapter_version = ?"
_SELECT_VERSION = _SELECT_VERSIONS + _BY_KEY
# Changes no value and takes the lock of the row until the transaction ends: a row lock on
# PostgreSQL, the write lock of the database on SQLite.
_LOCK_VERSION = "UPDATE adapter_versions SET state = state WHERE adapter_name = ? AND adapter_version = ?"
# The origin is the one of the install that returns the version.
_RESTORE_VERSION = (
    "UPDATE adapter_versions SET state = 'registered', origin = ?, "
    "registered_by = ?, registered_at = ?, removed_by = NULL, removed_at = NULL "
    "WHERE adapter_name = ? AND adapter_version = ?"
)
_REMOVE_VERSION = (
    "UPDATE adapter_versions SET state = 'removed', removed_by = ?, removed_at = ? "
    "WHERE adapter_name = ? AND adapter_version = ?"
)
_SELECT_REGISTERED_OF_NAME = _SELECT_VERSIONS + " WHERE adapter_name = ? AND state = 'registered'"
# Byte order on both dialects, as for the names of stored credentials. A version is ordered as
# text here: the order is stable for paging, and it is not the order of versions.
_COLLATION: dict[str, str] = {"sqlite": "", "postgresql": ' COLLATE "C"'}
_LIST_NAME = "adapter_name = ?"
_LIST_REGISTERED = "state = 'registered'"
_LIST_AFTER = "(adapter_name{c} > ? OR (adapter_name = ? AND adapter_version{c} > ?))"
_LIST_ORDER = " ORDER BY adapter_name{c}, adapter_version{c} LIMIT ?"


class AdapterVersionExistsError(ValueError):
    """The adapter name and version are registered with another checksum (FR-014).

    ``sha256`` is the checksum of the row and ``state`` its state. The message names the adapter
    and the version, and repeats no checksum.
    """

    def __init__(self, existing: AdapterVersion) -> None:
        self.adapter_name = existing.adapter_name
        self.adapter_version = existing.adapter_version
        self.sha256 = existing.sha256
        self.state = existing.state
        super().__init__(
            f"the adapter {existing.adapter_name!r} already has a version {existing.adapter_version!r} "
            "with another checksum"
        )


class AdapterVersionNotFoundError(LookupError):
    """No row exists for this adapter name and version."""

    def __init__(self, adapter_name: str, adapter_version: str) -> None:
        self.adapter_name = adapter_name
        self.adapter_version = adapter_version
        super().__init__(f"the adapter {adapter_name!r} has no version {adapter_version!r}")


@dataclass(frozen=True)
class AdapterVersionChange:
    """The row after a registration or a removal, and what the request did to it.

    ``registered``: a new row. ``restored``: a removed row returned to ``registered``.
    ``removed``: a registered row moved to ``removed``. ``unchanged``: the row already had the
    state that the request asked for, and nothing was written.
    """

    version: AdapterVersion
    outcome: AdapterVersionOutcome

    @property
    def changed(self) -> bool:
        """Return whether the request wrote the row."""
        return self.outcome != "unchanged"


def _utc_iso(value: datetime) -> str:
    """Format an aware time in UTC, as the other tables of the store hold their times."""
    if value.utcoffset() is None:
        msg = "adapter version timestamps must include a timezone"
        raise ValueError(msg)
    return value.astimezone(UTC).isoformat()


def _version_from_row(row: Sequence[Any]) -> AdapterVersion:
    values = dict(zip(_FIELDS, row, strict=True))
    values["declaration"] = json.loads(values["declaration"])
    return AdapterVersion.model_validate(values)


def _key_or_none(adapter_name: str, adapter_version: str) -> tuple[str, str] | None:
    """Return the key as the table holds it, or ``None`` for a text that is not a version."""
    try:
        return adapter_name, normalized_adapter_version(adapter_version)
    except ValueError:
        return None


def read_adapter_version(cursor: _Cursor, sql: Sql, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
    """Return the row of one adapter version in any state, or ``None``.

    ``adapter_version`` is normalized first, so ``1.0`` and ``1.0.0`` are two versions, and
    ``1.0.0`` and ``v1.0.0`` are one.
    """
    key = _key_or_none(adapter_name, adapter_version)
    if key is None:
        return None
    cursor.execute(sql(_SELECT_VERSION), key)
    row = cursor.fetchone()
    return None if row is None else _version_from_row(row)


def register_adapter_version(
    cursor: _Cursor, sql: Sql, new: NewAdapterVersion, *, actor: str, now: datetime
) -> AdapterVersionChange:
    """Record one adapter version, or find that it is recorded already.

    - No row for the key: the row is inserted with the state ``registered``.
    - A registered row with the same ``sha256``: nothing changes, whatever else the request
      states. The origin of the first registration stays.
    - A removed row with the same ``sha256``: the row returns to ``registered``, with the
      account, the time and the origin of this request.

    Raises:
        AdapterVersionExistsError: a row exists for the key with another ``sha256``, in any state.
    """
    at = _utc_iso(now)
    key = (new.adapter_name, new.adapter_version)
    cursor.execute(
        sql(_INSERT_VERSION),
        (
            *key,
            new.sha256,
            json.dumps(new.declaration, sort_keys=True, separators=(",", ":")),
            new.sync_versions,
            new.libraries,
            new.origin,
            "registered",
            actor,
            at,
            None,
            None,
            new.adapter_source_name,
            new.adapter_source_address,
            new.git_reference,
            new.directory,
            new.git_commit,
            new.lock_sha256,
        ),
    )
    inserted = cursor.rowcount == 1
    if not inserted:
        cursor.execute(sql(_LOCK_VERSION), key)
    cursor.execute(sql(_SELECT_VERSION), key)
    row = cursor.fetchone()
    if row is None:
        # The insert found a row and the lock found none: no statement of the store deletes one.
        msg = "the row of an adapter version disappeared during its registration"
        raise RuntimeError(msg)
    existing = _version_from_row(row)
    if inserted:
        return AdapterVersionChange(existing, "registered")
    if existing.sha256 != new.sha256:
        raise AdapterVersionExistsError(existing)
    if existing.state == "registered":
        return AdapterVersionChange(existing, "unchanged")
    cursor.execute(sql(_RESTORE_VERSION), (new.origin, actor, at, *key))
    cursor.execute(sql(_SELECT_VERSION), key)
    return AdapterVersionChange(_version_from_row(_required(cursor.fetchone())), "restored")


def _required(row: Sequence[Any] | None) -> Sequence[Any]:
    if row is None:
        msg = "the row of an adapter version disappeared while its transaction held its lock"
        raise RuntimeError(msg)
    return row


def lock_adapter_version(cursor: _Cursor, sql: Sql, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
    """Lock the row of one adapter version until the transaction ends, and return it in any state, or ``None``.

    ``None`` also for a text that is not a version.
    """
    key = _key_or_none(adapter_name, adapter_version)
    if key is None:
        return None
    cursor.execute(sql(_LOCK_VERSION), key)
    cursor.execute(sql(_SELECT_VERSION), key)
    row = cursor.fetchone()
    return None if row is None else _version_from_row(row)


def registered_versions_of(cursor: _Cursor, sql: Sql, adapter_name: str) -> tuple[AdapterVersion, ...]:
    """Return every version of an adapter in the state ``registered``, in no stated order."""
    cursor.execute(sql(_SELECT_REGISTERED_OF_NAME), (adapter_name,))
    return tuple(_version_from_row(row) for row in cursor.fetchall())


def mark_removed(cursor: _Cursor, sql: Sql, version: AdapterVersion, *, actor: str, now: datetime) -> AdapterVersion:
    """Move a registered version whose row the caller locked to ``removed``, and return the row.

    ``actor`` is an account identifier, or the reserved actor of an automatic removal.
    """
    key = (version.adapter_name, version.adapter_version)
    cursor.execute(sql(_REMOVE_VERSION), (actor, _utc_iso(now), *key))
    cursor.execute(sql(_SELECT_VERSION), key)
    return _version_from_row(_required(cursor.fetchone()))


def list_adapter_versions(
    cursor: _Cursor,
    sql: Sql,
    *,
    dialect: str,
    limit: int,
    adapter_name: str | None = None,
    include_removed: bool = False,
    after: tuple[str, str] | None = None,
) -> AdapterVersionPage:
    """Return one page of adapter versions, by adapter name and then by the text of the version.

    ``after`` is the adapter name and the version of the last item of the page before: the sort
    key that the cursor of ``service/paging.py`` carries. The order of the versions of one
    adapter is the byte order of their text (``1.10.0`` comes before ``1.9.0``); it is stable,
    and it is not the order of versions. :func:`newest_supported_version` orders versions.

    Raises:
        ValueError: ``limit`` is lower than 1.
    """
    if limit < 1:
        msg = "limit must be at least 1"
        raise ValueError(msg)
    collation = _COLLATION[dialect]
    conditions: list[str] = []
    parameters: list[Any] = []
    if adapter_name is not None:
        conditions.append(_LIST_NAME)
        parameters.append(adapter_name)
    if not include_removed:
        conditions.append(_LIST_REGISTERED)
    if after is not None:
        conditions.append(_LIST_AFTER.format(c=collation))
        parameters.extend((after[0], after[0], after[1]))
    statement = _SELECT_VERSIONS
    if conditions:
        statement += " WHERE " + " AND ".join(conditions)
    # One row past the page tells whether another page follows.
    cursor.execute(sql(statement + _LIST_ORDER.format(c=collation)), (*parameters, limit + 1))
    rows = cursor.fetchall()
    return AdapterVersionPage(
        items=tuple(_version_from_row(row) for row in rows[:limit]),
        has_more=len(rows) > limit,
    )


def newest_supported_version(cursor: _Cursor, sql: Sql, adapter_name: str, sync_version: str) -> AdapterVersion | None:
    """Return the registered version of an adapter with the highest version that supports a Sync version.

    A removed version is never returned. A version supports ``sync_version`` when its
    ``sync_versions`` includes it; a pre-release of Sync is a version like any other
    (:meth:`NewAdapterVersion.supports_sync_version`). Versions are ordered as versions, so
    ``1.10.0`` is newer than ``1.9.0``.
    """
    cursor.execute(sql(_SELECT_REGISTERED_OF_NAME), (adapter_name,))
    supported = [
        version
        for version in (_version_from_row(row) for row in cursor.fetchall())
        if version.supports_sync_version(sync_version)
    ]
    if not supported:
        return None
    # `1.0` and `1.0.0` are two registered versions that `Version` orders as equal. The text of
    # the version breaks the tie, so the answer does not depend on the order of the rows.
    return max(supported, key=lambda version: (Version(version.adapter_version), version.adapter_version))


# --- What a configuration version was validated with -----------------------------------------------
#
# Statements for ``configuration_version_adapters`` (data-model.md). The statements of
# ``run_adapter_uses`` are in ``product_store/run_adapter_uses.py``.

SOURCE_ROLE: Final = "source"
"""The role of a row of ``configuration_version_adapters`` for the adapter that the source names."""
DESTINATION_ROLE: Final = "destination"
"""The role of a row for the destination adapter version that a run validated with (spec 031, T278, T281).

Decided by the product owner on 2026-12-08. The Infrahub adapter of the Sync package gets no row.
"""

# Serializes, on PostgreSQL, the transactions that read whether an adapter has a registered version
# and the registrations of a version of that adapter: no row exists to lock before the first
# version is registered. SQLite takes its write lock before the first read of a transaction, so it
# needs no counterpart. The transaction-level lock is released at commit or rollback.
POSTGRESQL_ADAPTER_NAME_LOCK: Final = (
    "SELECT pg_advisory_xact_lock(hashtextextended('infrahub_sync.product_store.adapter_name.' "
    "|| current_schema() || '.' || ?, 0))"
)
# A second validation of the same pair writes nothing: a row is never updated.
_INSERT_VALIDATION = (
    "INSERT INTO configuration_version_adapters "
    "(config_id, registry_version, role, adapter_name, adapter_version, validated_at) VALUES (?, ?, ?, ?, ?, ?) "
    "ON CONFLICT (config_id, registry_version, role, adapter_version) DO NOTHING"
)
_SELECT_VALIDATIONS = (
    "SELECT registry_version, adapter_name, adapter_version FROM configuration_version_adapters "
    "WHERE config_id = ? AND role = ?"
)
_VALIDATIONS_OF_VERSION = " AND registry_version = ?"
_SELECT_ANY_REGISTERED_OF_NAME = (
    "SELECT 1 FROM adapter_versions WHERE adapter_name = ? AND state = 'registered' LIMIT 1"
)


class ConfigurationAdapterChangedError(RuntimeError):
    """The active version of an adapter is not the one that the caller validated with.

    An install or a start committed between the validation of a sync configuration and the
    transaction that records it (``409 config-adapter-changed``), or the version that the
    loading step read is no longer active. Nothing was written. The caller sends the request
    again.
    """

    def __init__(self, config_id: str | None) -> None:
        self.config_id = config_id
        super().__init__("the active version of the adapter changed after the sync configuration was validated")


@dataclass(frozen=True)
class ValidatedAdapter:
    """The adapter version that the caller validated a sync configuration with, given to the store transaction.

    The transaction requires that this version is still the active version of the adapter.
    """

    adapter_name: str
    adapter_version: str

    @property
    def ref(self) -> AdapterVersionRef:
        """Return the adapter name and version."""
        return AdapterVersionRef(name=self.adapter_name, version=self.adapter_version)


def has_registered_version(cursor: _Cursor, sql: Sql, adapter_name: str) -> bool:
    """Return whether an adapter has a version in the state ``registered``."""
    cursor.execute(sql(_SELECT_ANY_REGISTERED_OF_NAME), (adapter_name,))
    return cursor.fetchone() is not None


def record_validation(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    *,
    config_id: str,
    registry_version: int,
    adapter: ValidatedAdapter,
    now: datetime,
    role: str = SOURCE_ROLE,
) -> None:
    """Record that a configuration version was validated with an adapter version for ``role`` (FR-022a).

    A pair that is recorded already stays as it is: a row is never updated.
    """
    cursor.execute(
        sql(_INSERT_VALIDATION),
        (config_id, registry_version, role, adapter.adapter_name, adapter.adapter_version, _utc_iso(now)),
    )


def read_validations(
    cursor: _Cursor, sql: Sql, config_id: str, registry_version: int | None = None, role: str = SOURCE_ROLE
) -> dict[int, tuple[AdapterVersionRef, ...]]:
    """Return, by configuration version, each adapter version that it was validated with for ``role``.

    With ``registry_version``, only that version is read. The adapter versions of one
    configuration version are in the order of versions.
    """
    statement = _SELECT_VALIDATIONS
    parameters: list[Any] = [config_id, role]
    if registry_version is not None:
        statement += _VALIDATIONS_OF_VERSION
        parameters.append(registry_version)
    cursor.execute(sql(statement), tuple(parameters))
    found: dict[int, list[AdapterVersionRef]] = {}
    for row in cursor.fetchall():
        found.setdefault(int(row[0]), []).append(AdapterVersionRef(name=str(row[1]), version=str(row[2])))
    return {
        version: tuple(sorted(refs, key=lambda ref: (ref.name, Version(ref.version))))
        for version, refs in found.items()
    }


# --- The declaration that a sync configuration is validated with ---------------------------------------------


@lru_cache(maxsize=1)
def installed_sync_version() -> str:
    """Return the version of this Sync, as the registration of an adapter file reads it.

    The version of the installed Sync distribution when there is one, and otherwise the one of
    the provided libraries file of the Sync package (``adapter_files.libraries``).
    """
    try:
        return metadata.version(SYNC_DISTRIBUTION_NAME)
    except metadata.PackageNotFoundError:
        return packaged_provided_libraries().sync_version


def declaration_of(version: AdapterVersion) -> AdapterFileDeclaration:
    """Return the declaration that the row of an adapter version holds.

    The row holds the document of the file, which the registration parsed with the same rules.

    Raises:
        AdapterDeclarationError: the stored document is not a declaration.
    """
    return declaration_of_document(version.declaration)


def declaration_of_document(document: Mapping[str, Any]) -> AdapterFileDeclaration:
    """Return the declaration of a document as an adapter version row or a new version holds it.

    Raises:
        AdapterDeclarationError: the document is not a declaration.
    """
    return parse_declaration(json.dumps(dict(document)).encode())


class ActiveVersionReader(Protocol):
    """What :func:`active_adapter_version` reads; ``ProductProjection`` provides it."""

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        """Return the row of one adapter version in any state, or ``None``."""
        ...

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        """Return the active version of an adapter, or ``None`` when it has none."""
        ...


class AdapterRegistryReader(ActiveVersionReader, Protocol):
    """What a :class:`RegistryDeclarationSource` reads; ``ProductProjection`` provides it."""

    def read_run_adapter_use(self, run_id: str, role: str = SOURCE_ROLE) -> RunAdapterUse | None:
        """Return the adapter version that a run loaded for ``role``, the source by default, or ``None``."""
        ...


def active_adapter_version(reader: ActiveVersionReader, adapter_name: str) -> AdapterVersion | None:
    """Return the row of the active version of an adapter, or ``None`` when it has none.

    The adapter of the Sync package (``infrahub``) never has an active version
    (FR-022b).
    """
    if adapter_name in SYNC_ADAPTER_NAMES:
        return None
    active = reader.read_active_version(adapter_name)
    if active is None:
        return None
    version = reader.read_adapter_version(active.adapter_name, active.adapter_version)
    if version is None:
        # The row of the active version refers to the row of the adapter version.
        msg = "the active version of an adapter has no row"
        raise RuntimeError(msg)
    return version


class RegistryDeclarationSource:
    """The declarations that one sync configuration is validated with (spec 031, FR-022, FR-025, research R12).

    For the adapter that the source of the sync configuration names, the declaration is the one of its
    active version (FR-022). A source adapter with no active version has no
    declaration, so validation reports ``missing-adapter`` (FR-025). The destination adapter
    named by ``destination_name``, when it is not part of Sync and is not the source adapter,
    gets the declaration of its active version too (spec 036, FR-010); with no active version it
    has none, and validation reports ``missing-adapter``. Every other name gets its declaration
    from ``fallback``: the Sync package unless the caller gives another source. The Infrahub
    adapter is part of Sync and always comes from ``fallback``, as a source and as a destination
    (FR-022b).

    Build one with :meth:`for_configuration`. The object reads
    the registry once, when it is built, so every reader of one request sees one adapter version.
    ``validated`` is the version of the source adapter in the form that the store transaction
    takes: the transaction refuses the registration when the active version is another one by then
    (``ConfigurationAdapterChangedError``, ``409 config-adapter-changed``). The version of the
    destination adapter is not part of ``validated``: the first plan with a destination version
    validates the configuration version with it and records the pass with the role
    ``destination`` (spec 031, T278, ``validate_version_for_destination``).
    """

    def __init__(
        self,
        source_name: str,
        *,
        version: AdapterVersion | None = None,
        destination_name: str | None = None,
        destination_version: AdapterVersion | None = None,
        fallback: DeclarationSource = PACKAGED_DECLARATIONS,
    ) -> None:
        self._source_name = source_name
        self._version = version
        self._fallback = fallback
        self._declaration = None if version is None else declaration_of(version)
        # The destination is read from the registry only when it is an installed adapter other
        # than the source; otherwise `get` answers for it as for any other name.
        self._destination_name = destination_name if _installed_destination(source_name, destination_name) else None
        self._destination_declaration = None if destination_version is None else declaration_of(destination_version)

    @property
    def adapter_version(self) -> AdapterVersion | None:
        """Return the adapter version that gives the declaration of the source, or ``None``."""
        return self._version

    @property
    def validated(self) -> ValidatedAdapter | None:
        """Return the adapter version of this source in the form that the store transaction takes."""
        if self._version is None:
            return None
        return ValidatedAdapter(self._version.adapter_name, self._version.adapter_version)

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration with exactly this name, or ``None``.

        ``None`` for the source adapter, or for an installed destination adapter, means that the
        adapter has no active version: validation then reports ``missing-adapter``.
        """
        if name in SYNC_ADAPTER_NAMES:
            return self._fallback.get(name)
        if name == self._source_name:
            return self._declaration
        if name == self._destination_name:
            return self._destination_declaration
        return self._fallback.get(name)

    @classmethod
    def for_configuration(
        cls,
        reader: AdapterRegistryReader,
        source_name: str,
        *,
        destination_name: str | None,
        fallback: DeclarationSource = PACKAGED_DECLARATIONS,
    ) -> RegistryDeclarationSource:
        """Return the declarations for a sync configuration, of a new configuration or of an existing one.

        The source adapter gets its active version, whatever adapter an earlier version of the
        configuration named (FR-022). The destination adapter ``destination_name`` gets its active
        version when it is not part of Sync and is not the source adapter (spec 036, FR-010).
        """
        return cls(
            source_name,
            version=active_adapter_version(reader, source_name),
            destination_name=destination_name,
            destination_version=_active_destination_version(reader, source_name, destination_name),
            fallback=fallback,
        )


def _installed_destination(source_name: str, destination_name: str | None) -> bool:
    """Return whether the destination adapter is read from the registry: not part of Sync, not the source."""
    return (
        destination_name is not None and destination_name not in SYNC_ADAPTER_NAMES and destination_name != source_name
    )


def _active_destination_version(
    reader: ActiveVersionReader, source_name: str, destination_name: str | None
) -> AdapterVersion | None:
    """Return the active version of an installed destination adapter, or ``None``."""
    if destination_name is None or not _installed_destination(source_name, destination_name):
        return None
    return active_adapter_version(reader, destination_name)


def declarations_with_destination(
    reader: ActiveVersionReader,
    source_name: str,
    destination_name: str | None,
    *,
    fallback: DeclarationSource = PACKAGED_DECLARATIONS,
) -> RegistryDeclarationSource:
    """Return ``fallback`` with the declaration of the active version of an installed destination adapter.

    For a caller that gives the declaration of the source adapter apart, as ``validate_for_adapter``
    takes it: the source adapter has no declaration in the result. The destination adapter
    ``destination_name``, when it is not part of Sync and is not the source adapter, gets the
    declaration of its active version, or none when it has no active version (spec 036, FR-010).
    Every other name gets its declaration from ``fallback``.
    """
    return RegistryDeclarationSource(
        source_name,
        destination_name=destination_name,
        destination_version=_active_destination_version(reader, source_name, destination_name),
        fallback=fallback,
    )


def declarations_of_configuration(
    reader: AdapterRegistryReader,
    source_name: str,
    *,
    destination_name: str | None = None,
    run_id: str | None = None,
    fallback: DeclarationSource = PACKAGED_DECLARATIONS,
) -> RegistryDeclarationSource:
    """Return the declarations that a run of a configuration reads its settings with.

    The credential release and the worker call this function (research R12, "Which declaration
    each reader uses"). It refuses nothing.

    - With ``run_id``, when the run recorded the adapter version that it loaded
      (``run_adapter_uses``) for the adapter that the source names: the declaration of that
      adapter version. The row of an adapter version is never deleted, so a run keeps its
      declaration after an install of another version, and after a removal of
      the version.
    - Otherwise: the declaration of the active version of the adapter, and the declarations of
      ``fallback`` for an adapter that has none. This is what a reader gets before the run
      starts its plan, for example when the run is created.

    The destination adapter ``destination_name``, when it is not part of Sync and is not the source
    adapter, follows the same rule with the role ``destination``: the declaration of the version
    that the run recorded for its destination (spec 031, T281), or else of its active version
    (spec 036, FR-010).
    """
    destination_version = _destination_version_of_run(reader, source_name, destination_name, run_id)
    used = None if run_id is None else reader.read_run_adapter_use(run_id)
    if used is not None and used.adapter_name == source_name and source_name not in SYNC_ADAPTER_NAMES:
        loaded = reader.read_adapter_version(used.adapter_name, used.adapter_version)
        if loaded is not None:
            return RegistryDeclarationSource(
                source_name,
                version=loaded,
                destination_name=destination_name,
                destination_version=destination_version,
                fallback=fallback,
            )
    return RegistryDeclarationSource(
        source_name,
        version=active_adapter_version(reader, source_name),
        destination_name=destination_name,
        destination_version=destination_version,
        fallback=fallback,
    )


def _destination_version_of_run(
    reader: AdapterRegistryReader, source_name: str, destination_name: str | None, run_id: str | None
) -> AdapterVersion | None:
    """Return the destination version that the run ``run_id`` recorded, else the active one, or ``None``.

    ``None`` for a destination that is part of Sync or is the source adapter. A run records the
    version of its destination with the role ``destination`` when a stage loads it (spec 031, T281).
    """
    if destination_name is None or not _installed_destination(source_name, destination_name):
        return None
    used = None if run_id is None else reader.read_run_adapter_use(run_id, role=DESTINATION_ROLE)
    if used is not None and used.adapter_name == destination_name:
        recorded = reader.read_adapter_version(used.adapter_name, used.adapter_version)
        if recorded is not None:
            return recorded
    return active_adapter_version(reader, destination_name)
