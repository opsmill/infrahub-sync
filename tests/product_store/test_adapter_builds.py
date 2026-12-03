"""The build jobs of adapter sources in the product store (spec 031, T150).

``ProductProjection`` creates a build job ``waiting``, a worker takes it (``building``) and ends it
``built`` or ``failed``; the state never moves back (data-model.md, ``adapter_build_jobs``). A job whose
worker is no longer live ends ``failed`` with ``adapter-build-worker-lost``, and no other worker takes
it (FR-062, FR-074). Each case runs on the profiles of ``test_adapter_versions.py``: SQLite, the
PostgreSQL dialect on SQLite, and a real PostgreSQL server (``integration``).
"""

from __future__ import annotations

import hashlib
import threading
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pytest

from infrahub_sync.product_store import (
    NOT_TAKEN_CAUSE,
    WORKER_LOST_CAUSE,
    AdapterFileKeyError,
    AdapterFileTooLargeError,
    AdapterFileUnavailableError,
    BuildJob,
    BuildJobExistsError,
    BuildJobNotFoundError,
    BuildJobStateError,
    NewBuildJob,
)
from infrahub_sync.product_store.claim_proof import ReleaseClaim, new_claim_proof, verifier
from tests.product_store.sample_adapters import ADMIN, T0
from tests.product_store.test_contract import _PROFILES_WITH_POSTGRESQL, _projection_profile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

_ARCHIVE_SHA256 = "a" * 64
_FILE_SHA256 = "b" * 64
_WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
_OTHER_WORKER = "6d1f6f7e-0000-4000-8000-000000000002"
_GRACE = 30.0


@pytest.fixture(params=_PROFILES_WITH_POSTGRESQL)
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    yield from _projection_profile(request.param, tmp_path, "the build job store's PostgreSQL parameter")


@pytest.fixture
def database_clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    clock = Mock(return_value=T0)
    monkeypatch.setattr("infrahub_sync.product_store.store._RelationalRunStore._build_time", clock)
    return clock


def _archive_job(build_job_id: str = "build-1") -> NewBuildJob:
    return NewBuildJob(
        build_job_id=build_job_id,
        source_kind="archive",
        reason="NetBox adapter fix",
        requested_by=ADMIN,
        archive_sha256=_ARCHIVE_SHA256,
    )


def _source_job(build_job_id: str = "build-2", *, check: bool = False) -> NewBuildJob:
    return NewBuildJob(
        build_job_id=build_job_id,
        source_kind="adapter-source",
        reason="NetBox adapter fix",
        requested_by=ADMIN,
        adapter_source_name="opsmill",
        adapter_source_address="https://github.com/opsmill/infrahub-sync",
        git_reference="adapter-netbox/1.5.0",
        directory="adapters/netbox",
        check=check,
    )


def _building(projection: ProductProjection, new: NewBuildJob | None = None) -> BuildJob:
    job = projection.create_build_job(new or _archive_job(), now=T0)
    return projection.take_build_job(job.build_job_id, worker_identity=_WORKER, now=T0 + timedelta(seconds=1))


def test_only_the_active_build_proof_can_authorize_release(projection: ProductProjection, database_clock: Mock) -> None:
    job = projection.create_build_job(_archive_job(), now=T0)
    proof = new_claim_proof()
    projection.take_build_job(job.build_job_id, worker_identity=_WORKER, now=T0, time_limit_seconds=60, proof=proof)
    claim = ReleaseClaim(job.build_job_id, _WORKER, verifier(proof))

    assert projection.authorize_credential_release(claim)
    database_clock.return_value = T0 + timedelta(seconds=60)
    assert not projection.authorize_credential_release(claim)
    projection.end_build_job(job.build_job_id, worker_identity=_WORKER, state="failed", cause="adapter-build-failed")
    database_clock.return_value = T0
    assert not projection.authorize_credential_release(claim)


