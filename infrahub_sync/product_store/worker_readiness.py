"""Statements and rows of ``adapter_worker_readiness`` (spec 031, T251; FR-016, FR-034a, FR-095).

Each sync worker records the adapter versions that it has ready and its last pre-heat error in one row,
keyed by its host name and the start time of its pre-heat. The pre-heat thread of the worker writes the
row after each pre-heat pass and every :data:`READINESS_REFRESH_SECONDS`; the alive-file loop never writes
it. Each write removes the rows that no worker refreshed for :data:`READINESS_STALE_SECONDS`, and every
read ignores them too, so a row stays out of the counts when every worker stopped. The Sync API writes a
row with the role ``sync-api`` from the step that makes it pre-heat the Infrahub adapter (T281); only the
rows of the role ``sync-worker`` are counted.

``store.py`` holds the transactions; this module holds what they execute with their cursor, as
``adapter_installs.py`` does. The row holds a cause code or the class name of an error, never its text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sync.product_store.adapter_versions import Sql
    from infrahub_sync.product_store.store import _Cursor

__all__ = [
    "READINESS_REFRESH_SECONDS",
    "READINESS_STALE_SECONDS",
    "ReadyVersion",
    "WorkerReadiness",
    "WorkerRole",
    "ready_counts",
]

READINESS_REFRESH_SECONDS: Final = 60
"""How often the pre-heat thread of a worker writes its row when nothing else happens."""
READINESS_STALE_SECONDS: Final = 180
"""The age after which the row of a worker is removed by a write and ignored by a read."""

WorkerRole = Literal["sync-worker", "sync-api"]

TABLE: Final = "adapter_worker_readiness"
_FIELDS: Final = (
    "host_name",
    "started_at",
    "role",
    "ready_versions",
    "last_error_code",
    "last_error_adapter",
    "last_error_version",
    "last_error_at",
    "refreshed_at",
)
_UPDATED: Final = tuple(name for name in _FIELDS if name not in {"host_name", "started_at"})
_SELECT: Final = f"SELECT {', '.join(_FIELDS)} FROM {TABLE} WHERE refreshed_at >= ? ORDER BY host_name, started_at"  # noqa: S608 - module constants only.
_DELETE_STALE: Final = f"DELETE FROM {TABLE} WHERE refreshed_at < ?"  # noqa: S608 - module constants only.
_UPDATE: Final = (
    f"UPDATE {TABLE} SET {', '.join(f'{name} = ?' for name in _UPDATED)} "  # noqa: S608 - module constants only.
    "WHERE host_name = ? AND started_at = ?"
)
_INSERT: Final = f"INSERT INTO {TABLE} ({', '.join(_FIELDS)}) VALUES ({', '.join('?' for _ in _FIELDS)})"  # noqa: S608 - module constants only.

SCHEMA: Final = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    host_name TEXT NOT NULL, started_at TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('sync-worker', 'sync-api')),
    ready_versions TEXT NOT NULL,
    last_error_code TEXT, last_error_adapter TEXT, last_error_version TEXT, last_error_at TEXT,
    refreshed_at TEXT NOT NULL,
    PRIMARY KEY (host_name, started_at)
);
"""


@dataclass(frozen=True)
class ReadyVersion:
    """One adapter version whose installed directory and manifest exist on a worker."""

    name: str
    version: str
    sha256: str


@dataclass(frozen=True)
class WorkerReadiness:  # pylint: disable=too-many-instance-attributes
    """The row of one worker: what it has ready, and its last pre-heat error.

    ``last_error_code`` is a cause code, or the class name of the error, of the last pre-heat pass
    that failed; a pass with no error clears it and the three fields after it.
    """

    host_name: str
    started_at: datetime
    role: WorkerRole
    ready_versions: tuple[ReadyVersion, ...]
    last_error_code: str | None
    last_error_adapter: str | None
    last_error_version: str | None
    last_error_at: datetime | None
    refreshed_at: datetime


def stored_time(value: datetime) -> str:
    """Format an aware time in UTC with a fixed width, so that two stored times compare as text."""
    if value.utcoffset() is None:
        msg = "readiness times must include a timezone"
        raise ValueError(msg)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def _ready_text(versions: Sequence[ReadyVersion]) -> str:
    document = [{"name": item.name, "version": item.version, "sha256": item.sha256} for item in versions]
    return json.dumps(document, sort_keys=True, separators=(",", ":"))


def _ready_versions(text: str) -> tuple[ReadyVersion, ...]:
    try:
        document = json.loads(text)
        return tuple(ReadyVersion(str(item["name"]), str(item["version"]), str(item["sha256"])) for item in document)
    except (ValueError, TypeError, KeyError):
        # A row that cannot be read counts no version as ready.
        return ()


def _time_or_none(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _from_row(row: Sequence[Any]) -> WorkerReadiness:
    role = str(row[2])
    return WorkerReadiness(
        host_name=str(row[0]),
        started_at=datetime.fromisoformat(str(row[1])),
        role="sync-api" if role == "sync-api" else "sync-worker",
        ready_versions=_ready_versions(str(row[3])),
        last_error_code=None if row[4] is None else str(row[4]),
        last_error_adapter=None if row[5] is None else str(row[5]),
        last_error_version=None if row[6] is None else str(row[6]),
        last_error_at=_time_or_none(row[7]),
        refreshed_at=datetime.fromisoformat(str(row[8])),
    )


def write_readiness(cursor: _Cursor, sql: Sql, readiness: WorkerReadiness, *, stale_before: datetime) -> None:
    """Write the row of one worker in place, then remove the rows refreshed before ``stale_before``."""
    values = {
        "role": readiness.role,
        "ready_versions": _ready_text(readiness.ready_versions),
        "last_error_code": readiness.last_error_code,
        "last_error_adapter": readiness.last_error_adapter,
        "last_error_version": readiness.last_error_version,
        "last_error_at": None if readiness.last_error_at is None else stored_time(readiness.last_error_at),
        "refreshed_at": stored_time(readiness.refreshed_at),
    }
    key = (readiness.host_name, stored_time(readiness.started_at))
    cursor.execute(sql(_UPDATE), (*(values[name] for name in _UPDATED), *key))
    if cursor.rowcount == 0:
        cursor.execute(sql(_INSERT), (*key, *(values[name] for name in _UPDATED)))
    cursor.execute(sql(_DELETE_STALE), (stored_time(stale_before),))


def read_readiness(cursor: _Cursor, sql: Sql, *, fresh_after: datetime) -> tuple[WorkerReadiness, ...]:
    """Return the rows refreshed at or after ``fresh_after``, by host name and start time."""
    cursor.execute(sql(_SELECT), (stored_time(fresh_after),))
    return tuple(_from_row(row) for row in cursor.fetchall())


def ready_counts(rows: Sequence[WorkerReadiness]) -> dict[tuple[str, str, str], int]:
    """Return, for each version by its name, number and checksum, how many sync workers have it ready.

    Only the rows of the role ``sync-worker`` count (FR-095): the row of the Sync API does not.
    """
    counts: dict[tuple[str, str, str], int] = {}
    for row in rows:
        if row.role != "sync-worker":
            continue
        for item in set(row.ready_versions):
            key = (item.name, item.version, item.sha256)
            counts[key] = counts.get(key, 0) + 1
    return counts
