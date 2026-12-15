# Outline: Service settings

- Path: `docs/docs/reference/service-settings.mdx`
- Page type: reference. Proposed length: 150 to 250 lines, mostly tables, no procedures.
- Work type: reorganizing existing docs (merge of setting tables).
- Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 3852 to 3901.
- Pull request scope: one pull request for all five pages of this group, to confirm.

## Decision (scope, placement, pattern)

- Scope: the plan's page, with one addition for the user to approve: a group for the adapter-install and package-index settings, which the plan's group list leaves out (see "What the research changed").
- Placement: "Reference", `reference/service-settings.mdx`, per the plan entry. Pattern: one reference page, one table per group.
- Left out: installation steps ("Install Infrahub Sync", "Configure Infrahub Sync"); trusting a certificate authority; the settings used only by tests (`durable-product-records.mdx` lines 156 to 192) and for a service started from source (contributor documentation).

## Page shape

Opening (what a reader looks up here): "Each row names a setting of an Infrahub Sync installation, the values it accepts, its default, and the container that reads it." Source: plan line 3857.

### Sections, with what each states and its source

1. Where a setting is set, and when a change applies
   - A Docker Compose installation reads `.env` from the directory of `docker-compose.yml`. Source: `docs/docs/deploy/install/compose-deployment.mdx` line 90.
   - `docker compose up -d --wait` recreates the containers and applies a change; `docker compose restart` keeps the environment the container already had. Source: `compose-deployment.mdx` lines 273 and 302 to 303.
   - A value outside the accepted values stops `sync-api` at startup. A value that breaks a rule stops the start with a message that names the variable and never shows the value. Source: plan lines 3858 and 3889 (`infrahub_sync/service/settings.py` lines 128 to 153: `_parse_flag` and `automatic_resume_enabled` raise `ValueError` for a value that is not accepted; message wording not checked).
   - Helm values: the Kubernetes page has a `settings` table of Helm value, default and variable (`kubernetes.mdx` lines 348 to 362). The chart is not merged (`kubernetes.mdx` lines 113 to 114). See question 2.
2. Names that differ between `.env` and the service
   - `INFRAHUB_SYNC_WORK_POOL` in `.env` reaches the service as `INFRAHUB_SYNC_SERVICE_WORK_POOL`; `INFRAHUB_SYNC_S3_ACCESS_KEY` reaches it as `AWS_ACCESS_KEY_ID`. Source: `docker-compose.yml` lines 73 and 75. Both names are in use, at two places, so the plan's "contradiction" is not one (plan line 3898).
3. The tables, one per group: name, default, accepted values, the container that reads it, what it changes, the Helm value. Groups, from the plan (a recommendation, plan line 3870) with the source of each:
   - Required secrets: `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`, `INFRAHUB_SYNC_ENCRYPTION_KEY`, `INFRAHUB_SYNC_WORKER_TOKEN` (`compose-deployment.mdx` lines 99 to 105).
   - Internal credentials and their defaults: the Postgres, product, Prefect and S3 credentials, six rows (lines 119 to 140).
   - Optional settings, split into the plan's groups: address and ports (`INFRAHUB_SYNC_BIND_ADDRESS` default `127.0.0.1`, `INFRAHUB_SYNC_API_PORT` default `8001`, `INFRAHUB_SYNC_PREFECT_PORT`: lines 160 to 162); database and object store (lines 158 to 159, 163 to 171); accounts and sessions (`INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`, `INFRAHUB_SYNC_SESSION_IDLE_SECONDS` default `28800`: lines 153 to 154); automatic resume and admission (`INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` default `300`, `INFRAHUB_SYNC_AUTOMATIC_RESUME` default `false`: lines 176 to 177); health (`INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT` default `3`, `INFRAHUB_SYNC_HEALTH_MIN_WORKERS` default `1`: lines 179 to 180); Prefect and workers (`INFRAHUB_SYNC_WORK_POOL` default `infrahub-sync`, `INFRAHUB_SYNC_PREFECT_UI_URL`: lines 172 and 181); web interface (`INFRAHUB_SYNC_WEB_DIRECTORY`: line 182); certificates (`INFRAHUB_SYNC_CA_CERTIFICATES`: line 170).
   - Proposed new group, adapter installs and package indexes: `INFRAHUB_SYNC_RUNTIME_INDEX_URL`, `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`, `INFRAHUB_SYNC_RUNTIME_NETRC_SECRET_FILE` (`compose-deployment.mdx` lines 173 to 175) and the limits `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` (256 MiB default), `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS`, `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` (`compose-deployment.mdx` lines 639 to 670; `infrahub_sync/service/settings.py` lines 79 to 86). Defaults of the last three are not read in this outline. The plan's group list omits them (plan line 3870) and the Kubernetes page lists them under "Settings for adapter installs" (`kubernetes.mdx` line 402).
   - Settings of the CLI and the Python client: `INFRAHUB_SYNC_API_URL`, `INFRAHUB_SYNC_API_TOKEN` (`compose-deployment.mdx` line 155; `python-api.mdx` lines 30 to 32). Caution found in the code: `INFRAHUB_SYNC_API_URL` is also read by each `sync-worker` to reach the Sync API (`infrahub_sync/service/settings.py` lines 17 and 75), so the row states which process reads it.
