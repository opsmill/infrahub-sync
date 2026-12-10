# pylint: disable=too-many-lines  # the configuration routes, their refusals and the receipts of their mutations
"""HTTP-only adapter for the shared configuration application service."""

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from functools import wraps
from hashlib import sha256
from typing import Annotated, Any, Literal, cast
from uuid import uuid4

import yaml
from fastapi import APIRouter, Depends, Query
from fastapi import Path as APIPath
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from infrahub_sync.client.errors import CONFIGURATION_NAME_IN_USE, configuration_name_in_use_message
from infrahub_sync.client.models import (
    ConfigurationCheckResource,
    ConfigurationPage,
    ConfigurationSummaryResource,
    ConfigurationVersionPage,
    ConfigurationVersionResource,
    ConfigurationVersionSummaryResource,
    RegisteredConfigurationResource,
    RegisteredVersionResource,
    ValidationReportResource,
)
from infrahub_sync.configuration import ValidationFinding
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DeclarationSource
from infrahub_sync.configuration.credential_admission import STORED_CREDENTIAL_CODES, StoredCredentialFinding
from infrahub_sync.configuration.removed_credential_format import CREDENTIAL_FORMAT_REMOVED_REASON
from infrahub_sync.configuration.schema_validation import DestinationSchemaOptions
from infrahub_sync.configuration.storage import UNSUPPORTED_STORE_REASON
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    AuditEvent,
    ConfigurationSummary,
    ConfigurationVersion,
    MutationReceipt,
    ProductProjection,
    ProductStoreProviderError,
    ReceiptAnswer,
    configs,
)
from infrahub_sync.product_store.models import MAX_REGISTRY_VERSION

from .auth import Principal
from .events import (
    CONFIG_REGISTERED,
    CONFIG_VERSION_REGISTERED,
    CONFIG_VERSION_RETRIEVED,
    config_decision_type,
    config_event,
)
from .models import ConfigErrorEnvelope, ConfigMutationRequest, ErrorEnvelope
from .paging import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MIN_LIMIT,
    FilterValue,
    decode_cursor,
    encode_cursor,
    timestamp_cursor,
    timestamp_key,
    version_key,
)
from .permissions import Permission
from .service import REASON_REFUSED_MESSAGE, ServiceAPIError, is_free_text

CONFIG_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
# The errors the two registration routes declare: a refused request, authentication and
# authorization, and a name or an idempotency key in use. A 400 is a `ConfigErrorEnvelope` of the
# family `request`. A 422 has two bodies: a request that does not match the API schema is an
# `ErrorEnvelope`, and a sync configuration that the validation refuses is a `ConfigErrorEnvelope`.
# The refusals of the adapter version that answer 422: the request cannot succeed as it is sent.
_MUTATION_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ConfigErrorEnvelope,
        "description": (
            "The request sets both or neither of `configuration` and `document`, or `document` is not a YAML "
            "or JSON mapping (`ConfigErrorEnvelope`, family `request`)."
        ),
    },
    **{status: {"model": ErrorEnvelope} for status in (401, 403, 409)},
    422: {
        "model": ErrorEnvelope | ConfigErrorEnvelope,
        "description": (
            "The request does not match the API schema (`ErrorEnvelope`), or the validation refused "
            "the sync configuration (`ConfigErrorEnvelope`, family `validation`)."
        ),
    },
}
# Most findings one validation-report page returns, and the default page size.
_MAX_VALIDATION_FINDINGS_PAGE = 256


# The refusal of a document that is not a mapping with string keys, or whose YAML aliases expand
# past `_MAX_DOCUMENT_VALUES` values (`POST /configs/validate`).
INVALID_CONFIGURATION_REASON = "invalid_configuration"
# The message of `409 idempotency-in-progress`: another attempt with the same key holds the receipt.
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
# The refusal of a v2 `config.yml` sent where a sync configuration is expected.
V2_CONFIGURATION_REASON = "v2_configuration"
V2_CONFIGURATION_MESSAGE = (
    "this is a v2 configuration, not a sync configuration; "
    "convert it with `infrahub-sync configs convert`, then check the sync configuration it writes"
)


