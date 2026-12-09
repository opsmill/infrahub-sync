# Tasks: Sync writes to destinations other than Infrahub (Sync side)

**Input**: Design documents from `dev/specs/036-write-non-infrahub-destinations/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: included. Constitution principle V requires tests with each change, and SC-002 to SC-006 are test
checks.

**Organization**: a setup phase that records the Infrahub fingerprints and adds a test destination adapter; a
foundational phase for the declaration facts and the capabilities invariant; one phase for each user story in the
order of plan.md; a phase of tasks that waited for spec 031 T281 or wait for the product owner; a final phase for
documents.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1 to US6 from [spec.md](./spec.md)
- **[#465]**: the task changes a file that PR #465 (spec 031 T281) also changes. Change only the lines the task
  needs, run it after the other unblocked tasks of its phase, and rebase on PR #465 before and after it. Since
  2026-12-08 this branch is stacked on the T281 branch (`031-t281-load-destination-adapter`).

## Path Conventions

Paths are relative to the repository root. No task edits a file under `infrahub_sync/adapters/` (design decision 6).
"R" numbers refer to [research.md](./research.md); "step" numbers to [plan.md](./plan.md).

Each task that touches code ends with `uv run invoke format`, `uv run invoke lint` and the targeted tests it names;
each phase ends with `uv run invoke tests.tests-unit`. Each user-visible change carries a news fragment under
`changelog/`.

---

## Phase 1: Setup

- [X] T001 Record the Infrahub fingerprints before any product change (step 0, FR-015, SC-002): create
  `tests/runtime_schema/test_infrahub_fingerprint_unchanged.py`, which computes
  `compute_consumed_schema_fingerprint` and the plan checksum for a named list of Infrahub fixtures and compares them
  with values captured on the current branch head. The list includes the snapshots of
  `tests/runtime_schema/test_projection.py`, the configuration of
  `tests/product_store/test_validate_destination_schema.py`, the `default` IP namespace case of
  `tests/plan/test_destination_only_peer.py` (a destination-only peer) and one plan with a relationship update.
  Commit it alone, before T003.
- [X] T002 [P] Add a test destination adapter for the contract in `tests/helpers/external_destination.py`: a class
  named for the adapter `peeringmanager` with `read_destination_schema(package, branch)` returning a fixed snapshot,
  `new_peer_resolver()`, `apply_planned_operation(*, operation, peers)` writing to an in-memory store, the
  `DestinationNodeReader` methods, `destination_binding = DestinationBindingRecord(url=..., branch=None)`, and a
  switch that makes a write raise `requests.HTTPError` with a chosen status code. Add its declaration document
  (`roles: ["source", "destination"]`, `destination_write_operations: ["create", "update"]`,
  `destination_schema_read: true`) in `tests/fixtures/declarations/peeringmanager-destination.json`.

---

## Phase 2: Foundational (blocks every story)

- [X] T003 Test the destination facts of an installed declaration (FR-001, FR-002; [contracts/declaration.md](./contracts/declaration.md))
  in `tests/adapter_files/test_destination_declaration.py`: `["source"]`, `["destination"]` and
  `["source", "destination"]` parse; `destination_write_operations` defaults to `[]` and
  `destination_schema_read` to `false`; refused with `adapter-declaration-invalid` and the field name: the role
  `destination` without `destination_schema_read: true`; `destination_schema_read: true` without the role
  `destination`; write operations without the role `destination`; duplicate write operations. An install named
  `infrahub` is still refused with `adapter-name-reserved` (`infrahub_sync/service/adapter_checks.py:46`). The packaged declaration `infrahub_sync/adapters/infrahub.adapter.json` still parses with
  `parse_packaged_declaration`. Every declaration in `tests/fixtures/` that parses today still parses to the same
  facts.
- [X] T004 Implement T003 in `infrahub_sync/adapter_files/declaration.py` (step 1): move `destination_write_operations`
  from `PackagedDeclaration` (line 404) to `AdapterDeclaration`; add `destination_schema_read: bool = False`; replace
  `_require_source_only` of `AdapterFileDeclaration` (lines 367-373) with validators for the accepted role lists and
  the FR-002 rules, on `AdapterFileDeclaration` only; keep `PackagedDeclaration._require_packaged_roles` and
  `_require_destination_role`; `format_version` stays 1. Update the module docstring (lines 1-12).
- [X] T005 Test the capabilities invariant (FR-006, FR-007, FR-009) in
  `tests/configuration/test_destination_capabilities.py`: a declaration with `destination_schema_read: true` and no
  accessor gives `destination_schema_validation: true`; an accessor without the declared field (the packaged Infrahub
  declaration with its `ADAPTER_CODE` entry) gives `true`; neither gives `false`; write operations come from an
  installed declaration as well as a packaged one; `DestinationSchemaAccessor` accepts `None` as the branch.
- [X] T006 Implement T005 (step 2): in `infrahub_sync/adapter_files/declaration.py` `declared_capabilities` (lines
  536-565), pass `declaration.destination_write_operations` for every declaration and set
  `destination_schema_validation = declaration.destination_schema_read or destination_schema_accessor is not None`;
  in `infrahub_sync/configuration/capabilities.py`, change the rule at line 130 to "an accessor implies validation"
  and the type at line 42 to `Callable[[ConfigurationPackage, str | None], Mapping[str, Any]]`. `ADAPTER_CODE`
  (line 844) stays.
- [X] T007 Test and implement the configuration check of a destination that declares the read but has no accessor in
  this process (step 2, FR-022 fallback): in `infrahub_sync/configuration/schema_validation.py` (lines 438-450), such
  a destination is not read; the result says `destination_read: "not_read"` with the reason `worker`, and no error
  finding is added. Test in `tests/configuration/test_schema_validation.py`.

**Checkpoint**: T001 still passes; an installed declaration can state the destination facts.

---

## Phase 3: User Story 3 - Register a configuration that writes to an installed destination adapter (Priority: P2)

Placed first among the stories because every other story needs a registered configuration. Independent test: the
acceptance scenarios of User Story 3 against stored declarations, with no adapter module imported.

- [X] T008 [P] [US3] Test the destination declaration at registration (FR-010, FR-011, SC-003) in
  `tests/product_store/test_destination_declaration_source.py`: with an active version of `peeringmanager` that
  declares the destination facts (T002 fixture), registration of a package whose destination is `peeringmanager`
  has no error finding; with no active version, the finding is `missing-adapter` at `/configuration/destination`;
  with a declaration of role `source` only, the existing role finding of `infrahub_sync/configuration/validation.py:464`;
  a requested `delete` gives the unsupported write finding; no module of the test adapter is in `sys.modules` after
  each case. `validated` still names the source version only (R3).
- [X] T009 [US3] Implement T008 in `infrahub_sync/product_store/adapter_versions.py` (`RegistryDeclarationSource`,
  lines 530-590; step 3): read the active version of the destination adapter when the destination name is not in
  `SYNC_ADAPTER_NAMES` and differs from the source; `for_package` takes the destination name. Do the same in
  `declarations_of_configuration` (lines 597-623), which the credential release and the run use
  (`infrahub_sync/service/service.py:620`, `infrahub_sync/service/credential_actions.py:650`), so that a stored
  credential of a `peeringmanager` destination is released with the fields of its declaration. Update the callers of
  `RegistryDeclarationSource.for_package` (`infrahub_sync/product_store/store.py:7932`, `:7948`). Test the credential
  release case in `tests/service/test_worker_credentials_route.py`.
- [X] T010 [P] [US3] Test destinations without branches (FR-012, FR-013) in
  `tests/configuration/test_destination_branches.py` and `tests/service/test_schedule_admission.py`:
  `destination_has_branches("infrahub")` is true and false for `peeringmanager` and for `my-infrahub`;
  `destination_branch` returns `None` for `peeringmanager` and the result of `effective_destination_branch` for
  `infrahub`; a schedule with the write target `branch-review` for `peeringmanager` is refused with `422
  destination-has-no-branches`; a run request that names a branch for `peeringmanager` is refused with
  `destination-has-no-branches`; `destination.settings.branch` on a `peeringmanager` destination gives the finding
  `destination-branch-unsupported` at `/configuration/destination/settings/branch`.
- [X] T011 [US3] Implement T010 (step 4): add `destination_has_branches(name)` (exact name `infrahub`) and
  `destination_branch(settings, name, run_branch) -> str | None` to `infrahub_sync/configuration/runtime.py`, keeping
  `effective_destination_branch` unchanged; use `destination_branch` in `infrahub_sync/configuration/schema_validation.py:148`,
  `infrahub_sync/service/service.py:482` (refuse a branch for a destination without branches),
  `infrahub_sync/service/schedule_admission.py:368`, and `infrahub_sync/utils.py:191` and `:334`; refuse the
  `branch-review` write target in `infrahub_sync/service/schedule_admission.py` and at schedule creation
  (`infrahub_sync/service/schedules.py`); add the finding in `infrahub_sync/configuration/validation.py`. Add the two
  codes to the HTTP API reference `docs/docs/reference/sync-http-api.mdx`.

**Checkpoint**: a configuration with a `peeringmanager` destination registers without importing adapter code; T001
passes.

---

## Phase 4: User Story 1 - Write a saved plan to Peering Manager (Priority: P1)

Independent test: plan, apply, `verify` and resume with the test destination of T002 passed to the run directly.
The run through the installed adapter version is T029, done on 2026-12-08 after the rebase onto T281.

- [X] T012 [P] [US1] Test the run parameter `registered_destination` (FR-003, FR-004, FR-008, FR-014) in
  `tests/runtime_schema/test_registered_destination.py`: `build_runtime_model_plan` with
  `registered_destination` set to the T002 classes reads the schema through `read_destination_schema` with
  `branch=None`, records a schema fingerprint that changes when the snapshot changes, and skips
  `_registered_destination_classes`; a class without `read_destination_schema` is refused before any read, naming
  the adapter and the method; without `registered_destination`, an Infrahub run is unchanged (T001 passes).
- [X] T013 [US1] [#465] Implement T012 in `infrahub_sync/runtime_schema/worker.py` (step 5): add
  `RegisteredDestinationClasses` (adapter class, model base, declaration) beside `RegisteredSourceClasses` (line 88)
  and the parameter `registered_destination` of `build_runtime_model_plan` (line 247); when given, use its
  `read_destination_schema` as the accessor and `destination_branch` for the branch and the `nobranch` mapping
  (lines 294-307), and do not call `_registered_destination_classes` (line 286). Do not change line 71 or
  `_registered_destination_classes` itself; T281 replaces them.
  Note 2026-12-08: after the rebase onto T281, `_destination_classes` of T281 gives the classes on both paths, and
  `RegisteredDestinationClasses` is defined once.
- [X] T014 [P] [US1] Test plan, apply, `verify` and resume with the test destination (US1 scenarios 1 to 6) in
  `tests/plan/test_external_destination_apply.py`: the plan has create and update operations and a binding with
  `branch: None`; apply writes each operation through `apply_planned_operation` and resolves peers through the
  resolver; `verify` reports `matches`, then `differs` after a change in the store, then `missing` after a removal;
  an apply stopped after two operations resumes without writing them again; a changed snapshot between plan and
  apply is refused as schema drift; a destination class without `destination_binding` is refused before the plan is
  saved.
- [X] T015 [US1] Implement what T014 needs outside `worker.py`: refuse a run whose destination gives no
  `destination_binding` in `infrahub_sync/potenda/__init__.py` (near line 1027, not line 269), with a message that
  names the adapter.
- [X] T016 [P] [US1] Test and implement the destination-only peers of a destination outside Sync (FR-016) in
  `infrahub_sync/plan/destination_only_peer.py` (lines 59-75), `infrahub_sync/plan/derive.py` (lines 715, 1041) and
  `infrahub_sync/plan/problems.py` (line 783): when the run has a `registered_destination`, read
  `human_friendly_id` from the runtime snapshot; otherwise keep reading the adapter's `schema` attribute. Test in
  `tests/plan/test_destination_only_peer.py` with the T002 destination; T001 passes unchanged.
- [x] T017 [US1] [#465] Add the peer resolver Protocol (FR-005, step 8): create `infrahub_sync/plan/peer_resolver.py`
  with `PeerResolver` (`remember(kind, identity, node_id) -> None`, `resolve(*, peer_kind, identity,
  referring_operation_id) -> str`), and change only the import at `infrahub_sync/plan/write_surface.py:23` to use
  it. Add `tests/plan/test_peer_resolver_protocol.py`, which checks with `ty` and at runtime that
  `infrahub_sync.adapters.infrahub.PeerResolver` and the T002 resolver satisfy the Protocol. Tell the session on
  PR #465 (through the user) before committing.
  Partly blocked: the Protocol and its test are done. The import change at `write_surface.py:23` is not made,
  because with it `ty` refuses `InfrahubAdapter` as a `PlannedWriteDestination`
  (`tests/adapters/test_infrahub_planned_write.py`, `_statically_conforms`): the adapter types the parameter
  `peers` of `apply_planned_operation` with its own resolver class, which is narrower than the Protocol. The
  fix is that annotation in `infrahub_sync/adapters/infrahub.py`, which this specification does not change; the
  import change waits for it (PR #465, or the move of the Infrahub module).
  Done 2026-12-08: the product owner allowed this one edit under `infrahub_sync/adapters/`. In
  `infrahub_sync/adapters/infrahub.py`, the `peers` parameter of `apply_planned_operation` is typed with the
  `PeerResolver` Protocol, and `infrahub_sync/plan/write_surface.py` imports the Protocol. `ty` reports no error.

**Checkpoint**: the P1 path works with a destination passed in directly; T001 passes.

---

## Phase 5: User Story 2 - A team that writes to Infrahub sees no change (Priority: P1)

Independent test: T001, plus the payload check.

- [X] T018 [P] [US2] Test that the payload field check before dispatch still runs for Infrahub and is skipped for the
  T002 destination (FR-017) in `tests/test_potenda_check_plan.py`. No code change in
  `infrahub_sync/potenda/__init__.py:261-285`.
- [X] T019 [US2] Run T001 and the full unit tier after Phases 3 and 4, and record the result in
  `dev/specs/036-write-non-infrahub-destinations/quickstart-results.md`.

---

## Phase 6: User Story 4 - An operator understands why a write to Peering Manager failed (Priority: P2)

Independent test: the acceptance scenarios of User Story 4 with the T002 destination.

- [X] T020 [P] [US4] Test the classification (FR-019, SC-004; [contracts/failure-types.md](./contracts/failure-types.md))
  in `tests/service/test_failure_cause.py` and `tests/service/failure_cases.py`, parametrized over every status from
  400 to 599 raised by the T002 destination during apply, as `requests.HTTPError` and `httpx.HTTPStatusError`,
  directly and wrapped in an adapter exception: 401 and 403 unchanged; 404 `destination_peer_missing`; 429 and 5xx
  `destination_unavailable` with a next action that names a resume; every other 4xx `destination_rejected_write`;
  none `internal_error`. A read failure with the same statuses keeps its current class. In
  `tests/plan/test_external_destination_apply.py`, a `requests.HTTPError`, a `requests.Timeout` and an
  `httpx.HTTPStatusError` raised by `apply_planned_operation` are recorded as a failed operation with the partial
  apply record (FR-018a), and the run can be resumed.
- [X] T021 [US4] Implement T020 (step 6): add `requests.RequestException` and `httpx.HTTPError` to
  `OPERATIONAL_APPLY_FAILURES` in `infrahub_sync/potenda/__init__.py` (lines 82-86); then, in
  `infrahub_sync/service/failure_cause.py`, an HTTP status found anywhere in
  the cause chain, when the explicit chain holds `OperationApplyFailedError`, maps as the contract says; add
  `destination_unavailable` to `_DESTINATION_TYPES` and `_RESUMABLE_TYPES` (line 507); add it to `FailureType` in
  `infrahub_sync/client/models.py:1478` and its docstring; regenerate `frontend/src/api/types.generated.ts`; add it to
  `docs/docs/reference/sync-http-api.mdx` and `docs/docs/running-a-sync.mdx`.
- [X] T022 [P] [US4] Test that the record names the destination (FR-020) in `tests/service/test_flow_and_prefect.py`:
  a failed apply to `peeringmanager` gives a record whose destination is `peeringmanager` and whose rejected-write
  text names it, not Infrahub.
- [X] T023 [US4] Implement T022: pass the configuration's destination name to `failure_record` from
  `infrahub_sync/service/flow.py` (lines 2003-2011), and make `_rejected_write_template`
  (`infrahub_sync/service/failure_cause.py:439`) name that destination. `APPLY_DESTINATION_ADAPTER` (line 82) stays
  the default for callers that have no configuration.
- [X] T024 [US4] Test and implement the message of a failed HTTP write (FR-020) in `infrahub_sync/potenda/__init__.py`
  (`_operational_failure_summary`, lines 340-359): look for an HTTP status in the cause chain and render the
  destination, the status code, the exception type name and the operation; for an exception whose module is not
  part of `infrahub_sync`, render only its type name. Test in `tests/cli/test_failure_output.py` with an adapter
  exception whose text holds a token and a response body: neither appears.

---

## Phase 7: User Story 5 - Convert a v2 configuration that wrote to Peering Manager (Priority: P3)

Independent test: the acceptance scenarios of User Story 5 with a fake Sync API reader.

- [X] T025 [P] [US5] Test the converter (FR-021, SC-005) in `tests/configuration/test_conversion.py` and
  `tests/configuration/test_conversion_declarations.py`: with an active `peeringmanager` version that declares the
  destination facts, a v2 configuration with a Peering Manager destination converts, reads no destination schema,
  and registers with no error finding; with a role `source` declaration, the refusal says that the adapter does not
  declare the role `destination`; an Infrahub destination still gets the live-schema fill.
- [X] T026 [US5] Implement T025 (step 7): `declarations_from_api`
  (`infrahub_sync/configuration/conversion_declarations.py:109-135`) reads the active versions of the source and
  the destination; `ConversionDeclarations.get` returns the destination declaration; in
  `infrahub_sync/configuration/conversion.py` remove `_ONLY_DESTINATION` (line 321) and the refusal at line 503,
  refuse only a destination whose declaration has no role `destination`, and change `_destination_reason` (line 552);
  in `infrahub_sync/cli.py` call `_with_live_schema` (line 1278) only for an Infrahub destination; update the comment
  and the `pragma: no cover` at `infrahub_sync/configuration/conversion_live_schema.py:81`.

---

## Phase 8: User Story 6 - Check a configuration against its destination as a worker job (Priority: P3)

The product owner amended Principle VI to version 4.1.0 on 2026-12-08 (research R8) and decided that every
destination, Infrahub included, runs this check as a worker job. The synchronous Infrahub check is removed, and the
Sync API no longer reaches the interim answer of T007 (`destination_read: "not_read"`, reason `worker`): it passes no
destination options, and the worker passes the schema read of the adapter it loaded. Independent test: the
acceptance scenarios of User Story 6.

- [X] T027 [P] [US6] Test the job (FR-022, SC-006; [contracts/destination-check-job.md](./contracts/destination-check-job.md))
  in `tests/service/test_destination_check_job.py` and `tests/product_store/test_destination_check_jobs.py`: both
  `/validate` routes answer `202` with `check_id`, `state: "queued"` and the findings that read no destination when
  `branch` or `destination=true` is given; `200` as today otherwise; `branch` for a destination without branches is
  `422 destination-has-no-branches`; `GET /configs/checks/{check_id}` returns `queued`, `running`, `done` with the
  same body as today's synchronous answer for the same Infrahub package and branch, and `failed` with a failure type;
  `worker_seen: false` with no live worker; `404 check-not-found`; only the starter or an administrator reads it;
  the table works on SQLite and PostgreSQL; old jobs are removed with old run records.
- [X] T028 [US6] Implement T027 (step 9), with T032: the table and its store methods in `infrahub_sync/product_store/`
  (`store.py`, `configs.py`, a migration as the other tables do), the routes in
  `infrahub_sync/service/config_routes.py` (lines 833 and 910, and the new `GET`), the stage `destination-check` in
  `infrahub_sync/service/flow.py` (`ServiceStage`, line 262) that loads the destination adapter, reads the schema
  and runs `collect_destination_schema_findings`, the client methods in
  `infrahub_sync/client/client.py` (lines 529, 549) and models, `--destination` and the wait in
  `infrahub_sync/cli.py` (`configs validate`, line 948; `configs check`, line 1119), and the queued and running
  states in `frontend/src/features/configurations/PackageReview.tsx` and `package-review.ts` with tests in
  `PackageReview.test.tsx`. Add a changelog fragment of type `changed` for the `202` answer.
  - Done 2026-12-08 (T027 and T028). The table is a new statements module,
    `infrahub_sync/product_store/destination_checks.py`, created whole on an earlier database like the other
    new tables; the store has no migration tool. The product store removes no run record, so a job that ended
    more than seven days ago is removed when a new job is written. The worker part is
    `infrahub_sync/service/destination_check_job.py`, called by the stage `destination-check` of `flow.py`. A
    destination check of a version now needs the permission to manage configurations, as the route map already
    required. `GET /configs/checks/{check_id}` also takes `offset` and `limit`, so `configs check` reads the later
    pages of one job. Tests: `tests/product_store/test_destination_check_jobs.py` (SQLite and the PostgreSQL
    dialect), `tests/service/test_destination_check_job.py`, and the synchronous-check tests of
    `test_config_routes.py` and `test_stored_destination_token.py` rewritten to run the job.

---

## Phase 9: Blocked tasks

### Waited for spec 031 T281 (PR #465); T031 waits for the Peering Manager adapter

- [X] T029 [US1] [#465] Pass the loaded destination to the run (step 10): in `infrahub_sync/service/flow.py`, give
  `build_runtime_model_plan` the `registered_destination` that the loader of T281 returns, and include the loaded
  destination declaration in the run declarations (`_DECLARATIONS`, line 251; `_DeclarationsWithLoadedAdapter`,
  line 1849) so that failures are classified with it. Test in `tests/service/test_flow_adapter_loading.py`.
  Done 2026-12-08, after this branch was rebased onto T281. T281 already gives `build_runtime_model_plan` the
  `registered_destination` of the loaded version and reads the stage settings with its declaration
  (`_run_adapters`, `_RunDeclarationsWithDestination`); `tests/service/test_flow_destination_loading.py` tests it.
  Added: a failure is classified with the declaration of the destination version that the run recorded with the
  role `destination`, or else of the active version (`_destination_declaration`), so an apply after a newer install
  is classified with the request errors of the version that it loaded. Test in
  `tests/service/test_failure_declarations.py`.
- [X] T030 [US1] [#465] Load the destination in the check that delays a scheduled start (FR-018): in
  `_destination_not_ready` (`infrahub_sync/service/flow.py:899-938`), load the destination adapter version through
  the loader of T281 with no run recorded, and call its `read_destination_schema` with `destination_branch` and no
  token. Test in `tests/service/test_flow_and_prefect.py` with an installed test destination.
  Done 2026-12-08 in `_installed_destination_not_ready`: the check loads the active version with `run_id=None`,
  checks the class with `registered_destination_schema_read` (the worker function, now public) and reads with
  `destination_branch` under `destination_token(None)`; what it loaded is released before it returns. With no
  claimed execution the check installs nothing (T241), so a worker that does not hold the version waits for
  nothing. The check looks for the directory below `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, or else below the temporary
  directory of the process, while a stage keeps it below its own scratch root when the variable is not set: without
  the variable, the check usually finds no directory and the start waits for nothing. The tests are in `tests/service/test_flow_destination_loading.py`, beside the installed test destination
  of T281, and not in `tests/service/test_flow_and_prefect.py`.
