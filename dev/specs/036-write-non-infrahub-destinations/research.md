# Research: Sync writes to destinations other than Infrahub (Sync side)

Each entry gives the decision, why, and what else was considered. The design leaves these points to the builder
("Left to the builder") or the code check of 2026-12-08 found them.

## R1. Declaration fields and their names

- **Decision**: `destination_schema_read: bool` (default `false`) and `destination_write_operations` (default empty)
  on every declaration. An installed declaration may state `["source"]`, `["destination"]` or
  `["source", "destination"]`. `format_version` stays 1.
- **Why**: the design asks for a yes/no field that registration reads without code (decision 7). Both fields are
  optional with defaults, so every declaration installed today parses to the same facts. A declaration refuses
  unknown fields (`infrahub_sync/adapter_files/declaration.py:175`), so an older Sync refuses an adapter that sets
  the new fields; the adapter's `sync_versions` handles that, as it does for any new fact.
- **Alternatives**: `format_version: 2` (rejected: no field changes meaning, and every installed declaration would
  need a migration); naming the field `destination_schema` as in the design's example (rejected: it reads as a
  schema, not as a yes/no fact).

## R2. Name of the schema-read method

- **Decision**: a class method `read_destination_schema(package, branch)` returning the JSON-native snapshot of
  `DestinationSchemaAccessor` (`infrahub_sync/configuration/capabilities.py:35-42`).
- **Why**: it has the signature of the accessor that Sync already calls, so the run calls the bound class method in
  place of the table entry. A class method needs no adapter instance; the token comes from `destination_token`.
- **Alternatives**: an instance method (rejected: the read happens before the adapter is built); a function named in
  the declaration (rejected by the user, decision 7).

## R3. The destination declaration at registration, and its recorded version

- **Decision**: `RegistryDeclarationSource` reads the active version of the destination adapter as it does for the
  source. Registration does not yet record the destination version in `configuration_version_adapters`.
- **Why**: without the declaration, validation reports `missing-adapter` for every installed destination
  (`infrahub_sync/product_store/adapter_versions.py:571-578`). Recording the destination version is spec 031 T278,
  not decided yet; the plan pins the version at run time (decision 9).
- **Alternatives**: keep the destination declaration packaged (rejected: the Sync package holds no adapter after
  spec 031 FR-076).

## R4. The capabilities invariant

- **Decision**: `destination_schema_validation = destination_schema_read or accessor is not None`; an accessor
  implies validation, but validation does not imply an accessor.
- **Why**: in the Sync API process no adapter code is loaded, so no accessor exists for an installed destination
  (design, "The capabilities invariant"). The Infrahub declaration in the Sync package cannot change in this work, so
  its fact keeps coming from the `ADAPTER_CODE` entry.
- **Alternatives**: add `destination_schema_read: true` to `infrahub.adapter.json` (rejected: decision 6 forbids
  edits to `infrahub_sync/adapters/`; the Infrahub move adds it).

## R5. How Sync knows a destination has no branches

- **Decision**: only the Infrahub destination has branches, by adapter name. `destination_branch` returns `None` for
  any other destination.
- **Why**: branches, branch review and proposed changes exist only in Infrahub, and the non-goals exclude them
  elsewhere. Sync already passes a branch only to an Infrahub destination (`infrahub_sync/utils.py:191`, `:334`).
  Constitution VII asks for no abstraction without two real callers.
- **Alternatives**: a declaration field `destination_branches` (rejected for now: a single destination would set it,
  and the packaged Infrahub declaration cannot change here). If a second tool with branches becomes a destination,
  the field can be added then.

## R6. Classes of HTTP write failures

- **Decision**: 401 and 403 unchanged; 404 as `destination_peer_missing`; 429 and 5xx as a new type
  `destination_unavailable`; every other 4xx as `destination_rejected_write`; timeouts and connection failures
  unchanged. Only when the explicit chain holds `OperationApplyFailedError`, so a read failure keeps its class. The
  adapter retries a 429 as `Retry-After` says; Sync does not retry a write.
