# Outline: Validation messages

- Path: `docs/docs/reference/validation-messages.mdx`
- Page type: reference. Proposed length: 100 to 150 lines, mostly tables.
- Work type: reorganizing existing docs (the finding codes move out of `docs/docs/reference/durable-product-records.mdx` lines 30 to 131).
- Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 3903 to 3947.
- Pull request scope: one pull request for all five pages of this group, to confirm.

## Decision (scope, placement, pattern)

- Scope: the plan's page. Two corrections from the code and the current page: the declared-content group has thirteen codes, not twelve (see below); and the severity of `omission-contradicts-mapping` is `error`, so it does not belong in a group of warnings.
- Placement: "Reference", `reference/validation-messages.mdx`. Pattern: one reference page; a table per group of codes.
- Left out: the rest of `durable-product-records.mdx` (contributor documentation, except the storage settings and the statement about encryption); the HTTP status codes and error codes of the API (HTTP API reference).

## Page shape

Opening: "A finding is what validation reports about a sync configuration: a code, a severity, a location in the file and a message. Find the code below to see what it means and what to change." Source: `durable-product-records.mdx` lines 41 to 45.

### Sections, with what each states and its source

1. What a finding is
   - Fields: `code` (stable, machine-readable), `severity` (`error` or `warning`), `location` (a JSON Pointer into the package), `message`. An `error` prevents a sync; a `warning` does not. Several defects give several findings, up to 256. Message wording and layout can change; the code does not. Source: `durable-product-records.mdx` lines 41 to 54 and the `finding-limit-reached` row. The limit of 256: the row says "reported first" and the reported set then holds 257 items (row text, line 62).
   - When two checks reach the same pointer, the first to judge it reports. Source: line 54.
2. Which check produces which group
   - Registration and every validation: declared content (13 codes) and the stored credentials the file names (3 codes, also returned with HTTP 422 when a plan, sync, verify, apply or resume starts). Source: lines 52 to 54, 79 to 84.
   - Validation with a branch (`configs validate --branch <name>`, or `branch` on `POST /configs/{config_id}/versions/{registry_version}/validate`): schema, permissions and the `source` and `owner` settings of the branch (9 codes). Source: lines 92 to 98.
   - Omissions and optional features (3 codes, one of them an `error`). Source: lines 122 to 130.
   - Adapter-specific codes, for example `unsafe-rest-request-endpoint`. Source: line 71 to 72 of the earlier file; found in `infrahub_sync/adapter_files/declaration.py`.
3. One table per group: code, severity, what it means, where it points, what to change. The "what to change" part is stated in the current tables for some codes only (for example `credential-not-used`: remove `credential`; `unsupported-sync-store`: remove the block); the codes without it are listed at the draft step and each gets a statement from a source or "not known" (question 2). All 28 codes named on the current page exist in the code: `infrahub_sync/configuration/validation.py`, `credential_admission.py`, `schema_validation.py`, `warnings.py`, `storage.py`. Count check: declared content 13 (`adapter-override-not-supported`, `adapter-role-mismatch`, `adapter-validator-finding`, `credential-not-used`, `endpoint-not-absolute`, `endpoint-not-relative`, `finding-limit-reached`, `inline-credential-value`, `missing-adapter`, `unsupported-sync-store`, `setting-contains-credential-material`, `setting-not-a-string`, `undeclared-setting`); stored credentials 3 (`credential-not-found`, `credential-field-missing`, `credential-method-unknown`); branch 9 (`destination-schema-mismatch`, `destination-dropdown-value-not-in-choices`, `destination-permission-missing`, `destination-lineage-node-not-found`, `destination-lineage-node-ambiguous`, `destination-schema-read-failed`, `destination-schema-unsupported-semantics`, `destination-schema-validation-unsupported`, `unsupported-destination-write`); omissions and features 3 (`intentional-omission`, `omission-contradicts-mapping`, `optional-feature-unqualified`).
4. Refusals that come before any finding
   - A `credentials` key or a `$credential` reference: `credential-format-removed` (`infrahub_sync/configuration/removed_credential_format.py`); a V2 `config.yml`: `v2_configuration`; a file that is not a valid package: `invalid_package` (both in `infrahub_sync/service/config_routes.py`); a name that another configuration has: `configuration-name-in-use` (`infrahub_sync/client/errors.py`). Source: `durable-product-records.mdx` lines 74 to 76 (the first sentence); the other three reasons are in the plan (line 3926) and found by name in the code; their meaning is not re-read in this outline.
