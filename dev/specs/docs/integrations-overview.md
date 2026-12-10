# Outline: Choose an adapter (`docs/docs/integrations/overview.mdx`)

Plan entry: plan.txt line 966 (the Notion connector is unavailable, so the plan text is the source). Branch: `docs/rewrite-integrations`.

## Decision

- Kind of work: reorganizing an existing page, rewritten as an overview and comparison page. Scope chosen: the fuller rework. The old page had a loose list of "common cases" for the Generic REST API adapter that the adapter cannot read, and a long schema-loading procedure that the plan places on "Prepare the Infrahub schema".
- Model: `objects/create-objects.mdx` in the Infrahub documentation (compare, then say when each fits). Pattern: comparison page. The options number eleven, so the page groups them by what they read: systems of record, discovery tools and monitoring, other sources, and Infrahub itself. The table carries the same columns for every adapter. See rule `03-patterns/comparison-page.md`: a table is used because each cell is short and factual.
- What the research changed:
  - The plan counts nine adapters with a declaration and says Webex and Microsoft Graph are refused. The code at the branch head has declarations for both (`tests/fixtures/maintained_adapters/webex/infrahub-sync-adapter.json`, `.../msgraphsync/...`), and their pages exist, so the table lists all eleven adapters.
  - Peering Manager can be a destination (#479): `tests/fixtures/declarations/peeringmanager-destination.json` declares the roles `source` and `destination`. The roles of every adapter come from the declarations; only `infrahub` declares `destination` in the built-in file (`infrahub_sync/adapters/infrahub.adapter.json`).
  - Adapters install from `opsmill/infrahub-sync-adapters` with tags `<adapter>/v<version>` (`docs/docs/integrations/genericrestapi.mdx` install command; `deploy/install/adapters.mdx`). Only the Infrahub adapter is part of Infrahub Sync.
  - The Generic REST API adapter reads one response for each mapping entry and follows no link to a next page (`integrations/genericrestapi.mdx`, "What the adapter reads, and when to use it"). The old list of ServiceNow, Infoblox and similar systems is dropped, because no source says whether those systems split their responses into pages.
  - A custom adapter is a project in a Git repository, installed by an Adapter Manager or an administrator (`automate/build-an-adapter.mdx`), so the plan's statement that a team adds an adapter to the repository and that local adapters serve development only is replaced by this.

## Reader and situation

- Reader: a person who installed Infrahub Sync or is evaluating it, has a system whose data they want in Infrahub, and has not written a sync configuration yet.
- Reader question: which adapter reads my system, what does it need, and what do I do when none does?
- Why-layer (sourced): a team with data in several systems would otherwise write and maintain one script per system, with its API, data model and authentication. Sources: messaging brief "Primary audience" and "4. Alternatives"; capabilities page "Map data between systems and connect more sources". The page states only the decision, not the script history.

## Sections

1. Opening: what an adapter is (reads one system, passes records to the mapping; a destination adapter writes the changes of a plan) and that a sync configuration has one source and one destination adapter. Source: old page lines 5, 13, 80; plan item 1 and 2.
2. How to choose: three questions in order (an adapter for the system exists; the Generic REST API adapter fits; otherwise build an adapter). Sources: old page lines 7-9; `genericrestapi.mdx` conditions.
3. Adapters table: eleven rows, columns: adapter and configuration name, what it reads, roles, fields of the stored credential. Sources: adapter pages, fixtures.
4. Adapters are installed: only Infrahub is included; tag convention; link to Install and manage adapters.
5. A system without an adapter: the Generic REST API adapter (three conditions, first page only, example mappings for PeeringDB, LibreNMS, Observium, Device42), and a custom adapter.
6. Write to a system other than Infrahub: Peering Manager, when the installed version declares the role `destination`; registration refuses a mismatch with `adapter-role-mismatch`. Source: `peering-manager.mdx` "Direction".
7. Credentials: one paragraph and a link.
8. Related pages with a sentence each, including the nine-plus adapter pages.

## Left out on purpose

- Loading an example schema: moved to `mapping/prepare-the-schema.mdx` ("Load the schema into the branch"); the link in `get-started/first-sync.mdx` now points there.
- Settings and example mapping of each adapter: the adapter pages.
- Which release lets each adapter write to its system: not known (see questions file).

## Length

Plan: 50 to 80 lines with one table. No commands and no configuration examples.

## Round 2: full process (gates written without user confirmation)

### Gate 0: triage
- Kind of work: a smaller update to an existing page (the page was rewritten in an earlier round; the approved plan has its entry). Route: Step 1, 2, 2.5 (the approved plan is the outline), 2.7, 3.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, no redirect needed (page path kept), base `docs/v3-sidebar-sections`. Pull requests: none; the coordinator merges.
- Missing input: none that blocks. Open: the situation sentence needs no owner input any more (see Gate 2.7).
- Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Gate 2: audit of the page
Sections today: opening (definition, one configuration per source system), How to choose (3 ordered questions), The adapters (11-row table), Install the adapter, Sync from a system with no adapter, Write to a system other than Infrahub, Related pages. Inbound anchors: `grep -rn "overview.mdx#"` finds none to this page. Weak points found:
1. The opening carried a TODO about a situation that the code supports; stale.
2. "the two most common source systems" is an unsourced claim.
3. Install section did not say that the maintained-adapter list is empty in this release, or that IP Fabric needs an extra package index.
4. Infrahub row did not say what the destination role does.
Not tutorial-shaped. Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Gate 2.5: plan as spec
The plan entry (lines 966-1010 of the plan) lists six points. Covered: 1 (what an adapter is), 2 (one source, one destination), 3 (table), 4 (Generic REST API, first page only, examples), 5 (no adapter: now install from Git and build your own, replacing the old "add to the repository" text), 6 (stored credential). Placement per navigation map: satellite repo docs, Integrations section, overview and comparison page. Rules read: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`

### Gate 2.7: comparable docs and code accuracy
Feature class: data sync, integration (Airbyte, Meltano). Read: Airbyte "Connectors" page and a connector page (`docs.airbyte.com/integrations`), Meltano "Plugins" concept page and "Plugin management" guide.
- Airbyte lists sources and destinations separately, shows a support level and a version for each connector, and links to a page for custom connectors. Adopted: the Roles column separates source from destination (exists). Not adopted: support level and version columns; nothing in the sources names a support level (question in the questions file), and versions change with each tag.
- Meltano separates plugins that are listed from plugins you add yourself, and asks users to contribute a working custom plugin. Adopted: the page already separates "adapter in the table" from "REST API without adapter" from "build your own". Contribution back is not documented in sources; question in the questions file.
Code accuracy pass (each against code at `origin/main` of `infrahub-sync-adapters` and this branch):
- Roles of ten adapters: `adapters/*/infrahub-sync-adapter.json` `roles`; only `peeringmanager` has `destination`. Infrahub: `infrahub_sync/adapters/infrahub.adapter.json`.
- Role mismatch finding: `infrahub_sync/configuration/validation.py:66,469`.
- Undeclared settings refused: `validation.py` `_accumulate_undeclared_settings`.
- Credential fields: `credential_fields` in each manifest (Generic REST API and Peering Manager: `token`, `x-auth-token`, `api-key`, `key` need `token`, `basic` needs `username` and `password`, `none` none; Prometheus: `bearer`, `basic`, `none`; IP Fabric, Slurp'it, Webex, Microsoft Graph map to `token`).
- Generic REST API: one `GET` per mapping entry and no next-page logic, `adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py:110-122`; `id` or first key ending `_id`, same file `:124-130`; `params` is not an allowed setting, so no query parameter.
- Maintained adapter list empty: `infrahub_sync/maintained_adapters.json`.
- IP Fabric extra index: `docs/docs/deploy/install/adapters.mdx` section "A library from another package index".
- Peering Manager adapter on `main` is version 1.2.0 and declares `destination`; no tag exists in the local clone, so the first released version is not known (TODO kept).
- Adjacent mechanisms a reader might confuse: none inside Infrahub; the closest is writing a sync configuration against the Generic REST API adapter versus building an adapter, which the page settles with the three conditions.
Domain lifecycle (adapter): list (table), install (Install section), remove and upgrade (linked to the install page), role (Roles column). Out of scope here, linked: remove and upgrade.
Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Gate 3: outline (scope)
Scope chosen (smaller update, about 10 lines changed): replace the stale TODO with a sourced sentence; replace the unsourced "most common"; add the empty maintained list and the IP Fabric index; clarify the Infrahub row. The fuller rework was not needed: the page has the five parts of the overview model (lead, situation in the opening and "How to choose", concepts, paths with distinguishing sentences, annotated links onward). Left out: support level and version columns (no source), contribution back (no source). Pull request: none.
Rules read: `02-workflow/step-3-outline.md`, `03-patterns/comparison-page.md`, `03-patterns/overview-page-content.md`, `01-principles/product-terminology.md`

### Gate 4 to 8: draft and build
Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`. Steps 5 and 7 skipped: no sidebar or URL change.

### Gate 9: audit
Passes: factual (Gate 2.7 list), placement (unchanged path), customer data (no names, addresses are example.com or none), voice failure modes, terminology (sync configuration, Credential Manager, Adapter Manager as in the vocabulary file), corrections ledger (none), overview content (five parts present), thin input (not thin: when-to-choose is in "How to choose"). Walks: see `integrations-overview.checks.md`.
Rules read: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`
Skipped: Step 10 body and Step 11 push and pull request (the coordinator merges).
