# Outline: Schedule syncs

Page: `docs/docs/automated-syncs/schedule.mdx` (rewrite of the schedule part of `orchestration.mdx`).
Plan entry: plan.txt lines 1866-1928 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Research is shared with `automated-syncs-overview.md`. Source key: `orch` is `docs/docs/automated-syncs/orchestration.mdx` at 24b945dac. Plan line numbers refer to older commits and are not reused.

## Decision

- Work type: new feature docs (a new page file; its content exists on one combined page).
- Page type: how-to, with a tab for each interface (CLI, web interface, HTTP API). Length 120 to 160 lines, tabs included. One example per interface, refusal codes in one table. No description of each screen.
- Reader: a person who chose a schedule on the section overview and has a registered, validated version of a sync configuration (recommended, plan 1870).
- Reader question: how do I run a sync configuration on a schedule?
- Model page: `events/event-rules.mdx` in the Infrahub documentation (not opened): what the rule is and when it fires before the steps, then where it is evaluated and its limits.
- What the research changed: `orch` already reflects PR #471 and PR #466, so the refusal `approval-required-for-schedule`, the stop reason `approval-required` and the outcome `skipped-approval-required` no longer exist. The codes in plan item 7 are checked below against `orch` 47-54, 123-125, 154-155. `orch` 225-253 adds the "Plan only" operation, which the plan lists only under corrections.
- Recommendation: put the five settings and defaults in one table (as `orch` 63-70 does), put the two behaviors that surprise a reader (overlap, missed start) in short subsections before the steps, and put the refusal codes after the steps.

## Placement

Section Automated syncs, file `automated-syncs/schedule.mdx`, quadrant how-to. Sidebar change is for the build phase and is not made here.

## Sections, with sources

1. Opening. What a schedule holds and when to use one: one version of a sync configuration, a cron expression with five fields, a time zone (`UTC` when none is given). Situation (recommended, plan 1872): nobody is present at a start, so the reader needs to know in advance what happens when a sync is still running, when the service was down, and when syncs keep failing.
   - Sources: `orch` 12-16; `DEFAULT_START_LATE_SECONDS` at `infrahub_sync/product_store/models.py:1259`.
2. What a schedule holds. Shortest cadence one minute. A sync configuration has at most one schedule that is not deleted; to add a start time, change the cron expression (for example `0 2 * * *` to `0 2,14 * * *`). A schedule keeps its version when a newer one is registered. One line on daylight-saving hours: at most one sync for that start (`orch` 34-35; not in the plan, recommended addition).
   - Sources: `orch` 12-16, 34-35, 291-293.
3. Who the sync runs as and what must be running. Each scheduled sync runs as the schedule's owner, the account that created it, or the account that later took it over, resumed it or changed a setting while it was active. Prefect holds the cadence, a worker starts each sync, so the Prefect server and a worker must be running. The Sync API takes no part in a start.
   - Sources: `orch` 18-30, 246-253. The owner's account must stay enabled (`orch` 250-253).
4. Where the sync writes. Choose the review branch (default `branch-review`, with a Proposed Change) or the default branch. Describe in one short subsection only what the reader decides: who reviews, and the left-out setting. The workflow after the write (branch name, how the next sync replaces the earlier Proposed Change, edits deleted by the next sync) is on the page "Review changes in a Proposed Change"; this page states the one fact that can lose work, with a link.
   - Left-out setting: off (default) stops a default-branch sync after its plan, with outcome `left-out-review-required`; on writes the other records. It does not apply to the review branch (`orch` 145-157).
   - Sources: `orch` 63-76, 78-161.
5. Operation: a schedule can save a plan only and write nothing ("Plan only"); `schedules create --plan-only`, the form choice "Plan only" or "Plan and write", and `operation` in the HTTP API. Recommended addition (open question 1).
   - Sources: `orch` 225-253.
6. When the previous sync is still running. Overlap policy `reject` (default) skips the start; `queue` waits, and at most one start waits. Applies to every sync of the same configuration, including a person's `plan` or `verify`.
   - Sources: `orch` 163-172; `models.py:1290`.
