from __future__ import annotations

import copy
import ipaddress
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from inspect import signature
from typing import TYPE_CHECKING, Any, cast

from diffsync import Adapter, DiffSyncModel
from diffsync.diff import Diff
from diffsync.enum import DiffSyncFlags
from diffsync.exceptions import ObjectNotFound
from infrahub_sdk import (
    Config,
    InfrahubClientSync,
)
from infrahub_sdk.constants import InfrahubClientMode
from infrahub_sdk.exceptions import Error as SdkError
from infrahub_sdk.exceptions import FieldNotLoadedError, GraphQLError, NodeNotFoundError
from infrahub_sdk.graphql import Mutation
from infrahub_sdk.graphql.renderers import render_input_block, render_query_block, render_variables_to_string
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.node.property import NodeProperty
from infrahub_sdk.schema.main import GenericSchemaAPI, NodeSchemaAPI, RelationshipSchemaAPI
from infrahub_sdk.utils import compare_lists
from pydantic import ValidationError
from typing_extensions import Self

from infrahub_sync import (
    DiffSyncMixin,
    DiffSyncModelMixin,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.adapters.infrahub_rate_limit import rate_limit_config
from infrahub_sync.cache.cursors import CursorState, CursorTier
from infrahub_sync.generator import has_field

logger = logging.getLogger(__name__)

# GraphQL filter kwarg for timestamp-based incremental queries.
# Verified against a live Infrahub via __type introspection — every node
# exposes the metadata-prefixed `node_metadata__updated_at__after` arg.
# Adjust if the server renames this field.
_TIMESTAMP_FILTER_KW = "node_metadata__updated_at__after"

# SDK 1.24 added exact field selection (`only`). Older SDKs keep the additive `include`.
_SDK_SUPPORTS_ONLY = "only" in signature(InfrahubClientSync.all).parameters

# A parallel read fetches the pages of a kind at the same time, at most
# `max_concurrent_execution` at once (the SDK default is 5).
_SDK_SUPPORTS_PARALLEL = "parallel" in signature(InfrahubClientSync.all).parameters

# Nodes per page of a read. The SDK default is 50; larger pages need fewer requests.
DEFAULT_PAGINATION_SIZE = 500

# Mutations per write request. On a local Infrahub 1.12, groups of 20 with 5 requests in flight
# wrote about 290 creates and 140 updates per second, and with 16 in flight about 440 and 300,
# against about 60 and 45 saved one by one. An update reads its node first only when the model has
# no Infrahub id or its current peers are not known, when its kind is not a node kind, or when a
# peer to remove has no known Infrahub id (see `_prepare_update`).
DEFAULT_WRITE_BATCH_SIZE = 20

if TYPE_CHECKING:
    import builtins
    from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
    from concurrent.futures import Future

    from infrahub_sdk.node import RelatedNodeSync, RelationshipManagerSync
    from infrahub_sdk.node.related_node import RelatedNodeBase
    from infrahub_sdk.schema import MainSchemaTypesAPI
    from infrahub_sdk.store import NodeStoreSync

    _NodeRecordPair = tuple[InfrahubNodeSync, dict[str, Any]]
    # Finds a peer's Infrahub id by its DiffSync unique id, its relationship and its peer schema.
    PeerIdLookup = Callable[[str, RelationshipSchemaAPI, MainSchemaTypesAPI], str | None]


def _node_has_complete_attributes(node: InfrahubNodeSync, node_schema: MainSchemaTypesAPI) -> bool:
    """Check if a node has all its non-optional attributes populated.

    An attribute that a query with `only` did not fetch is skipped: the sync did not ask
    for it, and fetching the node again for it would add one request per peer.
    """
    for attr_schema in node_schema.attributes:
        if attr_schema.optional:
            continue
        attr = getattr(node, attr_schema.name, None)
        if attr is None:
            return False
        try:
            value = attr.value
        except FieldNotLoadedError:
            continue
        if value is None:
            return False
    return True


def _field_selection(schema: MainSchemaTypesAPI | None, fields: list[str]) -> dict[str, Any]:
    """Return the field selection keyword for a read of `fields`.

    `only` fetches exactly `fields`. It is used when the SDK supports it, the schema is a
    node schema (not a generic) and every field is an attribute or a relationship of it.
    Otherwise `include` adds `fields` to the default query.
    """
    if (
        _SDK_SUPPORTS_ONLY
        and fields
        and isinstance(schema, NodeSchemaAPI)
        and set(fields).issubset([*schema.attribute_names, *schema.relationship_names])
    ):
        return {"only": fields}
    return {"include": fields}


def _positive_int_setting(settings: Mapping[str, Any], name: str) -> int | None:
    """Return the integer setting `name`, or None when it is not set.

    Raises:
        ValueError: The setting is not an integer of at least 1.
    """
    value = settings.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        msg = f"Infrahub adapter setting '{name}' must be an integer of at least 1, got {value!r}"
        raise ValueError(msg)
    return value


def _page_read_config(settings: Mapping[str, Any]) -> dict[str, int]:
    """Return the SDK configuration of the page size and of the number of concurrent page reads.

    A setting takes precedence over the SDK's environment variable, which takes precedence
    over the adapter's default page size. The SDK reads INFRAHUB_MAX_CONCURRENT_EXECUTION
    itself; its default is 5.
    """
    config: dict[str, int] = {}
    pagination_size = _positive_int_setting(settings, "pagination_size")
    if pagination_size is not None:
        config["pagination_size"] = pagination_size
    elif not any(name.upper() == "INFRAHUB_PAGINATION_SIZE" for name in os.environ):
        # The SDK matches its environment variables without regard to case.
        config["pagination_size"] = DEFAULT_PAGINATION_SIZE
    max_concurrent_execution = _positive_int_setting(settings, "max_concurrent_execution")
    if max_concurrent_execution is not None:
        config["max_concurrent_execution"] = max_concurrent_execution
    return config


def _write_config(settings: Mapping[str, Any], default_concurrency: int) -> tuple[int, int]:
    """Return the number of mutations per write request and the number of write requests in flight.

    `write_batch_size` defaults to DEFAULT_WRITE_BATCH_SIZE and `write_concurrency` to
    `default_concurrency`, the SDK's `max_concurrent_execution`. When both are 1, each node is
    saved on its own, one after another.
    """
    batch_size = _positive_int_setting(settings, "write_batch_size") or DEFAULT_WRITE_BATCH_SIZE
    concurrency = _positive_int_setting(settings, "write_concurrency") or default_concurrency
    return batch_size, concurrency


def _relationship_values(node_schema: MainSchemaTypesAPI, data: Mapping[str, Any]) -> list[str]:
    """Return the DiffSync unique ids that the relationship fields of `data` refer to."""
    values: list[str] = []
    for name in node_schema.relationship_names:
        value = data.get(name)
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, (list, tuple)):
            values.extend(item for item in value if isinstance(item, str))
    return values


def _render_upsert_request(mutations: list[tuple[str, str, dict[str, Any], dict[str, Any]]]) -> str:
    """Render one GraphQL request that holds several mutations, each under its alias.

    Each mutation is `(alias, mutation name, input data, mutation query)`, where the input data
    is what `InfrahubNode._generate_input_data` returns. Each mutation is rendered as the SDK
    renders a single one; the variables of all mutations are declared once, at the top. The SDK
    names each variable with a unique identifier, so the names of two mutations do not collide.
    """
    declarations: dict[str, Any] = {}
    lines: list[str] = []
    for alias, mutation_name, input_data, mutation_query in mutations:
        declarations.update(input_data["mutation_variables"])
        lines.append(f"    {alias}: {mutation_name}(")
        lines.extend(render_input_block(data=input_data["data"], indentation=4, offset=8))
        lines.append("    ){")
        lines.extend(render_query_block(data=mutation_query, indentation=4, offset=8))
        lines.append("    }")
    first_line = f"mutation ({render_variables_to_string(declarations)}) {{" if declarations else "mutation {"
    return "\n".join([first_line, *lines, "}"]) + "\n"


@dataclass
class WriteFailure:
    """A node whose create or update failed in a group of mutations.

    `applied` is False when Infrahub refused the mutation, and None when the outcome is not
    known, for example after a timeout or an error that names no mutation of the request.
    """

    kind: str
    unique_id: str
    action: str
    message: str
    applied: bool | None = False


class RelationshipChangeError(SdkError):
    """Raised when a RelationshipAdd or RelationshipRemove of an update fails.

    The changes sent before the failed mutation are kept, so the outcome of the update is not known.
    """


