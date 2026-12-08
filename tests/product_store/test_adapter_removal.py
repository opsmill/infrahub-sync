"""The removal of stored sources by the expiry task (spec 031, T263; FR-014, FR-021, FR-044, FR-093, FR-096).

The expiry task (``sync:expiry``) runs in the transaction of each install that makes a version active
(decision of T262: the trigger that existed before, with no new loop). For the installed adapter, it
removes the stored source of each version that is not active and that no unfinished run uses, and moves
the version row to ``removed`` with ``removed_by = sync:expiry`` (decision of T261: ``state`` says
whether the stored source is present). The version row, the history rows and the run records stay.

A run is unfinished while one of its stages runs or one of its executions has not ended, while its saved
plan can still be applied (phase ``planned``), and while its interrupted write can still be resumed (it
requires reconciliation and is not cancelled). A version that such a run uses keeps its stored source
until an install after that run ended.

An administrator removes a version that is not active (decision of the product owner of 2026-12-08):
``remove_adapter_version`` refuses the active version, and otherwise removes the stored source and moves
the row to ``removed`` with the account, as the expiry task does. An unfinished run does not keep a version
from this removal.

Each case of the ``projection`` fixture runs on three profiles, as the cases of
``test_adapter_versions.py`` do.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import (
    AdapterVersionActiveError,
    AdapterVersionExistsError,
    AdapterVersionNotFoundError,
    PrefectExecutionLink,
    ProductRun,
)
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.models import AdapterVersionRef
from infrahub_sync.service.events import ADAPTER_REMOVED, adapter_event
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_SOURCE,
    T0,
    install_sample,
    new_sample_version,
    sample_package_data,
    sample_stored_source,
)
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile
from tests.service.execution_fixtures import append_execution

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.product_store import AdapterAction, AdapterVersion, AuditEvent, ProductProjection
    from infrahub_sync.product_store.adapter_versions import AdapterVersionChange

_LATER = T0 + timedelta(hours=1)
_LATEST = T0 + timedelta(hours=2)


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the adapter removal store's PostgreSQL parameter")


def _expired_event(change: AdapterVersionChange) -> AuditEvent:
    version = change.version
    return adapter_event(
        ADAPTER_REMOVED,
        actor=EXPIRY_ACTOR,
        operation="adapter-install",
        name=version.adapter_name,
        version=version.adapter_version,
        sha256=version.sha256,
        created_at=version.removed_at,
    )


def _install(projection: ProductProjection, version: str, *, now: datetime) -> AdapterAction:
    """Install one version of the test adapter, with the event of each removal of a stored source."""
    return projection.install_adapter_version(
        new_sample_version(version),
        stored_source=sample_stored_source(version),
        actor=ADMIN,
        reason="a test install",
        source=SAMPLE_SOURCE,
        now=now,
        expired_event_for=_expired_event,
    )


def _row(projection: ProductProjection, version: str) -> AdapterVersion:
    found = projection.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


def _has_source(projection: ProductProjection, version: str) -> bool:
    return projection.read_stored_source(SAMPLE, version) is not None


def _removed_events(projection: ProductProjection) -> list[AuditEvent]:
    return [event for event in projection.audit_events() if event.event_type == ADAPTER_REMOVED]


def _run_using(projection: ProductProjection, run_id: str, version: str) -> None:
    """Create a run that loaded ``version`` of the test adapter, and leave it with a stage running."""
    projection.create_run(
        ProductRun(
            run_id=run_id,
            operation="plan",
            configuration_reference="sha256:configuration",
            actor=ADMIN,
            started_at=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc),
            phase="accepted",
        )
    )
    row = _row(projection, version)
    projection.record_run_adapter_use(
        run_id,
        adapter_name=SAMPLE,
        adapter_version=version,
        sha256_hex=row.sha256,
        git_commit=row.git_commit,
        lock_sha256=row.lock_sha256,
    )


# --- What the expiry task removes ----------------------------------------------------------------


def test_an_install_removes_the_stored_source_of_a_version_that_is_no_longer_active(
    projection: ProductProjection,
) -> None:
    first = _install(projection, "1.0.0", now=T0).version
    assert first is not None

    action = _install(projection, "1.1.0", now=_LATER)

    assert not _has_source(projection, "1.0.0")
    assert _has_source(projection, "1.1.0")
    removed = first.model_copy(update={"state": "removed", "removed_by": EXPIRY_ACTOR, "removed_at": _LATER})
    assert _row(projection, "1.0.0") == removed
    assert [(change.version, change.outcome) for change in action.expired] == [(removed, "removed")]
    (event,) = _removed_events(projection)
    assert (event.actor, event.operation) == (EXPIRY_ACTOR, "adapter-install")
    assert event.details is not None
    assert (event.details.adapter_version, event.details.sha256) == ("1.0.0", first.sha256)


def test_the_stored_source_of_the_active_version_is_never_removed(projection: ProductProjection) -> None:
    action = _install(projection, "1.0.0", now=T0)

    assert action.expired == ()
    assert _has_source(projection, "1.0.0")
    assert _row(projection, "1.0.0").state == "registered"
    assert _removed_events(projection) == []


def test_an_install_of_the_active_version_again_removes_nothing(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    _install(projection, "1.1.0", now=_LATER)

    again = _install(projection, "1.1.0", now=_LATEST)

    assert again.expired == ()
    assert len(_removed_events(projection)) == 1


# --- What an unfinished run keeps ----------------------------------------------------------------


@pytest.mark.parametrize(
    "finished",
    [
        pytest.param(None, id="a-stage-runs"),
        pytest.param(("planned", "succeeded"), id="a-saved-plan-can-be-applied"),
    ],
)
def test_an_unfinished_run_keeps_the_stored_source_of_the_version_that_it_uses(
    projection: ProductProjection, finished: tuple[str, str] | None
) -> None:
    """FR-093, FR-096: verify, apply and resume of a saved plan load the version that the plan recorded."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-unfinished", "1.0.0")
    if finished is not None:
        projection.finish_run("run-unfinished", phase=finished[0], outcome=finished[1], summary={}, results={})

    action = _install(projection, "1.1.0", now=_LATER)

    assert action.expired == ()
    assert _has_source(projection, "1.0.0")
    assert _row(projection, "1.0.0").state == "registered"
    assert _removed_events(projection) == []