@pytest.mark.parametrize("seconds", [60, 61])
def test_install_renewal_cannot_reauthorize_an_expired_build(
    projection: ProductProjection, database_clock: Mock, seconds: int
) -> None:
    job = projection.create_build_job(_archive_job(), now=T0)
    proof = new_claim_proof()
    projection.take_build_job(job.build_job_id, worker_identity=_WORKER, now=T0, time_limit_seconds=60, proof=proof)
    claim = ReleaseClaim(job.build_job_id, _WORKER, verifier(proof))
    expired = T0 + timedelta(seconds=seconds)
    database_clock.return_value = expired
    assert not projection.authorize_credential_release(claim)
    renewed = projection.renew_build_deadline(job.build_job_id, worker_identity=_WORKER, time_limit_seconds=60)
    assert renewed.deadline_at == expired + timedelta(seconds=60)
    assert not projection.authorize_credential_release(claim)


def test_build_claim_and_renewal_use_the_database_clock(projection: ProductProjection) -> None:
    job = projection.create_build_job(_archive_job())
    proof = new_claim_proof()
    claim = ReleaseClaim(job.build_job_id, _WORKER, verifier(proof))
    taken = projection.take_build_job(job.build_job_id, worker_identity=_WORKER, proof=proof, time_limit_seconds=60)

    assert taken.started_at is not None
    assert taken.deadline_at == taken.started_at + timedelta(seconds=60)
    assert projection.authorize_credential_release(claim)
    renewed = projection.renew_build_deadline(job.build_job_id, worker_identity=_WORKER, time_limit_seconds=120)
    assert renewed.deadline_at is not None
    assert renewed.deadline_at >= taken.started_at + timedelta(seconds=120)
    assert projection.authorize_credential_release(claim)


def test_a_new_job_of_a_source_archive_is_waiting(projection: ProductProjection) -> None:
    created = projection.create_build_job(_archive_job(), now=T0)

    assert created == projection.read_build_job("build-1")
    assert (created.state, created.source_kind, created.archive_sha256, created.check) == (
        "waiting",
        "archive",
        _ARCHIVE_SHA256,
        False,
    )
    assert (created.requested_by, created.requested_at, created.reason) == (ADMIN, T0, "NetBox adapter fix")
    assert (created.started_at, created.ended_at, created.worker_identity, created.cause) == (None, None, None, None)


def test_a_new_job_of_an_adapter_source_keeps_the_copies_and_the_check_mark(projection: ProductProjection) -> None:
    created = projection.create_build_job(_source_job(check=True), now=T0)

    assert (
        created.adapter_source_name,
        created.adapter_source_address,
        created.git_reference,
        created.directory,
        created.check,
        created.archive_sha256,
    ) == ("opsmill", "https://github.com/opsmill/infrahub-sync", "adapter-netbox/1.5.0", "adapters/netbox", True, None)


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"source_kind": "archive"}, id="archive-without-checksum"),
        pytest.param({"source_kind": "archive", "archive_sha256": "A" * 64}, id="archive-checksum-not-lower-case"),
        pytest.param(
            {"source_kind": "archive", "archive_sha256": "a" * 64, "adapter_source_name": "opsmill"},
            id="archive-with-adapter-source",
        ),
        pytest.param({"source_kind": "archive", "archive_sha256": "a" * 64, "check": True}, id="check-on-archive"),
        pytest.param(
            {"source_kind": "adapter-source", "adapter_source_name": "opsmill", "git_reference": "v1"},
            id="adapter-source-without-address",
        ),
        pytest.param({"source_kind": "file", "archive_sha256": "a" * 64}, id="unknown-kind"),
    ],
)
def test_a_new_job_that_does_not_describe_one_source_is_refused(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"build job|checksum"):
        NewBuildJob(build_job_id="build-x", reason="r", requested_by=ADMIN, **fields)


def test_a_second_job_with_the_same_identifier_is_refused(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)

    with pytest.raises(BuildJobExistsError):
        projection.create_build_job(_source_job("build-1"), now=T0)
    stored = projection.read_build_job("build-1")
    assert stored is not None
    assert stored.source_kind == "archive"


