"""Destination schema validation — the explicit opt-in checks outside the declared-content core.

The declared-content core (``validation.py``) judges declared content only and stays
untouched; this module owns the schema-path checks and their finding codes. Four error
families live here, each behind its own ``_CODE_`` constant and frozen by this module's
own exact-set and reachability tests:

* the destination-schema-mismatch family — exactly four predicates judged against the
  destination schema snapshot: a mapping kind the snapshot does not declare, a field name
  that is neither an attribute nor a relationship of its kind, a relationship reference on
  a name the schema declares as an attribute, and a declared static value whose shape
  (list versus scalar) disagrees with the relationship's declared cardinality — plus the
  capability gate for an explicit request against a destination that does not declare
  schema validation (a missing capability needed to determine safety is an error). Two
  further checkable predicates are out of scope here: a static value's type against the
  attribute's declared kind, and a reference against the relationship's declared peer kind;
* the unsupported-destination-write family — the operations one configuration requests,
  derived through the one shared SYNC-78 effective-operation rule, judged against the
  destination's declared write operations;
* the closed-domain family — a snapshot the accessor delivered but the shared runtime
  schema domain refuses. Registered execution refuses the same snapshot, so validation
  reports the same defect rather than silently withholding the fingerprint;
* the Dropdown literal family (spec 007 FR-034) — a literal ``static`` value of a mapped
  Dropdown attribute that is not one of the attribute's choices;
* the destination-access family (spec 007 FR-036) — a permission the import account lacks on
  the branch to view, create or update a mapped kind, or to look up a named ``source`` or
  ``owner``, and a named ``source`` or ``owner`` that matches no node or more than one node;
* the schema-read-failure family — a schema read the accessor reports as failed becomes a
  typed error finding rather than a generic service-boundary refusal. The bundled accessor
  classifies SDK-raised errors, HTTP transport and status failures, an unresolvable declared
  credential, and a declared client configuration the SDK refuses; an exception outside the
  accessor contract is not intercepted here.

Checks accumulate: a failed check never suppresses an independent one, and an unevaluable
subtree — an unknown destination adapter, an unknown kind, an unknown field — suppresses
only its own deeper checks, mirroring the core's rule. Nothing here runs on the default
``validate`` path: only the explicit opt-in reaches this module, and the accessor is the only
thing that may perform I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import TYPE_CHECKING, Any, cast

from infrahub_sync import requested_destination_write_operations
from infrahub_sync.generator import get_identifiers
from infrahub_sync.plan.keying import writable_convergence_reason
from infrahub_sync.runtime_schema import (
    UnsupportedSchemaSemanticsError,
    compute_consumed_schema_fingerprint,
    normalize_destination_schema,
)
from infrahub_sync.runtime_schema.models import float_identifiers, float_identifiers_reason

from .capabilities import (
    DeclarationSource,
    DestinationAccessAccessor,
    DestinationSchemaAccessor,
    DestinationSchemaReadError,
    UnknownCredentialMethodError,
    credential_field_map,
    destination_token,
    find_adapter_capabilities,
)
from .models import ValidationFinding, sort_findings
from .runtime import destination_branch, destination_has_branches
from .validation import _finding_message

if TYPE_CHECKING:
    from infrahub_sdk.schema import NodeSchema

    from infrahub_sync.runtime_schema import DestinationSchemaSnapshot

    from .models import SyncConfiguration

_CODE_DESTINATION_SCHEMA_MISMATCH = "destination-schema-mismatch"
_CODE_DESTINATION_SCHEMA_READ_FAILED = "destination-schema-read-failed"
_CODE_DESTINATION_SCHEMA_UNSUPPORTED_SEMANTICS = "destination-schema-unsupported-semantics"
_CODE_DESTINATION_SCHEMA_VALIDATION_UNSUPPORTED = "destination-schema-validation-unsupported"
_CODE_UNSUPPORTED_DESTINATION_WRITE = "unsupported-destination-write"
# Spec 036, FR-022: the destination schema is read by a worker that loads the adapter.
_NOT_READ_WORKER = "worker"
# Spec 007 FR-034: a literal Dropdown value outside the attribute's choices.
_CODE_DESTINATION_DROPDOWN_VALUE_NOT_IN_CHOICES = "destination-dropdown-value-not-in-choices"
# Spec 007 FR-036: what the import account may do on the branch, and the source or owner it names.
_CODE_DESTINATION_PERMISSION_MISSING = "destination-permission-missing"
_CODE_DESTINATION_LINEAGE_NODE_NOT_FOUND = "destination-lineage-node-not-found"
_CODE_DESTINATION_LINEAGE_NODE_AMBIGUOUS = "destination-lineage-node-ambiguous"

_DESTINATION_LOCATION = "/configuration/destination"
_CARDINALITIES = frozenset({"one", "many"})


@dataclass(frozen=True, slots=True)
class DestinationSchemaOptions:
    """Explicit request for destination schema validation on ``validate``.

    Presence is the opt-in: ``None`` on the operation keeps today's declared-content-only
    behavior byte-identical, with zero schema reads. ``branch`` is the Infrahub branch the
    team names (`configs validate --branch`, spec 007 FR-034); ``None`` reads the sync configuration's
    declared destination branch.

    ``credential_values`` reads the fields of a stored credential by its name, for a
    destination block that names one (spec 027, FR-004). The destination check job passes a
    function that returns the fields the Sync API released to its claim (spec 036, T032). It
    raises :class:`DestinationSchemaReadError` with the reason ``credentials`` when the credential
    cannot be read. Without it, the read of such a destination becomes one
    ``destination-schema-read-failed`` finding and sends no request.

    ``schema_read`` is the schema read of a destination adapter outside Sync that the caller loaded:
    the class method ``read_destination_schema`` of its adapter class (spec 036, FR-008, FR-022).
    It is used only for a destination that declares the read and has no read in Sync.
    """

    branch: str | None = None
    credential_values: Callable[[str], Mapping[str, str]] | None = dataclass_field(
        default=None, repr=False, compare=False
    )
    schema_read: DestinationSchemaAccessor | None = dataclass_field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class DestinationSchemaValidation:
    """Every schema-path finding for one sync configuration, with the judged snapshot's identity.

    ``schema_fingerprint`` is the consumed-semantics identity of the snapshot the content
    checks actually judged — ``None`` whenever no snapshot was read: a non-declaring
    destination, an unknown adapter, or a failed read. Validation and registered worker
    construction compute it through the same projection; recording it on a plan, and
    comparing it before an apply writes, belong to the plan-guard unit that follows.

    ``read_failure_reason`` is the ``reason`` of the first ``DestinationSchemaReadError``
    a destination read raised (``timeout``, ``unreachable``, ``unauthorized``,
    ``forbidden``, ``nobranch``, ``rejected``, ``unconfigured`` or ``credentials``), or ``None`` when
    every read that ran succeeded or no read ran. The same failure still becomes a
    ``destination-schema-read-failed`` finding; this field lets a caller act on the reason
    without parsing finding text.

    ``schema_read`` is ``True`` when the destination schema of the branch was read and the
    import account's access read that follows it succeeded or did not run. It is ``False``
    when no read ran (an unknown adapter or a non-declaring destination), when the schema
    read failed, or when the access read failed. In the last case the schema was read, so
    ``schema_fingerprint`` can be set, and ``read_failure_reason`` holds the access read's
    reason.

    ``not_read_reason`` says why no read ran when the destination declares the schema read:
    ``worker`` when this process holds no schema read for it (spec 036, FR-022). A destination
    outside Sync is read only by a process that has loaded its adapter, so the check adds no
    finding for it. ``None`` otherwise.
    """

    findings: tuple[ValidationFinding, ...]
    schema_fingerprint: str | None
    read_failure_reason: str | None = None
    schema_read: bool = False
    not_read_reason: str | None = None


def resolve_declared_destination_branch(sync_configuration: SyncConfiguration) -> str | None:
    """Resolve the destination branch validation reads, through the shared rule.

    Validation judges declared content and has no run request, so it passes no run
    branch: the result is the declared branch or ``"main"``, and ``None`` for a destination
    without branches (spec 036, FR-012). Execution calls the same resolver with the run's branch.
    """
    destination = sync_configuration.configuration.destination
    return destination_branch(destination.settings, destination.name, None)


def _finding(*, code: str, location: str, message: str) -> ValidationFinding:
    """Build one error finding under the core's own message bound.

    The locations this module writes are built from fixed literals and list indices —
    never from declared keys — so only the message needs bounding.
    """
    return ValidationFinding(code=code, severity="error", location=location, message=_finding_message(message))


def _schema_content_findings(
    sync_configuration: SyncConfiguration,
    snapshot: Mapping[str, Any],
) -> list[ValidationFinding]:
    """Judge every declared schema mapping against the snapshot, accumulating.

    An unknown kind makes its mapping entry unevaluable, so its fields are judged nowhere
    deeper; an unknown field ends that field's own checks the same way. Entries whose
    snapshot shape is not a mapping are treated as undeclared, never crashed on.
    """
    findings: list[ValidationFinding] = []
    for index, mapping in enumerate(sync_configuration.configuration.schema_mapping):
        entry = snapshot.get(mapping.name)
        if not isinstance(entry, Mapping):
            findings.append(
                _finding(
                    code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                    location=f"/configuration/schema_mapping/{index}/name",
                    message=f"destination schema declares no kind {mapping.name!r}",
                )
            )
            continue
        raw_attributes = entry.get("attributes")
        raw_relationships = entry.get("relationships")
        attributes: Mapping[str, Any] = raw_attributes if isinstance(raw_attributes, Mapping) else {}
        relationships: Mapping[str, Any] = raw_relationships if isinstance(raw_relationships, Mapping) else {}
        for field_index, field in enumerate(mapping.fields or ()):
            field_location = f"/configuration/schema_mapping/{index}/fields/{field_index}"
            relationship = relationships.get(field.name)
            if field.name not in attributes and relationship is None:
                findings.append(
                    _finding(
                        code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                        location=f"{field_location}/name",
                        message=(
                            f"destination kind {mapping.name!r} declares no attribute or relationship {field.name!r}"
                        ),
                    )
                )
                continue
            if field.reference is not None and relationship is None:
                findings.append(
                    _finding(
                        code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                        location=f"{field_location}/reference",
                        message=(
                            f"field {field.name!r} declares a relationship reference, but destination "
                            f"kind {mapping.name!r} declares an attribute"
                        ),
                    )
                )
                continue
            if relationship is None or field.static is None:
                continue
            cardinality = relationship.get("cardinality") if isinstance(relationship, Mapping) else None
            declared_many = isinstance(field.static, (list, tuple))
            if cardinality in _CARDINALITIES and declared_many != (cardinality == "many"):
                shape = "list" if declared_many else "single"
                findings.append(
                    _finding(
                        code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                        location=f"{field_location}/static",
                        message=(
                            f"field {field.name!r} declares a {shape} static value, but the "
                            f"destination relationship has cardinality {cardinality!r}"
                        ),
                    )
                )
    return findings


def _identity_findings(
    sync_configuration: SyncConfiguration, normalized: DestinationSchemaSnapshot
) -> list[ValidationFinding]:
    """Report each mapped kind whose selected identity cannot key a create (spec 007 FR-037).

    The plan keys each create on the fields the generator selects as identifiers
    (`get_identifiers`: the mapping's `identifiers`, or else its mapped unique attributes),
    and refuses a create that has no complete writable destination key. Validation judges
    the same fields through the same rule, so the two give one answer (research R16).
    """
    references = {
        mapping.name: {field.name: field.reference for field in mapping.fields or () if field.reference is not None}
        for mapping in sync_configuration.configuration.schema_mapping
    }
    findings: list[ValidationFinding] = []
    for index, mapping in enumerate(sync_configuration.configuration.schema_mapping):
        node = normalized.kinds.get(mapping.name)
        if node is None:
            continue
        mapped_fields = {field.name for field in mapping.fields or ()}
        identifiers = get_identifiers(node=cast("NodeSchema", node), config=sync_configuration.configuration) or ()
        floats = float_identifiers(node, identifiers)
        if floats:
            # The worker refuses to build the models of this kind (`build_runtime_models`). The
            # identity can have other defects as well, so the check below still runs.
            findings.append(
                _finding(
                    code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                    location=f"/configuration/schema_mapping/{index}/identifiers",
                    message=float_identifiers_reason(mapping.name, floats),
                )
            )
        reason = writable_convergence_reason(
            node=node,
            identity_fields={field for field in identifiers if field in mapped_fields},
            mapped_fields=mapped_fields,
            schemas=normalized.kinds,
            references=references,
        )
        if reason:
            findings.append(
                _finding(
                    code=_CODE_DESTINATION_SCHEMA_MISMATCH,
                    location=f"/configuration/schema_mapping/{index}/identifiers",
                    message=f"destination kind {mapping.name!r}: {reason}",
                )
            )
    return findings


def _dropdown_findings(
    sync_configuration: SyncConfiguration, normalized: DestinationSchemaSnapshot
) -> list[ValidationFinding]:
    """Report each literal ``static`` value of a mapped Dropdown attribute that is not a choice.

    A value mapped from the source is checked by the plan, record by record (spec 007
    research R4). A Dropdown whose choices the snapshot does not record is not judged. A kind
    or field the snapshot does not declare is reported by the mismatch checks instead.
    """
    findings: list[ValidationFinding] = []
    for index, mapping in enumerate(sync_configuration.configuration.schema_mapping):
        node = normalized.kinds.get(mapping.name)
        if node is None:
            continue
        choices_by_name = {attribute.name: attribute.choices for attribute in node.attributes}
        for field_index, field in enumerate(mapping.fields or ()):
            choices = choices_by_name.get(field.name)
            if choices is None or not isinstance(field.static, str) or field.static in choices:
                continue
            findings.append(
                _finding(
                    code=_CODE_DESTINATION_DROPDOWN_VALUE_NOT_IN_CHOICES,
                    location=f"/configuration/schema_mapping/{index}/fields/{field_index}/static",
                    message=(
                        f"destination kind {mapping.name!r}: {field.static!r} is not one of the choices of the "
                        f"Dropdown attribute {field.name!r}: {', '.join(choices)}"
                    ),
                )
            )
    return findings


def _access_findings(
    sync_configuration: SyncConfiguration, accessor: DestinationAccessAccessor | None, branch: str | None
) -> tuple[list[ValidationFinding], str | None]:
    """Report the permissions the import account lacks on `branch` and the lineage names it cannot use.

    Spec 007 FR-036: one finding per mapped kind the account cannot view, create or update,
    and one per named `source` or `owner` that the account cannot look up, that matches no
    node, or that matches more than one node. The second value is the read failure reason
    when the access read raised, else ``None``. The access of an account is read on a branch,
    so a destination without branches (``branch`` is ``None``) reads none.
    """
    if accessor is None or branch is None:
        return [], None
    try:
        access = accessor(sync_configuration, branch)
    except DestinationSchemaReadError as exc:
        return [
            _finding(
                code=_CODE_DESTINATION_SCHEMA_READ_FAILED,
                location=_DESTINATION_LOCATION,
                message=f"destination access for branch {branch!r} could not be read: {exc.describe()}",
            )
        ], exc.reason
    findings = [
        _finding(
            code=_CODE_DESTINATION_PERMISSION_MISSING,
            location=f"/configuration/schema_mapping/{index}/name",
            message=(
                f"the import account lacks {', '.join(access.missing_by_kind[mapping.name])} on branch "
                f"{branch!r}, which writing kind {mapping.name!r} needs"
            ),
        )
        for index, mapping in enumerate(sync_configuration.configuration.schema_mapping)
        if mapping.name in access.missing_by_kind
    ]
    for check in access.lineage:
        location = f"{_DESTINATION_LOCATION}/settings/{check.setting}"
        named = f"the destination setting {check.setting} names {check.kind} {check.name!r}"
        if check.outcome == "permission_missing":
            code = _CODE_DESTINATION_PERMISSION_MISSING
            message = (
                f"the import account lacks {', '.join(check.missing)} on branch {branch!r}, which looking up "
                f"the {check.setting} {check.kind} {check.name!r} needs"
            )
        elif check.outcome == "ambiguous":
            code = _CODE_DESTINATION_LINEAGE_NODE_AMBIGUOUS
            message = f"{named}, which matches more than one node on branch {branch!r}"
        elif check.outcome == "kind_missing":
            code = _CODE_DESTINATION_LINEAGE_NODE_NOT_FOUND
            message = f"{named}, and the schema of branch {branch!r} has no kind {check.kind}"
        else:
            code = _CODE_DESTINATION_LINEAGE_NODE_NOT_FOUND
            message = f"{named}, which branch {branch!r} does not hold"
        findings.append(_finding(code=code, location=location, message=message))
    return findings, None


def _given(token: str | None) -> AbstractContextManager[None]:
    """Give the destination reads the token of the named stored credential; nothing when none is named."""
    return nullcontext() if token is None else destination_token(token)


def _stored_destination_token(
    sync_configuration: SyncConfiguration, options: DestinationSchemaOptions | None, declarations: DeclarationSource
) -> str | None:
    """Return the token of the stored credential that the destination names, or ``None`` when it names none.

    The fields of the
    credential are read through ``options.credential_values``, and the field that the
    adapter's field map puts into the ``token`` setting is the token.

    Raises:
        DestinationSchemaReadError: reason ``credentials``. No function reads stored
            credentials here, the credential cannot be read, or it holds no token field.
    """
    destination = sync_configuration.configuration.destination
    if destination.credential is None:
        return None
    reader = None if options is None else options.credential_values
    if reader is None:
        msg = "the stored credential of the destination cannot be read here"
        raise DestinationSchemaReadError(msg, reason="credentials")
    try:
        stored_field = credential_field_map(
            destination.name, destination.settings or {}, declarations=declarations
        ).settings.get("token")
    except UnknownCredentialMethodError:
        stored_field = None
    token = reader(destination.credential).get(stored_field) if stored_field is not None else None
    if not token:
        msg = "the stored credential of the destination holds no token"
        raise DestinationSchemaReadError(msg, reason="credentials")
    return token


def _branch_phrase(branch: str | None) -> str:
    """Return the words that name the branch of a finding, or nothing for a destination without branches."""
    return "" if branch is None else f" for branch {branch!r}"


def collect_destination_schema_findings(
    sync_configuration: SyncConfiguration,
    options: DestinationSchemaOptions | None = None,
    *,
    declarations: DeclarationSource,
) -> DestinationSchemaValidation:
    """Run every destination schema check for one explicit opt-in request.

    Accumulating and total over declared defects: a non-declaring destination, a failed
    schema read, and an unsupported write request each become findings, never raises. An
    unknown destination adapter adds nothing here — the core's own finding already names
    that defect and its subtree is unevaluable — and checks independent of a failed read
    still report. Findings return in the stable ``sort_findings`` order.

    The branch read is ``options.branch`` when given (spec 007 FR-034), else the sync configuration's
    declared destination branch. ``declarations`` gives the declaration of the destination
    adapter.
    """
    destination = sync_configuration.configuration.destination
    capabilities = find_adapter_capabilities(destination.name, declarations=declarations)
    if capabilities is None:
        return DestinationSchemaValidation(findings=(), schema_fingerprint=None)
    findings: list[ValidationFinding] = []
    requested = requested_destination_write_operations(sync_configuration.configuration.diffsync_flags)
    unsupported = requested - capabilities.supported_destination_write_operations
    if unsupported:
        rendered = ", ".join(sorted(unsupported))
        findings.append(
            _finding(
                code=_CODE_UNSUPPORTED_DESTINATION_WRITE,
                location=_DESTINATION_LOCATION,
                message=(
                    f"adapter {destination.name!r} does not support requested destination write operations: {rendered}"
                ),
            )
        )
    fingerprint: str | None = None
    read_failure_reason: str | None = None
    not_read_reason: str | None = None
    schema_read = False
    # An accessor implies the declaration. A destination that declares the read without an
    # accessor in Sync is read through the adapter that the destination check job loaded
    # (`options.schema_read`, spec 036, FR-022); a process that loaded none does not read it.
    accessor = capabilities.destination_schema_accessor
    if accessor is None and capabilities.destination_schema_validation and options is not None:
        accessor = options.schema_read
    if accessor is None and capabilities.destination_schema_validation:
        not_read_reason = _NOT_READ_WORKER
    elif accessor is None:
        findings.append(
            _finding(
                code=_CODE_DESTINATION_SCHEMA_VALIDATION_UNSUPPORTED,
                location=_DESTINATION_LOCATION,
                message=f"adapter {destination.name!r} does not declare destination schema validation",
            )
        )
    else:
        branch = (
            options.branch
            if options is not None and options.branch and destination_has_branches(destination.name)
            else resolve_declared_destination_branch(sync_configuration)
        )
        try:
            token = _stored_destination_token(sync_configuration, options, declarations)
            with _given(token):
                snapshot = accessor(sync_configuration, branch)
        except DestinationSchemaReadError as exc:
            read_failure_reason = exc.reason
            findings.append(
                _finding(
                    code=_CODE_DESTINATION_SCHEMA_READ_FAILED,
                    location=_DESTINATION_LOCATION,
                    message=f"destination schema{_branch_phrase(branch)} could not be read: {exc.describe()}",
                )
            )
        else:
            schema_read = True
            try:
                normalized = normalize_destination_schema(snapshot)
                fingerprint = compute_consumed_schema_fingerprint(
                    configuration=sync_configuration.configuration, snapshot=normalized
                )
                findings.extend(_identity_findings(sync_configuration, normalized))
                findings.extend(_dropdown_findings(sync_configuration, normalized))
            except UnsupportedSchemaSemanticsError:
                # The worker refuses this snapshot too, so validation names the same
                # defect rather than reporting only a missing fingerprint.
                findings.append(
                    _finding(
                        code=_CODE_DESTINATION_SCHEMA_UNSUPPORTED_SEMANTICS,
                        location=_DESTINATION_LOCATION,
                        message=(
                            f"destination schema{_branch_phrase(branch)} declares semantics outside the "
                            "supported schema domain"
                        ),
                    )
                )
            findings.extend(_schema_content_findings(sync_configuration, snapshot))
            with _given(token):
                access_findings, read_failure_reason = _access_findings(
                    sync_configuration, capabilities.destination_access_accessor, branch
                )
            findings.extend(access_findings)
    return DestinationSchemaValidation(
        findings=sort_findings(findings),
        schema_fingerprint=fingerprint,
        read_failure_reason=read_failure_reason,
        schema_read=schema_read and read_failure_reason is None,
        not_read_reason=not_read_reason,
    )