class ConfigurationCheckRequest(BaseModel):
    """The body of `POST /configs/validate`: a sync configuration as JSON, or the text of a sync configuration file.

    Exactly one field is set. The route checks that rule itself, so that breaking it is the
    `request` refusal of the contract rather than a schema refusal, and so that it is checked
    only after the caller is authorized to publish configurations.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)
    configuration: dict[str, Any] | None = None
    document: str | None = None


def _is_v2_configuration(sync_configuration: Mapping[str, Any]) -> bool:
    """Return whether a mapping is a v2 `config.yml` rather than a sync configuration."""
    return (
        "configuration" not in sync_configuration
        and "source" in sync_configuration
        and "destination" in sync_configuration
    )


# Most values a sync configuration document may hold, counting a YAML alias once at every place it is
# used. A few hundred bytes of nested aliases expand to billions of values, and the sync configuration
# checks walk every one of them, so such a document would hold a request thread for hours.
_MAX_DOCUMENT_VALUES = 1_000_000


def _within_document_value_limit(value: object) -> bool:
    """Return whether ``value`` holds at most `_MAX_DOCUMENT_VALUES` values, aliases expanded.

    The walk stops at the limit, so it costs at most that many steps, also for an alias that
    refers to itself.
    """
    pending = [value]
    for _ in range(_MAX_DOCUMENT_VALUES):
        if not pending:
            return True
        item = pending.pop()
        if type(item) is dict:  # pylint: disable=unidiomatic-typecheck
            pending.extend(cast("dict[object, object]", item).values())
        elif type(item) is list:  # pylint: disable=unidiomatic-typecheck
            pending.extend(cast("list[object]", item))
    return not pending


def _document_configuration(document: str) -> dict[str, Any]:
    """Parse a sync configuration file's text as the CLI does, refusing anything but a non-empty mapping.

    A document whose aliases expand past `_MAX_DOCUMENT_VALUES` values is refused the same
    way. The refusal is fixed text: the parser's error would repeat the document.
    """
    try:
        value = yaml.safe_load(document)
    except (yaml.YAMLError, ValueError, RecursionError):
        raise ConfigurationAPIError(400, "request", reason=INVALID_CONFIGURATION_REASON) from None
    if type(value) is not dict or not value or not all(type(key) is str for key in value):  # pylint: disable=unidiomatic-typecheck
        raise ConfigurationAPIError(400, "request", reason=INVALID_CONFIGURATION_REASON)
    if not _within_document_value_limit(value):
        raise ConfigurationAPIError(400, "request", reason=INVALID_CONFIGURATION_REASON)
    return cast("dict[str, Any]", value)


def _registrable_document(document: str) -> dict[str, Any]:
    """Parse a sync configuration file's text for registration, refusing it as `POST /configs/validate` does."""
    content = _document_configuration(document)
    if _is_v2_configuration(content):
        raise ConfigurationAPIError(422, "validation", reason=V2_CONFIGURATION_REASON)
    return content


