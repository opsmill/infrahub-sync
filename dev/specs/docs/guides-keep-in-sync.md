# Outline: Keep Infrahub current from a system another team owns

Status: outline for review. Nothing is drafted. The page is `docs/docs/guides/keep-in-sync.mdx`, which does not exist.

Plan: [Infrahub Sync 3.0 documentation plan][plan], entry at lines 2293–2347 of the plan text.

## Decision

No page leads a reader from "another team runs my source system" to a schedule that keeps Infrahub current. The task
page `automated-syncs/orchestration.mdx` (684 lines) holds the schedule facts, and its sources for ownership are on
`guides/netbox-nautobot-side-by-side.mdx` and `reference/schema-mapping.mdx`.

Scope options:

- **How-to guide of 60 to 90 lines, five decisions and six actions, one short filter example (recommended).** The plan
  sets this length (plan line 2343). The reason: the reader needs the order of decisions, and each setting is already
  explained on "Schedule syncs".
- **Guide that also repeats the schedule settings.** About 150 lines. It duplicates the task page; the plan puts the
  overlap policy and the late start limit on "Schedule syncs" (plan lines 2339–2342).

Pattern: single how-to page. One pull request for the group.

## Gate summaries

### Triage

- Kind of work: **new feature docs**. The page is `[missing]` in the plan.
- What I have: the plan entry, the current schedule page, the code for schedule stops, the filter reference.
- What is missing:
    - how teams split ownership of data: the plan asks the product owner (plan line 2345); no source says.
    - whether a sync changes attributes that its mapping does not name (plan line 2346, best-practices Q2): not known.
- Route: Step 1, Step 2, Step 2.7, Step 3 (Step 2.5 skipped: the plan is the approved structure).
- Pull requests: one for the group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Repository and pre-flight

Repository `opsmill/infrahub-sync`, docs in `docs/docs/`, sidebar `docs/sidebars.ts`, default branch `main`. Branch
`docs/outline-section-guides-a` from `docs/v3-adapter-pages` (`24b945dac`). Baseline build skipped.

### Audit (Step 2)

The plan's line numbers refer to commit `7013bdf6`. The current page `docs/docs/automated-syncs/orchestration.mdx` has
moved them. Verified against the current file:

| Plan claim | Where it is now | Result |
| --- | --- | --- |
| A schedule writes to a branch named `sync/<schedule>-…` and opens a Proposed Change, and closes the earlier one | `automated-syncs/orchestration.mdx`:82–101 | Matches. The branch is `sync/<schedule name>-<YYYYMMDD>-<6 hexadecimal characters>`. |
| An edit on that branch is deleted by the next run unless the Proposed Change is approved first | `orchestration.mdx`:116–119 | Matches. |
| Skips a start while an approved Proposed Change is not merged | `orchestration.mdx`:108–110 | Matches (outcome `skipped-approved-change-open`). |
| Skips a start while another sync of the same configuration runs, by default | `orchestration.mdx`:163–172; default `reject` at line 69 | Matches. |
| No alert when a sync fails | `orchestration.mdx`:457–459 and 669–671 | Matches. |
| A schedule stops after five failed syncs in a row | `orchestration.mdx`:263; `infrahub_sync/product_store/models.py`:1440 (`MAX_CONSECUTIVE_FAILURES = 5`) | Matches. The count includes interrupted and ambiguous runs. |
| Cadence choices and the full read of both systems | `orchestration.mdx`:619–628 | Matches. |
| A node that matches a source record is overwritten from the source | `guides/netbox-nautobot-side-by-side.mdx`:38, 77, 80 | Matches. |
| Filters limit what a sync maps | `reference/schema-mapping.mdx`:184–224 (filters at line 194) | Not re-read in full; check at drafting. |

New since the plan:

- The web interface has a Schedules page that creates, changes, pauses, resumes, deletes and takes over schedules, and a
  schedule page with the state, next starts and history (`orchestration.mdx`:295–453). The plan's reader action 6 says
  "in the web interface or with the `schedules` commands", which is correct.
- A schedule can be a `plan` schedule, which saves a plan and writes nothing (`orchestration.mdx`:227–244). The guide can
  offer it for a reader who is not ready to write.
