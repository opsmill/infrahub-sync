# Feature Specification: Infoblox IPv4 IPAM source adapter

**Feature Branch**: `pthmas/infoblox-adapter`

**Created**: 2026-12-29

**Status**: Implemented; capture coverage and external validation limits are recorded below.

**Input**: Public source adapter named `infobloxsync`, IPAM only and IPv4 only. Read network views, networks, network containers, DHCP ranges, fixed addresses, extensible attribute definitions, and the extensible attribute values on the first five resources.

**Base**: `5f0617ed7e42b59afa87ab389d5a5309eacc4892`, using the main adapter contract.

## Evidence and scope

The API evidence comes from **a live WAPI 2.13.9 system**, using an integration account and GET requests. The local [api-behavior.yml](api-behavior.yml) is observations restricted to six endpoints. Capture entries now include the actual `.json` filenames. Fixtures retain these names under `tests/fixtures/infobloxsync/`; the fixtures contain shortened anonymized captures.

Evidence labels used below:

- **Observed** means a behavior entry and its named capture support the statement.
- **Scope** means the IPv4 IPAM scope and the requested authentication safeguards.
- **Design** means proposed adapter behavior, not an assertion about the upstream API.
- **Documentation only** means a vendor statement without confirming captures, explicitly marked as such. It cannot replace missing evidence in a fake.

The behavior file retains `reference_empty: unobserved`: the fixed vocabulary has no value for the observed no-parent string `"/"`. That sentinel is defined below; `unobserved` does not mean the parent behavior remains undecided. Other genuine absent/null/empty relationship shapes remain unobserved. Its `next_link_carries: []` describes cursor continuation with no other parameters, not a link. No rate-limit behavior was observed; the default adapter retry policy applies as a design policy.

Out of scope: IPv6 collections, host records, DNS views/zones/records, arbitrary WAPI endpoints, writing to Infoblox, source incremental extraction, destination schema design and changes to infrahub-sync core. The container-to-container parent tree, its row ordering/cycle checks and its tests are also out of scope under D3: Infrahub derives prefix hierarchy for kinds inheriting from `BuiltinIPPrefix`. `network_container` remains available as plain source data. Source records removed upstream remain in Infrahub because its current destination model does not delete them. No Infrahub API lookup is required by this adapter: source-backed references resolve through the union of loaded entries for each destination kind. Destination-only kinds are declared without a WAPI mapping and their peer IDs are resolved by the Infrahub destination.

## User Scenarios & Testing

### User Story 1 - Review IPv4 IPAM changes (Priority: P1)

An operator maps the six resources to destination kinds, generates the models and reviews a diff before approving a destination write. The source remains read-only in every command.

**Independent Test**: Load anonymized paged responses through generated source models and verify the configured fields, source identities and relationship keys; `list` discovers the example without contacting WAPI.

**Acceptance Scenarios**:

1. A mapping names a supported collection and reads every page, including selected properties preserved by cursor-only continuation.
2. Network and container entries both load into the same prefix kind, with separate resource settings and equal identifiers. A network in `view-1` can resolve an explicitly mapped custom source-container reference in that same view; an identical CIDR in another view cannot be selected accidentally. The example does not write Infrahub's computed parent relationship.
3. Range and fixed-address mappings link to their reported network CIDR in their own network view, rather than searching by address containment alone.
4. Destination use of `infobloxsync` fails before a request. Missing credentials and invalid resource settings also fail before a request.

### User Story 2 - Map extensible attributes without losing their types (Priority: P1)

An operator maps an EA value, filters on an EA, or transforms values while retaining lists and inheritance metadata when requested.

**Independent Test**: Use `network_selected_p1.json`, `network_continue_minimal.json` and the `s2_ref_network*`/`s2_ref_fixedaddress*` captures to exercise populated, inherited and integer EA values; use selected captures for `{}`. List-valued fixtures remain unavailable and cannot be claimed as captured.

**Acceptance Scenarios**:

1. `mapping: extattrs.EA_4.value` reads `value-3` from a captured network without mapping the whole EA envelope.
2. `mapping: extattrs.EA_9.inheritance_source._ref` reads the captured provenance reference as data; the value still comes from `extattrs.EA_9.value` without a parent lookup.
3. An absent optional field maps to `None`, while selected `extattrs: {}` remains an empty dictionary. A missing required identifier fails validation rather than becoming an empty identity.
4. A mapping's filter and transform dependencies are selected even when no destination field copies them directly.

### User Story 3 - Stop safely when an extraction fails (Priority: P1)

An operator receives a useful failure instead of a partial diff when authentication fails, a page token is rejected, a required peer is absent or field selection is invalid.

**Independent Test**: Replay captured 400/404 bodies where available and use separately labelled transport fault injections for unobserved authentication, expiry, retry and malformed-response cases. Verify no credential, cookie or cursor token appears in exceptions or logs.

**Acceptance Scenarios**:

1. A 401 or 403 stops immediately with no retry or automatic Basic reauthentication; account lockout protection takes precedence over retry convenience.
2. An unknown selected field produces an error naming the field, mapping, collection and HTTP 400. The request is not repeated with the field removed.
3. An expired/rejected cursor stops the extraction without restarting at page one or accepting rows already read as a complete result.
4. The shipped example has network and container entries with the same kind name, plus fixed addresses normalized with `/32`. Its generated models sync their combined rows to an in-memory destination and produce an empty second diff, without external writes.

## Endpoint contract

All six runtime reads are collection GETs at `/wapi/v<version>/<type>`. Evidence paths below use `2.13.9`; this is the tested default, not a claim that other versions behave identically. Reading EA definitions is needed only when a mapping requests that resource; reading EA values never requires a per-definition GET.

