# Outline: the Slurp'it adapter page

- Page: `docs/docs/integrations/slurpit.mdx` (exists; moved by PR #476). Page type: reference, with
  short how-to sections, on the plan's template for adapter pages.
- Plan entry: "One page for each adapter", lines 1022–1077 of the
  [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)
  ("plan" below; line numbers refer to the text export of that page). The template is "Use one
  template for every adapter page", plan lines 419–444.
- Base: commit `72e373027`. Adapter code: `adapters/slurpitsync/` on `main` of
  `opsmill/infrahub-sync-adapters` at `ed49176` ("adapter repo" below), declaration version `1.0.1`.
  Every adapter-repo `file:line` in this outline was checked again against `ed49176`: `adapter.py`
  and the tests are unchanged, and the declaration has the same lines, with `"version": "1.0.1"` at
  line 4. The outline first cited an earlier local copy that declared `1.0.0`.
- Status: drafted on 9 December 2026 (`docs/docs/integrations/slurpit.mdx`). The user's decisions
  of that day and the changes made while drafting are under "Decisions and changes while drafting".

## Decision summary

1. **Work type: new feature docs.** A page exists, but its only 3.0 sources are the code and the plan
   entry, and the plan rewrites it on a new template (plan line 1023, "\[rewrite\]").
2. **Scope: rewrite the whole page on the template.** The page today follows the V2 order (vendor
   description, requirements, direction, schema, configuration, mapping), has no limits and no
   troubleshooting, and contradicts itself in three places (see "Audit of the current page"). A
   partial edit would leave those in place.
3. **Where the code differs from the plan entry.** Four facts in the plan are out of date at this
   commit. The outline follows the code and lists each difference under "Differences from the plan".
4. **Pattern: single page**, in the existing `integrations/` folder, sidebar entry unchanged
   (`docs/sidebars.ts` line 53). No hub, no spokes, no tutorial.
5. **Length:** 110 to 150 lines, inside the plan's 80 to 150 (plan line 1071). The table of
   mapping names and the troubleshooting table take most of it.

## Placement

- Section: Integrations, one page per adapter (plan lines 313–315 and 1025). The skill's navigation
  map puts Sync adapters in the Sync repository (`04-infrahub/docs-navigation-map.md`, "Cross-repo
  placement": "How Infrahub Sync works (concepts, configuration, adapters)"). No Infrahub main page
  changes.
- Quadrant: reference, with short how-to sections (plan line 1025).
- Path and sidebar: unchanged, `docs/docs/integrations/slurpit.mdx`, `'integrations/slurpit'` in
  `docs/sidebars.ts` line 53. No redirect is needed, because the URL does not change.

## Differences from the plan

| Plan says | Code and docs at `72e373027` say | Outline does |
| --- | --- | --- |
| The default image does not include the Slurp'it library, and the bundled Compose deployment cannot run the Slurp'it example (plan lines 1041–1044, 2574, 2602) | Sync installs the adapter from Git, and each sync worker installs `slurpit-sdk` and `python-toon` from the package index for the installed version; no custom image is needed (`docs/docs/integrations/slurpit.mdx` lines 23–27 and 104–106; `docs/docs/integrations/git-runtime.md` lines 39–58; `docs/docs/integrations/managing-adapters.mdx` lines 333–375). Both libraries have pure-Python wheels in the lock (adapter repo `adapters/slurpitsync/uv.lock`, packages `slurpit-sdk` 0.9.158 and `python-toon` 0.2.0) | "Requirements" says: install a version of the adapter, and let the workers reach the package index |
| Do not write that an adapter is a source only (plan line 1077) | Declaration `1.0.0` lists only the `source` role (adapter repo `infrahub-sync-adapter.json` lines 6–8), and registration refuses another role with `adapter-role-mismatch` (`infrahub_sync/configuration/validation.py` lines 464–473) | "Direction" states what version `1.0.0` declares and what registration refuses, without saying that Slurp'it can never be a destination. Open question 3 |
| For Slurp'it, which data a sync reads is not known (plan line 2583) | Each sync reads the current devices, sites and planning results, all of them, through the SDK; the declaration sets `incremental_extraction: false` (`infrahub-sync-adapter.json` line 25; `adapter.py` lines 121–131, 221–254). The SDK reads every page, because `auto_pagination` defaults to true (`slurpit/api.py` line 18; `slurpit/apis/baseapi.py` lines 132–165, SDK 0.9.158) | "What the adapter reads" states it. The guide "Build inventory from IP Fabric or Slurp'it" can link to it |
| An administrator creates the credential (plan line 1218) | A Credential Manager or an administrator creates and changes credentials (`docs/docs/integrations/credentials.mdx` lines 47–55); an Adapter Manager or an administrator installs an adapter version (`managing-adapters.mdx` lines 27–41) | The page names both roles |

Additions the plan entry does not list, each from the code: the Slurp'it plannings that must exist,
the table of mapping names, the order in which prefixes and addresses load, and the connection check
at the start of each sync (sections 1, 6, 7 and 8 below).

## Page content, section by section

The page opens with a definition, not with "use" (`01-principles/right-altitude.md`, cited in
`SKILL.md`, "Editorial standard"). The headings below follow the nine template items (plan lines
431–441).

### Opening (2 to 3 sentences, no heading)

- States: the Slurp'it adapter reads the devices, sites and planning results that Slurp'it collects
  from the network, and gives them to a sync as source records that a mapping turns into Infrahub
  nodes. Source: `adapter.py` lines 27 and 233–254.
- Replaces the vendor description of Slurp'it (`slurpit.mdx` lines 16–19), as the plan asks (plan
  line 1075).

### 1. What the adapter reads, and when to use it

Why it is here: the reader checks that the adapter reads the records they need before configuring
anything (plan lines 1031–1034).

- The adapter reads three kinds of Slurp'it data, through the Slurp'it SDK:
    - devices (`device.get_devices`);
    - sites (`site.get_sites`);
    - the results of a planning, by its slug (`planning_results.<slug>`), for example the routing table,
  the interfaces, the VLANs, the hardware and the software versions.
    - Source: `adapter.py` lines 27, 221–254; example `examples/slurpit_to_infrahub/package.yml`
  lines 43–210.
- Each sync reads all of the current data again; it does not read only what changed. Source:
  `infrahub-sync-adapter.json` line 25; `adapter.py` lines 221–254.
- When to use it: to build Infrahub inventory (devices, interfaces, prefixes, IP addresses, VLANs,
  hardware and software versions) from what Slurp'it discovers on the network. Source:
  `docs/docs/integrations/overview.mdx` line 21; plan lines 2564–2569 (the guide entry).
  \[CLAUDE RECOMMENDED\] the sentence on when to use it is reasoned from the overview table and the
  guide entry; no source describes a team's situation in more detail (plan line 2566).
- A short table maps each Slurp'it source to the Infrahub kind the example writes, in the form the
  Nautobot SSoT Slurp'it page uses (see "Comparable docs"). Rows from `package.yml`:
    - `unique_vendors` → `OrganizationGeneric` (lines 43–49);
    - `site.get_sites` → `LocationGeneric` (lines 51–74);
    - `unique_device_type` → `ChoiceDeviceType` and `InfraPlatform` (lines 76–89);
    - `device.get_devices` → `InfraDevice` (lines 91–110);
    - plannings `hardware-info`, `software-versions`, `vlans`, `routing-table`, `interfaces` →
  `InfraHardwareInfo`, `InfraVersion`, `InfraVLAN`, `InfraVRF`, `InfraInterface` (lines 112–182);
    - `filter_networks` → `InfraPrefix`, `filter_interfaces` → `InfraIPAddress` (lines 184–210).

### 2. Direction

Why it is here: a reader who plans to write to Slurp'it needs to know whether the build allows it
(plan line 1038).

- Version `1.0.0` of the adapter declares the source role only. Registration refuses a sync
  configuration that names `slurpitsync` as its destination, with `adapter-role-mismatch`. Sources:
  `infrahub-sync-adapter.json` lines 4–8; `validation.py` lines 464–473 and 65.
- Do not write that Slurp'it can never be a destination (plan line 1077). Open question 3.

### 3. Requirements

Why it is here: the reader has to prepare these before the first sync (plan line 1043).

- An installed version of the `slurpitsync` adapter. An Adapter Manager or an administrator installs
  it from Git; the Sync image does not include it. Sources: `slurpit.mdx` lines 23–25;
  `managing-adapters.mdx` lines 27–41, 77–94 and 152; `overview.mdx` line 44.
- Each sync worker installs `slurpit-sdk` (`>=0.9.52,<0.10`) and `python-toon` from the package index,
  so the workers must reach the main index or a mirror. No custom image. Sources: adapter repo
  `pyproject.toml` lines 10–15; `managing-adapters.mdx` lines 333–356 and 365–371;
  `git-runtime.md` lines 48–58.
- On the Slurp'it side: the address of the Slurp'it API, reachable from the sync workers, and an API
  key. Source: `adapter.py` lines 86–98; `infrahub-sync-adapter.json` lines 9–23.
- The plannings that the mapping reads must exist in Slurp'it under their slugs. `filter_networks`
  always reads the planning `routing-table`, and `filter_interfaces` always reads `interfaces`.
  Sources: `adapter.py` lines 172, 221–231 and 249.
- On the Infrahub side: a schema that holds the mapped kinds. Link to the example schema
  (`slurpit.mdx` line 40) and to the steps for loading one; the plan moves those steps to "Prepare
  the Infrahub schema" (plan lines 1068 and 1360), which does not exist yet, so the link goes to
  `overview.mdx#load-an-example-schema-into-infrahub` until it does. Open question 11.

### 4. The fields of the stored credential

Why it is here: a Credential Manager or an administrator creates the credential before the sync
configuration can be registered (plan line 1048; `credentials.mdx` lines 47–55).

- One field, `token`, which holds the Slurp'it API key. The worker passes it to the SDK as `api_key`.
  Sources: `infrahub-sync-adapter.json` lines 15–24; `credentials.mdx` line 92.
- A CLI example with `infrahub-sync credentials create slurpit-api-key`, which prompts for the value.
  Source: `slurpit.mdx` lines 89–95; `package.yml` lines 17–23.
- Link to "Store source credentials" (`docs/docs/integrations/credentials.mdx`).

### 5. An example sync configuration

Why it is here: the reader starts from the example (plan line 1053).

- The `source` and `destination` blocks of `examples/slurpit_to_infrahub/package.yml` lines 1–15,
  with the placeholder `https://<SLURPIT-ENDPOINT>`, and a link to the file. Open question 9 (which
  Git reference the link uses).
- The text calls it a "sync configuration", not a "configuration package" (plan line 366). File
  names, keys and commands keep their literal spelling.
- Not shown: `config.yml` in the same directory, which registration does not read with a stored
  credential (`slurpit.mdx` lines 52–55).

### 6. Settings

Why it is here: the reader writes the source block (plan line 1056).

- A table with the two settings a reader writes:
    - `url`, the address of the Slurp'it API. Registration refuses a value that is not an absolute
  `http` or `https` address (`endpoint-not-absolute`) or that holds a user name, password, query or
  fragment (`setting-contains-credential-material`). Sources: `validation.py` lines 55–58 and
  310–349.
    - `verify_ssl`, default `true`. Set to `false`, the SDK does not check the server certificate.
  Sources: `adapter.py` lines 89–91; adapter repo `tests/test_slurpit_client_settings.py` lines
  75–78.
- One sentence: `api_key` and `token` are refused in the settings (`inline-credential-value`),
  because the value comes from the stored credential. Sources: `infrahub-sync-adapter.json` lines
  15–18; `validation.py` lines 284–307.
- Any other setting is refused with `undeclared-setting`. Source: `validation.py` lines 76 and
  476–488.
- The SDK waits 30 seconds for each request, and no setting changes that. Source:
  `slurpit/apis/baseapi.py` line 14 (SDK 0.9.158).
- Flag: the declaration allows a setting `token` that `slurpit.api` does not accept (open question 2).
  The page does not list it.

### 7. An example mapping

Why it is here: the reader writes the mapping from the source system's own field names (plan line
1058).