4. Links from a setting to its task: `INFRAHUB_SYNC_AUTOMATIC_RESUME` to "Recover a failed sync" (the current text is at `deploy/observe/day-2-operations.mdx` lines 194 to 270); the two health settings to "Check health" (`day-2-operations.mdx` line 11). Source: plan line 3875.
5. Secrets, and the consequence of changing one: changing `INFRAHUB_SYNC_ENCRYPTION_KEY` is not supported, and every stored credential must then be entered again. Source: `compose-deployment.mdx` line 104 and lines 373 to 398 (the section "The encryption key and the worker token"; consequence wording not re-read).

### What Infrahub Sync does without the reader
- An internal credential left empty takes its default (`compose-deployment.mdx` lines 119 to 140); `sync-api` applies the `admin` password at each start and then removes it from its environment (plan line 3889, source `compose-deployment.mdx` lines 111 to 114 and 139; not re-read). A value that breaks a rule stops the start and the message names the variable (see above).

## What the research changed

- The settings are not generated from one model: `infrahub_sync/service/settings.py` holds some settings, others are read in `service/serve.py`, `service/liveness.py`, `service/storage.py` and other modules (41 distinct `INFRAHUB_SYNC_*` names in Python files, 63 in the documentation, which includes names the Compose file defines for itself). Answers the plan's open question about generation: no single model holds them. See question 1.
- A group for adapter-install settings is proposed.
- The plan says the settings are on three pages and 22 pages in all; this outline did not recount.
- Comparable (plan's model page): Infrahub's configuration reference, generated from code, one row per variable.

## Domain lifecycle check

A reference page, not an operation page. The lifecycle of a setting is: set in `.env`, apply with `up -d --wait`, restart behavior, and (for secrets) rotation. Rotation of `admin` password or token is covered at `compose-deployment.mdx` line 283 and `kubernetes.mdx` line 327; the page links to them.

## Source mapping

| Section | Sources |
| --- | --- |
| 1 | `compose-deployment.mdx` 88 to 94, 273, 302; `kubernetes.mdx` 348 to 362 |
| 2 | `docker-compose.yml` 73, 75 |
| 3 | `compose-deployment.mdx` 99 to 182, 639 to 670; `infrahub_sync/service/settings.py`; `kubernetes.mdx` 348 to 362, 402 |
| 4 | `day-2-operations.mdx` 11, 194 to 270 |
| 5 | `compose-deployment.mdx` 104, 373 to 398 |

## Corrections ledger

None yet.

## Gate summaries

### Step 0 (triage)
- Work type: reorganizing existing docs. Material: the plan, the Compose and Kubernetes pages, the code. Nothing missing except whether Helm values ship (question 2).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Step 2 (audit)
- Read: the Compose `.env` section (lines 88 to 182), the Kubernetes headings and settings table, `settings.py` headings. Not read: the HTTP API reference and "Durable product records" setting tables that the plan names (`sync-http-api.mdx` lines 75 to 93; `durable-product-records.mdx` lines 136 to 153). Rows of those tables are therefore not yet in this outline, which is a gap.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

### Step 2.7 (comparable docs, code accuracy)
- Code checked: environment variable names and where they are read (`grep` of `INFRAHUB_SYNC_` in Python files); the Compose variable mapping. Not checked: every default value against the code.
- Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`. Step 2.5 not read: no recommendations document.

### Step 3 (outline)
- Scope as above (one addition proposed); pattern: single reference page; the why-layer is the plan's "Situation" paragraph (sourced to the Compose row for automatic resume and a documentation search at the earlier commit). Pull requests: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines only), `01-principles/product-terminology.md`. Not read, with the reason: `03-patterns/*` and `overview-page-content.md` (a reference page, one table per group).

## Open questions

1. Should the settings be generated from the code, as Infrahub's configuration reference is? No single settings model holds them (`infrahub_sync/service/settings.py`, `service/serve.py`, `service/liveness.py`, `service/storage.py`); adding one is a maintainer decision (plan line 3901).
2. Does the Helm chart ship with 3.0, so that the Helm column is included? `kubernetes.mdx` lines 113 to 114 say the chart's pull request (`opsmill/infrahub-helm` 129) is not merged.
3. Does the page include the adapter-install settings group (`INFRAHUB_SYNC_RUNTIME_*`, `INFRAHUB_SYNC_ADAPTER_*`), which the plan's list omits? Source: `compose-deployment.mdx` lines 173 to 175 and 639 to 670.
4. Should the page list the settings for a service started from source, or leave them to the contributor documentation as the plan says? Source: plan line 3894.

## Gate summaries for the draft (Steps 4 to 10)

Written without a user; each gate continued automatically.

- Step 4 (draft): the page is at the path this outline proposes. Where an open question has no answer, the page holds a `{/* TODO: ... */}` comment and the fact is not in the prose. Deviation from the outline: no Helm column (TODO, open question 2); the adapter-install group is included as the outline proposed; the HTTP API reference and `durable-product-records.mdx` setting tables were read and add `PREFECT_API_URL`, `INFRAHUB_SYNC_CA_DIRECTORY`, `INFRAHUB_SYNC_API_URL` for workers and the S3 notes.
- Step 6 (build): `pnpm run build` in `docs/` succeeded ("Generated static files in build"); the build wrote `automate/http-api`, `automate/python-client`, `reference/glossary`, `reference/service-settings` and `reference/validation-messages`. `docs/build` was deleted. The build reports no broken link or anchor for these pages. Steps 5 (sidebar) and 7 (redirects) are skipped: the brief says the sidebar entries, removals and redirects are made once at merge.
- Step 8 (cross-references): no page was moved or deleted, so no stale link was created. The old pages stay in place; the pull request description lists them.
- Step 9 (audit): factual pass: each claim re-checked against the source named in this outline, and the setting rows, finding codes and request bodies re-read from the source files while drafting (not every default was re-checked against the code, see the pull request description). Placement: paths match the outline; sidebar placement is not done yet. Customer-data pass: grep of the five pages and the outlines for customer names, people and email forms returned no match. Voice failure modes: read against `failure-modes.md`; findings fixed are in the checks file. Terminology: `product-terminology.md`; Infrahub Sync terms follow the vocabulary page where it was read. Corrections ledger: no user corrections in this session. Overview-page check: not applicable (how-to and reference pages). Thin-input tell: the pages state when to use them only where a source or a labelled recommendation supports it; the gaps are TODO comments.
- Subject and verb walks: see the checks file beside this outline, with counts.
- Step 10: the pull request description for the group is `dev/specs/docs/automate-reference.pr.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read, with the reason: `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (the sidebar and redirects are not changed in this round).

## Second round (code, Compose and Helm chart read)

Kind of work: reorganizing existing docs (merge of setting tables), plus a correction of the page against the code.

### Gate: scope and research (Steps 0, 2, 2.7)

- Read in full this round: `infrahub_sync/service/settings.py`, `docker-compose.yml` (all 523 lines, and `docker compose config` with and without values), `serve.py` 205-420, `liveness.py` 140-170 and 596-650, `storage.py` env functions, `prefect_ui.py`, `trust_store.py`, `build_network.py` (proxy and index rules), `bootstrap.py` (work pool), `adapters/infrahub.py` 85-150, the Helm chart `values.yaml`, `_helpers.tpl`, `api.yaml`, `worker.yaml`, and the sibling pages `configure.mdx`, `adapters.mdx`, `logs.mdx`, `recover.mdx`, `integrations/infrahub.mdx`.
- Corrections found in the old page: "existing Prefect work pool" (bootstrap creates it, `bootstrap.py` 266-293); the access-key row (`object-store` receives `MINIO_ROOT_USER`); missing rows for the S3 secret key, the Prefect auth string and the Prefect database URL; the claim that a bad value always stops `sync-api` (the liveness message names no variable, `liveness.py` 150-168; the web directory only warns, `settings.py` 155-184; S3 values stop `sync-bootstrap` first); `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is set by Compose (`docker-compose.yml` 393); `INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` is also read by the worker (`flow.py` 646, 852); the liveness thresholds (`liveness.py` 167, `orchestration.py` 199); `INFRAHUB_SYNC_API_URL` has no default for the CLI (`cli.py` 346-352, `client.py` 351), which resolves the TODO.
- Added: proxy variables (`docker-compose.yml` 268-276, 381-389), the Infrahub variables on the worker (`adapters/infrahub.py` `_page_read_config`), the values the Compose file sets, and the trust variables that the CA directory sets (`trust_store.py` 37-38, 175-182). Resolves TODO(Q7) of `integrations/infrahub.mdx` for the two variables the code names.
- Decisions kept: the adapter-install group stays (open question in the Notion page; the earlier draft already had it); settings of a service started from source (`INFRAHUB_SYNC_ADAPTER_PATHS`, `INFRAHUB_SYNC_CACHE_DIR`, `INFRAHUB_SYNC_CONFIG_DIRECTORY`, `INFRAHUB_SYNC_DEV_*`) stay out, for the contributor documentation.
- No Helm column (plan line 3900: only when the chart ships).
- Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

