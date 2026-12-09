"""A saved plan whose adapter version an administrator removed (spec 031, decision of 2026-12-08).

An administrator removes an adapter version that is not active also while an unfinished run uses it: a
saved plan that can still be applied, or an interrupted write that can still be resumed. A later verify,
apply or resume of that plan is refused before anything is submitted, with ``409
adapter-version-removed``, and the message says to make a new plan. The refusal is recorded in the audit
history of the run.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("prefect")
pytest.importorskip("opsmill_prefect_extras")
pytest.importorskip("fastapi")

from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE, SOURCE_ROLE
from tests.product_store.sample_adapters import ADMIN, SAMPLE, T0, install_adapter_file
from tests.service.test_apply_left_out_confirmation import _apply, _planned_run
from tests.service.test_http_api import AUTH, service_api  # noqa: F401 - the fixture is used by name.
from tests.service.test_resume_run import (
    _interrupted_run,
    _resume,
    _resume_outcomes,
    _resume_submissions,
    _verified,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from infrahub_sync.product_store import ProductProjection
    from tests.service.test_http_api import _FakeOrchestration

_API = tuple["TestClient", "ProductProjection", "_FakeOrchestration"]
_REMOVED = "adapter-version-removed"


def _run_uses_a_removed_version(
    projection: ProductProjection, run_id: str, files: dict[str, Path], *, role: str = SOURCE_ROLE
) -> None:
    """Record that the run loaded 1.0.0 of the test adapter for ``role``, then make 1.1.0 active and remove 1.0.0."""
    first = install_adapter_file(projection, files["1.0.0"]).version
    assert first is not None
    projection.record_run_adapter_use(
        run_id,
        adapter_name=SAMPLE,
        adapter_version="1.0.0",
        sha256_hex=first.sha256,
        git_commit=first.git_commit,
        lock_sha256=first.lock_sha256,
        role=role,
    )
    install_adapter_file(projection, files["1.1.0"], now=T0 + timedelta(hours=1))
    # The run is unfinished, so the install kept the stored source of 1.0.0.
    assert projection.read_stored_source(SAMPLE, "1.0.0") is not None
    change = projection.remove_adapter_version(SAMPLE, "1.0.0", actor=ADMIN)
    assert change.outcome == "removed"


def _stages(orchestration: _FakeOrchestration) -> list[object]:
    return [parameters["stage"] for parameters, _key in orchestration.submissions]


def _outcomes(projection: ProductProjection, run_id: str, operation: str) -> list[str | None]:
    return [event.outcome for event in projection.audit_events(run_id) if event.operation == operation]


def _assert_removed_refusal(body: dict[str, Any]) -> None:
    error: dict[str, str] = body["error"]
    assert error["code"] == _REMOVED
    assert "new plan" in error["message"]
    assert "infrahub-sync plan" in error["message"]


def test_an_apply_of_a_plan_whose_adapter_version_was_removed_is_refused_before_any_submission(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files)

    refused = _apply(client, run_id, "apply-removed")

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert _stages(orchestration) == ["plan"], "Nothing was submitted to the worker."
    assert _outcomes(projection, run_id, "apply") == ["refused-adapter-version-removed"]


def test_a_retried_apply_whose_submission_failed_is_refused_after_its_adapter_version_was_removed(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    """A retry with the same key of an apply whose receipt was reserved but not accepted is refused."""
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    orchestration.fail_after_accept_once = True
    uncertain = _apply(client, run_id, "apply-retry-removed")
    assert uncertain.status_code == 503, uncertain.text
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files)

    refused = _apply(client, run_id, "apply-retry-removed")

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert _stages(orchestration) == ["plan", "apply"], "The retry submitted nothing to the worker."
    assert _outcomes(projection, run_id, "apply")[-1] == "refused-adapter-version-removed"


def test_an_apply_of_a_plan_whose_adapter_version_is_kept_is_admitted(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    """The control case: an inactive version whose source the unfinished run keeps does not refuse the apply."""
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    first = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert first is not None
    projection.record_run_adapter_use(run_id, adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex=first.sha256)
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))

    admitted = _apply(client, run_id, "apply-kept")

    assert admitted.status_code == 202, admitted.text
    assert _stages(orchestration) == ["plan", "apply"]


def test_a_verify_of_a_plan_whose_adapter_version_was_removed_is_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files)

    refused = client.post(f"/runs/{run_id}/verify", headers={**AUTH, "Idempotency-Key": "verify-removed"}, json={})

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert _stages(orchestration) == ["plan"]
    assert _outcomes(projection, run_id, "verify") == ["refused-adapter-version-removed"]


def test_a_resume_of_a_write_whose_adapter_version_was_removed_is_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files)

    refused = _resume(client, run_id, key="resume-removed")

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-adapter-version-removed"]


def test_a_verify_of_a_withdrawn_plan_whose_version_the_expiry_task_removed_is_not_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    """Automatic expiry does not change: only a removal by an administrator refuses the plan."""
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    first = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert first is not None
    projection.record_run_adapter_use(run_id, adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex=first.sha256)
    projection.finish_run(run_id, phase="cancelled", outcome="cancelled", summary={}, results={})
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))
    expired = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert expired is not None
    assert (expired.state, expired.removed_by) == ("removed", EXPIRY_ACTOR)

    response = client.post(f"/runs/{run_id}/verify", headers={**AUTH, "Idempotency-Key": "verify-expired"}, json={})

    assert response.status_code == 202, response.text
    assert _stages(orchestration) == ["plan", "verify"]


# --- The destination adapter version of the plan (spec 031, T281) ---------------------------------


def test_an_apply_of_a_plan_whose_destination_adapter_version_was_removed_is_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    """Decided on 2026-12-08 (T278): the refusal of a removed source version, for the destination row."""
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files, role=DESTINATION_ROLE)
    assert projection.read_run_adapter_use(run_id) is None

    refused = _apply(client, run_id, "apply-destination-removed")

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert f"destination adapter version {SAMPLE} 1.0.0" in refused.json()["error"]["message"]
    assert _stages(orchestration) == ["plan"]
    assert _outcomes(projection, run_id, "apply") == ["refused-adapter-version-removed"]


def test_a_resume_of_a_write_whose_destination_adapter_version_was_removed_is_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    client, projection, orchestration = service_api
    run_id = _interrupted_run(service_api)
    _verified(service_api, run_id)
    _run_uses_a_removed_version(projection, run_id, sample_adapter_files, role=DESTINATION_ROLE)

    refused = _resume(client, run_id, key="resume-destination-removed")

    assert refused.status_code == 409, refused.text
    _assert_removed_refusal(refused.json())
    assert _resume_submissions(orchestration) == []
    assert _resume_outcomes(projection, run_id) == ["refused-adapter-version-removed"]


def test_a_verify_of_a_withdrawn_plan_whose_destination_version_the_expiry_task_removed_is_not_refused(
    service_api: _API,  # noqa: F811 - the imported fixture.
    sample_adapter_files: dict[str, Path],
) -> None:
    """The behaviour of the source row; the worker loads the directory that it still holds (T281)."""
    client, projection, orchestration = service_api
    run_id = _planned_run(service_api, left_out=0)
    first = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert first is not None
    projection.record_run_adapter_use(
        run_id, adapter_name=SAMPLE, adapter_version="1.0.0", sha256_hex=first.sha256, role=DESTINATION_ROLE
    )
    projection.finish_run(run_id, phase="cancelled", outcome="cancelled", summary={}, results={})
    install_adapter_file(projection, sample_adapter_files["1.1.0"], now=T0 + timedelta(hours=1))
    expired = projection.read_adapter_version(SAMPLE, "1.0.0")
    assert expired is not None
    assert (expired.state, expired.removed_by) == ("removed", EXPIRY_ACTOR)

    response = client.post(
        f"/runs/{run_id}/verify", headers={**AUTH, "Idempotency-Key": "verify-destination-expired"}, json={}
    )

    assert response.status_code == 202, response.text
    assert _stages(orchestration) == ["plan", "verify"]
