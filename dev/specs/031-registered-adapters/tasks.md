# Tasks: Maintained adapters are registered, not built into Sync

**Input**: Design documents from `dev/specs/031-registered-adapters/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: included. Constitution principle V requires tests with each change, and FR-012, SC-002, SC-005 and
SC-006 are test matrices.

**Organization**: a setup phase with the spike that can stop the work, a foundational phase that builds the
adapter file, the registry and the loading step while every adapter still works from the package, then one
phase for each user story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1 to US5 from [spec.md](./spec.md)

## Path Conventions

Paths are relative to the repository root. The product store has one relational implementation
(`_RelationalRunStore` in `infrahub_sync/product_store/store.py`) used by `SQLiteRunStore` and
`PostgreSQLRunStore`, behind `ProductProjection`. Error codes and shapes are in
[contracts/](./contracts/); tables are in [data-model.md](./data-model.md). "R" numbers refer to
[research.md](./research.md).

Each change that touches code ends with `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`
and `uv run invoke tests.tests-unit`, and carries a news fragment under `changelog/`.

---

## Phase 1: Setup

### The spike (plan.md step 1). It touches no product code and can stop the work.

- [X] T001 Write a throw-away script under the scratch directory of the session (not in the repository) that
      builds an adapter file by hand for `ipfabricsync`: install `ipfabric` for CPython 3.13 and
      `linux_x86_64` into an empty directory with `uv pip install --target`, with binary distributions only,
      leave out every distribution that `uv sync --frozen --extra service` installs, add
      `infrahub_sync/adapters/ipfabricsync.py`, and zip the tree. The script refuses an unknown argument.
- [X] T002 Apply the checks of R3 to the file of T001 by hand and record each result in a new section
      "R23. Result of the spike" of `dev/specs/031-registered-adapters/research.md`: carried libraries that
      Sync provides, unmet requirements, and top-level module names that collide (expected:
      `urllib3-future` and the module `urllib3`). Record whether `urllib3-future` can be installed without
      the module name `urllib3`, and whether `ipfabric` then imports.
- [X] T003 [P] Repeat T001 and T002 for `slurpitsync` (`slurpit-sdk`) and for `msgraphsync` (the Azure and
      Microsoft Graph clients that `infrahub_sync/adapters/msgraphsync.py:27-66` imports), and record the
      results in R23. Record also whether a carried library installs under a namespace that a provided
      library uses, such as `opentelemetry/`, and whether a carried library needs a `.pth` file (R3).
- [X] T004 In the image built from this branch, for each of the three files: append the unpacked directory
      to `sys.path` in a process that holds the service profile, import the adapter module, and record in
      R23 the size of the file, the number of members, the unpacked size, the time to hash and unpack, the
      resident memory before and after, and whether a compiled library loads from `/tmp/infrahub-sync` in
      the Compose stack (plan.md Risks).
- [X] T005 Decide from R23. If the IP Fabric file cannot pass the module collision check, amend SC-002 and
      FR-001 in `dev/specs/031-registered-adapters/spec.md` for that adapter, record the decision in R23, and
      stop for the product owner before Phase 2. If a file exceeds a default limit of R5, change the default
      in R5 and in `contracts/adapter-file.md`.

### Scaffolding

- [X] T006 [P] Create the package `infrahub_sync/adapter_files/` with an empty `__init__.py` and a module
      docstring that states: nothing in this package imports or runs code from an adapter file, except
      `loading.py`, which runs only in the process of a run (FR-008).
- [X] T007 [P] Create the test adapter project `tests/fixtures/adapter_projects/sample/` in two versions,
      1.0.0 and 1.1.0: a `pyproject.toml`, a package `infrahub_sync_sample` with an adapter class and a model
      base that return records from a JSON file named by a setting, and `infrahub-sync-adapter.json`. Version
      1.1.0 removes one allowed setting. No third-party library.
- [X] T008 [P] Add the settings of `contracts/cli.md` to `infrahub_sync/service/settings.py`:
      `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` (flag, default off), `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES`
      (default 64 MiB), `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` (default 256 MiB),
      `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` (default 40000), `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` (default
      256 MiB), `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (an absolute path, default unset, meaning the scratch
      directory of the stage). An unknown or non-positive value raises
      `ValueError` naming the variable. Test in `tests/service/test_settings_adapters.py`, parametrized.

---

## Phase 2: Foundational (blocks every story)

### Declarations as data (plan.md step 2; FR-007 to FR-009, FR-012)

- [X] T009 Record the parity baseline before any change: `tests/configuration/test_declaration_parity.py`
      runs `collect_findings`, the warnings of `infrahub_sync/configuration/warnings.py` and
      `credential_field_map` for a fixed set of packages (each example under `examples/` that has a
      `package.yml`, plus one package for each finding code that depends on a declaration: an unknown
      setting, a missing credential setting, an absolute mapping endpoint for `genericrestapi` and
      `peeringmanager`, `incremental` on a source without it) and compares with JSON files under
      `tests/data/declaration_parity/`. Commit the files produced from the current table.
