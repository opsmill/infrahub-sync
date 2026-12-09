# Outline: IP Fabric adapter page

Status: outline for review. Nothing is drafted. The page is `docs/docs/integrations/ipfabric.mdx`.

## Decision

The IP Fabric page at commit `72e373027` describes how to install the adapter, but four parts of it are
weak or wrong:

- it opens with the vendor's description of IP Fabric instead of what the adapter reads;
- its mapping example names `TemplateDeviceType`, which the example schema does not define;
- it links to a V2 `config.yml` file that holds an inline token and that registration refuses;
- it says nothing about the limits a reader meets in the code: IP Fabric 8 only, the latest snapshot
  only, a fixed timeout, and list-valued references that are left empty.

Scope options:

- **Rewrite on the adapter template (recommended).** One page of about 110 to 150 lines, in the nine
  sections of the plan's template ([plan, "Use one template for every adapter page"][plan], lines
  419–443). This fixes all four problems above. The reason: the plan entry for this page is marked
  `[rewrite]`, and the guide "Build inventory from IP Fabric or Slurp'it" links to this page for the
  adapter settings and credential fields ([plan][plan], lines 2595–2596), so those must be complete here.
- **Correct the facts only.** About 20 changed lines: fix the device type kind, the example link and
  the requirements. The page keeps the vendor description, has no limits or troubleshooting section,
  and does not follow the template that the other eight adapter pages will follow.

Pattern: single page, reference with short how-to sections. Placement does not change. One pull
request, for this page only ([plan][plan], open question 22: "each page gets its own pull request").

## Gate summaries

### Triage

- Kind of work: **new feature docs**, although a page exists. The plan marks the page `[rewrite]`,
  and the brief says a page whose sources are code and a plan entry counts as new feature docs.
  The 3.0 adapter is a separately installed project (`adapters/ipfabricsync/` in the adapter
  repository, commit `68f8c6c`), so no existing page establishes its 3.0 behavior.
- What I have: the plan entry ([plan][plan], lines 1022–1077), the template (lines 419–443), the guide
  entry (lines 2559–2604), the current page, the V2 page, the adapter code and tests, the
  `ipfabric` 8.2.0 SDK in the adapter's lock, and the 3.0 install pages.
- What is missing:
    - why a team would choose this adapter: no source describes the situation
  ([plan][plan], line 2566). The outline gives a reasoned statement, labeled.
    - which IP Fabric API permissions the token needs: no source says.
    - whether a 3.0 example package for IP Fabric will exist: none exists in either repository.
- Route: Step 1, then Step 2, then Step 2.5 (the plan is the recommendations document), Step 2.7, Step 3.
- Pull requests: one, for this page.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
  `02-workflow/step-0.5-detect-repo.md`.

### Repository and pre-flight

