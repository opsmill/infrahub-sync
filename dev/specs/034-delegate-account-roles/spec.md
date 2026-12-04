# Delegate Sync operations through built-in account roles

**Feature branch** `034-delegate-account-roles`
**Created** 2026-12-04
**Status** Ready for planning

## User scenarios and testing

### US1 — Publish a configuration without destination write access (P1)

An administrator delegates configuration work across the instance. Alice can keep imports current without waiting for an administrator to publish each revision.

1. Given Alice has only Configuration Manager, when she validates and registers NetBox and Nautobot packages and publishes new versions, both succeed and identify her as registrant. She chooses the installed adapter, endpoint, credential reference and mappings in each package.
2. Given the same account, when Alice tries to start a plan, write to the destination, rotate the selected secret or install an adapter, Sync refuses each action.
3. Given an existing ordinary account after upgrade, when it signs in, it can inspect configurations, plans and run results. A newly created account with zero roles can only use personal account functions until assigned a role.

### US2 — Delegate software and secrets independently (P2)

Given Ravi has only Adapter Manager and Jo only Credential Manager, when Ravi installs or updates an adapter and Jo creates or rotates a credential, both succeed. When either attempts the other's operation or publishes a package, Sync refuses. Assigning both roles allows both jobs. Credential management never displays a stored secret.

### US3 — Hand off a run (P2)

Given three colleagues hold Planner, Approver and Applier respectively, when the first creates a plan, the second approves its checksum and the third applies it, all three can complete their step across account ownership. The reviewer can inspect the plan using Approver alone. A person holding Planner and Approver can approve their own plan. A person holding Applier alone cannot approve it. A Planner can cancel another person's running plan. Cancelling an active apply requires Applier or Administrator.

### US4 — Delegate rights without granting oneself more authority (P2)

Given Sam is an Account Manager, when Sam grants an ordinary role they hold to another account, the grant takes effect immediately. When Sam requests a role they lack for an existing or newly created teammate, it takes effect only after a different administrator approves that exact grant. When Sam requests any change to their own roles, only an administrator can execute it. Account recovery must preserve this boundary.

### US5 — Keep unattended work within current authority (P2)

Given an Applier enables a write schedule, when they lose Apply before its next start, the schedule pauses before any destination write and records why. An eligible colleague can review and re-enable it under their own identity. Given a write is already running when the role is revoked, it may finish. Manual or automatic resume is a new authorization decision.

### Edge cases

- A token minted before revocation and an existing browser session both lose the permission on their next request. A deleted account name reused later does not inherit grants or pending requests.
- Concurrent approval, revocation, retries and account disablement must produce a single explainable outcome. A refused operation must leave protected data and work queues untouched.
- An account manager cannot obtain another person's privileged access through credential reset, token management, account creation options, or a change to the protected administrator or worker.
- The worker's ability to retrieve an in-use secret remains specific to its service identity and run. Human administrator authority covers all human roles.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-01 | Assign any combination of built-in instance-wide roles directly to human accounts. Administrator has every human right. For an empty role set, allow personal account and session functions only. Use permissions consistently across supported clients. |
| FR-02 | Viewer can inspect configurations, plans, artifacts intended for operators and run results across accounts. Each working role includes the reads needed for its own operations. |
| FR-03 | Configuration Manager can validate packages, register configurations and publish versions, choose installed adapters, addresses and credential references, and change mappings using the current format. Preserve actor attribution. |
| FR-04 | Adapter Manager can install and update adapter software. Credential Manager can administer stored credentials, including rotation. Retain secret masking, worker-only release and deletion-in-use checks. |
| FR-05 | Require Planner to create plans, Approver to approve and Applier to perform writes. Allow self-approval and instance-wide handoff. Preserve checksum, verification, site approval and destination safeguards. Cancel requires authority for the action being cancelled or Administrator. |
| FR-06 | Account Manager manages ordinary accounts and rights. Direct grants require possession of the role. Elevated grants require a separately identified administrator. Only an administrator changes a manager's own roles or appoints an administrator. Preserve protected system accounts and prevent privileged sign-in through recovery. |
| FR-07 | Enforce current rights on the next request regardless of sign-in method. Let an active write finish after revocation. Check current authority on each fresh write admission and manual or automatic resume. |
| FR-08 | Schedule creation, re-enabling or a change of mode requires authority for the resulting work. Recheck the enabling account at each start. On loss, pause before work starts, record the reason, and allow another eligible operator to re-enable under their account. |
| FR-09 | On upgrade give existing ordinary accounts only Viewer, preserve administrators and the worker identity. Repeated upgrades and restarts preserve subsequent role changes, including deliberate removal of Viewer. |
| FR-10 | Show account names and effective rights. Record changes to rights, elevated grant decisions, acting accounts, and authorization refusals without secret values. Distinguish a pending grant from an effective one. |

### Key entities

An account holds role assignments. A built-in role grants operations throughout one Sync instance. A grant request identifies the requester, intended recipient, requested role and decision. A schedule identifies the account responsible for its next start. A run records who performed each authorized action.

## Success criteria

- **SC-01** One configuration manager publishes versions of two configurations with zero administrator interventions after assignment and zero permitted destination writes.
- **SC-02** Three independently assigned people complete one plan, approval and apply using only their respective roles. Neither approval nor apply implicitly grants the other.
- **SC-03** Zero ordinary accounts acquire write access on upgrade. Every denied operation in the role acceptance matrix is refused through each supported client that exposes it.
- **SC-04** After revocation, the first session request, token request and scheduled start requiring that role are all refused. An active write finishes and a later resume waits for current authority.
- **SC-05** Across direct, self and elevated grant scenarios, zero elevated grants take effect without an independent administrator decision.

## Assumptions and scope

No custom roles, account groups, per-configuration access, named connections or external identity provider. The existing accounts and authentication mechanisms remain authoritative. Adapter software operations integrate with the registered-adapters feature. Configuration Manager is a trusted role because its holder chooses where configured credentials are used. Operators can assign multiple roles to the same person.

## Additional acceptance cases from critique

- Given a Planner enables a nightly plan, when it starts, Sync creates a saved plan and zero destination branches, writes or proposed changes. Changing it into a write schedule requires Applier and a suitable write target.
- Given a write is queued and its authorizer loses Apply before a worker starts it, Sync refuses the queued write before destination access. Once a worker has started the authorized write stage, revocation does not interrupt that stage.
- Given an Account Manager supplied a teammate's initial or reset credentials, when a grant would give the teammate rights beyond that manager's, approval must also establish independent control of the teammate's sign-in. Earlier passwords, tokens and sessions cannot exercise the new right. The administrator and recipient can tell when secure handoff is required.