def _with_execution(projection: ProductProjection, run_id: str, purpose: str) -> str:
    """Append an execution of ``purpose`` to the run and claim it, as a worker does; it has not ended."""
    flow_run_id = f"flow-{run_id}-{purpose}"
    append_execution(projection, run_id, PrefectExecutionLink(flow_run_id=flow_run_id, purpose=purpose, attempt=1))
    assert projection.claim_execution(run_id, flow_run_id, worker_id="8c1da53d-0e6b-4d3d-a0f1-97b6a9ccebf0")
    return flow_run_id


def test_an_interrupted_write_keeps_the_source_also_after_a_later_execution_failed(
    projection: ProductProjection,
) -> None:
    """The run stays resumable while it requires reconciliation and is not cancelled (spec 016)."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-interrupted", "1.0.0")
    flow_run_id = _with_execution(projection, "run-interrupted", "apply")
    assert projection.interrupt_execution("run-interrupted", flow_run_id, terminal_at=_LATER)
    _install(projection, "1.1.0", now=_LATER)
    assert _has_source(projection, "1.0.0")
    _install(projection, "1.0.0", now=_LATER + timedelta(minutes=1))
    # A later verify ends ``failed``; the write is still interrupted.
    projection.finish_run("run-interrupted", phase="failed", outcome="failed", summary={}, results={})
    run = projection.lookup_run("run-interrupted").value
    assert run is not None
    assert (run.phase, run.reconciliation_required) == ("failed", True)

    _install(projection, "1.1.0", now=_LATEST)

    assert _has_source(projection, "1.0.0")


def test_an_interrupted_plan_keeps_no_stored_source(projection: ProductProjection) -> None:
    """A plan is planned again, never resumed: its interruption requires no reconciliation."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-plan", "1.0.0")
    flow_run_id = _with_execution(projection, "run-plan", "plan")
    assert projection.interrupt_execution("run-plan", flow_run_id, terminal_at=_LATER)

    _install(projection, "1.1.0", now=_LATEST)

    assert not _has_source(projection, "1.0.0")