| Alias | Runtime collection and behavior citation | Baseline identity/dependency fields, excluding automatically returned `_ref` | Captured server filters supported for v1 |
| --- | --- | --- | --- |
| E1 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/networkview` | `name` | `name` |
| E2 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/network` | `network,network_view`; `network_container` for a configured container relationship | `network_view`, `network`, one exact EA filter as in `network_filter_extattr.json` |
| E3 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/networkcontainer` | `network,network_view`; `network_container` only when requested as plain data | `network_view`, `network` |
| E4 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/range` | `start_addr,end_addr,network_view`; `network` for a configured network relationship | `network_view`, `network`, `start_addr` |
| E5 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/fixedaddress` | `ipv4addr,network_view`; `network` for a configured network relationship | `network_view`, `ipv4addr` |
| E6 | [api-behavior.yml](api-behavior.yml), endpoint `/wapi/v2.13.9/extensibleattributedef` | `name,type` | `name` |

For E1–E5, request `extattrs` when a field, filter, transform or explicit extra field uses it. Do not select `extattrs` for E6: `extensibleattributedef_plus_extattrs.json` returns 400. E6 is read as a collection; both `extensibleattributedef_individual_ref.json` and `extensibleattributedef_individual_ref_nofields.json` return 404. `_ref` remains available for E6 identity without dereferencing it.

E2–E6 have captured cursor-only continuation. E2–E5 also have `*_filter_view_p1.json` and `*_filter_view_continue.json` showing preserved scope. E1 has a terminal `networkview_selected_p1.json`; its second page is unobserved. E6's `s2_ea_exact_multiple_p2.json` and `s2_ea_partial_last_p2.json` establish absent `next_page_id` for both a full-sized and a partial terminal page. Terminal pages for E2–E5 remain unobserved individually. All types have a captured valid no-match result. For E4 specifically, `range_empty_filter.json` returns 400 for a nonexistent network, whereas `range_empty_filter_start_addr.json` returns HTTP 200 with `result: []` for an unused address.

E3's `s2_networkcontainer_selected_with_container.json` selects `network_container` and shows `"/"` for no parent; `s2_ref_networkcontainer_ea_direct.json` and `s2_ref_networkcontainer_ea_inherited.json` show real parent CIDRs. The E2 observations establish the same root sentinel for networks, but the supplied network row slices do not yet show that variant directly. Both `s2_network_root_filter_slash.json` and `s2_networkcontainer_root_filter_slash.json` reject a `network_container=/` filter with HTTP 400; root detection is local, never that server filter. E5's `s2_ref_fixedaddress_no_mac.json` omits `mac` when none exists; `match_client` is selectable and can be copied without making MAC an identity.

## Configuration contract

These are **Design** choices implemented by the adapter. The table defines the adapter's settings; it does not add fields to core `SchemaMappingModel`.

| Setting | Type and default | Validation and meaning |
| --- | --- | --- |
| `url_env` | string, `INFOBLOX_URL` | Name of a nonempty environment variable containing an HTTPS origin. No URL userinfo, path other than `/`, query or fragment. No literal `url` setting. |
| `username_env` | string, `INFOBLOX_USERNAME` | Name of a nonempty environment variable containing the Basic username. No literal `username` setting. |
| `password_env` | string, `INFOBLOX_PASSWORD` | Name of a nonempty environment variable containing the password. No literal `password` setting; preserve its bytes, do not trim it. |
| `wapi_version` | string, `2.13.9` | Numeric dotted version without `v` or a path; fixed for the session. A different configured version has no capture-backed compatibility guarantee. No runtime version-discovery calls. |
| `verify_ssl` | boolean, `true` | Use operating-system trust via ssl.create_default_context() by default. `false` is an explicit opt-out; do not silently disable verification after an error. |
| `ca_file` | optional string, unset | Readable PEM CA bundle path. Requires `verify_ssl: true`; replaces system trust with the supplied bundle. Validate readability and CA-load errors before a request. |
| `page_size` | strict integer, `1000` | Range 1–1000; reject booleans. This is a conservative adapter limit, not a captured WAPI maximum. Per first page only. |
| `timeout` | finite positive number in seconds, `30` | Applies to connect and read phases of each request; not a whole-run deadline. Reject booleans, infinity and NaN. |
| `resources` | mapping, `{}` | Keys identify individual mapping entries by the canonical key rules below, including case. Validate every key and every referenced kind before the first request. |
| `resources.<entry>.params` | mapping of strings to scalar strings, `{}` | One captured server filter at most in v1, from the endpoint table. No raw WAPI control options or untested combined filters. More selection can use core local filters. |
| `resources.<entry>.extra_fields` | list of nonempty strings, `[]` | Additional raw WAPI fields for dependencies that cannot be inferred. No wildcard, `_ref`, URL or method controls. Empty means no extras, not all fields. |
| `resources.<entry>.allow_empty` | boolean, `false` | Permit a completed zero-row entry when intentional. Does not permit incomplete or malformed responses. Approved in D1. |

Reject unknown settings at both levels, misplaced per-resource options, malformed mapping dependencies, unsupported collection names and unknown or ambiguous entry keys in `resources`. Reserved parameters include every leading-underscore key: the adapter owns authentication, paging and field selection. A filter must be exactly supported for its endpoint; v1 does not expose arbitrary request headers or URL templates. Reusing the same collection and server options shares one complete extraction with the union of needed raw fields, then applies each entry's local filters/transforms separately on copies. Different server filters have distinct caches. Nothing is cached across runs.

### Repeated kinds and entry addressing

**Design grounded in the main contract**: `schema_mapping.name` is a destination **kind**, not a unique entry identifier. `model_loader(kind, model)` processes **every** matching entry, in configuration order; it must not select only the first match. This follows [NetBox's loader](../../../infrahub_sync/adapters/netbox.py) and the repeated `IpamIPAddress` entries in [the Peering Manager example](../../../examples/peering-manager_to_infrahub/config.yml). Webex's first-match lookup is not the model for this behavior.

The [generator's get_identifiers](../../../infrahub_sync/generator/__init__.py) selects the first explicit nonempty identifier list for a kind, while generating a single model for that kind. Therefore every entry of a repeated kind must explicitly declare the **same nonempty identifier list in the same order**. An omitted or different list is a configuration error before any HTTP request, naming both entries and the conflicting lists. Validate that all identifiers are mapped by every entry and that all entries agree on each field's scalar-versus-relationship role and, for a relationship, its target kind. A kind's generated fields are the union of its entries' fields; attributes absent from an entry must be optional in the shared model or explicitly supplied there. Do not edit the generator or add core mapping keys.

Canonical entry keys for `settings.resources` are computed once from the complete configuration:

| Entries in configuration | Canonical key for each entry | Invalid ambiguous alias |
| --- | --- | --- |
| The kind name occurs once | `<name>` | No alternate qualified alias is accepted. |
| The kind name repeats, with distinct `mapping` values | `<name>/<mapping>`, for example `IpamPrefix/networkcontainer` and `IpamPrefix/network` | Plain `IpamPrefix` is an error listing the valid keys. |
| The same name and mapping pair repeats | `<name>/<mapping>/<occurrence>`, with occurrence starting at 1 within that pair in configuration order | Both plain name and the unsuffixed pair key are errors listing all canonical keys. |

Thus two filtered reads of `network` into `IpamPrefix` use `IpamPrefix/network/1` and `IpamPrefix/network/2`; a third `networkcontainer` entry uses `IpamPrefix/networkcontainer`. Do not reject repeated pairs or apply one entry's settings to both. Occurrence suffixes are needed only where the pair itself cannot distinguish entries; unlike a new `id` property, this form needs no core change. Reordering entries with an identical pair reassigns their occurrence keys, so documentation and validation errors must make that positional meaning explicit. Settings may be omitted independently for any entry, using defaults, but an ambiguous alias can never silently fall back to defaults. Entry keys affect settings and diagnostics only: `fields[].reference` and top-level `order` still use kind names.

Examples of settings keys, not a complete sync configuration:

```yaml
resources:
  IpamPrefix/networkcontainer:
    allow_empty: false
  IpamPrefix/network:
    params:
      network_view: view-1
