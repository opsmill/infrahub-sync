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
    AdapterFileChecksumError,
    AdapterFileKeyError,
    AdapterFileStoreError,
    AdapterFileTooLargeError,
    AdapterFileUnavailableError,
    AdapterVersion,
    AdapterVersionChange,
    AdapterVersionExistsError,
    AdapterVersionNotFoundError,
    AuditEvent,
    EarlierProductDatabaseError,
    NewAdapterVersion,
    ProductProjection,
)
from infrahub_sync.product_store.store import (
    FileArtifactStore,
    PostgreSQLRunStore,
    S3ArtifactStore,
    SQLiteRunStore,
    adapter_file_key,
)
from infrahub_sync.service.events import ADAPTER_REGISTERED, ADAPTER_REMOVED, adapter_event
from tests.product_store.postgresql_isolation import dsn_or_skip, isolated_schema
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _FakeS3, _projection_profile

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
            "size_bytes": len(content),
            "python_tag": "py3",
            "platform": "any",
            "declaration": {"name": name, "version": version, "roles": ["source"]},
            "sync_versions": sync_versions,
            "libraries": '{"libraries":[]}',
            "origin": origin,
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
    new = _new(origin="image")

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
        _new(origin="image"),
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


def test_a_removal_keeps_the_row_and_records_who_and_when(projection: ProductProjection) -> None:
    registered = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0).version
    removed_at = _T0 + timedelta(days=1)

    change = projection.remove_adapter_version(
        "netbox", "1.5.0", actor=_OTHER_ADMIN, now=removed_at, event_for=_event_for("adapter-remove")
    )

    assert change.outcome == "removed"
    assert change.version == registered.model_copy(
        update={"state": "removed", "removed_by": _OTHER_ADMIN, "removed_at": removed_at}
    )
    assert projection.read_adapter_version("netbox", "1.5.0") == change.version
    (event,) = projection.audit_events()
    assert (event.event_type, event.actor) == (ADAPTER_REMOVED, _OTHER_ADMIN)


def test_removing_a_removed_version_changes_nothing_and_writes_no_event(projection: ProductProjection) -> None:
    projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0)
    removed = projection.remove_adapter_version("netbox", "1.5.0", actor=_ADMIN, now=_T0 + timedelta(days=1))

    again = projection.remove_adapter_version(
        "netbox", "1.5.0", actor=_OTHER_ADMIN, now=_T0 + timedelta(days=2), event_for=_event_for("adapter-remove")
    )

    assert (again.outcome, again.changed) == ("unchanged", False)
    assert again.version == removed.version
    assert projection.audit_events() == ()


@pytest.mark.parametrize("version", ["9.9.9", "not a version"])
def test_removing_a_version_with_no_row_is_refused(projection: ProductProjection, version: str) -> None:
    projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0)

    with pytest.raises(AdapterVersionNotFoundError) as refusal:
        projection.remove_adapter_version("netbox", version, actor=_ADMIN, now=_T0)

    assert (refusal.value.adapter_name, refusal.value.adapter_version) == ("netbox", version)


def test_a_removed_version_returns_to_registered_with_the_same_checksum(projection: ProductProjection) -> None:
    first = projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0, event_for=_event_for()).version
    projection.remove_adapter_version("netbox", "1.5.0", actor=_ADMIN, now=_T0 + timedelta(days=1))
    restored_at = _T0 + timedelta(days=2)

    change = projection.register_adapter_version(
        _new(origin="image"),
        actor=_OTHER_ADMIN,
        now=restored_at,
        event_for=_event_for(),
    )

    assert (change.outcome, change.changed) == ("restored", True)
    assert change.version == first.model_copy(
        update={
            "origin": "image",
            "registered_by": _OTHER_ADMIN,
            "registered_at": restored_at,
        }
    )
    assert (change.version.state, change.version.removed_by, change.version.removed_at) == ("registered", None, None)
    assert projection.read_adapter_version("netbox", "1.5.0") == change.version
    assert [event.event_type for event in projection.audit_events()] == [ADAPTER_REGISTERED, ADAPTER_REGISTERED]


