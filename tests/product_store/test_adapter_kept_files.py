"""The automatic removal of the files that Sync no longer keeps (spec 031, T132; FR-058, US4 scenario 3).

After each action that makes a version active, Sync keeps the files of the five versions installed
or added most recently (by ``registered_at``, the versions that a start added included) and the
file of the active version, and removes the others, the oldest first: the row goes to ``removed``
with ``removed_by = sync:expiry`` and the event ``adapter.removed``, and the object is deleted after
the transaction.

The versions are the declaration of the test adapter ``sample`` under other version numbers; each
install stores a stand-in object with the checksum of its row. Each case runs on three profiles.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.product_store import AdapterFileStoreError, AdapterFileUnavailableError, AuditEvent, InstallSource
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR, EXPIRY_REASON
from infrahub_sync.service.events import ADAPTER_REMOVED, adapter_event
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    T0,
    install_sample,
    new_sample_version,
    sample_content,
)
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import AdapterAction, AdapterVersion, AdapterVersionChange, ProductProjection


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the kept adapter files' PostgreSQL parameter")


def _expired_event(change: AdapterVersionChange) -> AuditEvent:
    version = change.version
    return adapter_event(
        ADAPTER_REMOVED,
        actor=EXPIRY_ACTOR,
        operation="adapter-expire",
        name=version.adapter_name,
        version=version.adapter_version,
        sha256=version.sha256,
        reason=EXPIRY_REASON,
        created_at=version.removed_at,
    )


def _version(number: int) -> str:
    return f"1.{number}.0"


def _install(projection: ProductProjection, number: int, *, hour: int | None = None) -> AdapterAction:
    """Install version ``1.<number>.0`` at the hour ``number`` unless ``hour`` is given."""
    new = new_sample_version("1.0.0", as_version=_version(number))
    projection.put_adapter_file(SAMPLE, new.adapter_version, sample_content(new.declaration))
    return projection.install_adapter_version(
        new,
        actor=ADMIN,
        reason="install",
        source=InstallSource(kind="file"),
        now=T0 + timedelta(hours=number if hour is None else hour),
        expired_event_for=_expired_event,
    )


def _activate(projection: ProductProjection, number: int, *, hour: int) -> AdapterAction:
    return projection.activate_adapter_version(
        SAMPLE,
        _version(number),
        actor=ADMIN,
        reason="activate",
        now=T0 + timedelta(hours=hour),
        expired_event_for=_expired_event,
    )


def _registered(projection: ProductProjection) -> list[str]:
    page = projection.list_adapter_versions(adapter_name=SAMPLE)
    return sorted((item.adapter_version for item in page.items), key=lambda text: int(text.split(".")[1]))


def _row(projection: ProductProjection, number: int) -> AdapterVersion:
    found = projection.read_adapter_version(SAMPLE, _version(number))
    assert found is not None
    return found


def _has_object(projection: ProductProjection, row: AdapterVersion) -> bool:
    try:
        projection.read_adapter_file(
            row.adapter_name, row.adapter_version, row.sha256, size_bytes=row.size_bytes, limit=row.size_bytes
        )
    except AdapterFileUnavailableError:
        return False
    return True


def _expired_events(projection: ProductProjection) -> list[AuditEvent]:
    return [event for event in projection.audit_events() if event.event_type == ADAPTER_REMOVED]


def test_seven_installs_keep_the_five_most_recent_files_the_oldest_removed_first(
    projection: ProductProjection,
) -> None:
    actions = [_install(projection, number) for number in range(7)]

    # The sixth install removes 1.0.0, the seventh 1.1.0: each time the oldest.
    assert [len(action.expired) for action in actions] == [0, 0, 0, 0, 0, 1, 1]
    assert [change.version.adapter_version for action in actions for change in action.expired] == ["1.0.0", "1.1.0"]
    assert all(change.file_deleted for action in actions for change in action.expired)
    assert _registered(projection) == [_version(number) for number in range(2, 7)]
    for number in (0, 1):
        row = _row(projection, number)
        assert (row.state, row.removed_by, row.removed_at) == (
            "removed",
            EXPIRY_ACTOR,
            T0 + timedelta(hours=number + 5),
        )
        assert not _has_object(projection, row)
    assert all(_has_object(projection, _row(projection, number)) for number in range(2, 7))
    events = _expired_events(projection)
    assert [(event.actor, event.reason) for event in events] == [(EXPIRY_ACTOR, EXPIRY_REASON)] * 2
    assert sorted(event.details.adapter_version for event in events if event.details) == ["1.0.0", "1.1.0"]
    # The history keeps the entries of the removed versions, which no longer have a file.
    entries = {entry.adapter_version: entry for entry in projection.read_adapter_history(SAMPLE, limit=10).items}
    assert (entries["1.0.0"].file_kept, entries["1.1.0"].file_kept, entries["1.2.0"].file_kept) == (False, False, True)


def test_an_active_version_older_than_five_newer_ones_is_kept_in_addition(projection: ProductProjection) -> None:
    """Versions that a start added are counted: here they are registered without being made active."""
    _install(projection, 0)
    for number in range(1, 7):
        projection.register_adapter_version(
            new_sample_version("1.0.0", as_version=_version(number)).model_copy(update={"origin": "image"}),
            actor="sync:bootstrap",
            now=T0 + timedelta(hours=number),
        )

    action = _activate(projection, 1, hour=10)

    # Kept: 1.2.0 to 1.6.0, the five most recent, and 1.1.0, the active version: six files.
    assert [change.version.adapter_version for change in action.expired] == ["1.0.0"]
    assert _registered(projection) == [_version(number) for number in range(1, 7)]
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.1.0"


def test_a_removed_version_installed_again_counts_as_recent(projection: ProductProjection) -> None:
    for number in range(6):
        _install(projection, number)
    assert _row(projection, 0).state == "removed"

    again = _install(projection, 0, hour=20)

    # 1.0.0 is registered again with the time of this install, so it is the most recent: the
    # oldest of the others, 1.1.0, is removed in its place.
    assert again.outcome == "restored"
    assert [change.version.adapter_version for change in again.expired] == ["1.1.0"]
    restored = _row(projection, 0)
    assert (restored.state, restored.registered_at) == ("registered", T0 + timedelta(hours=20))
    assert _has_object(projection, restored)
    assert _registered(projection) == ["1.0.0", *(_version(number) for number in range(2, 6))]


def test_an_object_that_cannot_be_deleted_leaves_the_version_removed(
    projection: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(5):
        _install(projection, number)

    def refuse(*_arguments: str) -> None:
        raise AdapterFileStoreError

    monkeypatch.setattr(projection, "delete_adapter_file", refuse)

    action = _install(projection, 5)

    (change,) = action.expired
    assert (change.version.adapter_version, change.file_deleted) == ("1.0.0", False)
    assert _row(projection, 0).state == "removed"
    monkeypatch.undo()
    assert _has_object(projection, _row(projection, 0))


def test_a_check_removes_nothing(projection: ProductProjection) -> None:
    for number in range(5):
        _install(projection, number)

    action = install_sample(projection, "1.0.0", as_version=_version(5), check=True)

    assert action.expired == ()
    assert _registered(projection) == [_version(number) for number in range(5)]
