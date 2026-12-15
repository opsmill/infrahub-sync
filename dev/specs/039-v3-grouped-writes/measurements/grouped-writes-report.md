# Grouped writes of spec 039 against the baseline at `d014c3420`

## Follow-ups of 2026-12-15: peer reads once per kind, and the `cold` apply measured again

Measured on 2026-12-15 between 12:09 and 13:23 UTC, NetBox tier M, Infrahub 1.11.9, on the machine of the
baseline, with the method of the section "Method" below. Each cell ran one repetition, from a checkout of its
commit: scratch worktrees at `bb32e7eb9` and `02c032ee4`, and the spec worktree at `662ef4f3b` (T049). The cells
of two commits alternated, so that both commits met the same state of the machine. Every record used the tier M
dump of T001 (SHA-256 `d7db985c…`), the same mapping and Infrahub image. Records:
[follow-ups-2026-12-15.json](follow-ups-2026-12-15.json). Findings: research R15.

| Criterion | Target | Measured | Met |
| --- | --- | --- | --- |
| SC-001, `cold` apply at 20 and 5 | at most 90 s | `02c032ee4`: median 121.1 s (116.1 s to 121.1 s), and 121.2 s at the defaults without flags; `bb32e7eb9`: median 119.4 s (117.3 s to 120.0 s) | No |
| SC-002, `changed` apply at the defaults | at most 12.93 s | `662ef4f3b`: median 10.15 s (9.90 s to 10.50 s); `02c032ee4`: 12.77 s and 12.78 s | Yes, with T049 |
| SC-003, operations digest and plan checks | the T001 digest; 0 problems, left-out and kept records | `cold` `c2b49f72…` and `changed` `99a537e2…` in every record; 0, 0, 0 | Yes |

- **Peer reads (T049, T050)**: the queries of a `changed` apply fell from 137 to 13, and its median from
  12.77 s to 10.15 s in the same session. The mutation requests stayed at 9.
- **The `cold` apply (T051)**: the two commits differ by 1.7 s in median, less than the range of either, so
  the 142.5 s measured at `e3db95748` earlier on 2026-12-15 is not a change of the code. The state of the
  machine during that session was not recorded, so its cause is not known. No bisection was needed.
- In each `cold` apply: 512 mutation requests and 1 query, end line `batch_size=20 concurrency=5`. One `cold`
  apply at `02c032ee4` sent one write again after a transient database error (`transient_resends=1`) and ended
  with the T001 digest. No apply stopped.

| Cell, in the order run | Commit | Settings | Apply |
| --- | --- | --- | --- |
| `cold` 1 | `bb32e7eb9` | 20 and 5 | 117.3 s |
| `cold` 1 | `02c032ee4` | 20 and 5 | 121.1 s |
| `cold` 2 | `bb32e7eb9` | 20 and 5 | 120.0 s |
| `cold` 2 | `02c032ee4` | 20 and 5 | 116.1 s |
| `cold` 3 | `bb32e7eb9` | 20 and 5 | 119.4 s |
| `cold` 3 | `02c032ee4` | 20 and 5 | 121.1 s |
| `cold` | `02c032ee4` | defaults | 121.2 s |
| `changed` 1 | `662ef4f3b` | defaults | 10.15 s |
| `changed` 1 | `02c032ee4` | defaults | 12.77 s |
| `changed` 2 | `662ef4f3b` | defaults | 9.90 s |
| `changed` 2 | `02c032ee4` | defaults | 12.78 s |
| `changed` 3 | `662ef4f3b` | defaults | 10.50 s |
| `cold`, after T049 | `b70a35ea6` (code of `662ef4f3b`) | defaults | 125.5 s |

The last `cold` cell ran at 13:20 UTC, after the others, to check T049 on a `cold` apply: the T001 digest, 512
mutation requests and 1 query, no resend. One repetition does not show whether T049 changes the `cold` apply
(research R15).

## Re-measurement at the defaults of 20 and 5, after the resend of a transient database error

