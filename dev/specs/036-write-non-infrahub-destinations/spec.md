# Feature Specification: Sync writes to destinations other than Infrahub (Sync side)

**Feature Branch**: `036-write-non-infrahub-destinations`, built on `feat/git-only-adapter-alpha` (PR #465)

**Created**: 2026-12-08

**Status**: Draft

**Input**: the approved design
[`docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md`](../../../docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md),
section "Sync spec (branch 036)", with what its decisions 1 to 12, goals, non-goals, anti-goals, constraints,
contract, tests, order and coordination say about Sync.

## Summary

Sync V3 writes only to Infrahub. A team that used Sync 2.0 to write into Peering Manager cannot do so in V3
([ADR 0014](../../adr/0014-v3-writes-through-saved-plan-apply.md)). The user wants V3 to write to other tools again,
starting with Peering Manager, and to keep what the saved plan gives: a repeatable diff, an apply that checks the
plan checksum, `verify` and resume.

This specification covers the Sync side: the contract that a destination adapter outside the Sync package
implements, and the changes in Sync that let a run use such an adapter. The Peering Manager adapter, the shared
OpenAPI reader and the Django REST Framework destination base are a separate specification in
`opsmill/infrahub-sync-adapters`. The loading of an installed destination adapter version for a run is built by
PR #465 (spec 031 T281, decision 11), not here.

Not decided yet:

- spec 031 T276 (how Sync recognises the installed Infrahub adapter) and T278 (where a plan records the destination
  adapter version, and the cause code when that version cannot run), outside this specification;
- nothing for the destination check job; the open questions are spec 031 T276 and T278 above.

## Background: what Sync does today, on `feat/git-only-adapter-alpha`

Each reference below was checked against this branch.

- A run refuses every destination except `infrahub`, and imports the Infrahub classes of the Sync package
  (`infrahub_sync/runtime_schema/worker.py:209-223`, `_registered_destination_classes`).
- A destination is admitted only when its declaration says that Sync can read its schema
  (`infrahub_sync/runtime_schema/worker.py:175`, `_require_admitted_destination`).
- Sync finds the schema-read function in a table inside Sync, keyed by adapter name. Only Infrahub has an entry
  (`infrahub_sync/configuration/capabilities.py:844`, `ADAPTER_CODE`). The declared fact
  `destination_schema_validation` is true exactly when that function exists
  (`infrahub_sync/configuration/capabilities.py:130`, `infrahub_sync/adapter_files/declaration.py:561`), and the
  configuration check relies on it (`infrahub_sync/configuration/schema_validation.py:438-440`).
- The declaration of an installed adapter may state only the role `source`
  (`infrahub_sync/adapter_files/declaration.py:367-373`), and only a declaration stored in the Sync package can state
  write operations (`infrahub_sync/adapter_files/declaration.py:404`, `:554`). A declaration refuses unknown fields
  (`infrahub_sync/adapter_files/declaration.py:175`).
- When a configuration is registered or checked, the declaration of the destination always comes from the Sync
  package (`infrahub_sync/product_store/adapter_versions.py:571-578`, `RegistryDeclarationSource.get`). A run uses
  the same packaged declarations (`infrahub_sync/service/flow.py:251`).
- The peer resolver is a concrete class of the Infrahub module (`infrahub_sync/adapters/infrahub.py:468`), and the
  write surface is typed with it (`infrahub_sync/plan/write_surface.py:23`).
- `verify` and resume are already independent of the destination: the adapter reads nodes through
  `DestinationNodeReader` (`infrahub_sync/plan/destination_check.py:77`).
- The check of a scheduled start reads the destination schema (`infrahub_sync/service/flow.py:899-938`).
- The v2-to-v3 converter refuses every destination except Infrahub (`infrahub_sync/configuration/conversion.py:503`)
  and reads only the source declaration from the Sync API
  (`infrahub_sync/configuration/conversion_declarations.py:109-135`). It fills Infrahub IP namespaces from the live
  schema (`infrahub_sync/cli.py:1076-1086`).
- A destination always has a branch: `effective_destination_branch` returns `main` when nothing else is set
  (`infrahub_sync/configuration/runtime.py:20-32`).
- An exception raised by `apply_planned_operation` is recorded as a failed operation, with the partial apply record
  and a next action, only when it is a Sync plan error or an Infrahub SDK error
  (`infrahub_sync/potenda/__init__.py:82-86`, `OPERATIONAL_APPLY_FAILURES`). Any other exception, such as a
  `requests.HTTPError`, propagates as a defect.
- Configuration validation refuses Peering Manager as a destination only through the role check of its declaration
  (`infrahub_sync/configuration/validation.py:464`); no other refusal of Peering Manager remains on this branch.
- The failure of a run is classified by exception type. HTTP 401 and 403, timeouts and connection failures are
  classified for any HTTP library (`infrahub_sync/service/failure_cause.py:190-273`). A rejected write is classified
  only when the cause is a GraphQL error (`infrahub_sync/service/failure_cause.py:374-377`).
- The configuration check that reads the destination schema runs in the Sync API process, in the two routes
  `POST /configs/validate` and `POST /configs/{config_id}/versions/{registry_version}/validate`
  (`infrahub_sync/service/config_routes.py:833`, `:910`; `infrahub_sync/product_store/configs.py:1064`).

## Clarifications

### Decisions of the user, recorded in the design (2026-12-08)

- Every destination keeps the saved plan: repeatable diff, exact apply by checksum, `verify`, resume. The v2
  DiffSync write path does not come back.
- Outside Infrahub, Sync does not rebuild branch review or proposed change review.
- Plan approval is removed for every destination by project 1 (branch `035-remove-plan-approval`). `verify` and
  `--confirm-left-out` stay.
- Sync reads the destination schema live. There is no static schema file.
- Sync holds no OpenAPI code (decision 3). The Sync package holds no adapter (spec 031 FR-076, decision 2).
- An adapter supplies its schema read as a method with a fixed name on its adapter class. Its declaration carries
  only a yes/no field, so the Sync API and the registration can check it without importing adapter code
  (decision 7).
- The schema check started from the configuration page runs as a worker job (decision 8).
- The plan records the destination adapter version that built it, and apply, `verify` and resume load that version
  (decision 9). Where and how is spec 031 T278.
- The check that delays a scheduled start loads the destination adapter version and calls its schema-read method
  (decision 10).
- PR #465 builds the loading of an installed destination adapter version (decision 11). This specification uses
  it and does not build it.
- The converter converts a configuration whose destination is not Infrahub without the live schema (decision 12).
- This work does not edit `infrahub_sync/adapters/` (decision 6).

### Decided during this specification (2026-12-08), from the design and the code

These close gaps that the design leaves to the builder or that the code check found. Each is a necessary
consequence of the design, not new scope.

- The declaration of an installed adapter may state the role `destination`, the write operations it supports and
  the new yes/no field. Without this, the Peering Manager declaration of the design cannot be installed
  (`declaration.py:367-373`).
- When a configuration names an installed destination adapter, registration, the configuration check and the
  converter read the declaration of that adapter's active version, as they do for the source adapter today.
- The new declaration field is named `destination_schema_read`. The method is named `read_destination_schema`
  (the design leaves both names to the builder).
- Only the Infrahub destination has branches. Sync knows this from the adapter name, as it already does when it
  opens a destination (`infrahub_sync/utils.py:191`, `:334`), so no declaration field is added for branches. A
  destination without branches gets no branch, and a branch-review schedule is refused for it.
- A failed HTTP write of a planned operation is classified with the existing failure types where one is true, and
  with one new type, `destination_unavailable`, for a 429 or 5xx answer (the destination did not process the
  request), because no existing type describes it. The adapter waits and retries a 429 as its `Retry-After` header
  says; Sync classifies the answer that is left when the adapter gives up.
- A schedule with the write target `default-branch` for a destination without branches writes to the destination
  directly, and creating the schedule is its approval, as for Infrahub's default branch. The product owner
  confirmed this reading of constitution Principle I on 2026-12-08; see the next section.
- A destination outside Sync gets no permission check before apply in this delivery. A token that cannot write is
  found at apply and recorded as `permission_missing`.
- The destination check job of User Story 6 needs the stored destination credential on a sync worker. Constitution
  Principle VI allowed a release only to a run in progress, so this part waited for the product owner to amend
  Principle VI (proposed in [research.md](./research.md), R8). The product owner amended it on 2026-12-08; see
  the next section.

### Decided by the product owner (2026-12-08)

- Principle I for a schedule of a destination without branches (task T033, research R11): the schedule writes
  directly to the destination, which Sync treats like Infrahub's default branch. Creating the schedule needs the
  explicit choice of the write target `default-branch` (`infrahub-sync schedules create --write-to-default-branch`).
  Creating the schedule is the human approval, as constitution 4.0.0 Principle I and
  [ADR 0071](../../adr/0071-plan-approval-is-removed.md) state for Infrahub's default branch. Without that choice
  the request means branch review, and the Sync API refuses it with `destination-has-no-branches` (FR-013).
- Where the destination check runs (User Story 6, FR-022): every destination, Infrahub included, runs the check of
  the configuration page as a worker job ("everybody in the worker or in the API, but not mixed"). The Sync image
  carries no vendor client (spec 031 FR-004), so only a sync worker can run the schema read of an adapter. The
  interim of research R8 and plan step 9a, which kept a synchronous check in the Sync API for an Infrahub
  destination with a stored credential, is removed: the Sync API never reads a destination schema itself.
- Constitution Principle VI is amended to version 4.1.0 with the text of research R8: a stored credential may also
  be released to a sync worker that holds an active claim of a destination check job that an account holding
  manage-configurations started; the release is bound to the proof of that claim and limited to the credential that the destination of
  the checked package names. The record of the amendment is
  [ADR 0072](../../adr/0072-destination-adapters-read-their-schema-through-a-class-method.md).
- Who may start a check whose job receives a credential (decided by the product owner on 2026-12-08): any account
  that holds `manage-configurations`, that is an administrator or an account with the Configuration Manager role
  (spec 034, PR #466), not only an administrator. The constitution text says so. The release checks that this
  account is still active and still holds that permission.
- The lifecycle of a job (decided by the product owner on 2026-12-08): a job that no worker claims is removed after
  seven days with its stored package, like a job that ended. When a person starts a destination check for a
  configuration version (or an unregistered package) while an earlier queued or running job of the same person for
  the same version exists, the earlier job ends with the failure `replaced`: it does not run, or stops at its next
  step, and its credential release is refused.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Write a saved plan to Peering Manager (Priority: P1)

A network team keeps its peering data in Infrahub and wants Peering Manager to hold the same autonomous systems
and peering sessions. The team plans a sync from Infrahub to Peering Manager, reviews the saved plan, applies it,
runs `verify`, and resumes an apply that stopped, as it does when the destination is Infrahub.

**Why this priority**: this is the outcome the user asked for. Every other story supports it.

**Independent Test**: with a destination adapter class that implements the contract and is passed to the run
directly, or loaded from an installed version through the loader of spec 031 T281 (done; this branch is stacked on
it), plan, apply, `verify` and resume a configuration whose destination is not Infrahub, and check the plan, the
written nodes, the verification report and the resume position. Once the Peering Manager adapter exists, the same
run goes against the Peering Manager live demo (quickstart).

**Acceptance Scenarios**:

1. **Given** a configuration whose destination adapter declares the role `destination`, `create` and `update`, and
   `destination_schema_read: true`, **When** the team runs a plan, **Then** the plan reads the destination schema
   through the adapter's `read_destination_schema`, records a schema fingerprint, and lists create and update
   operations with the same type checks as an Infrahub plan.
2. **Given** that saved plan, **When** the team applies it, **Then** each operation is written through the
   adapter's `apply_planned_operation`, and each reference to a peer is resolved through the adapter's peer
   resolver.
3. **Given** an apply that was interrupted, **When** the team runs `verify` before resuming it, **Then** each
   operation is reported as `matches`, `differs` or `missing` from the nodes that the adapter reads back. After an
   apply or a resume that succeeded, the team checks the result with a new plan, which holds no create and no update
   when the source did not change: Sync refuses `verify` on a run that holds its write admission, for every
   destination (decided 2026-12-09, after the live run of T031).
4. **Given** an apply that stopped after some operations were written, **When** the team resumes it, **Then**
   operations that were already written are detected and are not written twice, and the rest are applied.
5. **Given** a destination without branches, **When** the plan is saved, **Then** its destination binding holds the
   destination address and no branch.
6. **Given** a destination schema that changed between the plan and the apply, **When** the team applies the plan,
   **Then** the apply is refused as schema drift, as it is for Infrahub.

### User Story 2 - A team that writes to Infrahub sees no change (Priority: P1)

A team that already plans and applies to Infrahub upgrades Sync. Its saved plans still apply, and a new plan of the
same configuration against the same Infrahub schema has the same fingerprint as before.

**Why this priority**: a different Infrahub fingerprint would refuse every saved plan after the upgrade. The design
names it an anti-goal.

**Independent Test**: compute the schema fingerprint and the plan checksum of fixed Infrahub configurations and
snapshots before and after the change, and compare them.

**Acceptance Scenarios**:

1. **Given** a fixed Infrahub configuration and schema snapshot, **When** the fingerprint is computed after this
   change, **Then** it equals the value recorded before the change.
2. **Given** a plan saved before the upgrade, **When** the team applies it after the upgrade, **Then** the apply
   checks the checksum and writes as before.
3. **Given** an Infrahub destination, **When** a plan or an apply runs, **Then** the payload field check before
   dispatch still runs for Infrahub.

### User Story 3 - Register a configuration that writes to an installed destination adapter (Priority: P2)

An administrator installs the Peering Manager adapter version that declares the destination role, and registers a
configuration whose destination is Peering Manager. The Sync API checks the configuration against the adapter's
declaration without importing any adapter code.

**Why this priority**: a configuration must be registered before it can be planned. A wrong refusal blocks the
team; a wrong admission produces a plan without type checks.

**Independent Test**: register configurations against stored declarations with and without the destination role
and the schema-read field, and check the findings. Check that no adapter module is imported in the Sync API process.

**Acceptance Scenarios**:

1. **Given** an installed adapter whose declaration states the role `destination` and `destination_schema_read:
   true`, **When** an administrator registers a configuration that names it as the destination, **Then** the
   registration accepts the destination and imports no adapter code.
2. **Given** an installed adapter whose declaration states only the role `source` (for example NetBox or Nautobot in
   this delivery), **When** a configuration names it as the destination, **Then** the registration refuses it,
   naming the adapter and the missing role.
3. **Given** a declaration that states the role `destination` without `destination_schema_read: true`, **When** the
   adapter version is installed, **Then** the install refuses the declaration, so no destination is admitted without
   a schema.
4. **Given** a configuration that requests `delete` from a destination that declares only `create` and `update`,
   **When** it is checked, **Then** the check reports the unsupported write operation.
5. **Given** a destination without branches, **When** an administrator creates a schedule with the write target
   `branch-review`, **Then** the Sync API refuses the schedule and says that the destination has no branches.

### User Story 4 - An operator understands why a write to Peering Manager failed (Priority: P2)

An operator reviews a failed apply to Peering Manager. The run record names Peering Manager as the destination and
names the failure with the same failure types as an Infrahub failure: a rejected payload, a refused token, a missing
permission, a missing peer, a destination that did not process the request, or a timeout.

**Why this priority**: today a failed HTTP write that is not 401 or 403 is recorded as `internal_error`, which does
not tell the operator what to fix.

**Independent Test**: raise HTTP errors with each status code from a test destination named `peeringmanager`
during apply, and check the failure type, the destination named in the record, the operator message and the next
action that the run records.

**Acceptance Scenarios**:

1. **Given** a write answered with 400, 409, 422 or another 4xx status not listed below, **When** the run fails,
   **Then** its failure type is `destination_rejected_write`, and the record says "Peering Manager rejected a
   write", not "Infrahub".
2. **Given** a write answered with 401 or 403, **When** the run fails, **Then** its failure type is `token_rejected`
   or `permission_missing`, as today.
3. **Given** a write answered with 404, **When** the run fails, **Then** its failure type is
   `destination_peer_missing`.
4. **Given** a write answered with 429 or a 5xx status, **When** the run fails, **Then** its failure type is
   `destination_unavailable`, and the next action names a resume.
5. **Given** a write that timed out, **When** the run fails, **Then** its failure type is `system_timeout`, as today.
6. **Given** any failed HTTP write, including one wrapped in an exception of the adapter, **When** the failure is
   shown, **Then** the message names the destination adapter, the status code and the operation, and contains no
   response body, token, request header or text of an exception that Sync does not define.

### User Story 5 - Convert a v2 configuration that wrote to Peering Manager (Priority: P3)

An engineer who wrote to Peering Manager with Sync 2.0 converts the configuration with `infrahub-sync configs
convert`. The converter produces a V3 package instead of refusing the destination.

**Why this priority**: it removes a manual step for teams that used Peering Manager as a destination in 2.0. They
can still write the package by hand.

**Independent Test**: convert a v2 configuration whose destination is Peering Manager, with a Sync API that has the
Peering Manager adapter installed, and check the package, the absence of a schema read, and that registration
accepts the package.

**Acceptance Scenarios**:

1. **Given** a v2 configuration with a Peering Manager destination and an installed Peering Manager version that
   declares the role `destination`, **When** the engineer converts it, **Then** the converter writes the package and
   reads no destination schema.
2. **Given** an installed destination adapter whose declaration states only the role `source`, **When** the engineer
   converts, **Then** the converter refuses the destination and says that the adapter does not declare the role.
3. **Given** a v2 configuration with an Infrahub destination, **When** the engineer converts it, **Then** the
   converter fills IP namespaces from the live Infrahub schema, as today.

### User Story 6 - Check a configuration against its destination from the configuration page (Priority: P3)

An administrator checks a configuration against the destination schema from the configuration page or with
`infrahub-sync configs validate --branch` (or `--destination`, for any destination). A sync worker reads the
destination schema, and the page shows the result when the check ends. This applies to every destination, Infrahub
included.

**Why this priority**: the Sync API cannot import adapter code, so the check cannot read the schema of an adapter
outside the Sync package in the Sync API process. The design puts this step last. It needed the product owner's
amendment of constitution Principle VI (credential release to a check job, version 4.1.0 of 2026-12-08) and, for a
destination outside Sync, the loader of spec 031 T281 (done). A site with no live sync worker can no longer check an
Infrahub configuration against its destination: the check stays queued.

**Independent Test**: start a check, run the worker job, and read the result through the API, the command line and
the page. Check that the Sync API process imports no adapter code.

**Acceptance Scenarios**:

1. **Given** a configuration, **When** an administrator starts a destination check, **Then** the Sync API queues a
   check job and answers with its identifier and the state `queued`.
2. **Given** a queued check, **When** a sync worker runs it, **Then** the worker loads the destination adapter
   version, reads the schema, and records the findings, the schema fingerprint and how the read ended.
3. **Given** a finished check, **When** the administrator views it, **Then** the page and the command line show the
   same findings that the synchronous check shows today.
4. **Given** no live sync worker, **When** an administrator starts a check, **Then** the check stays queued and the
   page says that no worker has taken it.
5. **Given** a check that does not read the destination (no branch, no destination checks requested), **When** an
   administrator runs it, **Then** the Sync API answers at once, as today, without a job.
6. **Given** a destination outside Sync, **When** an administrator requests a destination check with
   `destination=true`, **Then** the sync worker loads the active version of the installed adapter with no run and
   reads its schema through `read_destination_schema`, and registration is not refused. A `branch` for such a
   destination is refused with `destination-has-no-branches`.

### Edge Cases

- A source and a destination that both live outside Sync are loaded in one run. Their import paths must not clash.
  This is a requirement on spec 031 T281, which PR #465 builds; this specification records it.
- The destination adapter version that built a plan is removed before the apply. The apply is refused with the
  cause code that spec 031 T278 decides. Today a removed version is refused with `adapter-version-removed`
  (`infrahub_sync/adapter_files/loading.py:677`).
- A newer destination adapter version is installed between the plan and the apply. The apply loads the version that
  the plan recorded (decision 9).
- The destination schema read fails before a scheduled start. The start is delayed as it is for Infrahub, until the
  read succeeds or the wait ends.
- A destination adapter declares `destination_schema_read: true` but its class has no `read_destination_schema`
  method. The run is refused before any schema read, naming the adapter and the missing method.
- A destination adapter class gives no `destination_binding`. The run is refused before the plan is saved, because
  the plan checksum would not cover the destination address.
- A run request names a branch for a destination without branches. The Sync API refuses it with
  `destination-has-no-branches`.
- A write is answered with 404 during an update. The node that the plan updates was removed; the record says
  `destination_peer_missing`, and the next action is a new plan, as for a missing peer.
- A destination adapter returns a peer resolver or a node id of the wrong type. The run fails at that operation
  with the existing apply failure, and resume can continue after the adapter is fixed.
- A configuration sets `destination.settings.branch` for a destination without branches. The configuration check
  reports that the destination has no branches.
- The Peering Manager live demo is reset during a quickstart run. The automated tests do not depend on it; they use
  recorded documents and answers.
- The Infrahub declaration in the Sync package (`infrahub_sync/adapters/infrahub.adapter.json`) cannot change in
  this work. Its schema read keeps coming from the table in Sync until the Infrahub module moves.

## Requirements *(mandatory)*

### Functional Requirements

#### The contract between Sync and a destination adapter

- **FR-001**: The declaration of an installed adapter MUST be able to state the roles `["source", "destination"]`
  (or `["destination"]`), the field `destination_write_operations`, and the yes/no field `destination_schema_read`.
  Both new fields MUST be optional, with the defaults "no write operations" and `false`, so that every declaration
  installed today still reads the same.
- **FR-002**: An install MUST refuse a declaration that states the role `destination` without
  `destination_schema_read: true`, and a declaration that states write operations without the role `destination`.
  A declaration with `destination_schema_read: true` and no role `destination` MUST also be refused. These rules
  apply to the declaration of an installed adapter only; the packaged Infrahub declaration keeps its current rule and
  MUST still parse.
- **FR-003**: A destination adapter class MUST provide a class method `read_destination_schema(package, branch)`
  that returns the destination schema snapshot. `branch` is `None` for a destination without branches. The method
  reads the destination token from the same context variable as today (`destination_token`), so no caller builds
  an adapter instance to read the schema.
- **FR-004**: A destination adapter class MUST provide `new_peer_resolver()`, `apply_planned_operation(*,
  operation, peers)`, the `DestinationNodeReader` methods that `verify` and resume use, and a
  `destination_binding` attribute holding a `DestinationBindingRecord` (address, and `branch: None` without
  branches), which the plan checksum covers (`infrahub_sync/potenda/__init__.py:1027`). Sync MUST refuse a run whose
  destination gives no binding. A peer that cannot be resolved MUST be reported with `PeerNotFoundError` or
  `PeerAmbiguousError` from `infrahub_sync/plan/errors.py`, and a failed write with an exception of `requests` or
  `httpx`, or a subclass of `PlanArtifactError`.
- **FR-005**: Sync MUST define the peer resolver as an adapter-neutral Protocol in `infrahub_sync/plan/`, with
  `remember(kind, identity, node_id)` and `resolve(*, peer_kind, identity, referring_operation_id)`, the signatures
  of the class at `infrahub_sync/adapters/infrahub.py:468`, and type the write surface with it. The Infrahub class
  MUST satisfy the Protocol without a change to `infrahub_sync/adapters/`.

#### Capabilities and admission

- **FR-006**: In a process that has not loaded the destination adapter (the Sync API, the registration, the
  install, the health check), the declared field `destination_schema_read` MUST set
  `destination_schema_validation` without a schema-read function. Only a process that has loaded the adapter holds
  the function.
- **FR-007**: For the Infrahub destination, the schema read MUST keep coming from the table in Sync
  (`ADAPTER_CODE`) until the Infrahub module moves out of Sync. The move replaces it with
  `read_destination_schema`.
- **FR-008**: In a run, Sync MUST call `read_destination_schema` on the loaded destination adapter class for a
  destination that is not in the Sync package, and MUST refuse the run before any read when the class has no such
  method.
- **FR-009**: Sync MUST NOT admit a destination whose declaration does not state `destination_schema_read: true`
  (or, for Infrahub, whose name has no entry in the table). No plan is computed without a destination schema.
- **FR-010**: When a configuration names an installed destination adapter, registration and the configuration
  check MUST read the declaration of that adapter's active version, as they do for the source adapter. A
  destination with no active version MUST be reported as `missing-adapter`.
- **FR-011**: The Sync API, the registration, the install and the health check MUST NOT import adapter code. Only a
  run, the scheduled-start check and the worker job of FR-022 load it, through the loader of
  `infrahub_sync/adapter_files/loading.py`.

#### Destinations without branches

- **FR-012**: Only the destination adapter named exactly `infrahub` has branches. For any other destination, a run
  MUST NOT compute or store a branch or map a `nobranch` read failure, its destination binding MUST record
  `branch: None`, and a run request that names a branch MUST be refused with `destination-has-no-branches`.
- **FR-013**: The Sync API MUST refuse a schedule with the write target `branch-review` for a destination without
  branches, and the configuration check MUST report `destination.settings.branch` for such a destination.

#### Plan, apply, verify and resume

- **FR-014**: The plan of a destination other than Infrahub MUST carry the same type checks, from the snapshot that
  `read_destination_schema` returns, and its fingerprint MUST change when that snapshot changes.
- **FR-015**: The plan fingerprint and the plan checksum of an Infrahub destination MUST NOT change.
- **FR-016**: For a destination outside Sync, the derivation of destination-only peers MUST read the human-friendly
  ID of a kind from the destination schema snapshot. For Infrahub it keeps reading the Infrahub SDK schema of the
  adapter (`infrahub_sync/plan/destination_only_peer.py:59-75`) until the Infrahub module moves, so the Infrahub
  result cannot change.
- **FR-017**: The payload field check before dispatch (`infrahub_sync/potenda/__init__.py:261-285`) MUST stay
  limited to Infrahub. For other destinations the plan's type checks against the snapshot cover the payload.

#### Scheduled starts

- **FR-018**: The check that delays a scheduled start (`infrahub_sync/service/flow.py:899-938`) MUST load the
  destination adapter version through the same loader as a run and call its `read_destination_schema`, for any
  destination, without a token, as today. Spec 031 T281 offers the load that records no run (done).

#### Failures of HTTP writes

- **FR-018a**: For a destination other than Infrahub, Sync MUST record a `requests.HTTPError`,
  `requests.ConnectionError`, `requests.Timeout`, `httpx.HTTPStatusError`, `httpx.NetworkError` or
  `httpx.TimeoutException` raised by `apply_planned_operation` as a failed operation, with its partial apply record
  and next action, as it records an Infrahub SDK error today (`OPERATIONAL_APPLY_FAILURES`), so that the run can be
  resumed and classified. For the Infrahub destination these errors stay defects, and any other error of `requests`
  or `httpx` is a defect for every destination. The review of 2026-12-08 narrowed this requirement from
  `requests.RequestException` and `httpx.HTTPError`.
- **FR-019**: A failed write of a planned operation whose cause chain carries an HTTP status code MUST be classified:
  - 401 and 403 as `token_rejected` and `permission_missing`, as today;
  - 404 as `destination_peer_missing`, with the next action "plan again";
  - 429 and 500 to 599 as `destination_unavailable`, a new failure type whose next action names a resume;
  - every other 4xx status (400, 409, 422 and the rest) as `destination_rejected_write`, with the next action "plan
    again";
  - a timeout or a connection failure as `system_timeout` or `system_unreachable`, as today.
- **FR-020**: The record and message of a failed HTTP write MUST name the destination adapter of the configuration,
  the status code and the planned operation. They MUST NOT contain the response body, a token, a request header or
  the text of an exception that Sync does not define.

#### The v2-to-v3 converter

- **FR-021**: The converter MUST read the declaration of the destination adapter's active version from the Sync API
  when the destination is not Infrahub, MUST accept a destination whose declaration states the role `destination`,
  and MUST skip the live-schema fill for it. The destination schema is checked at the first plan.

#### The schema check as a worker job

- **FR-022**: A configuration check that reads the destination schema MUST run as a worker job, for every
  destination, Infrahub included; the Sync API MUST NOT read a destination schema itself. The Sync API queues the
  check and answers with its identifier; a sync worker loads the destination adapter, reads the schema and records
  the result; the page and the command line show the result when the job ends. A check that does not read the
  destination MUST still answer at once. The Sync API releases the destination credential to the job only as
  constitution 4.1.0 Principle VI allows: to the sync worker that holds the active claim of the job, bound to the
  proof of that claim, and only the credential that the destination of the checked package names.

#### Documents

- **FR-023**: The documents that say Sync writes only to Infrahub MUST be updated:
  - [ADR 0002](../../adr/0002-planned-write-destination-protocol.md), for the adapter-neutral peer resolver;
  - [ADR 0014](../../adr/0014-v3-writes-through-saved-plan-apply.md);
  - `docs/docs/development/guides/adding-an-adapter.md`;
  - `docs/docs/adapters/infrahub.mdx`, `docs/docs/adapters/peering-manager.mdx` and `docs/docs/v2-to-v3.mdx`.
- **FR-024**: A new ADR MUST record the schema-read method, the declaration field and the worker-job schema check.

### Key Entities

- **Destination adapter declaration**: the JSON declaration of an installed adapter. New facts: the role
  `destination`, `destination_write_operations`, `destination_schema_read`.
- **Destination schema snapshot**: the schema that `read_destination_schema` returns, in the shape that Infrahub
  uses today (kinds, attributes, relationships, `human_friendly_id`, `uniqueness_constraints`).
- **Peer resolver**: the per-apply object that remembers the node id of each written node and resolves a peer
  reference to a node id.
- **Destination binding**: the destination address and branch that a plan was computed against. `branch` is
  `None` for a destination without branches.
- **Destination check job**: a queued check of a configuration against its destination schema, with its state,
  findings, schema fingerprint and read result.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A team plans, applies, verifies and resumes a sync to Peering Manager with the same four commands it
  uses for Infrahub, and the resumed apply writes no node twice (quickstart against the live demo, after T281).
- **SC-002**: For every Infrahub fixture listed in plan step 0, including one with a destination-only peer and one
  with a relationship update, the schema fingerprint and plan checksum are equal before and after the change (0
  differences).
- **SC-003**: No test that registers, checks or installs a configuration with an installed destination adapter
  imports a module of that adapter in the Sync API process (0 imports).
- **SC-004**: Every HTTP status from 400 to 599 on a failed write produces the failure type that FR-019 names, and
  none produces `internal_error`.
- **SC-005**: A v2 configuration with a Peering Manager destination converts without a refusal, and the package
  registers with no error finding.
- **SC-006**: The destination check from the configuration page shows the same findings as the synchronous check of
  today for the same Infrahub configuration and branch.

## Assumptions

- PR #465 builds the loading of an installed destination adapter version for any destination (spec 031 T281),
  including the import paths of a source and a destination that both live outside Sync, and a load that records no
  run for the scheduled-start check and the check job. T281 is done, and this branch is stacked on its branch
  (`031-t281-load-destination-adapter`). Peering Manager runs end to end once the Peering Manager adapter exists.
- Spec 031 T278 decides where the destination adapter version is recorded. Recording it outside the checksummed
  plan content (for example in `run_adapter_uses`) keeps the Infrahub fingerprint unchanged; recording it in the
  checksummed content would break FR-015.
- The Infrahub module moves out of Sync on PR #465 and adopts `read_destination_schema` and the peer resolver
  Protocol when it moves. The user relays this to the session that works on PR #465.
- Project 1 (`035-remove-plan-approval`) removes plan approval. This branch rebases on it when the two stacks meet.
- The Peering Manager adapter, the shared OpenAPI reader and the Django REST Framework base come from the adapters
  specification. NetBox and Nautobot keep `roles: ["source"]` and do not set `destination_schema_read`.
- OpenAPI does not expose Django uniqueness constraints, so destination identity comes from the mapping's
  `identifiers`. The adapters specification writes them into the snapshot as `human_friendly_id`.

## Out of scope

- Everything under "Adapters spec (stacked on PR #1)" of the design.
- The loading of an installed destination adapter version (spec 031 T281), built by PR #465.
- Branches, branch review or proposed change review for any destination other than Infrahub.
- Writing to NetBox or Nautobot.
- Deleting nodes in Peering Manager.
- Plan approval (removed by project 1).
- The v2 DiffSync write path.
- Edits to `infrahub_sync/adapters/`, including `infrahub_sync/adapters/rest_api_client.py`.
