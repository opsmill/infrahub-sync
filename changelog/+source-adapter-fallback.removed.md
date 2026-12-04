Sync loads `infrahub` and `genericrestapi` from its own package. For every other source, the worker loads the active adapter file from the Sync API. Installing a Python distribution alongside the worker no longer makes its adapter available to registered runs.

- Registration of a configuration or a new configuration version requires an active version of its file-backed source adapter. Without one, registration reports `missing-adapter`.
- A run whose file-backed source has no active version fails with `adapter-not-installed`. The start-up log and health check count these configurations. An administrator can install a version with `infrahub-sync adapters install`.
