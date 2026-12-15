"""The configuration facts of an adapter, read from its declaration, and the source that gives the declaration."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from functools import partial
from importlib.resources import files
from types import MappingProxyType
from typing import Any, Literal, Protocol

from infrahub_sync.adapter_files.declaration import (
    INFRAHUB_ADAPTER_NAME,
    SYNC_ADAPTER_NAMES,
    AdapterDeclaration,
    PackagedDeclaration,
    apply_rules,
    declared_capabilities,
    declared_credential_field_map,
    parse_packaged_declaration,
)

from .infrahub_lineage import validate_infrahub_lineage_settings
from .models import _SETTING_NAME, SyncConfiguration, ValidationFinding, is_renderable_setting_path

AdapterRole = Literal["source", "destination"]
WriteOperation = Literal["create", "update", "delete"]
ConfigurationValidator = Callable[[SyncConfiguration, AdapterRole], Sequence[ValidationFinding]]
# The destination-schema accessor contract: (sync configuration, branch) -> one JSON-native schema
# snapshot, mapping each kind name to its ordered "human_friendly_id" and
# "uniqueness_constraints" component paths, its attributes
# (name -> {"kind", "optional", "default_value", "unique", "read_only"}), and its relationships
# (name -> {"peer", "cardinality", "optional", "kind", "read_only"}). An attribute's "kind" is one of
# `ATTRIBUTE_TYPE_DOMAIN` (`infrahub_sync/runtime_schema/models.py`); "Float", a decimal value, is
# declared only by a destination outside Sync, never by Infrahub. Raises DestinationSchemaReadError
# and nothing else for a read that fails; performs I/O only when called, never at import.
# A destination that names a stored credential reads with the token of `destination_token`.
# The branch is `None` for a destination without branches (spec 036, FR-003).
DestinationSchemaAccessor = Callable[[SyncConfiguration, str | None], Mapping[str, Any]]
_SCHEMA_READ_REASON = re.compile(r"^[a-z]{1,32}$")
_ADAPTER_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
_ADAPTER_ROLES: frozenset[AdapterRole] = frozenset({"source", "destination"})
_WRITE_OPERATIONS: frozenset[WriteOperation] = frozenset({"create", "update", "delete"})
# The Unicode top-level categories a schema member name may not draw from: "Other"
# (control, format, surrogate, private-use, unassigned) and "Separator" (spaces, line and
# paragraph separators).
_UNUSABLE_NAME_CATEGORIES = frozenset("CZ")


class DestinationSchemaReadError(Exception):
    """An accessor could not read the destination schema, classified by ``reason``.

    ``reason`` is a short lowercase word naming the failure class ("timeout",
    "unauthorized", "unreachable", ...) and is validated here so the finding a
    failed read becomes can carry it verbatim. The message follows the module's
    own rule for refusal text: exception type names, never third-party content.

    ``detail`` is set only for a refused token or a missing permission, to the cause
    `classify_infrahub_error` describes: the permission Infrahub names, or its denial
    message with control characters removed. It never holds the token or the request.
    """

    def __init__(self, message: str, *, reason: str, detail: str | None = None) -> None:
        if _SCHEMA_READ_REASON.fullmatch(reason) is None:
            msg = f"schema read failure reason {reason!r} is not a short lowercase word"
            raise ValueError(msg)
        super().__init__(message)
        self.reason = reason
        self.detail = detail

    def describe(self) -> str:
        """Return the reason, followed by the classified cause when there is one."""
        return self.reason if self.detail is None else f"{self.reason} ({self.detail})"


@dataclass(frozen=True, slots=True)
class AdapterConfigurationCapabilities:
    """Connection-free configuration facts supplied by one adapter contract."""

    adapter_name: str
    roles: frozenset[AdapterRole]
    allowed_settings: frozenset[str] = frozenset()
    credential_setting_paths: tuple[str, ...] = ()
    supported_destination_write_operations: frozenset[WriteOperation] = frozenset()
    destination_schema_validation: bool = False
    destination_schema_accessor: DestinationSchemaAccessor | None = None
    # Reads what the import account may do on the destination branch (spec 007 FR-036); only
    # the explicit validation opt-in calls it, after a successful schema read.
    destination_access_accessor: DestinationAccessAccessor | None = None
    # Whether this adapter implements incremental extraction (the cursor_tier_for /
    # list_changed_since overrides). A sync configuration declaring `incremental:` against a source
    # that does not is warned about the unqualified optional feature; the conformance
    # tests hold this flag to the runtime overrides so it cannot drift.
    incremental_extraction: bool = False
    contract_version: Literal[1] = 1

    def __post_init__(self) -> None:
        roles = frozenset(self.roles)
        allowed_settings = frozenset(self.allowed_settings)
        credential_setting_paths = tuple(self.credential_setting_paths)
        write_operations = frozenset(self.supported_destination_write_operations)
        object.__setattr__(self, "roles", roles)
        object.__setattr__(self, "allowed_settings", allowed_settings)
        object.__setattr__(self, "credential_setting_paths", credential_setting_paths)
        object.__setattr__(self, "supported_destination_write_operations", write_operations)

        if _ADAPTER_NAME.fullmatch(self.adapter_name) is None:
            msg = "adapter_name must be a lowercase configuration name"
            raise ValueError(msg)
        unsupported_roles = roles - _ADAPTER_ROLES
        if unsupported_roles:
            msg = f"adapter {self.adapter_name!r} contains unsupported roles: {sorted(unsupported_roles)!r}"
            raise ValueError(msg)
        unsupported_write_operations = write_operations - _WRITE_OPERATIONS
        if unsupported_write_operations:
            msg = (
                f"adapter {self.adapter_name!r} contains unsupported destination write operations: "
                f"{sorted(unsupported_write_operations)!r}"
            )
            raise ValueError(msg)
        if not roles:
            msg = f"adapter {self.adapter_name!r} must declare at least one role"
            raise ValueError(msg)
        if "destination" not in roles and write_operations:
            msg = f"source-only adapter {self.adapter_name!r} cannot declare destination writes"
            raise ValueError(msg)
        if self.destination_schema_accessor is not None and not self.destination_schema_validation:
            # An accessor implies validation. Validation without an accessor is a destination
            # whose declaration states the schema read, in a process that has not loaded the
            # adapter (spec 036, FR-006): only a process that loads it holds the accessor.
            msg = f"adapter {self.adapter_name!r} has a schema accessor but does not declare destination schema validation"
            raise ValueError(msg)
        if len(credential_setting_paths) != len(set(credential_setting_paths)):
            msg = f"adapter {self.adapter_name!r} contains duplicate credential paths"
            raise ValueError(msg)
        if any(
            not isinstance(setting, str) or _SETTING_NAME.fullmatch(setting) is None for setting in allowed_settings
        ):
            msg = f"adapter {self.adapter_name!r} contains an invalid allowed setting"
            raise ValueError(msg)
        if any(not is_renderable_setting_path(path) for path in credential_setting_paths):
            msg = f"adapter {self.adapter_name!r} contains an invalid credential path"
            raise ValueError(msg)
        unsupported_credential_paths = sorted(
            path for path in credential_setting_paths if path.partition(".")[0] not in allowed_settings
        )
        if unsupported_credential_paths:
            msg = f"adapter {self.adapter_name!r} contains credential paths outside allowed settings"
            raise ValueError(msg)


# The page size of the reads of the Infrahub adapter when neither the setting nor INFRAHUB_PAGINATION_SIZE
# sets it. The SDK default is 50; larger pages need fewer requests.
INFRAHUB_PAGINATION_SIZE = 500


def infrahub_parallel_read_kinds(settings: Mapping[str, Any], mapped: Iterable[str]) -> frozenset[str]:
    """Check the deprecated `parallel_read_kinds` list of 3.0.0a7; every full read is parallel now, so it has no effect."""
    kinds = settings.get("parallel_read_kinds", ())
    if not isinstance(kinds, (tuple, list)) or not all(isinstance(kind, str) for kind in kinds):
        msg = "parallel_read_kinds must be a list of mapped destination kind names"
        raise ValueError(msg)
    selected = frozenset(kinds)
    if selected and not selected.issubset(mapped):
        msg = "parallel_read_kinds must name kinds in schema_mapping"
        raise ValueError(msg)
    return selected


def infrahub_positive_int_setting(name: str, value: object) -> int | None:
    """Return the integer setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 1.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 1, got {value!r}"
        raise ValueError(msg)
    return value


