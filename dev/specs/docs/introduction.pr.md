# Why

A reader of the Infrahub Sync 3.0 documentation cannot yet find three things: the stages one sync goes through, the services and the system each one connects to, and how to choose between the four interfaces. After this change, the Introduction section has a page for each.

Pattern: three single pages (two concept pages, one comparison page).

Out of scope (deferred):

- The sidebar entries, the removal of `docs/docs/readme.mdx` sections that these pages replace, and redirects. They are done once at merge (instruction for this drafting round).
- The adapter install path on the Architecture page (the Sync API reads the Git server and the package indexes; the worker reads the package indexes). Held back until a maintainer decides (question 1 below).
- The comparison of V2 and V3 on the "How Infrahub Sync works" page, held back until a maintainer confirms it.
- The comparable-product benchmark of Step 2.7 was not done for these three pages.

## What changed

| File | Type | Covers | Sidebar entry it needs | Old content it replaces |
|---|---|---|---|---|
| `docs/docs/introduction/how-it-works.mdx` | Concept | The parts of a sync configuration and the stages: plan, review, verify, apply, run | Introduction, after `readme` | The "How it works" section of `docs/docs/readme.mdx` (lines 39-75) |
| `docs/docs/introduction/architecture.mdx` | Concept | The services, the system each one connects to, storage, credentials and certificates, installation methods | Introduction, after `introduction/how-it-works` | The "Sync service" bullet of `docs/docs/readme.mdx` (lines 102-105) |
| `docs/docs/introduction/interfaces.mdx` | Comparison | Web interface, CLI, Python client, HTTP API: when to use each and what each can do | Introduction, after `introduction/architecture` and before `introduction/web-interface` | The "Choose a client" table of `docs/docs/readme.mdx` (lines 79-90) |

No page was deleted or moved. `docs/sidebars.ts` and `docs/docusaurus.config.ts` are unchanged.

TODO comments in the pages (12 in total):

- `how-it-works.mdx`: 4 TODO comments: direction and destination (question 3), V2 comparison (question 2), reading both sides at the same time (question 1), mapped attribute or relationship missing from the schema (question 4).
- `architecture.mdx`: 4 TODO comments: adapter install path (question 1), web interface on Kubernetes (question 2), Prefect statement and where the Prefect procedures move (questions 3 and 5, one comment), data held in the product database (question 4).
- `interfaces.mdx`: 4 TODO comments: the "when to use" sentences (question 1), the Schedules and Adapters pages missing from the web interface page (question 3), the Python client coverage (question 2), the table columns and rows (question 5).

## How to review

### What needs reviewer attention

- **`how-it-works.mdx`, section "The stages of a sync":** the stage text states that apply reads the destination schema again and asks for confirmation when records were left out (`running-a-sync.mdx:499-526`).
- **`how-it-works.mdx`, section "When a write stops":** two result states, `apply-failed` and `apply-interrupted`, with different next steps (`running-a-sync.mdx:743-763`). The plan entry grouped them.
- **`architecture.mdx`, section "The services":** the Sync API connects to Infrahub for `configs validate --branch` (`running-a-sync.mdx:132-135`). The plan entry said only the worker connects.
- **`interfaces.mdx`, "Tasks by interface":** each row was checked against the client methods (`infrahub_sync/client/client.py`), the CLI reference headings and the web interface actions (`frontend/src/api/actions.ts`, `frontend/src/routes/__root.tsx:520-580`).

### Open questions for the reviewer or SME

The questions are on the Notion page 431228b83025818b8433e058f7561c5f, under "Questions from the Introduction outlines"; each is one TODO comment in a page.

- [ ] **Both reads at the same time** — the code reads the source and Infrahub on two threads by default (`infrahub_sync/potenda/__init__.py:787-826`). May the page say so?
- [ ] **V2 comparison** — two statements about V2 come from Notion pages not checked. Confirm or drop.
- [ ] **Direction and destination** — the destination classes are fixed to the Infrahub adapter (`infrahub_sync/runtime_schema/worker.py:209-211`). Does the page say Infrahub is the only destination?
- [ ] **Schema mismatch** — which stage refuses for a mapped attribute or relationship missing from the schema?
- [ ] **Adapters on the Architecture page** — add a section on the adapter install path?
- [ ] **Web interface on Kubernetes** — `kubernetes.mdx:764` says none; the Compose page says the Sync API serves it.
- [ ] **Prefect procedures** — where do "Open the Prefect UI" and "Find a run's flow runs in Prefect" move?
- [ ] **Product database contents** — may the page list accounts, schedules and encrypted credentials?
- [ ] **When-to-use sentences, Python client coverage, table columns, web interface page sections** — see `interfaces.mdx` TODO comments.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: passed with no broken links (`pnpm run build`, SUCCESS line; `docs/build` deleted afterwards).
- Lint: `rumdl check` on the three pages reported no issues. Vale reported 0 errors; its two warnings (sentence case in two headings) were fixed by renaming the headings.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger (empty: no user corrections in this work), overview page content, thin input. Findings are in the outline files, under "Gate summaries".
- Subject walks: 62, 46 and 34 sentences listed; 3, 4 and 0 rewritten. Verb walks: 14, 10 and 8 listed; 2, 2 and 0 replaced (1 flagged). Files: `dev/specs/docs/introduction-<page>.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `step-0.5-detect-repo.md`, `step-1-preflight.md`, `step-2-audit.md`, `step-2.5-spec-review.md`, `step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `02-workflow/step-6-build-verify.md`, `step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `step-10-pr-description.md`. Not read: `step-5-sidebar.md` and `step-7-redirects.md` (the brief leaves the sidebar and redirects to the merge), `03-patterns/decision-rules.md` and the other pattern files.

## Impact & rollout

- **Backward compatibility:** no URL changed. New URLs: `/introduction/how-it-works`, `/introduction/architecture`, `/introduction/interfaces`.
