# Outline: Start syncs from cron, CI or an orchestrator

Page: `docs/docs/automated-syncs/external-schedulers.mdx` (rewrite of lines 475-540 and 609-650 of `orchestration.mdx`).
Plan entry: plan.txt lines 1993-2053 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Research is shared with `automated-syncs-overview.md`. Source key: `orch` is `docs/docs/automated-syncs/orchestration.mdx` at 24b945dac; `run` is `docs/docs/plan-and-apply/running-a-sync.mdx`.

## Decision

- Work type: new feature docs.
- Page type: how-to. Length 80 to 120 lines. One example each for cron, CI and an orchestrator. No output listings.
- Reader: a person whose syncs must start from a system the team already runs, such as a CI pipeline or an orchestrator, instead of the scheduler in Infrahub Sync (plan 1997).
- Reader question: my syncs must start from a system my team already runs. How do I start them from there?
- Model page: `branches/merge.mdx`, section "The error clients see" (line 95), for which results to retry and which need a person; `webhooks/overview.mdx` "Writing a reliable receiver" for repeating a request safely. Neither opened.
- What the research changed: the current text says a cron entry has "no record beyond the logs" (`orch` 494); `orch` 477-479 says such a run is recorded with `trigger_type: manual`. The outline follows 477-479. The Prefect section (`orch` 511-607) describes the Sync service's own use of Prefect and a retired direct deployment, not a way to start syncs; it does not belong here (open question 2).
- Recommendation: open with the recommended way, a schedule, as agreed (Benoit, 2 and 3 December 2026; plan 2001-2004), then give the three cases in the same order and with the same beats.

## Placement

Section Automated syncs, file `automated-syncs/external-schedulers.mdx`, quadrant how-to. Sidebar change is for the build phase.

## Sections, with sources

1. Opening. A schedule in Infrahub Sync is the recommended way; link to "Schedule syncs". This page is for teams whose syncs must start from another system, for example a CI pipeline that runs other steps before or after the sync (labelled recommended example, plan 2001). Situation: with V2 the CLI was the only interface, so teams wrapped it in scripts and parsed text output; with 3.0 the team's tool calls the Sync service and checks a result without parsing text (plan 1999).
2. What Infrahub Sync still does and what the tool must do. The sync appears in the same history as any other, as started by a person (`trigger_type: manual`). The tool decides when it starts. The overlap policy of a schedule does not apply, so the tool must not start a sync while the previous sync of the same configuration is running.
   - Sources: `orch` 477-479, 646-648; plan 2006.
3. Give the tool access. The Sync API address (`INFRAHUB_SYNC_API_URL`) and an API token (`INFRAHUB_SYNC_API_TOKEN`); the source and Infrahub credentials stay stored in Infrahub Sync, named by the configuration package, and no container receives them.
   - Sources: `orch` 654-662; `docs/docs/reference/cli.mdx` lines 6-7.
4. Start a sync and wait for the result (tabs: CLI, Python client, HTTP API).
   - CLI: `infrahub-sync sync --yes --config-id <id> --version <version> --reason "scheduled sync"`. Waits at most 30 minutes by default (`--wait-timeout`), polls every 2 seconds; exits nonzero when the sync fails, is cancelled, or the wait ends, and the sync continues on the service; `--no-wait` returns after acceptance with the run ID and the retry key.
     - Sources: `orch` 483-486; `run` 999-1024; `infrahub_sync/cli.py:131` (`DEFAULT_WAIT_TIMEOUT = 30 * 60.0`) and 2196-2210.
   - Python client: `create_run` with `operation="sync"` and `confirm_writes=True`, then `wait_for_run`, which raises `RunTerminalError` or `RunWaitTimeoutError`.
     - Sources: `docs/docs/reference/python-api.mdx` lines 100-115 and 172-187; `infrahub_sync/client/client.py:588-608`.
   - HTTP API: `POST /runs` with `operation: sync`, the header `Idempotency-Key`, then read the run.
     - Sources: `docs/docs/reference/sync-http-api.mdx` lines 1527, 1570 and 1993-2010 (the example there is a plan; the sync body is not shown: verify the fields before drafting).
   - The tool must catch a failure and alert the team; Infrahub Sync does not repeat a failed sync and sends no alert (`orch` 637-641, 674-676).
5. `--yes` and a sync that stops after its plan. A cron entry has no terminal, so without `--yes` the CLI prints `error: sync needs --yes when standard input is not interactive...` and exits with code 2, and sends nothing. A `sync` whose plan leaves out records stops after the plan, writes nothing, and exits with status 1 (`left-out-review-required`); a person reviews the left-out records.
   - Sources: `infrahub_sync/cli.py:2210-2218` and `2243-2247`; `orch` 483-485, 583-585.
6. Repeat a request safely. With an idempotency key, a request repeated after a lost connection does not start a second sync; if the key is omitted, the CLI generates one and prints it.
   - Sources: `run` 1033-1039; `orch` n/a.
7. Choose how often to start syncs. Each sync reads both systems in full, then writes only the differences, so the interval depends on how fast the source data changes and how old the data in Infrahub may be; each sync must end before the next starts, since no overlap policy protects it. A cadence that does not divide a day, such as `0 */5 * * *`, restarts at midnight and gives one shorter gap each day (recommended, from `orch` 628).
   - Sources: `orch` 619-628, 646-648.
8. One example each. Cron: the entry in section 4 (`orch` 483-486). CI: a scheduled workflow, with the `--yes` and exit-code handling. Orchestrator: a task that runs the CLI command and fails the task on a nonzero exit. The CI system and the orchestrator are not decided (open question 1). Nothing was run for this outline; every example is verified before it is published.
9. Related: "Schedule syncs", "Script syncs with the Python client" and "Call the Sync HTTP API" (titles from plan 2039, pages not in this repository), "Recover a failed sync".

