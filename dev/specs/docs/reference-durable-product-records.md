# Outline: Durable product records

- Path: `docs/docs/reference/durable-product-records.mdx` (601 lines before this pass).
- Page type: reference, narrowed to what a customer reads. The user is not available; each gate summary is written here and the work continues.
- Work type: reorganizing existing docs. The plan entry is in "Use reference pages only to look up details" ([plan.txt](/private/tmp/claude-503/s/364297992217/scratchpad/plan.txt) lines 385 to 395): this page describes how Infrahub Sync stores its data internally, that part moves to the contributor documentation, and its list of validation messages becomes `reference/validation-messages.mdx`. Plan line 275: the page stays in Reference for now, because the pages need splitting first.
- Pull request scope: one pull request for the page; no file moves and no sidebar change.

## Gate 0: triage

- Kind of work: reorganizing existing docs, narrow. What stays on the customer part is checked against the code; what is internal is marked with a TODO that names the contributor page it moves to (`docs/docs/development/knowledge/`; the brief calls it `dev/knowledge/`, which does not exist in this repository).
- What is missing: nothing the plan asks for. The plan does not say how long records are kept or who can read them; both come from the code (see Gate 2).
- Route: Step 1, 2, 3 (no recommendations document exists).
- Pull requests: one.

Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

## Gate 2 and 2.7: audit and comparable pages

Placement for Step 0.5: docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts` (not edited), the build is `pnpm run build` in `docs/`, the base is `docs/v3-sidebar-sections`. Step 7 (redirects) is skipped: the page path does not change.

What the page holds today (601 lines):

| Lines | Section | Customer need | Verdict |
| --- | --- | --- | --- |
| 6 to 28 | Introduction | Partly: where records are stored | Rewrite; move the scratch directory and review-artifact sentences to the internal block |
| 30 to 134 | Configuration registry, finding codes | The finding codes: yes | The full tables already exist on `reference/validation-messages.mdx`. Tests read this page (see below), so keep the heading `### Finding codes` and every code in backticks; replace the tables by an index. `destination-branch-unsupported` is missing from the Validation messages page |
| 136 to 195 | Storage profiles, test injection | The five storage settings: yes (also on Service settings) | Keep the table (a test reads it); the test seam and library constructor are internal |
| 197 to 301 | Record and identity contract | The upgrade refusal: yes. The rest is internal | Move the upgrade refusal to a customer section; the rest stays, marked |
| 303 to 345 | Schedule records | One row per schedule kept after deletion: yes. Tables: internal | Customer sentence in the new retention section; tables stay, marked |
| 344 to 390 | Stored credential records, removed credential format | Encryption and "no value in clear text": yes (already on "Protect stored credentials and secrets"). Removed format: yes | Customer sentence plus a link; removed-format section stays customer |
| 392 to 415 | Destination check job records | Seven days: yes. Columns: internal | Customer sentence; rest stays, marked |
| 416 to 559 | Artifacts, bundles, limits, baseline | The 64 MiB limit and that internal files are not served: yes. The rest is internal | Customer sentences; rest stays, marked |
| 561 to 575 | Secret boundary | What is hidden: yes. Library-caller advice: internal | Customer section "What Infrahub Sync hides" |
| 577 to 601 | Sizing evidence | Internal (test fixture) | Stays, marked |

Tests that read this page (not edited in this pass): `tests/test_service_storage_docs.py` (the five storage settings in backticks, "standard credential-provider chain", "absolute `http` or `https` URL with no userinfo", "reaches Boto3 unchanged", the `S3Client` clause, "injected test seam", and none of "backup", "restore", "production hardening", "shared cache"); `tests/configuration/test_validation_core.py`, `test_schema_validation.py`, `test_warnings.py` (the heading `### Finding codes` and every frozen code in backticks). These decide what must stay.

Comparable pages (Step 2.7): Airbyte and Meltano document what a sync run stores and for how long (state, logs, retention settings); Fivetran documents what it retains and the data it never stores. The reader questions they answer are the four in the brief: what is stored, how long, what is hidden, who reads it. The outline follows those four.

Discrepancies and gaps found in the code:

- `reference/validation-messages.mdx` lists 13 declared-content codes; the code has 14. `destination-branch-unsupported` (`infrahub_sync/configuration/validation.py:69`) is not on it.
- The old text says "A database that an earlier build created keeps the `worker_environments` table, unused". No code in `infrahub_sync/` names that table, so the statement cannot be checked and is removed.
- The old text says the MVP does not expire or delete product records. Confirmed: no deletion of runs, results, events or artifacts exists (`DELETE FROM` appears only for accounts, tokens, sessions, credentials, adapter sources, check jobs, readiness and one guard row) and no setting names a retention period.
- Not known: whether a source record in the plan checkpoint can hold a credential value (plan.txt line 3396). Kept as a TODO.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. The domain-lifecycles table has no storage domain; the operations checked here are create, read, retain, delete, redact and upgrade for each kind of record.

