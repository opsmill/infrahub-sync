# Why

A reader who starts or checks syncs could not find, on one page each, how to read the history of a sync or how to finish a sync that failed partway. After this change the section "Sync history and recovery" has an overview and two task pages.

Pattern: section overview plus two single-page how-tos with a tab for each interface.

Out of scope (deferred):

- The planned replay, re-read and operator-handoff recovery (INFP-650): the pages say it is planned and give no date, because none is known.
- Edits to other pages that overlap: `plan-and-apply/running-a-sync.mdx` (sections "Find runs" and "Find why a run failed", "Recover from an interrupted apply"), `deploy/observe/day-2-operations.mdx`, `deploy/install/compose-deployment.mdx` ("When the outcome of a write is uncertain"). They stay in place. At merge they need links to the new pages.
- Pages that may carry out-of-date text about failures: `tutorials/netbox-demo-to-infrahub.mdx` and `automated-syncs/orchestration.mdx` were not re-read at this branch.

## What changed

**Sidebar placement (to be added once at merge, `docs/sidebars.ts` is not edited here):** category "Sync history and recovery", in this order: Overview, View sync history, Recover a failed sync.

| File | Type | Covers | Old pages it overlaps (no removal, no redirect needed) |
|---|---|---|---|
| `history-and-recovery/overview.mdx` | Overview | what the history holds, that a reset deletes it, how a sync can fail, what exists today | none |
| `history-and-recovery/history.mdx` | How-to, tabs | find a sync, read its record, read the log and events, find Prefect flow runs | `running-a-sync.mdx` "Find runs"; `orchestration.mdx` lines 426-450 |
| `history-and-recovery/recover.mdx` | How-to, tabs | find the cause, identify the case, check automatic resume, `verify`, resume, cancel | `running-a-sync.mdx` "Find why a run failed" to "View an automatic resume"; `day-2-operations.mdx` "Recover from a write with an unknown outcome" and "Automatic resume of an interrupted write"; `compose-deployment.mdx` "When the outcome of a write is uncertain" |

Resume check against the code: a sync can be resumed when it ended with the outcome `ambiguous` (`reconciliation_required`), is not cancelled, has a saved plan and has no unfinished execution (`infrahub_sync/product_store/store.py:2901-2911`, `:4098-4110`; the flag is set only for an `interrupted`/`ambiguous` write, `store.py:3665-3690`). A sync that ended with the outcome `failed`, an applied sync, a never-applied sync and a cancelled sync cannot be resumed. The claim "only `apply-failed` cannot be resumed" is too narrow and is not used.

## How to review

### What needs reviewer attention

- **`recover.mdx`, "Find which case the sync is in":** the three cases and the list of what cannot be resumed, from the code above and `running-a-sync.mdx:749-809`.
- **`recover.mdx`, "Resume the sync", web interface tab:** the labels **Resume the apply**, **Resume the sync**, **Verify** and the branch confirmation come from `frontend/src/features/runs/RunActions.tsx:45, 674, 710-905`.
- **`history.mdx`, "Read the log and the events":** `--reason` is listed only for the commands that accept it (`running-a-sync.mdx:1026-1031`, `cli.py:2568`); the plan said it applied to every request.

### Open questions for the reviewer or SME

The same questions are on the Notion page of open questions. TODO comments in the pages (10):

- [ ] **Overview, upgrade without losing history** — which release makes it available.
- [ ] **Overview, web interface recovery** — the capabilities page and roadmap say it is not built; the code has Resume, Verify and Cancel.
- [ ] **History, number of syncs the Runs page loads** — not in the sources.
- [ ] **History, account that started the sync in `runs show`** — not confirmed.
- [ ] **History, destination without branches** — what the list and the record show (spec 036).
- [ ] **Recover, phase names** — `apply-failed`, `apply-interrupted`, `sync-interrupted` against `interrupted`; the code writes `interrupted` with the outcome `ambiguous`.
- [ ] **Recover, link to Service settings** — add when the page exists.
- [ ] **Recover, Resume button before a passed `verify`** — not confirmed in the interface.
- [ ] **Recover, destination other than Infrahub** — what `verify` and resume do.
- [ ] **Recover, schedule stops after five failed syncs** — the number is not checked in the code.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: passed (`[SUCCESS] Generated static files in "build"`); `docs/build` deleted.
- Lint: `uv run rumdl check docs/docs/history-and-recovery`: no issues in 3 files. Vale (`vale --config=.vale.ini`): 0 errors, 0 warnings, 0 suggestions after one fix. Manual word check for simple, easy, just, e.g., i.e.: no match.
- Step 9 audit: factual (claims against `store.py`, `cli.py`, `RunsPage.tsx`, `RunActions.tsx`, `running-a-sync.mdx`, `day-2-operations.mdx`), placement, customer data, voice failure modes, terminology, corrections ledger, overview content and thin input were each read.
- Subject walk: 38, 47 and 85 sentences counted; 17, 14 and 26 pairs written out; 3, 1 and 3 rewritten. Verb walk: 12, 9 and 17 verbs listed; 3, 1 and 3 replaced. In `dev/specs/docs/history-and-recovery-*.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (the sidebar is not edited and no page moves); `_checklist.md`.

## Impact & rollout

- **Backward compatibility:** no URL changed and no page was removed or moved.
