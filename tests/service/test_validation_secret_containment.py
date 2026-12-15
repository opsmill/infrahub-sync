"""A collected secret never reaches a serialized configuration validation finding.

Diagnostics quote caller-declared keys, and the length bounds cut one before a later
whole-value match could find it. Every case drives the real router and the serialized response,
because that is the only place the producer's redaction and the boundary's redaction are both
in force.

Two ways in, for two different reasons. A secret shaped like a declared name reaches the
findings through the real producer, so those cases go through `build_app`. A secret that the
declared-name grammar cannot express is injected as a `ValidationFinding` behind the route
instead: the route's redaction of a report it did not produce is the thing under test, and each
such case first asserts the value is really collected and really present before the boundary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from fastapi.testclient import TestClient

from infrahub_sync.configuration import capabilities as capabilities_module
from infrahub_sync.configuration.capabilities import AdapterCode
from infrahub_sync.configuration.models import ValidationFinding, safe_pointer_component
from infrahub_sync.execution import MIN_SECRET_LENGTH, collect_secret_values
from infrahub_sync.product_store import configs, local_product_projection
from infrahub_sync.product_store.configs import ValidationReport
from infrahub_sync.service import config_routes as config_routes_module
from infrahub_sync.service import serve
from infrahub_sync.service.app import create_app
from infrahub_sync.service.config_routes import ConfigurationRoutes
from infrahub_sync.service.orchestration import Submission
from infrahub_sync.service.service import RunService
from infrahub_sync.service.settings import ADMIN_ACCOUNT_PASSWORD_ENV, ADMIN_ACCOUNT_TOKEN_ENV
from tests.configuration.validation_configurations import DESTINATION_CREDENTIAL, SOURCE_CREDENTIAL
from tests.declaration_sources import (
    InMemoryDeclarationSource,
    changed_declaration,
    packaged_declaration,
    packaged_with,
)
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.service.accounts import seed_accounts

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection
    from infrahub_sync.product_store.models import ConfigurationVersion

BEARER = "administrator-bearer-token-0001"
SOURCE_SETTINGS = "/configuration/source/settings"

# The declared setting name grammar is `[a-z][a-z0-9_]*`, so a secret only reaches these
# findings as a key when it has that shape — which a hex or base32 token does.
SHORT_SECRET = "canary" + "a" * 4
BOUND_SECRET = "canary" + "b" * 58
LONG_SECRET = "canary" + "c" * 94

# A declared credential path deep enough that the pointer it builds passes the finding text
# bound, with a secret as its last component. The bound then cuts through that component, and a
# whole-value match at the final boundary cannot find the prefix left behind.
NESTED_SECRET = "canary" + "n" * 58
NESTED_BRANCHES = tuple(f"deep{letter * 55}" for letter in "xyz")
NESTED_CREDENTIAL_PATH = ".".join((*NESTED_BRANCHES, NESTED_SECRET))

# A declared adapter name longer than the finding text bound. The name is caller content and
# reaches the missing-adapter message whole, so the bound cuts through it unless it is redacted
# first. The grammar an adapter name must satisfy is `[a-z][a-z0-9_-]*`, with no length cap.
ADAPTER_NAME_SECRET = "canary" + "m" * 294

# A collected value whose last character is a space. `ValidationFinding` declares
# `str_strip_whitespace`, so the model drops that space when it stores the message — and a
# whole-value match at any later boundary then looks for a string the message no longer
# contains. The value has to sit at the end of the message for the strip to reach it, which an
# omission reason does.
TRAILING_SPACE_SECRET = "canary-trailing-space-" + "t" * 50 + " "

# Collected values whose shape a declared key cannot have. Each is exactly what
# `collect_secret_values` collects — for the URL that is the userinfo rather than the whole
# value — so a case here asserts the removal of a value the boundary really holds.
SHAPED_SECRETS = {
    "unicode": "cänary-sécret-" + "d" * 60,
    "quoted": "canary\"quoted'secret-" + "e" * 50,
    "escaped": "canary/slash~tilde-" + "f" * 50,
    "url-userinfo": "canaryuser:canarypassword0002",
}


def _configuration(*, undeclared: str | None = None) -> dict[str, Any]:
    """One valid sync configuration whose blocks each name a stored credential.

    With `undeclared`, the source declares one more setting under that name.
    """
    settings: dict[str, Any] = {"url": "https://demo.netbox.dev"}
    if undeclared is not None:
        settings[undeclared] = "declared at registration"
    return {
        "format_version": 1,
        "configuration": {
            "name": "secret-containment",
            "source": {"name": "netbox", "credential": SOURCE_CREDENTIAL, "settings": settings},
            "destination": {
                "name": "infrahub",
                "credential": DESTINATION_CREDENTIAL,
                "settings": {"url": "http://localhost:8000"},
            },
        },
    }


def _projection(tmp_path: Path) -> ProductProjection:
    """A store that holds the two credentials the sync configuration names, so registration accepts it."""
    projection = local_product_projection(tmp_path)
    create_stored_credential_names(projection, SOURCE_CREDENTIAL, DESTINATION_CREDENTIAL)
    return projection


def _nested_configuration() -> dict[str, Any]:
    """A valid sync configuration carrying a plain value at the deep path, so registration accepts it."""
    sync_configuration = _configuration()
    settings = sync_configuration["configuration"]["source"]["settings"]
    leaf: dict[str, Any] = {NESTED_SECRET: "declared at registration"}
    for branch in reversed(NESTED_BRANCHES[1:]):
        leaf = {branch: leaf}
    settings[NESTED_BRANCHES[0]] = leaf
    return sync_configuration


def _renderings(secret: str) -> set[str]:
    """Every known rendering a boundary must remove: raw, pointer-escaped, JSON and repr."""
    escaped = safe_pointer_component(secret)
    return {secret, escaped, json.dumps(escaped, ensure_ascii=True)[1:-1], repr(secret)[1:-1]}


def _injected_report(secret: str) -> ValidationReport:
    """One report carrying `secret` where a producer would put caller content.

    The pointer grammar refuses "/" and "~" outside an escape, so the location carries the
    escaped form and the message carries the raw one — the two shapes a real finding has.
    """
    return ValidationReport(
        config_id="injected",
        registry_version=1,
        configuration_checksum="c" * 64,
        findings=(
            ValidationFinding(
                code="undeclared-setting",
                severity="error",
                location=f"/configuration/source/settings/{safe_pointer_component(secret)}",
                message=f"setting {secret} is undeclared",
            ),
        ),
        destination_schema_fingerprint=None,
    )


class _Orchestration:  # pylint: disable=too-few-public-methods
    """The run service's collaborator, which no case here calls."""

    async def submit(self, parameters: dict[str, object], *, idempotency_key: str) -> Submission:  # noqa: ARG002, PLR6301
        return Submission(flow_run_id="unused", state="pending")