- Repository: `opsmill/infrahub-sync`. Docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`
  (the page is at line 43), default branch `main`, work on the 3.0 branch content at `72e373027`.
  Branch: `docs/outline-ipfabric`.
- Baseline build: skipped. The brief stops at the outline and changes no page, so no build can change.

### Audit of the existing page (Step 2)

Current page, `docs/docs/integrations/ipfabric.mdx`, 139 lines, section by section:

| Section | Lines | What is wrong |
| --- | --- | --- |
| Use this adapter | 7–11 | Opens with "In a configuration package, name…". Uses "configuration package" and "run", which the plan replaces with "sync configuration" and "sync" ([plan][plan], lines 360–366). Mentions environment variables for direct use, which 3.0 does not support ([plan][plan], open question 11). |
| What is IP Fabric? | 13–21 | Vendor description; the plan removes it ([plan][plan], lines 1031, 1075). |
| Requirements | 23–35 | Correct for the Git install (isolation index, two processor types, `noexec`). Lines 33–35 describe a developer import that no customer task needs. The link points to branch `001-adapters-workspace` of a repository whose published name is not confirmed. |
| Sync directions supported | 37–46 | Says "one-way"; the declaration allows only `source` (`infrahub-sync-adapter.json`:6–8). The plan asks not to write "source only" without the release context ([plan][plan], line 1077). |
| Schema | 48–61 | Belongs on "Prepare the Infrahub schema" ([plan][plan], line 1068); keep one link. |
| Configuration | 63–99 | Correct block for 3.0. Links to `examples/ipfabric_to_infrahub/config.yml`, a V2 file with `auth: "<TOKEN>"` (lines 5–7), which registration refuses. Names the role "Credential Manager". Line 99 mixes registered and direct use. |
| Schema mapping | 101–139 | Names `reference: TemplateDeviceType` (line 126). The example file uses `ChoiceDeviceType` (`examples/ipfabric_to_infrahub/config.yml`:58, 104) and the example schema defines `DeviceType` in namespace `Choice` (`opsmill/infrahub` `models/examples/ipfabric/ipfabric.yml`:170–171, `stable` checkout). Line 139 has a broken sentence ("For more details regarding, refer to"). |
| Limits, troubleshooting | none | Not present. |

- Tutorial-shaped: no.
- Inbound links (`grep -rn "ipfabric.mdx\|ipfabric)"` in `docs/docs/`, excluding `development/`):
  none. Pages that name `ipfabricsync` in text: `deploy/install/compose-deployment.mdx`,
  `deploy/install/kubernetes.mdx`, `deploy/maintain/v2-to-v3.mdx`, `integrations/credentials.mdx`,
  `integrations/authoring-adapters.mdx`, `integrations/managing-adapters.mdx`. The sidebar entry is
  `'integrations/ipfabric'` (`docs/sidebars.ts`:43).
- Neighbours read for shape: `integrations/overview.mdx` ("Choose an adapter"; IP Fabric row at line 20),
  `integrations/credentials.mdx` (fields table, lines 77–98), `integrations/managing-adapters.mdx`
  (lines 25–43 and 333–432). Model page: `deploy-manage/user-management/ldap/configure-ldap.mdx` in
  `opsmill/infrahub` (210 lines: prerequisites, steps, validation, troubleshooting, related resources).
- V2 page (`origin/main:docs/docs/adapters/ipfabric.mdx`, 123 lines): same sections. Line 31 says IP
  Fabric "Device Attributes" and "Site Separation" can be updated from Infrahub data. The 3.0
  adapter declares only the `source` role, so this does not apply to 3.0 and is dropped.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Review of the plan entry (Step 2.5)

- Placement matches the plan and the navigation map: Integrations section, one page per adapter
  ([plan][plan], lines 313–315, 1025). The navigation map puts adapters in the Sync repository
  ("Cross-repo placement"). No change in `opsmill/infrahub` is needed.
- Findings where the plan entry differs from the code at `72e373027` and `68f8c6c`:
  1. **Requirements.** The plan says the default container image lacks the `ipfabric` library and
     describes a custom image with the `ipfabric` extra ([plan][plan], lines 1041, 1070, 2574). At
     `72e373027`, no adapter but Infrahub is in the image; an Adapter Manager or an administrator
     installs the adapter from Git, and the IP Fabric adapter needs an additional package index
     (`docs/docs/integrations/managing-adapters.mdx`:358–363; `adapters/ipfabricsync/pyproject.toml`:27–46).
     The outline follows the code: "Requirements" describes the install and the index, and links to
     "Manage adapters". "Container image" is no longer the page to link to.
  2. **Direction.** The declaration of version 1.0.0 has `roles: ["source"]`
     (`infrahub-sync-adapter.json`:6–8), and validation reports `adapter-role-mismatch` for another use
     (`infrahub_sync/configuration/validation.py`:65, 467). The outline states this for version 1.0.0
     and does not say the adapter will never be a destination ([plan][plan], line 1077).
  3. **Example.** The plan asks for a 3.0 example with a link ([plan][plan], line 1051). None exists:
     the adapter repository has examples for `infrahub` and `netbox_to_infrahub` only. This
     repository's `examples/ipfabric_to_infrahub/` holds the V2 `config.yml` (221 lines) and two
     directories, `infrahub/` and `ipfabricsync/`, each with `sync_adapter.py` and `sync_models.py`
     (generated V2 Python code that imports `infrahub_sync.plugin_loader`). Neither is a 3.0
     sync configuration. Open question 2.
  4. **Behavior in the code that the plan entry does not list**: see "Limits" and "What Infrahub Sync
     does without the reader" below.
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`,
  `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Comparable docs (Step 2.7)

- Benchmarked:
    - Nautobot SSoT, "IPFabric Integration Setup"
  (<https://docs.nautobot.com/projects/ssot/en/latest/admin/integrations/ipfabric_setup/>):
  prerequisites with the install extra, a table matching the IP Fabric server version to the SDK
  version, a table of required settings, and a setting to pre-select object types.
    - Airbyte, GitHub source connector (<https://docs.airbyte.com/integrations/sources/github>):
  prerequisites, setup guide, supported sync modes, supported streams, IP allow list, limitations
  and troubleshooting, reference, changelog.
    - Meltano and dlt connector templates, as recorded in the plan ([plan][plan], lines 421–429).
- Sourceable improvements, adopted in the outline:
    - State the IP Fabric server versions the adapter can read. Nautobot SSoT has a version table; the
  code shows why: the SDK refuses a server whose API major version differs from its own
  (`ipfabric` 8.2.0 `auth.py`:361–364), and the adapter locks `ipfabric` 8.2.0
  (`adapters/ipfabricsync/uv.lock`:441–442; range `>=8.0,<9` in `pyproject.toml`:14). So the adapter
  reads IP Fabric 8 servers only.
    - A "Limits" section and a "Troubleshooting" section, as in Airbyte.
    - A list of the IP Fabric tables the example mapping reads, as Airbyte lists streams.
- Missing input (open questions 1, 3, 5).
- Adjacent Infrahub Sync choice: the Slurp'it adapter, which also reads discovered devices. The guide
  "Build inventory from IP Fabric or Slurp'it" compares them ([plan][plan], lines 2560–2604); this page
  links to it and does not repeat the comparison.
- Rules read since the last gate: none new (Step 2.7 rules were listed at the previous gate).

### Outline (Step 3)

- Placement: Integrations section, `docs/docs/integrations/ipfabric.mdx`, sidebar entry unchanged
  (`docs/sidebars.ts`:43). Reference page with short how-to sections ([plan][plan], line 1025).
  The navigation map's Infrahub-main sections do not apply in this repository; its cross-repo table
  puts adapter pages in the Sync repository.
- Pattern: single page. The page covers one adapter and one workflow (configure, map), under 300 lines.
- The why-layer: reasoned, not sourced. See section 1 below.
- Tutorial: none in scope.
- Pull requests: one, for this page. Left for later: the IP Fabric row of "Choose an adapter", the
  schema-loading steps on "Prepare the Infrahub schema", and a 3.0 example package.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
  `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
  `03-patterns/single-page-merge.md`. Not read: `01-principles/tutorial-shape-test.md`, because no
  tutorial is in scope; `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md` and
  `03-patterns/tutorial-extraction.md`, because the recommended pattern is a single page.

