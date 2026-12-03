"""Statements for the adapter sources (spec 031, data-model.md, ``adapter_sources``, FR-072, FR-072a).

An adapter source is a Git repository that an administrator names once: a name, an ``https://``
address and an optional access token. A build request names an adapter source and never a token
(FR-061). The address of an adapter source never changes: a token is released only for the address
stored with it (FR-069); to change the address, an administrator deletes the adapter source and
creates another.

The store never holds a token. The service layer encrypts it with the key of stored credentials and
hands the store the key identifier, the nonce and the ciphertext (:class:`EncryptedValue`), as base64
text, bound to the name and the address of the row.

A deletion locks the row first, then refuses while a build job of the adapter source is ``waiting``
or ``building`` (FR-072). The creation of a build job of an adapter source (T163) takes the same lock
first, so one of the two waits for the other: a deletion that waited sees the new job and is refused,
and a creation that waited finds no adapter source.

Every function takes a cursor and the store's placeholder translator, so the caller owns the
connection and the transaction. ``store.py`` imports this module, never the reverse at run time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from infrahub_sync.product_store.adapter_access_value import (
    EncryptedValue,
    encrypted_columns,
    encrypted_from_columns,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub_sync.product_store.store import _Cursor

    # Turns the ``?`` placeholders of a statement into the placeholders of the store's driver.
    Sql = Callable[[str], str]

__all__ = [
    "AdapterSource",
    "AdapterSourceExistsError",
    "AdapterSourceInUseError",
    "AdapterSourceNotFoundError",
]

_FIELDS = (
    "name",
    "address",
    "token_key_id",
    "token_nonce",
    "token_ciphertext",
    "created_by",
    "created_at",
    "updated_by",
    "updated_at",
)
_INSERT = (
    f"INSERT INTO adapter_sources ({', '.join(_FIELDS)}) "  # noqa: S608 - module constants only.
    f"VALUES ({', '.join('?' for _ in _FIELDS)})"
)
_SELECT = f"SELECT {', '.join(_FIELDS)} FROM adapter_sources"  # noqa: S608 - module constants only.
_SELECT_ONE = _SELECT + " WHERE name = ?"
# Byte order on both dialects, as the stored credentials are listed.
_LIST_ORDER: dict[str, str] = {"sqlite": " ORDER BY name", "postgresql": ' ORDER BY name COLLATE "C"'}
# Changes no value and takes the lock of the row until the transaction ends: a row lock on
# PostgreSQL, the write lock of the database on SQLite.
_LOCK = "UPDATE adapter_sources SET name = name WHERE name = ?"
_UPDATE_TOKEN = (
    "UPDATE adapter_sources SET token_key_id = ?, token_nonce = ?, token_ciphertext = ?, updated_by = ?, "
    "updated_at = ? WHERE name = ? AND address = ?"
)
_SELECT_JOBS_IN_PROGRESS = (
    "SELECT build_job_id FROM adapter_build_jobs WHERE adapter_source_name = ? "
    "AND state IN ('waiting', 'building') ORDER BY build_job_id"
)
_DELETE = "DELETE FROM adapter_sources WHERE name = ?"


class AdapterSourceExistsError(ValueError):
    """An adapter source already has this name (``409 adapter-source-exists``)."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"an adapter source already has the name {name!r}")


