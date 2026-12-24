# Feature Specification: FortiManager Source Adapter

**Feature Branch**: `feat/fortimanager-adapter`

**Created**: 2026-12-02

**Status**: Draft

**Input**: A network security team keeps its FortiGate inventory in FortiManager. They want the FortiManager, its
administrative domains (ADOMs), the FortiGates in those ADOMs and the FortiGates' VDOMs in Infrahub, so that
firewall policies modelled in Infrahub can point at real FortiGates and VDOMs.

**API behavior**: every endpoint below has an entry in [api-behavior.yml](./api-behavior.yml), written from live
captures of FortiManager 7.4. Where the captures and the Fortinet documentation disagree, this spec follows the
captures.

## Scope

In scope for this version:

- Read the FortiManager's own status, its ADOMs, the FortiGates in each ADOM and each FortiGate's VDOMs.
- Read each FortiGate's interfaces and each VDOM's FortiGate security zones (added 2026-12-09, User Story 3).
- Read each ADOM's normalized interfaces and resolve their per-device mappings to the interfaces and zones read
  (added 2026-12-09, User Story 4).
- Read each ADOM's policy packages and their install targets, and choose with FortiManager's package status the one
  package each VDOM runs (added 2026-12-14, User Story 5).
- Read each package's policies, the policy blocks they place, and the ADOM firewall objects those policies name
  (addresses, address groups, VIPs, services, service groups, internet service names), and keep the ones the
  destination schema can hold (added 2026-12-23, User Story 6).
- Return FortiManager's field values as the API sends them. Value conversions (for example `ha_mode` 0 or 1 to a
  destination dropdown) belong in the sync configuration's `transforms`, not in the adapter.

Out of scope for this version:

- IPv6 objects and policies, VIP groups, internet service groups and custom internet services, users and user
  groups, schedules and security profiles as objects (a policy keeps the profile names as text).
- The FortiGuard internet service database: an internet service is created from the name a policy uses, without
  its Fortinet ID.
- The package status as data: it is read only to choose `protected_vdoms` and is not returned.
- The model (platform) mappings of normalized interfaces: they name FortiGate models, and device types are not read.
- Device types, serial numbers and firmware versions.
- Any write to FortiManager. The adapter is a source only.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Load FortiManager, ADOMs, FortiGates and VDOMs and view the differences (Priority: P1)

An engineer writes a sync configuration that names FortiManager as the source and maps four resources (`status`,
`adom`, `device`, `vdom`) to Infrahub kinds. They run `diff` to view what a sync would create or update in an
Infrahub branch before anything is written, then run `sync`.

**Why this priority**: it is the smallest piece that gives the team value, and every later resource (interfaces,
objects, policies) depends on the FortiGates and VDOMs being in Infrahub.

**Independent Test**: with the redacted captures served by the test fake, `infrahub-sync diff` lists one
FortiManager, the configured ADOMs, every FortiGate in those ADOMs and one VDOM per entry in each FortiGate's
`vdom` list.

**Acceptance Scenarios**:

1. **Given** a sync configuration with `adoms` set to three ADOM names, **When** the engineer runs `diff`,
   **Then** the diff lists those three ADOMs and no other, and every FortiGate of those three ADOMs.
2. **Given** an ADOM with 120 FortiGates, **When** the adapter reads it with a page size of 50, **Then** it reads
   three pages and loads 120 device records.
3. **Given** a completed sync and no change in FortiManager, **When** the engineer runs `diff` again, **Then** the
   diff shows no change.

### User Story 2 - Run the sync safely against a production FortiManager (Priority: P1)

The FortiManager is a production system shared with other integrations. The engineer needs the adapter to send
read requests only, to log out at the end of every run, and to never load or log credential fields.

**Acceptance Scenarios**:

1. **Given** any run, **When** the adapter sends a request, **Then** the JSON-RPC method is `get`, except the
   login (`exec` on `sys/login/user`) and the logout (`exec` on `sys/logout`).
2. **Given** a run that fails after login, **When** the adapter stops, **Then** it still sends the logout.
3. **Given** a device read, **When** the adapter builds the request, **Then** `fields` names only the fields the
   sync configuration maps plus the fields the adapter needs (`name`, `oid`, `vdom`), so `adm_pass`, `psk` and
   `private_key` are never requested.

### User Story 3 - Load FortiGate interfaces and security zones (Priority: P1)

A network engineer adds the FortiGate interfaces and the FortiGate security zones of the synced FortiGates to the
sync, so that Infrahub holds the interfaces and zones that policies refer to.

**Acceptance Scenarios**:

1. **Given** a sync configuration that maps the `interface` and `zone` resources, **When** the engineer runs
   `diff`, **Then** the diff lists every interface of every FortiGate read, and every security zone of every VDOM
   of those FortiGates, with each zone's member interface names.
