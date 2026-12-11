"""The capability declaration of an adapter: one JSON document, read as data.

Two models read the same document (``dev/specs/031-registered-adapters/contracts/adapter-file.md``):

- :class:`AdapterFileDeclaration` is the ``infrahub-sync-adapter.json`` of an adapter file. It states
  the roles ``["source"]``, ``["destination"]`` or ``["source", "destination"]``, and it must state
  the version, the Sync versions, the tags and the entry. An adapter with the role ``destination``
  states ``destination_schema_read: true`` and the write operations it supports
  (``dev/specs/036-write-non-infrahub-destinations/contracts/declaration.md``).
- :class:`PackagedDeclaration` is a declaration stored in the Sync package. It has no tags, its
  version is the one of Sync, and the declaration of the Infrahub adapter may state both roles. Its
  schema read comes from the code of Sync (``ADAPTER_CODE``), not from ``destination_schema_read``.

This module reads a declaration without importing or running any code of an adapter (FR-008). It
imports the configuration modules inside its functions, not at module level, because
``infrahub_sync.configuration`` reads declarations through this module.
"""

from __future__ import annotations

import json
import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, TypeVar
from urllib.parse import urlsplit

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from infrahub_sync.configuration.capabilities import (
        AdapterConfigurationCapabilities,
        CredentialFieldMap,
        DestinationAccessAccessor,
        DestinationSchemaAccessor,
    )
    from infrahub_sync.configuration.models import SyncConfiguration, ValidationFinding

DECLARATION_FILE_NAME: Final = "infrahub-sync-adapter.json"
SUPPORTED_FORMAT_VERSIONS: Final = frozenset({1})
INFRAHUB_ADAPTER_NAME: Final = "infrahub"
SYNC_ADAPTER_NAMES: Final = frozenset({INFRAHUB_ADAPTER_NAME})
"""The adapters that are part of the Sync package (spec 031, FR-022b): the Infrahub adapter only.

Sync never installs it and records or loads no adapter version of it: a run uses the module of the
Sync package. Its declaration is stored in the Sync package, next to its module. The generic REST API
adapter left the Sync package (T282): a run of it loads its installed version, as for every other
source adapter.
"""
RELATIVE_MAPPING_ENDPOINTS: Final = "relative-mapping-endpoints"

DeclarationErrorCode = Literal[
    "adapter-declaration-invalid",
    "adapter-declaration-missing",
    "adapter-format-unsupported",
]
AdapterRole = Literal["source", "destination"]
WriteOperation = Literal["create", "update", "delete"]
CredentialField = Literal["password", "token", "username"]

_ADAPTER_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
_TAG = re.compile(r"^[A-Za-z0-9_.]+$")
_IDENTIFIER = r"[A-Za-z_][A-Za-z0-9_]*"
_ENTRY = re.compile(rf"^{_IDENTIFIER}(\.{_IDENTIFIER})*:{_IDENTIFIER}$")
_MODULE_PREFIX = re.compile(rf"^{_IDENTIFIER}(\.{_IDENTIFIER})*\.?$")
_MAX_FIELD_NAME_LENGTH = 128


