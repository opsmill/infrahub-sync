# Research for the removal of plan approval

## R1 — A product database created by an earlier build

- **Decision**: add the four approval columns of `product_runs` to
  `_COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD` in `infrahub_sync/product_store/store.py`.
- **Rationale**: the store already checks, before it runs any statement, whether a table holds a
  column that this build removed. It then raises `EarlierProductDatabaseError`, whose message
  names the table and the columns and says to replace the database. The adapter signature
  columns use the same check. So a database from an earlier alpha is refused at start-up with a
  clear message and never fails later during a run. This is not a migration and keeps no trace
  of approval in the stored data.
- **Alternatives considered**: ignore the extra columns. Rejected: `INSERT` statements that
  list columns would work, but `SELECT *` or a later `NOT NULL` change could fail during a run,
  and the database would keep stored approvals that nothing can read. The design asks for a
  database that is created again.

## R2 — Mentions of "approv" that stay

A search before any change finds about 2,300 lines that contain "approv", outside
`dev/specs/archive/`, the changelog and the release notes. These meanings are not Sync plan
approval and stay:

| Meaning | Where |
| --- | --- |
| The constitution's term "human approval", which Principle I redefines (FR-11), and its version history | `docs/docs/development/constitution.md` |
| "(human approval required)" on CLI lines, operating principle 2 and the "Approval checklist" of a pull request | `AGENTS.md` |
| ADR 0052's title and text about writes that need no approval, which the new ADR amends | `dev/adr/0052-*.md` |
| Infrahub's proposed change state `approved`, `BranchReviewKeptCause` `approved`, and the start outcome `skipped-approved-change-open` | `infrahub_sync/service/branch_review.py`, `infrahub_sync/product_store/models.py`, `infrahub_sync/product_store/store.py`, `frontend/src/domain/schedule*.ts` and their tests |
| The role request decision `approve` / `decline` and its state `approved` (spec 034) | `infrahub_sync/cli_accounts.py`, `infrahub_sync/service/account_actions.py`, `infrahub_sync/client/models.py`, `infrahub_sync/product_store/`, `frontend/src/features/accounts/RoleRequests.tsx`, `RoleDialog.tsx` and their tests |
| A person approving an agent's work, in agent tooling | `.specify/`, `.agents/`, `.claude/` |
| Records of earlier work. Accepted ADR bodies are records: an ADR whose approval part no longer holds carries "amended by ADR 0071" in its status line, and its body is unchanged | `dev/specs/` except this spec, `dev/adr/0037-*`, `0052-*`, `0056-*`, and the bodies of `dev/adr/0027-*`, `0029-*`, `0033-*`, `0036-*`, `0038-*`, `0046-*`, `0050-*`, `0057-*`, `0066-*` and their summaries in `dev/adr/README.md`, `docs/versioned_docs/` (V2), `changelog/`, `CHANGELOG.md`, `docs/docs/release-notes/` |

- **Decision**: the final check (Task 9) runs `git grep -niE approv` with the record paths
  excluded and reviews each remaining file against this table. Anything not in the table is
  removed.
- **Rationale**: a fixed list of allowed lines would be long and fragile. Meanings are stable.
- **Alternatives considered**: edit the active specs 017 to 034 as well. Rejected: they record
  what was built at the time, like the archived specs. The design excluded only
  `dev/specs/archive/` because it did not consider the specs that are not archived yet.

## R3 — Frontend API types without Docker

- **Decision**: dump the OpenAPI document in-process, from an application built with every
  optional router, the way `_application` in `tests/service/test_worker_route_boundary.py` builds
  it (a `RunService`, a `StoreAccountResolver`, a `ScheduleService` and `ConfigurationRoutes` over
  a temporary local product projection). Write `application.openapi()` to a JSON file in the
  scratch folder and run
  `pnpm --dir frontend exec openapi-typescript <file> --output src/api/types.generated.ts`.
  Before any change, run the same steps on the unchanged branch and compare the result with the
  committed `types.generated.ts`. Use the method only if the two files are the same, or if
  every difference is explained (for example a schema of a router that the dump leaves out).