### Decisions after the outline (2026-12-09)

The user's answers, applied while drafting:

- Install from `opsmill/infrahub-sync-adapters` at `main` (`ed49176`, which declares version 1.0.1), with
  a TODO comment on the tag name. The page names no branch. The adapter code at `ed49176` matches
  the copy cited above at `68f8c6c`, apart from comments and the version number.
- Open question 1 (token permissions) and open question 5 (private certificate authority): TODO
  comments in the page, with no guess.
- Open question 2: a 3.0 example package now exists at `examples/ipfabric_to_infrahub_v3/`. It is a
  new directory because the V2 `config.yml` stays unchanged, and
  `tests/cli/test_parity_and_closure.py`:483–491 requires each `package.yml` to sit next to a
  `config.yml` with the same configuration.
- Open question 4: the page describes the source role of version 1.0.1 only.
- Environment variables for running outside a registered sync are not mentioned.
- `failure_cause.py` is not changed; open question 7 goes to the backlog.

Changes from the outline made while drafting:

- Section 5 links to the new package instead of the conversion steps.
- Section 3 has the install commands from `managing-adapters.mdx`:154–160 and 252–256.
- Section 9 no longer has a certificate row; a TODO comment in "Settings" replaces it.
- The device mapping example leaves out `fqdn` and `version` to keep it short; the full mapping is in the package.
- Open questions 8 (`speed`) and 9 (comments about versions before 7) are settled differently. The
  `speed` behavior is documented as a limit and stays an open question in the PR description. The
  comments about versions before 7 were left out of the new package and remain in the V2 file.

### Pre-PR audit (Step 9)

