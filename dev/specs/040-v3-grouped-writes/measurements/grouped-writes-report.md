# Grouped writes of spec 040 against the baseline at `d014c3420`

Measured on 2026-12-15 at commit `bb32e7eb9` of the branch `040-v3-grouped-writes`, NetBox tier M, Infrahub 1.11.9,
on the machine of the baseline (macOS on Apple Silicon, Docker for macOS with 9 CPUs). Tasks T041, T042 and T043.

**Baseline**: [baseline-d014c3420.json](baseline-d014c3420.json), measured by T001 at `d014c3420` with the same
runner, tier M dump (SHA-256 `d7db985c…c1d4b`), mapping (`808bddaa…ceae84`), Infrahub image
(`sha256:bc9a36f0…265f`) and NetBox adapter commit. Each record of this report has the same dump, mapping and
image as the baseline.

**Records**: [grouped-writes-20x5.json](grouped-writes-20x5.json) (`write_batch_size: 20`,
`write_concurrency: 5`) and [grouped-writes-1x1.json](grouped-writes-1x1.json) (1 and 1). The records of each setting
are kept apart, so each median below is of one setting. The profile of T041 is in
[changed-apply-profile-after.md](changed-apply-profile-after.md).

## Results against the success criteria

| Criterion | Target | Measured | Met |
| --- | --- | --- | --- |
| SC-001, `cold` apply at 20 and 5 | at most 90 s | median 119.0 s (117.0 s to 122.7 s) over the 4 applies that ended; 2 of 6 applies stopped | No |
| SC-002, `changed` apply at 20 and 5 | at most 12.93 s | median 12.70 s (12.59 s to 12.93 s) | Yes, by 0.23 s, which is within the range of the baseline (12.53 s to 13.43 s) |
| SC-003, operations digest and plan checks | the T001 digest of each scenario; 0 problems, left-out and kept records | equal in every record that ended (table below) | Yes |
| SC-004, node counts | the baseline's counts of each kind; then a sync with no change plans nothing | equal in every record that ended; the `warm` sync after a grouped `cold` sync planned nothing, 3 of 3 | Yes for `cold`; not checked after a grouped `changed` sync |
| SC-005, one mutation request per write at 1 and 1 | 10,213 requests for a `cold` apply | 10,213 mutation requests in each of the 3 `cold` applies; 92 in each `changed` apply | Yes |
| SC-006, CPU and HTTP 429 at 20 and 5 | recorded, no threshold | table below; 0 HTTP 429 answers | Recorded |
| SC-007, resume after a stop | | not measured: T044 waits for the product owner | Not measured |
| SC-008, `cold` and `changed` at 1 and 1 | not above the baseline (262.2 s and 12.93 s) | `cold` median 260.2 s (259.8 s to 263.3 s); `changed` median 12.32 s (11.33 s to 12.76 s) | Yes, both within the noise of the baseline |

## Operations digest of each scenario

| Scenario | T001 digest | Records with that digest | Problems, left-out, kept |
| --- | --- | --- | --- |
| `cold` | `c2b49f7265e1ac3db06493207a5097f2a339f1b9ae7a68680269930f6c13c15a` | 4 at 20 and 5, 3 at 1 and 1 | 0, 0, 0 |
| `changed` | `99a537e26e2a1b8a51b9b67d206769f5b28ff90377e3529297cd891cede07635` | 3 at 20 and 5, 1 profiled at 20 and 5, 3 at 1 and 1 | 0, 0, 0 |
| `warm` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (empty plan) | 3 at 20 and 5 | 0, 0, 0 |

The two `cold` applies that stopped have no digest in their record: the runner clears the fields of a failed
cell.

## Apply times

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
  the apply is 137 peer queries sent one at a time before the operations join a group, as before, and Infrahub
  runs the mutations of one request one after the other, so 9 requests of about 10 operations take about as long
  as 92 requests of one.
- The first cell of `cold` at 20 and 5, as T042 names it, has 2 applies that ended of 3 (117.0 s and 122.7 s). A
  second cell of 3 repetitions was run to count how often an apply stops; its 2 applies that ended took 118.3 s
  and 119.7 s.

## Two `cold` applies at 20 and 5 stopped on a database error

In 2 of the 6 `cold` repetitions at 20 and 5, Infrahub refused one `Create` of a group with an error of its
database, and the apply stopped as spec 040 requires:

| Run | Refused operation | Infrahub's answer for that alias | Applied before the stop |
| --- | --- | --- | --- |
| `20261215T0259-c51b87a3` | `op_15036de73604c08e`, `IpamPrefixCreate` (`10.0.220.0/24`), alias `m14` | `UNDEFINED_ERROR`, `http_status` 500, "50N42: Unexpected error has occurred. See debug log for details." | 512 operations, 65 of them after the refused one |
| `20261215T0414-f403dae8` | `op_90d61507ffe90147`, `DcimDeviceCreate`, alias `m14` | `UNDEFINED_ERROR`, `http_status` 500, "The transaction read outdated data and cannot be recovered due to concurrent data modification. Retry the transaction." | 3,532 operations |

- Both runs ended with the verdict `ambiguous`: the refused operation is recorded with `wrote` unknown, and the
  other operations of the groups in flight were applied.
- The second message asks for the transaction to be retried. Research R1 read in the server code that Infrahub
  retries an upsert or an update after a transient database error, and not a create; the apply does not send a
  refused `Create` again (FR-021). The live check of T004 counted 0 such errors in 1,000 creates of one kind
  without relationships, on a branch. These applies wrote to the default branch, kinds with relationships, 5
  requests at a time.
- At 1 and 1 none of the 3 `cold` applies stopped. Before spec 040, none of the 3 `cold` applies of T001 stopped.
- The Infrahub server log of the first stop was not kept: the runner removes the stack. The server log of the
  second stop holds the same message. Whether these errors happen at other settings, and how often, is not
  known from 6 repetitions.

## Load on the Infrahub server during the `cold` apply (SC-006)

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

## Requests during the apply window

| Scenario and setting | Mutation requests | Query requests | Answers HTTP 200 | Answers HTTP 429 |
| --- | --- | --- | --- | --- |
| `cold`, 20 and 5, each apply that ended | 512 | 1 | 515 | 0 |
| `changed`, 20 and 5, each repetition | 9 | 137 | 148 | 0 |
| `cold`, 1 and 1, each repetition | 10,213 | 1 | 10,216 | 0 |
| `changed`, 1 and 1, each repetition | 92 | 137 | 231 | 0 |

The answers include those to requests outside `/graphql`, such as the schema reads, which the table does not
count as mutation or query requests.

## Method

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

## What is not known

- Whether `cold` at 20 and 5 reaches 90 s with other settings: only 20 and 5 was measured.
- How often a `Create` meets a database error at 20 and 5, and at which settings it does not: 2 stops in 6
  repetitions is all this report shows.
- Whether a sync with no change after a grouped `changed` sync plans no operation: the runner measures a `warm`
  sync after a `cold` sync only.
- The resume after a stop (SC-007, T044): not measured in this chunk.
