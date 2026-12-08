"""The registered versions of adapters and the objects of their files (spec 031, data-model.md).

Each case runs on three profiles. ``local`` is the SQLite store with the filesystem object store.
``postgresql-emulated`` is the PostgreSQL store class over a SQLite file, with the S3 object store
over an in-memory client: it proves the ``%s`` placeholders and the S3 calls, not PostgreSQL's
behavior. ``postgresql`` is a real server, marked ``integration``; it needs
``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` and runs each case in a generated schema that it drops.

SQLite lets one transaction write at a time, so the two cases with registrations at the same
time prove the race only on the ``postgresql`` profile.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import (
    check_stored_libraries,
    packaged_provided_libraries,
    stored_libraries,
    target_of,
)
from infrahub_sync.product_store import (
    AdapterFileKeyError,
    AdapterVersion,
    AdapterVersionChange,
    AdapterVersionExistsError,
    AuditEvent,
    EarlierProductDatabaseError,
    NewAdapterVersion,
    ProductProjection,
)
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.store import (
    FileArtifactStore,
    PostgreSQLRunStore,
    SQLiteRunStore,
    adapter_file_key,
)
from infrahub_sync.service.events import ADAPTER_REGISTERED, ADAPTER_REMOVED, adapter_event
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema
from tests.product_store.sample_adapters import expire_versions
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

_T0 = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)
_ADMIN = "acct_" + "a" * 32
_OTHER_ADMIN = "acct_" + "b" * 32
_SYNC_VERSION = "3.0.0a6"
_THREADS = 8
# The tables of the validations, the runs and the active version (data-model.md), which
# the same specification adds, in an order in which each one can be dropped.
_TABLES_THAT_REFER_TO_ADAPTER_VERSIONS = (
    "adapter_version_sources",
    "adapter_active_versions",
    "adapter_history_findings",
    "adapter_history",
    "configuration_version_adapters",
    "run_adapter_uses",
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _new(
    name: str = "netbox",
    version: str = "1.5.0",
    *,
    content: str = "first bytes",
    sync_versions: str = ">=3.0.0a6,<4",
    origin: str = "api",
) -> NewAdapterVersion:
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": name,
            "adapter_version": version,
            "sha256": _sha(content),
            "declaration": {"name": name, "version": version, "roles": ["source"]},
            "sync_versions": sync_versions,
            "libraries": '{"libraries":[]}',
            "origin": origin,
            "adapter_source_name": "opsmill",
            "adapter_source_address": "https://github.com/opsmill/infrahub-sync-adapters",
            "git_reference": f"{name}/{version}",
            "directory": f"adapters/{name}",
            "git_commit": "d" * 40,
            "lock_sha256": _sha(f"the lock of {content}"),
        }
    )


def _event_for(operation: str = "adapter-register") -> Callable[[AdapterVersionChange], AuditEvent]:
    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED if change.outcome == "removed" else ADAPTER_REGISTERED,
            actor=version.removed_by or version.registered_by,
            operation=operation,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            created_at=_T0,
        )

    return build


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter version store's PostgreSQL parameter")


# --- Registration -------------------------------------------------------------------------------


def test_a_new_version_is_registered_with_every_column(projection: ProductProjection) -> None:
    new = _new()

    change = projection.register_adapter_version(new, actor=_ADMIN, now=_T0)

    assert (change.outcome, change.changed) == ("registered", True)
    assert change.version == AdapterVersion(
        **new.model_dump(), state="registered", registered_by=_ADMIN, registered_at=_T0
    )
    assert projection.read_adapter_version("netbox", "1.5.0") == change.version


def test_the_version_is_stored_normalized_and_read_by_any_spelling(projection: ProductProjection) -> None:
    change = projection.register_adapter_version(_new(version="v1.5.0-RC1"), actor=_ADMIN, now=_T0)

    assert change.version.adapter_version == "1.5.0rc1"
    assert projection.read_adapter_version("netbox", "1.5.0rc1") == change.version
    assert projection.read_adapter_version("netbox", "V1.5.0.rc1") == change.version
    assert projection.read_adapter_version("netbox", "1.5") is None
    assert projection.read_adapter_version("netbox", "not a version") is None
    assert projection.read_adapter_version("nautobot", "1.5.0rc1") is None


def test_the_same_checksum_again_changes_nothing_and_writes_no_event(projection: ProductProjection) -> None:
    first = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=_event_for())

    again = projection.register_adapter_version(
        _new(),
        actor=_OTHER_ADMIN,
        now=_T0 + timedelta(hours=1),
        event_for=_event_for(),
    )

    assert (again.outcome, again.changed) == ("unchanged", False)
    assert again.version == first.version
    assert (again.version.origin, again.version.registered_by) == ("api", _ADMIN)
    assert [event.event_type for event in projection.audit_events()] == [ADAPTER_REGISTERED]


def test_another_checksum_for_a_registered_version_is_refused(projection: ProductProjection) -> None:
    first = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=_event_for())

    with pytest.raises(AdapterVersionExistsError) as refusal:
        projection.register_adapter_version(
            _new(content="other bytes"), actor=_OTHER_ADMIN, now=_T0, event_for=_event_for()
        )

    error = refusal.value
    assert (error.adapter_name, error.adapter_version, error.sha256, error.state) == (
        "netbox",
        "1.5.0",
        first.version.sha256,
        "registered",
    )
    assert _sha("other bytes") not in str(error)
    assert first.version.sha256 not in str(error)
    assert projection.read_adapter_version("netbox", "1.5.0") == first.version
    assert len(projection.audit_events()) == 1


def test_the_event_of_a_registration_is_written_with_the_row(projection: ProductProjection) -> None:
    change = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=_event_for())

    (event,) = projection.audit_events()
    assert event.event_type == ADAPTER_REGISTERED
    assert event.actor == _ADMIN
    assert {(resource.kind, resource.id) for resource in event.related} == {
        ("account", _ADMIN),
        ("adapter_version", "netbox@1.5.0"),
    }
    assert event.details is not None
    assert (event.details.adapter_version, event.details.sha256) == ("1.5.0", change.version.sha256)


def test_a_registration_whose_event_cannot_be_built_records_nothing(projection: ProductProjection) -> None:
    def failing(_change: AdapterVersionChange) -> AuditEvent:
        msg = "no event"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="no event"):
        projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=failing)

    assert projection.read_adapter_version("netbox", "1.5.0") is None
    assert projection.audit_events() == ()


# --- The state moves ----------------------------------------------------------------------------


def test_the_expiry_task_keeps_the_row_and_records_who_and_when(projection: ProductProjection) -> None:
    """FR-096, decision of T261: the row moves to ``removed`` by ``sync:expiry`` and stays."""
    registered = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0).version
    removed_at = _T0 + timedelta(days=1)

    (change,) = expire_versions(projection, "netbox", now=removed_at)

    assert change.outcome == "removed"
    assert change.version == registered.model_copy(
        update={"state": "removed", "removed_by": EXPIRY_ACTOR, "removed_at": removed_at}
    )
    assert projection.read_adapter_version("netbox", "1.5.0") == change.version


def test_the_expiry_task_changes_nothing_for_a_removed_version(projection: ProductProjection) -> None:
    projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0)
    (removed,) = expire_versions(projection, "netbox", now=_T0 + timedelta(days=1))

    assert expire_versions(projection, "netbox", now=_T0 + timedelta(days=2)) == ()
    assert projection.read_adapter_version("netbox", "1.5.0") == removed.version


def test_a_removed_version_returns_to_registered_with_the_same_checksum(projection: ProductProjection) -> None:
    first = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=_event_for()).version
    expire_versions(projection, "netbox", now=_T0 + timedelta(days=1))
    restored_at = _T0 + timedelta(days=2)

    change = projection.register_adapter_version(
        _new(),
        actor=_OTHER_ADMIN,
        now=restored_at,
        event_for=_event_for(),
    )

    assert (change.outcome, change.changed) == ("restored", True)
    assert change.version == first.model_copy(
        update={
            "registered_by": _OTHER_ADMIN,
            "registered_at": restored_at,
        }
    )
    assert (change.version.state, change.version.removed_by, change.version.removed_at) == ("registered", None, None)
    assert projection.read_adapter_version("netbox", "1.5.0") == change.version
    assert [event.event_type for event in projection.audit_events()] == [ADAPTER_REGISTERED, ADAPTER_REGISTERED]


def test_a_removed_version_is_not_registered_again_with_another_checksum(projection: ProductProjection) -> None:
    projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0)
    (expired,) = expire_versions(projection, "netbox", now=_T0 + timedelta(days=1))
    removed = expired.version

    with pytest.raises(AdapterVersionExistsError) as refusal:
        projection.register_adapter_version(_new(content="other bytes"), actor=_ADMIN, now=_T0 + timedelta(days=2))

    assert refusal.value.state == "removed"
    assert projection.read_adapter_version("netbox", "1.5.0") == removed


# --- Two registrations at the same time ---------------------------------------------------------


def _register_together(
    projection: ProductProjection, requests: list[NewAdapterVersion]
) -> tuple[list[AdapterVersionChange], list[BaseException]]:
    barrier = threading.Barrier(len(requests))
    changes: list[AdapterVersionChange] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def register(new: NewAdapterVersion) -> None:
        barrier.wait(timeout=30)
        try:
            change = projection.register_adapter_version(new, actor=_ADMIN, now=_T0, event_for=_event_for())
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # every failure is asserted on below
            with lock:
                errors.append(error)
        else:
            with lock:
                changes.append(change)

    threads = [threading.Thread(target=register, args=(new,)) for new in requests]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    return changes, errors


def test_registrations_of_one_key_with_the_same_bytes_at_the_same_time_all_succeed(
    projection: ProductProjection,
) -> None:
    changes, errors = _register_together(projection, [_new() for _ in range(_THREADS)])

    assert errors == []
    assert sorted(change.outcome for change in changes) == ["registered"] + ["unchanged"] * (_THREADS - 1)
    assert all(change.version == changes[0].version for change in changes)
    page = projection.list_adapter_versions()
    assert [item.sha256 for item in page.items] == [_sha("first bytes")]
    assert len(projection.audit_events()) == 1


def test_registrations_of_one_key_with_different_bytes_at_the_same_time_leave_one_winner(
    projection: ProductProjection,
) -> None:
    requests = [_new(content=f"bytes {index}") for index in range(_THREADS)]

    changes, errors = _register_together(projection, requests)

    assert [change.outcome for change in changes] == ["registered"]
    assert len(errors) == _THREADS - 1
    assert all(isinstance(error, AdapterVersionExistsError) for error in errors)
    stored = projection.read_adapter_version("netbox", "1.5.0")
    assert stored is not None
    assert stored == changes[0].version
    assert {error.sha256 for error in errors if isinstance(error, AdapterVersionExistsError)} == {stored.sha256}
    assert len(projection.audit_events()) == 1


# --- Listing ------------------------------------------------------------------------------------


def _register_many(projection: ProductProjection) -> None:
    for name, version in (
        ("netbox", "1.9.0"),
        ("netbox", "1.10.0"),
        ("aci", "2.0.0"),
        ("net-box", "1.0.0"),
        ("nautobot", "1.0.0"),
        ("net_box", "1.0.0"),
    ):
        projection.register_adapter_version(_new(name, version), actor=_ADMIN, now=_T0)
    expire_versions(projection, "nautobot")


def _keys(items: tuple[AdapterVersion, ...]) -> list[tuple[str, str]]:
    return [(item.adapter_name, item.adapter_version) for item in items]


def test_the_list_is_ordered_by_name_and_then_by_the_text_of_the_version(projection: ProductProjection) -> None:
    _register_many(projection)

    page = projection.list_adapter_versions()

    assert not page.has_more
    # Byte order: a hyphen comes before a letter and an underscore after the capitals, on both databases.
    assert _keys(page.items) == [
        ("aci", "2.0.0"),
        ("net-box", "1.0.0"),
        ("net_box", "1.0.0"),
        ("netbox", "1.10.0"),
        ("netbox", "1.9.0"),
    ]


def test_the_list_pages_with_the_key_of_the_last_item(projection: ProductProjection) -> None:
    _register_many(projection)
    seen: list[tuple[str, str]] = []
    after: tuple[str, str] | None = None

    for _page in range(10):
        page = projection.list_adapter_versions(include_removed=True, after=after, limit=2)
        seen.extend(_keys(page.items))
        if not page.has_more:
            break
        assert len(page.items) == 2
        after = _keys(page.items)[-1]

    assert seen == [
        ("aci", "2.0.0"),
        ("nautobot", "1.0.0"),
        ("net-box", "1.0.0"),
        ("net_box", "1.0.0"),
        ("netbox", "1.10.0"),
        ("netbox", "1.9.0"),
    ]


def test_the_list_filters_by_name_and_shows_removed_versions_only_on_request(projection: ProductProjection) -> None:
    _register_many(projection)

    assert _keys(projection.list_adapter_versions(adapter_name="netbox").items) == [
        ("netbox", "1.10.0"),
        ("netbox", "1.9.0"),
    ]
    assert projection.list_adapter_versions(adapter_name="nautobot").items == ()
    (removed,) = projection.list_adapter_versions(adapter_name="nautobot", include_removed=True).items
    assert removed.state == "removed"
    after_first = projection.list_adapter_versions(adapter_name="netbox", after=("netbox", "1.10.0"), limit=1)
    assert (_keys(after_first.items), after_first.has_more) == ([("netbox", "1.9.0")], False)


def test_the_list_refuses_a_limit_below_one(projection: ProductProjection) -> None:
    with pytest.raises(ValueError, match="limit must be at least 1"):
        projection.list_adapter_versions(limit=0)


# --- The newest version that supports this Sync version -----------------------------------------


def test_the_newest_supported_version_is_chosen_by_the_order_of_versions(projection: ProductProjection) -> None:
    for version in ("1.9.0", "1.10.0", "1.2.0"):
        projection.register_adapter_version(_new(version=version), actor=_ADMIN, now=_T0)

    newest = projection.newest_supported_version("netbox", _SYNC_VERSION)

    assert newest is not None
    assert newest.adapter_version == "1.10.0"


@pytest.mark.parametrize("order", [("1.0", "1.0.0"), ("1.0.0", "1.0")])
def test_the_newest_supported_version_does_not_depend_on_the_order_of_two_equal_versions(
    projection: ProductProjection, order: tuple[str, str]
) -> None:
    # `Version` holds `1.0` and `1.0.0` equal, and both can be registered: the text breaks the tie.
    for version in order:
        projection.register_adapter_version(_new(version=version), actor=_ADMIN, now=_T0)

    newest = projection.newest_supported_version("netbox", _SYNC_VERSION)

    assert newest is not None
    assert newest.adapter_version == "1.0.0"


def test_the_newest_supported_version_leaves_out_removed_and_unsupported_versions(
    projection: ProductProjection,
) -> None:
    projection.register_adapter_version(_new(version="2.0.0"), actor=_ADMIN, now=_T0)
    expire_versions(projection, "netbox")
    projection.register_adapter_version(_new(version="1.0.0"), actor=_ADMIN, now=_T0)
    projection.register_adapter_version(_new(version="3.0.0", sync_versions=">=4"), actor=_ADMIN, now=_T0)
    projection.register_adapter_version(_new("nautobot", "9.0.0"), actor=_ADMIN, now=_T0)

    newest = projection.newest_supported_version("netbox", _SYNC_VERSION)

    assert newest is not None
    assert newest.adapter_version == "1.0.0"
    assert projection.newest_supported_version("netbox", "2.9.0") is None
    assert projection.newest_supported_version("netbox", "not a version") is None
    assert projection.newest_supported_version("aci", _SYNC_VERSION) is None


@pytest.mark.parametrize(
    ("sync_versions", "sync_version", "supported"),
    [
        (">=3.0.0a6,<4", "3.0.0a6", True),
        (">=3.0.0a6,<4", "3.0.0a5", False),
        (">=3,<4", "3.0.0a6", False),
        (">=3,<4", "3.0.0", True),
        (">=3.0.0a1", "3.1.0.dev1", True),
    ],
)
def test_a_pre_release_of_sync_is_a_version_like_any_other(
    sync_versions: str,
    sync_version: str,
    supported: bool,  # noqa: FBT001 - one parametrized dimension.
) -> None:
    assert _new(sync_versions=sync_versions).supports_sync_version(sync_version) is supported


# --- What a row may hold ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"adapter_name": "NetBox"},
        {"adapter_name": "net/box"},
        {"adapter_name": "n" * 129},
        {"adapter_version": "one"},
        {"adapter_version": "1." * 40 + "0"},
        {"sha256": "A" * 64},
        {"sha256": "a" * 63},
        {"sha256": "g" * 64},
        {"size_bytes": 1},
        {"python_tag": "py3"},
        {"platform": "any"},
        {"git_commit": "d" * 39},
        {"lock_sha256": "a" * 63},
        {"directory": ""},
        {"sync_versions": "three"},
        {"libraries": "[]"},
        {"libraries": "not json"},
        {"origin": "cli"},
        {"signature_state": "none"},
        {"signature_key_id": "opsmill-2026"},
    ],
)
def test_a_new_version_outside_the_rules_of_the_table_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        NewAdapterVersion.model_validate({**_new().model_dump(), **change})


_INSERT_ROW = (
    "INSERT INTO adapter_versions (adapter_name, adapter_version, sha256, "
    "declaration, sync_versions, libraries, origin, state, registered_by, "
    "registered_at, removed_by, removed_at, adapter_source_name, adapter_source_address, git_reference, directory, "
    "git_commit, lock_sha256) VALUES (:adapter_name, :adapter_version, :sha256, "
    "'{}', '>=3', '{}', :origin, :state, 'admin', 'now', :removed_by, :removed_at, 'opsmill', "
    "'https://github.com/opsmill/infrahub-sync-adapters', 'netbox/1.5.0', 'adapters/netbox', '" + "d" * 40 + "', "
    ":lock_sha256)"
)
_ROW = {
    "adapter_name": "netbox",
    "adapter_version": "1.5.0",
    "sha256": "a" * 64,
    "origin": "api",
    "state": "registered",
    "removed_by": None,
    "removed_at": None,
    "lock_sha256": "c" * 64,
}


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "cli"},
        {"state": "deleted"},
        {"sha256": "a" * 63},
        {"state": "removed"},
        {"removed_by": "admin", "removed_at": "now"},
        {"lock_sha256": "c" * 63},
    ],
)
def test_the_table_refuses_a_row_outside_its_checks(tmp_path: Path, change: dict[str, Any]) -> None:
    database = tmp_path / "checks.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        connection.execute(_INSERT_ROW, _ROW)
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(_INSERT_ROW, {**_ROW, **change})


def test_the_table_has_the_primary_key_of_name_and_version(tmp_path: Path) -> None:
    database = tmp_path / "key.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        connection.execute(_INSERT_ROW, _ROW)
        connection.execute(_INSERT_ROW, {**_ROW, "adapter_version": "1.6.0"})
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            connection.execute(_INSERT_ROW, {**_ROW, "sha256": "b" * 64})


# --- The tables of the active version and of the history (T130) ---------------------------------

_INSERT_HISTORY = (
    "INSERT INTO adapter_history (history_id, adapter_name, adapter_version, sha256, action, previous_version, "
    "actor, reason, source_kind, source, invalid_configurations, recorded_at) "
    "VALUES (:history_id, 'netbox', '1.5.0', :sha256, :action, NULL, 'admin', 'reason', :source_kind, '{}', "
    ":invalid_configurations, 'now')"
)
_HISTORY = {
    "history_id": "h-1",
    "sha256": "a" * 64,
    "action": "install",
    "source_kind": "adapter-source",
    "invalid_configurations": 0,
}
# The columns of data-model.md, in the order of the table.
_ACTIVE_VERSION_COLUMNS = {
    "adapter_active_versions": ["adapter_name", "adapter_version", "history_id", "updated_at"],
    "adapter_history": [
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
    ],
    "adapter_history_findings": ["history_id", "config_id", "registry_version", "latest", "findings"],
}


def test_the_tables_of_the_active_version_and_the_history_have_the_columns_of_the_data_model(tmp_path: Path) -> None:
    database = tmp_path / "tables.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        columns = {
            table: [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            for table in _ACTIVE_VERSION_COLUMNS
        }
        keys = {
            table: [
                row[1] for row in sorted(connection.execute(f"PRAGMA table_info({table})"), key=itemgetter(5)) if row[5]
            ]
            for table in _ACTIVE_VERSION_COLUMNS
        }

    assert columns == _ACTIVE_VERSION_COLUMNS
    assert keys == {
        "adapter_active_versions": ["adapter_name"],
        "adapter_history": ["history_id"],
        "adapter_history_findings": ["history_id", "config_id", "registry_version"],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"action": "rollback"},
        {"action": "register"},
        # FR-056 is removed (T215): a new database refuses an activation.
        {"action": "activate"},
        {"source_kind": "git"},
        # FR-060 and FR-063 are removed (T217): a new database refuses an uploaded archive and a prebuilt file.
        {"source_kind": "archive"},
        {"source_kind": "file"},
        # FR-004, FR-099: the Sync image carries no adapter (T222).
        {"source_kind": "image"},
        {"sha256": "a" * 63},
        {"invalid_configurations": -1},
    ],
)
def test_a_history_row_outside_the_rules_of_the_table_is_refused(tmp_path: Path, change: dict[str, Any]) -> None:
    database = tmp_path / "history.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        connection.execute(_INSERT_ROW, _ROW)
        connection.execute(_INSERT_HISTORY, _HISTORY)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(_INSERT_HISTORY, {**_HISTORY, "history_id": "h-2", **change})


@pytest.mark.parametrize(
    ("action", "source_kind"),
    [("install", "adapter-source"), ("start", "adapter-source")],
)
def test_a_history_row_takes_each_action_and_each_source_kind(tmp_path: Path, action: str, source_kind: str) -> None:
    database = tmp_path / "history.sqlite3"
    SQLiteRunStore(database)

    with sqlite3.connect(database) as connection:
        connection.execute(_INSERT_ROW, _ROW)
        connection.execute(_INSERT_HISTORY, {**_HISTORY, "action": action, "source_kind": source_kind})
        assert connection.execute("SELECT action, source_kind FROM adapter_history").fetchall() == [
            (action, source_kind)
        ]


# --- A database of an earlier build -------------------------------------------------------------


def _existing_tables_before(database: Path) -> dict[str, list[str]]:
    with sqlite3.connect(database) as connection:
        tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {
            table: [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
            for table in sorted(tables)
            if table not in {"adapter_versions", *_TABLES_THAT_REFER_TO_ADAPTER_VERSIONS}
        }


def test_a_sqlite_database_created_before_adapter_versions_opens_and_gains_the_table(tmp_path: Path) -> None:
    """The earlier database is one that this build created, with the tables of this specification dropped.

    Dropping them leaves exactly what a build before the specification creates, because the tables are
    the only addition to the schema text and no column is added to another table.
    """
    database = tmp_path / "earlier.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        # The tables that refer to it were added after it, so the earlier database has none of them.
        for table in (*_TABLES_THAT_REFER_TO_ADAPTER_VERSIONS, "adapter_versions"):
            connection.execute(f"DROP TABLE {table}")
        connection.commit()
    columns_before = _existing_tables_before(database)
    assert "adapter_versions" not in columns_before

    try:
        projection = ProductProjection(SQLiteRunStore(database), FileArtifactStore(tmp_path / "objects"))
    except EarlierProductDatabaseError as error:  # pragma: no cover - the failure this test exists to catch
        pytest.fail(f"the earlier database was refused: {error}")

    assert projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0).outcome == "registered"
    assert _existing_tables_before(database) == columns_before


def test_a_database_whose_adapter_versions_hold_the_signature_columns_is_refused(tmp_path: Path) -> None:
    """Decision F: an earlier build of this branch created the two signature columns, which this build dropped."""
    database = tmp_path / "signature-columns.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE adapter_versions ADD COLUMN signature_state TEXT")
        connection.execute("ALTER TABLE adapter_versions ADD COLUMN signature_key_id TEXT")

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.removed == {"adapter_versions": ("signature_state", "signature_key_id")}
    assert refusal.value.missing == {}
    assert "holds the removed signature_state, signature_key_id" in str(refusal.value)


def test_a_database_whose_adapter_versions_hold_the_columns_of_the_adapter_file_is_refused(tmp_path: Path) -> None:
    """T233: an earlier build of this branch recorded the adapter file, and lacks the facts of an install from Git."""
    database = tmp_path / "file-columns.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE adapter_versions (adapter_name TEXT NOT NULL, adapter_version TEXT NOT NULL, "
            "sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, python_tag TEXT NOT NULL, platform TEXT NOT NULL, "
            "PRIMARY KEY (adapter_name, adapter_version))"
        )
        connection.execute(
            "CREATE TABLE run_adapter_uses (run_id TEXT NOT NULL, role TEXT NOT NULL, adapter_name TEXT NOT NULL, "
            "adapter_version TEXT NOT NULL, sha256 TEXT NOT NULL, recorded_at TEXT NOT NULL)"
        )

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.removed == {"adapter_versions": ("size_bytes", "python_tag", "platform")}
    assert refusal.value.missing == {
        "adapter_versions": (
            "adapter_source_name",
            "adapter_source_address",
            "git_reference",
            "directory",
            "git_commit",
            "lock_sha256",
        ),
        "run_adapter_uses": ("git_commit", "lock_sha256"),
    }


def test_a_database_whose_history_holds_the_column_of_a_reserved_name_is_refused(tmp_path: Path) -> None:
    """T217: an earlier build of this branch created ``reserved_name_override``, which this build dropped."""
    database = tmp_path / "reserved-name-column.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "ALTER TABLE adapter_history ADD COLUMN reserved_name_override BOOLEAN NOT NULL DEFAULT FALSE"
        )

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.removed == {"adapter_history": ("reserved_name_override",)}
    assert refusal.value.missing == {}


def test_a_database_whose_history_holds_the_column_of_a_build_job_is_refused(tmp_path: Path) -> None:
    """T247: an earlier build of this branch created ``build_job_id``, which this build dropped with the build worker."""
    database = tmp_path / "build-job-column.sqlite3"
    SQLiteRunStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE adapter_history ADD COLUMN build_job_id TEXT")

    with pytest.raises(EarlierProductDatabaseError) as refusal:
        SQLiteRunStore(database)

    assert refusal.value.removed == {"adapter_history": ("build_job_id",)}
    assert refusal.value.missing == {}


@pytest.mark.integration
def test_a_postgresql_database_whose_adapter_versions_hold_a_signature_column_is_refused() -> None:
    schema = isolated_schema(dsn_or_skip("the signature columns' PostgreSQL parameter"))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def connect() -> Any:  # noqa: ANN401
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    try:
        PostgreSQLRunStore(connect)
        with psycopg.connect(schema.dsn) as admin:
            admin.execute("ALTER TABLE adapter_versions ADD COLUMN signature_state TEXT")

        with pytest.raises(EarlierProductDatabaseError) as refusal:
            PostgreSQLRunStore(connect)

        assert refusal.value.removed == {"adapter_versions": ("signature_state",)}
    finally:
        schema.drop()


@pytest.mark.integration
def test_a_postgresql_database_created_before_adapter_versions_opens_and_gains_the_table(tmp_path: Path) -> None:
    schema = isolated_schema(dsn_or_skip("the earlier database's PostgreSQL parameter"))
    schema.create()
    # pylint: disable-next=import-outside-toplevel,import-error
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def connect() -> Any:  # noqa: ANN401
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    try:
        PostgreSQLRunStore(connect)
        with psycopg.connect(schema.dsn) as admin:
            # The tables that refer to it were added after it, so the earlier database has none of them.
            for table in (*_TABLES_THAT_REFER_TO_ADAPTER_VERSIONS, "adapter_versions"):
                admin.execute(f"DROP TABLE {table}")

        projection = ProductProjection(PostgreSQLRunStore(connect), FileArtifactStore(tmp_path / "objects"))

        assert projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0).outcome == "registered"
        with psycopg.connect(schema.dsn) as admin:
            for change in (
                {"origin": "cli"},
                {"state": "deleted"},
                {"sha256": "a" * 63},
            ):
                with pytest.raises(psycopg.errors.CheckViolation):
                    admin.execute(
                        _INSERT_ROW.replace(":adapter_version", "'9.9.9'")
                        .replace(":adapter_name", "%(adapter_name)s")
                        .replace(":sha256", "%(sha256)s")
                        .replace(":origin", "%(origin)s")
                        .replace(":state", "%(state)s")
                        .replace(":removed_by", "%(removed_by)s")
                        .replace(":removed_at", "%(removed_at)s")
                        .replace(":lock_sha256", "%(lock_sha256)s"),
                        {**_ROW, **change},
                    )
                admin.rollback()
    finally:
        schema.drop()


# --- The key of an adapter file -----------------------------------------------------------------


def test_the_key_of_an_adapter_file_holds_the_name_the_normalized_version_and_the_checksum() -> None:
    assert adapter_file_key("netbox", "V1.5.0-rc1", "a" * 64) == f"adapters/netbox/1.5.0rc1/{'a' * 64}/file"


@pytest.mark.parametrize(
    ("name", "version", "checksum"),
    [
        ("../netbox", "1.5.0", "a" * 64),
        ("net/box", "1.5.0", "a" * 64),
        ("NetBox", "1.5.0", "a" * 64),
        ("", "1.5.0", "a" * 64),
        ("netbox", "../1.5.0", "a" * 64),
        ("netbox", "", "a" * 64),
        ("netbox", "1.5.0", "A" * 64),
        ("netbox", "1.5.0", "a" * 63),
        ("netbox", "1.5.0", "../" + "a" * 61),
    ],
)
def test_a_value_that_cannot_be_part_of_a_key_is_refused_and_not_repeated(
    name: str, version: str, checksum: str
) -> None:
    with pytest.raises(AdapterFileKeyError) as refusal:
        adapter_file_key(name, version, checksum)

    assert ".." not in str(refusal.value)


# --- A real adapter file ------------------------------------------------------------------------


def test_a_built_adapter_file_is_registered_with_what_the_later_checks_read(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    """The record of a real file holds what the later checks read: the declaration and the libraries.

    No object is stored: no version is an adapter file (T222).
    """
    for version, path in sample_adapter_files.items():
        data = path.read_bytes()
        view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
        declaration = parse_declaration(view.declaration)
        assert declaration.version == version

        checksum = hashlib.sha256(data).hexdigest()
        change = projection.register_adapter_version(
            NewAdapterVersion(
                adapter_name=declaration.name,
                adapter_version=declaration.version,
                sha256=checksum,
                declaration=json.loads(view.declaration or b"{}"),
                sync_versions=declaration.sync_versions,
                libraries=stored_libraries(view),
                origin="api",
                adapter_source_name="acme",
                adapter_source_address="https://git.example.com/acme/adapters.git",
                git_reference=f"v{version}",
                directory="adapters/sample",
                git_commit="d" * 40,
                lock_sha256=checksum,
            ),
            actor=_ADMIN,
            now=_T0,
        )

        stored = change.version
        assert change.outcome == "registered"
        assert parse_declaration(json.dumps(stored.declaration).encode()) == declaration
        provided = packaged_provided_libraries()
        assert check_stored_libraries(stored.libraries, provided, target_of(provided, "x86_64")) == ()

    assert [item.adapter_version for item in projection.list_adapter_versions(adapter_name="sample").items] == [
        "1.0.0",
        "1.1.0",
    ]
    newest = projection.newest_supported_version("sample", _SYNC_VERSION)
    assert newest is not None
    assert newest.adapter_version == "1.1.0"


def test_a_run_records_the_commit_and_the_lock_of_the_adapter_that_it_loaded(projection: ProductProjection) -> None:
    """FR-023, SC-004, T245: `run_adapter_uses` holds the commit SHA and the SHA-256 of the lock, as copies."""
    from infrahub_sync.product_store import ProductRun

    projection.create_run(
        ProductRun(
            run_id="run-facts-001",
            operation="plan",
            configuration_reference="sha256:configuration",
            actor="acct_" + "a" * 32,
            started_at=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
            phase="submitted",
        )
    )

    recorded = projection.record_run_adapter_use(
        "run-facts-001",
        adapter_name="sample",
        adapter_version="1.0.0",
        sha256_hex="a" * 64,
        git_commit="d" * 40,
        lock_sha256="e" * 64,
    )

    assert (recorded.git_commit, recorded.lock_sha256) == ("d" * 40, "e" * 64)
    assert projection.read_run_adapter_use("run-facts-001") == recorded
    assert projection.run_adapter_uses(["run-facts-001"]) == {"run-facts-001": recorded}
