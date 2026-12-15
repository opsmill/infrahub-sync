"""The saved-plan checks that need a running Infrahub, on a plan that a registered run made.

**The plan comes from the Sync API.** Until specification 031 this module planned and applied in
the test process, and found the source adapter `netbox` by its name. The source adapters left the
Sync package, and a run finds its source adapter in the registry (decision of 2026-11-29). So the
fixture now registers a bounded sync configuration with the Sync API of a running stack, and the worker of
that stack plans and applies it with the registered NetBox adapter file. The test process resolves
no source adapter; it reads the plan through the Sync API and reads the destination with the
Infrahub SDK.

**What this module still checks, on a keyed slice:**

- the plan that a registered run makes carries a plain create, an update, a delete, and
  reference-bearing creates with both a cardinality-one and a cardinality-many reference (the
  preconditions of the fixture);
- the apply commits every create and every update and applies no delete;
- SC-002: after the apply, each written operation resolves to exactly one destination object,
  and a new plan of the same configuration version holds no create and no update;
- SC-008: the peer sets at the destination match the references of the plan, for peers that
  the plan does not create.

**What it no longer checks, because the instrument needs the apply in the test process.** A
worker in a container runs none of the code that a test patches, so three checks are removed.
Each is a named gap in `dev/specs/031-registered-adapters/handoff.md`:

- SC-001: that an apply calls no extraction and no comparison (patches on `Adapter.diff_from`,
  `Adapter.sync_from` and `DiffSyncMixin.load`);
- SC-003: that a crash injected before or after the write of one chosen operation leaves the
  destination convergent after a new apply (a patch on `InfrahubAdapter.apply_planned_operation`);
- the spy of SC-008 that recorded the query the peer resolver sent. The comparison of the peer
  sets stays, and it covers peers that only a destination query can find.

SC-016's live half, the refusal of an ambiguous peer, is also removed. On a keyed slice it could
not run: every referenced kind declares a uniqueness constraint that the resolver's filters pin,
so the destination refuses a second matching object. `covering_uniqueness_constraint` stays,
because `tests/test_live_fixture_preconditions.py` checks it offline.

The two reasons why an apply in the test process is not possible with a plan of the worker: the
Sync API returns a review document and not the plan files that an apply reads, and an apply
refuses a plan whose recorded destination address differs from its own (the worker names Infrahub
by its Compose service, the test process by a host address).

**The slice.** `BuiltinTag`, `LocationSite`, `LocationRack`, `OrganizationManufacturer`,
`DcimPlatform` and `DcimDeviceType` are seeded, and `DcimDevice` is the kind under test. Every one
of them declares `human_friendly_id: ['name__value']`, so every planned write renders a key the
destination can match. The slice is the **reference closure** of `DcimDevice`. The shape whose
key crosses a relationship is qualified by
`tests/integration/test_infrahub_keyed_write_integration.py`.

**What the stack needs.** A development stack with a local Infrahub that holds the schema
snapshot `tests/data/nightly_schema`, and the local NetBox with the `seed` dataset
(`uv run invoke netbox.seed`): sites `site-a`/`site-b`/`site-c`, racks `rack-site-<x>-<n>`,
devices `dev-01`…`dev-40`, tags `tag-01`…`tag-10`. `ADDED_FILTERS` bounds the run to `site-a`.
The Sync API must hold the stored credentials `netbox-token` and `infrahub-token`, which the
shipped sync configuration names; `invoke dev.infrahub` stores both while the local NetBox runs. See
[Testing tiers](../../dev/guidelines/testing-tiers.md#integration). Then::

    export INFRAHUB_ADDRESS="http://127.0.0.1:8000"
    export INFRAHUB_API_TOKEN="<token>"
    export INFRAHUB_SYNC_API_URL="http://127.0.0.1:8001"
    export INFRAHUB_SYNC_API_TOKEN="<token>"
    export NETBOX_URL="<netbox>"
    export NETBOX_TOKEN="<token>"
    uv run pytest -m integration tests/integration/test_saved_plan_apply_integration.py

`NETBOX_URL` and `NETBOX_TOKEN` are not read for a connection: the worker reads NetBox at
`WORKER_NETBOX_URL` with the stored credential, and Infrahub at `WORKER_INFRAHUB_URL`, the two
addresses of the development stack (`tasks/netbox.py`). The two variables stay required, because
they say that the seeded NetBox exists, and the suites that must skip this module leave them out.

**These tests write to the destination's default branch and do not clean up.** Point them at a
disposable Infrahub.

**One run per destination.** The fixture changes the destination with a canary tag that is named
for the run, and then requires that the plan carries the create, the update and the delete that
its changes imply. A second run against the same instance finds the first run's canary, and the
fixture fails naming the operation it wanted. Reset the instance between runs
(`invoke dev.destroy`, `dev.infrahub`, load the schema snapshot again).

The fixture runs the shipped sync configuration (`examples/netbox_to_infrahub/sync-configuration.yml`) narrowed to the
seven schema-mapping entries of the slice, copied **verbatim** apart from the documented field
removal (`DROPPED_FIELDS`) and the documented source-side bounding filter (`ADDED_FILTERS`).

The plan under test is built in three steps, because three of its properties cannot be arranged
after it exists:

1. a **seed** run applies every kind except `DcimDevice`, so the racks, sites, device types,
   platforms and tags that a device references already exist at the destination *and no
   operation in the plan under test creates them*;
2. the destination is then changed three ways — one unreferenced tag removed, one site's
   description changed, one tag created that the source does not have — so the plan under test
   carries a plain create, an update and a delete;
3. the plan under test is made over all seven entries, which adds the reference-bearing
   `DcimDevice` creates.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml

from infrahub_sync.client import SyncClient
from infrahub_sync.client.errors import RunTerminalError, SyncClientError
from infrahub_sync.client.models import ApplyRunRequest, ConfigMutationRequest, CreateRunRequest
from infrahub_sync.plan.models import PlannedOperation
from tasks.netbox import WORKER_INFRAHUB_URL, WORKER_NETBOX_URL

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from infrahub_sync.client.models import RunResource
    from infrahub_sync.plan.models import RelationshipReference

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
QUALIFIED_CONFIGURATION = REPO_ROOT / "examples" / "netbox_to_infrahub" / "sync-configuration.yml"

DESTINATION_BRANCH = "main"

# The bounded slice of the shipped sync configuration, and the role each kind plays.
TAG_KIND = "BuiltinTag"
SITE_KIND = "LocationSite"
RACK_KIND = "LocationRack"
DEVICE_KIND = "DcimDevice"

# Every kind in the slice declares an all-direct destination human-friendly ID
# (`['name__value']`), which keeps this slice's identities direct and its assertions simple.
# `tests/integration/test_infrahub_keyed_write_integration.py` qualifies the shape whose
# human-friendly ID crosses a relationship.
SEED_KINDS = (
    TAG_KIND,
    SITE_KIND,
    RACK_KIND,
    "OrganizationManufacturer",
    "DcimPlatform",
    "DcimDeviceType",
)
# `DcimDevice` is the kind under test: it is keyed, and it carries both a cardinality-one
# reference (`location`) and a cardinality-many one (`tags`), so the reference-resolution and
# replace-set paths are exercised by a supported kind.
KINDS_UNDER_TEST = (*SEED_KINDS, DEVICE_KIND)

# The first departure from copying the shipped sync configuration verbatim, and why. Every dropped field
# references `IpamIPAddress` or `IpamVLAN`, whose own closures pull in `IpamVRF`,
# `IpamRouteTarget`, `IpamVLANGroup` and many addresses, none of which this module measures.
# Dropping them bounds the live run.
DROPPED_FIELDS: Mapping[str, tuple[str, ...]] = {
    DEVICE_KIND: ("primary_address",),
}

# The second departure, and why (AD091). It has two independent grounds.
#
# **Ground one — size.** The source dataset carries 42 devices across three sites. Bounding to
# one site keeps the live run short while leaving every shape this module measures in scope.
#
# **Ground two — `LocationRack` is not convergent across sites on the shipped sync configuration, and that
# is a separate recorded finding rather than something this fixture may assert away.** Destination
# `LocationRack` declares `human_friendly_id: ['name__value']` — keyed on the rack name **alone**
# — while the configuration's identity for it is `identifiers: ["name", "site"]`. Two racks that
# share a name in different sites would converge onto one destination object whose `site` is
# whichever operation wrote last. Bounding to one site keeps the racks in scope distinctly named,
# which converges. The defect is not fixed here and not hidden.
#
# A filter that stops matching leaves the plan with no operation for the kind under test, which
# is a loud setup error in `live_plan`.
BOUNDING_SITE = "site-a"
ADDED_FILTERS: Mapping[str, tuple[dict[str, Any], ...]] = {
    RACK_KIND: ({"field": "site.slug", "operation": "==", "value": BOUNDING_SITE},),
    DEVICE_KIND: ({"field": "site.slug", "operation": "==", "value": BOUNDING_SITE},),
}

# The environment that opts this module in. Missing any one of them skips.
REQUIRED_ENVIRONMENT = (
    "INFRAHUB_ADDRESS",
    "INFRAHUB_API_TOKEN",
    "INFRAHUB_SYNC_API_URL",
    "INFRAHUB_SYNC_API_TOKEN",
    "NETBOX_URL",
    "NETBOX_TOKEN",
)
REQUEST_TIMEOUT_SECONDS = 30.0
RUN_TIMEOUT_SECONDS = 900.0
POLL_INTERVAL_SECONDS = 3.0

_COMPONENT_SEPARATOR = "__"
_VALUE_SUFFIX = "value"
_UNSUPPLIED = object()


class LivePlanPreconditionError(Exception):
    """A condition the live fixture must establish before any assertion below means anything.

    Raised from a **fixture**, never from a test body, so pytest reports it as a setup error
    naming what could not be established rather than as a test failure. The distinction is
    the point of T074: an unkeyed upsert produces destination duplicates that read exactly
    like a product bug, so the state that would cause them is reported as a broken fixture
    and never as a broken feature.
    """


# ---------------------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------------------


def _env_or_skip() -> dict[str, str]:
    """The live environment, or skip — the pattern of the sibling integration module."""
    values = {name: os.environ.get(name) or "" for name in REQUIRED_ENVIRONMENT}
    missing = [name for name, value in values.items() if not value]
    if missing:
        pytest.skip(
            f"{', '.join(REQUIRED_ENVIRONMENT)} must be set to run the saved-plan apply integration "
            f"tests; missing: {', '.join(missing)}"
        )
    return values


def _destination_client(environment: Mapping[str, str]) -> Any:  # noqa: ANN401 — the SDK client is dynamically typed
    """A sync Infrahub client for reading the destination back, imported lazily."""
    from infrahub_sdk import Config, InfrahubClientSync

    return InfrahubClientSync(
        config=Config(address=environment["INFRAHUB_ADDRESS"], api_token=environment["INFRAHUB_API_TOKEN"])
    )


# ---------------------------------------------------------------------------------------
# The shipped sync configuration, bounded
# ---------------------------------------------------------------------------------------


def _bounded_configuration(
    *,
    name: str,
    kinds: Sequence[str],
    site: str = BOUNDING_SITE,
    destination_settings: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The shipped sync configuration narrowed to `kinds`, with the addresses the worker reaches.

    The retained `schema_mapping` entries are copied **verbatim** apart from `DROPPED_FIELDS`
    and `ADDED_FILTERS`; only `name` and the two `url` settings are rewritten, so the mappings
    under test are the shipped ones rather than a paraphrase. The two stored credential names
    stay as the sync configuration ships them. The name is unique per run, because the Sync API refuses a
    second configuration with a name that exists.

    A dropped field that is not there to drop is a setup error rather than a silent no-op: if
    the shipped sync configuration renames it, the slice quietly stops being bounded and the live run
    pulls in a closure this module never intended to write.

    A bounding filter is **appended** to whatever filters the shipped entry already declares,
    never substituted for them, so the entry keeps every exclusion it ships with (AD091). `site`
    names the site the filters bound the slice to, and `destination_settings` are added to the
    destination's settings (the grouped case of spec 040 sets its write limits there).
    """
    document = yaml.safe_load(QUALIFIED_CONFIGURATION.read_text(encoding="utf-8"))
    configuration = document["configuration"]
    entries = [entry for entry in configuration["schema_mapping"] if entry["name"] in kinds]
    absent = sorted(set(kinds) - {entry["name"] for entry in entries})
    if absent:
        msg = (
            f"The shipped sync configuration at {QUALIFIED_CONFIGURATION} declares no schema-mapping entry for "
            f"{', '.join(absent)}, so the bounded slice this module runs against cannot be built."
        )
        raise LivePlanPreconditionError(msg)
    for entry in entries:
        for field in DROPPED_FIELDS.get(entry["name"], ()):
            retained = [item for item in entry["fields"] if item["name"] != field]
            if len(retained) == len(entry["fields"]):
                msg = (
                    f"The {entry['name']!r} schema-mapping entry declares no field {field!r}, which this module "
                    "drops to bound the live run. The bounding is stale — re-derive DROPPED_FIELDS against the "
                    "shipped sync configuration."
                )
                raise LivePlanPreconditionError(msg)
            entry["fields"] = retained
        added = ADDED_FILTERS.get(entry["name"], ())
        if added:
            entry["filters"] = [*(entry.get("filters") or ()), *({**item, "value": site} for item in added)]
    configuration["name"] = name
    # The addresses that the worker of the development stack reaches, not the host's.
    configuration["source"]["settings"]["url"] = WORKER_NETBOX_URL
    configuration["destination"]["settings"]["url"] = WORKER_INFRAHUB_URL
    configuration["destination"]["settings"].update(destination_settings or {})
    configuration["schema_mapping"] = entries
    return document


