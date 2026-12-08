Removed the NetBox adapter module and its declaration from the Sync package, and `pynetbox` from the `service` extra and the Sync image. The NetBox adapter is now only the adapter project `adapters/netbox/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source and which requires `pynetbox`. What changes for a deployment:

- A NetBox configuration can be registered only when the Sync API holds an active version of the NetBox adapter. Without one, registration is refused with the finding `missing-adapter`. This also applies to `infrahub-sync demo prepare netbox`, which registers the `from-netbox` configuration.
- A run of a NetBox configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` reads the declaration of `netbox` from the Sync API, which needs an active `netbox` version.
