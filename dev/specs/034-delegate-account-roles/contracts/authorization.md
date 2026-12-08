# Authorization contract

## Role and operation matrix

Role keys are stable lower-case wire values. Role unions are additive. Administrator is the existing account level. A denial returns 403 through the existing error envelope. Authentication failures stay 401. Public health/version and sign-in retain their existing contract. Internal API, worker secret release and build identities keep their existing independent authentication.

| Role key | Adds these operations |
| --- | --- |
| Every human account (no role needed) | Reads every configuration, version, run, saved plan, problem, result, redacted log, operator-visible artifact, schedule, adapter with its versions and history, stored credential name and fields, and event. Plans, verifies, approves (also its own plan), syncs, applies, resumes and cancels any account's run; creates, changes, pauses, resumes, deletes and takes over plan and write schedules. Personal functions. No permission is named after approval: an account that can apply a run can also approve its plan, for as long as Sync keeps plan approval. |
| configuration-manager | Validate, register and create a version for any configuration |
| adapter-manager | Install new software, update via the supported installer and activate a selected version, respecting deployment policy. May install a prebuilt file under a reserved adapter name with the option `allow_reserved_name`; the history entry and the event record each override. |
| credential-manager | Create, rotate, describe and delete stored credentials when the existing reference checks allow |
| account-manager | Manage ordinary accounts, grant held roles, request elevated grants and self changes |
| Administrator | All human mutations, approve/decline elevated requests and promotions, remove adapter versions, manage adapter sources, complete a sign-in handoff. Environment-managed protections still apply. |

The `worker` account holds no human permission. The event stream is readable by every human account, as before roles existed. Personal reads/writes include sign-in/out, identity, own password and own tokens. Public actor labels are names. Never return worker bundles, decrypted credential values or raw internal objects through an operator read.

## Proposed API and client changes

Paths below are relative to the existing API prefix. Preserve the existing `administrator`, approval policy and actor fields of `GET /me`. Add sorted `roles` and effective `permissions`. An account detail for a manager shows assigned roles. A user with zero assignments receives empty role and working-permission lists. Use the existing credential and account error envelope.

| Endpoint | Request and decision |
| --- | --- |
| POST /accounts/{name}/role-changes | One role, action grant or revoke, Idempotency-Key. Return 200 applied for an authorized direct change, 202 pending with request ID for elevated or self changes. Unknown role 422, protected target 403. Only administrators change the administrator flag. |
| GET /role-requests | Cursor page. Administrators can review pending requests; a requester sees their own. Provide request, target, role, action, state and display names. |
| POST /role-requests/{id}/decision | Administrator supplies approve or decline and Idempotency-Key. Reject deciding one's own request or granting one's own elevation. Re-evaluate the exact request and current subject identities before recording decision. Conflicting terminal decisions return 409. |
| Existing account routes | Keep personal token/password handling. Admin-only set-level and privileged password resets. Restrict destructive account changes and resets by a manager to eligible ordinary targets whose rights are a subset of the manager's. No direct or indirect self-role change on account create/update. |
| Existing schedule routes | Add operation plan or sync to create/change and returned settings. Omission preserves historical sync on create, current operation on change. Plan mode accepts no write-only options; both sync targets need a write target. For an active schedule, changing authorization-relevant settings records the new enabling actor. |
| Existing run routes | Determine the action from the server-validated request/stored stage. Apply the matrix before expensive validation, destination contact, idempotent response reuse or submission. Preserve checksum and policy errors after authorization. |

Direct revocations are allowed for roles held by the manager on ordinary peers. For consistency, removing an unheld role also goes through administrator decision. A manager can request their own grant or removal. Administrators act directly on other ordinary accounts, including role requests. Keep existing protected administrator recovery and worker exceptions.

Add Typer commands under accounts for listing roles, changing one grant and reviewing/deciding requests. Use the same typed operations in SyncClient. In the web UI, show effective access on the personal account view and pending grants separately on Accounts. Gate navigation and buttons by the returned permissions, keep server checks on deep links, and explain a denied or pending action using human-readable role names.

If independent credential handoff is required, return 409 with code `account-handoff-required` and leave the right inactive. An administrator-only handoff action accepts a new password through the existing protected input conventions. Its success replaces earlier authentication material and permits retrying the pending decision. Show the actionable status on the Accounts page and CLI. Never write credential input into a receipt or event.
