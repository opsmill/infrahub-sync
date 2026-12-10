# Outline: the Generic REST API adapter page

Status: drafted on 2026-12-09 from this outline, with the user's decisions of the same day applied
(see "Decisions after the outline" and "Drafting changes" at the end). The page is
`docs/docs/integrations/genericrestapi.mdx` (185 lines before, moved by PR #476 at commit `72e373027`).

Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
cited below as "plan" with line numbers of its text export. Entries used: "Use one template for every
adapter page" (plan 419-443), "One page for each adapter" (plan 1023-1077), "Example mappings for the
Generic REST API adapter" (plan 1151-1198), "Store source credentials" (plan 1200-1258), "Choose an adapter"
(plan 975-1021), "Sync from a system with a REST API and no adapter" (plan 2606-2648), open questions
(plan 4126-4166).

Adapter code: repository `opsmill/infrahub-sync-adapters`, directory `adapters/genericrestapi/`, at
`ed49176` on `main` (2026-12-09, declaration and `pyproject.toml` version `1.0.1`), which the user
chose as the version the page describes. File references below without a repository name are in
that directory at `ed49176`: `infrahub-sync-adapter.json` (cited "declaration"),
`infrahub_sync_genericrestapi/adapter.py` (cited "adapter.py"), `pyproject.toml` and `tests/`.
Re-checked for the draft: `adapter.py` at `ed49176` is byte-identical to the copy first read, and
the declaration differs only in `version` (line 58), so every line number below holds; the three
test names cited exist at `ed49176`. References to `infrahub_sync/...` are in this repository at
`72e373027`.

## Decision

**Kind of work:** new feature docs for an existing page. The plan marks the entry \[rewrite\], the
page's only 3.0 sources are code and a plan entry, and the current page predates the adapter
template, so the skill treats it as new feature docs.

**Pattern:** single page, reference with short how-to sections, on the plan's adapter template
(plan 1025, 431-441). No hub, no child pages, no tutorial. Decision rules: one concept and one
workflow under 300 lines is a single page.

**Scope options:**

- **Asked for (plan entry):** rewrite the page on the nine-part template, remove direct adapter use,
  move system-specific settings to `rest-api-examples.mdx`. About 120-150 lines.
- **Fuller rework (recommended):** the same, plus a "Limits" section built from the code that neither
  the plan nor the current page states (no query parameters at all, a JSON object response only,
  top-level response key only, an identifier key on every record, no list attribute from a plain
  field, no Bearer or OAuth header). About 150 lines, at the top of the plan's 80-150 range.
  Reason: "when to use it" cannot be stated honestly without these limits, and the plan's own open
  contradiction about pagination (plan 1018, 2646, 4100) is settled by them in the code.

**Placement:** Integrations section, `integrations/genericrestapi.mdx`, sidebar entry unchanged
(`docs/sidebars.ts` line 41). The navigation map places Infrahub Sync adapter content in the Sync
repository ("Cross-repo placement": "How Infrahub Sync works (concepts, configuration, adapters)").
No Infrahub main change.

**Where the content of today's page goes:**

| Today (line) | Goes to |
| --- | --- |
| Opening and "Use this adapter" (5-11) | Rewritten as "What the adapter reads, and when to use it" |
| "Requirements" (13-17) | Rewritten as "Install the adapter"; keeps the `{#requirements}` anchor (4 inbound links) |
| "Sync directions supported" (19-23) | Rewritten as "Direction", without "source only" (plan 1077) |
| "How the adapter reads data" (25-29) | "What the adapter reads" and "Limits" |
| "Configuration", credential commands (31-79) | Example configuration; credential commands move to "Store source credentials" (link only) |
| "Configuration parameters" and auth table (81-103) | "Settings"; keeps the `{#configuration-parameters}` anchor (linked from `peering-manager.mdx` line 66) |
| "Direct adapter use" (105-116) | Removed: plan 1067, open question 11 ("removed"); `GENERICRESTAPI_*` hints removed from the declaration in commit `c1d2b95` |
| "Response handling" (118-135) | "Settings", under `response_key_pattern` |
| "Schema mapping" (137-162) | "Example mapping"; filter operations stay on the shared mapping reference (plan 1069) |
| "Common issues" (164-181) | "Troubleshooting", as a table |
| "For adapter developers" (183-185) | Removed from this page: writing an adapter is on `authoring-adapters.mdx`; the Peering Manager and Webex relationship gets one sentence (see open question 1) |

**Content that goes to `integrations/rest-api-examples.mdx`, not this page** (plan 1151-1198):
the four systems' settings (`url`, `api_endpoint`, `auth_method`, `response_key_pattern`), the data
each example maps, and the links to `examples/<system>_to_infrahub/`. This page links to it once,
from "Example mapping". **Content that goes to `guides/rest-api-without-adapter.mdx`** (plan
2606-2648): the step-by-step path from checking an API to a first applied plan. This page links to
it from "When to use it". Neither page exists yet; until they do, the links are left out (plan
414-416: no page links to a page that does not exist).

## Page outline, section by section

Title: "Generic REST API adapter" (unchanged). Opening: a capability statement, not "Use".

### 1. What the adapter reads, and when to use it

Why: the reader checks that the adapter can read their system before configuring anything (plan 1033).

- The adapter reads JSON records from a system that has a REST API and no adapter of its own. For
  each `schema_mapping` entry it sends one `GET` request to `<url>/<api_endpoint>/<mapping>` and takes
  the records from that one response. Sources: adapter.py 101-113; `infrahub_sync/adapters/rest_api_client.py` 62, 105-106.
- It reads only the first response of each mapping entry: it follows no link to a next page, and a
  registered configuration cannot add a query parameter (see "Limits"). Sources: adapter.py 101-113; declaration `allowed_settings`; `infrahub_sync/adapter_files/declaration.py` 94-119.
- When to use it, three conditions the reader checks against their API documentation: the records of
  one kind come back in one JSON response; the request needs one of the supported headers or HTTP
  basic authentication; each record has an `id` or another key ending in `_id`. Sources: adapter.py
  101-153, 163; `rest_api_client.py` 32-50; `infrahub_sync/adapters/utils.py` 83-96. **Reasoned**:
  framing the code facts as a checklist is a recommendation.
- When a dedicated adapter exists for the system, the reader uses it instead. Source:
  `integrations/overview.mdx` lines 74-78 (existing page, SME-written).
- Situation (the why-layer), **reasoned, for the product owner to confirm**: a team needs records from a
  tool that has a REST API but no adapter, such as an in-house inventory service, and wants them in
  Infrahub with the same plan and review as any other source, instead of a script of its own. Sources:
  plan 2612 (the situation of the REST guide, from the messaging brief and the capabilities page);
  plan 1157. The example systems in `overview.mdx` lines 52-56 (ServiceNow, Infoblox and others) are
  not repeated here, because the sources do not say whether those APIs return all records in one
  response (plan 1018, 2646).

### 2. Direction

Why: a reader who plans to write to the system needs to know whether the declaration allows it (plan 1038).

- The declaration allows the adapter only as a source: `"roles": ["source"]`. Registration refuses a
  configuration that names `genericrestapi` as the destination, with `adapter-role-mismatch`. Sources:
  declaration line 4-6; `infrahub_sync/configuration/validation.py` line 65.
- Not written: "source only" or "does not write" as a permanent property (plan 1077). Whether a later
  release adds the destination role is not known (open question 6).

### 3. Install the adapter `{#requirements}`

Why: the Sync image does not include this adapter, so nothing works until it is installed. This
replaces the plan's template item 3 ("whether the default container image includes the adapter's
library", plan 435, 1041), which was written before adapters were installed from Git.

- The Sync image includes only the Infrahub adapter. `genericrestapi` is installed from Git by an
  Adapter Manager or an administrator, on the Adapters page or with `infrahub-sync adapters install`.
  Link to "Manage adapter versions". Sources: `infrahub_sync/adapter_files/declaration.py` 40-48;
  `integrations/managing-adapters.mdx` lines 5-15, 25-38, 152-160; `infrahub_sync/cli_adapters.py` 552.
- A start of the Sync API installs nothing for this release: the list of maintained adapters is empty.
  Sources: `infrahub_sync/maintained_adapters.json`; `managing-adapters.mdx` lines 82-83.
- Without an active version, registration reports `missing-adapter` and a run is refused with
  `adapter-not-installed`. Sources: `validation.py` line 72; `infrahub_sync/adapter_files/loading.py` 134, 757.
- The adapter needs no library beyond what Sync provides: its only dependency is `infrahub-sync`, and it
  sends requests with the REST client of the Sync package. Sources: `pyproject.toml` line 6; adapter.py 8-19.
- Which address, directory and tag the reader installs is not known (open questions 2 and 3). The
  section gives the directory `adapters/genericrestapi` and leaves the tag as a placeholder until then.

### 4. The fields of the stored credential

Why: a Credential Manager or an administrator creates the credential before registration (plan 1048).

- One table, `auth_method` to the fields of the credential and the request header the adapter sends:

  | `auth_method` | Credential fields | Request |
  | --- | --- | --- |
  | `token` (default) | `token` | `Authorization: Token <token>` |
  | `x-auth-token` | `token` | `X-Auth-Token: <token>` |
  | `api-key` | `token` | `Authorization: Api-Key <token>` |
  | `key` | `token` | `Authorization: Key <token>` |
  | `basic` | `username`, `password` | HTTP basic authentication |
  | `none` | none; do not name a credential | no authentication |

  Sources: declaration `credential_fields` (lines 23-48); `rest_api_client.py` 32-47;
  `integrations/credentials.mdx` line 94.
- A block with `auth_method: none` that names a credential is refused with `credential-not-used`; an
  `auth_method` that is not in the table is refused with `credential-method-unknown`. Sources:
  `validation.py` 67, 517-530; `infrahub_sync/configuration/credential_admission.py` 38, 123.
- A token, username or password written in `settings` is refused with `inline-credential-value`.
  Sources: declaration `credential_setting_paths`; `validation.py` 284-307.
- Who creates credentials (a Credential Manager or an administrator), and the commands: link to
  "Store source credentials". Sources: `credentials.mdx` lines 41-55; `infrahub_sync/cli_credentials.py` 73.

### 5. Example sync configuration

Why: the reader starts from an example (plan 1053).

- One configuration in the 3.0 format: `format_version: 1`, `source.name: genericrestapi`,
  `credential: <name>`, `settings` with `url`, `api_endpoint`, `auth_method`; a destination block for
  Infrahub; one `schema_mapping` entry. Source: the current page lines 35-62, which already use the
  3.0 format; to be checked by registering it before the page merges.
- Placeholder addresses only (`https://inventory.example.com`), no real token. Source: no-customer-pii rule.
- The plan asks for a link to the example in the repository (plan 1051). No 3.0 example for this
  adapter exists in either repository: the four `examples/<system>_to_infrahub/config.yml` files are
  V2 files with values in `settings` (for example `examples/device42_to_infrahub/config.yml` lines 6-12),
  and the adapter repository has only `examples/netbox_to_infrahub/`. Open question 4.

### 6. Settings `{#configuration-parameters}`

Why: the reader sets each value and needs the default.

- Table with default and whether required:
  - `url`: absolute `http` or `https` address, required; no user information, query or fragment
    (`endpoint-not-absolute`, `setting-contains-credential-material`). Sources: adapter.py 60, 76-78;
    `validation.py` 55-57, 310-347.
  - `api_endpoint`: relative path between `url` and each mapping path, default `/api/v0`
    (`endpoint-not-relative`). Sources: adapter.py 63, 89; `validation.py` 56, 341-347.
  - `auth_method`: default `token`. Source: adapter.py 64; declaration line 27.
  - `verify_ssl`: default `true`. Source: adapter.py 74. Link to the page on a private certificate
    authority (plan 2888 says it applies to this adapter; the page path is to be checked at drafting).
  - `timeout`: seconds, default `30`. Source: adapter.py 73.
  - `response_key_pattern`: no default. Source: adapter.py 136.
- Any other setting is refused with `undeclared-setting`. Sources: declaration `allowed_settings`;
  `validation.py` line 76.
- `response_key_pattern`, in a short paragraph: by default the records are read from the key named
  after the last part of the mapping path (`api/devices` reads `devices`), then from the key named
  after the whole mapping path. The pattern replaces the default key and can use `{resource}` (the
  mapping path) and `{default}` (its last part). The records can be a list, or an object whose values
  are records; other values are skipped. Source: adapter.py 136-153.
- Each `mapping` is a relative path with no query string or fragment; a full address is refused with
  `unsafe-rest-request-endpoint`. Sources: declaration `rules`; `declaration.py` 94-119.

### 7. Example mapping

Why: the reader writes the mapping from the API's own field names (plan 1058).

- One short JSON response from a placeholder API (`{"devices": [{"id": 12, "hostname": ..., "site": {"id": 3}}]}`)
  next to the `schema_mapping` that reads it, so the reader sees how the response key, a plain field,
  a dotted field and a reference relate. **Reasoned**: the generic adapter has no fixed system, so a
  placeholder API replaces "the source system's own field names" (plan 439). The plan says output
  examples only in troubleshooting (plan 1071); a sample response is the input the mapping reads, not
  output. Flagged for the reviewer.
- Facts the example shows, each from the code:
  - a field reads a response key, or a nested key in dot notation (`site.name`). Source: `utils.py` 65-80; adapter.py 176-179.
  - `static` sets a fixed value. Source: adapter.py 174-175.
  - a field with `reference` reads a nested object and resolves its `id` to the node of the referenced
    kind; a plain value instead of an object is copied as it is. Source: adapter.py 184-202; test
    `test_scalar_reference_to_a_plain_value_passes_straight_through`.
  - the node's identity in the source is the record's `id`, or the first non-empty key ending in `_id`.
    Source: `utils.py` 83-96; adapter.py 115-121, 163.
  - filters remove records after the response is read, so they do not reduce what the system returns.
    Source: current page line 181; adapter.py 107 (one request with no filter parameters).
- Links: the shared mapping rules ("Map fields, identifiers and relationships", plan 1069) and the
  examples for PeeringDB, LibreNMS, Observium and Device42 (`rest-api-examples.mdx`), once those pages
  exist.

### 8. Limits

Why: a reader whose API does not fit these limits needs a dedicated adapter, and should know before
writing a mapping. Every item is from the code; none is on the current page except the first.

- Reads one response per mapping entry and follows no link to a next page. Source: adapter.py 101-113.
- Sends no query parameter: the adapter reads a `params` setting (adapter.py 45, 107), but the
  declaration does not allow it, so registration refuses it with `undeclared-setting`, and a mapping
  path cannot hold a query string. A V2 configuration that used `params` (V2 page, `main`, line 63)
  is refused. Sources: declaration `allowed_settings`; `declaration.py` 94-119. The V2 advice to "add
  pagination parameters" (V2 page line 299) does not apply.
- The response must be a JSON object. A response that is a JSON array at the top level fails the read
  with "Error fetching data from REST API". Source: adapter.py 106-113, 146 (`.get` on the response).
  Checked on 2026-12-09 by calling `list_records` with a client that returns `[{"id": 1}]`: the call
  raised `ValueError: Error fetching data from REST API: 'list' object has no attribute 'get'`.
- The records must sit under a top-level key; `response_key_pattern` names one key, not a path.
  Source: adapter.py 139-146.
- Every record needs an `id` or a non-empty key ending in `_id`; a record without one stops the read
  with "No suitable identifier key found in object". Sources: `utils.py` 92-95; adapter.py 163.
- A list attribute cannot be filled from a plain field mapping; only a `reference` field can be a list.
  Source: adapter.py 180-182.
- Authentication is limited to the five header and basic methods: no `Bearer` token, no OAuth, no
  session. Source: `rest_api_client.py` 32-50.
- Sends only `GET` requests. Source: adapter.py 107; `rest_api_client.py` 105-106.
- A record that references a peer the source did not return: through an optional relationship the
  record keeps a placeholder and the sync reports `peer_not_found_in_source`; through a mandatory one
  the read stops. Source: tests `test_missing_optional_scalar_peer_is_a_placeholder_and_a_load_report_entry`,
  `test_missing_required_scalar_peer_raises_peer_not_found`. Where the reader views that report is to
  be checked at drafting.

### 9. Troubleshooting

Why: the reader returns here when a registration or a sync fails. Format: a table of symptom,
cause and fix, as on the model page (`configure-ldap.mdx` lines 180-190 in `opsmill/infrahub`).

- Registration findings: `missing-adapter`, `undeclared-setting`, `inline-credential-value`,
  `credential-not-used`, `credential-method-unknown`, `unsafe-rest-request-endpoint`,
  `endpoint-not-absolute`, `endpoint-not-relative`. Sources as in sections 3, 4 and 6.
- Run failures: `adapter-not-installed`; "API request failed" with the HTTP status (wrong credential,
  wrong `auth_method`, or wrong `url` and `api_endpoint`); "Response content is not valid JSON";
  a mapping that produces no nodes because the records are under another key (set
  `response_key_pattern`). Sources: adapter.py 106-113, 146-153; `rest_api_client.py` 87-103.
- "Check the API on its own": send the same request with `curl` to `<url>/<api_endpoint>/<mapping>`
  with the same header, to separate an API problem from a mapping problem. **Reasoned**, after the
  model page's "Check the directory independently" (`configure-ldap.mdx` lines 192-203). The header
  forms come from `rest_api_client.py` 32-45.
- Where the reader views the error of a run (the run's page, `runs show`): to be checked against
  `docs/docs/` pages at drafting.

### Related pages

"Choose an adapter", "Manage adapter versions", "Store source credentials", "Peering Manager adapter"
and "Webex adapter" (which use this adapter's code; open question 1), and, once they exist, "Example
mappings for the Generic REST API adapter" and "Sync from a system with a REST API and no adapter".

## What the research changed

- Comparable docs (dlt REST API source, the Meltano `tap-rest-api-msdk` README) each document
  pagination, query parameters, a JSON path to the records, and authentication types. The adapter
  supports none of the first three, so the outline gives "Limits" its own section, and states the
  three fit conditions in section 1.
- dlt's troubleshooting splits "wrong data or no data" (the data selector) from authentication
  failures. Section 9 follows that split, with `response_key_pattern` as the equivalent.
- The model page ends with a way to check the external system on its own (`ldapsearch`); section 9
  uses `curl` for the same purpose.
- The adapter repository moved twice in two days (see open question 1); the outline states only
  facts that hold at both commits.

## Findings on other pages (recorded, not changed in this work)

- `integrations/git-runtime.md` lines 118-126 and `integrations/authoring-adapters.mdx` lines 212-214
  describe the Peering Manager and Webex dependency on this adapter differently from both commits read.
- `integrations/peering-manager.mdx` line 66 says that adapter accepts the same settings as this one;
  its declaration is not checked here.
- `integrations/overview.mdx` lines 48-58 recommend this adapter for systems whose APIs may return
  records over several pages (plan 1018). With no query parameters, such systems are read only in part.
- `docs/docs/deploy/maintain/v2-to-v3.mdx`: what the conversion command does with a V2 `params`
  setting is not stated, and no handling was found in `infrahub_sync/configuration/conversion*.py`.

## Open questions for the user

1. **Which commit of the adapter repository does the page describe?** Answered 2026-12-09: `main` of
   `opsmill/infrahub-sync-adapters` at `ed49176` (version `1.0.1`), where Peering Manager and Webex
   depend on `adapters/genericrestapi` through a `directory` source. The repository README (lines
   18-23) says no Sync release accepts that source yet; that affects the Peering Manager and Webex
   pages, not this one.
2. **Which repository address does the reader install from?** Answered: `opsmill/infrahub-sync-adapters`,
   which becomes public, at least for the release.
3. **Which tag?** Answered in part: the tag is not published yet. The page uses
   `genericrestapi/v1.0.1` (the form of the repository README, "Releasing an adapter") under a
   `TODO(release)` comment.
4. **Who writes and tests a 3.0 example configuration for this adapter, and where does it live?**
   Answered: written in this branch, in `examples/` of infrahub-sync; see "Drafting changes".
5. **Can the page say that `params` is refused, or will the declaration allow it?** Open. The page
   states the current behavior (refused, `undeclared-setting`, checked with the validation code).
6. **In which release, if any, does this adapter become a destination?** Answered for this page: the
   page describes the source role of version 1.0.1 from its declaration. Only Peering Manager is
   planned as a destination.
7. **Is a top-level JSON array response meant to be supported?** Open, in the backlog with the
   first-page-only read. The page states both as the current behavior of version 1.0.1.

## Gate summaries

The user was not available. Each gate below records what its summary would have said.

### Step 0, triage

- Kind of work: new feature docs, because the page's only 3.0 sources are code and a plan entry, and
  the plan marks it \[rewrite\] on a new template.
- What is missing: no source states why a team chooses this adapter over a script, beyond plan 2612;
  the why-layer is reasoned and labelled. No 3.0 example exists (open question 4).
- Route: Step 1, Step 2, Step 2.5 (the plan entry is an approved structure), Step 2.7, Step 3.
- Pull requests: one, for this page only (plan open question 22: each page gets its own pull request).

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
`02-workflow/step-0.5-detect-repo.md`.

### Step 0.5 and Step 1, repository and pre-flight

- Docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, branch `docs/outline-genericrestapi`
  from `72e373027`, as the brief asks.
- Redirects: not checked, because the page path does not change.
- Baseline build: not run. This phase changes no `.mdx` file, and the brief stops before drafting.

### Step 2, audit of the current page

- 185 lines, 9 sections. Works: the request path, the response key logic, the auth header table,
  three troubleshooting cases. Does not work: the opening starts with "Use"; "Direct adapter use"
  (lines 105-116) describes removed behavior; "For adapter developers" (183-185) links a branch
  (`feature/v3-develop`) and a file under `dev/`; the page states no limit beyond pagination; it
  calls the adapter "a source only" (line 23), which the plan asks not to write; line 17 describes a
  dependency that neither adapter commit has as written; credential commands repeat the credentials page.
- Not tutorial-shaped.
- Inbound links: 14 pages mention `genericrestapi`; anchors used: `#requirements` (4 links),
  `#configuration-parameters` (1 link). Both anchors are kept.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.5, the plan entry against the skill rules

- Placement agrees with the navigation map (Sync repository owns adapter content).
- Template item 3 is out of date for Git-installed adapters: proposed change in section 3.
- The plan's 80-150 lines: the fuller scope sits at about 150.
- No missing child pages: the examples page and the REST guide are planned separately.

Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`.

### Step 2.7, comparable docs and the code

- Benchmarked: dlt REST API source (`dlthub.com/docs/dlt-ecosystem/verified-sources/rest_api/basic`),
  Meltano `tap-rest-api-msdk` README (`github.com/Widen/tap-rest-api-msdk`), and the model page
  `configure-ldap.mdx` in `opsmill/infrahub`.
- Sourceable proposals: the "Limits" section; the fit conditions in section 1; the troubleshooting
  table with each finding code; the `curl` check.
- Questions only the user can answer: open questions 1-7.
- Domain operations considered: install, register, plan, apply, change a credential. Change a
  credential and install a new adapter version do not change what this page claims beyond a link;
  removal of an adapter version is on "Manage adapter versions".

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3, outline

- Scope: the fuller rework, for the reason given under "Decision".
- Placement: Integrations, `integrations/genericrestapi.mdx`, unchanged sidebar entry.
- Pattern: single page.
- Why-layer: section 1, reasoned, for the product owner to confirm.
- Tutorial verdict: not applicable.
- Pull requests: one, for this page.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `01-principles/product-terminology.md`,
`03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`.
Not read: `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`,
`03-patterns/tutorial-extraction.md` and `01-principles/tutorial-shape-test.md`, because the
recommended pattern is a single page with no tutorial; `03-patterns/comparison-page.md`, because the
page is not a "which of these" page. The Draft, Build and Ship rows are not read, because the brief
stops after this step.

### Step 9, pre-PR audit

- Factual pass: every behavior claim on the page re-checked against `adapter.py` at `ed49176`,
  `rest_api_client.py`, `validation.py`, `declaration.py`, `credential_admission.py`,
  `references.py` and `infrahub_sync/__init__.py` 820-898. Registration claims checked by validating
  the example package and nine variants with the validation code (all finding codes as stated).
  Found and fixed: "the plan lists both as `peer_not_found_in_source`" became "records both with the
  cause", because an optional peer is kept, not listed as a problem (`running-a-sync.mdx` 356-358);
  the adapter source name became a placeholder, because a start records `opsmill` and the web
  interface records `opsmill-infrahub-sync-adapters`.
- Not verified, left as a `TODO`: whether `plan` and `runs show` print the adapter's message text.
- Placement pass: page path, sidebar entry and both inbound anchors unchanged; Integrations per the
  navigation map.
- Customer-data pass: no customer or person named. PeeringDB is a public database. Example values
  use `example.com`, `atl1-edge1` and an invented serial number. The ASN bound (1000) is a filter
  value, not an addressing value.
- Voice pass: both walks in `dev/specs/docs/integrations-genericrestapi.checks.md` (75 sentences and
  table rows, 7 rewritten; 41 verbs, 5 replaced); naturalness read once through.
- Terminology pass: "node", "sync configuration", "stored credential", "Adapter Manager",
  "Credential Manager", "plan" as the product uses them; identifiers checked against the code.
- Corrections ledger: no user corrections.
- Overview content: the opening says what the adapter reads and the situation (reasoned, `TODO`);
  the fit conditions let a reader rule the adapter out; related pages are annotated.
- Thin input: the why-layer rests on the plan only; carried to the PR body as an open question.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
`01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
`01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-5-sidebar.md`,
`02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`,
`02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
`02-workflow/step-9-pre-pr-audit.md`, `_checklist.md`.

### Step 10, PR description

Written to `dev/specs/docs/integrations-genericrestapi.pr.md`. The repository has no PR template,
so the headings of the skill's example are used. No pull request is opened.

Rules read since the last gate: `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.

## Decisions after the outline (2026-12-09)

From the user, through the coordinator: the page describes `main` of `opsmill/infrahub-sync-adapters`
at `ed49176` (1.0.1), which becomes public; the tag is written in the documented form under a
`TODO(release)` comment; the page describes the source role of this version; new examples go in
`examples/` of infrahub-sync; environment variables read outside a registered sync are not mentioned;
a fact that is not known stays out of the prose, with a `TODO` comment. For this page: create and
validate a 3.0 example package, keep the "Limits" section, and state the first-page-only read as
the current behavior.

## Drafting changes (spec drift, recorded per `spec-drift.md`)

- **Example package added.** `examples/genericrestapi_to_infrahub/` (package, the same configuration
  in `config.yml`, and a one-node schema), reading PeeringDB `net`. It is a new directory, not a file
  beside the V2 `examples/peeringdb_to_infrahub/config.yml`, because the repository requires each
  `package.yml` to hold the same configuration as the `config.yml` next to it
  (`tests/cli/test_parity_and_closure.py` lines 483-491). The parity baseline
  `tests/data/declaration_parity/findings.json` gets one entry for it.
- **Section 5 uses the PeeringDB example** instead of the placeholder configuration of the current page.
- **Section 7 keeps a placeholder API** with a sample response, as outlined.
- **Install command:** `<source>` instead of a fixed adapter source name (see the Step 9 summary).
- **Length:** 290 lines, above the outline's estimate of about 150 and the plan's 80-150. About 90
  lines are code blocks. Raised as an open question in the PR body.
- **Not changed:** the four PeeringDB, LibreNMS, Observium and Device42 pages, which still link to
  this page's `#requirements` anchor.

## Corrections ledger

No user corrections in this session.

## Second pass (2026-12-10), gate summaries

The user was not available. Branch `docs/page-integrations-genericrestapi` from `origin/docs/v3-sidebar-sections`.

### Step 0, triage

- Kind of work: new feature docs for an existing page (unchanged from the first pass); sources are the code and the plan entry.
- Missing: the why-layer is reasoned from plan 2612; carried as an existing TODO.
- Route: Step 1, 2, 2.5, 2.7, 3. One pull request, for this page.

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2 and Step 2.7, audit and code check

- Adapter code now at `origin/main` of `opsmill/infrahub-sync-adapters`: version `1.1.0` (was `1.0.1`), `adapter.py` changed for list-of-id references, `djangorestapi` base added, Peering Manager now depends on that base.
- Checked against the code at branch head: all 14 registration findings (ran the validation code on the example and 14 variants with the 1.1.0 declaration); request headers for all six `auth_method` values, the response-key logic, a first-page-only read, a top-level array, a non-JSON body, 401, 403, 404 and 500 (against a local HTTP server with the 1.1.0 adapter); the failure type each produces (`failure_class`).
- Found wrong or incomplete: version `1.0.1`; the `inline-credential-value` bullet (a block that names a credential fails to parse instead); troubleshooting named adapter messages that `plan` and `runs show` do not print (the failure record holds fixed text only: `failure_cause.py` 221-240, `RecordLoadError`); `404` and `500` give `system_unreachable`; the list-of-ids reference case; unsourced PeeringDB counts; the Peering Manager dependency (now through `djangorestapi`).
- Resolved TODO: where a reader views the adapter's message (worker log and Prefect flow run; `recover.mdx` 41-65, 173-193).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Step 3, outline

- Scope: keep the first-pass structure (nine template parts); apply the fixes above. Placement unchanged.
- Why-layer: unchanged, reasoned, TODO kept.
- Pull requests: one.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`. Not read: `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md` (read in the first pass; the pattern did not change), `03-patterns/comparison-page.md` (not a "which of these" page), hub-and-spokes and tutorial files (not in scope).

### Step 9, pre-PR audit

- Factual: every behavior claim re-checked as listed above; headers and failure types ran against real code, not memory.
- Placement, customer data (none; PeeringDB is public, `example.com` hosts), terminology, corrections ledger (none): done.
- Voice: both walks in `integrations-genericrestapi.checks.md`, second pass (22 sentences, 3 rewritten; 16 verbs, 0 replaced); naturalness read once.
- Thin input: why-layer rests on the plan only.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (sidebar and URL unchanged).
