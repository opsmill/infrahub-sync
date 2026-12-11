# Outline: NetBox features and their Infrahub equivalents

Page: `docs/docs/guides/netbox-feature-equivalents.mdx`. Plan entry: line 2511 of the approved plan ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch base: `docs/v3-adapter-pages` at 24b945dac.

## Decision

- Kind of work: new feature docs, and a comparison page ("which of these do I use"): the reader looks up one feature at a time.
- Proposed type and length: reference table with one short section for each row that has no equivalent, 60 to 100 lines (plan line 2546). Table cells hold one short sentence each, which is the condition under which `03-patterns/comparison-page.md` allows a table. Sections carry the explanation, so no content repeats between table and section.
- Placement: Guides section, after "Use NetBox or Nautobot with Infrahub". Quadrant: reference with how-to guidance.
- Pull request scope: one pull request with the other three pages of the group.
- Scope options:
  - The change the plan asks for: one table plus sections for rows without equivalent. About 80 lines.
  - Fuller rework: also move the "Schema differences to be aware of" section of `guides/netbox-nautobot-side-by-side.mdx` (lines 57-73, 17 lines) into this page and leave a link. Recommendation: do it, so the rack elevation and cable tracing text exists in one place. The plan names that file as the source of the sections (plan line 2541).
