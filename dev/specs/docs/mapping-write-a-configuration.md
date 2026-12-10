# Outline: Write a sync configuration (`docs/docs/mapping/write-a-configuration.mdx`)

Plan entry: plan.txt line 1364 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/page-mapping-write-a-configuration`.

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

## Gate summaries (round 3; the user is not available, so each gate is written here and the work continues)

- Start gate: reorganizing an existing page, kept as a how-to; no new outline needed, the earlier one stands with the changes below. Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`. Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar, no redirects mechanism, default branch `main`, base `docs/v3-sidebar-sections`. Step 5 and Step 7 do not apply: no sidebar entry or URL changes.
- Research gate (audit and comparable docs): the page was read whole; inbound anchors `#creates-updates-and-deletes` (reference/config.mdx:112) and `#write-order` (integrations/peering-manager.mdx:159) are kept. Comparable: the Airbyte and Meltano connection pages describe source, destination and stream selection; the page already follows that order. Lifecycle check: create, update, delete, validate, register, new version are all covered or linked. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read: `02-workflow/step-2.5-spec-review.md` (the plan entry is the approved structure and was checked against the page in the first round), `03-patterns/section-wide-migration.md` (one page).
- Findings from the code check that changed the page: (1) the file accepts two more top-level keys, `configuration_metadata` and `omissions` (`configuration/models.py` 659-663); the page said two. (2) The plan lists deletes when the destination was read in full, not the source (`plan/derive.py` 892-930). (3) The `DcimDevice` uniqueness example could not be verified; it now uses `TestingDevice`, unique by `name` in `prepare-the-schema.mdx`, and names the problem types `duplicate_source_identity` and `destination_identity_collision` (`plan/problems.py` 74-80). (4) The link text "Sync instance configuration" did not match the page title "Sync configuration reference". (5) The Nautobot `status` sentence repeated a requirement that the adapter page owns; it is now a pointer. (6) `settings.branch` was missing; added with a link. (7) The claim that every kind in `order` needs a `schema_mapping` entry is not backed by any check in the code; it is now a TODO.
- Plan outline gate: sections unchanged from the list above; the plan's statement that validation against a branch reports `dropdown_value_not_in_choices` is wrong for source values (see the Decision section); the page follows the code. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md` (the page is a how-to, not an overview; read for the why-layer, which is the V2 conversion sentence in the opening).
- Draft gate rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`. The page uses sections, not numbered steps, for the independent parts, and numbered steps only for the last section where the order is a dependency.
- Build and ship rules read: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (no sidebar or URL change).
- Added MissingMappedKindError sentence (runtime_schema/errors.py:127), from the Mapping overview agent. Release per adapter for non-Infrahub destinations: not known; TODO kept on the Peering Manager page.