```

Precompute canonical entry keys, group membership, identifier consistency and reference-kind/type compatibility before the first request. Log and report failures using the canonical entry key as well as kind and collection. Preserve configuration order for extraction, local filters and transforms; later relationship resolution is a separate staging pass over the combined kind, not a reason to reorder or skip entries.

The module is `infrahub_sync/adapters/infobloxsync.py`, with an optional `infobloxsync_client.py`. Its adapter/model follow the main mixin contract; a client helper does not subclass DiffSync types. The existing generic REST identifier helper does not recognize `_ref`, so identity handling stays in this adapter. No core helper or dependency declaration is changed by this feature.

## Field selection, absent values and extensible attributes

**Design**: Before any request, build the dependency set from raw `fields[].mapping`, local filter fields, Jinja transform inputs, the baseline identity fields above, relationship inputs, and `extra_fields`. A dotted mapping such as `extattrs.EA_4.value` selects the top-level `extattrs` field, not the dotted EA path. Do the same for transform expressions such as `extattrs['EA_4']['value']`. Parse transform syntax; distinguish raw inputs from earlier transform outputs so derived fields are not sent as WAPI fields. Dependencies on `_ref` use its automatic return value and never put it in `_return_fields`. Dependencies on whole-record/dynamic access that cannot be determined statically require explicit `extra_fields` or fail validation before the first request. No fallback to requesting every field.

Apply the core model's local filters before its transforms, then field and relationship mapping. Preserve `static` values of `false`, `0` and empty string with an explicit `is not None` check. Do not mutate cached source rows. An absent optional raw field maps to `None`; `{}`, `[]`, false, zero, explicit null and empty string remain distinct. A transform using a possibly absent field supplies an explicit default, because core Jinja evaluation is strict. Missing identity fields, an unusable `_ref`, wrong types or missing inputs for a configured required relationship fail the mapping.

EA paths use the existing dotted lookup for simple names: `extattrs.EA_4.value`. For names containing literal dots, a transform uses dictionary bracket syntax and writes a new top-level output field; the destination mapping then reads that output. Do not change the global path parser. Missing keys can use an explicit expression such as `{{ extattrs.get('EA_4', {}).get('value') }}`. Selected empty EAs remain `{}`. If selected `extattrs` is absent, do not invent `{}`: leave it missing and let optional mapping/default rules apply. This missing case is not established by the current captures. A missing `mac` is a captured optional-field case, not an invalid fixed address; `s2_ref_fixedaddress_no_mac.json` uses `CLIENT_ID`, while `s2_fixedaddress_selected_match_client.json` shows `MAC_ADDRESS`. The observed validation additionally records `RESERVED`, without a corresponding row in those slices; do not constrain acceptance to the captured enum subset.

**Observed**: `network_selected_p1.json` has inherited entries such as `EA_9` with both `value` and `inheritance_source: {_ref: ...}`; the additional network/container captures confirm direct and inherited values. Their envelopes contain `value` and optionally `inheritance_source: {_ref: ...}`. `s2_ref_network_ea_integer.json` and `s2_ref_fixedaddress_ea_integer_email.json` preserve INTEGER values as integers; STRING/ENUM/EMAIL values are strings in the inspected additional evidence. Read the supplied effective value directly, without fetching a parent or recomputing inheritance. Mapping `extattrs` copies the whole envelope, while `.value` reads only the value. Mapping provenance copies its `_ref` as data unless a relationship is explicitly configured. Inheritance does not automatically create an Infrahub relationship. Populated range EAs and populated network-view EAs are not demonstrated by the supplied captures.

**Documentation only**: EA `value` may be a list when the attribute allows multiple values; EA types also include DATE and URL. None of lists, DATE values or URL values was observed in the supplied populated captures. The adapter design preserves their raw values/types rather than parsing dates or joining/stringifying lists; capture-backed acceptance remains unavailable. See [Infoblox EA value documentation](https://ipam.illinois.edu/wapidoc/additional/extattrsearch.html) and [definition types](https://ipam.illinois.edu/wapidoc/objects/extensibleattributedef.html#type). List-valued EA fields map to appropriately typed destination attributes; they are not implicitly lists of peer references.

## Identity and relationship resolution

**Design**: Every loaded source model has `local_id =` its complete returned `_ref` string. Do not parse the descriptive suffix, regenerate a reference, derive identity from page position or use MAC/name as a fixed-address primary key. `_ref` is source identity, separate from destination matching through configured `identifiers`. Its stability across source deletion/recreation is not assumed.

| Resource | Recommended destination matching key, expressed in source terms | Relationship input |
| --- | --- | --- |
| `networkview` | `name` | None |
| `networkcontainer` | `(network_view, canonical IPv4 network CIDR)` | `network_view` resolves a view by name; `network_container` remains plain data, with no container parent tree in v1 |
| `network` | `(network_view, canonical IPv4 network CIDR)` | `network_view` resolves a view; an explicitly mapped custom source-container reference resolves by `(network_view, CIDR)` |
| `range` | `(network_view, canonical start_addr, canonical end_addr)` | Reported `network` resolves a network by `(network_view, CIDR)` |
| `fixedaddress` | `(network_view, canonical ipv4addr)` | Reported `network` resolves a network by `(network_view, CIDR)` |
| `extensibleattributedef` | `name`, subject to duplicate validation | No automatic peer relationship |

Additional observed validation found no duplicates for the proposed network, container, range and fixed-address matching tuples on the observed system; the same CIDR occurs in different views. The same validation found that range/fixed-address network references resolved and that network/container CIDRs did not overlap within a view. These aggregate findings are not reproducible from the small row slices alone and include no public inventory totals. They are evidence about one system, not a global uniqueness guarantee. Duplicate-check attestations for view names, definition names and source `_ref`s are still needed. Within each loaded kind, runtime checks reject duplicate source references and duplicate final configured matching keys across **all** its entries, not just within each entry. The error identifies both canonical entry keys, even when entries have different WAPI types or filters. Two filtered reads that overlap do not silently deduplicate; a network/container collision does not disappear merely because their WAPI types differ. Source references may legitimately appear under different destination kinds. Configured destination keys still follow its schema/HFID; the example will expose all components as fields with required identifier types. If an EA-definition or other proposed key is not unique on another source, stop and require an explicitly configured disambiguating identifier before restarting; do not silently switch a key in an existing sync.

Use `fields[].reference` to name a destination **kind**, not a mapping entry, an entry key or the first entry with that name. Lookups include the retained rows from **every** entry of that kind. Keep provenance for each row: canonical source entry key, WAPI resource type, raw relationship/identity fields and the resulting model identifier. For `network_view`, the required peer type is `networkview`; for a network's custom `network_container` reference it is `networkcontainer`; for a range/fixed address's reported `network` it is `network`. Validate before requests that the referenced kind contains at least one entry of the required source type. Resolve using an index keyed by `(target kind, required WAPI type, raw view name, canonical CIDR)` for prefix references, or `(target kind, networkview, raw view name)` for views.

When network and container entries share `IpamPrefix`, a range/fixed-address `network` reference searches only the `network` rows within that kind. It cannot fall back to a container, another kind or a longest-prefix match; a custom network-to-container reference searches only its `networkcontainer` rows. The final result is still that peer model's `get_unique_id()`, which matches the generated destination model. Multiple matching candidates remain fatal. A duplicate final model identifier across two entries is rejected earlier, even if a type-filtered lookup could otherwise distinguish them. Normalize raw IPv4 strings for index comparison without rewriting the captured data. Transforms of display names do not change how raw view names resolve.

### Kind self-references and load order

Process all entries of a kind in configuration order, staging each entry's complete extracted/filtered/transformed rows. Resolve identity-bearing references to already loaded other kinds, compute final model identifiers, reject combined duplicates, and build provenance-aware indexes across all entries before resolving remaining relationships. An earlier network entry can therefore resolve a custom container peer from a later entry of the same kind. Staging is per kind; referenced **other** kinds must already be loaded. A failure in any entry aborts publication of the combined kind. Build indexes once, not once per reference or record.

Top-level `order` contains kind names once, not entry keys. Validate dependencies aggregated across all entries; explicit order must include each configured kind exactly once and put referenced other kinds first. The core [dependency graph](../../../infrahub_sync/dependency_graph.py) excludes kind self-edges, so a valid same-kind reference must not be rejected as a kind-order cycle. This does not allow cyclic identity definitions: a same-kind reference cannot be part of the shared `identifiers` list or another circular identifier dependency; reject such a configuration before requests. Cross-kind references that cannot be satisfied in the actual order also fail validation. Do not reorder matching entries to make a self-reference resolve and do not patch core ordering.

The standard example uses views/namespaces before the shared prefix kind and that kind before ranges/fixed addresses. No container-to-container relationship, container-tree traversal, tree-cycle validation is performed in v1 (D3). A custom network-to-container same-kind relationship, if configured outside the standard example, resolves through the combined index and is tested separately; it never writes Infrahub's built-in parent. Missing or filtered-out required peers stop the run under approved D2; no skip policy exists.

For networks and containers the raw `network_container: "/"` means **no parent**, never a peer named `/`. Preserve that slash in plain field mappings/filters. For an explicitly configured optional network-to-container custom relationship it becomes null without lookup; absent/null/empty selected relationship input is not a synonym. Container entries expose `network_container` only as plain data in v1; they cannot configure a parent-container reference through it. Do not query Infrahub for omitted peers or add an unobserved endpoint to resolve them.

Publication order for a kind whose entries read `network` or `networkcontainer`
is stable ascending raw IPv4 prefix length across the combined entries. Extraction,
filtering and transforms still follow entry/source order; equal-length rows retain
that order. Other kinds are unchanged, and the adapter does not alter kind order
or dependency tiers. Infrahub reparents existing descendants while creating a
prefix, so broader prefixes first reduce repeated reconciliation work. The
shipped example explicitly places `IpamPrefix` before `IpamRange` and
`IpamIPAddress`, because computed containment need not appear as a mapped
`reference` edge. The default DiffSync store/differ/syncer preserve source
insertion order, and Potenda delegates to that write path. This gives Infrahub
the shortest prefixes first, but the destination sends several requests at the
same time by default. A narrower prefix can still be created before a broader
one. `write_concurrency: 1` on the Infrahub destination preserves the order with
the default batch size by waiting for each request before sending the next;
this makes the sync slower. The shipped example keeps the default write settings.
The live run used those defaults without a timeout; the cost of serial writes
has not been measured. Tests cover publication through both engines and actual
write-queue execution with concurrency one across default-sized batches.

### EA relationships and destination-only peers

For `network_view`, `network_container` and `network` inputs, native WAPI peer
resolution retains its expected type and view rules. A transform output is a
configured value, even if its name matches one of those properties. For every
other input, including `extattrs.<name>.value`, read the mapped value after
transforms as the peer's DiffSync unique ID: its ordered identifier values joined
with `__`. Values must be strings. Check them against all loaded source entries
of that kind, including staged rows of the same kind; an unknown value is fatal.
An intentionally empty source mapping does not become a destination-only kind.

Declare a kind that exists only in Infrahub once, with `name`, explicit
`identifiers` and their `fields`, but no `mapping`. It cannot also have WAPI
entries or `settings.resources` options. The source makes no WAPI request for it
and needs no `allow_empty`. Generation includes the kind, dependency ordering
puts it before its users, and the Infrahub destination loader reads its existing
records. The source passes its nonempty peer ID through to destination lookup.
Keep the default `SKIP_UNMATCHED_DST` diff flag (or include it explicitly when
customizing flags) so existing destination-only records do not become removal
diffs. With no source records, they have no creates or attribute updates either.
The Infrahub destination does not implement deletion.

The Infrahub destination currently warns when a supplied peer ID cannot be
resolved. Updates leave that relationship unchanged; creation can retain the
unresolved input for subsequent API validation. This is not a guaranteed fatal
check. Ensure destination-only peers exist before running a sync. The source
adapter does not query Infrahub to check them. See
[`InfrahubAdapter.model_loader` and destination peer conversion](../../../infrahub_sync/adapters/infrahub.py).

A null or absent value gives no peer for an optional field. For an identifier or
a required generated model field it is fatal, with the canonical entry and field
name in the error. A transform may provide a deliberate default before this
check. Empty-string inputs follow the same missing-value rule.

The example declares destination-only `LocationSite` records and maps the
invented `ExampleSite` EA through a transform, defaulting to `example-site`.
That site must already exist in Infrahub. The expression ends in `| tojson`:
native Jinja transforms can reinterpret text such as `"None"`, `"True"` and
`"1411"` as null, boolean or integer values unless the string is JSON-quoted. The shipped round trip uses generated
models, calls the real Infrahub destination loader with local node doubles,
preserves both the selected site and an unrelated existing site, and checks an
empty second diff with the default flags.

### Shared-kind example and address normalization

The shipped `examples/infobloxsync_to_infrahub/config.yml` maps `networkcontainer` and `network` to the **same** `IpamPrefix` kind inheriting from `BuiltinIPPrefix`. Both entries declare `identifiers: [ip_namespace, prefix]`, map raw `network` to `prefix`, and map raw `network_view` through `reference: IpamNamespace` into `ip_namespace`; the namespace mapping reads `networkview`. This preserves view isolation in the actual destination namespace, not just a source-only lookup key. Resource keys are `IpamPrefix/networkcontainer` and `IpamPrefix/network`. The example does not map built-in `parent`, `children`, `ancestors` or `descendants`; it may retain the WAPI parent CIDR/slash in a plain optional provenance attribute shared by both entries. Those field definitions are a minimal example schema requirement, not a redesign of an operator's schema. See [the documented IPAM schema keys](https://docs.infrahub.app/schema-library/reference/ipam).

For fixed addresses, the example kind `IpamIPAddress` inherits `BuiltinIPAddress` and has identifiers `[ip_namespace, address]`. Infrahub's address field is `IPHost`, so its stored value includes a prefix length. **Documentation only, not a WAPI capture**: the [IPAM attribute-kind guide](https://docs.infrahub.app/ipam/build-your-ipam-schema#iphost-ipnetwork-and-ipaddress-attribute-kinds) says an IPv4 host without a supplied mask is stored with `/32`. The example explicitly produces the same canonical representation rather than sending bare `ipv4addr` and relying on later server normalization:

```yaml
schema_mapping:
  - name: IpamIPAddress
    mapping: fixedaddress
    identifiers: [ip_namespace, address]
    transforms:
      - field: address
        expression: "{{ ipv4addr ~ '/32' }}"
    fields:
      - name: address
        mapping: address
      - name: ip_namespace
        mapping: network_view
        reference: IpamNamespace
