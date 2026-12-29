# Alignment check: the specification compared with the request and the idea brief

**Date**: 2026-12-29 | **Commit read**: `c63c69cd3` | **Remediation passes**: 0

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

No requirement of the request is missing or contradicted. Each requirement of the idea brief is present, or was changed
by a decision that is listed under "Decided changes". The findings below ask for a sentence in a document or for a
decision of the user. None asks for a new specification.

## Findings

| ID | Severity | Category | Source reference | Spec reference | Description |
|---|---|---|---|---|---|
| A1 | Medium | Added limit | Brief P4 and FR-015: the command runs the whole setup | FR-015, "The setup has time limits", Assumptions | The repair command has the 30 s limit of the Sync API, and 10 s for each PostgreSQL statement. The container has no limit today. An operator whose setup needs more time has no command that completes it. The spec states the limit, and offers no other way. Since 3.0.0a8, the schema text has no new table or index except the small table of this spec, so this upgrade is not expected to reach the limit. |
| A2 | Medium | Decision not shown as changed | Brief, "The API waits inside its process instead of exiting" | D-2; Summary, "One decision can still change" | The spec lists D-2 under "Decisions made before this specification" and says that these are not open. The idea brief decided the opposite. A product owner who reads the spec or "Decision for the product owner" in the plan does not learn that this decision was reversed. |
| A3 | Low | Effect on operators not complete | Decided change on the name `object-store` | Edge case on a restart of the Docker host; "What changes for operators"; FR-020 | After a restart of the host during a first setup, `sync-api` can log `object-store-endpoint-not-set` although the setting is correct. Only the clarifications and the edge case say so. The list for operators says that it is complete and does not have this case. No task corrects `configure.mdx` line 338, which gives a left-out store as the only cause. |
| A4 | Low | Cost not stated | Request, first reason | "A failed setup is tried again" | While a setup keeps failing, each restart by Docker repeats its writes: the check object in the bucket and, when the failure comes after it, the apply, which deletes the scheduled runs until the setup asks Prefect for them again. Today `sync-bootstrap` has `restart: "no"`. The spec says that the setup is tried again, and not that the writes are repeated. |
| A5 | Low | Added without need | None | FR-011, second sub-bullet | The settings of adapter files and of automatic resume are validated before the setup. Today `sync-bootstrap` also writes the record before `sync-api` refuses such a setting, so the result without this addition is the one of today. |
| A6 | Low | Test weaker than the scenario | None: the scenario was added by the spec | User Story 4, scenario 5 | The match of the command and the match of the Sync API at the same moment are tested only with a replaced task manager (T021). The Compose test T069 does not start both together. Research R8 measured the case once on a real Prefect server. |

## Decided changes

The conductor changed the idea brief after the critique. These changes are not drift.

| Change | Where the spec states it | Where the spec states the effect on operators |
|---|---|---|
| The Sync API does not wait for PostgreSQL, Prefect or the object store (brief FR-008, FR-010, P5, SC-004) | D-2, FR-008, FR-010, User Story 5, SC-004 | "A failed setup is tried again", the edge cases, and FR-020: run `docker compose up -d --wait` again. See A2 for the way in which the decision is presented. |
| The schedule match is outside the lock and repeats in the background (brief FR-007, FR-014, SC-006) | FR-007, FR-014, FR-015, SC-006 | Four points of "What changes for operators": healthy before Prefect holds every schedule, the repeated match, the later stop of schedules without an owner, and exit status 1 with a written record. |
| An endpoint that names `object-store` while the name does not resolve is refused at once | The third clarification, FR-011, the contract of the start sequence | In the edge case only. See A3. |
| The repair that each `docker compose up -d` does today is lost, with no automatic repair | Summary, User Story 4, Assumptions, "Out of scope" | "`docker compose up -d` no longer repairs a deployment", and FR-020 with the cases, the signs and the command. T070 and T073 put them in the documentation, and T069 tests them. |

## The two reasons of pull request #208

**A restart does not repeat the writes.** The reason holds for each restart whose record and setup hash match, and for
each restart of the worker.

- Requirements: FR-004 for the Sync API, FR-016 for the worker.
- Tests: T019 (a match sends no request to the object store or to Prefect), T036 (a second restart logs no setup step),
  T062 (Prefect and the object store stopped, and the record and the hash do not change), T034 (the worker writes nothing).
- Limits: a setup that did not complete is repeated at each restart (A4). The schedule match runs at each start of the
  Sync API, as today, and writes only differences.