- A table of the mapping names the adapter accepts, with what each returns. This is the reference
  part of the page. Sources: `adapter.py` lines 121–254:
    - `device.get_devices`, `site.get_sites`: the devices or sites. Any other dotted name is refused
  (`Unsupported Slurp'it SDK mapping`), so a mapping cannot call an SDK method that writes
  (lines 27, 240–243);
    - `planning_results.<slug>`: the rows of the planning with that slug, one row for each unique
  result (lines 221–231, 237–239);
    - `unique_vendors`: one record for each distinct `brand` of the devices (lines 121–125);
    - `unique_device_type`: one record for each distinct `brand`, `device_type` and `device_os`
  (lines 127–131);
    - `filter_networks`: the rows of the planning `routing-table`, with `normalized_prefix` set to the
  network address and prefix length, leaving out host routes (`/32`, `/128`) and default,
  multicast, link-local, loopback and broadcast networks (lines 133–178);
    - `filter_interfaces`: the rows of the planning `interfaces` that have an IP address, with
  `normalized_address`, and with `prefix` and `vrf` of the first prefix from `filter_networks` that
  contains the address (lines 180–219, 248–250).
- One example kind, `InfraDevice` from `device.get_devices`, with the Slurp'it field names
  `hostname`, `fqdn`, `brand`, `device_type`, `device_os` and `site`, and its references. Source:
  `package.yml` lines 91–110.
