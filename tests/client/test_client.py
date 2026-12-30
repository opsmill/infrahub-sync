"""Synchronous Sync HTTP client boundary tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING, cast

import httpx
import pydantic
import pytest
from typing_extensions import override

from infrahub_sync.client import (
    APIError,
    ApplyRunRequest,
    CancelRunRequest,
    ClientInputError,
    ClientTimeoutError,
    CompatibilityError,
    ConfigMutationRequest,
    ConfigsAPIError,
    ConfigurationCheckRequest,
    ConfigurationCheckResource,
    ConfigurationPage,
    ConfigurationVersionPage,
    CreateRunRequest,
    DestinationCheckFailedError,
    DestinationCheckPendingError,
    EventPage,
    EventResource,
    NotSyncAPIError,
    PlanReportPageResource,
    PrincipalResource,
    ProtocolError,
    RefusedFinding,
    RunLogLine,
    RunLogPage,
    RunPage,
    SyncClient,
    TransportError,
    VerifyRunRequest,
)
from infrahub_sync.client import client as client_module
from infrahub_sync.plan.identity import operation_id
from infrahub_sync.plan.models import PlannedOperation
from infrahub_sync.plan.writer import _encode_operations  # noqa: PLC2701
from infrahub_sync.product_store.bundle import MAX_BUNDLE_BYTES
from infrahub_sync.service.models import EmittedPlanResource

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.plan.models import PlanAction

TOKEN = "x"  # noqa: S105 - one-character boundary canary.
NOW = datetime(2026, 8, 30, 12, tzinfo=UTC).isoformat()


def _version(**extra: object) -> dict[str, object]:
    return {"server_version": "3.0.0", "api_versions": ["v3-unstable"], "stability": "unstable", **extra}


def _health(**extra: object) -> dict[str, object]:
    return {
        "status": "healthy",
        "dependencies": [{"name": "database", "status": "up", "error": "none"}],
        "workers": {
            "state": "known",
            "minimum": 1,
            "live_workers": 1,
            "queue_depth": 0,
            "items": [{"name": "worker-1", "state": "live", "last_heartbeat": NOW}],
        },
        "timestamp": NOW,
        **extra,
    }


def _unhealthy_health() -> dict[str, object]:
    return _health(status="unhealthy", dependencies=[{"name": "database", "status": "down", "error": "timeout"}])


def _run(run_id: str = "run-1") -> dict[str, object]:
    return {
        "run": {
            "run_id": run_id,
            "operation": "plan",
            "configuration_reference": "cfg@1",
            "config_id": "cfg",
            "registry_version": 1,
            "configuration_checksum": "a" * 64,
            "actor": "operator",
            "audit_links": [],
            "started_at": NOW,
            "finished_at": None,
            "phase": "accepted",
            "outcome": None,
            "summary": {},
            "results": {},
            "artifact_refs": [],
            "prefect_executions": [{"flow_run_id": "flow-1", "purpose": "plan", "attempt": 1}],
        },
        "orchestration": [
            {
                "flow_run_id": "flow-1",
                "purpose": "plan",
                "attempt": 1,
                "state": "pending",
                "detail_available": True,
                "unavailable_reason": None,
                "submitted_at": NOW,
                "claimed_at": None,
                "stalled_at": None,
                "cancellation_requested_at": None,
                "cancellation_recovery_deadline_at": None,
                "cancellation_acknowledged_at": None,
                "terminal_at": None,
                "terminal_state": None,
                "terminal_outcome": None,
            }
        ],
    }


def _plan_response() -> dict[str, object]:
    return {
        "run_id": "run-1",
        "checksum": "a" * 64,
        "checksum_ok": True,
        "verification_notes": [],
        "summary": {
            "by_action": {"create": 1},
            "by_kind": {"Device": 1},
            "total": 1,
            "delete_operations_computed": True,
            "deletes_not_executed": 0,
        },
        "operations": [
            {
                "operation_id": "op-001",
                "action": "create",
                "kind": "Device",
                "identity": {"name": "edge-01"},
                "tier": 0,
                "payload": {"name": "edge-01"},
                "relationships": [],
            }
        ],
    }


def _config_version() -> dict[str, object]:
    return {
        "config_id": "cfg",
        "registry_version": 1,
        "configuration_checksum": "a" * 64,
        "declared_content": {"format_version": 1},
        "created_at": NOW,
    }


@pytest.mark.parametrize(
    ("url", "token", "timeout", "argument"),
    [
        ("relative", TOKEN, 1, "service_url"),
        ("ftp://example.test", TOKEN, 1, "service_url"),
        ("https://user@example.test", TOKEN, 1, "service_url"),
        ("https://example.test?token=secret", TOKEN, 1, "service_url"),
        ("https://example.test", "", 1, "token"),
        ("https://example.test", TOKEN, 0, "timeout"),
        ("https://example.test", TOKEN, float("inf"), "timeout"),
        ("https://example.test", TOKEN, True, "timeout"),
    ],
)
def test_constructor_closes_connection_inputs(url: str, token: str, timeout: object, argument: str) -> None:
    with pytest.raises(ClientInputError) as raised:
        SyncClient(url, token, timeout=timeout)  # ty: ignore[invalid-argument-type]
    assert raised.value.argument == argument
    assert TOKEN not in repr(raised.value)


@pytest.mark.parametrize(
    ("configured", "service_url", "requested"),
    [
        ("http://sync-api:8000", "http://sync-api:8000", "http://sync-api:8000/api/version"),
        ("http://sync-api:8000/", "http://sync-api:8000", "http://sync-api:8000/api/version"),
        ("http://sync-api:8000/api", "http://sync-api:8000", "http://sync-api:8000/api/version"),
        ("http://sync-api:8000/api/", "http://sync-api:8000", "http://sync-api:8000/api/version"),
        ("https://proxy.example/sync", "https://proxy.example/sync", "https://proxy.example/sync/api/version"),
        ("https://proxy/sync/api", "https://proxy/sync", "https://proxy/sync/api/version"),
        # Only a whole trailing `api` path segment is removed: not a host named `api`, not `myapi`.
        ("http://api", "http://api", "http://api/api/version"),
        ("http://host/myapi", "http://host/myapi", "http://host/myapi/api/version"),
        # A percent-encoded path keeps its encoding: `%2F` is not a separator, `%3F` not a query.
        ("https://proxy/a%2Fb/api", "https://proxy/a%2Fb", "https://proxy/a%2Fb/api/version"),
        ("https://proxy/a%3Fb", "https://proxy/a%3Fb", "https://proxy/a%3Fb/api/version"),
        # An empty query or fragment is dropped, so the route never lands after `?` or `#`.
        ("http://sync-api:8000/sync?", "http://sync-api:8000/sync", "http://sync-api:8000/sync/api/version"),
        ("http://sync-api:8000/api#", "http://sync-api:8000", "http://sync-api:8000/api/version"),
        ("http://sync-api:8000/?#", "http://sync-api:8000", "http://sync-api:8000/api/version"),
    ],
)
def test_the_client_adds_api_to_the_service_address(configured: str, service_url: str, requested: str) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_version())

    client = SyncClient(configured, TOKEN, transport=httpx.MockTransport(handler))
    client.get_version()

    assert client.service_url == service_url
    assert [str(request.url) for request in requests] == [requested]


def test_compatibility_precedes_auth_and_is_cached() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version(future="readable"))
        return httpx.Response(200, json={"items": [], "next_cursor": None})

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    assert client.list_configs().items == ()
    assert client.list_configs().items == ()

    assert [request.url.path for request in requests] == ["/api/version", "/api/configs", "/api/configs"]
    assert "Authorization" not in requests[0].headers
    assert requests[1].headers["Authorization"] == f"Bearer {TOKEN}"
    assert client.get_version().model_extra == {"future": "readable"}


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, json={"error": {"code": "down"}}),
        httpx.Response(200, headers={"Content-Type": "application/json"}, content=b"not-json"),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"server_version": "3", "api_versions": [], "stability": "unstable"}),
        httpx.Response(200, json={"server_version": "3", "api_versions": ["v4"], "stability": "stable"}),
    ],
)
def test_compatibility_refuses_before_protected_request(response: httpx.Response) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(CompatibilityError):
        client.list_configs()
    assert [request.url.path for request in requests] == ["/api/version"]
    assert "Authorization" not in requests[0].headers


def test_compatibility_error_preserves_only_safely_parsed_discovery_fields() -> None:
    response = httpx.Response(
        200,
        json={"server_version": "3.1", "api_versions": ["v4"], "stability": {"wrong": True}},
    )
    client = SyncClient(
        "https://example.test",
        TOKEN,
        transport=httpx.MockTransport(lambda _request: response),
    )

    with pytest.raises(CompatibilityError) as raised:
        client.list_configs()

    assert raised.value.server_version == "3.1"
    assert raised.value.api_versions == ("v4",)


def test_all_route_methods_send_the_frozen_contract() -> None:
    requests: list[httpx.Request] = []
    version = _config_version()
    config = {"config_id": "cfg", "created_at": NOW}
    responses: dict[tuple[str, str], tuple[int, object]] = {
        ("GET", "/api/health"): (200, _health()),
        ("POST", "/api/configs"): (201, {"configuration": config, "version": version}),
        ("POST", "/api/configs/cfg/versions"): (200, {"version": version, "created": False}),
        ("GET", "/api/configs"): (200, {"items": [config], "next_cursor": None}),
        ("GET", "/api/configs/cfg"): (200, config),
        ("GET", "/api/configs/cfg/versions"): (200, {"items": [version], "next_cursor": None}),
        ("GET", "/api/configs/cfg/versions/1"): (200, version),
        ("POST", "/api/configs/cfg/versions/1/validate?offset=2&limit=3"): (
            200,
            {
                **version,
                "destination_schema_fingerprint": None,
                "findings": [],
                "offset": 2,
                "limit": 3,
                "total_findings": 0,
                "next_offset": None,
            },
        ),
        ("POST", "/api/runs"): (202, _run()),
        ("GET", "/api/runs/run-1"): (200, _run()),
        ("GET", "/api/runs/run-1/plan"): (
            200,
            _plan_response(),
        ),
        ("GET", "/api/runs/run-1/results"): (200, {"run_id": "run-1", "results": {}}),
        ("GET", "/api/runs/run-1/artifacts"): (200, {"run_id": "run-1", "artifacts": []}),
        ("POST", "/api/runs/run-1/verify"): (202, _run()),
        ("POST", "/api/runs/run-1/apply"): (202, _run()),
        ("POST", "/api/runs/run-1/cancel"): (202, _run()),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        key = (request.method, request.url.raw_path.decode())
        status, body = responses[key]
        return httpx.Response(status, json=body)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    mutation = ConfigMutationRequest(configuration={"format_version": 1}, reason="test")
    client.get_health()
    client.register_config(mutation, "key-1")
    client.create_config_version("cfg", mutation, "key-2")
    client.list_configs()
    client.get_config("cfg")
    client.list_config_versions("cfg")
    client.get_config_version("cfg", 1)
    client.validate_config("cfg", 1, offset=2, limit=3)
    client.create_run(CreateRunRequest(config_id="cfg", registry_version=1, reason="test"), "key-3")
    client.get_run("run-1")
    client.get_plan("run-1")
    client.get_results("run-1")
    client.list_artifacts("run-1")
    client.verify_run("run-1", VerifyRunRequest(reason="test"), "key-4")
    client.apply_run("run-1", ApplyRunRequest(expected_checksum="a" * 64, confirm_writes=True, reason="test"), "key-5")
    client.cancel_run("run-1", CancelRunRequest(reason="test"), "key-6")

    protected = [request for request in requests if request.url.path not in {"/api/version", "/api/health"}]
    assert all(request.headers["Authorization"] == f"Bearer {TOKEN}" for request in protected)
    assert [request.headers.get("Idempotency-Key") for request in requests if request.method == "POST"] == [
        "key-1",
        "key-2",
        None,
        "key-3",
        "key-4",
        "key-5",
        "key-6",
    ]
    assert json.loads(requests[9].content) == {
        "operation": "plan",
        "config_id": "cfg",
        "registry_version": 1,
        "branch": None,
        "confirm_writes": False,
        "reason": "test",
    }
    body_paths = {
        "/api/configs",
        "/api/configs/cfg/versions",
        "/api/configs/cfg/versions/1/validate?offset=2&limit=3",
        "/api/runs/run-1/verify",
        "/api/runs/run-1/apply",
        "/api/runs/run-1/cancel",
    }
    mutation_bodies = {
        request.url.raw_path.decode(): json.loads(request.content) if request.content else None
        for request in requests
        if request.method == "POST" and request.url.raw_path.decode() in body_paths
    }
    assert mutation_bodies == {
        "/api/configs": {"configuration": {"format_version": 1}, "reason": "test"},
        "/api/configs/cfg/versions": {"configuration": {"format_version": 1}, "reason": "test"},
        "/api/configs/cfg/versions/1/validate?offset=2&limit=3": None,
        "/api/runs/run-1/verify": {"reason": "test"},
        "/api/runs/run-1/apply": {
            "expected_checksum": "a" * 64,
            "confirm_writes": True,
            "branch": None,
            "reason": "test",
        },
        "/api/runs/run-1/cancel": {"reason": "test"},
    }


def test_get_results_parses_schema_drift_apply_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            200,
            json={
                "run_id": "run-1",
                "results": {
                    "apply_failure": {
                        "stage": "apply",
                        "outcome": "failed",
                        "error_type": "PlanSchemaChangedError",
                    }
                },
            },
        )

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    failure = cast("dict[str, object]", client.get_results("run-1").results["apply_failure"])

    assert failure["stage"] == "apply"
    assert failure["error_type"] == "PlanSchemaChangedError"


def test_register_config_403_retains_machine_fields_and_discards_secrets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": "configs-forbidden",
                    "message": "server-secret",
                    "status": 403,
                    "family": "authorization",
                    "reason": "administrator-required",
                    "mutation_id": "mutation-1",
                }
            },
        )

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    request = ConfigMutationRequest(configuration={"format_version": 1}, reason="test")

    with pytest.raises(ConfigsAPIError) as raised:
        client.register_config(request, "key-1")

    assert raised.value.status == 403
    assert raised.value.code == "configs-forbidden"
    assert raised.value.family == "authorization"
    assert raised.value.reason == "administrator-required"
    assert raised.value.mutation_id == "mutation-1"
    assert "server-secret" not in str(raised.value)
    assert "server-secret" not in repr(raised.value)
    assert TOKEN not in repr(raised.value)
    assert raised.value.__cause__ is None


_OVERRIDE_FINDING = {
    "code": "adapter-override-not-supported",
    "severity": "error",
    "location": "/configuration/source/adapter",
    "message": "source.adapter is not supported",
}


def _refused_configuration_handler(details: object) -> Callable[[httpx.Request], httpx.Response]:
    """Answer every configuration request with a 422 validation refusal that carries ``details``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            422,
            json={
                "error": {
                    "code": "configs-validation",
                    "message": "server message",
                    "status": 422,
                    "family": "validation",
                    "reason": None,
                    "details": details,
                }
            },
        )

    return handler


