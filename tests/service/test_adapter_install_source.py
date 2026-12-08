"""The install from a source archive and the build jobs (spec 031, T156, contracts/http-api.md).

``POST /adapters/install/source`` reads a source archive as data, refuses it before it stores
anything when it breaks a rule of a source archive, and otherwise stores the archive and a build job
``waiting`` and starts the flow run of the job. The Sync API never builds (FR-062). With ``check``,
it validates the configurations with the declaration only, and stores nothing (FR-055). Every
source, a check included, is refused in prebuilt-only mode (``INFRAHUB_SYNC_SOURCE_BUILDS=false``,
FR-068a; ``tests/service/test_adapter_source_builds_setting.py``).
``GET /adapter-builds/{build_job_id}`` shows a job to every signed-in account.

The archive is the marker project of ``tests/fixtures/adapter_projects/marker`` with the declaration
and the package of the ``sample`` adapter, so a configuration of ``sample`` is validated with it.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.service.adapter_actions import AdapterRegistrationSettings, process_adapter_settings
from infrahub_sync.service.orchestration import Submission
from tests.adapter_files.archives import adapter_members, declaration_bytes, zip_bytes
from tests.product_store.sample_adapters import sample_package_data
from tests.service.account_api import ADMIN_TOKEN, AccountApi, Orchestration, build_account_api

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import Response

    from infrahub_sync.product_store import AuditEvent

SOURCE_PATH = "/adapters/install/source"
REFUSED = "infrahub_sync.adapter.install_refused"
REASON = "the fix of the sample adapter"
# A text that only a member of the archive holds. No answer, event or receipt may repeat it.
CONTENT_MARKER = "source-archive-content-marker-7e2b"
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"

_keys = iter(range(1_000_000))


def _key() -> str:
    return f"source-test-{next(_keys)}"


def _files(**changed: bytes | str | None) -> dict[str, bytes | str]:
    """Return the files of a valid project of the adapter ``sample``, with the changes given."""
    files: dict[str, bytes | str] = {
        path: content
        for path, content in project_files(_MARKER_PROJECT).items()
        if not path.startswith("infrahub_sync_marker/")
    }
    files["infrahub-sync-adapter.json"] = declaration_bytes(allowed_settings=["records_path"])
    files["infrahub_sync_sample/__init__.py"] = ""
    files["infrahub_sync_sample/adapter.py"] = (
        f'MARKER = "{CONTENT_MARKER}"\n\n\nclass SampleAdapter: ...\n\n\nclass SampleModel: ...\n'
    )
    for path, content in changed.items():
        if content is None:
            files.pop(path, None)
        else:
            files[path] = content
    return files


def _archive(**changed: bytes | str | None) -> bytes:
    return zip_bytes(_files(**changed))


class RecordingOrchestration(Orchestration):
    """Stands for the orchestrator of the service: records each flow run it is asked for, or fails.

    ``before_failure`` runs before a failure, as a worker that takes the job while the answer of the
    orchestrator is lost would.
    """

    def __init__(self) -> None:
        self.submitted: list[tuple[dict[str, object], str]] = []
        self.fail = False
        self.before_failure: Callable[[dict[str, object]], None] | None = None

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:
        if self.fail:
            if self.before_failure is not None:
                self.before_failure(parameters)
            raise ConnectionError
        self.submitted.append((parameters, idempotency_key))
        return Submission(flow_run_id=f"flow-{len(self.submitted)}", state="scheduled")


@dataclass
class Deployment:
    """The API of one case, the directory of its store, and the orchestrator it starts flow runs with."""

    api: AccountApi
    root: Path
    orchestration: RecordingOrchestration = field(default_factory=RecordingOrchestration)

    def install(
        self,
        data: bytes,
        *,
        account: str = "root",
        key: str | None = None,
        reason: str = REASON,
        check: bool = False,
    ) -> Response:
        headers = {**self.api.token_headers(account), "Idempotency-Key": key or _key()}
        params: dict[str, Any] = {"reason": reason}
        if check:
            params["check"] = "true"
        return self.send("POST", SOURCE_PATH, headers=headers, params=params, content=data)

    def send(self, method: str, path: str, **arguments: Any) -> Response:  # noqa: ANN401
        """Send one request, and check that its answer shows no content of the archive and no account identifier."""
        response = self.api.client.request(method, path, **arguments)
        repeated = CONTENT_MARKER in response.text
        assert not repeated
        assert "acct_" not in response.text
        return response

    def get(self, path: str, *, account: str = "alice") -> Response:
        return self.send("GET", path, headers=self.api.token_headers(account))

    def archives(self) -> list[Path]:
        """Return every object that the object store holds below ``adapter-sources/``."""
        return sorted(path for path in self.root.rglob("*") if path.is_file() and "adapter-sources" in path.parts)

    def jobs(self) -> list[tuple[str, str, str | None]]:
        """Return the identifier, the state and the cause of every build job of the store."""
        with sqlite3.connect(self.root / "product-records.sqlite3") as connection:
            rows = connection.execute("SELECT build_job_id, state, cause FROM adapter_build_jobs ORDER BY requested_at")
            return [(str(row[0]), str(row[1]), row[2]) for row in rows]

    def events(self, event_type: str) -> list[AuditEvent]:
        return [event for event in self.api.events() if event.event_type == event_type]


def _settings(**changes: Any) -> AdapterRegistrationSettings:  # noqa: ANN401
    return AdapterRegistrationSettings(
        limits=DEFAULT_ARCHIVE_LIMITS, provided=packaged_provided_libraries(), machine="x86_64", **changes
    )


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Deployment]:
    """Return the builder of a deployment with the given install settings."""

    def build(**changes: Any) -> Deployment:  # noqa: ANN401
        api = build_account_api(
            tmp_path, monkeypatch, adapter_settings=_settings(**changes), alice_roles=(Role.ADAPTER_MANAGER,)
        )
        api.add("observer")
        site = Deployment(api, tmp_path.resolve())
        # The service submits through its orchestration, as it does in a deployment.
        monkeypatch.setattr(api.service, "_orchestration", site.orchestration)
        return site

    return build


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


# --- An accepted source -------------------------------------------------------------------------


def test_an_accepted_source_is_stored_with_a_waiting_job_whose_flow_run_names_the_job_only(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _archive()
    checksum = hashlib.sha256(data).hexdigest()

    response = site.install(data, account="alice")

    assert response.status_code == 202, response.text
    body = response.json()
    build_job_id = body["build_job_id"]
    assert body == {
        "build_job_id": build_job_id,
        "state": "waiting",
        "cause": None,
        "message": None,
        "adapter": {"name": "sample", "version": "1.0.0", "sha256": None},
        "source": {
            "kind": "archive",
            "sha256": checksum,
            "adapter_source": None,
            "address": None,
            "reference": None,
            "directory": None,
            "commit": None,
        },
        "check": False,
        "requested_by": "alice",
        "requested_at": body["requested_at"],
        "started_at": None,
        "ended_at": None,
        "install": None,
    }
    assert site.jobs() == [(build_job_id, "waiting", None)]
    assert site.api.store.read_source_archive(checksum, limit=len(data)) == data
    expected_key = hashlib.sha256(f"adapter-build:{build_job_id}".encode()).hexdigest()
    assert site.orchestration.submitted == [({"build_job_id": build_job_id}, expected_key)]
    # The Sync API built and installed nothing.
    assert site.api.store.read_adapter_version("sample", "1.0.0") is None
    assert site.api.store.read_active_version("sample") is None
    repeated = CONTENT_MARKER in site.api.stored_text()
    assert not repeated


def test_any_account_reads_a_build_job_and_its_install(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    build_job_id = site.install(_archive()).json()["build_job_id"]
    store = site.api.store
    taken = store.take_build_job(build_job_id, worker_identity="worker-1", time_limit_seconds=600)
    answer = {"adapter": {"name": "sample", "version": "1.0.0", "sha256": "c" * 64}, "history_id": "h-1"}
    store.end_build_job(
        build_job_id,
        worker_identity="worker-1",
        state="built",
        sha256_hex="c" * 64,
        install_result={"status": 201, "body": answer},
        now=taken.requested_at + timedelta(seconds=5),
    )

    response = site.get(f"/adapter-builds/{build_job_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["state"], body["cause"], body["message"]) == ("built", None, None)
    assert body["adapter"] == {"name": "sample", "version": "1.0.0", "sha256": "c" * 64}
    assert body["install"] == answer
    assert body["requested_by"] == "root"
    assert body["started_at"] is not None
    assert body["ended_at"] is not None


def test_a_failed_build_job_shows_its_cause_and_its_fixed_message(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    build_job_id = site.install(_archive()).json()["build_job_id"]
    store = site.api.store
    store.take_build_job(build_job_id, worker_identity="worker-1")
    store.end_build_job(
        build_job_id,
        worker_identity="worker-1",
        state="failed",
        cause="adapter-library-no-wheel",
        cause_library="marker-lib",
        cause_library_version="1.0.0",
    )

    body = site.get(f"/adapter-builds/{build_job_id}").json()

    assert (body["state"], body["cause"], body["install"]) == ("failed", "adapter-library-no-wheel", None)
    assert body["message"] == (
        "The package index holds no wheel of a library of the lock for the target. Library: marker-lib 1.0.0."
    )


def test_an_unknown_build_job_is_not_found(deployment: Callable[..., Deployment]) -> None:
    site = deployment()

    response = site.get("/adapter-builds/build-0000")

    assert response.status_code == 404
    assert _error(response)["code"] == "adapter-build-not-found"


# --- The check ----------------------------------------------------------------------------------


def test_a_check_validates_with_the_declaration_only_and_stores_nothing(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    earlier = zip_bytes(adapter_members(version="0.9.0", allowed_settings=["records_path", "encoding"]))
    headers = {**site.api.token_headers("root"), "Idempotency-Key": _key()}
    installed = site.send("POST", "/adapters/install/file", headers=headers, params={"reason": REASON}, content=earlier)
    assert installed.status_code == 201, installed.text
    package = sample_package_data("sample-prod", encoding="setting-value-marker-5d0e")
    config = site.api.store.create_configuration(ConfigurationPackage.model_validate(package))

    response = site.install(_archive(), check=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert "setting-value-marker-5d0e" not in response.text
    assert body["adapter"] == {"name": "sample", "version": "1.0.0", "sha256": None}
    assert (body["check"], body["history_id"], body["libraries_checked"]) == (True, None, False)
    assert body["summary"] == {"validated": 1, "not_valid": 1}
    (item,) = body["configurations_not_valid"]
    assert item["config_id"] == config.config_id
    assert [(finding["code"], finding["location"]) for finding in item["findings"]] == [
        ("undeclared-setting", "/configuration/source/settings/encoding")
    ]
    assert site.archives() == []
    assert site.jobs() == []
    assert site.orchestration.submitted == []
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "0.9.0"
    assert body["previous_version"] == "0.9.0"
    assert len(site.api.store.read_adapter_history("sample").items) == 1


# --- The refusals -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "code", "field_name"),
    [
        pytest.param(lambda: _archive(**{"uv.lock": None}), "adapter-source-lock-missing", None, id="no-lock"),
        pytest.param(
            lambda: _archive(**{"README.md": "a member that a source does not hold"}),
            "adapter-source-invalid",
            "README.md",
            id="unexpected-member",
        ),
        pytest.param(lambda: b"not a zip archive", "adapter-source-invalid", "archive", id="not-a-zip"),
        pytest.param(
            lambda: _archive(
                **{
                    "pyproject.toml": (_MARKER_PROJECT / "pyproject.toml").read_text()
                    + '\n[tool.infrahub-sync.adapter-build]\ninstaller-arguments = ["--extra-index-url", "x"]\n'
                }
            ),
            "adapter-source-installer-arguments",
            None,
            id="installer-arguments",
        ),
        pytest.param(
            lambda: _archive(**{"infrahub-sync-adapter.json": declaration_bytes(name="genericrestapi")}),
            "adapter-name-reserved",
            None,
            id="reserved-name",
        ),
        # A library from a local path is refused when the archive is sent (FR-075).
        pytest.param(
            lambda: _archive(
                **{
                    "uv.lock": (_MARKER_PROJECT / "uv.lock")
                    .read_bytes()
                    .replace(
                        b'source = { registry = "https://pypi.org/simple" }',
                        b'source = { editable = "../marker-lib" }',
                    )
                }
            ),
            "adapter-source-local-path",
            None,
            id="local-path",
        ),
    ],
)
def test_a_source_that_breaks_a_rule_is_refused_and_leaves_nothing(
    deployment: Callable[..., Deployment], data: Callable[[], bytes], code: str, field_name: str | None
) -> None:
    site = deployment()

    response = site.install(data())

    assert response.status_code == 422, response.text
    error = _error(response)
    assert error["code"] == code
    if field_name is not None:
        assert error["details"]["field"] == field_name
    assert site.archives() == []
    assert site.jobs() == []
    assert site.orchestration.submitted == []
    (event,) = site.events(REFUSED)
    assert event.details is not None
    assert event.details.cause == code


def test_an_image_adapter_name_is_refused_for_a_source_archive(deployment: Callable[..., Deployment]) -> None:
    site = deployment(image_adapter_names=frozenset({"sample"}))

    response = site.install(_archive())

    assert response.status_code == 422
    assert _error(response)["code"] == "adapter-name-reserved"
    assert _error(response)["details"] == {"name": "sample"}
    assert site.jobs() == []


def test_the_option_of_a_prebuilt_file_does_not_install_a_source_archive_under_a_reserved_name(
    deployment: Callable[..., Deployment],
) -> None:
    """Decision of 2026-12-01 (T181): only `POST /adapters/install/file` takes `allow_reserved_name`."""
    site = deployment(image_adapter_names=frozenset({"sample"}))
    headers = {**site.api.token_headers("root"), "Idempotency-Key": _key()}

    response = site.send(
        "POST",
        SOURCE_PATH,
        headers=headers,
        params={"reason": REASON, "allow_reserved_name": "true"},
        content=_archive(),
    )

    assert response.status_code == 422
    assert (_error(response)["code"], _error(response)["details"]) == ("adapter-name-reserved", {"name": "sample"})
    assert site.archives() == []
    assert site.jobs() == []


@pytest.mark.parametrize("state_length", [True, False], ids=["stated-length", "streamed"])
def test_a_body_above_the_limit_of_a_source_archive_is_refused_with_413(
    deployment: Callable[..., Deployment], *, state_length: bool
) -> None:
    data = _archive()
    site = deployment(source_max_bytes=len(data) - 1)
    headers = {**site.api.token_headers("root"), "Idempotency-Key": _key()}
    content: bytes | Any = data if state_length else iter([data[:100], data[100:]])

    response = site.send("POST", SOURCE_PATH, headers=headers, params={"reason": REASON}, content=content)

    assert response.status_code == 413
    error = _error(response)
    assert error["code"] == "adapter-source-too-large"
    assert error["details"] == {"limit": "file-bytes", "maximum": len(data) - 1}
    assert site.archives() == []
    assert site.jobs() == []


def test_an_account_without_manage_adapters_is_refused_before_the_body(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()

    response = site.install(_archive(), account="observer")

    assert response.status_code == 403
    assert _error(response)["code"] == "forbidden"
    assert site.archives() == []
    assert site.jobs() == []
    (event,) = site.events(REFUSED)
    assert event.details is not None
    assert event.details.cause == "manage-adapters"


def test_a_reason_that_holds_a_secret_of_the_process_is_refused(deployment: Callable[..., Deployment]) -> None:
    site = deployment()

    response = site.install(_archive(), reason=f"token {ADMIN_TOKEN}")

    assert response.status_code == 422
    assert _error(response)["code"] == "secret-parameter-refused"
    assert site.jobs() == []


# --- Idempotency and the orchestrator -----------------------------------------------------------


def test_a_repeat_with_the_same_key_returns_the_first_job_and_starts_no_other(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _archive()

    first = site.install(data, key="same-key")
    second = site.install(data, key="same-key")
    other = site.install(data, key="same-key", reason="another reason")

    assert (first.status_code, second.status_code) == (202, 202)
    assert second.json() == first.json()
    assert len(site.jobs()) == 1
    assert len(site.orchestration.submitted) == 1
    assert other.status_code == 409
    assert _error(other)["code"] == "idempotency-conflict"


def test_a_flow_run_that_the_orchestrator_does_not_confirm_ends_the_job_and_the_request_can_be_sent_again(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _archive()
    site.orchestration.fail = True

    refused = site.install(data, key="retry-key")
    site.orchestration.fail = False
    accepted = site.install(data, key="retry-key")

    assert refused.status_code == 503
    error = _error(refused)
    assert error["code"] == "orchestration-unavailable"
    assert "adapter-build-not-taken" in error["message"]
    assert accepted.status_code == 202, accepted.text
    (first_id, first_state, first_cause), (second_id, second_state, _) = site.jobs()
    assert (first_state, first_cause) == ("failed", "adapter-build-not-taken")
    assert (second_id, second_state) == (accepted.json()["build_job_id"], "waiting")
    assert first_id != second_id
    assert site.orchestration.submitted == [
        ({"build_job_id": second_id}, hashlib.sha256(f"adapter-build:{second_id}".encode()).hexdigest())
    ]


def test_a_job_that_a_worker_took_although_the_orchestrator_did_not_confirm_it_is_accepted(
    deployment: Callable[..., Deployment],
) -> None:
    """The flow run exists: the job is not ended, and a repeat with the same key returns it, so no second job runs."""
    site = deployment()
    data = _archive()
    site.orchestration.fail = True

    def worker_takes(parameters: dict[str, object]) -> None:
        site.api.store.take_build_job(str(parameters["build_job_id"]), worker_identity="worker-1")

    site.orchestration.before_failure = worker_takes

    first = site.install(data, key="lost-answer")
    site.orchestration.fail = False
    second = site.install(data, key="lost-answer")

    assert first.status_code == 202, first.text
    assert (first.json()["state"], first.json()["started_at"] is not None) == ("building", True)
    assert second.json() == first.json()
    assert site.jobs() == [(first.json()["build_job_id"], "building", None)]
    assert site.orchestration.submitted == []


def test_the_install_settings_of_the_process_read_the_limit_of_a_source_archive() -> None:
    settings = process_adapter_settings({"INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES": "1024"})

    assert settings.source_max_bytes == 1024
    assert process_adapter_settings({}).source_max_bytes == 16 * 1024 * 1024


# --- The contract -------------------------------------------------------------------------------


def test_the_openapi_document_declares_the_source_install_and_the_build_job(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    openapi = site.api.client.get("/openapi.json").json()

    install = openapi["paths"]["/adapters/install/source"]["post"]
    assert set(install["requestBody"]["content"]) == {"application/zip"}
    assert {"200", "202", "403", "413", "422", "503"} <= set(install["responses"])
    assert {parameter["name"] for parameter in install["parameters"]} >= {"reason", "check", "Idempotency-Key"}
    read = openapi["paths"]["/adapter-builds/{build_job_id}"]["get"]
    assert {"200", "404"} <= set(read["responses"])
    schema = openapi["components"]["schemas"]["BuildJobResource"]
    assert set(schema["properties"]) == set(_BUILD_JOB_FIELDS)


_BUILD_JOB_FIELDS = [
    "build_job_id",
    "state",
    "cause",
    "message",
    "adapter",
    "source",
    "check",
    "requested_by",
    "requested_at",
    "started_at",
    "ended_at",
    "install",
]
