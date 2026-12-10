# Open questions: the Slurp'it adapter page

New in the second round. Earlier questions are in the outline and in the
[open questions page](https://app.notion.com/p/431228b83025818b8433e058f7561c5f).

1. Are the planning slugs (`routing-table`, `interfaces`, `hardware-info`, `software-versions`, `vlans`)
   and their column names the same in every Slurp'it installation, or does each team set them? Not
   answered by the code, which only looks a planning up by slug. Asked of the adapter owner.
2. Does the sync worker trust a Slurp'it server whose certificate a private certificate authority signed?
   The SDK uses `httpx`, which reads `SSL_CERT_FILE`, and Sync sets that variable, but no sync has been
   run against such a server. Asked of the adapter owner.
3. Does the page of a run in the web interface show the log of the worker, where the messages of the
   adapter are? Asked of the Sync maintainers.
4. Which tag name will the first release of `slurpitsync` use, and when does `opsmill/infrahub-sync-adapters`
   become public? Both `TODO(release)` markers on the page wait for the answer.
