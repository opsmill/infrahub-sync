from __future__ import annotations

import ipaddress
import json
import os
import random
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import lru_cache
from inspect import signature
from typing import TYPE_CHECKING, Any, TypeAlias

import httpx
import structlog
from diffsync import Adapter, DiffSyncModel
from diffsync.exceptions import ObjectAlreadyExists, ObjectNotFound
from infrahub_sdk import (
    Config,
    InfrahubClientSync,
)
from infrahub_sdk import exceptions as sdk_exceptions
from infrahub_sdk.exceptions import (
    AuthenticationError,
    GraphQLError,
    NodeNotFoundError,
    SchemaNotFoundError,
    URLNotFoundError,
)
from infrahub_sdk.exceptions import Error as InfrahubSDKError
from infrahub_sdk.graphql.renderers import render_input_block, render_query_block, render_variables_to_string
from infrahub_sdk.schema.main import GenericSchemaAPI, NodeSchemaAPI, RelationshipSchemaAPI
from infrahub_sdk.types import Order
from infrahub_sdk.utils import decode_json
from packaging.version import InvalidVersion, Version

from infrahub_sync import (
    DiffSyncMixin,
    DiffSyncModelMixin,
    SchemaMappingModel,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.configuration.capabilities import INFRAHUB_PAGINATION_SIZE
from infrahub_sync.configuration.credentials import (
    is_registered_context,
    pin_infrahub_sdk_authority,
    select_runtime_credential,
)
from infrahub_sync.configuration.infrahub_lineage import (
    InfrahubLineageSettings,
    NamedLineageNode,
    parse_infrahub_lineage_settings,
)
from infrahub_sync.configuration.infrahub_write_settings import (
    SDK_RATE_LIMIT_BACKOFF_BASE,
    infrahub_backoff_max_setting,
    infrahub_bool_setting,
    infrahub_non_negative_int_setting,
    infrahub_positive_int_setting,
    infrahub_positive_number_setting,
)
from infrahub_sync.generator import has_field
from infrahub_sync.infrahub_errors import MAX_REJECTED_WRITE_MESSAGE, classify_infrahub_error, quotable_text
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.plan.destination_check import DestinationNode, PlannedNodeRead, comparable_value, decimal_value
from infrahub_sync.plan.errors import (
    ImportAccountMismatchError,
    NamedLineageNodeNotFoundError,
    NullRelationshipValueError,
    PeerAmbiguousError,
    PeerNotFoundError,
    PlanLineageMissingError,
    ReviewedPayloadFieldMissingError,
    SkippedDeleteOperation,
    StaleDestinationIdError,
    UnaccountedIdentityComponentError,
    UnkeyedCreateRefusedError,
    WriteRequestShedError,
)
from infrahub_sync.plan.identity import canonical_identity
from infrahub_sync.plan.keying import (
    first_complete_key,
    is_usable_component_value,
    refuse_unkeyed_create_coverage,
    writable_convergence_reason,
)
from infrahub_sync.plan.last_changes import NOT_RECORDED, LastChange
from infrahub_sync.plan.models import (
    DestinationBindingRecord,
    LineageAccountRecord,
    LineageNodeRecord,
    PlanLineageRecord,
    PlanManifest,
    RecordedAccountRecord,
)
from infrahub_sync.plan.write_surface import ExistingNode, GroupOutcome, PreparedWrite, Refusal, WriteGroupLimits

logger = structlog.get_logger(__name__)

# SDK 1.24 added exact field selection. Older SDKs retain the additive query.
_SDK_SUPPORTS_ONLY = "only" in signature(InfrahubClientSync.all).parameters
# A parallel read fetches the pages of a kind at the same time, at most `max_concurrent_execution`
# at once (the SDK default is 5).
_SDK_SUPPORTS_PARALLEL = "parallel" in signature(InfrahubClientSync.all).parameters


def resolved_endpoint(settings: Mapping[str, Any], branch: str | None) -> tuple[str | None, str | None]:
    """The effective `(url, branch)` this adapter connects with — env vars before settings.

    One resolution for both consumers: the SDK client's construction and the plan's
    destination binding. The environment-over-settings precedence is
    the whole point of recording the *effective* values — the config-version digest covers
    the parsed YAML only, and the repo's own guidance keeps credentials and addresses in
    environment variables, exactly where that digest is blind.
    """
    url = select_runtime_credential(settings, "url", ("INFRAHUB_ADDRESS", "INFRAHUB_URL"))
    return url, settings.get("branch") or branch


def infrahub_sdk_config(
    settings: Mapping[str, Any],
    *,
    url: str,
    token: str,
    branch: str,
    default_rate_limit_max_retries: int | None = None,
) -> dict[str, Any]:
    """The Infrahub SDK `Config` fields of a client of this destination, with `branch` as its default.

    The destination adapter and the branch review operations of a scheduled run
    (`infrahub_sync.service.branch_review`) build their clients from it, so both read the same
    address, token and TLS setting. `default_rate_limit_max_retries` is the number of resends
    after HTTP 429 when neither the setting nor the SDK's environment variable gives one: the
    destination adapter passes 30; `None` keeps the SDK's default, as the branch review does.
    """
    sdk_config: dict[str, Any] = {
        "address": url,
        "timeout": 60,
        "api_token": token,
        "default_branch": branch,
        "default_branch_from_git": False,
    }
    verify_ssl = settings.get("verify_ssl")
    if verify_ssl is not None:
        sdk_config["tls_insecure"] = not verify_ssl
    sdk_config.update(_page_read_config(settings))
    sdk_config.update(_rate_limit_config(settings, default_max_retries=default_rate_limit_max_retries))
    if is_registered_context(settings):
        # Direct use keeps the SDK's `INFRAHUB_*` fallbacks; a registered sync configuration does not.
        sdk_config = pin_infrahub_sdk_authority(sdk_config)
    return sdk_config


def _page_read_config(settings: Mapping[str, Any]) -> dict[str, int]:
    """Return the SDK configuration of the page size and of the number of pages read at the same time.

    A setting takes precedence over the SDK's environment variable (INFRAHUB_PAGINATION_SIZE,
    INFRAHUB_MAX_CONCURRENT_EXECUTION), which takes precedence over the default: a page size of
    500, and the SDK's concurrency of 5. An empty INFRAHUB_PAGINATION_SIZE is left for the SDK
    to refuse. A registered sync configuration's address and credentials do not follow this rule: no
    environment variable replaces them.

    Raises:
        ValueError: a setting is not an integer of at least 1.
    """
    config: dict[str, int] = {}
    pagination_size = infrahub_positive_int_setting("pagination_size", settings.get("pagination_size"))
    if pagination_size is not None:
        config["pagination_size"] = pagination_size
    # The SDK reads its variables in any letter case (pydantic settings, `case_sensitive=False`).
    elif not any(name.upper() == "INFRAHUB_PAGINATION_SIZE" for name in os.environ):
        config["pagination_size"] = INFRAHUB_PAGINATION_SIZE
    concurrency = infrahub_positive_int_setting("max_concurrent_execution", settings.get("max_concurrent_execution"))
    if concurrency is not None:
        config["max_concurrent_execution"] = concurrency
    return config


def _rate_limit_config(settings: Mapping[str, Any], *, default_max_retries: int | None) -> dict[str, Any]:
    """Return the SDK configuration of the resend after HTTP 429 (spec 039, research R11).

    The SDK's resend applies these values to the reads; the adapter's own resend of group
    requests applies the same settings (`_shed_resend_policy`). An absent setting is left to the
    SDK, which reads its `INFRAHUB_*` environment variable, then its default. The one exception
    is `rate_limit_max_retries`: when neither the setting nor `INFRAHUB_RATE_LIMIT_MAX_RETRIES`
    is set, `default_max_retries` applies, if given. `retry_on_failure` is not set and stays
    false: a group of creates sent again after a timeout could create nodes twice.

    Raises:
        ValueError: a setting is refused as registration refuses it.
    """
    config: dict[str, Any] = {}
    enabled = infrahub_bool_setting("rate_limit_retry_enabled", settings.get("rate_limit_retry_enabled"))
    if enabled is not None:
        config["rate_limit_retry_enabled"] = enabled
    max_retries = infrahub_non_negative_int_setting("rate_limit_max_retries", settings.get("rate_limit_max_retries"))
    if max_retries is not None:
        config["rate_limit_max_retries"] = max_retries
    elif default_max_retries is not None and _sdk_environment_value(_MAX_RETRIES_VARIABLE) is None:
        config["rate_limit_max_retries"] = default_max_retries
    base = infrahub_positive_number_setting("rate_limit_backoff_base", settings.get("rate_limit_backoff_base"))
    if base is not None:
        config["rate_limit_backoff_base"] = base
    maximum = infrahub_backoff_max_setting(settings.get("rate_limit_backoff_max"), base)
    if maximum is not None:
        config["rate_limit_backoff_max"] = maximum
    return config


def _sdk_environment_value(name: str) -> str | None:
    """The value of the SDK's environment variable `name`, read in any letter case as the SDK reads it."""
    wanted = name.upper()
    return next((value for key, value in os.environ.items() if key.upper() == wanted), None)


# The write limits of a grouped apply when the settings are absent: 20 writes in one request and 5
# requests at a time, the product owner's decision of 2026-12-15 (spec 039, T047).
DEFAULT_WRITE_BATCH_SIZE = 20
DEFAULT_WRITE_CONCURRENCY = 5
_WRITE_GROUP_SETTINGS = ("write_batch_size", "write_concurrency")
# The settings of the adapter's own resend of a write request after a shed HTTP 429, and their
# defaults (spec 039, research R8, R11): the SDK's defaults, except 30 resends, as #485 set.
_RATE_LIMIT_SETTINGS = (
    "rate_limit_retry_enabled",
    "rate_limit_max_retries",
    "rate_limit_backoff_base",
    "rate_limit_backoff_max",
)
DEFAULT_RATE_LIMIT_MAX_RETRIES = 30
# The SDK's environment variable of the number of resends, which wins over the default of 30.
_MAX_RETRIES_VARIABLE = "INFRAHUB_RATE_LIMIT_MAX_RETRIES"
_DEFAULT_RATE_LIMIT_BACKOFF_MAX = 60.0
# The header and value Infrahub's admission layer writes on an HTTP 429 answer it sends before any
# handler runs (research R8). Only such an answer proves the request wrote nothing.
_ADMISSION_HEADER = "X-Infrahub-Admission"
_ADMISSION_SHED = "shed"
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_OK = 200
_HTTP_UNAUTHORIZED = 401
_HTTP_FORBIDDEN = 403
# The tracker of a group request (research R4).
_GROUP_TRACKER = "mutation-planned-group"
# The resend of one write after a transient database error, the product owner's decision of
# 2026-12-15 (spec 039, research R1). Infrahub answers such an alias with `UNDEFINED_ERROR` and the
# driver's message of the Neo4j error, without its code (`graphql/error_formatter.py`, at 1.11.9 and
# 1.12.5). So the error is known by its exact message: only the messages that a server log tied to a
# `Neo.TransientError.*` code are listed here. A write is sent again at most
# `TRANSIENT_RESEND_LIMIT` times, after a wait of at most the matching entry of
# `_TRANSIENT_RESEND_WAITS`.
_TRANSIENT_DATABASE_MESSAGES = frozenset(
    {
        # Neo.TransientError.Transaction.Outdated, GQL status 50N27 (the Infrahub server log of run
        # 20261215T0414-f403dae8).
        "The transaction read outdated data and cannot be recovered due to concurrent data modification. "
        "Retry the transaction.",
    }
)
_UNDEFINED_ERROR_CODE = "UNDEFINED_ERROR"
TRANSIENT_RESEND_LIMIT = 3
_TRANSIENT_RESEND_WAITS = (0.5, 1.0, 2.0)
# The kinds after whose committed write Infrahub reads the database again in the same mutation: a
# group's member events read its ancestors, and a thread's events read its proposed change
# (`events/generator.py`, `groups/parsers.py`). An error of such a write does not prove that it wrote
# nothing, so it is not sent again; nor is a write that sets profiles, which Infrahub applies in a
# second write after the first transaction (`core/node/create.py`), nor a write that allocates from
# a resource pool, whose allocation this reading did not follow.
_REREAD_AFTER_COMMIT_KINDS = frozenset({"CoreGroup", "CoreThread"})
_PROFILES_RELATIONSHIP = "profiles"
# Guards the lazy build of the client of mutation requests, which a worker thread may reach.
_MUTATION_CLIENT_LOCK = threading.Lock()


# GraphQL filter kwarg for timestamp-based incremental queries.
# Verified against a live Infrahub via __type introspection — every node
# exposes the metadata-prefixed `node_metadata__updated_at__after` arg.
# Adjust if the server renames this field.
_TIMESTAMP_FILTER_KW = "node_metadata__updated_at__after"

# One page of the node ids of a kind: the id of each node and the number of nodes, nothing else
# (`InfrahubAdapter.list_existing_local_ids`). The kind's GraphQL field has the kind's name.
_NODE_IDS_QUERY = "query ($offset: Int, $limit: Int) {{ {kind}(offset: $offset, limit: $limit) {{ count edges {{ node {{ id }} }} }} }}"
# The nodes of a kind among a page of ids, the id of each node only
# (`InfrahubAdapter.confirm_missing_local_ids`). `ids` is a JSON list of strings, which is
# also a GraphQL list of strings.
_NODE_IDS_CONFIRM_QUERY = "query {{ {kind}(ids: {ids}, limit: {limit}) {{ edges {{ node {{ id }} }} }} }}"

# The creator Infrahub records in the node metadata of a node it creates itself, such as the
# `IpamNamespace` named `default` of every branch (spec 019 research R2, probe of T001).
INFRAHUB_SYSTEM_ACCOUNT_ID = "__system__"

INFRAHUB_BUILTIN_NODE_KINDS: frozenset[str] = frozenset({"IpamNamespace"})
"""The kinds of the nodes that Infrahub creates itself in a branch (ADR 0047, research R2).

The creator `__system__` alone does not mark a node as built in. Infrahub 1.11.9 also records
`__system__` as the creator of IPAM nodes that a sync imported, such as the `IpamPrefix`,
`IpamIPAddress` and `IpamAggregate` nodes of a NetBox import
(`dev/specs/archive/009-import-lineage/opsmill-implement-report.md`). A plan must keep the delete
of such a node when the source deletes it, so a node counts as built in only when its creator is
`__system__` and its kind is listed here. The probe of a new Infrahub 1.11.9 branch found one
such node, the `IpamNamespace` named `default`
(`tests/data/infrahub_builtin_nodes/infrahub-1.11.9.json`). Add a kind only when a probe of a
new branch finds a node of that kind.
"""

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, MutableMapping, Sequence

    from infrahub_sdk.node import InfrahubNodeSync, RelatedNodeSync, RelationshipManagerSync
    from infrahub_sdk.node.property import NodeProperty
    from infrahub_sdk.schema import MainSchemaTypesAPI
    from infrahub_sdk.store import NodeStoreSync

    from infrahub_sync.plan.models import PlannedOperation, RelationshipReference
    from infrahub_sync.plan.peer_resolver import PeerResolver as PeerResolverProtocol

    # The attributes and the relationships (with each peer's schema) the configuration maps for
    # one node kind, as `InfrahubAdapter._mapped_fields` returns them.
    MappedFields: TypeAlias = tuple[list[str], list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]]]


def _node_has_complete_attributes(node: InfrahubNodeSync, node_schema: MainSchemaTypesAPI) -> bool:
    """Check if a node has all its non-optional attributes populated."""
    for attr_schema in node_schema.attributes:
        if attr_schema.optional:
            continue
        attr = getattr(node, attr_schema.name, None)
        if attr is None or not getattr(attr, "is_loaded", True) or attr.value is None:
            return False
    return True


def identifier_and_attribute_fields(model: type[DiffSyncModel]) -> list[str]:
    """Return the DiffSync model's identifiers followed by its attributes, without duplicates."""
    return list(dict.fromkeys([*model._identifiers, *model._attributes]))


def _field_selection(schema: MainSchemaTypesAPI | None, fields: list[str]) -> dict[str, Any]:
    """Use exact selection for concrete SDK schemas with every requested field."""
    if (
        _SDK_SUPPORTS_ONLY
        and isinstance(schema, NodeSchemaAPI)
        and set(fields).issubset([*schema.attribute_names, *schema.relationship_names])
    ):
        return {"only": fields}
    return {"include": fields}


def resolve_peer_node(
    key: str,
    rel_schema: RelationshipSchemaAPI,
    peer_schema: MainSchemaTypesAPI,
    store: NodeStoreSync,
    client: InfrahubClientSync | None = None,
    fallback: bool | None = False,
    schemas: Mapping[str, MainSchemaTypesAPI] | None = None,
) -> InfrahubNodeSync | None:
    """
    Resolve a peer node given a key.

    Resolution logic:
      - If peer_schema is not a GenericSchemaAPI, try fetching the node from the store using rel_schema.peer.
      - If it is a GenericSchemaAPI, iterate over its `used_by` list and return the first matching node.
      - If not found and fallback is enabled, use the client to fetch the node.
      - If node is found but has incomplete attributes, re-fetch from Infrahub.

    `schemas` is the caller's already-loaded kind-to-schema mapping and the only schema
    source this function consults. Completeness is judged against the peer's own kind; a
    kind absent from `schemas` leaves the stored peer as it is, so resolving a peer issues
    no schema request.

    Returns the found peer node or None.
    """
    peer_node = None
    if not isinstance(peer_schema, GenericSchemaAPI):
        peer_node = store.get(key=key, kind=rel_schema.peer, raise_when_missing=False)
    else:
        # One lookup without a kind finds the peer under its own kind. Each lookup that
        # misses builds and catches SDK exceptions, so trying every kind that implements the
        # generic, as the loop below does, costs much more per peer for a generic such as
        # CoreNode. The loop runs only when this lookup finds no implementing kind.
        peer_node = store.get(key=key, raise_when_missing=False)
        if peer_node is not None and peer_node.get_kind() not in peer_schema.used_by:
            peer_node = None
        if peer_node is None:
            for used_by in peer_schema.used_by:
                peer_node = store.get(key=key, kind=used_by, raise_when_missing=False)
                if peer_node and peer_node.get_kind() == used_by:
                    break

    # Check if the node from store has incomplete attributes and needs re-fetching
    if peer_node and fallback and client and schemas is not None:
        peer_node_schema = schemas.get(peer_node.get_kind())
        if peer_node_schema is not None and not _node_has_complete_attributes(peer_node, peer_node_schema):
            peer_node = client.get(id=key, kind=peer_node.get_kind(), populate_store=True)

    if not peer_node and fallback and client is not None:
        logger.warning("Unable to find %s [%s] in Store - Fallback to Infrahub", rel_schema.peer, key)
        peer_node = client.get(id=key, kind=rel_schema.peer, populate_store=True)
        if not peer_node:
            logger.warning("Unable to find %s [%s] - Ignored", rel_schema.peer, key)
    return peer_node


# The destination's answer to an upsert whose `id` matches no object, as measured on both
# SDK versions. Both values, in one error's extensions, are what prove the server created
# nothing; the HTTP transport status is 200 here and settles nothing.
_NODE_NOT_FOUND_CODE = "NODE_NOT_FOUND"
_NODE_NOT_FOUND_HTTP_STATUS = 404


def _proves_node_not_found(errors: Sequence[Mapping[str, Any]], node_id: str) -> bool:
    """Whether one of the errors of an `Update` alias proves that its own id, `node_id`, matches no node.

    `<Kind>Update` with an `id` that matches no node is answered with one error whose
    `extensions.code` is `NODE_NOT_FOUND` **and** whose `extensions.http_status` is 404, and
    Infrahub creates nothing (research R1, Infrahub 1.11.9 and 1.12.5). Both halves are
    required in the same error: the code alone does not prove the id path ran, and
    `wrote = False` is a claim that suppresses reconciliation. The caller passes only the
    errors whose `path[0]` is the alias of that `Update`, never the other errors of the
    answer (critique E7).

    The error must also name `node_id` in `extensions.data.identifier`: Infrahub answers the
    same code and status for a peer of the input that matches no node, with the peer's id there
    (research R1, "A not-found peer of an update").
    """
    for error in errors:
        extensions = error.get("extensions") if isinstance(error, Mapping) else None
        data = extensions.get("data") if isinstance(extensions, Mapping) else None
        if (
            isinstance(extensions, Mapping)
            and extensions.get("code") == _NODE_NOT_FOUND_CODE
            and extensions.get("http_status") == _NODE_NOT_FOUND_HTTP_STATUS
            and isinstance(data, Mapping)
            and data.get("identifier") == node_id
        ):
            return True
    return False


def _stale_destination_id_message(write: PreparedWrite) -> str:
    """The refusal of an `Update` whose id matches no node: kind, operation and id, never a value."""
    operation = write.operation
    return (
        f"Operation {operation.operation_id!r} updates a {operation.kind!r} node by the destination id "
        f"{write.known_id!r}, which matches no node at the destination. The destination refused the write "
        "and created nothing."
    )


# An Infrahub schema component path — a human-friendly-ID or uniqueness-constraint entry —
# is written as `name__value` for a direct attribute and `site__name__value` for one that
# crosses a relationship. A **schema path** is split on this separator; a **data value**
# never is, which is the v1 flaw this outcome exists to avoid (PD-004).
_COMPONENT_PATH_SEPARATOR = "__"
_COMPONENT_VALUE_SUFFIX = "value"

# Distinguishes "the identity supplies no value for this path" from "it supplies None".
_UNRESOLVED = object()


def _hfid_components(node_schema: Any) -> list[str]:
    """The kind's human-friendly-ID component paths, empty when it declares none."""
    return list(getattr(node_schema, "human_friendly_id", None) or ())


def _component_segments(component: str) -> list[str]:
    """Field segments of a schema component path, with a trailing `value` dropped.

    `name__value` is one segment, `site__name__value` is two. A single-segment path is a
    **direct** component; more than one **crosses a relationship** (AD051).
    """
    segments = component.split(_COMPONENT_PATH_SEPARATOR)
    if len(segments) > 1 and segments[-1] == _COMPONENT_VALUE_SUFFIX:
        segments = segments[:-1]
    return segments


def _filter_kwarg_name(component: str) -> str:
    """The GraphQL filter kwarg a schema component path is queried by (PD-004)."""
    if component.rsplit(_COMPONENT_PATH_SEPARATOR, maxsplit=1)[-1] == _COMPONENT_VALUE_SUFFIX:
        return component
    return f"{component}{_COMPONENT_PATH_SEPARATOR}{_COMPONENT_VALUE_SUFFIX}"


def _values_filter_name(component: str) -> str:
    """The GraphQL filter that matches a schema component path on any of several values (`<path>__values`)."""
    return f"{_filter_kwarg_name(component)}s"


def _require_node_id(node: InfrahubNodeSync, *, context: str) -> str:
    """The destination id of a node the SDK has round-tripped, as a `str`.

    `InfrahubNodeSync.id` is optional because a node built locally has none until it is
    written or read back. Every caller here holds a node the destination has just returned,
    so an absent id is an SDK invariant violation rather than an operator error, and it is
    surfaced as one instead of being carried onward as `None`.
    """
    node_id = node.id
    if not isinstance(node_id, str) or not node_id:
        msg = f"The destination returned no node id {context}, so the node cannot be referred to."
        raise TypeError(msg)
    return node_id


