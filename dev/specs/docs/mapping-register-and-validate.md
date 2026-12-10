# Outline: Register and validate a sync configuration (round 2)

Page: `docs/docs/mapping/register-and-validate.mdx`. Type: how-to with a web interface tab and a CLI tab, plus reference sections for the details that other pages link to. Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93 (plan text lines 1469-1510). Plan status: merge. Plan length: 100 to 150 lines. Result: 237 lines (was 358).

## Decision

Kind of work: reorganization of an existing page (it held a first draft followed by a second copy of the old merged text). Pattern: single-page merge. The user is not available, so each gate is written here.

What the research changed against the earlier outline and the plan:

1. Role: `configs check` in every form, `configs validate` in every form, `configs register` and `configs version` need the Configuration Manager role or an administrator. Sources: `infrahub_sync/service/config_routes.py` lines 1155-1162 (`require_publisher`), 1185-1192 (`check_publisher`); `infrahub_sync/service/route_permissions.py` line 94 and `infrahub_sync/service/app.py` lines 411-415 (every validate of a registered version needs `MANAGE_CONFIGURATIONS`); `infrahub_sync/account_roles.py` lines 111-119 (an administrator holds every permission). The plan's "administrator token" is outdated. Earlier TODO and open question 1 are resolved.
2. A `configs-validation` refusal does name the defects: the CLI prints one `finding:` line for each finding (`infrahub_sync/cli.py` lines 377-389, 845-847; `config_routes.py` lines 413-439). The plan says it does not; the page now says to read the findings and look each code up in Validation messages.
3. `configs validate --destination` also exits 1 on an error finding on the printed page (`cli.py` lines 1017-1032); the earlier page said only `--branch`.
4. Validation without a destination check does not read the source: `infrahub_sync/configuration/validation.py` imports no HTTP client, and only the destination check job reads the destination. Whether an adapter's own validator can contact the source is not documented (TODO kept).
5. A destination check reads a schema only for an adapter whose declaration states `destination_schema_read: true`; at `origin/main` of `opsmill/infrahub-sync-adapters`, only `peeringmanager` states it (`adapters/peeringmanager/infrahub-sync-adapter.json` line 14; `infrahub_sync/runtime_schema/worker.py` lines 286-310). This answers the earlier question 3 for the current releases.
6. The `adapter` key and `adapters_path` are refused because Sync selects an adapter by `name` (`infrahub_sync/configuration/models.py` lines 237-289; `docs/docs/reference/validation-messages.mdx` line 44). This resolves the local-adapter TODO; the plan's source page `local-adapters.mdx` no longer exists.
7. The web interface shows **Validation branch** only for an Infrahub destination (`ConfigurationReview.tsx` lines 406, 619) and writes "Valid against the destination" otherwise (`configuration-review.ts` lines 318-322).
8. The web interface validates again when a stored credential named by a finding is created or changed (`CredentialRefusal.tsx` lines 147-179; plan line 1502).
9. Dropped: the sentence that the worker ignores `INFRAHUB_DEFAULT_BRANCH` and `INFRAHUB_DEFAULT_BRANCH_FROM_GIT` (no code in `infrahub_sync` reads either), and the sentence that a check records nothing in the audit history (not found in the code).
10. Plan approval is removed (PR #471); the page does not name it.

Scope kept as the plan says, with two deviations, each because another page links to the anchor: "Retry keys" and "Convert a config.yml file" stay as short sections. Both belong on other pages according to the plan ("Call the Sync HTTP API", "Move from V2 to V3"); see the report.

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | Registering stores a version; validating reports problems before a sync; in V2 errors appeared in the middle of a sync | plan line 1475 (roadmap INFP-651, discovery brief, requirement 4) |
| Before you start | File, stored credentials, schema loaded for branch validation, role | `config_routes.py` 1159; `credentials.mdx` |
| Three operations | Check stores nothing; register stores an immutable version; validate a registered version | plan line 1477 |
| What each check covers (anchor) | Without a destination check, with one, which adapters read a schema, finding fields | `validation.py`; `capabilities.py`; adapter declaration |
| Check, register and validate (tabs) | Web interface and CLI steps | `cli.py` 855-1032, 1202-1275; `ConfigurationReview.tsx` |
| Check a file before registering it (anchor) | Role, flags, wait, exit codes, `destination_read` values | `cli.py` 1202-1302; `config_routes.py` |
| Web interface checks and refusals (anchor) | Every message of the review step | `configuration-review.ts` |
| Registration and versions (anchor) | Unique names, immutable versions, output fields | `cli.py` 855-922; `store.py` 4875-4915 |
| When registration fails (anchor) | Name in use, validation findings, parse refusals, V2 file | `cli.py` 360-420; `models.py` 237-289 |
| Versions registered without validation (anchor) | The mark in the web interface and the CLI | `detail-version-bar.tsx`; `cli.py` 770-790 |
| Choose the destination branch (anchor) | Declared branch, then `--branch`, then `main` | `cli.py` 2267-2286; `runtime.py` 45-54 |
| Retry keys (anchor) | `--idempotency-key`, retry with the printed `config_id` | `cli.py` 855-922 |
| Convert a config.yml file (anchor) | The command and the six manual steps | `docs/docs/deploy/maintain/v2-to-v3.mdx` |
| Check the result | A registered version with no error finding is ready for a plan | plan line 1503 |

## Open questions

1. Whether the configuration validator that an adapter adds can contact the source system is not documented. The adapter authors can answer. (Also in `mapping-register-and-validate.questions.md`.)
2. Which page owns "Retry keys", "Choose the destination branch" and "Convert a config.yml file": the plan places the first two on other pages and this page keeps them because seven pages link to its anchors.

## Gate summaries

### Gate 0: kind of work and route

- Kind of work: reorganization of an existing page. The page exists and holds a duplicated first draft; the sources are the plan and the code.
- Missing: nothing that blocks drafting. Not known: whether an adapter validator contacts the source (question 1).
- Route: Step 1, 2, 2.7, 3, then draft. One pull request is not mine to open; the coordinator merges the branch `docs/page-mapping-register-and-validate`.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Read in full: the page (358 lines). Sections found: a first draft of about 120 lines, then a second copy of the registration, check, web interface, destination branch, paging, retry and conversion text.
- Inconsistencies: the two halves repeat the check output, the paging rule and the web interface messages; the role for `configs check` is stated two ways; "the response does not name the defect" is wrong (see Decision 2); the TODO comments about the role and local adapters are answered by the code.
- Not tutorial-shaped.
- Inbound anchors that must stay: `#check-a-file-before-registering-it`, `#registration-and-versions`, `#choose-the-destination-branch`, `#versions-registered-without-validation`, `#convert-a-configyml-file`, `#web-interface-checks-and-refusals`, `#retry-keys`.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: comparable docs and gap list

- Lifecycle (domain-lifecycles): `cli.py` has `configs register`, `version`, `list`, `show`, `versions`, `validate`, `check` and `convert`. There is no delete or edit command, and a registered version never changes. The page says so.
- Comparable products (Airbyte, Meltano, NetBox) were not opened in this run; the structure rests on the plan's model page (`schema/create-and-load.mdx` in the Infrahub documentation). Not known: what those products add.
- Sourceable gaps: all content in the table above, each with a source in the code.
- Questions only the owner can answer: question 1 above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline

- Scope options: the change asked for (remove the duplicate half, keep the anchors) is the chosen scope. The fuller rework (move retry keys, conversion and the destination branch to the pages the plan names) needs edits to other pages, so it is listed in the report.
- Placement: section Mapping, `docs/docs/mapping/register-and-validate.mdx`, unchanged. Pattern: single-page merge.
- Why-layer: the V2 situation comes from the plan entry (roadmap INFP-651, discovery brief), written without the customer name.
- Tutorial verdict: not applicable.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`

## Draft gates (Step 9 and Step 10)

### Gate 9: pre-PR audit

- Factual pass: every command, flag, exit code, field and web interface label was checked against the files named in the table above. Counts are in the checks file.
- Placement pass: path unchanged; sidebar unchanged.
- Customer-data pass: no customer name, person, quote or real address on the page. The plan's customer name is not carried.
- Voice-failure-mode pass and naturalness read: done; two sentences with a page as the subject were reworded.
- Terminology pass: "sync configuration", `sync-configuration.yml`, "sync worker", "Sync API" match `dev/guidelines/documentation-vocabulary.md`.
- Corrections-ledger sweep: no user corrections in this run; the facts from earlier page agents (credential plus credential setting refused at parse time, role for installing adapters, Peering Manager as a destination) do not conflict with the page.
- Overview content check: not an overview page.
- Thin-input tell: the page states when to run each operation; the V2 situation comes from the plan.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`

### Gate 10: pull request description

Not written: the coordinator opens the pull request. Content for it: this outline, the checks file and the report.
- Rules read: `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`
- Rules not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure); `03-patterns/overview-page-content.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (not an overview, hub or tutorial); `03-patterns/section-wide-migration.md` (one page); `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change).
