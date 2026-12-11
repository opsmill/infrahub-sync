# Outline: Configure Infrahub Sync

- Page: `docs/docs/deploy/install/configure.mdx`. Plan entry: plan.txt lines 2802-2859 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
- Kind of work: reorganizing existing docs. Commit `d8f61537f` folded the Compose and Kubernetes pages into this page, which grew to 963 lines with the whole settings reference, upgrade notes and credential text. The plan sets 150 to 220 lines, one name per setting, and links to "Service settings", which now exists at `reference/service-settings.mdx`.
- Page type: how-to, with tabs for Docker Compose and Kubernetes (`groupId="installation"`). Pattern: single-page merge.
- Branch: `docs/page-deploy-install-configure`, local only.

## Decision

- Scope options: (a) keep the folded 963 lines and fix them; (b) the plan's scope, a short how-to with the reference left to "Service settings" (about 430 lines after the rewrite, because the tests and inbound links keep four sections that the plan does not list).
- Chosen: (b). Reason: the folded page named each setting twice (required values, admin recovery, own object storage and PostgreSQL each appeared in a tab and again in the reference), and `service-settings.mdx` now holds the table of every variable.
- Anchors kept because other pages link to them: `#configuration-prerequisites`, `#an-example-env`, `#recover-or-rotate-the-admin-account`, `#use-your-own-s3-compatible-store-with-compose`, `#every-setting-by-installation` (heading "Find a setting"), `#settings` (Kubernetes values table), `#credentials-in-a-sync-configuration` (short section that points to "Store source credentials").
- Kept for the tests in `tests/compose/test_documentation.py`: a section whose heading starts with "The `.env` file" that holds the refusal text, the six internal credentials with their defaults in a table, the example and the generator script.

## What the research changed

- Work pool: Compose reads `INFRAHUB_SYNC_WORK_POOL` (`docker-compose.yml` lines 75 and 358); the chart value is `settings.workPool` (chart `values.yaml` line 80). Both appear, in the Kubernetes values table.
- Plan approval is removed: no approval setting on the page. The chart no longer has `settings.requireApproval` (chart commit `8950958`), which answers the earlier question 3.
- Corrected statements: the sessions of `admin` end only when the password changed (`infrahub_sync/service/auth.py` lines 199-216); the database script, not PostgreSQL, sets a role's password only when it creates the role (`docker-compose.yml` lines 483-493; chart `templates/postgresql.yaml` lines 18-44, which now also runs on every bootstrap, so the earlier text "only when its volume is empty" was out of date).
- The worker-token, encryption-key and "which service holds what" text, the upgrade notes for earlier builds, the NetBox and Nautobot notes and the Infrahub permissions for scheduled runs left this page, as the plan's "Deliberately elsewhere" list says. Permissions are on `plan-and-apply/proposed-change.mdx`; the key and token are on `deploy/security/secrets.mdx`.

## Section plan

1. Opening: defaults that fit only a trial; why before the first start. Source: `docker-compose.yml` lines 31-43; plan line 2808.
2. Where each installation reads its settings (tabs). Source: chart `values.yaml` lines 24-25.
3. Set the three required values. Sources: `settings.py` lines 76-94, 245-249, 286-298.
4. Replace the internal passwords. Source: `docker-compose.yml` lines 57-60, 93-122, 218.
5. The `.env` file of a Docker Compose installation: refusal text (`docker-compose.yml` lines 289, 306, 310), internal credentials table, example, generator, `cli` token (`docker-compose.yml` lines 441-463), shell override.
6. Recover or rotate the `admin` account (tabs). Sources: `serve.py` 199-258; `auth.py` 199-216; `account_actions.py` 618-630.
7. Connect to your PostgreSQL server (tabs). Source: chart `values.yaml` 134-137; `_helpers.tpl` 410-463.
8. Use your own S3-compatible store (tabs), then what Sync needs from the store. Sources: `bootstrap.py` 101-118, 153-263, 296-343, 463.
9. Turn on automatic resume (tabs). Sources: `docker-compose.yml` line 300; `recover.mdx` lines 241-249.
10. Find a setting: link to Service settings; Kubernetes values table. Source: chart `values.yaml` 71-87, 255-290.
11. Credentials in a sync configuration: three sentences and a link.
12. Apply a change and check it (tabs), link to Check health.
13. Related pages.

## Not on this page

- Adapter install settings and the network of an adapter install on Kubernetes: one sentence and a link to "Install and manage adapters"; the Kubernetes detail that was folded in (volume without `noexec`, `flock` limit, proxy and `netrc` settings, changes the chart needs) is listed in the report for the owner of that page.
- Upgrade notes for earlier builds: removed (plan lines 2852).
- Rotation of database and object store credentials: no tested procedure; a TODO stays.

## Corrections ledger

- None in this session.

## Gate summaries

### Gate 0: triage
- Kind of work: reorganizing existing docs (a merge that over-merged). Route: Step 2.5 with the plan as the outline.
- Gap: none that blocks.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Gate 2: audit
- Pages read in full: `configure.mdx` (963 lines before), `reference/service-settings.mdx` lines 1-147, `deploy/security/secrets.mdx`, headings of `overview.mdx`, `install.mdx`, `adapters.mdx`, `recover.mdx`, `credentials.mdx`, `private-ca.mdx`; chart `values.yaml` in full.
- Findings: the folded page duplicated its own sections and `service-settings.mdx`; two statements were wrong or out of date (see above); the link text "Schedule sync runs" pointed at `proposed-change.mdx`.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Gate 2.5: spec review
- Placement matches the navigation map (Deployment & Management, Install & configure). The folded page broke the plan's "each setting named once" rule.
- Rules read since the last gate: `02-workflow/step-2.5-spec-review.md`.

### Gate 2.7: comparable docs and gaps
- Comparable page: Infrahub `configure-infrahub.mdx` as named in the plan (not re-read; its shape is in the plan entry). Adjacent mechanism: stored credentials (Sync API) against `.env` values (installation); stated in one sentence.
- Not sourceable: questions in `deploy-install-configure.questions.md`.
- Rules read since the last gate: none new.

### Gate 3: outline
- Pattern: single-page merge with tabs; one pull request for the section (coordinator decides).
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/comparison-page.md`, `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`, `01-principles/tutorial-shape-test.md`, `03-patterns/section-wide-migration.md`. Not read: `03-patterns/overview-page-content.md` (the page is not an overview), `03-patterns/hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md` (not the recommended pattern).

### Gate 9: pre-PR audit
- Factual pass: every claim re-checked against `docker-compose.yml`, `settings.py`, `bootstrap.py`, `serve.py`, `auth.py`, `account_actions.py` and the chart on `feat/infrahub-sync-chart` (`values.yaml`, `_helpers.tpl`, `postgresql.yaml`).
- Placement, customer-data (only `s3.example.com`, `<placeholders>`), terminology ("sync configuration", "Store source credentials"), voice and naturalness passes: counts in `deploy-install-configure.checks.md`.
- Build, rumdl, Vale and `tests/compose/test_documentation.py` (220 tests) pass.
- Rules read: Draft row (`step-4-create-files.md`, `voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`), Build row (`step-6-build-verify.md`, `step-8-cross-reference.md`), Ship row (`audit-rigor.md`, `spec-drift.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `step-11-lint-commit-push.md`). Not read: `step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change).

### Gate 10: PR description
- Written once for the group by the coordinator.
