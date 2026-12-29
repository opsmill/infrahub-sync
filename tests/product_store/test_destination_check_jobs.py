"""The table of destination check jobs (spec 036, FR-022, T027, T028, T032).

Each test runs on SQLite, on the PostgreSQL dialect (emulated, as the other store tests do) and, with the
marker ``integration``, on a real PostgreSQL server. The test with several threads does not run on the
emulated profile, which discards the lock that serializes the new checks of an account.
"""

from __future__ import annotations

import contextlib
import hashlib
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import SecretStr

from infrahub_sync.account_roles import Role
from infrahub_sync.product_store.destination_checks import (
    CHECK_ACCOUNT_LIMIT,
    CHECK_CLAIM_SECONDS,
    CHECK_RETENTION_SECONDS,
    DestinationCheckJob,
    DestinationCheckLimitError,
)
from infrahub_sync.product_store.models import AuditEvent, EventFilters, RelatedResource
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

_NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
_WORKER = "6f0b4f4e-2d6c-4a43-9a4c-1f5b8f0b1c11"
_FLOW_RUN = "2b9a4a4e-2d6c-4a43-9a4c-1f5b8f0b1c22"
_PROOF = SecretStr("proof-of-the-claim")


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the destination check store's PostgreSQL parameter")


@pytest.fixture(params=("local", pytest.param("postgresql", marks=pytest.mark.integration)))
def serialized_projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the destination check store's PostgreSQL parameter")


def _manager(projection: ProductProjection, name: str = "manager") -> str:
    account = projection.create_account(name=name, password_hash=None)
    assert projection.set_account_role(account.account_id, Role.CONFIGURATION_MANAGER, granted=True)
    return account.account_id


def _job(
    actor: str, check_id: str = "chk-1", *, created_at: datetime = _NOW, checksum: str | None = None
) -> DestinationCheckJob:
    """Return a queued check of a sync configuration; each check identifier checks its own sync configuration unless ``checksum`` is given."""
    return DestinationCheckJob(
        check_id=check_id,
        actor=actor,
        kind="configuration",
        config_id=None,
        registry_version=None,
        sync_configuration={"configuration": {"name": "edge"}},
        configuration_checksum=checksum or hashlib.sha256(check_id.encode()).hexdigest(),
        destination_name="infrahub",
        credential_name="infrahub-token",
        branch="review",
        page_offset=0,
        page_limit=256,
        state="queued",
        created_at=created_at,
    )


def _claimed(projection: ProductProjection, check_id: str = "chk-1") -> None:
    assert projection.claim_destination_check(
        check_id, worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, claimed_at=_NOW
    )


def _event(actor: str) -> AuditEvent:
    return AuditEvent(
        event_id="a-" + "1" * 32,
        actor=actor,
        operation="release-destination-check-credentials",
        reason=None,
        outcome="accepted",
        created_at=_NOW,
        event_type="infrahub_sync.credential.released",
        related=(RelatedResource(kind="credential", id="infrahub-token"),),
    )


def test_a_check_is_stored_queued_and_read_back(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)

    assert projection.read_destination_check("chk-1") == _job(actor)
    assert projection.read_destination_check("chk-unknown") is None


def test_one_worker_execution_claims_a_queued_check_once(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)

    _claimed(projection)
    assert not projection.claim_destination_check(
        "chk-1", worker_id=_WORKER, flow_run_id="other-flow-run", proof=SecretStr("other"), claimed_at=_NOW
    )
    job = projection.read_destination_check("chk-1")
    assert job is not None
    assert job.state == "running"
    assert job.claim_expires_at == _NOW + timedelta(seconds=CHECK_CLAIM_SECONDS)
    # The store keeps a verifier, never the proof.
    assert job.verifier is not None
    assert _PROOF.get_secret_value() not in job.verifier