- [X] T031 [US1] Run the live quickstart against the Peering Manager demo ([quickstart.md](./quickstart.md), steps 1
  to 7), after the adapters specification delivers the Peering Manager adapter, and record each step with its time
  in `quickstart-results.md` (SC-001).
  Run on 2026-12-09 with `peeringmanager` 1.2.0 (adapters commit `051ae4a9a`) and stopped at the plan: steps 1 and 2
  pass, and the plan fails because the adapter cannot read the `status` object of a Peering Manager BGP group.
  Run again the same day with adapters commit `4c731c25`, which fixes that: steps 1 to 5 and 9 pass, and the resume
  of step 6 stops because Peering Manager requires `local_autonomous_system` on an internet exchange and the example
  does not map it. Run a third time with adapters commit `097e03b9`, whose example maps it: steps 1 to 6, 8 and 9
  pass, and step 7 fails because Sync refuses `verify` on the applied run (`409 run-execution-conflict`).
  Done 2026-12-09: Sync refuses `verify` on a run that holds its write admission for every destination, Infrahub
  included, and its own resume test (`tests/dev_stack/smoke/test_resume_interrupted_apply.py`) checks the result with
  a new plan instead. The product owner decided to correct the specification rather than Sync: acceptance scenario 3
  of User Story 1 and both quickstarts now run `verify` on the interrupted apply, before the resume, and check a
  successful apply or resume with a new plan that holds no create and no update (step 8, which passed). See `quickstart-results.md`, sections "T031: live quickstart against the Peering Manager
  demo", "T031, second run with adapters commit 4c731c25" and "T031, third run with adapters commit 097e03b9".

