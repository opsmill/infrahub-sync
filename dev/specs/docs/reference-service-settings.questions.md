# Questions: Service settings

1. Does the Helm chart ship with 3.0, so that each table gets a Helm value column? Already in the Notion questions page; the mapping is in the outline. Who can supply it: the maintainers of the chart.
2. Which other `INFRAHUB_*` variables of the Infrahub SDK does the worker support (for example for retries and proxies)? The adapter passes only some fields explicitly (`adapters/infrahub.py`, `infrahub_sdk_config`), and the SDK reads the others from the environment. The page lists the two that the code names and keeps a TODO. Who can supply it: the maintainers.
3. Should the two liveness settings name their variable in the start-up message? Today `INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` and `PREFECT_WORKER_QUERY_SECONDS` give only `service liveness settings are invalid` (`liveness.py` 150-168), unlike every other setting. This is a code question.
