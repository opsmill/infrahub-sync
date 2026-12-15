# Outline: Script syncs with the Python client

- Path: `docs/docs/automate/python-client.mdx`
- Page type: how-to. Proposed length: 120 to 180 lines.
- Work type: new feature docs (the page does not exist; the code is the main source).
- Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 3457 to 3512.
- Existing sources on this branch: `docs/docs/reference/python-api.mdx` (211 lines, stays as the reference), `docs/docs/deploy/install/compose-deployment.mdx` lines 1298 to 1336 ("Over HTTP or from Python").
- Pull request scope: one pull request for all five pages of this group, drafted later, in the same pull request as the other sections if the user prefers.

## Decision (scope, placement, pattern)

- Scope: write the page the plan describes. The audit found one change to the plan: `approve_run` does not exist in the code, so the page does not mention approval (`infrahub_sync/client/client.py` has `verify_run` line 1654, `apply_run` 1664, `resume_run` 1674, `cancel_run` 1684, and no `approve_run`).
- Placement: section "Automate", file `automate/python-client.mdx`, as set by the plan entry. The navigation map covers the Infrahub main site, not this site, so the plan entry is the placement source.
- Pattern: one how-to page. No hub, no spokes. Every method, argument and return type stays on `reference/python-api.mdx`.
- Left out by this scope, and named here so the user decides: account management, credentials, adapter methods, the table of methods, full responses (plan line 3508).

## Page shape

Opening (what the page does, not "use"): "The Python client starts a sync on the Sync service from your own code, waits for it, and returns typed results." Source: `docs/docs/reference/python-api.mdx` lines 6 to 8.

### Sections, with what each states and its source

1. What the client is and where the sync runs
   - `SyncClient` sends typed requests to the Sync service and returns typed results; it does not open the product store, load an adapter or run the sync in the caller's process. Source: `python-api.mdx` lines 6 to 8.
   - The sync runs on the service and its workers, so stopping the script does not stop the sync. Source: `python-api.mdx` (line 185: a `KeyboardInterrupt` stops the wait and does not cancel the remote run).
   - The code needs a running Sync service and an API token. Source: plan line 3468.
2. When to use the client rather than another interface
   - Python code that acts on a result, for example an orchestrator task that waits for a plan and stops the flow when the plan leaves out records. People and shell scripts use the CLI; code in other languages uses the HTTP API (link to the HTTP page of this group). Source: plan lines 3471 to 3474. Labelled as a recommendation for the product owner to confirm: the plan marks the reader and this decision as "CLAUDE RECOMMENDED".
3. Install and connect
   - The client is in the base `infrahub-sync` package; HTTPX is included; FastAPI, Uvicorn, Prefect, Psycopg and Boto3 are optional service dependencies. Source: `python-api.mdx` lines 10 to 11.
   - Python 3.10 to 3.13 for the package. Source: plan line 3476 (not re-checked against `pyproject.toml` in this outline).
   - `SyncClient(address, token, timeout=30)` or `SyncClient.from_environment()`, which reads `INFRAHUB_SYNC_API_URL` and `INFRAHUB_SYNC_API_TOKEN` (`client.py` line 331; `python-api.mdx` lines 30 to 39). The client adds `/api` to the address and accepts an address that already ends in `/api`. TLS verification is on and redirects are refused. Source: `python-api.mdx` lines 15 to 19.
   - The first call to a protected operation reads `/version` before it sends the token and raises `CompatibilityError` when the service does not declare `v3-unstable`. Source: `client.py` lines 1921 to 1922; `python-api.mdx` line 41. This settles the difference that the plan names (plan line 3511): the Python reference describes the client's check, and the HTTP reference (`sync-http-api.mdx` lines 1066 to 1079) says only that the server does not reject clients. They describe two sides and do not conflict.
   - Install the version the service runs, reported at `/api/version`. NOT VERIFIED: the code checks only the API identifier `v3-unstable`, not the package version (`client.py` lines 1915 to 1922). See question 1.
   - Use HTTPS across networks you do not trust. Source: `python-api.mdx` lines 21 to 23.
