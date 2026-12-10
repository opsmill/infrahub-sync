# Outline: Troubleshoot a deployment (`docs/docs/deploy/troubleshoot.mdx`)

Plan entry: plan.txt line 3400 (marked `[merge]`). Page type: reference, with a table of symptoms, causes and actions for each stage. Model: the Troubleshooting table of the Infrahub SSO page (one row for each problem, with its cause and the action).
Second pass of this page. The earlier pass was a rewrite from `operations/compose-troubleshooting.mdx`; this pass checks every statement against the code at the branch head (`docker-compose.yml`, `infrahub_sync/service/*`, `infrahub_sync/cli.py`, `infrahub_sync/client/*`).

## Gate summaries (the user is not available; each gate is written here and the work continues)

### Step 0, triage

Kind of work: a smaller update to an existing page, with additions. The page exists, its framing is in the plan entry, and the plan entry is the approved structure. Additions come from the code and are listed under "Scope" below. One pull request, the coordinator's (PR #476 branch). The route is Step 1, 2, 2.5 (plan entry as the approved outline), 2.7, 3.
Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, sidebar `docs/sidebars.ts` (unchanged), no redirects mechanism needed (path unchanged), default branch of this work `origin/docs/v3-sidebar-sections`, build `cd docs && pnpm run build`, lint `uv run rumdl check` and Vale.

### Step 2, audit of the existing page (73 lines)

What is wrong or missing, section by section:

- Opening: starts with "Use this page". The rule on page openings forbids opening with "use". Rewrite as the situation, then the way to find the row.
- Check the state first, item 2: "Infrahub Sync removes credentials from the failure of a sync before it prints the failure". `deploy/observe/logs.mdx` ("What the logs hide") says a value shorter than six characters is not removed. The sentence overclaims; replace with a pointer to that section.
- Failures before the start: the port row names `INFRAHUB_SYNC_PREFECT_PORT`. In `docker-compose.yml` the Prefect port is published only by the Prefect UI override snippet (`logs.mdx`, "Open the Prefect UI"), so the base file publishes only `INFRAHUB_SYNC_API_PORT`.
- No row for a failed `up` caused by the `sync-bootstrap` job, although `get-started/install.mdx` line 107 says this page "gives the action for each cause, and for a failed `up`". `bootstrap.py` ends every failure with `refused: <name>` (15 names).
- No row for the start check (`start_check.py`): `sync-api` or `sync-worker` exits with `refusing to start:` when the bootstrap record is missing or names another Sync version or work pool. The page still says "start-up check" in a TODO only.
- Failures after the start: the row "You want to delete all data and begin again | Nothing failed" is not a failure; moved into a closing paragraph.
- The rows for a `sync-api` that stops at its start are split between "Failures after the start" (Prefect UI address) and "CLI failures" (account settings), although the symptom is the same. Both are now in one place, with the rows for the encryption key, the worker token and the health settings, which the page did not list (`settings.py` 202-300, 451-491; `serve.py` 232-258, 319-342).
- CLI failures: "Every call is refused" does not say what the CLI prints. The code prints `error: client-input` / `argument: token` for an empty token (exit 2) and `error: api` / `status: 401` / `code: unauthenticated` or `token-expired` for a refused one (exit 1); the `worker` token gives `403 forbidden` (`app.py` 396-410, 494-513; `client.py` 311-313; `cli.py` 273-289, 557-563). The page says the CLI sends the variable "when it is set"; the code also needs it to be not empty. The row for an unreachable address, a wrong address and a CLI of another release is missing (`cli.py` 347-359, 440-453).
- Sign-in refusal row: says an administrator unlocks. `account_actions.py` 867-874 lets an Account Manager unlock a non-administrator account, and only an administrator unlock `admin` or another administrator. `apply_admin_account` (`auth.py` 199-228) ends the refusal of `admin` at each start of `sync-api`, so a restart is enough.
- Problems when you register or run a sync: the action for `credential-not-found` names only an administrator or a Credential Manager (correct: `accounts.mdx` "Built-in roles"). The row for the worker on another network names `invoke dev.start`, a contributor command; the outline of the earlier pass left the development stack out. The row now describes what the reader sees (`failure type: system_unreachable`), and keeps the TODO for the Compose action.
- Last section: "Do not repeat it. Read the run, inspect the destination, and create a new plan." leaves out resuming after `verify`, which `recover.mdx` offers, and the antecedent of "it" is unclear.
- Links: "Manage stored credentials" is not the title of `integrations/credentials.mdx`; the title is "Store source credentials". The anchor `#choose-an-image` exists (`{#choose-an-image}`).
- Inbound links to this page: `deploy/observe/health.mdx:264`, `get-started/install.mdx:107`, `get-started/first-sync.mdx:193`, none with an anchor. `tests/compose/test_documentation.py` 536-545 requires the strings `INFRAHUB_SYNC_API_TOKEN` and `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` on the page.
Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.5 and 2.7, plan entry and comparable pages

