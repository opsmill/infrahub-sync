# Implementation tasks for delegated account roles

**Inputs** [Specification](spec.md), [plan](plan.md), [storage](data-model.md), [policy contract](contracts/authorization.md) and [walkthrough](quickstart.md). Each checkbox is an implementation deliverable. Use disposable fixtures for destination writes.

## Phase 1 — Setup

- [X] T001 Inventory every route and callback in `infrahub_sync/service/app.py`, the included routers and worker entry points. Encode the expected public, personal, operator or internal classification in `tests/service/test_role_surface.py`; fail the inventory for unclassified operations.
- [X] T002 [P] Create old-store, administrator, worker, ordinary account and existing session/token fixtures in `tests/product_store/` and `tests/service/`. Include disabled/deleted accounts and two independently authenticated managers.

## Phase 2 — Foundation

- [X] T003 Define the closed role/action catalog, readable labels, additive permissions and independent worker boundary in `infrahub_sync/service/permissions.py`. Test every allowed and denied cell from the contract including empty and combined roles.
- [X] T004 Implement durable role assignments, custody marker and one-time Viewer migration in `infrahub_sync/product_store/accounts.py`, `models.py` and `store.py`. Verify fresh and old SQLite/PostgreSQL stores, preserved admin/worker and a deliberately emptied role set across repeated startup.
- [X] T005 Resolve live assignments for tokens, sessions and background actor lookup in `infrahub_sync/service/auth.py`. Extend `infrahub_sync/client/models.py` and `service/app.py` identity responses. Test stale sessions/tokens, disabled accounts, public names and protected worker rejection.
- [X] T006 Add reusable protected-route and service-operation checks with audited 403s in `infrahub_sync/service/app.py` and `service/events.py`. Apply default-deny coverage using T001. Preserve public health, personal functions and worker routes. Deny before secret-dependent validation or replay.
- [X] T007 Implement an administrator's direct single-role assignment/removal and role listing in `service/account_actions.py`, `service/account_routes.py` and the product store under `infrahub_sync/`. Record one event per decision. Protect system accounts and apply custody rules to all elevation paths.
- [X] T008 Expose administrator assignment and effective rights through `infrahub_sync/client/client.py`, `cli_accounts.py`, `cli.py` and `frontend/src/features/accounts/`; refresh frontend API types and use existing authenticated account-name rendering. Verify a first grant and removal with real HTTP credentials.

## Phase 3 — US1, configuration publishing (P1)

**Independent test:** A Configuration Manager publishes two configurations and cannot plan, apply, install adapters or rotate secrets. A migrated Viewer can inspect the published versions.

- [X] T009 [P] [US1] Write configuration/read matrix tests in `tests/service/test_configuration_roles.py` for publish, validate, version, browse and identity. Check denials occur before destination calls and preserve the package shape.
- [X] T010 [US1] Replace administrator checks in `infrahub_sync/service/config_routes.py`. Provide configuration, adapter selection and credential metadata reads from their existing catalogs. Preserve package checksum, idempotency, reason validation and registrant attribution.
- [X] T011 [US1] Replace administrator-based configuration controls in `frontend/src/features/configurations/`, use effective operations in `frontend/src/api/` and check CLI validation/registration via `tests/cli/`. Verify direct URLs, stale privileges and name display.

## Phase 4 — US2, software and secret administration (P2)

**Independent test:** Exercise install/update and credential rotation with separate and combined roles. Only the worker may receive an in-use stored secret.

- [X] T012 [P] [US2] Replace the administrator predicate behind manage-credentials in `infrahub_sync/service/credential_actions.py` and update metadata gates in `credential_routes.py`. Test all mutations, reference-protected deletion, worker-only release and secret-free output in `tests/service/`.
- [X] T013 [P] [US2] Integrate the 031 install/update/activation routes in `infrahub_sync/service/adapter_actions.py` and `adapter_routes.py` once available. Bind manage-adapters for those operations, preserve source/build policy and internal identities, and test forbidden, installed and upgraded results in `tests/service/`.
- [X] T014 [US2] Update the 031 adapter controls and `frontend/src/features/credentials/`, CLI help/error text and tests in `tests/cli/` to reflect the two distinct roles. Confirm a Configuration Manager can select existing items without being offered either administrative action.

