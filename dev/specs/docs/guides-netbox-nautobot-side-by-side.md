# Outline: Run Infrahub alongside NetBox or Nautobot (`docs/docs/guides/netbox-nautobot-side-by-side.mdx`)

Plan entry: plan.txt lines 2349-2405 (Notion plan, "Run Infrahub alongside NetBox or Nautobot [rewrite]"). Branch: `docs/page-guides-netbox-nautobot-side-by-side`, from `origin/docs/v3-sidebar-sections`. Second round: an earlier round already rewrote the page (50 lines). This round re-verifies every claim against the code and resolves the open question.

## Step 0 gate (triage)

- Kind of work: a smaller update of a page whose framing already exists (an earlier round wrote the situation, the table and the steps), with the reading of a new page. Not a reorganization: the path, the sidebar entry and the headings do not move.
- Inputs: the approved plan entry (validated input), the code at the branch head, the sibling pages. Nothing missing that blocks drafting. Not known: how often teams choose each way of splitting ownership (the plan asks Benoit; stays a question).
- Route: Step 1, 2, 2.7, 3. One pull request (the coordinator merges; no push here).
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts` (unchanged), no redirects (page path unchanged, so Step 7 is skipped), build `cd docs && pnpm run build`.

## Step 2 gate (audit of the existing page)

Read in full (50 lines). Findings per section:

| Section | Finding |
| --- | --- |
| Opening paragraph | One 5-sentence paragraph; every sentence maps to the plan (lines 2355-2361). The TODO asking the product owner to confirm it concerns sentences the plan sources, so it is removed. "Another team relies on features..." mixes two situations; split. |
| Two rules | Correct against `tests/fixtures/maintained_adapters/*/infrahub-sync-adapter.json` and `adapters/{netbox,nautobot}/infrahub-sync-adapter.json` on `origin/main` of the adapters repository (role `source` only); validation finding `adapter-role-mismatch` (`configuration/validation.py:66`, `docs/docs/integrations/netbox.mdx:15-17`). The overwrite rule does not say how a node "matches". |
| Table | Row 3 mixes "racks and cables in NetBox" with "leave racks out of the mapping" in the next section (the old page said these are synced into Infrahub). Column "What each system owns" does not say what is in the mapping. |
| Open TODO | "Whether a sync changes attributes that the mapping does not name": answered from code, see Step 2.7. |
| Sentence on edits and deletions | Says "Make no direct edits ... to the models that the mapping names": too broad after the finding (only the named attributes and relationships are replaced). The deletion clause is correct (`plan/derive.py:892-970`, `adapters/infrahub.py:1997-2003`). |
| Schema differences | Statements match `guides/netbox-feature-equivalents.mdx` lines 16-43. Not verifiable in this repository (Infrahub features); sourced to that page and the plan. |
| Set up the sync | Both example files exist: `examples/netbox_to_infrahub/sync-configuration.yml`, `examples/nautobot_to_infrahub/sync-configuration.yml`. Titles of the four linked pages verified. |
| Move to a full migration | Matches plan lines 2381-2384. |
| Related pages | Correct; links resolve. |

Inbound links: `grep -rn side-by-side`: `integrations/nautobot.mdx:158`, `integrations/netbox.mdx:10,234`, `guides/keep-in-sync.mdx:7`, `guides/netbox-feature-equivalents.mdx:57,64`, `guides/migrate-from-netbox-nautobot.mdx:18,51,80`, `guides/overview.mdx:14`, `get-started/first-sync.mdx:282`, `sidebars.ts:99`. No link uses a heading anchor of this page. Several use the old title "Use NetBox or Nautobot with Infrahub" as link text (listed in the report).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`, `03-patterns/decision-rules.md`. Not read, with reason: `03-patterns/section-wide-migration.md` (one page moves), `01-principles/tutorial-shape-test.md`, `03-patterns/single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md` (no structure or tutorial in scope), `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (sidebar and URL unchanged).

## Step 2.7 gate (comparable docs, code accuracy, gaps)

- Feature class: data sync / integration between two systems of record. Comparable read: Nautobot Single Source of Truth app documentation (https://docs.nautobot.com/projects/ssot/en/latest/), which states the direction of every integration in a table with "Into Nautobot (Data Source)" and "Out of Nautobot (Data Target)" columns. Transferred: state the direction once, for each system, as a fact. The page already does. Airbyte and Meltano were not read: their pages cover one-way ETL pipelines and say nothing on two systems of record.
- Adjacent Infrahub mechanisms a reader may choose instead: a full migration (linked, with the three signs), a schedule with branch review (linked to the schedule guide), `source`/`owner`/`protect` settings of the Infrahub adapter (new link, see below).
- Domain lifecycle of a sync of a model: create, update, delete, match, empty values, plan review, schedule.
  - create: a source record without a node creates one. update: overwrite of mapped fields only. delete: listed, never applied (`adapters/infrahub.py:1997-2003`, `docs/docs/mapping/write-a-configuration.mdx:81-83`). match: by the mapping's identifiers (`docs/docs/mapping/map-data.mdx:36-42`). review: `runs plan --detail` shows who last changed each value an update replaces (`cli.py:1774-1790`, `plan/last_changes.py`; Infrahub 1.7.0 or later, `adapters/infrahub.py:915`).
- Answer to the open question (does a sync change attributes that its mapping does not name): no, for an Infrahub destination.
  - `adapters/infrahub.py:1961-1965`: "The payload is authoritative for the mapped fields it carries and touches no unmapped destination field."
  - The payload is the identity keys plus the mapped attributes (`plan/derive.py:821-852`).
  - The write is an upsert keyed by the recorded destination id (`adapters/infrahub.py:1925-1932`).
  - Tests: `tests/adapters/test_infrahub_planned_write.py:628` (`comment` not written), `tests/plan/test_apply_conformance.py:598-619` (the upsert names only the mapped fields and the key, also for an unmapped optional relationship).
  - Consequence for the page: ownership can be split by attribute inside one model; an attribute or relationship that the mapping does not name can be edited in Infrahub. The earlier rounds' sentence "mapping only the owned data does not protect other attributes" is false for updates.
  - Limits that stay: a node of a mapped model that exists only in Infrahub is listed in the plan as a deletion (never applied) (`plan/derive.py:939-946`, kinds are the mapped kinds, `potenda/__init__.py:1162`). Deletes are listed only when both sides were read in full (`potenda/__init__.py:1159`).
- Gap list.
  - Sourceable and added: the answer above; the plan view of who last changed a value; the identifier as the matching rule; the Infrahub adapter settings `source`, `owner`, `protect` as the way to record which values a sync wrote (`docs/docs/integrations/infrahub.mdx:85-87,120`).
  - Not sourceable, stays a question: how teams usually split ownership and which way is most common (plan line 2345, input needed from Benoit). Not written as fact.
  - Not sourceable, not written: whether registration keeps comments in the configuration (plan line 2402): the page does not say it.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Step 3 gate (outline)

- Scope (0): the change asked for is the open question plus verification (about 6 lines changed); the fuller rework adds the plan-review sentence, matching rule and table fixes (about 15 lines). Recommendation: the fuller rework, because the answer to the open question changes the table row for new data and the sentence on edits, and the row 3 wording contradicts the section below it. Page stays 55 to 70 lines.
- Placement (1): unchanged. Guides section, `guides/netbox-nautobot-side-by-side.mdx`, how-to and explanation, sidebar.ts line 99 (navigation map: satellite repo content stays in the Sync docs).
- Pattern (2): single page, comparison-style table of three ways (the model page `groups/overview.mdx`); numbered steps stay because the four steps depend on each other (`steps-vs-sections.md`).
- Why-layer (4): sourced, plan lines 2355-2361; nothing reasoned.
- Pull request scope (6): this page only. Left out on purpose: schedule and cadence (`keep-in-sync.mdx`), mapping examples (`map-netbox-nautobot-data.mdx`), first-sync tutorials, the plan command.

Sections after the draft:

1. Opening: the situations that lead to running both systems (each with source), and what the sync does for them. Source: plan 2355-2361.
2. Two rules: one way (role `source`), and overwrite of the mapped fields of a matching node, with the matching rule. Source: adapter declarations; `plan/derive.py`; `map-data.mdx:38`.
3. Decide which system owns each model: table of three ways, with what the mapping holds in each. Then: what a sync leaves alone (unmapped attributes, relationships, models; nodes only in Infrahub), with the sources above. Then how to find edits a sync would replace (plan detail), and how to record which values a sync wrote (`source`, `owner`).
4. Schema differences to expect: racks, cable tracing. Source: `netbox-feature-equivalents.mdx`.
5. Set up the sync: four steps.
6. Move to a full migration: three signs.
7. Related pages.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.

## Draft-phase and ship-phase rules read

`02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `02-workflow/step-6-build-verify.md`, `step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `step-11-lint-commit-push.md`.