2. **Given** the same configuration, **When** the configuration maps neither `interface` nor `zone`, **Then** the
   adapter sends no interface or zone request.

### User Story 4 - Load normalized interfaces and their per-device mappings (Priority: P1)

A network engineer adds the ADOMs' normalized interfaces to the sync, each linked to the FortiGate interfaces and
security zones its per-device mappings name, so that Infrahub can resolve the interface names policies use.

**Acceptance Scenarios**:

1. **Given** a sync configuration that maps the `normalized_interface` resource, **When** the engineer runs
   `diff`, **Then** the diff lists every normalized interface of every ADOM read, FortiManager's built-in ones
   included.
2. **Given** a per-device mapping whose local name is an interface of that VDOM, **Then** the row lists that
   interface in `mapped_interfaces`; **given** one whose local name is only a zone of that VDOM, **Then** it lists
   that zone in `mapped_zones`; **given** one whose local name is neither, **Then** it lists it in neither and the
   run logs a warning with the number of such mappings.

### User Story 5 - Load policy packages and the VDOMs they protect (Priority: P1)

A network engineer adds the ADOMs' policy packages to the sync, each linked to the VDOMs it runs on, so that
Infrahub knows which package enforces the traffic of each VDOM.

**Acceptance Scenarios**:

1. **Given** a sync configuration that maps the `package` resource, **When** the engineer runs `diff`, **Then** the
   diff lists every policy package of every ADOM read, packages without install targets included.
2. **Given** a VDOM that is an install target of two packages of its ADOM, and a package status row for that VDOM
   that names one of them, **Then** only that package lists the VDOM in `protected_vdoms`, both list it in
   `install_targets`, and the run logs one warning with the number of such VDOMs.
3. **Given** a package inside folders, **Then** its row has `path` `<folder>/<subfolder>/<name>` and `folder_path`
   `<folder>/<subfolder>`.

### User Story 6 - Load each package's policies and the firewall objects they use (Priority: P1)

A network security engineer adds the policies of each policy package to the sync, with the addresses, address groups,
VIPs, services, service groups and internet services they name, so that Infrahub holds the rules each package
enforces, in FortiManager's order.

**Acceptance Scenarios**:

1. **Given** a sync configuration that maps the `policy` resource, **When** the engineer runs `diff`, **Then** the
   diff lists every policy of every package that the destination schema can hold, policy block policies included at
   the block's position, with `order` 10, 20, 30 and so on.
2. **Given** a policy that names an object the destination cannot hold (an IPv6 address, a geography address, a VIP
   with port forwarding), **Then** the policy is not kept, and the run logs, for the ADOM, one warning with the
   number of objects and policies not kept per reason.
3. **Given** a policy whose interface name is a FortiGate interface or zone, **Then** the rule points at the one
   normalized interface that maps it on every VDOM the policy applies to, or the policy is not kept.

### Edge Cases

- The FortiManager hostname answers `/jsonrpc` with HTTP 503 and an Apache HTML page, while the IP address
  answers normally (captures `login.json`, `login_retry.json`, `login_ip.json`). The adapter reports the HTTP
  status and says that the JSON-RPC answer was not JSON; the docs page tells the operator to try the IP address.
- The certificate does not match the IP address, so the operator may need to turn TLS verification off.
- The certificate is issued by the customer's own certificate authority, which Python Requests does not trust by
  default. The operator sets `verify_ssl` or `FORTIMANAGER_CA_BUNDLE` to a CA bundle file (FR-039).
- With verification off, urllib3 warns on every request (two log lines each), hundreds of warnings in one run. The
  adapter logs one warning instead (FR-040).
- An unknown URL and a forbidden URL both return status code -11. The error message names the URL and says that
  -11 can mean either.
- A session works only on the network path it logged in on. A client with several network paths, where each new
  TCP connection can take another path, gets -11 on a read once the HTTP client opens a new connection. The
  adapter logs in again and repeats the read once (FR-038).
- An ADOM listed in `adoms` that does not exist in FortiManager stops the run with an error naming it.
- An ADOM with no FortiGates returns `data: []`; that is a valid empty result for `device`.
- A FortiGate in an HA cluster is one device record (`ha_mode` 1) with its members in `ha_slave`; it gives one
  `device` row.
- A VDOM with no security zone returns `data: []` on the zone URL; that is a valid empty result. A device whose
  interface list is empty stops the run with an error naming the device.
- Interface records carry credential fields (`password`, `eap-password`, `pptp-password`) and certificate names
  (`eap-ca-cert`, `eap-user-cert`); the adapter never requests or keeps the credential fields.
- Device and VDOM names can hold characters that are not URL-safe; they are percent-encoded in the URL.
- On the live system, some per-device mappings name a local interface that the FortiGate no longer has
  (probe of 2026-12-09). They are dropped from the row, counted in one warning, and listed (up to 5) in it.
