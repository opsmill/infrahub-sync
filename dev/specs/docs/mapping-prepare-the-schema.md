# Outline: Prepare the Infrahub schema

Page: `docs/docs/mapping/prepare-the-schema.mdx`. Type: how-to. Proposed length: 50 to 80 lines (plan line 1357). Plan entry: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93, line 1314 of the plan text. Status in plan: merge.
Model page: `ipam/build-your-ipam-schema.mdx` in the Infrahub documentation.

## Decision

Build the page as the plan describes, with one `infrahubctl` loading method and links to schema files and concepts. Changes found by research:

1. The schema instructions are spread over several pages: `docs/docs/deploy/install/compose-deployment.mdx` lines 1069 and 1089 ("this deployment's CLI does not load it"), `docs/docs/integrations/overview.mdx` line 108 (`.schema-tools/bin/infrahubctl schema load schema.yml --branch main`), `msgraph.mdx` line 110 and `webex.mdx` line 87 (`infrahubctl schema load examples/.../schema.yml`, no branch flag), and `netbox.mdx` lines 98-99 (Marketplace collection). Which method stays is not decided (Question 1).
2. The plan lists schema sections of IP Fabric, Nautobot, Peering Manager and Slurp'it pages that "move to this page". The 11 rewritten adapter pages already exist under `docs/docs/integrations/`; whether they still hold schema sections was not re-checked line by line, so the move list is re-checked at drafting.
3. Examples and configuration packages will be redone and renamed (user decision), so the page links to an example schema through each adapter page and not through a file path in `examples/`.

## Sections

| Section | What the page states | Source |
|---|---|---|
| Opening | Infrahub Sync writes only to kinds, attributes and relationships that already exist in the Infrahub schema. Registering a sync configuration does not load a schema. | plan line 1322; `compose-deployment.mdx` line 1089 |
| Why it comes first | NetBox and Nautobot ship a predefined schema; Infrahub needs the team's own, which is the first obstacle before any data is synced. | plan line 1320 (NetBox discovery brief, discovery call; Notion) |
| When it matters | Before validating a configuration against a branch. That validation reports each mapped kind, attribute or relationship that the branch schema does not hold. | `docs/docs/plan-and-apply/running-a-sync.mdx` lines 134-135; `docs/docs/mapping/configuration-package.mdx` lines 197-200 |
| Find an example schema | NetBox: Marketplace collection `infrahub/traditional-infrastructure-sot` (`docs/docs/integrations/netbox.mdx` lines 98-99). Other adapters: the schema link on each adapter page. A team-designed schema: the Infrahub schema documentation. | plan line 1332; adapter pages |
| Load the schema (steps) | 1. Find the schema. 2. Point `infrahubctl` at the instance with its address and an API token. 3. Load it into the branch the sync writes to; the branch exists first. 4. Validate the sync configuration against that branch. The order is a dependency, so numbered steps. | plan line 1346; `compose-deployment.mdx` lines 1069, 1089 |
| What Infrahub Sync does | Nothing: it does not load or change the schema. | `compose-deployment.mdx` line 1089 |
| Check the result | The branch holds every kind, attribute and relationship the mapping names; `configs validate --branch` lists the findings. | plan line 1354 |
| Next | Links to Infrahub `schema/overview.mdx` and `schema/create-and-load.mdx`, and to the mapping page. | plan line 1355 |

Leaves out: schema file contents, designing a schema, "Start from a ready-made Infrahub schema" (planned), a ready-made NetBox and Nautobot schema.

## Sources

- Plan entry lines 1314-1362.
- `docs/docs/deploy/install/compose-deployment.mdx` lines 1069-1089; `docs/docs/integrations/overview.mdx` line 108; `netbox.mdx`, `msgraph.mdx`, `webex.mdx`; `docs/docs/plan-and-apply/running-a-sync.mdx` lines 134-135.

## Open questions

1. Which of the loading methods does the page keep: a virtual environment with exported variables, a subshell that prompts for the token, or `uv run infrahubctl` with the Marketplace? (plan line 1359)
2. When the destination is another system, in which release and for which adapters does each adapter read that system's schema, and does the reader then prepare anything in that system before the first sync? (plan line 1362)
3. Where will the ready-made schema for NetBox and Nautobot data live, and does this page link to it before release? (plan line 1361)
4. Examples are being renamed: which stable address should the page link for the example schemas of IP Fabric, Nautobot, Peering Manager and Slurp'it? (user decision in the brief; no address known)