**Two processes do not create the same objects at the same time.** The reason holds between the Sync API and the worker,
because the worker runs no setup. It also holds between two Sync API processes, and between the Sync API and the
bootstrap command.

- Requirements: FR-016 for the worker, FR-007 and FR-009 for the lock, FR-015 for the command.
- Tests: T020 (two setups together, the command with the Sync API, a lost session, on PostgreSQL), T063 and T081 (two
  containers with the real image, 20 of 20 runs), T056 (the worker starts after the Sync API is healthy).
- Limits: the lock does not order the schedule match, `python -m infrahub_sync.service.deploy`, or the bootstrap of
  3.0.0a8. Prefect refuses a second schedule with the same slug, and T021 tests the overlap of two matches. The contract of the
  command and `tasks.md` name the two others. The spec does not.

## The size of the work

The size is larger than the request needs. 18 of the 87 tasks change the product, the Compose files or the development
tasks. The other 69 are tests, documentation, records and checks. With the first three lists below applied, about 60
tasks remain.

### Parts that can be left out without a result that is worse than today

- **The earlier validation of settings**: T033 and its part of T035 (A5).
- **`DeploymentMissingError` and the rules on log levels**: T009, and parts of T007 and T010. Without them, a failed match is
  still logged and repeated. The log does not name the repair command.
- **The correction of the sentences on databases of the 3.0 alpha releases**: parts of T040 and T041. The plan says that they are
  incorrect already today. They can be corrected in a separate change.
- **A part of T045**: the upgrade with 200 schedules, and two of the three upgrades with 10 schedules. The schedule match is
  no longer under the lock, and research R5 already measured the apply with 200 schedules. One upgrade from the released
  image must stay, because no other task starts this version on a real deployment of 3.0.0a8.
- **T083**, which repeats by hand the third point of T069.
- **Most of the 10 runs of T080**. The idea brief asked for them to prove the wait inside the process, which was removed. A
  smaller number changes SC-001, so the user decides.

### Tasks that are one edit split in several

The rule of `tasks.md` that a failing test comes first explains the pairs of a test and its code.

- T004 and T006: the table, the functions and their export.
- T012, T013 and T014: three groups of tests in one new file.
- T023 and T024: one log message and its test.
- T037, T038 and T039: one decision record, its number and the records that it amends.
- T045, T046 and T047: one measurement, its report and its conclusion.
- T053 and T054: one command and its test.
- T058, T059 and T060: the removal of one service.
- T079, T082 and T084: one run of the Compose suite, the values read from it and the report.

### Tasks that exist only because there are two pull requests

- T040 to T043 correct seven pages that T071 to T076 change again.
- T036 and T044 serve the state between the two pull requests.
- T048, T049, T050, T051 and T052 are repeated by T079, T086, T085, T086 and T087.
- T039 and T077 amend records for the same decision.

The plan gives a reason for two pull requests: the review of the lock is separate from the change of about 35 files. One
pull request removes about 12 tasks and makes the review larger. The user decides.

### Requirements that can be postponed only by a decision of the user

The idea brief asks for both.

- **The refusal of a later version (FR-005)**: T023, T024, T066, and parts of T013, T019, T072 and T075. Without it, a
  Compose `VERSION` that is set back replaces the record, as today. It is needed before the Helm chart uses an image with
  this change, because a pod of an earlier version that restarts would otherwise set up its own version again.
- **The timer that ends the process (part of FR-008 and FR-010)**: T028 to T031, and T045 to T047. Without it, the time limits of
  the object store client and of PostgreSQL still apply, and the Prefect steps and name resolution have none. A process
  that waits longer than 35 s ends with `setup-lock-not-held` and starts again, so two setups still never run together.
  What is lost is the guarantee that a start ends within 170 s. The case of A1 then disappears for the total limit.

These parts are needed and must stay: the lock, the second read, the setup hash, the write of the record on the session of
the lock, and the repeated schedule match. Without the repeated match, a match that fails during an upgrade would leave
schedules that Prefect does not hold, while the bootstrap of today fails and tells the operator.

## Action

Proceed. No preparation phase has to run again. Before the implementation:

1. Tell the user that the wait inside the Sync API was removed (A2), next to D-3 and the lost repair.
2. Ask the user for three decisions: one or two pull requests, the two requirements that can be postponed, and whether
   the repair command keeps the 30 s limit (A1).
3. Add the case of A3 to "What changes for operators", to FR-020 and to T071, and the repeated writes of A4 to "A failed
   setup is tried again".
4. Shorten `tasks.md` by the first two lists of "The size of the work".
