"""The shipped `from-netbox` sync configuration against the running service: register and validate.

The development stack has no NetBox source by default, no schema library and no NetBox token, so this
module never plans or applies this sync configuration. What it does prove is the part that needs no
source: the sync configuration a reader actually copies out of `examples/` registers, reaches the
same stored content through all three interfaces, resolves its credentials by reference
rather than by value, and reports the same findings whichever interface asked.

Each registration replaces only the configuration name with a unique one. A name belongs to
one configuration, and the stack keeps the configurations of earlier runs, so registering
the shipped name `from-netbox` would be refused once anything has registered it.

The last row is the one the sync configuration's shape rests on. Default validation judges declared
content only — no schema read, no network — so the source URL is pointed at a listener
that answers anything and records what it was asked, and the recording has to stay empty.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess  # noqa: S404 -- fixed argv against the development stack's Compose file
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import yaml

from infrahub_sync.client import SyncClient
from infrahub_sync.client.models import ConfigMutationRequest
from infrahub_sync.configuration import parse_sync_configuration
from tasks import dev
from tasks.utils import REPO_BASE as REPO_ROOT
from tests.dev_stack.smoke.evidence import canary_leaks
from tests.dev_stack.smoke.test_cli_client import ANSI, run_cli, run_cli_command
from tests.dev_stack.smoke.test_service_api import authenticated_client, idempotency_headers, unique_config_name

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.smoke

CONFIGURATION_FILE = REPO_ROOT / "examples" / "netbox_to_infrahub" / "sync-configuration.yml"
REASON = "smoke qualification: register the shipped NetBox sync configuration"
# A destination kind the shipped sync configuration deliberately does not map, so declaring it omitted
# is accepted and reports exactly one warning. This is the copy that separates an interface
# which renders findings from one that renders none because there were none to render.
OMITTED_KIND = "DcimCable"
OMISSION_REASON = "NetBox cable terminations have no destination mapping yet"

_sink_requests: list[str] = []


class _SinkHandler(BaseHTTPRequestHandler):
    """Answer anything and record it. A default validation must never reach this."""

    def _record(self) -> None:
        _sink_requests.append(f"{self.command} {self.path}")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = _record  # noqa: N815 -- the handler's fixed method-dispatch names
    do_POST = _record  # noqa: N815
    do_HEAD = _record  # noqa: N815

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401 -- the base signature
        """Stay silent: the recorded request list is this listener's only output."""


def _api_on_host() -> bool:
    """Report whether the Sync API runs on the host (`dev.api`, after `dev.deps`)."""
    return os.environ.get(dev.SMOKE_STACK_VARIABLE) == dev.DEPS_SMOKE_STACK