- One planning example, `InfraInterface` from `planning_results.interfaces`, with the planning
  columns `Interface`, `Description`, `MAC_normalized` and `hostname`. Source: `package.yml` lines
  167–182. Flag: whether these column names are the same in every Slurp'it installation is not known
  (open question 5).
- Link to the full mapping in `package.yml`. Rules that apply to every mapping go to the mapping
  reference (plan line 1069); at this commit that is `docs/docs/reference/schema-mapping.mdx`.

### 8. Limits

Why it is here: the reader checks the limits when a sync does not produce what they expect (plan
line 1058).

- Addresses get their prefix from `filter_networks` in the same sync. When no kind uses
  `filter_networks`, or the address kind loads before the prefix kind, `filter_interfaces` sets no
  `prefix` and no `vrf`. In the example, `InfraIPAddress` references `InfraPrefix`, so the computed
  order loads prefixes first. Sources: `adapter.py` lines 172–187 and 205–209; `package.yml` lines
  25–40 and 194–210.
- A record whose single reference names a peer that the sync did not load is left out of the sync; for
  a list reference, only the missing peer is left out. The adapter logs how many it left out at
  `info` level. Sources: `adapter.py` lines 104–111 and 281–310; adapter repo
  `tests/test_slurpit_reference_conversion.py` lines 76–113.
