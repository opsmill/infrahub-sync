# Outline: Supported platforms and limits (`docs/docs/deploy/install/platforms-and-limits.mdx`)

Plan entry: plan.txt line 2921. Page type: reference. Kind of work: rewrite (old page 61 lines). The user is not available; each gate is written here.

## Gate summaries

- Step 0, triage: reorganizing and correcting an existing reference page; title unchanged; one pull request. Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
- Step 2, audit: the page was read in full. Findings: (1) the line on a single peer was wrong (`plan/derive.py` 618-682 removes the peer of an optional relationship; `tests/integration/test_infrahub_one_peer_clear_integration.py`); (2) the table says 1.10.6 but the development stack, the nightly suite and the one-peer integration test run 1.11.9; (3) "not from an automated compatibility test" is false for Infrahub and NetBox 4.7 (`workflow-nightly-e2e.yml`, `.github/scripts/nightly_e2e.py` from-netbox, `development/netbox/docker-compose.netbox.yml`); (4) the Size section named no limit although the code names two; (5) the nightly Compose suite runs on arm64 (`workflow-nightly-e2e.yml` 255-257), which sits against "only amd64". Inbound anchors kept: `measured-versions`, `product-limits`. `tests/compose/test_documentation.py` reads this page and needs the phrase "Compose 2.24 or later". Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.
- Step 2.5 and 2.7: the plan entry is the approved structure. Comparable page: Infrahub `hardware-requirements.mdx` (named in the plan). Code accuracy pass: platforms (`ci-docker-image.yml`, `docker-compose.yml` lines 4-5), Kubernetes (chart PR #129 `values.yaml`, `postgresql.yaml`, `object-store.yaml`; spec 018 `verification.md`), limits (`plan/derive.py`, `product_store/bundle.py` 54 and 115-142, `service/checkpoints.py` 84-110, `client/client.py` 136 and 2160, `service/apply_guard.py` 50, `service/schedules.py` 1528). Domain lifecycle check: a sync's operations (plan, apply, delete, schedule, upgrade, size) each have a limit line. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.
- Step 3, outline: see the table. Scope: the full rework (all sections). Placement unchanged: Deploy > Install. Pattern: single page. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`. Not read, with reason: `03-patterns/overview-page-content.md` and `comparison-page.md` (the page introduces no capability and is not a decision page).

## Reader and situation

- Reader: a person who checks whether Infrahub Sync fits their environment before installing it, or checks a limit after a sync did something they did not expect.
- Reader question: does it run on my platform, which versions were tested, and what does it not do?

## Sections

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Platforms | both architectures published and smoke tested; nightly deployment test on both; only amd64 on a clean server (TODO conflict); Compose 2.24; Docker Desktop untested | `ci-docker-image.yml`, `docker-compose.yml` 4-5, workflow-nightly-e2e.yml |
| 2 | Kubernetes (`#kubernetes`) | one API and one worker tested; local cluster only; Ingress/Gateway API not tested on a cluster; OpenShift not tested; UIDs 10001, 70, 65532 | chart PR #129 values and templates; spec 018 verification |
| 3 | Tested versions (`#measured-versions`) | table with a column for how each was tested: Infrahub 1.11.9, NetBox 4.7 (automated); NetBox 4.6.10 with Infrahub 1.10.6 and Nautobot 2.4.41 with `depth: 1` (manual) | code pins; old page |
| 4 | Limits of what a sync does (`#product-limits`) | deletions never applied; only mapped fields written; empty optional relationship removes the peer, required is left out; one write per configuration; branches only on Infrahub; schedule target; no notification | `plan/derive.py`, `apply_guard.py`, `schedules.py` |
| 5 | Limits of the installation | no in-place migration, no backup or restore, no verified upgrade or return | `upgrade.mdx` |
| 6 | Size | 64 MiB plan checkpoint, fails at the plan stage; 16 MiB client reply; 88,000-record report | `bundle.py`, `client.py` |

What the research changed: the single-peer line is corrected; the tested-versions table gains a "how" column because two of its rows are now automated; four limit lines are added from the code.

## Open points

- Whether a fresh arm64 server was tested, and whether the nightly workflow runs on a fixed schedule (TODO in page).
- Infrahub version of the manual NetBox run (1.10.6) against the pinned 1.11.9 (question already in the Notion list).
- Record count at which a plan reaches 64 MiB; whether the limits change before 3.0 (already in the Notion list).
