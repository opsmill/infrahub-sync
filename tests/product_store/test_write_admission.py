"""Pre-submission admission: one run admits one write, and one receipt owns its append.

The rules under test are store rules, not service rules: whichever request wins the
run's write reservation is decided inside one store transaction, before either
competitor can submit anything to Prefect. The loser is told so durably, by a stored
refusal on its own receipt, so replaying its idempotency key replays the refusal
instead of racing again.

SQLite covers the transaction shape. The same cases run against a real PostgreSQL
server when ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` names one, because row-level
serialization between two competing reservations is a provider fact and SQLite's
single-writer lock cannot stand in for it.

The PostgreSQL parameter confines itself to a generated schema it creates and drops, so
pointing ``PRODUCT_STORE_TEST_POSTGRESQL_DSN`` at the wrong database cannot destroy that
database's records. See ``tests/product_store/postgresql_isolation``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from infrahub_sync.product_store import (
    ExecutionFinishWriteback,
    ExecutionMergeWriteback,
    MutationReceipt,
    PrefectExecutionLink,
    ProductProjection,
    ProductRun,
)
from infrahub_sync.product_store.models import RunApproval
from infrahub_sync.product_store.store import FileArtifactStore, HolderState, PostgreSQLRunStore, SQLiteRunStore
from tests.helpers.write_account import write_account
from tests.product_store.postgresql_isolation import postgresql_schema_fixture

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# Run IDs and receipt identities stay namespaced to one test session, so a case reads
# only the rows it wrote even when several sessions share one server.
_SESSION = uuid4().hex[:10]
_CONFLICT_CODE = "run-execution-conflict"
_WORKER_ID = "5f2d3a0e-2f2c-4a55-9d3f-9a2a1c6f4b71"
_STARTED_AT = datetime(2026, 9, 3, 9, tzinfo=timezone.utc)


_postgresql_schema = postgresql_schema_fixture("the admission contract's PostgreSQL parameter")


@pytest.fixture(params=("sqlite", pytest.param("postgresql", marks=pytest.mark.integration)))
def projection(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ProductProjection]:
    """One product projection per provider profile, isolated per test."""
    artifacts = FileArtifactStore(tmp_path / "objects")
    if request.param == "sqlite":
        yield ProductProjection(SQLiteRunStore(tmp_path / "records.sqlite3"), artifacts)
        return
    schema = request.getfixturevalue("_postgresql_schema")
    # pylint: disable-next=import-outside-toplevel
    import psycopg  # ty: ignore[unresolved-import] - TODO: optional service dependency

    from infrahub_sync.service.storage import PsycopgConnectionFactory

    def connect() -> Any:  # noqa: ANN401 - the store's own DB-API connection protocol.
        return PsycopgConnectionFactory(psycopg.connect)(schema.dsn)

    yield ProductProjection(PostgreSQLRunStore(connect), artifacts)


def _rid(name: str) -> str:
    """Namespace one run ID to this test session."""
    return f"{name}-{_SESSION}"


def _run(run_id: str, *, operation: str = "plan") -> ProductRun:
    return ProductRun(
        run_id=run_id,
        operation=operation,  # ty: ignore[invalid-argument-type] - the literal is one of Operation.
        configuration_reference="config-001@1",
        config_id="config-001",
        registry_version=1,
        package_checksum="a" * 64,
        actor="operator@example.com",
        started_at=_STARTED_AT,
        phase="accepted",
    )


def _receipt(
    projection: ProductProjection, receipt_id: str, *, run_id: str, operation: str, client_key: str | None = None
) -> MutationReceipt:
    key = client_key if client_key is not None else receipt_id
    return MutationReceipt(
        receipt_id=f"{receipt_id}.{run_id}",
        actor=write_account(projection),
        key_digest=sha256(f"{key}:{run_id}".encode()).hexdigest(),
        operation=operation,
        target_run_id=run_id,
        request_fingerprint=sha256(f"{operation}:{run_id}".encode()).hexdigest(),
        reason="admission contract",
        resource_id=run_id,
        run_id=run_id,
        prefect_key=sha256(f"prefect:{receipt_id}:{run_id}".encode()).hexdigest(),
        created_at=_STARTED_AT,
        updated_at=_STARTED_AT,
    )


def _link(flow_run_id: str, *, purpose: str) -> PrefectExecutionLink:
    # Submitted now, not at the module's fixed instant: an execution older than the
    # admission TTL is no longer claimable, and these cases are about claimed work.
    return PrefectExecutionLink(
        flow_run_id=flow_run_id,
        purpose=purpose,
        attempt=1,
        submitted_at=datetime.now(timezone.utc),
    )


def _refusal_code(receipt: MutationReceipt) -> str | None:
    """Return the stored refusal's error code, or None when the receipt is not a refusal."""
    body = receipt.response_body
    if body is None:
        return None
    error = body.get("error")
    return error.get("code") if isinstance(error, dict) else None