def test_the_release_is_authorized_only_for_the_active_claim(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)

    def authorize(
        *,
        worker_id: str = _WORKER,
        flow_run_id: str = _FLOW_RUN,
        proof: SecretStr | None = _PROOF,
        now: datetime = _NOW + timedelta(seconds=1),
    ) -> DestinationCheckJob | None:
        return projection.authorize_destination_check_release(
            "chk-1", worker_id=worker_id, flow_run_id=flow_run_id, proof=proof, now=now
        )

    assert authorize() is not None
    assert authorize(proof=None) is None
    assert authorize(proof=SecretStr("another-proof")) is None
    assert authorize(worker_id="7f0b4f4e-2d6c-4a43-9a4c-1f5b8f0b1c11") is None
    assert authorize(flow_run_id="another-flow-run") is None
    # The claim expires.
    assert authorize(now=_NOW + timedelta(seconds=CHECK_CLAIM_SECONDS)) is None


def test_the_proof_of_one_check_is_refused_for_another(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor, "chk-1"), now=_NOW)
    projection.create_destination_check(_job(actor, "chk-2"), now=_NOW)
    _claimed(projection, "chk-1")
    assert projection.claim_destination_check(
        "chk-2", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=SecretStr("proof-two"), claimed_at=_NOW
    )

    assert (
        projection.authorize_destination_check_release(
            "chk-2", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW
        )
        is None
    )


