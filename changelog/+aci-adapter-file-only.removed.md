Removed the Cisco ACI adapter module and its declaration from the Sync package. The ACI adapter is now only the adapter project `adapters/aci/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source. The adapter has no vendor client, so no requirement leaves the Sync package, and the installed version holds the adapter alone. What changes for a deployment:

- An ACI configuration can be registered only when the Sync API holds an installed version of the ACI adapter. Without one, registration is refused with the finding `missing-adapter`.
- A run of an ACI configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` reads the declaration of `aci` from the Sync API, which needs an installed `aci` version.