5. Codes that an adapter adds: `unsafe-rest-request-endpoint` and the adapter that reports it. The adapter is not named in the sources read; see question 4.

### What Infrahub Sync does without the reader
- Registration validates before it stores anything, so a refused file creates no version; validating a registered version checks it against the adapters installed now, so a version accepted earlier can report findings later. Source: `durable-product-records.mdx` lines 36 to 39.

## What the research changed

- Group counts verified against the current page and the code: 13, 3, 9 and 3 (the plan says twelve for the first group; the current page says "thirteen error codes", line 52).
- Group names: "declared-content core" and "warning channel" are internal names; the page says "the content of the file" and "omissions and optional features" (plan line 3945).
- Comparable (plan's model page): Infrahub's error catalogue, one entry per stable code after a first paragraph that tells the reader to act on the code. The page copies this: the first paragraph says to act on the code.

## Domain lifecycle check

Operations on a sync configuration: register, validate (declared content), validate with a branch, register a new version, start a run (credential codes return 422). The page covers findings for each of those. Deleting or disabling a configuration has no finding codes in the sources read.

## Source mapping

| Section | Sources |
| --- | --- |
| 1, 2 | `docs/docs/reference/durable-product-records.mdx` 30 to 54, 79 to 98, 122 to 130 |
| 3 | same file 56 to 130; the five code files above |
| 4 | same file around line 74; `service/config_routes.py`, `client/errors.py` |
| why and when | plan lines 3907 to 3909 (roadmap card "Validate a sync configuration before it runs") |

## Corrections ledger

None yet.

## Gate summaries

### Step 0 (triage)
- Work type: reorganizing existing docs. Missing: the "what to change" text for codes whose current row has none (question 2). Route: Step 1, 2, 2.7, 3.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Step 2 (audit)
- Read: `durable-product-records.mdx` lines 30 to 135 (rows truncated at about 210 characters, so some "what to change" text was not seen). Not read: lines 135 to 574.
- Findings: `omission-contradicts-mapping` is an `error` under a "Warning-channel" heading.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.7 (comparable docs, code accuracy)
- Code checked: each of the 28 finding codes and four refusal reasons exists as a string in the named files. Not checked: severities and meanings in the code.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Step 2.5 not read: no recommendations document.

### Step 3 (outline)
- Scope, placement and pattern as above. The why-layer (a team fixes a configuration error before a sync) comes from the roadmap card named in the plan (Notion, not re-read) and from `durable-product-records.mdx` lines 41 to 45. Pull requests: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines only), `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/*` (a reference page).

## Open questions

1. Do the problem types that a plan reports for source records (for example `required_peer_excluded_by_filter`, `infrahub_sync/load_report.py`) belong on this page or on "Create, review and apply a plan"? They are reported by a plan, not by validation (plan line 3947).
2. Who supplies the "what to change" text for each code whose current row gives none? The list is produced at the draft step.
3. Which page documents the `omissions` key and the `incremental` feature that the warnings point to? The plan says neither is documented for readers (plan line 3946); the page would link to it.
4. Which adapter reports `unsafe-rest-request-endpoint`? Found in `infrahub_sync/adapter_files/declaration.py`; the adapter is not named in the sources read.

## Gate summaries for the draft (Steps 4 to 10)

Written without a user; each gate continued automatically.