def test_a_queued_or_ended_check_releases_nothing(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    assert (
        projection.authorize_destination_check_release(
            "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW
        )
        is None
    )
    _claimed(projection)
    assert projection.finish_destination_check(
        "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, result={"findings": []}, ended_at=_NOW
    )
    assert (
        projection.authorize_destination_check_release(
            "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW
        )
        is None
    )


def test_the_release_needs_a_starter_who_may_still_manage_configurations(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)
    assert projection.set_account_role(actor, Role.CONFIGURATION_MANAGER, granted=False)

    assert (
        projection.authorize_destination_check_release(
            "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW
        )
        is None
    )


def test_an_authorized_release_commits_its_event(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)

    assert projection.authorize_destination_check_release(
        "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW, event=_event(actor)
    )

    page = projection.list_events(EventFilters(event_types=("infrahub_sync.credential.released",)))
    assert [event.operation for event in page.items] == ["release-destination-check-credentials"]


def test_a_finished_check_keeps_its_result_and_drops_its_configuration(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)
    result = {"findings": [], "destination_read": "read", "destination_schema_fingerprint": "f" * 64}

    assert not projection.finish_destination_check(
        "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=SecretStr("wrong"), result=result
    )
    assert projection.finish_destination_check(
        "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, result=result, ended_at=_NOW
    )

    job = projection.read_destination_check("chk-1")
    assert job is not None
    assert (job.state, job.result, job.sync_configuration, job.ended_at) == ("done", result, None, _NOW)


def test_a_failed_check_records_its_failure_type(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)

    assert projection.finish_destination_check(
        "chk-1", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, failure="adapter_unavailable", ended_at=_NOW
    )

    job = projection.read_destination_check("chk-1")
    assert job is not None
    assert (job.state, job.failure, job.result) == ("failed", "adapter_unavailable", None)


def test_a_check_that_was_never_claimed_can_be_failed_by_the_sync_api(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)

    assert projection.fail_destination_check("chk-1", from_state="queued", failure="orchestration_unavailable")
    assert not projection.fail_destination_check("chk-1", from_state="queued", failure="internal_error")
    job = projection.read_destination_check("chk-1")
    assert job is not None
    assert (job.state, job.failure) == ("failed", "orchestration_unavailable")


def test_old_ended_checks_are_removed_when_a_check_is_written(projection: ProductProjection) -> None:
    actor = _manager(projection)
    long_ago = _NOW - timedelta(seconds=CHECK_RETENTION_SECONDS + 60)
    projection.create_destination_check(_job(actor, "chk-old", created_at=long_ago), now=long_ago)
    projection.fail_destination_check("chk-old", from_state="queued", failure="internal_error", ended_at=long_ago)
    projection.create_destination_check(_job(actor, "chk-queued", created_at=long_ago), now=long_ago)

    projection.create_destination_check(_job(actor, "chk-new"), now=_NOW)

    assert projection.read_destination_check("chk-old") is None
    # A check that no worker claimed is removed after the same time (decided on 2026-12-08).
    assert projection.read_destination_check("chk-queued") is None
    assert projection.read_destination_check("chk-new") is not None


def test_a_check_that_no_worker_claimed_is_removed_after_the_retention(projection: ProductProjection) -> None:
    """Decided 2026-12-08: an unclaimed job is removed after seven days, like an ended one, with its sync configuration."""
    actor = _manager(projection)
    long_ago = _NOW - timedelta(seconds=CHECK_RETENTION_SECONDS + 60)
    recent = _NOW - timedelta(seconds=CHECK_RETENTION_SECONDS - 60)
    projection.create_destination_check(_job(actor, "chk-unclaimed", created_at=long_ago), now=long_ago)
    projection.create_destination_check(_job(actor, "chk-recent", created_at=recent), now=recent)

    projection.create_destination_check(_job(_manager(projection, "other"), "chk-new"), now=_NOW)

    assert projection.read_destination_check("chk-unclaimed") is None
    assert projection.read_destination_check("chk-recent") is not None


def _version_job(
    actor: str, check_id: str, registry_version: int = 1, *, created_at: datetime = _NOW
) -> DestinationCheckJob:
    return replace(
        _job(actor, check_id, created_at=created_at),
        kind="version",
        config_id="cfg-1",
        registry_version=registry_version,
        sync_configuration=None,
    )


def _submitted(projection: ProductProjection, job: DestinationCheckJob) -> int:
    """Write ``job`` and replace the checks it supersedes, as the Sync API does once its flow run is submitted."""
    projection.create_destination_check(job, now=job.created_at)
    return projection.replace_earlier_destination_checks(job, now=job.created_at)


def _state(projection: ProductProjection, check_id: str) -> tuple[str, str | None]:
    job = projection.read_destination_check(check_id)
    assert job is not None
    return job.state, job.failure


def test_a_new_check_replaces_the_earlier_open_check_of_the_same_person_and_version(
    projection: ProductProjection,
) -> None:
    actor = _manager(projection)
    other = _manager(projection, "other")
    _submitted(projection, _version_job(actor, "chk-queued"))
    _submitted(projection, _version_job(actor, "chk-running", created_at=_NOW + timedelta(seconds=1)))
    _claimed(projection, "chk-running")
    _submitted(projection, _version_job(actor, "chk-done", created_at=_NOW + timedelta(seconds=2)))
    claimed_and_done = projection.claim_destination_check(
        "chk-done", worker_id=_WORKER, flow_run_id="flow-done", proof=SecretStr("done-proof"), claimed_at=_NOW
    )
    assert claimed_and_done
    assert projection.finish_destination_check(
        "chk-done",
        worker_id=_WORKER,
        flow_run_id="flow-done",
        proof=SecretStr("done-proof"),
        result={"findings": []},
        ended_at=_NOW,
    )
    _submitted(projection, _version_job(actor, "chk-other-version", registry_version=2))
    _submitted(projection, _version_job(other, "chk-other-person"))

    _submitted(projection, _version_job(actor, "chk-latest", created_at=_NOW + timedelta(seconds=3)))

    assert _state(projection, "chk-queued") == ("failed", "replaced")
    assert _state(projection, "chk-running") == ("failed", "replaced")
    assert _state(projection, "chk-done") == ("done", None)
    assert _state(projection, "chk-other-version") == ("queued", None)
    assert _state(projection, "chk-other-person") == ("queued", None)
    assert _state(projection, "chk-latest") == ("queued", None)
    # The replaced running job receives no credential, cannot finish, and a queued one cannot be claimed.
    assert (
        projection.authorize_destination_check_release(
            "chk-running", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, now=_NOW
        )
        is None
    )
    assert not projection.finish_destination_check(
        "chk-running", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, result={"findings": []}, ended_at=_NOW
    )
    assert not projection.claim_destination_check(
        "chk-queued", worker_id=_WORKER, flow_run_id="flow-late", proof=SecretStr("late"), claimed_at=_NOW
    )


def test_a_new_check_of_a_configuration_replaces_the_earlier_check_of_the_same_configuration(
    projection: ProductProjection,
) -> None:
    actor = _manager(projection)
    _submitted(projection, _job(actor, "chk-first", checksum="a" * 64))
    _submitted(projection, _job(actor, "chk-other", checksum="b" * 64))

    _submitted(projection, _job(actor, "chk-second", checksum="a" * 64, created_at=_NOW + timedelta(seconds=1)))

    first = projection.read_destination_check("chk-first")
    other = projection.read_destination_check("chk-other")
    assert first is not None
    assert other is not None
    assert (first.state, first.failure, first.sync_configuration) == ("failed", "replaced", None)
    assert other.state == "queued"


def test_writing_a_check_replaces_nothing_before_its_submission(projection: ProductProjection) -> None:
    """The Sync API replaces the earlier check only after the flow run of the new one is submitted."""
    actor = _manager(projection)
    _submitted(projection, _version_job(actor, "chk-first"))

    second = _version_job(actor, "chk-second", created_at=_NOW + timedelta(seconds=1))
    projection.create_destination_check(second, now=second.created_at)

    assert _state(projection, "chk-first") == ("queued", None)


def test_a_version_check_does_not_replace_a_configuration_check_with_the_same_checksum(
    projection: ProductProjection,
) -> None:
    actor = _manager(projection)
    _submitted(projection, _job(actor, "chk-configuration", checksum="a" * 64))

    replaced = _submitted(
        projection,
        replace(
            _version_job(actor, "chk-version", created_at=_NOW + timedelta(seconds=1)), configuration_checksum="a" * 64
        ),
    )

    assert replaced == 0
    assert _state(projection, "chk-configuration") == ("queued", None)


def test_an_earlier_check_does_not_replace_a_later_one(projection: ProductProjection) -> None:
    """Two checks submitted at the same time: the replacement of the earlier one, run last, ends nothing."""
    actor = _manager(projection)
    earlier = _version_job(actor, "chk-earlier")
    later = _version_job(actor, "chk-later", created_at=_NOW + timedelta(seconds=1))
    projection.create_destination_check(earlier, now=_NOW)
    projection.create_destination_check(later, now=_NOW)

    assert projection.replace_earlier_destination_checks(later, now=_NOW) == 1
    assert projection.replace_earlier_destination_checks(earlier, now=_NOW) == 0
    assert _state(projection, "chk-earlier") == ("failed", "replaced")
    assert _state(projection, "chk-later") == ("queued", None)


@pytest.mark.parametrize("ending", ["done", "failed"])
def test_a_check_that_a_fast_worker_ended_still_replaces_the_earlier_check(
    projection: ProductProjection, ending: str
) -> None:
    """A worker can finish the new check before the Sync API runs the replacement; the earlier check still ends."""
    actor = _manager(projection)
    _submitted(projection, _version_job(actor, "chk-first"))
    later = _version_job(actor, "chk-later", created_at=_NOW + timedelta(seconds=1))
    projection.create_destination_check(later, now=_NOW)
    _claimed(projection, "chk-later")
    result = {"findings": [], "destination_read": "read"} if ending == "done" else None
    assert projection.finish_destination_check(
        "chk-later",
        worker_id=_WORKER,
        flow_run_id=_FLOW_RUN,
        proof=_PROOF,
        result=result,
        failure=None if ending == "done" else "credential_unavailable",
        ended_at=_NOW,
    )

    assert projection.replace_earlier_destination_checks(later, now=_NOW) == 1
    assert _state(projection, "chk-first") == ("failed", "replaced")
    assert _state(projection, "chk-later")[0] == ending


def test_a_check_that_ended_replaces_nothing(projection: ProductProjection) -> None:
    actor = _manager(projection)
    _submitted(projection, _version_job(actor, "chk-first"))
    later = _version_job(actor, "chk-later", created_at=_NOW + timedelta(seconds=1))
    projection.create_destination_check(later, now=_NOW)
    assert projection.fail_destination_check(
        "chk-later", from_state="queued", failure="orchestration_unavailable", ended_at=_NOW
    )

    assert projection.replace_earlier_destination_checks(later, now=_NOW) == 0
    assert _state(projection, "chk-first") == ("queued", None)


def test_a_running_check_whose_claim_ended_before_the_retention_is_removed(projection: ProductProjection) -> None:
    """A worker that stopped during a check records no end; its row is removed like an ended one."""
    actor = _manager(projection)
    long_ago = _NOW - timedelta(seconds=CHECK_RETENTION_SECONDS + CHECK_CLAIM_SECONDS + 60)
    projection.create_destination_check(_job(actor, "chk-abandoned", created_at=long_ago), now=long_ago)
    assert projection.claim_destination_check(
        "chk-abandoned", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, claimed_at=long_ago
    )
    recent = _NOW - timedelta(seconds=60)
    projection.create_destination_check(_job(actor, "chk-running", created_at=recent), now=recent)
    assert projection.claim_destination_check(
        "chk-running", worker_id=_WORKER, flow_run_id="flow-running", proof=SecretStr("running"), claimed_at=recent
    )

    projection.create_destination_check(_job(actor, "chk-new"), now=_NOW)

    assert projection.read_destination_check("chk-abandoned") is None
    assert _state(projection, "chk-running") == ("running", None)


def test_a_claim_that_expired_records_no_end(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor), now=_NOW)
    _claimed(projection)

    assert not projection.finish_destination_check(
        "chk-1",
        worker_id=_WORKER,
        flow_run_id=_FLOW_RUN,
        proof=_PROOF,
        result={"findings": []},
        ended_at=_NOW + timedelta(seconds=CHECK_CLAIM_SECONDS),
    )
    assert _state(projection, "chk-1") == ("running", None)


