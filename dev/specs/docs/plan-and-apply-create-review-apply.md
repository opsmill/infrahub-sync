# Outline: Create, review and apply a plan (`docs/docs/plan-and-apply/create-review-apply.mdx`)

Status: outline only, written 2026-12-09. For the plan entry "Create, review and apply a plan" ([Plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), line 1610), marked `merge`.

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

- **Kind of work:** reorganizing existing docs. RAS holds the content (steps 3 to 6 and the withdraw section, lines 157-553) in one 1049-line page; this page takes the reviewed path out of it and drops the approval material. Other sections of RAS go to other pages and groups.
- **Recommended scope:** 150 to 200 lines with tabs (Plan 1668). The fuller option, a page that also carries every command option, output field and failure type, would run past 400 lines and repeat the CLI reference (RAS 255-431 alone is 177 lines). Recommended: the plan's size.
- **Page type:** how-to with a tab for each interface (CLI, web interface) (Plan 1611). Model page: `branches/merge.mdx` in the Infrahub documentation (146 lines): what the action writes, which checks run again before the write, what stops it (Plan 1614). Not opened here.
- **Title:** "Create, review and apply a plan". The plan recommends this title because "preview" would name the same step twice (Plan 1613).
- **Placement:** `docs/docs/plan-and-apply/create-review-apply.mdx`; replaces the plan entries "Preview and apply changes" and "Review and approve a plan" (Plan 1612). Sidebar and redirects are for the build step.
- **Questions that block drafting:** one, the destination that is not Infrahub (Q1). Others do not block.
- **What the research changed:** the plan's line references moved; the table "Verified against the code" gives the lines at this head. One plan statement is incomplete: when a sync in one step stops after its plan, the CLI exits with code 1 (`CLI` 2246); this belongs to the other page.

## Gate summaries

The user is not available. Each gate summary is written here and the work continues, as the brief says.

### Gate 1: kind of work and inputs

- **Kind of work:** reorganizing existing docs. The content exists in RAS; this page is a rewrite for a task, not new behavior.
- **What is missing:** the plan entry names its own `[CLAUDE RECOMMENDED]` items; they are listed under "Open questions". No page in the product documents (capabilities page, roadmap, discovery brief) was re-read for this outline; the plan entry's quotations of them are used as the source.
- **Route:** Step 1, 2, 2.7, 3. Step 2.5 (spec review) is skipped by name: the plan entry is the approved structure, and its placement is checked against `04-infrahub/docs-navigation-map.md` at the outline gate instead of at a separate spec-review gate.
- **Pull requests:** one pull request for the section is the proposal; the user confirms at the outline gate. Not known whether the user agrees.
- **Repository:** `git remote get-url origin` is `opsmill/infrahub-sync`, a satellite repository. Docs root `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in `docs/docusaurus.config.ts`. The Infrahub navigation map does not decide placement here; the plan does.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: audit of existing content

- **Pages read:** RAS lines 1-40, 157-187, 255-555, 962-997; the plan's own list of what each RAS part becomes (Plan 1620-1667). RAS mixes the reader's steps with long reference material. Sections that do not carry the reviewed path: connecting the CLI (40-89), registering and validating (90-156, other pages), follow the read (185-254), find runs and failures (555-948), reference (997-1049). RAS 255-345 spends about 90 lines on how an identity is printed; the plan puts that in the CLI reference (Plan 1667).
- **Inbound links, tutorial shape:** the pages are how-to or overview pages, not tutorials.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`. Step 1 (branch, clean tree, baseline build): branch `docs/outline-section-plan-and-apply` created from `origin/docs/v3-adapter-pages`; the baseline build was not run because the brief limits this task to outlines.

### Gate 3: comparable documentation and gaps

