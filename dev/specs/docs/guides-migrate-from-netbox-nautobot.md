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
