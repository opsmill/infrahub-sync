---
title: Project constitution
---

## Project constitution

`infrahub-sync` synchronizes data between infrastructure sources and destinations
(Infrahub, NetBox, Nautobot, ACI, Prometheus, and others) through per-system adapters
and a core sync engine. Because `sync` and `apply` can write to a live system of record,
the principles below put safety, reproducibility, and connector consistency ahead of speed.

### Core principles

<!-- vale Infrahub.sentence-case = NO -->

#### I. Read-only and dry-run by default

The non-mutating path is the default path, and applying changes is always a deliberate act.

- `configs` inspection, `runs plan`, and `plan` are non-applying and MUST stay safe to run
  at any time, against any environment, without approval.
- `sync` and `apply` mutate a destination system and MUST require explicit user instruction,
  confirmed target servers, and human approval. They MUST NOT run as an implicit side
  effect of another command. When a person starts the write, the human approval is:
    - For `apply` and `runs resume`, the checksum of the plan that the person reviewed, which
      they give with `--expected-checksum`. The write applies only the plan with that checksum.
    - For a `sync`, the interactive confirmation, or `--yes`.
- A schedule is the first of two cases in which a write runs with no person present: the
  schedule starts `sync`. Creating the schedule
  is the explicit user instruction, and its configuration version names the target servers. The
  human approval is one of:
    - The merge, in Infrahub, of the proposed change that the scheduled run opens, when the run
      writes to a review branch that `infrahub-sync` created for it. Nothing reaches the default
      branch before that merge.
    - The creation of the schedule, when the schedule writes to the default branch. That write
      target MUST be an explicit choice in the request (`--write-to-default-branch`).
- Automatic resume is the second case in which a write runs with no person present: after the
  worker of an `apply`, a `sync` or a resume disappeared, the Sync API resumes that run's saved
  plan by itself. It applies only to an execution that Prefect reports as crashed, or whose
  worker stopped sending heartbeats, and only when the Sync API ran with
  `INFRAHUB_SYNC_AUTOMATIC_RESUME` on at the time of the interruption. It applies only to a run
  that `runs resume` would accept: a run with a saved plan, so not a `sync` whose worker
  disappeared before it saved its plan, and not a scheduled run that writes to a review branch.
    - The explicit user instruction is the interrupted run's own write, which a person or a
      schedule started, together with the site's setting, which an operator turned on.
    - The target servers are those of the run's saved plan. A resume never reads the source and
      never creates a new plan.
    - The human approval is the interrupted run's own write, which a person or a schedule
      started with the approval that this principle requires for it.
- A `plan` SHOULD precede a `sync`: surface what would change before changing it.
- New mutating behavior MUST ship behind explicit flags, never as implicit defaults.

**Rationale:** A sync writes to infrastructure systems of record. Making the safe path the
default path — and every destructive action a reviewed choice — is what prevents an accidental
command from rewriting production data. Infrahub Sync keeps no approval record of its own: the
checksum of the reviewed plan, the confirmation of a `sync`, the creation of a schedule and the
merge of a proposed change in Infrahub are the human approvals
([ADR 0071](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0071-plan-approval-is-removed.md)).

#### II. Sync idempotency and safety

A sync reconciles a source into a destination, and reconciliation MUST be safe to re-run.

- Re-running `sync` on an already-converged source → destination MUST produce no spurious
  changes (idempotent).
- Operations MUST handle timeouts, authentication failures (401/403), rate limits, empty
  pages, and pagination explicitly — never crash opaquely or silently skip records.
- Partial failures MUST be surfaced clearly; the destination MUST NOT be left in an
  ambiguous state without the user being told.
- Favor operations that can be retried without compounding their effect.

**Rationale:** Syncs run repeatedly and over unreliable networks. Idempotency and explicit
error handling are what prevent duplicate objects, silent data loss, and corruption of the
destination system of record.

#### III. Adapter symmetry and pattern consistency

Adapters are the primary extension point; every connector MUST honor the same contract.

