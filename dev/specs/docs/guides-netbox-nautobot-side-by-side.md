# Outline: Run Infrahub alongside NetBox or Nautobot (`docs/docs/guides/netbox-nautobot-side-by-side.mdx`)

Plan entry: plan.txt line 2349 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/rewrite-integrations`.

## Decision

- Kind of work: reorganizing an existing page into a guide for one situation. Scope chosen: the fuller rework (title change from "Use NetBox or Nautobot with Infrahub" to the plan title, one statement of the overwrite rule instead of three, a table for the three ways to split ownership, no configuration advice and no commands).
- Model: `groups/overview.mdx` in the Infrahub documentation (concept, then a table with a "Use when" column). Pattern: guide.
- What the research changed:
  - The NetBox and Nautobot adapters declare the role `source` only (`tests/fixtures/maintained_adapters/netbox/infrahub-sync-adapter.json`, `.../nautobot/...`), so "one way, into Infrahub" is sourced to the declarations and not to the old page.
  - `diffsync_flags` (old lines 34 and 38) is removed from the explanation. `SKIP_UNMATCHED_DST` is always in effect (`infrahub_sync/__init__.py:257-275`), so no flag changes what the ownership rule does.
  - The old page told the reader that Nautobot examples are `config.yml` files that must be converted. The repository now holds `examples/nautobot_to_infrahub/sync-configuration.yml` (Nautobot 2.x, converted); the Nautobot adapter reads Nautobot 2.x only (`docs/docs/integrations/nautobot.mdx`, line 5). The `nautobot-v1_to_infrahub` and `nautobot-v2_to_infrahub` folders hold `config.yml` files only.
  - The old page told the reader to record the ownership decision in comments of the configuration. Whether registration keeps comments is not known (plan line 2402), so the page does not say it.
  - "Create a sync project" no longer exists; the page links "Write a sync configuration".

## Reader and situation

- Reader: a person on a team that uses NetBox or Nautobot and has started to use Infrahub, or evaluates it on production data, and keeps NetBox or Nautobot running.
- Reader question: how do I run Infrahub and NetBox or Nautobot at the same time, and decide which system holds which data?
- Why-layer (sourced): one team is ready for Infrahub while other teams, scripts or pipelines still read NetBox or Nautobot, or the team relies on features Infrahub lacks, such as rack elevation and cable tracing. Without a sync, each script queries both systems and reconciles them. Sources: old page lines 19-30; NetBox discovery brief "Customer Use Cases" and "How It Works Now / Problems"; capabilities page ("some teams run both tools in production permanently"). The brief and the capabilities page are cited from the plan text.

## Sections

1. Opening: running both systems is a normal stage; the situations that lead to it; the two rules (one way, overwrite) said once.
2. Decide which system owns each model: a table of the three ways with a "Use when" column.
3. Schema differences to expect: racks and cable tracing, with the current options; link to the equivalents guide.
4. Set it up: four steps with links (choose, map, plan, schedule).
5. When to move to a full migration: three signs.
6. Related pages.

## Left out on purpose

- Scheduling and cadence: `guides/keep-in-sync.mdx`.
- Mapping examples: `guides/map-netbox-nautobot-data.mdx`.
- First-sync tutorials: `get-started/first-sync.mdx`.
- The `plan` command: `plan-and-apply/create-review-apply.mdx`.

## Length

Plan: 50 to 75 lines, no sync configuration and no commands.
