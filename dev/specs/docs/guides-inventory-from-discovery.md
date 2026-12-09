# Outline: Build inventory from IP Fabric or Slurp'it

Status: outline for review. Nothing is drafted. The page is `docs/docs/guides/inventory-from-discovery.mdx`, which does not
exist.

Plan: [Infrahub Sync 3.0 documentation plan][plan], entry at lines 2560–2604 of the plan text.

## Decision

The plan entry was written before the adapter pages were rewritten. Four of its claims no longer match the pages in
`docs/docs/integrations/`:

| Plan claim | Current page | Result |
| --- | --- | --- |
| The reader builds a worker image that holds the tool's library (plan lines 2574–2577). | `integrations/slurpit.mdx`:46: "You do not build a custom image"; each worker installs the library from a package index. `integrations/ipfabric.mdx`:19–20: an Adapter Manager installs `ipfabricsync` from `opsmill/infrahub-sync-adapters` and an extra package index is set on the Sync API and workers. | Drop the image step. The guide's second action becomes "install the adapter". |
| `IPF_SNAPSHOT` does not change the snapshot; for Slurp'it it is not known which data a sync reads (plan lines 2583–2585). | `ipfabric.mdx`:80, 134: always the latest snapshot. `slurpit.mdx`:15: each sync reads all the data again; no incremental read. | Both are now known. |
| The IP Fabric example is a `config.yml` that registration refuses (plan line 2603). | `ipfabric.mdx`:50: `examples/ipfabric_to_infrahub_v3/package.yml`. | An example package exists for both tools. I did not run a registration. |
| The bundled Compose deployment cannot run the Slurp'it package (plan line 2602). | Not on the current `slurpit.mdx`. | Dropped; confirm (question 3). |

Scope options:

- **How-to guide of 60 to 90 lines, one tab for each tool, linking the adapter pages for settings (recommended).** The
  plan sets this length (plan line 2597). The reason: the adapter pages already hold settings, mapping tables and
  limits, so the guide carries only the order of actions and the choices that connect them.
- **Guide with the full mapping and install steps.** About 200 lines. It repeats the adapter pages.

Pattern: single how-to page. One pull request for the group.

## Gate summaries

### Triage

- Kind of work: **new feature docs**.
- What I have: the plan entry, the two rewritten adapter pages, the example packages in `examples/`, the schedule page.
- What is missing: why a team chooses a discovery tool as its source. No source describes the situation (plan line
  2566); the outline uses the plan's reasoned situation and labels it.
- Route: Step 1, Step 2, Step 2.7, Step 3 (Step 2.5 skipped: the plan is the approved structure).
- Pull requests: one for the group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Repository and pre-flight

Repository `opsmill/infrahub-sync`, docs in `docs/docs/`, sidebar `docs/sidebars.ts`, default branch `main`. Branch
`docs/outline-section-guides-a` from `docs/v3-adapter-pages` (`24b945dac`). Baseline build skipped.

### Audit (Step 2)

Pages read in full: `integrations/ipfabric.mdx` (151 lines) and `integrations/slurpit.mdx` (176 lines). Facts the guide
uses, verified there:

- Both adapters are source only; naming either as a destination is refused with `adapter-role-mismatch`
  (`ipfabric.mdx`:12, `slurpit.mdx`:31).
- IP Fabric: server of major version 8; reads the latest snapshot; token stored as a credential with one field `token`;
  settings `base_url` and `verify_ssl`; reads tables such as `tables/inventory/devices` (`ipfabric.mdx`:5, 18, 36–46,
  73–76, 86–127).
- Slurp'it: reads `device.get_devices`, `site.get_sites` and `planning_results.<slug>`; credential with one field
  `token` that holds the API key; settings `url` and `verify_ssl`; plannings must exist in Slurp'it
  (`slurpit.mdx`:9–15, 48–58, 91–100).
- Example schemas: `models/examples/ipfabric/ipfabric.yml` and `models/examples/slurpit/slurpit.yml` in the Infrahub
  repository (`ipfabric.mdx`:69, `slurpit.mdx`:54). Neither adapter page links to the other's schema.
- Deletes: a device that is in Infrahub and gone from the tool stays; the plan lists a delete and apply does not run it
  (`ipfabric.mdx`:141, `slurpit.mdx`:151).
- Scheduled syncs write to a review branch by default (`automated-syncs/orchestration.mdx`:67, 82–101).

Open items on the adapter pages that the guide must not hide: the IP Fabric API token permissions are unknown
(`ipfabric.mdx`:44), a private certificate authority is unchecked for both (`ipfabric.mdx`:82, `slurpit.mdx`:153), and
the example tag names are marked TODO (`ipfabric.mdx`:26, `slurpit.mdx`:37).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs and lifecycle (Step 2.7)

- Model page: `objects/import-from-csv.mdx` in the Infrahub documentation (80 lines), not re-read; the plan describes
  it (plan line 2563).
- Comparable class: data sync and integration (Airbyte, Meltano). Not re-read for this outline.
- Adapter lifecycle from the code and `integrations/managing-adapters.mdx`: record an adapter source, install, list,
  remove versions. The guide covers install only and links the rest.
- Adjacent mechanism the reader may choose: "Keep Infrahub current from a system another team owns" (the same
  schedule, a different source), and "Trust a private certificate authority" (plan line 2595).

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Outline