4. Start a sync and wait for the result (one complete example)
   - Check the service: `get_version`, `get_health` (`client.py` 391, 408). `get_health` returns a report for both `200` and `503`; read `health.status`. Source: `python-api.mdx` lines 45 to 49.
   - Register and validate a configuration (`register_config`, `validate_config`), or select a registered one. Source: `client.py` 439, 545.
   - Create a plan with `plan`, wait with `wait_for_run`, read it with `get_plan` and `get_plan_left_out` (`client.py` 601, 1695, 1532). Apply with `apply_run` and the checksum of the plan that was read, or run `sync` for one-step plan and apply (`client.py` 608, 1664).
   - The example creates a plan, waits, reads the plan and applies it, and stops when the plan leaves out records. The example's code is written at the draft step from `python-api.mdx` and the client signatures; no example code is written in this outline.
5. Idempotency keys
   - Every method that changes something takes an idempotency key; a retry after an uncertain answer reuses the key; a new action gets a new key. Source: `python-api.mdx` (section "Register and inspect configurations", the paragraph on idempotency keys); `client.py` signatures all take `idempotency_key`. How a caller should build a key is not stated in the sources (see question 3).
6. How waiting ends and what to catch
   - `wait_for_run` follows the last orchestration entry of the mutation response; a succeeded outcome returns the run; failed, cancelled, abandoned or ambiguous outcomes raise `RunTerminalError`; the deadline raises `RunWaitTimeoutError` with the run ID and the last state. Source: `python-api.mdx` lines 172 to 186; `errors.py` lines 174 and 192.
   - Catch `SyncClientError` for every client failure; narrower types exist for input, compatibility, transport, protocol, API refusal and a wrong address (`NotSyncAPIError`). Source: `python-api.mdx` lines 188 to 211; `errors.py` lines 12 to 57.
7. Other actions, as short snippets
   - `verify_run`, `resume_run` (apply the rest of an interrupted run), `cancel_run`, schedules (`create_schedule`, `pause_schedule`, `resume_schedule`). Source: `client.py` lines 1654, 1674, 1684, 666, 747, 754. The page links to "Recover a failed sync" for recovery and does not explain it.
8. What Infrahub Sync does without the reader
   - The client checks the service version before it sends the token; `apply_run` sends the checksum of the plan that was read, so only that plan is applied; `get_artifact` checks each file against its digest; the service records each change with the account and the reason. Source: plan line 3498 (`python-api.mdx` 41 to 43, 117 to 119). The `get_artifact` digest check was not re-checked in this outline.
9. Next steps: links to "Call the Sync HTTP API", "Python client reference" (`reference/python-api.mdx`), "Create API tokens", "Recover a failed sync".

## What the research changed