@pytest.mark.parametrize(
    "send",
    [
        pytest.param(
            lambda client: client.register_config(ConfigMutationRequest(configuration={"format_version": 1}), "key-1"),
            id="register",
        ),
        pytest.param(lambda client: client.check_configuration(ConfigurationCheckRequest(document="{}")), id="check"),
    ],
)
def test_refused_configuration_keeps_its_findings(send: Callable[[SyncClient], object]) -> None:
    """A sync configuration that validation refuses keeps each finding of `details.findings`, in order (spec 031)."""
    other = {"code": "missing-adapter", "severity": "error", "location": "", "message": "no adapter"}
    details = {"findings": [_OVERRIDE_FINDING, other]}
    client = SyncClient(
        "https://example.test", TOKEN, transport=httpx.MockTransport(_refused_configuration_handler(details))
    )

    with pytest.raises(ConfigsAPIError) as raised:
        send(client)

    assert raised.value.findings == (
        RefusedFinding(
            "adapter-override-not-supported",
            "error",
            "/configuration/source/adapter",
            "source.adapter is not supported",
        ),
        RefusedFinding("missing-adapter", "error", "", "no adapter"),
    )
    assert raised.value.credentials == ()


@pytest.mark.parametrize("details", [None, {}, {"credentials": []}])
def test_refused_configuration_without_findings_has_none(details: object) -> None:
    client = SyncClient(
        "https://example.test", TOKEN, transport=httpx.MockTransport(_refused_configuration_handler(details))
    )

    with pytest.raises(ConfigsAPIError) as raised:
        client.register_config(ConfigMutationRequest(configuration={"format_version": 1}), "key-1")

    assert raised.value.findings == ()