# --- the limit of one account ----------------------------------------------------------------

_CLAIM_TIME = timedelta(seconds=CHECK_CLAIM_SECONDS)
_SECOND = timedelta(seconds=1)


def _fill(projection: ProductProjection, actor: str, *, count: int = CHECK_ACCOUNT_LIMIT) -> None:
    """Queue ``count`` checks of ``actor``, ``chk-1`` first, each of its own sync configuration."""
    for index in range(1, count + 1):
        projection.create_destination_check(_job(actor, f"chk-{index}"), now=_NOW)


def _refused(projection: ProductProjection, actor: str, *, at: datetime = _NOW) -> bool:
    """Return whether the store refuses one more check of ``actor`` at ``at`` and writes nothing."""
    job = _job(actor, "chk-one-more", created_at=at)
    try:
        projection.create_destination_check(job, now=at)
    except DestinationCheckLimitError:
        return projection.read_destination_check("chk-one-more") is None
    return False


def test_one_account_can_have_five_checks_and_the_sixth_is_refused(projection: ProductProjection) -> None:
    actor = _manager(projection)
    _fill(projection, actor, count=4)
    projection.create_destination_check(_job(actor, "chk-5"), now=_NOW)

    assert CHECK_ACCOUNT_LIMIT == 5
    with pytest.raises(DestinationCheckLimitError) as refused:
        projection.create_destination_check(_job(actor, "chk-6"), now=_NOW)

    assert refused.value.limit == 5
    assert projection.read_destination_check("chk-6") is None
    assert [_state(projection, f"chk-{index}") for index in range(1, 6)] == [("queued", None)] * 5


