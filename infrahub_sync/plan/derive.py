# pylint: disable=too-many-lines  # derivation and the identity checks that read the same operations
"""Plan derivation: a diffsync comparison result becomes planned operations.

Delivers FR-001's population, FR-002, FR-015, FR-024, FR-028's obligation levels and
FR-030's failure behavior. The module walks `diff.children` exactly as
`Potenda._diff_to_rows` does but keeps what that function discards — `element.keys`
becomes the destination identity, `element.type` the kind, `element.action` the action —
and it adds the two things a saved plan needs and a Parquet row set never carried: a
payload that can key its own upsert, and relationship peers named by kind and identity.

Four rules in here are load-bearing and each is enforced where it is stated:

- **The payload is the union of `element.keys` and `element.source_attrs`** (AD042).
  `source_attrs` comes from `get_attrs()`, whose contract excludes the fields in
  `_identifiers`, and the generator strips identifiers out of `_attributes` — so a payload
  taken from `source_attrs` alone carries **no identity field at all**: the destination's
  human-friendly ID cannot be formed, the upsert is unkeyed, and every re-apply
  duplicates. Today's create path converges only because it passes both.
- **A peer is named by kind and identity, recursively** (AD043). A peer identity component
  that is itself a reference records a nested `{"peer_kind": …, "identity": …}` pair to
  whatever depth the configuration nests, so no consumer ever splits a DiffSync unique-id
  on `__`.
- **A peer's kind is probed, never read from the mapping** (AD046, AD050). `DcimDevice` is
  declared by two schema-mapping entries with different `location` references in the
  shipped NetBox example, so the mapping alone is ambiguous. The probe is bounded to the kinds the mapping declares for that field across
  every entry for the owning kind, and **zero hits and more than one hit both fail the
  command** — with no fallback to the mapping-declared kind, not even for a single
  candidate, because an unprobed sole candidate is the mapping-derived answer AD046
  forbids. The one exception is a peer **absent from the loaded store**: where the
  destination's own key for a sole candidate kind is a single field the mapping identifies
  it by, `destination_only_peer` records that field's value literally instead of refusing.
  A generic's full concrete peer set must also permit only that kind, before filtering to
  mapped kinds.
  Nothing is inferred there — the kind and the identity both come from the destination
  schema, and apply resolves the pair against the destination before writing. A peer the
  store does hold still takes the probed path, whatever its value.
- **A derivation failure fails the command, on `diff` as on `sync`** (AD047). There is no
  tolerance option here: `--continue-on-error` is declared on `sync` only while derivation
  also runs under `diff`, and degrading to warn-and-drop would emit a silently incomplete
  plan.

The walk is **one level deep**, as `_diff_to_rows`' is. An element that carries child
elements is refused rather than silently flattened — see `_refuse_child_elements`.

Deletes come from `derive_deletes` and from nowhere else: an element whose action is
`delete` is skipped while walking the diff (FR-015), so a delete is recorded once and never
enters the comparison result the write path consumes (FR-016).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

import structlog
from diffsync.exceptions import ObjectNotFound

from infrahub_sync.load_report import source_record_id
from infrahub_sync.plan.canonical import canonical_json_bytes, canonical_value
from infrahub_sync.plan.destination_only_peer import (
    DestinationOnlyPeers,
    destination_only_identity,
    destination_only_peers,
)
from infrahub_sync.plan.errors import (
    MissingDestinationIdError,
    SourcePeerUnresolvedError,
    UnformableDestinationIdentityError,
    UnwalkedDiffChildrenError,
)
from infrahub_sync.plan.identity import canonical_identity, operation_id
from infrahub_sync.plan.keying import (
    IdentityGroup,
    _component_field,
    destination_identity_collision_groups,
    destination_keys,
    merged_identity_groups,
    refuse_unkeyed_create,
    require_infrahub_create_schema,
    source_identity_collision_groups,
)
from infrahub_sync.plan.last_changes import changed_fields
from infrahub_sync.plan.models import (
    SECRET_ATTRIBUTE_KINDS,
    DestinationHeldRecord,
    PlannedOperation,
    RelationshipReference,
    not_in_source_peer_pair,
)
from infrahub_sync.plan.reference_candidates import literal_peer_kind_is_unambiguous, reference_candidates

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from infrahub_sync import SyncConfig
    from infrahub_sync.plan.last_changes import LastChangeCollector

logger = structlog.get_logger(__name__)

# The action an element carries when the object exists at the destination and not at the
# source. Skipped while walking the diff so deletes come from `derive_deletes` alone.
DIFF_DELETE_ACTION = "delete"
# The diff action whose operation is keyed by a recorded destination id (plan format 3).
DIFF_UPDATE_ACTION = "update"


class _ResolvedReference(NamedTuple):
    """One reference-bearing field, resolved into a peer kind and peer identities."""

    peer_kind: str
    # Nested `{"peer_kind", "identity"}` pairs, canonically ordered by peer identity.
    pairs: list[dict[str, Any]]
    is_many: bool

    def reference(self, field: str) -> RelationshipReference:
        """Render this resolution as the record an operation carries."""
        return RelationshipReference(
            field=field,
            peer_kind=self.peer_kind,
            cardinality="many" if self.is_many else "one",
            peers=[pair["identity"] for pair in self.pairs],
        )

    def identity_value(self) -> Any:
        """Render this resolution as the value it takes inside a destination identity."""
        if self.is_many:
            return list(self.pairs)
        return self.pairs[0]


def _can_key_a_store_lookup(unique_id: Any) -> bool:
    """Whether the store can be asked about `unique_id` at all.

    `BaseStore._get_uid` takes a `str` identifier as the uid directly and expands anything
    else as the mapping of identifier keys, `create_unique_id(**identifier)`. A value that is
    neither — a bool, a number, a sequence — makes that expansion raise `TypeError` out of
    the store instead of reporting the peer missing, so the question is settled here rather
    than by catching what the store throws.

    Such a value is **absent** in the only sense the store can report: no entry it holds can
    be reached by it. That is the arm the destination-only rule narrows, and a value it does
    not admit keeps the ordinary absent refusal.
    """
    return isinstance(unique_id, (str, Mapping))


def _probe_peer_kind(
    *,
    store: Any,
    candidates: tuple[str, ...],
    unique_id: Any,
    owning_kind: str,
    field: str,
) -> tuple[str, Any] | None:
    """Probe `candidates` in `store` for `unique_id` and return the single hit (AD050).

    `BaseStore.get` and `LocalStore.get` both require a `model` and select the per-model
    bucket before touching the identifier, and the only kind-free call,
    `get_all_model_names()`, enumerates kinds rather than answering for a unique-id — so an
    entry cannot be asked for its own kind and the candidate set has to be probed.

    `None` where no candidate holds the peer, including where `unique_id` cannot key a
    lookup in the first place. That outcome is returned rather than raised because the
    caller, not the probe, decides what it means: a peer absent from the loaded source store
    can still be recorded literally, and every other absent peer refuses there.

    Raises:
        SourcePeerUnresolvedError: more than one candidate holds the peer (the **ambiguous**
            arm), so its kind cannot be established.
    """
    if not _can_key_a_store_lookup(unique_id):
        return None

    hits: list[tuple[str, Any]] = []
    for candidate in candidates:
        try:
            hits.append((candidate, store.get(model=candidate, identifier=unique_id)))
        except ObjectNotFound:
            continue

    if not hits:
        return None
    if len(hits) > 1:
        tried = ", ".join(candidates) if candidates else "<none declared by the schema mapping>"
        found = ", ".join(candidate for candidate, _peer in hits)
        msg = (
            f"The peer {unique_id!r} referenced by field {field!r} of kind {owning_kind!r} is present "
            f"under more than one candidate peer kind ({found}), so its kind cannot be established. "
            f"Candidate peer kinds tried: {tried}."
        )
        raise SourcePeerUnresolvedError.ambiguous(msg)
    return hits[0]


def _peer_pair(
    *,
    store: Any,
    config: SyncConfig | None,
    owning_kind: str,
    field: str,
    candidates: tuple[str, ...],
    unique_id: Any,
    chain: tuple[tuple[str, Any], ...],
    peers: DestinationOnlyPeers | None,
    allow_missing: bool = False,
) -> dict[str, Any]:
    """Return the nested `{"peer_kind", "identity"}` pair naming one peer (AD043).

    Recurses: a component of the peer's own identity that is itself a reference becomes
    another nested pair, to whatever depth the configuration nests. `chain` carries the
    `(kind, unique_id)` pairs already open, so a configuration whose identifiers reference
    each other in a cycle fails with a message rather than a `RecursionError`.

    A reference value marked not in the source (`infrahub_sync.not_in_source_placeholder`)
    returns the placeholder pair of `not_in_source_peer_pair`; the selection step of the
    problem pass removes it, and the writer refuses an operation that still holds one.

    Raises:
        SourcePeerUnresolvedError: the peer is in none of the candidate kinds' buckets and
            `destination_only_identity` does not admit it (the **absent** arm).
    """
    probed = _probe_peer_kind(
        store=store,
        candidates=candidates,
        unique_id=unique_id,
        owning_kind=owning_kind,
        field=field,
    )
    placeholder = not_in_source_peer_pair(unique_id) if probed is None else None
    if placeholder is not None:
        # A peer the source does not return (spec 007 research R5): named by a placeholder the
        # problem pass removes, instead of the absent refusal or a literal destination identity.
        # The store is probed first, so a stored peer whose unique ID starts like a
        # placeholder is still that peer.
        return placeholder
    if probed is None:
        if len(candidates) == 1 and literal_peer_kind_is_unambiguous(config, owning_kind, field, candidates[0]):
            literal = destination_only_identity(
                config=config,
                peer_kind=candidates[0],
                unique_id=unique_id,
                owning_kind=owning_kind,
                field=field,
                peers=peers,
            )
            if literal is not None:
                return literal
        tried = ", ".join(candidates) if candidates else "<none declared by the schema mapping>"
        msg = (
            f"The peer {unique_id!r} referenced by field {field!r} of kind {owning_kind!r} is not "
            f"present in the loaded store under any candidate peer kind. Candidate peer kinds "
            f"tried: {tried}."
        )
        raise SourcePeerUnresolvedError.absent(msg)
    peer_kind, peer = probed
    if (peer_kind, unique_id) in chain:
        opened = " -> ".join(f"{kind}:{uid!r}" for kind, uid in (*chain, (peer_kind, unique_id)))
        msg = (
            f"No destination identity can be formed for kind {owning_kind!r} field {field!r}: the "
            f"configuration's identifiers reference each other in a cycle ({opened})."
        )
        raise UnformableDestinationIdentityError(
            msg,
            next_action=(
                "Remove the reference from one of those kinds' `identifiers` in the schema mapping so "
                "the identity is finite."
            ),
        )

    identifiers = peer.get_identifiers()
    if not identifiers:
        msg = (
            f"The peer {unique_id!r} of kind {peer_kind!r}, referenced by field {field!r} of kind "
            f"{owning_kind!r}, carries no identifiers, so no peer identity can be recorded for it."
        )
        raise UnformableDestinationIdentityError(msg)

    resolved = _resolve_references(
        values=identifiers,
        candidates=reference_candidates(config, peer_kind),
        store=store,
        config=config,
        owning_kind=peer_kind,
        chain=(*chain, (peer_kind, unique_id)),
        peers=peers,
        allow_missing=allow_missing,
    )
    return {
        "peer_kind": peer_kind,
        "identity": _identity_from_keys(
            keys=identifiers, kind=peer_kind, resolved=resolved, allow_missing=allow_missing
        ),
    }


def _resolve_one_reference(
    *,
    value: Any,
    store: Any,
    config: SyncConfig | None,
    owning_kind: str,
    field: str,
    candidates: tuple[str, ...],
    chain: tuple[tuple[str, Any], ...],
    peers: DestinationOnlyPeers | None,
    allow_missing: bool = False,
) -> _ResolvedReference:
    """Resolve one reference-bearing field's value into a peer kind and peer identities.

    Cardinality follows the mapped value's shape — a list is `many`, anything else is `one`.
    A many reference's peers are ordered canonically by peer identity so two derivations of
    the same input encode identically (AD003, FR-005). An **empty** many set resolves
    trivially, whatever the mapping's candidate count — see the branch below.

    Raises:
        SourcePeerUnresolvedError: the resolved peers span more than one kind, or the field
            names an empty set and the mapping declares no candidate kind at all.
    """
    is_many = isinstance(value, (list, tuple))
    unique_ids = list(value) if is_many else [value]
    pairs = [
        _peer_pair(
            store=store,
            config=config,
            owning_kind=owning_kind,
            field=field,
            candidates=candidates,
            unique_id=unique_id,
            chain=chain,
            peers=peers,
            allow_missing=allow_missing,
        )
        for unique_id in unique_ids
    ]
    pairs.sort(key=lambda pair: canonical_json_bytes(pair["identity"]))

    peer_kinds = {pair["peer_kind"] for pair in pairs}
    if len(peer_kinds) > 1:
        msg = (
            f"Field {field!r} of kind {owning_kind!r} names peers of more than one kind "
            f"({', '.join(sorted(peer_kinds))}), which one relationship reference cannot record."
        )
        raise SourcePeerUnresolvedError.ambiguous(msg)
    if peer_kinds:
        peer_kind = peer_kinds.pop()
    elif candidates:
        # An empty peer set is **trivially resolved**: it names no
        # peer, so no candidate kind has to be chosen for one. It is the deliberately empty
        # set the replace-set write acts on (FR-028.2), and that write is keyed by the
        # relationship's field rather than by a peer kind — `peers: []` empties the set
        # identically whichever candidate labels it. So the first candidate in the sorted
        # order labels the reference, deterministically, and AD046's "never read the peer
        # kind off the mapping" stands unchanged for every non-empty set, where a peer
        # exists to probe and mislabelling it would bind the wrong object.
        peer_kind = candidates[0]
    else:
        msg = (
            f"Field {field!r} of kind {owning_kind!r} names an empty peer set and the schema mapping "
            f"declares no candidate peer kind for it at all, so the reference cannot be recorded."
        )
        raise SourcePeerUnresolvedError.ambiguous(msg)
    return _ResolvedReference(peer_kind=peer_kind, pairs=pairs, is_many=is_many)


def _resolve_references(
    *,
    values: Mapping[str, Any],
    candidates: Mapping[str, tuple[str, ...]],
    store: Any,
    config: SyncConfig | None,
    owning_kind: str,
    chain: tuple[tuple[str, Any], ...] = (),
    peers: DestinationOnlyPeers | None = None,
    allow_missing: bool = False,
) -> dict[str, _ResolvedReference]:
    """Resolve every reference-bearing field of `values` that carries a value.

    A field whose value is `None` is **absent** and resolves to nothing: it enters neither
    the payload nor the relationship set. An empty list is a different thing — a
    deliberately empty peer set — and is resolved (FR-028.2).

    `peers` defaults to unavailable, which refuses every peer the store does not hold. A
    derived delete leaves it there deliberately: its peers are destination-only by
    construction and probed against the destination store, so the rule has nothing to add
    and enabling it would only widen what a delete admits (AD049).

    `allow_missing` retains null components while examining the full source population.
    Operation derivation keeps the default strict identity proof.
    """
    resolved: dict[str, _ResolvedReference] = {}
    for field in sorted(candidates):
        if field not in values:
            continue
        value = values[field]
        if value is None:
            continue
        resolved[field] = _resolve_one_reference(
            value=value,
            store=store,
            config=config,
            owning_kind=owning_kind,
            field=field,
            candidates=candidates[field],
            chain=chain,
            peers=peers,
            allow_missing=allow_missing,
        )
    return resolved


def _refuse_child_elements(*, element: Any, kind: str) -> None:
    """Refuse a comparison element that carries child elements.

    The walk below is one level deep. diffsync hangs an element's children off its
    `child_diff` (`.venv/…/diffsync/diff.py`), populated for models that declare
    `_children`; nothing generated by this repository declares any, so this guard is silent
    on every path in it. Where it is not silent, the alternative is a plan that omits every
    child change with no signal at all — so the condition fails the command instead of
    being dropped quietly (FR-001, AD047).

    Raises:
        UnwalkedDiffChildrenError: the element carries at least one child element.
    """
    child_diff = getattr(element, "child_diff", None)
    get_children = getattr(child_diff, "get_children", None)
    if get_children is None:
        return
    children = list(get_children())
    if not children:
        return
    child_kinds = sorted({getattr(child, "type", None) or "<unknown>" for child in children})
    msg = (
        f"The comparison element for kind {kind!r} named {getattr(element, 'name', '<unnamed>')!r} carries "
        f"{len(children)} child element(s) of kind(s) {', '.join(child_kinds)}, and plan derivation walks "
        f"the comparison one level deep — so those changes would be missing from the plan with nothing in "
        f"it to say so."
    )
    raise UnwalkedDiffChildrenError(msg)


def _identity_from_keys(
    *,
    keys: Mapping[str, Any],
    kind: str,
    resolved: Mapping[str, _ResolvedReference],
    allow_missing: bool = False,
) -> dict[str, Any]:
    """Build the canonical destination identity for one operation (FR-028.3, AD043, AD049).

    Every key of `keys` contributes a component. A key that is a reference contributes the
    nested `{"peer_kind", "identity"}` pair `resolved` holds for it, never the peer's
    DiffSync unique-id string. The same rule applies to a derived delete; only the store the
    pairs were probed against differs (AD049).

    Raises:
        UnformableDestinationIdentityError: the key set is empty, or a component resolved to
            no value at all.
    """
    if not keys:
        msg = (
            f"No destination identity can be formed for an operation on kind {kind!r}: the "
            "comparison carried no identity attributes for it."
        )
        raise UnformableDestinationIdentityError(msg)

    identity: dict[str, Any] = {}
    for name, value in keys.items():
        reference = resolved.get(name)
        if reference is not None:
            if not reference.pairs and not allow_missing:
                msg = (
                    f"No destination identity can be formed for an operation on kind {kind!r}: its "
                    f"identity attribute {name!r} is a relationship naming an empty peer set."
                )
                raise UnformableDestinationIdentityError(msg)
            identity[name] = reference.identity_value()
            continue
        if value is None and not allow_missing:
            msg = (
                f"No destination identity can be formed for an operation on kind {kind!r}: its "
                f"identity attribute {name!r} resolved to no value."
            )
            raise UnformableDestinationIdentityError(msg)
        identity[name] = value
    return canonical_identity(identity, kind=kind)


def tier_of(kind: str, *, tiers: Sequence[set[str]] | None, top_level: Sequence[str]) -> int:
    """Return the dependency tier `kind` belongs to (FR-028.1, PD-007).

    The index of the tier set containing the kind when the engine computed tiers; when the
    configuration declares an explicit `order:` there are no tiers and the tier is the
    kind's index in `top_level`. Either way the field is present and deterministic.

    Bind `tiers` and `top_level` with `functools.partial` to obtain the one-argument
    callable the derivation functions take.

    Raises:
        ValueError: the kind appears in neither the tiers nor `top_level`, which means the
            comparison produced a kind the engine was never told to synchronize.
    """
    if tiers:
        for index, tier in enumerate(tiers):
            if kind in tier:
                return index
        msg = f"Kind {kind!r} is in none of the {len(tiers)} computed dependency tiers."
        raise ValueError(msg)
    if kind in top_level:
        return list(top_level).index(kind)
    msg = f"Kind {kind!r} is not in the synchronization order {list(top_level)!r}."
    raise ValueError(msg)


def _destination_ids_for_kind(destination_adapter: Any, kind: str) -> dict[str, str | None]:
    """The destination node id each object of `kind` carries, by its DiffSync unique id.

    The id lives on the destination model's `local_id`, which a live destination load sets
    and the warm path restores from the side-B snapshot. `None` where the model carries
    none: absent and present-but-unset are the same refusal, and telling them apart would
    only change the wording.
    """
    records = list(destination_adapter.get_all(kind)) if hasattr(destination_adapter, "get_all") else []
    for record in records:
        _require_shortname_is_the_unique_id(record, kind=kind)
    return {record.get_unique_id(): getattr(record, "local_id", None) for record in records}


def _require_shortname_is_the_unique_id(record: Any, *, kind: str) -> None:
    """Refuse a destination model whose shortname is not its unique id.

    The update's id is looked up by `element.name`, and DiffSync sets that from
    `get_shortname()` — which its own source notes is "NOT guaranteed globally unique". It
    equals `get_unique_id()` only while `_shortname` is unset, which is true of every model
    the generator emits today and is the reason the lookup works at all.

    A model that later declares `_shortname` would break that silently and completely: every
    lookup would miss, every update would be refused as having no recorded destination id, and
    the message would blame the destination load. So the assumption is checked where it is
    relied on rather than left to be rediscovered from that symptom.
    """
    shortname = record.get_shortname() if hasattr(record, "get_shortname") else None
    if shortname is None:
        return
    unique_id = record.get_unique_id()
    if shortname != unique_id:
        msg = (
            f"Destination kind {kind!r} declares a DiffSync '_shortname', so its element name "
            f"{shortname!r} is not its unique id {unique_id!r}. Plan derivation looks an update's "
            "recorded destination id up by element name, so every update of this kind would be refused. "
            "Remove '_shortname' from the model, or key this lookup by unique id on both sides."
        )
        raise AssertionError(msg)


def _require_destination_id(
    *,
    destination_ids: Mapping[str, str | None],
    unique_id: str,
    kind: str,
    identity: Mapping[str, Any],
) -> str:
    """The recorded destination id for one update, or the refusal that names what is missing.

    An update reaches apply keyed by this id alone. Recording the operation without one
    would leave apply to issue the same create-shaped convergent upsert a create issues,
    which the server matches on HFID components — and which silently creates a second object
    when one of those components is absent from the payload (G1 M6). So a missing id is a
    plan-time refusal rather than a warning.
    """
    recorded = destination_ids.get(unique_id)
    if isinstance(recorded, str) and recorded:
        return recorded
    found = "no destination object for this identity" if unique_id not in destination_ids else repr(recorded)
    msg = (
        f"Planned update of {kind!r} object {dict(identity)!r} carries no destination id: {found}. "
        "An update is keyed by the destination id recorded for it at plan time, so this operation "
        "cannot be recorded."
    )
    raise MissingDestinationIdError(msg)


def destination_requires(destination_schema: Any, kind: str, field_name: str) -> bool | None:
    """Tell whether the destination schema requires a value for `field_name` of `kind`.

    True for a component of the destination's human-friendly ID and for a relationship the
    destination marks `optional: false`; False for a relationship it marks optional. `None`
    when the destination schema does not describe the field.
    """
    node = destination_schema.get(kind) if hasattr(destination_schema, "get") else None
    if field_name in {_component_field(component) for component in getattr(node, "human_friendly_id", None) or ()}:
        return True
    for relationship in getattr(node, "relationships", None) or ():
        if getattr(relationship, "name", None) == field_name:
            return not getattr(relationship, "optional", True)
    return None


class _OwnerNotFound:
    """The source store does not hold the record an update is derived for."""


_OWNER_NOT_FOUND = _OwnerNotFound()


def _owner_source_id(store: Any, kind: str, unique_id: str) -> str | _OwnerNotFound | None:
    """The source record ID of the stored source record `unique_id` of `kind`.

    `None` when the record has no source record ID, and `_OWNER_NOT_FOUND` when the store does
    not hold the record.
    """
    try:
        item = store.get(model=kind, identifier=unique_id)
    except ObjectNotFound:
        return _OWNER_NOT_FOUND
    return source_record_id(getattr(item, "local_id", None))


def _emptied_one_peer_fields(  # pylint: disable=too-many-arguments  # the parts of one update element
    *,
    element: Any,
    kind: str,
    keys: Mapping[str, Any],
    values: Mapping[str, Any],
    candidates: Mapping[str, tuple[str, ...]],
    source_adapter: Any,
    destination_adapter: Any,
) -> list[str]:
    """The one-peer relationships of an update that the source empties (spec 019 FR-005, research R6).

    A field counts when all of these hold:

    - it is a reference field of the mapping, and not one of the identifiers;
    - the source value is `None`;
    - the comparison found it different, and the destination value is one peer, so the
      destination holds a peer that the source does not;
    - the source model does not declare it as a list;
    - the destination schema does not require it;
    - the source adapter did not leave the peer out through a configured filter (research R7).

    A required one-peer relationship that the source empties is never recorded as emptied
    (FR-013a). When the source model requires it, the source read leaves the record out. When
    only the destination schema requires it, the problem pass (`plan.problems.find_problems`)
    gives the record a `required_relationship_empty_in_source` problem, and the selection step
    removes its update.
    """
    diffs = element.get_attrs_diffs() if hasattr(element, "get_attrs_diffs") else {}
    source_side = (diffs or {}).get("+") or {}
    destination_side = (diffs or {}).get("-") or {}
    model = getattr(source_adapter, kind, None)
    model_fields = getattr(model, "model_fields", None) or {}
    destination_schema = getattr(destination_adapter, "schema", None)
    filtered = getattr(source_adapter, "filtered_peer_fields", None) or frozenset()
    emptied: list[str] = []
    for field in sorted(candidates):
        if field in keys or not candidates[field] or field not in values or values[field] is not None:
            continue
        if field not in source_side or source_side[field] is not None:
            continue
        held = destination_side.get(field)
        if held is None or isinstance(held, (list, tuple)):
            continue
        model_field = model_fields.get(field)
        if model_field is not None and isinstance(model_field.default, list):
            continue
        if destination_requires(destination_schema, kind, field):
            continue
        if filtered:
            owner = _owner_source_id(source_adapter.store, kind, element.name)
            if isinstance(owner, _OwnerNotFound):
                # Whether a configured filter removed the peer is not known, so the
                # relationship is left as it is.
                logger.warning(
                    "Plan: the %s relationship %s is not recorded as emptied: the source record it belongs to "
                    "was not found, so whether a configured filter removed its peer is not known",
                    kind,
                    field,
                )
                continue
            if (kind, owner, field) in filtered:
                continue
        emptied.append(field)
    return emptied


def _attribute_kinds(node: Any) -> dict[str, str]:
    """The kind of each attribute of one destination schema node, by attribute name."""
    attributes = getattr(node, "attributes", None) or ()
    return {
        name: attribute_kind
        for attribute in attributes
        if isinstance(name := getattr(attribute, "name", None), str)
        and isinstance(attribute_kind := getattr(attribute, "kind", None), str)
    }


def _secret_attribute(destination_adapter: Any, config: SyncConfig | None, kind: str, field: str) -> bool:
    """Whether the destination schema gives `field` of `kind` a secret kind (`SECRET_ATTRIBUTE_KINDS`).

    Read from the schema the destination adapter loaded (Infrahub) and from the schema snapshot of
    a destination outside Sync, whichever describes the attribute.
    """
    schema = getattr(destination_adapter, "schema", None)
    node = schema.get(kind) if hasattr(schema, "get") else None
    snapshot = getattr(getattr(config, "_runtime_models", None), "registered_destination_snapshot", None)
    kinds = getattr(snapshot, "kinds", None)
    snapshot_node = kinds.get(kind) if hasattr(kinds, "get") else None
    return any(_attribute_kinds(candidate).get(field) in SECRET_ATTRIBUTE_KINDS for candidate in (node, snapshot_node))


def _destination_held_values(  # pylint: disable=too-many-arguments  # the parts of one update element
    element: Any,
    *,
    fields: Sequence[tuple[str, str]],
    kind: str,
    candidates: Mapping[str, tuple[str, ...]],
    destination_adapter: Any,
    config: SyncConfig | None,
) -> dict[str, DestinationHeldRecord]:
    """The value the destination held for each changed field of an update (product owner, 2026-12-09).

    Read from the destination side of the comparison (`get_attrs_diffs()["-"]`), the value
    the plan's update replaces. Display data only: apply never reads it.

    - An attribute goes through `canonical_value`, the rule the payload value of the same
      field goes through, so a value is recorded the way the plan records the planned one.
    - A relationship records the peers the destination held, resolved against the destination
      store into the identity form of `RelationshipReference.peers`, as a derived delete
      resolves its peers (AD049). A relationship the destination held no peer for records `[]`.

    An attribute of a secret kind (`SECRET_ATTRIBUTE_KINDS`, read from the destination schema)
    records `{"hidden": true}` and never its value (product owner, 2026-12-09). The payload keeps
    the source value, which apply writes.

    A field whose held value cannot be recorded (absent from the comparison, outside the
    canonical-value table, a peer the destination store does not hold or cannot tell apart)
    records nothing, and review shows the value as not recorded; the plan never fails for it.
    """
    diffs = element.get_attrs_diffs() if hasattr(element, "get_attrs_diffs") else {}
    destination_side = (diffs or {}).get("-") or {}
    held: dict[str, DestinationHeldRecord] = {}
    for field, field_type in fields:
        if field not in destination_side:
            continue
        if field_type == "attribute" and _secret_attribute(destination_adapter, config, kind, field):
            held[field] = DestinationHeldRecord(hidden=True)
            continue
        value = destination_side[field]
        try:
            if field_type == "relationship":
                resolved = _resolve_references(
                    values={field: value},
                    candidates={field: candidates[field]},
                    store=destination_adapter.store,
                    config=config,
                    owning_kind=kind,
                )
                recorded: Any = [pair["identity"] for pair in resolved[field].pairs] if field in resolved else []
            else:
                recorded = canonical_value(value, kind=kind, field=field)
            held[field] = DestinationHeldRecord(value=recorded)
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # display data never fails a plan
            logger.debug(
                "Plan: the value the destination held for %s field %s is not recorded (%s)",
                kind,
                field,
                type(error).__name__,
            )
    return held


def operations_from_diff(  # pylint: disable=redefined-outer-name
    diff: Any,
    *,
    config: SyncConfig | None,
    tier_of: Callable[[str], int],
    source_adapter: Any,
    destination_adapter: Any,
    last_changes: LastChangeCollector | None = None,
) -> list[PlannedOperation]:
    """Derive the create and update operations a comparison result proposes (FR-002).

    Walks `diff.children` as `Potenda._diff_to_rows` does. An element with no action is a
    no-op and is skipped; an element whose action is `delete` is skipped too, so deletes
    come from `derive_deletes` alone (FR-015).

    `tier_of` is the one-argument tier resolver — `functools.partial(tier_of, tiers=…,
    top_level=…)` binds this module's own function into it.

    `last_changes`, when given, receives one record for each field each update proposes to
    change, looked up by the update's destination id (FR-007). A create gets none.

    Raises:
        UnwalkedDiffChildrenError: an element carries child elements, which this walk does
            not descend into.
        UnformableDestinationIdentityError: an operation's destination identity cannot be
            formed.
        SourcePeerUnresolvedError: a relationship peer is absent from the loaded source
            store, or its kind is ambiguous across the candidate kinds (AD082).
        UnserializablePayloadValueError: a payload value is outside the canonical-value
            table.
    """
    store = source_adapter.store
    operations: list[PlannedOperation] = []
    children = diff.children
    # Read once per derivation: the destination key a destination-only peer is recorded
    # against does not change mid-plan, and the warning is de-duplicated across the whole run.
    peers = destination_only_peers(destination_adapter, config)
    # Read once per kind rather than per element: an update's id is looked up by unique id,
    # and the destination store is already fully in memory by the time derivation runs.
    destination_ids_by_kind: dict[str, dict[str, str | None]] = {}
    for group, elements_by_name in children.items():
        for element in elements_by_name.values():
            kind = getattr(element, "type", None) or group
            # Before the action filter, because an element with no action of its own can
            # still carry children that have one.
            _refuse_child_elements(element=element, kind=kind)
            action = getattr(element, "action", None) or ""
            if not action or action == DIFF_DELETE_ACTION:
                continue
            keys: Mapping[str, Any] = getattr(element, "keys", None) or {}
            source_attrs: Mapping[str, Any] = getattr(element, "source_attrs", None) or {}
            # AD042. `source_attrs` alone carries no identity field, so the union is what
            # makes the upsert keyed rather than what makes the record tidy.
            merged = {**keys, **source_attrs}

            candidates = reference_candidates(config, kind)
            resolved = _resolve_references(
                values=merged,
                candidates=candidates,
                store=store,
                config=config,
                owning_kind=kind,
                peers=peers,
            )
            identity = _identity_from_keys(keys=keys, kind=kind, resolved=resolved)
            if action == DIFF_UPDATE_ACTION:
                # Plan format 5: a one-peer reference with no peer empties the relationship.
                for field in _emptied_one_peer_fields(
                    element=element,
                    kind=kind,
                    keys=keys,
                    values=merged,
                    candidates=candidates,
                    source_adapter=source_adapter,
                    destination_adapter=destination_adapter,
                ):
                    resolved[field] = _ResolvedReference(peer_kind=candidates[field][0], pairs=[], is_many=False)
            payload = {
                name: canonical_value(value, kind=kind, field=name)
                for name, value in merged.items()
                if name not in candidates
            }
            references = [resolved[field].reference(field) for field in sorted(resolved)]
            destination_id = None
            if action == DIFF_UPDATE_ACTION:
                if kind not in destination_ids_by_kind:
                    destination_ids_by_kind[kind] = _destination_ids_for_kind(destination_adapter, kind)
                destination_id = _require_destination_id(
                    destination_ids=destination_ids_by_kind[kind],
                    unique_id=element.name,
                    kind=kind,
                    identity=identity,
                )
            operation = PlannedOperation(
                operation_id=operation_id(action, kind, identity),
                action=action,
                kind=kind,
                identity=identity,
                tier=tier_of(kind),
                payload=payload,
                relationships=references or None,
                destination_id=destination_id,
            )
            operations.append(operation)
            if last_changes is not None and destination_id is not None:
                fields = changed_fields(element, payload=payload, references=resolved)
                last_changes.add(
                    operation,
                    fields=fields,
                    held=_destination_held_values(
                        element,
                        fields=fields,
                        kind=kind,
                        candidates=candidates,
                        destination_adapter=destination_adapter,
                        config=config,
                    ),
                )
    return operations


def derive_deletes(  # pylint: disable=redefined-outer-name
    *,
    kinds: Sequence[str],
    source_adapter: Any,
    destination_adapter: Any,
    config: SyncConfig | None,
    tier_of: Callable[[str], int],
    destination_full_extract: bool,
    builtin_node_ids: frozenset[str] = frozenset(),
) -> list[PlannedOperation]:
    """Derive the deletes a plan records, or none at all (FR-015, FR-016, AD049).

    `builtin_node_ids` holds the destination node ids that Infrahub created itself (spec 019
    FR-001). An unmatched destination node whose `local_id` is in it gets no delete and no
    report entry; one `info` line gives the count. A node of that set that a source record
    matches is compared like any other node (FR-003), because the skip applies only to
    unmatched nodes.

    Per kind: the destination store's identities minus the source store's, enumerated the
    way `Potenda._write_side_snapshot` already enumerates a side. Derived **only** when the
    destination side ran a full extract — an incremental destination extract holds a partial
    picture, and a set difference taken against it would invent deletes. When no deletes are
    derived the caller records `delete_operations_computed: false`, so "there are none" and
    "they were not computed" stay distinguishable (SC-017).

    A delete carries **no** payload and no relationships, and never enters the comparison
    result the write path consumes, which is what makes FR-016 structural. Its identity,
    however, goes through the same recursive canonicalisation as any other operation's, with
    nested peer kinds probed against the **destination** store: a delete exists precisely
    because the object is at the destination and absent from the source, so its peers are
    destination-only by construction (AD049).

    Raises:
        UnformableDestinationIdentityError: a destination object's identity cannot be formed.
        SourcePeerUnresolvedError: a nested peer is absent from, or ambiguous across, the
            destination store's candidate buckets.
    """
    if not destination_full_extract:
        logger.info(
            "Plan: no delete operations derived — the destination side did not run a full extract, so "
            "a set difference against it would invent deletes"
        )
        return []

    store = destination_adapter.store
    operations: list[PlannedOperation] = []
    builtin_skipped = 0
    for kind in kinds:
        source_unique_ids = {record.get_unique_id() for record in source_adapter.get_all(kind)}
        for record in destination_adapter.get_all(kind):
            if record.get_unique_id() in source_unique_ids:
                continue
            if getattr(record, "local_id", None) in builtin_node_ids:
                builtin_skipped += 1
                continue
            keys: Mapping[str, Any] = record.get_identifiers()
            resolved = _resolve_references(
                values=keys,
                candidates=reference_candidates(config, kind),
                store=store,
                config=config,
                owning_kind=kind,
            )
            identity = _identity_from_keys(keys=keys, kind=kind, resolved=resolved)
            operations.append(
                PlannedOperation(
                    operation_id=operation_id(DIFF_DELETE_ACTION, kind, identity),
                    action=DIFF_DELETE_ACTION,
                    kind=kind,
                    identity=identity,
                    tier=tier_of(kind),
                )
            )
    if builtin_skipped:
        logger.info(
            "Plan: %d destination node(s) that Infrahub created itself and no source record matches get no delete",
            builtin_skipped,
        )
    return operations


def _identity_attributes_by_kind(operations: Sequence[PlannedOperation]) -> dict[str, set[str]]:
    """Identity attribute names the plan supplies per destination kind.

    Intersected across a kind's operations, so a component missing from any one of them is
    reported rather than masked by a sibling that happens to carry it.
    """
    by_kind: dict[str, set[str]] = {}
    for operation in operations:
        attributes = set(operation.identity)
        if operation.kind in by_kind:
            by_kind[operation.kind] &= attributes
        else:
            by_kind[operation.kind] = attributes
    return by_kind


def _merged_identity_counts(operations: Sequence[PlannedOperation], *, key: tuple[str, ...]) -> tuple[int, int]:
    """Count collided source operations and destination identities after projection onto `key`.

    Exclude deletes, which represent destination objects absent from the source.
    """
    groups: dict[bytes, int] = {}
    for operation in operations:
        if operation.action == DIFF_DELETE_ACTION:
            continue
        projection = {name: value for name, value in operation.identity.items() if name in key}
        encoded = canonical_json_bytes(projection, kind=operation.kind)
        groups[encoded] = groups.get(encoded, 0) + 1
    collided = [count for count in groups.values() if count > 1]
    return sum(collided), len(collided)


def _warn_identity_finer_than_destination_key(
    *,
    kind: str,
    node: Any,
    supplied: set[str],
    operations: Sequence[PlannedOperation],
) -> list[IdentityGroup]:
    """Warn where the destination cannot tell the plan's identities apart, and return the merge groups.

    A finer source identity alone is allowed; proven create collisions are refused
    separately. FR-024's two arms test opposite subset relations: a missing destination
    key means a write can duplicate, while a finer source identity means distinct source
    objects converge onto one destination object. Thirteen `LocationRack` objects named
    `Comms closet`, one per site, previously became one without a signal. Report surplus
    fields and projected operation counts. Kinds without a destination key receive the
    separate unkeyed-write warning; the destination has nothing to distinguish there.

    Returns the groups of operations that the closest key merges and that hold a create
    (`identities_merge_in_destination`, spec 007 research R6): an update already has its own
    node, so only a group with a create merges anything. Only a key made of identity fields
    groups records Infrahub stores as one node.
    """
    keys = destination_keys(node)
    if not keys or any(supplied <= set(key) for key in keys):
        return []

    # Select the closest declared key, breaking ties deterministically.
    closest = min(keys, key=lambda key: (-len(supplied & set(key)), key))
    uncovered = sorted(supplied - set(closest))
    collided, destination_identities = _merged_identity_counts(operations, key=closest)
    if collided:
        identities = "identity" if destination_identities == 1 else "identities"
        observed = (
            f"{kind}: {collided} source objects share {destination_identities} destination {identities}, "
            f"and all but one of each group will be lost"
        )
    else:
        observed = (
            f"{kind}: no two of this plan's operations share a destination identity yet, but two source "
            f"objects differing only in those attributes would silently become one"
        )
    logger.warning(
        "Plan: the plan's identity for destination kind %s (%s) is finer than every key the destination "
        "can converge it on (%s), so distinct source objects merge instead of duplicating; the destination "
        "does not distinguish: %s. %s",
        kind,
        ", ".join(sorted(supplied)),
        ", ".join(closest),
        ", ".join(uncovered),
        observed,
    )
    if not set(closest) < supplied:
        return []
    return [
        group
        for group in merged_identity_groups(operations, kind=kind, key=closest)
        if any(operation.action == "create" for operation in group.operations)
    ]


def _source_identities(
    *,
    kind: str,
    source_adapter: Any,
    config: SyncConfig | None,
    peers: DestinationOnlyPeers | None,
) -> list[tuple[str, Mapping[str, Any]]]:
    """Resolve identifiers of every loaded source record, including unchanged records."""
    candidates = reference_candidates(config, kind)
    identities = []
    for record in source_adapter.get_all(kind):
        keys = record.get_identifiers()
        identifier = record.get_unique_id()
        try:
            resolved = _resolve_references(
                values=keys,
                candidates=candidates,
                store=source_adapter.store,
                config=config,
                owning_kind=kind,
                chain=((kind, identifier),),
                peers=peers,
                allow_missing=True,
            )
        except SourcePeerUnresolvedError:
            # Changed records already pass strict operation derivation. An unchanged
            # record with an unresolved peer cannot prove a collision.
            logger.warning(
                "Plan: source population of destination kind %s contains a record with an unresolved identity peer; "
                "this record cannot be compared for convergence and is allowed to proceed",
                kind,
            )
            continue
        except UnformableDestinationIdentityError:
            logger.warning(
                "Plan: source population of destination kind %s contains a record with an unformable identity "
                "(for example, an identity cycle or empty peer); "
                "this record cannot be compared for convergence and is allowed to proceed",
                kind,
            )
            continue
        # Missing values warn instead of treating an unchanged record as an unkeyed write.
        fields = {
            field: resolved[field].identity_value() if field in resolved else value for field, value in keys.items()
        }
        identities.append((identifier, canonical_identity(fields, kind=kind)))
    return identities


def warn_missing_convergence_key(
    *,
    destination: Any,
    operations: Sequence[PlannedOperation],
    source_adapter: Any = None,
    config: SyncConfig | None = None,
) -> list[IdentityGroup]:
    """Prove create keys, compare loaded source identities and return the identity groups (FR-024, AD044).

    Infrahub creates require cached schemas; an unkeyed create is still refused before any
    write. Records the destination cannot tell apart are no longer refused: each group of
    them is returned, once, for the problem pass to leave out (spec 007 research R6):

    - creates that share a destination uniqueness rule (`destination_identity_collision`)
    - creates that share their human-friendly ID with a distinct loaded source record, and
      operations with a create that the closest destination key merges
      (`identities_merge_in_destination`)

    Groups with the same records are returned once, the first found kept. Updates use
    recorded destination ids; their key warnings stay off the manifest.
    """
    require_infrahub_create_schema(destination=destination, operations=operations)
    schema = getattr(destination, "schema", None)
    if not schema:
        logger.debug("Plan: the destination exposes no schema, so the convergence-key warning is skipped (AD052)")
        return []

    found: list[IdentityGroup] = []
    by_kind = _identity_attributes_by_kind(operations)
    if hasattr(schema, "get"):
        found.extend(destination_identity_collision_groups(schema=schema, operations=operations))
    peers = destination_only_peers(destination, config)
    for kind in sorted(by_kind):
        node = schema.get(kind) if hasattr(schema, "get") else None
        if node is None:
            logger.debug("Plan: the destination schema declares no kind %s; convergence-key guard skipped", kind)
            continue
        of_kind = [operation for operation in operations if operation.kind == kind]
        creates = [operation for operation in of_kind if operation.action == "create"]
        for operation in creates:
            refuse_unkeyed_create(operation, node=node, schemas=schema)

        if creates and getattr(node, "human_friendly_id", None):
            identities = (
                _source_identities(kind=kind, source_adapter=source_adapter, config=config, peers=peers)
                if source_adapter is not None
                else [(op.operation_id, op.identity) for op in of_kind if op.action != "delete"]
            )
            found.extend(source_identity_collision_groups(kind=kind, node=node, creates=creates, identities=identities))

        # A finer identity alone is not a collision: a lone source record can safely
        # create, and updates still use their recorded destination ids.
        found.extend(
            _warn_identity_finer_than_destination_key(kind=kind, node=node, supplied=by_kind[kind], operations=of_kind)
        )

        # Only updates receive the remaining key warnings. Creates were proven
        # above, and deletes are recorded but never executed (ADR 0004).
        updates = [operation for operation in of_kind if operation.action == "update"]
        if not updates:
            continue
        supplied = set.intersection(*(set(operation.identity) for operation in updates))
        readable = ", ".join(sorted(supplied))

        human_friendly_id = getattr(node, "human_friendly_id", None)
        if not human_friendly_id:
            logger.warning(
                "Plan: destination kind %s declares no human-friendly ID, so its updates are keyed by "
                "their recorded destination id alone",
                kind,
            )
        else:
            missing = [component for component in human_friendly_id if _component_field(component) not in supplied]
            if missing:
                logger.warning(
                    "Plan: the plan's identity for destination kind %s (%s) does not supply every "
                    "human-friendly-ID component; missing: %s. Its updates are keyed by their recorded "
                    "destination id, so they still write the object they mean",
                    kind,
                    readable,
                    ", ".join(missing),
                )

        constraints = getattr(node, "uniqueness_constraints", None) or []
        covered = any(
            {_component_field(component) for component in constraint} <= supplied for constraint in constraints
        )
        if not covered:
            logger.warning(
                "Plan: destination kind %s declares no uniqueness constraint covered by the plan's "
                "identity attributes (%s), so a duplicate keyed on them would not be refused at the "
                "destination",
                kind,
                readable,
            )
    return unique_identity_groups(found)


def unique_identity_groups(groups: Sequence[IdentityGroup]) -> list[IdentityGroup]:
    """Return `groups` without a group whose records an earlier group already holds."""
    unique: list[IdentityGroup] = []
    seen: set[frozenset[tuple[str, bytes]]] = set()
    for group in groups:
        member_key = group.member_key()
        if member_key in seen:
            continue
        seen.add(member_key)
        unique.append(group)
    return unique