@pytest.mark.parametrize(
    "findings",
    [
        pytest.param("not a list", id="not-a-list"),
        pytest.param([{"code": "x", "severity": "error", "location": ""}], id="no-message"),
        pytest.param([{**_OVERRIDE_FINDING, "severity": "fatal"}], id="unknown-severity"),
    ],
)
def test_refused_configuration_with_malformed_findings_is_a_protocol_error(findings: object) -> None:
    client = SyncClient(
        "https://example.test",
        TOKEN,
        transport=httpx.MockTransport(_refused_configuration_handler({"findings": findings})),
    )

    with pytest.raises(ProtocolError):
        client.register_config(ConfigMutationRequest(configuration={"format_version": 1}), "key-1")


def test_register_config_name_in_use_keeps_the_configuration_that_has_the_name() -> None:
    details = {"config_id": "20261120T1249-9d57f620", "name": "from-netbox"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            409,
            json={
                "error": {
                    "code": "configuration-name-in-use",
                    "message": "server message",
                    "status": 409,
                    "details": details,
                }
            },
        )

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    request = ConfigMutationRequest(configuration={"format_version": 1}, reason="test")

    with pytest.raises(APIError) as raised:
        client.register_config(request, "key-1")

    assert not isinstance(raised.value, ConfigsAPIError)
    assert (raised.value.status, raised.value.code, raised.value.details) == (409, "configuration-name-in-use", details)


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (httpx.Response(307, headers={"Location": "https://other.test/configs"}), NotSyncAPIError),
        (httpx.Response(200, headers={"Content-Type": "application/json"}, content=b"not-json"), ProtocolError),
        (httpx.Response(200, json={"wrong": True}), ProtocolError),
        (httpx.Response(418, json={"error": {"code": "teapot", "message": "secret", "status": 418}}), ProtocolError),
        (
            httpx.Response(
                403,
                json={
                    "error": {
                        "code": "forbidden",
                        "message": "secret",
                        "status": 403,
                        "run_id": None,
                        "mutation_id": "m-1",
                    }
                },
            ),
            APIError,
        ),
        (
            httpx.Response(
                400,
                json={
                    "error": {
                        "code": "configs-request",
                        "message": "secret",
                        "status": 400,
                        "family": "request",
                        "reason": "invalid",
                    }
                },
            ),
            ConfigsAPIError,
        ),
    ],
)
def test_response_failures_are_typed_and_secret_safe(response: httpx.Response, error_type: type[Exception]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return response

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(error_type) as raised:
        client.list_configs()
    assert "secret" not in str(raised.value)
    assert TOKEN not in repr(raised.value)
    assert raised.value.__cause__ is None


def test_get_health_returns_a_healthy_report_for_200() -> None:
    client = SyncClient(
        "https://example.test",
        TOKEN,
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=_health())),
    )

    report = client.get_health()

    assert report.status == "healthy"
    assert report.workers.live_workers == 1


def test_get_health_returns_an_unhealthy_report_for_503() -> None:
    body = _health(
        status="unhealthy",
        dependencies=[{"name": "database", "status": "down", "error": "timeout"}],
    )
    client = SyncClient(
        "https://example.test", TOKEN, transport=httpx.MockTransport(lambda _request: httpx.Response(503, json=body))
    )

    report = client.get_health()

    assert report.status == "unhealthy"
    assert report.dependencies[0].error == "timeout"


def test_get_health_sends_no_credential() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_health())

    SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler)).get_health()

    assert [request.url.path for request in requests] == ["/api/health"]
    assert "Authorization" not in requests[0].headers


def test_get_health_raises_the_error_envelope_error_for_a_503_envelope() -> None:
    response = httpx.Response(
        503,
        json={
            "error": {
                "code": "unavailable",
                "message": "secret",
                "status": 503,
                "run_id": None,
                "mutation_id": None,
            }
        },
    )
    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(lambda _request: response))

    with pytest.raises(APIError) as raised:
        client.get_health()

    assert (raised.value.status, raised.value.code) == (503, "unavailable")
    assert "secret" not in str(raised.value)


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(
            httpx.Response(
                404,
                json={
                    "error": {"code": "not_found", "message": "x", "status": 404, "run_id": None, "mutation_id": None}
                },
            ),
            id="404",
        ),
        pytest.param(httpx.Response(500, json=_health()), id="500"),
        pytest.param(
            httpx.Response(200, content=b"not json", headers={"Content-Type": "application/json"}), id="non-json"
        ),
        pytest.param(httpx.Response(200, json={"status": "healthy"}), id="200-invalid-body"),
        pytest.param(httpx.Response(503, json={"status": "unhealthy"}), id="503-invalid-body"),
        pytest.param(httpx.Response(200, json=_unhealthy_health()), id="200-unhealthy-report"),
        pytest.param(httpx.Response(503, json=_health()), id="503-healthy-report"),
    ],
)
def test_get_health_raises_protocol_error_for_any_other_answer(response: httpx.Response) -> None:
    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(lambda _request: response))

    with pytest.raises(ProtocolError) as raised:
        client.get_health()

    assert raised.value.operation == "get_health"


def test_json_response_over_16_mib_is_a_protocol_error() -> None:
    content = json.dumps({"items": [], "next_cursor": None}).encode()
    limit = 16 * 1024 * 1024
    assert _client_answering(content.ljust(limit)).list_configs().items == ()

    with pytest.raises(ProtocolError) as raised:
        _client_answering(content.ljust(limit + 1)).list_configs()
    assert raised.value.operation == "list_configs"
    assert raised.value.status == 200


