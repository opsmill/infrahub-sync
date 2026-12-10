# Outline: the Webex adapter page (round 2)

Page: `docs/docs/integrations/webex.mdx`. Reference page with short how-to sections, on the adapter
template of the documentation plan (plan lines 418-444; page entry lines 1079-1111). Adapter code is
`adapters/webex/` of `opsmill/infrahub-sync-adapters` at `origin/main` (commit `24dc154`): declaration
version 1.1.1, `sync_versions` `>=3.0.0a1,<4`, source role only. Sync code is this branch (3.0.0a7).

## Gate: work kind (Step 0)

Smaller update to an existing page. The page already follows the template; the code moved since it was
written (version 1.1.0 to 1.1.1, the dependency on `genericrestapi`, the Sync release that reads that
dependency, the failure output). Route: Step 1, 2, 2.7, 3. One pull request for this page (the
coordinator merges). Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`,
`02-workflow/step-0.5-detect-repo.md`. Repository: `infrahub-sync`, docs in `docs/docs/`, Docusaurus,
no redirects mechanism needed (path unchanged, Step 7 skipped), default base `docs/v3-sidebar-sections`.

## Gate: audit (Step 2)

Read the whole page (211 lines) and the neighbours (`integrations/overview.mdx`, `credentials.mdx`,
`deploy/install/adapters.mdx`). No inbound link uses an anchor of this page
(`grep -rn "webex.mdx#" docs/docs`: none). Findings:

- Version 1.1.0 appears in four places; `origin/main` holds 1.1.1 (declaration line 4, `pyproject.toml` line 3).
- One TODO asks for the first Sync release that accepts the dependency on `genericrestapi`. The
  install reads the directory of the lock at the same commit (`git_source.py:35-44`), and the
  declaration bounds the Sync version (`sync_versions`), so no release has to be named.
- Troubleshooting is headed "What you see" and quotes adapter messages as the output of `plan`. `plan`
  prints the error class, `cause:` and `hint:`; the adapter message is in the worker log.
- Two rows quote messages that the registered run cannot reach, because registration refuses
  `auth_method` first (`undeclared-setting`). The message wording on `origin/main` says "package".
- `read_only` is described as "the plan contains no change"; the adapter only sets a diffsync flag.
- Link texts differ from the target titles ("Run a sync", "Manage adapter versions", "Schedule sync runs").
- Overview and credentials pages now list Webex (earlier left-out items are resolved).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

## Gate: comparable docs and gaps (Step 2.7)

Feature class: data sync / integration. Benchmarks (named, not re-read this round; the adapter template
of plan lines 421-443 already records the Meltano and dlt connector pages): Meltano and dlt connector
pages give every connector the same sections, which this page keeps.
Adjacent mechanism a reader may choose instead: the Generic REST API adapter, already named in the
opening. Domain lifecycle (adapter): install, register, plan, apply, rotate the token, remove. The page
covers install, credential rotation and a pointer to remove; deletes are covered in Limits.
Sourceable additions made: version, install facts, `undeclared-setting`, failure output, `read_only` flag, request-count log line.
Not sourceable, kept as TODOs or questions: token kind and lifetime, the first release tag, what a
sync does with an unread peer reference, what a plan lists for `read_only: true`.
No customer names or data used.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`,
`01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Gate: outline (Step 3)

Scope. Asked: bring the page to the standard. Options: (a) fix version and troubleshooting (about 30
lines); (b) also resolve the TODOs from the code and add the new facts (recommended, about 40 lines
changed, page grows from 211 to 221 lines). Recommendation: (b), because (a) leaves a TODO that the
code answers. Left out: the example has no `sync-configuration.yml` (examples are redone elsewhere).

Placement: Integrations, adapter reference page, per the navigation map ("Cross-repo placement",
first row: Sync adapters belong to the Sync repository). Pattern: single page. Interfaces: no tabs.
Every sibling adapter page uses plain CLI snippets, and the three tasks shown (create a credential,
install a version, set a new token) are done in the other interfaces on `credentials.mdx` and
`deploy/install/adapters.mdx`, which the page links.

Section by section (change in this round only):

| Section | After | Source |
| --- | --- | --- |
| Front matter | Add `description`. | The page |
| Direction | Version 1.1.1. | `infrahub-sync-adapter.json` lines 3-4, 6-8 |
| Requirements 1 | Tag `webex/v1.1.1`, Sync range, one install for both projects, private repository, administrator records the source. | `pyproject.toml` lines 6-10, 25-27; `git_source.py:35-44`; `adapters.mdx` lines 240-256 |
| Stored credential | `undeclared-setting` for `auth_method` and the `*_env` settings; no `{env: NAME}`. | `client.py:101-113`; `validation.py:257-283` |
| Settings | Refusal code `undeclared-setting`. | `validation.py:257-283` |
| Resource options | `read_only` sets the diffsync flag `IGNORE`. | `adapter.py:196-197`; diffsync `enum.py` `IGNORE` description |
| Limits | Request counts in the worker log. | `adapter.py:174-179`; `cli.py:2990` |
| Troubleshooting | What `plan` prints, the failure type, a log column, rows for HTTP statuses, settings and identifiers, registration findings. | `cli.py:2058-2086`; `failure_cause.py:273-279, 526`; `client.py:306-321, 397-408`; `adapter.py:110-194` |
| Related | Link texts follow the target titles. | Page titles |

Why-layer: the opening says a team keeps its Webex locations, workspaces and devices in Infrahub with
the rest of its inventory. This is the plan's recommendation (plan line 1086), from the earlier page and
the Product Overview; it is not sourced further. Flagged for the product owner.

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
`01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Draft (Step 4) and checks

Draft rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
`01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`,
`01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`,
`01-principles/failure-modes.md`, `01-principles/checking-prose.md`. Walks: `integrations-webex.checks.md`.
Corrections ledger: none from a user this round.

## Facts re-verified against the code (all claims kept from round 1)

Settings and defaults (`client.py:36-52`), resource options (`client.py:24-33`), retry and delay rules
(`client.py:286-321`), pagination by `Link` (`client.py:424-471`), origin check (`client.py:198-217`),
organization rule (`client.py:181-196`), parent and details (`adapter.py:110-161`), identifier fallback
(`adapter.py:138-141`), identifier check (`adapter.py:189-194`), direction (`adapter.py:33-36`), examples
(`examples/webex_to_infrahub/config.yml`).

## Ship (Steps 5 to 11)

Step 5 and 7 skipped: the path and the sidebar entry do not change. Step 8: no other page links to an
anchor of this page; other pages link to the page itself. Step 9 and 10: the audit is the list above;
the pull request body is the coordinator's. Step 11: lint below; no push.
Rules read since the last gate: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`,
`01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`,
`02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change),
`03-patterns/decision-rules.md` and pattern files (not a new feature or a reorganization).
