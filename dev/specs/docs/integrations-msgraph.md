# Outline: Microsoft Graph adapter page (`docs/docs/integrations/msgraph.mdx`)

Status: research and outline only (Phase 1 and Phase 2 of the docs workflow). No `.mdx` file is
changed on this branch.

## Decision in short

- The plan entry ("Microsoft Graph adapter", plan lines 1113-1149) marks the page \[missing\]. It is
  not missing: PR #463 added a 3.0 page of 530 lines, and PR #476 moved it to
  `docs/docs/integrations/msgraph.mdx`. That page follows the section order of the V2 page, not the
  adapter template of the plan (plan lines 419-443).
- The open question in the plan entry about credentials (plan line 1146) is answered by the code. In a
  registered run, `tenant_id` and `client_id` are settings of the source block, and Infrahub Sync fills
  the setting `client_secret` from the field `token` of the stored credential that the source block
  names. The adapter reads no `MSGRAPH_*` variable in a registered run.
  Sources: `infrahub-sync-adapter.json` lines 21-29 in the adapter repository;
  `infrahub_sync_msgraphsync/adapter.py` lines 233-234 and 255-291; adapter `README.md` lines 40-58.
- The plan's statement that the default container image cannot run the adapter (plan line 1147) no
  longer describes 3.0. An Adapter Manager or an administrator installs the adapter from Git, and each
  sync worker installs `msgraph-sdk` and `azure-identity` with that adapter version.
  Sources: `docs/docs/integrations/managing-adapters.mdx` lines 152-180 and 377-410;
  `docs/docs/integrations/msgraph.mdx` line 40; adapter `pyproject.toml` lines 11-18.
- Recommendation: rewrite the existing page on the plan's template. Keep its facts, which match the
  adapter code where checked (see "Facts checked against the code"). Remove the section on direct
  adapter use. Correct the two messages that a registered package never shows. Target 200 to 250
  lines, longer than the plan's 100 to 150, for the reason given under "Differences from the plan
  entry".

## Placement and page type

- Section: Integrations, one page per adapter (plan line 315, plan line 1025). The sidebar entry
  `integrations/msgraph` exists (`docs/sidebars.ts` line 46). The redirect from `/adapters/msgraphsync`
  exists (`docs/docusaurus.config.ts` lines 124-125).
- Page type: reference, with short how-to sections, on the adapter template (plan lines 1115 and
  419-443).
- Pattern: one page. The page covers one adapter with one setup task and one mapping task, which is the
  single-page case in the decision rules. It is not an Infrahub main page, so the `<feature>/overview.mdx`
  path of the single-page pattern does not apply; the plan fixes the path `integrations/msgraph.mdx`.
- Cross-repository placement: the page belongs in `opsmill/infrahub-sync`. The adapter repository's
  `README.md` line 6 links to the old path `docs/docs/adapters/msgraphsync.mdx`. That link is in another
  repository and needs its own change there.
- Model page: `deploy-manage/user-management/ldap/configure-ldap.mdx` in the Infrahub documentation
  (plan line 1116). It has 210 lines in this order: prerequisites, collect the directory information,
  configure the connection, configure the service account, map user attributes, enable, validate,
  troubleshooting, related resources.

## Reader, question and situation

- Reader: \[CLAUDE RECOMMENDED – from the plan entry, plan line 1117\] a person who manages users and
  groups in Microsoft Entra ID and wants them, with their group memberships, as nodes in Infrahub. They
  have an Entra ID administrator who can register an application, and they know which Infrahub kinds
  should hold users and groups.
- Reader question: what does the Microsoft Graph adapter read, what does it need, and how do I configure
  it and map its data? (plan line 1118)
- Situation (sourced, generalized): a team syncs about 11,000 Entra ID security groups, with about
  1.3 million group memberships, into Infrahub every day. The sources do not say why the team keeps these
  groups in Infrahub, or which Infrahub Sync version their test used (plan line 1120). The page does not
  state these figures (open question 10).
- The claim the opening makes about when a team uses the adapter: \[CLAUDE RECOMMENDED – reasoned from the plan entry and the
  example configuration, not stated by any source\] "Teams that model access, ownership or contacts in
  Infrahub keep a copy of their Entra ID users and security groups there, so that a node can relate to
  the person or group that owns it, and that copy stays current with each sync." This needs confirmation
  from the product owner (open question 6).

## Section-by-section outline

Each section follows the template order of the plan (plan lines 431-441).

### 1. Opening: what the adapter reads, and when to use it

Why it is here: the reader checks that the adapter reads the records they need before they set anything
up (plan lines 1031-1034).

The page states:

