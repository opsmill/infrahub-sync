# pylint: disable=too-many-lines  # the service operations, their refusal vocabulary and the redaction of their output
"""The shared ``configs`` application service.

This module owns validation invocation, finding ordering, store access, and record projection.
Internal callers receive typed records; the HTTP service projects them into neutral wire models.
Neither boundary constructs a finding, sorts one, or decides what a failure means.

**One error vocabulary, mapped twice.** Everything this module refuses raises a
:class:`ConfigsError` carrying a ``family``. The CLI renders it through
``print_error_and_abort`` and the HTTP service translates it into its public error envelope.
Both read the same ``family`` from the same exception.

**Total by construction, not by enumeration.** Every public operation carries
:func:`_service_boundary`, so no exception leaves this module outside that vocabulary. The
arms inside an operation still decide the family and the message wherever they know what was
being read; the boundary is only what makes the claim hold for what they did not name.

**Scope.** This remains the internal configuration application service. Public Python callers use
the Sync HTTP client rather than importing this module.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, replace
from functools import wraps
from typing import TYPE_CHECKING, Any, ClassVar, ParamSpec, TypeVar

import yaml
from pydantic_core import PydanticCustomError

from infrahub_sync.configuration import (
    CredentialConfigurationError,
    RemovedCredentialFormatError,
    SyncConfiguration,
    SyncConfigurationParseError,
    ValidationFinding,
    collect_findings,
    parse_stored_sync_configuration,
    parse_sync_configuration,
    sort_findings,
    validate_configuration_credentials,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, DeclarationSource
from infrahub_sync.configuration.credential_admission import (
    StoredCredentialCheckError,
    StoredCredentialFinding,
)
from infrahub_sync.configuration.models import (
    _MAX_FINDING_TEXT_LENGTH,
    _POINTER_CHARACTER_ESCAPES,
    _require_json_native,
    safe_pointer_component,
)
from infrahub_sync.configuration.removed_credential_format import (
    CREDENTIAL_FORMAT_REMOVED_MESSAGE,
    CREDENTIAL_FORMAT_REMOVED_REASON,
)
from infrahub_sync.configuration.schema_validation import (
    DestinationSchemaOptions,
    DestinationSchemaValidation,
    collect_destination_schema_findings,
)
from infrahub_sync.configuration.storage import UNSUPPORTED_STORE_MESSAGE, UNSUPPORTED_STORE_REASON
from infrahub_sync.configuration.validation import (
    _CODE_UNSUPPORTED_SYNC_STORE,
    AdapterValidation,
    _location_digest,
    validate_for_adapter,
)
from infrahub_sync.execution import REDACTED, json_string_forms, redact, redaction_order
from infrahub_sync.product_store.adapter_versions import ConfigurationAdapterChangedError
from infrahub_sync.product_store.models import DEFAULT_LIMIT, MAX_REGISTRY_VERSION
from infrahub_sync.product_store.store import (
    ConfigurationNameInUseError,
    ConfigurationNotFoundError,
    ConfigurationVersionAllocationError,
    DuplicateConfigurationError,
    ProductProjection,
    ProductStoreProviderError,
    ReceiptClaimLostError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime

    from infrahub_sync.product_store.models import (
        AuditEvent,
        ConfigurationPage,
        ConfigurationSummary,
        ConfigurationVersion,
        ConfigurationVersionPage,
        ReceiptAnswer,
    )


class ConfigsError(Exception):
    """Base of the one error vocabulary both ``configs`` interfaces map.

    ``family`` is the declared vocabulary. It is what an interface maps, so a new failure
    mode joins an existing family or adds one here — never at a boundary.
    """

    family: ClassVar[str] = "configs"
    # Declared on the base so a boundary reads findings off any refusal without naming a
    # narrow type. A validation refusal carries them, and a request refusal for a sync configuration that the
    # parser refused (`ConfigsRequestError` with `INVALID_CONFIGURATION_REASON`).
    findings: tuple[ValidationFinding, ...] = ()


class ConfigsRequestError(ConfigsError):
    """The caller's own input is unusable: a bad store location or unparseable content.

    ``reason`` is set only on a refusal whose cause a boundary may name: `INVALID_CONFIGURATION_REASON`
    for a sync configuration that the parser refused, with one ``findings`` entry for each place it names.
    Every other refusal keeps ``None`` and no findings, and a boundary names nothing of it.
    """

    family: ClassVar[str] = "request"

    def __init__(
        self, message: str, *, reason: str | None = None, findings: tuple[ValidationFinding, ...] = ()
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.findings = findings


# The refusal of a sync configuration that the parser refused (`ConfigsRequestError.reason`); the same code as
# the refusal of a sync configuration document that is not a mapping.
INVALID_CONFIGURATION_REASON = "invalid_configuration"
# The finding code of each place where a sync configuration does not parse.
_CODE_INVALID_CONFIGURATION = "invalid-configuration"


class ConfigsValidationError(ConfigsError):
    """A declared sync configuration was refused by validation and therefore was not persisted."""

    family: ClassVar[str] = "validation"

    def __init__(
        self,
        message: str,
        *,
        findings: tuple[ValidationFinding, ...] = (),
        reason: str | None = None,
        stored_credentials: tuple[StoredCredentialFinding, ...] = (),
    ) -> None:
        """Keep the structured refusal independent of its display message.

        ``stored_credentials`` holds each block whose named stored credential cannot serve it,
        in the order source, destination. It is empty for every other refusal.
        """
        super().__init__(message)
        self.findings = findings
        self.reason = reason
        self.stored_credentials = stored_credentials


class ConfigsNotFoundError(ConfigsError):
    """The requested configuration or version is not in the registry.

    ``reason`` is the machine-readable half of the refusal: a stable value naming *which*
    absence this is, so service-boundary can map a missing configuration and a missing
    version of an existing configuration to two different status codes without parsing the
    message. The store's own version lookup blends the two cases into one reason, so the
    distinction is made here, where the two-step read (configuration first, then version)
    knows which step failed. It defaults to the family itself for refusals that predate the
    distinction and have exactly one absence to name.
    """

    family: ClassVar[str] = "not-found"

    def __init__(self, message: str, *, reason: str = "not-found") -> None:
        super().__init__(message)
        self.reason = reason


class ConfigsNameInUseError(ConfigsError):
    """Another configuration already has the name of the sync configuration, so nothing was stored.

    ``config_id`` and ``name`` identify that configuration, so the caller can add the sync configuration
    as a new version of it instead.
    """

    family: ClassVar[str] = "name-in-use"

    def __init__(self, message: str, *, config_id: str, name: str) -> None:
        super().__init__(message)
        self.config_id = config_id
        self.name = name


CONFIG_ADAPTER_CHANGED = "config-adapter-changed"


class ConfigsAdapterVersionError(ConfigsError):
    """A request was refused for the adapter version of its configuration, so nothing was stored.

    ``code`` is ``config-adapter-changed`` (spec 031, contracts/http-api.md): an install or a start
    changed the active version of the adapter between the validation and the registration. The
    caller sends the request again.

    The message names no value of a setting.
    """

    family: ClassVar[str] = "adapter-version"

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


def _adapter_version_refusal(_error: ConfigurationAdapterChangedError) -> ConfigsAdapterVersionError:
    """Turn a refusal of the adapter registry into the error that both interfaces map."""
    return ConfigsAdapterVersionError(
        "the active version of the adapter is not the one that the sync configuration was validated with: an install or a "
        "start changed it meanwhile; send the request again",
        code=CONFIG_ADAPTER_CHANGED,
    )


_ADAPTER_VERSION_REFUSALS = (ConfigurationAdapterChangedError,)


class ConfigsClaimLostError(ConfigsError):
    """A newer attempt with the same idempotency key claimed the receipt, so nothing was stored (spec 037).

    The write of the registration checks the claim of the receipt in its transaction. The HTTP
    service answers ``409 idempotency-in-progress``.
    """

    family: ClassVar[str] = "claim-lost"


class ConfigsStorageError(ConfigsError):
    """The durable store refused the operation for a reason the caller cannot fix by input."""

    family: ClassVar[str] = "storage"


class ConfigsInternalError(ConfigsError):
    """The service failed for a reason it cannot classify: the boundary's documented default.

    Neither the caller's input nor the store — a defect in this service, or a dependency
    raising something no arm here has met. It exists so the vocabulary can be total without
    any refusal having to guess a family it does not know, and so an operator reading
    ``internal`` looks for a bug to report rather than at their own file or their own disk.
    """

    family: ClassVar[str] = "internal"


_P = ParamSpec("_P")
_R = TypeVar("_R")

# The inventory of guarded operations, written by the boundary itself as the module is
# imported. Coverage is therefore not a list anyone maintains by hand: the service's own tests
# compare this against the module's public functions, so an operation added without the
# boundary fails them.
_GUARDED_OPERATIONS: set[str] = set()


def _service_boundary(operation: Callable[_P, _R]) -> Callable[_P, _R]:
    """Make one public service operation total over the declared vocabulary.

    The arms inside an operation stay, and stay authoritative: they know what they were
    reading, so they give the precise family and the message an operator can act on. This is
    what makes the vocabulary *total* — it catches what no arm named, so nothing leaves as a
    raw traceback outside the one vocabulary both interfaces map. Enumerating exception types
    at each call site does not: every site left unenumerated is another escape.

    Classification is by ``except`` clause only, which matches the exception's actual type
    without touching the instance. ``isinstance`` is itself inspection — it consults the
    instance's ``__class__``, a read a hostile property executes on — and an exception no
    arm named can have been constructed by a hostile caller argument (a declared sync configuration
    value whose ``__str__`` raises it), so a runtime classification table lets a hostile
    value escape this module as a raw untyped error. Nothing reaches
    the text from the exception either: one fixed message per operation.

    The boundary infers only two families from an exception no arm named, and nothing
    else. A filesystem or SQLite error can only have come from the store, and this module
    parses no YAML but a caller's, so a parse error can only be about caller content. A
    decode or a recursion error is deliberately *not* inferred: either can come from a
    defect in this module as easily as from a caller's file, and guessing ``request`` for
    an unattributable failure blames the operator's input for something they cannot fix.
    An arm that knows what it was reading names those; whatever is left is unclassified
    and says so.

    Three rules it keeps:

    * A :class:`ConfigsError` already raised propagates untouched and is never re-wrapped, so
      an arm's family and message always win over this mapping.
    * ``BaseException`` is not caught. ``SystemExit`` and ``KeyboardInterrupt`` still
      propagate, which is the decision the run boundary in ``execution.py`` already made.
    * Coverage is not a list kept in step by hand: what this records in
      :data:`_GUARDED_OPERATIONS` is what the service's own tests enumerate, so a public
      operation added without the boundary fails them.
    """
    # A ``Callable`` carries no ``__name__`` in the type system. Everything this decorates is a
    # plain module-level function, so the fallback never fires.
    name = getattr(operation, "__name__", "operation")
    _GUARDED_OPERATIONS.add(name)
    refusal = f"configs {name} failed"

    @wraps(operation)
    def guarded(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            return operation(*args, **kwargs)
        except ConfigsError:
            raise
        except (OSError, sqlite3.Error, ProductStoreProviderError):
            raise ConfigsStorageError(refusal) from None
        except yaml.YAMLError:
            raise ConfigsRequestError(refusal) from None
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # The totality rule: re-raised typed, nothing read.
            raise ConfigsInternalError(refusal) from None

    return guarded


# Every escape ``_escape_pointer_character`` can write, read backwards. "~0" and "~1" are the
# only two the pointer grammar cares about, but inverting only those leaves a declared key
# holding any of the others unmatched against a collected value, and so unredacted. ":" is the
# one that decides this: ``_add_url_userinfo`` collects a credential as "user:password", which
# makes the most common collected-secret shape the one an escape-blind match cannot find.
_POINTER_ESCAPE_DECODINGS = {escaped: character for character, escaped in _POINTER_CHARACTER_ESCAPES.items()}
# Longest first. Defensive, not load-bearing against the table as it stands: the only entries
# longer than two characters are "\\u003a" and "\\u003b", and the two characters they open with
# are "\\u", which is not itself an entry — so no shorter entry can be matched inside a longer
# one and today the scan decodes the same text in either order. What the order rules out is a
# future entry that *is* a prefix of a longer one, which would otherwise be consumed first and
# leave the rest of the longer escape as literal text. Nothing can observe this ordering until
# such an entry exists, so nothing tests it.
_POINTER_ESCAPE_LENGTHS = sorted({len(escaped) for escaped in _POINTER_ESCAPE_DECODINGS}, reverse=True)
# The table names two codepoints explicitly; every other unprintable one is written in the same
# form with its own hexadecimal value, and parsing it is what tells an escaped backslash apart
# from the backslash that opens an escape.
_GENERIC_POINTER_ESCAPE = re.compile(r"\\u(?P<short>[0-9a-f]{4})|\\U(?P<long>[0-9a-f]{8})")
_MAX_CODEPOINT = 0x10FFFF


def _decode_pointer_component(component: str) -> str:
    """Return the declared key one escaped pointer component stands for.

    Every escape, not only the two separators. A left-to-right scan, not a sequence of
    replacements: the escapes overlap, and one leading backslash opens three different
    readings — an escaped backslash, an escaped colon, and an unprintable character written in
    hexadecimal. Only consuming a whole escape before looking at what follows it tells them
    apart, and only then is the result the declared key a collected value can be matched
    against.

    An escape the scan does not recognise is passed through one character at a time, which is
    what a location the core did not build can contain.
    """
    decoded: list[str] = []
    index = 0
    while index < len(component):
        escaped = next(
            (
                component[index : index + length]
                for length in _POINTER_ESCAPE_LENGTHS
                if component[index : index + length] in _POINTER_ESCAPE_DECODINGS
            ),
            None,
        )
        if escaped is not None:
            decoded.append(_POINTER_ESCAPE_DECODINGS[escaped])
            index += len(escaped)
            continue
        generic = _GENERIC_POINTER_ESCAPE.match(component, index)
        codepoint = _MAX_CODEPOINT + 1 if generic is None else int(generic["short"] or generic["long"], 16)
        if generic is not None and codepoint <= _MAX_CODEPOINT:
            decoded.append(chr(codepoint))
            index = generic.end()
            continue
        decoded.append(component[index])
        index += 1
    return "".join(decoded)


def _encode_pointer_component(key: str) -> str:
    """Return the escaped pointer component one declared key is written as.

    The one escaping function the core itself uses, so the pointer this rebuilds is written the
    way the pointer it took apart was, and ``_decode_pointer_component`` inverts it exactly.
    """
    return safe_pointer_component(key)


def redact_pointer(location: str, secrets: Sequence[str]) -> str:
    """Redact the declared keys a finding pointer quotes, tagged so it stays distinguishable.

    A pointer is built from declared keys, so it can carry a collected value. The value is
    matched against each *decoded* key — decoded through the whole escape table, because
    ``_add_url_userinfo`` collects a credential as "user:password" and a pointer writes that
    colon as "\u003a", so an escape-blind match misses the most common collected shape there
    is. The result is escaped again on the way back, so no replacement can orphan a "~0"/"~1"
    escape or introduce a separator: the escapes in the returned pointer are written after
    redaction, not edited by it. That is also why a value
    carrying "/" or "~" is caught — it is invisible in a component's escaped text — and why a
    value that only appears across the "/" between two components is not: that "/" is
    structure, not declared content.

    Redaction is lossy, so it obeys the rule truncation already obeys in ``validation.py``: two
    distinct pointers may not collapse into one. A redacted pointer therefore ends with the
    redaction marker and the same short digest a truncated pointer carries — one mechanism, not
    a second one to keep in step. Nothing is appended when no key was replaced.

    **The digest is taken over the whole unredacted pointer, not over the component that was
    replaced.** In the case this exists for, the replaced component *is* a current credential
    value, so digesting the component alone would publish an unsalted hash of a secret: the same
    tag wherever that value appears, in any report, joinable against a precomputed table of
    candidate values. Digesting the pointer binds the value to the declared path it was found
    at, so the tag is not a portable fingerprint. It is still a confirmation oracle for someone
    who guesses the value and can see the surrounding path, which is accepted here: a tag over
    the pointer's *position* rather than its content is identical for the two findings this
    exists to separate and would leave them indistinguishable. Both interfaces redact through
    this function, so the tag cannot differ between them.

    The round-trip does not preserve ``validation.py``'s truncation marker: a redacted pointer
    shows a literal "…" where an unredacted one shows the six-character marker, so there that
    character is a hint that truncation happened rather than proof of it. Nothing collides: the
    tag appended here carries its own digest.
    """
    components: list[str] = []
    replaced = False
    for component in location.split("/"):
        key = _decode_pointer_component(component)
        cleaned = redact(key, secrets)
        replaced = replaced or cleaned != key
        components.append(_encode_pointer_component(cleaned))
    if not replaced:
        return location
    redacted = "/".join(components)
    tag = REDACTED + _location_digest(location)
    room = _MAX_FINDING_TEXT_LENGTH - len(tag)
    if len(redacted) > room:
        # The replacement can be longer than what it replaced, so the field's own bound is
        # re-applied. This cut is the one place a "~" can still be separated from the character
        # that completes it, so a trailing "~" is dropped; the tag survives the cut because it
        # is appended after it.
        redacted = redacted[:room].rstrip("~")
    return redacted + tag


# The forms a declared key reaches a finding *message* in. A message is not a pointer: it is
# free text that already carries "/" as structure and quotation as prose, so it cannot be
# decoded and re-encoded the way ``redact_pointer`` takes a pointer apart. The secret is
# encoded instead, which is exact — and one derivation covers both producers, because both
# start from ``safe_pointer_component``:
#
# * ``_bounded_location`` embeds an escaped pointer directly, so a key appears exactly as
#   ``safe_pointer_component`` writes it: one backslash before "u003a".
# * ``_render_setting_name_list`` escapes and then hands the result to ``json.dumps``, so the
#   same key appears with every backslash doubled and every non-ASCII character re-escaped.
#
# The second form is therefore ``json.dumps`` of the first, not a second rule to keep in step
# with it: whatever the escaping table becomes, both forms follow it.
#
# A third *renderer* — not a third spelling of the same table — does exist, and it is Python's
# own ``repr``. Several producers write caller-declared text through "!r": an adapter name, a
# store type, a credential reference name, a config_id, a path. For a printable character
# ``repr`` agrees with a form already covered, but for a non-printable one it does not: the
# pointer table writes the six characters "\u0001" and ``repr`` writes "\x01", so an
# escaped-form match never finds it. The third form is therefore ``repr`` applied to the
# secret, derived the same way the JSON form is — by running the real renderer, not by
# restating what it emits.
#
# The raw value's own JSON string forms, both ``ensure_ascii`` variants, are added through
# ``json_string_forms``: the derivation a public artifact is redacted by, shared so the two
# cannot drift.
#
# What this returns is therefore a fixed set of *known* renderings of a collected value, and
# not every rendering of it. Nobody has shown the producer set is closed, and one producer
# outside it is already known: ``_render_context_pointer`` in ``configuration/models.py``
# escapes a parse diagnostic's pointer another way, and a value holding ":" together with a
# '"' or a non-ASCII character reaches a parse refusal in a form none of these match. Enumerating renderings is
# the wrong mechanism at that point and escaping belongs at a single chokepoint instead, which
# is a change this function does not make.
def _message_secret_forms(secrets: Sequence[str]) -> tuple[str, ...]:
    """Return every collected value together with the encodings a message writes it as."""
    # The raw value and its JSON string forms come from the derivation public artifacts use
    # too, so a message and an artifact cannot disagree about how a value is written in JSON.
    forms: set[str] = set(json_string_forms(secrets))
    for secret in secrets:
        escaped = _encode_pointer_component(secret)
        # Quotes stripped in both derived forms: what is wanted is the content between the
        # renderer's own quotes, which is what a message embeds. ``repr`` chooses its quote
        # character from the content — a value holding "'" is written in double quotes — so the
        # pair is stripped by position rather than by naming one of them.
        forms.update(
            (
                escaped,
                json.dumps(escaped, ensure_ascii=True)[1:-1],
                repr(secret)[1:-1],
            )
        )
    # Longest first, so an encoded form is replaced before any shorter form contained inside it.
    return redaction_order(forms)


def redact_message(text: str, secrets: Sequence[str]) -> str:
    """Remove the known renderings of every collected value from one piece of free text.

    **The one entry point for free text, so a surface that renders it cannot redact it a
    weaker way.** The surfaces that show an operator or a caller text the core built from
    declared content go through here: a finding's message, the refusal the command line logs,
    and the ``message`` of the public boundary error. The expansion is what makes it
    escape-aware, and applying it here rather than at each surface is what stops one surface
    from drifting behind :func:`redact_finding`.

    **It matches renderings; it does not escape at the point of writing, and the difference is
    where its two known limits come from.** What is verified is that the renderings
    :func:`_message_secret_forms` derives are removed at all seven enumerated exits, on the
    in-bound and the out-bound pass. What is not claimed is that those are every
    rendering:

    * A parse diagnostic's pointer is escaped by ``_render_context_pointer``, which is an
      escaping this does not derive. A collected value holding ":" together with a '"' or a
      non-ASCII character survives in a parse refusal.
    * ``_bounded_component`` cuts a declared key at 64 characters *before* escaping it, so a
      longer key reaches a message as a prefix of itself. Whole-value matching cannot find a
      prefix, and no matching rule can — this one is not closable here.
    """
    return redact(text, _message_secret_forms(secrets))


# The one never-redacted rule, held here and read by every boundary rather than restated at
# any of them. Each field named here carries a closed vocabulary the core chose rather than
# anything a caller supplied: a finding's ``code`` and ``severity``, and the ``family``,
# ``operation`` and ``outcome`` of a refusal. Redacting one rewrites a stable machine
# identifier into an environment-dependent one, and can produce a value the field's own
# pattern refuses — which turns a returned refusal into a raised validation error at one
# boundary and a corrupted code at the other.
#
# The rule covers a refusal's own fields as well as a finding's. In an environment holding a
# collected value equal to "storage", redacting them makes an error's ``family`` attribute say
# "storage" while the dump of the same error says "***", and makes the command line label the
# refusal "***" — the token both interfaces render for one error meaning, gone
# environment-dependent.
#
# Only a message and a pointer quote declared content. Whatever is not named here is redacted,
# so a field added later is redacted by default rather than exposed by it.
UNREDACTED_VOCABULARY_FIELDS = frozenset({"code", "severity", "family", "operation", "outcome"})


def is_closed_vocabulary_field(field: str) -> bool:
    """Return whether a public field's value is a vocabulary the core chose, not caller data.

    The predicate rather than the set, so a boundary that cannot call
    :func:`redact_public_field` — because it matches its caller-derived text a different way —
    still reads the exemption from here instead of naming the exempt fields again.
    """
    return field in UNREDACTED_VOCABULARY_FIELDS


def redact_public_field(field: str, value: str, secrets: Sequence[str]) -> str:
    """Redact one public field by the rule its *name* selects, wherever the field arrives.

    **The whole rule, in one function, so a finding or a refusal cannot be redacted two ways.**
    A finding reaches a boundary either as the model or as a serialized mapping, and both
    shapes are the same four fields under the same rule; both call this, so the two shapes
    have nothing to disagree about. A refusal's own fields are the identical rule one level
    up: ``family``, ``operation`` and ``outcome`` are closed vocabularies, and ``message`` is
    caller-derived free text.

    **Both caller-derived fields are matched escape-aware, and they have to be by two different
    mechanisms.** A finding message quotes the same declared key its pointer does, escaped by
    the same function — so a plain match over the message lets the credential the pointer
    hardening exists for through on the same output line. The pointer is structure and is taken
    apart (:func:`redact_pointer`); the message is free text and cannot be, so the secret is
    encoded into the forms a message writes it as instead (:func:`redact_message`).

    A field this does not name is free text and is redacted as such, which is what makes
    :data:`UNREDACTED_VOCABULARY_FIELDS` the exception list rather than the rule.
    """
    if is_closed_vocabulary_field(field):
        return value
    if field == "location":
        return redact_pointer(value, secrets)
    return redact_message(value, secrets)


def redact_finding(finding: ValidationFinding, secrets: Sequence[str]) -> ValidationFinding:
    """Return one finding with no current credential value in its caller-derived text.

    Which field gets which rule is :func:`redact_public_field`'s decision, not this function's,
    so the serialized-mapping shape at a boundary applies the identical rule. The fields are
    read off the finding rather than named here, so a string field added to
    :class:`ValidationFinding` later is redacted by default rather than exposed by omission.
    """
    return finding.model_copy(
        update={
            field: redact_public_field(field, value, secrets)
            for field, value in finding.model_dump().items()
            if isinstance(value, str)
        }
    )


def describe(error: ConfigsError, secrets: Sequence[str]) -> str:
    """Return the one operator-facing refusal text both interfaces render, already redacted.

    The family leads, so the vocabulary declared in this module is the vocabulary an operator
    sees at a command line and a caller reads off the public API error.

    **Redacted here, per field, rather than by the caller over the rendered line.** The line is
    a closed vocabulary followed by caller-derived free text, and a match over the whole line
    cannot tell them apart: an environment holding a collected value equal to "not-found"
    turns the label of every not-found refusal into "***". Each half therefore goes through
    :func:`redact_public_field` under its own name, which is the same rule the public error
    dump applies to the same two values.
    """
    family = redact_public_field("family", type(error).family, secrets)
    return f"{family}: {redact_public_field('message', str(error), secrets)}"


@dataclass(frozen=True, slots=True)
class RegisteredConfiguration:
    """A newly registered configuration together with its first version."""

    configuration: ConfigurationSummary
    version: ConfigurationVersion


@dataclass(frozen=True, slots=True)
class RegisteredVersion:
    """One configuration version, and whether this call is what created it."""

    version: ConfigurationVersion
    created: bool


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Every declared defect in one registered version, already in contract order.

    ``destination_schema_fingerprint`` is the consumed-semantics identity of the
    destination schema snapshot the schema checks judged — ``None`` whenever no snapshot
    was read: the default path, a non-declaring destination, or a failed read. It is what
    makes "same sync configuration, same schema snapshot, same report" auditable rather than
    asserted.
    """

    config_id: str
    registry_version: int
    configuration_checksum: str
    findings: tuple[ValidationFinding, ...]
    destination_schema_fingerprint: str | None = None