- Every signed-in account can create and change schedules (`orchestration.mdx`:234). The plan's wording needs no role.
- A schedule stops with `owner-not-found` when its owner's account is disabled or deleted (`orchestration.mdx`:250–253).
  The guide states this under "Check the schedule", because it is a second way a schedule stops.
- Nodes whose source records were deleted stay in Infrahub: the plan lists a delete and apply does not run it
  (`plan-and-apply/running-a-sync.mdx`:340).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs and lifecycle (Step 2.7)

- Model page: `git-integration/multi-environment.mdx` in the Infrahub documentation (93 lines), not re-read; the plan
  describes it (plan line 2296).
- Comparable: Meltano orders self-hosted guides by lifecycle: install, configure, sync, schedule, run in production
  (plan line 304). Not re-read.
- Schedule lifecycle from `orchestration.mdx`:278: create, change, pause, resume, delete, take over; a schedule
  also stops by itself. The guide covers create and check, and links "Manage schedules" for the rest, as the plan says.
- Adjacent mechanism the reader may choose instead: a cron job, CI or an orchestrator (`orchestration.mdx`:475–617).
  The guide links "Start syncs from cron, CI or an orchestrator" (plan line 2337).

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Outline

Corrections ledger: no user corrections yet.

### Placement

`guides/keep-in-sync.mdx`, in the group "other source systems" of the Guides section (plan lines 2267–2271), Diátaxis
quadrant how-to. Not a cross-repository page.

### Page sections

| Section | What it states | Source |
| --- | --- | --- |
| Opening: the situation | The team that uses Infrahub does not run the source system, and the team that runs it will not switch soon, so both stay in use. Before 3.0, a sync ran only when someone started it, so teams wrote their own cron jobs; when those stopped, Infrahub held old data. After this guide, changes reach Infrahub on a schedule through a Proposed Change. | plan line 2299; NetBox discovery brief |
| Decide which system owns which data | At every sync, a node that matches a source record is overwritten from the source, so an edit in Infrahub to that data is replaced. Agree with the other team which kinds and attributes each system owns. | `guides/netbox-nautobot-side-by-side.mdx`:38, 77, 80 |
| Map only the data the source owns | Today with filters in the sync configuration; one short filter example. Marking what a sync owns is planned after role-based access control (INFP-660) and is not in 3.0. | `reference/schema-mapping.mdx`:184–224; plan lines 2307–2310 |
| Create and review a plan once by hand | One paragraph and a link to "Run a sync". | plan line 2329 |
| Schedule the sync to a review branch | Branch review is the default (`orchestration.mdx`:67). The Proposed Change is the review. An edit on the branch is deleted by the next sync unless the Proposed Change is approved first. Names what the sync does on its own: syncs as the schedule's owner, writes `sync/<schedule>-…`, opens a Proposed Change, closes the earlier one, skips a start while an approved Proposed Change is not merged or while another sync of the configuration runs. | `orchestration.mdx`:24–29, 82–119, 163–172 |
| Choose how often | Every few minutes, hourly as a common default, daily, or on demand; each sync reads both systems in full. | `orchestration.mdx`:619–628 |
| Check the schedule | No alert is sent when a sync fails. A schedule stops after five failed syncs in a row, or when its owner's account is disabled; someone resumes or takes it over. Where to look: web interface, `schedules` commands. | `orchestration.mdx`:257–276, 455–473 |
| What the guide leaves open | Deleted source records stay in Infrahub; deleting them is planned. Without ownership rules, data missing from a filtered extraction could be read as a deletion. | plan line 2347; `running-a-sync.mdx`:340 |
| Related | Adjacent guides and task pages (plan lines 2335–2342). | plan |

Reader actions (plan lines 2327–2332): agree ownership; add filters and register again; create and review a plan; create
a schedule that writes to a review branch; review and merge each Proposed Change; check the schedule.

One filter example: short, from `reference/schema-mapping.mdx`:194. No full sync configuration, no command output (plan line 2343).

Length: 60 to 90 lines.