- What the research changed:
  - The title names NetBox only, but the reader question covers Nautobot (plan line 2552). The outline keeps the file name and proposes the title "NetBox and Nautobot features and their Infrahub equivalents". Product owner decides.
  - The shipped NetBox example already holds the answer for nested regions: the `LocationRegion` and `LocationCountry` entries are commented out with the reason that Infrahub needs a fixed hierarchy, and the schema must define it ([netbox_to_infrahub/package.yml:98-125](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/examples/netbox_to_infrahub/package.yml#L98)). The plan names regions as a row without a source (plan line 2517). This is the source.

## Reader and situation

- Reader: a person who uses NetBox or Nautobot, evaluates Infrahub or plans a migration, and needs to know what changes for the features the team relies on (plan line 2515).
- Reader question: which NetBox or Nautobot features have no direct equivalent in Infrahub, and what do I do instead?
- Situation (sourced, plan lines 2517-2518): teams find the gaps themselves during an evaluation, and the OpsMill team improvises an answer, because no page lists NetBox features with the recommended path. Rack elevation and cable tracing come up most often.
- Opening: "Infrahub does not reproduce every NetBox or Nautobot feature. This page lists the features teams ask about, what Infrahub offers for each, and the features that stay in NetBox or Nautobot."

## Sections

1. Opening, as above, plus one sentence on direction: Sync carries data from NetBox or Nautobot into Infrahub only ([netbox-nautobot-side-by-side.mdx:7-10](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/guides/netbox-nautobot-side-by-side.mdx#L7)).
2. The table. One row for each feature. Columns, from the plan (line 2527-2532, marked as a recommendation):
   - the NetBox or Nautobot feature;
   - what it does there;
   - the Infrahub equivalent, with a link, or "no equivalent";
   - what to do instead when there is no equivalent;
   - whether Infrahub Sync can carry the data across.
   Rows named in the sources (plan line 2533): custom fields; custom scripts; custom forms and buttons; config context; rack elevation; cable tracing; nested regions.
   Row content that has a source today:
   - Rack elevation: no native view, capacity is not calculated; keep racks in NetBox and leave them out of the mapping, or model racks with a custom schema and a generator or GraphQL (side-by-side.mdx:61-65).
   - Cable tracing: no single-click view; the data is queryable with graph traversal; a custom artifact or GraphQL for visualization (side-by-side.mdx:67-69).
   - Nested regions: fixed hierarchy in the schema, for example continent, country and city (plan line 2533; netbox package.yml:98-125).
   - Custom fields: carried across only when the mapping names them ([netbox.mdx:155-156](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/netbox.mdx#L155)); link to "Map NetBox and Nautobot data".
   Row content with no source: the Infrahub column for custom scripts, custom forms and buttons, and config context. The NetBox discovery brief names them and calls config context a "later concern" (plan line 2551); the one workaround it gives, Streamlit for forms and custom buttons, has no second source (plan line 2550). These cells say "not known" until the owner of the Infrahub column fills them. This is the page's main risk.
3. One short section for each row without an equivalent (rack elevation, cable tracing, nested regions, and the rows the owner confirms): three to five lines, the current option, a link into the Infrahub documentation. Same three parts in each section (the feature and what is missing; the current option; where to read more), per the comparison-page rule of describing every option the same way.
4. Keep a feature in NetBox or Nautobot. Two sentences: the recommended path for some features is to keep that data in NetBox or Nautobot, with link to "Run Infrahub alongside NetBox or Nautobot" (the plan's name for the side-by-side guide). Source: plan line 2522, the NetBox discovery brief ("Customers respond well to honesty about gaps").
5. Related: "Run Infrahub alongside NetBox or Nautobot", "Map NetBox and Nautobot data", "Migrate from NetBox or Nautobot".

## Left out of this page, and where it goes

- How to map custom fields: "Map NetBox and Nautobot data".
- How to model racks or trace cables in Infrahub: the Infrahub documentation, linked from each row.
- Features specific to Nautobot: not known (plan line 2552).

## Sources

- Plan entry, plan lines 2511-2552.
- `docs/docs/guides/netbox-nautobot-side-by-side.mdx` lines 7-10 and 57-73.
- `examples/netbox_to_infrahub/package.yml` lines 98-125.
- [NetBox discovery brief](https://app.notion.com/p/ff4228b8302582ca9aff816e12b83a6c), "Must Have" and "Schema, custom-field, and feature-parity friction" (cited through the plan; not re-read).

## Open questions

1. Who fills in the Infrahub column for custom scripts, custom forms and buttons, and config context, and by when? The discovery brief names the solution architect team as owner of the schema library and the migration guide (plan line 2534). Plan open question 13.
2. Does the page cover Nautobot, and does the title change? Which features are specific to Nautobot is not known.
3. Is the Streamlit workaround for forms and custom buttons confirmed by anyone? One source only (plan line 2550).
4. Should config context be a row, given that the discovery brief calls it a "later concern"?
5. Is a table with a "can Sync carry the data" column wanted for every row, given that only custom fields and records Sync can read have an answer today? Recommendation: keep the column; write "no" for features that are not data (scripts, buttons).

## Gate summaries

### Triage (Step 0)

- Kind of work: new feature docs, comparison page. Missing input named: the Infrahub column. The page cannot state the Infrahub equivalent for three rows without the feature owner; the specific question is open question 1.
- Route: steps 1, 2, 3.
- Pull requests: one for the whole group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Audit (Step 2)

- Pages read: `guides/netbox-nautobot-side-by-side.mdx` in full; the namespace lines of the migration guide; the NetBox example package around the commented regions.
- Finding: the content for rack elevation and cable tracing already exists in the side-by-side guide and would be duplicated. See scope options.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs (Step 2.7)

- Not run against external documentation, because of the token budget for this task. Said here so it is not taken as done. The comparison-page rule names Kubernetes and NetBox "Populating Data" as comparables for the shape; this page's shape (look-up table) follows the plan's model page `deploy-manage/install-configure/performance-tuning.mdx`, which was not read.
- Accuracy guardrail: cells without a source are written as "not known" and listed as open questions; nothing is invented.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read, with reason: `02-workflow/step-2.5-spec-review.md` (plan entries treated as the agreed structure).

### Outline (Step 3)

- Scope: the change the plan asks for, with the move of the side-by-side text recommended.
- Placement: Guides, per the plan and the sidebar (the navigation map describes the Infrahub repository, not this one).
- Pattern: single page; comparison table plus sections.
- Why-layer: sourced.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`.

## Corrections ledger

None.

## Draft gate summaries (Steps 9 and 10)

### Pre-PR audit (Step 9)

- Page written: `docs/docs/guides/netbox-feature-equivalents.mdx` (66 lines, 4 TODO comments). Length is 66 lines against 60 to 100 proposed. Three table rows say "Not known".
- Factual pass: each product claim was re-checked against the rewritten adapter pages, the example packages and `examples/*/config.yml` files, and the adapter source in `opsmill/infrahub-sync-adapters` (`adapter.py` lines 107 and 136-146 for the one-request-per-mapping and response-key rules). Facts with no source are TODO comments, not prose.
- Placement pass: the file is at the path the outline proposed. The sidebar entry is not added; it is listed in `dev/specs/docs/guides-b.pr.md`.
- Customer-data pass: no customer names, people or real hostnames in the page; examples use `example.com` and the shipped example packages.
- Voice failure-mode pass, terminology pass and corrections-ledger sweep: run; `guides-netbox-feature-equivalents.checks.md` holds the two walks with their counts. Vale reported 0 errors and rumdl reported no issues.
- Thin-input tell: where the situation is reasoned and not sourced, a TODO comment marks it for the product owner.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and the redirects are changed once at merge, per the drafting brief).

### PR description (Step 10)

Written once for the group at `dev/specs/docs/guides-b.pr.md`.

## Second round (rewrite from code and the Infrahub documentation)

Rules read since the last round: all files of the Start, Research, Plan, Draft, Build and Ship rows for a smaller update, plus `03-patterns/comparison-page.md` and `03-patterns/overview-page-content.md`. Not read: `02-workflow/step-2.5-spec-review.md` (the plan entry is the agreed structure), `step-5-sidebar.md` and `step-7-redirects.md` (sidebar and URL unchanged), `03-patterns/decision-rules.md` and the hub files (single page).

- Scope: the page is a lookup table with one section for each feature, seven rows. The table holds one short phrase per cell and the sections hold the explanation; no content repeats.
- Research changed the page:
  - Cable tracing: the Infrahub documentation describes Graph Traversal in path mode (`graph-traversal/overview.mdx`), so "no single trace view" is replaced by that mechanism. The example sync configuration comments that NetBox cables do not map onto the two-endpoint cable model (`sync-configuration.yml` 728-731), so the Sync column says no.
  - Nested regions: Infrahub hierarchy (`schema/hierarchy.mdx`) restricts parent and children kinds optionally; the earlier "fixed hierarchy" wording is dropped.
  - Custom scripts, forms and buttons: sourced from NetBox, Nautobot and Infrahub documentation; Streamlit has a second source, `overview/explore.mdx`. Buttons and configuration context have no Infrahub source.
  - Rack capacity: "Infrahub does not calculate free rack units" had no source and is now a TODO.
- Gate summaries for this round: Step 0 (smaller update to an existing page, two walks and checks file), Step 2 (read page, outline, neighbours and inbound links), Step 2.7 (compared NetBox and Nautobot documentation, checked facts against the Sync example and the Infrahub documentation), Step 3 (outline above), Step 9 (see checks file). Each ran in this file without waiting, because the user is not available.

New open questions:

1. Streamlit is not in the Vale vocabulary (`Infrahub.spelling` reports it three times); an exception is needed in the shared vocabulary file.
2. Does Infrahub have a button that you add to an object page, and what replaces a configuration context? Owner: Infrahub documentation and solution architect team.
3. Which Nautobot counterparts exist for rack elevation, cable tracing, custom forms and buttons?
