# Implementation Plan: Sync writes to destinations other than Infrahub (Sync side)

**Branch**: `036-write-non-infrahub-destinations` | **Date**: 2026-12-08 | **Spec**: [spec.md](./spec.md)

**Input**: [spec.md](./spec.md), and the design
[`docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md`](../../../docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md)

## Summary

Sync gets a contract that a destination adapter outside the Sync package implements: three declaration facts, a
schema-read class method with a fixed name, a peer resolver that satisfies a Protocol defined in Sync, the planned
write method and the node reader that `verify` and resume already use. Sync then reads the destination's
declaration at registration without importing code, accepts a destination without branches, classifies failed HTTP
writes, lets the converter keep a Peering Manager destination, and moves the schema check of the configuration page
to a worker job.

Loading the installed destination adapter version for a run is spec 031 T281 on PR #465. T281 is done, and this
branch is stacked on its branch (`031-t281-load-destination-adapter`): T281 fills the parameter through which the
earlier steps were tested with destination classes passed to the run directly. Nothing in `infrahub_sync/adapters/`
changes.

## Technical Context

**Language/Version**: Python 3.11 to 3.13 (the range of `pyproject.toml`); TypeScript for the web page.

**Primary Dependencies**: pydantic (declaration models), FastAPI (Sync API routes), Prefect (worker flows),
structlog, `requests` and `httpx` (HTTP error types already imported by `infrahub_sync/service/failure_cause.py`).
No new dependency.

**Storage**: the product store (SQLite and PostgreSQL, `infrahub_sync/product_store/`). One new table for
destination check jobs (step 9).

**Testing**: pytest through `uv run invoke tests.tests-unit`; frontend tests with the project's pnpm scripts.
Recorded OpenAPI documents and answers belong to the adapters specification; this plan uses a test destination
adapter class inside `tests/`.

**Target Platform**: the Sync API, sync workers and the command line, as shipped by the Compose file and the Helm
chart.

**Project Type**: a Python service with a command line and a web interface.

**Performance Goals**: no change for Infrahub. The worker-job schema check adds the time a worker takes to claim
the job.

**Constraints**:

- The Infrahub plan fingerprint and plan checksum stay equal (FR-015, anti-goal).
- The Sync API, the registration, the install and the health check import no adapter code (FR-011,
  `infrahub_sync/adapter_files/loading.py:1-6`).
- No edit to `infrahub_sync/adapters/` (decision 6). PR #465 also changes `infrahub_sync/plan/write_surface.py:23`,
  `infrahub_sync/service/branch_review.py:38`, `infrahub_sync/potenda/__init__.py:269` and
  `infrahub_sync/runtime_schema/worker.py:71` (spec 031 T281). The steps that touch those files come last among the
  steps that can start now, and change only the lines they need.

**Scale/Scope**: about 20 product modules, the two `/validate` routes, the command line `configs validate`, the
package review page, six documents and one ADR.

## Constitution Check

*GATE: checked before research and again after design.*

| Principle | Result | Note |
| --- | --- | --- |
| I. Read-only and dry-run by default | Pass, pending the product owner | `apply` and `sync` to Peering Manager keep the explicit instruction and the saved plan. The approval text of Principle I names Infrahub branches; project 1 (035) is amending Principle I. For a destination without branches, the only schedule write target is `default-branch`, which writes directly. This plan reads "the default branch" as "the destination itself" for such a destination, records that reading in spec.md, and asks the product owner to confirm it or to cover it in the 035 amendment. See research R11. |
| II. Idempotency and safety | Pass | Resume detects operations that were already written through `DestinationNodeReader` (`infrahub_sync/plan/destination_check.py:77`). Failed HTTP writes are classified (step 6). |
| III. Adapter symmetry | Pass | The adapter code lives in `opsmill/infrahub-sync-adapters`. The Sync package gains no adapter. The plan path stays in `potenda`. |
| IV. Type safety | Pass | The peer resolver becomes a typed Protocol. The schema-read accessor takes `str \| None`. No `ty` override. |
| V. Test discipline | Pass | Each step lists its tests. HTTP status classes are parametrized. |
| VI. Security | Pass, after the amendment | Principle VI allowed a credential release only "through the worker route that releases the values of a run in progress". The worker job of step 9 needs the stored destination credential and is not a run. The product owner amended Principle VI to version 4.1.0 on 2026-12-08 with the text of research R8: the release to the active claim of a destination check job, bound to the proof of the claim and limited to the credential that the destination names. Nothing in steps 0 to 8 releases a credential. Failure messages carry no response body or adapter exception text (FR-020). |
| VII. Simplicity | Pass | No declaration field for branches: only Infrahub has branches (research R5). The peer resolver Protocol has two real implementers (Infrahub and the Django REST Framework base of the adapters specification). |

