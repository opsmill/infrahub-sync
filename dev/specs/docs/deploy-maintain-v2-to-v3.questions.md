# Questions: Move from V2 to V3

Already in the Notion list (not asked again): do people convert their projects themselves or does Infrahub Sync convert them; the web interface warning; 3.0 or 3.1; removing "Wrapper equivalents".

Answered by the code in this round:

- Can V2 projects that write to Peering Manager convert? Yes, when the active version of the `peeringmanager` adapter declares the role `destination` (1.2.0 and later in `opsmill/infrahub-sync-adapters` `main`).
- Does the web interface warn? It refuses a dropped V2 file with a message that names `configs convert` (`frontend/src/features/configurations/configuration-review.ts` 26-27).

New:

- The `store` block: the page now says the command drops it. The plan said it is refused. Confirm that dropping is the intended 3.0 behavior (the report lists it under `Dropped`).
- The command refuses a custom `adapter:` with the text "custom adapters are not available in this release (INFP-654, planned for 3.0)". A reader sees a ticket ID in the CLI. A maintainer can change the text in `conversion.py` line 305 and the `adapters_path` reason on line 316.
