"""Accumulating validation over one declared sync configuration.

Every check the shipped ``validate_configuration_credentials`` performed lives here as a finding
producer rather than a raise site, so a sync configuration carrying N independent defects yields N
findings.

Two orderings matter and they are deliberately different. ``_accumulate`` runs the checks in
the order the shipped code ran them, which is what makes the wrapper's first-error message
defined rather than incidental. ``collect_findings`` re-orders the same list into the stable
cross-interface order and bounds it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from hashlib import blake2b
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

from .capabilities import UnknownCredentialMethodError, adapter_capabilities, adapter_validator, credential_field_map
from .credential_admission import StoredCredentialFinding, stored_credential_findings
from .credentials import (
    _TRUNCATION_MARKER,
    CredentialConfigurationError,
    _bounded_location,
    _render_setting_name_list,
    _rendered_component,
)
from .models import (
    _MAX_FINDING_TEXT_LENGTH,
    REDACTED,
    SyncConfiguration,
    ValidationFinding,
    safe_pointer_component,
    sort_findings,
)
from .runtime import destination_has_branches
from .storage import UNSUPPORTED_STORE_MESSAGE, UNSUPPORTED_STORE_REASON
from .warnings import accumulate_intentional_omissions, accumulate_unqualified_optional_features

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration

    from .capabilities import (
        AdapterConfigurationCapabilities,
        AdapterRole,
        ConfigurationValidator,
        DeclarationSource,
    )

# Absolute settings name where to connect; relative ones name a path beneath it. Applying one
# rule to both would refuse every legitimate relative endpoint.
_ABSOLUTE_URL_SETTING_NAMES = frozenset({"base_url", "url"})
_RELATIVE_PATH_SETTING_NAMES = frozenset({"api_endpoint", "endpoint"})
_URL_SETTING_NAMES = _ABSOLUTE_URL_SETTING_NAMES | _RELATIVE_PATH_SETTING_NAMES
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})
# Matching models.py's own family of caps. A sync configuration with more findings than this is
# pathological, so bounding the work is not worth making the reported set depend on the
# order the defects were declared in.
_MAX_REPORTED_FINDINGS = 256

_CODE_ADAPTER_OVERRIDE_NOT_SUPPORTED = "adapter-override-not-supported"
_CODE_ADAPTER_ROLE_MISMATCH = "adapter-role-mismatch"
_CODE_ADAPTER_VALIDATOR_FINDING = "adapter-validator-finding"
_CODE_CREDENTIAL_NOT_USED = "credential-not-used"
_CODE_DESTINATION_BRANCH_UNSUPPORTED = "destination-branch-unsupported"
_CODE_ENDPOINT_NOT_ABSOLUTE = "endpoint-not-absolute"
_CODE_ENDPOINT_NOT_RELATIVE = "endpoint-not-relative"
_CODE_FINDING_LIMIT_REACHED = "finding-limit-reached"
_CODE_INLINE_CREDENTIAL_VALUE = "inline-credential-value"
_CODE_MISSING_ADAPTER = "missing-adapter"
_CODE_UNSUPPORTED_SYNC_STORE = UNSUPPORTED_STORE_REASON
_CODE_SETTING_CONTAINS_CREDENTIAL_MATERIAL = "setting-contains-credential-material"
_CODE_SETTING_NOT_A_STRING = "setting-not-a-string"
_CODE_UNDECLARED_SETTING = "undeclared-setting"

ADAPTER_OVERRIDE_NOT_SUPPORTED = _CODE_ADAPTER_OVERRIDE_NOT_SUPPORTED
"""The code of the finding for a sync configuration that sets ``source.adapter`` or ``destination.adapter``."""

# "~2" marks a truncated diagnostic pointer, and the finding pointer grammar refuses it: a "~"
# there must introduce "~0" or "~1". This marker is legal and, in a finding as the core emits
# one, unforgeable: safe_pointer_component escapes only unprintable characters into the
# "\uXXXX" form and U+2026 is printable, so a declared key can never render as one. Redaction
# is the exception: a redacted pointer carries a literal "…" where this marker was, so there
# the marker is a hint that the pointer was truncated rather than proof of it. Nothing
# collides, because the redaction tag carries its own digest.
_LOCATION_TRUNCATION_MARKER = r"\u2026"
# Truncation is lossy at two bounds — a declared key past 64 characters and the whole pointer
# past 256 — so two different defects can otherwise arrive as one byte-identical finding twice.
# The digest is taken over the untruncated pointer, so distinct pointers stay distinct and the
# operator can still tell two findings apart. Hex only: the pointer grammar refuses "~" and "/".
_LOCATION_DIGEST_LENGTH = 8


# The checks whose findings the location-precedence rule arbitrates between. A role's own name
# is the check identity for everything judged against that role's declared surface, including
# its adapter-owned validator, so two problems that role reports at one pointer both survive.
_CHECK_STORE = "store"
_CHECK_OMISSIONS = "omissions"
_CHECK_OPTIONAL_FEATURES = "features"

# Where an adapter-owned validator has standing to report. Its own role's subtree, plus the
# sync configuration content that belongs to no role: a schema mapping is declared once for the sync configuration
# and the rule `relative-mapping-endpoints` of the REST adapter declarations legitimately reports
# at it under either role.
_ROLE_INDEPENDENT_VALIDATOR_PREFIXES = ("/configuration/schema_mapping",)


@dataclass(frozen=True, slots=True)
class _AccumulatedFinding:
    """One finding, the message the raise-first code produced for its site, and its check."""

    finding: ValidationFinding
    legacy_message: str
    check: str = ""


def _from_check(check: str, accumulated: list[_AccumulatedFinding]) -> list[_AccumulatedFinding]:
    """Name the check one group of findings came from, which is what precedence is decided on."""
    return [replace(item, check=check) for item in accumulated]


def _from_module(check: str, findings: Iterable[ValidationFinding]) -> list[_AccumulatedFinding]:
    """Adopt findings a sibling emission module built, each carrying its own message."""
    return [_AccumulatedFinding(finding=finding, legacy_message=finding.message, check=check) for finding in findings]


def _unbounded_component(name: object) -> str:
    """Escape one declared key for a pointer, with no length bound and so no information lost."""
    return safe_pointer_component(str(name))


def _location_digest(unbounded_location: str) -> str:
    """Return the short tag that keeps two truncated pointers distinguishable."""
    digest = blake2b(unbounded_location.encode(), digest_size=_LOCATION_DIGEST_LENGTH // 2)
    return digest.hexdigest()


def _marked_location(pointer: str, digested: str) -> str:
    """Tag one pointer a lossy transform rewrote, so it cannot collide with another pointer.

    ``digested`` is what the pointer looked like before the transform dropped anything. The
    marker keeps the tag unforgeable and the digest keeps two pointers the transform mapped
    together apart; the result is re-cut to the field bound because the tag is appended to it.
    """
    suffix = _LOCATION_TRUNCATION_MARKER + _location_digest(digested)
    cut = pointer[: _MAX_FINDING_TEXT_LENGTH - len(suffix)]
    # A cut can land inside an escape pair and leave a trailing "~", which the grammar refuses.
    return cut.rstrip("~") + suffix


def _finding_location(location: str, unbounded_location: str | None = None) -> str:
    """Return one diagnostic pointer in the exact form ``ValidationFinding.location`` accepts.

    ``unbounded_location`` is the same pointer built without either length bound. It is only
    read when the pointer was actually truncated, and only to digest.
    """
    safe = location.replace(_TRUNCATION_MARKER, _LOCATION_TRUNCATION_MARKER)
    # "~2" survives escaping only as a truncation marker, so its presence means a declared key
    # was cut; a redacted component is the second lossy transform and an over-long pointer the
    # third bound. Either way information was dropped, and two distinct pointers must not
    # collapse onto one.
    lossy = _TRUNCATION_MARKER in location or REDACTED in location
    if not lossy and len(safe) <= _MAX_FINDING_TEXT_LENGTH:
        return safe
    return _marked_location(safe, location if unbounded_location is None else unbounded_location)


def _finding(*, code: str, severity: Literal["error"], location: str, message: str) -> ValidationFinding:
    """Build one finding whose stored pointer is still the pointer that was built.

    ``ValidationFinding`` normalizes what it stores — ``str_strip_whitespace`` trims a pointer
    whose last declared component ends in a space, and U+0020 is printable, so
    ``safe_pointer_component`` passes it through for the model to drop afterwards. That is a
    third lossy transform on a pointer alongside the two length bounds and redaction, and it
    obeys the same rule: no lossy transform may map two distinct pointers onto one. Left
    unmarked it deletes a finding outright, because ``_one_check_per_location`` then reads the
    two as one ``(code, location)`` pair.

    The check is the comparison rather than an escape for the space, so it holds for every
    normalization the model may grow, not only the one that bites today.
    """
    finding = ValidationFinding(code=code, severity=severity, location=location, message=message)
    if finding.location == location:
        return finding
    return ValidationFinding(
        code=code,
        severity=severity,
        # Marked from what the model stored, so the second construction is a fixed point.
        location=_marked_location(finding.location, location),
        message=message,
    )


def _finding_message(message: str) -> str:
    """Bound one finding message the way models.py bounds the text it renders."""
    if len(message) <= _MAX_FINDING_TEXT_LENGTH:
        return message
    return message[: _MAX_FINDING_TEXT_LENGTH - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER


def _accumulated(
    *,
    code: str,
    location: str,
    message: str,
    legacy_message: str | None = None,
    unbounded_location: str | None = None,
) -> _AccumulatedFinding:
    """Build one error finding, carrying the shipped message when it differs from the finding's."""
    return _AccumulatedFinding(
        finding=_finding(
            code=code,
            severity="error",
            location=_finding_location(location, unbounded_location),
            message=_finding_message(message),
        ),
        legacy_message=message if legacy_message is None else legacy_message,
    )