## Phase 5 — US3, cross-account run operations (P2)

**Independent test:** Three people plan, approve and apply one checksum. Exercise one person's self-approval, a mismatched cancellation, direct sync, verification and an approval-required refusal.

- [X] T015 [P] [US3] Add table-driven route tests in `tests/service/test_run_roles.py` for create-by-mode, approve, verify, apply, resume, cancel, withdrawal, operator reads and internal artifacts. Cover cross-account, same-account and stale idempotency-key calls.
- [X] T016 [US3] Replace human ownership checks in `infrahub_sync/service/service.py` and `app.py` using persisted stage and requested operation. Authorize cancel and stage transition atomically. Preserve the special automatic actor preconditions, site policy, locks, checksums and refusal ordering.
- [X] T017 [US3] Bind the authorizing human ID to a pending write and recheck at claim in `infrahub_sync/product_store/store.py`, `service/worker.py` and `service/flow.py`. Serialize claim with role changes. Prove a queued write is refused before destination access, and an active write may finish.
- [X] T018 [US3] Update `frontend/src/features/runs/` and the CLI/SyncClient run commands in `infrahub_sync/cli.py` and `client/client.py`. Verify that visible actions, deep-link refusals and CLI/HTTP errors agree after revocation.

## Phase 6 — US4, delegated accounts and rights (P2)

**Independent test:** A manager grants a held role to a teammate, requests an unheld role, and requests a self-change. Only approved independent decisions take effect. Privileged recovery cannot confer access on the manager.

- [X] T019 [P] [US4] Add role-request and credential-handoff transaction tests in `tests/product_store/test_account_roles.py` for duplicate and conflicting decisions, revocation racing approval, actor disablement and name reuse on both database engines.
- [X] T020 [US4] Persist requests and implement pending/approved/declined transitions, participant locks, receipt binding and audit events in `infrahub_sync/product_store/accounts.py`, `models.py` and `store.py`. Revalidate all parties on decision and apply role and event exactly once.
- [X] T021 [US4] Implement held-role grants/removals, self-change requests, administrator decision and paginated request listing in `infrahub_sync/service/account_actions.py` and `account_routes.py`. Enforce zero-role creation and protect legacy set-level, disable/delete, password and token actions according to target rights.
- [X] T022 [US4] Implement trusted password handoff for manager-provisioned/reset accounts, invalidate all prior sessions and tokens, and serialize against sign-in/issuance in `infrahub_sync/product_store/accounts.py` and `service/account_actions.py`. Exercise 409 handoff-needed and retry through every promotion/grant entry point in `tests/service/`.
- [X] T023 [US4] Implement role-request list, grant/revoke, decision and protected handoff commands in `infrahub_sync/client/` and `cli_accounts.py`, plus pending/effective state in `frontend/src/features/accounts/`. Show account names and fixed refusal reasons; protect password input. Test requester/decider visibility and duplicate submissions.

## Phase 7 — US5, schedules and resumed work (P2)

**Independent test:** A Planner schedules only reads. A revoked enabler's next scheduled write pauses. A different Applier re-enables it. Automatic resume checks the interrupted writer's rights.