def _client_answering(content: bytes) -> SyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, content=content, headers={"Content-Type": "application/json"})

    return SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))


def test_get_plan_reads_an_answer_larger_than_the_size_limit_of_a_saved_plan() -> None:
    content = json.dumps(_plan_response()).encode().ljust(MAX_BUNDLE_BYTES + 1)

    assert _client_answering(content).get_plan("run-1").checksum == _plan_response()["checksum"]


def test_get_plan_refuses_an_answer_over_its_own_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    content = json.dumps(_plan_response()).encode()
    monkeypatch.setattr(client_module, "_MAX_PLAN_JSON_BYTES", len(content) - 1)

    with pytest.raises(ProtocolError) as raised:
        _client_answering(content).get_plan("run-1")

    assert raised.value.operation == "get_plan"


@pytest.mark.parametrize("action", ["create", "update", "delete"])
def test_the_answer_of_a_saved_plan_of_small_operations_is_within_the_limit(
    action: PlanAction,
) -> None:
    """The fewer bytes an operation has, the more the empty fields of the answer add in proportion."""
    operation = PlannedOperation(
        operation_id=operation_id(action, "K", {"n": "0"}),
        action=action,
        kind="K",
        identity={"n": "0"},
        tier=0,
        payload=None if action == "delete" else {"n": "0"},
        destination_id="0" if action == "update" else None,
    )
    empty, one = (
        EmittedPlanResource.model_validate({**_plan_response(), "operations": operations}).model_dump_json()
        for operations in ([], [operation.model_dump(mode="json")])
    )

    growth = (len(one) - len(empty)) / len(_encode_operations([operation]))

    assert 1 < growth < client_module._MAX_PLAN_JSON_BYTES / MAX_BUNDLE_BYTES


def test_partial_execution_terminal_fields_are_a_protocol_error() -> None:
    response = _run()
    orchestration = cast("list[dict[str, object]]", response["orchestration"])
    execution = orchestration[0]
    execution["terminal_at"] = NOW
    execution["terminal_state"] = "failed"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, json=response)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(ProtocolError) as raised:
        client.get_run("run-1")
    assert raised.value.operation == "get_run"
    assert raised.value.status == 200


def test_malformed_plan_summary_is_a_protocol_error() -> None:
    response = _plan_response()
    summary = cast("dict[str, object]", response["summary"])
    del summary["total"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, json=response)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(ProtocolError) as raised:
        client.get_plan("run-1")
    assert raised.value.operation == "get_plan"
    assert raised.value.status == 200


def test_malformed_plan_operation_is_a_protocol_error() -> None:
    response = _plan_response()
    operations = cast("list[dict[str, object]]", response["operations"])
    del operations[0]["kind"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, json=response)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(ProtocolError) as raised:
        client.get_plan("run-1")
    assert raised.value.operation == "get_plan"
    assert raised.value.status == 200


@pytest.mark.parametrize(
    ("failure", "error_type"),
    [(httpx.ReadTimeout("secret"), ClientTimeoutError), (httpx.ConnectError("secret"), TransportError)],
)
def test_httpx_failures_do_not_cross_the_boundary(failure: Exception, error_type: type[Exception]) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise failure

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(error_type) as raised:
        client.get_version()
    assert "secret" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_close_failure_does_not_cross_the_boundary() -> None:
    class ClosingTransport(httpx.BaseTransport):
        @override
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=_version(), request=request)

        @override
        def close(self) -> None:
            failure_message = "secret"
            raise RuntimeError(failure_message)

    client = SyncClient("https://example.test", TOKEN, transport=ClosingTransport())

    with pytest.raises(TransportError) as raised:
        client.close()
    assert raised.value.operation == "close"
    assert raised.value.__cause__ is None


@pytest.mark.parametrize("digest_header", [None, "bad", "sha-256=" + "0" * 64])
def test_artifact_requires_a_matching_digest(digest_header: str | None) -> None:
    data = b"artifact"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        headers = {"Content-Type": "application/octet-stream"}
        if digest_header is not None:
            headers["Digest"] = digest_header
        return httpx.Response(200, content=data, headers=headers)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(ProtocolError):
        client.get_artifact("run-1", "artifact-1")

    matching = f"sha-256={sha256(data).hexdigest()}"
    client = SyncClient(
        "https://example.test",
        TOKEN,
        transport=httpx.MockTransport(
            lambda request: (
                httpx.Response(200, json=_version())
                if request.url.path == "/api/version"
                else httpx.Response(
                    200, content=data, headers={"Content-Type": "application/octet-stream", "Digest": matching}
                )
            )
        ),
    )
    assert client.get_artifact("run-1", "artifact-1").data == data


def _public_run(run_id: str) -> dict[str, object]:
    run = dict(cast("dict[str, object]", _run(run_id)["run"]))
    run["destination_branch"] = "main"
    return run


