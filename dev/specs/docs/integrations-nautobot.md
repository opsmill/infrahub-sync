# Outline: the Nautobot adapter page

Status: outline for review. Nothing is drafted. Written on 2026-12-09 on branch
`docs/outline-nautobot`, from commit `72e373027`.

## Decision summary

- Page: `docs/docs/integrations/nautobot.mdx`, the page that exists today (moved there by PR #476).
  Kind of work: new feature docs written over an existing page, because the template, the 3.0
  credential and adapter-install model, and most facts come from code and a plan entry, not from the
  current page.
- Page type: reference, with short how-to sections, on the adapter template of the plan
  ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
  "Use one template for every adapter page", plan.txt lines 419-443; "One page for each adapter",
  lines 1023-1077).
- Pattern: single page. One adapter, one concept, one configuration task, 80 to 150 lines
  (plan.txt line 1071). No child pages, no tutorial.
- Largest correction found: version 1.0.1 of the adapter cannot read Nautobot 1.x. It locks
  `pynautobot` 2.7.2 (`adapters/nautobot/uv.lock` lines 605-606, range `>=2.5,<3` in
  `adapters/nautobot/pyproject.toml` line 12), and `pynautobot` 2.x raises "Nautobot version 1
  detected" when the server's REST API version is below 2.0 (`pynautobot/core/api.py` lines 135-139,
  installed copy of 2.7.2). The current page offers a Nautobot v1 schema tab and a Nautobot 1.x
  example (`nautobot.mdx` lines 44-81). The outline drops the v1 material and asks whether to say
  so on the page (open question 3).
- Blocking open questions: where a reader installs the adapter from (no public address and no
  release tag known), which 3.0 example to link (none exists for Nautobot), and the Nautobot 1.x
  statement. See "Open questions for the user".

## Placement

- Section: Integrations, the section where a reader "connects the system they sync from: chooses an
  adapter and stores its credentials" (plan.txt lines 313-315). The page is already there.
