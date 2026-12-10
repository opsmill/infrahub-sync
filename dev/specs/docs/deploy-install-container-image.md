# Outline: Container image (`docs/docs/deploy/install/container-image.mdx`)

Plan entry: plan.txt line 2755. Page type: reference. Kind of work: rewrite of an existing page (235 lines before the first round, 190 before this round).
The user is not available. Each gate is recorded here and the work continues.

## Gate: Step 0 triage

- Kind of work: a smaller update to a page that an earlier round already rewrote, with a re-check of every statement against the code. It adds no page and moves no content to another page.
- Missing material: the plan entry gives the reader, the question and the situation (marked as recommended by Claude). No source describes the situation of a team that runs containers under a security policy. The page does not state it as fact.
- Route: Step 1, 2, 2.5, 2.7, 3. One pull request, merged by the coordinator.
- Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
- Repository check (Step 0.5): `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, `docs/sidebars.ts`, no redirects mechanism needed (the path does not change), base branch `docs/v3-sidebar-sections`, build `cd docs && pnpm run build`.

## Gate: Step 2 audit

Read the whole page (190 lines), the Dockerfile (`development/Dockerfile`), the release workflows (`.github/workflows/ci-docker-image.yml`, `workflow-publish.yml`, `trigger-release.yml`), `docker-compose.yml` and the neighbouring pages (`platforms-and-limits.mdx`, `adapters.mdx`, `overview.mdx`, `configure.mdx`).

Findings, each with the section and what is wrong:

| Section | Finding |
| --- | --- |
| Opening | Names the Sync API, the worker, the start-up jobs, the CLI and Python. The image also starts the Prefect server (`docker-compose.yml` 184-194, `service/prefect_server.py`) and holds the web interface that the Sync API serves (`Dockerfile` 177-178, 184). Both are missing. |
| Pull the image | Correct (`workflow-publish.yml` 9-11, 132-172; `release-publish.yml`; `trigger-release.yml` 9-28). The word "moves" for a tag is the registry term and not the plain meaning. |
| Choose an image | Correct (`docker-compose.yml` 15-19, 185). "A Compose file ... can expect" gives a file an action it cannot perform. |
| Start each part | The table leaves out the Prefect server. The row "prepares the deployment" does not say what the job does (`service/deploy.py`: applies the service deployment to the Prefect work pool named by `INFRAHUB_SYNC_SERVICE_WORK_POOL`). The row for the second job does not say what it creates (`service/bootstrap.py` docstring). The table gives no hint that each command needs the settings of an installation. |
| Writable paths | Correct (`Dockerfile` 143-154, 180-187; `docker-compose.yml` 45-51). "arrives owned by root" is figurative. |
| Prefect API authentication | Correct (`docker-compose.yml` 76-80, 208-218; `service/worker.py` 111-155, 164-190). |
| Adapters | Correct (`maintained_adapters.json` is empty; `plugin_loader.py` 40; `spec 031` lines 132-141). The link text "Manage adapter versions" differs from the title of the linked page, "Install and manage adapters". |
| Labels | Correct for the three labels that the release workflow sets (`workflow-publish.yml` 173-176). The published image can carry more labels. |
| Verify | Correct (`ci-docker-image.yml` 308-415; `workflow-publish.yml` 178-230 gives the identity and the `refs/tags/` form, and the release notes repeat the commands). |

Inbound links to this page that must keep working: anchors `#choose-an-image` (from `deploy/troubleshoot.mdx`, `deploy/install/configure.mdx`, `deploy/maintain/upgrade.mdx`) and `#prefect-api-authentication` (from `deploy/install/configure.mdx`, `deploy/observe/logs.mdx`). The heading "Supported platforms" is linked by `platforms-and-limits.mdx` without an anchor.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

## Gate: Steps 2.5 and 2.7 (benchmark, code accuracy, gaps)

