# Client time and memory of a plan of 100,000 nodes, with and without SDK node objects and diffsync

Measured on 2026-12-12. For 100,000 nodes on one side, the sync worker spends about 10 s and
holds 828 MB to build Infrahub SDK node objects, and the comparison of both sides takes 3.4 s.
The same data read into plain records takes 0.5 s per side in Python and 0.2 s in Rust, and
compares in 0.2 s and 0.07 s. An Arrow table of the same records holds 18.5 MB.

These figures show the work of the sync worker only. No request reaches a server, so they do
not include the time Infrahub or a source system takes to answer.

## What was measured

- **Data**: 100,000 synthetic nodes of one kind, each with 8 text attributes and one
  relationship of cardinality one, in the shape of an Infrahub GraphQL response (200 pages of
  500 nodes, 55.4 MB of JSON). On the second side, 1 % of the nodes have a different
  `description`.
- **Machine**: a Linux cloud container with 4 CPUs. Python 3.13.18, infrahub-sdk 1.24.0,
  diffsync 2.2.3, pydantic 2.12.5, orjson 3.13.0, Rust 1.97.0 with `serde_json`.
- **Runs**: one run of `current_path.py`, `sdk_profile.py` and each mode of `memory.py`. The
  records path in Python and in Rust is the best of 3 runs. The runs were not repeated on a
  second machine.

## Results

### Time, for 100,000 nodes (`current_path.py`, `records_path.py`, `rust/`)

| Step | Current path | Python records | Rust records |
| --- | --- | --- | --- |
| Decode the JSON (`json.loads`, as `httpx` does) | 1.5 s | included below | included below |
| Build SDK node objects (`InfrahubNodeSync.from_graphql`) | 7.3 s | not done | not done |
| Fill the SDK store | 0.4 s | not done | not done |
| Read the values of each node into a dictionary | 0.2 s | not done | not done |
| Build diffsync models and add them to the adapter | 0.9 s (first side), 2.1 s (second side) | not done | not done |
| Decode and build records, one side | about 10 s (the sum of the rows above) | 0.46 to 0.53 s | 0.20 to 0.26 s |
| Comparison, 1 % changed | 3.4 s (`diff_from`) | 0.20 s | 0.07 to 0.09 s |

All three paths report the same 1,000 updates, no create and no delete.

### Where the SDK spends the time (`sdk_profile.py`, 20,000 nodes under `cProfile`)

- `Attribute.__init__` (`infrahub_sdk/node/attribute.py`): 160,000 calls, the largest own time.
- `InfrahubNodeSync.__setattr__` (`infrahub_sdk/node/node.py`): 500,000 calls, 25 per node.
- No call into a validation or parsing library appears among the 14 largest entries.
- Write side: building a node from data and rendering the input of its mutation takes about
  50 microseconds per node. No request is sent.

### Memory, for 100,000 nodes (`memory.py`, peak resident memory added)

| Form of the data | Memory |
| --- | --- |
| SDK node objects | 828 MB (8.48 KB per node) |
| diffsync models | 206 MB (2.11 KB per node) |
| Python dictionaries | 75 MB (0.76 KB per node) |
| Arrow table (`pyarrow`) | 18.5 MB of table data; the peak of 95 MB includes the Python lists the script builds first |

## How these figures compare with a plan against a local Infrahub

[`../../038-infrahub-incremental-read/timing/README.md`](../../038-infrahub-incremental-read/timing/README.md)
measured a plan of 11,120 nodes against a local Infrahub 1.12.5: the read took a median of
6.3 s. The steps above cost about 1 s for that number of nodes, with nodes that carry more
attributes than the nodes of that benchmark. So most of the read time is spent waiting for
Infrahub. This is an estimate from two separate measurements; no run measured both at once.

## What this does not cover

- The time and memory of a source adapter's own client library, such as `pynetbox`.
- The cost of filters, transforms and type validation on source records.
- Relationships of cardinality many, and nodes with more than 8 attributes.
- A plan of 1,000,000 nodes. No run of that size was made.
- A comparison in Rust that receives its records from Python. The Rust program reads the JSON
  itself.

## Repeating it

```bash
uv sync --extra dev --extra prefect --extra service
cd dev/specs/039-table-comparison-core/measurements
uv run --no-sync python current_path.py 100000
uv run --no-sync python sdk_profile.py
for mode in sdk diffsync dict arrow; do uv run --no-sync python memory.py $mode; done
uv run --no-sync python records_path.py   # also writes src.jsonl and dst.jsonl for the Rust program
(cd rust && cargo run --release)
```

`src.jsonl`, `dst.jsonl` and the Rust build folder are not committed.
