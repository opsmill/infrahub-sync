# Outline: Manage schedules

Page: `docs/docs/automated-syncs/manage-schedules.mdx` (rewrite of the management and checking parts of `orchestration.mdx`).
Plan entry: plan.txt lines 1930-1991 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Research is shared with `automated-syncs-overview.md`. Source key: `orch` is `docs/docs/automated-syncs/orchestration.mdx` at 24b945dac.

## Decision

- Work type: new feature docs (new page file; content exists on one combined page).
- Page type: how-to, with a tab for each interface (CLI, web interface, HTTP API). Length 70 to 110 lines, tabs included. The actions in one table. No description of each screen.
- Reader: a person whose schedule needs a change or a pause, or stopped. Every signed-in account can act on any schedule (`orch` 234-235, 288-289; `infrahub_sync/account_roles.py` lines 82-96 grant the schedule permissions to every account). The plan's two-state description (owner or administrator at commit a1480626; any account on the PR #463 branch) is replaced by the one state that `orch` holds.
- Reader question: how do I pause, resume, change or delete a schedule, and restart a stopped one?
- Model page: `branches/delete.mdx` in the Infrahub documentation (not opened): what an action keeps and removes, and what blocks it.
- What the research changed: PR #471 removed the stop reason `approval-required`; `orch` 260-263 lists only `owner-not-found` and `repeated-failures`. `orch` also covers a third warning, a schedule whose latest sync was refused because its adapter could not load (`orch` 265-272); the plan does not list it.
- Recommendation: lead with the table of actions (what each keeps and removes), then the two ways a schedule stops, then how to check. A reader who arrives from an alert-free failure wants the stop reasons first, so the page opens with a short list of what the reader can see.

## Placement

Section Automated syncs, file `automated-syncs/manage-schedules.mdx`, quadrant how-to. Sidebar change is for the build phase.

## Sections, with sources

1. Opening. A schedule runs with nobody present and sends no notification, so the team checks it, changes it, and restarts it after a stop. States who can act: every signed-in account. An account that resumes a schedule, takes it over or changes a setting while it is active becomes its owner, and the next syncs run as that account.
   - Sources: `orch` 234-235, 246-248, 288-289. Situation sourced from plan 1936 (roadmap INFP-664 "Customer Impact").
2. Actions and what each keeps or removes (table):
   - change: version, cron expression, time zone, left-out setting, overlap policy or late-start limit; the schedule keeps its identifier and its events; the answer shows the new next start;
   - pause: no sync starts; cadence and settings stay;
   - resume: a paused schedule becomes active, or a stopped one whose reason no longer holds;
   - delete: the record and the syncs stay in the state `deleted`; a sync in progress is not cancelled; an open Proposed Change and its branch stay in Infrahub; asks for confirmation unless `--yes`;
   - take over: the account that sends it becomes the owner; a schedule stopped for `owner-not-found` becomes active.
   - Sources: `orch` 159-161, 278-289, 383-393.
3. Change a schedule to a newer version of the configuration. A schedule keeps the version it names; `schedules list` and `schedules show` print `warning: a newer version of this configuration exists: <config_id> version <n>`; the reader changes the schedule to the new version.
   - Sources: `orch` 291-293, 649-650.
4. Why a schedule stopped and what restarts it (table).
   - `owner-not-found`: another account takes the schedule over, or an administrator or an Account Manager enables the owner's account and the schedule is resumed; a deleted account cannot be enabled again.
   - `repeated-failures`: five syncs in a row failed, were interrupted or ended ambiguous; check the last syncs, then resume. A sync that succeeds or ends with no change sets the count to zero.
   - Skipped or missed starts, a cancelled sync, a stop for left-out review and a sync refused for its adapter do not change the count.
   - Sources: `orch` 250-276; `MAX_CONSECUTIVE_FAILURES = 5` at `infrahub_sync/product_store/models.py:1440`; `cli.py:2986` prints the `repeated-failures` action.
5. When a refused adapter blocks the syncs. `schedules show` and `schedules list` warn; an Adapter Manager or an administrator installs another version with `infrahub-sync adapters install`; an install does not start a stopped schedule again. Recommended addition (open question 3).
   - Sources: `orch` 265-272.
