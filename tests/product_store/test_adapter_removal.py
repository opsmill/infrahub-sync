"""The removal of a kept adapter version (spec 031, T133; FR-042 to FR-044; research R7).

``ProductProjection.remove_adapter_version`` locks the adapter name, the row of its active version
and the row of the adapter version, refuses the active version, sets the state ``removed`` and
writes the event in one transaction, and deletes the object of the adapter file afterwards. The row
and the history entries are never deleted. A version that a configuration validated with, or that
a start added, is removed like any other version that is not active.

Each case of the ``projection`` fixture runs on three profiles, as the cases of
``test_adapter_versions.py`` do. The adapter files are the built files of the test adapter ``sample``,
so each registered version has an object.

Covered by ``test_adapter_versions.py`` and not repeated here: the account and the time of a
removal, the event of a removal, and a version with no row.
"""

from __future__ import annotations

import threading
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import (
    AdapterAction,
    AdapterFileStoreError,
    AdapterFileUnavailableError,
    AdapterVersionActiveError,
    AdapterVersionExistsError,
    AdapterVersionNotKeptError,
    NewAdapterVersion,
)
from infrahub_sync.product_store.adapter_versions import AdapterVersionChange
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.service.events import ADAPTER_REMOVED, adapter_event
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    T0,
    install_adapter_file,
    register_adapter_file,
    sample_package_data,
)
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.product_store import AdapterVersion, AuditEvent, ProductProjection

_REMOVED_AT = T0 + timedelta(days=1)
_ROUNDS = 8


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter removal store's PostgreSQL parameter")


def _package(name: str = "sample-prod") -> ConfigurationPackage:
    return ConfigurationPackage.model_validate(sample_package_data(name))


def _removed_event(change: AdapterVersionChange) -> AuditEvent:
    return adapter_event(
        ADAPTER_REMOVED,
        actor=ADMIN,
        operation="adapter-remove",
        name=change.version.adapter_name,
        version=change.version.adapter_version,
        sha256=change.version.sha256,
        created_at=_REMOVED_AT,
    )


def _remove(projection: ProductProjection, version: str) -> AdapterVersionChange:
    return projection.remove_adapter_version(SAMPLE, version, actor=ADMIN, now=_REMOVED_AT, event_for=_removed_event)


def _row(projection: ProductProjection, version: str) -> AdapterVersion:
    found = projection.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


def _file(projection: ProductProjection, row: AdapterVersion) -> bytes:
    return projection.read_adapter_file(
        row.adapter_name, row.adapter_version, row.sha256, size_bytes=row.size_bytes, limit=row.size_bytes
    )


def _removed_events(projection: ProductProjection) -> list[AuditEvent]:
    return [event for event in projection.audit_events() if event.event_type == ADAPTER_REMOVED]


def _as_new(row: AdapterVersion, *, sha256: str) -> NewAdapterVersion:
    """Return what a registration records of a file with the name and the version of ``row`` and another checksum."""
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": row.adapter_name,
            "adapter_version": row.adapter_version,
            "sha256": sha256,
            "size_bytes": row.size_bytes,
            "python_tag": row.python_tag,
            "platform": row.platform,
            "declaration": row.declaration,
            "sync_versions": row.sync_versions,
            "libraries": row.libraries,
            "origin": "api",
        }
    )


# --- The active version --------------------------------------------------------------------------


def test_the_active_version_is_refused_and_nothing_changes(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    installed = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert installed is not None

    with pytest.raises(AdapterVersionActiveError) as refused:
        _remove(projection, "1.0.0")

    assert refused.value.version == installed
    # Nothing changed: the row, the object, the active version and the events.
    assert _row(projection, "1.0.0") == installed
    assert _file(projection, installed) == sample_adapter_files["1.0.0"].read_bytes()
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert _removed_events(projection) == []


def test_a_version_that_is_no_longer_active_is_removed_and_its_history_stays(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    install_adapter_file(projection, sample_adapter_files["1.0.0"])
    config_id = projection.create_configuration(_package(), registered_by=ADMIN).config_id
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))
    history = projection.read_adapter_history(SAMPLE).items

    change = _remove(projection, "1.0.0")

    assert (change.outcome, change.file_deleted) == ("removed", True)
    # The history entries stay; the entry of 1.0.0 says that its file is no longer kept (FR-044).
    after = projection.read_adapter_history(SAMPLE).items
    assert [entry.history_id for entry in after] == [entry.history_id for entry in history]
    assert [(entry.adapter_version, entry.file_kept) for entry in after] == [("1.1.0", True), ("1.0.0", False)]
    # The configuration version still shows the version that it was validated with.
    found = projection.lookup_configuration_version(config_id, 1).value
    assert found is not None
    assert AdapterVersionRef(name=SAMPLE, version="1.0.0") in found.validated_with


