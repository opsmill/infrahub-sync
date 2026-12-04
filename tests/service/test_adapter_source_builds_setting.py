"""Prebuilt-only mode of the Sync API (spec 031, T191; FR-055, FR-068a, FR-068b, FR-069, SC-019).

``INFRAHUB_SYNC_SOURCE_BUILDS`` takes the words of ``INFRAHUB_SYNC_REQUIRE_APPROVAL``, but unset
means ``true``. With ``false``, the two install routes from a source are refused, a check included,
before anything is stored; the release route of a build job refuses every job, so the worker ends a
job created before the change ``failed`` before any download; ``GET /api/me`` tells every account;
and the install of a prebuilt file, an activation and the adapter source routes still answer.
"""

from __future__ import annotations

import logging
from functools import partial
from itertools import count
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.execution import redaction_scope
from infrahub_sync.product_store import NewBuildJob
from infrahub_sync.service.adapter_build_flow import (
    BuildEnvironment,
    BuildJobFailedError,
    ReadSource,
    released_build_access,
    run_build_job,
)
from infrahub_sync.service.auth import apply_worker_account
from infrahub_sync.service.credential_client import BuildAccessUnavailableError, release_build_access
from infrahub_sync.service.settings import SOURCE_BUILDS_ENV, WorkerSettings, source_builds_enabled, validate_settings
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.service.adapter_access_api import API_URL, InProcessApi, admin_headers, build_access_api, store_dump

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.product_store import BuildJob
    from tests.service.account_api import AccountApi

WORKER_TOKEN = "worker-token-of-the-prebuilt-only-test"  # noqa: S105 - a test value, not a secret.
WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
REPOSITORY = "https://git.example.com/network/adapters.git"
REASON = "the fix of the sample adapter"
CODE = "adapter-source-builds-disabled"
REFUSED = "infrahub_sync.adapter.install_refused"
_keys = count()


def _key() -> str:
    return f"prebuilt-only-{next(_keys)}"


@pytest.fixture(name="build_api")
def _build_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: ANN401 - a builder
    """Return the builder of an API whose environment sets ``INFRAHUB_SYNC_SOURCE_BUILDS`` to a value, or not."""

    def build(value: str | None) -> AccountApi:
        if value is None:
            monkeypatch.delenv(SOURCE_BUILDS_ENV, raising=False)
        else:
            monkeypatch.setenv(SOURCE_BUILDS_ENV, value)
        api = build_access_api(tmp_path, monkeypatch)
        apply_worker_account(api.store, WORKER_TOKEN)
        return api

    return build


@pytest.fixture(name="api")
def _prebuilt_only_api(build_api: Any) -> AccountApi:  # noqa: ANN401 - the builder
    return build_api("false")


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


def _refusals(api: AccountApi) -> list[str | None]:
    return [event.details.cause for event in api.events() if event.event_type == REFUSED and event.details]


# --- The setting ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, True),
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("yes", True),
        (" On ", True),
        ("false", False),
        ("False", False),
        ("0", False),
        ("no", False),
        ("OFF", False),
    ],
)
def test_the_accepted_words_and_unset_meaning_true(value: str | None, expected: bool) -> None:  # noqa: FBT001
    environ = {} if value is None else {SOURCE_BUILDS_ENV: value}

    assert source_builds_enabled(environ) is expected


