# Outline: Migrate from NetBox or Nautobot (`docs/docs/guides/migrate-from-netbox-nautobot.mdx`)

Plan entry: plan.txt line 2406 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/rewrite-integrations`.

## Decision

- Kind of work: reorganizing an existing page into a guide. Scope chosen: the fuller rework, from 281 lines to about 110. The old page held internal test notes, the V2 flags, the removed "format-2 plan" note, a long IP namespace section that `guides/map-netbox-nautobot-data.mdx` now covers, and the mapping reference.
- Model: `overview/next-steps.mdx` in the Infrahub documentation (numbered phases, each a short section that ends with a link). Pattern: guide.
- What the research changed:
  - IP namespaces: `guides/map-netbox-nautobot-data.mdx` ("Choose how IP namespaces are set") already covers the mapping choice and links this page's anchor `adopt-namespaces-in-an-infrahub-that-already-holds-imported-data`. Decision for the conflict in plan line 2458: the map page takes the choice of namespace mapping (old lines 111-117), and this page keeps a short section with the same heading for the edge case of changing the strategy after data was written (old lines 119-129), so the inbound link still resolves.
  - A plan lists a deletion only when the sync read the source and the destination in full, and an apply never applies a deletion (`infrahub_sync/__init__.py:257-275`; `dev/guidelines/documentation-vocabulary.md`, "Deletion"). The old checklist line "look for deletes" now says that the plan lists them and does not apply them.
  - `sync` asks the person to confirm the destination and the branch (`docs/docs/plan-and-apply/sync-without-review.mdx`, "Confirm the destination and the branch"); the old page did not say so.
  - `--branch` is missing from the old phase 3 command and is added. A version that declares `destination.settings.branch` wins over `--branch` (`mapping/register-and-validate.mdx`, "Choose the destination branch"), so the page links that section.
  - The old claim that Nautobot status fields are objects and NetBox status fields are strings is not sourced and is dropped. The differences that change a step are the adapter, the example file, that the Nautobot adapter reads Nautobot 2.x only, and that Nautobot 2.x sites are records of `dcim.locations` (`docs/docs/integrations/nautobot.mdx`, lines 5 and 119).
  - Test notes (the "format-2 plan", the mapping and schema-library revision, the qualifications link), the V2 settings `SKIP_UNMATCHED_DST` and `diffsync_flags`, and the link to the cache layout page are removed.

## Reader and situation

- Reader: a person on a team that decided to move its data from NetBox or Nautobot into Infrahub, who may plan to retire the old system on a fixed date.
- Reader question: how do I move my data into Infrahub without breaking what depends on it?
- Why-layer (sourced): the team holds years of data and special cases, and scripts, pipelines and dashboards read from the old system, so switching at one time is risky. The main risk the sources name is a partial migration that drops data without anyone noticing. Sources: capabilities page "Migrate from NetBox or Nautobot one step at a time"; legacy migration discovery brief "How It Works Now / Problems" 1 to 3; messaging brief "Alternatives, Rip and replace". The page states the situation without naming any customer.

## Sections

1. Opening: what a gradual migration is, why, and what stays running; the six phases as a list.
2. Phase 1, prepare the Infrahub schema (starting points; the schema need not mirror the source).
3. Phase 2, write the sync configuration (examples, identifiers cover a destination key, IP namespaces link).
4. Phase 3, load the first copy one model at a time (register, plan on a branch, review checklist, apply); the section on adopting namespaces.
5. Phase 4, run both systems on a schedule.
6. Phase 5, move each workflow, with a check that nothing was dropped.
7. Phase 6, retire the old system, or keep it for specific workflows.
8. What differs between NetBox and Nautobot.
9. Problems you can meet: slow first apply; custom fields.
10. Related pages.

## Left out on purpose

- What a saved plan applies and the left-out records: `plan-and-apply/create-review-apply.mdx`.
- IP namespace mapping, with the NetBox and Nautobot recipes: `guides/map-netbox-nautobot-data.mdx`.
- Write order and every key: `reference/config.mdx`.

## Length

Plan: 70 to 110 lines.

## Revision round (skill pass, branch docs/page-guides-migrate-from-netbox-nautobot)

Kind of work: reorganizing an existing guide (fuller rework kept). Route: plan entry (plan.txt 2406) as the agreed structure, so Step 2.5 applies; Step 3 scope unchanged.

### Gate: audit, spec review, comparable docs (Steps 2, 2.5, 2.7)
- Page read in full (83 lines). Neighbours read: side-by-side, keep-in-sync, map, feature-equivalents, create-review-apply, prepare-the-schema, netbox/nautobot adapter pages, schedules pages, infrahub adapter page.
- Findings and fixes (code in parentheses):
  - Phase 5 check "new plan shows nothing was dropped" was wrong for fields the mapping omits: models carry only mapped fields (`runtime_schema/models.py:123-141`, `generator/__init__.py:101-119`). Now three checks, one TODO kept.
  - Phase 5 never said when a model changes owner. A matched node is overwritten each sync (side-by-side page); a schedule keeps its version (`automated-syncs/manage-schedules.mdx` line 50); `configs version` exists (`cli.py:888`). Added step 4.
  - Identifiers are optional; key rule restated (`configuration/schema_validation.py:253-289`, `plan/keying.py:200-249`).
  - Branch must exist (`runtime_schema/worker.py:388,442`); apply refuses another branch (`plan/verify.py:449-515`); left-out records need confirmation (`cli.py:2397`).
  - Added "Before you start" (roles, adapter not in image, credentials) from adapter pages and vocabulary.
  - Commands removed from Phase 3: the Guides overview says commands stay on task pages, and those pages have the interface tabs.
  - Plan open question on tested versions: answered by link to adapter pages (NetBox 4.6.10, Nautobot 2.4.41 in `deploy/install/platforms-and-limits.mdx`).
  - First-apply bullet: each managed plan reads in full (`reference/incremental-extraction.mdx`, `execution.py:1223`); wait timeout leaves the run going (`create-review-apply.mdx` 467).
  - "Which workflow" TODO about opening situation resolved: the plan entry states it with sources.
- Kept TODOs: Phase 5 checks (reasoned), Phase 6 retirement, reference-to-removed-kind (new).
- Comparable docs (Airbyte/Meltano style migration guides): not benchmarked online in this run; the page's why-layer comes from the plan's cited sources.

Rules read since the last gate: all files in the Start, Research, Plan, Draft, Build and Ship rows for a reorganization except `03-patterns/section-wide-migration.md` (one page moves), `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md` (not an overview), `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no URL or sidebar change), `_checklist.md`.

### Gate: outline
Section list unchanged, plus "Before you start". Length 110 lines (plan: 70 to 110).
