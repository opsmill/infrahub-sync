# Outline: Sync from a system with a REST API and no adapter

Page: `docs/docs/guides/rest-api-without-adapter.mdx`. Plan entry: line 2606 of the approved plan ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)). Branch base: `docs/v3-adapter-pages` at 24b945dac.

## Decision

- Kind of work: new feature docs.
- Proposed type and length: how-to guide with one complete example, 80 to 120 lines (plan line 2643).
- Placement: Guides section. Quadrant: how-to. Pattern: single page.
- Pull request scope: one pull request with the other three pages of the group.
- What the research changed:
  - The rewritten Generic REST API page already holds the conditions, the settings, the limits and the troubleshooting ([genericrestapi.mdx:12-30, 137-170, 225-248](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/genericrestapi.mdx#L12)), and a PeeringDB example (lines 86-135). This guide does not repeat them. It is the decision and the path: check the API, then follow the steps, with links for each setting. Without this rule the guide would copy 100 lines of that page.
  - A runnable example now exists: `examples/genericrestapi_to_infrahub/` holds `package.yml`, `schema.yml` and a `config.yml`. The plan says no example can be registered today (plan line 2645); that is out of date for PeeringDB. The new package maps only PeeringDB networks. The page uses the invented in-house inventory API of genericrestapi.mdx:174-209 for the mapping and the PeeringDB package as the registrable example. Whether one example can serve both is a question below.
  - The plan says that a new adapter is added to the Infrahub Sync repository today, and that packaging a team's own adapter is planned (plan lines 2620, 2647). The branch already has "Write an adapter" (`integrations/authoring-adapters.mdx`), which describes installing an adapter from a Git repository, and "Manage adapter versions" (`managing-adapters.mdx`). The genericrestapi.mdx page links to "Write an adapter" for systems that do not fit. The plan's "planned" status for this step is stale or the pages describe unreleased behavior. A question below.

## Reader and situation

- Reader: a person whose source system, such as an in-house tool, an IPAM or a vendor inventory API, has a REST API and no adapter (plan line 2610; [choosing-an-adapter lines 46-58](https://github.com/opsmill/infrahub-sync/blob/7013bdf6/docs/docs/adapters/choosing-an-adapter.mdx)). Reader question: my system has a REST API and no adapter. Can I sync it, and how?
- Situation (sourced, plan lines 2612-2613; [messaging brief](https://app.notion.com/p/821228b830258399b50281ed77efc036), "Alternatives, Custom integration scripts"): teams need data from systems such as ServiceNow, Infoblox or an in-house database. Without an adapter they write a script for each system, with no consistent preview of changes and risk when the author leaves. After the page the team knows whether the Generic REST API adapter reads its system, and syncs it with the same plan, review and recovery as any other source.
- Opening: "To sync a system that has a REST API and no adapter, check its API against three conditions, then describe it in a sync configuration for the Generic REST API adapter. If the API fails a condition, the system needs an adapter of its own."

## Sections

1. Opening, as above.
2. Check whether the adapter reads your API. Three conditions, in the reader's terms, each testable with one `curl` request (genericrestapi.mdx:19-25, 270-281):
   - one `GET` returns all records of one kind, under one top-level key, as a JSON object (not an array);
   - the API accepts one of the authentication methods, or none;
   - each record has an `id` or a key ending in `_id`.
   The adapter sends one request for each mapping entry, follows no link to a next page and sends no query parameter (genericrestapi.mdx:14-17, 230-233; adapter code [adapter.py:107](https://github.com/opsmill/infrahub-sync-adapters/blob/main/adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py#L107), checked locally: one `client.get` for each resource). Consequence stated plainly: an API that returns records in pages gives the sync only the first page. The page says that, with the hint to check the API's response for a `next` link or a count larger than the number of records returned.
   - ServiceNow, Infoblox and internal IPAM systems are named as good fits in choosing-an-adapter lines 46-58, but their APIs split large responses into pages. Product owner confirms (plan line 2646).
3. When the system needs an adapter instead. Four causes: not REST; custom authentication or sessions; records over several pages; transformations beyond Jinja (plan line 2620; genericrestapi.mdx:241-243). Link: "Write an adapter" (see open question 1 on its status). The adapter-from-a-package route is not described until the owner confirms it.
4. Prepare. Four short steps, each a link and one sentence:
   - install the `genericrestapi` adapter ([genericrestapi.mdx:37-61](https://github.com/opsmill/infrahub-sync/blob/docs/v3-adapter-pages/docs/docs/integrations/genericrestapi.mdx#L37); `adapters/genericrestapi` in `opsmill/infrahub-sync-adapters`, version 1.0.1 or 1.1.0, product owner decision);
   - store the API credential, with the fields that `auth_method` needs (genericrestapi.mdx:63-84; credentials.mdx);
   - prepare the Infrahub schema ("Prepare the Infrahub schema");
   - write the sync configuration.
5. Write the sync configuration. The worked example: the source block with `url`, `api_endpoint`, `auth_method`, `credential`, and `response_key_pattern` only when the records are under a key other than the last part of the mapping path; one `schema_mapping` entry with `identifiers` and fields; a `reference` field to link two kinds (genericrestapi.mdx:172-220). Same example as the adapter page or a different one: see question 3.
6. Register, plan, review, apply. Links to the sections of "Run a sync" (`plan-and-apply/running-a-sync.mdx` lines 90, 157, 255, 472). The page tells the reader what to look for in this case: a node count lower than the API's record count points to a paged response or a filter; a plan that fails with `No suitable identifier key found in object` points to a record without an identifier (genericrestapi.mdx:237-238, 262).
7. Related: "Example mappings for the Generic REST API adapter", "Choose an adapter", the Generic REST API adapter page, "Write an adapter".

## Left out of this page, and where it goes

- Each setting in detail, the troubleshooting table and the limits list: the Generic REST API adapter page.
- The environment variables for using the adapter outside the service: removed from pages (the product owner decided that pages do not mention adapter environment variables).
- Combining several API calls into one node: not possible with this adapter; a customer asked for it and the product owner said an adapter can define a lookup function (plan line 2648). Not on the page; listed in questions.
- Building and testing an adapter without the full service: planned for 3.x (plan line 2647).

## Sources

- Plan entry, plan lines 2606-2649.
- `docs/docs/integrations/genericrestapi.mdx` (rewritten), `examples/genericrestapi_to_infrahub/`.
- Adapter code: `opsmill/infrahub-sync-adapters`, `adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py` lines 45, 107, 136-146 (local checkout, commit c1d2b95).
- `docs/docs/integrations/overview.mdx` lines 46-64 (when to use the adapter).

## Open questions

1. Is "Write an adapter" released? `integrations/authoring-adapters.mdx` describes installing an adapter from Git, while the plan says packaging a team's own adapter is planned (plan lines 2620, 2647). The guide's section 3 points to it only if released.
2. Do ServiceNow and Infoblox return paged responses that the adapter cannot read in full? The page lists neither as a good fit until confirmed (plan line 2646).
3. Does the guide use the PeeringDB package as its registrable example, or does someone write and test a second, in-house-style package? The in-house example in genericrestapi.mdx:174-209 was not run.
4. Is the sentence in the opening about "the same plan, review and recovery as any other source" correct for a Generic REST API source on 3.0? The page relies on the Sync pages only for the plan and recovery steps; the capability declaration of the adapter in 3.0 is a plan open question (plan line 1145 for another adapter; not checked for this one).
5. Does a lookup function exist for combining several API calls into one node? Not known; a product statement only (plan line 2648).

## Gate summaries

### Triage (Step 0)

- Kind of work: new feature docs. The framing exists in sources (plan situation, messaging brief). Missing: the status of "Write an adapter" (question 1).
- Route: steps 1, 2, 3.
- Pull requests: one for the whole group.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Audit (Step 2)

- Pages read: `genericrestapi.mdx` in full; `librenms.mdx`; the headings of `running-a-sync.mdx` and `configuration-package.mdx`; the opening and the first lines of `authoring-adapters.mdx`; the Generic REST API lines of `overview.mdx`.
- Finding: the guide risks duplicating the adapter page. Scope decision in "What the research changed".
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Comparable docs (Step 2.7)

- Not run against external documentation, because of the token budget for this task. Said here so it is not taken as done. The class is data sync and integration (Airbyte, Meltano and Fivetran document a low-code connector builder; not read).
- Code accuracy pass: one-request-for-each-resource and the response-key rule checked in the local adapter code; the authentication table, limits and registration findings come from the rewritten page and were not re-checked in code in this outline.
- Adjacent mechanism the reader may choose instead: a dedicated adapter; handled in section 3.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Not read, with reason: `02-workflow/step-2.5-spec-review.md` (plan entries treated as the agreed structure).

### Outline (Step 3)

- Scope: decision page with path; settings stay on the adapter page.
- Placement: Guides, per the plan and the sidebar.
- Pattern: single page.
- Why-layer: sourced, except the plan marks the reader as the product's own description. Customer names in plan sources are not carried into the page.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`.

## Corrections ledger

None.

## Draft gate summaries (Steps 9 and 10)

### Pre-PR audit (Step 9)

- Page written: `docs/docs/guides/rest-api-without-adapter.mdx` (136 lines, 5 TODO comments). Length is 136 lines against 80 to 120 proposed.
- Factual pass: each product claim was re-checked against the rewritten adapter pages, the example packages and `examples/*/config.yml` files, and the adapter source in `opsmill/infrahub-sync-adapters` (`adapter.py` lines 107 and 136-146 for the one-request-per-mapping and response-key rules). Facts with no source are TODO comments, not prose.
- Placement pass: the file is at the path the outline proposed. The sidebar entry is not added; it is listed in `dev/specs/docs/guides-b.pr.md`.
- Customer-data pass: no customer names, people or real hostnames in the page; examples use `example.com` and the shipped example packages.
- Voice failure-mode pass, terminology pass and corrections-ledger sweep: run; `guides-rest-api-without-adapter.checks.md` holds the two walks with their counts. Vale reported 0 errors and rumdl reported no issues.
- Thin-input tell: where the situation is reasoned and not sourced, a TODO comment marks it for the product owner.
- Rules read since the last gate: `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and the redirects are changed once at merge, per the drafting brief).

### PR description (Step 10)

Written once for the group at `dev/specs/docs/guides-b.pr.md`.


## Second pass (2026-12-10), branch `docs/page-guides-rest-api-without-adapter`

Kind of work: smaller update to an existing page (the page exists and its framing is in the plan). Route: Step 1, 2, 2.7 (lightweight), 3. One page, one commit series; the coordinator merges.

### Audit findings and what changed

| Section | Finding | Change | Source |
|---|---|---|---|
| Front matter | No description | One-sentence description added | page |
| Prepare step 1 | Tag 1.0.1; adapter is 1.1.0 | `genericrestapi/v1.1.0`, TODO(release) kept; adapter source recorded by an administrator first | `infrahub-sync-adapters` origin/main `infrahub-sync-adapter.json` version 1.1.0; `deploy/install/adapters.mdx#record-an-adapter-source` |
| When the system needs an adapter | A top-level JSON array was not listed | Added: it fails the plan as `internal_error` | adapter.py:155 (`response_data.get`), genericrestapi page limits |
| Same section | TODO on whether "Write an adapter" is released; link text wrong | Resolved: `automate/build-an-adapter.mdx` ("Build an adapter") exists, describes install from Git; `adapters install` takes `--source`, `--ref`, `--directory` | `cli` help of `adapters install`; build-an-adapter.mdx:1-25 |
| Check section | TODO on ServiceNow and Infoblox paging | The page names no system; comment removed, question kept in the questions file | plan line 2646 |
| Register, plan and review | Signs relied on a plan "holding fewer nodes"; the second sign quoted the adapter's exception text | First sign now the `source_read` line of `runs show`; second sign is the failure type `record_load_failed` | `create-review-apply.mdx:76-98`; `infrahub_sync/__init__.py:428-447, 885-888`; `service/failure_cause.py:449, 671-676`; `cli.py` `_echo_failure_record` |
| Register, plan and review | Link text "Run a sync" does not match the page title | "Create, review and apply a plan"; register and check commands added with the roles that need them | `mapping/register-and-validate.mdx`; facts of the earlier rounds |
| Example | TODO said the example was not run | Now parsed with `parse_sync_configuration` (checksum computed); still not registered against an API, TODO reduced | `infrahub_sync/configuration/models.py:963` |
| Length | 136 lines against 80 to 120 | 148 lines with the added commands; the plan's range is a recommendation, and the added lines are the register commands and the adapter source sentence | plan line 2643 |

### Gate summaries (this pass)

Triage: smaller update. Route 1, 2, 2.7 (lightweight, scoped to the page), 3. Pull requests: one. Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Audit (Step 2): whole page read; neighbours read: the revised genericrestapi page (branch `docs/page-integrations-genericrestapi`), `integrations/overview.mdx`, `guides/overview.mdx`, `create-review-apply.mdx` 38-230, `build-an-adapter.mdx` opening. Findings in the table above. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Spec review (Step 2.5): the plan entry (lines 2606-2649) and the earlier outline were checked for structure; no structural change. Rules read: `02-workflow/step-2.5-spec-review.md`.

Comparable docs and code (Step 2.7): comparable external documentation was not read in this pass (single-page how-to whose structure the plan fixes; the model page is `webhooks/custom-transformation.mdx` of the Infrahub docs, not read). Code accuracy pass done against the adapter source on `origin/main` (adapter.py, declaration), `rest_api_client.py`, `infrahub_sync/__init__.py` (record load), `failure_cause.py`, CLI help of `adapters install`, `credentials create`, `configs register`. Domain lifecycle of adapters: install, version, remove, record a source; the page covers install and links the rest. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Outline (Step 3): scope = fix the facts and the failure signs, keep the structure. Placement unchanged (Guides, how-to, single page). Why-layer unchanged and still reasoned (TODO kept). Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`.

Pre-PR audit (Step 9): see the checks file. Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with reason: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change on this page), `03-patterns/overview-page-content.md` (the page is a how-to, not an overview).
