
# LLM Context Guide for `infrahub-sync`

`infrahub-sync` synchronizes data between infra sources and destinations (Infrahub, NetBox, Nautobot, etc.). It uses uv for packaging, a Typer CLI, and Invoke tasks for linting and docs. Examples live in `examples/`.

## Agent Operating Principles

1. **Plan → Ask → Act → Verify → Record** — plan briefly, ask for missing context, act with the smallest change, verify locally, then record with a concise commit or PR note.
2. **Default to read-only and dry runs** — prefer `configs` inspection, `runs plan`, and `plan` before `sync`. Write/apply only with explicit instruction and human approval.
3. **Be specific and reversible** — small, scoped commits. Don't mix large refactors with behavior changes in one PR.
4. **Match existing patterns** — keep CLI, adapters, examples, and directory structure consistent with the codebase.
5. **Idempotency and safety** — favor operations safe to re-run. Never print or guess secrets. Handle timeouts, auth, and network errors explicitly.

## Setup

Use Python 3.11–3.13 for the full development profile. The former private
`opsmill/prefect-extras` Git dependency is vendored at `opsmill_prefect_extras/`
(frozen; see its `VENDORED.md`), so no special repository access is required:

```bash
uv sync --extra dev --extra prefect --extra service
```

On Python 3.10, install the direct Prefect profile instead. The Sync service supports
Python 3.11–3.13 only:

```bash
uv sync --python 3.10 --extra dev --extra prefect
```

## Required Development Workflow

Run the setup command for your Python profile, then run these commands in order before
committing:

```bash
uv run invoke format
uv run invoke lint
```

`invoke lint` runs rumdl → ruff → pylint → yamllint → ty, and stops after the first gate
failure. The Pylint leg captures Pylint's JSON report and fails on any diagnostic. The Pylint gate and the
archive exclusions that keep `rumdl fmt` away from incompatible historical artifacts are
documented in [`development/knowledge/quality-gates.md`](docs/docs/development/knowledge/quality-gates.md).

The `prefect` extra is not optional for development: without it `ty` cannot resolve
`infrahub_sync/orchestration/`'s imports and `tests/orchestration/test_flow.py` skips
itself whole. On Python 3.11–3.13, the `service` extra is required too; otherwise `ty`
cannot resolve the Sync service's FastAPI and Prefect imports. On Python 3.10,
`invoke linter.lint-ty` and `invoke linter.lint-pylint` exclude `infrahub_sync/service` and
`infrahub_sync/testcontainers` (ty also excludes `tests/service` and `tests/testcontainers`),
matching CI's direct Prefect gate. CI also runs a base-install job that keeps the Prefect-free
guarantee honest.

**CLI sanity after changes:**

```bash
uv run infrahub-sync --help
uv run infrahub-sync configs --help
uv run infrahub-sync runs --help
```