- A `_scope` member with no `vdom` means the `root` VDOM.
- FortiManager field names hold hyphens (`default-mapping`, `defmap-intf`), which a Jinja variable name cannot.
- Several packages can list the same VDOM as an install target. The FortiGate runs only the package installed last,
  which FortiManager's package status names (probe of 2026-12-14). Each (device, VDOM) has at most one status row.
- Some install targets have no package status row (probe of 2026-12-14).
- A package with no install target has no `scope member` key at all.
- Package names are unique within an ADOM only: the same name can exist in several ADOMs, and a name can contain `/`.
  The adapter returns the name unchanged; the destination name is built in the sync configuration.
- Package status values seen on the live system: `installed`, `modified`, `conflict`, `out of sync`, `unknown`. The
  adapter uses only `dev`, `vdom` and `pkg`, whatever the status value.
- FortiManager returns enum values of the firewall tables as integers (address `type` 0, 1, 2, 15, 20; service
  `protocol` 1, 2, 5, 6; policy `action`, `status`, `logtraffic`, the `*-negate` flags; anonymized captures of
  2026-12-23). `ip-version-type` (`ipv4`) and `policy-behaviour-type` (`standard`) arrive as text. The adapter
  requests these tables with `verbose: 1`, which the Fortinet documentation describes as returning enum names; this
  is not captured yet. An integer that still arrives is not tied to a name.
- Fields that are not set are absent from the row (a policy without a name has no `name` key); a service lists
  them in `unset attrs` (for example `icmptype`).
- `extip` and `mappedip` of a VIP are lists of text, each an address or a range (`a-b`).
- Package policy lists hold block placements: rows with `_policy_block` set to the block name and every match list
  empty. No block content was captured; the block's policies are assumed to have the shape of package policies.
- Policies read without `option: ["scope member"]` have no `_scope`.
- Objects can carry per-device values in `dynamic_mapping`.
- No package on the live system is inside a folder. The folder shape (`type` `folder`, children in `subobj`) comes
  from the Fortinet documentation and the customer repository's reader, not from a capture.

## Requirements *(mandatory)*

### Resources

| Resource | Endpoint (`api-behavior.yml` entry) | One row per | `local_id` | Added by the adapter |
| -------- | ----------------------------------- | ----------- | ---------- | -------------------- |
| `status` | `sys/status` | the FortiManager (one row) | `Serial Number` | nothing |
| `adom` | `dvmdb/adom` | ADOM, limited to `adoms` when set | `oid` | nothing |
| `device` | `dvmdb/adom/{adom}/device`, for each ADOM read | FortiGate | `oid` | `adom`: the ADOM name the row was read from |
| `vdom` | the `vdom` list inside each `device` row (no extra request) | VDOM | `<device oid>/<vdom oid>` | `device`: the device `name`; `adom`: the ADOM name |
| `interface` | `pm/config/device/{device}/global/system/interface`, for each `device` row | interface | `<device oid>/<interface name>` | `device`: the device `name`; `adom`: the ADOM name |
| `zone` | `pm/config/device/{device}/vdom/{vdom}/system/zone`, for each `vdom` row | security zone | `<device oid>/<vdom name>/<zone name>` | `device`: the device `name`; `vdom`: the VDOM `name`; `adom`: the ADOM name |
| `normalized_interface` | `pm/config/adom/{adom}/obj/dynamic/interface`, for each `adom` row | normalized interface | `<adom oid>/<name>` | `adom`: the ADOM name; `mapped_interfaces`, `mapped_zones` (see below) |
| `package` | `pm/pkg/adom/{adom}` and `pm/config/adom/{adom}/_package/status`, for each `adom` row | policy package | `<adom oid>/<package oid>` | `adom`: the ADOM name; `path`, `folder_path`, `install_targets`, `protected_vdoms` (see below) |
| `address` | `pm/config/adom/{adom}/obj/firewall/address` | IPv4 address kept | `<adom oid>/<name>` | `adom`, `address_type`, `prefix`, `address`, `start_address`, `end_address`; `fqdn` in lower case |
| `vip` | `.../obj/firewall/vip` | VIP kept | `<adom oid>/<name>` | `adom`, `external_ip`, `mapped_ip` |
| `address_group` | `.../obj/firewall/addrgrp`; `address6`, `addrgrp6`, `vipgrp` only for their names | address group kept | `<adom oid>/<name>` | `adom`, `members` (sorted names) |
| `service` | `.../obj/firewall/service/custom` | custom service kept | `<adom oid>/<name>` | `adom`, `service_protocol`, `tcp_ports`, `udp_ports`, `icmp_type`, `predefined` |
| `service_group` | `.../obj/firewall/service/group` | service group kept | `<adom oid>/<name>` | `adom`, `members` (sorted names) |
| `policy` | `pm/config/adom/{adom}/pkg/{package path}/firewall/policy` for each `package` row, and `pm/config/adom/{adom}/pblock/{block}/firewall/policy` once per placed block | policy kept | `<package local_id>/[<block>/]<policyid>` | see below |
| `internet_service` | none: from the kept policies | distinct internet service name per ADOM | `<adom oid>/<name>` | `adom`, `name`, `fortinet_id` (null) |

