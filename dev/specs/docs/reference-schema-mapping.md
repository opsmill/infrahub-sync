# Outline: Schema mapping reference

- Path: `docs/docs/reference/schema-mapping.mdx`. Page type: reference, syntax only. Work type: rewrite. Plan entry: plan.txt lines 3801 to 3850. Target 200 to 260 lines; before 470; after about 235.
- Gate summaries (no user available): audit found a page that mixed syntax with a validation procedure (lines 248 to 278), NetBox and Nautobot patterns with singular endpoint names such as `dcim.site` (lines 282 to 461), and a link to an internal ticket (SYNC-216). Scope: the plan entry. Left out: the NetBox and Nautobot patterns, which exist on `guides/map-netbox-nautobot-data.mdx` with plural names, including the VRF ID recipe ("Choose how IP namespaces are set"); the validation procedure (`mapping/register-and-validate.mdx`, `plan-and-apply/create-review-apply.mdx`).
- Sections: entry options table with a minimal example; field mappings (direct, nested, static, references, generic limits); identifiers (single, composite, destination key); filters with the operations table; transforms and custom Jinja filters.
- Sources: previous version of this page; the old `reference/config.mdx` option tables (moved here); `infrahub_sync/configuration/models.py`.
- Inbound links fixed: `integrations/netbox.mdx`, `tutorials/netbox-demo-to-infrahub.mdx`, `integrations/prometheus.mdx`, `mapping/map-data.mdx`, and every link text "Sync instance configuration". Anchors kept: `#filters`, `#static-values`, `#destination-key-for-infrahub-writes`.
- Open: what INFP-654 adds to transforms (TODO in the page).