class InfrahubWriteError(GraphQLError):
    """Raised after a group of writes in which one or more creates or updates failed.

    Every other write of the group was sent and kept. `failures` names each failed node.
    """

    def __init__(self, failures: list[WriteFailure]) -> None:
        self.failures = failures
        shown = "; ".join(f"{f.action} {f.kind} [{f.unique_id}]: {f.message}" for f in failures[:5])
        more = f" (and {len(failures) - 5} more)" if len(failures) > 5 else ""
        message = f"{len(failures)} Infrahub write(s) failed: {shown}{more}"
        super().__init__(
            errors=[{"message": f.message, "path": [f.kind, f.unique_id]} for f in failures], message=message
        )


@dataclass
class _PendingWrite:
    """A create or an update waiting in the write queue.

    A create holds its node, ready to send, and the DiffSync model whose `local_id` receives
    the node's id. An update holds `prepare`, which reads the node, applies the change and sends
    the changed peers of its cardinality-many relationships; it runs when the queue is flushed,
    in a worker thread. `prepare` returns the node for its Upsert, or None when no other field
    changes.
    """

    kind: str
    unique_id: str
    action: str
    node: InfrahubNodeSync | None = None
    model: DiffSyncModelMixin | None = None
    prepare: Callable[[], InfrahubNodeSync | None] | None = None


def _errors_by_alias(errors: Iterable[Mapping[str, Any]], count: int) -> tuple[dict[int, str], list[str]]:
    """Sort the errors of a request of `count` aliased mutations, `m0` to `m<count - 1>`.

    Return the message of each mutation that an error names in its `path`, by the mutation's
    index, and the messages of the errors that name none.
    """
    messages: dict[int, str] = {}
    unplaced: list[str] = []
    for error in errors:
        message = str(error.get("message", ""))
        path = error.get("path") or []
        alias = path[0] if path else None
        if isinstance(alias, str) and alias[:1] == "m" and alias[1:].isdigit() and int(alias[1:]) < count:
            index = int(alias[1:])
            messages[index] = f"{messages[index]}; {message}" if index in messages else message
        else:
            unplaced.append(message)
    return messages, unplaced


def _add_failure(failures: list[WriteFailure], item: _PendingWrite, message: str, *, applied: bool | None) -> None:
    """Log a failed write with its kind and DiffSync unique id, and add it to `failures`."""
    failures.append(WriteFailure(item.kind, item.unique_id, item.action, message, applied=applied))
    logger.error("Infrahub %s of %s [%s] failed: %s", item.action, item.kind, item.unique_id, message)


class _WriteQueue:
    """Queue creates and updates, and send them as aliased Upsert mutations in concurrent requests.

    A flush sends the queued writes in requests of `batch_size` mutations, `concurrency`
    requests at a time, through `client.execute_graphql`. Infrahub applies each mutation of
    a request on its own: one that fails does not undo the others.
    """

    def __init__(self, client: InfrahubClientSync, batch_size: int, concurrency: int) -> None:
        self.client = client
        self.batch_size = batch_size
        self.concurrency = concurrency
        self._items: list[_PendingWrite] = []
        self._queued_ids: set[str] = set()

    @property
    def enabled(self) -> bool:
        """Whether writes are queued. With one mutation per request and one request, they are not."""
        return self.batch_size > 1 or self.concurrency > 1

    def __len__(self) -> int:
        return len(self._items)

    def make_room(self, kind: str, references: Iterable[str]) -> None:
        """Flush the queue before a write of `kind` whose relationships refer to `references`.

        The queue is flushed when it holds another kind, or when a queued create is one of
        `references`: the peer must exist in Infrahub, with its id, before a node refers to it.
        """
        if self._items and (self._items[0].kind != kind or not self._queued_ids.isdisjoint(references)):
            self.flush()

    def add(self, item: _PendingWrite) -> None:
        """Queue a write, and flush when the queue fills every request in flight."""
        self._items.append(item)
        if item.action == "create":
            self._queued_ids.add(item.unique_id)
        if len(self._items) >= self.batch_size * self.concurrency:
            self.flush()

    def flush(self) -> None:
        """Send every queued write, then raise InfrahubWriteError if one or more failed.

        Every write is sent even when another fails, including the file objects that are sent one
        by one after the grouped requests, and each one that succeeded is kept: its
        node goes into the SDK store and the id into the DiffSync model of a create.

        Raises:
            InfrahubWriteError: One or more writes failed.
        """
        items, self._items = self._items, []
        self._queued_ids.clear()
        if not items:
            return
        failures: list[WriteFailure] = []
        unexpected: list[BaseException] = []
        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            ready = self._prepare_updates(pool, items, failures, unexpected)
            batched = [item for item in ready if not self._needs_own_request(item)]
            chunks = [batched[start : start + self.batch_size] for start in range(0, len(batched), self.batch_size)]
            futures = [(chunk, pool.submit(self._send, chunk)) for chunk in chunks]
            for chunk, future in futures:
                self._record_results(chunk, future, failures, unexpected)
        for item in ready:
            if self._needs_own_request(item):
                self._save_alone(item, failures, unexpected)
        if unexpected:
            raise unexpected[0]
        if failures:
            raise InfrahubWriteError(failures)

    def _prepare_updates(
        self,
        pool: ThreadPoolExecutor,
        items: list[_PendingWrite],
        failures: list[WriteFailure],
        unexpected: list[BaseException],
    ) -> list[_PendingWrite]:
        """Read and change the node of every queued update, in the worker threads.

        Each update also sends the changed peers of its cardinality-many relationships, which
        are not part of the Upsert. Return the writes that are ready to send. An update whose
        preparation failed is not sent, and an update that changes no other field needs no Upsert.
        """
        futures = {id(item): pool.submit(item.prepare) for item in items if item.prepare is not None}
        ready: list[_PendingWrite] = []
        for item in items:
            future = futures.get(id(item))
            if future is not None:
                exc = future.exception()
                if exc is not None:
                    # Some changed peers may have been sent before a relationship mutation failed.
                    applied = None if isinstance(exc, RelationshipChangeError) else False
                    self._record_failure(item, exc, failures, unexpected, applied=applied)
                    continue
                node = future.result()
                if node is None:
                    continue
                item.node = node
            ready.append(item)
        return ready

    def _save_alone(self, item: _PendingWrite, failures: list[WriteFailure], unexpected: list[BaseException]) -> None:
        """Send the write of a file object in a request of its own, and record its outcome.

        A file object is uploaded with its mutation, which only `save` can send. A save that
        raises may have reached Infrahub, so its outcome is not known.
        """
        node = cast("InfrahubNodeSync", item.node)
        try:
            node.save(allow_upsert=True)
        # Caught so that the other writes are sent; `_record_failure` raises a non-SDK error after the flush.
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            self._record_failure(item, exc, failures, unexpected, applied=None)
            return
        self._record_success(item)

    @staticmethod
    def _needs_own_request(item: _PendingWrite) -> bool:
        node = cast("InfrahubNodeSync", item.node)
        return bool(node._file_object_support)

    def _send(self, chunk: list[_PendingWrite]) -> dict[str, Any]:
        """Send the writes of `chunk` in one request, and return the response data."""
        mutations = []
        for index, item in enumerate(chunk):
            node = cast("InfrahubNodeSync", item.node)
            # The input that `save(allow_upsert=True)` sends; the hfid is redundant in an upsert.
            input_data = node._generate_input_data(exclude_hfid=True)
            mutation_query = node._generate_mutation_query()
            mutations.append((f"m{index}", f"{node.get_kind()}Upsert", input_data, mutation_query))
        variables: dict[str, Any] = {}
        for _, _, input_data, _ in mutations:
            variables.update(input_data["variables"])
        node = cast("InfrahubNodeSync", chunk[0].node)
        return self.client.execute_graphql(
            query=_render_upsert_request(mutations),
            variables=variables,
            branch_name=node._branch,
            tracker="mutation-batch-upsert",
        )

    def _record_results(
        self,
        chunk: list[_PendingWrite],
        future: Future[dict[str, Any]],
        failures: list[WriteFailure],
        unexpected: list[BaseException],
    ) -> None:
        """Keep the writes of `chunk` that succeeded, and record the others as failures."""
        exc = future.exception()
        if exc is None:
            data = future.result()
            for index, item in enumerate(chunk):
                node = cast("InfrahubNodeSync", item.node)
                node._process_mutation_result(mutation_name=f"m{index}", response=data)
                self._record_success(item)
            return
        if not isinstance(exc, GraphQLError):
            # A timeout or a lost connection: any of the mutations may have been applied.
            for item in chunk:
                self._record_failure(item, exc, failures, unexpected, applied=None)
            return
        messages, unplaced = _errors_by_alias(exc.errors, len(chunk))
        if unplaced:
            # An error that names no mutation, such as an input the server could not validate.
            for item in chunk:
                _add_failure(failures, item, "; ".join(unplaced), applied=None)
            return
        for index, item in enumerate(chunk):
            if index in messages:
                _add_failure(failures, item, messages[index], applied=False)
            elif item.action == "update":
                self._record_success(item)
            else:
                # Infrahub created the node, but the SDK drops the response data of a request
                # that has errors, so its id is not known here.
                logger.warning(
                    "Infrahub created %s [%s] in a request that had errors; its id is not known",
                    item.kind,
                    item.unique_id,
                )

    @staticmethod
    def _record_failure(
        item: _PendingWrite,
        exc: BaseException,
        failures: list[WriteFailure],
        unexpected: list[BaseException],
        *,
        applied: bool | None,
    ) -> None:
        """Record a write that raised. An error that the SDK did not raise is raised after the flush.

        Each such error is logged with its node, because the flush raises only the first one.
        """
        if not isinstance(exc, SdkError):
            logger.error(
                "Infrahub %s of %s [%s] failed with an unexpected error: %r",
                item.action,
                item.kind,
                item.unique_id,
                exc,
            )
            unexpected.append(exc)
            return
        _add_failure(failures, item, str(exc), applied=applied)

    def _record_success(self, item: _PendingWrite) -> None:
        """Do what `save` does after a mutation, and give a created node's id to its DiffSync model."""
        node = cast("InfrahubNodeSync", item.node)
        update_group_context = True if self.client.mode == InfrahubClientMode.TRACKING else None
        if not isinstance(node._schema, GenericSchemaAPI) and "CoreGroup" in node._schema.inherit_from:
            self.client.group_context.add_related_groups(ids=[node.id], update_group_context=update_group_context)
        else:
            self.client.group_context.add_related_nodes(ids=[node.id], update_group_context=update_group_context)
        self.client.store.set(node=node)
        if item.action == "create":
            self.client.store.set(key=item.unique_id, node=node)
            if item.model is not None:
                # The snapshot taken after the sync carries this id, so a warm run can update the
                # node and refer to it as a peer without reading it again.
                item.model.local_id = str(node.id)