# ---------------------------------------------------------------------------------------
# Identity component paths — an independent implementation of AD043 / PD-004
# ---------------------------------------------------------------------------------------
#
# Written here rather than imported from `infrahub_sync.adapters.infrahub`: the precondition
# and the destination read-back are checks *on* the product's path walk and its filter
# spelling, and a check that reuses the implementation it is checking cannot fail when that
# implementation is wrong.


def _component_path(component: str) -> list[str]:
    """The field segments of a schema component path, with a trailing `value` dropped."""
    segments = component.split(_COMPONENT_SEPARATOR)
    if len(segments) > 1 and segments[-1] == _VALUE_SUFFIX:
        segments = segments[:-1]
    return segments


def _identity_path_value(identity: Mapping[str, Any], segments: Sequence[str]) -> Any:  # noqa: ANN401
    """The value a canonical plan identity supplies at `segments`, or `_UNSUPPLIED`.

    Recurses through the nested `{"peer_kind", "identity"}` pair an identity-bearing
    reference is recorded as (AD043), so a **data value** is never split on `__` — only the
    schema path is.
    """
    if not segments:
        return _UNSUPPLIED
    head, rest = segments[0], segments[1:]
    if head not in identity:
        return _UNSUPPLIED
    value = identity[head]
    if not rest:
        return _UNSUPPLIED if value is None else value
    if not isinstance(value, dict) or not isinstance(value.get("identity"), dict):
        return _UNSUPPLIED
    return _identity_path_value(value["identity"], rest)


