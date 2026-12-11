# Outline: Best practices for running syncs in production

Status: outline for review. Nothing is drafted. The page is `docs/docs/guides/best-practices.mdx`, which does not exist.

Plan: [Infrahub Sync 3.0 documentation plan][plan], entry at lines 2650–2700 of the plan text.

## Decision

The plan asks for a rule and a reason for each production choice, and says no source gives the recommendations: the
best-practices questions page has 43 questions and none is answered (plan line 2698). The page can therefore state only
what the product does, plus the reasoned recommendations that a maintainer confirms.

Scope options:

- **A page of 120 to 180 lines in which each practice is a rule, a reason and a link, written only where a source or a
  confirmed answer exists; the rest are named open questions (recommended).** The reason: the accuracy rule forbids
  presenting unsourced best practice as fact (Step 2.7), and the plan sets this length (plan line 2696).
- **A shorter page of 50 to 70 lines with the facts only** (what the product does by default, the limits, the five-failure
  stop). It is accurate today but gives the reader no rule to follow. It fits if the product owner cannot answer by the
  release.

Pattern: single explanation page with recommendations. One pull request for the group.

## Gate summaries

### Triage

- Kind of work: **new feature docs**. The plan marks it `[missing]`.
- What I have: the plan entry, the current schedule page, `integrations/infrahub.mdx`, the code for the schedule stop.
  The best-practices questions page (Notion) is not read; the plan gives its question numbers (Q1–Q43) by topic.
- What is missing: every recommendation. Benoit and the solution architects supply them (plan line 2698, open question
  20). The questions to answer first are Q2, Q17, Q24 and Q27.
- Route: Step 1, Step 2, Step 2.7, Step 3 (Step 2.5 skipped: the plan is the approved structure).
- Pull requests: one for the group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Repository and pre-flight

Repository `opsmill/infrahub-sync`, docs in `docs/docs/`, sidebar `docs/sidebars.ts`, default branch `main`. Branch
`docs/outline-section-guides-a` from `docs/v3-adapter-pages` (`24b945dac`). Baseline build skipped.

### Audit (Step 2)

No page exists. Product behavior the page can state, verified:

| Fact | Source |
| --- | --- |
| A scheduled sync writes to a review branch by default; the Proposed Change is the review. | `automated-syncs/orchestration.mdx`:67, 82–85 |
| A start is skipped while another sync of the same configuration runs (default `reject`); `queue` holds at most one start. | `orchestration.mdx`:69, 163–172 |
| A schedule stops after five failed syncs in a row; interrupted and ambiguous runs count. | `orchestration.mdx`:263; `infrahub_sync/product_store/models.py`:1440 |
| A schedule stops when its owner's account is disabled or deleted. | `orchestration.mdx`:250–253, 262 |
| No notification is sent for a scheduled sync. | `orchestration.mdx`:457–459, 669–671 |
| A schedule does not run a failed start again. | `orchestration.mdx`:674–675 |
| Each sync reads the source and the destination in full and writes only the differences. | `orchestration.mdx`:628 |
| `protect` is off by default; `source` and `owner` name a node and are set on values the sync creates. | `integrations/infrahub.mdx`:87, 150–168 |
| A plan records its import account; apply refuses a plan made with another account. | `integrations/infrahub.mdx`:122–125 |
| A configuration has at most one schedule that is not deleted. | `orchestration.mdx`:14, 50 |
| Apply does not run deletes; the plan lists them. | `plan-and-apply/running-a-sync.mdx`:340 |
| A schedule version that declares its own destination branch cannot use branch review. | `orchestration.mdx`:123–124 |

The plan's large sync claim, "a plan of about 88,000 records was 66.5 MiB, over the 64 MiB limit" (plan line 2684), is not
verified. The code names a limit of 64 MiB for a stored bundle (`docs/docs/reference/durable-product-records.mdx`:494),
and `infrahub_sync/service/service.py`:156 mentions a plan of about 88,000 operations only in a comment about a cache. No
file I read shows that the plan was refused for its size. See question 6.

Not found: a limit on the number of sync configurations per account, and any setting that makes configurations refer to
each other (Q23). Not known.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs and lifecycle (Step 2.7)

