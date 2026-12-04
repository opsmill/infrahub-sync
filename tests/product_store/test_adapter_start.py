"""The start rule in the product store (spec 031, T141; FR-032, decision E).

``ProductProjection.start_adapter_version`` decides, in the transaction that holds the lock of the
adapter name and of the row of its active version, whether a version of the image becomes active,
is added as a kept version, or is left as it is. Each case runs on the three profiles of
``test_adapter_installs.py``. The rows of the test adapter ``sample`` are written from the
declaration of the fixture project, with a stand-in object.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.product_store import (
    AdapterVersionExistsError,
    AuditEvent,
    EventDetails,
    RelatedResource,
)
from infrahub_sync.product_store.adapter_installs import (
    EXPIRY_ACTOR,
    START_REASON_ACTIVE_CANNOT_RUN,
    START_REASON_NO_ACTIVE_VERSION,
)
from tests.product_store.sample_adapters import ADMIN, SAMPLE, T0, install_sample, new_sample_version, sample_content
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from datetime import datetime
    from pathlib import Path

    from infrahub_sync.product_store import AdapterAction, AdapterVersion, AdapterVersionChange, ProductProjection

START_ACTOR = "sync:bootstrap"
INSTALLED = "infrahub_sync.adapter.installed"
REMOVED = "infrahub_sync.adapter.removed"


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter start store's PostgreSQL parameter")


def _installed(action: AdapterAction) -> AuditEvent:
    return AuditEvent(
        event_id=f"start-{action.history_id}",
        actor=START_ACTOR,
        operation="adapter-start",
        reason=None,
        outcome="accepted",
        created_at=T0,
        event_type=INSTALLED,
        related=(RelatedResource(kind="adapter_version", id=f"{action.adapter_name}@{action.adapter_version}"),),
        details=EventDetails(adapter_version=action.adapter_version, sha256=action.sha256),
    )


def _removed(change: AdapterVersionChange) -> AuditEvent:
    version = change.version
    return AuditEvent(
        event_id=f"expired-{version.adapter_version}",
        actor=EXPIRY_ACTOR,
        operation="adapter-start",
        reason="kept-versions-limit",
        outcome="accepted",
        created_at=T0,
        event_type=REMOVED,
        related=(RelatedResource(kind="adapter_version", id=f"{version.adapter_name}@{version.adapter_version}"),),
        details=EventDetails(adapter_version=version.adapter_version, sha256=version.sha256),
    )


def _never(_version: AdapterVersion) -> bool:
    return False


def _always(_version: AdapterVersion) -> bool:
    return True


def _start(
    projection: ProductProjection,
    version: str,
    *,
    as_version: str | None = None,
    cannot_run: Callable[[AdapterVersion], bool] = _never,
    now: datetime = T0,
) -> AdapterAction | None:
    new = new_sample_version(version, as_version=as_version).model_copy(update={"origin": "image"})
    if projection.read_adapter_version(SAMPLE, new.adapter_version) is None:
        projection.put_adapter_file(SAMPLE, new.adapter_version, sample_content(new.declaration))
    return projection.start_adapter_version(
        new,
        actor=START_ACTOR,
        cannot_run=cannot_run,
        now=now,
        event_for=_installed,
        expired_event_for=_removed,
    )


def _events(projection: ProductProjection, event_type: str) -> list[AuditEvent]:
    return [event for event in projection.audit_events() if event.event_type == event_type]


def test_with_no_active_version_the_start_records_and_activates_the_version(projection: ProductProjection) -> None:
    action = _start(projection, "1.0.0")

    assert action is not None
    assert (action.action, action.outcome, action.previous_version) == ("start", "registered", None)
    assert action.history_id is not None
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert (active.adapter_version, active.history_id) == ("1.0.0", action.history_id)
    (entry,) = projection.read_adapter_history(SAMPLE).items
    assert (entry.action, entry.actor, entry.reason, entry.source_kind) == (
        "start",
        START_ACTOR,
        START_REASON_NO_ACTIVE_VERSION,
        "image",
    )
    row = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    assert (row.origin, row.registered_by) == ("image", START_ACTOR)
    assert [event.details.adapter_version for event in _events(projection, INSTALLED) if event.details] == ["1.0.0"]


def test_with_an_active_version_that_can_run_the_start_adds_a_kept_version(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")

    action = _start(projection, "1.1.0", now=T0 + timedelta(minutes=1))

    assert action is not None
    assert (action.action, action.outcome, action.previous_version, action.history_id) == (
        "start",
        "registered",
        "1.0.0",
        None,
    )
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert [entry.action for entry in projection.read_adapter_history(SAMPLE).items] == ["install"]
    assert _events(projection, INSTALLED) == []


def test_with_an_active_version_that_cannot_run_the_start_activates_the_version(
    projection: ProductProjection,
) -> None:
    install_sample(projection, "1.0.0")

    action = _start(projection, "1.1.0", cannot_run=_always, now=T0 + timedelta(minutes=1))

    assert action is not None
    assert (action.action, action.previous_version) == ("start", "1.0.0")
    assert action.history_id is not None
    entry = projection.read_adapter_history(SAMPLE).items[0]
    assert (entry.action, entry.reason, entry.previous_version) == ("start", START_REASON_ACTIVE_CANNOT_RUN, "1.0.0")


def test_a_registered_row_with_no_active_version_is_activated_as_it_is(projection: ProductProjection) -> None:
    """A database of an earlier start: the row is kept, and nothing is recorded again."""
    new = new_sample_version("1.0.0").model_copy(update={"origin": "image"})
    projection.put_adapter_file(SAMPLE, "1.0.0", sample_content(new.declaration))
    projection.register_adapter_version(new, actor=START_ACTOR, now=T0)

    action = _start(projection, "1.0.0", now=T0 + timedelta(minutes=1))

    assert action is not None
    assert (action.outcome, action.action) == ("unchanged", "start")
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_a_version_that_has_a_row_and_activates_nothing_writes_nothing(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")
    install_sample(projection, "1.1.0", now=T0 + timedelta(minutes=1))
    events = projection.audit_events()

    assert _start(projection, "1.1.0", now=T0 + timedelta(minutes=2)) is None
    assert projection.audit_events() == events


def test_a_removed_version_is_never_added_again(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")
    install_sample(projection, "1.1.0", now=T0 + timedelta(minutes=1))
    projection.remove_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, now=T0 + timedelta(minutes=2))

    assert _start(projection, "1.0.0", cannot_run=_always, now=T0 + timedelta(minutes=3)) is None
    row = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    assert row.state == "removed"


def test_another_checksum_for_the_version_is_refused(projection: ProductProjection) -> None:
    install_sample(projection, "1.0.0")
    other = new_sample_version("1.1.0", as_version="1.0.0").model_copy(update={"origin": "image"})

    with pytest.raises(AdapterVersionExistsError):
        projection.start_adapter_version(other, actor=START_ACTOR, cannot_run=_never, now=T0)


def test_a_kept_version_that_a_start_adds_counts_for_the_automatic_removal(projection: ProductProjection) -> None:
    """FR-058: six versions are kept before the start, so the start removes the oldest, with its event."""
    for minor in range(6):
        install_sample(projection, "1.0.0", as_version=f"0.{minor}.0", now=T0 + timedelta(minutes=minor))
    kept = [
        row.adapter_version
        for row in projection.list_adapter_versions(adapter_name=SAMPLE, limit=20).items
        if row.state == "registered"
    ]
    assert kept == ["0.1.0", "0.2.0", "0.3.0", "0.4.0", "0.5.0"]

    action = _start(projection, "1.1.0", now=T0 + timedelta(hours=1))

    assert action is not None
    assert [change.version.adapter_version for change in action.expired] == ["0.1.0"]
    assert [
        (event.actor, event.details.adapter_version if event.details else None)
        for event in _events(projection, REMOVED)
    ] == [(EXPIRY_ACTOR, "0.1.0")]
    row = projection.read_adapter_version(SAMPLE, "0.1.0")
    assert row is not None
    assert (row.state, row.removed_by) == ("removed", EXPIRY_ACTOR)