# The two machine-readable absence values the read operations distinguish.
# ``CONFIGURATION_NOT_FOUND_REASON`` matches the store's own lookup reason for the same
# absence; the version value names the case the store cannot: the configuration exists and
# the requested version does not.
CONFIGURATION_NOT_FOUND_REASON = "configuration-not-found"
CONFIGURATION_VERSION_NOT_FOUND_REASON = "configuration-version-not-found"


def _require_configuration(projection: ProductProjection, config_id: str) -> ConfigurationSummary:
    """Return one registered configuration's summary, refusing absence by name.

    The first step of every scoped read: the store's version queries answer a missing
    configuration and a missing version identically (an empty tuple, or one blended
    not-found reason), so the configuration is resolved first and its absence gets its own
    machine-readable value. Deletion does not exist, so the two-step read cannot race.
    """
    summary = projection.lookup_configuration(config_id).value
    if summary is None:
        msg = f"configuration {config_id!r} is not registered"
        raise ConfigsNotFoundError(msg, reason=CONFIGURATION_NOT_FOUND_REASON)
    return summary


def _require_argument_type(value: object, *, name: str, expected: type) -> None:
    """Refuse a wrong-typed public argument as the caller's own input, before the store sees it.

    An identifier is passed to the registry as a query parameter, so a wrong-typed one reaches
    SQLite and comes back as ``sqlite3.ProgrammingError`` — which the boundary can only read as
    ``storage``, sending an operator to look at their disk for a defect in their own call. Type
    is all this checks: whether a well-typed identifier exists is the store's answer, and a
    missing one is already ``not-found``. The guard reads nothing from the value: it matches
    ``type(value)`` identity alone — not ``isinstance``, which consults the instance's
    ``__class__`` (a read a hostile property executes on) and would admit subclasses — and
    its refusal names nothing about the value either, not its class's ``__name__``, which a
    metaclass executes on. ``expected`` is this module's own trusted type object, so naming
    it is safe.
    """
    if type(value) is not expected:  # pylint: disable=unidiomatic-typecheck  # Exact type; isinstance reads the instance.
        msg = f"{name} must be {expected.__name__}"
        raise ConfigsRequestError(msg)