def _setting_at_path(settings: Mapping[str, object], path: str) -> tuple[bool, object | None]:
    current: object = settings
    for component in path.split("."):
        if not isinstance(current, Mapping) or component not in current:
            return False, None
        current = cast("Mapping[str, object]", current)[component]
    return True, current


def _settings_pointer(prefix: str, path: str, secrets: Sequence[str] = ()) -> str:
    """Build one settings pointer the same way the declared-content walk builds it.

    The only place a declared setting path becomes a pointer. An owned location and the walk
    must produce byte-identical strings, or a reference is accepted by one check and refused
    by the next; a second formatter is how that divergence gets reintroduced.

    A declared path is caller-influenced content like any other: redaction happens per
    component here, before the pointer is assembled and before any bound cuts it, because a
    bound that cuts through an unredacted component leaves a prefix nothing downstream matches.
    """
    return prefix + "".join(f"/{_rendered_component(component, secrets)}" for component in path.split("."))


def _unbounded_settings_pointer(prefix: str, path: str) -> str:
    """The same pointer with nothing redacted and nothing bounded.

    Ownership and the location digest are both decided on this form: two paths that redact or
    truncate onto one rendered pointer are still distinct settings.
    """
    return prefix + "".join(f"/{_unbounded_component(component)}" for component in path.split("."))