class AdapterSourceNotFoundError(LookupError):
    """No adapter source has this name, or it no longer has the address it was read with."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"no adapter source has the name {name!r}")


class AdapterSourceInUseError(RuntimeError):
    """A build job of the adapter source is ``waiting`` or ``building`` (``409 adapter-source-in-use``)."""

    def __init__(self, name: str, build_job_ids: Sequence[str]) -> None:
        self.name = name
        self.build_job_ids = tuple(build_job_ids)
        super().__init__(f"a build job of the adapter source {name!r} is waiting or building")


@dataclass(frozen=True)
class AdapterSource:
    """One row of ``adapter_sources``. ``token`` is the encrypted token, or ``None`` for a public repository."""

    name: str
    address: str
    token: EncryptedValue | None = field(repr=False)
    created_by: str
    created_at: datetime
    updated_by: str | None = None
    updated_at: datetime | None = None


def _utc_iso(value: datetime) -> str:
    if value.utcoffset() is None:
        msg = "the times of an adapter source must include a timezone"
        raise ValueError(msg)
    return value.astimezone(timezone.utc).isoformat()


def _time(value: Any) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _source_from_row(row: Sequence[Any]) -> AdapterSource:
    created_at = _time(row[6])
    assert created_at is not None
    return AdapterSource(
        name=str(row[0]),
        address=str(row[1]),
        token=encrypted_from_columns(row[2], row[3], row[4]),
        created_by=str(row[5]),
        created_at=created_at,
        updated_by=None if row[7] is None else str(row[7]),
        updated_at=_time(row[8]),
    )


def read_adapter_source(cursor: _Cursor, sql: Sql, name: str) -> AdapterSource | None:
    """Return the adapter source with this name, or ``None``."""
    cursor.execute(sql(_SELECT_ONE), (name,))
    row = cursor.fetchone()
    return None if row is None else _source_from_row(row)


def list_adapter_sources(
    cursor: _Cursor, sql: Sql, *, dialect: Literal["sqlite", "postgresql"]
) -> tuple[AdapterSource, ...]:
    """Return every adapter source, by name in byte order."""
    cursor.execute(sql(_SELECT + _LIST_ORDER[dialect]))
    return tuple(_source_from_row(row) for row in cursor.fetchall())


def create_adapter_source(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    *,
    name: str,
    address: str,
    token: EncryptedValue | None,
    actor: str,
    now: datetime,
) -> AdapterSource:
    """Insert a new adapter source.

    Raises:
        AdapterSourceExistsError: an adapter source already has this name, read before the insert.
            A creation at the same moment is refused by the primary key, with the driver's error,
            which the store method turns into this error.
    """
    if read_adapter_source(cursor, sql, name) is not None:
        raise AdapterSourceExistsError(name)
    cursor.execute(sql(_INSERT), (name, address, *encrypted_columns(token), actor, _utc_iso(now), None, None))
    created = read_adapter_source(cursor, sql, name)
    assert created is not None
    return created


def set_adapter_source_token(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    *,
    name: str,
    address: str,
    token: EncryptedValue | None,
    actor: str,
    now: datetime,
) -> AdapterSource:
    """Replace the token of an adapter source, or remove it with ``token`` ``None``.

    ``address`` is the address that the token was encrypted for: the row must still hold it.

    Raises:
        AdapterSourceNotFoundError: no adapter source has this name and this address.
    """
    cursor.execute(sql(_UPDATE_TOKEN), (*encrypted_columns(token), actor, _utc_iso(now), name, address))
    if cursor.rowcount != 1:
        raise AdapterSourceNotFoundError(name)
    changed = read_adapter_source(cursor, sql, name)
    assert changed is not None
    return changed


def delete_adapter_source(cursor: _Cursor, sql: Sql, name: str) -> AdapterSource:
    """Lock the adapter source, check that no build job of it is in progress, and remove it.

    The build jobs and the history entries keep their copies of the name and the address.

    Returns:
        The adapter source as it was, for the event of the deletion.

    Raises:
        AdapterSourceNotFoundError: no adapter source has this name.
        AdapterSourceInUseError: a build job of the adapter source is ``waiting`` or ``building``.
            Nothing was removed.
    """
    cursor.execute(sql(_LOCK), (name,))
    source = read_adapter_source(cursor, sql, name)
    if source is None:
        raise AdapterSourceNotFoundError(name)
    cursor.execute(sql(_SELECT_JOBS_IN_PROGRESS), (name,))
    jobs = [str(row[0]) for row in cursor.fetchall()]
    if jobs:
        raise AdapterSourceInUseError(name, jobs)
    cursor.execute(sql(_DELETE), (name,))
    return source


def lock_adapter_source(cursor: _Cursor, sql: Sql, name: str) -> AdapterSource | None:
    """Take the lock of the adapter source and return it, or ``None`` when there is none (for T163)."""
    cursor.execute(sql(_LOCK), (name,))
    return read_adapter_source(cursor, sql, name)