The interface row keeps its own `vdom` field as FortiManager sends it (a list holding one VDOM name). The zone row
has no VDOM field of its own; the adapter adds `vdom`. A zone's `interface` field is the list of its member
interface names.

`mapped_interfaces` and `mapped_zones` resolve the normalized interface's `dynamic_mapping`: for each entry, each
`_scope` member (`name`: device, `vdom`: VDOM, `root` when empty) and each name in `local-intf`, the adapter adds
`[device, vdom, name]` to `mapped_interfaces` when the `interface` rows hold an interface of that name on that device
whose `vdom` list names that VDOM, else to `mapped_zones` when the `zone` rows hold a zone of that name on that
device and VDOM, else to neither. Both lists keep FortiManager's order and have no duplicates; `dynamic_mapping`
itself stays in the row unchanged.

A `package` row is a node of the ADOM's package tree whose `type` is not `folder`. A folder node is not a row: its
children, in `subobj`, are read in turn, nested folders included. `path` is the folder names and the package name
joined with `/`; `folder_path` is the folder names joined with `/`, or null for a package at the top of the tree.
`package settings` stays in the row unchanged (integers under hyphenated keys, read with `record`).

`install_targets` lists the package's `scope member` entries as `[device, vdom]`, in FortiManager's order, without
duplicates; a missing `scope member` gives `[]`. An entry without `vdom` whose `name` is a device of that ADOM's
`device` rows means `[device, "root"]`; any other entry without `vdom` (a device group) is left out and counted in
the warning of FR-036.

`protected_vdoms` is `install_targets` minus the pairs that another package of the same ADOM runs: when a pair is an
install target of two or more packages of the ADOM, it stays only in the package whose `name` or `path` equals the
`pkg` of the package status row for that `dev` and `vdom`. When the status row names none of those packages, or more
than one (the status holds no folder, so two packages with the same name in different folders both match), the pair
stays in all of them and the conflict is not counted as resolved.

A `policy` row is a package policy, or a policy of a block that the package places: a row with `_policy_block` is
replaced by the block's policies, at its position. The adapter adds `order` (position × 10 from 10, every policy
counted), `rule_name` (the name, or the `policyid` as text; a repeated name gets the `policyid` in parentheses appended), `rule_action`
(`allow`, `deny`), `enabled`, `nat_enabled`, `log_traffic`, `section` (`global-label`), `schedule_name`, the six
profile names, `install_on` (`[device, vdom]` pairs from `_scope`), `source_interfaces` and
`destination_interfaces` (normalized interface names), `sources`, `destinations` and `services` (names, internet
service names included), `internet_services`, `adom`, `package`, `package_path` and `block`. Every list is sorted.
The keep rules and the interface resolution are those of the docs page, section "Firewall objects and policies".

### Adapter settings

| Setting | Required | Default | Meaning |
| ------- | -------- | ------- | ------- |
| `url` | yes | | Base URL, for example `https://192.0.2.10`. The adapter posts to `<url>/jsonrpc`. Environment variable `FORTIMANAGER_URL`, which takes precedence. |
| `username`, `password` | yes, unless `token` | | Session login. Read from settings or the environment variables `FORTIMANAGER_USERNAME` and `FORTIMANAGER_PASSWORD`. |
| `token` | yes, unless `username` and `password` | | API key sent as `Authorization: Bearer <token>`; no login or logout. Environment variable `FORTIMANAGER_TOKEN`. When both are set, `token` wins. |
| `verify_ssl` | no | `true` | TLS certificate verification: `true`, `false`, or the path of a CA bundle file. Environment variable `FORTIMANAGER_CA_BUNDLE`, which takes precedence. |
| `adoms` | no | all ADOMs | ADOM names to read. Set in the `settings` of the source in the sync project's `config.yml`. |
| `page_size` | no | `50` | The `count` of `range`. 50 is the page size the captures used. |
| `timeout` | no | `120` | Seconds per request. |
| `max_relogins` | no | `5` | Non-negative integer: the most new logins per client after a read answers -11 (FR-038). `0` turns them off. |
| `resources` | no | none | Per-resource `filters`, applied before any other resource reads the records (firewall resources included). |

### Functional Requirements