def test_an_execution_that_has_not_ended_keeps_the_source_in_any_phase(projection: ProductProjection) -> None:
    """A verify of a withdrawn plan runs while the run is ``cancelled`` and finished."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-verify", "1.0.0")
    projection.finish_run("run-verify", phase="cancelled", outcome="cancelled", summary={}, results={})
    _with_execution(projection, "run-verify", "verify")

    _install(projection, "1.1.0", now=_LATER)

    assert _has_source(projection, "1.0.0")


@pytest.mark.parametrize(
    ("phase", "outcome"),
    [("applied", "succeeded"), ("failed", "failed"), ("cancelled", "cancelled")],
)
def test_a_finished_run_keeps_no_stored_source(projection: ProductProjection, phase: str, outcome: str) -> None:
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-finished", "1.0.0")
    projection.finish_run("run-finished", phase=phase, outcome=outcome, summary={}, results={})

    _install(projection, "1.1.0", now=_LATER)

    assert not _has_source(projection, "1.0.0")
    assert _row(projection, "1.0.0").state == "removed"


def test_the_source_is_removed_by_the_first_install_after_the_run_ends(projection: ProductProjection) -> None:
    """No loop runs the expiry task (decision of T262): the next install that makes a version active does."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-later", "1.0.0")
    _install(projection, "1.1.0", now=_LATER)
    projection.finish_run("run-later", phase="applied", outcome="succeeded", summary={}, results={})
    assert _has_source(projection, "1.0.0")

    # 1.0.0 is active again, then 1.1.0: the second install removes the source of 1.0.0.
    _install(projection, "1.0.0", now=_LATEST)
    _install(projection, "1.1.0", now=_LATEST + timedelta(hours=1))

    assert not _has_source(projection, "1.0.0")
    assert _has_source(projection, "1.1.0")