def _validate_injected(tmp_path: Path, report: ValidationReport) -> dict[str, Any]:
    """Serialize `report` through the real route, router and HTTP response.

    Only the application service behind the route is replaced. The route's own secret set, its
    redaction of the selected page, and the response model are the production ones.
    """
    projection = local_product_projection(tmp_path)
    resolver = seed_accounts(projection, {"admin": {"token": BEARER, "administrator": True}}).resolver
    secrets = tuple(dict.fromkeys((*collect_secret_values(), *resolver.secret_values)))

    class _Service:
        ConfigsError = configs.ConfigsError
        ConfigsRequestError = configs.ConfigsRequestError
        ConfigsValidationError = configs.ConfigsValidationError
        ConfigsNotFoundError = configs.ConfigsNotFoundError
        ConfigsStorageError = configs.ConfigsStorageError
        ConfigsInternalError = configs.ConfigsInternalError
        ConfigsNameInUseError = configs.ConfigsNameInUseError

        @staticmethod
        def validate(**_kwargs: object) -> ValidationReport:
            return report

    routes = ConfigurationRoutes(product_projection=projection, service=_Service(), secrets=secrets)
    application = create_app(RunService(projection, _Orchestration(), secrets=secrets), resolver, routes)  # ty: ignore[invalid-argument-type]
    response = TestClient(application).post(
        f"/configs/{report.config_id}/versions/{report.registry_version}/validate",
        headers={"Authorization": f"Bearer {BEARER}"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _longest_exposed_prefix(secret: str, body: str) -> int:
    """The length of the longest leading run of `secret` that `body` still contains.

    Redaction and the length bounds are both lossy, so "the whole value is absent" is too weak
    a property: a bound that cuts through an unredacted component leaves a prefix, and whole-value
    matching at any later boundary cannot find one. Zero means nothing of the value survived.
    """
    return next((cut for cut in range(len(secret), 0, -1) if secret[:cut] in body), 0)


@dataclass(frozen=True)
class _Facts:
    """The declarations that validation reads, and the code that Sync selects by adapter name."""

    declarations: InMemoryDeclarationSource
    code: Mapping[str, AdapterCode] = field(default_factory=lambda: dict(_SHIPPED_CODE))


# The code that Sync selects by adapter name, as it ships.
_SHIPPED_CODE = dict(capabilities_module.ADAPTER_CODE)


def _capabilities(*, allowed: tuple[str, ...], credential_paths: tuple[str, ...]) -> _Facts:
    """The packaged declarations with netbox's source surface widened by the named settings."""
    netbox = packaged_declaration("netbox")
    widened = changed_declaration(
        "netbox",
        allowed_settings=(*netbox.allowed_settings, *(name for name in allowed if name not in netbox.allowed_settings)),
        credential_setting_paths=(*netbox.credential_setting_paths, *credential_paths),
    )
    return _Facts(packaged_with(widened))


def _named_source_configuration(adapter_name: str) -> dict[str, Any]:
    """A valid sync configuration whose source role names `adapter_name`.

    No stored credential has fields for an adapter that has no declaration, so the source
    names no credential.
    """
    sync_configuration = _configuration()
    del sync_configuration["configuration"]["source"]["credential"]
    sync_configuration["configuration"]["source"]["name"] = adapter_name
    return sync_configuration


def _with_source_adapter(adapter_name: str, overrides: Mapping[str, Any] | None = None) -> _Facts:
    """The packaged declarations plus a source adapter declared under `adapter_name`.

    `overrides` re-declare that adapter's surface, which is how each drift case below is
    produced: the sync configuration registers against the declaration, then the declaration changes.
    A `validator` is code, which a declaration does not carry, so it becomes the code that
    Sync selects for the adapter name.
    """
    fields = dict(overrides or {})
    validator = fields.pop("validator", None)
    declaration = changed_declaration("netbox", name=adapter_name, **fields)
    code = dict(_SHIPPED_CODE)
    if validator is not None:
        code[adapter_name] = AdapterCode(validator=validator)
    return _Facts(packaged_with(declaration), code)


def _raising_validator(_configuration: Any, _role: Any) -> Any:  # noqa: ANN401 — adapter validator contract
    """An adapter-owned validator that fails, so its containment finding names the adapter."""
    msg = "validator exploded"
    raise RuntimeError(msg)


# Each case: a declaration override applied *after* registration, keyed by the finding code the
# resulting drift produces. All three quote the registered adapter name in their message.
ADAPTER_NAME_DRIFT: dict[str, dict[str, Any]] = {
    "adapter-role-mismatch": {"roles": ("destination",)},
    "undeclared-setting": {"allowed_settings": ("token",)},
    "adapter-validator-finding": {"validator": _raising_validator},
}


def _install(monkeypatch: pytest.MonkeyPatch, facts: _Facts) -> None:
    """Give the configuration routes one set of declarations, and Sync one set of adapter code."""
    monkeypatch.setattr(config_routes_module, "PACKAGED_DECLARATIONS", facts.declarations)
    monkeypatch.setattr(capabilities_module, "ADAPTER_CODE", facts.code)


def _register(projection: ProductProjection, sync_configuration: dict[str, Any]) -> configs.RegisteredConfiguration:
    """Register a sync configuration with the declarations that `_install` gave the configuration routes."""
    return configs.register(
        sync_configuration=sync_configuration,
        projection=projection,
        declarations=config_routes_module.PACKAGED_DECLARATIONS,
    )


def _register_then_narrow(
    monkeypatch: pytest.MonkeyPatch,
    projection: ProductProjection,
    *,
    undeclared: str,
    credential_path: str | None = None,
) -> ConfigurationVersion:
    """Register while the declaration accepts the settings, then withdraw them from it.

    Revalidating a persisted version against the *current* declaration is the product's own
    contract, and it is the only way a registered sync configuration reports these families. With
    `credential_path`, the sync configuration holds a plain value at that setting, and the declaration
    first accepts the setting as a plain one, then declares it as a credential setting: the
    value is then reported as `inline-credential-value`, in a message that holds its pointer.
    """
    if credential_path is None:
        _install(monkeypatch, _capabilities(allowed=(undeclared,), credential_paths=()))
        registered = _register(projection, _configuration(undeclared=undeclared))
        _install(monkeypatch, _capabilities(allowed=(), credential_paths=()))
        return registered.version
    _install(monkeypatch, _capabilities(allowed=(undeclared, credential_path), credential_paths=()))
    sync_configuration = _configuration(undeclared=undeclared)
    sync_configuration["configuration"]["source"]["settings"][credential_path] = "declared at registration"
    registered = _register(projection, sync_configuration)
    _install(monkeypatch, _capabilities(allowed=(credential_path,), credential_paths=(credential_path,)))
    return registered.version


def _validate(
    monkeypatch: pytest.MonkeyPatch, projection: ProductProjection, version: ConfigurationVersion
) -> dict[str, Any]:
    """Drive the real serialized validation response for the one registered version."""
    monkeypatch.setenv(ADMIN_ACCOUNT_PASSWORD_ENV, "administrator-password-0001")
    monkeypatch.setenv(ADMIN_ACCOUNT_TOKEN_ENV, BEARER)
    app = serve.build_app(projection_factory=lambda: projection, start_check=lambda _pool: None)
    response = TestClient(app).post(
        f"/configs/{version.config_id}/versions/{version.registry_version}/validate",
        headers={"Authorization": f"Bearer {BEARER}"},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every canary in place before `build_app` collects them."""
    monkeypatch.setenv("SYNC_SHORT_TOKEN", SHORT_SECRET)
    monkeypatch.setenv("SYNC_BOUND_TOKEN", BOUND_SECRET)
    monkeypatch.setenv("SYNC_LONG_TOKEN", LONG_SECRET)
    monkeypatch.setenv("SYNC_NESTED_TOKEN", NESTED_SECRET)
    monkeypatch.setenv("SYNC_ADAPTER_TOKEN", ADAPTER_NAME_SECRET)
    monkeypatch.setenv("SYNC_TRAILING_TOKEN", TRAILING_SPACE_SECRET)
    monkeypatch.setenv("SYNC_UNICODE_TOKEN", SHAPED_SECRETS["unicode"])
    monkeypatch.setenv("SYNC_QUOTED_TOKEN", SHAPED_SECRETS["quoted"])
    monkeypatch.setenv("SYNC_ESCAPED_TOKEN", SHAPED_SECRETS["escaped"])
    # Name-blind: the userinfo of any URL-shaped value is collected whatever the variable is called.
    monkeypatch.setenv("SYNC_ENDPOINT", f"https://{SHAPED_SECRETS['url-userinfo']}@example.invalid/api")


@pytest.mark.parametrize(
    ("description", "secret"),
    [("shorter than the bound", SHORT_SECRET), ("exactly the bound", BOUND_SECRET), ("longer than it", LONG_SECRET)],
)
@pytest.mark.parametrize("path", ["/configs", "/configs/validate"])
def test_a_secret_named_setting_is_absent_from_the_findings_of_a_refused_configuration(  # noqa: PLR0913, PLR0917 - parametrized
    description: str,
    secret: str,
    path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    environment: None,
) -> None:
    """A refused registration returns its findings (spec 031, FR-025), and they hold no collected value."""
    _ = description, environment
    projection = _projection(tmp_path)
    monkeypatch.setenv(ADMIN_ACCOUNT_PASSWORD_ENV, "administrator-password-0001")
    monkeypatch.setenv(ADMIN_ACCOUNT_TOKEN_ENV, BEARER)
    app = serve.build_app(projection_factory=lambda: projection, start_check=lambda _pool: None)

    response = TestClient(app).post(
        path,
        headers={"Authorization": f"Bearer {BEARER}", "Idempotency-Key": "refused-configuration-findings"},
        json={"configuration": _configuration(undeclared=secret)},
    )

    assert response.status_code == 422, response.text
    findings = response.json()["error"]["details"]["findings"]
    assert [finding["code"] for finding in findings] == ["undeclared-setting"]
    body = response.text
    assert secret not in body, f"the whole secret reached the response:\n{body}"
    assert secret[:64] not in body, f"a bounded prefix of the secret reached the response:\n{body}"


@pytest.mark.parametrize(
    ("description", "secret"),
    [("shorter than the bound", SHORT_SECRET), ("exactly the bound", BOUND_SECRET), ("longer than it", LONG_SECRET)],
)
def test_a_secret_named_setting_is_absent_from_the_serialized_findings(
    description: str,
    secret: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    environment: None,
) -> None:
    """A declared key carrying a collected value never reaches the response, at any length."""
    _ = description, environment
    projection = _projection(tmp_path)
    version = _register_then_narrow(monkeypatch, projection, undeclared=secret)

    body = json.dumps(_validate(monkeypatch, projection, version))

    assert secret not in body, f"the whole secret reached the response:\n{body}"
    assert secret[:64] not in body, f"a bounded prefix of the secret reached the response:\n{body}"


def test_both_reproduced_finding_families_are_reported_and_carry_no_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """The two families the defect was reproduced in are still produced, and are safe."""
    _ = environment
    projection = _projection(tmp_path)
    version = _register_then_narrow(monkeypatch, projection, undeclared=LONG_SECRET, credential_path=BOUND_SECRET)

    report = _validate(monkeypatch, projection, version)
    codes = {finding["code"] for finding in report["findings"]}
    body = json.dumps(report)

    assert "undeclared-setting" in codes, report
    assert "inline-credential-value" in codes, report
    for secret in (LONG_SECRET, BOUND_SECRET):
        assert secret not in body
        assert secret[:64] not in body


@pytest.mark.parametrize("shape", sorted(SHAPED_SECRETS), ids=sorted(SHAPED_SECRETS))
def test_a_collected_value_of_any_shape_is_removed_from_the_serialized_findings(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """Escaping, Unicode, quote and URL-userinfo shapes leave the boundary in no rendering.

    The declared-name grammar is `[a-z][a-z0-9_]*`, so none of these shapes can reach a finding
    as a declared *key*. They reach one as declared *free text*: an omission's `reason` is
    caller-supplied, bounded only by length and printability, and the intentional-omission
    producer renders it verbatim into a finding message. So this drives the real path — a
    registered configuration, revalidated through `configs.validate`, serialized by the real
    `ConfigurationRoutes` — rather than a report handed to the route ready-made.

    Two guards keep the case honest per shape: the value is asserted to be one the environment
    scan really collects, and the producer's own pre-redaction output is asserted to carry a
    rendering of it before the response is asserted not to.
    """
    _ = environment
    secret = SHAPED_SECRETS[shape]
    assert secret in collect_secret_values(), f"{secret!r} is not collected, so nothing would redact it"

    projection = _projection(tmp_path)
    sync_configuration = _configuration()
    sync_configuration["omissions"] = [{"kind": "BuiltinTag", "reason": f"Q-002 {secret}"}]
    registered = _register(projection, sync_configuration)

    # What the producer emits with no secrets supplied — the leak this boundary must remove.
    pre_redaction = configs.validate(
        config_id=registered.version.config_id,
        registry_version=registered.version.registry_version,
        projection=projection,
    )
    serialized_before = json.dumps([finding.model_dump(mode="json") for finding in pre_redaction.findings])
    exposed_before = {rendering for rendering in _renderings(secret) if rendering in serialized_before}
    assert exposed_before, (
        f"the producer emitted no rendering of {secret!r}, so this case would pass vacuously:\n{serialized_before}"
    )

    body = json.dumps(_validate(monkeypatch, projection, registered.version))

    for rendering in exposed_before:
        assert rendering not in body, f"{rendering!r} survived the boundary:\n{body}"


def test_two_secret_named_settings_stay_distinguishable_after_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """Redaction is lossy, so two pointers it maps together keep the existing location tag."""
    _ = environment
    projection = _projection(tmp_path)
    version = _register_then_narrow(monkeypatch, projection, undeclared=LONG_SECRET, credential_path=BOUND_SECRET)

    report = _validate(monkeypatch, projection, version)
    redacted = [
        finding["location"] for finding in report["findings"] if finding["location"].startswith(SOURCE_SETTINGS)
    ]

    assert len(redacted) == len(set(redacted)), f"two redacted pointers collapsed onto one: {redacted}"
    assert all(location != SOURCE_SETTINGS for location in redacted)


def test_the_stable_machine_fields_survive_redaction_byte_for_byte(tmp_path: Path, environment: None) -> None:
    """Every closed-vocabulary field leaves the boundary as the exact value that entered it.

    Compared against the pre-redaction report rather than against a set of permitted values: an
    environment holding a collected value equal to a code or a checksum would rewrite one of
    these into something an allowed-set check still accepts.
    """
    _ = environment
    pre_redaction = _injected_report(SHAPED_SECRETS["quoted"])

    report = _validate_injected(tmp_path, pre_redaction)

    assert report["config_id"] == pre_redaction.config_id
    assert report["registry_version"] == pre_redaction.registry_version
    assert report["configuration_checksum"] == pre_redaction.configuration_checksum
    assert report["destination_schema_fingerprint"] == pre_redaction.destination_schema_fingerprint
    assert [finding["code"] for finding in report["findings"]] == [finding.code for finding in pre_redaction.findings]
    assert [finding["severity"] for finding in report["findings"]] == [
        finding.severity for finding in pre_redaction.findings
    ]


def test_a_withdrawn_adapter_declaration_never_exposes_an_adapter_name_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """Declaration drift reports the adapter name, and the message bound must not cut it.

    Registering against a declared adapter and revalidating after that declaration is withdrawn
    is the product's own current-declaration contract. The name is caller content, so a name
    longer than the finding text bound leaves a prefix unless it is redacted before bounding.
    """
    _ = environment
    projection = _projection(tmp_path)
    _install(monkeypatch, _with_source_adapter(ADAPTER_NAME_SECRET))
    registered = _register(projection, _named_source_configuration(ADAPTER_NAME_SECRET))
    _install(monkeypatch, _Facts(packaged_with()))

    report = _validate(monkeypatch, projection, registered.version)
    body = json.dumps(report)

    assert any(finding["code"] == "missing-adapter" for finding in report["findings"]), report
    assert _longest_exposed_prefix(ADAPTER_NAME_SECRET, body) < MIN_SECRET_LENGTH, (
        f"a prefix of the declared adapter name survived the message bound:\n{body}"
    )


@pytest.mark.parametrize("code", sorted(ADAPTER_NAME_DRIFT), ids=sorted(ADAPTER_NAME_DRIFT))
def test_a_registered_adapter_name_never_reaches_a_finding_message_unredacted(
    code: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    environment: None,
) -> None:
    """A declared adapter name is caller content wherever a finding quotes it.

    Once a sync configuration registers against a declaration, the capability's own `adapter_name` *is*
    the caller's string — the table is keyed by it. Every producer that quotes it therefore
    quotes caller content, and a name longer than the finding text bound leaves a prefix.
    """
    _ = environment
    projection = _projection(tmp_path)
    _install(monkeypatch, _with_source_adapter(ADAPTER_NAME_SECRET))
    registered = _register(projection, _named_source_configuration(ADAPTER_NAME_SECRET))
    _install(monkeypatch, _with_source_adapter(ADAPTER_NAME_SECRET, ADAPTER_NAME_DRIFT[code]))

    report = _validate(monkeypatch, projection, registered.version)
    body = json.dumps(report)

    assert any(finding["code"] == code for finding in report["findings"]), report
    assert _longest_exposed_prefix(ADAPTER_NAME_SECRET, body) < MIN_SECRET_LENGTH, (
        f"a prefix of the registered adapter name survived the message bound:\n{body}"
    )


def test_an_omission_reason_ending_in_whitespace_never_exposes_a_secret_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """Model normalization is a lossy transform, and it runs before whole-value redaction.

    `ValidationFinding` declares `str_strip_whitespace`, so a message ending in a collected
    value that itself ends in a space is stored one character shorter than the value. Every
    later boundary matches whole values, so it finds nothing and the remaining characters
    serialize. Redaction has to happen on the complete component, before the model sees it.
    """
    _ = environment
    assert TRAILING_SPACE_SECRET in collect_secret_values(), (
        "the trailing-space value is not collected, so nothing would redact it"
    )

    projection = _projection(tmp_path)
    sync_configuration = _configuration()
    sync_configuration["omissions"] = [{"kind": "BuiltinTag", "reason": TRAILING_SPACE_SECRET}]
    registered = _register(projection, sync_configuration)

    report = _validate(monkeypatch, projection, registered.version)
    body = json.dumps(report)

    assert any(finding["code"] == "intentional-omission" for finding in report["findings"]), report
    assert _longest_exposed_prefix(TRAILING_SPACE_SECRET, body) < MIN_SECRET_LENGTH, (
        f"a prefix of the trailing-space secret survived model normalization:\n{body}"
    )


def test_a_deep_declared_credential_path_never_exposes_a_secret_component_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: None
) -> None:
    """The pointer bound must never cut through an unredacted declared component.

    The path is declared by the adapter capability rather than by the sync configuration, so it does not
    reach the finding through the declared-content walk. It is bounded all the same, and a cut
    through a secret component leaves a prefix no whole-value match can remove.
    """
    _ = environment
    projection = _projection(tmp_path)
    _install(monkeypatch, _capabilities(allowed=(NESTED_BRANCHES[0],), credential_paths=()))
    registered = _register(projection, _nested_configuration())
    _install(
        monkeypatch,
        _capabilities(allowed=(NESTED_BRANCHES[0],), credential_paths=(NESTED_CREDENTIAL_PATH,)),
    )

    report = _validate(monkeypatch, projection, registered.version)
    body = json.dumps(report)

    assert any(finding["code"] == "inline-credential-value" for finding in report["findings"]), report
    assert _longest_exposed_prefix(NESTED_SECRET, body) < MIN_SECRET_LENGTH, (
        f"a prefix of the declared secret component survived the pointer bound:\n{body}"
    )