7. When a start is missed. A start is late when the worker or Prefect was not running at the start time. By default a start late by more than one hour is skipped and recorded as missed; a start late by one hour or less runs once, however many starts were missed. When Infrahub cannot be reached at a start, the start waits and the worker tries again every minute, within the same limit.
   - Not in the plan, recommended as one short list: cases where a start has no Prefect flow run and does not run (Prefect stopped longer than its ahead-created starts; a schedule deleted while the worker was stopped; a schedule changed in the Prefect interface). Which page carries this is not decided (plan 1927; open question 3).
   - Sources: `orch` 174-223.
8. When a schedule stops. After five failed, interrupted or ambiguous syncs in a row; or when the owner's account is disabled or deleted. A stopped schedule starts nothing and sends no alert. Restart steps are on "Manage schedules".
   - Sources: `orch` 250-276; `MAX_CONSECUTIVE_FAILURES = 5` at `models.py:1440`. The plan says "failed"; `orch` 263 says "failed, were interrupted or ended ambiguous". The page follows `orch`.
9. Create a schedule (tabs).
   - CLI: `infrahub-sync schedules create --name from-netbox-nightly --config from-netbox --version 3 --cron "0 2 * * *" --timezone Europe/Paris` (`orch` 39-42). The example uses the demo configuration name already used elsewhere.
   - Web interface: **Create schedule** on the **Schedules** page, or on a configuration page; the form fills in the latest version and the browser's time zone; cadence helper; **Next starts** preview (`orch` 295-429). Names only the controls the reader uses.
   - HTTP API: `POST /schedules`, with `write_target`, `operation` and the other settings in the body (`orch` 75-76, 242-244; reference `docs/docs/reference/sync-http-api.mdx` lines 497-499).
   - Check the next start time in the answer (`next_start_at`, UTC) or under **Next starts** (`orch` 44-46).
10. Settings and defaults, in one table: write target (`branch-review` or `default-branch`, default `branch-review`), left-out setting (off), overlap policy (`reject`), how late a missed start may begin (`1m` to `7d`, `1h`).
    - Sources: `orch` 63-70; `models.py:1259` and `1291-1292`.
11. Why a request is refused. One table: `schedule-cron-invalid`, `schedule-timezone-invalid`, `schedule-name-in-use`, `schedule-exists-for-configuration`, `credential-not-found`, `schedule-branch-declared`, `schedule-left-out-not-applicable`, each with the cause and the fix.
    - Also `503 orchestration-unavailable` and the CLI message `warning: this schedule is not yet handed to the task manager`: the page quotes the message and says the task manager is Prefect.
    - Sources: `orch` 44-61, 121-125, 154-155. The HTTP API codes are checked against `docs/docs/reference/sync-http-api.mdx` lines 497-499 and 679 (not read in full).
12. Related pages: "Review changes in a Proposed Change", "Manage schedules", "Start syncs from cron, CI or an orchestrator".

## Deliberately elsewhere

Pause, resume, change, delete, take over, and checking that a schedule ran: "Manage schedules". Every field of the schedule routes: the HTTP API reference. The 162 lines that describe each schedule screen (`orch` 295-453): web interface tabs only where a step needs them.

## Terminology

"Sync", "sync configuration", "schedule", "owner", "left-out setting". `orch` says "run" and "sync project": not used. "Branch review" and "default branch" are the product's own values and stay in code format when they are values. The Infrahub concept is "Proposed Change" (capitalized).

## Gate summaries

Step 0 (triage). New feature docs. Missing: the "Plan only" scope (question 1), and which Sync permissions the worker's Infrahub account needs is stated in `orch` 128-137 only from the Infrahub source code, with no run using a limited account. Route: Steps 1, 2, 2.7, 3. One pull request.
Rules read since the last gate: same set as the Step 0 gate of `automated-syncs-overview.md` (read once for the group).