# The SDK's base of the backoff after HTTP 429, which `rate_limit_backoff_max` may not be below when
# `rate_limit_backoff_base` is not set (spec 040, contracts/infrahub-write-settings.md).
SDK_RATE_LIMIT_BACKOFF_BASE = 0.5


def infrahub_bool_setting(name: str, value: object) -> bool | None:
    """Return the boolean setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not a boolean.
    """
    if value is None:
        return None
    if not isinstance(value, bool):
        msg = f"Infrahub adapter setting '{name}' must be a boolean, got {value!r}"
        raise ValueError(msg)  # noqa: TRY004 -- the settings check reports a ValueError as a finding
    return value


def infrahub_non_negative_int_setting(name: str, value: object) -> int | None:
    """Return the integer setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 0.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 0, got {value!r}"
        raise ValueError(msg)
    return value


def infrahub_positive_number_setting(name: str, value: object) -> float | None:
    """Return the number setting `name` of the Infrahub adapter, or None when it is not set.

    Raises:
        ValueError: The setting is not a number above 0.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        msg = f"Infrahub adapter setting '{name}' must be a number above 0, got {value!r}"
        raise ValueError(msg)
    return float(value)


def infrahub_backoff_max_setting(value: object, base: object) -> float | None:
    """Return `rate_limit_backoff_max`, or None when it is not set.

    The maximum may not be below `base`, the value of `rate_limit_backoff_base`, or the SDK's
    base when that setting is not set. A base that is not a number above 0 has its own finding,
    so the maximum is then checked alone.

    Raises:
        ValueError: The setting is not a number above 0, or is below the base.
    """
    maximum = infrahub_positive_number_setting("rate_limit_backoff_max", value)
    if maximum is None:
        return None
    try:
        checked_base = infrahub_positive_number_setting("rate_limit_backoff_base", base)
    except ValueError:
        return maximum
    floor = SDK_RATE_LIMIT_BACKOFF_BASE if checked_base is None else checked_base
    if maximum < floor:
        msg = f"Infrahub adapter setting 'rate_limit_backoff_max' must not be below the backoff base {floor!r}, got {value!r}"
        raise ValueError(msg)
    return maximum