def _accumulate_undeclared_settings(
    *,
    settings: Mapping[str, object],
    allowed_settings: frozenset[str],
    prefix: str,
    render: Callable[[Iterable[str]], str],
    secrets: Sequence[str],
) -> list[_AccumulatedFinding]:
    """Report one finding per undeclared name, so N undeclared settings give N findings."""
    unsupported = set(settings) - allowed_settings
    if not unsupported:
        return []
    # The shipped code rendered the whole group into one message; that message stays the
    # wrapper's, and each name gets its own finding and its own pointer.
    legacy_message = render(unsupported)
    accumulated: list[_AccumulatedFinding] = []
    for name in sorted(unsupported):
        accumulated.append(
            _accumulated(
                code=_CODE_UNDECLARED_SETTING,
                location=f"{prefix}/{_rendered_component(name, secrets)}",
                unbounded_location=f"{prefix}/{_unbounded_component(name)}",
                message=render({name}),
                legacy_message=legacy_message,
            )
        )
    return accumulated


def _accumulate_credential_paths(
    settings: Mapping[str, object], paths: tuple[str, ...], prefix: str, *, secrets: Sequence[str]
) -> list[_AccumulatedFinding]:
    """Refuse a value at every declared credential-bearing path present in these settings.

    A block takes its credential from the stored credential it names with ``credential``. A
    block that names one is refused at parse time when it also declares a credential setting,
    so a value found here belongs to a block that names none.
    """
    accumulated: list[_AccumulatedFinding] = []
    for path in paths:
        present, value = _setting_at_path(settings, path)
        if not present or value is None:
            continue
        location = _settings_pointer(prefix, path, secrets)
        accumulated.append(
            _accumulated(
                code=_CODE_INLINE_CREDENTIAL_VALUE,
                location=location,
                unbounded_location=_unbounded_settings_pointer(prefix, path),
                message=f"{location} contains an inline credential value",
            )
        )
    return accumulated