def _require_registry_version(value: object) -> None:
    """Refuse a registry_version outside the domain the registry can ever allocate.

    Exactly ``int`` — no subclass — and within ``1..=MAX_REGISTRY_VERSION``, as the
    caller's own input rather than the store's answer, so every integer is classified
    before SQLite sees it. ``bool`` is an ``int`` subclass, so an ``isinstance`` guard lets
    ``registry_version=True`` reach SQLite, compare equal to 1, and silently resolve version
    1; the registry allocates versions from 1, so ``0`` and ``-1`` are not versions that
    happen to be absent — reporting them ``not-found`` claims the store answered a question
    it can never be asked; and the store's INTEGER is signed 64-bit, so an integer above
    the range is equally unaskable, and surfaces as SQLite's own ``OverflowError``.
    """
    if type(value) is not int:  # pylint: disable=unidiomatic-typecheck  # bool must not pass.
        # Fixed message: reading the class's __name__ executes a hostile metaclass.
        msg = "registry_version must be int"
        raise ConfigsRequestError(msg)
    if not 1 <= value <= MAX_REGISTRY_VERSION:
        msg = f"registry_version must be in the registry's allocatable range 1..{MAX_REGISTRY_VERSION}, not {value}"
        raise ConfigsRequestError(msg)


def _require_json_native_configuration(sync_configuration: object) -> None:
    """Refuse anything but recursively exact JSON-native data, without invoking it.

    The closed acceptance property of the write boundary: exact ``dict``/``list``
    containers with exact ``str``/``int``/``float``/``bool``/``None`` leaves, judged by
    ``type(...)`` identity before any protocol operation runs on the untrusted value — no
    method call, no attribute read, no ``__class__`` consultation, no ``isinstance``
    against an ABC. A subclass of any of these can override every hook the service would
    otherwise invoke, so no subclass is in the domain. The refusal reads nothing either —
    not the class's ``__mro__`` or ``__name__``, both of which a metaclass executes on —
    so one fixed message covers every out-of-domain value, a prebuilt
    :class:`SyncConfiguration` instance included. The recursive walk is the model
    layer's own :func:`_require_json_native`, so the service's structural acceptance and
    the parse boundary agree by construction; its refusals are value-free (location and
    reason only), so nothing here echoes the object either.
    """
    if type(sync_configuration) is not dict:  # pylint: disable=unidiomatic-typecheck  # Exact dict only; no subclass.
        msg = "sync configuration must be a JSON-native dict of declared content"
        raise ConfigsRequestError(msg)
    try:
        _require_json_native(sync_configuration)
    except PydanticCustomError as exc:
        msg = f"sync configuration must be recursively JSON-native declared content: {exc}"
        raise ConfigsRequestError(msg) from None


