"""A configuration that was stored while its adapter had no active version (spec 031, FR-026, FR-026a, FR-026c).

Such a configuration, for example one stored by a release before spec 031, has no validation with
an adapter version. While its adapter has no active version, its run is refused at its start with
``adapter-not-installed`` and a message that names ``adapters install``. After an install, its run
validates the stored version with the active version, records the validation, and plans.

A scheduled run that is refused at its start for its adapter does not count toward the failed runs
that stop its schedule (spec 021, FR-032; decision of the product owner on 2026-11-26). It neither
counts nor sets the count to zero. While its runs are refused, the schedule waits for an install,
with the name of the configuration. An install does not start a stopped schedule
again (FR-041a).

Covered elsewhere and not repeated here:

- the loading step refuses with this cause, and the failure record of each cause has its code and
  no read (``tests/adapter_files/test_loading.py``, ``test_flow_adapter_loading.py``);
- the refusal ``adapter-version-not-validated`` of a stored version that is not valid with the
  active version, which writes nothing (the same two files).
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.product_store import MAX_CONSECUTIVE_FAILURES, SCHEDULE_STOPPED_EVENT_TYPE, RunFilters
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.flow import service_sync_run
from infrahub_sync.service.schedules import adapter_action_fields, adapter_refusal
from tests.product_store.sample_adapters import SAMPLE
from tests.product_store.test_schedules import (
    _FIRST_START,
    _WORKER_ID,
    _admit,
    _failed_runs,
    _schedule,
    _schedule_events,
    _stored,
)
from tests.service import test_flow_adapter_loading as flow_tests
from tests.service.account_api import AccountApi, build_account_api
from tests.service.adapter_sites import run_adapter, site_over, stored_before_this_release
from tests.service.test_flow_adapter_loading import Site, _CountedCredentials, _flow, _refused

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.product_store import ConfigurationVersion, ScheduleRecord

_DAY = timedelta(days=1)

# The fixtures of the flow tests: a site whose worker reads a stand-in destination, and a throwaway Prefect backend.
flow_site = flow_tests.site
prefect_harness = flow_tests.prefect_harness


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(tmp_path, monkeypatch)


def _earlier_configuration(api: AccountApi, site: Site) -> ConfigurationVersion:
    """Store a configuration while the test adapter has no active version, with no validation."""
    site = site_over(api, site)
    version = stored_before_this_release(site, site.sync_configuration())
    assert api.store.read_active_version(SAMPLE) is None
    return version


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_is_refused_at_its_start_with_a_message_that_names_the_install(
    api: AccountApi, flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = _earlier_configuration(api, flow_site)

    state = _flow(flow_site, monkeypatch, version, "run-earlier-configuration")

    assert state.is_failed()
    # `_refused` checks the failure type, that neither side began a read, and that no credential was requested.
    failure = _refused(flow_site, "run-earlier-configuration", "adapter-not-installed", None)
    assert failure["adapter"] == {"name": SAMPLE, "version": None}
    assert failure["cause"] == "The adapter sample has no active version in this deployment"
    assert failure["next_action"] == (
        "Ask an Adapter Manager to install a version of the adapter with `infrahub-sync adapters install`, "
        "then plan again."
    )
    # The refusal wrote nothing: no validation, and no adapter version for the run.
    stored = api.store.lookup_configuration_version(version.config_id, 1).value
    assert stored is not None
    assert stored.validated_with == ()
    assert run_adapter(api, "run-earlier-configuration") is None


@pytest.mark.usefixtures("prefect_harness")
def test_the_configuration_plans_after_an_install_and_its_run_records_the_validation(
    api: AccountApi, flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = _earlier_configuration(api, flow_site)
    assert _flow(flow_site, monkeypatch, version, "run-before-the-install").is_failed()
    _CountedCredentials.requests = 0

    # An install by an administrator: version 1.0.0 becomes the active version.
    flow_site.register("1.0.0")
    state = _flow(flow_site, monkeypatch, version, "run-after-the-install")

    assert state.is_completed(), state.message
    stored = api.store.lookup_run("run-after-the-install").value
    assert stored is not None
    assert stored.summary["by_action"] == {"create": 1, "update": 1}, stored.summary
    row = api.store.read_adapter_version(SAMPLE, "1.0.0")
    assert row is not None
    # T245: the commit SHA and the SHA-256 of the lock of the version that the run loaded.
    assert run_adapter(api, "run-after-the-install") == {
        "name": SAMPLE,
        "version": "1.0.0",
        "sha256": row.sha256,
        "commit": row.git_commit,
        "lock_sha256": row.lock_sha256,
    }
    # The install created no configuration version: the run is a run of the version that was stored before.
    assert [item.registry_version for item in api.store.list_configuration_versions(version.config_id)] == [1]
    validated = api.store.lookup_configuration_version(version.config_id, 1).value
    assert validated is not None
    assert [ref.version for ref in validated.validated_with] == ["1.0.0"]


# --- The schedule of such a configuration (research R14; spec 021, FR-032) -------------------------


def _scheduled_sync(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch, schedule: ScheduleRecord, version: ConfigurationVersion, day: int
) -> tuple[str, Any]:
    """Admit one start of the schedule and run the service flow of its ``sync``; return the run and its state."""
    admitted = _admit(api.store, schedule, _FIRST_START + day * _DAY)
    run_id = admitted.run_id
    assert run_id is not None
    monkeypatch.setattr(service_flow, "_runtime", lambda: api.store)
    monkeypatch.setattr(
        service_flow, "_claim_current_execution", lambda _projection, _run_id, _stage: (f"flow-{run_id}", _WORKER_ID)
    )
    monkeypatch.setattr(service_flow, "create_markdown_artifact", lambda **_kwargs: None)
    state = service_sync_run(  # ty: ignore[no-matching-overload] - TODO: ty cannot select prefect's ParamSpec return_state overload
        run_id,
        "sync",
        version.config_id,
        version.registry_version,
        version.configuration_checksum,
        confirm_writes=True,
        return_state=True,
    )
    return run_id, state


def _wait(api: AccountApi, schedule: ScheduleRecord) -> dict[str, Any] | None:
    """Return what the schedule resource says about an adapter action, from the stored records."""
    stored = _stored(api.store, schedule.schedule_id)
    runs = api.store.list_runs(RunFilters(schedule_id=schedule.schedule_id), limit=1).items
    refusal = adapter_refusal(stored, runs[0] if runs else None, api.store.lookup_configuration(stored.config_id).value)
    fields = adapter_action_fields(refusal)
    # An install repairs `adapter-not-installed`, so the refusal is never `refused_for_adapter` here.
    assert fields["refused_for_adapter"] is None
    return fields["waiting_for_adapter_action"]


@pytest.mark.usefixtures("prefect_harness")
def test_scheduled_runs_refused_for_their_adapter_do_not_stop_the_schedule(
    api: AccountApi, flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused run is skipped over: it neither counts as failed nor sets the count to zero."""
    version = _earlier_configuration(api, flow_site)
    schedule = _schedule(api.store, config_id=version.config_id, owner=api.identifier("root"))
    api.store.create_schedule(schedule)

    run_id, state = _scheduled_sync(api, monkeypatch, schedule, version, 0)

    assert state.is_failed()
    failure = flow_site.failure(run_id, "sync")
    assert (failure["failure_type"], failure["reason"]) == ("adapter_unavailable", "adapter-not-installed")
    assert _CountedCredentials.requests == 0
    after_one = _stored(api.store, schedule.schedule_id)
    assert (after_one.state, after_one.consecutive_failures) == ("active", 0)

    run_ids = [run_id]
    for day in range(1, MAX_CONSECUTIVE_FAILURES + 1):
        refused, state = _scheduled_sync(api, monkeypatch, schedule, version, day)
        assert state.is_failed()
        run_ids.append(refused)

    after = _stored(api.store, schedule.schedule_id)
    assert (after.state, after.state_reason, after.consecutive_failures) == ("active", None, 0)
    assert SCHEDULE_STOPPED_EVENT_TYPE not in {event.event_type for event in _schedule_events(api.store, schedule)}
    # Each refused run is in the run list with its reason.
    listed = api.store.list_runs(RunFilters(schedule_id=schedule.schedule_id)).items
    assert {run.run_id for run in listed} == set(run_ids)
    assert {run.results["sync_failure"]["reason"] for run in listed} == {"adapter-not-installed"}