## Gate summaries

The user is not available, so each gate is written here and the work continues.

### Gate 0: kind of work and route

- Kind of work: new feature docs (how-to). The page does not exist at the `docs/v3-adapter-pages` head, and the sources are the approved documentation plan and the code, so it is not a smaller update.
- What is available: the plan entry (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), the code in this repository, and the pages the plan names as sources, at their current paths.
- What is missing: Why a team finds the schema hard comes from the Notion briefs, not from the repository. Which loading method is correct for the release is not decided.
- Route: Step 1, Step 2, Step 2.7, Step 3. The plan is treated as the agreed structure.
- Pull requests: one pull request for the five Mapping pages (proposal; the user decides).
- Repository: `opsmill/infrahub-sync`; docs in `docs/docs/` (Docusaurus), sidebar `docs/sidebars.ts`. Not changed in this run.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content

- Existing pages read (the schema passages only): `docs/docs/deploy/install/compose-deployment.mdx` around lines 1060-1090, `docs/docs/integrations/overview.mdx`, the NetBox, Microsoft Graph and Webex adapter pages, and the headings of `docs/docs/plan-and-apply/running-a-sync.mdx`.
- Inconsistency: three ways to load a schema (Decision 1).
- Not tutorial-shaped.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 2.7: comparable docs and gap list

- Benchmark: Infrahub's own model page named in the plan. Comparable products for the feature class "data sync" (Airbyte, Meltano) and NetBox's populating-data page were not opened in this run, because of the token budget. The structure below therefore rests on the plan's model page and not on a comparison. Not known: what those products add.
- Lifecycle of a sync configuration (domain-lifecycles): `infrahub_sync/cli.py` has `configs register` (line 830), `version` (863), `list` (900), `show` (919), `versions` (934), `validate` (954), `check` (1125) and `convert` (1173). There is no delete or edit command. A registered version never changes, so the update page and the register page both describe adding a version.
- Sourceable gaps: all content in the table above, each with a source.
- Questions only the owner can answer: Questions 1 to 4 above.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline

- Scope: the page as the plan defines it. No larger or smaller option, because the page does not exist yet.
- Placement: section "Mapping", file `docs/docs/mapping/prepare-the-schema.mdx`, as the plan's sidebar structure says. The navigation map says Sync content lives in the Sync repository (`docs.infrahub.app/sync`), which this repository is.
- Pattern: one page per task, no hub and spokes inside the page.
- Why-layer: the situation paragraph is sourced to the Notion pages listed under Sources; the plan marks no part of it as reasoned.
- Tutorial verdict: not applicable.
- Pull request scope: one pull request for all five Mapping pages.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `02-workflow/step-2.5-spec-review.md` (the approved plan is the agreed structure, and the brief limits this run to Steps 0 to 3; the page entry was checked against the repository instead); `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one page per task in the Mapping section, no tutorial); the Draft, Build and Ship rows (no page is drafted in this run).

## Draft gates (Step 9 and Step 10)

The user approved the drafting round, so these gates are written here and the work continues.

- Step 9 audit passes run: factual (claims re-checked against `infrahub_sync/cli.py`, `frontend/src/features/configurations/PackageReview.tsx` and the existing pages), placement (file path matches this outline), customer data (no customer or personal name in the page), voice failure modes and naturalness (read through; subject and verb walks in `dev/specs/docs/mapping-prepare-the-schema.checks.md`), terminology, corrections ledger (no user corrections in this session: none to apply), overview page content (overview page only), thin input (the why-layer comes from Notion; open items are TODO comments).
- Step 10: the pull request description for the group is `dev/specs/docs/mapping.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `_checklist.md`.

## Revision round (page brief: align the example with first-sync)

Gate summaries written for the unattended run. The user is not available.

### Gate 0: kind of work and route

