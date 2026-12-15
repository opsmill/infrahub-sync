# Where the apply of a v3 first sync spends its time

Measured on 2026-12-14 for an abandoned prototype of a Rust comparison core (not merged), on the
v3 engine before that prototype (commit `5519fff`), with NetBox tier M and the scenario `cold`: a first sync into an empty Infrahub 1.11.9, which applies 10,213 creates.
The apply took 268.7 s with the profiler and 266.1 s without it, about 26 ms per operation.

The apply waits for Infrahub. 97.6 % of its wall time is the request of each GraphQL mutation:
the worker sends one mutation, waits for the answer, then sends the next one. The worker is
active for 16.1 s of the 269.1 s. Peer resolution, the saving of the apply's progress and the
ownership check before each operation take 0.9 % of the wall time together.

## Split of the apply

The apply runs on one thread and dispatches one operation at a time. The figures are the samples
of py-spy whose stack holds `apply_plan` (`infrahub_sync/potenda/__init__.py`), at 50 samples a
second. Wall time counts every sample; active time counts only the samples in which the thread
was not waiting.

| Part of the apply | Wall time | Share of wall time | Active time | Share of active time |
| --- | --- | --- | --- | --- |
| (a) GraphQL mutations, the request: sending it and waiting for the answer (`node.save` down to `httpx` and `httpcore`) | 262.6 s | 97.6 % | 12.5 s | 77.7 % |
| (a) GraphQL mutations, the SDK's work around the request (building the node, rendering the input) | 0.9 s | 0.3 % | 0.5 s | 2.9 % |
| (b) Peer resolution (`PeerResolver.prime` and `resolve`, with the reads they send) | 0.1 s | 0.0 % | 0.1 s | 0.7 % |
| (c) Progress saving (`ApplyProgressObserver`: `committed`, `should_stop` and the saves) | 0.2 s | 0.1 % | less than 0.1 s | 0.2 % |
| (d) Ownership check before each operation (`ownership.before_operation`) | 2.3 s | 0.8 % | 1.1 s | 6.7 % |
| (e) `apply_planned_operation` outside `save` (the planned node, its payload) | 1.6 s | 0.6 % | 1.0 s | 6.0 % |
| (e) `check_plan` | 1.4 s | 0.5 % | 0.9 s | 5.7 % |
| Total | 269.1 s | 100 % | 16.1 s | 100 % |

- No other part takes more than 5 % of the wall time. In the active time, the largest leaf
  frames outside the request are `iter_row_batches` of `infrahub_sync/cache/parquet_io.py`
  (0.4 s, inside `check_plan`) and `uuid4` (0.2 s).
- The 12.5 s of active time in the request is the worker's own work in `httpx` and `httpcore`;
  the remaining 250 s are time the thread spent waiting for the answer.

## Requests to Infrahub and writes to the product store

| Counted during the apply | Profiled run | Run without the profiler |
| --- | --- | --- |
| `POST /graphql/main` | 10,214 | 10,214 |
| of which GraphQL mutations | 10,213 | 10,213 |
| of which GraphQL queries | 1 | 1 |
| `GET /api/schema` | 2 | 2 |
| Transactions committed in the product store's database | 13,700 | 13,706 |
| Transactions rolled back | 2,034 | 2,036 |
| Rows inserted, updated and deleted in the product store | 32, 410, 0 | 33, 409, 0 |

- **One mutation for each operation.** Peer resolution sent one read at most: one query was sent
  in the whole apply window.
- **The ownership check** reads `pg_locks` once before each operation
  (`ApplyGuard.require_ownership`, `infrahub_sync/service/apply_guard.py`). This accounts for
  about 10,213 of the committed transactions; it writes no row.
- **Row writes are few.** The table with the most updates is `prefect_executions` (325 updates).
  The progress observer saves every 500 commits or every 30 seconds, about 21 saves for this
  apply; the other updates of that table are not attributed.

## CPU of the containers during the apply

`docker stats`, sampled every 2 seconds, 65 samples within the apply. 100 % is one CPU; the
Docker virtual machine has 9 CPUs. Run without the profiler:

| Container | Median | Highest |
| --- | --- | --- |
| Infrahub server (`infrahub-server`) | 63.3 % | 77.9 % |
| Infrahub database (`database`) | 39.8 % | 139.0 % |
| Infrahub task manager | 13.5 % | 30.5 % |
| Sync worker | 5.4 % | 33.2 % |
| Sync API | 4.6 % | 19.5 % |
| Product store Postgres | 4.6 % | 9.2 % |

- No container uses a whole CPU for long. The apply is limited by the time of each request,
  sent one after the other, not by the CPU of the worker: the worker spends about 1.6 ms of
  active time on each operation, and Infrahub answers in about 24 ms.
- The Infrahub server is the busiest container: at a median of 63 %, it spends about 16 ms of
  CPU on each mutation, and its database about 10 ms. These figures come from the medians of the
  samples and the apply's duration; they are not measured per request.

## Method

- Commit `5519fff` in a scratch worktree, with the tier M dump. The benchmark runner
  (`uv run invoke bench.run`'s `run_cell`, line `v3`, scenario `cold`, one repetition) ran
  through a scratch wrapper. The wrapper installs the NetBox adapter 1.0.1 after the Sync stack
  starts, because the runner has no install step, and adds the measurements below. Both runs
  passed the runner's checks, with the operations digest of the earlier tier M runs and 0
  problems, 0 left-out records and 0 kept records.
- The measurements start when the measured sync is submitted and stop before the runner removes
  the stacks. The apply window runs from the plan-review checkpoint to the end of the run, the
  boundaries with which the runner computes `apply_seconds`.
- **Profile**: two py-spy 0.4.1 recordings at 50 samples a second, one of active samples and one
  with `--idle`, from sidecar containers that share the worker's process namespace, following
  the worker's subprocesses. The profiler added about 1 % to the apply (268.7 s against
  266.1 s).
- **Requests**: `tcpdump` in a sidecar container in the worker's network namespace, on the
  traffic to port 8000, the Infrahub server. A filter in the sidecar printed only each packet's
  time, the request line and whether the GraphQL body starts with `mutation` or `query`; no
  header or body was kept. Both runs gave the same counts.
- **Product store**: the counters of `pg_stat_database` and `pg_stat_user_tables` of the
  database `infrahub_sync`, read every 2 seconds, taken at the samples nearest to the apply's
  start and end.
- **CPU**: `docker stats --no-stream`, every 2 seconds.
- Machine: macOS on Apple Silicon, Docker for macOS with 9 CPUs and 21.5 GiB for its virtual
  machine.

## What is not known

- How the 24 ms that Infrahub takes for each mutation divide between the server, the database
  and the task manager. The CPU figures say that none of them is saturated, not which one each
  request waits for.
- Whether grouped writes reduce that time: no grouped write was measured.
- The split of a first sync whose peers are not created in the same apply, and of an apply of
  updates: only a `cold` apply of creates was measured. Peer resolution sent one read at most here.
- Which component makes the 2,034 rolled-back transactions and most of the 325 updates of
  `prefect_executions`: the counters do not name the client.
- Whether the split differs on Linux or with another Infrahub version: one machine and Infrahub
  1.11.9 only, one profiled run and one run without the profiler.
