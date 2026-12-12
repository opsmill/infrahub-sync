# ruff: noqa: ANN001, ANN201, INP001, T201
"""Compare two Arrow tables of 100,000 records in the prototype Rust extension, called from Python."""

import resource
import sys
import time
from typing import Any

import pyarrow as pa
import table_compare_proto  # ty: ignore[unresolved-import]  # the prototype extension built from this folder

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
ATTRS = ["description", "serial", "role", "status", "asset_tag", "platform", "comment", "site"]
SCHEMA = pa.schema(
    [("name", pa.string()), ("local_id", pa.string())]
    + [(a, pa.string()) for a in ATTRS]
    + [("tags", pa.list_(pa.string()))]
)


def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def records(changed_every):
    for i in range(N):
        d: dict[str, Any] = {a: f"{a}-{i}" for a in ATTRS}
        d["name"] = f"dev-{i}"
        d["local_id"] = f"18a0f0e0-0000-0000-0000-{i:012d}"
        d["site"] = f"site-{i % 20}"
        d["tags"] = [f"tag-{i % 7}", f"tag-{i % 11}"]
        if changed_every and i % changed_every == 0:
            d["description"] += "-x"
        yield d


def table(changed_every, batch=10_000):
    """Fill a table from dictionaries in batches, as a base class would from `record_to_data`."""
    batches, rows = [], []
    for d in records(changed_every):
        rows.append(d)
        if len(rows) == batch:
            batches.append(pa.RecordBatch.from_pylist(rows, schema=SCHEMA))
            rows = []
    if rows:
        batches.append(pa.RecordBatch.from_pylist(rows, schema=SCHEMA))
    return pa.Table.from_batches(batches, schema=SCHEMA)


base = rss()
t0 = time.perf_counter()
source = table(100)
t1 = time.perf_counter()
destination = table(0)
t2 = time.perf_counter()
print(f"{N} records per side")
print(f"fill a table from dictionaries, in batches of 10,000: {t1 - t0:.2f} s and {t2 - t1:.2f} s")
print(f"table data: {source.nbytes / 1e6:.1f} MB per side; peak memory added so far: {rss() - base:.0f} MB")
best = []
for _ in range(5):
    s = time.perf_counter()
    creates, updates, destination_only = table_compare_proto.compare(source, destination, "name", [*ATTRS, "tags"])
    best.append(time.perf_counter() - s)
print(f"comparison in Rust, called from Python: best {min(best):.3f} s, median {sorted(best)[2]:.3f} s")
print(
    f"creates {len(creates)}, updates {len(updates)}, destination only {len(destination_only)}; first update {updates[0]}"
)
print(f"peak memory added at the end: {rss() - base:.0f} MB")
