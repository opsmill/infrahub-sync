# Outline: Sync without a review step (`docs/docs/plan-and-apply/sync-without-review.mdx`)

Status: outline only, written 2026-12-09. For the plan entry "Sync without a review step" ([Plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), line 1675), marked `rewrite`.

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

- **Kind of work:** reorganizing existing docs, a rewrite. The content is RAS 962-995 (34 lines); the plan asks for a page of 50 to 80 lines with one example per interface (Plan 1722).
- **Recommended scope:** the plan's. A fuller rework would add the HTTP API field list and exit codes, which belong to the references (Plan 1721).
- **Page type:** how-to (Plan 1677). Model page: `branches/merge.mdx` lines 5-7 in the Infrahub documentation: opening places the direct merge next to the reviewed path and says which checks it still runs and which step it skips. This page does the same for `sync`. Not opened here.
- **Placement:** `docs/docs/plan-and-apply/sync-without-review.mdx`.
- **Questions that block drafting:** none. Two need the product owner (Q1, Q2).
- **What the research changed:** the CLI exits with code 1 when the sync stops after its plan (`CLI` 2243-2246), which the plan entry does not state; and RAS 974 says a non-`y` answer exits with code 1 (`CLI` 2222); the plan entry says only "sends nothing". Both are added as verified facts.

## Gate summaries

The user is not available. Each gate summary is written here and the work continues, as the brief says.

### Gate 1: kind of work and inputs

- **Kind of work:** reorganizing existing docs, as a rewrite of one section.
- **What is missing:** the plan entry names its own `[CLAUDE RECOMMENDED]` items; they are listed under "Open questions". No page in the product documents (capabilities page, roadmap, discovery brief) was re-read for this outline; the plan entry's quotations of them are used as the source.
- **Route:** Step 1, 2, 2.7, 3. Step 2.5 (spec review) is skipped by name: the plan entry is the approved structure, and its placement is checked against `04-infrahub/docs-navigation-map.md` at the outline gate instead of at a separate spec-review gate.
- **Pull requests:** one pull request for the section is the proposal; the user confirms at the outline gate. Not known whether the user agrees.
- **Repository:** `git remote get-url origin` is `opsmill/infrahub-sync`, a satellite repository. Docs root `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in `docs/docusaurus.config.ts`. The Infrahub navigation map does not decide placement here; the plan does.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: audit of existing content

- **Pages read:** RAS 962-997. The section states the command, the confirmation, the saved plan and the stop after the plan. It has no statement of when to choose it, and no web interface or HTTP API example; the plan places those here (Plan 1708).
- **Inbound links, tutorial shape:** the pages are how-to or overview pages, not tutorials.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`. Step 1 (branch, clean tree, baseline build): branch `docs/outline-section-plan-and-apply` created from `origin/docs/v3-adapter-pages`; the baseline build was not run because the brief limits this task to outlines.

### Gate 3: comparable documentation and gaps

- **Comparables:** Not done: Terraform-style or other comparable documentation (token budget).
- **Code accuracy pass:** done for the behaviors listed under "Verified against the code". The lifecycle of a sync run (plan, review, verify, apply, withdraw, resume, schedule) was worked through; see "Lifecycle check".
- **Customer and personal data:** none in this outline. The plan's quotations of a named colleague are not carried into the page content; the page content attributes nothing to a person.
- **Corrections ledger:** no user corrections in this session. Two corrections from the plan carry over: no page describes plan approval, and the plan summary counts changes by action and by kind, not by site.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 4: outline