def _list_client(pages: dict[str | None, object], requests: list[httpx.Request]) -> SyncClient:
    """Answer each list request with the page keyed by its ``cursor`` query parameter."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        requests.append(request)
        return httpx.Response(200, json=pages[request.url.params.get("cursor")])

    return SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))


def test_list_runs_sends_filters_limit_and_cursor_and_parses_the_page() -> None:
    requests: list[httpx.Request] = []
    client = _list_client({"c1": {"items": [_public_run("run-2")], "next_cursor": "c2"}}, requests)

    page = client.list_runs(config_id="cfg", registry_version=3, limit=10, cursor="c1")

    assert isinstance(page, RunPage)
    assert [run.run_id for run in page.items] == ["run-2"]
    assert page.items[0].destination_branch == "main"
    assert page.next_cursor == "c2"
    assert requests[0].url.path == "/api/runs"
    assert dict(requests[0].url.params) == {
        "config_id": "cfg",
        "registry_version": "3",
        "limit": "10",
        "cursor": "c1",
    }
    assert requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


def test_list_runs_without_arguments_sends_no_query() -> None:
    requests: list[httpx.Request] = []
    client = _list_client({None: {"items": [], "next_cursor": None}}, requests)

    assert client.list_runs() == RunPage(items=(), next_cursor=None)
    assert requests[0].url.query == b""


def test_iter_runs_follows_next_cursor_until_null() -> None:
    requests: list[httpx.Request] = []
    pages: dict[str | None, object] = {
        None: {"items": [_public_run("run-3")], "next_cursor": "c1"},
        "c1": {"items": [_public_run("run-2")], "next_cursor": "c2"},
        "c2": {"items": [_public_run("run-1")], "next_cursor": None},
    }
    client = _list_client(pages, requests)

    runs = list(client.iter_runs(config_id="cfg", limit=1))

    assert [run.run_id for run in runs] == ["run-3", "run-2", "run-1"]
    assert [request.url.params.get("cursor") for request in requests] == [None, "c1", "c2"]
    assert all(request.url.params["config_id"] == "cfg" for request in requests)
    assert all(request.url.params["limit"] == "1" for request in requests)


def test_iteration_refuses_a_cursor_that_does_not_advance() -> None:
    requests: list[httpx.Request] = []
    pages: dict[str | None, object] = {
        None: {"items": [], "next_cursor": "c1"},
        "c1": {"items": [], "next_cursor": "c1"},
    }
    client = _list_client(pages, requests)

    with pytest.raises(ProtocolError) as raised:
        list(client.iter_runs())
    assert raised.value.operation == "list_runs"


@pytest.mark.parametrize(
    ("call", "argument"),
    [
        (lambda client: client.list_runs(config_id="bad id"), "config_id"),
        (lambda client: client.list_runs(config_id="cfg", registry_version=0), "registry_version"),
        (lambda client: client.list_runs(limit=0), "limit"),
        (lambda client: client.list_runs(limit=201), "limit"),
        (lambda client: client.list_configs(limit=201), "limit"),
        (lambda client: client.list_config_versions("cfg", limit=201), "limit"),
        (lambda client: client.list_runs(cursor=""), "cursor"),
        (lambda client: client.list_configs(name=""), "name"),
        (lambda client: client.list_config_versions("cfg", limit=True), "limit"),
    ],
)
def test_list_arguments_are_refused_before_any_request(call: Callable[[SyncClient], object], argument: str) -> None:
    requests: list[httpx.Request] = []
    client = _list_client({}, requests)

    with pytest.raises(ClientInputError) as raised:
        call(client)
    assert raised.value.argument == argument
    assert requests == []


def test_list_runs_bare_array_is_a_protocol_error() -> None:
    requests: list[httpx.Request] = []
    client = _list_client({None: [_public_run("run-1")]}, requests)

    with pytest.raises(ProtocolError) as raised:
        client.list_runs()
    assert raised.value.operation == "list_runs"


def test_me_parses_the_principal() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, json={"actor": "operator", "administrator": True})

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    assert client.me() == PrincipalResource(actor="operator", administrator=True)
    assert [request.url.path for request in requests] == ["/api/version", "/api/me"]
    assert requests[1].headers["Authorization"] == f"Bearer {TOKEN}"


def test_list_configs_sends_name_limit_and_cursor_and_parses_the_page() -> None:
    requests: list[httpx.Request] = []
    config = {"config_id": "cfg", "created_at": NOW, "name": "from-netbox", "latest_version": 2}
    client = _list_client({"c1": {"items": [config], "next_cursor": None}}, requests)

    page = client.list_configs(name="from-netbox", limit=5, cursor="c1")

    assert isinstance(page, ConfigurationPage)
    assert page.items[0].name == "from-netbox"
    assert page.items[0].latest_version == 2
    assert page.next_cursor is None
    assert requests[0].url.path == "/api/configs"
    assert dict(requests[0].url.params) == {"name": "from-netbox", "limit": "5", "cursor": "c1"}


def test_iter_configs_follows_next_cursor_with_the_name_filter() -> None:
    requests: list[httpx.Request] = []
    pages: dict[str | None, object] = {
        None: {"items": [{"config_id": "a", "created_at": NOW, "name": "n"}], "next_cursor": "c1"},
        "c1": {"items": [{"config_id": "b", "created_at": NOW, "name": "n"}], "next_cursor": None},
    }
    client = _list_client(pages, requests)

    assert [config.config_id for config in client.iter_configs(name="n")] == ["a", "b"]
    assert all(request.url.params["name"] == "n" for request in requests)


def test_list_config_versions_sends_limit_and_cursor_and_parses_the_page() -> None:
    requests: list[httpx.Request] = []
    version = {
        "config_id": "cfg",
        "registry_version": 2,
        "configuration_checksum": "a" * 64,
        "created_at": NOW,
        "latest_run": {"run_id": "run-1", "phase": "planned", "outcome": None, "started_at": NOW},
        "latest_applied_run": None,
    }
    client = _list_client({"c1": {"items": [version], "next_cursor": "c2"}}, requests)

    page = client.list_config_versions("cfg", limit=1, cursor="c1")

    assert isinstance(page, ConfigurationVersionPage)
    assert page.items[0].latest_run is not None
    assert page.items[0].latest_run.run_id == "run-1"
    assert page.next_cursor == "c2"
    assert requests[0].url.path == "/api/configs/cfg/versions"
    assert dict(requests[0].url.params) == {"limit": "1", "cursor": "c1"}


def test_iter_config_versions_follows_next_cursor_until_null() -> None:
    requests: list[httpx.Request] = []

    def version(number: int) -> dict[str, object]:
        return {"config_id": "cfg", "registry_version": number, "configuration_checksum": "a" * 64, "created_at": NOW}

    pages: dict[str | None, object] = {
        None: {"items": [version(2)], "next_cursor": "c1"},
        "c1": {"items": [version(1)], "next_cursor": None},
    }
    client = _list_client(pages, requests)

    assert [item.registry_version for item in client.iter_config_versions("cfg")] == [2, 1]
    assert [request.url.params.get("cursor") for request in requests] == [None, "c1"]


def test_cancel_run_accepts_the_200_of_a_withdrawn_plan() -> None:
    """Withdrawing a finished plan is answered 200 with the run, not 202 (spec 014, User Story 4)."""
    base = _run()
    run = base["run"]
    assert isinstance(run, dict)
    withdrawn = {**base, "run": {**run, "phase": "cancelled"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        assert (request.method, request.url.path) == ("POST", "/api/runs/run-1/cancel")
        return httpx.Response(200, json=withdrawn)

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    resource = client.cancel_run("run-1", CancelRunRequest(reason="withdraw"), "key-withdraw")

    assert resource.run.phase == "cancelled"


def _event_item(event_id: str) -> dict[str, object]:
    return {
        "event_id": event_id,
        "event_type": "infrahub_sync.run.planned",
        "occurred_at": NOW,
        "actor": "alice",
        "operation": "plan",
        "outcome": "succeeded",
        "reason": None,
        "primary_resource": {"kind": "run", "id": "run-1"},
        "related": [{"kind": "account", "id": "alice"}, {"kind": "branch", "id": "main"}],
    }


def _events_client(pages: dict[str, object], requests: list[httpx.Request]) -> SyncClient:
    """Answer each event-list request with the page keyed by its ``offset`` query parameter."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        requests.append(request)
        return httpx.Response(200, json=pages[request.url.params.get("offset", "0")])

    return SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))


def test_list_events_sends_the_contract_query_and_parses_the_page() -> None:
    requests: list[httpx.Request] = []
    page_body = {"items": [_event_item("e-1")], "limit": 10, "offset": 5, "has_more": True}
    client = _events_client({"5": page_body}, requests)
    since = datetime(2026, 11, 6, 10, tzinfo=UTC)
    until = datetime(2026, 11, 6, 11, tzinfo=UTC)

    page = client.list_events(
        run_id="run-1",
        config_id="cfg",
        event_types=("infrahub_sync.run.accepted", "infrahub_sync.run.planned"),
        related=(("account", "alice"), ("branch", "main")),
        since=since,
        until=until,
        limit=10,
        offset=5,
    )

    assert isinstance(page, EventPage)
    assert (page.limit, page.offset, page.has_more) == (10, 5, True)
    (event,) = page.items
    assert isinstance(event, EventResource)
    assert (event.event_id, event.event_type, event.occurred_at) == (
        "e-1",
        "infrahub_sync.run.planned",
        datetime(2026, 8, 30, 12, tzinfo=UTC),
    )
    assert event.primary_resource is not None
    assert (event.primary_resource.kind, event.primary_resource.id) == ("run", "run-1")
    assert [(item.kind, item.id) for item in event.related] == [("account", "alice"), ("branch", "main")]
    assert requests[0].url.path == "/api/events"
    assert requests[0].url.params.multi_items() == [
        ("run_id", "run-1"),
        ("config_id", "cfg"),
        ("event_type", "infrahub_sync.run.accepted"),
        ("event_type", "infrahub_sync.run.planned"),
        ("related", "account:alice"),
        ("related", "branch:main"),
        ("since", since.isoformat()),
        ("until", until.isoformat()),
        ("limit", "10"),
        ("offset", "5"),
    ]
    assert requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