def _filter_name(component: str) -> str:
    """The GraphQL filter kwarg a component path is queried by (PD-004)."""
    if component.rsplit(_COMPONENT_SEPARATOR, maxsplit=1)[-1] == _VALUE_SUFFIX:
        return component
    return f"{component}{_COMPONENT_SEPARATOR}{_VALUE_SUFFIX}"


def _human_friendly_id(schemas: Mapping[str, Any], kind: str) -> list[str]:
    """The destination kind's declared human-friendly-ID components, possibly empty."""
    node_schema = schemas.get(kind)
    return list(getattr(node_schema, "human_friendly_id", None) or ())


def _uniqueness_constraints(schemas: Mapping[str, Any], kind: str) -> list[list[str]]:
    """The destination kind's declared uniqueness constraints, each a list of component paths.

    Spelled the way the destination schema spells them: an attribute component carries the
    trailing `value` segment (`name__value`) while a relationship component is named on its
    own (`device`), which is why coverage below is decided over **paths** and not over strings.
    """
    node_schema = schemas.get(kind)
    return [list(constraint) for constraint in (getattr(node_schema, "uniqueness_constraints", None) or ())]


def _peer_kind_at(schemas: Mapping[str, Any], kind: str, path: Sequence[str]) -> str | None:
    """The destination kind reached by walking `path` from `kind` through relationships only.

    `None` as soon as a segment names something that is not a relationship of the kind reached
    so far, which is what stops an attribute path being read as a peer.
    """
    current: str | None = kind
    for segment in path:
        node_schema = schemas.get(current) if current is not None else None
        current = next(
            (
                getattr(relationship, "peer", None)
                for relationship in getattr(node_schema, "relationships", None) or ()
                if relationship.name == segment
            ),
            None,
        )
        if current is None:
            return None
    return current


def _pins_one_object(
    schemas: Mapping[str, Any],
    kind: str,
    path: tuple[str, ...],
    queried: set[tuple[str, ...]],
    seen: tuple[str, ...],
) -> bool:
    """Whether a query over `queried` fixes `path` on `kind` to one value or one peer object."""
    if path in queried:
        return True
    depth = len(path)
    nested = {candidate[depth:] for candidate in queried if candidate[:depth] == path and len(candidate) > depth}
    if not nested:
        return False
    peer_kind = _peer_kind_at(schemas, kind, path)
    if peer_kind is None:
        return False
    return _covering_constraint(schemas, peer_kind, nested, seen) is not None


def _covering_constraint(
    schemas: Mapping[str, Any],
    kind: str,
    queried: set[tuple[str, ...]],
    seen: tuple[str, ...] = (),
) -> list[str] | None:
    """The kind's first uniqueness constraint every component of which `queried` pins."""
    if kind in seen:
        # A cyclic reference between two kinds' constraints; nothing further is pinned by it.
        return None
    for constraint in _uniqueness_constraints(schemas, kind):
        if constraint and all(
            _pins_one_object(schemas, kind, tuple(_component_path(component)), queried, (*seen, kind))
            for component in constraint
        ):
            return constraint
    return None