def _nested_peer_identity(value: Any) -> Mapping[str, Any] | None:
    """The identity inside a nested `{"peer_kind", "identity"}` pair, or None (AD043).

    A cardinality-many reference records a **list** of such pairs, and a component path
    cannot cross into a list without naming which peer, so that shape yields nothing here.
    """
    if isinstance(value, Mapping) and isinstance(value.get("identity"), Mapping):
        return value["identity"]
    return None


def _identity_path_value(identity: Mapping[str, Any], segments: Sequence[str]) -> Any:
    """Walk `segments` through a destination identity, recursing into nested pairs (AD043).

    Returns `_UNRESOLVED` when the identity supplies no value for the path — including
    when it supplies `None`, or when the path has to cross a component that is not a
    nested `{"peer_kind", "identity"}` pair. Recursion is what keeps a data value from
    ever being split on `__`.
    """
    if not segments:
        return _UNRESOLVED
    head, rest = segments[0], segments[1:]
    if head not in identity:
        return _UNRESOLVED
    value = identity[head]
    if not rest:
        return _UNRESOLVED if value is None else value
    nested = _nested_peer_identity(value)
    if nested is None:
        return _UNRESOLVED
    return _identity_path_value(nested, rest)


def _operation_peer_identity(operation: PlannedOperation, field: str) -> Mapping[str, Any] | None:
    """Find the peer identity for a single relationship used by a destination key.

    A planned identity may carry a nested peer reference, while a hand-built operation
    may supply it only in its relationship reference. Check both so a relationship
    component is accepted only when its peer identity supplies the value to be written.
    A cardinality-many reference supplies no key component, so it yields no identity here.
    """
    if field in operation.identity:
        nested = _nested_peer_identity(operation.identity[field])
        if nested is not None:
            return nested
    for reference in operation.relationships or ():
        if reference.field == field and reference.cardinality == "one" and reference.peers:
            return reference.peers[0]
    return None


def _hfid_component_accounted_for(
    *,
    component: str,
    data: Mapping[str, Any],
    operation: PlannedOperation,
) -> bool:
    """Whether one human-friendly-ID component is accounted for by the write (AD051).

    Per component **shape**, because "resolves against the create data" is not
    implementable: by the time this runs, a relationship key in `data` holds a resolved
    destination node id and no attribute can be read out of it.

    - a **direct** component (`<attr>` / `<attr>__value`): `data` carries `<attr>` with a
      usable value;
    - a **relationship-crossing** component (`<rel>__<attr>__value`): `data` carries `<rel>`
      non-null **and** the operation's nested `{peer_kind, identity}` for `<rel>` supplies
      `<attr>` with a usable value, recursing through the nested identity for deeper paths.

    "Usable" rather than "present" is the whole point, and it is the same predicate plan
    derivation applies (`plan.keying.is_usable_component_value`): a component that arrives as
    `""` is present and keys nothing, so the destination would match no existing object and
    create a second one — the case this check exists to make impossible.
    """
    segments = _component_segments(component)
    if not segments:
        return False
    field = segments[0]
    value = data.get(field)
    if len(segments) == 1:
        return is_usable_component_value(value)
    # A relationship slot holds a resolved node id by now, so only its presence is checkable
    # here; the component's own value comes from the operation's nested peer identity.
    if value is None:
        return False
    nested = _operation_peer_identity(operation, field)
    if nested is None:
        return False
    resolved = _identity_path_value(nested, segments[1:])
    return resolved is not _UNRESOLVED and is_usable_component_value(resolved)


def _refuse_partial_key_peer_filter(operation: PlannedOperation, schemas: Mapping[str, MainSchemaTypesAPI]) -> None:
    """Refuse partial peer keys before lookup, since one loose match can bind the wrong peer."""
    for reference in operation.relationships or ():
        if not reference.peers:
            continue
        peer_schema = schemas.get(reference.peer_kind)
        if peer_schema is None:
            msg = (
                f"The destination schema declares no kind {reference.peer_kind!r}, so no peer of that kind "
                "can be resolved. The plan was derived against a configuration or schema this "
                "destination does not carry"
            )
            raise ValueError(msg)
        if not isinstance(peer_schema, NodeSchemaAPI):
            msg = f"Expected NodeSchemaAPI for {reference.peer_kind}, got {type(peer_schema).__name__}"
            raise TypeError(msg)
        for peer in reference.peers:
            # A destination id identifies the peer directly; its HFID need not be present.
            if isinstance(peer.get("id"), str) and peer["id"].strip():
                continue
            missing = []
            for component in _hfid_components(peer_schema):
                value = _identity_path_value(peer, _component_segments(component))
                if (
                    value is _UNRESOLVED
                    or not is_usable_component_value(value)
                    or isinstance(value, (Mapping, list, tuple))
                ):
                    missing.append(component)
            if missing:
                msg = (
                    f"Operation {operation.operation_id!r} cannot resolve relationship {reference.field!r} "
                    f"through a partial {reference.peer_kind!r} peer filter; missing: {', '.join(missing)}. "
                    "No destination write was attempted."
                )
                raise UnaccountedIdentityComponentError(msg)


class _NotRead:
    """The type of `_NOT_READ`: the destination node's current peers were not read."""


_NOT_READ = _NotRead()

# A relationship holding at least this many peers that the resolver has not resolved yet
# is "large": its peers are resolved in batches (`PeerResolver.prime`), and an update first
# reads the node's current peers to match them (`PeerResolver.match_current_peers`).
_LARGE_RELATIONSHIP_PEERS = 10


def _usable_id(identity: Mapping[str, Any]) -> str | None:
    """The destination id an identity records, or None when it records none."""
    value = identity.get("id")
    return value if isinstance(value, str) and value.strip() else None


def _direct_hfid_attributes(node_schema: NodeSchemaAPI) -> list[str] | None:
    """The attributes of a kind's human-friendly ID when every component is a direct attribute, else None.

    Only such a kind can be resolved in batches: a batch read returns the attribute values,
    and a component that crosses a relationship has no value on the node to compare.
    """
    components = _hfid_components(node_schema)
    if not components:
        return None
    names: list[str] = []
    for component in components:
        segments = _component_segments(component)
        if len(segments) != 1 or segments[0] not in node_schema.attribute_names:
            return None
        names.append(segments[0])
    return names


def _scalar_component_values(identity: Mapping[str, Any], components: Sequence[str]) -> tuple[Any, ...] | None:
    """The identity's value for each component path, or None when one is missing, null or not a scalar."""
    values = []
    for component in components:
        value = _identity_path_value(identity, _component_segments(component))
        if value is _UNRESOLVED or isinstance(value, (Mapping, list, tuple)) or not is_usable_component_value(value):
            return None
        values.append(value)
    return tuple(values)


class PeerResolver:
    """Resolve a plan's peer identities to destination node ids, for one apply (FR-014).

    A memo keyed on `(kind, canonical identity)`, populated from every completed
    create/update so an operation's own result resolves later operations that refer to it.
    Its lifetime is **one apply**: it is created at the start and discarded with it, and
    nothing about it is persisted.

    It never reads `client.store` or the DiffSync store. That store dependency is exactly
    what `resolve_peer_node` above has and what a saved-plan apply cannot satisfy, since a
    saved plan is applied without loading either side (FR-012, DBR-007) — which is also why
    the destination query below passes `populate_store=False`.

    Failed lookups and failed writes are **never** memoized, so a later operation referring
    to the same peer re-attempts resolution rather than inheriting a negative result
    (AD036).
    """

    def __init__(self, adapter: InfrahubAdapter) -> None:
        self._adapter = adapter
        # The canonical identity is unhashable, so the memo key carries its canonical JSON
        # encoding — the same normalization the operation identifier hashes (FR-028.3).
        self._memo: dict[tuple[str, bytes], str] = {}

    @staticmethod
    def _key(kind: str, identity: Mapping[str, Any]) -> tuple[str, bytes]:
        """The memo key for one peer, in the plan's canonical identity form."""
        return (kind, canonical_json_bytes(canonical_identity(identity, kind=kind)))

    def remember(self, kind: str, identity: Mapping[str, Any], node_id: str) -> None:
        """Memoize a **completed** write's destination node id (FR-014)."""
        self._memo[self._key(kind, identity)] = node_id

    def pending(
        self, peer_kind: str, identities: Iterable[Mapping[str, Any]]
    ) -> dict[tuple[str, bytes], Mapping[str, Any]]:
        """The distinct identities of `peer_kind` that the memo does not resolve yet, by memo key."""
        pending: dict[tuple[str, bytes], Mapping[str, Any]] = {}
        for identity in identities:
            key = self._key(peer_kind, identity)
            if key not in self._memo:
                pending.setdefault(key, identity)
        return pending

    def match_current_peers(
        self, *, peer_kind: str, identities: Iterable[Mapping[str, Any]], current: Iterable[Any]
    ) -> None:
        """Memoize each identity that matches exactly one of a node's current peers.

        `current` holds the peer references of one relationship as the destination returned
        them: id, human-friendly ID and kind. An identity matches a reference of its own kind
        on the destination id it records, or else on every component of the kind's
        human-friendly ID, compared component by component. Infrahub keeps the human-friendly
        ID of a kind unique, so a match names that node. An identity that matches no reference,
        or several, is left to `prime` and `resolve`.
        """
        node_schema = self._adapter.schema.get(peer_kind)
        components = _hfid_components(node_schema) if isinstance(node_schema, NodeSchemaAPI) else []
        by_id: set[str] = set()
        by_hfid: dict[tuple[str, ...], list[str]] = {}
        for reference in current:
            if reference.typename != peer_kind or not reference.id:
                continue
            by_id.add(reference.id)
            if reference.hfid:
                by_hfid.setdefault(tuple(str(part) for part in reference.hfid), []).append(reference.id)
        for key, identity in self.pending(peer_kind, identities).items():
            recorded_id = _usable_id(identity)
            if recorded_id is not None:
                if recorded_id in by_id:
                    self._memo[key] = recorded_id
                continue
            values = _scalar_component_values(identity, components) if components else None
            if values is None:
                continue
            matched = by_hfid.get(tuple(str(value) for value in values), [])
            if len(matched) == 1:
                self._memo[key] = matched[0]

    def prime(
        self, *, peer_kind: str, identities: Iterable[Mapping[str, Any]], minimum: int = _LARGE_RELATIONSHIP_PEERS
    ) -> None:
        """Resolve many identities of `peer_kind` with a few destination queries, and memoize each exact match.

        Runs only when at least `minimum` distinct identities are not resolved yet
        (`_LARGE_RELATIONSHIP_PEERS` for the peers of one operation). Identities that record a
        destination id are read by id, one page of ids per query. Identities of a kind whose
        human-friendly ID has only direct attribute components are read by the values of the
        first component, one page of values per query, and each node is matched on every
        component. Identities of a kind whose human-friendly ID crosses a relationship are read
        by the values of every component (`_prime_by_hfid`), and identities of a kind without
        a human-friendly ID by their direct values (`_prime_by_direct_values`). An identity
        that matches no node, or several, is not memoized: `resolve` then queries it alone and
        raises the same `PeerNotFoundError` or `PeerAmbiguousError` as before. A query the
        destination refuses leaves the identities it did not settle to `resolve`.
        """
        pending = self.pending(peer_kind, identities)
        node_schema = self._adapter.schema.get(peer_kind)
        if len(pending) < minimum or not isinstance(node_schema, NodeSchemaAPI):
            return
        names = _direct_hfid_attributes(node_schema)
        components = _hfid_components(node_schema)
        by_id: dict[str, list[tuple[str, bytes]]] = {}
        # Keyed by the values in their comparable form; the first component's values as the
        # plan records them are what the batch query filters on.
        by_values: dict[tuple[Any, ...], list[tuple[str, bytes]]] = {}
        first_values: dict[Any, Any] = {}
        # A human-friendly ID that crosses a relationship: each identity's component values as
        # the plan records them, and its memo keys.
        by_hfid: dict[tuple[Any, ...], list[tuple[str, bytes]]] = {}
        # No human-friendly ID: each identity's direct values, by the attribute names they cover.
        by_direct: dict[tuple[str, ...], dict[tuple[Any, ...], list[tuple[str, bytes]]]] = {}
        for key, identity in pending.items():
            recorded_id = _usable_id(identity)
            if recorded_id is not None:
                by_id.setdefault(recorded_id, []).append(key)
                continue
            if not components:
                direct = _direct_identity_values(identity)
                if direct and set(direct) <= set(node_schema.attribute_names):
                    shape = tuple(sorted(direct))
                    by_direct.setdefault(shape, {}).setdefault(tuple(direct[name] for name in shape), []).append(key)
                continue
            values = _scalar_component_values(identity, components)
            if values is None:
                continue
            if names:
                comparable = tuple(comparable_value(value) for value in values)
                by_values.setdefault(comparable, []).append(key)
                first_values.setdefault(comparable[0], values[0])
            else:
                by_hfid.setdefault(values, []).append(key)
        client = self._adapter.client
        page_size = client.pagination_size
        selection = _field_selection(node_schema, names or node_schema.attribute_names[:1])
        try:
            ids = sorted(by_id)
            for start in range(0, len(ids), page_size):
                chunk = ids[start : start + page_size]
                for node in client.filters(
                    kind=peer_kind, ids=chunk, limit=len(chunk), populate_store=False, **selection
                ):
                    for key in by_id.get(str(node.id), []):
                        self._memo[key] = str(node.id)
            if names and by_values:
                first = [first_values[value] for value in sorted(first_values, key=str)]
                matches: dict[tuple[Any, ...], list[str]] = {}
                for start in range(0, len(first), page_size):
                    chunk = first[start : start + page_size]
                    filters: dict[str, Any] = {f"{names[0]}{_COMPONENT_PATH_SEPARATOR}values": chunk}
                    if len(names) == 1:
                        # A one-component human-friendly ID is unique, so each value matches at
                        # most one node and the page is complete; without `limit` the SDK would
                        # read a second page whenever the first one is full.
                        filters["limit"] = len(chunk)
                    for node in client.filters(kind=peer_kind, populate_store=False, **selection, **filters):
                        values = tuple(comparable_value(getattr(node, name).value) for name in names)
                        matches.setdefault(values, []).append(str(node.id))
                for values, keys in by_values.items():
                    matched = matches.get(values, [])
                    if len(matched) == 1:
                        for key in keys:
                            self._memo[key] = matched[0]
            if by_hfid and _SDK_SUPPORTS_ONLY:
                self._prime_by_hfid(peer_kind=peer_kind, components=components, by_hfid=by_hfid)
            for shape, by_values_of_shape in by_direct.items():
                self._prime_by_direct_values(
                    peer_kind=peer_kind, node_schema=node_schema, names=shape, by_values=by_values_of_shape
                )
        except GraphQLError:
            logger.debug("The batch read of %s peers was refused; each peer is resolved alone", peer_kind)

    def _prime_by_hfid(
        self,
        *,
        peer_kind: str,
        components: Sequence[str],
        by_hfid: Mapping[tuple[Any, ...], list[tuple[str, bytes]]],
    ) -> None:
        """Memoize the identities of a kind whose human-friendly ID crosses a relationship, a page at a time.

        One query for each page of identities filters every component on the values of that
        page (`<component>__values`, the filter `resolve` sends with `__value`), and selects
        only the human-friendly ID the server stores. An identity is memoized when exactly one
        node's human-friendly ID equals its component values, each compared as text, which is
        the form the server stores. Infrahub keeps the human-friendly ID of a kind unique, so a
        match names the node `resolve` would find.
        """
        client = self._adapter.client
        page_size = client.pagination_size
        filter_names = [_values_filter_name(component) for component in components]
        planned = sorted(by_hfid, key=lambda values: tuple(str(value) for value in values))
        matches: dict[tuple[str, ...], list[str]] = {}
        for start in range(0, len(planned), page_size):
            chunk = planned[start : start + page_size]
            filters: dict[str, Any] = {
                name: list(dict.fromkeys(values[index] for values in chunk)) for index, name in enumerate(filter_names)
            }
            for node in client.filters(kind=peer_kind, populate_store=False, only=["hfid"], **filters):
                if node.hfid:
                    matches.setdefault(tuple(node.hfid), []).append(str(node.id))
        for values, keys in by_hfid.items():
            matched = matches.get(tuple(str(value) for value in values), [])
            if len(matched) == 1:
                for key in keys:
                    self._memo[key] = matched[0]

    def _prime_by_direct_values(
        self,
        *,
        peer_kind: str,
        node_schema: NodeSchemaAPI,
        names: tuple[str, ...],
        by_values: Mapping[tuple[Any, ...], list[tuple[str, bytes]]],
    ) -> None:
        """Memoize the identities of a kind without a human-friendly ID, a page at a time.

        `resolve` filters such a kind on the identity's direct values (`_filter_kwargs`). One
        query for each page of identities filters each of those attributes on the values of
        that page (`<attribute>__values`), and an identity is memoized when exactly one node
        holds every one of its values, compared in their comparable form.
        """
        client = self._adapter.client
        page_size = client.pagination_size
        selection = _field_selection(node_schema, list(names))
        planned = sorted(by_values, key=lambda values: tuple(str(value) for value in values))
        matches: dict[tuple[Any, ...], list[str]] = {}
        for start in range(0, len(planned), page_size):
            chunk = planned[start : start + page_size]
            filters: dict[str, Any] = {
                f"{name}{_COMPONENT_PATH_SEPARATOR}values": list(dict.fromkeys(values[index] for values in chunk))
                for index, name in enumerate(names)
            }
            for node in client.filters(kind=peer_kind, populate_store=False, **selection, **filters):
                values = tuple(comparable_value(getattr(node, name).value) for name in names)
                matches.setdefault(values, []).append(str(node.id))
        for values, keys in by_values.items():
            matched = matches.get(tuple(comparable_value(value) for value in values), [])
            if len(matched) == 1:
                for key in keys:
                    self._memo[key] = matched[0]

    def resolve(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
        """Resolve one peer identity to one destination node id (FR-014, AD058).

        The entry point of the `PeerResolver` protocol. `prime` and `match_current_peers`
        only fill the memo this reads first. Cardinality is the **caller's** concern, read off the
        relationship reference: this resolves one identity to one id and knows nothing
        about the shape of the field it is being resolved for.

        Raises:
            PeerNotFoundError: the peer identity matches no destination object.
            PeerAmbiguousError: it matches more than one.
        """
        key = self._key(peer_kind, identity)
        memoized = self._memo.get(key)
        if memoized is not None:
            return memoized
        node_id = self._query(
            peer_kind=peer_kind,
            identity=identity,
            referring_operation_id=referring_operation_id,
        )
        # Only a successful lookup is memoized (AD036).
        self._memo[key] = node_id
        return node_id

    def _filter_kwargs(self, *, peer_kind: str, identity: Mapping[str, Any]) -> dict[str, Any]:
        """Build the destination query's filter kwargs from the peer kind's HFID (PD-004).

        An explicit destination id is already a complete peer key and takes precedence.
        An `<attr>__value` path takes its value from the identity's scalar under `<attr>`;
        an `<rel>__<attr>__value` path takes its value from the nested
        `{peer_kind, identity}` pair the identity records under `<rel>`, read at
        `identity[<attr>]` and recursing for deeper nesting (AD043). The **schema path** is
        split; the **data value** never is.

        A component whose value the identity does not supply is skipped here, which would leave
        a too-loose query that can match **exactly one** wrong node and bind it. Planned apply
        never reaches that case: `apply_planned_operation` calls
        `_refuse_partial_key_peer_filter` before `resolve`, and that raises
        `UnaccountedIdentityComponentError` naming the missing components, so every peer
        filter built for a planned write carries a complete peer key: the kind's full
        human-friendly ID, or only the destination id when the plan records one (that id
        bypasses the HFID check). The skip
        stays only so a direct caller of this resolver still gets a filter. The `<rel>__ids`
        fallback (resolve the reference component's own peer first, then filter
        `<rel>__ids=[<id>]`) is not implemented by planned apply.

        A kind that declares no usable HFID component at all falls back to the identity's
          own direct scalars as `<attr>__value` filters, which is the only thing the apply
          holds for it. When even those yield nothing, the returned mapping is empty and
          `_query` refuses before querying: an unfiltered query lists every node of the
          kind, and with exactly one at the destination it would bind silently.

        Raises:
            ValueError: the destination schema declares no kind `peer_kind`. The
                operation path raises on an unknown kind before writing; resolving a peer
                against a kind the destination does not know is the same condition, so it is
                refused just as loudly instead of silently degrading to the scalar fallback.

                Deliberately outside `OPERATIONAL_APPLY_FAILURES`, which routes it to the
                CLI's defect arm — so the message states the diagnosis and **prescribes no
                remedy**. That arm already tells the operator this is a defect rather
                than a destination refusal and not to re-plan on the assumption the
                destination is at fault; a remedy here would contradict it in the same ERROR
                line. It ends without a full stop for the same reason, because the arm's
                format string supplies one — the sibling guard in
                `apply_planned_operation` is worded on both counts.
        """
        node_schema = self._adapter.schema.get(peer_kind)
        if node_schema is None:
            msg = (
                f"The destination schema declares no kind {peer_kind!r}, so no peer of that kind "
                "can be resolved. The plan was derived against a configuration or schema this "
                "destination does not carry"
            )
            raise ValueError(msg)
        if isinstance(identity.get("id"), str) and identity["id"].strip():
            return {"ids": [identity["id"]]}
        components = _hfid_components(node_schema)

        kwargs: dict[str, Any] = {}
        for component in components:
            value = _identity_path_value(identity, _component_segments(component))
            if value is _UNRESOLVED or isinstance(value, (Mapping, list, tuple)):
                continue
            kwargs[_filter_kwarg_name(component)] = value

        if not kwargs:
            for name, value in _direct_identity_values(identity).items():
                kwargs[_filter_kwarg_name(name)] = value

        return kwargs

    def _query(self, *, peer_kind: str, identity: Mapping[str, Any], referring_operation_id: str) -> str:
        """Query the destination for one peer, refusing on zero and on more than one.

        The refusals belong to **this** resolver only (AD048). Destination loading
        resolves peers from the SDK store, with a `client.get` fallback when the
        store misses or holds an incomplete node.

        An **empty** filter set is refused before the query is issued: an
        unfiltered `client.filters(kind=...)` lists every node of the kind, and with exactly
        one node at the destination it returns it — the one shape the zero- and multi-match
        refusals cannot catch, and silent wrong-peer wiring if it binds.

        That refusal overrides `PeerNotFoundError`'s class-level next action (the AD082
        pattern). The generic one — "create the peer at the destination" — is wrong for
        **this** condition and dangerous: nothing here established that the peer is absent,
        only that no filter could be derived to look for it, so the peer very likely exists
        already and creating it would duplicate it. The remedy is the identity, not the
        destination.
        """
        filter_kwargs = self._filter_kwargs(peer_kind=peer_kind, identity=identity)
        readable = canonical_json_bytes(canonical_identity(identity, kind=peer_kind)).decode("utf-8")
        if not filter_kwargs:
            msg = (
                f"No usable destination filter could be derived from the peer identity {readable} of "
                f"kind {peer_kind!r}, referenced by operation {referring_operation_id!r}: every value "
                "the identity supplies is reference-shaped or null. An unfiltered query would list "
                f"every {peer_kind!r} object and could silently bind the wrong one, so the peer is "
                "refused instead."
            )
            raise PeerNotFoundError(
                msg,
                next_action=(
                    f"Whether a {peer_kind!r} peer exists at the destination was never established, so "
                    "do not create one — that would duplicate it. Re-plan so that kind's identity "
                    "carries at least one direct attribute value, or add one to its `identifiers` in "
                    "the schema mapping."
                ),
                peer_kind=peer_kind,
            )
        results = self._adapter.client.filters(
            kind=peer_kind,
            populate_store=False,
            **filter_kwargs,
        )

        if len(results) == 1:
            return _require_node_id(results[0], context=f"for the single {peer_kind!r} matching {readable}")
        if not results:
            msg = (
                f"No object of kind {peer_kind!r} at the destination matches the peer identity "
                f"{readable}, referenced by operation {referring_operation_id!r}. Queried with: "
                f"{sorted(filter_kwargs)}."
            )
            raise PeerNotFoundError(msg, peer_kind=peer_kind)
        msg = (
            f"{len(results)} objects of kind {peer_kind!r} at the destination match the peer identity "
            f"{readable}, referenced by operation {referring_operation_id!r}, so the peer is ambiguous. "
            f"Queried with: {sorted(filter_kwargs)}."
        )
        raise PeerAmbiguousError(msg, peer_kind=peer_kind)


class PeerIdentifierError(ValueError):
    """Raised when an Infrahub peer node is missing a value required to build its DiffSync identifier.

    Carries enough context (parent kind/id, relationship name, peer kind/id, missing keys,
    identifiers schema, values that were present) for the user to fix the schema_mapping
    or seed the missing data without re-running the failing job.
    """

    def __init__(
        self,
        *,
        parent_kind: str,
        parent_id: str | None,
        rel_name: str,
        peer_kind: str,
        peer_id: str | None,
        identifiers: tuple[str, ...],
        missing_keys: tuple[str, ...],
        present_keys: tuple[str, ...],
    ) -> None:
        self.parent_kind = parent_kind
        self.parent_id = parent_id
        self.rel_name = rel_name
        self.peer_kind = peer_kind
        self.peer_id = peer_id
        self.identifiers = identifiers
        self.missing_keys = missing_keys
        self.present_keys = present_keys
        msg = (
            f"Cannot build unique_id for peer {peer_kind}[{peer_id}] "
            f"(relationship {parent_kind}.{rel_name}, parent id={parent_id}): "
            f"missing identifier key(s) {list(missing_keys)}; "
            f"required identifiers={list(identifiers)}, present keys={list(present_keys)}. "
            "Likely cause: schema_mapping does not declare a 'fields:' entry for the missing "
            "key, or the peer record was not loaded with that field populated. "
            f"To fix it, either populate the missing key on the {peer_kind} peer record in "
            "Infrahub and run the plan or sync command again, or add the key to the "
            f"'fields:' entry for {peer_kind} in the schema_mapping, create a new "
            "configuration version with 'infrahub-sync configs version', and run the "
            "command with the new --version. A registered version cannot be edited."
        )
        super().__init__(msg)


def _peer_field_loaded(node: InfrahubNodeSync, name: str) -> bool:
    """Whether an identity field can be read, including on SDKs predating is_loaded."""
    field = getattr(node, name, None)
    return field is not None and getattr(field, "is_loaded", True)


def _sdk_node_has_identifiers(
    node: InfrahubNodeSync, identifiers: tuple[str, ...], schema: MainSchemaTypesAPI | None
) -> bool:
    """Return whether an SDK node carries every DiffSync identifier value.

    `schema` is the node's kind schema, or None when the caller holds none for that kind.
    A None schema declares no attributes and no relationships, so a non-empty `identifiers`
    fails closed.
    """
    attributes = {attribute.name for attribute in getattr(schema, "attributes", ())}
    relationships = {relationship.name: relationship for relationship in getattr(schema, "relationships", ())}
    for identifier in identifiers:
        if identifier in attributes:
            attribute = getattr(node, identifier, None)
            if not getattr(attribute, "is_loaded", True) or getattr(attribute, "value", None) is None:
                return False
            continue

        relationship = relationships.get(identifier)
        # Fail closed for unknown fields and cardinality-many relationship
        # identifiers instead of guessing an identity from an ambiguous value.
        if relationship is None or relationship.cardinality != "one":
            return False
        related_node = getattr(node, identifier, None)
        if not getattr(related_node, "is_loaded", True) or getattr(related_node, "id", None) is None:
            return False
    return True


def _unresolved_peer_identifiers(
    peer_data: Mapping[str, Any],
    identifiers: tuple[str, ...],
    *,
    verified_null_identifiers: frozenset[str],
) -> tuple[str, ...]:
    """Return identifiers absent from peer data or carrying an unverified null."""
    return tuple(
        identifier
        for identifier in identifiers
        if identifier not in peer_data
        or (peer_data[identifier] is None and identifier not in verified_null_identifiers)
    )


class InfrahubLineageSettingsError(ValueError):
    """The destination's `source`, `owner` or `protect` setting is refused.

    The message lists one refusal per setting, each naming the setting.
    """


class ImportAccountUnreadableError(RuntimeError):
    """Infrahub answered the import account query without an account id."""


class LineageNotResolvedError(RuntimeError):
    """A planned write was attempted before `resolve_lineage` set the source, owner and protection.

    Without a resolved lineage the write would carry no source, no owner and no protection, so
    the operation is refused before any destination write.
    """


@dataclass(frozen=True, slots=True)
class ImportAccount:
    """The account behind the token the import uses, as its `AccountProfile` query returns it."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ResolvedLineageNode:
    """A source or owner node, with the id Infrahub gave it."""

    kind: str
    name: str
    id: str


@dataclass(frozen=True, slots=True)
class ResolvedLineage:
    """The lineage one run writes, resolved against the destination before any source read.

    `source` is the named source node, or the import account when no source is named.
    `owner` is the named owner node, or `None` when no owner is named.
    """

    import_account: ImportAccount
    source: ResolvedLineageNode
    owner: ResolvedLineageNode | None
    protect: bool

    def plan_record(self) -> PlanLineageRecord:
        """The manifest's `lineage` field: the import account by name and id, source and owner by kind and name."""
        return PlanLineageRecord(
            import_account=LineageAccountRecord(name=self.import_account.name, id=self.import_account.id),
            source=LineageNodeRecord(kind=self.source.kind, name=self.source.name),
            owner=None if self.owner is None else LineageNodeRecord(kind=self.owner.kind, name=self.owner.name),
            protect=self.protect,
        )


def require_recorded_import_account(saved_plan: PlanManifest) -> LineageAccountRecord:
    """Return the import account the saved plan recorded, or refuse a plan that records none (FR-012)."""
    if saved_plan.lineage is None:
        logger.warning(
            "Apply refused: saved plan %s records no import account",
            saved_plan.run_id,
            extra={"run_id": saved_plan.run_id},
        )
        msg = (
            f"The saved plan for run {saved_plan.run_id!r} records no import account, so this apply cannot "
            "check that it runs with the account the plan was made with. Nothing was written to the destination."
        )
        raise PlanLineageMissingError(msg)
    return saved_plan.lineage.import_account


def refuse_other_import_account(
    *, saved_plan: PlanManifest, recorded: LineageAccountRecord, live: ImportAccount
) -> None:
    """Refuse an apply whose import account is not the one the saved plan recorded, naming both (FR-012)."""
    if recorded.id == live.id:
        return
    logger.warning(
        "Apply refused: plan import account %s (%s), apply import account %s (%s)",
        recorded.name,
        recorded.id,
        live.name,
        live.id,
        extra={
            "run_id": saved_plan.run_id,
            "plan_import_account": recorded.name,
            "plan_import_account_id": recorded.id,
            "apply_import_account": live.name,
            "apply_import_account_id": live.id,
        },
    )
    msg = (
        f"The saved plan for run {saved_plan.run_id!r} was made with the import account {recorded.name!r} "
        f"(id {recorded.id}), and this apply runs with the import account {live.name!r} (id {live.id}). "
        "Nothing was written to the destination."
    )
    raise ImportAccountMismatchError(msg)


def require_lineage_settings(settings: Mapping[str, Any]) -> InfrahubLineageSettings:
    """Return the typed lineage settings, or raise `InfrahubLineageSettingsError` naming each refusal."""
    parsed = parse_infrahub_lineage_settings(settings)
    if parsed.settings is None:
        msg = "; ".join(finding.message for finding in parsed.findings)
        raise InfrahubLineageSettingsError(msg)
    return parsed.settings


# The caller's own account, as the `AccountProfile` query of `client.get_user()` reads it, with
# the account's `name` selected as well. `client.get_user()` selects only `display_label`, which
# Infrahub 1.10 renders from the `label` attribute: it fills `label` from the name in title case,
# so the account `netbox` is labelled `Netbox`. `AccountProfile` needs no permission on accounts.
IMPORT_ACCOUNT_QUERY = "query IMPORT_ACCOUNT { AccountProfile { id name { value } } }"


def _import_account_from_profile(response: Mapping[str, Any]) -> ImportAccount:
    """Read the account id and name out of the `AccountProfile` answer of `IMPORT_ACCOUNT_QUERY`."""
    profile = response.get("AccountProfile")
    if not isinstance(profile, Mapping):
        profile = {}
    account_id = profile.get("id")
    if not isinstance(account_id, str) or not account_id:
        msg = "Infrahub returned no account id for the import account's token."
        raise ImportAccountUnreadableError(msg)
    name_attribute = profile.get("name")
    name = name_attribute.get("value") if isinstance(name_attribute, Mapping) else None
    return ImportAccount(id=account_id, name=name if isinstance(name, str) and name else account_id)


# Infrahub records `updated_by` and `updated_at` on attributes and relationship edges from 1.7.0.
# An older server's GraphQL schema has no such fields, so a query that asks for them is refused
# whole.
METADATA_MIN_VERSION = (1, 7, 0)


def metadata_read_supported(version: str | None) -> bool:
    """Whether a server of this version records `updated_by` and `updated_at`: 1.7.0 or later.

    A version that cannot be parsed counts as older, so no read asks for fields the server may
    not have. That includes no version at all: `get_version()` returns `None` when the server
    answers `version: null`. Only the release numbers are compared, so a pre-release of 1.7.0
    counts as 1.7.0.
    """
    if not isinstance(version, str):
        return False
    try:
        release = Version(version).release
    except InvalidVersion:
        return False
    return (*release, 0, 0, 0)[:3] >= METADATA_MIN_VERSION


@lru_cache(maxsize=1024)
def _account_record(account_id: str, display_label: str | None) -> RecordedAccountRecord:
    """The validated record of one account, built once and shared, since the record is frozen.

    A plan reads metadata for every mapped field of every node, and nearly all of those fields
    name one of a few accounts, so each account is validated once rather than once per value.
    """
    return RecordedAccountRecord(id=account_id, display_label=display_label)


def _recorded_account(prop: NodeProperty | None) -> RecordedAccountRecord | None:
    """The `updated_by` account of one value, or `None` when the value names none."""
    if prop is None or not prop.id:
        return None
    return _account_record(prop.id, prop.display_label)


def _edge_last_change(edge: RelatedNodeSync) -> LastChange:
    """The `relationship_metadata` of one edge, read with `include_metadata=True`."""
    metadata = edge.get_relationship_metadata()
    if metadata is None:
        return NOT_RECORDED
    return LastChange(updated_by=_recorded_account(metadata.updated_by), updated_at=metadata.updated_at)


# The fractional seconds of an ISO 8601 time. Python 3.10's `datetime.fromisoformat` reads only
# exactly 3 or 6 digits, and a timestamp can carry any number of them, up to nanoseconds.
_FRACTIONAL_SECONDS = re.compile(r"(?<=:\d\d)\.(\d+)")

# The key of a missing or unparsable `updated_at`: before every recorded change.
_EARLIEST = (datetime.min.replace(tzinfo=UTC), 0)


def _change_time(change: LastChange) -> tuple[datetime, int]:
    """`updated_at` as a key to compare edges by; a missing or unparsable value sorts first.

    The key is the time to the microsecond and the nanoseconds below it. `datetime` holds only
    microseconds, and Python 3.10's `fromisoformat` reads only 3 or 6 fractional digits, so the
    fraction is cut to microseconds for the `datetime` and its next 3 digits are kept apart. Two
    edges changed within one microsecond then still compare by their full precision.
    """
    if change.updated_at is None:
        return _EARLIEST
    text = change.updated_at.replace("Z", "+00:00")
    match = _FRACTIONAL_SECONDS.search(text)
    fraction = (match.group(1) if match is not None else "").ljust(9, "0")
    if match is not None:
        text = text[: match.start()] + "." + fraction[:6] + text[match.end() :]
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return _EARLIEST
    return (parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC), int(fraction[6:9]))


