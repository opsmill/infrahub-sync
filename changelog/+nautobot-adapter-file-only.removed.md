Removed the Nautobot adapter module and its declaration from the Sync package, and `pynautobot` from the `service` extra and the Sync image. The Nautobot adapter is now only the adapter project `adapters/nautobot/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source and which requires `pynautobot`. What changes for a deployment:

- A Nautobot configuration can be registered only when the Sync API holds an installed version of the Nautobot adapter. Without one, registration is refused with the finding `missing-adapter`.
- A run of a Nautobot configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` reads the declaration of `nautobot` from the Sync API, which needs an installed `nautobot` version.
