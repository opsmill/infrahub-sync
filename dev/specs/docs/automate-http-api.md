# Outline: Call the Sync HTTP API

- Path: `docs/docs/automate/http-api.mdx`
- Page type: how-to. Proposed length: 120 to 180 lines (one `curl` example per request, no full answers).
- Work type: reorganizing existing docs (merge). The task parts of `docs/docs/reference/sync-http-api.mdx` (2694 lines, stays as the reference) and the HTTP part of `docs/docs/deploy/install/compose-deployment.mdx` lines 1298 to 1336 move into a task page.
- Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 3514 to 3574.
- Pull request scope: one pull request for all five pages of this group, to confirm.

## Decision (scope, placement, pattern)

- Scope: the plan's page. The audit changed two things in the plan entry: (1) the rights paragraph (plan line 3532) is out of date on this branch, because `sync-http-api.mdx` lines 105 to 113 already say that every account except `worker` can plan, verify, sync, apply, resume and cancel the runs of every account; (2) the line numbers of the plan's sources moved, so this outline cites the current lines.
- Placement: "Automate" section, `automate/http-api.mdx`, per the plan entry. Pattern: one how-to page, no spokes.
- Left out by this scope: every route, field, status and error code (stays in the reference); account routes; creating an API token; resume and reconciliation of an uncertain write (link to "Recover a failed sync"); installing the service from source.

## Page shape

Opening (a capability, not "use"): "Another system starts a sync over HTTP, follows it to its end, and retries a request without starting a second sync." Source: plan lines 3519 and 3559.

### Sections, with what each states and its source

1. What the HTTP API is
   - Routes under `/api` at the address of the Sync service; the web interface, the CLI and the Python client call the same routes. Source: `sync-http-api.mdx` lines 16 to 19 (not re-read beyond the grep result), web interface page `docs/docs/introduction/web-interface.mdx` (the plan cites line 5 of an earlier path; not re-checked).
   - Interactive documentation at `/api/docs`, OpenAPI description at `/api/openapi.json`. Source: `sync-http-api.mdx` lines 17 to 18 and 1056.
2. When to use it
   - Code in a language other than Python, or a tool that sends HTTP requests such as a CI step; Python code uses the Python client (link). Source: plan lines 3527 to 3530; labelled as a recommendation, because the plan marks the reader and this choice "CLAUDE RECOMMENDED".
3. Sign in and rights
   - Every request carries `Authorization: Bearer <token>` except `POST /auth/sign-in`, `GET /health` and `GET /version`. A person signs in for a session token; a script uses an API token that an account created. Source: `sync-http-api.mdx` lines 70 to 76.
   - The account behind the token decides what the caller can do, and the service records it on each change. Every account except `worker` can plan, verify, sync, apply, resume and cancel any account's run. Source: `sync-http-api.mdx` lines 103 to 113. See question 1.
   - Keep the token out of command lines: the examples read it from a private `curl` configuration file. Source: `compose-deployment.mdx` lines 1351 to 1360 (the Compose page keeps this method at lines 1323 and 1360). The reference examples put the token in a header on the command line (line 1999), and the page uses only one method.
4. Idempotency keys
   - A request that changes something takes an `Idempotency-Key` header; sign-in, token and password routes take none. Source: `sync-http-api.mdx` lines 155 and 1495 to 1499.
   - An exact retry (same account, key, target and body) returns the stored status and body; another body with the same key returns `409 idempotency-conflict`; the same key while the first request still runs returns `409 idempotency-in-progress`. Do not change the body, including `reason`. Source: lines 2550 to 2563.
   - A retry of `plan`, `sync`, `verify`, `apply` and `resume` with the same key is submitted again at once and finds the same flow run, so no second run, stage or write starts. Source: lines 2580 to 2585. After a Sync API restart, a retry can answer `409 idempotency-in-progress` for up to 15 minutes. Source: lines 2564 to 2579.
5. One write per sync
   - The first confirmed apply, or the first `sync`, uses the run's single write, even when it fails. To write again after a failure, create and review a new plan. A `sync` that stops because the plan leaves out records releases the write, so one apply is still admitted. Source: lines 2586 to 2603.
   - A competing request is refused with `409 run-execution-conflict`. Source: lines 2597 to 2600 (the refusal is `409 run-execution-conflict`).
6. Errors
   - Every error has the same envelope with `code` and `status` (example at line 368 to 370). The reader acts on the code, not the message. Labelled as a recommendation for the product owner to confirm (see question 2); the plan marks the advice "CLAUDE RECOMMENDED". Source: `sync-http-api.mdx` lines 2653 to 2690 (not read in this outline) and the example at 365 to 372.

### The request sequence (one `curl` example each; address and token in variables)