- **Factual pass:** I re-read the page against `adapter.py` and `infrahub-sync-adapter.json` at `ed49176`,
  against `managing-adapters.mdx`, `credentials.mdx`:41–56 and `running-a-sync.mdx`:340–344, and
  against the IP Fabric 8.2.0 library.
    - One finding, fixed: `ipfabric.mdx`, "Store the IP Fabric token", said the worker passes the token
      to IP Fabric. The worker gets the value from the Sync API and gives it to the adapter
      (`infrahub-sync-adapter.json`:14–21).
    - One finding, fixed: the destination address in the example block now matches the package.
- **Placement:** the page path and sidebar entry match the outline (`docs/sidebars.ts`:43). The
  example is under `examples/`, as the user decided.
- **Customer data:** no customer or personal names, hostnames or addresses in the page, the example,
  the checks file or the PR body. The addresses used are `example.com` and `localhost`.
- **Voice and naturalness:** the subject walk lists 64 sentences and 18 were rewritten; the verb walk
  lists 32 verbs, 3 replaced and 1 removed (`dev/specs/docs/integrations-ipfabric.checks.md`). I read
  the page through once for naturalness; five "Limits" items start with "The adapter", kept as a list.
- **Terminology:** "sync configuration" in prose, `package.yml` for the file, "stored credential",
  "Credential Manager" and "Adapter Manager" as `credentials.mdx` and `managing-adapters.mdx` name them.
  Identifiers were checked against the declaration and the code.
- **Corrections ledger:** no user corrections.
- **Overview content:** the opening says what the adapter reads; the second paragraph names the
  situation, marked as reasoned. The page has no paths to choose between.
- **Thin input:** the reader situation and the token permissions are not sourced; both are marked in
  the page and listed in the PR description.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
  `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`,
  `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`,
  `_checklist.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`,
  `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `01-principles/audit-rigor.md`,
  `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`.

### PR description (Step 10)

- Written to `dev/specs/docs/integrations-ipfabric.pr.md`. The repository has no PR template, so it
  uses the skill's headings. It lists 6 open questions, the out-of-scope items and the verification
  counts. No pull request is opened.
- Rules read since the last gate: `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.

## Page outline

Title: "IP Fabric adapter" (unchanged). Opening: what the adapter reads, not the word "use". Length:
110 to 150 lines; the plan says 80 to 150 ([plan][plan], line 1071), and this page needs the version
limit and the install index on top of the template. Output examples only in troubleshooting.

| Section | Today | After |
| --- | --- | --- |
| Opening | "In a configuration package, name `ipfabricsync` as the source…" | What the adapter reads, and when it fits. |
| What is IP Fabric? | Vendor description, lines 13–21 | Removed. |
| Requirements | Git install and index, lines 23–35 | Same facts, plus the IP Fabric 8 requirement; developer import removed. |
| Sync directions supported | "One-way" | "Direction", for version 1.0.0. |
| Schema | Download steps | One link to the example schema and to "Prepare the Infrahub schema". |
| Configuration | Block, credential commands, parameters table | Credential, example sync configuration, settings, each its own section. |
| Schema mapping | One device mapping with `TemplateDeviceType` | Example mapping with `ChoiceDeviceType`, the tables the example reads, how references resolve. |
| Limits | none | New. |
| Troubleshooting | none | New. |

### 1. What the adapter reads, and when to use it (opening, no heading)

Why: the reader checks that the adapter reads the records they need before configuring anything
([plan][plan], lines 1031–1034).

- The adapter reads the rows of IP Fabric tables, such as `tables/inventory/devices`, through the
  IP Fabric API, from the latest snapshot. Each mapping entry names one table path in `mapping`, and
  the adapter reads every row of it (`adapter.py`:77–86, `client.fetch_all`; snapshot `$last`,
  `adapter.py`:69–75).
- It writes nothing to IP Fabric (declaration `roles: ["source"]`, `infrahub-sync-adapter.json`:6–8).
- \[CLAUDE RECOMMENDED – based on the guide entry and "Choose an adapter" line 20\] It fits a team
  that runs IP Fabric discovery and wants the devices, interfaces, VLANs, VRFs, prefixes and
  addresses IP Fabric found as nodes in Infrahub. The list of kinds is from the example mapping
  (`examples/ipfabric_to_infrahub/config.yml`:31–221). No source describes the situation
  ([plan][plan], line 2566). Link to "Build inventory from IP Fabric or Slurp'it" for the whole
  scenario.

### 2. Direction

- Version 1.0.0 of the adapter can be a source only. Registration of a sync configuration that names
  it as a destination is refused with `adapter-role-mismatch` (`infrahub-sync-adapter.json`:6–8;
  `validation.py`:65, 467).
