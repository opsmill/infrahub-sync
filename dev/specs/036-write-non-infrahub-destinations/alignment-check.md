# Alignment check: spec 036 against the design

## Source

The approved design, read from disk as an inline PRD:
[`docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md`](../../../docs/superpowers/specs/2026-12-08-write-non-infrahub-destinations-design.md)
(commit e7514b3cc). Compared: decisions 1 to 12, goals, non-goals, anti-goals, constraints, the contract between Sync
and a destination adapter, "Sync spec (branch 036)", tests, order and coordination. Not compared: "Adapters spec
(stacked on PR #1)" and the loading of an installed destination adapter version (spec 031 T281), which are out of
scope.

## Verdict

⚠️ MINOR DRIFT (proceeding)

Every requirement, goal, non-goal and anti-goal of the Sync scope is in the spec. Two requirements are narrowed for
a stated reason (findings 1 and 2). The additions are consequences of the code on `feat/git-only-adapter-alpha` or
points the design leaves to the builder (findings 3 to 8), so they are not drift.

## Findings

| Severity | Category | PRD reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Minor | changed | "The schema check from the configuration page as a worker job … This applies to every destination, Infrahub included." | FR-022, US6, plan step 9a/9b, research R8 | The release of a stored credential to a worker job conflicts with constitution Principle VI, which allows a release only to a run in progress. The spec blocks the job on the product owner's approval of an amendment (or a run record for each check, if it is refused). Until then, the Infrahub check stays synchronous and a destination outside Sync gets `not_read` with the reason `worker`. The constitution governs, so this is a justified narrowing, raised for the product owner. |
| Minor | changed | "`destination_only_peer.py`. Read the HFID from the snapshot, not from the Infrahub SDK schema object." | FR-016, plan step 5 | The spec reads the snapshot for a destination outside Sync, and keeps the Infrahub SDK schema for Infrahub until the Infrahub module moves. Reason: nothing proves that the two give the same components for every Infrahub kind, and a difference would break the anti-goal on Infrahub plans (critique E2). |
| None | added (necessary) | Contract, item 1 ("roles includes destination") | FR-001, FR-002 | On alpha, an installed declaration may state only `["source"]` and cannot state write operations (`declaration.py:367-373`, `:404`, `:554`). Without this change the Peering Manager declaration of the design cannot be installed. |
| None | added (necessary) | Decision 7 ("the Sync API and the registration can check it without importing adapter code") | FR-010 | On alpha, the destination declaration always comes from the Sync package (`adapter_versions.py:571-578`), so an installed destination would get `missing-adapter`. |
| None | added (necessary) | Contract, item 2 (`apply_planned_operation`) | FR-018a, contracts/destination-adapter.md | On alpha, only Sync plan errors and Infrahub SDK errors raised by `apply_planned_operation` are recorded as a failed operation (`potenda/__init__.py:82-86`); an HTTP error would propagate as a defect, with no resume. |
| None | added (necessary) | Decision 12 | FR-021 | Removing the refusal is not enough: the converter reads only the source declaration (`conversion_declarations.py:109-135`). |
| None | added (necessary) | Contract, item 2 | FR-004 | `destination_binding` is added to the contract: the plan reads it (`potenda/__init__.py:1027`) and the checksum covers it (critique E12). |
| None | added (left to builder) | "HTTP write failures … for example 400 and 422 …, 5xx and timeouts as a destination fault"; "Left to the builder: the exact status-code classes" | FR-019, contracts/failure-types.md | 429 is named (constitution II), every other 4xx is a rejected write, and one new type `destination_unavailable` covers 429 and 5xx. Timeouts keep `system_timeout`. |
| None | added (necessary) | "A destination without branches … Sync refuses a branch-review schedule" | FR-012, FR-013, contracts/destination-check-job.md | A run request that names a branch is refused for such a destination, and a destination check can be requested without a branch (`destination=true`), because on alpha the check is requested only through `branch`. Sync knows which destinations have branches by the exact name `infrahub` (research R5). |
| None | added (raised, not decided) | Decision "plan approval removed"; constitution Principle I | spec Clarifications, research R11 | A `default-branch` schedule for a destination without branches writes to it directly. The reading of Principle I is recorded and waits for the product owner or the 035 amendment. |

## Action

Proceed. No remediation pass was run (counter 0). The two narrowings and the Principle I reading are listed for the
product owner in plan.md, "Coordination", and in tasks T032 and T033.