| ID | Requirement | Source | Test |
| -- | ----------- | ------ | ---- |
| FR-001 | Every request is `POST <url>/jsonrpc` with `{"id", "method", "params": [{"url", ...}], "session"}`; the session token is sent in the body after a session login | `api-behavior.yml`, all entries, `required_headers` | `test_request_shape` |
| FR-002 | The client sends only `get`, plus `exec` on `sys/login/user` and `sys/logout`, and refuses any other method or URL before sending | User Story 2 | `test_client_refuses_write_methods` |
| FR-003 | After a session login, the adapter logs out at the end of the run, also when the run fails. A failed logout is logged as a warning and neither replaces the read error nor fails a run whose reads succeeded | User Story 2 | `test_logout_after_failure` |
| FR-004 | A result whose `status.code` is not 0 raises an error naming the URL, the code and the message; for -11 the message says it can mean an unknown URL or a missing permission | `api-behavior.yml`, `sys/status` capture `sys_status__unknown_url.json` | `test_jsonrpc_error_raises` |
| FR-005 | An HTTP answer that is not JSON raises an error with the HTTP status and the first 200 characters of the body | Edge case, captures `login.json`, `login_retry.json` | `test_html_503_raises_clear_error` |
| FR-006 | Lists are paged with `range: [offset, page_size]`; a page shorter than `page_size` ends the read; a page of `data: []` ends the read | `api-behavior.yml`, `dvmdb/adom` and `dvmdb/adom/{adom}/device`, `pagination` | `test_pagination_stops_on_short_page` |
| FR-007 | `status` and `adom` raise on an empty result or a missing `data` key; `device` accepts `data: []` | `empty_result_is_valid` of each entry | `test_empty_results` |
| FR-008 | `adoms` limits the ADOMs read; an empty `adoms` list is rejected; an ADOM in `adoms` that `dvmdb/adom` does not return stops the run with an error naming it | Scope, edge cases | `test_adoms_setting` |
| FR-009 | `device` requests send `fields` with the mapped top-level fields plus `name`, `oid` and `vdom`; the adapter also drops `adm_pass`, `adm_usr`, `psk` and `private_key` from every row it receives | `api-behavior.yml`, `dvmdb/adom/{adom}/device`, `field_selection`; probe report: credential fields | `test_device_fields_exclude_credentials` |
| FR-010 | `vdom` rows come from the `vdom` list of each device row, with `device` and `adom` added, and no extra request | api-behavior.yml header: VDOMs inline | `test_vdom_rows_from_device` |
| FR-011 | Field values are passed as the API sends them, types included (`ha_mode` stays an integer) | Scope | `test_values_unchanged` |
| FR-012 | Every record carries `local_id` as a string, as in the Resources table | Adapter contract on `main` | `test_local_id` |
| FR-013 | The HTTP client uses the default retry policy (429, 502, 503, 504 and dropped or timed-out connections, one shared budget, exponential backoff with jitter capped at 60 s, no retry of TLS errors). No `Retry-After` header was observed, so the backoff applies | Default retry policy; `rate_limit` of each entry | `test_retry_policy` |
| FR-014 | Filters and transforms from the sync configuration apply on the source side only | Adapter contract on `main` | `test_transforms_source_side` |
| FR-015 | `FortimanagersyncModel` raises `NotImplementedError` from `create`, `update` and `delete` | Adapter contract on `main` | `test_model_is_read_only` |
| FR-016 | No password, session token or API key appears in logs or error messages | User Story 2 | `test_secrets_not_logged` |
| FR-017 | With `token` set, every request carries `Authorization: Bearer <token>`, no `session` in the body, and no login or logout is sent | Adapter settings | `test_token_auth` |
| FR-018 | Fixtures, tests, examples and docs contain no customer value | Implementation constraints | leak search against the term list before each commit |
| FR-019 | FR-002 also allows `get` on `pm/config/device/{device}/global/system/interface` and `pm/config/device/{device}/vdom/{vdom}/system/zone`, each path segment one percent-encoded name | User Story 3, `api-behavior.yml` | `test_client_refuses_write_methods`, `test_interface_and_zone_urls` |
| FR-020 | `interface` and `zone` are read only for the devices and VDOMs of the `device` and `vdom` resources (so `adoms` limits them too), one paged request per device and per VDOM, and only when the configuration maps that resource | User Story 3, scenario 2 | `test_interface_zone_requests` |
| FR-021 | `device`, `interface` and `zone` requests send `fields`: the resource's key fields (`device`: `name`, `oid`, `vdom`; `interface`: `name`, `vdom`; `zone`: `name`), the top-level part of every mapped field, every filter field, and every variable that a transform expression reads, including mapped fields a transform writes (a transform that returns `None` keeps the record's value, and FortiManager ignores requested fields that do not exist); minus the fields the adapter adds (`adom`, `device`, `vdom` on zones, `local_id`), minus credential fields | `api-behavior.yml`, `field_selection`; live test of 2026-12-04 (`ha_mode` read only by a transform) | `test_device_fields_include_transform_and_filter_inputs`, `test_interface_zone_fields` |
| FR-022 | The adapter drops `adm_pass`, `adm_usr`, `psk`, `private_key`, `password`, `eap-password` and `pptp-password` from every row it receives | Probe of 2026-12-09, interface captures | `test_device_fields_exclude_credentials`, `test_interface_credentials_dropped` |
| FR-023 | `zone` accepts `data: []`; `interface` raises on an empty list or a missing `data` key, naming the device | `empty_result_is_valid` of each entry | `test_empty_results` |
| FR-024 | Source-side transforms can use the Jinja filter `fmg_keys`: `names \| fmg_keys(part, ...)` returns, for each name in the list, the given parts and the name joined with `__` (the infrahub-sync unique ID of a node whose identifiers are those parts and the name); `None` gives `[]`. It is the only filter the adapter adds and it does not change FortiManager values | Mapping a zone's members (`[vdom, name]` identifiers of the interface) | `test_fmg_keys_filter` |
| FR-025 | FR-002 also allows `get` on `pm/config/adom/{adom}/obj/dynamic/interface`, the ADOM name percent-encoded | User Story 4, `api-behavior.yml` | `test_client_refuses_write_methods`, `test_normalized_interface_url` |
| FR-026 | `normalized_interface` is read for each ADOM of the `adom` resource, paged, without `fields` (on this URL `fields` does not reliably limit the row; probe report finding 2), and only when the configuration maps it | User Story 4, scenario 1 | `test_normalized_interface_requests` |
| FR-027 | Loading `normalized_interface` reads the `interface` and `zone` resources (from the cache when already read) and adds `mapped_interfaces` and `mapped_zones` as described under Resources | User Story 4, scenario 2; the customer repository's importer resolves a local name to the interface first, then the zone | `test_normalized_interface_mappings` |
| FR-028 | Per-device mappings that resolve to neither are dropped from both lists and reported in one warning per run: their number and up to 5 `device/vdom/name` examples | Edge cases | `test_unresolved_mappings_warning` |
| FR-029 | Source-side transform expressions can read the whole row as `record` (for example `record['defmap-intf']`), for fields whose names a Jinja variable cannot hold. A resource whose mapping uses `record` in any transform is requested without `fields` | Edge cases | `test_record_in_transforms` |
| FR-030 | `normalized_interface` accepts `data: []` | `empty_result_is_valid` | `test_empty_results` |
| FR-031 | FR-002 also allows `get` on `pm/pkg/adom/{adom}` and `pm/config/adom/{adom}/_package/status`, the ADOM name percent-encoded | User Story 5, `api-behavior.yml` | `test_client_refuses_write_methods`, `test_package_urls` |
| FR-032 | `package` is read for each ADOM of the `adom` resource, and only when the configuration maps it: the package tree paged without `fields`, and the package status in one request without `range` or `fields` | User Story 5, scenario 1; probe of 2026-12-14 | `test_package_requests` |
| FR-033 | Package rows, `path` and `folder_path` come from the tree as described under Resources, folders flattened at any depth | User Story 5, scenario 3 | `test_package_folders` |
| FR-034 | `install_targets` is built as described under Resources. Loading `package` reads the `device` resource (from the cache when already read) only when a `scope member` entry has no `vdom` | User Story 5; the customer repository's reader treats a missing `vdom` as `root` | `test_package_install_targets` |
| FR-035 | `protected_vdoms` is built as described under Resources | User Story 5, scenario 2; the FortiGate runs the package installed last | `test_package_protected_vdoms` |
| FR-036 | One warning per run reports: the number of (device, VDOM) pairs that are install targets of two or more packages, of which the number resolved by the package status, with up to 5 `adom/device/vdom` examples naming the kept and dropped packages; and the number of device group entries left out | Edge cases | `test_package_warning` |
| FR-037 | The package tree and the package status accept `data: []` | `empty_result_is_valid` | `test_empty_results` |
| FR-038 | With session authentication, a `get` that answers -11 drops the session without a logout, logs in again and sends the same request once more; a second -11 raises as in FR-004. At most `max_relogins` new logins per client; then -11 raises. Never for `sys/login/user`, `sys/logout` or `token` authentication. A failed new login raises at once. One warning per new login gives the endpoint, the count and the cap; FR-016 also covers the new session token | Edge cases; `api-behavior.yml` header | `test_relogin_after_refused_session`, `test_relogin_repeat_refused_raises`, `test_relogin_cap`, `test_token_auth_never_relogins`, `test_failed_relogin_raises_at_once`, `test_relogin_sessions_redacted`, `test_max_relogins_validated` |
| FR-039 | `verify_ssl` is `true`, `false` or the path of an existing file, passed to Requests as `verify`; `FORTIMANAGER_CA_BUNDLE` takes precedence over the setting. Any other value, an empty string or a path that is not a file raises `ValueError` | Edge cases | `test_verify_ssl_reaches_requests`, `test_ca_bundle_environment_overrides_setting`, `test_verify_ssl_validated`, `test_ca_bundle_environment_validated` |
| FR-040 | With `verify_ssl: false`, the client ignores urllib3's `InsecureRequestWarning` around its own requests only, and logs one warning per client, before its first request, that names `verify_ssl` and `FORTIMANAGER_CA_BUNDLE` | Edge cases | `test_verification_off_warns_once`, `test_verification_on_does_not_warn` |
| FR-042 | FR-002 also allows `get` on `pm/config/adom/{adom}/obj/firewall/{address,addrgrp,address6,addrgrp6,vip,vipgrp,service/custom,service/group}`, `pm/config/adom/{adom}/pkg/{folder or package}/.../firewall/policy` and `pm/config/adom/{adom}/pblock/{block}/firewall/policy`, each segment one percent-encoded name | User Story 6 | `test_client_refuses_write_methods`, `test_firewall_urls_allowed` |
| FR-043 | Each table is read once per ADOM, paged, without `fields`, with `verbose: 1`; policy and block reads also send `option: ["scope member"]`; a block placed in several packages is read once; a table is read only when a mapped resource needs it | User Story 6; anonymized captures of 2026-12-23 | `test_firewall_tables_read_once_per_adom`, `test_firewall_reads_only_needed_tables`, `test_firewall_not_read_when_unmapped`, `test_firewall_large_table_paging_and_short_logs` |
| FR-044 | Address, group, service, VIP mappings and their not-kept reasons as in the docs page | User Story 6 | `test_address_mapping`, `test_address_subnet_forms`, `test_address_not_kept_reasons`, `test_address_group_mapping`, `test_group_verdicts_cycles_and_depth`, `test_service_mapping`, `test_service_and_group_not_kept`, `test_vip_mapping` |
| FR-045 | Block placements, `order`, `rule_name` and the policy fields as described under Resources | User Story 6, scenario 1 | `test_policy_order_and_blocks`, `test_policy_names_and_duplicates`, `test_policy_fields`, `test_policy_install_on` |
| FR-046 | Interface resolution: `any`, a normalized interface name, the per-device mapping, then the default mapping, on every VDOM of `install_on` or the package's install targets; none or several is not kept | User Story 6, scenario 3 | `test_policy_interface_resolution`, `test_policy_interface_conflicts`, `test_policy_interface_differs_per_vdom`, `test_default_mapping_skipped_on_vdom_with_own_mapping` |
| FR-047 | Policy not-kept reasons as in the docs page; internet services from the kept policies only | User Story 6, scenario 2 | `test_policy_not_kept_warning`, `test_policy_reason_per_field`, `test_internet_services` |
| FR-048 | Per ADOM, one info line with the counts kept and of objects with per-device values, and one warning with the counts not kept per resource and reason; per-record reasons at debug level only | User Story 6, scenario 2 | `test_policy_not_kept_warning`, `test_firewall_logs_per_adom`, `test_firewall_large_table_paging_and_short_logs` |
| FR-049 | Empty firewall tables are valid; a block placement without a block name raises, naming the package URL | `empty_result_is_valid` | `test_firewall_empty_tables`, `test_policy_block_placement_without_name` |
| FR-041 | A TLS failure raises an error with the OpenSSL reason from the exception chain: the `verify_message` of `ssl.SSLCertVerificationError`, else the `ssl.SSLError` message. The reason is redacted, on one line and at most 200 characters. A certificate verification failure with verification on also names `verify_ssl` and `FORTIMANAGER_CA_BUNDLE` | Edge cases | `test_tls_verification_failure_reason`, `test_tls_protocol_failure_reason`, `test_tls_reason_redacted_and_bounded` |

