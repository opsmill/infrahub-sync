# Outline: Overview of the Sync history and recovery section

File: `docs/docs/history-and-recovery/overview.mdx`. Plan entry: plan.txt line 2068 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Branch base: `docs/v3-adapter-pages`. Source paths below are at that branch, so line numbers differ from the plan's commit a1480626.

## Decision

- Kind of work: new feature docs (a new page; the section skeleton has no content). Recommended page type: overview of a section, concept quadrant, with a catalog of the two task pages (overview-page-content.md, "Fronts a section of several pages").
- Scope option 1 (recommended): 50 to 80 lines as the plan states. Five statements and two links. No commands, no output.
- Scope option 2: add a table of failure cases. Not recommended: the table belongs on "Recover a failed sync" and would duplicate it.
- Placement: Sync repo docs, section "Sync history and recovery". The Sync site is the canonical home for how Infrahub Sync works (docs-navigation-map.md, "Cross-repo placement"). No page is needed in the Infrahub repository.
- Pull request scope: one pull request for the three pages of this section, to be confirmed.
- What the research changed: the plan's open question about web recovery actions is settled by the code (see Corrections). Plan approval is not mentioned.

## Page structure

1. Opening (capability lead). A team that starts syncs, or checks scheduled ones, can find what any sync did and finish one that stopped partway. Sources: plan.txt 2073-2075.
2. "The history of every sync" (why you would use it plus statement 1).
   - Infrahub Sync records every sync with its saved plan, the account or schedule that started it, the version of the sync configuration, the destination branch and how it ended. Sources: `docs/docs/plan-and-apply/running-a-sync.mdx:555-560` (list fields); frontend `RunsTable.tsx`, `RunsPage.tsx:57-62`.
   - The web interface and the commands call each sync a "run" (**Runs** page in the web interface, `runs` commands). Source: `frontend/src/routes/__root.tsx:538`; `running-a-sync.mdx:555`.
   - The history has no time limit. Source: capabilities page "History is retained indefinitely; there is no retention setting yet" (plan.txt 2117). Not checked in code: no retention setting found in `infrahub_sync/product_store/` (search for "retention", no result).
   - Sentence on why it matters: with V2 the result was printed in the terminal and not saved, so a failed long sync left little to inspect (plan.txt 2075). Written as the reader's situation, without the customer name.
3. "The history does not survive a reset or an upgrade yet" (statement 2).
   - A reset removes the run history, the retained plans, the registered configurations and the artifacts. Source: `docs/docs/deploy/install/compose-deployment.mdx:1006` and `:1625-1627`.
   - The documented upgrade is a reset. Source: `compose-deployment.mdx:1618-1627`. Upgrading without losing history is in progress (capabilities page; not known beyond that).
   - Link: "Upgrade Infrahub Sync" (section Deploy, maintain).
4. "How a sync can fail" (statement 3). Three short bullets; the detail stays on "Recover a failed sync".
   - A change fails and Infrahub Sync knows it was not written: the sync cannot be resumed; create a new plan. Source: `running-a-sync.mdx:749-759`.
   - Infrahub Sync cannot tell whether a change was written, or the worker stopped: the sync can be resumed. Source: `running-a-sync.mdx:751-754, 761-763`.
   - In both cases the changes written before the failure stay written. Source: `running-a-sync.mdx:745-746`.
   - Open question 1 applies to the first bullet.
