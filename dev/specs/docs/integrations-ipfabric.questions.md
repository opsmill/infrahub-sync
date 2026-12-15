# Open questions: IP Fabric adapter page

New in this pass (the others are already on the open-questions page):

1. The adapter's error message says "registered package settings" (`adapters/ipfabricsync/infrahub_sync_ipfabricsync/adapter.py`:53 and its test). The vocabulary now says "sync configuration". The page quotes the message as the adapter prints it. Should the adapter message change, and the page with it?
2. Does `IPF_TIMEOUT` on a sync worker change the request timeout of a registered sync? The library reads it (`ipfabric` 8.2.0 `auth.py`:208-229) and the adapter does not pin it. TODO in the page.
3. Is `opsmill/infrahub-sync-adapters` public at release, and does the tag `ipfabricsync/v1.0.1` exist by then? Today the repository is private and has no tags. (Extends the tag question already on the open-questions page.)
4. Private certificate authority: reading `niquests` 3.21.3 `sessions.py`:1748-1757, the library's session reads `REQUESTS_CA_BUNDLE` when `verify` is `True`, and `ipfabric` does not change `trust_env`; no test covers it. Already on the open-questions page; this is added evidence only.
