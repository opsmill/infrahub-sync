# Outline: Map fields, identifiers and relationships

Page: `docs/docs/mapping/map-data.mdx`. Type: how-to. Proposed length: 120 to 180 lines (plan line 1462). Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93, line 1415 of the plan text. Status in plan: merge.
Model page: `object-templates/import-from-netbox.mdx` in the Infrahub documentation, on the `stable` branch.

## Decision

Merge the mapping keys of `docs/docs/reference/schema-mapping.mdx` (lines 36-247) and the mapping paragraphs of the V2 page `docs/docs/mapping/write-a-configuration.mdx` into one task page. The NetBox and Nautobot examples (schema-mapping.mdx lines 284-461) go to "Map NetBox and Nautobot data". Research changed:

1. "Infrahub `Email`, `URL` and `Color` attributes take string values" (plan line 1428) was taken from the plan text and not re-read in `schema-mapping.mdx` lines 36-107; it is checked at drafting.
2. Static values: the NetBox, Nautobot and Prometheus adapters keep `false`, `0`, `""` and `[]`, and the ACI, Generic REST API, IP Fabric and Slurp'it adapters and the custom adapter example drop them (`docs/docs/reference/schema-mapping.mdx` line 97, "currently"). The page states the limit and the adapters; whether it is fixed before 3.0 is not known (Question 2).
3. Two current pages disagree on removing an optional single relationship: `docs/docs/deploy/install/platforms-and-limits.mdx` line 49 says a sync cannot remove it; `docs/docs/deploy/install/compose-deployment.mdx` lines 1260-1261 say the plan records "becomes empty" and apply removes the peer. The page cannot state either until a maintainer answers (Question 1).
4. Plan approval is removed (PR #471, ADR 0071), so the section about checking a mapping describes creating and reading a plan only.

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | The mapping says which source records become which nodes. The reader needs both the source data and the Infrahub schema at hand. | plan lines 1421-1422 |
| Why each team writes its own | Each team's schema is its own, so no ready-made mapping works. Source data does not always fit: NetBox custom fields hold business logic, and NetBox allows regions nested to any depth while Infrahub needs a fixed schema. | plan line 1421 (NetBox discovery brief, discovery call; Notion) |
| Match a record to a node | Identifiers, one field or several (`schema-mapping.mdx` lines 131-153). Each kind that is written needs a destination key (human-friendly ID or one uniqueness constraint) with every field mapped and writable (lines 155-185). Checked before the source is read. | `docs/docs/reference/schema-mapping.mdx` lines 131-185 |
| Map fields | Direct, renamed, nested, static (lines 36-97). References to other mapped kinds need both the field mapping and the reference (lines 99-110). Generic references work for one peer, or several peers of one concrete kind (lines 111-130). | same |
| Filter and change values | A record must match every filter; 14 operations (lines 186-227). Jinja templates run in a sandbox, and syntax is checked at registration (lines 228-247). | same; the 14 and the sandbox come from the plan and are re-counted at drafting |
| Check a mapping | Register a version, create a plan, read it kind by kind with `runs plan --detail --kind` (`infrahub_sync/cli.py` lines 2734 and 2739), then change the mapping as a new version until the plan matches. Deletions in the plan are never applied. | `schema-mapping.mdx` lines 248-283; `infrahub_sync/__init__.py` lines 257-280 |
| Limits | Static values per adapter; generic references; empty relationship values (blocked by Question 1). | `schema-mapping.mdx` lines 97, 111-130 |
| Next | "Map NetBox and Nautobot data", adapter pages for field names, "Create, review and apply a plan", "Register and validate a sync configuration". | plan line 1457 |

Leaves out: a complete sync configuration, plan output, every mapping key (schema mapping reference), limiting a sync to owned data (planned).

## Sources

- Plan entry lines 1415-1467.
- `docs/docs/reference/schema-mapping.mdx`, `docs/docs/mapping/write-a-configuration.mdx`, `docs/docs/deploy/install/platforms-and-limits.mdx` line 49, `docs/docs/deploy/install/compose-deployment.mdx` lines 1260-1261, `infrahub_sync/cli.py`.

## Open questions

1. What happens to an optional single relationship when the source value is empty: does a sync remove the peer? `platforms-and-limits.mdx` line 49 and `compose-deployment.mdx` lines 1260-1261 disagree (plan open question 8).
2. Will the ACI, Generic REST API, IP Fabric and Slurp'it adapters keep fixed values of `false`, `0`, `""` and `[]` before 3.0? (`docs/docs/reference/schema-mapping.mdx` line 97)
3. What does transforming and enriching source records (INFP-654) add to the Jinja templates that exist today? (plan line 1466, open question 10)
4. When the destination is another system, in which release and for which adapters, and what does the page say then about matching records and references? (plan line 1467)

## Gate summaries

The user is not available, so each gate is written here and the work continues.

### Gate 0: kind of work and route

- Kind of work: new feature docs (how-to). The page does not exist at the `docs/v3-adapter-pages` head, and the sources are the approved documentation plan and the code, so it is not a smaller update.
- What is available: the plan entry (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), the code in this repository, and the pages the plan names as sources, at their current paths.
- What is missing: The reason behind each choice in a mapping (why this identifier) is not in the repository beyond the reference; the plan supplies the NetBox cases. Relationship removal needs a maintainer.
- Route: Step 1, Step 2, Step 2.7, Step 3. The plan is treated as the agreed structure.
- Pull requests: one pull request for the five Mapping pages (proposal; the user decides).
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/` (Docusaurus), sidebar `docs/sidebars.ts`. Not changed in this run.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Existing pages read: `docs/docs/reference/schema-mapping.mdx` (headings, and lines 97 and 131-185), `docs/docs/mapping/write-a-configuration.mdx` (headings and the destination and flag passages), and the two pages that disagree on relationships.
- Inconsistencies: relationship removal (Decision 3); `write-a-configuration.mdx` still calls the file a "sync project".
- Not tutorial-shaped; `schema-mapping.mdx` already holds the reference content that becomes this page.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: comparable docs and gap list

- Benchmark: Infrahub's own model page named in the plan. Comparable products for the feature class "data sync" (Airbyte, Meltano) and NetBox's populating-data page were not opened in this run, because of the token budget. The structure below therefore rests on the plan's model page and not on a comparison. Not known: what those products add.
- Lifecycle of a sync configuration (domain-lifecycles): `infrahub_sync/cli.py` has `configs register` (line 830), `version` (863), `list` (900), `show` (919), `versions` (934), `validate` (954), `check` (1125) and `convert` (1173). There is no delete or edit command. A registered version never changes, so the update page and the register page both describe adding a version.
- Sourceable gaps: all content in the table above, each with a source.
- Questions only the owner can answer: Questions 1 to 4 above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline

- Scope: the page as the plan defines it. No larger or smaller option, because the page does not exist yet.
- Placement: section "Mapping", file `docs/docs/mapping/map-data.mdx`, as the plan's sidebar structure says. The navigation map says Sync content lives in the Sync repository (`docs.infrahub.app/sync`), which this repository is.
- Pattern: one page per task, no hub and spokes inside the page.
- Why-layer: the situation paragraph is sourced to the Notion pages listed under Sources; the plan marks no part of it as reasoned.
- Tutorial verdict: not applicable.
- Pull request scope: one pull request for all five Mapping pages.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure, and the brief limits this run to Steps 0 to 3; the page entry was checked against the repository instead); `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one page per task in the Mapping section, no tutorial); the Draft, Build and Ship rows (no page is drafted in this run).