@pytest.mark.usefixtures("prefect_harness")
def test_the_schedule_waits_for_an_install_with_the_name_of_the_configuration_until_the_install(
    api: AccountApi, flow_site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = _earlier_configuration(api, flow_site)
    schedule = _schedule(api.store, config_id=version.config_id, owner=api.identifier("root"))
    api.store.create_schedule(schedule)
    assert _wait(api, schedule) is None

    run_id, _state = _scheduled_sync(api, monkeypatch, schedule, version, 0)

    summary = api.store.lookup_configuration(version.config_id).value
    assert summary is not None
    assert summary.name is not None
    assert _wait(api, schedule) == {
        "run_id": run_id,
        "config_id": version.config_id,
        "configuration_name": summary.name,
        "reason": "adapter-not-installed",
        "adapter_name": SAMPLE,
        "adapter_version": None,
    }

    # An install by an administrator: version 1.0.0 becomes the active version.
    flow_site.register("1.0.0")

    # The latest run is still the refused one, but the adapter now has an active version.
    assert _wait(api, schedule) is None
    assert _stored(api.store, schedule.schedule_id).state == "active"


def test_an_install_does_not_start_a_stopped_schedule_again(api: AccountApi, flow_site: Site) -> None:
    """Starting a stopped schedule is the administrator's action (decision of 2026-11-26)."""
    version = _earlier_configuration(api, flow_site)
    schedule = _schedule(api.store, config_id=version.config_id, owner=api.identifier("root"))
    api.store.create_schedule(schedule)
    _failed_runs(api.store, schedule, MAX_CONSECUTIVE_FAILURES)
    stopped = _stored(api.store, schedule.schedule_id)
    assert (stopped.state, stopped.state_reason) == ("stopped", "repeated-failures")
    events = _schedule_events(api.store, schedule)

    # An install by an administrator: version 1.0.0 becomes the active version.
    flow_site.register("1.0.0")

    after = _stored(api.store, schedule.schedule_id)
    assert (after.state, after.state_reason, after.consecutive_failures, after.updated_at) == (
        "stopped",
        "repeated-failures",
        MAX_CONSECUTIVE_FAILURES,
        stopped.updated_at,
    )
    assert _schedule_events(api.store, schedule) == events
    assert _admit(api.store, schedule, _FIRST_START + 9 * _DAY).cause == "schedule-not-active"
    assert _wait(api, schedule) is None