Re-check after design and critique: rows I and VI needed the product owner (research R8, R11); the product owner
answered both on 2026-12-08. The new failure type `destination_unavailable` and the HTTP shape of the check job are
contract changes, recorded in [contracts/](./contracts/).

## Project Structure

### Documentation (this feature)

```text
dev/specs/036-write-non-infrahub-destinations/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── destination-adapter.md      # the contract an adapter implements
│   ├── declaration.md              # the new declaration facts and their install checks
│   ├── failure-types.md            # HTTP write failures
│   └── destination-check-job.md    # the HTTP and command-line shape of the worker-job check
├── checklists/requirements.md
├── critiques/
├── alignment-check.md
└── tasks.md
```

### Source code (repository root)

```text
infrahub_sync/
├── adapter_files/declaration.py        # step 1: destination facts on an installed declaration
├── configuration/
│   ├── capabilities.py                 # step 2: the invariant; accessor type str | None
│   ├── runtime.py                      # step 4: destination_has_branches, destination_branch
│   ├── schema_validation.py            # step 2, step 4, step 9
│   ├── validation.py                   # step 4: branch setting of a branch-less destination
│   ├── conversion.py                   # step 7
│   ├── conversion_declarations.py      # step 7
│   └── conversion_live_schema.py       # step 7
├── product_store/
│   ├── adapter_versions.py             # step 3: destination declaration from its active version
│   └── configs.py, store.py            # step 9: check jobs
├── plan/
│   ├── peer_resolver.py                # step 8: new Protocol
│   ├── write_surface.py                # step 8 (also changed by PR #465)
│   └── destination_only_peer.py, derive.py, problems.py   # step 5
├── runtime_schema/worker.py            # step 4, step 5 (also changed by PR #465)
├── service/
│   ├── failure_cause.py                # step 6
│   ├── schedule_admission.py, schedules.py, schedule_routes.py   # step 4
│   ├── flow.py                         # step 10, step 9
│   └── config_routes.py                # step 9
├── potenda/__init__.py                 # step 6: message of an HTTP failure (not line 269)
├── client/models.py, client/client.py  # step 6, step 9
└── cli.py                              # step 7, step 9
frontend/src/features/configurations/   # step 9: PackageReview polls the job
docs/, dev/adr/                         # step 11
tests/                                  # alongside each step
```

## Order of implementation

The design's order applies: the contract first, starting with the parts least likely to conflict with PR #465;
then the worker-job check and the documents. Steps 0 to 8 and 11 can start now; steps 5 and 8 touch files that
PR #465 also changes. Step 9 needed the product owner's decision on Principle VI (research R8, given on 2026-12-08)
and T281 for a destination outside Sync. Step 10 needed spec 031 T281, which is done.

0. **Record the Infrahub fingerprints before any change.** Compute the schema fingerprint and the plan checksum of
   Infrahub fixtures and store them as expected values of a new test, which lists them by name. The list includes
   the snapshots of `tests/runtime_schema/test_projection.py`, the configuration of
   `tests/product_store/test_validate_destination_schema.py`, one plan with a destination-only peer (the Infrahub
   `default` IP namespace case of `tests/plan/test_destination_only_peer.py`) and one plan with a relationship
   update. This is the proof of FR-015 and SC-002.
1. **Declaration facts.** In `infrahub_sync/adapter_files/declaration.py`, move `destination_write_operations` to
   `AdapterDeclaration`, add `destination_schema_read: bool = False`, let `AdapterFileDeclaration` state
   `["source"]`, `["destination"]` or `["source", "destination"]`, and refuse the combinations of FR-002.
   `format_version` stays 1 (research R1). The FR-002 rules are validators of `AdapterFileDeclaration` only;
   `PackagedDeclaration` keeps its current rule, and a test checks that the packaged Infrahub declaration still
   parses. `declared_capabilities` passes the write operations of every declaration
   (today only a `PackagedDeclaration`, line 554). `SYNC_ADAPTER_NAMES` and the refusal of an install named
   `infrahub` stay (spec 031 T276).
2. **The capabilities invariant.** In `infrahub_sync/configuration/capabilities.py`, `destination_schema_validation`
   becomes `declaration.destination_schema_read or accessor is not None`, and the rule at line 130 becomes "an
   accessor implies validation". `DestinationSchemaAccessor` takes `str | None` as the branch. In
   `infrahub_sync/configuration/schema_validation.py:438-450`, a destination that declares the read but has no
   accessor in this process is not read here: the result says `destination_read: "not_read"` with the reason
   `worker`, until step 9 moves the read to a worker. `ADAPTER_CODE` stays for Infrahub (FR-007).
