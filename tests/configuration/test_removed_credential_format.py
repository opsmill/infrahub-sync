"""The removed credential format: the ``credentials`` block and ``$credential`` references (spec 027, FR-021).

A sync configuration in that format is refused when it is parsed, with a message that names
``credential: <name>``. A version that was stored before the removal is refused when a run of it
starts, and by the worker route that releases stored credential values, with the code
``credential-format-removed`` and a message that says to register a new version.

The refusals name no reference, no provider and no identifier of the refused sync configuration.
"""

from __future__ import annotations

import copy
import sqlite3
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from infrahub_sync.configuration import (
    SyncConfiguration,
    SyncConfigurationParseError,
    parse_stored_sync_configuration,
    parse_sync_configuration,
)
from infrahub_sync.configuration.models import RemovedCredentialFormatError
from tests.configuration.validation_configurations import (
    configuration_data,
    credential_configuration_data,
    sync_configuration,
)
from tests.helpers.removed_credential_format import (
    REMOVED_IDENTIFIER,
    REMOVED_REFERENCE_NAME,
    earlier_build_checksum,
    earlier_build_content,
    removed_format_content,
    store_as_the_earlier_build,
    store_in_removed_format,
)

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

REFERENCE_NAME = REMOVED_REFERENCE_NAME
IDENTIFIER = REMOVED_IDENTIFIER
NAMES_THE_NEW_FORMAT = "credential: <name>"
FORMAT_REMOVED = "credential-format-removed"
WORKER_TOKEN = "worker-token-of-the-environment-1"  # noqa: S105 - a test value, not a secret.


def _with_credentials_block(block: dict[str, Any]) -> dict[str, Any]:
    data = credential_configuration_data()
    data["credentials"] = block
    return data


def _with_reference_in_settings() -> dict[str, Any]:
    data = credential_configuration_data()
    del data["configuration"]["source"]["credential"]
    data["configuration"]["source"]["settings"]["token"] = {"$credential": REFERENCE_NAME}
    return data


def _with_nested_reference() -> dict[str, Any]:
    data = credential_configuration_data()
    data["configuration"]["source"]["settings"]["params"] = {"filters": [{"value": {"$credential": REFERENCE_NAME}}]}
    return data


def _old_format() -> dict[str, Any]:
    """Return a sync configuration as a version stored before the removal declares it."""
    return removed_format_content(credential_configuration_data())


REMOVED_FORMAT_CONFIGURATIONS = {
    "credentials-block": lambda: _with_credentials_block(
        {REFERENCE_NAME: {"provider": "env", "identifier": IDENTIFIER}}
    ),
    "empty-credentials-block": lambda: _with_credentials_block({}),
    "reference-in-a-credential-setting": _with_reference_in_settings,
    "reference-nested-in-a-setting": _with_nested_reference,
    "block-and-references": _old_format,
}


@pytest.mark.parametrize("case", sorted(REMOVED_FORMAT_CONFIGURATIONS))
def test_a_configuration_in_the_removed_format_is_refused_at_parse_time(case: str) -> None:
    data = REMOVED_FORMAT_CONFIGURATIONS[case]()

    with pytest.raises(RemovedCredentialFormatError) as refused:
        parse_sync_configuration(data)

    message = str(refused.value)
    assert NAMES_THE_NEW_FORMAT in message
    assert REFERENCE_NAME not in message
    assert IDENTIFIER not in message
    assert isinstance(refused.value, SyncConfigurationParseError)


def test_the_refusal_names_the_credentials_block_and_the_references_it_found() -> None:
    with pytest.raises(RemovedCredentialFormatError) as block:
        parse_sync_configuration(_with_credentials_block({}))
    with pytest.raises(RemovedCredentialFormatError) as reference:
        parse_sync_configuration(_with_reference_in_settings())
    with pytest.raises(RemovedCredentialFormatError) as both:
        parse_sync_configuration(_old_format())

    assert "`credentials` block" in str(block.value)
    assert "$credential" not in str(block.value)
    assert "`$credential` references" in str(reference.value)
    assert "`credentials` block" not in str(reference.value)
    assert "`credentials` block" in str(both.value)
    assert "`$credential` references" in str(both.value)