def _accumulate_url_setting(value: object, *, setting_name: str, location: str) -> list[_AccumulatedFinding]:
    """Prove one declared endpoint setting carries no credential material and no scheme surprise."""
    if not isinstance(value, str):
        return [
            _accumulated(
                code=_CODE_SETTING_NOT_A_STRING,
                location=location,
                message=f"{location} must be declared as a string",
            )
        ]
    try:
        parsed = urlsplit(value)
    except ValueError:
        parsed = None
    if parsed is None or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return [
            _accumulated(
                code=_CODE_SETTING_CONTAINS_CREDENTIAL_MATERIAL,
                location=location,
                message=f"{location} cannot contain user information, query parameters, or fragments",
            )
        ]
    if setting_name in _ABSOLUTE_URL_SETTING_NAMES:
        if parsed.scheme not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
            return [
                _accumulated(
                    code=_CODE_ENDPOINT_NOT_ABSOLUTE,
                    location=location,
                    message=f"{location} must be an absolute http or https URL",
                )
            ]
    elif parsed.scheme or parsed.netloc:
        return [
            _accumulated(
                code=_CODE_ENDPOINT_NOT_RELATIVE,
                location=location,
                message=f"{location} must be a relative request path without a scheme or authority",
            )
        ]
    return []


def _is_finding_sequence(result: object) -> bool:
    """Return whether a validator returned findings. A str is a Sequence and is not findings."""
    if isinstance(result, (str, bytes)) or not isinstance(result, Sequence):
        return False
    return all(isinstance(item, ValidationFinding) for item in result)


def _revalidated_finding(item: ValidationFinding) -> ValidationFinding:
    """Rebuild one adapter-returned finding under the contract the core holds itself to.

    ``model_construct`` runs no field validator, so an object can satisfy
    ``isinstance(item, ValidationFinding)`` while carrying a severity outside the declared
    vocabulary, a non-string location, or text past the bound. Full model validation is what
    judges that, and the location and message go through the same bounds a core finding does.
    Anything unusable raises, and the caller contains it.
    """
    validated = ValidationFinding.model_validate(item.model_dump())
    if not (validated.location + validated.message).isprintable():
        # The core escapes an unprintable declared key rather than passing it through, so an
        # adapter may not put a raw control character into operator-facing text either.
        msg = "adapter finding carries an unprintable character"
        raise ValueError(msg)
    if validated.severity != "error":
        # The warning channel's emission rule is closed: only the two families in the
        # warnings module report warnings. The wrapper never raises on a warning, so an
        # adapter allowed to return one could write a defect into the non-blocking
        # channel; the caller contains this like any other unusable result.
        msg = "adapter finding carries a severity the adapter has no standing to report"
        raise ValueError(msg)
    return _finding(
        code=validated.code,
        severity="error",
        location=_finding_location(validated.location),
        message=_finding_message(validated.message),
    )


def _contained_validator_failure(
    adapter_name: str,
    *,
    role: AdapterRole,
    detail: str,
    secrets: Sequence[str],
) -> _AccumulatedFinding:
    """Report a validator that failed, without carrying anything the validator said."""
    return _accumulated(
        code=_CODE_ADAPTER_VALIDATOR_FINDING,
        location=f"/configuration/{role}",
        message=(
            f"adapter {_rendered_component(adapter_name, secrets)!r} configuration validator {detail} "
            f"for the {role} role"
        ),
    )


