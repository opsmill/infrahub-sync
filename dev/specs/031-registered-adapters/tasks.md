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
  *Removed on 2026-12-07: `adapters build` and `infrahub_sync/adapter_files/build.py` go with the build code (T248)*
- [X] T025 Test T024 in `tests/adapter_files/test_build.py` with the two versions of the test adapter of
      T007, and a session fixture `sample_adapter_files` in `tests/conftest.py` that later tests reuse. A
      second build of the same inputs gives the same SHA-256.
  Obsolete since 2026-11-30 (fourth session): T174 rewrites the test for the one build code
  *Removed on 2026-12-07: `tests/adapter_files/test_build.py` goes with the build code (T246)*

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
  *Removed on 2026-12-07: no adapter object is written to the object store (T222, FR-091)*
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

- [X] T039 Amend constitution principle III in `dev/constitution.md` (`:71-86`): an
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
  *Removed on 2026-12-07: the Sync image carries no adapter (T222, FR-004)*
- [X] T059 [US2] Add the bootstrap step in `infrahub_sync/service/bootstrap.py` (`_converge`, after the
      schema step `:394` and before the record `:409`): for each file under `/opt/infrahub-sync/adapters/`
      whose SHA-256 is in `image_adapters.json` and whose name and version has no row in any state, store the
      object and insert the row with origin `image` and the signature state `image`, or `opsmill` when a `.sig` file
      verifies. A file that is not listed is skipped with one log line (FR-031, FR-032, FR-032a).
  *Superseded on 2026-12-07 by T273: bootstrap registers the official adapter source and installs from the list of the Sync package*
- [X] T060 [P] [US2] Test T059 in `tests/service/test_bootstrap_adapters.py`: an empty database, a second
      start, a removed version that is not registered again, a file that is not listed, a file whose row
      exists with another checksum (skipped, logged), and no change to any configuration.
  *Superseded on 2026-12-07 by T271*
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

- [x] T094 [P] Rewrite `dev/guides/adding-an-adapter.md`,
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
      `dev/adr/README.md` and `dev/adr/README.md`.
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
  *Superseded on 2026-12-07 by T256 and T289: a disk volume replaces the memory-backed volumes*
- [x] T100 Run `uv run invoke docs.generate`, `uv run invoke docs.docusaurus`, `uv run rumdl check .`, the
      Vale check of CI, and every command of "Checks before a pull request" in quickstart.md.
      Run on 2026-11-26 at `cd7963cc5`: `docs.generate` changed nothing; `docs.docusaurus` built with no
      broken link; `rumdl check .`, `invoke format`, `invoke lint` and `ruff check .` are clean; the four
      `--help` commands run. Vale (local 3.20.0, CI pins 3.13.0) over `docs/` reports one error, in
      `dev/knowledge/orchestration-prefect.md` (`toc_max_heading_level`), a file this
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
  *Superseded on 2026-12-07 by T256: a disk volume replaces the tmpfs*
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
  *Superseded on 2026-12-07 by T240 and T241: a local manifest replaces the copy check of an adapter file*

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
  `dev/knowledge/orchestration-prefect.md`,
  `dev/knowledge/execution-surface.md`, the remote-run family of
  `dev/guidelines/testing-tiers.md`, and `AGENTS.md`. Correct only the statements that the
  decision makes false; step 2 removes the pages
  State on 2026-11-30: the reference page, the example and its request list, and the "Direct integration"
  section of `orchestration-prefect.md` open with a note that the flow is retired, and keep their text as
  the description of the flow before. The remote-run family and `PREFECT_API_URL` left `testing-tiers.md`.
  Single statements are corrected in `README.md`, `docs/docs/readme.mdx`, `sync-http-api.mdx`,
  `configuration-package.mdx`, `config.mdx`, the NetBox, Infrahub and local adapter pages, and eight pages
  under `dev/`. The site builds; `rumdl` reports nothing; Vale reports no new finding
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
  *Superseded on 2026-12-07 in part by T215: `activate_adapter_version` and its check form go*
- [X] T132 [US4] Add the automatic removal to T131: after each activation, keep the five versions installed or
  added most recently (by `registered_at`, the versions of a start included) and the active version, and remove the
  others, the oldest first, with `removed_by = sync:expiry` and the event `adapter.removed`. Test:
  `tests/product_store/test_adapter_kept_files.py` (seven installs; an active version older than five newer ones; a
  removed version installed again counts as recent). FR-058, US4 scenario 3
  *Removed on 2026-12-07: there are no kept files (T215, FR-058 removed)*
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
  *Superseded on 2026-12-07 in part by T215 and T217: the activation route and `POST /api/adapters/install/file` go*
- [X] T137 [US1] Add `install_adapter_file`, `activate_adapter`, `adapter_history` and the new list and show to
  `infrahub_sync/client/client.py` and its models; `adapters install --file`, `adapters activate`, `adapters history`,
  `adapters show NAME [VERSION]` and the list of one row for each adapter to `infrahub_sync/cli_adapters.py`; remove
  `adapters register`. Test: `tests/client/` and `tests/cli/` tests of the adapter commands; regenerate
  `docs/docs/reference/cli.mdx`. FR-016, FR-048
  *Superseded on 2026-12-07 in part by T215 and T218: `install_adapter_file`, `activate_adapter`, `adapters install
  --file` and `adapters activate` go*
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
  *Superseded on 2026-12-07 by T273: the migration of FR-032 replaces the start rule of record 0062*
- [X] T142 [US2] Remove `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST`: bootstrap reads only
  `/opt/infrahub-sync/image_adapters.json` (`infrahub_sync/service/settings.py`, `adapter_bootstrap.py`,
  `infrahub_sync/adapter_files/image.py`), the image build writes the list there only (`development/Dockerfile`),
  and `development/docker-compose.yml` no longer sets it. Test: `tests/service/test_bootstrap_adapters.py`,
  `tests/image/` and `tests/compose/` tests of the list. FR-032a, decision 4
  *Superseded on 2026-12-07 by T272: the list of maintained adapters in the Sync package replaces the image list*
- [X] T143 [US5] Refuse an install under a reserved name with `adapter-name-reserved`: `infrahub`, `genericrestapi`
  and the names of `/opt/infrahub-sync/image_adapters.json`, for a prebuilt file
  (`infrahub_sync/service/adapter_actions.py`); T151 and T155 apply the same check to a source archive and an
  adapter source. A prebuilt file never installs a reserved name; the one exception, an adapter source of the
  OpsMill repository at a release tag, is built in T163. Test: `tests/service/test_adapter_install.py`. FR-020,
  SC-016
  *Removed on 2026-12-07: the reserved names are removed (T217, FR-020 removed)*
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

- [X] T146 Write the change of principle III into the amendment of T158 (`dev/constitution.md`):
  `genericrestapi` MAY be part of the Sync package, as a base that other adapters build on, next to the Infrahub
  adapter. One amendment, version 2.1.0 to 2.2.0, with principle VI (third session of 2026-11-30). Test:
  `uv run rumdl check docs dev/adr`. FR-049b
  *Superseded on 2026-12-07 by constitution 3.0.0 and T282: `genericrestapi` leaves the Sync package (FR-100)*
- [X] T147 Move `genericrestapi` back into the Sync package: `adapters/genericrestapi/` to
  `infrahub_sync/adapters/genericrestapi.py` and `infrahub_sync/adapters/genericrestapi.adapter.json` (a declaration
  stored in the Sync package); a source that names it records and loads no adapter version; `adapters/webex/` and
  `adapters/peeringmanager/` import it from the Sync package and drop `infrahub-sync-genericrestapi` and
  `local-projects`; relock both projects; the image no longer carries its file. After T146 and T158. Test: the parity tests of
  `tests/adapters_parity/` for `genericrestapi`, `peeringmanager` and `webex`, the project tests of `webex` and
  `peeringmanager`, and `tests/configuration/test_declaration_parity.py`. FR-005, FR-022b, FR-076
  *Superseded on 2026-12-07 by T282: `genericrestapi` leaves the Sync package (FR-076)*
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
  *Removed on 2026-12-07: there are no build jobs (T247, FR-074 removed)*
- [X] T151 [US3] Implement `infrahub_sync/adapter_files/source_archive.py`: the rules of "The source archive"
  (`contracts/adapter-file.md`), the refusals at send (`adapter-source-invalid`, `adapter-source-lock-missing`,
  `adapter-source-local-path`, `adapter-source-installer-arguments`, `adapter-source-compiled-code`,
  `adapter-name-reserved`), and the packing
  of a project directory for the CLI. Test: `tests/adapter_files/test_source_archive.py`, one case for each refusal.
  FR-060, FR-066, FR-067, FR-075
  *Superseded on 2026-12-07 by T217 and T237: the upload and the packing go; `check_source` stays for the fetch*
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
  *Removed on 2026-12-07: there is no build process (T248); the marker test moves to the install on a worker (T240)*
- [X] T155 [US3] Implement the build job in the worker, `infrahub_sync/service/adapter_build_flow.py`: check first
  whether a flow run of the service deployment can carry a build job without a change to the admission rule
  (`infrahub_sync/service/worker.py`, research R25), and use a loop that takes `waiting` jobs if it cannot; then the
  read of the source, the download step, the build process, the reserved names of T143 (with the exception of T163
  for an adapter source), the storage of the file
  and the install through T131.
  Test: `tests/service/test_adapter_build_flow.py` (each state, each cause of "Build job causes", a lost worker).
  FR-062, FR-063, FR-067b, FR-074, FR-029
  *Removed on 2026-12-07: there are no build jobs (T247)*
- [X] T156 [US3] Add `POST /api/adapters/install/source` and `GET /api/adapter-builds/{build_job_id}`, with `--check`
  for a source archive (the declaration only, no build, `libraries_checked: false`) and
  `adapter-source-builds-disabled` when the package index setting is `none`
  (`infrahub_sync/service/adapter_routes.py`, `adapter_actions.py`, `adapter_models.py`). Test:
  `tests/service/test_adapter_install_source.py`. FR-055, FR-060, FR-062, FR-068
  *Removed on 2026-12-07: the source archive install goes (T217) and so does the build job route (T247)*
- [X] T157 [US3] Add `adapters install DIRECTORY` (packing, waiting, `--no-wait`) and `adapters build-status` to
  `infrahub_sync/cli_adapters.py`, and their client methods. Test: the CLI tests of the adapter commands, with the
  messages of `contracts/cli.md`. FR-060, FR-062, SC-010
  *Removed on 2026-12-07: `adapters install DIRECTORY` goes (T218) and so does `adapters build-status` (T248)*

### The package index setting and adapter sources (plan step 18)

- [X] T158 Amend constitution principles VI and III in one change, version 2.1.0 to 2.2.0
  (`dev/constitution.md`): the third exception of principle VI and the change of principle III of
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
  *Removed on 2026-12-07: the token of an adapter source never leaves the Sync API (T247, FR-069)*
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
  *Superseded on 2026-12-07 by T236 and T237: the install fetches in the request, with no job and no reserved name*

### A package index in the development stack (plan step 18a)

- [X] T177 Add the Compose profile `package-index` to `development/docker-compose.yml`: one service,
  `package-index`, from the `nginx` image named by its digest, serving `development/package-index/` (in
  `.gitignore`) read-only as a static simple index over HTTPS on the network of the stack and on
  `127.0.0.1:${PACKAGE_INDEX_PORT:-8443}`, with the certificate that T178 writes for the names `package-index` and
  `localhost`. Test: a test in `tests/compose/` that reads the file and checks the profile, the image digest, the
  read-only mount and that the port is published on the loopback address only. FR-083
  *Removed on 2026-12-07: the development stack has no package index of adapter packages (T287)*
- [X] T178 Add `invoke adapters.publish-local` to `tasks/adapters.py`: build the wheels of the maintained adapter
  packages with `uv build --wheel` and a fixed `SOURCE_DATE_EPOCH`; write `simple/index.html` and one page for each
  package with the SHA-256 of each file; create the development certificate authority and the certificate of the
  service when they are missing, and put the certificate authority where `INFRAHUB_SYNC_CA_CERTIFICATES` reads it.
  Safe to run again. Test: `tests/tasks/test_adapters_publish_local.py`: the generated simple index lists each
  package, each link carries the SHA-256 of its file, and a second run writes the same bytes. FR-077, FR-083
  *Removed on 2026-12-07: `invoke adapters.publish-local` goes (T284)*
- [X] T179 Change the presets of `tasks/dev.py`: `package-index` in `ALL_PROFILES`; a flag of the presets `preview`
  and `demo` that selects the profile; `dev.demo` and `dev.preview` run `adapters.publish-local`, and `dev.demo` adds
  `https://package-index/simple/` as an additional index through the Sync API when it is missing. The download step
  of T153 trusts the development certificate authority through `INFRAHUB_SYNC_CA_CERTIFICATES` (FR-073). Test: the tests of the presets
  in `tests/tasks/` (the profiles of each preset, `ALL_PROFILES`, and a second `dev.demo` that adds no second
  index). After T153, T159 and T178. FR-083
  *Superseded on 2026-12-07 by T287*
- [X] T180 Describe the profile, the task and the demo flow in the developer documentation of the development stack
  (`dev/guidelines/testing-tiers.md` and the page of the development stack), with how an author
  locks a project against `https://localhost:8443/simple/` with `SSL_CERT_FILE` set to
  `development/package-index/ca.pem`; add `adapters.publish-local` to "Invoke Tasks" of `AGENTS.md`. Operator pages
  are not changed. Test: `uv run invoke docs.docusaurus`, Vale on the changed pages, and
  `uv run rumdl check AGENTS.md`. FR-083
  *Superseded on 2026-12-07 by T287 and T290*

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
  *Removed on 2026-12-07: the adapters are released in `opsmill/infrahub-sync-adapters` and not published to PyPI (T284, FR-047)*
- [X] T165 Make the release notes of each Sync release name the maintained adapter versions of its image and the
  earlier versions that it no longer runs, and attach `provided_libraries.json` to the release (`RELEASING.md`, the
  release workflow). Test: `tests/test_workflow_contracts.py`. FR-006, decision K

### The decisions of 2026-11-29 that are not done (plan step 20)

- [X] T166 Make each adapter project declare `requires-python = ">=3.11,<3.14"` (`adapters/<name>/pyproject.toml`),
  and make `invoke adapters.lock` (`tasks/adapters.py`) hold each library that Sync provides at the version that Sync
  provides; lock the projects again. Test: `tests/test_provided_libraries.py` and a test of the task in `tests/tasks/`.
  FR-048a, decision 8
  *Removed on 2026-12-07: the adapter projects and `adapters.lock` leave this repository (T284)*
- [X] T167 Make a bare `pytest` run only the offline tests (a marker expression in `addopts` of `pyproject.toml`),
  and make the smoke tests skip when the container that publishes the API port belongs to another Compose project
  than the one that `invoke dev.smoke` names (`tests/dev_stack/`, `tasks/`). Test: `tests/test_unit_tier.py` and a
  test of the skip. FR-070, decision 6
- [X] T168 Update the labels of `AGENTS.md` and of `.github/copilot-instructions.md` (a link): `adapters install` and
  `adapters activate` need human approval; with `--check`, `list`, `show` and `history` they are safe;
  `adapters remove` needs human approval; `adapters sources create`, `set-token` and `delete` and
  `adapters package-index set`, `add-index` and `remove-index` need human approval; `adapters sources list` and
  `adapters package-index show` are safe (third and fifth sessions of 2026-11-30). Test: `uv run rumdl check AGENTS.md`. FR-071, decision 7
  *Superseded on 2026-12-07 by T290*

### Documentation and records (plan step 21)

- [X] T169 Write the public guide for adapter authors, `docs/docs/adapters/authoring-adapters.mdx`: the layout of a
  project, the provided libraries and `adapters.lock`, building from an archive or an adapter source, the build
  states and failures, `activate` and `--check`, extending a maintained adapter from PyPI under a new name, a prebuilt
  file with `adapters build` for a site with no network, and what the build refuses (compiled code of the adapter's
  own, `installer-arguments`, local paths), with the case of `ipfabricsync` (its source build needs the
  `urllib3-future` isolation index as an additional index of the package index setting; a project cannot name an
  index); link it from `dev/guides/adding-an-adapter.md`
  and the other developer guides. Test: `uv run invoke docs.docusaurus` with no broken link, and Vale on the page.
  FR-050, FR-078
  *Superseded on 2026-12-07 by T288: the author guide describes the install from Git*
- [X] T170 Update `docs/docs/adapters/managing-adapters.mdx` (install, activate, history, remove, adapter sources,
  package index and its additional indexes), the deployment pages (the addresses that a build reaches and that
  limiting the network is the job of the operator; `git` and `uv` in the image; the additional indexes, with the case
  of `ipfabricsync`: the version of the image runs with PyPI alone, and the isolation index is needed only to build
  it from source), the reference (`uv run invoke docs.generate`) and the upgrade notes.
  Test: `uv run invoke docs.docusaurus`, `uv run rumdl check .`, Vale on the changed pages. FR-050, FR-080,
  critique E10
  *Superseded on 2026-12-07 by T288 and T289*
- [X] T171 Bring records 0062 and 0063 and research R25 up to date with what T153, T155 and T162 found (the flags of
  `uv`, how a build job is dispatched, how `git` gets the token), and with the answers to the open questions. Test:
  `uv run rumdl check dev/adr`
- [ ] T172 Run quickstart.md scenarios 3 to 6 and 8 in a development stack of its own project name, and record the
  results in `quickstart-results.md`. SC-001, SC-010 to SC-016
  *Superseded on 2026-12-07 by T291*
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
  *Removed on 2026-12-07: `adapters build` and the image stage go (T248, T222)*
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
  *Removed on 2026-12-07: the install of a prebuilt file and the reserved names go (T217)*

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
  *Superseded on 2026-12-07 in part by T219: `frontend/src/domain/adapter-zip.test.ts` goes*
