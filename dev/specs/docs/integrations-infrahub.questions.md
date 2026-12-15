# Open questions: Infrahub adapter page

Already in the Notion open questions: tested Infrahub version (Q2); `mapping` key and kind names for an Infrahub source (Q4); parallel plan reads (Q6); protected-value edit field in the Infrahub web interface (Q3); move of the adapter to opsmill/infrahub-sync-adapters (Q12, spec 031); one Infrahub account for each sync (Q13).

Not yet in Notion:

- Where does the list of other `INFRAHUB_*` variables that the worker reads go? `reference/service-settings.mdx` has no entry for them. TODO(Q7) on the page.
- Is there a 3.0 example with Infrahub as the source? None in `examples/`. TODO(Q5) on the page.
- When does a team sync Infrahub to Infrahub instead of merging a branch? No source says. Not on the page.
- Does the page say that nodes Infrahub creates itself, such as the `default` `IpamNamespace`, are never deleted from a plan? `INFRAHUB_BUILTIN_NODE_KINDS` in `infrahub_sync/adapters/infrahub.py`. Not on the page.
