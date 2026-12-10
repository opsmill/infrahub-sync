# Outline: the Infrahub adapter page

Page: `docs/docs/integrations/infrahub.mdx` (moved there by PR #476, commit `72e373027`).
Branch: `docs/outline-infrahub`. Status: outline only, for review before drafting. No `.mdx` file is changed.

Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
cited below as "plan line N" (line numbers of the text export of the plan).

Code references are to commit `72e373027` of this repository unless a line says otherwise.

## Decision summary

- **What is weak today.** The page holds accurate, code-backed facts, but in an order no other adapter page shares:
  it opens with "Name `infrahub` as the destination…" (line 11) and a vendor description of Infrahub (lines 14–17), keeps a
  section for running the adapter outside the service (lines 140–147) that 3.0 does not support (plan line 1067), lists
  about 20 Infrahub SDK environment variables in one paragraph (line 128), and states one claim about protection that the
  current Infrahub documentation contradicts (line 265, see item 6.3 below).
- **Scope options.**
  - Asked for by the plan entry (plan lines 1023–1077): rewrite the page on the nine-part adapter template (plan lines 419–443),
    keep the sections about where values came from and about permissions, add `parallel_read_kinds`. About 200–250 lines.
  - Fuller rework: the same, and also move the rules that apply to every mapping (relationship handling, destination key) to
    "Map fields, identifiers and relationships" and the schema loading to "Prepare the Infrahub schema", with links. This is
    what the plan's "Deliberately elsewhere" list already asks (plan lines 1066–1070), so it is not extra scope.
  - **Recommendation: the fuller rework, as one pull request for this page**, because the plan decided one pull request per page
    after the reorganization (plan line 4160, open question 22), and because the mapping rules on this page (lines 149–201) are
    the general rules that "Map fields, identifiers and relationships" will hold; keeping both copies means they will diverge.
- **Pattern.** One page, reference type with short how-to sections, on the adapter template (plan line 1025). Not a hub. The
  plan fixes the path as `integrations/<name>.mdx` (plan line 1025), so the page stays a single file, not
  `integrations/infrahub/overview.mdx` as the single-page-merge rule would suggest. Reason: all adapter pages share one path
  shape, decided in the plan.
- **What the research changed.** The Airbyte and dlt destination pages each have a section on the access the connecting
  account needs, with a recommendation to create a dedicated account, and a table of the write modes the destination supports.
  So the outline keeps the permissions table as its own section, adds a short "What the adapter writes" section (create and
  update, never delete), and keeps the advice to give each sync its own Infrahub account.

## Differences from the plan entry

1. Section order. The template is items 1–9 in a fixed order (plan line 431). The outline puts three Infrahub sections between
   Settings (item 6) and the example mapping (item 7): "Where each value came from" (7), "Permissions" (8) and "What the adapter
   writes" (9). Reason: they explain settings and access the reader needs before writing the destination block, and the
   example mapping and troubleshooting refer back to them. If the template order must hold, they move after item 9 with no
   change of content.
2. `parallel_read_kinds` is listed as deprecated with no effect, not added as a setting (plan line 1062; `capabilities.py`
   lines 162–172).
3. Two settings the plan entry does not name: `pagination_size` and `max_concurrent_execution`.
4. "Requirements" (template item 3) is about the container image; for this adapter it says nothing needs installing, with Q12.
5. A new section, "What the adapter writes" (section 9), from the comparable-docs research.
6. The protection claim of the current page is replaced by a link to the Infrahub documentation (Q3).

## Placement

- Section: Integrations (plan lines 313–315: "Connect the system they sync from: choose an adapter and store its credentials").
- Sidebar: already listed as `integrations/infrahub` in `docs/sidebars.ts` line 42. No sidebar change.
- Diátaxis quadrant: reference, with short how-to sections (plan line 1025).
- The Infrahub navigation map applies to `opsmill/infrahub` only (rule `04-infrahub/docs-navigation-map.md`, "Cross-repo
  placement"): how Sync uses Infrahub is canonical in this repository. No change is needed in `opsmill/infrahub`; the page links
  to two Infrahub pages (metadata and permissions) instead of repeating them.

## Page outline, section by section

The title stays "Infrahub adapter". The opening states what the adapter does and when a reader needs this page; it does not
start with a configuration instruction.

### 1. What the adapter reads and writes, and when to read this page (template item 1)

Why the section exists: every sync configuration names Infrahub as its destination, so every reader who writes one needs the
destination block. The reader decides from the first lines whether the page answers their question.

Facts it states:

1. The Infrahub adapter connects a sync to one Infrahub instance and one branch. As a destination it writes the nodes the plan
   lists; as a source it reads the mapped kinds of another Infrahub instance or branch.
   Source: `infrahub_sync/adapters/infrahub.adapter.json` (roles `source`, `destination`); `infrahub.py` lines 1038–1081.
2. Every sync in 3.0 writes to Infrahub: the Infrahub adapter is the only adapter with a destination schema reader, and
   validation reports `destination-schema-validation-unsupported` for any other destination.
   Source: `infrahub_sync/configuration/capabilities.py` lines 873–883; `infrahub_sync/configuration/schema_validation.py`
   lines 81 and 438–447; `examples/infrahub_to_peering-manager/config.yml` lines 2–4 (which says the worker refuses such a run).
   ⚠ Depends on plan open question 25 (other destinations): see open question Q1.
3. When the reader opens this page: to write the destination block of a sync configuration, to choose the Infrahub account
   and token the sync uses, to record who owns the synced values, or to find why a plan or an apply was refused by Infrahub.
   \[CLAUDE RECOMMENDED – based on the plan's reader and situation for adapter pages, plan lines 1027–1029, and the sections of
   the current page\]. No source states the situation for the Infrahub adapter specifically.

Removed: the paragraph "What is Infrahub?" (lines 13–17), a product description, as the plan asks for every adapter page
(plan line 1075).

### 2. Direction (template item 2)

Facts it states:

1. Destination: yes. Source: yes. Registration refuses any other role.
   Source: `infrahub.adapter.json` `roles`; plan line 434.
2. With Infrahub as the source, the destination is another Infrahub instance or another branch, because no other destination is
   accepted (fact 1.2). One sync configuration syncs in one direction (current page line 30).
3. As a source, the adapter writes no lineage: only the destination parses `source`, `owner` and `protect`.
   Source: `infrahub.py` lines 1068–1078.
4. ⚠ When Infrahub is the source, the adapter reads the kind named in each `schema_mapping` entry's `name`, which is also the
   destination kind (`infrahub.py` lines 1339–1343 and 1381). The code read does not show what the `mapping` key does for an
   Infrahub source, or whether the two kind names must match. Open question Q4.

### 3. Requirements (template item 3)

Facts it states:

1. Nothing to install. The adapter is part of Infrahub Sync: a sync uses the adapter of the Infrahub Sync release that runs it,
   and `adapters list` shows no version of it. An install of an adapter named `infrahub` is refused with
   `adapter-name-reserved`.
   Source: current page line 23; `infrahub_sync/cli_adapters.py` lines 92–94 and 559; `infrahub_sync/service/adapter_bootstrap.py`
   lines 229–233. ⚠ The same code comment says "The cut-over of the Infrahub adapter (T283) removes this guard", so the adapter may
   move out of Infrahub Sync and be installed like the others. Open question Q12.
2. It uses the Infrahub SDK, a dependency of Infrahub Sync (`pyproject.toml` line 17: `infrahub-sdk>=1.18,<2`; locked at
   1.24.0 in `uv.lock` line 908).
3. The Infrahub versions it was measured against. ⚠ The current page says 1.11.9 (lines 242–243, 263, 290, 298); the platforms
   page says 1.10.6 (`docs/docs/deploy/install/platforms-and-limits.mdx` line 30). Which is correct is not known (plan line 1073).
   Open question Q2.
4. The Infrahub account and token the sync uses, with a link to "Permissions of the Infrahub account" (section 8).

### 4. The stored credential (template item 4)

Facts it states:

1. The credential holds one field, `token`: an Infrahub API token.
   Source: `infrahub.adapter.json` `credential_fields.fixed.token`.
2. The destination block names it with `credential:`; `token` is never written in `settings`. The worker gets the token from the
   Sync API for each run and reads no token from its environment.
   Source: current page line 137; plan lines 1208–1229.
3. One account for each sync: the Infrahub account behind the token is recorded as the source of every value the sync writes, so
   a sync that uses an administrator token records the administrator, and two syncs that share a token cannot be told apart.
   Source: current page lines 215–218; `infrahub.py` lines 1142–1143.
4. Create, change and delete the credential: link to "Store source credentials" (`integrations/credentials.mdx`). No commands
   repeated here (plan line 1013).

### 5. Example sync configuration (template item 5)

Facts it states:

1. One complete destination block in the 3.0 format, taken from the NetBox example, with the optional settings shown commented:
   `format_version: 1`, `destination.name: infrahub`, `credential: infrahub-token`, `settings.url`, and `branch`.
   Source: `examples/netbox_to_infrahub/package.yml` lines 42–46; current page lines 39–63.
2. Link to the full example in the repository: `examples/netbox_to_infrahub/package.yml`.
3. A second, short block for Infrahub as the source (current page lines 68–84). ⚠ No 3.0 example in `examples/` uses Infrahub as
   the source and Infrahub as the destination; `examples/infrahub_to_peering-manager/config.yml` is a V2 file whose destination
   is refused. Open question Q5.
4. To change the URL or the branch, the reader registers a new version of the sync configuration (current page line 138).

### 6. Settings (template item 6)

One table: setting, type, default, what it changes. The section text explains only the settings that need a decision.

| Setting | Default | Source |
| --- | --- | --- |
| `url` | required | `infrahub.py` lines 85–95, 1056–1058 |
| `branch` | the `--branch` option, then `main` | `infrahub.py` lines 95, 1061; current page line 126 |
| `verify_ssl` | `true` | `infrahub.py` lines 112–114; current page line 128 |
| `source` | the import account | `infrahub.py` lines 1142–1145 |
| `owner` | none | `infrahub.py` lines 1146–1152 |
| `protect` | `false` | `infrahub.py` lines 2108–2110 |
| `pagination_size` | 500 | `capabilities.py` lines 157–159; `infrahub.py` lines 122–144 |
| `max_concurrent_execution` | 5 (the SDK default) | `infrahub.py` lines 141–143, 80–82 |
| `parallel_read_kinds` | none; deprecated, no effect | `capabilities.py` lines 162–172; `infrahub.py` line 1066 |

Text under the table:

1. **Branch.** A `branch` in the sync configuration takes precedence over `--branch` on `plan`, `sync` and `apply`; `main` is used
   when neither is set. `INFRAHUB_DEFAULT_BRANCH` does not change this. The branch must exist in Infrahub.
   Source: `infrahub.py` lines 95, 110, 1061; current page line 126.
2. **Page size and parallel reads.** What a larger page and more parallel pages do to the number of requests and the load on
   Infrahub; that an Infrahub source and an Infrahub destination each send up to `max_concurrent_execution` requests at once;
   `max_concurrent_execution: 1` reads pages one after another; a setting takes precedence over `INFRAHUB_PAGINATION_SIZE` and
   `INFRAHUB_MAX_CONCURRENT_EXECUTION` on the worker. Registration refuses a value that is not an integer of at least 1, with
   `invalid-pagination-size` or `invalid-max-concurrent-execution`.
   Source: current page lines 103–121; `capabilities.py` lines 175–223; `infrahub.py` lines 122–144, 1386–1407.
   ⚠ Current page line 115 says "a plan reads the source and the destination at the same time". The plan records that this is
   not known (plan line 4151, open question 19). Open question Q6.
3. **`parallel_read_kinds`.** Deprecated: a valid list still registers and has no effect; remove it. It applies only to the
   destination (`invalid-parallel-read-kinds` otherwise).
   Source: `capabilities.py` lines 162–172, 205–216.
   **Difference from the plan:** plan line 1062 asks to "add the `parallel_read_kinds` setting". The code makes it a no-op, so the
   page lists it as deprecated, not as a setting to use.
4. **TLS.** `verify_ssl: false` turns off certificate checks; to trust a private certificate authority, link to
   `docs/docs/deploy/install/private-ca.mdx` (current page lines 357–361).
5. **Timeout.** The adapter sets a 60-second request timeout; `INFRAHUB_TIMEOUT` does not replace it.
   Source: `infrahub.py` line 107; current page line 128.
6. **The URL and the token in a registered sync configuration are not replaced by environment variables** (`INFRAHUB_ADDRESS`,
   `INFRAHUB_API_TOKEN` and the others).
   Source: `infrahub.py` lines 116–118; current page lines 128, 136.
7. **What validation refuses.** A setting outside this table is refused; a block that names a credential its method does not need
   is reported with `credential-not-used` (the Infrahub adapter always needs its `token`, so this applies only to a mistaken
   block). Source: plan line 1063; `infrahub_sync/configuration/validation.py` line 67; `infrahub.adapter.json`
   `allowed_settings`.
8. **Incremental extraction.** The declaration sets `incremental_extraction: true` and the adapter has a timestamp cursor
   (`infrahub.py` lines 1260–1305), but every `plan` and `sync` of the service extracts in full
   (`docs/docs/reference/incremental-extraction.mdx` lines 14–26). The page says nothing about it, as plan line 393 moves that
   reference page to the contributor documentation.

Removed:

- The list of about 20 other Infrahub SDK variables (line 128). ⚠ Open question Q7: does it move to "Service settings", or go?
- "Direct adapter use" (lines 140–147): 3.0 does not support running an adapter outside the service (plan line 1067, open
  question 11 answered "removed").

### 7. Where each value came from: source, owner, protection (kept, plan line 1062)

Why the section exists: Infrahub records a source, an owner and a protection flag on every attribute and relationship edge, and
these three settings decide what a sync records. A team that has Infrahub as the system of record for some data needs to see which
values a sync wrote, and who answers for them.

Facts it states, in order:

1. Infrahub records a source, an owner and a protection flag on each attribute and relationship edge; link to the Infrahub page
   "Data lineage and metadata" (`opsmill/infrahub` `docs/docs/objects/metadata.mdx`) for what each means.
2. The import account: the Infrahub account behind the token, read at the start of each plan and each apply. It is the source of
   every value when no `source` is named. Apply refuses a saved plan made with another account, and names both accounts; it also
   refuses a plan that records no account.
   Source: `infrahub.py` lines 837–878, 1114–1166; current page lines 207–213.
3. Naming a `source` or an `owner`: by `kind` and `name`; the kind must be `CoreAccount`, `CoreAccountGroup`, `CoreRepository` or
   `CoreReadOnlyRepository`; registration refuses a bare name or another kind (`invalid-lineage-setting`); a named node that does
   not exist stops the plan before the source is read, and apply checks again before its first write; no fallback.
   Source: `infrahub_sync/configuration/infrahub_lineage.py` lines 26, 30; `infrahub.py` lines 1216–1258.
   One line for teams coming from V2: V2 recorded a `CoreAccount` named after the source adapter as source and owner, and read a
   bare `source` or `owner` name as a `CoreAccountGroup` (`origin/main:docs/docs/adapters/infrahub.mdx` lines 163–190); 3.0
   refuses the bare name. Link to "Move from V2 to V3" for the conversion.
4. The four kinds are not tied to a branch, so a rename or deletion on any branch applies to every branch; a lookup by an earlier
   name on an older branch can still find a renamed node.
   Source: current page lines 242–243 (measured on Infrahub 1.11.9; no code reference). ⚠ Keep with the version it was measured on.
5. Owner: no default; set only on values the sync creates and on relationship edges it adds; an update keeps the owner a value
   already has; `runs plan` shows "The owner setting applies only to values this run creates." To change the owner of existing
   data, change it in Infrahub.
   Source: `infrahub.py` lines 2111–2131; current page lines 249–255.
6. Protection: off by default; on marks every value the sync creates or changes; off sends no flag, so an earlier flag stays.
   Source: `infrahub.py` lines 2108–2110; current page lines 259–263.
   ⚠ **Possible version difference:** current page line 265 says the Infrahub 1.10.6 web interface disables the edit field of a
   protected value for accounts other than its owner. The Infrahub documentation in a local checkout of `opsmill/infrahub`
   (commit `52a00dea28`, no release named) says no server-side check reads the flag and the edit form does not use it
   (`docs/docs/objects/metadata.mdx` lines 21 and 29–33). The two may describe different Infrahub versions. The outline proposes
   to link the Infrahub page instead of stating either behavior; open question Q3.
7. Values written by an earlier release keep their owner and flag; the next write records the current source.
   Source: current page lines 269–272.
8. Relationship edges allocated from a resource pool carry no source, owner or flag from the sync.
   Source: `infrahub.py` lines 2625–2638; current page line 276.
9. Who last changed a value: `runs plan --detail` shows the account and time for each field an update changes; Infrahub records it
   from 1.7.0; `not recorded` when Infrahub holds no record; the plan only displays it.
   Source: `infrahub.py` lines 911–931, 1168–1206; current page lines 280–291.
   ⚠ Lines 292–294 (the `last_changes.jsonl` checks and the incremental read) describe plan files and a feature the service does
   not use (plan line 393). Open question Q8.

### 8. Permissions of the Infrahub account (kept, plan line 1062)

Why the section exists: an administrator gives the sync account only what it needs, and finds which permission is missing when
Infrahub refuses a request.

Facts it states:

1. The permissions table from the current page (lines 300–306): global `edit_default_branch` for the default branch; object `view`,
   `create` and `update` on the mapped kinds, the peer kinds, and the kind of a named `source` or `owner`; with the decision for the
   default branch and for other branches. Create and update both need `create` and `update`, because each write is an upsert
   (`infrahub.py` lines 1960–1971, 2163).
2. The account needs no permission to delete, because apply does not delete (`infrahub.py` lines 1996–2002;
   `infrahub.adapter.json` `destination_write_operations`), nor to read its own account, the version or the schema
   (current page lines 316–322; `infrahub.py` lines 890–894).
3. Reads with the SDK's default field selection reach unmapped cardinality-one peers, which need `view` too, including each kind
   that uses a peer generic (current page line 308).
4. When Infrahub refuses a request with HTTP 403, the run names the permission; a refused token is reported as a token problem;
   `runs results` shows `cause` and `infrahub_error` (current page line 324).
5. The permissions a scheduled sync needs to open a Proposed Change: link to "Review changes in a Proposed Change"
   (plan line 1764), not repeated.
6. ⚠ Measured on Infrahub 1.11.9 with no code reference (current page line 298). Whether an account limited to these
   permissions works is not known for the Proposed Change case (plan line 1789).

### 9. What the adapter writes (new, from the comparable-docs research)

Facts it states:

1. The adapter creates and updates nodes, as one upsert per planned operation. It never deletes: a planned delete is listed in
   the plan and skipped at apply.
   Source: `infrahub.adapter.json` `destination_write_operations: ["create", "update"]`; `infrahub.py` lines 1947–2002.
2. Each node is found by a key: its human-friendly ID or a uniqueness constraint, all of whose fields are in `identifiers`; a value
   Infrahub allocates or computes cannot be part of it; the plan refuses a kind without such a key. Link to
   `docs/docs/reference/schema-mapping.mdx#destination-key-for-infrahub-writes` (current page line 201).
3. Nodes Infrahub creates itself in a branch (the `default` `IpamNamespace`) are not deleted from the plan.
   Source: `infrahub.py` lines 153–169. ⚠ Check with the product owner whether this belongs on the page.

### 10. Example mapping (template item 7)

Facts it states: one short mapping that writes two Infrahub kinds, `InfraDevice` and `InfraInterface`, with a relationship through
`reference`, as on the current page (lines 155–177). The source-side field names come from the source adapter, so the example
links to the NetBox page for the full mapping.

Moved: "Relationship handling" (lines 179–197) to "Map fields, identifiers and relationships" (plan line 1069).

### 11. Limits (template item 8)

1. No deletes (section 9).
2. Only Infrahub can be a destination (fact 1.2, depends on Q1).
3. A plan reads every node of each mapped kind, on both sides (current page line 105).
4. The tested Infrahub version (Q2).

### 12. Troubleshooting (template item 9)

Kept from the current page, each with the message the reader sees and what to check:

1. The token is refused: check the stored credential with `credentials show`, replace the value with `credentials set`; check the
   `url` with `configs show` (lines 330–332).
2. A kind, attribute or relationship is missing from the branch schema: link to "Prepare the Infrahub schema"
   (`mapping/prepare-the-schema.mdx`, planned, plan lines 1314–1362) instead of the current anchor in `integrations/overview.mdx`.
3. `no complete writable destination convergence identity` (lines 342–343).
4. A peer cannot be found: each referenced kind needs its own mapping entry; a peer whose identity cannot be resolved stops the
   plan (lines 32, 347–349; `infrahub.py` lines 497–684).
5. The branch does not exist (lines 353–354).
6. A named `source` or `owner` does not exist (section 7.3).
7. Apply refuses a plan made with another import account (section 7.2).
8. HTTP 403 (section 8.4).
9. Certificate errors (lines 360–361).

Output examples only in this section (plan line 1071).

## Adjacent choices and links

- "Prepare the Infrahub schema" (`mapping/prepare-the-schema.mdx`): loading the schema the mapping writes to. Not repeated here
  (plan lines 1314–1362).
- "Review changes in a Proposed Change" (`plan-and-apply/proposed-change.mdx`): how a scheduled sync writes to a review branch,
  and the permissions for it. Not repeated here (plan lines 1731–1794).
- "Store source credentials" (`integrations/credentials.mdx`).
- "Map fields, identifiers and relationships": the rules for every mapping.
- The Infrahub documentation: "Data lineage and metadata" (`objects/metadata.mdx`) and permissions.

## Deliberately elsewhere

- Loading a schema with `infrahubctl`: "Prepare the Infrahub schema".
- Branch review and Proposed Changes: "Review changes in a Proposed Change".
- Running the adapter outside the service: removed (plan line 1067).
- Rules for every mapping: "Map fields, identifiers and relationships".
- The list of every worker environment variable: "Service settings" (Q7).

## Length

About 200–250 lines (plan line 1071 says the Infrahub page is longer than 80–150 because of sections 7 and 8). Today 361 lines.

## Why-layer

- Sourced: every sync writes to Infrahub (fact 1.2); one account per sync, so values can be traced (fact 4.3, current page lines
  215–218).
- Reasoned, to confirm: the list of moments a reader opens the page (fact 1.3), and the reason for section 7 ("a team needs to see
  which values a sync wrote, and who answers for them"). \[CLAUDE RECOMMENDED – based on the current page's lineage section and
  the Infrahub metadata page\].

## Adjacent Infrahub mechanism a reader may confuse

Infrahub as a source, to copy data between two Infrahub instances or branches, against an Infrahub branch merge or Infrahub's own
object loading (`infrahubctl object load`). No source says when to sync Infrahub to Infrahub instead of merging a branch. Open
question Q9; the page does not settle it until answered.

## Comparable docs read

- Airbyte Postgres destination (https://docs.airbyte.com/integrations/destinations/postgres): sections "Prerequisites",
  "Permissions" (what the connecting user needs, with a recommendation for a dedicated user), "Supported sync modes" (a table),
  "Naming limitations", "Vendor-Specific Connector Limitations", a config fields reference.
- dlt Postgres destination (https://dlthub.com/docs/dlt-ecosystem/destinations/postgres): "Setup guide" (create a user, credentials),
  a capabilities table, "Write disposition", "Data types".
- The plan's model page: `opsmill/infrahub` `docs/docs/deploy-manage/user-management/ldap/configure-ldap.mdx` (210 lines):
  prerequisites, connection, service account, mapping, validation, troubleshooting, related resources.

What the outline takes from them: a permissions section with a dedicated-account recommendation (section 8, fact 4.3), and a
statement of the write operations supported (section 9). Not taken: changelog and data-type tables, which have no Sync equivalent.

## Open questions for the user

- **Q1.** Does 3.0 allow any destination other than Infrahub? If yes, facts 1.2, 2.2 and 11.2 change. Raised by plan line 1077 and
  plan line 4166 (open question 25); code at `capabilities.py` lines 873–883 shows only Infrahub today.
- **Q2.** Which Infrahub version is the measured one: 1.11.9 (current page lines 242, 263, 298) or 1.10.6
  (`platforms-and-limits.mdx` line 30)? Plan line 1073.
- **Q3.** Drop the claim that the Infrahub web interface disables the edit field of a protected value (current page line 265),
  which the Infrahub documentation in a local checkout describes differently (`metadata.mdx` lines 29–33), possibly for a later Infrahub version? Section 7.6.
- **Q4.** When Infrahub is the source, does the `mapping` key of a `schema_mapping` entry choose the source kind, or must the source
  and destination kinds have the same name? `infrahub.py` lines 1339–1381.
- **Q5.** Is there, or will there be, a 3.0 example with Infrahub as the source? None in `examples/`; plan line 1074.
- **Q6.** Does a plan read the source and the destination at the same time (current page line 115)? Plan line 4151 (open
  question 19) says it is not known.
- **Q7.** Where does the list of Infrahub SDK variables of the worker go (current page line 128): "Service settings", or removed?
- **Q8.** Keep the `last_changes.jsonl` checks and the incremental-read sentence (current page lines 292–294), or move them to the
  contributor documentation as plan line 393 does for incremental extraction?
- **Q9.** When does a team sync Infrahub to Infrahub instead of merging a branch? No source says.
- **Q10.** Does the page say that Infrahub-created nodes such as the `default` `IpamNamespace` are not deleted (section 9.3)?
- **Q11.** Sequencing: "Prepare the Infrahub schema", "Review changes in a Proposed Change" and "Map fields, identifiers and
  relationships" do not exist yet at `72e373027`, and the recommended scope moves "Relationship handling" to the last one. Draft
  this page after them, or link the current pages (`integrations/overview.mdx#load-an-example-schema-into-infrahub`,
  `automated-syncs/orchestration.mdx`, `reference/schema-mapping.mdx`) and keep the relationship rules here for now?
- **Q12.** Will the Infrahub adapter stay part of Infrahub Sync in 3.0, or move to the adapter repository and be installed from
  Git like the others? `adapter_bootstrap.py` lines 229–233 name a planned "cut-over of the Infrahub adapter (T283)". Section 3
  depends on the answer.

## Corrections ledger

No corrections from the user in this session. Decisions recorded in the plan that apply as rules:

- The opening is checked for altitude, not for its first word (plan line 544).
- A statement reasoned from the sources starts with a \[CLAUDE RECOMMENDED\] label (plan line 496).
- "Sync configuration" replaces "configuration package"; "run" only for the Runs page, `runs` commands and `/runs` routes
  (plan lines 360–366). The current page uses "package" and "import" throughout; the draft replaces both.

## Source mapping

| Section | Sources to reopen while drafting |
| --- | --- |
| 1, 2 | `infrahub_sync/adapters/infrahub.adapter.json`; `infrahub.py` 1038–1081, 1339–1381; `capabilities.py` 873–883; plan 419–443, 1023–1037 |
| 3 | current page 21–23; `cli_adapters.py` 92–94, 559; `pyproject.toml` 17; `uv.lock` 908 |
| 4 | `infrahub.adapter.json`; current page 137, 215–218; plan 1200–1258 |
| 5 | `examples/netbox_to_infrahub/package.yml` 42–56; current page 36–87 |
| 6 | `infrahub.py` 85–144, 1056–1066, 1386–1407; `capabilities.py` 157–223; current page 89–138 |
| 7 | `infrahub.py` 778–1001, 1114–1258, 2106–2131, 2316–2345, 2625–2638; `infrahub_lineage.py`; current page 203–294; `opsmill/infrahub` `docs/docs/objects/metadata.mdx` |
| 8 | current page 296–324; `infrahub.py` 1947–2002; plan 1764, 1789 |
| 9 | `infrahub.py` 153–169, 1947–2002; `reference/schema-mapping.mdx` 155 |
| 10, 11, 12 | current page 149–201, 326–361; plan 1314–1362 |

## Gate summaries

### Step 0, triage

- Kind of work: new feature docs. The page exists, but the plan entry rewrites it on a new template and the only sources are the
  code and the plan entry, which the brief counts as new feature docs.
- Route: Step 1 → 2 → 2.5 (the plan is an approved structural outline) → 2.7 → 3.
- What is missing: a source for when a team uses Infrahub as a source (Q9), and for the reader situation specific to this adapter
  (fact 1.3, reasoned).
- Pull requests: one for this page (plan line 4160).

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
`02-workflow/step-0.5-detect-repo.md`.

### Step 0.5 and Step 1

Repository `opsmill/infrahub-sync`; docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`; branch `docs/outline-infrahub`
created from `72e373027` as the brief asks. No baseline build was run: the brief stops before any `.mdx` change, so the build is
left to the drafting phase.

### Step 2, audit

The current page, 361 lines, read in full. Findings per section: opening is a configuration instruction (line 11); vendor
description (14–17); requirements accurate (21–23); direction accurate (25–32); configuration examples in the 3.0 format (36–87);
settings table accurate, with one paragraph of about 20 SDK variables (128); "Direct adapter use" no longer supported (140–147);
mapping rules that belong on the general mapping page (149–201); lineage section accurate and code-backed, with one claim
contradicted by Infrahub documentation (265); permissions accurate, measured on 1.11.9 (296–324); troubleshooting links to an
anchor that the plan moves (337). Not tutorial-shaped. Inbound links from 10 pages: `mapping/write-a-configuration.mdx`,
`deploy/install/platforms-and-limits.mdx`, `integrations/nautobot.mdx`, `integrations/overview.mdx`, `integrations/netbox.mdx`,
`readme.mdx`, `automate/ai-agent.mdx`, `guides/migrate-from-netbox-nautobot.mdx`, `guides/netbox-nautobot-side-by-side.mdx`,
`get-started/demo.mdx`. The URL does not change, so they keep working; anchors that move (`#lineage-tracking`) need checking at
Step 8. V2 page (`origin/main:docs/docs/adapters/infrahub.mdx`, 232 lines) read by headings: nothing in it is missing from the
current page except V2 environment-variable credentials and `generate`, which are not 3.0 behavior. Its requirements, direction
and lineage sections (lines 15–30 and 150–200) were read in full: the V2 lineage defaults differ from 3.0 (section 7.3 adds one
line for teams coming from V2).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`,
`02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`,
`01-principles/corrections-ledger.md`, `02-workflow/step-2.5-spec-review.md`.

### Step 2.5, plan entry review

- Placement in Integrations matches the plan (plan lines 313–315) and the sidebar.
- Differences found: `parallel_read_kinds` is deprecated in code, not a setting to add (section 6.3); two settings
  (`pagination_size`, `max_concurrent_execution`) are not named in the plan entry; the template's "Requirements" item is about the
  container image, which does not apply to an adapter built into Infrahub Sync; the plan's template has no item for "what the
  adapter writes", which a destination page needs (section 9).
- No missing pages; the entry is one page.

Rules read since the last gate: none.

### Step 2.7, comparable docs and code accuracy

- (a) Benchmarked: Airbyte and dlt Postgres destination pages, and the LDAP model page in the Infrahub documentation.
- (b) Sourceable proposals: a permissions section with a dedicated-account recommendation; a "What the adapter writes" section;
  replacing the protection claim with a link to the Infrahub metadata page.
- (c) Questions: Q1 to Q12.
- Domain operations of the adapter, built from the code since the domain is not in the lifecycle table: register (validation of
  settings), plan (read import account, read lineage nodes, read version, read every mapped kind), apply (check import account,
  check lineage nodes, upsert create and update, skip delete), branch review for schedules (`infrahub.py` lines 98–104). Each
  operation is covered or linked.

Rules read since the last gate: none.

### Step 3, outline

This file. Decisions to approve one by one: scope (fuller rework), placement (Integrations, unchanged path), pattern (single
reference page on the adapter template), the why-layer (sourced and reasoned claims listed above), no tutorial, one pull request.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
`01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
`03-patterns/single-page-merge.md`. Not read: `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`,
`03-patterns/tutorial-extraction.md` and `01-principles/tutorial-shape-test.md`, because the recommended pattern is a single page
and no tutorial is in scope; `03-patterns/comparison-page.md`, because the page is not a "which of these do I use" page.

## Checks file

Not produced at this phase. The subject and verb walks of `01-principles/checking-prose.md` run on the drafted page at Step 4.

## Drafting round (2026-12-09)

Decisions received from the coordinator, applied without reopening them: describe what the Infrahub adapter does and do not say
it is the only possible destination (Peering Manager is planned, spec 036); Requirements says nothing needs installing, with a
TODO for the move to the adapter repository (spec 031); link the current pages for the three planned pages, with TODO comments;
no tested Infrahub version in the prose, TODO comments instead.

Changes against this outline made while drafting:

- Section 1.2 ("every sync in 3.0 writes to Infrahub") dropped, by the decision above.
- Section 7.4: the branch-agnostic statement kept without a version, with a TODO; the rename case left out until the version is settled.
- Section 7.9: the output example of `runs plan --detail` dropped (plan line 1071: output only in troubleshooting).
- Section 6.7: `undeclared-setting` and `inline-credential-value` added from `validation.py` lines 264–305.
- Section 8: the paragraph about the SDK's default field selection shortened to the generic-peer rule and its example.
- The link to the credentials page uses its current title, "Manage stored credentials".

### Step 9, pre-PR audit

- Factual pass: each claim re-checked against `infrahub.py`, `infrahub.adapter.json`, `capabilities.py`, `validation.py`,
  `schema_validation.py` and the previous page. Fixed during the pass: "Every read … is now parallel" was true only when
  `max_concurrent_execution` is above 1 (`infrahub.py` lines 1386–1389); rewritten. The credential sentence named only the
  destination block; it now covers the source block too (`infrahub.adapter.json` `credential_fields`).
- Placement pass: path and sidebar entry unchanged, as agreed.
- Customer-data pass: no customer names, people, real hosts or addresses; `example.com` hosts only. The previous page's
  `updated_by=Alice` example is removed.
- Voice pass: three layers of `checking-prose.md`. Subject walk 139 sentences, 16 rewritten; verb walk 41 verbs, 8 replaced
  (`dev/specs/docs/integrations-infrahub.checks.md`). Naturalness read done continuously; sections open in different ways
  (definition, rule, table, instruction).
- Terminology pass: "sync configuration" in place of "package" in prose; "Proposed Change" capitalized; identifiers checked against
  the code.
- Corrections ledger: no user corrections; the plan's vocabulary decisions applied ("package" and "import" as a noun removed from
  prose, "import account" kept because the product's messages use it, `infrahub.py` lines 845–877).
- Overview content and thin input: the page states what the adapter does and when to read it; the situation is reasoned and
  listed as an open question in the PR body.

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`,
`01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`,
`02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `02-workflow/step-5-sidebar.md`,
`02-workflow/step-7-redirects.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
`02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
Not read: `rules/_checklist.md`, an index of the files above.

## Revision round (2026-12-10), branch `docs/page-integrations-infrahub`

Gates written for the file because the user is not available. Kind of work: update to an existing page against its plan entry
(the page exists and the outline above was approved earlier). Pull requests: none from this branch; the coordinator merges.

- Step 2 audit: the page (288 lines) read in full. Weak points found: the second paragraph began "Read this page when" (a
  reference to the page, not a statement); three links pointed at pages that now exist (`mapping/map-data.mdx`,
  `mapping/prepare-the-schema.mdx`, `plan-and-apply/proposed-change.mdx`) with TODO(Q11) comments; one sentence described pool
  edges that no V3 write path allocates (`clear_lineage_on_pool_edges` docstring); `adapters list` clause had no source;
  `parallel_read_kinds` sentence was wider than the code (`capabilities.py` lines 161-171, 211-227); no front matter description.
- Step 2.5/2.7: Q11 resolved by the pages that now exist. Still open and already in Notion: Q2, Q3, Q4, Q6, Q12, Q13. Not in
  Notion: Q5, Q7 (`dev/specs/docs/integrations-infrahub.questions.md`). Peering Manager as a destination (#479) is already on the
  page and links to `peering-manager.mdx#write-to-peering-manager`, which exists. The Infrahub adapter is not yet in
  `opsmill/infrahub-sync-adapters` (`git ls-tree origin/main`), so TODO(spec 031) stays.
- Step 3: scope unchanged from the approved fuller rework; this round only corrects the items above.
- Step 9: each claim re-checked against `infrahub.py` (settings, lineage, import account, upsert, owner on creates, 60 s timeout),
  `capabilities.py`, `validation.py` (all 11 finding codes found by grep), `service.py`/`schedule_admission.py`
  (`destination-has-no-branches`), `runtime.py` (`destination_has_branches`), `credentials.py` (no environment fallback in a
  registered context). Terminology, customer-data (only `example.com`) and corrections-ledger passes: nothing found.

Rules read since the last gate: all files in the required-reads table for Start, Research, Plan, Draft, Build (`step-6`, `step-8`)
and Ship, plus `02-workflow/step-2.5-spec-review.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
`03-patterns/single-page-merge.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change),
`hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `tutorial-shape-test.md`, `comparison-page.md`,
`section-wide-migration.md`, `_checklist.md` (single page, no tutorial, no comparison).

### Step 10, PR description

Written to `dev/specs/docs/integrations-infrahub.pr.md`. This repository has no PR template, so the skill's example headings are
used. No pull request opened.

Rules read since the last gate: none.