- [X] T183 Implement `frontend/src/domain/adapters.ts` (the name rule, the OpsMill address, the tag prefix, the
  origin of an adapter, the side column) and `frontend/src/domain/adapter-zip.ts` (the central directory and the
  declaration, with `DecompressionStream("deflate-raw")`), until T182 passes. FR-085 to FR-087, FR-090
  *Superseded on 2026-12-07 in part by T219: `frontend/src/domain/adapter-zip.ts` goes*
- [X] T184 Regenerate `frontend/src/api/types.generated.ts` from the OpenAPI document of `create_app` of this
  branch with no running stack, and add to `frontend/src/api/` the adapter types, the queries (every page of
  `GET /adapters`, `GET /adapter-sources` for an administrator only, `GET /adapter-builds/{id}` polled until `built`
  or `failed`), the requests (a raw `application/zip` body with `reason`, `check` and `allow_reserved_name` in the
  query and an `Idempotency-Key`; the JSON install from an adapter source; `POST /adapter-sources` outside the
  mutation cache, as a request that carries a secret) and the words of the adapter refusals. FR-084 to FR-089
  *Superseded on 2026-12-07 in part by T219 and T249: the `.zip` request and the build job query go*
- [X] T185 Test the page in `frontend/src/features/adapters/AdaptersPage.test.tsx` (jsdom, mocked fetch client):
  install from a source (check, then install, build followed to `built`); add a source, then its install opens;
  update a row with the tag filled in; a prebuilt file under a reserved name refused, then accepted with the option
  and a new key; `409 adapter-version-exists`; a failed build with its cause; configurations not valid listed;
  another account views no control and sends no request to `/adapter-sources`; a build job survives a change of
  side entry and a reload. FR-084 to FR-090, SC-017
  *Superseded on 2026-12-07 in part by T219 and T249: the cases of a `.zip`, a reserved name and a build job go*
- [X] T186 Build the page until T185 passes: the route `frontend/src/routes/adapters.tsx` (`source`, `entry` and
  `build` in the search), `frontend/src/features/adapters/`, the navigation entry "Adapters" between "Schedules"
  and "Credentials" in `frontend/src/routes/__root.tsx`, and `frontend/src/routeTree.gen.ts`. No import from
  `frontend/src/proto/`. FR-084 to FR-090
  *Superseded on 2026-12-07 in part by T249: `build` in the search of the route goes*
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
  *Superseded on 2026-12-07 by T238: the sync workers and the Sync API read the package index settings*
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
  *Removed on 2026-12-07: prebuilt-only mode goes (T216, FR-068a removed)*
- [X] T192 [P] Test the CLI in `tests/cli/test_adapters_command.py` and `tests/cli/test_client_commands.py`: with
  `source_builds: false`, `adapters install DIRECTORY` and `adapters install --source`, with and without `--check`,
  exit 1 with the code and the message of the refusal, and the mocked client receives only `GET /api/me` (no packing,
  no upload); `adapters install --file` does not read the setting; a refusal of the Sync API after a `true` answer is
  printed the same way; `whoami` prints `source_builds`; `adapters package-index` is an unknown command.
  FR-068a, FR-068b, SC-019
  *Removed on 2026-12-07: `source_builds` goes (T216, FR-068b removed)*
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
  *Superseded on 2026-12-07 by T239*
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
  *Removed on 2026-12-07: prebuilt-only mode goes (T217)*
- [X] T197 Refuse in the CLI before an upload (`infrahub_sync/cli_adapters.py`): read `GET /api/me` before packing
  a directory or sending an adapter source install; print `source_builds` in `whoami` (`infrahub_sync/cli.py`).
  Until T192 passes. FR-068a, FR-068b
  *Removed on 2026-12-07: there is no upload to refuse (T218)*
- [X] T198 Amend constitution principle VI, proposed version 2.2.1 to 2.3.0, in the same change as T199
  (`dev/constitution.md`), and write a new record under `dev/adr/` as the written proposal. The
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

  *Superseded on 2026-12-07 by constitution 3.0.0 and record 0067 (FR-100, done)*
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
  *Superseded on 2026-12-07 by T287: there is no build worker*
- [X] T201 [P] Test the Adapters page in prebuilt-only mode in `frontend/src/features/adapters/AdaptersPage.test.tsx`
  (mocked `GET /api/me` with `source_builds: false`): no "Install from <source>" and no "+ Add a source";
  `entry=add` shows "All adapters"; a source archive dropped is refused with "Building from source is turned off on
  this deployment" and no request; a prebuilt file is checked and installed as before; Update offers only the drop
  area, for an adapter of an adapter source and of the Sync image. FR-090a, SC-019
  *Removed on 2026-12-07: prebuilt-only mode goes (T219, FR-090a removed)*
- [X] T202 Build the page until T201 passes (`frontend/src/features/adapters/`, `frontend/src/domain/adapters.ts`),
  reading `source_builds` from the query of `GET /api/me` that the page already makes. FR-090a
  *Removed on 2026-12-07: prebuilt-only mode goes (T219)*
- [X] T203 Write the Compose and Kubernetes examples of FR-080 in `docs/docs/compose-deployment.mdx` and
  `docs/docs/kubernetes-deployment.mdx`: the build worker service and Deployment (FR-068c), the index settings and
  the netrc file as a Compose secret and as a Secret mounted as a file, given to the build worker only, the proxy variables with a `NO_PROXY` that names the Sync API, the object store, the
  orchestrator and the sources and destinations of syncs that are reached directly (a run inherits the worker's
  environment), the certificates (`INFRAHUB_SYNC_CA_CERTIFICATES` in Compose; a ConfigMap mounted at
  `INFRAHUB_SYNC_CA_DIRECTORY` in Kubernetes, with the OpenShift ConfigMap labelled
  `config.openshift.io/inject-trusted-cabundle`), `INFRAHUB_SYNC_SOURCE_BUILDS`, and a restart in place of an image
  rebuild. Test: `uv run invoke docs.docusaurus`, Vale on the changed pages. FR-080
  *Superseded on 2026-12-07 by T289: there is no build worker*
- [X] T204 Update the other pages and labels: `docs/docs/adapters/managing-adapters.mdx` (no package index setting;
  prebuilt-only mode), `docs/docs/adapters/authoring-adapters.mdx` and `docs/docs/adapters/ipfabric.mdx`
  (`INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` for `ipfabricsync`), `docs/docs/adapters/local-adapters.mdx`,
  `docs/docs/container-image.mdx`, `docs/docs/development-stack.mdx`, the developer pages that name the setting
  (`dev/knowledge/repository-tour.md`, `guides/adding-an-adapter.md`,
  `guides/testing-an-adapter.md`, `guidelines/testing-tiers.md`), the CLI and HTTP API references
  (`uv run invoke docs.generate`), and the `adapters package-index` labels of `AGENTS.md`, which go. Test:
  `uv run invoke docs.docusaurus`, `uv run rumdl check .`, Vale on the changed pages. FR-071, FR-078, FR-080
  *Superseded on 2026-12-07 by T288 to T290*
