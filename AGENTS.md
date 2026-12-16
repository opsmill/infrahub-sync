# AGENTS.md

`infrahub-sync` reads data from a source system (NetBox, Nautobot, ACI and others) and writes it
to Infrahub. Teams register a sync configuration with the Sync API, review a plan of the
changes, and apply that plan; a worker runs each stage. Because `sync`, `apply` and a resume
write to a live system of record, the safe, read-only path is the default everywhere in this
repository.

## Tech Stack

- Python 3.11–3.13 (3.10 is not supported), packaged with uv. Typer CLI, a FastAPI service (the
  Sync API), Prefect for the workers, SQLAlchemy with PostgreSQL (`psycopg`) for the product
  store, `diffsync` for comparison, `structlog` for logging, Invoke for tasks.
- The former private `opsmill/prefect-extras` Git dependency is vendored at
  `opsmill_prefect_extras/` (frozen; see its `VENDORED.md`), so no special repository access
  is required.
- Web interface: React, TanStack Router and Query, Tailwind, built with Vite and pnpm
  (`frontend/`).
- Docs: Docusaurus, built with pnpm (`docs/`).
- Quality gates: Ruff, Pylint, ty, rumdl, yamllint, pytest.

## File Structure

| Path | Holds |
|------|-------|
| `infrahub_sync/` | The Sync package: CLI, Sync API service and worker, plans, product store, the Infrahub adapter, the Potenda engine |
| `frontend/` | The web interface |
| `tests/` | Unit tests (offline default) and the opt-in live tiers |
| `examples/` | Example sync configurations and a custom adapter |
| `tasks/` | Invoke tasks |
| `development/` | The local development stack (`development/docker-compose.yml`) |
| `docs/` | The published user documentation |
| `dev/` | Developer reference: knowledge, guides, guidelines, ADRs, specs, constitution |
| `.agents/` | Skills, commands and rules for coding agents (`.claude/` holds symbolic links to them) |

[`dev/knowledge/repository-tour.md`](dev/knowledge/repository-tour.md) is the canonical
inventory of `infrahub_sync/`: every current package, and which code is registered V3
execution, development-only or historical. Read it rather than inferring the layout.

## Setup

```bash
uv sync --extra dev --extra prefect --extra service
```

## Required Development Workflow

Run the setup command, then run these commands in order before
committing:

```bash
uv run invoke format
uv run invoke lint
```

`invoke lint` runs rumdl → ruff → pylint → yamllint → ty, and stops after the first gate
failure. The Pylint leg captures Pylint's JSON report and fails on any diagnostic. The Pylint gate and the
archive exclusions that keep `rumdl fmt` away from incompatible historical artifacts are
documented in [`dev/knowledge/quality-gates.md`](dev/knowledge/quality-gates.md).
`invoke lint` does not run Ruff over `tests/`, but CI does: also run `uv run ruff check .`.

The `prefect` extra is not optional for development: without it `ty` cannot resolve
`infrahub_sync/orchestration/`'s imports and `tests/orchestration/test_flow.py` skips
itself whole. The `service` extra is required too; otherwise `ty` cannot resolve the Sync
service's FastAPI and Prefect imports. CI also runs a base-install job on Python 3.11 that keeps
the Prefect-free guarantee honest; without the service runtimes, `invoke tests.tests-unit` does
not collect `tests/service`.

**CLI sanity after changes:**

```bash
uv run infrahub-sync --help
uv run infrahub-sync configs --help
uv run infrahub-sync runs --help
```

**Docs** (only if user-facing changes):

```bash
uv run invoke docs.generate
uv run invoke docs.docusaurus
```

**Policy:**

