# Where the apply of a v3 `changed` sync spends its time, with grouped writes at 20 and 5

Measured on 2026-12-15 at commit `bb32e7eb9` of the branch `040-v3-grouped-writes`, with NetBox tier M and the
scenario `changed`, `write_batch_size: 20` and `write_concurrency: 5`, on Infrahub 1.11.9. It is the profile
"after" of research R12, to compare with [changed-apply-profile-before.md](changed-apply-profile-before.md),
measured at `d014c3420` with the same method.

The apply wrote the same 92 operations as before: 21 creates and 71 updates, and recorded 11 deletes, which a V3
apply does not execute. The plan had the operations digest of the baseline,
`99a537e26e2a1b8a51b9b67d206769f5b28ff90377e3529297cd891cede07635`, with 0 problems, 0 left-out records and 0
kept records.

The apply took 13.2 s with the profiler, against 13.1 s in the profile before and a median of 12.9 s without
the profiler in [baseline-d014c3420.json](baseline-d014c3420.json). Grouped writes did not make this apply
shorter. The three repetitions without the profiler are in [grouped-writes-report.md](grouped-writes-report.md).

## Split of the apply

The figures are the py-spy samples of the recording with `--idle`, at 50 samples a second. The dispatching
thread is the thread whose stacks hold `apply_plan`; its samples are wall time of the apply. The worker threads
(`infrahub-sync-apply-group_*`) run `send_planned_group`; their samples are thread-seconds and are not added to
the wall time.

| Part of the apply, dispatching thread | Wall time | Share | Before (one upsert at a time) |
| --- | --- | --- | --- |
| Peer resolution: one query for each peer not resolved yet (`resolve`, `_query`, `filters`) | 5.4 s | 43.8 % | 6.2 s, 47.5 % |
| Wait for the groups in flight (`_wait_one`, `_barrier`, `_drain`) | 6.8 s | 55.0 % | not applicable |
| The upsert of each operation, sent on this thread | not applicable | not applicable | 6.6 s, 50.6 % |
| `check_plan` | 0.1 s | 1.1 % | 0.2 s, 1.4 % |
| Total | 12.3 s | 100 % | 13.0 s |

- The ownership check, the progress saving and the preparation without peer reads each had no sample.
- Two worker threads ran groups: 10.8 thread-seconds, all of them inside `httpx` and `httpcore`, waiting for
  the answer of Infrahub.
- The recording of active samples holds 0.2 s under `apply_plan`: the worker waits for Infrahub during almost
  all of the apply, as before.

## Requests to Infrahub during the apply

From the request capture, between the plan-review checkpoint and the end of the run:

| Request | After | Before |
| --- | --- | --- |
| `POST /graphql/main`, GraphQL mutation | 9 | 92 |
| `POST /graphql/main`, GraphQL query | 137 | 137 |
| Answers with HTTP status 200 | 148 | not captured |
| Answers with HTTP status 429 | 0 | not captured |

The 92 writes went in 9 requests, about 10 operations each on average, so about 1.2 s for each group request.
The number of queries is unchanged: the peer reads are still sent one at a time, before each operation joins a
group.

## Why the apply is not shorter

- The 92 mutations took 6.6 s as 92 requests before, about 71 ms each. In groups, the worker threads waited
  10.8 thread-seconds for the 9 requests, about 1.2 s each. Infrahub runs the mutations of one request one after
  the other (research R1), so a group gains nothing from parallel work on the server; why the groups took longer
  in total than the single upserts is not known.
- Only two groups were in flight at any time in this profile. The writes of a `changed` apply span several
  write tiers, and the engine waits for every group in flight at each change of tier and before an operation
  whose peer a group in flight writes, so few groups can run at the same time.
- The peer reads (5.4 s) are sent one at a time on the dispatching thread, as before. The groups run while
  the next peers are read, which hides part of their time, but the apply still waits 6.8 s for them.

So grouped writes leave this apply about as long as before. The three timed repetitions at 20 and 5 had a
median of 12.70 s, which meets SC-002 (12.93 s) by less than the range of the baseline (12.53 s to 13.43 s); at 1
and 1 the median was 12.32 s ([grouped-writes-report.md](grouped-writes-report.md)). Reading the peers of a
`changed` apply in fewer queries was outside spec 040 (research R12, finding of T036) until the follow-up of
2026-12-15 (T049, research R15), which reads them once per kind: 13 queries in place of 137.

## CPU of the containers during the apply

`docker stats` gave only 3 samples within the 13 s of the apply, so the figures are indicative only: the median
of the Infrahub database was 116 % of one CPU (highest 149 %), of the Infrahub server 18 % (highest 77 %), and
of the Sync worker 2 %.

## Method

- Run `20261215T0228-b8f2216b`, from this worktree at `bb32e7eb9`, with the runner's own install of the NetBox
  adapter (T038) and the tier M dump of the baseline (SHA-256
  `d7db985c9f3c4bf6fb5134c1f099c44a5fc410e2c2bdc10e535080dcf81c1d4b`). The runner (`run_cell`, line `v3`,
  scenario `changed`, one repetition, `--write-batch-size 20 --write-concurrency 5`) ran through a scratch
  wrapper that starts the measurements with the measured `changed` sync, as the wrapper of T036 did.
- The apply window runs from the plan-review checkpoint (02:29:08.536 UTC) to the end of the run
  (02:29:21.736 UTC).
- **Profile**: two py-spy 0.4.1 recordings at 50 samples a second, one of active samples and one with
  `--idle`, from sidecar containers that share the worker's process namespace, following its subprocesses. The
  split script of T036 looked for `node.save`, which the grouped path no longer calls; its adaptation
  classifies the dispatching thread by `apply_plan` and the worker threads by `send_planned_group`.
- **Requests**: `tcpdump` in a sidecar container in the worker's network namespace, on the traffic to and from
  port 8000. The filter kept only the time, the request line, whether the GraphQL body starts with `mutation`
  or `query`, the status of each answer, and whether an answer carried `X-Infrahub-Admission: shed`.
- **CPU**: `docker stats --no-stream`, every 2 seconds.
- Machine: macOS on Apple Silicon, Docker for macOS (virtual machine with 9 CPUs), Infrahub 1.11.9.

## What is not known

- Why only two groups were in flight: the profile shows the waits, not which rule (tier change, peer written
  by a group in flight, distance limit) caused each one.
- The split with another change file, on another machine, or with Infrahub 1.12.5: one profiled run only.
- Whether `tcpdump` dropped packets: its summary was not kept, because the sidecar was stopped without
  forwarding the signal to `tcpdump`. The 9 mutation requests match the 9 groups that 92 operations in groups
  of at most 20, split at the changes of tier, can form, but this was not checked against the worker's log.
