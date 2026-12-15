"""Typed declared-configuration records and stable sync configuration identity."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from types import MappingProxyType
from typing import Annotated, Any, Literal, cast
from unicodedata import category

from diffsync.enum import DiffSyncFlags
from jinja2 import TemplateSyntaxError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_serializer,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError

from infrahub_sync import (
    IncrementalConfig,
    SchemaMappingField,
    SchemaMappingFilter,
    SchemaMappingModel,
    SchemaMappingTransform,
    SyncAdapter,
    SyncConfig,
    SyncStore,
    new_transform_environment,
)
from infrahub_sync.plan.canonical import canonical_json_bytes

from .removed_credential_format import REMOVED_CREDENTIAL_FORMAT_FAILURES, removed_credential_format_failures

CREDENTIAL_NAME_PATTERN = r"^[a-z][a-z0-9-]{0,62}$"
"""The name of a stored credential: lower case, a letter first, at most 63 characters.

A source or destination block names one with ``credential``; the stored credentials of the
Sync API use the same pattern, so a name a block can declare is a name the API can store.
"""
CREDENTIAL_SETTING_NAMES = frozenset({"api_key", "auth", "password", "token", "username"})
"""Every setting that the Infrahub adapter or a maintained source adapter declares as credential-bearing.

The Microsoft Graph adapter is the exception: parsing does not refuse its ``client_secret``.

