# ruff: noqa: INP001, PLR0914, PLR0915, PLR2004, PT018, S101, S404, S603, S607, T201
"""Time one plan and the apply of its group update against the local development Infrahub.

Usage: bench.py ADDRESS LABEL EXPECTED_CODE_DIR OUT_JSONL
Run once per measurement, in a fresh process, with PYTHONPATH set to the code to measure.
The token comes from INFRAHUB_API_TOKEN. Exits when `infrahub_sync` is not loaded from
EXPECTED_CODE_DIR or when the destination does not read metadata.

The source proposes the group's members with 100 swapped (the 100 swapped-out members of the
previous run come back) and new descriptions for 10 devices. The plan reads the destination
(sites, devices, the group), compares, and saves the plan. The group update of the saved plan is
then applied by a new destination adapter, as an apply does, and the group's members are checked.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, ClassVar

import httpx

if len(sys.argv) != 5:
    sys.exit("usage: bench.py ADDRESS LABEL EXPECTED_CODE_DIR OUT_JSONL")
ADDRESS, LABEL, EXPECTED_DIR, OUT = sys.argv[1:]
# The adapter prefers INFRAHUB_ADDRESS and INFRAHUB_URL over its `url` setting: drop them, so the
# address given here is the only destination this script reads and writes.
for _name in ("INFRAHUB_ADDRESS", "INFRAHUB_URL"):
    os.environ.pop(_name, None)

import infrahub_sync  # noqa: E402

if not str(Path(infrahub_sync.__file__).resolve()).startswith(str(Path(EXPECTED_DIR).resolve())):
    sys.exit(f"infrahub_sync loaded from {infrahub_sync.__file__}, expected under {EXPECTED_DIR}")

from diffsync import Adapter  # noqa: E402
from infrahub_sdk.node import RelationshipManagerSync  # noqa: E402

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance  # noqa: E402
from infrahub_sync.adapters.infrahub import InfrahubAdapter, InfrahubModel  # noqa: E402
from infrahub_sync.plan.reader import load_plan_artifact  # noqa: E402
from infrahub_sync.potenda import Potenda  # noqa: E402

SITE_KIND, DEVICE_KIND, GROUP_KIND, GROUP_NAME = "TestBenchSite", "TestBenchDevice", "CoreStandardGroup", "bench-group"
SITES, DEVICES, MEMBERS, SWAP, DESCRIPTIONS = 20, 11_100, 11_000, 100, 10
ORDER = [SITE_KIND, DEVICE_KIND, GROUP_KIND]


def device_name(index: int) -> str:
    return f"bench-device-{index:05d}"


def site_name(index: int) -> str:
    return f"bench-site-{index:02d}"


# --- HTTP counters --------------------------------------------------------------------------
COUNTS = {"requests": 0, "sent": 0, "received": 0}
_send = httpx.Client.send


def _counting_send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:  # noqa: ANN401
    response = _send(self, request, **kwargs)
    COUNTS["requests"] += 1
    COUNTS["sent"] += len(request.content or b"")
    COUNTS["received"] += len(response.content)
    return response


httpx.Client.send = _counting_send  # ty: ignore[invalid-assignment]


def snapshot_counts() -> dict[str, int]:
    return dict(COUNTS)


def delta(before: dict[str, int]) -> dict[str, int]:
    return {key: COUNTS[key] - before[key] for key in COUNTS}


# --- Server memory ---------------------------------------------------------------------------
class MemoryPeak(threading.Thread):
    """Sample `docker stats` of the Infrahub server and database every second; keep the peak in MiB."""

    CONTAINERS = ("infrahub-sync-dev-infrahub-server-1", "infrahub-sync-dev-database-1")

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak: dict[str, float] = dict.fromkeys(self.CONTAINERS, 0.0)
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.is_set():
            out = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", *self.CONTAINERS],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            for line in out.splitlines():
                name, usage = line.split(" ", 1)
                value = usage.split("/")[0].strip()
                number = float(value.rstrip("GiBMKk"))
                mib = number * 1024 if value.endswith("GiB") else number / 1024 if value.endswith("KiB") else number
                self.peak[name] = max(self.peak.get(name, 0.0), mib)
            self.stop_event.wait(1.0)

    def take(self) -> dict[str, float]:
        result = {name.removeprefix("infrahub-sync-dev-").removesuffix("-1"): round(v) for name, v in self.peak.items()}
        self.peak = dict.fromkeys(self.CONTAINERS, 0.0)
        return result


# --- Models, adapters, configuration -------------------------------------------------------
class BenchSite(InfrahubModel):
    _modelname = SITE_KIND
    _identifiers = ("name",)
    _attributes = ()
    name: str


class BenchDevice(InfrahubModel):
    _modelname = DEVICE_KIND
    _identifiers = ("name",)
    _attributes = ("description", "site")
    name: str
    description: str | None = None
    site: str | None = None


class BenchGroup(InfrahubModel):
    _modelname = GROUP_KIND
    _identifiers = ("name",)
    _attributes = ("members",)
    name: str
    members: list[str] = []  # noqa: RUF012


MODELS = {SITE_KIND: BenchSite, DEVICE_KIND: BenchDevice, GROUP_KIND: BenchGroup}


class Destination(InfrahubAdapter):
    TestBenchSite = BenchSite
    TestBenchDevice = BenchDevice
    CoreStandardGroup = BenchGroup
    top_level: ClassVar[list[str]] = ORDER


class Source(Adapter):
    TestBenchSite = BenchSite
    TestBenchDevice = BenchDevice
    CoreStandardGroup = BenchGroup
    top_level: ClassVar[list[str]] = ORDER

    def __init__(self, members: list[str], token: str, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(**kwargs)
        self.members = members
        self.token = token

    def load(self) -> None:
        for index in range(SITES):
            self.add(BenchSite(name=site_name(index)))
        for index in range(DEVICES):
            description = f"changed {self.token}" if index < DESCRIPTIONS else "seeded"
            self.add(BenchDevice(name=device_name(index), description=description, site=site_name(index % SITES)))
        self.add(BenchGroup(name=GROUP_NAME, members=self.members))


def config() -> SyncInstance:
    def model(kind: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=kind, identifiers=["name"], fields=fields)

    def field(name: str, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=name, reference=reference)

    return SyncInstance(
        name="bench",
        directory="/nonexistent/bench",
        source=SyncAdapter(name="memory", adapter="x:x"),
        destination=SyncAdapter(name="infrahub", settings={"url": ADDRESS}),
        order=ORDER,
        schema_mapping=[
            model(SITE_KIND, [field("name")]),
            model(DEVICE_KIND, [field("name"), field("description"), field("site", SITE_KIND)]),
            model(GROUP_KIND, [field("name"), field("members", DEVICE_KIND)]),
        ],
    )


def destination(cfg: SyncInstance) -> Destination:
    return Destination(target="destination", adapter=cfg.destination, config=cfg)


def current_members(adapter: InfrahubAdapter) -> set[str]:
    group = adapter.client.get(kind=GROUP_KIND, name__value=GROUP_NAME, populate_store=False, include=["members"])
    members = group.members
    if not isinstance(members, RelationshipManagerSync):
        sys.exit(f"{GROUP_KIND}.members is not a relationship of cardinality many")
    ids = [str(peer.id) for peer in members.peers]
    names: set[str] = set()
    for start in range(0, len(ids), 1000):
        query = (
            f"query {{ {DEVICE_KIND}(ids: {json.dumps(ids[start : start + 1000])}, limit: 1000) "
            "{ edges { node { name { value } } } } }"
        )
        names.update(
            edge["node"]["name"]["value"] for edge in adapter.client.execute_graphql(query=query)[DEVICE_KIND]["edges"]
        )
    return names


def main() -> None:
    cfg = config()
    memory = MemoryPeak()
    memory.start()
    result: dict[str, Any] = {
        "label": LABEL,
        "code": str(Path(infrahub_sync.__file__).parent),
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    probe = destination(cfg)
    before_members = current_members(probe)
    x_out = {device_name(index) for index in range(SWAP)}
    y_in = {device_name(index) for index in range(MEMBERS, MEMBERS + SWAP)}
    target = (before_members - x_out) | y_in if x_out <= before_members else (before_members - y_in) | x_out
    assert len(before_members) == MEMBERS and len(target) == MEMBERS, (len(before_members), len(target))
    memory.take()

    run_root = Path(f"/private/tmp/claude-503/s/316354233035/scratchpad/bench/runs/{LABEL}-{uuid.uuid4().hex[:6]}")
    run_dir = run_root / "run"
    run_dir.mkdir(parents=True)
    dest = destination(cfg)
    potenda = Potenda(
        source=Source(sorted(target), uuid.uuid4().hex[:6]),
        destination=dest,
        config=cfg,
        top_level=list(ORDER),
        run_dir=run_dir,
        run_id=run_dir.parent.name,
        cache_root=run_root / "cache",
        concurrent_load=False,
    )
    potenda.force_full_extract = True
    result["pagination_size"] = dest.client.pagination_size
    result["max_concurrent"] = dest.client.max_concurrent_execution
    result["timeout_s"] = dest.client.default_timeout
    if dest.client.address.rstrip("/") != ADDRESS.rstrip("/"):
        sys.exit(f"the destination is {dest.client.address}, expected {ADDRESS}")

    counts = snapshot_counts()
    started = time.perf_counter()
    potenda.load_both_sides()
    result["read_s"] = round(time.perf_counter() - started, 1)
    result["read_http"] = delta(counts)
    result["read_memory_mib"] = memory.take()
    result["metadata_read"] = getattr(dest, "metadata_read", None)
    if result["metadata_read"] is not True:
        sys.exit(f"metadata_read is {result['metadata_read']!r}, expected True")

    counts = snapshot_counts()
    started = time.perf_counter()
    potenda.write_plan(potenda.diff())
    result["compare_and_save_s"] = round(time.perf_counter() - started, 1)
    result["compare_and_save_http"] = delta(counts)
    result["compare_and_save_memory_mib"] = memory.take()

    plan = load_plan_artifact(run_dir)
    actions: dict[str, int] = {}
    for operation in plan.operations:
        key = f"{operation.action}:{operation.kind}"
        actions[key] = actions.get(key, 0) + 1
    result["operations"] = actions
    group_ops = [op for op in plan.operations if op.kind == GROUP_KIND and op.action == "update"]
    assert len(group_ops) == 1, actions

    apply_adapter = destination(cfg)
    apply_adapter.resolve_lineage()
    memory.take()
    counts = snapshot_counts()
    started = time.perf_counter()
    apply_adapter.apply_planned_operation(operation=group_ops[0], peers=apply_adapter.new_peer_resolver())
    result["apply_group_s"] = round(time.perf_counter() - started, 1)
    result["apply_group_http"] = delta(counts)
    result["apply_memory_mib"] = memory.take()

    after = current_members(probe)
    result["members_correct"] = after == target
    memory.stop_event.set()
    shutil.rmtree(run_root, ignore_errors=True)
    with Path(OUT).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(result) + "\n")
    print(json.dumps(result, indent=1))
    if not result["members_correct"]:
        sys.exit("the group's members are not the planned members")


main()