Step 2 (audit). Read: `orch` in full; `reference/sync-http-api.mdx` lines 100-120 and 1993-2010. The existing page is long and mixes creation, review, operation and recovery. Weakest part: the settings are spread over 80 lines before the reader sees why they matter. Not read: the Infrahub exemplar `events/event-rules.mdx`.
Rules read: same as the Step 2 gate of the overview outline.

Step 2.7. Code accuracy pass: defaults and the failure count checked in `models.py` as listed above. Not checked against the code: the seven refusal codes (checked only against `orch`), the 500-start limit and five-minute on-time window (`orch` 183-189, left out of the outline as detail), the permissions for branch review. Comparable docs: not read (token limit). Domain lifecycle: create, change, pause, resume, delete, take over, stop, missed start, all covered on this page or "Manage schedules".
Rules read: same as the Step 2.7 gate of the overview outline.

Step 3. This file. Scope options: the change asked for (a how-to with settings, about 120 lines) or the fuller rework (adds the missed-start cases and "Plan only", about 160 lines). Recommendation: the fuller rework, because a reader of a scheduled sync cannot ask what happened to a missed start. One pull request.
Rules read: same as the Step 3 gate of the overview outline.

Steps 9 and 10 (draft round). Draft: `docs/docs/automated-syncs/schedule.mdx`. Checks: build passed, rumdl and Vale clean, subject walk 52 and verb walk 18 in `automated-syncs-schedule.checks.md`. Open questions 1 to 4 became TODO comments and their facts are kept out of the prose, except one sentence on edits deleted by the next sync. Rules read: same as the Steps 9 and 10 gate of `automated-syncs-overview.md`.

## Open questions

1. Does the page cover "Plan only" schedules? The plan lists them only under corrections (plan 1925); `orch` 225-253 describes them.
2. Does the page state the permissions that branch review needs and that the default branch of Infrahub must be `main`, or does only "Review changes in a Proposed Change" state them? Source: `orch` 128-137.
3. Which page covers the cases where a start has no Prefect flow run and does not run? Source: plan 1927; `orch` 202-223.
4. Which write targets does a schedule offer when the destination is a system other than Infrahub, for example one with no branches? Source: plan 1928.
5. Whether validation VAL-13 ran is not known (plan 1927, roadmap INFP-656 "Status"). Does the page state a tested limit? Neither the plan nor the code says one.

## Revision round (this pass)

Rules read since the last gate: all files of the skill's Start, Research, Plan, Draft, Build and Ship rows (gate-discipline, step-0, step-0.5, step-1, step-2, step-2.7, domain-lifecycles, no-customer-pii, corrections-ledger, step-3, docs-navigation-map, product-terminology, step-4, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, step-6, step-8, audit-rigor, spec-drift, step-9, step-10, step-11). Not read: overview-page-content (page is a how-to, not an introducing page), step-5 and step-7 (no sidebar or URL change), step-2.5 (no recommendations doc), section-wide-migration, pattern files.

Findings and changes, each checked in code at the branch head:
- The file held the new draft (lines 1-126) followed by about 155 lines of the older combined page that repeated it. The tail was removed; its facts that belong to "Manage schedules" (stop reasons, owner, resume) are there already.
- "The Sync API is not involved in a start" was wrong in general: the worker asks the Sync API for credential values (`service/credential_client.py`) and, for branch review with a stored-credential destination, for the earlier Proposed Change states (`service/flow.py:1085-1088`). Corrected.
- API and Python examples used `config_id: from-netbox`; a `config_id` is an identifier such as `20261005T1200-1234abcd` (`mapping/register-and-validate.mdx`). Corrected; Python client tab added.
- Refusals added: `configuration-version-not-found`, `schedule-version-not-valid-for-adapter`, `schedule-plan-write-settings` (`service/schedules.py:614-618,1484,1528-1551`).
- Destination wait generalized from Infrahub to the destination (`service/flow.py:923-967`).
- TODO on the review workflow replaced by a link to "Review changes in a Proposed Change"; TODO on "Plan only" resolved (code and web form offer it); TODO on other destinations resolved (`destination-has-no-branches`; default-branch writes directly).
- Left in the TODO: starts with no Prefect flow run (not verifiable from the code read).
