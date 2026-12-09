# Outline: Review changes in a Proposed Change (`docs/docs/plan-and-apply/proposed-change.mdx`)

Status: outline only, written 2026-12-09. For the plan entry "Review changes in a Proposed Change" ([Plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), line 1731), marked `rewrite`.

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

- **Kind of work:** reorganizing existing docs, a rewrite. The content exists in ORCH 78-137 (branch review) and in the Tutorial (manual Proposed Change); the page gives the reader's workflow in 60 to 90 lines (Plan 1786).
- **Recommended scope:** the plan's. A fuller option, restating schedule creation and the left-out setting, would repeat "Schedule syncs" (Plan 1785).
- **Page type:** how-to (Plan 1733). Model page: `ipam/plan-changes-on-a-branch.mdx` in the Infrahub documentation, 37 lines; links to the Proposed Change and merge pages instead of repeating them (Plan 1734). Not opened here.
- **Placement:** `docs/docs/plan-and-apply/proposed-change.mdx`. The reader creates the schedule on "Schedule syncs" (automated-syncs section); this page covers only branch review.
- **Questions that block drafting:** none. Three need the user (Q1 to Q3).
- **What the research changed:** the schedule page of the web interface shows the review branch name and Proposed Change ID as text (UI `schedules/ScheduleSettings.tsx` 94-105 shows `ScheduleReviewBranch`), which matches the plan's correction (Plan 1788). The plan's reader says "who schedules a sync configuration or has already scheduled one"; ORCH 37-76 shows `branch-review` is the default write target when none is given.

## Gate summaries

The user is not available. Each gate summary is written here and the work continues, as the brief says.

### Gate 1: kind of work and inputs

- **Kind of work:** reorganizing existing docs, as a rewrite.
- **What is missing:** the plan entry names its own `[CLAUDE RECOMMENDED]` items; they are listed under "Open questions". No page in the product documents (capabilities page, roadmap, discovery brief) was re-read for this outline; the plan entry's quotations of them are used as the source.
- **Route:** Step 1, 2, 2.7, 3. Step 2.5 (spec review) is skipped by name: the plan entry is the approved structure, and its placement is checked against `04-infrahub/docs-navigation-map.md` at the outline gate instead of at a separate spec-review gate.
- **Pull requests:** one pull request for the section is the proposal; the user confirms at the outline gate. Not known whether the user agrees.
- **Repository:** `git remote get-url origin` is `opsmill/infrahub-sync`, a satellite repository. Docs root `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in `docs/docusaurus.config.ts`. The Infrahub navigation map does not decide placement here; the plan does.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: audit of existing content

- **Pages read:** ORCH 37-165 (create, the two write targets, the left-out setting). It is accurate and detailed but written for a schedule operator; the reader's question here is how to review. The tutorial's manual path is at lines 289-300 and 424-431 (grep only; not read in full).
- **Inbound links, tutorial shape:** the pages are how-to or overview pages, not tutorials.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`. Step 1 (branch, clean tree, baseline build): branch `docs/outline-section-plan-and-apply` created from `origin/docs/v3-adapter-pages`; the baseline build was not run because the brief limits this task to outlines.

### Gate 3: comparable documentation and gaps

- **Comparables:** Not done: comparable documentation (token budget). Infrahub Proposed Change pages are not in this repository; link targets there are not known (Q2).
- **Code accuracy pass:** done for the behaviors listed under "Verified against the code". The lifecycle of a sync run (plan, review, verify, apply, withdraw, resume, schedule) was worked through; see "Lifecycle check".
- **Customer and personal data:** none in this outline. The plan's quotations of a named colleague are not carried into the page content; the page content attributes nothing to a person.
- **Corrections ledger:** no user corrections in this session. Two corrections from the plan carry over: no page describes plan approval, and the plan summary counts changes by action and by kind, not by site.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 4: outline

- **Decisions that need the user (named items):** scope (60 to 90 lines; recommended), placement (as above), the why-layer (below), pull request scope (one pull request).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Required reads not done, with the reason: none of the Draft, Build or Ship rows (outlines only, no drafting); `03-patterns/decision-rules.md` and the pattern files (the plan fixes the structure as a section of four pages, so no new pattern is chosen).

## Verified against the code

| Claim | Verified at |
| --- | --- |
| A schedule's default write target is `branch-review`; the other is `default-branch` | ORCH 62-76 (table and text) |
| With branch review a run writes to a new branch `sync/<schedule name>-<YYYYMMDD>-<6 hexadecimal characters>` created from the default branch, with the date in UTC | ORCH 89-90 |
| No change in the plan: the run deletes the branch, outcome `no-change`; no Proposed Change | ORCH 91-92 |
| Left-out records: the run still writes the other records; the Proposed Change description gives counts and the command `infrahub-sync runs plan <run_id> --left-out` | ORCH 93-98 |
| Proposed Change title `Scheduled sync <schedule name> <YYYY-MM-DD HH:MM> UTC` | ORCH 95-96 |
| Earlier open Proposed Change is closed with the comment `Replaced by ...` and its branch deleted | ORCH 99-101 |
| An approved, unmerged Proposed Change stops the schedule from starting a run; outcome `skipped-approved-change-open` | ORCH 108-110 |
| A person's edit on the branch is deleted by the next run unless the Proposed Change is approved first or the edit is made on another branch | ORCH 116-119 |
| Verify, apply and resume are refused for a branch-review run (`scheduled-run-not-appliable`); a schedule for a version that declares its destination branch is refused (`schedule-branch-declared`) | ORCH 121-126 |
| Needs: Infrahub default branch `main` (`destination_default_branch_not_main`); object permissions `create` on `CoreProposedChange` and `CoreChangeComment`, `update` on `CoreProposedChange`; `delete_branch` only for a branch another account created. Tried with an administrator on Infrahub 1.11.9 only | ORCH 128-137 |
| Changing the write target or deleting the schedule leaves the open Proposed Change and branch; the answer names them in `open_branch` | ORCH 159-161 |
| The schedule page in the web interface shows the review branch, Proposed Change ID and run as text; no link into Infrahub | UI `schedules/ScheduleSettings.tsx` 94-105 (read to line 105 only; link absence per Plan 1769 and 1788, not fully re-read) |
| Manual path today: create a branch, apply the plan to it, open a Proposed Change in the Infrahub UI | Tutorial 289-300, 424-431 (grep only) |

