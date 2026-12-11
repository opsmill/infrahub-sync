# Outline: the Prometheus adapter page

Research and outline for `docs/docs/integrations/prometheus.mdx`, written with the
`opsmill-product:writing-infrahub-docs` skill, Phase 1 and Phase 2 only. No page prose is drafted
here.

- Documentation plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93),
  entry "One page for each adapter" (plan lines 1022-1077 of the saved text), template "Use one
  template for every adapter page" (plan lines 418-444).
- Base commit: `72e373027` (pull request #476, which moved the page to `integrations/`).
- Adapter code: `adapters/prometheus/` on `main` of `opsmill/infrahub-sync-adapters`, commit
  `ed49176`, which declares version 1.0.1. Line numbers below refer to that commit. `adapter.py` and
  the declaration's settings and credential fields are the same as in the copy read for the first
  version of this outline; only the version number changed (1.0.0 to 1.0.1).

## Decision summary

- **Kind of work:** a rewrite of an existing page, handled as new feature docs. The 3.0 behavior
  comes only from code and a plan entry, and the page has to say when to use the adapter, which
  nothing establishes today.
- **Page type:** reference, with short how-to sections, on the plan's adapter template.
- **What is weak today:** the page opens with the configuration and the vendor's description of
  Prometheus, documents settings and environment variables that 3.0 refuses, and spends about 130 of
  its 328 lines on `lookup()`, without listing the defects of `lookup()` that the code shows.
- **Recommendation:** rewrite to the template, keep a shorter `lookup()` reference on the page,
  and move every caution about `lookup()` into "Limits". Target 150 to 180 lines, above the plan's
  80 to 150 (see "Where the outline differs from the plan").
- **Blocking questions:** where an Adapter Manager installs the adapter from (no tag exists), why a
  team syncs Prometheus data into Infrahub, and whether three `lookup()` and parser defects are
  documented as limits or fixed first. See "Open questions for the user".

## Placement

- Section: Integrations, one page per adapter (plan line 1025; plan "Order the main sections by
  what a reader does", lines 307-323).
- File: `docs/docs/integrations/prometheus.mdx`, unchanged. Sidebar entry
  `'integrations/prometheus'` at `docs/sidebars.ts:52`, unchanged. No redirect needed.
- Inbound links: only the sidebar links to the page. The Integrations overview table
  (`docs/docs/integrations/overview.mdx:24`) and `docs/docs/readme.mdx:122` name Prometheus without
  a link. No page links to an anchor of this page.
- Cross-repo: none in this repository. The adapter repository holds the code; nothing in it changes.

## Pattern

Single page (the skill file `03-patterns/decision-rules.md`: one concept and
one workflow, under about 300 lines). The page follows the plan's fixed template so that every
adapter page has the same order of sections (plan lines 431-441).

## Section by section: today and after

Sources are numbered at the end of this file. "Reasoned" marks a claim that no source states,
for the reviewer to confirm or correct.

| Section | Today | After |
| --- | --- | --- |
| Opening: what the adapter reads, and when to use it | "Use this adapter" names `prometheus` as the source of a "configuration package" (line 11), then "What is Prometheus?", the vendor's description (lines 16-19). | The adapter reads metric samples, either from one exporter's text endpoint, such as `node_exporter` at `/metrics` (scrape mode), or from the results of PromQL instant queries to a Prometheus server (API mode). Each sample becomes one record with its metric name, its labels, its value, its timestamp, and its help text and type [1][2]. When to use it: **reasoned**, to confirm. A team that already runs exporters on its hosts can build an inventory of those hosts, with their interfaces, file systems and disks, from labels that the exporters publish, as the repository example does with `node_exporter` [3]. The Integrations overview says "Pulling target or metric metadata" [4]. No source says why a team does this. See open question 2. |
| Scrape mode or API mode | "Operating modes", two sentences, with "Best for…" (lines 39-47). | One line per mode, on what decides: scrape mode reads one endpoint and gets every metric that endpoint publishes; API mode reads every target that the Prometheus server scrapes, but only through the queries listed under `promql.resources`, and each query result must be a vector or a scalar [1][2][5]. One configuration reads one `url` [6]. To read several exporters, use API mode or one configuration for each exporter (reasoned, to confirm, open question 7). |
| Direction | "Sync directions supported: Prometheus → Infrahub. Prometheus is a source only." (lines 31-35). | The declaration of version 1.0.0 allows the source role only, and registration refuses a configuration that uses `prometheus` as the destination, with `adapter-role-mismatch` [7][8]. No "source only" wording about the product in general, because the plan records that other destinations are planned and their adapters are not known (plan line 1077, open question 25). |
| Requirements | The adapter project is in the `opsmill/infrahub-sync-adapters` repository, on a branch named `001-adapters-workspace` (line 24); paragraphs on `prometheus-client` and Prefect (line 24); two paragraphs that both say a run loads the active version (lines 27-29). | Three items. (1) An Adapter Manager or an administrator installs a version of the adapter from Git before the configuration can be registered: without an active version, registration reports `missing-adapter`, and a run fails with `adapter-not-installed` [9][10]. The release list of maintained adapters is empty, so a new deployment installs nothing by itself [11]. Where to install from: not known (open question 1). (2) No library to add: the adapter needs `prometheus-client`, and Sync provides it, because Prefect requires it [12][13]. (3) The sync worker reaches the exporter or the Prometheus server over HTTP or HTTPS. A private certificate authority is trusted through `INFRAHUB_SYNC_CA_CERTIFICATES` [14]. |
| Stored credential | A table row for the `credential` key (lines 130-134). | By `auth_method`: `none`, the default, needs no credential and must not name one (`credential-not-used`); `basic` needs `username` and `password`; `bearer` needs `token` [15][16]. Basic sends the user name and password as HTTP basic authentication; bearer sends `Authorization: Bearer <token>` [17]. Link to "Store source credentials". |
| Example sync configuration | Two V2-format `config.yml` blocks in tabs, with a destination block (lines 51-99). | The source block of the repository example `examples/prometheus_to_infrahub (node_exporter)/package.yml`, lines 1-14 (scrape mode), and one API-mode source block with `promql.resources`, both in the 3.0 `format_version: 1` form [3]. A link to the example directory. Flag: the example's `url: "http://localhost:9100"` points at the worker container itself when the worker runs in a container (reasoned, open question 4). |
| Settings | "Environment variables" table (lines 107-114) and "Settings reference" with `headers` and `params` (lines 116-128). | One table of the settings that registration accepts: `mode` (`scrape`, default, or `api`), `url` (required, absolute `http` or `https` URL), `endpoint` (relative path; default `/metrics` in scrape mode and `/api/v1/query` in API mode), `timeout` (seconds, default 10), `verify_ssl` (default `true`), `auth_method` (`none`, `basic`, `bearer`; default `none`), `promql.resources` (API mode; resource name to PromQL query) [6][7][18]. Registration refuses any other setting with `undeclared-setting`, so `headers` and `params` cannot be used, and refuses `username`, `password` and `token` written in the settings with `inline-credential-value` [8][19]. No environment variables: 3.0 does not run an adapter outside the service (plan line 1067, open question 11). |
| Example mapping | "Schema mapping": the record shape as a commented YAML block (lines 136-148) and "Basic field mapping" (lines 150-166). | The fields a mapping reads from a record: `labels.<name>`, `value`, `timestamp`, `help`, `type`, and `__metric__` [1][2]. In API mode, `mapping:` names the resource name from `promql.resources`, not the query [20]. The record's identifier in Sync is its metric name and its sorted labels [21]. One mapping from the example: `node_uname_info` to `VirtualizationVirtualMachine`, with `labels.nodename`, `labels.sysname` and `labels.release` [3]. The example's Infrahub schema is `schema.yml` beside it, with four kinds [22]. |
| Join another metric with `lookup()` | Lines 168-231: syntax, a long paragraph on empty criteria, a parameter table, and the warning (lines 246-253). | Kept, shorter. `lookup(metric, match_path, value_path, default)` is available in `transforms` expressions [23]. Parameter table [24]. Two rules: `match_path` is a dotted path that both metrics carry, such as `labels.device`; an empty `match_path` (`{}`, `''` or `'*'`) returns the first sample of the metric, which is correct only when the pool holds one target, as in scrape mode [24][25]. The interface part of the example as the worked case [3]. The cautions move to "Limits". |
| Example: Node Exporter to Infrahub | Lines 233-294, a second copy of the mapping with the warning. | Merged into the two sections above, so the page shows the example once. |
| Limits | No section. | From the code, each with its line: values are floating-point numbers, for example `1500.0` for an MTU [26]; `help` and `type` are empty for samples whose name differs from the metric family name, such as counters that end in `_total` and histogram buckets [26]; API mode sets `help` to empty and `type` to `vector` on every record, and accepts only vector and scalar results [5]; one `url` per configuration [6]; no query string in `url` or `endpoint` (`setting-contains-credential-material`), and no `params`, so a scrape cannot send query parameters [19][27]; a list attribute with a plain mapping is refused [28]; a reference holds the mapped value unchanged [28]; `lookup()` keeps the last sample for each value of `match_path` [29]; a `lookup()` with a dotted `match_path` and no default returns the text `None` when nothing matches, so `or 0` does not replace it [30]; a `match_path` with no dot matches on a label named `dialer_name` [30]; fixed values `false`, `0`, `""` and `[]` are kept [31]. Each defect is open question 5. |
| Troubleshooting | Five lists of checks (lines 296-328), one of them on environment variables. | One entry per failure, each with the message the reader views: `Prometheus 'url' must be specified…` [6]; `Unknown mode…` [6]; `settings.promql.resources must be a mapping…` [6]; `Prometheus API query failed for '<resource>'…` [5]; `Unsupported result type…` [5]; a mapping that loads no records because `mapping:` does not match a metric or resource name [20]; `undeclared-setting`, `inline-credential-value`, `credential-not-used`, `endpoint-not-absolute`, `endpoint-not-relative` at registration [8][15][19]; `adapter-not-installed` at run start [10]. Output examples only here (plan line 1071). |
| Related pages | None. | "Store source credentials", "Manage adapter versions", "Map fields, identifiers and relationships", "Prepare the Infrahub schema", "Trust a private certificate authority" (plan lines 1065-1070). |

### What Infrahub Sync does without the reader

- In a registered run, the adapter reads its address and credentials only from the configuration
  and the stored credential, never from the worker's environment [32].
- A sample that is gone from the endpoint since the last sync appears as a deletion in the plan,
  and a sync never applies deletions (plan line 1436). Reasoned: this matters for interfaces or
  file systems that disappear from a host.

### Adjacent choices

- Generic REST API adapter: reads JSON from a REST API, not the Prometheus exposition format.
  Reasoned: a reader with a JSON endpoint other than Prometheus uses it instead.
- Example mappings for the Generic REST API adapter (plan line 1065).

### Deliberately elsewhere

- Installing an adapter version: "Manage adapter versions".
- Loading `schema.yml` into Infrahub: "Prepare the Infrahub schema" (plan line 1068).
- Mapping rules shared by every adapter: "Map fields, identifiers and relationships" (plan line 1069).
- Environment variables and running the adapter outside the service: removed (plan line 1067).
- "Generating the models", which exists only on the V2 page (V2 page line 228): removed, V2 only.

## Where the outline differs from the plan

1. **Requirements.** The plan's item 3 asks whether the default container image includes the
   adapter's library (plan line 1041). In 3.0 the adapter is installed from Git and is not in the
   image at all [9][11]; its one library is provided by Sync [12][13]. The section says that instead.
2. **Direction.** Plan line 1077 says not to write that an adapter is a source only. The outline
   states what the declaration of version 1.0.0 allows, `roles: ["source"]` [7], and avoids any
   claim about future releases.
3. **Length.** The plan asks for 80 to 150 lines (plan line 1071). The outline proposes 150 to 180,
   because `lookup()` is specific to this adapter, the example mapping uses it on every kind, and its
   defects need a line each in "Limits". The alternative is to move `lookup()` to the mapping
   reference page, which then describes one adapter's function.
4. **Limits from the code.** The plan lists no Prometheus limits. The outline adds the limits
   found in the code, three of which look like defects (open question 5).
5. **Example configuration.** Plan line 1053 calls the Prometheus page's examples V2 format; the
   repository has a 3.0 `package.yml` (plan line 1074), which the outline uses.

## Comparable docs read (Step 2.7)

- [Telegraf Prometheus input plugin](https://github.com/influxdata/telegraf/blob/master/plugins/inputs/prometheus/README.md):
  a "Metric Format Configuration" section says how counters, histograms and summaries are turned into
  records. The outline adds the matching limit for counters and buckets.
- [Grafana: Configure the Prometheus data source](https://grafana.com/docs/grafana/latest/datasources/prometheus/configure/):
  a section for each authentication method, with the access the account needs. The outline gives
  each `auth_method` its credential fields and what it sends.
- [Airbyte GitHub source](https://docs.airbyte.com/integrations/sources/github): prerequisites
  first, and troubleshooting that names what happens to records when a request fails. The outline
  puts requirements before configuration and gives troubleshooting the reader's messages.
- Model page `deploy-manage/user-management/ldap/configure-ldap.mdx` in the Infrahub
  documentation (plan line 1026): prerequisites, configuration, attribute mapping, validation,
  troubleshooting, related resources, in 210 lines.

## Open questions for the user

1. **Where to install the adapter from.** Answered 2026-12-09: `opsmill/infrahub-sync-adapters`,
   `main`, version 1.0.1; the tag name is not published yet, so the page carries a
   `TODO(release)` comment above the install command. No branch is named as a source.
2. **Why a team syncs Prometheus data into Infrahub.** No source says it. The overview says
   "Pulling target or metric metadata" (`overview.mdx:24`); the only example builds a host inventory
   from `node_exporter` labels. Confirm the reasoned claim in the opening, or supply the situation.
   Blocks the opening.
3. **Destination role.** Will a later version allow `prometheus` as a destination (plan line 1077,
   open question 25)? Until answered, the page states only what version 1.0.0 declares.
4. **The example's address and files.** `package.yml:7` uses `http://localhost:9100`, which a
   worker in a container cannot reach. The example directory also holds a V2 `config.yml` and
   generated `infrahub/` and `prometheus/` model files. Is the example changed, and which address does
   the page show?
5. **Three defects found in the code, verified by running the adapter's functions:**
   - a `lookup()` with a dotted `match_path`, no default and no match returns the text `None`
     (`adapter.py:328`);
   - a `match_path` with no dot matches on a hard-coded `dialer_name` label (`adapter.py:330-346`);
   - `help` and `type` are empty for counter samples ending in `_total` (`adapter.py:214`, `234-235`).

   Document them as limits, or fix them in the adapter first? Blocks "Limits".
6. **Floating-point values.** `value` is always a float (`adapter.py:232`). Does a Number
   attribute accept `1500.0`, and does the plan show a change on every sync? Not known.
7. **Several exporters.** Is the recommended setup one configuration per exporter, or API mode?
   Reasoned in the outline; not stated by any source.
8. **Values that change on every scrape.** Reasoned: an attribute mapped from a gauge such as
   free memory changes on every sync, so each plan updates it. Should the page recommend mapping
   labels and values that change rarely?
9. **`headers` and `params`.** The adapter reads them (`adapter.py:377`, `384`) but the
   declaration does not allow them (`infrahub-sync-adapter.json:9-20`). Intended, or a gap for
   proxies that need a header?
10. **`lookup(` in a field `mapping`.** `record_to_data` accepts `mapping: "lookup(...)"`
    (`adapter.py:510-514`), and no page documents it. Document it or leave it out?
11. **Length.** Accept 150 to 180 lines (see "Where the outline differs from the plan", item 3)?

## Corrections ledger

No user corrections in this session. Rules carried from the organization's writing instructions:
"node", not "object"; "view", not "see"; no figurative verbs; the reader is the subject where the
reader acts.

## Gate summaries

The user was not available. Each gate is recorded here instead of being presented.

### Step 0: triage

- Kind of work: new feature docs, applied to an existing page. The 3.0 behavior has only code and a
  plan entry as sources, and the "when to use it" layer is missing.
- What is missing: why a team syncs Prometheus data into Infrahub (open question 2), and where the
  adapter is installed from (open question 1). Without them the opening and "Requirements" cannot be
  stated as fact.
- Route: Step 1, Step 2, Step 2.5 against the plan entry, Step 2.7, Step 3.
- Pull requests: one, for this page only (plan open question 22).

Rules read since the skill started: `01-principles/gate-discipline.md`,
`02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Step 2: audit of the current page

- Repository detected: docs in `docs/`, Docusaurus sidebar `docs/sidebars.ts`, no redirects
  mechanism, default branch `main`; the 3.0 work is on `feature/v3-develop`.
- Step 1: branch `docs/outline-prometheus` created from `72e373027`. Baseline build not run: the
  brief stops before any page change, and a build checks no outline.
- Page read in full, 328 lines. Findings, section by section: vendor description in place of what
  the adapter reads; V2 configuration format; environment variables and two settings that 3.0
  refuses; two repeated paragraphs on the active version (lines 27-29); a stale branch link (line
  24); the example shown twice; troubleshooting mixed with environment variables; no limits section.
- Not tutorial-shaped.
- Inbound links: the sidebar only.
- V2 page on `main` read for comparison (267 lines); it adds "Generating the models", which is V2
  only.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Step 2.5: the plan entry checked against the skill rules

- Placement in Integrations matches the plan's section order and the navigation map's rule that
  Sync content lives in the Sync repository.
- Single page; no spokes are missing.
- Findings against the entry: items 1 to 5 of "Where the outline differs from the plan".

Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`.

### Step 2.7: comparable docs and code check

- Comparables: Telegraf, Grafana, Airbyte, and the Infrahub LDAP model page (see "Comparable docs
  read").
- Code check: declaration, `pyproject.toml`, `adapter.py`, both test files, the changelog fragment;
  Sync validation codes in `infrahub_sync/configuration/validation.py`; credential selection in
  `infrahub_sync/configuration/credentials.py:61-73`. The parser and `lookup()` were run with the
  adapter's own environment to confirm items in "Limits".
- Domain operations for an adapter: install, register, plan, sync, upgrade. Install and the run
  failures are covered by linking "Manage adapter versions"; what changes the version a run uses is
  on `git-runtime.md`.
- Sourceable proposals: the "Limits" and "Troubleshooting" rows. Questions: open questions 1 to 11.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`,
`04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`,
`01-principles/corrections-ledger.md`.

### Step 3: outline

- Scope: rewrite to the template (recommended), because the current opening sits on settings that
  3.0 refuses; the smaller change, removing the V2 material only, leaves no "when to use it" and
  no limits.
- Placement: Integrations, unchanged file and sidebar entry.
- Pattern: single page.
- Why-layer: reasoned, not sourced (open question 2).
- Tutorial: none in scope.
- Pull request: one, for this page.

Rules read since the last gate: `02-workflow/step-3-outline.md`,
`04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`,
`03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
`03-patterns/single-page-merge.md`. Not read: `01-principles/tutorial-shape-test.md`, because no
tutorial is in scope; `03-patterns/hub-and-spokes.md` and `03-patterns/tutorial-extraction.md`,
because neither pattern is recommended; `01-principles/right-altitude.md` and
`01-principles/steps-vs-sections.md`, which are in the Draft row and are read before drafting.

### Decisions applied at drafting (2026-12-09)

- Install source: `opsmill/infrahub-sync-adapters`, version 1.0.1, tag form `v1.0.1` from
  `managing-adapters.mdx:158`, with a `TODO(release)` comment.
- Direction: the source role from the declaration only.
- The three defects (`lookup()` returning the text `None`, the `dialer_name` match, empty `help` and
  `type`) were checked against `origin/main` (`ed49176`): `adapter.py` is unchanged, so all three
  stay on the page as limits, each with its workaround where one exists. They go to the backlog for
  the adapter owner.
- The opening's host-inventory situation stays as a recommendation, with a TODO comment for the
  product owner.
- The example address: the page shows `http://host1.example.com:9100` and says why `localhost`
  names the worker container (`write-a-configuration.mdx:70-79`).
- No environment variables on the page.

### Drift from this outline while drafting

- Length: 269 lines, above the 150 to 180 proposed. About 75 lines are YAML and 40 are tables.
- The `lookup()` example sets the interface's operational status from `node_network_up` instead of
  the MAC address, because the repository example cleans the MAC value with two more transforms
  (`package.yml:116-125`) that the page would need to repeat.
- Open question 10 (`lookup(` in a field `mapping`) is left out of the page: it is not decided.
- Open question 8 (values that change on every scrape) is on the page as the sentence "Choose
  labels and values that change rarely", with the mechanism: a changed value is an update in the
  plan.
- The repository example names no Infrahub credential (`package.yml:11-14`); the page says to add
  one, and its own example names `infrahub-token`.
- Histogram `_bucket`, `_sum` and `_count` samples were checked with the parser, like counters:
  `help` and `type` are empty for them.

### Step 9: pre-PR audit

- Factual pass: every claim on the page re-checked against `adapter.py` and the declaration at
  `ed49176`, `validation.py`, `managing-adapters.mdx`, `credentials.mdx`, `write-a-configuration.mdx`,
  `schema-mapping.mdx` and `private-ca.mdx`. Two findings fixed: a table cell said `lookup()` uses
  the first matching sample, where the code keeps the last (`adapter.py:283-292`); and the
  "Unsupported result type" message reaches the reader inside "Prometheus API query failed"
  (`adapter.py:443-447`). One sentence removed, on a field with `reference`, because its effect on
  the reader was not clear from the code.
- Placement pass: file and sidebar entry unchanged, as agreed.
- Customer-data pass: no names, no real hosts; example hosts use `example.com`. The adapter
  repository's fork is not named.
- Voice pass: subject walk 72 entries, 18 rewritten; verb walk 23 entries, 3 replaced; both in
  `dev/specs/docs/integrations-prometheus.checks.md`. Read through for naturalness: the four
  "Registration refuses" and mode-as-actor sentences were the repeated construction, now rewritten.
- Terminology pass: "sync configuration" (plan vocabulary decision 1), "node", "stored credential",
  "Adapter Manager", identifiers checked against the code.
- Corrections ledger: no user corrections this session.
- Overview content: the opening says what the adapter reads and one situation; the situation is
  reasoned and marked with a TODO.
- Thin input: the why-layer is the gap; it is in the PR body as an open question.

Rules read since the last gate: `02-workflow/step-4-create-files.md`,
`01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`,
`01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`,
`01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`,
`01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`,
`02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`,
`01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`. Not read:
`02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md`, because the sidebar and the
URL do not change.

### Step 10: PR description

Draft in `dev/specs/docs/integrations-prometheus.pr.md`, on the skill's headings because the
repository has no pull request template. No pull request is opened.

Rules read since the last gate: `02-workflow/step-10-pr-description.md`,
`02-workflow/step-11-lint-commit-push.md`.

## Sources

1. Scrape record shape: `adapters/prometheus/infrahub_sync_prometheus/adapter.py:204-238`.
2. API record shape: `adapter.py:107-201`; scalar results take the resource name, `adapter.py:448-455`.
3. Example: `examples/prometheus_to_infrahub (node_exporter)/package.yml` in this repository,
   lines 1-14, 29-77, 82-121.
4. `docs/docs/integrations/overview.mdx:24`.
5. API queries, result types and errors: `adapter.py:152-170`, `440-447`.
6. Settings read by the adapter and their errors: `adapter.py:371-425`.
7. Declaration: `adapters/prometheus/infrahub-sync-adapter.json:4-42`.
8. `adapter-role-mismatch`, `undeclared-setting`: `infrahub_sync/configuration/validation.py:65`,
   `76`, `255-281`, `467`.
9. `missing-adapter`: `validation.py:72`; `docs/docs/integrations/prometheus.mdx:27`.
10. `adapter-not-installed`: `docs/docs/integrations/managing-adapters.mdx:430-446`;
    `infrahub_sync/service/failure_cause.py:762-768`.
11. `docs/docs/integrations/managing-adapters.mdx:5-10`, `77-97`.
12. `adapters/prometheus/pyproject.toml:6-14`.
13. `adapters/prometheus/changelog/+prometheus-module-left-sync.changed.md`.
14. `docs/docs/deploy/install/private-ca.mdx:30-42`.
15. `credential-not-used`: `validation.py:67`; `docs/docs/integrations/credentials.mdx:95-98`.
16. `infrahub-sync-adapter.json:26-42`.
17. Authentication sent: `adapter.py:89-95`, `144-150`.
18. URL and endpoint checks: `validation.py:305-348`.
19. `inline-credential-value`: `validation.py:284-303`; `infrahub-sync-adapter.json:21-25`.
20. `mapping:` selects the metric or resource: `adapter.py:466-486`.
21. Record identifier: `adapter.py:38-43`, `488-490`.
22. `examples/prometheus_to_infrahub (node_exporter)/schema.yml`.
23. `lookup` bound to each record: `adapter.py:476-486`.
24. `lookup()` behavior: `adapter.py:306-328`.
25. Current page lines 199-222 and 246-253.
26. Parser: `adapter.py:213-236`; run with the adapter's environment on a counter and a gauge.
27. `setting-contains-credential-material` for a query string: `validation.py:320-330`.
28. `adapter.py:499-531`.
29. Index keeps the last sample: `adapter.py:283-292`.
30. Run with the adapter's environment: `adapter.py:328` (`None` text), `330-346` (`dialer_name`).
31. `docs/docs/reference/schema-mapping.mdx:97`.
32. `infrahub_sync/configuration/credentials.py:61-73`;
    `adapters/prometheus/tests/test_prometheus_client_settings.py:61-73`.

## Round 3 (full pass, 2026-12-10)

All rules of the Start, Research, Plan, Draft, Build and Ship rows were read in this round. Gates are recorded, not presented (the user was not available).

### Gates

- Step 0: kind of work is new feature docs applied to an existing page (code and the plan entry are the only sources). Route: Step 2, 2.5, 2.7, 3. One pull request, this page only.
- Step 2 and 2.5: page read in full at 269 lines; it already follows the adapter template. Findings against code at `origin/main` of the adapters repository (`ed49176`, version 1.0.1):
  1. `adapters sources create` needs an administrator (`docs/docs/deploy/install/adapters.mdx:25-38`); the page said an Adapter Manager or an administrator installs it, with no role for the source. Fixed, as in `nautobot.mdx`.
  2. Link texts did not match the target titles ("Manage adapter versions", "Use custom CA certificates", "Manage stored credentials"). Fixed.
  3. `lookup()` returns the default as text with a `match_path` (`adapter.py:328`, run: `0` gives `'0'`). Added to the argument table.
  4. An empty `match_path` returns the first sample that has a value at `value_path` (`adapter.py:319-324`), not the first sample. Fixed.
  5. A `match_path` without a dot is treated as a value looked up in the label `dialer_name` (`adapter.py:330-346`). Reworded.
  6. `timeout` is the `requests` timeout (connect and read), not a total limit. Reworded.
  7. `url` also refuses a fragment (`validation.py:326`). Added.
  8. The `static` values the limit refers to are fixed `static` values (`reference/schema-mapping.mdx:91`). Reworded.
  9. Transport failures `token_rejected`, `permission_missing`, `system_unreachable`, `system_timeout`, `tls_certificate_rejected` apply to this adapter (`failure_cause.py:226-230`); the page had none. Troubleshooting is now a table like `netbox.mdx`, with these rows and the registration findings `setting-contains-credential-material` and `credential-method-unknown`.
  10. TODO on `1500.0` resolved: `Number` maps to `int` (`runtime_schema/models.py:49`); `model(**data)` is a pydantic model with default validation (`infrahub_sync/__init__.py:857`); run with pydantic 2.12.5, `1500.0` is accepted as `1500`, `1500.5` and a float for a `Text` attribute are refused, and the plan leaves the record out with `wrong_value_type` (`infrahub_sync/__init__.py:874-998`, `create-review-apply.mdx:276`).
- Step 2.7: comparables unchanged (Telegraf, Grafana, Airbyte, the LDAP model page). Still no source for why a team syncs Prometheus data; the TODO stays (Notion questions page, "Why a team syncs this data into Infrahub").
- Step 3: scope is the full rework to the template; the page keeps its placement, headings and anchors (`#requirements`, `#stored-credential`, `#settings`, `#limits`, `#direction` are linked inside the page; no other page links to an anchor).
- Tag: no tag `prometheus/*` exists in `opsmill/infrahub-sync-adapters` (checked with `gh api`); the `TODO(release)` stays.

Rules read in this round: 01-principles/gate-discipline, 02-workflow/step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, 04-infrahub/domain-lifecycles, 01-principles/no-customer-pii, corrections-ledger, 02-workflow/step-3-outline, 04-infrahub/docs-navigation-map, 01-principles/product-terminology, 03-patterns/overview-page-content, 02-workflow/step-4-create-files, 01-principles/voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, 02-workflow/step-6-build-verify, step-8-cross-reference, 01-principles/audit-rigor, spec-drift, 02-workflow/step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push, _checklist.md. Not read: step-5-sidebar and step-7-redirects (no sidebar or URL change); decision-rules, single-page-merge, hub-and-spokes, tutorial-extraction, tutorial-shape-test (read or not needed in earlier rounds; single page, no tutorial).
