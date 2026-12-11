# Open questions: the Peering Manager adapter page

1. Which tag will the adapter be published under, and which is the first released version that declares the role
   `destination`? No tag exists in opsmill/infrahub-sync-adapters; the repository example says 1.2.0, `main` holds 1.2.1.
2. Does Peering Manager accept the `x-auth-token`, `api-key`, `key` and `basic` methods? (Already on the Notion questions page.)
3. Where does the reader view the HTTP status of a failed source read? The Sync client message "API request failed"
   no longer applies to this adapter, which raises the `requests` error unchanged (`http_client.py`).
4. Is the reader situation in the opening sentence correct? (Already on the Notion questions page.)
5. Do the `peering/` paths of the V2 example in the Sync repository still work on Peering Manager versions other than
   1.11.1? The page names the 1.11.1 paths (`bgp/communities`, `bgp/routing-policies`).