A block that names a stored credential receives these values from it, so it may not also
declare them in ``settings``. Kept here rather than read from the adapter capabilities, which
import this module; a test holds it equal to their ``credential_setting_paths``.
"""
_SETTING_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
# A declared path component must survive pointer rendering unchanged, so the pointer built
# from the declaration and the pointer built while walking a sync configuration cannot disagree.
_MAX_SETTING_PATH_COMPONENT_LENGTH = 64
_SAFE_POINTER_RE = re.compile(r"^(/(?:[^~/]|~[01])*)*$")
_MAX_DECLARATION_DEPTH = 64
_MAX_VALIDATION_ERRORS = 256
_MAX_FINAL_FAILURES = 256
_MAX_ERROR_RECORD_ENTRIES = 16
_MAX_METADATA_KEY_LENGTH = 64
_MAX_ERROR_TYPE_LENGTH = 128
_MAX_LOCATION_MEMBERS = 64
_MAX_LOCATION_STRING_LENGTH = 256
_MAX_CONTEXT_POINTER_LENGTH = 4096
_MAX_CONTEXT_ENTRIES = 16
_MAX_CONTEXT_COLLECTION_MEMBERS = 128
_MAX_CONTEXT_STRING_LENGTH = 256
_MAX_CONTEXT_INTEGER = 2**63 - 1
# Findings are rendered straight into a raised message, so they carry the same bound.
_MAX_FINDING_TEXT_LENGTH = 256
# What replaces a collected secret wherever one is removed. Held here because both the
# finding producer and the boundaries that redact its output need the same token.
REDACTED = "***"
_UNSUPPORTED_DECLARED_FIELDS_ERROR = "unsupported_declared_fields"
_INVALID_UNICODE_SURROGATE_ERROR = "invalid_unicode_surrogate"
_INVALID_JSON_VALUE_ERROR = "invalid_json_value"
_INVALID_DIFFSYNC_FLAG_NAME_ERROR = "invalid_diffsync_flag_name"
_UNSUPPORTED_ADAPTER_SPEC_ERROR = "unsupported_adapter_spec"
_INVALID_TRANSFORM_EXPRESSION_ERROR = "invalid_transform_expression"
_CREDENTIAL_SETTING_WITH_NAMED_CREDENTIAL_ERROR = "credential_setting_with_named_credential"
_CREDENTIAL_SETTING_WITH_NAMED_CREDENTIAL_REASON = "credential setting refused because the block names a credential"
_REMOVED_CREDENTIAL_FORMAT_ERROR = "removed_credential_format"
# An installed source adapter is one Python import target: dot-separated identifiers,
# optionally naming a class after a colon. Every filesystem form a plugin loader would
# otherwise accept fails this by construction — a path separator, a leading "." or "~",
# an empty segment, a space — and a ".py" module tail is refused alongside it, because a
# loader reads that as a file rather than a module.
_INSTALLED_ADAPTER_SPEC = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*)*(:[A-Za-z_][A-Za-z0-9_]*)?$")
_SAFE_PYDANTIC_FAILURE_REASONS = {
    "missing": "required field is missing",
    "literal_error": "unsupported value",
    "extra_forbidden": "unsupported declared field",
    "string_pattern_mismatch": "does not match required pattern",
    "string_too_short": "value is too short",
    "string_too_long": "value is too long",
    "string_type": "wrong type",
    "model_type": "wrong type",
    "dict_type": "wrong type",
    "tuple_type": "wrong type",
    "int_type": "wrong type",
    "int_parsing": "wrong type",
    "int_from_float": "wrong type",
    "int_parsing_size": "number is outside supported range",
    _INVALID_TRANSFORM_EXPRESSION_ERROR: "transform expression is not valid Jinja2 syntax",
}
_DIFFSYNC_FLAG_CONTAINER_REASONS = frozenset({"diffsync flags must be declared as a list"})
_DIFFSYNC_FLAG_MEMBER_REASONS = frozenset(
    {
        "diffsync flag name must be a string",
        "unknown diffsync flag name",
    }
)
_JSON_NATIVE_FAILURE_REASONS = frozenset(
    {
        "maximum declared-content depth exceeded",
        "non-finite float",
        "non-JSON value",
        "non-string mapping key",
        "recursive list",
        "recursive mapping",
    }
)
_POINTER_CHARACTER_ESCAPES = {
    "\n": r"\n",
    "\r": r"\r",
    "\t": r"\t",
    ":": r"\u003a",
    ";": r"\u003b",
    "~": "~0",
    "/": "~1",
    "\\": r"\\",
}


class SyncConfigurationParseError(ValueError):
    """A declared sync configuration failed validation at a secret-safe public boundary.

    ``failures`` holds the value-free ``(location, reason)`` pairs the message is written from,
    so a caller can report each place without parsing the message. It is empty for a refusal
    that names no place, such as the removed credential format.
    """

    def __init__(self, message: str, failures: Sequence[tuple[str, str]] = ()) -> None:
        super().__init__(message)
        self.failures: tuple[tuple[str, str], ...] = tuple(failures)


class RemovedCredentialFormatError(SyncConfigurationParseError):
    """A declared sync configuration uses the removed `credentials` block or `$credential` references.

    A version that was stored before the removal raises it too, when its stored content is
    parsed. The message is fixed text: it names `credential: <name>` and nothing of the sync configuration.
    """


def is_renderable_setting_path(path: str) -> bool:
    """Return whether every dotted component is an exact, bounded setting name.

    Declared here — beneath both the capability and the credential declarations that
    check their setting paths against it — so neither module needs the other for it.
    """
    if not path or path.startswith(".") or path.endswith("."):
        return False
    return all(
        _SETTING_NAME.fullmatch(component) is not None and len(component) <= _MAX_SETTING_PATH_COMPONENT_LENGTH
        for component in path.split(".")
    )


def _raise_unsupported_declared_fields(
    *,
    location: str,
    fields: Sequence[str],
) -> None:
    """Raise one structured error whose context contains field names but no values."""
    pointer = "/" + location.replace(".", "/").replace("[", "/").replace("]", "")
    raise PydanticCustomError(
        _UNSUPPORTED_DECLARED_FIELDS_ERROR,
        "{location} contains unsupported declared fields: {fields}",  # noqa: RUF027
        {
            "location": location,
            "pointer": pointer,
            "fields": ", ".join(fields),
            "field_names": tuple(fields),
        },
    )


# Keys a sync configuration may declare beyond the legacy model's fields: the legacy runtime model does
# not carry them, the sync configuration model does.
_CONFIGURATION_ONLY_FIELDS: dict[type[BaseModel], frozenset[str]] = {SyncAdapter: frozenset({"credential"})}


def _require_known_fields(value: Any, model: type[BaseModel], *, location: str) -> None:
    """Prevent legacy permissive models from dropping declaration content before hashing."""
    if not isinstance(value, Mapping):
        return
    unknown = sorted(set(value) - set(model.model_fields) - _CONFIGURATION_ONLY_FIELDS.get(model, frozenset()))
    if unknown:
        _raise_unsupported_declared_fields(location=location, fields=unknown)


_SOURCE_LOCATION = "configuration.source"
_STRICT_CONFIGURATION_CHILDREN: dict[type[BaseModel], dict[str, tuple[type[BaseModel], bool]]] = {
    SyncConfig: {
        "store": (SyncStore, False),
        "source": (SyncAdapter, False),
        "destination": (SyncAdapter, False),
        "schema_mapping": (SchemaMappingModel, True),
        "incremental": (IncrementalConfig, False),
    },
    SchemaMappingModel: {
        "filters": (SchemaMappingFilter, True),
        "transforms": (SchemaMappingTransform, True),
        "fields": (SchemaMappingField, True),
    },
}


def _raise_unsupported_adapter_spec(*, location: str) -> None:
    """Raise one structured error for a source adapter outside installed resolution."""
    pointer = "/" + location.replace(".", "/")
    raise PydanticCustomError(
        _UNSUPPORTED_ADAPTER_SPEC_ERROR,
        "{location} contains an unsupported adapter specification",  # noqa: RUF027
        {"location": location, "pointer": pointer},
    )


def _require_installed_adapter_spec(value: Any, *, location: str) -> None:
    """Refuse a declared source adapter a registered worker could not safely resolve.

    A declaration is admitted when it names a dotted import target or an entry point, and
    refused when it names anything on a filesystem. Validation refuses every declared
    adapter with `adapter-override-not-supported`, and since spec 031 (T073) no run
    resolves one.
    """
    if type(value) is not str or _INSTALLED_ADAPTER_SPEC.fullmatch(value) is None:  # pylint: disable=unidiomatic-typecheck
        _raise_unsupported_adapter_spec(location=location)
    if value.partition(":")[0].endswith(".py"):
        _raise_unsupported_adapter_spec(location=location)


def _refuse_credential_settings_beside_a_named_credential(value: Mapping[Any, Any], *, location: str) -> None:
    """Refuse the credential settings of a block that names a stored credential.

    The stored credential fills them, so a value or a reference declared beside it would be a
    second, conflicting source. Only the setting names are reported, never their values.
    """
    if value.get("credential") is None:
        return
    settings = value.get("settings")
    if not isinstance(settings, Mapping):
        return
    refused = sorted(name for name in settings if isinstance(name, str) and name in CREDENTIAL_SETTING_NAMES)
    if not refused:
        return
    pointer = "/" + f"{location}.settings".replace(".", "/")
    raise PydanticCustomError(
        _CREDENTIAL_SETTING_WITH_NAMED_CREDENTIAL_ERROR,
        "{pointer} contains credential settings beside a named credential: {fields}",
        {"pointer": pointer, "fields": ", ".join(refused), "field_names": tuple(refused)},
    )


def _require_strict_model(value: Any, model: type[BaseModel], *, location: str) -> None:
    """Apply extra-forbid semantics to one registered legacy model node."""
    if not isinstance(value, Mapping):
        return
    _require_known_fields(value, model, location=location)
    if model is SyncAdapter:
        _refuse_credential_settings_beside_a_named_credential(value, location=location)
    if model is SyncConfig and value.get("adapters_path") is not None:
        _raise_unsupported_declared_fields(location=location, fields=("adapters_path",))
    if model is SyncAdapter and value.get("adapter") is not None:
        # Parsing lets the source name an installed adapter; validation then refuses it with
        # `adapter-override-not-supported`. The destination may not name one, because the
        # destination owns the schema-discovery and saved-plan write seams this release
        # qualifies only for the Infrahub adapter of the Sync package.
        if location != _SOURCE_LOCATION:
            _raise_unsupported_declared_fields(location=location, fields=("adapter",))
        _require_installed_adapter_spec(value["adapter"], location=f"{location}.adapter")
    for field_name, (child_model, many) in _STRICT_CONFIGURATION_CHILDREN.get(model, {}).items():
        child = value.get(field_name)
        child_location = f"{location}.{field_name}"
        if not many:
            _require_strict_model(child, child_model, location=child_location)
            continue
        if not isinstance(child, list):
            continue
        for index, member in enumerate(child):
            _require_strict_model(member, child_model, location=f"{child_location}[{index}]")


def _require_strict_configuration(value: Any) -> None:
    """Apply extra-forbid semantics throughout the legacy configuration shape."""
    _require_strict_model(value, SyncConfig, location="configuration")


def _require_unicode_scalars(value: str, *, location: str) -> None:
    """Reject UTF-16 surrogate code points before JSON serialization can replace them."""
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        pointer = location.removeprefix("$") or "/"
        raise PydanticCustomError(
            _INVALID_UNICODE_SURROGATE_ERROR,
            "{location} contains an invalid Unicode surrogate",  # noqa: RUF027
            {"location": location, "pointer": pointer},
        )


def _raise_invalid_json_value(*, location: str, reason: str) -> None:
    """Raise one structured, value-free error for invalid JSON-native content."""
    pointer = location.removeprefix("$") or "/"
    raise PydanticCustomError(
        _INVALID_JSON_VALUE_ERROR,
        "{location}: {reason}",  # noqa: RUF027
        {"location": location, "pointer": pointer, "reason": reason},
    )


def _require_json_native(
    value: Any,
    *,
    location: str = "$",
    _containers: frozenset[int] = frozenset(),
    _depth: int = 0,
) -> None:
    """Reject values outside JSON's native data model before Pydantic coercion."""
    if _depth > _MAX_DECLARATION_DEPTH:
        _raise_invalid_json_value(location=location, reason="maximum declared-content depth exceeded")
    value_type = type(value)
    if value_type is str:
        _require_unicode_scalars(value, location=location)
        return
    if value is None or value_type is bool or value_type is int:
        return
    if value_type is float:
        if not math.isfinite(value):
            _raise_invalid_json_value(location=location, reason="non-finite float")
        return
    if value_type is list:
        if id(value) in _containers:
            _raise_invalid_json_value(location=location, reason="recursive list")
        containers = _containers | {id(value)}
        for index, item in enumerate(value):
            _require_json_native(item, location=f"{location}/{index}", _containers=containers, _depth=_depth + 1)
        return
    if value_type is dict:
        if id(value) in _containers:
            _raise_invalid_json_value(location=location, reason="recursive mapping")
        containers = _containers | {id(value)}
        for key, item in value.items():
            if type(key) is not str:  # pylint: disable=unidiomatic-typecheck  # Exact JSON strings only.
                _raise_invalid_json_value(location=location, reason="non-string mapping key")
            item_location = f"{location}/{safe_pointer_component(key)}"
            _require_unicode_scalars(key, location=item_location)
            _require_json_native(item, location=item_location, _containers=containers, _depth=_depth + 1)
        return
    _raise_invalid_json_value(location=location, reason="non-JSON value")