- No sentence about future releases (open question 4).

### 3. Requirements

Why: the reader, or an administrator, must install the adapter and set a package index before the
first sync ([plan][plan], lines 1041–1043, corrected by finding 1).

- An IP Fabric server of major version 8. The adapter's library refuses another major version with
  "OS Major Version … does not match SDK Major Version …" (`ipfabric` 8.2.0 `auth.py`:361–364;
  `uv.lock`:441–442).
- An active version of `ipfabricsync`, installed by an Adapter Manager or an administrator from Git
  (`managing-adapters.mdx`:25–43, 152). Without one, registration reports `missing-adapter` and a sync
  is refused with `adapter-not-installed` (current page line 31; `validation.py`:72;
  `infrahub_sync/adapter_files/loading.py`:134). Not read: `managing-adapters.mdx`:152–257 (the
  install steps); read it before drafting this item.
- The additional package index `https://jawah.github.io/urllib3.future/isolation/simple/`, or a mirror
  with the same wheels, in `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS` on the Sync API and on each sync
  worker, followed by a restart. Without it the install is refused with `adapter-library-no-wheel`
  (`managing-adapters.mdx`:333–363; `loading.py`:149; `pyproject.toml`:27–46). One sentence on why: the library
  `urllib3-future` on the public index would replace the `urllib3` of Infrahub Sync
  (`pyproject.toml`:27–32).
- The worker's adapter directory on a mount that allows running compiled code; otherwise a sync is
  refused with `adapter-unpack-dir-noexec` (`managing-adapters.mdx`:404–409; `loading.py`:142).
- Network: the worker reaches the IP Fabric address in `base_url`. Not stated in any source as a
  separate requirement; written as a prerequisite, not as product behavior.

### 4. The stored credential

Why: an administrator creates the credential before the sync configuration can be registered
([plan][plan], lines 1046–1049).

- One field: `token`, an IP Fabric API token. The worker puts it in the `auth` setting
  (`infrahub-sync-adapter.json`:14–21; `credentials.mdx`:90–92).
- A block that writes a value in `auth` is refused. When the block names no credential, the finding
  is `inline-credential-value` (`validation.py`:71, 284–307). When it also names a credential, the
  docstring says it is refused earlier, when the file is parsed (`validation.py`:289–291); the code
  and message of that refusal are not known yet. Find them before drafting.
- Who creates it, with a link to "Store source credentials" for the commands
  (`credentials.mdx`:100–132; lines 41–56, on which accounts can create one, are not read yet). The current page names "Credential Manager" (line 88); the
  role name follows `credentials.mdx`.
- The IP Fabric permissions the token needs: not known (open question 1).

### 5. Example sync configuration

Why: the reader starts from the example ([plan][plan], lines 1051–1054).

- The 3.0 source block from the current page (lines 71–86): `name: ipfabricsync`,
  `credential: ipfabric-token`, `settings.base_url`, `settings.verify_ssl`, and an Infrahub destination.
  Placeholder address `https://ipfabric.example.com` (no real addresses).
- The repository example is a V2 `config.yml` with an inline token (`examples/ipfabric_to_infrahub/config.yml`:1–12),
  which registration refuses; link to the conversion steps on the Mapping section
  (current page line 65). Replace with a 3.0 package link if one exists before release (open question 2).

### 6. Settings

| Setting | Required | Default | Source |
| --- | --- | --- | --- |
| `base_url` | Yes | none | `adapter.py`:51–54; must be an absolute `http` or `https` address with no user, query or fragment (`validation.py`:55–58, 310–334) |
| `verify_ssl` | No | `true` | `adapter.py`:64–73; test `test_registered_ipfabric_pins_the_sdk_settings_it_would_read_from_the_environment` |
| `auth` | Filled from the credential | none | `infrahub-sync-adapter.json`:14–21 |

- Any other setting is refused with `undeclared-setting` (`infrahub-sync-adapter.json`:9–13;
  `validation.py`:76, 255–281).
- `IPF_VERIFY` and `IPF_SNAPSHOT` in the worker environment do not change a registered sync
  (`adapter.py`:69–74; test at `test_ipfabricsync_client_settings.py`:175–185).

### 7. Example mapping

Why: the reader writes the mapping from IP Fabric's own table paths and column names
([plan][plan], lines 1056–1058).

