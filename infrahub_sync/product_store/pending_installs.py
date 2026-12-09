"""Statements and rows of ``adapter_pending_installs`` (spec 031, T267, T273; FR-034, FR-097).

A start of the Sync API installs the version of a maintained adapter that the list of the Sync package
names, when bootstrap needs it (``install``) or when the active version came from the listed repository
and directory and cannot run under this Sync release (``migration``). When that install cannot be made,
the start goes on and records one row for the adapter, with the cause code of the refusal. The adapter
list, the adapter page and the health check show the row, a run whose adapter has no active version
carries its cause, and the Sync API tries the install again every :data:`PENDING_RETRY_SECONDS`.

The row of an adapter is removed when a later attempt succeeds, when the start no longer needs the
install, and in the transaction of any install that makes a version of the adapter active.

``store.py`` holds the transactions; this module holds what they execute with their cursor, as
``worker_readiness.py`` does. The row holds a cause code or the class name of an error, never its text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal

from infrahub_sync.product_store.worker_readiness import stored_time

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sync.product_store.adapter_versions import Sql
    from infrahub_sync.product_store.store import _Cursor

__all__ = ["PENDING_RETRY_SECONDS", "PendingInstall", "PendingKind"]

PENDING_RETRY_SECONDS: Final = 300
"""How often the Sync API tries a pending install again (decision of T267)."""

PendingKind = Literal["install", "migration"]

TABLE: Final = "adapter_pending_installs"
_FIELDS: Final = ("adapter_name", "kind", "adapter_version", "tag", "git_commit", "cause", "recorded_at")
_SELECT: Final = f"SELECT {', '.join(_FIELDS)} FROM {TABLE} ORDER BY adapter_name"  # noqa: S608 - module constants only.
_DELETE: Final = f"DELETE FROM {TABLE} WHERE adapter_name = ?"  # noqa: S608 - module constants only.
_INSERT: Final = f"INSERT INTO {TABLE} ({', '.join(_FIELDS)}) VALUES ({', '.join('?' for _ in _FIELDS)})"  # noqa: S608 - module constants only.

SCHEMA: Final = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    adapter_name TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('install', 'migration')),
    adapter_version TEXT NOT NULL, tag TEXT NOT NULL, git_commit TEXT NOT NULL,
    cause TEXT NOT NULL, recorded_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class PendingInstall:
    """The install of a listed version that a start could not make, and its cause.

    ``kind`` is ``install`` for the install of bootstrap and ``migration`` for the replacement of an
    active version that cannot run. ``adapter_version``, ``tag`` and ``git_commit`` are those of the
    list. ``cause`` is the cause code of the refusal, or the class name of an unexpected error.
    ``recorded_at`` is the time of the last attempt.
    """

    adapter_name: str
    kind: PendingKind
    adapter_version: str
    tag: str
    git_commit: str
    cause: str
    recorded_at: datetime


def _from_row(row: Sequence[Any]) -> PendingInstall:
    return PendingInstall(
        adapter_name=str(row[0]),
        kind="migration" if str(row[1]) == "migration" else "install",
        adapter_version=str(row[2]),
        tag=str(row[3]),
        git_commit=str(row[4]),
        cause=str(row[5]),
        recorded_at=datetime.fromisoformat(str(row[6])),
    )


def write_pending(cursor: _Cursor, sql: Sql, pending: PendingInstall) -> None:
    """Write the row of one adapter in place of its earlier row."""
    cursor.execute(sql(_DELETE), (pending.adapter_name,))
    cursor.execute(
        sql(_INSERT),
        (
            pending.adapter_name,
            pending.kind,
            pending.adapter_version,
            pending.tag,
            pending.git_commit,
            pending.cause,
            stored_time(pending.recorded_at),
        ),
    )


def clear_pending(cursor: _Cursor, sql: Sql, adapter_name: str) -> None:
    """Remove the row of one adapter, when it has one."""
    cursor.execute(sql(_DELETE), (adapter_name,))


def read_pending(cursor: _Cursor, sql: Sql) -> tuple[PendingInstall, ...]:
    """Return every row, by adapter name."""
    cursor.execute(sql(_SELECT))
    return tuple(_from_row(row) for row in cursor.fetchall())