### Principle VI amendment (research R8), approved by the product owner on 2026-12-08

- [X] T032 [US6] With T028: amend constitution Principle VI in `.specify/memory/constitution.md` with the text that the
  product owner approves (MINOR version), then add the claim proof of a check job (verifier only, expiry), the
  release of the destination credential to that claim in `infrahub_sync/service/credential_routes.py` (lines
  177-188), the load of a destination outside Sync in the `destination-check` stage (with `load_destination_adapter`
  of T281 and `run_id=None`, as T030 does), and remove the
  synchronous check and the interim answer of T007. Test claim, expiry, wrong job, cross-job proof and audit in
  `tests/service/test_destination_check_job.py` and `tests/service/test_worker_credentials_route.py`.
  - Done 2026-12-08. Constitution 4.1.0 (`docs/docs/development/constitution.md`; `.specify/memory/constitution.md`
    links to it), recorded in ADR 0072 and in an amendment section of ADR 0057. The release route is
    `POST /worker/destination-checks/{check_id}/credentials` in `credential_routes.py`, with
    `CredentialActions.release_check`; the release also checks that the account that started the check is
    active and holds `manage-configurations` (the wording "an account holding manage-configurations" that the
    product owner decided on 2026-12-08). The Sync API no longer reads a destination schema:
    `destination_credential_values` and the reader of `ConfigurationRoutes` are removed.
  - Follow-up of 2026-12-08 (product owner): a job that no worker claims is removed after seven days with its
    package, and a new check of the same account for the same configuration version (or package checksum) ends
    the earlier queued or running job with the failure `replaced`, whose worker gets no credential and records no
    result. Tests in `tests/product_store/test_destination_check_jobs.py` and
    `tests/service/test_destination_check_job.py`.