- The device mapping from the example file, with `reference: ChoiceDeviceType`
  (`config.yml`:90–116).
- A list of the tables the example reads and the kind each fills (`config.yml`:31–221):
  `tables/inventory/sites` → `LocationGeneric`; `tables/inventory/summary/vendors` → `OrganizationGeneric`;
  `tables/inventory/summary/platforms` → `InfraPlatform`; `tables/inventory/summary/models` → `ChoiceDeviceType`;
  `tables/inventory/os-version-consistency/platforms` → `InfraNOSVersion`; `tables/inventory/devices` → `InfraDevice`;
  `tables/inventory/pn` → `InfraPartNumber`; `tables/vlan/site-summary` → `InfraVLAN`; `tables/vrf/detail` → `InfraVRF`;
  `tables/inventory/interfaces` → `InfraInterfaceL3`; `tables/networks` → `InfraPrefix`;
  `tables/addressing/managed-devs` → `InfraIPAddress`.
- How to find a table path: "Table Description" in the IP Fabric interface (current page lines 138–139,
  sentence repaired).
- A reference resolves when the peer kind is mapped and the column value matches the peer's
  identifiers (`adapter.py`:128–141; tests at `test_ipfabricsync_reference_conversion.py`:81–117).
- Rules for every mapping: link to "Map fields, identifiers and relationships" ([plan][plan], line 1069).
- Example schema: one link to `models/examples/ipfabric/ipfabric.yml` and to "Prepare the Infrahub
  schema" ([plan][plan], line 1068).

### 8. Limits

Each item is from the code; none is on the current page.

- IP Fabric 8 servers only (section 3).
- Always the latest snapshot; no setting selects another (`adapter.py`:69–74; `allowed_settings`).
- No setting for the request timeout. The library's default is 5 seconds (`ipfabric` 8.2.0
  `api.py`:70, 95). Whether `IPF_TIMEOUT` in the worker environment changes it is not known
  (open question 6).
- A reference field that holds a list is left empty (`adapter.py`:128–131; test
  `test_ipfabric_list_valued_reference_field_is_left_unset`, lines 120–131).
- Every row needs an `id` column; the adapter uses it as the record's local identifier
  (`adapter.py`:92). What happens on a table without `id` is not known.
- A field named `speed` is divided by 1000 (`adapter.py`:103–104). This depends on the Infrahub field
  name, not on the IP Fabric column.
- The adapter leaves out rows with an empty value for three tables: `platform` in
  `tables/inventory/summary/platforms`, `model` in `tables/inventory/summary/models`, `name` in
  `tables/inventory/pn` (`adapter.py`:29–33, 86).
- Two rows with the same identifier values are reported as `duplicate_source_identity`
  (`adapter.py`:77–83).
- A device that is in Infrahub and no longer in the latest snapshot stays in Infrahub. The plan
  lists a delete for it, and apply never executes a delete (`docs/docs/plan-and-apply/running-a-sync.mdx`:340–344).
  The page states this because the adapter reads only the latest snapshot, so a device missing from
  one discovery appears as a delete. Link to "Deletes in a plan".

### 9. Troubleshooting

- `adapter-library-no-wheel` at install: the package index is missing (section 3).
- `adapter-unpack-dir-noexec`: the mount of the adapter directory (section 3).
- "OS Major Version … does not match SDK Major Version …": the server is not IP Fabric 8.
- "Both base_url and auth must be declared in the registered package settings.": the block has no
  `base_url` or names no credential (`adapter.py`:51–54; test lines 163–172).
- A relationship that stays empty: the peer's row is not read or its identifier differs
  (`adapter.py`:133–138).
- Certificate errors with a private certificate authority: not written until open question 5 is
  answered.

### What Infrahub Sync does without the reader

- The worker fills `auth` from the stored credential for each sync (`infrahub-sync-adapter.json`:14–21).
- A registered sync verifies TLS and reads the latest snapshot even when `IPF_VERIFY` or
  `IPF_SNAPSHOT` is set on the worker (`adapter.py`:69–74).
- When a mapped row names a peer that the sync did not read, the plan leaves the existing
  relationship as it is instead of emptying it (`adapter.py`:136–138; test lines 95–117).

### Deliberately elsewhere

- Running the adapter outside the service with `IPF_URL` and `IPF_TOKEN` (`adapter.py`:55–62):
  removed; 3.0 does not support it ([plan][plan], open question 11).