- Model page: `generators/modular-best-practices.mdx` in the Infrahub documentation (300 lines), not re-read; the plan
  describes numbered practices with a rule and a reason each (plan line 2653).
- Comparable: Meltano "run in production" in its lifecycle ordering (plan line 304), not re-read.
- Schedule lifecycle (`orchestration.mdx`:278): create, change, pause, resume, delete, take over; plus the stop states.
  The page covers the stop and recovery choices, and links "Manage schedules".
- Adjacent mechanism: "Keep Infrahub current from a system another team owns" covers one source system in order; this
  page covers choices across several.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Outline

Corrections ledger: no user corrections yet.

### Placement

`guides/best-practices.mdx`, group "production" of the Guides section, explanation with recommendations.

### Page sections

Each section is one practice: a rule, the reason, a link. The status column says whether the rule is sourced or waits for
an answer. "Open" sections state the question in the draft only if the product owner leaves it unanswered.

| Practice | Rule and reason the page states | Sources | Status |
| --- | --- | --- | --- |
| 1. Decide which system owns which data (Q1–Q6) | By kind, by attribute or by group of nodes; a node that matches a source record is overwritten from the source. `protect` marks values the sync wrote. One Infrahub account for each sync configuration. | `guides/netbox-nautobot-side-by-side.mdx`:38, 77; `integrations/infrahub.mdx`:87, 158–164, 122–125 | Facts sourced; the rule to use one account for each configuration and the choice of ownership unit are open (Q1–Q6). |
| 2. How often to sync (Q7–Q12) | Each sync reads both systems in full, so a shorter interval repeats the read more often; check that a sync ends before the next start. | `orchestration.mdx`:619–628 | Sourced. |
| 3. When to write to a review branch (Q13–Q21) | Branch review by default; the default branch when nobody needs to review. Review decides who checks a change before it reaches Infrahub. Left-out records stop a default-branch sync unless the left-out setting is on. | `orchestration.mdx`:67, 82–161 | Behavior sourced; when to choose each is open (Q17 first). |
| 4. How to split work between sync configurations (Q22–Q26) | One source for each sync configuration; a failure in one does not stop the others. | plan line 2674 (`adapters/choosing-an-adapter.mdx` lines 80–82 at the plan's commit; the page moved) | Open: Q23 (refer to each other) and Q24 (two configurations writing different attributes of one node) are not known. |
| 5. What to monitor and which recovery to choose (Q27–Q35) | No alert is sent; check schedules; a schedule stops after five failed syncs in a row or when its owner's account is disabled; a failed start is not run again. Links "Recover a failed sync". | `orchestration.mdx`:250–276, 455–473, 674–675 | Facts sourced; recommended monitoring is open (Q27). |
| 6. Large syncs (Q36–Q39) | Links the planned page "Run large syncs". States only the limit once verified. | plan line 2684; see audit | Open: figure not verified. |
| 7. One-time migration or continuous sync (Q40–Q43) | Identifiers final before the first production sync; rehearse on a branch; when ownership of a kind moves to Infrahub. Links "Migrate from NetBox or Nautobot". | plan lines 2688–2691; `guides/migrate-from-netbox-nautobot.mdx` | Open: Q40–Q43 unanswered. |

Opening: the situation (plan line 2656): a team that puts syncs into production makes its own choices with no guidance,
and other automation depends on the sync. Sourced to the discovery call and the April shaping brief (plan line 2657).
Result: the reader has a rule and a reason for each choice, and knows which choices are not decided.

What Infrahub Sync does without the reader: a scheduled sync writes to a review branch and skips a start while another
sync of the same configuration is in progress (`orchestration.mdx`:67, 163–172).

Length: 120 to 180 lines in the plan. With only sourced rules, about 90 to 120. Each practice has no commands; links to
task pages (plan line 2696).

What the research changed: practices 2, 3 and 5 can be written now from sourced behavior. Practices 1, 4, 6 and 7 wait
for answers.

## Sources

1. [Plan][plan], lines 2650–2700.
2. `docs/docs/automated-syncs/orchestration.mdx`, `docs/docs/integrations/infrahub.mdx`,
   `docs/docs/plan-and-apply/running-a-sync.mdx`, lines as cited.
3. `infrahub_sync/product_store/models.py`:1440.
4. [Best practices questions](https://app.notion.com/p/42a228b8302581a49711ccf04abcdf1b), Q1–Q43, via the plan; not read.
5. [April shaping brief](https://app.notion.com/p/f38228b8302583ffa1cc01f8011b715a), [discovery call](https://app.notion.com/p/184228b8302583fd9ea601a0235db6fb),
   [NetBox discovery brief](https://app.notion.com/p/ff4228b8302582ca9aff816e12b83a6c), via the plan.

## Questions only the product owner or a maintainer can answer

1. What are the recommended answers to Q2, Q17, Q24 and Q27 (plan line 2698)? Without them, practices 1, 3, 4 and 5 have
   no rule.
2. Does a sync change attributes that its mapping does not name (Q2)?
3. Can sync configurations refer to each other (Q23)? Can two configurations write different attributes of the same node
   (Q24)?
4. Which monitoring does the team recommend, given that no alert is sent (Q27, INFP-777 not decided)?
5. Should the page recommend one Infrahub account for each sync configuration (plan line 2659)? The code records one
   import account for each plan (`infrahub.mdx`:122–125) and does not require it.
6. Where does the "about 88,000 records, 66.5 MiB, over the 64 MiB limit" figure come from, and which limit does it
   exceed (plan line 2684)? The code names 64 MiB for a stored bundle only (`durable-product-records.mdx`:494).

[plan]: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93

## Gate summary: pre-PR audit (Step 9) and PR description (Step 10)

Page drafted at `docs/docs/guides/best-practices.mdx`. Checks: build passed (one run for the group, no broken links); `rumdl check` found no issues; Vale reported 0 errors and 1 warning (sentence case of "NetBox and Nautobot" in the overview heading, kept because both are product names); the manual word check for simple, easy and just found no match. Subject and verb walks are in `dev/specs/docs/guides-best-practices.checks.md`. Facts were re-checked against `automated-syncs/orchestration.mdx`, `integrations/ipfabric.mdx`, `integrations/slurpit.mdx`, `integrations/infrahub.mdx` and `plan-and-apply/running-a-sync.mdx`. Open questions are TODO comments in the page; the group PR text is `dev/specs/docs/guides-a.pr.md`.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Round 2 (single-page revision against the code)

Kind of work: revision of an existing page (new feature docs sources). Repository `opsmill/infrahub-sync`, branch `docs/page-guides-best-practices` from `origin/docs/v3-sidebar-sections`.
Corrections ledger: none from the user.

What the code changed:
- Q2 answered: the payload is built from mapped fields (`plan/derive.py` 848-852) and the Infrahub adapter touches no unmapped field (`adapters/infrahub.py` `apply_planned_operation` docstring). Practice 1 states it. The same TODO remains on `guides/keep-in-sync.mdx` and `guides/netbox-nautobot-side-by-side.mdx`.
- Q23 answered: a `reference` names a kind that the same configuration maps (`reference/schema-mapping.mdx` line 95); no setting links configurations. Practice 4.
- Q24 partly: different mapped attributes do not collide; the same attribute is last-writer. Open: whether each plan lists the other configuration's nodes as deletes.
- Size: plan checkpoint is a bundle of at most 64 MiB (`product_store/bundle.py:54`, `service/checkpoints.py:84-110`, `service/flow.py:1664`). Record count and the shown error remain unknown.
- Recovery text corrected to outcomes `failed` and `ambiguous` (the old text said to create a fresh plan after any failed write).
- Added: worker asks the Sync API for credential values; the schedule keeps its version; the adapter-refusal exception is described on the manage-schedules page.
- Wrong link text fixed: "Schedule sync runs" was the title of no page.

Rules read since the last gate: all files of the Start, Research, Plan, Draft, Build and Ship rows except `03-patterns/comparison-page.md`, `single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-shape-test.md` (not a comparison, hub or tutorial page), `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change), `step-2.5-spec-review.md` (the plan is the approved structure).
