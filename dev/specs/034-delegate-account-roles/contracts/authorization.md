# Authorization contract

## Role and operation matrix

Role keys are stable lower-case wire values. Role unions are additive. Administrator is the existing account level. A denial returns 403 through the existing error envelope. Authentication failures stay 401. Public health/version and sign-in retain their existing contract. Internal API, worker secret release and build identities keep their existing independent authentication.

| Role key | Reads supplied | Mutations |
| --- | --- | --- |
| viewer | Configuration and version details, runs, saved plans, problems, results, redacted logs and operator-visible artifacts, schedule status | Personal functions only |
| configuration-manager | Configuration catalog, package validation context, installed adapter and credential metadata needed for selection | Validate, register, create version for any configuration |
| adapter-manager | Installed versions, installation status and metadata needed by 031 | Install new software, update via supported installer and activate selected version, respecting deployment policy |
| credential-manager | Credential metadata | Create, rotate, describe and delete when the existing reference checks allow |
| planner | Select configurations, inspect runs, plan contents and relevant schedules | Plan, cancel a plan stage, withdraw a finished unapplied plan, manage plan schedules |
| approver | Inspect any run, saved plan, checksum, problems and verification evidence | Verify, approve own or another account's plan, cancel active verification |
| applier | Inspect any run, saved plan, results, write schedules and verification evidence | Verify, sync, apply, resume writes, cancel write or verification stage, manage write schedules |
| account-manager | Ordinary account administration and own pending requests | Manage ordinary accounts, grant held roles, request elevated grants and self changes |
| Administrator | All human reads | All human mutations, approve/decline elevated requests and promotions. Environment-managed protections still apply. |

Every human account, with or without a role, reads the adapters, their versions, history and build jobs (`read-adapters`, `read-adapter-builds`), as before roles existed; the `worker` account does not. Restrict the deployment-wide event stream to Administrator unless an existing permission-scoped query can restrict the records to the resources the caller may inspect. Personal reads/writes include sign-in/out, identity, own password and own tokens. Public actor labels are names. Never return worker bundles, decrypted credential values or raw internal objects through an operator read.

## Proposed API and client changes

Paths below are relative to the existing API prefix. Preserve the existing `administrator`, approval policy and actor fields of `GET /me`. Add sorted `roles` and effective `permissions`. An account detail for a manager shows assigned roles. A user with zero assignments receives empty role and working-permission lists. Use the existing credential and account error envelope.

| Endpoint | Request and decision |
| --- | --- |
| POST /accounts/{name}/role-changes | One role, action grant or revoke, Idempotency-Key. Return 200 applied for an authorized direct change, 202 pending with request ID for elevated or self changes. Unknown role 422, protected target 403. Only administrators change the administrator flag. |
| GET /role-requests | Cursor page. Administrators can review pending requests; a requester sees their own. Provide request, target, role, action, state and display names. |
| POST /role-requests/{id}/decision | Administrator supplies approve or decline and Idempotency-Key. Reject deciding one's own request or granting one's own elevation. Re-evaluate the exact request and current subject identities before recording decision. Conflicting terminal decisions return 409. |
| Existing account routes | Keep personal token/password handling. Admin-only set-level and privileged password resets. Restrict destructive account changes and resets by a manager to eligible ordinary targets whose rights are a subset of the manager's. No direct or indirect self-role change on account create/update. |
| Existing schedule routes | Add operation plan or sync to create/change and returned settings. Omission preserves historical sync on create, current operation on change. Plan mode accepts no write-only options; both sync targets require Applier. For an active schedule, changing authorization-relevant settings records the new enabling actor. |
| Existing run routes | Determine the action from the server-validated request/stored stage. Apply the matrix before expensive validation, destination contact, idempotent response reuse or submission. Preserve checksum and policy errors after authorization. |

Direct revocations are allowed for roles held by the manager on ordinary peers. For consistency, removing an unheld role also goes through administrator decision. A manager can request their own grant or removal. Administrators act directly on other ordinary accounts, including role requests. Keep existing protected administrator recovery and worker exceptions.

Add Typer commands under accounts for listing roles, changing one grant and reviewing/deciding requests. Use the same typed operations in SyncClient. In the web UI, show effective access on the personal account view and pending grants separately on Accounts. Gate navigation and buttons by the returned permissions, keep server checks on deep links, and explain a denied or pending action using human-readable role names.

If independent credential handoff is required, return 409 with code `account-handoff-required` and leave the right inactive. An administrator-only handoff action accepts a new password through the existing protected input conventions. Its success replaces earlier authentication material and permits retrying the pending decision. Show the actionable status on the Accounts page and CLI. Never write credential input into a receipt or event.
