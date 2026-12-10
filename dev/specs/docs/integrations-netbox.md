# Outline: the NetBox adapter page

- Page: `docs/docs/integrations/netbox.mdx` (exists; moved by PR #476, commit `72e373027`).
- Page type: reference, with short how-to sections, on the adapter-page template of the
  documentation plan.
- Kind of work: a rewrite of an existing page against a plan entry. Treated as new feature docs,
  because the only sources for most of the content are the code and a plan entry.
- Status: outline only. Nothing is drafted. The checks file (`integrations-netbox.checks.md`, the
  subject and verb walks) is produced at drafting, not at this phase.

## Summary

Teams that sync from NetBox need to know what the adapter reads, what it needs before the first
sync (an installed adapter version and a stored token), how to write the source block, what NetBox
calls each field, and what to do when a sync does not produce the nodes they expect. The current
page has most of the facts, but in the V2 order, with a vendor description, an environment-variable
sentence that 3.0 no longer supports, and one claim that the adapter tests contradict (a required
relationship with no peer stops the run). Not decided yet: whether the adapter will ever write to
NetBox, which repository and tag readers install the adapter from, and which NetBox versions and
token types are supported.

Sources used throughout, with the commit each citation refers to:

- Documentation plan (Notion, saved as text): [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93). Cited as "plan line N" (lines of the text export).
- Adapter code: `opsmill/infrahub-sync-adapters`, `origin/main` at `ed49176` (declares version 1.0.1), directory `adapters/netbox/`. Cited as `adapters/netbox/<file>:<line>`. The line numbers cited below were re-checked against `origin/main` at drafting: `adapter.py` and the tests are identical to the copy read for the outline, and the declaration differs only in its version (1.0.0 → 1.0.1, line 4).
- Sync code and docs: `opsmill/infrahub-sync` at `72e373027`. Cited as repository paths.
- V2 page: `origin/main:docs/docs/adapters/netbox.mdx` (`dbb5c03a`). Cited as "V2 page line N".
- NetBox REST API documentation: <https://netboxlabs.com/docs/netbox/integrations/rest-api/> (read 2026-12-09).
- pynetbox, at the version the adapter lock pins: `adapters/netbox/uv.lock:610-627` (7.8.0 on Python 3.11, 7.9.0 on Python 3.12 and later).

## Decisions for the user

Each is a separate item. The recommendation and its reason are given; nothing is drafted until
these are agreed.

### 0. Scope

- Option A, the change the plan asks for: reorder the page on the template, add the "what it reads
  and when to use it" opening, the requirements, the credential, settings, an example mapping,
  limits and troubleshooting. Roughly 110 to 150 lines (plan line 1071 says 80 to 150).
- Option B, A plus corrections found in the audit: remove the environment-variable sentence
  (line 75), replace the filter paragraph (lines 109–111) with what the adapter does, fix the
  repository link (line 21), and remove the duplicated run-refusal sentence (lines 23–25). Same
  length as A, because these replace existing lines.
- Recommendation: B. The filter paragraph states a behavior the adapter tests contradict
  (`adapters/netbox/tests/test_netbox_filtered_references.py:200-252`), and a reader who follows it
  expects a stopped run where the plan lists a problem instead. Keeping it under a new opening would
  put the most precise new section above a false one.
- Left out of both options: the NetBox-to-Infrahub mapping guide per model (plan line 2462,
  "Map NetBox and Nautobot data"), and the NetBox features table (plan line 2511). Both are their own
  planned pages.

### 1. Placement

- Section: Integrations, one page per adapter (plan line 315, line 1025). The page already exists at
  `integrations/netbox.mdx` and is in `docs/sidebars.ts:48`. No sidebar change.
- Quadrant: reference with short how-to sections (plan line 1025).
- Cross-repository: none. The navigation map puts adapter content in the Infrahub Sync repository
  ("Cross-repo placement", "How Infrahub Sync works (concepts, configuration, adapters)"). The
  adapter code lives in a second repository, but its documentation is this page.
- The single-page-merge pattern places a page at `<feature>/overview.mdx`. This page stays at
  `integrations/netbox.mdx` because the plan fixes that path for all nine adapter pages, which sit
  side by side in one sidebar category.

### 2. Pattern

Single page. One concept (the adapter) and one workflow (connect NetBox as a source), under 300
lines, per `03-patterns/decision-rules.md`. No hub, no spokes, no tutorial: the NetBox demo
tutorial already exists (`docs/docs/tutorials/netbox-demo-to-infrahub.mdx`) and the page links to it.

### 3. Spoke breakdown

Not applicable.

### 4. The "why you would use it" claim

The opening states what the adapter reads and when a team uses it, in place of the vendor
description (plan line 1031):

- Sourced: the adapter reads NetBox records over the NetBox REST API, from any endpoint that a
  mapping names, including plugin endpoints (`adapters/netbox/infrahub_sync_netbox/adapter.py:69-71,
  107-115`), and only reads (`adapters/netbox/infrahub-sync-adapter.json:6-8`).
- Sourced: teams use it to keep Infrahub current from a NetBox that stays the system of record, or to
  move from NetBox to Infrahub one model at a time
  (`docs/docs/guides/netbox-nautobot-side-by-side.mdx:21-30`, `docs/docs/guides/migrate-from-netbox-nautobot.mdx:5`).
- Sourced: the situation the plan names for every adapter page. A team that connects one system needs
  to know which records the adapter reads, which access it needs, and what the source system calls
  each field, before it writes a mapping (plan line 1029).
- Reasoned, for the user to confirm: none needed beyond the three lines above.

### 5. Tutorial verdict

Not applicable. No tutorial is created or moved.

### 6. Pull requests

One pull request for this page (plan open question 22, line 4160: "each page gets its own pull
request"). The anchor `#requirements` must survive, or three inbound links need changing in the same
pull request (see "Inbound links").

## Where this outline differs from the plan entry

Each difference is a decision for the user. The plan entry is lines 1022–1077.

1. **Requirements.** Plan line 1041 says the item is "whether the default container image includes
   the adapter's library". At `72e373027` no adapter except Infrahub is in the image: an Adapter
   Manager or an administrator installs the NetBox adapter from a Git repository, and its lock carries
   `pynetbox` (`docs/docs/integrations/managing-adapters.mdx:5-15`, `changelog/+netbox-adapter-file-only.removed.md`,
   `adapters/netbox/pyproject.toml:6-13`). The plan anticipated this at line 1021. The requirements
   section therefore says "an active version of the adapter", not "a custom image".
2. **Direction.** Plan line 1077 says "Do not write that an adapter is a source only." Version 1.0.0
   of the adapter declares only the source role (`adapters/netbox/infrahub-sync-adapter.json:6-8`), and
   validation refuses it as a destination with `adapter-role-mismatch`
   (`infrahub_sync/configuration/validation.py:464-474`). Proposed wording states what version 1.0.0
   declares and what validation does, and does not say whether a later version will write to NetBox.
3. **Roles.** The plan says "administrator" for creating credentials (line 1048) and installing
   adapters. At `72e373027` a Credential Manager or an administrator creates credentials
   (`docs/docs/integrations/credentials.mdx:5-7, 47-52`), and an Adapter Manager or an administrator
   installs adapter versions (`docs/docs/integrations/managing-adapters.mdx:27-32`). The page uses the
   roles.
4. **Environment variables.** Plan line 1067 removes running an adapter outside the service. The code
   still reads `NETBOX_ADDRESS`, `NETBOX_URL` and `NETBOX_TOKEN` when the settings carry no
   registered-run marker (`adapters/netbox/infrahub_sync_netbox/adapter.py:42-43`,
   `infrahub_sync/configuration/credentials.py:61-73`). The page follows the plan: it says that the
   worker uses only the registered settings and the stored credential, and does not describe the
   other path.
5. **Template item order.** The plan's per-page list (lines 1031–1059) folds settings, mapping,
   limits and troubleshooting into one item (6). The outline keeps the order of the template at plan
   lines 431–441, which separates them.

## Page outline, section by section

Each row: the heading, why the section is on the page, and what it will state. "Today" quotes the
current page at `72e373027`.

### Title and opening (no heading)

- Why: the reader checks that the adapter reads the records they need before configuring anything
  (plan line 1033).
- Today: "## Use this adapter … In a configuration package, name `netbox` as the source." (line 9),
  then a vendor description (lines 13–17).
- After, the page states:
  - The NetBox adapter reads records from the NetBox REST API so that a sync can create and update
    the matching nodes in Infrahub. Source: `adapter.py:107-115`.
  - It reads any endpoint that a mapping names as `<app>.<endpoint>`, for example `dcim.devices` or
    `ipam.prefixes`, and plugin endpoints as `plugins.<plugin>.<endpoint>`. Source: `adapter.py:69-71`;
    `infrahub_sync/adapters/endpoint_records.py:19-32`.
  - It sends read requests only, and the adapter cannot write to NetBox. Source:
    `infrahub-sync-adapter.json:6-8`; `adapter.py` has no write method.
  - When to use it: to keep Infrahub current from a NetBox that stays the system of record for some
    data, or to move from NetBox one model at a time. Links: `guides/netbox-nautobot-side-by-side.mdx`,
    `guides/migrate-from-netbox-nautobot.mdx`.
  - The vendor description ("NetBox is an open-source infrastructure resource management tool…",
    line 17) is removed (plan line 1075).
- Opening sentence does not start with "use" (`01-principles/right-altitude.md`, via the skill).

### Direction

- Why: a reader who plans to write to NetBox needs to know whether the adapter allows it (plan line
  1038).
- Today: "NetBox → Infrahub. NetBox is a source only. Infrahub Sync does not write to NetBox." (lines 27–31).
- After: version 1.0.0 of the adapter declares the source role only. Validation refuses a sync
  configuration that names `netbox` as its destination, with the finding `adapter-role-mismatch`.
  Sources: `infrahub-sync-adapter.json:4-8`; `infrahub_sync/configuration/validation.py:65, 464-474`.
- Not stated: whether a later version adds the destination role (open question 1).

### Requirements (heading kept as `## Requirements`, anchor `#requirements`)

- Why: the reader needs an installed adapter and the right token before the first sync.
- Today: lines 19–25, with a link to `opsmill/infrahub-sync-adapters` at the branch
  `001-adapters-workspace` and two sentences about refused runs that repeat each other.
- After, the page states:
  - An active version of the `netbox` adapter in the Sync service. An Adapter Manager or an
    administrator installs it from a Git repository with `infrahub-sync adapters install … --directory adapters/netbox`,
    or on the "Adapters" page. Link: `managing-adapters.mdx#install-an-adapter-version`. Source:
    `managing-adapters.mdx:5-15, 44-71, 152-160`. `infrahub-sync adapters list` shows the active version
    (current page line 23).
  - The adapter version carries `pynetbox` (7.6 or later, below 8) in its lock; nothing else needs
    installing on the workers. Source: `adapters/netbox/pyproject.toml:9-13`; `changelog/+carries-pynetbox.changed.md`.
  - Version 1.0.0 runs with Sync 3.0.0a1 and later, below 4. Source: `infrahub-sync-adapter.json:5`.
  - Without an active version, registration reports `missing-adapter` and a run fails with
    `adapter-not-installed`. Source: current page lines 23–25; `managing-adapters.mdx:444-446`. The two
    sentences become one.
  - A NetBox API token for an account that can read every endpoint the mapping names. A token with
    "write enabled" turned off is enough, because the adapter only reads. Sources:
    `get-started/netbox-to-existing-infrahub.mdx:65-66`; NetBox REST API docs, "Restricting Write Operations".
    The second sentence is reasoned from those two sources and the source-only role; flag for the
    product owner to confirm.
  - The worker must reach the NetBox `url`. Source: `get-started/netbox-to-existing-infrahub.mdx:22-24`.
  - Version measured: NetBox 4.6.10 with Infrahub 1.10.6; other versions are not measured and not
    excluded. Source: `deploy/install/platforms-and-limits.mdx:28-38`.
- Repository and tag in the install example: not known (open question 2).

### Stored credential

- Why: a Credential Manager or an administrator creates the credential before the sync
  configuration can be registered (plan line 1048).
- Today: lines 58–68, split around the configuration example.
- After, the page states:
  - The source block names a stored credential that holds the field `token`. Source:
    `infrahub-sync-adapter.json:14-21`; `credentials.mdx:90-92`.
  - For NetBox 4.5 and later, use a v2 token: it starts with `nbt_` and contains a dot; store the
    complete string, with no `Bearer` prefix. pynetbox sends it as `Authorization: Bearer <token>`.
    Sources: `get-started/netbox-to-existing-infrahub.mdx:62-63`; `tutorials/netbox-demo-to-infrahub.mdx:166`;
    NetBox REST API docs, "Authenticating to the API"; pynetbox 7.8.0 `core/query.py:355-364` (the
    locked version, `uv.lock:610-611`); `pyproject.toml:11`.
  - v1 tokens: pynetbox sends any other token as `Authorization: Token <token>`, and NetBox
    deprecates v1 tokens from 4.6 and removes them in 5.0. Sources: pynetbox `core/query.py:363-364`;
    NetBox REST API docs, "v1 and v2 Tokens". Whether the page tells readers that v1 tokens work is open
    question 3.
  - Create it with `infrahub-sync credentials create netbox-token`; the command asks for the token and
    does not echo it, or reads it with `--token-stdin`. Source: `credentials.mdx:100-116`.
  - Do not write `token` in `settings`: validation refuses it (`inline-credential-value`). Source:
    `credentials.mdx:151-152`; `validation.py:284-305`.
  - Link: "Store source credentials" (`integrations/credentials.mdx`).

### Example sync configuration

- Why: the reader starts from the example (plan line 1053).
- Today: lines 37–56, a correct 3.0 example.
- After: keep the example (`format_version: 1`, `configuration`, `source` with `name: netbox`,
  `credential`, `settings.url`, `settings.verify_ssl`; `destination` with `infrahub`), with
  `netbox.example.com`. Link the full example
  [`examples/netbox_to_infrahub/package.yml`](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/examples/netbox_to_infrahub/package.yml)
  and its README, and the NetBox demo tutorial, which uses it. Sources: current page lines 41–56;
  `examples/netbox_to_infrahub/package.yml:34-46`; `examples/netbox_to_infrahub/README.md:1-41`.
- The link points at `feature/v3-develop`. The plan lists branch names as text to remove
  (plan line 4107). Which ref to link after the release is open question 4.

### Settings

- Why: the reader writes the source block (plan line 1056).
- Today: a two-row table (lines 70–73) and a paragraph about environment variables (line 75).
- After, a table with the three keys the declaration allows (`infrahub-sync-adapter.json:9-13`):
  - `url`, required: the NetBox address as the worker reaches it, `http` or `https`, with no user
    information, query or fragment. Sources: `adapter.py:42, 46-48`; `validation.py:55-58, 310-340`
    (`setting-contains-credential-material`, `endpoint-not-absolute`).
  - `verify_ssl`, optional, default `true`. With `false`, the adapter skips the certificate check, also
    when the service trusts a private certificate authority. Sources: `adapter.py:44, 52-54`;
    `infrahub_sync/adapters/utils.py:11-30`; `deploy/install/private-ca.mdx:55-60`.
  - `token`: filled from the stored credential; never written in the file. Source: `credentials.mdx:151-152`.
  - Any other key is refused with `undeclared-setting`. Source: `validation.py:255-281`.
  - The worker uses the registered `url`; `NETBOX_URL` and `NETBOX_ADDRESS` in the worker's
    environment do not replace it. Sources: current page line 75 (first two sentences);
    `adapters/netbox/tests/test_netbox_client_settings.py:1-7, 40-47`.
  - Private certificate authority: link `deploy/install/private-ca.mdx`, which says
    `REQUESTS_CA_BUNDLE` covers the NetBox adapter (lines 20–24).
- Removed: "For direct adapter use without a registered package, `NETBOX_ADDRESS`, `NETBOX_URL`, and
  `NETBOX_TOKEN` take precedence …" and the Prefect remote run sentence (line 75), per plan line 1067
  and open question 11 (plan line 4143).

### Example mapping

- Why: the reader writes the mapping from NetBox's own field names (plan line 1058).
- Today: tags and sites (lines 77–107).
- After:
  - Each `schema_mapping` entry names a NetBox endpoint in `mapping` and NetBox field paths in each
    field's `mapping`, with dots for nested values such as `status.value`. Sources:
    `adapter.py:141-180`; `infrahub_sync/adapters/utils.py:65-80`.
  - Keep the tags and sites excerpt, and add the racked-device entry from the example, which shows
    a reference (`rack` → `LocationRack`, `device_type`, `platform`, `primary_ip`), a NetBox value
    with a nested field (`face.value`), a status translation, and filters (`parent_device` empty,
    `rack` not empty, `name` not empty). Source: `examples/netbox_to_infrahub/package.yml:66-90, 232-285`.
  - A reference field takes the NetBox object's `id` and resolves it to the mapped peer; a list of
    peers is sorted. Sources: `adapter.py:160-178`;
    `adapters/netbox/tests/test_netbox_reference_conversion.py:216-240`.
  - Endpoint names are the ones in the NetBox API, plural and with hyphens (`dcim.device-types`,
    `ipam.ip-addresses`). The list is at `/api/schema/swagger-ui/` on the NetBox instance. Sources:
    `package.yml` entry list (22 entries; `dcim.device-types`, `ipam.route-targets`, `ipam.ip-addresses`);
    current page line 107; NetBox REST API docs, "Interactive Documentation".
  - Device status: NetBox has seven statuses and the schema library five; the example translates
    them, and the table is in the example README. Link, do not copy. Source:
    `examples/netbox_to_infrahub/README.md:43-66`.
  - Custom fields are synced only when the mapping names them. Source: plan line 2490-2492
    (`migrating-from-netbox-or-nautobot.mdx` line 270 at `7013bdf6`). Verify against the current guide
    before drafting.
- Links: "Schema mapping reference" (`reference/schema-mapping.mdx`, which holds the NetBox patterns at
  lines 284–451 until "Map NetBox and Nautobot data" exists), and the schema collection
  `infrahub/traditional-infrastructure-sot` (current page line 35).

### Limits

- Why: the reader checks the limits when a sync does not produce what they expect (plan line 1058).
- Today: none as a section; parts are in lines 109–111.
- After, the page states:
  - Every plan and sync reads every record of each mapped endpoint. The adapter declares
    incremental extraction, but the service always requests a full read. Sources:
    `infrahub-sync-adapter.json:23`; `infrahub_sync/service/flow.py:520`;
    `docs/docs/reference/incremental-extraction.mdx:14-25`. pynetbox follows the `next` link of each
    page (pynetbox 7.8.0 `core/query.py:514-552`).
  - A list attribute cannot take a plain mapping; it needs a reference. The run stops with
    "It's not supported yet to have an attribute of type list with a simple mapping". Source:
    `adapter.py:157-159`.
  - Filtered peers: when a filter removes a NetBox record, the adapter drops references to it from
    optional relationships, keeps the other peers of a list, and logs a warning. Sources:
    `adapters/netbox/tests/test_netbox_filtered_references.py:166-198, 214-224`; current page line 109.
  - A record whose required relationship points only at filtered peers is left out of the plan as
    `required_peer_excluded_by_filter`; the read continues. A record whose required peer NetBox does
    not return is left out as `peer_not_found_in_source`; an optional missing peer keeps the record
    with an empty reference. Sources: `test_netbox_filtered_references.py:200-252`;
    `infrahub_sync/plan/problems.py:82-88`. This replaces current page line 111 ("the run stops with an
    error"), which the tests contradict.
  - The first lookup of a filtered peer kind that is not read yet reads that whole endpoint, and the
    later read of that kind reads it again. Source: `adapter.py:117-139`.
  - VRFs and IP namespaces: the example names each namespace after a NetBox VRF, so two VRFs with the
    same name are refused (`duplicate_source_identity`) while NetBox is read, before a plan exists.
    Link the ID-keyed recipe in `reference/schema-mapping.mdx:370-436`. Source:
    `adapters/netbox/tests/test_netbox_namespace_identity.py:1-16, 240-256`.
  - NetBox 4.7 interfaces return a count of IP addresses, not the list that the example's
    `ip_addresses` mapping reads, so that relationship maps to an empty list. Source:
    `adapters/netbox/tests/test_netbox_benchmark_changes.py:48-70`. Flag: confirm with the product owner
    whether this belongs on the page or only in the example.
  - Devices with the same name in two sites, and rack positions that are not whole numbers: link the
    example README, which describes the plan problems (`README.md:68-93`).

### Troubleshooting

- Why: four of the current adapter pages have one, and the model page ends with a table and an
  independent check (plan line 1059; Infrahub `configure-ldap.mdx:180-203`).
- Today: none.
- After, a table of symptom, cause and action, each row from the code:
  - Registration finding `missing-adapter`: no active version; install one (`managing-adapters.mdx:444-446`).
  - Run failure `adapter-not-installed` or another `adapter_unavailable` cause: link
    `managing-adapters.mdx#when-a-run-cannot-load-its-adapter`.
  - `adapter-role-mismatch`: `netbox` named as destination (`validation.py:464-474`).
  - `undeclared-setting`, `inline-credential-value`, `setting-contains-credential-material`,
    `endpoint-not-absolute`: a setting the declaration does not allow, a token in `settings`, a `url`
    with a user, query or fragment, a `url` without `http` or `https` (`validation.py:255-340`).
  - Run failure `token_rejected` (NetBox answered 401) or `permission_missing` (403): the token is
    wrong, a v2 token was stored without its `nbt_` prefix, or the token's account cannot read an
    endpoint. Source: `infrahub_sync/service/failure_cause.py:199-200, 252-270`; tutorial line 166.
  - `tls_certificate_rejected`, `system_timeout`, `system_unreachable`: certificate, timeout, address.
    Source: `failure_cause.py:264-270`; link `deploy/install/private-ca.mdx`.
  - "Invalid NetBox mapping path …": the first part of `mapping` is not a NetBox app (`dcim`,
    `ipam`, `circuits`, `extras`, `tenancy`, `virtualization`, `users`, `vpn`, `wireless`, `core`,
    `plugins`). Sources: `endpoint_records.py:19-32`; pynetbox `core/api.py:137-147`.
  - A misspelled endpoint after a valid app, such as `dcim.site`: pynetbox builds a request for any
    name (`core/app.py:82-83`), so the error comes from NetBox, not from the adapter. Which failure type
    the run records is not known (likely not 401 or 403, so not the two types above); open question 5.
  - Plan problems `required_peer_excluded_by_filter`, `peer_not_found_in_source`,
    `dropdown_value_not_in_choices`: link the Limits section and `plan-and-apply/running-a-sync.mdx:525-535`.
  - Independent check, proposed after the model page: request one endpoint with the same token,
    `curl -H "Authorization: Bearer nbt_…" https://netbox.example.com/api/dcim/sites/`, to tell a NetBox
    problem from a Sync problem. Source: NetBox REST API docs, "Authenticating to the API". This is a
    recommendation for the user to accept.

### Related pages

- Today: lines 115–120.
- After: Integrations overview; Store source credentials; Manage adapter versions; Schema mapping
  reference; Run Infrahub alongside NetBox (`guides/netbox-nautobot-side-by-side.mdx`); Migrate from
  NetBox or Nautobot; NetBox demo tutorial; "Map NetBox and Nautobot data" and "Prepare the Infrahub
  schema" once they exist (plan lines 1065–1070).

### Deliberately elsewhere (plan lines 1066–1070)

- Running the adapter outside the service: removed.
- Loading the example schema: "Prepare the Infrahub schema" (planned). Until then, the NetBox demo
  tutorial.
- Rules for every mapping: "Map fields, identifiers and relationships" (planned); until then the
  schema mapping reference.
- Model-by-model NetBox mapping, custom fields, VRF strategies: "Map NetBox and Nautobot data" (plan
  line 2462).

## Inbound links

Links to this page at `72e373027`. A renamed `## Requirements` heading breaks the first three.

- `examples/netbox_to_infrahub/README.md:8` and `:29` → `netbox.mdx#requirements`
- `docs/docs/get-started/demo.mdx:133` → `netbox.mdx#requirements`
- `docs/docs/deploy/install/compose-deployment.mdx:429` → `netbox.mdx#requirements`
- `docs/docs/guides/migrate-from-netbox-nautobot.mdx:262, 280`, `docs/docs/guides/netbox-nautobot-side-by-side.mdx:97`, `docs/docs/reference/schema-mapping.mdx:469` → the page
- Redirect `/adapters/netbox` → `/integrations/netbox` in `docs/docusaurus.config.ts:132-133`.

## Open questions for the user

Answered by the user on 2026-12-09 (decisions applied in the draft):

1. Destination role: the page describes the source role of version 1.0.1 from its declaration.
   Peering Manager is the only adapter planned as a destination.
2. Install source: `opsmill/infrahub-sync-adapters` becomes public; the page describes `main` at
   `ed49176` (version 1.0.1). The tag is not published yet: the install command uses
   `netbox/v1.0.1` with a `TODO(release)` comment. No branch is named.
3. v1 tokens: whether they keep working with NetBox 5.0 is not known. Left out of the prose; TODO
   comment on the page.
6. NetBox 4.7 interface response: not decided. Left out of the prose; TODO comment on the page.
8. Supported NetBox version: 4.6.10, stated as the version that was tested.

Still open:

4. Which ref do example links use after the release? They point at `feature/v3-develop` (plan line
   4107 lists branch names as text to remove). The user said all examples will be redone and renamed
   later, so the links stay for now.
5. Which failure type does a run record when NetBox answers 404 for a misspelled endpoint such as
   `dcim.site`? Not tested. TODO comment on the page.
7. Is "a token with write disabled is enough" correct for every endpoint the example reads? Reasoned
   from the NetBox REST API docs and from the adapter's read-only calls (`adapter.py:88, 103, 115`);
   not tested against a running NetBox.

## Corrections ledger

Decisions from the user on 2026-12-09, recorded as rules for every revision:

- Do not name a branch as an install source. Reason: a branch is never read by an install
  (`managing-adapters.mdx:170`), and `001-adapters-workspace` goes away.
- Do not mention environment variables the adapter reads outside a registered sync (`NETBOX_*`).
  Reason: 3.0 does not support running an adapter outside the service.
- A fact the user says is not known stays out of the prose, as a `{/* TODO: … */}` comment.
- Do not cite the fork of the adapter repository; cite `opsmill/infrahub-sync-adapters` `origin/main`.

## Gate summaries

The user is not available; each gate is recorded here instead of being sent.

### Step 0, triage

- Kind of work: new feature docs. The page exists, but the plan entry rewrites it, and the facts for
  most new sections (requirements, limits, troubleshooting) come only from code.
- What is missing: no source says whether the adapter will write to NetBox, which repository and tag
  readers install from, or which NetBox versions are supported (open questions 1, 2, 8). Without them
  the page says what version 1.0.0 declares and what was measured, and nothing about later releases.
- Route: Step 1, then Step 2, then Step 2.5 (the plan entry is an agreed outline), Step 2.7, Step 3.
- Pull requests: one, for this page.
- Step 0.5: repository `opsmill/infrahub-sync`, docs root `docs/docs/`, Docusaurus sidebar
  `docs/sidebars.ts`, redirects through `@docusaurus/plugin-client-redirects` in
  `docs/docusaurus.config.ts`, default branch `main` (3.0 work on `feature/v3-develop`), branch
  `docs/outline-netbox` from `72e373027`.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 1 and Step 2, pre-flight and audit

- Branch `docs/outline-netbox` created from `72e373027`; working tree clean.
- Baseline build: not run. The brief stops before drafting and allows no change to `.mdx` files, so
  there is nothing for a build to check at this phase.
- Current page (120 lines): opens with "Use this adapter" and configuration; vendor description
  (lines 13–17); requirements with a branch link and two sentences that repeat the run refusal
  (lines 19–25); direction (27–31); schema collection (33–35); a correct 3.0 example (37–68); settings
  table (70–73); an environment-variable paragraph that 3.0 does not support (75); mapping excerpt
  (77–107); a filter paragraph whose last part the tests contradict (109–111); related guides (115–120).
  No troubleshooting, no limits section. Not tutorial-shaped.
- V2 page (141 lines): `pip install pynetbox`, V2 `config.yml` with an inline token, `LocationGeneric`
  regions and sites. Source material only.
- Tone calibration: `integrations/credentials.mdx`, `integrations/managing-adapters.mdx`.
- Inbound links: listed in "Inbound links".
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.5, review of the plan entry

- The plan entry (lines 1022–1077) is the agreed outline. Placement matches the navigation map
  (Infrahub Sync owns adapter content). No spoke is missing; no tutorial shape.
- Findings: the five differences in "Where this outline differs from the plan entry".
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`.

### Step 2.7, comparable docs and the code

- Comparables read: the Airbyte GitHub source page (prerequisites with token permissions, setup,
  supported streams, limitations and troubleshooting, in one fixed order); the NetBox REST API page
  (token formats, write-disabled tokens, pagination, Swagger); the model page from the plan, Infrahub
  `configure-ldap.mdx` (prerequisites with a read-only account, troubleshooting table, an independent
  check with a command-line tool). The Meltano `tap-netbox` hub page returned 404 and was not read. The
  plan's own benchmark of Meltano and dlt connector pages (plan lines 421–429) is reused.
- What the research changed: a troubleshooting table plus an independent `curl` check, after the
  model page; token access in Requirements, after Airbyte and the LDAP page.
- Code accuracy pass: done for the declaration, `pyproject.toml`, `uv.lock`, `adapter.py`, all eight
  test files (docstrings and the filtered-reference test bodies), the shared helpers in
  `infrahub_sync`, the validation codes, the failure types and the full-read setting. Discrepancy found:
  current page line 111 against `test_netbox_filtered_references.py:200-252`.
- Domain lifecycle (adapter): install, activate, validate configurations, run, upgrade, remove.
  Each is on `managing-adapters.mdx`; the page links it and states only what is NetBox-specific.
- Sourceable proposals: in the page outline. Questions only the user can answer: "Open questions".
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3, outline

- Scope: option B recommended. Placement: Integrations, reference with short how-to sections, no
  cross-repository work. Pattern: single page. Why-layer: sourced. Tutorial: none. One pull request.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`.
- Not read, with reason: `01-principles/tutorial-shape-test.md` (no tutorial in scope);
  `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md`
  (patterns not recommended); `03-patterns/comparison-page.md` (not a comparison page);
  `03-patterns/section-wide-migration.md` (one page). Draft-row and later files: not needed before
  drafting, which this brief excludes.

### Step 4 to Step 8, drafting and build (no gate; recorded for the record)

- Page rewritten: `docs/docs/integrations/netbox.mdx`, 236 lines (the plan's range is 80 to 150;
  the Limits and Troubleshooting sections take about 70).
- Changed from the outline while drafting:
  - Section headings: "Stored credential" became "Store the NetBox token"; "Example mapping" became
    "Map NetBox records".
  - The NetBox 4.7 interface limit is a TODO comment, not prose (open question 6 not decided).
  - The misspelled-endpoint failure type is a TODO comment (open question 5).
  - Custom fields: "the adapter reads only the custom fields your mapping names" became "a sync
    writes only the custom fields that your mapping names", because the adapter reads whole records.
  - Optional missing peer: the plan keeps the record and lists a `peer_not_found_in_source` problem
    (`infrahub_sync/plan/problems.py:430-451`; `infrahub_sync/adapters/references.py:8-20`).
- Sidebar (Step 5): no change; the path did not change. Redirects (Step 7): the repository uses
  `@docusaurus/plugin-client-redirects`; the existing `/adapters/netbox` redirect still applies; no
  `redirects-pending` mechanism exists here. Cross-references (Step 8): the `#requirements` anchor is
  kept, so the four inbound anchor links resolve; no other page changed.
- File outside the page: `.vale/styles/Infrahub/sentence-case.yml`, `NetBox` added to the exceptions,
  so headings that name NetBox pass the sentence-case rule.
- Build (Step 6): `pnpm run build` in `docs/` passed; `docs/build` deleted afterwards.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-8-cross-reference.md`.

### Step 9, pre-PR audit

- Factual pass: each claim re-checked against the source in its final wording; the list with
  sources is in `integrations-netbox.checks.md`, "Facts checked against the source in the final
  text". Two corrections made during the pass: the filtered-peer sentence now separates relationships
  with one peer (link unchanged) from those with several (`test_netbox_filtered_references.py:297-342`),
  and the optional missing peer sentence (see above).
- Placement pass: the file is at the agreed path, in Integrations, as a reference page.
- Customer-data pass: no customer, prospect or person names, no real hostnames or addresses in the
  page, the PR body or the commit; examples use `netbox.example.com` and `infrahub.example.com`.
- Voice pass: subject walk 91 entries (73 sentences and list items, 12 table rows), 15 rewritten;
  verb walk 45 verbs, 5 replaced; both in `integrations-netbox.checks.md`. Naturalness read: the page
  read through once, continuously; three sentences re-wrapped and two page-as-actor links rewritten as
  "see" links.
- Terminology pass: "node", "peer", "sync configuration", "stored credential", "plan", "run" used as
  the docs use them; identifiers checked against the declaration and `validation.py`.
- Corrections-ledger sweep: no branch named as install source; no `NETBOX_*` variable; not-known
  facts only in TODO comments; no fork cited.
- Overview content: the first two sentences say what the adapter reads and when to choose it; links
  at the end carry a description.
- Thin input: the why-layer comes from the guides and the plan; no unsourced value claim.
- Rules read since the last gate: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`.

### Step 10, PR description

- Written to `dev/specs/docs/integrations-netbox.pr.md`; the repository has no PR template, so the
  skill's headings are used. Not opened as a pull request.
- Rules read since the last gate: `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.

## Round 3 (revision against the code at `fa4d86ae5` and adapters `origin/main` `24dc154`)

The user is not available; gates are recorded here.

### Findings from re-checking every claim

- Adapter files `adapters/netbox/` are identical between `ed49176` and `24dc154`; version 1.0.1, no tag published (TODO(release) stays).
- Wrong claim removed: the VRF bullet said the sync fails while it reads NetBox. Since spec 007 the second VRF is a `duplicate_source_identity` entry of the load report and the read continues (`adapters/netbox/tests/test_netbox_namespace_identity.py:240-252`; `infrahub_sync/__init__.py:1012-1044`); the plan lists one problem naming both records and leaves both out (`infrahub_sync/plan/problems.py:417-455`, `367-372`).
- Wrong claim removed: the list-attribute bullet quoted "It's not supported yet…". The adapter raises it at `adapter.py:157-159`, but the read loop wraps every other error as `RecordLoadError` (`infrahub_sync/__init__.py:887-888`), recorded as `record_load_failed` with the kind and source ID (`failure_cause.py:671-676`).
- Wrong claim removed: the troubleshooting row quoted "Invalid NetBox mapping path". The failure record holds the class of an unknown error, not its text (`infrahub_sync/service/flow.py:2190-2198`; `reference/sync-http-api.mdx:1905`); the row now says `internal_error`.
- Added: the adapter declares incremental extraction (`infrahub-sync-adapter.json:20`), and managed plans and syncs always extract in full (`reference/incremental-extraction.mdx:14-26`).
- Roles: recording an adapter source needs an administrator (`deploy/install/adapters.mdx:25-38`); an Adapter Manager installs from a saved source.
- Example excerpt: the device entry in the example has four filters and more fields; the page now says it is shortened.
- Vocabulary: "run" replaced by "sync"; "left out" kept for problem records only (`dev/guidelines/documentation-vocabulary.md`).

### Gate summaries (Round 3)

- Step 0: smaller update to an existing page, rewrite against a plan entry; route 1, 2, 2.7, 3; one pull request.
- Step 2: whole page read; findings above; no section needed restructuring.
- Step 2.7: comparable products and the code accuracy pass done in earlier rounds; re-run against the code at the new head.
- Step 3: scope B kept, plus the three corrections above. Placement unchanged.
- Rules read since the start of Round 3: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`
- Not read, with reason: `03-patterns/overview-page-content.md`, `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md` (read in an earlier round, not an overview page); `02-workflow/step-2.5-spec-review.md` (the plan entry was checked in round 1); `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change); `01-principles/tutorial-shape-test.md`, hub-and-spokes files, `03-patterns/comparison-page.md`, `03-patterns/section-wide-migration.md` (not in scope).