@pytest.mark.parametrize("case", sorted(REMOVED_FORMAT_CONFIGURATIONS))
def test_the_configuration_model_refuses_the_removed_format_without_the_parse_function(case: str) -> None:
    with pytest.raises(ValidationError) as refused:
        SyncConfiguration.model_validate(REMOVED_FORMAT_CONFIGURATIONS[case]())

    assert refused.value.error_count() == 1
    rendered = str(refused.value.errors(include_input=False, include_url=False))
    assert REFERENCE_NAME not in rendered
    assert IDENTIFIER not in rendered


def test_the_removed_format_is_reported_before_every_other_defect_of_the_configuration() -> None:
    data = _old_format()
    data["configuration"]["unknown_field"] = True
    data["unknown_root_field"] = True

    with pytest.raises(RemovedCredentialFormatError) as refused:
        parse_sync_configuration(data)

    assert "unknown" not in str(refused.value)


def test_a_configuration_that_names_stored_credentials_is_parsed_and_declares_no_credentials_block() -> None:
    sync_configuration = parse_sync_configuration(credential_configuration_data())

    assert "credentials" not in sync_configuration.declared_content()
    assert not hasattr(sync_configuration, "credentials")


def test_a_setting_value_that_only_looks_like_a_reference_name_is_not_the_removed_format() -> None:
    data = credential_configuration_data()
    data["configuration"]["source"]["settings"]["params"] = {"note": "$credential", "credentials": "credentials"}

    sync_configuration = parse_sync_configuration(copy.deepcopy(data))

    assert sync_configuration.configuration.source.settings is not None


# ----------------------------------------------------------------------
# Reading a stored version: an empty `credentials` block is ignored
# ----------------------------------------------------------------------


def test_a_stored_version_with_an_empty_credentials_block_is_read_and_keeps_its_checksum() -> None:
    """The build before the removal wrote ``"credentials": {}`` into every version (overnight log A3)."""
    declared = sync_configuration().declared_content()

    stored = parse_stored_sync_configuration(earlier_build_content(declared))

    assert stored.sync_configuration == sync_configuration()
    assert stored.checksum == earlier_build_checksum(declared)
    assert stored.checksum != stored.sync_configuration.checksum()


# The declared content and the checksum that the build before spec 027 (commit 1dc5e204) stored for
# one sync configuration, written by that build's own `declared_content()` and `checksum()`.
EARLIER_BUILD_STORED_CONTENT: dict[str, Any] = {
    "configuration": {
        "destination": {"name": "infrahub", "settings": {"url": "http://infrahub.example"}},
        "diffsync_flags": [],
        "incremental": None,
        "name": "from-netbox",
        "order": ["BuiltinTag"],
        "schema_mapping": [
            {
                "fields": [{"mapping": "name", "name": "name", "reference": None, "static": None}],
                "filters": None,
                "identifiers": ["name"],
                "mapping": "extras.tags",
                "name": "BuiltinTag",
                "transforms": None,
            }
        ],
        "source": {"name": "netbox", "settings": {"url": "http://netbox.example"}},
        "store": None,
    },
    "credentials": {},
    "format_version": 1,
    "omissions": [],
    "configuration_metadata": {"adapter_api_version": 1},
}
EARLIER_BUILD_STORED_CHECKSUM = "3554593c97ead43781b6d245c04bce88ee73dc1398903620e980714e6bfdf795"


def test_a_version_that_the_earlier_build_stored_keeps_the_checksum_that_build_wrote() -> None:
    """The stored checksum is the one of the earlier build, not one that this build computes again."""
    stored = parse_stored_sync_configuration(copy.deepcopy(EARLIER_BUILD_STORED_CONTENT))

    assert stored.checksum == EARLIER_BUILD_STORED_CHECKSUM
    assert stored.sync_configuration.checksum() != EARLIER_BUILD_STORED_CHECKSUM
    assert {**stored.sync_configuration.declared_content(), "credentials": {}} == EARLIER_BUILD_STORED_CONTENT


def test_a_stored_version_without_a_credentials_block_keeps_the_checksum_of_its_configuration() -> None:
    declared = credential_configuration_data()

    stored = parse_stored_sync_configuration(declared)

    assert stored.checksum == stored.sync_configuration.checksum() == parse_sync_configuration(declared).checksum()