@pytest.mark.parametrize("value", ["", "maybe-7f3a", "enabled"])
def test_a_refused_value_stops_the_start_and_names_the_variable(
    build_api: Any,  # noqa: ANN401 - the builder
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv(SOURCE_BUILDS_ENV, value)
    with pytest.raises(ValueError, match=SOURCE_BUILDS_ENV) as refused:
        validate_settings()
    if value:
        assert value not in str(refused.value)

    with pytest.raises(ValueError, match=SOURCE_BUILDS_ENV):
        build_api(value)


@pytest.mark.parametrize(("value", "expected"), [(None, True), ("true", True), ("false", False)])
@pytest.mark.parametrize("account", ["admin", "alice"])
def test_every_account_reads_the_setting_in_get_me(
    build_api: Any,  # noqa: ANN401 - the builder
    value: str | None,
    expected: bool,  # noqa: FBT001
    account: str,
) -> None:
    api = build_api(value)
    headers = admin_headers() if account == "admin" else api.token_headers(account)

    response = api.client.get("/me", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["source_builds"] is expected
    assert response.json()["administrator"] is (account == "admin")


@pytest.mark.parametrize("check", [False, True])
def test_prebuilt_uploads_can_be_disabled_independently(
    build_api: Any,  # noqa: ANN401 - the fixture builds an API with the chosen settings
    monkeypatch: pytest.MonkeyPatch,
    check: bool,  # noqa: FBT001
) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_PREBUILT_INSTALLS", "false")
    api = build_api("true")
    api.store.set_account_role(api.identifier("alice"), Role.ADAPTER_MANAGER, granted=True)
    me = api.client.get("/me", headers=admin_headers()).json()
    assert me["source_builds"] is True
    assert me["prebuilt_installs"] is False
    response = api.client.post(
        "/adapters/install/file",
        headers={**api.token_headers("alice"), "Idempotency-Key": _key()},
        params={"reason": REASON, "check": str(check).lower()},
        content=b"unread",
    )
    assert response.status_code == 422
    assert _error(response)["code"] == "adapter-prebuilt-installs-disabled"
    assert _refusals(api) == ["adapter-prebuilt-installs-disabled"]


# --- The install routes from a source ----------------------------------------------------------------


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
def test_an_install_from_a_source_archive_is_refused_before_anything_is_stored(
    api: AccountApi,
    tmp_path: Path,
    check: bool,  # noqa: FBT001
) -> None:
    api.store.set_account_role(api.identifier("alice"), Role.ADAPTER_MANAGER, granted=True)
    params: dict[str, str] = {"reason": REASON}
    if check:
        params["check"] = "true"

    response = api.client.post(
        "/adapters/install/source",
        headers={**api.token_headers("alice"), "Idempotency-Key": _key()},
        params=params,
        content=b"a source archive that is never read",
    )

    assert response.status_code == 422, response.text
    error = _error(response)
    assert error["code"] == CODE
    for named in (
        "INFRAHUB_SYNC_SOURCE_BUILDS",
        "prebuilt adapter file",
        "adapters build",
        "/api/adapters/install/file",
    ):
        assert named in error["message"]
    assert "package index" not in error["message"]
    assert "adapter_build_jobs VALUES" not in store_dump(tmp_path)
    assert not [path for path in tmp_path.rglob("*") if path.is_file() and "adapter-sources" in path.parts]
    assert _refusals(api) == [CODE]


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
def test_an_install_from_an_adapter_source_is_refused_before_anything_is_stored(
    api: AccountApi,
    tmp_path: Path,
    check: bool,  # noqa: FBT001
) -> None:
    created = api.client.post(
        "/adapter-sources", headers=admin_headers("source"), json={"name": "acme", "address": REPOSITORY}
    )
    assert created.status_code == 201, created.text

    response = api.client.post(
        "/adapters/install/adapter-source",
        headers=admin_headers(_key()),
        json={"adapter_source": "acme", "reference": "v1.0.0", "reason": REASON, "check": check},
    )

    assert response.status_code == 422, response.text
    assert _error(response)["code"] == CODE
    assert "adapter_build_jobs VALUES" not in store_dump(tmp_path)
    assert _refusals(api) == [CODE]


def test_a_prebuilt_file_an_activation_and_the_adapter_source_routes_still_answer(api: AccountApi) -> None:
    for version in ("1.0.0", "1.1.0"):
        installed = api.client.post(
            "/adapters/install/file",
            headers=admin_headers(_key()),
            params={"reason": REASON},
            content=zip_bytes(adapter_members(version=version)),
        )
        assert installed.status_code == 201, installed.text
    activated = api.client.post(
        "/adapters/sample/activate", headers=admin_headers(_key()), json={"version": "1.0.0", "reason": REASON}
    )
    created = api.client.post(
        "/adapter-sources", headers=admin_headers("source"), json={"name": "acme", "address": REPOSITORY}
    )
    listed = api.client.get("/adapter-sources", headers=admin_headers())
    adapters = api.client.get("/adapters", headers=admin_headers())

    assert activated.status_code == 200, activated.text
    assert (created.status_code, listed.status_code, adapters.status_code) == (201, 200, 200)
    active = api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "1.0.0"


# --- The release route and the worker -----------------------------------------------------------------


def _jobs(api: AccountApi, *, take: bool = True) -> dict[str, BuildJob]:
    """Record a job of a source archive, of an adapter source and of a check, as before a restart, and take each."""
    created = api.client.post(
        "/adapter-sources", headers=admin_headers("source"), json={"name": "acme", "address": REPOSITORY}
    )
    assert created.status_code == 201, created.text
    jobs = {
        "archive": NewBuildJob(
            build_job_id="build-archive",
            source_kind="archive",
            reason=REASON,
            requested_by=api.identifier("admin"),
            archive_sha256="a" * 64,
        ),
        "adapter-source": NewBuildJob(
            build_job_id="build-source",
            source_kind="adapter-source",
            reason=REASON,
            requested_by=api.identifier("admin"),
            adapter_source_name="acme",
            adapter_source_address=REPOSITORY,
            git_reference="v1.0.0",
        ),
        "check": NewBuildJob(
            build_job_id="build-check",
            source_kind="adapter-source",
            reason=REASON,
            requested_by=api.identifier("admin"),
            adapter_source_name="acme",
            adapter_source_address=REPOSITORY,
            git_reference="v1.0.0",
            check=True,
        ),
    }
    recorded = {kind: api.store.create_build_job(job) for kind, job in jobs.items()}
    if not take:
        return recorded
    return {
        kind: api.store.take_build_job(
            job.build_job_id, worker_identity=WORKER, time_limit_seconds=600, proof=api.proof(job.build_job_id)
        )
        for kind, job in jobs.items()
    }


@pytest.mark.parametrize("kind", ["archive", "adapter-source", "check"])
def test_the_release_route_refuses_every_job(api: AccountApi, kind: str) -> None:
    job = _jobs(api)[kind]

    response = api.client.post(
        f"/worker/adapter-builds/{job.build_job_id}/credentials",
        headers=api.worker_headers(WORKER_TOKEN, job.build_job_id),
        json={"worker_identity": WORKER},
    )

    assert (response.status_code, _error(response)["code"]) == (422, CODE)
    assert not [event for event in api.events() if event.event_type == "infrahub_sync.adapter.build_access_released"]


def test_the_release_route_answers_when_source_builds_are_on(build_api: Any) -> None:  # noqa: ANN401 - the builder
    api = build_api(None)
    job = _jobs(api)["archive"]

    response = api.client.post(
        f"/worker/adapter-builds/{job.build_job_id}/credentials",
        headers=api.worker_headers(WORKER_TOKEN, job.build_job_id),
        json={"worker_identity": WORKER},
    )

    assert response.status_code == 200, response.text
    assert response.json()["adapter_source"] is None


@pytest.mark.parametrize("kind", ["archive", "adapter-source", "check"])
def test_the_worker_ends_each_job_failed_before_any_download(
    api: AccountApi, tmp_path: Path, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    job = _jobs(api, take=False)[kind]
    read: list[str] = []

    def reader(job: BuildJob, token: str | None, *, work: Path, deadline: Deadline) -> ReadSource:
        del token, work, deadline
        read.append(job.build_job_id)
        return ReadSource(files={})

    release = partial(
        release_build_access,
        settings=WorkerSettings(api_url=API_URL, token=WORKER_TOKEN),
        transport=InProcessApi(api),
    )
    environment = BuildEnvironment(
        projection=api.store,
        worker_identity=WORKER,
        provided=packaged_provided_libraries(),
        limits=DEFAULT_ARCHIVE_LIMITS,
        source_max_bytes=16 * 1024 * 1024,
        image_adapter_names=frozenset(),
        time_limit_seconds=120,
        scratch=tmp_path / "scratch",
        machine="x86_64",
        access=partial(released_build_access, worker_identity=WORKER, release=release),
        git_reader=reader,
    )

    with caplog.at_level(logging.INFO), redaction_scope() as registry:
        ended = run_build_job(job.build_job_id, environment, secrets=registry)

    assert ended is not None
    assert (ended.state, ended.cause, ended.sha256) == ("failed", CODE, None)
    assert read == []
    assert "INFRAHUB_SYNC_SOURCE_BUILDS" in (ended.message or "")


def test_the_refusal_of_the_release_route_is_the_cause_of_the_job() -> None:
    job = NewBuildJob(
        build_job_id="build-1",
        source_kind="archive",
        reason=REASON,
        requested_by="account-admin",
        archive_sha256="a" * 64,
    )

    def refused(_build_job_id: str, _worker_identity: str) -> Any:  # noqa: ANN401 - never returns
        raise BuildAccessUnavailableError(CODE)

    with pytest.raises(BuildJobFailedError) as failed:
        released_build_access(job, worker_identity=WORKER, release=refused)  # ty: ignore[invalid-argument-type]

    assert failed.value.code == CODE
