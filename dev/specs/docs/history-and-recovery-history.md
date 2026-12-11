# Outline: View sync history

File: `docs/docs/history-and-recovery/history.mdx`. Plan entry: plan.txt line 2120 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Code at branch head `docs/page-history-and-recovery-history`.

## Decision

- Kind of work: reorganizing and revising an existing page (merge). Page type: how-to with tabs for the four interfaces (web interface, CLI, Python client, HTTP API), `groupId="interface"`.
- Scope chosen: revise every section against the code; add the Python client and HTTP API tabs; keep the Prefect subsection because `recover.mdx` and `external-schedulers.mdx` link to its anchors and `tests/test_run_events_docs.py` reads two strings on this page.
- Length: the plan says 70 to 110 lines. The page is longer because of the two added tabs and the retained Prefect subsection (about 65 lines). Moving that subsection to `deploy/observe/logs.mdx` is a change for the coordinator.
- Pull request: one for the section (coordinator merges).

## What the research changed (code against the previous page)

- `configs versions` prints `registered_without_validation` (`cli.py:773`). The old page said the list does not show it. Fixed.
- `runs list` prints the trigger type column (`cli.py:2560`) and `auto resumes: N`. Added.
- The Runs page loads 50 syncs at a time and has **Load older runs** (`queries.ts:208`, `RunsPage.tsx:666-696`). The **Configuration** and **Schedule** filters are query parameters, so they reach older syncs; search and tabs do not (`RunsPage.tsx:116, 337-340`).
- The **Schedule** filter shows for `read-write-schedules`, which every signed-in account holds (`account_roles.py`, `EVERY_ACCOUNT_PERMISSIONS`).
- `runs show` does not print the account (`cli.py:1440-1465, 2770-2842`). The account is in `runs list`, in `events` and in `resume N:` lines. TODO resolved.
- A destination other than Infrahub stores no destination branch (`configuration/runtime.py:45-54`; `sync-http-api.mdx:1972-1974`). TODO resolved.
- Retention: no setting and no code deletes runs, plans or artifacts (`durable-product-records.mdx:453-456`); the log lasts until Prefect deletes the flow run (`logs.mdx:102-125`). TODO resolved.
- `events` prints no reason (`cli.py:3056-3068`); `GET /events` returns `reason`. Stated.
- Dropped from this page: `runs cancel` and the cancel confirmation (belongs to `recover.mdx`).
- Prefect section: stage `resume` added; error text location corrected (`flow.py:2586-2606`, `execution.py:598-617`).

## Page structure

1. Opening: find a past sync; read who, which version, what it planned, how it ended.
2. What the history holds (`cli.py:2554-2573`, `run-sections.tsx:251`).
3. Find a sync: four tabs. Subsection: latest sync of each version.
4. Read one sync's record: four tabs.
5. Read the log and the events: four tabs, then the events and reason paragraph, then log retention.
6. Find the Prefect flow runs of a sync, and the anchored subsection "What a flow run of Infrahub Sync shows in Prefect".
7. How long the history is kept.
8. Next steps.

## Gate summaries (written without a user present)

### Step 0 (triage)
Kind of work: reorganizing and revising an existing page. Route: Step 1, 2, 2.7, 3. Nothing missing that blocks. Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2 (audit)
Page read in full (172 lines before). Weak points: a false claim about `registered_without_validation`, missing trigger type, missing Load older runs, `cancel` out of scope, no Python or HTTP tabs, two TODOs the code resolves. Inbound links: `overview.mdx`, `recover.mdx` (`#find-the-prefect-flow-runs-of-a-sync`), `external-schedulers.mdx` (`#what-a-flow-run-of-infrahub-sync-shows-in-prefect`), `sidebars.ts`, `tests/test_run_events_docs.py`. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.7 (comparable docs and code check)
Comparable: the Infrahub activity-log page named in the plan (not re-read; the plan states its shape). Code checked: `RunsPage.tsx`, `run-sections.tsx`, `RunsTable.tsx`, `ScheduleLine.tsx`, `cli.py` (list, show, versions, logs, events), `service/flow.py`, `service/run_artifact.py`, `service/orchestration.py:299-319`, `client/client.py`, `account_roles.py`. Lifecycle check (domain-lifecycles): history of a sync covers list, read, logs, retention, reset; resume and cancel are on `recover.mdx`. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3 (outline)
Pattern: single page, tabs per interface. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

### Draft, build and ship rows
Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `02-workflow/step-6-build-verify.md`, `step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `step-11-lint-commit-push.md`. Not read: `step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change), `03-patterns/comparison-page.md`, `decision-rules.md` (not a comparison page; the pattern files are not required for a smaller update).