### Key Entities

- **FortiManager status**: one record per FortiManager, keyed by `Serial Number`; carries `Hostname`, `Version`
  and the other `sys/status` keys as returned (keys contain spaces).
- **ADOM**: `name`, `oid`, `workspace_mode` (integer, 0 = off) and the other `dvmdb/adom` fields.
- **Device (FortiGate)**: `name`, `oid`, `ha_mode` (integer), `ha_slave`, `vdom` and the mapped fields, plus the
  added `adom`.
- **VDOM**: `name`, `oid` and the other fields of a `vdom` list entry, plus the added `device` and `adom`.
- **Interface**: `name`, `type` (integer: 0 physical, 1 vlan, 2 aggregate, 3 redundant, 4 tunnel, 6 vdom-link,
  7 loopback, 8 switch, 9 hard-switch, and others; FortiManager `option: "syntax"` of 2026-12-09), `vdom` (list of
  one name), `interface` (parent of a VLAN, bound interface of a tunnel; list), `member` (members of an
  aggregate; list), `ip` (`[address, netmask]`), plus the added `device` and `adom`.
- **Security zone**: `name`, `intrazone` (integer: 0 allow, 1 deny), `interface` (list of member interface
  names), plus the added `device`, `vdom` and `adom`.
- **Normalized interface**: `name`, `default-mapping` (integer, 1 = on), `defmap-intf` (local name used by default;
  can be set while `default-mapping` is 0), `dynamic_mapping` (list of per-device mappings, each with `_scope` and
  `local-intf`, or null), `platform_mapping` (list of model mappings), plus the added `adom`, `mapped_interfaces`
  and `mapped_zones`. FortiManager's built-in normalized interfaces (most of the rows on the live system) carry only
  `platform_mapping`.