def _latest_change(changes: Iterable[LastChange]) -> LastChange:
    """The last change of a cardinality-many relationship: its most recently changed edge.

    Infrahub records metadata on each edge, not on the relationship. An edge that a person removed
    leaves no edge to read, so that removal is not part of the result.
    """
    recorded = [change for change in changes if change != NOT_RECORDED]
    if not recorded:
        return NOT_RECORDED
    return max(recorded, key=_change_time)


@dataclass(frozen=True)
class DestinationIdentityAmbiguity:
    """One mapped identity that two or more Infrahub nodes of one kind hold (`destination_identity_ambiguous`).

    It holds the kind, the identity (its DiffSync unique ID and identifier values) and the node
    IDs, never another attribute value.
    """

    kind: str
    unique_id: str
    identity: dict[str, Any]
    node_ids: tuple[str, ...]


class InfrahubAdapter(DiffSyncMixin, Adapter):  # pylint: disable=too-many-public-methods  # one hook per engine capability
    type = "Infrahub"

    # Class defaults so an adapter built without `__init__` (tests of the write path) has
    # no lineage until `resolve_lineage` runs or a caller sets it.
    lineage_settings: InfrahubLineageSettings = InfrahubLineageSettings()
    lineage: ResolvedLineage | None = None
    # Whether this plan's destination reads ask for `updated_by` and `updated_at`: set by
    # `resolve_metadata_read` from the server version, false until then and during an apply.
    metadata_read: bool = False
    # What those reads returned, keyed by (destination node id, field name). Kept here and not
    # in the DiffSync models, so a value a person changed is compared by its value only and two
    # plans over the same values give the same operations. Set by `__init__` and reset by
    # `resolve_lineage`; read and written through `last_changes`.
    _last_changes: dict[tuple[str, str], LastChange] | None = None
    # The ids of the destination nodes this plan read that Infrahub created itself (spec 019
    # FR-001, research R2). Filled by `model_loader` from the node metadata that a read with
    # metadata returns; reset by `resolve_lineage`; read through `builtin_node_ids`.
    _builtin_node_ids: set[str] | None = None
    # Cache state: absent means hydration has not been attempted; None means
    # one attempt was exhausted; a string is the resolved DiffSync identity.
    _peer_unique_ids: dict[tuple[str, str], str | None]

    def __init__(
        self,
        target: str,
        adapter: SyncAdapter,
        config: SyncConfig,
        branch: str | None = None,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self._peer_unique_ids = {}

        settings = adapter.settings or {}
        infrahub_url, infrahub_branch = resolved_endpoint(settings, branch)
        infrahub_token = select_runtime_credential(settings, "token", ("INFRAHUB_API_TOKEN",))

        if not infrahub_url or not infrahub_token:
            msg = "Both url and token must be specified!"
            raise ValueError(msg)

        # One branch for the SDK default, explicit schema read, and saved-plan binding.
        infrahub_branch = infrahub_branch or "main"
        self.destination_binding = DestinationBindingRecord(url=infrahub_url, branch=infrahub_branch)

        sdk_config = infrahub_sdk_config(
            settings,
            url=infrahub_url,
            token=infrahub_token,
            branch=infrahub_branch,
            default_rate_limit_max_retries=DEFAULT_RATE_LIMIT_MAX_RETRIES,
        )
        self.client = InfrahubClientSync(address=infrahub_url, config=Config(**sdk_config))
        self.write_settings = {name: settings.get(name) for name in (*_WRITE_GROUP_SETTINGS, *_RATE_LIMIT_SETTINGS)}
        # `parallel_read_kinds` of 3.0.0a7 has no effect: a valid list registers and is ignored.

        # Parsed here, resolved against the destination by `resolve_lineage` at the start of
        # each plan and each apply. Nothing is read from the destination for lineage now.
        # Only a destination writes lineage, and registration checks these settings for the
        # destination role alone, so an Infrahub source keeps the defaults and is not refused.
        self.lineage_settings = (
            require_lineage_settings(
                {"source": settings.get("source"), "owner": settings.get("owner"), "protect": settings.get("protect")}
            )
            if target == "destination"
            else InfrahubLineageSettings()
        )

        # We will keep a copy of the schema
        self.schema: MutableMapping[str, MainSchemaTypesAPI] = self.client.schema.all(branch=infrahub_branch)

    @property
    def lineage_record(self) -> PlanLineageRecord | None:
        """The lineage a plan records in its manifest, or `None` before `resolve_lineage` runs."""
        return None if self.lineage is None else self.lineage.plan_record()

    @property
    def last_changes(self) -> dict[tuple[str, str], LastChange]:
        """Who last changed each value this plan read, keyed by (destination node id, field name).

        A property, so every adapter has the member the engine's `MetadataReadingDestination`
        check looks for, including one built without `__init__`; it starts empty.
        """
        if self._last_changes is None:
            self._last_changes = {}
        return self._last_changes

    @last_changes.setter
    def last_changes(self, value: dict[tuple[str, str], LastChange]) -> None:
        self._last_changes = value

    @property
    def builtin_node_ids(self) -> frozenset[str]:
        """The ids of the destination nodes this plan read that Infrahub created itself.

        The member of `BuiltinNodeReadingDestination`. A node is in the set when its node
        metadata names the creator `__system__` and its kind is in `INFRAHUB_BUILTIN_NODE_KINDS`
        (research R2, ADR 0047). Empty when the plan read no
        metadata (`metadata_read` is false), so every unmatched node then becomes a delete.
        """
        return frozenset(self._builtin_node_ids or ())

    def resolve_lineage(self, *, saved_plan: PlanManifest | None = None) -> ResolvedLineage:
        """Resolve the import account, the source and the owner this run writes, and keep them.

        The engine calls this once at the start of a plan, before either side is loaded, and
        once at the start of an apply, before the first write. Each call reads the destination
        again, so an apply does not reuse what the plan resolved.

        The import account is the account behind the token, from one `AccountProfile` query
        (`IMPORT_ACCOUNT_QUERY`), which needs no permission on accounts. It is the source
        unless the `source` setting names a node. There is no lookup of an account named after
        the source system and no fallback: a named node that the destination does not have
        stops the run.

        `saved_plan` is the manifest an apply is about to write. It must record an import
        account, and that account's id must equal the id that query returns now;
        otherwise the apply is refused before any named node is read and before any write
        (FR-012). A plan passes no manifest.

        The server version is read by `resolve_metadata_read`, not here (the order is stated
        at `Potenda.load_both_sides`); this call resets `metadata_read` to false.
        """
        settings = self.lineage_settings
        if saved_plan is None:
            import_account = self._read_import_account()
        else:
            recorded = require_recorded_import_account(saved_plan)
            import_account = self._read_import_account()
            refuse_other_import_account(saved_plan=saved_plan, recorded=recorded, live=import_account)
        if settings.source is None:
            source = ResolvedLineageNode(kind="CoreAccount", name=import_account.name, id=import_account.id)
        else:
            source = self._resolve_named_lineage_node("source", settings.source)
        if settings.owner is None:
            owner = None
        elif settings.owner == settings.source:
            # The same node: it was read once as the source, so it is not read again.
            owner = source
        else:
            owner = self._resolve_named_lineage_node("owner", settings.owner)
        self.lineage = ResolvedLineage(
            import_account=import_account, source=source, owner=owner, protect=settings.protect
        )
        logger.info(
            "Resolved lineage: import account %s, source %s %s, owner %s",
            import_account.name,
            source.kind,
            source.name,
            "none" if owner is None else f"{owner.kind} {owner.name}",
        )
        self.metadata_read = False
        self.last_changes = {}
        self._builtin_node_ids = set()
        return self.lineage

    def resolve_metadata_read(self) -> None:
        """Read the server version once for a plan, before the destination load reads anything.

        The order is stated at `Potenda.load_both_sides`.
        `metadata_read` is true from Infrahub 1.7.0, the first version that records
        `updated_by` and `updated_at`. Only a plan calls this; an apply loads nothing.

        A server that refuses the version query is treated like one whose version cannot be
        parsed: the plan continues and every last change shows as not recorded.
        A refusal is a GraphQL error, or an HTTP 403 the SDK raises as `AuthenticationError`.
        An HTTP 401 still stops the plan: the token is refused, and every later read would be
        refused too.

        The warning names the error class, or the classification of a missing permission. It
        never includes the error's text, which can hold the whole request or response.
        """
        try:
            version = self.client.get_version()
        except (GraphQLError, AuthenticationError) as exc:
            classification = classify_infrahub_error(exc)
            if isinstance(exc, AuthenticationError) and (
                classification is None or classification.problem != "missing_permission"
            ):
                raise
            logger.warning(
                "Infrahub refused the server version query, so this plan does not read updated_by and updated_at: %s",
                type(exc).__name__ if classification is None else classification.describe(),
                extra={"infrahub_version": None, "metadata_read": False},
            )
            self.metadata_read = False
            return
        supported = metadata_read_supported(version)
        logger.info(
            "Infrahub server version %s: this plan %s updated_by and updated_at",
            version or "unknown",
            "reads" if supported else "does not read",
            extra={"infrahub_version": version, "metadata_read": supported},
        )
        self.metadata_read = supported

    def _read_import_account(self) -> ImportAccount:
        """Return the account behind the token, read with one `AccountProfile` query.

        No `operation_name` is passed: the query names its one operation, so none is needed.
        (`execute_graphql` takes one from infrahub-sdk 1.22; the project requires 1.23 or later.)
        """
        return _import_account_from_profile(self.client.execute_graphql(query=IMPORT_ACCOUNT_QUERY))

    def _resolve_named_lineage_node(self, setting: str, named: NamedLineageNode) -> ResolvedLineageNode:
        """Return the id of the node a `source` or `owner` setting names.

        One `client.get(kind=..., name__value=...)` that selects the name and excludes every
        relationship of the kind. With the SDK's default fields the read also needs `view` on
        the peer kinds of those relationships (`CoreAccountRole` and `CoreGroup` for a group,
        credentials and tags for a repository); with the name only it needs `view` on the
        named kind only. The kind's relationships come from the schema the SDK
        has cached, which `get` reads anyway.

        A named node that does not exist raises `NamedLineageNodeNotFoundError`, so the run
        stops with no fallback node. So does a kind the destination schema does not have on the
        branch the run reads, with a message that says so (FR-004).
        """
        extra = {"lineage_setting": setting, "lineage_kind": named.kind, "lineage_name": named.name}
        try:
            schema = self.client.schema.get(kind=named.kind)
        except SchemaNotFoundError as exc:
            logger.warning(
                "Lineage refused: the setting %s names %s %s, and the destination schema has no kind %s",
                setting,
                named.kind,
                named.name,
                named.kind,
                extra=extra,
            )
            raise NamedLineageNodeNotFoundError(
                setting=setting, kind=named.kind, name=named.name, kind_missing=True
            ) from exc
        relationships = [relationship.name for relationship in schema.relationships]
        try:
            node = self.client.get(kind=named.kind, name__value=named.name, include=["name"], exclude=relationships)
        except NodeNotFoundError as exc:
            logger.warning(
                "Lineage refused: the setting %s names %s %s, which does not exist",
                setting,
                named.kind,
                named.name,
                extra=extra,
            )
            raise NamedLineageNodeNotFoundError(setting=setting, kind=named.kind, name=named.name) from exc
        node_id = _require_node_id(node, context=f"for the {named.kind} named {named.name!r}")
        return ResolvedLineageNode(kind=named.kind, name=named.name, id=node_id)

    def cursor_tier_for(self, model_name: str) -> CursorTier:
        """TIMESTAMP for a kind of the live Infrahub schema, except a built-in kind read with metadata.

        Every Infrahub node carries `node_metadata.updated_at`, so the
        `node_metadata__updated_at__after` filter works for any kind the destination schema
        knows about. A kind absent from `self.schema` gets NONE, so the engine never sends a
        changed-node read for an unknown kind.

        A destination kind of built-in nodes gets NONE while this plan reads metadata
        (`_reads_metadata`): only the full read marks the nodes Infrahub created itself
        (`_record_builtin_node`), and that needs every node of the kind. Any other kind can be
        read warm whether or not metadata is read, because `read_last_changes` reads the last
        changes after the comparison, for the updated nodes only (spec 038, research R2).
        `resolve_metadata_read` runs first (see `Potenda.load_both_sides`), so the answer
        reflects the server version.
        """
        if model_name not in self.schema or self._reads_metadata(model_name):
            return CursorTier.NONE
        return CursorTier.TIMESTAMP

    def list_changed_since(self, model_name: str, cursor: CursorState) -> Iterator[dict]:
        """Yield the model data of the nodes of `model_name` changed after `cursor.value`.

        The read is the full read of `model_loader` (`_read_model_nodes`): the same field
        selection, the same paged read with the `node_metadata__updated_at__after` filter
        (`_TIMESTAMP_FILTER_KW`, an exclusive bound) added, and the peers absent from the SDK
        store read by pages of ids (`_load_missing_peers`). It asks for no metadata and records
        no last change: a warm kind is never a built-in kind (`cursor_tier_for`), and
        `read_last_changes` reads the last changes after the comparison. Each row carries
        `local_id`, the node id.

        Raises:
            NotImplementedError: the kind is not in the schema, or the adapter has no model
                class for it.
        """
        if model_name not in self.schema:
            msg = f"Infrahub: model {model_name!r} not in schema; cursor tier NONE"
            raise NotImplementedError(msg)
        model = getattr(self, model_name, None)
        if model is None:
            msg = f"Infrahub: adapter has no model class for {model_name!r}"
            raise NotImplementedError(msg)

        mapped: dict[str, MappedFields] = {}
        nodes = self._read_model_nodes(model_name, model, mapped, changed_after=cursor.value)
        for node in nodes:
            yield self.infrahub_node_to_diffsync(node=node, mapped=mapped)

    def list_existing_ids(self, model_name: str) -> Iterator[str]:
        """Yield unique IDs for all Infrahub nodes of `model_name`.

        Used by soft-delete sweeps: timestamp-filtered queries miss DELETEs,
        so an occasional ID-only scan catches removed peers.
        """
        if model_name not in self.schema:
            msg = f"Infrahub: model {model_name!r} not in schema; cursor tier NONE"
            raise NotImplementedError(msg)

        model_cls = getattr(self, model_name, None)
        if model_cls is None:
            msg = f"Infrahub: adapter has no model class for {model_name!r}"
            raise NotImplementedError(msg)

        fields = identifier_and_attribute_fields(model_cls)
        nodes = self._read_all(model_name, include=fields or None, populate_store=False)
        for node in nodes:
            payload = self.infrahub_node_to_diffsync(node=node)
            yield model_cls(**payload).get_unique_id()

    def list_existing_local_ids(self, model_name: str) -> Iterator[str]:
        """Yield the node id of every node of `model_name`, and read nothing else.

        One GraphQL query per page asks for the id of each node and the number of nodes, with
        the page size the full read uses (`client.pagination_size`, as `_read_all` pages through
        the SDK). The pages are read in order until `count` ids are read or a page is empty.
        A node deleted between two pages moves the later nodes one place back, so one existing
        id can be missing from the read; `confirm_missing_local_ids` reads the missing ids
        again before the engine drops a record. A refused query raises the SDK error, such as
        `AuthenticationError` for an HTTP 403; the engine then reads the kind in full
        (research R5).

        Raises:
            NotImplementedError: the kind is not in the schema.
        """
        if model_name not in self.schema:
            msg = f"Infrahub: model {model_name!r} not in schema; no id-only read"
            raise NotImplementedError(msg)

        page_size = self.client.pagination_size
        query = _NODE_IDS_QUERY.format(kind=model_name)
        offset = 0
        while True:
            response = self.client.execute_graphql(
                query=query,
                variables={"offset": offset, "limit": page_size},
                branch_name=self.client.default_branch,
                tracker=f"query-{model_name.lower()}-ids-page{offset // page_size + 1}",
            )
            result = response[model_name]
            edges = result["edges"]
            for edge in edges:
                yield str(edge["node"]["id"])
            offset += page_size
            if not edges or offset >= result["count"]:
                return

    def confirm_missing_local_ids(self, model_name: str, local_ids: Collection[str]) -> set[str]:
        """Return, among `local_ids`, the node ids of `model_name` that no node has now.

        Reads the given ids again with the kind's `ids` filter, asking for the id of each node
        only. The ids are sorted and sent in pages of `client.pagination_size`, each request
        with `limit` set to the number of ids it names, as `_load_missing_peers` reads peers.
        The ids are written into the query text as a JSON list, as the SDK writes a list of
        text values. A refused
        query raises the SDK error; the engine then reads the kind in full (research R5).

        Raises:
            NotImplementedError: the kind is not in the schema.
        """
        if model_name not in self.schema:
            msg = f"Infrahub: model {model_name!r} not in schema; no confirmation read"
            raise NotImplementedError(msg)

        asked = sorted({str(local_id) for local_id in local_ids})
        found: set[str] = set()
        page_size = self.client.pagination_size
        for start in range(0, len(asked), page_size):
            chunk = asked[start : start + page_size]
            response = self.client.execute_graphql(
                query=_NODE_IDS_CONFIRM_QUERY.format(kind=model_name, ids=json.dumps(chunk), limit=len(chunk)),
                branch_name=self.client.default_branch,
                tracker=f"query-{model_name.lower()}-confirm-ids-page{start // page_size + 1}",
            )
            found.update(str(edge["node"]["id"]) for edge in response[model_name]["edges"])
        return set(asked) - found

    def peer_kinds_of(self, model_name: str) -> set[str]:
        """Return the kinds whose unique ids the records of `model_name` hold as peers.

        The conversion of a node stores the peer unique ids of every mapped relationship,
        whether or not its mapping field sets `reference`. So, besides the referenced kinds,
        this names the peer kind of each mapped relationship of `model_name` in the destination
        schema and, when that peer is a generic, each mapped kind that implements it. A kind
        implements a generic when the generic's `used_by` lists it or the kind's `inherit_from`
        lists the generic: Infrahub lists every node kind in `CoreNode.used_by` without adding
        `CoreNode` to its `inherit_from`, so a group's `members` reach every mapped kind.
        """
        kinds = super().peer_kinds_of(model_name)
        node_schema = self.schema.get(model_name)
        if node_schema is None:
            return kinds
        mapped = {element.name for element in self.config.schema_mapping}
        for rel_schema in node_schema.relationships:
            if not has_field(config=self.config, name=model_name, field=rel_schema.name):
                continue
            kinds.add(rel_schema.peer)
            peer_schema = self.schema.get(rel_schema.peer)
            if isinstance(peer_schema, GenericSchemaAPI):
                used_by = set(peer_schema.used_by or ())
                kinds.update(
                    kind
                    for kind in mapped
                    if kind in used_by
                    or rel_schema.peer in (getattr(self.schema.get(kind), "inherit_from", None) or ())
                )
        return kinds

    def model_loader(self, model_name: str, model: type[InfrahubModel]) -> None:
        """Read every node of `model_name` and admit each one through `load_record`.

        The adapter keeps its own read loop, because each admitted record also fills the SDK
        store with its node. Nodes are converted to model data first; on the source side the
        configured filters and transforms then apply to that data, as before. On the
        destination side, two nodes with one mapped identity are recorded as a destination
        identity ambiguity (`destination_identity_ambiguities`) and the stored record is updated
        with the later node's values, as before; this full read is the only one that detects it
        (research R6).
        """
        element = next((el for el in self.config.schema_mapping if el.name == model_name), None)
        if not element:
            return
        mapped: dict[str, MappedFields] = {}
        nodes = self._read_model_nodes(model_name, model, mapped)
        node_dict_pairs = [(node, self.infrahub_node_to_diffsync(node=node, mapped=mapped)) for node in nodes]
        if self._reads_metadata(model_name):
            for node in nodes:
                self._record_builtin_node(node)
        total = len(node_dict_pairs)
        records = [pair[1] for pair in node_dict_pairs]

        if self.target == "source":
            records = self.filter_source_records(model, element, records)
            logger.info("%s: Loading %d/%d %s", self.type, len(records), total, model_name)
            self._read_state.read_kinds.add(model_name)
        else:
            logger.info("%s: Loading all %d %s", self.type, total, model_name)

        # A transform changes a record in place, so the record keeps its identity.
        node_by_record = {id(record): node for node, record in node_dict_pairs}

        def fill_sdk_store(item: InfrahubModel, record: dict[str, Any]) -> None:
            self.client.store.set(key=item.get_unique_id(), node=node_by_record[id(record)])

        for record in records:
            self.load_record(model, element, record, store_item=self._store_node, after_add=fill_sdk_store)

    def _read_model_nodes(
        self,
        kind: str,
        model: type[InfrahubModel],
        mapped: dict[str, MappedFields],
        *,
        changed_after: str | None = None,
    ) -> list[InfrahubNodeSync]:
        """Read the nodes of `kind` with the fields `model` maps, then the peers absent from the store.

        With `changed_after`, only the nodes changed after that time are read, with no metadata
        (`list_changed_since`); otherwise every node is read, with metadata for a built-in kind
        (`_reads_metadata`).
        """
        fields = identifier_and_attribute_fields(model)
        # On the source as on the destination: the source's filters and transforms read the
        # converted record, so the read needs no field beyond those the mapping converts.
        selection = _field_selection(self.schema.get(kind), fields)
        relationships: list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]] = []
        if "only" in selection:
            attributes, relationships = self._mapped_fields(kind, mapped)
            # Conversion and edge metadata also read mapped components outside the DiffSync attributes.
            selection["only"] = list(dict.fromkeys([*fields, *attributes, *(rel.name for rel, _ in relationships)]))
        if changed_after is None:
            nodes = self._read_all(kind, populate_store=True, include_metadata=self._reads_metadata(kind), **selection)
        else:
            filters = {_TIMESTAMP_FILTER_KW: changed_after}
            nodes = self._read_all(kind, populate_store=True, **filters, **selection)
        if relationships:
            self._load_missing_peers(nodes, relationships)
        return nodes

    @property
    def parallel_reads(self) -> bool:
        """Whether a full read fetches its pages in parallel: `max_concurrent_execution` above 1."""
        return _SDK_SUPPORTS_PARALLEL and self.client.max_concurrent_execution > 1

    def _read_all(self, kind: str, **kwargs: Any) -> list[InfrahubNodeSync]:
        """Read every node of `kind`, with its pages in parallel when `parallel_reads` is set.

        The one full read of the adapter, on both sides. The SDK yields the pages in their order, so
        a parallel read returns the nodes in the same order as a sequential one. A parallel read
        ignores `limit` and `offset` and fetches every page (opsmill/infrahub-sdk-python#1583), so
        this method refuses them. With the `node_metadata__updated_at__after` filter
        (`_TIMESTAMP_FILTER_KW`), the read goes through `client.filters`, which pages the same
        way: `client.all` accepts no filter.

        A destination is read without the ordering of its schema (`order_by`), which Infrahub
        otherwise computes over every node of the kind for each page. Infrahub then orders the pages
        by node id, so no node is missed or read twice. A source keeps the ordering of its schema,
        because the plan lists the operations in the order the source nodes are read.

        Raises:
            ValueError: `limit` or `offset` was given for a parallel read.
        """
        if self.target == "destination":
            kwargs.setdefault("order", Order(disable=True))
        parallel: dict[str, Any] = {}
        if self.parallel_reads:
            if kwargs.get("limit") is not None or kwargs.get("offset") is not None:
                msg = "A parallel read of Infrahub nodes cannot use limit or offset"
                raise ValueError(msg)
            parallel = {"parallel": True}
        if _TIMESTAMP_FILTER_KW in kwargs:
            return self.client.filters(kind=kind, **kwargs, **parallel)
        return self.client.all(kind=kind, **kwargs, **parallel)

    def _load_missing_peers(
        self,
        nodes: Sequence[InfrahubNodeSync],
        relationships: Sequence[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]],
    ) -> None:
        """Read the peers absent from the SDK store, by kind, one page of ids per request.

        Each request sets `limit` to the number of ids it names, so the SDK sends no second
        request for the page, and it never uses the SDK parallel mode, which ignores `limit`
        (opsmill/infrahub-sdk-python#1583). A peer whose kind has no DiffSync model is not
        read: the conversion skips it.
        """
        peer_ids: dict[str, set[str]] = {}
        for node in nodes:
            for rel, _ in relationships:
                value = getattr(node, rel.name)
                edges = value.peers if rel.cardinality == "many" else (value,)
                for edge in edges:
                    if edge.id:
                        peer_ids.setdefault(edge.typename or rel.peer, set()).add(edge.id)
        page_size = self.client.pagination_size
        for kind, ids in peer_ids.items():
            peer_model = getattr(self, kind, None)
            if peer_model is None:
                continue
            missing = sorted(
                key for key in ids if self.client.store.get(key=key, kind=kind, raise_when_missing=False) is None
            )
            selection = _field_selection(self.schema.get(kind), list(peer_model._identifiers))
            for start in range(0, len(missing), page_size):
                chunk = missing[start : start + page_size]
                self.client.filters(
                    kind=kind,
                    ids=chunk,
                    limit=len(chunk),
                    populate_store=True,
                    prefetch_relationships="only" in selection,
                    **selection,
                )

    def record_to_data(
        self,
        record: dict[str, Any],
        element: SchemaMappingModel,  # noqa: ARG002
        model: type[DiffSyncModel],  # noqa: ARG002
    ) -> dict[str, Any]:
        """Return the record unchanged: `model_loader` converts each node to model data before filtering."""
        return dict(record)

    def record_source_id(self, record: Any) -> str | None:
        """Return the node ID of a converted record (`local_id`), which the filters and transforms see."""
        value = record.get("local_id") if isinstance(record, Mapping) else None
        return None if value is None else str(value)

    def _store_node(self, item: DiffSyncModel) -> DiffSyncModel:
        """Store `item` as `update_or_add_model_instance` does, and detect a second node with its identity.

        A record stored earlier with the same `local_id` is the same node (a peer stored while
        resolving a reference), and is updated. A record from another node with the same unique
        ID is, on the source side, a `duplicate_source_identity` (`ObjectAlreadyExists`), and,
        on the destination side, a destination identity ambiguity; the stored record is updated
        with the later node's values, as before.
        """
        kind, unique_id = item.get_type(), item.get_unique_id()
        try:
            existing = self.store.get(model=kind, identifier=unique_id)
        except ObjectNotFound:
            existing = None
        if existing is not None:
            existing_id, node_id = getattr(existing, "local_id", None), getattr(item, "local_id", None)
            if existing_id is not None and node_id is not None and str(existing_id) != str(node_id):
                if self.target == "source":
                    msg = f"Object {unique_id} already present"
                    raise ObjectAlreadyExists(msg, item)
                _, seen = self._identity_nodes.setdefault((kind, unique_id), (dict(item.get_identifiers()), []))
                for value in (str(existing_id), str(node_id)):
                    if value not in seen:
                        seen.append(value)
        stored, _ = self.update_or_add_model_instance(item)
        return stored

    @property
    def _identity_nodes(self) -> dict[tuple[str, str], tuple[dict[str, Any], list[str]]]:
        """The node IDs of each (kind, unique ID) that more than one destination node holds, in read order."""
        return self.__dict__.setdefault("_destination_identity_nodes", {})

    @property
    def destination_identity_ambiguities(self) -> list[DestinationIdentityAmbiguity]:
        """Each mapped identity that two or more destination nodes hold, in the order they were read.

        Only the full read of a kind by `model_loader` records them; an incremental read
        through the cache does not (spec 007, `destination_identity_ambiguous`).
        """
        return [
            DestinationIdentityAmbiguity(kind=kind, unique_id=unique_id, identity=identity, node_ids=tuple(node_ids))
            for (kind, unique_id), (identity, node_ids) in self._identity_nodes.items()
        ]

    def _resolve_peer_unique_id(
        self,
        *,
        parent_node: InfrahubNodeSync,
        rel_name: str,
        peer_node: InfrahubNodeSync,
    ) -> str | None:
        """Resolve a peer node to its DiffSync unique_id.

        Returns None if the peer cannot be mapped (no DiffSync model).
        Raises ``PeerIdentifierError`` otherwise so the operator sees actionable
        context instead of a bare ``KeyError``.
        """
        peer_kind = peer_node.get_kind()
        peer_model = getattr(self, peer_kind, None)
        if not peer_model:
            logger.warning("Unable to map '%s' with kind '%s' - Ignored", peer_node, peer_kind)
            return None

        peer_id = str(peer_node.id)
        cache_key = (peer_kind, peer_id)
        hydration_attempted = cache_key in self._peer_unique_ids
        identifiers = tuple(peer_model._identifiers)
        if hydration_attempted:
            cached_unique_id = self._peer_unique_ids[cache_key]
            if cached_unique_id is not None:
                self._reconcile_peer_sdk_alias(
                    peer_kind=peer_kind,
                    peer_id=peer_id,
                    unique_id=cached_unique_id,
                    identifiers=identifiers,
                )
                return cached_unique_id

        peer_data = self.infrahub_node_to_diffsync(peer_node, identifiers=identifiers)
        verified_null_identifiers: frozenset[str] = frozenset()
        missing = _unresolved_peer_identifiers(
            peer_data,
            identifiers,
            verified_null_identifiers=verified_null_identifiers,
        )
        hydrated = False
        if missing and not hydration_attempted:
            try:
                hydrated_peer = self.client.get(
                    id=peer_node.id,
                    kind=peer_kind,
                    populate_store=False,
                    **_field_selection(self.schema.get(peer_kind), list(identifiers)),
                )
            except NodeNotFoundError:
                hydrated_peer = None
            if hydrated_peer is not None:
                hydrated = True
                hydrated_peer_data = self.infrahub_node_to_diffsync(hydrated_peer, identifiers=identifiers)
                hydrated_peer_schema = self.schema.get(hydrated_peer.get_kind())
                attribute_names = {attribute.name for attribute in getattr(hydrated_peer_schema, "attributes", ())}
                # Top-level model loads are full fetches. Peer payloads may be shallow,
                # so only this successful hydration can verify a nullable attribute.
                verified_null_identifiers = frozenset(
                    identifier
                    for identifier in missing
                    if identifier in attribute_names
                    and identifier in hydrated_peer_data
                    and hydrated_peer_data[identifier] is None
                )
                hydrated_identifiers = {
                    identifier: hydrated_peer_data[identifier]
                    for identifier in identifiers
                    if hydrated_peer_data.get(identifier) is not None or identifier in verified_null_identifiers
                }
                peer_data = {**peer_data, **hydrated_identifiers}
            missing = _unresolved_peer_identifiers(
                peer_data,
                identifiers,
                verified_null_identifiers=verified_null_identifiers,
            )
        if missing:
            err = PeerIdentifierError(
                parent_kind=parent_node.get_kind(),
                parent_id=str(getattr(parent_node, "id", None)),
                rel_name=rel_name,
                peer_kind=peer_kind,
                peer_id=str(getattr(peer_node, "id", None)),
                identifiers=identifiers,
                missing_keys=missing,
                present_keys=tuple(peer_data.keys()),
            )
            self._peer_unique_ids[cache_key] = None
            raise err

        # Conversion runs before model_loader filters and transforms records. Only the
        # loader may add models to the DiffSync store, so excluded peers stay excluded.
        unique_id = peer_model.create_unique_id(**{k: peer_data[k] for k in identifiers})

        # Identifier-only hydration is deliberately adapter-local: inserting its
        # narrow result into the shared SDK store can replace a fuller node that
        # was loaded earlier. Reconciliation chooses only nodes that carry the
        # complete DiffSync identity.
        self._reconcile_peer_sdk_alias(
            peer_kind=peer_kind,
            peer_id=peer_id,
            unique_id=unique_id,
            identifiers=identifiers,
            fallback_node=None if hydrated else peer_node,
        )
        self._peer_unique_ids[cache_key] = unique_id
        if verified_null_identifiers:
            logger.warning(
                "Resolved peer %s[%s] with verified null attribute identifier(s): %s",
                peer_kind,
                peer_id,
                sorted(verified_null_identifiers),
            )
        return unique_id

    def _reconcile_peer_sdk_alias(
        self,
        *,
        peer_kind: str,
        peer_id: str,
        unique_id: str,
        identifiers: tuple[str, ...],
        fallback_node: InfrahubNodeSync | None = None,
    ) -> None:
        """Point SDK UUID and identity lookups at a complete cached peer."""
        sdk_peer_by_uuid = self.client.store.get(key=peer_id, kind=peer_kind, raise_when_missing=False)
        sdk_peer_by_identity = self.client.store.get(key=unique_id, kind=peer_kind, raise_when_missing=False)
        sdk_peer = next(
            (
                peer
                for peer in (sdk_peer_by_uuid, sdk_peer_by_identity, fallback_node)
                if peer is not None and _sdk_node_has_identifiers(peer, identifiers, self.schema.get(peer.get_kind()))
            ),
            None,
        )
        if sdk_peer is None:
            # This is the hydration-only path: a non-hydrated success supplies
            # an identity-complete fallback. Leave two shallow store entries untouched.
            return
        if sdk_peer_by_uuid is sdk_peer and sdk_peer_by_identity is sdk_peer:
            return
        self.client.store.set(key=unique_id, node=sdk_peer)

    def _skip_unmapped_peer(self, reference: RelatedNodeSync) -> bool:
        """Return whether a peer reference names a kind that has no DiffSync model, after a warning.

        Such a peer cannot be converted, so it is skipped without being read. A reference
        without a kind is resolved as before.
        """
        kind = getattr(reference, "typename", None)
        if kind and getattr(self, kind, None) is None:
            logger.warning("Unable to map '%s' with kind '%s' - Ignored", reference.id, kind)
            return True
        return False

    def infrahub_node_to_diffsync(
        self,
        node: InfrahubNodeSync,
        *,
        mapped: dict[str, MappedFields] | None = None,
        identifiers: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """
        Convert an Infrahub node into a dictionary suitable for creating a DiffSyncModel.

        Handles attribute conversion and relationship resolution. `mapped` is the per-read
        memo `_mapped_fields` fills; without it the mapped fields are computed for this node.
        """
        data: dict[str, Any] = {"local_id": str(node.id)}
        attr_names, relationships = self._mapped_fields(node.get_kind(), mapped)

        # A peer can be a projection. Read just its loaded identity components;
        # the caller fetches missing ones once. Top-level conversion stays strict.
        if identifiers is not None:
            attr_names = [name for name in attr_names if name in identifiers and _peer_field_loaded(node, name)]
            relationships = [
                (rel, schema)
                for rel, schema in relationships
                if rel.name in identifiers and _peer_field_loaded(node, rel.name)
            ]
        for attr_name in attr_names:
            attr = getattr(node, attr_name)
            val = attr.value
            # IP types come back from the Infrahub SDK as ipaddress
            # objects; DiffSync models store them as their string form
            # (e.g. "10.0.0.1/32"), so normalise here. Other non-string
            # kinds — List, Number, Boolean, DateTime — pass through
            # unchanged: stringifying them turns a real list `[]` into
            # the four-character literal `"[]"`, which then fails
            # Pydantic validation on `list[str]`-typed fields.
            if isinstance(
                val,
                (ipaddress.IPv4Interface, ipaddress.IPv6Interface, ipaddress.IPv4Network, ipaddress.IPv6Network),
            ):
                data[attr_name] = str(val)
            else:
                data[attr_name] = val

        for rel_schema, peer_schema in relationships:
            if rel_schema.cardinality == "one":
                rel: RelatedNodeSync = getattr(node, rel_schema.name)
                if not rel.id or self._skip_unmapped_peer(rel):
                    continue
                peer_node = resolve_peer_node(
                    key=rel.id,
                    rel_schema=rel_schema,
                    peer_schema=peer_schema,
                    store=self.client.store,
                    client=self.client,
                    fallback=True,
                )
                if not peer_node:
                    continue
                unique_id = self._resolve_peer_unique_id(
                    parent_node=node, rel_name=rel_schema.name, peer_node=peer_node
                )
                if unique_id is None:
                    continue
                data[rel_schema.name] = unique_id

            elif rel_schema.cardinality == "many":
                values = []
                rel_manager: RelationshipManagerSync = getattr(node, rel_schema.name)
                if not rel_manager.initialized:
                    rel_manager.fetch()
                for peer in rel_manager.peers:
                    if self._skip_unmapped_peer(peer):
                        continue
                    peer_node = resolve_peer_node(
                        key=peer.id,
                        rel_schema=rel_schema,
                        peer_schema=peer_schema,
                        store=self.client.store,
                        client=self.client,
                        fallback=True,
                    )
                    if not peer_node:
                        continue
                    unique_id = self._resolve_peer_unique_id(
                        parent_node=node, rel_name=rel_schema.name, peer_node=peer_node
                    )
                    if unique_id is None:
                        continue
                    values.append(unique_id)
                data[rel_schema.name] = sorted(values)

        return data

    def _mapped_fields(self, node_kind: str, mapped: dict[str, MappedFields] | None) -> MappedFields:
        """The mapped attributes and relationships of `node_kind`, taken from `mapped` when it has them.

        The schema comes from the adapter's loaded mapping; the SDK schema manager is not
        consulted because a node built with an explicit schema is absent from its cache and a
        lookup there could fetch. `mapped` is a memo one read passes to every node it converts,
        keyed by node kind; it is filled the first time a kind is seen.
        """
        if mapped is not None and node_kind in mapped:
            return mapped[node_kind]
        node_schema = self.schema[node_kind]
        fields = (
            list(self._mapped_attribute_names(node_kind, node_schema)),
            list(self._mapped_relationships(node_kind, node_schema)),
        )
        if mapped is not None:
            mapped[node_kind] = fields
        return fields

    def _mapped_attribute_names(self, node_kind: str, node_schema: MainSchemaTypesAPI) -> Iterator[str]:
        """The attributes of `node_kind` the configuration maps."""
        for attr_name in node_schema.attribute_names:
            if has_field(config=self.config, name=node_kind, field=attr_name):
                yield attr_name

    def _mapped_relationships(
        self, node_kind: str, node_schema: MainSchemaTypesAPI
    ) -> Iterator[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]]:
        """The relationships of `node_kind` the configuration maps and whose peer kind the schema has, with that peer's schema."""
        for rel_schema in node_schema.relationships:
            if not has_field(config=self.config, name=node_kind, field=rel_schema.name):
                continue
            peer_schema = self.schema.get(rel_schema.peer)
            if peer_schema is not None:
                yield rel_schema, peer_schema

    def _reads_metadata(self, kind: str) -> bool:
        """Whether the full read of `kind` asks for metadata: only a destination kind of built-in nodes.

        The last changes a plan records are those of the fields its updates change, so
        `read_last_changes` reads them after the comparison, for the updated nodes only. The full
        read keeps the metadata only where it marks the nodes Infrahub created itself
        (`_record_builtin_node`).
        """
        return self.metadata_read and self.target == "destination" and kind in INFRAHUB_BUILTIN_NODE_KINDS

    def read_last_changes(
        self,
        operations: Sequence[PlannedOperation],
        changed: Mapping[str, Collection[str]] | None = None,
    ) -> None:
        """Read who last changed each field the plan's updates change, and when (spec 007 FR-007).

        One read by kind, one page of ids per request, of the nodes the updates name by their
        recorded destination id, with the metadata. `changed` maps an update's operation id to
        the fields the comparison found different; only those fields are selected, and an
        update with none is not read. Without `changed`, every field the update writes is
        selected. A plan that changes nothing reads nothing. Without metadata support
        (`metadata_read` is false) nothing is read.
        """
        if not self.metadata_read:
            return
        fields_by_kind: dict[str, dict[str, set[str]]] = {}
        for operation in operations:
            if operation.action != "update" or not operation.destination_id:
                continue
            if changed is not None:
                fields = set(changed.get(operation.operation_id, ()))
            else:
                fields = set(operation.payload or {})
                fields.update(reference.field for reference in operation.relationships or ())
            if not fields:
                continue
            fields_by_kind.setdefault(operation.kind, {}).setdefault(operation.destination_id, set()).update(fields)
        page_size = self.client.pagination_size
        for kind, fields_by_id in fields_by_kind.items():
            node_schema = self.schema.get(kind)
            if node_schema is None:
                continue
            known = {*node_schema.attribute_names, *node_schema.relationship_names}
            every_field = sorted(set().union(*fields_by_id.values()) & known)
            if not every_field:
                continue
            selection = _field_selection(node_schema, every_field)
            ids = sorted(fields_by_id)
            for start in range(0, len(ids), page_size):
                chunk = ids[start : start + page_size]
                for node in self.client.filters(
                    kind=kind,
                    ids=chunk,
                    limit=len(chunk),
                    populate_store=False,
                    include_metadata=True,
                    **selection,
                ):
                    self._record_last_changes(node, fields=fields_by_id.get(str(node.id), set()))

    def _record_last_changes(
        self,
        node: InfrahubNodeSync,
        *,
        mapped: dict[str, MappedFields] | None = None,
        fields: set[str] | None = None,
    ) -> None:
        """Keep the `updated_by` and `updated_at` of each mapped field of a node read with metadata.

        The fields are those `infrahub_node_to_diffsync` converts: mapped attributes, and mapped
        relationships whose peer kind the schema has. An attribute's values come from
        `node.<attribute>`; a cardinality-one relationship's from its edge; a cardinality-many
        relationship's from its most recently changed edge. A field Infrahub returned nothing
        for is kept as `NOT_RECORDED`. Nothing here reaches the DiffSync models. With `fields`,
        only those fields are kept: `read_last_changes` selects no other.
        """
        last_changes = self.last_changes
        node_id = str(node.id)
        attr_names, relationships = self._mapped_fields(node.get_kind(), mapped)
        if fields is not None:
            # A read of the fields the plan changes: only those were selected.
            attr_names = [name for name in attr_names if name in fields]
            relationships = [pair for pair in relationships if pair[0].name in fields]
        for attr_name in attr_names:
            attr = getattr(node, attr_name)
            last_changes[node_id, attr_name] = LastChange(
                updated_by=_recorded_account(attr.updated_by), updated_at=attr.updated_at
            )
        for rel_schema, _ in relationships:
            if rel_schema.cardinality == "one":
                change = _edge_last_change(getattr(node, rel_schema.name))
            elif rel_schema.cardinality == "many":
                rel_manager: RelationshipManagerSync = getattr(node, rel_schema.name)
                change = _latest_change(_edge_last_change(peer) for peer in rel_manager.peers)
            else:
                continue
            last_changes[node_id, rel_schema.name] = change

    def _record_builtin_node(self, node: InfrahubNodeSync) -> None:
        """Keep the id of a node read with metadata when Infrahub created it itself (research R2).

        Infrahub 1.11.9 names the creator `__system__` in the node metadata of a node it creates
        itself (`tests/data/infrahub_builtin_nodes/infrahub-1.11.9.json`), and also of some IPAM
        nodes that a sync imported. A node is therefore kept only when its kind is in
        `INFRAHUB_BUILTIN_NODE_KINDS` as well. The mark is read from the read that already
        returns the metadata; no request is added. Nothing here reaches the DiffSync models.
        """
        if node.get_kind() not in INFRAHUB_BUILTIN_NODE_KINDS:
            return
        metadata = node.get_node_metadata()
        creator = None if metadata is None else metadata.created_by
        if creator is None or creator.id != INFRAHUB_SYSTEM_ACCOUNT_ID:
            return
        if self._builtin_node_ids is None:
            self._builtin_node_ids = set()
        self._builtin_node_ids.add(str(node.id))

    def new_peer_resolver(self) -> PeerResolver:
        """Build the peer resolver for one apply (FR-014, AD086).

        The second member of the planned-write surface
        (`infrahub_sync.plan.write_surface.PlannedWriteDestination`). The engine calls this
        rather than constructing a `PeerResolver` itself: the destination that owns the
        resolver's dependency is the one that builds it.

        One resolver per apply, created at its start and discarded with it — never persisted,
        never shared between applies.
        """
        return PeerResolver(self)

    def validate_planned_payload_fields(self, operations: Sequence[PlannedOperation]) -> None:
        """Check every reviewed direct field and SDK input before the first write."""
        from infrahub_sync.plan.keying import refuse_destination_identity_collisions

        if not any(operation.action != "delete" for operation in operations):
            return
        schemas = self.client.schema.all(refresh=True)
        missing_by_kind: dict[str, set[str]] = {}
        faults_by_kind: dict[str, set[str]] = {}
        for operation in operations:
            if operation.action == "delete":
                continue
            schema = schemas.get(operation.kind)
            faults: set[str] = set()
            if isinstance(schema, NodeSchemaAPI):
                missing = self._unwritable_reviewed_fields(operation=operation, node_schema=schema)
                if not missing:
                    missing, faults = self._omitted_rendered_fields(operation=operation, node_schema=schema)
            else:
                missing = set(operation.payload or {})
            if missing:
                missing_by_kind.setdefault(operation.kind, set()).update(missing)
            if faults:
                faults_by_kind.setdefault(operation.kind, set()).update(faults)
        if missing_by_kind:
            msg = (
                f"The live destination schema cannot represent reviewed direct payload field(s) for "
                f"destination kind(s) {_fields_by_kind(missing_by_kind)}. The whole plan was refused before its "
                "first write; no destination write was attempted."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        if faults_by_kind:
            msg = (
                "An update empties a one-peer relationship, but the SDK mutation renders relationship field(s) "
                f"of destination kind(s) {_fields_by_kind(faults_by_kind)} as something other than the reviewed "
                "change: an emptied field must render as null, and no relationship the operation does not name "
                "may render. The whole plan was refused before its first write; no destination write was attempted."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        refuse_destination_identity_collisions(schema=schemas, operations=operations)

    @staticmethod
    def _reviewed_direct_fields(*, operation: PlannedOperation, node_schema: NodeSchemaAPI) -> set[str]:
        """Return direct payload fields, including nulls whose names became relationships.

        Derived plans put relationships in ``operation.relationships``. The legacy
        mandatory null relationship check remains at the operation boundary.
        """
        payload = operation.payload or {}
        mandatory_null_relationships = {
            relationship.name
            for relationship in node_schema.relationships
            if relationship.cardinality == "one"
            and not relationship.optional
            and relationship.name in payload
            and payload[relationship.name] is None
        }
        return set(payload) - mandatory_null_relationships

    @classmethod
    def _unwritable_reviewed_fields(cls, *, operation: PlannedOperation, node_schema: NodeSchemaAPI) -> set[str]:
        """Find direct fields that are absent or read-only in the current schema."""
        writable = {attribute.name for attribute in node_schema.attributes if not attribute.read_only}
        return cls._reviewed_direct_fields(operation=operation, node_schema=node_schema) - writable

    def _omitted_rendered_fields(
        self, *, operation: PlannedOperation, node_schema: NodeSchemaAPI
    ) -> tuple[set[str], set[str]]:
        """Find what the SDK would render differently from the reviewed operation.

        Returns the reviewed direct values the SDK would leave out of its mutation input, and
        the relationship fields whose render differs from an emptying update's reviewed change
        (`_emptied_render_faults`).
        """
        payload = operation.payload or {}
        data = self.client.schema.generate_payload_create(schema=node_schema, data=payload)
        node = self._planned_write_node(operation=operation, node_schema=node_schema, create_data=data)
        rendered_data = node._generate_input_data(exclude_hfid=True)["data"]["data"]
        omitted = {
            field
            for field in self._reviewed_direct_fields(operation=operation, node_schema=node_schema)
            if field not in rendered_data
        }
        return omitted, _emptied_render_faults(
            operation=operation, node_schema=node_schema, rendered_data=rendered_data
        )

    def _planned_write_node(
        self,
        *,
        operation: PlannedOperation,
        node_schema: NodeSchemaAPI,
        create_data: dict[str, Any],
        known_id: str | None = None,
    ) -> InfrahubNodeSync:
        """Build the SDK node a planned create or update renders its `Create` or `Update` from.

        `known_id` is the id the write is keyed by: the recorded destination id of an update
        (the default), or the id a resume found for a create.

        An update that empties a one-peer relationship, and only such an update, gets its
        destination id in the create data, so the SDK builds the node as an existing one; the
        SDK renders a relationship set to `None` as `null` only for an existing node
        (research R8). Every other operation is built as a new node, as before plan format 5,
        so its rendered input does not change.
        """
        emptied = _emptied_one_peer_fields(operation)
        if emptied:
            create_data = {**create_data, "id": operation.destination_id}
        node = self.client.create(kind=operation.kind, data=create_data)
        node_id = known_id if known_id is not None else operation.destination_id
        if operation.action == "update" or known_id is not None:
            # The id, set on the node rather than put into `data`. The SDK renders
            # `data["id"] = self.id` when the node carries one and only otherwise considers
            # `hfid`, so this is what makes the `Update` a keyed update of that exact node.
            # Putting `id` into the payload `data` instead would render it as the
            # attribute-shaped `id: {}` and key nothing.
            node.id = node_id
        for field in emptied:
            setattr(node, field, None)
        self._set_reviewed_null_attributes(node=node, operation=operation, node_schema=node_schema)
        return node

    @staticmethod
    def _set_reviewed_null_attributes(
        *, node: InfrahubNodeSync, operation: PlannedOperation, node_schema: NodeSchemaAPI
    ) -> None:
        """Mark reviewed null attributes as writes in the SDK mutation input."""
        payload = operation.payload or {}
        for attribute in node_schema.attributes:
            if attribute.name in payload and payload[attribute.name] is None:
                getattr(node, attribute.name).value = None

    def write_group_limits(self) -> WriteGroupLimits:
        """The batch size and the number of groups in flight of a grouped apply (spec 039, research R11).

        Read from the destination settings `write_batch_size` and `write_concurrency`; each is
        `DEFAULT_WRITE_BATCH_SIZE` or `DEFAULT_WRITE_CONCURRENCY` when the setting is absent.

        Raises:
            ValueError: a setting is not an integer of at least 1.
        """
        settings = getattr(self, "write_settings", None) or {}
        batch_size = infrahub_positive_int_setting("write_batch_size", settings.get("write_batch_size"))
        concurrency = infrahub_positive_int_setting("write_concurrency", settings.get("write_concurrency"))
        return WriteGroupLimits(
            batch_size=DEFAULT_WRITE_BATCH_SIZE if batch_size is None else batch_size,
            concurrency=DEFAULT_WRITE_CONCURRENCY if concurrency is None else concurrency,
        )

    def apply_planned_operation(self, *, operation: PlannedOperation, peers: PeerResolverProtocol) -> str:
        """Execute one planned operation. Returns the destination node id.

        The saved-plan write surface (FR-013), for a destination caller that applies one
        operation at a time. Stored order, payload and identity are taken exactly as recorded:
        nothing is recomputed, and neither side is extracted or loaded (FR-012).

        A `delete` raises `SkippedDeleteOperation` and never touches the destination. The raise
        is **defensive**: `Potenda.apply_plan` recognizes a delete in its own loop, records the
        identifier and never dispatches it here (AD055).

        The operation is prepared with `prepare_planned_write`, which runs every check before a
        write, and sent with `send_planned_group` as a group of one (spec 039, research R2): a
        create as `<Kind>Create`, an update as `<Kind>Update` by its recorded destination id.
        No `save(allow_upsert=True)` is sent (FR-007). The update carries every
        cardinality-many relationship as the plan's peer list, which `<Kind>Update` replaces, and
        `peers: []` empties it (research R1, fact 1; ADR 0012). An update whose current peers
        were read (ADR 0074) writes each cardinality-many relationship as a delta after its
        `Update`.

        Raises:
            SkippedDeleteOperation: the operation is a recorded delete.
            LineageNotResolvedError: `resolve_lineage` has not set this run's source, owner
                and protection, so no write is made for this operation.
            ReviewedPayloadFieldMissingError: the live schema or SDK mutation would omit
                a reviewed direct payload field, so no write is made for this operation.
            UnaccountedIdentityComponentError: a human-friendly-ID component of the
                destination kind is not accounted for by the payload and the operation.
            StaleDestinationIdError: the `Update` alias was answered `NODE_NOT_FOUND` with
                status 404: its id matches no node, and Infrahub created nothing.
            NullRelationshipValueError: a mandatory cardinality-one relationship is null
                in the planned payload.
            PeerNotFoundError: a peer identity matches no destination object.
            PeerAmbiguousError: a peer identity matches more than one.
            GraphQLError: Infrahub refused the mutation or a delta mutation.
        """
        if operation.action == "delete":
            msg = (
                f"Operation {operation.operation_id!r} is a delete of a {operation.kind!r} object. "
                "Applying deletes is not supported, so the delete was not executed and the "
                "destination was not touched."
            )
            raise SkippedDeleteOperation(msg)
        write = self.prepare_planned_write(operation=operation, position=0, peers=peers, existing_id=None)
        answer = self._send_group(writes=[write], stop=threading.Event())
        node_id = answer.confirmed.get(write.position)
        if node_id is None:
            raise answer.raises[write.position]
        peers.remember(operation.kind, operation.identity, node_id)
        return node_id

    def prepare_planned_write(  # every check of one write, in its order
        self,
        *,
        operation: PlannedOperation,
        position: int,
        peers: PeerResolverProtocol,
        existing_id: str | None,
    ) -> PreparedWrite:
        """Check and render one create or update, on the dispatching thread; send no mutation (spec 039).

        Every check runs here, in the order of the one-at-a-time write, and raises the same
        errors, each before any write. The operation's peers are resolved, and an update whose
        current peers are read (ADR 0074) sends that read. The input is rendered from
        `_planned_write_node` and `_generate_input_data(exclude_hfid=True)`, from a node built as
        new, so no unmapped optional one-peer relationship renders as `null` (FR-008).

        The write is an `Update` by `known_id` when the operation is an update (its recorded
        destination id) or when `existing_id` is set (the node a resume found for a create);
        otherwise a `Create`. A create with `existing_id` is prepared as an update: the owner goes
        only on the edges it adds, and the current-peer read and delta of ADR 0074 apply
        (FR-015). Its operation, and so its record entry, keeps the action `create`.

        `alone` marks an operation sent in a request of its own: a kind with file object support,
        an edge allocated from a resource pool, or at least `_LARGE_RELATIONSHIP_PEERS` peers of
        its cardinality-many relationships left to resolve (research R5).
        """
        if operation.action == "delete":
            msg = (
                f"Operation {operation.operation_id!r} is a delete of a {operation.kind!r} object. "
                "Applying deletes is not supported, so the delete was not executed and the "
                "destination was not touched."
            )
            raise SkippedDeleteOperation(msg)

        # Checked before the schema read and the peer lookups, so a refused operation reads and
        # writes nothing.
        lineage = self.lineage
        if lineage is None:
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} was refused: "
                "the import's source, owner and protection were not resolved before the write. "
                "No destination write was attempted."
            )
            raise LineageNotResolvedError(msg)

        known_id = existing_id if operation.action == "create" else operation.destination_id
        if operation.action == "update" and not known_id:
            msg = (
                f"Operation {operation.operation_id!r} is an update of a {operation.kind!r} node and carries no "
                "destination id, so it cannot be sent as an Update. No destination write was attempted."
            )
            raise TypeError(msg)
        as_update = known_id is not None

        # Preflight refreshed this cache once for the whole plan. Reuse the schema that
        # the SDK will render with; a fresh full-branch download per operation is costly
        # and cannot prevent a server-side schema change between this check and the write.
        node_schema = self.client.schema.all().get(operation.kind)
        if node_schema is None and operation.payload:
            fields = ", ".join(repr(field) for field in sorted(operation.payload))
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} "
                f"would omit reviewed direct payload field(s) {fields} because the live schema "
                "no longer declares the kind. No write was made for this operation."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        if not isinstance(node_schema, NodeSchemaAPI):
            msg = f"Expected NodeSchemaAPI for {operation.kind}, got {type(node_schema).__name__}"
            raise TypeError(msg)

        # The payload is `keys` union `source_attrs`, so it already carries the identity
        # components the write keys on (AD042). Derived plans put relationships in
        # `operation.relationships`; a null payload field is reviewed as an attribute.
        # Keep the legacy mandatory null relationship error for hand-built artifacts.
        payload = operation.payload or {}
        missing_fields = self._unwritable_reviewed_fields(operation=operation, node_schema=node_schema)
        if missing_fields:
            fields = ", ".join(repr(field) for field in sorted(missing_fields))
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} "
                f"would omit reviewed direct payload field(s) {fields} because the live schema "
                "does not declare them as writable attributes. No write was made for this operation."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        emptied = set(_emptied_one_peer_fields(operation))
        null_to_one_relationships = [
            relationship
            for relationship in node_schema.relationships
            if relationship.cardinality == "one"
            and ((relationship.name in payload and payload[relationship.name] is None) or relationship.name in emptied)
        ]
        mandatory_null_fields = sorted(
            relationship.name for relationship in null_to_one_relationships if not relationship.optional
        )
        if mandatory_null_fields:
            fields = ", ".join(repr(field) for field in mandatory_null_fields)
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} carries "
                f"null for mandatory cardinality-one relationship field(s) {fields}. The operation "
                "was refused before SDK rendering and no destination write was attempted."
            )
            raise NullRelationshipValueError(msg)

        data: dict[str, Any] = dict(payload)
        references = list(operation.relationships or ())
        _refuse_partial_key_peer_filter(operation, self.schema)
        owner_id = None if lineage.owner is None else lineage.owner.id
        # An emptied relationship adds no edge, so it needs no read of the current peers.
        written_references = [reference for reference in references if not reference.empties_one_peer]
        # Counted before the resolver's memo is filled, for creates and updates alike.
        large = _peers_to_resolve(written_references, peers) >= _LARGE_RELATIONSHIP_PEERS
        current_node = self._resolve_peers_in_batches(
            operation=operation,
            node_schema=node_schema,
            references=written_references,
            peers=peers,
            owner_id=owner_id,
            known_id=known_id,
        )
        for reference in references:
            if reference.empties_one_peer:
                # Written as `null` on the node below, never as an entry in the data.
                continue
            peer_ids = [
                peers.resolve(
                    peer_kind=reference.peer_kind,
                    identity=peer,
                    referring_operation_id=operation.operation_id,
                )
                for peer in reference.peers
            ]
            data[reference.field] = peer_ids[0] if reference.cardinality == "one" else peer_ids

        if operation.action == "create":
            # Creates only, on the plan's action. A create is matched by the destination on the
            # human-friendly-ID components it carries, so both checks are conditions of the
            # write; an update is keyed by its recorded id and those components key nothing for
            # it. Coverage first, from the same function plan derivation uses; then AD051 for
            # values, because it is the check that can name the missing component. Both run
            # before `client.create` and read the cached schema and the operation alone.
            reason = writable_convergence_reason(
                node=node_schema,
                identity_fields=operation.identity,
                mapped_fields=data,
                schemas=self.schema,
                identity=operation.identity,
                check_values=_has_unwritable_hfid_component(node_schema),
            )
            if reason:
                msg = (
                    f"Operation {operation.operation_id!r} for destination kind {operation.kind!r}: {reason}. "
                    "No destination write was attempted."
                )
                raise UnkeyedCreateRefusedError(msg)
            refuse_unkeyed_create_coverage(operation, node=node_schema, schemas=self.schema)
            if not _has_unwritable_hfid_component(node_schema):
                self._assert_identity_components_accounted_for(node_schema=node_schema, data=data, operation=operation)

        source_id = lineage.source.id
        # `None` leaves the `is_protected` key out of the payload, so a value protected earlier
        # keeps its flag; the flag is sent only when the sync configuration turns `protect` on (FR-006).
        is_protected = True if lineage.protect else None
        # The owner goes on every value a create writes. An update sends it on no attribute,
        # so the server keeps the owner each value holds, including an empty one (FR-002);
        # it goes only on the relationship edges the update adds, because an edge the update
        # sends again keeps the owner it holds.
        create_data = self.client.schema.generate_payload_create(
            schema=node_schema,
            data=data,
            source=source_id,
            owner=None if as_update else owner_id,
            is_protected=is_protected,
        )
        if as_update and owner_id is not None and written_references:
            self._set_owner_on_added_edges(
                create_data=create_data,
                operation=operation,
                node_schema=node_schema,
                references=written_references,
                owner_id=owner_id,
                current_node=current_node,
                known_id=known_id,
            )
        pool_edge = _has_pool_edge(create_data, node_schema)
        clear_lineage_on_pool_edges(create_data, node_schema)
        deltas = _relationship_deltas(references=written_references, create_data=create_data, current_node=current_node)
        node = self._planned_write_node(
            operation=operation, node_schema=node_schema, create_data=create_data, known_id=known_id
        )
        # generate_payload_create retains unknown keys as empty dictionaries. The node
        # drops them while building the input to the mutation, so check that final input.
        input_data = node._generate_input_data(exclude_hfid=True)
        rendered_data = input_data["data"]["data"]
        missing_fields = {
            field
            for field in self._reviewed_direct_fields(operation=operation, node_schema=node_schema)
            if field not in rendered_data
        }
        if missing_fields:
            fields = ", ".join(repr(field) for field in sorted(missing_fields))
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} "
                f"would omit reviewed direct payload field(s) {fields} from the SDK mutation. "
                "No write was made for this operation."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        render_faults = _emptied_render_faults(
            operation=operation, node_schema=node_schema, rendered_data=rendered_data
        )
        if render_faults:
            fields = ", ".join(repr(field) for field in sorted(render_faults))
            msg = (
                f"Operation {operation.operation_id!r} for destination kind {operation.kind!r} empties a "
                f"one-peer relationship, but the SDK mutation renders relationship field(s) {fields} as "
                "something other than the reviewed change: an emptied field must render as null, and no "
                "relationship the operation does not name may render. No write was made for this operation."
            )
            raise ReviewedPayloadFieldMissingError(msg)
        if node_schema.supports_file_object:
            # Before spec 039, `save(allow_upsert=True)` refused every planned write of such a kind
            # on the client, before any request, because a planned payload carries no file content
            # (research R5). The same refusal, with the SDK's class and text, at the same point:
            # after every check of the write, where `save` ran.
            msg = (
                f"Cannot create {node_schema.kind} without file content. Use upload_from_path() or "
                "upload_from_bytes() to provide file content before saving."
            )
            raise ValueError(msg)
        # Built here, on the dispatching thread, so a worker thread finds them ready: the client of
        # mutation requests, and the values a refusal's message is redacted with (the registry of
        # the run's secrets is a context variable, which a worker thread does not inherit).
        self._mutation_client()
        self._message_secrets = _message_secrets(self.client)
        return PreparedWrite(
            position=position,
            operation=operation,
            mutation=f"{node_schema.kind}{'Update' if as_update else 'Create'}",
            input_data=input_data,
            query=node._generate_mutation_query(),
            deltas=tuple(deltas),
            # A kind with file object support is refused above, so that case is not reached here
            # (research R5).
            alone=large or pool_edge or node_schema.supports_file_object,
            known_id=known_id,
            transient_resend=not pool_edge
            and _PROFILES_RELATIONSHIP not in rendered_data
            and not _REREAD_AFTER_COMMIT_KINDS & {node_schema.kind, *node_schema.inherit_from},
        )

    def send_planned_group(self, writes: Sequence[PreparedWrite], stop: threading.Event) -> GroupOutcome:
        """Send one request with one aliased mutation per write, then the deltas of each confirmed `Update`.

        The request is rendered with the SDK's public renderers and sent through `_post` of a
        second SDK client whose resends are off (research R4, R8), so the answer's `data` and
        `errors` are both read: each alias `m<i>` whose `data` holds its node's id confirms its
        write, also beside errors; an error whose `path[0]` is an alias refuses that write; any
        other alias is not confirmed. A refused write has `wrote = None`, except an `Update`
        answered `NODE_NOT_FOUND` with status 404, which proves nothing was written (research R1).
        A write refused with a transient database error is sent again alone, at most
        `TRANSIENT_RESEND_LIMIT` times (`_resend_after_transient_error`), and `GroupOutcome.resends`
        counts these requests. A confirmed `Update`'s ADR 0074 deltas follow, through the same raw request.

        May run on a worker thread: touches no resolver, store, progress observer or lock. Reads
        `stop` before every request and sends nothing once it is set.
        """
        answer = self._send_group(writes=writes, stop=stop)
        return GroupOutcome(
            confirmed=answer.confirmed,
            refused=answer.refused,
            unconfirmed=answer.unconfirmed,
            errors=answer.raises,
            resends=answer.resends,
        )

    def read_planned_peers(
        self,
        operations: Sequence[PlannedOperation],
        peers: PeerResolverProtocol,
        *,
        unanswered: Callable[[str, Mapping[str, Any]], bool],
    ) -> int:
        """Resolve the peers of the next operations of a grouped apply with one read per kind (spec 039, research R15).

        Runs on the dispatching thread, before the first of `operations` is prepared, and sends
        no mutation. The peers of the leading operations are collected, by kind, up to the first
        operation with at least `_LARGE_RELATIONSHIP_PEERS` peers to resolve: that operation's
        own preparation counts its peers, so it is still sent alone and still reads its current
        peers (research R5). A peer for which `unanswered(kind, identity)` is true, because an
        operation of the plan whose answer has not come writes it, is left out: it is resolved
        after that answer, as before. Each kind with at least two peers to resolve is read
        through `PeerResolver.prime`; a peer it does not settle is still resolved alone by the
        preparation, with the same errors.

        Returns how many of the leading `operations` were covered. Only the Infrahub resolver
        is read this way; for another resolver this reads nothing and returns 0.
        """
        if not isinstance(peers, PeerResolver):
            return 0
        by_kind: dict[str, list[Mapping[str, Any]]] = {}
        covered = 0
        for operation in operations:
            references = [reference for reference in operation.relationships or () if not reference.empties_one_peer]
            if _peers_to_resolve(references, peers) >= _LARGE_RELATIONSHIP_PEERS:
                break
            for reference in references:
                by_kind.setdefault(reference.peer_kind, []).extend(
                    peer for peer in reference.peers if not unanswered(reference.peer_kind, peer)
                )
            covered += 1
        for peer_kind, identities in by_kind.items():
            peers.prime(peer_kind=peer_kind, identities=identities, minimum=2)
        return covered

    def existing_create_ids(
        self, operations: Sequence[PlannedOperation], peers: PeerResolverProtocol
    ) -> Mapping[str, ExistingNode]:
        """For each create of a resume, whether a node already holds its key (spec 039, research R10).

        The key is the first one the create's coverage check finds complete: the human-friendly
        ID, then each uniqueness constraint (`first_complete_key`). An attribute component is
        filtered on its planned value, a relationship component on the id of its resolved peer.
        The creates of one kind and one key are read in one query (`client.filters`, which reads
        its pages), with the properties of the key's values (`property=True`), and each node is
        matched on its whole key (`_create_filters`, `_node_create_key`).

        A found node is `one` when the `source` of each of its key attribute values is the run's
        source (`lineage.source.id`, ADR 0031), or of each key relationship edge for a key with
        no attribute; otherwise `not_imported`. A key that cannot be read, because a component has
        no value, names a peer that does not resolve to one node, or is not a relationship of
        cardinality one, is `unfilterable`: never "no node", which would send a second create.

        Runs on the dispatching thread and sends no mutation. An error of the read propagates.
        """
        lineage = self.lineage
        source_id = None if lineage is None else lineage.source.id
        found: dict[str, ExistingNode] = {}
        shapes: dict[tuple[str, tuple[_KeyComponent, ...]], list[tuple[PlannedOperation, dict[str, Any]]]] = {}
        planned_keys: dict[str, tuple[str, ...]] = {}
        for operation in operations:
            if operation.action != "create":
                continue
            node_schema = self.client.schema.all().get(operation.kind)
            if not isinstance(node_schema, NodeSchemaAPI):
                found[operation.operation_id] = ExistingNode.unfilterable_on(
                    "(none: the destination does not declare the kind)"
                )
                continue
            keyed = self._resume_key(operation, node_schema, peers)
            if isinstance(keyed, ExistingNode):
                found[operation.operation_id] = keyed
                continue
            components, key, values = keyed
            planned_keys[operation.operation_id] = values
            shapes.setdefault((operation.kind, components), []).append((operation, key))
        for (kind, components), keyed_operations in shapes.items():
            kind_operations = [operation for operation, _ in keyed_operations]
            keys: dict[str, tuple[str, ...] | None] = {
                operation.operation_id: planned_keys[operation.operation_id] for operation in kind_operations
            }
            node_schema = self.client.schema.all()[kind]
            numeric = _numeric_attributes(node_schema)
            names = {name for name, _ in components}
            exclude = [
                *(name for name in node_schema.attribute_names if name not in names),
                *(name for name in node_schema.relationship_names if name not in names),
            ]
            index: dict[tuple[str, ...], list[InfrahubNodeSync]] = {}
            for node in self.client.filters(
                kind=kind,
                populate_store=False,
                property=True,
                exclude=exclude,
                **_create_filters(components, kind_operations, keys),
            ):
                node_key = _node_create_key(node, components, numeric)
                if node_key is not None:
                    index.setdefault(node_key, []).append(node)
            for operation, key in keyed_operations:
                matched = index.get(planned_keys[operation.operation_id], [])
                if len(matched) > 1:
                    found[operation.operation_id] = ExistingNode.several(len(matched), key=key)
                elif matched:
                    node = matched[0]
                    imported = source_id is not None and _key_sources(node, components) == {source_id}
                    node_id = str(node.id)
                    found[operation.operation_id] = (
                        ExistingNode.one(node_id, key=key) if imported else ExistingNode.not_imported(node_id, key=key)
                    )
                else:
                    found[operation.operation_id] = ExistingNode.none
        return found

    def _resume_key(
        self, operation: PlannedOperation, node_schema: NodeSchemaAPI, peers: PeerResolverProtocol
    ) -> tuple[tuple[_KeyComponent, ...], dict[str, Any], tuple[str, ...]] | ExistingNode:
        """The key a resume reads one create on: its components, its readable form and its values.

        Returns `ExistingNode.unfilterable_on(component)` when the key cannot be read.
        """
        paths = self._create_key_paths(operation, node_schema)
        if not paths:
            return ExistingNode.unfilterable_on("(none: no key of the kind is complete for this create)")
        cardinality = {relationship.name: relationship.cardinality for relationship in node_schema.relationships}
        references = {reference.field: reference for reference in operation.relationships or ()}
        components: list[_KeyComponent] = []
        key: dict[str, Any] = {}
        values: list[str] = []
        for path in paths:
            name = path.split(_COMPONENT_PATH_SEPARATOR, 1)[0]
            if name in key:
                continue
            if name in cardinality:
                reference = references.get(name)
                if cardinality[name] != "one" or reference is None or len(reference.peers) != 1:
                    return ExistingNode.unfilterable_on(name)
                try:
                    peer_id = peers.resolve(
                        peer_kind=reference.peer_kind,
                        identity=reference.peers[0],
                        referring_operation_id=operation.operation_id,
                    )
                except (PeerNotFoundError, PeerAmbiguousError):
                    return ExistingNode.unfilterable_on(name)
                components.append((name, True))
                key[name] = dict(reference.peers[0])
                values.append(str(peer_id))
            else:
                value = _planned_attribute_value(operation, name)
                if not is_usable_component_value(value):
                    return ExistingNode.unfilterable_on(path)
                components.append((name, False))
                key[name] = value
                values.append(_key_text(value, numeric=name in _numeric_attributes(node_schema)))
        return tuple(components), key, tuple(values)

    def _create_key_paths(self, operation: PlannedOperation, node_schema: NodeSchemaAPI) -> list[str] | None:
        """The key a create is matched on: the first one its create coverage check finds complete.

        The human-friendly ID, then each uniqueness constraint (`first_complete_key`). The resume's
        existence check (`existing_create_ids`) and the `verify` read (`read_planned_nodes`) both
        match a create on this key, so they find the same node: a kind whose human-friendly ID
        holds a value the server allocates is matched on the constraint its create covers.
        `None` when no key is complete.
        """
        mapped = set(operation.payload or {})
        mapped.update(reference.field for reference in operation.relationships or () if not reference.empties_one_peer)
        return first_complete_key(
            node=node_schema,
            identity_fields=operation.identity,
            mapped_fields=mapped,
            schemas=self.schema,
            identity=operation.identity,
            check_values=_has_unwritable_hfid_component(node_schema),
        )

    def _mutation_client(self) -> InfrahubClientSync:
        """The SDK client of mutation requests: the adapter client's configuration, without its resends.

        `rate_limit_retry_enabled` and `retry_on_failure` are false: the SDK's resend after HTTP
        429 cannot read a stop signal, and a mutation sent again after a timeout could write
        twice (research R4, R11). The adapter's own client keeps its resends for reads.
        """
        with _MUTATION_CLIENT_LOCK:
            client = getattr(self, "_group_client", None)
            if client is None:
                config = self.client.config.model_copy(
                    update={"rate_limit_retry_enabled": False, "retry_on_failure": False}
                )
                client = InfrahubClientSync(config=config)
                self._group_client = client
        return client

    def _shed_resend_policy(self) -> _ShedResendPolicy:
        """The four `rate_limit_*` settings of the adapter's resend after a shed HTTP 429, or their defaults.

        Read from the destination settings; each absent setting takes the SDK's default, except
        `rate_limit_max_retries`, which takes the SDK's environment variable
        `INFRAHUB_RATE_LIMIT_MAX_RETRIES`, else 30 (research R11). The settings are checked when a
        configuration is registered (task T033 of spec 039); the SDK refuses a variable that is not
        an integer of at least 0 when the adapter builds its client.
        """
        settings = getattr(self, "write_settings", None) or {}

        def setting(name: str, *, default: Any) -> Any:  # a setting is any YAML value
            value = settings.get(name)
            return default if value is None else value

        max_retries_default = _sdk_environment_value(_MAX_RETRIES_VARIABLE) or DEFAULT_RATE_LIMIT_MAX_RETRIES
        return _ShedResendPolicy(
            enabled=bool(setting("rate_limit_retry_enabled", default=True)),
            max_retries=int(setting("rate_limit_max_retries", default=max_retries_default)),
            backoff_base=float(setting("rate_limit_backoff_base", default=SDK_RATE_LIMIT_BACKOFF_BASE)),
            backoff_max=float(setting("rate_limit_backoff_max", default=_DEFAULT_RATE_LIMIT_BACKOFF_MAX)),
        )

    def _post_mutation(
        self, *, query: str, variables: Mapping[str, Any], tracker: str, stop: threading.Event
    ) -> httpx.Response:
        """Send one mutation request through the client of mutation requests and return the raw answer.

        An HTTP 429 answer with `X-Infrahub-Admission: shed` was written before any handler ran,
        so the request is sent again after the wait the answer gives (research R8, FR-021): at
        most `rate_limit_max_retries` times, each wait at most `rate_limit_backoff_max`. The wait
        is `stop.wait(delay)`, so the stop signal ends it, and nothing is sent after it. Every
        other answer, an HTTP 429 without the header included, is returned as it is.

        Raises:
            _ShedAnswerError: the last answer was a shed HTTP 429 and no resend follows, because the
                resends are used up or off, or the stop signal was set during the wait. None of
                the request's mutations ran.
        """
        client = self._mutation_client()
        payload: dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = dict(variables)
        policy = self._shed_resend_policy()
        resends = 0
        while True:
            response = client._post(
                url=client._graphql_url(branch_name=client.default_branch),
                payload=payload,
                headers=client._request_headers(tracker=tracker),
            )
            if not _is_shed_answer(response):
                return response
            if not policy.enabled or resends >= policy.max_retries:
                msg = (
                    f"Not sent again: Infrahub answered HTTP 429 under load {resends + 1} time(s) before any "
                    "handler ran, so none of the mutations of this request ran."
                )
                raise _ShedAnswerError(msg, stopped=False)
            delay = policy.delay(resends, response.headers.get("Retry-After"))
            resends += 1
            if stop.wait(delay):
                msg = (
                    "Not sent again: the apply stopped while waiting to resend after HTTP 429, and none of the "
                    "mutations of this request ran."
                )
                raise _ShedAnswerError(msg, stopped=True)

    def _send_group(  # one branch for each kind of answer of research R4
        self, *, writes: Sequence[PreparedWrite], stop: threading.Event
    ) -> _GroupAnswer:
        """Send a group and read its answer into confirmed, refused and unconfirmed writes, with the error of each."""
        answer = _GroupAnswer()
        if stop.is_set():
            for write in writes:
                answer.refuse(
                    write,
                    Refusal(message="Not sent: the apply stopped before this request.", wrote=False, sent=False),
                    None,
                )
            return answer
        query, variables = _render_group_request(writes)
        secrets = getattr(self, "_message_secrets", ())
        try:
            response = self._post_mutation(query=query, variables=variables, tracker=_GROUP_TRACKER, stop=stop)
        except _ShedAnswerError as shed:
            # Only shed answers were received, so no mutation of the group ran (research R8). When the
            # apply stopped during the wait, the group was not sent again: nothing refused it.
            refusal = Refusal(message=shed.message, wrote=False, sent=not shed.stopped)
            for write in writes:
                answer.refuse(write, refusal, WriteRequestShedError(shed.message))
            return answer
        except (InfrahubSDKError, httpx.HTTPError) as exc:
            for write in writes:
                answer.leave_unconfirmed(write, f"The request failed: {type(exc).__name__}.", exc)
            return answer
        try:
            body = _decode_mutation_answer(response)
        except (InfrahubSDKError, httpx.HTTPError) as exc:
            # Infrahub's own HTTP 401 or 403 is answered before any mutation of the request runs (research R4).
            refusal = _refused_before_execution(response, secrets) if isinstance(exc, AuthenticationError) else None
            for write in writes:
                if refusal is not None:
                    answer.refuse(write, refusal, exc)
                else:
                    answer.leave_unconfirmed(write, f"The request failed: {type(exc).__name__}.", exc)
            return answer
        parsed = _ParsedAnswer.of(body, len(writes))
        # A write refused with a transient database error is sent again alone, after the others are read.
        # Infrahub answers an alias's error inside HTTP 200; any other status proves nothing (FR-021).
        transient = [
            write
            for index, write in enumerate(writes)
            if parsed.read_alias(answer, write, index, request=(query, variables), secrets=secrets)
            and response.status_code == _HTTP_OK
        ]
        for write in transient:
            self._resend_after_transient_error(write=write, stop=stop, answer=answer, secrets=secrets)
        for write in writes:
            node_id = answer.confirmed.get(write.position)
            if node_id is None or not write.deltas:
                continue
            self._send_deltas(write=write, node_id=node_id, stop=stop, answer=answer, secrets=secrets)
        return answer

    def _resend_after_transient_error(
        self, *, write: PreparedWrite, stop: threading.Event, answer: _GroupAnswer, secrets: Sequence[str]
    ) -> None:
        """Send again, alone, a write Infrahub refused with a transient database error (decision of 2026-12-15).

        Each mutation of a group runs in its own database transaction, which the database rolls
        back on such an error, so the write wrote nothing (research R1). The same `<Kind>Create` or
        `<Kind>Update` is sent again, never the upsert, at most `TRANSIENT_RESEND_LIMIT` times,
        each after a short wait that the stop signal ends. Its answer is read as a group of one:
        a confirmed write is applied, a refusal stays a refusal with `wrote = None`, and a request
        that fails leaves the write unconfirmed. When the resends are used up, or the stop signal
        is set, the last refusal stands.

        `answer.resends` counts only a resend that Infrahub answered: not a resend whose transport
        failed, and not one answered only with a shed HTTP 429, which no handler read.
        """
        for attempt in range(TRANSIENT_RESEND_LIMIT):
            if stop.wait(_transient_resend_wait(attempt)):
                return
            query, variables = _render_group_request([write])
            try:
                response = self._post_mutation(query=query, variables=variables, tracker=_GROUP_TRACKER, stop=stop)
            except _ShedAnswerError:
                # No handler ran, so the resend wrote nothing either: the refusal of the last answer stands.
                return
            except (InfrahubSDKError, httpx.HTTPError) as exc:
                answer.leave_unconfirmed(
                    write, f"The resend after a transient database error failed: {type(exc).__name__}.", exc
                )
                return
            answer.resends += 1
            try:
                body = _decode_mutation_answer(response)
            except (InfrahubSDKError, httpx.HTTPError) as exc:
                answer.leave_unconfirmed(
                    write, f"The resend after a transient database error failed: {type(exc).__name__}.", exc
                )
                return
            again = _ParsedAnswer.of(body, 1).read_alias(answer, write, 0, request=(query, variables), secrets=secrets)
            if not again or response.status_code != _HTTP_OK:
                return

    def _send_deltas(
        self,
        *,
        write: PreparedWrite,
        node_id: str,
        stop: threading.Event,
        answer: _GroupAnswer,
        secrets: Sequence[str],
    ) -> None:
        """Send the ADR 0074 deltas of a confirmed `Update`; a failed or cut-short delta takes back its confirmation."""
        for delta in write.deltas:
            try:
                sent = self._write_relationship_delta(node_id=node_id, delta=delta, stop=stop)
            except _ShedAnswerError as shed:
                if shed.stopped:
                    sent = False
                else:
                    # The node's `Update` ran, and earlier pages may have: not proven unwritten.
                    error = WriteRequestShedError(shed.message)
                    error.wrote = None
                    message = f"A relationship change of {delta.field!r} failed after the node was written: {shed}"
                    answer.refuse(write, Refusal(message=_refusal_text(message, secrets), wrote=None), error)
                    return
            except (InfrahubSDKError, httpx.HTTPError) as exc:
                message = (
                    f"A relationship change of {delta.field!r} failed after the node was written: {_error_text(exc)}"
                )
                answer.refuse(write, Refusal(message=_refusal_text(message, secrets), wrote=None), exc)
                return
            if not sent:
                answer.leave_unconfirmed(
                    write, "The apply stopped before every relationship change of this update was sent.", None
                )
                return

    def _write_relationship_delta(self, *, node_id: str, delta: _RelationshipDelta, stop: threading.Event) -> bool:
        """Remove, then add, the peers of one cardinality-many relationship that change, one page per mutation.

        `RelationshipRemove` and `RelationshipAdd` change only the peers they name, so the peers
        the node keeps are not sent again. Each added edge carries the properties the upsert
        would have sent for it: the source, the owner and the protection. Each page is sent
        through the raw request of research R4, after a check of `stop`; returns `False` when
        `stop` cut the pages short.

        Raises:
            GraphQLError: Infrahub refused a page, or did not answer it with `ok`.
        """
        page_size = self.client.pagination_size
        for mutation, edges in (("RelationshipRemove", delta.removed), ("RelationshipAdd", delta.added)):
            for start in range(0, len(edges), page_size):
                if stop.is_set():
                    return False
                query = _RELATIONSHIP_DELTA_QUERY.format(mutation=mutation)
                variables = {"data": {"id": node_id, "name": delta.field, "nodes": edges[start : start + page_size]}}
                response = self._post_mutation(
                    query=query,
                    variables=variables,
                    tracker=f"mutation-relationship-{mutation.lower()}-{delta.field}",
                    stop=stop,
                )
                body = _decode_mutation_answer(response)
                if body.get("errors"):
                    raise _graphql_error(errors=body["errors"], query=query, variables=variables)
                data = body.get("data")
                result = data.get(mutation) if isinstance(data, Mapping) else None
                if not isinstance(result, Mapping) or result.get("ok") is not True:
                    msg = f"The destination did not answer {mutation} of {delta.field!r} with ok."
                    raise GraphQLError(errors=[{"message": msg}], query=query, variables=variables)
        return True

    def _resolve_peers_in_batches(
        self,
        *,
        operation: PlannedOperation,
        node_schema: NodeSchemaAPI,
        references: Sequence[RelationshipReference],
        peers: PeerResolverProtocol,
        owner_id: str | None,
        known_id: str | None,
    ) -> InfrahubNodeSync | _NotRead | None:
        """Fill the resolver's memo for the operation's peers with as few destination queries as possible.

        Only for the Infrahub resolver: a resolver of another destination adapter resolves each
        peer through `resolve`, as before.

        An update by `known_id` (its recorded destination id, or the id a resume found) reads the node's current peers once when its
        cardinality-many relationships hold at least `_LARGE_RELATIONSHIP_PEERS` peers that are
        not resolved yet, on any kind of node, and also when an owner is set, because the owner
        needs that read anyway. Each planned peer that is already a current peer is then
        resolved from that read, so only the new peers are queried. The remaining peers of each
        kind are resolved in batches (`PeerResolver.prime`).

        Returns the node read, None when the read found no node, or `_NOT_READ`.
        """
        current_node: InfrahubNodeSync | _NotRead | None = _NOT_READ
        if not isinstance(peers, PeerResolver):
            return current_node
        many = [reference for reference in references if reference.cardinality == "many"]
        if known_id and references:
            unresolved = sum(len(peers.pending(reference.peer_kind, reference.peers)) for reference in many)
            if unresolved >= _LARGE_RELATIONSHIP_PEERS or owner_id is not None:
                current_node = self._read_current_node(
                    operation=operation, node_schema=node_schema, references=references, known_id=known_id
                )
        if current_node is not None and not isinstance(current_node, _NotRead):
            for reference in many:
                peers.match_current_peers(
                    peer_kind=reference.peer_kind,
                    identities=reference.peers,
                    current=getattr(current_node, reference.field).peers,
                )
        by_kind: dict[str, list[Mapping[str, Any]]] = {}
        for reference in references:
            by_kind.setdefault(reference.peer_kind, []).extend(reference.peers)
        for peer_kind, identities in by_kind.items():
            peers.prime(peer_kind=peer_kind, identities=identities)
        return current_node

    def _read_current_node(
        self,
        *,
        operation: PlannedOperation,
        node_schema: NodeSchemaAPI,
        references: Sequence[RelationshipReference],
        known_id: str | None,
    ) -> InfrahubNodeSync | None:
        """Read the relationships an update writes from the destination node, and nothing else.

        One `client.get` by `known_id`. With `only`, each relationship comes with its peers
        as references (id, human-friendly ID and kind), and no attribute is selected. Without
        `only`, the request takes the shape `RelationshipManager.fetch()` uses: the
        cardinality-many relationships are included and every attribute and every other
        relationship is excluded; cardinality-one relationships come back without being
        included, because the SDK selects every one that is not excluded. `None` when the node
        does not exist: the `Update` by that id is then refused as a stale id.
        """
        written = [reference.field for reference in references]
        selection: dict[str, Any]
        if _SDK_SUPPORTS_ONLY:
            selection = {"only": list(dict.fromkeys(written))}
        else:
            selection = {
                "include": [reference.field for reference in references if reference.cardinality == "many"],
                "exclude": [
                    *node_schema.attribute_names,
                    *(name for name in node_schema.relationship_names if name not in written),
                ],
            }
        return self.client.get(
            kind=operation.kind,
            id=known_id,
            populate_store=False,
            raise_when_missing=False,
            **selection,
        )

    def _current_peer_ids(
        self,
        *,
        operation: PlannedOperation,
        node_schema: NodeSchemaAPI,
        references: Sequence[RelationshipReference],
        current_node: InfrahubNodeSync | _NotRead | None = None,
        known_id: str | None = None,
    ) -> dict[str, set[str]] | None:
        """Return the peer ids the destination node has now, for each relationship the update writes.

        Reads the node with `_read_current_node`, unless `current_node` holds that read already.
        `None` when the node does not exist, and no edge is then treated as added.
        """
        node = (
            self._read_current_node(
                operation=operation,
                node_schema=node_schema,
                references=references,
                known_id=known_id or operation.destination_id,
            )
            if isinstance(current_node, _NotRead)
            else current_node
        )
        if node is None:
            return None
        current: dict[str, set[str]] = {}
        for reference in references:
            related = getattr(node, reference.field)
            if reference.cardinality == "many":
                current[reference.field] = set(related.peer_ids)
            else:
                current[reference.field] = {related.id} if related.id else set()
        return current

    def read_planned_nodes(self, operations: Sequence[PlannedOperation]) -> dict[str, PlannedNodeRead]:
        """Read the destination node of each planned create and update, and write nothing (spec 016).

        Grouped by kind: the updates of one kind in one query by their recorded ids, and the
        creates of one kind (with any update of a plan that recorded no destination id) in one
        query per key shape, filtered on every key component: an attribute on its values, a
        relationship on its peers' ids. Each create is then matched exactly on every
        component, the way the destination matches the create's upsert. A relationship
        component is matched on the peer id the plan's peer resolves to. The key of a create is
        the first one its create coverage check finds complete (`_create_key_paths`), the key
        the resume's existence check reads, so a kind whose human-friendly ID the server
        allocates is read on the constraint its create covers. When no key is complete, a create
        is keyed on its human-friendly ID; a kind that declares none is keyed on the identity's
        direct values that are not null, as the peer resolver keys it, so each create of such a
        kind is keyed on the attributes it sets.

        A key that several destination nodes share is ambiguous, as the peer resolver refuses
        it: the read records no node for it and marks it `ambiguous`, never one of the nodes.

        Each planned peer is resolved to its destination node id with the apply's own
        resolver: in batches when a kind has many peers (`PeerResolver.prime`), otherwise one
        query per distinct peer. A peer that matches no node, or several, is
        recorded as `None` rather than raised. Deletes are not read.

        Only the fields the operations write, and the key components, are selected.
        """
        peers = self.new_peer_resolver()
        by_kind: dict[str, list[PlannedOperation]] = {}
        for operation in operations:
            if operation.action in ("create", "update"):
                by_kind.setdefault(operation.kind, []).append(operation)
        reads: dict[str, PlannedNodeRead] = {}
        for kind, kind_operations in by_kind.items():
            node_schema = self.schema.get(kind)
            if not isinstance(node_schema, NodeSchemaAPI):
                # The pre-write checks refuse a plan whose kind the destination does not declare.
                reads.update({operation.operation_id: PlannedNodeRead(None) for operation in kind_operations})
                continue
            by_peer_kind: dict[str, list[Mapping[str, Any]]] = {}
            for operation in kind_operations:
                for reference in operation.relationships or ():
                    by_peer_kind.setdefault(reference.peer_kind, []).extend(reference.peers)
            for peer_kind, identities in by_peer_kind.items():
                peers.prime(peer_kind=peer_kind, identities=identities)
            planned = {
                operation.operation_id: _planned_peer_ids(operation, peers, self.schema)
                for operation in kind_operations
            }
            nodes, ambiguous = self._read_kind_nodes(node_schema, kind_operations, planned)
            for operation in kind_operations:
                node = nodes.get(operation.operation_id)
                reads[operation.operation_id] = PlannedNodeRead(
                    node=None if node is None else _destination_node(node, operation, node_schema),
                    planned_peers=planned[operation.operation_id],
                    ambiguous=operation.operation_id in ambiguous,
                )
        return reads

    def _read_kind_nodes(
        self,
        node_schema: NodeSchemaAPI,
        operations: Sequence[PlannedOperation],
        planned: Mapping[str, Mapping[str, frozenset[str] | None]],
    ) -> tuple[dict[str, InfrahubNodeSync], set[str]]:
        """The nodes of one kind's planned updates and creates, keyed by operation id.

        Also returns the ids of the operations whose key several destination nodes share.
        """
        kind = node_schema.kind
        numeric = _numeric_attributes(node_schema)
        shapes: dict[tuple[_KeyComponent, ...], list[PlannedOperation]] = {}
        for operation in operations:
            if _keyed_by_identity(operation):
                paths = self._create_key_paths(operation, node_schema)
                components = (
                    _key_components_of_paths(node_schema, paths)
                    if paths
                    else _create_key_components(node_schema, operation)
                )
                shapes.setdefault(tuple(components), []).append(operation)
        every_component = list(dict.fromkeys(component for shape in shapes for component in shape))
        include, exclude = _planned_read_selection(node_schema, operations, every_component)
        found: dict[str, InfrahubNodeSync] = {}
        ambiguous: set[str] = set()
        updates = [operation for operation in operations if not _keyed_by_identity(operation)]
        if updates:
            ids = sorted({str(operation.destination_id) for operation in updates})
            by_id = {
                str(node.id): node
                for node in self.client.filters(
                    kind=kind, ids=ids, populate_store=False, include=include, exclude=exclude
                )
            }
            for operation in updates:
                node = by_id.get(str(operation.destination_id))
                if node is not None:
                    found[operation.operation_id] = node
        for components, shape_operations in shapes.items():
            keys = {
                operation.operation_id: _planned_create_key(
                    operation, components, planned[operation.operation_id], numeric
                )
                for operation in shape_operations
            }
            if all(key is None for key in keys.values()):
                continue
            filters = _create_filters(components, shape_operations, keys)
            index: dict[tuple[str, ...], list[InfrahubNodeSync]] = {}
            for node in self.client.filters(
                kind=kind, populate_store=False, include=include, exclude=exclude, **filters
            ):
                key = _node_create_key(node, components, numeric)
                if key is not None:
                    index.setdefault(key, []).append(node)
            for operation_id, key in keys.items():
                matched = [] if key is None else index.get(key, [])
                if len(matched) == 1:
                    found[operation_id] = matched[0]
                elif matched:
                    ambiguous.add(operation_id)
        return found, ambiguous

    def _set_owner_on_added_edges(
        self,
        *,
        create_data: dict[str, Any],
        operation: PlannedOperation,
        node_schema: NodeSchemaAPI,
        references: Sequence[RelationshipReference],
        owner_id: str,
        current_node: InfrahubNodeSync | _NotRead | None,
        known_id: str | None = None,
    ) -> None:
        """Put the owner on the relationship edges an update adds, and on no other edge.

        An edge is added when its peer is not among the node's current peers (cardinality
        many), or differs from the current peer (cardinality one). Infrahub replaces an
        existing edge's owner whenever one is sent, so every other edge is left without the
        `owner` key and keeps the owner it has.
        """
        current = self._current_peer_ids(
            operation=operation,
            node_schema=node_schema,
            references=references,
            current_node=current_node,
            known_id=known_id,
        )
        if current is None:
            logger.debug(
                "Owner not set on operation %s: the node %s was not found",
                operation.operation_id,
                known_id or operation.destination_id,
            )
            return
        for reference in references:
            for edge in _edge_inputs(create_data.get(reference.field)):
                if isinstance(edge, dict) and edge.get("id") not in current[reference.field]:
                    edge["owner"] = owner_id

    @staticmethod
    def _assert_identity_components_accounted_for(
        *,
        node_schema: NodeSchemaAPI,
        data: Mapping[str, Any],
        operation: PlannedOperation,
    ) -> None:
        """The diagnostic: every HFID component of a **create** is accounted for (AD051).

        FR-024 refuses the same condition at plan time; this is what stops it becoming silent
        data duplication at apply time when the plan was hand-built or the schema changed
        since. It is the only check that can say *which* component is missing, which is why it
        is the **value** arm of the create guard rather than being folded into the coverage
        check that runs just before it.

        Creates only, which the caller enforces: a recorded-id update may omit, blank or fail
        to resolve a component, because the id is what keys it.

        A kind that declares no human-friendly ID has no components and so passes here;
        `refuse_unkeyed_create_coverage` is what refuses it, on its uniqueness constraints.

        Raises:
            UnaccountedIdentityComponentError: naming the kind and the missing components.
        """
        components = _hfid_components(node_schema)
        missing = [
            component
            for component in components
            if not _hfid_component_accounted_for(component=component, data=data, operation=operation)
        ]
        if not missing:
            return
        msg = (
            f"Operation {operation.operation_id!r} on destination kind {node_schema.kind!r} does not "
            f"account for every component of that kind's human-friendly ID. Missing: "
            f"{', '.join(missing)}. The convergent write is keyed on those components, so it would be "
            "unkeyed and every re-apply would duplicate the object."
        )
        raise UnaccountedIdentityComponentError(msg)


