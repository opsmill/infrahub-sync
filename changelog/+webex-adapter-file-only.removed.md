Removed the Webex adapter module (`webex`) and its client module (`webex_client`) from the Sync package. The Sync package never held a declaration of this adapter. The Webex adapter is now only the adapter project `adapters/webex/` of `opsmill/infrahub-sync-adapters`, which an Adapter Manager or an administrator installs from an adapter source. It subclasses the generic REST API adapter of that repository. The adapter has no vendor client, so no requirement leaves the Sync package. What changes for a deployment:

- Importing `infrahub_sync.adapters.webex` no longer works. A run loads the installed version of the adapter.
- A Webex configuration can be registered only when the Sync API holds an installed version of the Webex adapter, as before.
- A run of a Webex configuration loads the active version of the adapter. While the adapter has no active version, its runs are refused with `adapter-not-installed`.
- `infrahub-sync configs convert` of a v2 configuration whose source is `webex` needs the Sync API, with an installed version of the Webex adapter.
- The log lines of the adapter name the loggers `infrahub_sync_webex.adapter` and `infrahub_sync_webex.client` instead of `infrahub_sync.adapters.webex` and `infrahub_sync.adapters.webex_client`.