def _refuse_removed_credential_format(value: object) -> None:
    """Refuse the removed credential format before any other check of the sync configuration."""
    failures = removed_credential_format_failures(value)
    if failures:
        raise PydanticCustomError(
            _REMOVED_CREDENTIAL_FORMAT_ERROR,
            "the sync configuration uses the removed credential format",
            {"parts": tuple(location for location, _reason in failures)},
        )


def _freeze_json(value: Any) -> Any:
    """Return an immutable recursive representation of validated JSON content."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: Any) -> Any:
    """Return JSON containers from an immutable declared-content representation."""
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


class _ImmutableSchemaMappingFilter(SchemaMappingFilter):
    """Configuration-local immutable form of a legacy schema filter."""

    model_config = ConfigDict(frozen=True)

    @field_validator("value")
    @classmethod
    def _freeze_value(cls, value: Any) -> Any:
        return _freeze_json(value)

    @field_serializer("value")
    def _serialize_value(self, value: Any) -> Any:
        return _thaw_json(value)


class _ImmutableSchemaMappingTransform(SchemaMappingTransform):
    """Configuration-local immutable form of a legacy schema transform."""

    model_config = ConfigDict(frozen=True)

    @field_validator("expression")
    @classmethod
    def _require_parseable_expression(cls, value: str) -> str:
        # Syntax only: filter names are bound at render time by the adapter model, and the
        # render sandbox, not admission, is what refuses unsafe access.
        try:
            new_transform_environment().parse(value)
        except TemplateSyntaxError:
            raise PydanticCustomError(
                _INVALID_TRANSFORM_EXPRESSION_ERROR,
                "transform expression is not valid Jinja2 syntax",
            ) from None
        return value


class _ImmutableSchemaMappingField(SchemaMappingField):
    """Configuration-local immutable form of a legacy schema field mapping."""

    model_config = ConfigDict(frozen=True)

    @field_validator("static")
    @classmethod
    def _freeze_static(cls, value: Any) -> Any:
        return _freeze_json(value)

    @field_serializer("static")
    def _serialize_static(self, value: Any) -> Any:
        return _thaw_json(value)


class _ImmutableSchemaMappingModel(SchemaMappingModel):
    """Configuration-local immutable form of one legacy schema mapping."""

    model_config = ConfigDict(frozen=True)

    identifiers: tuple[str, ...] | None = None
    filters: tuple[_ImmutableSchemaMappingFilter, ...] | None = None
    transforms: tuple[_ImmutableSchemaMappingTransform, ...] | None = None
    fields: tuple[_ImmutableSchemaMappingField, ...] = ()

    @field_serializer("identifiers", "filters", "transforms", "fields")
    def _serialize_collections(self, value: tuple[Any, ...] | None) -> list[Any] | None:
        return None if value is None else list(value)


class _ImmutableSyncAdapter(SyncAdapter):
    """Configuration-local immutable form of legacy adapter settings."""

    model_config = ConfigDict(frozen=True)

    # Refused when non-null by _require_strict_model; see adapters_path on _ImmutableSyncConfig.
    adapter: str | None = Field(default=None, exclude=True)

    settings: Mapping[str, Any] | None = Field(default_factory=dict, validate_default=True)

    # The stored credential that fills this block's credential settings at run time. Serialized
    # — and so covered by the sync configuration checksum — only when declared, so a sync configuration that does not
    # name one keeps the declared content, and the checksum, it had before the key existed.
    credential: str | None = Field(default=None, pattern=CREDENTIAL_NAME_PATTERN)

    @field_validator("settings")
    @classmethod
    def _freeze_settings(cls, value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
        return cast("Mapping[str, Any] | None", _freeze_json(value))

    @field_serializer("settings")
    def _serialize_settings(self, value: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return cast("dict[str, Any] | None", _thaw_json(value))

    @model_serializer(mode="wrap")
    def _omit_absent_keys(self, handler: Callable[[Any], dict[str, Any]]) -> dict[str, Any]:
        content = handler(self)
        for key in ("adapter", "credential"):
            if content.get(key) is None:
                content.pop(key, None)
        return content


class _ImmutableSyncSourceAdapter(_ImmutableSyncAdapter):
    """The source adapter, which may declare one installed resolution target.

    ``adapter`` is serialized — and so covered by the sync configuration checksum — whenever it is
    declared, because two sync configurations that resolve different source code are not the same
    sync configuration. It is omitted when absent, so a sync configuration that declares no source adapter keeps
    the exact declared content, and the exact checksum, it had before the field was
    admitted.
    """

    adapter: str | None = None


class _ImmutableSyncStore(SyncStore):
    """Configuration-local immutable form of legacy store settings."""

    model_config = ConfigDict(frozen=True)

    settings: Mapping[str, Any] | None = Field(default_factory=dict, validate_default=True)

    @field_validator("settings")
    @classmethod
    def _freeze_settings(cls, value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
        return cast("Mapping[str, Any] | None", _freeze_json(value))

    @field_serializer("settings")
    def _serialize_settings(self, value: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return cast("dict[str, Any] | None", _thaw_json(value))


class _ImmutableIncrementalConfig(IncrementalConfig):
    """Configuration-local immutable form of legacy incremental settings."""

    model_config = ConfigDict(frozen=True)


class _ImmutableSyncConfig(SyncConfig):
    """Deeply immutable declared configuration without changing legacy runtime models."""

    model_config = ConfigDict(frozen=True)

    store: _ImmutableSyncStore | None = None
    source: _ImmutableSyncSourceAdapter
    destination: _ImmutableSyncAdapter
    # Refused when non-null by _require_strict_model, so the value is always null. Excluded
    # from the dump: carrying a constant into the checksum makes removing it a rehash later.
    adapters_path: tuple[str, ...] | None = Field(default=None, exclude=True)
    order: tuple[str, ...] = ()
    schema_mapping: tuple[_ImmutableSchemaMappingModel, ...] = ()
    diffsync_flags: tuple[str | DiffSyncFlags, ...] = ()
    incremental: _ImmutableIncrementalConfig | None = None

    @field_validator("diffsync_flags", mode="before")
    @classmethod
    def _require_named_diffsync_flags(cls, value: Any) -> Any:
        # pylint: disable=unidiomatic-typecheck
        if type(value) is not list:
            # The legacy validator raises TypeError here, which Pydantic does not convert
            # into a ValidationError; refuse the container shape before it runs.
            reason = "diffsync flags must be declared as a list"
            raise PydanticCustomError(
                _INVALID_DIFFSYNC_FLAG_NAME_ERROR,
                reason,
                {"reason": reason},
            )
        for index, item in enumerate(value):
            if type(item) is not str:
                reason = "diffsync flag name must be a string"
                raise PydanticCustomError(
                    _INVALID_DIFFSYNC_FLAG_NAME_ERROR,
                    reason,
                    {"index": index, "reason": reason},
                )
            if item not in DiffSyncFlags.__members__:
                reason = "unknown diffsync flag name"
                raise PydanticCustomError(
                    _INVALID_DIFFSYNC_FLAG_NAME_ERROR,
                    reason,
                    {"index": index, "reason": reason},
                )
        # pylint: enable=unidiomatic-typecheck
        return value

    @field_serializer("order", "schema_mapping")
    def _serialize_collections(self, value: tuple[Any, ...] | None) -> list[Any] | None:
        return None if value is None else list(value)

    @field_serializer("diffsync_flags")
    def _serialize_diffsync_flags(self, value: tuple[str | DiffSyncFlags, ...]) -> list[str]:
        return [item.name if isinstance(item, DiffSyncFlags) else item for item in value]


class SyncConfigurationMetadata(BaseModel):
    """Behavior-affecting metadata included in declared sync configuration identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter_api_version: Literal[1] = 1


