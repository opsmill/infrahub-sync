# Why

A person who adapts the NetBox or Nautobot example to their own installation, who evaluates Infrahub against NetBox, or who needs to sync a system that has a REST API and no adapter, had no page for that task. After this change, four pages cover those tasks: the mapping of NetBox and Nautobot models, custom fields and IP namespaces; the NetBox and Nautobot features that have no equivalent in Infrahub; the steps for a system that has no adapter; and the source settings of the four systems that the Generic REST API adapter reads through example mappings.

Pattern: single page for each of the four pages. `integrations/rest-api-examples.mdx` merges four existing pages.

Out of scope (deferred):

- Sidebar entries, removal of the four old example pages and their redirects: done once at merge, per the drafting brief.
- Pages and sections that the plan names but that belong to other groups ("Prepare the Infrahub schema", "Map fields, identifiers and relationships"): the new pages link to existing pages instead (`mapping/write-a-configuration.mdx`, `reference/schema-mapping.mdx`).
- The singular endpoint names in `reference/schema-mapping.mdx` lines 292, 309, 331 and 352 (`dcim.site`, `dcim.device`, `dcim.interface`, `ipam.ip-address`): the NetBox adapter page and the shipped package use plural names (`netbox.mdx` lines 116-119, `netbox_to_infrahub/package.yml` lines 79, 234, 337, 656). Held back because the reference page is outside this group.
- The comparable-products research of Step 2.7 was not run against external documentation.

## What changed

**Sidebar placement (added at merge):**

| File | Sidebar entry it needs | Type | Covers |
| --- | --- | --- | --- |
| `docs/docs/guides/map-netbox-nautobot-data.mdx` | Guides, after `guides/migrate-from-netbox-nautobot` | How-to | One mapping entry for each model, custom fields, IP namespaces for NetBox and Nautobot 2.x |
| `docs/docs/guides/netbox-feature-equivalents.mdx` | Guides, after `guides/map-netbox-nautobot-data` | Reference | A table of NetBox and Nautobot features, with a section for each feature that has no equivalent |
| `docs/docs/guides/rest-api-without-adapter.mdx` | Guides, after `guides/netbox-feature-equivalents` | How-to | Three conditions for the Generic REST API adapter, then the steps and one example |
| `docs/docs/integrations/rest-api-examples.mdx` | Integrations, after `integrations/genericrestapi` | Reference | Source settings and mapped data for PeeringDB, LibreNMS, Observium and Device42 |

**Old pages that `integrations/rest-api-examples.mdx` replaces.** They are left in place in this pull request. Remove them, with their sidebar entries, and add a redirect from each to the new page at merge:

- `docs/docs/integrations/peeringdb.mdx`
- `docs/docs/integrations/librenms.mdx`
- `docs/docs/integrations/observium.mdx`
- `docs/docs/integrations/device42.mdx`

**TODO comments in the pages (17).** Each marks a fact that no source supplies. The fact is not in the prose.

- `map-netbox-nautobot-data.mdx` (4): the opening situation (product owner); the path of a Nautobot 2.x custom field in the API response (adapter owner); a tested filter that limits a model to one tenant (adapter owner); the ID-keyed namespace transform, copied from the reference page and not run (Sync maintainers).
- `netbox-feature-equivalents.mdx` (4): the title, which names NetBox only (product owner); the opening situation (product owner); the Infrahub column for custom scripts, custom forms and buttons, and `Config context` (solution architect team); whether Sync carries cable data (adapter owner).
- `rest-api-without-adapter.mdx` (5): the opening situation (product owner); whether the APIs of named systems return paged responses (product owner); whether "Write an adapter" is released for 3.0 (product owner); the install tag, `TODO(release)` (release owner); the in-house example was not run (maintainer).
- `rest-api-examples.mdx` (4): the opening situation (product owner); the schema each example expects (adapter owner); whether the systems return paged responses (adapter owner); whether the three `config.yml` examples become 3.0 packages (product owner).

What stayed the same: no existing page is changed.

## How to review

### What needs reviewer attention

- **`map-netbox-nautobot-data.mdx:151-247`: the namespace section.** Sourced from `reference/schema-mapping.mdx` lines 345-436, `migrate-from-netbox-nautobot.mdx` lines 111-117 and the two example packages (`netbox_to_infrahub/package.yml` lines 526-537 and 626-680, `nautobot_to_infrahub/package.yml` lines 307-315 and 388-415). The ID recipe was not run.
- **`rest-api-without-adapter.mdx`: the three conditions.** Sourced from `genericrestapi.mdx` lines 14-25 and 230-243, and from the adapter code (`opsmill/infrahub-sync-adapters`, `adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py` lines 107 and 136-146, read locally).
- **`netbox-feature-equivalents.mdx`: the table.** Rack elevation and cable tracing come from `netbox-nautobot-side-by-side.mdx` lines 61-69 (that text now exists on both pages; moving it is a decision for the reviewer). Nested regions come from `netbox_to_infrahub/package.yml` lines 98-125.
- **`rest-api-examples.mdx`: the table and the lists.** Values read from the four `examples/*/config.yml` files and `genericrestapi.mdx` lines 63-84.
- **Length.** `map-netbox-nautobot-data.mdx` is 263 lines against 100 to 150 proposed, `rest-api-without-adapter.mdx` is 136 against 80 to 120, and `rest-api-examples.mdx` is 74 against 40 to 70.

### Open questions for the reviewer or SME

- [ ] **Which page owns the IP namespace material?** The plan sends it to the reference pages from the migration guide and to the mapping page. This pull request puts the mapping how-to on the new page and leaves the migration guide unchanged. Please confirm, or ask for the migration guide to link to the new page.
- [ ] **Nautobot 2.x custom field path.** Please supply the field path in the API response.
- [ ] **Infrahub column for three features.** Please supply the Infrahub equivalent for custom scripts, custom forms and buttons, and `Config context`, or confirm they stay out of the table.
- [ ] **Does the title cover Nautobot?** Please confirm whether the title becomes "NetBox and Nautobot features and their Infrahub equivalents".
- [ ] **Is "Write an adapter" released for 3.0?** `integrations/authoring-adapters.mdx` describes an install from Git, while the plan lists packaging an adapter as planned (plan lines 2620 and 2647).
- [ ] **Do the systems that the guide names as likely fits return paged responses?** The page names none until this is confirmed.
- [ ] **Do the LibreNMS, Observium and Device42 examples become 3.0 packages, and which schema does each expect?** No source says.
- [ ] **Run the in-house example and the ID-keyed namespace transform.** Neither was run.

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed (`pnpm run build`, "Generated static files in build", no broken-link or anchor error). `docs/build` was removed afterwards. The new pages are not in the sidebar, so they have no sidebar position in the build.
- Lint: rumdl reported no issues in the four pages; Vale reported 0 errors, 0 warnings and 0 suggestions in the four pages; the word check for `simple`, `simply`, `easy`, `easily`, `just`, `e.g.` and `i.e.` found no match.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger, thin input. The overview-page check does not apply: none of the four pages introduces a capability.
- Subject walk: 88 + 25 + 36 + 19 = 168 sentences listed, 11 rewritten (7 + 1 + 1 + 2). Verb walk: 20 + 9 + 10 + 7 = 46 verbs listed, 2 replaced. Lists are in the four `dev/specs/docs/*.checks.md` files.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-2.5-spec-review.md`, `03-patterns/overview-page-content.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`.

## Impact and rollout

- **Backward compatibility:** no URL changes in this pull request. At merge, the four removed example pages need redirects to `integrations/rest-api-examples`.

## Checklist

Docs-only change: no changelog fragment needed.