- **Why**: the design lists these classes and leaves the exact status codes to the builder. Constitution II asks
  for explicit handling of rate limits, so 429 is named. Django REST Framework answers a failed validation,
  uniqueness included, with 400; 409 and the other 4xx statuses are answers in which the destination refused the
  request, so they are a rejected write. A 404 during an update means the planned node was removed; the design names
  a missing peer, and both need a new plan, so one type covers both. No existing type describes a destination that
  did not process the request; `system_unreachable` would tell the operator to check the network. `FailureType` is client contract
  (`infrahub_sync/client/models.py:1478`), so the new type is documented in
  [contracts/failure-types.md](./contracts/failure-types.md).
- **Alternatives**: map 5xx to `system_unreachable` (rejected: not true); name the new type
  `destination_server_error` (rejected: a 429 is not a server error); map 404 to `destination_rejected_write`
  (rejected: the design names a missing peer).

## R7. The converter

- **Decision**: the converter reads the destination declaration from the Sync API as it reads the source one, and
  refuses a destination only when that declaration does not state the role `destination`. It fills IP namespaces
  from the live schema only for an Infrahub destination.
- **Why**: decision 12. Removing only the refusal at `conversion.py:503` is not enough: the next branch would refuse
  the destination as not registered, because the converter reads only the source declaration
  (`conversion.py:499-507`, `conversion_declarations.py:109-135`).

## R8. Mechanism of the worker-job schema check

- **Decision**: a new table of destination check jobs in the product store, and a new stage `destination-check` of
  the existing service flow, submitted to the existing work pool. The two `/validate` routes answer `202` with the
  job when destination checks are requested; `GET /configs/checks/{check_id}` returns the state and the result.
  Every destination runs the check as a job, Infrahub included, and the Sync API reads no destination schema
  (product owner, 2026-12-08). The release of a stored credential to the job needed an amendment of constitution
  Principle VI, which the product owner approved on 2026-12-08 (version 4.1.0). Text added to the release rule of
  Principle VI, in the wording the product owner decided on 2026-12-08: "or to a sync worker that holds an active
  claim of a destination check job that an account holding manage-configurations started; the release is bound to the proof of that claim and is limited to the credential that the destination of
  the checked package names." The interim that kept a synchronous check for an Infrahub destination with a stored
  credential is removed.
- **Why**: the Sync API cannot import adapter code (decision 8), and the Sync image carries no vendor client (spec
  031 FR-004), so only a sync worker can run the schema read of an adapter. The service flow and the work pool
  already carry every worker task, with liveness and cancellation. Spec 032 FR-004 binds credential release to the
  proof of a claim, so the job has one: its own verifier and expiry on the row of the job.
- **Alternatives**: a run record per check, which Principle VI already allowed (rejected: it would appear in the run
  list and history, and a plan-less run has no stage to hold); a LISTEN/NOTIFY channel claimed by workers, as for
  pre-heat (rejected: pre-heat has no result to return and no credential); keep Infrahub synchronous and queue only
  the others (rejected by the product owner on 2026-12-08: "everybody in the worker or in the API, but not mixed").

## R9. Passing the destination classes to a run before T281

- **Decision**: a `registered_destination` parameter of `build_runtime_model_plan`, next to
  `registered_source` (`infrahub_sync/runtime_schema/worker.py:88`).
- **Why**: the design says 036 tests with the destination classes passed in directly. T281 then fills the parameter, so 036 does not build the loading.

## R10. The plan fingerprint of an Infrahub destination

- **Decision**: no change to `canonical_consumed_schema_projection` (`infrahub_sync/runtime_schema/projection.py`) or
  to the binding of an Infrahub plan. A test records the current values first (plan step 0).
- **Why**: anti-goal. The destination version is pinned outside the checksummed content (assumption on T278).

## R11. Constitution Principle I for a destination without branches

- **Decision**: no amendment in this work. A schedule for a destination without branches can use only the write
  target `default-branch`, which writes to the destination directly; creating the schedule is the approval, as for
  Infrahub's default branch. The reading is recorded in spec.md and waits for the product owner's confirmation or
  the 035 amendment.
- **Why**: project 1 is amending Principle I at the same time; a second amendment would collide. The note is raised
  for the product owner after the rebase on 035.
