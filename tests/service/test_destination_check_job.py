"""The destination check as a worker job (spec 036, FR-022, SC-006, T027, T028, T032).

A validation that asks for destination checks (``branch`` or ``destination=true``) answers ``202`` with a
job; ``GET /configs/checks/{check_id}`` returns its state. The Sync API never reads a destination schema
itself. A sync worker claims the job with a proof, receives the destination credential that the sync configuration
names through ``POST /worker/destination-checks/{check_id}/credentials``, runs the checks and records the
result.

The worker part runs here in the test process: the claim, ``run_destination_check`` and the end of the
job, with the credential released through the HTTP route of the test API. Every value is a marker text; a
check compares digests or a boolean, so a failed check prints no value.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

import httpx
from pydantic import SecretStr
from typer.testing import CliRunner

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.cli import app
from infrahub_sync.client import SyncClient
from infrahub_sync.configuration import capabilities as capabilities_module
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.models import ValidationFinding
from infrahub_sync.configuration.schema_validation import DestinationSchemaOptions
from infrahub_sync.product_store import configs
from infrahub_sync.product_store.claim_proof import CLAIM_HEADER
from infrahub_sync.product_store.destination_checks import CHECK_ACCOUNT_LIMIT, CHECK_CLAIM_SECONDS
from infrahub_sync.product_store.models import AuditEvent
from infrahub_sync.service import destination_check_job
from infrahub_sync.service.auth import apply_worker_account
from infrahub_sync.service.credential_client import CredentialUnavailableError, ReleasedBlock
from infrahub_sync.service.destination_check_job import DestinationCheckFailedError, run_destination_check
from infrahub_sync.service.orchestration import Submission
from tests.configuration.validation_configurations import configuration_data
from tests.declaration_sources import use_adapter_code
from tests.helpers.installed_destination import (
    PEERINGMANAGER,
    destination_declaration,
    install_peeringmanager,
    source_only_declaration,
)
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY, create_stored_credential
from tests.product_store.sample_adapters import install_samples, sample_configuration_data
from tests.service import account_api
from tests.service.account_api import ADMIN_TOKEN, AccountApi, Clock, bearer, build_account_api

if TYPE_CHECKING:
    from collections.abc import Iterator

    from httpx import Response

    from infrahub_sync.configuration import SyncConfiguration

WORKER_TOKEN = "worker-token-of-the-check-environment"  # noqa: S105 - a test value, not a secret.
DESTINATION_TOKEN = "check-marker-destination-token-71c4"  # noqa: S105 - a test value, not a secret.
SOURCE_TOKEN = "check-marker-source-token-0a9e"  # noqa: S105 - a test value, not a secret.
DESTINATION_CREDENTIAL = "infrahub-main"
SOURCE_CREDENTIAL = "netbox-lab"
WORKER_ID = "6f0b4f4e-2d6c-4a43-9a4c-1f5b8f0b1c11"
FLOW_RUN_ID = "2b9a4a4e-2d6c-4a43-9a4c-1f5b8f0b1c22"
RELEASED = "infrahub_sync.credential.released"
_RELEASE_REFUSED: Any = "release-refused"
SNAPSHOT: dict[str, Any] = {
    "BuiltinTag": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": {"kind": "Text", "optional": False, "default_value": None, "unique": True}},
        "relationships": {},
    },
}
MAPPING = [
    {"name": "BuiltinTag", "mapping": "extras.tags", "fields": [{"name": "name", "mapping": "name"}]},
    {"name": "BuiltinMissing", "mapping": "extras.missing", "fields": [{"name": "name", "mapping": "name"}]},
]


def _digest(value: object) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()


def _sync_configuration() -> dict[str, Any]:
    """Return an Infrahub sync configuration whose destination names a stored credential, and maps one unknown kind."""
    data = configuration_data()
    data.pop("credentials", None)
    data["configuration"]["schema_mapping"] = MAPPING
    for block, name in (("source", SOURCE_CREDENTIAL), ("destination", DESTINATION_CREDENTIAL)):
        data["configuration"][block]["settings"].pop("token", None)
        data["configuration"][block]["credential"] = name
    return data


class Reads:
    """The destination schema reads: the branch and the digest of the token of each read."""

    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []

    def accessor(self, sync_configuration: SyncConfiguration, branch: str | None, **_kwargs: object) -> dict[str, Any]:
        token = capabilities_module._DESTINATION_TOKEN.get()
        del sync_configuration
        self.calls.append((branch, _digest(token)))
        return SNAPSHOT


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> Reads:
    spy = Reads()
    use_adapter_code(
        monkeypatch, "infrahub", destination_schema_accessor=spy.accessor, destination_access_accessor=None
    )
    return spy


class Checks:
    """The test API with a worker account, both stored credentials, and what the orchestrator received."""

    def __init__(self, api: AccountApi, submitted: list[dict[str, object]]) -> None:
        self.api = api
        self.submitted = submitted
        create_stored_credential(api.store, SOURCE_CREDENTIAL, {"token": SOURCE_TOKEN})
        create_stored_credential(api.store, DESTINATION_CREDENTIAL, {"token": DESTINATION_TOKEN})
        self._version: dict[str, Any] | None = None

    def version(self) -> dict[str, Any]:
        if self._version is None:
            registered = self.api.client.post(
                "/configs",
                headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": "register-for-check"},
                json={"configuration": _sync_configuration(), "reason": "register"},
            )
            assert registered.status_code == 201, registered.json()["error"]["code"]
            self._version = registered.json()["version"]
        return self._version

    def check_configuration(
        self,
        params: dict[str, str] | None = None,
        token: str = ADMIN_TOKEN,
        sync_configuration: dict[str, Any] | None = None,
    ) -> Response:
        return self.api.client.post(
            "/configs/validate",
            headers=bearer(token),
            params=params or {},
            json={"configuration": _sync_configuration() if sync_configuration is None else sync_configuration},
        )

    def validate_version(self, params: dict[str, str] | None = None, token: str = ADMIN_TOKEN) -> Response:
        version = self.version()
        path = f"/configs/{version['config_id']}/versions/{version['registry_version']}/validate"
        return self.api.client.post(path, headers=bearer(token), params=params or {})

    def read(self, check_id: str, token: str = ADMIN_TOKEN) -> Response:
        return self.api.client.get(f"/configs/checks/{check_id}", headers=bearer(token))

    def ask(self, route: str, params: dict[str, str] | None = None, token: str = ADMIN_TOKEN) -> Response:
        """Validate the unregistered sync configuration or its registered version, as ``route`` says."""
        validate = self.check_configuration if route == "configuration" else self.validate_version
        return validate(params, token=token)

    def fill(self, route: str = "version", token: str = ADMIN_TOKEN) -> list[str]:
        """Start as many checks as one account can have, each a repetition of the first, and return their identifiers."""
        answers = [self.ask(route, {"branch": "main"}, token=token) for _ in range(CHECK_ACCOUNT_LIMIT)]
        assert [answer.status_code for answer in answers] == [202] * CHECK_ACCOUNT_LIMIT
        return [answer.json()["check_id"] for answer in answers]

    def stored(self) -> list[tuple[str, str, str | None]]:
        """Return the identifier, the state and the failure of every stored check."""
        with cast("Any", self.api.store._records)._reading() as cursor:
            cursor.execute("SELECT check_id, state, failure FROM destination_check_jobs ORDER BY check_id")
            return [tuple(row) for row in cursor.fetchall()]

    def claim(self, check_id: str, proof: SecretStr) -> None:
        assert self.api.store.claim_destination_check(
            check_id, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=proof
        )

    def release(self, check_id: str, proof: SecretStr | None, *, token: str = WORKER_TOKEN) -> Response:
        headers = bearer(token)
        if proof is not None:
            headers[CLAIM_HEADER] = proof.get_secret_value()
        return self.api.client.post(
            f"/worker/destination-checks/{check_id}/credentials", headers=headers, json={"flow_run_id": FLOW_RUN_ID}
        )

    def run_worker(self, check_id: str, proof: SecretStr, secrets: list[str] | None = None) -> None:
        """Do what the `destination-check` stage does: claim, check with the released credential, record."""
        self.claim(check_id, proof)
        job = self.api.store.read_destination_check(check_id)
        assert job is not None

        def release(released_check: str, flow_run_id: str) -> dict[str, ReleasedBlock]:
            response = self.release(released_check, proof)
            assert response.status_code == 200, response.json()["error"]["code"]
            assert response.json()["check_id"] == released_check
            assert flow_run_id == FLOW_RUN_ID
            return {
                block: ReleasedBlock(name=value["name"], revision=value["revision"], fields=value["fields"])
                for block, value in response.json()["blocks"].items()
            }

        result = run_destination_check(
            self.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[] if secrets is None else secrets,
            release=release,
        )
        assert self.api.store.finish_destination_check(
            check_id, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=proof, result=result
        )


@pytest.fixture
def checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Checks:
    submitted: list[dict[str, object]] = []

    async def submit(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        submitted.append({**parameters, "idempotency_key": idempotency_key})
        return Submission(flow_run_id=f"flow-run-{len(submitted)}", state="pending")

    monkeypatch.setattr(account_api.Orchestration, "submit", submit)
    api = build_account_api(
        tmp_path, monkeypatch, credential_key=TEST_ENCRYPTION_KEY, alice_roles=(Role.CONFIGURATION_MANAGER,)
    )
    apply_worker_account(api.store, WORKER_TOKEN)
    return Checks(api, submitted)


def _codes(findings: list[dict[str, Any]]) -> list[str]:
    return [finding["code"] for finding in findings]


# --- the routes that queue a job -------------------------------------------------------------


def test_a_configuration_check_with_a_branch_queues_a_job_and_reads_nothing(checks: Checks, reads: Reads) -> None:
    response = checks.check_configuration({"branch": "review"})

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["state"] == "queued"
    assert body["check_id"].startswith("chk-")
    assert len(body["configuration_checksum"]) == 64
    # The checks that read no destination ran; the unknown kind is a destination finding, not here.
    assert "destination-schema-mismatch" not in _codes(body["findings"])
    assert reads.calls == []
    assert checks.submitted == [
        {
            "stage": "destination-check",
            "check_id": body["check_id"],
            "configuration_name": _sync_configuration()["configuration"]["name"],
            "idempotency_key": body["check_id"],
        }
    ]
    job = checks.api.store.read_destination_check(body["check_id"])
    assert job is not None
    assert (job.kind, job.branch, job.credential_name, job.state) == (
        "configuration",
        "review",
        DESTINATION_CREDENTIAL,
        "queued",
    )


def test_a_check_that_asks_for_no_destination_check_answers_at_once(checks: Checks, reads: Reads) -> None:
    response = checks.check_configuration()

    assert response.status_code == 200
    assert response.json()["destination_read"] == "not_requested"
    assert checks.submitted == []
    assert reads.calls == []


def test_destination_true_queues_a_job_and_false_does_not(checks: Checks) -> None:
    assert checks.check_configuration({"destination": "true"}).status_code == 202
    assert checks.check_configuration({"destination": "false"}).status_code == 200
    refused = checks.check_configuration({"destination": "yes"})
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "request-invalid"


@pytest.mark.parametrize("route", ["configuration", "version"])
def test_a_destination_value_that_is_not_a_boolean_is_refused_with_a_branch(checks: Checks, route: str) -> None:
    params = {"branch": "main", "destination": "yes"}
    refused = checks.check_configuration(params) if route == "configuration" else checks.validate_version(params)

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "request-invalid"
    assert checks.submitted == []


def test_a_version_check_with_a_branch_queues_a_job(checks: Checks, reads: Reads) -> None:
    response = checks.validate_version({"branch": "main"})

    assert response.status_code == 202, response.text
    job = checks.api.store.read_destination_check(response.json()["check_id"])
    assert job is not None
    assert (job.kind, job.config_id, job.registry_version, job.sync_configuration) == (
        "version",
        checks.version()["config_id"],
        1,
        None,
    )
    assert reads.calls == []


def test_a_version_check_without_a_destination_check_is_unchanged(checks: Checks) -> None:
    response = checks.validate_version()

    assert response.status_code == 200
    assert "check_id" not in response.json()
    assert checks.submitted == []


def test_a_destination_check_of_a_version_needs_the_configuration_manager_role(checks: Checks) -> None:
    checks.version()
    bob = checks.api.add("bob")
    assert checks.api.store.set_account_role(bob.account_id, Role.CREDENTIAL_MANAGER, granted=True)

    response = checks.validate_version({"branch": "main"}, token=checks.api.token("bob"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert checks.submitted == []


def test_a_branch_for_a_destination_without_branches_is_refused(checks: Checks) -> None:
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}

    refused = checks.check_configuration({"branch": "main"}, sync_configuration=data)

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "destination-has-no-branches"
    assert checks.submitted == []
    assert checks.check_configuration({"destination": "true"}, sync_configuration=data).status_code == 202


def test_a_submission_that_fails_fails_the_job(checks: Checks, monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        del parameters, idempotency_key
        msg = "the orchestrator is down"
        raise ConnectionError(msg)

    monkeypatch.setattr(account_api.Orchestration, "submit", refuse)

    response = checks.check_configuration({"branch": "main"})

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "orchestration-unavailable"
    job = checks.api.store.read_destination_check(error["details"]["check_id"])
    assert job is not None
    assert (job.state, job.failure) == ("failed", "orchestration_unavailable")


def test_a_submission_that_fails_leaves_the_earlier_check_open(checks: Checks, monkeypatch: pytest.MonkeyPatch) -> None:
    earlier = checks.check_configuration({"branch": "main"}).json()["check_id"]

    async def refuse(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        del parameters, idempotency_key
        msg = "the orchestrator is down"
        raise ConnectionError(msg)

    monkeypatch.setattr(account_api.Orchestration, "submit", refuse)

    assert checks.check_configuration({"branch": "main"}).status_code == 503
    assert checks.read(earlier).json()["state"] == "queued"


def test_an_error_that_is_not_one_of_the_orchestrator_is_not_reported_as_one(
    checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _DefectError(Exception):
        pass

    async def defect(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        del parameters, idempotency_key
        raise _DefectError

    monkeypatch.setattr(account_api.Orchestration, "submit", defect)

    response = checks.check_configuration({"branch": "main"})

    # The defect reaches the handler of unhandled errors, not the refusal of an unreachable orchestrator.
    assert response.json()["error"]["code"] == "service-unavailable"


# --- the limit of one account ----------------------------------------------------------------


@pytest.mark.parametrize("params", [{"branch": "main"}, {"destination": "true"}], ids=["branch", "destination"])
@pytest.mark.parametrize("route", ["configuration", "version"])
def test_a_check_past_the_limit_of_the_account_is_refused_and_changes_nothing(
    checks: Checks, route: str, params: dict[str, str]
) -> None:
    """The repeated checks replaced each other, but the flow run of each one still starts, so each one counts."""
    started = checks.fill(route)
    before = checks.stored()
    assert {state for _check_id, state, _failure in before} == {"queued", "failed"}

    refused = checks.ask(route, params)

    assert refused.status_code == 429
    assert refused.json() == {
        "error": {
            "code": "destination-check-limit",
            "message": (
                "this account already has 5 destination checks that have not ended (a replaced check counts until "
                "its flow run ends); wait for one to end, then start the check again"
            ),
            "status": 429,
            "run_id": None,
            "mutation_id": None,
            "details": {"limit": 5},
        }
    }
    assert [submitted["check_id"] for submitted in checks.submitted] == started
    assert checks.stored() == before
    assert checks.read(started[-1]).json()["state"] == "queued"


@pytest.mark.parametrize("command", ["check", "validate"])
def test_the_cli_prints_the_message_that_the_sync_api_answered(checks: Checks, tmp_path: Path, command: str) -> None:
    """The CLI rebuilds the message from the answer of the test API, because the client keeps no message text."""
    version = checks.version()
    checks.fill()
    answers: list[Response] = []

    def forward(request: httpx.Request) -> httpx.Response:
        answer = checks.api.client.request(
            request.method,
            request.url.path.removeprefix("/api"),
            headers=request.headers,
            params=dict(request.url.params),
            content=request.content,
        )
        answers.append(answer)
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)

    sync_configuration = tmp_path / "sync-configuration.yml"
    sync_configuration.write_text(json.dumps(_sync_configuration()), encoding="utf-8")
    subject = [str(sync_configuration)] if command == "check" else [version["config_id"], "1"]
    client = SyncClient("https://sync.test", ADMIN_TOKEN, transport=httpx.MockTransport(forward))

    result = CliRunner().invoke(app, ["configs", command, *subject, "--branch", "main"], obj={"client": client})

    assert result.exit_code == 1, result.output
    assert answers[-1].status_code == 429
    assert f"message: {answers[-1].json()['error']['message']}" in result.output.splitlines()


@pytest.mark.parametrize("route", ["configuration", "version"])
def test_a_validation_that_asks_for_no_destination_check_answers_at_the_limit(checks: Checks, route: str) -> None:
    checks.fill()
    assert checks.ask(route, {"branch": "main"}).status_code == 429

    assert checks.ask(route).status_code == 200
    assert checks.ask(route, {"destination": "false"}).status_code == 200


def test_the_checks_of_one_account_do_not_refuse_the_check_of_another(checks: Checks) -> None:
    checks.fill()

    assert checks.validate_version({"branch": "main"}).status_code == 429
    assert checks.validate_version({"branch": "main"}, token=checks.api.token("alice")).status_code == 202


def test_a_check_whose_submission_failed_does_not_count(checks: Checks, monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        del parameters, idempotency_key
        msg = "the orchestrator is down"
        raise ConnectionError(msg)

    with monkeypatch.context() as patcher:
        patcher.setattr(account_api.Orchestration, "submit", refuse)
        answers = [checks.validate_version({"branch": "main"}).status_code for _ in range(CHECK_ACCOUNT_LIMIT + 1)]

    assert answers == [503] * (CHECK_ACCOUNT_LIMIT + 1)
    assert checks.validate_version({"branch": "main"}).status_code == 202


def test_the_openapi_document_declares_the_refusal_at_the_limit(checks: Checks) -> None:
    paths = checks.api.client.get("/openapi.json").json()["paths"]

    for path in ("/configs/validate", "/configs/{config_id}/versions/{registry_version}/validate"):
        refusal = paths[path]["post"]["responses"]["429"]
        assert refusal["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/ErrorEnvelope"}
        assert "destination-check-limit" in refusal["description"]


# --- the state of a job ----------------------------------------------------------------------


def test_a_queued_check_says_whether_a_worker_was_seen(checks: Checks) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]

    body = checks.read(check_id).json()

    assert (body["state"], body["worker_seen"]) == ("queued", False)
    assert body["created_at"] is not None


def test_an_unknown_check_is_not_found(checks: Checks) -> None:
    response = checks.read("chk-" + "0" * 32)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "check-not-found"


def test_only_the_starter_or_an_administrator_reads_a_check(checks: Checks) -> None:
    alice = checks.api.token("alice")
    check_id = checks.check_configuration({"branch": "main"}, token=alice).json()["check_id"]
    checks.api.add("carol")
    for role in (Role.CONFIGURATION_MANAGER,):
        account = checks.api.store.lookup_account_by_name("carol")
        assert account is not None
        checks.api.store.set_account_role(account.account_id, role, granted=True)

    assert checks.read(check_id, token=alice).status_code == 200
    assert checks.read(check_id, token=ADMIN_TOKEN).status_code == 200
    other = checks.read(check_id, token=checks.api.token("carol"))
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "check-not-found"


def test_a_running_check_says_when_a_worker_took_it(checks: Checks) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    checks.claim(check_id, SecretStr("running-proof"))

    running = checks.read(check_id).json()

    assert running["state"] == "running"
    assert running["claimed_at"] is not None
    assert "worker_seen" not in running or running["worker_seen"] is None


def test_a_running_check_whose_claim_expired_reads_as_failed(checks: Checks) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    long_ago = datetime.now(UTC) - timedelta(seconds=CHECK_CLAIM_SECONDS + 60)
    assert checks.api.store.claim_destination_check(
        check_id, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=SecretStr("old-proof"), claimed_at=long_ago
    )

    expired = checks.read(check_id).json()

    assert (expired["state"], expired["failure"]) == ("failed", "check_expired")
    assert expired["message"]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert job.state == "failed"


def test_a_failed_check_holds_its_failure_type(checks: Checks) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    proof = SecretStr("failing-proof")
    checks.claim(check_id, proof)
    assert checks.api.store.finish_destination_check(
        check_id, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=proof, failure="adapter_unavailable"
    )

    body = checks.read(check_id).json()

    assert (body["state"], body["failure"]) == ("failed", "adapter_unavailable")
    assert "configuration_check" not in body or body["configuration_check"] is None


# --- the worker job and its result -----------------------------------------------------------


def test_a_done_version_check_shows_the_findings_of_the_synchronous_check(checks: Checks, reads: Reads) -> None:
    """SC-006: the result equals what the Sync API answered when it read the destination itself."""
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]

    checks.run_worker(check_id, SecretStr("version-proof"))
    body = checks.read(check_id).json()

    assert body["state"] == "done"
    assert reads.calls == [("main", _digest(DESTINATION_TOKEN))]
    version = checks.version()
    synchronous = configs.validate(
        config_id=version["config_id"],
        registry_version=version["registry_version"],
        projection=checks.api.store,
        destination_schema=DestinationSchemaOptions(
            branch="main", credential_values=lambda _n: {"token": DESTINATION_TOKEN}
        ),
        declarations=PACKAGED_DECLARATIONS,
    )
    result = body["version_check"]
    assert [(f["code"], f["location"]) for f in result["findings"]] == [
        (f.code, f.location) for f in synchronous.findings
    ]
    assert "destination-schema-mismatch" in _codes(result["findings"])
    assert result["destination_schema_fingerprint"] == synchronous.destination_schema_fingerprint
    assert result["total_findings"] == len(synchronous.findings)
    leaked = DESTINATION_TOKEN in checks.read(check_id).text
    assert not leaked


def test_a_done_configuration_check_holds_the_body_of_the_configuration_check(checks: Checks, reads: Reads) -> None:
    check_id = checks.check_configuration({"branch": "review"}).json()["check_id"]

    checks.run_worker(check_id, SecretStr("configuration-proof"))
    body = checks.read(check_id).json()

    result = body["configuration_check"]
    assert body["state"] == "done"
    assert result["destination_read"] == "read"
    assert result["declared_content"]["configuration"]["name"] == _sync_configuration()["configuration"]["name"]
    assert reads.calls == [("review", _digest(DESTINATION_TOKEN))]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert job.sync_configuration is None


def test_a_destination_outside_sync_is_read_through_the_loaded_adapter(
    checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}
    branches: list[str | None] = []

    class PeeringManagerAdapter:
        @classmethod
        def read_destination_schema(cls, sync_configuration: object, branch: str | None) -> dict[str, Any]:
            del sync_configuration
            branches.append(branch)
            return SNAPSHOT

    loads: list[str | None] = []

    def load(*_args: object, run_id: str | None, **_kwargs: object) -> object:
        loads.append(run_id)
        return SimpleNamespace(
            adapter_class=PeeringManagerAdapter,
            model_base=object,
            declaration=parse_declaration(json.dumps(destination_declaration()).encode()),
        )

    monkeypatch.setattr(destination_check_job, "load_destination_adapter", load)
    response = checks.check_configuration({"destination": "true"}, sync_configuration=data)
    assert response.status_code == 202, response.text
    check_id = response.json()["check_id"]
    assert branches == []

    checks.run_worker(check_id, SecretStr("external-proof"))
    body = checks.read(check_id).json()

    assert body["state"] == "done"
    assert body["configuration_check"]["destination_read"] == "read"
    assert branches == [None]
    assert loads == [None]


def test_an_adapter_that_cannot_be_loaded_fails_the_job(checks: Checks, monkeypatch: pytest.MonkeyPatch) -> None:
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}

    def refuse(*_args: object, **_kwargs: object) -> object:
        msg = "/secret/path/of/the/worker"
        raise ValueError(msg)

    monkeypatch.setattr(destination_check_job, "load_destination_adapter", refuse)
    check_id = checks.check_configuration({"destination": "true"}, sync_configuration=data).json()["check_id"]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None

    with pytest.raises(DestinationCheckFailedError) as failed:
        run_destination_check(
            checks.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[],
        )

    assert failed.value.failure == "adapter_unavailable"
    assert "/secret/path" not in str(failed.value)


def test_a_deleted_destination_credential_is_a_finding_as_before(checks: Checks, reads: Reads) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    proof = SecretStr("deleted-proof")
    checks.claim(check_id, proof)

    def release(_check: str, _flow_run: str) -> dict[str, ReleasedBlock]:
        raise CredentialUnavailableError(_RELEASE_REFUSED, code="credential-not-found")

    result = run_destination_check(
        checks.api.store,
        job,
        flow_run_id=FLOW_RUN_ID,
        scratch=Path("/nonexistent"),
        settings=cast("Any", None),
        secrets=[],
        release=release,
    )

    assert reads.calls == []
    read_failed = [f for f in result["findings"] if f["code"] == "destination-schema-read-failed"]
    assert len(read_failed) == 1
    assert "credentials" in read_failed[0]["message"]


def test_a_refused_claim_fails_the_job_with_credential_unavailable(checks: Checks, reads: Reads) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None

    def release(_check: str, _flow_run: str) -> dict[str, ReleasedBlock]:
        raise CredentialUnavailableError(_RELEASE_REFUSED, code="claim-proof-refused")

    with pytest.raises(DestinationCheckFailedError) as failed:
        run_destination_check(
            checks.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[],
            release=release,
        )

    assert failed.value.failure == "credential_unavailable"
    assert reads.calls == []


# --- the release of the destination credential to the claim ----------------------------------


def test_the_claim_receives_only_the_destination_credential(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("release-proof")
    checks.claim(check_id, proof)

    response = checks.release(check_id, proof)

    assert response.status_code == 200, response.json()["error"]["code"]
    blocks = response.json()["blocks"]
    assert sorted(blocks) == ["destination"]
    assert blocks["destination"]["name"] == DESTINATION_CREDENTIAL
    assert _digest(blocks["destination"]["fields"]["token"]) == _digest(DESTINATION_TOKEN)
    source_released = SOURCE_TOKEN in response.text
    assert not source_released


def test_the_release_is_refused_without_the_proof_of_the_claim(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    checks.claim(check_id, SecretStr("the-right-proof"))

    for proof in (None, SecretStr("another-proof")):
        response = checks.release(check_id, proof)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "claim-proof-refused"
        leaked = DESTINATION_TOKEN in response.text
        assert not leaked


def test_the_release_is_refused_to_a_check_that_no_worker_claimed(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]

    response = checks.release(check_id, SecretStr("unclaimed-proof"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "claim-proof-refused"


def test_the_proof_of_one_check_releases_nothing_for_another(checks: Checks) -> None:
    first = checks.validate_version({"branch": "main"}).json()["check_id"]
    second = checks.check_configuration({"branch": "main"}).json()["check_id"]
    first_proof = SecretStr("first-proof")
    checks.claim(first, first_proof)
    checks.claim(second, SecretStr("second-proof"))

    response = checks.release(second, first_proof)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "claim-proof-refused"


def test_the_release_is_refused_after_the_claim_expired(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("expiring-proof")
    # The service answers at the time of its clock; the claim ended before it.
    claimed_at = checks.api.clock() - timedelta(seconds=CHECK_CLAIM_SECONDS + 1)
    assert checks.api.store.claim_destination_check(
        check_id, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=proof, claimed_at=claimed_at
    )

    response = checks.release(check_id, proof)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "claim-proof-refused"
    leaked = DESTINATION_TOKEN in response.text
    assert not leaked


def test_an_unknown_check_releases_nothing(checks: Checks) -> None:
    response = checks.release("chk-" + "1" * 32, SecretStr("any-proof"))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "check-not-found"


def test_only_the_worker_account_may_ask_for_the_credential_of_a_check(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("worker-only-proof")
    checks.claim(check_id, proof)

    response = checks.release(check_id, proof, token=ADMIN_TOKEN)

    assert response.status_code == 403
    leaked = DESTINATION_TOKEN in response.text
    assert not leaked


def test_a_release_to_a_check_writes_one_event_with_names_and_no_value(checks: Checks) -> None:
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("audited-proof")
    checks.claim(check_id, proof)

    assert checks.release(check_id, proof).status_code == 200

    events = [event for event in checks.api.events() if event.event_type == RELEASED]
    assert len(events) == 1
    event = events[0]
    assert event.run_id is None
    assert event.operation == "credential-release-destination-check"
    assert event.config_id == checks.version()["config_id"]
    assert {(item.kind, item.id) for item in event.related if item.kind == "credential"} == {
        ("credential", DESTINATION_CREDENTIAL)
    }
    assert event.details is not None
    assert event.details.revision == 1
    leaked = DESTINATION_TOKEN in event.model_dump_json()
    assert not leaked


def test_the_release_event_has_the_time_of_the_claim_check_that_commits_it(
    checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final claim check and the release event read the clock once, so an advancing clock gives one time."""
    check_id = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("one-clock-proof")
    checks.claim(check_id, proof)

    def advancing(clock: Clock) -> datetime:
        clock.now += timedelta(milliseconds=1)
        return clock.now

    # Every reading of the service clock is one millisecond later than the one before.
    monkeypatch.setattr(type(checks.api.clock), "__call__", advancing)
    authorize = checks.api.store.authorize_destination_check_release
    committed: list[tuple[datetime, datetime]] = []

    def spy(check_id: str, **kwargs: object) -> object:
        event = kwargs.get("event")
        if isinstance(event, AuditEvent):
            committed.append((cast("datetime", kwargs["now"]), event.created_at))
        return authorize(check_id, **cast("Any", kwargs))

    monkeypatch.setattr(checks.api.store, "authorize_destination_check_release", spy)

    assert checks.release(check_id, proof).status_code == 200

    assert len(committed) == 1
    claim_checked_at, event_created_at = committed[0]
    assert claim_checked_at == event_created_at