## Page outline

| Section | What the page states | Source |
| --- | --- | --- |
| Opening | A team that reviews every change to Infrahub through a Proposed Change can send scheduled sync changes through the same review. The target branch does not change until someone merges. The review happens in Infrahub, not in Infrahub Sync, and it is the way to have a second person review a write. | Plan 1737; ORCH 80-85; ADR 0071 |
| Why use it | The team no longer creates the branch and opens the Proposed Change by hand, as the tutorial shows for a manual sync. Plan 1737 adds that with version 2, a merge through a Proposed Change could fail without an error and nothing linked a sync to its branch; that comes from the roadmap through the plan entry, not re-read. | Plan 1737; Tutorial 289-300 |
| Two write targets, and today's limit | A schedule writes to a review branch with a Proposed Change (default) or directly to the target branch. Only scheduled syncs can use a Proposed Change today; manual syncs are planned (INFP-655); for a manual sync the reader follows the tutorial. | ORCH 62-76, 80-85; Plan 1744 |
| What each scheduled run does | The numbered list: creates the branch, plans against it, deletes the branch when nothing changed, writes the plan (also with left-out records), opens the Proposed Change, replaces the earlier one. Where the left-out records are listed. | ORCH 87-104 |
| Review in Infrahub | Find the branch and the Proposed Change: the schedule page shows the branch name and Proposed Change ID as text with a link to the run, no link into Infrahub, so say where to look in Infrahub. Link to the Infrahub pages for review, approval and merge; do not repeat. | UI `ScheduleSettings.tsx`; Plan 1769-1772 |
| Before the next scheduled run | Unapproved Proposed Change: replaced, branch deleted, edits lost. Approved but not merged: the schedule starts no run until someone merges or closes it. To keep an edit: approve first or edit on another branch. | ORCH 106-119 |
| What the Infrahub account needs | Default branch `main`; the three permissions; the caution that only an administrator was tried. Without them the run writes the branch and records a failure when it opens the Proposed Change. | ORCH 128-137; Plan 1766 |
| What cannot be done to such a run | Cannot be verified, applied or resumed; the next run replaces it. | ORCH 125-126 |
| Related | "Schedule syncs" (create the schedule, set its settings); "Create, review and apply a plan". | Plan 1780-1785 |

Steps for the reader (Plan 1773-1777): create a schedule with the default write target, or change an existing one; give the token's account the permissions; after a run find the branch and Proposed Change in Infrahub; review, approve and merge before the next run. Whether to number these as steps: an order exists only for the first two (permissions before the first run); recommended: sections, not numbered steps.

## Open questions

1. Whether an account limited to the listed permissions works is not known (ORCH 133-137; `deploy/install/compose-deployment.mdx` says the default group "Infrahub Users" holds all of them, per Plan 1789). The page states what was tried. A maintainer can test it.
2. The Infrahub documentation pages to link for review, approval and merge are not known. Maintainer or the Infrahub docs owner gives the paths, or the page links the Infrahub documentation root.
3. May the page state that manual syncs are planned (INFP-655)? The roadmap and capabilities page say "planned"/"not built"; ask whether to name the planned feature (Plan 1744).
4. The capabilities page and the roadmap (INFP-664) still say the web interface does not show the branch and the Proposed Change ID (Plan 1788). Product owner updates those documents; not part of this page.

## Not done

- No build, lint or Vale. The full `ScheduleSettings.tsx` and the tutorial sections were not read in full. No external comparison.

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

## Mapping to sources

- Plan 1731-1789; ORCH 37-137, 159-161; UI `schedules/ScheduleSettings.tsx`; Tutorial 289-300, 424-431; ADR 0071.

## Drafting gate summaries (Steps 4 to 10)

- **Drafted** at `docs/docs/plan-and-apply/proposed-change.mdx`. Deviations from this outline, for the user to confirm (spec drift): sections not sourced here carry a `TODO` comment and keep the fact out of the prose; the page is shorter than the planned length (overview 50 lines against 60-90, reviewed-plan page 138 against 150-200) because the unsourced items are deferred; the overview title is "Plan and apply a sync" for the sidebar label "Plan and apply".
- **Step 9 audit passes:** factual (final text re-checked against `cli.py`, `service.py`, `RunActions.tsx`, `StartRunDialog.tsx`, running-a-sync.mdx and orchestration.mdx), placement (path as outlined; no sidebar edit by instruction), customer data (none), voice failure modes and the naturalness read, terminology, corrections ledger (none), overview page content (overview page only), thin input (named in the TODO comments). Subject and verb walks: `dev/specs/docs/plan-and-apply-proposed-change.checks.md`.
- **Step 10:** group PR description at `dev/specs/docs/plan-and-apply.pr.md`.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-11-lint-commit-push.md` (no sidebar or redirect edit; commit per the group brief).