def covering_uniqueness_constraint(
    *,
    destination_schema: Mapping[str, Any],
    kind: str,
    filters: Mapping[str, Any],
) -> list[str] | None:
    """The constraint that makes two objects of `kind` both matching `filters` impossible.

    `None` means this destination schema **admits an ambiguous peer** for that query: no
    declared uniqueness constraint is fully pinned by the components the resolver filters on,
    so a second matching object can be created and the multi-match state SC-016's live half
    measures is seedable. A returned constraint is the one the destination answers the second
    object with (`Violates uniqueness constraint`, HTTP 422), which is what makes a refusal to
    seed a **fact about the schema** rather than an absent environment (AD092).

    A component is pinned when the filters ask for it directly (`name__value`) or, for a
    relationship component named on its own (`device`), when the filters reach through it far
    enough to identify a single peer — decided by applying this same test to the peer kind.
    That recursion is the difference between this check and a prefix match: on a destination
    where device names are not themselves unique, `device__name__value` does **not** pin
    `device`, two interfaces could match, and the ambiguity would be seedable after all.

    Pure — no destination is contacted — so it is exercisable, and is exercised, offline in
    `tests/test_live_fixture_preconditions.py`.

    No fixture of this module calls it any more: SC-016's live half, whose skip it decided, was
    removed when the plan and the apply moved to the worker (spec 031, T112). The function stays
    with its offline cases, so that the check can come back with them.
    """
    return _covering_constraint(destination_schema, kind, {tuple(_component_path(name)) for name in filters})


def _identity_filters(schemas: Mapping[str, Any], kind: str, identity: Mapping[str, Any]) -> dict[str, Any]:
    """The destination query naming exactly the object a plan identity refers to.

    Built from the destination kind's own human-friendly ID, so a component crossing a
    relationship is spelled `<rel>__<attr>__value` and takes its value from the identity's
    nested pair — PD-004's spelling, which is only decidable against a live destination.
    """
    filters: dict[str, Any] = {}
    for component in _human_friendly_id(schemas, kind):
        value = _identity_path_value(identity, _component_path(component))
        if value is _UNSUPPLIED or isinstance(value, (dict, list, tuple)):
            continue
        filters[_filter_name(component)] = value
    if not filters:
        msg = (
            f"No destination filter can be formed for a {kind!r} with identity {dict(identity)!r}: the kind's "
            f"human-friendly ID is {_human_friendly_id(schemas, kind)} and the identity supplies no component "
            "of it as a scalar."
        )
        raise LivePlanPreconditionError(msg)
    return filters


def assert_convergence_key_is_supplied(
    *,
    operations: Sequence[PlannedOperation],
    destination_schema: Mapping[str, Any],
) -> None:
    """T074's precondition: every kind under test is convergently keyed by its own plan identity.

    Two conditions, checked per operation, each raising `LivePlanPreconditionError` naming
    the destination kind and the component that is missing:

    1. the destination kind declares a `human_friendly_id` at all;
    2. the plan's identity supplies **every one of its component paths**, following AD043's
       nesting for a component that crosses a relationship.

    Without both, the convergent upsert goes out unkeyed, the destination accepts a second
    object on the second apply, and the convergence checks fail as though convergence were broken
    when the real fault is a schema the plan cannot key against (FR-024, AD017, V15). That
    reads as a product bug, so it is refused as a fixture error before a single assertion runs.

    Pure — no destination is contacted — so it is exercisable, and is exercised, offline:
    `tests/test_live_fixture_preconditions.py` imports it and runs both refusals and both
    accept paths with no marker and no destination, so the one check that separates "broken
    fixture" from "broken feature" is not itself carried only by the skipped runs it guards.
    """
    for operation in operations:
        node_schema = destination_schema.get(operation.kind)
        if node_schema is None:
            msg = (
                f"The destination schema declares no kind {operation.kind!r}, which operation "
                f"{operation.operation_id!r} plans a {operation.action} for. Missing component: the kind itself."
            )
            raise LivePlanPreconditionError(msg)
        components = _human_friendly_id(destination_schema, operation.kind)
        if not components:
            msg = (
                f"Destination kind {operation.kind!r} declares no 'human_friendly_id', so operation "
                f"{operation.operation_id!r} would be written unkeyed and every re-apply would duplicate it. "
                "Missing component: 'human_friendly_id' — the kind declares none."
            )
            raise LivePlanPreconditionError(msg)
        missing = [
            component
            for component in components
            if _identity_path_value(operation.identity, _component_path(component)) is _UNSUPPLIED
        ]
        if missing:
            msg = (
                f"Destination kind {operation.kind!r}: the plan identity of operation "
                f"{operation.operation_id!r} ({dict(operation.identity)!r}) does not supply every component of "
                f"that kind's human-friendly ID {components}. Missing component(s): {', '.join(missing)}. The "
                "convergent write would be unkeyed and every re-apply would duplicate the object."
            )
            raise LivePlanPreconditionError(msg)


# ---------------------------------------------------------------------------------------
# The plan of a registered run, and reading the destination back
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewedPlan:
    """The plan under test as the Sync API returns it: its run, its checksum and its operations."""

    run_id: str
    checksum: str
    planned: tuple[PlannedOperation, ...]

    def operations(self, kind: str | None = None) -> list[PlannedOperation]:
        """Every operation of the plan, or the ones of one kind."""
        return [operation for operation in self.planned if kind is None or operation.kind == kind]


@dataclass(frozen=True)
class LivePlan:
    """Everything a test in this module needs about the seeded live plan."""

    environment: dict[str, str]
    config_id: str
    registry_version: int
    plan: ReviewedPlan
    client: Any
    sync: SyncClient
    schemas: Mapping[str, Any]


def _matching_node_ids(live: LivePlan, kind: str, identity: Mapping[str, Any]) -> list[str]:
    """Every destination node id matching a plan identity, queried independently of the resolver."""
    filters = _identity_filters(live.schemas, kind, identity)
    return [node.id for node in live.client.filters(kind=kind, populate_store=False, **filters)]


def _resolve_at_most_one(live: LivePlan, kind: str, identity: Mapping[str, Any]) -> str | None:
    """The single destination node for a plan identity, `None` when absent.

    More than one match is the duplicate SC-002 exists to detect, so it fails here naming the
    kind, the identity and the real count rather than being silently reduced to the first.
    """
    node_ids = _matching_node_ids(live, kind, identity)
    assert len(node_ids) <= 1, (
        f"{len(node_ids)} objects of destination kind {kind!r} match the plan identity "
        f"{dict(identity)!r} ({node_ids}). The convergent write duplicated the object."
    )
    return node_ids[0] if node_ids else None


def _resolve_exactly_one(live: LivePlan, kind: str, identity: Mapping[str, Any]) -> str:
    """The single destination node for a plan identity; absent is a failure."""
    node_id = _resolve_at_most_one(live, kind, identity)
    assert node_id is not None, (
        f"No object of destination kind {kind!r} matches the plan identity {dict(identity)!r} at the destination."
    )
    return node_id


def _plan_kinds(live: LivePlan) -> list[str]:
    """The destination kinds the plan holds an operation for."""
    return sorted({operation.kind for operation in live.plan.operations()})