def _parse(sync_configuration: Mapping[str, Any], *, stored: bool = False) -> SyncConfiguration:
    """Parse declared JSON-native content, requiring exactly that shape before anything else.

    Structural acceptance (:func:`_require_json_native_configuration`) runs first, so only a
    recursively exact JSON-native ``dict`` ever reaches ``parse_sync_configuration`` —
    what the store persists is exactly what the shared parser validated, and a hostile or
    merely non-native value is refused as the caller's own input without being invoked.

    ``stored`` is for the content of a registered version, read from the store: its ``store``
    block is not refused here, and an empty ``credentials`` block, which the build before the
    removal of that block wrote into every version, is ignored. New input is refused for both.
    """
    _require_json_native_configuration(sync_configuration)
    configuration = sync_configuration.get("configuration")
    if not stored and isinstance(configuration, dict) and configuration.get("store") is not None:
        raise ConfigsValidationError(
            UNSUPPORTED_STORE_MESSAGE,
            reason=UNSUPPORTED_STORE_REASON,
            findings=(
                ValidationFinding(
                    code=_CODE_UNSUPPORTED_SYNC_STORE,
                    severity="error",
                    location="/configuration/store",
                    message=UNSUPPORTED_STORE_MESSAGE,
                ),
            ),
        )
    try:
        if stored:
            return parse_stored_sync_configuration(dict(sync_configuration)).sync_configuration
        return parse_sync_configuration(dict(sync_configuration))
    except RemovedCredentialFormatError as exc:
        # The message of the parse error is fixed text; it names nothing of the sync configuration.
        raise ConfigsValidationError(
            str(exc),
            reason=CREDENTIAL_FORMAT_REMOVED_REASON,
            findings=(
                ValidationFinding(
                    code=CREDENTIAL_FORMAT_REMOVED_REASON,
                    severity="error",
                    location="",
                    message=CREDENTIAL_FORMAT_REMOVED_MESSAGE,
                ),
            ),
        ) from None
    except SyncConfigurationParseError as exc:
        raise ConfigsRequestError(
            str(exc), reason=INVALID_CONFIGURATION_REASON, findings=_parse_failure_findings(exc.failures)
        ) from None


