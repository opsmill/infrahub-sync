# Where the apply of a v3 `changed` sync spends its time, before grouped writes

Measured on 2026-12-15 at commit `d014c3420`, the base commit of spec 040, with NetBox tier M and the scenario
`changed`: a sync into Infrahub 1.11.9 that already holds the cold sync of tier M, after the tier's change file
was applied to NetBox. The apply wrote 92 operations: 21 creates and 71 updates. It also recorded 11 deletes,
which a V3 apply does not execute.

The apply took 13.1 s with the profiler, against a median of 12.9 s without it in
[baseline-d014c3420.json](baseline-d014c3420.json). That is 143 ms for each write, the "about 140 ms per write"
of research R12.

The worker waits for Infrahub during almost all of the apply: 0.4 s of the 13.0 s of profiled wall time is
active. The wait has two parts of almost equal size:

- 6.6 s, 51 %: the mutation of each operation. At this commit each create and each update is one upsert
  (`node.save(allow_upsert=True)`, which the SDK sends through its `create` method), sent alone, 92 requests, about 71 ms each.
- 6.2 s, 48 %: peer resolution. `PeerResolver.resolve` sends one query for each peer that the apply has not
  written itself (`_query`, SDK `filters`): at most 136 of the 137 queries of the apply window, about 45 ms each. In a `changed` apply almost every
  peer is a node of the cold sync, so the memo of the resolver does not hold it, and `prime` does not run,
  because it runs only when an operation has at least `_LARGE_RELATIONSHIP_PEERS` peers that are not resolved.

So the 143 ms for each write are, on average, about 71 ms for the write itself and 67 ms for 1.5 peer reads
sent before it, one after the other, on the thread that writes. The 137 queries are those of the apply window; one of them is the read of `check_plan` (`validate_planned_payload_fields`), so at most 136 are peer reads.

## Split of the apply

The figures are the samples of py-spy whose stack holds `apply_plan` (`infrahub_sync/potenda/__init__.py`), at
50 samples a second. Wall time counts every sample; active time counts only the samples in which the thread
was not waiting.

| Part of the apply | Wall time | Share of wall time | Active time |
| --- | --- | --- | --- |
| (a) The upsert of each operation: the request and the wait for the answer (`apply_planned_operation`, `save`, `create`, `execute_graphql`) | 6.6 s | 50.6 % | 0.1 s |
| (b) Peer resolution: one query for each peer not resolved yet (`resolve`, `_query`, `filters`, `execute_graphql`) | 6.2 s | 47.5 % | 0.1 s |
| (c) Progress saving (`_report_progress`, `kind_finished` and the saves) | less than 0.1 s | 0.2 % | less than 0.1 s |
| (d) Ownership check before each operation (`before_operation`) | less than 0.1 s | 0.3 % | less than 0.1 s |
| (e) `check_plan` (payload checks with one schema read, source snapshot digest) | 0.2 s | 1.4 % | 0.1 s |
| Total | 13.0 s | 100 % | 0.4 s |

- In parts (a) and (b), almost every sample is inside `httpx` and `httpcore`, waiting for the answer of
  Infrahub.
- The current-node reads of ADR 0074 updates (research R8, known limit) do not appear: no sample shows a read
  outside `resolve` and `check_plan`. This profile therefore does not measure them.

## Requests to Infrahub during the apply

From the request capture, between the plan-review checkpoint and the end of the run:

| Request | Count |
| --- | --- |
| `POST /graphql/main`, GraphQL mutation | 92 |
| `POST /graphql/main`, GraphQL query | 137 |
| `GET /api/schema` | 2 |

One mutation for each operation, and 1.5 queries for each operation on average. The profile shows no query
sent from the apply outside `resolve` and the one read of `check_plan`.

## CPU of the containers during the apply

`docker stats` gave only 3 samples within the 13 s of the apply, so the figures are indicative only. The median
of the Infrahub database was 59 % of one CPU, of the Infrahub server 26 %, and of the Sync worker 3 %. No
container used a whole CPU.

## Grouped writes shorten the mutations, not the peer reads

- Grouping the mutations can shorten part (a). It does not shorten part (b) as long as each peer read is sent
  alone before its operation is prepared: in the grouped loop, peer resolution runs on the dispatching thread
  (research R8).
- In a `changed` apply of tier M, about 6 s of peer reads therefore remain, sent one after the other, unless the
  peers are read in fewer queries. Groups in flight can overlap these reads, but the reads do not become
  shorter. Whether `prime` or another batch read should cover a `changed` apply is not decided by spec 040.

## Method

- A scratch worktree at `d014c3420` whose only change is the install step of
  [baseline-d014c3420-install-step.diff](baseline-d014c3420-install-step.diff), with the tier M dump. The
  runner (`run_cell`, line `v3`, scenario `changed`, one repetition) ran through a scratch wrapper that adds
  the measurements and starts them with the measured `changed` sync, not with the `cold` sync before it. The
  run passed the runner's checks: status `ok`, the operations digest
  `99a537e26e2a1b8a51b9b67d206769f5b28ff90377e3529297cd891cede07635`, 0 problems, 0 left-out records, 0 kept
  records. Run `20261215T0208-dbcaa305`.
- The apply window runs from the plan-review checkpoint (02:09:13.114 UTC) to the end of the run
  (02:09:26.258 UTC), the boundaries with which the runner computes `apply_seconds`.
- **Profile**: two py-spy 0.4.1 recordings at 50 samples a second, one of active samples and one with
  `--idle`, from sidecar containers that share the worker's process namespace, following its subprocesses, as
  in [v3-apply-profile.md](v3-apply-profile.md). py-spy reported 206 and 198 sampling errors for the whole
  recording; the samples under `apply_plan` add up to 13.0 s of the 13.1 s window.
- **Requests**: `tcpdump` in a sidecar container in the worker's network namespace, on the traffic to port
  8000. The filter kept only the time, the request line and whether the GraphQL body starts with `mutation` or
  `query`.
- **CPU**: `docker stats --no-stream`, every 2 seconds.
- Machine: macOS on Apple Silicon, Docker for macOS, Infrahub 1.11.9.

## What is not known

- Why an upsert of this apply takes about 71 ms, against about 24 ms for a create of the `cold` apply
  ([v3-apply-profile.md](v3-apply-profile.md)). The profile shows only that the worker waits for the answer.
- Which peer kinds the 137 queries read: the capture does not keep the bodies.
- The split on another machine, with another Infrahub version, or with a change file that holds large
  relationship updates: one profiled run only.
- Whether a query of the window was sent outside the apply, for example by the progress saving: the capture
  does not name the caller.
