# Outline: Overview of the Mapping section

Page: `docs/docs/mapping/overview.mdx`. Type: overview of a section. Proposed length: 40 to 70 lines (plan line 1306). Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93, line 1264 of the plan text.
Model page: `schema/overview.mdx` in the Infrahub documentation (concept, parts, list of the section's pages).

## Decision

Build the page as the plan describes: five concepts, no commands, no configuration example, then the list of the section's pages. The research changed three things in the plan entry:

1. The plan says a mapping mismatch stops the sync "before it writes anything". This holds only when a plan is created. At apply, each field is checked before each write and earlier writes stay applied (plan line 1309). The page does not repeat the earlier claim.
2. "Each sync reads the Infrahub schema when it starts" has no source in this repository. It comes only from the capabilities page and the roadmap (INFP-652, Notion). `PlanSchemaChangedError` (`infrahub_sync/plan/errors.py:474`) shows that apply compares the schema with the plan. Question 2 asks a maintainer to confirm the start-of-sync claim.
3. The list at the end must use the final page titles. The page "Write a sync configuration" currently sits at `docs/docs/mapping/write-a-configuration.mdx` and still has the V2 title "Create a sync project" (line 2). Another outline group owns it.

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | A sync configuration says which source records become which Infrahub nodes, attributes and relationships, and how a source record is matched to an existing node. | plan line 1272; `docs/docs/reference/schema-mapping.mdx` lines 9-34 |
| Why teams write a mapping | Two systems describe the same thing differently (a "device" and a "switch", other field names, other relationships). Each team has its own Infrahub schema, so no ready-made mapping fits. In V2, teams regenerated Python files and repackaged them after each schema change. | plan line 1270 (capabilities page, NetBox discovery brief, discovery call, messaging brief; Notion) |
| What a sync configuration holds | Source system and settings, destination and settings, mapping, names of stored credentials, optional write order. YAML or JSON. Registered with Infrahub Sync; later syncs use the registered copy. The Configurations page of the web interface lists them. | `docs/docs/mapping/configuration-package.mdx` lines 13-38, 106-132; `frontend/src/features/configurations/ConfigurationsPage.tsx` |
| Versions | Each registration is a new version and a version never changes. Syncs and schedules name a version. | configuration-package.mdx line 132; `docs/docs/automated-syncs/orchestration.mdx` lines 291-293 |
| No code generation | A reader who used V2 expects regeneration. It is not needed in 3.0. When the mapping no longer fits the schema, planning reports findings. | plan line 1287; partly unverified here (Question 2) |
| Order of the work | Prepare the schema, write the configuration, map the data, register and validate, update. Each step needs the one before it. | plan line 1292 |
| Write order | Infrahub Sync computes the order from references unless `order` is set. | `docs/docs/mapping/write-a-configuration.mdx` lines 142-157; plan line 1297 |
| In this section | One line per page, with the reader question each answers: the five pages plus "Write a sync configuration". Link "Map NetBox and Nautobot data" and the Plan and apply section for checking a mapping by reading the plan. | plan lines 1299-1307 |

Leaves out, on purpose: every key of the file (reference pages), adapter settings (adapter pages), commands and output (task pages), limiting a sync to owned data (INFP-660, moved to 3.x on 8 December 2026, plan line 1310), transforming and enriching records (INFP-654, in progress, plan line 1311).

## Sources

- Plan entry, lines 1264-1312.
- `docs/docs/mapping/configuration-package.mdx`, `docs/docs/reference/schema-mapping.mdx`, `docs/docs/automated-syncs/orchestration.mdx`, `docs/docs/mapping/write-a-configuration.mdx`.
- `infrahub_sync/plan/errors.py` line 474 (`PlanSchemaChangedError`).

## Open questions

1. In which release, and for which adapters, can the destination be a system other than Infrahub, and which pages of this section then change? (plan line 1312; every page in the section is written for Infrahub as the destination, as the code is.)
2. Is it true that each sync reads the Infrahub schema when it starts, and that a mismatch stops the sync with an error? Only the capabilities page and the roadmap say it; no code path was found in this run. A maintainer should name the code.
3. What does "transforming and enriching source records during mapping" (INFP-654) add to the Jinja templates that exist today, and does the overview name it? (plan line 1311, open question 10)

## Gate summaries

The user is not available, so each gate is written here and the work continues.

### Gate 0: kind of work and route

- Kind of work: new feature docs (overview of a section). The page does not exist at the `docs/v3-adapter-pages` head, and the sources are the approved documentation plan and the code, so it is not a smaller update.
- What is available: the plan entry (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), the code in this repository, and the pages the plan names as sources, at their current paths.
- What is missing: Nothing in the repository explains why teams find mapping hard; the plan supplies it from Notion sources. The claim about schema reading at sync start needs an owner.
- Route: Step 1, Step 2, Step 2.7, Step 3. The plan is treated as the agreed structure.
- Pull requests: one pull request for the five Mapping pages (proposal; the user decides).
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/` (Docusaurus), sidebar `docs/sidebars.ts`. Not changed in this run.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Existing pages read: `docs/docs/mapping/configuration-package.mdx` (377 lines, V3 text), `docs/docs/mapping/write-a-configuration.mdx` (191 lines, still the V2 page "Create a sync project", which says a run "can write only to Infrahub" at line 83 and calls `SKIP_UNMATCHED_DST` "Always in effect" at line 178), `docs/docs/reference/schema-mapping.mdx`. No `overview.mdx` exists in the section.
- Inbound links: not searched in this run; the page is new, so no link points at it yet.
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
- Placement: section "Mapping", file `docs/docs/mapping/overview.mdx`, as the plan's sidebar structure says. The navigation map says Sync content lives in the Sync repository (`docs.infrahub.app/sync`), which this repository is.
- Pattern: one page per task, no hub and spokes inside the page.
- Why-layer: the situation paragraph is sourced to the Notion pages listed under Sources; the plan marks no part of it as reasoned.
- Tutorial verdict: not applicable.
- Pull request scope: one pull request for all five Mapping pages.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure, and the brief limits this run to Steps 0 to 3; the page entry was checked against the repository instead); `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one page per task in the Mapping section, no tutorial); the Draft, Build and Ship rows (no page is drafted in this run).