# An omission reason reaches a finding message verbatim, so the bound is what keeps the
# reason plus the fixed message template under _MAX_FINDING_TEXT_LENGTH: an over-long
# reason is a registration-time refusal here, never a finding-construction crash.
_MAX_OMISSION_REASON_LENGTH = 160
# Acceptance is exactly ``str.isprintable()``. A reason reaches an operator-facing
# finding message verbatim, so every character a rendered line cannot carry — a control
# character or ANSI escape (Cc), a format character such as a bidi override (Cf), a
# surrogate (Cs), a private-use or unassigned code point (Co, Cn), a line or paragraph
# separator (Zl, Zp), a non-space separator such as U+00A0 (Zs) — is refused by the one
# closed property Python defines, not by a category list that has to enumerate them.
# The ordinary space stays legal: ``' '.isprintable()`` is True.
_UNPRINTABLE_OMISSION_REASON_ERROR = "unprintable_omission_reason"

_OmissionFieldName = Annotated[str, StringConstraints(min_length=1)]


class _OmissionDeclaration(BaseModel):
    """One declared intent: this destination content is intentionally not synchronized."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str = Field(min_length=1)
    # Omit the list to omit the whole kind; an empty list would declare nothing.
    fields: tuple[_OmissionFieldName, ...] | None = Field(default=None, min_length=1)
    reason: str | None = Field(default=None, min_length=1, max_length=_MAX_OMISSION_REASON_LENGTH)

    @field_validator("reason")
    @classmethod
    def _require_printable_reason(cls, value: str | None) -> str | None:
        """Refuse a reason no rendered line can carry safely, without echoing it."""
        if value is not None and not value.isprintable():
            reason = "omission reason must contain only printable characters"
            raise PydanticCustomError(_UNPRINTABLE_OMISSION_REASON_ERROR, reason, {"reason": reason})
        return value

    @field_serializer("fields")
    def _serialize_fields(self, value: tuple[str, ...] | None) -> list[str] | None:
        return None if value is None else list(value)


class ValidationFinding(BaseModel):
    """Stable, secret-safe result produced by configuration validation."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    code: str = Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=_MAX_FINDING_TEXT_LENGTH)
    # Exactly the two contract severities. "warning" is reported by the two contract
    # section 4 families in configuration/warnings.py and nothing else — the core and the
    # adapter containment boundary emit errors only, so a capability author still cannot
    # write a severity into silence. A third severity has no reporting surface and is
    # refused here.
    severity: Literal["error", "warning"]
    location: str = Field(pattern=r"^(/(?:[^~/]|~[01])*)*$", max_length=_MAX_FINDING_TEXT_LENGTH)
    message: str = Field(min_length=1, max_length=_MAX_FINDING_TEXT_LENGTH)