def test_the_checks_of_one_account_do_not_count_for_another(projection: ProductProjection) -> None:
    actor = _manager(projection)
    other = _manager(projection, "other")
    _fill(projection, actor)

    assert _refused(projection, actor)
    assert not _refused(projection, other)


@pytest.mark.parametrize("ending", ["done", "adapter_unavailable", "orchestration_unavailable"])
def test_a_check_that_ended_no_longer_counts(projection: ProductProjection, ending: str) -> None:
    actor = _manager(projection)
    _fill(projection, actor)
    assert _refused(projection, actor)

    if ending == "orchestration_unavailable":
        assert projection.fail_destination_check(
            "chk-1", from_state="queued", failure="orchestration_unavailable", ended_at=_NOW
        )
    else:
        _claimed(projection)
        assert _refused(projection, actor)
        assert projection.finish_destination_check(
            "chk-1",
            worker_id=_WORKER,
            flow_run_id=_FLOW_RUN,
            proof=_PROOF,
            result={"findings": []} if ending == "done" else None,
            failure=None if ending == "done" else "adapter_unavailable",
            ended_at=_NOW,
        )

    assert not _refused(projection, actor)


def test_a_queued_check_counts_for_ten_minutes(projection: ProductProjection) -> None:
    """Without a sync worker, a queued check would otherwise count until its row is removed after seven days."""
    actor = _manager(projection)
    _fill(projection, actor)

    assert timedelta(minutes=10) == _CLAIM_TIME
    assert _refused(projection, actor, at=_NOW + _CLAIM_TIME - _SECOND)
    assert not _refused(projection, actor, at=_NOW + _CLAIM_TIME)