def _admit_write(projection: ProductProjection, run_id: str, receipt_id: str, *, operation: str) -> MutationReceipt:
    """Reserve one write admission on an existing run and return the stored receipt."""
    reserved, _created = projection.reserve_mutation(
        _receipt(projection, receipt_id, run_id=run_id, operation=operation),
        admit_write=True,
    )
    return reserved


def _reserve_read(projection: ProductProjection, run_id: str, receipt_id: str, *, operation: str) -> MutationReceipt:
    reserved, _created = projection.reserve_mutation(
        _receipt(projection, receipt_id, run_id=run_id, operation=operation)
    )
    return reserved


def test_exactly_one_of_two_concurrent_applies_wins_the_run_write_reservation(
    projection: ProductProjection,
) -> None:
    """Two applies that start together decide at the store, before either submits.

    The barrier is what discriminates: both callers are inside ``reserve_mutation``
    before either can commit, so a reservation that read the run's records without
    serializing on its authoritative row would let both win and both submit.
    """
    projection.create_run(_run(_rid("race-apply-apply")))
    barrier = Barrier(2)

    def reserve(receipt_id: str) -> MutationReceipt:
        barrier.wait(timeout=30)
        reserved, _created = projection.reserve_mutation(
            _receipt(projection, receipt_id, run_id=_rid("race-apply-apply"), operation="apply"),
            admit_write=True,
        )
        return reserved

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [future.result() for future in [pool.submit(reserve, "m-race-a"), pool.submit(reserve, "m-race-b")]]

    winners = [receipt for receipt in results if receipt.state == "reserved"]
    losers = [receipt for receipt in results if receipt.state == "accepted"]
    assert len(winners) == 1
    assert len(losers) == 1
    assert losers[0].response_status == 409
    assert _refusal_code(losers[0]) == _CONFLICT_CODE
    assert losers[0].flow_run_id is None


def test_an_apply_loses_to_an_unresolved_verify_receipt(projection: ProductProjection) -> None:
    """A verify already reserved and not yet answered blocks the write reservation.

    The verify receipt carries no execution yet, so a rule that only looked for a
    non-terminal execution would admit the write and race the verify's submission.
    """
    projection.create_run(_run(_rid("apply-versus-verify")))
    _reserve_read(projection, _rid("apply-versus-verify"), "m-verify", operation="verify")

    refused = _admit_write(projection, _rid("apply-versus-verify"), "m-apply", operation="apply")

    assert refused.state == "accepted"
    assert refused.response_status == 409
    assert _refusal_code(refused) == _CONFLICT_CODE


def test_an_unresolved_approve_receipt_does_not_block_an_apply(projection: ProductProjection) -> None:
    """An approve receipt left reserved, by a crash or a rolled-back approval, must not block every later apply.

    Approving submits no execution, so it cannot race the write; the approval columns, not the
    receipt, decide whether an apply may proceed.
    """
    run_id = _rid("apply-after-stranded-approve")
    projection.create_run(_run(run_id))
    stranded, _created = projection.reserve_mutation(
        _receipt(projection, "m-approve", run_id=run_id, operation="approve")
    )
    assert stranded.state == "reserved"

    admitted = _admit_write(projection, run_id, "m-apply", operation="apply")

    assert admitted.state == "reserved"
    assert admitted.response_status is None


def test_an_apply_loses_to_a_nonterminal_execution(projection: ProductProjection) -> None:
    """A still-running read execution blocks the write reservation."""
    projection.create_run(_run(_rid("apply-versus-execution")))
    verify = _reserve_read(projection, _rid("apply-versus-execution"), "m-verify", operation="verify")
    projection.add_prefect_execution(
        _rid("apply-versus-execution"),
        _link("flow-verify", purpose="verify"),
        receipt_id=verify.receipt_id,
    )
    projection.complete_mutation(
        verify.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-verify",
    )

    refused = _admit_write(projection, _rid("apply-versus-execution"), "m-apply", operation="apply")

    assert refused.state == "accepted"
    assert _refusal_code(refused) == _CONFLICT_CODE


def test_an_apply_wins_once_the_verify_is_resolved_and_terminal(projection: ProductProjection) -> None:
    """The negative cases above must not be satisfied by refusing every apply."""
    projection.create_run(_run(_rid("apply-after-verify")))
    verify = _reserve_read(projection, _rid("apply-after-verify"), "m-verify", operation="verify")
    projection.add_prefect_execution(
        _rid("apply-after-verify"),
        _link("flow-verify", purpose="verify"),
        receipt_id=verify.receipt_id,
    )
    projection.complete_mutation(
        verify.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-verify",
    )
    projection.claim_execution(_rid("apply-after-verify"), "flow-verify", worker_id=_WORKER_ID)
    projection.commit_claimed_execution(
        _rid("apply-after-verify"),
        "flow-verify",
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionMergeWriteback(results={"verification": {"outcome": "verified"}}),
    )

    admitted = _admit_write(projection, _rid("apply-after-verify"), "m-apply", operation="apply")

    assert admitted.state == "reserved"
    assert admitted.response_status is None


