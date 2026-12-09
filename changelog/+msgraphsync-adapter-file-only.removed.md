Removed the Microsoft Graph adapter module (`msgraphsync`) from the Sync package. The Sync package never held a declaration of this adapter, and `pyproject.toml` never named `msgraph-sdk` or `azure-identity`. The Microsoft Graph adapter is now only the adapter project `adapters/msgraphsync/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source and which requires both clients. What changes for a deployment:

- Installing `msgraph-sdk` and `azure-identity` next to Sync no longer gives an adapter named `msgraphsync`. A run loads the installed version of the adapter.
- A Microsoft Graph configuration can be registered only when the Sync API holds an installed version of the Microsoft Graph adapter, as before.
- A run of a Microsoft Graph configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` of a v2 configuration whose source is `msgraphsync` needs the Sync API, with an installed version of the Microsoft Graph adapter.
- The log lines of the adapter name the logger `infrahub_sync_msgraphsync.adapter` instead of `infrahub_sync.adapters.msgraphsync`.
