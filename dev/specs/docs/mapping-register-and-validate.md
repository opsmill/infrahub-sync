# Outline: Register and validate a sync configuration

Page: `docs/docs/mapping/register-and-validate.mdx`. Type: how-to with a tab for the web interface and a tab for the CLI. Proposed length: 100 to 150 lines (plan line 1506). Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93, line 1469 of the plan text. Status in plan: merge.
Model page: `schema/create-and-load.mdx` in the Infrahub documentation.

## Decision

Merge the registration and validation text of `docs/docs/mapping/configuration-package.mdx` (sections "Registration and versions", "Check a package before registering it", "Register a package from the web interface", "Validate a version") and `docs/docs/plan-and-apply/running-a-sync.mdx` ("Register the package", "Validate the registered version") into one page. Research changed:

1. The plan says `configs check --branch` "needs an administrator token". The current page says it needs the Configuration Manager role or an administrator, and that other accounts get HTTP 403 (`docs/docs/mapping/configuration-package.mdx` lines 190-195). The page follows the repository. Question 1 asks a maintainer to confirm.
2. The plan lists "causes to check first" for `configs-validation`. The response does not name the defect (configuration-package.mdx line 165). Causes the same page lists: a stored credential that does not exist or lacks a field (lines 204-206), a V2 `config.yml` file (lines 206-207), and the findings in "Validate a version". The page lists these and no others.
3. Validation without a branch does not read the Infrahub schema; with a branch it does. Both modes check that a stored credential exists with the right fields, not that the source system accepts it (plan line 1508; configuration-package.mdx lines 197-200).
4. Plan approval is removed (PR #471); the page does not name it.

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | Three steps: check a file that is not registered, register it as a version, validate a registered version. A check stores nothing. | `configuration-package.mdx` lines 106-136, 179-190 |
| Why check before the first sync | In V2, errors appeared in the middle of a sync, and one team lost significant time to an undocumented field. | plan line 1475 (roadmap INFP-651, discovery brief; Notion) |
| What each check covers | Without a branch: declared content against the adapter declarations, and each stored credential's existence and fields. With a branch: also mapped kinds, attributes, relationships, Dropdown values, the import account's permissions, and the `source` and `owner` settings. Neither contacts the source system. | `configuration-package.mdx` lines 197-200; `running-a-sync.mdx` lines 131-137; `infrahub_sync/cli.py` lines 954-975 |
| Register (tabs) | CLI: `configs register`, then `configs version` for a new version. Web interface: Register is enabled only when the file is valid against the chosen branch, unless "Register without validation" is chosen; "Add a version to NAME" adds a version. Names are unique. | `configuration-package.mdx` lines 117-136, 238-304; `frontend/src/features/configurations/PackageReview.tsx` lines 276, 376, 411 |
| Validate (tabs) | `configs validate CONFIG VERSION --branch BRANCH`; read every page of findings with `--offset` (default limit 256). Exits 1 on an error finding on the returned page. | `infrahub_sync/cli.py` lines 954-975 |
| When registration fails | `configuration-name-in-use` names the other configuration and prints the `configs version` command. `configs-validation` does not name the defect. | `configuration-package.mdx` lines 144-171 |
| Check the result | A registered version with no error finding against the branch the sync writes to. | plan line 1503 |
| Next | "Store source credentials" for credential findings, "Update a sync configuration", "Create, review and apply a plan", and the Python client and HTTP API for the same steps from code. | plan line 1504 |

Leaves out: retry keys (Call the Sync HTTP API), converting a V2 file (Move from V2 to V3), the list of finding codes (Validation messages).

## Sources

- Plan entry lines 1469-1510.
- `docs/docs/mapping/configuration-package.mdx`, `docs/docs/plan-and-apply/running-a-sync.mdx`, `infrahub_sync/cli.py` (lines 830, 863, 954, 1125), `frontend/src/features/configurations/PackageReview.tsx`, `frontend/src/features/configurations/package-review.ts` line 239.

## Open questions

1. Which account may run `configs check --branch`: an administrator only (plan line 1496), or a Configuration Manager as well (`configuration-package.mdx` lines 190-195)?
2. Why does registration refuse a sync configuration that names a local adapter, and does the Sync API name the reason? (plan line 1509; `docs/docs/integrations/local-adapters.mdx`)
3. When the destination is another system, what does validation check, in which release and for which adapters? (plan line 1510)

## Gate summaries

The user is not available, so each gate is written here and the work continues.

### Gate 0: kind of work and route

- Kind of work: new feature docs (how-to with tabs). The page does not exist at the `docs/v3-adapter-pages` head, and the sources are the approved documentation plan and the code, so it is not a smaller update.
- What is available: the plan entry (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), the code in this repository, and the pages the plan names as sources, at their current paths.
- What is missing: Whether `configs-validation` will name the defect later is not known. The web interface is described from its source code and was not run.
- Route: Step 1, Step 2, Step 2.7, Step 3. The plan is treated as the agreed structure.
- Pull requests: one pull request for the five Mapping pages (proposal; the user decides).
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/` (Docusaurus), sidebar `docs/sidebars.ts`. Not changed in this run.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Existing pages read: `docs/docs/mapping/configuration-package.mdx` (lines 106-336, with lines 179-215 in full), `docs/docs/plan-and-apply/running-a-sync.mdx` headings and lines 130-137.
- Inconsistency: the role needed for `configs check` (Decision 1).
- Not tutorial-shaped.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: comparable docs and gap list

- Benchmark: Infrahub's own model page named in the plan. Comparable products for the feature class "data sync" (Airbyte, Meltano) and NetBox's populating-data page were not opened in this run, because of the token budget. The structure below therefore rests on the plan's model page and not on a comparison. Not known: what those products add.
- Lifecycle of a sync configuration (domain-lifecycles): `infrahub_sync/cli.py` has `configs register` (line 830), `version` (863), `list` (900), `show` (919), `versions` (934), `validate` (954), `check` (1125) and `convert` (1173). There is no delete or edit command. A registered version never changes, so the update page and the register page both describe adding a version.
- Sourceable gaps: all content in the table above, each with a source.
- Questions only the owner can answer: Questions 1 to 3 above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline

- Scope: the page as the plan defines it. No larger or smaller option, because the page does not exist yet.
- Placement: section "Mapping", file `docs/docs/mapping/register-and-validate.mdx`, as the plan's sidebar structure says. The navigation map says Sync content lives in the Sync repository (`docs.infrahub.app/sync`), which this repository is.
- Pattern: one page per task, no hub and spokes inside the page.
- Why-layer: the situation paragraph is sourced to the Notion pages listed under Sources; the plan marks no part of it as reasoned.
- Tutorial verdict: not applicable.
- Pull request scope: one pull request for all five Mapping pages.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure, and the brief limits this run to Steps 0 to 3; the page entry was checked against the repository instead); `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one page per task in the Mapping section, no tutorial); the Draft, Build and Ship rows (no page is drafted in this run).

## Draft gates (Step 9 and Step 10)

The user approved the drafting round, so these gates are written here and the work continues.

- Step 9 audit passes run: factual (claims re-checked against `infrahub_sync/cli.py`, `frontend/src/features/configurations/PackageReview.tsx` and the existing pages), placement (file path matches this outline), customer data (no customer or personal name in the page), voice failure modes and naturalness (read through; subject and verb walks in `dev/specs/docs/mapping-register-and-validate.checks.md`), terminology, corrections ledger (no user corrections in this session: none to apply), overview page content (overview page only), thin input (the why-layer comes from Notion; open items are TODO comments).
- Correction to this outline: the plan lists the causes to check first for `configs-validation`, and `configuration-package.mdx` lines 164-177 has that list with a source. The register page lists them. The Decision section above that says the list had no source is wrong.
- Step 10: the pull request description for the group is `dev/specs/docs/mapping.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `_checklist.md`.
