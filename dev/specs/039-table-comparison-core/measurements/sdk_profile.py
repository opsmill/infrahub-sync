# ruff: noqa: ANN001, ANN201, E741, INP001, S106, SLF001, T201
"""Where the SDK spends its time to build a node from a response, and to render one write."""

import cProfile
import io
import pstats
import time
from typing import Any

from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import NodeSchemaAPI

N = 20_000
ATTRS = ["name", "description", "serial", "role", "status", "asset_tag", "platform", "comment"]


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


edges = [edge(i) for i in range(N)]
schema = NodeSchemaAPI.model_validate(
    {
        "id": "x",
        "name": "Device",
        "namespace": "Testbench",
        "kind": "TestbenchDevice",
        "label": "Device",
        "hash": "x",
        "human_friendly_id": ["name__value"],
        "default_filter": "name__value",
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
pr = cProfile.Profile()
pr.enable()
nodes = [InfrahubNodeSync.from_graphql(client=client, branch="main", data=e, schema=schema) for e in edges]
pr.disable()
s = io.StringIO()
pstats.Stats(pr, stream=s).sort_stats("tottime").print_stats(14)
print("\n".join(l[:150] for l in s.getvalue().splitlines()[4:26]))

# Write side: build a node from data and render the mutation, no request sent.
data = [
    {"name": f"dev-{i}", **{a: f"{a}-{i}" for a in ATTRS[1:]}, "site": {"id": f"28a0f0e0-0000-0000-0000-{i % 20:012d}"}}
    for i in range(N)
]
t0 = time.perf_counter()
for d in data:
    n = InfrahubNodeSync(client=client, schema=schema, branch="main", data=d)
    n._generate_input_data(exclude_hfid=True)
t1 = time.perf_counter()
print(
    f"\nwrite side, build node + render mutation input: {(t1 - t0) / N * 1e6:.0f} microseconds per node, {N / (t1 - t0):,.0f} nodes/s"
)
# Query generation for one page
t0 = time.perf_counter()
for _ in range(200):
    n = InfrahubNodeSync(client=client, schema=schema, branch="main")
    q = n.generate_query_data(offset=0, limit=500)
t1 = time.perf_counter()
print(f"render one page query: {(t1 - t0) / 200 * 1e3:.2f} ms")