def _counts_by_kind(live: LivePlan) -> dict[str, int]:
    """Destination object counts, scoped to the kinds appearing in the plan."""
    return {kind: live.client.count(kind=kind, branch=DESTINATION_BRANCH) for kind in _plan_kinds(live)}


def _identities_by_operation(live: LivePlan, operations: Sequence[PlannedOperation]) -> dict[str, str | None]:
    """The destination node each operation's identity resolves to, or `None` when absent."""
    return {
        operation.operation_id: _resolve_at_most_one(live, operation.kind, operation.identity)
        for operation in operations
    }


def _observed_peer_ids(node: Any, reference: RelationshipReference) -> set[str]:  # noqa: ANN401 — SDK node
    """The destination's current peer ids for one relationship of one node."""
    manager = getattr(node, reference.field)
    if reference.cardinality == "one":
        return set() if manager is None or manager.id is None else {manager.id}
    return set(manager.peer_ids)


def _observed_peer_sets(live: LivePlan, operations: Sequence[PlannedOperation]) -> dict[tuple[str, str], set[str]]:
    """The destination peer set of every relationship the given operations carry.

    Keyed by `(operation id, relationship field)`; the values are destination node ids. The
    comparison against the plan is made against `_expected_peer_sets`, which resolves each of
    the plan's `(peer kind, peer identity)` pairs through its own query — so the pair set is
    compared unordered, and the kind half of each pair is evidenced by the lookup having been
    issued against that kind.
    """
    observed: dict[tuple[str, str], set[str]] = {}
    for operation in operations:
        references = list(operation.relationships or ())
        if not references:
            continue
        node_id = _resolve_exactly_one(live, operation.kind, operation.identity)
        node = live.client.get(
            kind=operation.kind,
            id=node_id,
            branch=DESTINATION_BRANCH,
            include=[reference.field for reference in references],
        )
        for reference in references:
            observed[operation.operation_id, reference.field] = _observed_peer_ids(node, reference)
    return observed


def _expected_peer_sets(live: LivePlan, operations: Sequence[PlannedOperation]) -> dict[tuple[str, str], set[str]]:
    """The peer set the plan specifies, resolved to destination node ids independently."""
    expected: dict[tuple[str, str], set[str]] = {}
    for operation in operations:
        for reference in operation.relationships or ():
            expected[operation.operation_id, reference.field] = {
                _resolve_exactly_one(live, reference.peer_kind, peer) for peer in reference.peers
            }
    return expected


# ---------------------------------------------------------------------------------------
# Registered runs through the Sync API
# ---------------------------------------------------------------------------------------


def _key() -> str:
    """A fresh idempotency key for each request, so a later run never replays an earlier answer."""
    return f"saved-plan-{uuid.uuid4()}"


def _register(sync: SyncClient, sync_configuration: dict[str, Any], *, role: str) -> tuple[str, int]:
    """Register one bounded sync configuration and return its configuration and version.

    A refusal is a setup error: it means that the stack lacks a stored credential, a registered
    NetBox adapter or a kind of the schema snapshot, and the message of the Sync API names which.
    """
    try:
        registered = sync.register_config(
            ConfigMutationRequest(
                configuration=sync_configuration,
                reason=f"saved-plan integration: register the {role} sync configuration",
            ),
            _key(),
        )
    except SyncClientError as exc:
        msg = f"The Sync API refused the {role} sync configuration, so no plan can be made from it: {exc}"
        raise LivePlanPreconditionError(msg) from exc
    return registered.version.config_id, registered.version.registry_version


def _wait(sync: SyncClient, accepted: RunResource) -> RunResource:
    """Follow one accepted run to its end and return it, whether it succeeded or not."""
    try:
        return sync.wait_for_run(accepted, timeout=RUN_TIMEOUT_SECONDS, poll_interval=POLL_INTERVAL_SECONDS)
    except RunTerminalError:
        return sync.get_run(accepted.run.run_id)


def _plan_run(sync: SyncClient, config_id: str, registry_version: int, *, role: str) -> ReviewedPlan:
    """Make one plan through the Sync API and return it as the API serves it for review.

    The worker of the stack plans with a full read of the destination, which is what lets the
    plan record a delete (FR-015).
    """
    accepted = sync.plan(
        CreateRunRequest(
            operation="plan",
            config_id=config_id,
            registry_version=registry_version,
            branch=DESTINATION_BRANCH,
            reason=f"saved-plan integration: plan the {role} sync configuration",
        ),
        _key(),
    )
    finished = _wait(sync, accepted)
    if finished.run.phase != "planned":
        msg = (
            f"The plan run {finished.run.run_id} of the {role} sync configuration ended in the phase "
            f"{finished.run.phase!r} with the outcome {finished.run.outcome!r}, not 'planned'."
        )
        raise LivePlanPreconditionError(msg)
    review = sync.get_plan(finished.run.run_id)
    if not review.checksum_ok:
        msg = f"The Sync API reports that the checksum of the plan of run {review.run_id} does not hold."
        raise LivePlanPreconditionError(msg)
    return ReviewedPlan(
        run_id=review.run_id,
        checksum=review.checksum,
        planned=tuple(
            PlannedOperation.model_validate(operation.model_dump(mode="json")) for operation in review.operations
        ),
    )


def _seed_the_peer_kinds(sync: SyncClient, suffix: str) -> None:
    """Write every kind a device references, so its peers exist before the plan under test.

    One registered `sync` run of the sync configuration narrowed to `SEED_KINDS`.
    """
    config_id, registry_version = _register(
        sync, _bounded_configuration(name=f"live-apply-seed-{suffix}", kinds=SEED_KINDS), role="seed"
    )
    accepted = sync.sync(
        CreateRunRequest(
            operation="sync",
            config_id=config_id,
            registry_version=registry_version,
            branch=DESTINATION_BRANCH,
            confirm_writes=True,
            reason="saved-plan integration: write the peer kinds",
        ),
        _key(),
    )
    finished = _wait(sync, accepted)
    if finished.run.phase != "applied":
        msg = (
            f"The seed run {finished.run.run_id} ended in the phase {finished.run.phase!r} with the outcome "
            f"{finished.run.outcome!r}, not 'applied', so the peers of the kind under test do not exist."
        )
        raise LivePlanPreconditionError(msg)