- **Policy package**: `name`, `oid`, `obj ver`, `type` (`pkg`; `folder` for a folder node, with its children in
  `subobj`), `package settings` (integers under hyphenated keys: `central-nat` and `consolidated-firewall-mode`,
  1 = on; `ngfw-mode`, 0 = profile-based; `fwpolicy-implicit-log` and others), `scope member` (list of
  `{name: device, vdom}`, missing when empty), plus the added `adom`, `path`, `folder_path`, `install_targets` and
  `protected_vdoms`.
- **Package status**: one row per (device, VDOM) with an installed or assigned package: `dev`, `vdom`, `pkg` (the
  package name, no folder seen), `status` (string), `flags`, `stype` and `type` (integers). Not returned as a
  resource.
- **Firewall objects and policies**: see the Resources table. The test fixtures `fw_*.json` are synthetic: built
  in the shape of the anonymized captures of 2026-12-23, with enum names as `verbose: 1` is documented to return
  them, generic names and documentation addresses.

## Implementation constraints

- Adapter name `fortimanagersync`: the repositories that run the sync can already hold a Python package named
  `fortimanager`, which the generated package directory would hide.
- Files: `infrahub_sync/adapters/fortimanagersync.py` (adapter, model and the JSON-RPC client), tests under
  `tests/unit/adapters/`, redacted fixtures under `tests/fixtures/fortimanagersync/`, an example under
  `examples/fortimanager_to_infrahub/`, a docs page and a news fragment. No change to infrahub-sync core.
