"""Configuration and discovery parity: every registry route through every interface.

The lifecycle smokes register once and move straight to a run. The registry has seven
resources and the service has two unauthenticated ones, and a client can interpret any of
them wrongly on its own — so this module drives all nine through the CLI, the typed
`SyncClient`, and raw HTTP against the same running service, and compares what each one
returns with what the service recorded.

Nothing here admits a run, so the module is not one of the Prefect surface's creators. It
registers its own configurations rather than reusing the lifecycle smokes': registration
is one of the rows, replay has to be observed on a key nothing else has used, and a second
version must be the second version of a configuration this module owns.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.client import SyncClient
from infrahub_sync.client.models import ConfigMutationRequest
from tests.dev_stack.smoke.evidence import canary_leaks
from tests.dev_stack.smoke.test_cli_client import ANSI, configuration_file, run_cli, run_cli_command
from tests.dev_stack.smoke.test_service_api import (
    authenticated_client,
    idempotency_headers,
    register_request,
    smoke_configuration,
    unique_config_name,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.smoke

REASON = "smoke qualification: exercise the configuration registry"


def revised_configuration(infrahub_url: str, name: str) -> dict[str, Any]:
    """The smoke sync configuration named `name` with one declared setting added, so its checksum differs.

    `create_version` answers 200 with the stored version for a sync configuration the configuration
    already holds and 201 for a new one, so proving both needs two sync configurations that differ in
    declared content and nothing else. `verify_ssl` is a declared `infrahub` setting and is
    inert against the stack's plain-HTTP endpoint. `name` has to be the name of the
    configuration the version is added to: another name would rename the configuration.
    """
    sync_configuration = smoke_configuration(infrahub_url, name)
    sync_configuration["configuration"]["destination"]["settings"]["verify_ssl"] = True
    return sync_configuration


def test_the_cli_drives_the_registry_and_checks_compatibility_first(  # noqa: PLR0914
    smoke_env: dict[str, Any], tmp_path: Path
) -> None:
    """register, replay, version 200/201, list, show, versions, get-version, validate."""
    name = unique_config_name()
    first = configuration_file(smoke_env, tmp_path, name)
    second = tmp_path / "revised-package.json"
    second.write_text(json.dumps(revised_configuration(smoke_env["urls"]["infrahub"], name)), encoding="utf-8")
    artifacts: dict[str, object] = {}
    key = idempotency_headers("smoke-config")["Idempotency-Key"]

    registered = run_cli(
        smoke_env,
        "configs",
        "register",
        str(first),
        "--reason",
        REASON,
        "--idempotency-key",
        key,
        artifacts=artifacts,
        artifact_name="config lifecycle register",
    )
    config_id = registered["config_id"]
    replayed = run_cli(
        smoke_env,
        "configs",
        "register",
        str(first),
        "--reason",
        REASON,
        "--idempotency-key",
        key,
        artifacts=artifacts,
        artifact_name="config lifecycle register replay",
    )
    # A replayed key returns the stored response, so every field — the created timestamp
    # above all — is the first one, not a second registration that happens to look alike.
    assert replayed == registered

    identical = run_cli(
        smoke_env,
        "configs",
        "version",
        config_id,
        str(first),
        "--reason",
        REASON,
        artifacts=artifacts,
        artifact_name="config lifecycle identical version",
    )
    assert identical["created"] == "false"
    assert identical["registry_version"] == "1"
    assert identical["configuration_checksum"] == registered["configuration_checksum"]
    revised = run_cli(
        smoke_env,
        "configs",
        "version",
        config_id,
        str(second),
        "--reason",
        REASON,
        artifacts=artifacts,
        artifact_name="config lifecycle revised version",
    )
    assert revised["created"] == "true"
    assert revised["registry_version"] == "2"

    listed = run_cli_command(
        smoke_env,
        "configs",
        "list",
        artifacts=artifacts,
        artifact_name="config lifecycle list",
    )
    assert listed.returncode == 0, listed.stderr
    assert f"config_id: {config_id}" in ANSI.sub("", listed.stdout)

    shown = run_cli(
        smoke_env,
        "configs",
        "show",
        config_id,
        artifacts=artifacts,
        artifact_name="config lifecycle show",
    )
    assert shown["config_id"] == config_id
    shown_version = run_cli(
        smoke_env,
        "configs",
        "show",
        config_id,
        "--version",
        "1",
        artifacts=artifacts,
        artifact_name="config lifecycle show version",
    )
    assert shown_version["configuration_checksum"] == registered["configuration_checksum"]

    versions = run_cli_command(
        smoke_env,
        "configs",
        "versions",
        config_id,
        artifacts=artifacts,
        artifact_name="config lifecycle versions",
    )
    assert versions.returncode == 0, versions.stderr
    # The replay must not have added a row: exactly the two versions created above.
    assert ANSI.sub("", versions.stdout).count("registry_version: ") == 2

    validated = run_cli(
        smoke_env,
        "configs",
        "validate",
        config_id,
        "1",
        artifacts=artifacts,
        artifact_name="config lifecycle validate",
    )
    assert validated["total_findings"] == "0"
    assert validated["destination_schema_fingerprint"] == "<none>"

    # The client checks `/version` before any operation, so a base URL that is not the
    # Sync API is refused as an incompatible service rather than as a missing resource.
    misdirected = run_cli_command(
        smoke_env,
        "--api-url",
        f"{smoke_env['urls']['sync_api']}/not-the-sync-api",
        "configs",
        "list",
        artifacts=artifacts,
        artifact_name="config lifecycle compatibility refusal",
    )
    assert misdirected.returncode == 1
    assert "error: compatibility" in ANSI.sub("", misdirected.stderr)

    assert canary_leaks(smoke_env["infrahub_token"], artifacts) == []


def test_the_python_client_drives_the_registry_and_both_public_resources(  # noqa: PLR0914
    smoke_env: dict[str, Any],
) -> None:
    """`/version`, `/health`, and all seven registry methods through the typed client."""
    sync_configuration = smoke_configuration(smoke_env["urls"]["infrahub"])
    revised = revised_configuration(smoke_env["urls"]["infrahub"], sync_configuration["configuration"]["name"])
    key = idempotency_headers("smoke-config")["Idempotency-Key"]

    with SyncClient(smoke_env["urls"]["sync_api"], smoke_env["bearer_token"], timeout=30.0) as client:
        version = client.get_version()
        assert "v3-unstable" in version.api_versions

        health = client.get_health()
        # The development stack starts a worker, so an absent one is a broken environment, not a
        # tolerable state: the work pool must be read and at least one worker must be live.
        assert health.workers.state == "known", health.workers
        assert health.workers.live_workers, health.workers

        request = ConfigMutationRequest(configuration=sync_configuration, reason=REASON)
        registered = client.register_config(request, key)
        replayed = client.register_config(request, key)
        assert replayed == registered
        config_id = registered.version.config_id

        identical = client.create_config_version(
            config_id,
            ConfigMutationRequest(configuration=sync_configuration, reason=REASON),
            idempotency_headers("smoke-config")["Idempotency-Key"],
        )
        assert identical.created is False
        assert identical.version.registry_version == 1
        created = client.create_config_version(
            config_id,
            ConfigMutationRequest(configuration=revised, reason=REASON),
            idempotency_headers("smoke-config")["Idempotency-Key"],
        )
        assert created.created is True
        assert created.version.registry_version == 2

        listed = tuple(client.iter_configs())
        assert config_id in {summary.config_id for summary in listed}
        shown = client.get_config(config_id)
        assert shown.config_id == config_id
        versions = client.list_config_versions(config_id)
        assert [entry.registry_version for entry in versions.items] == [2, 1]
        assert versions.next_cursor is None
        fetched = client.get_config_version(config_id, 1)
        # A registration answers with a reference to the version, without its sync configuration (spec 007).
        assert fetched.model_dump(include=set(type(registered.version).model_fields)) == registered.version.model_dump()

        report = client.validate_config(config_id, 1)
        assert report.findings == ()
        assert report.total_findings == 0
        assert report.next_offset is None
        # No shipped interface offers the destination-schema opt-in, so the fingerprint the
        # report carries is always absent. Pinned here so its arrival is a deliberate change.
        assert report.destination_schema_fingerprint is None

    assert (
        canary_leaks(
            smoke_env["infrahub_token"],
            {
                "get_version resource": version,
                "get_health resource": health,
                "register_config resource": registered,
                "register_config replay resource": replayed,
                "identical create_config_version resource": identical,
                "create_config_version resource": created,
                "list_configs resource": listed,
                "get_config resource": shown,
                "list_config_versions resource": versions,
                "get_config_version resource": fetched,
                "validate_config resource": report,
            },
        )
        == []
    )


def _assert_reference_of(version: dict[str, Any], reference: dict[str, Any]) -> None:
    """A registration answers with a reference to the version, without its sync configuration (spec 007)."""
    assert {key: version[key] for key in reference} == reference
    assert "declared_content" in version


def test_raw_http_drives_the_registry_and_records_the_transcript(smoke_env: dict[str, Any], evidence_dir: Path) -> None:
    """Every registry and public route over the wire, with the exchange captured."""
    transcript = evidence_dir / "config-lifecycle-http.jsonl"
    body = register_request(smoke_env["urls"]["infrahub"])
    sync_configuration = body["configuration"]
    name = sync_configuration["configuration"]["name"]
    key = idempotency_headers("smoke-config")

    with authenticated_client(smoke_env, transcript=transcript) as client:
        assert client.get("/version").status_code == 200
        health = client.get("/health")
        assert health.status_code == 200, health.text
        assert health.json()["status"] == "healthy"

        registered = client.post("/configs", headers=key, json=body)
        assert registered.status_code == 201, registered.text
        config_id = registered.json()["version"]["config_id"]
        replayed = client.post("/configs", headers=key, json=body)
        assert replayed.status_code == 201, replayed.text
        assert replayed.json() == registered.json()

        identical = client.post(
            f"/configs/{config_id}/versions",
            headers=idempotency_headers("smoke-config"),
            json={"configuration": sync_configuration, "reason": REASON},
        )
        assert identical.status_code == 200, identical.text
        assert identical.json()["created"] is False
        revised = client.post(
            f"/configs/{config_id}/versions",
            headers=idempotency_headers("smoke-config"),
            json={"configuration": revised_configuration(smoke_env["urls"]["infrahub"], name), "reason": REASON},
        )
        assert revised.status_code == 201, revised.text
        assert revised.json()["version"]["registry_version"] == 2

        assert config_id in {entry["config_id"] for entry in client.get("/configs").json()["items"]}
        assert client.get(f"/configs/{config_id}").json()["config_id"] == config_id
        versions = client.get(f"/configs/{config_id}/versions").json()["items"]
        assert [entry["registry_version"] for entry in versions] == [2, 1]
        _assert_reference_of(client.get(f"/configs/{config_id}/versions/1").json(), registered.json()["version"])

        validated = client.post(f"/configs/{config_id}/versions/1/validate")
        assert validated.status_code == 200, validated.text
        assert validated.json()["findings"] == []
        assert validated.json()["destination_schema_fingerprint"] is None

    records = [json.loads(line) for line in transcript.read_text(encoding="utf-8").splitlines()]
    assert [(record["method"], record["path"], record["status"]) for record in records] == [
        ("GET", "/api/version", 200),
        ("GET", "/api/health", 200),
        ("POST", "/api/configs", 201),
        ("POST", "/api/configs", 201),
        ("POST", f"/api/configs/{config_id}/versions", 200),
        ("POST", f"/api/configs/{config_id}/versions", 201),
        ("GET", "/api/configs", 200),
        ("GET", f"/api/configs/{config_id}", 200),
        ("GET", f"/api/configs/{config_id}/versions", 200),
        ("GET", f"/api/configs/{config_id}/versions/1", 200),
        ("POST", f"/api/configs/{config_id}/versions/1/validate", 200),
    ]
    assert {record["request_headers"]["authorization"] for record in records} == {"<redacted>"}
    assert canary_leaks(smoke_env["infrahub_token"], {str(transcript): transcript.read_text(encoding="utf-8")}) == []