Corrections ledger: no user corrections yet.

### Placement

`guides/inventory-from-discovery.mdx`, group "other source systems" of the Guides section, how-to. Not a cross-repository
page.

### Page sections

| Section | What it states | Source |
| --- | --- | --- |
| Opening: the situation | A team needs an inventory of the equipment that is deployed. It enters it by hand or keeps a spreadsheet, which is out of date when the network changes. Syncing from IP Fabric or Slurp'it starts from what is deployed. Labeled "CLAUDE RECOMMENDED"; no source names a customer, role or scale. | plan lines 2566–2567 |
| What you have at the end | Infrahub nodes for the devices and interfaces the tool discovered, current after each discovery. Data moves one way, from the tool into Infrahub. | `ipfabric.mdx`:12; `slurpit.mdx`:31 |
| Before you start | The adapter is installed (an Adapter Manager or an administrator installs it from `opsmill/infrahub-sync-adapters`); the worker can reach the tool; the example schema is loaded. Links to each adapter page for the requirements, including IP Fabric's extra package index. | `ipfabric.mdx`:19–22; `slurpit.mdx`:35–54 |
| Tabs: IP Fabric, Slurp'it | One tab for each tool with the same four beats: the credential (field `token`), the source block (`base_url` or `url`), the mapping source (IP Fabric tables, Slurp'it functions and plannings), and what the first plan lists. No full mapping; link to the example package. | `ipfabric.mdx`:36–127; `slurpit.mdx`:56–143 |
| Create, review and apply the first plan on a branch | Links "Run a sync". | plan line 2591 |
| Schedule the sync after each discovery | IP Fabric reads the latest snapshot; Slurp'it reads all data every sync. A scheduled sync writes to a review branch with a Proposed Change by default. | `ipfabric.mdx`:80; `slurpit.mdx`:15; `orchestration.mdx`:67, 82–101 |
| What a sync does not do | Devices removed from the tool stay in Infrahub. | `ipfabric.mdx`:141; `slurpit.mdx`:151 |
| Related | The two adapter pages, "Keep Infrahub current from a system another team owns", "Trust a private certificate authority", "Schedule syncs". | plan line 2595–2596 |

Reader actions (plan lines 2587–2592, changed): load the example schema; install the adapter; store the credential; write
and register the sync configuration; create, review and apply the first plan on a branch; schedule the sync after each
discovery.

Pages do not mention adapter environment variables (decision already made). The guide therefore says "set the package
index as the adapter page describes" and does not name `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`.

Length: 60 to 90 lines, tabs for the two tools.

What the research changed: the image-building step is removed, and the two items the plan marks "not known" are answered
from the adapter pages.

## Sources

1. [Plan][plan], lines 2560–2604 and 419–443.
2. `docs/docs/integrations/ipfabric.mdx`, `docs/docs/integrations/slurpit.mdx`, lines as cited.
3. `docs/docs/automated-syncs/orchestration.mdx`:67, 82–101.
4. `examples/ipfabric_to_infrahub_v3/package.yml`, `examples/slurpit_to_infrahub/package.yml`.
5. [Messaging brief](https://app.notion.com/p/821228b830258399b50281ed77efc036), [April shaping brief](https://app.notion.com/p/f38228b8302583ffa1cc01f8011b715a),
   [capabilities page](https://app.notion.com/p/ad3228b830258330bc3a81fe0bb242ab), via the plan.

## Questions only the product owner or a maintainer can answer

1. When a discovery tool and a person both edit the same Infrahub node, which fields does the sync own (plan question
   21, plan line 2599)? The guide's "What a sync does not do" section cannot say more than the deletes until it is
   answered.
2. Do the IP Fabric and Slurp'it adapters trust a private certificate authority (`ipfabric.mdx`:82,
   `slurpit.mdx`:153)? The guide links "Trust a private certificate authority" and cannot say whether it applies.
3. Does the bundled Compose deployment run the Slurp'it adapter in 3.0? The plan said it could not
   (plan line 2602, old `slurpit.mdx` lines 117–120); the current page says nothing.
4. Which API permissions does the IP Fabric token need (`ipfabric.mdx`:44)?
5. What are the tag names of the adapter versions that the install commands name (`ipfabric.mdx`:26,
   `slurpit.mdx`:37)? The guide shows no install command and links the adapter pages, but the answer decides that.
6. Do the example packages register as written? I did not run a registration; the plan said the IP Fabric example did not.

[plan]: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93

## Gate summary: pre-PR audit (Step 9) and PR description (Step 10)

Page drafted at `docs/docs/guides/inventory-from-discovery.mdx`. Checks: build passed (one run for the group, no broken links); `rumdl check` found no issues; Vale reported 0 errors and 1 warning (sentence case of "NetBox and Nautobot" in the overview heading, kept because both are product names); the manual word check for simple, easy and just found no match. Subject and verb walks are in `dev/specs/docs/guides-inventory-from-discovery.checks.md`. Facts were re-checked against `automated-syncs/orchestration.mdx`, `integrations/ipfabric.mdx`, `integrations/slurpit.mdx`, `integrations/infrahub.mdx` and `plan-and-apply/running-a-sync.mdx`. Open questions are TODO comments in the page; the group PR text is `dev/specs/docs/guides-a.pr.md`.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).
