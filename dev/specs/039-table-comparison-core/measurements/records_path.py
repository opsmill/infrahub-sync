# ruff: noqa: ANN001, ANN201, FBT002, INP001, RUF005, T201, UP031
"""The same 100,000 nodes without SDK node objects and without diffsync: orjson -> dict -> dict comparison."""

import time
from pathlib import Path
from typing import Any

import orjson

HERE = Path(__file__).parent
N = 100_000
ATTRS = ["name", "description", "serial", "role", "status", "asset_tag", "platform", "comment"]


def edge(i, changed=False):
    node: dict[str, Any] = {
        "id": f"18a0f0e0-0000-0000-0000-{i:012d}",
        "hfid": [f"dev-{i}"],
        "display_label": f"dev-{i}",
        "__typename": "TestbenchDevice",
    }
    for a in ATTRS:
        node[a] = {
            "value": (f"{a}-{i}" + ("-x" if changed and a == "description" else "")) if a != "name" else f"dev-{i}"
        }
    node["site"] = {
        "node": {
            "id": f"28a0f0e0-0000-0000-0000-{i % 20:012d}",
            "hfid": [f"site-{i % 20}"],
            "display_label": f"site-{i % 20}",
            "__typename": "TestbenchSite",
        }
    }
    return {"node": node}


def pages(changed_every):
    e = [edge(i, bool(changed_every) and i % changed_every == 0) for i in range(N)]
    return [
        orjson.dumps({"data": {"TestbenchDevice": {"count": N, "edges": e[o : o + 500]}}}) for o in range(0, N, 500)
    ]


src_pages, dst_pages = pages(100), pages(0)
(HERE / "src.jsonl").write_bytes(b"\n".join(src_pages))  # read by rust/src/main.rs
(HERE / "dst.jsonl").write_bytes(b"\n".join(dst_pages))


def load(ps):
    out = {}
    for p in ps:
        for e in orjson.loads(p)["data"]["TestbenchDevice"]["edges"]:
            n = e["node"]
            d = {a: n[a]["value"] for a in ATTRS}
            d["site"] = n["site"]["node"]["hfid"][0]
            d["local_id"] = n["id"]
            out[d["name"]] = d
    return out


best = []
for _ in range(3):
    s = time.perf_counter()
    a = load(src_pages)
    t1 = time.perf_counter()
    b = load(dst_pages)
    t2 = time.perf_counter()
    upd = [k for k, v in a.items() if (o := b.get(k)) is not None and any(v[x] != o[x] for x in ATTRS + ["site"])]
    cre = [k for k in a if k not in b]
    dele = [k for k in b if k not in a]
    t3 = time.perf_counter()
    best.append((t1 - s, t2 - t1, t3 - t2))
print(
    "python fast path: decode+convert one side %.2f s, other side %.2f s, compare %.3f s; updates %d"
    % (*min(best), len(upd))
)
