# Outline: the Webex adapter page

Page: `docs/docs/integrations/webex.mdx`. Page type: reference, with short how-to sections, on the
adapter template of the documentation plan. Sidebar entry: unchanged, `'integrations/webex'` in
`docs/sidebars.ts` line 54.

Plan entry: "Webex adapter", lines 1078-1111 of the
[Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
with the template at lines 418-444 and the shared adapter entry at lines 1022-1077. "Plan line N"
below means that page. Adapter code means `adapters/webex/` of the adapter repository at commit
`68f8c6c` (paths below are relative to `adapters/webex/`). Sync code means this repository at
`72e373027`.

## Decision

A 237-line page exists today (added by #463, moved by #476). The plan marks the page [missing]
because it was written before that page existed (plan line 1079). This outline treats the page as a
rewrite of the existing page onto the adapter template: most facts on it are correct against the
code, but its order does not follow the template, it starts with the adapter's packaging instead of
what the adapter reads, it keeps a "Direct adapter use" section that 3.0 does not support, and it has
no "why use it" and no "Limits" section.

The plan entry's main open question, how a 3.0 sync gets the Webex credentials (plan line 1108), is
answered by the code: the source block names a stored credential with the field `token`, and nothing
else. The service app method is refused. See "Stored credential" below.

Scope options:

- **Change asked for (the plan entry):** reorder onto the template, add the 3.0 credential facts,
  drop the V2 commands. About 100 lines.
- **Fuller rewrite (recommended):** the above, plus remove "Direct adapter use", add a "Limits"
  section that states what the code does about token expiry, request counts, identifiers and
  deletions, and move the refusal messages into troubleshooting. About 150 to 190 lines.
  Recommendation: the fuller rewrite, because the facts a team needs before a scheduled sync (the
  token is never renewed, a sync with `details` sends one request per record) are in the code and on
  no page, and the plan's 60-100 line estimate (plan line 1105) was made from the V2 page, which had
  no 3.0 credential or install facts.

Left out by either option, recorded for the pull request:

- The Integrations overview (`docs/docs/integrations/overview.mdx` lines 15-25) does not list Webex.
  Plan line 1017 says to add it once the adapter is declared; it is now declared. Separate page.
- The credential table of "Store source credentials" (`docs/docs/integrations/credentials.mdx`
  lines 90-95) does not list `webex`. Separate page.
- "Shared REST code" in `docs/docs/integrations/git-runtime.md` lines 118-126 says the Webex project
  takes the Generic REST API code from a sibling project. At adapter commit `68f8c6c` the Webex
  package carries its own copy (`infrahub_sync_webex/genericrestapi.py`, imported at
  `infrahub_sync_webex/adapter.py:14`; `pyproject.toml` line 6). The adapter README (lines 15-18)
  says a third thing: that the code is in the Sync package. Separate page; the Webex page links to
  neither.

## Placement

- Section: Integrations, per plan lines 313-315 ("Connect the system they sync from: choose an
  adapter and store its credentials"). The navigation map's satellite rule applies: the page belongs
  to the Infrahub Sync documentation, not the Infrahub documentation (docs-navigation-map,
  "Cross-repo placement", first row). No content goes to `opsmill/infrahub`.
- Quadrant: reference with short how-to sections (plan line 1081).
- Pattern: single page (decision-rules, first row: one concept and one workflow, under about 300
  lines). The file stays at `integrations/webex.mdx` because every adapter page has that shape
  (plan line 1025); no `overview.mdx` folder.
- One pull request, for this page only (plan open question 22, line 4160: after the move, each page
  gets its own pull request).

## Section by section

Each "After" line is something the page will state, with its source. Lines marked
[RECOMMENDATION] are reasoned from the sources and need confirming.

### 1. What the adapter reads, and when to use it

| Today | After |
| --- | --- |
| Opens with "Use this adapter": where the adapter project is, the Generic REST API code, who installs it (lines 5-15). "What the adapter reads" comes second (lines 17-25). | Opening: the `webex` adapter reads locations, workspaces, devices and any other JSON resource of the Webex API with `GET` requests, and each schema mapping entry names the path of one request (`infrahub_sync_webex/adapter.py:28-29`, `110-113`; `client.py:411-422`). It never changes data in Webex (`client.py:258-262`, `419-421`). |
| No "when to use" text. | [RECOMMENDATION, from plan line 1086 and the V2 page line 5] When to use it: a team that keeps its Webex locations, rooms (workspaces) and devices in Infrahub with the rest of its inventory, so that a device's workspace and a workspace's location are relationships between nodes. One sourced detail: a team asked to combine the data of several Webex API calls into one Infrahub node (plan line 1086); the `details` option does this, for one second request per record (`adapter.py:146-161`). Unsure: whether "rooms" is the right reader word for workspaces; the code says only "workspaces". |
| "The adapter does not" list (lines 21-25). | Kept as three facts: it sends no request outside the HTTPS origin of `url` and follows no redirect (`client.py:156-161`, `198-209`, `283`); it reads every record of each resource on every sync, never only the changes (`infrahub-sync-adapter.json` line 29, `incremental_extraction: false`; README lines 76). |

### 2. Direction

| Today | After |
| --- | --- |
| Table "Webex to Infrahub: Yes / Infrahub to Webex: No" (lines 27-32). | The adapter is a source. Its declaration allows only the `source` role (`infrahub-sync-adapter.json` lines 6-8), and the adapter refuses any other role (`adapter.py:34-36`), so registration refuses a sync configuration that names `webex` as the destination. Plan line 1077 says not to write that an adapter is a source only, as a permanent property, because destinations other than Infrahub are planned; the sentence states what this version allows, and names the adapter version `1.0.0` (`infrahub-sync-adapter.json` line 4). |

### 3. Requirements

| Today | After |
| --- | --- |
| The install from Git is in "Use this adapter" (line 7) and line 11 (`adapter-not-installed`). | Before the first sync: (a) an Adapter Manager or an administrator installs a version of the `webex` adapter from Git, and the sync configuration is accepted only after that (`docs/docs/integrations/managing-adapters.mdx` lines 5-12 and 25-30; current page line 11); (b) a Webex access token of an administrator with the scopes `spark-admin:locations_read`, `spark-admin:workspaces_read` and `spark-admin:devices_read` for the example, and other read scopes for other resources (current page line 98; example `config.yml` lines 20-22; V2 page line 29, which links the Webex scope reference); (c) the Infrahub kinds that the mapping writes to, for the example `examples/webex_to_infrahub/schema.yml`. |
| Nothing on the image. | The template item "whether the default container image includes the adapter's library" (plan line 435) does not fit: no source adapter is in the image; each is installed from Git with its locked libraries (`managing-adapters.mdx` line 5; `git-runtime.md` lines 39-55). The adapter needs Python 3.11 to 3.13 and Sync `>=3.0.0a1,<4` (`pyproject.toml` lines 5-9; `infrahub-sync-adapter.json` line 5). Unsure: whether the page states the Python range at all, since the worker image sets it. |
| Links to `opsmill/infrahub-sync-adapters`, branch `001-adapters-workspace` (line 7). | The repository and the ref to install from. Not known: see open question 2. |

### 4. Stored credential

| Today | After |
| --- | --- |
| "Credentials" (lines 56-94): token field, create command, no renewal, the three refusal messages. | The source block names one stored credential whose field `token` holds a Webex access token. The worker fills the setting `token` from it; the sync configuration never holds the value (`infrahub-sync-adapter.json` lines 20-28; `client.py:75-76`, `92-128`, `168-169`; `docs/docs/integrations/credentials.mdx` lines 151-152). A credential with any other set of fields is refused with `credential-field-missing` (`credentials.mdx` line 269). |
| Line 64: "A Credential Manager or an administrator creates the stored credential". | Kept, with the CLI command and a link to "Store source credentials". The role name is in the Sync code (`infrahub_sync/cli.py:487`; `infrahub_sync/product_store/store.py:292`). |
| Line 72: the adapter does not renew the token. | Kept and moved up: the adapter never renews the token. When it expires, Webex answers HTTP 401 and the sync fails; it is not retried (`client.py:397-398`; test `tests/test_webex_registered_credentials.py:84`, "does not renew the token after 401"). The reader stores the new token with `infrahub-sync credentials set`, and the next stage of any sync uses it, with no new version of the sync configuration (`credentials.mdx` lines 159-170). |
| Line 80: `service_app` is not available. | The Webex service app (client ID, client secret and refresh token, renewed by the adapter) is not available, because a stored credential holds `token`, `username` and `password`, or `username` and `token`, never three values (`client.py:114-120`; `infrahub_sync/product_store/models.py:1053`; adapter README lines 84-99). The README calls this an open decision (lines 89-92); the page states only what this version does. See open question 1. |

Why this section matters to the reader [RECOMMENDATION]: a team that schedules a Webex sync must plan
to replace the token before it expires, because nothing renews it. How long a Webex administrator
token lasts is not in any source read; the V2 page (line 27) gives 14 and 90 days only for service
app tokens. Open question 1.

### 5. Example sync configuration

| Today | After |
| --- | --- |
| A block with every setting (lines 36-54), and "Running the example" with four steps (lines 193-214). | The source block of `examples/webex_to_infrahub/config.yml` (lines 28-40), with a link to the directory. The four steps stay, as a short how-to with numbered steps because each depends on the one before (load the schema, check the adapter version with `infrahub-sync adapters show webex`, create the two credentials, register and plan). The steps link to "Run a sync" for planning and applying (`docs/docs/plan-and-apply/running-a-sync.mdx`). |
| Not stated. | The example has no `package.yml`, and no test validates `config.yml` (`examples/webex_to_infrahub/README.md` lines 7-20). The page says the reader puts `config.yml` into the `configuration` of a sync configuration. See open question 3. |
| Links to `feature/v3-develop` (lines 15 and 185). | Links to the branch the 3.0 documentation uses for examples. Not decided in the plan; follow whatever the other adapter pages use. |

### 6. Settings

| Today | After |
| --- | --- |
| "Settings reference" table (lines 118-134) includes `auth_method` and the four `*_env` settings, marked "direct adapter use only". | One table of the settings a sync configuration can state, which are the declaration's `allowed_settings` minus `token` (`infrahub-sync-adapter.json` lines 9-19): `url` (default `https://webexapis.com`), `timeout` (30 seconds), `retries` (3), `max_retry_delay` (300 seconds), `page_size` (100, sent as `max` on the first request of each resource, not a limit on records), `org_id` (none), `params` (none), `resources` (none). Defaults from `client.py:40-52`. `token` gets one line: the worker fills it, do not write it. |
| "Direct adapter use" section (lines 100-116). | Removed. Running an adapter outside the service is not supported in 3.0 (plan line 1067; plan open question 11, line 4143). The refusal messages for `auth_method`, the `*_env` settings and `{env: NAME}` move to troubleshooting, for a reader who converts a V2 configuration. |
| "Resource options" table (lines 144-155) and "Query parameters" (lines 173-177). | Kept: `response_key` (default `items`), `params`, `page_size`, `parent`, `details`, `read_only` (`client.py:24-33`). `WebexResource` refuses any other key (`client.py:27`, `extra="forbid"`). Every `orgId` must name one organization; one sync configuration per organization (`client.py:181-196`). |
| Not stated. | The resource options must name a kind of the schema mapping, or the sync fails before any request (`adapter.py:39-42`). |

### 7. Example mapping

| Today | After |
| --- | --- |
| "Schema mapping" (lines 136-142) and the example table (lines 183-191). | The three kinds of the example with the Webex field names: `WebexLocation` from `/v1/locations` (`id`, `name`), `WebexWorkspace` from `/v1/workspaces` (`id`, `displayName`, `locationId`), `WebexDevice` from `/v1/devices` (`id`, `displayName`, `serial`, `product`, `software`, `ip`, `connectionStatus`, `workspaceId`) (`examples/webex_to_infrahub/config.yml` lines 55-101). `locationId` and `workspaceId` hold the Webex ID of the peer, which is the peer's identifier, so they name the peer directly (`infrahub_sync_webex/genericrestapi.py:184-191`; current page line 142). |
| Parent and details example (lines 155-171). | Kept: workspaces read once per location with `parent` and `{parent: id}`, and the details of each workspace with `details: /v1/workspaces/{id}`. State `order` so that the parent loads first; the adapter does not derive it, and otherwise the sync fails with "parent mapping must be loaded first; set explicit order" (`adapter.py:114-116`). A parent with an empty field is skipped with a warning; HTTP 404 for one parent skips that parent (`adapter.py:123-135`). |
| `mapping` holds no query (line 138). | Kept: the path has no scheme, host, query or fragment, or registration refuses the sync configuration with `unsafe-rest-request-endpoint` (`infrahub-sync-adapter.json` line 31; `infrahub_sync/adapter_files/declaration.py:94-119`). |

Rules that apply to every mapping (fields, filters, transforms, identifiers) stay on "Map fields,
identifiers and relationships" (plan line 1104).

### 8. Limits (new section)

Each limit is stated as what happens in the reader's work:

- Every sync reads every record of each resource (section 1).
- The token is never renewed (section 4).
- Request count: with `parent`, the adapter reads the child resource once per parent record; with
  `details`, it sends one more request per record (`adapter.py:117-130`, `149-161`). Each request
  counts against the Webex rate limit, which the adapter handles with `retries` and
  `max_retry_delay` (`client.py:306-318`). [RECOMMENDATION] This is where a large inventory makes a
  sync slow; plan line 1086 names a large proof of concept where sync speed matters. No source gives
  numbers.
- A record with no `id` and no field ending in `_id` gets an identifier built from its request and
  its position in the response (`adapter.py:139-141`). [RECOMMENDATION] If the order of the response
  changes, the same record gets another identifier; map explicit identifiers for such resources. The
  V2 page (line 125) gives the same advice.
- A plan can list deletes, and an apply never runs them; this is true for every adapter
  (`running-a-sync.mdx` lines 340-344; `infrahub_sync/potenda/__init__.py:1246`). This replaces the
  V2 "Known Infrahub deletion limitation" (V2 page lines 51-53), which described V2.
- Records whose peer did not load: the V2 option `skip_unresolved_references` (V2 page lines 103 and
  129-166) does not exist in this version; `WebexResource` refuses it (`client.py:24-33`). An
  unresolved optional peer is left empty and reported; an unresolved required peer stops the sync
  (`infrahub_sync/adapters/references.py:100-125`). Unsure: the exact wording a reader sees for the
  report; read `_report` before drafting.

### 9. Troubleshooting

| Today | After |
| --- | --- |
| Table of eight failures (lines 216-229). | Kept, with the action for each: HTTP 401 (store a new token), 403 (scopes), 400 (the Webex message without credentials), 429 and 5xx (retries), missing `response_key` or invalid JSON, redirect or link to another origin, two organization identifiers (`client.py:286-321`, `382-409`, `198-217`; `adapter.py:97-108`). |
| Refusal messages in "Credentials" (lines 74-94). | Moved here, as "Messages when converting a V2 configuration": the missing token, `service_app`, the `*_env` settings, an `{env: NAME}` reference (`client.py:101-127`), with the literal text from the code. |
| Not stated. | `credential-field-missing` and `credential-not-found` for the Webex block, with a link to "Store source credentials" (`credentials.mdx` lines 268-269). `unsafe-rest-request-endpoint` (section 7). "resource options must name a configured schema mapping" (`adapter.py:41`). |

### Related pages

"Choose an adapter", "Store source credentials", "Manage adapter versions", "Map fields,
identifiers and relationships", "Run a sync", "Generic REST API adapter" (the shared request model).

## Adjacent choice the page settles

A reader with a REST system may ask whether the Generic REST API adapter can read Webex. The page
says why the Webex adapter is the one to use: it reads every page through the `Link` header
(`client.py:424-471`), and plan line 1164 says the Generic REST API adapter reads only the first page.
One sentence, in section 1.

## What the research changed

- The credential question of plan line 1108 is resolved from the declaration and `client.py`, so
  section 4 states it as fact instead of as an open question.
- Airbyte's Okta page states, in its prerequisites, how long a token lasts and what happens when it
  expires, and Airbyte's GitHub page has a troubleshooting entry for HTTP 401 after a token expires.
  This outline moves token renewal from the end of the credentials section to the stored-credential
  section and repeats it in troubleshooting.
- Airbyte lists each stream with whether it is read in full or incrementally, and has a
  "Performance considerations" section on rate limits. This outline adds the "Limits" section with
  the full read on every sync and the request count of `parent` and `details`.
- Meltano's tap-github page lists every setting with its default; the settings table keeps that
  shape and removes the settings 3.0 refuses.

## Domain lifecycle checked

For an adapter page the operations are: install an adapter version, create the stored credential,
register a sync configuration, plan, apply, schedule, change the credential's value, resume,
install another adapter version, remove a version.

- Change the credential's value: changes the page (token expiry, section 4).
- Schedule: changes the page only through token expiry; a scheduled sync fails with HTTP 401 once the
  token expires. [RECOMMENDATION] from `client.py:397-398` and the schedules page
  (`docs/docs/automated-syncs/orchestration.mdx`).
- Apply and resume: a resume applies the saved plan without reading the source
  (`running-a-sync.mdx` lines 761-762), so it does not need a valid Webex token. Whether an apply
  reads the source is not checked in the code. Open question 5.
- Install another adapter version: one active version applies to every sync configuration that names
  `webex` (`git-runtime.md` lines 107-111). Link only.
- Delete: no page section; deletes are never applied (section 8).

## Open questions for the user

1. Which kind of Webex access token does a team store, how long does it last, and should the page
   recommend a way to keep scheduled syncs running? The adapter README calls the missing service app
   an open decision (adapter `README.md` lines 84-99; `client.py:114-120`). Without an answer,
   section 4 states only that the token is never renewed.
2. Which repository and ref does the page link to for the install? The current page and the example
   README name `opsmill/infrahub-sync-adapters`, branch `001-adapters-workspace`
   (`docs/docs/integrations/webex.mdx` line 7; `examples/webex_to_infrahub/README.md` line 14). The
   local checkout of the adapter repository used for this outline has a different remote, a personal
   fork. Which one readers install from at release is not known.
3. Is `examples/webex_to_infrahub/config.yml` checked to register against the `webex` declaration,
   and will the example get a `package.yml` before release? Its README says no test validates it
   (lines 19-20).
4. Will `skip_unresolved_references` (merged on `main` in #457, commit `dbb5c03a3`) be added to the
   3.0 adapter? Plan line 1109 raises it; the adapter at `68f8c6c` refuses the key.
5. Does an apply of a saved Webex plan read Webex again, so that it fails when the token has expired
   between plan and apply? Not checked in the code (see "Domain lifecycle checked").
6. Is "source only" acceptable as a statement about version `1.0.0`, given plan line 1077 and plan
   open question 25 (line 4166) about destinations other than Infrahub?
7. The declaration lists no `request_error_modules` (`infrahub-sync-adapter.json` line 37), and the
   README says Sync therefore cannot read the HTTP status of a Webex failure (README line 78). What
   does the reader see as the failure cause of a run that fails with HTTP 401? Not known; this
   decides whether troubleshooting shows the run's failure cause or only the adapter message.
8. Python range (section 3): state it, or leave it to the worker image? Plan line 435 asks only about
   the container image.

## Gate summaries

### Step 0: triage

- Kind of work: new feature docs. The brief says a page whose only sources are code and a plan entry
  counts as new feature docs, and the plan marks the page [missing] (plan line 1079). A 237-line page
  exists, so the outline is written as a before/after rewrite of it.
- What is missing: the reason a team uses the Webex adapter is only partly sourced (plan line 1086 is
  [CLAUDE RECOMMENDED]); token lifetime and renewal practice are not in any source (open question 1).
- Route: Step 1, Step 2, Step 2.5 (the plan entry is an approved outline), Step 2.7, Step 3.
- Pull requests: one, for this page.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Step 2: existing content

- Step 0.5: docs in `docs/docs/`, Docusaurus `docs/sidebars.ts`, redirects through
  `@docusaurus/plugin-client-redirects` (listed in `docs/package.json` and
  `docs/docusaurus.config.ts`), default branch `main`, origin `opsmill/infrahub-sync`.
- Step 1: branch `docs/outline-webex` from `72e373027`, tree clean. Baseline build not run: the
  brief stops before any page changes and forbids changing `.mdx` files, so no build is needed yet.
- Audit of `docs/docs/integrations/webex.mdx` (237 lines): order does not follow the template;
  opens with packaging; "Direct adapter use" (lines 100-116) describes a mode 3.0 does not support;
  no "why use it", no "Limits"; links point to `feature/v3-develop` and to a repository whose name is
  in question; prose says "configuration package", where the plan uses "sync configuration" (plan
  line 366). Not tutorial-shaped. Inbound links: `git-runtime.md`, `genericrestapi.mdx`, the 2.1.0
  release notes; the example README links to the page.
- Pages read for shape: `integrations/netbox.mdx`, `integrations/aci.mdx`, `integrations/msgraph.mdx`
  (headings), and the plan's model page `configure-ldap.mdx` of the Infrahub documentation.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
  `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
  `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`,
  `02-workflow/step-2.5-spec-review.md`.

### Step 2.5: plan entry review

- Placement in Integrations matches the navigation map's satellite rule and plan lines 313-315.
- Findings against the plan entry: the page exists (not [missing]); the credential question is
  answered by the code; `auth_method` is not an allowed setting and `token` is filled by the worker,
  so the settings list of plan line 1098 changes; the template's container image item does not fit
  an adapter installed from Git; `skip_unresolved_references` is absent; the example exists in 3.0
  form but has no `package.yml`; the length estimate is too low (150 to 190 lines, not 60 to 100).
- Rules read since the last gate: none.

### Step 2.7: comparable docs and code

- Benchmarked: Airbyte Okta source (https://docs.airbyte.com/integrations/sources/okta), Airbyte
  GitHub source troubleshooting (https://docs.airbyte.com/integrations/sources/github), Meltano
  tap-github (https://hub.meltano.com/extractors/tap-github/). The plan already benchmarked Meltano
  and dlt for the template (plan line 421).
- Sourceable improvements: token renewal in the credential section; a "Limits" section; refusal
  messages in troubleshooting; the Generic REST API distinction.
- Questions: the eight open questions above.
- Code accuracy pass: declaration, `client.py`, `adapter.py`, `genericrestapi.py` and the tests list
  of the adapter at `68f8c6c`; credential sets, validation rule and deletes in the Sync code at
  `72e373027`.
- Rules read since the last gate: none.

### Step 3: outline

- Scope: fuller rewrite recommended (see "Decision").
- Placement: Integrations, reference with short how-to sections, `integrations/webex.mdx`.
- Pattern: single page.
- Why-layer: section 1, labelled [RECOMMENDATION], from plan line 1086 and the V2 page line 5.
- Tutorial: none in scope.
- Pull request: one, for this page; the overview table, the credential table and `git-runtime.md`
  are left for other pull requests.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
  `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`,
  `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`.
- Not read, with the reason: `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`,
  `03-patterns/tutorial-extraction.md` (pattern not recommended); `01-principles/tutorial-shape-test.md`
  (no tutorial in scope); `03-patterns/comparison-page.md` (not a comparison page);
  `03-patterns/section-wide-migration.md` (not a reorganization). Draft and Ship rows: not in scope,
  the work stops after Step 3.

### Step 9: pre-PR audit (drafting round, 2026-12-09)

- Factual pass: each claim on the page re-checked against `adapters/webex/` of
  `opsmill/infrahub-sync-adapters` at `ed49176` (`origin/main`), not the fork used for the outline.
  The client and adapter modules have the same line numbers as at the fork's `68f8c6c`; the only code
  difference is the import of `GenericrestapiAdapter` from `infrahub_sync_genericrestapi.adapter`
  (`adapter.py:14`). The declaration is version 1.1.0, not 1.0.0. One claim was rewritten: "Webex
  applies its rate limit to every request" had no source and became the HTTP 429 behavior of
  `client.py:306-318`.
- Placement pass: path and sidebar unchanged, as agreed.
- Customer-data pass: no customer, person, real host or address on the page, in the PR body, in the
  branch name or in the commit message.
- Voice pass: subject walk of 137 sentences (10 rewritten, 4 flagged), verb walk of 47 verbs (4
  replaced), in `dev/specs/docs/integrations-webex.checks.md`; naturalness read done.
- Terminology pass: "sync configuration" in prose; literal messages keep "registered configuration
  package" and "project" as the code has them.
- Corrections ledger: the three standing decisions hold.
- Overview content and thin input: the why-layer is reasoned (paragraph 2) and the token guidance has
  no source; both are open questions in the PR body.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
  `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
  `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
  `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`,
  `02-workflow/step-8-cross-reference.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`,
  `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`.

### Step 10: PR description

- Written to `dev/specs/docs/integrations-webex.pr.md`, on the skill's headings because the
  repository has no PR template. No pull request opened.
- Rules read since the last gate: `02-workflow/step-10-pr-description.md`,
  `02-workflow/step-11-lint-commit-push.md`.

## Changes to this outline in the drafting round (2026-12-09)

Decisions from the user, applied:

- Install source: `opsmill/infrahub-sync-adapters`, `main` at `ed49176`. Every adapter-code citation
  above that names commit `68f8c6c` now means `ed49176`; the line numbers of `client.py` and
  `adapter.py` are the same. The adapter version is 1.1.0 (declaration line 4). The install command
  uses `--ref v1.1.0` with a TODO for the tag name.
- Shared REST code: at `ed49176`, the Webex adapter does not carry a copy. It depends on the
  `genericrestapi` adapter of the same repository through `../genericrestapi`
  (`adapters/webex/pyproject.toml`, `[tool.uv.sources]`). Its changelog says that installing it
  needs a Sync version that accepts that dependency. The "Left out" item about
  `infrahub_sync_webex/genericrestapi.py` above described the fork and no longer applies;
  `git-runtime.md` lines 118-126 now match the layout but say an install refuses it. The page carries
  a TODO for the Sync version.
- Token: the page states only what the code does, with a TODO for the guidance (open question 1).
- Example: linked as it is, on `feature/v3-develop` because it is not on `main`, with a TODO for a
  3.0 package (open question 3).
- Environment variables: the troubleshooting rows for the `*_env` settings and for `{env: NAME}`
  references were dropped, because the user decided not to mention environment variables.
  Troubleshooting keeps the `service_app` and missing-token messages.
- Python range (open question 8): left out of the page.

## Corrections ledger

No user corrections in this session. Standing decisions from the plan that apply as corrections:

- Rejected "configuration package" and "sync project" in prose; use "sync configuration" (plan line
  366). Literal error text keeps the code's wording.
- Rejected "run" in prose except for the Runs page, the `runs` commands and the `/runs` routes (plan
  line 365).
- Rejected stating an adapter as permanently source-only (plan line 1077).

## Checks file

The subject and verb walks of `checking-prose` apply to drafted prose at Step 4. No checks file is
produced at this phase.
