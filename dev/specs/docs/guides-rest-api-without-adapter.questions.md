# Questions: Sync from a system with a REST API and no adapter

Raised again from earlier rounds (already on the open-questions page; not re-asked there):

1. Do ServiceNow, Infoblox and typical internal IPAM systems return paged responses? The page names no system as a fit until this is known (plan line 2646).
2. Does the guide use the PeeringDB sync configuration as its registrable example, or does someone run the in-house example against a test API? The in-house example parses but was not registered.
3. Is the opening situation correct? It is reasoned from the plan.

New in this pass:

4. The tag `genericrestapi/v1.1.0` does not exist yet; `opsmill/infrahub-sync-adapters` is private today. Release owner to confirm the tag and when the repository is public (the page keeps `TODO(release)`).

Closed by code in this pass: whether "Build an adapter" is released (the page exists and `adapters install` reads an adapter project from Git).
