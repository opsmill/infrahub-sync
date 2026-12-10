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