- The `msgraphsync` adapter reads users, groups and group membership from a Microsoft Entra ID tenant
  through Microsoft Graph, and sends only `GET` requests. Sources: adapter `README.md` lines 3-4;
  `msgraph.mdx` line 26; `adapter.py` lines 618-623 (every request goes through `_send`, "Send one GET
  request").
- It reads every user and every group, or named collections of them with an OData filter
  (`settings.collections`). Source: `adapter.py` lines 142, 193-194 and 453-473.
- It does not read devices or any other Graph resource. Source: `adapter.py` lines 93 and 453-454
  (`resource` must be `users` or `groups`); `msgraph.mdx` line 30.
- It reads the full collections on every sync; it has no incremental read. Source:
  `infrahub-sync-adapter.json` line 30 (`"incremental_extraction": false`); adapter `README.md` line 86.
- One sentence defines Microsoft Entra ID (the Microsoft cloud directory, previously Azure Active
  Directory). The rest of the vendor description in `msgraph.mdx` lines 22-26 is left out (plan line
  1075).
- When to use it: the claim under "Reader, question and situation", labelled for confirmation.

### 2. Direction

Why it is here: a reader who plans to write to Entra ID needs to know that the adapter cannot
(plan lines 1036-1039).

The page states:

- The adapter can only be the source of a sync. Source: `infrahub-sync-adapter.json` lines 6-8
  (`"roles": ["source"]`).
- Registration refuses a sync configuration that names `msgraphsync` as the destination, with the
  finding `adapter-role-mismatch` ("adapter 'msgraphsync' does not support the destination role").
  Source: `infrahub_sync/configuration/validation.py` lines 65 and 464-473.
  Correction: `msgraph.mdx` lines 69-71 quote the adapter's own message (`adapter.py` lines 1011-1016),
  which a registered sync configuration never reaches because validation refuses it first. The adapter
  message stays out of the page.
- Do not write that the adapter will never be a destination; the plan records that destinations other
  than Infrahub are planned and their release is not known (plan line 1077, open question 8).

### 3. Requirements

Why it is here: the reader needs the adapter installed and an application registration before the
first sync, and the registration needs an Entra ID administrator (plan lines 1127-1130).

The page states, as a list of prerequisites in the style of the model page:

- An installed version of the `msgraphsync` adapter. An Adapter Manager or an administrator installs it
  from Git with `infrahub-sync adapters install`; until then, the Sync service refuses a sync
  configuration that names `msgraphsync`. Check it with `infrahub-sync adapters show msgraphsync`.
  Sources: `managing-adapters.mdx` lines 25-31, 99-124 and 152-200; `msgraph.mdx` lines 9-13;
  examples `README.md` lines 14-16. The release lists no maintained adapters, so a start of the Sync API
  installs nothing (`managing-adapters.mdx` lines 82-83). The adapter source address, tag and directory
  to install from are not known (open question 1).
- The worker installs `msgraph-sdk` and `azure-identity` with the adapter version; nothing is installed
  in the image. These libraries contain compiled code, so the worker loads them only from a directory
  mounted with permission to run code. Sources: adapter `pyproject.toml` lines 11-18; adapter
  `README.md` lines 29-32; `managing-adapters.mdx` line 404; link to `compose-deployment.mdx` line 611
  and `kubernetes.mdx` line 442.
- An application registration in the tenant, with Microsoft Graph application permissions (not
  delegated) and admin consent:
  - `User.Read.All`, to read users;
  - `Group.Read.All`, or `GroupMember.Read.All` in its place, to read groups and their members;
  - `Member.Read.Hidden`, only when the sync configuration maps members and the tenant has groups with
    hidden membership.
  Sources: `adapter.py` lines 97-99; `msgraph.mdx` lines 50-58.
- A client secret of that registration, and its Directory (tenant) ID and Application (client) ID.
  Source: `msgraph.mdx` line 58.
- Network access from the worker to the Microsoft sign-in service and to the host of `graph_url`. The
  adapter sends the access token only to the host of `graph_url`. Sources: `adapter.py` lines 336-343
  and 527. \[CLAUDE RECOMMENDED – from the Airbyte page's "IP allow list" section\] The sign-in address
  that `azure-identity` uses by default is not in the adapter code; the page names it only if a source is
  found (open question 5).

Left out: the unit-test versions of the two libraries (`msgraph.mdx` line 45), which are a contributor
detail.

### 4. Stored credential

Why it is here: an administrator or a Credential Manager creates the credential before the sync
configuration can be registered (plan lines 1046-1049).

The page states:

| Value | Where it goes |
| --- | --- |
| Directory (tenant) ID | the setting `tenant_id` of the source block |
| Application (client) ID | the setting `client_id` of the source block |
| Client secret | the field `token` of the stored credential that the source block names with `credential` |

- The sync configuration does not write `client_secret`; Infrahub Sync fills it from the stored
  credential. Sources: `infrahub-sync-adapter.json` lines 21-29; `adapter.py` lines 276-279; adapter
  `README.md` lines 48-58 and 84-85.
- Create the credential with `infrahub-sync credentials create entra-application`, which prompts for the
  value, or reads it with `--token-stdin`. Link to "Store source credentials". Sources:
  `credentials.mdx` lines 105-116; `msgraph.mdx` lines 111-117.
- The client secret, not its secret ID, goes in the credential. When the secret expires in Entra ID, set
  the new value with `credentials set`; the sync configuration does not change. Sources: `msgraph.mdx`
  line 426; plan lines 1241-1242.
- When `tenant_id`, `client_id` or the secret is missing, the sync stops before any request, and the
  message names the missing settings, never a value. Source: `adapter.py` lines 280-291.
- A source block does not state `auth`. Registration refuses it, because the adapter declaration does
  not allow it and no block that names a credential may state a setting called `auth`. Sources:
  `infrahub-sync-adapter.json` lines 9-20; `infrahub_sync/configuration/models.py` line 49; adapter
  `README.md` lines 101-110.
- A source block that writes the client secret as the setting `client_secret` is refused at
  registration with the finding `inline-credential-value`. Sources: `infrahub-sync-adapter.json` lines
  21-23 (`credential_setting_paths`); `validation.py` lines 71 and 284-306. Parsing does not refuse it
  first, unlike the credential settings of other adapters (`models.py` lines 49-52).
- The worker's environment: the adapter reads no `MSGRAPH_*` or `AZURE_CLIENT_*` variable in a
  registered run. `azure-identity` reads `AZURE_AUTHORITY_HOST` and `AZURE_REGIONAL_AUTHORITY_NAME` from
  the worker's environment. Sources: adapter `README.md` lines 53-54 and 64-70; `msgraph.mdx` lines
  15-17. Whether the page tells readers to leave them unset, or describes them as the way to reach
  another Microsoft cloud, is an open decision in the adapter `README.md` lines 68-70 (open question 5).

Correction for `docs/docs/integrations/credentials.mdx`: its table of the fields each adapter needs
(lines 90-95) has no row for `msgraphsync`. The row would be "`msgraphsync`: `token`". That page is
outside this page's scope (see "Pull request scope").

### 5. Example sync configuration

Why it is here: the reader starts from the example (plan lines 1051-1054).

The page states:

- The example directory `examples/msgraphsync_to_infrahub/` holds `schema.yml` (kinds
  `IdentityEmployee`, `IdentityServiceAccount`, `IdentityGroup`) and `config.yml`. Source: examples
  `README.md` lines 3-6.
- The example has no `package.yml`, so the reader copies `config.yml` into the `configuration` of a
  sync configuration and registers it. Source: examples `README.md` lines 8-21. Whether a `package.yml`
  is added before the release is not known (open question 3).
- One short source block with the two required settings and the credential (from `msgraph.mdx` lines
  300-314, without the mapping, which section 7 shows).
- Link to the example at a fixed reference. Today the page links to the `feature/v3-develop` branch
  (`msgraph.mdx` lines 19 and 288), and to the adapter repository on the branch
  `001-adapters-workspace` (`msgraph.mdx` line 9). Branch links change; open question 1.
- The steps to run it, as a numbered list because each step depends on the one before it: load the
  schema, check that the adapter is installed, create the two credentials, register the sync
  configuration, then plan and apply (link to "Run a sync"). Source: `msgraph.mdx` lines 381-400.

### 6. Settings

Why it is here: `membership` and `collections` decide which groups and members the sync reads
(plan lines 1132-1135).

One table, with the defaults and limits from the code (`adapter.py` lines 101-113 and 198-208,
`infrahub-sync-adapter.json` lines 9-20):

| Setting | Default | Allowed values |
| --- | --- | --- |
| `tenant_id` | none, required | tenant ID |
| `client_id` | none, required | client ID |
| `graph_url` | `https://graph.microsoft.com/v1.0` | an `https://` URL (`adapter.py` lines 390-394) |
| `page_size` | 999 | 1 to 999 |
| `timeout` | 60 seconds | greater than 0 (`adapter.py` lines 382-385) |
| `max_retries` | 5 | 0 to 10 |
| `membership` | `direct` | `direct`, `transitive` |
| `select` | none | keys `users` and `groups` |
| `collections` | none | collection names mapped to definitions |

Then, under "Collections and advanced queries":

- The `mapping` of a schema mapping entry names `users`, `groups` or a collection defined under
  `settings.collections`. A collection has `resource` (required), `filter`, `advanced_query` and
  `member_of` (users only, a group object ID). Source: `adapter.py` lines 142, 352 and 453-473.
- Advanced queries: Graph accepts some filters (`NOT`, `ne`, `endsWith`) only as advanced queries. They
  read an index that Graph updates some time after each change, so a change made shortly before a sync
  can be missing from that sync. Source: `msgraph.mdx` lines 203-207; `adapter.py` lines 558-559 and 609.
  The "Graph updates later" fact comes from Microsoft's documentation, not from the code; the draft links
  to Microsoft's page on advanced queries.
- Each collection is read once per sync, however many entries name it, and only collections that an
  entry names are read. Source: `adapter.py` lines 877-899 and 993-995.

Removed from the existing page:

- The `auth` and `client_secret` rows of the settings table (`msgraph.mdx` lines 153 and 156); a
  registered sync configuration states neither.
- The adapter's "Unknown msgraphsync setting(s)" message (`msgraph.mdx` line 165). Registration refuses an
  unknown setting first, with the finding `undeclared-setting` (`validation.py` lines 76 and 274).
- "Direct adapter use" (`msgraph.mdx` lines 131-147): 3.0 does not support running an adapter outside
  the service (plan line 1067).

### 7. Example mapping, with Graph's own property names

Why it is here: the reader writes the mapping from Graph's property names, and group membership depends
on the order in which kinds are loaded (plan lines 1137-1140).

The page states:

- A field `mapping` names a Graph property as Graph returns it (`displayName`, `userPrincipalName`,
  `accountEnabled`); dots reach nested properties. Source: `msgraph.mdx` lines 213-216.
- Map the Graph `id` to an attribute and use it as the identifier, because `id` does not change when a
  user or group is renamed, and the adapter resolves members by `id`. Source: `msgraph.mdx` line 216.
- The adapter requests only the properties the mapping, filters and transforms read, plus
  `settings.select`. Add a property to `select` when nothing else reads it. Sources: `adapter.py` lines
  860-936 (order: `id`, field mappings, filters, transform variables, then `settings.select`);
  `msgraph.mdx` lines 220-230.
- Group membership: a field `mapping: members` with a `reference` to the users kind. `membership: direct`
  reads direct user members; `transitive` also reads users of nested groups. Only user members are read.
  Sources: `adapter.py` lines 122-123 and 893-895; `msgraph.mdx` lines 238-263.
- Members that are not loaded as the referenced kind are left out, and the adapter logs a warning with
  the count. Without an `order`, Infrahub Sync loads the users kind first; with an `order`, list users
  before groups. Sources: `adapter.py` lines 1149-1158 and 1186-1207; `msgraph.mdx` lines 267-282.
- One example mapping: the example's `config.yml` in full (about 80 lines; `msgraph.mdx` lines 296-377),
  with three sentences on what it does: one `accounts` collection split into employees and service
  accounts by user principal name; security groups with a filter that needs `advanced_query: true`;
  direct members as `IdentityGroup.members`.

Deliberately elsewhere: rules for every mapping (filters, transforms, identifiers): "Map fields,
identifiers and relationships" (plan line 1069).

### 8. Limits

Why it is here: the reader checks the limits when a sync does not produce what they expect (plan lines
1056-1059).

The page states:

- Every sync reads the full collections (section 1).
- Member reads send at least one request per group, four groups at a time; on a tenant with many
  groups, they make up most of the requests of a sync. A `filter` on the groups collection or `filters`
  on the entry reduce them. Sources: `adapter.py` lines 112 and 1115; `msgraph.mdx` line 261.
- Changes made shortly before a sync can be missing from a collection with `advanced_query: true`, or a
  `member_of` collection (section 6).
- How large a tenant a 3.0 sync can read is not known; "Run large syncs" is planned (plan line 1149,
  open question 10). The page states no figure.
- A tenant in a Microsoft cloud other than the public one is not tested (`msgraph.mdx` line 157; open
  question 5).

### 9. Troubleshooting

Why it is here: four of fifteen adapter pages have a troubleshooting section, and this adapter has many
specific failures (plan lines 427 and 1056-1059). Output examples appear only here (plan line 1071).

Keep these entries from `msgraph.mdx`, each with the symptom, the cause and the fix, and the message
where one helps:

- New entries from the Sync code: `adapter-not-installed`, when the adapter has no active version
  (`infrahub_sync/adapter_files/loading.py` line 134; `managing-adapters.mdx` line 444; `webex.mdx`
  line 11 has the same entry), and `adapter-unpack-dir-noexec`, when the worker's adapter directory is
  on a mount that cannot run compiled code (`loading.py` lines 142 and 171; `managing-adapters.mdx`
  lines 404-409).
- Access token request fails (`msgraph.mdx` lines 418-428). Correction to keep: the message names the
  `MSGRAPH_*` variables in a registered run too (adapter `README.md` lines 72-74); the page tells the
  reader what to check instead.
- HTTP 401 or 403 from Graph (lines 431-447), without the `auth: default` sentence (line 443).
- A page without a `value` list (lines 450-459). Add: in 3.0 a plan can list deletes but apply never runs
  them (`running-a-sync.mdx` lines 340-343); the stop keeps the plan from listing every node as deleted.
- Several peers for a relationship that holds one peer (lines 461-467).
- Throttling and gateway errors: HTTP 429, 502, 503, 504 (lines 470-491). Constants: `adapter.py` lines
  107-113.
- Request timeout (lines 493-499).
- Unknown collection (lines 501-507).
- HTTP 400 for a filter that needs an advanced query (lines 510-519).
- Groups without some or all of their members (lines 521-523).

Removed: "`ModuleNotFoundError` outside a registered run" (lines 408-416), which applies only to running
the adapter project's tests. The prefix "Error initializing MsgraphsyncAdapter" (line 406) needs checking
against how a 3.0 run reports an adapter error on the run's page before it stays (open question 9).

### 10. Related pages

"Choose an adapter", "Store source credentials", "Manage adapter versions", "Map fields, identifiers and
relationships", "Run a sync".

## What the research changed

- The model page (`configure-ldap.mdx`) puts prerequisites first and validation before troubleshooting.
  The outline moves the Graph permissions and the adapter install into one "Requirements" list for that
  reason.
- Airbyte's Microsoft Entra ID page has a table of streams with full and incremental support, and an "IP
  allow list" section. The outline states the full read in the opening, and adds the network access the
  worker needs to the requirements.
- Fivetran's Microsoft Entra ID page says which tables are read again on each sync to capture deletes.
  The outline ties the "page without a `value` list" stop to what a 3.0 plan does with deletes.

## Differences from the plan entry, and why

1. \[missing\] becomes a rewrite of the existing 3.0 page, because PR #463 added the page.
2. Credentials: answered from the code (section 4), not an open question.
3. Requirements: the adapter and its libraries are installed from Git; the plan's statement about the
   default image (plan line 1147) is replaced.
4. Capability declaration: the plan says there is none (plan line 1145). The adapter repository has one
   (`infrahub-sync-adapter.json`).
5. Settings: `auth` is not a setting of a registered sync configuration (plan line 1132 lists it).
6. Example: the plan says the example exists only on `main` (plan line 1148). A 3.0 `config.yml` exists
   in this repository, without a `package.yml`.
7. Length: 200 to 250 lines instead of 100 to 150 (plan line 1143). The settings, the membership rules
   and nine troubleshooting entries are verified behavior the reader needs to write a mapping and fix a
   failed sync. The example mapping alone is about 80 lines. The alternative is to move troubleshooting
   to a separate page, which no other adapter page does (open question 2).

## Facts checked against the code

Checked in `opsmill/infrahub-sync-adapters`, `adapters/msgraphsync/` at `origin/main` `ed49176`, and in
this repository at `72e373027`. (The outline was first checked against a fork; `adapter.py` and
`README.md` at `ed49176` differ from it only in a docstring line, the README's opening lines and its
version row, so the line numbers below hold.)

- defaults and limits of every setting: `adapter.py` lines 101-113, 130-142, 198-208, 326-328, 382-394;
- the source-only role: `infrahub-sync-adapter.json` lines 6-8; `adapter.py` lines 1011-1016;
- credentials of a registered run: `adapter.py` lines 233-234, 255-291; declaration lines 21-29;
- refusal of `auth: default`: `adapter.py` lines 262-274;
- permissions named in messages: `adapter.py` lines 97-99;
- member concurrency and retry constants: `adapter.py` lines 106-113;
- stop on a page without `value`: `adapter.py` lines 117 and 614;
- `member_of` reads and the cast: `adapter.py` lines 554-609 and 893-895;
- dropped references and the single-peer error: `adapter.py` lines 1149-1158 and 1186-1225;
- registration findings: `validation.py` lines 65, 76, 274 and 464-473; `models.py` line 49.

- each collection read once per sync: `adapter.py` lines 877-899 and 993-995;
- the `$select` order: `adapter.py` lines 860-936;
- the log lines at the default level ("collection read", "graph reads finished", "kind loaded"):
  `adapter.py` lines 1068-1085 and 1152;
- refusal of a literal client secret: `validation.py` lines 71 and 284-306;
- the example mapping on the page (`msgraph.mdx` lines 296-377) is identical to
  `examples/msgraphsync_to_infrahub/config.yml`, comments aside (compared line by line).

Not checked: whether the "Error initializing MsgraphsyncAdapter" prefix appears in 3.0 (open
question 9).

## Domain operations

The adapter domain has: install a version, register a sync configuration, plan, apply, view a run,
install another version, remove a version. For this page:

- install: section 3;
- register: refused for the destination role and for `auth` (sections 2 and 4);
- plan: full reads, empty page stop (sections 1 and 9);
- apply: deletes are listed but not applied (section 9);
- a new adapter version: a run of a sync configuration that is not valid with the active version is
  refused with `adapter-version-not-validated` (`managing-adapters.mdx` lines 193-195). The page links to
  "Manage adapter versions" for it rather than repeating it.
- a new client secret: section 4.

## Pull request scope

One pull request for this page. Left for other pull requests:

- the `msgraphsync` row in `credentials.mdx` lines 90-95 (that page has its own plan entry, plan lines
  1200-1258);
- the stale link in the adapter repository's `README.md` line 6, which is in another repository;
- the `package.yml` for the example, which is a code change (open question 3).

## Corrections ledger

No corrections from the user in this session.

## Sources

- Documentation plan: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93
  (lines cited are those of the saved text copy): template, lines 419-443; shared adapter entry, lines
  1023-1077; this entry, lines 1113-1149; credentials entry, lines 1200-1258.
- Existing 3.0 page: `docs/docs/integrations/msgraph.mdx` at `72e373027`.
- V2 page: `git show origin/main:docs/docs/adapters/msgraphsync.mdx` (511 lines; same section order as
  the 3.0 page).
- Adapter code: the adapter repository, `adapters/msgraphsync/`
  (`infrahub-sync-adapter.json`, `pyproject.toml`, `README.md`, `infrahub_sync_msgraphsync/adapter.py`).
- Example: `examples/msgraphsync_to_infrahub/` (`README.md`, `config.yml`, `schema.yml`).
- Sync code: `infrahub_sync/configuration/validation.py`, `infrahub_sync/configuration/models.py`.
- Neighbor pages: `docs/docs/integrations/managing-adapters.mdx` (lines 25-43, 77-206 and 377-411),
  `git-runtime.md` (lines 1-60), `credentials.mdx` (lines 70-120), `webex.mdx` (lines 1-60; headings of
  the rest), `ipfabric.mdx` and `slurpit.mdx` (headings only); `docs/docs/plan-and-apply/running-a-sync.mdx`
  lines 340-343.
- Plan open questions 9, 11 and 22 (plan lines 4141, 4143 and 4160).
- Model page: `docs/docs/deploy-manage/user-management/ldap/configure-ldap.mdx` in `opsmill/infrahub`.
- Comparable pages: https://docs.airbyte.com/integrations/sources/microsoft-entra-id and
  https://fivetran.com/docs/connectors/applications/microsoft-entra-id. The Meltano `tap-msgraph` page
  returned 404.

## Inbound links

`docs/sidebars.ts` line 46; `docs/docusaurus.config.ts` lines 124-125 (redirect);
`docs/docs/integrations/managing-adapters.mdx` lines 404 and 428; `docs/docs/deploy/install/compose-deployment.mdx`
line 611; `docs/docs/deploy/install/kubernetes.mdx` line 442; `examples/msgraphsync_to_infrahub/README.md`
line 6; the 2.1.0 release notes link to the V2 page on `main` and stay as they are.

## Open questions for the user

1. Which adapter source address, tag and directory does a reader install `msgraphsync` from? The page
   links `opsmill/infrahub-sync-adapters` on the branch `001-adapters-workspace` (`msgraph.mdx` line 9;
   examples `README.md` line 16); the local adapter repository's remote is a different repository, and
   `managing-adapters.mdx` line 86 names `https://github.com/opsmill/infrahub-sync-adapters`. Blocks the
   install step and every link to the adapter.
2. Accept 200 to 250 lines instead of the plan's 100 to 150 (plan line 1143), or cut troubleshooting to
   the five most common entries?
3. Will `examples/msgraphsync_to_infrahub/` get a `package.yml` before the release, so that the page can
   tell the reader to register it as it is (examples `README.md` lines 8-21)?
4. Will the 3.0 release list `msgraphsync` among the adapters a start of the Sync API installs
   (`managing-adapters.mdx` lines 82-94)? If yes, the requirements say "installed at start" instead of
   "an Adapter Manager installs it".
5. Other Microsoft clouds: should the page tell readers to leave `AZURE_AUTHORITY_HOST` and
   `AZURE_REGIONAL_AUTHORITY_NAME` unset, or describe them as the way to reach another Microsoft cloud?
   The adapter `README.md` lines 64-70 records this as an open decision, and `msgraph.mdx` line 157 says
   another cloud is not tested.
6. When a team uses the adapter: why do teams keep Entra ID users and groups in Infrahub? The sources give the scale of
   one team's sync but not the reason (plan line 1120). The outline's claim is a recommendation to
   confirm.
7. Has the adapter run against a real tenant in 3.0? `msgraph.mdx` line 45 says the unit tests ran
   against a mocked Graph only.
8. In which release, if any, can `msgraphsync` be a destination (plan line 1077)?
9. How does a 3.0 run show an error raised by the adapter's checks at start: is the prefix "Error
   initializing MsgraphsyncAdapter" (`msgraph.mdx` line 406) what the reader sees on the run's page and in
   `runs show`?
10. Should the page give any figure for large tenants? The plan's situation (plan line 1120) is one
    team's daily sync of about 11,000 groups and 1.3 million memberships, which did not finish in a V2
    test; whether a 3.0 sync completes at that size is not known (plan line 1149). The outline leaves the
    figure off the page.
11. Vocabulary: the existing page says "configuration package"; the plan replaces it with "sync
    configuration" (plan line 366; plan open question 1 waits for confirmation). The draft uses "sync
    configuration" unless told otherwise.

## Gate summaries

### Step 0: triage

- Kind of work: new feature docs. The page has a 3.0 version, but the plan entry calls for a page on a
  new template, and the sources are the code, the plan entry and a page that was itself written from the
  code. The brief classifies this case as new feature docs.
- What is missing: the reason a team keeps Entra ID data in Infrahub (open question 6). Without it the
  opening can say what the adapter reads but not when a team would want it.
- Route: Step 1, Step 2, Step 2.5 (the plan entry is an agreed outline), Step 2.7, Step 3.
- Pull requests: one, for this page (plan open question 22, plan line 4160: each page gets its own
  pull request).
- Repository: docs in `docs/`, Docusaurus sidebar `docs/sidebars.ts`, redirects in
  `docs/docusaurus.config.ts`, default branch `main`; this work branches from `72e373027` as the brief
  sets.

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
`02-workflow/step-0.5-detect-repo.md`

### Step 2: audit of the existing page

- `msgraph.mdx`, 530 lines, follows the V2 section order. It opens with packaging (an adapter project in
  another repository) instead of what the adapter reads. It keeps a vendor description (lines 22-33), a
  "Direct adapter use" section that 3.0 does not support (lines 131-147), the `auth` row (line 153), two
  adapter messages that a registered sync configuration never reaches (lines 69-71 and 165), a
  contributor detail (line 45) and branch links (lines 9, 19, 288). Its settings, membership and
  troubleshooting content match the code where checked.
- Not tutorial-shaped. "Running the example" is a four-step procedure, which stays numbered.
- Inbound links: listed under "Inbound links".
- Baseline build: not run. The brief limits this work to the outline and forbids changes to `.mdx`
  files, so Step 1's baseline build was skipped; it runs before drafting.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.5: check of the plan entry

- Placement matches the plan's section order (plan line 315). The navigation map's satellite rule puts
  Sync adapter pages in this repository.
- The entry is outdated in six places (see "Differences from the plan entry").
- No merge or split candidates: one adapter, one page.

Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`

### Step 2.7: comparable pages and facts

- Benchmarked: Airbyte and Fivetran Microsoft Entra ID connector pages; the Infrahub LDAP page as the
  model. Meltano returned 404.
- Proposals that can be sourced: network access in the requirements; deletes tied to the empty-page stop;
  registration findings in place of adapter messages; the `msgraphsync` row for `credentials.mdx`.
- Questions only the user can answer: open questions 1 to 11.
- Domain operations worked through under "Domain operations".

Brief items read for this gate: plan open questions (plan lines 4126-4165), `git-runtime.md` lines
1-60, `managing-adapters.mdx` lines 377-411. The Hivemind memory reads in the user's global
instructions were not run: the brief scopes the sources to the repository, the plan and the adapter code.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Step 3: outline

- Scope: rewrite on the template (recommended) or only fix the corrections in place. The rewrite is
  recommended because the opening today describes packaging, not what the adapter reads, and the plan
  requires the template for every adapter page.
- Placement: Integrations, `integrations/msgraph.mdx`, reference with short how-to sections.
- Pattern: one page.
- When a team uses the adapter: reasoned, not sourced; open question 6.
- Tutorial: none in scope.
- Pull request: one; three items left for other pull requests.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `01-principles/product-terminology.md`,
`03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `03-patterns/single-page-merge.md`.
Not read: `03-patterns/hub-and-spokes.md` and `03-patterns/hub-and-spoke-scope.md` (pattern not
recommended), `03-patterns/tutorial-extraction.md` and `01-principles/tutorial-shape-test.md` (no tutorial
in scope), `03-patterns/comparison-page.md` (not a comparison page), `03-patterns/section-wide-migration.md`
(not a reorganization).

## Decisions received for drafting (2026-12-09)

From the user, through the coordinator: install from `opsmill/infrahub-sync-adapters` `main` at
`ed49176` (adapter version 1.0.1), with a TODO comment on the tag; the page describes the source role
from the declaration; examples are redone later, so the page links the existing example with a TODO
comment; the opening's "when to use" paragraph stays short with a TODO comment for the product owner;
`MSGRAPH_*` and every other environment variable read outside a registered sync are removed; facts that
are not known stay out of the prose, as TODO comments; `credentials.mdx` is not changed.

Open questions 1, 3, 6 and 11 (sync configuration is used) are settled by these decisions. Open
questions 4, 5, 7, 8, 9 and 10 remain; 5 and 10 are TODO comments on the page; 9 is answered by dropping
the prefix sentence.

## Changes while drafting, against the outline

- Adapter code re-checked at `opsmill/infrahub-sync-adapters` `origin/main` (`ed49176`). `adapter.py` is
  identical to the copy the outline cited, except one docstring line (line 7), so every `adapter.py` line
  number in the outline holds. The declaration and `pyproject.toml` now say version 1.0.1.
- Install command: `adapters sources create opsmill --address https://github.com/opsmill/infrahub-sync-adapters --public`,
  then `adapters install --source opsmill --ref msgraphsync/v1.0.1 --directory adapters/msgraphsync`
  (`managing-adapters.mdx` lines 157-160 and 302-312; tag form from the adapter repository's root
  `README.md` line 85).
- Length: 304 lines, against the outline's 200 to 250. The example mapping was shortened by leaving out
  the destination block and most of the `IdentityServiceAccount` entry; the rest of the length is the
  troubleshooting section, kept as agreed.
- The access token troubleshooting entry no longer quotes the message, because the message names
  `MSGRAPH_*` variables (decision 4).
- `AZURE_AUTHORITY_HOST` and `AZURE_REGIONAL_AUTHORITY_NAME` stay, in Limits, as facts: the library reads
  them in a registered sync too, so decision 4 does not cover them. Whether other Microsoft clouds are
  supported is a TODO comment.
- The empty-body case has its own message ("returned an empty body"), so the page quotes only the
  shared ending of both messages (`adapter.py` lines 117, 614 and 826-828).
- Interfaces: the page shows the CLI only, as the sibling page `webex.mdx` does. The plan's tab rule for
  task pages (plan line 352) is not applied on an adapter reference page.

## Corrections ledger (drafting)

No wording corrections from the user. The decisions above are content decisions, recorded above.

## Gate summaries (drafting)

### Step 4: draft

The page is rewritten from the outline with the decisions applied. Checks file:
`dev/specs/docs/integrations-msgraph.checks.md`: 24 items rewritten and 8 verbs replaced during
drafting; the final walk lists 168 items (143 with a subject and a verb, 0 rewritten) and 122 distinct
non-technical verbs (0 replaced); naturalness read done. Absence questions: the page names the situation
(marked as a recommendation), each `##` section opens on what it is for, and a reader can decide whether
the adapter reads their records and what they must set up before the first sync.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
`01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
`01-principles/failure-modes.md`, `01-principles/checking-prose.md`

### Steps 5 to 8: sidebar, build, redirects, cross-references

- Step 5: no change; the page path is unchanged (`docs/sidebars.ts` line 46).
- Step 6: `pnpm install --frozen-lockfile` and `pnpm run build` in `docs/`: `[SUCCESS] Generated static
  files in "build"`, no broken link or anchor reported. `docs/build` deleted afterwards.
- Step 7: skipped. The repository has no `docs/redirects-pending/`; its redirects are in
  `docs/docusaurus.config.ts`, and the URL did not change.
- Step 8: no page or example links to an anchor of this page (`grep -rn 'msgraph\(\.mdx\)\?#' docs
  examples`: no match). The adapter repository's README link to the old path is out of scope.

Rules read since the last gate: `02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`,
`02-workflow/step-7-redirects.md`, `02-workflow/step-8-cross-reference.md`

### Step 9: pre-PR audit

- Factual pass, files re-opened: `adapter.py` at `ed49176` (lines 97-142, 225-300, 453-473, 554-626,
  806-830, 860-956, 993-1016, 1060-1090), the declaration, `pyproject.toml` and `README.md` at
  `ed49176`, `validation.py` (lines 262-306 and 460-547), `models.py` (lines 49-60 and 245-262),
  `loading.py` (lines 134-172), `tests/configuration/test_block_credential.py` (lines 171-195),
  `managing-adapters.mdx` (lines 157-160, 295-332, 404-409, 440-450), `credentials.mdx` (lines 105-116
  and 162). Not re-opened at this pass: the Microsoft facts on permissions and consent, carried from
  the earlier page. Corrected while auditing: the `auth` refusal, which happens at parse time with the
  message "contains credential settings beside a named credential", not with `undeclared-setting`
  (`models.py` lines 245-262; page line 57); the empty-body message (above); the retry wait (at
  least 1 second, below a limit starting at 5 seconds, `adapter.py` lines 806-820); the 401 cause
  ("audience of the token").
- Placement pass: `integrations/msgraph.mdx`, as agreed.
- Customer-data pass: no customer, prospect or personal name in the page, the outline, the checks file or
  the PR body (grep for the names in the plan entry, and a read). TODO comments name a role, not a person.
- Voice failure-mode pass and naturalness read: done with the walks; see the checks file.
- Terminology pass: "sync configuration" (plan line 366), "stored credential", "Adapter Manager",
  "Credential Manager", identifiers checked against the declaration and the code.
- Corrections ledger: no entries.
- Overview content check: the first two sentences say what the adapter reads; the situation is the
  marked recommendation; the Related list is annotated.
- Thin input: the "when to use" layer has no source; carried to the PR as an open question.

Rules read since the last gate: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
`02-workflow/step-9-pre-pr-audit.md`, `_checklist.md`

### Step 10: PR description

Written to `dev/specs/docs/integrations-msgraph.pr.md`. The repository has no PR template, so it uses
the skill's headings. No pull request is opened.

Rules read since the last gate: `02-workflow/step-10-pr-description.md`

### Step 11: lint

- `uv run rumdl check docs/docs/integrations/msgraph.mdx`: no issues.
- `vale docs/docs/integrations/msgraph.mdx` (Vale at `/opt/homebrew/bin/vale`): 0 errors, 4 `Infrahub.sentence-case`
  warnings, on headings with the proper nouns Entra ID, Microsoft Graph and HTTP; left as they are.
- Manual word check: no match.
- No changelog fragment: documentation-only change.
- Commit with explicit paths, without the `commit` skill, because the brief sets the commit command and
  forbids a push.

Rules read since the last gate: `02-workflow/step-11-lint-commit-push.md`

## Revision pass on `docs/page-integrations-msgraph` (2026-12-10)

Gate summary (all gates in one note; the user is not available). Kind of work: smaller update of an existing page. Adapter code re-checked at `opsmill/infrahub-sync-adapters` `origin/main` `24dc154`: the adapter files are unchanged since `ed49176`. Sync code checked: `validation.py` (role mismatch, inline credential value, missing adapter), `models.py` (credential settings beside a named credential), `deploy/install/adapters.mdx`, `reference/config.mdx` (write order). Microsoft facts checked on Microsoft Learn (advanced query index, `Member.Read.Hidden`).

Changes: front matter description; direction as a short section; `missing-adapter` at registration; schema requirement; adapter source link; example in the registered form (`format_version`, `configuration`); members are always read as advanced queries; `membership` applies to `member_of`; 404 for `member_of`; unverified claim about `GroupMember.Read.All` removed; link titles updated to the current page titles; the `ReferenceLink` component replaced by a plain link.

Rules read since the last gate: every file of the Required reads table for Start, Research, Plan, Draft, Build and Ship, except `03-patterns/decision-rules.md`, `single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `comparison-page.md`, `section-wide-migration.md` and `01-principles/tutorial-shape-test.md` (one adapter page, no tutorial, no comparison), `02-workflow/step-2.5-spec-review.md` (no recommendations doc given), `step-5-sidebar.md` and `step-7-redirects.md` (sidebar and URL unchanged). `03-patterns/overview-page-content.md` was read.