STORED_VERSIONS_STILL_REFUSED = {
    **{case: build for case, build in REMOVED_FORMAT_CONFIGURATIONS.items() if case != "empty-credentials-block"},
    "empty-block-and-a-reference": lambda: {**_with_reference_in_settings(), "credentials": {}},
    "null-credentials-block": lambda: _with_credentials_block(None),  # ty: ignore[invalid-argument-type] - TODO: content that no build wrote.
    "list-as-credentials-block": lambda: _with_credentials_block([]),  # ty: ignore[invalid-argument-type] - TODO: content that no build wrote.
}


@pytest.mark.parametrize("case", sorted(STORED_VERSIONS_STILL_REFUSED))
def test_a_stored_version_that_uses_the_removed_format_is_still_refused(case: str) -> None:
    with pytest.raises(RemovedCredentialFormatError) as refused:
        parse_stored_sync_configuration(STORED_VERSIONS_STILL_REFUSED[case]())

    assert NAMES_THE_NEW_FORMAT in str(refused.value)
    assert REFERENCE_NAME not in str(refused.value)
    assert IDENTIFIER not in str(refused.value)


def test_a_stored_version_that_is_not_a_configuration_is_refused_as_any_other_content() -> None:
    with pytest.raises(SyncConfigurationParseError) as refused:
        parse_stored_sync_configuration({"credentials": {}, "format_version": 1})

    assert not isinstance(refused.value, RemovedCredentialFormatError)


# ----------------------------------------------------------------------
# A version stored before the removal
# ----------------------------------------------------------------------


