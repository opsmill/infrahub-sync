"""Grouped, concurrent writes of the Infrahub destination.

A fake GraphQL server answers the requests that a real `InfrahubClientSync` sends: aliased
Upsert mutations and reads of nodes by id. It records every request, and refuses the
mutations of the names it is told to refuse, as Infrahub does: with an error whose `path`
names the alias.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import TYPE_CHECKING, Any, ClassVar, cast

import pytest
from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.exceptions import GraphQLError, ServerNotReachableError
from infrahub_sdk.graphql import Mutation
from infrahub_sdk.schema import BranchSchema, MainSchemaTypesAPI, NodeSchemaAPI

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import (
    DEFAULT_WRITE_BATCH_SIZE,
    InfrahubAdapter,
    InfrahubModel,
    InfrahubWriteError,
)

if TYPE_CHECKING:
    from infrahub_sdk.node import Attribute

SITE = NodeSchemaAPI.model_validate(
    {"name": "Site", "namespace": "Infra", "attributes": [{"name": "name", "kind": "Text"}]}
)
DEVICE = NodeSchemaAPI.model_validate(
    {
        "name": "Device",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "serial", "kind": "Text", "optional": True}],
        "relationships": [{"name": "site", "peer": "InfraSite", "cardinality": "one", "optional": True}],
    }
)
LOCATION = NodeSchemaAPI.model_validate(
    {
        "name": "Location",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "parent", "peer": "InfraLocation", "cardinality": "one", "optional": True}],
    }
)
SCHEMAS: dict[str, MainSchemaTypesAPI] = {"InfraSite": SITE, "InfraDevice": DEVICE, "InfraLocation": LOCATION}


class InfraSite(InfrahubModel):
    """DiffSync model of a site, keyed on its name."""

    _modelname = "InfraSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str


class InfraDevice(InfrahubModel):
    """DiffSync model of a device, keyed on its name, with a serial number and a site."""

    _modelname = "InfraDevice"
    _identifiers = ("name",)
    _attributes = ("serial", "site")

    name: str
    serial: str | None = None
    site: str | None = None


class InfraLocation(InfrahubModel):
    """DiffSync model of a location, whose parent is a location."""

    _modelname = "InfraLocation"
    _identifiers = ("name",)
    _attributes = ("parent",)

    name: str
    parent: str | None = None


class FakeInfrahub:
    """Answer aliased Upsert mutations and reads by id, and record each request.

    A created node gets the id `id-<name>`. A mutation of a name in `refuse` fails with an
    error whose path names its alias; when `unplaced_error` is set, a request fails with an
    error that names no alias.
    """

    def __init__(self, nodes: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.nodes = nodes or {}
        self.refuse: set[str] = set()
        self.unplaced_error = False
        self.unreachable = False
        self.mutations: list[str] = []
        self.variables: list[dict[str, Any]] = []
        self.queries: list[str] = []
        self.threads: set[str] = set()

    def __call__(self, query: str, variables: dict[str, Any] | None = None, **_: Any) -> dict[str, Any]:  # noqa: ANN401
        text = " ".join(query.split())
        if not text.startswith("mutation"):
            self.queries.append(text)
            return self._read(text)
        self.mutations.append(text)
        self.variables.append(variables or {})
        self.threads.add(threading.current_thread().name)
        if self.unreachable:
            raise ServerNotReachableError(address="http://infrahub.invalid")
        if self.unplaced_error:
            raise GraphQLError(errors=[{"message": "Field 'x' is not defined"}], query=query)
        data: dict[str, Any] = {}
        errors: list[dict[str, Any]] = []
        blocks = re.split(r" (?=m\d+: \w+Upsert\()", text)[1:] or [text]
        for block in blocks:
            alias_match = re.match(r"(m\d+): ", block)
            alias = alias_match.group(1) if alias_match else re.findall(r"(\w+Upsert)\(", block)[0]
            name = re.search(r'name: \{ value: "([^"]+)"', block)
            ids = re.findall(r'\bid: "([^"]+)"', block)
            if name and name.group(1) in self.refuse:
                data[alias] = None
                errors.append({"message": f"Violates uniqueness constraint 'name' ({name.group(1)})", "path": [alias]})
                continue
            node_id = f"id-{name.group(1)}" if name else ids[-1]
            data[alias] = {"ok": True, "object": {"id": node_id}}
        if errors:
            # As `execute_graphql` does: the data of the mutations that succeeded is dropped.
            raise GraphQLError(errors=errors, query=query)
        return data

    def _read(self, text: str) -> dict[str, Any]:
        match = re.search(r"\{ (\w+)\((.*?)\) \{ count edges", text)
        assert match is not None, text
        kind = match.group(1)
        wanted = re.findall(r'"([^"]+)"', match.group(2))
        records = [record for record in self.nodes.get(kind, []) if record["id"] in wanted]
        edges = []
        for record in records:
            node: dict[str, Any] = {"id": record["id"], "__typename": kind, "display_label": record["id"]}
            for name, value in record["attributes"].items():
                if re.search(rf"\b{name} {{ value", text):
                    node[name] = {"value": value}
            edges.append({"node": node})
        return {kind: {"count": len(edges), "edges": edges}}


def _adapter(server: FakeInfrahub, batch_size: int = 2, concurrency: int = 2) -> InfrahubAdapter:
    """Build a destination adapter on a real SDK client whose requests go to `server`."""
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(BranchSchema(hash="test", nodes=SCHEMAS), branch="main")
    client.execute_graphql = server  # ty: ignore[invalid-assignment]
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.target = "destination"
    adapter.config = SyncConfig(
        name="t",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name=name,
                mapping=name.lower(),
                identifiers=["name"],
                fields=[SchemaMappingField(name=field, mapping=field) for field in fields],
            )
            for name, fields in (
                ("InfraSite", ["name"]),
                ("InfraDevice", ["name", "serial", "site"]),
                ("InfraLocation", ["name", "parent"]),
            )
        ],
    )
    adapter.client = client
    adapter.schema = dict(SCHEMAS)
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    # The answer of Infrahub 1.12 to the question about its relationship form, which the server does not know.
    adapter._relationship_objects = False
    adapter.write_batch_size = batch_size
    adapter.write_concurrency = concurrency
    adapter.InfraSite = InfraSite  # ty: ignore[missing-attribute]
    adapter.InfraDevice = InfraDevice  # ty: ignore[missing-attribute]
    adapter.InfraLocation = InfraLocation  # ty: ignore[missing-attribute]
    return adapter


def _stored_device(index: int) -> InfraDevice:
    """Return the DiffSync model of a device that Infrahub holds with the id `device-<index>`."""
    device = InfraDevice(name=f"leaf{index}", serial="old")
    device.local_id = f"device-{index}"
    return device


def _aliases(mutation: str) -> list[str]:
    return re.findall(r"\b(m\d+): \w+Upsert\(", mutation)


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, (DEFAULT_WRITE_BATCH_SIZE, 5)),
        ({"write_batch_size": 50}, (50, 5)),
        ({"write_concurrency": 16}, (DEFAULT_WRITE_BATCH_SIZE, 16)),
        ({"write_batch_size": 1, "write_concurrency": 1}, (1, 1)),
    ],
)
def test_write_settings_default_to_groups_of_20_and_the_sdk_concurrency(
    settings: dict[str, Any], expected: tuple[int, int]
) -> None:
    assert infrahub_adapter._write_config(settings, default_concurrency=5) == expected


@pytest.mark.parametrize("value", [0, -1, "20", True])
def test_a_write_setting_that_is_not_a_positive_integer_is_refused(value: object) -> None:
    with pytest.raises(ValueError, match="write_batch_size"):
        infrahub_adapter._write_config({"write_batch_size": value}, default_concurrency=5)


def test_the_request_renders_each_mutation_as_the_sdk_renders_it_alone() -> None:
    client = InfrahubClientSync(config=Config(address="http://infrahub.invalid", default_branch="main"))
    client.schema.set_cache(BranchSchema(hash="test", nodes=SCHEMAS), branch="main")
    node = client.create(kind="InfraSite", data={"name": 'site "one", café'})
    input_data = node._generate_input_data(exclude_hfid=True)
    query = node._generate_mutation_query()
    single = Mutation(
        mutation="InfraSiteUpsert",
        input_data=input_data["data"],
        query=query,
        variables=input_data["mutation_variables"],
    ).render()

    rendered = infrahub_adapter._render_upsert_request([("m0", "InfraSiteUpsert", input_data, query)])

    assert " ".join(rendered.split()) == " ".join(single.split()).replace("InfraSiteUpsert(", "m0: InfraSiteUpsert(")
    # The value is sent as a variable, which the request declares.
    assert list(input_data["variables"].values()) == ['site "one", café']


def test_creates_are_sent_in_groups_and_each_model_gets_its_id() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=2, concurrency=2)

    models = [InfraSite.create(adapter=adapter, ids={"name": f"site{index}"}, attrs={}) for index in range(5)]
    # The fourth create fills two requests of two, which are sent; the fifth waits.
    assert [len(_aliases(mutation)) for mutation in server.mutations] == [2, 2]
    adapter.flush_writes()

    assert sorted(len(_aliases(mutation)) for mutation in server.mutations) == [1, 2, 2]
    assert [model.local_id for model in models if model is not None] == [f"id-site{index}" for index in range(5)]
    assert adapter.client.store.get(key="site3", kind="InfraSite").id == "id-site3"


def test_a_node_of_another_kind_is_queued_after_the_peers_it_refers_to_are_sent() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=20, concurrency=2)

    InfraSite.create(adapter=adapter, ids={"name": "site1"}, attrs={})
    assert not server.mutations
    InfraDevice.create(adapter=adapter, ids={"name": "leaf1"}, attrs={"serial": "SN1", "site": "site1"})
    assert len(server.mutations) == 1
    adapter.flush_writes()

    assert "InfraSiteUpsert" in server.mutations[0]
    assert 'site: { id: "id-site1"' in server.mutations[1]


def test_a_node_that_refers_to_a_queued_node_of_its_own_kind_is_queued_after_it_is_sent() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=20, concurrency=2)

    InfraLocation.create(adapter=adapter, ids={"name": "europe"}, attrs={})
    InfraLocation.create(adapter=adapter, ids={"name": "france"}, attrs={})
    # A third location whose parent is a location still in the queue: the queue is sent first.
    InfraLocation.create(adapter=adapter, ids={"name": "paris"}, attrs={"parent": "france"})
    assert len(server.mutations) == 1
    adapter.flush_writes()

    assert len(_aliases(server.mutations[0])) == 2
    assert 'parent: { id: "id-france"' in server.mutations[1]


def test_a_refused_mutation_fails_its_node_and_the_others_are_kept(caplog: pytest.LogCaptureFixture) -> None:
    server = FakeInfrahub()
    server.refuse = {"site2"}
    adapter = _adapter(server, batch_size=20, concurrency=1)
    sites = [InfraSite.create(adapter=adapter, ids={"name": f"site{index}"}, attrs={}) for index in range(3)]

    with caplog.at_level(logging.ERROR, logger=infrahub_adapter.__name__), pytest.raises(InfrahubWriteError) as info:
        adapter.flush_writes()

    assert [(f.kind, f.unique_id, f.action, f.applied) for f in info.value.failures] == [
        ("InfraSite", "site2", "create", False)
    ]
    assert "uniqueness constraint" in info.value.failures[0].message
    assert "InfraSite [site2]" in caplog.text
    # Infrahub applied the other creates, but their ids came back only with a request without errors.
    assert [site.local_id for site in sites if site is not None] == [None, None, None]


def test_an_update_in_a_request_with_a_refused_mutation_is_kept() -> None:
    server = FakeInfrahub({"InfraDevice": [{"id": "device-1", "attributes": {"serial": "old"}}]})
    server.refuse = {"leaf2"}
    adapter = _adapter(server, batch_size=20, concurrency=1)
    device = _stored_device(1)
    adapter.add(device)

    device.update(attrs={"serial": "new"})
    InfraDevice.create(adapter=adapter, ids={"name": "leaf2"}, attrs={})
    with pytest.raises(InfrahubWriteError) as info:
        adapter.flush_writes()

    assert [f.unique_id for f in info.value.failures] == ["leaf2"]
    stored = adapter.client.store.get(key="device-1", kind="InfraDevice")
    assert cast("Attribute", stored.serial).value == "new"


def test_an_error_that_names_no_mutation_fails_every_node_of_the_request() -> None:
    server = FakeInfrahub()
    server.unplaced_error = True
    adapter = _adapter(server, batch_size=20, concurrency=1)
    for index in range(2):
        InfraSite.create(adapter=adapter, ids={"name": f"site{index}"}, attrs={})

    with pytest.raises(InfrahubWriteError) as info:
        adapter.flush_writes()

    assert [(f.unique_id, f.applied) for f in info.value.failures] == [("site0", None), ("site1", None)]


def test_a_request_that_does_not_reach_infrahub_fails_its_nodes_with_an_unknown_outcome() -> None:
    server = FakeInfrahub()
    server.unreachable = True
    adapter = _adapter(server, batch_size=20, concurrency=1)
    InfraSite.create(adapter=adapter, ids={"name": "site0"}, attrs={})

    with pytest.raises(InfrahubWriteError) as info:
        adapter.flush_writes()

    assert [(f.unique_id, f.applied) for f in info.value.failures] == [("site0", None)]


def test_updates_are_sent_in_groups_without_a_read() -> None:
    devices = [{"id": f"device-{index}", "attributes": {"serial": "old"}} for index in range(4)]
    server = FakeInfrahub({"InfraDevice": devices})
    adapter = _adapter(server, batch_size=2, concurrency=2)
    models = [_stored_device(index) for index in range(4)]
    for model in models:
        adapter.add(model)

    for model in models[:3]:
        model.update(attrs={"serial": "new"})
    assert not server.queries
    adapter.flush_writes()

    assert server.queries == []
    # The two requests are sent at the same time, so the server can receive them in either order.
    assert sorted(len(_aliases(mutation)) for mutation in server.mutations) == [1, 2]
    assert all('serial: { value: "new"' in mutation for mutation in server.mutations)


def test_one_mutation_per_request_and_one_request_save_each_node_at_once() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=1, concurrency=1)

    site = InfraSite.create(adapter=adapter, ids={"name": "site1"}, attrs={})

    assert site is not None
    assert site.local_id == "id-site1"
    assert len(server.mutations) == 1
    # The mutation `save` sends, without an alias.
    assert server.mutations[0].startswith("mutation { InfraSiteUpsert(")
    assert len(adapter.write_queue) == 0


class _Source(Adapter):
    """A source adapter that holds sites."""

    InfraSite = InfraSite
    top_level: ClassVar[list[str]] = ["InfraSite"]


def test_a_sync_sends_the_queued_writes_before_it_returns() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=20, concurrency=2)
    adapter.top_level = ["InfraSite"]  # ty: ignore[invalid-attribute-access]
    source = _Source()
    for index in range(3):
        source.add(InfraSite(name=f"site{index}"))

    adapter.sync_from(source)

    assert len(adapter.write_queue) == 0
    assert len(_aliases(server.mutations[0])) == 3
    assert cast("InfraSite", adapter.get("InfraSite", "site2")).local_id == "id-site2"


def test_a_failed_sync_still_sends_the_writes_queued_before_the_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=20, concurrency=2)

    def _fail_after_one_create(self: InfrahubAdapter, *_: Any, **__: Any) -> None:  # noqa: ANN401
        InfraSite.create(adapter=self, ids={"name": "site0"}, attrs={})
        msg = "the engine failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(Adapter, "sync_from", _fail_after_one_create)

    with pytest.raises(RuntimeError, match="the engine failed"):
        adapter.sync_from(_Source())

    assert len(server.mutations) == 1


@pytest.mark.parametrize("unreachable", [True, False], ids=["sdk-error", "other-error"])
def test_a_failed_last_flush_does_not_replace_the_error_of_the_sync(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, *, unreachable: bool
) -> None:
    server = FakeInfrahub()
    server.unreachable = unreachable
    adapter = _adapter(server, batch_size=20, concurrency=2)
    if not unreachable:
        # An error that the SDK does not raise, such as a bug, raised by the request.
        adapter.client.execute_graphql = _raise_type_error

    def _fail_after_one_create(self: InfrahubAdapter, *_: Any, **__: Any) -> None:  # noqa: ANN401
        InfraSite.create(adapter=self, ids={"name": "site0"}, attrs={})
        msg = "the engine failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(Adapter, "sync_from", _fail_after_one_create)

    with caplog.at_level(logging.ERROR, logger=infrahub_adapter.__name__), pytest.raises(RuntimeError, match="engine"):
        adapter.sync_from(_Source())

    assert "could not all be sent" in caplog.text


def _raise_type_error(*_: Any, **__: Any) -> dict[str, Any]:  # noqa: ANN401
    msg = "a bug in the request"
    raise TypeError(msg)


def test_the_requests_of_a_flush_are_sent_from_worker_threads() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, batch_size=1, concurrency=4)
    for index in range(8):
        InfraSite.create(adapter=adapter, ids={"name": f"site{index}"}, attrs={})
    adapter.flush_writes()

    assert len(server.mutations) == 8
    assert threading.main_thread().name not in server.threads


def _site_write(adapter: InfrahubAdapter, name: str) -> infrahub_adapter._PendingWrite:
    """Return a queued create of the site `name`."""
    node = adapter.client.create(kind="InfraSite", data={"name": name})
    return infrahub_adapter._PendingWrite(kind="InfraSite", unique_id=name, action="create", node=node)


def _file_object_write(
    adapter: InfrahubAdapter,
    name: str,
    saved: list[str],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None = None,
) -> infrahub_adapter._PendingWrite:
    """Return a queued create of a file object, whose `save` adds `name` to `saved` and raises `error`."""
    item = _site_write(adapter, name)
    node = cast("Any", item.node)
    node._file_object_support = True

    def _save(**_: Any) -> None:  # noqa: ANN401
        saved.append(name)
        if error is not None:
            raise error
        node.id = f"id-{name}"

    monkeypatch.setattr(node, "save", _save)
    return item


def test_a_failed_file_object_write_does_not_stop_the_next_one(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _adapter(FakeInfrahub())
    queue = infrahub_adapter._WriteQueue(adapter.client, batch_size=20, concurrency=1)
    saved: list[str] = []
    refused = GraphQLError(errors=[{"message": "upload refused"}], query="mutation")
    queue.add(_file_object_write(adapter, "file1", saved, monkeypatch, error=refused))
    queue.add(_file_object_write(adapter, "file2", saved, monkeypatch))

    with pytest.raises(InfrahubWriteError) as info:
        queue.flush()

    assert saved == ["file1", "file2"]
    assert [(f.unique_id, f.action, f.applied) for f in info.value.failures] == [("file1", "create", None)]
    assert adapter.client.store.get(key="file2", kind="InfraSite").id == "id-file2"


def test_a_grouped_write_and_a_file_object_write_that_fail_are_reported_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = FakeInfrahub()
    server.refuse = {"site1"}
    adapter = _adapter(server)
    queue = infrahub_adapter._WriteQueue(adapter.client, batch_size=20, concurrency=1)
    saved: list[str] = []
    refused = GraphQLError(errors=[{"message": "upload refused"}], query="mutation")
    queue.add(_site_write(adapter, "site1"))
    queue.add(_file_object_write(adapter, "file1", saved, monkeypatch, error=refused))

    with pytest.raises(InfrahubWriteError) as info:
        queue.flush()

    assert [(f.unique_id, f.applied) for f in info.value.failures] == [("site1", False), ("file1", None)]


def test_every_unexpected_file_object_error_is_logged_with_its_node(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    server = FakeInfrahub()
    server.refuse = {"site1"}
    adapter = _adapter(server)
    queue = infrahub_adapter._WriteQueue(adapter.client, batch_size=20, concurrency=1)
    saved: list[str] = []
    queue.add(_site_write(adapter, "site1"))
    queue.add(_file_object_write(adapter, "file1", saved, monkeypatch, error=OSError("file1 cannot be read")))
    queue.add(_file_object_write(adapter, "file2", saved, monkeypatch, error=OSError("file2 cannot be read")))

    with pytest.raises(OSError, match="file1"):
        queue.flush()

    assert saved == ["file1", "file2"]
    assert "InfraSite [site1] failed" in caplog.text
    assert "InfraSite [file1] failed with an unexpected error" in caplog.text
    assert "InfraSite [file2] failed with an unexpected error" in caplog.text