@dataclass(frozen=True)
class _RelationshipDelta:
    """The peers an update removes from and adds to one cardinality-many relationship."""

    field: str
    removed: list[dict[str, Any]]
    added: list[dict[str, Any]]


_RELATIONSHIP_DELTA_QUERY = "mutation ($data: RelationshipNodesInput!) {{ {mutation}(data: $data) {{ ok }} }}"


class _ShedAnswerError(Exception):
    """A write request whose last answer was a shed HTTP 429, with no resend to follow (research R8).

    `stopped` is true when the stop signal ended the wait before a resend. `message` is fixed
    text of this module, never a request or an answer.
    """

    def __init__(self, message: str, *, stopped: bool) -> None:
        super().__init__(message)
        self.message = message
        self.stopped = stopped


@dataclass(frozen=True)
class _ShedResendPolicy:
    """The adapter's resend of a write request after a shed HTTP 429: the four `rate_limit_*` settings."""

    enabled: bool
    max_retries: int
    backoff_base: float
    backoff_max: float

    def delay(self, attempt: int, retry_after: str | None) -> float:
        """The wait before resend number `attempt + 1`, the rule of the SDK's `RateLimitRetryHandler.next_delay`.

        The answer's `Retry-After`, at most `backoff_max`; without it, a wait drawn at random
        between 0 and `min(backoff_max, backoff_base * 2 ** attempt)`.
        """
        seconds = _retry_after_seconds(retry_after)
        if seconds is not None:
            return min(seconds, self.backoff_max)
        ceiling = min(self.backoff_max, self.backoff_base * (2 ** min(attempt, 63)))
        return random.uniform(0, ceiling)  # noqa: S311  # a jitter, not a secret