def _parse_failure_findings(failures: Sequence[tuple[str, str]]) -> tuple[ValidationFinding, ...]:
    """One finding for each place the parser refused: its location and its value-free reason.

    A pair that does not fit a finding (a location that is not a JSON pointer, a text past the
    finding limits) is left out rather than failing the refusal.
    """
    findings: list[ValidationFinding] = []
    for location, reason in failures:
        try:
            findings.append(
                ValidationFinding(code=_CODE_INVALID_CONFIGURATION, severity="error", location=location, message=reason)
            )
        except ValueError:
            continue
    return tuple(findings)


def _validation_refusal(
    exc: CredentialConfigurationError,
    sync_configuration: SyncConfiguration,
    declarations: DeclarationSource,
    secrets: Sequence[str] = (),
) -> ConfigsValidationError:
    """Turn the store's single-message refusal into the full ordered finding set.

    The store raises on the first defect because registration must reject before it persists.
    Collecting here is what makes the same sync configuration report N findings rather than one.

    ``secrets`` reach the producer of the findings, because an interface returns them to the
    caller (spec 031, FR-025): a declared key that holds a secret is replaced whole before the
    length bounds cut it, which a redaction of the finished finding cannot do.
    """
    findings = collect_findings(sync_configuration, secrets, declarations=declarations)
    if isinstance(exc, StoredCredentialCheckError):
        # The declared content cannot show these: they come from the store, read inside the
        # registration's transaction. The reason is the code of the first one.
        stored = tuple(item.finding for item in exc.findings)
        return ConfigsValidationError(
            str(exc),
            findings=sort_findings((*findings, *stored)),
            reason=exc.findings[0].code,
            stored_credentials=exc.findings,
        )
    return ConfigsValidationError(str(exc), findings=findings)