- **Rationale**: the Docker engine on the development machine does not answer, so the service
  cannot be started in Compose. `openapi-typescript` accepts a file path. The generated file
  matches what `codegen:openapi` writes from a running service.
- **Alternatives considered**: edit `types.generated.ts` by hand, as PR #466 had to. Rejected:
  this change removes several schemas, and a hand edit can leave a schema behind.
- **Check on the unchanged branch (T002)**: the dump script is
  `/private/tmp/claude-503/s/446367286603/scratchpad/035/dump_openapi.py`, outside the repository.
  It takes no arguments and runs from the repository root.
  - With the worktree's Python 3.11 environment, the generated file differs from the committed
    `types.generated.ts` only in two HTTP status descriptions: 70 `Unprocessable Entity` where the
    committed file has `Unprocessable Content`, and 2 `Request Entity Too Large` where it has
    `Content Too Large`. FastAPI takes these descriptions from Python's `http.HTTPStatus`, and
    Python 3.13 renamed both phrases. The service image (`development/Dockerfile`) runs Python
    3.13, so the committed file was generated by Python 3.13.
  - With Python 3.13, the generated file is byte for byte the same as the committed file, before
    and after formatting with biome. The `Permission` union has no `approve` value in either file,
    so the hand edit of PR #466 matches what the application generates.
  - Result: the method is accepted for T033, run with Python 3.13 in an environment outside the
    worktree, so the worktree's `.venv` stays unchanged:
    `UV_PROJECT_ENVIRONMENT=<scratch>/venv313 uv run --python 3.13 --extra dev --extra prefect --extra service python <scratch>/dump_openapi.py > <scratch>/openapi.json`,
    then `pnpm --dir frontend exec openapi-typescript <scratch>/openapi.json --output src/api/types.generated.ts`.

## R4 — Evidence that cannot be collected on this machine

- **Decision**: run the SQLite store tests and the unit tier. If the PostgreSQL legs
  (`tests/product_store/test_postgresql_isolation.py` and the PostgreSQL parametrisations) cannot
  run because Docker hangs, record them as missing evidence in the implementation report. Do not
  report them as passed.
- **Rationale**: the column check of R1 runs for both databases. The PostgreSQL leg must be run
  before the pull request merges.

## R5 — Branch and base

- **Decision**: the work is on `035-remove-plan-approval`, cut from `034-delegate-account-roles`
  (PR #466) at `d49639440`. After #466 merges into `feature/v3-develop`, the branch is rebased
  onto `feature/v3-develop` (or merged with it) before a pull request is opened.
- **Rationale**: the design asks to start after #466 merges, so that the conflicts in the same
  files are resolved once. Starting from the PR branch gives the same files now. The only cost is
  following later commits of #466.
- **Alternatives considered**: wait for the merge. Rejected because the user asked to start now.

## R6 — Line numbers in the source plan

- **Decision**: every task locates code by content (a function, a literal, a refusal code), not by
  the line numbers of the source plan.
- **Rationale**: the source plan was written against `feature/v3-develop`. This branch includes
  PR #466, which moved code in `service.py`, `models.py` and `store.py`.

## R7 — Version of the constitution

- **Decision**: raise the constitution to the next major version of the one on the branch when
  Task 1 runs: 3.0.0, from 2.3.0. After the merge of `feature/v3-develop` (PR #465, records 0067
  and 0069), which set 3.0.0 for its own amendments, the version is 4.0.0, last amended 2026-12-08.
- **Rationale**: the design and the product owner's approval say 2.0.0 because the design was
  written against `feature/v3-develop`, where the constitution is 1.5.0. PR #463
  (`feat/adapter-runtime-and-browser-session`), which this branch includes, raised it to 2.3.0.
  What the product owner approved is a major version for the redefinition of Principle I and its
  wording; the number follows from the base.
- **Resolved open point**: the Git-only adapters (PR #465) also raised the constitution to 3.0.0
  and merged first, so this branch takes the next major version, 4.0.0. The constitution has no
  history block; ADR 0067, ADR 0069 and ADR 0071 record each amendment.
