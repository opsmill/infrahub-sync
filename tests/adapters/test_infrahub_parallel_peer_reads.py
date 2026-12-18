"""Concurrent reads of the peers that the SDK store does not hold.

A fake GraphQL server answers the reads by id that a real `InfrahubClientSync` sends, with
only the fields each read selects, and records the kind, the ids and the thread of each read.
"""

from __future__ import annotations

import re
import threading
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.schema import BranchSchema, MainSchemaTypesAPI, NodeSchemaAPI
from typing_extensions import Self

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel

if TYPE_CHECKING:
    from collections.abc import Callable

SITE = NodeSchemaAPI.model_validate(
    {"name": "Site", "namespace": "Infra", "attributes": [{"name": "name", "kind": "Text"}]}
)
DEVICE = NodeSchemaAPI.model_validate(
    {
        "name": "Device",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "site", "peer": "InfraSite", "cardinality": "one", "optional": True}],
    }
)
GROUP = NodeSchemaAPI.model_validate(
    {
        "name": "Group",
        "namespace": "Infra",
        "attributes": [{"name": "name", "kind": "Text"}],
        "relationships": [{"name": "members", "peer": "InfraDevice", "cardinality": "many", "optional": True}],
    }
)
SCHEMAS: dict[str, MainSchemaTypesAPI] = {"InfraSite": SITE, "InfraDevice": DEVICE, "InfraGroup": GROUP}
WAIT = 5  # seconds; a wait that would never end fails the test instead


class InfraSite(InfrahubModel):
    """DiffSync model of a site, keyed on its name."""

    _modelname = "InfraSite"
    _identifiers = ("name",)
    _attributes = ()

    name: str


class InfraDevice(InfrahubModel):
    """DiffSync model of a device, keyed on its name and its site: an identifier is a relationship."""

    _modelname = "InfraDevice"
    _identifiers = ("name", "site")
    _attributes = ()

    name: str
    site: str | None = None


class InfraGroup(InfrahubModel):
    """DiffSync model of a group of devices."""

    _modelname = "InfraGroup"
    _identifiers = ("name",)
    _attributes = ("members",)

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


class InfraSiteByLabel(InfraSite):
    """A site model whose identifier is not a field of the schema, so `only` cannot select it."""

    _identifiers = ("label",)

    label: str | None = None


def _reference(node_id: str, kind: str) -> dict[str, Any]:
    return {"node": {"id": node_id, "hfid": None, "display_label": None, "__typename": kind}}


DEVICE_COUNT = 5


def _dataset() -> dict[str, list[dict[str, Any]]]:
    sites = [{"id": f"site-{index}", "attributes": {"name": f"site{index}"}} for index in range(2)]
    devices = [
        {"id": f"device-{index}", "attributes": {"name": f"leaf{index}"}, "one": {"site": f"site-{index % 2}"}}
        for index in range(DEVICE_COUNT)
    ]
    members = [_reference(f"device-{index}", "InfraDevice") for index in range(DEVICE_COUNT)]
    group = {"id": "group-1", "attributes": {"name": "g1"}, "many": {"members": members}}
    return {"InfraSite": sites, "InfraDevice": devices, "InfraGroup": [group]}


class FakeInfrahub:
    """Answer reads from an in-memory dataset, and record the kind, ids and thread of each read.

    `barrier`, when set, makes each read by id wait until that many reads are in flight.
    `fail_on`, when set, is an id whose page fails with a GraphQL error.
    """

    def __init__(self) -> None:
        self.nodes = _dataset()
        self.reads: list[tuple[str, list[str], str]] = []
        self.barrier: threading.Barrier | None = None
        self.fail_on: str | None = None
        self.error = GraphQLError(errors=[{"message": "the page failed"}])
        self._lock = threading.Lock()
        self.in_flight = 0
        self.most_in_flight = 0

    def __call__(self, query: str, variables: dict[str, Any] | None = None, **_: Any) -> dict[str, Any]:  # noqa: ANN401
        text = " ".join(query.split())
        match = re.search(r"\{ (\w+)(?:\((.*?)\))? \{ count edges", text)
        assert match is not None, text
        kind, arguments = match.group(1), match.group(2) or ""
        ids_match = re.search(r"ids: \[(.*?)\]", arguments)
        wanted = re.findall(r'"([^"]+)"', ids_match.group(1)) if ids_match else None
        if wanted is not None:
            with self._lock:
                self.reads.append((kind, wanted, threading.current_thread().name))
                self.in_flight += 1
                self.most_in_flight = max(self.most_in_flight, self.in_flight)
            try:
                if self.barrier is not None:
                    self.barrier.wait(timeout=WAIT)
                if self.fail_on in wanted:
                    raise self.error
            finally:
                with self._lock:
                    self.in_flight -= 1
        records = [r for r in self.nodes.get(kind, []) if wanted is None or r["id"] in wanted]
        offset, limit = (variables or {}).get("offset", 0), (variables or {}).get("limit", len(records))
        edges = [{"node": self._select(kind, record, text)} for record in records[offset : offset + limit]]
        return {kind: {"count": len(records), "edges": edges}}

    @staticmethod
    def _select(kind: str, record: dict[str, Any], text: str) -> dict[str, Any]:
        node: dict[str, Any] = {"id": record["id"], "__typename": kind, "display_label": record["id"]}
        for name, value in record.get("attributes", {}).items():
            if re.search(rf"\b{name} {{ value", text):
                node[name] = {"value": value}
        for name, peer_id in record.get("one", {}).items():
            if re.search(rf"\b{name} {{ node", text):
                node[name] = _reference(peer_id, "InfraSite")
        for name, peers in record.get("many", {}).items():
            if re.search(rf"\b{name} {{ edges", text):
                node[name] = {"edges": peers}
        return node