def test_a_job_that_does_not_exist_is_not_found(projection: ProductProjection) -> None:
    assert projection.read_build_job("missing") is None
    with pytest.raises(BuildJobNotFoundError):
        projection.take_build_job("missing", worker_identity=_WORKER)
    with pytest.raises(BuildJobNotFoundError):
        projection.end_build_job("missing", worker_identity=_WORKER, state="failed", cause="adapter-build-failed")


def test_a_worker_takes_a_waiting_job_and_another_worker_cannot(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    proof = new_claim_proof()
    taken = projection.take_build_job("build-1", worker_identity=_WORKER, now=T0 + timedelta(seconds=1), proof=proof)

    assert (taken.state, taken.worker_identity, taken.started_at) == ("building", _WORKER, T0 + timedelta(seconds=1))
    with pytest.raises(BuildJobStateError) as refused:
        projection.take_build_job("build-1", worker_identity=_OTHER_WORKER)
    assert refused.value.job == taken
    # A retry of the worker that holds the job returns the row and changes nothing.
    assert (
        projection.take_build_job("build-1", worker_identity=_WORKER, now=T0 + timedelta(hours=1), proof=proof) == taken
    )
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_WORKER)


def test_the_worker_records_the_commit_and_the_declaration_it_read(projection: ProductProjection) -> None:
    _building(projection, _source_job())

    recorded = projection.record_build_source("build-2", worker_identity=_WORKER, git_commit="c" * 40)
    recorded = projection.record_build_source(
        "build-2", worker_identity=_WORKER, adapter_name="netbox", adapter_version="1.5.0"
    )

    assert (recorded.git_commit, recorded.adapter_name, recorded.adapter_version) == ("c" * 40, "netbox", "1.5.0")
    with pytest.raises(BuildJobStateError):
        projection.record_build_source("build-2", worker_identity=_OTHER_WORKER, git_commit="d" * 40)
    assert projection.read_build_job("build-2") == recorded


def test_a_built_job_names_the_checksum_and_then_its_install(projection: ProductProjection) -> None:
    _building(projection)

    built = projection.end_build_job(
        "build-1",
        worker_identity=_WORKER,
        state="built",
        sha256_hex=_FILE_SHA256,
        adapter_name="netbox",
        adapter_version="1.5.0",
        now=T0 + timedelta(minutes=2),
    )
    installed = projection.record_build_install("build-1", history_id="history-1")

    assert (built.state, built.sha256, built.cause, built.ended_at) == (
        "built",
        _FILE_SHA256,
        None,
        T0 + timedelta(minutes=2),
    )
    assert (built.adapter_name, built.adapter_version, built.history_id) == ("netbox", "1.5.0", None)
    assert installed.history_id == "history-1"
    with pytest.raises(BuildJobStateError):
        projection.record_build_install("build-1", history_id="history-2")
    assert projection.read_build_job("build-1") == installed


def test_a_check_ends_built_with_no_file(projection: ProductProjection) -> None:
    _building(projection, _source_job(check=True))

    ended = projection.end_build_job("build-2", worker_identity=_WORKER, state="built")

    assert (ended.state, ended.check, ended.sha256) == ("built", True, None)


