# Open questions: reference group

- Where do the 3.0 agent skills `infrahub-sync-configuration` and `infrahub-sync-deployment` live, and who updates them? The only copy is revision `50a37242` (2 October 2026), which names the removed wrapper. Source: plan.txt line 3628; `docs/docs/automate/ai-agent.mdx` (TODO).
- Should readers use the top-level keys `configuration_metadata` and `omissions`? Source: `infrahub_sync/configuration/models.py` lines 659 and 663; `docs/docs/reference/config.mdx` (TODO).
- What does each DiffSync flag other than `SKIP_UNMATCHED_SRC` and `SKIP_UNMATCHED_DST` do in 3.0, and is `SKIP_MODIFIED` supported (plan open question 18)? Source: `infrahub_sync/configuration/models.py` line 545; plan.txt line 3798.
- Is `incremental` listed for readers or hidden? It is accepted and not used by the service. Source: `docs/docs/reference/incremental-extraction.mdx` lines 16 to 26; plan.txt line 3797. The page lists it as "accepted, and not used".
- What does the planned "Transform and enrich source records during mapping" (INFP-654) add to the Jinja transforms? Source: plan.txt line 3847 (open question 10); `docs/docs/reference/schema-mapping.mdx` (TODO).
- Can the method tables of the Python client reference and the route list of the HTTP API reference be generated, as `invoke docs.generate` generates the CLI reference? Source: plan.txt lines 3696 and 3743 (open question 17); `tasks/docs.py` lines 13 to 44.
- Are the HTTP error codes a stable contract that callers can act on? No source says so; `durable-product-records.mdx` line 49 says so only for validation findings. Source: plan.txt line 3573.
- Which of the accounts and roles may call each Python client method? The Python client reference points to the route entries. Source: `infrahub_sync/client/client.py` docstrings state "Administrator only" for adapter sources and removal only.
- Moving `reference/durable-product-records.mdx`, `reference/incremental-extraction.mdx` and `reference/cache-layout.mdx` to the contributor documentation: not done in this group (see the report). Source: plan.txt line 275.
