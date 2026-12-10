# Outline: Write a sync configuration (`docs/docs/mapping/write-a-configuration.mdx`)

Plan entry: plan.txt line 1364 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/rewrite-integrations`.

## Decision

- Kind of work: reorganizing an existing page, rewritten as a how-to. Scope chosen: the fuller rework. The old page repeated the credential rules of the credentials page, carried a section on the removed credential format, and ended with a 40-line example schema that `mapping/prepare-the-schema.mdx` already holds.
- Model: `objects/load-from-yaml.mdx` in the Infrahub documentation (a declarative YAML file, shown whole first, then part by part). Pattern: single how-to page.
- What the research changed:
  - The old page says "a registered run can write only to Infrahub, so `destination.name` is `infrahub`". The code allows any adapter whose declaration has the role `destination` (`infrahub_sync/configuration/capabilities.py:81-128` and the finding `adapter-role-mismatch`), and Peering Manager can be a destination (`tests/fixtures/declarations/peeringmanager-destination.json`). The page says so and links the Peering Manager page.
  - `SKIP_UNMATCHED_DST` is always in effect (`infrahub_sync/__init__.py:257-275`). The old table row "changes nothing" is replaced by one sentence.
  - The two mistakes that registration accepts: identifiers that are not unique under the kind's uniqueness constraint (plan problem), and a Dropdown value outside the choices. The code reports a literal `static` value at validation against a branch (`destination-dropdown-value-not-in-choices`, `infrahub_sync/configuration/schema_validation.py:292-321`) and a value from a source record in the plan (`dropdown_value_not_in_choices`, `infrahub_sync/plan/problems.py:71,458-490`). The old page said validation reports the second; it reports only the first.
  - Plan approval is removed (#471); the page does not name approval.
  - `SKIP_MODIFIED` is not mentioned (open question 18 in the plan).

## Reader and situation

- Reader: a person who chose an adapter, stored the credentials and prepared the Infrahub schema, and now writes the file for one sync.
- Reader question: how do I write a sync configuration for my source system and Infrahub?
- Why-layer (sourced): V2 `config.yml` files do not work in 3.0, and a tester spent about 30 minutes on his V2 data because the documentation did not say so (roadmap discussion of 8 December 2026, plan line 1370). The page states that the file must be converted or started again.

## Sections

1. Opening: what the file holds, that a sync reads the registered copy, and that a V2 `config.yml` is converted with `configs convert`. Sources: old page line 5; `reference/cli.mdx` "configs convert"; `mapping/register-and-validate.mdx` "Convert a config.yml file".
2. The complete sync configuration: the Nautobot example to two kinds, unchanged except for the new destination wording.
3. What the file holds: the top-level keys and the keys of `configuration`.
4. Source and destination: `name`, `url` reachable from the worker, `credential`; destination adapters.
5. Credentials (anchor kept): the block names a stored credential; link to the credentials page; no repeated rules.
6. Write order.
7. Creates, updates, and deletes (anchor kept).
8. Two mistakes that registration accepts.
9. Check and register: link to the next pages and to the schema page that holds the example schema.

## Left out on purpose

- Mapping fields, identifiers and relationships: `mapping/map-data.mdx`.
- Registration: `mapping/register-and-validate.mdx`. Every key: `reference/config.mdx`.
- The example schema: `mapping/prepare-the-schema.mdx` holds the same two kinds.
- The earlier credential format: removed (plan line 1413).

## Length

Plan: 100 to 150 lines, one complete example, no output.
