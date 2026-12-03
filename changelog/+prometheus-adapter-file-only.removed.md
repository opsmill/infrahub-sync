Removed the Prometheus adapter module and its declaration from the Sync package, and the requirement of `prometheus-client` from the `service` extra. The Prometheus adapter is now only the adapter file built from `adapters/prometheus/`. Prefect still requires `prometheus-client`, so the `service` extra and the Sync image still install it, and the Prometheus adapter file does not carry it. What changes for a deployment:

- A Prometheus configuration can be registered only when the Sync API holds a registered version of the Prometheus adapter file. Without one, registration is refused with the finding `missing-adapter`.
- A run of a Prometheus configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` reads the declaration of `prometheus` from the Sync API, which needs a registered `prometheus` version, or from an adapter file passed with `--adapter-file`.