- Step 4 (draft): the page is at the path this outline proposes. Where an open question has no answer, the page holds a `{/* TODO: ... */}` comment and the fact is not in the prose. Deviation from the outline: codes without a stated fix are listed in a TODO; the adapter that reports `unsafe-rest-request-endpoint` and the page for `omissions` are TODO comments.
- Step 6 (build): `pnpm run build` in `docs/` succeeded ("Generated static files in build"); the build wrote `automate/http-api`, `automate/python-client`, `reference/glossary`, `reference/service-settings` and `reference/validation-messages`. `docs/build` was deleted. The build reports no broken link or anchor for these pages. Steps 5 (sidebar) and 7 (redirects) are skipped: the brief says the sidebar entries, removals and redirects are made once at merge.
- Step 8 (cross-references): no page was moved or deleted, so no stale link was created. The old pages stay in place; the pull request description lists them.
- Step 9 (audit): factual pass: each claim re-checked against the source named in this outline, and the setting rows, finding codes and request bodies re-read from the source files while drafting (not every default was re-checked against the code, see the pull request description). Placement: paths match the outline; sidebar placement is not done yet. Customer-data pass: grep of the five pages and the outlines for customer names, people and email forms returned no match. Voice failure modes: read against `failure-modes.md`; findings fixed are in the checks file. Terminology: `product-terminology.md`; Infrahub Sync terms follow the vocabulary page where it was read. Corrections ledger: no user corrections in this session. Overview-page check: not applicable (how-to and reference pages). Thin-input tell: the pages state when to use them only where a source or a labelled recommendation supports it; the gaps are TODO comments.
- Subject and verb walks: see the checks file beside this outline, with counts.
- Step 10: the pull request description for the group is `dev/specs/docs/automate-reference.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Revision round (code re-check)

Corrections from the code, each applied to the page:
- `destination-branch-unsupported` was missing (`validation.py` 69, 574-592): the content group has 14 codes.
- Line ~24: a validation without `--branch` or `--destination` reads no destination (`cli.py` 1017-1019); `--destination` alone reads `destination.settings.branch` or `main` (`schema_validation.py` 481-485); permission and lineage checks need a branch (`_access_findings`, 335).
- `adapter-override-not-supported` is a finding for the source only; a destination `adapter` is refused at parse (`models.py` 282-289).
- `inline-credential-value` applies only without a named credential; the other case is refused at parse (`models.py` 251-270), listed under `invalid_configuration`.
- Parser refusals give findings with code `invalid-configuration` (`product_store/configs.py` 136, 796-810).
- `adapter-validator-finding` message holds no adapter text (`validation.py` 391-406); the old "read the findings of the adapter" was wrong.
- Added codes: `invalid-lineage-setting`, `invalid-pagination-size`, `invalid-max-concurrent-execution`, `invalid-parallel-read-kinds` (`infrahub_lineage.py`, `capabilities.py` 188-225); `unsafe-rest-request-endpoint` adapters resolved (adapters repo `origin/main`: djangorestapi, genericrestapi, peeringmanager, webex).
- Read-failure reasons (`capabilities.py` 355-387), the 60-second wait (line 285), credential commands run by a Credential Manager (`credential_admission.py` 157), per-stage credential blocks (`STAGE_CREDENTIAL_BLOCKS`), finding-limit applies to the content check only (`validation.py` 709-727), sort order (`models.py` 979-984), web interface shows location and message only (`ConfigurationReview.tsx` 871).
- Message wording added from the code for codes with fixed templates.
- Left out: `configuration-version-invalid` (only in adapter install pre-checks; the API lists its 503).
- Coordinator message: linked `incremental-extraction.mdx`; kept "every extraction runs in full".

Steps 5 and 7 skipped (no sidebar or URL change). Rules read: all files in the Start, Research, Plan, Draft, Build and Ship rows of SKILL.md except `03-patterns/*`, `02-workflow/step-2.5-spec-review.md`, step-5, step-7 (not needed: reference page, no outline from user, no sidebar change).