## Deliberately elsewhere

Every option, method and route: the CLI, Python client and HTTP API references. Starting a sync from an Infrahub event: "Start a sync from an Infrahub event" (planned); one sentence on an event handler you run (`orch` 613-617) points to the overview. Prefect as part of the Sync service, the flow-run log and the artifact (`orch` 511-607): removed from this page (open question 2).

## Terminology

"Sync", "sync configuration" (not `orch`'s "sync project"). Plain "tool" for the team's own system. "Prefect" is named only as the Sync service's task manager.

## Gate summaries

Step 0 (triage). New feature docs. Missing: which CI system and orchestrator the examples use (question 1); the fate of the Prefect section (question 2). Route: Steps 1, 2, 2.7, 3. One pull request.
Rules read since the last gate: same set as the Step 0 gate of `automated-syncs-overview.md`.

Step 2 (audit). Read `orch` in full and `run` lines 995-1050. Weak parts of the current text: the Prefect section is 100 lines of Sync-service internals under a heading that reads as a way to start syncs; the cron section's "no record beyond the logs" is contradicted by `orch` 477-479; the "Dagster, Airflow" section has no example.
Rules read: same as the Step 2 gate of the overview outline.

Step 2.7. Code checks: wait timeout and `--yes` exit code 2 in `infrahub_sync/cli.py`; the retry key in `run` 1033-1039. Not checked: the HTTP body fields for a sync, because the HTTP API reference shows a plan example only. Comparable docs not read. Domain lifecycle: start, wait, retry, fail, left-out stop; recovery after a write failure is on "Recover a failed sync".
Rules read: same as the Step 2.7 gate of the overview outline.

Step 3. This file. Scope options: the change asked for (cron, CI and orchestrator in one how-to; about 80 lines) or the fuller rework (adds the three client tabs and the safe-repeat section; about 120 lines). Recommendation: the fuller rework, because the plan's reader question is about calling the service from a tool. One pull request.
Rules read: same as the Step 3 gate of the overview outline.

Steps 9 and 10 (draft round). Draft: `docs/docs/automated-syncs/external-schedulers.mdx`. Checks: build passed, rumdl and Vale clean, subject walk 36 and verb walk 11 in `automated-syncs-external-schedulers.checks.md`. Open question 3 is answered by `docs/docs/reference/sync-http-api.mdx` line 1003 and 2011-2012 and `infrahub_sync/client/models.py` lines 173-181; questions 1, 2 and 4 are TODO comments. Rules read: same as the Steps 9 and 10 gate of `automated-syncs-overview.md`.

## Open questions

1. Which CI system and which orchestrator do the examples use? The existing page names GitHub Actions, GitLab CI, Prefect, Dagster and Airflow without examples (`orch` 497-509, 609-611). Not known whether any example was run.
2. Where does the Prefect section go (`orch` 511-607, flow-run log and artifact, the retired direct deployment)? The plan says this is not decided (plan 2051), and the Prefect remote run page is removed (plan open question 11).
3. Which fields does the body of `POST /runs` take for `operation: sync`? The reference shows a plan body only (`docs/docs/reference/sync-http-api.mdx` lines 1993-2010).
4. Does the Python client page and the HTTP API page exist under the titles "Script syncs with the Python client" and "Call the Sync HTTP API"? Not known (plan 2039).

## Round 2 (rewrite against the code)

Scope: whole-page rewrite; page 107 lines. The earlier draft had the new text on top of the old "Choose a tool", Prefect, Dagster, event-driven and failure-planning sections; those are removed (Prefect and events are covered by the overview, the history page and the automate pages).
Decisions from the code: a `sync` from a tool writes to the destination branch directly (branch review is for schedules only, `service/flow.py` 1605); a second write of the same configuration waits 30 s then fails `write_guard_contended` (`service/apply_guard.py` DEFAULT_DEADLINE_SECONDS, `history-and-recovery/recover.mdx` 134); `wait_for_run` returns normally for the left-out stop, so the Python tab reads `run.outcome` (`client/client.py` 1921-1933, `cli.py` 2384); HTTP needs `Idempotency-Key` (`service/app.py` 698); `config_id` is an ID, the CLI also accepts a name (`cli.py` 159, 663); every non-worker account can sync (`account_roles.py` 70-100).
Resolved: question 3 (body fields, `client/models.py` CreateRunRequest), question 4 (pages `automate/python-client.mdx`, `automate/http-api.mdx` exist). Question 1 stays a TODO (already in the Notion questions page); question 2 answered by removal.
Gate summary (all gates, written without a user): triage = rewrite of an existing page; audit = old sections listed above; comparable docs = not read beyond the plan's model pages; outline = this file; audit passes run per the checks file.
Rules read: 01-principles/gate-discipline, 02-workflow/step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.7-content-audit, 04-infrahub/domain-lifecycles, 01-principles/no-customer-pii, corrections-ledger, 02-workflow/step-3-outline, 04-infrahub/docs-navigation-map, 01-principles/product-terminology, 03-patterns/decision-rules, 02-workflow/step-4-create-files, 01-principles/voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, 02-workflow/step-6-build-verify, step-8-cross-reference, 01-principles/audit-rigor, spec-drift, 02-workflow/step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push, _checklist.md. Not read: overview-page-content, the pattern files and tutorial-shape-test (single how-to page, no tutorial, no new pattern); step-5-sidebar and step-7-redirects (no sidebar or URL change); step-2.5-spec-review (no recommendations doc).
