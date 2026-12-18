"""Live checks of warm incremental syncs to Infrahub.

A cold sync creates probe nodes and a standard group. Warm syncs then start from the
destination snapshot of the run before, read only the nodes changed since its cursor, and
write. The checks:

- a warm sync that updates attributes, replaces group members and creates a node leaves
  Infrahub as the source describes it;
- a warm sync after a node was edited in Infrahub loads that node once and writes the
  source's value back.

Skipped automatically when ``INFRAHUB_ADDRESS`` + ``INFRAHUB_API_TOKEN`` are not set. Run
locally with::

    INFRAHUB_ADDRESS=http://localhost:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    pytest tests/integration/test_infrahub_incremental_integration.py -m integration
"""

from __future__ import annotations

import os
import time
import uuid
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar, cast

import pytest
import requests
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel
from infrahub_sync.cache.sidecars import RunFile
from infrahub_sync.potenda import Potenda

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import Attribute, InfrahubNodeSync, RelationshipManagerSync

pytestmark = pytest.mark.integration

_KIND = "TestWarmProbe"
_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "WarmProbe",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "serial", "kind": "Text", "optional": True},
            ],
        },
    ],
}
_SUBHASH = "warm-integration"
_TOP_LEVEL = [_KIND, "CoreStandardGroup"]


class _SourceProbe(DiffSyncModel):
    _modelname: ClassVar[str] = _KIND
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("serial",)

    name: str
    serial: str | None = None


class _SourceGroup(DiffSyncModel):
    _modelname: ClassVar[str] = "CoreStandardGroup"
    _identifiers: ClassVar[tuple[str, ...]] = ("name",)
    _attributes: ClassVar[tuple[str, ...]] = ("members",)

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


class TestWarmProbe(InfrahubModel):
    """DiffSync model of a probe node in Infrahub, keyed on its name."""

    __test__ = False
    _modelname = _KIND
    _identifiers = ("name",)
    _attributes = ("serial",)

    name: str
    serial: str | None = None


class CoreStandardGroup(InfrahubModel):
    """DiffSync model of a standard group, whose members relationship points to the generic CoreNode."""

    _modelname = "CoreStandardGroup"
    _identifiers = ("name",)
    _attributes = ("members",)

    name: str
    members: list[str] = []  # noqa: RUF012  # a pydantic field, copied per instance


class _Source(DiffSyncMixin, Adapter):
    """An in-memory source that is read in full on every run (cursor tier NONE)."""

    TestWarmProbe = _SourceProbe
    CoreStandardGroup = _SourceGroup

    def __init__(self, serials: dict[str, str], groups: dict[str, list[str]]) -> None:
        super().__init__(name="source")
        self.serials = serials
        self.groups = groups

    def model_loader(self, model_name: str, model: Any) -> None:  # noqa: ANN401, ARG002
        if model_name == _KIND:
            for name, serial in self.serials.items():
                self.add(_SourceProbe(name=name, serial=serial))
        else:
            for name, members in self.groups.items():
                self.add(_SourceGroup(name=name, members=sorted(members)))


def _env_or_skip() -> tuple[str, str]:
    address = os.environ.get("INFRAHUB_ADDRESS")
    token = os.environ.get("INFRAHUB_API_TOKEN")
    if not address or not token:
        pytest.skip("INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN must be set")
    return address, token


def _await_schema_kind(address: str, token: str, kind: str, timeout: float = 90.0) -> None:
    """Block until the destination serves `kind`: a schema load returns before its kinds can be queried."""
    deadline = time.monotonic() + timeout
    while True:
        response = requests.get(f"{address}/api/schema?branch=main", headers={"X-INFRAHUB-KEY": token}, timeout=30)
        response.raise_for_status()
        if any(node["kind"] == kind for node in response.json().get("nodes", [])):
            return
        if time.monotonic() >= deadline:
            msg = f"The destination did not serve {kind!r} within {timeout:.0f}s of a successful schema load."
            raise AssertionError(msg)
        time.sleep(1.0)


def _with_prefix(client: InfrahubClientSync, kind: str, prefix: str) -> list[InfrahubNodeSync]:
    """Return the nodes of `kind` whose name starts with `prefix`."""
    nodes = client.all(kind=kind, populate_store=False)
    return [node for node in nodes if str(cast("Attribute", node.name).value).startswith(prefix)]


@pytest.fixture
def live_client() -> Iterator[tuple[InfrahubClientSync, str]]:
    """Load the probe schema and yield a client and a name prefix; delete the nodes of that prefix after."""
    from infrahub_sdk import Config, InfrahubClientSync

    address, token = _env_or_skip()
    response = requests.post(
        f"{address}/api/schema/load?branch=main",
        headers={"X-INFRAHUB-KEY": token, "Content-Type": "application/json"},
        json={"schemas": [_SCHEMA]},
        timeout=60,
    )
    response.raise_for_status()
    _await_schema_kind(address, token, _KIND)
    client = InfrahubClientSync(config=Config(address=address, api_token=token, pagination_size=500))
    prefix = uuid.uuid4().hex[:8]
    try:
        yield client, prefix
    finally:
        for kind in ("CoreStandardGroup", _KIND):
            for node in _with_prefix(client, kind, prefix):
                node.delete()