- Loading the example schema: "Prepare the Infrahub schema".
- Installing adapter versions and adapter sources: "Manage adapters".
- Scheduling a sync after each discovery: "Build inventory from IP Fabric or Slurp'it" and
  "Schedule syncs".

## Open questions for the user

1. Which IP Fabric API permissions does the token need (read-only role, which tables)? No source
   says. Raised by the template item 4 ([plan][plan], line 1046).
2. Will a 3.0 example package for IP Fabric exist before release, and where? Today only the V2
   `examples/ipfabric_to_infrahub/config.yml` exists, with an inline token (lines 5–7)
   ([plan][plan], line 1074).
3. Under which repository name and address is the adapter published? The current page links to
   `opsmill/infrahub-sync-adapters` at branch `001-adapters-workspace` (line 25); the local copy
   (`README.md`:7) calls its repository private.
4. In which release, if any, can the IP Fabric adapter be a destination? The declaration of 1.0.0
   allows `source` only ([plan][plan], line 1077 and open question 25).
5. Does the adapter trust a private certificate authority? The Sync trust store sets
   `REQUESTS_CA_BUNDLE` in every Sync process (`infrahub_sync/service/trust_store.py`:3–18, 38), and
   the library's HTTP client (`niquests`) reads `REQUESTS_CA_BUNDLE` when `trust_env` is set on its
   session and `verify` is `True` or `None` (`niquests/sessions.py`:1748–1757 in the adapter's
   environment). Whether the `ipfabric` session keeps `trust_env` set is not known, and no test
   covers it ([plan][plan], line 1076). With `verify_ssl: false`, `niquests` keeps `False` and does
   not read the variable (same lines), so the problem that `infrahub_sync/adapters/utils.py`:11–18
   fixes for `requests` does not apply; confirm with the adapter's owner.
6. Do other `IPF_*` variables on the worker, such as `IPF_TIMEOUT`, change a registered sync? The
   adapter pins only `verify` and `snapshot_id` (`adapter.py`:69–74), and the helper says transport
   settings still come from the environment (`infrahub_sync/configuration/credentials.py`:26–34).
7. Are IP Fabric connection and timeout failures classified? `infrahub_sync/service/failure_cause.py`:201
   lists `ipfabricsync` under `httpx`, but the locked library uses `niquests` (`ipfabric` 8.2.0
   `api.py`:9), whose exceptions derive from `IOError`, not from the classes in
   `failure_cause.py`:212–224. A certificate error set as the `__context__` of a transport error may
   still be classified (`failure_cause.py`:369). This decides what troubleshooting can say about failure types.
8. Should the adapter's handling of `speed` (divided by 1000 for any field of that name,
   `adapter.py`:103–104) be documented as a limit, or is it a defect to fix first?
9. The example mapping's comments mention IP Fabric versions before 7 (`config.yml`:75–76). With
   the 8.x library, should those comments go?

## Corrections ledger

No user corrections yet.

## Sources

- [plan]: Infrahub Sync 3.0 documentation plan,
  <https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93>.
  Line numbers refer to the text copy used for this outline.
- Current page: `docs/docs/integrations/ipfabric.mdx` at `72e373027`.
- V2 page: `origin/main:docs/docs/adapters/ipfabric.mdx`.
- Adapter project, adapter repository at commit `68f8c6c`: `adapters/ipfabricsync/infrahub-sync-adapter.json`,
  `pyproject.toml`, `uv.lock`, `infrahub_sync_ipfabricsync/adapter.py`, `tests/`.
- Library: `ipfabric` 8.2.0 and `niquests` 3.21.3 from the adapter's `uv.lock`, read in its environment.
- Sync code at `72e373027`: `infrahub_sync/configuration/validation.py`, `infrahub_sync/configuration/credentials.py`,
  `infrahub_sync/service/trust_store.py`, `infrahub_sync/service/failure_cause.py`.
- Neighbour pages: `docs/docs/integrations/overview.mdx`, `credentials.mdx`, `managing-adapters.mdx`.
- Example: `examples/ipfabric_to_infrahub/config.yml`; schema `models/examples/ipfabric/ipfabric.yml`
  in `opsmill/infrahub` (`stable`).
- Comparable docs: Nautobot SSoT IP Fabric setup; Airbyte GitHub source connector.

[plan]: https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93