@_service_boundary
def register(
    *,
    sync_configuration: Mapping[str, Any],
    projection: ProductProjection,
    actor: str | None = None,
    reason: str | None = None,
    registered_without_validation: bool = False,
    secrets: Sequence[str] = (),
    declarations: DeclarationSource = PACKAGED_DECLARATIONS,
    event_for: Callable[[ConfigurationVersion], AuditEvent] | None = None,
    answer: ReceiptAnswer[tuple[ConfigurationVersion, ConfigurationSummary]] | None = None,
) -> RegisteredConfiguration:
    """Register a brand-new declared configuration and return it with its first version.

    ``sync_configuration`` is declared JSON-native content; a prebuilt sync configuration instance is refused
    (:func:`_parse`). Validation happens inside the store, before anything is persisted, so
    an invalid sync configuration raises and is never registered. The findings surface is
    :func:`validate`. The caller supplies the durable-store :class:`ProductProjection`
    through ``projection``. ``actor`` and ``reason`` are recorded on the first version as
    who registered it and why, with every value in ``secrets`` redacted.
    ``registered_without_validation`` marks the first version as registered without
    validation; only the web interface's "Register without validation" sets it.

    The source is validated with the active version of its adapter, and the validation is
    recorded (spec 031, FR-022). A source whose adapter has no active version is refused with
    ``missing-adapter`` (FR-025). ``declarations`` gives the declaration of the destination
    adapter. Without it, the declarations stored in the Sync package are used.

    ``event_for`` and ``answer`` reach the store write: the accepted event and the answer of
    the request are stored in the transaction of the registration (spec 037). With ``answer``,
    the configuration returned is the one that the transaction read to build the answer, and
    nothing is read after the commit: a failed read would refuse a registration whose answer is
    already stored.

    Raises:
        ConfigsClaimLostError: ``answer`` is set and a newer attempt claimed its receipt.
    """
    parsed = _parse(sync_configuration)
    # Built once: the validation, the findings of a refusal and the transaction of the store
    # all read the same adapter version.
    source = projection.new_configuration_declarations(
        parsed.configuration.source.name,
        destination_name=parsed.configuration.destination.name,
        fallback=declarations,
    )
    answered: list[ConfigurationSummary] = []
    if answer is not None:
        body_for = answer.body_for

        def recorded_body(written: tuple[ConfigurationVersion, ConfigurationSummary]) -> Mapping[str, Any]:
            answered[:] = [written[1]]
            return body_for(written)

        answer = replace(answer, body_for=recorded_body)
    try:
        version = projection.create_configuration(
            parsed,
            registered_by=actor,
            registration_reason=reason,
            registered_without_validation=registered_without_validation,
            secrets=secrets,
            declarations=source,
            event_for=event_for,
            answer=answer,
        )
    except ReceiptClaimLostError as exc:
        raise ConfigsClaimLostError(str(exc)) from None
    except CredentialConfigurationError as exc:
        raise _validation_refusal(exc, parsed, source, secrets) from None
    except _ADAPTER_VERSION_REFUSALS as exc:
        raise _adapter_version_refusal(exc) from None
    except ConfigurationNameInUseError as exc:
        raise ConfigsNameInUseError(str(exc), config_id=exc.config_id, name=exc.name) from None
    except DuplicateConfigurationError as exc:
        raise ConfigsStorageError(str(exc)) from None
    # The transaction committed, so the configuration that built the stored answer is current.
    summary = answered[0] if answered else projection.lookup_configuration(version.config_id).value
    if summary is None:
        msg = f"configuration {version.config_id!r} was registered but cannot be read back"
        raise ConfigsStorageError(msg)
    return RegisteredConfiguration(configuration=summary, version=version)


