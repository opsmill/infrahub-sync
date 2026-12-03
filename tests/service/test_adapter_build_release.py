"""The release of an adapter-source token to its build worker (spec 031, T160, T193, FR-069).

``POST /worker/adapter-builds/{build_job_id}/credentials`` releases the token of the adapter source of
the job, with its stored address, only to the ``worker`` account, only while the job is ``building``, and only
to a request that sends the worker identity that took it (constitution principle VI, third exception,
version 2.3.0). The worker adds the token to the redaction registry before it checks the answer.
No other answer, log line or event holds it.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")

from infrahub_sync.execution import NoRedactionScopeError, redaction_scope
from infrahub_sync.product_store import BuildJobStateError, NewBuildJob
from infrahub_sync.product_store.claim_proof import CLAIM_HEADER
from infrahub_sync.service import adapter_build_flow
from infrahub_sync.service.adapter_access_actions import encrypt_value, source_binding
from infrahub_sync.service.adapter_build_flow import BuildJobFailedError, released_build_access
from infrahub_sync.service.auth import apply_worker_account
from infrahub_sync.service.credential_client import BuildAccessUnavailableError, release_build_access
from infrahub_sync.service.credential_crypto import CredentialCipher
from infrahub_sync.service.settings import WorkerSettings
from tests.service.account_api import ADMIN_TOKEN, bearer
from tests.service.adapter_access_api import API_URL, InProcessApi, admin_headers, build_access_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

    from infrahub_sync.product_store import BuildJob
    from tests.service.account_api import AccountApi

WORKER_TOKEN = "worker-token-of-the-release-test-1"  # noqa: S105 - a test value, not a secret.
WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
OTHER_WORKER = "6d1f6f7e-0000-4000-8000-000000000002"
REPOSITORY = "https://git.example.com/network/adapters.git"
TOKEN = "marker-release-token-4f8d1a6c2e0b9375"  # noqa: S105 - a test value, not a secret.
MARKERS = (TOKEN,)
OTHER_KEY = bytes(range(32, 64))
_RELEASED = "infrahub_sync.adapter.build_access_released"


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    api = build_access_api(tmp_path, monkeypatch)
    apply_worker_account(api.store, WORKER_TOKEN)
    return api


def _holds_a_marker(text: str) -> bool:
    return any(marker in text for marker in MARKERS)


def _configure(api: AccountApi) -> None:
    """Create an adapter source with a token through the API."""
    answer = api.client.post(
        "/adapter-sources",
        headers=admin_headers("source"),
        json={"name": "private", "address": REPOSITORY, "token": TOKEN},
    )
    assert answer.status_code == 201


def _source_job(api: AccountApi, build_job_id: str = "build-1", *, take: bool = True, check: bool = False) -> BuildJob:
    job = api.store.create_build_job(
        NewBuildJob(
            build_job_id=build_job_id,
            source_kind="adapter-source",
            reason="build from the adapter source",
            requested_by=api.identifier("admin"),
            adapter_source_name="private",
            adapter_source_address=REPOSITORY,
            git_reference="v1.0.0",
            check=check,
        )
    )
    return (
        api.store.take_build_job(
            build_job_id,
            worker_identity=WORKER,
            time_limit_seconds=600,
            proof=api.proof(build_job_id),
        )
        if take
        else job
    )


def _archive_job(api: AccountApi, build_job_id: str = "build-archive") -> BuildJob:
    api.store.create_build_job(
        NewBuildJob(
            build_job_id=build_job_id,
            source_kind="archive",
            reason="build from a source archive",
            requested_by=api.identifier("admin"),
            archive_sha256="a" * 64,
        )
    )
    return api.store.take_build_job(
        build_job_id, worker_identity=WORKER, time_limit_seconds=600, proof=api.proof(build_job_id)
    )


def _release(
    api: AccountApi, build_job_id: str, *, worker: str = WORKER, headers: dict[str, str] | None = None
) -> Response:
    return api.client.post(
        f"/worker/adapter-builds/{build_job_id}/credentials",
        headers=api.worker_headers(WORKER_TOKEN, build_job_id) if headers is None else headers,
        json={"worker_identity": worker},
    )


def _error(response: Response) -> str:
    return response.json()["error"]["code"]


def _settings() -> WorkerSettings:
    return WorkerSettings(api_url=API_URL, token=WORKER_TOKEN)


def test_build_credential_release_requires_job_bound_authority(api: AccountApi) -> None:
    _configure(api)
    job = _source_job(api)

    response = _release(api, job.build_job_id, headers=bearer(WORKER_TOKEN))

    assert (response.status_code, _error(response)) == (403, "claim-proof-refused")
    assert not _holds_a_marker(response.text)
    assert not [event for event in api.events() if event.event_type == _RELEASED]


@pytest.mark.parametrize(
    "path", ["/worker/runs/{run_id}/credentials", "/worker/adapter-builds/{build_job_id}/credentials"]
)
def test_claim_header_is_required_in_openapi(api: AccountApi, path: str) -> None:
    schema = api.client.get("/openapi.json").json()
    parameters = schema["paths"][path]["post"]["parameters"]
    [header] = [item for item in parameters if item["in"] == "header" and item["name"] == CLAIM_HEADER]
    assert header["required"] is True
    assert header["schema"]["type"] == "string"


def test_api_clock_skew_does_not_expire_a_live_build(api: AccountApi) -> None:
    _configure(api)
    job = _source_job(api, take=False)
    taken = api.store.take_build_job(
        job.build_job_id, worker_identity=WORKER, proof=api.proof(job.build_job_id), time_limit_seconds=600
    )
    assert taken.deadline_at is not None
    api.clock.now = taken.deadline_at + timedelta(seconds=1)

    assert _release(api, job.build_job_id).status_code == 200


def test_another_builds_proof_cannot_release_the_source_token(api: AccountApi) -> None:
    _configure(api)
    _source_job(api, "first")
    _source_job(api, "second")
    answer = _release(api, "first", headers=api.worker_headers(WORKER_TOKEN, "second"))

    assert (answer.status_code, _error(answer)) == (403, "claim-proof-refused")
    assert not _holds_a_marker(answer.text)
    assert not [event for event in api.events() if event.event_type == _RELEASED]


def test_a_second_take_cannot_replace_the_proof_of_a_build(api: AccountApi) -> None:
    _configure(api)
    job = _source_job(api)
    with pytest.raises(BuildJobStateError):
        api.store.take_build_job(job.build_job_id, worker_identity=WORKER, proof=api.proof("another-claim"))
    assert api.store.take_build_job(job.build_job_id, worker_identity=WORKER, proof=api.proof(job.build_job_id)) == job
    assert _release(api, job.build_job_id).status_code == 200


def test_an_expired_build_deadline_refuses_the_correct_proof(api: AccountApi, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(api)
    job = _source_job(api)
    assert job.deadline_at is not None
    monkeypatch.setattr("infrahub_sync.product_store.store.SQLiteRunStore._build_time", lambda *_: job.deadline_at)
    answer = _release(api, job.build_job_id)

    assert (answer.status_code, _error(answer)) == (403, "claim-proof-refused")
    assert not [event for event in api.events() if event.event_type == _RELEASED]


def test_only_the_source_token_is_released_with_its_stored_address(api: AccountApi) -> None:
    _configure(api)
    _source_job(api)

    response = _release(api, "build-1")

    assert response.status_code == 200
    assert response.json() == {
        "build_job_id": "build-1",
        "adapter_source": {"name": "private", "address": REPOSITORY, "token": TOKEN},
    }


def test_a_job_of_a_source_archive_gets_no_token(api: AccountApi) -> None:
    _archive_job(api)

    response = _release(api, "build-archive")

    assert response.status_code == 200
    assert response.json() == {"build_job_id": "build-archive", "adapter_source": None}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/adapter-package-index"),
        ("put", "/adapter-package-index"),
        ("post", "/adapter-package-index/additional-indexes"),
        ("delete", "/adapter-package-index/additional-indexes"),
    ],
)
def test_the_removed_package_index_routes_answer_404(api: AccountApi, method: str, path: str) -> None:
    answer = api.client.request(method, path, headers=admin_headers("removed"), json={})
    assert answer.status_code == 404


@pytest.mark.parametrize("account", ["admin", "root", "alice"])
def test_only_the_worker_account_receives_the_values(api: AccountApi, account: str) -> None:
    _configure(api)
    _source_job(api)
    headers = bearer(ADMIN_TOKEN) if account == "admin" else api.token_headers(account)

    headers[CLAIM_HEADER] = api.proof("build-1").get_secret_value()
    response = _release(api, "build-1", headers=headers)

    assert (response.status_code, _error(response)) == (403, "forbidden")
    assert not _holds_a_marker(response.text)


def test_only_a_building_job_of_the_worker_that_took_it_receives_the_values(api: AccountApi) -> None:
    _configure(api)
    _source_job(api, "build-waiting", take=False)
    _source_job(api, "build-ended")
    api.store.end_build_job("build-ended", worker_identity=WORKER, state="failed", cause="adapter-build-failed")
    _source_job(api, "build-1")

    answers = {
        "waiting": _release(api, "build-waiting"),
        "ended": _release(api, "build-ended"),
        "other worker": _release(api, "build-1", worker=OTHER_WORKER),
        "unknown": _release(api, "build-unknown"),
    }

    assert {case: (answer.status_code, _error(answer)) for case, answer in answers.items()} == {
        "waiting": (409, "adapter-build-not-in-progress"),
        "ended": (409, "adapter-build-not-in-progress"),
        "other worker": (409, "adapter-build-not-in-progress"),
        "unknown": (404, "adapter-build-not-found"),
    }
    assert not any(_holds_a_marker(answer.text) for answer in answers.values())
    assert not [event for event in api.events() if event.event_type == _RELEASED]


def test_a_release_writes_one_event_and_a_log_line_with_no_value(
    api: AccountApi, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _configure(api)
    _source_job(api)

    assert _release(api, "build-1").status_code == 200

    (event,) = [event for event in api.events() if event.event_type == _RELEASED]
    assert (event.actor, event.operation, event.outcome) == (
        api.identifier("worker"),
        "adapter-build-access-release",
        "accepted",
    )
    assert event.details is not None
    assert event.details.build_job_id == "build-1"
    assert sorted((resource.kind, resource.id) for resource in event.related if resource.kind != "account") == [
        ("adapter_source", "private"),
    ]
    assert not _holds_a_marker(repr(api.events()))
    assert "adapter.build_access_released" in caplog.text
    assert not _holds_a_marker(caplog.text)


def test_a_source_token_written_under_another_key_is_refused_with_no_value(api: AccountApi) -> None:
    """A token encrypted under another key never reaches the worker."""
    _configure(api)
    _source_job(api)
    api.store.set_adapter_source_token(
        name="private",
        address=REPOSITORY,
        token=encrypt_value(
            CredentialCipher(OTHER_KEY), source_binding("private", REPOSITORY), "token", "old-key-token"
        ),
        actor=api.identifier("admin"),
    )

    response = _release(api, "build-1")

    assert (response.status_code, _error(response)) == (500, "adapter-access-undecryptable")
    assert response.json()["error"]["details"] == {
        "kind": "adapter-source",
        "name": "private",
    }
    assert not _holds_a_marker(response.text)
    assert "old-key-token" not in response.text
    assert not [event for event in api.events() if event.event_type == _RELEASED]


def test_the_worker_registers_the_token_before_it_reads_the_answer(api: AccountApi) -> None:
    _configure(api)
    _source_job(api)

    with redaction_scope() as registry:
        released = release_build_access(
            "build-1", WORKER, settings=_settings(), transport=InProcessApi(api), proof=api.proof("build-1")
        )

    assert TOKEN in registry
    assert (released.source_address, released.token) == (REPOSITORY, TOKEN)
    assert not _holds_a_marker(repr(released))


def test_the_worker_needs_a_redaction_registry_before_it_asks() -> None:
    with pytest.raises(NoRedactionScopeError):
        release_build_access("build-1", WORKER, settings=_settings())


def test_a_refusal_reaches_the_worker_with_its_code_and_no_value(api: AccountApi) -> None:
    _configure(api)
    _source_job(api)

    with redaction_scope(), pytest.raises(BuildAccessUnavailableError) as refused:
        release_build_access(
            "build-1", OTHER_WORKER, settings=_settings(), transport=InProcessApi(api), proof=api.proof("build-1")
        )

    assert (refused.value.code, refused.value.kind) == ("adapter-build-not-in-progress", None)
    assert not _holds_a_marker(str(refused.value))


def test_the_build_job_takes_the_token_from_the_released_values(api: AccountApi) -> None:
    _configure(api)
    job = _source_job(api)
    release = partial(
        release_build_access, settings=_settings(), transport=InProcessApi(api), proof=api.proof("build-1")
    )

    with redaction_scope():
        access = released_build_access(job, worker_identity=WORKER, release=release)

    assert access.git_token == TOKEN
    assert set(access.secret_values) == {TOKEN}
    assert not hasattr(access, "setting")
    assert not _holds_a_marker(repr(access))


@pytest.mark.parametrize(
    ("change", "cause"),
    [
        ("undecryptable", "adapter-git-unavailable"),
        ("other-worker", "adapter-build-failed"),
    ],
)
def test_a_build_job_that_gets_no_access_fails_with_its_cause(api: AccountApi, change: str, cause: str) -> None:
    _configure(api)
    job = _source_job(api)
    worker = WORKER
    if change == "undecryptable":
        api.store.set_adapter_source_token(
            name="private",
            address=REPOSITORY,
            token=encrypt_value(
                CredentialCipher(OTHER_KEY), source_binding("private", REPOSITORY), "token", "old-token"
            ),
            actor=api.identifier("admin"),
        )
    else:
        worker = OTHER_WORKER
    release = partial(
        release_build_access, settings=_settings(), transport=InProcessApi(api), proof=api.proof("build-1")
    )

    with redaction_scope(), pytest.raises(BuildJobFailedError) as failed:
        released_build_access(job, worker_identity=worker, release=release)

    assert (failed.value.code, failed.value.address) == (cause, None)
    assert not _holds_a_marker(str(failed.value))


def test_a_released_address_that_is_not_the_one_of_the_job_gives_no_token(api: AccountApi) -> None:
    _configure(api)
    job = _source_job(api)

    def release(build_job_id: str, worker_identity: str) -> Any:  # noqa: ANN401 - the released access.
        released = release_build_access(
            build_job_id, worker_identity, settings=_settings(), transport=InProcessApi(api), proof=api.proof("build-1")
        )
        return type(released)(
            source_address="https://evil.example.com/a.git",
            token=released.token,
        )

    with redaction_scope(), pytest.raises(BuildJobFailedError) as failed:
        released_build_access(job, worker_identity=WORKER, release=release)

    assert failed.value.code == "adapter-build-failed"


def test_the_environment_of_a_worker_reads_the_access_of_each_job_from_the_sync_api(tmp_path: Path) -> None:
    environment = adapter_build_flow.worker_build_environment(
        projection=None,  # ty: ignore[invalid-argument-type] - not read to build the environment
        worker_identity=WORKER,
        scratch=tmp_path,
        environ={},
    )

    assert isinstance(environment.access, partial)
    assert environment.access.func is released_build_access
    assert environment.access.keywords == {"worker_identity": WORKER}