```

This is the fixed-address portion of the shipped example, not a standalone runnable project. `/32` is an explicit host-mask policy, not the prefix length inferred from the reported source network. Keep raw `ipv4addr` and raw network CIDR for provenance/peer resolution; select `ipv4addr` as the transform dependency, never the derived `address` field. Source identifiers and values use the final string including `/32`, consistent with the existing Infrahub adapter's string conversion of SDK `IPv4Interface` values in [infrahub.py](../../../infrahub_sync/adapters/infrahub.py). If an operator chooses another mask policy, both source and returned destination values must canonicalize identically.

The mandatory shipped-config test loads the real generated models once per kind, exercises **both** prefix entries, validates their combined identifiers and view-scoped peers, syncs to an in-memory destination, and asserts an empty second diff including `/32` address identifiers. Destination reread tests build real SDK nodes from the shipped schema expanded by the offline materializer and load every example kind through the real Infrahub adapter and generated destination models. Range endpoints use `Text`: the SDK returns strings, matching generated identifiers, whereas `IPAddress` returns `IPv4Address` objects that the current core conversion does not stringify. Prefix and address tests cover actual SDK network/interface conversion as well. Additional tests cover repeated identical name/mapping pairs with different filters and entry options, overlapping entry results, equal CIDRs in different views, transformed namespace names and typed lookup into a mixed prefix kind. No adapter-specific parent-tree test remains in v1. The earlier live validation used a separate configuration at `a3a5513d`, before the current fixes; the shipped example and the fixes have not been validated live.

## Design decisions

- **D1 — Empty mapped entries:** `resources.<entry>.allow_empty` defaults to `false`; an intentional empty entry, including one emptied by local filters, requires explicit `true`. Another nonempty entry of the same kind does not bypass this guard.
- **D2 — Required peers:** unresolved source-backed references stop the run; version 1 has no skip policy. For explicitly destination-only kinds, peer existence is checked by the destination, which can warn rather than fail when a peer is absent. Distinguish no match from multiple matches and keep entry provenance in errors.
- **D3 — Prefix hierarchy:** the condition is confirmed from Infrahub documentation. **Documentation only, not a WAPI observation**: [IPAM overview, Hierarchy](https://docs.infrahub.app/ipam/overview#hierarchy) describes automatic containment-based reconciliation on create/update/delete, and [Build your IPAM schema](https://docs.infrahub.app/ipam/build-your-ipam-schema#define-your-own-ipam-nodes) connects that behavior to inheritance from `BuiltinIPPrefix`. [Query IPAM data, Navigate the hierarchy](https://docs.infrahub.app/ipam/query-ipam-data#navigate-the-hierarchy) states these hierarchy relationships are read-only and managed by Infrahub. Therefore v1 omits the container parent tree and its self-reference/order/cycle checks and tests, keeps `network_container` as plain data, and does not map computed hierarchy relationships. This removes FR-044; its ID is retired so the other audit IDs remain stable. Application-level same-kind references described above remain supported.

## Authentication, paging and failure boundaries

**Observed**: Initial Basic authentication succeeded and returned a session cookie (`01_networkview_login.json`); the capture summary records subsequent cookie reuse. No failing authentication or cookie-expiry capture is supplied. **Design/Scope**: Create one in-memory session for the run, send Basic credentials on its first bounded collection read exactly once, then remove Basic auth and reuse only its cookie. Require a session cookie before further reads; do not persist it. The initial Basic request is not retried on any failure, including a timeout whose server-side outcome is unknown. A later 401/403 or expired cookie stops the run, with no automatic relogin. A manually started later run gets one new attempt. Do not contact a login, schema or logout endpoint and do not send POST for session management.

**Observed**: Initial page queries carry `_paging=1`, `_return_as_object=1`, positive `_max_results`, selected fields and the configured single server filter. The next query on the same collection carries **only `_page_id`**. Preserve token bytes in memory and URL-encode using the HTTP client's query encoding; never interpret them as a URL. No field, filter, page-size or paging flag is repeated on continuation. Use that same session and configured version throughout.

**Design**: Every successful page must be a JSON object with `result` as a list of objects; a token, if present, must be a nonempty string. A repeated token is a loop error. Stop normally only when `next_page_id` is absent. An empty continuation with another token, a malformed body, missing `_ref`, unexpected bare list or schema-shaped object stops the load. A terminal empty continuation with valid shape is allowed after accumulated rows. A first-page empty result with a token is suspicious and stops the load. Finish extraction and mapping validation before publishing that mapping's models to the store; any failed mapping aborts the run so incomplete data cannot reach destination writes.

An expired/rejected token is an error, never an empty result or a reason to restart automatically. **Observed**: `s2_invalid_page_id.json` returns HTTP 400 with `Invalid paging ticket`; the error text repeats the supplied token. Remove that token from every error field before logging or raising, not only from the URL. This proves invalid-token handling; no expiry-specific status/body is claimed. After authentication, transient 429/502/503/504 responses and dropped/timed-out connections have one shared budget of five retries per request. A retry of a continuation resends the same token, unless the failure is a non-retriable 4xx. No retries for TLS errors, 400, 401, 403 or 404. Redact even transport exceptions that would normally include a request URL.

Honor `Retry-After` as seconds or HTTP date. Above 300 seconds, stop with a safe error and an observed reset header if any; no override is proposed. With no valid header, back off exponentially with jitter capped at 60 seconds. This is the skill policy, not observed rate limiting. No rate-limit header or 429 capture supports a vendor-specific override.

**Observed**: All six endpoints accept valid empty queries. **Approved policy D1**: A completed HTTP 200 result is eligible to represent zero records only when `allow_empty: true` for that entry. Evaluate this after local filters as well as after server filtering, independently for each entry of a repeated kind. With `allow_empty: false`, a completed zero-row entry stops with its canonical key and a clear instruction to opt in when intentional; another nonempty entry of that kind cannot mask it. A malformed response, failed page or broken dependency remains fatal regardless of `allow_empty`. A 400 nonexistent-network range response is an error, not zero ranges. No endpoint's behavior flag is changed to hide this distinction: `empty_result_is_valid: true` records API behavior; `allow_empty` is adapter policy.

Use structured logs with collection type, kind name, canonical entry key, status, page ordinal, retry ordinal, elapsed time and aggregate loaded/skipped totals. Never log the configured URL/host, credentials or their encoded forms, Authorization/Set-Cookie/Cookie headers, cookie values, page tokens, raw request queries, raw HTTP objects or full response bodies. Errors name safe context and, for invalid selection, the unknown field; entry-specific failures identify the entry rather than the kind alone. Sanitize the complete error text before truncation; suppress unsafe exception chains. Authentication errors advise checking credentials/permissions without echoing identity values. Tests check both default and debug logging.

## Documentation and capture disagreements

The behavioral contract follows observed captures. This table distinguishes confirmed behavior from assumptions that the documentation does not establish.

| Topic | Documentation / earlier expectation | Observed behavior and resulting contract |
| --- | --- | --- |
| `_ref` selection | The general readable-field rule might suggest selecting a returned field explicitly; no vendor statement that `_ref` is selectable was established. | `02_networkview_paging_1000_ref.json` and `03_networkview_paging_2_ref.json` return 400 for `_ref`. Exclude it from selections on all v1 requests as required by the observed behavior. No vendor contradiction is established. |
| Continuation query | General paging documentation says send the returned page ID to the original object. It does not settle whether other parameters are needed. | `*_continue_minimal.json` and filtered continuations retain selection/scope with `_page_id` alone. Follow those captures exactly; this refines, rather than contradicts, the general description. |
| No matching range | General GET documentation describes an empty successful result for a search that matches nothing. | `range_empty_filter.json` gives 400 for a nonexistent network filter; an unused start address gives 200 empty. Do not generalize every no-match query to an empty list. |
| Definition reference GET | The object documentation describes ordinary object references and does not list reference reads as forbidden. | E6's two individual-reference captures return 404. Use collection reads only; do not fetch definitions by `_ref`. |
| Headers | The skill's fallback header convention uses `[Accept]`. | Each endpoint's `*_no_accept.json` and `*_no_useragent.json` succeeds. Required non-auth headers stay `[]`; a client may prefer JSON without claiming Accept is required. This is a skill convention difference, not a vendor contradiction. |
| Optional fields and EA defaults | Documentation lists basic fields and says unset/unreadable properties can be omitted. | Names/comments can be absent, selected empty EAs are `{}`, E6 unset `default_value` can be null. Preserve each shape; no disagreement is asserted. |
| EA definitions versus values | The documentation describes EA values on objects separately from EA definitions. | `extensibleattributedef_plus_extattrs.json` returns 400; EA metadata and object EA values have separate shapes. This is an observed boundary, not a documented promise violated. |
| No-parent shape and root filtering | A returnable field is not necessarily usable with every filter value. | E2/E3 report the root sentinel `"/"`; E3 root and nonroot row captures confirm it. Both root-filter captures return 400. Normalize the sentinel locally and never send that filter. No vendor contradiction is established. |
| Terminal-page sizing | A short page alone might be used as an end heuristic. | E6's two additional page sequences terminate without `next_page_id`, including a full-sized last page. Stop on token absence, not row length. |

Documentation sources: [general WAPI GET](https://ipam.illinois.edu/wapidoc/index.html#get), [EA definitions](https://ipam.illinois.edu/wapidoc/objects/extensibleattributedef.html), [EA values](https://ipam.illinois.edu/wapidoc/additional/extattrsearch.html). No documentation-only detail above is asserted as an observed WAPI 2.13.9 guarantee.

## Requirements

This is the single numbered requirements table for the final audit. `E1`–`E6` refer to the exact behavior entries in the endpoint table; `All E` means those six entries, not other WAPI endpoints. The acceptance and result/evidence columns record the implementation audit. Partly met rows identify outstanding capture or external validation limits. The live run is described under Validation and remaining limits. FR-044 is retired by approved D3 and deliberately absent; the remaining audit IDs are unchanged.

| ID | Requirement | Source | Test / acceptance evidence | Result | Implementation evidence |
| --- | --- | --- | --- | --- | --- |
| FR-001 | Register built-in `infobloxsync` with one adapter and one model following the main mixin contract; forward constructor args including storage, retain full-read cursor tier NONE and carry string `local_id`. | Scope; main adapter contract | Module import, loader discovery, storage forwarding and cursor tests | Met | Module import, test_default_cursor_and_storage; mixins, forwarded storage and NONE tier. |
| FR-002 | Support only the six named IPv4 IPAM collections; reject destination use and all out-of-scope mappings before requests. Model create/update/delete raise `NotImplementedError`; all transport operations are GET. | Scope; All E; adapter guidelines | Source-only and endpoint allowlist tests | Met | test_invalid_configuration and test_read_only_model_methods; allowlisted GET-only transport. |
| FR-003 | Resolve URL, username and password exclusively through validated environment-variable-name settings; missing/empty values fail before any request and never appear in validation errors. | Scope; configuration contract | Environment and literal-setting rejection tests | Met | test_missing_environment; settings_from rejects literal/unknown options without showing values. |
| FR-004 | Validate HTTPS origin and dotted WAPI version; prevent credentials, path/query injection, off-origin redirects and changes of version during a session. | Design; All E paths | Malformed URL/version and redirect tests | Met | test_invalid_origins_before_session and test_redirect_is_not_followed_or_reauthenticated; fixed version path. |
| FR-005 | Validate strict boolean TLS setting, optional readable/loadable CA bundle and their compatibility; verify using operating-system trust via ssl.create_default_context() by default and never retry TLS failures. | Scope; retry rule | TLS/CA and zero-request invalid-setting tests | Met | test_verified_transport_uses_selected_trust_store verifies the operating-system SSLContext and CA-file replacement; invalid-CA and TLS-retry tests also pass. |
| FR-006 | Validate page size 1–1000 and finite positive timeout with defaults 1000/30; reject boolean numeric inputs. | Design; configuration contract | Boundary parametrization before first request | Met | test_invalid_settings exercises strict bounds, booleans and nonfinite timeouts. |
| FR-007 | Validate `resources` by canonical entry key under FR-049, reject unknown/ambiguous/misplaced options at every level, and create no network side effects in the constructor. | Settings rule extended by reviewed repeated-entry contract | Invalid-settings tests assert zero HTTP calls | Met | test_ambiguous_entry_options_rejected and test_invalid_configuration; validation precedes client construction. |
| FR-008 | Own all WAPI control parameters; permit at most one captured endpoint-specific server filter per resource, reject arbitrary underscore params, wildcard extras and unobserved filter combinations. | E1–E6 `filters_supported`; evidence gaps | Per-endpoint filter allowlist and control rejection tests | Met | test_ea_server_filter_cannot_smuggle_an_operator; exact endpoint filter allowlists and one-filter limit. |
| FR-009 | Read once per unique endpoint/server-option set with unioned raw dependencies, then filter/transform each mapping on copies. Distinct scopes cannot share rows. | Settings rule; Design | Shared extraction and cache isolation tests | Met | _records unions selection for each resource/filter key; staged copies isolate entry transforms. |
| FR-010 | Perform exactly one Basic-authenticated request attempt per run, retain the returned cookie in memory and remove Basic authentication before subsequent requests. Missing cookie stops before the next request. | Scope; E1 login capture; capture summary | Session state and first-attempt count tests | Met | test_cookie_only_cursor_pages and test_cookie_required_without_reauthentication. |
| FR-011 | Never retry 401/403 or relogin automatically; abort on any failed initial Basic request, including ambiguous timeout, so retries cannot multiply credential attempts. | Scope; Design | Mixed error sequences assert one credential attempt | Met | test_basic_attempt_never_retried, test_initial_ambiguous_fault_stops and test_cookie_errors_do_not_retry. |
| FR-012 | Use first-page paging flags, page size, selected fields and optional filter; require an object with a `result` list of objects. | All E `pagination`; `*_selected_p1.json` | First-request and response-shape tests | Met | test_cookie_only_cursor_pages and test_malformed_pages_stop; result shape validation. |
| FR-013 | Send only `_page_id` on subsequent collection requests with the same cookie/session/version; retain exact token value and original scope/selection. | E2–E6 continuations; E2–E5 filtered continuations | Fake validates cursor state and exact continuation query keys | Met | test_filtered_continuation_keeps_scope; fake rejects repeated initial query parameters. |
| FR-014 | End on absent `next_page_id`, including a full-sized terminal page; reject invalid or repeated tokens and empty pages that still carry a token. Allow a valid terminal empty continuation after rows. | E1 terminal capture; E6 additional terminal sequences; Design for unobserved variants | Shortened terminal fixtures and labelled protocol-fault injections | Met | test_captured_terminal_page and test_repeated_ticket_stops; full/partial terminal fixtures. |
| FR-015 | Abort on expired/rejected cursors without restarting or treating accumulated rows as complete; redact the token repeated in captured invalid-ticket HTTP 400 text and do not claim an expiry-specific code. | E2 `s2_invalid_page_id.json`; Design for expiry | Replay invalid-ticket capture plus labelled expiry injection | Partly met | test_capture_error_redaction replays invalid-ticket 400; expiry-specific capture remains unavailable. |
| FR-016 | Build raw field selection from field mappings, filter inputs, transform dependencies, identities, relationship inputs and extras before any request; require explicit extras or fail for opaque dynamic dependencies. | Scope; All E `field_selection`; main mapping contract | Mapping/filter/transform-only inputs and dynamic-dependency tests | Met | test_transform_and_filter_dependencies_and_static_false and dynamic configuration rejection; _selection parses dependencies. |
| FR-017 | Exclude `_ref` and derived transform outputs from `_return_fields`; rely on automatic `_ref`, including when the mapping explicitly reads it. | E1 selection-error captures; approved behavior All E | Capture-based `_ref` rejection and dependency-planner tests | Met | test_cookie_only_cursor_pages; _selection/read exclude automatic _ref from selection. |
| FR-018 | On unknown selected field HTTP 400, stop with a redacted error naming field, canonical entry key, kind and collection; do not drop fields and retry. | All E `unknown_selected_field`; `*_unknown_field.json` | Replay each captured error; assert entry context and one request | Met | test_capture_error_redaction; unknown field capture returns safe field/entry/status context with no retry. |
| FR-019 | Use core model filters then transforms on source rows, preserve false/zero/empty static values and prevent cached-row mutation. | Main contract; core mapping behavior | Core-operation integration and static-value tests | Met | test_transform_and_filter_dependencies_and_static_false; core filter/transform functions run on copies. |
| FR-020 | Preserve missing/null/empty/list/object/scalar distinctions; map absent optional fields to `None`, fail missing identities or required relationship inputs and honor strict transform defaults. | All E `field_quirks`; selected captures | Optional-field and invalid-identity tests | Met | test_missing_required_model_field_fails_before_read; model validation and native lookup preserve optional shapes. |
| FR-021 | Select top-level `extattrs` for EA dependencies on E1–E5; support simple dotted `.value` mappings and bracket-based transforms for literal-dot names without changing core lookup. | E1–E5 selected captures; Design | EA dependency and path-resolution tests | Met | EA transform in test_transform_and_filter_dependencies_and_static_false; top-level extattrs selection. |
| FR-022 | Keep selected empty EAs as `{}`; never fabricate definitions, EA keys, empty envelopes or defaults from absent fields. | E1/E3/E4/E5 selected captures; Design for absent envelope | Captured empty shape and labelled absent-field case | Met | Shortened selected captures retain {}; _stage copies raw optional data without fabricated defaults. |
| FR-023 | Preserve EA value types, including lists; copy inherited effective values directly and preserve requested provenance without parent reads. | E2/E3/E5 populated additional captures; documentation-only lists/DATE/URL | Integer/string/inherited replay; unobserved-type tests explicitly labelled | Partly met | Captured integer/string/inheritance values replay; lists, DATE and URL values have no populated capture coverage. |
| FR-024 | Read E6 only as a collection; support metadata mappings, null defaults and lists without selecting `extattrs` or dereferencing definition references. | E6 behavior and selected/400/404 captures | Definition extraction and zero-detail-GET assertions | Met | Shipped InfobloxAttribute load reads collection only; fake/capture tests retain 400/404 boundaries. |
| FR-025 | Use opaque complete `_ref` for every resource's `local_id`; preserve distinction from configured destination identifiers and reject duplicate refs/keys within the combined kind under FR-050. | All E `_ref`; Design; additional duplicate attestation for E2–E5 matching tuples | Per-type identity, labelled duplicate and reordered-page tests | Met | test_overlapping_entries_are_a_collision and test_final_typed_identifier_collisions_name_both_entries. |
| FR-026 | Expose and validate all matching-key components, including view in every CIDR/range/address key; never assert global CIDR uniqueness or assume other systems reject duplicates. | Scope; E2–E5 named relationships; additional cross-view attestation | Same-CIDR cross-view and duplicate-key guard tests | Met | test_prefix_identifier_must_preserve_view; opaque _ref identifiers remain an explicit alternative. |
| FR-027 | Resolve view-name references through networkview rows from all entries of the referenced kind and return the matched loaded model's unique ID. | E2–E5 `network_view`; kind-reference contract | Transformed-view-name and repeated-kind peer tests | Met | test_renamed_network_view_keeps_native_peer_resolution and shipped namespace/prefix round trip; raw-name index returns transformed namespace identifiers without crossing views. |
| FR-028 | Resolve an explicitly mapped custom network-to-container reference by raw view plus canonical CIDR, restricted to networkcontainer rows in the referenced kind; slash means no optional peer. Keep container entries' own parent field scalar under D3 and never write computed prefix parents. | E2 observed behavior; E3 root capture; approved D3 | Network-to-container mixed-kind lookup, slash and scalar-parent tests; no container-tree test | Partly met | test_typed_same_kind_peer_from_later_entry; raw slash handling implemented, direct network-root capture still missing. |
| FR-029 | Resolve range/fixed-address reported networks by view plus canonical CIDR, restricted to network rows across the referenced kind's entries; never select a container, use CIDR alone or infer containment. | E4/E5 selected captures; reviewed mixed-kind contract | Same-CIDR/cross-view/wrong-WAPI-type lookup tests | Met | Shipped range source_network reference resolves only network rows inside the shared prefix kind. |
| FR-030 | Build kind/type-aware peer indexes once; validate aggregated cross-kind dependencies, explicit kind order and type compatibility before requests, handling valid self-kind references under FR-052. Do not fetch omitted peers from external systems. | Scope; Design; main dependency graph | Kind-order, wrong-type and lookup-scaling tests | Met | _validate_order and _validate_fields aggregate dependency/type checks; one index build per kind. |
| FR-031 | Stop for unresolved source-backed references, including filtered peers, with separate missing/ambiguous errors identifying the source entry. No skip policy in v1. | Approved D2 | Missing, filtered and ambiguous peer cases | Met | test_missing_required_peer_stops; _reference raises missing/ambiguous peer errors and never skips. |
| FR-032 | Default `allow_empty` to false for each entry; permit genuine completed zero rows only with explicit true after local/server filters, even if another entry of the same kind is nonempty. Keep API behavior flags unchanged. | All E `empty_result_is_valid`; approved D1 | Per-entry opt-in/out and mixed empty/nonempty kind tests | Met | test_empty_entry_guard_is_independent; allow_empty defaults false for every entry. |
| FR-033 | Abort on malformed success bodies, unexpected bare lists, failed pages or missing required row identities regardless of empty policy; incomplete mappings cannot be written to the destination. | Adapter empty-result protection; Design | Partial-extraction and no-destination-write failure tests | Met | test_malformed_pages_stop and collision tests; complete per-kind validation precedes self.add. |
| FR-034 | Treat a range's rejected nonexistent-network filter as HTTP 400; only a genuine successful empty result can mean no ranges. | E4 `range_empty_filter.json` and `range_empty_filter_start_addr.json` | Replay both contrasting captures | Met | test_fake_preserves_captured_range_filter_error and range empty-result capture replay. |
| FR-035 | After cookie authentication, retry 429/502/503/504 and dropped/timed-out connections with one shared five-retry budget per request, excluding TLS and non-retriable 4xx. | Retry rule; no observed override | Labelled mixed-status/connection fault injections | Met | test_mixed_retry_budget, cookie-error cases and TLS exclusion tests. |
| FR-036 | Honor Retry-After seconds or date, stop above 300 seconds with safe reset context when present, otherwise use exponential jitter capped at 60 seconds. | Retry rule; Design | Frozen-time and no-sleep policy tests | Met | test_long_retry_after_stops, test_retry_after_short_value_is_honored and test_long_retry_reports_safe_reset. |
| FR-037 | Use structlog for safe collection/mapping/status/page/retry/timing/totals; never expose URL credentials, auth headers, cookies, tokens, raw queries or unsafe response/exception bodies at any verbosity. | Scope; logging and scope rules | Sentinel redaction tests across default/debug/error paths | Met | test_error_body_and_tokens_do_not_enter_logs; structured logs carry only safe mapping/page/retry metadata. |
| FR-038 | Redact complete error content before truncation, preserve safe unknown-field context and suppress unsafe transport exception chains. | Main contract; Scope | Long-secret, encoded-secret and cursor-error tests | Met | test_initial_ambiguous_fault_stops and test_error_body_and_tokens_do_not_enter_logs; raw server/transport text is excluded. |
| FR-039 | Build API fakes from every named sanitized capture with retained field/type/header semantics, subject to FR-045 fixture shortening; enforce selection, 400 unknown fields, cursor-only continuation and endpoint-specific errors. Do not invent observed behavior for gaps. | Fake rule; All E | Fixture inventory, replay and strict-fake tests | Met | test_every_fixture_is_readable, strict field/cursor/auth fake and captured range error; uncaptured properties fail the fake. |
| FR-040 | Ship and round-trip one example where network and networkcontainer both map to IpamPrefix with equal identifiers, plus canonical /32 fixed addresses; load the real config/generated models, assert both prefix entries survive and the second diff is empty. Import the real adapter; no skipped new tests. | Reviewed shared-kind example; shipped-config rule | Shared-kind generated-model round trip and import tests | Partly met | test_shipped_config_second_diff_is_empty passes with packaged-template generated models; live CLI schema generation has not been performed. |
| FR-041 | Ship example, generated models, adapter docs and public list/sidebar entries plus news fragment; document source-only scope, all settings, required read permissions, deletion limits, defaults and errors. | Project documentation requirements; AGENTS.md | Final docs, CLI, news and schema/config review | Partly met | Example, docs, all list/sidebar entries and Towncrier fragment added; Docusaurus build blocked by missing pnpm. |
| FR-042 | Keep all code/helpers within permitted adapter files and supporting tests/docs/spec paths; draft core issues rather than altering shared loader, models, helpers, CLI or dependencies. | Scope; scope rule | Final changed-path audit | Met | Changed-path scope check after every local commit; no core or dependency changes. |
| FR-043 | Resolve listed capture gaps before claiming those paths verified; evidence additions revise behavior/spec and fixtures together while keeping public content anonymous. | Probe/fake rules; pending captures below | Capture provenance and final requirement audit | Partly met | Capture limitations remain explicit in this specification; no unobserved data is described as capture-verified. |
| FR-045 | Shorten any full-collection capture before publishing a fixture, with consistent synthetic page sizes, tokens and subsets; preserve exact-multiple versus partial terminal behavior without exposing a source total. Record the transformation without original totals. | Public-data constraint; E6 additional captures | Fixture privacy and cursor/paging-shape audit | Met | All fixture body collections shortened; first-page controls and token/error references rewritten consistently. |
| FR-046 | Treat absent fixed-address MAC as optional, allow `match_client` selection/mapping, and keep identity independent of client matching mode. Do not infer a complete enum from row slices. | E5 `s2_ref_fixedaddress_no_mac.json`, `s2_fixedaddress_selected_match_client.json`; observed validation | No-MAC and match-client mapping replay | Met | s2_ref_fixedaddress_no_mac replay and example optional mac mapping; identity remains namespace/address. |
| FR-047 | Read every schema_mapping entry matching a kind, in configuration order, staging the whole kind before publication; do not copy a first-match-only loader. | NetBox loader; repeated IpamIPAddress example; review | Ordered multi-entry loader and shared-kind row-count assertions using invented fixture sizes | Met | test_repeated_kind_loads_both_entries_in_order and the shared-kind generated-model round trip. |
| FR-048 | Require every repeated-kind entry to declare equal nonempty ordered identifiers and compatible shared model field roles; reject omitted/different lists and missing identifier mappings before the first request. | Generator get_identifiers; reviewed contract | First-entry/later-entry mismatch, omitted identifiers and model compatibility tests | Met | test_identifier_mismatch_before_request and required-model-field validation. |
| FR-049 | Address unique names by name, repeated names by name/mapping, and repeated pairs by name/mapping/occurrence; reject ambiguous aliases with valid-key lists and apply each entry's options independently. | Reviewed resource-key contract; no core id extension | Distinct/repeated pair keys, positional options and ambiguity tests | Met | test_ambiguous_entry_options_rejected; canonical keys include occurrence for repeated pairs. |
| FR-050 | Reject duplicate final model identifiers or source refs across entries of a kind; errors identify both canonical entries. Never deduplicate overlapping reads or use WAPI type to bypass model identity collisions. | Reviewed duplicate contract | Cross-entry/filter/type collision tests and separate-kind reuse case | Met | test_final_typed_identifier_collisions_name_both_entries; validated IDs checked before publication. |
| FR-051 | Interpret fields[].reference as a kind; for native WAPI relationship inputs, index all its entries by raw keys plus required WAPI peer type and view, retaining provenance. Other inputs follow FR-054. Multiple matching rows remain an error. | Reviewed kind-reference contract; E2–E5 | Range/address-to-network versus container tests in one prefix kind | Met | Shared-kind range round trip and test_typed_same_kind_peer_from_later_entry; provenance-aware typed index. |
| FR-052 | Support valid nonidentity self-kind references through complete combined staging; other kinds load first, order contains kinds once, and self-kind identity cycles fail before HTTP. Exclude all container-parent-tree logic under D3. | Main dependency graph; reviewed contract; approved D3 | Later-entry custom peer, same-kind identity rejection and aggregated kind-order tests | Met | test_typed_same_kind_peer_from_later_entry and self_identifier rejection; no container-tree implementation. |
| FR-053 | In the shipped fixedaddress-to-BuiltinIPAddress example, transform raw ipv4addr to address with explicit /32, preserve raw network inputs and verify equality with canonical destination SDK strings on the second diff. | Documentation-only IPHost behavior; existing Infrahub destination conversion; review | Transform dependency, IPv4Interface conversion and /32 identifier round trip | Met | test_destination_iphost_conversion_matches_source and /32 generated-model second diff. |
| FR-054 | Resolve non-native relationship inputs, including direct EA paths and transform outputs, after transforms as the peer unique ID; validate against all source-backed rows of the kind, including same-kind rows, and fail unknown IDs. | Adapter relationship contract | Direct/transform/default/missing-peer and joined-ID tests | Met | test_ea_peer_unique_id, test_ea_peer_default_after_transform, test_unknown_ea_peer_with_source_rows_stops, test_generic_same_kind_peer_uses_joined_identifier. |
| FR-055 | Permit a single destination-only declaration without mapping, with explicit identifiers and their fields; exclude it from WAPI and resources options, retain generated models and dependency order, and defer its peer resolution to the destination. Document warnings and preserve existing records under the default diff flags. | Generator, dependency graph, Infrahub destination loader and default diff flags | Destination-only validation and shipped round trip using the real destination loader | Met | test_invalid_destination_only_declaration, test_ea_peer_unique_id, test_source_mapped_empty_peer_kind_does_not_become_destination_only and test_shipped_config_second_diff_is_empty. |
| FR-056 | Treat absent/null/empty relationship inputs as no peer only on optional fields; otherwise fail with entry and field names, after applying transform defaults. | Model requiredness and identifier contract | Optional, required, identifier and transform-default tests | Met | test_absent_ea_peer_is_optional_or_named_error, test_absent_ea_identifier_names_entry_and_field and test_ea_peer_default_after_transform. |
| FR-057 | With verification enabled, use ssl.create_default_context() operating-system roots without adding certifi; an explicit CA file replaces those roots. Keep environment-based Requests authentication/proxies disabled and add no dependency. | Python SSL and Requests transport contract | Inspect the actual mounted adapter, pool and certificate verification configuration without a connection | Met | test_verified_transport_uses_selected_trust_store checks both trust sources and prevents certifi augmentation. |
| FR-058 | For a kind whose entries read network or networkcontainer, publish combined rows in stable ascending raw IPv4 prefix length, preserving source order among equal lengths; keep other kinds unchanged and do not alter kind order or tiers in the adapter. Concurrent destination requests do not guarantee creation order; concurrency one preserves it with default batch size. | Infrahub IPAM create reconciliation; DiffSync/Potenda publication and Infrahub write queue | Observe publication through both engines and actual queued default-sized requests at concurrency one | Met | test_prefix_create_order_is_stable_shortest_first, test_non_prefix_kind_keeps_entry_and_source_order and test_prefix_write_concurrency_one_keeps_order_across_default_batches. |
| FR-059 | Ship explicit kind order placing ranges and addresses after prefixes, and preserve string EA peer identifiers with a final tojson filter; explain native transform types and IPAM create-order costs. | Example configuration and native Jinja transform contract | Shipped round trip for example-site, None, True and 1411 strings, plus explicit-order assertions | Met | test_shipped_config_second_diff_is_empty verifies all four strings and an empty second diff; example and docs show explicit order and site_key tojson. |
| FR-060 | Store shipped range endpoints as Text so SDK rereads match generated string identifiers; validate every example kind through real SDK nodes and the real Infrahub destination loader. | Example schema and SDK attribute conversion contract | Parametrized rereads of all six kinds, including prefix, address and range | Met | test_example_sdk_nodes_load_back_into_generated_models failed for IpamRange with IPv4Address values before changing the endpoint kinds to Text. |
| FR-061 | Treat ChunkedEncodingError as a dropped connection: no initial-auth retry, then the shared five-retry budget; sanitize ContentDecodingError without retrying it. Never include server bytes in either final error. | Requests response-body failure contract | Real loopback HTTP bodies cut mid-chunk, invalid chunk framing, invalid gzip encoding, recovery and mixed status/body exhaustion | Met | test_body_failure_is_sanitized_without_repeating_login, test_cut_body_uses_the_shared_retry_budget and test_cut_body_and_status_share_retry_budget failed before the transport fix. |
| FR-062 | Reject any repeated _ref within one collection read before another request, including fresh cursor tokens and duplicates inside a page; omit refs and tokens from the error. | Complete-extraction identity contract | Same-page and cross-page repeats with changing tokens | Met | test_repeated_row_stops_before_another_request failed before adding read-local identity tracking. |
| FR-063 | Validate username and password Latin-1 encoding before creating a session; name only the affected environment variable in an InfobloxError and do not guess another encoding. | Requests Basic authentication contract | Both credential variables with unencodable synthetic input and sanitized traceback assertions | Met | test_unencodable_credentials_fail_before_session failed before constructor validation. |
| FR-064 | Refuse redirects without following the target or sending another Basic request. | Fixed HTTPS origin and single-login contract | A real loopback HTTP redirect and a subsequent read attempt | Met | test_redirect_is_not_followed_or_reauthenticated passes with redirects disabled and fails when allow_redirects is changed to True. |

## Capture follow-up and fixture preparation

The table below distinguishes available observations from missing evidence. No gap is represented as observed behavior.

| Evidence area | Current evidence and remaining need | Spec impact |
| --- | --- | --- |
| Parent-source data and shared prefix kind | E3 root/nonroot captures establish `network_container: "/"` versus a CIDR, and the E2 observations establish the same network sentinel. A selected network-root row is still needed for a direct E2 scalar/custom-network-reference fixture; the existing root-filter capture is an error. Obtain a coherent view/network/container subset for shared-kind tests without exposing source totals. | FR-028/FR-040/FR-052; preserve scalar parent data, no container-to-container tree tests. Keep the approved vocabulary comment rather than inventing an enum value. |
| Populated EAs | Additional E2/E3/E5 captures show direct/inherited strings and integer values. Range EAs remain `{}` only. Network-view populated EAs, lists, DATE and URL values are not demonstrated by the supplied slices. Add only naturally available examples; do not create attributes or assert verification from documentation. | FR-021–FR-023; types absent from captures remain marked documentation only. |
| Matching-key duplicates and relationships | Observed validation found no duplicates for E2–E5 proposed tuples, same-CIDR cross-view examples, and successful range/fixed-address network resolution. Ask for count-free attestations for view/definition name uniqueness and source `_ref` uniqueness; use coherently anonymized cross-view/collision examples when available. | FR-025–FR-029; runtime duplicate rejection remains mandatory on other systems. Private aggregate totals never enter the spec or fixtures. |
| Terminal and invalid-token behavior | E6's paired exact-multiple/partial sequences now show terminal token absence; E2's invalid-ticket capture now shows 400 and token echo. E1 second-page behavior and individual E2–E5 terminal pages remain unobserved; expiry is not the same as an invalid token. | FR-014/FR-015 and safe error replay. No production fault induction is required. |

Before public fixture publication, shorten every capture that reveals a complete collection, especially E6's page sequences. Derive a small internally consistent subset from existing anonymized rows; adjust first-page `_max_results`, row subsets and anonymized continuation tickets together. Preserve a full-sized terminal page in the exact-multiple case and a short terminal page in the partial case, always with no terminal token. Retain the capture filenames in the behavior copy and document the subset transformation without original lengths/totals. Test fixtures thereby preserve observed shapes and semantics without reproducing inventory size. No source totals, private count report or full capture summary is committed. Fault injections for unobserved transport failures and duplicate defenses are separately labelled synthetic tests, not claimed captures.

Additional known gaps remain explicit: no failed authentication, cookie expiry, naturally observed throttling/reset headers, combined server filters or populated EA list. A naturally available capture can close these without inducing failures or production load; otherwise fault injection is labelled as such and cannot be cited as vendor behavior. Combined filters remain outside v1. Populated anonymous slices can omit referenced peer rows; do not fabricate them or relax peer matching to make a replay pass.

## Success Criteria

Acceptance is demonstrated by the single requirements table: all supported mapped records are read to a valid terminal page, typed fields and same-view peers survive mapping, no incomplete extraction reaches destination writes, and the shipped generated-model second diff is empty. Failures are bounded and actionable without leaking credentials, cookies or cursors. The final audit records each requirement's result and all remaining capture limitations, with the full repository checks named individually.

## Validation and remaining limits

The requirement audit records **57 met and 6 partly met** requirements. Automated
validation uses shortened responses from a live WAPI 2.13.9 system and labelled
fault injections. The suite passes with **740 passed and 9 skipped**; all **127
Infoblox adapter cases pass without skips**. Integration skips require external
services and optional SDK skips are unrelated to this adapter.

| Check | Result |
| --- | --- |
| `uv sync --extra dev` | Passed; dependencies and lockfile unchanged |
| `uv run invoke format` | Passed |
| `uv run rumdl check .` | Passed |
| `uv run invoke lint` | Markdown and Ruff pass, then Pylint stops on existing findings in files this change does not touch |
| `uv run ruff format --check .`, `uv run ruff check .`, `uv run ty check .`, `uv run yamllint .` | Passed |
| `uv run pylint infrahub_sync/` | Existing shared-module and optional-import findings; rating 9.63/10 |
| Pylint on both Infoblox adapter modules | Passed, 10.00/10; no findings in the new modules |
| `uv run pytest -q -rs` with live-service environment variables unset | Passed: 740 passed, 9 skipped |
| `uv run pytest -q -rs tests/adapters/test_infobloxsync*.py` | Passed: 127 passed, zero skipped |
| Targeted `rumdl check --no-exclude` on the adapter Markdown/MDX files | Passed |
| `uv run infrahub-sync --help` and `uv run infrahub-sync list --directory examples/` | Passed |
| `uv run invoke docs.generate` | Passed |
| `uv run invoke docs.docusaurus` | Blocked: `pnpm: command not found` |
| `uv run python examples/infobloxsync_to_infrahub/render_offline.py` | Passed; uses the packaged generator templates |
| Live `generate`, `diff`, `sync` and second `diff` with a separate project configuration | Passed on 2026-12-29 at `a3a5513d`, before the current fixes; the second diff reported no differences |
| Live run of the shipped example | Not run |
| `changelog/+infobloxsync.added.md`, adapter lists and sidebar | Present |
| `git diff --check` and adapter-only changed-path audit | Passed |

Normal CLI generation fetches the Infrahub schema API and needs a running
endpoint, credentials and the loaded example schema. The offline renderer uses
an explicitly expanded minimal schema and verifies the template/mapping
contract; it does not validate a deployed schema. No source or destination
service was contacted during automated validation.

Real SDK rereads cover every example kind using the shipped schema expanded by
the offline renderer. Real loopback HTTP tests cover cut bodies, malformed
chunk framing, invalid content encoding and redirects; none is claimed as a
vendor capture. Duplicate-row and unencodable-credential tests confirm safe
early failures. The source publication tests and a real destination write-queue
test confirm ordering across default-sized batches with `write_concurrency: 1`.
These additions were validated offline; no new live run was performed.

The live run at `a3a5513d` used a separate configuration before these fixes,
read WAPI 2.13.9 and wrote to Infrahub 1.12.5. It created network
views, networks, network containers and fixed addresses without errors. Ranges,
extensible attribute definitions and the shipped example were not part of it.

Capture gaps remain for expiry-specific errors, EA lists/DATE/URL values,
populated view/range EAs and a direct network-root row. Fault injection is not
presented as vendor evidence. Generated model `local_id` shadow warnings follow
the existing generator pattern; shared templates and mixins are unchanged.

**Documentation only:** WAPI supports multiple search conditions combined with
AND; the adapter's single-server-filter rule reflects missing combined-filter
captures, not a WAPI limit. See the [WAPI GET arguments](https://docs.infoblox.com/download/attachments/15433773/Infoblox%20NIOS%20WAPI%209.x%20Reference%20Guide.pdf#page=16).

## Not decided yet

None. D1–D3 are recorded under Design decisions.