- Test fakes serve the redacted captures. Redaction replaces every customer value with an invented one, the same
  invented value everywhere so references still resolve, and keeps shapes and types:
    - ADOM names, device names, hostnames, HA group and member names, descriptions and other free text;
    - serial numbers, UUIDs, `oid` values, IP addresses (use 192.0.2.0/24 and 198.51.100.0/24) and URLs;
    - the FortiManager host name, domain and account name;
    - encrypted values (`["ENC", ...]`) and session tokens, replaced with `"<redacted>"`.
- No customer value appears anywhere in the repository: code, tests, fixtures, examples, docs, the news fragment,
  commit messages and the pull request text. Before every commit, the diff is searched against the term list kept
  outside the repository; a match blocks the commit.

## Success Criteria *(mandatory)*

- **SC-001**: against the live FortiManager, `diff` for three ADOMs lists 1 FortiManager, 3 ADOMs, every FortiGate
  of those ADOMs (the count that `option: ["count"]` returns) and their VDOMs, and a second `diff` after `sync` shows no change.
- **SC-002**: a live run sends only the requests FR-002 allows and ends with a logout.
- **SC-003**: unit tests cover every FR above and pass without network access.
- **SC-004**: against the live FortiManager, `diff` with `interface` and `zone` mapped lists the interfaces and
  zones of every FortiGate of the three ADOMs, and a second `diff` after `sync` shows no change. The probe measured
  about 0.65 s per interface request.
- **SC-005**: against the live FortiManager, `diff` with `normalized_interface` mapped lists every
  normalized interface of the three ADOMs (the count `option: ["count"]` returns), and a second `diff` after `sync` shows no
  change.
- **SC-006**: against the live FortiManager, `diff` with `package` mapped lists every policy package of the three
  ADOMs, each VDOM is in the `protected_vdoms` of at most one package, and a second `diff` after `sync` shows no
  change.
- **SC-007**: against the live FortiManager, `diff` with the firewall resources mapped lists the kept objects and
  policies of the three ADOMs, the warning counts match the objects and policies left out, and a second `diff`
  after `sync` shows no change. This also checks that `verbose: 1` returns enum names on these tables.

## Assumptions

- Session login (user name and password) was validated against the live system. API key login is in scope and tested with fakes; validating it live needs an API key from the customer.
- 50 records per page is accepted on every list; larger pages were not tested.
- The mapping to Infrahub kinds (`SecurityFortimanager`, `SecurityFortimanagerAdom`, `NetworkFirewall`,
  `NetworkFirewallVdom` and the kinds added later) is written in the customer's repository with the `infrahub-managing-sync-configs` skill,
  not here.