def _adapter(server: FakeInfrahub, concurrency: int, page_size: int = 2) -> InfrahubAdapter:
    """Build an adapter on a real SDK client whose requests go to `server`."""
    client = InfrahubClientSync(
        config=Config(
            address="http://infrahub.invalid",
            default_branch="main",
            pagination_size=page_size,
            max_concurrent_execution=concurrency,
        )
    )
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
                fields=[
                    SchemaMappingField(name=field, mapping=field, reference=reference) for field, reference in fields
                ],
            )
            for name, fields in (
                ("InfraSite", [("name", None)]),
                ("InfraDevice", [("name", None), ("site", "InfraSite")]),
                ("InfraGroup", [("name", None), ("members", "InfraDevice")]),
            )
        ],
    )
    adapter.client = client
    adapter.schema = dict(SCHEMAS)
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.InfraSite = InfraSite  # ty: ignore[missing-attribute]
    adapter.InfraDevice = InfraDevice  # ty: ignore[missing-attribute]
    adapter.InfraGroup = InfraGroup  # ty: ignore[missing-attribute]
    return adapter


def _stored_ids(adapter: InfrahubAdapter, kind: str) -> list[str]:
    ids = [f"{kind.removeprefix('Infra').lower()}-{index}" for index in range(DEVICE_COUNT)]
    return [node_id for node_id in ids if adapter.client.store.get(key=node_id, kind=kind, raise_when_missing=False)]


EXPECTED_MEMBERS = sorted(f"leaf{index}__site{index % 2}" for index in range(DEVICE_COUNT))


@pytest.mark.parametrize("concurrency", [1, 4])
def test_members_and_the_peers_of_their_identifiers_are_read_into_the_store(concurrency: int) -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, concurrency)

    adapter.model_loader("InfraGroup", InfraGroup)

    assert adapter.get("InfraGroup", "g1").get_attrs()["members"] == EXPECTED_MEMBERS
    assert _stored_ids(adapter, "InfraDevice") == [f"device-{index}" for index in range(DEVICE_COUNT)]
    assert _stored_ids(adapter, "InfraSite") == ["site-0", "site-1"]
    # Three pages of devices, then, in the second round, one page of sites.
    assert sorted((kind, tuple(ids)) for kind, ids, _ in server.reads) == [
        ("InfraDevice", ("device-0", "device-1")),
        ("InfraDevice", ("device-2", "device-3")),
        ("InfraDevice", ("device-4",)),
        ("InfraSite", ("site-0", "site-1")),
    ]


def test_with_a_concurrency_of_1_the_pages_are_read_in_order_in_the_calling_thread() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, concurrency=1)

    loaded = adapter._read_peers_by_id({"InfraDevice": ["device-0", "device-1", "device-2"], "InfraSite": ["site-0"]})

    assert [(kind, ids) for kind, ids, _ in server.reads] == [
        ("InfraDevice", ["device-0", "device-1"]),
        ("InfraDevice", ["device-2"]),
        ("InfraSite", ["site-0"]),
    ]
    assert {thread for _, _, thread in server.reads} == {threading.current_thread().name}
    assert [node.id for node in loaded["InfraDevice"]] == ["device-0", "device-1", "device-2"]


def test_the_pages_of_several_kinds_are_read_at_the_same_time() -> None:
    server = FakeInfrahub()
    # Each read waits until two are in flight: read one after another, the first would time out.
    server.barrier = threading.Barrier(2)
    adapter = _adapter(server, concurrency=4)

    loaded = adapter._read_peers_by_id({"InfraDevice": ["device-0"], "InfraSite": ["site-0"]})

    assert [node.id for node in loaded["InfraDevice"]] == ["device-0"]
    assert [node.id for node in loaded["InfraSite"]] == ["site-0"]
    assert threading.current_thread().name not in {thread for _, _, thread in server.reads}


class _HeldFuture(Future):
    """A task that waits for a free worker: it runs, in this thread, when its result is asked for."""

    def __init__(self, fn: Callable[..., Any], args: tuple[Any, ...]) -> None:
        super().__init__()
        self.fn = fn
        self.args = args

    def run(self) -> None:
        """Run the task, unless it was cancelled."""
        if not self.set_running_or_notify_cancel():
            return
        try:
            self.set_result(self.fn(*self.args))
        except GraphQLError as exc:
            self.set_exception(exc)

    def result(self, timeout: float | None = None) -> Any:  # noqa: ANN401
        """Run the task first if no worker has run it yet."""
        if not self.done():
            self.run()
        return super().result(timeout=timeout)


