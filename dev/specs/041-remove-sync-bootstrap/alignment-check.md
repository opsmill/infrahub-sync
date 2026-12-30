# Alignment check: the specification compared with the request and the idea brief

**Date**: 2026-12-29 | **Commit read**: `6d9cf1e78` | **Remediation passes**: 0

The first check read commit `c63c69cd3`. The specification, the plan and the task list were then made simpler, and this
version compares the result again.

## Source

- **The request**: use `feature/v3-develop` as the base and plan the removal of the `sync-bootstrap` container. The
  request names the two reasons that `infrahub_sync/service/bootstrap.py` gives since pull request
  [#208](https://github.com/opsmill/infrahub-sync/pull/208): do not repeat the writes at each restart of the Sync API
  or of the worker, and do not let the two create the same objects at the same time. It says that only the bucket, the
  work pool, the Prefect deployment and the record of the version remain in the container.
- **The idea brief**: user journeys P1 to P5, requirements FR-001 to FR-020 and criteria SC-001 to SC-006.
- **Documents compared**: [spec.md](spec.md), [plan.md](plan.md), [contracts/](contracts/start-sequence.md) and
  [tasks.md](tasks.md). [research.md](research.md), [data-model.md](data-model.md), [quickstart.md](quickstart.md) and
  the code were read to check single statements.

## Verdict

⚠️ MINOR DRIFT (proceeding)

No requirement of the request is missing or contradicted. Each requirement of the idea brief is present, or was
changed by a decision that is listed under "Decided changes". The verdict stays for two reasons:

- the specification decides the opposite of the idea brief in one point, D-2, and gives up the limit of 170 s for the
  whole start. Both are stated, and no document records a confirmation by the user;
- finding A6 is still open, with low severity.

## Findings

| ID | Severity | Category | State | Finding of the first check | What the documents say now |
|---|---|---|---|---|---|
| A1 | Medium | Added limit | Solved by the simplification | The repair command had a limit of 30 s for the whole setup, and an operator whose setup needs more time had no command that completes it. | FR-015: the command as a whole has no limit. One call that always needs more than its own limit still fails, also with the command. "What changes for operators" says so, under "Each call of the setup has a time limit". |
| A2 | Medium | Decision not shown as changed | Corrected | D-2 was listed as made before the specification, although the idea brief decided the opposite. | D-2 has its own section, "A decision taken after the critique, and opposite to the idea brief", with its reasons and its cost. The Summary and "Decisions for the product owner" in the plan name it. |
| A3 | Low | Effect on operators not complete | Corrected | The list for operators did not say that `object-store-endpoint-not-set` can appear with a correct setting. | "What changes for operators" and FR-020 name the case. T027 and T029 put it in the documentation, with line 338 of `configure.mdx`. |
| A4 | Low | Cost not stated | Corrected | The specification did not say that a setup that keeps failing repeats its writes at each restart. | "A failed setup is tried again, with its writes" and FR-020 say it, and T027 documents it. The product schema now comes before the application of the Prefect deployment, so a failure of the schema step deletes no scheduled run. |
| A5 | Low | Added without need | Solved by the simplification | The settings of adapter files and of automatic resume were validated earlier than today. | FR-011: the Sync API validates the same settings before the setup as today. |
| A6 | Low | Test weaker than the scenario | Open | User Story 4, scenario 5: the match of the command and the match of the Sync API at the same moment are tested only with a replaced task manager. | T013 tests the case with a replaced task manager. The Compose test T026 does not start both matches together. Research R8 measured the case once on a real Prefect server. |

## Decided changes

These changes of the idea brief were decided after the critique, and are not findings. No document records a
confirmation of them by the user.

| Change | Where the spec states it | Where the spec states the effect on operators |
|---|---|---|
| The Sync API does not wait for PostgreSQL, Prefect or the object store (brief FR-008, FR-010, P5, SC-004) | D-2, FR-008, FR-010, User Story 5, SC-004 | "A failed setup is tried again, with its writes", and FR-020: run `docker compose up -d --wait` again |
| The setup as a whole has no time limit, and no timer ends the process (brief FR-008, FR-010). A setup can hold the lock for longer than another process waits for it, and a start with many slow calls can last longer than 170 s. | FR-008, FR-009, FR-010 | "`sync-api` can be reported as unhealthy while its setup continues", and "Each call of the setup has a time limit" |
| The schedule match is outside the lock and repeats in the background (brief FR-007, FR-014, SC-006) | FR-007, FR-014, FR-015, SC-006 | Four points: healthy before Prefect holds every schedule, the repeated match, the later stop of schedules whose owner is disabled or deleted, and exit status 1 with a written record |
| An endpoint that names `object-store` while the name does not resolve is refused at once | The third clarification, FR-011, the contract of the start sequence | "`object-store-endpoint-not-set` can appear with a correct setting" |
| The repair that each `docker compose up -d` does today is lost, with no automatic repair | Summary, User Story 4, Assumptions, "Out of scope" | "`docker compose up -d` no longer repairs a deployment", and FR-020 with the cases, the signs and the command. T027 documents them, and T026 tests them. |

The first version of the plan had two pull requests. The plan now has one, with one gate, because the constitution
asks for the documentation in the same change. The idea brief does not state a number of pull requests.

## The two reasons of pull request #208

**A restart does not repeat the writes.** The reason holds for each restart whose record and setup hash match, and for
each restart of the worker.

- Requirements: FR-004 for the Sync API, FR-016 for the worker.
- Tests:
    - T012: a match sends no request to the object store or to Prefect;
    - T019: with Prefect and the object store stopped, a restart logs no setup step, and the record and the hash do
      not change;
    - T007: the start check of the worker writes nothing.
- Limits: a setup that did not complete is repeated at each restart, with its writes (A4). The schedule match runs at
  each start of the Sync API, as today, and writes only differences.

**Two processes do not create the same objects at the same time.** The reason holds between the Sync API and the
worker, because the worker runs no setup. It also holds between two Sync API processes, and between the Sync API and
the bootstrap command.

- Requirements: FR-016 for the worker, FR-007 and FR-009 for the lock, FR-015 for the command.
- Tests:
    - T011, T012 and T013, on PostgreSQL: a lost session, two setups together, a setup that is longer than the wait,
      and the command together with the Sync API;
    - T020 and T038: two containers with the real image, in 20 of 20 runs;
    - T016: the worker starts after the Sync API is healthy.
- Limits:
    - The lock does not order the schedule match. Prefect refuses a second schedule with the same slug, and T013 tests
      the overlap of two matches.
    - The lock does not order `python -m infrahub_sync.service.deploy` or the bootstrap of 3.0.0a8, which take no
      lock. Research R3 and `tasks.md` name both, and the contract of the command names the first. The specification
      does not.
    - A setup that lasts longer than 35 s is still alone: the process that waits ends with `setup-lock-not-held` or
      serves with the record of the other one, and never starts a second setup without the lock.

## The size of the work

The task list has 40 tasks in 11 chunks. The first one had 87 tasks in 15 chunks.

- 16 tasks change the product, the Compose files or the development tasks, with their tests: T001 and T003 to T017.
  The first list had 18.
- 10 tasks only add or change tests: T002 and T018 to T026.
- 8 tasks change the documentation, the decision records and the changelog: T027 to T034. They cover 13 operator pages
  and 5 developer pages that describe the container or the behavior that changes.
- 6 tasks are the gate: T035 to T040.

The number of tasks fell by more than the work did, because a test and the code that makes it pass are now one task.

**What was left out**, compared with the first list:

- the timer that ends the process, its tests, and the measurement that chose its limit;
- the earlier validation of settings (A5);
- the checks, the documentation passages and the changelog text that existed only because there were two pull
  requests;
- the measured upgrade with 200 schedules, and two of the three measured upgrades with 10 schedules;
- the repair by hand, which T026 now tests.

**What is still larger than the request alone needs.** Each point stays for a reason that a document gives:

- **The refusal of a later version (FR-005)**: T023, and parts of T007, T012, T030 and T031. The idea brief asks for
  it, and the product owner may overrule it (D-3). Without it, a Compose `VERSION` that is set back replaces the
  record, as today.
- **`DeploymentMissingError` and the rules on log levels**: parts of T004. The complexity tracking of the plan gives
  the reason: the log names the repair command only when the Prefect deployment is missing.
- **The correction of the sentences on databases of the 3.0 alpha releases**: parts of T029 and T030. FR-020 asks for
  it, because these pages say that a database of 3.0.0a8 is refused.
- **The 10 runs of SC-001**: a part of T038. A smaller number changes the criterion, so the user decides.

These parts are needed and must stay: the lock, the second read, the setup hash, the write of the record on the
session of the lock, and the repeated schedule match. Without the repeated match, a match that fails during an upgrade
would leave schedules that Prefect does not hold, while the bootstrap of today fails and tells the operator.

## Action

Proceed. No preparation phase has to run again. Before the implementation, the user confirms or changes these points:

1. D-2: the Sync API does not wait inside its process, and the operator sometimes has to run
   `docker compose up -d --wait` again.
2. D-3: the refusal of a later version.
3. The lost repair: `docker compose up -d` no longer creates missing objects again.
4. The start without a limit for the whole setup.

A6 needs no change before the implementation. A worker who writes T026 can add the case when the test stays short.