Measured on 2026-12-15 at commit `e3db95748` (the `changed` cell at `c7680c072`, which changes only documents and one
docstring), NetBox tier M, Infrahub 1.11.9, on the machine of the baseline. Since `e3db95748` the defaults are
20 writes per request and 5 requests at a time (spec D16), and a write that Infrahub refuses with
`Neo.TransientError.Transaction.Outdated` is sent again alone, at most 3 times (spec D15). The cells ran without
`--write-batch-size` and `--write-concurrency`; the end line of every grouped apply in the worker log shows
`batch_size=20 concurrency=5`. Records: [grouped-writes-default.json](grouped-writes-default.json). The method is
that of the section "Method" below, and the wrapper also kept the whole Infrahub server log.

| Criterion | Target | Measured | Met |
| --- | --- | --- | --- |
| SC-001, `cold` apply | at most 90 s | median 142.5 s (134.8 s to 146.7 s), 3 of 3 applies ended | No |
| SC-002, `changed` apply | at most 12.93 s | median 13.62 s (13.60 s to 13.71 s), 3 of 3 | No, by 0.69 s |
| SC-003, operations digest and plan checks | the T001 digest; 0 problems, left-out and kept records | `cold` `c2b49f72…6c13c15a` and `changed` `99a537e2…cede07635` in every record, equal to T001; 0, 0, 0 | Yes |
| SC-007, resume after a stop | the resume ends `applied`; node counts of the plan | see "Resume after a stopped worker" below | Yes |

- Resends after a transient database error: 0 in each of the 6 grouped `cold` applies (the 3 measured ones and
  the unmeasured `cold` sync before each `changed` repetition) and in each of the 3 `changed` applies
  (`transient_resends=0` in every end line). No apply stopped. The whole Infrahub server logs of the 6 measured
  repetitions hold no `TransientError`, no `50N42` and no traceback.
- Requests during each `cold` apply: 512 mutation requests, 1 query, 515 answers HTTP 200, 0 HTTP 429. Each
  `changed` apply: 9 mutation requests and 137 queries, 0 HTTP 429.
- CPU during the `cold` apply, median (highest sample) of each repetition: Infrahub server 83 %, 86 % and
  86 % (244 %, 190 %, 236 %); Infrahub database 86 %, 84 % and 86 % (339 %, 397 %, 431 %).
- The `cold` median is 23.5 s above the 119.0 s measured at `bb32e7eb9` with the same settings, and the `changed`
  median 0.92 s above its 12.70 s. Between the two commits the apply path changed only by the resend, which sent
  nothing, and a flag set while a write is prepared. Whether the machine ran slower in this session was not
  measured: no cell at 1 and 1 was repeated, so the cause is not known.
- 3 repetitions show no stop at 20 and 5, where 2 of 6 stopped before; how often the database error of the
  earlier runs happens, and how often the resend then confirms the write, is not known from these runs.

## Resume after a stopped worker (SC-007, T044)

On 2026-12-15, on the development stack started from this worktree at `c7680c072` (`invoke dev.demo`, the local
NetBox with the `demo` dataset, Infrahub 1.11.9, destination branch `netbox-demo-1`, defaults 20 and 5):

1. A plan of 1,687 creates (run `20261215T1032-4a7f0427`) was applied. When Infrahub held 432 of its 1,119
   `InterfacePhysical` nodes, the sync worker container received `SIGKILL` (`docker kill`), and was started again
   3 seconds later.
2. The run became `interrupted`, `ambiguous`, resumable after `verify`, with 500 operations committed at the saved
   position.
3. `verify` passed every check and reported, of the 1,187 operations after the position, 588 whose node exists as
   the plan says and 599 missing.
4. `runs resume` ended `applied`, 1,687 of 1,687 committed. Its grouped apply logged `groups_sent=61 batch_size=20
   concurrency=5 applied=1187 failed=0 unconfirmed=0 transient_resends=0`.