def _validate_infrahub_settings(
    sync_configuration: SyncConfiguration, role: AdapterRole
) -> tuple[ValidationFinding, ...]:
    findings = list(validate_infrahub_lineage_settings(sync_configuration, role))
    blocks = sync_configuration.configuration
    settings = (blocks.destination if role == "destination" else blocks.source).settings
    settings = settings or {}
    mapped = (model.name for model in sync_configuration.configuration.schema_mapping)
    checks: tuple[tuple[str, str, Callable[[], object]], ...] = (
        (
            "pagination_size",
            "invalid-pagination-size",
            lambda: infrahub_positive_int_setting("pagination_size", settings["pagination_size"]),
        ),
        (
            "max_concurrent_execution",
            "invalid-max-concurrent-execution",
            lambda: infrahub_positive_int_setting("max_concurrent_execution", settings["max_concurrent_execution"]),
        ),
        # The write settings of spec 040 (contracts/infrahub-write-settings.md).
        (
            "write_batch_size",
            "invalid-write-batch-size",
            lambda: infrahub_positive_int_setting("write_batch_size", settings["write_batch_size"]),
        ),
        (
            "write_concurrency",
            "invalid-write-concurrency",
            lambda: infrahub_positive_int_setting("write_concurrency", settings["write_concurrency"]),
        ),
        (
            "rate_limit_retry_enabled",
            "invalid-rate-limit-retry-enabled",
            lambda: infrahub_bool_setting("rate_limit_retry_enabled", settings["rate_limit_retry_enabled"]),
        ),
        (
            "rate_limit_max_retries",
            "invalid-rate-limit-max-retries",
            lambda: infrahub_non_negative_int_setting("rate_limit_max_retries", settings["rate_limit_max_retries"]),
        ),
        (
            "rate_limit_backoff_base",
            "invalid-rate-limit-backoff-base",
            lambda: infrahub_positive_number_setting("rate_limit_backoff_base", settings["rate_limit_backoff_base"]),
        ),
        (
            "rate_limit_backoff_max",
            "invalid-rate-limit-backoff-max",
            lambda: infrahub_backoff_max_setting(
                settings["rate_limit_backoff_max"], settings.get("rate_limit_backoff_base")
            ),
        ),
        # A valid list of 3.0.0a7 registers and has no effect: an adapter validator reports errors only.
        ("parallel_read_kinds", "invalid-parallel-read-kinds", lambda: infrahub_parallel_read_kinds(settings, mapped)),
    )
    for setting, code, check in checks:
        if setting not in settings:
            continue
        message = "parallel_read_kinds applies only to the Infrahub destination"
        try:
            if setting != "parallel_read_kinds" or role == "destination":
                check()
                continue
        except ValueError as exc:
            message = str(exc)
        findings.append(
            ValidationFinding(
                code=code, severity="error", location=f"/configuration/{role}/settings/{setting}", message=message
            )
        )
    return tuple(findings)


class _NoDestinationToken(Enum):
    """The state of `destination_token` outside every ``with`` block: no caller gave a token."""

    NOT_GIVEN = "not-given"


_DESTINATION_TOKEN: ContextVar[str | _NoDestinationToken | None] = ContextVar(
    "infrahub_sync_destination_token", default=_NoDestinationToken.NOT_GIVEN
)


@contextmanager
def destination_token(token: str | None) -> Iterator[None]:
    """Give the destination reads inside the ``with`` block the token of the destination's stored credential.

    A destination block that names a stored credential (``credential: <name>``) declares no
    token, so the code that holds the value gives it here. On a worker, that is the value the
    Sync API released to the run. In the Sync API, that is the value it decrypted inside the
    request, which it returns nowhere (spec 027, FR-004). The token is read by the schema
    accessor and the access accessor of the destination, and by nothing else.

    ``None`` asks for a read without a token: the read then shows only whether the
    destination answers. Outside every block, a read of a destination that names a stored
    credential is refused with the reason ``credentials``, before any request.

    The token applies to the current context only, so a read on another thread or task does
    not receive it. A sync configuration that names no stored credential ignores it.
    """
    reset = _DESTINATION_TOKEN.set(token)
    try:
        yield
    finally:
        _DESTINATION_TOKEN.reset(reset)


def _resolved_client_settings(sync_configuration: SyncConfiguration, branch: str) -> tuple[str, dict[str, Any]]:
    """Resolve the declared destination settings one schema read needs.

    Returns the declared url and the SDK configuration built from the declared settings,
    refusing — as :class:`DestinationSchemaReadError` — a missing url, and a named stored
    credential whose token no caller gave through :func:`destination_token`.
    """
    # Imported here, not at module load, for the same reason as the client imports below.
    # pylint: disable-next=import-outside-toplevel
    from .credentials import pin_infrahub_sdk_authority

    settings = sync_configuration.configuration.destination.settings or {}
    url = settings.get("url")
    if not isinstance(url, str) or not url:
        msg = "destination setting 'url' is required to read the destination schema"
        raise DestinationSchemaReadError(msg, reason="unconfigured")
    sdk_config: dict[str, Any] = {
        "address": url,
        "timeout": 60,
        "default_branch": branch,
        "default_branch_from_git": False,
    }
    if sync_configuration.configuration.destination.credential is not None:
        given = _DESTINATION_TOKEN.get()
        if isinstance(given, _NoDestinationToken):
            msg = "the token of the destination's stored credential was not given to the read"
            raise DestinationSchemaReadError(msg, reason="credentials")
        if given is not None:
            sdk_config["api_token"] = given
    verify_ssl = settings.get("verify_ssl")
    if verify_ssl is not None:
        sdk_config["tls_insecure"] = not verify_ssl
    # The SDK fills every field left out from `INFRAHUB_*`, which would hand the worker's
    # own token to the declared URL when the sync configuration declares none.
    return url, pin_infrahub_sdk_authority(sdk_config)