6. When a change may not reach Prefect. When the Sync API cannot confirm that Prefect holds a change, it answers `503 orchestration-unavailable`; until Prefect matches, at the next change to any schedule or the next restart of the Sync API, syncs can start with the earlier settings, also after a deletion. The web interface status card warns the same.
   - Sources: `orch` 56-61, 342-346.
7. Check that a schedule ran (table with the interface and the Sync API route for each question): state of every schedule and next start; one schedule with its stop reason and count of failures; the last syncs; the outcome of one sync; skipped, missed and failed starts and the Proposed Changes; all of this on the schedule's page in the web interface. No notification is sent: a monitoring tool can read the same routes.
   - Sources: `orch` 455-473. The web interface part is limited to the **Schedules** page, **Needs action**, the status card, **Next starts** and **History** (`orch` 295-357, 431-442), with names only. Whether screenshots are available is not known (question 2).
8. Tabs (CLI, web interface, HTTP API) for change, pause, resume, delete and take over, one line each; the HTTP routes are `POST /schedules/{schedule_id}/change` and the other action routes, checked in `docs/docs/reference/sync-http-api.mdx` (lines 497-499 only; the route names for pause, resume, delete and take over are not yet confirmed: open question 4).
9. Related: "Schedule syncs", "View sync history", "Recover a failed sync" (plan 1979-1982), and the HTTP API reference for the events route (`orch` 472-473).

## Deliberately elsewhere

Creating a schedule and its settings and refusals: "Schedule syncs". The full description of each screen, the cadence helper and the form behavior (`orch` 295-453): reduced to the controls that a step names; the rest is removed.

## Terminology

"Sync", "schedule", "owner", "take over". The web interface and the CLI print "task manager" in their own messages (`cli.py` line 2979 per plan 1926); the page quotes the message once and says the task manager is Prefect.

## Gate summaries

Step 0 (triage). New feature docs. Missing: HTTP routes for pause, resume, delete and take over (question 4); the plan's correction to the duplicated heading (plan 1988) no longer applies because `orch` carries each heading once at 278 and 365. Route: Steps 1, 2, 2.7, 3. One pull request.
Rules read since the last gate: same set as the Step 0 gate of `automated-syncs-overview.md`.

Step 2 (audit). Read `orch` in full, including the web interface part at lines 295-453, which is 160 lines and the weakest part for a reader: it describes screens, not decisions. Inbound links as listed in the overview outline.
Rules read: same as the Step 2 gate of the overview outline.

Step 2.7. Checked against the code: the failure count, the account permissions. Not checked: the sequence of the stop reasons against `store.py` lines 3818-3854 (read only their comment lines), the `Account Manager` role that may enable an account (`orch` 262; not opened in the roles reference). Comparable docs not read. Domain lifecycle: create, change, pause, resume, delete, take over, stop, restart.
Rules read: same as the Step 2.7 gate of the overview outline.

Step 3. This file. Scope options: the change asked for (the action table, the stop reasons, the check table; about 70 lines) or the fuller rework (adds the adapter warning and the Prefect hand-off warning; about 110 lines). Recommendation: the fuller rework, because both cases make a schedule start nothing or start with old settings without a notification. One pull request.
Rules read: same as the Step 3 gate of the overview outline.

Steps 9 and 10 (draft round). Draft: `docs/docs/automated-syncs/manage-schedules.mdx`. Checks: build passed, rumdl and Vale clean, subject walk 41 and verb walk 12 in `automated-syncs-manage-schedules.checks.md`. Open question 4 is answered by `docs/docs/reference/sync-http-api.mdx` lines 1542-1545 (routes for pause, resume, delete and take over); questions 1 to 3 are TODO comments. Rules read: same as the Steps 9 and 10 gate of `automated-syncs-overview.md`.

## Open questions

1. Is the owner model (an account becomes the owner when it resumes, takes over or changes a setting) the intended 3.0 behavior? PR #463 and PR #466 describe it; PR #463 was still open on 8 December 2026 (plan 1990). Source: `orch` 246-248.
2. Are web interface screenshots available for the **Schedules** page and a schedule's page? Not known; a worktree `docs/web-interface-screenshots` exists but its contents were not checked.
3. Does the page carry the refused-adapter warning (`orch` 265-272), which the plan does not list?
4. What are the HTTP routes for pause, resume, delete and take over? The plan names `GET /schedules/{schedule_id}`; `docs/docs/reference/sync-http-api.mdx` lines 497-499 name only `POST /schedules` and `POST /schedules/{schedule_id}/change`.