def _unreferenced_tag(client: Any, schemas: Mapping[str, Any]) -> Any:  # noqa: ANN401 — SDK client and nodes
    """A destination tag nothing already seeded refers to, so removing it disturbs nothing else.

    Removing a referenced tag would either be refused by the destination or would silently
    unlink it from its holder, and either way the perturbation would stop being the one thing
    it is for: making the plan under test carry a create with no relationship references.
    """
    referenced: set[str] = set()
    for kind in SEED_KINDS:
        node_schema = schemas.get(kind)
        if not any(relationship.name == "tags" for relationship in getattr(node_schema, "relationships", ())):
            continue
        for holder in client.all(kind=kind, branch=DESTINATION_BRANCH, include=["tags"], populate_store=False):
            referenced.update(holder.tags.peer_ids)
    for tag in client.all(kind=TAG_KIND, branch=DESTINATION_BRANCH, populate_store=False):
        if tag.id not in referenced:
            return tag
    msg = (
        "Every destination tag is referenced by something already seeded, so none can be removed to make the "
        "plan under test carry a plain create. Point these tests at a NetBox that holds the `seed` dataset."
    )
    raise LivePlanPreconditionError(msg)


def _perturb_the_destination(client: Any, schemas: Mapping[str, Any], suffix: str) -> dict[str, str]:  # noqa: ANN401
    """Make the plan under test carry a create, an update and a delete.

    Returns the identity names the fixture then asserts the plan actually holds, so a
    perturbation that failed to produce its operation is a setup error rather than a silently
    weaker plan.
    """
    removed = _unreferenced_tag(client, schemas)
    removed_name = removed.name.value
    removed.delete()

    sites = client.all(kind=SITE_KIND, branch=DESTINATION_BRANCH, limit=1, populate_store=False)
    if not sites:
        msg = "The seed run left no LocationSite at the destination, so no update can be planned."
        raise LivePlanPreconditionError(msg)
    site = sites[0]
    site.description.value = f"perturbed-for-apply-integration-{suffix}"
    site.save()

    canary_name = f"plan-apply-delete-canary-{suffix}"
    canary = client.create(
        kind=TAG_KIND,
        branch=DESTINATION_BRANCH,
        data={"name": canary_name, "description": "Absent from the source, so the plan records a delete for it."},
    )
    canary.save()
    return {
        "created_tag_name": removed_name,
        "updated_site_name": site.name.value,
        "delete_canary_name": canary_name,
    }


def _require_operation(plan: ReviewedPlan, *, kind: str, action: str, name: str, role: str) -> PlannedOperation:
    """The plan's `action` on `kind` whose identity name is `name`, or a setup error."""
    for operation in plan.operations(kind=kind):
        if operation.action == action and operation.identity.get("name") == name:
            return operation
    held = sorted("{} {!r}".format(op.action, op.identity.get("name")) for op in plan.operations(kind=kind))
    msg = (
        f"The plan under test holds no {action} of {kind!r} named {name!r}, which this phase needs as {role}. "
        f"It holds: {held}."
    )
    raise LivePlanPreconditionError(msg)


def _referenced_peers_absent_from_the_plan(
    plan: ReviewedPlan,
    operations: Sequence[PlannedOperation],
) -> list[tuple[str, dict[str, Any]]]:
    """Every `(peer kind, peer identity)` the given operations reference that the plan does not create.

    Those are the peers that must already exist at the destination for the plan to apply, so they
    are the only ones a fixture can read back — or perturb — before the apply under test runs.
    """
    planned = {(operation.kind, _identity_key(operation.identity)) for operation in plan.operations()}
    return [
        (reference.peer_kind, dict(peer))
        for operation in operations
        for reference in operation.relationships or ()
        for peer in reference.peers
        if (reference.peer_kind, _identity_key(peer)) not in planned
    ]


def _require_preexisting_peer(plan: ReviewedPlan, operations: Sequence[PlannedOperation]) -> tuple[str, dict[str, Any]]:
    """A referenced peer that pre-exists at the destination and that the plan does not create.

    Load-bearing for the peer-resolution path: with every peer created by the same plan, tier
    ordering fills the resolver's memo and the destination-query path never runs, so its
    absence is a setup error rather than a failing assertion about the product.

    This no longer requires a peer whose destination human-friendly ID **crosses a
    relationship**. That premise is retired for a different reason than it once was: such a
    kind is written like any other now, and this slice simply does not carry one, so the
    criterion is measured on the kinds it does hold.
    """
    candidates = _referenced_peers_absent_from_the_plan(plan, operations)
    if not candidates:
        msg = (
            "Every peer the plan references is also created by the plan, so dependency-tier ordering fills the "
            "resolver's memo and the destination-query path is never exercised. The seed phase was supposed to "
            "leave at least one referenced peer at the destination and out of the plan."
        )
        raise LivePlanPreconditionError(msg)
    return candidates[0]


def _identity_key(identity: Mapping[str, Any]) -> str:
    """A comparable rendering of a canonical identity, for set membership."""
    return repr(sorted(identity.items()))


