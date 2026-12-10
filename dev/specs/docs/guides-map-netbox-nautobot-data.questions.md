# Open questions: Map NetBox and Nautobot data

1. Sync maintainers: the transform expressions of the ID recipe (`netbox-vrf-<id>`) were not run for this page. They are byte-identical to the ones that `adapters/netbox/tests/test_netbox_namespace_identity.py` in `opsmill/infrahub-sync-adapters` executes through the NetBox adapter's loader. Confirm that test still passes against the current engine.
2. Sync maintainers: when two VRFs share a name, the plan leaves out both `IpamNamespace` records. What the plan does with a prefix of one of those VRFs whose value is not repeated, which names a namespace that no node holds, is not known. The page states only the repeated-value case.
3. Sync maintainers: that test file and `integrations/netbox.mdx` (lines 186-190) and `tutorials/netbox-demo-to-infrahub.mdx` (lines 363-384) still say the read fails before a plan exists. See the report, "Changes needed elsewhere".
4. Nautobot adapter owner: whether a Nautobot status or a `display` field needs `depth: 1` for the paths used here is not known; the page names `depth: 1` only for fields of a nested record, as `nautobot.mdx` does.