def _retry_after_seconds(header: str | None) -> float | None:
    """The wait a `Retry-After` header gives, in seconds (RFC 7231: seconds or a date), or `None`."""
    value = header.strip() if header else ""
    if not value:
        return None
    try:
        return max(0.0, float(int(value)))
    except OverflowError:
        return None
    except ValueError:
        pass  # not a number of seconds: a date, read below
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (moment - datetime.now(UTC)).total_seconds())


def _is_shed_answer(response: httpx.Response) -> bool:
    """Whether the answer is an HTTP 429 that Infrahub's admission layer wrote before any handler ran."""
    return (
        response.status_code == _HTTP_TOO_MANY_REQUESTS
        and response.headers.get(_ADMISSION_HEADER, "").strip().lower() == _ADMISSION_SHED
    )


@dataclass
class _GroupAnswer:
    """The outcome of one group request: `GroupOutcome`'s three mappings, and the error of each write not confirmed.

    `raises` holds, for each refused or unconfirmed position, the error the one-at-a-time
    caller (`apply_planned_operation`) raises: Infrahub's error, `StaleDestinationIdError`, or
    the transport error of the request. `None` when there is no error to raise (the stop signal).
    """

    confirmed: dict[int, str] = dataclass_field(default_factory=dict)
    refused: dict[int, Refusal] = dataclass_field(default_factory=dict)
    unconfirmed: dict[int, str] = dataclass_field(default_factory=dict)
    raises: dict[int, BaseException] = dataclass_field(default_factory=dict)
    # The writes sent again after a transient database error.
    resends: int = 0

    def confirm(self, write: PreparedWrite, node_id: str) -> None:
        """Record the write as confirmed with its node's id, taking back a refusal it had."""
        self.refused.pop(write.position, None)
        self.unconfirmed.pop(write.position, None)
        self.raises.pop(write.position, None)
        self.confirmed[write.position] = node_id

    def refuse(self, write: PreparedWrite, refusal: Refusal, error: BaseException | None) -> None:
        """Record the write as refused, taking back what was recorded for it before."""
        self.confirmed.pop(write.position, None)
        self.unconfirmed.pop(write.position, None)
        self.refused[write.position] = refusal
        self._keep_error(write, error)

    def leave_unconfirmed(self, write: PreparedWrite, reason: str, error: BaseException | None) -> None:
        """Record the write as not confirmed, taking back what was recorded for it before."""
        self.confirmed.pop(write.position, None)
        self.refused.pop(write.position, None)
        self.unconfirmed[write.position] = reason
        self._keep_error(write, error)

    def _keep_error(self, write: PreparedWrite, error: BaseException | None) -> None:
        if error is None:
            msg = f"Operation {write.operation.operation_id!r} was not sent: the apply stopped."
            error = RuntimeError(msg)
        self.raises[write.position] = error