def _accumulate_adapter_validator(
    sync_configuration: SyncConfiguration,
    capabilities: AdapterConfigurationCapabilities,
    validator: ConfigurationValidator | None,
    *,
    role: AdapterRole,
    secrets: Sequence[str],
) -> list[_AccumulatedFinding]:
    """Run the validator of one adapter, keeping its own codes and locations."""
    if validator is None:
        return []
    # Everything the validator can influence stays inside one contained block. Its shape check
    # iterates the returned object and an isinstance against an ABC can invoke a hostile
    # __instancecheck__; sorting and joining read fields model_construct never validated. Move
    # work into this block rather than out of it.
    #
    # "Everything" means every ordinary failure. SystemExit and KeyboardInterrupt derive from
    # BaseException and are deliberately not caught: a validator that calls sys.exit or an
    # operator pressing Ctrl-C ends the process, and turning either into one contained finding
    # would be worse than the containment is worth.
    detail = "failed"
    try:
        result = validator(sync_configuration, role)
        # Past the call, anything that goes wrong is about what came back, not about the run.
        detail = "returned an unsupported result"
        if not _is_finding_sequence(result):
            return [_contained_validator_failure(capabilities.adapter_name, role=role, detail=detail, secrets=secrets)]
        findings = sort_findings([_revalidated_finding(item) for item in result])
        permitted = (f"/configuration/{role}", *_ROLE_INDEPENDENT_VALIDATOR_PREFIXES)
        if not all(_is_within(item.location, permitted) for item in findings):
            # An adapter owns its own role's declared surface and nothing else. Location
            # precedence accepts the first check to report at a pointer, so a finding placed
            # in the other role's subtree, the store's, or the credential declarations would
            # delete the core's own finding there — including a credential-safety one. That
            # is not precedence being wrong; it is a finding with no standing at that pointer.
            return [_contained_validator_failure(capabilities.adapter_name, role=role, detail=detail, secrets=secrets)]
        legacy_message = "; ".join(f"{_bounded_location(item.location)}: {item.message}" for item in findings)
    # A third-party validator may raise anything at all; containing it is the contract.
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        return [_contained_validator_failure(capabilities.adapter_name, role=role, detail=detail, secrets=secrets)]
    # One adapter can serve both roles, and a validator that cannot tell them apart reports the
    # same configuration-level defect twice. Which of the two survives is decided at the presentation
    # boundary, never here: the wrapper's message is element zero of this list.
    return [_AccumulatedFinding(finding=item, legacy_message=legacy_message) for item in findings]


def _accumulate_adapter(
    sync_configuration: SyncConfiguration,
    capabilities: AdapterConfigurationCapabilities,
    validator: ConfigurationValidator | None,
    *,
    role: AdapterRole,
    settings: Mapping[str, object],
    secrets: Sequence[str],
) -> list[_AccumulatedFinding]:
    """Run every check a declared adapter surface supports, in the shipped order."""
    accumulated: list[_AccumulatedFinding] = []
    if role not in capabilities.roles:
        accumulated.append(
            _accumulated(
                code=_CODE_ADAPTER_ROLE_MISMATCH,
                location=f"/configuration/{role}",
                message=(
                    f"adapter {_rendered_component(capabilities.adapter_name, secrets)!r} does not support "
                    f"the {role} role"
                ),
            )
        )
    prefix = f"/configuration/{role}/settings"
    accumulated.extend(
        _accumulate_undeclared_settings(
            settings=settings,
            allowed_settings=capabilities.allowed_settings,
            prefix=prefix,
            render=lambda names: (
                f"adapter {_rendered_component(capabilities.adapter_name, secrets)!r} contains unsupported "
                "declared settings "
                f"for the {role} role: {_render_setting_name_list(names, secrets)}"
            ),
            secrets=secrets,
        )
    )
    for setting_name in sorted(capabilities.allowed_settings & _URL_SETTING_NAMES):
        value = settings.get(setting_name)
        if value is None:
            continue
        location = _settings_pointer(prefix, setting_name, secrets)
        accumulated.extend(_accumulate_url_setting(value, setting_name=setting_name, location=location))
    accumulated.extend(
        _accumulate_adapter_validator(sync_configuration, capabilities, validator, role=role, secrets=secrets)
    )
    paths = capabilities.credential_setting_paths
    accumulated.extend(_accumulate_credential_paths(settings, paths, prefix, secrets=secrets))
    return accumulated