- A `static` value of `false`, `0` or `""` is not written. Sources: `adapter.py` line 272;
  `docs/docs/reference/schema-mapping.mdx` line 97.
- A list attribute cannot take a plain `mapping` (`NotImplementedError`). Source: `adapter.py`
  lines 278–280.
- A device or site removed from Slurp'it stays in Infrahub: a plan records the delete, and apply never
  runs it. Sources: `docs/docs/plan-and-apply/running-a-sync.mdx` lines 341 and 371–372.
- Each sync first reads all devices to check the connection, also when the mapping reads no device.
  Source: `adapter.py` lines 93–97.
- Whether the adapter trusts the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES` has not been checked
  (`docs/docs/deploy/install/private-ca.mdx` lines 35–38). Open question 4.

### 9. Troubleshooting

Why it is here: only four adapter pages have one today (plan line 427). Table: what the reader sees,
the cause, what to change. Output examples only here (plan line 1071).

- At registration:
    - `missing-adapter`: no version of `slurpitsync` is installed (`validation.py` line 72;
  `slurpit.mdx` line 25);
    - `adapter-role-mismatch`: `slurpitsync` named as destination (`validation.py` lines 464–473);
    - `inline-credential-value`: `api_key` or `token` in the settings (`validation.py` lines 284–307);
    - `endpoint-not-absolute`, `setting-contains-credential-material`: the `url` value
  (`validation.py` lines 310–349); the V2 example holds a placeholder that is not an absolute URL
  (`docs/docs/deploy/maintain/v2-to-v3.mdx` line 276).
- When a sync starts:
    - `adapter-not-installed` and the other `adapter_unavailable` causes (`managing-adapters.mdx` lines
  430–459);
    - `adapter-package-index-unavailable`, `adapter-library-no-wheel`: the worker cannot install the
  SDK (`managing-adapters.mdx` lines 354–356 and 457–459).
- While the sync reads Slurp'it:
    - `Unable to connect to Slurpit API: ...`: wrong address, refused API key, or a certificate the
  worker does not trust; `verify_ssl: false` for a test (`adapter.py` lines 93–97);
    - `No planning found for name: <slug>`: the planning does not exist in Slurp'it under that slug
  (`adapter.py` lines 224–227);
    - `Unsupported Slurp'it SDK mapping: <name>` (`adapter.py` lines 240–243);
    - fewer nodes than expected: records left out for a missing reference (section 8).
- Flag: how these adapter messages appear in `infrahub-sync runs show` and on a run's page was not
  checked (open question 7).

### Related pages (closing list)