- **Comparables:** Terraform-style plan and apply documentation, and the Infrahub `branches/merge.mdx` model page, were not read (token budget). Not done.
- **Code accuracy pass:** done for the behaviors listed under "Verified against the code". The lifecycle of a sync run (plan, review, verify, apply, withdraw, resume, schedule) was worked through; see "Lifecycle check".
- **Customer and personal data:** none in this outline. The plan's quotations of a named colleague are not carried into the page content; the page content attributes nothing to a person.
- **Corrections ledger:** no user corrections in this session. Two corrections from the plan carry over: no page describes plan approval, and the plan summary counts changes by action and by kind, not by site.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 4: outline

- **Decisions that need the user (named items):** scope (150 to 200 lines; recommended), placement (as above), pattern (single how-to page with tabs for CLI and web interface; no spokes), the why-layer (below, sourced from the plan entry), pull request scope (one pull request).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Required reads not done, with the reason: none of the Draft, Build or Ship rows (outlines only, no drafting); `03-patterns/decision-rules.md` and the pattern files (the plan fixes the structure as a section of four pages, so no new pattern is chosen).

## Verified against the code

| Claim for the page | Verified at |
| --- | --- |
| `plan` writes nothing; the worker saves the plan; the CLI waits and prints `run_id`, `plan_checksum` and counts by action and kind | RAS 164-167 |
| `apply` takes `--expected-checksum` and `--branch`; the service refuses a mismatch before it writes | RAS 474-484 |
| Left out records: `plan` prints `left_out`, `problems`, the first 20 problems; `apply` without `--confirm-left-out` stops before any write and prints the count | RAS 169-180, 499-515 |
| Deletes are listed, never applied; the detailed output marks them `(not executed)` | RAS 340-344 |
| `verify` runs every check `apply` runs before its first write and writes nothing; records no decision | RAS 439-470 |
| Before the first write and before each operation, apply checks every planned field against the current schema; operations applied before a refusal stay applied | RAS 522-526 |
| `runs cancel` withdraws a finished plan; a cancelled run cannot be applied (`run-cancelled`) | RAS 538-553 |
| The CLI waits at most 30 minutes by default | `CLI` line 131 (`DEFAULT_WAIT_TIMEOUT = 30 * 60.0`), option at lines 2158, 2203 |
| Every signed-in account can plan, verify, apply and cancel; one account can plan and another review and apply | RAS 21-25 |
| Branch: a configuration that declares a branch writes to it; otherwise `--branch`, then `main` | RAS 972-973 (for `sync`), `CLI` 2128-2140. For `plan` and `apply` the same rule is not confirmed in the code read here; check `effective_destination_branch` use in the plan path at drafting. |
| Web interface: dialog "Plan for review" with hint "Writes nothing. You review the plan, then apply it."; button "Create plan"; Apply dialog requires typing the branch name and, when records were left out, a confirmation | UI `runs/StartRunDialog.tsx` 55-56, 181; `runs/RunActions.tsx` 286, 412-424 |
| Apply from the web interface sends `confirm_writes: true` and `confirm_left_out` | `runs/RunActions.tsx` 305-306 |
| No approval step | RAS 21-25; ADR 0071 |

## Page outline