- A maintained adapter, the Infrahub destination adapter and `genericrestapi` included, MUST
  live in its own project in
  [`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters) and is
  installed from Git. Until an adapter is moved to that repository, it stays in
  `infrahub_sync/adapters/`.
- The Sync package and the Sync image MUST NOT carry an adapter.
- An adapter MUST follow the existing adapter patterns rather than inventing new structure.
- It MUST provide a `diff` pathway before `sync` is enabled.
- It MUST ship a connection configuration schema and a sanitized example under `examples/`.
- It MUST document required environment variables and expected error cases, and add a page
  under `docs/docs/integrations/`.
- `diff` / `sync` / `apply` MUST flow through the core sync engine (`potenda`);
  no ad-hoc per-adapter sync logic that bypasses it.

**Rationale:** Consistent adapters keep the CLI predictable, make each new connector
reviewable against a known shape, and guarantee a read-only pathway exists before any
write path is exposed. A project for each adapter lets an adapter be released without a
release of Sync. The maintained adapters share one uv workspace, so an adapter that builds on
another one, such as `genericrestapi`, takes it as a workspace member
([ADR 0069](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)).

#### IV. Type safety and explicit contracts

The type system enforces correctness at the boundaries where data crosses systems.

- New or changed code MUST carry explicit type hints; public functions and classes get
  concise docstrings.
- Use modern syntax — `str | None` over `Optional[str]`.
- The codebase MUST stay clean under `ty` with no `[[tool.ty.overrides]]` blocks in
  `pyproject.toml`. Do not reintroduce overrides to mask errors — fix the underlying issue,
  or use a targeted `# ty: ignore[<rule>]` with a short TODO at the call site.
- Raise specific exceptions; a broad `except Exception:` is prohibited in touched code.

**Rationale:** Explicit types and narrow exceptions catch integration mistakes — wrong field
shapes, missing data, unhandled API errors — before they reach a live system, and they keep
adapters self-documenting.

#### V. Test discipline

Features and fixes ship with tests at the right level, written alongside the change — not deferred.

- Add unit tests for `utils` and adapter edge cases: timeouts, 401/403, empty pages, pagination.
- Prefer parametrized tests over loops for configuration parsing and adapter variants.
- Mark network/integration tests opt-in (for example, `-m integration`); they MAY require running servers.
- Tests MUST be atomic and single-purpose.
- During development, run the tests that cover the change: the test files added or changed and the
  test directories of the modules touched. The full offline unit tier
  (`uv run invoke tests.tests-unit`) runs at checkpoints, not after each step, and MUST pass before a
  change is merged; CI runs it on every pull request.

**Rationale:** Adapters touch many external APIs with brittle edge cases. Tests at the
boundary are the cheapest place to catch auth, pagination, and empty-response bugs — long
before a sync hits production.

#### VI. Security, secrets, and input boundaries

Security is enforced at the boundary, and secrets never leak.

- Credentials MUST come from environment variables, a secret manager, or the stored credentials
  of the Sync API — never committed, printed, or logged.
- The Sync API MAY store the credentials of sources and destinations in its database. Each value
  MUST be encrypted with a key that only the Sync API holds (except for the default key of the Compose file, see the exception below). The Sync API MUST release a value
  only through the worker route that releases the values of a run in progress, or to a sync worker
  that holds an active claim of a destination check job that an account holding manage-configurations
  started; the release
  is bound to the proof of that claim and is limited to the credential that the destination of the
  checked package names. A value is released only to the `worker` account. A value MUST NOT appear
  in any other response, CLI output, web page, log or record (amended to 4.1.0 on 2026-12-08 by the
  product owner; see
  [ADR 0072](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0072-destination-adapters-read-their-schema-through-a-class-method.md)).
- Exception for API tokens: Sync MAY display the value of an API token once, to the account
  that created it, in the answer to its creation, and nowhere else.
- Exception for the Compose file: the root `docker-compose.yml` MAY give a fixed default to a
  credential that only its own services use between themselves, on the deployment's own network,
  when none of those services publishes a port. It MAY also give a fixed default to the password and the
  API token of the `admin` account, the token of the `worker` account and the key that encrypts
  stored credentials, so that a trial starts with no settings (amended to 4.2.0 on 2026-12-16 by the
  product owner). The file and the operator documentation MUST state each default and say to
  replace it for a deployment that holds real data; the installation page MUST warn that these
  defaults are public. A credential of a source or destination system MUST NOT have a default
  value. See
  [ADR 0059](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0059-the-compose-file-defaults-its-internal-credentials.md).
- Exception for the access tokens of adapter sources: the Sync API MAY store the access token of an adapter
  source, with the address of that source. The token MUST be encrypted with the key that encrypts stored
  credentials. The token MUST NOT leave the Sync API: the Sync API uses it only in its own fetch of the
  stored address, during an install. A token MUST NOT appear in any response, CLI output, web page, log or
  record.
- Package indexes: the Sync API does not store the user names and passwords of package indexes. The
  deployment gives the package index settings to the sync workers, and the same settings to the Sync API,
  which installs the Infrahub adapter: the index address, the additional indexes, the optional `.netrc` file and
  the proxy variables (decided by the product owner on 2026-12-07). The documented default is a public index, or a mirror or proxy that authenticates by
  network. A password MAY be given in a `.netrc` secret; the documentation MUST state that any installed
  adapter can read it. See
  [ADR 0067](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md).
- Never print or guess secrets; tracebacks and structured logs MUST NOT contain credentials.
- Example configurations MUST be authentic but sanitized. They MUST NOT contain real tokens or
  internal hostnames; use placeholder values instead.
- Treat external input (API responses) defensively and validate it; error messages MUST NOT
  leak internal details.

**Rationale:** `infrahub-sync` holds credentials for multiple systems of record. A single
leaked token or logged secret is a cross-system breach, so secret hygiene is non-negotiable.

#### VII. Simplicity and maintainability

Prefer the simplest solution that works and matches the patterns already in the codebase.

- Build only what the current task needs. Do not add an abstraction for a possible future
  need; a new abstraction needs at least two real callers.
- New dependencies MUST be justified.
- Generated code (the Python the internal generator produces from YAML configurations) MUST be
  regenerated from its YAML source, never hand-edited.
- Keep commits small and scoped; do not mix large refactors with behavior changes.

**Rationale:** A connector library accretes complexity quickly. Keeping each change small,
pattern-aligned, and dependency-light is what keeps the engine and adapters reviewable and
reversible.

<!-- vale Infrahub.sentence-case = YES -->

### Security and performance standards

#### Security requirements

- Credentials only via environment variables, a secret manager, or the stored credentials of the
  Sync API, which are encrypted in the Sync database and released only through the worker route of
  a run; no secrets in code, logs, tracebacks, or example configurations. The exceptions are the
  credential defaults of the root `docker-compose.yml` and the access tokens of adapter sources,
  which never leave the Sync API, that Principle VI allows.
- Default to read-only; the mutating `sync` and `apply` commands require the human approval that
  Principle I defines, and confirmed targets.
- Handle authentication failures (401/403) and authorization boundaries explicitly.

#### Performance and reliability standards

- Respect pagination and rate limits on every adapter; avoid unbounded fetches.
- Handle timeouts and transient network errors with clear, retryable behavior.
- Log object counts and endpoints for observability — never secrets.

### Development workflow and quality gates

#### Code quality gates

Run in order before committing; all code MUST pass these before merge:

```bash
uv sync --extra dev --extra prefect --extra service
uv run invoke format
uv run invoke lint   # rumdl → ruff → pylint → yamllint → ty
```

New code is Ruff-clean and typed where touched. `ty` MUST exit clean with no overrides.

#### Command-line sanity

After changes, verify the CLI still behaves:

```bash
uv run infrahub-sync --help
uv run infrahub-sync configs --help
uv run infrahub-sync runs --help
```

#### Logging

Use `structlog` for structured logging — never `print`. Include context (endpoints, object
counts, request IDs) but never secrets.

#### Documentation

User-visible changes (CLI flags, configuration keys, adapters) MUST update `docs/` in the same
change. Generate CLI docs with `uv run invoke docs.generate`; build the site with
`uv run invoke docs.docusaurus`; lint Markdown/MDX with `rumdl`. "Update later"
is not acceptable.

#### Git workflow

- Do not force-push shared branches; use follow-up commits rather than amending to hide fixes.
- Small, scoped, reversible commits; imperative subject line, rationale in the PR body.
- Apply exactly one release-intent label (`changes/major`, `changes/minor`, or `changes/patch`) to every normal pull request; generated `chore(release):` pull requests are exempt. See `RELEASING.md`.

### Governance

This constitution is the authoritative reference for development standards in the
`infrahub-sync` project. It supersedes informal practices and ad-hoc decisions.

- **Compliance:** All pull requests and reviews MUST verify adherence to these principles.
  Reviewers SHOULD reference principle numbers when flagging an issue (for example, "Principle I
  violation — `apply` runs without the checksum of the reviewed plan").
- **Amendments:** Changes require (1) a written proposal with rationale, (2) maintainer
  review and approval, (3) a migration plan when existing code or configuration is affected, and
  (4) a version increment per the scheme below.
- **Versioning:** This constitution carries its own semantic version, independent of the
  `infrahub-sync` package version.
    - **MAJOR:** Principle removal or redefinition, or a backward-incompatible governance change.
    - **MINOR:** A new principle or materially expanded guidance.
    - **PATCH:** Clarifications, wording fixes, and non-semantic refinements.
- **Runtime guidance:** Day-to-day standards live in `AGENTS.md` and `dev/`
  (guides, guidelines, and knowledge), with decision records in `dev/adr/`; this constitution
  sets the principles those documents
  implement. Where they appear to conflict, the constitution governs.

**Version**: 4.2.0 | **Ratified**: 2026-06-22 | **Last Amended**: 2026-12-16