def test_list_events_without_arguments_sends_no_query() -> None:
    requests: list[httpx.Request] = []
    client = _events_client({"0": {"items": [], "limit": 50, "offset": 0, "has_more": False}}, requests)

    assert client.list_events() == EventPage(items=(), limit=50, offset=0, has_more=False)
    assert requests[0].url.query == b""


def test_iter_events_follows_offset_until_has_more_is_false() -> None:
    requests: list[httpx.Request] = []
    pages: dict[str, object] = {
        "0": {"items": [_event_item("e-1"), _event_item("e-2")], "limit": 2, "offset": 0, "has_more": True},
        "2": {"items": [_event_item("e-3"), _event_item("e-4")], "limit": 2, "offset": 2, "has_more": True},
        "4": {"items": [_event_item("e-5")], "limit": 2, "offset": 4, "has_more": False},
    }
    client = _events_client(pages, requests)

    events = list(client.iter_events(run_id="run-1", limit=2))

    assert [event.event_id for event in events] == ["e-1", "e-2", "e-3", "e-4", "e-5"]
    assert [request.url.params.get("offset") for request in requests] == [None, "2", "4"]
    assert all(request.url.params["run_id"] == "run-1" for request in requests)
    assert all(request.url.params["limit"] == "2" for request in requests)


def test_iter_events_refuses_a_page_that_does_not_advance() -> None:
    requests: list[httpx.Request] = []
    client = _events_client({"0": {"items": [], "limit": 50, "offset": 0, "has_more": True}}, requests)

    with pytest.raises(ProtocolError) as raised:
        list(client.iter_events())
    assert raised.value.operation == "list_events"


@pytest.mark.parametrize(
    ("call", "argument"),
    [
        (lambda client: client.list_events(run_id="bad id"), "run_id"),
        (lambda client: client.list_events(config_id="-bad"), "config_id"),
        (lambda client: client.list_events(event_types=("",)), "event_types"),
        (lambda client: client.list_events(related=(("account", ""),)), "related"),
        (lambda client: client.list_events(since=datetime(2026, 11, 6)), "since"),  # noqa: DTZ001 - deliberately naive.
        (lambda client: client.list_events(until=datetime(2026, 11, 6)), "until"),  # noqa: DTZ001 - deliberately naive.
        (lambda client: client.list_events(limit=0), "limit"),
        (lambda client: client.list_events(limit=201), "limit"),
        (lambda client: client.list_events(offset=-1), "offset"),
        (lambda client: client.list_events(offset=True), "offset"),
    ],
)
def test_event_list_arguments_are_refused_before_any_request(
    call: Callable[[SyncClient], object], argument: str
) -> None:
    requests: list[httpx.Request] = []
    client = _events_client({}, requests)

    with pytest.raises(ClientInputError) as raised:
        call(client)
    assert raised.value.argument == argument
    assert requests == []


def _log_page(**extra: object) -> dict[str, object]:
    return {
        "run_id": "run-1",
        "items": [
            {
                "stage": "plan",
                "attempt": 1,
                "timestamp": NOW,
                "level": "ERROR",
                "source": "infrahub_sync.service.flow",
                "message": "Branch `demo` does not exist in Infrahub.",
            }
        ],
        "limit": 50,
        "offset": 3,
        "has_more": False,
        "run_phase": "plan-failed",
        **extra,
    }


def _logs_client(response: httpx.Response, requests: list[httpx.Request]) -> SyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        requests.append(request)
        return response

    return SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))


def test_read_run_logs_sends_the_contract_query_and_parses_the_page() -> None:
    requests: list[httpx.Request] = []
    client = _logs_client(httpx.Response(200, json=_log_page()), requests)

    page = client.read_run_logs("run-1", stage="plan", limit=50, offset=3)

    assert isinstance(page, RunLogPage)
    assert (page.run_id, page.limit, page.offset, page.has_more, page.run_phase) == (
        "run-1",
        50,
        3,
        False,
        "plan-failed",
    )
    (line,) = page.items
    assert isinstance(line, RunLogLine)
    assert (line.stage, line.attempt, line.level, line.source) == ("plan", 1, "ERROR", "infrahub_sync.service.flow")
    assert line.timestamp == datetime(2026, 8, 30, 12, tzinfo=UTC)
    assert requests[0].url.path == "/api/runs/run-1/logs"
    assert requests[0].url.params.multi_items() == [("stage", "plan"), ("limit", "50"), ("offset", "3")]


def test_a_log_line_keeps_the_indentation_of_its_message() -> None:
    """A table or traceback line the service served keeps its leading and trailing spaces."""
    message = "    | Device | created |  "
    item = {**cast("list[dict[str, object]]", _log_page()["items"])[0], "message": message}
    client = _logs_client(httpx.Response(200, json=_log_page(items=[item])), [])

    (line,) = client.read_run_logs("run-1").items

    assert line.message == message


def test_the_service_emits_a_log_line_with_its_indentation() -> None:
    pytest.importorskip("fastapi")
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.service.models import public_run_log_page

    message = "    | Device | created |  "
    line = RunLogLine.model_validate({**cast("list[dict[str, object]]", _log_page()["items"])[0], "message": message})

    page = public_run_log_page("run-1", (line,), limit=50, offset=0, has_more=False, run_phase="planned")

    assert page.items[0].message == message


def test_read_run_logs_without_arguments_sends_no_query() -> None:
    requests: list[httpx.Request] = []
    client = _logs_client(httpx.Response(200, json=_log_page(items=[], offset=0, limit=200)), requests)

    page = client.read_run_logs("run-1")

    assert page.items == ()
    assert requests[0].url.query == b""


@pytest.mark.parametrize(("status", "code"), [(410, "log-expired"), (503, "log-unavailable"), (404, "run-not-found")])
def test_read_run_logs_maps_refusals_to_api_errors(status: int, code: str) -> None:
    body = {
        "error": {
            "code": code,
            "message": "the log of this run has expired",
            "status": status,
            "run_id": "run-1",
            "mutation_id": None,
        }
    }
    client = _logs_client(httpx.Response(status, json=body), [])

    with pytest.raises(APIError) as raised:
        client.read_run_logs("run-1")

    assert (raised.value.status, raised.value.code, raised.value.run_id) == (status, code, "run-1")


@pytest.mark.parametrize(
    ("call", "argument"),
    [
        (lambda client: client.read_run_logs("bad id"), "run_id"),
        (lambda client: client.read_run_logs("run-1", stage="deploy"), "stage"),
        (lambda client: client.read_run_logs("run-1", limit=0), "limit"),
        (lambda client: client.read_run_logs("run-1", limit=1001), "limit"),
        (lambda client: client.read_run_logs("run-1", offset=-1), "offset"),
        (lambda client: client.read_run_logs("run-1", offset=True), "offset"),
    ],
)
def test_read_run_logs_arguments_are_refused_before_any_request(
    call: Callable[[SyncClient], object], argument: str
) -> None:
    requests: list[httpx.Request] = []
    client = _logs_client(httpx.Response(200, json=_log_page()), requests)

    with pytest.raises(ClientInputError) as raised:
        call(client)
    assert raised.value.argument == argument
    assert requests == []