@pytest.fixture(scope="module")
def live_plan() -> Iterator[LivePlan]:
    """T074 — the shared fixture: the plan of a registered run, and its preconditions.

    Module-scoped because seeding it reads NetBox twice, and because the Sync API applies one
    plan once: every test below reads the same plan and the same apply.

    Before yielding, the plan is checked against `assert_convergence_key_is_supplied` and
    against the shape every test depends on. Both raise `LivePlanPreconditionError`, so a
    destination whose schema cannot key the plan is reported as a fixture error naming the
    kind and the missing component — never as a test failure (FR-024, AD017, V15).
    """
    environment = _env_or_skip()
    suffix = uuid.uuid4().hex[:8]
    client = _destination_client(environment)
    schemas = client.schema.all(branch=DESTINATION_BRANCH)

    with SyncClient(
        environment["INFRAHUB_SYNC_API_URL"], environment["INFRAHUB_SYNC_API_TOKEN"], timeout=REQUEST_TIMEOUT_SECONDS
    ) as sync:
        _seed_the_peer_kinds(sync, suffix)
        perturbations = _perturb_the_destination(client, schemas, suffix)

        config_id, registry_version = _register(
            sync, _bounded_configuration(name=f"live-apply-{suffix}", kinds=KINDS_UNDER_TEST), role="plan under test"
        )
        plan = _plan_run(sync, config_id, registry_version, role="plan under test")

        assert_convergence_key_is_supplied(operations=plan.operations(), destination_schema=schemas)
        _require_operation(
            plan, kind=TAG_KIND, action="create", name=perturbations["created_tag_name"], role="the plain create"
        )
        _require_operation(
            plan, kind=SITE_KIND, action="update", name=perturbations["updated_site_name"], role="the update"
        )
        _require_operation(
            plan, kind=TAG_KIND, action="delete", name=perturbations["delete_canary_name"], role="the delete"
        )
        # Non-vacuity: the kind under test must actually be in the plan, carrying both a
        # cardinality-one reference and a cardinality-many one. A bounding filter that stops
        # matching, or a mapping that drops a reference, would otherwise leave every assertion
        # below true of an empty set.
        device_operations = [operation for operation in plan.operations(kind=DEVICE_KIND) if operation.relationships]
        if not device_operations:
            msg = (
                f"The plan under test holds no reference-bearing operation on {DEVICE_KIND!r}, so the "
                f"reference-resolution and replace-set paths would measure nothing. The slice is bounded to "
                f"site {BOUNDING_SITE!r} (ADDED_FILTERS); if the shipped sync configuration or the source data no "
                "longer carries devices there, re-derive the bounding against them."
            )
            raise LivePlanPreconditionError(msg)
        cardinalities = {
            reference.cardinality for operation in device_operations for reference in operation.relationships or ()
        }
        if cardinalities != {"one", "many"}:
            msg = (
                f"The {DEVICE_KIND!r} operations carry reference cardinalities {sorted(cardinalities)}, not both "
                "'one' and 'many'. The cardinality-one path (peer resolution) and the cardinality-many path "
                "(peer-set replacement) are different code, and one of them would go unmeasured."
            )
            raise LivePlanPreconditionError(msg)
        # A referenced peer that the plan does not create: only a query of the destination can
        # find it during the apply, which is what the peer-set comparison below then covers.
        _require_preexisting_peer(plan, device_operations)

        yield LivePlan(
            environment=environment,
            config_id=config_id,
            registry_version=registry_version,
            plan=plan,
            client=client,
            sync=sync,
            schemas=schemas,
        )


@pytest.fixture(scope="module")
def applied_run(live_plan: LivePlan) -> RunResource:
    """Apply the plan under test once, through the Sync API, and return the run as it ended.

    Module-scoped: the Sync API applies one plan once. Nothing is asserted here, so that an
    apply that fails is reported by the tests below as a failure and not as a setup error.
    """
    accepted = live_plan.sync.apply(
        live_plan.plan.run_id,
        ApplyRunRequest(
            expected_checksum=live_plan.plan.checksum,
            confirm_writes=True,
            branch=DESTINATION_BRANCH,
            reason="saved-plan integration: apply the plan under test",
        ),
        _key(),
    )
    return _wait(live_plan.sync, accepted)


def _require_applied(applied: RunResource) -> None:
    """Fail when the apply of the plan under test did not end applied."""
    assert applied.run.phase == "applied", (
        f"The apply of run {applied.run.run_id} ended in the phase {applied.run.phase!r} with the outcome "
        f"{applied.run.outcome!r}, not 'applied'."
    )


# ---------------------------------------------------------------------------------------
# The apply commits every write and applies no delete
# ---------------------------------------------------------------------------------------


def test_the_apply_commits_every_create_and_update_and_applies_no_delete(
    live_plan: LivePlan, applied_run: RunResource
) -> None:
    """Every create and every update of the plan is committed, and the recorded delete is not applied.

    What is left of SC-001 and of SC-007's live half. That the apply calls no extraction and no
    comparison is no longer checked: the worker runs in a container, and the patches that
    proved it need the apply in the test process.
    """
    _require_applied(applied_run)
    writes = [operation for operation in live_plan.plan.operations() if operation.action != "delete"]
    deletes = [operation for operation in live_plan.plan.operations() if operation.action == "delete"]
    assert writes, "The plan under test holds no create and no update."
    assert deletes, "The plan under test holds no delete."

    # The run reports each operation that the apply passed, a recorded delete included, so the
    # count of a kind is at least its creates and updates. What reached the destination is read
    # from the destination below.
    progress = applied_run.apply_progress
    assert progress is not None, f"The run {applied_run.run.run_id} reports no apply progress."
    assert all(entry.uncertain == 0 and entry.not_reached == 0 for entry in progress.by_kind), progress.by_kind
    committed = {entry.kind: entry.committed for entry in progress.by_kind}
    for kind in _plan_kinds(live_plan):
        written = sum(1 for operation in writes if operation.kind == kind)
        assert committed.get(kind, 0) >= written, (
            f"The run reports {committed.get(kind, 0)} committed operations of {kind!r}; the plan holds {written} "
            "creates and updates of that kind."
        )

    unresolved = sorted(
        operation_id for operation_id, node_id in _identities_by_operation(live_plan, writes).items() if node_id is None
    )
    assert not unresolved, f"These written operations left no object at the destination: {unresolved}."
    still_there = sorted(
        operation_id for operation_id, node_id in _identities_by_operation(live_plan, deletes).items() if node_id
    )
    assert still_there == sorted(operation.operation_id for operation in deletes), (
        "An apply does not execute a delete, so every object that the plan records a delete for must still exist. "
        f"Still at the destination: {still_there}."
    )


# ---------------------------------------------------------------------------------------
# T076 — SC-002: the apply is convergent
# ---------------------------------------------------------------------------------------


def test_a_new_plan_after_the_apply_holds_no_create_and_no_update(
    live_plan: LivePlan, applied_run: RunResource
) -> None:
    """SC-002: one object for each identity, and nothing left to write for the same source.

    Before specification 031 this test applied the same plan twice in the test process. The
    Sync API applies one plan once (a second apply of the same run is refused with
    `run-execution-conflict`), so convergence is now read from a second plan of the same
    configuration version: after the apply it must hold no create and no update. The delete
    that an apply does not execute is still recorded.
    """
    _require_applied(applied_run)
    writes = [operation for operation in live_plan.plan.operations() if operation.action != "delete"]
    counts = _counts_by_kind(live_plan)
    # `_identities_by_operation` fails when one identity matches more than one object.
    identities = _identities_by_operation(live_plan, writes)
    unresolved = sorted(operation_id for operation_id, node_id in identities.items() if node_id is None)
    assert not unresolved, f"These operations left no object at the destination after the apply: {unresolved}."

    again = _plan_run(live_plan.sync, live_plan.config_id, live_plan.registry_version, role="plan under test, again")

    remaining = sorted(
        f"{operation.action} {operation.kind} {operation.identity.get('name')!r}"
        for operation in again.operations()
        if operation.action != "delete"
    )
    assert remaining == [], (
        f"A new plan of the same configuration version, made after the apply, still holds writes: {remaining}. "
        "The apply did not converge the destination on the source."
    )
    assert _counts_by_kind(live_plan) == counts
    assert _identities_by_operation(live_plan, writes) == identities