@pytest.mark.parametrize("operation", ["plan", "verify", "apply", "sync"])
def test_every_later_reservation_refuses_once_a_write_is_admitted(
    projection: ProductProjection, operation: str
) -> None:
    """A run that has admitted its one write never admits another stage of any kind."""
    run_id = _rid(f"admitted-run-{operation}")
    projection.create_run(_run(run_id))
    admitted = _admit_write(projection, run_id, "m-apply", operation="apply")
    assert admitted.state == "reserved"

    refused, _created = projection.reserve_mutation(
        _receipt(projection, f"m-later-{operation}", run_id=run_id, operation=operation),
        admit_write=operation in {"apply", "sync"},
    )

    assert refused.state == "accepted"
    assert refused.response_status == 409
    assert _refusal_code(refused) == _CONFLICT_CODE


def test_a_terminal_write_still_refuses_a_later_reservation(projection: ProductProjection) -> None:
    """Terminal write evidence is immutable; the run is never reopened for more work."""
    projection.create_run(_run(_rid("terminal-write")))
    apply_receipt = _admit_write(projection, _rid("terminal-write"), "m-apply", operation="apply")
    projection.add_prefect_execution(
        _rid("terminal-write"),
        _link("flow-apply", purpose="apply"),
        receipt_id=apply_receipt.receipt_id,
    )
    projection.complete_mutation(
        apply_receipt.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-apply",
    )
    projection.claim_execution(_rid("terminal-write"), "flow-apply", worker_id=_WORKER_ID)
    projection.commit_claimed_execution(
        _rid("terminal-write"),
        "flow-apply",
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionFinishWriteback(
            phase="applied",
            outcome="succeeded",
            finished_at=datetime.now(timezone.utc),
            summary={},
            results={},
        ),
    )

    refused, _created = projection.reserve_mutation(
        _receipt(projection, "m-second-apply", run_id=_rid("terminal-write"), operation="apply"),
        admit_write=True,
    )

    assert refused.state == "accepted"
    assert _refusal_code(refused) == _CONFLICT_CODE


def test_only_the_admitted_receipt_may_append_the_write_execution(projection: ProductProjection) -> None:
    """A second receipt cannot borrow the admission another receipt won.

    The stranger is a real, still-unresolved receipt of the same run — a cancellation,
    the one kind the stage arbitration deliberately leaves alone — so what refuses its
    append is the admission's ownership and not the absence of a reservation.
    """
    projection.create_run(_run(_rid("owned-append")))
    admitted = _admit_write(projection, _rid("owned-append"), "m-apply", operation="apply")
    stranger, _created = projection.reserve_mutation(
        _receipt(projection, "m-stranger", run_id=_rid("owned-append"), operation="cancel")
    )
    assert stranger.state == "reserved"

    with pytest.raises(ValueError, match="write admission"):
        projection.add_prefect_execution(
            _rid("owned-append"),
            _link("flow-stranger", purpose="apply"),
            receipt_id=stranger.receipt_id,
        )

    appended = projection.add_prefect_execution(
        _rid("owned-append"),
        _link("flow-apply", purpose="apply"),
        receipt_id=admitted.receipt_id,
    )
    assert appended.flow_run_id == "flow-apply"


def test_an_appended_execution_purpose_must_match_the_admitted_operation(projection: ProductProjection) -> None:
    """The admission names one operation; the append cannot be a different stage."""
    projection.create_run(_run(_rid("purpose-match")))
    admitted = _admit_write(projection, _rid("purpose-match"), "m-apply", operation="apply")

    with pytest.raises(ValueError, match="write admission"):
        projection.add_prefect_execution(
            _rid("purpose-match"),
            _link("flow-sync", purpose="sync"),
            receipt_id=admitted.receipt_id,
        )


def test_a_receipt_appends_at_most_one_execution(projection: ProductProjection) -> None:
    """The receipt-to-execution relation is the one-append rule, enforced durably."""
    projection.create_run(_run(_rid("single-append")))
    admitted = _admit_write(projection, _rid("single-append"), "m-apply", operation="apply")
    projection.add_prefect_execution(
        _rid("single-append"),
        _link("flow-apply", purpose="apply"),
        receipt_id=admitted.receipt_id,
    )

    with pytest.raises(ValueError, match="already appended"):
        projection.add_prefect_execution(
            _rid("single-append"),
            _link("flow-apply-again", purpose="apply"),
            receipt_id=admitted.receipt_id,
        )

    stored = projection.lookup_run(_rid("single-append")).value
    assert stored is not None
    assert [link.flow_run_id for link in stored.prefect_executions] == ["flow-apply"]


