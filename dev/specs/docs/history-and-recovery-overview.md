# Outline: Sync history and recovery overview (revision)

File: `docs/docs/history-and-recovery/overview.mdx`. Plan entry: plan.txt line 2069 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch: `docs/page-history-and-recovery-overview`, from `origin/docs/v3-sidebar-sections` (PR #476). Source paths are at that branch.

## Decision

- Kind of work: new feature docs (the page began as a section skeleton), now revised against the code. Page type: overview of a section, concept quadrant, with a catalog of two task pages (overview-page-content.md, "Fronts a section of several pages"; closest model `ipam/overview.mdx` in the Infrahub documentation, not available in this checkout).
- Scope: about 60 lines, as the plan states 50 to 80. Statements and two links; no commands, no output.
- Placement: Sync repo docs, section "Sync history and recovery". The Sync site is the canonical home for how Infrahub Sync works (docs-navigation-map.md, "Cross-repo placement"). No page is needed in the Infrahub repository.
- Pull request scope: not opened by this agent; the coordinator merges.
- What the research changed (the code overrides the plan and the earlier draft):
  1. The page said the documented Compose upgrade is a reset. `deploy/maintain/upgrade.mdx` says instead that Infrahub Sync has no migration of its stored records, that a release that needs a new state needs a fresh installation, and that a fresh installation deletes the history. The page now says that.
  2. The page said the history "has no time limit". No code or setting deletes run records; `reference/durable-product-records.mdx` (line 456) says the product does not expire or delete product records or artifacts automatically, and Prefect retention is independent (`deploy/observe/logs.mdx:167`). The page states that.
  3. The V2 comparison said V2 saved no result. The V2 code writes `run.json` (`status`, `mode`, `summary`, `finished_at`) to `.infrahub-sync-cache/<sync>/<run_id>/` (`origin/main:infrahub_sync/cache/sidecars.py:69-76`, `cli.py:146,244,322`). The page now states that, and a TODO asks the product owner whether to describe V2 at all.
  4. The two failure cases were written as "failed means a change failed". The code also gives `failed` to any stage failure before a write started (`service/flow.py:2403-2435`). The page says so.
  5. The TODO about web interface recovery actions is resolved from the code: the run page has Verify, Resume and Cancel or Withdraw (`frontend/src/features/runs/RunPage.tsx:705-742`, `RunActions.tsx:519-560,704`).
  6. The internal ticket number INFP-650 is removed from the page; a reader cannot open it.
  7. Plan approval: not mentioned (it does not exist).

## Page structure

1. Opening: what the record answers and which recovery applies. Sources: plan.txt 2073-2075; `runs` commands (`cli.py`).
2. Situation paragraph: long syncs fail partway; V2 kept a local `run.json`; an audit needs who, which version, how it ended. Sources: plan.txt 2075 (situation); V2 code above. Customer names and figures from the plan are left out (no-customer-pii).
3. "The history of every sync": the fields recorded; the word "run". Sources: `history-and-recovery/history.mdx:12`; `frontend/src/features/runs/RunsTable.tsx`.
4. "What deletes the history": no automatic deletion, no retention setting (grep of `infrahub_sync/service/settings.py` and `product_store`, no result); fresh installation deletes history (`upgrade.mdx:7-12, 279-290`); upgrade that keeps history is planned (TODO kept for the release).
5. "How a sync can fail": `failed` (cannot resume, new plan), `ambiguous` (resume after a check, when a plan was saved), nothing rolled back. Sources: `service/flow.py:2403-2435, 2477`; `plan/errors.py:591-619`; `recover.mdx` "Find which case the sync is in".
6. "What you can do today, and what is planned": verify, resume, cancel in the web interface and the commands; the three planned items. Sources: `RunPage.tsx:705-742`; `cli.py` (`runs resume`, `runs cancel`); plan.txt 2095-2098.
7. "What Infrahub Sync does without you": saves position, ends a stopped sync as interrupted, automatic resume off by default, at most three. Sources: `service/apply_progress.py:4-5,44-46`; `service/liveness.py:48, 186-240`; `service/settings.py:22`.
8. "When every sync fails": links to Check health and Read logs.
9. "In this section": two links; adjacent links to Manage schedules (`#check-that-a-schedule-ran`) and Create, review and apply a plan (`#create-a-plan`).

## Gate summaries

### Step 0 (triage)
- Kind of work: new feature docs, one page revised against the code. Route: Step 1, 2, 2.7, 3, then 4 and 6 to 10. One local branch.
- Missing: nothing blocks drafting. The product owner's answers are in the questions file.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2 (audit)
- Read in full: the current page (50 lines), `history.mdx` (171), `recover.mdx` (read the sections it shares with this page: case table, automatic resume, what Infrahub Sync does without you, when every sync fails, what is planned), the sections of `upgrade.mdx` about reset and fresh installation, `manage-schedules.mdx` headings, `create-review-apply.mdx` headings, `web-interface.mdx` Runs section.
- Weak sections found: the reset-and-upgrade paragraph (wrong, see above); the "no time limit" claim (unsourced); the V2 sentence (contradicted by V2 code); the first failure bullet (too narrow); the web interface TODO (resolvable); a ticket number in public text; the "Day-2 operations" link text for a page titled "Check health"; the schedules link pointing at a heading that is not about checking a run.
- Inbound links: `docs/docs/readme.mdx:40` only. Anchors on this page that others link to: none.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.7 (comparable docs and code check)
- Comparable docs: the plan names dlt (one page) and Airbyte (five pages) for recovery. They were not read again for this overview; stated as not done. The model page `immutable-history/overview.mdx` of the Infrahub repository is not in this checkout; not read.
- Code checked: run phases and outcomes (`service/flow.py`, `product_store/store.py:3040`), rollback wording (`plan/errors.py`), automatic resume limit and default, position saving, web interface actions, V2 `run.json`, retention.
- Domain lifecycle of a run: plan, verify, apply, sync, resume, cancel, withdraw. The overview names verify, resume and cancel; the other operations are on other pages.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3 (outline)
- Pattern: overview of a section (single page, no spokes of its own). Why-layer: the situation paragraph, sourced from the plan (situation) and the V2 code; the customer-specific figures are left out.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

### Step 4 and after
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
- Not read, with the reason: `03-patterns/decision-rules.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `single-page-merge.md`, `tutorial-extraction.md`, `comparison-page.md`, `01-principles/tutorial-shape-test.md` (this page is not a new feature hub with spokes to decide, a tutorial or a comparison); `02-workflow/step-2.5-spec-review.md` (no recommendations document was given; the plan entry was checked at Step 2); `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and URLs do not change); `03-patterns/section-wide-migration.md` (one page).
- Steps skipped by name: Step 5 and Step 7 (no sidebar or URL change). Step 11 push and PR (the coordinator merges). Step 10 body not written (no PR from this agent).

## Open questions

See `history-and-recovery-overview.questions.md`.