The `from-netbox` example check is integration-backed. It needs a local NetBox with
the pinned `demo` dataset, the development stack, and the schema library. Follow
[The `from-netbox` example check](docs/docs/development/guidelines/testing-tiers.md#the-from-netbox-example-check).

**Docs** (only if user-facing changes — see [Documentation](#documentation)):

```bash
uv run invoke docs.generate
uv run invoke docs.docusaurus
```

**Policy:**

- New or changed code is Ruff-clean and typed where touched (docstrings, specific exceptions).
- The codebase is clean under ty with no `[[tool.ty.overrides]]` blocks in `pyproject.toml`. Don't reintroduce overrides to mask type errors — fix the underlying issue, or use a targeted `# ty: ignore[<rule>]` with a short TODO at the call site. Run `uv run ty check .` in the full Python 3.11–3.13 profile (the frozen vendored upstream tests are excluded via `[tool.ty.src]` in `pyproject.toml`; the vendored package itself stays checked). On Python 3.10, run `uv run ty check --exclude infrahub_sync/service --exclude tests/service --exclude infrahub_sync/testcontainers --exclude tests/testcontainers .`.
- If you add tests, run `uv run invoke tests.tests-unit`.

## Repository Structure

```text
infrahub-sync/
├─ infrahub_sync/                # Source
├─ adapters/                     # One project for each maintained source adapter
├─ examples/                     # Example sync configs and templates
├─ tasks/                        # Invoke task definitions
├─ docs/                         # Docusaurus (npm project)
├─ tests/                        # Unit and integration tests
├─ pyproject.toml                # uv + tool configs
└─ .github/workflows/            # CI
```

[`development/knowledge/repository-tour.md`](docs/docs/development/knowledge/repository-tour.md) is the
canonical inventory of `infrahub_sync/`. It maps every current package — the CLI and its HTTP
client, configuration admission, the service and worker, runtime schema, execution, plans,
product storage, adapters, registered adapter files and the adapter projects, cache, generator, orchestration, the Potenda engine, plugin loading
and dependency graphs — and separates registered V3 execution from development-only and
historical material. Read it rather than inferring the layout from the tree above.

Available adapters:

- `infrahub` and `genericrestapi` are part of the Sync package (`infrahub_sync/adapters/`), and have no adapter version. `infrahub` is the only destination; `genericrestapi` is a source that `peeringmanager` and `webex` subclass.
- The other maintained source adapters are projects under `adapters/<name>/`: `aci`, `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync` and `webex`. Each project has its own `pyproject.toml`, `uv.lock`, declaration (`infrahub-sync-adapter.json`) and tests. `infrahub-sync adapters build` turns a project into an adapter file, an Adapter Manager or an administrator registers the file through the Sync API, and a run loads the registered adapter version that its configuration uses. [`adapters/README.md`](adapters/README.md) is the recipe for a project.
- A package names its source adapter by `source.name` only. A source whose adapter has no registered version is refused with the finding `missing-adapter`, and a package that sets `source.adapter` with `adapter-override-not-supported`.

## CLI Commands

- Every command that reaches the Sync API needs a built-in role of the account, or an administrator. The roles are Viewer, Configuration Manager, Adapter Manager, Credential Manager, Planner, Approver, Applier and Account Manager; an account holds any combination, and each role acts on the runs and schedules of every account. Every signed-in account views adapters (`adapters list`, `show`, `history`, `build-status`); an account with no role can otherwise only use `whoami`, `login`, `logout`, `password` and `tokens`. The role of each operation is in [`guides/accounts.mdx`](docs/docs/guides/accounts.mdx#built-in-roles). Only an administrator lists events, decides role requests, completes a credential handoff, sets the administrator level, removes an adapter version and manages adapter sources.
- `infrahub-sync configs` — register and inspect configuration packages; registering and adding a version need Configuration Manager (safe).
- `infrahub-sync runs list` — list runs, newest first, optionally for one configuration or version (safe).
- `infrahub-sync runs show` / `runs plan` / `runs results` / `runs artifacts` — inspect one run, its saved plan, its results and its artifacts (safe).
- `infrahub-sync whoami` — check which account the API token or the saved session belongs to, whether it is an administrator, its `roles` and `permissions`, the roles that wait for a credential handoff (`handoff_required_for`), whether the Sync API requires an approved plan (`approval_required`), and whether it allows source builds (`source_builds`) (safe).
- `infrahub-sync login` / `logout` — sign in with an account name and a password read from a prompt or `--password-stdin`, and save the session for the Sync API address; sign out and remove the saved session. For every other command, `INFRAHUB_SYNC_API_TOKEN`, when set and not empty, takes precedence over the saved session (safe).
- `infrahub-sync password` — change the password of your own account; your other sessions end and your API tokens stay.
- `infrahub-sync tokens list` / `create` / `delete` — manage the API tokens of your own account; `create` prints the value once, and a deleted token is refused afterwards.
- `infrahub-sync accounts` — manage local accounts (`list`, `create`, `set-password`, `unlock`, `disable`, `enable`, `delete`, `tokens`, `delete-token`); needs Account Manager or an administrator. An Account Manager acts only on an account that is not an administrator, not their own, and whose roles grant nothing the Account Manager lacks; `set-level` and `create --administrator` need an administrator. The `admin` account defined by the environment cannot be changed, except by `accounts unlock`. `accounts delete` cannot be reversed (human approval required).
- `infrahub-sync accounts roles` / `grant-role` / `revoke-role` / `role-requests` — list the roles of an account, grant or revoke one, and list role requests; needs Account Manager or an administrator. An Account Manager's change applies at once only for a role they hold on another account; otherwise it becomes a pending request. `accounts decide-role-request` — approve or decline a pending request; needs an administrator who is neither the requester nor the account changed (human approval required). `accounts handoff` — set a new password that only the person knows, end every session and delete every API token, so that a grant refused with `account-handoff-required` can be sent again; needs an administrator (human approval required).
- `infrahub-sync credentials` — list and view stored credentials (`list`, `show`; safe), create or change one (`create`, `set`, `describe`), and delete one (`delete`); listing and viewing need Configuration Manager or Credential Manager, creating, changing and deleting need Credential Manager, the value is read from a prompt or from `--token-stdin` / `--password-stdin`, and no command prints a value. `credentials delete` is refused while the latest version of a configuration or a schedule that is not deleted names the credential, and it cannot be reversed (human approval required).
- `infrahub-sync adapters list` / `show` / `history` / `build-status` — list the adapters with their active versions; view one adapter with its versions and the configurations that are not valid, where `show --declaration` prints the declaration of a version; view the history of its installs and activations; view the state of a build job and the result of its install. every signed-in account can use them, with or without a role (safe).
- `infrahub-sync adapters build` — build the adapter file of an adapter project with the build code of a worker, on this computer, for a site with no network; reads the project with the rules of a source archive, installs the wheels of the project's `uv.lock` checked against their SHA-256 for the target of `--platform` and `--python-tag`, from `--index` (default the public Python Package Index) and each `--additional-index`; runs no code of the project and imports nothing; needs the program `uv` and no Sync API (safe).
- `infrahub-sync adapters install DIRECTORY` / `--file FILE` / `--source NAME --ref REFERENCE [--directory PATH]` — install an adapter version and make it active for every configuration; needs Adapter Manager. `DIRECTORY` sends an adapter project that a worker builds, `--file` sends a prebuilt adapter file, and `--source` has a worker build the project of an adapter source at a tag or a full commit SHA, from the root of the repository or from `--directory`. `infrahub` and `genericrestapi` are refused. The name of an adapter that the Sync image carries is refused, except from an adapter source of the OpsMill repository at a release tag, or from a prebuilt file with `--file FILE --allow-reserved-name`, which takes the origin of the file on trust and is recorded in the history. Sync verifies no signature of an adapter file (Sync API and human approval required). With `--check`, it validates the configurations against the version, builds nothing and changes nothing (safe).
- `infrahub-sync adapters activate NAME VERSION` — make a kept version of an adapter active for every configuration; needs Adapter Manager (Sync API and human approval required). With `--check`, it validates the configurations against the version and changes nothing (safe).
- `infrahub-sync adapters remove` — remove the file of a kept adapter version that is not active; needs an administrator, and cannot be reversed without the file or the adapter source (Sync API and human approval required).
- `infrahub-sync adapters sources list` / `show` — list the adapter sources, and view one with its address and whether a token is set; no command prints a token (safe). `adapters sources create`, `set-token` and `delete` — create an adapter source, change or remove its token, and delete it; need an administrator, and the token is read from a prompt or from `--token-stdin` (Sync API and human approval required).
- `infrahub-sync schedules` — create, change, pause, resume, delete and take over schedules; a `sync` schedule needs Applier and a `plan` schedule needs Planner (the `operation` field of the Sync API; `schedules create --plan-only` creates a `plan` schedule, `schedules change --plan-only` / `--plan-and-write` changes the operation, and `schedules list --plan-only` / `--plan-and-write` filters by it). Resuming, taking over or changing an active schedule makes the caller its owner. At each start, a schedule whose owner lacks the role is paused with the reason `permission-lost` (human approval required for write schedules).
- `infrahub-sync demo prepare netbox` — prepare a Sync service and an Infrahub for the NetBox demo import (the `from-netbox` configuration of `examples/netbox_to_infrahub/`): load the destination schema into Infrahub, create the import branch with `--branch`, and register the configuration with the addresses the worker uses. Needs the stored credentials `netbox-token` and `infrahub-token` (a Credential Manager or an administrator creates them), an Infrahub that holds no other schema, and `INFRAHUB_API_TOKEN`. Safe to run again; never plans or applies. `invoke dev.demo` runs it against the development stack.
- `infrahub-sync plan` — create a plan run and review its summary; needs Planner (Sync API required). `diff` is a hidden, deprecated alias.
- `infrahub-sync verify` — run every pre-write check of `apply` against the destination without writing; needs to reach the destination and does not approve the plan; needs Approver or Applier (Sync API required).
- `infrahub-sync approve` — record approval of a run's saved plan by checksum without writing, for a planned run or an interrupted run that can be resumed; required before `apply` or `runs resume` only when the Sync API sets `INFRAHUB_SYNC_REQUIRE_APPROVAL`; needs Approver, and an account can approve its own plan (Sync API and human approval required).
- `infrahub-sync sync` — perform synchronization; needs Applier; refused when the Sync API requires approval (Sync API and human approval required).
- `infrahub-sync apply` — apply a reviewed plan by checksum; needs Applier. A worker does not start a queued write whose sender lost Applier; a write already started finishes after a revocation (Sync API and human approval required).
- `infrahub-sync runs resume` — apply the rest of an interrupted run's saved plan by checksum, after a `verify` that passed; when the Sync API sets `INFRAHUB_SYNC_AUTOMATIC_RESUME`, it runs that `verify` and resume by itself after a worker disappeared, and `runs show` reports each automatic resume. A resume needs Applier; an automatic resume runs only while the account that sent the interrupted write holds Applier (Sync API and human approval required).
- `infrahub-sync runs cancel` — cancel a run's running stage, or withdraw a finished, unapplied plan; needs Planner for a plan stage or a finished plan, Approver or Applier for a verify stage, and Applier for a write stage; cancelling a write can leave an ambiguous outcome (human approval required).

## Configuration and Examples

- YAML config keys: `name`, `source`, `destination`, `order` (optional).
- `source` and `destination` specify adapter names and connection settings.
- `order` overrides the sync sequence of object types; when omitted, infrahub-sync computes
  a write order from schema references instead.
- Defaults often target `localhost`; adjust for real deployments.
- Credentials must come from environment variables, a secret manager, or the stored credentials of the Sync API. A configuration package names a stored credential in each adapter block with `credential: <name>` and never holds a value; the Sync API stores the value encrypted and releases it only to the `worker` account, for a run in progress. A Configuration Manager chooses which stored credential a package uses and where the worker sends it, so the role is trusted with the use of every stored credential. Never commit, print, or log secrets. Keep example configs authentic but sanitized.

## Code Standards

### Python (3.10–3.13)

- Prefer explicit types on new or changed code; public functions and classes get concise docstrings.
- Ruff: formatted and lint-clean. Honor `pyproject.toml`.
- Pylint: passes on a clean checkout and is a failing CI step; fix every finding you introduce.
  Details are in [`development/knowledge/quality-gates.md`](docs/docs/development/knowledge/quality-gates.md).
- ty: included in `uv run invoke lint`; do not increase the error count.
- Raise specific exceptions; avoid broad `except Exception:`.

### CLI and UX

- Predictable, idempotent commands with clear validation and errors.
- No secrets in logs or tracebacks.
- Prefer explicit flags over implicit behavior.

### Logging

- Use `structlog` for structured logging (not `print`). Include context (request IDs, endpoints, object counts) but never secrets.
- Create a module's logger with `structlog.get_logger(__name__)`, not `logging.getLogger`. `infrahub_sync/log.py` delivers every event through standard `logging`, so levels, handlers, the Prefect run log and `caplog` apply to it. In a test, read records through `caplog`; `structlog.testing.capture_logs` does not exercise that delivery.

### Sync frontend

- Name the account where it explains who acted: the signed-in account, the account that started a run, approved a plan or registered a version. Show the name the Sync API returns, including `Deleted account <short identifier>`; never show an account identifier.

## Testing

Add targeted tests for new features or bug fixes:

- Unit tests for `utils` and adapter edge cases (timeouts, 401/403, empty pages). The unit tests of a source adapter live in its project, under `adapters/<name>/tests/`; run them with `uv run --locked pytest` from the project directory. The unit tier of the root does not collect them.
- Parametrized tests for config parsing; prefer parametrization over loops.
- Mark network/integration tests opt-in (e.g. `-m integration`).
- Keep tests atomic and single-purpose.

```bash
uv run invoke tests.tests-unit
```

This runs the offline unit tier. The live tiers and their settings are in
[`development/guidelines/testing-tiers.md`](docs/docs/development/guidelines/testing-tiers.md).

A bare `pytest` command runs only the offline tests: `addopts` in `pyproject.toml` holds the marker
expression of `invoke tests.tests-unit`. A `-m` on the command line replaces that expression. So
`uv run pytest -m integration`, `invoke tests.tests-integration` and `invoke tests.all` send
requests, including write requests, to whichever development stack answers on the default ports.
The smoke tests skip, and `invoke dev.smoke` stops before it seeds, when the container that publishes
the Sync API port belongs to another Compose project than the one that `dev.smoke` names. The default
Compose project name is the same in every checkout (`infrahub-sync-dev`), so that check does not tell
a stack started from another checkout apart. Before a command that can select a live test:

- check which checkout started the running stack:
  `docker ps --format '{{.Names}} {{.Label "com.docker.compose.project.working_dir"}}'`;
- run the smoke suite only through `uv run invoke dev.smoke`.

## Documentation

- Update `docs/` for any user-visible changes (flags, config, adapters). Keep examples minimal, accurate, and redacted.
- Generate CLI docs: `uv run invoke docs.generate`
- Build site (run `cd docs && pnpm install --frozen-lockfile` once; `pnpm` must be on your `PATH`, for example through Corepack): `uv run invoke docs.docusaurus`
- Lint Markdown/MDX with `rumdl` (config in `pyproject.toml`; also via `uv run invoke docs.rumdl`):

```bash
uv run rumdl check .   # check
uv run rumdl fmt .     # fix
```

## Changelog

Release notes are written by contributors, not generated from PR titles. Every pull request must add a news fragment under `changelog/`, including pull requests into `feature/v3-develop`. The `changelog-check.yml` workflow that enforces this for `main` is disabled at present: its `pull_request` trigger is commented out, and a manual dispatch fails because it has no pull request to check. Reviewers check for the fragment.

Create one with towncrier, naming it after the issue or PR number:

```bash
uv run --extra dev towncrier create -c "Short description of what changed." 123.fixed.md
```

The file must be a direct child of `changelog/` named `<id>.<type>.md`. The seven types are configured in `[tool.towncrier]` in `pyproject.toml`:

`security`, `removed`, `deprecated`, `added`, `changed`, `fixed`, `housekeeping`

Use `+` as the id for a change with no issue number (`+short-slug.housekeeping.md`). Nested paths and unknown types are ignored by towncrier, so reviewers reject them rather than let an entry vanish at release time (`changelog-check.yml` rejects them too once its trigger is restored). A fragment that is empty or whitespace-only fails the release build, which names the file.

Label a pull request `ci/skip-changelog` when it needs no entry, for example a dependency bump or a typo fix. Dependabot applies that label itself.

Every normal pull request into `main` must also carry exactly one release-intent label — `changes/major`, `changes/minor`, or `changes/patch` — and `release-label-check.yml` fails the PR if it does not. These labels alone determine the version bump. Dependabot and `update-infrahub-sdk.yml` apply `changes/patch` themselves; generated `chore(release):` pull requests are exempt because they apply, rather than introduce, that release intent.

**Versions and `CHANGELOG.md` are never edited manually.** For a V2 release from `main`, merging does not prepare the release: dispatch `trigger-push-stable.yml` from Actions with `main` selected, which opens a `chore(release)` pull request carrying the version bump and the changelog assembled from the fragments it consumes. Merging that pull request creates the tag and publishes the GitHub Release. Do not bump `pyproject.toml`, edit `CHANGELOG.md`, or create tags yourself. See [RELEASING.md](RELEASING.md).

The container image is published to `registry.opsmill.io/opsmill/infrahub-sync` by `ci-docker-image.yml`, for linux/amd64 and linux/arm64, signed and with SBOMs attached. A release publishes it, and a maintainer can dispatch it by hand; see [`development/guides/publishing-an-image.md`](docs/docs/development/guides/publishing-an-image.md). The operator deployment is the root `docker-compose.yml`; the development stack is `development/docker-compose.yml`.

## Invoke Tasks (reference)

`uv run invoke --list` for the full set. `format` and `lint` are the only top-level tasks. Key tasks:

- `format` / `lint` — run all formatters / linters.
- `linter.format-ruff`, `linter.lint-ruff`, `linter.lint-pylint`, `linter.lint-yaml`, `linter.lint-ty`.
- `docs.generate`, `docs.docusaurus`, `docs.rumdl`, `docs.format-rumdl`, `docs.format`, `docs.lint`.
- `tests.tests-unit`, `tests.tests-integration`, `tests.all`, `tests.check-310` (the Python 3.10 legs).
- `dev.start` (presets `sync`, `infrahub`, `preview`, `demo`; shortcuts `dev.infrahub`, `dev.preview` and `dev.demo`, which also prepares the NetBox demo), `dev.restart`, `dev.smoke`, `dev.destroy` and the rest of the `dev` namespace — the local development stack (`development/docker-compose.yml`).
- `netbox.start`, `netbox.seed`, `netbox.destroy` — the disposable local NetBox.
- `adapters.provided-libraries` — write `infrahub_sync/provided_libraries.json` from `uv.lock`; run it after a change of `uv.lock`. `adapters.lock` — run `uv lock` in each project under `adapters/`, with each library that Sync provides held at the version that `infrahub_sync/provided_libraries.json` states; run it after `adapters.provided-libraries` and after a change of the version or the requirements in `pyproject.toml`, because each adapter lock records them, and the build of an adapter file and of the Sync image refuses a lock that does not agree. Each adapter project declares Python 3.11 to 3.13. `adapters.build-all` — build the adapter file of each project under `adapters/`. `adapters.publish-local` — build the wheel of each project under `adapters/` into the package index of the development stack (`development/package-index/`, served by the `package-index` Compose profile), and create its development certificate authority when it is missing; `dev.preview` and `dev.demo` run it first.
- A Dependabot pull request of the `pip` ecosystem changes `pyproject.toml`, `uv.lock` or both, and no workflow refreshes the files that depend on them. Check out its branch, run `uv lock`, `uv run invoke adapters.provided-libraries` and `uv run invoke adapters.lock`, in this order, and commit the changed files to the branch. Do it last, before the merge: a rebase or a recreation of the pull request by Dependabot replaces the commits on its branch. `trigger-push-stable.yml` and `update-infrahub-sdk.yml` run both tasks themselves.

## Known Issues and Limitations

- `plan`, `sync`, and `apply` require a running Sync API and its destination servers. `verify` requires the Sync API and connects to the destination.
- Docs npm audit may flag dev-only vulnerabilities; they do not affect the Python package.

## Git and PR Process

- Do not force-push on shared branches. Do not amend to hide pre-commit fixes; use a follow-up commit.
- Apply exactly one `changes/*` release-intent label as described above.
- Run the required workflow (format → lint → CLI sanity) before a PR.
- Agents must identify themselves (e.g. `Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>` or `🤖 Generated with Copilot`).
- Commit subject: imperative "what changed." Rationale goes in the PR body.
- PR body: problem/tension and solution in one to two short paragraphs; a minimal before/after snippet; any user-visible changes (CLI flags, config keys).

**Approval checklist:**

- [ ] Format and lint clean on changed areas.
- [ ] The type-check command for the active Python profile exits 0; new code typed.
- [ ] CLI behaviors validated (`--help`, `configs --help`, `runs --help`).
- [ ] Docs updated if flags or config changed.
- [ ] News fragment added under `changelog/`, or `ci/skip-changelog` applied.
- [ ] Error handling uses specific exception types and clear messages.

## Review Process

- Read surrounding code and examples; align with established patterns.
- Verify claims via the smallest reproduction (CLI or unit).
- Consider edge cases: auth failures, empty inputs, pagination, rate limits, timeouts.
- Provide specific, actionable feedback.
- Least privilege: touch only the minimal required resources. Avoid collisions with live migrations or active syncs; coordinate via PRs.

If unsure, stop and ask with a concrete question.

## Platform-Specific Notes

This file (`AGENTS.md`) is the single source of truth. Platform-specific files point here and contain only overrides:

- `CLAUDE.md` imports this file with `@AGENTS.md`.
- `.github/copilot-instructions.md` is a symbolic link to this file, so it always has the same content.

A platform file that copies text instead must include the "Required Development Workflow" block and the "Approval checklist" verbatim.

## Adding a New Adapter

A new source adapter is a project of its own under `adapters/<name>/`, never a module of the Sync package ([ADR 0058](dev/adr/0058-a-maintained-adapter-is-a-registered-file.md)). Only the Infrahub adapter and the generic REST API adapter live in `infrahub_sync/adapters/`. See [`development/guides/adding-an-adapter.md`](docs/docs/development/guides/adding-an-adapter.md) for the full
step-by-step procedure, and [`adapters/README.md`](adapters/README.md) for the files of a project. Supporting developer reference lives under `docs/docs/development/`:

- [Adapter knowledge](docs/docs/development/knowledge/index.md) — how the sync engine, the adapter contract, schema mapping, and the incremental cache work.
- [Adapter guidelines](docs/docs/development/guidelines/index.md) — the rules for writing and testing an adapter.
- [Adapter guides](docs/docs/development/guides/index.md) — adding and testing an adapter, step by step.

Core rule unchanged: provide a read-only `diff` pathway and validate it before enabling `sync`.

## Beyond Adapters

`docs/docs/development/` is not adapter-only. When the work is not an adapter, start here:

- [The shared execution surface](docs/docs/development/knowledge/execution-surface.md) — the typed entry point
  used by the service worker. The CLI submits runs through the Sync HTTP API. The direct Prefect flow is
  retired in 3.0: it refuses every request, and a plan through Prefect is a registered run that the Sync
  API starts. `run_remote_request`, its former entry point, has no caller in a deployment.
- [Prefect orchestration](docs/docs/development/knowledge/orchestration-prefect.md) — the service
  integration, the retired direct integration and the import boundary.
- [Quality gates](docs/docs/development/knowledge/quality-gates.md) — what the lint and format aggregates
  really do, and the Pylint gate.
- [Testing](docs/docs/development/guidelines/testing.md) — repository-wide test rules.
- [Secret redaction](docs/docs/development/guidelines/secret-redaction.md) — required reading before adding any
  failure path that crosses a process boundary.
- [Decision records](dev/adr/README.md) — why the architecture is shaped the way it is.