def _read_infrahub_destination_schema(sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
    """Read one destination schema snapshot from a live Infrahub server.

    The bundled accessor behind ``infrahub``'s schema-validation declaration. Only the
    explicit validation opt-in calls it, so resolving the *declared* token credential
    reference here is the sanctioned read (contract section 4); the branch arrives already
    resolved from the declared setting and nothing ambient is consulted for it. Every
    SDK-raised error (``infrahub_sdk.exceptions.Error`` and its subclasses), every HTTP
    transport or status failure, an unresolvable declared credential, a declared
    client configuration the SDK refuses (``ValueError``, including pydantic's validation
    error), and a response the call accepted but that cannot be normalized into a schema
    snapshot is classified into :class:`DestinationSchemaReadError` — the accessor contract
    the schema checks handle. The SDK-call arms carry exception type names, never
    third-party content; a normalization failure carries one fixed message
    (:func:`_normalized_schema_snapshot`).

    Infrahub has branches, so a read without a branch (``None``, the branch of a destination
    without branches) is refused with the reason ``nobranch`` before any request.
    """
    if branch is None:
        msg = "the Infrahub destination schema is read on a branch, and no branch was given"
        raise DestinationSchemaReadError(msg, reason="nobranch")
    schema = _infrahub_call(sync_configuration, branch, "schema read", lambda client: client.schema.all(branch=branch))
    return _normalized_schema_snapshot(schema)


def _infrahub_call(sync_configuration: SyncConfiguration, branch: str, what: str, call: Callable[[Any], Any]) -> Any:
    """Run `call` with a client built from the declared settings, classifying every failure.

    The failure arms every read of the validation opt-in shares: the schema read and the
    access read (spec 007 FR-036). `what` names the read in the message, for example
    "schema read"; the messages carry exception type names, never third-party content.
    """
    # Imported here, not at module load: this module stays connection-free to import, and
    # the default validate path never touches a network client (envelope AR7).
    # pylint: disable=import-outside-toplevel
    import httpx
    from infrahub_sdk import Config, InfrahubClientSync
    from infrahub_sdk.exceptions import (
        AuthenticationError,
        BranchNotFoundError,
        ServerNotReachableError,
        ServerNotResponsiveError,
    )
    from infrahub_sdk.exceptions import (
        Error as InfrahubSdkError,
    )

    from infrahub_sync.infrahub_errors import classify_infrahub_error

    # pylint: enable=import-outside-toplevel
    url, sdk_config = _resolved_client_settings(sync_configuration, branch)
    try:
        client = InfrahubClientSync(address=url, config=Config(**sdk_config))
        return call(client)
    except (httpx.TimeoutException, ServerNotResponsiveError) as exc:
        msg = f"destination {what} timed out: {type(exc).__name__}"
        raise DestinationSchemaReadError(msg, reason="timeout") from None
    except (AuthenticationError, httpx.HTTPStatusError) as exc:
        # A 403 is a missing permission and only a 401 is a refused token.
        classification = classify_infrahub_error(exc)
        msg = f"destination refused the {what}: {type(exc).__name__}"
        if classification is None:
            raise DestinationSchemaReadError(msg, reason="unreachable") from None
        reason = "unauthorized" if classification.problem == "refused_token" else "forbidden"
        raise DestinationSchemaReadError(msg, reason=reason, detail=classification.describe()) from None
    except (httpx.TransportError, ServerNotReachableError) as exc:
        msg = f"destination server could not be reached: {type(exc).__name__}"
        raise DestinationSchemaReadError(msg, reason="unreachable") from None
    except BranchNotFoundError as exc:
        # The SDK raises this for any HTTP 400 on the schema endpoint, which Infrahub answers
        # for a branch it does not have; the request sends no other parameter it can refuse.
        msg = f"destination has no branch to read the schema from: {type(exc).__name__}"
        raise DestinationSchemaReadError(msg, reason="nobranch") from None
    except InfrahubSdkError as exc:
        # The SDK's own base error: everything it raises that the arms above did not
        # classify (a GraphQL refusal, undecodable content) is still a
        # read the destination rejected, never an untyped escape (review F1).
        msg = f"destination rejected the {what}: {type(exc).__name__}"
        raise DestinationSchemaReadError(msg, reason="rejected") from None
    except ValueError as exc:
        # Config(**sdk_config) refusing the declared settings: pydantic's ValidationError
        # subclasses ValueError, so both land here as one unusable-configuration class.
        msg = f"destination client could not be configured from the declared settings: {type(exc).__name__}"
        raise DestinationSchemaReadError(msg, reason="unconfigured") from None


LineageCheckOutcome = Literal["permission_missing", "kind_missing", "not_found", "ambiguous"]


@dataclass(frozen=True, slots=True)
class LineageCheck:
    """A named `source` or `owner` the import account cannot use on the branch (spec 007 FR-036).

    `missing` holds the permissions the lookup needs and the account lacks, for
    `permission_missing` only; the other outcomes say what the lookup found.
    """

    setting: str
    kind: str
    name: str
    outcome: LineageCheckOutcome
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DestinationAccess:
    """What the import account may do on one destination branch (spec 007 FR-036).

    `missing_by_kind` maps each mapped kind to the permissions the account lacks to view,
    create and update it, as identifiers without a decision (`object:Infra:Device:create`).
    `lineage` holds each named `source` or `owner` the account cannot look up, or that
    matches no node or more than one node. A kind the schema does not declare is left out:
    the schema checks report it.
    """

    branch: str
    missing_by_kind: Mapping[str, tuple[str, ...]]
    lineage: tuple[LineageCheck, ...] = ()


# The access-accessor contract: (sync configuration, branch) -> DestinationAccess. Raises
# DestinationSchemaReadError and nothing else for a read that fails.
DestinationAccessAccessor = Callable[[SyncConfiguration, str], DestinationAccess]
_UNUSABLE_ACCESS_RESPONSE = "destination returned an unusable access response"


def _kind_parts(schema: Mapping[str, Any], kind: str) -> tuple[str, str] | None:
    """The namespace and name the destination schema gives `kind`, or `None` when it is not there.

    A kind cannot be split into its two parts from its spelling (`DcimVLANGroup`), so they are
    read from the schema node the SDK returned.
    """
    node = schema.get(kind)
    namespace = getattr(node, "namespace", None)
    name = getattr(node, "name", None)
    if isinstance(namespace, str) and namespace and isinstance(name, str) and name:
        return namespace, name
    return None


def _default_branch(branches: object) -> str:
    """The name of the destination's default branch, or `main` when the response names none."""
    if isinstance(branches, Mapping):
        for name, data in branches.items():
            if getattr(data, "is_default", False) is True and isinstance(name, str):
                return name
    return "main"


def _permission_identifiers(groups: object) -> list[object]:
    """Every permission identifier of the account, across the account groups the SDK groups them by."""
    if not isinstance(groups, Mapping):
        raise TypeError(_UNUSABLE_ACCESS_RESPONSE)
    return [item for group in groups.values() if isinstance(group, (list, tuple)) for item in group]


def _check_named_lineage(  # pylint: disable=too-many-arguments
    client: Any,
    schema: Mapping[str, Any],
    identifiers: list[object],
    setting: str,
    named: Any,
    *,
    branch: str,
    default_branch: str,
) -> LineageCheck | None:
    """Look up one named `source` or `owner` as a run does; return what stops it, or `None`.

    The lookup needs `view` on the named kind only: it reads the name and excludes every
    relationship of the kind, as `InfrahubAdapter._resolve_named_lineage_node` does.
    """
    # pylint: disable-next=import-outside-toplevel
    from .infrahub_lineage import PermissionNeed, missing_permissions

    parts = _kind_parts(schema, named.kind)
    if parts is None:
        return LineageCheck(setting=setting, kind=named.kind, name=named.name, outcome="kind_missing")
    missing = missing_permissions(
        identifiers, needs=(PermissionNeed(parts[0], parts[1], "view"),), branch=branch, default_branch=default_branch
    )
    if missing:
        return LineageCheck(
            setting=setting,
            kind=named.kind,
            name=named.name,
            outcome="permission_missing",
            missing=tuple(need.identifier for need in missing),
        )
    relationships = [
        relationship.name
        for relationship in getattr(schema[named.kind], "relationships", None) or ()
        if isinstance(getattr(relationship, "name", None), str)
    ]
    found = client.filters(
        kind=named.kind, branch=branch, include=["name"], exclude=relationships, name__value=named.name
    )
    if not isinstance(found, list):
        raise TypeError(_UNUSABLE_ACCESS_RESPONSE)
    if not found:
        return LineageCheck(setting=setting, kind=named.kind, name=named.name, outcome="not_found")
    if len(found) > 1:
        return LineageCheck(setting=setting, kind=named.kind, name=named.name, outcome="ambiguous")
    return None


def _read_infrahub_destination_access(sync_configuration: SyncConfiguration, branch: str) -> DestinationAccess:
    """Read what the import account may do on `branch`: its permissions and its named lineage.

    One client reads the account's permission identifiers, the default branch, the schema of
    `branch` (for each mapped kind's namespace and name) and, when the account may look them
    up, the nodes that `source` and `owner` name (spec 007 FR-036, spec 009 decision D-1).
    A response of an unexpected shape is a read the destination rejected, with one fixed
    message.
    """
    # pylint: disable-next=import-outside-toplevel
    from .infrahub_lineage import missing_permissions, parse_infrahub_lineage_settings, write_needs

    lineage_settings = parse_infrahub_lineage_settings(sync_configuration.configuration.destination.settings).settings
    named = (
        {}
        if lineage_settings is None
        else {
            setting: node
            for setting, node in (("source", lineage_settings.source), ("owner", lineage_settings.owner))
            if node is not None
        }
    )

    def collect(client: Any) -> DestinationAccess:
        identifiers = _permission_identifiers(client.get_user_permissions())
        default_branch = _default_branch(client.branch.all())
        schema = client.schema.all(branch=branch)
        if not isinstance(schema, Mapping):
            raise TypeError(_UNUSABLE_ACCESS_RESPONSE)
        missing_by_kind: dict[str, tuple[str, ...]] = {}
        for mapping in sync_configuration.configuration.schema_mapping:
            parts = _kind_parts(schema, mapping.name)
            if parts is None:
                continue
            missing = missing_permissions(
                identifiers,
                needs=write_needs(*parts, branch=branch, default_branch=default_branch),
                branch=branch,
                default_branch=default_branch,
            )
            if missing:
                missing_by_kind[mapping.name] = tuple(need.identifier for need in missing)
        checks = (
            _check_named_lineage(
                client, schema, identifiers, setting, node, branch=branch, default_branch=default_branch
            )
            for setting, node in named.items()
        )
        lineage = tuple(check for check in checks if check is not None)
        return DestinationAccess(branch=branch, missing_by_kind=missing_by_kind, lineage=lineage)

    def read(client: Any) -> DestinationAccess:
        try:
            return collect(client)
        except (AttributeError, TypeError, KeyError):
            raise DestinationSchemaReadError(_UNUSABLE_ACCESS_RESPONSE, reason="rejected") from None

    return _infrahub_call(sync_configuration, branch, "access read", read)


# The one message every normalization failure carries. Fixed, so a hostile response puts
# nothing into it: not an exception type name — a metaclass executes on that read — and
# never third-party exception text.
_UNUSABLE_SCHEMA_RESPONSE = "destination returned an unusable schema response"


def _normalized_schema_snapshot(schema: object) -> Mapping[str, Any]:
    """Normalize one client schema response inside one total typed boundary.

    A response the client call accepted but that is not a usable schema is still a read
    the destination rejected. The entire normalization — the root check, iterating the
    members, reading their attribute and relationship shapes, and validating the built
    snapshot — runs under one rule: any ordinary ``Exception`` it raises (``items()``
    raising, a raising attribute property, raising iteration — whatever a third-party
    response can do) becomes one *new* :class:`DestinationSchemaReadError` carrying the
    fixed message and ``reason="rejected"``. The rejection reads nothing from the
    exception — not its type, whose ``__name__`` a hostile metaclass executes on — and a
    ``DestinationSchemaReadError`` raised during normalization is rewrapped rather than
    passed through, so untrusted response code cannot forge its own reason.
    ``BaseException`` still propagates.
    """
    try:
        return _build_schema_snapshot(schema)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # The totality rule: re-raised typed, nothing read.
        raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected") from None


def _build_schema_snapshot(schema: object) -> dict[str, Any]:
    """Build the snapshot from a third-party response, inside the boundary above.

    Each kind carries its ordered ``human_friendly_id`` and ``uniqueness_constraints``
    component paths and, per member, every property that can change a constructed
    runtime model or a planned write. Nothing else from the response crosses.
    """
    from infrahub_sdk.schema.main import GenericSchemaAPI  # pylint: disable=import-outside-toplevel

    if not isinstance(schema, Mapping):
        raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
    snapshot: dict[str, Any] = {}
    for kind, node in schema.items():
        if not isinstance(kind, str):
            raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
        # One namespace per kind, shared by both groups, so a relationship cannot reuse an
        # attribute's name any more than another attribute can.
        claimed: set[str] = set()
        snapshot[kind] = {
            "human_friendly_id": _optional_string_path(getattr(node, "human_friendly_id", None)),
            "uniqueness_constraints": _optional_string_paths(getattr(node, "uniqueness_constraints", None)),
            "attributes": _collected_members(
                getattr(node, "attributes", None), claimed=claimed, shape=_attribute_shape
            ),
            "relationships": _collected_members(
                getattr(node, "relationships", None), claimed=claimed, shape=_relationship_shape
            ),
        }
        if isinstance(node, GenericSchemaAPI):
            snapshot[kind]["used_by"] = _string_path(node.used_by)
    _require_usable_snapshot(snapshot)
    return snapshot


def _attribute_shape(attribute: Any) -> dict[str, Any]:
    """The attribute properties that can change a runtime model or a planned write."""
    computed = getattr(attribute, "computed_attribute", None)
    shape: dict[str, Any] = {
        "kind": _member_text(attribute.kind),
        "optional": _exact_bool(attribute.optional),
        "default_value": _json_native_default(attribute.default_value),
        "unique": _exact_bool(attribute.unique),
        "read_only": _exact_bool(getattr(attribute, "read_only", False))
        or (computed is not None and getattr(computed, "kind", None) != "User"),
    }
    choices = getattr(attribute, "choices", None)
    if shape["kind"] == "Dropdown" and choices is not None:
        # The choice names of a Dropdown attribute (spec 007 research R4): the plan checks each
        # mapped value against them. Only the names; a choice's label, color and description
        # cannot change a planned write. Choices the schema does not state are left out, so
        # the plan does not refuse every value of an attribute whose choices are not known.
        shape["choices"] = _dropdown_choice_names(choices)
    return shape


def _dropdown_choice_names(choices: Any) -> list[str]:
    """The names of a Dropdown attribute's choices, as the SDK returns them (dicts or objects)."""
    names: list[str] = []
    for choice in choices:
        name = choice.get("name") if isinstance(choice, Mapping) else getattr(choice, "name", None)
        if not isinstance(name, str):
            raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
        names.append(name)
    return names


def _relationship_shape(relationship: Any) -> dict[str, Any]:
    """The relationship properties that can change a runtime model or a planned write."""
    return {
        "peer": relationship.peer,
        "cardinality": _member_text(relationship.cardinality),
        "optional": _exact_bool(relationship.optional),
        "kind": _member_text(relationship.kind),
        "read_only": _exact_bool(getattr(relationship, "read_only", False)),
    }


def _is_usable_member_name(name: object) -> bool:
    """Whether a name is text that means one member everywhere Sync carries it.

    Non-empty, and no character in a Unicode "Other" category (Cc, Cf, Cs, Co, Cn) or a
    Unicode "Separator" category (Zs, Zl, Zp). ``str.isprintable()`` is deliberately not
    the rule: it admits U+0020, so ``"bad name"`` would pass — and as an optional unmapped
    attribute such a name is compatible growth that never changes the consumed-semantics
    fingerprint, so no later check would look at it again.
    """
    if not isinstance(name, str) or not name:
        return False
    return not any(unicodedata.category(character)[0] in _UNUSABLE_NAME_CATEGORIES for character in name)


def _collected_members(
    members: Any,
    *,
    claimed: set[str],
    shape: Callable[[Any], dict[str, Any]],
) -> dict[str, Any]:
    """Collect one kind's members by name, refusing a name that cannot mean one member.

    A dict comprehension over a third-party response keeps the **last** of two members
    sharing a name, silently. The typed SDK admits that — duplicate attribute names,
    duplicate relationship names, and an attribute and a relationship sharing one name are
    all constructible — so the model built, the fingerprint computed from it, and every
    write planned against it would depend on the order the destination happened to answer
    in. A name is claimed once per kind across both groups, and a second claim is a
    response this adapter cannot read rather than a choice to make.

    A member name also becomes a model field name, a plan payload key, and text in logs and
    refusals, so a name that is not usable text — see :func:`_is_usable_member_name` — is
    refused here for the same reason: it is not a name Sync can carry through to those
    places intact.
    """
    collected: dict[str, Any] = {}
    for member in members or ():
        name = member.name
        if not _is_usable_member_name(name):
            raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
        if name in claimed:
            raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
        claimed.add(name)
        collected[name] = shape(member)
    return collected


def _optional_string_path(value: object) -> list[str]:
    """Copy an optional SDK component path without coercing malformed containers."""
    if value is None:
        return []
    return _string_path(value)


def _optional_string_paths(value: object) -> list[list[str]]:
    """Copy optional SDK component paths without coercing malformed containers."""
    if value is None:
        return []
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
    return [_string_path(path) for path in value]


def _string_path(value: object) -> list[str]:
    """Copy one non-string SDK sequence containing only string components."""
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
    components: list[str] = []
    for component in value:
        if not isinstance(component, str):
            raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
        components.append(component)
    return components


def _exact_bool(value: object) -> bool:
    """Return an SDK flag only when it is an exact boolean."""
    if value is True:
        return True
    if value is False:
        return False
    raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")


def _member_text(value: object) -> object:
    """Return the value of an SDK string enum, leaving anything else to the shape check."""
    return value.value if isinstance(value, Enum) else value


def _json_native_default(value: object) -> Any:
    """Keep a JSON-native declared default; refuse anything a model cannot reproduce.

    A non-finite float is refused here rather than carried: JSON has no encoding for it,
    so it could not survive the canonical projection a plan is identified by.
    """
    if isinstance(value, float) and not math.isfinite(value):
        raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Enum):
        return _json_native_default(value.value)
    if isinstance(value, (list, tuple)):
        return [_json_native_default(item) for item in value]
    if isinstance(value, Mapping) and all(isinstance(key, str) for key in value):
        return {key: _json_native_default(item) for key, item in value.items()}
    raise DestinationSchemaReadError(_UNUSABLE_SCHEMA_RESPONSE, reason="rejected")