def test_a_running_check_counts_until_its_claim_ends(projection: ProductProjection) -> None:
    """A flow run that stopped without recording an end frees its place when its claim ends, not before."""
    actor = _manager(projection)
    _fill(projection, actor)
    claimed_at = _NOW + timedelta(minutes=9)
    for index in range(1, CHECK_ACCOUNT_LIMIT + 1):
        assert projection.claim_destination_check(
            f"chk-{index}", worker_id=_WORKER, flow_run_id=f"flow-{index}", proof=_PROOF, claimed_at=claimed_at
        )

    assert _refused(projection, actor, at=claimed_at + _CLAIM_TIME - _SECOND)
    assert not _refused(projection, actor, at=claimed_at + _CLAIM_TIME)


def _replaced_at_the_limit(projection: ProductProjection, actor: str, *, claimed: bool) -> None:
    """Bring ``actor`` to the limit with ``chk-replaced``, which ``chk-newer`` replaced before or after its claim."""
    _submitted(projection, _version_job(actor, "chk-replaced"))
    if claimed:
        _claimed(projection, "chk-replaced")
    _submitted(projection, _version_job(actor, "chk-newer", created_at=_NOW + _SECOND))
    assert _state(projection, "chk-replaced") == ("failed", "replaced")
    _fill(projection, actor, count=CHECK_ACCOUNT_LIMIT - 2)


def test_a_check_replaced_before_its_claim_counts_until_its_flow_run_asks_for_it(
    projection: ProductProjection,
) -> None:
    actor = _manager(projection)
    _replaced_at_the_limit(projection, actor, claimed=False)
    assert _refused(projection, actor, at=_NOW + _SECOND)

    # The flow run starts, and the store refuses the claim: the flow run ends without a read.
    assert not projection.claim_destination_check(
        "chk-replaced", worker_id=_WORKER, flow_run_id=_FLOW_RUN, proof=_PROOF, claimed_at=_NOW + _SECOND
    )

    job = projection.read_destination_check("chk-replaced")
    assert job is not None
    assert (job.state, job.failure, job.claimed_at, job.flow_run_id) == ("failed", "replaced", None, None)
    assert not _refused(projection, actor, at=_NOW + _SECOND)