| Section | What the page states | Source |
| --- | --- | --- |
| Opening | The reader creates a plan, reviews it, optionally verifies it, and applies it by its checksum. Only the apply writes to the destination. One person can do every step, or one account plans and another reviews and applies. Infrahub Sync has no approval step. | RAS 9-25; ADR 0071 |
| Why use a reviewed plan | A team that loads data under a change process finds problems before they reach Infrahub, and shows that the changes written are the changes reviewed, because apply writes the operations saved in the plan. Version 2 showed the list in the terminal and calculated it separately from the sync. | Plan 1617 (cites capabilities page, INFP-653, discovery brief); not re-read |
| Before you start | A registered, validated configuration version; the CLI connected to the Sync API (link, not repeated); which branch the sync writes to. A configuration that declares a branch always writes to it; otherwise the reader gives the branch, and the CLI uses `main` when none is given. The apply takes the same branch; in the web interface the reader types the branch name to confirm. | RAS 972-973 (see note above), 474-478; `RunActions.tsx` 412-424 |
| When a second person must review | Infrahub Sync has no approval step; a schedule with branch review sends the changes to Infrahub as a Proposed Change. Link to "Review changes in a Proposed Change". | RAS 24-25; Plan 1624-1627 |
| Create a plan (tabs: CLI, web interface) | CLI: `plan --config-id ... --version ... --branch ...`; output shown once, short. Web interface: "Create plan" in the dialog. | RAS 157-180; `StartRunDialog.tsx` 55, 181 |
| Review the plan | Summary counts by action and by kind (no grouping by site). Change by change: values written and one line for each relationship peer. One short example of the summary and one of a change. Deletes are listed and never applied. Detail options go to the CLI reference. | RAS 255-283, 340-344; `infrahub_sync/plan/review.py` 113-136 per Plan 1670 (not re-read) |
| Left-out records | Each is listed with its reason; records that depend on a left-out record are left out too; a record missing only an optional relationship is still synced; the apply stops until someone confirms the list was reviewed. | RAS 169-173, 346-366, 499-515 |
| Verify against the destination (optional) | Runs every check that apply runs before its first write; writes nothing; records no decision; fails when the destination cannot be reached. | RAS 439-470 |
| Apply the plan | Name the checksum of the reviewed plan; confirm left-out records when needed. The apply refuses a different checksum and checks each planned field against the current schema before each write. If it stops, writes before the stop stay. The CLI waits 30 minutes by default; a large apply needs a longer wait (link to CLI reference for the option). Short note that a plan from a release before problem reporting cannot be applied. | RAS 474-536; `CLI` 131 |
| Withdraw a plan | Cancel the sync; a cancelled plan cannot be applied. | RAS 541-553 |
| Result | The reviewed plan is written to the chosen branch, or withdrawn. The plan stays recorded with the sync. | Plan 1662; RAS 977-978 |
| Related pages | "Sync without a review step"; "Review changes in a Proposed Change"; "Recover a failed sync". | Plan 1663-1666 |

Not on the page (Plan 1667): output field descriptions, quoting rules for identifiers (RAS 324-338), retry keys and waiting reference (CLI and HTTP API references); connecting the CLI (Install, Manage accounts). Whether to name the problem types (RAS 388-407) is a choice: recommended, link to the reference instead.

## Open questions

1. When the destination is not Infrahub (no branches), what does the page say about the branch, and what do verify and the check before each write compare the plan against? (Plan 1672.) Not known.
2. Which interfaces get a tab: CLI and web interface, as the plan says, or also the HTTP API? The plan says "a tab for each interface" without listing them (Plan 1611). HTTP API reference exists (`reference/sync-http-api.mdx`).
3. Does the Sync API use the same branch rule for `plan` and `apply` as for `sync`? RAS states it only for `sync`. Maintainer to confirm, or the drafting step verifies in the code.
4. The capabilities page still says "by kind and site" (Plan 1670). Who corrects it? Not part of this page.
5. Should the page recommend `verify` before every apply, or say only that it is optional? RAS 431 says optional; no source recommends.

## Not done

- No build, lint or Vale. No external comparison. Product documents cited through the plan entry only.
- Plan 1622 cites `StartRunDialog.tsx` lines 46-53; at this head the text is at lines 55-56. Plan 1632 cites `RunActions.tsx` 423-465; at this head 412-424 and 286.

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

- Plan 1610-1673; RAS 5-25, 157-183, 255-283, 340-366, 439-553; `CLI` 131, 2128-2140; UI `runs/StartRunDialog.tsx`, `runs/RunActions.tsx`; ADR 0071.

## Drafting gate summaries (Steps 4 to 10)