- "Store source credentials": `docs/docs/integrations/credentials.mdx`.
- "Manage adapter versions": `docs/docs/integrations/managing-adapters.mdx`.
- "Build inventory from IP Fabric or Slurp'it" (planned, plan line 2560; not in the sidebar yet, so not
  linked until it exists, per plan lines 414–416).
- "Run a sync": `docs/docs/plan-and-apply/running-a-sync.mdx`.
- "Trust a private certificate authority": `docs/docs/deploy/install/private-ca.mdx`.

## Deliberately elsewhere

- Running the adapter outside the service, with environment variables: removed (plan line 1067). The
  current page still refers to them (`slurpit.mdx` line 11).
- Loading the example schema: "Prepare the Infrahub schema" (planned; plan line 1068).
- Rules for every mapping (identifiers, filters, transforms, references): mapping reference (plan line
  1069).
- Scheduling a sync after each discovery: the guide (plan lines 2583 and 2592).

## Adjacent choices the page settles

- IP Fabric adapter: the other discovery source (plan line 1065; guide plan line 2560). The page
  does not compare the two; the guide does.
- Generic REST API adapter: not needed for Slurp'it, because the adapter reads through the vendor SDK.
  No source compares them, so the page does not mention it.

## Audit of the current page

`docs/docs/integrations/slurpit.mdx`, 144 lines, at `72e373027`.

| Section | Lines | Finding |
| --- | --- | --- |
| Use this adapter | 7–13 | Line 11 refers to "the environment variables on this page", but the page lists none. Uses "configuration package" (plan line 366 replaces it). Links the example on the `feature/v3-develop` branch. |
| What is Slurp'it? | 15–19 | Vendor description, with `vale off`. The plan replaces it with what the adapter reads (plan line 1075). |
| Requirements | 21–27 | Lines 25 and 27 say the same thing twice ("A run loads the active version"). Links `opsmill/infrahub-sync-adapters` on branch `001-adapters-workspace` (open question 1). |
| Sync directions supported | 29–33 | "Slurp'it is a source only" conflicts with plan line 1077. |
| Schema | 35–48 | "Our `infrahub` repository" and "follows best practices": first person and an unsourced claim. The plan moves schema loading elsewhere (plan line 1068). |
| Configuration | 50–108 | Correct for 3.0, but explains the V2 `config.yml` path, and lists the block key `credential` in a one-row table. No `url` or `verify_ssl` description. |
| Schema mapping | 110–144 | The mapping table is accurate against `adapter.py` but is the only reference part; `filter_networks` row is a paragraph long; no limits or troubleshooting. Missing: the order dependency of `filter_interfaces`. |

Inbound links (grep of `docs/docs`): `docs/sidebars.ts` line 53;
`docs/docs/integrations/credentials.mdx` line 92 (table row, no link);
`docs/docs/integrations/overview.mdx` lines 21 and 44 (text). No page links to an anchor on this page
at this commit, so heading changes break no link.

## Comparable docs