### Waiting for the product owner's confirmation (no code)

- [x] T033 Ask the product owner, through the user, to confirm the reading of Principle I for a schedule that writes
  directly to a destination without branches (R11), or to cover it in the 035 amendment. Record the answer in
  spec.md, "Clarifications".
  Done 2026-12-08: the product owner confirmed the reading. The schedule writes directly to the destination, its
  creation needs `--write-to-default-branch`, and creating it is the human approval (constitution 4.0.0, ADR 0071).
  Recorded in spec.md, "Decided by the product owner (2026-12-08)". The Sync API already refused a creation
  without the explicit choice; the test
  `test_a_schedule_of_a_destination_without_branches_needs_the_explicit_default_branch` in
  `tests/service/test_schedule_admission.py` checks it.

---

## Phase 10: Polish and documents

- [X] T034 [P] Write `dev/adr/0072-destination-adapters-read-their-schema-through-a-class-method.md` (FR-024): the
  method `read_destination_schema`, the field `destination_schema_read`, the capabilities invariant, the peer
  resolver Protocol and the worker-job check, with the alternatives of research R1, R2, R4 and R8. Add it to
  `dev/adr/README.md`.
- [X] T035 [P] Update [ADR 0002](../../adr/0002-planned-write-destination-protocol.md) (the adapter-neutral peer
  resolver) and [ADR 0014](../../adr/0014-v3-writes-through-saved-plan-apply.md) (writes to destinations other than
  Infrahub) with a dated follow-up section each (FR-023).
