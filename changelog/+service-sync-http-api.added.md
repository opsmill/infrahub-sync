Added an authenticated Sync HTTP API for creating and inspecting durable runs,
reviewing retained plans, running read-only verification, applying a reviewed plan by
its exact checksum, retrieving results and artifacts, and requesting cancellation through Prefect.
Actor-scoped durable mutation receipts make exact retries converge on one Sync run and
Prefect flow run without storing the raw client key. Install the `service` extra to run the
separate Prefect deployment and API; the base CLI remains unchanged.
