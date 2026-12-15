# Outline: Sync the public NetBox demo into Infrahub

Page: `docs/docs/tutorials/netbox-demo-to-infrahub.mdx`. Plan entry: plan.txt line 894. Pattern: scenario tutorial, one running example (the NetBox demo into the branch `netbox-import`), a check after each step, a summary and next steps. Round 2: the page was rewritten in an earlier round; this round re-reads every rule file and re-checks every statement against the code.

## Step 0 gate: kind of work

- Kind of work: improvement to an existing page, with a whole-page audit. The framing exists in the plan (plan.txt lines 894-935).
- Material: the code at the branch head, the plan entry, the NetBox adapter page, `docs/docs/history-and-recovery/recover.mdx`. Nothing missing that blocks the work.
- Route: Step 1, 2, 3 (no outline from the user; the plan entry is the approved structure and is read at Step 2.5).
- Pull requests: one, made by the coordinator (this agent does not push).
- Git remote: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar `docs/sidebars.ts`, base `docs/v3-sidebar-sections`, build `pnpm run build`, lint `uv run rumdl check`. No redirects mechanism is touched (the page path does not change); Step 5 and Step 7 are skipped by name for that reason.
- Rules read since the skill started: `SKILL.md`, `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

## Step 2 gate: audit of the whole page

Page: 395 lines before this round.

1. Opening, prerequisites, warning: sound. The Python range 3.11 to 3.13 matches AGENTS.md.
2. Step 1: the Infrahub Compose file facts are verified against https://infrahub.opsmill.io: the default admin token `06438eb2-8019-4776-878c-0941b1f1d1ec`, the default password `infrahub`, and the port mapping `8000:8000` (all interfaces).
3. Steps 2 to 7: commands match `tasks/dev.py` (`--infrahub-network`, line 1239; the message `Stored the credentials the shipped examples name`, line 865; the token `infrahub-sync-dev-token`, line 118; API address `http://127.0.0.1:8001`, line 100) and `infrahub_sync/cli_adapters.py` (`install --source --ref --directory --reason`, lines 543-546), `cli_adapter_access.py` (`sources create --address`, line 211).
4. Step 8 and 9: `plan` and `apply` options match `infrahub_sync/cli.py` lines 2293-2296 and 2394-2396; `runs plan --detail` line 2875.
5. Step 10: the Infrahub web interface labels (branch selector, **Proposed changes**, **+ Create a proposed change**, **Create**) are in the Infrahub repository, not this one. Not verifiable here; marked with a TODO.
6. Example mapping adjustments (VLAN name prefix, `PP:` filter, rack name prefix) match `examples/netbox_to_infrahub/sync-configuration.yml` lines 163, 281-284, 578-595.
7. "When a run fails" is wrong at this branch head. It says that the CLI prints the phase and outcome but not the error. `docs/docs/history-and-recovery/recover.mdx` line 22 and `infrahub_sync/cli.py` lines 2058-2086 show that the commands also print `<stage> failed: <ErrorClass>`, a `cause:` line and a `hint:` line, and that `runs logs` prints the log of the run. The section sent the reader to the Prefect UI first. This round it starts with the CLI.
8. Tutorial shape: Step 1 to 10 headings, one running example, checks, a summary and a next-steps section.

No other page links to a heading of this page (grep of `netbox-demo-to-infrahub.mdx#` in docs/docs finds none). Anchors are kept.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `01-principles/tutorial-shape-test.md`, `01-principles/steps-vs-sections.md`.

## Step 2.7 gate: comparable docs and gaps

- Comparable docs not read this round: the Step 2.7 benchmark (Airbyte, Meltano) is for new feature docs; this is an improvement to an existing tutorial whose structure is fixed by the plan. Skipped by name. Code accuracy pass done (see Step 2).
- Domain lifecycle: the domain is a first sync. Operations a reader meets: register, plan, verify, apply, sync, resume, cancel. The page covers register, plan, apply, sync and links to recovery. `verify` is not in this tutorial; the plan page covers it. Left out on purpose: the tutorial writes to a throw-away branch.
- Sourceable gaps: how to read the failure of a run with the CLI (added).
- Questions only the user can answer: the release tag of the NetBox adapter (kept as a TODO); whether the Sync service starts from the container image (kept as a TODO); the Infrahub web interface labels (new TODO).

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Step 3 gate: outline and decisions

- Scope: the change that was asked for is a re-check of the existing rewrite. Recommended scope: fix "When a run fails" (wrong claim), add the Infrahub UI TODO, refresh the front matter, keep the rest. Reason: everything else matches the code.
- Placement: Learn-style tutorial under `docs/docs/tutorials/`, as the plan says; no move. Per the navigation map (Learn: scenario-shaped tutorials only).
- Pattern: scenario tutorial; the shape test passes (one scenario, running example, check after each step, closing summary).
- Why-layer: the opening says what the reader has at the end and why each step is done once with real data. Sourced from plan.txt lines 898-900.
- Pull request scope: one pull request, merged by the coordinator.
- Left out and why: moving "When a run fails" and the troubleshooting section to the deploy pages (the plan leaves the destination undecided; another group owns those pages). Answered: both sections stay with the tutorial, user decision 10 December 2026.

| Section | Today | After |
|---|---|---|
| When a run fails | The CLI prints the phase only; go to the Prefect UI | The CLI prints the error class, cause and hint; `runs show`, then `runs logs`, then the Prefect flow run named by `prefect_flow_run_url` |
| Step 10 | Unmarked web interface labels | Same text, TODO for the labels |
| Front matter description | One sentence | Same sentence, shortened |

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.

## Draft gate (Step 4)

Rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`.

## Open items

- TODO(release): the branch `feature/v3-develop` in the clone command.
- TODO: Sync service from the container image or a checkout (open question 14).
- TODO: the tag `netbox/v1.0.1`; no `netbox/*` tag exists in the local copy of `opsmill/infrahub-sync-adapters`.
- TODO: Infrahub web interface labels in step 10 (Infrahub repository).
- Answered: where "When a run fails" and "Troubleshooting" live. They stay with the tutorial, user decision 10 December 2026; the TODO comment is removed from the page.