def test_a_removed_version_is_not_registered_again_with_another_checksum(projection: ProductProjection) -> None:
    projection.register_adapter_version(_new(), actor=_ADMIN, now=_T0)
    removed = projection.remove_adapter_version("netbox", "1.5.0", actor=_ADMIN, now=_T0 + timedelta(days=1)).version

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
    projection.remove_adapter_version("nautobot", "1.0.0", actor=_ADMIN, now=_T0)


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
    projection.register_adapter_version(_new(version="1.0.0"), actor=_ADMIN, now=_T0)
    projection.register_adapter_version(_new(version="2.0.0"), actor=_ADMIN, now=_T0)
    projection.register_adapter_version(_new(version="3.0.0", sync_versions=">=4"), actor=_ADMIN, now=_T0)
    projection.register_adapter_version(_new("nautobot", "9.0.0"), actor=_ADMIN, now=_T0)
    projection.remove_adapter_version("netbox", "2.0.0", actor=_ADMIN, now=_T0)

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
        {"size_bytes": 0},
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
    "INSERT INTO adapter_versions (adapter_name, adapter_version, sha256, size_bytes, python_tag, platform, "
    "declaration, sync_versions, libraries, origin, state, registered_by, "
    "registered_at, removed_by, removed_at) VALUES (:adapter_name, :adapter_version, :sha256, 1, 'py3', 'any', "
    "'{}', '>=3', '{}', :origin, :state, 'admin', 'now', :removed_by, :removed_at)"
)
_ROW = {
    "adapter_name": "netbox",
    "adapter_version": "1.5.0",
    "sha256": "a" * 64,
    "origin": "api",
    "state": "registered",
    "removed_by": None,
    "removed_at": None,
}


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "cli"},
        {"state": "deleted"},
        {"sha256": "a" * 63},
        {"state": "removed"},
        {"removed_by": "admin", "removed_at": "now"},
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
    "actor, reason, source_kind, source, build_job_id, invalid_configurations, recorded_at, reserved_name_override) "
    "VALUES (:history_id, 'netbox', '1.5.0', :sha256, :action, NULL, 'admin', 'reason', :source_kind, '{}', NULL, "
    ":invalid_configurations, 'now', :reserved_name_override)"
)
_HISTORY = {
    "history_id": "h-1",
    "sha256": "a" * 64,
    "action": "install",
    "source_kind": "file",
    "invalid_configurations": 0,
    "reserved_name_override": False,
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
        "build_job_id",
        "invalid_configurations",
        "recorded_at",
        "reserved_name_override",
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
        {"source_kind": "git"},
        {"sha256": "a" * 63},
        {"invalid_configurations": -1},
        # The option of a reserved name applies to a prebuilt file only (decision of 2026-12-01).
        {"source_kind": "archive", "reserved_name_override": True},
        {"source_kind": "image", "reserved_name_override": True},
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
    [("install", "archive"), ("install", "adapter-source"), ("activate", "file"), ("start", "image")],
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
                        .replace(":removed_at", "%(removed_at)s"),
                        {**_ROW, **change},
                    )
                admin.rollback()
    finally:
        schema.drop()


# --- The object of an adapter file --------------------------------------------------------------


class _UnreachableS3:
    """An object store whose every call fails with an error that names its address."""

    @staticmethod
    def _fail(**_arguments: object) -> Any:  # noqa: ANN401 - stands for every method of the client.
        msg = "could not connect to https://objects.internal.example:9000"
        raise ConnectionError(msg)

    put = get = head = get_bounded = copy = delete = _fail


@pytest.fixture(params=["file", "s3"])
def objects(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[ProductProjection, Callable[[str], bytes | None]]:
    """A projection over each object store, and a reader of the object at a key below the store's prefix."""
    records = SQLiteRunStore(tmp_path / "records.sqlite3")
    if request.param == "file":
        root = tmp_path / "objects"

        def read_file(key: str) -> bytes | None:
            path = root.joinpath(*key.split("/"))
            return path.read_bytes() if path.is_file() else None

        return ProductProjection(records, FileArtifactStore(root)), read_file
    client = _FakeS3()
    store = S3ArtifactStore(client, bucket="product-artifacts", prefix="/infrahub-sync/")
    return ProductProjection(records, store), lambda key: client.objects.get(
        ("product-artifacts", f"infrahub-sync/{key}")
    )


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


def test_a_stored_adapter_file_is_read_back_at_its_key(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, stored = objects
    data = b"the bytes of an adapter file"

    checksum = projection.put_adapter_file("netbox", "1.5.0", data)

    assert checksum == hashlib.sha256(data).hexdigest()
    assert stored(f"adapters/netbox/1.5.0/{checksum}/file") == data
    assert projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data), limit=1024) == data
    assert projection.read_adapter_file("netbox", "v1.5.0", checksum, size_bytes=len(data), limit=len(data)) == data


def test_storing_the_same_file_again_succeeds_and_keeps_the_object(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, stored = objects
    data = b"the bytes of an adapter file"

    first = projection.put_adapter_file("netbox", "1.5.0", data)
    second = projection.put_adapter_file("netbox", "1.5.0", data)

    assert first == second
    assert stored(f"adapters/netbox/1.5.0/{first}/file") == data


def test_two_files_of_one_version_have_two_keys(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, stored = objects

    first = projection.put_adapter_file("netbox", "1.5.0", b"first")
    second = projection.put_adapter_file("netbox", "1.5.0", b"second")

    assert first != second
    assert stored(f"adapters/netbox/1.5.0/{first}/file") == b"first"
    assert stored(f"adapters/netbox/1.5.0/{second}/file") == b"second"


def test_a_missing_adapter_file_is_unavailable(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, _stored = objects

    with pytest.raises(AdapterFileUnavailableError):
        projection.read_adapter_file("netbox", "1.5.0", "a" * 64, size_bytes=5, limit=1024)


def test_an_adapter_file_of_another_size_or_checksum_is_refused(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, _stored = objects
    data = b"the bytes of an adapter file"
    checksum = projection.put_adapter_file("netbox", "1.5.0", data)

    with pytest.raises(AdapterFileChecksumError):
        projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data) - 1, limit=1024)
    with pytest.raises(AdapterFileChecksumError):
        projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data) + 1, limit=1024)