5. Infrahub then held 1,688 nodes of the 20 planned kinds: the 1,687 of the plan and the built-in `default`
   `IpamNamespace` that existed before the apply. Each kind held exactly the count the plan creates, so no node
   was created twice. A new plan of the same configuration version held 0 operations, 0 problems and 0 left-out
   records, so Infrahub equals the plan.

The stopped apply logged no end line, because the worker was killed.

## The earlier measurement, before the resend and at explicit settings

Measured on 2026-12-15 at commit `bb32e7eb9` of the branch `039-v3-grouped-writes`, NetBox tier M, Infrahub 1.11.9,
on the machine of the baseline (macOS on Apple Silicon, Docker for macOS with 9 CPUs). Tasks T041, T042 and T043.

**Baseline**: [baseline-d014c3420.json](baseline-d014c3420.json), measured by T001 at `d014c3420` with the same
runner, tier M dump (SHA-256 `d7db985c…c1d4b`), mapping (`808bddaa…ceae84`), Infrahub image
(`sha256:bc9a36f0…265f`) and NetBox adapter commit. Each record of this report has the same dump, mapping and
image as the baseline.

**Records**: [grouped-writes-20x5.json](grouped-writes-20x5.json) (`write_batch_size: 20`,
`write_concurrency: 5`) and [grouped-writes-1x1.json](grouped-writes-1x1.json) (1 and 1). The records of each setting
are kept apart, so each median below is of one setting. The profile of T041 is in
[changed-apply-profile-after.md](changed-apply-profile-after.md).

### Results against the success criteria

| Criterion | Target | Measured | Met |
| --- | --- | --- | --- |
| SC-001, `cold` apply at 20 and 5 | at most 90 s | median 119.0 s (117.0 s to 122.7 s) over the 4 applies that ended; 2 of 6 applies stopped | No |
| SC-002, `changed` apply at 20 and 5 | at most 12.93 s | median 12.70 s (12.59 s to 12.93 s) | Yes, by 0.23 s, which is within the range of the baseline (12.53 s to 13.43 s) |
| SC-003, operations digest and plan checks | the T001 digest of each scenario; 0 problems, left-out and kept records | equal in every record that ended (table below) | Yes |
| SC-004, node counts | the baseline's counts of each kind; then a sync with no change plans nothing | equal in every record that ended; the `warm` sync after a grouped `cold` sync planned nothing, 3 of 3 | Yes for `cold`; not checked after a grouped `changed` sync |
| SC-005, one mutation request per write at 1 and 1 | 10,213 requests for a `cold` apply | 10,213 mutation requests in each of the 3 `cold` applies; 92 in each `changed` apply | Yes |
| SC-006, CPU and HTTP 429 at 20 and 5 | recorded, no threshold | table below; 0 HTTP 429 answers | Recorded |
| SC-007, resume after a stop | | not measured in this section; see "Resume after a stopped worker" | Not measured here |
| SC-008, `cold` and `changed` at 1 and 1 | not above the baseline (262.2 s and 12.93 s) | `cold` median 260.2 s (259.8 s to 263.3 s); `changed` median 12.32 s (11.33 s to 12.76 s) | Yes, both within the noise of the baseline |

### Operations digest of each scenario

| Scenario | T001 digest | Records with that digest | Problems, left-out, kept |
| --- | --- | --- | --- |
| `cold` | `c2b49f7265e1ac3db06493207a5097f2a339f1b9ae7a68680269930f6c13c15a` | 4 at 20 and 5, 3 at 1 and 1 | 0, 0, 0 |
| `changed` | `99a537e26e2a1b8a51b9b67d206769f5b28ff90377e3529297cd891cede07635` | 3 at 20 and 5, 1 profiled at 20 and 5, 3 at 1 and 1 | 0, 0, 0 |
| `warm` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty plan) | 3 at 20 and 5 | 0, 0, 0 |

The two `cold` applies that stopped have no digest in their record: the runner clears the fields of a failed
cell.

### Apply times