class ConfigurationAPIError(Exception):
    """Fixed public representation of one shared configuration-service refusal."""

    def __init__(
        self,
        status: int,
        family: str,
        *,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.status = status
        self.family = family
        self.reason = reason
        # Set on a sync configuration that validation refused: `{"findings": [...]}` with the findings of
        # the sync configuration, and `{"credentials": [{"block", "name", "code", "fields"}]}` when it names
        # stored credentials which cannot serve their blocks. Neither holds a value.
        self.details = details


def _provider_error_boundary(operation: Any) -> Any:
    """Keep direct receipt and audit provider failures in the configuration vocabulary."""

    @wraps(operation)
    def guarded(*args: Any, **kwargs: Any) -> Any:
        try:
            return operation(*args, **kwargs)
        except (ConfigurationAPIError, ServiceAPIError):
            raise
        except ProductStoreProviderError:
            raise ConfigurationAPIError(503, "storage") from None
        except Exception:  # noqa: BLE001  # Direct receipt/audit defects retain the fixed configuration family.
            raise ConfigurationAPIError(503, "internal") from None

    return guarded


def parse_bounded_integer(value: str, *, minimum: int, maximum: int) -> int:
    """Parse one bounded API integer without accepting FastAPI's coercions."""
    if not value.isascii() or not value.isdecimal():
        raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
    # Refuse a value with more digits than the maximum before ``int()``, which raises
    # ``ValueError`` past Python's integer string-digit limit.
    digits = value.lstrip("0") or "0"
    if len(digits) > len(str(maximum)):
        raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
    number = int(digits)
    if number < minimum or number > maximum:
        raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
    return number


# The longest Infrahub branch name `configs validate --branch` accepts; Infrahub's own limit is
# lower, and a longer value is refused before any read.
_MAX_BRANCH_LENGTH = 250


def parse_branch(value: str | None) -> str | None:
    """Parse the ``branch`` query value of a validation: absent, or a non-empty printable name."""
    if value is None:
        return None
    if not value or len(value) > _MAX_BRANCH_LENGTH or not value.isprintable() or value != value.strip():
        raise ServiceAPIError(422, "request-invalid", "the request does not match the API schema")
    return value


def parse_page_limit(value: str | None) -> int | None:
    """Parse a list's ``limit`` query value without FastAPI's coercions (``1.0``, ``true``)."""
    return None if value is None else parse_bounded_integer(value, minimum=MIN_LIMIT, maximum=MAX_LIMIT)


class ConfigurationRoutes:
    """Bind configuration operations to this server's durable product projection."""

    def __init__(
        self,
        *,
        product_projection: ProductProjection,
        service: Any = configs,
        secrets: tuple[str, ...] = (),
        declarations: DeclarationSource | None = None,
    ) -> None:
        self._projection = product_projection
        self._service = service
        self._secrets = secrets
        # The declarations that every operation validates a sync configuration with. The routes are an entry
        # point, so without a source from the caller they name the one of the Sync package.
        self._declarations: DeclarationSource = PACKAGED_DECLARATIONS if declarations is None else declarations
        # Reads the fields of a stored credential for the destination schema read of `validate`;
        # the application sets it, with its encryption key (spec 027, FR-004).
        self._credential_values: Callable[[str], Mapping[str, str]] | None = None

    def read_stored_credentials_with(self, credential_values: Callable[[str], Mapping[str, str]]) -> None:
        """Set the function that reads the fields of a stored credential for the destination schema read.

        ``validate`` with a branch reads the destination schema. When the destination names a
        stored credential, the read takes its token from this function, which decrypts it
        inside the request. Without it, that read becomes one finding and sends no request.
        """
        self._credential_values = credential_values

    def _call(self, operation: Any, **kwargs: Any) -> Any:
        """Translate configuration service refusals into fixed API classifications.

        Raises:
            ServiceAPIError: ``409 configuration-name-in-use`` when another configuration has
                the name of the sync configuration; ``details`` names that configuration.
        """
        try:
            return operation(projection=self._projection, **kwargs)
        except self._service.ConfigsError as error:
            error_type = type(error)
            if error_type is self._service.ConfigsNameInUseError:
                raise ServiceAPIError(
                    409,
                    CONFIGURATION_NAME_IN_USE,
                    configuration_name_in_use_message(error.name, error.config_id),
                    details={"config_id": error.config_id, "name": error.name},
                    secrets=self._secrets,
                ) from None
            # A test double of the service may not define the refusals of the adapter version,
            # nor the lost claim of a receipt.
            if error_type is getattr(self._service, "ConfigsClaimLostError", None):
                # A newer attempt with the same key claimed the receipt; nothing was stored. The
                # answer names the receipt, as the other services do (spec 037 contract).
                answer = kwargs.get("answer")
                raise ServiceAPIError(
                    409,
                    "idempotency-in-progress",
                    _IN_PROGRESS_MESSAGE,
                    mutation_id=None if answer is None else answer.receipt_id,
                ) from None
            if error_type is getattr(self._service, "ConfigsAdapterVersionError", None):
                # Nothing was stored. The message is redacted as every public message is.
                raise ServiceAPIError(409, error.code, str(error), secrets=self._secrets) from None
            if error_type is self._service.ConfigsRequestError:
                raise ConfigurationAPIError(400, "request") from None
            if error_type is self._service.ConfigsValidationError:
                # The fixed reasons a refusal may name: the unsupported store, the removed
                # credential format (spec 027, FR-021), and the codes of a named stored
                # credential that cannot serve its block (FR-008).
                named = (
                    error.reason in {UNSUPPORTED_STORE_REASON, CREDENTIAL_FORMAT_REMOVED_REASON}
                    or error.reason in STORED_CREDENTIAL_CODES
                )
                reason = error.reason if named else None
                raise ConfigurationAPIError(
                    422,
                    "validation",
                    reason=reason,
                    details=self._refusal_details(error.findings, error.stored_credentials),
                ) from None
            if error_type is self._service.ConfigsNotFoundError:
                raise ConfigurationAPIError(404, "not-found", reason=error.reason) from None
            if error_type is self._service.ConfigsStorageError:
                raise ConfigurationAPIError(503, "storage") from None
            if error_type is self._service.ConfigsInternalError:
                raise ConfigurationAPIError(503, "internal") from None
            raise ConfigurationAPIError(503, "configs") from None

    def _refusal_details(
        self, findings: Sequence[ValidationFinding], refused: tuple[StoredCredentialFinding, ...]
    ) -> dict[str, Any] | None:
        """Return the details of a sync configuration that validation refused, or ``None`` when it has none.

        - ``findings``: every finding of the refused sync configuration, in the order of a validation
          report, each redacted with the secrets of this server as the findings of a report are
          (spec 031, FR-025). A caller reads here why the sync configuration was refused, for example
          ``missing-adapter`` or ``adapter-override-not-supported``.
        - ``credentials``: one entry for each block whose named stored credential does not exist
          or does not hold a field the block needs: the block, the credential name, the code and
          the field names. A name comes from the sync configuration, so it is redacted as the message of a
          finding is. A block, a code and a field name come from fixed lists.

        No entry holds a credential value.
        """
        details: dict[str, Any] = {}
        if findings:
            details["findings"] = [
                configs.redact_finding(finding, self._secrets).model_dump(mode="json") for finding in findings
            ]
        if refused:
            entries = [item.entry() for item in refused]
            for entry in entries:
                entry["name"] = configs.redact_public_field("message", str(entry["name"]), self._secrets)
            details["credentials"] = entries
        return details or None

    def register(
        self,
        sync_configuration: dict[str, Any],
        *,
        actor: str | None = None,
        reason: str | None = None,
        registered_without_validation: bool = False,
        event_for: Callable[[ConfigurationVersion], AuditEvent] | None = None,
        answer: ReceiptAnswer[tuple[ConfigurationVersion, ConfigurationSummary]] | None = None,
    ) -> RegisteredConfigurationResource:
        """Register a sync configuration and return its configuration and first version.

        ``actor`` and ``reason`` are recorded on the first version, with this server's
        secrets redacted; ``registered_without_validation`` marks it. ``event_for`` and
        ``answer`` reach the transaction of the registration (spec 037).
        """

        result = self._call(
            self._service.register,
            sync_configuration=sync_configuration,
            actor=actor,
            reason=reason,
            registered_without_validation=registered_without_validation,
            secrets=self._secrets,
            declarations=self._declarations,
            event_for=event_for,
            answer=answer,
        )
        return RegisteredConfigurationResource.model_validate(result, from_attributes=True)

    def create_version(
        self,
        config_id: str,
        sync_configuration: dict[str, Any],
        *,
        actor: str | None = None,
        reason: str | None = None,
        registered_without_validation: bool = False,
        event_for: Callable[[tuple[ConfigurationVersion, bool]], AuditEvent] | None = None,
        answer: ReceiptAnswer[tuple[ConfigurationVersion, bool]] | None = None,
    ) -> RegisteredVersionResource:
        """Create or retrieve an identical registered configuration version.

        ``actor`` and ``reason`` are recorded on a created version, with this server's
        secrets redacted; ``registered_without_validation`` marks it. An identical stored
        version keeps its own values. The sync configuration is validated with the active version of the
        adapter that its source names (spec 031, FR-022). ``event_for`` and ``answer`` reach the
        transaction that adds or finds the version (spec 037).

        Raises:
            ServiceAPIError: ``409 config-adapter-changed``. Nothing was stored.
        """
        result = self._call(
            self._service.create_version,
            config_id=config_id,
            sync_configuration=sync_configuration,
            actor=actor,
            reason=reason,
            registered_without_validation=registered_without_validation,
            secrets=self._secrets,
            declarations=self._declarations,
            event_for=event_for,
            answer=answer,
        )
        return RegisteredVersionResource.model_validate(result, from_attributes=True)

    def list_configs(
        self, *, name: str | None = None, cursor: str | None = None, limit: int | None = None
    ) -> ConfigurationPage:
        """Return one page of configurations, newest first, optionally only those named ``name``.

        ``limit`` is already bounded by the route (`parse_page_limit`); ``None`` means the default.

        Raises:
            InvalidCursorError: ``cursor`` does not decode or was issued for another name.
        """
        page_size = DEFAULT_LIMIT if limit is None else limit
        filters: dict[str, FilterValue] = {"list": "configs", "name": name}
        after = None if cursor is None else timestamp_key(decode_cursor(cursor, filters))
        page = self._call(self._service.list_configs, name=name, after=after, limit=page_size)
        items = tuple(ConfigurationSummaryResource.model_validate(item, from_attributes=True) for item in page.items)
        last = items[-1] if page.has_more else None
        next_cursor = None if last is None else timestamp_cursor(last.created_at, last.config_id, filters)
        return ConfigurationPage(items=items, next_cursor=next_cursor)

    def get_config(self, config_id: str) -> ConfigurationSummaryResource:
        """Return one registered configuration summary."""

        result = self._call(self._service.get_config, config_id=config_id)
        return ConfigurationSummaryResource.model_validate(result, from_attributes=True)

    def list_versions(
        self, config_id: str, *, cursor: str | None = None, limit: int | None = None
    ) -> ConfigurationVersionPage:
        """Return one page of a configuration's version summaries, newest version first.

        ``limit`` is already bounded by the route (`parse_page_limit`); ``None`` means the default.

        Raises:
            InvalidCursorError: ``cursor`` does not decode or was issued for another
                configuration.
            ConfigurationAPIError: ``404`` for an unknown configuration.
        """
        page_size = DEFAULT_LIMIT if limit is None else limit
        filters: dict[str, FilterValue] = {"list": "versions", "config_id": config_id}
        after = None if cursor is None else version_key(decode_cursor(cursor, filters))
        page = self._call(self._service.list_versions, config_id=config_id, after=after, limit=page_size)
        items = tuple(
            ConfigurationVersionSummaryResource.model_validate(item, from_attributes=True) for item in page.items
        )
        next_cursor = encode_cursor(items[-1].registry_version, filters) if page.has_more else None
        return ConfigurationVersionPage(items=items, next_cursor=next_cursor)

    def get_version(self, config_id: str, registry_version: int) -> ConfigurationVersionResource:
        """Return one immutable registered configuration version."""

        result = self._call(self._service.get_version, config_id=config_id, registry_version=registry_version)
        return ConfigurationVersionResource.model_validate(result, from_attributes=True)

    def validate(
        self,
        config_id: str,
        registry_version: int,
        *,
        offset: int = 0,
        limit: int = _MAX_VALIDATION_FINDINGS_PAGE,
        branch: str | None = None,
    ) -> ValidationReportResource:
        """Validate a version and return the requested ordered findings page.

        This server's collected secrets reach the producer, which can replace a declared key
        whole before the diagnostic bounds cut it, and the same set is applied again to every
        finding on the returned page.

        With ``branch``, a destination that names a stored credential is read with its token,
        decrypted inside this request and returned in no finding (spec 027, FR-004).

        With ``branch``, the destination checks run against that Infrahub branch (spec 007
        FR-034 to FR-036). Without it, validation judges declared content only, as before.
        """
        report = self._call(
            self._service.validate,
            config_id=config_id,
            registry_version=registry_version,
            secrets=self._secrets,
            declarations=self._declarations,
            **self._destination_options(branch),
        )
        return ValidationReportResource.model_validate(
            {
                "config_id": report.config_id,
                "registry_version": report.registry_version,
                "configuration_checksum": report.configuration_checksum,
                "destination_schema_fingerprint": report.destination_schema_fingerprint,
                **self._findings_page(report.findings, offset=offset, limit=limit),
            }
        )

    def check_configuration(
        self,
        *,
        sync_configuration: dict[str, Any] | None,
        document: str | None,
        offset: int = 0,
        limit: int = _MAX_VALIDATION_FINDINGS_PAGE,
        branch: str | None = None,
    ) -> ConfigurationCheckResource:
        """Validate a sync configuration that is not registered and return the requested findings page.

        Exactly one of ``sync_configuration`` and ``document`` is set; ``document`` is the text of a
        sync configuration file, YAML or JSON. Every refusal the registration gives for the same sync configuration
        is given here. With ``branch``, the destination checks run as for :meth:`validate`, and
        ``destination_read`` says whether the destination was read. Findings are redacted
        with this server's secrets, as for :meth:`validate`. ``declared_content`` is returned
        as the caller sent it, defaults filled, because its checksum is ``configuration_checksum``.
        """
        if (sync_configuration is None) == (document is None):
            raise ConfigurationAPIError(400, "request")
        content = (
            _document_configuration(document) if document is not None else cast("dict[str, Any]", sync_configuration)
        )
        if _is_v2_configuration(content):
            raise ConfigurationAPIError(422, "validation", reason=V2_CONFIGURATION_REASON)
        checked = self._call(
            self._service.check_configuration,
            sync_configuration=content,
            secrets=self._secrets,
            declarations=self._declarations,
            **self._destination_options(branch),
        )
        return ConfigurationCheckResource.model_validate(
            {
                "configuration_checksum": checked.configuration_checksum,
                "name": checked.name,
                "declared_content": checked.declared_content,
                "destination_read": checked.destination_read,
                "destination_schema_fingerprint": checked.destination_schema_fingerprint,
                **self._findings_page(checked.findings, offset=offset, limit=limit),
            }
        )

    def _destination_options(self, branch: str | None) -> dict[str, Any]:
        """Return the service arguments of the destination checks for ``branch``, or none without one."""
        if branch is None:
            return {}
        return {
            "destination_schema": DestinationSchemaOptions(branch=branch, credential_values=self._credential_values)
        }

    def _findings_page(self, findings: Sequence[ValidationFinding], *, offset: int, limit: int) -> dict[str, Any]:
        """Return one page of ordered findings, redacted with this server's secrets, and its paging fields."""
        page = tuple(configs.redact_finding(finding, self._secrets) for finding in findings[offset : offset + limit])
        return {
            "findings": tuple(finding.model_dump(mode="json") for finding in page),
            "offset": offset,
            "limit": limit,
            "total_findings": len(findings),
            "next_offset": offset + len(page) if offset + len(page) < len(findings) else None,
        }

    @_provider_error_boundary
    def mutate(
        self,
        *,
        actor: str,
        idempotency_key: str,
        operation: str,
        resource_kind: Literal["configuration", "configuration-registry"],
        resource_id: str,
        sync_configuration: dict[str, Any] | None,
        reason: str | None,
        registered_without_validation: bool = False,
        document: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Persist one configuration mutation response and replay it exactly.

        Exactly one of ``sync_configuration`` and ``document`` is set; ``document`` is the text of a
        sync configuration file, YAML or JSON, parsed and refused as :meth:`check_configuration` does. A
        document is fingerprinted by a digest of its text, so a retry replays only when it sends
        the same text, and a sync configuration request keeps the fingerprint it had before documents existed.

        A key reused with a different ``registered_without_validation`` is refused as for a
        different reason. The fingerprint carries the mark only when it is ``true``, so an
        unmarked request keeps the fingerprint that receipts stored before the mark existed
        were given, and their retries still replay.
        """
        if (sync_configuration is None) == (document is None):
            raise ConfigurationAPIError(400, "request")
        now = datetime.now(UTC)
        fingerprinted = _mutation_fingerprint(
            resource_kind=resource_kind,
            resource_id=resource_id,
            operation=operation,
            reason=reason,
            sync_configuration=sync_configuration,
            document=document,
            registered_without_validation=registered_without_validation,
        )
        receipt = MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=actor,
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            operation=operation,
            request_fingerprint=sha256(canonical_json_bytes(fingerprinted)).hexdigest(),
            reason=reason,
            resource_kind=resource_kind,
            resource_id=resource_id,
            created_at=now,
            updated_at=now,
        )
        projection = self._store_projection()
        stored, created = projection.reserve_mutation(receipt, secrets=self._secrets)
        if not created:
            if (
                stored.resource_kind != receipt.resource_kind
                or stored.resource_id != receipt.resource_id
                or stored.operation != receipt.operation
                or stored.request_fingerprint != receipt.request_fingerprint
            ):
                self._audit(actor, operation, reason, "refused-idempotency", *_configuration_of(receipt, None))
                raise ServiceAPIError(
                    409, "idempotency-conflict", "Idempotency-Key was already used by this actor for different content"
                )
            if stored.state == "accepted":
                assert stored.response_status is not None
                assert stored.response_body is not None
                self._audit(actor, operation, reason, "replayed", *_configuration_of(stored, stored.response_body))
                return stored.response_status, stored.response_body
        claimed_at = projection.claim_mutation(stored.receipt_id, secrets=self._secrets)
        if claimed_at is None:
            self._audit(actor, operation, reason, "refused-idempotency-in-progress", *_configuration_of(receipt, None))
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        accepted = _AcceptedEvents(actor, operation, reason)
        answered = False
        try:
            content = (
                _registrable_document(document) if document is not None else cast("dict[str, Any]", sync_configuration)
            )
            if operation == "register-config":
                self.register(
                    content,
                    actor=actor,
                    reason=reason,
                    registered_without_validation=registered_without_validation,
                    event_for=accepted.registered,
                    answer=ReceiptAnswer(
                        receipt_id=stored.receipt_id, claimed_at=claimed_at, status=201, body_for=_registered_body
                    ),
                )
            else:
                self.create_version(
                    resource_id,
                    content,
                    actor=actor,
                    reason=reason,
                    registered_without_validation=registered_without_validation,
                    event_for=accepted.version,
                    answer=ReceiptAnswer(
                        receipt_id=stored.receipt_id,
                        claimed_at=claimed_at,
                        status=201,
                        body_for=_version_body,
                        status_for=_version_status,
                    ),
                )
            answered = True
        # The transaction of the write stores the answer and the accepted event on the receipt
        # (spec 037, research R4). A failure therefore leaves one of two states: the transaction
        # committed and the receipt is `accepted`, which the release does not change, or nothing
        # was stored and the release lets the same key run again at once. A release with the
        # claim time also leaves in place the claim of a newer attempt that reclaimed the receipt.
        # The release is in `finally`, so a stop that is not an `Exception` frees the key too.
        except ConfigurationAPIError:
            self._audit(actor, operation, reason, "unavailable", *_configuration_of(receipt, None))
            raise
        except ServiceAPIError as error:
            # A name in use, each refusal for the adapter version of the configuration, and a
            # claim that a newer attempt took, are given before anything is stored, so the same
            # key can be sent again, for example after the sync configuration is renamed or after an
            # install of its adapter.
            self._audit(actor, operation, reason, f"refused-{error.code}", *_configuration_of(receipt, None))
            raise
        finally:
            if not answered:
                projection.release_mutation(stored.receipt_id, claimed_at=claimed_at, secrets=self._secrets)
        completed = projection.lookup_mutation(stored.actor, stored.key_digest).value
        assert completed is not None
        assert completed.state == "accepted"
        assert completed.response_body is not None
        assert completed.response_status is not None
        return completed.response_status, completed.response_body

    @_provider_error_boundary
    def audit_refusal(self, actor: str, operation: str, reason: str | None, *, config_id: str | None = None) -> None:
        """Record a refused configuration mutation without reserving it.

        ``config_id`` names the configuration a refused version request was for; a refused
        registration has none yet.
        """
        self._audit(actor, operation, self._recordable(reason), "refused-authorization", config_id)

    @_provider_error_boundary
    def require_safe_reason(
        self, actor: str, operation: str, reason: str | None, *, config_id: str | None = None
    ) -> None:
        """Refuse a ``reason`` that holds a secret of the process or the prefix of a token.

        The check runs before anything records the reason, and the event of the refusal holds no
        reason.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``.
        """
        if self._recordable(reason) != reason:
            self._audit(actor, operation, None, "refused-secret-parameter", config_id)
            raise ServiceAPIError(422, "secret-parameter-refused", REASON_REFUSED_MESSAGE)

    def _recordable(self, reason: str | None) -> str | None:
        """Return the reason when a record can hold it as it was sent, else nothing."""
        return reason if reason is None or is_free_text(reason, self._secrets) else None

    def _audit(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        actor: str,
        operation: str,
        reason: str | None,
        outcome: str,
        config_id: str | None = None,
        registry_version: int | None = None,
    ) -> None:
        """Record the event of a configuration decision that saves nothing else, such as a refusal."""
        self._store_projection().record_audit(
            config_event(
                event_type=config_decision_type(outcome),
                actor=actor,
                operation=operation,
                reason=reason,
                outcome=outcome,
                config_id=config_id,
                registry_version=registry_version,
            ),
            secrets=self._secrets,
        )

    def _store_projection(self) -> ProductProjection:
        """Return the injected durable projection this server writes receipts and audit to."""
        return self._projection


def _mutation_fingerprint(
    *,
    resource_kind: str,
    resource_id: str,
    operation: str,
    reason: str | None,
    sync_configuration: dict[str, Any] | None,
    document: str | None,
    registered_without_validation: bool,
) -> dict[str, Any]:
    """Return the values a configuration mutation's request fingerprint digests.

    A document is fingerprinted by a digest of its text, and the mark only when it is ``true``,
    so a sync configuration request without the mark keeps the fingerprint it had before either existed.
    """
    fingerprinted: dict[str, Any] = {
        "resource_kind": resource_kind,
        "resource_id": resource_id,
        "operation": operation,
        "reason": reason,
    }
    if document is None:
        fingerprinted["configuration"] = sync_configuration
    else:
        # A digest, not the text: canonical JSON cannot encode a lone surrogate, which the
        # parser then refuses as `invalid_configuration`, as the check route does.
        fingerprinted["document_sha256"] = sha256(document.encode("utf-8", "surrogatepass")).hexdigest()
    if registered_without_validation:
        fingerprinted["registered_without_validation"] = True
    return fingerprinted


def _configuration_of(receipt: MutationReceipt, response: Mapping[str, Any] | None) -> tuple[str | None, int | None]:
    """Return the configuration and version a configuration decision is about, where known.

    A stored response names both. Without one, a version request names its configuration
    and a registration names none yet.
    """
    version = None if response is None else response.get("version")
    if isinstance(version, Mapping):
        config_id, registry_version = version.get("config_id"), version.get("registry_version")
        if isinstance(config_id, str) and isinstance(registry_version, int):
            return config_id, registry_version
    if receipt.resource_kind == "configuration":
        return receipt.resource_id, None
    return None, None


class _AcceptedEvents:
    """Build the accepted event of a configuration mutation from what its transaction wrote (spec 037).

    The store writes the event in the transaction of the registration, where the configuration
    and the version are known; a builder runs inside that transaction and makes no store call.
    """

    def __init__(self, actor: str, operation: str, reason: str | None) -> None:
        self._actor = actor
        self._operation = operation
        self._reason = reason

    def registered(self, version: ConfigurationVersion) -> AuditEvent:
        """Return the event of a new configuration and its first version."""
        return self._event(CONFIG_REGISTERED, version)

    def version(self, written: tuple[ConfigurationVersion, bool]) -> AuditEvent:
        """Return the event of a new version, or of a stored version that has the checksum of the sync configuration."""
        version, created = written
        return self._event(CONFIG_VERSION_REGISTERED if created else CONFIG_VERSION_RETRIEVED, version)

    def _event(self, event_type: str, version: ConfigurationVersion) -> AuditEvent:
        return config_event(
            event_type=event_type,
            actor=self._actor,
            operation=self._operation,
            reason=self._reason,
            outcome="accepted",
            config_id=version.config_id,
            registry_version=version.registry_version,
        )


def _registered_body(written: tuple[ConfigurationVersion, ConfigurationSummary]) -> Mapping[str, Any]:
    """Return the answer of a registration: the configuration and its first version."""
    version, configuration = written
    registered = configs.RegisteredConfiguration(configuration=configuration, version=version)
    return jsonable_encoder(RegisteredConfigurationResource.model_validate(registered, from_attributes=True))


def _version_body(written: tuple[ConfigurationVersion, bool]) -> Mapping[str, Any]:
    """Return the answer of a version request: the version and whether this request created it."""
    version, created = written
    registered = configs.RegisteredVersion(version=version, created=created)
    return jsonable_encoder(RegisteredVersionResource.model_validate(registered, from_attributes=True))


def _version_status(written: tuple[ConfigurationVersion, bool]) -> int:
    """Return ``201`` for a new version and ``200`` for a stored version with the checksum of the sync configuration."""
    return 201 if written[1] else 200


def configuration_router(routes: ConfigurationRoutes, authenticate: Any, idempotency_key: Any) -> APIRouter:
    """Create the eight authenticated configuration resources."""
    router = APIRouter()
    config_id_parameter = APIPath(pattern=CONFIG_ID_PATTERN)
    registry_version_parameter = APIPath()
    page_offset = Query()
    page_limit = Query()
    branch_parameter = Query()

    def require_publisher(
        principal: Principal, operation: str, reason: str | None = None, *, config_id: str | None = None
    ) -> None:
        if Permission.MANAGE_CONFIGURATIONS not in principal.permissions:
            routes.audit_refusal(principal.actor, operation, reason, config_id=config_id)
            raise ServiceAPIError(403, "forbidden", "the Configuration Manager role is required")

    @router.post("/configs", status_code=201, responses=_MUTATION_ERRORS)
    def register(
        body: ConfigMutationRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> Any:
        require_publisher(principal, "register-config", body.reason)
        routes.require_safe_reason(principal.actor, "register-config", body.reason)
        status, content = routes.mutate(
            actor=principal.actor,
            idempotency_key=key,
            operation="register-config",
            resource_kind="configuration-registry",
            resource_id="configs",
            sync_configuration=body.configuration,
            document=body.document,
            reason=body.reason,
            registered_without_validation=body.registered_without_validation,
        )
        return JSONResponse(status_code=status, content=content)

    def check_publisher(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
        """Require sync configuration publishing rights before checking a sync configuration.

        A dependency, so the refusal comes before FastAPI validates the body and before any
        parsing or destination read: with a branch, the check connects to the address the
        sync configuration declares with the destination credential this server holds (critique E1).
        """
        require_publisher(principal, "check-sync configuration")
        return principal

    # Registered before the `/configs/{config_id}` routes: `validate` is a valid configuration ID.
    @router.post("/configs/validate")
    def check_configuration(
        body: ConfigurationCheckRequest,
        _principal: Annotated[Principal, Depends(check_publisher)],
        offset: Annotated[str, page_offset] = "0",
        limit: Annotated[str, page_limit] = str(_MAX_VALIDATION_FINDINGS_PAGE),
        branch: Annotated[str | None, branch_parameter] = None,
    ) -> ConfigurationCheckResource:
        """Validate a sync configuration without registering it. Requires Configuration Manager."""
        return routes.check_configuration(
            sync_configuration=body.configuration,
            document=body.document,
            offset=parse_bounded_integer(offset, minimum=0, maximum=MAX_REGISTRY_VERSION),
            limit=parse_bounded_integer(limit, minimum=1, maximum=_MAX_VALIDATION_FINDINGS_PAGE),
            branch=parse_branch(branch),
        )

    @router.post("/configs/{config_id}/versions", status_code=201, responses=_MUTATION_ERRORS)
    def create_version(
        config_id: Annotated[str, config_id_parameter],
        body: ConfigMutationRequest,
        principal: Annotated[Principal, Depends(authenticate)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> Any:
        require_publisher(principal, "create-config-version", body.reason, config_id=config_id)
        routes.require_safe_reason(principal.actor, "create-config-version", body.reason, config_id=config_id)
        status, content = routes.mutate(
            actor=principal.actor,
            idempotency_key=key,
            operation="create-config-version",
            resource_kind="configuration",
            resource_id=config_id,
            sync_configuration=body.configuration,
            document=body.document,
            reason=body.reason,
            registered_without_validation=body.registered_without_validation,
        )
        return JSONResponse(status_code=status, content=content)

    @router.get("/configs")
    def list_configs(
        _principal: Annotated[Principal, Depends(authenticate)],
        name: Annotated[str | None, Query()] = None,
        limit: Annotated[str | None, page_limit] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> ConfigurationPage:
        """Return one page of configurations, newest first, optionally only those named ``name``."""
        return routes.list_configs(name=name, cursor=cursor, limit=parse_page_limit(limit))

    @router.get("/configs/{config_id}")
    def get_config(
        config_id: Annotated[str, config_id_parameter], _principal: Annotated[Principal, Depends(authenticate)]
    ) -> Any:
        return routes.get_config(config_id)

    @router.get("/configs/{config_id}/versions")
    def list_versions(
        config_id: Annotated[str, config_id_parameter],
        _principal: Annotated[Principal, Depends(authenticate)],
        limit: Annotated[str | None, page_limit] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> ConfigurationVersionPage:
        """Return one page of a configuration's version summaries, newest version first."""
        page = routes.list_versions(config_id, cursor=cursor, limit=parse_page_limit(limit))
        if Permission.READ_RUNS in _principal.permissions:
            return page
        return page.model_copy(
            update={
                "items": tuple(
                    item.model_copy(update={"latest_run": None, "latest_applied_run": None}) for item in page.items
                )
            }
        )

    @router.get("/configs/{config_id}/versions/{registry_version}")
    def get_version(
        config_id: Annotated[str, config_id_parameter],
        registry_version: Annotated[str, registry_version_parameter],
        _principal: Annotated[Principal, Depends(authenticate)],
    ) -> Any:
        return routes.get_version(
            config_id, parse_bounded_integer(registry_version, minimum=1, maximum=MAX_REGISTRY_VERSION)
        )

    @router.post("/configs/{config_id}/versions/{registry_version}/validate")
    def validate(
        config_id: Annotated[str, config_id_parameter],
        registry_version: Annotated[str, registry_version_parameter],
        _principal: Annotated[Principal, Depends(authenticate)],
        offset: Annotated[str, page_offset] = "0",
        limit: Annotated[str, page_limit] = str(_MAX_VALIDATION_FINDINGS_PAGE),
        branch: Annotated[str | None, branch_parameter] = None,
    ) -> Any:
        return routes.validate(
            config_id,
            parse_bounded_integer(registry_version, minimum=1, maximum=MAX_REGISTRY_VERSION),
            offset=parse_bounded_integer(offset, minimum=0, maximum=MAX_REGISTRY_VERSION),
            limit=parse_bounded_integer(limit, minimum=1, maximum=_MAX_VALIDATION_FINDINGS_PAGE),
            branch=parse_branch(branch),
        )

    return router