def _accumulate_store(sync_configuration: SyncConfiguration) -> list[_AccumulatedFinding]:
    """Refuse a store block without inspecting or exposing its settings."""
    if sync_configuration.configuration.store is None:
        return []
    return [
        _accumulated(
            code=_CODE_UNSUPPORTED_SYNC_STORE,
            location="/configuration/store",
            message=UNSUPPORTED_STORE_MESSAGE,
        )
    ]


def _is_within(location: str, prefixes: tuple[str, ...]) -> bool:
    """Return whether one pointer is one of `prefixes` or sits beneath one of them."""
    return any(location == prefix or location.startswith(f"{prefix}/") for prefix in prefixes)


def _accumulate_unused_credential(
    adapter: Any, *, role: AdapterRole, secrets: Sequence[str], declarations: DeclarationSource
) -> list[_AccumulatedFinding]:
    """Refuse a named credential the block's adapter and ``auth_method`` never use.

    A sync configuration that names a credential it does not use would keep that credential in use, and
    so undeletable, for nothing. An ``auth_method`` the adapter does not accept is not judged
    here: whether the block needs a credential is then unknown.
    """
    name = adapter.credential
    if name is None:
        return []
    try:
        field_map = credential_field_map(adapter.name, adapter.settings or {}, declarations=declarations)
    except UnknownCredentialMethodError:
        return []
    if field_map.needs_credential:
        return []
    return [
        _accumulated(
            code=_CODE_CREDENTIAL_NOT_USED,
            location=f"/configuration/{role}/credential",
            message=(
                f"{role} names credential {_rendered_component(name, secrets)!r}, but adapter "
                f"{_rendered_component(adapter.name, secrets)!r} with this auth_method uses no credential"
            ),
        )
    ]


def _accumulate_adapter_override(adapter: Any, *, role: AdapterRole) -> list[_AccumulatedFinding]:
    """Report a block that names the code of its adapter with the ``adapter`` setting (spec 031, FR-024).

    Sync loads a source adapter from the registered version of the adapter that ``name`` names,
    so a sync configuration cannot name other code. The message names the setting and never its value. A
    version that was stored with the setting still parses, and reports this finding.
    """
    if getattr(adapter, "adapter", None) is None:
        return []
    return [
        _accumulated(
            code=ADAPTER_OVERRIDE_NOT_SUPPORTED,
            location=f"/configuration/{role}/adapter",
            message=(
                f"{role}.adapter is not supported: Sync loads the adapter that {role}.name names from its "
                f"registered version; register a configuration version without {role}.adapter"
            ),
        )
    ]


def _accumulate_destination_branch(adapter: Any, *, secrets: Sequence[str]) -> list[_AccumulatedFinding]:
    """Report ``destination.settings.branch`` for a destination without branches (spec 036, FR-013).

    Only the destination adapter named exactly ``infrahub`` has branches, so the setting names a
    branch that no run of any other destination uses. Like every other setting check, it runs only
    for an adapter that has a declaration: an unknown adapter reports ``missing-adapter`` alone.
    """
    if destination_has_branches(adapter.name) or "branch" not in (adapter.settings or {}):
        return []
    return [
        _accumulated(
            code=_CODE_DESTINATION_BRANCH_UNSUPPORTED,
            location=_settings_pointer("/configuration/destination/settings", "branch"),
            message=(
                f"destination adapter {_rendered_component(adapter.name, secrets)!r} has no branches; "
                "remove destination.settings.branch"
            ),
        )
    ]