1. Check the service: `GET /api/health` (no token). Source: `sync-http-api.mdx` lines 1061 to 1100.
2. Find the configuration and its version: `GET /configs`, `GET /configs/{config_id}/versions`. Source: route table lines 1517 and following.
3. Create a plan: `POST /runs` with `operation: plan`, `config_id`, `registry_version`, the branch and an idempotency key; keep `run_id`. Acceptance returns `202`. Source: lines 1993 to 2018.
4. Read `GET /runs/{run_id}` until the plan is ready; then `GET /runs/{run_id}/plan` for the checksum and `GET /runs/{run_id}/plan/left-out` for the omitted records. Source: lines 1526 to 1534, 2020 to 2033.
5. Verify (`POST /runs/{run_id}/verify`) and apply with `expected_checksum`, `confirm_writes: true` and, when records are left out, `confirm_left_out: true`; or `operation: sync` with `confirm_writes: true`. Source: lines 2063 to 2165.
6. Read the run until it ends, then `GET /runs/{run_id}/results`. After a lost answer, send the exact request again with the same key. Source: lines 1533 and 2548 to 2563.

### What Infrahub Sync does without the reader
- Stores a digest of each idempotency key and replays the answer; checks the saved plan again before the first write; records account, reason and outcome of each accepted change and each refusal; never retries a write after an uncertain result. Source: lines 2554 to 2559 and 2609 to 2640 (write safety); audit events section (not read in this outline).

## What the research changed