def test_a_read_reservation_cannot_append_after_a_write_admission(projection: ProductProjection) -> None:
    """A run holding a write admission accepts no read execution either.

    The appending receipt is an unresolved cancellation, so the run genuinely has one
    receipt that could ask; the admission is what refuses it.
    """
    projection.create_run(_run(_rid("late-read-append")))
    admitted = _admit_write(projection, _rid("late-read-append"), "m-apply", operation="apply")
    assert admitted.state == "reserved"
    late, _created = projection.reserve_mutation(
        _receipt(projection, "m-late-verify", run_id=_rid("late-read-append"), operation="cancel")
    )

    with pytest.raises(ValueError, match="write admission"):
        projection.add_prefect_execution(
            _rid("late-read-append"),
            _link("flow-late-verify", purpose="verify"),
            receipt_id=late.receipt_id,
        )


def test_a_resolved_receipt_cannot_append_an_execution(projection: ProductProjection) -> None:
    """An append belongs to a submission still in flight, never to an answered one."""
    projection.create_run(_run(_rid("resolved-append")))
    admitted = _admit_write(projection, _rid("resolved-append"), "m-apply", operation="apply")
    projection.complete_mutation(
        admitted.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-apply",
    )

    with pytest.raises(ValueError, match="unresolved"):
        projection.add_prefect_execution(
            _rid("resolved-append"),
            _link("flow-apply", purpose="apply"),
            receipt_id=admitted.receipt_id,
        )


def test_the_same_client_key_resumes_one_reservation_and_one_prefect_key(projection: ProductProjection) -> None:
    """A repeated submission before its answer reuses the reservation it already made."""
    projection.create_run(_run(_rid("same-key-resume")))
    first = _admit_write(projection, _rid("same-key-resume"), "m-apply", operation="apply")

    resumed, created = projection.reserve_mutation(
        _receipt(projection, "m-apply-second", run_id=_rid("same-key-resume"), operation="apply", client_key="m-apply"),
        admit_write=True,
    )

    assert created is False
    assert resumed.receipt_id == first.receipt_id
    assert resumed.prefect_key == first.prefect_key
    assert resumed.state == "reserved"


def test_a_different_client_key_cannot_resume_another_actors_reservation(projection: ProductProjection) -> None:
    """Resume is keyed by the client's own key; a new key is a new, losing request."""
    projection.create_run(_run(_rid("different-key")))
    _admit_write(projection, _rid("different-key"), "m-apply", operation="apply")

    refused, created = projection.reserve_mutation(
        _receipt(projection, "m-apply-other", run_id=_rid("different-key"), operation="apply", client_key="other-key"),
        admit_write=True,
    )

    assert created is True
    assert refused.state == "accepted"
    assert _refusal_code(refused) == _CONFLICT_CODE


def test_a_new_run_reservation_is_never_arbitrated_against_another_run(projection: ProductProjection) -> None:
    """Creating a sync run admits its write; a previous run's admission is irrelevant."""
    projection.create_run(_run(_rid("existing-run")))
    _admit_write(projection, _rid("existing-run"), "m-existing-apply", operation="apply")

    created_receipt, created = projection.reserve_mutation(
        _receipt(projection, "m-new-sync", run_id=_rid("new-sync-run"), operation="sync"),
        run=_run(_rid("new-sync-run"), operation="sync"),
        admit_write=True,
    )

    assert created is True
    assert created_receipt.state == "reserved"


def test_cancellation_is_outside_the_stage_arbitration(projection: ProductProjection) -> None:
    """An admitted write must still be cancellable; cancel never reserves a stage."""
    projection.create_run(_run(_rid("cancellable")))
    _admit_write(projection, _rid("cancellable"), "m-apply", operation="apply")

    cancel, created = projection.reserve_mutation(
        _receipt(projection, "m-cancel", run_id=_rid("cancellable"), operation="cancel")
    )

    assert created is True
    assert cancel.state == "reserved"


def _claimed_write_run(projection: ProductProjection, run_id: str, *, purpose: str) -> str:
    """Admit, append, and claim one write execution, returning its flow-run ID."""
    projection.create_run(_run(run_id, operation="sync" if purpose == "sync" else "plan"))
    admitted = _admit_write(projection, run_id, f"m-{run_id}", operation=purpose)
    flow_run_id = f"flow-{run_id}"
    projection.add_prefect_execution(run_id, _link(flow_run_id, purpose=purpose), receipt_id=admitted.receipt_id)
    projection.complete_mutation(
        admitted.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id=flow_run_id,
    )
    projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    return flow_run_id


