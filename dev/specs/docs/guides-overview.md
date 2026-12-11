# Outline: Overview of the Guides section

Status: outline for review. Nothing is drafted. The page is `docs/docs/guides/overview.mdx`, which does not exist.

Plan: [Infrahub Sync 3.0 documentation plan][plan], entry at lines 2244–2291 of the plan text.

## Decision

The Guides section has no overview page, and the sidebar lists two guides (`docs/sidebars.ts` lines 80–87). A reader who
has a whole situation, not one task, cannot see which guide covers it or that no guide does.

Scope options:

- **One overview page of 30 to 45 lines, one line for each guide (recommended).** The plan sets this length and says "No
  commands, settings or examples" (plan line 2287). The reason: the decision the reader came to make is choosing a guide
  (plan line 2264).
- **Overview page with the situation text of each guide.** About 80 lines. It repeats what each guide opens with and
  grows each time a guide changes.

Pattern: section overview that ends with a list of its pages (plan line 292), type "overview of a section". One pull
request for the four pages of this group, because the overview lists the guides that the other three pages and the
other group write. Confirm at the gate.

## Gate summaries

### Triage

- Kind of work: **new feature docs**. The page does not exist, and no existing page says what the section is for.
- What I have: the plan entry, the structure decisions (plan lines 283–420), the sidebar, the two existing guides.
- What is missing: no source names the reader of this page (plan line 2289). The outline uses the reasoned reader and
  labels it.
- Route: Step 1, Step 2, Step 2.5 skipped (the plan is the approved structure), Step 2.7, Step 3.
- Pull requests: one for the group (see above).
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Repository and pre-flight

Repository `opsmill/infrahub-sync`. Docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, default branch
`main`, no redirects mechanism checked. Branch `docs/outline-section-guides-a`, created from `docs/v3-adapter-pages`
(`24b945dac`). Baseline build skipped: the brief changes no page.

### Audit (Step 2)

- No page exists. The sidebar entry `Guides` has two items: `guides/netbox-nautobot-side-by-side` and
  `guides/migrate-from-netbox-nautobot` (`docs/sidebars.ts`:80–87). The other guides in the plan are not in the sidebar.
- The nearest page in the section, `guides/netbox-nautobot-side-by-side.mdx` (98 lines), has the sections "The
  side-by-side pattern", "Choosing which tool owns which data" and "Related". Its title is "Use NetBox or Nautobot with
  Infrahub"; the plan renames it "Run Infrahub alongside NetBox or Nautobot" (plan line 2349).
- Inbound links: none can exist to a page that does not exist. The sidebar adds the page when it is written.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs (Step 2.7)

- Model page named by the plan: `learn/tutorials/overview.mdx` in the Infrahub documentation (37 lines). I did not
  read it; the plan describes it as groups by topic, a link and one line for each entry (plan line 2247).
- Comparables named by the plan: Airbyte ("Get started", "Move and manage data"), Meltano (guides ordered by lifecycle)
  (plan lines 303–304). Not re-read for this outline.
- Adjacent mechanism the reader may confuse: a task page, a tutorial and a guide. The page says a guide covers one
  situation and links to task pages (plan lines 2257–2260). "Run your first sync" is for a reader who has not synced yet.
- Domain lifecycle: not applicable; the page lists pages and describes no product operation.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Outline

Corrections ledger: no user corrections yet.

### Placement

Section "Guides", page `guides/overview.mdx`, first item of the category in `docs/sidebars.ts` (plan line 2246). Per
the navigation map, the equivalent of "Guides" in the Infrahub documentation is a section of its own with overview
pages that end with a list of pages; the navigation map describes the main Infrahub repository, so I used the plan's
structure decisions (plan lines 288–297) for the Sync site.

### Page sections

| Section | What it states | Source |
| --- | --- | --- |
| Opening | A guide goes through one complete situation and links to the task pages it uses. Commands and settings stay on the task pages. | plan lines 2257–2260 |
| Which guide matches your situation | Lines in three groups (below), one line for each guide, each naming a situation the reader recognizes. Reasoned grouping, labeled "CLAUDE RECOMMENDED". | plan lines 2262–2272 |
| Where to go instead | Link to "Run your first sync" for a reader who has not synced yet, and to "Choose an adapter" for a reader who first needs to know whether an adapter exists. States where a situation no guide covers is documented: the Integrations section for adapter details. | plan lines 2280–2286 |

The one-line entries, with the page each links to:

