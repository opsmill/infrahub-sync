# Why

A reader who has installed Infrahub Sync had no page that takes their own source system from adapter to applied plan. The two nearest pages cover only NetBox and Nautobot and stop at a saved plan. After this change, "Run your first sync" lists the eight steps in order, including two that the older pages left out: installing the adapter, and which role each step needs.

Pattern: single page, how-to in numbered steps (each step depends on the one before).

Out of scope (deferred):

- "A tutorial on the OpsMill Styrmin demo" is not drafted. The outline (`dev/specs/docs/tutorials-styrmin-demo.md`) recommends waiting: the demo is built in the `styrmin` repository and nothing in this repository describes its address, accounts, data or availability. Spec 024 names OpsMill solution architects and sales engineers as its audience. The six open questions are on the plan's question page. Proposed path when drafted: `tutorials/netbox-styrmin-demo.mdx`.
- Web interface tabs: which steps the web interface offers is not confirmed (see TODO list).
- Source field names for the adapters table: each adapter page has to be read.
- Sidebar, removals and redirects: done once at merge (see below).

## What changed

**Sidebar placement:** Get started, after `get-started/quickstart-compose`, before the two NetBox and Nautobot pages it replaces (`docs/sidebars.ts` lines 17 to 21 at the time of writing).

| File | Type | Covers |
| --- | --- | --- |
| `get-started/first-sync.mdx` | How-to | Install the adapter, store credentials, load the schema, write, register and validate a sync configuration, create and review a plan, apply it, check the result. 206 lines. |

Old pages it replaces (for removal and redirects at merge): `get-started/netbox-to-existing-infrahub.mdx` and `get-started/nautobot-to-existing-infrahub.mdx`. Both stay in place in this pull request. The Nautobot-specific text (the data Nautobot needs, `depth: 1`, the location-type filter) must move to the Nautobot adapter page before the Nautobot page is removed; the NetBox IP addressing and namespace notes also need a home.

What stayed the same: no existing page was edited, moved or deleted. `docs/sidebars.ts` and `docs/docusaurus.config.ts` are unchanged.

## How to review

### What needs reviewer attention

- **`first-sync.mdx` "Before you start" role table.** Roles come from `docs/docs/integrations/netbox.mdx` (Adapter Manager), `docs/docs/integrations/credentials.mdx` lines 41 to 55 (Credential Manager), `docs/docs/plan-and-apply/running-a-sync.mdx` lines 90 to 92 (Configuration Manager) and `docs/docs/deploy/security/accounts.mdx` lines 22 to 31 (every account plans and applies).
- **`first-sync.mdx` step 7, delete paragraph.** Two rules in one place: the plan lists no delete for nodes Infrahub creates itself (`infrahub_sync/plan/derive.py` lines 834 to 866), and every other delete is recorded and never executed (`docs/docs/mapping/write-a-configuration.mdx` lines 159 to 169, ADR 0004). The older NetBox page still says the plan records a delete of the built-in `default` namespace; that page was not edited.
- **`first-sync.mdx` step 5 YAML.** Copied from `netbox-to-existing-infrahub.mdx` lines 164 to 197. Its field names were not re-run against a NetBox in this pull request.

### Open questions for the reviewer or SME

TODO comments in `first-sync.mdx` (9):

- [ ] Line 35: the CLI install path at the 3.0.0 release (PyPI, or the `cli` service). The older page says "Until version 3.0.0 is published on PyPI". Who: the maintainer.
- [ ] Line 39: which steps the web interface offers (install an adapter, register by dropping a file, create a plan), and which role registers: the web interface page says administrator, the CLI page says Configuration Manager, and `PackageReview.tsx` line 646 checks `manage-configurations`. Who: the maintainer of the web interface.
- [ ] Line 51: `TODO(release)`, confirm the adapter tag `netbox/v1.0.1` in `opsmill/infrahub-sync-adapters`, and whether the release is 1.0.1 or 1.1.0.
- [ ] Line 78: confirm that the `infrahub/traditional-infrastructure-sot` collection loads without edits and matches the example. Who: the maintainer of the NetBox example.
- [ ] Line 86: replace the YAML with the renamed example when it exists. Who: the maintainer of the examples.
- [ ] Line 162: confirm that the plan reads the Infrahub schema when it starts and computes the write order from the mapping. Who: the maintainer of the plan code.
- [ ] Line 182: confirm that a second plan after an unchanged apply has no creates or updates. Who: the maintainer.
- [ ] Line 198: add the remaining adapters and a column of source field names to the table. Who: the authors of the adapter pages.
- [ ] Line 206: link "Review changes in a Proposed Change" when the page exists. Who: the author of the Guides section.

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed (`[SUCCESS] Generated static files in "build"`, no broken links); `docs/build` deleted afterwards.
- Lint: `uv run rumdl check` reports no issues. Vale reported one spelling error (`cli`) in a comment, fixed; not re-run after the fix.
- Step 9 audit: factual, placement, customer data, voice failure modes, terminology, corrections ledger and thin input read by the author; the overview page content check does not apply to a how-to. Links checked against the headings of their targets. Facts re-checked against `derive.py`, `PackageReview.tsx`, `running-a-sync.mdx`, `netbox.mdx`, `credentials.mdx` and `accounts.mdx`. CLI flags were not run against a live Sync service.
- Subject walk: 52 sentences listed, 1 rewritten. Verb walk: 24 verbs listed, 1 replaced. Both in `dev/specs/docs/get-started-first-sync.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `no-customer-pii.md`, `corrections-ledger.md`, `product-terminology.md`, `tutorial-shape-test.md`, `voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `audit-rigor.md`, `spec-drift.md`; `02-workflow/step-0-triage.md`, `step-0.5-detect-repo.md`, `step-1-preflight.md`, `step-2-audit.md`, `step-2.7-content-audit.md`, `step-3-outline.md`, `step-4-create-files.md`, `step-6-build-verify.md`, `step-8-cross-reference.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`; `04-infrahub/domain-lifecycles.md`, `docs-navigation-map.md`. Not read: `03-patterns/*`, `_checklist.md`, `step-5-sidebar.md`, `step-7-redirects.md`, `step-11-lint-commit-push.md`.

## Impact & rollout

- **Backward compatibility:** no URL changed. The two pages this page replaces keep their URLs until merge; redirects for them are decided at merge.

## Checklist

Keep the repository template's checklist; this repository has no `.github/pull_request_template.md`, so it was not read. Changelog: not needed, documentation-only change.
