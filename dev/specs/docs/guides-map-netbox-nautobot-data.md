# Outline: Map NetBox and Nautobot data

Page: `docs/docs/guides/map-netbox-nautobot-data.mdx`. Plan entry: line 2462 of the approved plan ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch base: `docs/v3-adapter-pages` at 24b945dac.

## Decision

- Kind of work: new feature docs (a new page, merged from existing material).
- Proposed type and length: how-to with examples, 110 to 150 lines, mostly YAML, no command output. The plan recommends 100 to 150 lines (plan line 2502).
- Placement: Guides section, after "Use NetBox or Nautobot with Infrahub" and "Migrate from NetBox or Nautobot" in `docs/sidebars.ts` (lines 84 and 85 list the two current guides). The plan states the page order follows the order of the guides (plan line 2466).
- Pattern: single page. Diataxis quadrant: how-to.
- Pull request scope: one pull request for all four pages of this group, plus the sidebar entries.
- What the research changed:
  - The plan says "Nautobot 1.x has no IP namespaces, so the mapping derives the namespace from the VRF name". The Nautobot adapter page now says the adapter reads Nautobot 2.x only and refuses 1.x ([nautobot.mdx:18](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/nautobot.mdx#L18)). The product owner confirmed Nautobot 2.x only. The page therefore has two cases, not three: NetBox derives the namespace; Nautobot 2.x carries its own.
  - The plan suspects that singular endpoint names (`dcim.site`) fail. The rewritten NetBox page states that endpoint names are plural with hyphens and that a misspelled endpoint after a valid app passes registration ([netbox.mdx:116-119 and 213](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/netbox.mdx#L116)). The shipped package uses plural names ([netbox_to_infrahub/package.yml:79, 234, 337, 656](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/examples/netbox_to_infrahub/package.yml#L79)). This page uses plural names. `docs/docs/reference/schema-mapping.mdx` lines 292, 309, 331 and 352 still use the singular names and are the source of the error; this page does not copy them.
  - The Nautobot example is now a package that registers: `examples/nautobot_to_infrahub/package.yml` (27 endpoints, [nautobot.mdx:48](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/nautobot.mdx#L48)). The plan's note that the Nautobot examples are refused `config.yml` files (plan line 2506) is out of date for 2.x. The directories `examples/nautobot-v1_to_infrahub` and `nautobot-v2_to_infrahub` are still in the tree.

## Reader and situation

- Reader: a person who adapts the example sync configuration to their own NetBox or Nautobot installation after a first sync with the example (plan line 2466; the plan marks this as a recommendation). Reader question: how do I map my NetBox or Nautobot models, including custom fields, IP addresses and VRFs, to my Infrahub schema?
- Situation (sourced, plan lines 2468-2469, [NetBox discovery brief](https://app.notion.com/p/ff4228b8302582ca9aff816e12b83a6c), "How It Works Now / Problems"): each NetBox installation defines its own custom fields, so each production sync needs a mapping adapted to the installation. The documentation gives one example and no guidance model by model. After the page, the team starts from a worked example for each model.
- Opening (right-altitude: a situation, not "use"): "The example sync configuration maps a demonstration NetBox. Your NetBox has its own custom fields, roles and plugins, so the mapping needs changes. This page shows the change for each model."

## Sections

1. Opening, as above. Result stated: a sync configuration that maps your models, custom fields and IP addressing.
2. Before you start. Four lines.
   - A first sync from the example has run. Link: the NetBox and Nautobot first-sync tutorials (under `get-started/` and `tutorials/`; exact paths to be confirmed in the section skeleton).
   - The Infrahub schema is loaded. For NetBox the example maps to the `infrahub/traditional-infrastructure-sot` schema collection ([netbox.mdx:98](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/netbox.mdx#L98)). The adapter page versions: NetBox 4.6.10 tested ([netbox.mdx:46](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/netbox.mdx#L46)); Nautobot 2.x, measured with 2.4.41 ([nautobot.mdx:18](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/nautobot.mdx#L18)).
   - Models do not map one to one. NetBox sites are `LocationSite` nodes in the example (package.yml:79). Nautobot 2.x has no site model: sites are locations with a location type, and the example maps them to `LocationGeneric` (nautobot_to_infrahub/package.yml:98; nautobot.mdx:119).
3. Map one model at a time. One YAML block per model, with one sentence before each saying what it shows. Each block uses the kinds, endpoints and fields of the shipped packages, not the `Location`, `Device` and `DeviceRole` kinds of schema-mapping.mdx (plan line 2505).
   - Sites (NetBox) and locations (Nautobot 2.x). Source: package.yml:77-90; nautobot package.yml:98.
   - Devices, with references to location, role and platform. Source: netbox package.yml:234.
   - Interfaces, identified by device and name. Source: netbox package.yml:337.
   - IP addresses. See section 5.
   - Limit a model to one tenant with a filter (schema-mapping.mdx:438-451 uses `tenant.slug`). Not verified against the adapter: the filter field path `tenant.slug` is read from the existing reference page. To verify.
4. Add custom fields. A NetBox custom field is under `custom_fields` in each record, so its path is `custom_fields.<name>`; a sync writes only the custom fields the mapping names ([netbox.mdx:155-156](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/netbox.mdx#L155); migrate-from-netbox-nautobot.mdx:271). For Nautobot 2.x: custom fields appear in another part of the API response (schema-mapping.mdx:459). The exact Nautobot path is not stated in any source. Not known; asked below.
5. Choose how IP namespaces are set. Model page: `ipam/use-namespaces.mdx` in the Infrahub documentation (62 lines), which explains namespaces by comparing them with VRFs.
   - Why this section exists: Infrahub identifies a prefix by namespace and prefix, and an address by namespace and address (migrate-from-netbox-nautobot.mdx:111). Two VRFs that hold the same address collide in one namespace.
   - NetBox: no namespace in the source, so the mapping derives one from the VRF name. Example: netbox package.yml:526-540, 608-670. Objects without a VRF go to the built-in `default` namespace.
   - Same-name VRFs: the load fails before a plan exists, because the namespace record is created twice (migrate-from-netbox-nautobot.mdx:117; netbox.mdx:186-189). Key the namespace on the VRF ID instead: the three-entry replacement in schema-mapping.mdx:375-426, with its limits (the `IpamVRF` entry still needs its own unique name; the ID is stable for one NetBox instance only, schema-mapping.mdx:432-436).
   - Nautobot 2.x: map `ipam.namespaces` and carry the namespace into the prefix and address identifiers (nautobot package.yml:308, 333-343, 392-402). Do not derive it from the VRF name there (migrate-from-netbox-nautobot.mdx:115).
   - A VRF named `default` and the ID-keyed variant behave differently (schema-mapping.mdx:430). One sentence.
6. Register and check. Register the version, create a plan, read the plan for left-out records. Links to "Run a sync" sections "Register the package", "Create a plan" and "Review the problems and the left-out records" in `plan-and-apply/running-a-sync.mdx` (lines 90, 157 and 346). No command output.
7. Related: "Map fields, identifiers and relationships" (mapping syntax), "Prepare the Infrahub schema", "Migrate from NetBox or Nautobot", the NetBox and Nautobot adapter pages, "NetBox features and their Infrahub equivalents".

## Left out of this page, and where it goes

- Filters, transforms and identifiers in general: the mapping pages and `reference/schema-mapping.mdx`.
- Adopting a new namespace identity in an Infrahub that already holds imported data: stays in "Migrate from NetBox or Nautobot" (lines 119-129).
- Deleting nodes whose source records were deleted: "Delete nodes whose source records were deleted" (planned).
- A table that maps each NetBox or Nautobot model to an Infrahub node field by field: proposed on the mapping decision page, not confirmed; not in this outline.

## Sources

- Plan entry, plan lines 2462-2509.
- `docs/docs/reference/schema-mapping.mdx` lines 282-461 (to merge from; contains the stale singular endpoint names).
- `docs/docs/guides/migrate-from-netbox-nautobot.mdx` lines 99-129 and 271.
- `docs/docs/integrations/netbox.mdx` and `nautobot.mdx` (rewritten adapter pages).
- `examples/netbox_to_infrahub/package.yml`, `examples/nautobot_to_infrahub/package.yml`.
- The mapping decision page: https://app.notion.com/p/3ea228b8302580e7934adf315991eddf (not re-read for this outline).

## Open questions

1. Which page owns the IP namespace material? The plan sends it to the reference pages from the migration guide and to this page (plan line 2458). Recommendation: this page owns the mapping how-to; the migration guide keeps only the section about data already imported (lines 119-129) and links here. Product owner or maintainer decides.
2. Is the namespace transform expression `{{ "%r" % ("netbox-vrf-%s" % id) }}` correct? It is copied from schema-mapping.mdx:385, 408 and 425. It was not run for this outline. A maintainer tests it before the page ships.
3. What is the field path of a Nautobot 2.x custom field in the API response? Sources say only "another section" (schema-mapping.mdx:459).
4. Can a sync remove a relationship to one peer, such as a device's rack? Not known (plan open question 8).
5. Does the filter `tenant.slug` work as the existing reference page shows? Not tested (schema-mapping.mdx:445).
6. Who corrects the singular endpoint names in `reference/schema-mapping.mdx`? That page is outside this group.

## Gate summaries

### Triage (Step 0)

- Kind of work: new feature docs. Sources are the plan entry, the existing reference page and two guides, and the shipped example packages. Nothing explains in a customer's words why the mapping is hard beyond the plan's situation paragraph and the NetBox discovery brief; no gap needs the user now.
- Route: steps 1, 2, 3. A structural outline exists in the plan; the plan entry was used as the agreed structure.
- Pull requests: one for the whole group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Audit (Step 2)

- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, default branch `main`, work branch based on `docs/v3-adapter-pages`. Step 7 (redirects) not applicable here: this is an outline.
- Pages read in full or by section: schema-mapping.mdx lines 275-471; migrate-from-netbox-nautobot.mdx lines 99-129 and the grep of namespace lines; netbox-nautobot-side-by-side.mdx; netbox.mdx and nautobot.mdx by search of the relevant lines (not read in full).
- Finding: the sources disagree on endpoint names, on Nautobot 1.x and on example status. See "What the research changed".
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs (Step 2.7)

- Not run against external documentation: the token budget for this task is limited. Comparable products named for the feature class are NetBox and Nautobot themselves (data and IPAM class). The Infrahub model page `ipam/use-namespaces.mdx` was not read. Said here so it is not taken as done.
- Code accuracy pass: endpoint names checked against the shipped packages; the adapter code for NetBox and Nautobot is in the `opsmill/infrahub-sync-adapters` repository and was not read for this page.
- Domain lifecycle: the operations around mapping are register, validate, plan, review, apply, change a version. The page covers register and plan, and links to the others. Namespace changes on already imported data are out of scope and linked.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read, with reason: `02-workflow/step-2.5-spec-review.md` (the plan entries were treated as the agreed structure and not reviewed against the rules in a separate step).

### Outline (Step 3)

- Scope: new page only. Items left out are listed above.
- Placement: Guides, per `04-infrahub/docs-navigation-map.md` this section does not exist as such (the map describes the Infrahub repository); placement follows the plan and the sidebar of this repository.
- Pattern: single page.
- Why-layer: sourced (the plan situation and the discovery brief).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`. Not read, with reason: `03-patterns/overview-page-content.md` and the decision-rules pattern files (the page does not introduce a capability and is a single how-to).

## Corrections ledger

None. No user corrections in this session.

## Draft gate summaries (Steps 9 and 10)

### Pre-PR audit (Step 9)

- Page written: `docs/docs/guides/map-netbox-nautobot-data.mdx` (263 lines, 4 TODO comments). Length is 263 lines against 100 to 150 proposed, because the YAML blocks are long. The reviewer decides whether to cut the NetBox ID recipe.
- Factual pass: each product claim was re-checked against the rewritten adapter pages, the example packages and `examples/*/config.yml` files, and the adapter source in `opsmill/infrahub-sync-adapters` (`adapter.py` lines 107 and 136-146 for the one-request-per-mapping and response-key rules). Facts with no source are TODO comments, not prose.
- Placement pass: the file is at the path the outline proposed. The sidebar entry is not added; it is listed in `dev/specs/docs/guides-b.pr.md`.
- Customer-data pass: no customer names, people or real hostnames in the page; examples use `example.com` and the shipped example packages.
- Voice failure-mode pass, terminology pass and corrections-ledger sweep: run; `guides-map-netbox-nautobot-data.checks.md` holds the two walks with their counts. Vale reported 0 errors and rumdl reported no issues.
- Thin-input tell: where the situation is reasoned and not sourced, a TODO comment marks it for the product owner.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and the redirects are changed once at merge, per the drafting brief).

### PR description (Step 10)

Written once for the group at `dev/specs/docs/guides-b.pr.md`.