def test_a_check_replaced_during_its_read_counts_until_its_flow_run_records_the_end(
    projection: ProductProjection,
) -> None:
    actor = _manager(projection)
    _replaced_at_the_limit(projection, actor, claimed=True)
    assert _refused(projection, actor, at=_NOW + _SECOND)

    assert not projection.finish_destination_check(
        "chk-replaced",
        worker_id=_WORKER,
        flow_run_id=_FLOW_RUN,
        proof=_PROOF,
        result={"findings": []},
        ended_at=_NOW + _SECOND,
    )

    job = projection.read_destination_check("chk-replaced")
    assert job is not None
    assert (job.state, job.failure, job.result) == ("failed", "replaced", None)
    assert not _refused(projection, actor, at=_NOW + _SECOND)


@pytest.mark.parametrize("claimed", [False, True], ids=["never-claimed", "claimed"])
def test_a_replaced_check_whose_flow_run_records_no_end_counts_for_ten_minutes(
    projection: ProductProjection, *, claimed: bool
) -> None:
    actor = _manager(projection)
    other_checks_end = _NOW + _CLAIM_TIME
    _submitted(projection, _version_job(actor, "chk-replaced"))
    if claimed:
        _claimed(projection, "chk-replaced")
    _submitted(projection, _version_job(actor, "chk-newer", created_at=_NOW + _SECOND))
    for index in range(1, CHECK_ACCOUNT_LIMIT - 1):
        projection.create_destination_check(_job(actor, f"chk-{index}", created_at=_NOW + _SECOND), now=_NOW + _SECOND)

    # Only the replaced check stops counting at this time: each of the others was queued one second later.
    assert _refused(projection, actor, at=other_checks_end - _SECOND)
    assert not _refused(projection, actor, at=other_checks_end)


@pytest.mark.parametrize(
    "identity",
    [
        {"worker_id": "7f0b4f4e-2d6c-4a43-9a4c-1f5b8f0b1c11"},
        {"flow_run_id": "another-flow-run"},
        {"proof": SecretStr("another-proof")},
    ],
    ids=["another-worker", "another-flow-run", "another-proof"],
)
def test_the_end_of_another_claim_leaves_a_replaced_check_as_it_is(
    projection: ProductProjection, identity: dict[str, Any]
) -> None:
    actor = _manager(projection)
    _replaced_at_the_limit(projection, actor, claimed=True)
    before = projection.read_destination_check("chk-replaced")
    claim: dict[str, Any] = {"worker_id": _WORKER, "flow_run_id": _FLOW_RUN, "proof": _PROOF, **identity}

    assert not projection.finish_destination_check(
        "chk-replaced", **claim, result={"findings": []}, ended_at=_NOW + _SECOND
    )
    # A second flow run that asks for a check that another one claimed stops no count either.
    assert not projection.claim_destination_check("chk-replaced", **claim, claimed_at=_NOW + _SECOND)

    assert projection.read_destination_check("chk-replaced") == before
    assert _refused(projection, actor, at=_NOW + _SECOND)


def test_a_refused_claim_or_end_changes_no_check_that_was_not_replaced(projection: ProductProjection) -> None:
    actor = _manager(projection)
    projection.create_destination_check(_job(actor, "chk-running"), now=_NOW)
    _claimed(projection, "chk-running")
    projection.create_destination_check(_job(actor, "chk-failed"), now=_NOW)
    assert projection.fail_destination_check(
        "chk-failed", from_state="queued", failure="orchestration_unavailable", ended_at=_NOW
    )
    before = [projection.read_destination_check(check_id) for check_id in ("chk-running", "chk-failed")]

    for check_id in ("chk-running", "chk-failed"):
        assert not projection.claim_destination_check(
            check_id, worker_id=_WORKER, flow_run_id="flow-late", proof=SecretStr("late"), claimed_at=_NOW
        )
        assert not projection.finish_destination_check(
            check_id, worker_id=_WORKER, flow_run_id="flow-late", proof=SecretStr("late"), result={}, ended_at=_NOW
        )

    assert [projection.read_destination_check(check_id) for check_id in ("chk-running", "chk-failed")] == before