class AdapterDeclarationError(ValueError):
    """A declaration is missing, breaks a rule of its format, or has a format this release does not read.

    ``code`` is one of the codes of the contract. ``field`` names the field that breaks a rule, as a
    dotted path, and is ``None`` when the document as a whole cannot be read. The message never
    holds a value of the document.
    """

    def __init__(self, code: DeclarationErrorCode, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.code: DeclarationErrorCode = code
        self.field = field


# --- Rules ---------------------------------------------------------------------------------------


def _is_relative_request_path(endpoint: str) -> bool:
    """Return whether ``endpoint`` has no scheme, no authority, no query and no fragment."""
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    return not (parts.scheme or parts.netloc or parts.query or parts.fragment)


def relative_mapping_endpoints(
    sync_configuration: SyncConfiguration, role: AdapterRole
) -> tuple[ValidationFinding, ...]:
    """Refuse each schema mapping endpoint that is not a relative request path.

    The rule ``relative-mapping-endpoints``. An endpoint with a scheme, an authority, a query or a
    fragment could send the request, and the credential with it, to another server, or carry a
    value in the request line. The finding has the code, the severity, the location and the message
    that the check of the adapter table gave (FR-012).
    """
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.models import ValidationFinding

    block = (
        sync_configuration.configuration.source if role == "source" else sync_configuration.configuration.destination
    )
    message = (
        f"{block.name} schema mapping endpoints must be a relative request path without authority, "
        "user information, query parameters, or fragments"
    )
    return tuple(
        ValidationFinding(
            code="unsafe-rest-request-endpoint",
            severity="error",
            location=f"/configuration/schema_mapping/{index}/mapping",
            message=message,
        )
        for index, mapping in enumerate(sync_configuration.configuration.schema_mapping)
        if mapping.mapping and not _is_relative_request_path(mapping.mapping)
    )


KNOWN_RULES: Final[Mapping[str, Callable[[SyncConfiguration, AdapterRole], tuple[ValidationFinding, ...]]]] = (
    MappingProxyType({RELATIVE_MAPPING_ENDPOINTS: relative_mapping_endpoints})
)
"""The rules that a declaration of format 1 may name, and the code of each."""


def apply_rules(
    rules: Sequence[str], sync_configuration: SyncConfiguration, role: AdapterRole
) -> tuple[ValidationFinding, ...]:
    """Apply each named rule to ``sync_configuration`` in the order given, and return the findings.

    Raises:
        KeyError: a name is not a rule this release knows. A parsed declaration never holds one.
    """
    findings: list[ValidationFinding] = []
    for name in rules:
        findings.extend(KNOWN_RULES[name](sync_configuration, role))
    return tuple(findings)


# --- The document --------------------------------------------------------------------------------


def _is_setting_name(value: str) -> bool:
    """Return whether ``value`` is one setting name, in the pattern that configurations use."""
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.models import is_renderable_setting_path

    return "." not in value and is_renderable_setting_path(value)


def _is_setting_path(value: str) -> bool:
    """Return whether ``value`` is a dotted path of setting names."""
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.models import is_renderable_setting_path

    return is_renderable_setting_path(value)


def _require_distinct(values: tuple[str, ...]) -> None:
    if len(values) != len(set(values)):
        msg = "an item is listed twice"
        raise ValueError(msg)


def _require_all(values: tuple[str, ...], accepts: Callable[[str], bool], rule: str) -> None:
    if not all(accepts(value) for value in values):
        raise ValueError(rule)


class _Document(BaseModel):
    """A part of a declaration: an unknown field is refused, and no value is converted."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CredentialFieldsBySetting(_Document):
    """The credential fields that depend on the value of one setting (``auth_method`` today).

    ``values`` gives, for each value the adapter accepts, the map from a credential setting to the
    field of a stored credential that fills it. ``default`` is the value used when a block does
    not state the setting. The order of ``values`` is the order in which a message lists them.
    """

    setting: str
    default: str
    values: dict[str, dict[str, CredentialField]]

    @field_validator("setting")
    @classmethod
    def _require_setting_name(cls, value: str) -> str:
        if not _is_setting_name(value):
            msg = "must be a setting name"
            raise ValueError(msg)
        return value

    @field_validator("values")
    @classmethod
    def _require_default_value(
        cls, value: dict[str, dict[str, CredentialField]], info: ValidationInfo
    ) -> dict[str, dict[str, CredentialField]]:
        default = info.data.get("default")
        if default is not None and default not in value:
            msg = "must hold the default value"
            raise ValueError(msg)
        for filled in value.values():
            _require_all(tuple(filled), _is_setting_name, "each key of a map must be a setting name")
        return value


class CredentialFields(_Document):
    """How each credential setting maps to a field of a stored credential.

    ``fixed`` applies whatever the settings of a block are. ``by_setting`` applies when the map
    depends on one setting. A declaration states one of the two; an adapter that uses no
    credential states an empty ``fixed`` and no ``by_setting``.
    """

    fixed: dict[str, CredentialField]
    by_setting: CredentialFieldsBySetting | None

    @field_validator("fixed")
    @classmethod
    def _require_fixed_setting_names(cls, value: dict[str, CredentialField]) -> dict[str, CredentialField]:
        _require_all(tuple(value), _is_setting_name, "each key must be a setting name")
        return value

    @field_validator("by_setting")
    @classmethod
    def _require_one_table(
        cls, value: CredentialFieldsBySetting | None, info: ValidationInfo
    ) -> CredentialFieldsBySetting | None:
        if value is not None and info.data.get("fixed"):
            msg = "cannot be stated together with a fixed map"
            raise ValueError(msg)
        return value

    def credential_settings(self) -> frozenset[str]:
        """Return every setting that one of the maps fills."""
        settings = set(self.fixed)
        if self.by_setting is not None:
            for filled in self.by_setting.values.values():
                settings.update(filled)
        return frozenset(settings)


class Entry(_Document):
    """The import paths of the adapter class and of the model base, each as ``module:Class``."""

    adapter: str
    model: str

    @field_validator("adapter", "model")
    @classmethod
    def _require_import_path(cls, value: str) -> str:
        if _ENTRY.fullmatch(value) is None:
            msg = "must have the form module:Class"
            raise ValueError(msg)
        return value


class AdapterDeclaration(_Document):
    """The facts that every declaration states, whether it is in an adapter file or in the Sync package."""

    format_version: Literal[1]
    name: str
    roles: tuple[AdapterRole, ...]
    allowed_settings: tuple[str, ...]
    credential_setting_paths: tuple[str, ...]
    credential_fields: CredentialFields
    incremental_extraction: bool
    rules: tuple[str, ...]
    request_error_modules: tuple[str, ...]
    # Validated when absent too, so that a rule of a subclass that reads the roles always runs.
    destination_write_operations: tuple[WriteOperation, ...] = Field(default=(), validate_default=True)
    destination_schema_read: bool = Field(default=False, validate_default=True)

    @field_validator("name")
    @classmethod
    def _require_adapter_name(cls, value: str) -> str:
        if _ADAPTER_NAME.fullmatch(value) is None:
            msg = "must be a lowercase adapter name"
            raise ValueError(msg)
        return value

    @field_validator("allowed_settings")
    @classmethod
    def _require_setting_names(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _require_all(value, _is_setting_name, "each item must be a setting name")
        _require_distinct(value)
        return value

    @field_validator("credential_setting_paths")
    @classmethod
    def _require_credential_paths(cls, value: tuple[str, ...], info: ValidationInfo) -> tuple[str, ...]:
        _require_all(value, _is_setting_path, "each item must be a path of setting names")
        _require_distinct(value)
        allowed = info.data.get("allowed_settings")
        if allowed is not None and any(path.partition(".")[0] not in allowed for path in value):
            msg = "each path must start with an allowed setting"
            raise ValueError(msg)
        return value

    @field_validator("credential_fields")
    @classmethod
    def _require_declared_credential_settings(cls, value: CredentialFields, info: ValidationInfo) -> CredentialFields:
        paths = info.data.get("credential_setting_paths")
        if paths is not None and not value.credential_settings() <= set(paths):
            msg = "each setting that a map fills must be a credential setting path"
            raise ValueError(msg)
        allowed = info.data.get("allowed_settings")
        if allowed is not None and value.by_setting is not None and value.by_setting.setting not in allowed:
            msg = "the setting that selects a map must be an allowed setting"
            raise ValueError(msg)
        return value

    @field_validator("rules")
    @classmethod
    def _require_known_rules(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _require_all(value, KNOWN_RULES.__contains__, "each item must be a rule that this Sync release knows")
        _require_distinct(value)
        return value

    @field_validator("request_error_modules")
    @classmethod
    def _require_module_prefixes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _require_all(
            value,
            lambda prefix: _MODULE_PREFIX.fullmatch(prefix) is not None,
            "each item must be a module name prefix",
        )
        _require_distinct(value)
        return value


def _require_version(value: str) -> str:
    try:
        Version(value)
    except InvalidVersion:
        msg = "must be a version that can be ordered"
        raise ValueError(msg) from None
    return value


def _require_version_specifier(value: str) -> str:
    try:
        specifier = SpecifierSet(value)
    except InvalidSpecifier:
        specifier = None
    if not specifier:
        msg = "must be a version specifier"
        raise ValueError(msg)
    return value


def _require_writes_with_destination_role(
    value: tuple[WriteOperation, ...], info: ValidationInfo
) -> tuple[WriteOperation, ...]:
    """Refuse a write operation listed twice, and write operations without the role ``destination``."""
    _require_distinct(value)
    roles = info.data.get("roles")
    if value and roles is not None and "destination" not in roles:
        msg = "can be stated only with the role destination"
        raise ValueError(msg)
    return value


_ADAPTER_FILE_ROLES: Final[frozenset[tuple[AdapterRole, ...]]] = frozenset(
    {("source",), ("destination",), ("source", "destination")}
)


class AdapterFileDeclaration(AdapterDeclaration):
    """The ``infrahub-sync-adapter.json`` of an adapter file, format version 1.

    An adapter file states the role ``source``, the role ``destination`` or both (spec 036, FR-001).
    An adapter with the role ``destination`` must state ``destination_schema_read: true``; the
    schema read and the write operations can be stated only with that role (FR-002).

    Whether ``python_tag`` and ``platform`` equal what the carried libraries state, and whether the
    modules of ``entry`` are in the file, are checks on the archive and are not made here.
    """

    version: str
    sync_versions: str
    python_tag: str
    platform: str
    entry: Entry

    @field_validator("roles")
    @classmethod
    def _require_accepted_roles(cls, value: tuple[AdapterRole, ...]) -> tuple[AdapterRole, ...]:
        if value not in _ADAPTER_FILE_ROLES:
            msg = 'must be exactly ["source"], ["destination"] or ["source", "destination"] for an adapter file'
            raise ValueError(msg)
        return value

    @field_validator("destination_write_operations")
    @classmethod
    def _require_writes_of_a_destination(
        cls, value: tuple[WriteOperation, ...], info: ValidationInfo
    ) -> tuple[WriteOperation, ...]:
        return _require_writes_with_destination_role(value, info)

    @field_validator("destination_schema_read")
    @classmethod
    def _require_schema_read_of_a_destination(cls, value: bool, info: ValidationInfo) -> bool:
        roles = info.data.get("roles")
        if roles is None:
            return value
        if "destination" in roles and not value:
            msg = "must be true for an adapter with the role destination"
            raise ValueError(msg)
        if value and "destination" not in roles:
            msg = "can be true only with the role destination"
            raise ValueError(msg)
        return value

    @field_validator("version")
    @classmethod
    def _require_orderable_version(cls, value: str) -> str:
        return _require_version(value)

    @field_validator("sync_versions")
    @classmethod
    def _require_specifier(cls, value: str) -> str:
        return _require_version_specifier(value)

    @field_validator("python_tag", "platform")
    @classmethod
    def _require_tag(cls, value: str) -> str:
        if _TAG.fullmatch(value) is None:
            msg = "must be a tag"
            raise ValueError(msg)
        return value


class PackagedDeclaration(AdapterDeclaration):
    """A declaration stored in the Sync package.

    It has no ``python_tag`` and no ``platform``, and no ``version`` or ``sync_versions``: the
    adapter is part of the Sync package and has its version. ``entry`` is absent for the Infrahub
    adapter, whose code Sync selects by name. Only the declaration named ``infrahub`` may state the
    role ``destination``, and only a declaration with that role states write operations.
    """

    entry: Entry | None = None

    @field_validator("roles")
    @classmethod
    def _require_packaged_roles(cls, value: tuple[AdapterRole, ...], info: ValidationInfo) -> tuple[AdapterRole, ...]:
        if value == ("source",):
            return value
        if value == ("source", "destination") and info.data.get("name") == INFRAHUB_ADAPTER_NAME:
            return value
        msg = 'must be exactly ["source"], or ["source", "destination"] for the Infrahub adapter'
        raise ValueError(msg)

    @field_validator("destination_write_operations")
    @classmethod
    def _require_destination_role(
        cls, value: tuple[WriteOperation, ...], info: ValidationInfo
    ) -> tuple[WriteOperation, ...]:
        return _require_writes_with_destination_role(value, info)

    @field_validator("destination_schema_read")
    @classmethod
    def _refuse_stated_schema_read(cls, value: bool) -> bool:
        # The schema read of an adapter that is part of Sync is the code of Sync (`ADAPTER_CODE`).
        if value:
            msg = "is stated only by an adapter file; Sync gives the schema read of its own adapters"
            raise ValueError(msg)
        return value


# --- Parsing -------------------------------------------------------------------------------------

_INVALID: Final = "adapter-declaration-invalid"
_MISSING: Final = "adapter-declaration-missing"
_UNSUPPORTED: Final = "adapter-format-unsupported"
_Declaration = TypeVar("_Declaration", AdapterFileDeclaration, PackagedDeclaration)


def _invalid(message: str, *, field: str | None = None) -> AdapterDeclarationError:
    return AdapterDeclarationError(_INVALID, message, field=field)


_PLAIN_COMPONENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
_MAX_QUOTED_COMPONENT = 64


def _component(component: int | str) -> str:
    """Return one component of a field path, fit to print and to record.

    A component can be a key of the document, which the author of the file chose. A field name of
    the format or an index is kept as it is. Any other key is shown quoted, with each character that
    is not printable replaced by a space and at most 64 characters, so a dot, a control character
    or a NUL in a key never reaches a message, an answer or a record as it is.
    """
    if isinstance(component, int) or _PLAIN_COMPONENT.fullmatch(component):
        return str(component)
    cleaned = "".join(character if character.isprintable() else " " for character in component)
    return repr(cleaned[:_MAX_QUOTED_COMPONENT])


def _field_name(location: tuple[int | str, ...]) -> str | None:
    """Return the dotted path of one validation error, bounded, or ``None`` for the document itself."""
    if not location:
        return None
    return ".".join(map(_component, location))[:_MAX_FIELD_NAME_LENGTH]


def _rule_of(error: Mapping[str, Any]) -> str:
    """Return the broken rule of one validation error, without the value that broke it."""
    if error["type"] == "extra_forbidden":
        return "is not a field of this format version"
    if error["type"] == "missing":
        return "is required"
    message = str(error["msg"])
    return message.removeprefix("Value error, ")


def _parse(document: bytes | None, model: type[_Declaration]) -> _Declaration:
    if document is None:
        msg = f"the file has no {DECLARATION_FILE_NAME} at its root"
        raise AdapterDeclarationError(_MISSING, msg)
    try:
        data = json.loads(document)
    except (ValueError, RecursionError):
        # ValueError covers a document that is not UTF-8 text and one that is not JSON.
        msg = "the declaration is not a JSON document"
        raise _invalid(msg) from None
    if type(data) is not dict:  # pylint: disable=unidiomatic-typecheck  # A JSON object and nothing else.
        msg = "the declaration is not a JSON object"
        raise _invalid(msg)
    if "format_version" not in data:
        msg = "declaration field 'format_version' is required"
        raise _invalid(msg, field="format_version")
    format_version = data["format_version"]
    if type(format_version) is not int:  # pylint: disable=unidiomatic-typecheck  # `true` is not a version.
        msg = "declaration field 'format_version' must be an integer"
        raise _invalid(msg, field="format_version")
    if format_version not in SUPPORTED_FORMAT_VERSIONS:
        # Checked before the fields: a later format adds fields, which format 1 would refuse as unknown.
        supported = ", ".join(str(version) for version in sorted(SUPPORTED_FORMAT_VERSIONS))
        msg = f"declaration format version {format_version} is not one this release reads ({supported})"
        raise AdapterDeclarationError(_UNSUPPORTED, msg, field="format_version")
    try:
        return model.model_validate_json(document)
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_url=False, include_context=False)[0]
        field = _field_name(error["loc"])
        subject = "the declaration" if field is None else f"declaration field {field!r}"
        msg = f"{subject} is invalid: {_rule_of(error)}"
        raise _invalid(msg, field=field) from None


def parse_declaration(document: bytes | None) -> AdapterFileDeclaration:
    """Parse the ``infrahub-sync-adapter.json`` of an adapter file.

    ``document`` is the bytes of the member, or ``None`` when the file has no such member.

    Raises:
        AdapterDeclarationError: with the code ``adapter-declaration-missing``,
            ``adapter-declaration-invalid`` or ``adapter-format-unsupported``, and the field name.
    """
    return _parse(document, AdapterFileDeclaration)


def parse_packaged_declaration(document: bytes) -> PackagedDeclaration:
    """Parse a declaration stored in the Sync package.

    Raises:
        AdapterDeclarationError: with the code ``adapter-declaration-invalid`` or
            ``adapter-format-unsupported``, and the field name.
    """
    return _parse(document, PackagedDeclaration)


# --- The facts that validation reads -------------------------------------------------------------


def declared_capabilities(
    declaration: AdapterDeclaration,
    *,
    destination_schema_accessor: DestinationSchemaAccessor | None = None,
    destination_access_accessor: DestinationAccessAccessor | None = None,
) -> AdapterConfigurationCapabilities:
    """Return the configuration facts of ``declaration`` in the form that validation reads.

    The accessors are code, which a declaration cannot carry. The caller gives them for the
    Infrahub adapter. A declaration that states ``destination_schema_read`` gives schema validation
    without an accessor: only a process that has loaded the adapter reads the schema (spec 036,
    FR-006). The rules that the declaration names are not part of the facts: validation
    applies them with :func:`apply_rules`.

    Raises:
        ValueError: the facts break a rule of :class:`AdapterConfigurationCapabilities`.
    """
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.capabilities import AdapterConfigurationCapabilities

    return AdapterConfigurationCapabilities(
        adapter_name=declaration.name,
        roles=frozenset(declaration.roles),
        allowed_settings=frozenset(declaration.allowed_settings),
        credential_setting_paths=declaration.credential_setting_paths,
        supported_destination_write_operations=frozenset(declaration.destination_write_operations),
        destination_schema_validation=declaration.destination_schema_read or destination_schema_accessor is not None,
        destination_schema_accessor=destination_schema_accessor,
        destination_access_accessor=destination_access_accessor,
        incremental_extraction=declaration.incremental_extraction,
    )


def declared_credential_field_map(declaration: AdapterDeclaration, settings: Mapping[str, Any]) -> CredentialFieldMap:
    """Return the stored fields that a block with these ``settings`` needs, and the setting each one fills.

    Raises:
        UnknownCredentialMethodError: the setting that selects the map holds a value that the
            adapter does not accept. The message names the accepted values.
    """
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.capabilities import CredentialFieldMap, UnknownCredentialMethodError

    by_setting = declaration.credential_fields.by_setting
    if by_setting is None:
        return CredentialFieldMap(declaration.name, MappingProxyType(dict(declaration.credential_fields.fixed)))
    value = settings.get(by_setting.setting, by_setting.default)
    if not isinstance(value, str) or value not in by_setting.values:
        msg = f"{by_setting.setting} of adapter {declaration.name!r} must be one of {', '.join(by_setting.values)}"
        raise UnknownCredentialMethodError(msg)
    return CredentialFieldMap(declaration.name, MappingProxyType(dict(by_setting.values[value])))
