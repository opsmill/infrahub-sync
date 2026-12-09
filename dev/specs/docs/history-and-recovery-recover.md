# Outline: Recover a failed sync

File: `docs/docs/history-and-recovery/recover.mdx`. Plan entry: plan.txt line 2180 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Source paths are at branch `docs/v3-adapter-pages`.

## Decision

- Kind of work: merge of existing material into one new page. Page type: how-to on one page from the failure to the recovery, with a tab for each interface (web interface, CLI). Model: "When a merge fails" in the Infrahub branches merge page.
- Scope option 1 (recommended): 150 to 200 lines as in the plan. One example of the counts per kind and one of the `verify` result. No full logs.
- Scope option 2: add the planned replay section (INFP-650). Not recommended: the plan says to write it when built.
- Placement: Sync repo, section "Sync history and recovery". Pull request: one for the section.
- What the research changed: the web interface has Resume and Cancel (code), so tabs are possible for every step that has a button; the phase names conflict between pages (open question 1).

## Page structure

Steps are numbered only where order is a dependency (steps-vs-sections): the resume path (verify, check, resume) is a dependency; the diagnosis is not.

1. Opening. A sync failed or stopped partway; changes written before the failure stay written; the reader finds the case and finishes without starting over. Sources: plan.txt 2185-2186; `running-a-sync.mdx:745-746`.
2. "Find why the sync failed" (statement 2).
   - Web interface tab: the failure notice on the page of the sync shows the cause and the next action; when another run holds the write guard, an **Open run** link (`running-a-sync.mdx:717-719`).
   - CLI tab: `plan`, `verify`, `sync` and `apply` print the phase, outcome, `<stage> failed: <ErrorClass>`, `failure type`, `cause:`, `hint:`; then `runs show`, `runs logs`, last the Prefect flow run (`running-a-sync.mdx:624-741`). One example: the `apply failed: OperationApplyFailedError` block (`:662-670`).
   - For a sync that stopped while writing: `runs show` prints progress, `resumable:` and, for each kind, committed, uncertain and not reached (`:787-792`). One example of these lines.
3. "Which case is the sync in" (statement 1). Table or two bullets, one row per case, columns: what Infrahub Sync knows, phase and outcome, what is allowed.
   - A change failed and was not written (`apply-failed`, `failed`): cannot be resumed; remove the cause, create a new plan, review, apply; the new plan holds only what is missing or different (`running-a-sync.mdx:749-759`).
   - Infrahub Sync cannot tell whether a change was written, or the worker stopped (`apply-interrupted` or `sync-interrupted`, `ambiguous`): can be resumed (`:751-754, 761-763`).
   - A `sync` whose worker stopped while planning saved no plan: nothing is written and nothing can be resumed; start a new `plan` or `sync` (`:806-809`).
   - Open question 1 applies.
4. "Check whether automatic resume is already handling it" (statement 5). Off by default; at most 3 attempts; only for a sync whose worker disappeared (Prefect reported a crash, or no heartbeat); acts for the account that sent the interrupted write; does not resume when that account is disabled or deleted. `runs show` prints one block for each automatic resume. A person can take over while the Sync API waits for a worker; the Sync API refuses the person's request with `run-execution-conflict` while its own step runs. Sources: `day-2-operations.mdx:192-306`; `running-a-sync.mdx:894-947`. The setting is named and linked to "Service settings", not described.
5. "What an unknown result means" (statement 3). Infrahub Sync cannot tell whether the change reached the destination. `verify` reads the destination and reports each as `matches`, `differs` or `missing`, for at most 2,000 changes (`:814-840`). One example of the three lines. A resume writes the plan's values over every `differs` node, including a change someone made after the plan; to keep it, create a new plan (`:842-844`).
6. "Resume the sync" (statement 4).
   - Resume applies the rest of the saved plan from the saved position, without reading the source or creating a plan; it repeats at most the changes written since the last save, and repeating does not change nodes (`:765-774, 761-763`).
   - It needs a passed `verify` after the latest interruption and the plan's checksum (`:866-872`).
   - Web interface tab: **Resume the apply** or **Resume the sync** on the page of the sync; the dialog shows the position and counts, asks for the branch name, the reason, and the confirmation of left-out records when the plan leaves some out (`RunActions.tsx:674, 710-905`). **Verify** is a separate dialog (`RunActions.tsx:45`). Whether the Resume button is shown before a verify passed is not checked (open question 3).
   - CLI tab: `runs resume RUN_ID --expected-checksum CHECKSUM --reason "..."` (`:846-857`); read the checksum with `runs plan`.
   - Every signed-in account can resume the sync of any account (`:882`).
   - Refusals are listed on the CLI reference, not here; name the two most common (`verify-required`, `checksum-conflict`) with their `hint:`.