def _is_plain_local_id(value: object) -> bool:
    """Return whether `value` is a `str` (not a subclass) or None.

    Only such values are grouped: their equality and hash agree, and hashing them cannot raise.
    """
    # A `str` subclass can redefine equality and hashing, so `isinstance` would not be enough.
    return value is None or type(value) is str  # pylint: disable=unidiomatic-typecheck


def _pairs_by_local_id(node_dict_pairs: list[_NodeRecordPair]) -> dict[str | None, list[_NodeRecordPair]] | None:
    """Group (node, record) pairs by the record's `local_id`, keeping read order in each group.

    Return None when a record has a `local_id` that is not a plain string or None, for
    example a value a transform produced. Equal values of other types can hash differently
    (`bytes` and `bytearray`) or raise when hashed (a Jinja `StrictUndefined`), so the
    caller then searches every pair, in read order.
    """
    groups: dict[str | None, list[_NodeRecordPair]] = {}
    for node, record in node_dict_pairs:
        local_id = record.get("local_id")
        if not _is_plain_local_id(local_id):
            return None
        groups.setdefault(local_id, []).append((node, record))
    return groups


def _find_loaded_node(
    record: dict[str, Any],
    node_dict_pairs: list[_NodeRecordPair],
    pairs_by_local_id: dict[str | None, list[_NodeRecordPair]] | None,
) -> InfrahubNodeSync:
    """Return the node of the first pair, in read order, whose record is equal to `record`.

    When every record has a plain `local_id`, an equal record has the same `local_id`, so
    only that group is searched; a group usually holds one pair, so finding the node of
    every record does not grow with the square of the node count. Otherwise every pair
    is searched. Raises StopIteration when no record is equal, as the full search does.
    """
    local_id = record.get("local_id")
    if pairs_by_local_id is None or not _is_plain_local_id(local_id):
        return next(node for node, obj in node_dict_pairs if obj == record)
    return next(node for node, obj in pairs_by_local_id.get(local_id, []) if obj == record)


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

    `schemas` is the caller's already-loaded kind-to-schema mapping and is the only schema
    source this function uses. Completeness is judged against it alone: a kind absent from
    `schemas` is not fetched, and the stored peer is left as it is.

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


def _lookup_peer_id(
    key: str,
    rel_schema: RelationshipSchemaAPI,
    peer_schema: MainSchemaTypesAPI,
    store: NodeStoreSync,
    *,
    peer_id_lookup: PeerIdLookup | None,
) -> str | None:
    """Return the Infrahub id of the peer whose DiffSync unique id is `key`.

    `peer_id_lookup` is tried first: it reads the loaded DiffSync records, which hold the id of
    every peer, also on a warm incremental run, where the SDK store holds none. A miss in the
    SDK store costs more, most of all for a generic peer. The SDK store is the fallback.
    """
    if peer_id_lookup is not None:
        peer_id = peer_id_lookup(key, rel_schema, peer_schema)
        if peer_id:
            return peer_id
    peer_node = resolve_peer_node(key=key, rel_schema=rel_schema, peer_schema=peer_schema, store=store)
    return peer_node.id if peer_node else None


def _relationship_input_data(peer_id: str | None, source: str | None, owner: str | None) -> dict[str, Any]:
    """Build cardinality-many relationship input with optional attribution."""
    data: dict[str, Any] = {"id": peer_id}
    if source:
        data["source"] = source
    if owner:
        data["owner"] = owner
    return data


@dataclass
class ManyRelationshipChange:
    """The peers to remove from and to add to one cardinality-many relationship of a node.

    `add` holds the input of each added peer as `_relationship_input_data` builds it.
    """

    name: str
    remove: list[str] = field(default_factory=list)
    add: list[dict[str, Any]] = field(default_factory=list)