def test_an_adapter_file_whose_recorded_size_is_over_the_limit_is_too_large(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    """The object and its record agree: the limit of the reader is lower, which is no checksum mismatch."""
    projection, _stored = objects
    data = b"the bytes of an adapter file"
    checksum = projection.put_adapter_file("netbox", "1.5.0", data)

    with pytest.raises(AdapterFileTooLargeError):
        projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data), limit=len(data) - 1)


def test_an_object_whose_bytes_changed_is_refused(tmp_path: Path) -> None:
    client = _FakeS3()
    projection = ProductProjection(
        SQLiteRunStore(tmp_path / "records.sqlite3"), S3ArtifactStore(client, bucket="bucket", prefix="sync")
    )
    data = b"the bytes of an adapter file"
    checksum = projection.put_adapter_file("netbox", "1.5.0", data)
    client.objects["bucket", f"sync/adapters/netbox/1.5.0/{checksum}/file"] = data[:-1] + b"!"

    with pytest.raises(AdapterFileChecksumError) as refusal:
        projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data), limit=1024)

    assert checksum not in str(refusal.value)


def test_a_deleted_adapter_file_is_unavailable_and_deleting_it_again_is_not_an_error(
    objects: tuple[ProductProjection, Callable[[str], bytes | None]],
) -> None:
    projection, stored = objects
    data = b"the bytes of an adapter file"
    checksum = projection.put_adapter_file("netbox", "1.5.0", data)

    projection.delete_adapter_file("netbox", "1.5.0", checksum)
    projection.delete_adapter_file("netbox", "1.5.0", checksum)

    assert stored(f"adapters/netbox/1.5.0/{checksum}/file") is None
    with pytest.raises(AdapterFileUnavailableError):
        projection.read_adapter_file("netbox", "1.5.0", checksum, size_bytes=len(data), limit=1024)


def test_an_object_store_that_cannot_be_reached_gives_errors_without_its_address(tmp_path: Path) -> None:
    projection = ProductProjection(
        SQLiteRunStore(tmp_path / "records.sqlite3"), S3ArtifactStore(_UnreachableS3(), bucket="bucket", prefix="sync")
    )

    with pytest.raises(AdapterFileStoreError) as put_error:
        projection.put_adapter_file("netbox", "1.5.0", b"data")
    with pytest.raises(AdapterFileUnavailableError) as read_error:
        projection.read_adapter_file("netbox", "1.5.0", "a" * 64, size_bytes=4, limit=1024)
    with pytest.raises(AdapterFileStoreError) as delete_error:
        projection.delete_adapter_file("netbox", "1.5.0", "a" * 64)

    for error in (put_error.value, read_error.value, delete_error.value):
        assert "objects.internal.example" not in str(error)
        assert error.__cause__ is None
        assert error.__suppress_context__


# --- A real adapter file ------------------------------------------------------------------------


def test_a_built_adapter_file_is_stored_registered_and_read_back(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    """The record of a real file holds what the later checks read: the declaration and the libraries."""
    for version, path in sample_adapter_files.items():
        data = path.read_bytes()
        view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
        declaration = parse_declaration(view.declaration)
        assert declaration.version == version

        checksum = projection.put_adapter_file(declaration.name, declaration.version, data)
        change = projection.register_adapter_version(
            NewAdapterVersion(
                adapter_name=declaration.name,
                adapter_version=declaration.version,
                sha256=checksum,
                size_bytes=len(data),
                python_tag=declaration.python_tag,
                platform=declaration.platform,
                declaration=json.loads(view.declaration or b"{}"),
                sync_versions=declaration.sync_versions,
                libraries=stored_libraries(view),
                origin="api",
            ),
            actor=_ADMIN,
            now=_T0,
        )

        stored = change.version
        assert change.outcome == "registered"
        assert parse_declaration(json.dumps(stored.declaration).encode()) == declaration
        provided = packaged_provided_libraries()
        assert check_stored_libraries(stored.libraries, provided, target_of(provided, "x86_64")) == ()
        assert (
            projection.read_adapter_file(
                stored.adapter_name,
                stored.adapter_version,
                stored.sha256,
                size_bytes=stored.size_bytes,
                limit=DEFAULT_ARCHIVE_LIMITS.max_file_bytes,
            )
            == data
        )

    assert [item.adapter_version for item in projection.list_adapter_versions(adapter_name="sample").items] == [
        "1.0.0",
        "1.1.0",
    ]
    newest = projection.newest_supported_version("sample", _SYNC_VERSION)
    assert newest is not None
    assert newest.adapter_version == "1.1.0"