- [X] T036 [P] Update `docs/docs/development/guides/adding-an-adapter.md` and `docs/docs/adapters/authoring-adapters.mdx`
  with the destination contract of [contracts/destination-adapter.md](./contracts/destination-adapter.md) (FR-023).
- [X] T037 [P] Update `docs/docs/adapters/infrahub.mdx`, `docs/docs/adapters/peering-manager.mdx` and
  `docs/docs/v2-to-v3.mdx`: Peering Manager as a destination, no branches and no branch review outside Infrahub, the
  converter keeps a Peering Manager destination (FR-023). Build with `uv run invoke docs.docusaurus` and lint with
  `rumdl`.
- [X] T038 Add the changelog fragments under `changelog/` for the destination contract, the new failure type, the
  converter and the branch refusals; run `uv run invoke docs.generate` for the command-line changes; run the
  command-line sanity checks of the constitution.
- [X] T039 Final check: T001 passes, `uv run invoke lint` is clean with no `ty` override, `uv run invoke
  tests.tests-unit` passes, no change under `infrahub_sync/adapters/` (`git diff --stat
  feat/git-only-adapter-alpha -- infrahub_sync/adapters/` is empty).

---

## Dependencies & Execution Order

- T001 first, alone. T002 can run with it.
- Phase 2 (T003 to T007) before every story.
- Phase 3 (US3) before Phase 4 (US1): a run needs a registered configuration. T010 and T011 can run in parallel with
  T008 and T009.