# ---------------------------------------------------------------------------------------
# T079 — SC-008: the destination's peer sets match the plan's references
# ---------------------------------------------------------------------------------------


def test_reference_peer_sets_match_the_plan(live_plan: LivePlan, applied_run: RunResource) -> None:
    """Peer sets compared as unordered `(peer kind, peer identity)` pairs (AD043).

    The fixture requires a referenced peer that the plan does not create. During the apply the
    worker can find such a peer only by a query of the destination, so a matching peer set for
    it shows that the query path of the peer resolver worked. The spy that recorded the query
    itself is gone: it patched the client in the test process, and the apply now runs in the
    worker.

    **SC-008's relationship-crossing arm is not measured here.** This slice carries no peer
    whose destination human-friendly ID crosses a relationship;
    `tests/integration/test_infrahub_keyed_write_integration.py` writes that shape live and
    resolves a peer through the nested filter.
    """
    _require_applied(applied_run)
    operations = [operation for operation in live_plan.plan.operations(kind=DEVICE_KIND) if operation.relationships]
    assert operations, f"The plan holds no reference-bearing {DEVICE_KIND} operation."
    preexisting = _referenced_peers_absent_from_the_plan(live_plan.plan, operations)
    assert preexisting, "Every peer that the plan references is also created by the plan."

    observed = _observed_peer_sets(live_plan, operations)
    expected = _expected_peer_sets(live_plan, operations)
    assert observed == expected, (
        "The destination's peer sets do not match the plan's reference lists as unordered sets of "
        f"(peer kind, peer identity) pairs. Observed {observed}, expected {expected}."
    )


# ---------------------------------------------------------------------------------------
# Spec 040 (T016) — a grouped apply at 20 operations per group and 5 groups in flight
# ---------------------------------------------------------------------------------------

GROUPED_SITE = "site-b"
GROUPED_LIMITS = {"write_batch_size": 20, "write_concurrency": 5}


def _grouped_apply_line(sync: SyncClient, run_id: str) -> str:
    """The line the grouped apply logs at its end (spec 040 FR-024a), from the apply stage of the run."""
    lines: list[str] = []
    offset = 0
    while True:
        page = sync.read_run_logs(run_id, stage="apply", offset=offset)
        lines.extend(line.message for line in page.items)
        offset += len(page.items)
        if not page.has_more or not page.items:
            break
    ends = [line for line in lines if line.startswith("Grouped apply finished")]
    assert len(ends) == 1, f"The apply stage of run {run_id} logged {len(ends)} grouped-apply lines, not 1."
    return ends[0]


def test_a_grouped_apply_at_twenty_and_five_writes_each_node_once_with_the_plans_peers(
    live_plan: LivePlan, applied_run: RunResource
) -> None:
    """Spec 040 (T016): the slice of another site, planned and applied with 20 and 5.

    Runs after the apply of the plan under test, so the peer kinds of `site-a` exist and the
    plan of `site-b` creates its site, its racks and its devices: two tiers, more than one group,
    and devices that refer to racks written by an earlier group. After the apply, each create and
    update resolves to exactly one node, the devices hold the plan's peers, a new plan holds no
    create and no update, and the apply stage logged groups of the configured size.
    """
    _require_applied(applied_run)
    config_id, registry_version = _register(
        live_plan.sync,
        _bounded_configuration(
            name=f"live-apply-grouped-{uuid.uuid4().hex[:8]}",
            kinds=KINDS_UNDER_TEST,
            site=GROUPED_SITE,
            destination_settings=GROUPED_LIMITS,
        ),
        role="grouped",
    )
    plan = _plan_run(live_plan.sync, config_id, registry_version, role="grouped")
    writes = [operation for operation in plan.operations() if operation.action != "delete"]
    device_creates = [operation for operation in plan.operations(kind=DEVICE_KIND) if operation.action == "create"]
    tiers = {operation.tier for operation in writes}
    assert len(tiers) > 1, (
        f"The plan of {GROUPED_SITE!r} writes only the tiers {sorted(tiers)}; a group closes at a change of "
        "tier, so a grouped case needs two tiers or more to send more than one group."
    )
    assert device_creates, f"The plan of {GROUPED_SITE!r} creates no {DEVICE_KIND}."

    applied = _wait(
        live_plan.sync,
        live_plan.sync.apply(
            plan.run_id,
            ApplyRunRequest(
                expected_checksum=plan.checksum,
                confirm_writes=True,
                branch=DESTINATION_BRANCH,
                reason="saved-plan integration: apply the grouped plan",
            ),
            _key(),
        ),
    )
    _require_applied(applied)

    grouped = LivePlan(
        environment=live_plan.environment,
        config_id=config_id,
        registry_version=registry_version,
        plan=plan,
        client=live_plan.client,
        sync=live_plan.sync,
        schemas=live_plan.schemas,
    )
    identities = _identities_by_operation(grouped, writes)
    unresolved = sorted(operation_id for operation_id, node_id in identities.items() if node_id is None)
    assert not unresolved, f"These operations of the grouped apply left no node at the destination: {unresolved}."
    with_references = [operation for operation in device_creates if operation.relationships]
    assert _observed_peer_sets(grouped, with_references) == _expected_peer_sets(grouped, with_references)

    line = _grouped_apply_line(live_plan.sync, plan.run_id)
    assert "batch_size=20" in line
    assert "concurrency=5" in line
    assert f"applied={len(writes)}" in line
    groups_sent = int(line.split("groups_sent=")[1].split()[0])
    assert 1 < groups_sent < len(writes), line

    again = _plan_run(live_plan.sync, config_id, registry_version, role="grouped, again")
    remaining = sorted(
        f"{operation.action} {operation.kind} {operation.identity.get('name')!r}"
        for operation in again.operations()
        if operation.action != "delete"
    )
    assert remaining == [], f"A new plan after the grouped apply still holds writes: {remaining}."