class SyncConfiguration(BaseModel):
    """Strict version-1 envelope containing only declared, non-secret content."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    format_version: Literal[1] = 1
    configuration: _ImmutableSyncConfig
    configuration_metadata: SyncConfigurationMetadata = Field(default_factory=SyncConfigurationMetadata)
    # Always serialized, the empty tuple included: omissions change the validation report a
    # version produces, so they sit inside declared identity, and serializing the empty
    # declaration keeps absent and empty from being two different byte streams.
    omissions: tuple[_OmissionDeclaration, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _require_strict_json_input(cls, value: Any) -> Any:
        _require_json_native(value)
        _refuse_removed_credential_format(value)
        return value

    @field_validator("configuration", mode="before")
    @classmethod
    def _reject_ignored_configuration_fields(cls, value: Any) -> Any:
        _require_strict_configuration(value)
        return value

    @field_serializer("omissions")
    def _serialize_omissions(self, value: tuple[_OmissionDeclaration, ...]) -> list[_OmissionDeclaration]:
        return list(value)

    def declared_content(self) -> dict[str, Any]:
        """Return the exact JSON-native content covered by the sync configuration checksum."""
        return self.model_dump(mode="json", by_alias=True)

    def checksum(self) -> str:
        """Return lowercase SHA-256 over canonical declared sync configuration content."""
        return sha256(canonical_json_bytes(self.declared_content(), kind="sync configuration")).hexdigest()


def _escape_pointer_character(character: str) -> str:
    """Escape one already-bounded exact character for visible diagnostics."""
    escaped = _POINTER_CHARACTER_ESCAPES.get(character)
    if escaped is not None:
        return escaped
    if character.isprintable():
        return character
    codepoint = ord(character)
    return f"\\u{codepoint:04x}" if codepoint <= 0xFFFF else f"\\U{codepoint:08x}"


def safe_pointer_component(value: object) -> str:
    """Escape one validation path component for visible, single-line display."""
    return "".join(_escape_pointer_character(character) for character in str(value))


def _has_closed_metadata_shape(value: object, *, max_entries: int) -> bool:
    """Return whether metadata is a bounded exact dict with inert exact-string keys."""
    if type(value) is not dict:  # pylint: disable=unidiomatic-typecheck
        return False
    if len(value) > max_entries:
        return False
    return all(
        type(key) is str and len(key) <= _MAX_METADATA_KEY_LENGTH  # pylint: disable=unidiomatic-typecheck
        for key in value
    )


def _safe_validation_location(raw_location: object) -> tuple[str, bool]:
    """Decode a bounded location and report whether every component was valid."""
    if type(raw_location) is not tuple:  # pylint: disable=unidiomatic-typecheck
        return "/", False
    if len(raw_location) > _MAX_LOCATION_MEMBERS:
        return "/", False
    components: list[str] = []
    complete = True
    for component in raw_location:
        if type(component) is str:  # pylint: disable=unidiomatic-typecheck
            if len(component) > _MAX_LOCATION_STRING_LENGTH:
                complete = False
                break
            components.append(safe_pointer_component(component))
        elif type(component) is int:  # pylint: disable=unidiomatic-typecheck
            if not 0 <= component <= _MAX_CONTEXT_INTEGER:
                complete = False
                break
            components.append(str(component))
        else:
            complete = False
            break
    location = "/" + "/".join(components) if components else "/"
    return location, complete


def _render_context_pointer(pointer: str) -> str:
    """Encode diagnostic delimiters in an already-valid RFC 6901 pointer."""
    return pointer.replace("\\", r"\\").replace(":", r"\u003a").replace(";", r"\u003b")


def _safe_context_pointer(value: object) -> str | None:
    """Decode one bounded absolute RFC 6901 pointer without executable values."""
    if type(value) is not str:  # pylint: disable=unidiomatic-typecheck
        return None
    if len(value) > _MAX_CONTEXT_POINTER_LENGTH or not value.startswith("/"):
        return None
    if _SAFE_POINTER_RE.fullmatch(value) is None:
        return None
    if not all(character.isprintable() for character in value):
        return None
    if any(category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for character in value):
        return None
    return _render_context_pointer(value)


def _closed_context(record: dict[object, object]) -> dict[object, object] | None:
    """Return a custom context only after its complete dictionary shape is safe."""
    context = record.get("ctx")
    if not _has_closed_metadata_shape(context, max_entries=_MAX_CONTEXT_ENTRIES):
        return None
    assert type(context) is dict  # pylint: disable=unidiomatic-typecheck  # Narrow after the exact-type gate.
    return cast("dict[object, object]", context)


def _safe_context_string(value: object) -> str | None:
    """Return one bounded exact custom-context string."""
    if type(value) is not str or len(value) > _MAX_CONTEXT_STRING_LENGTH:  # pylint: disable=unidiomatic-typecheck
        return None
    return value


def _validation_record_header(
    record: object,
) -> tuple[dict[object, object], str, object, str, bool] | None:
    """Validate and return the bounded fields shared by every diagnostic record."""
    if not _has_closed_metadata_shape(record, max_entries=_MAX_ERROR_RECORD_ENTRIES):
        return None
    assert type(record) is dict  # pylint: disable=unidiomatic-typecheck  # Narrow after the exact-type gate.
    safe_record = cast("dict[object, object]", record)
    error_type = safe_record.get("type")
    if type(error_type) is not str or len(error_type) > _MAX_ERROR_TYPE_LENGTH:  # pylint: disable=unidiomatic-typecheck
        return None
    raw_location = safe_record.get("loc")
    location, valid_location = _safe_validation_location(raw_location)
    return safe_record, error_type, raw_location, location, valid_location


def _decode_json_failure(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed JSON-native custom error context."""
    context = _closed_context(record)
    if context is not None:
        pointer = _safe_context_pointer(context.get("pointer"))
        reason = _safe_context_string(context.get("reason"))
        if pointer is not None and reason in _JSON_NATIVE_FAILURE_REASONS:
            return ((pointer, reason),)
    return ((location, "invalid JSON value"),)


