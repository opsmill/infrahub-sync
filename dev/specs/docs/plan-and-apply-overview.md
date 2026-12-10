# Outline: Overview of the Plan and apply section (`docs/docs/plan-and-apply/overview.mdx`)

Status: outline only, written 2026-12-09. For the plan entry "Overview of the Plan and apply section" ([Plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), line 1561).

## Source abbreviations

- **Plan**: the [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), cited by line of its text export (`plan.txt`).
- **RAS**: `docs/docs/plan-and-apply/running-a-sync.mdx` at the head of `docs/v3-adapter-pages` (1049 lines). The plan cites older commits (`a1480626`, `1975ba96`); the lines below are the lines at this head.
- **ORCH**: `docs/docs/automated-syncs/orchestration.mdx` at the same head.
- **CLI**: `infrahub_sync/cli.py`. **Exec**: `infrahub_sync/execution.py`. **Service**: `infrahub_sync/service/service.py`.
- **UI**: files under `frontend/src/features/`.
- **Tutorial**: `docs/docs/tutorials/netbox-demo-to-infrahub.mdx`.
- **ADR 0071**: `dev/adr/0071-plan-approval-is-removed.md` (PR #471). No page describes `approve` or `INFRAHUB_SYNC_REQUIRE_APPROVAL`.
- **Sidebar today**: `docs/sidebars.ts` line 70 lists only `plan-and-apply/running-a-sync` in this section. The three how-to pages and the overview are not in the sidebar yet; this outline changes no file other than itself.

## Decision summary

- **Kind of work:** new feature docs (a new page; the plan marks it `missing`, Plan 1561).
- **Recommended scope:** one page of 60 to 90 lines, no commands and no output (Plan 1606). A longer page would repeat the task pages.
- **Page type:** overview of a section with a choice between three ways to sync (Plan 1563). Model page: `graph-traversal/overview.mdx` in the Infrahub documentation (capability lead, a paragraph for each mode, a "when to use each" table), 72 lines (Plan 1564). Not opened in this task: the Infrahub documentation is not in this worktree.
- **Placement:** `docs/docs/plan-and-apply/overview.mdx`, first page of the "Plan and apply" sidebar category. Sidebar and redirect changes are for the build step, not this outline.
- **Questions that block drafting:** two. When the destination is not Infrahub (Plan 1608, open question 25), and confirmation of when each of the first two ways fits (Plan 1589). See "Open questions".
- **What the research changed:** the plan says "plan approval is removed" and says a reader may expect an approval step. RAS 21-25 and ADR 0071 confirm there is none, so the page states in one sentence where a second review happens instead of describing a role split.

## Gate summaries

The user is not available. Each gate summary is written here and the work continues, as the brief says.

### Gate 1: kind of work and inputs

- **Kind of work:** new feature docs. The page does not exist, and the only sources are the plan entry, RAS and the code.
- **What is missing:** the plan entry names its own `[CLAUDE RECOMMENDED]` items; they are listed under "Open questions". No page in the product documents (capabilities page, roadmap, discovery brief) was re-read for this outline; the plan entry's quotations of them are used as the source.
- **Route:** Step 1, 2, 2.7, 3. Step 2.5 (spec review) is skipped by name: the plan entry is the approved structure, and its placement is checked against `04-infrahub/docs-navigation-map.md` at the outline gate instead of at a separate spec-review gate.
- **Pull requests:** one pull request for the section is the proposal; the user confirms at the outline gate. Not known whether the user agrees.
- **Repository:** `git remote get-url origin` is `opsmill/infrahub-sync`, a satellite repository. Docs root `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in `docs/docusaurus.config.ts`. The Infrahub navigation map does not decide placement here; the plan does.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: audit of existing content

- **Pages read:** RAS in full by section (headings at lines 40-997), `ORCH` lines 76-165. No overview page exists today; `plan-and-apply/` holds only `running-a-sync.mdx`. RAS opens at line 5 with the CLI and the Sync API, then lists the six steps (lines 9-16). It has no statement of what a plan is that a reader can find before the commands; the nearest is RAS 164-167 (`plan` waits, prints `run_id`, `plan_checksum` and counts).
- **Inbound links, tutorial shape:** the pages are how-to or overview pages, not tutorials.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`. Step 1 (branch, clean tree, baseline build): branch `docs/outline-section-plan-and-apply` created from `origin/docs/v3-adapter-pages`; the baseline build was not run because the brief limits this task to outlines.

### Gate 3: comparable documentation and gaps

- **Comparables:** NetBox, Nautobot and Terraform-style plan and apply documentation were not read in this task (token budget). Not done, and listed under "Not done". The structure comes from the plan's model page.
- **Code accuracy pass:** done for the behaviors listed under "Verified against the code". The lifecycle of a sync run (plan, review, verify, apply, withdraw, resume, schedule) was worked through; see "Lifecycle check".
- **Customer and personal data:** none in this outline. The plan's quotations of a named colleague are not carried into the page content; the page content attributes nothing to a person.
- **Corrections ledger:** no user corrections in this session. Two corrections from the plan carry over: no page describes plan approval, and the plan summary counts changes by action and by kind, not by site.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 4: outline

- **Decisions that need the user (named items):** scope (one page, 60 to 90 lines; recommended), placement (first page of the section), the why-layer (below, sourced), pull request scope (one pull request for the section). The two blocking questions are under "Open questions".
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Required reads not done, with the reason: none of the Draft, Build or Ship rows (outlines only, no drafting); `03-patterns/decision-rules.md` and the pattern files (the plan fixes the structure as a section of four pages, so no new pattern is chosen).

## Verified against the code

- A plan is saved and written only by `apply`: RAS 164-166 ("It writes nothing to the destination"); the worker saves the plan. `apply` compares the checksum with the saved plan and refuses a mismatch before writing (RAS 482-484).
- Apply does not read the source again or compute a new plan: RAS 482-484 ("The CLI never reads or builds a local plan"). The plan entry quotes the discovery brief for "apply does not re-extract or re-plan" (Plan 1577); not re-read here.
- Deletes: the plan lists them and apply never runs them: RAS 340-344, ADR 0004 (linked in RAS 372).
- Left-out records: RAS 169-173, 346-358.
- `sync` creates a plan and applies it in one run: RAS 964-979. The plan is saved before the first write (RAS 977-978). A plan that left records out stops the sync (RAS 983-995; `CLI` line 2243-2246 exits with code 1).
- Branch review applies to schedules only: ORCH 80-85; plan entry says manual syncs are planned (INFP-655, Plan 1588). Not known from code whether that has changed since; ORCH 78-137 describes schedules only.

## Page outline

Sources are given for every line. Items marked **[recommendation]** are reasoning for the user or the product owner to confirm, not sourced fact.

| Section | What the page states | Source |
| --- | --- | --- |
| Opening (2 to 3 sentences) | Before a sync writes to Infrahub, Infrahub Sync calculates a plan, the list of every node the sync creates or updates and every relationship it changes, and saves it. The reader reviews that plan, and then chooses between three ways to write it. The page does not open with the word "use". | Plan 1569; RAS 164-167 |
| Why a team uses a plan | A team that loads data into Infrahub under a change process needs to find problems before they reach Infrahub, and to show that the changes written are the changes that were reviewed. In version 2 the list of changes appeared in the terminal and was calculated separately from the sync, so the two could differ. Now the plan is saved and the apply writes that plan. | Plan 1567 (cites the capabilities page, the discovery brief requirement 3 and INFP-653; not re-read here). The sentence about version 2 comes from the plan entry only. |
| What a plan is | The list of changes, calculated before any write, saved with the sync, identified by a checksum. Applying writes the saved plan; it does not read the source system again or calculate a new plan. | RAS 164-167, 482-484 |
| What a plan lists and does not apply | Deletes are listed and never applied. Source records that cannot be written are left out of the plan, each with its reason, and records that depend on them are left out too. | RAS 169-173, 340-344, 346-358 |
| The three ways to sync | A table with these rows. **Create, review and apply a plan**: someone checks each change before it reaches Infrahub. **Sync in one step**: `sync` creates a plan and applies it without a pause; the person confirms the destination and branch first, `--yes` skips the question in scripts, and the sync stops after the plan when records were left out. **Send the changes to an Infrahub branch with a Proposed Change**: the team reviews the changes in Infrahub; only scheduled syncs can do this today. Columns: what happens, who reviews and where, what it needs. | Plan 1584-1590; RAS 964-995; ORCH 80-85; CLI 2205-2250 |
| When each fits | **[recommendation]** Reviewed plan when someone must check the exact changes before they are written. One step when nobody needs to check the changes first. Proposed Change when a second person must review the changes in Infrahub before they reach the default branch. Only the last sentence is sourced (PR #471 text, quoted in Plan 1595); the first two come from RAS 996-1000 at the plan's commit and the tutorial (Tutorial 337-339), as the plan says. | Plan 1589, 1592-1595 |
| Review by a second person | Infrahub Sync has no approval step. A schedule with branch review sends the changes to Infrahub as a Proposed Change, where the team reviews and merges them. | RAS 24-25; ADR 0071; Plan 1592-1595 |
| What Infrahub Sync does for the reader | Saves every plan with the record of its sync, so the plan can be read later, also after a sync in one step. | RAS 977-978; Plan 1597 |
| Where to go next | Links: the three task pages; "Schedule syncs" (automated syncs); "Recover a failed sync" (sync history and recovery); the Mapping section for which source records become which nodes. | Plan 1599-1607 |

Not on the page (Plan 1602-1605): commands, options and output (task pages and CLI reference); resuming a stopped apply ("Recover a failed sync"); mapping.

## Open questions

1. When each of the first two ways fits (reviewed plan; one step) is stated only in RAS at the plan's commit and the tutorial. The product owner confirms or corrects it. (Plan 1589)
2. When the destination is not Infrahub, what does the page say? Plan 1608 and Plan 1672 say Infrahub Sync is being changed to write to other systems. Not known. The page as outlined says "Infrahub" throughout.
3. Is "a person who has registered a sync configuration and is about to write its data, or who decides how their team syncs" the reader? Marked as a recommendation in the plan (Plan 1565).
4. May the page name a planned feature (manual syncs through a Proposed Change, INFP-655) in release documentation? The plan says yes, in one sentence (Plan 1588). The user confirms.

## Not done

- No external documentation was read (comparison of plan and apply flows). No page text from the capabilities page, roadmap or discovery brief was re-read; their claims are cited through the plan entry.
- The model page `graph-traversal/overview.mdx` is in another repository and was not opened.
- No build or lint was run.

## Lifecycle check

Operations of a run, from the CLI commands in `infrahub_sync/cli.py` (plan, `runs plan`, `verify`, `apply`, `runs cancel`, `runs resume`, `sync`) and RAS:

| Operation | Covered by |
| --- | --- |
| Create a plan | Create, review and apply a plan |
| Review a plan, including left-out records and deletes | Create, review and apply a plan |
| Verify | Create, review and apply a plan |
| Apply, with the checksum and the left-out confirmation | Create, review and apply a plan |
| Withdraw by cancelling | Create, review and apply a plan |
| Sync in one step | Sync without a review step |
| Resume an interrupted apply | "Recover a failed sync" (another section); each page links to it |
| Start at fixed times, with or without branch review | "Schedule syncs" (automated syncs); the Proposed Change page covers branch review |

## Mapping to sources (re-open these section by section when drafting)

- Plan lines 1561-1608; RAS 5-25, 157-183, 340-358, 482-484, 962-995; ORCH 78-137; CLI 2205-2250; ADR 0071; Tutorial 337-339.

## Drafting gate summaries (Steps 4 to 10)

- **Drafted** at `docs/docs/plan-and-apply/overview.mdx`. Deviations from this outline, for the user to confirm (spec drift): sections not sourced here carry a `TODO` comment and keep the fact out of the prose; the page is shorter than the planned length (overview 50 lines against 60-90, reviewed-plan page 138 against 150-200) because the unsourced items are deferred; the overview title is "Plan and apply a sync" for the sidebar label "Plan and apply".
- **Step 9 audit passes:** factual (final text re-checked against `cli.py`, `service.py`, `RunActions.tsx`, `StartRunDialog.tsx`, running-a-sync.mdx and orchestration.mdx), placement (path as outlined; no sidebar edit by instruction), customer data (none), voice failure modes and the naturalness read, terminology, corrections ledger (none), overview page content (overview page only), thin input (named in the TODO comments). Subject and verb walks: `dev/specs/docs/plan-and-apply-overview.checks.md`.
- **Step 10:** group PR description at `dev/specs/docs/plan-and-apply.pr.md`.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-11-lint-commit-push.md` (no sidebar or redirect edit; commit per the group brief).

## Revision round (2026-12-10): gate summaries and changes

Kind of work: smaller update with a full rewrite of unsourced parts (the page exists). Route: Steps 0 to 4, 6, 8, 9, 10; Steps 5 and 7 skipped by name (no sidebar or redirect change; the coordinator merges); Step 11 push and PR skipped by the brief.

- **Gate 1 to 3 (research):** all required rule files read in full with the Read tool. Facts checked against the code at the branch head: `service.py` 765 and 858 (checksum refusal before writing), `execution.py` 879-886 (apply locates the saved plan before building a destination), `cli.py` 2269-2286 (`sync` confirmation names the destination and, only when it has one, the branch), `cli.py` 2340-2390 (`sync` exits 1 on `left-out-review-required`), `cli.py` 162-170 and 3361-3395 (schedule options `--plan-only`, `--write-to-default-branch`, `--write-when-left-out`, branch review default), `service.py` 1100-1125 (`scheduled-run-not-appliable`), `configuration/runtime.py` 45-65 (only the `infrahub` adapter has branches), `schedule_admission.py` 455-491 (`destination-has-no-branches` for branch review), `potenda/__init__.py` 1155 (deletes only where the destination side is complete), `dev/adr/0004`, ADR 0071, vocabulary file.
- **Gaps found by the code pass and fixed:** (1) the old table said the first two ways are for "syncs that you start" only; a schedule can also be plan-only (reviewed apply) or write to the default branch (one step). (2) The page said nothing about a destination that is not Infrahub; resolved from spec 036 code (no branch, branch review refused) and #479 per the brief. (3) The old deletions line did not say when deletions are not listed.
- **Why-layer:** sourced from the plan entry's situation (plan line 1567, which quotes the capabilities page, discovery brief requirement 3 and INFP-653); the TODO that asked the owner to confirm it is removed. The two "when each fits" sentences stay marked: only the tutorial states them (already an open question).
- **Comparables (Step 2.7):** not read again in this round beyond the outline's; Terraform plan/apply and NetBox/Nautobot not consulted. Named as not done.
- **Rules read (all rows of the required reads table that apply):** `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `03-patterns/decision-rules.md` and the pattern files (not in this page's row), `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change).
- **Corrections ledger:** none this session; carried over: no plan approval; "sync configuration", not "package".