def _require_usable_snapshot(snapshot: Mapping[str, Any]) -> None:
    """Refuse a built snapshot that is not the string shape its consumers expect.

    The last step inside the normalization boundary: the members were read without
    raising, every kind is a string and `_collected_members` has already settled every
    member *name*, but the snapshot is usable only when each declared text property is a
    string too — the shape the SDK contract promises and the content checks and the
    normalized runtime domain rely on.
    """
    for entry in snapshot.values():
        attributes: dict[str, Any] = entry["attributes"]
        relationships: dict[str, Any] = entry["relationships"]
        paths: list[Any] = [
            *entry["human_friendly_id"],
            *(component for constraint in entry["uniqueness_constraints"] for component in constraint),
        ]
        usable = (
            all(isinstance(attribute["kind"], str) for attribute in attributes.values())
            and all(
                isinstance(relationship["peer"], str)
                and isinstance(relationship["cardinality"], str)
                and isinstance(relationship["kind"], str)
                for relationship in relationships.values()
            )
            and all(isinstance(component, str) for component in paths)
        )
        if not usable:
            msg = "destination returned an unusable schema member shape"
            raise DestinationSchemaReadError(msg, reason="rejected")


class DeclarationSource(Protocol):
    """Where a reader of configuration facts gets the declaration of an adapter.

    The caller that knows where the declarations of its work come from gives the source to each
    reader. A reader never chooses a source.
    """

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration of the adapter with exactly this name, or ``None`` when there is none."""
        ...  # pylint: disable=unnecessary-ellipsis


class ListedDeclarationSource(DeclarationSource, Protocol):
    """A source that can also state the names of all its declarations."""

    def names(self) -> tuple[str, ...]:
        """Return the name of each declaration of the source, sorted."""
        ...  # pylint: disable=unnecessary-ellipsis


_PACKAGED_DECLARATION_SUFFIX = ".adapter.json"


class PackagedDeclarationSource:
    """The declarations stored as JSON documents in the Sync package.

    The documents are ``infrahub_sync/adapters/<name>.adapter.json`` for each adapter that is part
    of Sync: ``infrahub`` only (spec 031, FR-022b, T282). The declaration of
    any other source adapter comes from a registered version of its adapter file, never from this
    source. The documents are read on the first use of the source, not at import, and the source
    keeps them. Reading a declaration imports and runs no code of an adapter.
    """

    def __init__(self) -> None:
        self._declarations: Mapping[str, PackagedDeclaration] | None = None

    def _read(self) -> Mapping[str, PackagedDeclaration]:
        if self._declarations is None:
            declarations: dict[str, PackagedDeclaration] = {}
            for name in sorted(SYNC_ADAPTER_NAMES):
                # Not `files("infrahub_sync.adapters")`: that would import the adapters package.
                document = files("infrahub_sync") / "adapters" / f"{name}{_PACKAGED_DECLARATION_SUFFIX}"
                declaration = parse_packaged_declaration(document.read_bytes())
                if declaration.name != name:
                    msg = f"packaged declaration {document.name!r} states another adapter name"
                    raise ValueError(msg)
                declarations[name] = declaration
            self._declarations = MappingProxyType(declarations)
        return self._declarations

    def get(self, name: str) -> PackagedDeclaration | None:
        """Return the packaged declaration of the adapter with exactly this name, or ``None``."""
        return self._read().get(name)

    def names(self) -> tuple[str, ...]:
        """Return the name of each packaged declaration, sorted."""
        return tuple(self._read())


PACKAGED_DECLARATIONS = PackagedDeclarationSource()
"""The packaged source, for the entry points that pass it to the readers. A reader never names it."""


@dataclass(frozen=True, slots=True)
class AdapterCode:
    """The code of an adapter that stays in Sync, which a declaration cannot carry."""

    destination_schema_accessor: DestinationSchemaAccessor | None = None
    destination_access_accessor: DestinationAccessAccessor | None = None
    validator: ConfigurationValidator | None = None


_NO_ADAPTER_CODE = AdapterCode()
# Code is selected by the adapter name, and only the Infrahub adapter has code in Sync.
ADAPTER_CODE: Mapping[str, AdapterCode] = MappingProxyType(
    {
        INFRAHUB_ADAPTER_NAME: AdapterCode(
            destination_schema_accessor=_read_infrahub_destination_schema,
            destination_access_accessor=_read_infrahub_destination_access,
            validator=_validate_infrahub_settings,
        )
    }
)


def adapter_capabilities(declaration: AdapterDeclaration) -> AdapterConfigurationCapabilities:
    """Return the configuration facts of ``declaration``, with the accessors that Sync has for its name."""
    code = ADAPTER_CODE.get(declaration.name, _NO_ADAPTER_CODE)
    return declared_capabilities(
        declaration,
        destination_schema_accessor=code.destination_schema_accessor,
        destination_access_accessor=code.destination_access_accessor,
    )


def adapter_validator(declaration: AdapterDeclaration) -> ConfigurationValidator | None:
    """Return the check of a sync configuration that ``declaration`` asks for, or ``None`` when it asks for none.

    The check applies the rules that the declaration names, then the check that Sync has for the
    adapter name.
    """
    code = ADAPTER_CODE.get(declaration.name, _NO_ADAPTER_CODE).validator
    if not declaration.rules:
        return code
    rules: ConfigurationValidator = partial(apply_rules, declaration.rules)
    if code is None:
        return rules

    def _rules_then_code(sync_configuration: SyncConfiguration, role: AdapterRole) -> Sequence[ValidationFinding]:
        return (*rules(sync_configuration, role), *code(sync_configuration, role))

    return _rules_then_code


class UnknownAdapterCapabilitiesError(ValueError):
    """An adapter has no safe declared configuration boundary."""


def find_adapter_capabilities(name: str, *, declarations: DeclarationSource) -> AdapterConfigurationCapabilities | None:
    """Return the configuration facts of the adapter with exactly this name, or ``None`` when it has no declaration."""
    declaration = declarations.get(name)
    return None if declaration is None else adapter_capabilities(declaration)


def _require_declaration(name: str, declarations: DeclarationSource) -> AdapterDeclaration:
    # Exact, not case-folded: every consumer resolves the name verbatim (module import,
    # PluginLoader camelization, the destination check in the CLI), and the declared name is
    # hashed as written, so a folded match would admit names that split sync configuration identity.
    declaration = declarations.get(name)
    if declaration is None:
        msg = f"adapter {name!r} has no configuration capability declaration"
        raise UnknownAdapterCapabilitiesError(msg)
    return declaration


def get_adapter_capabilities(name: str, *, declarations: DeclarationSource) -> AdapterConfigurationCapabilities:
    """Return the configuration facts of the adapter with exactly this name, from ``declarations``.

    Raises:
        UnknownAdapterCapabilitiesError: the source has no declaration with this name.
    """
    return adapter_capabilities(_require_declaration(name, declarations))


CredentialField = Literal["password", "token", "username"]
"""A field of a stored credential; the Sync API stores no other."""


class UnknownCredentialMethodError(ValueError):
    """The block's ``auth_method`` is not one its adapter accepts; the message names the accepted values."""