What the research changed: the plan names no `plan`-only schedule and no `owner-not-found` stop; both are added from
the current schedule page. The plan's line numbers are replaced by the current ones.

## Sources

1. [Plan][plan], lines 2293–2347.
2. `docs/docs/automated-syncs/orchestration.mdx`, lines as cited.
3. `docs/docs/guides/netbox-nautobot-side-by-side.mdx`:32–42, 75–80.
4. `docs/docs/reference/schema-mapping.mdx`:184–224.
5. `infrahub_sync/product_store/models.py`:1440.
6. [NetBox discovery brief](https://app.notion.com/p/ff4228b8302582ca9aff816e12b83a6c), [capabilities page](https://app.notion.com/p/ad3228b830258330bc3a81fe0bb242ab),
   [roadmap](https://app.notion.com/p/422228b830258110acc4c9b44af1b9cc), via the plan.

## Questions only the product owner or a maintainer can answer

1. How do teams split ownership of data when another team owns the source? (plan line 2345, "Benoit to confirm"). The
   guide's second section needs a real split to describe.
2. Does a sync change attributes that its mapping does not name (best-practices Q2, plan line 2346)? If it does,
   mapping only the owned data does not protect the other attributes, and the third section changes.
3. Is the proposed alert on failure (INFP-777) decided? The guide says "no alert" until it is.
4. Does the web interface create a schedule with the review-branch default? `orchestration.mdx`:72–76 describes the
   command and API; the web form is described at lines 365–407 and was not checked against the frontend.

[plan]: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93

## Gate summary: pre-PR audit (Step 9) and PR description (Step 10)

Page drafted at `docs/docs/guides/keep-in-sync.mdx`. Checks: build passed (one run for the group, no broken links); `rumdl check` found no issues; Vale reported 0 errors and 1 warning (sentence case of "NetBox and Nautobot" in the overview heading, kept because both are product names); the manual word check for simple, easy and just found no match. Subject and verb walks are in `dev/specs/docs/guides-keep-in-sync.checks.md`. Facts were re-checked against `automated-syncs/orchestration.mdx`, `integrations/ipfabric.mdx`, `integrations/slurpit.mdx`, `integrations/infrahub.mdx` and `plan-and-apply/running-a-sync.mdx`. Open questions are TODO comments in the page; the group PR text is `dev/specs/docs/guides-a.pr.md`.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Revision pass (page revised from the code at branch head)

Rules read: all files of the Start, Research, Plan, Draft, Build and Ship rows for a smaller update, except `03-patterns/*` (the page is a single how-to, not a hub), `step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change), `step-2.5-spec-review.md` (the plan is the approved structure).

Corrections to the earlier page, from the code:

- "Register the sync configuration again" was wrong: `configs register` creates a new configuration; an edit is a new version (`configs version`; `mapping/register-and-validate.mdx`). A schedule keeps the version it names (`ScheduleRecord.registry_version`).
- Unmapped attributes: a write carries only the mapped fields (`plan/derive.py`:848-852, `adapters/infrahub.py`:2065-2137). TODO resolved.
- Deletes: `derive_deletes` (`plan/derive.py`:892-970) lists a delete for every destination node of a mapped kind that no filtered source record matches, whoever created it. TODO resolved; deleting is planned (ADR 0004: "explicit deletion is designed separately").
- Branch review: branch created from `main`, Proposed Change to `main` (`service/branch_review.py`:47, 247-318); needs an Infrahub destination and no declared destination branch (`service/schedules.py`:1520-1543). The earlier Proposed Change is closed and its branch deleted after the new one opens, unless it is approved, merged or closed (`service/flow.py`:2940-2951, 3044-3092).
- Title and description of the Proposed Change: `service/flow.py`:2908-2926.
- Five failures: `product_store/store.py`:3902-3921, `_scheduled_run_verdict`:11071-11099.
- A start is skipped while any run of the configuration runs (`schedule_admission.py`:311-326).
- Full read: `service/flow.py`:543 `full_extract=True`; `reference/incremental-extraction.mdx`.
- Link text now uses target titles; "Schedule sync runs" pointed at the overview and now points at "Schedule syncs".