- Repository: `opsmill/infrahub-sync` only. The navigation map gives the Infrahub Sync site
  ownership of adapter pages (`04-infrahub/docs-navigation-map.md`, "Cross-repo placement": "How
  Infrahub Sync works (concepts, configuration, adapters)"). No change in `opsmill/infrahub`.
- Sidebar: no change. The page keeps its path and its sidebar entry, so Step 5 and Step 7 (redirects)
  have nothing to do for this page.

## Who reads the page and why

- Reader: a person who chose the Nautobot adapter on the Integrations overview, or searched for
  "Nautobot", and who has access to the Nautobot REST API (plan.txt line 1027).
- Reader question: what does this adapter read, what does it need, and how do I configure it and
  map its data? (plan.txt line 1028)
- Situation (sourced, plan.txt line 1029): a team that connects one system needs to know which records
  the adapter reads, which access it needs, and what the source system calls each field, before it
  writes a mapping. Teams found that the documentation showed one example for each system and left
  them to work out the rest kind by kind (NetBox discovery brief, "Implementation-stage friction";
  Comprehensive Discovery Brief, product requirement 9, both cited in the plan entry).
- Why a team syncs from Nautobot at all (sourced): to migrate to Infrahub one domain at a time, or to
  keep Infrahub current while Nautobot stays in use. Sources: plan.txt lines 333-334 ("moving from
  NetBox or Nautobot"); `docs/docs/integrations/overview.mdx` line 19 ("Existing Nautobot deployments
  migrating to or syncing with Infrahub"); the two guides `guides/migrate-from-netbox-nautobot.mdx`
  and `guides/netbox-nautobot-side-by-side.mdx`. The page states this in one sentence and links the
  two guides. It does not argue for either.

## The page, section by section

The order is the plan's template. Line counts are targets.

### Opening (no heading), 3-5 lines

Why: the reader decides from the first lines whether the adapter reads their records. The page does
not open with the word "use" (right-altitude rule), and it drops the vendor description "What is
Nautobot?" (current page lines 15-19; plan.txt line 1075 asks to replace vendor descriptions).

States:

- The `nautobot` adapter reads records from the Nautobot REST API: any list endpoint that a mapping
  names by its dotted path, such as `dcim.devices`, `dcim.locations` or `ipam.prefixes`, and endpoints
  of Nautobot apps under `plugins.`. Source: `infrahub_sync/adapters/endpoint_records.py` lines 19-32
  (`resolve_endpoint` walks the dotted path; its docstring names `plugins.foo.bar`); adapter
  `adapter.py` lines 124-126 and 173-178.
- It reads every page of each endpoint. Source: `adapter.py` line 178 calls `endpoint.all()`;
  `pynautobot/core/query.py` lines 318-372 follow the `next` link, and with `threading=True`
  (`adapter.py` line 106) fetch the remaining pages in parallel with up to 5 requests at a time.
- Teams sync from Nautobot to migrate to Infrahub, or to keep Infrahub current while Nautobot stays in
  use; link the two guides (sources above).

### Direction, 2-3 lines

Why: a reader who plans to write to Nautobot needs to know before they start (plan.txt lines
1036-1039).

States:

- Version 1.0.1 of the adapter declares the source role only: `"roles": ["source"]`
  (`adapters/nautobot/infrahub-sync-adapter.json` lines 6-8). Registration refuses a sync configuration
  that names `nautobot` as the destination with the finding `adapter-role-mismatch` ("adapter
  'nautobot' does not support the destination role"). Sources: plan.txt line 434;
  `infrahub_sync/configuration/validation.py` lines 65 and 464-472 at `72e373027`.
- Wording rule from plan.txt line 1077: do not write that the adapter "is a source only" as a
  permanent fact. Write what this version declares. Whether a later version writes to Nautobot is
  open question 5.

### Requirements, 10-15 lines

The heading keeps the anchor `#requirements`, which `deploy/install/compose-deployment.mdx` line 430
and `get-started/nautobot-to-existing-infrahub.mdx` line 276 link to.

Why: two people act before the first sync: an Adapter Manager installs the adapter, and the reader
needs a Nautobot token and Nautobot data that the adapter can read (plan.txt lines 1041-1049).

States:

- The Sync image holds no `nautobot` adapter. An Adapter Manager or an administrator installs a version
  from Git. Sources: `docs/docs/integrations/managing-adapters.mdx` lines 5-10, 25-32, 79-83 (the
  maintained-adapter list of this release is empty, so a start installs nothing) and 240-256 (install
  command for a maintained adapter, with `--directory`). The directory is `adapters/nautobot`.
  The repository address and the tag are open question 1. Link "Manage adapter versions" for the steps;
  do not repeat them.
- The installed version carries its own library, `pynautobot`; Sync does not provide it. Sources:
  `adapters/nautobot/changelog/+carries-pynautobot.changed.md` line 1; `pyproject.toml` lines 6-13.
  This replaces the plan's item "whether the default container image includes the adapter's library"
  (plan.txt line 1041), which predates adapters installed from Git.
- Without an active version, registration reports `missing-adapter` for a configuration whose source
  is `nautobot`, and a run is refused with `adapter-not-installed`. Sources: current page lines 25-27;
  `infrahub_sync/configuration/validation.py` line 72; `infrahub_sync/adapter_files/loading.py`
  lines 13 and 757; `managing-adapters.mdx` lines 444-446.
- Nautobot 2.x. The adapter's library refuses a Nautobot server whose REST API version is below 2.0
  (correction above). Measured with Nautobot 2.4.41 and `depth: 1`, by working through the tutorial,
  not by an automated test (`docs/docs/deploy/install/platforms-and-limits.mdx` lines 28-38).
- A Nautobot API token whose user can read every endpoint the mapping names. Source: the tutorial
  `get-started/nautobot-to-existing-infrahub.mdx` line 76 ("source credentials that can read the
  mapped objects"). The exact Nautobot permissions are not stated in any source (open question 6).
- The worker reaches Nautobot at the `url` of the sync configuration. `localhost` inside the worker is
  the worker's container. Source: tutorial lines 222-225.
- Nautobot data the sync needs: every Location and Device has a `status`, and every Device has a
  `role`, also when the mapping does not map them; a record missing either fails the run. Source:
  tutorial lines 36-39 and 378-380; plan.txt line 1061 asks for this addition. Not checked against
  code: it is an observation from a measured tutorial run, for the reviewer to confirm (open question 8).

### Stored credential, 5-8 lines

Why: a Credential Manager or an administrator creates the credential before the sync configuration
can be registered (plan.txt lines 1046-1049).

States:

- One field, `token`: the Nautobot API token. Sources: declaration lines 15-23 (`credential_fields.fixed.token`);
  `docs/docs/integrations/credentials.mdx` line 92.
- The block names the credential with `credential:`; `settings` holds no token. A `token` in
  `settings` beside `credential:` is refused when the file is read, with the message "contains
  credential settings beside a named credential: token" (`infrahub_sync/configuration/models.py`
  lines 241-260). A `token` in a block that names no credential is refused with
  `inline-credential-value` (`validation.py` lines 71 and 284-307).
- Who creates it: a Credential Manager or an administrator (`docs/docs/deploy/security/accounts.mdx`
  line 42; `credentials.mdx` line 6). Command: `infrahub-sync credentials create nautobot-token`,
  which prompts for the value (current page lines 107-112). Link "Store source credentials" for the
  web interface and the rest.
- Nautobot receives the token in the `Authorization: Token <value>` header
  (`adapters/nautobot/tests/test_nautobot_client_settings.py` line 88).

### Example sync configuration, 20-25 lines

Why: the reader starts from the example (plan.txt lines 1051-1054).

States:

- A 3.0 sync configuration with the `nautobot` source block and an `infrahub` destination block, as on
  the current page (lines 89-105) and in the tutorial (lines 171-211): `format_version: 1`,
  `credential: nautobot-token`, `url`, `verify_ssl`, `depth: 1`, and a two-kind `schema_mapping`.
  Values use `example.com` hosts.
- A link to a 3.0 example in a repository. None exists for Nautobot: `examples/nautobot-v1_to_infrahub/config.yml`
  and `examples/nautobot-v2_to_infrahub/config.yml` are V2 files with an inline token (lines 1-12 of the v2
  file), and the adapter repository has only `examples/netbox_to_infrahub`. Open question 2.
- One line: register it, then plan and apply, with links to the Mapping and "Plan and apply" pages
  (current page line 11). No commands beyond the credential command.

### Settings, table plus 8-10 lines

Why: each setting changes what the adapter reads or how it connects (plan.txt line 1056).

| Setting | Required | Default | Behavior | Source |
| --- | --- | --- | --- | --- |
| `url` | Yes | none | Address of the Nautobot server; the client calls `<url>/api/`. Registration requires an absolute `http` or `https` URL with no user information, query or fragment. | `adapter.py` lines 98 and 102-104; test lines 29 and 86; `validation.py` lines 55-57 (`url` is in `_ABSOLUTE_URL_SETTING_NAMES`), 489-494 (each allowed URL setting is checked) and 310-339 |
| `verify_ssl` | No | `true` | Checks the server certificate. `false` skips the check, also when the deployment trusts its own CA bundle. | `adapter.py` lines 100 and 106-107; `infrahub_sync/adapters/utils.py` lines 11-30; `deploy/install/private-ca.mdx` lines 54-60 |
| `depth` | No | not sent | Integer 0 to 10, sent as the `depth` query parameter on every list request. Nested peers are expanded to that depth. | `adapter.py` lines 55-76, 87-90, 178 |

Also states:

- Any other key is refused at registration with `undeclared-setting` (declaration lines 9-14;
  `validation.py` lines 255-281).
- `depth: 1` is needed when a mapping reads a field of a nested peer, such as `device_type.model`;
  without it, Nautobot 2.4.41 returns a reference with no `model` field. Source: tutorial lines 59-61
  and 229-230; plan.txt line 1061.
- A higher `depth` makes every response larger on every page, most of all on large endpoints such as
  `dcim.interfaces`. Source: current page lines 120-125 (written by the adapter's author).
- An out-of-range `depth` passes registration and fails the run when the adapter starts, before the
  first request. Source: `adapter.py` lines 86-90 and 73-75; registration checks only the setting name
  (`validation.py` lines 255-281). The failure type that `runs show` reports for it is not
  checked (open question 7).
- `NAUTOBOT_ADDRESS`, `NAUTOBOT_URL` and `NAUTOBOT_TOKEN` in the worker's environment are ignored for a
  registered sync. Source: `infrahub_sync/configuration/credentials.py` lines 61-73; test lines 1-9 and
  78-88. The page says this in one line, because V2 used these variables. Running the adapter outside
  the service is removed (plan.txt line 1067), so the current page's sentence about direct use
  (line 118) goes.
- Fixed, not settable: up to 5 parallel requests and 3 retries per client (`adapter.py` line 106).

### Example mapping with Nautobot field names, 25-35 lines

Why: the reader writes the mapping from the source system's names (plan.txt line 1058).

States:

- The current two-kind example (`dcim.manufacturers` to `OrganizationGeneric`, `dcim.platforms` to
  `InfraPlatform`, current page lines 138-163), or the tutorial's locations and devices example
  (lines 191-211). Recommendation: the tutorial example, because it shows a nested field
  (`device_type.model`), a reference (`location` to `site`) and why `depth: 1` matters, and the
  tutorial is being replaced (plan.txt line 4085), so the page keeps that content. Reviewer to choose.
- How a reference resolves: for a field with `reference`, the adapter reads the `id` of the peer that
  Nautobot returns inside the record, and finds the mapped peer with that ID. A peer that the source does not return is a
  `peer_not_found_in_source` problem through a required relationship, and a placeholder with a load
  report entry through an optional one. Source: `adapter.py` lines 180-222;
  `infrahub_sync/plan/problems.py` line 88.
- Nautobot names a reader needs: Nautobot 2.x has no `Site` model; sites are `dcim.locations` with a
  `location_type` (tutorial lines 374-377); status fields are objects, so map `status.name`
  (`docs/docs/reference/schema-mapping.mdx` line 458); IP namespaces are `ipam.namespaces`
  (tutorial lines 384-390).
- Where to find endpoint names: `/api/docs/` on the Nautobot server (current page line 165).
- Example Infrahub schema: link to the Nautobot v2 example schema in `opsmill/infrahub`
  (current page line 51) and to "Prepare the Infrahub schema" for loading it (plan.txt line 1068).
  The `curl` download tabs (current page lines 55-74) go to that page.

### Limits, 6-8 lines

States:

- Source only in version 1.0.1 (Direction).
- Nautobot 1.x is not read (correction above; open question 3).
- Every plan reads every record of each mapped endpoint. The declaration sets
  `incremental_extraction: true` (line 24), but the service starts each `plan` and `sync` with no state
  from an earlier run, so every extraction is full. Source: `docs/docs/reference/incremental-extraction.mdx`
  lines 14-25.
- A list attribute (not a relationship) with a plain `mapping` is not supported: the run fails with
  "it's not supported yet to have an attribute of type list with a simple mapping". Source:
  `adapter.py` lines 200-202.
- Plans list deletions and do not apply them (plan.txt line 2944). One line, with a link to "Supported
  platforms and limits".

### Troubleshooting, 12-18 lines

Why: plan.txt line 1059. Output examples only here (plan.txt line 1071).

| What the reader views | Cause and fix | Source |
| --- | --- | --- |
| `missing-adapter` at registration, `adapter-not-installed` on a run | No active `nautobot` version; an Adapter Manager installs one | sources in Requirements |
| `token_rejected` | Nautobot answered with status 401 | `failure_cause.py` lines 200 and 262-263 |
| `permission_missing` | Nautobot answered with status 403 | `failure_cause.py` lines 200 and 264-265 |
| `tls_certificate_rejected` | The worker does not trust the Nautobot certificate; add the CA, see "Trust a private certificate authority" | `failure_cause.py` lines 196 and 266-272; `private-ca.mdx` lines 28-42 |
| `system_unreachable`, `system_timeout` | Wrong `url`, or the worker cannot reach Nautobot | `failure_cause.py` lines 197-198 |
| Run fails with "Invalid Nautobot mapping path" | A segment of `mapping` is not a Nautobot endpoint | `endpoint_records.py` lines 26-31 |
| Run fails with "Nautobot version 1 detected" | Nautobot server is 1.x | `pynautobot/core/api.py` lines 135-139 |
| Run fails on `depth` | Value outside 0-10 or not an integer | `adapter.py` lines 73-75 |
| A record fails for a missing `status` or `role` | Nautobot data, see Requirements | tutorial lines 36-39 |

Not checked: which status Nautobot sends for a wrong token and for a missing permission (open
question 11), so the two rows name the status and not the cause. Also not checked: the failure type
shown for the last four rows. `runs results` saves no exception message (tutorial lines 350-352), so
the reader reads the worker log for those. Verify both before drafting.

### Related pages, 4-6 lines

Plan titles, with the file that exists at `72e373027`:

- "Store source credentials": `integrations/credentials.mdx`.
- "Manage adapter versions": `integrations/managing-adapters.mdx`.
- "Migrate from NetBox or Nautobot": `guides/migrate-from-netbox-nautobot.mdx`.
- "Run Infrahub alongside NetBox or Nautobot": `guides/netbox-nautobot-side-by-side.mdx`.
- "Prepare the Infrahub schema": not written yet. Until it exists, the loading steps stay where they
  are today, in `integrations/overview.mdx` ("Load an example schema into Infrahub", line 84), and the
  page links there; the `curl` tabs stay on this page until that page exists.
- "Map fields, identifiers and relationships": not written yet; link `reference/schema-mapping.mdx`
  until then.
- "Map NetBox and Nautobot data": not written yet; its content is in `reference/schema-mapping.mdx`
  line 453 and later.

## Adjacent choice the page settles

The Integrations overview says a Nautobot server can also be read with the Generic REST API adapter
(`overview.mdx` line 76). The page states the one difference the sources support: this adapter reads
every page of an endpoint (sources in the Opening), while the Generic REST API adapter reads only the
first page of a response split into pages (plan.txt line 1164, from `genericrestapi.mdx` line 21 at
`7013bdf6`). One sentence, in the Opening or in Limits. No comparison section.

## Deliberately elsewhere

- Loading the example schema, and the `curl` tabs: "Prepare the Infrahub schema" (plan.txt line 1068).
- Rules for every mapping (filters, transforms, identifiers): "Map fields, identifiers and
  relationships" (plan.txt line 1069).
- Namespace and VRF mapping patterns: "Map NetBox and Nautobot data" (plan.txt line 3843). The page keeps
  only the one-line fact that namespaces are `ipam.namespaces`.
- Installing an adapter version: "Manage adapter versions".
- Running the adapter outside the service, and the generated Python examples for developers (current
  page lines 29-31, 118): removed for customers (plan.txt line 1067, open question 11 of the plan).
- The tutorial's measured-run notes and the recorded delete of the `default` namespace
  (tutorial lines 396-411): not adapter behavior; left to "Run your first sync" and the guides.

## What changes from today's page

| Section today | After |
| --- | --- |
| "Use this adapter" first, names "configuration package" (lines 9-13) | Opening says what the adapter reads; "sync configuration" (plan vocabulary, plan.txt line 366) |
| "What is Nautobot?" vendor text (lines 15-19) | Removed |
| Requirements mixes install, run refusal and developer imports (lines 21-31) | Requirements for the reader: adapter installed, Nautobot 2.x, token, reachability, data |
| Direction "Nautobot → Infrahub" (lines 33-37) | What version 1.0.1 declares |
| v1 and v2 schema tabs with `curl` (lines 39-74) | Link to the v2 schema; loading moves; v1 dropped |
| V2 `config.yml` links (lines 78-83) | 3.0 example (open question 2) |
| Settings in prose (lines 114-125) | Table with defaults, plus `undeclared-setting` and environment variables |
| No limits, no troubleshooting | Both added |

## Gate summaries

The user was not available. Each gate below is what the gate message would have said.

### Step 0, triage

- Kind of work: new feature docs. The page exists, but its replacement follows a template that no
  current adapter page follows, and its facts come from the adapter code and a plan entry
  (SKILL.md, "Use cases": a page whose only sources are code and a plan entry is new feature docs).
- What exists: the approved plan entry, the adapter code and tests, the current 3.0 page, the V2 page,
  the Nautobot tutorial. What is missing: the repository address and tag to install from, a 3.0
  example, the Nautobot permissions a token needs. Each is an open question below.
- Route: Step 1, Step 2, Step 2.5 (the plan entry is an approved outline), Step 2.7, Step 3.
- Pull requests: one, for this page (plan.txt line 4160: after the move, each page gets its own pull
  request).
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Step 0.5 and Step 1, repository and branch

- Docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts` (entry `integrations/nautobot`,
  line 47). The repository's default branch is `main`, but this page exists only on the 3.0 line: the
  drafting pull request starts from `72e373027` (PR #476) and targets the branch PR #476 merged into.
  Step 7 has no work because the page does not move; `docs/docusaurus.config.ts` line 129 already
  redirects to `/integrations/nautobot`. Branch `docs/outline-nautobot` from `72e373027`, tree clean.
- Baseline build not run: the brief limits this task to research and the outline, and no `.mdx` file
  changes. It runs at Step 6 when the page is drafted.

### Step 2, audit of the current page

- `nautobot.mdx`, 175 lines. Section findings: opens with the configuration (lines 9-13); vendor
  description (15-19); Requirements mixes three readers (21-31); v1 schema and example that the
  adapter cannot read (44-53, 80); `curl` loading tabs that belong to "Prepare the Infrahub schema"
  (55-74); V2 `config.yml` links (78-83); one paragraph names direct use without the service (118);
  no limits and no troubleshooting. Not tutorial-shaped.
- Neighbours: headings scanned for `integrations/netbox.mdx` (same structure as today's Nautobot
  page) and the model page `deploy-manage/user-management/ldap/configure-ldap.mdx` in
  `opsmill/infrahub` (prerequisites, connection, mapping, validate, troubleshooting, related
  resources; first 20 lines read). Read in part for facts: `integrations/credentials.mdx` (lines
  1-100), `integrations/managing-adapters.mdx` (lines 1-256 and 430-490).
- Inbound links to `integrations/nautobot.mdx`, from a grep of `docs/docs`, `docs/sidebars.ts` and
  `docs/docusaurus.config.ts`: `deploy/install/platforms-and-limits.mdx` line 32 (anchor
  `#configuration-parameters`, which the outline removes: Step 8 updates it, open question 10);
  `deploy/install/compose-deployment.mdx` line 430 and `get-started/nautobot-to-existing-infrahub.mdx`
  line 276 (anchor `#requirements`, kept); `guides/migrate-from-netbox-nautobot.mdx` lines 262 and 281;
  `guides/netbox-nautobot-side-by-side.mdx` line 98; `reference/schema-mapping.mdx` line 470;
  `sidebars.ts` line 47; `docusaurus.config.ts` line 129.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
  `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`,
  `01-principles/corrections-ledger.md`.

### Step 2.5, review of the plan entry

- Placement matches the navigation map. Single page is right; no missing spokes.
- Findings against the plan entry, each carried into the outline:
  1. Requirements item 3 (default image includes the library) no longer applies: adapters are
     installed from Git and carry their library. Replaced by "an Adapter Manager installs a version".
  2. The plan names "administrator" for credentials; the code at `72e373027` has a Credential Manager
     role (`accounts.mdx` line 42). The outline names both.
  3. The plan does not mention Nautobot 1.x; the code shows version 1.0.1 cannot read it.
  4. The plan asks for a link to a 3.0 example; none exists for Nautobot.
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`.

### Step 2.7, comparable docs and code accuracy

- Comparable docs read through a fetch agent (the Airbyte page was read verbatim for its first half,
  and as a summary for its troubleshooting, reference and changelog): Airbyte GitHub source page (prerequisites, setup, supported sync modes,
  supported streams, limitations including rate limits and token scopes, troubleshooting, config
  reference); Nautobot SSoT ServiceNow setup page (prerequisites, configuration, duplicates, no list of
  what it reads, no troubleshooting). Airbyte names what the connector reads and the token scopes it
  needs; the outline adds both (endpoints in the Opening, token permissions as open question 6).
  The plan's research also covered Meltano and dlt connector pages (plan.txt lines 421-429).
- Code accuracy pass: done against the adapter, its declaration, its tests, `pynautobot` 2.7.2, and
  the Sync validation, credential and failure-cause modules. Facts and line numbers are in each
  section above. Lifecycle check: the adapter's operations are install, register, plan, apply; apply
  and verify do not read the source (`managing-adapters.mdx` line 144), so the page needs nothing on
  them beyond Limits.
- Sourceable additions proposed: reading every page; `undeclared-setting`; ignored environment
  variables; failure types for 401, 403, TLS and connection errors; list-attribute limit; full read on
  each plan; Nautobot 1.x refusal.
- Not sourceable (questions): token permissions; future destination role; installing address and tag.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`.

### Step 3, outline

- Scope: replace the page on the template (recommended), because the current page's v1 material is
  wrong for version 1.0.1 and the template adds limits and troubleshooting that the plan requires.
  The smaller option, fixing only the v1 material and the links, leaves the page off the template that
  the other adapter pages follow.
- Placement: Integrations, path unchanged, `opsmill/infrahub-sync` only.
- Pattern: single page.
- Why-layer: sourced (plan.txt line 1029; overview line 19; plan.txt lines 333-334). No reasoned
  claim on the page needs vouching except the choice of example mapping, labeled as a recommendation.
- Tutorial: none in scope.
- Pull requests: one for this page.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
  `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`,
  `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`.
- Not read, with reason: `01-principles/tutorial-shape-test.md` (no tutorial in scope);
  `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md`
  (pattern not recommended); `03-patterns/comparison-page.md` (not a comparison page);
  `03-patterns/section-wide-migration.md` (one page). Draft and Ship rows: not in scope for this
  task, which stops after the outline.

### Decisions received on 2026-12-09, and changes made while drafting

The user answered the blocking questions (drafting brief of 2026-12-09):

- Install source: `opsmill/infrahub-sync-adapters`, public, `main` at `ed49176` (adapter version
  1.0.1). The install command uses `--ref v1.0.1` with a `TODO(release)` comment for the tag name.
  Adapter citations now point to `origin/main` at `ed49176`; there the Nautobot package and
  declaration differ from the outline's earlier citations only in the version number.
- The adapter is for Nautobot 2.x; the page states that Nautobot 1.x is not supported and makes no
  promise about a later version. The v1 schema and v1 example are dropped (answers open question 3).
- A 3.0 example is created: `examples/nautobot_to_infrahub/package.yml`, converted from
  `examples/nautobot-v2_to_infrahub/config.yml` with the conversion code of `configs convert`
  (answers open question 2). The V2 directories are unchanged.
- Environment variables read outside a registered sync are not mentioned.
- Unknown facts stay out of the prose, as MDX `TODO` comments (open questions 6, 7 and 11).

Changes from the outline while drafting:

- Settings: the anchor `#configuration-parameters` is not kept; `platforms-and-limits.mdx` line 32
  now links `#settings` (answers open question 10).
- Example mapping: the tutorial's locations and devices mapping, as the outline recommended (open
  question 9, decided here because no answer came; the reviewer can still swap it).
- The `curl` download tabs are dropped rather than kept: the page links the v2 schema file and the
  section "Load an example schema into Infrahub" of `overview.mdx`, and the v1 tab is gone with the
  decision above.
- Retries: refined from the code of `pynautobot` 2.7.2 (`core/api.py` lines 42-43, 102-108): three
  retries only for HTTP 429, 500, 502, 503 and 504.
- Link texts use the current page titles ("Manage stored credentials", "Use custom CA
  certificates") rather than the plan titles.
- The heading "Map Nautobot data" became "Example mapping" (Vale `Infrahub.sentence-case`).
- The troubleshooting row for a record without `status` or `role` is dropped: the message the run
  shows is not known. The requirement stays in Requirements.
- The example needs files beside it that the outline did not plan: `config.yml` (the configuration
  body, which `tests/cli/test_parity_and_closure.py` lines 483-491 require for every
  `examples/*/package.yml`) and one entry in `tests/data/declaration_parity/findings.json`
  (`tests/configuration/test_declaration_parity.py` lines 280-287 and 344-345). The package sets
  `depth: 1`, because three of its fields read nested records.
- Page length: 160 lines, above the plan's 80 to 150, because of the troubleshooting table and the
  example mapping.

### Step 9, pre-PR audit

- Factual pass: every claim on the page re-checked against its source after the last rewrite.
  Corrections: the retry sentence (the library retries five statuses only), the link titles, who
  records an adapter source (administrator only, `managing-adapters.mdx` lines 27-37), the
  `status`/`role` wording (the tutorial states it as a requirement); the limit on deletions was
  restored. Sources are listed in the PR description.
- Placement pass: the page stays at `integrations/nautobot.mdx` in the Integrations section; the
  example sits in `examples/` next to the others; no sidebar change.
- Customer-data pass: no customer or person named; hosts are `example.com` in the page and
  `demo.nautobot.com` (the public Nautobot demo) and `localhost` in the example.
- Voice pass: three-layer review. Subject walk 101 lines, 14 rewritten; verb walk 44 lines, 3
  replaced or removed; both in `dev/specs/docs/integrations-nautobot.checks.md`. Naturalness read once through:
  the section openings differ (definition, rule, list, table), no repeated construction found.
- Terminology pass: "sync configuration" per the plan's vocabulary; command and YAML identifiers
  checked against the code.
- Corrections ledger: no user corrections.
- Overview content and thin input: the opening says what the adapter reads and the two situations
  (migration, side by side) with links; the why-layer for Nautobot is thin by design on a reference
  page and lives in the two guides.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
  `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
  `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
  `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `_checklist.md`,
  `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`,
  `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `01-principles/audit-rigor.md`,
  `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`.

### Step 10, PR description

- Written to `dev/specs/docs/integrations-nautobot.pr.md`. The repository has no PR template, so it
  uses the skill's headings. Not opened. Open questions in it: the tag name, the token's Nautobot
  permissions, the failure type of three errors, the HTTP status Nautobot sends for 401 and 403
  cases, and the changelog fragment that `AGENTS.md` asks for.
- Steps 5 and 7: no sidebar change and no redirects, because the page path does not change.
- Rules read since the last gate: `02-workflow/step-10-pr-description.md`,
  `02-workflow/step-11-lint-commit-push.md`.

## Corrections ledger

No user corrections in this session.

## Open questions for the user

1. Answered 2026-12-09: install from `opsmill/infrahub-sync-adapters`, public for the release, `main`
   at `ed49176` (version 1.0.1); the tag name is not published yet (`TODO(release)` in the page).
   The question was: `managing-adapters.mdx` lines 82-86 and 249-256 name
   `https://github.com/opsmill/infrahub-sync-adapters` and "the release tag of the adapter", and the
   repository had no tags.
2. Which 3.0 example does the page link? `examples/nautobot-v1_to_infrahub/config.yml` and
   `examples/nautobot-v2_to_infrahub/config.yml` are V2 files with an inline token, and the adapter
   repository has no Nautobot example. Convert the v2 file before the release, add one to the adapter
   repository, or show only the inline example? (plan.txt line 1074 asks the same.) Blocks the Example
   section.
3. Version 1.0.1 cannot read Nautobot 1.x (`pynautobot/core/api.py` lines 135-139). Does the page say
   so in Limits, and do the `nautobot-v1` example and the v1 schema link go? Is Nautobot 1.x support
   planned? Blocks Requirements and Limits.
4. The current page links `opsmill/infrahub-sync-adapters/tree/001-adapters-workspace/...` (line 23).
   Which branch or tag should links to the adapter code use?
5. Destination role: in which release, if any, can a Nautobot version write to Nautobot? (plan.txt line
   1077; plan open question 25.)
6. Which Nautobot permissions does the token's user need: read (`view`) permission on each mapped
   endpoint's model only? No source states it (tutorial line 76 says only "can read the mapped
   objects").
7. To verify before drafting, from the code: which failure type `runs show` reports for an invalid
   `depth`, an invalid mapping path or a Nautobot 1.x server. `failure_cause.py` lines 351-378 fall back
   to `internal_error` when no typed error matches; whether the read loop wraps these `ValueError`s in
   `RecordLoadError` (`record_load_failed`, line 301) was not traced.
8. The `status` and `role` requirement (tutorial lines 36-39) comes from a measured run, not from code.
   Is it a Nautobot rule for every version 2.x, and does it hold when the mapping does not read those
   fields?
9. Which example mapping does the page show: the current manufacturers and platforms example
   (`integrations/nautobot.mdx` lines 138-163), or the tutorial's locations and devices example
   (`get-started/nautobot-to-existing-infrahub.mdx` lines 191-211, recommended)?
10. The anchor `#configuration-parameters`, linked from `platforms-and-limits.mdx` line 32: keep it on
    the Settings heading, or update the link?
11. Which HTTP status does Nautobot 2.x send for a wrong or expired token, and for a token whose user
    lacks a permission? The failure type depends on it (`failure_cause.py` lines 262-265: 401 gives
    `token_rejected`, 403 gives `permission_missing`). No source read states Nautobot's answer.

The three that most block drafting: 1 (where to install from), 2 (which example), 3 (Nautobot 1.x).

## Source mapping

- Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
  saved as plan.txt: lines 313-315 (Integrations), 419-443 (template), 1023-1077 (adapter pages),
  1200-1258 (credentials page), 2939 and 2944 (tested versions, limits), 4085 (tutorial replaced),
  4126-4166 (open questions).
- Adapter code: `opsmill/infrahub-sync-adapters`, `origin/main` at `ed49176` (version 1.0.1). Line
  numbers cited in this outline were re-checked there: `pyproject.toml` line 12 (`pynautobot>=2.5,<3`),
  `uv.lock` lines 605-606, declaration lines 6-8, 9-14, 15-23 and 24, `adapter.py` lines 55-76, 106,
  178 and 180-222 are unchanged; the changelog fragment's line 1 now reads "installs `pynautobot` as a
  dependency". Files: `adapters/nautobot/infrahub-sync-adapter.json`, `pyproject.toml`, `uv.lock`,
  `changelog/+carries-pynautobot.changed.md`, `infrahub_sync_nautobot/adapter.py`,
  `tests/test_nautobot_client_settings.py`.
- Library: `pynautobot` 2.7.2, `core/api.py` lines 135-139, `core/query.py` lines 306-372.
- Sync code at `72e373027`: `infrahub_sync/adapters/endpoint_records.py`, `infrahub_sync/adapters/utils.py`,
  `infrahub_sync/configuration/credentials.py`, `infrahub_sync/configuration/validation.py`,
  `infrahub_sync/service/failure_cause.py`, `infrahub_sync/plan/problems.py`,
  `infrahub_sync/adapter_files/loading.py`.
- Docs at `72e373027`: `docs/docs/integrations/nautobot.mdx`, `overview.mdx`, `credentials.mdx`,
  `managing-adapters.mdx`; `docs/docs/get-started/nautobot-to-existing-infrahub.mdx`;
  `docs/docs/deploy/install/platforms-and-limits.mdx`, `private-ca.mdx`; `docs/docs/deploy/security/accounts.mdx`;
  `docs/docs/reference/incremental-extraction.mdx`, `schema-mapping.mdx`.
- V2 page: `origin/main:docs/docs/adapters/nautobot.mdx` (source material only).
- Comparable docs: <https://docs.airbyte.com/integrations/sources/github>,
  <https://docs.nautobot.com/projects/ssot/en/latest/admin/integrations/servicenow_setup/>.
- Model page: `opsmill/infrahub` `docs/docs/deploy-manage/user-management/ldap/configure-ldap.mdx`.

## Revision of 2026-12-10 (page revised again on docs/page-integrations-nautobot)

Re-verified against `opsmill/infrahub-sync-adapters` `origin/main` at `24dc154` (the Nautobot project is unchanged since `ed49176`) and the branch head. Changes:

- `sources create` now has `--public`: without it the command asks for a token (`cli_adapter_access.py` lines 207-238).
- List attribute with a plain `mapping`: the run fails with `record_load_failed`, and the record holds the kind and source ID, not the message (`infrahub_sync/__init__.py` lines 885-888, 428-443; `failure_cause.py` lines 449 and 671-676).
- Invalid `depth`, invalid mapping path and Nautobot 1.x: failure type `internal_error`, class only, no message (`utils.py` lines 177-181, `failure_cause.py` lines 526 and 718-721). Resolves the TODO on the failure type.
- Limits claim on full reads confirmed by `reference/incremental-extraction.mdx` lines 14-26.
- Added `description`; linked the log page for the worker log.
- Still open: Nautobot's HTTP status for a wrong token and a missing permission; the token's Nautobot permissions; the release tag (the repository is private and has no tags today); whether `status` and `role` are required for every Nautobot 2.x version.
- Rules read: all files of the Start, Research, Plan (except overview-page-content, tutorial/pattern files: single adapter page), Draft, Build (step-6, step-8) and Ship rows.