def _accumulate(
    sync_configuration: SyncConfiguration, secrets: Sequence[str] = (), *, declarations: DeclarationSource
) -> tuple[_AccumulatedFinding, ...]:
    """Run every check in the shipped execution order, never raising for a declared defect.

    Each adapter is judged with its declaration from ``declarations``.
    """
    accumulated: list[_AccumulatedFinding] = []
    accumulated.extend(_from_check(_CHECK_STORE, _accumulate_store(sync_configuration)))
    source = sync_configuration.configuration.source
    destination = sync_configuration.configuration.destination
    roles: tuple[tuple[AdapterRole, Any, AdapterDeclaration | None], ...] = (
        ("source", source, declarations.get(source.name)),
        ("destination", destination, declarations.get(destination.name)),
    )
    for role, adapter, declaration in roles:
        accumulated.extend(_from_check(role, _accumulate_adapter_override(adapter, role=role)))
        if declaration is None:
            # Settings cannot be judged against a surface that does not exist, so this role
            # reports exactly one finding and the rest of the sync configuration is unaffected.
            accumulated.extend(
                _from_check(
                    role,
                    [
                        _accumulated(
                            code=_CODE_MISSING_ADAPTER,
                            location=f"/configuration/{role}",
                            message=(
                                f"adapter {_rendered_component(adapter.name, secrets)!r} has no configuration "
                                "capability declaration"
                            ),
                        )
                    ],
                )
            )
            continue
        if role == "destination":
            accumulated.extend(_from_check(role, _accumulate_destination_branch(adapter, secrets=secrets)))
        accumulated.extend(
            _from_check(
                role,
                _accumulate_adapter(
                    sync_configuration,
                    adapter_capabilities(declaration),
                    adapter_validator(declaration),
                    role=role,
                    settings=adapter.settings or {},
                    secrets=secrets,
                ),
            )
        )
        accumulated.extend(
            _from_check(
                role, _accumulate_unused_credential(adapter, role=role, secrets=secrets, declarations=declarations)
            )
        )
    # The warning families run last, appended after the shipped execution order, so a
    # sync configuration carrying any legacy defect keeps its shipped first-error message at the
    # wrapper. Warnings before an error here are what the wrapper's first-*error* rule
    # exists for.
    accumulated.extend(_from_module(_CHECK_OMISSIONS, accumulate_intentional_omissions(sync_configuration, secrets)))
    accumulated.extend(
        _from_module(
            _CHECK_OPTIONAL_FEATURES,
            accumulate_unqualified_optional_features(sync_configuration, declarations=declarations),
        )
    )
    return tuple(accumulated)


def _one_check_per_location(accumulated: tuple[_AccumulatedFinding, ...]) -> list[ValidationFinding]:
    """Keep, at each location, only what the first check to report there said.

    At any one location one check is authoritative: a later check does not add a second finding
    where an earlier one already reported, and no code repeats at a location. Execution order
    decides which check that is. This runs at the presentation boundary and nowhere else — the
    wrapper reads the untouched accumulation, so its compatibility message cannot depend on it.
    """
    owner: dict[str, str] = {}
    seen: set[tuple[str, str]] = set()
    kept: list[ValidationFinding] = []
    for item in accumulated:
        finding = item.finding
        key = (finding.code, finding.location)
        if key in seen or owner.setdefault(finding.location, item.check) != item.check:
            continue
        seen.add(key)
        kept.append(finding)
    return kept


def collect_findings(
    sync_configuration: SyncConfiguration, secrets: Sequence[str] = (), *, declarations: DeclarationSource
) -> tuple[ValidationFinding, ...]:
    """Return every declared defect as a finding, in the stable cross-interface order.

    ``declarations`` gives the declaration of the source adapter and of the destination adapter.
    The caller chooses the source: the declarations of the Sync package, or the declaration of
    the active version of the adapter that the source names.

    ``secrets`` are the collected values a caller-declared key must not disclose. They are
    read here and never stored: a key carrying one is replaced whole before the length
    bounds cut it, which is the only point at which the complete key is still available.

    Bounded at 256. Accumulation itself never stops early, because truncating in execution
    order would make the surviving findings depend on the order the defects were declared in;
    the cut happens after the sort instead. When it fires, one ``finding-limit-reached``
    finding goes in its own sort position, which is first — its location is the empty pointer
    and every real pointer begins with "/" — so the suppression is reported at the top rather
    than buried at the end.
    """
    # sort_findings orders by (location, severity, code), and _one_check_per_location has
    # already made (code, location) unique, so no two findings can tie there. Uniqueness is
    # structural, which is why nothing breaks a tie before the cut below.
    findings = sort_findings(
        _one_check_per_location(_accumulate(sync_configuration, secrets, declarations=declarations))
    )
    if len(findings) <= _MAX_REPORTED_FINDINGS:
        return findings
    suppressed = findings[_MAX_REPORTED_FINDINGS:]
    # The maximum severity among the *suppressed* findings: a suppressed error must not
    # leave the presentation error-free, and warnings-only suppression must not turn an
    # error-free sync configuration into a refused one.
    sentinel_severity: Literal["error", "warning"] = (
        "error" if any(item.severity == "error" for item in suppressed) else "warning"
    )
    limit_reached = ValidationFinding(
        code=_CODE_FINDING_LIMIT_REACHED,
        severity=sentinel_severity,
        location="",
        message=f"{len(suppressed)} further findings were not reported",
    )
    return sort_findings([limit_reached, *findings[:_MAX_REPORTED_FINDINGS]])