- Rights paragraph: the current reference already holds the broader rule, so the page does not describe "only the account that started it".
- No `approve` or approval flag: the page names neither (PR #471, ADR 0071); not present in the route list read.
- The example port: `sync-http-api.mdx` examples use `127.0.0.1:8000` (lines 17, 1056, 1999, 2026, 2051, 2075, 2129, 2254; the plan lists nine lines at an earlier commit). A Compose deployment publishes `INFRAHUB_SYNC_API_PORT` default `8001` (`compose-deployment.mdx` line 161). The page uses a variable for the address.
- Comparable (plan's model page): Infrahub GraphQL queries and mutations page, which shows each request kind with a complete example. Other products' HTTP pages (for example Stripe) not read in this outline.

## Adjacent mechanisms

- Python client (caller is Python), a schedule in Infrahub Sync or an outside scheduler ("Start syncs from cron, CI or an orchestrator"), and "Recover a failed sync" for `reconciliation_required: true` (plan lines 3560 to 3563). Not in this group.

## Domain lifecycle check

Operations of a run: plan, verify, apply, sync, resume, cancel (withdraw a plan), read results, and artifacts. This page covers plan, verify, apply, sync and results; resume and cancel link out. Cancel of a finished plan (withdraw) is described at `sync-http-api.mdx` line 2355; the plan's outline names no step for it, so see question 3.

## Source mapping

| Section | Sources |
| --- | --- |
| 1, 3 | `docs/docs/reference/sync-http-api.mdx` 16 to 19, 70 to 113, 1056 to 1100 |
| 4, 5 | same file 2548 to 2640 |
| 6 | same file 365 to 372, 2653 to 2690 |
| request sequence | same file 1492 to 1550, 1993 to 2165 |
| token handling | `docs/docs/deploy/install/compose-deployment.mdx` 1298 to 1360 |
| why and when | plan lines 3516 to 3520 |

## Corrections ledger

None yet.

## Gate summaries

### Step 0 (triage)
- Work type: reorganizing existing docs (a merge of task parts from two pages). Missing material: none beyond the plan; the situation paragraph in the plan comes from a capabilities page and a roadmap on Notion, not re-read here.
- Route: Step 1, 2, 2.7, 3. Pull requests: one for the group.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Step 2 (audit)
- Read: sections of `sync-http-api.mdx` listed above (about 40 percent of the 2694 lines: headings, rights, idempotency, one-write, run creation headings) and the Compose "Over HTTP or from Python" heading. Not read: the whole Compose section, route descriptions beyond the run routes.
- Findings: rights text updated on this branch; token on the command line in the reference; port 8000 examples against 8001.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.7 (comparable docs, code accuracy)
- Code checked: the `v3-unstable` value (`infrahub_sync/service/compatibility.py` line 9); roles and rights as documented. Route behavior was checked in the reference page only, not in the route code.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Step 2.5 not read: no recommendations document; the plan is the structure.

### Step 3 (outline)
- Scope, placement, pattern as above. The why-layer comes from the plan's "Situation" paragraph, sourced to the capabilities page and roadmap on Notion (not re-read), and the "when to use" choice is a recommendation. Pull requests: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines only), `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/*` (single how-to page fixed by the plan).

## Open questions

1. Does the change that lets every account verify, apply, resume and cancel any run (pull request 466) ship in 3.0? `sync-http-api.mdx` lines 105 to 113 already say so; plan line 3532 still describes the earlier rule.
2. Are the error codes of the HTTP API a stable contract that callers can act on? `durable-product-records.mdx` line 49 says so for validation findings; no source says so for HTTP errors (plan line 3573).
3. Should the page include withdrawing a finished, unapplied plan (`POST /runs/{run_id}/cancel`, `sync-http-api.mdx` line 2355), or leave it to "Recover a failed sync"?

## Gate summaries for the draft (Steps 4 to 10)

Written without a user; each gate continued automatically.

- Step 4 (draft): the page is at the path this outline proposes. Where an open question has no answer, the page holds a `{/* TODO: ... */}` comment and the fact is not in the prose. Deviation from the outline: the rights paragraph states the rule that the reference holds, with a TODO to confirm it ships in 3.0; error codes as a contract are a TODO; withdrawing a plan is not covered (open question 3 unanswered).
- Step 6 (build): `pnpm run build` in `docs/` succeeded ("Generated static files in build"); the build wrote `automate/http-api`, `automate/python-client`, `reference/glossary`, `reference/service-settings` and `reference/validation-messages`. `docs/build` was deleted. The build reports no broken link or anchor for these pages. Steps 5 (sidebar) and 7 (redirects) are skipped: the brief says the sidebar entries, removals and redirects are made once at merge.
- Step 8 (cross-references): no page was moved or deleted, so no stale link was created. The old pages stay in place; the pull request description lists them.
- Step 9 (audit): factual pass: each claim re-checked against the source named in this outline, and the setting rows, finding codes and request bodies re-read from the source files while drafting (not every default was re-checked against the code, see the pull request description). Placement: paths match the outline; sidebar placement is not done yet. Customer-data pass: grep of the five pages and the outlines for customer names, people and email forms returned no match. Voice failure modes: read against `failure-modes.md`; findings fixed are in the checks file. Terminology: `product-terminology.md`; Infrahub Sync terms follow the vocabulary page where it was read. Corrections ledger: no user corrections in this session. Overview-page check: not applicable (how-to and reference pages). Thin-input tell: the pages state when to use them only where a source or a labelled recommendation supports it; the gaps are TODO comments.
- Subject and verb walks: see the checks file beside this outline, with counts.
- Step 10: the pull request description for the group is `dev/specs/docs/automate-reference.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Second pass (code-checked) — gate summaries written without a user

- Step 0 (triage): reorganizing existing docs, one how-to page. Missing material: none beyond plan lines 3514-3574. Route: 1, 2, 2.7, 3. One pull request for the group. Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
- Step 2 (audit): whole page read (150 lines) and the reference sections on idempotency, errors, routes, plan, verify, apply, cancel, logs and failures. Inbound links: no page links to an anchor of this page except `reference/sync-http-api.mdx` (`#sign-in-and-keep-the-token-private`, kept). Findings (fixed): the `run_id` is at `run.run_id`, not at the top of the answer; "read until phase is `planned`" is wrong for verify and apply; the error body is `{"error": {...}}`; `$SYNC_API_TOKEN` is not the CLI variable name; the idempotency-key claim named routes that take none; the 15-minute rule applies only when the stopped request saved nothing. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.
- Step 2.7 (code accuracy): checked `service/app.py` 738-930 (routes, health 200/503, version), `service/service.py` 491-790, 1126-1177 (create, apply, confirmations, checksum), `client/models.py` request and resource models, `account_roles.py` (rights), `route_permissions.py` (public docs routes), `configuration/runtime.py` 21-54 (branch precedence), `compatibility.py` (unstable), `docker-compose.yml:334`, `serve.py:409`, `apply_guard.py:50` (30 s), `store.py:187` (15 min). Comparable: Stripe API idempotency pages (not re-read; the page follows the plan's model). Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.
- Step 3 (outline): added to the first outline: follow a stage by `orchestration[-1].terminal_outcome`; branch precedence; withdraw a plan (open question 3 answered by adding a short section, code verified); read why a stage failed; version `unstable`. Left out: every route and field, accounts, API tokens, resume. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 200 lines), `01-principles/product-terminology.md`. Not read, with reason: `03-patterns/*` (one how-to page fixed by the plan).
- Step 4 to 10: draft written; rumdl, Vale (0 errors, 0 warnings), manual word check (0 matches) and the docs build pass. Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change on this page).

## Open questions (second pass)

1. Resolved from code: every account except `worker` holds plan, verify, sync, apply, resume, cancel (`account_roles.py` 74-98); the TODO on pull request 466 is removed.
2. Still open: are HTTP error codes a stable contract (TODO kept). What does `unstable` promise (new TODO). How should a caller build an idempotency key (new TODO; already raised in the Notion questions).