- Dropped `approve_run` (plan removal, PR #471; no method in the code).
- Resolved the plan's open point on the version check from `client.py` line 1921.
- Found that the version-match advice in the plan (item 3) has no check in the code behind it.
- Comparable products (Step 2.7): the plan's model page is the Infrahub Testcontainers page, which gives what the package does, when to use it, installation, a quick start and configuration. Other products not re-read in this outline; not known whether their client pages put waiting and errors in the quick start.

## Adjacent mechanisms the reader can choose between

- CLI, HTTP API, Python client, a schedule in Infrahub Sync, or an outside scheduler. The page settles it in one or two sentences and links to "Ways to work with Infrahub Sync" and "Start syncs from cron, CI or an orchestrator" (plan lines 3500 to 3502). Those pages are outside this group.

## Domain lifecycle check

Run operations on the client: plan, verify, apply, sync, resume, cancel, and wait. Each appears in section 4 or 7. Withdrawing a plan with `cancel_run` is not described in the sources read here (see the HTTP outline).

## Source mapping

| Section | Sources |
| --- | --- |
| 1 to 3 | `docs/docs/reference/python-api.mdx` 6 to 43; `infrahub_sync/client/client.py` 331, 391, 408, 1915 to 1922 |
| 4, 7 | `client.py` 439 to 1695 (method signatures); `python-api.mdx` 45 to 120 |
| 5 | `python-api.mdx` idempotency paragraph; `client.py` signatures |
| 6 | `python-api.mdx` 172 to 211; `infrahub_sync/client/errors.py` |
| 8 | plan lines 3498 |
| Why and when | plan lines 3462 to 3474 (capabilities page and roadmap, Notion) |

## Corrections ledger

None yet. No user corrections in this session.

## Gate summaries

Written without a user; each gate continued automatically.

### Step 0 (triage)
- Work type: new feature docs; the page does not exist and the code is the main source. Material present: the plan entry, the existing reference page, the code. Missing: a statement of when a team chooses the client over the CLI or HTTP (labelled as a recommendation); nothing explains the situation beyond the plan's "Situation" paragraph.
- Route: Step 1, 2, 2.7, 3 (no separate recommendations document; the plan entry is the agreed structure).
- Pull requests: one for the whole group, to confirm.
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, base branch `docs/v3-adapter-pages`. Redirects, build, lint: not checked here (outline only).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Step 2 (audit)
- Read: `reference/python-api.mdx` (lines 1 to 60 and 165 to 211), the client method list, the errors module. Not read in full: `python-api.mdx` lines 60 to 165 and the Compose page section.
- Gap: the reference states the version check; the plan's version-match advice is not in the code.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.7 (comparable docs, code accuracy)
- Code checked: method names and line numbers, `v3-unstable` check, error classes. Not checked: the `get_artifact` digest check, Python version range.
- Comparable products: not read in this outline (token budget); the plan's model page named above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Step 2.5 (spec review) not read: no recommendations document was handed over, the plan entry is the structure.

### Step 3 (outline)
- Scope: the plan's page, minus approval. Placement: Automate section per the plan. Pattern: single how-to page. Why-layer: reasoned from the plan's Situation paragraph, labelled as a recommendation. Tutorial shape test: not applicable. Pull requests: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines only), `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md` (the page is a how-to, not an overview or a comparison), `03-patterns/decision-rules.md` and the pattern files (the plan fixes a single page).

## Open questions

1. Is a match between the client package version and the service version required or only advised? The code checks only `v3-unstable` (`infrahub_sync/client/client.py` lines 1915 to 1922); plan line 3476 says to install the version the service runs.
2. Should the page say that the client and the API are unstable in 3.0? `GET /version` returns `"stability":"unstable"` (`sync-http-api.mdx` line 1070).
3. How should a caller build an idempotency key (for example from the sync configuration and the date)? The sources give none; `sync-http-api.mdx` examples use fixed strings (lines 2001, 2077).
4. Does the Python version range 3.10 to 3.13 hold for the client install in 3.0? Plan line 3476 cites `installation.mdx`, which is not on this branch at that path.

## Gate summaries for the draft (Steps 4 to 10)

Written without a user; each gate continued automatically.