- NetBox and Nautobot (most readers: 90% of prospects in the NetBox discovery brief, 80% of customers in the roadmap, a
  disagreement the page does not repeat; plan lines 2272, 2291):
    - "Run Infrahub alongside NetBox or Nautobot": one team uses Infrahub while other teams or scripts still read NetBox
      or Nautobot (`guides/netbox-nautobot-side-by-side.mdx`, plan line 2355).
    - "Migrate from NetBox or Nautobot": move one data model at a time while the old system keeps running
      (`guides/migrate-from-netbox-nautobot.mdx`, plan line 2406).
    - "Map NetBox and Nautobot data" (`guides/map-netbox-nautobot-data.mdx`, plan line 2462).
    - "NetBox features and their Infrahub equivalents" (`guides/netbox-feature-equivalents.mdx`, plan line 2511).
    - "Start from a ready-made Infrahub schema": says what exists today, the NetBox schema in the Schema Marketplace, and
      that Nautobot has only example sync configurations (plan lines 2290, 2554–2558). Planned, partly built.
- Other source systems:
    - "Keep Infrahub current from a system another team owns" (`guides/keep-in-sync.mdx`).
    - "Build inventory from IP Fabric or Slurp'it" (`guides/inventory-from-discovery.mdx`).
    - "Sync from a system with a REST API and no adapter" (`guides/rest-api-without-adapter.mdx`).
- Production: "Best practices for running syncs in production" (`guides/best-practices.mdx`).

The NetBox and Nautobot lines follow the stages teams go through: side by side first, then migration one model at a
time, then recurring sync when another team owns NetBox (plan line 2275).

What the research changed: the plan's "Map the data" and "Feature equivalents" lines are task-sized; the overview gives
each one line only, as the plan says.

Length: 30 to 45 lines (plan line 2287). Not included: commands, settings, examples, adapter settings (plan 2284–2286).

Planned pages ("Start from a ready-made Infrahub schema"): per the plan's rule that a planned page is added to the
sidebar only when built, and overview pages describe only what is built (plan lines 414–416), the overview lists that
page only if it exists at release. Open question 4 below.

## Sources

1. [Plan][plan], lines 283–420 and 2244–2291.
2. `docs/sidebars.ts` lines 80–87.
3. `docs/docs/guides/netbox-nautobot-side-by-side.mdx`, `docs/docs/guides/migrate-from-netbox-nautobot.mdx`.
4. [NetBox discovery brief](https://app.notion.com/p/ff4228b8302582ca9aff816e12b83a6c), "Customer Use Cases" (via plan).
5. [Roadmap](https://app.notion.com/p/422228b830258110acc4c9b44af1b9cc), "Why Infrahub Sync matters" (via plan).

## Questions only the product owner can answer

1. Which of the nine guides exist at the 3.0 release? The overview lists only built pages (plan lines 414–416), and the
   plan marks "Start from a ready-made Infrahub schema" as planned and partly built (plan line 2554).
2. Does the overview carry the 90% and 80% figures, or none? The two sources disagree (plan line 2291). The outline
   leaves both out.
3. Who is the reader of this page? No source names them (plan line 2289); the outline uses the reasoned reader.
4. Where does "Syncing from a system that has no adapter" go once packaging an adapter exists (planned for 3.x, plan
   line 2647)? The overview would then link "Build an adapter".

[plan]: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93

## Revision round (all guides exist)

Scope: smaller update to an existing page. Route: audit, comparable docs (lightweight), outline, draft.

Audit: the page held five TODOs. The guides "Map NetBox and Nautobot data", "NetBox features and their Infrahub equivalents" and "Sync from a system with a REST API and no adapter" now exist under `docs/docs/guides/`, and "Run your first sync" is `get-started/first-sync.mdx`. The sidebar (`docs/sidebars.ts` 93-107) links this page as the Guides category page and lists eight guides. The page said the NetBox guides cover three stages, but the third (a schedule) is `keep-in-sync.mdx`, listed under another heading; the revision links it from the stage sentence. Inbound link: `readme.mdx:41`.

Changes: five plain-text names and TODOs became links; the "ready-made schema" line became a sentence under the NetBox list that says no guide exists and points to the existing pages (`mapping/prepare-the-schema.mdx` line 13, `integrations/nautobot.mdx` line 46); the closing sentence became a list of five section links, including Sync history and recovery; `description` added; "see" replaced by "read".

Kept TODO: whether the ready-made schema guide ships with 3.0 (already open question, Notion questions page, "Overview of the Guides section"). Nautobot: the page now says "an example schema and an example sync configuration", because `integrations/nautobot.mdx` line 48 links an example schema (`models/examples/nautobot/nautobot-v2.yml` exists on `opsmill/infrahub` stable); the plan said "example sync configurations only".

Rules read: all files of the Start, Research, Plan, Draft, Build and Ship rows for a smaller update plus `03-patterns/overview-page-content.md`; not read (not required for this page): `02-workflow/step-2.5-spec-review.md`, `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change).