def _relationship_add_input(data: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a peer input of `_relationship_input_data` to a `RelatedNodeInput` of a mutation."""
    node_input: dict[str, Any] = {"id": data["id"]}
    if data.get("source"):
        node_input["_relation__source"] = data["source"]
    if data.get("owner"):
        node_input["_relation__owner"] = data["owner"]
    return node_input


def send_many_relationship_changes(
    client: InfrahubClientSync, node: InfrahubNodeSync, changes: Iterable[ManyRelationshipChange]
) -> None:
    """Send each change as a `RelationshipAdd`, then a `RelationshipRemove`, skipping an empty list.

    Only the changed peers are sent, not the full list of peers of the relationship.
    `RelationshipAdd` keeps the source and owner of each added peer. The peers are added before
    the others are removed, so a required relationship is never left without a peer.
    """
    for change in changes:
        if change.add:
            mutation = Mutation(
                mutation="RelationshipAdd",
                input_data={
                    "data": {
                        "id": node.id,
                        "name": change.name,
                        "nodes": [_relationship_add_input(data) for data in change.add],
                    }
                },
                query={"ok": None},
            )
            client.execute_graphql(
                query=mutation.render(),
                branch_name=node.get_branch(),
                tracker=f"mutation-{node.get_kind().lower()}-relationshipadd-{change.name}",
            )
        if change.remove:
            node.remove_relationships(relation_to_update=change.name, related_nodes=change.remove)


class ExistingPeerNotFoundError(LookupError):
    """Raised when the Infrahub id of a peer to remove from a relationship cannot be found."""


def _many_relationship_change(
    *,
    name: str,
    previous: Iterable[str],
    desired: Iterable[str],
    resolve: Callable[[str], str | None],
    peer_kind: str,
    source: str | None,
    owner: str | None,
) -> ManyRelationshipChange:
    """Return the change of a relationship from its `previous` to its `desired` DiffSync peers.

    Only the peers that differ are resolved to their Infrahub id. When a peer to add cannot be
    resolved, it is skipped and no peer is removed.

    Raises:
        ExistingPeerNotFoundError: A peer to remove has no Infrahub id in the store or the records.
    """
    previous_keys = list(dict.fromkeys(previous))
    desired_keys = list(dict.fromkeys(desired))
    previous_set, desired_set = set(previous_keys), set(desired_keys)
    added: list[str] = []
    unresolved_peer = False
    for key in desired_keys:
        if key in previous_set:
            continue
        peer_id = resolve(key)
        if peer_id:
            added.append(peer_id)
        else:
            logger.warning("Unable to find %s [%s] in the Store - Ignored", peer_kind, key)
            unresolved_peer = True
    removed: list[str] = []
    if not unresolved_peer:
        for key in previous_keys:
            if key in desired_set:
                continue
            peer_id = resolve(key)
            if not peer_id:
                raise ExistingPeerNotFoundError(key)
            removed.append(peer_id)
    return ManyRelationshipChange(
        name=name, remove=removed, add=[_relationship_input_data(peer_id, source, owner) for peer_id in added]
    )


def _removable_peer_ids(
    peer_ids: Iterable[str], manager: RelationshipManagerSync, is_mapped_kind: Callable[[str], bool] | None
) -> list[str]:
    """Return the ids in `peer_ids`, without those of the peers of `manager` of a kind that is not mapped.

    A peer of a kind without a DiffSync model is not in the desired list, because the load
    skipped it. It is kept, as when the change comes from the load.
    """
    if is_mapped_kind is None:
        return list(peer_ids)
    unmapped = {peer.id for peer in manager.peers if peer.typename and not is_mapped_kind(peer.typename)}
    return [peer_id for peer_id in peer_ids if peer_id not in unmapped]


def update_node(
    node: InfrahubNodeSync,
    attrs: Mapping[str, Any],
    client: InfrahubClientSync,
    node_schema: MainSchemaTypesAPI,
    schemas: Mapping[str, MainSchemaTypesAPI],
    source: str | None = None,
    owner: str | None = None,
    *,
    peer_id_lookup: PeerIdLookup | None = None,
    previous_peers: Mapping[str, Iterable[str]] | None = None,
    is_mapped_kind: Callable[[str], bool] | None = None,
) -> list[ManyRelationshipChange]:
    """
    Update the given node using the provided attributes and relationship values.

    Attributes and cardinality-one relationships are set on `node`. A cardinality-many
    relationship is not changed on `node`: its peers to remove and to add are returned, to be
    sent with `send_many_relationship_changes`, and the relationship is left out of the node
    mutation. When a desired peer cannot be resolved, no peer is removed.

    The current peers of a cardinality-many relationship are the DiffSync unique ids in
    `previous_peers` when it holds the relationship, and otherwise the peers of the node's
    relationship manager, which is fetched when the node was read without it. A peer of the
    manager whose kind `is_mapped_kind` rejects is never removed: the sync does not manage it.

    Args:
        node: The node to update.
        attrs: The attributes and relationships to update.
        client: The client that owns `node`, used for store lookups.
        node_schema: The schema of `node`, read once by the caller.
        schemas: The adapter's loaded schema mapping, used to look up relationship peers
            without a schema request.
        source: Optional source ID to set on updated attributes and relationships.
        owner: Optional owner ID to set on updated attributes and relationships.
        peer_id_lookup: Optional lookup of a peer's Infrahub id by its DiffSync unique id, for
            the peers that the SDK store does not hold, such as on a warm incremental run.
        previous_peers: Optional DiffSync unique ids of the current peers of each
            cardinality-many relationship, as the destination load read them.
        is_mapped_kind: Optional test of whether a peer kind has a DiffSync model. A current peer
            of another kind is kept. A peer reference without a kind is treated as mapped.

    Returns:
        The change of each cardinality-many relationship in `attrs`.

    Raises:
        ExistingPeerNotFoundError: A peer to remove, named in `previous_peers`, has no Infrahub id
            in the store or the records.
    """
    changes: list[ManyRelationshipChange] = []
    for attr_name, attr_value in attrs.items():
        if attr_name in node_schema.attribute_names:
            attr = getattr(node, attr_name)
            attr.value = attr_value
            if source:
                attr.source = NodeProperty(data=source)
            if owner:
                attr.owner = NodeProperty(data=owner)

        if attr_name in node_schema.relationship_names:
            for rel_schema in node_schema.relationships:
                peer_schema = schemas.get(rel_schema.peer)
                if attr_name != rel_schema.name or peer_schema is None:
                    continue

                if rel_schema.cardinality == "one":
                    if attr_value:
                        peer_node = resolve_peer_node(
                            key=attr_value,
                            rel_schema=rel_schema,
                            peer_schema=peer_schema,
                            store=client.store,
                            client=client,
                            fallback=False,
                            schemas=schemas,
                        )
                        # Keep the peer object so the SDK can detect resource pools
                        # and generate a ``from_pool`` allocation when required.
                        peer: InfrahubNodeSync | str | None = peer_node
                        if peer_id_lookup is not None:
                            # The store can match the unique id to another node through its
                            # HFID. The record of the unique id names the peer, so the stored
                            # node is kept only when it is that peer.
                            peer_id = peer_id_lookup(attr_value, rel_schema, peer_schema)
                            if peer_id and (not peer_node or peer_node.id != peer_id):
                                peer = peer_id
                        if not peer:
                            logger.warning("Unable to find %s [%s] in the Store - Ignored", rel_schema.peer, attr_value)
                            continue
                        setattr(node, attr_name, peer)
                        relationship: RelatedNodeSync = getattr(node, attr_name)
                        if source:
                            # The SDK sets edge properties with setattr, so they are not declared.
                            relationship.source = source  # ty: ignore[missing-attribute]
                        if owner:
                            relationship.owner = owner  # ty: ignore[missing-attribute]
                    else:
                        # TODO: delete the old relationship data ?
                        pass

                elif rel_schema.cardinality == "many" and previous_peers is not None and attr_name in previous_peers:
                    # The current peers come from the load: the node is not read for them.
                    changes.append(
                        _many_relationship_change(
                            name=attr_name,
                            previous=previous_peers[attr_name],
                            desired=list(attr_value or []),
                            resolve=lambda key, rel_schema=rel_schema, peer_schema=peer_schema: _lookup_peer_id(
                                key, rel_schema, peer_schema, client.store, peer_id_lookup=peer_id_lookup
                            ),
                            peer_kind=rel_schema.peer,
                            source=source,
                            owner=owner,
                        )
                    )

                elif rel_schema.cardinality == "many":
                    attr_manager: RelationshipManagerSync = getattr(node, attr_name)
                    if not attr_manager.initialized:
                        attr_manager.fetch()
                    existing_peer_ids = attr_manager.peer_ids
                    new_peer_ids = []
                    unresolved_peer = False

                    for value in list(attr_value):
                        peer_id = _lookup_peer_id(
                            value, rel_schema, peer_schema, client.store, peer_id_lookup=peer_id_lookup
                        )
                        if peer_id:
                            new_peer_ids.append(peer_id)
                        else:
                            logger.warning("Unable to find %s [%s] in the Store - Ignored", rel_schema.peer, value)
                            unresolved_peer = True

                    _, existing_only, new_only = compare_lists(existing_peer_ids, new_peer_ids)
                    changes.append(
                        ManyRelationshipChange(
                            name=attr_name,
                            remove=[]
                            if unresolved_peer
                            else _removable_peer_ids(existing_only, attr_manager, is_mapped_kind),
                            add=[_relationship_input_data(new_id, source, owner) for new_id in new_only],
                        )
                    )
                    # The SDK puts every initialized relationship in the node mutation with its
                    # full list of peers. The change is sent on its own, so the relationship is
                    # left out of the node mutation.
                    attr_manager.initialized = False

    return changes


def diffsync_to_infrahub(
    ids: Mapping[Any, Any],
    attrs: Mapping[Any, Any],
    store: NodeStoreSync,
    node_schema: NodeSchemaAPI,
    schemas: Mapping[str, MainSchemaTypesAPI],
    *,
    peer_id_lookup: PeerIdLookup | None = None,
) -> dict[Any, Any]:
    """
    Convert DiffSync IDs and attributes into a format suitable for Infrahub.

    Resolves relationship fields using peer node lookup logic. `peer_id_lookup`, when set,
    finds a peer's Infrahub id by its DiffSync unique id before the SDK store is searched.
    """
    data: dict[Any, Any] = copy.deepcopy(dict(ids))
    data.update(dict(attrs))

    for key in list(data.keys()):
        if key in node_schema.relationship_names:
            for rel_schema in node_schema.relationships:
                peer_schema = schemas.get(rel_schema.peer)
                if key != rel_schema.name or peer_schema is None:
                    continue

                if rel_schema.cardinality == "one":
                    if data[key] is None:
                        del data[key]
                        continue
                    peer_id = _lookup_peer_id(data[key], rel_schema, peer_schema, store, peer_id_lookup=peer_id_lookup)
                    if not peer_id:
                        logger.warning("Unable to find %s [%s] in the Store - Ignored", rel_schema.peer, data[key])
                        continue
                    data[key] = peer_id

                elif rel_schema.cardinality == "many":
                    if data[key] is None:
                        del data[key]
                        continue
                    new_values = []
                    for value in list(data[key]):
                        peer_id = _lookup_peer_id(value, rel_schema, peer_schema, store, peer_id_lookup=peer_id_lookup)
                        if not peer_id:
                            logger.warning("Unable to find %s [%s] in the Store - Ignored", rel_schema.peer, value)
                            continue
                        new_values.append(peer_id)
                    data[key] = new_values
    return data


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
            "Re-run with --continue-on-error to skip these peers."
        )
        super().__init__(msg)


class InfrahubAdapter(DiffSyncMixin, Adapter):
    type = "Infrahub"

    continue_on_error: bool = False
    # The relationships that a node was loaded without some of their peers, by the id of the node. A
    # destination that clears fields needs it, to tell a peer that was left out from one that was removed.
    incomplete_relationships: dict[str, set[str]] | None = None
    # Whether nodes came from the snapshot of an earlier run, whose incomplete relationships are not known.
    from_snapshot: bool = False
    # Whether a full read of a kind fetches its pages in parallel; set by the constructor.
    parallel_reads: bool = False
    # Mutations per write request and write requests in flight; set by the constructor. With
    # both at 1, each create and update saves its node at once, as before writes were grouped.
    write_batch_size: int = 1
    write_concurrency: int = 1
    _write_queue: _WriteQueue | None = None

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

        settings = adapter.settings or {}
        infrahub_url = os.environ.get("INFRAHUB_ADDRESS") or os.environ.get("INFRAHUB_URL") or settings.get("url")
        infrahub_token = os.environ.get("INFRAHUB_API_TOKEN") or settings.get("token")
        infrahub_branch = settings.get("branch") or branch
        verify_ssl = settings.get("verify_ssl")

        if not infrahub_url or not infrahub_token:
            msg = "Both url and token must be specified!"
            raise ValueError(msg)

        sdk_config: dict[str, Any] = {"timeout": 60, "api_token": infrahub_token}
        if infrahub_branch:
            sdk_config["default_branch"] = infrahub_branch
        if verify_ssl is not None:
            sdk_config["tls_insecure"] = not verify_ssl

        sdk_config.update(_page_read_config(settings))
        sdk_config.update(rate_limit_config(settings))

        self.client = InfrahubClientSync(address=infrahub_url, config=Config(**sdk_config))
        # A concurrency of 1 reads the pages in sequence, as before parallel reads.
        self.parallel_reads = _SDK_SUPPORTS_PARALLEL and self.client.max_concurrent_execution > 1
        self.write_batch_size, self.write_concurrency = _write_config(settings, self.client.max_concurrent_execution)

        # Resolve source and owner nodes for lineage tracking
        # Default: use CoreAccount matching config.source.name
        # Override: if source/owner specified in destination settings, use CoreAccountGroup
        remote_account = config.source.name
        try:
            default_account = self.client.get(kind="CoreAccount", name__value=remote_account)
        except NodeNotFoundError:
            default_account = None

        # Resolve source - group if specified in settings, else default account
        source_setting = settings.get("source")
        if source_setting:
            try:
                self.source_node = self.client.get(kind="CoreAccountGroup", hfid=[source_setting])
            except NodeNotFoundError:
                logger.warning("CoreAccountGroup '%s' not found for source, falling back to account", source_setting)
                self.source_node = default_account
        else:
            self.source_node = default_account

        # Resolve owner - group if specified in settings, else default account
        owner_setting = settings.get("owner")
        if owner_setting:
            try:
                self.owner_node = self.client.get(kind="CoreAccountGroup", hfid=[owner_setting])
            except NodeNotFoundError:
                logger.warning("CoreAccountGroup '%s' not found for owner, falling back to account", owner_setting)
                self.owner_node = default_account
        else:
            self.owner_node = default_account

        # We will keep a copy of the schema
        self.schema: MutableMapping[str, MainSchemaTypesAPI] = self.client.schema.all(branch=infrahub_branch)

    @property
    def write_queue(self) -> _WriteQueue:
        """The queue of the creates and updates that this adapter has not sent yet."""
        if self._write_queue is None:
            self._write_queue = _WriteQueue(self.client, self.write_batch_size, self.write_concurrency)
        return self._write_queue

    def flush_writes(self) -> None:
        """Send every queued create and update.

        Raises:
            InfrahubWriteError: One or more writes failed.
        """
        if self._write_queue is not None:
            self._write_queue.flush()

    def sync_from(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        source: Adapter,
        diff_class: builtins.type[Diff] = Diff,
        flags: DiffSyncFlags = DiffSyncFlags.NONE,
        callback: Callable[[str, int, int], None] | None = None,
        diff: Diff | None = None,
    ) -> Diff:
        """Synchronize from `source`, then send the writes still in the queue.

        When the sync raises, the queued writes are sent before the error propagates, because
        each of them was written at once before writes were grouped. A failure of that last
        flush is logged and does not replace the sync's error.
        """
        try:
            diff = super().sync_from(source, diff_class=diff_class, flags=flags, callback=callback, diff=diff)
        except Exception:
            try:
                self.flush_writes()
            except Exception:  # pylint: disable=broad-exception-caught  # the sync's error is raised below
                logger.exception("Infrahub: the writes queued before the sync failed could not all be sent")
            raise
        self.flush_writes()
        return diff

    def cursor_tier_for(self, model_name: str) -> CursorTier:
        """TIMESTAMP for any kind present in the live Infrahub schema.

        Every Infrahub node carries `node_metadata.updated_at`, so the
        `node_metadata__updated_at__after` filter works for any kind the
        destination schema knows about. Kinds absent from `self.schema`
        fall back to NONE — defensive guard so the engine never attempts
        an incremental query for an unknown kind.
        """
        if model_name in self.schema:
            return CursorTier.TIMESTAMP
        return CursorTier.NONE

    def list_changed_since(self, model_name: str, cursor: CursorState) -> Iterator[dict]:
        """Yield Infrahub nodes changed since `cursor.value`.

        Uses the `node_metadata__updated_at__after` GraphQL filter
        (see `_TIMESTAMP_FILTER_KW`).
        """
        if model_name not in self.schema:
            msg = f"Infrahub: model {model_name!r} not in schema; cursor tier NONE"
            raise NotImplementedError(msg)

        self.from_snapshot = True
        filter_kwargs = {_TIMESTAMP_FILTER_KW: cursor.value}
        model_cls = getattr(self, model_name, None)
        selection = self._model_field_selection(model_name, model_cls) if model_cls is not None else {}
        if "only" not in selection:
            # Without `only`, the peers come with all their default fields, as before.
            selection = {"prefetch_relationships": True}
        nodes = self.client.filters(  # ty: ignore[no-matching-overload]
            kind=model_name,
            populate_store=True,
            **selection,
            **filter_kwargs,
        )
        if "only" in selection:
            self._load_missing_peers(nodes, self._mapped_fields(model_name)[1])
        for node in nodes:
            yield self.infrahub_node_to_diffsync(node=node)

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

        # `include` is the list of attribute fields the diffsync model
        # treats as identifiers. Pulling just those keeps the GraphQL
        # response small.
        identifiers = list(getattr(model_cls, "_identifiers", ()) or ())
        nodes = self._read_all(
            kind=model_name,
            include=identifiers or None,
            populate_store=False,
        )
        for node in nodes:
            payload = self.infrahub_node_to_diffsync(node=node)
            yield model_cls(**payload).get_unique_id()

    def has_model(self, kind: str) -> bool:
        """Return whether `kind` has a DiffSync model in this adapter, so the sync manages its nodes."""
        return getattr(self, kind, None) is not None

    def peer_id_from_records(
        self, key: str, rel_schema: RelationshipSchemaAPI, peer_schema: MainSchemaTypesAPI
    ) -> str | None:
        """Return the Infrahub id of the loaded record whose DiffSync unique id is `key`.

        The record is searched under the relationship's peer kind or, for a generic peer, under
        each kind that implements it and has a DiffSync model. A record without an id, or
        none, gives None.
        """
        kinds = peer_schema.used_by if isinstance(peer_schema, GenericSchemaAPI) else [rel_schema.peer]
        for kind in kinds:
            if getattr(self, kind, None) is None:
                continue
            try:
                record = self.get(kind, key)
            except ObjectNotFound:
                continue
            local_id = getattr(record, "local_id", None)
            if local_id:
                return str(local_id)
        return None

    def model_loader(self, model_name: str, model: builtins.type[InfrahubModel]) -> None:
        """
        Load and process models using schema mapping filters and transformations.

        This method retrieves data from Infrahub, applies filters and transformations
        as specified in the schema mapping, and loads the processed data into the adapter.
        """
        element = next((el for el in self.config.schema_mapping if el.name == model_name), None)
        if element:
            # Retrieve all nodes corresponding to model_name (list of InfrahubNodeSync)
            selection = self._model_field_selection(model_name, model)
            nodes = self._read_all(kind=model_name, populate_store=True, **selection)
            if "only" in selection:
                self._load_missing_peers(nodes, self._mapped_fields(model_name)[1])

            # Transform the list of InfrahubNodeSync into a list of (node, dict) tuples
            node_dict_pairs = [(node, self.infrahub_node_to_diffsync(node=node)) for node in nodes]
            total = len(node_dict_pairs)

            # Extract the list of dicts for filtering and transforming
            list_obj = [pair[1] for pair in node_dict_pairs]

            if self.config.source.name.title() == self.type.title():  # ty: ignore[missing-union-attribute]
                # Filter records
                filtered_objs = model.filter_records(records=list_obj, schema_mapping=element)
                logger.info("%s: Loading %d/%d %s", self.type, len(filtered_objs), total, model_name)
                # Transform records
                transformed_objs = model.transform_records(records=filtered_objs, schema_mapping=element)
            else:
                logger.info("%s: Loading all %d %s", self.type, total, model_name)
                transformed_objs = list_obj

            # Create model instances after filtering and transforming
            pairs_by_local_id = _pairs_by_local_id(node_dict_pairs)
            for transformed_obj in transformed_objs:
                original_node = _find_loaded_node(transformed_obj, node_dict_pairs, pairs_by_local_id)
                try:
                    item = model(**transformed_obj)
                except ValidationError as exc:
                    if not self.continue_on_error:
                        raise
                    logger.warning(
                        "Skipping %s[%s]: cannot build DiffSync model "
                        "(likely a required peer was skipped earlier). Pydantic errors: %s",
                        model_name,
                        transformed_obj.get("local_id"),
                        exc.errors(include_url=False),
                    )
                    continue
                unique_id = item.get_unique_id()
                self.client.store.set(key=unique_id, node=original_node)
                self.update_or_add_model_instance(item)

    def _read_all(self, kind: str, **kwargs: Any) -> list[InfrahubNodeSync]:
        """Read every node of `kind`, with its pages in parallel when `parallel_reads` is set.

        A parallel read ignores `limit` and `offset` and fetches every page
        (opsmill/infrahub-sdk-python#1583), so this method refuses them.

        Raises:
            ValueError: `limit` or `offset` was given for a parallel read.
        """
        if not self.parallel_reads:
            return self.client.all(kind=kind, **kwargs)
        if kwargs.get("limit") is not None or kwargs.get("offset") is not None:
            msg = "A parallel read of Infrahub nodes cannot use limit or offset"
            raise ValueError(msg)
        return self.client.all(kind=kind, **kwargs, parallel=True)

    def _model_field_selection(self, model_name: str, model: builtins.type[InfrahubModel]) -> dict[str, Any]:
        """Return the field selection keyword for the read of every node of `model_name`.

        On the source and on the destination, the read fetches only the fields the sync
        reads: the model's identifiers and attributes, and every mapped attribute and
        relationship that `infrahub_node_to_diffsync` converts. Filters and transforms read
        the converted record, not the node, so they need no other field. When `only` cannot
        be used, the read keeps the additive `include`.

        With `only`, the read does not prefetch peers: each peer comes as a reference (id,
        hfid, display label and kind). `_load_missing_peers` then reads the identifiers of
        the peers that the SDK store does not hold, in pages of ids.
        """
        schema = self.schema.get(model_name)
        if schema is not None:
            attr_names, relationships = self._mapped_fields(model_name)
            fields = list(
                dict.fromkeys(
                    [
                        *model._identifiers,
                        *model._attributes,
                        *attr_names,
                        *(rel_schema.name for rel_schema, _ in relationships),
                    ]
                )
            )
            selection = _field_selection(schema, fields)
            if "only" in selection:
                return selection
        return {"include": list(model._attributes)}

    def _load_missing_peers(
        self,
        nodes: Iterable[InfrahubNodeSync],
        relationships: list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]],
    ) -> None:
        """Read into the SDK store the identifiers of the peers of `nodes` that it does not hold.

        A read with `only` returns each peer as a reference. The conversion needs the
        identifiers of every peer whose kind has a DiffSync model, so the peers missing from
        the store are read by kind, with one request per page of ids, instead of one request
        per peer. When an identifier of a peer kind is itself a relationship, the peers of
        that relationship are read the same way.

        A peer whose kind has no DiffSync model is not read: the conversion skips it. A peer
        whose identifiers `only` cannot select is left to the conversion, which reads it alone.
        """
        seen: set[str] = set()
        missing = self._missing_peer_ids(nodes, relationships, seen)
        while missing:
            # The next round is computed from the store, so every page of this round is stored first.
            loaded = self._read_peers_by_id(missing)
            missing = {}
            for kind, kind_nodes in loaded.items():
                model = getattr(self, kind)
                _, identifier_relationships = self._mapped_fields(kind, set(model._identifiers))
                for peer_kind, ids in self._missing_peer_ids(kind_nodes, identifier_relationships, seen).items():
                    missing.setdefault(peer_kind, []).extend(ids)

    def _missing_peer_ids(
        self,
        nodes: Iterable[InfrahubNodeSync],
        relationships: list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]],
        seen: set[str],
    ) -> dict[str, list[str]]:
        """Return, by kind, the ids of the peers of `nodes` to read into the SDK store.

        A peer is left out when its kind is not known, when its kind has no DiffSync model,
        when the store already holds it with its required attributes, or when it is in
        `seen`. Every peer checked is added to `seen`, so each is checked once.

        For a peer that the store already holds, the peers of its identifier relationships are
        checked the same way, because the conversion reads their identifiers too. A
        relationship that the stored peer was read without is left to the conversion.
        """
        missing: dict[str, list[str]] = {}
        stored_by_kind: dict[str, list[InfrahubNodeSync]] = {}
        for node in nodes:
            for rel_schema, _ in relationships:
                try:
                    if rel_schema.cardinality == "one":
                        reference = getattr(node, rel_schema.name)
                        references = [reference] if reference.id else []
                    else:
                        manager: RelationshipManagerSync = getattr(node, rel_schema.name)
                        references = manager.peers if manager.initialized else []
                except FieldNotLoadedError:
                    continue
                for reference in references:
                    peer_id, kind = reference.id, reference.typename
                    if not peer_id or not kind or peer_id in seen:
                        continue
                    # Each peer is checked once, however many nodes refer to it.
                    seen.add(peer_id)
                    if getattr(self, kind, None) is None:
                        continue
                    stored = self.client.store.get(key=peer_id, kind=kind, raise_when_missing=False)
                    kind_schema = self.schema.get(kind)
                    # An `include` read stores a reference without attributes for every peer of the
                    # nodes it reads; the conversion would read such a peer again, one by one.
                    if stored is not None and (
                        kind_schema is None or _node_has_complete_attributes(stored, kind_schema)
                    ):
                        if kind_schema is not None:
                            stored_by_kind.setdefault(kind, []).append(stored)
                        continue
                    missing.setdefault(kind, []).append(peer_id)
        for kind, stored_nodes in stored_by_kind.items():
            model = getattr(self, kind)
            _, identifier_relationships = self._mapped_fields(kind, set(model._identifiers))
            for peer_kind, ids in self._missing_peer_ids(stored_nodes, identifier_relationships, seen).items():
                missing.setdefault(peer_kind, []).extend(ids)
        return missing

    def _read_peers_by_id(self, missing: Mapping[str, list[str]]) -> dict[str, list[InfrahubNodeSync]]:
        """Read into the SDK store the identifiers of the nodes whose ids `missing` holds by kind.

        Return the nodes read, by kind. Each request reads one page of ids of one kind. It sets
        `limit` to the number of ids, so the SDK sends no second request to count the nodes,
        and it does not use the SDK parallel mode, which ignores `limit`
        (opsmill/infrahub-sdk-python#1583).

        The pages of every kind are sent together, at most `max_concurrent_execution` at a
        time. The workers only send the requests: the SDK store is not safe to write from
        several threads, so this thread stores the nodes of each page, in the order of the
        kinds and of the pages, as a read of one page after another does. When a page fails,
        the pages not yet sent are cancelled and the error is raised; the pages before it in
        that order are stored. With a concurrency of 1, the pages are read one after another
        in this thread.

        When `only` cannot select the identifiers of a kind, nothing of that kind is read: an
        `include` read would store a reference without attributes for every peer of the nodes
        it reads, in place of the fuller nodes the store may hold.
        """
        pages: list[tuple[str, list[str], list[str]]] = []
        loaded: dict[str, list[InfrahubNodeSync]] = {}
        page_size = self.client.pagination_size
        for kind, ids in missing.items():
            loaded[kind] = []
            identifiers = list(getattr(self, kind)._identifiers)
            if "only" not in _field_selection(self.schema.get(kind), identifiers):
                logger.debug("Cannot select the identifiers of %s with `only`; its peers are read one by one", kind)
                continue
            pages.extend((kind, ids[start : start + page_size], identifiers) for start in range(0, len(ids), page_size))

        def read_page(kind: str, chunk: list[str], identifiers: list[str]) -> list[InfrahubNodeSync]:
            return self.client.filters(kind=kind, ids=chunk, limit=len(chunk), populate_store=False, only=identifiers)

        def store_page(kind: str, nodes: list[InfrahubNodeSync]) -> None:
            # What `filters(populate_store=True)` does; a read with `only` and without
            # `prefetch_relationships` builds no related node to store.
            for node in nodes:
                if node.id:
                    self.client.store.set(node=node)
            loaded[kind].extend(nodes)

        concurrency = min(self.client.max_concurrent_execution, len(pages))
        if concurrency <= 1:
            for kind, chunk, identifiers in pages:
                store_page(kind, read_page(kind, chunk, identifiers))
            return loaded
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [(kind, pool.submit(read_page, kind, chunk, identifiers)) for kind, chunk, identifiers in pages]
            for index, (kind, future) in enumerate(futures):
                try:
                    nodes = future.result()
                except BaseException:
                    for _, pending in futures[index + 1 :]:
                        pending.cancel()
                    raise
                store_page(kind, nodes)
        return loaded

    def _resolve_peer_unique_id(
        self,
        *,
        parent_node: InfrahubNodeSync,
        rel_name: str,
        peer_node: InfrahubNodeSync,
    ) -> str | None:
        """Resolve a peer node to its DiffSync unique_id.

        Returns None if the peer cannot be mapped (no DiffSync model, or
        `continue_on_error` is set and the peer is missing identifier values).
        Raises ``PeerIdentifierError`` otherwise so the operator sees actionable
        context instead of a bare ``KeyError``.
        """
        peer_kind = peer_node.get_kind()
        peer_model = getattr(self, peer_kind, None)
        if not peer_model:
            logger.warning("Unable to map '%s' with kind '%s' - Ignored", peer_node, peer_kind)
            return None

        identifiers = tuple(peer_model._identifiers)
        # Only the identifiers are converted: converting every relationship of the peer would
        # follow loops such as device > primary IP address > interface > device without end.
        try:
            peer_data = self.infrahub_node_to_diffsync(peer_node, fields=identifiers)
        except FieldNotLoadedError:
            # A peer prefetched through a relationship to a generic is built from the generic's
            # fields and lacks those only its concrete kind defines. The additive `include`
            # left them empty and the peer was fetched again; do the same here.
            peer_node = self.client.get(id=peer_node.id, kind=peer_kind, populate_store=True)
            peer_data = self.infrahub_node_to_diffsync(peer_node, fields=identifiers)
        missing = tuple(k for k in identifiers if k not in peer_data)
        if missing:
            # The other fields of the peer are read from its schema, not converted, for the
            # same reason: converting its relationships would follow the loop.
            present = dict.fromkeys([*peer_data, *self._peer_fields_for_error(peer_node)])
            err = PeerIdentifierError(
                parent_kind=parent_node.get_kind(),
                parent_id=str(getattr(parent_node, "id", None)),
                rel_name=rel_name,
                peer_kind=peer_kind,
                peer_id=str(getattr(peer_node, "id", None)),
                identifiers=identifiers,
                missing_keys=missing,
                present_keys=tuple(key for key in present if key not in missing),
            )
            if self.continue_on_error:
                logger.warning("Skipping peer relationship: %s", err)
                return None
            raise err

        # Conversion runs before model_loader filters and transforms records. Only the
        # loader may add models to the DiffSync store, so excluded peers stay excluded.
        return peer_model.create_unique_id(**{k: peer_data[k] for k in identifiers})

    def _mapped_fields(
        self, node_kind: str, wanted: set[str] | None = None
    ) -> tuple[list[str], list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]]]:
        """Return the attributes and relationships of a kind that the schema_mapping maps.

        Each relationship comes with the schema of its peer kind. A relationship whose peer
        kind is not in the adapter's schema is left out. When `wanted` is set, only the names
        it holds are returned.
        """
        # Schema comes from the adapter's loaded mapping; the SDK schema manager is not
        # consulted because a node built with an explicit schema is absent from its cache
        # and a lookup there could fetch.
        node_schema = self.schema[node_kind]
        attr_names = [
            attr_name
            for attr_name in node_schema.attribute_names
            if (wanted is None or attr_name in wanted)
            and has_field(config=self.config, name=node_kind, field=attr_name)
        ]
        relationships: list[tuple[RelationshipSchemaAPI, MainSchemaTypesAPI]] = []
        for rel_schema in node_schema.relationships:
            if wanted is not None and rel_schema.name not in wanted:
                continue
            if not has_field(config=self.config, name=node_kind, field=rel_schema.name):
                continue
            peer_schema = self.schema.get(rel_schema.peer)
            if peer_schema is not None:
                relationships.append((rel_schema, peer_schema))
        return attr_names, relationships

    def _peer_fields_for_error(self, peer_node: InfrahubNodeSync) -> list[str]:
        """List the fields that a full conversion of a peer would set, for an error message.

        Reads only the peer's schema and the ids the peer holds: no peer of the peer is
        resolved and nothing is fetched, so a relationship loop is not followed. A relationship
        of cardinality one is listed when it holds an id, whether or not that id resolves. A
        relationship that the read of the peer did not fetch, such as a peer read with its
        identifiers only, is not listed.
        """
        attr_names, relationships = self._mapped_fields(peer_node.get_kind())
        rel_names: list[str] = []
        for rel_schema, _ in relationships:
            if rel_schema.cardinality == "many":
                rel_names.append(rel_schema.name)
                continue
            try:
                peer_id = getattr(peer_node, rel_schema.name).id
            except FieldNotLoadedError:
                continue
            if peer_id:
                rel_names.append(rel_schema.name)
        return [*attr_names, *rel_names]

    def _note_incomplete(self, node: InfrahubNodeSync, relationship: str) -> None:
        """Remember that a node is loaded without one of the peers of a relationship."""
        if self.incomplete_relationships is None:
            self.incomplete_relationships = {}
        self.incomplete_relationships.setdefault(str(node.id), set()).add(relationship)

    def _skip_unmapped_peer(self, reference: RelatedNodeBase) -> bool:
        """Return whether a peer reference names a kind that has no DiffSync model, after a warning.

        Such a peer cannot be converted, so it is skipped without being read. A reference
        without a kind is resolved as before.
        """
        kind = reference.typename
        if kind and getattr(self, kind, None) is None:
            logger.warning("Unable to map '%s' with kind '%s' - Ignored", reference.id, kind)
            return True
        return False

    def infrahub_node_to_diffsync(self, node: InfrahubNodeSync, fields: Iterable[str] | None = None) -> dict[str, Any]:
        """
        Convert an Infrahub node into a dictionary suitable for creating a DiffSyncModel.

        Handles attribute conversion and relationship resolution. When `fields` is set, only
        the attributes and relationships it names are converted, for example the identifiers
        of a peer.
        """
        wanted = set(fields) if fields is not None else None
        data: dict[str, Any] = {"local_id": str(node.id)}
        attr_names, relationships = self._mapped_fields(node.get_kind(), wanted)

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
                if not rel.id:
                    continue
                if self._skip_unmapped_peer(rel):
                    self._note_incomplete(node, rel_schema.name)
                    continue
                peer_node = resolve_peer_node(
                    key=rel.id,
                    rel_schema=rel_schema,
                    peer_schema=peer_schema,
                    store=self.client.store,
                    client=self.client,
                    fallback=True,
                    schemas=self.schema,
                )
                unique_id = (
                    self._resolve_peer_unique_id(parent_node=node, rel_name=rel_schema.name, peer_node=peer_node)
                    if peer_node
                    else None
                )
                if unique_id is None:
                    self._note_incomplete(node, rel_schema.name)
                    continue
                data[rel_schema.name] = unique_id

            elif rel_schema.cardinality == "many":
                values = []
                rel_manager: RelationshipManagerSync = getattr(node, rel_schema.name)
                if not rel_manager.initialized:
                    rel_manager.fetch()
                for peer in rel_manager.peers:
                    if self._skip_unmapped_peer(peer):
                        self._note_incomplete(node, rel_schema.name)
                        continue
                    peer_node = resolve_peer_node(
                        # TODO: the SDK types a peer id as optional; peers of a fetched manager carry one.
                        key=peer.id,  # ty: ignore[invalid-argument-type]
                        rel_schema=rel_schema,
                        peer_schema=peer_schema,
                        store=self.client.store,
                        client=self.client,
                        fallback=True,
                        schemas=self.schema,
                    )
                    unique_id = (
                        self._resolve_peer_unique_id(parent_node=node, rel_name=rel_schema.name, peer_node=peer_node)
                        if peer_node
                        else None
                    )
                    if unique_id is None:
                        self._note_incomplete(node, rel_schema.name)
                        continue
                    values.append(unique_id)
                data[rel_schema.name] = sorted(values)

        return data


class InfrahubModel(DiffSyncModelMixin, DiffSyncModel):
    @classmethod
    def create(
        cls,
        adapter: Adapter,
        ids: dict[Any, Any],
        attrs: dict[Any, Any],
    ) -> Self | None:
        if not isinstance(adapter, InfrahubAdapter):
            msg = f"{cls.__name__}.create expected an InfrahubAdapter, got {type(adapter).__name__}"
            raise TypeError(msg)
        node_schema = adapter.client.schema.get(kind=cls.__name__)
        # client.schema.get() returns the wider MainSchemaTypesAPI; diffsync_to_infrahub needs NodeSchemaAPI.
        if not isinstance(node_schema, NodeSchemaAPI):
            msg = f"Expected NodeSchemaAPI for {cls.__name__}, got {type(node_schema).__name__}"
            raise TypeError(msg)
        queue = adapter.write_queue
        if queue.enabled:
            # A peer still in the queue has no id yet: send it before this node refers to it.
            queue.make_room(cls.__name__, _relationship_values(node_schema, {**ids, **attrs}))
        data = diffsync_to_infrahub(
            ids=ids,
            attrs=attrs,
            node_schema=node_schema,
            store=adapter.client.store,
            schemas=adapter.schema,
            peer_id_lookup=adapter.peer_id_from_records,
        )
        unique_id = cls(**ids, **attrs).get_unique_id()
        source_id = adapter.source_node.id if adapter.source_node else None
        owner_id = adapter.owner_node.id if adapter.owner_node else None
        create_data = adapter.client.schema.generate_payload_create(
            schema=node_schema, data=data, source=source_id, owner=owner_id, is_protected=True
        )
        node = adapter.client.create(kind=cls.__name__, data=create_data)
        if queue.enabled:
            # The check that `save(allow_upsert=True)` runs before it sends the mutation.
            node._validate_upsert(allow_upsert=True)
            model = super().create(adapter=adapter, ids=ids, attrs=attrs)
            # The flush gives the node's id to the model and puts the node in the SDK store.
            queue.add(_PendingWrite(kind=cls.__name__, unique_id=unique_id, action="create", node=node, model=model))
            return model
        node.save(allow_upsert=True)
        adapter.client.store.set(key=unique_id, node=node)

        model = super().create(adapter=adapter, ids=ids, attrs=attrs)
        if model is not None:
            # The snapshot taken after the sync carries this id, so a warm run can update the
            # node and refer to it as a peer without reading it again.
            model.local_id = str(node.id)
        return model

    def update(self, attrs: dict) -> Self | None:
        adapter = self.adapter
        if not isinstance(adapter, InfrahubAdapter):
            msg = f"{self.__class__.__name__}.update expected an InfrahubAdapter, got {type(adapter).__name__}"
            raise TypeError(msg)
        queue = adapter.write_queue
        # The current peers, read before `super().update` replaces them with the new ones.
        previous = self._previous_many_peers(adapter, attrs)
        if not queue.enabled:
            node = self._apply_update(adapter, attrs, previous)
            if node is not None:
                node.save(allow_upsert=True)
            return super().update(attrs=attrs)
        kind = self.__class__.__name__
        # A peer still in the queue has no id yet: send it before the update refers to it.
        queue.make_room(kind, _relationship_values(adapter.schema[kind], attrs))
        changes = dict(attrs)
        queue.add(
            _PendingWrite(
                kind=kind,
                unique_id=self.get_unique_id(),
                action="update",
                prepare=lambda: self._apply_update(adapter, changes, previous),
            )
        )
        return super().update(attrs=attrs)

    def _previous_many_peers(self, adapter: InfrahubAdapter, attrs: Mapping[str, Any]) -> dict[str, list[str]]:
        """Return the current DiffSync peers of each cardinality-many relationship in `attrs`."""
        node_schema = adapter.schema.get(self.__class__.__name__)
        if node_schema is None:
            return {}
        return {
            rel_schema.name: list(getattr(self, rel_schema.name, None) or [])
            for rel_schema in node_schema.relationships
            if rel_schema.cardinality == "many" and rel_schema.name in attrs
        }

    def _prepare_update(
        self,
        adapter: InfrahubAdapter,
        attrs: Mapping[str, Any],
        previous: Mapping[str, list[str]] | None = None,
    ) -> tuple[InfrahubNodeSync, list[ManyRelationshipChange]]:
        """Build the node of this model with `attrs` applied, from what the destination load holds.

        The node is built from the model's Infrahub id, and the changed peers of each
        cardinality-many relationship are found from `previous`, its current DiffSync peers, so
        no request is sent. The node is read from Infrahub instead when the model has no id,
        when its kind is not a node kind, or when a peer to remove has no known Infrahub id.

        Return the node, ready to save without its cardinality-many relationships, and the
        changed peers of those relationships, to send with `send_many_relationship_changes`.
        """
        kind = self.__class__.__name__
        source_id = adapter.source_node.id if adapter.source_node else None
        owner_id = adapter.owner_node.id if adapter.owner_node else None
        node_schema = adapter.schema.get(kind)
        if previous is None:
            reason = "the current peers of its relationships are not known"
        elif not self.local_id:
            reason = "it has no Infrahub id"
        elif not isinstance(node_schema, NodeSchemaAPI):
            reason = "its kind is not a node kind"
        else:
            node = InfrahubNodeSync(client=adapter.client, schema=node_schema, data={"id": self.local_id})
            try:
                changes = update_node(
                    node=node,
                    attrs=attrs,
                    client=adapter.client,
                    node_schema=node_schema,
                    schemas=adapter.schema,
                    source=source_id,
                    owner=owner_id,
                    peer_id_lookup=adapter.peer_id_from_records,
                    previous_peers=previous,
                )
            except ExistingPeerNotFoundError as exc:
                reason = f"the Infrahub id of its peer [{exc}] to remove is not known"
            else:
                return node, changes
        logger.info("Reading %s [%s] before its update: %s", kind, self.get_unique_id(), reason)
        # Read only the fields that change: the upsert then sends only those fields and the
        # id, and a cardinality-many relationship comes with its peers as references, so its
        # peers are not read again. Other fields keep their value in Infrahub.
        selection = _field_selection(adapter.schema.get(kind), list(attrs))
        if "only" in selection:
            node = adapter.client.get(id=self.local_id, kind=kind, populate_store=False, **selection)
        else:
            node = adapter.client.get(id=self.local_id, kind=kind)
        changes = update_node(
            node=node,
            attrs=attrs,
            client=adapter.client,
            node_schema=adapter.schema[node.get_kind()],
            schemas=adapter.schema,
            source=source_id,
            owner=owner_id,
            peer_id_lookup=adapter.peer_id_from_records,
            is_mapped_kind=adapter.has_model,
        )
        return node, changes

    def _apply_update(
        self,
        adapter: InfrahubAdapter,
        attrs: Mapping[str, Any],
        previous: Mapping[str, list[str]] | None = None,
    ) -> InfrahubNodeSync | None:
        """Build the node, send the changed peers of its cardinality-many relationships, and return it.

        A cardinality-many relationship is sent as its changed peers only, with the node's id.
        Return the node, ready for its Upsert, when another field changes, and None when there
        is nothing else to send.

        Raises:
            RelationshipChangeError: A RelationshipAdd or RelationshipRemove failed.
        """
        node, changes = self._prepare_update(adapter, attrs, previous)
        try:
            send_many_relationship_changes(adapter.client, node, changes)
        except SdkError as exc:
            raise RelationshipChangeError(str(exc)) from exc
        if set(attrs) - {change.name for change in changes}:
            return node
        return None
