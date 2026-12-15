# Questions: Read logs

Already in the Notion questions page (not re-asked): log forwarding described as built; Kubernetes flow-run retention; Kubernetes service logs; SYNC-82.

New:

1. What is the exact format of a worker's lines during a sync in the container log (Prefect's console format with the `infrahub_sync... |` prefix)? The plan said all Infrahub Sync lines use `LEVEL | infrahub-sync | event`; the code shows that only lines outside a flow run do (`log.py` 36-63). Maintainers of Infrahub Sync can supply it.
2. The HTTP reference (`reference/sync-http-api.mdx`, "Read a run's log") lists four stages for `stage`; the code accepts five, including `resume` (`client/models.py` 88). Which is intended?