The plan entry is the approved structure (six items plus the closing section of the earlier pass). Comparable docs: the plan names the Infrahub SSO Troubleshooting table as the model (one row for each problem, with its cause and the action); this pass did not read it again or any other product's page. Every row of this page rests on the code, the Compose file and the other pages of this documentation, so no outside page was needed to source a fact. The variable precedence of Docker Compose (a variable exported in the shell overrides `.env`) is Docker behavior kept from the earlier page; it is not checked in this repository.
Domain lifecycle (domain-lifecycles.md has no row for "deployment"): the operations of a Compose deployment are first start, start after a change of `.env`, start after a change of `VERSION`, restart, stop, reset. The page covers each: first start (required values, pull, port, bootstrap job), change of `.env` (no effect after `restart`, a value that stops `sync-api`), change of `VERSION` (unexpected image, start check, Compose file from another release), restart (worker), stop (no container running), reset (closing paragraph).
Gaps, sorted:

- Sourceable and added: the `sync-bootstrap` refusal names; the start check; the account, key, worker token and health settings; the CLI error labels; the unlock rule; the adapter rows (`missing-adapter`, `adapter_unavailable`) with links.
- Not sourceable, left as TODO: the action for a worker on another container network on a Docker Compose installation (question already raised in `deploy.questions.md`); the Kubernetes problems beyond the start check (the chart is not published; question already raised).
Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3, outline

Scope: the change that was asked for (check every statement against the code) is about 25 lines of corrections. The fuller rework adds the bootstrap table, the start-check row, the extra start-time rows and the CLI error labels, about 70 lines. Recommendation: the fuller rework, because the pages that link here promise "the action for each cause, and for a failed `up`", and a reader whose `up` fails on `sync-bootstrap` finds nothing today. Placement: unchanged (Deployment and management, "Deploy" section, `deploy/troubleshoot.mdx`, reference quadrant; sidebar entry `deploy/troubleshoot` unchanged). Pattern: single page. Spec drift: the new tables and the move of the `sync-api` start rows depart from the plan entry (items 3 and 4); recorded here and in the report.
Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `01-principles/right-altitude.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`. Not read, with the reason: `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`, `03-patterns/decision-rules.md` and the pattern files (the page is a reference page that introduces no capability and is neither a comparison nor a new structure); `01-principles/tutorial-shape-test.md` (no tutorial in scope).

### Step 4, draft (self-review)

Drafted into the page file. Changes after the first draft: the page-as-subject sentences were rewritten to imperatives (27 subject rewrites, 8 verb replacements; both walks in `deploy-troubleshoot.checks.md`); "token" became "API token" and "run" became "sync" per `dev/guidelines/documentation-vocabulary.md`; the numbered list of the first section became bullets (the three checks have no dependency order); a guess (the `--no-deps` example, the `work-pool-conflict` action) was replaced by a TODO. Three absence questions: the page names the situation (three symptoms); every H2 opener says what the section is for; a reader can find the action for a printed label or a log line.
Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `_checklist.md`, `dev/guidelines/documentation-vocabulary.md` (project file, not a skill rule). Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (no sidebar or URL change).

### Step 9, pre-PR audit (done on the final text)