@_service_boundary
def create_version(
    *,
    config_id: str,
    sync_configuration: Mapping[str, Any],
    projection: ProductProjection,
    actor: str | None = None,
    reason: str | None = None,
    registered_without_validation: bool = False,
    secrets: Sequence[str] = (),
    declarations: DeclarationSource = PACKAGED_DECLARATIONS,
    event_for: Callable[[tuple[ConfigurationVersion, bool]], AuditEvent] | None = None,
    answer: ReceiptAnswer[tuple[ConfigurationVersion, bool]] | None = None,
) -> RegisteredVersion:
    """Add one version to an existing configuration, or return the identical stored one.

    ``sync_configuration`` is declared JSON-native content; a prebuilt sync configuration instance is refused
    (:func:`_parse`). The caller supplies the durable-store :class:`ProductProjection`
    through ``projection``. ``actor`` and ``reason`` are recorded on a created version, with
    every value in ``secrets`` redacted, and ``registered_without_validation`` marks it; an
    identical stored version keeps its own values.

    The source is validated with the active version of the adapter that it names, which may be
    another adapter than the one of an earlier version (spec 031, FR-022). ``declarations`` gives the declaration of the destination
    adapter. Without it, the declarations stored in the Sync package are used.

    ``event_for`` and ``answer`` reach the store write: the accepted event and the answer of
    the request are stored in the transaction that adds or finds the version (spec 037).

    Raises:
        ConfigsAdapterVersionError: one of the refusals that the class names.
        ConfigsClaimLostError: ``answer`` is set and a newer attempt claimed its receipt.
    """
    _require_argument_type(config_id, name="config_id", expected=str)
    parsed = _parse(sync_configuration)
    if projection.lookup_configuration(config_id).value is None:
        msg = f"Cannot add a version to unavailable configuration ID {config_id!r}"
        raise ConfigsNotFoundError(msg)
    try:
        # Built once: the validation, the findings of a refusal and the transaction of the store
        # all read the same adapter version.
        source = projection.configuration_declarations(
            parsed.configuration.source.name,
            destination_name=parsed.configuration.destination.name,
            fallback=declarations,
        )
        version, created = projection.add_configuration_version(
            config_id,
            parsed,
            registered_by=actor,
            registration_reason=reason,
            registered_without_validation=registered_without_validation,
            secrets=secrets,
            declarations=source,
            event_for=event_for,
            answer=answer,
        )
    except ReceiptClaimLostError as exc:
        raise ConfigsClaimLostError(str(exc)) from None
    except CredentialConfigurationError as exc:
        raise _validation_refusal(exc, parsed, source, secrets) from None
    except _ADAPTER_VERSION_REFUSALS as exc:
        raise _adapter_version_refusal(exc) from None
    except ConfigurationNotFoundError as exc:
        raise ConfigsNotFoundError(str(exc)) from None
    except ConfigurationNameInUseError as exc:
        raise ConfigsNameInUseError(str(exc), config_id=exc.config_id, name=exc.name) from None
    except ConfigurationVersionAllocationError as exc:
        raise ConfigsStorageError(str(exc)) from None
    return RegisteredVersion(version=version, created=created)


@_service_boundary
def list_configs(
    *,
    projection: ProductProjection,
    name: str | None = None,
    after: tuple[datetime, str] | None = None,
    limit: int = DEFAULT_LIMIT,
) -> ConfigurationPage:
    """Return one page of registered configurations, newest first with an ID tiebreak.

    The order is the store's own ``ORDER BY created_at DESC, config_id DESC`` — deterministic
    and total, never a re-sort in this layer. ``after`` is the ``(created_at, config_id)``
    of the previous page's last item, and ``name`` keeps only configurations whose current
    name is exactly ``name``. An empty page is a real answer here, unlike the scoped reads:
    there is no identifier whose absence could make it a not-found. The caller supplies the
    durable-store :class:`ProductProjection` through ``projection``.
    """
    return projection.list_configuration_page(name=name, after=after, limit=limit)


@_service_boundary
def get_config(
    *,
    config_id: str,
    projection: ProductProjection,
) -> ConfigurationSummary:
    """Return one registered configuration's summary, refusing absence rather than guessing.

    The caller supplies the durable-store :class:`ProductProjection` through ``projection``.
    """
    _require_argument_type(config_id, name="config_id", expected=str)
    return _require_configuration(projection, config_id)


@_service_boundary
def list_versions(
    *,
    config_id: str,
    projection: ProductProjection,
    after: int | None = None,
    limit: int = DEFAULT_LIMIT,
) -> ConfigurationVersionPage:
    """Return one page of a configuration's version summaries, newest version first.

    Each summary carries the version's latest run and latest applied run, and no sync configuration.
    A missing configuration refuses — never a silent empty page, which would be
    indistinguishable from a real answer about a registered configuration. The order is the
    store's own ``ORDER BY registry_version DESC``, not a re-sort in this layer; ``after`` is
    the previous page's last ``registry_version``. The caller supplies the durable-store
    :class:`ProductProjection` through ``projection``.
    """
    _require_argument_type(config_id, name="config_id", expected=str)
    _require_configuration(projection, config_id)
    return projection.list_configuration_version_page(config_id, after=after, limit=limit)


@_service_boundary
def get_version(
    *,
    config_id: str,
    registry_version: int,
    projection: ProductProjection,
) -> ConfigurationVersion:
    """Return one immutable registered version exactly as it was persisted.

    Two lookups, so the two absences stay distinct: the configuration first — its absence
    refuses with :data:`CONFIGURATION_NOT_FOUND_REASON` — then the version, whose absence
    on an existing configuration refuses with
    :data:`CONFIGURATION_VERSION_NOT_FOUND_REASON`. Deletion does not exist, so the two steps
    cannot race. The store's blended single-lookup reason is untouched; ``validate`` keeps
    it. The caller supplies the durable-store :class:`ProductProjection` through
    ``projection``.
    """
    _require_argument_type(config_id, name="config_id", expected=str)
    _require_registry_version(registry_version)
    _require_configuration(projection, config_id)
    stored = projection.lookup_configuration_version(config_id, registry_version).value
    if stored is None:
        msg = f"configuration {config_id!r} has no registered version {registry_version}"
        raise ConfigsNotFoundError(msg, reason=CONFIGURATION_VERSION_NOT_FOUND_REASON)
    return stored


def _validated(
    sync_configuration: SyncConfiguration,
    projection: ProductProjection,
    declarations: DeclarationSource,
    secrets: Sequence[str] = (),
) -> AdapterValidation:
    """Validate a sync configuration with ``declarations`` and the stored credentials as the store holds them now.

    The result is the one of ``validate_for_adapter``, which defines "validated" for a
    configuration version and an adapter version (spec 031, research R12).
    """

    def stored_fields(name: str) -> tuple[str, ...] | None:
        credential = projection.lookup_stored_credential(name)
        return None if credential is None else tuple(credential.fields)

    return validate_for_adapter(
        sync_configuration,
        declarations.get(sync_configuration.configuration.source.name),
        declarations=declarations,
        stored_fields=stored_fields,
        secrets=secrets,
    )


# The three `destination_read` values that are not a read failure reason.
DESTINATION_READ_NOT_REQUESTED = "not_requested"
DESTINATION_READ_OK = "read"
# A branch was given, but nothing was read. Either the destination adapter is unknown or
# declares no schema read, and a finding names the reason; or it declares the schema read and
# this process holds no schema read for it, and `not_read_reason` is `worker` (spec 036, FR-022).
DESTINATION_READ_NOT_READ = "not_read"


def _destination_read(schema_validation: DestinationSchemaValidation) -> str:
    """Name what happened to the destination read of one check against a branch."""
    if schema_validation.read_failure_reason is not None:
        return schema_validation.read_failure_reason
    return DESTINATION_READ_OK if schema_validation.schema_read else DESTINATION_READ_NOT_READ


@dataclass(frozen=True, slots=True)
class _ConfigurationChecks:
    """The result of every validation check on one parsed sync configuration.

    ``destination_read`` is ``"not_requested"`` when the caller asked for no destination
    checks, ``"read"`` when the destination schema of the branch was read, ``"not_read"``
    when the destination adapter is unknown or declares no schema read, or the ``reason`` of the
    ``DestinationSchemaReadError`` a failed read raised (``timeout``, ``unreachable``,
    ``unauthorized``, ``forbidden``, ``nobranch``, ``rejected``, ``unconfigured``,
    ``credentials``).
    """

    findings: tuple[ValidationFinding, ...]
    schema_fingerprint: str | None
    destination_read: str


