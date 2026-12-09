# Outline: Update a sync configuration

Page: `docs/docs/mapping/update.mdx`. Type: how-to. Proposed length: 60 to 90 lines (the plan gives none; recommended, based on the plan's model page `profiles/update.mdx`). Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93, line 1512 of the plan text. Status in plan: missing.

## Decision

Write one new page that collects facts now spread over three pages: `docs/docs/plan-and-apply/running-a-sync.mdx` ("Change a registered package", line 949), `docs/docs/mapping/configuration-package.mdx` (versions, lines 117-132) and `docs/docs/automated-syncs/orchestration.mdx` (lines 291-293). Research changed:

1. The page covers two triggers: the mapping changes, or the Infrahub schema changes. The plan's claim that "existing sync configurations need no extra step because each sync reads the schema when it starts" is only partly verified (Question 1).
2. The web interface can add a version (`frontend/src/features/configurations/PackageReview.tsx` lines 376 and 411) and change a schedule to a newer version ("Change to version N", `frontend/src/domain/schedule-page.ts` line 171). The page therefore uses tabs for the CLI and the web interface in these two steps.
3. The warning for a schedule on an older version reads `warning: a newer version of this configuration exists: <config_id> version <n>` (`orchestration.mdx` lines 291-293).

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | A registered version never changes. Changing a mapping means registering a new version of the same configuration; schedules keep the version they name until the reader changes it. | `configuration-package.mdx` line 132; `orchestration.mdx` lines 291-293 |
| Why | During onboarding a team changes its Infrahub schema often; in V2 it regenerated and repackaged Python files after every change. | plan line 1519 (roadmap INFP-652, messaging brief; Notion) |
| Change the mapping (steps) | 1. Edit the file and register it with `configs version` (not `configs register`, which creates a separate configuration), or "Add a version" on the Configurations page. 2. Validate the new version against the branch. 3. Create and review a plan with `--version` set to the new version. 4. Change each schedule to the new version with `schedules change`, or "Change to version N". The order is a dependency, so numbered steps. | `running-a-sync.mdx` lines 949-960; `infrahub_sync/cli.py` lines 863, 954 |
| After an Infrahub schema change | Validate the current version against the branch. If findings appear, change the mapping as above. A plan saved before the change is refused at apply with `PlanSchemaChangedError`; create a new plan. | `running-a-sync.mdx` lines 1018-1020; `infrahub_sync/plan/errors.py` line 474 |
| What Infrahub Sync does | Applying a saved plan checks that the schema still matches; schedules on an older version print a warning. | same; `orchestration.mdx` lines 291-293 |
| Check the result | Every schedule uses the new version and every plan matches the current schema; `schedules list` prints no warning. | plan line 1542 |
| Next | "Register and validate a sync configuration", "Manage schedules", "Recover a failed sync" (applying stopped partway because the schema changed). | plan line 1543 |

Leaves out: other schedule settings and resuming an interrupted apply (their own pages).

## Sources

- Plan entry lines 1512-1544.
- `docs/docs/plan-and-apply/running-a-sync.mdx`, `docs/docs/mapping/configuration-package.mdx`, `docs/docs/automated-syncs/orchestration.mdx`, `infrahub_sync/cli.py`, `infrahub_sync/plan/errors.py`, and the two frontend files above.

## Open questions

1. Is it true that each sync reads the Infrahub schema when it starts? Only the capabilities page and the roadmap (INFP-652) say it; this run found only the apply-time refusal (`infrahub_sync/plan/errors.py` line 474).
2. Is a schedule ever moved to the newest version automatically, or does the reader always change it? Nothing in the repository says; the page states current behavior only.

## Gate summaries

The user is not available, so each gate is written here and the work continues.

### Gate 0: kind of work and route

- Kind of work: new feature docs (how-to). The page does not exist at the `docs/v3-adapter-pages` head, and the sources are the approved documentation plan and the code, so it is not a smaller update.
- What is available: the plan entry (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), the code in this repository, and the pages the plan names as sources, at their current paths.
- What is missing: Why a schema change matters to a reader comes from the Notion pages. Whether the schema is read at the start of every sync is not confirmed in the repository.
- Route: Step 1, Step 2, Step 2.7, Step 3. The plan is treated as the agreed structure.
- Pull requests: one pull request for the five Mapping pages (proposal; the user decides).
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/` (Docusaurus), sidebar `docs/sidebars.ts`. Not changed in this run.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Existing pages read: `docs/docs/plan-and-apply/running-a-sync.mdx` headings and lines 949-960 and 1018-1020, `docs/docs/automated-syncs/orchestration.mdx` lines 285-295, `docs/docs/mapping/configuration-package.mdx` lines 117-136.
- The facts are on three pages and no page covers the task (plan line 1518).
- Not tutorial-shaped.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: comparable docs and gap list

- Benchmark: Infrahub's own model page named in the plan. Comparable products for the feature class "data sync" (Airbyte, Meltano) and NetBox's populating-data page were not opened in this run, because of the token budget. The structure below therefore rests on the plan's model page and not on a comparison. Not known: what those products add.
- Lifecycle of a sync configuration (domain-lifecycles): `infrahub_sync/cli.py` has `configs register` (line 830), `version` (863), `list` (900), `show` (919), `versions` (934), `validate` (954), `check` (1125) and `convert` (1173). There is no delete or edit command. A registered version never changes, so the update page and the register page both describe adding a version.
- Sourceable gaps: all content in the table above, each with a source.
- Questions only the owner can answer: Questions 1 and 2 above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline

- Scope: the page as the plan defines it. No larger or smaller option, because the page does not exist yet.
- Placement: section "Mapping", file `docs/docs/mapping/update.mdx`, as the plan's sidebar structure says. The navigation map says Sync content lives in the Sync repository (`docs.infrahub.app/sync`), which this repository is.
- Pattern: one page per task, no hub and spokes inside the page.
- Why-layer: the situation paragraph is sourced to the Notion pages listed under Sources; the plan marks no part of it as reasoned.
- Tutorial verdict: not applicable.
- Pull request scope: one pull request for all five Mapping pages.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure, and the brief limits this run to Steps 0 to 3; the page entry was checked against the repository instead); `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one page per task in the Mapping section, no tutorial); the Draft, Build and Ship rows (no page is drafted in this run).

## Draft gates (Step 9 and Step 10)

The user approved the drafting round, so these gates are written here and the work continues.

- Step 9 audit passes run: factual (claims re-checked against `infrahub_sync/cli.py`, `frontend/src/features/configurations/PackageReview.tsx` and the existing pages), placement (file path matches this outline), customer data (no customer or personal name in the page), voice failure modes and naturalness (read through; subject and verb walks in `dev/specs/docs/mapping-update.checks.md`), terminology, corrections ledger (no user corrections in this session: none to apply), overview page content (overview page only), thin input (the why-layer comes from Notion; open items are TODO comments).
- Step 10: the pull request description for the group is `dev/specs/docs/mapping.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `_checklist.md`.