def _report_page(entries: list[dict[str, object]], *, next_offset: int | None) -> dict[str, object]:
    return {
        "run_id": "run-1",
        "plan_checksum": "a" * 64,
        "entries": entries,
        "offset": 0,
        "limit": 2,
        "total": 3,
        "next_offset": next_offset,
    }


@pytest.mark.parametrize(
    ("read", "route", "query"),
    [
        (
            lambda client: client.get_plan_problems(
                "run-1", offset=0, limit=2, problem_type="transform_failed", kind="DcimDevice"
            ),
            "problems",
            "offset=0&limit=2&problem_type=transform_failed&kind=DcimDevice",
        ),
        (lambda client: client.get_plan_left_out("run-1", limit=2), "left-out", "offset=0&limit=2"),
        (
            lambda client: client.get_plan_kept("run-1", limit=2, kind="IpamIPAddress"),
            "kept",
            "offset=0&limit=2&kind=IpamIPAddress",
        ),
        (
            lambda client: client.get_plan_left_out("run-1", limit=2, expected_checksum="a" * 64),
            "left-out",
            f"offset=0&limit=2&expected_checksum={'a' * 64}",
        ),
    ],
)
def test_the_plan_report_reads_send_paging_and_filters_and_parse_the_page(
    read: Callable[[SyncClient], object], route: str, query: str
) -> None:
    """Spec 007 T030: one page of a saved plan's problems, left-out or kept records."""
    requests: list[httpx.Request] = []
    entry: dict[str, object] = {"record": {"kind": "DcimDevice", "identity": {"name": "rtr1"}, "source_id": "1"}}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(200, json=_report_page([entry], next_offset=2))

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    page = cast("PlanReportPageResource", read(client))

    assert requests[-1].url.raw_path.decode() == f"/api/runs/run-1/plan/{route}?{query}"
    assert page.entries == (entry,)
    assert (page.total, page.next_offset) == (3, 2)


@pytest.mark.parametrize(("offset", "limit"), [(-1, 10), (0, 0), (0, 501), (0, True)])
def test_the_plan_report_reads_refuse_paging_outside_the_contract(offset: int, limit: int) -> None:
    requests: list[httpx.Request] = []
    client = _list_client({}, requests)

    with pytest.raises(ClientInputError):
        client.get_plan_problems("run-1", offset=offset, limit=limit)
    assert requests == []


@pytest.mark.parametrize("checksum", ["A" * 64, "a" * 63, "g" * 64, 7])
def test_the_plan_report_reads_refuse_a_malformed_expected_checksum(checksum: object) -> None:
    requests: list[httpx.Request] = []
    client = _list_client({}, requests)

    with pytest.raises(ClientInputError):
        client.get_plan_kept("run-1", expected_checksum=checksum)  # ty: ignore[invalid-argument-type]
    assert requests == []


def test_a_report_page_with_a_malformed_checksum_is_refused() -> None:
    with pytest.raises(pydantic.ValidationError):
        PlanReportPageResource.model_validate(_report_page([], next_offset=None) | {"plan_checksum": "not-a-checksum"})


@pytest.mark.parametrize("branch", [" main", "main ", "\tmain"])
def test_validate_config_refuses_a_branch_with_surrounding_whitespace(branch: str) -> None:
    requests: list[httpx.Request] = []
    client = _list_client({}, requests)

    with pytest.raises(ClientInputError):
        client.validate_config("cfg", 1, branch=branch)
    assert requests == []


def _configuration_check(**extra: object) -> dict[str, object]:
    return {
        "configuration_checksum": "b" * 64,
        "name": "edge-sync",
        "declared_content": {"format_version": 1, "configuration": {"name": "edge-sync"}},
        "destination_read": "not_requested",
        "destination_schema_fingerprint": None,
        "offset": 0,
        "limit": 256,
        "total_findings": 1,
        "next_offset": None,
        "findings": [{"code": "finding", "severity": "warning", "location": "/a", "message": "a finding"}],
        **extra,
    }


@pytest.mark.parametrize(
    ("request_fields", "body"),
    [
        pytest.param(
            {"configuration": {"format_version": 1, "configuration": {"name": "edge-sync"}}},
            {"configuration": {"format_version": 1, "configuration": {"name": "edge-sync"}}},
            id="configuration",
        ),
        pytest.param(
            {"document": "format_version: 1\nconfiguration:\n  name: edge-sync\n"},
            {"document": "format_version: 1\nconfiguration:\n  name: edge-sync\n"},
            id="document",
        ),
    ],
)
def test_check_configuration_posts_exactly_one_field_without_an_idempotency_key(
    request_fields: dict[str, object], body: dict[str, object]
) -> None:
    """contracts/sync-api.md: `POST /api/configs/validate` takes one of `configuration` and `document`."""
    requests: list[httpx.Request] = []
    client = _list_client({None: _configuration_check()}, requests)

    report = client.check_configuration(ConfigurationCheckRequest.model_validate(request_fields), offset=2, limit=3)

    (request,) = requests
    assert (request.method, request.url.path) == ("POST", "/api/configs/validate")
    assert dict(request.url.params) == {"offset": "2", "limit": "3"}
    assert json.loads(request.content) == body
    assert "Idempotency-Key" not in request.headers
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert isinstance(report, ConfigurationCheckResource)
    assert [finding.code for finding in report.findings] == ["finding"]


_CHECK_ID = "chk-" + "d" * 32


def _check_client(states: list[dict[str, object]], requests: list[httpx.Request]) -> SyncClient:
    """Answer a validation with a queued destination check job, then each read of the job with ``states``."""
    answers = iter(states)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        requests.append(request)
        if request.method == "POST":
            queued = {
                key: value
                for key, value in _configuration_check().items()
                if key in {"configuration_checksum", "findings"}
            }
            body = {**queued, "check_id": _CHECK_ID, "state": "queued", "offset": 0, "limit": 256}
            return httpx.Response(202, json={**body, "total_findings": 1, "next_offset": None})
        return httpx.Response(200, json=next(answers))

    return SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))


def _check_state(state: str, **extra: object) -> dict[str, object]:
    return {"check_id": _CHECK_ID, "state": state, "created_at": "2026-12-08T10:00:00Z", **extra}


def test_check_configuration_with_a_branch_queues_a_job_and_returns_its_result() -> None:
    """Spec 036, FR-022: the client queues the job, reads it until it is done, and returns the result."""
    requests: list[httpx.Request] = []
    client = _check_client(
        [
            _check_state("queued", worker_seen=True),
            _check_state("done", configuration_check=_configuration_check(destination_read="read")),
        ],
        requests,
    )

    report = client.check_configuration(
        ConfigurationCheckRequest(configuration={"format_version": 1}),
        offset=2,
        limit=3,
        branch="review",
        wait_seconds=5,
    )

    assert report.destination_read == "read"
    assert [(request.method, request.url.path) for request in requests] == [
        ("POST", "/api/configs/validate"),
        ("GET", f"/api/configs/checks/{_CHECK_ID}"),
        ("GET", f"/api/configs/checks/{_CHECK_ID}"),
    ]
    assert dict(requests[0].url.params) == {"offset": "2", "limit": "3", "branch": "review"}


def test_validate_config_with_destination_sends_destination_true() -> None:
    requests: list[httpx.Request] = []
    version_check = {
        "config_id": "cfg",
        "registry_version": 1,
        "configuration_checksum": "b" * 64,
        "findings": [],
        "offset": 0,
        "limit": 256,
        "total_findings": 0,
        "next_offset": None,
    }
    client = _check_client([_check_state("done", version_check=version_check)], requests)

    report = client.validate_config("cfg", 1, destination=True)

    assert report.total_findings == 0
    assert dict(requests[0].url.params) == {"offset": "0", "limit": "256", "destination": "true"}