def test_a_failed_job_names_its_cause(projection: ProductProjection) -> None:
    _building(projection)

    failed = projection.end_build_job(
        "build-1", worker_identity=_WORKER, state="failed", cause="adapter-library-no-wheel"
    )

    assert (failed.state, failed.cause, failed.sha256) == ("failed", "adapter-library-no-wheel", None)
    with pytest.raises(BuildJobStateError):
        projection.record_build_install("build-1", history_id="history-1")


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"state": "failed"}, id="failed-without-cause"),
        pytest.param(
            {"state": "failed", "cause": "adapter-build-failed", "sha256_hex": _FILE_SHA256}, id="failed-file"
        ),
        pytest.param({"state": "built", "cause": "adapter-build-failed", "sha256_hex": _FILE_SHA256}, id="built-cause"),
        pytest.param({"state": "built"}, id="built-without-checksum"),
        pytest.param({"state": "built", "sha256_hex": "x" * 64}, id="built-checksum-not-hexadecimal"),
        pytest.param({"state": "waiting"}, id="back-to-waiting"),
    ],
)
def test_an_end_that_does_not_agree_with_its_state_is_refused(
    projection: ProductProjection, fields: dict[str, Any]
) -> None:
    taken = _building(projection)

    with pytest.raises(ValueError, match=r"build job|built job|checksum"):
        projection.end_build_job("build-1", worker_identity=_WORKER, **fields)
    assert projection.read_build_job("build-1") == taken


def test_an_ended_job_never_moves_again(projection: ProductProjection) -> None:
    _building(projection)
    ended = projection.end_build_job("build-1", worker_identity=_WORKER, state="built", sha256_hex=_FILE_SHA256)

    with pytest.raises(BuildJobStateError):
        projection.end_build_job("build-1", worker_identity=_WORKER, state="failed", cause="adapter-build-failed")
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_WORKER)
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_OTHER_WORKER)
    assert projection.read_build_job("build-1") == ended


def test_only_the_worker_that_took_the_job_ends_it(projection: ProductProjection) -> None:
    taken = _building(projection)

    with pytest.raises(BuildJobStateError):
        projection.end_build_job("build-1", worker_identity=_OTHER_WORKER, state="built", sha256_hex=_FILE_SHA256)
    assert projection.read_build_job("build-1") == taken


def test_a_waiting_job_cannot_end(projection: ProductProjection) -> None:
    created = projection.create_build_job(_archive_job(), now=T0)

    with pytest.raises(BuildJobStateError):
        projection.end_build_job("build-1", worker_identity=_WORKER, state="failed", cause="adapter-build-failed")
    assert projection.read_build_job("build-1") == created


# --- The lost worker (FR-074) ----------------------------------------------------------------------


def test_a_job_whose_worker_is_not_live_ends_failed_and_is_never_taken_again(projection: ProductProjection) -> None:
    _building(projection)
    now = T0 + timedelta(minutes=5)

    ended = projection.end_lost_build_jobs(live_workers={_OTHER_WORKER}, grace_seconds=_GRACE, now=now)

    assert [(job.build_job_id, job.state, job.cause, job.ended_at) for job in ended] == [
        ("build-1", "failed", WORKER_LOST_CAUSE, now)
    ]
    assert projection.read_build_job("build-1") == ended[0]
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_OTHER_WORKER)
    # The worker comes back and reports its end: the job stays as the liveness check ended it.
    with pytest.raises(BuildJobStateError):
        projection.end_build_job("build-1", worker_identity=_WORKER, state="built", sha256_hex=_FILE_SHA256)
    assert projection.read_build_job("build-1") == ended[0]


@pytest.mark.parametrize(
    ("live_workers", "seconds_after_take"),
    [
        pytest.param({_WORKER}, 300, id="worker-live"),
        pytest.param(None, 300, id="pool-without-worker-detail"),
        pytest.param(set(), _GRACE - 1, id="within-grace-period"),
    ],
)
def test_a_job_is_not_ended_as_lost(
    projection: ProductProjection, live_workers: set[str] | None, seconds_after_take: float
) -> None:
    taken = _building(projection)
    now = (taken.started_at or T0) + timedelta(seconds=seconds_after_take)

    assert projection.end_lost_build_jobs(live_workers=live_workers, grace_seconds=_GRACE, now=now) == ()
    assert projection.read_build_job("build-1") == taken