## Gate 3: outline

Decision: keep the page in Reference as a reference page for what Infrahub Sync stores. Scope options: (a) only add TODOs; (b) write the customer part and mark the rest. Recommendation: (b), because a reader who asks "how long is my data kept" cannot find the answer today. Left out: moving the internal sections, because tests read them and the contributor pages do not exist yet.

Placement: Reference, `reference/durable-product-records.mdx`, quadrant reference (navigation map: "anything someone looks up to confirm a specific detail").

Customer sections, each with what it states and its source:

1. Opening: Infrahub Sync keeps a record of each run, configuration version, schedule and audit event in PostgreSQL, and a saved plan and its files in S3-compatible object storage; the record stays readable after Prefect no longer holds the flow run. Sources: `infrahub_sync/product_store/models.py:249-286`; `docs/docs/reference/sync-http-api.mdx` "Errors and retained state".
2. What Infrahub Sync stores: one table, one row per kind of data (run, audit event, request receipt, configuration version, schedule, stored credential, destination check, saved plan, internal checkpoint) with where it is and what it holds. Sources: `store.py` tables; `service/flow.py:409-422` (the public artifact is the saved plan review, id `plan-review`); `service/checkpoints.py:84-130` (internal checkpoints).
3. How long Infrahub Sync keeps it: nothing is deleted automatically and no setting changes that; a destination check ends after seven days (`product_store/destination_checks.py:52`); a deleted schedule keeps its row with state `deleted` (`store.py:640`); cancelling a run keeps it (`sync-http-api.mdx`); deleting a stored credential removes its revisions (`stored_credentials.py:101`). Prefect keeps its own detail on its own schedule. Not known: whether deletion of old runs is planned (TODO).
4. What Infrahub Sync hides: the credential values it knows of (environment values with credential-shaped names, userinfo of URLs, settings with credential-shaped names in source and destination, values released from stored credentials), shorter than six characters excepted (`execution.py:135, 383-440, 468-485`); where it applies (run records, links, results, events, receipts, public artifacts: `store.py:8395-8870, 10537`); where it does not (internal checkpoints, `store.py:10537`).
5. Who can read it: every human account reads runs, plans, results, logs, artifacts and events; no account reads a credential value; `worker` reads none of them and calls three routes; internal artifacts are listed nowhere and refused like an identifier that was never published; anyone with database or object storage access reads the files directly. Sources: `account_roles.py:69-98`, `service/route_permissions.py`.
6. Limits: a saved plan is at most 64 MiB and is refused at the plan stage (`product_store/bundle.py:54`; `service/checkpoints.py`).
7. Databases that an earlier build created: the service refuses to start (`store.py:1225-1245`, columns at line 557).
8. Configuration registry and finding codes (anchor `#finding-codes` kept): append-only versions, registration validates first; index of the codes with a link to Validation messages.
9. Versions in the removed credential format (kept, anchor kept).

Internal sections, kept in place under a TODO each that names the contributor page: Storage profiles (test injection, library constructor), Record and identity contract, Schedule records, Stored credential records, Destination check job records, Artifact publication and lookup, Internal artifacts and run bundles, Configuration safety baseline, Reproducible sizing evidence. Target pages under `docs/docs/development/knowledge/`: a new "Product store" page for record and identity, schedule and credential records, the baseline and the sizing evidence; the existing `plan-artifact.md` page for artifacts and run bundles; the existing `configuration-foundation.md` page for the registry. This is a recommendation; no contributor page covers these sections today.

Why-layer: no "why you would use it" paragraph applies; this is a look-up page. The claim of the opening (the record stays after Prefect detail expires) is sourced from `sync-http-api.mdx` and the old text.

Anchors kept: `#finding-codes`, `#record-and-identity-contract` (the upgrade refusal text is on a customer section; the internal section keeps the heading and a link), `#versions-in-the-removed-credential-format`, `#stored-credential-records`.

Inbound links (grep `durable-product-records`): `mapping/register-and-validate.mdx:31`, `plan-and-apply/create-review-apply.mdx:572`, `deploy/troubleshoot.mdx:18` (all `#finding-codes`), `deploy/install/adapters.mdx:512` (`#record-and-identity-contract`), `docs/sidebars.ts:171`.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/overview-page-content.md` (the page is not an overview or a hub; the Plan row asks for it only for a page that introduces a capability).

## Gate 9 and 10: pre-pull-request audit and description

Filled in at the end of the work; see the report and `reference-durable-product-records.checks.md`.

Rules read for Draft, Build and Ship: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