## Draft gates (Step 9 and Step 10)

The user approved the drafting round, so these gates are written here and the work continues.

- Step 9 audit passes run: factual (claims re-checked against `infrahub_sync/cli.py`, `frontend/src/features/configurations/PackageReview.tsx` and the existing pages), placement (file path matches this outline), customer data (no customer or personal name in the page), voice failure modes and naturalness (read through; subject and verb walks in `dev/specs/docs/mapping-map-data.checks.md`), terminology, corrections ledger (no user corrections in this session: none to apply), overview page content (overview page only), thin input (the why-layer comes from Notion; open items are TODO comments).
- Step 10: the pull request description for the group is `dev/specs/docs/mapping.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `_checklist.md`.

## Revision round (code re-check)

Kind of work: smaller update with a full re-read (page exists; outline and checks from earlier rounds updated). Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, build `pnpm run build`.

### Gate: existing content and research

- Open question 1 resolved from code: a sync removes the peer of an optional relationship when the source value is empty. `infrahub_sync/plan/derive.py:618-682` (conditions), `plan/models.py:96-127` (empty `peers` under cardinality one), `adapters/infrahub.py:1911-1936,1972-1978` (write as null), `cli.py:1801` (`becomes empty` and `-> no peers`), `plan/problems.py:497-535` (required relationship: `required_relationship_empty_in_source`). `deploy/install/platforms-and-limits.mdx` line 49 is wrong; `plan-and-apply/create-review-apply.mdx` lines 595-602 is right.
- Email, URL and Color TODO resolved: `runtime_schema/models.py:36-54` types them as `str`; a type failure is a `wrong_value_type` problem (`__init__.py:977-996`, `plan/problems.py:81`).
- `identifiers` is optional in code (`generator/__init__.py:58-76`: falls back to unique mapped attributes); the reference table says Required.
- Static values: adapters repo `origin/main` `adapters/*/adapter.py`: ACI, Generic REST API, IP Fabric and Slurp'it test `if field.static:`; NetBox, Nautobot, Prometheus, Microsoft Graph and Webex test `is not None`; Django REST API and Peering Manager inherit the Generic REST API method. The custom adapter example keeps falsy values (`examples/custom_adapter/custom_adapter_src/custom_adapter.py:158`), so the reference page is stale there.
- Destination key: `plan/keying.py:200-249`, `configuration/schema_validation.py:253-289`, `runtime_schema/worker.py:445-465`; Peering Manager builds the key from the mapping `identifiers` (adapters repo `djangorestapi/openapi.py:315-331`).
- Comparable docs: not opened in this round either (Airbyte, Meltano); the structure rests on the plan model page. Not known: what they add.
- Rules read: all rows of the required-reads table that apply, except `02-workflow/step-2.5-spec-review.md` (the approved plan is the structure), `03-patterns/*` and `01-principles/tutorial-shape-test.md` (not an overview, comparison or tutorial page; pattern fixed by the plan), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change).

### Gate: outline

Scope: the page as the plan defines it, plus what the code check added: default identifiers, identity change, removing a relationship, peers the source does not return, the left-out problems in the plan review, the validation findings, Peering Manager key, interface tabs for reading a plan. Same sections as the table above; the Limits section no longer holds the relationship question.

### Gate: pre-PR audit

Passes: factual (every claim above re-opened in code), placement (file unchanged), customer data (none), voice failure modes and naturalness (read through; walks in `mapping-map-data.checks.md`), terminology ("sync configuration", `configuration_checksum` not used on this page), corrections ledger (no user corrections), thin input (the situation paragraph is sourced to the plan entry).