def test_only_building_jobs_end_as_lost(projection: ProductProjection) -> None:
    waiting = projection.create_build_job(_archive_job("build-a"), now=T0)
    _building(projection, _archive_job("build-b"))
    built = projection.end_build_job("build-b", worker_identity=_WORKER, state="built", sha256_hex=_FILE_SHA256)
    _building(projection, _archive_job("build-c"))

    ended = projection.end_lost_build_jobs(live_workers=(), grace_seconds=_GRACE, now=T0 + timedelta(hours=1))

    assert [job.build_job_id for job in ended] == ["build-c"]
    assert projection.read_build_job("build-a") == waiting
    assert projection.read_build_job("build-b") == built


# --- Two changes at the same moment ---------------------------------------------------------------


def _at_once(actions: dict[str, Callable[[], object]]) -> dict[str, object]:
    """Run the actions at the same moment, each in a thread, and return the result or the refusal of each."""
    barrier = threading.Barrier(len(actions))
    results: dict[str, object] = {}

    def act(name: str) -> None:
        barrier.wait(timeout=30)
        try:
            results[name] = actions[name]()
        except BuildJobStateError as error:
            results[name] = error

    threads = [threading.Thread(target=act, args=(name,)) for name in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert set(results) == set(actions)
    return results


def test_two_workers_that_take_one_job_at_the_same_moment_one_takes_it(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)

    results = _at_once(
        {
            worker: (lambda worker=worker: projection.take_build_job("build-1", worker_identity=worker))
            for worker in (_WORKER, _OTHER_WORKER)
        }
    )

    taken = [result for result in results.values() if isinstance(result, BuildJob)]
    refused = [result for result in results.values() if isinstance(result, BuildJobStateError)]
    assert (len(taken), len(refused)) == (1, 1)
    assert refused[0].job == taken[0] == projection.read_build_job("build-1")


def test_an_end_and_a_lost_verdict_at_the_same_moment_one_wins(projection: ProductProjection) -> None:
    _building(projection)
    now = T0 + timedelta(minutes=5)

    results = _at_once(
        {
            "end": lambda: projection.end_build_job(
                "build-1", worker_identity=_WORKER, state="built", sha256_hex=_FILE_SHA256, now=now
            ),
            "lost": lambda: projection.end_lost_build_jobs(live_workers=(), grace_seconds=_GRACE, now=now),
        }
    )

    stored = projection.read_build_job("build-1")
    assert stored is not None
    if isinstance(results["end"], BuildJob):
        assert results["lost"] == ()
        assert (stored.state, stored.sha256) == ("built", _FILE_SHA256)
    else:
        assert isinstance(results["end"], BuildJobStateError)
        assert results["lost"] == (stored,)
        assert (stored.state, stored.cause) == ("failed", WORKER_LOST_CAUSE)


# --- The backstops, the install result and the message (spec 031, T155) ------------------------------


def test_a_new_job_keeps_the_name_and_the_version_of_the_declaration(projection: ProductProjection) -> None:
    new = NewBuildJob(
        build_job_id="build-1",
        source_kind="archive",
        reason="NetBox adapter fix",
        requested_by=ADMIN,
        archive_sha256=_ARCHIVE_SHA256,
        adapter_name="netbox",
        adapter_version="1.5.0",
    )

    created = projection.create_build_job(new, now=T0)

    assert (created.adapter_name, created.adapter_version, created.state) == ("netbox", "1.5.0", "waiting")


def test_one_waiting_job_ends_not_taken_and_a_taken_job_does_not(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    _building(projection, _archive_job("build-2"))

    ended = projection.end_waiting_build_job("build-1", now=T0 + timedelta(seconds=2))
    with pytest.raises(BuildJobStateError) as taken:
        projection.end_waiting_build_job("build-2", now=T0 + timedelta(seconds=2))
    with pytest.raises(BuildJobNotFoundError):
        projection.end_waiting_build_job("no-such-job")

    assert (ended.state, ended.cause, ended.ended_at, ended.worker_identity) == (
        "failed",
        NOT_TAKEN_CAUSE,
        T0 + timedelta(seconds=2),
        None,
    )
    assert taken.value.job.state == "building"
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_WORKER)


def test_a_take_records_the_deadline_of_the_time_limit(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)

    taken = projection.take_build_job("build-1", worker_identity=_WORKER, time_limit_seconds=600, now=T0)

    assert taken.deadline_at == T0 + timedelta(seconds=600)


def test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost(
    projection: ProductProjection, database_clock: Mock
) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    proof = new_claim_proof()
    projection.take_build_job("build-1", worker_identity=_WORKER, time_limit_seconds=600, now=T0, proof=proof)
    install_starts = T0 + timedelta(seconds=590)
    database_clock.return_value = install_starts

    renewed = projection.renew_build_deadline("build-1", worker_identity=_WORKER, time_limit_seconds=600)

    assert (renewed.state, renewed.deadline_at) == ("building", install_starts + timedelta(seconds=600))
    claim = ReleaseClaim("build-1", _WORKER, verifier(proof))
    database_clock.return_value = T0 + timedelta(seconds=700)
    assert projection.authorize_credential_release(claim)
    # Past the deadline of the build and its grace period, but within the deadline of the install.
    assert (
        projection.end_lost_build_jobs(live_workers=None, grace_seconds=_GRACE, now=T0 + timedelta(seconds=700)) == ()
    )
    ended = projection.end_lost_build_jobs(
        live_workers=None, grace_seconds=_GRACE, now=install_starts + timedelta(seconds=600 + _GRACE)
    )
    assert [(job.state, job.cause) for job in ended] == [("failed", WORKER_LOST_CAUSE)]


def test_only_the_worker_of_a_building_job_renews_its_deadline(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    projection.create_build_job(_archive_job("build-2"), now=T0)
    taken = projection.take_build_job("build-1", worker_identity=_WORKER, time_limit_seconds=600, now=T0)

    with pytest.raises(BuildJobStateError) as other:
        projection.renew_build_deadline("build-1", worker_identity=_OTHER_WORKER, time_limit_seconds=600)
    with pytest.raises(BuildJobStateError) as waiting:
        projection.renew_build_deadline("build-2", worker_identity=_WORKER, time_limit_seconds=600)
    projection.end_lost_build_jobs(live_workers=(), grace_seconds=0, now=T0 + timedelta(seconds=1))
    with pytest.raises(BuildJobStateError) as lost:
        projection.renew_build_deadline("build-1", worker_identity=_WORKER, time_limit_seconds=600)
    with pytest.raises(BuildJobNotFoundError):
        projection.renew_build_deadline("no-such-job", worker_identity=_WORKER, time_limit_seconds=600)

    assert other.value.job.deadline_at == taken.deadline_at
    assert (waiting.value.job.state, waiting.value.job.deadline_at) == ("waiting", None)
    assert (lost.value.job.state, lost.value.job.cause) == ("failed", WORKER_LOST_CAUSE)


@pytest.mark.parametrize("live_workers", [None, (_WORKER,)])
def test_a_job_past_its_deadline_ends_as_lost_whatever_the_pool_reports(
    projection: ProductProjection, live_workers: tuple[str, ...] | None
) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    projection.take_build_job("build-1", worker_identity=_WORKER, time_limit_seconds=600, now=T0)

    before = projection.end_lost_build_jobs(
        live_workers=live_workers, grace_seconds=_GRACE, now=T0 + timedelta(seconds=600 + _GRACE - 1)
    )
    ended = projection.end_lost_build_jobs(
        live_workers=live_workers, grace_seconds=_GRACE, now=T0 + timedelta(seconds=600 + _GRACE)
    )

    assert before == ()
    assert [(job.state, job.cause) for job in ended] == [("failed", WORKER_LOST_CAUSE)]


def test_a_waiting_job_that_no_worker_takes_ends_failed_with_no_worker(projection: ProductProjection) -> None:
    projection.create_build_job(_archive_job(), now=T0)
    projection.create_build_job(_archive_job("build-later"), now=T0 + timedelta(seconds=100))

    ended = projection.end_waiting_build_jobs(limit_seconds=1800, now=T0 + timedelta(seconds=1800))

    assert [job.build_job_id for job in ended] == ["build-1"]
    (job,) = ended
    assert (job.state, job.cause, job.started_at, job.worker_identity) == ("failed", NOT_TAKEN_CAUSE, None, None)
    assert job.ended_at == T0 + timedelta(seconds=1800)
    assert job.message is not None
    assert "No worker took" in job.message
    later = projection.read_build_job("build-later")
    assert later is not None
    assert later.state == "waiting"
    with pytest.raises(BuildJobStateError):
        projection.take_build_job("build-1", worker_identity=_WORKER, now=T0 + timedelta(seconds=1801))


def test_a_built_job_records_the_history_entry_of_its_install(projection: ProductProjection) -> None:
    _building(projection)

    answer = {"status": 201, "body": {"history_id": "history-1", "check": False}}

    built = projection.end_build_job(
        "build-1",
        worker_identity=_WORKER,
        state="built",
        sha256_hex=_FILE_SHA256,
        history_id="history-1",
        install_result=answer,
    )

    assert (built.history_id, built.install_result, built.message) == ("history-1", answer, None)


def test_a_built_job_records_the_refusal_of_its_install(projection: ProductProjection) -> None:
    _building(projection)
    finding = {"code": "adapter-library-version", "message": "the carried library x requires y>=2"}
    refusal = {"status": 422, "body": {**finding, "details": {"findings": [finding]}}}

    built = projection.end_build_job(
        "build-1", worker_identity=_WORKER, state="built", sha256_hex=_FILE_SHA256, install_result=refusal
    )

    assert built.install_result == refusal
    assert built.history_id is None
    assert projection.read_build_job("build-1") == built


def test_a_failed_job_names_the_library_or_the_address_in_its_message(projection: ProductProjection) -> None:
    _building(projection)
    _building(projection, _archive_job("build-index"))

    library = projection.end_build_job(
        "build-1",
        worker_identity=_WORKER,
        state="failed",
        cause="adapter-library-hash-mismatch",
        cause_library="pynetbox",
        cause_library_version="7.4.1",
    )
    index = projection.end_build_job(
        "build-index",
        worker_identity=_WORKER,
        state="failed",
        cause="adapter-package-index-unavailable",
        cause_address="https://mirror.example/simple/",
    )

    assert library.message is not None
    assert "pynetbox 7.4.1" in library.message
    assert index.message is not None
    assert "https://mirror.example/simple/" in index.message


@pytest.mark.parametrize(
    "fields",
    [
        {"state": "built", "sha256_hex": _FILE_SHA256, "history_id": "h"},
        {"state": "built", "sha256_hex": _FILE_SHA256, "cause_library": "pynetbox"},
        {"state": "failed", "cause": "adapter-build-failed", "history_id": "h"},
    ],
)
def test_an_install_result_that_does_not_agree_with_the_state_is_refused(
    projection: ProductProjection, fields: dict[str, Any]
) -> None:
    _building(projection)

    with pytest.raises(ValueError, match=r"(built|failed) (build )?job"):
        projection.end_build_job("build-1", worker_identity=_WORKER, **fields)


def test_a_source_archive_is_stored_under_its_checksum_and_read_back(projection: ProductProjection) -> None:
    data = b"PK\x05\x06" + b"\x00" * 18

    checksum = projection.put_source_archive(data)

    assert checksum == hashlib.sha256(data).hexdigest()
    assert projection.put_source_archive(data) == checksum
    assert projection.read_source_archive(checksum, limit=len(data)) == data
    with pytest.raises(AdapterFileTooLargeError):
        projection.read_source_archive(checksum, limit=len(data) - 1)
    with pytest.raises(AdapterFileUnavailableError):
        projection.read_source_archive("d" * 64, limit=1024)
    with pytest.raises(AdapterFileKeyError):
        projection.read_source_archive("not-a-checksum", limit=1024)
