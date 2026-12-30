# Infoblox IPv4 IPAM example

The source reads all six supported collections. Network containers and networks
share `IpamPrefix`, with equal namespace/prefix identifiers. `view-1` is an invented
scope: change the per-entry filter for your environment. The example uses the
existing `IpamNamespace` generic implementation; load `schema.yml` into
Infrahub before the first run. `infrahub-sync list` changes no schema or node.

Set `INFOBLOX_URL`, `INFOBLOX_USERNAME`, `INFOBLOX_PASSWORD` and the normal Infrahub
environment settings through your secret manager. Do not put their values in the
configuration. Review the destination URL before any command that connects.

The checked-in Python files were rendered by `render_offline.py` through the
packaged generator templates from a minimal local materialized schema. This opens
no connection and is reproducible with:

```bash
uv run python examples/infobloxsync_to_infrahub/render_offline.py
```

Normal `infrahub-sync generate` calls Infrahub's schema API. It requires a
running Infrahub, credentials and the loaded example schema; offline rendering
does not verify that deployed schema. With those available, regenerate and
review the result:

```bash
uv run infrahub-sync generate --name from-infobloxsync --directory examples/infobloxsync_to_infrahub/
```

Fixed addresses explicitly become `ipv4addr/32`, so destination `IPHost` values
and source identifiers agree on reread. Prefix parents are derived by Infrahub;
`source_parent` retains the raw WAPI CIDR or slash as plain provenance. Range
`source_network` refers only to WAPI network rows in the shared prefix kind.
Removed source records remain in Infrahub under its current deletion behavior.
Range endpoints use `Text` in `schema.yml`, so SDK rereads return strings that
match the generated model identifiers.

The network entry maps the invented `ExampleSite` extensible attribute to the
`site` relationship, defaulting to `example-site`. Declare `LocationSite` without
`mapping` to load existing sites only from Infrahub; create `example-site` before
the first sync. The transform ends in `| tojson` to preserve string identifiers
such as `"None"`. No WAPI request or empty-result option is needed for this kind.
Retain the default `SKIP_UNMATCHED_DST` diff flag when customizing flags so
existing sites remain unchanged. Other relationship inputs use peer unique IDs
(the ordered identifiers joined with `__`) after transforms. The destination
warns when a peer cannot be resolved; ensure existing site identifiers match.

The explicit kind order loads prefixes before ranges and addresses. Within a
prefix kind, the adapter publishes shorter prefix lengths first, stably across
its network and container entries. The Infrahub destination sends several
requests at the same time by default, so a narrower prefix can still be created
before a broader one. Setting `write_concurrency: 1` on the destination keeps
that order with the default batch size and makes the sync slower. The example
keeps the default write settings.
