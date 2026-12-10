# Outline: Example mappings for the Generic REST API adapter

Page: `docs/docs/integrations/rest-api-examples.mdx`. It replaces `peeringdb.mdx`, `librenms.mdx`, `observium.mdx` and `device42.mdx` in the same folder. Plan entry: line 1151 of the approved plan ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch base: `docs/v3-adapter-pages` at 24b945dac.

## Decision

- Kind of work: reorganizing existing docs (four pages merge into one) plus new content (the data each example maps).
- Proposed type and length: reference with examples, 40 to 70 lines (plan line 1195): one table, one list of the data each example maps, one example source block.
- Placement: Integrations section, after the Generic REST API adapter page. Quadrant: reference. Pattern: single-page merge (the four pages are the same page with four settings changed).
- Pull request scope: one pull request with the other three pages of the group. The four old pages are removed, with redirects. Redirects: the sidebar and redirect mechanism of this repository were not read for this outline; Step 7 is decided at drafting.
- What the research changed:
  - The old pages are now much shorter than the plan assumed. `librenms.mdx` (60 lines) already has the source block, the credential commands and a link to the adapter page; its vendor description (lines 11-15) is the part to drop ([librenms.mdx](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/librenms.mdx#L11)).
  - The Generic REST API page now holds a full PeeringDB package example and links `examples/genericrestapi_to_infrahub/` ([genericrestapi.mdx:86-135](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/genericrestapi.mdx#L86)). PeeringDB is therefore not an example this page needs to show in full: the table gives its settings and links to the adapter page for the package.
  - Of the four systems, only PeeringDB has a registrable 3.0 package. LibreNMS, Observium and Device42 are still V2 `config.yml` files with inline tokens or passwords (`examples/librenms_to_infrahub/config.yml:10` `token`, `observium_to_infrahub/config.yml:7-8` `username` and `password`, `device42_to_infrahub/config.yml:8-10`, with a guest password written in the file). Registration refuses them. The page says so and links "Move from V2 to V3" for the conversion, as the plan says.

## Reader and situation

- Reader: a person who needs data from PeeringDB, LibreNMS, Observium or Device42, or a similar system, and who chose the Generic REST API adapter (plan line 1155). Reader question: how do I read these four systems with the Generic REST API adapter?
- Situation (reasoned, marked in the plan as a recommendation, plan line 1157): a team needs data from one of the four systems, no adapter reads them, and the team starts from an existing mapping instead of an empty file. The [messaging brief](https://app.notion.com/p/821228b830258399b50281ed77efc036) tells teams that connect a system without an adapter to start from the example mappings. No source describes the situation further. A reviewer confirms or replaces it.
- Opening: "PeeringDB, LibreNMS, Observium and Device42 have no adapter of their own. Each has an example mapping for the Generic REST API adapter. The four differ in a few settings of the source block and in the data they map."

## Sections

1. Opening, as above. One sentence that these are example mappings, not adapters (plan line 1159).
2. The settings that differ. One table, one row for each system, columns: system, `api_endpoint`, `auth_method`, fields of the stored credential, `response_key_pattern`, `url` example. Cells (sources: example `config.yml` files, and the credential fields from genericrestapi.mdx:68-75):
   - PeeringDB: `api`, `api-key` or `none`, `token`, `data` (peeringdb_to_infrahub/config.yml:6-13).
   - LibreNMS: `api/v0`, `x-auth-token`, `token`, not set (librenms_to_infrahub/config.yml:8-9).
   - Observium: `api/v0`, `basic`, `username` and `password`, not set (observium_to_infrahub/config.yml:9-10).
   - Device42: `/api/1.0`, `basic`, `username` and `password`, `objects` (device42_to_infrahub/config.yml:8-12). The plan lists the credential fields of each method; the page adds them.
   - The default of `api_endpoint` is `/api/v0` (genericrestapi.mdx:142), so LibreNMS and Observium state the default. Not noted on the old pages.
3. The data each example maps. One short list for each system: the source resource and the Infrahub kind (plan lines 1180-1183). From the example files: PeeringDB `net` to `InfraAutonomousSystem`; LibreNMS `devicegroups` to `CoreStandardGroup`, `resources/locations` to `LocationSite`, `devices` to `IpamIPAddress` and `InfraDevice`; Observium `groups` to `CoreStandardGroup`, `devices` to `IpamIPAddress` and `InfraDevice`; Device42 `tags` to `BuiltinTag`, `customers` to `OrganizationTenant`, `buildings` to `LocationSite`. Verified by search of the `mapping:` lines in the four files, not by a run. The page names the schema each example expects, which is not stated anywhere: not known (question 3).
4. One limit that applies to all four: the adapter reads only the first page of a response that is split into pages (genericrestapi.mdx:230-231). Whether any of the four systems pages its responses is not known; PeeringDB returns tens of thousands of networks in one response and the example filters them after reading (genericrestapi.mdx:131-135).
5. Start from an example. Where each example is: link to its directory under `examples/`. PeeringDB: package, registrable. Other three: `config.yml`, not registrable; convert with "Move from V2 to V3" and replace inline values with `credential: <name>` (plan line 1187; configuration-package.mdx:348 "Convert a config.yml file").
6. Related: the Generic REST API adapter page; "Sync from a system with a REST API and no adapter"; "Manage stored credentials".

## Left out of this page, and where it goes

- The vendor product descriptions on the four old pages (for example LibreNMS lines 11-15). Dropped.
- Each setting in detail, limits, troubleshooting: the Generic REST API adapter page.
- Converting a V2 `config.yml`: "Move from V2 to V3". Loading the schema: "Prepare the Infrahub schema".

## Sources

- Plan entry, plan lines 1151-1198.
- `docs/docs/integrations/peeringdb.mdx`, `librenms.mdx`, `observium.mdx`, `device42.mdx`, `genericrestapi.mdx`.
- `examples/{peeringdb,librenms,observium,device42}_to_infrahub/config.yml`, `examples/genericrestapi_to_infrahub/package.yml`.

## Open questions

1. Are the LibreNMS, Observium and Device42 examples converted to 3.0 packages before the release? Not known (plan line 1197). If yes, the page links packages; if no, it links `config.yml` files with the conversion note.
2. Does the new `examples/genericrestapi_to_infrahub/` replace the four example directories, and do the four directories stay in the tree? The decision was that examples and packages will be redone and renamed.
3. Which Infrahub schema does each example expect? No source names it. The PeeringDB package has its own `schema.yml` in `examples/genericrestapi_to_infrahub/`; the other three do not.
4. Do LibreNMS, Observium and Device42 return paged responses that the adapter cannot read in full? Not known.
5. Redirects for the four removed pages: the pages' old addresses need a redirect to this page; the mechanism of this repository was not checked.

## Gate summaries

### Triage (Step 0)

- Kind of work: reorganizing existing docs, with new content (data each example maps). Missing input named: whether the three V2 examples are converted (question 1).
- Route: steps 1, 2, 3.
- Pull requests: one for the whole group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Audit (Step 2)

- Pages read: `librenms.mdx` in full; `peeringdb.mdx` by the first 62 lines through a search that cut the output (not read in full); `observium.mdx` and `device42.mdx` not opened, only their example `config.yml` settings were extracted; `genericrestapi.mdx` in full.
- Finding: the four pages are the same page with four settings changed, as the plan says. Inbound links to the four pages were not searched for; Step 8 does that at drafting.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs (Step 2.7)

- Not run against external documentation, because of the token budget for this task. Said here so it is not taken as done. The plan's model page is `schema/marketplace/index.mdx` in the Infrahub documentation (a list of ready-made starting points); not read.
- Code accuracy pass: settings and mapping lines extracted from the example files; adapter behavior taken from the rewritten adapter page.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read, with reason: `02-workflow/step-2.5-spec-review.md` (plan entry treated as the agreed structure). The Device42 example holds a demo host and guest password in its `config.yml`; neither is copied into the outline or the page (no-customer-pii).

### Outline (Step 3)

- Scope: one merged page; four pages removed.
- Placement: Integrations, after the adapter page, per the plan.
- Pattern: single-page merge.
- Why-layer: reasoned, marked as a recommendation for the reviewer.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`. Not read, with reason: `03-patterns/overview-page-content.md` (the page is a reference, not an introducing page).

## Corrections ledger

None.

## Draft gate summaries (Steps 9 and 10)

### Pre-PR audit (Step 9)

- Page written: `docs/docs/integrations/rest-api-examples.mdx` (74 lines, 4 TODO comments). Length is 74 lines against 40 to 70 proposed.
- Factual pass: each product claim was re-checked against the rewritten adapter pages, the example packages and `examples/*/config.yml` files, and the adapter source in `opsmill/infrahub-sync-adapters` (`adapter.py` lines 107 and 136-146 for the one-request-per-mapping and response-key rules). Facts with no source are TODO comments, not prose.
- Placement pass: the file is at the path the outline proposed. The sidebar entry is not added; it is listed in `dev/specs/docs/guides-b.pr.md`.
- Customer-data pass: no customer names, people or real hostnames in the page; examples use `example.com` and the shipped example packages.
- Voice failure-mode pass, terminology pass and corrections-ledger sweep: run; `integrations-rest-api-examples.checks.md` holds the two walks with their counts. Vale reported 0 errors and rumdl reported no issues.
- Thin-input tell: where the situation is reasoned and not sourced, a TODO comment marks it for the product owner.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and the redirects are changed once at merge, per the drafting brief).

### PR description (Step 10)

Written once for the group at `dev/specs/docs/guides-b.pr.md`.

## Round 2 (revision against the code at the head of `docs/v3-sidebar-sections`)

Gates run without the user; each summary is the gate record.

### Triage and audit (Steps 0 and 2)

- Kind of work: smaller update to an existing page. Page read in full (84 lines). Inbound links: `integrations/overview.mdx:46`, `guides/rest-api-without-adapter.mdx:133`, redirects in `docusaurus.config.ts`, sidebar entry in `sidebars.ts:48`; no heading anchor of this page is linked.
- Findings: front matter had no `description`; the page linked "Manage stored credentials" (the page is titled "Store source credentials"); `url` was described as "the address of your own system", wrong for PeeringDB; the example filters and the nodes that the Observium example expects (`InfraPlatform`, `OrganizationManufacturer`) were not stated; "validation refuses" differed from the adapter page ("registration refuses", `credential-not-used`).
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs and code (Step 2.7)

- Code accuracy pass: see `integrations-rest-api-examples.checks.md`, "Facts checked against code". Adapter 1.1.0 changes (list of peer ids) do not affect this page. Domain lifecycle: the adapter is read-only, so no write operations apply; stated on the page.
- External comparables not read (token budget; the plan's model page is the Infrahub marketplace page). Said here, not claimed.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read: `02-workflow/step-2.5-spec-review.md` (the plan entry is the agreed structure).

### Outline (Step 3)

- Scope: keep the structure; fix the findings above; add the filters and prerequisite nodes to "The data each example maps". Left out: vendor descriptions kept as they are (sourced from the four old pages).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`. Not read: `03-patterns/overview-page-content.md` and `03-patterns/comparison-page.md` (a reference page, not an introducing or comparison page).

### Pre-PR audit (Steps 9 and 10)

- Factual, placement, customer-data, voice, terminology, corrections-ledger passes run; checks file has both walks (27 subjects, 9 verbs). rumdl, Vale (0 errors, 0 warnings) and the docs build passed. No PR body here: the coordinator merges.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change).