@pytest.mark.parametrize("purpose", ["apply", "sync"])
def test_a_claimed_write_interruption_records_durable_reconciliation_evidence(
    projection: ProductProjection, purpose: str
) -> None:
    """An ambiguous write verdict and its safety bit are one durable decision."""
    run_id = _rid(f"ambiguous-{purpose}")
    flow_run_id = _claimed_write_run(projection, run_id, purpose=purpose)

    assert projection.interrupt_execution(run_id, flow_run_id) is True

    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is True
    assert (stored.phase, stored.outcome) == ("interrupted", "ambiguous")


def test_an_interrupted_read_execution_records_no_reconciliation_evidence(projection: ProductProjection) -> None:
    """A plan or verify worker cannot have written; ambiguity is a write-only verdict."""
    projection.create_run(_run(_rid("ambiguous-plan")))
    reserved = _reserve_read(projection, _rid("ambiguous-plan"), "m-plan", operation="plan")
    projection.add_prefect_execution(
        _rid("ambiguous-plan"), _link("flow-plan", purpose="plan"), receipt_id=reserved.receipt_id
    )
    projection.complete_mutation(
        reserved.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-plan",
    )
    projection.claim_execution(_rid("ambiguous-plan"), "flow-plan", worker_id=_WORKER_ID)

    assert projection.interrupt_execution(_rid("ambiguous-plan"), "flow-plan") is True

    stored = projection.lookup_run(_rid("ambiguous-plan")).value
    assert stored is not None
    assert stored.reconciliation_required is False


def test_the_worker_commits_ambiguity_and_its_evidence_together(projection: ProductProjection) -> None:
    """A live worker that may have written records the verdict, the record, and the bit."""
    flow_run_id = _claimed_write_run(projection, _rid("worker-ambiguous"), purpose="apply")

    committed = projection.commit_claimed_execution(
        _rid("worker-ambiguous"),
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="interrupted",
        terminal_outcome="ambiguous",
        writeback=ExecutionFinishWriteback(
            phase="apply-interrupted",
            outcome="ambiguous",
            finished_at=datetime.now(timezone.utc),
            summary={"failed_stage": "apply", "applied_operations": ["op-1"]},
            results={"apply_failure": {"stage": "apply", "outcome": "ambiguous"}},
        ),
    )

    assert committed is True
    stored = projection.lookup_run(_rid("worker-ambiguous")).value
    assert stored is not None
    assert stored.reconciliation_required is True
    assert stored.results["apply_failure"]["outcome"] == "ambiguous"


def test_result_replacement_cannot_clear_recorded_reconciliation_evidence(projection: ProductProjection) -> None:
    """Nothing normal-looking written afterwards may retract the safety bit."""
    flow_run_id = _claimed_write_run(projection, _rid("never-cleared"), purpose="apply")
    projection.interrupt_execution(_rid("never-cleared"), flow_run_id)

    projection.record_results(_rid("never-cleared"), {"reconciliation_required": False, "outcome": "succeeded"})
    projection.finish_run(_rid("never-cleared"), phase="applied", outcome="succeeded", summary={}, results={})

    stored = projection.lookup_run(_rid("never-cleared")).value
    assert stored is not None
    assert stored.reconciliation_required is True


def test_a_new_run_starts_without_reconciliation_evidence(projection: ProductProjection) -> None:
    """The field is authoritative and false by default, not absent."""
    projection.create_run(_run(_rid("clean-run")))

    stored = projection.lookup_run(_rid("clean-run")).value

    assert stored is not None
    assert stored.reconciliation_required is False


def _cancellation_intent(projection: ProductProjection, run_id: str, flow_run_id: str, *, receipt_id: str) -> datetime:
    """Record first cancellation intent on one claimed execution and return its deadline."""
    requested_at = datetime.now(timezone.utc)
    recovery_deadline_at = requested_at + timedelta(seconds=30)
    assert projection.request_execution_cancellation(
        run_id,
        flow_run_id,
        requested_at=requested_at,
        recovery_deadline_at=recovery_deadline_at,
        recovery_seconds=30.0,
        expected_latest_position=0,
        receipt_id=receipt_id,
    )
    return recovery_deadline_at