- **Decisions that need the user (named items):** scope (plan's 50 to 80 lines; recommended), placement (as above), the why-layer (sourced from the tutorial only; labeled), pull request scope (one pull request).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Required reads not done, with the reason: none of the Draft, Build or Ship rows (outlines only, no drafting); `03-patterns/decision-rules.md` and the pattern files (the plan fixes the structure as a section of four pages, so no new pattern is chosen).

## Verified against the code

| Claim | Verified at |
| --- | --- |
| `sync` creates a plan and applies it in the same run, with no pause; it does not apply an earlier plan | RAS 964, 977-979; `CLI` 2205-2250 |
| It asks to confirm the destination and the branch: "Write to branch X of Y? The sync plans and writes in one run, with no review of the plan." Default answer is no | `CLI` 2128-2150 (`_sync_confirmation`), 2222 (`typer.confirm(..., default=False)`) |
| Branch order: declared by the version, then `--branch`, then `main` | RAS 972-973; `CLI` 2128-2130 |
| `y` sends the run; another answer prints `nothing written` and exits with code 1 | `CLI` 2222-2224 |
| `--yes` skips the question; with no terminal and no `--yes` the command exits with code 2 and sends nothing | `CLI` 2205, 2212-2218 |
| The plan is saved before the first write | RAS 977-978 |
| Stop after the plan when records are left out: phase `planned`, outcome `left-out-review-required`, printed lines `sync stopped: left_out_review_required (N records left out)` and a `hint:`; exit code 1 | RAS 983-995; `CLI` 1961, 2243-2246 |
| No option of `sync` skips the stop; apply the stopped run once with `--confirm-left-out`, or fix and start a new sync | RAS 991-995 |
| The Sync API requires `confirm_writes` for `sync` | `Service` 522-526; `CLI` 1567 |
| Web interface: radio "Sync without review"; submit button "Sync now"; shows "Writes to DESTINATION at HOST" | UI `runs/StartRunDialog.tsx` 55-60, 181, 370-385 |
| Delete operations are not applied by a sync in one step | RAS 340-344 (apply never executes a delete; `sync` includes an apply) |

Not verified here: the checkbox of the web confirmation (`StartRunDialog.tsx` 380-398 per Plan 1696; read only to line 400, the checkbox text was not read). Read at drafting.

## Page outline

| Section | What the page states | Source |
| --- | --- | --- |
| Opening | `sync` creates a plan and applies it in one run, without a pause for review. Compared with a reviewed plan, it skips the review step; it still saves the plan and still stops when the plan leaves records out. It creates and updates nodes and deletes none. | RAS 964-979, 340-344; model page opening |
| When to use it | **[recommendation]** When nobody needs to check the changes before they are written, for example after the reader has reviewed plans for the configuration and trusts the mapping. To check the exact changes first, use "Create, review and apply a plan". The only source is the tutorial: "Choose it once you trust the mapping and no longer need to review each plan before it writes." | Tutorial 337-339; RAS 996-1000 at the plan's commit |
| Start the sync (tabs: CLI, web interface, HTTP API) | CLI example. Web interface: choose "Sync without review", then "Sync now". HTTP API: the request needs `confirm_writes`. One example for each. | RAS 966-969; UI 55-60, 181; `Service` 522-526; `reference/sync-http-api.mdx` line 502 per Plan 1727 |
| Confirm the destination and branch | Question text; any answer but `y` sends nothing (exit 1); in a script or cron entry pass `--yes`, otherwise nothing is sent and the exit code is 2; the web interface asks with a checkbox. Reason: with no plan approval, this is the confirmation. | RAS 971-975; `CLI` 2212-2224; ADR 0071 |
| Read the result | The saved plan is read afterwards with `runs plan`; link to the review section of the reviewed-plan page. | RAS 977-979 |
| When the sync stops after its plan | The message, what it means, and the two ways forward: review and apply the stopped run once with `--confirm-left-out`, or fix the records and start a new sync. | RAS 981-995 |
| Related pages | The reviewed-plan page; the Proposed Change page; "Schedule syncs" (same sync at fixed times); "Recover a failed sync" (phase `sync-interrupted`). | Plan 1714-1721 |

Output on the page: the confirmation question and the stop message only (Plan 1722). Options, waiting and exit codes go to the CLI reference.

## Open questions

1. When to use a one-step sync is stated only in the tutorial. The product owner confirms or corrects the "when to use" paragraph. (Plan 1726)
2. When the destination is not Infrahub, the confirmation names a branch. What does it ask, and what does the page say when the destination has no branches? (Plan 1728.) Not known.
3. Should the page list the exit codes (1 for a declined confirmation or a stop after the plan, 2 for a missing `--yes`), or leave them to the CLI reference as the plan says (Plan 1721)? Recommended: one sentence each for the two the reader meets in a script.

## Not done

- No build or lint. The web checkbox text and `sync-http-api.mdx` line 502 were not re-read. No external comparison.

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

- Plan 1675-1729; RAS 962-995; `CLI` 1567, 1961, 2128-2250; `Service` 522-526; UI `runs/StartRunDialog.tsx`; Tutorial 337-339.

## Drafting gate summaries (Steps 4 to 10)

- **Drafted** at `docs/docs/plan-and-apply/sync-without-review.mdx`. Deviations from this outline, for the user to confirm (spec drift): sections not sourced here carry a `TODO` comment and keep the fact out of the prose; the page is shorter than the planned length (overview 50 lines against 60-90, reviewed-plan page 138 against 150-200) because the unsourced items are deferred; the overview title is "Plan and apply a sync" for the sidebar label "Plan and apply".
- **Step 9 audit passes:** factual (final text re-checked against `cli.py`, `service.py`, `RunActions.tsx`, `StartRunDialog.tsx`, running-a-sync.mdx and orchestration.mdx), placement (path as outlined; no sidebar edit by instruction), customer data (none), voice failure modes and the naturalness read, terminology, corrections ledger (none), overview page content (overview page only), thin input (named in the TODO comments). Subject and verb walks: `dev/specs/docs/plan-and-apply-sync-without-review.checks.md`.
- **Step 10:** group PR description at `dev/specs/docs/plan-and-apply.pr.md`.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-11-lint-commit-push.md` (no sidebar or redirect edit; commit per the group brief).

## Revision of 2026-12-10 (full pass at the head of `docs/v3-sidebar-sections`)

Kind of work: smaller update to an existing page, with new facts from the code. Placement is unchanged (`plan-and-apply/sync-without-review.mdx`). Pull request: one, merged by the coordinator. Steps 2.5, 5 and 7 skipped by name: no outline from the user to check, no sidebar or URL change. Step 2.7 comparable docs: not done (no external comparison; the page documents one command of this product).

### Gate summaries (revision)

- Audit of the page (76 lines): the section order is sound. Weaknesses found: no Python client tab; the HTTP API tab had no request; the confirmation for a destination without branches was an open TODO although the code now answers it; the related-pages entry named the phase `sync-interrupted`, which the code never writes; the page did not say that the apply after a stop needs the same `--branch`; the page did not say what a failed sync prints.
- Code facts, verified at this head (line numbers of the earlier round are obsolete):
  - Prompt, `--yes`, exit codes 1 and 2: `infrahub_sync/cli.py` 2267-2286 (`_sync_confirmation`), 2350-2362, 2384-2386.
  - A destination without branches has no branch in the prompt; only the adapter named `infrahub` has branches: `configuration/runtime.py` 36-54.
  - `POST /runs` with a branch for a destination without branches is `422 destination-has-no-branches`; `sync` without `confirm_writes` is `409 confirmation-required`: `service/service.py` 526-554.
  - Order inside a one-step sync: plan, save plan, stop when records are left out, verify step, apply: `service/flow.py` 1815-1878, 1988-2025.
  - The stop text is printed to standard error: `cli.py` 2137-2160.
  - Deletions are recorded and never executed: `dev/adr/0004-deletes-are-recorded-but-never-executed.md`; the dialog says "does not delete nodes": `StartRunDialog.tsx` 58-61.
  - Web dialog: title "Start a run", options "Plan for review" and "Sync without review", button "Sync now", checkbox "I confirm this run writes to BRANCH without a review.": `StartRunDialog.tsx` 52-63, 184, 424-436. "Sync without review" only for the latest version: `ConfigurationPage.tsx` 305-313.
  - The run page offers Apply only for phase `planned` with outcome `planned`: `RunPage.tsx` 322-325, 367, 503-504; a stopped sync has outcome `left-out-review-required`. Reported as a question.
  - `apply` refuses a plan made for another branch and names the branch to use: `plan/verify.py` 449-515.
  - A failed or lost write ends with phase `interrupted`, outcome `ambiguous`: `product_store/store.py` 3039-3042; `reference/sync-http-api.mdx` 93-96. No code writes `sync-interrupted`.
  - Python client: `client/client.py` 343-355, 788-793, 1875-1933; the request model was built with isolated Python from this head.
- Rules read since the last gate: every rule file of the Start, Research, Plan, Draft, Build and Ship rows except the ones named next. Not read: `03-patterns/overview-page-content.md` (the page introduces no capability), `03-patterns/decision-rules.md` and the pattern files (no new structure), `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (no sidebar or URL change).
- Corrections ledger: no user corrections in this session.