## Draft gates (Step 9 and Step 10)

The user approved the drafting round, so these gates are written here and the work continues.

- Step 9 audit passes run: factual (claims re-checked against `infrahub_sync/cli.py`, `frontend/src/features/configurations/PackageReview.tsx` and the existing pages), placement (file path matches this outline), customer data (no customer or personal name in the page), voice failure modes and naturalness (read through; subject and verb walks in `dev/specs/docs/mapping-overview.checks.md`), terminology, corrections ledger (no user corrections in this session: none to apply), overview page content (overview page only), thin input (the why-layer comes from Notion; open items are TODO comments).
- Step 10: the pull request description for the group is `dev/specs/docs/mapping.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `_checklist.md`.

## Round 2 (full pass against the skill; the user is not available, so each gate is written here)

Kind of work: a smaller update to an existing page that the earlier round drafted. Route: Step 1, 2, 2.5 (the approved plan is the agreed structure), 2.7, 3. One pull request for the Mapping pages (the coordinator merges).

### Gate 2 and 2.5: existing content and plan check

- Page read in full (46 lines before, 52 now). Not tutorial-shaped. Inbound link: `docs/docs/readme.mdx:37` (anchor-free); the sidebar `docs/sidebars.ts:55` uses the page as the category link. No heading anchor of the page is linked from anywhere, so none is renamed.
- Weak parts found: (1) a TODO claimed the destination is Infrahub "in the current build"; the code admits adapters that declare the role `destination` (`infrahub_sync/runtime_schema/worker.py` lines 373-382, `docs/docs/integrations/overview.mdx:52`), and Peering Manager can be a destination (#479). (2) A TODO left the "no code generation" claim open; the code settles it. (3) The adjacent choice "Map NetBox and Nautobot data" from the plan was not linked. (4) No `description`. (5) The versions paragraph said "a sync names the version"; `plan` and `sync` take `--version` (`cli.py:2293`).
- Plan check (2.5): placement matches the navigation map (Sync content lives in this repository); the overview is the category link in the sidebar (`sidebars.ts:55`), so the hub has a clickable link; the list of pages matches the sidebar items (`sidebars.ts:56-61`).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: facts checked against the code

- Schema is read once per run, and no generated Python is on the path: `infrahub_sync/runtime_schema/worker.py` docstring, lines 1-6; models are built in memory, `runtime_schema/models.py` lines 1-12. No `generate` command exists in `infrahub_sync/cli.py` (commands at lines 201-204, 855-3672). V2 had a generation step: `docs/docs/deploy/maintain/v2-to-v3.mdx` lines 20 and 67.
- A mapped kind that the destination schema lacks stops the plan before any source is read: `worker.py` lines 235-240 (`MissingMappedKindError`), agrees with `docs/docs/introduction/how-it-works.mdx:56`. Other mismatches are findings of validation against a branch: `docs/docs/mapping/register-and-validate.mdx` lines 17-22.
- A schema change after the plan: apply refuses with `PlanSchemaChangedError` before any write (`infrahub_sync/service/flow.py` lines 507-527). The page leaves this to the update page, and does not repeat the earlier plan claim that a mismatch always stops the sync before it writes (the per-field check at apply leaves earlier writes applied: `docs/docs/plan-and-apply/create-review-apply.mdx:408-412`).
- YAML or JSON: `register-and-validate.mdx:168`. Versions never change: `register-and-validate.mdx:138`; schedules name a version: `docs/docs/automated-syncs/schedule.mdx:8,16`. Web interface page name **Configurations**: `frontend/src/features/configurations/ConfigurationsPage.tsx:533`.
- Comparable products (Airbyte, Meltano) were not opened: the page is a section overview whose model is `schema/overview.mdx`, and the plan fixes its content. Not known: what those products add to an overview of a mapping.
- Lifecycle of a sync configuration (domain-lifecycles): register, add a version, list, show, versions, validate, check, convert (`cli.py` 855-1305); no edit or delete. The page covers registration, versions, validation and update.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline (changes from round 1)

- Scope: the change asked for (resolve both TODOs from the code, link the adjacent guide, add the description) plus the version sentence. Nothing else is weak enough to justify a fuller rework.
- Placement: unchanged. Pattern: one overview page, no hub and spokes inside it.
- Why-layer: the situation paragraph is sourced from the plan (Notion capabilities page, discovery brief); the sentence on version 2 is sourced from `v2-to-v3.mdx` lines 20 and 67.
- Left as TODO: the release in which an adapter other than Infrahub can be the destination (existing TODO, narrowed). Transforming and enriching records (INFP-654, in progress) and limiting a sync to owned data (INFP-660, moved to 3.x) stay off the page until built.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `03-patterns/decision-rules.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `single-page-merge.md`, `tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the Plan row lists them only for new feature docs and reorganizations; this is a smaller update and the plan fixes the pattern).

### Gate 9 and 10

- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change on this page), `_checklist.md`.
- Step 9 passes run: factual (every claim re-checked against the files cited above), placement, customer data (none), voice failure modes and naturalness (read through), terminology (vocabulary file), corrections ledger (no corrections this session), overview page content (all five parts present: capability lead, situation, concepts, paths, onward links), thin input (the situation comes from the plan's Notion sources; one release fact is a TODO).
- The pull request description for the group stays in `dev/specs/docs/mapping.pr.md`.
