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

## Round 2 gate

Rules read: SKILL.md rules not re-read in this round (page already revised); checked against the adapters repository on `origin/main`: roles of ten adapters match the table. The `djangorestapi` directory is a base library for Peering Manager, not an adapter a reader names, so it is not in the table.