3. **The destination declaration at registration.** `RegistryDeclarationSource`
   (`infrahub_sync/product_store/adapter_versions.py:530-590`) also reads the active version of the destination
   adapter when the destination is not in `SYNC_ADAPTER_NAMES`. A destination with no active version gives
   `missing-adapter`. `validated` keeps naming the source version only: rows for the destination in
   `configuration_version_adapters` wait for spec 031 T278 (research R3).
4. **Destinations without branches.** Add `destination_has_branches(name)` and `destination_branch(settings, name,
   run_branch) -> str | None` to `infrahub_sync/configuration/runtime.py`; `effective_destination_branch` keeps its
   signature so that no Infrahub caller changes. `destination_has_branches` compares the exact name `infrahub`.
   Use `destination_branch` in `runtime_schema/worker.py` (schema read and `nobranch` mapping), in
   `configuration/schema_validation.py:148`, in the run request (`service/service.py:482`), in the scheduled run
   (`service/schedule_admission.py:368`), in `utils.py:191` and `:334` (today a substring test on the name), and in
   the scheduled-start check. Refuse a run request that names a branch for a destination without branches with
   `destination-has-no-branches`. Refuse a
   `branch-review` schedule for a destination without branches in `service/schedule_admission.py` and at schedule
   creation, with the code `destination-has-no-branches`. Report `destination.settings.branch` for such a
   destination in `configuration/validation.py` with the code `destination-branch-unsupported`.
5. **Run parameters for a destination outside Sync.** In `infrahub_sync/runtime_schema/worker.py`, add a
   `registered_destination` parameter to `build_runtime_model_plan`, beside `registered_source`, holding the
   destination adapter class, its model base and its declaration. When it is given, the run uses its
   `read_destination_schema` as the accessor and skips `_registered_destination_classes`; when the class has no such
   method, or gives no `destination_binding` after it is built, the run is refused (FR-004, FR-008). Without it,
   behaviour is unchanged for Infrahub. T281 fills the parameter from the loader. In
   `infrahub_sync/plan/destination_only_peer.py`, read the human-friendly ID from the runtime snapshot only when the
   run has a `registered_destination`; an Infrahub run keeps reading the adapter's `schema` attribute (FR-016), so
   the Infrahub result cannot change.
6. **HTTP write failures.** In `infrahub_sync/potenda/__init__.py`, add `EXTERNAL_DESTINATION_HTTP_FAILURES`:
   `requests.HTTPError`, `requests.ConnectionError`, `requests.Timeout`, `httpx.HTTPStatusError`,
   `httpx.NetworkError` and `httpx.TimeoutException`. Only for a destination other than Infrahub, the apply adds
   them to `OPERATIONAL_APPLY_FAILURES`, so that a failed HTTP write is recorded as a failed operation with its
   partial apply record instead of propagating as a defect (FR-018a). For the Infrahub destination these errors stay
   defects, and any other error of `requests` or `httpx` is a defect for every destination.
   In `infrahub_sync/service/failure_cause.py`, when the explicit chain holds
   `OperationApplyFailedError` and the full chain holds an HTTP status at any depth, map it as FR-019 says (see
   [contracts/failure-types.md](./contracts/failure-types.md)). Add `destination_unavailable` to `FailureType`
   (`infrahub_sync/client/models.py:1478`), to `_DESTINATION_TYPES` and to `_RESUMABLE_TYPES`, and regenerate
   `frontend/src/api/types.generated.ts`. The flow passes the configuration's destination name to `failure_record`
   (today it defaults to `APPLY_DESTINATION_ADAPTER = "infrahub"`, `failure_cause.py:82`, and `flow.py:2003-2011`
   passes none), and `_rejected_write_template` (`failure_cause.py:439`) names that destination. In
   `infrahub_sync/potenda/__init__.py`, `_operational_failure_summary` (lines 340-359) looks for an HTTP status in the
   cause chain and renders only the status code and the exception type name, and for any exception whose module is
   not part of Sync renders only its type name, never `str(exc)` (FR-020). Tests: every status from 400 to 599,
   a destination named `peeringmanager`, and an adapter exception whose text holds a token. Add a test that the
   payload field check still runs only for Infrahub (FR-017); no code change there.
7. **The converter.** `declarations_from_api` (`infrahub_sync/configuration/conversion_declarations.py:109-135`) reads
   the active versions of both the source and the destination adapters. `conversion.py:503` refuses a destination
   only when its declaration does not state the role `destination`, with a reason that says so. `cli.py:1278` calls
   `_with_live_schema` only for an Infrahub destination. The comment and the `pragma: no cover` of
   `conversion_live_schema.py:81` are updated.
