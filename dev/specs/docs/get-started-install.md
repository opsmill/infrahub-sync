# Outline: Install Infrahub Sync

Page: `docs/docs/get-started/install.mdx`. Plan entry: plan.txt line 794. Kind of work: rewrite of an existing page that now also holds the Compose quickstart. Pattern: how-to in dependency-ordered steps (file, `.env`, start, check, sign in).

## Decision

- Reader: a person who installs Infrahub Sync for their own systems on one Linux server with Docker (plan.txt lines 798-800).
- Length target 100 to 140 lines (plan.txt line 830). The old page has 604 lines. The new page has about 400. 250 of those lines are the Kubernetes tab, which the plan sends to the "Install & configure" overview. That overview (`docs/docs/deploy/install/overview.mdx`) describes what a Kubernetes release contains but holds no `helm install` procedure, and no other page holds one. Removing the tab would delete the only Kubernetes procedure, so it stays, minus its one-off timings. Open question in `intro.questions.md`.
- Constraints that stay: `tests/compose/test_documentation.py` reads this page for the `.env` generator (exact script), the raw GitHub URL of `docker-compose.yml` and the absence of wrapper commands. The Compose test suite passes with the rewrite (220 tests).

## Facts checked at the branch head

1. Compose 2.24 or later, the three required variables, the `cli` profile, port 8001 on `127.0.0.1`: `docker-compose.yml` lines 4, 289, 306, 310, 333-334, 453.
2. The image tag default in the file is `3.0.0a7` (`docker-compose.yml` line 185); the page tells the reader to fetch the file from the tag they want, so no version is written on the page.
3. `/api/health`, `/api/version`, `whoami`, `login`: kept from the old page; the Compose test suite checks the `/api/health` and `whoami` text.

## What the page does after the rewrite

1. Opening: what is installed and what the reader has at the end (plan.txt lines 802, 827).
2. "Choose how to run Infrahub Sync" (anchor `two-ways-to-run-v3` kept, three pages link to it): container image or source, two lines, no table.
3. "Run the container image" (anchor kept).
4. "Start the service" with tabs Docker Compose and Kubernetes (`groupId="installation"`): before you start (requirements and limits, plan.txt lines 807 and 812), get the file (anchor `get-the-file`), the object store licence (anchor kept), set the three values, start, first start, check who you are, identify the version, moving from an older version (anchor kept).
5. "Install the CLI" (anchor kept), "Connect the CLI to the Sync API" (anchor kept), "Next steps".

## Removed

- The first-start time table and the Kubernetes install time (plan.txt lines 830, 837).
- The sentence that a range such as `infrahub-sync>=3,<4` fails "until version 3.0.0" (plan.txt line 833).
- The wrapper script and "earlier alpha" text (plan.txt line 834): reduced to a four-sentence section `moving-from-an-older-version`, because `docs/docs/deploy/maintain/v2-to-v3.mdx` links to that anchor. The wrapper equivalents stay on that page.
- The development stack example values in "Connect the CLI" (`infrahub-sync-dev-token`): they belong to the development stack page.
- The feedback sentence under "Identify your installed version".

## Not done

- The Docker Compose 2.20 against 2.24 contradiction (plan.txt line 838): this page says 2.24, which the file and the tests state. Other pages are not in this group.
- The Python version contradiction (plan.txt line 838): the page says Python 3.11 to 3.13 for the CLI, as the old page did at line 518. Which versions the published CLI supports is not verified here; see `intro.questions.md`.