- [X] T010 Implement the declaration model in `infrahub_sync/adapter_files/declaration.py`: a frozen
      Pydantic model with `extra="forbid"` and the fields and rules of the table in
      `contracts/adapter-file.md` ("An unknown field is refused"; "`roles`: exactly `["source"]` for an
      adapter file"; "`rules`: an unknown name is refused"), a function `parse_declaration(bytes)` that
      raises one error class carrying the code `adapter-declaration-invalid`, `adapter-declaration-missing`
      or `adapter-format-unsupported` and the field name, and a function that converts a declaration to the
      facts that validation reads today.
- [X] T011 [P] Test T010 in `tests/adapter_files/test_declaration.py`: one case for each rule of the table,
      parametrized, and the Infrahub declaration with both roles and no `entry`.
- [X] T012 Implement the rule `relative-mapping-endpoints` in `infrahub_sync/adapter_files/declaration.py`
      from `_validate_relative_rest_mapping_endpoints` (`infrahub_sync/configuration/capabilities.py:167`):
      same finding code `unsafe-rest-request-endpoint`, same severity, same location
      `/configuration/schema_mapping/{i}/mapping`, same message.
- [X] T013 Write the nine declarations from the four tables of today
      (`BUILTIN_ADAPTER_CAPABILITIES`, `_FIXED_CREDENTIAL_FIELDS` and the `auth_method` tables,
      `ADAPTER_CREDENTIAL_ENV_VARS` in `infrahub_sync/execution.py:205`, `_REQUEST_ERROR_MODULES` in
      `infrahub_sync/service/failure_cause.py:215`): `infrahub_sync/adapters/infrahub.adapter.json` and, for
      now, `infrahub_sync/adapters/declarations/<name>.adapter.json` for the eight source adapters.
- [X] T014 Introduce `DeclarationSource` in `infrahub_sync/configuration/capabilities.py`: an object with
      `get(name) -> declaration | None`. Add `PackagedDeclarationSource`, which reads the JSON documents of
      T013. Keep the two accessors and the lineage check of the Infrahub adapter as code selected by the
      name `infrahub`.
- [X] T015 Make every reader take a `DeclarationSource`: `infrahub_sync/configuration/validation.py`
      (`_accumulate`, `:541`), `warnings.py:141`, `schema_validation.py:384,409`,
      `credential_admission.py:134`, `runtime.py:51`, `infrahub_sync/service/credential_actions.py:605`,
      `infrahub_sync/runtime_schema/worker.py:127`, `infrahub_sync/execution.py:1442`,
      `infrahub_sync/service/failure_cause.py`, and the conversion modules
      (`conversion.py:450-689`, `conversion_credentials.py:75`, `conversion_live_schema.py:73`). Callers in
      `infrahub_sync/product_store/configs.py` and `infrahub_sync/service/` pass the packaged source.
- [X] T016 Remove `BUILTIN_ADAPTER_CAPABILITIES`, `_FIXED_CREDENTIAL_FIELDS`, `ADAPTER_CREDENTIAL_ENV_VARS`
      and `_REQUEST_ERROR_MODULES`, and the `validator` field of the dataclass. Run T009: the findings must
      equal the baseline. Rewrite `tests/configuration/test_contracts.py:1744-1757` (the frozen set of nine)
      and `tests/configuration/test_conversion.py:95` to read the declarations.

### The adapter file (plan.md step 3; FR-006, FR-015, FR-045, FR-046)

- [X] T017 Implement `infrahub_sync/adapter_files/archive.py`: `read_archive(file) -> ArchiveView` that
      validates the directory of the zip before reading any member (regular files only, no encryption, no
      duplicate or case-colliding names, no absolute path, no `..`, the three limits of T008), exposes the
      declaration bytes and each `*.dist-info` through `importlib.metadata.PathDistribution(zipfile.Path(...))`,
      and `unpack(file, directory)` that enforces the limits again while writing and renames a staging
      directory into place, as `extract_bundle` does (`infrahub_sync/product_store/bundle.py:168-255`).
      Codes: `adapter-file-unreadable`, `adapter-file-too-large`.
- [X] T018 [P] Test T017 in `tests/adapter_files/test_archive.py`: one archive for each refusal, a
      compressed member accepted, and a size above the limit refused before any member is read.
- [X] T019 Write the generator of the provided libraries in `tasks/adapters.py`
      (`invoke adapters.provided-libraries`): from the environment of `uv sync --frozen --extra service`,
      each distribution with its version and its top-level module names read from `RECORD` (for each name,
      whether it is a namespace package, and for a namespace the paths below it, R3), written to
      `infrahub_sync/provided_libraries.json` in the shape of `contracts/adapter-file.md`. Add the file to
      the wheel in `pyproject.toml`. Add `tests/test_provided_libraries.py`, which fails when a distribution
      or a version differs from `uv.lock`.
- [X] T020 Implement the library checks in `infrahub_sync/adapter_files/libraries.py`: the three checks and
      the three member rules of R3, and the tag rule of R4, each returning its code
      (requirement markers are evaluated for the Python version and platform of `provided_libraries.json`;
      a carried library that declares an entry point in the group `infrahub_sync.adapters` is refused;
      tags are compared with `packaging.tags`)
      (`adapter-library-provided`, `adapter-library-version`, `adapter-library-missing`,
      `adapter-module-collision`, `adapter-file-unexpected-member`, `adapter-platform-mismatch`,
      `adapter-entry-outside-file`). Add `stored_libraries(view)`, which returns the JSON of the column
      `libraries`, and `check_stored_libraries(stored, provided)`, which runs the version check from that
      JSON alone.
- [X] T021 [P] Test T020 in `tests/adapter_files/test_libraries.py`: one archive for each code,
      parametrized, built in a fixture from fake `*.dist-info` directories; a `.pth` file, a
      `sitecustomize.py`, a module named `json`, a member in no `RECORD`, and a carried library with no
      `*.dist-info` (SC-006).
- [X] T022 Implement the signature in `infrahub_sync/adapter_files/signature.py`: read
      `infrahub_sync/adapter_signing_keys.json` (key identifier, public key, state), verify an Ed25519
      signature over the bytes with `cryptography`, and return the key identifier or `None`. Import
      `cryptography` inside the function, so that the base install stays free of it. Add the keys file with
      one test key that only the tests can sign with, marked as a test key and refused outside tests.
  Obsolete since 2026-11-30 (Phase 11): the signature is removed (decision F); T145 removes the module
- [X] T023 [P] Test T022 in `tests/adapter_files/test_signature.py`: a valid signature, a changed byte, an
      unknown key, a retired key, and no `cryptography` import at module import
      (`tests/test_no_prefect_import.py` shows the pattern).
  Obsolete since 2026-11-30 (Phase 11): the signature is removed (decision F); T145 removes the test
- [X] T024 Implement the build command in `infrahub_sync/adapter_files/build.py` and
      `infrahub_sync/cli_adapters.py` (`adapters build`, `contracts/cli.md`): install the project and its
      requirements into an empty directory with `uv pip install --target` for the target tag and platform,
      binary distributions only; remove the provided libraries; write the declaration with the derived tag
      and platform; run T017 and T020; write the archive with sorted members and a fixed timestamp; load the
      classes named by `entry` from the archive in a new process. Leave no file when a check fails.
  Obsolete since 2026-11-30 (fourth session): the path through `uv export`, `uv build`, the build backend and the load check is removed; T174 makes `adapters build` a thin caller of the one build code
- [X] T025 Test T024 in `tests/adapter_files/test_build.py` with the two versions of the test adapter of
      T007, and a session fixture `sample_adapter_files` in `tests/conftest.py` that later tests reuse. A
      second build of the same inputs gives the same SHA-256.
  Obsolete since 2026-11-30 (fourth session): T174 rewrites the test for the one build code

### Registration (plan.md step 4; FR-013 to FR-021)

- [X] T026 Add the table `adapter_versions` to `_SCHEMA` in `infrahub_sync/product_store/store.py` with the
      columns of data-model.md: "Primary key `(adapter_name, adapter_version)`"; "`signature_state`:
      `opsmill`, `image` or `none`"; "`origin`: `api` or `image`"; "`state`: `registered` or `removed`";
      "`sha256`: 64 hexadecimal characters. Never changes for a key". Add check constraints for the three
      enumerations. No column is added to an existing table.
- [X] T027 Add the receipt resource kind `adapter_version`: a new name for the check constraint and for the
      SQLite triggers of `mutation_receipts` (`store.py:408-441`), so that an existing database keeps
      working. Test on a database created before the change in `tests/product_store/test_receipt_kinds.py`.
- [X] T028 Implement `infrahub_sync/product_store/adapter_versions.py`: `register_adapter_version`
      (insert; same key and same `sha256` returns the row; same key and another `sha256` raises
      `AdapterVersionExistsError`; a `removed` row with the same `sha256` returns to `registered`),
      `read_adapter_version`, `list_adapter_versions` with the cursor of `infrahub_sync/service/paging.py`,
      and `newest_supported_version(name, sync_version)`. Each write records its audit event in the same
      transaction.
- [X] T029 [P] Test T028 in `tests/product_store/test_adapter_versions.py` on SQLite, and on PostgreSQL when
      `PRODUCT_STORE_TEST_POSTGRESQL_DSN` is set: each state move, and two concurrent registrations of one
      key.
- [X] T030 Add the event family `adapter` and the related resource kind `adapter_version` to
      `infrahub_sync/product_store/models.py` (`EVENT_TYPE_PATTERN` `:755`, `RelatedResourceKind` `:757`,
      `_RELATED_KIND_ORDER`), the detail keys `adapter_version`, `sha256` and `signature_state` to
      `EventDetails` (`:814`), and a builder `adapter_event` in `infrahub_sync/service/events.py`.
- [X] T031 Add the object namespace to `infrahub_sync/service/storage.py` and
      `infrahub_sync/product_store/store.py`: `put_adapter_file` (key
      `adapters/<name>/<version>/<sha256>/file`, `put(if_absent=True)`, an object already present counts as
      success), `read_adapter_file` (bounded read, then size and SHA-256 checks) and `delete_adapter_file`.
- [X] T032 Add `infrahub_sync/maintained_adapters.json` (the ten names) and a reader in
      `infrahub_sync/adapter_files/__init__.py`, with a test that it equals the names of the declarations.
  Obsolete since 2026-11-30 (Phase 11): `maintained_adapters.json` is removed (decision F); T145 removes it, and T143 reserves the names of the image list instead
- [X] T033 Implement the registration action in `infrahub_sync/service/adapter_actions.py`, on the pattern of
      `credential_actions.py` (`require_permission`, `_mutate` with the receipt): read the body in chunks up
      to the limit (`413 adapter-file-too-large`), run T017, T010, T020 against the provided libraries and
      the tag of the API process, the `sync_versions` check, the signature rules of
      `contracts/adapter-file.md` (`adapter-signature-invalid`, `adapter-signature-required`,
      `adapter-short-name-requires-signature`), store the object (`503 object-store-unavailable` on
      failure, nothing recorded), then insert the row and the event in one transaction. A refusal records
      `adapter.registration-refused` with its code and stores nothing.
- [X] T034 Add the routes in `infrahub_sync/service/adapter_routes.py` and the models in
      `infrahub_sync/service/adapter_models.py` and `infrahub_sync/client/models.py`: `POST /api/adapters`,
      `GET /api/adapters`, `GET /api/adapters/{name}/versions/{version}` (`contracts/http-api.md`). Mount the
      router in `infrahub_sync/service/app.py` (`_include_routers`, `:329`).
  Obsolete since 2026-11-30 (Phase 11): the registration route `POST /api/adapters` is replaced by the install routes of T136
- [X] T035 Test T033 and T034 in `tests/service/test_adapter_registration.py`: one refusal for each code of
      `contracts/adapter-file.md`, parametrized, each asserting that no row and no object exists; the
      idempotent second registration; an account that is not an administrator (`403`, with the refusal
      event); the list and the read by any account; the setting off and on (SC-005).
- [X] T036 [P] Add `register_adapter`, `list_adapters` and `get_adapter_version` to
      `infrahub_sync/client/client.py` (the body is sent as a stream), with tests in
      `tests/client/test_adapters.py`.
  Obsolete since 2026-11-30 (Phase 11): `register_adapter` of the client is replaced by the install of T137
- [X] T037 Add `adapters register`, `adapters list` and `adapters show` to `infrahub_sync/cli_adapters.py`
      and register the group in `infrahub_sync/cli.py` (`:605` shows the credentials group). Tests in
      `tests/cli/test_adapters_command.py`.
  Obsolete since 2026-11-30 (Phase 11): `adapters register` is replaced by `adapters install` (T137)
- [X] T038 [P] Regenerate `docs/docs/reference/cli.mdx` with `uv run invoke docs.generate`, add the three
      routes to `docs/docs/reference/sync-http-api.mdx`, and regenerate
      `frontend/src/api/types.generated.ts`. Update `tests/service/test_http_api.py` and
      `tests/service/test_worker_route_boundary.py` for the new routes.

### Runs load a registered adapter, with the built-in ones as a fallback (plan.md step 5)

- [X] T039 Amend constitution principle III in `docs/docs/development/constitution.md` (`:71-86`): an
      adapter lives in its own project under `adapters/<name>/` or, for the Infrahub adapter, in
      `infrahub_sync/adapters/`; the other rules of the principle stay. Set the version to 2.0.0 and the
      amendment date, and add the written proposal and the migration plan as
      `dev/adr/0058-a-maintained-adapter-is-a-registered-file.md` (FR-049). This is the first change of the
      step.
- [X] T040 Add the tables `configuration_adapters`, `configuration_version_adapters` and `run_adapter_uses`
      to `_SCHEMA` with the rules of data-model.md: "`configuration_adapters`: primary key `config_id` with
      `role`"; "`adapter_name`: never changes for a row"; "`configuration_version_adapters`: primary key
      `(config_id, registry_version, role, adapter_version)`"; "Never updated and never deleted";
      "`run_adapter_uses`: holds copies, not references". Add the index on
      `configuration_adapters (adapter_name, adapter_version)`.
  Obsolete since 2026-11-30 (Phase 11): the table `configuration_adapters` is dropped (decision A); T130 removes it
- [X] T041 Make `create_configuration` (`store.py:3855`) insert the row of `configuration_adapters` with
      `newest_supported_version` and the row of `configuration_version_adapters`, and make
      `add_configuration_version` (`:4000`) insert the validation row for the adapter version that the
      configuration uses, in the same transaction as `_insert_version_credentials`. A source named
      `infrahub` gets no row (FR-022b). Until T073, a source whose adapter has no registered version also
      gets no row, and nothing is refused for it (the fallback of plan.md step 5). For any other
      configuration with no row, a new version answers `409 config-uses-no-adapter-version`, unless the
      request names `adapter_version`: then one transaction validates with that version, registers the
      configuration version, inserts the validation row and sets the adapter version of the configuration
      (FR-022). The store method receives the adapter version that the service validated with, compares
      it under the lock of the `configuration_adapters` row, and answers `409 config-adapter-changed` when
      it differs. Add `--adapter-version` to `configs version` in `infrahub_sync/cli.py`.
  Obsolete since 2026-11-30 (Phase 11): no configuration holds an adapter version (decision A); T134 validates with the active version instead
- [X] T042 Add `RegistryDeclarationSource` in `infrahub_sync/product_store/adapter_versions.py`: for a source
      name it returns the declaration of the adapter version that the configuration uses or, for a new
      configuration, of the newest supported version; for `infrahub` and for a name with no registered
      version it falls back to `PackagedDeclarationSource`. Use it in
      `infrahub_sync/product_store/configs.py` (`register`, `create_version`, `validate`, the package check)
      and in the stored-credential check of the store transaction (`store.py:3885`, `:3915-3929`). Add one
      function `validate_for_adapter(package, declaration)` in `infrahub_sync/configuration/validation.py`
      that returns `collect_findings` plus the stored-credential check, without the destination schema;
      registration, the move, the schedule check and the run call it (R12). The credential release
      (`infrahub_sync/service/credential_actions.py:605`) and the worker
      (`infrahub_sync/configuration/runtime.py:51`) read the declaration of the adapter version of the run.
      No registered version and no packaged declaration gives `missing-adapter`.
- [X] T042a Validate in `ScheduleService.create` and `ScheduleService.change`
      (`infrahub_sync/service/schedules.py:544`, `:568`) the named configuration version with the adapter
      version in use, insert the validation row, and answer `422 schedule-version-not-valid-for-adapter`
      with the findings (FR-026b). Tests in `tests/service/test_schedules_adapter_validation.py`.
- [X] T043 Add the finding `adapter-override-not-supported` (error) to
      `infrahub_sync/configuration/validation.py` for a package that sets `source.adapter` or
      `destination.adapter`. Keep the field readable in `infrahub_sync/configuration/models.py`, so that a
      stored version parses. Carry the findings of a refused registration in `details.findings`
      (`infrahub_sync/service/config_routes.py`) (FR-024, FR-025).
- [X] T044 Implement `infrahub_sync/adapter_files/loading.py`: `load_registered_adapter(projection, store,
      config_version, scratch) -> LoadedAdapter | None`, with the nine steps of R10 in their order (step 4
      validates a configuration version that has no validation row, FR-026a), each refusal raising one
      error class with its cause code of `contracts/http-api.md`. The cache is bounded by
      `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES`, and the archive used least recently is removed first. The archive cache is
      `/var/lib/infrahub-sync/adapters/<sha256>.zip`, written through a temporary name and hashed again on
      each use. A module-level record makes a second call in the same process return the first result.
- [X] T045 Call T044 from `_worker_execution_context` (`infrahub_sync/service/flow.py:1015`) after the
      package checksum check (`:1069`) and before the stored credentials are requested (`:1077`), only for
      the scope `both`, at the first call of a `sync` and before its write lock; pass the stage scratch root down from `_service_sync_run` (`:2255`). Give the loaded classes
      to `build_runtime_model_plan` (`infrahub_sync/runtime_schema/worker.py:162`). When T044 returns
      `None` because the source name has no registered version, keep today's resolution and refuse
      nothing for the missing adapter row (the fallback of plan.md step 5, removed by T073). Map each refusal to a failure record with its cause in
      `infrahub_sync/service/failure_cause.py`.
- [X] T046 Import the destination class directly for registered runs in
      `infrahub_sync/runtime_schema/worker.py`, without `PluginLoader`.
- [X] T047 Add `adapter` to `RunResource` and `PublicRunResource` (`infrahub_sync/service/service.py:2386`,
      `infrahub_sync/client/models.py:464`) from `run_adapter_uses`, `adapter` to the configuration resource
      and `validated_with` to the configuration version resource, and print them in `runs show`,
      `configs show`, `configs list` and `configs versions` (`infrahub_sync/cli.py`).
- [X] T048 Test T044 to T046 in `tests/adapter_files/test_loading.py` and
      `tests/service/test_flow_adapter_loading.py` with the test adapter: a plan loads the file and records
      the row; a `sync` records one row and loads before its write lock; `apply`, `resume` and `verify` load
      nothing; a configuration version with no validation row is validated by the run, recorded when it
      passes and refused when it does not, with the code and the location of each finding and no message;
      a refused run received no credential value;
      one test for each cause code, each asserting that the read counters of the run are empty; a changed byte in the cache
      and in the object; two processes with two versions at the same time (FR-028); the directory is
      appended, not prepended; nothing is read from Prefect (the admission tests of
      `tests/service/` stay unchanged).
- [X] T049 Replace the fake installed distribution of `tests/runtime_schema/installed_distribution.py` by
      the fixture of T025 in `tests/runtime_schema/test_worker_path.py:472-505`,
      `test_registered_execution.py:587` and `test_registered_source_declaration.py`, and rewrite the tests
      of the installed-source route (`test_dotted_provenance.py`, `test_entry_point_resolution.py`,
      `test_namespace_provenance.py`, `test_installed_resolution.py`,
      `tests/configuration/test_contracts.py:666`) as refusals of `source.adapter`.

**Checkpoint**: every adapter still works from the package. The test adapter can be built, registered and
used by a plan.

---

## Phase 3: User Story 1 - Use a fixed version of a maintained adapter without a Sync release (Priority: P1) 🎯 MVP

**Goal**: an administrator registers a newer adapter version and moves the configurations to it.

**Independent Test**: quickstart.md scenario 3, with the test adapter.

### Tests for User Story 1

- [X] T050 [P] [US1] `tests/product_store/test_adapter_move.py`: a configuration moves when its latest
      version and each version named by a schedule that is not deleted pass; it does not move when one
      fails; a deleted schedule is ignored; a move back to an earlier adapter version; a second move
      reports `already-moved`; a new configuration version that names an adapter version registers and
      moves in one transaction, also for a configuration with no row and for one whose stored version sets
      `source.adapter`; a move between the validation and the registration of a new version answers
      `409 config-adapter-changed`; the four steps are one transaction with one event `adapter.moved` for each
      configuration; a configuration with no row (registered before this release) moves; a stored
      version that sets `source.adapter` gives `adapter-override-not-supported` and does not move; two
      concurrent moves of one configuration.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes the test
- [X] T051 [P] [US1] `tests/service/test_adapter_move_route.py`: the response of `contracts/http-api.md`,
      `dry_run` writes nothing, a missing `reason` is refused, each `404`, `409` and `422` of the contract,
      the `403` for another account, and a repeat with the same `Idempotency-Key` returns the stored
      answer.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes the test

### Implementation for User Story 1

- [X] T052 [US1] Implement `move_configuration` in `infrahub_sync/product_store/adapter_versions.py` as one new
      store method with the four steps of R12 in one transaction for each configuration. It does not call
      `add_configuration_version` or `update_schedule`, which commit on their own.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes `move_configuration`
- [X] T053 [US1] Implement `infrahub_sync/service/adapter_move.py` and the route
      `POST /api/adapters/{name}/versions/{version}/move` in `adapter_routes.py`: select the configurations,
      refuse a target that is removed or that fails the `sync_versions` or the stored library check, call
      T052 for each, and build the response.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes the route
- [X] T054 [P] [US1] Add `move_adapter` to `infrahub_sync/client/client.py` and its models, with a test in
      `tests/client/test_adapters.py`.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes `move_adapter`
- [X] T055 [US1] Add `adapters move` (with `--config`, `--check`, `--yes`) to `infrahub_sync/cli_adapters.py`
      and `configs move-adapter` to `infrahub_sync/cli.py`, with tests in
      `tests/cli/test_adapters_command.py` for the printed lines and the exit codes of `contracts/cli.md`.
  Obsolete since 2026-11-30 (Phase 11): the move is removed (decision A); T138 removes `adapters move` and `configs move-adapter`
- [X] T056 [US1] Run quickstart.md scenario 3 in the development stack and record the result in
      `dev/specs/031-registered-adapters/quickstart-results.md` (SC-001).

**Checkpoint**: US1 works with the test adapter.

---

## Phase 4: User Story 2 - First plan in a new deployment with no adapter action (Priority: P1)

**Goal**: the maintained adapters leave the package one at a time, the image carries their files, and
bootstrap registers them.

**Independent Test**: quickstart.md scenarios 1 and 2.

### The image and bootstrap

- [X] T057 [US2] Add `adapters/release-lock.json` (empty list for now) and an invoke task
      `adapters.build-all` in `tasks/adapters.py` that builds each project under `adapters/` for a platform
      into a directory, gives each file a development version that includes the first eight characters of
      its SHA-256, and writes `infrahub_sync/image_adapters.json` with name, version and SHA-256.
  Obsolete since 2026-11-30 (Phase 11): `adapters/release-lock.json` is removed (decision F); T145 removes it and its task
- [X] T058 [US2] Change the `Dockerfile` and `.dockerignore`: a build stage runs T057 for the platform of
      the image and the runtime stage copies the files to `/opt/infrahub-sync/adapters/`, root-owned and
      read-only. Update `tests/image/test_build_context.py`.
- [X] T059 [US2] Add the bootstrap step in `infrahub_sync/service/bootstrap.py` (`_converge`, after the
      schema step `:394` and before the record `:409`): for each file under `/opt/infrahub-sync/adapters/`
      whose SHA-256 is in `image_adapters.json` and whose name and version has no row in any state, store the
      object and insert the row with origin `image` and the signature state `image`, or `opsmill` when a `.sig` file
      verifies. A file that is not listed is skipped with one log line (FR-031, FR-032, FR-032a).
- [X] T060 [P] [US2] Test T059 in `tests/service/test_bootstrap_adapters.py`: an empty database, a second
      start, a removed version that is not registered again, a file that is not listed, a file whose row
      exists with another checksum (skipped, logged), and no change to any configuration.
- [X] T061 [US2] Add the health check `adapters` to `infrahub_sync/service/health.py` and one log line for
      each case at start (FR-034): adapter versions in use that do not support this Sync version or fail
      `check_stored_libraries`, and the count of configurations with no adapter version. Tests in
      `tests/service/test_health_adapters.py`.

### One change for each adapter (plan.md step 7)

A configuration registered for an adapter before that adapter's change has no adapter row. After the
change it is refused with `adapter-version-not-recorded` until it is moved once. Each pull request says so
in its news fragment.

Each of T063 to T072 is one pull request with the same content:

1. create `adapters/<name>/` with `pyproject.toml` (the vendor client as a dependency, `infrahub-sync` as a
   path source for tests), its own `uv.lock`, the package `infrahub_sync_<name>` moved from
   `infrahub_sync/adapters/<name>.py`, and `infrahub-sync-adapter.json` moved from T013
2. move its unit tests from `tests/adapters/` and `tests/` to `adapters/<name>/tests/`
3. add its plan fingerprint case to `tests/adapters_parity/` (T062), recorded before the move and compared
   after (SC-002)
4. remove its vendor client from `pyproject.toml` and refresh `uv.lock` and `provided_libraries.json`
5. update its page under `docs/docs/adapters/` and its example under `examples/`
6. add a news fragment under `adapters/<name>/changelog/` and one under `changelog/`

- [x] T062 [US2] Create `tests/adapters_parity/`: a harness that builds a plan from recorded source and
      destination data with an adapter loaded from the package or from its file, and compares the plan
      fingerprint of ADR 0007 (`tests/test_plan_fingerprint.py`). Add a CI job "adapters" to
      `.github/workflows/workflow-tests.yml` that, for each project under `adapters/`, runs `uv sync` in the
      project, its unit tests, and `adapters build`.
- [x] T063 [US2] Move `netbox` (`pynetbox`). Also move `infrahub_sync/demo/` and the tests that use the
      NetBox adapter as an example (`tests/plan/`, `tests/runtime_schema/`, `tests/compose/`,
      `tests/image/conftest.py`) to the file of the adapter or to the test adapter of T007.
      Done on 2026-11-26: with no `pynetbox` in the image, the NetBox plan gave 1,688 operations, as
      before (`quickstart-results.md`, section K).
- [x] T064 [P] [US2] Move `nautobot` (`pynautobot`).
      State on 2026-11-26: the module, its packaged declaration and `pynautobot` are removed from the
      Sync package, and the Nautobot file carries `pynautobot`. `nautobot` is in `MOVED_ADAPTER_NAMES`.
      The test mechanism of T063 covers every moved adapter: `tests/conftest.py` adds the declaration
      of each moved project (marker `without_moved_declarations`). The fallback examples of the core
      tests name `ipfabricsync` (`FALLBACK_SOURCE_ADAPTER` in `tests/configuration/validation_packages.py`),
      which moves last. Remains: the Nautobot plan in a real stack after `pynautobot` left the image.
      Done on 2026-11-29: with no `pynautobot` in the image, a Nautobot plan was built through the
      registered file `nautobot 1.0.0.dev0+g36706d98`: outcome `planned`, 1,430 operations
      (`quickstart-results.md`, section S). The plan is the plan of the package of the Nautobot tutorial,
      against `https://demo.nautobot.com`. The plan of `examples/nautobot-v2_to_infrahub/config.yml` loads
      the same file and is then refused before the source read: its mapping and the schema of the example
      do not fit together (same section).
- [x] T065 [US2] Move `genericrestapi`. `infrahub_sync/adapters/rest_api_client.py`, `utils.py`,
      `endpoint_records.py` and `references.py` stay in the Sync package.
      State on 2026-11-26: the module and its packaged declaration are removed from the Sync package,
      after `peeringmanager` and `webex`, whose modules imported it. `genericrestapi` is in
      `MOVED_ADAPTER_NAMES`. The adapter has no vendor client, so `pyproject.toml`, `uv.lock`,
      `provided_libraries.json` and the locks of the adapter projects do not change. The four shared
      helpers stay: `rest_api_client` (the generic REST and Webex projects), `utils` (every project
      but Prometheus and Peering Manager; `derive_identifier_key` only for generic REST), `references` (ACI, generic REST,
      NetBox, Nautobot and the custom adapter example) and `endpoint_records` (NetBox and Nautobot).
      The parity test asserts the plan rows, the fingerprint, the requests, the plan problems of a
      peer that the source does not return, and the declaration facts that the module gave; the
      harness now returns the problems, the records left out and the records kept of each plan. The
      reference-conversion, filter-role and registered-credential cases are in
      `adapters/genericrestapi/tests/`; `tests/adapters/test_peer_not_found_in_source.py` is removed
      because the parity test holds its outcomes. The root tests that used generic REST as an adapter
      still in the Sync package use `ipfabricsync` (the `configs convert` fallback test and the
      assertion on `supported_destination_write_operations`). The hash-seed test of `tests/configuration/test_contracts.py` needs two address
      settings, which `ipfabricsync` does not have, so it reads the declaration of
      `adapters/genericrestapi/`. The Compose CA probe builds the shared `RestApiClient` instead of the
      adapter. No real-stack check: the generic REST examples need external services.
  Obsolete since 2026-11-30 (Phase 11): `genericrestapi` returns to the Sync package (FR-076); T147 moves it back
- [x] T066 [US2] Move `peeringmanager`; its project depends on the `genericrestapi` project and its file
      carries it (FR-005). Depends on T065.
      State on 2026-11-26: done before T065, because the module of the Sync package imported the
      generic REST module, so it had to leave first. The module and its packaged declaration are
      removed from the Sync package. `peeringmanager` is in `MOVED_ADAPTER_NAMES`. No requirement
      changes. The parity test asserts the plan rows, the fingerprint, the requests and the declaration
      facts that the module gave. `adapters/peeringmanager/` has its first `tests/` directory, with the
      registered-credential and environment cases of `tests/configuration/test_registered_adapter_authority.py`.
      `configs convert` reads the declaration of the source adapter only, so a v2 destination that
      named `peeringmanager` was refused as not registered; the conversion now refuses a maintained
      adapter as a destination for its role (`fix(cli)` commit). No real-stack check: the development
      stack has no Peering Manager service.
- [x] T067 [P] [US2] Move `prometheus` (`prometheus-client`).
      State on 2026-11-26: the module, its packaged declaration and the direct requirement of
      `prometheus-client` in the `service` extra are removed from the Sync package. `prometheus` is in
      `MOVED_ADAPTER_NAMES`. Prefect still requires `prometheus-client`, so it stays in `uv.lock` and in
      `provided_libraries.json`: Sync still provides it, and the Prometheus file does not carry it. The
      parity test builds both files, the one for this Sync release and one for a Sync release without
      the client. This conflicts with T075 and with `quickstart.md` scenario 1, which expect the image
      to hold no `prometheus-client`: as long as Prefect requires it, the image holds it. The project
      `adapters/prometheus/` has its first `tests/` directory. No real-stack check remains: the
      development stack has no Prometheus service.
- [x] T068 [P] [US2] Move `aci`.
      State on 2026-11-26: the module and its packaged declaration are removed from the Sync package.
      `aci` is in `MOVED_ADAPTER_NAMES`. The adapter has no vendor client, so `pyproject.toml`,
      `uv.lock`, `provided_libraries.json` and the locks of the adapter projects do not change. The
      shared helpers `references.py` and `utils.py` stay: the ACI file imports them, and so do
      other modules. The parity test asserts the plan rows, the fingerprint, the requests, the
      mapping of the devices and the declaration facts that the module gave. The ACI cases of the
      filter-role and registered-credential tests are in `adapters/aci/tests/`. The ACI probe of
      `tests/compose/test_source_credentials.py` reads the declaration of `adapters/aci/`, as the
      worker reads the declaration of a registered file, so the image still shows a released user
      name and password reaching the source settings. No real-stack check remains: the development
      stack has no ACI service.
- [x] T069 [US2] Move `webex` with `webex_client.py`; its project depends on the `genericrestapi` project.
      Write its first declaration, its page `docs/docs/adapters/webex.mdx` and its example under
      `examples/` (FR-010). Its parity case uses `tests/fixtures/webex/`. Depends on T065.
      State on 2026-11-26: done before T065, for the same reason as T066. The modules
      `infrahub_sync/adapters/webex.py` and `webex_client.py` are removed from the Sync package, with
      their root tests, which were copies of the tests of `adapters/webex/`. `webex` is in
      `MOVED_ADAPTER_NAMES`, although it never had a packaged declaration, as `msgraphsync`. No
      requirement changes. The parity test asserts the plan fingerprint, the plan rows and the requests
      from `tests/fixtures/webex/`, for the token of the environment and for the token of a registered
      run, and the fields of `WebexSettings` that the client of the Sync package read.
      `V2_ENVIRONMENT_FIRST` has no row for `webex`. The limit of "Decisions that wait" in `handoff.md`
      stays: a registered run accepts an access token only, not the service app. No real-stack check:
      there is no Webex organization.
- [x] T070 [P] [US2] Move `slurpitsync` (`slurpit-sdk`). Its parity case is "loads from its file and builds
      a plan from recorded data" (SC-002). Remove the `slurpit` extra and the conflict entry of
      `[tool.uv]` in `pyproject.toml`.
      State on 2026-11-26: the module, its packaged declaration, the `slurpit` extra and the conflict
      entry of `[tool.uv]` are removed from the Sync package. `slurpitsync` is in
      `MOVED_ADAPTER_NAMES`. Sync never provided `slurpit-sdk`, so `provided_libraries.json` does not
      change; `uv.lock` loses `slurpit-sdk` and `python-toon`, and the lock of each adapter project
      loses the extra. The shared helper `utils.py` stays: the Slurp'it file imports it, and so do
      other modules. The parity test builds the plan from fake Slurp'it data in a new process with
      the client of the file, and asserts the plan rows, the fingerprint, the requests and the
      declaration facts that the module gave. The Slurp'it cases of the reference-conversion,
      filter-role and registered-credential tests are in `adapters/slurpitsync/tests/`, against the
      installed client. `api_key` is a credential setting of the Slurp'it file only, so
      `tests/configuration/test_block_credential.py` reads the declarations of the moved projects
      too. No real-stack check remains: the development stack has no Slurp'it service.
- [x] T071 [P] [US2] Move `msgraphsync` with the Azure and Microsoft Graph clients. Make it take its
      credentials from the settings that Sync releases, not from the environment (R2). Write its first
      declaration, its page `docs/docs/adapters/msgraphsync.mdx` and its example (FR-010).
      State on 2026-11-26: the module `infrahub_sync/adapters/msgraphsync.py` and its tests under
      `tests/adapters/`, which were copies of the tests of the project, are removed from the Sync
      package. `msgraphsync` is in `MOVED_ADAPTER_NAMES`, although it never had a packaged declaration:
      without it, a configuration with no adapter version would fall back to a module that no longer
      exists. The root `pyproject.toml` and `uv.lock` never named the Azure or Microsoft Graph clients,
      so neither changes, nor do `provided_libraries.json` and the locks of the ten projects. The
      parity test asserts the plan fingerprint, the plan rows, the requests and the settings that the
      module gave, recorded before it was removed. Parsing does not refuse `client_secret` beside a
      named credential, because `CREDENTIAL_SETTING_NAMES` does not hold it; validation with the
      declaration of the project refuses it (`inline-credential-value`), and
      `tests/configuration/test_block_credential.py` states this. `V2_ENVIRONMENT_FIRST` has no row for
      `msgraphsync` (research R2 has none). No real-stack check: there is no Microsoft Graph tenant.
- [x] T072 [US2] Move `ipfabricsync` (`ipfabric`), as R23 decided: its build installs `urllib3-future` without
      the module `urllib3` (the `+isolation` wheel, R23). Its file carries compiled code, so it loads only
      where `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is on a mount that allows it; this task waits for the
      decision of the product owner on that mount (R10). Remove the `ipfabric` extra. Its parity
      case is "loads from its file and builds a plan from recorded data".
      State on 2026-11-26: the mount decision is implemented (T104, T105, T109). The module, its
      packaged declaration and the `ipfabric` extra are removed from the Sync package; `[tool.uv]` had no
      conflict entry for it. `ipfabricsync` is in `MOVED_ADAPTER_NAMES`, so every maintained source
      adapter is in it, and `infrahub_sync/adapters/declarations/` holds no document: the packaged
      source reads `infrahub.adapter.json` only, and accepts the absent directory until T073 removes the
      reading. `uv.lock` loses `ipfabric` and its libraries; `provided_libraries.json` does not change,
      because Sync never provided them; the lock of each adapter project loses the extra. The parity
      test asserts the plan fingerprint, the rows, the problem and the record left out, the tables read
      with their filters, and the declaration facts, recorded from the module and from the project
      module with `plan_of_classes` in the environment of `adapters/ipfabricsync/`, which has
      `ipfabric`; both gave the same values. The test that loads the file skips on macOS, so the
      literals were not checked against a built Linux file here. The filter-role and
      registered-credential cases are in `adapters/ipfabricsync/tests/`; the call that builds
      `IPFClient` is typed, and the `ty` override of the project is removed. The fallback tests (two
      in `tests/adapter_files/test_loading.py`, two in `tests/service/test_health_adapters.py`, one in
      `tests/service/test_flow_adapter_loading.py`, the `configs convert` fallback test) use a test-only
      source adapter, `packagedsample`, that `declare_fallback_adapter` in
      `tests/configuration/validation_packages.py` adds to `PACKAGED_DECLARATIONS`; each carries a
      TODO naming T073. The write-back case of `tests/configuration/test_registered_adapter_authority.py`
      runs with the Infrahub row. No real-stack check: there is no IP Fabric service.

### Remove the fallback (plan.md step 8)

- [x] T073 [US2] Remove the fallback of T045 and of T042 for source adapters: a source name with no
      registered version gives `missing-adapter`. Remove the use of `PluginLoader` from registered runs
      (`infrahub_sync/plugin_loader.py:713,728`) and `infrahub_sync/adapters/declarations/`. Update
      `infrahub_sync/utils.py` (`import_adapter`) and `tests/test_generated_examples.py` for the moved
      modules.
      State on 2026-11-26: `RegistryDeclarationSource` gives a source other than `infrahub` the
      declaration of a registered version only, so registration and validation refuse a source with no
      registered version with `missing-adapter`; the loading step refuses every source other than
      `infrahub` with no adapter row with `adapter-version-not-recorded`; the health check counts every
      such configuration. `MOVED_ADAPTER_NAMES` and the reading of `declarations/` are removed. The worker
      takes the source classes from the loaded file, or the Infrahub classes by name
      (`_source_classes_of_sync`), and the destination classes by name; `resolve_installed_adapter_class`
      and `resolve_installed_model_base` have no production caller left, and stay with their tests
      (removing them and the installed-only mode of `PluginLoader` is not done). `import_adapter` stays:
      the direct Prefect flow (`run_remote_request`) and the development path use it for a run with no
      runtime model plan. `tests/test_generated_examples.py` and the generated examples need no change:
      they resolve their base classes through the plugin loader, which registered runs do not read. The
      test fixtures keep the project declarations (`project_declarations_for_examples`,
      `netbox_runs_without_adapter_row`, marker `registered_declarations_only`); the fallback tests became
      refusal tests.
- [x] T074 [US2] Rewrite `tests/configuration/test_adapter_setting_conformance.py` to read the adapter
      sources under `adapters/` and the declarations.
      State on 2026-11-26: the guard reads `adapters/<name>/infrahub_sync_<name>/adapter.py` and the
      Infrahub adapter of the Sync package, with the declarations of the projects. `msgraphsync` and
      `webex` validate their settings with a settings model, so the static guard leaves them out.
- [x] T075 [P] [US2] Add `tests/image/test_no_vendor_client.py`: the image has none of `pynetbox`,
      `pynautobot`, `prometheus-client`, `ipfabric`, `slurpit-sdk`, and the Sync package imports no module
      of a maintained source adapter (SC-007). Add the same check to the base-install job of
      `.github/workflows/workflow-tests.yml`.
      Decided on 2026-11-26 by the product owner: the test allows `prometheus-client`, because Prefect, a
      dependency of Sync, requires it; the Prometheus adapter file uses the copy that Sync provides. Every
      other vendor client is checked.
      State on 2026-11-26: `tests/image/test_no_vendor_client.py` checks, without Docker, that the current
      environment has no vendor client of a moved source adapter, that the Sync package has no module of one
      and that no module of the Sync package imports one or a vendor client; with Docker, that the Python
      environment of the image has none of these (adapter files hold them), and that Prefect still requires `prometheus-client`. The lists are in
      `tests/image/conftest.py` (`MOVED_ADAPTER_PACKAGE_MODULES`, `VENDOR_CLIENTS`,
      `ALLOWED_VENDOR_CLIENTS`). The Docker import test moved here from `test_image_artifact.py`, and the
      image smoke step of `ci-docker-image.yml` runs both files. The base-install job runs the file with
      `-m "not docker"`; `tests/test_workflow_contracts.py` checks both steps. `quickstart.md` scenario 1
      step 4 expects `prometheus-client`. The Docker cases are not run yet: no image built after the
      removals was available.
- [x] T076 [US2] Make `configs convert` read the declaration from the Sync API, or from `--adapter-file`
      (`infrahub_sync/configuration/conversion.py`, `infrahub_sync/cli.py:1105`), and keep the INFP-654 text
      only for a name that is not a registered adapter (R18). Update `tests/cli/test_convert_command.py`
      and `tests/configuration/test_conversion*.py`.
- [x] T077 [US2] Run quickstart.md scenarios 1, 2 and 6 and record the results in `quickstart-results.md`
      (SC-002, SC-003, SC-007, SC-008).
      Done on 2026-11-26 with an image built from `80ccc151` ("Fourth run", sections M to P): ten adapters
      with origin `image`, no vendor client in the image except `prometheus_client`, the NetBox plan of
      1,688 operations with the same operations of each kind before and after, `adapter-version-not-recorded`
      on a 3.0.0a6 database and a plan after one move, and a later `msgraphsync` load of 0.535 s. The
      NetBox plan ran on a release project, not on the rebuilt development stack, which another session was
      using. Scenarios 1 and 6 also pass on a project with no outbound network (section Q, SC-003).

**Checkpoint**: the Sync package names no maintained source adapter, and a new deployment plans with NetBox
after no adapter action.

---

## Phase 5: User Story 3 - Remove an adapter version that is no longer needed (Priority: P2)

**Goal**: an administrator removes a version that no configuration uses.

**Independent Test**: quickstart.md scenario 4.

- [X] T078 [P] [US3] `tests/product_store/test_adapter_removal.py`: refused while a configuration uses the
      version, with the configurations and their schedules that are not deleted; allowed after each such
      configuration moved; the row stays with the state `removed`; the object
      is deleted after the row changes; a second removal changes nothing; registering the same file again
      returns it to `registered`, and another checksum is refused.
  Obsolete since 2026-11-30 (Phase 11): the removal is refused for the active version only (FR-043); T133 rewrites the test
- [X] T079 [US3] Implement `remove_adapter_version` in `infrahub_sync/product_store/adapter_versions.py`
      with the in-use query of data-model.md, on the pattern of `delete_credential`
      (`infrahub_sync/product_store/stored_credentials.py:455`), and the action and the route
      `DELETE /api/adapters/{name}/versions/{version}` with a required `reason` (`409 adapter-version-in-use`
      with both lists; the events `adapter.removed` and `adapter.removal-refused`). The row changes first,
      then the object is deleted.
  Obsolete since 2026-11-30 (Phase 11): the in-use rule of the removal is replaced by the active-version rule (FR-043); T133 changes it
- [X] T080 [P] [US3] Add `remove_adapter_version` to the client and `adapters remove` to
      `infrahub_sync/cli_adapters.py` (confirmation unless `--yes`), with tests.
- [X] T081 [US3] Test in `tests/service/test_adapter_removal_route.py` that an earlier run still shows its
      adapter name, version and checksum after the removal (FR-044), and that a run in progress ends as it
      would have.
- [X] T082 [US3] Run quickstart.md scenario 4 and record the result in `quickstart-results.md`.

---

## Phase 6: User Story 4 - A file that Sync must not run is refused at registration (Priority: P2)

**Goal**: every refusal of the story is proven end to end. Most of the code is in Phase 2.

**Independent Test**: quickstart.md scenario 5.

- [X] T083 [P] [US4] `tests/service/test_adapter_upgrade_checks.py`: an adapter version registered under one
      list of provided libraries is reported at start and refused at run start, before any read, when the
      list changes a library it requires (acceptance scenario 10; FR-027, FR-034).
- [X] T084 [P] [US4] `tests/service/test_stored_adapter_override.py`: a configuration version stored with
      `source.adapter` stays readable, its run is refused with `adapter-override-not-supported`, and the
      message says that a new configuration version without the setting is needed (FR-024a).
- [X] T085 [P] [US4] `tests/service/test_earlier_configurations.py`: a configuration with no adapter version
      is refused at run start with `adapter-version-not-recorded` naming the move, is counted by the health
      check, and plans after the move. Check here whether this refusal counts as a failed run of a schedule
      (spec 021, FR-032), and record the answer in R14.
  Obsolete since 2026-11-30 (Phase 11): no configuration has "no adapter version" (FR-033 removed); T135 rewrites the test for `adapter-not-installed` and `adapter-version-not-validated`
- [x] T086 [US4] Run quickstart.md scenario 5 and record the result in `quickstart-results.md` (SC-005,
      SC-006).
      Fixed after the run of section J: `configs register`, `version` and `check` print the findings of a
      refused package, and `runs list` prints `reason: CODE` for a run refused for its adapter.

---

## Phase 7: User Story 5 - OpsMill releases one adapter on its own (Priority: P3)

**Goal**: one adapter is released as a signed file with its own version.

**Independent Test**: quickstart.md scenario 7.

- [ ] T087 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [US5] Record the owner of the signing key and where it is kept in
      `dev/adr/0062-an-adapter-file-is-signed-with-an-offline-key.md` (the number 0059 that this task first
      named is taken on `feature/v3-develop`; use 0062 or the next free number). This needs the product owner; the
      following tasks of this phase wait for it.
- [ ] T088 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [US5] Add `.github/workflows/release-adapter.yml`: started by hand with an adapter name, it reads
      the version of `adapters/<name>/pyproject.toml`, builds the file for `linux/amd64` and `linux/arm64`
      (one file when the content is pure Python), signs each with the key of a protected environment,
      creates the tag `adapter-<name>/<version>` and a GitHub Release with the files and their `.sig`
      files. Add its contract to `tests/test_workflow_contracts.py`.
- [ ] T089 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [P] [US5] Add a towncrier configuration and a `changelog/` directory to each adapter project, and
      an invoke task `adapters.release-notes` in `tasks/adapters.py`. Describe the fragment rule for an
      adapter change in `AGENTS.md` and `RELEASING.md`.
- [ ] T090 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [US5] Make the release image take the files named in `adapters/release-lock.json` (name, version,
      platform, SHA-256), verify each checksum, and write `image_adapters.json` from them; a development
      build keeps T057. Add a test in `tests/image/`.
- [ ] T091 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [P] [US5] Attach `provided_libraries.json` to each Sync release in
      `.github/workflows/release-publish.yml`, and render it in `docs/docs/reference/` (FR-006).
- [ ] T092 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [US5] Replace the test key of T022 by the public key of T087 in
      `infrahub_sync/adapter_signing_keys.json`, and keep the test key in the tests only.
- [ ] T093 CANCELLED on 2026-11-30: file signatures are dropped from 3.0 (`handoff.md`, "Decisions taken", decision F). [US5] Run quickstart.md scenario 7 on a test tag and record the result in
      `quickstart-results.md` (SC-009).

---

## Phase 8: Polish and governance

- [x] T094 [P] Rewrite `docs/docs/development/guides/adding-an-adapter.md`,
      `guides/testing-an-adapter.md`, `guidelines/writing-an-adapter.md`, `guidelines/testing-adapters.md`,
      `knowledge/adapter-anatomy.md`, `knowledge/repository-tour.md`, `knowledge/configuration-foundation.md`
      and `knowledge/v2-configuration-conversion.md` (the last two still name the removed tables) for the route of this
      specification, and remove the section "The current boundary for adapters outside the distribution".
      Done: the pages describe the route after T073 (a source with no registered version gives
      `missing-adapter`). `adapters/README.md` is now the recipe for a new project, with the corrections of
      known defect 10 of `handoff.md`; `contributing.mdx`, `guidelines/testing.md` and
      `knowledge/incremental-and-cache.md` were corrected for the removed section and the word "bundled". The
      flow from build to plan in a development deployment was not run for the guide.
- [x] T095 [P] Rewrite `docs/docs/adapters/local-adapters.mdx`: what the development-only loading from a
      file path still does, and that the service runs registered adapters only. Keep the INFP-654 text for
      custom adapters in `docs/docs/v2-to-v3.mdx:320`, `docs/docs/reference/cli.mdx` and
      `infrahub_sync/cli.py:1151` (FR-050).
- [x] T096 [P] Add a user page `docs/docs/adapters/managing-adapters.mdx` (list, register, move, remove, the
      setting for unsigned files, the limits), and the upgrade notes: move the configurations of an alpha
      deployment before its schedules run.
- [x] T097 [P] Update `AGENTS.md` ("Available adapters", "Adding a New Adapter", the CLI command list, the
      repository structure) and the platform files that copy from it.
      Done: the CLI list has the six `adapters` commands, the Invoke list has the `adapters` namespace, and
      the Testing section names the tests of a project. No platform file copies from `AGENTS.md`: `CLAUDE.md`
      imports it with `@AGENTS.md`, and `.github/copilot-instructions.md` is a symbolic link to it.
- [x] T098 [P] Write `dev/adr/0061-only-registered-code-runs-in-a-run.md` and
      `dev/adr/0060-a-configuration-uses-one-adapter-version.md`, and add the four records to
      `dev/adr/README.md` and `docs/docs/development/adr-index.mdx`.
      The number 0058 was taken by `0058-a-maintained-adapter-is-a-registered-file.md`, and 0059 is taken on
      `feature/v3-develop` by `0059-the-compose-file-defaults-its-internal-credentials.md`, so the record of
      T087 needs another number. Two records were added to the indexes: 0060 and 0061. 0058 was listed
      already. The records on the signature (T087) and on the adapter file and its declaration (R21) are not
      written; 0061 states the signature rules that the code applies.
- [ ] T099 [P] Update the Compose and Kubernetes deployment pages for the four settings, and ask the owners
      of the Helm chart in `opsmill/infrahub-helm` whether the memory-backed volumes set a size and allow
      compiled code (plan.md Risks); record the answer in R22.
      The pages are updated: `docs/docs/compose-deployment.mdx` (section "Settings for adapter files", and
      "Configurations registered with an earlier alpha") and `docs/docs/kubernetes-deployment.mdx` (section
      "Settings for adapter files"). They cover six settings, not four: the table of `contracts/cli.md` and
      `infrahub_sync/service/settings.py` also hold `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` and
      `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`. The root `docker-compose.yml` passes only
      `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, so the page names an override file for the others. The question to
      the owners of the Helm chart remains open. R22 records the proposed chart settings checked on 2026-12-02.
- [x] T100 Run `uv run invoke docs.generate`, `uv run invoke docs.docusaurus`, `uv run rumdl check .`, the
      Vale check of CI, and every command of "Checks before a pull request" in quickstart.md.
      Run on 2026-11-26 at `cd7963cc5`: `docs.generate` changed nothing; `docs.docusaurus` built with no
      broken link; `rumdl check .`, `invoke format`, `invoke lint` and `ruff check .` are clean; the four
      `--help` commands run. Vale (local 3.20.0, CI pins 3.13.0) over `docs/` reports one error, in
      `docs/docs/development/knowledge/orchestration-prefect.md` (`toc_max_heading_level`), a file this
      branch does not change. The unit tier at `80ccc1515` on Python 3.13.5: 13,886 passed, 3 failed: the
      two redaction tests that fail the same way at `d222c4d3`, and `tests/test_benchmark_runner.py`, which
      passed alone.
- [ ] T101 Close the loop on the tickets in the pull request descriptions, not in Jira: SYNC-193 (FR-024),
      SYNC-108 (T070, T072), and the answer to issue #444 and pull request #445, which the product owner
      posts.

---

## Phase 9: Decisions of the product owner on 2026-11-26

These tasks come from the decisions recorded in the section "Decisions that wait for the product owner"
of [handoff.md](./handoff.md). Change `spec.md` first (T103), then the code.

- [x] T103 State the three decisions in `dev/specs/031-registered-adapters/spec.md`, and in
  `contracts/` and `quickstart.md` where they describe the same behavior: the worker needs one directory
  that allows execution, of a stated size, for adapter files with compiled code; a run refused for its
  adapter does not count toward the failed runs that stop a schedule; the schedule shows that it waits for
  an adapter move
- [x] T104 Add one `tmpfs` with the option `exec` and a size limit to the worker service only in
  `docker-compose.yml`, set `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` to it, and keep the three existing mounts as
  they are; extend the Compose tests under `tests/` that pin the mounts; document the requirement in the
  deployment documentation under `docs/docs/`
- [x] T105 Run the check for a mount that refuses compiled code before the unpack in
  `infrahub_sync/adapter_files/loading.py`, and name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` in the message of
  `adapter-unpack-dir-noexec`
- [x] T106 Log the durations of read, hash, unpack and import for each run in
  `infrahub_sync/adapter_files/loading.py`, also for a refused run; then measure `msgraphsync` on the
  release Compose file and record the four numbers in `quickstart-results.md`. The verified unpacked copy
  is a later task: write it only after these numbers, as `handoff.md` describes. The log line is written
  (`adapter loaded for the run` and `adapter not loaded for the run`); the measurement remains. A file read
  from the object store has no `hash_seconds`: the product store hashes it as part of the read, so measure
  the second plan, which reads the cache of the worker
  Measured on 2026-11-26 (`quickstart-results.md`, section L), second plan, from the cache: read 0.004 s,
  hash 0.010 s, unpack 0.974 s, import 0.143 s; the unpack is the largest step.
- [x] T107 Exclude a run refused for its adapter (`adapter_unavailable`) from the count that stops a
  schedule (`MAX_CONSECUTIVE_FAILURES`, `infrahub_sync/product_store/store.py`), with tests on SQLite and
  PostgreSQL
- [x] T108 Show on a schedule that its runs wait for an adapter move, with the name of the configuration,
  in the schedule resource (`infrahub_sync/service/schedules.py`, `infrahub_sync/client/models.py`) and in
  the output of the schedule commands of the CLI
  Obsolete since 2026-11-30 (Phase 11): "waits for an adapter move" becomes `waiting_for_adapter_action` (decision 2); T139 renames it
- [x] T109 Keep a verified unpacked copy of each adapter file on the worker, in the unpack directory, named
  by the checksum of the file, so that a later run skips the unpack. T106 measured the unpack at about 85% of
  the load time of `msgraphsync` (0.97 s of 1.15 s). The run process, which executes adapter code, must not be
  able to write the copy; the mechanism is not chosen. If none holds, hash the unpacked copy before each run.
  Measure again and record the numbers in `quickstart-results.md` (SC-008: under 1 second)
  Implemented with the fallback: no mechanism holds while the worker and the run process are uid 10001
  (research R24). Each run that finds a copy compares it with the archive that it has just verified
  (FR-030c). Measured locally on 2026-11-26 (R24): on Linux `tmpfs`, verify 0.356 s against an unpack of
  0.714 s. The measurement on the release Compose file, for `quickstart-results.md`, remains for a later
  stack run.
  Measured on the release Compose file on 2026-11-26 (`quickstart-results.md`, section P), `msgraphsync`
  of 33,240,078 bytes: first load 1.343 s (unpack 1.131 s); second and third loads 0.535 s and 0.518 s with
  `copy_reused=True` (verify 0.370 s and 0.357 s). SC-008 is met. The copy takes 184,448 KiB of the
  524,288 KiB unpack `tmpfs`.

Outside this branch: on pull request 129 of `opsmill/infrahub-helm`, one `emptyDir` with a size limit for
the unpack directory and one end-to-end test that loads an adapter file with compiled code.

---

## Phase 10: Decision of the product owner on 2026-11-29, the direct Prefect flow is retired

The decision is in `spec.md`, "Clarifications", session 2026-11-29. It has two steps. T110 to T112 are step 1
and belong to this branch. T113 is step 2 and belongs to a later pull request: do not start it on this
branch.

- [x] T110 Refuse every request to the direct Prefect flow before any adapter code is looked for
  (`infrahub_sync/orchestration/flow.py`), with an exception of its own and a message that says that the
  direct flow is retired and names the registered run through the Sync API (`infrahub-sync plan`). Keep the
  module, the four parameters of the flow and the rule that the base install imports no Prefect
  (`tests/test_no_prefect_import.py`). Remove each test of a behaviour that no longer exists, or turn it
  into a test of the refusal. Add a news fragment of the type `removed`
  State on 2026-11-30: the refusal is the first statement of `infrahub_sync_run`
  (`DirectFlowRetiredError`, a `RunValidationError`; message `DIRECT_FLOW_RETIRED`), and the process that
  serves the deployment logs a warning at start. `tests/orchestration/test_flow.py` keeps the tests of the
  parameters, of the log bridge and of the serve start, and tests the refusal with the Prefect test
  harness, on the state message of the flow run. `tests/integration/test_remote_run_live.py` is removed.
  `run_remote_request` (`infrahub_sync/execution.py`) keeps its code and its tests and has no caller in a
  deployment
- [x] T111 Say in the documentation that the direct flow is retired in 3.0, that it refuses a plan, and that
  a plan through Prefect is a registered run: `docs/docs/orchestration.mdx`,
  `docs/docs/reference/prefect-remote-run.mdx`, `examples/prefect_remote_run/README.md`,
  `docs/docs/development/knowledge/orchestration-prefect.md`,
  `docs/docs/development/knowledge/execution-surface.md`, the remote-run family of
  `docs/docs/development/guidelines/testing-tiers.md`, and `AGENTS.md`. Correct only the statements that the
  decision makes false; step 2 removes the pages
  State on 2026-11-30: the reference page, the example and its request list, and the "Direct integration"
  section of `orchestration-prefect.md` open with a note that the flow is retired, and keep their text as
  the description of the flow before. The remote-run family and `PREFECT_API_URL` left `testing-tiers.md`.
  Single statements are corrected in `README.md`, `docs/docs/readme.mdx`, `sync-http-api.mdx`,
  `configuration-package.mdx`, `config.mdx`, the NetBox, Infrahub and local adapter pages, and eight pages
  under `docs/docs/development/`. The site builds; `rumdl` reports nothing; Vale reports no new finding
- [x] T112 Change the saved-plan integration tests (`tests/integration/test_saved_plan_apply_integration.py`)
  so that the test process no longer finds the adapter `netbox` by its name. The design is not chosen
  (`handoff.md`, "Known defects and gaps", number 14)
  State on 2026-11-30: the fixture registers a bounded copy of the shipped package with the Sync API of
  the development stack; the worker plans and applies it with the registered NetBox adapter file; the test
  reads the plan through the Sync API and the destination with the Infrahub SDK. Three tests remain and
  pass on a real stack (`quickstart-results.md`, "Seventh run"): the apply commits every create and update
  and applies no delete; a new plan after the apply holds no create and no update; the peer sets match the
  plan. A design that kept the apply in the test process was tried first and cannot work: the Sync API
  returns no plan files, and an apply refuses a plan whose recorded destination address is not its own.
  Removed, each a gap in `handoff.md` (numbers 21 to 24): the check that an apply calls no extraction, the
  crash windows, the record of the resolver's query, and the ambiguous-peer check. Number 25: the same plan
  is no longer applied twice
- [ ] T113 Step 2, in a later pull request: remove `infrahub_sync/orchestration/`, the reference page
  `docs/docs/reference/prefect-remote-run.mdx`, the example `examples/prefect_remote_run/`, their tests, and
  the Python 3.10 profile with its checks and its CI legs. The Sync service imports `RunLogger` and
  `remote_log_bridge` from `infrahub_sync/orchestration/flow.py` (`infrahub_sync/service/flow.py`,
  `infrahub_sync/service/run_artifact.py`), so these two move before the package goes. Since T110,
  `run_remote_request` and `_bind_remote_secret_values` (`infrahub_sync/execution.py`) have no production
  caller: remove them with their tests (`tests/test_execution_surface.py`, `tests/test_sync_store_policy.py`),
  or state why they stay

---

## Phase 10b: decisions of 2026-11-29, replaced by phase 11

These tasks recorded decisions 3 to 7 and 9 of `handoff.md` before the revision of 031 for the new model.
Phase 11 carries each of them, as the revised `spec.md` states it. None was started.

- [ ] T114 Obsolete: replaced by T140 (cause codes of decision 3)
- [ ] T115 Obsolete: replaced by T142 (removal of `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST`)
- [ ] T116 Obsolete: replaced by T144 (the health check `adapters` with and without sign-in)
- [ ] T117 Obsolete: replaced by T167 (a bare `pytest` runs only offline tests)
- [ ] T118 Obsolete: replaced by T167 (the smoke tests skip on another Compose project)
- [ ] T119 Obsolete: replaced by T168 (labels of `AGENTS.md`, with `activate` in place of `rollback`)
- [ ] T120 Obsolete: replaced by T166 (Python 3.11 to 3.13 in the adapter projects and `adapters.lock`)

---

## Phase 11: one active version, builds in the worker

The decisions are in `spec.md`, "Clarifications", the two sessions of 2026-11-30, and the design in `plan.md`
(steps 11 to 21), research R25 and its last section, `data-model.md` and `contracts/`. The story labels of this
phase are those of the revised `spec.md` (US1 to US6). Each task names its files, its test and its requirements.
Each change that touches code ends with the checks of "Path Conventions" and carries a news fragment.

The third session of 2026-11-30 answered the open questions that blocked T143, T146, T147, T163 and T164. No task of
this phase waits for an answer of the product owner. The fourth session answered T148 and added T174 to T176; the
fifth session answered the package index of the image build and of CI for `ipfabricsync` (T175) and added the
additional indexes of the package index setting (T159, T153).

### One active version (plan step 11)

- [X] T130 Add the tables `adapter_active_versions`, `adapter_history` and `adapter_history_findings` to `_SCHEMA`
  of `infrahub_sync/product_store/store.py`, as `data-model.md` states, and the receipt resource kinds
  `adapter_install` and `adapter_activation`, with new names for the check constraint and the SQLite triggers. T138
  drops `configuration_adapters` and T145 drops the signature columns, each once no code uses them. Test: `tests/product_store/test_contract.py` and `tests/product_store/test_adapter_versions.py`
  on SQLite and on PostgreSQL. FR-013, FR-051, FR-057; data-model.md, "The rule on tables"
- [X] T131 [US1] Implement `infrahub_sync/product_store/adapter_installs.py`: `install_adapter_version` and
  `activate_adapter_version`, each one transaction that locks the row of `adapter_active_versions`, validates the
  latest configuration version of each configuration whose source names the adapter and each configuration version
  that a schedule that is not deleted names, records the validations that pass, writes the warning rows, the history
  entry, the active version and the event; a `check` form of each that returns the warning and writes nothing; and
  `read_history`. Test: `tests/product_store/test_adapter_installs.py` (which versions are validated, the warning,
  the rows of passing validations, `check` writes nothing, an install and an activation of the same adapter at the
  same moment). FR-051 to FR-057, FR-041a
- [X] T132 [US4] Add the automatic removal to T131: after each activation, keep the five versions installed or
  added most recently (by `registered_at`, the versions of a start included) and the active version, and remove the
  others, the oldest first, with `removed_by = sync:expiry` and the event `adapter.removed`. Test:
  `tests/product_store/test_adapter_kept_files.py` (seven installs; an active version older than five newer ones; a
  removed version installed again counts as recent). FR-058, US4 scenario 3
- [X] T133 [US4] Change `remove_adapter_version` in `infrahub_sync/product_store/adapter_versions.py`: refuse the
  active version with `409 adapter-version-active`, lock the row of `adapter_active_versions` first, and keep the
  history. Test: rewrite `tests/product_store/test_adapter_removal.py` and
  `tests/service/test_adapter_removal_route.py`, with a removal and an activation of one version at the same moment.
  FR-042 to FR-044
- [X] T134 [US1] Validate with the active version in `create_configuration`, `add_configuration_version`,
  `ScheduleService.create`, `ScheduleService.change` and `RegistryDeclarationSource`
  (`infrahub_sync/product_store/store.py`, `infrahub_sync/product_store/adapter_versions.py`,
  `infrahub_sync/service/schedules.py`): `missing-adapter` when the adapter has no active version,
  `409 config-adapter-changed` when the active version changed between the validation and the write, and no
  `config-uses-another-adapter`. Test: the tests of T041, T042 and T042a, rewritten, on SQLite and PostgreSQL.
  FR-022, FR-025, FR-026b
- [X] T135 [US1] Make the loading step read the active version (`infrahub_sync/adapter_files/loading.py`,
  `infrahub_sync/service/flow.py`): `adapter-not-installed` replaces `adapter-version-not-recorded`; the refusal
  `adapter-version-not-validated` is per configuration version, writes nothing, and its hint names `configs version`
  and `schedules change`. Test: `tests/adapter_files/test_loading.py` and `tests/service/test_earlier_configurations.py`,
  rewritten. FR-026, FR-026a, FR-054, SC-014
- [X] T136 [US1] Add the routes of `contracts/http-api.md` for `POST /api/adapters/install/file`,
  `POST /api/adapters/{name}/activate`, `GET /api/adapters` (one item for each adapter), `GET /api/adapters/{name}`,
  `GET /api/adapters/{name}/history` and the version route without `signature_state` and `used_by`, with the events
  of the contract (`infrahub_sync/service/adapter_routes.py`, `adapter_actions.py`, `adapter_models.py`). Test:
  `tests/service/test_adapter_install.py` (one refusal for each code, nothing stored),
  `tests/service/test_adapter_activate_route.py` (an activation reads no object and no address outside the
  deployment, SC-011),
  `tests/service/test_adapter_history_route.py`. FR-013 to FR-017, FR-021, FR-053, FR-055, FR-056, FR-059
- [X] T137 [US1] Add `install_adapter_file`, `activate_adapter`, `adapter_history` and the new list and show to
  `infrahub_sync/client/client.py` and its models; `adapters install --file`, `adapters activate`, `adapters history`,
  `adapters show NAME [VERSION]` and the list of one row for each adapter to `infrahub_sync/cli_adapters.py`; remove
  `adapters register`. Test: `tests/client/` and `tests/cli/` tests of the adapter commands; regenerate
  `docs/docs/reference/cli.mdx`. FR-016, FR-048
- [X] T138 Remove the move and the per-configuration adapter version: `infrahub_sync/service/adapter_move.py`,
  `infrahub_sync/product_store/adapter_moves.py`, the move route, `move_adapter` of the client, `adapters move`,
  `configs move-adapter`, `configs version --adapter-version` (`infrahub_sync/cli.py`),
  `config-schedule-version-not-valid`, `config-uses-no-adapter-version`, the FR-033 report of configurations with no
  adapter version, and their tests (those of T050 to T055). Drop the table `configuration_adapters` in the same
  change, once no code reads it. Test: the route list and command list tests pass, and
  `rg -n "move_adapter|adapter_moves|move-adapter|adapter-version-not-recorded" infrahub_sync tests` finds
  nothing. FR-033 and FR-035 to FR-041 (removed)
- [X] T139 Rename for the install and the activation (decision 2): `ADAPTER_CAUSES_A_MOVE_REPAIRS` to
  `ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS` with `adapter-not-installed` in place of
  `adapter-version-not-recorded` (`infrahub_sync/service/failure_cause.py`; T140 adds
  `adapter-declaration-unreadable`); `waiting_for_adapter_move` to `waiting_for_adapter_action`
  (`infrahub_sync/service/schedules.py`, `infrahub_sync/client/models.py`); the lines and hints of
  `schedules show` and `schedules list` (`infrahub_sync/cli.py`). `adapter-version-not-validated` stays out of the
  list. Test: the schedule tests of T107 and T108, rewritten. FR-026c
- [X] T140 Add the cause codes of decision 3 (`infrahub_sync/adapter_files/loading.py`,
  `infrahub_sync/adapter_files/unpacked_copies.py`, `infrahub_sync/service/failure_cause.py`):
  `adapter-unpack-dir-error` for a disk error on the unpack directory (outside the repair list),
  `adapter-declaration-unreadable` for a stored declaration that cannot be read (in the repair list), and the class
  of the error, not its message, for a store, database or internal error. Test: `tests/adapter_files/test_loading.py`
  and `tests/service/test_failure_cause.py`. FR-030d to FR-030f

### The start rule, reserved names and health (plan step 12)

- [X] T141 [US2] Implement the start rule in `infrahub_sync/service/adapter_bootstrap.py`: install and activate the
  image's version when the adapter has no active version or its active version cannot run under this release,
  otherwise add it as a kept version; history action `start`; validation and one warning line; the automatic removal
  of T132. Change the docstring of `infrahub_sync/service/bootstrap.py` (decision E). Test:
  `tests/service/test_bootstrap_adapters.py` (empty database, alpha database, newer image version, active version
  that cannot run, removed version not added again). FR-031, FR-032, FR-034
- [X] T142 [US2] Remove `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST`: bootstrap reads only
  `/opt/infrahub-sync/image_adapters.json` (`infrahub_sync/service/settings.py`, `adapter_bootstrap.py`,
  `infrahub_sync/adapter_files/image.py`), the image build writes the list there only (`development/Dockerfile`),
  and `development/docker-compose.yml` no longer sets it. Test: `tests/service/test_bootstrap_adapters.py`,
  `tests/image/` and `tests/compose/` tests of the list. FR-032a, decision 4
- [X] T143 [US5] Refuse an install under a reserved name with `adapter-name-reserved`: `infrahub`, `genericrestapi`
  and the names of `/opt/infrahub-sync/image_adapters.json`, for a prebuilt file
  (`infrahub_sync/service/adapter_actions.py`); T151 and T155 apply the same check to a source archive and an
  adapter source. A prebuilt file never installs a reserved name; the one exception, an adapter source of the
  OpsMill repository at a release tag, is built in T163. Test: `tests/service/test_adapter_install.py`. FR-020,
  SC-016
- [X] T144 [US2] Change the health check `adapters` (`infrahub_sync/service/health.py`,
  `infrahub_sync/service/adapter_health.py`): without sign-in only the status and the counts; with sign-in the
  names, the versions and the cause codes; the newer maintained versions and the configurations that are not valid.
  Test: `tests/service/test_health.py` and the adapter health tests. FR-034, FR-034a, SC-015, decision 5

### The signature is removed (plan step 13)

- [X] T145 Remove the signature, with the columns `signature_state` and `signature_key_id` of `adapter_versions`
  (`infrahub_sync/product_store/store.py`): `infrahub_sync/adapter_files/signature.py`, `infrahub_sync/adapter_signing_keys.json`,
  `infrahub_sync/maintained_adapters.json`, `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS`, the header
  `X-Adapter-Signature`, `--signature` and the `.sig` reading, the codes `adapter-signature-invalid`,
  `adapter-signature-required` and `adapter-short-name-requires-signature`, `adapters/release-lock.json` and its
  invoke task, and the documentation that names them. Test: `tests/adapter_files/test_signature.py` removed;
  `rg -n "signature|ALLOW_UNSIGNED|release-lock" infrahub_sync tests docs/docs` finds only text that says that they
  are removed. FR-018, FR-019 (removed), decision F

### `genericrestapi` back into the Sync package (plan step 15, after step 18)

- [X] T146 Write the change of principle III into the amendment of T158 (`docs/docs/development/constitution.md`):
  `genericrestapi` MAY be part of the Sync package, as a base that other adapters build on, next to the Infrahub
  adapter. One amendment, version 2.1.0 to 2.2.0, with principle VI (third session of 2026-11-30). Test:
  `uv run rumdl check docs dev/adr`. FR-049b
- [X] T147 Move `genericrestapi` back into the Sync package: `adapters/genericrestapi/` to
  `infrahub_sync/adapters/genericrestapi.py` and `infrahub_sync/adapters/genericrestapi.adapter.json` (a declaration
  stored in the Sync package); a source that names it records and loads no adapter version; `adapters/webex/` and
  `adapters/peeringmanager/` import it from the Sync package and drop `infrahub-sync-genericrestapi` and
  `local-projects`; relock both projects; the image no longer carries its file. After T146 and T158. Test: the parity tests of
  `tests/adapters_parity/` for `genericrestapi`, `peeringmanager` and `webex`, the project tests of `webex` and
  `peeringmanager`, and `tests/configuration/test_declaration_parity.py`. FR-005, FR-022b, FR-076
- [X] T148 Remove `local-projects` (fourth session of 2026-11-30; critique E3): from
  `infrahub_sync/adapter_files/build.py`, from the projects that still state it, and from the documentation. Done
  with T174. Test: `tests/adapter_files/test_build.py`. FR-081

### The runtime image (plan step 16)

- [X] T149 Add the `git` and `uv` programs to the runtime stage of `development/Dockerfile`, each at a fixed version.
  Test: a test in `tests/image/` that runs `git --version` and `uv --version` in the image and compares the versions.
  FR-079, critique E11

### The source archive and the build job (plan step 17)

- [X] T150 Add the table `adapter_build_jobs` and `infrahub_sync/product_store/adapter_builds.py` (create, take,
  state changes, end), with `adapter-build-worker-lost` for a job whose worker is no longer alive, using the worker
  liveness of record 0056. Test: `tests/product_store/test_adapter_builds.py` on SQLite and PostgreSQL. FR-062,
  FR-074, critique E4
- [X] T151 [US3] Implement `infrahub_sync/adapter_files/source_archive.py`: the rules of "The source archive"
  (`contracts/adapter-file.md`), the refusals at send (`adapter-source-invalid`, `adapter-source-lock-missing`,
  `adapter-source-local-path`, `adapter-source-installer-arguments`, `adapter-source-compiled-code`,
  `adapter-name-reserved`), and the packing
  of a project directory for the CLI. Test: `tests/adapter_files/test_source_archive.py`, one case for each refusal.
  FR-060, FR-066, FR-067, FR-075
- [X] T152 [US3] Implement `infrahub_sync/adapter_files/lock.py`: read `uv.lock` as TOML and walk the requirements of
  the project for the target, with the rules of the earlier `adapters build` for markers, provided libraries and
  extras. It is part of the one build code (FR-081); no parity test between two build paths is written (fourth
  session of 2026-11-30, critique E2). Test: `tests/adapter_files/test_lock.py`, with the locks of the maintained
  projects as cases. FR-065
- [X] T153 [US3] Implement the download step in `infrahub_sync/adapter_files/worker_download.py`: `uv pip install
  --target` with `--no-config`, `--no-deps`, `--only-binary :all:`, the SHA-256 of the lock, and a target given as
  `--python-platform` and `--python-version` (the worker's own platform and Python for a build job; named by the
  other callers); for each library the index that its `uv.lock` entry names when it is the main or an additional
  index of the setting, otherwise the main index and then each additional index in its order, with one run of `uv`
  for each index and its own user name and password passed through the variables that `uv` reads for a named index
  and never in the address; the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES` trusted through `SSL_CERT_FILE`; an
  environment with no other setting of the worker; the output of `uv` redacted with
  the released values; the time limit on its process group. Test: `tests/adapter_files/test_worker_download.py`
  with a package index in a directory and a local HTTPS server: a wheel with another SHA-256, a library with a source
  distribution only, an index that cannot be reached, a version that only an additional index holds while the main
  index holds other versions of the library, an additional index that holds other versions of a library whose
  locked version is on the main index (the main index is used), an index with a certificate of a test certificate
  authority in the mount, a target other than the computer, and the user name and password of each index sent to
  its own host only (critique E6). FR-065, FR-066, FR-068, FR-073, FR-069
- [X] T154 [US3] Implement the build process in `infrahub_sync/adapter_files/worker_build.py`: an empty environment,
  no network, a process group with the time limit; copy the installed libraries and the package of the adapter;
  refuse a `dynamic` version or dependency list, and compiled code in the package of the adapter (not supported in
  3.0); write the `*.dist-info`, the
  declaration and the archive. Add `tests/fixtures/adapter_projects/marker/`, whose build backend and modules write a
  marker file, and whose lock holds a wheel with a console script and a `.pth` file. Test:
  `tests/adapter_files/test_worker_build.py`: no marker file after a build, and the built file passes the checks of
  FR-015. FR-064, FR-067, FR-067a, FR-067b, SC-012, critique E9
- [X] T155 [US3] Implement the build job in the worker, `infrahub_sync/service/adapter_build_flow.py`: check first
  whether a flow run of the service deployment can carry a build job without a change to the admission rule
  (`infrahub_sync/service/worker.py`, research R25), and use a loop that takes `waiting` jobs if it cannot; then the
  read of the source, the download step, the build process, the reserved names of T143 (with the exception of T163
  for an adapter source), the storage of the file
  and the install through T131.
  Test: `tests/service/test_adapter_build_flow.py` (each state, each cause of "Build job causes", a lost worker).
  FR-062, FR-063, FR-067b, FR-074, FR-029
- [X] T156 [US3] Add `POST /api/adapters/install/source` and `GET /api/adapter-builds/{build_job_id}`, with `--check`
  for a source archive (the declaration only, no build, `libraries_checked: false`) and
  `adapter-source-builds-disabled` when the package index setting is `none`
  (`infrahub_sync/service/adapter_routes.py`, `adapter_actions.py`, `adapter_models.py`). Test:
  `tests/service/test_adapter_install_source.py`. FR-055, FR-060, FR-062, FR-068
- [X] T157 [US3] Add `adapters install DIRECTORY` (packing, waiting, `--no-wait`) and `adapters build-status` to
  `infrahub_sync/cli_adapters.py`, and their client methods. Test: the CLI tests of the adapter commands, with the
  messages of `contracts/cli.md`. FR-060, FR-062, SC-010

### The package index setting and adapter sources (plan step 18)

- [X] T158 Amend constitution principles VI and III in one change, version 2.1.0 to 2.2.0
  (`docs/docs/development/constitution.md`): the third exception of principle VI and the change of principle III of
  T146, with a record under `dev/adr/` as the written proposal, in the same change as T160. Test:
  `uv run rumdl check dev/adr docs`. FR-049a, FR-049b
- [X] T159 Add the package index setting: the tables `adapter_package_index` and `adapter_package_index_extras`,
  the passwords encrypted with the key of stored credentials, `GET` and `PUT /api/adapter-package-index`,
  `POST` and `DELETE /api/adapter-package-index/additional-indexes`, `adapters package-index show`, `set`,
  `add-index` and `remove-index`, and the event `adapter.package_index_changed`. Test:
  `tests/service/test_adapter_package_index.py`: no password in an answer, a CLI output, a log line or an event, an
  address that is already the main index refused as an additional one, and a change of the encryption key covers
  the rows (critique E8). FR-068, FR-072a
- [X] T160 Add `POST /api/worker/adapter-builds/{build_job_id}/credentials` to
  `infrahub_sync/service/credential_routes.py` and `credential_actions.py`: only the `worker` account, only a job in
  the state `building`, only the worker identity that took it, each value with its stored address (the adapter source, the
  main index and each additional index). Test:
  `tests/service/test_adapter_build_release.py`. After T158. FR-069, SC-013
- [X] T161 Add adapter sources: the table `adapter_sources`, `infrahub_sync/product_store/adapter_sources.py`, the
  routes of `contracts/http-api.md`, `adapters sources list`, `create`, `set-token` and `delete`, the refusal of a
  deletion while a job of the source is `waiting` or `building`, and the events. Test:
  `tests/service/test_adapter_sources.py`: no token in an answer, a CLI output, a log line or an event, and a change
  of the encryption key covers the rows. FR-072, FR-072a
- [X] T162 Implement the read of a repository in `infrahub_sync/adapter_files/git_source.py` with the `git` program:
  the token for the stored address only, through an askpass program or a header for that address and never in the
  address; `GIT_TERMINAL_PROMPT=0`; no redirect to another host; the `https` protocol only; no submodule and no hook;
  the tree of the commit below the directory; the commit SHA recorded; whether the reference is a tag of the
  repository, so that T163 can apply the rule of a reserved name. Test: `tests/adapter_files/test_git_source.py`
  with a local repository behind a local HTTPS server: a tag, a commit, a directory, a missing directory, a refused
  token, and no token in any file of the build directory after the read (critique E7). FR-061, FR-069, FR-079
- [X] T163 [US1] [US3] Add `POST /api/adapters/install/adapter-source` and `adapters install --source NAME --ref
  REFERENCE [--directory PATH]`, with the history fields of an adapter source. A reserved name is accepted only when
  the address of the adapter source is `https://github.com/opsmill/infrahub-sync` and the reference is a release tag
  of that repository; a commit identifier alone or another address ends the job with `adapter-name-reserved`.
  `--check` runs on a worker as a job stored with `check = true`, which stores no version, no file and no history
  entry. Test: `tests/service/test_adapter_install_adapter_source.py` (a reserved name at a tag, at a commit and from
  another address; a check) and the CLI tests. FR-020, FR-055, FR-057, FR-061, SC-001, SC-016

### A package index in the development stack (plan step 18a)

- [X] T177 Add the Compose profile `package-index` to `development/docker-compose.yml`: one service,
  `package-index`, from the `nginx` image named by its digest, serving `development/package-index/` (in
  `.gitignore`) read-only as a static simple index over HTTPS on the network of the stack and on
  `127.0.0.1:${PACKAGE_INDEX_PORT:-8443}`, with the certificate that T178 writes for the names `package-index` and
  `localhost`. Test: a test in `tests/compose/` that reads the file and checks the profile, the image digest, the
  read-only mount and that the port is published on the loopback address only. FR-083
- [X] T178 Add `invoke adapters.publish-local` to `tasks/adapters.py`: build the wheels of the maintained adapter
  packages with `uv build --wheel` and a fixed `SOURCE_DATE_EPOCH`; write `simple/index.html` and one page for each
  package with the SHA-256 of each file; create the development certificate authority and the certificate of the
  service when they are missing, and put the certificate authority where `INFRAHUB_SYNC_CA_CERTIFICATES` reads it.
  Safe to run again. Test: `tests/tasks/test_adapters_publish_local.py`: the generated simple index lists each
  package, each link carries the SHA-256 of its file, and a second run writes the same bytes. FR-077, FR-083
- [X] T179 Change the presets of `tasks/dev.py`: `package-index` in `ALL_PROFILES`; a flag of the presets `preview`
  and `demo` that selects the profile; `dev.demo` and `dev.preview` run `adapters.publish-local`, and `dev.demo` adds
  `https://package-index/simple/` as an additional index through the Sync API when it is missing. The download step
  of T153 trusts the development certificate authority through `INFRAHUB_SYNC_CA_CERTIFICATES` (FR-073). Test: the tests of the presets
  in `tests/tasks/` (the profiles of each preset, `ALL_PROFILES`, and a second `dev.demo` that adds no second
  index). After T153, T159 and T178. FR-083
- [X] T180 Describe the profile, the task and the demo flow in the developer documentation of the development stack
  (`docs/docs/development/guidelines/testing-tiers.md` and the page of the development stack), with how an author
  locks a project against `https://localhost:8443/simple/` with `SSL_CERT_FILE` set to
  `development/package-index/ca.pem`; add `adapters.publish-local` to "Invoke Tasks" of `AGENTS.md`. Operator pages
  are not changed. Test: `uv run invoke docs.docusaurus`, Vale on the changed pages, and
  `uv run rumdl check AGENTS.md`. FR-083

### Release of the adapters (plan step 19)

- [X] T164 [US6] Add the release workflow of the adapters (`.github/workflows/`): a release tag of one adapter in
  the OpsMill repository, which an administrator installs from an adapter source of that repository (FR-020); the
  publication of its package to PyPI as `infrahub-sync-<name>` by the same mechanism that publishes `infrahub-sync`
  from a tag; and a GitHub release at that tag with the prebuilt adapter files attached, built with the one build
  code for each processor type of the image (linux/amd64 and linux/arm64) and the Python version of the image (one
  `py3-any` file when the adapter carries no compiled library), with the `urllib3-future` isolation index as an
  additional index, for sites with no network. The adapter packages are also published with the release of the image
  (`trigger-push-stable.yml`). It needs the PyPI publishing of each package name, set up by an administrator of PyPI.
  Test: `tests/test_workflow_contracts.py`. FR-047, FR-077, FR-081, FR-082, SC-009
- [X] T165 Make the release notes of each Sync release name the maintained adapter versions of its image and the
  earlier versions that it no longer runs, and attach `provided_libraries.json` to the release (`RELEASING.md`, the
  release workflow). Test: `tests/test_workflow_contracts.py`. FR-006, decision K

### The decisions of 2026-11-29 that are not done (plan step 20)

- [X] T166 Make each adapter project declare `requires-python = ">=3.11,<3.14"` (`adapters/<name>/pyproject.toml`),
  and make `invoke adapters.lock` (`tasks/adapters.py`) hold each library that Sync provides at the version that Sync
  provides; lock the projects again. Test: `tests/test_provided_libraries.py` and a test of the task in `tests/tasks/`.
  FR-048a, decision 8
- [X] T167 Make a bare `pytest` run only the offline tests (a marker expression in `addopts` of `pyproject.toml`),
  and make the smoke tests skip when the container that publishes the API port belongs to another Compose project
  than the one that `invoke dev.smoke` names (`tests/dev_stack/`, `tasks/`). Test: `tests/test_unit_tier.py` and a
  test of the skip. FR-070, decision 6
- [X] T168 Update the labels of `AGENTS.md` and of `.github/copilot-instructions.md` (a link): `adapters install` and
  `adapters activate` need human approval; with `--check`, `list`, `show` and `history` they are safe;
  `adapters remove` needs human approval; `adapters sources create`, `set-token` and `delete` and
  `adapters package-index set`, `add-index` and `remove-index` need human approval; `adapters sources list` and
  `adapters package-index show` are safe (third and fifth sessions of 2026-11-30). Test: `uv run rumdl check AGENTS.md`. FR-071, decision 7

### Documentation and records (plan step 21)

- [X] T169 Write the public guide for adapter authors, `docs/docs/adapters/authoring-adapters.mdx`: the layout of a
  project, the provided libraries and `adapters.lock`, building from an archive or an adapter source, the build
  states and failures, `activate` and `--check`, extending a maintained adapter from PyPI under a new name, a prebuilt
  file with `adapters build` for a site with no network, and what the build refuses (compiled code of the adapter's
  own, `installer-arguments`, local paths), with the case of `ipfabricsync` (its source build needs the
  `urllib3-future` isolation index as an additional index of the package index setting; a project cannot name an
  index); link it from `docs/docs/development/guides/adding-an-adapter.md`
  and the other developer guides. Test: `uv run invoke docs.docusaurus` with no broken link, and Vale on the page.
  FR-050, FR-078
- [X] T170 Update `docs/docs/adapters/managing-adapters.mdx` (install, activate, history, remove, adapter sources,
  package index and its additional indexes), the deployment pages (the addresses that a build reaches and that
  limiting the network is the job of the operator; `git` and `uv` in the image; the additional indexes, with the case
  of `ipfabricsync`: the version of the image runs with PyPI alone, and the isolation index is needed only to build
  it from source), the reference (`uv run invoke docs.generate`) and the upgrade notes.
  Test: `uv run invoke docs.docusaurus`, `uv run rumdl check .`, Vale on the changed pages. FR-050, FR-080,
  critique E10
- [X] T171 Bring records 0062 and 0063 and research R25 up to date with what T153, T155 and T162 found (the flags of
  `uv`, how a build job is dispatched, how `git` gets the token), and with the answers to the open questions. Test:
  `uv run rumdl check dev/adr`
- [ ] T172 Run quickstart.md scenarios 3 to 6 and 8 in a development stack of its own project name, and record the
  results in `quickstart-results.md`. SC-001, SC-010 to SC-016
- [X] T173 Run the checks of a pull request: `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`,
  `uv run invoke tests.tests-unit`, `uv run invoke tests.check-310`, `uv run invoke docs.docusaurus`, and the CLI
  sanity commands of `AGENTS.md`

### One build path (fourth session of 2026-11-30)

- [X] T174 Make `infrahub-sync adapters build` a thin caller of the one build code
  (`infrahub_sync/adapter_files/build.py`, `infrahub_sync/cli_adapters.py`): it reads a project directory with the
  rules of the source archive, runs the download step and the build process of T152 to T154 with `--index` (default
  the public Python Package Index), `--additional-index`, and the target of `--platform` and `--python-tag`, and
  writes the file. In the same change, make the image stage and CI call the one build code (merged from T175): the
  stage `adapter-files` of `development/Dockerfile` builds both processor types of the image, and
  `infrahub_sync/adapter_files/image.py` (`invoke adapters.build-all`) and the job `adapters` of
  `.github/workflows/workflow-tests.yml` pass `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional index; and
  `adapters/ipfabricsync/pyproject.toml` loses its `installer-arguments`, so that no caller of the old path remains. Remove the path through `uv export`, `uv build` and the
  build backend, the load check, the acceptance of `installer-arguments`, and `local-projects` (T148). Test: rewrite
  `tests/adapter_files/test_build.py` (the two versions of the test adapter, a second build gives the same SHA-256,
  each refusal, no marker file of T154, a target other than the computer), `tests/image/`,
  `tests/test_workflow_contracts.py`, and the parity tests of plans in `tests/adapters_parity/` with the files that
  the build code makes (SC-002), `ipfabricsync` included. FR-045, FR-046, FR-081, FR-082
- [ ] T175 Make the image stage and CI call the one build code: the stage `adapter-files` of
  `development/Dockerfile` and `infrahub_sync/adapter_files/image.py` (`invoke adapters.build-all`), and the job
  `adapters` of `.github/workflows/workflow-tests.yml`. Both pass `https://jawah.github.io/urllib3.future/isolation/simple/` as an
  additional index, and `adapters/ipfabricsync/pyproject.toml` loses its `installer-arguments` (fifth session of
  2026-11-30). Test: `tests/image/`, `tests/test_workflow_contracts.py`, and the parity tests of
  plans in `tests/adapters_parity/` with the files that the build code makes (SC-002), `ipfabricsync` included.
  After T174. FR-081, FR-082
  Obsolete since 2026-11-30 (analysis): merged into T174, so that `image.py` never calls a removed path
- [X] T176 Refuse at the install a file whose adapter package holds compiled code, with
  `adapter-compiled-code-not-supported` (`infrahub_sync/adapter_files/archive.py` or `libraries.py`, the checks of
  `contracts/adapter-file.md`). Compiled code in a carried library stays accepted. Test:
  `tests/adapter_files/test_archive.py` and `tests/service/test_adapter_install.py`. FR-015, FR-067

### A prebuilt file under a reserved name (decision of 2026-12-01)

- [X] T181 [US5] Accept a prebuilt file under a name of the list of the image only with the explicit option of the
  install, `allow_reserved_name` of `POST /api/adapters/install/file` and `--allow-reserved-name` of
  `adapters install --file` (decision of 2026-12-01, option B; FR-020, FR-047, SC-016): record it as
  `reserved_name_override` in the history entry (a column of `adapter_history`, refused at start-up on an earlier
  database of this branch), in the event and in the answer, copy it with the source of an activation, show it in
  `adapters history`, `adapters show` and `adapters list`, and warn. `infrahub` and `genericrestapi` stay refused; a
  source archive, a directory and an adapter source do not take the option; the option with a name that is not
  reserved changes nothing; the fingerprint of the receipt holds the option. Test:
  `tests/service/test_adapter_install.py` (the option, its refusals, the receipt, an activation, a start),
  `tests/service/test_adapter_install_source.py`, `tests/product_store/test_adapter_installs.py` and
  `test_adapter_versions.py` (also on PostgreSQL), `tests/cli/test_adapters_command.py`

### Order of Phase 11

- T130 first. T131 to T140 follow it; T138 after T131 to T137, so that nothing uses the move or
  `configuration_adapters` when they go. T145 after T136, T137 and T141, so that nothing writes the signature
  columns when they go.
- T141 to T144 after T131. T146 is part of T158; T147 after T158. T149 before T153 and T162.
- T150 to T157 after T131 and T149: T151 and T152 first, then T153 and T154, then T155, then T156 and T157.
- T158 before T160; T159 to T163 after T155; T162 before T163.
- T177 to T180 right after T159 and T153: T177 and T178 first, then T179, then T180.
- T164 and T165 after T147; T164 also after T163 and T174.
- T174 after T152 to T154, with T148 and T175 (merged into it); T176 after T136.
- T174 also after T147: the image stage and CI build every maintained project, and `webex` and
  `peeringmanager` pass the source rules only once T147 removes their local path dependency.
- T166 to T168 at any time after T147 (T166 relocks the projects that T147 changes).
- T169 to T171 after the behavior they describe; T181 after T136, T141 and T176; T172 and T173 last.
- [P] tasks: T144, T149, T166, T167 and T168 touch files of their own and can run beside the others of
  their step.

## Phase 12: the Adapters page of the web interface (decision of 2026-12-01)

**Goal**: an administrator installs, updates and adds the sources of adapters on one page of the web interface,
"Sources on the side" ([adapters-page-decision.md](adapters-page-decision.md),
[contracts/web-interface.md](contracts/web-interface.md)). FR-084 to FR-090, SC-017.

**Independent test**: with mocked answers of the Sync API, an administrator adds a source and installs from it,
updates a row, installs a `.zip`, and follows a build job across a change of side entry and a reload; another
account views the list with no control.

- [X] T182 [P] Test the pure functions of the page in `frontend/src/domain/adapters.test.ts` and
  `frontend/src/domain/adapter-zip.test.ts` (Vitest, node environment): the computed name of a source with the four
  examples of the decision, a taken name, a name that starts with a digit; the OpsMill address and its spellings;
  the tag prefix (`adapters/netbox/`, `servicenow-cmdb/v`, a commit, a tag with no version); the side column of
  another account; the reading of a `.zip` built in the test, stored and deflated, with and without `uv.lock`,
  with a `*.dist-info` directory, with neither, without the declaration, and not a `.zip`. FR-085, FR-086, FR-087,
  FR-090
- [X] T183 Implement `frontend/src/domain/adapters.ts` (the name rule, the OpsMill address, the tag prefix, the
  origin of an adapter, the side column) and `frontend/src/domain/adapter-zip.ts` (the central directory and the
  declaration, with `DecompressionStream("deflate-raw")`), until T182 passes. FR-085 to FR-087, FR-090
- [X] T184 Regenerate `frontend/src/api/types.generated.ts` from the OpenAPI document of `create_app` of this
  branch with no running stack, and add to `frontend/src/api/` the adapter types, the queries (every page of
  `GET /adapters`, `GET /adapter-sources` for an administrator only, `GET /adapter-builds/{id}` polled until `built`
  or `failed`), the requests (a raw `application/zip` body with `reason`, `check` and `allow_reserved_name` in the
  query and an `Idempotency-Key`; the JSON install from an adapter source; `POST /adapter-sources` outside the
  mutation cache, as a request that carries a secret) and the words of the adapter refusals. FR-084 to FR-089
- [X] T185 Test the page in `frontend/src/features/adapters/AdaptersPage.test.tsx` (jsdom, mocked fetch client):
  install from a source (check, then install, build followed to `built`); add a source, then its install opens;
  update a row with the tag filled in; a prebuilt file under a reserved name refused, then accepted with the option
  and a new key; `409 adapter-version-exists`; a failed build with its cause; configurations not valid listed;
  another account views no control and sends no request to `/adapter-sources`; a build job survives a change of
  side entry and a reload. FR-084 to FR-090, SC-017
- [X] T186 Build the page until T185 passes: the route `frontend/src/routes/adapters.tsx` (`source`, `entry` and
  `build` in the search), `frontend/src/features/adapters/`, the navigation entry "Adapters" between "Schedules"
  and "Credentials" in `frontend/src/routes/__root.tsx`, and `frontend/src/routeTree.gen.ts`. No import from
  `frontend/src/proto/`. FR-084 to FR-090
- [X] T187 Describe the page in `docs/docs/` where the web interface and the management of adapters are described,
  and add `changelog/+adapters-web-page.added.md`. FR-084

- [X] T188 Make `NAME` optional in `infrahub-sync adapters sources create` (`infrahub_sync/cli_adapter_access.py`):
  without it, compute the name from `--address` with the rule of the decision record, read the names taken from
  `GET /api/adapter-sources`, and print `name_from_address` (decision of 2026-12-01: fix the CLI as well). Test
  the Python rule and the TypeScript rule with one table, `tests/fixtures/adapter_source_names.json`
  (`tests/cli/test_adapter_source_names.py`, `frontend/src/domain/adapters.test.ts`); update
  `contracts/cli.md`, the CLI reference, the user pages that show `adapters sources create`, and a news fragment.
  FR-087

### Order of Phase 12

- T182 before T183; T184 at any time before T185; T185 before T186; T187 last. T188 after T183.

## Phase 13: source builds as deployment configuration (decision of 2026-12-02)

**Goal**: the deployment sets the build network of a worker (the package indexes, the netrc file of their user names
and passwords, the proxy and the certificates), with no image rebuild; the Sync API has a prebuilt-only mode; the
package index setting of the Sync API is removed ([spec.md](spec.md), second session of 2026-12-02; plan step 22).
FR-049c, FR-055, FR-066, FR-068, FR-068a, FR-068b, FR-068c, FR-069, FR-071, FR-072a, FR-073, FR-073a, FR-080, FR-083,
FR-090a, SC-013, SC-018, SC-019.

This phase reverses parts of tasks that stay ticked, because they were done as written then:

- T159 (the package index setting, its tables, routes, commands and event) is removed by T199;
- T160 (the release route) keeps the token of an adapter source only (T199);
- T156 and T163 refused an install with the value `none` but accepted a check; T196 refuses both in prebuilt-only
  mode;
- T168 (the `adapters package-index` labels of `AGENTS.md`) and T170 (the package index on the user pages) are
  changed by T204;
- T179 (`dev.demo` adds the local index through the Sync API) is changed by T200.

**Independent test**: a worker behind a local proxy, with a test certificate authority and a mirror whose password is
in a netrc file, builds an adapter from a private adapter source after a restart with new settings; a Sync API with
`INFRAHUB_SYNC_SOURCE_BUILDS=false` refuses every install and check from a source, the CLI refuses before an upload,
and the Adapters page offers only a prebuilt file.

### Tests first

- [X] T189 [P] Test the build network settings of the worker in
  `tests/service/test_adapter_build_settings.py`: the defaults (`https://pypi.org/simple/`, no additional index, no
  netrc file); a list of additional indexes separated by spaces, in order; refused values, each ending the job that
  the worker takes with `adapter-build-worker-settings-invalid` and a log line that names the variable and not the
  value: an address that is not HTTPS, an address with a user, a password, a query or a fragment, an address named
  twice, a netrc file that does not exist or cannot be read; the netrc entry of the host of each index, compared
  without regard to letter case; a `default` entry that is not used; two indexes on one host that share one entry.
  FR-068
- [X] T190 [P] Test the environments of `uv` and `git` in `tests/adapter_files/test_worker_download.py` and
  `tests/adapter_files/test_git_source.py`:
    - each environment holds exactly the certificates, the proxy variables that the caller's environment sets
      (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` and their lower-case forms) and, for `uv`, the user name and password
      of its one index, or, for `git`, the token header; no `ALL_PROXY` and no other variable of the worker;
    - with a local HTTP proxy that accepts `CONNECT` and records each host it reaches, the `uv` and `git` programs on
      the path reach a local HTTPS index and a local HTTPS repository through the proxy, and trust their certificate
      of a test certificate authority only through the bundle; a host in `NO_PROXY` is reached without the proxy;
    - the same proxy test in the image tier (`tests/image/`), with the `uv` and `git` that the runtime image pins
      (uv 0.9.7), because that uv reads the proxy variables was checked only in uv 0.12.9 (research R26);
    - a proxy address with a user name and a password appears in no log line, no error and no output of `uv` or
      `git`;
    - the password of an index reaches only the host of that index.

  FR-073, FR-073a, SC-013, SC-018
- [X] T191 [P] Test prebuilt-only mode in the Sync API in `tests/service/test_adapter_source_builds_setting.py`:
  the accepted words of `INFRAHUB_SYNC_SOURCE_BUILDS`, unset meaning `true` (unlike `_parse_flag` in
  `infrahub_sync/service/settings.py`, which reads unset as off), and a refused value that stops the start;
  `source_builds` in `GET /api/me` for an administrator and for another account; with `false`,
  `POST /api/adapters/install/source` and `POST /api/adapters/install/adapter-source` answer
  `422 adapter-source-builds-disabled` with and without `check`, store no archive and no job, and write
  `adapter.install_refused`; the release route refuses a job of an archive, of an adapter source and of a check,
  and the worker ends each `failed` with that cause before any download; the install of a prebuilt file, an
  activation and the adapter source routes still answer. FR-055, FR-068a, FR-068b, FR-069, SC-019
- [X] T192 [P] Test the CLI in `tests/cli/test_adapters_command.py` and `tests/cli/test_client_commands.py`: with
  `source_builds: false`, `adapters install DIRECTORY` and `adapters install --source`, with and without `--check`,
  exit 1 with the code and the message of the refusal, and the mocked client receives only `GET /api/me` (no packing,
  no upload); `adapters install --file` does not read the setting; a refusal of the Sync API after a `true` answer is
  printed the same way; `whoami` prints `source_builds`; `adapters package-index` is an unknown command.
  FR-068a, FR-068b, SC-019
- [X] T193 [P] Test the removal in `tests/service/test_adapter_build_release.py` and the store tests of
  `tests/product_store/`: the answer of the release route holds `build_job_id` and `adapter_source` only; the paths
  of `/api/adapter-package-index` answer `404`; a new store creates no table `adapter_package_index` or
  `adapter_package_index_extras`; the audit event and mutation receipt kinds hold no `adapter_package_index`; the
  release still refuses a token written under another key with `details.kind` `adapter-source`. Delete
  `tests/service/test_adapter_package_index.py`. FR-069, FR-072a

### Implementation

- [X] T194 Read and check the build network settings in the build worker (`infrahub_sync/service/settings.py` and
  `worker_build_environment` of `infrahub_sync/service/adapter_build_flow.py`): the three settings of FR-068 with the
  `netrc` module of the standard library, read when the worker starts; the indexes and the netrc entries replace
  the values that the release route gave (`_package_index`, `ReleasedBuildIndex`). Until T189 passes. FR-068
- [X] T195 Pass the proxy and the certificates to `uv` and `git`: `uv_environment` of
  `infrahub_sync/adapter_files/worker_download.py` and `git_environment` of
  `infrahub_sync/adapter_files/git_source.py` take the proxy variables of the caller's environment; the redaction
  of the output covers the proxy values; `adapters build` (`infrahub_sync/adapter_files/build.py`) passes the
  proxy variables of its own environment. Update the module docstrings that say "nothing else". Until T190
  passes. FR-073, FR-073a
- [X] T196 Add prebuilt-only mode to the Sync API: `INFRAHUB_SYNC_SOURCE_BUILDS` in
  `infrahub_sync/service/settings.py` and `validate_settings`; the refusal of the two install routes in
  `infrahub_sync/service/adapter_actions.py`, a check included, with a new message that names the setting and not
  the package index setting; the refusal of the release route for every job in
  `infrahub_sync/service/credential_actions.py`; the worker asks for the access values of every job; `source_builds`
  in `PrincipalResource` (`infrahub_sync/service/app.py`, `/api/me`) and in the client model
  (`infrahub_sync/client/models.py`). Until T191 passes. FR-055, FR-068a, FR-068b, FR-069
- [X] T197 Refuse in the CLI before an upload (`infrahub_sync/cli_adapters.py`): read `GET /api/me` before packing
  a directory or sending an adapter source install; print `source_builds` in `whoami` (`infrahub_sync/cli.py`).
  Until T192 passes. FR-068a, FR-068b
- [X] T198 Amend constitution principle VI, proposed version 2.2.1 to 2.3.0, in the same change as T199
  (`docs/docs/development/constitution.md`), and write a new record under `dev/adr/` as the written proposal. The
  maintainer reviews and approves the proposed text below before it is merged (the amendment rule of the
  constitution). Test: `uv run rumdl check dev/adr docs`. FR-049c
    - The version: 2.2.1 to 2.3.0, a MINOR change. The change alters what the exception allows, so it is not a
      PATCH ("non-semantic refinements"). It removes no principle and does not redefine one: principle VI keeps its
      rule and its exception, which covers less, and no released code depends on the part that goes, because the
      package index setting exists only on this branch. Record 0064 counted the widening of the same exception as
      MINOR; the narrowing is the same size of change. A maintainer who reads the narrowing as a redefinition of
      the exception makes it MAJOR, 3.0.0.
    - The proposed third exception of principle VI, in place of the current one:

      > Exception for the access tokens of adapter sources: the Sync API MAY store the access token of an adapter
      > source. The token MUST be encrypted with the key that encrypts stored credentials. The Sync API MUST release
      > it only through the worker route of a build job, only to the `worker` account, only while the job is
      > `building` and only to a request that sends the worker identity that took it, and only for the address
      > stored with it. Every worker shares the `worker` account, so that identity is not a proof of which worker
      > asks. The build MUST NOT pass the token to code of the adapter project, and MUST NOT write it into the
      > environment of the build process, an image, a log or a record; the build worker discards it after the build. A
      > token MUST NOT appear in any other response, CLI output, web page, log or record. The user names and
      > passwords of package indexes are not stored by the Sync API: the deployment gives them as a secret to the
      > build worker only, a worker that runs no sync. See ADR 0064 and ADR NNNN.

    - The proposed first bullet of "Security requirements", in place of the current one: "Credentials only via
      environment variables, a secret manager, or the stored credentials of the Sync API, which are encrypted in the
      Sync database and released only through the worker route of a run; no secrets in code, logs, tracebacks, or
      example configurations. The exceptions are the internal-credential defaults of the root `docker-compose.yml`
      and the access tokens of adapter sources, released only through the worker route of a build job, that
      Principle VI allows."
    - The proposed record, `dev/adr/NNNN-the-deployment-sets-the-build-network-of-a-worker.md`, where `NNNN` is the
      next free number under `dev/adr/` when the task runs (0065 when this task was written), status "Accepted",
      which partly supersedes record 0064; the status line of 0064 becomes "Accepted; partly superseded on <date>
      by ADR NNNN", with a link to the new record, as records 0010, 0016 and 0026 do:
        - Context: the package index of a build, its user names and passwords, a proxy and a certificate bundle
          describe the host; before this change the proxy variables reached neither `uv` nor `git`, so a worker
          behind a proxy could not build or read a repository (spec.md, second session of 2026-12-02; research R26).
        - Decision: a dedicated build worker, with a work pool and a worker service of its own, runs every build
          job; it reads `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`,
          `INFRAHUB_SYNC_BUILD_NETRC_FILE`, the proxy variables and the certificates from its environment when it
          starts, and the workers that run syncs never have the first three; it passes them, and nothing else of its environment, to `uv` and `git`, each credential only to
          the one process that needs it; the Sync API stores only the tokens of adapter sources; the Sync API has a
          prebuilt-only mode, `INFRAHUB_SYNC_SOURCE_BUILDS`; the constitution version is 2.3.0, for the reason
          above.
        - Migration plan: the two tables of the package index setting, its routes, commands and events exist only on
          this branch, so no deployment migrates a value; an operator who set a mirror sets the worker settings.
        - Consequences: no image rebuild for a change of proxy or certificates; a change needs a restart of the
          worker; only the build worker holds the user names and passwords of the indexes, in its netrc file. It
          runs no sync, so adapter code of a run never reads them, which answers the reason record 0064 gave
          against "a setting of each worker" (decision of the product owner on 2026-12-02); a deployment runs one
          more worker service, and with none, a build job ends `adapter-build-not-taken`.
        - Alternatives: the package index setting of the Sync API (record 0064; removed because these values
          describe the host); environment variables for each index (rejected: a numbered name for each additional
          index, and Compose secrets and Kubernetes Secrets arrive as files).
- [X] T199 Remove the package index setting, in the same change as T198: the routes of `contracts/http-api.md`,
  "The package index setting (removed)", and their actions and models (`infrahub_sync/service/adapter_routes.py`,
  `adapter_actions.py`, `adapter_models.py`); the store code and the creation of the two tables
  (`infrahub_sync/product_store/adapter_sources.py`, `store.py`); the `adapters package-index` commands
  (`infrahub_sync/cli_adapter_access.py`) and their client methods; the events `adapter.package_index_changed` and
  `adapter.package_index_refused`; the resource kind `adapter_package_index` of audit events and mutation
  receipts; the fields `package_index` and `additional_indexes` of the release answer and the kind
  `package-index` of `adapter-access-undecryptable`. Regenerate `frontend/src/api/types.generated.ts`. Until T193
  passes. FR-049c, FR-068, FR-069, FR-072a
- [X] T200 Change the development stack: `development/docker-compose.yml` passes `INFRAHUB_SYNC_BUILD_INDEX_URL`,
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and `INFRAHUB_SYNC_BUILD_NETRC_FILE` to the build worker service of T211
  only, and the proxy variables to every worker; the `preview` and `demo` presets of `tasks/dev.py` set
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of the build worker to `https://package-index/simple/`, and `dev.demo` no
  longer calls the Sync API for it; the root `docker-compose.yml` passes the same build settings to its build
  worker service only, with an optional Compose secret for the netrc file mounted in it only, and
  `INFRAHUB_SYNC_SOURCE_BUILDS` to the Sync API. Test: the tests of the presets in `tests/tasks/` and of the Compose
  files in `tests/compose/`. FR-068, FR-068a, FR-083
- [X] T201 [P] Test the Adapters page in prebuilt-only mode in `frontend/src/features/adapters/AdaptersPage.test.tsx`
  (mocked `GET /api/me` with `source_builds: false`): no "Install from <source>" and no "+ Add a source";
  `entry=add` shows "All adapters"; a source archive dropped is refused with "Building from source is turned off on
  this deployment" and no request; a prebuilt file is checked and installed as before; Update offers only the drop
  area, for an adapter of an adapter source and of the Sync image. FR-090a, SC-019
- [X] T202 Build the page until T201 passes (`frontend/src/features/adapters/`, `frontend/src/domain/adapters.ts`),
  reading `source_builds` from the query of `GET /api/me` that the page already makes. FR-090a
- [X] T203 Write the Compose and Kubernetes examples of FR-080 in `docs/docs/compose-deployment.mdx` and
  `docs/docs/kubernetes-deployment.mdx`: the build worker service and Deployment (FR-068c), the index settings and
  the netrc file as a Compose secret and as a Secret mounted as a file, given to the build worker only, the proxy variables with a `NO_PROXY` that names the Sync API, the object store, the
  orchestrator and the sources and destinations of syncs that are reached directly (a run inherits the worker's
  environment), the certificates (`INFRAHUB_SYNC_CA_CERTIFICATES` in Compose; a ConfigMap mounted at
  `INFRAHUB_SYNC_CA_DIRECTORY` in Kubernetes, with the OpenShift ConfigMap labelled
  `config.openshift.io/inject-trusted-cabundle`), `INFRAHUB_SYNC_SOURCE_BUILDS`, and a restart in place of an image
  rebuild. Test: `uv run invoke docs.docusaurus`, Vale on the changed pages. FR-080
- [X] T204 Update the other pages and labels: `docs/docs/adapters/managing-adapters.mdx` (no package index setting;
  prebuilt-only mode), `docs/docs/adapters/authoring-adapters.mdx` and `docs/docs/adapters/ipfabric.mdx`
  (`INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` for `ipfabricsync`), `docs/docs/adapters/local-adapters.mdx`,
  `docs/docs/container-image.mdx`, `docs/docs/development-stack.mdx`, the developer pages that name the setting
  (`docs/docs/development/knowledge/repository-tour.md`, `guides/adding-an-adapter.md`,
  `guides/testing-an-adapter.md`, `guidelines/testing-tiers.md`), the CLI and HTTP API references
  (`uv run invoke docs.generate`), and the `adapters package-index` labels of `AGENTS.md`, which go. Test:
  `uv run invoke docs.docusaurus`, `uv run rumdl check .`, Vale on the changed pages. FR-071, FR-078, FR-080
- [X] T205 Update `quickstart.md`: the test package index of the prerequisites, scenario 4, scenario 7 (prebuilt-only
  mode in place of `adapters package-index set --none`, with a check refused too), scenario 9 (the isolation index in
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`) and section 9 (the presets set the worker setting); add a scenario for a
  worker behind a proxy (SC-018). Test: `uv run rumdl check --no-exclude dev/specs/031-registered-adapters/quickstart.md`.
  SC-018, SC-019
- [X] T206 Update the news fragments of this branch: rewrite `changelog/+adapter-package-index.added.md` for the
  worker settings, the netrc file and the proxy; `changelog/+adapter-build-access-release.security.md` for the
  release of the token only; `changelog/+dev-stack-package-index.housekeeping.md` for the presets; add
  `changelog/+adapter-prebuilt-only-mode.added.md` for `INFRAHUB_SYNC_SOURCE_BUILDS` and `source_builds`.
- [X] T207 Run the checks of a pull request: `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`,
  `uv run invoke tests.tests-unit`, `uv run invoke tests.check-310`, the frontend tests,
  `uv run invoke docs.docusaurus`, and the CLI sanity commands of `AGENTS.md`

### The dedicated build worker (decision of 2026-12-02)

The product owner decided on 2026-12-02 that build jobs run on a dedicated build worker, and that the workers that
run syncs never have the netrc file or the index settings (spec.md, second session of 2026-12-02, FR-068c). Today a
build job is a flow run of the one service deployment (`SERVICE_DEFINITION` of
`infrahub_sync/service/orchestration.py`) with the parameter `build_job_id`, in the one work pool of
`INFRAHUB_SYNC_SERVICE_WORK_POOL`, and any worker takes it.

- [X] T208 [P] Test the routing of build jobs: in `tests/service/` (the tests of `orchestration.py`, `deploy.py`,
  `bootstrap.py` and `worker.py`), bootstrap creates the pool of `INFRAHUB_SYNC_BUILD_WORK_POOL` (default
  `infrahub-sync-build`) and the deploy step applies a second deployment of the service flow bound to it; the Sync
  API submits a build job and a check as flow runs of that deployment, and a run of a stage as a flow run of the
  service deployment; a worker with `--role build` admits a flow run of the build deployment whose one parameter is
  `build_job_id` and refuses a run of the service deployment; a worker with `--role sync` (the default) refuses a
  flow run with `build_job_id`; a `sync` worker whose environment sets `INFRAHUB_SYNC_BUILD_INDEX_URL`,
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` or `INFRAHUB_SYNC_BUILD_NETRC_FILE` refuses to start, and its message names
  the variable and not the value; the liveness reconciler ends a lost build job from the workers of the build pool,
  and a job that no build worker takes ends `adapter-build-not-taken`. FR-068c, FR-074
- [X] T209 [P] Test the Compose files in `tests/compose/`: the root `docker-compose.yml` and
  `development/docker-compose.yml` each hold a build worker service that runs the worker with `--role build` on the
  build pool; only that service has the index settings and the netrc secret; every worker has the proxy variables
  and the certificate mount; the worker that runs syncs has none of the three build settings. FR-068c, FR-080
- [X] T210 Route build jobs to the build worker until T208 passes: a build definition next to `SERVICE_DEFINITION`
  in `infrahub_sync/service/orchestration.py`, submitted by the build job code of the Sync API; the second
  deployment in `infrahub_sync/service/deploy.py`; the build pool in `infrahub_sync/service/bootstrap.py` (and in the
  bootstrap record if the record must name it); `--role` and the two admission rules in
  `infrahub_sync/service/worker.py`; the start check of a `sync` worker; the build pool in the liveness reconciler
  (`infrahub_sync/service/liveness.py`). FR-068c, FR-074
- [X] T211 Add the build worker service until T209 passes: `sync-build-worker` in the root `docker-compose.yml` and
  in `development/docker-compose.yml` (the `sync` profile), with the same image, the worker token, the certificate
  mount and the proxy variables as `sync-worker`, the scratch mounts that a build needs, `--role build` and the build
  pool; `tasks/dev.py` lists it with the services of the `sync` preset. Then T200 puts the build settings on it. Test:
  T209 and the tests of the presets in `tests/tasks/`. FR-068c
- [X] T212 Describe the build worker in the Kubernetes documentation (`docs/docs/kubernetes-deployment.mdx`): the
  build worker Deployment, the build pool, and the index settings and netrc Secret given to it only. The chart is in
  `opsmill/infrahub-helm`, outside this repository; the page states what the chart must add for it (a second worker
  Deployment with `--role build`, the value of the build pool, the netrc Secret), and the change of the chart is
  made in that repository. Test: `uv run invoke docs.docusaurus`, Vale on the page. FR-068c, FR-080

### Order of Phase 13

- T189 to T193 first, each failing before its implementation: T189 before T194, T190 before T195, T191 before T196,
  T192 before T197, T193 before T199.
- T194 and T195 before T196, so that a worker no longer needs the index values of the release route when T199
  removes them.
- T198 and T199 in one change, after T194 to T197. T200 after T194, T199 and T211.
- T208 before T210, T209 before T211; T210 before T211. T210 after T194, so that the build worker reads the
  settings that a `sync` worker refuses. T212 with T203.
- T201 before T202; T202 after T196 (`source_builds` in `GET /api/me`) and T199 (the regenerated types).
- T203 to T206 after the behavior they describe; T207 last, after T212.
- [P] tasks: T189 to T193, T201, T208 and T209 touch files of their own.

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1**: T001 to T005 come first. T005 can stop the work. T006 to T008 can start at once.
- **Phase 2**: in the order of its four parts. Declarations (T009 to T016) and the adapter file (T017 to
  T025) can run side by side; registration needs both; loading needs registration.
- **Phase 3 (US1)** and **Phase 5 (US3)** need Phase 2 only.
- **Phase 4 (US2)** needs Phase 2. T063 to T072 need T057 to T062. T073 to T076 need all of T063 to T072.
- **Phase 6 (US4)** needs Phase 2; T085 needs T052.
- **Phase 7 (US5)** needs T063 at least, and T087.
- **Phase 8** follows the phases whose behavior it documents.
- **Phase 11** needs phases 1 to 10. Its order is in its own section, "Order of Phase 11".
- **Phase 12** needs the routes of Phase 11 and T181. Its order is in "Order of Phase 12".
- **Phase 13** needs phases 11 and 12. Its order is in "Order of Phase 13".

### User Story Dependencies

- **US1** is independent of US2: it is proven with the test adapter.
- **US2** is independent of US1, but an upgraded alpha deployment needs the move of US1.
- **US3** is independent of US1 and US2.
- **US4** needs the move for T085 only.
- **US5** needs at least one adapter project from US2.

### Within Each User Story

Tests are written first and fail before the implementation. Store before service, service before client,
client before CLI.

### Parallel Opportunities

- T003 with T001 and T002; T006, T007, T008.
- T011, T018, T021, T023 with the implementation of the next module.
- T064, T067, T068, T070, T071 after T063 has set the pattern; T066 and T069 after T065.
- T094 to T099.

---

## Parallel Example: User Story 2

```text
After T063 (netbox) is merged:
  T064 nautobot   |  T067 prometheus  |  T068 aci  |  T070 slurpitsync  |  T071 msgraphsync
After T065 (genericrestapi) is merged:
  T066 peeringmanager  |  T069 webex
```

---

## Implementation Strategy

### MVP First

Phases 1 and 2, then Phase 3. At that point an administrator can register a newer version of the test
adapter and move configurations to it, and every maintained adapter still works from the package. Nothing
a user of a maintained adapter sees has changed, so the branch can be merged at each step.

### Incremental Delivery

1. Phase 1: the spike decides whether the IP Fabric adapter is in scope.
2. Phase 2, in four parts, each mergeable.
3. Phase 3 (US1) and Phase 5 (US3).
4. Phase 4 (US2): one adapter in each pull request, `netbox` first, then the removal of the fallback.
5. Phase 6 (US4) with Phase 4.
6. Phase 7 (US5), which can be accepted and released apart.
7. Phase 8.

### Parallel Team Strategy

One person on declarations (T009 to T016) and one on the adapter file (T017 to T025). After T063, the other
adapter moves are independent pull requests.

---

## Notes

- A task that names a line number names it at `feature/v3-develop` `d222c4d3`. Find the symbol when the line
  has moved.
- No task adds a column to an existing table.
- No task edits `CHANGELOG.md` or a version by hand.
- The web interface gets regenerated API types only (T038). A page for adapters is not in this plan.
- T005 and T087 need the product owner.