def test_a_repeated_check_of_the_same_version_is_refused_at_the_limit(projection: ProductProjection) -> None:
    """A repeated check replaces the earlier one, but the flow run of the earlier one still starts."""
    actor = _manager(projection)
    for index in range(1, CHECK_ACCOUNT_LIMIT + 1):
        _submitted(projection, _version_job(actor, f"chk-{index}", created_at=_NOW + index * _SECOND))

    with pytest.raises(DestinationCheckLimitError):
        _submitted(projection, _version_job(actor, "chk-again", created_at=_NOW + timedelta(minutes=1)))

    states = [_state(projection, f"chk-{index}") for index in range(1, CHECK_ACCOUNT_LIMIT + 1)]
    assert states == [("failed", "replaced")] * (CHECK_ACCOUNT_LIMIT - 1) + [("queued", None)]


class _HeldAfterTheCount:
    """A cursor that calls ``hold`` when it has read the count of the checks, before the transaction goes on."""

    def __init__(self, cursor: Any, hold: Callable[[], None]) -> None:  # noqa: ANN401 - a cursor of either driver.
        self._cursor = cursor
        self._hold = hold
        self._counts = False

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - the attribute of the driver's cursor.
        return getattr(self._cursor, name)

    def execute(self, operation: str, parameters: Sequence[Any] = ()) -> _HeldAfterTheCount:
        self._cursor.execute(operation, parameters)
        self._counts = operation.startswith("SELECT COUNT(*) FROM destination_check_jobs")
        return self

    def fetchone(self) -> Sequence[Any] | None:
        row = self._cursor.fetchone()
        if self._counts:
            self._hold()
        return row


class _HeldConnection:
    """A connection of the store whose cursors are :class:`_HeldAfterTheCount`."""

    def __init__(self, connection: Any, hold: Callable[[], None]) -> None:  # noqa: ANN401 - of either driver.
        self._connection = connection
        self._hold = hold

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - the attribute of the driver's connection.
        return getattr(self._connection, name)

    def cursor(self) -> _HeldAfterTheCount:
        return _HeldAfterTheCount(self._connection.cursor(), self._hold)


def test_checks_written_at_the_same_moment_cannot_pass_the_limit(
    serialized_projection: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each transaction waits between its count and its insert until all of them have counted, or for one second.

    Without the lock, every transaction counts no check, and then every one writes. With the lock, the second
    transaction cannot count before the first one ends, so the first one waits for the whole second and the
    others do not wait.
    """
    actor = _manager(serialized_projection)
    callers = CHECK_ACCOUNT_LIMIT + 5
    start = threading.Barrier(callers)
    all_counted = threading.Barrier(callers)
    counted: list[int] = []
    outcomes: list[str] = []

    def hold() -> None:
        counted.append(threading.get_ident())
        # The barrier stays broken after the first wait that ends without the others: no later one waits.
        with contextlib.suppress(threading.BrokenBarrierError):
            all_counted.wait(timeout=1)

    records = cast("Any", serialized_projection._records)
    connect = records._connect
    monkeypatch.setattr(records, "_connect", lambda: _HeldConnection(connect(), hold))

    def write(index: int) -> None:
        try:
            start.wait(timeout=10)
            serialized_projection.create_destination_check(_job(actor, f"chk-{index}"), now=_NOW)
        except BaseException as error:  # noqa: BLE001 - reported by the assertion below.
            outcomes.append(type(error).__name__)
        else:
            outcomes.append("written")

    threads = [threading.Thread(target=write, args=(index,)) for index in range(callers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    # Every transaction went through the wait, so the test still recognizes the statement that counts.
    assert len(counted) == callers
    assert sorted(outcomes) == ["DestinationCheckLimitError"] * 5 + ["written"] * CHECK_ACCOUNT_LIMIT
    written = [
        index for index in range(callers) if serialized_projection.read_destination_check(f"chk-{index}") is not None
    ]
    assert len(written) == CHECK_ACCOUNT_LIMIT
