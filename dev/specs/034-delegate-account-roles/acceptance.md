# Acceptance results for delegated account roles

> Amendment of 2026-12-07: the [spec](spec.md) now has four management roles (Configuration
> Manager, Adapter Manager, Credential Manager and Account Manager), and every account views and
> runs syncs with no role. The records below are kept as history. These steps describe behavior
> that the amendment removed:
>
> - step 1, the one-time Viewer migration; an upgrade now assigns no role;
> - step 4, the Planner, Approver and Applier roles; three accounts with no role now plan, approve
>   and apply;
> - step 6, the revocation of Applier from an open session and a running write; a queued write and a
>   resume now check that the account is active;
> - step 7b, the `permission-lost` pause of a schedule whose owner lost a role; only a disabled or
>   deleted owner now stops a schedule, with `owner-not-found`.
>
> Step 5 used Planner and Applier as the roles that an Account Manager grants. The delegation and
> handoff rules it checked are unchanged for the four remaining roles.

The walkthrough in [quickstart.md](quickstart.md) ran against a disposable local Compose project,
`sync034-acceptance`. Its worker read a disposable NetBox seeded with the pinned demo dataset, and
wrote to a disposable Infrahub. Site approval (`INFRAHUB_SYNC_REQUIRE_APPROVAL`) and automatic
resume were on. Every account named below is a test account of that project. Steps 1 to 6 and the
plan schedule of step 7 ran on 2026-12-04; the write schedule of step 7 ran on 2026-12-07.

## Results by walkthrough step

| Step | What was checked | Observed outcome |
| --- | --- | --- |
| 1. Migration and repeated startup | An old SQLite store and an old PostgreSQL store, upgraded, with Viewer removed and two restarts. | Both stores kept the removal of Viewer after two restarts. `admin` and `worker` kept their special identities. A new account had no role before its first grant. |
| 2 and 3. Configuration, adapter and credential work | Three accounts, each with one of Configuration Manager, Adapter Manager and Credential Manager. | The Adapter Manager installed a prebuilt test adapter at 1.0.0 and updated it to 1.1.0. The Credential Manager created and rotated two test credentials. The Configuration Manager validated and registered two packages that name different adapters, addresses and stored credentials; each version names the account that registered it. Requests outside each role returned `403`. Deleting a credential that a version names returned `409`. |
| 4. Planner, Approver and Applier | Run `20261204T1931-d2e62919` on branch `netbox-demo-1`, plan checksum `12f81424cd460eec979704ab7176fe597a8d1bb3c44ec5638de2eda6b1603d5c`. | Three accounts planned, approved and applied the same checksum. Sync recorded 1,687 creates, no update and no delete. For each of the 20 object kinds, the count on the branch minus the count on `main`, read through GraphQL, equalled the plan. The write events name the Applier. |
| 5. Account Manager and handoff | A manager who holds Planner, a teammate, and an administrator who decides. | The manager granted Planner at once. A grant of Applier needed an administrator's decision and returned `409 account-handoff-required` until the handoff. The handoff ended the session and deleted the API token of the password the manager had set. Sending the same approval again returned the same decision. The manager's request to change their own roles was declined. |
| 6. Revocation of open sessions and running writes | An open browser session and an API token after Applier was removed; a write admitted before the removal. | The next apply from the browser and from the token both returned `403`. A write whose Applier lost the role after checkpoint 4 finished at checkpoint 1686, the last operation, with no reconciliation needed. |
| 7a. Plan schedule | A Planner scheduled a plan of the same configuration. | Run `20261204T2119-55cacb93` saved a plan of 1,687 operations. Infrahub had no new branch, no new proposed change and no new object. |
| 7b. Write schedule after a lost role | Account A held Planner and Applier; account B held Applier; account C held Viewer. | A change of the plan schedule into a write schedule without a write target returned `422 schedule-write-target-required`. An account with Applier only could not change the plan schedule (`403`, Planner needed). With the write target, A changed the schedule and resumed it, and became its owner. After Applier was removed from A, the next start paused the schedule with the reason `permission-lost`, created no run and changed nothing in Infrahub. C's take-over returned `403`. B took the schedule over, became its owner, and the schedule became active with its next start on the following day; B then paused it so that no write started. |

## Audit events of step 7b

`GET /events?related=schedule:s-bd99aca973524960a121ae3608df8b39` returned, in order, for this part
of the walkthrough:

| Time (UTC) | Event | Account |
| --- | --- | --- |
| 2026-12-07 14:12:24 | `schedule.refused` (change into a write schedule without a write target) | A |
| 2026-12-07 14:12:25 | `schedule.changed` | A |
| 2026-12-07 14:12:25 | `schedule.resumed` | A |
| 2026-12-07 14:15:00 | `schedule.paused` (reason `permission-lost`) | A, the owner |
| 2026-12-07 14:15:00 | `schedule.start_skipped` | A, the owner |
| 2026-12-07 14:15:03 | `schedule.taken_over` | B |
| 2026-12-07 14:15:03 | `schedule.paused` | B |

The first request for these events failed with `503`: the change event of a plan schedule into a
write schedule records a write target that had no value, and the store could not read it back.
Commit `d18497726` fixed it; the request above ran after that fix.

## Database and test coverage

Races and interruptions that are unsafe to reproduce by hand are covered by the service and product
store tests. Both database engines ran them: SQLite in the offline unit tier, and PostgreSQL 16
through `invoke tests.tests-product-store-postgresql` and the PostgreSQL cases of the changed
service tests.

## Four management roles, live check of 2026-12-07

After the amendment, the same disposable project ran the current code. Role rows with removed
roles were deleted from its database first. A new account with no role, signed in with its own
session:

- had no role and 22 permissions in `GET /me`;
- read `/configs`, `/runs`, `/schedules`, `/adapters`, `/credentials` and `/events` with `200`;
- was refused with `403` for creating a credential, validating a package, installing an adapter
  file and creating an account, each message naming the role needed;
- created and deleted a test credential after an administrator granted Credential Manager, and
  was refused with `403` in the same session after the role was revoked.

No step of this check wrote to a destination. The behaviour that needs a write (a queued write and
a scheduled start refused for a disabled account, and a running write that finishes) is covered by
the service tests, on SQLite and PostgreSQL.