- [X] T024 [P] [US5] Add schedule and automatic-resume scenarios in `tests/service/test_schedule_roles.py` and `test_resume_roles.py` under `tests/service/`. Include queued starts, repeat ticks, stale Prefect state, missing writer, mixed plan creator/writer, and a role change between verify and resume.
- [X] T025 [US5] Add plan/sync operation and permission-lost pause reason to `infrahub_sync/client/models.py`, `product_store/models.py` and store upgrades. Preserve legacy sync targets and require explicit write settings on a transition to sync.
- [X] T026 [US5] Update `infrahub_sync/service/schedules.py` and `schedule_routes.py` for mode-specific create/change/pause/resume/delete. Validate merged settings and owner at the same revision. On eligible takeover and re-enable, atomically bind the new enabler before the next start.
- [X] T027 [US5] Implement read-only scheduled planning and permission checks at each immediate/queued start in `infrahub_sync/service/schedule_admission.py`, `flow.py` and `product_store/store.py`. On loss, pause and record skipped start together, then reconcile Prefect. Prove zero review branches, writes or proposed changes in plan mode.
- [X] T028 [US5] Update `infrahub_sync/service/liveness.py`, `resume_view.py` and `service.py` to re-evaluate the saved write authorizer before automatic verify, resume and execution. Preserve eligible interrupted state on refusal and allow manual recovery with a current Applier.
- [X] T029 [US5] Update existing schedule clients and `frontend/src/features/schedules/` to select mode, review takeover and explain pauses by account name and required role. Test read-only controls, explicit transition to writes and re-enabling as a different operator.

## Phase 8 — Integration and release

- [X] T030 Reconcile every route with T001, run the session/token and cross-client matrix from `tests/service/`, `tests/client/`, `tests/cli/` and `frontend/`, and execute [quickstart.md](quickstart.md) in a disposable deployment including both databases and the 031 adapter integration.
- [X] T031 [P] Update `docs/docs/guides/accounts.mdx`, `docs/docs/running-a-sync.mdx`, API, configuration, adapter, credential and schedule guidance, and `AGENTS.md`. Document migration, credential-use trust, paused work and role matrix. Add one release fragment under `changelog/`.
- [X] T032 Run format, lint, CLI sanity, offline unit, frontend, docs generation/build and applicable opt-in integration checks from `AGENTS.md`. Confirm migration retry, no secret disclosure, and no new permissions for the worker. Record results with the implementation PR.

## Dependencies and delivery strategy

T001–T008 establish authority and must precede the stories. US1 is the first demonstrable slice. US2's software portion requires 031; credential work can start independently. US3 supplies the admission/claim primitive for US5. US4 can proceed after the foundation. US1–US5 and integration checks must all pass before deploying the migrated policy across a live service. Keep any intermediate branch default-deny.

Within US1, prepare T009 while drafting T010. Within US2, T012 and T013 touch separate subsystems. Within US3, draft T015 while designing T016, then execute it after T017. Within US4, T019 can run against transaction changes before the UI work. Within US5, T024 can use fixtures while T025 is implemented. Coordinate edits to shared store models and generated client types across stories.

## Phase 9 — Amendment of 2026-12-07: four management roles

**Independent test:** An account with no role views every resource and plans, approves and applies a run. Each of Configuration Manager, Adapter Manager, Credential Manager and Account Manager adds only its management operations.

- [X] T033 Cut the role catalog in `infrahub_sync/account_roles.py` to the four management roles; give every human account (not `worker`) every read and every run and schedule permission; remove `read-adapter-builds` and map the build job route to the adapter view. Remove the one-time Viewer migration and its marker table in `infrahub_sync/product_store/store.py`.
- [X] T034 Remove the `permission-lost` schedule pause from the store, the schedule admission, the schedule service and the CLI. Revert the hidden-schedule marker.
- [X] T035 Update the tests under `tests/` to the four roles: remove cases of the removed roles, point revocation cases of queued writes, resumes and schedule starts at a disabled or deleted account, and keep every management-role case.
- [X] T036 Update `frontend/src/` to the four roles: role lists, permission gates and refusal texts; remove the schedule pause text for a lost role.
- [X] T037 Update `docs/`, `AGENTS.md`, `changelog/`, ADR 0066 and [acceptance.md](acceptance.md) to the four roles.
- [ ] T038 Run format, lint, the offline unit tier, frontend tests and build, docs build and the PostgreSQL legs; open the pull request stacked after PR 463.