@dataclass(frozen=True)
class _ParsedAnswer:
    """The `data` of a group's answer, its errors by the alias their `path[0]` names, and the others."""

    data: Mapping[str, Any]
    by_alias: Mapping[int, list[dict[str, Any]]]
    unplaced: list[dict[str, Any]]

    @classmethod
    def of(cls, body: Mapping[str, Any], count: int) -> _ParsedAnswer:
        """Read the answer to a request of `count` aliased mutations."""
        raw_data = body.get("data")
        by_alias, unplaced = _errors_by_alias(body.get("errors"), count)
        return cls(data=raw_data if isinstance(raw_data, Mapping) else {}, by_alias=by_alias, unplaced=unplaced)

    def read_alias(
        self,
        answer: _GroupAnswer,
        write: PreparedWrite,
        index: int,
        *,
        request: tuple[str, Mapping[str, Any]],
        secrets: Sequence[str],
    ) -> bool:
        """Record the outcome of alias `m<index>` for `write` (research R4).

        Returns whether Infrahub refused it with a transient database error that allows the write to
        be sent again (`_is_transient_database_refusal`); the refusal is recorded either way.
        """
        query, variables = request
        node_id = _alias_node_id(self.data, f"m{index}")
        alias_errors = self.by_alias.get(index, [])
        if node_id is not None:
            answer.confirm(write, node_id)
            return False
        if alias_errors:
            error = _graphql_error(errors=alias_errors, query=query, variables=variables)
            if (
                write.mutation.endswith("Update")
                and write.known_id
                and _proves_node_not_found(alias_errors, write.known_id)
            ):
                message = _stale_destination_id_message(write)
                stale = StaleDestinationIdError(message)
                stale.__cause__ = error
                answer.refuse(write, Refusal(message=_refusal_text(message, secrets), wrote=False), stale)
                return False
            message = "; ".join(str(alias_error.get("message", "")) for alias_error in alias_errors)
            answer.refuse(write, Refusal(message=_refusal_text(message, secrets), wrote=None), error)
            return write.transient_resend and _is_transient_database_refusal(alias_errors)
        if self.unplaced:
            error = _graphql_error(errors=self.unplaced, query=query, variables=variables)
            answer.leave_unconfirmed(write, "The answer holds an error that names no write.", error)
            return False
        msg = f"The destination returned no node id for operation {write.operation.operation_id!r}."
        answer.leave_unconfirmed(write, "The answer neither confirms nor refuses this write.", TypeError(msg))
        return False


