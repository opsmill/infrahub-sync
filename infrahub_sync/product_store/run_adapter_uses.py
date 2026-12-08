"""Statements for what a run loaded (spec 031, data-model.md, table ``run_adapter_uses``).

Every function takes a cursor and the store's placeholder translator, so the caller owns the
connection and the transaction, as in ``product_store/adapter_versions.py``.

The process of a run writes the row after it checked the installed directory against its manifest
and before it reads the source (research R10, step 8). The row holds copies of the adapter name,
the version, the checksum of the stored source, the commit SHA and the SHA-256 of the lock (FR-023,
T245), and no reference to ``adapter_versions``, so it stays readable after the adapter version is
removed (FR-044).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from infrahub_sync.product_store.models import AdapterVersionRef

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub_sync.product_store.store import _Cursor

    # Turns the ``?`` placeholders of a statement into the placeholders of the store's driver.
    Sql = Callable[[str], str]

SOURCE_ROLE = "source"
"""The role of the row of the adapter version that a run loaded for its source."""
DESTINATION_ROLE = "destination"
"""The role of the row of the destination adapter version that a plan loaded (spec 031, T278, T281).

Working assumption of 2026-12-08, not confirmed by the product owner. A run whose destination is
the Infrahub adapter of the Sync package loads nothing for it, so it has no such row.
"""


def _utc_iso(value: datetime) -> str:
    """Format an aware time in UTC, as the other tables of the store hold their times."""
    if value.utcoffset() is None:
        msg = "the time of a run adapter use must include a timezone"
        raise ValueError(msg)
    return value.astimezone(UTC).isoformat()


_RUN_ADAPTER_USE_FIELDS = ("run_id", "role", "adapter_name", "adapter_version", "sha256", "recorded_at")
# The facts that T233 added to the table (FR-023), written since T245. A row of an earlier run reads them as None.
_RECORDED_FACT_FIELDS = ("git_commit", "lock_sha256")
_READ_FIELDS = (*_RUN_ADAPTER_USE_FIELDS, *_RECORDED_FACT_FIELDS)
_WRITTEN_FIELDS = _READ_FIELDS
# One row for each run and role. A row is never updated and never deleted: a second record for
# the same run writes nothing, and the caller reads the row that the run has.
_INSERT_RUN_ADAPTER_USE = (
    f"INSERT INTO run_adapter_uses ({', '.join(_WRITTEN_FIELDS)}) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "  # noqa: S608 - module constants only.
    "ON CONFLICT (run_id, role) DO NOTHING"
)
_SELECT_RUN_ADAPTER_USE = f"SELECT {', '.join(_READ_FIELDS)} FROM run_adapter_uses WHERE run_id = ? AND role = ?"  # noqa: S608 - module constants only.


@dataclass(frozen=True)
class RunAdapterUse:
    """The adapter version that a run loaded for one role: a row of ``run_adapter_uses``.

    The row holds copies, so it stays readable after the adapter version is removed (FR-044).
    """

    run_id: str
    role: str
    adapter_name: str
    adapter_version: str
    sha256: str
    recorded_at: datetime
    git_commit: str | None = None
    lock_sha256: str | None = None

    @property
    def ref(self) -> AdapterVersionRef:
        """Return the adapter name and version."""
        return AdapterVersionRef(name=self.adapter_name, version=self.adapter_version)


def record_run_adapter_use(  # pylint: disable=too-many-arguments
    cursor: _Cursor,
    sql: Sql,
    *,
    run_id: str,
    adapter_name: str,
    adapter_version: str,
    sha256: str,
    now: datetime,
    git_commit: str | None = None,
    lock_sha256: str | None = None,
    role: str = SOURCE_ROLE,
) -> RunAdapterUse:
    """Record the adapter version that a run loaded for ``role``, and return the row of the run for that role.

    ``git_commit`` and ``lock_sha256`` are the commit SHA and the SHA-256 of the lock of the
    version (FR-023). A run has one row for each role, which is never changed. When the run has a
    row for the role already, nothing is written and that row is returned: the caller compares it
    with what it loaded.
    """
    cursor.execute(
        sql(_INSERT_RUN_ADAPTER_USE),
        (run_id, role, adapter_name, adapter_version, sha256, _utc_iso(now), git_commit, lock_sha256),
    )
    recorded = read_run_adapter_use(cursor, sql, run_id, role)
    if recorded is None:
        # The insert found a row or wrote one, and no statement of the store deletes a row.
        msg = "the row of what a run loaded disappeared while it was recorded"
        raise RuntimeError(msg)
    return recorded


def read_run_adapter_use(cursor: _Cursor, sql: Sql, run_id: str, role: str = SOURCE_ROLE) -> RunAdapterUse | None:
    """Return the adapter version that a run loaded for ``role``, or ``None`` for a run that loaded none."""
    cursor.execute(sql(_SELECT_RUN_ADAPTER_USE), (run_id, role))
    row = cursor.fetchone()
    if row is None:
        return None
    values = dict(zip(_READ_FIELDS, row, strict=True))
    values["recorded_at"] = datetime.fromisoformat(str(values["recorded_at"]))
    return RunAdapterUse(**values)


def read_run_adapter_uses(
    cursor: _Cursor, sql: Sql, run_ids: Sequence[str], role: str = SOURCE_ROLE
) -> dict[str, RunAdapterUse]:
    """Return, for each run of ``run_ids`` that loaded an adapter, what it loaded.

    The caller passes at most as many identifiers as one statement of its driver accepts.
    """
    if not run_ids:
        return {}
    placeholders = ", ".join("?" for _ in run_ids)
    cursor.execute(
        sql(
            f"SELECT {', '.join(_READ_FIELDS)} FROM run_adapter_uses "  # noqa: S608 - placeholders only.
            f"WHERE role = ? AND run_id IN ({placeholders})"
        ),
        (role, *run_ids),
    )
    found: dict[str, RunAdapterUse] = {}
    for row in cursor.fetchall():
        values = dict(zip(_READ_FIELDS, row, strict=True))
        values["recorded_at"] = datetime.fromisoformat(str(values["recorded_at"]))
        found[str(values["run_id"])] = RunAdapterUse(**values)
    return found
