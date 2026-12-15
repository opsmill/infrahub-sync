# Outline: Try Infrahub Sync with the NetBox demo

Page: `docs/docs/get-started/demo.mdx`. Plan entry: plan.txt line 756. Kind of work: rewrite of an existing page. Pattern: short tutorial with no setup choices (plan.txt line 758); model page: Infrahub `overview/quickstart.mdx`.

## Decision

- Reader: an engineer who evaluates Infrahub or Infrahub Sync, has Docker and wants to watch a sync plan and apply realistic data (plan.txt lines 760-762).
- Length target 100 to 150 lines (plan.txt line 787). The old page has 311 lines.
- One start only: the local demo. The section "Prepare a Sync service you already run" (old lines 109-187) is a second start with its own prerequisites. The plan sends it to the CLI reference (plan.txt line 786). The CLI reference entry for `demo prepare netbox` (`docs/docs/reference/cli.mdx` lines 992-1035) already states the stored credentials, the adapter install, the addresses and the Linux note, so the page keeps one sentence and a link.

## Facts checked at the branch head

1. `uv run invoke dev.demo` starts the `demo` preset, installs the NetBox adapter from `opsmill/infrahub-sync-adapters` through the adapter source `opsmill` at a pinned commit, then runs `demo prepare netbox` and prints the next commands (`tasks/dev.py` lines 1707-1731). The old page did not mention the adapter install; the new page does, because registration is refused without an active version (`docs/docs/integrations/netbox.mdx` lines 23-39).
2. The import branch is `netbox-demo-1` (`tasks/dev.py` line 223). Web interface address `http://127.0.0.1:8001`; the `admin` password is `ADMIN_ACCOUNT_PASSWORD`, by default `infrahub-sync-dev-password` (`tasks/dev.py` line 119; output at lines 1690-1694).
3. Start run, "Destination branch", "Plan for review", "Create plan", "Apply" (`frontend/src/features/runs/StartRunDialog.tsx` lines 55, 184, 312-325; `RunActions.tsx` line 483).

## Sections

1. Opening: what the reader has at the end (plan, apply, view, plan again, remove).
2. Before you start: Docker, Git, uv, Python 3.11 to 3.13, no other Infrahub Sync development stack on the machine.
3. Start the demo: clone, install, `dev.demo`, read the output.
4. Create a plan: tabs for the web interface and the CLI (`groupId="interface"`).
5. Review the plan and apply it: tabs.
6. View the imported data in Infrahub.
7. Create a plan again and see that it lists no creates.
8. Remove the demo.
9. Next steps.

## Removed or moved (plan.txt lines 786, 790)

- Dated measurements (old lines 78-79 and 239-240): removed. No source gives a current value.
- "Send feedback" (old lines 289-299): removed.
- "Connect the command line to the Sync API" (old lines 189-211): the two `export` lines the demo prints stay in the output block; the general text belongs to "Install Infrahub Sync", which has the section `connect-the-cli-to-the-sync-api`.
- "When a run fails" (old lines 282-287): points to the tutorial's section, which the plan sends to "Recover a failed sync". The demo links to `history-and-recovery/recover.mdx`.
- "Run the demo again" (old lines 265-280): shortened to what a reader needs to plan again from the start.
- Kubernetes note (old lines 207-211): removed with the second start.

## Open items

- The plan wants one Docker Compose command that downloads the container image (plan.txt line 769; answer of 2 December 2026). The code at this branch head has no such command; the demo still needs a copy of the source. The page keeps `dev.demo` and carries a TODO.
- `opsmill/infrahub-sync-adapters` is private at this commit (`tasks/dev.py` lines 1387-1388); the page carries a TODO.

## Round 2: full process on the existing rewrite

### Gate: what kind of work (Step 0)
A rewrite that already exists is checked again as a smaller update to an existing page: one page, the framing exists, the sources are the code and plan.txt line 756. One pull request (the coordinator merges). Route: Step 1, 2, 2.7, 3 (no recommendations document beyond the plan entry).
Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Gate: audit (Step 2)
Read in full: `docs/docs/get-started/demo.mdx` (161 lines), the plan entry (plan.txt lines 756-792), the earlier outline and checks. Neighbours: `tutorials/netbox-demo-to-infrahub.mdx` (the tutorial the page links to; line 246 says the same about a second plan), `reference/cli.mdx` lines 992-1039, `plan-and-apply/create-review-apply.mdx`. Inbound links: none use an anchor of this page (grep "demo.mdx#" found nothing).
Weak spots found: (1) the apply steps omitted the typed branch confirmation and the left-out confirmation that the Apply dialog and `apply --confirm-left-out` require (`RunActions.tsx` 296-312, 427-445; `cli.py` 2397-2401); (2) "takes several minutes" and "the task downloads the dataset" have no source; (3) the output block hides that the Infrahub token is the public development token by default (`tasks/dev.py` 1546-1548); (4) "builds the Sync service image from your checkout" is true only when the image is missing or stale (`dev.py` 1012-1016) and the task also fetches a submodule (`dev.py` 1489-1493); (5) the CLI plan summary is `run_id`, `plan_checksum`, `operations`, and counts by action and by kind (`cli.py` 1958-1978), not "for each kind"; (6) "deletions" differs from the section's term "deletes"; (7) the example branch `netbox-demo-3` has no source and names no reason.
Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

### Gate: comparable docs and gaps (Step 2.7)
Class: a quickstart of a data sync tool. Comparables named in the plan: the Infrahub quickstart (`overview/quickstart.mdx`, plan.txt line 759). Code accuracy pass: UI labels, CLI options, defaults and the demo task output were read in the code (files above). Domain lifecycle (plan and apply): the page covers create plan, review, apply, plan again, remove; recover is a link. Adjacent choices: install and first sync are linked under Next steps.
Gaps not sourceable: how long the first start takes; the container-image start (open question 14); the release tag; whether the adapters repository is public. They stay as TODOs.
Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Gate: outline (Step 3)
Scope: the requested change (a check against the code, about 12 changed lines) is the recommended scope; the structure of the nine sections stays, because it follows the plan entry. Placement: Get started, tutorial, unchanged (navigation map: Get started holds the quickstart-style pages). Pattern: single page. Pull request: one.
Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.
Not read, with the reason: `03-patterns/overview-page-content.md` (the page does not introduce a capability), `03-patterns/comparison-page.md` (not a comparison page), `03-patterns/decision-rules.md` and the pattern files (no new pattern; the page exists), `01-principles/tutorial-shape-test.md` (the placement is not in question), `02-workflow/step-2.5-spec-review.md` (no recommendations document), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change).

### Gate: audit before the pull request (Step 9)
Factual pass: each statement of the page was checked against the code listed above; changes made are the seven in the audit list. Placement pass: path and section unchanged. Customer-data pass: no names, addresses are RFC-neutral loopback addresses. Voice pass and naturalness read: see the checks file. Terminology pass: "sync configuration", "node", "deletes". Corrections ledger: no user corrections in this session; the rule "no figurative verbs" was applied to the new text.
Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
No pull request is opened: the coordinator merges.