- **Drafted** at `docs/docs/plan-and-apply/create-review-apply.mdx`. Deviations from this outline, for the user to confirm (spec drift): sections not sourced here carry a `TODO` comment and keep the fact out of the prose; the page is shorter than the planned length (overview 50 lines against 60-90, reviewed-plan page 138 against 150-200) because the unsourced items are deferred; the overview title is "Plan and apply a sync" for the sidebar label "Plan and apply".
- **Step 9 audit passes:** factual (final text re-checked against `cli.py`, `service.py`, `RunActions.tsx`, `StartRunDialog.tsx`, running-a-sync.mdx and orchestration.mdx), placement (path as outlined; no sidebar edit by instruction), customer data (none), voice failure modes and the naturalness read, terminology, corrections ledger (none), overview page content (overview page only), thin input (named in the TODO comments). Subject and verb walks: `dev/specs/docs/plan-and-apply-create-review-apply.checks.md`.
- **Step 10:** group PR description at `dev/specs/docs/plan-and-apply.pr.md`.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-11-lint-commit-push.md` (no sidebar or redirect edit; commit per the group brief).

## Revision of 2026-12-10 (full pass, branch `docs/page-plan-and-apply-create-review-apply`)

Kind of work: reorganizing existing docs; the page had grown to 709 lines by merging the old running-a-sync content. Route: Step 1, 2, 2.7, 3 (Step 2.5 skipped by name: the plan entry is the approved structure).

### Gate 1 to 4 summary

- **Scope chosen (recommended, no user available):** keep the page path and every inbound anchor (`#create-a-plan`, `#review-the-plan`, `#review-the-problems-and-the-left-out-records`, `#verify-the-plan-against-infrahub`, `#withdraw-a-plan`, `#wait-for-a-command-and-read-its-output`, `#retry-keys`, `#registering-a-sync-configuration`, `#run-the-steps-from-a-compose-deployment`), keep the Compose section that `tests/compose/test_documentation.py` reads (sections "Run the steps from a Compose deployment" and "### Over HTTP or from Python"), and tighten the rest to the plan entry. Interface tabs for create, review, verify, apply and withdraw: web interface, CLI, Python client, HTTP API (brief decision; open question 2 of the earlier outline is answered).
- **Resolved from the code:** the branch rule for `plan` and `apply` (`configuration/runtime.py` 21-35: declared branch, then the request's branch, then `main`; the apply must match the recorded branch, `plan/verify.py` 449-513); a destination other than Infrahub has no branches (`runtime.py` 38-55), the Sync API refuses a branch for it (`service.py` 526-535), and the web interface shows no branch field and asks for no typed confirmation (`StartRunDialog.tsx` 178-181, `RunActions.tsx` 184-193). `runs plan` prints `destination_branch` (`cli.py` 1969); the earlier Compose text said the plan output does not repeat the branch, which was wrong.
- **Removed or shortened (belongs in the CLI reference, Plan 1667):** the long identity-quoting and peer-ordering rules, the read-state and plan-timing field descriptions, the dated apply durations (not sourced), the `configs validate` output fields (not this page), and agent-directed advice in "Before you apply".
- **Kept as TODO:** the why-layer (product owner), and which `verify` checks a destination other than Infrahub runs.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`. Not read, with reason: `03-patterns/overview-page-content.md` and `03-patterns/comparison-page.md` (page is a how-to, not an introduction or comparison); `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change); `02-workflow/step-10-pr-description.md` and `step-11-lint-commit-push.md` (no PR is opened by instruction). Read after the draft, at the audit: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`. Step 8: inbound links found with grep; the anchors are kept, so no link needed a change on other pages except the link text noted in the report.

### Lifecycle check (Step 2.7)

Create, review (left-out records, deletes, problems), verify, apply (checksum, left-out confirmation, branch), withdraw, wait and retry are on the page. Resume of an interrupted apply and schedules are on "Recover a failed sync" and the automated syncs pages; sync in one step is on "Sync without a review step".
