# Checks: Sync from a system with a REST API and no adapter

Page: `docs/docs/guides/rest-api-without-adapter.mdx`, second pass. Prose sentences only; code blocks, TODO comments and tables of commands excluded.

## Subject walk (44 sentences, 4 rewritten)

1 you (imperative) / check, describe; 2 you / create, review, apply; 3 the system / needs; 4 the adapter / sends; 5 it / follows no link, sends no parameter; 6 the adapter / reads; 7 the API / returns; 8 the API / accepts; 9 each record / has; 10 an API / gives; 11 you (imperative) / send, compare; 12 this request / uses; 13 you (imperative, "see"); 14 the system / needs; 15 the API / is not REST; 16 the API / needs; 17 the API / returns; 18 the records / need; 19 you (imperative, "see Build an adapter"); 20 an Adapter Manager or an administrator / installs; 21 an administrator / has recorded; 22 you (imperative) / replace; 23 the fields / depend; 24 a Credential Manager or an administrator / creates; 25 the command / asks; 26 you / load; 27 the example / writes (a kind: "writes to" a kind; the example below names the kinds, kept as a description of the mapping); 28 you (imperative) / see; 29 you / consider; 30 an API / answers; 31 each record / has; 32 you / save; 33 the sync / writes (rewritten from "It writes", where the sync configuration was the subject); 34 you / set; 35 each setting and the place / are described; 36 a Configuration Manager or an administrator / checks, registers; 37 you / create, review, apply; 38 the first plan / is the check; 39 you / look; 40 the `source_read` line / shows (rewritten from "lists"); 41 the API / returns; 42 a filter or a record / lowers; 43 the plan / fails; 44 a record / has.

Rewritten (4): "Build an adapter describes how..." (page as actor) now "To write one ... see Build an adapter"; "It writes a node" (sync configuration as actor) now "With it, the sync writes"; "lists fewer nodes" (a line as actor) now "shows"; "Recover a failed sync shows how to read" now "To read the failure, see".

## Verb walk (11 verbs and expressions listed, 0 replaced)

follows no link (literal, kept); gives the sync only the first page (kept); splits its records into pages (kept); reads (product verb, kept); records (a repository recorded as an adapter source: the Infrahub term "record an adapter source", kept); holds (kept: "the kinds your mapping writes to" uses "writes to"); looks for two signs (kept: read the output); lowers (literal, kept); removed (a filter removes records: kept, now out of the page); fails (literal); links (a device to its site: kept).

## Naturalness read

Read through once. The page moves from the decision to the steps; the "Prepare" steps are numbered because the adapter must be installed before a sync configuration can name it. Two sections open with an instruction ("Consider an API...") and one with a condition; not made uniform.

## Corrections ledger

No corrections in this session.

## Fact checks added in this pass

- One `GET` per mapping, no pagination, no params: adapter.py `list_records` (origin/main) and `rest_api_client.py:105`.
- A top-level array fails: adapter.py `response_data.get(...)` on a list; reported as `internal_error` (earlier-round fact).
- A record with no `id`: `derive_identifier_key` raises; `load_record` wraps any other exception in `RecordLoadError` (`infrahub_sync/__init__.py:887-888`), failure type `record_load_failed` (`failure_cause.py:449`).
- `source_read ... nodes=Kind:n` counts nodes in the adapter store: `potenda/__init__.py:537-553`, `cli.py:1650`.
- Roles: administrator records a source and installs with Adapter Manager (earlier-round facts); Configuration Manager or administrator for `configs check` and `register`.
- `sync-configuration.yml` example parses: `parse_sync_configuration` over the YAML block, checksum computed.