@dataclass(frozen=True, slots=True)
class CredentialFieldMap:
    """Which stored credential field fills which setting of one source or destination block.

    ``settings`` maps each setting to the stored field that fills it. It is empty when the
    block's adapter and ``auth_method`` need no credential.
    """

    adapter_name: str
    settings: Mapping[str, CredentialField]

    @property
    def fields(self) -> frozenset[CredentialField]:
        """The stored fields a credential named by this block must hold."""
        return frozenset(self.settings.values())

    @property
    def needs_credential(self) -> bool:
        """Whether the block uses a credential at all."""
        return bool(self.settings)


def credential_field_map(
    adapter_name: str, settings: Mapping[str, Any], *, declarations: DeclarationSource
) -> CredentialFieldMap:
    """Return the stored fields a block of ``adapter_name`` with these ``settings`` needs, and where they go.

    The declaration of the adapter states the map. An adapter with an ``auth_method`` setting
    needs the fields of that method, and of the adapter's default method when the setting is
    absent.

    Raises:
        UnknownAdapterCapabilitiesError: ``declarations`` has no declaration of the adapter.
        UnknownCredentialMethodError: ``auth_method`` is not a method the adapter accepts.
    """
    return declared_credential_field_map(_require_declaration(adapter_name, declarations), settings)