def test_a_version_that_was_never_active_is_removed(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    """A version that a start added, or that an earlier build registered, has no history entry."""
    install_adapter_file(projection, sample_adapter_files["1.0.0"])
    register_adapter_file(projection, sample_adapter_files["1.1.0"])

    change = _remove(projection, "1.1.0")

    assert (change.outcome, change.file_deleted) == ("removed", True)
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_a_version_becomes_removable_once_another_version_is_activated(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    install_adapter_file(projection, sample_adapter_files["1.0.0"])
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))
    with pytest.raises(AdapterVersionActiveError):
        _remove(projection, "1.1.0")

    projection.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="back", now=T0 + timedelta(hours=2))

    assert _remove(projection, "1.1.0").outcome == "removed"
    with pytest.raises(AdapterVersionActiveError):
        _remove(projection, "1.0.0")


# --- The row and the object -----------------------------------------------------------------------


def test_the_row_stays_with_the_state_removed_and_the_object_is_deleted(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    registered = register_adapter_file(projection, sample_adapter_files["1.0.0"])
    other = register_adapter_file(projection, sample_adapter_files["1.1.0"])

    change = _remove(projection, "1.0.0")

    assert change.version == registered.model_copy(
        update={"state": "removed", "removed_by": ADMIN, "removed_at": _REMOVED_AT}
    )
    assert _row(projection, "1.0.0") == change.version
    assert change.file_deleted is True
    with pytest.raises(AdapterFileUnavailableError):
        _file(projection, registered)
    # The other version of the adapter keeps its row and its object.
    assert _row(projection, "1.1.0") == other
    assert _file(projection, other) == sample_adapter_files["1.1.0"].read_bytes()
    (event,) = _removed_events(projection)
    assert {(item.kind, item.id) for item in event.related} == {("account", ADMIN), ("adapter_version", "sample@1.0.0")}


def test_the_object_is_deleted_after_the_row_changed(
    projection: ProductProjection, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    register_adapter_file(projection, sample_adapter_files["1.0.0"])
    seen: list[tuple[str, int]] = []
    delete_file = projection.delete_adapter_file

    def recorded(adapter_name: str, adapter_version: str, sha256_hex: str) -> None:
        # Read by another transaction than the one of the removal: the row is committed.
        seen.append((_row(projection, adapter_version).state, len(_removed_events(projection))))
        delete_file(adapter_name, adapter_version, sha256_hex)

    monkeypatch.setattr(projection, "delete_adapter_file", recorded)

    _remove(projection, "1.0.0")

    assert seen == [("removed", 1)]


def test_an_object_that_cannot_be_deleted_leaves_the_version_removed(
    projection: ProductProjection, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    registered = register_adapter_file(projection, sample_adapter_files["1.0.0"])

    def refuse(*_arguments: str) -> None:
        raise AdapterFileStoreError

    monkeypatch.setattr(projection, "delete_adapter_file", refuse)

    change = _remove(projection, "1.0.0")

    assert (change.outcome, change.file_deleted) == ("removed", False)
    assert _row(projection, "1.0.0").state == "removed"
    assert len(_removed_events(projection)) == 1
    # The object is left behind. A registration of the same file finds it and returns the version.
    monkeypatch.undo()
    assert _file(projection, registered) == sample_adapter_files["1.0.0"].read_bytes()
    assert register_adapter_file(projection, sample_adapter_files["1.0.0"]).state == "registered"


def test_a_second_removal_changes_nothing(
    projection: ProductProjection, sample_adapter_files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    register_adapter_file(projection, sample_adapter_files["1.0.0"])
    first = _remove(projection, "1.0.0")
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(projection, "delete_adapter_file", lambda *arguments: calls.append(arguments))

    again = projection.remove_adapter_version(
        SAMPLE, "1.0.0", actor="acct_" + "b" * 32, now=_REMOVED_AT + timedelta(days=1), event_for=_removed_event
    )

    assert (again.outcome, again.changed, again.file_deleted) == ("unchanged", False, None)
    assert again.version == first.version
    assert len(_removed_events(projection)) == 1
    assert calls == []


# --- Registering again ----------------------------------------------------------------------------


def test_registering_the_same_file_again_returns_the_version_to_registered(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    registered = register_adapter_file(projection, sample_adapter_files["1.0.0"])
    _remove(projection, "1.0.0")

    restored = register_adapter_file(projection, sample_adapter_files["1.0.0"])

    assert (restored.state, restored.sha256, restored.removed_by, restored.removed_at) == (
        "registered",
        registered.sha256,
        None,
        None,
    )
    assert _file(projection, restored) == sample_adapter_files["1.0.0"].read_bytes()
    # The version can be made active again, and a configuration is then validated with it.
    projection.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="the file is back")
    config_id = projection.create_configuration(_package(), registered_by=ADMIN).config_id
    summary = projection.lookup_configuration(config_id).value
    assert summary is not None
    assert summary.adapter == AdapterVersionRef(name=SAMPLE, version="1.0.0")


def test_another_checksum_for_a_removed_version_is_refused(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    registered = register_adapter_file(projection, sample_adapter_files["1.0.0"])
    removed = _remove(projection, "1.0.0").version

    with pytest.raises(AdapterVersionExistsError) as refused:
        projection.register_adapter_version(_as_new(registered, sha256="0" * 64), actor=ADMIN, now=T0)

    assert (refused.value.state, refused.value.sha256) == ("removed", registered.sha256)
    assert _row(projection, "1.0.0") == removed


def _both_at_once(actions: dict[str, Callable[[], object]]) -> dict[str, object]:
    """Run the actions at the same moment, each in a thread, and return the result or the refusal of each."""
    barrier = threading.Barrier(len(actions))
    results: dict[str, object] = {}

    def act(name: str) -> None:
        barrier.wait(timeout=30)
        try:
            results[name] = actions[name]()
        except (AdapterVersionActiveError, AdapterVersionNotKeptError) as error:
            results[name] = error

    threads = [threading.Thread(target=act, args=(name,)) for name in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert set(results) == set(actions)
    return results


def _activate(projection: ProductProjection, version: str, hour: int) -> AdapterAction:
    return projection.activate_adapter_version(
        SAMPLE, version, actor=ADMIN, reason="activate", now=T0 + timedelta(hours=hour)
    )


def test_a_removal_and_an_activation_of_one_version_at_the_same_moment_never_both_succeed(
    projection: ProductProjection, sample_adapter_files: dict[str, Path]
) -> None:
    """Either 1.0.0 is active and registered, or it is removed and 1.1.0 stays active."""
    install_adapter_file(projection, sample_adapter_files["1.0.0"])
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))

    for round_number in range(_ROUNDS):
        hour = 2 + 2 * round_number
        results = _both_at_once(
            {
                "activate": lambda hour=hour: _activate(projection, "1.0.0", hour),
                "remove": lambda: _remove(projection, "1.0.0"),
            }
        )

        row = _row(projection, "1.0.0")
        active = projection.read_active_version(SAMPLE)
        assert active is not None
        if isinstance(results["remove"], AdapterVersionActiveError):
            # The activation committed first: the removal found the version active.
            assert isinstance(results["activate"], AdapterAction)
            assert (row.state, active.adapter_version) == ("registered", "1.0.0")
            # Make 1.1.0 active again, so that the next round starts from the same state.
            _activate(projection, "1.1.0", hour + 1)
        else:
            # The removal committed first: the activation found the file removed.
            assert isinstance(results["remove"], AdapterVersionChange)
            assert isinstance(results["activate"], AdapterVersionNotKeptError)
            assert (row.state, active.adapter_version) == ("removed", "1.1.0")
            install_adapter_file(projection, sample_adapter_files["1.0.0"], now=T0 + timedelta(hours=hour + 1))
            _activate(projection, "1.1.0", hour + 1)
        # The active version always has its row registered and its file.
        current = _row(projection, active.adapter_version)
        assert current.state == "registered"
        assert _file(projection, current) == sample_adapter_files[current.adapter_version].read_bytes()
