# Outline: Install Infrahub Sync

Page: `docs/docs/get-started/install.mdx`. Plan entry: plan.txt line 794. Kind of work: reorganizing and rewriting an existing page, second round. The first round rewrote the page; this round re-audits it against the code at `fa4d86ae5` and the rule files. Pattern: single page, how-to in dependency-ordered steps (file, `.env`, start, check, sign in), with the two installation methods as tabs.

## Gate 0 (triage)

- Kind of work: reorganizing existing docs. The page already exists and holds the Compose quickstart and the Kubernetes procedure. The plan (line 794) fixes reader, result and length.
- What is missing: nothing blocks the work. Two facts are not in this repository: the Kubernetes tab rests on spec 018 (`dev/specs/018-helm-chart-kubernetes/verification.md`) and the chart checkout `infrahub-helm-sync-chart` (branch `feat/infrahub-sync-chart`, commit 8950958), because the chart is not published.
- Route: Step 1, 2, 2.5 (the plan is the recommendations document), 2.7, 3.
- Pull requests: none from this agent. The coordinator merges the local branch `docs/page-docs-get-started-install`.
- Rules read since the skill started: `SKILL.md`, `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

## Gate 2 (audit of the page as it stands, 447 lines)

| Section | Finding |
| --- | --- |
| Opening | Says what runs and what the reader has at the end. Opens on the product as subject and on an absence ("needs no copy of the source code and no Python"). Rewrite to state what the reader installs and does. |
| Choose how to run (`two-ways-to-run-v3`) | Correct. Linked from `development-stack.mdx`. Keep. |
| Run the container image | "Start the service below starts the full service from the image" does not say anything new. Reword. |
| Compose: before you start | Correct against `docker-compose.yml` (lines 4, 334). Keep. |
| Compose: services table and the paragraph after it | Table matches the service names in `docker-compose.yml`. The paragraph holds five facts about mounts and volumes, only the volume `sync-worker-adapters` changes what the reader does. Shorten. |
| Compose: three values, start, health | Script is byte-for-byte the one that `tests/compose/test_documentation.py` requires. Keep. The health paragraph is long. Split into what the reader checks and what to do when it fails. |
| Compose: first start | Repeats the port, the web interface and the Prefect UI, which the health section and `web-interface.mdx` already state. Remove the repeats. |
| Compose: who you are, version, moving from an older version | Correct. Keep. |
| Kubernetes tab, 250 lines | The plan sends Kubernetes to the "Install & configure" overview, which holds no `helm install` procedure. The first round kept the tab. About 120 of its lines repeat `deploy/install/configure.mdx` (credential rules, rotation of `admin`) and `deploy/install/overview.mdx#stored-credentials-and-the-chart`. Keep the procedure and link to the other pages for the rules. |
| Install the CLI | Python 3.11 to 3.13 is correct (`pyproject.toml:8`, `requires-python = ">=3.11,<3.14"`). Resolves the earlier open question. |
| Connect the CLI | Correct. One sentence says a name belongs to one configuration only; the code refuses a name that matches several (`cli.py:663-691`). Reword to the code. |
| Next steps | Annotated links. Keep. |

Inbound links that stay valid: `#two-ways-to-run-v3`, `#get-the-file`, `#start-the-service`, `#the-object-store-image-and-its-licence`, `#install-the-cli`, `#connect-the-cli-to-the-sync-api`, `#after-the-first-start`, `#moving-from-an-older-version`, `#call-the-sync-api`. No page links to the headings that this round removes: the Kubernetes headings "Create accounts after the first sign-in", "Rotate the `admin` password or token", and the credential rules prose.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `04-infrahub/domain-lifecycles.md`.

## Gate 2.5 (the plan entry against the navigation map)