| Scenario and setting | Repetitions that ended | Apply, median (range) | Baseline apply, median (range) |
| --- | --- | --- | --- |
| `cold`, 20 and 5 | 4 of 6 | 119.0 s (117.0 s to 122.7 s) | 262.2 s (259.9 s to 264.1 s) |
| `changed`, 20 and 5 | 3 of 3 | 12.70 s (12.59 s to 12.93 s) | 12.93 s (12.53 s to 13.43 s) |
| `warm`, 20 and 5 | 3 of 3 | 0.46 s (0.45 s to 0.46 s), plan 34.1 s | not in T001 |
| `cold`, 1 and 1 | 3 of 3 | 260.2 s (259.8 s to 263.3 s) | 262.2 s (259.9 s to 264.1 s) |
| `changed`, 1 and 1 | 3 of 3 | 12.32 s (11.33 s to 12.76 s) | 12.93 s (12.53 s to 13.43 s) |

- The `cold` apply at 20 and 5 is 2.2 times faster than the baseline. It sends 512 mutation requests of 20
  creates, against 10,213 before.
- The `changed` apply is not faster at 20 and 5 than at 1 and 1. The profile of T041 shows why: about half of
  the apply is 137 peer queries sent one at a time before the operations join a group, as before. The 9 group
  requests took 10.8 thread-seconds in all, against 6.6 s for the 92 upserts of the profile before; the cause is
  not known.
- The first cell of `cold` at 20 and 5, as T042 names it, has 2 applies that ended of 3 (117.0 s and 122.7 s). A
  second cell of 3 repetitions was run to count how often an apply stops; its 2 applies that ended took 118.3 s
  and 119.7 s.

### Two `cold` applies at 20 and 5 stopped on a database error

In 2 of the 6 `cold` repetitions at 20 and 5, Infrahub refused one `Create` of a group with an error of its
database, and the apply stopped as spec 039 requires:

| Run | Refused operation | Infrahub's answer for that alias | Applied before the stop |
| --- | --- | --- | --- |
| `20261215T0259-c51b87a3` | `op_15036de73604c08e`, `IpamPrefixCreate` (`10.0.220.0/24`), alias `m14` | `UNDEFINED_ERROR`, `http_status` 500, "50N42: Unexpected error has occurred. See debug log for details." | 512 operations, 65 of them after the refused one |
| `20261215T0414-f403dae8` | `op_90d61507ffe90147`, `DcimDeviceCreate`, alias `m14` | `UNDEFINED_ERROR`, `http_status` 500, "The transaction read outdated data and cannot be recovered due to concurrent data modification. Retry the transaction." | 3,532 operations |

- Both runs ended with the verdict `ambiguous`: the refused operation is recorded with `wrote` unknown, and the
  other operations of the groups in flight were applied.
- The second message asks for the transaction to be retried. Research R1 read in the server code that Infrahub
  retries an upsert or an update after a transient database error, and not a create; the apply did not send a
  refused `Create` again (FR-021). Corrections of 2026-12-15 (research R1): `IpamPrefixCreate` has a server retry
  of its own, so the first stop was not a Neo4j transient error; its message "50N42: Unexpected error has
  occurred" is the Neo4j driver's text for an error without a server message. The second message is that of
  `Neo.TransientError.Transaction.Outdated`; since `e3db95748` such a write is sent again (spec D15). The live check of T004 counted 0 such errors in 1,000 creates of one kind
  without relationships, on a branch. These applies wrote to the default branch, kinds with relationships, 5
  requests at a time.
- At 1 and 1 none of the 3 `cold` applies stopped. Before spec 039, none of the 3 `cold` applies of T001 stopped.
- The Infrahub server log of the first stop was not kept: the runner removes the stack. The server log of the
  second stop holds the same message. Whether these errors happen at other settings, and how often, is not
  known from 6 repetitions.

### Load on the Infrahub server during the `cold` apply (SC-006)

`docker stats --no-stream` every 2 seconds during the apply, in percent of one CPU: median of the samples of each
apply, and the highest sample.