def test_a_check_that_does_not_end_in_time_raises_with_its_identifier(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[httpx.Request] = []
    client = _check_client([_check_state("queued", worker_seen=False)] * 10, requests)
    monkeypatch.setattr("infrahub_sync.client.client.sleep", lambda _seconds: None)
    times = iter([0.0, 0.0, 10.0, 10.0, 10.0])
    monkeypatch.setattr("infrahub_sync.client.client.monotonic", lambda: next(times))

    with pytest.raises(DestinationCheckPendingError) as pending:
        client.check_configuration(
            ConfigurationCheckRequest(configuration={"format_version": 1}), branch="main", wait_seconds=5
        )

    assert (pending.value.check_id, pending.value.state, pending.value.worker_seen) == (_CHECK_ID, "queued", False)


def test_a_failed_check_raises_with_its_failure_type() -> None:
    requests: list[httpx.Request] = []
    client = _check_client(
        [_check_state("failed", failure="credential_unavailable", message="the sync worker could not get it")],
        requests,
    )

    with pytest.raises(DestinationCheckFailedError) as failed:
        client.validate_config("cfg", 1, branch="main")

    assert failed.value.failure == "credential_unavailable"


@pytest.mark.parametrize("target", [{"branch": "main"}, {"destination": True}], ids=["branch", "destination"])
@pytest.mark.parametrize("method", ["validate_config", "check_configuration"])
def test_a_refused_destination_check_raises_an_api_error_and_is_sent_once(
    method: str, target: dict[str, object]
) -> None:
    """The refusal of an account at its limit reaches the caller with its code, and no second request asks again."""
    posts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        posts.append(request)
        error = {"code": "destination-check-limit", "message": "text", "status": 429, "details": {"limit": 5}}
        return httpx.Response(429, json={"error": error})

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))
    subject = (
        ("cfg", 1) if method == "validate_config" else (ConfigurationCheckRequest(configuration={"format_version": 1}),)
    )

    with pytest.raises(APIError) as refused:
        getattr(client, method)(*subject, **target)

    assert (refused.value.status, refused.value.code) == (429, "destination-check-limit")
    assert refused.value.details == {"limit": 5}
    assert [request.method for request in posts] == ["POST"]


@pytest.mark.parametrize("wait_seconds", [0, -1.0, float("nan"), True])
@pytest.mark.parametrize("method", ["validate_config", "check_configuration"])
def test_a_wait_that_is_not_a_positive_duration_is_refused_before_a_check_starts(
    method: str, wait_seconds: float
) -> None:
    requests: list[httpx.Request] = []
    client = _check_client([_check_state("done", configuration_check=_configuration_check())], requests)

    def check() -> object:
        if method == "validate_config":
            return client.validate_config("cfg", 1, branch="main", wait_seconds=wait_seconds)
        return client.check_configuration(
            ConfigurationCheckRequest(configuration={"format_version": 1}), branch="main", wait_seconds=wait_seconds
        )

    with pytest.raises(ClientInputError) as refused:
        check()

    assert refused.value.argument == "wait_seconds"
    assert requests == []


@pytest.mark.parametrize("destination", ["false", 1, None])
@pytest.mark.parametrize(
    "method", ["validate_config", "check_configuration", "start_config_check", "start_configuration_check"]
)
def test_a_destination_flag_that_is_not_a_boolean_is_refused_before_a_request(method: str, destination: object) -> None:
    requests: list[httpx.Request] = []
    client = _check_client([_check_state("done", configuration_check=_configuration_check())], requests)
    request = ConfigurationCheckRequest(configuration={"format_version": 1})
    calls = {
        "validate_config": lambda: client.validate_config("cfg", 1, destination=destination),  # ty: ignore[invalid-argument-type]
        "check_configuration": lambda: client.check_configuration(request, destination=destination),  # ty: ignore[invalid-argument-type]
        "start_config_check": lambda: client.start_config_check("cfg", 1, destination=destination),  # ty: ignore[invalid-argument-type]
        "start_configuration_check": lambda: client.start_configuration_check(request, destination=destination),  # ty: ignore[invalid-argument-type]
    }

    with pytest.raises(ClientInputError) as refused:
        calls[method]()

    assert refused.value.argument == "destination"
    assert requests == []


def test_read_destination_check_pages_the_result() -> None:
    requests: list[httpx.Request] = []
    client = _check_client([_check_state("done", configuration_check=_configuration_check())], requests)

    client.read_destination_check(_CHECK_ID, offset=4, limit=2)

    assert dict(requests[0].url.params) == {"offset": "4", "limit": "2"}
    with pytest.raises(ClientInputError):
        client.read_destination_check("not-a-check")


def test_check_configuration_without_a_branch_sends_no_branch() -> None:
    requests: list[httpx.Request] = []
    client = _list_client({None: _configuration_check()}, requests)

    client.check_configuration(ConfigurationCheckRequest(configuration={"format_version": 1}))

    assert dict(requests[0].url.params) == {"offset": "0", "limit": "256"}


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({"offset": -1}, id="negative-offset"),
        pytest.param({"limit": 0}, id="zero-limit"),
        pytest.param({"limit": 257}, id="limit-over-256"),
        pytest.param({"branch": " main"}, id="untrimmed-branch"),
        pytest.param({"branch": ""}, id="empty-branch"),
    ],
)
def test_check_configuration_refuses_bad_page_or_branch_arguments_before_sending(arguments: dict[str, object]) -> None:
    requests: list[httpx.Request] = []
    client = _list_client({}, requests)

    with pytest.raises(ClientInputError):
        client.check_configuration(ConfigurationCheckRequest(configuration={"format_version": 1}), **arguments)  # ty: ignore[invalid-argument-type]
    assert requests == []


def test_check_configuration_v2_refusal_is_a_configs_api_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            422,
            json={
                "error": {
                    "code": "validation",
                    "message": "run infrahub-sync configs convert",
                    "status": 422,
                    "family": "validation",
                    "reason": "v2_configuration",
                }
            },
        )

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(ConfigsAPIError) as raised:
        client.check_configuration(ConfigurationCheckRequest(document="source: {}\ndestination: {}\n"))

    assert raised.value.status == 422
    assert raised.value.reason == "v2_configuration"


def test_a_sync_configuration_the_parser_refused_is_a_configs_api_error_with_its_findings() -> None:
    """Spec 036 T031: the reason and each place reach the CLI, which prints `reason:` and `finding:`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json=_version())
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "configs-request",
                    "message": "the configuration service refused the request",
                    "status": 400,
                    "family": "request",
                    "reason": "invalid_configuration",
                    "details": {
                        "findings": [
                            {
                                "code": "invalid-configuration",
                                "severity": "error",
                                "location": "/format_version",
                                "message": "invalid value",
                            }
                        ]
                    },
                }
            },
        )

    client = SyncClient("https://example.test", TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(ConfigsAPIError) as raised:
        client.check_configuration(ConfigurationCheckRequest(document="format_version: 7\n"))

    assert (raised.value.status, raised.value.reason) == (400, "invalid_configuration")
    assert [(finding.code, finding.location) for finding in raised.value.findings] == [
        ("invalid-configuration", "/format_version")
    ]