- Kind of work: smaller update to an existing page (the page exists at `origin/docs/v3-sidebar-sections`). The framing exists on the page. The whole page is read and checked against the code.
- Route: Step 1, 2, 2.5 (the approved plan is the agreed structure), 2.7, 3. One pull request; the coordinator merges.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/` (Docusaurus). Redirects and sidebar: not changed (Steps 5 and 7 skipped: the path does not change).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: existing content (the whole page)

Findings, by section:

1. Opening (lines 5-9): states the limit twice, then the NetBox sentence; opens on mechanism. Rewritten to open on what the branch needs before a sync.
2. "Find the schema to load": lists five adapters; Microsoft Graph, Webex, Prometheus and Generic REST API also have an example schema, linked from their pages. ACI has `examples/aci_to_infrahub/schema.yml` but its page does not link it (change needed elsewhere).
3. "Load the schema into the branch": step 2 says to use `destination.settings.url` for `INFRAHUB_ADDRESS`. The worker reaches Infrahub at that address; the shell that runs `infrahubctl` can need another one (`first-sync.mdx` step 5, `netbox-demo-to-infrahub.mdx` line 185). Corrected.
4. "Prepare the destination schema for a Compose deployment" (lines 38-114): a `TestingSite`/`TestingDevice` schema that no adapter page and no first-sync step loads, then a second copy of the load procedure, which repeats section 3 with a different token method. `first-sync.mdx` now maps `BuiltinTag` and `LocationSite` from the Marketplace collection. Replaced by one method and a short Compose section (the anchor is kept: `install.mdx` links it).
5. "Check the result": correct; the command now names `CONFIG` as the CLI does.
6. Missing: the case of a destination that has no branches (Peering Manager can be a destination, #479); a caution to load into an instance that holds no incompatible schema (`examples/netbox_to_infrahub/README.md`); what to do when the schema changes later (`update.mdx`).
- Inbound links: `first-sync.mdx` (`#load-the-schema-into-the-branch`), `install.mdx` (`#prepare-the-destination-schema-for-a-compose-deployment`), adapter pages, `mapping/overview.mdx`, `write-a-configuration.mdx`, `integrations/overview.mdx`, `integrations/infrahub.mdx`.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-2.5-spec-review.md`

### Gate 2.7: comparable docs and lifecycle

- Benchmark: Infrahub `ipam/build-your-ipam-schema.mdx` (the plan's model page) was not opened in this environment; NetBox's populating-data page and Airbyte/Meltano were not opened either. Not known: what they add. The structure rests on the plan and the code.
- Lifecycle: load the schema, validate against the branch (`configs validate --branch`, `cli.py` 979), change the schema later (`update.mdx` 66-72), destination without branches (`--destination`). There is no command in this repository that loads, edits or removes a schema.
- Sourceable gaps: all content below; each line has a source in the section table.
- Questions for the owner: see `dev/specs/docs/mapping-prepare-the-schema.questions.md`.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`

### Gate 3: outline of the revision

| Section | After | Source |
|---|---|---|
| Opening | What the receiving branch needs before a sync; Infrahub Sync loads no schema; why the schema comes first | plan 1320-1322; `register-and-validate.mdx` 22 |
| Other destinations | A destination without branches is checked with `--destination`; no Infrahub schema to load there | `peering-manager.mdx` 31; `cli.py` 979-1000 |
| Find the schema to load | NetBox collection; each adapter page names its example; own schema: Infrahub docs | adapter pages; plan 1332 |
| Load the schema into the branch | One method: venv, prompt for token in a subshell, five steps; Marketplace download for NetBox | `netbox-demo-to-infrahub.mdx` 68-88; old page |
| Compose deployment | `infrahubctl` runs on the Docker host, outside the containers; the address is the one the host reaches | old page 76-87; `first-sync.mdx` |
| Check the result | `configs validate CONFIG VERSION --branch BRANCH_NAME` | `cli.py` 979 |
| After a schema change | link to `update.mdx` | `update.mdx` 66-72 |

- Scope: the whole page is revised (the user's brief names the example; the audit found the other problems above). Left out: schema file contents, designing a schema.
- Pull request: the coordinator merges.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`
- Not read, with the reason: `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/single-page-merge.md`, `03-patterns/tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (the plan fixes the pattern: one task page, no tutorial); `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change).
