# Outline: Overview of the Automated syncs section

Page: `docs/docs/automated-syncs/overview.mdx` (new). Branch base: `docs/v3-adapter-pages` at 24b945dac.
Plan entry: plan.txt lines 1806-1864 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Section group: Automated syncs (four pages; the other outlines are `automated-syncs-schedule.md`, `automated-syncs-manage-schedules.md`, `automated-syncs-external-schedulers.md`).

Source key used below: `orch` is `docs/docs/automated-syncs/orchestration.mdx` at 24b945dac (684 lines). The plan cites orchestration.mdx at commits a1480626 and 1975ba96, so its line numbers differ from `orch` and are not reused here. `orch` already holds the state of PR #463 and PR #471 (no plan approval, "Plan only" schedules, any account can act on a schedule).

## Decision

- Work type: new feature docs (a new page; the only sources are the code and `orch`, which is a single page being split into four).
- Page type: overview of a section, with a choice between ways to start syncs that nobody starts by hand. Pattern: hub, with the `## In this section` catalog at the bottom (rule file `03-patterns/hub-and-spokes.md` of the documentation skill).
- Length: 60 to 90 lines. No command examples, no output.
- Reader: a person who has started a sync by hand and now wants Infrahub to stay current without starting each one. Recommendation, not sourced: the order of the sections (plan line 1810).
- Recommendation: one pull request for all four Automated syncs pages, together with the other sections' pages already scoped. Confirmation is waiting for the user.
- What the research changed: the plan's "Corrections" list for this page (plan 1859-1864) is partly out of date. `orch` lines 5-6 and 225-253 describe "Plan only" schedules, and `orch` lines 234-235 say every signed-in account can create and manage schedules. The outline follows `orch`.

## Placement

- Section: Automated syncs, in the Infrahub Sync sidebar (`docs/sidebars.ts` lines 74-79 list only `automated-syncs/orchestration`). The Infrahub navigation map places Sync content in the Sync repository, which this is.
- File: `docs/docs/automated-syncs/overview.mdx`. The category needs `link: { type: 'doc', id: 'automated-syncs/overview' }` when the sidebar is changed in the build phase. This outline changes no sidebar.
- Quadrant: concept and orientation.

## Sections, with sources

1. Opening (2 to 3 sentences). A schedule starts a sync of one version of a sync configuration at the times of a cron expression, in a time zone, with nobody present. Opens with the capability, not with the word "use".
   - Sources: `orch` 5-8, 10-16.
2. The situation that makes the choice relevant. Teams that run other tools next to Infrahub need changes in those tools to appear in Infrahub without someone starting each sync, for example twice a day from a DCIM system. In V2 a sync ran only when someone started it, so teams wrote cron jobs and wrappers and maintained them. When those stopped, the two systems drifted apart and automation that reads from Infrahub used outdated data.
   - Sources: plan 1812 (capabilities page "Keep Infrahub in sync with the systems the team already runs"; roadmap INFP-656 "Customer Impact" and "Why now"). The plan sentence names a customer and a record count in its source note; neither goes into the page (no-customer-pii rule). Labelled as sourced from the plan, not from the code.
3. What a schedule is and what it records.
   - Starts one version of a sync configuration at the cron times, in a time zone (`UTC` when none is given) (`orch` 12-14).
   - Each scheduled sync appears in the same history as a sync that a person started, marked `trigger_type: scheduled` (`orch` 24-32).
   - A worker starts each sync, and the Sync API takes no part in a start (`orch` 18-22).