class _StoredOldVersion:
    """The Sync API with one registered version whose stored content is rewritten to the removed format."""

    def __init__(self, api: Any, tmp_path: Path) -> None:  # noqa: ANN401 - the API of the service tests, imported only where the service is installed.
        self.api = api
        self._tmp_path = tmp_path
        self.version: dict[str, Any] = {}
        self._requests = 0

    def register(self) -> None:
        from tests.helpers.stored_credentials import create_stored_credential
        from tests.service.account_api import ADMIN_TOKEN, bearer

        data = credential_configuration_data()
        for block in ("source", "destination"):
            create_stored_credential(
                self.api.store, data["configuration"][block]["credential"], {"token": f"marker-value-of-{block}"}
            )
        registered = self.api.client.post(
            "/configs",
            headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": "register-before-the-removal"},
            json={"configuration": data, "reason": "register"},
        )
        assert registered.status_code == 201, registered.json()["error"]["code"]
        self.version = registered.json()["version"]

    def rewrite_to_the_removed_format(self) -> None:
        """Store the content of the version as a release before the removal wrote it."""
        store_in_removed_format(
            self._tmp_path, self.version["config_id"], self.version["registry_version"], credential_configuration_data()
        )

    def execute(self, statement: str, values: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        databases = sorted(self._tmp_path.rglob("*.sqlite3"))
        assert len(databases) == 1
        with sqlite3.connect(databases[0]) as connection:
            return connection.execute(statement, values).fetchall()

    def start(self, operation: str) -> Response:
        from tests.service.account_api import ADMIN_TOKEN, bearer

        self._requests += 1
        return self.api.client.post(
            "/runs",
            headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": f"start-{operation}-{self._requests}"},
            json={
                "operation": operation,
                "config_id": self.version["config_id"],
                "registry_version": self.version["registry_version"],
                "reason": "start a run of a version stored before the removal",
                "confirm_writes": True,
            },
        )

    def run_count(self) -> int:
        return int(self.execute("SELECT COUNT(*) FROM product_runs")[0][0])


@pytest.fixture
def stored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StoredOldVersion:
    """Build the Sync API; skipped where the service is not installed (Python 3.10, base install)."""
    pytest.importorskip("fastapi")
    pytest.importorskip("prefect")
    pytest.importorskip("cryptography")
    from infrahub_sync.service.auth import apply_worker_account
    from infrahub_sync.service.orchestration import Submission
    from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY
    from tests.service import account_api

    flow_runs = iter(range(1_000))

    async def submit(  # noqa: RUF029 - it replaces an asynchronous method.
        _self: object, parameters: dict[str, object], *, idempotency_key: str
    ) -> Submission:
        del parameters, idempotency_key
        return Submission(flow_run_id=f"flow-run-{next(flow_runs)}", state="pending")

    monkeypatch.setattr(account_api.Orchestration, "submit", submit)
    api = account_api.build_account_api(tmp_path, monkeypatch, credential_key=TEST_ENCRYPTION_KEY)
    apply_worker_account(api.store, WORKER_TOKEN)
    version = _StoredOldVersion(api, tmp_path)
    version.register()
    return version


def _format_removed(response: Response) -> dict[str, Any]:
    """Check the refusal, and that it says what to do and names nothing of the refused sync configuration."""
    assert response.status_code == 422, response.json()["error"]["code"]
    error = response.json()["error"]
    assert error["code"] == FORMAT_REMOVED
    assert "register a new version" in error["message"]
    assert NAMES_THE_NEW_FORMAT in error["message"]
    assert REFERENCE_NAME not in response.text
    assert IDENTIFIER not in response.text
    return error


@pytest.mark.parametrize("operation", ["plan", "sync"])
def test_a_run_of_a_version_stored_in_the_removed_format_is_refused_before_it_starts(
    stored: _StoredOldVersion, operation: str
) -> None:
    stored.rewrite_to_the_removed_format()

    response = stored.start(operation)

    _format_removed(response)
    assert stored.run_count() == 0


def test_a_registration_in_the_removed_format_is_refused_with_its_reason(stored: _StoredOldVersion) -> None:
    from tests.service.account_api import ADMIN_TOKEN, bearer

    response = stored.api.client.post(
        "/configs",
        headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": "register-the-removed-format"},
        json={"configuration": _old_format(), "reason": "register a sync configuration in the removed format"},
    )

    assert response.status_code == 422, response.json()["error"]["code"]
    error = response.json()["error"]
    assert (error["code"], error["reason"]) == ("configs-validation", FORMAT_REMOVED)
    assert NAMES_THE_NEW_FORMAT in error["message"]
    assert REFERENCE_NAME not in response.text
    assert IDENTIFIER not in response.text


def test_the_validation_of_a_version_stored_in_the_removed_format_is_refused_with_its_reason(
    stored: _StoredOldVersion,
) -> None:
    from tests.service.account_api import ADMIN_TOKEN, bearer

    stored.rewrite_to_the_removed_format()

    response = stored.api.client.post(
        f"/configs/{stored.version['config_id']}/versions/{stored.version['registry_version']}/validate",
        headers=bearer(ADMIN_TOKEN),
    )

    assert response.status_code == 422, response.json()["error"]["code"]
    assert response.json()["error"]["reason"] == FORMAT_REMOVED
    assert REFERENCE_NAME not in response.text
    assert IDENTIFIER not in response.text


def test_the_worker_route_refuses_a_run_whose_stored_version_is_in_the_removed_format(
    stored: _StoredOldVersion,
) -> None:

    accepted = stored.start("plan")
    assert accepted.status_code in {200, 201, 202}, accepted.json()["error"]["code"]
    run_id = accepted.json()["run"]["run_id"]
    run = stored.api.store.lookup_run(run_id).value
    assert run is not None
    flow_run_id = run.prefect_executions[-1].flow_run_id
    assert stored.api.store.claim_execution(
        run_id, flow_run_id, worker_id=str(uuid4()), proof=stored.api.proof(flow_run_id)
    )
    stored.rewrite_to_the_removed_format()

    response = stored.api.client.post(
        f"/worker/runs/{run_id}/credentials",
        headers=stored.api.worker_headers(WORKER_TOKEN, flow_run_id),
        json={"flow_run_id": flow_run_id},
    )

    _format_removed(response)
    assert "marker-value-of-" not in response.text
    assert stored.api.store.credential_uses(run_id) == ()


def test_a_scheduled_start_of_a_version_stored_in_the_removed_format_is_refused(stored: _StoredOldVersion) -> None:
    from types import SimpleNamespace

    from infrahub_sync.service import schedule_admission

    stored.rewrite_to_the_removed_format()
    schedule = SimpleNamespace(
        config_id=stored.version["config_id"],
        registry_version=stored.version["registry_version"],
        write_target="direct",
    )

    refused = schedule_admission._runnable_version(stored.api.store, schedule)  # ty: ignore[invalid-argument-type] - TODO: a stand-in for the schedule record; the function reads three attributes.

    assert refused == FORMAT_REMOVED


READ_ROUTES = [
    "/configs",
    "/configs/{config_id}",
    "/configs/{config_id}/versions",
    "/configs/{config_id}/versions/{registry_version}",
    "/runs",
    "/runs?config_id={config_id}",
    "/runs/{run_id}",
    "/runs/{run_id}/results",
    "/runs/{run_id}/artifacts",
    "/runs/{run_id}/artifacts/{artifact_id}",
    "/runs/{run_id}/logs",
]


@pytest.mark.parametrize("route", READ_ROUTES)
def test_the_history_of_a_version_stored_in_the_removed_format_stays_visible(
    stored: _StoredOldVersion, route: str
) -> None:
    """A refused version keeps its runs, their results and their artifacts (overnight log A3)."""
    from tests.service.account_api import ADMIN_TOKEN, bearer

    accepted = stored.start("plan")
    assert accepted.status_code in {200, 201, 202}, accepted.json()["error"]["code"]
    run_id = accepted.json()["run"]["run_id"]
    stored.api.store.publish_artifact(
        run_id, artifact_id="history-marker", kind="report", media_type="application/json", data=b"{}"
    )
    stored.rewrite_to_the_removed_format()

    response = stored.api.client.get(
        route.format(run_id=run_id, artifact_id="history-marker", **stored.version), headers=bearer(ADMIN_TOKEN)
    )

    assert response.status_code == 200, response.text[:200]
    if route.endswith("{registry_version}"):
        # The stored content is shown as it is; only a run of it is refused.
        assert "credentials" in response.json()["declared_content"]


# ----------------------------------------------------------------------
# A version that the earlier build stored with an empty `credentials` block
# ----------------------------------------------------------------------


@pytest.fixture
def earlier(stored: _StoredOldVersion, tmp_path: Path) -> tuple[_StoredOldVersion, str]:
    """A second configuration that names no stored credential, stored as the earlier build stored it."""
    from tests.service.account_api import ADMIN_TOKEN, bearer

    data = configuration_data()
    data["configuration"]["name"] = "stored-by-the-earlier-build"
    registered = stored.api.client.post(
        "/configs",
        headers={**bearer(ADMIN_TOKEN), "Idempotency-Key": "register-with-the-earlier-build"},
        json={"configuration": data, "reason": "register"},
    )
    assert registered.status_code == 201, registered.json()["error"]["code"]
    stored.version = registered.json()["version"]
    checksum = store_as_the_earlier_build(tmp_path, stored.version["config_id"], stored.version["registry_version"])
    assert checksum != stored.version["configuration_checksum"]
    return stored, checksum


@pytest.mark.parametrize("operation", ["plan", "sync"])
def test_a_run_of_a_version_stored_with_an_empty_credentials_block_starts_with_the_stored_checksum(
    earlier: tuple[_StoredOldVersion, str], operation: str
) -> None:
    version, checksum = earlier

    response = version.start(operation)

    assert response.status_code in {200, 201, 202}, response.json()["error"]["code"]
    assert response.json()["run"]["configuration_checksum"] == checksum


def test_the_validation_of_a_version_stored_with_an_empty_credentials_block_answers_its_report(
    earlier: tuple[_StoredOldVersion, str],
) -> None:
    from tests.service.account_api import ADMIN_TOKEN, bearer

    version, checksum = earlier

    response = version.api.client.post(
        f"/configs/{version.version['config_id']}/versions/{version.version['registry_version']}/validate",
        headers=bearer(ADMIN_TOKEN),
    )

    assert response.status_code == 200, response.json()["error"]["code"]
    assert response.json()["configuration_checksum"] == checksum


def test_a_scheduled_start_of_a_version_stored_with_an_empty_credentials_block_is_admitted(
    earlier: tuple[_StoredOldVersion, str],
) -> None:
    from types import SimpleNamespace

    from infrahub_sync.service import schedule_admission

    version, checksum = earlier
    schedule = SimpleNamespace(
        config_id=version.version["config_id"],
        registry_version=version.version["registry_version"],
        write_target="direct",
    )

    runnable = schedule_admission._runnable_version(version.api.store, schedule)  # ty: ignore[invalid-argument-type] - TODO: a stand-in for the schedule record; the function reads three attributes.

    assert not isinstance(runnable, str), runnable
    assert runnable[0] == checksum