| Setting | Apply | Infrahub server, median (highest) | Infrahub database, median (highest) | Sync worker, median (highest) | HTTP 429 answers |
| --- | --- | --- | --- | --- | --- |
| 20 and 5 | 117.0 s, 28 samples | 86 % (187 %) | 83 % (359 %) | 4 % (15 %) | 0 |
| 20 and 5 | 122.7 s, 30 samples | 80 % (207 %) | 88 % (338 %) | 4 % (61 %) | 0 |
| 20 and 5 | 118.3 s, 28 samples | 97 % (242 %) | 80 % (369 %) | 3 % (7 %) | 0 |
| 20 and 5 | 119.7 s, 29 samples | 88 % (219 %) | 86 % (377 %) | 3 % (13 %) | 0 |
| 1 and 1 | 259.8 s, 63 samples | 64 % (80 %) | 41 % (162 %) | 5 % (8 %) | 0 |
| 1 and 1 | 263.3 s, 64 samples | 64 % (77 %) | 39 % (165 %) | 6 % (8 %) | 0 |
| 1 and 1 | 260.2 s, 63 samples | 65 % (79 %) | 40 % (168 %) | 6 % (8 %) | 0 |

At 20 and 5 the median CPU of the Infrahub server and of its database is about twice that at 1 and 1, for an
apply 2.2 times shorter, and the highest samples are about 3 times higher. No answer was HTTP 429, so no group was
sent again.

### Requests during the apply window

| Scenario and setting | Mutation requests | Query requests | Answers HTTP 200 | Answers HTTP 429 |
| --- | --- | --- | --- | --- |
| `cold`, 20 and 5, each apply that ended | 512 | 1 | 515 | 0 |
| `changed`, 20 and 5, each repetition | 9 | 137 | 148 | 0 |
| `cold`, 1 and 1, each repetition | 10,213 | 1 | 10,216 | 0 |
| `changed`, 1 and 1, each repetition | 92 | 137 | 231 | 0 |

The answers include those to requests outside `/graphql`, such as the schema reads, which the table does not
count as mutation or query requests.

### Method

- Each cell ran `run_cell` of `tasks/bench.py` from this worktree (`--line v3 --tier M --repetitions 3` and the
  write options), with the runner's own install of the NetBox adapter (T038), through a scratch wrapper. From the
  start of the measured sync until the runner's cleanup, the wrapper kept the raw record, the apply window (the
  plan-review checkpoint and the end of the run, the boundaries of `apply_seconds`), `docker stats` every
  2 seconds, and a request capture with `tcpdump` in the worker's network namespace whose filter kept only the
  time, the request line, the GraphQL operation type, the status of each answer and whether an answer carried
  `X-Infrahub-Admission: shed`.
- The `cold`, `changed` and `warm` cells ran one after the other, between 02:28 and 04:17 UTC; the runner
  restored both databases before each repetition.
- The capture is not proven complete: the summary of `tcpdump` with its count of dropped packets was not kept.
  The 10,213 mutation requests at 1 and 1 equal the number of writes, so nothing was dropped in those runs.
- `bench.report` and `medians` were not used, because they pool records of different write settings (research
  R12). The medians come from the raw records of each folder.

### What is not known

- Whether `cold` at 20 and 5 reaches 90 s with other settings: only 20 and 5 was measured.
- How often a `Create` meets a database error at 20 and 5, and at which settings it does not: 2 stops in 6
  repetitions is all this report shows.
- Whether a sync with no change after a grouped `changed` sync plans no operation: the runner measures a `warm`
  sync after a `cold` sync only.
- Why the `cold` and `changed` applies at the defaults took longer than at `bb32e7eb9` with the same settings.
  The follow-up of 2026-12-15 found no such gap when the two commits alternate on the same machine, so the
  code does not cause it; what the machine was doing during the earlier session is not known.
- How often the resend of a transient database error happens on tier M, and whether it then confirms the write:
  none happened in 6 grouped `cold` applies at `e3db95748`.
