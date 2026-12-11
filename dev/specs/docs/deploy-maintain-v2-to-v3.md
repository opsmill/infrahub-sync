# Outline: Move from V2 to V3 (`docs/docs/deploy/maintain/v2-to-v3.mdx`)

Plan entry: plan.txt line 3169. Page type: how-to. Kind of work: reorganizing and correcting an existing page (a rewrite that an earlier round drafted; 183 lines before this round). Target length: 120 to 200 lines.
The user is not available: each gate below is a summary, and work continued after it.

## Gate 1: triage

- Kind of work: a smaller update with a full re-check, because the earlier draft was already restructured and the plan entry is the approved structure. The reading and the checks of a full pass still ran.
- Inputs: the plan entry, the page, the code at the branch head, the V2 code at `origin/main`, the adapters repository at `origin/main`.
- Route: Step 1, 2, 2.5, 2.7, then 3.
- Pull requests: one; the coordinator merges. Local branch `docs/page-deploy-maintain-v2-to-v3`.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, `pnpm run build`; Step 7 (redirects): the page path does not change, so no redirect.

Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

## Gate 2: audit of the page (Step 2)

Read the whole page (183 lines), the plan entry (lines 3169 to 3228), `register-and-validate.mdx`, `adapters.mdx`, `external-schedulers.mdx`, `peering-manager.mdx`, `infrahub.mdx`, `upgrade.mdx`, the vocabulary file, `tests/compose/test_documentation.py` (reads the headings and rows of "Wrapper equivalents").

Findings, with the code that decides each:

| Where on the page | Finding | Source |
| --- | --- | --- |
| "Check what can move", first bullet | Wrong. `configs convert` does not refuse a `store` block: it leaves it out and lists it under `Dropped` (run on a test file, exit 0). Registration refuses `store` only in a hand-written sync configuration (`reference/config.mdx` line 135). | `conversion.py` 313-318, 474-475 |
| "Check what can move", second bullet | Incomplete. An `adapter:` value that names the module of the V2 adapter with the same name (`infrahub_sync.adapters.<name>`) is accepted with a note. Any other value is refused. `adapters_path` is dropped, not refused. | `conversion.py` 503-512, 535-540 |
| Step 6 and table | "An administrator creates each stored credential" is incomplete: a Credential Manager or an administrator does. | `documentation-vocabulary.md` 183, 210; `credential_admission.py` 119-120 |
| Step 2 | Any account reads the adapter declarations (`READ_ADAPTERS`, `adapters.mdx` line 29). Correct, kept. The command reads the declaration of the active version; an installed version that is not active is refused as not registered. | `conversion_declarations.py` 141-158 |
| Refusals list | "A file that is already a 3.0 sync configuration" exits with status 2, not 1. "A `${NAME}` placeholder that the command cannot resolve" mixes two cases. The list omits a value that is a mapping or list, and registration checks that fail. | `cli.py` 1394-1418, `conversion.py` 569-582, 839-841, 983-993 |
| Peering Manager paragraph and TODO | Answerable: a V2 project that writes to Peering Manager converts when the active version of `peeringmanager` declares the role `destination`. The adapters repository declares it from 1.2.0 (1.1.0 declares `source` only). | adapters repo `origin/main` `adapters/peeringmanager/infrahub-sync-adapter.json`, commit `ae2d9df`; `conversion.py` 501-502 |
| Prefixes and IP addresses | Correct. Missing: with a destination other than Infrahub the command adds a note and reads no schema; a refused anonymous read leaves the file unchanged and adds a note. Validation against the destination (`configs check --branch`) reports the same defect as `destination-schema-mismatch` before a plan. | `cli.py` 1151-1165, `conversion_live_schema.py` 178-201, `schema_validation.py` 253-289 |
| "Run syncs from a scheduler" | `sync` without `--yes` and without an interactive terminal exits with status 2 (the page says only "refuses"). `--config` and `--version` are required. A plan that leaves out records writes nothing and exits 1. The page "Start syncs from cron, CI or an orchestrator" covers this and is not linked. | `cli.py` 2334-2386; `external-schedulers.mdx` 81-85 |
| Table "Where each V2 task is documented now" | Keyed by task, not by V2 command. V2 had `list`, `diff`, `sync`, `apply`, `generate`. | `origin/main` `infrahub_sync/cli.py` lines 77, 86, 166, 295, 355 |
| "Wrapper equivalents" | About an earlier 3.0 alpha, not about V2. "The administrator password that `secrets/` held" is the PostgreSQL administrator password (`secrets/postgres-admin-password` in revision 50a37242). The headings and rows are read by `tests/compose/test_documentation.py`. | revision 50a37242 `deploy/compose/infrahub-sync-compose` line 20 |
| Opening | "move them to 3.0 with this page" refers to the page. "Nothing that V2 stored carries over" does not say what V2 stored (a local cache of plans, generated code). | `origin/main` `cli.py` 295-304; `utils.py` 74-90 |
| Web interface | A dropped V2 file is refused with a message that names `configs convert` and says that conversion in the web interface is planned for a later release. Not on the page. | `frontend/src/features/configurations/configuration-review.ts` 26-27; `config_routes.py` 143-148, 214-223 |
| Link text | "Manage adapter versions" is not the title; the title is "Install and manage adapters". | `adapters.mdx` line 2 |

