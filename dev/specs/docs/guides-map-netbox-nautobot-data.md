# Outline: Map NetBox and Nautobot data

Page: `docs/docs/guides/map-netbox-nautobot-data.mdx`. Plan entry: plan lines 2462-2509 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch: `docs/page-guides-map-netbox-nautobot-data`, from `origin/docs/v3-sidebar-sections` (PR #476). Revision pass: the page existed (265 lines).

## Decision (scope)

- Kind of work: reorganizing and correcting an existing page that was merged from older sources; the plan entry is the agreed structure.
- Type: how-to with examples, mostly YAML. Placement: Guides, third of the NetBox and Nautobot guides (`docs/sidebars.ts` line 101). Pattern: single page.
- Scope chosen: the full page. The audit of the existing page found these weaknesses, each fixed in this pass:
  1. It says same-name VRFs make the read fail before a plan exists. The code does not do that: `DiffSyncMixin` catches `ObjectAlreadyExists` and records `duplicate_source_identity` (`infrahub_sync/__init__.py:878-879, 1000-1044`); the plan lists one problem per group of records with one identity and leaves every member out (`infrahub_sync/plan/problems.py:380-386, 417-429, 454-455`; `tests/test_load_record.py:386-395`).
  2. "Measured run" paragraph (namespaces `Global` and `a4-ns-blue`, 17 creates) has no source in the repository; removed.
  3. The Nautobot custom field path was a TODO; resolved from the Nautobot documentation.
  4. The tenant filter was a TODO; resolved from `get_value` dot paths and the NetBox OpenAPI brief tenant record.
  5. The two link texts "[NetBox]" and "[Nautobot]" pointed at the first-sync page; replaced by its title, "Run your first sync".
  6. "A NetBox device has a mandatory site and an optional rack" had no source; replaced by what the example entries do.
  7. The ID recipe TODO: expressions are identical to the ones that the adapters repository test executes.
- Anchor kept: `#choose-how-ip-namespaces-are-set` (linked from `integrations/netbox.mdx:189` and `reference/schema-mapping.mdx:129`).

## Reader and situation

- Reader: a person who adapts the example sync configuration to their own NetBox or Nautobot 2.x after a first sync with the example (plan line 2466, marked as a recommendation). Question: how do I map my models, custom fields, IP addresses and VRFs to my Infrahub schema?
- Situation (plan lines 2468-2469, from the NetBox discovery brief, "How It Works Now / Problems"): each installation defines its own custom fields, roles and plugins, so each production sync needs an adapted mapping; the documentation had one example and no guidance model by model.
- Opening: situation first, then the three things the reader does, then the result. Does not start with "use".

## Sections

1. Opening and result.
2. Before you start: first sync (first-sync page, NetBox demo tutorial); schema loaded (Prepare the Infrahub schema); versions (`netbox.mdx:46`, `nautobot.mdx:18`). Models do not map one to one (`LocationSite` against `LocationGeneric`; `examples/*/sync-configuration.yml`).
3. Map one model at a time, with sub-sections: sites and locations, devices, interfaces, Nautobot differences, limit a model.
   - Sources: `examples/netbox_to_infrahub/sync-configuration.yml` entries `LocationSite`, `DcimDevice` (two), `InterfacePhysical`; `examples/nautobot_to_infrahub/sync-configuration.yml` entry `LocationGeneric`, `RoleGeneric` (`display`); `nautobot.mdx:22, 119-121`; `reference/schema-mapping.mdx` filters; `netbox.mdx` Limits; `examples/netbox_to_infrahub/README.md` lines 70-86.
4. Add custom fields: NetBox `custom_fields.<field name>` (`netbox.mdx:155`); Nautobot `custom_fields.<key>` ([Nautobot documentation, "Custom Fields and the REST API"](https://docs.nautobot.com/projects/core/en/stable/user-guide/platform-functionality/customfield/)); the attribute must exist in the destination schema (`destination-schema-mismatch`, `reference/validation-messages.mdx:76`).
5. Choose how IP namespaces are set: why (identity by namespace); NetBox derived from VRF name (example `IpamNamespace`, `IpamPrefix`, `IpamIPAddress`); same-name VRFs (code above); ID recipe with limits; Nautobot 2.x native namespaces.
6. Register and check: links to Register and validate a sync configuration, Create a plan, Review the problems and the left-out records.
7. Related pages.

## Left out of this page, and where it goes

- Filters, transforms and identifiers in general: `reference/schema-mapping.mdx`, `mapping/map-data.mdx`.
- Adopting a new namespace identity where data was already imported: `guides/migrate-from-netbox-nautobot.mdx#adopt-namespaces-in-an-infrahub-that-already-holds-imported-data`.
- A table that maps each NetBox or Nautobot model to an Infrahub node, field by field: proposed on the mapping decision page, not confirmed; not in this page.
- Combining two NetBox instances in one namespace scheme: not known; the page only says IDs can repeat between instances.

## Rules and gates

### Triage (Step 0)

- Kind of work: reorganizing and correcting an existing page. Route: 1, 2, 3 (a plan entry exists and was used as the agreed structure). One pull request (the coordinator merges). No user questions are possible in this run.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Audit (Step 2) and comparable docs (Step 2.7)

- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, default branch `main`, build `cd docs && pnpm run build`. Step 5 (sidebar) and Step 7 (redirects) not run: the page path and sidebar entry do not change.
- Page read in full (265 lines) against the code and the examples; findings above. Inbound links found with `grep -rn "map-netbox-nautobot-data" docs/docs`.
- Comparable products: NetBox and Nautobot documentation (custom fields in the REST API). Step 2.5 (spec review): not run as a separate step, because no recommendations document exists besides the plan entry, which was read at Step 3.
- Code accuracy pass: example configurations, `infrahub_sync/__init__.py`, `infrahub_sync/plan/problems.py`, `infrahub_sync/adapters/utils.py` (`get_value`), the NetBox adapter in `opsmill/infrahub-sync-adapters` (`adapters/netbox/infrahub_sync_netbox/adapter.py`) and its namespace test.
- Domain lifecycle for a mapping: check, register, validate, plan, review, apply, change a version. The page covers register and plan and links the rest; namespace changes on imported data are linked.
- Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Outline (Step 3)

- Placement: Guides section per the sidebar of this repository (the navigation map describes the Infrahub repository and has no Guides section). Pattern: single page. Why-layer: sourced from the plan situation. Tutorial shape: not applicable.
- Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`. Not read, with reason: `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md` and the pattern files (the page is a single how-to and not an overview or a comparison page).

### Draft (Step 4), Build (Steps 6 and 8), Ship (Steps 9 and 10)

- Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change). Step 11 push and PR skipped by instruction; the coordinator merges.
- Step 9 results are in the report and in `guides-map-netbox-nautobot-data.checks.md`.

## Corrections ledger

None. No user corrections in this session.