- Step 4 (draft): the page is at the path this outline proposes. Where an open question has no answer, the page holds a `{/* TODO: ... */}` comment and the fact is not in the prose. Deviation from the outline: the install-version, Python-version, stability and idempotency-key statements are TODO comments (open questions 1 to 4); the section on other actions was added to cover resume, cancel and schedules from the plan.
- Step 6 (build): `pnpm run build` in `docs/` succeeded ("Generated static files in build"); the build wrote `automate/http-api`, `automate/python-client`, `reference/glossary`, `reference/service-settings` and `reference/validation-messages`. `docs/build` was deleted. The build reports no broken link or anchor for these pages. Steps 5 (sidebar) and 7 (redirects) are skipped: the brief says the sidebar entries, removals and redirects are made once at merge.
- Step 8 (cross-references): no page was moved or deleted, so no stale link was created. The old pages stay in place; the pull request description lists them.
- Step 9 (audit): factual pass: each claim re-checked against the source named in this outline, and the setting rows, finding codes and request bodies re-read from the source files while drafting (not every default was re-checked against the code, see the pull request description). Placement: paths match the outline; sidebar placement is not done yet. Customer-data pass: grep of the five pages and the outlines for customer names, people and email forms returned no match. Voice failure modes: read against `failure-modes.md`; findings fixed are in the checks file. Terminology: `product-terminology.md`; Infrahub Sync terms follow the vocabulary page where it was read. Corrections ledger: no user corrections in this session. Overview-page check: not applicable (how-to and reference pages). Thin-input tell: the pages state when to use them only where a source or a labelled recommendation supports it; the gaps are TODO comments.
- Subject and verb walks: see the checks file beside this outline, with counts.
- Step 10: the pull request description for the group is `dev/specs/docs/automate-reference.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Round 2 (full pass against the code at branch head)

Work type: new feature docs (code is the main source). Placement: unchanged, `automate/python-client.mdx` (plan entry; navigation map covers the Infrahub main site only).

What the code check changed in the plan and the earlier draft:

- Install: releases before 3.0 have no `infrahub_sync/client` (`git ls-tree origin/main`: 0 files), and a plain `pip install` skips pre-releases, so the page gives `pip install --pre infrahub-sync`. Python is 3.11 to 3.13 (`pyproject.toml` `requires-python = ">=3.11,<3.14"`), not 3.10 to 3.13 as the plan says. Resolves open questions 1 and 4.
- Version match: the client checks only `v3-unstable` in `api_versions` (`client.py` 2097-2103); it does not compare package versions. `get_version()` returns `server_version`, `sdk_version` and `stability` (`models.py` 660-668). The service reports `stability: "unstable"` (`service/compatibility.py` 9-10).
- `branch`: the declared `destination.settings.branch` wins over the request's `branch`, then `main` (`configuration/runtime.py` 21-33); a non-Infrahub destination refuses a `branch` (`service/service.py` 526-537). A client sync writes straight to that branch.
- `get_health` returns a report on a 503 only when the body is an unhealthy report; a 503 with the error envelope raises `APIError` (`client.py` 420-449). The earlier draft overstated this.
- `wait_for_run` returns normally for a `sync` that stopped on left-out records: the run ends phase `planned`, outcome `left-out-review-required` (`service/flow.py` 1988-2025; `cli.py` 2381-2386). A plan with nothing to write ends with outcome `no-change` (`flow.py` 1674).
- Reading a failure from code: `client.get_results(run_id).stage_failure(stage)` returns `failure_type`, `cause`, `next_action` (`models.py` 1567-1607, 1621-1630).
- Idempotency: same actor, key, target and body returns the stored answer; another request with that key is `409 idempotency-conflict`; a run admits one write (`reference/sync-http-api.mdx` 16-75). `idempotency_key` is required and must not be blank (`client.py` 2014). This resolves open question 3 from the documented behavior; the page gives a rule, not a format.
- Added a section on finding or registering the configuration (plan reader actions 3), verify and resume snippets (plan actions 5 and 6) and a schedule snippet (action 7). `approve_run` does not exist; approval is not mentioned.
- Large replies: `_json` refuses a body over 16 MiB with `ProtocolError` (`client.py` 136, 2161); `get_plan` returns every operation in one reply.

Questions left open: what "unstable" commits to between releases (question 2, already raised); the plan size at which `get_plan` reaches 16 MiB (not known).

Rules read since the last gate: all files of the Start, Research, Plan (except `03-patterns/overview-page-content.md` and `03-patterns/comparison-page.md`: the page is a how-to, not an overview or comparison; and `03-patterns/decision-rules.md` and pattern files: the plan fixes one page), Draft, Build and Ship rows; plus `02-workflow/step-2.5-spec-review.md` and `_checklist.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (sidebar and URL do not change).