class _ManualPool:
    """Stand in for ThreadPoolExecutor: run the first `max_workers` tasks at once, in this thread.

    The other tasks are held, as tasks wait for a free worker. Each runs when its result is
    asked for, or when the pool closes, unless it was cancelled.
    """

    created: ClassVar[list[_ManualPool]] = []

    def __init__(self, max_workers: int) -> None:
        self.max_workers = max_workers
        self.held: list[_HeldFuture] = []
        self.started = 0
        _ManualPool.created.append(self)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        for future in self.held:
            if not future.done():
                future.run()

    def submit(self, fn: Callable[..., Any], *args: Any) -> Future:  # noqa: ANN401
        future = _HeldFuture(fn, args)
        if self.started < self.max_workers:
            self.started += 1
            future.run()
        else:
            self.held.append(future)
        return future


@pytest.fixture(name="manual_pool")
def _manual_pool(monkeypatch: pytest.MonkeyPatch) -> type[_ManualPool]:
    """Replace the adapter's thread pool with `_ManualPool`."""
    _ManualPool.created = []
    monkeypatch.setattr(infrahub_adapter, "ThreadPoolExecutor", _ManualPool)
    return _ManualPool


@pytest.mark.parametrize(("concurrency", "pages", "workers"), [(2, 4, 2), (8, 3, 3)])
def test_no_more_pages_than_the_concurrency_are_read_at_the_same_time(
    manual_pool: type[_ManualPool], concurrency: int, pages: int, workers: int
) -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, concurrency=concurrency, page_size=1)

    loaded = adapter._read_peers_by_id({"InfraDevice": [f"device-{index}" for index in range(pages)]})

    assert [pool.max_workers for pool in manual_pool.created] == [workers]
    assert [node.id for node in loaded["InfraDevice"]] == [f"device-{index}" for index in range(pages)]


def test_a_failed_page_cancels_the_pages_that_wait_for_a_worker(manual_pool: type[_ManualPool]) -> None:
    server = FakeInfrahub()
    server.fail_on = "device-0"
    adapter = _adapter(server, concurrency=2, page_size=1)

    with pytest.raises(GraphQLError):
        adapter._read_peers_by_id({"InfraDevice": [f"device-{index}" for index in range(4)]})

    # The two pages in flight were sent; the two waiting for a worker were not.
    assert [ids for _, ids, _ in server.reads] == [["device-0"], ["device-1"]]
    assert all(future.cancelled() for future in manual_pool.created[0].held)


def test_the_nodes_come_back_in_page_order_whatever_order_the_pages_finish_in() -> None:
    server = FakeInfrahub()
    server.barrier = threading.Barrier(2)
    adapter = _adapter(server, concurrency=2, page_size=1)

    loaded = adapter._read_peers_by_id({"InfraDevice": [f"device-{index}" for index in range(4)]})

    assert server.most_in_flight <= 2
    assert [node.id for node in loaded["InfraDevice"]] == [f"device-{index}" for index in range(4)]


def test_the_store_is_written_only_from_the_calling_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, concurrency=4, page_size=1)
    threads: list[str] = []
    store_set = adapter.client.store.set

    def _set(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        threads.append(threading.current_thread().name)
        store_set(*args, **kwargs)

    monkeypatch.setattr(adapter.client.store, "set", _set)

    adapter._read_peers_by_id({"InfraDevice": ["device-0", "device-1"], "InfraSite": ["site-0"]})

    assert threads == [threading.current_thread().name] * 3


def test_a_failed_page_raises_its_error_and_the_pages_before_it_are_stored() -> None:
    server = FakeInfrahub()
    server.fail_on = "device-1"
    adapter = _adapter(server, concurrency=4, page_size=1)

    with pytest.raises(GraphQLError) as info:
        adapter._read_peers_by_id({"InfraDevice": ["device-0", "device-1", "device-2"]})

    assert info.value is server.error
    assert adapter.client.store.get(key="device-0", kind="InfraDevice", raise_when_missing=False) is not None
    assert adapter.client.store.get(key="device-2", kind="InfraDevice", raise_when_missing=False) is None


def test_a_failed_page_fails_the_load_of_the_members() -> None:
    server = FakeInfrahub()
    server.fail_on = "device-3"
    adapter = _adapter(server, concurrency=4)

    with pytest.raises(GraphQLError):
        adapter.model_loader("InfraGroup", InfraGroup)


def test_a_kind_whose_identifiers_only_cannot_select_is_not_read() -> None:
    server = FakeInfrahub()
    adapter = _adapter(server, concurrency=4)
    adapter.InfraSite = InfraSiteByLabel  # ty: ignore[missing-attribute]

    loaded = adapter._read_peers_by_id({"InfraSite": ["site-0"], "InfraDevice": ["device-0"]})

    assert loaded["InfraSite"] == []
    assert [kind for kind, _, _ in server.reads] == ["InfraDevice"]