- Placement: Get started section, how-to. Matches the plan (line 248) and `04-infrahub/docs-navigation-map.md` (Get started holds first-touch content, deployment content is its own section).
- Length target of the plan, 100 to 140 lines, cannot hold the two methods. The Compose path alone is about 110 lines after trimming. Question recorded in `get-started-install.questions.md`.
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`.

## Gate 2.7 (comparable docs and code check)

- Comparable pages: the plan names the Infrahub "Using curl and Docker Compose" page as model. Its shape is prerequisites, start, check, stop and remove. This page follows it, and "stop and remove" is not on this page by plan (no teardown procedure is written for Compose here; recorded as a question).
- Code accuracy pass, each against the file and line:
  - Compose 2.24 or later: `docker-compose.yml:4`. Three required variables: `docker-compose.yml:289`, `306`, `310`. Port `127.0.0.1:8001`: `334`. Profile `cli`: `453`.
  - Image tag default `3.0.0a7`: `docker-compose.yml:185`; the page tells the reader to fetch the file from the tag to run, so no number is on the page.
  - Silo image, AGPLv3, source URL: `docker-compose.yml:134`, `152-153`; test `test_the_page_names_the_silo_image_its_licence_and_its_source`.
  - `/api/version` and `server_version`, unauthenticated: `client/client.py:2097-2104`, `get_version` at 407. The CLI checks `v3-unstable` in `api_versions` before an authenticated request: `client.py:2097-2103`.
  - `whoami` prints `actor`, `administrator`, `roles`, `permissions`: `cli.py:2541-2544`.
  - Health: minimum workers default 1 (`service/settings.py:105`); status is `healthy` only when every dependency is up and enough workers are live (`service/health.py:250-258`).
  - `refusing to start:`: `service/start_check.py:40`, `73`, `78`.
  - Volume `sync-worker-adapters`: `docker-compose.yml:404`, `523`.
  - Name or identifier of a configuration, identifier first: `cli.py:663-691`.
  - `configs validate`: `cli.py:979`. `login --name`: `uv run infrahub-sync login --help`.
  - Kubernetes: Helm v4.2.4 and Kubernetes v1.36 and v1.37: `dev/specs/018-helm-chart-kubernetes/verification.md:10-12`, `opsmill-implement-report.md:78`. Service port 8000, type `ClusterIP`, ingress and Gateway API values: `infrahub-helm-sync-chart/charts/infrahub-sync/values.yaml:192-194`, `316-364`. Port forward command: chart `templates/NOTES.txt:14`.
- Adjacent mechanisms: running from source (`development-stack.mdx#run-from-source`) and the container image (`deploy/install/container-image.mdx`); both are named in "Choose how to run".
- Not sourceable: whether the chart is published; the page keeps the note that it is not, taken from the previous page and `deploy/install/configure.mdx`. Recorded in the questions file.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`.

## Gate 3 (outline of the revision)

Scope: revise this page only. Options: (a) fix wording and facts only, about 15 changed lines; (b) fix, and cut the Kubernetes tab to its procedure and the Compose first-start section to what the reader does, about 150 lines removed. Recommendation: (b). The Kubernetes credential rules and the `admin` rotation are on `configure.mdx`, so a reader who needs them reaches them by link; two copies drift (the page and `configure.mdx` already differ on the wording of the token rules).

| Section | After |
| --- | --- |
| Opening | Names the server (one Linux server with Docker), the two things the reader installs (the service, then the CLI), and the result (signed in, no sync configuration yet). Links to the demo and to the move from V2. |
| Choose how to run | Kept. |
| Run the container image | Reworded. |
| Start the service, Compose | Before you start; Get the file (table of services, shorter paragraph); object store licence; three values; start and health (what to check, what to do when it fails); who you are; version; moving from an older version. First-start section reduced to what the bootstrap creates and the start check. |
| Start the service, Kubernetes | Prerequisites; namespace and Secret (keys listed, rules linked); install; check; call the Sync API (port forward, login, from inside the cluster); reach the Sync API from outside the cluster. Removed: rotation of `admin` (link to `configure.mdx#recover-or-rotate-the-admin-account`), credential rules (link to `overview.mdx#stored-credentials-and-the-chart`). |
| Install the CLI, Connect the CLI, Next steps | Kept; wording fixes. |

Interface tabs: not used. Installing is not a task that has a web interface, Python client or HTTP API form; the tabs of this page are installation methods, with `groupId="installation"` as on `deploy/install/configure.mdx`.
Pull request scope: one pull request (the coordinator's merge).
Rules read since the last gate: `02-workflow/step-3-outline.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`, `01-principles/product-terminology.md`, `01-principles/steps-vs-sections.md`.

Left out of this page by scope, as the plan says: every `.env` setting (`configure.mdx`), accounts for other people (`accounts.mdx`), private certificate authority (`private-ca.mdx`).

Rules not read, with the reason: `03-patterns/section-wide-migration.md` (one page moves, not several), `01-principles/tutorial-shape-test.md` (no tutorial in scope), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (the sidebar and the URL do not change).