def validate_configuration_credentials(
    sync_configuration: SyncConfiguration, *, declarations: DeclarationSource
) -> None:
    """Prove that the declared sync configuration holds no credential value and no other declared defect.

    Each adapter is judged with its declaration from ``declarations``.
    """
    accumulated = _accumulate(sync_configuration, declarations=declarations)
    for item in accumulated:
        # The first *error* of the untruncated, execution-ordered accumulation: the defect
        # the raise-first code reported, so the message is the one it produced. Errors
        # prevent execution and warnings do not, so a warning is never raised on — a
        # warning-only sync configuration passes.
        if item.finding.severity == "error":
            raise CredentialConfigurationError(item.legacy_message)


class _WithSourceDeclaration:
    """The declarations of a caller, with one declaration in place of the one of the source adapter."""

    def __init__(self, source_name: str, declaration: AdapterDeclaration | None, others: DeclarationSource) -> None:
        self._source_name = source_name
        self._declaration = declaration
        self._others = others

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the given declaration for the source adapter, and the caller's one for any other name."""
        return self._declaration if name == self._source_name else self._others.get(name)


@dataclass(frozen=True, slots=True)
class AdapterValidation:
    """What the validation of one sync configuration with one adapter declaration found.

    ``findings`` holds every finding, in the stable cross-interface order: the findings of
    :func:`collect_findings` and one for each stored credential that cannot serve its block.
    ``stored_credentials`` holds the second group with the details that a refusal names.
    """

    findings: tuple[ValidationFinding, ...]
    stored_credentials: tuple[StoredCredentialFinding, ...] = ()

    @property
    def errors(self) -> tuple[ValidationFinding, ...]:
        """Return the findings with the severity ``error``."""
        return tuple(finding for finding in self.findings if finding.severity == "error")

    @property
    def valid(self) -> bool:
        """Return whether the sync configuration has no error finding: a run may use it with this adapter."""
        return not self.errors


def validate_for_adapter(
    sync_configuration: SyncConfiguration,
    declaration: AdapterDeclaration | None,
    *,
    declarations: DeclarationSource,
    stored_fields: Callable[[str], Collection[str] | None],
    secrets: Sequence[str] = (),
) -> AdapterValidation:
    """Validate a sync configuration with the declaration of one adapter version (spec 031, research R12).

    This function defines what "validated" means for a configuration version and an adapter
    version. The registration of a configuration version, an install, the check
    for a schedule and the run all call it, so that a recorded validation means the same thing everywhere:

    - the findings of :func:`collect_findings`, with ``declaration`` as the declaration of the
      source adapter;
    - the stored-credential check: each block whose named stored credential does not exist, or
      does not hold a field that the adapter and its ``auth_method`` need.

    It does not read the destination schema, and it reads no store and no network.

    ``declaration`` is the declaration of the adapter that the source names: the one of the
    active version, or of the version that an install makes active. ``None`` gives the finding
    ``missing-adapter``. ``declarations`` gives the declaration of the destination adapter: the one
    of the Sync package, or for an installed destination adapter the one of its active version,
    which the caller adds (spec 036, FR-010). ``stored_fields`` answers the field names that a stored credential holds, or
    ``None`` when no credential has the name; a caller that records the result passes a function
    that reads inside its own transaction, with the credentials locked. ``secrets`` are redacted
    from the declared keys that a finding names.
    """
    source = _WithSourceDeclaration(sync_configuration.configuration.source.name, declaration, declarations)
    stored = stored_credential_findings(sync_configuration, stored_fields, declarations=source)
    declared = collect_findings(sync_configuration, secrets, declarations=source)
    return AdapterValidation(
        findings=sort_findings((*declared, *(item.finding for item in stored))),
        stored_credentials=stored,
    )