7. "Cancel the sync instead". Cancelling a sync that is writing can leave changes with an unknown result, because the worker may already have changed the destination (`running-a-sync.mdx:595-597`; `RunActions.tsx:500-523`).
8. "What Infrahub Sync does without you". It saves its position every 500 creates and updates or at the first commit after 30 seconds, ends a sync whose worker disappeared as interrupted, and verifies and resumes it when automatic resume is on, at most 3 times (`:767-770`; `day-2-operations.mdx:192-234`).
9. "When every sync fails". Link to "Check health" and "Read logs". Also a schedule that stopped after five failed syncs links to "Manage schedules" (plan.txt 2225; the number five is not checked in code, open question 4).
10. Result: the sync is applied in full, replaced by a new plan, or cancelled. A resumed sync gives the same result as one never interrupted, per the capabilities page (not checked in code; the page says the run's summary counts the whole plan, `:859-864`).

## Corrections to the plan entry

- Web interface recovery: the plan says not built; code shows Resume, Cancel, Verify dialogs (`RunActions.tsx:45, 500-523, 674, 710`).
- Plan approval: not mentioned. A resume no longer needs an approval and "approval-missing" is not a reason (PR #471, ADR 0071). That any account can resume comes from PR #466.
- Out-of-date text on other pages, to fix at Step 8: `tutorials/netbox-demo-to-infrahub.mdx` (the plan's line 349-350 says the CLI prints no error) and `automated-syncs/orchestration.mdx` (the plan's line 627-630 says to create a new plan after a failed write). Both not re-read at this branch; stated as not checked.
- Day-2 text says "Do not apply that plan again" for `apply-failed` with `may_have_partially_written` (`day-2-operations.mdx:179-184`), which conflicts with the first case in step 3.

## Gate summaries

### Step 0 (triage)
- Kind of work: new page assembled from existing material (merge). Route: Step 1, 2, 2.7, 3. One pull request for the section.
- Missing: see open questions; none blocks the outline.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2 (audit)
- Source pages read: `running-a-sync.mdx:555-997`, `day-2-operations.mdx:165-306`, `compose-deployment.mdx:1618-1700`.
- Existing text that overlaps: three pages describe recovery (running-a-sync, day-2-operations, compose-deployment). The new page is the single place; the others link to it (Step 8).
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.7 (comparable docs and code check)
- Comparable docs: dlt (one page) and Airbyte (five pages) per the plan; not read again here (token budget).
- Code checked: `RunActions.tsx` (labels, dialogs), `cli.py:2568` (`--reason` on resume), reset behavior in `compose-deployment.mdx`.
- Domain lifecycle of a run: plan, verify, apply, sync, resume, cancel, withdraw. Withdraw applies to a finished unapplied plan, not to a failure; named only as a link.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3 (outline)
- Pattern: single page, tabs per interface. Why-layer: sourced from plan.txt 2186 (roadmap, capabilities page).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Open questions

1. Which phase does a reader see in each case? `running-a-sync.mdx:749-759` names `apply-failed`, `apply-interrupted`, `sync-interrupted`. `compose-deployment.mdx:1687-1700` names `interrupted` and says `apply-failed` can carry `may_have_partially_written`. The code writes `interrupted` (`infrahub_sync/product_store/store.py:2972-2974`) and no literal `apply-interrupted` was found.
2. When the destination is not Infrahub, what does the page say about `verify` and resume? `verify` reads Infrahub today. Source: plan.txt 2237.
3. Does the web interface show **Resume** only after a `verify` passed? Not checked in `RunPage.tsx` or `RunActions.tsx`.
4. Is "a schedule that stopped after five failed syncs" correct? Source: plan.txt 2225; not checked in the code.
5. Should the page state that web interface recovery works, given that the capabilities page and roadmap say it is not built? Source: plan.txt 2233.
6. The replay, re-read and operator-handoff section (INFP-650) and the deferred 10,000-operation test: is there a date? Not known.