@pytest.mark.parametrize("purpose", ["apply", "sync"])
def test_cancelling_a_claimed_write_is_conservative_ambiguity(projection: ProductProjection, purpose: str) -> None:
    """A claimed write may already have reached the destination, so no clean stop exists.

    Acknowledgement arrives well inside the recovery deadline, which for a read stage is
    exactly when a clean cancellation is still possible — so what decides here is that the
    claimed execution is a write, not that time ran out.
    """
    run_id = _rid(f"cancel-claimed-{purpose}")
    flow_run_id = _claimed_write_run(projection, run_id, purpose=purpose)
    cancel, _created = projection.reserve_mutation(_receipt(projection, "m-cancel", run_id=run_id, operation="cancel"))
    projection.claim_mutation(cancel.receipt_id)
    _cancellation_intent(projection, run_id, flow_run_id, receipt_id=cancel.receipt_id)

    acknowledged = projection.acknowledge_execution_cancellation(
        run_id,
        flow_run_id,
        acknowledged_at=datetime.now(timezone.utc),
        response_status=202,
        response_body={"accepted": True},
    )

    assert acknowledged is False, "a claimed write is never acknowledged as a clean stop"
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is True
    assert (stored.phase, stored.outcome) == ("interrupted", "ambiguous")
    answered = projection.lookup_mutation(cancel.actor, cancel.key_digest).value
    assert answered is not None
    assert _refusal_code(answered) == "cancellation-ambiguous"


def test_cancelling_a_claimed_read_stage_is_still_a_clean_acknowledgement(projection: ProductProjection) -> None:
    """A verify worker cannot have written, so cancelling it keeps its ordinary path."""
    run_id = _rid("cancel-claimed-verify")
    projection.create_run(_run(run_id))
    reserved = _reserve_read(projection, run_id, "m-verify", operation="verify")
    projection.add_prefect_execution(run_id, _link("flow-verify", purpose="verify"), receipt_id=reserved.receipt_id)
    projection.complete_mutation(
        reserved.receipt_id,
        response_status=202,
        response_body={"accepted": True},
        flow_run_id="flow-verify",
    )
    projection.claim_execution(run_id, "flow-verify", worker_id=_WORKER_ID)
    cancel, _created = projection.reserve_mutation(_receipt(projection, "m-cancel", run_id=run_id, operation="cancel"))
    projection.claim_mutation(cancel.receipt_id)
    _cancellation_intent(projection, run_id, "flow-verify", receipt_id=cancel.receipt_id)

    acknowledged = projection.acknowledge_execution_cancellation(
        run_id,
        "flow-verify",
        acknowledged_at=datetime.now(timezone.utc),
        response_status=202,
        response_body={"accepted": True},
    )

    assert acknowledged is True
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is False


def test_an_expired_cancellation_of_a_claimed_write_records_reconciliation(projection: ProductProjection) -> None:
    """Recovery that ran out of time on a claimed write is ambiguity, not abandonment."""
    run_id = _rid("cancel-expired-apply")
    flow_run_id = _claimed_write_run(projection, run_id, purpose="apply")
    cancel, _created = projection.reserve_mutation(_receipt(projection, "m-cancel", run_id=run_id, operation="cancel"))
    projection.claim_mutation(cancel.receipt_id)
    deadline = _cancellation_intent(projection, run_id, flow_run_id, receipt_id=cancel.receipt_id)

    assert projection.expire_execution_cancellation(run_id, flow_run_id, terminal_at=deadline + timedelta(seconds=1))

    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.reconciliation_required is True
    assert (stored.phase, stored.outcome) == ("interrupted", "ambiguous")


# Withdrawing a finished plan (spec 014, User Story 4): ``cancel_planned_run`` takes the same
# write-first row lock as a write admission, so a cancel and an apply never both succeed.

_CANCELLED_AT = datetime(2026, 11, 10, 15, tzinfo=timezone.utc)
_WITHDRAWN_BODY = {"run": {"phase": "cancelled"}, "orchestration": []}


def _planned_run(projection: ProductProjection, run_id: str) -> None:
    """Create a run whose plan stage finished: phase ``planned``, its plan execution terminal."""
    projection.create_run(_run(run_id).model_copy(update={"phase": "planned"}))
    plan = _reserve_read(projection, run_id, f"m-plan-{run_id}", operation="plan")
    flow_run_id = f"flow-plan-{run_id}"
    projection.add_prefect_execution(run_id, _link(flow_run_id, purpose="plan"), receipt_id=plan.receipt_id)
    projection.complete_mutation(
        plan.receipt_id, response_status=202, response_body={"accepted": True}, flow_run_id=flow_run_id
    )
    projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="completed",
        terminal_outcome="succeeded",
        writeback=ExecutionMergeWriteback(results={"plan": {"outcome": "planned"}}),
    )


def _cancel_receipt(projection: ProductProjection, run_id: str, name: str = "m-withdraw") -> MutationReceipt:
    reserved, _created = projection.reserve_mutation(_receipt(projection, name, run_id=run_id, operation="cancel"))
    return reserved


def _stored_receipt(projection: ProductProjection, receipt: MutationReceipt) -> MutationReceipt:
    stored = projection.lookup_mutation(receipt.actor, receipt.key_digest).value
    assert stored is not None
    return stored