- Structure check against the plan entry (Step 2.5) and the navigation map: the page is a reference page in Deployment (Install and configure). It is placed as the plan says. No missing spoke: the build instructions belong to the contributor documentation (plan line 2797).
- Benchmark (Step 2.7): the plan names the model page "Image signing and SBOM" in the Infrahub documentation (what a bill of materials is, how OpsMill signs, how to verify with cosign). The Compose and Kubernetes documentation of data sync and integration tools (Airbyte, Meltano) is the class. The page already has the three parts that a security review asks for: the tag, the paths and the verification.
- Code accuracy pass: every command, path, tag rule, label, workflow step and setting on the page was compared with the files listed in the audit. Two omissions were found (Prefect server and web interface in the image) and the rest agrees.
- Domain lifecycle (Step 2.7): the operations of an image are pull, pin, start each part, restrict, verify and upgrade. Upgrade is on `deploy/maintain/upgrade.mdx`, which links here. The page names it as elsewhere only through the link in "Choose an image".
- Gaps:
  - Sourceable: the Prefect server and the web interface; the job descriptions; the labels list. They are added.
  - Not sourceable: when the Infrahub adapter moves to `opsmill/infrahub-sync-adapters` (the spec says it will; no release date is given). The TODO stays.
  - Not sourceable: whether the Helm chart starts each command with `/usr/bin/tini -g --`. The Dockerfile comment (lines 192-193) says so. The chart is unpublished (infrahub-helm#129). The TODO stays.
- Adjacent mechanism: the image can be started with Docker Compose or on Kubernetes. The page links "Choose Docker Compose or Kubernetes".
- Blog input: none.
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

## Gate: Step 3 outline (scope, placement, pattern, why-layer)

- Scope: the fuller rework is not needed. The page already has the structure of the plan. This round fixes what the audit found (the missing parts, three imprecise sentences, one link text) and keeps every anchor. It leaves the section order alone.
- Placement: Deployment, Install and configure, reference page, path unchanged (per the navigation map, "Install & configure").
- Pattern: single reference page. No hub, no tutorial.
- Why-layer: the opening says what the image is and what one approval covers. The situation of a team under a container security policy is a plan recommendation (marked Claude-recommended in the plan) and the page does not assert it as fact. It states the reader's three tasks: pull and pin, allow the paths, verify.
- Pull request scope: one pull request, merged by the coordinator.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.

### Sections after this round

| # | Heading | States | Source |
|---|---|---|---|
| 1 | Opening | One image runs the Sync API, the Prefect server, the worker, the start-up jobs, the CLI and Python, and holds the web interface. One approval covers every part. | `Dockerfile` 1-2, 177-195; `docker-compose.yml` 184-194 |
| 2 | Pull the image | Registry path, tag table, how a release builds, tests, tags and signs. | `workflow-publish.yml` 9-11, 117-176; `ci-docker-image.yml` 1-12, 233-306 |
| 3 | Supported platforms | `linux/amd64` and `linux/arm64` in one tag. | `ci-docker-image.yml` 39-43, 106-113 |
| 4 | Choose an image on Docker Compose (`#choose-an-image`) | `VERSION`, `INFRAHUB_SYNC_DOCKER_IMAGE`, `docker compose up -d --wait`, pull error. | `docker-compose.yml` 15-19, 185 |
| 5 | Start each part | Table of commands including the Prefect server; settings note; the Kubernetes note. | `Dockerfile` 189-195; `docker-compose.yml` 187-194, 244, 353-358; `service/deploy.py`; `service/bootstrap.py` |
| 6 | Paths that the image writes to | User, read-only root, mounts, ownership, one example. | `Dockerfile` 143-154; `docker-compose.yml` 45-51 |
| 7 | Prefect API authentication (`#prefect-api-authentication`) | Who presents the credential, what the worker admits. | `docker-compose.yml` 76-80, 215-218; `service/worker.py` 111-190 |
| 8 | Adapters in the image | The Infrahub adapter, `git`, `uv`, source repository and tag form. | `plugin_loader.py` 40; `maintained_adapters.py`; `adapter_files/git_source.py` 535; `adapter_files/worker_download.py` 427 |
| 9 | Image labels | Three labels, one command. | `workflow-publish.yml` 173-176 |
| 10 | Verify the signature and the bills of materials | cosign commands, what they check. | `ci-docker-image.yml` 326-415; `workflow-publish.yml` 202-230 |

Left out and where it goes: building the image locally (the contributor documentation, plan line 2797).

## Open points

- The Infrahub adapter in the image: when it moves to `opsmill/infrahub-sync-adapters` is not known (TODO kept in the page).
- The Helm chart start command: unverified until the chart is published (TODO kept in the page).