Inbound links that must keep working: `#move-a-v2-configuration-to-v3` (3 pages), `#configurations-that-the-command-refuses` (`peering-manager.mdx`), `#wrapper-equivalents` (`ai-agent.mdx`), the page path (sidebar, `docusaurus.config.ts` redirect from `/v2-to-v3`, `readme.mdx`, `install.mdx`, `upgrade.mdx`, `rest-api-examples.mdx`, `infrahub.mdx`).

Tutorial shape: none; a dependency-ordered how-to, so numbered steps are right (`steps-vs-sections`).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

## Gate 3: comparable docs and gaps (Steps 2.5 and 2.7)

- Spec review (2.5): the plan entry is the approved structure. Placement: "Deployment and management > Maintain and upgrade" fits the navigation map. No hub, no spokes. One decision for the coordinator: the manual conversion steps in `register-and-validate.mdx#convert-a-configyml-file` stay there as a short fallback or go; see "Decision" below.
- Benchmarks: Meltano's migration pages and Airbyte's upgrade pages order the work as check, convert, verify the first run; this page already does. The plan names the Infrahub upgrade overview as the model for "before you start, then the steps".
- Sourced additions: the `store` correction, the adapter-key rules, the role of each step, the report headings, exit statuses, the web interface refusal, validation before the first plan, the V2 command table.
- Domain lifecycle (conversion): convert, register, plan, apply are on the page. What a version of the configuration does after the move (a later change registers a new version; `configs version`) is on the register page and linked.
- Questions already in the Notion list (not asked again): users convert themselves or Infrahub Sync converts; the web interface warning; 3.0 or 3.1; removing "Wrapper equivalents".
- New question: none that blocks the page; see the questions file.

Rules read since the last gate: none new.

## Decision: where the manual conversion steps live

The command writes everything the manual steps list (credential names, addresses, rejected settings, group names), so a second route on this page repeats and drifts. This page holds the command route only. The six manual steps stay on `register-and-validate.mdx` as a fallback for a reader who cannot reach the Sync API; the plan says to remove them, so the coordinator decides. This page does not edit that page.

## Gate 4: outline (Step 3)

Scope: the requested rewrite is done; this round corrects the facts above and answers the Peering Manager TODO. Left out: a full list of V2 keys (reference pages), release checks, ticket IDs.

| # | Heading | States | Source |
| --- | --- | --- | --- |
| 1 | Opening | V2 project, no in-place move, what is not used (cache, generated code), the V2 docs stay under the version menu | plan 3175-3185; `origin/main` cli |
| 2 | How 3.0 differs from V2 (table) | seven areas, including the interfaces | docker-compose.yml, cli.py |
| 3 | Check each project before you convert it | `store` dropped; `adapter:` rules; active version needed; Infrahub needs none | conversion.py |
| 4 | Move a V2 configuration to V3 `{#move-a-v2-configuration-to-v3}` | numbered steps with the role of each step | cli.py, vocabulary |
| 5 | Prefixes and IP addresses | `--live-schema` behavior and its limits; validate before the first plan | conversion_live_schema.py |
| 6 | Configurations that the command refuses `{#configurations-that-the-command-refuses}` | corrected list, exit statuses, Peering Manager answer | conversion.py |
| 7 | Read the first plan against the data that V2 wrote | replace-set, mapped fields only, deletions listed | derive.py 848-852 |
| 8 | Replace V2 cron entries | `sync` needs `--config`, `--version`, `--yes`; exit statuses; links | cli.py 2334 |
| 9 | Where each V2 task is documented now | table by V2 command | origin/main cli |
| 10 | Wrapper equivalents `{#wrapper-equivalents}` | kept for the test and `ai-agent.mdx`; says it is for 3.0 alpha readers | tests |

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-4-create-files.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `03-patterns/overview-page-content.md` (the page is a how-to, not an overview), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change).