def test_a_run_of_another_version_keeps_nothing(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    _install(projection, "1.1.0", now=_LATER)
    _run_using(projection, "run-other", "1.1.0")

    _install(projection, "1.0.0", now=_LATEST)

    # The run uses 1.1.0, so it keeps 1.1.0 and nothing else.
    assert _has_source(projection, "1.1.0")
    assert _has_source(projection, "1.0.0")


# --- What stays (FR-044, FR-096) -----------------------------------------------------------------


def test_the_version_row_the_history_and_the_run_records_stay(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    config_id = projection.create_configuration(
        ConfigurationPackage.model_validate(sample_package_data()), registered_by=ADMIN
    ).config_id
    _run_using(projection, "run-earlier", "1.0.0")
    used = projection.read_run_adapter_use("run-earlier")
    projection.finish_run("run-earlier", phase="applied", outcome="succeeded", summary={}, results={})
    history = projection.read_adapter_history(SAMPLE).items

    _install(projection, "1.1.0", now=_LATER)

    assert not _has_source(projection, "1.0.0")
    # The run keeps its record of the version, the commit and the SHA-256 of the lock.
    assert projection.read_run_adapter_use("run-earlier") == used
    assert used is not None
    row = _row(projection, "1.0.0")
    assert (used.adapter_version, used.sha256, used.git_commit, used.lock_sha256) == (
        "1.0.0",
        row.sha256,
        row.git_commit,
        row.lock_sha256,
    )
    # The history keeps each entry; the entry of 1.0.0 says that its source is no longer stored.
    after = projection.read_adapter_history(SAMPLE).items
    assert [entry.history_id for entry in after][1:] == [entry.history_id for entry in history]
    assert [(entry.adapter_version, entry.file_kept) for entry in after] == [("1.1.0", True), ("1.0.0", False)]
    # The configuration version still shows the version that it was validated with.
    found = projection.lookup_configuration_version(config_id, 1).value
    assert found is not None
    assert AdapterVersionRef(name=SAMPLE, version="1.0.0") in found.validated_with


# --- An install of the same checksum stores the source again (FR-014) ----------------------------


def test_an_install_of_the_same_checksum_stores_the_source_again(projection: ProductProjection) -> None:
    first = _install(projection, "1.0.0", now=T0).version
    assert first is not None
    _install(projection, "1.1.0", now=_LATER)

    restored = _install(projection, "1.0.0", now=_LATEST)

    assert restored.outcome == "restored"
    # The row returns to ``registered`` with the time of this install.
    assert _row(projection, "1.0.0") == first.model_copy(update={"registered_at": _LATEST})
    assert projection.read_stored_source(SAMPLE, "1.0.0") == sample_stored_source("1.0.0")
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"
    # The same install removed the source of 1.1.0, which is no longer active.
    assert not _has_source(projection, "1.1.0")


def test_another_checksum_for_a_version_whose_source_was_removed_is_refused(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    _install(projection, "1.1.0", now=_LATER)
    removed = _row(projection, "1.0.0")

    with pytest.raises(AdapterVersionExistsError) as refused:
        install_sample(projection, "1.1.0", as_version="1.0.0", now=_LATEST)

    assert (refused.value.state, refused.value.sha256) == ("removed", removed.sha256)
    assert _row(projection, "1.0.0") == removed
    assert not _has_source(projection, "1.0.0")


# --- A removal by an administrator (decision of the product owner of 2026-12-08) -------------------

_REMOVER = "acct_" + "b" * 32
_REMOVE_REASON = "the version has a defect"


def _removed_by_account(change: AdapterVersionChange) -> AuditEvent:
    version = change.version
    return adapter_event(
        ADAPTER_REMOVED,
        actor=_REMOVER,
        operation="adapter-remove",
        name=version.adapter_name,
        version=version.adapter_version,
        sha256=version.sha256,
        reason=_REMOVE_REASON,
        created_at=_LATEST,
    )


def _remove(projection: ProductProjection, version: str, *, now: datetime = _LATEST) -> AdapterVersionChange:
    return projection.remove_adapter_version(SAMPLE, version, actor=_REMOVER, now=now, event_for=_removed_by_account)


def test_the_active_version_is_refused_and_nothing_changes(projection: ProductProjection) -> None:
    installed = _install(projection, "1.0.0", now=T0).version
    assert installed is not None

    with pytest.raises(AdapterVersionActiveError) as refused:
        _remove(projection, "1.0.0")

    assert refused.value.version == installed
    assert _row(projection, "1.0.0") == installed
    assert _has_source(projection, "1.0.0")
    active = projection.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert _removed_events(projection) == []


@pytest.mark.parametrize("version", ["9.9.9", "not a version"])
def test_a_version_with_no_row_is_refused(projection: ProductProjection, version: str) -> None:
    _install(projection, "1.0.0", now=T0)

    with pytest.raises(AdapterVersionNotFoundError) as refused:
        _remove(projection, version)

    assert (refused.value.adapter_name, refused.value.adapter_version) == (SAMPLE, version)
    assert _removed_events(projection) == []


def test_a_version_that_is_not_active_loses_its_stored_source_and_records_the_account_and_the_reason(
    projection: ProductProjection,
) -> None:
    first = _install(projection, "1.0.0", now=T0).version
    assert first is not None
    # A run of 1.0.0 is unfinished, so the install of 1.1.0 keeps its source.
    _run_using(projection, "run-kept", "1.0.0")
    _install(projection, "1.1.0", now=_LATER)
    assert _has_source(projection, "1.0.0")
    history = projection.read_adapter_history(SAMPLE).items

    change = _remove(projection, "1.0.0")

    removed = first.model_copy(update={"state": "removed", "removed_by": _REMOVER, "removed_at": _LATEST})
    assert (change.version, change.outcome) == (removed, "removed")
    assert _row(projection, "1.0.0") == removed
    assert not _has_source(projection, "1.0.0")
    assert _has_source(projection, "1.1.0")
    (event,) = _removed_events(projection)
    assert (event.actor, event.operation, event.reason) == (_REMOVER, "adapter-remove", _REMOVE_REASON)
    assert {(item.kind, item.id) for item in event.related} == {
        ("account", _REMOVER),
        ("adapter_version", "sample@1.0.0"),
    }
    # The history keeps each entry; the entry of 1.0.0 says that its source is no longer stored (FR-044).
    after = projection.read_adapter_history(SAMPLE).items
    assert [entry.history_id for entry in after] == [entry.history_id for entry in history]
    assert [(entry.adapter_version, entry.file_kept) for entry in after] == [("1.1.0", True), ("1.0.0", False)]


@pytest.mark.parametrize(
    "finished",
    [
        pytest.param(None, id="a-stage-runs"),
        pytest.param(("planned", "succeeded"), id="a-saved-plan-can-be-applied"),
    ],
)
def test_an_unfinished_run_does_not_keep_a_version_from_a_removal(
    projection: ProductProjection, finished: tuple[str, str] | None
) -> None:
    """Decision of 2026-12-08: only the expiry task keeps the sources that unfinished runs use."""
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-unfinished", "1.0.0")
    if finished is not None:
        projection.finish_run("run-unfinished", phase=finished[0], outcome=finished[1], summary={}, results={})
    _install(projection, "1.1.0", now=_LATER)
    used = projection.read_run_adapter_use("run-unfinished")

    change = _remove(projection, "1.0.0")

    assert change.outcome == "removed"
    assert not _has_source(projection, "1.0.0")
    # The run keeps its record of the version.
    assert projection.read_run_adapter_use("run-unfinished") == used


def test_a_second_removal_changes_nothing(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    _run_using(projection, "run-kept", "1.0.0")
    _install(projection, "1.1.0", now=_LATER)
    first = _remove(projection, "1.0.0")

    again = _remove(projection, "1.0.0", now=_LATEST + timedelta(hours=1))

    assert (again.outcome, again.changed) == ("unchanged", False)
    assert again.version == first.version
    assert len(_removed_events(projection)) == 1


def test_a_version_that_the_expiry_task_removed_is_not_removed_again(projection: ProductProjection) -> None:
    _install(projection, "1.0.0", now=T0)
    _install(projection, "1.1.0", now=_LATER)
    expired = _row(projection, "1.0.0")
    assert expired.removed_by == EXPIRY_ACTOR

    again = _remove(projection, "1.0.0")

    assert (again.outcome, again.version) == ("unchanged", expired)
    assert [event.actor for event in _removed_events(projection)] == [EXPIRY_ACTOR]


def test_an_install_of_the_same_checksum_after_a_removal_stores_the_source_again(
    projection: ProductProjection,
) -> None:
    first = _install(projection, "1.0.0", now=T0).version
    assert first is not None
    _run_using(projection, "run-kept", "1.0.0")
    _install(projection, "1.1.0", now=_LATER)
    _remove(projection, "1.0.0")

    restored = _install(projection, "1.0.0", now=_LATEST + timedelta(hours=1))

    assert restored.outcome == "restored"
    assert _row(projection, "1.0.0").state == "registered"
    assert projection.read_stored_source(SAMPLE, "1.0.0") == sample_stored_source("1.0.0")