def _is_transient_database_refusal(alias_errors: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the one error of an alias is a transient database error that Infrahub's answer names.

    Infrahub answers it with the code `UNDEFINED_ERROR` and the database's message, and no other
    sign of its class, so the message must be one of `_TRANSIENT_DATABASE_MESSAGES` exactly.
    """
    if len(alias_errors) != 1:
        return False
    error = alias_errors[0]
    extensions = error.get("extensions")
    code = extensions.get("code") if isinstance(extensions, Mapping) else None
    return code == _UNDEFINED_ERROR_CODE and error.get("message") in _TRANSIENT_DATABASE_MESSAGES


def _transient_resend_wait(attempt: int) -> float:
    """The wait before resend number `attempt + 1` after a transient database error: between half and all of its entry."""
    ceiling = _TRANSIENT_RESEND_WAITS[min(attempt, len(_TRANSIENT_RESEND_WAITS) - 1)]
    return random.uniform(ceiling / 2, ceiling)  # noqa: S311  # a jitter, not a secret


def _render_group_request(writes: Sequence[PreparedWrite]) -> tuple[str, dict[str, Any]]:
    """Render one request that holds one mutation for each write, under the alias `m<index>` (research R4).

    Each mutation is rendered as the SDK renders a single one, with its public renderers; the
    variables of all mutations are declared once, at the top. The SDK names each variable with
    a unique identifier, so the names of two mutations do not collide.
    """
    declarations: dict[str, Any] = {}
    variables: dict[str, Any] = {}
    lines: list[str] = []
    for index, write in enumerate(writes):
        declarations.update(write.input_data["mutation_variables"])
        variables.update(write.input_data["variables"])
        lines.append(f"    m{index}: {write.mutation}(")
        lines.extend(render_input_block(data=write.input_data["data"], indentation=4, offset=8))
        lines.append("    ){")
        lines.extend(render_query_block(data=dict(write.query), indentation=4, offset=8))
        lines.append("    }")
    first_line = f"mutation ({render_variables_to_string(declarations)}) {{" if declarations else "mutation {"
    return "\n".join([first_line, *lines, "}"]) + "\n", variables


def _graphql_error(errors: list[dict[str, Any]], query: str, variables: Mapping[str, Any]) -> GraphQLError:
    """The error `execute_graphql` raises for these errors: the SDK's typed class when it has the factory.

    `graphql_error_from_response` is in infrahub-sdk 1.24 and not in 1.23 or older, which the
    dependency range still allows; there, a plain `GraphQLError`.
    """
    factory = getattr(sdk_exceptions, "graphql_error_from_response", None)
    if factory is None:
        return GraphQLError(errors=errors, query=query, variables=dict(variables))
    return factory(errors=errors, query=query, variables=dict(variables))


def _authentication_error(response: httpx.Response) -> AuthenticationError:
    """The error `execute_graphql` raises for an HTTP 401 or 403, built as `_graphql_error` is."""
    factory = getattr(sdk_exceptions, "authentication_error_from_response", None)
    if factory is None:
        return AuthenticationError(message=f"Infrahub answered HTTP {response.status_code}.")
    return factory(response=response)


def _decode_mutation_answer(response: httpx.Response) -> Mapping[str, Any]:
    """Read a raw answer as `execute_graphql` reads it, without dropping `data` beside `errors`.

    Raises:
        AuthenticationError: HTTP 401 or 403.
        URLNotFoundError: HTTP 404.
        JsonDecodeError: a body that is not JSON.
        Error: HTTP 429 without Infrahub's shed marker, for example from a proxy: whether a
            handler ran is not known, so the request is not sent again (FR-021).
    """
    if response.status_code == _HTTP_TOO_MANY_REQUESTS:
        msg = (
            f"The destination answered HTTP 429 without the header {_ADMISSION_HEADER}: {_ADMISSION_SHED}, "
            "so whether the request ran is not known."
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise InfrahubSDKError(msg) from exc
    if response.status_code in {401, 403}:
        # Raised from the `httpx.HTTPStatusError`, as `execute_graphql` raises it, so the status and
        # the server's message stay on `__cause__.response`, where `classify_infrahub_error` reads a
        # missing permission apart from a refused token.
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise _authentication_error(response) from exc
    if response.status_code == 404:
        raise URLNotFoundError(url=str(response.request.url))
    body = decode_json(response=response)
    if not isinstance(body, Mapping):
        msg = "The answer to a mutation request is not a JSON object."
        raise GraphQLError(errors=[{"message": msg}])
    return body


def _refused_before_execution(response: httpx.Response, secrets: Sequence[str]) -> Refusal | None:
    """The refusal of a group request that Infrahub answered HTTP 401 or 403 itself, or `None`.

    Infrahub authenticates the request and checks its permissions before it runs the query, and
    answers a failure of either with its catalogue envelope: `data` null, and errors whose
    `extensions.code` is a name and whose `extensions.http_status` is the status of the answer
    (research R4, "An HTTP 401 or 403 of a group request"). Once the query runs, Infrahub answers
    HTTP 200. So such an answer proves that no mutation of the request ran: `wrote = False`. An
    answer without that envelope, such as one from a proxy in front of Infrahub, proves nothing.
    """
    status = response.status_code
    if status not in {_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN}:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    messages = _catalogue_envelope_messages(body, status)
    if messages is None:
        return None
    message = f"Infrahub refused the request with HTTP {status} before running any of its mutations: " + "; ".join(
        messages
    )
    return Refusal(message=_refusal_text(message, secrets), wrote=False)


def _catalogue_envelope_messages(body: Any, status: int) -> list[str] | None:
    """The messages of Infrahub's envelope of an error raised before the query ran, or `None` for another body."""
    if not isinstance(body, Mapping) or body.get("data") is not None:
        return None
    errors = body.get("errors")
    if not isinstance(errors, list) or not errors:
        return None
    messages: list[str] = []
    for error in errors:
        extensions = error.get("extensions") if isinstance(error, Mapping) else None
        if not isinstance(extensions, Mapping):
            return None
        code = extensions.get("code")
        if not isinstance(code, str) or not code or extensions.get("http_status") != status:
            return None
        messages.append(str(error.get("message", "")))
    return messages


def _errors_by_alias(errors: Any, count: int) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Sort the errors of a request of `count` aliased mutations by the alias their `path[0]` names.

    Returns the errors of each alias, by its index, and the errors that name no alias of the
    request.
    """
    by_alias: dict[int, list[dict[str, Any]]] = {}
    unplaced: list[dict[str, Any]] = []
    for error in errors if isinstance(errors, list) else []:
        entry = dict(error) if isinstance(error, Mapping) else {"message": str(error)}
        path = entry.get("path")
        alias = path[0] if isinstance(path, list) and path else None
        index = int(alias[1:]) if isinstance(alias, str) and re.fullmatch(r"m\d+", alias) else None
        if index is not None and index < count:
            by_alias.setdefault(index, []).append(entry)
        else:
            unplaced.append(entry)
    return by_alias, unplaced


def _alias_node_id(data: Mapping[str, Any], alias: str) -> str | None:
    """The node id `data` answers for one alias, or `None`."""
    result = data.get(alias)
    node = result.get("object") if isinstance(result, Mapping) else None
    node_id = node.get("id") if isinstance(node, Mapping) else None
    return node_id if isinstance(node_id, str) and node_id else None


def _message_secrets(client: InfrahubClientSync) -> tuple[str, ...]:
    """The values a refusal's message is redacted with: the client's API token and the run's registered secrets."""
    from infrahub_sync.execution import registered_secret_values  # the module imports this one

    token = client.config.api_token
    return (*((token,) if token else ()), *registered_secret_values())


def _refusal_text(message: str, secrets: Sequence[str]) -> str:
    """Infrahub's message for a refused write, fit to record: redacted, printable and capped.

    Infrahub's messages can hold values of the write, so the message is capped at
    `MAX_REJECTED_WRITE_MESSAGE` characters after redaction, so a cut cannot leave the start
    of a secret (`dev/guidelines/secret-redaction.md`).
    """
    from infrahub_sync.execution import redact_ordered, redaction_order  # see `_message_secrets`

    return quotable_text(redact_ordered(message, redaction_order(secrets)), limit=MAX_REJECTED_WRITE_MESSAGE)


def _error_text(exc: BaseException) -> str:
    """Infrahub's messages of a GraphQL error, or the class name of any other error; never a query or variables."""
    if isinstance(exc, GraphQLError):
        return "; ".join(str(error.get("message", "")) for error in exc.errors if isinstance(error, Mapping))
    return type(exc).__name__


def _peers_to_resolve(references: Sequence[RelationshipReference], peers: PeerResolverProtocol) -> int:
    """The peers of the cardinality-many relationships that the resolver has not resolved yet.

    Every peer counts for a resolver other than the Infrahub one, which keeps no memo to ask.
    """
    many = [reference for reference in references if reference.cardinality == "many"]
    if isinstance(peers, PeerResolver):
        return sum(len(peers.pending(reference.peer_kind, reference.peers)) for reference in many)
    return sum(len(reference.peers) for reference in many)


def _has_pool_edge(create_data: Mapping[str, Any], node_schema: NodeSchemaAPI) -> bool:
    """Whether a relationship edge of the input is allocated from a resource pool (the `from_pool` key)."""
    return any(
        isinstance(edge, dict) and "from_pool" in edge
        for name in node_schema.relationship_names
        for edge in _edge_inputs(create_data.get(name))
    )


def _relationship_deltas(
    *,
    references: Sequence[RelationshipReference],
    create_data: dict[str, Any],
    current_node: InfrahubNodeSync | _NotRead | None,
) -> list[_RelationshipDelta]:
    """Take out of the upsert each cardinality-many relationship to write as a delta, and return the deltas.

    Only an update whose node's current peers were read: the peers it removes are the current
    peers the plan does not list, and the peers it adds are the planned peers the node does not
    hold. The relationship ends with exactly the planned peers, as with the upsert (ADR 0012).
    A relationship with an edge allocated from a resource pool stays in the upsert.
    """
    if current_node is None or isinstance(current_node, _NotRead):
        return []
    deltas: list[_RelationshipDelta] = []
    for reference in references:
        edges = create_data.get(reference.field)
        if reference.cardinality != "many" or not isinstance(edges, list):
            continue
        if any(not isinstance(edge, dict) or "from_pool" in edge or not edge.get("id") for edge in edges):
            continue
        current = set(getattr(current_node, reference.field).peer_ids)
        planned = {edge["id"] for edge in edges}
        added = [
            {
                "id": edge["id"],
                **{f"_relation__{prop}": edge[prop] for prop in _LINEAGE_EDGE_PROPERTIES if prop in edge},
            }
            for edge in edges
            if edge["id"] not in current
        ]
        removed = [{"id": peer_id} for peer_id in sorted(current - planned)]
        del create_data[reference.field]
        deltas.append(_RelationshipDelta(field=reference.field, removed=removed, added=added))
    return deltas


def _emptied_one_peer_fields(operation: PlannedOperation) -> list[str]:
    """The one-peer relationships an update empties (plan format 5), sorted by name."""
    return sorted(reference.field for reference in operation.relationships or () if reference.empties_one_peer)


def _fields_by_kind(fields_by_kind: Mapping[str, set[str]]) -> str:
    """Name each kind and its fields for a refusal message, in a fixed order."""
    return "; ".join(
        f"{kind!r}: {', '.join(repr(field) for field in sorted(fields))}"
        for kind, fields in sorted(fields_by_kind.items())
    )


def _emptied_render_faults(
    *, operation: PlannedOperation, node_schema: NodeSchemaAPI, rendered_data: Mapping[str, Any]
) -> set[str]:
    """The relationship fields whose render differs from what an emptying update reviewed.

    Empty for an operation that empties no relationship, whose render is checked as before.
    Otherwise an emptied field that does not render as `null`, and a relationship the
    operation does not name that renders at all: an SDK in the allowed range renders `null`
    for every uninitialized optional one-peer relationship of an existing node (research R8).
    """
    emptied = _emptied_one_peer_fields(operation)
    if not emptied:
        return set()
    named = {reference.field for reference in operation.relationships or ()} | set(operation.payload or {})
    faults = {field for field in emptied if field not in rendered_data or rendered_data[field] is not None}
    faults.update(name for name in node_schema.relationship_names if name in rendered_data and name not in named)
    return faults


def _keyed_by_identity(operation: PlannedOperation) -> bool:
    """Whether the destination matches the operation's write on its key rather than a recorded id.

    A create, and an update of a plan made before updates recorded their destination id.
    """
    return operation.action == "create" or not operation.destination_id


def _planned_peer_ids(
    operation: PlannedOperation, peers: PeerResolver, schemas: Mapping[str, MainSchemaTypesAPI]
) -> dict[str, frozenset[str] | None]:
    """The destination node ids of each relationship's planned peers, `None` when one does not resolve.

    The apply's guard runs first: a peer identity that lacks a component of its kind's key
    could match one wrong node, so every peer of such an operation counts as unresolved.
    """
    try:
        _refuse_partial_key_peer_filter(operation, schemas)
    except UnaccountedIdentityComponentError:
        return dict.fromkeys((reference.field for reference in operation.relationships or ()), None)
    resolved: dict[str, frozenset[str] | None] = {}
    for reference in operation.relationships or ():
        try:
            resolved[reference.field] = frozenset(
                peers.resolve(
                    peer_kind=reference.peer_kind,
                    identity=peer,
                    referring_operation_id=operation.operation_id,
                )
                for peer in reference.peers
            )
        except (PeerNotFoundError, PeerAmbiguousError):
            resolved[reference.field] = None
    return resolved


# One field of a create's key: its name, and whether it is a relationship.
_KeyComponent: TypeAlias = tuple[str, bool]


def _direct_identity_values(identity: Mapping[str, Any]) -> dict[str, Any]:
    """The identity's direct values that are not null: what a kind with no human-friendly ID is keyed on.

    The peer resolver's fallback filter and the `verify` read both key such a kind on these,
    so the two match a node the same way.
    """
    return {
        name: value
        for name, value in identity.items()
        if value is not None and not isinstance(value, (Mapping, list, tuple))
    }


def _create_key_components(node_schema: NodeSchemaAPI, operation: PlannedOperation) -> list[_KeyComponent]:
    """The fields one create is matched on: its kind's human-friendly-ID components' fields.

    A component crossing a relationship is matched on the relationship's peer. A kind that
    declares no human-friendly ID is matched on the attributes among the create's identity's
    direct values that are not null, so two creates of that kind can have different keys.
    """
    relationships = set(node_schema.relationship_names)
    attributes = set(node_schema.attribute_names)
    paths = _hfid_components(node_schema)
    if paths:
        names = [path.split(_COMPONENT_PATH_SEPARATOR, 1)[0] for path in paths]
    else:
        names = sorted(name for name in _direct_identity_values(operation.identity) if name in attributes)
    components: list[_KeyComponent] = []
    for name in names:
        component = (name, name in relationships)
        if (name in relationships or name in attributes) and component not in components:
            components.append(component)
    return components


def _key_components_of_paths(node_schema: NodeSchemaAPI, paths: Sequence[str]) -> list[_KeyComponent]:
    """The fields of a key given as component paths (`name__value`, `site__name__value`), each once."""
    relationships = set(node_schema.relationship_names)
    attributes = set(node_schema.attribute_names)
    components: list[_KeyComponent] = []
    for path in paths:
        name = path.split(_COMPONENT_PATH_SEPARATOR, 1)[0]
        component = (name, name in relationships)
        if (name in relationships or name in attributes) and component not in components:
            components.append(component)
    return components


# The attribute kinds whose values a key compares as numbers. The SDK's schema (infrahub-sdk 1.24.0)
# declares Number, NumberPool and Bandwidth; "Float" and "Decimal" are compared by their names, so a
# kind that a later schema declares under those names is compared as a number too.
_NUMERIC_ATTRIBUTE_KINDS = frozenset({"Number", "NumberPool", "Bandwidth", "Float", "Decimal"})


def _numeric_attributes(node_schema: MainSchemaTypesAPI) -> frozenset[str]:
    """The names of the kind's attributes whose values a key compares as numbers."""
    return frozenset(
        attribute.name
        for attribute in node_schema.attributes
        if str(getattr(attribute.kind, "value", attribute.kind)) in _NUMERIC_ATTRIBUTE_KINDS
    )


def _key_text(value: Any, *, numeric: bool = False) -> str:
    """One key component in a comparable, hashable form.

    A value of a numeric attribute is compared by its numeric value: 42, 42.0 and "42.0" are the
    same key, as Infrahub can read a number back as an int, a float or a decimal string. Any other
    value is compared by its canonical JSON form, so the texts "042" and "42" stay two keys. A
    boolean is never a number here.
    """
    if numeric:
        number = decimal_value(value)
        if number is not None:
            return format(number.normalize(), "f")
    return canonical_json_bytes(comparable_value(value)).decode("utf-8")


def _planned_attribute_value(operation: PlannedOperation, name: str) -> Any:
    """The value a create writes for one attribute: its payload's, else its identity's."""
    payload = operation.payload or {}
    return payload[name] if name in payload else operation.identity.get(name)


def _planned_create_key(
    operation: PlannedOperation,
    components: Sequence[_KeyComponent],
    planned_peers: Mapping[str, frozenset[str] | None],
    numeric: frozenset[str] = frozenset(),
) -> tuple[str, ...] | None:
    """The key a planned create is matched on, or `None` when no node can match it.

    No node can match a create whose key has no value, or whose peer resolves to no node. A
    kind with no key at all is never read: an unfiltered query would match any node of it, and
    the apply refuses such a create before writing.
    """
    if not components:
        return None
    values: list[str] = []
    for name, is_relationship in components:
        if is_relationship:
            ids = planned_peers.get(name)
            if not ids or len(ids) != 1:
                return None
            values.append(next(iter(ids)))
        else:
            value = _planned_attribute_value(operation, name)
            if value is None:
                return None
            values.append(_key_text(value, numeric=name in numeric))
    return tuple(values)


def _node_create_key(
    node: InfrahubNodeSync, components: Sequence[_KeyComponent], numeric: frozenset[str] = frozenset()
) -> tuple[str, ...] | None:
    """The same key, read from a destination node, or `None` when a component has no value.

    `numeric` names the attributes compared as numbers (`_numeric_attributes`).
    """
    values: list[str] = []
    for name, is_relationship in components:
        if is_relationship:
            peer_id = getattr(getattr(node, name, None), "id", None)
            if not peer_id:
                return None
            values.append(str(peer_id))
        else:
            value = getattr(getattr(node, name, None), "value", None)
            if value is None:
                return None
            values.append(_key_text(value, numeric=name in numeric))
    return tuple(values)


def _property_id(value: Any) -> str | None:  # an SDK property in either of its shapes
    """The id of a `source` property: a `NodeProperty` on an attribute, an id string on a relationship edge."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    node_id = getattr(value, "id", None)
    return str(node_id) if node_id else None


def _key_sources(node: InfrahubNodeSync, components: Sequence[_KeyComponent]) -> set[str | None]:
    """The `source` ids of a node's key values: its key attributes, or its key edges for a key with no attribute."""
    attributes = [name for name, is_relationship in components if not is_relationship]
    names = attributes or [name for name, _ in components]
    return {_property_id(getattr(getattr(node, name, None), "source", None)) for name in names}


def _create_filters(
    components: Sequence[_KeyComponent],
    operations: Sequence[PlannedOperation],
    keys: Mapping[str, tuple[str, ...] | None],
) -> dict[str, Any]:
    """The query filter for the creates of one key shape: the values of every component.

    An attribute component filters on `<attribute>__values`, a relationship component on
    `<relationship>__ids`. The destination combines the filters with AND, as it does the
    peer resolver's several `__value` filters. The filter can still match more nodes than the
    creates name (each value list is taken on its own), so each node is then matched on its
    whole key.
    """
    values: dict[int, dict[str, Any]] = {}
    for operation in operations:
        key = keys.get(operation.operation_id)
        if key is None:
            continue
        for position, (name, is_relationship) in enumerate(components):
            raw = key[position] if is_relationship else _planned_attribute_value(operation, name)
            values.setdefault(position, {}).setdefault(key[position], raw)
    return {
        (f"{name}__ids" if is_relationship else f"{name}__values"): list(values.get(position, {}).values())
        for position, (name, is_relationship) in enumerate(components)
    }


def _planned_read_selection(
    node_schema: NodeSchemaAPI, operations: Sequence[PlannedOperation], components: Sequence[_KeyComponent]
) -> tuple[list[str], list[str]]:
    """The relationships to include and the fields to exclude, so a read selects only what it compares.

    Only the fields the operations write and the key components, as `_current_peer_ids` does.
    """
    needed = {name for name, _ in components}
    for operation in operations:
        needed.update(operation.payload or {})
        needed.update(reference.field for reference in operation.relationships or ())
    include = [
        relationship.name
        for relationship in node_schema.relationships
        if relationship.cardinality == "many" and relationship.name in needed
    ]
    exclude = [
        *(name for name in node_schema.attribute_names if name not in needed),
        *(name for name in node_schema.relationship_names if name not in needed),
    ]
    return include, exclude


def _destination_node(
    node: InfrahubNodeSync, operation: PlannedOperation, node_schema: NodeSchemaAPI
) -> DestinationNode:
    """What the node holds for the fields one operation writes: attribute values and peer ids."""
    attribute_names = set(node_schema.attribute_names)
    cardinality = {relationship.name: relationship.cardinality for relationship in node_schema.relationships}
    attributes: dict[str, Any] = {}
    peers: dict[str, frozenset[str]] = {}
    for name in [*(operation.payload or {}), *(reference.field for reference in operation.relationships or ())]:
        if name in attribute_names:
            attributes[name] = getattr(node, name).value
        elif name in cardinality:
            related = getattr(node, name)
            if cardinality[name] == "many":
                peers[name] = frozenset(related.peer_ids)
            else:
                peers[name] = frozenset({str(related.id)}) if related.id else frozenset()
    return DestinationNode(attributes=attributes, peers=peers)


_LINEAGE_EDGE_PROPERTIES = ("source", "owner", "is_protected")


def _edge_inputs(value: Any) -> Iterator[Any]:
    """Yield each edge of a relationship's input: the items of a list, or the value itself."""
    yield from value if isinstance(value, list) else [value]


def clear_lineage_on_pool_edges(create_data: dict[str, Any], node_schema: NodeSchemaAPI) -> None:
    """Remove `source`, `owner` and `is_protected` from each relationship edge allocated from a resource pool.

    Infrahub sets the pool as the source of an edge it allocates, so that edge must carry none
    of the import's lineage properties, and the pool stays its source. No V3 write path
    allocates from a pool today; this keeps the rule in place for the write path that does.
    An edge is allocated from a pool when its input carries the `from_pool` key.
    """
    for name in node_schema.relationship_names:
        for edge in _edge_inputs(create_data.get(name)):
            if isinstance(edge, dict) and "from_pool" in edge:
                for prop in _LINEAGE_EDGE_PROPERTIES:
                    edge.pop(prop, None)


def _has_unwritable_hfid_component(node_schema: NodeSchemaAPI) -> bool:
    """Whether an HFID member is omitted or computed by the destination."""
    hfid = set(node_schema.human_friendly_id or ())
    return any(
        f"{attribute.name}__value" in hfid
        and (getattr(attribute, "read_only", False) or getattr(attribute, "computed_attribute", None) is not None)
        for attribute in node_schema.attributes
    ) or any(
        getattr(relationship, "read_only", False)
        and any(component == relationship.name or component.startswith(f"{relationship.name}__") for component in hfid)
        for relationship in node_schema.relationships
    )


class InfrahubModel(DiffSyncModelMixin, DiffSyncModel):
    """DiffSync model for Infrahub records loaded during planning."""
