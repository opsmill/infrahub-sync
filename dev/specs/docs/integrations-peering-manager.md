# Outline: the Peering Manager adapter page

Status: outline for review (Step 3 of the OpsMill docs writing skill). No page prose is drafted.

- Page: `docs/docs/integrations/peering-manager.mdx` (exists; moved there by PR #476, commit `72e373027`).
- Page type: reference, with short how-to sections, on the template of the plan recommendation
  "Use one template for every adapter page".
- Kind of work: new feature docs. The 3.0 page is rewritten from the code and a plan entry; the
  current page and the V2 page are source material only.
- Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
  entry "One page for each adapter" and recommendation "Use one template for every adapter page".
  Line numbers below written as "plan L…" refer to the text export of that page used for this
  outline; they locate the passage, the Notion page is the source.

## TL;DR

A team that keeps its peering data in Peering Manager needs to know which records the adapter reads,
what token it needs and how to map Peering Manager fields to Infrahub nodes. The current page starts
with the configuration, documents environment variables that 3.0 does not use, and says nothing about
the largest limit found in the code: a registered sync reads only the first page of each Peering
Manager list endpoint, which is 50 records unless the Peering Manager administrator changed the
default. Not decided yet: whether that limit is intended for 3.0, whether writing to Peering Manager
(spec 036, draft) ships in 3.0, and which adapter repository and version the page links to.

## Decisions to approve

### 0. Scope

- Option A, the change the plan asks for: reorder the current page on the template, remove the
  environment variables and the vendor description, move the schema section out. About 100 lines.
  It leaves the page without limits or troubleshooting, and keeps the wrong statement that the
  adapter accepts the same settings as the Generic REST API adapter (the defaults differ).
- Option B, the full rewrite on the template (recommended): option A, plus a settings table with
  the Peering Manager defaults, the token the reader asks for, a limits section with the first-page
  limit, and a troubleshooting section built from the validation codes and the Peering Manager API
  responses. About 120 to 150 lines, inside the plan's 80 to 150 lines (plan L1071).
- Reason for B: without the limits section, a reader with more than 50 autonomous systems or
  connections gets a partial sync and no page tells them why. The limit follows from four facts in
  the code and one in the Peering Manager documentation (see "Limits" below).

### 1. Placement

Integrations section, one page per adapter, at `integrations/peering-manager.mdx` (plan L1025, and
the section table "Order the main sections by what a reader does", plan L313–319). Sidebar entry
already exists: `docs/sidebars.ts` line 50. The navigation map of the skill is written for
Infrahub main; for this satellite repository the plan sets placement (navigation map, "Cross-repo
placement": adapters belong in the Infrahub Sync repository). No content goes to Infrahub main.

### 2. Pattern

Single page, no hub and no child pages. The page covers one adapter and one workflow (configure the
source block and map its data), under 300 lines (decision rules, "Single concept + one workflow").
It is not tutorial-shaped. The folder-and-`overview.mdx` convention of the single-page-merge
pattern does not apply: the plan fixes one file per adapter under `integrations/`.

### 3. The why-layer (what the opening claims)

- Sourced: the adapter reads records from the Peering Manager REST API, one list endpoint per
  mapping entry, and Infrahub Sync creates and updates the matching nodes in Infrahub
  (`genericrestapi.py:101-113`; `adapter.py:14-43`). The repository example reads autonomous
  systems, BGP communities, routing policies, BGP groups, Internet Exchange points and connections
  (`examples/peering-manager_to_infrahub/config.yml` lines 36–175).
- \[CLAUDE RECOMMENDED – based on the V2 page line 13, the current page line 17 and the example
  mapping\] The situation: a team records its autonomous systems, Internet Exchange connections, BGP
  groups, routing policies and communities in Peering Manager, and wants them as nodes in Infrahub
  next to the devices and IP addresses it already models. No source describes this situation; the
  product owner confirms or corrects it.

### 4. Tutorial verdict

Not applicable: no tutorial is in scope.

### 5. Pull request scope

One pull request for this page only, as decided in plan open question 22 (plan L4160: "each page
gets its own pull request"). Left for later, and named in the pull request:

- the correction to `docs/docs/integrations/git-runtime.md` lines 118–125 (see "Corrections");
- the Integrations overview table row (`overview.mdx` line 23), which belongs to the "Choose an
  adapter" page;
- a destination section, if spec 036 is merged before 3.0.

## Page outline, section by section

The order follows the template (plan L431–441). Each line is something the page states, with its
source.

### Opening (no heading): what the adapter reads

Why: the reader checks that the adapter reads the records they need before configuring anything
(plan L1031–1034).

- The Peering Manager adapter reads the list endpoints of the Peering Manager REST API that a sync
  configuration maps, for example `peering/autonomous-systems`, `peering/communities` and
  `net/connections`, and a sync creates and updates the matching nodes in Infrahub. Sources:
  `genericrestapi.py:101-113`; example `config.yml` lines 36–175.
- For each mapping entry it sends one `GET` request to `<url>/<api_endpoint>/<mapping>` and reads
  the records from the `results` key of the response. Sources: `genericrestapi.py:89`, `107`,
  `136-146`; `adapter.py:24-25`, `35`; Peering Manager REST API docs, "Retrieving Multiple Objects".
- A related object, such as the Internet Exchange point of a connection, is a nested object with an
  `id` in the Peering Manager response; the adapter resolves it to the node of the mapped kind that
  has that source ID. Sources: `genericrestapi.py:184-202`; Peering Manager REST API docs,
  "Serialization".
- The reader-situation sentence of decision 3, labelled until confirmed.
- Replaces: the vendor description "What is Peering Manager?" (current page lines 13–17), as the
  plan requires (plan L1075).

### Direction

Why: a reader who plans to write to Peering Manager needs to know whether this version allows it
(plan L1036–1039).

- Version 1.0.0 of the adapter declares only the source role. Registration refuses a sync
  configuration whose destination is `peeringmanager`, with the finding `adapter-role-mismatch`.
  Sources: `infrahub-sync-adapter.json:4-8`; `validation.py:464-473`.
- Written as a fact about this adapter version, not as a permanent property, because the plan asks
  not to call adapters "source only" (plan L1077), and writing to Peering Manager is a 3.0 item of
  its own (plan L4065, "Planned for V3"; spec 031, `dev/specs/031-registered-adapters/spec.md` lines 159 and 2212; draft spec 036
  on branch `036-write-non-infrahub-destinations`, `spec.md` lines 14–22).
- The page does not mention the planned destination until it is built (plan L414–416).
- The repository example `examples/infrahub_to_peering-manager/` writes to Peering Manager with V2;
  `configs convert` refuses it (`docs/docs/deploy/maintain/v2-to-v3.mdx` lines 342–360). The page
  says that a registered sync cannot use it, and links to "Move from V2 to V3" for the refusal.

### Before you start

Why: the reader gathers these before the first sync. Answers template item 3: the adapter needs no
library beyond Infrahub Sync (`pyproject.toml` lines 8–10), and an administrator installs it, because
the Sync image includes only the Infrahub adapter and this release installs no adapter at start
(`overview.mdx` line 5; `managing-adapters.mdx` lines 77–98). The adapter source that a start would
use is `https://github.com/opsmill/infrahub-sync-adapters` (`managing-adapters.mdx` line 86).

- An administrator, or an account allowed to manage adapters, installs a version of the
  `peeringmanager` adapter from Git. Without an active version, registration refuses the sync
  configuration with `missing-adapter`, and a sync of an existing configuration fails with
  `adapter-not-installed`. Sources: `validation.py:72`, `595`; `adapter_files/loading.py:134`, `757`;
  `managing-adapters.mdx`, "Install an adapter version" and "When a run cannot load its adapter"
  (lines 152 and 430–450). Link, no install steps on this page.
- A Peering Manager API token. The adapter sends only `GET` requests, so a token with "write
  enabled" cleared is enough. Sources: `rest_api_client.py:105-106` (the only request method the
  adapter calls); Peering Manager REST API docs, "Restricting Write Operations" and "Tokens".
- The address of Peering Manager, reachable from the sync workers over HTTP or HTTPS. A certificate
  signed by a private certificate authority is trusted when the deployment sets
  `INFRAHUB_SYNC_CA_CERTIFICATES`. Sources: `validation.py:55-58`, `489-494`;
  `docs/docs/deploy/install/private-ca.mdx` lines 33–37.
- An Infrahub schema with the kinds the mapping writes to. The example mapping expects the base
  demo schema and the Peering Manager extension of the `opsmill/infrahub` repository
  (`models/base/`, `models/examples/extension_peering_manager.yml`, present in a local clone at
  `52a00dea28`). One sentence and a link; the download and load steps move to "Prepare the Infrahub
  schema" (plan L1068, L1360). ⚠ That page does not exist at `72e373027` (open question 4).

### Stored credential

Why: the credential exists before the sync configuration can be registered (plan L1046–1049).

- One table: `auth_method` value, the request header it sends, and the fields of the stored
  credential. `token` (default): `Authorization: Token <token>`, field `token`. `x-auth-token`,
  `api-key`, `key`: field `token`. `basic`: fields `username` and `password`. `none`: no credential.
  Sources: `infrahub-sync-adapter.json:25-49`; `rest_api_client.py:32-50`;
  `docs/docs/integrations/credentials.mdx` line 94.
- Peering Manager documents token authentication with the `Token` header, so the default method is
  the one that matches it. Source: Peering Manager REST API docs, "Authenticating to the API".
  ⚠ Whether Peering Manager accepts the other methods is not known (open question 6).
- `none` applies only when Peering Manager allows reads without a token (its `LOGIN_REQUIRED`
  setting). A block with `auth_method: none` that names a credential is reported as
  `credential-not-used`. Sources: Peering Manager REST API docs, "Authenticating to the API";
  `validation.py:67`; `credentials.mdx` lines 97–98.
- Create it with `infrahub-sync credentials create <name>`, which prompts for the value. Link to
  "Store source credentials" for the web interface tab, who can create credentials and changing a
  value. Source: `credentials.mdx`, "Create a credential".

### Example sync configuration

Why: the reader starts from the example (plan L1051–1054).

- One 3.0 sync configuration (`format_version: 1`, `configuration:` with `source`, `destination`
  and one `schema_mapping` entry), naming `peering-manager-token` and `infrahub-token`. Adapted from
  the current page lines 68–84, which already uses the 3.0 format.
- The repository example `examples/peering-manager_to_infrahub/config.yml` is a V2 file:
  registration refuses it as it is, and `infrahub-sync configs convert` turns it into a sync
  configuration. Sources: plan L1074; `v2-to-v3.mdx` lines 68 and 284–290. ⚠ Whether a 3.0 example
  replaces it before the release is not known (open question 5).

### Settings

Why: the defaults differ from the Generic REST API adapter, which the current page points to
(current page line 66).

| Setting | Default | Source |
| --- | --- | --- |
| `url` | none, required | `genericrestapi.py:76-78` |
| `api_endpoint` | `/api` | `adapter.py:24-25` (Generic REST: `/api/v0`) |
| `auth_method` | `token` | `adapter.py:22-23` |
| `response_key_pattern` | `results` | `adapter.py:35` |
| `timeout` | `30` seconds | `genericrestapi.py:73` |
| `verify_ssl` | `true` | `genericrestapi.py:74` |

- `token`, `username` and `password` are allowed names but hold no value in a sync configuration:
  validation reports `inline-credential-value` for a value there. The values come from the stored
  credential. Sources: `infrahub-sync-adapter.json:20-24`; `validation.py:71`, `284-304`.
- Registration refuses any other setting with `undeclared-setting`, including `params`, which the
  V2 page recommended for `limit` (V2 page lines 111–115). Sources: `infrahub-sync-adapter.json:9-19`;
  `validation.py:76`, `255-279`, `476-488`.
- Each `mapping` value is a path relative to `api_endpoint`, with no query string; registration
  refuses another value with `unsafe-rest-request-endpoint`. Sources:
  `infrahub-sync-adapter.json:52-54`; `adapter_files/declaration.py:85-119`.

### Example mapping

Why: the reader writes the mapping from Peering Manager's own field names (plan L1056–1059).

- One mapping that shows the three kinds of field: a plain field (`slug`, `name`, `type`), a nested
  value (`status.value`), and a reference to another mapped kind through a nested object
  (`communities` to `InfraBGPCommunity`). Based on the `InfraBGPRoutingPolicy` and
  `InfraBGPPeerGroup` entries of the example, `config.yml` lines 84–122.
- The list endpoints of an instance are listed at `/api/` on that instance; keep the link to the
  Peering Manager API description of the public demo (current page lines 125–127).
- A list attribute with a plain mapping is refused at read time ("not supported yet"). Source:
  `genericrestapi.py:180-182`. ⚠ Check whether the example uses one before drafting.
- Rules that apply to every mapping (identifiers, filters, transforms, order) link to "Map fields,
  identifiers and relationships" (plan L1069).

### Limits

Why: the reader checks the limits when a sync does not produce what they expect (plan L1056–1059).
Not in the plan entry; added from the code.

- A sync reads only the first page of each list endpoint. Peering Manager returns 50 records per
  page unless its administrator changed `PAGINATE_COUNT`; the adapter does not follow `next`, and a
  sync configuration cannot pass `limit`, because `params` is refused and a mapping cannot hold a
  query string. Sources: `genericrestapi.py:101-113` (one request, no loop); `adapter.py:35`;
  `infrahub-sync-adapter.json:9-19`; `declaration.py:85-119`; the
  [Peering Manager REST API docs](https://docs.peering-manager.net/integrations/rest-api/), passage on
  `PAGINATE_COUNT` and `MAX_PAGE_SIZE`. Version 1.1.0 at `origin/main` (`ed49176`) of `opsmill/infrahub-sync-adapters` has the same
  declaration and the same single request (`adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py`
  lines 101–113 at `ed49176`). ⚠ Whether this is intended for 3.0 is open question 1; the section is written
  after the answer.
- Effect on a plan: a node in Infrahub whose source record is on a later page is not in the source
  read. ⚠ How the plan reports such a node is not verified; the plan says a 3.0 sync never applies
  deletions (plan L1111). Open question 12.
- Consequence: a record on a later page is not read. A record that references it through a required
  relationship is left out and recorded in the load report; through an optional relationship it is
  kept with a placeholder value and a load report entry. Source: `infrahub_sync/adapters/references.py`
  lines 1–19. ⚠ Where the reader views the load report is open question 8.
- \[CLAUDE RECOMMENDED – based on the Peering Manager docs\] A Peering Manager administrator can
  raise `PAGINATE_COUNT` (up to `MAX_PAGE_SIZE`, 1000 by default) so that the first page holds every
  record. This also changes page size in the Peering Manager web interface; whether to document it
  is open question 11.
- Every sync reads every mapped endpoint in full; the adapter has no incremental read. Source:
  `infrahub-sync-adapter.json:51`.
- A response with no `results` key, and no key named after the mapping path, gives zero records with
  no error. Source: `genericrestapi.py:136-153`.

### Troubleshooting

Why: four of the current adapter pages have troubleshooting, and this page has none (plan L427).
Comparable connector pages (Airbyte, dlt) put limits and troubleshooting at the end, with a case for
"fewer records than expected".

- Authentication fails: the run fails with "Error fetching data from REST API: API request failed:
  …". Peering Manager answers 403 "Authentication credentials were not provided." when the token is
  missing. Check the stored credential's fields with `infrahub-sync credentials show <name>` and
  that `auth_method` is `token`. Sources: `genericrestapi.py:111-113`; `rest_api_client.py:101-103`;
  Peering Manager REST API docs, "Authenticating to the API"; `genericrestapi.mdx` lines 166–170.
  ⚠ How this message is shown on a run is not verified (`runs show`, run page).
- Fewer records than in Peering Manager: the first-page limit.
- Zero records for a mapping: the mapping path, or a response that does not hold `results`.
- Registration findings, each with its cause: `adapter-role-mismatch`, `undeclared-setting`,
  `inline-credential-value`, `unsafe-rest-request-endpoint`, `credential-not-used`,
  `missing-adapter`. Sources: as cited above.
- Certificate errors: link to "Trust a private certificate authority".
- Output examples only here (plan L1071).

### Deliberately elsewhere

- Environment variables for running the adapter outside the service (current page lines 11 and 97;
  `adapter.py:26-33`): removed, because 3.0 does not support it (plan open question 11, plan L4143).
- Downloading and loading the example schema (current page lines 33–58): "Prepare the Infrahub
  schema".
- Installing an adapter version: "Manage adapter versions".
- Creating, changing and deleting a credential: "Store source credentials".
- Rules for every mapping: "Map fields, identifiers and relationships".
- The shared REST code paragraph (current page line 21): removed from this page; it describes how the
  adapter is packaged, not what the reader configures.

### Adjacent choices, linked from the page

- Generic REST API adapter, for a REST system with no adapter (plan L1065).
- "Example mappings for the Generic REST API adapter", for PeeringDB, which a reader looking for
  peering data may need instead (plan L1065, L1171).

## Corrections the page carries

- Current page line 66: "it accepts the same settings as the Generic REST API adapter". The names
  are the same; the defaults of `api_endpoint` and `response_key_pattern` differ (`adapter.py:22-35`).
- Current page line 21: links a branch of `opsmill/infrahub-sync-adapters` as the install source. A
  branch is never an install source (`managing-adapters.mdx` line 170). Corrected while drafting:
  the page names the repository and a tag. At `origin/main` (`ed49176`) of
  `opsmill/infrahub-sync-adapters`, the adapter is version 1.1.0 and depends on the
  `genericrestapi` project of the same repository by path (`adapters/peeringmanager/pyproject.toml`
  lines 1–12 and 25–26 at `ed49176`). The paragraph is dropped from the page.
- Current page lines 9 and 66: "configuration package" becomes "sync configuration" (plan
  vocabulary decision, plan L366).
- V2 page lines 111–115: `params` with `limit`. Refused in 3.0.
- Current page line 31: "the capability error" becomes the finding's name, `adapter-role-mismatch`.

## Differences from the plan entry, and why

1. Template item 3 (container image library) becomes "Before you start" with the adapter install,
   the token and the certificate. The adapter needs no library beyond Infrahub Sync
   (`pyproject.toml` lines 8–10), but it is not in the Sync image: Infrahub Sync includes only the
   Infrahub adapter (`overview.mdx` line 5; `adapter_files/declaration.py` lines 40–47), and the list
   of adapters that a start installs is empty in this release (`managing-adapters.mdx` lines 77–98).
2. Direction states the source role of version 1.0.0, although plan L1077 asks not to write "source
   only": the declaration allows nothing else, and the page says so as a fact about the version.
3. A Limits section with the first-page limit, which the plan entry does not mention.
4. Who creates credentials: the plan says only an administrator (plan L1218); the CLI at `72e373027`
   also names a Credential Manager and an Adapter Manager role (`infrahub_sync/cli.py` lines
   487–489). The page links to "Store source credentials" instead of naming roles (open question 9).
5. "Prepare the Infrahub schema" is a planned page that does not exist at `72e373027`.

## Open questions for the user

1. Is the first-page limit intended for 3.0? Will the adapter follow `next`, or allow `params`?
   Raised by `genericrestapi.py:101-113`, `infrahub-sync-adapter.json:9-19`,
   `declaration.py:85-119`, and the Peering Manager pagination docs. Blocks the Limits section.
2. Does writing to Peering Manager (draft spec 036, branch `036-write-non-infrahub-destinations`,
   `spec.md` lines 14–22) ship in 3.0? If yes, the page needs what the adapter writes, the access the
   token needs ("write enabled") and how a plan works without branches. Raised by spec 031 lines 159
   and 2212 and plan open question 25 (plan L4166). Blocks the Direction section.
3. Answered on 2026-12-09: the page describes `origin/main` of `opsmill/infrahub-sync-adapters`
   (`ed49176`); a branch is never named as an install source; the tag is not published yet
   (TODO comment on the page).
4. Where does the schema sentence link while "Prepare the Infrahub schema" does not exist (plan
   L1360)? Today: `overview.mdx#load-an-example-schema-into-infrahub` (current page line 58).
5. Is `examples/peering-manager_to_infrahub/config.yml` converted to a 3.0 example before the
   release (plan L1074)? The file holds a placeholder token in its settings (line 9).
6. Does Peering Manager accept the `x-auth-token`, `api-key`, `key` and `basic` methods? Its API docs
   describe only `Token`. If not, the page documents `token` and `none` only
   (`rest_api_client.py:32-50`).
7. Keep the screenshot `docs/docs/media/peering-manager-api.png` (current page line 129)? It shows
   the Peering Manager API, not Infrahub Sync, and its version is not known.
8. Where does the reader view the load report entries for unresolved references
   (`references.py` lines 1–19)?
9. Are the role names Credential Manager and Adapter Manager final (`cli.py` lines 487–489)? The page
   avoids them unless they are.
10. Has anyone run a 3.0 sync against a Peering Manager instance? No test in the adapter repository
    calls a Peering Manager API (`tests/test_peeringmanager_client_settings.py` mocks the client).
11. Should the page tell readers to raise `PAGINATE_COUNT` as a workaround (recommendation in
    Limits)?
12. How does a plan report an Infrahub node whose Peering Manager record was not read because it is on
    a later page? Raised by the first-page limit and plan L1111.

## Source mapping for drafting

| Section | Re-open before drafting |
| --- | --- |
| Opening | `infrahub_sync_peeringmanager/genericrestapi.py` lines 101–153, 184–202; `adapter.py`; example `config.yml`; Peering Manager REST API docs, "Serialization" |
| Direction | `infrahub-sync-adapter.json` lines 1–8; `infrahub_sync/configuration/validation.py` lines 452–498; `v2-to-v3.mdx` lines 336–362 |
| Before you start | `managing-adapters.mdx` lines 152–240, 430–490; `private-ca.mdx` lines 25–40; Peering Manager REST API docs, "Tokens" |
| Stored credential | `infrahub-sync-adapter.json` lines 20–50; `infrahub_sync/adapters/rest_api_client.py`; `credentials.mdx` lines 85–100 |
| Example configuration | current page lines 60–91; `v2-to-v3.mdx` lines 60–140, 280–320 |
| Settings | `adapter.py`; `genericrestapi.py` lines 49–99; `validation.py` lines 255–304; `declaration.py` lines 85–119 |
| Example mapping | example `config.yml` lines 84–157; current page lines 99–129 |
| Limits | `genericrestapi.py` lines 101–153; `references.py` lines 1–19; [Peering Manager REST API docs](https://docs.peering-manager.net/integrations/rest-api/), "Pagination" |
| Troubleshooting | `genericrestapi.mdx` lines 164–181; `rest_api_client.py` lines 87–103 |

Adapter code: `opsmill/infrahub-sync-adapters` at `origin/main`, commit `ed49176`,
`adapters/peeringmanager/` (version 1.1.0) and `adapters/genericrestapi/` (version 1.0.1). Infrahub Sync code: commit `72e373027`. V2 page:
`origin/main:docs/docs/adapters/peering-manager.mdx`.

Comparable documentation read: [Airbyte GitHub source](https://docs.airbyte.com/integrations/sources/github)
(prerequisites with token scopes, connector limitations including page size, troubleshooting, config
fields reference); [dlt REST API source](https://dlthub.com/docs/dlt-ecosystem/verified-sources/rest_api/basic)
(troubleshooting case "insufficient data or incorrect pagination"); the plan's own reading of Meltano
and dlt connector templates (plan L421–441); the model page `configure-ldap.mdx` of the Infrahub
documentation (prerequisites with a read-only account, configuration, mapping, validation,
troubleshooting, 210 lines).

## Corrections ledger

No corrections from the user in this session. Rules inherited from the plan's vocabulary decisions
(plan L360–366):

- "Sync configuration", not "configuration package" or "sync project".
- "Sync" in headings; "run" only where the page names the Runs page, `runs` commands or `/runs`.

## Gate summaries

The user was not available; each gate is recorded here and the work continued.

### Step 0: triage

- Kind of work: new feature docs. The page exists, but its only 3.0 sources are the code and a plan
  entry, and the plan marks it \[rewrite\].
- Missing: no source describes the situation of a team that syncs from Peering Manager; the opening
  sentence is labelled as a recommendation. No source says whether the first-page limit is intended,
  or whether the destination role ships in 3.0.
- Route: Step 1, Step 2, Step 2.5 (the plan entry is an agreed structure), Step 2.7, Step 3.
- One pull request for this page (plan open question 22).
- Rules read since the skill started: `01-principles/gate-discipline.md`,
  `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 0.5 and Step 1: repository and branch

Docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects through
`@docusaurus/plugin-client-redirects` (`docs/package.json`), build `docusaurus build`. Branch
`docs/outline-peering-manager` from `72e373027`, as the brief set. Baseline build not run: this
phase changes no page, and the brief forbids `.mdx` changes. No ★ gate at these steps.

### Step 2: audit of the current page

- The current page (129 lines) opens with configuration, documents direct-use environment
  variables (lines 11, 97), keeps the vendor description (lines 13–17), repeats the missing-adapter
  behaviour twice (lines 23, 25), points to Generic REST API settings whose defaults differ
  (line 66), and has no limits and no troubleshooting.
- Not tutorial-shaped.
- Inbound links: only `genericrestapi.mdx` line 185 names the adapter; `overview.mdx` line 23 lists it
  in a table without a link.
- Calibration: the sibling page `genericrestapi.mdx` (settings table, headers table, common issues)
  and the model page `configure-ldap.mdx`.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
  `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
  `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`,
  `02-workflow/step-2.5-spec-review.md`.

### Step 2.5: review of the plan entry

- Placement and page type agree with the plan structure.
- Findings: template item 3 does not apply in the Git-installed adapter model; plan L1077 conflicts
  with the declaration on direction; the entry has no Limits finding for this adapter; the plan names
  only administrators for credentials while the CLI has two more roles; the schema page it links to
  does not exist yet. Each is listed under "Differences from the plan entry".
- Rules read since the last gate: none.

### Step 2.7: comparable docs and code accuracy

- Benchmarked: Airbyte GitHub source, dlt REST API source, the Peering Manager REST API docs (for
  what the adapter receives), the model page `configure-ldap.mdx`.
- Sourceable additions proposed: settings table with Peering Manager defaults; read-only token;
  first-page limit and its effect on references; troubleshooting by finding code; private
  certificate authority.
- Domain lifecycle (not in the skill's table; built from the code): install an adapter version,
  create a credential, register, validate, plan, apply. The page covers what the adapter changes in
  each; plan and apply behaviour links to "Plan and apply". Writing to Peering Manager is not
  built at `72e373027`.
- Questions only the owner can answer: open questions 1, 2, 3, 6, 10, 11.
- Rules read since the last gate: none.

### Step 3: outline

- Scope option B recommended; placement `integrations/peering-manager.mdx`; single page; why-layer
  sourced for what the adapter reads, labelled for the situation; one pull request.
- Checks file: not produced. The subject and verb walks of `checking-prose.md` apply to drafted
  prose at Step 4.
- Rules read since the last gate: `02-workflow/step-3-outline.md`,
  `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`,
  `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
  `03-patterns/single-page-merge.md`. Not read: `03-patterns/hub-and-spokes.md`,
  `03-patterns/hub-and-spoke-scope.md`, `03-patterns/tutorial-extraction.md` and
  `01-principles/tutorial-shape-test.md`, because the recommended pattern is a single page and no
  tutorial is in scope; `03-patterns/comparison-page.md`, because the page is not a "which of these"
  page.

## Drafting round (2026-12-09)

Decisions of the user applied: the install source is `origin/main` of `opsmill/infrahub-sync-adapters`
(`ed49176`), with a tag; the destination role waits for spec 036 behind a TODO comment; the
first-page read is stated as current behavior; facts the user said are not known are TODO comments.

Changed from the outline while drafting:

- The adapter version is 1.1.0, not 1.0.1: `adapters/peeringmanager/infrahub-sync-adapter.json` line 4
  at `ed49176` declares 1.1.0 (the Generic REST API adapter is 1.0.1).
- No 3.0 `package.yml` was added to `examples/`: a new example package changes the baseline that
  `tests/configuration/test_declaration_parity.py` (`_example_packages`) compares against. The page
  shows the sync configuration inline.
- The screenshot `docs/docs/media/peering-manager-api.png` and the `ReferenceLink` cards were
  dropped (open question 7): the screenshot shows the Peering Manager API, and the text links the
  same API description. The image file is kept.
- Mapping rules link to `reference/schema-mapping.mdx` and to `mapping/write-a-configuration.mdx#write-order`,
  because "Map fields, identifiers and relationships" does not exist yet.
- The schema sentence links to `overview.mdx#load-an-example-schema-into-infrahub` (open question 4).
- Troubleshooting heading changed to "A sync reads fewer records than expected" after a Vale
  sentence-case warning.

### Step 4: draft and self-review

Page rewritten: 184 lines. Checks file: `dev/specs/docs/integrations-peering-manager.checks.md`,
subject walk 74 entries (4 rewritten), verb walk 36 entries (1 replaced). Naturalness read done.
Absence questions: the situation is named (labelled TODO), every `##` opener says what the section
is for, and the reader can decide whether the first-page limit affects their data.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
`01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
`01-principles/failure-modes.md`, `01-principles/checking-prose.md`.

### Steps 5 to 8: sidebar, build, redirects, cross-references

- Step 5 and Step 7 skipped: the page path did not change, so neither the sidebar nor a redirect
  changes.
- Step 6: `pnpm run build` in `docs/`: `[SUCCESS] Generated static files in "build"`, no broken link
  or anchor. `docs/build` deleted.
- Step 8: no page links to an anchor of this page (search for `peering-manager.mdx#` and
  `peering-manager)` in `docs/docs` and `docs/src`).

Rules read since the last gate: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`.
Not read: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md`, because no URL changed.

### Step 9: pre-PR audit

- Factual pass: each behavior claim re-checked against `ed49176` of `opsmill/infrahub-sync-adapters`
  and `72e373027` of this repository. Finding: the opening's reference sentence first said "the node
  that was read from the same source record"; `references.py` looks up by kind and source ID. Fixed.
  Finding: the install command cannot succeed at `72e373027` if the Sync refuses the lock's
  `directory` source (`adapter_files/lock.py` lines 61–70); carried to the PR as an open question.
- Placement pass: the file is where the outline put it; no sidebar change.
- Customer-data pass: no customer names, people, real hostnames or addressing. Example addresses use
  `example.com`.
- Voice pass: three subjects that could not perform their verb rewritten (checks file, entries 11,
  24, 36).
- Terminology pass: "sync configuration", "node", "stored credential", finding codes and commands
  checked against `validation.py`, `credentials.mdx` and `managing-adapters.mdx`.
- Corrections ledger: no user corrections; the vocabulary rules hold ("sync configuration", no
  "configuration package" on the page).
- Overview content: the first two sentences say what the adapter reads and when to choose it.
- Thin input: the situation sentence is reasoned, not sourced; it is a TODO comment and a PR question.

Rules read since the last gate: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
`02-workflow/step-9-pre-pr-audit.md`.

### Step 10: PR description

Written to `dev/specs/docs/integrations-peering-manager.pr.md`. The repository has no pull request
template, so the skill's headings are used. Not opened.

Rules read since the last gate: `02-workflow/step-10-pr-description.md`.

### Step 11: lint and commit

- `uv run rumdl check docs/docs/integrations/peering-manager.mdx`: no issues.
- `vale docs/docs/integrations/peering-manager.mdx`: 0 errors, 0 warnings after the heading fix.
- Manual word check (`simple`, `simply`, `easy`, `easily`, `just`) on the page, the outline, the
  checks file and the PR file: no match.
- `uv run invoke docs.lint` not run as a whole; its rumdl leg and Vale were run directly.
- Committed with explicit paths, not through the `commit` skill, because the brief sets the message
  and forbids pushing.

Rules read since the last gate: `02-workflow/step-11-lint-commit-push.md`.

## Revision of 2026-12-10 (adapter repository at 24dc154)

Gate summaries (user not available; work continued). Kind of work: smaller update to a drafted page, with a full
fact check against `origin/main` of opsmill/infrahub-sync-adapters at `24dc154` (version 1.2.1) and this branch.

- What the research changed: `ae2d9df` (destination) and `24dc154` plus the changelog `+source-pages.fixed.md` make
  the page's Limits section false. The adapter now subclasses `djangorestapi` and reads every page
  (`http_client.py` `list_all`, follows `next` on the configured host, 10,000-page cap, 429 retry up to 3 times).
  Open questions 1, 11 and 12 and the "first page only" decision are therefore closed. Reads end with a slash
  (`drf_adapter.py` `endpoint_of`). The Peering Manager 1.11.1 OpenAPI fixture puts communities and routing policies
  under `bgp/`, not `peering/`; the example mapping was changed.
- Destination facts added: create/update only, deletes listed and not applied, look-up before create, `""` read as no
  value (`drf_adapter.py` `apply_planned_operation`, module docstring); write token needs "Write enabled" (Peering
  Manager REST API docs, "Restricting Write Operations"); the connection and Internet Exchange limits come from the
  comments of `examples/infrahub_to_peering-manager/config.yml` in the adapter repository.
- Sync-side facts re-checked: `validation.py` codes, `destination-has-no-branches` (`service.py:529`,
  `schedules.py:1532`, `config_routes.py:732`), `--destination` flags (`cli.py:998`, `1220`), `adapter_files/lock.py`
  accepts a sibling `directory` source, so the main layout installs.
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
  `02-workflow/step-2.7-content-audit.md`, `02-workflow/step-2.5-spec-review.md`, `04-infrahub/domain-lifecycles.md`,
  `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`,
  `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`,
  `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`,
  `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
  `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`,
  `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
  `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
  Not read: `03-patterns/*` pattern files (single page, no hub), `01-principles/tutorial-shape-test.md` (no tutorial),
  `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no URL or sidebar change).