- Factual pass: every row re-checked against the code at the branch head (files and lines in the Sections table, plus `cli.py` 273-289, 518-563, 1455, 1530-1536; `client/client.py` 311-313; `trust_store.py` 48-116; `bootstrap.py` 453-465; `account_actions.py` 867-874). One conflict between the Compose comment and the client code is in the questions file. Interfaces: the CLI rows rest on `cli.py`, the HTTP status codes on `app.py`; the page makes no claim for the web interface or the Python client.
- Placement pass: path, sidebar entry and quadrant unchanged.
- Customer-data pass: no customer, person or real address; the only addresses are `127.0.0.1` and variable names.
- Voice-failure-mode pass and naturalness read: in `deploy-troubleshoot.checks.md` (219 subjects, 36 verbs).
- Terminology pass: against the vocabulary file (sync configuration, API token, source system, sync, worker, Sync API, Sync service, role names).
- Corrections-ledger sweep: the five entries above hold.
- Overview and thin-input checks: the page introduces no capability; it is built from the code, and the missing why-layer is not needed for a symptom table.
Rules read since the last gate: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.

### Step 10, PR body

Not written: the coordinator merges this branch (brief). Reviewer attention: the whole page; the new tables "Failures of the start-up job" and "A `sync-api` that stops because a setting is not valid"; the four open questions in `deploy-troubleshoot.questions.md`.
Rules read since the last gate: none.

## Reader and situation

- Reader: the person who installs or runs Infrahub Sync, when the installation does not start, a service stops, or the CLI cannot connect.
- Reader question: Infrahub Sync does not start or does not answer. What is wrong, and what do I do?
- Why-layer: sourced from the plan entry ("getting started with 3.0 took one person about an hour, with unclear steps"); the page states only the situation, not the story.

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 0 | Opening | The three situations; tables are for Docker Compose; a failed sync with a healthy installation goes to the recovery page. | plan entry; `get-started/install.mdx` 107 |
| 1 | Check the state first | Health and `docker compose ps`; the log of the service and what the logs hide; the finding code. | `health.mdx`; `logs.mdx` 95-100; `durable-product-records.mdx` 47-50 |
| 2 | Failures before the start | Six rows: Compose older than 2.24; a required value missing; a pull error; a port in use; an exported variable overrides `.env`; a Compose file of another release. | `docker-compose.yml` 4-19, 289-310, 334; `container-image.mdx` 45-68; `install.mdx` 96 |
| 3 | Failures of the start-up job | Eight rows by the line in the log (`refused: <name>`; names grouped where the fix is the same). | `bootstrap.py` 104-123, 153-166, 184-465; `configure.mdx` 660-690; `upgrade.mdx` 169-190 |
| 4 | Failures after the start | No container; `refusing to start` (TODO for the Compose case); worker; databases; object store or Prefect; a file in the CA directory; changed `.env` with no effect; closing paragraph on reset. A sub-table (H3) lists the settings that stop `sync-api`: UI address, admin password and API token, encryption key, worker token, session idle time, health settings. | `start_check.py` 36-94; `liveness`/`orchestration.py` 188-199; `health.py` 62-63, 487-492; `settings.py`; `serve.py` |
| 5 | Failures of `infrahub-sync` commands (renamed from "CLI failures": Vale sentence-case warning) | API token resolution; eight rows by the label the CLI prints; sign-in refusal; mounted file. | `cli.py` 273-289, 347-359, 440-453, 557-563; `app.py` 396-410; `accounts.py` 53-55; `account_actions.py` 867-874; `auth.py` 199-228 |
| 6 | Kubernetes | The start check on a pod, with a link; TODO for the rest. | `start_check.py` docstring; `install/overview.mdx` 63-101 |
| 7 | Problems when you register or run a sync | `credential-not-found`; `missing-adapter`; `adapter_unavailable`; a worker that cannot reach a host (TODO); pointers to the NetBox adapter page and the NetBox tutorial Troubleshooting for data errors. | `credential_admission.py`; `failure_cause.py` 725-728; `create-review-apply.mdx` 523-537 |
| 8 | When a write may have reached the destination | Do not apply the same plan again; check, then resume or create a new plan; link to the recovery page. | `recover.mdx` 217-225, 347-372 |

Left out: the local development stack (contributor documentation), the meaning of each finding code (the reference page), and data problems (adapter pages and the Mapping section).

## Corrections ledger (this page)

- No "use" as the first word of the page.
- No claim that credentials are always removed from logs.
- Link text is the title of the target page ("Store source credentials").
- Do not quote adapter exception text as what `plan` prints (brief).
- `INFRAHUB_SYNC_API_TOKEN` and `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` stay on the page (a test reads them).

## Open points

- The action for a worker on another container network on a Docker Compose installation (already in `deploy.questions.md`).
- The Kubernetes problems beyond the start check (already in `deploy.questions.md`).