- Nautobot SSoT, Slurpit integration:
  [user page](https://docs.nautobot.com/projects/ssot/en/latest/user/integrations/slurpit/) and
  [setup page](https://docs.nautobot.com/projects/ssot/en/latest/admin/integrations/slurpit_setup/).
  It gives a table of Slurp'it data to Nautobot models (sites, devices, and the plannings for
  hardware, VLANs, routing table and interfaces), and an option to ignore routing-table prefixes. It
  has no limits and no troubleshooting section, and does not say which plannings must exist.
    - Taken into the outline: the table of Slurp'it data to Infrahub kinds in section 1, and the
  planning prerequisite in section 3, which neither page states.
- Slurp'it's NetBox plugin (`slurpit_netbox`), read before drafting:
  [README](https://gitlab.com/slurpit.io/slurpit_netbox/-/raw/main/README.md),
  [product page](https://slurpit.io/netbox-plugin/) and
  [Populate NetBox guide](https://slurpit.io/netbox-plugin/populate-netbox/). It imports devices,
  interfaces, IP addresses, prefixes, VLANs and VRFs, and configures the Slurp'it address and API key
  with a connection test. It documents no TLS setting, no required plannings and no
  troubleshooting, and does not say whether planning names are fixed ("Create custom plannings on
  which data you want to collect", slurpit.io home page).
    - Taken into the page: nothing new; it confirms that no vendor source answers open question 5,
  which is now a TODO comment for the adapter owner.
- Meltano and dlt connector pages: not read again for this page. The plan read them for the
  template (plan lines 421–429), which this outline follows. With the two Slurp'it integrations
  above, two comparables were read directly, the minimum of
  `02-workflow/step-2.7-content-audit.md`.

## Decisions and changes while drafting

User decisions of 9 December 2026, applied:

- Install source: `opsmill/infrahub-sync-adapters`, version 1.0.1, tag form of
  `managing-adapters.mdx`, with a `TODO(release)` comment for the tag name (open question 1).
- Direction: the page describes the source role of the 1.0.1 declaration (open question 3).
- Planning slugs and column names: the page states what the adapter expects, with a TODO comment for
  the adapter owner (open question 5).
- The `token` setting stays off the page; it goes to the backlog as a possible bug (open question 2).
  The troubleshooting row for `inline-credential-value` names only `api_key`.
- No environment variables of direct adapter use on the page.

Changes from the outline (spec drift, recorded per `01-principles/spec-drift.md`):

- Requirements add `infrahub-sync adapters sources create opsmill ...` before the install, because
  the release installs no adapter by itself and only an administrator records an adapter source
  (`managing-adapters.mdx` lines 27–41, 83 and 248–256).
- Length: 176 lines, above the 110 to 150 planned, because of the two code blocks, the mapping-name
  table and the nine-row troubleshooting table. No section was cut.
- Open questions 6 (registration without `url`), 10 (tested Slurp'it versions) and 11 (schema link)
  are not on the page: the settings table says `url` has no default, no tested version is stated,
  and the schema link goes to `overview.mdx#load-an-example-schema-into-infrahub`.
- `.vale/styles/spelling-exceptions.txt` gains `multicast`, which Vale flagged on the page.

## Corrections ledger

No corrections from the user in this session. House rules carried from the plan:

- "Sync configuration", not "configuration package" or "sync project" (plan line 366).
- "Sync" in titles; "run" only where the page names the Runs page or the `runs` commands (plan
  lines 364–365).
- No vendor product description; say what the adapter reads (plan line 1075).

## Open questions for the user

1. Which repository, and which tag, does a reader install the adapter from? The page links
   `opsmill/infrahub-sync-adapters` on branch `001-adapters-workspace` (`slurpit.mdx` line 23);
   `managing-adapters.mdx` line 83 says the release installs no adapter by itself; the local adapter
   repository used for this outline has a remote outside the `opsmill` organization. Blocks section 3.
2. The declaration allows a setting `token` and lists it as a credential path
   (`infrahub-sync-adapter.json` lines 10–17), but `slurpit.api` takes `url`, `api_key`, `verify`,
   `auto_pagination` and `debug` only (`slurpit/api.py` line 18), and the adapter passes every setting
   as a keyword (`adapter.py` lines 89–91). Should the declaration drop `token`? The outline lists
   only `url` and `verify_ssl`.
3. Direction: plan line 1077 says not to write that an adapter is a source only, and asks in which
   release, and for which adapters, the destination role comes (plan open question 25, line 4166).
   Version `1.0.0` declares only `source`. Is "version 1.0.0 declares the source role only" the
   wording to use? Blocks section 2.
4. Does the Slurp'it SDK trust the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES`? The SDK builds an
   `httpx.AsyncClient` with the `verify` value (`slurpit/apis/baseapi.py` line 14), and Sync sets
   `SSL_CERT_FILE` for `httpx` (`infrahub_sync/service/trust_store.py` lines 9 and 38); not tested
   (`private-ca.mdx` lines 35–38; plan line 1076).
5. Are the planning slugs (`routing-table`, `interfaces`, `hardware-info`, `software-versions`,
   `vlans`) and their column names (`Interface`, `MAC_normalized`, `Vrf`, `Network`, `Mask`, `IP`)
   defaults of every Slurp'it installation, or set by each team? `adapter.py` lines 149–150, 172, 190
   and 249 hard-code some of them. Blocks sections 3 and 7.
6. Registration has no rule that requires `url` (`infrahub-sync-adapter.json` line 26, `rules: []`),
   and `slurpit.api` needs it (`slurpit/api.py` line 18). Does a sync configuration without `url`
   register and then fail when the sync starts? Not tested.
7. How does an exception raised by the adapter (sections 9, "While the sync reads Slurp'it") appear in
   `infrahub-sync runs show` and on a run's page? Not checked.
8. Dropping a `static` value of `false`, `0` or `""` is described as a known bug
   (`schema-mapping.mdx` line 97). Fixed before the release, or kept on the page as a limit?
9. Which Git reference should the link to `examples/slurpit_to_infrahub/package.yml` use at release?
   The page links `feature/v3-develop`.
10. Plan line 1073 (tested Infrahub version) does not concern this page; no tested Slurp'it version
    is stated anywhere. Should the page state the Slurp'it versions the adapter was tested with? Not
    known.
11. Until "Prepare the Infrahub schema" exists, should section 3 link to
    `overview.mdx#load-an-example-schema-into-infrahub`, or keep a short schema section on this
    page?
12. The "when to use it" sentence in section 1 is reasoned (marked \[CLAUDE RECOMMENDED\]). Confirm or
    replace.

## Source mapping

- Plan: the URL at the top; lines 419–444 (template), 1022–1077 (entry), 2559–2604 (guide), 4126–4166
  (open questions).
- Current page: `docs/docs/integrations/slurpit.mdx`; V2 page: `origin/main:docs/docs/adapters/slurpit.mdx`
  (112 lines; V2 settings `url`, `api_key`, `verify_ssl`).
- Adapter repo, `adapters/slurpitsync/`: `infrahub-sync-adapter.json`, `pyproject.toml`, `uv.lock`,
  `infrahub_sync_slurpitsync/adapter.py`, `tests/`; SDK 0.9.158 in `.venv/.../slurpit/`.
- This repository: `infrahub_sync/configuration/validation.py`, `examples/slurpit_to_infrahub/package.yml`,
  `docs/docs/integrations/{credentials,managing-adapters,overview}.mdx`,
  `docs/docs/integrations/git-runtime.md`, `docs/docs/deploy/install/private-ca.mdx`,
  `docs/docs/deploy/maintain/v2-to-v3.mdx`, `docs/docs/reference/schema-mapping.mdx`,
  `docs/docs/plan-and-apply/running-a-sync.mdx`.
- Model page: `docs/docs/deploy-manage/user-management/ldap/configure-ldap.mdx` in `opsmill/infrahub`
  (210 lines: prerequisites, steps, validation, troubleshooting table, related resources).

## Gate summaries

### Step 0: triage

- Work type: new feature docs, because the only 3.0 sources are the code and the plan entry, and the
  plan marks the page "\[rewrite\]" on a new template (plan line 1023).
- Missing: a source for when a team would use the adapter. Only `overview.mdx` line 21 and the guide
  entry (plan line 2566, itself reasoned) cover it, so section 1's "when to use it" is labelled as a
  recommendation (open question 12).
- Route: Step 1, Step 2, Step 2.5 (the plan entry is the approved structure), Step 2.7, Step 3.
- Pull requests: one, for this page only (plan open question 22, line 4160).
- Rules read since the skill started: `01-principles/gate-discipline.md`,
  `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2: audit of the current page

- Repository: docs in `docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects through
  `@docusaurus/plugin-client-redirects` (`docs/docusaurus.config.ts` line 32), base commit
  `72e373027` on `docs/v3-sidebar-sections`, branch `docs/outline-slurpit`.
- Step 1 baseline build: not run. The brief stops before any `.mdx` change, so nothing this outline
  produces can change the build.
- Findings: the table in "Audit of the current page" (seven sections, each with what is wrong).
  Not tutorial-shaped. Inbound links: one sidebar entry, two text mentions, no anchor links.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
  `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
  `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 2.5: review of the plan entry

- Placement is right per the navigation map ("Cross-repo placement": adapters in the Sync
  repository). Single page, no hub, no missing spoke.
- Four facts in the entry are out of date at this commit; see "Differences from the plan".
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`.

### Step 2.7: comparable docs and gap list

- Benchmarked: Nautobot SSoT Slurpit integration (two pages). Meltano and dlt only through the
  plan's research (plan lines 421–429). One comparable read directly, fewer than the two to four the
  rule asks for.
- Code accuracy pass: done for settings, credential fields, roles, mapping names, errors and
  defaults; results are in sections 1 to 9 with file and line.
- Domain lifecycle for an adapter at this commit: install a version, register a sync configuration
  that names it, read during a sync, remove a version (`managing-adapters.mdx` lines 152, 273). Each
  is covered on this page by a link; deletes on the Slurp'it side are covered in section 8.
- Sourceable proposals adopted: the Slurp'it-to-Infrahub table, the planning prerequisite, the
  `filter_interfaces` order limit, the troubleshooting table.
- Not sourceable: open questions 1, 3, 5, 10 and 12.
- Rules read since the last gate: none.

### Step 3: outline

- Scope: full rewrite on the template (recommended, because the current order, the three
  contradictions and the missing limits and troubleshooting are all in the template's sections).
- Placement: unchanged path and sidebar entry; Integrations; reference with short how-to sections.
- Pattern: single page.
- Why-layer: one reasoned sentence in section 1, labelled.
- Tutorial check: not applicable.
- Pull request: one, for this page.
- Checks file: not produced. `02-workflow/step-3-outline.md` does not ask for one; the subject and
  verb walks belong to the Step 4 self-review.
- Rules read since the last gate: `02-workflow/step-3-outline.md`,
  `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`,
  `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
  `03-patterns/single-page-merge.md`. Not read: `03-patterns/hub-and-spokes.md`,
  `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md` and
  `01-principles/tutorial-shape-test.md`, because the pattern is a single page and no tutorial is in
  scope; `03-patterns/comparison-page.md` and `03-patterns/section-wide-migration.md`, because the
  page is not a comparison page and no section moves.

### Step 9: pre-PR audit

- Factual pass: every claim on `docs/docs/integrations/slurpit.mdx` checked again against
  `adapter.py`, `infrahub-sync-adapter.json` (adapter repo `ed49176`), `validation.py`,
  `package.yml` and the linked pages. Finding fixed: the install commands lacked the step that records
  the adapter source (`managing-adapters.mdx` lines 248–256); added. Finding fixed: the error text
  `Unsupported Slurp'it SDK mapping` uses a straight apostrophe in `adapter.py` line 242; the page
  had a curly one.
- Placement pass: path, sidebar entry and Integrations section match the outline.
- Customer-data pass: no names, no hostnames or addresses outside `example.com` and `localhost`.
- Voice pass: three layers of `01-principles/checking-prose.md`; subject walk 50 sentences, 0
  rewritten; verb walk 25 verbs, 2 replaced; in `dev/specs/docs/integrations-slurpit.checks.md`.
  Naturalness read done; sections open with different constructions.
- Terminology pass: "sync configuration" throughout; "run" as a noun only in the title of a linked heading ("When a run cannot load its adapter") and in `runs show`;
  identifiers checked against the code.
- Corrections ledger: the three plan vocabulary rules hold.
- Overview content and thin input: the page says what the adapter reads and what the reader ends
  with; when a team would choose it rests on `overview.mdx` line 21 only (open question 12).
- Build: `pnpm run build` passed. Lint: rumdl no issues, Vale 0 errors, word check no match.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`,
  `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`,
  `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`,
  `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`,
  `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`,
  `02-workflow/step-8-cross-reference.md`, `02-workflow/step-5-sidebar.md`,
  `02-workflow/step-7-redirects.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
  `02-workflow/step-9-pre-pr-audit.md`. Steps 5, 7 and 8 changed nothing: the path and the anchors
  that other pages link to did not change.

### Step 10: PR description

- Written to `dev/specs/docs/integrations-slurpit.pr.md`, on the skill's headings because the
  repository has no PR template. No pull request opened.
- Rules read since the last gate: `02-workflow/step-10-pr-description.md`,
  `02-workflow/step-11-lint-commit-push.md`.

## Second round (10 December 2026)

Re-checked every statement of the page against `origin/main` of `opsmill/infrahub-sync-adapters`
(`adapters/slurpitsync/`, declaration `1.0.1`) and the code at the branch head. Changes:

- Added `description` to the front matter.
- `adapters sources create` asks for an access token unless `--public` is given
  (`cli_adapter_access.py` lines 208 to 237). The page now says so, and that the repository is private today.
- Credential settings: a block that names a credential and writes `api_key` or `token` is refused when
  the file is read; `inline-credential-value` applies only to a block that names no credential.
- `python-toon` is a library that `slurpit-sdk` requires, so the sentence says so.
- Troubleshooting: what `plan` prints, where the message of the adapter is (`runs logs`, Prefect flow run),
  and the failure types of the connection check. Resolved the TODO on where the messages appear, except
  the web interface, which stays a TODO.
- Private certificate authority: `httpx` reads `SSL_CERT_FILE`, which Sync sets; not tested against a
  Slurp'it server, so a TODO stays.
