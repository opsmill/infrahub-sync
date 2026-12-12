# ruff: noqa: ANN001, ANN201, FBT002, INP001, PLW2901, RUF005, RUF012, S106, T201
"""Client-side CPU cost of one sync, with no network: decode, SDK nodes, diffsync."""

import json
import sys
import time
from typing import Any

import orjson
import ujson
from diffsync import Adapter, DiffSyncModel
from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node import InfrahubNodeSync
from infrahub_sdk.schema import NodeSchemaAPI

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
ATTRS = ["name", "description", "serial", "role", "status", "asset_tag", "platform", "comment"]


def t(label, fn):
    s = time.perf_counter()
    r = fn()
    d = time.perf_counter() - s
    print(f"{label:55s} {d:8.2f} s  {N / d:12,.0f} nodes/s")
    return r


def edge(i, changed=False):
    node: dict[str, Any] = {
        "id": f"18a0f0e0-0000-0000-0000-{i:012d}",
        "hfid": [f"dev-{i}"],
        "display_label": f"dev-{i}",
        "__typename": "TestbenchDevice",
    }
    for a in ATTRS:
        v = f"{a}-{i}" + ("-x" if changed and a == "description" else "")
        node[a] = {"value": v if a != "name" else f"dev-{i}"}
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
pages = [
    orjson.dumps({"data": {"TestbenchDevice": {"count": N, "edges": edges[o : o + 500]}}}) for o in range(0, N, 500)
]
print(f"{N} nodes, {sum(map(len, pages)) / 1e6:.1f} MB of JSON in {len(pages)} pages")

t("decode JSON, stdlib json (what httpx uses)", lambda: [json.loads(p) for p in pages])
t("decode JSON, ujson", lambda: [ujson.loads(p) for p in pages])
t("decode JSON, orjson", lambda: [orjson.loads(p) for p in pages])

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
nodes = t(
    "SDK: InfrahubNodeSync.from_graphql",
    lambda: [InfrahubNodeSync.from_graphql(client=client, branch="main", data=e, schema=schema) for e in edges],
)


def store():
    for n in nodes:
        client.store.set(node=n)


t("SDK: store.set", store)


def to_dict(n):
    d = {"local_id": n.id}
    for a in ATTRS:
        d[a] = getattr(n, a).value
    d["site"] = n.site.id
    return d


dicts = t("node -> dict (attribute reads)", lambda: [to_dict(n) for n in nodes])


class Device(DiffSyncModel):
    _modelname = "TestbenchDevice"
    _identifiers = ("name",)
    _attributes = tuple(a for a in ATTRS if a != "name") + ("site",)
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


class A(Adapter):
    TestbenchDevice = Device
    top_level = ["TestbenchDevice"]


def load(changed_every=0):
    a = A()
    for i, d in enumerate(dicts):
        if changed_every and i % changed_every == 0:
            d = {**d, "description": d["description"] + "-x"}
        a.add(Device(**d))
    return a


src = t("diffsync: build models + add (source side)", lambda: load(100))
dst = t("diffsync: build models + add (destination side)", load)
diff = t("diffsync: diff_from (1 % changed)", lambda: dst.diff_from(src))
print("changes:", diff.summary())


def plain_diff():
    a = {d["name"]: d for d in dicts}
    b = {d["name"]: ({**d, "description": d["description"] + "-x"} if i % 100 == 0 else d) for i, d in enumerate(dicts)}
    return [k for k in b if a.get(k) != b[k]]


r = t("plain dict comparison in Python (same data)", plain_diff)
print("changed:", len(r))