8. **The peer resolver Protocol.** Add `infrahub_sync/plan/peer_resolver.py` with `PeerResolver` (a
   `typing.Protocol` with `remember` and `resolve`). `infrahub_sync/plan/write_surface.py` imports it instead of
   `infrahub_sync.adapters.infrahub.PeerResolver`. A static test checks that the Infrahub class satisfies it. This
   line is also in T281's list: tell the session on PR #465 and rebase on it.
9. **The schema check as a worker job, for every destination.** The product owner decided on 2026-12-08 that every
   destination, Infrahub included, runs this check as a worker job, and amended Principle VI to version 4.1.0
   (research R8). There is no interim: the synchronous check of the Sync API, and the answer
   `destination_read: "not_read"` with the reason `worker` of step 2, are removed, and the Sync API never reads a
   destination schema itself. See [contracts/destination-check-job.md](./contracts/destination-check-job.md).
   The two `/validate` routes queue a job when destination checks are requested (`branch` for Infrahub, or the new
   `destination=true` for any destination) and answer `202` with the job. A new `GET /configs/checks/{check_id}`
   returns its state and, when done, the same result body as before. The service flow gains the stage
   `destination-check`, which a sync worker runs: it claims the job with a proof (the job keeps the verifier and an
   expiry), loads the destination adapter (the Infrahub module of Sync for Infrahub, until it moves; the loader of
   T281 with no run for any other, installed from its stored source when needed), asks
   `POST /worker/destination-checks/{check_id}/credentials` for the destination credential, runs the same checks
   through `configs.check_package` or `configs.validate`, and records the result. `infrahub-sync configs validate`
   and `infrahub-sync configs check` gain `--destination` and `--wait-seconds`; with `--branch` or `--destination`
   they wait for the job and print the same output as before. `PackageReview.tsx` shows the queued and running
   states and then the result. The answer `202` on the existing routes is a breaking change of the HTTP API: an
   older command line that sends `branch` receives a body with no destination findings and a `check_id` it ignores.
   It gets a changelog fragment of type `changed` and a line in the HTTP API reference.
10. **The scheduled-start check and the end-to-end run (done after spec 031 T281).** `_destination_not_ready`
    (`infrahub_sync/service/flow.py:899-938`) loads the destination adapter version through the loader and calls its
    `read_destination_schema`. The flow passes the loaded destination to `build_runtime_model_plan` (step 5). The
    run declarations include the loaded destination declaration (`flow.py:251`, `_DeclarationsWithLoadedAdapter`).
    Then the quickstart runs against the Peering Manager live demo.
11. **Documents.** Update ADR 0002, ADR 0014, `adding-an-adapter.md`, `adapters/infrahub.mdx`,
    `adapters/peering-manager.mdx` and `v2-to-v3.mdx`. Write ADR 0072 (ADR 0071 is taken by project 1) for the
    schema-read method, the declaration field and the worker-job check. Add changelog fragments.

## Coordination

- **PR #465 (spec 031).** The user relays to its session: T281 loads any destination adapter, not only Infrahub; the
  import paths of a source and a destination outside Sync must not clash; the destination version should be
  recorded outside the checksummed plan content (T278) so that FR-015 holds; the Infrahub module adopts
  `read_destination_schema` and `PeerResolver` when it moves; T281 offers a load that records no run (for the
  scheduled-start check and the check job); T276 and T278 need the product owner.
- **Project 1 (035).** Rebase on it when the stacks meet. Both change `service/schedule_admission.py`. Its
  amendment of Principle I should cover a schedule that writes directly to a destination without branches
  (research R11).
- **Product owner.** Confirm the reading of Principle I (R11) and approve or refuse the Principle VI amendment for
  the check job (R8). Both answers were given on 2026-12-08.
- **Adapters specification.** It builds the Peering Manager adapter against [contracts/](./contracts/). The new
  declaration fields are refused by a Sync without step 1 (unknown fields are refused), and a registered destination
  outside Sync needs T281, which is done. The adapter release that sets the fields therefore requires a Sync
  version that holds both step 1 and T281 in its `sync_versions`.

## Risks

| Risk | Treatment |
| --- | --- |
| An Infrahub fingerprint changes without notice. | Step 0 records the values first; every later step runs that test. |
| Conflicts with PR #465 in `worker.py`, `write_surface.py`, `flow.py`. | Steps 5 and 8 change only the lines they need; step 10 was done on the T281 branch; rebase often. |
| The worker-job check changes the HTTP answer of two routes. | The contract is written first; the command line and the page change in the same step; a check without destination reads keeps answering at once. |
| The credential release for a check job weakens spec 032 FR-004. | The job claim carries its own proof (verifier only) and expiry. The release checks the claim, the proof, the expiry and the starter's permission in the transaction that records its event, and releases only the credential that the destination names. |
| A destination adapter returns a malformed snapshot. | `normalize_destination_schema` already refuses unusable shapes (`configuration/capabilities.py:765-767`). |