@pytest.fixture
def source_sink() -> Iterator[str]:
    """A live HTTP listener, and the URL the Sync API reaches it at.

    On the host, that is loopback. In the `sync-api` container, loopback is the container
    itself, so the listener binds every interface and the URL names
    `host.docker.internal`, which the development file routes to the host for `sync-api`.
    """
    _sink_requests.clear()
    on_host = _api_on_host()
    # The container reaches the host through the Docker gateway, not loopback.
    bind = "127.0.0.1" if on_host else "0.0.0.0"  # noqa: S104
    server = ThreadingHTTPServer((bind, 0), _SinkHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{'127.0.0.1' if on_host else 'host.docker.internal'}:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _probe_from_the_api(url: str) -> None:
    """Send one GET to `url` from where the Sync API runs; skip when that cannot be done.

    The probe has to start where the API runs. A probe from the host would reach a
    listener the API's container cannot, and an empty recording would then prove nothing.
    """
    if _api_on_host():
        assert httpx.get(url, timeout=5).status_code == 200
        return
    try:
        project = dev.dev_settings().project
    except dev.DevStackError as exc:
        pytest.skip(f"development stack settings unavailable ({exc})")
    probe = "import sys, httpx; httpx.get(sys.argv[1], timeout=5).raise_for_status()"
    command = [
        *shlex.split(dev._compose_command(project, ("sync",))),
        "exec",
        "-T",
        "sync-api",
        "python",
        "-c",
        probe,
        url,
    ]
    completed = subprocess.run(  # noqa: S603 -- fixed argv against the development stack
        command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False
    )
    if completed.returncode != 0:
        pytest.skip(f"the sync-api container cannot reach the host at {url}: {completed.stderr.strip()}")


def shipped_configuration() -> dict[str, Any]:
    """The sync configuration exactly as `examples/netbox_to_infrahub/sync-configuration.yml` declares it."""
    return dict(yaml.safe_load(CONFIGURATION_FILE.read_text(encoding="utf-8")))


def _named(sync_configuration: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    """`sync_configuration` with only `configuration.name` replaced, by default with a new unique name.

    A name belongs to one configuration, and the stack keeps every configuration earlier
    runs registered, so the shipped name `from-netbox` is refused once anything has
    registered it. Every other declared value stays as the file declares it.
    """
    return {
        **sync_configuration,
        "configuration": {
            **sync_configuration["configuration"],
            "name": name or unique_config_name("from-netbox-smoke"),
        },
    }


def _with_omission() -> dict[str, Any]:
    """The shipped sync configuration plus one declared omission, which is one warning finding."""
    return {**shipped_configuration(), "omissions": [{"kind": OMITTED_KIND, "reason": OMISSION_REASON}]}


def _rendered(code: str, severity: str, location: str, message: str) -> str:
    """One finding in the CLI's own line format, so the three renderings compare as bytes."""
    return f"finding: code={code} severity={severity} location={location} message={message}"


def _cli_findings(output: str) -> list[str]:
    return [line for line in ANSI.sub("", output).splitlines() if line.startswith("finding: ")]


def _http_findings(payload: dict[str, Any]) -> list[str]:
    return [
        _rendered(finding["code"], finding["severity"], finding["location"], finding["message"])
        for finding in payload["findings"]
    ]


def _register_over_http(client: Any, sync_configuration: dict[str, Any]) -> dict[str, Any]:  # noqa: ANN401 — the raw client
    response = client.post(
        "/configs",
        headers=idempotency_headers("smoke-netbox"),
        json={"configuration": sync_configuration, "reason": REASON},
    )
    assert response.status_code == 201, response.text
    return dict(response.json()["version"])


def test_the_shipped_netbox_configuration_registers_through_every_interface(  # noqa: PLR0914
    smoke_env: dict[str, Any], evidence_dir: Path, tmp_path: Path
) -> None:
    """The file on disk registers under a free name, replays on its key, and checksums the same everywhere.

    The registry checksums the whole declared content, the configuration name included, and a
    name belongs to one configuration. So the three interfaces cannot each register the file
    under one name, and three names would give three checksums. The CLI registers the file with
    only its name replaced by a unique one, and the checksum it reports is the one computed
    locally from that content. The Python client and raw HTTP then submit the same content as
    a new version of that configuration: the registry answers with the stored version 1
    (`created` false), which it does only for a sync configuration whose checksum it already holds. Raw
    HTTP first tries to register that content as another configuration, which is refused
    with 409 `configuration-name-in-use` naming the configuration that has the name.
    """
    sync_configuration = shipped_configuration()
    # The stored credential names are what makes registration possible at all: a sync configuration
    # carrying a literal token is refused before anything is persisted. `dev.start` stores
    # both credentials through the Sync API.
    assert sync_configuration["configuration"]["source"]["credential"] == "netbox-token"
    assert sync_configuration["configuration"]["destination"]["credential"] == "infrahub-token"
    assert "token" not in sync_configuration["configuration"]["source"]["settings"]
    assert "token" not in sync_configuration["configuration"]["destination"]["settings"]
    assert "credentials" not in sync_configuration
    named = _named(sync_configuration)
    name = named["configuration"]["name"]
    configuration_file = tmp_path / "sync-configuration.yml"
    configuration_file.write_text(yaml.safe_dump(named, sort_keys=False), encoding="utf-8")

    artifacts: dict[str, object] = {}
    key = idempotency_headers("smoke-netbox")["Idempotency-Key"]
    from_cli = run_cli(
        smoke_env,
        "configs",
        "register",
        str(configuration_file),
        "--reason",
        REASON,
        "--idempotency-key",
        key,
        artifacts=artifacts,
        artifact_name="NetBox sync configuration register",
    )
    replayed_cli = run_cli(
        smoke_env,
        "configs",
        "register",
        str(configuration_file),
        "--reason",
        REASON,
        "--idempotency-key",
        key,
        artifacts=artifacts,
        artifact_name="NetBox sync configuration register replay",
    )
    assert replayed_cli == from_cli
    config_id = from_cli["config_id"]
    # The registry stored the file's content: only the name differs from the shipped file.
    assert from_cli["configuration_checksum"] == parse_sync_configuration(named).checksum()

    with SyncClient(smoke_env["urls"]["sync_api"], smoke_env["bearer_token"], timeout=30.0) as client:
        request = ConfigMutationRequest(configuration=named, reason=REASON)
        python_key = idempotency_headers("smoke-netbox")["Idempotency-Key"]
        from_python = client.create_config_version(config_id, request, python_key)
        replayed_python = client.create_config_version(config_id, request, python_key)
        assert replayed_python == from_python
        assert from_python.created is False
        assert from_python.version.registry_version == 1

    transcript = evidence_dir / "netbox-configuration-register-http.jsonl"
    with authenticated_client(smoke_env, transcript=transcript) as api:
        body = {"configuration": named, "reason": REASON}
        refused = api.post("/configs", headers=idempotency_headers("smoke-netbox"), json=body)
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["code"] == "configuration-name-in-use"
        assert refused.json()["error"]["details"] == {"config_id": config_id, "name": name}
        identical = api.post(f"/configs/{config_id}/versions", headers=idempotency_headers("smoke-netbox"), json=body)
        assert identical.status_code == 200, identical.text
        assert identical.json()["created"] is False
        from_http = identical.json()["version"]
        assert from_http["registry_version"] == 1

    # One declared content through three interfaces: the checksum the registry holds is one value.
    assert (
        from_cli["configuration_checksum"]
        == from_python.version.configuration_checksum
        == from_http["configuration_checksum"]
    )
    assert from_python.version.config_id == from_http["config_id"] == config_id
    captured = transcript.read_text(encoding="utf-8")
    exchanges = [
        (record["method"], record["path"], record["status"]) for record in map(json.loads, captured.splitlines())
    ]
    assert exchanges == [("POST", "/api/configs", 409), ("POST", f"/api/configs/{config_id}/versions", 200)]
    artifacts.update(
        {
            "NetBox Python version resource": from_python,
            "NetBox Python version replay resource": replayed_python,
            str(transcript): captured,
        }
    )
    assert canary_leaks(smoke_env["infrahub_token"], artifacts) == []


def test_the_netbox_configuration_validates_identically_through_every_interface(
    smoke_env: dict[str, Any], evidence_dir: Path
) -> None:
    """Findings are byte-identical across the interfaces, both when empty and when not."""
    transcript = evidence_dir / "netbox-configuration-validate-http.jsonl"
    artifacts: dict[str, object] = {}
    python_reports: list[object] = []
    http_bodies: list[bytes] = []
    with authenticated_client(smoke_env, transcript=transcript) as api:
        clean = _register_over_http(api, _named(shipped_configuration()))
        warned = _register_over_http(api, _named(_with_omission()))
        expected = {
            (clean["config_id"], clean["registry_version"]): [],
            (warned["config_id"], warned["registry_version"]): [
                _rendered(
                    "intentional-omission",
                    "warning",
                    "/omissions/0",
                    f"declared content is intentionally omitted from synchronization: {OMISSION_REASON}",
                )
            ],
        }

        for index, ((config_id, registry_version), findings) in enumerate(expected.items(), start=1):
            version = str(registry_version)
            cli = run_cli_command(
                smoke_env,
                "configs",
                "validate",
                config_id,
                version,
                artifacts=artifacts,
                artifact_name=f"NetBox sync configuration validate {index}",
            )
            assert cli.returncode == 0, cli.stderr

            with SyncClient(smoke_env["urls"]["sync_api"], smoke_env["bearer_token"], timeout=30.0) as client:
                report = client.validate_config(config_id, registry_version)
            python_reports.append(report)
            body = api.post(f"/configs/{config_id}/versions/{version}/validate")
            assert body.status_code == 200, body.text
            http_bodies.append(body.content)

            python_findings = [
                _rendered(item.code, item.severity, item.location, item.message) for item in report.findings
            ]
            assert _cli_findings(cli.stdout) == python_findings == _http_findings(body.json()) == findings
            assert report.total_findings == len(findings)
            assert body.json()["total_findings"] == len(findings)
            # Decision: no interface exposes the destination-schema opt-in, so this stays absent.
            assert report.destination_schema_fingerprint is None
            assert body.json()["destination_schema_fingerprint"] is None

    captured = transcript.read_text(encoding="utf-8")
    exchanges = [
        (record["method"], record["path"], record["status"]) for record in map(json.loads, captured.splitlines())
    ]
    assert exchanges == [
        ("POST", "/api/configs", 201),
        ("POST", "/api/configs", 201),
        ("POST", f"/api/configs/{clean['config_id']}/versions/{clean['registry_version']}/validate", 200),
        ("POST", f"/api/configs/{warned['config_id']}/versions/{warned['registry_version']}/validate", 200),
    ]
    artifacts[str(transcript)] = captured
    artifacts.update(
        {f"NetBox Python validation resource {index}": report for index, report in enumerate(python_reports)}
    )
    artifacts.update({f"NetBox HTTP validation body {index}": body for index, body in enumerate(http_bodies)})
    assert canary_leaks(smoke_env["infrahub_token"], artifacts) == []


def test_validating_the_netbox_configuration_reads_no_source(
    smoke_env: dict[str, Any], source_sink: str, evidence_dir: Path
) -> None:
    """Default validation judges declared content, so the source endpoint is never called."""
    sync_configuration = _named(shipped_configuration())
    sync_configuration["configuration"]["source"]["settings"]["url"] = source_sink
    # Prove the Sync API's side can reach the listener, and that it records, before relying
    # on it recording nothing; an empty log from a listener the API could not have reached
    # would be evidence of the harness, not the route.
    _probe_from_the_api(source_sink)
    assert _sink_requests == ["GET /"]
    _sink_requests.clear()

    transcript = evidence_dir / "netbox-configuration-zero-source-http.jsonl"
    with authenticated_client(smoke_env, transcript=transcript) as api:
        version = _register_over_http(api, sync_configuration)
        # A registration answers with a reference to the version, without its sync configuration (spec 007).
        stored = api.get(f"/configs/{version['config_id']}/versions/{version['registry_version']}")
        assert stored.status_code == 200, stored.text
        assert stored.json()["declared_content"]["configuration"]["source"]["settings"]["url"] == source_sink
        report = api.post(f"/configs/{version['config_id']}/versions/{version['registry_version']}/validate")
        assert report.status_code == 200, report.text
        assert report.json()["findings"] == [], report.text

    assert _sink_requests == []
    captured = transcript.read_text(encoding="utf-8")
    exchanges = [
        (record["method"], record["path"], record["status"]) for record in map(json.loads, captured.splitlines())
    ]
    assert exchanges == [
        ("POST", "/api/configs", 201),
        ("GET", f"/api/configs/{version['config_id']}/versions/{version['registry_version']}", 200),
        ("POST", f"/api/configs/{version['config_id']}/versions/{version['registry_version']}/validate", 200),
    ]
    assert (
        canary_leaks(
            smoke_env["infrahub_token"],
            {str(transcript): captured, "NetBox zero-source validation body": report.content},
        )
        == []
    )