def _destination(client: InfrahubClientSync, prefix: str) -> InfrahubAdapter:
    adapter = InfrahubAdapter.__new__(InfrahubAdapter)
    Adapter.__init__(adapter)  # noqa: PLC2801  # pylint: disable=non-parent-init-called
    adapter.target = "destination"
    adapter.config = SyncConfig(
        name=f"warm-{prefix}",
        source=SyncAdapter(name="memory"),
        destination=SyncAdapter(name="infrahub"),
        schema_mapping=[
            SchemaMappingModel(
                name=_KIND,
                mapping="probes",
                identifiers=["name"],
                fields=[SchemaMappingField(name=n, mapping=n) for n in ("name", "serial")],
            ),
            SchemaMappingModel(
                name="CoreStandardGroup",
                mapping="groups",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="name"),
                    SchemaMappingField(name="members", mapping="members", reference=_KIND),
                ],
            ),
        ],
    )
    adapter.client = client
    adapter.schema = client.schema.all(branch="main")
    adapter.source_node = None
    adapter.owner_node = None
    adapter.continue_on_error = False
    adapter.TestWarmProbe = TestWarmProbe  # ty: ignore[missing-attribute]
    adapter.CoreStandardGroup = CoreStandardGroup  # ty: ignore[missing-attribute]
    return adapter


def _sync(
    cache_root: Path, run_id: str, source: _Source, destination: InfrahubAdapter, *, warm: bool
) -> InfrahubAdapter:
    """Run one sync the way `infrahub-sync sync` does, and mark it applied."""
    run_dir = cache_root / run_id
    run_dir.mkdir(parents=True)
    pot = Potenda(
        source=source,
        destination=destination,
        config=SimpleNamespace(diffsync_flags=[], incremental=None, name=cache_root.name),  # ty: ignore[invalid-argument-type]
        top_level=_TOP_LEVEL,
        show_progress=False,
        concurrent_load=False,
        run_dir=run_dir,
        run_id=run_id,
        cache_root=cache_root,
        schema_subhash=_SUBHASH,
    )
    pot.force_full_extract = not warm
    pot.sync_in_tiers()
    (run_dir / "schema-sub-hash.txt").write_text(_SUBHASH)
    RunFile(path=run_dir / "run.json", status="applied", mode="sync").save()
    return destination


def _state(client: InfrahubClientSync, prefix: str) -> tuple[dict[str, str | None], set[str]]:
    probes = _with_prefix(client, _KIND, prefix)
    serials = {cast("Attribute", p.name).value: cast("Attribute", p.serial).value for p in probes}
    names_by_id = {p.id: cast("Attribute", p.name).value for p in probes}
    group = client.get(kind="CoreStandardGroup", name__value=f"{prefix}-group", only=["members"], populate_store=False)
    members = {names_by_id[i] for i in cast("RelationshipManagerSync", group.members).peer_ids if i in names_by_id}
    return serials, members


def test_warm_syncs_leave_infrahub_as_the_source_describes_it(
    live_client: tuple[InfrahubClientSync, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, prefix = live_client
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(tmp_path))
    cache_root = tmp_path / f"warm-{prefix}"
    names = [f"{prefix}-{index:03d}" for index in range(20)]
    serials = {name: f"SN{index}" for index, name in enumerate(names)}
    group = f"{prefix}-group"
    source = _Source(serials=dict(serials), groups={group: names[:15]})

    _sync(cache_root, "run1", source, _destination(client, prefix), warm=False)
    assert _state(client, prefix) == (serials, set(names[:15]))

    # A warm sync: one serial changes, one member is replaced and one node is created in the group.
    added = f"{prefix}-new"
    serials = {**serials, names[1]: "SN-changed", added: "SN-new"}
    members = [*names[1:16], added]
    warm = _sync(
        cache_root,
        "run2",
        _Source(serials=dict(serials), groups={group: members}),
        _destination(client, prefix),
        warm=True,
    )
    assert _state(client, prefix) == (serials, set(members))
    assert getattr(warm.get(_KIND, added), "local_id", None)

    # A node edited in Infrahub is loaded once, and the warm sync writes the source's value back.
    edited = client.get(kind=_KIND, name__value=names[2], populate_store=False)
    cast("Attribute", edited.serial).value = "edited-in-infrahub"
    edited.save()
    _sync(
        cache_root,
        "run3",
        _Source(serials=dict(serials), groups={group: members}),
        _destination(client, prefix),
        warm=True,
    )
    assert _state(client, prefix) == (serials, set(members))
