# Outline: the Cisco ACI adapter page (`docs/docs/integrations/aci.mdx`)

Status: drafted on 2026-12-09 from this outline; see "Drafting decisions and changes" at the end. Written for the plan entry "One page for each adapter"
of the [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)
(plan lines 1022-1077), on the template "Use one template for every adapter page" (plan lines 419-443).

## Source abbreviations

- **Plan**: the documentation plan above, cited by line of its text export.
- **Today**: `docs/docs/integrations/aci.mdx` at commit `72e373027` (198 lines).
- **V2**: `docs/docs/adapters/aci.mdx` on `main` at `dbb5c03a` (173 lines).
- **Adapter**: `adapters/aci/infrahub_sync_aci/adapter.py` in
  [opsmill/infrahub-sync-adapters](https://github.com/opsmill/infrahub-sync-adapters/tree/main/adapters/aci)
  on `main`. The file on `main` is identical to the copy that was read.
- **Declaration**: `adapters/aci/infrahub-sync-adapter.json` in the same repository. On `main` it declares
  version `1.0.1`; the copy that was read declares `1.0.0`. The other lines are the same.
- **Tests**: `adapters/aci/tests/` in the same repository. Line numbers for the tests and for
  `pyproject.toml` come from a local copy that was not compared with `main`.
- **Example**: `examples/aci_to_infrahub/package.yml` in this repository (131 lines).
- **Validation**: `infrahub_sync/configuration/validation.py` in this repository.

## Decision summary

- **Kind of work:** new feature docs. The page exists, but its only reliable sources are the code and a
  plan entry, and the plan asks for a rewrite on a new template (plan line 1023).
- **Recommended scope:** a full rewrite on the template, 110 to 140 lines. A smaller edit would keep the
  V2 structure, the section for running the adapter outside the service, and three troubleshooting
  claims that the code contradicts (see "Corrections to today's page").
- **Page type:** reference with short how-to sections, as the plan says (plan line 1025). Single page,
  no child pages.
- **Placement:** unchanged. Integrations section, `docs/docs/integrations/aci.mdx`, sidebar entry
  `integrations/aci` (`docs/sidebars.ts` line 39). The redirect from `/adapters/aci` exists
  (`docs/docusaurus.config.ts` lines 80-81).
- **Three questions block drafting** (full list under "Open questions for the user"): where a reader
  installs the adapter from (Q1), whether the running of the adapter outside the service is removed from
  the code or only from the docs (Q2), and which APIC access the account needs (Q3).

## Page outline, section by section

The page follows the nine sections of the template in order (plan lines 431-441). Headings below are
proposals; none starts with "Use" (right-altitude rule).

### Opening paragraph (no heading): what the adapter reads, and when to use it

Why it exists: the reader checks that the adapter reads the records they need before configuring
anything (plan line 1033).

States:

1. The Cisco ACI adapter reads objects from an APIC through its REST API. Each mapping entry names one
   APIC request path, such as `class/fabricNode.json`, and the adapter sends one GET request to
   `<url>/<api_endpoint>/<path>` and reads the `imdata` list of the answer. Source: Adapter lines 236,
   244-258.
2. The adapter is not limited to a fixed list of classes: any path the APIC answers with an `imdata`
   list can be mapped. Source: Adapter lines 249-253. Not verified: Reasoned from the code; no test reads a class
   other than the example's. Flag for the adapter owner.
3. The example sync configuration maps five kinds from four classes: tenants (`fvTenant`) to
   `OrganizationCustomer`, the fabric (`fabricTopology`) to `LocationMetro` and `LocationBuilding`,
   fabric nodes (`fabricNode`) to `DcimPhysicalDevice`, and physical interfaces (`l1PhysIf`) to
   `DcimPhysicalInterface`. Source: Example lines 38-131.
4. The example does not map VRFs, bridge domains and their subnets, management addresses or device
   models. These are what the Nautobot SSoT ACI integration imports (comparable docs, below), so a
   reader coming from that integration will look for them. Source: Example; the
   [Nautobot SSoT ACI page](https://docs.nautobot.com/projects/ssot/en/latest/user/integrations/aci/).
5. When to use it (labelled recommendation, no source states it): a team that runs Cisco ACI fabrics
   and keeps its data center inventory in Infrahub uses this adapter to create the fabric's switches,
   interfaces and tenants as nodes from what the APIC already records, instead of entering them by hand.
   Not verified: Recommendation for the product owner to confirm. The plan has no ACI-specific situation; the
   situation for every adapter page is at plan line 1029.

Replaces today's lines 15-19 ("What is Cisco ACI?"), which describe the vendor's product, as the plan
asks (plan line 1075).

### Sync direction

States: version 1.0.x of the adapter declares only the source role. Registration refuses a sync
configuration that names `aci` as its destination, with the finding `adapter-role-mismatch`.
Sources: Declaration lines 6-8; Validation lines 465-473.

Does not state "ACI is a source only" or "Infrahub Sync does not write to ACI" (today line 33), because
the plan forbids that wording while destinations are being designed (plan line 1077). States what the
current declaration allows instead.

### Requirements

Why: the reader, or an Adapter Manager, has to install the adapter before the first sync (replaces the
plan's "container image" question, see "Differences from the plan entry").

States:

1. The Sync image holds no ACI adapter. An Adapter Manager or an administrator installs a version from
   the Git repository `opsmill/infrahub-sync-adapters`, directory `adapters/aci`, with a tag or a full
   commit SHA. Link to "Manage adapter versions". Sources: `docs/docs/integrations/managing-adapters.mdx`
   lines 5-15, 152-171; Today lines 23-25. Not verified: The repository is private and has no tag (Q1).
2. Without an active version, registration refuses the sync configuration with `missing-adapter`, and a
   run is refused with `adapter-not-installed`. Sources: managing-adapters.mdx lines 444-446 and 515-518.
3. The adapter needs no library beyond what Sync provides (`requests`, `urllib3`). Source:
   `adapters/aci/pyproject.toml` lines 6-12.
4. An APIC account with a username and password, and network access from each sync worker to the APIC
   address. The adapter logs in with `aaaLogin.json` and then sends only GET requests. Sources: Adapter
   lines 100-110, 186-188; no code calls `post` other than the login. Not verified: Which APIC role or security
   domain is enough is not known (Q3).
5. An APIC certificate signed by a private certificate authority: on a Compose deployment, the worker trusts the certificates of
   `INFRAHUB_SYNC_CA_CERTIFICATES` for the ACI adapter. Link to the private CA page. Source:
   `docs/docs/deploy/install/private-ca.mdx` lines 30-42.

Removes today's duplicated sentence (lines 25 and 27 both start "A run loads the active version").

### Stored credential

States: the block names a stored credential that holds the fields `username` and `password` of the
APIC account. One CLI example, and a link to "Store source credentials" for the web interface and for
changing the value.

- Sources: Declaration lines 16-26; `docs/docs/integrations/credentials.mdx` lines 77-98 and 118-123.
- `infrahub-sync credentials create apic-account --username <APIC username>`, which asks for the
  password without echoing it. Source: credentials.mdx lines 118-123.
- A Credential Manager or an administrator creates it. Source: credentials.mdx lines 47-52.
- Registration refuses `username` or `password` written in `settings`. Beside a `credential` key, the
  refusal is `credential_setting_with_named_credential` ("credential setting refused because the block
  names a credential"); in a block that names no credential, the finding is `inline-credential-value`.
  Sources: `infrahub_sync/configuration/models.py` lines 87-88 and 242-270; Validation lines 285-307,
  496-497; credentials.mdx lines 151-152.
- `credential-not-used` cannot occur for this adapter, because its fields do not depend on a setting
  (Declaration line 25). Not stated on the page; recorded here so the draft does not copy the generic
  sentence from the plan (plan line 1063).

### Example sync configuration

States: the source and destination blocks of the example, in the 3.0 format, with a link to
`examples/aci_to_infrahub/package.yml`. About 15 lines of YAML, taken from Example lines 1-26.

- Uses `https://apic.example.com` and the credential names of the example. Source: Example lines 14-26.
- Points to the repository file on the branch that the release documentation links to. Not verified: Today's link
  goes to `feature/v3-develop` (Today line 13); which branch the 3.0 docs link to is a question for the
  whole section, not this page.
- Does not repeat the mapping here; the mapping is the next section but one.

### Settings

A table with name, required, default and what it changes. Sources: Declaration lines 9-15; Adapter
lines 210-242; Validation lines 310-349; Tests `test_aci_verify_precedence.py` lines 108-121.

| Setting | Required | Default | What the page states |
| --- | --- | --- | --- |
| `url` | Yes | none | Address of the APIC. An absolute `http` or `https` URL with no user name, password, query or fragment, or registration refuses it. |
| `api_endpoint` | No | `api` | Path appended to `url`. A relative path with no scheme, address, query or fragment. |
| `verify` | No | `true` | Checks the APIC certificate. `false`, `0`, or the strings `"false"`, `"0"`, `"no"` in any letter case turn the check off. An empty string, a string with spaces around it, or `null` keeps it on. |

- States that no other setting is accepted: registration reports `undeclared-setting` for each other
  name. Source: Validation lines 255-282, 476-488.
- States that the request timeout (30 seconds) and the retries are fixed and have no setting (see
  Limits).

### Example mapping, with the APIC's own field names

Why: the reader writes the mapping from APIC attribute names (plan line 1058).

States:

1. A mapping entry's `mapping` is the APIC request path; each field's `mapping` is a path into the
   returned object, starting with the class name: `fabricNode.attributes.name`. Source: Example lines
   89-109; Adapter lines 280-283.
2. One example: the fabric nodes entry (Example lines 89-109), with the APIC attributes `name`,
   `serial`, `descr`, `role` and `fabricSt`, and the filter that keeps active nodes.
3. One example: the physical interfaces entry (Example lines 111-131), which needs the `aci_device_name`
   Jinja filter to reference the device.
4. The `aci_device_name` filter: when the adapter starts, it reads `class/fabricNode.json` once and
   records each node's ID and name. The filter returns the name for a node ID, or the ID unchanged when
   the ID is not in that record. Sources: Adapter lines 207-208, 319-346, 381-397.
5. How a device reference resolves: by the peer's source ID, then by a device whose `name` equals the
   value. Source: Adapter lines 297-317.
6. A mapping entry with no `fields` reads nothing from the APIC. Source: Adapter lines 246-248.
7. Filters and transforms run only on the source side. Source: Tests `test_aci_filter_role.py` lines
   1-9 and 66-67. Link to "Map fields, identifiers and relationships" for the rules that apply to every
   mapping (plan line 1069).

Drops today's "Basic device mapping" (lines 87-104), because it repeats the example without the
`description`, `location` and `status` fields, and today's separate "ACI-specific Jinja filters" section
(lines 131-168), which becomes item 4. The node-ID parsing in the transform is explained in one sentence.

### Limits

Each with its source:

- One GET request for each mapping entry, with no paging parameters. Whether the APIC returns every
  object of a large class in one answer is not known. Source: Adapter line 252. Not verified: Q4.
- Every sync reads every mapped class in full; the adapter does not read only changes. Source:
  Declaration line 27 (`incremental_extraction: false`).
- A request has a fixed time limit of 30 seconds. Retries on HTTP 429, 500, 502, 503 and 504 (three,
  with backoff) apply to GET, HEAD and OPTIONS only, so they do not apply to the login POST. Source:
  Adapter lines 89-98, 128.
- Fixed values of `false`, `0`, `""` and `[]` in a field's `static` are dropped. Sources: Adapter
  lines 278-279; plan line 1443.
- Only `fabricNode` objects get a source ID. Objects of other classes have none, so two objects that
  produce the same identifier values are reported as a duplicate identity and the second is left out.
  Sources: Adapter lines 348-367; `infrahub_sync/__init__.py` lines 1012-1044. Not verified: Reasoned from the
  code; flag for the adapter owner.
- Deletes: a plan can list nodes that the APIC no longer returns, and apply never executes a delete.
  Link to the plan-and-apply page. Source: `docs/docs/plan-and-apply/running-a-sync.mdx` lines 340-344.

### Troubleshooting

Each entry: what the reader views, the cause in the code, what to do. Sources are the code paths; none
of these messages was reproduced against an APIC. Not verified: Flag for the adapter owner to check.

1. **Wrong username or password.** The login fails with an HTTP error status and the log has "HTTP error
   when calling …aaaLogin.json". The adapter logs the warning "Failed to build device mapping from
   fabricNode data" and starts, then the first read fails with "Error fetching data from REST API".
   Sources: Adapter lines 112-135, 343-344, 251-256. Action: set a new value with `credentials set`.
2. **APIC not reachable.** The adapter fails while it starts, with "Connection error when calling
   <address>aaaLogin.json". Sources: Adapter lines 136-144; the `except` at line 343 does not catch the
   built-in `ConnectionError` raised at line 139. Action: check `url` and the worker's network access.
3. **Certificate check fails.** Same message as item 2, with the TLS error in it. Action: trust the
   private certificate authority (private-ca.mdx lines 30-42); `verify: false` turns the check off and
   establishes no trust. Source: Adapter lines 76, 84-86.
4. **Interfaces left out, or a placeholder device.** An interface whose device the APIC did not return,
   or whose transform produced a node ID instead of a name, is reported as `peer_not_found_in_source`
   in the plan's load report. A required reference leaves the record out. Sources: Tests
   `test_aci_reference_conversion.py` lines 85-142; Adapter lines 297-317. Action: check the
   `fabricNode` filter and that the "Built ACI device mapping with N entries" log line shows N > 0
   (Adapter line 340).
5. **A field is empty.** The attribute path does not exist in the APIC object, or the value is a dropped
   fixed value. Sources: Adapter lines 278-283.

Where the reader views the log of a run is not stated on this page; it links to the page on run
history. Whether a 3.0 worker can be set to DEBUG logging is not known, so the page does not tell the
reader to turn it on (Q5).

### Related pages

Store source credentials; Manage adapter versions; Map fields, identifiers and relationships; Run a
sync; Trust a private certificate authority.

## Sections removed from today's page

| Today | After | Reason |
| --- | --- | --- |
| "Use this adapter" (lines 7-13) | Content moves into "Example sync configuration" and "Stored credential" | Template order (plan lines 431-441). |
| "Environment variables" (lines 70-79) and the `CISCO_APIC_VERIFY` line in troubleshooting (line 175) | Removed | Running an adapter outside the service is not supported in 3.0 (plan line 1067, open question 11). Not verified: The code still reads these variables outside a registered run (Adapter lines 213-220; Tests `test_aci_client_settings.py` lines 94-117). Q2. |
| "Notes: login timestamps in UTC" (line 83) | Removed | Internal detail with no effect on the reader's configuration. |
| "Basic device mapping" (lines 87-104) | Replaced by the example's fabric nodes entry | Repeats the example with fewer fields. |
| "General debugging" (lines 194-197) | Replaced by the log line in troubleshooting item 4 | Its claim "Logs will not include secrets" is not supported: Adapter line 257 logs every raw object at DEBUG level. |

## Corrections to today's page

Recorded as a ledger: each applies to the whole page, not one sentence.

1. **Token refresh.** Today line 174 says the adapter "forces re-login when refresh data is
   unavailable". At Adapter line 109, a login answer without `refreshTimeoutSeconds` raises an error;
   the re-login at lines 167-169 happens only before the first login. The adapter never calls the APIC
   refresh request: it logs in again when the time has passed (lines 164-171). Rule: describe the login
   from the code, not from the V2 page.
2. **`order`.** Today line 180 tells the reader to put devices before interfaces in `order`. The example
   leaves `order` out because Sync computes it (Example lines 28-36). Rule: do not tell the reader to
   set `order` unless the code needs it.
3. **"Unable to locate the node device".** Today line 179 quotes this message. It is not in this
   repository or in the adapter. The plan reports a missing peer as `peer_not_found_in_source`. Rule:
   quote only messages found in the code.
4. **"Source only".** Today line 33. Rule: state what the declaration allows (plan line 1077).
5. **Vocabulary.** Today uses "configuration package" (lines 9, 37, 57). The plan uses "sync
   configuration" (plan lines 366, 4130). Rule: "sync configuration" everywhere.
6. **Classes read.** Today line 19 lists four classes as what the adapter reads. They are what the
   example maps. Rule: describe the adapter's reach from the code, the example's from the example.

## Differences from the plan entry

1. **Requirements.** The plan asks whether the default container image includes the adapter's library
   (plan lines 1041-1044). At `72e373027`, the image carries no adapter other than Infrahub, and every
   other adapter is installed from Git (managing-adapters.mdx lines 5-10, 515-518). The section states
   the install instead.
2. **Direction source.** The plan cites `capabilities.py` (plan lines 434, 1039). The role now comes
   from the adapter's declaration (Declaration lines 6-8) and is checked at Validation lines 465-473.
3. **Refused settings.** The plan cites `validation.py` lines 245-251 (plan line 1063); the finding is
   `undeclared-setting`, now at Validation lines 255-282 and 476-488.
4. **Direct use.** The plan removes the environment variables (plan line 1067); the code keeps them (Q2).
5. **Roles.** The plan says only an administrator creates credentials (plan line 1218). The docs at
   `72e373027` say a Credential Manager or an administrator (credentials.mdx lines 47-52), and an Adapter
   Manager or an administrator installs adapters (managing-adapters.mdx lines 27-33). The outline
   follows the docs at the commit.
6. **When to use the adapter.** The plan states the situation for all adapter pages (plan line 1029), not for ACI. The
   ACI sentence in the opening is a labelled recommendation.
7. **"What the adapter reads".** The plan has no entry of its own for ACI. The outline adds that the
   example's classes are not a limit of the adapter, and what the example leaves out.

## Comparable documentation benchmarked

- [Nautobot SSoT, Cisco ACI integration](https://docs.nautobot.com/projects/ssot/en/latest/user/integrations/aci/)
  and its [setup page](https://docs.nautobot.com/projects/ssot/en/latest/admin/integrations/aci_setup/):
  a table of ACI objects and what each becomes; the APIC address, the user name and password in a
  secret, and the certificate check as the three connection fields; tenants to ignore (`common`,
  `mgmt`, `infra`). What the outline takes: the "what maps to what" table becomes item 3 and 4 of the
  opening; the tenant filter is already in the example (Example lines 48-51).
- [Meltano Hub, `tap-github`](https://hub.meltano.com/extractors/tap-github/): one entry per setting,
  each with its default. What the outline takes: the settings table with a default column.
- The model page `deploy-manage/user-management/ldap/configure-ldap.mdx` in the Infrahub
  documentation (plan line 1026): prerequisites with the read-only account first, then connection, then
  mapping, then troubleshooting. What the outline takes: the requirements state the APIC account and
  network access before the configuration.

Adjacent choice inside Infrahub Sync: none for ACI. No other adapter reads an APIC; the Generic REST
API adapter cannot log in with `aaaLogin.json` (plan lines 1159-1176 list its methods).

## Open questions for the user

1. **Install source.** The page must say which repository, reference and directory an Adapter Manager
   installs. `opsmill/infrahub-sync-adapters` is private and has no tag; an install never reads a
   branch (managing-adapters.mdx lines 168-170); "Add the OpsMill repository" saves it with no token
   (managing-adapters.mdx lines 69-71); today's page links the branch `001-adapters-workspace`
   (Today line 23); the release list of maintained adapters is empty (managing-adapters.mdx line 83).
   Will the repository be public at 3.0, with which tag for `aci`, and will the release install it?
2. **Direct use.** The plan removes running an adapter outside the service (plan line 1067), and the
   code still reads `CISCO_APIC_URL`, `CISCO_APIC_USERNAME`, `CISCO_APIC_PASSWORD` and
   `CISCO_APIC_VERIFY` outside a registered run (Adapter lines 213-220). Is the page right to omit them?
   Should the code drop them?
3. **APIC access.** Which APIC role, privilege or security domain is enough for an account that logs in
   and reads the mapped classes (Adapter lines 100-110, 186-188)? No source says.
4. **Large fabrics.** Does the APIC return every object of a class in one answer, or does it cap the
   answer so that the adapter, which sends no paging parameters (Adapter line 252), reads only part of
   it? No source says.
5. **Logs.** Where does a reader view the adapter's log lines ("Built ACI device mapping with N
   entries", Adapter line 340) for a 3.0 run, and can DEBUG be turned on for one worker? No page at
   `72e373027` that was read says.
6. **When to use the adapter.** Confirm or correct the recommended "when to use it" sentence (opening item 5).
7. **Other classes.** Confirm that any APIC class path can be mapped (opening item 2), and whether the
   page should show one more example, such as VRFs (`fvCtx`) or bridge-domain subnets (`fvSubnet`),
   which the Nautobot SSoT integration reads. No example in the repositories maps them.
8. **Source IDs.** Confirm the duplicate-identity limit for classes other than `fabricNode` (Limits,
   item 5).
9. **Missing credential.** Which finding does registration report for an `aci` block with no
   `credential` key? `credential_admission.py` lines 126-128 say such a block gives no stored-credential
   finding, and the adapter then fails at run time with "username and password must be specified!"
   (Adapter lines 232-234). Whether validation refuses it earlier was not found.
10. **Example values.** The example hard-codes a city name and short name for `LocationMetro` and
    `LocationBuilding` (Example lines 58-86). Should the page's excerpt keep them, or should the
    example use a neutral value?

## Gate summaries

The user was not available. Each gate is written here instead of being sent.

### Triage

- **Kind of work:** new feature docs. The page exists, but the plan asks for a rewrite on a new template
  and the only sources are the code, the example and the plan entry; code shows how the adapter
  behaves, not when a team would use it.
- **What is missing:** a source for when a team uses this adapter (no ACI situation in the plan, plan
  line 1029); which APIC access the account needs; where the adapter is installed from. Each is an open
  question above.
- **Route:** Step 1, Step 2, Step 2.5 (the plan entry is an approved outline for all adapter pages),
  Step 2.7, Step 3.
- **Pull requests:** one, for this page only, as the plan decides (plan line 4160, open question 22).
- **Repository:** docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in
  `docs/docusaurus.config.ts` (client redirects plugin), branch `docs/outline-aci` from `72e373027`.

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
`02-workflow/step-0.5-detect-repo.md`

### Audit of today's page

- Today's page is 198 lines, in the V2 order: a "Use this adapter" section, the vendor description,
  requirements, direction, configuration, environment variables, two mapping examples, the Jinja
  filter, troubleshooting. It differs from V2 mainly in the 3.0 credential and install text.
- Weak sections: the vendor description (line 19); a duplicated sentence (lines 25 and 27); the
  environment variables (lines 70-79); three troubleshooting claims the code contradicts (corrections
  1-3); "Logs will not include secrets" (line 196). Nothing on the page is tutorial-shaped.
- Inbound links: none to `integrations/aci` in `docs/docs/` other than the sidebar and the redirect.
- Calibration pages read: the model page `configure-ldap.mdx` (headings and prerequisites), and
  `credentials.mdx` and `managing-adapters.mdx` for the current voice of this section.
- Baseline build (Step 1): not run. The brief limits this work to an outline, and no `.mdx` file changes.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
`02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Review of the plan entry

- Placement: the Integrations section of the Sync site is the canonical home for adapter pages
  (navigation map, "Cross-repo placement": "How Infrahub Sync works (concepts, configuration, adapters)"
  goes to the Sync repository). No change to main Infrahub is needed.
- Pattern: single page; the plan's template is a fixed section order, not hub and spokes.
- Findings: the seven differences listed under "Differences from the plan entry". Each needs the
  user's decision; the outline applies the code value and names the difference.

Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`

### Comparable docs and gaps

- Benchmarked: Nautobot SSoT ACI (user and setup pages), Meltano Hub `tap-github`, the Infrahub LDAP
  model page.
- Sourceable proposals adopted in the outline: a table of what the example maps and what it does not;
  a settings table with defaults; the APIC account and network access listed first; troubleshooting
  rebuilt from the code's failure paths.
- Questions only the user can answer: Q1 to Q10 above.
- Domain operations checked: install and replace an adapter version (managing-adapters.mdx), create and
  change the credential (credentials.mdx), plan and apply including deletes (running-a-sync.mdx lines
  340-344). Each changes what the page claims, and each is covered by a statement or a link.

Rules read since the last gate: none

### Outline

- Scope: full rewrite on the template, 110 to 140 lines (plan range 80-150, plan line 1071).
- Placement: unchanged, `docs/docs/integrations/aci.mdx`, per the navigation map's cross-repo rule.
- Pattern: single page, reference with short how-to sections.
- When to use the adapter: one reasoned sentence, labelled for the product owner (Q6). All other claims are sourced.
- Tutorial: none in scope.
- Pull request: one, this page only.
- Not produced at this phase: the checks file (`integrations-aci.checks.md`). Its subject and verb walks
  check drafted prose, and nothing is drafted.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
`01-principles/product-terminology.md`, `03-patterns/decision-rules.md`,
`03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`

Rule files in the Plan row not read: `03-patterns/hub-and-spokes.md` and
`03-patterns/hub-and-spoke-scope.md` (the recommended pattern is a single page),
`03-patterns/tutorial-extraction.md` and `01-principles/tutorial-shape-test.md` (no tutorial in scope),
`03-patterns/comparison-page.md` (not a "which of these" page).

## Drafting decisions and changes (2026-12-09)

Decisions from the user, applied:

- Install source: `adapters/aci` of opsmill/infrahub-sync-adapters, `main` at `ed49176`, version 1.0.1.
  The install command uses the tag form `v1.0.1` with a `TODO(release)` comment. Adapter file and
  declaration on `main` were compared with the copy read for the outline: `adapter.py` is identical, the
  declaration differs only in its version. The line numbers above therefore hold for `main`.
- `CISCO_APIC_*` environment variables: dropped from the page (Q2 closed).
- APIC role or security domain: TODO comment in Requirements (Q3 deferred to the adapter owner).
- "When to use it": one sentence, with a TODO comment for the product owner (Q6).
- The three troubleshooting corrections are kept.

Changes made while drafting, against the outline:

- The excerpts of the two example entries are shortened (fields `description`, `location` and the
  `status` transform left out) and labelled as shortened.
- The distinguished name format is described from the example's transform (third segment `node-<ID>`),
  not with a full sample value, because no source holds one.
- Troubleshooting quotes messages as worker log lines and points to "Find why a run failed" for what
  the CLI prints, because the failure record holds the error class, not its text
  (`running-a-sync.mdx` lines 674-678). Where the reader views the worker log is a TODO (Q5).
- Q4 (large classes) is a TODO in Limits. Q7, Q8, Q9 and Q10 are carried to the PR description or
  left out of the page; Q9 is not stated on the page.
- Page length: 169 lines, above the plan's 80-150, because of the three YAML and two shell blocks
  (about 50 lines).

### Pre-PR audit (Step 9)

- Factual pass: each claim re-read against `adapter.py` and the declaration on `main`
  (`ed49176`), `validation.py`, `models.py`, `credentials.mdx`, `managing-adapters.mdx`,
  `running-a-sync.mdx`, `private-ca.mdx` and `examples/aci_to_infrahub/package.yml` and `schema.yml`.
  Findings fixed in the draft: a sample distinguished name with no source (replaced), "Because `device`
  is required" stated without its source (now "In the example schema", `schema.yml` interface
  relationship `device`, `optional: false`), excerpts not labelled as shortened (labelled).
- Placement: `docs/docs/integrations/aci.mdx`, unchanged; sidebar and redirect unchanged.
- Customer data: no customer, person, real hostname or address on the page, the checks file, the PR
  description or the commit message. The example's city name is not on the page.
- Voice failure modes and naturalness: two sentences rewritten (subject walk 11 and 70); read through
  once continuously.
- Terminology: "sync configuration", "stored credential", "Adapter Manager", "Credential Manager",
  identifiers checked against the code.
- Corrections ledger: seven entries checked in `integrations-aci.checks.md`; all hold.
- Overview content: the opening says what the adapter reads and when it applies (TODO for the
  product owner); no paths to choose between.
- Thin input: the "when to use" layer has no source; it is a TODO and an open question in the PR.
- Walks: subject walk 83 listed, 2 rewritten; verb walk 29 listed, 1 replaced;
  `dev/specs/docs/integrations-aci.checks.md`.
- Build: `pnpm run build` passed, no broken link or anchor. rumdl: 1 MD031 fixed, then no issues.
  Vale: 1 `Infrahub.spelling` error fixed, then 0. Word check: no match.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
`01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
`01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `_checklist.md`,
`02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`,
`02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
`02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`,
`02-workflow/step-11-lint-commit-push.md`

Steps 5 and 7: no change, because the page path did not change. Step 8: no page links to an anchor of
this page.

### PR description (Step 10)

Written to `dev/specs/docs/integrations-aci.pr.md`. The repository has no PR template, so the headings
of the skill's template are used. Not opened.

Rules read since the last gate: none

## Revision pass (2026-12-10)

Rules read: all rows of the Required reads table except `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the page path and sidebar did not change), `03-patterns/decision-rules.md`, `single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `tutorial-shape-test.md`, `comparison-page.md` (single adapter page, no tutorial, not a comparison page; the first two were read in the earlier round).

Re-verified against `adapters/aci` on `origin/main` (commit `24dc154`, version 1.0.1, no tags) and this branch: settings, retries, login, device mapping, reference resolution, `duplicate_source_identity`, finding codes, CLI options, link anchors.

Changes: description added; table rows for `fabricNode` and `l1PhysIf` state the filters of the example instead of "spine and leaf switches" and "physical interfaces"; `credentials set` needs `--username` again; new requirement on `sync_versions`; worker log read command from the Read logs page; release TODO now notes the repository is private. No new open questions.
