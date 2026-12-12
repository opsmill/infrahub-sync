# ruff: noqa: ANN001, ANN201, INP001, RUF005, S106, T201
"""Memory held by 100,000 nodes as SDK node objects, as plain dicts, and as an Arrow table."""

import gc
import resource
import sys
from typing import Any

mode = sys.argv[1]
N = 100_000
ATTRS = ["name", "description", "serial", "role", "status", "asset_tag", "platform", "comment"]


def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def edge(i):
    node: dict[str, Any] = {
        "id": f"18a0f0e0-0000-0000-0000-{i:012d}",
        "hfid": [f"dev-{i}"],
        "display_label": f"dev-{i}",
        "__typename": "TestbenchDevice",
    }
    for a in ATTRS:
        node[a] = {"value": f"{a}-{i}"}
    node["site"] = {
        "node": {
            "id": f"28a0f0e0-0000-0000-0000-{i % 20:012d}",
            "hfid": [f"site-{i % 20}"],
            "display_label": f"site-{i % 20}",
            "__typename": "TestbenchSite",
        }
    }
    return {"node": node}


def flat(i):
    d = {a: f"{a}-{i}" for a in ATTRS}
    d["site"] = f"site-{i % 20}"
    d["local_id"] = f"18a0f0e0-0000-0000-0000-{i:012d}"
    return d


if mode == "sdk":
    from infrahub_sdk import Config, InfrahubClientSync
    from infrahub_sdk.node import InfrahubNodeSync
    from infrahub_sdk.schema import NodeSchemaAPI

    schema = NodeSchemaAPI.model_validate(
        {
            "id": "x",
            "name": "Device",
            "namespace": "Testbench",
            "kind": "TestbenchDevice",
            "label": "Device",
            "hash": "x",
            "attributes": [{"name": a, "kind": "Text", "label": a, "id": a} for a in ATTRS],
            "relationships": [
                {
                    "name": "site",
                    "peer": "TestbenchSite",
                    "kind": "Attribute",
                    "cardinality": "one",
                    "label": "site",
                    "id": "site",
                    "identifier": "device__site",
                }
            ],
        }
    )
    client = InfrahubClientSync(config=Config(address="http://127.0.0.1:1", api_token="x"))
    base = rss()
    keep = [InfrahubNodeSync.from_graphql(client=client, branch="main", data=edge(i), schema=schema) for i in range(N)]
elif mode == "diffsync":
    from diffsync import DiffSyncModel

    class Device(DiffSyncModel):
        _modelname = "TestbenchDevice"
        _identifiers = ("name",)
        _attributes = tuple(ATTRS[1:]) + ("site",)
        name: str
        description: str | None = None
        serial: str | None = None
        role: str | None = None
        status: str | None = None
        asset_tag: str | None = None
        platform: str | None = None
        comment: str | None = None
        site: str | None = None
        local_id: str | None = None

    base = rss()
    keep = [Device(**flat(i)) for i in range(N)]
elif mode == "dict":
    base = rss()
    keep = [flat(i) for i in range(N)]
else:
    import pyarrow as pa

    base = rss()
    cols = {k: [] for k in ATTRS + ["site", "local_id"]}
    for i in range(N):
        for k, v in flat(i).items():
            cols[k].append(v)
    keep = pa.table(cols)
    del cols
    gc.collect()
    print(f"arrow table bytes: {keep.nbytes / 1e6:.1f} MB")
print(f"{mode:9s} peak memory added: {rss() - base:7.0f} MB for {N} nodes, {(rss() - base) * 1024 / N:.2f} KB per node")
