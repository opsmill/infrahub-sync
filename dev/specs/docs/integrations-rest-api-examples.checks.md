# Checks: Example mappings for the Generic REST API adapter

Page: `docs/docs/integrations/rest-api-examples.mdx`. Prose sentences only; the table is checked below. Round 2 (revision against code at the head of `docs/v3-sidebar-sections`).

## Subject walk (27 sentences, 1 rewritten)

1 PeeringDB, LibreNMS, Observium and Device42 / have no adapter; 2 the repository / holds an example; 3 the adapter / reads it; 4 the four / differ; 5 you / can start; 6 the situation above / is reasoned (TODO comment, not shipped prose); 7 the adapter / is a source only; 8 PeeringDB / is a database; 9 writing / is not supported; 10 four settings / change; 11 a Credential Manager or an administrator / creates; 12 `url` / is the address; 13 PeeringDB / answers requests without a key; 14 you / set `auth_method: none` (imperative) and name no credential; 15 registration / refuses (rewritten from "validation refuses" to match the adapter page, which says registration refuses with `credential-not-used`); 16 the default of `api_endpoint` / is; 17 you / use this source block; 18 the sync configuration / keeps the networks (the file filters; a configuration holds a filter that keeps); 19 the `InfraDevice` mapping / keeps devices; 20 the mappings / keep devices; 21 the example / expects nodes to exist; 22 the adapter / reads only the first page; 23 a system / gives the sync part of the records; 24 you / see the limits; 25 the examples / are `config.yml` files; 26 registration / refuses them; 27 you / convert and replace.

## Verb walk (9 verbs and expressions listed, 0 replaced)

1 start from (kept: begin with a file); 2 differ (kept); 3 maps (the product's verb for data to kinds); 4 keeps (a filter retains records; kept, matches the adapter page's use for filters); 5 refuses (registration refuses: the product's verb on the adapter page); 6 converts; 7 names a credential (kept); 8 gives the sync only part (kept); 9 answers requests (an API responds; kept).

## Table pass

Headers are setting names in code format, the system name, and "Fields of the credential". Cells are read from `examples/*/config.yml` and from `infrahub-sync-adapters` `adapters/genericrestapi/infrahub-sync-adapter.json` (credential fields by `auth_method`); "not set" means the example sets no `response_key_pattern`.

## Facts checked against code (round 2)

- Source only: manifest `roles: ["source"]` at `origin/main` of `opsmill/infrahub-sync-adapters`, version 1.1.0.
- First page only: `adapter.py` `list_records` sends one `GET` per mapping entry and `_extract_objects_from_response` follows no next link.
- Default `api_endpoint` `/api/v0`: `adapter.py` line 71.
- `credential-not-used`: `infrahub_sync/configuration/validation.py` `_accumulate_unused_credential`.
- Example files read in full: `examples/{librenms,observium,device42,peeringdb}_to_infrahub/config.yml`, `examples/genericrestapi_to_infrahub/sync-configuration.yml`. The Device42 file holds a demo host and guest password; neither is copied.
- Anchors `#configuration-parameters`, `#limits`, `#example-sync-configuration` exist on `genericrestapi.mdx`; `#convert-a-configyml-file` exists on `register-and-validate.mdx`.

## Naturalness read

Read through once. The page is a table, lists and a source block, which is the shape of a reference.

## Corrections ledger

No corrections in this session.
