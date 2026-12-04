Removed the Cisco ACI adapter module and its declaration from the Sync package. The ACI adapter is now only the adapter file built from `adapters/aci/`. The adapter has no vendor client, so no requirement leaves the Sync package, and the adapter file holds the adapter alone. What changes for a deployment:

- An ACI configuration can be registered only when the Sync API holds a registered version of the ACI adapter file. Without one, registration is refused with the finding `missing-adapter`.
- A run of an ACI configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` reads the declaration of `aci` from the Sync API, which needs a registered `aci` version, or from an adapter file passed with `--adapter-file`.