def test_cancelling_a_planned_run_withdraws_it_and_keeps_its_approval(projection: ProductProjection) -> None:
    run_id = _rid("withdraw-approved")
    _planned_run(projection, run_id)
    approve, _created = projection.reserve_mutation(
        _receipt(projection, "m-approve", run_id=run_id, operation="approve")
    )
    approval = RunApproval(approved_by="operator@example.com", approved_at=_STARTED_AT, plan_checksum="c" * 64)
    assert projection.record_approval(run_id, approval, approve, {"run": {"run_id": run_id}})
    cancel = _cancel_receipt(projection, run_id)

    withdrawn = projection.cancel_planned_run(run_id, cancel, _WITHDRAWN_BODY, cancelled_at=_CANCELLED_AT)

    assert withdrawn is True
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.finished_at) == ("cancelled", "cancelled", _CANCELLED_AT)
    assert stored.approval == approval
    completed = _stored_receipt(projection, cancel)
    assert (completed.state, completed.response_status, completed.response_body) == (
        "accepted",
        200,
        _WITHDRAWN_BODY,
    )


def _admit_competing_write(projection: ProductProjection, run_id: str) -> None:
    assert _admit_write(projection, run_id, "m-competing-apply", operation="apply").state == "reserved"


def _reserve_competing_verify(projection: ProductProjection, run_id: str) -> None:
    _reserve_read(projection, run_id, "m-competing-verify", operation="verify")


def _run_competing_verify(projection: ProductProjection, run_id: str) -> None:
    verify = _reserve_read(projection, run_id, "m-running-verify", operation="verify")
    projection.add_prefect_execution(
        run_id, _link("flow-running-verify", purpose="verify"), receipt_id=verify.receipt_id
    )
    projection.complete_mutation(
        verify.receipt_id, response_status=202, response_body={"accepted": True}, flow_run_id="flow-running-verify"
    )


@pytest.mark.parametrize(
    "compete",
    [_admit_competing_write, _reserve_competing_verify, _run_competing_verify],
    ids=["write-admitted", "unresolved-receipt", "unfinished-execution"],
)
def test_cancelling_a_planned_run_with_other_work_stores_a_run_execution_conflict(
    projection: ProductProjection, compete: Callable[[ProductProjection, str], None]
) -> None:
    run_id = _rid(f"withdraw-conflict-{uuid4().hex[:8]}")
    _planned_run(projection, run_id)
    compete(projection, run_id)
    cancel = _cancel_receipt(projection, run_id)

    withdrawn = projection.cancel_planned_run(run_id, cancel, _WITHDRAWN_BODY, cancelled_at=_CANCELLED_AT)

    assert withdrawn is False
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert stored.phase == "planned"
    completed = _stored_receipt(projection, cancel)
    assert (completed.state, completed.response_status) == ("accepted", 409)
    assert _refusal_code(completed) == _CONFLICT_CODE


@pytest.mark.parametrize(
    ("phase", "code"),
    [("cancelled", "run-already-cancelled"), ("applied", "execution-terminal"), ("failed", "execution-terminal")],
)
def test_cancel_planned_run_leaves_a_run_outside_phase_planned_unchanged(
    projection: ProductProjection, phase: str, code: str
) -> None:
    run_id = _rid(f"withdraw-{phase}")
    projection.create_run(_run(run_id).model_copy(update={"phase": phase}))
    cancel = _cancel_receipt(projection, run_id)

    withdrawn = projection.cancel_planned_run(run_id, cancel, _WITHDRAWN_BODY, cancelled_at=_CANCELLED_AT)

    assert withdrawn is False
    stored = projection.lookup_run(run_id).value
    assert stored is not None
    assert (stored.phase, stored.outcome, stored.finished_at) == (phase, None, None)
    completed = _stored_receipt(projection, cancel)
    assert (completed.response_status, _refusal_code(completed)) == (409, code)


def test_a_withdrawn_run_refuses_an_apply_reservation_but_still_admits_a_verify(
    projection: ProductProjection,
) -> None:
    run_id = _rid("withdrawn-then-apply")
    _planned_run(projection, run_id)
    assert projection.cancel_planned_run(
        run_id, _cancel_receipt(projection, run_id), _WITHDRAWN_BODY, cancelled_at=_CANCELLED_AT
    )

    refused = _admit_write(projection, run_id, "m-late-apply", operation="apply")
    verify = _reserve_read(projection, run_id, "m-late-verify", operation="verify")

    assert (refused.state, refused.response_status) == ("accepted", 409)
    assert _refusal_code(refused) == _CONFLICT_CODE
    assert verify.state == "reserved"