- [X] T205 Update `quickstart.md`: the test package index of the prerequisites, scenario 4, scenario 7 (prebuilt-only
  mode in place of `adapters package-index set --none`, with a check refused too), scenario 9 (the isolation index in
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`) and section 9 (the presets set the worker setting); add a scenario for a
  worker behind a proxy (SC-018). Test: `uv run rumdl check --no-exclude dev/specs/031-registered-adapters/quickstart.md`.
  SC-018, SC-019
  *Superseded on 2026-12-07 by T291*
- [X] T206 Update the news fragments of this branch: rewrite `changelog/+adapter-package-index.added.md` for the
  worker settings, the netrc file and the proxy; `changelog/+adapter-build-access-release.security.md` for the
  release of the token only; `changelog/+dev-stack-package-index.housekeeping.md` for the presets; add
  `changelog/+adapter-prebuilt-only-mode.added.md` for `INFRAHUB_SYNC_SOURCE_BUILDS` and `source_builds`.
  *Superseded on 2026-12-07 by T293*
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
  *Removed on 2026-12-07: there is no build worker (T246)*
- [X] T209 [P] Test the Compose files in `tests/compose/`: the root `docker-compose.yml` and
  `development/docker-compose.yml` each hold a build worker service that runs the worker with `--role build` on the
  build pool; only that service has the index settings and the netrc secret; every worker has the proxy variables
  and the certificate mount; the worker that runs syncs has none of the three build settings. FR-068c, FR-080
  *Removed on 2026-12-07: there is no build worker (T246)*
- [X] T210 Route build jobs to the build worker until T208 passes: a build definition next to `SERVICE_DEFINITION`
  in `infrahub_sync/service/orchestration.py`, submitted by the build job code of the Sync API; the second
  deployment in `infrahub_sync/service/deploy.py`; the build pool in `infrahub_sync/service/bootstrap.py` (and in the
  bootstrap record if the record must name it); `--role` and the two admission rules in
  `infrahub_sync/service/worker.py`; the start check of a `sync` worker; the build pool in the liveness reconciler
  (`infrahub_sync/service/liveness.py`). FR-068c, FR-074
  *Removed on 2026-12-07: there is no build worker (T247)*
- [X] T211 Add the build worker service until T209 passes: `sync-build-worker` in the root `docker-compose.yml` and
  in `development/docker-compose.yml` (the `sync` profile), with the same image, the worker token, the certificate
  mount and the proxy variables as `sync-worker`, the scratch mounts that a build needs, `--role build` and the build
  pool; `tasks/dev.py` lists it with the services of the `sync` preset. Then T200 puts the build settings on it. Test:
  T209 and the tests of the presets in `tests/tasks/`. FR-068c
  *Removed on 2026-12-07: there is no build worker (T248)*
- [X] T212 Describe the build worker in the Kubernetes documentation (`docs/docs/kubernetes-deployment.mdx`): the
  build worker Deployment, the build pool, and the index settings and netrc Secret given to it only. The chart is in
  `opsmill/infrahub-helm`, outside this repository; the page states what the chart must add for it (a second worker
  Deployment with `--role build`, the value of the build pool, the netrc Secret), and the change of the chart is
  made in that repository. Test: `uv run invoke docs.docusaurus`, Vale on the page. FR-068c, FR-080
  *Superseded on 2026-12-07 by T289: there is no build worker*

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

## Phase 14: adapters installed from Git, with no build worker and no adapter file (2026-12-07)

**Goal**: an administrator installs an adapter version from an adapter source; the Sync API fetches the source from
Git during the install request and stores it in PostgreSQL; each sync worker installs the locked wheels itself,
writes a manifest and pre-heats every active version; the build worker, the adapter file, activation, the kept
files, the reserved names and the image adapters are removed ([spec.md](spec.md), sessions of 2026-12-05 and
2026-12-07; [plan.md](plan.md), steps 23 to 33; records 0067 to 0070; research R27 to R33).

The steps, their order and their reasons are in plan.md, "Order of implementation". The requirement status of each
FR and SC is in [requirements-map-2026-12-07.md](requirements-map-2026-12-07.md). Line references are to the head of
`feat/git-only-adapter-alpha` on 2026-12-07. Each change that touches code ends with the checks of "Path
Conventions" and carries a news fragment (T293).

A task "Decide ... with the product owner" stands where the spec, the plan, data-model.md or `contracts/` say that a
fact is not known. It comes before the task that needs the answer. Each answer is recorded in `spec.md` (a new
clarification session), `data-model.md` and the contract that names the point, in the same change as the answer.

Tasks of earlier phases that this phase removes or replaces carry a line "Superseded on 2026-12-07" or "Removed on
2026-12-07". Their boxes stay as they were.

*Decisions of the product owner on 2026-12-08* ([spec.md](spec.md), session of 2026-12-08;
[overnight-2026-12-07.md](overnight-2026-12-07.md), "Decisions of 2026-12-08"):

- `adapters remove` stays for a version that is not active (T261).
- The reason of an install, a check or a removal is optional (`01bec54b4`, `97847ae35`, `a243b278e`). No task of
  this phase names it. `adapter_history.reason` accepts `NULL` with no migration: a database created by an earlier
  build of this branch must be created again, or altered with
  `ALTER TABLE adapter_history ALTER COLUMN reason DROP NOT NULL`.
- Pull request #465 carries all the work of this phase, and the adapter projects leave this repository with it (T284,
  T282 in part).
- An install matches a wheel link whose file name is percent-encoded (`bfd0bb7ec`). No task of this phase names it.
- Open on 2026-12-08: T274 (the CI check of the list), T282 (the Infrahub adapter stays in
  `infrahub_sync/adapters/infrahub.py`) and T291. Blocked
  until the interface of the Infrahub module is decided: T276, T277, T278, T280, T281 and T283.
  *Changed on 2026-12-08:* T276 and T278 are decided, and T280 and T281 are done for any destination outside Sync;
  the Infrahub adapter stays in the Sync package.

**Independent test**: in a development stack, an administrator installs the NetBox adapter from a Git repository at
a tag; each sync worker has the version ready before the first plan; the plan runs with no build worker, no adapter
file and no object in S3; a second install of an earlier tag makes that version active.

### The spike, before step 26

- [X] T213 Measure the time of a first install of `msgraphsync` through a proxy (plan.md, "Spike still open";
  spec.md, Open Questions). Write a throw-away script under the scratch directory of the session (not in the
  repository) that runs `prepare_directory` (`infrahub_sync/adapter_files/git_runtime.py:87`) for `msgraphsync` with
  an empty `uv` cache, through a local HTTP proxy that accepts `CONNECT` (as `tests/adapter_files/connect_proxy.py`
  does), against the public Python Package Index, on `linux/amd64` and on `linux/arm64` if a computer of that type is
  available. The script refuses an unknown argument. Record in a new section "R34. Time of a first install of
  `msgraphsync`" of `research.md` and in `quickstart-results.md`: the time of the install, the time of a second
  install with the `uv` cache kept, the size of the directory, and the time of `directory_digest` (line 53) over
  the installed directory, which a run computes before each import (plan.md, "Technical Context"). No product code
  changes. SC-008, FR-027, FR-030, FR-094

**Checkpoint**: the time that an install by a run adds, and the time of the digest on each run, are recorded in R34
and `quickstart-results.md`. SC-008 sets 1 second for loading a version that the pre-heat installed.

### Remove activation and the kept files (plan step 23)

- [X] T214 [P] Change the tests first, each failing before T215:
    - remove `tests/service/test_adapter_activate_route.py` and `tests/product_store/test_adapter_kept_files.py`;
    - `tests/product_store/test_adapter_installs.py`: the version installed most recently is active, also when its
      number is lower; an install of the same name, version and checksum makes it active again; no automatic
      removal after an install;
    - `tests/service/test_adapter_history_route.py` and `tests/service/test_adapter_events.py`: no `activate` action
      and no `adapter_activation` receipt kind;
    - `tests/service/test_failure_cause.py`, `tests/service/test_health_adapters.py` and
      `tests/cli/test_schedule_commands.py`: the repair list, the health check and the hints of `schedules show`
      name `adapters install` and not `adapters activate`;
    - `tests/cli/test_adapters_command.py` and `tests/client/test_adapters.py`: `adapters activate` is an unknown
      command, and the client has no `activate_adapter`;
    - `frontend/src/features/adapters/AdaptersPage.test.tsx`: no control activates an earlier version.

  FR-014, FR-017, FR-026c, FR-051, FR-056 (removed), FR-058 (removed)
- [X] T215 Remove activation and the kept files until T214 passes: the route
  `POST /api/adapters/{name}/activate` (`infrahub_sync/service/adapter_routes.py:334`) with its action and models
  (`adapter_actions.py`, `adapter_models.py`); `activate_adapter_version` and the automatic removal of kept files
  (`infrahub_sync/product_store/adapter_installs.py`); the `activate` action and the receipt kind
  `adapter_activation` (`infrahub_sync/product_store/store.py`); `activate_adapter`
  (`infrahub_sync/client/client.py`, `models.py`); `adapters activate` (`infrahub_sync/cli_adapters.py`); the
  activation in the repair list of `infrahub_sync/service/failure_cause.py`, in
  `infrahub_sync/service/adapter_health.py:13-14` and in the hints of `infrahub_sync/cli.py`; the activation
  control of `frontend/src/features/adapters/AdaptersPage.tsx`; regenerate `frontend/src/api/types.generated.ts`.
  FR-014, FR-017, FR-026c, FR-051, FR-056 (removed), FR-057, FR-058 (removed), FR-099

**Checkpoint**: the active version of each adapter is the version installed most recently, and no route, command or
page activates a version.

### Remove prebuilt and uploaded installs and the reserved names (plan step 24)

- [X] T216 [P] Change the tests first, each failing before T217 to T219:
    - remove `tests/service/test_adapter_install_source.py` and `tests/service/test_adapter_source_builds_setting.py`;
    - `tests/service/test_adapter_install.py`: `POST /api/adapters/install/file` answers `404`, and the shared
      refusals move to the install from an adapter source;
    - `tests/service/test_adapter_install_adapter_source.py`: no case of a reserved name, of
      `allow_reserved_name` or of `INFRAHUB_SYNC_SOURCE_BUILDS`;
    - `tests/adapter_files/test_source_archive.py`: only `check_source` and `AdapterSource`, with no packing and no
      upload;
    - `tests/product_store/test_adapter_installs.py` and `tests/product_store/test_adapter_versions.py`, on SQLite
      and on PostgreSQL: no `reserved_name_override` column and no `archive` or `file` source kind;
    - `tests/cli/test_adapters_command.py`: `adapters install --file`, `adapters install DIRECTORY` and
      `--allow-reserved-name` are refused by the CLI; `tests/cli/test_client_commands.py`: `whoami` prints no
      `source_builds`;
    - `tests/compose/test_compose_contract.py`: the root `docker-compose.yml` sets no
      `INFRAHUB_SYNC_SOURCE_BUILDS` and no `INFRAHUB_SYNC_PREBUILT_INSTALLS`.

  FR-020 (removed), FR-060 (removed), FR-063 (removed), FR-068a (removed), FR-068b (removed), FR-099
- [X] T217 Remove the installs of a prebuilt file and of an uploaded source archive, and the reserved names, in the
  Sync API until T216 passes: `POST /api/adapters/install/file` and `POST /api/adapters/install/source`
  (`infrahub_sync/service/adapter_routes.py`, `adapter_actions.py`, `adapter_models.py`);
  `INFRAHUB_SYNC_SOURCE_BUILDS` (`infrahub_sync/service/settings.py`, `adapter_actions.py:39-40`,
  `credential_actions.py`) and `source_builds` of `GET /api/me` (`infrahub_sync/service/app.py`);
  `INFRAHUB_SYNC_PREBUILT_INSTALLS` and `prebuilt_installs`; the reserved names and `OPSMILL_REPOSITORY`
  (`infrahub_sync/service/adapter_checks.py:54`); `reserved_name_override` and the source kinds `archive` and `file`
  (`infrahub_sync/product_store/store.py`, `adapter_installs.py`, `adapter_versions.py`); the packing and the upload
  of a source archive (`infrahub_sync/adapter_files/source_archive.py`, keeping `AdapterSource` and `check_source`);
  the two variables in `docker-compose.yml:290-291`. After this task, an install names an adapter source only and
  still runs as a build job. FR-020 (removed), FR-060 (removed), FR-063 (removed), FR-068a (removed), FR-068b
  (removed), FR-099
- [X] T218 Remove the same installs from the client and the CLI until T216 passes: `install_adapter_file`, the
  source archive install and `source_builds`, `prebuilt_installs` (`infrahub_sync/client/client.py`,
  `infrahub_sync/client/models.py:875-876`); `adapters install --file`, `adapters install DIRECTORY`,
  `--allow-reserved-name` and the read of `GET /api/me` before an upload (`infrahub_sync/cli_adapters.py`); the
  `source_builds` line of `whoami` (`infrahub_sync/cli.py`). FR-048, FR-060 (removed), FR-068b (removed)
- [X] T219 Remove the `.zip` panel and prebuilt-only mode from the Adapters page:
  `frontend/src/features/adapters/ZipParts.tsx`, `frontend/src/domain/adapter-zip.ts` and
  `frontend/src/domain/adapter-zip.test.ts`; the upload requests of `frontend/src/api/actions.ts:347,357`; the reserved
  name choice and the read of `source_builds` in `frontend/src/features/adapters/AdaptersPage.tsx` and
  `frontend/src/domain/adapters.ts`; regenerate `frontend/src/api/types.generated.ts`. Test:
  `frontend/src/features/adapters/AdaptersPage.test.tsx` and `frontend/src/domain/adapters.test.ts` (no drop area, no
  `.zip` refusal, no prebuilt-only text). FR-085, FR-086 (removed), FR-089 (removed), FR-090a (removed), SC-017

**Checkpoint**: an install names an adapter source only. It still runs as a build job until step 26.

### Remove what is left of the image adapters (plan step 25)

- [X] T220 Decide with the product owner whether `configs convert --adapter-file` goes, or reads a declaration from
  an adapter directory (`contracts/cli.md`, "Changes to existing commands"), and which of
  `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES`, `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`,
  `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` and `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` stay (`contracts/cli.md`,
  "Settings of the Sync API and the sync workers in the Git-only model"). T222 needs the answers, because
  `archive.py` reads that file and the limits describe an adapter file and its unpacked copy. FR-099
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* `configs convert --adapter-file` is removed, because adapter files no longer exist (decision 2).
  *Recorded on 2026-12-07 (chunk 4):* `contracts/cli.md` says so. The limits half was not decided:
  `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` goes because its only reader went with the cache of adapter files; the
  other three limits stay while the build job and the directory check read them.
- [X] T221 [P] Change the tests first, each failing before T222 and T223:
    - remove `tests/image/test_image_adapter_files.py` and `tests/adapter_files/test_image.py`;
    - `tests/service/test_bootstrap_adapters.py` and `tests/product_store/test_adapter_start.py`: bootstrap reads no
      image list and installs nothing from the image; no `image` origin;
    - `tests/service/test_health_adapters.py`: no newer image version is reported;
    - `tests/compose/test_configuration_free_startup.py`: a new stack registers no image adapter;
    - `tests/demo/test_wheel_assets.py`: the check of `image_adapters.json` goes;
    - `tests/adapter_files/test_loading.py`, `tests/adapter_files/test_unpacked_copy.py`,
      `tests/adapter_files/test_archive.py` and `tests/service/test_failure_cause.py`: the file path of loading,
      the copy check of an adapter file and the causes of an adapter file go;
    - `frontend/src/domain/adapters.test.ts`: the side column has no entry for the Sync image.

  FR-032, FR-034, FR-084, FR-099
- [X] T222 Remove the image adapters and the adapter file path until T221 passes:
    - `infrahub_sync/adapter_files/image.py`; the empty list that the runtime stage writes
      (`development/Dockerfile:177-178`); the start rule of record 0062
      (`infrahub_sync/service/adapter_bootstrap.py:272`); the `image` origin (`infrahub_sync/product_store/store.py`,
      `adapter_versions.py`); the newer image versions (`infrahub_sync/service/adapter_health.py:80`); the names of
      image adapters (`infrahub_sync/adapter_files/names.py`);
    - the file path of `infrahub_sync/adapter_files/loading.py`: `_verified_file`, `_unpacked`, `_read_cached`,
      `_write_cached`, `_evict`, `_private_unpack`, `_copy_for_run`; the copy check of
      `infrahub_sync/adapter_files/unpacked_copies.py` (`make_copy`, `copy_mismatch` and the functions they use); the
      zip code of `infrahub_sync/adapter_files/archive.py`, keeping `ArchiveView`, `ArchiveLimits`, `DIST_INFO_SUFFIX`,
      `AdapterFileError`, `carried_distribution` and `check_member_names`, which `git_runtime.py` imports;
    - `put_adapter_file`, `read_adapter_file` and `delete_adapter_file` (`infrahub_sync/product_store/store.py`,
      `infrahub_sync/service/storage.py`); the causes `adapter-platform-mismatch`, `adapter-file-unavailable`,
      `adapter-checksum-mismatch`, `adapter-file-too-large`, `adapter-file-unreadable` and
      `adapter-entry-outside-file` (`infrahub_sync/service/failure_cause.py`);
    - `configs convert --adapter-file` as T220 decides (`infrahub_sync/cli.py`);
    - the adapter file limits that T220 removes (`infrahub_sync/service/settings.py`), with their cases in
      `tests/service/test_settings_adapters.py`.

  The plan names these file path parts under "Reduced" with no step; they go here because after steps 24 and 25 no
  version is an adapter file. FR-030b, FR-032, FR-034, FR-099
  *Done on 2026-12-07 (chunk 4) except one item, which waits for blocked T284:* the empty list of
  `development/Dockerfile` stays, because `.github/workflows/ci-docker-image.yml` and `workflow-publish.yml` copy
  it out of the image for the release notes; no Sync code reads it. The `/opt/infrahub-sync/adapters` directory is
  removed. `invoke adapters.build-all` and the release tooling keep their code in `tasks/image_adapters.py` until
  T284. Deviations: `adapter-checksum-mismatch` stays, because T230 decided to reuse it for a directory that differs
  from its install (a recovered directory that differs is refused with it); the checks that gave the five other
  causes stay and fail the loading step with no cause code (FR-030f): `AdapterPlatformError`,
  `AdapterDirectoryUnavailableError`, `AdapterEntryOutsideDirectoryError`. `check_adapter_file` stays for
  `tests/adapter_files/test_worker_build.py` until the build of adapter files goes (step 27).
  *Done on 2026-12-08 (chunk B, with T284):* the empty list of `development/Dockerfile` is removed, with the steps of
  `ci-docker-image.yml` and `workflow-publish.yml` that copied it out and attached it, `tasks/image_adapters.py` and
  `invoke release.adapter-notes-section`.
- [X] T223 Remove the Sync image from the side column of the Adapters page (`frontend/src/domain/adapters.ts`,
  `frontend/src/features/adapters/`) until T221 passes. FR-084, FR-085

**Checkpoint**: the Sync image carries no adapter list and no adapter file is read anywhere. The Infrahub adapter is
still part of the Sync package, so a new deployment still runs plans.

### Add the fetch by the Sync API, the stored source and the install on a worker (plan step 26)

The member rule of `lock.py` is not ready (dependency of step 32), so this step is tested with one lock for each
project (spec.md, Dependencies).

- [X] T224 Give `sync-api` a disk volume of its own that allows execution, of the same kind as the volume of
  `sync-worker`, for its installed Infrahub adapter, in `docker-compose.yml`, `development/docker-compose.yml` and
  `infrahub_sync/testcontainers/docker-compose.yml` (plan.md, step 26: a default, to confirm during implementation;
  T277). The Sync API installs the Infrahub adapter there from step 32. Test: `tests/compose/test_compose_contract.py`.
  FR-030a, FR-092
  *Recorded on 2026-12-07 (chunk 5):* `sync-api` has the tmpfs of `sync-worker` that allows execution,
  `/var/lib/infrahub-sync-unpack` with `exec,size=512m`, in the three Compose files. A tmpfs, not a disk volume,
  because the volume of `sync-worker` is still a tmpfs and no Sync service may mount a volume
  (`test_a_sync_service_mounts_nothing_at_all`); T256 moves both to a disk volume. `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`
  is not set on `sync-api`: step 32 sets it with the install of the Infrahub adapter. Tests:
  `test_a_sync_service_runs_read_only_over_the_image_declared_scratch`,
  `test_only_the_worker_and_the_sync_api_have_a_mount_that_allows_loading_compiled_code` and
  `test_the_sync_api_of_the_development_stack_has_the_exec_mount_of_the_worker`.
- [X] T225 Decide with the product owner the name, the default and the cause code of the size limit of a stored
  source. The alpha has `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, 16 MiB, for a source archive
  (`infrahub_sync/adapter_files/source_archive.py:99`). FR-091
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* Reuse the code and the setting that `source_archive.py:99` already has for this limit (`INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, 16 MiB).
  *Recorded on 2026-12-07 (chunk 5):* `adapter_sources_stored.pack_source` refuses a source over the limit with
  `adapter-source-too-large` before anything is stored; the limit applies to the bytes of the stored source and is an
  argument with the default `SOURCE_ARCHIVE_MAX_BYTES`, so the product store reads no environment variable. Recorded
  in data-model.md, "The stored source", and `contracts/http-api.md`, the install route.
- [X] T226 Decide with the product owner where a deployment with a SQLite product store keeps the stored source. The
  plan proposes the same table in the SQLite store (plan.md, "Technical Context"). FR-091
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* A SQLite product store keeps the stored source in the same table.
  *Recorded on 2026-12-07 (chunk 5):* `adapter_version_sources` is part of the one `_SCHEMA` text of SQLite and
  PostgreSQL. Recorded in data-model.md, "The stored source".
- [X] T227 Decide with the product owner the names of what this step adds to the product store and the HTTP API:
  the table and columns of the stored source; the columns of `adapter_versions` for the adapter source, the address,
  the tag or commit of the request, the directory, the commit SHA and the lock SHA-256; whether `run_adapter_uses`
  keeps `sha256` next to the commit SHA and the lock SHA-256; the values of `origin`; whether `action` keeps `start`
  and `source_kind` stays; the event detail keys and the JSON field names (data-model.md; `contracts/http-api.md`).
  FR-013, FR-016, FR-023, FR-057
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The implementer chooses the names and records them in data-model.md: a table `adapter_version_sources`; columns of `adapter_versions` for the source name, the address, the requested reference, the directory, the commit SHA and the lock SHA-256; `run_adapter_uses` keeps `sha256` (the checksum of the stored source) and gains the commit SHA and the lock SHA-256.
  *Recorded on 2026-12-07 (chunk 5):* data-model.md and `contracts/http-api.md` hold the names. The table is
  `adapter_version_sources` (`adapter_name`, `adapter_version`, `sha256`, `size_bytes`, `content` as base64 text,
  `stored_at`). `adapter_versions` gains `adapter_source_name`, `adapter_source_address`, `git_reference`,
  `directory`, `git_commit` and `lock_sha256`, the names of the removed build job columns. `run_adapter_uses` keeps
  `sha256` and gains `git_commit` and `lock_sha256`, nullable until T245 writes them. The JSON fields are
  `adapter_source`, `address`, `reference`, `directory`, `commit` and `lock_sha256`, the keys of the `source` of a
  history entry (T237 and T245 add them). The decision did not cover `origin`, `action` and `source_kind`. The
  narrowest choice keeps each as it is: the check of `origin` accepts `api` only, `action` keeps `install` and
  `start`, and `source_kind` keeps `adapter-source` as its only value. No event detail key changes.
- [X] T228 Decide with the product owner the names of the package index settings that the sync workers and the Sync
  API read: the setting of the additional indexes (the alpha has `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`), the
  netrc setting, the default of `INFRAHUB_SYNC_RUNTIME_INDEX_URL`, whether the directory of installed versions keeps
  `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, and how a sync worker reads the index of `urllib3-future` that the lock of
  `ipfabricsync` names (data-model.md, "What the sync workers and the Sync API read from their environment").
  FR-030a, FR-066, FR-068, FR-082
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The alpha names stay: `INFRAHUB_SYNC_RUNTIME_INDEX_URL` (empty means PyPI) and `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`. The new `INFRAHUB_SYNC_RUNTIME_NETRC_FILE` names the netrc file. `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` stays. `ipfabricsync` reaches the `urllib3-future` index through the additional indexes, and the documentation names that index.
  *Recorded on 2026-12-07 (chunk 5):* recorded in data-model.md, "What the sync workers and the Sync API read from
  their environment" and "The installed directory and its manifest". No code reads `INFRAHUB_SYNC_RUNTIME_NETRC_FILE`
  yet: T239 adds it.
- [X] T229 Decide with the product owner the name of an installed directory and the format of the manifest and of
  the digest. The plan proposes the adapter name, the version and the checksum of the stored source; the handoff
  proposed the set of wheel hashes of one adapter (plan.md, "Kept and changed"; data-model.md, "The installed
  directory and its manifest"). FR-030c
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* A directory is named `<name>/<version>/<sha256 of the stored source>`. The manifest is JSON with a format number and the digest of `directory_digest` from the alpha.
  *Recorded on 2026-12-07 (chunk 5):* data-model.md, "The installed directory and its manifest", records
  `<name>/<version>/<sha256 of the stored source>` and `{"format": 1, "digest": "…"}`. T241 implements them.
- [X] T230 Decide with the product owner what a run does after it finds a directory that does not match its
  manifest, and the cause codes of that case, of a failed install by a run (an index that cannot be reached, a wheel
  whose hash differs from the lock), and of `adapter-version-removed` after the expiry task (`contracts/http-api.md`,
  "Run refusals at start"). `adapter-library-missing` stays as the fourth library case (decided on 2026-12-07,
  research R33). FR-027, FR-030c, FR-065
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* A directory that does not match its manifest is installed again only when no other stage leases it; otherwise the run is refused. Existing codes are reused: `adapter-checksum-mismatch` for the mismatch, and `adapter-version-removed` after the expiry task. A new code is added only where no existing code carries the meaning, after a grep.
  *Recorded on 2026-12-07 (chunk 5):* `contracts/http-api.md`, "Run refusals at start": `adapter-checksum-mismatch`
  and `adapter-version-removed` stay with their new meaning, and a failed install by a run reuses
  `adapter-package-index-unavailable`, `adapter-library-hash-mismatch` and `adapter-library-no-wheel` of
  `worker_download.py`. No new code. Recorded in data-model.md, "The installed directory and its manifest". T243
  implements them.
- [X] T231 Decide with the product owner whether `adapters install --check` stays, and whether it fetches the whole
  source and runs every check of FR-015 (spec.md, Open Questions; `contracts/cli.md`; `contracts/web-interface.md`,
  "Check"); and whether the check of an adapter file for content that would run or be imported without the adapter
  asking for it, or for a file that no carried library and no part of the adapter accounts for, applies to an
  installed directory (spec.md, FR-015). T236 and T240 need the answers. FR-015, FR-055
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* `adapters install --check` stays. It fetches the source and runs every check of FR-015, and stores nothing. The checks of the content of a file (no `.pth` file, no entry point of the adapter group) apply to the installed directory.
  *Recorded on 2026-12-07 (chunk 5):* recorded in `contracts/http-api.md`, the install route, and in data-model.md,
  `adapter_history` and "The installed directory and its manifest". T236 and T240 implement it.
- [X] T232 [P] Test the stored source in a new `tests/product_store/test_adapter_sources_stored.py`, on SQLite and on
  PostgreSQL: the source row, the version row and the history entry are written in one transaction or not at all; the
  SHA-256 of the row is `adapter_versions.sha256`; a source over the size limit of T225 is refused and stores nothing;
  an install of the same name, version and checksum stores the source again when it was removed; another checksum is
  refused with `409 adapter-version-exists`; the row holds no token and no wheel. Change
  `tests/product_store/test_contract.py`, `tests/product_store/test_adapter_versions.py` and
  `tests/product_store/test_adapter_installs.py` for the redefined tables. FR-013, FR-014, FR-091
  *Recorded on 2026-12-07 (chunk 5):* `tests/product_store/test_adapter_sources_stored.py` runs on `local`,
  `postgresql-emulated` and `postgresql`. `test_adapter_versions.py`, `test_adapter_installs.py`,
  `test_adapter_removal.py`, `test_configuration_adapters.py` and `tests/product_store/sample_adapters.py` follow the
  redefined tables. `test_contract.py` needed no change. `test_adapter_versions.py` adds the refusal of a database
  whose `adapter_versions` still holds the columns of the adapter file.
- [X] T233 Add the stored source (new `infrahub_sync/product_store/adapter_sources_stored.py`) and redefine the
  tables of record 0067 in `_SCHEMA` of `infrahub_sync/product_store/store.py`, with the names of T227: the stored
  source table; `adapter_versions` without `size_bytes`, `python_tag` and `platform`, and with the facts of FR-013;
  `adapter_history` without the removed source kinds; `run_adapter_uses` with the commit SHA and the lock SHA-256.
  The tables are new on this branch, so they are redefined with no migration; a development stack needs empty
  volumes. Until T232 passes. FR-013, FR-023, FR-091
  *Recorded on 2026-12-07 (chunk 5):* `adapter_sources_stored.py` packs a source as sorted, length-prefixed paths
  and contents, with no compression, and refuses a wheel and a source over the limit. `install_adapter_version`
  takes `stored_source` and `max_source_bytes`. It refuses a source whose SHA-256 is not the checksum of the
  version, and stores the source after the version row in the same transaction. A version whose source was removed
  gets it again. `read_stored_source` reads it back. `_COLUMNS_ADDED_SINCE_AN_EARLIER_BUILD` and
  `_COLUMNS_REMOVED_SINCE_AN_EARLIER_BUILD` refuse a development database with the earlier shape.
  `size_bytes`, `python_tag` and `platform` left the version answer, the client, `adapters show` and the generated
  types of the web interface.

  Consequence until T241 and T243: `adapter_versions.sha256` is now the checksum of the stored source, while
  `loading.py` still compares it with the digest of the installed directory. A run of a version installed from this
  commit on therefore ends with `adapter-checksum-mismatch`, and the build flow stores the source that its job read.

  `loading.py` changed in four places that read the removed fields:
    - the copy budget is the unpacked limit: each new directory reserves the whole limit, so with the default
      `copies_max_bytes` every unused directory is removed before a new one is made, and the `.bytes` record of a
      directory states the limit. Nothing is refused (`_evict_copies` removes what it can). T241 and T243 replace
      it with the size of the manifest;
    - the log line no longer has `size_bytes`;
    - `_fits_this_process` and `_require_loadable_mount` read `python_tag` and `platform` from the stored
      declaration, pure by default.

  `register_adapter_version` still writes a version row with no source; no shipped code calls it outside the
  store.
- [X] T234 [P] Test the read of wheel metadata in a new `tests/adapter_files/test_wheel_metadata.py`, with the local
  index of `tests/adapter_files/package_index.py`: an index that serves the PEP 658 metadata file; a mirror that does
  not, where the wheel is downloaded and read as data and not kept; a metadata file that does not match the hash that
  the index gives for it; a downloaded wheel that does not match the hash of the lock; a locked file that is missing
  for `linux/arm64`, refused with the library and the processor type; an index that cannot be reached, refused with
  nothing stored and no change of the active version; the requirements of each library stored with its version and
  read by `version_causes` (`infrahub_sync/service/adapter_health.py:87`) for the four library cases of FR-015,
  `adapter-library-missing` included; no marker file of `tests/fixtures/adapter_projects/marker/` after the read.
  FR-015, FR-027, FR-064, FR-065, FR-101
  *Recorded on 2026-12-07 (chunk 5):* `tests/adapter_files/test_wheel_metadata.py`. `package_index.py` serves the
  PEP 658 metadata file only when a test asks for it (`add(..., metadata=True)`), with `data-core-metadata` or
  `data-dist-info-metadata`, so the pages of the other tests are unchanged. The test of an index that cannot be
  reached checks the refusal of the read. The install request that would store nothing does not exist before T237.
- [X] T235 Read the metadata of each locked wheel during the install (decided on 2026-12-07, research R33): for each
  library of the lock, for `linux/amd64` and `linux/arm64` at the Python version of the image, read the PEP 658
  metadata file from the index and check it against the hash that the index gives for that file, or download the
  wheel when a mirror does not serve that file and check it against the hash of the lock; store the requirements
  of each library with its version in `adapter_versions.libraries`; keep no wheel. In a new module of
  `infrahub_sync/adapter_files/` (the plan names no module) and in
  `stored_libraries` (`infrahub_sync/adapter_files/libraries.py:408`), which builds the ranges from this metadata in
  place of installed wheels. The Sync API reads the package index settings of T239 from this step. Until T234
  passes. FR-015, FR-027, FR-064, FR-065, FR-068, FR-101
  *Recorded on 2026-12-07 (chunk 5):* new `infrahub_sync/adapter_files/wheel_metadata.py`, `read_locked_libraries`.
  It reads each wheel of the lock for both targets of `image_targets`, from the PEP 658 file or from the wheel in
  memory, and writes no file. The JSON text comes from the new `stored_libraries_of`, so `version_causes` reads it
  unchanged. `stored_libraries(view)` stays for the build flow until T247. The adapter project is an entry, with the
  `requires-dist` of the lock. Two refusals reuse the codes of `worker_download.py`, `adapter-library-no-wheel` with
  the processor type and `adapter-package-index-unavailable`. One code is new: `adapter-library-metadata-unreadable`,
  for a metadata file that cannot be read or names another library, because no existing code carries that meaning.
  The reader takes the indexes, the certificate bundle and the proxy variables as arguments and reads no environment
  variable. T239 reads the settings and T237 calls the reader during the install request.
- [X] T236 [P] Test the install from an adapter source in the request, in
  `tests/service/test_adapter_install_adapter_source.py` (rewritten), with the local repository of
  `tests/adapter_files/git_server.py` and the local index: the answer comes from the request with no build job and no
  claim; the request names an adapter source, a tag or a full commit, and a required directory; each refusal of FR-015,
  FR-075 and FR-101 stores no source, no version and no history entry; the token is in the environment of the `git`
  process of the Sync API only and in no answer, log line or event (FR-069); no marker file after the fetch; `--check`
  as T231 decides; one lock for each project. Change `tests/cli/test_adapters_command.py` and
  `tests/client/test_adapters.py` for `adapters install --source NAME --ref REFERENCE --directory PATH` with no wait for
  a build. FR-013, FR-015, FR-055, FR-061, FR-062, FR-064, FR-067, FR-069, FR-075, FR-101, SC-010, SC-013
  *Recorded on 2026-12-07 (chunk 6):* `tests/service/test_adapter_install_adapter_source.py` is rewritten: 27
  cases plus the run case of T241. The Sync API reads `INFRAHUB_SYNC_RUNTIME_INDEX_URL` and `SSL_CERT_FILE` of the
  test when it starts. The client and the CLI tests follow `--directory` required and no `--no-wait`.
  `tests/test_stored_credential_marker.py` and `tests/service/test_account_presentation.py` follow the install with
  no build job.
- [X] T237 Fetch and store the source in the install request until T236 passes: the `git` reader
  (`infrahub_sync/adapter_files/git_source.py`, `git_references.py`) reads the tree at the commit below the
  directory, the root `pyproject.toml` and `uv.lock`, and the workspace members that the adapter uses; the checks of
  the declaration, the lock (`infrahub_sync/adapter_files/lock.py`) and the libraries run as data; the stored
  source, the version row, the history entry and the event are written in one transaction
  (`infrahub_sync/product_store/adapter_installs.py`), in `infrahub_sync/service/adapter_actions.py`,
  `adapter_routes.py` and `adapter_models.py`; the CLI and the client wait for no build
  (`infrahub_sync/cli_adapters.py`, `infrahub_sync/client/client.py`). No job is created. FR-013, FR-015, FR-021,
  FR-057, FR-061, FR-062, FR-064, FR-067, FR-075, FR-091
  *Recorded on 2026-12-07 (chunk 6):* new `infrahub_sync/service/adapter_source_install.py` (`fetch_and_check`) reads
  the tree, runs `check_source`, the Sync versions, the module names (new `source_module_findings` in
  `libraries.py`), packs the stored source under `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, calls
  `read_locked_libraries` with the settings of T239, and checks the stored libraries for both processor types.
  `AdapterActions.install_adapter_source` writes everything through `install_adapter_version` with the configured
  `max_source_bytes`. Status codes: recorded in `contracts/http-api.md`. The Sync API gets the cipher of stored
  credentials for the token. `register_adapter_version` of the store still writes a row with no source; no shipped
  code calls it. The web interface still expects a build job until T249.
- [X] T238 [P] Test the package index settings of the sync workers and of the Sync API in
  `tests/service/test_settings_adapters.py`: the names of T228; a list of additional indexes in order; an address that
  is not HTTPS or that holds a user, a password, a query or a fragment is refused with a message that names the
  variable and not the value; a netrc file that does not exist or cannot be read; the proxy variables and the
  certificates pass to `uv` on the worker and to `git` and the metadata read in the Sync API, and nothing else of the
  environment (`tests/adapter_files/test_worker_download.py`, `tests/adapter_files/test_git_source.py`). Move the
  cases of `tests/service/test_adapter_build_settings.py` that still hold. FR-066, FR-068, FR-073, FR-073a, SC-018
  *Recorded on 2026-12-07 (chunk 6):* cases added to `tests/service/test_settings_adapters.py`; the parsing cases of
  `test_adapter_build_settings.py` are copied for the runtime names, which stays until T246. The environment of `uv`
  and `git` is covered by the existing cases of `test_worker_download.py` and `test_git_source.py`.
- [X] T239 Read the package index settings on each sync worker and in the Sync API until T238 passes
  (`infrahub_sync/service/settings.py`, `infrahub_sync/adapter_files/build_network.py`):
  `INFRAHUB_SYNC_RUNTIME_INDEX_URL` with its own setting in place of the mapping onto the build settings
  (`infrahub_sync/service/git_adapter_runtime.py:47-52`), the additional indexes and the netrc file of T228, the proxy
  variables and the certificates. The build settings stay until T247. FR-066, FR-068, FR-073, FR-073a
  *Recorded on 2026-12-07 (chunk 6):* `runtime_package_indexes`, `RuntimeNetwork` and `runtime_network` in
  `settings.py`; `validate_settings` reads them, so the Sync API does not start with a value it refuses.
  `git_adapter_runtime.py` is removed (T241) with its mapping onto the build settings.
- [X] T239a Pass the package index settings of T228, the optional netrc file as a secret, and the proxy variables to
  `sync-worker` and `sync-api` in `docker-compose.yml`, `development/docker-compose.yml` and
  `infrahub_sync/testcontainers/docker-compose.yml`. Test: `tests/compose/test_compose_contract.py` (both services
  have the settings, and the netrc secret is mounted in those two services only). FR-068, FR-073a
  *Recorded on 2026-12-07 (chunk 6):* the secret is `runtime-netrc`, from
  `INFRAHUB_SYNC_RUNTIME_NETRC_SECRET_FILE` (default `/dev/null`), mounted at `/run/secrets/runtime-netrc` on
  `sync-api` and `sync-worker`. Both services get the index settings and the six proxy variables.
  `docs/docs/compose-deployment.mdx` documents the three variables. `tests/compose/test_build_worker.py` accepts the
  new secret on the two services.
- [X] T240 [P] Test the install on a worker and the manifest in a new `tests/adapter_files/test_manifest.py` and in
  `tests/adapter_files/test_unpacked_copy.py`: the worker reads the stored source and refuses it when its SHA-256
  differs; `prepare_directory` builds in a scratch location; the manifest and the directory are published by atomic
  rename; a stopped install leaves no published directory; `verify` of `acquire_git_directory` reads the manifest; the
  declaration of the directory holds the `python_tag` and `platform` of the worker and the version row holds neither;
  the name of the directory as T229 decides. Move the marker test of SC-012 from
  `tests/adapter_files/test_worker_build.py` to the install on a worker, with `tests/fixtures/adapter_projects/marker/`.
  FR-030, FR-030c, FR-064, FR-065, SC-005, SC-012
  *Recorded on 2026-12-07 (chunk 6):* `tests/adapter_files/test_manifest.py` (new) and
  `tests/adapter_files/test_installed_directories.py`, which is the test file of `unpacked_copies.py`
  (`test_unpacked_copy.py` does not exist). The SC-012 case runs the install on a worker in `test_manifest.py`; the
  case of `test_worker_build.py` stays until T246 removes that file.
- [X] T241 Install a version on a worker from the stored source until T240 passes: `prepare_directory`
  (`infrahub_sync/adapter_files/git_runtime.py:87`) takes its input from the stored source in place of
  `read_run_git_source` (`infrahub_sync/service/git_adapter_runtime.py:36`), writes `python_tag` and `platform` into the
  declaration of the directory only (line 130), and its digest goes into the manifest (new
  `infrahub_sync/adapter_files/manifest.py`); `acquire_git_directory`
  (`infrahub_sync/adapter_files/unpacked_copies.py:220`) verifies against the manifest; `download_libraries`
  (`infrahub_sync/adapter_files/worker_download.py`) keeps `--require-hashes` and `--only-binary :all:` and uses the
  `uv` cache of `cache_directory` (line 283); `_adapter_members` (`infrahub_sync/adapter_files/worker_build.py:327`) and
  `runtime_members` (line 358) move next to the download step; `infrahub_sync/service/git_adapter_runtime.py` is
  replaced. FR-030, FR-030c, FR-064, FR-065, FR-067
  *Recorded on 2026-12-07 (chunk 6):* new `infrahub_sync/adapter_files/manifest.py` and
  `infrahub_sync/service/worker_install.py` (`install_version`, `stored_source_installer`).
  `AdapterLoadSettings.install` replaces `recover_git`. `acquire_git_directory` returns an `AcquiredDirectory`. The
  members functions moved to `worker_download.py` with `BuildProcessError`. The install runs `check_libraries` on the
  installed directory (T231); a finding fails the loading step with no cause code (`InstalledContentRefusedError`).
  `git_adapter_runtime.py` is removed.
- [X] T242 [P] Test the run check in `tests/adapter_files/test_loading.py` and
  `tests/service/test_flow_adapter_loading.py`: a run checks the four library cases of FR-015 against the requirements
  stored at the install, and computes the digest of its directory and compares it with the manifest before the import;
  `_git_directory` no longer compares with `version.sha256`; a run whose version is not installed on its worker installs
  it from the stored source and the index; a difference and a failed install end the run with the causes of T230; the
  log line of loading names the install, the digest check and the import. FR-027, FR-030, FR-030b, FR-030c
  *Recorded on 2026-12-07 (chunk 6):* in `test_loading.py`, the cases of a recovered directory are replaced by the
  cases of T230. The red tests that pinned `…/git/<sha256>` or one step set for both runs now pin the name of T229
  and the `install` step and `ready` field of FR-030b.
- [X] T243 Check the directory of a run against its manifest until T242 passes: `_git_directory`
  (`infrahub_sync/adapter_files/loading.py:530`) without the comparison of line 537 and with the directory name of
  T229 in place of line 560; the causes of T230 in `infrahub_sync/service/failure_cause.py`; the log line of loading
  (FR-030b) in `loading.py` and `infrahub_sync/service/flow.py`. FR-027, FR-030, FR-030b, FR-030c, FR-030d
  *Recorded on 2026-12-07 (chunk 6):* the log line has `ready` and `install_seconds`, which is left out of
  `verify_seconds`. `size_bytes` is gone. `flow.py` writes no log line of loading, so it only passes the installer.
  `failure_cause.py` has a text for each of the three codes of the download step.
- [X] T244 Remove the route that a run of the alpha calls to have the Sync API fetch its source again:
  `POST /worker/runs/{run_id}/adapter-source` (`infrahub_sync/service/credential_routes.py:197`),
  `credential_actions.py:635` and `read_run_git_source` (`infrahub_sync/service/credential_client.py:299`). Test:
  `tests/service/test_credential_routes.py`, `tests/service/test_credential_client.py` and
  `tests/service/test_worker_route_boundary.py` (the path answers `404`, and no run path reaches Git). FR-030, FR-069,
  FR-099
  *Recorded on 2026-12-07 (chunk 6):* `RunGitSource` and `RunGitSourceRequest` of `adapter_access_models.py` are
  removed too. `test_http_api.py` follows the removed path.
- [X] T245 Record the commit SHA and the SHA-256 of the lock for each adapter that a run loads, with the names of
  T227: `infrahub_sync/product_store/run_adapter_uses.py`, `infrahub_sync/service/flow.py`, `RunResource`
  (`infrahub_sync/service/service.py`), `infrahub_sync/client/models.py` and `runs show` (`infrahub_sync/cli.py`).
  Test: `tests/product_store/test_adapter_versions.py`, `tests/service/test_flow_adapter_loading.py` and
  `tests/cli/test_client_commands.py`. FR-023, SC-004
  *Recorded on 2026-12-07 (chunk 6):* the loading step writes `version.git_commit` and `version.lock_sha256`;
  `RunAdapterResource` gains `commit` and `lock_sha256`. `test_http_api.py` checks them in the run answer.

**Checkpoint**: an install from an adapter source runs in the request with no build job; each worker installs from
the stored source and checks a manifest; no run reaches Git; the build job path has no caller.

### Remove the build worker (plan step 27)

- [X] T246 [P] Change the tests first, each failing before T247 to T249:
    - remove `tests/compose/test_build_worker.py`, `tests/service/test_build_worker_routing.py`,
      `tests/product_store/test_adapter_builds.py`, `tests/service/test_adapter_build_flow.py`,
      `tests/service/test_adapter_build_release.py`, `tests/service/test_adapter_build_settings.py`,
      `tests/adapter_files/test_build.py` and `tests/adapter_files/test_worker_build.py` (after T240 moved the cases
      that hold);
    - `tests/compose/test_compose_contract.py` and `tests/dev_stack/test_dev_tasks.py`: no `sync-build-worker`, no
      build pool and no build settings in any Compose file or preset;
    - `tests/service/test_service_worker_admission.py` and `tests/service/test_service_worker.py`: the worker has no
      `--role`, and a worker with a former build setting in its environment starts;
    - `tests/service/test_settings.py`: `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`, `INFRAHUB_SYNC_BUILD_WORK_POOL`,
      `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and `INFRAHUB_SYNC_BUILD_NETRC_FILE`
      are not read;
    - `tests/service/test_worker_route_boundary.py`: `/worker/adapter-builds/{id}/credentials` answers `404`;
    - `tests/image/test_build_proxy.py`: the proxy test of the image tier runs against the `uv` and `git` of the
      sync worker and the Sync API.

  FR-045, FR-046, FR-068c, FR-074, FR-081 and FR-088 (removed), FR-069, FR-099
  *Done on 2026-12-07 (chunk 7) except one item, which waits for blocked T284:* `tests/adapter_files/test_build.py`
  and `tests/adapter_files/test_worker_build.py` stay, because `infrahub_sync/adapter_files/build.py` and the build
  process of `worker_build.py` stay for `tasks/image_adapters.py`, `tasks/adapters.py`, `tests/adapters_parity/` and
  the fixture `sample_adapter_files` until T284. `check_adapter_file` stays with its one reader,
  `test_worker_build.py`. The other six files are removed and the other tests are changed.
  *Done on 2026-12-08 (chunk B, with T284):* `tests/adapter_files/test_build.py` and
  `tests/adapter_files/test_worker_build.py` are removed; `marker_library_wheel` moves to
  `tests/adapter_files/package_index.py`. The fixture `sample_adapter_files` stays, because the loading tests
  (`tests/adapter_files/test_loading.py`, `tests/service/test_flow_adapter_loading.py`) test the loading step and
  not the build: it now assembles each file from the fixture project with `project_adapter_file`
  (`tests/adapter_files/archives.py`), with no build. `tests/cli/test_adapters_command.py` tests that `adapters build`
  is an unknown command.
- [X] T247 Remove the build worker from the service until T246 passes:
    - `infrahub_sync/service/adapter_build_flow.py`, `infrahub_sync/product_store/adapter_builds.py`, the tables of
      build jobs and `build_release_claims` (`infrahub_sync/product_store/store.py`), and `build_job_id` of the
      history;
    - the build work pool in `infrahub_sync/service/orchestration.py`, `deploy.py`, `bootstrap.py` and
      `liveness.py`; the roles and `build_settings_refusal` of `infrahub_sync/service/worker.py:548`;
    - the build settings of `infrahub_sync/service/settings.py`, after moving `PUBLIC_PACKAGE_INDEX` out of
      `infrahub_sync/adapter_files/build.py` (`settings.py:71` imports it);
    - the build events `adapter.build_failed` and `adapter.build_access_released`
      (`infrahub_sync/service/events.py`) and the build causes (`infrahub_sync/service/failure_cause.py`);
    - `GET /api/adapter-builds/{id}` (`infrahub_sync/service/adapter_routes.py`) and the route that released the
      token to a build job (`infrahub_sync/service/credential_routes.py:213`, `credential_client.py:247`).

  FR-045, FR-046, FR-068c, FR-074 and FR-081 (removed), FR-069, FR-099, principle VI
  *Done on 2026-12-07 (chunk 7):* `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES` goes with its last reader, the build flow;
  `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` and `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` stay, read by the install on the
  Sync API (`process_adapter_settings`) and on each worker (`flow.py`, `_adapter_load_settings`). A database whose
  `adapter_history` still has `build_job_id` is refused at start-up; the tables of build jobs are no longer created.
  The refusal `409 adapter-source-in-use` now names only the versions that use the source for their Git recovery.
- [X] T248 Remove the build code and its commands until T246 passes: `infrahub_sync/adapter_files/build.py` with
  `adapters build`, the build process of `infrahub_sync/adapter_files/worker_build.py`, and `adapters build-status`
  (`infrahub_sync/cli_adapters.py`, `infrahub_sync/client/client.py`); the service `sync-build-worker` in
  `docker-compose.yml:413`, `development/docker-compose.yml:382` and `infrahub_sync/testcontainers/docker-compose.yml`,
  and in the services of the `sync` preset of `tasks/dev.py`. FR-045, FR-046, FR-068c (removed), FR-099
  *Done on 2026-12-07 (chunk 7) except one item, which waits for blocked T284:* `adapters build`, `adapters
  build-status`, `get_adapter_build`, the service `sync-build-worker`, its secret `build-netrc` and `dev.build-worker`
  are removed. `infrahub_sync/adapter_files/build.py` and the build process of `worker_build.py` stay for the release
  tooling and the tests that T284 removes. `PUBLIC_PACKAGE_INDEX` moves to `build_network.py`.
  *Changed on 2026-12-08 (final fixes):* `adapters build` stays until T284, because the CI job `adapters` calls it.
  *Done on 2026-12-08 (chunk B, with T284):* `infrahub_sync/adapter_files/build.py`,
  `infrahub_sync/adapter_files/worker_build.py`, `adapters build` and `check_adapter_file` are removed.
  `build_network.py` stays, because `git_source.py`, `wheel_metadata.py`, `worker_download.py` and the settings read
  it. No archive-limit setting goes: `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`, `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS`
  and `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` are still read by the install and by each worker.
- [X] T249 Remove the build job panel of the Adapters page: `frontend/src/features/adapters/BuildPanel.tsx`, the
  build query and request (`frontend/src/api/queries.ts:557`, `frontend/src/api/actions.ts:382`), and `build` in the
  search of `frontend/src/routes/adapters.tsx` and `frontend/src/features/adapters/search.ts`; regenerate
  `frontend/src/api/types.generated.ts`. Test: `frontend/src/features/adapters/AdaptersPage.test.tsx` (an install
  answers with the version, with no build to follow). FR-085, FR-088 (removed)
  *Done on 2026-12-07 (chunk 7):* the answer of a check or an install shows in a new panel,
  `frontend/src/features/adapters/AnswerPanel.tsx`. `types.generated.ts` is generated again from the OpenAPI document
  of the served application; the directory of the project is then required, so the install form asks for it.

**Checkpoint**: the token of an adapter source never leaves the Sync API (FR-069, principle VI);
`rg -n "adapter_build|build_job|sync-build-worker|role build" infrahub_sync tests frontend/src` finds only text that
says that they are removed.

### Add the pre-heat and the readiness (plan step 28)

- [X] T250 Decide with the product owner the name of the notification channel and what the notification carries.
  The plan proposes that it carries nothing that the worker trusts, and that the worker reads the active versions
  from the product store (research R29, "Not known"; data-model.md, `adapter_active_versions`). FR-094
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The channel is `infrahub_sync_adapters`. The notification carries only the adapter name, and the worker reads the active versions from the product store.
  *Recorded on 2026-12-07 (chunk 8):* applied. `ADAPTERS_CHANNEL = "infrahub_sync_adapters"`
  (`infrahub_sync/product_store/adapter_installs.py`); the install transaction calls `pg_notify` with the adapter name on
  PostgreSQL only. Recorded in `data-model.md` (`adapter_active_versions`).
- [X] T251 Decide with the product owner where each worker records its readiness, how a worker is identified, when
  the record of a worker that no longer runs is removed, whether the Sync API records its readiness in the same
  place, and the field and column names of the readiness counts and the last pre-heat error in `GET /api/health`,
  `GET /api/adapters/{name}` and `adapters show`. The plan proposes a table of the product store (data-model.md,
  "Worker readiness"; `contracts/cli.md`). FR-016, FR-034a, FR-095
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* A table `adapter_worker_readiness`, keyed by the host name and the start time of the worker. The pre-heat thread refreshes the row every 60 seconds, and rows older than 180 seconds are removed. The Sync API writes a row of its own. The alive-file loop never writes it, because it must call no other service.
  *Recorded on 2026-12-07 (chunk 8):* applied. Table `adapter_worker_readiness` (`host_name`, `started_at`, `role`,
  `ready_versions`, `last_error_code`, `last_error_adapter`, `last_error_version`, `last_error_at`, `refreshed_at`),
  in `data-model.md`. Names chosen where the decision named none: `ready_workers` on the active version and on each
  version of the adapter routes; `workers_reporting`, `workers_with_preheat_error`, `ready` and `preheat_errors` in
  the `adapters` check, a pre-heat error making it `degraded` (`contracts/http-api.md`); `ready on <n> workers` in
  `adapters list` and `adapters show`, and the field `ready_workers` (`contracts/cli.md`). The `sync-api` row is
  written from T281, which makes the Sync API pre-heat; until then no row of the Sync API exists.
- [X] T252 Decide with the product owner the text and the layout of the readiness and of a pending install on the
  Adapters page (`contracts/web-interface.md`). FR-084, FR-095, FR-097
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The build and zip panels are removed, and the new fields are shown in the existing layout only. No new layout is designed.
  *Recorded on 2026-12-07 (chunk 8):* applied in `contracts/web-interface.md`: the readiness is one more part of
  the line that holds the count of configurations, "ready on <n> sync workers". The pending install is shown in the
  same line by the step that stores it (T267).
- [X] T253 [P] Test the pre-heat in a new `tests/service/test_adapter_preheat.py`: the worker reads every active
  version at its start; a notification starts a pre-heat; a reconnection reads every active version again; with
  SQLite, the worker reads them at its start only; a pre-heat that fails does not stop the worker and is recorded as
  its last error; the pre-heat runs outside the event loop, and the alive file of `run_with_alive_file` keeps its
  timer (`tests/service/test_worker_alive.py`); a run whose version is not ready installs it itself. Add a new
  `tests/integration/test_adapter_preheat_postgresql.py`, marked opt-in, for `NOTIFY` in the install transaction,
  `LISTEN` and a reconnection against PostgreSQL. Test also, in `tests/adapter_files/test_manifest.py`, that a worker
  that installs a version, by pre-heat or for a run, reads the `METADATA` of the installed wheels and compares the
  requirements with those that the Sync API stored, and that a difference refuses the version on that worker and is
  recorded as a pre-heat error. FR-030, FR-094, FR-095, FR-102, SC-020
  *Recorded on 2026-12-07 (chunk 8):* `tests/service/test_adapter_preheat.py`, the opt-in
  `tests/integration/test_adapter_preheat_postgresql.py` (added to `invoke tests.tests-product-store-postgresql`), and
  the comparison of the installed `METADATA` in `tests/adapter_files/test_manifest.py`. Seen red before T254. The
  PostgreSQL test was not run here: no server.
- [X] T254 Add the pre-heat until T253 passes: `NOTIFY` in the install transaction
  (`infrahub_sync/product_store/adapter_installs.py`) with the channel of T250; a new
  `infrahub_sync/service/adapter_preheat.py` with one `LISTEN` connection through `psycopg`, in a thread or a child
  process, which installs each active version through T241; its start in `infrahub_sync/service/worker.py`, beside
  `run_with_alive_file` (line 626), so that `run_in_process_group` (`infrahub_sync/adapter_files/process_group.py:68`)
  never blocks the alive file; the comparison of the `METADATA` of the installed wheels with the stored requirements
  in the install on a worker (`infrahub_sync/adapter_files/git_runtime.py`, T241), whose difference refuses the
  version on that worker and is recorded as a pre-heat error. FR-094, FR-095, FR-102
  *Recorded on 2026-12-07 (chunk 8):* `infrahub_sync/service/adapter_preheat.py` (a daemon thread with one
  `LISTEN` connection), started in `worker.main` beside `run_with_alive_file`. The install is the one of a run
  (`loading.preheat_version`), which closes its lease at once. The comparison is
  `git_runtime.check_installed_requirements`: each installed library must be stored with its version, and its
  `Requires-Dist` entries must be within the stored ones, which are the union of both processor types; the
  `*.dist-info` that Sync writes for the project of the adapter is not compared. A difference raises
  `adapter-library-metadata-mismatch`. A run that finds it fails as an ordinary failure; the pre-heat of the same
  active version records it as the last error. The last error is cleared when a pass ends with no error, or when a
  refresh finds its version ready (a run installed it). Without `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` the pre-heat installs
  nothing.
- [X] T255 Record and show the readiness until T253 passes, as T251 decides: the record of each worker
  (`infrahub_sync/product_store/store.py` and a statement module); the count of workers that have each version
  ready and the last pre-heat error in `infrahub_sync/service/health.py`, `infrahub_sync/service/adapter_health.py`,
  `infrahub_sync/service/adapter_routes.py` and `adapter_models.py`; `adapters show` (`infrahub_sync/cli_adapters.py`)
  and the client models. Test: `tests/service/test_health.py`, `tests/service/test_health_adapters.py`,
  `tests/cli/test_adapters_command.py`. FR-016, FR-034a, FR-095
  *Recorded on 2026-12-07 (chunk 8):* the readiness rows are read in `adapter_health.py`, `adapter_actions.py`
  and the models; `adapters list` and `adapters show` print them. `health.py` needed no change beyond the answer
  without sign-in (`app.py`), which drops the two new lists.
- [X] T256 Give each sync worker one disk volume that allows the execution of compiled libraries, for the installed
  directories and the `uv` cache, in place of the tmpfs of 512 MiB (`docker-compose.yml:385`), in
  `docker-compose.yml`, `development/docker-compose.yml` and `infrahub_sync/testcontainers/docker-compose.yml`, with
  the setting name of T228; move the `uv` cache from `/var/lib/infrahub-sync/adapters/uv`
  (`infrahub_sync/adapter_files/loading.py:165`) onto the volume. Test: `tests/compose/test_compose_contract.py` and
  `tests/compose/test_compose_minimum.py`, with the check of FR-030a that the directory allows loading compiled code
  (`adapter-unpack-dir-noexec`). FR-030a
  *Recorded on 2026-12-07 (chunk 8):* the sync workers mount the named volume `sync-worker-adapters` at
  `/var/lib/infrahub-sync-unpack` in the three Compose files; `sync-api` keeps its tmpfs. The image creates the
  directory owned by the runtime user (`development/Dockerfile`), so Docker gives a new volume that owner. With the
  setting set, the `uv` cache is `<unpack directory>/uv` (`worker_install.adapter_load_settings`). The size of the
  tmpfs (512 MiB) goes with it, but the bound on the installed directories stays: an install still removes unused
  directories until the total fits `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` (256 MiB by default), so a pre-heat of
  several large active versions can remove another active version that no run leases. T258 to T260 decide this.
  Not checked against a running daemon here.
- [X] T257 Show the readiness and a pending install on the Adapters page as T252 decides
  (`frontend/src/features/adapters/`, `frontend/src/api/`). Test:
  `frontend/src/features/adapters/AdaptersPage.test.tsx`. FR-084, FR-095, FR-097
  *Recorded on 2026-12-07 (chunk 8):* partial. The Adapters page shows "ready on <n> sync workers" in the line
  of the configurations, as T252 decides. No pending install is shown: the API has no field for it until T267
  decides how it is stored. Left open for that part.
  *Recorded on 2026-12-07 (chunk 11):* done. After the readiness, the same line shows "pending migration to
  <version>: <cause>" or "pending install of <version>: <cause>" from `pending_install` of the adapter (T267), with
  no new layout. A pending install of an adapter with no version has no row on the page: the API lists only adapters
  that have a version, and the health check shows it. Test: `AdaptersPage.test.tsx`, "AdaptersPage, readiness".

**Checkpoint**: an install reaches every sync worker through a notification; each worker records what it has
ready; a restart that keeps the volume finds its versions ready.

### Add the eviction on the workers (plan step 29)

- [X] T258 Decide with the product owner whether a limit on the size of the volume of installed versions stays, and
  whether the `uv` cache is pruned. The handoff proposed to prune what no active version uses ("Cleanup")
  (plan.md, step 29; data-model.md; `contracts/cli.md`). FR-030a, FR-030c
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` stays, and no active version is removed to meet it. Before `uv cache prune` is used, the implementer checks what it removes. If it leaves unused wheels, no pruner is written, and the task says so.
  *Recorded on 2026-12-07 (chunk 9):* `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` stays as the limit on the unpacked
  size of one version: the check of an installed directory (`worker_install.adapter_load_settings`) and the Sync API
  (`adapter_actions.py`) read it. It no longer bounds the total of the installed directories, which the size eviction
  read through `AdapterLoadSettings.copies_max_bytes`; that field, the `max_bytes` argument of
  `acquire_git_directory`, the `<sha256>.bytes` file and `manifest.directory_size` are removed with their last
  reader. `uv cache prune` (uv 0.12.9, on the development host, not in the image) was run on a cache that held a wheel
  whose install target was deleted: it answered "No unused entries found" and kept the wheel. No pruner is written,
  and the `uv` cache is not pruned. Recorded in `data-model.md` and `contracts/cli.md`.
- [X] T259 [P] Test the eviction in `tests/adapter_files/test_unpacked_copy.py` and
  `tests/service/test_adapter_preheat.py`: the pre-heat removes the directory of a version that is no longer active
  and that no stage leases; it keeps a leased directory and every active version; it removes what a stopped install
  left in the scratch location; the `uv` cache as T258 decides. FR-030c
  *Recorded on 2026-12-07 (chunk 9):* `tests/adapter_files/test_unpacked_copy.py` does not exist; the tests of
  `unpacked_copies` are in `tests/adapter_files/test_installed_directories.py`, so the tests are there. A test in
  `tests/service/test_adapter_preheat.py` keeps two active versions, each within the limit and together above it,
  installed and ready after a pass and a refresh. No test for the `uv` cache, which T258 leaves unpruned.
- [X] T260 Replace the eviction by size (`_evict_copies`, `infrahub_sync/adapter_files/unpacked_copies.py:320`) by
  the rule of FR-030c, and call it and `sweep_private_directories` (line 147) from the pre-heat
  (`infrahub_sync/service/adapter_preheat.py`), until T259 passes. FR-030c
  *Recorded on 2026-12-07 (chunk 9):* `sweep_private_directories` was removed by T222; its part is in
  `_evict_copies`, now `_remove_leftovers`. `unpacked_copies.remove_inactive_directories` removes, under the
  exclusive `<sha256>.use` lock taken without waiting, each directory whose `(name, version)` is not active, and what
  a stopped install left; it keeps the lock files. `loading.remove_inactive_versions` calls it, and the pre-heat calls
  that after each pass and on each 60-second refresh (`AdapterPreheat.refresh`), with the active versions read again.
  The refresh installs nothing. An install now removes only what a stopped process left. A process with no pre-heat
  (the Sync API until FR-092 is built) removes no installed directory.

**Checkpoint**: no worker removes an active or leased version, and a worker keeps no directory of a version that is
no longer active.

### Add the removal of stored sources (plan step 30)

- [X] T261 Decide with the product owner whether `adapters remove` and `DELETE /api/adapters/{name}/versions/{version}`
  stay, with a removal by an administrator, its refusal of the active version and the events `adapter.removed` and
  `adapter.removal_refused`, and what `state`, `removed_by` and `removed_at` of `adapter_versions` then describe
  (spec.md, Open Questions; data-model.md, "Removal of a version"). The handoff of 2026-12-05 proposed to remove the
  command; no answer confirms it. FR-042, FR-043, FR-048, FR-071
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* `adapters remove` and `DELETE /api/adapters/{name}/versions/{version}` are removed: decision 7 removes going back to a kept version, and the cleanup is automatic.
  *Recorded on 2026-12-07 (chunk 10):* the command, the route, the client method `remove_adapter_version`, the
  store method of the same name, `AdapterVersionActiveError`, `adapter.removal_refused` and the CLI message of
  `adapter-version-active` are removed. The decision did not cover `state`, `removed_by` and `removed_at`; the
  narrowest reading was taken: they stay and describe the stored source (`removed` by `sync:expiry` once the
  expiry task removed it). The receipt kind `adapter_version` stays in the check of `mutation_receipts`, because a
  database can hold a receipt of an earlier removal. Recorded in `data-model.md`, `contracts/http-api.md` and
  `contracts/cli.md`. The user documentation, `AGENTS.md` and `changelog/+adapters-remove.added.md` still describe
  the command: T288 and T290 update them.
  *Changed on 2026-12-08 by the product owner:* `adapters remove`, `DELETE /api/adapters/{name}/versions/{version}`,
  the client and store methods `remove_adapter_version`, `AdapterVersionActiveError` (`409 adapter-version-active`)
  and `adapter.removal_refused` are restored. The removal removes any version that is not active: it removes the
  stored source and sets `state = removed` with `removed_by` the account, as the expiry task does, and
  `adapter.removed` names the account and the reason. An unfinished run does not stop it; a later verify, apply or
  resume of a plan of that version is refused with `409 adapter-version-removed`, and the message says to make a new
  plan. A running stage keeps its lease and its installed directory. The expiry task and the removal of kept
  versions after an install (removed by chunk 2) do not change. Recorded in `spec.md` (session of 2026-12-08,
  FR-042 to FR-044, FR-048, FR-071), `data-model.md`, `contracts/http-api.md` and `contracts/cli.md`.
- [X] T262 Decide with the product owner what starts the expiry task and how often it runs, the name of the event of
  the removal of a stored source, and whether `adapters show` says that the stored source was removed. The plan
  proposes the reconcile loop of the Sync API (`infrahub_sync/service/app.py:535-564`); the sources name none
  (`contracts/http-api.md`; `contracts/cli.md`). FR-021, FR-096
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* No new loop. The existing trigger of `sync:expiry` and its event `adapter.removed` are kept.
  *Recorded on 2026-12-07 (chunk 10):* chunk 2 had removed that trigger (`df6a48510`); it is added back in
  `_make_active`, the transaction of each install that makes a version active, for the adapter of the install.
  An install of the active version again and a check remove nothing, and no other trigger exists, so the source of
  a version whose last unfinished run ends after an install stays until the next such install of that adapter.
  The event is `adapter.removed` by `sync:expiry` with the operation `adapter-install` and no reason; the reason
  `kept-versions-limit` is not written. `adapters show` gains no field: `state`, `kept` and `file_kept` already
  show `removed`. Recorded in `contracts/http-api.md` and `contracts/cli.md`.
- [X] T263 [P] Test the removal in `tests/product_store/test_adapter_removal.py` (rewritten), on SQLite and on
  PostgreSQL: the expiry task removes the stored source of a version that is not active and that no unfinished run
  uses; it keeps the source while a run of verify, apply or resume of a plan that recorded the version is
  unfinished; it keeps the version row, the history rows and the run records; an install of the same checksum
  stores the source again. Change `tests/service/test_adapter_removal_route.py`, `tests/cli/test_adapters_command.py`
  and `tests/service/test_adapter_events.py` as T261 and T262 decide. FR-014, FR-021, FR-044, FR-093, FR-096
  *Recorded on 2026-12-07 (chunk 10):* a run is unfinished while it has no `finished_at` or an execution that has
  not ended, while its saved plan can still be applied (phase `planned`) and while its interrupted write can still
  be resumed (`reconciliation_required` and not `cancelled`); the store cases cover each, three of them through a
  claimed execution and an interruption. `test_adapter_removal_route.py` now tests that the route is removed, what an earlier run and
  configuration version show after the expiry task (FR-044), and that a run in progress keeps its source. Removed
  by name, because T261 removes what they test: every test of the route,
  `test_a_run_in_progress_ends_as_it_would_have_when_its_adapter_version_is_removed` (replaced by
  `test_a_run_in_progress_keeps_the_stored_source_of_its_adapter_version`),
  `test_the_classes_that_a_run_loaded_stay_usable_after_the_removal`, the CLI and client tests of `remove`, and
  `test_adapter_versions.py::test_removing_a_version_with_no_row_is_refused`. A new case in
  `test_adapter_install_adapter_source.py` checks the event of the install route. The tests whose install of a
  second version now removes the source of the first were changed to the rule of FR-096.
- [X] T264 Make the expiry task remove stored sources until T263 passes: `expire_versions`
  (`infrahub_sync/product_store/adapter_installs.py:642`) becomes the removal of stored sources, started as T262
  decides; the event in `infrahub_sync/service/events.py`; `infrahub_sync/service/adapter_removal.py`,
  `adapter_routes.py`, `infrahub_sync/cli_adapters.py` and `infrahub_sync/client/client.py` as T261 decides.
  FR-021, FR-042, FR-043, FR-044, FR-048, FR-096
  *Recorded on 2026-12-07 (chunk 10):* `expire_versions` was removed by chunk 2; its place is
  `adapter_installs.expire_sources`, which `_make_active` calls. `install_adapter_version` takes
  `expired_event_for`, and `AdapterAction.expired` lists the versions. `adapter_actions._expired_event` builds the
  event. `service/adapter_removal.py` is deleted. `frontend/src/api/types.generated.ts` is regenerated without the
  route.

**Checkpoint**: the product store keeps the source of each active version and of each version that an unfinished
run uses, and of no other.

### Add bootstrap of the official source, the release list and the migration (plan step 31)

- [X] T265 Decide with the product owner the file name, the location in the Sync package, the format and the key
  names of the list of maintained adapters, whether it holds other fields, and the name of the CI job that checks it
  (`contracts/maintained-adapters-list.md`). FR-032a, FR-098
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* `infrahub_sync/maintained_adapters.json` with the keys `name`, `repository`, `directory`, `tag` and `commit`. It ships empty tonight, and the code it drives is tested with a fixture list. The CI job over real entries belongs to the cut-over (Blocked).
  *Recorded on 2026-12-07 (chunk 11):* the document is `{"adapters": [...]}`; each entry has exactly the five text
  fields, and no other field. The tag has the form `<name>/v<version>`, the commit is 40 lower-case hexadecimal
  characters, and a name appears once. No CI job name is chosen: the job belongs to the cut-over (T274). Recorded in
  `contracts/maintained-adapters-list.md`.
- [X] T266 Decide with the product owner whether bootstrap of a new deployment installs only the Infrahub adapter or
  also the other adapters of the list, the name that bootstrap gives the adapter source of
  `opsmill/infrahub-sync-adapters`, the stored actor value of bootstrap and the migration (`sync:bootstrap` or
  another), and the reason text of their history entries (spec.md, Open Questions; data-model.md). FR-031, FR-057
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* Bootstrap installs only the Infrahub adapter. It finds the adapter source by its normalized address first; it names a new one `opsmill`. If the name `opsmill` belongs to another address, it records a pending install with that cause. The actor is `start`. With an empty list, bootstrap does nothing tonight.
  *Recorded on 2026-12-07 (chunk 11):* the cause is `adapter-source-exists`, the code of a name conflict when an
  administrator creates an adapter source. The stored actor stays `sync:bootstrap`, shown as `Sync (start)`: an
  account can be named `start`, and `sync:` keeps the reserved actor apart from account identifiers. The reason
  text of the history entry is "install of the version that the list of maintained adapters of this Sync release
  names". The pass runs in the Sync API, not in the bootstrap job, because only the Sync API holds the encryption
  key of the tokens and the package index settings. Recorded in `data-model.md` and `contracts/cli.md`.
- [X] T267 Decide with the product owner the interval at which the Sync API tries a pending install again, how a
  pending install and its cause are stored, the route or command with which an administrator starts the install of
  the listed version, and the cause code of a run refused while the install is pending (data-model.md, "Pending
  installs and migrations"; `contracts/http-api.md`). FR-034, FR-097
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* A pending install is retried every 300 seconds. A run whose adapter has no installed version keeps the existing `missing-adapter` code, with the pending cause as detail. No new route or flag: an administrator runs the ordinary `adapters install` of the listed version.
  *Recorded on 2026-12-07 (chunk 11):* the decision left the storage open; the narrowest choice that the worker can
  read is a row of the new table `adapter_pending_installs` (`infrahub_sync/product_store/pending_installs.py`),
  because the refusal of a run is raised on the worker, which shares only the product store with the Sync API. The
  cause code of a run is not `missing-adapter`, which is the finding of a registration: a run whose adapter has no
  active version keeps its existing code `adapter-not-installed`, and the failure adds
  `pending_install: {"cause": ...}`. The pending install is the field `pending_install` of the adapter list and page,
  and `pending_installs` and `pending` of the health check. The install of any version of the adapter removes the
  row in its transaction. Recorded in `data-model.md`, `contracts/http-api.md` and `contracts/cli.md`.
- [X] T268 Decide with the product owner what a deployment of 3.0.0a6, or of 3.0.0a7 if it is published, does at its
  first start with this release: its active versions came from the Sync image or from
  `https://github.com/opsmill/infrahub-sync`, so the migration does not replace them (spec.md, Open Questions).
  FR-032
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* No migration code. The tag `3.0.0a6` has no table `adapter_versions`, so an upgrade from it starts as a new deployment. A test opens a product store created by `3.0.0a6` with this branch; the result goes under Risks.
  *Recorded on 2026-12-07 (chunk 11):* no migration code. 3.0.0a7 has the same tables as 3.0.0a6 (compared with
  the stores of tag `3.0.0a6` and commit `a14806269`). The statements of an a6 database are in
  `tests/fixtures/product_store_3_0_0a6.sql` (SQLite) and `product_store_3_0_0a6_postgresql_emulated.sql`;
  `tests/product_store/test_adapter_start.py` opens each and installs a version with its adapter source, receipt and
  event. The PostgreSQL emulator of `test_contract.py` gained `DROP CONSTRAINT IF EXISTS`, which no earlier test
  reached. The result is under "Risks found in this revision" in `plan.md`.
- [X] T269 Decide with the product owner whether Sync tells the administrator that the list names a newer version
  than an active version that can still run (spec.md, Open Questions). FR-034
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* No notice of a newer listed version: it is not in the sessions, and the run adds no scope.
  *Recorded on 2026-12-07 (chunk 11):* a start leaves an active version that can run as it is, and neither the
  adapter page nor the health check has a field for a newer listed version
  (`test_a_start_never_changes_an_active_version_that_can_run_and_reports_no_newer_listed_version`).
- [X] T270 Decide with the product owner whether a deletion of an adapter source is refused while an active version
  or the list of maintained adapters names it (spec.md, Open Questions). FR-072
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* No refusal, if a test shows that an active version still runs and is still recognized after its adapter source row is deleted. If the test fails, the refusal is added.
  *Recorded on 2026-12-07 (chunk 11):* the test passes, so no refusal is added, and the refusal that existed
  (`409 adapter-source-in-use` while a registered version was installed from the adapter source, for a Git recovery
  that the stored source replaced) is removed with `AdapterSourceInUseError` and its CLI message.
  `test_private_git_install_recovers_on_a_new_worker_and_reuses_the_verified_copy` deletes the adapter source, then
  loads the version on two workers, and the adapter list and page still show the adapter source name and address.
  An install whose adapter source is deleted during the fetch now ends with `404 adapter-source-not-found` and
  stores nothing: `install_adapter_version(require_adapter_source=True)` locks the row and compares the address
  (`adapter_sources.lock_adapter_source`); tested for a deletion, and for a deletion followed by a new adapter source
  of the same name at another address. The list of maintained adapters names no adapter source, so it gives no
  refusal either. `docs/docs/reference/sync-http-api.mdx` and `cli.mdx` still describe the refusal: T288 and T290
  update them.
- [X] T271 [P] Test bootstrap and the migration in `tests/service/test_bootstrap_adapters.py` (rewritten) and
  `tests/product_store/test_adapter_start.py`, with a local Git repository and a stored token while
  `opsmill/infrahub-sync-adapters` is private: a new deployment registers the official adapter source; a start
  installs the listed version of an adapter whose active version came from the listed address and directory and
  that `version_causes` refuses; it never replaces an adapter from another address or directory, a fork included
  (SC-023), and never changes an active version that can run; a start that cannot reach Git or the index logs,
  completes, shows the pending install with its cause, and tries again (SC-022); the history actor is `start`; a run
  is refused with the cause of T267 until the install succeeds; bootstrap installs what T266 decides; an alpha
  database starts as T268 decides; the report of a newer listed version as T269 decides. Change
  `tests/service/test_health_adapters.py` and `tests/compose/test_bootstrap_idempotence.py`. The install of the
  Infrahub adapter at bootstrap is tested in T283.
  FR-031, FR-032, FR-034, FR-041a, FR-057, FR-097, SC-022, SC-023
  *Recorded on 2026-12-07 (chunk 11):* `test_bootstrap_adapters.py` keeps its cases and adds the pass over a local
  Git repository served with a token and a local package index: the shipped empty list reads and writes nothing; a
  migration of an active version from the listed repository (another spelling of its address) that cannot run, with
  the actor of a start and the listed tag; no change for another repository or directory, nor for a version that can
  run (T269); a Git refusal leaves the version, records and shows the pending install, logs one warning, and a later
  pass with the token installs and clears it; bootstrap creates `opsmill` and keeps the install of `infrahub`
  pending, first for the missing token, then for `adapter-name-reserved` (T276 is blocked); `opsmill` at another
  address gives `adapter-source-exists`; an administrator's install ends a pending install; the retry loop waits 300
  seconds between passes; `create_app` starts the pass only with a listed adapter. The alpha database is tested in
  `tests/product_store/test_adapter_start.py` (T268). The refusal of a run is tested in
  `tests/adapter_files/test_loading.py` and `tests/service/test_failure_cause.py`. `test_bootstrap_idempotence.py`
  adds a probe that the empty list leaves no adapter source, no active version and no pending install; it needs
  Docker and was not run here.
- [X] T272 Add the list of maintained adapters to the Sync package as T265 decides, with its reader and its
  inclusion in the built package (`pyproject.toml`), in place of `/opt/infrahub-sync/image_adapters.json`. Test: a
  new `tests/service/test_maintained_adapters_list.py` for the reader, and `tests/demo/test_wheel_assets.py`, which
  checks the contents of the built wheel, for the list. FR-032a
  *Recorded on 2026-12-07 (chunk 11):* the list ships empty. The reader is
  `infrahub_sync/service/maintained_adapters.py` (`packaged_maintained_adapters`, `parse_maintained_adapters`,
  `normalized_address`). `pyproject.toml` needs no change: Hatch puts every file of the `infrahub_sync` package in the
  wheel, as it does for `provided_libraries.json`, and `test_wheel_assets.py` checks it. `development/Dockerfile`
  still writes the empty `/opt/infrahub-sync/image_adapters.json`, because `ci-docker-image.yml` and
  `workflow-publish.yml` copy it out of the image and the release workflows are blocked (T284); no module of the Sync
  package reads it. `tests/adapter_files/test_names.py` no longer asserts that the package has no list.
- [X] T273 Implement bootstrap and the migration until T271 passes: `infrahub_sync/service/adapter_bootstrap.py` and
  `infrahub_sync/service/bootstrap.py` register the adapter source with the name of T266 and install from the list
  what T266 decides; the start of an alpha deployment as T268 decides; the pending install
  and its retry as T267 decides (`infrahub_sync/service/app.py`); the pending install in the adapter list and the
  health check, with the newer listed version as T269 decides (`infrahub_sync/service/adapter_health.py`,
  `health.py`, `infrahub_sync/cli_adapters.py`); the
  refusal of the deletion of an adapter source as T270 decides (`infrahub_sync/product_store/adapter_sources.py`).
  FR-031, FR-032, FR-034, FR-041a, FR-057, FR-072, FR-097
  *Recorded on 2026-12-07 (chunk 11):* `adapter_bootstrap.converge_listed_adapters` is the pass;
  `AdapterActions.install_listed` installs a listed version with the steps of an install by an administrator, fetched
  at the listed commit, and records `adapter.install_refused` by `sync:bootstrap` for a refusal. `app.py` runs the
  pass in a thread at start, and every 300 seconds while one stays pending, only when the list names an adapter;
  `serve.py` passes the list of the package, which is empty, so a deployment of this build starts no pass.
  `bootstrap.py` is unchanged (see T266). The adapter list, the adapter page, `adapters list` and `adapters show`
  show the pending install; the health check counts it and lists it with sign-in. T270 removed the refusal of a
  deletion. The OpenAPI types of the web interface are regenerated.
- [ ] T274 Add the CI check of the list: a test that runs `version_causes` for each listed adapter under the
  libraries of `infrahub_sync/provided_libraries.json`, with the requirements that the metadata read of T235 gives,
  and a job of `.github/workflows/workflow-tests.yml` or `.github/workflows/trigger-release.yml` that runs it with
  the name of T265; describe the four steps of a release in `RELEASING.md`. Test: a new
  `tests/test_maintained_adapters_release_check.py` for the check, and `tests/test_workflow_contracts.py` for the job.
  FR-098, SC-006, SC-021
  *Recorded on 2026-12-07 (chunk 11):* partial. `maintained_adapters.listed_version_causes` is the check and
  `tests/test_maintained_adapters_release_check.py` tests it with the shipped list and a list of the test; the
  unit tier runs it. `RELEASING.md` describes the four steps. No job is added to a workflow: the decision of T265
  puts the CI job over real entries in the cut-over, and the release workflows are blocked (T284). Left open for the
  job and `tests/test_workflow_contracts.py`.
- [X] T275 Make "Add the OpsMill repository" of the Adapters page save
  `https://github.com/opsmill/infrahub-sync-adapters` (`frontend/src/domain/adapters.ts`,
  `frontend/src/features/adapters/SourceForms.tsx`), and the OpsMill address of the CLI rule
  (`infrahub_sync/cli_adapter_access.py`). Test: `frontend/src/domain/adapters.test.ts`,
  `tests/cli/test_adapter_source_names.py` and `tests/fixtures/adapter_source_names.json`. FR-087
  *Recorded on 2026-12-07 (chunk 11):* `OPSMILL_ADDRESS` and `isOpsmillAddress` name
  `https://github.com/opsmill/infrahub-sync-adapters`, so the computed name is `opsmill-infrahub-sync-adapters`;
  `https://github.com/opsmill/infrahub-sync` is no longer the OpsMill repository. `cli_adapter_access.py` holds no
  OpsMill address: the CLI part is the shared fixture and the constant of its test.

**Checkpoint**: a new deployment registers the official adapter source; a start after an upgrade replaces only the
official adapters that cannot run; a start with no network completes and retries.

### Move the Infrahub module and `genericrestapi` out, and remove the adapter projects (plan step 32)

This step depends on work outside this phase; see "Dependencies of Phase 14 outside this phase".

- [X] T276 Decide with the product owner how Sync recognises the Infrahub adapter, whose declaration states the role
  `destination`: by its name, or by its address and directory (spec.md, Open Questions; data-model.md). FR-011
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* Blocked with the cut-over: see the Blocked section of overnight-2026-12-07.md. Until then, an install named `infrahub` stays refused.
  *Decided on 2026-12-08 by the product owner:* Sync recognises the Infrahub adapter by its name `infrahub`
  (`SYNC_ADAPTER_NAMES`). An administrator who installs another adapter under that name is responsible for it. A
  destination with that name loads nothing and runs the Infrahub adapter of the Sync package; any other destination
  name loads its installed version (T281). An install named `infrahub` stays refused while the Infrahub adapter is
  part of the Sync package.
- [ ] T277 Confirm the default of the plan for the installed directory of the Infrahub adapter in the Sync API: the
  disk volume of T224, of its own and with execution allowed (plan.md, steps 26 and 32: "default, to confirm during
  implementation"). FR-030a names the volume of the sync worker only. If the default does not hold, stop and ask the
  product owner before T281. FR-030a, FR-092
  *Blocked on 2026-12-08:* waits for the interface of the Infrahub module (T276, T278). The Sync API installs no
  Infrahub adapter yet.
- [X] T278 Decide with the product owner where a plan records the Infrahub adapter version, in `run_adapter_uses` or
  with the plan; the cause code of an apply refused because that version cannot run; and whether the destination
  gets rows in `configuration_version_adapters` and `run_adapter_uses` with the role `destination` (data-model.md;
  `contracts/http-api.md`). FR-022b, FR-023, FR-093
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* Blocked with the cut-over: see the Blocked section of overnight-2026-12-07.md.
  *Decided on 2026-12-08 by the product owner (applied by T281):*
  1. The destination adapter version that a plan loaded is recorded in `run_adapter_uses` with the role
     `destination`; the source keeps its row with the role `source`. The plan content and its checksum do not
     change: the checksum and the schema fingerprint of an Infrahub plan are pinned by a test.
  2. When that version cannot run, the existing cause codes are reused: `adapter-version-removed`,
     `adapter-sync-version-unsupported` and `adapter-checksum-mismatch`. The message names the destination adapter
     and asks for a new plan. No cause code is added.
  3. The destination gets a row in `configuration_version_adapters` with the role `destination`: a plan or a sync
     validates its configuration version once with the destination adapter version that it loads, as the source is
     validated, and an error finding of the destination block refuses the run with `adapter-version-not-validated`.
  Both tables already had the column `role` and a key that holds it, so there is no migration.
- [X] T279 Decide with the product owner how the parity tests of SC-002 run against the projects of
  `opsmill/infrahub-sync-adapters` once `adapters/` leaves this repository (plan.md, step 32). SC-002
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* Blocked with the cut-over: see the Blocked section of overnight-2026-12-07.md.
  *Decided on 2026-12-08 by the product owner (removal of the adapters from this repository):* the parity tests of
  SC-002 move to `opsmill/infrahub-sync-adapters`, with the adapter projects. `tests/adapters_parity/` is removed
  here, and so is the static setting guard over the adapter projects
  (`tests/configuration/test_adapter_setting_conformance.py` keeps the adapters of the Sync package only).
- [X] T280 [P] Test the four uses of the Infrahub module with the installed Infrahub adapter: `PeerResolver` of the
  write surface (`tests/plan/test_verify.py`, `tests/plan/test_destination_only_peer.py`), branch review in the Sync
  API (`tests/service/test_branch_review_operations.py`), `InfrahubAdapter` of the engine
  (`tests/test_potenda_check_plan.py`) and the destination module of the runtime schema (`tests/runtime_schema/`).
  Test that verify, apply and resume load the version that the plan recorded, also after a newer install, and that
  apply is refused with a message that asks for a new plan when that version cannot run
  (`tests/service/test_flow_adapter_loading.py`, `tests/cli/test_runs_resume.py`). Change
  `tests/test_plugin_loader_adapter_paths.py` and `tests/configuration/test_declaration_parity.py` for a Sync package
  with no adapter. FR-002, FR-011, FR-026, FR-092, FR-093, SC-007
  *Blocked on 2026-12-08:* waits for the interface of the Infrahub module (T276, T278) and for an Infrahub project in
  `opsmill/infrahub-sync-adapters`.
  *Done on 2026-12-08, in the scope that the user decided:* one loader for any destination that a configuration
  names; the Infrahub adapter stays in the Sync package (T282), so the four uses of the Infrahub module are unchanged
  and are not tested with an installed Infrahub adapter. The tests use a destination adapter that each test writes
  and installs (`tests/adapter_files/destination_adapters.py`), whose declaration states the role `source`, the only
  role that an adapter file accepted before spec 036 step 1 (on the spec 036 branch, `schema_read=True` writes a
  declaration with the role `destination` and a class that reads its schema):
  - `tests/adapter_files/test_destination_loading.py`: a plan loads and records the active version; apply, verify
    and resume load the recorded version after a newer install, and are refused for a removed version, a version
    that this Sync version does not run, and a run with no destination row; a load with no run records nothing; an
    Infrahub destination reads nothing; a source and a destination outside Sync load in one process, each class from
    its own directory, also when they are one adapter, and a destination whose top-level package has the name of the
    source package never gets the source class.
  - `tests/service/test_flow_destination_loading.py`: every stage loads the destination version of its run before
    the credential request and passes its classes and declaration to the runtime model plan.
  - `tests/service/test_apply_removed_adapter_version.py`: the Sync API refuses an apply and a resume whose
    destination version an administrator removed.
  - `tests/runtime_schema/test_registered_execution.py`: the plan checksum and the schema fingerprint of an Infrahub
    plan, captured at `d0345363c`, do not change.
  - `tests/runtime_schema/test_worker_path.py` and `tests/product_store/test_configuration_adapters.py`.
  Not changed: `tests/test_plugin_loader_adapter_paths.py` and `tests/configuration/test_declaration_parity.py`,
  because the Sync package still holds the Infrahub adapter.
- [X] T281 Load the installed Infrahub adapter until T280 passes, as T276 to T278 decide: `PeerResolver`
  (`infrahub_sync/plan/write_surface.py:23`), `infrahub_sdk_config` and `resolved_endpoint`
  (`infrahub_sync/service/branch_review.py:38`), `InfrahubAdapter` (`infrahub_sync/potenda/__init__.py:269`) and
  the destination module (`infrahub_sync/runtime_schema/worker.py:71`); the Sync API installs and pre-heats the
  Infrahub adapter on the volume of T224 with the package index settings of T239 (`infrahub_sync/service/app.py`,
  T254); verify, apply and
  resume load the recorded version (`infrahub_sync/service/flow.py`). FR-002, FR-026, FR-068, FR-092, FR-093
  *Blocked on 2026-12-08:* waits for T276 to T278 and T280.
  *Done on 2026-12-08, in the scope that the user decided, as T276 and T278 decide:*
  - `infrahub_sync/adapter_files/loading.py`: `load_destination_adapter` loads the destination adapter that a
    configuration names, through the steps of the source (the checks of step 3, the installed directory, the import
    path, the row and the import). A plan or a sync loads the active version and records it with the role
    `destination`; an apply, a verify or a resume loads the recorded version; a call with no run records nothing,
    for the scheduled-start check and the check job of spec 036. The results of a process are kept by run and role.
  - `infrahub_sync/runtime_schema/worker.py`: `_destination_classes` replaces `_registered_destination_classes`;
    `build_runtime_model_plan` takes `registered_destination` (`RegisteredDestinationClasses`, the name of spec 036).
  - `infrahub_sync/service/flow.py`: every stage loads the destination version before the credential request, and
    the run reads the destination settings with the declaration of that version.
  - `infrahub_sync/service/service.py`: the refusal `adapter-version-removed` reads the destination row too.
  - `infrahub_sync/product_store/store.py` and `run_adapter_uses.py`: a `role` argument; no schema change.
  - Added on 2026-12-08 for T278 point 3: `validate_version_for_destination` (`store.py`) and a `role` argument of
    `record_validation` and `read_validations` (`adapter_versions.py`); a plan and a sync validate with the
    destination version (`loading.py`); an apply, a verify or a resume refuses a version row whose checksum differs
    from the recorded one (`adapter-checksum-mismatch`). Tests: `tests/product_store/test_destination_validation.py`,
    and cases in `tests/adapter_files/test_destination_loading.py` and `tests/service/test_flow_destination_loading.py`.
    Not done: an install of a destination version and a registration do not validate the configurations whose
    destination names the adapter, so their rows are written by the first plan; `validated_with` of a configuration
    version and the routes that read it show the source rows only. On the spec 036 branch (stacked on 2026-12-08), a
    registration and the source validation read the active destination declaration too (spec 036, FR-010), but they
    write no row with the role `destination`.
  - Added on 2026-12-08: a saved-plan stage of the worker accepts a destination version that the expiry task removed,
    as the Sync API admits a verify of a withdrawn plan whose version expired (the behaviour of the source row). The
    worker loads the directory that it still holds; a worker without it refuses the stage with
    `adapter-version-removed`, because the stored source went with the expiry. A removal by an administrator is
    refused on both sides.
  - Open: two adapters whose top-level packages have the same name, such as a source and a destination outside
    Sync, cannot load in one process. The second fails as an ordinary failure with no cause code
    (`AdapterEntryOutsideDirectoryError`), and never gets the class of the first. `adapter-load-failed` does not fit:
    T222 decided that a module loaded from another place is not that cause, and
    `test_a_module_that_was_not_loaded_from_the_directory_fails_with_no_cause_code` pins it. A cause code for the
    clash needs a decision. A library that both directories hold is imported once, from the first directory.
  - The stored-credential release of an installed destination (`infrahub_sync/service/credential_actions.py:650`) is
    done on the spec 036 branch, stacked on this one on 2026-12-08: `declarations_of_configuration` gives the
    destination the declaration of the version that the run recorded with the role `destination`, or else of its
    active version, and the release and the worker read their fields with it
    (`tests/service/test_worker_credentials_route.py`,
    `test_a_run_whose_installed_destination_names_a_stored_credential_gets_the_fields_of_the_version_it_loaded`).
    The wrapper `_RunDeclarationsWithDestination` of `flow.py` is removed: the store gives the same declaration.
  Left for T282 and T283 (*recorded on 2026-12-08 at the request of the user*): the install and the pre-heat of the
  Infrahub adapter by the Sync API (`infrahub_sync/service/app.py`, T254), and with them the `sync-api` row of
  `adapter_worker_readiness` that T251 records as "written from T281". There is no installed Infrahub adapter to
  pre-heat while the Infrahub adapter stays in the Sync package; it moves with T282. On the spec 036 branch, stacked on
  this one on 2026-12-08, a plan of a destination outside Sync reads its schema through the class method
  `read_destination_schema` of the loaded adapter class (spec 036 step 5), `PeerResolver` is the Protocol of spec 036
  step 8, the scheduled-start check loads the destination with `run_id=None` (spec 036 T030), and a failure is
  classified with the declaration of the recorded destination version (spec 036 T029).
- [ ] T282 Empty the Sync package of adapters: remove `infrahub_sync/adapters/` (the Infrahub module and
  `genericrestapi`), `SYNC_ADAPTER_NAMES` (`infrahub_sync/adapter_files/declaration.py:41`) and the skip of the Sync
  package adapters (`infrahub_sync/adapter_files/loading.py:435`, `infrahub_sync/configuration/capabilities.py:809`,
  `infrahub_sync/plugin_loader.py`). Test: T280, and `tests/image/test_no_vendor_client.py` (the image holds no
  adapter). FR-002, FR-005, FR-076, SC-007
  *Done in part on 2026-12-08 (chunk B, removal of the adapters by the product owner):* `genericrestapi` leaves the
  Sync package: `infrahub_sync/adapters/genericrestapi.py` and its declaration are removed, and
  `SYNC_ADAPTER_NAMES` holds only `infrahub`, so a registered run of `genericrestapi` needs an installed version. The
  helpers `endpoint_records.py`, `references.py`, `rest_api_client.py` and `utils.py` stay, because the projects of
  `opsmill/infrahub-sync-adapters` at commit `1814498101e0e9c163ff32e249e587c6423cd021` import them. The task stays
  open: the Infrahub module stays until T276 to T281 are decided.
- [ ] T283 Test that bootstrap installs the Infrahub adapter at the listed commit, and that every plan and sync is
  refused with the cause of the pending install until that install succeeds, in
  `tests/service/test_bootstrap_adapters.py` and `tests/compose/test_configuration_free_startup.py`. FR-031, FR-097,
  SC-003
  *Blocked on 2026-12-08:* waits for T281 and for a tagged Infrahub project in `opsmill/infrahub-sync-adapters`, which
  has no tags yet.
- [X] T284 Remove the adapter projects of this repository and their release, as T279 decides for the parity tests:
  `adapters/`; `.github/workflows/trigger-adapter-release.yml`; the adapter part of
  `.github/workflows/workflow-publish.yml`; the job `adapters` of `.github/workflows/workflow-tests.yml`; the lines that
  name `adapters/` in `.github/workflows/ci-docker-image.yml` and `.github/workflows/trigger-release.yml`; the run of
  `adapters.lock` in `.github/workflows/trigger-push-stable.yml` and `.github/workflows/update-infrahub-sdk.yml`; the
  invoke tasks `adapters.lock`, `adapters.build-all` and `adapters.publish-local` (`tasks/adapters.py`;
  `adapters.provided-libraries` stays); the adapter part of `RELEASING.md`. Test: `tests/test_workflow_contracts.py`,
  `tests/test_provided_libraries.py`, `tests/test_task_inventory.py`, `tests/adapters_parity/`; remove
  `tests/tasks/test_adapter_release.py`, `tests/tasks/test_adapters_lock.py` and
  `tests/tasks/test_adapters_publish_local.py`. FR-001, FR-047, FR-048a, FR-077 (removed), FR-082 (removed), FR-099
  *Done on 2026-12-08 (chunk B, removal of the adapters by the product owner):* the adapter projects are in
  `opsmill/infrahub-sync-adapters` (branch `001-adapters-workspace`). Removed: `adapters/`,
  `trigger-adapter-release.yml`, the `adapter` input and the jobs `publish_adapter_packages` and `record_adapters` of
  `workflow-publish.yml`, the job `adapters` of `workflow-tests.yml`, the adapter-tag condition of
  `trigger-release.yml` and the guard against an adapter tag of `trigger-push-stable.yml` (the repository has no
  `adapters/*` tag), the lock runs and `adapters/*/uv.lock` of `trigger-push-stable.yml` and
  `update-infrahub-sdk.yml`, `invoke adapters.lock`, `adapters.build-all` and `adapters.publish-local`,
  `invoke release.check-adapter-release` and `release.adapter-notes-section`, the adapter part of `RELEASING.md`, the
  `adapters/**` filters, the `adapters/` entries of `pyproject.toml`, `.yamllint.yml` and `.gitignore`, and the
  pytest marker `network`, whose only tests were the parity tests. Tests: `tests/test_workflow_contracts.py`,
  `tests/test_provided_libraries.py`, `tests/test_task_inventory.py` and `tests/adapter_files/test_lock.py` are
  changed; `tests/tasks/` and `tests/adapters_parity/` are removed. The tests that use an adapter as an example source
  read a copy of the nine declarations, of the generic REST API declaration and of the NetBox module in
  `tests/fixtures/maintained_adapters/`.

**Checkpoint**: the Sync package and the image carry no adapter (SC-007); a new deployment plans and syncs only after
bootstrap installs the Infrahub adapter from Git.

### Update the documentation and the development stack (plan step 33)

- [X] T285 Decide with the product owner what the development stack needs to install adapters from Git, now that its
  package index served adapter packages, and what `invoke dev.demo` and `infrahub-sync demo prepare netbox` install
  (spec.md, Open Questions; `contracts/cli.md`, "Development tasks"). FR-083
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The local Git server of the development stack serves this repository's own `adapters/` tree. Nothing is copied from the private repository.
  *Changed on 2026-12-08 by the product owner's removal of the adapters:* `adapters/` left this repository, so the
  stack has no Git server: the service `git-server`, its profile, `development/git_server.py` and
  `tasks/git_server.py` are removed. `invoke dev.demo` creates the adapter source `opsmill` for
  `https://github.com/opsmill/infrahub-sync-adapters.git` when it is missing, and installs `adapters/netbox` at commit
  `1814498101e0e9c163ff32e249e587c6423cd021`, which needs network access. While that repository is private, the
  source needs a token that can read it: `dev.demo` passes `INFRAHUB_SYNC_DEV_ADAPTER_SOURCE_TOKEN` when the shell
  sets it.
  *Recorded on 2026-12-08 (chunk 12):* applied in T287. The Git server serves this repository's own `adapters/` tree; nothing is copied from the private repository. `invoke dev.demo` installs `adapters/netbox` from it; `infrahub-sync demo prepare netbox` installs nothing and its help says that an administrator installs the NetBox adapter first. Recorded in spec.md, Open Questions, and `contracts/cli.md`, "Development tasks".
- [X] T286 Decide with the product owner how an author outside OpsMill extends a maintained adapter, now that it is
  not on PyPI (spec.md, Open Questions). FR-078
  *Decided on 2026-12-07 by the advisor during the unattended run, not confirmed by the product owner:* The documentation states what the product does: an adapter source is any registered HTTPS repository, a fork included.
  *Recorded on 2026-12-08 (chunk 12):* applied in T288: `authoring-adapters.mdx` and `managing-adapters.mdx` state that an adapter source is any registered HTTPS repository, a fork included, and that only the name `infrahub` is reserved, so a fork installed under a maintained name replaces that adapter for every configuration. Recorded in spec.md, Open Questions.
- [X] T287 Change the development stack as T285 decides: `development/docker-compose.yml` loses `package-index`,
  `package-index-server` and the secret `build-netrc` (lines 427, 457 and 485; T248 removes `sync-build-worker`, line
  382), and keeps the
  volumes of `sync-api` (T224) and of the sync workers (T256); the presets and `ALL_PROFILES` of `tasks/dev.py`;
  `invoke dev.demo` and `infrahub-sync demo prepare netbox` (`infrahub_sync/demo/prepare.py`, `infrahub_sync/cli.py`),
  which rely on the NetBox adapter of the image today. Test: `tests/dev_stack/test_dev_tasks.py`,
  `tests/dev_stack/test_profiles.py`, `tests/demo/test_prepare.py`, `tests/cli/test_demo_prepare.py`,
  `tests/test_development_stack_docs.py`; remove `tests/compose/test_package_index_profile.py`. FR-083
  *Recorded on 2026-12-08 (chunk 12):* `development/docker-compose.yml` replaces `package-index` and `package-index-server` with the service `git-server` (profile `git-server`), which runs the new `development/git_server.py` (`git http-backend` over HTTPS, a fetch only, no token) with the Python and `git` of the Sync image, as root because the key is readable by the owner of the checkout only, on port 8443 of the network and `127.0.0.1:${GIT_SERVER_PORT:-8443}`. New `tasks/git_server.py` writes `development/git-server/` (ignored by Git): a bare repository whose branch `main` holds one commit of the `adapters/` tree on disk, with a fixed author and date, and the certificates through `ensure_certificates`, which gains `names`. `tasks/dev.py`: `Preset.git_server` and `GIT_SERVER_PROFILE` replace the package index; the CA folder is `development/git-server/ca-certificates/`; `dev.demo` creates the adapter source `development-stack` with no token when missing, stops when it names another address, and installs `adapters/netbox` at the commit before `demo prepare`; a refusal `409 adapter-version-exists` (files changed, version unchanged) stops the task with the two files whose version to raise. `demo prepare netbox` gains only a help paragraph. The volumes of `sync-api` and of the sync workers are unchanged. Tests: new `tests/dev_stack/test_git_server.py` (a fetch at depth one by commit over HTTPS, a refused push, a run from a subdirectory, and the address and install request of `dev.demo` through the real address checks and request model); `test_dev_tasks.py`, `test_deps_mode.py`, `test_profiles.py` and `conftest.py` follow; `tests/compose/test_package_index_profile.py` is removed. `tests/demo/test_prepare.py`, `tests/cli/test_demo_prepare.py` and `tests/test_development_stack_docs.py` needed no change. Nothing ran against a Docker daemon.
  *Changed on 2026-12-08 (chunk B, `5a3a995a4`):* the service `git-server`, its profile, `development/git_server.py`
  and `tasks/git_server.py` are removed with `adapters/`, as T285 records.
- [X] T288 Update the adapter pages: `docs/docs/adapters/managing-adapters.mdx` (install from Git, no activation, the
  readiness, the pending install, the removal of stored sources), `docs/docs/adapters/authoring-adapters.mdx` (the
  Git-only install and the answer of T286), `docs/docs/adapters/local-adapters.mdx`,
  `docs/docs/adapters/git-runtime.md`, `docs/docs/adapters/ipfabric.mdx` (the index of T228),
  `docs/docs/adapters/infrahub.mdx`, `docs/docs/adapters/genericrestapi.mdx`, and the developer pages
  `dev/guides/adding-an-adapter.md`, `dev/guides/testing-an-adapter.md` and
  `dev/knowledge/repository-tour.md`. Test: `uv run invoke docs.docusaurus`, `uv run rumdl check .`,
  Vale on the changed pages. FR-050, FR-078
  *Recorded on 2026-12-08 (chunk 12):* the adapter pages and the three developer pages describe the install from Git. Deviations: `genericrestapi` is not in `SYNC_ADAPTER_NAMES` since `43e1c591e`, so a registered run of it needs an installed version that this repository cannot give; `genericrestapi.mdx` says so, and the docstrings of `loading.py`, `plugin_loader.py` and `capabilities.py` that still call it part of Sync are left. Renamed headings keep their anchors. `git-runtime.md` no longer shows its two SVG diagrams of the build worker; the files stay in `docs/docs/adapters/images/`. Stale lines in the other adapter pages are fixed. Vale was run on the changed pages.
- [X] T289 Update the deployment pages: `docs/docs/compose-deployment.mdx`, `docs/docs/kubernetes-deployment.mdx`,
  `docs/docs/container-image.mdx`, `docs/docs/development-stack.mdx` and `docs/docs/custom-certificates.mdx`. They
  describe the egress of the Sync API to Git and to the package index, the index settings, the netrc file and that
  any installed adapter can read it, the volumes of installed versions of the sync workers and of `sync-api`, that
  an install fails when the package index cannot be reached (FR-101), that the SBOM of the image does not cover
  adapters, and the known risk of the installed Infrahub adapter in the Sync API (FR-092). The Kubernetes page states
  what the chart of `opsmill/infrahub-helm` must change (no build worker Deployment, the volume); that change is
  made in that repository. Test: `uv run invoke docs.docusaurus`, Vale on the changed pages. FR-068, FR-080, FR-092,
  FR-101
  *Recorded on 2026-12-08 (chunk 12):* the four pages and the development stack page follow the code: one volume `sync-worker-adapters` for the sync workers of one host, `flock` leases that do not hold across hosts, `sync-api` on its in-memory mount where it installs nothing yet, removal of inactive versions that no run uses after each pass and every 60 seconds, the `uv` cache not pruned, the runtime index settings and the secret `runtime-netrc` that any installed adapter can read, the egress of the Sync API to Git and the index, `502 adapter-package-index-unavailable`, and the SBOM that does not cover installed adapters. FR-092 is described as the code stands: the Infrahub adapter is still the module of the package. The Kubernetes page lists what the chart of `opsmill/infrahub-helm` must change; that change is not made here. The anchor `#adapter-build-network` became `#adapter-install-network`.
- [X] T290 Update the references and `AGENTS.md`: regenerate `docs/docs/reference/cli.mdx` with
  `uv run invoke docs.generate`; update `docs/docs/reference/sync-http-api.mdx`; in `AGENTS.md`, "Available
  adapters" (no adapter in `infrahub_sync/adapters/`), "CLI Commands" (the labels of `adapters install`, the
  removal of `activate`, `build` and `build-status`, and `adapters remove` and `--check` as T261 and T231 decide),
  "Invoke Tasks" (no `adapters.publish-local`) and "Adding a New Adapter"; `.github/copilot-instructions.md` is a
  link and needs no change. Test: `uv run rumdl check AGENTS.md`, `uv run invoke docs.docusaurus`. FR-071
  *Recorded on 2026-12-08 (chunk 12):* `cli.mdx` is regenerated; the help of `adapters` no longer names the removal of a kept version (`cli_adapters.py`), and the help of `demo prepare netbox` names the install of the NetBox adapter. `sync-http-api.mdx` drops the removed routes, `409 adapter-source-in-use` and `source_builds`, and gains the install answers, `ready_workers`, `pending_install` and the health fields. `AGENTS.md` follows: the adapter list, `whoami`, `adapters list`/`show`/`history`, `adapters install`, no `activate`, `build`, `build-status` or `remove`, `demo prepare netbox`, the presets and the invoke tasks. `adapters.publish-local` and `adapters.build-all` stay in "Invoke Tasks" with the note that no preset runs them, because T284, which removes them, is blocked.
  *Changed on 2026-12-08:* `adapters remove` is back in "CLI Commands" (T261), and `adapters.publish-local` and
  `adapters.build-all` left "Invoke Tasks" with T284. The help of `adapters` in `infrahub_sync/cli_adapters.py`
  still says "Build an adapter file", so the regenerated `cli.mdx` says it too; the fix is a code change.
- [ ] T291 Rewrite `quickstart.md` for the Git-only model and run it in a development stack of its own project
  name; record the results in `quickstart-results.md`. Test:
  `uv run rumdl check --no-exclude dev/specs/031-registered-adapters/quickstart.md`. SC-001, SC-003, SC-005, SC-010,
  SC-012, SC-013, SC-018, SC-020, SC-022, SC-023
  *Recorded on 2026-12-08 (chunk 12):* partial. `quickstart.md` is rewritten for the Git-only model and passes `rumdl check --no-exclude`. It was not run in a development stack: Docker gives no answer on this computer, and the run did not try to start it. `quickstart-results.md` records that, with the offline test of the Git server. Left open for the run.
- [X] T292 Bring `dev/knowledge/` and records 0067 to 0070 up to date with what the implementation
  found, where a record states a fact that the code changed. Test: `uv run rumdl check dev/adr docs`
  *Recorded on 2026-12-08 (chunk 12):* records 0067 to 0070 each gain a dated amendment of what the implementation changed (the runtime `netrc` setting and secret, the index read during the install and its `502`, the 600-second fetch, the stored source limit, no refusal of an adapter source deletion, `sync:bootstrap` shown as `Sync (start)`, the empty list and the retry every 300 seconds, `adapter_pending_installs`, the reserved name `infrahub`, the shared volume and `flock`, the tmpfs of `sync-api`, the unpruned `uv` cache, the removal on each refresh, readiness without a digest check). The decisions are unchanged. `adapter-anatomy.md`, `configuration-foundation.md` and `image-publishing.md` no longer describe adapter files, and 25 other pages, READMEs and examples lose stale mentions of removed commands. Found: the `adapters` job of `.github/workflows/workflow-tests.yml` still calls `infrahub-sync adapters build`, which no longer exists, so that CI job fails; the fix is a workflow change of blocked T284.
  *Changed on 2026-12-08:* the `adapters` job is removed with T284. The amendments of records 0067 to 0069 now say
  that the build code and `genericrestapi` left this repository, that `adapters remove` stays, that the reason is
  optional and that a percent-encoded wheel link is matched.
- [X] T293 Add the news fragments of this phase under `changelog/`, for example
  `changelog/+adapters-installed-from-git.changed.md` and `changelog/+adapter-build-worker.removed.md` (new), and
  rewrite or delete the fragments of this branch that describe what this phase removes:
  `changelog/+adapter-active-version.added.md` (activation), `changelog/+adapter-build-worker.added.md`,
  `changelog/+adapters-build.added.md`, `changelog/+adapter-prebuilt-only-mode.added.md`,
  `changelog/+adapter-install-file-reserved-name.added.md`, `changelog/+adapters-install-directory.added.md`,
  `changelog/+adapter-install-source.added.md`, `changelog/+adapter-package-index.added.md`,
  `changelog/+adapter-build-access-release.security.md`, `changelog/+adapters-in-the-image.added.md`,
  `changelog/+adapter-release-workflow.added.md` and `changelog/+git-adapter-runtime.changed.md`. Test:
  `uv run --extra dev towncrier build --draft`
  *Recorded on 2026-12-08 (chunk 12):* new `changelog/+adapters-installed-from-git.changed.md` and `changelog/+dev-stack-git-server.housekeeping.md`. 21 fragments of features that this phase removed and that no release had are deleted, among them `+adapter-build-worker.added.md`, `+adapters-build.added.md`, `+adapter-prebuilt-only-mode.added.md`, `+source-only-adapters.added.md`, `+adapters-remove.added.md`, `+adapters-in-the-image.added.md`, `+adapter-install-source.added.md`, `+adapter-install-file-reserved-name.added.md`, `+adapters-install-directory.added.md`, `+adapter-package-index.added.md`, `+adapter-build-access-release.security.md` and `+dev-stack-package-index.housekeeping.md`; 39 others are rewritten, among them `+adapter-active-version.added.md`, `+git-adapter-runtime.changed.md`, `+adapter-install-adapter-source.added.md`, `+adapter-sources.added.md` and the eight `*-adapter-file-only.removed.md`. No `+adapter-build-worker.removed.md` is added: no release had the build worker, so the new `.changed` fragment names what is not part of the release. `+adapter-release-workflow.added.md` is cut to the tag and the install from it; it says that the other steps of the workflow, which stays until T284, are to be removed. The docstrings and the output of `invoke adapters.publish-local` no longer say that the stack serves its folder. `towncrier build --draft` succeeds.
  *Changed on 2026-12-08:* `+adapters-remove.added.md` is restored with T261 and shows `--reason` as optional; new
  `+adapters-moved-out.removed.md`, `+optional-adapter-reason.changed.md` and
  `+wheel-link-percent-encoded.fixed.md`; `+dev-stack-git-server.housekeeping.md` and
  `+registered-adapters-scaffolding.housekeeping.md` are deleted, `+adapter-signature-removed.removed.md` is deleted
  because no release verified a signature, `+git-adapter-runtime.changed.md` is merged into
  `+adapters-installed-from-git.changed.md`, and the fragments no longer name `adapters build`,
  the build worker or the adapter file, which no release had.
- [X] T294 Run the checks of a pull request: `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`,
  `uv run invoke tests.tests-unit`, `uv run invoke tests.check-310`, the frontend tests,
  `uv run invoke docs.docusaurus`, and the CLI sanity commands of `AGENTS.md`
  *Recorded on 2026-12-08 (chunk 12):* partial. `uv run invoke format`, `uv run invoke lint`, `uv run ruff check .`, `uv run invoke docs.docusaurus` and the CLI sanity commands (`--help`, `configs --help`, `runs --help`, `adapters --help`) pass. The unit tier runs in the orchestrator's final check. `tests.check-310` and the frontend tests were not run in this chunk.
  *Recorded on 2026-12-08 (final check, on `f79ebebf8`):* `uv run invoke tests.tests-unit` gives 14385 passed, 5
  skipped, 6 expected failures; `uv run invoke tests.check-310` passed its three legs on `af10d07c5` (9545 passed);
  the frontend tests pass (647); `uv run invoke docs.docusaurus`, `uv run rumdl check .` and the four CLI sanity
  commands pass.

**Checkpoint**: the documentation, `AGENTS.md`, the CLI reference and the development stack describe the Git-only
model, and every check of a pull request passes.

### Dependencies of Phase 14 outside this phase

These are not tasks of this phase. The member rule of `lock.py` is in this repository; the brief plans it.

- `opsmill/infrahub-sync-adapters` becomes a uv workspace with `genericrestapi` as a member, and the member rule of
  `infrahub_sync/adapter_files/lock.py` (`lock.py:71`, `:419-438`) accepts workspace members
  ([brief-adapters-workspace.md](brief-adapters-workspace.md)). Step 32 (T280 to T284) needs both.
- `opsmill/infrahub-sync-adapters` holds the Infrahub adapter as a project. T283 needs it.
- The release step of `opsmill/infrahub-sync-adapters` (FR-098, step 2): a workflow locks each adapter again against
  `infrahub_sync/provided_libraries.json` of the Sync release branch, runs its tests, and tags each adapter whose lock
  changed as `<name>/v<version>`. T274 checks the list against tags that this step made, and each Sync release
  needs it before its list is updated. FR-047, FR-048a, FR-098
- `opsmill/infrahub-sync-adapters` becomes public "after the test" (spec.md, session 2026-12-05, decision 13). Until
  then, bootstrap and the tests of the new model need a stored token (T271, T283).
- The chart of `opsmill/infrahub-helm` (T289).

### Order of Phase 14

- T213 first.
- Steps in their order: 23 (T214, T215), 24 (T216 to T219), 25 (T220 to T223), 26 (T224 to T245), 27 (T246 to
  T249), 28 (T250 to T257), 29 (T258 to T260), 30 (T261 to T264), 31 (T265 to T275), 32 (T276 to T284), 33 (T285
  to T294). Each step leaves the branch working.
- In each step, each Decide task before the tasks that name it, and each test task before its implementation.
- Step 26: T224 at any time in the step; T239a after T239; T232 before T233; T234 before T235; T236 before T237,
  after T233 and T235; T238 before T239, and T239 before T235 and T237; T240 before T241; T242 before T243, after
  T241; T244 and T245 after T241.
- Step 27 after step 26, so that the install has a path with no build job. T246 before T247 to T249.
- T254 after T241; T256 with T254. T260 after T254. T264 after T245, so that the run records name each version.
- T272 before T273; T274 after T235 and T272. T283 after T273 and T281.
- T290 after T231 and T261. T293 at any time; T294 last.
- [P] tasks: the test tasks of each step touch files of their own and can run beside the Decide tasks of their
  step.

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
- **Phase 14** needs phases 11 to 13, and replaces parts of them. Its order is in "Order of Phase 14", and its
  dependencies outside this phase are in "Dependencies of Phase 14 outside this phase".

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