def _check_parsed_configuration(
    parsed: SyncConfiguration,
    *,
    destination_schema: DestinationSchemaOptions | None,
    secrets: Sequence[str],
    projection: ProductProjection,
    declarations: DeclarationSource,
) -> _ConfigurationChecks:
    """Run every validation check on one parsed sync configuration, registered or not.

    Registered-version validation and the check of an unregistered sync configuration both call this
    function, so the two report the same findings in the same order for the same sync configuration.
    Every call reports each block whose named stored credential does not exist now, or lacks a
    field the block needs (spec 027, FR-008).
    """
    findings = _validated(parsed, projection, declarations, secrets).findings
    if destination_schema is None:
        return _ConfigurationChecks(
            findings=findings, schema_fingerprint=None, destination_read=DESTINATION_READ_NOT_REQUESTED
        )
    schema_validation = collect_destination_schema_findings(parsed, destination_schema, declarations=declarations)
    return _ConfigurationChecks(
        findings=sort_findings((*findings, *schema_validation.findings)),
        schema_fingerprint=schema_validation.schema_fingerprint,
        destination_read=_destination_read(schema_validation),
    )


@_service_boundary
def validate(
    *,
    config_id: str,
    registry_version: int,
    projection: ProductProjection,
    destination_schema: DestinationSchemaOptions | None = None,
    secrets: Sequence[str] = (),
    declarations: DeclarationSource = PACKAGED_DECLARATIONS,
) -> ValidationReport:
    """Report every declared defect in one registered version, in contract order.

    The version is re-read from the registry and validated against the *current* adapter
    declarations, which is why a sync configuration that was accepted at registration can report
    findings later. The source is validated with the active version of the adapter that it
    names (spec 031). ``declarations`` gives the declaration of the destination adapter. Without
    it, the declarations stored in the Sync package are used.

    ``secrets`` are the collected values the finding producer must not disclose. They are a
    presentation argument: passed through to the producer for this call, never persisted and
    never placed in a finding.

    ``destination_schema`` is the explicit opt-in for the destination schema checks:
    ``None`` — the default — keeps the declared-content-only behavior byte-identical, with
    zero schema reads and zero network I/O. An explicit options object adds the destination
    schema checks, merges their findings under the same ``sort_findings`` contract, and
    records the judged snapshot's fingerprint. The caller supplies the durable-store
    :class:`ProductProjection` through ``projection``.

    Every call also reports each block whose named stored credential does not exist now, or
    lacks a field the block needs (``credential-not-found``, ``credential-field-missing``;
    spec 027, FR-008): one indexed read for each named credential, and no value.

    """
    _require_argument_type(config_id, name="config_id", expected=str)
    _require_registry_version(registry_version)
    if destination_schema is not None:
        _require_argument_type(destination_schema, name="destination_schema", expected=DestinationSchemaOptions)
    lookup = projection.lookup_configuration_version(config_id, registry_version)
    stored = lookup.value
    if stored is None:
        msg = f"configuration {config_id!r} has no registered version {registry_version} ({lookup.reason})"
        raise ConfigsNotFoundError(msg)
    parsed = _parse(stored.declared_content, stored=True)
    checks = _check_parsed_configuration(
        parsed,
        destination_schema=destination_schema,
        secrets=secrets,
        projection=projection,
        # The active version of the adapter that the stored version names.
        declarations=projection.configuration_declarations(
            parsed.configuration.source.name,
            destination_name=parsed.configuration.destination.name,
            fallback=declarations,
        ),
    )
    return ValidationReport(
        config_id=stored.config_id,
        registry_version=stored.registry_version,
        configuration_checksum=stored.configuration_checksum,
        findings=checks.findings,
        destination_schema_fingerprint=checks.schema_fingerprint,
    )


@dataclass(frozen=True, slots=True)
class ConfigurationCheck:
    """Every declared defect in one sync configuration that is not registered, in contract order.

    ``configuration_checksum`` and ``declared_content`` are what the registration of the same
    sync configuration would store, so the sync configuration that is checked is the sync configuration that is registered.
    ``name`` is the configuration name the sync configuration declares, or ``None``.
    ``destination_read`` is ``"not_requested"`` without a destination schema request,
    ``"read"`` when the destination was read, or the reason the read failed.
    """

    configuration_checksum: str
    name: str | None
    declared_content: dict[str, Any]
    findings: tuple[ValidationFinding, ...]
    destination_schema_fingerprint: str | None
    destination_read: str


@_service_boundary
def check_configuration(
    *,
    sync_configuration: Mapping[str, Any],
    projection: ProductProjection,
    destination_schema: DestinationSchemaOptions | None = None,
    secrets: Sequence[str] = (),
    declarations: DeclarationSource = PACKAGED_DECLARATIONS,
) -> ConfigurationCheck:
    """Validate a sync configuration without registering it, with the checks of :func:`validate`.

    The sync configuration first passes the checks the registration runs before it stores anything, and
    raises the same refusal: a store key, a structural error or a credential error. Then it
    goes through the checks a registered version goes through, so the findings equal those of
    validating the version the registration would create (spec 025 FR-002). Nothing is
    stored. ``destination_schema`` and ``secrets`` mean what they mean for :func:`validate`.
    The source is validated as the registration of a new configuration validates it: with the
    newest registered version of its adapter that supports this Sync version, or with
    ``declarations`` when the adapter has no registered version.
    """
    if destination_schema is not None:
        _require_argument_type(destination_schema, name="destination_schema", expected=DestinationSchemaOptions)
    parsed = _parse(sync_configuration)
    source = projection.new_configuration_declarations(
        parsed.configuration.source.name,
        destination_name=parsed.configuration.destination.name,
        fallback=declarations,
    )
    try:
        validate_configuration_credentials(parsed, declarations=source)
        # Registration refuses a sync configuration whose named stored credential cannot serve its block
        # (spec 027, FR-007), so the check raises the same refusal.
        stored_items = _validated(parsed, projection, source).stored_credentials
        if stored_items:
            raise StoredCredentialCheckError(stored_items)
    except CredentialConfigurationError as exc:
        raise _validation_refusal(exc, parsed, source, secrets) from None
    checks = _check_parsed_configuration(
        parsed,
        destination_schema=destination_schema,
        secrets=secrets,
        projection=projection,
        declarations=source,
    )
    return ConfigurationCheck(
        configuration_checksum=parsed.checksum(),
        name=parsed.configuration.name or None,
        declared_content=parsed.declared_content(),
        findings=checks.findings,
        destination_schema_fingerprint=checks.schema_fingerprint,
        destination_read=checks.destination_read,
    )