- New or changed code is Ruff-clean and typed where touched (docstrings, specific exceptions).
- The codebase is clean under ty with no `[[tool.ty.overrides]]` blocks in `pyproject.toml`. Don't reintroduce overrides to mask type errors — fix the underlying issue, or use a targeted `# ty: ignore[<rule>]` with a short TODO at the call site. Run `uv run ty check .` (the frozen vendored upstream tests are excluded via `[tool.ty.src]` in `pyproject.toml`; the vendored sync configuration itself stays checked).
- While you work, run only the tests that cover your change. Run the full unit tier once, at a checkpoint such as a finished change or a pull request. See [Tests](#tests).

## Commands

### Tests

Run tests in proportion to the change:

- While you work, run only the test files you added or changed and the test directories of the
  modules you touched, for example `uv run pytest tests/<directory>/test_<module>.py`. Do not run the
  full tier after each step, and do not ask a subagent to run it for each chunk of work.
- Run the full offline unit tier once at a checkpoint: before you commit a finished change, before a
  risky step, and before you open a pull request. Run it when no other agent is running tests. It
  collects about 14,500 tests. CI runs it again on every pull request.

```bash
uv run invoke tests.tests-unit
```

A bare `pytest` command runs only the offline tests: `addopts` in `pyproject.toml` holds the marker
expression of `invoke tests.tests-unit`. A `-m` on the command line replaces that expression. So
`uv run pytest -m integration`, `invoke tests.tests-integration` and `invoke tests.all` send
requests, including write requests, to whichever development stack answers on the default ports.
The live tiers and their settings are in
[`dev/guidelines/testing-tiers.md`](dev/guidelines/testing-tiers.md). The `from-netbox`
example check is one of them: it needs a local NetBox with the pinned `demo` dataset, the
development stack and the schema library
([the `from-netbox` example check](dev/guidelines/testing-tiers.md#the-from-netbox-example-check)).

### Development stack and tasks

`uv run invoke --list` lists every task; `format` and `lint` are the only top-level ones.
`dev.start` (presets `sync`, `infrahub`, `preview`, `demo`) starts the stack in
`development/docker-compose.yml`; `dev.demo` also installs the `netbox` adapter from
`opsmill/infrahub-sync-adapters` at a pinned commit, which needs network access. `netbox.*`
manages a disposable local NetBox.

Run `uv run invoke adapters.provided-libraries` after a change of `uv.lock` or of the version in
`pyproject.toml`: it writes `infrahub_sync/provided_libraries.json`, which an adapter install
checks the adapter's locked libraries against. A Dependabot pull request of the `pip` ecosystem
changes `pyproject.toml`, `uv.lock` or both, and no workflow refreshes the files that depend on
them. Check out its branch, run `uv lock` and `uv run invoke adapters.provided-libraries`, in
this order, and commit the changed files to the branch. Do it last, before the merge: a rebase or
a recreation of the pull request by Dependabot replaces the commits on its branch.
`trigger-push-stable.yml` and `update-infrahub-sdk.yml` run the task themselves.

### Documentation

Update `docs/` for any user-visible change (flags, configuration keys, adapters). Keep examples
minimal, accurate and redacted. Use the terms in
[`dev/guidelines/documentation-vocabulary.md`](dev/guidelines/documentation-vocabulary.md) on
every documentation page. Run `cd docs && pnpm install --frozen-lockfile` once (`pnpm`
must be on your `PATH`, for example through Corepack). Lint Markdown and MDX with
`uv run rumdl check .`, and fix with `uv run rumdl fmt .`. `npm audit` in `docs/` may flag
vulnerabilities in development-only packages; they do not affect the Python package.

### CLI commands and who may run them

`plan`, `sync`, `apply` and `runs resume` need a running Sync API and its destination; `verify`
needs the Sync API and connects to the destination. Each command's flags are in `--help` and
[`docs/docs/reference/cli.mdx`](docs/docs/reference/cli.mdx); the roles are in
[`docs/docs/deploy/security/accounts.mdx`](docs/docs/deploy/security/accounts.mdx#built-in-roles).

Every signed-in account except `worker`, with or without a role, views everything except secret
values, other accounts, role requests and adapter sources, and runs syncs: `plan`, `verify`,
`sync`, `apply`, `runs resume` and `runs cancel` on the runs of every account, and every `schedules`
command. Viewing other accounts and role requests needs Account Manager or an administrator; viewing
adapter sources needs an administrator. Four roles add management:

| Role | Commands it adds |
|------|------------------|
| Configuration Manager | `configs` register and add a version |
| Adapter Manager | `adapters install` |
| Credential Manager | `credentials create`, `set`, `describe`, `delete` |
| Account Manager | `accounts` (ordinary accounts only) and `accounts roles` / `grant-role` / `revoke-role` / `role-requests` |

Only an administrator decides role requests (`accounts decide-role-request`, and not on a request
they made or on their own account), completes a credential handoff (`accounts handoff`), sets the
administrator level (`accounts set-level`, `accounts create --administrator`), removes an adapter
version (`adapters remove`) and manages adapter sources (`adapters sources`). An Account Manager
acts only on an account that is not an administrator, not their own, and whose roles grant nothing
they lack; a change to a role they do not hold becomes a pending request. The `admin` account
defined by the environment cannot be changed, except by `accounts unlock`.

Read-only and safe at any time: `configs` inspection, `runs list` / `show` / `plan` / `results` /
`artifacts`, `whoami`, `login` / `logout`, `adapters list` / `show` / `history`,
`adapters install --check`, `adapters sources list` / `show` (administrator only),
`credentials list` / `show`, and
`demo prepare netbox` (it prepares the NetBox demo, can run again, and never plans or applies).
`diff` is a hidden, deprecated alias of `plan`. No command prints a stored credential or an
adapter-source token; `tokens create` prints an API token once. `INFRAHUB_SYNC_API_TOKEN`, when
set and not empty, takes precedence over the saved session.

The commands that write, delete or cannot be reversed are listed under
[Ask first](#ask-first).

## Coding Standards

- Prefer explicit types on new or changed code; public functions and classes get concise
  docstrings. Raise specific exceptions; avoid broad `except Exception:`.
- Favor operations that are safe to re-run. Handle timeouts, authentication failures, empty pages
  and network errors explicitly.
- Pylint passes on a clean checkout and is a failing CI step: fix every finding you introduce.
- Create a module's logger with `structlog.get_logger(__name__)`, not `logging.getLogger`.
  `infrahub_sync/log.py` delivers every event through standard `logging`, so levels, handlers,
  the Prefect run log and `caplog` apply to it. In a test, read records through `caplog`;
  `structlog.testing.capture_logs` does not exercise that delivery. Include context (request IDs,
  endpoints, object counts), never secrets.
- CLI: predictable, idempotent commands with clear validation and errors; explicit flags rather
  than implicit behavior.
- Sync configurations: YAML keys `name`, `source`, `destination` and an optional `order`. When
  `order` is omitted, infrahub-sync computes a write order from schema references. Example
  defaults often target `localhost`.
- Web interface: name the account where it explains who acted (the signed-in account, the account
  that started a run or registered a version). Show the name the Sync API returns, including
  `Deleted account <short identifier>`; never show an account identifier.
- Tests: unit tests for `utils` and adapter edge cases (timeouts, 401/403, empty pages);
  parametrized tests rather than loops for configuration parsing; network and integration tests
  opt-in (`-m integration`); each test atomic and single-purpose. The rules are in
  [`dev/guidelines/testing.md`](dev/guidelines/testing.md).

### Adapters

- `infrahub` is still a module of the Sync package (`infrahub_sync/adapters/`), until it moves to the adapters repository. It has no adapter version, and its name is reserved. A destination is Infrahub or an installed adapter whose declaration has the role `destination` (Peering Manager); only Infrahub has branches.
- The maintained source adapters live in [`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters), one project for each under `adapters/<name>/` of that repository: `aci`, `djangorestapi`, `genericrestapi`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync` and `webex`. This repository holds none of them. An Adapter Manager or an administrator installs a project from an adapter source, a Git repository, at a tag or a commit; the Sync API stores its source, the sync workers install it, and a run loads the active version of the adapter that its configuration uses. A run whose source is `genericrestapi` needs an installed version too. The list of maintained adapters (`infrahub_sync/maintained_adapters.json`) names a tag and a commit for each of those adapters except `ipfabricsync` (see [RELEASING.md](RELEASING.md#releasing-sync-with-the-list-of-maintained-adapters)). A start installs none of them in a new deployment; it replaces an active version installed from that repository when the version cannot run under the release. `uv run invoke tests.tests-maintained-adapters` checks the list against GitHub and PyPI.
- A sync configuration names its source adapter by `source.name` only. A source whose adapter has no registered version is refused with the finding `missing-adapter`, and a sync configuration that sets `source.adapter` with `adapter-override-not-supported`.
- A new source adapter is a project of its own in that repository, never a module of the Sync package ([ADR 0067](dev/adr/0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md), [ADR 0069](dev/adr/0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md)). Follow [`dev/guides/adding-an-adapter.md`](dev/guides/adding-an-adapter.md). An adapter provides a read-only `diff` pathway, validated before `sync` is enabled. Its unit tests live in its project.

## Boundaries

### Always do

- Run the [Required Development Workflow](#required-development-workflow) before you commit.
- Make the smallest change that does the task, match the existing patterns of the CLI, adapters
  and examples, and keep large refactors out of a pull request that changes behavior.
- Prefer the read-only path: `configs` inspection, `runs plan` and `plan` before any write.
- Read [`dev/guidelines/secret-redaction.md`](dev/guidelines/secret-redaction.md) before you add a
  failure path that crosses a process boundary.
- Before a command that can select a live test, check which checkout started the running stack
  (`docker ps --format '{{.Names}} {{.Label "com.docker.compose.project.working_dir"}}'`): the
  default Compose project name, `infrahub-sync-dev`, is the same in every checkout. Run the smoke
  suite only through `uv run invoke dev.smoke`.
- Add a news fragment under `changelog/` to every pull request (see [Changelog](#changelog)).

### Ask first

These commands write to a live system, delete, or cannot be reversed. Run them only on an explicit
instruction, against confirmed targets, with a person's approval:

- `sync` (plans and writes in one run; asks to confirm the destination branch, and needs `--yes`
  when standard input is not a terminal), `apply` (applies a reviewed plan by its checksum) and
  `runs resume` (applies the rest of an interrupted run's saved plan, after a `verify` that
  passed).
- `runs cancel`: cancelling a write can leave an ambiguous outcome.
- `schedules` that write (a `sync` schedule).
- `adapters install` (makes the version active for every configuration; there is no command that
  activates an earlier version), `adapters remove` (a later `verify`, `apply` or `runs resume` of
  a saved plan of that version is refused) and `adapters sources create` / `set-token` / `delete`.
- `credentials delete` and `accounts delete`: neither can be reversed.
- `accounts decide-role-request` and `accounts handoff`.
- A live test tier (`-m integration`, `tests.tests-integration`, `tests.all`) against a stack you
  did not start.

### Never do

- Commit, print, log or guess a secret. Credentials come from environment variables, a secret
  manager, or the stored credentials of the Sync API: a sync configuration names one with
  `credential: <name>` and never holds a value. A Configuration Manager chooses where the worker
  sends a stored credential, so that role is trusted with every stored credential. Example
  configurations stay authentic but sanitized.
- Edit `CHANGELOG.md`, bump the version in `pyproject.toml` or create a tag yourself (see
  [Changelog](#changelog)).
- Force-push a shared branch, or amend a commit to hide a pre-commit fix: add a follow-up commit.
- Reintroduce `[[tool.ty.overrides]]` blocks.
- Hand-edit generated code: regenerate it from its YAML source.

## Changelog

Every pull request adds a news fragment under `changelog/`, including pull requests into
`feature/v3-develop`; reviewers check for it, because the workflow that enforces it is disabled.
Create one with `uv run --extra dev towncrier create -c "Short description." <id>.<type>.md`, as a
direct child of `changelog/`, with one of the seven types in `[tool.towncrier]` (`+short-slug` as
the id when there is no issue). Label a pull request `ci/skip-changelog` when it needs no entry.
Versions, tags and `CHANGELOG.md` are never edited by hand: the release workflow produces them.
The procedure, the release-intent labels and the image publishing are in
[`dev/guidelines/changelog.md`](dev/guidelines/changelog.md) and [RELEASING.md](RELEASING.md).

## Git and PR Process

- Commit subject: imperative "what changed." Rationale goes in the PR body.
- PR body: problem/tension and solution in one to two short paragraphs; a minimal before/after snippet; any user-visible changes (CLI flags, config keys).
- Apply exactly one `changes/*` release-intent label to a pull request into `main`.
- Agents must identify themselves with the attribution their harness provides, such as a `Co-Authored-By:` trailer naming the model, or `🤖 Generated with Copilot`.
- Avoid collisions with live migrations or active syncs; coordinate through pull requests.

**Approval checklist:**

- [ ] Format and lint clean on changed areas.
- [ ] `uv run ty check .` exits 0; new code typed.
- [ ] CLI behaviors validated (`--help`, `configs --help`, `runs --help`).
- [ ] Docs updated if flags or config changed.
- [ ] News fragment added under `changelog/`, or `ci/skip-changelog` applied.
- [ ] Error handling uses specific exception types and clear messages.

## Navigation

| Question | Location |
|----------|----------|
| How does the system work? | [`dev/knowledge/`](dev/knowledge/index.md) |
| How do I do X? | [`dev/guides/`](dev/guides/index.md) |
| How should I write code and tests? | [`dev/guidelines/`](dev/guidelines/index.md) |
| Why was this decided? | [`dev/adr/`](dev/adr/README.md) |
| What are we building? | `dev/specs/` (see below) |
| Which principles govern? | [`dev/constitution.md`](dev/constitution.md); where this file or the docs disagree with it, the constitution governs |
| What do users read? | `docs/docs/` |
| Which skills and commands are available? | `.agents/skills/`, `.agents/commands/` |

The direct Prefect flow is retired in 3.0: it refuses every request, and a plan through Prefect
is a registered run that the Sync API starts. `run_remote_request`, its former entry point, has
no caller in a deployment. See
[`dev/knowledge/execution-surface.md`](dev/knowledge/execution-surface.md) and
[`dev/knowledge/orchestration-prefect.md`](dev/knowledge/orchestration-prefect.md).

<!-- SPECKIT START -->
Specs live under `dev/specs/`, one directory per spec. Read a spec's `plan.md` for its technologies,
project structure, and shell commands. Completed specs are archived under `dev/specs/archive/`; their
durable output lives in `dev/knowledge/`, `dev/guidelines/`,
`dev/guides/`, and `dev/adr/`.
<!-- SPECKIT END -->

## Platform-Specific Notes

This file (`AGENTS.md`) is the single source of truth. Platform-specific files point here and contain only overrides:

- `CLAUDE.md` imports this file with `@AGENTS.md` and holds nothing else.
- `.github/copilot-instructions.md` is a symbolic link to this file, so it always has the same content.
- `.specify/memory/constitution.md` is a symbolic link to `dev/constitution.md`.
- The spec-kit managed block (between the `SPECKIT` markers) lives in this file;
  `.specify/extensions/agent-context/agent-context-config.yml` names this file as its target. The
  `speckit.agent-context.update` hook rewrites the block to point at the newest plan.

A platform file that copies text instead must include the "Required Development Workflow" block and the "Approval checklist" verbatim.