# --- the `destination-check` stage of the service flow ---------------------------------------


@pytest.fixture
def flow_worker(checks: Checks, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Run the stage in this process: the worker identity checks pass, the store is the test API's."""
    from infrahub_sync.service import flow as service_flow

    monkeypatch.setenv("PREFECT__WORKER_ID", WORKER_ID)
    monkeypatch.setattr(service_flow, "_runtime", lambda: checks.api.store)
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (service_flow.logger, False))
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: FLOW_RUN_ID)
    monkeypatch.setattr(service_flow, "_require_current_worker_identity", lambda *_args: None)
    monkeypatch.setattr(service_flow, "_adapter_load_settings", lambda: cast("Any", None))
    monkeypatch.setattr(service_flow, "with_stored_source_install", lambda settings: settings)
    return service_flow


def test_the_stage_claims_the_job_and_records_its_result(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    seen: list[str | None] = []

    def run(projection: object, job: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        del projection, kwargs
        seen.append(job.state)
        return {"findings": [], "destination_read": "read", "destination_schema_fingerprint": None}

    monkeypatch.setattr(flow_worker, "run_destination_check", run)

    outcome = flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    assert outcome == {"check_id": check_id, "state": "done"}
    assert seen == ["running"]
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert (job.state, job.claiming_worker_id, job.flow_run_id) == ("done", WORKER_ID, FLOW_RUN_ID)


@pytest.mark.parametrize(
    ("kind", "logged"),
    [("configuration", "destination read not_read"), ("version", None)],
)
def test_the_stage_logs_the_destination_read_only_when_the_result_has_it(  # noqa: PLR0913, PLR0917 - the fixtures and cases
    checks: Checks,
    flow_worker: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str,
    logged: str | None,
) -> None:
    """A version check has no destination read outcome: its line does not invent one."""
    queued = (
        checks.check_configuration({"branch": "main"})
        if kind == "configuration"
        else checks.validate_version({"branch": "main"})
    )
    check_id = queued.json()["check_id"]
    result: dict[str, Any] = {"findings": [], "destination_schema_fingerprint": None}
    if kind == "configuration":
        result["destination_read"] = "not_read"
    monkeypatch.setattr(flow_worker, "run_destination_check", lambda *_args, **_kwargs: result)

    with caplog.at_level(logging.INFO):
        flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    (line,) = [
        record.getMessage() for record in caplog.records if f"destination check {check_id} done" in record.getMessage()
    ]
    if logged is None:
        assert "destination read" not in line
    else:
        assert logged in line


def test_the_stage_records_the_failure_type_of_a_check_that_cannot_give_a_result(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]

    def run(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise DestinationCheckFailedError(cast("Any", "adapter_unavailable"))

    monkeypatch.setattr(flow_worker, "run_destination_check", run)

    outcome = flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    assert outcome.is_failed()
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert (job.state, job.failure) == ("failed", "adapter_unavailable")


def test_an_unexpected_error_fails_the_job_without_its_text(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]

    def run(*_args: object, **_kwargs: object) -> dict[str, Any]:
        msg = f"the destination answered {DESTINATION_TOKEN}"
        raise RuntimeError(msg)

    monkeypatch.setattr(flow_worker, "run_destination_check", run)

    outcome = flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    assert outcome.is_failed()
    leaked = DESTINATION_TOKEN in str(outcome.message)
    assert not leaked
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert (job.state, job.failure) == ("failed", "internal_error")


def test_a_job_that_is_not_queued_is_not_checked_again(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    checks.claim(check_id, SecretStr("first-worker-proof"))
    called: list[object] = []
    monkeypatch.setattr(flow_worker, "run_destination_check", lambda *args, **_kwargs: called.append(args))

    outcome = flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    assert outcome.is_failed()
    assert called == []


def test_the_flow_run_of_a_check_that_was_replaced_before_its_claim_frees_its_place(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = checks.fill()[0]
    called: list[object] = []
    monkeypatch.setattr(flow_worker, "run_destination_check", lambda *args, **_kwargs: called.append(args))
    assert checks.validate_version({"branch": "main"}).status_code == 429

    outcome = flow_worker._destination_check(first, "destination-check", run_id=None, schedule_id=None, secrets=[])

    assert outcome.is_failed()
    assert called == []
    assert checks.read(first).json()["failure"] == "replaced"
    assert checks.validate_version({"branch": "main"}).status_code == 202
    # One flow run ended, so one more check is accepted, and not two.
    assert checks.validate_version({"branch": "main"}).status_code == 429


def test_the_flow_run_of_a_check_that_is_replaced_during_its_read_frees_its_place(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = checks.validate_version({"branch": "main"}).json()["check_id"]
    during_the_read: list[int] = []

    def run(*_args: object, **_kwargs: object) -> dict[str, Any]:
        during_the_read.extend(
            checks.validate_version({"branch": "main"}).status_code for _ in range(CHECK_ACCOUNT_LIMIT)
        )
        return {"findings": [], "destination_read": "read", "destination_schema_fingerprint": None}

    monkeypatch.setattr(flow_worker, "run_destination_check", run)

    outcome = flow_worker._destination_check(first, "destination-check", run_id=None, schedule_id=None, secrets=[])

    # The first check was replaced while its flow run read, and counted until the flow run ended.
    assert during_the_read == [202] * (CHECK_ACCOUNT_LIMIT - 1) + [429]
    assert outcome.is_failed()
    assert checks.read(first).json()["failure"] == "replaced"
    assert checks.validate_version({"branch": "main"}).status_code == 202


def test_a_flow_run_of_a_check_with_a_run_is_refused(checks: Checks, flow_worker: ModuleType) -> None:
    del checks
    outcome = flow_worker._destination_check(
        "chk-" + "2" * 32, "destination-check", run_id="run-1", schedule_id=None, secrets=[]
    )

    assert outcome.is_failed()


def test_the_stage_redacts_the_secrets_of_the_worker_environment(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finding that repeats a secret of the worker's environment is stored redacted, as a run's would be."""
    environment_secret = "worker-environment-marker-token-5b2e"  # noqa: S105 - a test value, not a secret.
    monkeypatch.setenv("INFRAHUB_API_TOKEN", environment_secret)
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]

    def run(projection: object, job: Any, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
        del projection, job
        finding = ValidationFinding(
            code="destination-schema-read-failed",
            severity="error",
            location="/configuration/destination",
            message=f"the destination refused the token {environment_secret}",
        )
        return {"findings": [configs.redact_finding(finding, kwargs["secrets"]).model_dump(mode="json")]}

    monkeypatch.setattr(flow_worker, "run_destination_check", run)

    flow_worker._destination_check(check_id, "destination-check", run_id=None, schedule_id=None, secrets=[])

    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert job.state == "done"
    stored = environment_secret in json.dumps(job.result)
    assert not stored


@pytest.fixture
def prefect_harness(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Run flows against a throwaway Prefect backend, with Prefect's files in a temporary home."""
    from prefect.testing.utilities import prefect_test_harness

    home = tmp_path_factory.mktemp("prefect-home")
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setenv("PREFECT_HOME", str(home))
        patcher.setenv("PREFECT_LOCAL_STORAGE_PATH", str(home / "storage"))
        with prefect_test_harness():
            yield


@pytest.mark.usefixtures("prefect_harness")
def test_the_service_flow_runs_a_destination_check_from_its_parameters(
    checks: Checks, flow_worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flow entry accepts the stage `destination-check` and `check_id`, as the Sync API submits them."""
    check_id = checks.check_configuration({"branch": "main"}).json()["check_id"]
    monkeypatch.setattr(
        flow_worker,
        "run_destination_check",
        lambda *_args, **_kwargs: {"findings": [], "destination_read": "read"},
    )
    # Inside a Prefect flow run the identifier comes from Prefect; the worker identity check stays patched.
    monkeypatch.setattr(flow_worker, "_prefect_flow_run_id", lambda: FLOW_RUN_ID)

    state = flow_worker.service_sync_run(
        stage="destination-check", check_id=check_id, configuration_name="inventory", return_state=True
    )

    assert state.is_completed(), state.message
    assert state.result() == {"check_id": check_id, "state": "done"}
    job = checks.api.store.read_destination_check(check_id)
    assert job is not None
    assert job.state == "done"


@pytest.mark.usefixtures("prefect_harness")
def test_the_service_flow_refuses_a_destination_check_without_its_identifier(flow_worker: ModuleType) -> None:
    state = flow_worker.service_sync_run(stage="destination-check", return_state=True)

    assert state.is_failed()


def test_a_new_check_replaces_the_earlier_check_and_its_worker_gets_no_credential(checks: Checks) -> None:
    """Decided 2026-12-08: a new check of the same person for the same version replaces the open one."""
    first = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("first-check-proof")
    checks.claim(first, proof)
    unclaimed = checks.validate_version({"branch": "main"}).json()["check_id"]

    latest = checks.validate_version({"branch": "review"}).json()["check_id"]

    for replaced in (first, unclaimed):
        body = checks.read(replaced).json()
        assert (body["state"], body["failure"]) == ("failed", "replaced")
        assert body["message"]
    assert checks.read(latest).json()["state"] == "queued"
    refused = checks.release(first, proof)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "claim-proof-refused"
    leaked = DESTINATION_TOKEN in refused.text
    assert not leaked
    assert not checks.api.store.claim_destination_check(
        unclaimed, worker_id=WORKER_ID, flow_run_id="flow-late", proof=SecretStr("late-proof")
    )


def test_a_replaced_check_stops_at_its_credential_and_records_nothing(checks: Checks, reads: Reads) -> None:
    first = checks.validate_version({"branch": "main"}).json()["check_id"]
    proof = SecretStr("stopping-proof")
    checks.claim(first, proof)
    job = checks.api.store.read_destination_check(first)
    assert job is not None
    checks.validate_version({"branch": "main"})

    def release(released: str, flow_run_id: str) -> dict[str, ReleasedBlock]:
        del flow_run_id
        response = checks.release(released, proof)
        raise CredentialUnavailableError(_RELEASE_REFUSED, code=response.json()["error"]["code"])

    with pytest.raises(DestinationCheckFailedError) as failed:
        run_destination_check(
            checks.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[],
            release=release,
        )

    assert failed.value.failure == "credential_unavailable"
    assert reads.calls == []
    assert not checks.api.store.finish_destination_check(
        first, worker_id=WORKER_ID, flow_run_id=FLOW_RUN_ID, proof=proof, failure="credential_unavailable"
    )
    stored = checks.api.store.read_destination_check(first)
    assert stored is not None
    assert (stored.state, stored.failure) == ("failed", "replaced")


def test_a_version_whose_destination_version_has_no_destination_role_ends_the_job_with_its_finding(
    checks: Checks,
) -> None:
    """The job reports `adapter-role-mismatch`, a finding of the answer `202`, not only `adapter_unavailable`.

    An unregistered sync configuration with an error finding is refused before any job is queued; a registered
    version is queued with its findings, and the active destination version can no longer be loaded.
    """
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}
    registered = checks.api.client.post(
        "/configs",
        headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": "register-role-mismatch"},
        json={"configuration": data, "reason": "register"},
    )
    assert registered.status_code == 201, registered.text
    version = registered.json()["version"]
    install_peeringmanager(checks.api.store, source_only_declaration())
    queued = checks.api.client.post(
        f"/configs/{version['config_id']}/versions/{version['registry_version']}/validate",
        headers=bearer(ADMIN_TOKEN),
        params={"destination": "true"},
    ).json()
    assert "adapter-role-mismatch" in _codes(queued["findings"])

    checks.run_worker(queued["check_id"], SecretStr("role-proof"))
    body = checks.read(queued["check_id"]).json()

    assert body["state"] == "done"
    assert "adapter-role-mismatch" in _codes(body["version_check"]["findings"])


def test_an_adapter_that_cannot_be_loaded_still_fails_a_job_without_an_error_finding(
    checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}

    def refuse(*_args: object, **_kwargs: object) -> object:
        msg = "the adapter cannot be loaded"
        raise ValueError(msg)

    monkeypatch.setattr(destination_check_job, "load_destination_adapter", refuse)
    queued = checks.check_configuration({"destination": "true"}, sync_configuration=data).json()
    assert not [finding for finding in queued["findings"] if finding["severity"] == "error"]
    job = checks.api.store.read_destination_check(queued["check_id"])
    assert job is not None

    with pytest.raises(DestinationCheckFailedError) as failed:
        run_destination_check(
            checks.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[],
        )

    assert failed.value.failure == "adapter_unavailable"


def test_a_check_that_cannot_run_after_a_failed_load_keeps_the_failure_of_the_load(
    checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_samples(checks.api.store, "1.1.0")
    install_peeringmanager(checks.api.store)
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {"name": PEERINGMANAGER, "settings": {"url": "https://pm.example"}}
    queued = checks.check_configuration({"destination": "true"}, sync_configuration=data).json()
    job = checks.api.store.read_destination_check(queued["check_id"])
    assert job is not None

    def refuse_load(*_args: object, **_kwargs: object) -> object:
        msg = "the adapter cannot be loaded"
        raise ValueError(msg)

    def refuse_check(**_kwargs: object) -> object:
        raise configs.ConfigsInternalError

    monkeypatch.setattr(destination_check_job, "load_destination_adapter", refuse_load)
    monkeypatch.setattr(destination_check_job.configs, "check_configuration", refuse_check)

    with pytest.raises(DestinationCheckFailedError) as failed:
        run_destination_check(
            checks.api.store,
            job,
            flow_run_id=FLOW_RUN_ID,
            scratch=Path("/nonexistent"),
            settings=cast("Any", None),
            secrets=[],
        )

    assert failed.value.failure == "adapter_unavailable"