def _open_write(
    projection: ProductProjection, run_id: str, *, config_id: str, purpose: str, claimed: bool = True
) -> str:
    """Create a run of `config_id` and append one write execution that has not ended."""
    run = _run(run_id, operation="sync" if purpose == "sync" else "plan")
    projection.create_run(run.model_copy(update={"config_id": config_id}))
    admitted = _admit_write(projection, run_id, f"m-{run_id}", operation=purpose)
    flow_run_id = f"flow-{run_id}"
    projection.add_prefect_execution(run_id, _link(flow_run_id, purpose=purpose), receipt_id=admitted.receipt_id)
    projection.complete_mutation(
        admitted.receipt_id, response_status=202, response_body={"accepted": True}, flow_run_id=flow_run_id
    )
    if claimed:
        assert projection.claim_execution(run_id, flow_run_id, worker_id=_WORKER_ID)
    return flow_run_id


def test_write_holder_state_reports_a_claimed_open_write_of_the_configuration(
    projection: ProductProjection,
) -> None:
    """A run of the configuration with a claimed write that has not ended is writing."""
    config_id = _rid("guard-holder-config")
    _open_write(projection, _rid("guard-holder"), config_id=config_id, purpose="apply")
    _open_write(projection, _rid("guard-second-waiter"), config_id=config_id, purpose="sync")

    for run_id in (_rid("guard-holder"), _rid("guard-second-waiter")):
        state = projection.write_holder_state(run_id, config_id)
        assert state is not None
        assert state.writing is True


def test_write_holder_state_reports_when_the_run_last_ended_a_claimed_write(
    projection: ProductProjection,
) -> None:
    """Spec 028 finding 1: the same read returns when the run's claimed write ended, in UTC.

    The end is written with a non-UTC offset, so the store must convert it, not pass the text on.
    A run whose write is still open, and a run with no write, have no end time.
    """
    config_id = _rid("guard-ended-at-config")
    run_id = _rid("guard-ended-at")
    flow_run_id = _open_write(projection, run_id, config_id=config_id, purpose="apply")
    assert projection.commit_claimed_execution(
        run_id,
        flow_run_id,
        worker_id=_WORKER_ID,
        terminal_at=datetime(2026, 11, 23, 9, 30, tzinfo=timezone(timedelta(hours=-1))),
        terminal_state="failed",
        terminal_outcome="failed",
        writeback=ExecutionMergeWriteback(results={}),
    )
    still_open = _rid("guard-not-ended")
    _open_write(projection, still_open, config_id=config_id, purpose="sync")
    never_written = _rid("guard-never-wrote")
    projection.create_run(_run(never_written).model_copy(update={"config_id": config_id}))

    state = projection.write_holder_state(run_id, config_id)
    assert state is not None
    assert state.writing is False
    ended_at = state.write_ended_at
    assert ended_at == datetime(2026, 11, 23, 10, 30, tzinfo=timezone.utc)
    assert ended_at is not None
    assert ended_at.utcoffset() == timedelta(0)
    assert projection.write_holder_state(still_open, config_id) == HolderState(writing=True, write_ended_at=None)
    assert projection.write_holder_state(never_written, config_id) == HolderState(writing=False, write_ended_at=None)


def test_write_holder_state_ignores_reads_ended_writes_and_other_configurations(
    projection: ProductProjection,
) -> None:
    """A verify takes no write guard, and neither an unclaimed nor an ended write holds one."""
    config_id = _rid("guard-quiet-config")
    _open_write(projection, _rid("guard-alone"), config_id=config_id, purpose="sync")
    _open_write(projection, _rid("guard-elsewhere"), config_id=_rid("guard-other-config"), purpose="apply")
    _open_write(projection, _rid("guard-unclaimed"), config_id=config_id, purpose="apply", claimed=False)
    reading = _rid("guard-reading")
    projection.create_run(_run(reading).model_copy(update={"config_id": config_id}))
    verify = _reserve_read(projection, reading, "m-verify", operation="verify")
    projection.add_prefect_execution(
        reading, _link("flow-guard-verify", purpose="verify"), receipt_id=verify.receipt_id
    )
    projection.complete_mutation(
        verify.receipt_id, response_status=202, response_body={"accepted": True}, flow_run_id="flow-guard-verify"
    )
    assert projection.claim_execution(reading, "flow-guard-verify", worker_id=_WORKER_ID)
    ended_run = _rid("guard-ended")
    ended = _open_write(projection, ended_run, config_id=config_id, purpose="apply")
    projection.commit_claimed_execution(
        ended_run,
        ended,
        worker_id=_WORKER_ID,
        terminal_at=datetime.now(timezone.utc),
        terminal_state="failed",
        terminal_outcome="failed",
        writeback=ExecutionMergeWriteback(results={}),
    )

    assert projection.write_holder_state(_rid("guard-elsewhere"), config_id) is None
    assert projection.write_holder_state(_rid("guard-unknown"), config_id) is None
    for run_id in (reading, _rid("guard-unclaimed"), ended_run):
        state = projection.write_holder_state(run_id, config_id)
        assert state is not None
        assert state.writing is False