- Phase 4: T012 before T013; T014 after T013; T016 in parallel with T014; T017 last in the phase ([#465]).
- Phase 5 after Phases 3 and 4.
- Phases 6 and 7 depend only on Phase 2 and T002, and can run in parallel with Phases 3 to 5.
- Phase 8 is done (2026-12-08, after the product owner's answer on research R8); it depended on Phase 2 and T011.
- Phase 9: T029 and T030 are done (2026-12-08, after the rebase onto T281); T031 is done (2026-12-09, live run
  against the Peering Manager demo); T032 and T033 are done.
- Phase 10 after the phases it documents; T039 last.

### Parallel opportunities

- T002 with T001.
- T008, T010 in parallel; then T009, T011.
- T020, T022 and T025 are test tasks in different files and can be written in parallel once Phase 2 is done.
- T034 to T037 in parallel.

## Implementation Strategy

1. Setup and foundational phases, then US3 and US1 with the destination passed in directly: this is the smallest
   delivery that proves the contract (T001 to T019).
2. US4 and US5 next; they are independent of each other.
3. The documents (Phase 10) for what is built.
4. T029 and T030 are done on the T281 stack (2026-12-08); T031, the live quickstart, is done
   (2026-12-09).
5. T027, T028 and T032 are done after the product owner's answer (2026-12-08); T033 is done.
6. Rebase on PR #465 before and after each [#465] task, and on 035 when the stacks meet.