5. "What exists today and what is planned" (statement 4). A person can resume or cancel a stopped sync, in the web interface or with the commands. Replaying from a chosen point, reading the source again first, and passing a sync to an operator are planned (INFP-650). Source: plan.txt 2095-2098; `frontend/src/features/runs/RunActions.tsx:500-523, 674, 710`. Wording of "planned" follows the roadmap; no date is known.
6. "When every sync fails" (statement 5). The cause can be the service. Link to "Check health" and "Read logs" in Run and observe (`docs/docs/deploy/observe/day-2-operations.mdx`).
7. "What Infrahub Sync does without you". It records every sync and its plan. When automatic resume is on, it checks and resumes a sync whose worker disappeared, at most three times. Sources: `day-2-operations.mdx:192-234`, `:270-280`. The setting is off by default (`day-2-operations.mdx:213-214`) and is named on "Service settings", not here.
8. "In this section". Two lines: "View sync history", "Recover a failed sync". Also adjacent links: "Manage schedules" (to check that scheduled syncs ran), "Create, review and apply a plan".

## Corrections to the plan entry

- The capabilities page and roadmap say recovery actions in the web interface are not built. The code has **Resume** ("Resume the apply" or "Resume the sync") and **Cancel** or **Withdraw plan** buttons. Sources: `frontend/src/features/runs/RunActions.tsx:500-523, 674, 710-724, 898`. The page states what exists in the code. Open question 2 asks the product owner to confirm.
- Plan approval: not mentioned (PR #471, ADR 0071).
- Line numbers: the current entry's sources moved; this outline cites the paths and lines at the branch.

## Gate summaries

### Step 0 (triage)
- Kind of work: new feature docs, one new page. Route: Step 1, 2, 2.7, 3. One pull request for the section.
- Missing: nothing that blocks drafting. The "why" is sourced (plan.txt 2075). The product owner's answers are in the Open questions.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`. Skipped, not applicable: none. Not read yet and required for later phases: listed at those gates.
- Repository detected: `opsmill/infrahub-sync`, Docusaurus docs in `docs/docs/`, sidebar `docs/sidebars.ts`. Branch `docs/outline-section-history-and-recovery`. Steps 5 to 11 do not run (outline only).

### Step 2 (audit)
- The pages that exist are the skeleton of PR #476. The section directory `docs/docs/history-and-recovery/` does not exist at the branch and `docs/sidebars.ts` has no entry for it (search for "history" and "recover" returned no result).
- Sources read in full for the three pages: `plan-and-apply/running-a-sync.mdx:555-660, 660-997`, `deploy/observe/day-2-operations.mdx:165-306`, `introduction/web-interface.mdx:34-66`, `automated-syncs/orchestration.mdx:431-450`, `deploy/install/compose-deployment.mdx:1618-1700`.
- Closest existing pages for shape: the sibling overviews of the section skeletons. Not read in full for lack of token budget; stated as not done.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.7 (comparable docs and code check)
- Comparable products: the plan names dlt (one page) and Airbyte (five pages) for recovery (plan.txt 2182). They were not read again here; stated as not done.
- Code checked: Runs page tabs and filters, Resume and Cancel actions, `runs list`, `runs logs`, `events` options, retention search, reset behavior.
- Domain lifecycle of a run: plan, verify, apply, sync, resume, cancel, withdraw. The overview names resume and cancel; the other operations are on other pages.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3 (outline)
- Pattern: overview of a section (single page, no spokes of its own). Why-layer: sourced from the roadmap and capabilities page, no reasoned claims.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Not read, and required for the Plan row: none for this page type.

## Open questions (only the product owner, user or a maintainer can answer)

1. Which phase does the reader see for a write that failed? `running-a-sync.mdx:749-759` says `apply-failed` means the operation is known not to have written. `compose-deployment.mdx:1687-1693` and `day-2-operations.mdx:182-184` say `apply-failed` can carry `may_have_partially_written`. Which wording is correct?
2. The capabilities page and the roadmap say web interface recovery actions are not built, and the code has them. Is the web interface in scope of the 3.0 text?
3. Is there a retention limit or setting for the history? No setting was found in the code; the capabilities page says none exists yet.
4. Is a date or release known for upgrading without losing history? Not known from the sources.
5. When the destination is not Infrahub (spec 036 and the roadmap discussion of 8 December 2026), what does the history show in place of the branch? Source: plan.txt 2177.