### Gate: outline (Step 3)

Sections, in order: where to set a setting and when a change applies (with the names that differ); required secrets; internal credentials; address and ports; accounts and sessions; database and object store; automatic resume and run admission; health; Prefect and workers; adapter installs and package indexes; proxy; certificates; web interface; Infrahub variables on the worker; values the Compose file sets; settings of the CLI and the Python client. The anchor `#accounts-and-sessions` stays (linked from `sync-http-api.mdx`). Pull request: one, with the other pages of the group.

Helm mapping (chart branch `feat/infrahub-sync-chart`, version 0.1.0, appVersion 3.0.0a5, unpublished), for the future Helm column: `credentials.adminAccountPassword`, `adminAccountToken`, `prefectAuthString`, `s3AccessKey`, `s3SecretKey`, `postgresAdminPassword`, `productPassword`, `prefectPassword`, `databaseUrl`, `prefectDatabaseUrl`, `encryptionKey`, `workerToken` (keys of the Secret, named like the `.env` variables); `settings.runAdmissionTtlSeconds`, `sessionIdleSeconds`, `workPool`, `workerQuerySeconds`, `workerHeartbeatSeconds`, `prefectUiUrl`; `s3.bucket`, `prefix`, `region`, `endpointUrl`, `addressingStyle`; `postgresql.adminRole`, `productRole`, `productDatabase`, `prefectRole`, `prefectDatabase`; `worker.apiUrl`; `caCertificates.*`; `prefectServer.uiEnabled`. No chart value exists for `INFRAHUB_SYNC_AUTOMATIC_RESUME`, the two health settings, the adapter limits, the package indexes, the proxy variables or `INFRAHUB_SYNC_WEB_DIRECTORY`; `api.extraEnv` and `worker.extraEnv` can carry them. If `configure.mdx` drops its Kubernetes settings table, this mapping has no other home.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.

### Gate: pre-PR audit (Steps 9, 10)

Passes run: factual (every row against code or Compose), placement (reference page, per the plan), customer data (none), voice failure modes, terminology (`dev/guidelines/documentation-vocabulary.md`: Sync service, Sync API, stored credential, sync configuration), corrections ledger (none recorded), thin input (each row states what a setting does). Counts: see `reference-service-settings.checks.md`.
- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`.
- Not read, with the reason: `03-patterns/decision-rules.md`, `single-page-merge.md`, `tutorial-shape-test.md` (this is one reference page: no hub, no tutorial); `step-5-sidebar.md`, `step-7-redirects.md` (the sidebar and the URL do not change); `overview-page-content.md` (the page does not introduce a capability).
