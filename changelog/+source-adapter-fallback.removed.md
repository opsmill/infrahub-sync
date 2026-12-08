Sync loads `infrahub` from its own package. For every other source, the worker loads the installed active version of the adapter. Installing a Python distribution alongside the worker no longer makes its adapter available to registered runs.

- Registration of a configuration or a new configuration version requires an active version of its source adapter. Without one, registration reports `missing-adapter`.
- A run whose source has no active version fails with `adapter-not-installed`. An Adapter Manager or an administrator can install a version with `infrahub-sync adapters install`.