def _decode_unicode_failure(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed Unicode-surrogate custom error context."""
    context = _closed_context(record)
    if context is not None:
        pointer = _safe_context_pointer(context.get("pointer"))
        if pointer is not None:
            return ((pointer, "invalid Unicode surrogate"),)
    return ((location, "invalid Unicode surrogate"),)


def _decode_unsupported_field_failures(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed unsupported-field custom error context."""
    return _decode_named_field_failures(record, location, reason="unsupported declared field")


def _decode_credential_setting_failures(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed credential-setting-beside-a-named-credential custom error context."""
    return _decode_named_field_failures(record, location, reason=_CREDENTIAL_SETTING_WITH_NAMED_CREDENTIAL_REASON)


def _decode_named_field_failures(
    record: dict[object, object], location: str, *, reason: str
) -> tuple[tuple[str, str], ...]:
    """Decode one closed context that names the refused fields beneath one pointer."""
    context = _closed_context(record)
    if context is None:
        return ((location, reason),)
    pointer = _safe_context_pointer(context.get("pointer"))
    field_names = context.get("field_names")
    if (
        pointer is None
        or type(field_names) is not tuple  # pylint: disable=unidiomatic-typecheck
        or not 1 <= len(field_names) <= _MAX_CONTEXT_COLLECTION_MEMBERS
        or any(
            type(field_name) is not str or len(field_name) > _MAX_CONTEXT_STRING_LENGTH  # pylint: disable=unidiomatic-typecheck
            for field_name in field_names
        )
    ):
        return ((location, reason),)
    return tuple((f"{pointer}/{safe_pointer_component(field_name)}", reason) for field_name in field_names)


def _decode_diffsync_failure(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed DiffSync custom error context."""
    context = _closed_context(record)
    if context is not None:
        index = context.get("index")
        reason = _safe_context_string(context.get("reason"))
        # A container-shaped failure carries no member index; a member failure requires one.
        if index is None and reason in _DIFFSYNC_FLAG_CONTAINER_REASONS:
            return ((location, reason),)
        if (
            type(index) is int  # pylint: disable=unidiomatic-typecheck
            and 0 <= index <= _MAX_CONTEXT_INTEGER
            and reason in _DIFFSYNC_FLAG_MEMBER_REASONS
        ):
            return ((f"{location}/{index}", reason),)
    return ((location, "invalid diffsync flag name"),)


def _decode_removed_credential_format_failure(
    record: dict[object, object], location: str
) -> tuple[tuple[str, str], ...]:
    """Decode the parts of the removed credential format into their fixed failures."""
    context = _closed_context(record)
    parts = None if context is None else context.get("parts")
    known = {failure[0]: failure for failure in REMOVED_CREDENTIAL_FORMAT_FAILURES}
    # pylint: disable=unidiomatic-typecheck  # Exact types only: a subclass would run its own `__hash__`.
    if (
        type(parts) is not tuple
        or not 1 <= len(parts) <= len(known)
        or any(type(part) is not str or part not in known for part in parts)
    ):
        return ((location, "invalid value"),)
    # pylint: enable=unidiomatic-typecheck
    return tuple(known[cast("str", part)] for part in parts)


def _decode_adapter_spec_failure(record: dict[object, object], location: str) -> tuple[tuple[str, str], ...]:
    """Decode one closed unsupported-adapter-specification custom error context."""
    context = _closed_context(record)
    if context is not None:
        pointer = _safe_context_pointer(context.get("pointer"))
        if pointer is not None:
            return ((pointer, "unsupported adapter specification"),)
    return ((location, "unsupported adapter specification"),)


_CustomFailureDecoder = Callable[[dict[object, object], str], tuple[tuple[str, str], ...]]
_CUSTOM_FAILURE_DECODERS: dict[str, _CustomFailureDecoder] = {
    _INVALID_JSON_VALUE_ERROR: _decode_json_failure,
    _INVALID_UNICODE_SURROGATE_ERROR: _decode_unicode_failure,
    _UNSUPPORTED_DECLARED_FIELDS_ERROR: _decode_unsupported_field_failures,
    _INVALID_DIFFSYNC_FLAG_NAME_ERROR: _decode_diffsync_failure,
    _UNSUPPORTED_ADAPTER_SPEC_ERROR: _decode_adapter_spec_failure,
    _CREDENTIAL_SETTING_WITH_NAMED_CREDENTIAL_ERROR: _decode_credential_setting_failures,
    _REMOVED_CREDENTIAL_FORMAT_ERROR: _decode_removed_credential_format_failure,
}


def _decode_validation_record(record: object) -> tuple[tuple[str, str], ...]:
    """Decode one record through the closed diagnostic grammar."""
    header = _validation_record_header(record)
    if header is None:
        return (("/", "invalid value"),)
    safe_record, error_type, _raw_location, location, valid_location = header

    if not valid_location:
        return ((location, "invalid value"),)

    custom_decoder = _CUSTOM_FAILURE_DECODERS.get(error_type)
    if custom_decoder is not None:
        return custom_decoder(safe_record, location)

    reason = _SAFE_PYDANTIC_FAILURE_REASONS.get(error_type, "invalid value")
    return ((location, reason),)


def _decode_validation_errors(errors: object) -> tuple[tuple[str, str], ...]:
    """Decode returned Pydantic metadata with bounded total output."""
    if type(errors) is not list or not 1 <= len(errors) <= _MAX_VALIDATION_ERRORS:  # pylint: disable=unidiomatic-typecheck
        return (("/", "invalid value"),)
    failures: set[tuple[str, str]] = set()
    for record in errors:
        failures.update(_decode_validation_record(record))
        if len(failures) > _MAX_FINAL_FAILURES:
            return (("/", "invalid value"),)
    return tuple(sorted(failures))


def _sync_configuration_parse_error(
    failures: Sequence[tuple[str, str]],
) -> SyncConfigurationParseError:
    """Format one public parse error from value-free failure details."""
    return SyncConfigurationParseError(_parse_error_message(failures), failures)


def _parse_error_message(failures: Sequence[tuple[str, str]]) -> str:
    """Write the message of a parse error from value-free failure details."""
    details = "; ".join(f"{location}: {reason}" for location, reason in failures)
    return f"sync configuration is invalid at {details}"


def _is_removed_credential_format(errors: object) -> bool:
    """Whether the one validation error is the refusal of the removed credential format."""
    if type(errors) is not list or len(errors) != 1:  # pylint: disable=unidiomatic-typecheck
        return False
    record = errors[0]
    if type(record) is not dict:  # pylint: disable=unidiomatic-typecheck
        return False
    error_type = cast("dict[object, object]", record).get("type")
    # An exact string only: comparing a string subclass would run its own `__eq__`.
    return type(error_type) is str and error_type == _REMOVED_CREDENTIAL_FORMAT_ERROR  # pylint: disable=unidiomatic-typecheck


def parse_sync_configuration(value: object) -> SyncConfiguration:
    """Parse declared sync configuration content without exposing rejected input in errors."""
    if type(value) is not dict:  # pylint: disable=unidiomatic-typecheck  # Exact JSON object roots only.
        raise _sync_configuration_parse_error((("/", "non-JSON value"),))
    validation_errors: object | None = None
    try:
        return SyncConfiguration.model_validate(value)
    except ValidationError as exc:
        if exc.error_count() <= _MAX_VALIDATION_ERRORS:
            validation_errors = exc.errors(include_input=False, include_context=True, include_url=False)
    failures = _decode_validation_errors(validation_errors)
    if _is_removed_credential_format(validation_errors):
        raise RemovedCredentialFormatError(_parse_error_message(failures))
    raise _sync_configuration_parse_error(failures)


def sort_findings(findings: Sequence[ValidationFinding]) -> tuple[ValidationFinding, ...]:
    """Return findings in the stable cross-interface order."""
    # Error before warning at one location: errors prevent execution, warnings do not.
    # Deliberately still a KeyError on any third severity rather than a silent sort.
    severity_order = {"error": 0, "warning": 1}
    return tuple(sorted(findings, key=lambda item: (item.location, severity_order[item.severity], item.code)))