4. Recommended way: a schedule in Infrahub Sync is the recommended way to start syncs automatically (Benoit, 3 December 2026, plan 1819-1822). Stated as a recommendation, with the reason from the plan: the other ways need code the team maintains.
5. Where a scheduled sync writes (one short paragraph, no settings table).
   - By default to its own Infrahub branch, with a Proposed Change that the team reviews and merges in Infrahub; or directly to the target branch, chosen when the schedule is created (`orch` 78-143).
   - A Proposed Change is how a second person reviews a write, because Infrahub Sync has no plan approval (plan 1824; PR #471, ADR 0071). The page does not mention `approve` or `INFRAHUB_SYNC_REQUIRE_APPROVAL`.
   - Recommended addition, not in the plan: one sentence that a schedule can also only save a plan and write nothing (`orch` 225-253). Waiting for the user (question 4).
6. The ways to start syncs, and when each fits (the decision the reader came to make). Three entries, same beats each (what starts it, what the team maintains, when it fits):
   - A schedule in Infrahub Sync: the default choice.
   - The team's own cron, CI or orchestrator, with the CLI, the Python client or the HTTP API: when a sync must start from another system (`orch` 475-540). Example, labelled recommended: a CI pipeline that runs other steps before or after the sync.
   - The team's own event handler, for example a service that receives an Infrahub webhook and starts a sync with the CLI or the HTTP API: when data must be current within minutes of a change (`orch` 613-617).
   - A sync started by an Infrahub event, built into Infrahub Sync: planned (INFP-658; plan 1833). Stated as planned, with no date.
   - Adjacent mechanism the reader may confuse: a schedule (time-driven) against an event (change-driven). The page settles it in one sentence each.
7. How often to sync. Each sync reads the source system and Infrahub in full, then writes only the differences, so the cadence depends on how fast the source data changes and how old the data in Infrahub may be (`orch` 619-628). Syncing only the records that changed is planned (INFP-657).
8. What a team gives up by leaving its own scripts. No notification is sent when a scheduled sync fails, when a start is skipped or missed, or when a schedule stops. The team checks the schedule in the web interface or with commands, or connects a monitoring tool to the Sync API (`orch` 455-473, 667-676). Whether notifications are added is not decided (INFP-777).
9. `## In this section`: links to "Schedule syncs", "Manage schedules", "Start syncs from cron, CI or an orchestrator", then "Review changes in a Proposed Change" and "Sync history and recovery" (other sections, pages not in this repository yet), and the planned "Start a sync from an Infrahub event" and "Sync only the records that changed" (shown as planned, without links).

## Deliberately elsewhere

- Schedule settings and the reasons a schedule is refused: "Schedule syncs".
- Pause, change, restart, take over, check: "Manage schedules".
- Commands for cron, CI or an orchestrator: "Start syncs from cron, CI or an orchestrator".
- The proposed-change workflow after a scheduled sync: the plan-and-apply section page named in plan 1850.

## Terminology

The plan uses "sync" for one execution and "sync configuration" for the package. `orch` uses "run" and "sync project". The page follows the plan. Neutral tone, no benefit claims. "Task manager" is Prefect: the page says "Prefect" (the web interface and CLI messages print "task manager"; quote them only where needed, on the other pages).

## Open questions

See the final section. They are also appended to the Notion questions page.

## Gate summaries

Step 0 (triage). New feature docs. Material present: the plan entry, `orch`, the code. Missing: the reason a team chooses a schedule over its own cron is sourced only from the plan's capabilities page and roadmap, which this agent could not open; the plan's quoted text is used. Route: Step 1, 2, 2.7, 3 (no recommendations doc, so no Step 2.5). One pull request is proposed.
Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read in full: `orch` (all 684 lines), `docs/docs/plan-and-apply/running-a-sync.mdx` lines 995-1050, `docs/docs/reference/python-api.mdx` lines 100-115 and 172-187, `docs/docs/reference/sync-http-api.mdx` lines 100-120 and 1993-2010. Closest exemplar named in the plan: `graph-traversal/overview.mdx` in the Infrahub repository (not in this repository, not opened; the choice structure comes from the plan's description of it). Findings: `orch` mixes five jobs on one page; no page yet states what a schedule is for before the settings; the sidebar lists one page. Inbound links to `orchestration`: `plan-and-apply/running-a-sync.mdx`, `deploy/install/compose-deployment.mdx`, `deploy/install/platforms-and-limits.mdx`, `deploy/maintain/v2-to-v3.mdx`, `integrations/infrahub.mdx`, `integrations/managing-adapters.mdx`, `integrations/webex.mdx`, `reference/python-api.mdx`, `reference/sync-http-api.mdx`, `reference/cache-layout.mdx`, `guides/*` (found with grep -l; the exact links are for Step 8).
Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `03-patterns/overview-page-content.md`.

Step 2.7 (comparable docs and code). Code checks: `DEFAULT_START_LATE_SECONDS = 3600` (`infrahub_sync/product_store/models.py:1259`), `MAX_CONSECUTIVE_FAILURES = 5` (`models.py:1440`), overlap default `reject` (`models.py:1290`), `DEFAULT_WAIT_TIMEOUT = 30 * 60.0` (`cli.py:131`). Comparable docs (Airbyte, Meltano, Fivetran for scheduled syncs, Kubernetes CronJob for overlap policy) were not opened because of the token limit: not done. Lifecycle of the domain (create, change, pause, resume, delete, take over, stop, missed start) is in `orch` and is covered across the four pages. Adjacent mechanisms: schedule against event-driven start.
Rules read: `03-patterns/overview-page-content.md` (already listed), `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). This file. Scope: the change asked for is the new overview (60 to 90 lines); the fuller rework is the four-page split. Recommendation: the four-page split, because the overview must link to pages that carry the settings. Pull request scope: one pull request.
Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`.
Not read, with reason: `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md`, `03-patterns/comparison-page.md` (the pattern is fixed by the approved plan and no tutorial is in scope; the choice here has three options, so the comparison page rule does not apply).

Corrections ledger: empty (no user corrections in this session).

Steps 9 and 10 (draft round). Draft: `docs/docs/automated-syncs/overview.mdx`. Checks: build passed, rumdl and Vale clean, subject walk 38 and verb walk 14 in `automated-syncs-overview.checks.md`. Open questions became TODO comments in the page; the PR body is `automated-syncs.pr.md`. Rules read since the last gate: `02-workflow/step-4-create-files.md`, `step-6-build-verify.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`. Not read: `audit-rigor.md`, `spec-drift.md`, `step-8-cross-reference.md`, `step-11-lint-commit-push.md`.

## Open questions

1. What does a schedule write to when the destination is a system other than Infrahub, for example one with no branches? Source: plan 1864; roadmap discussion of 8 December 2026.
2. Are the planned pages "Start a sync from an Infrahub event" and "Sync only the records that changed" listed in the catalog as plain text, or left out until they exist? The plan places INFP-657 and INFP-658 in 3.x (plan 1861).
3. What are the page titles and paths of "Review changes in a Proposed Change" and "Sync history and recovery"? Not known; the plan names titles only (plan 1850-1851).
4. Does the overview mention that a schedule can also save a plan only? The plan entry omits it; `orch` 225-253 describes it.

## Revision 2 (this round)

Verified against the code at branch head: write targets, `operation` plan/sync, `destination-has-no-branches` refusal (`service/schedule_admission.py`, `product_store/models.py` 1250-1337); five-failure stop (`models.py` 1440); full read in managed `plan` and `sync` (`docs/docs/reference/incremental-extraction.mdx`); worker admits a start itself (`service/flow.py` 2630-2640); cadence through Prefect `CronSchedule` (`service/schedule_cadence.py`); no flow retries (grep of `infrahub_sync`); no notification code in `service/`.
Resolved from code or existing pages: non-Infrahub destination (branch review refused, choose `default-branch`); plan-only schedules (stated in one sentence); paths of "Review changes in a Proposed Change" and "Sync history and recovery" (`plan-and-apply/proposed-change.mdx`, `history-and-recovery/overview.mdx`, `recover.mdx`).
Removed: the repeated cadence paragraph and the "On demand" and "common default" claims (unsourced); the V2 claim "a sync ran only when someone started it" replaced by the V2 documentation's own words (cron, CI or Prefect ran the CLI).
Kept TODOs: situation paragraph confirmation; the three intervals; planned pages INFP-657 and INFP-658.
Rules read since the last gate: all files of the Required reads table, plus `03-patterns/hub-and-spokes.md`, `hub-and-spoke-scope.md`, `comparison-page.md`, `decision-rules.md`, `_checklist.md`. Not read: `tutorial-extraction.md`, `single-page-merge.md`, `tutorial-shape-test.md` (no tutorial, hub pattern fixed), `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change).
Comparable docs (Airbyte, Kubernetes CronJob) were not opened: not done.
