Removed the Microsoft Graph adapter module (`msgraphsync`) from the Sync package. The Sync package never held a declaration of this adapter, and `pyproject.toml` never named `msgraph-sdk` or `azure-identity`. The Microsoft Graph adapter is now only the adapter file built from `adapters/msgraphsync/`, which carries both clients. What changes for a deployment:

- Installing `msgraph-sdk` and `azure-identity` next to Sync no longer gives an adapter named `msgraphsync`. A run loads the adapter from its registered adapter file.
- A Microsoft Graph configuration can be registered only when the Sync API holds a registered version of the Microsoft Graph adapter file, as before.
- A run of a Microsoft Graph configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` of a v2 configuration whose source is `msgraphsync` needs the Sync API, with a registered version of the Microsoft Graph adapter file, or the adapter file given with `--adapter-file`.
- The log lines of the adapter name the logger `infrahub_sync_msgraphsync.adapter` instead of `infrahub_sync.adapters.msgraphsync`.
